"""Replay matched-budget wins and retain only independently reproduced cases."""

import json
from dataclasses import asdict
from random import Random

import yaml
from qiskit import qpy

from qprobe.compilers import CompilationConfig, QiskitCompilerAdapter
from qprobe.experiments.storage import fingerprint, operation_record, save_qpy
from qprobe.mutations import (
    CommutationMutation,
    IdentityInsertionMutation,
    RotationSplittingMutation,
)
from qprobe.verification import QiskitUnitaryVerifier

from .analysis import METRICS


def load(path):
    with path.open("rb") as stream:
        (circuit,) = qpy.load(stream)
    return circuit


def replay(original, history):
    rules = {
        cls.__name__: cls()
        for cls in (
            CommutationMutation,
            IdentityInsertionMutation,
            RotationSplittingMutation,
        )
    }
    candidate = original.copy()
    for record in history["history"]:
        edit = rules[record["strategy"]].propose(
            candidate, Random(record["random_seed"])
        )
        if edit is None or edit.index != record["operation_indices"][0]:
            raise ValueError("Mutation step could not be reproduced")
        data = list(candidate.data)
        original_ops = data[edit.index : edit.index + edit.remove]
        indices = list(range(edit.index, edit.index + edit.remove)) or [edit.index]
        before = [operation_record(candidate, item) for item in original_ops]
        after = [operation_record(candidate, item) for item in edit.replacement]
        wires = sorted({w for item in before + after for w in item["qubits"]})
        if (
            indices != record["operation_indices"]
            or before != record["original_operations"]
            or after != record["new_operations"]
            or wires != record["affected_qubits"]
        ):
            raise ValueError("Mutation history does not match the replayed edit")
        data[edit.index : edit.index + edit.remove] = edit.replacement
        candidate.data = data
    if fingerprint(candidate) != history["candidate_id"]:
        raise ValueError("Candidate fingerprint mismatch")
    return candidate


def _reproduce(study, pair, settings):
    cid, top = pair["circuit_id"], pair["topology"]
    original = load(study.folder / "original_circuits" / f"{cid}.qpy")
    matches = [
        h
        for h in study.histories
        if h["circuit_id"] == cid
        and h["candidate_id"] == pair["best_candidate_id"]
        and h["outcome"] == "accepted"
    ]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous mutation history")
    history = matches[0]
    candidate = replay(original, history)
    tolerance = yaml.safe_load((study.folder / "experiment_config.yaml").read_text())[
        "verification"
    ]
    verifier = QiskitUnitaryVerifier(atol=tolerance["atol"], rtol=tolerance["rtol"])
    checks = {"mutation": verifier.verify_mutation(original, candidate)}
    circuits = {"original": original, "mutated": candidate}
    seeds = {}
    scores = {}
    config = {
        k: v
        for k, v in settings[top].items()
        if k not in ("num_processes", "transpiler_seeds")
    }
    compiler = QiskitCompilerAdapter(CompilationConfig(**config), verifier)
    for arm, label in (
        ("A", "standard"),
        ("B", "multi_seed"),
        (pair["approach"], "improved"),
    ):
        record = study.arms[cid, top, arm]
        if not record["score"]:
            raise ValueError("Missing verified baseline")
        saved = load(study.folder / record["best_file"])
        if saved.layout is None:
            raise ValueError(f"Missing saved layout for {label}")
        checks[label] = verifier.verify_transpiled(original, saved)
        seeds[label] = int(record["best_seed"])
        scores[label] = dict(zip(METRICS, record["score"], strict=True))
        result = compiler.compile(
            original,
            input_id=record["best_candidate_id"],
            candidate=candidate if label == "improved" else None,
            seed_transpiler=seeds[label],
        )
        if (
            not result.success
            or tuple(getattr(result.metrics, k) for k in METRICS) != record["score"]
        ):
            raise ValueError(f"Failed to reproduce {label} score")
        if fingerprint(saved) != fingerprint(result.compiled_circuit):
            raise ValueError(f"Failed to reproduce {label} structure")
        if (
            tuple(saved.layout.initial_index_layout()) != result.layout.initial_layout
            or tuple(saved.layout.routing_permutation())
            != result.layout.routing_permutation
            or tuple(saved.layout.final_index_layout()) != result.layout.final_layout
        ):
            raise ValueError(f"Failed to reproduce {label} layout")
        circuits[label] = saved
    if not all(checks.values()):
        raise ValueError("Independent verification failed")
    details = {
        "comparison": pair,
        "mutation": history,
        "compiler": settings[top],
        "seeds": seeds,
        "scores": scores,
        "experiment_id": study.env["experiment_id"],
        "qiskit": study.env["qiskit"],
        "independent_verification": {k: asdict(v) for k, v in checks.items()},
    }
    return circuits, details


def export_discoveries(study, out):
    settings = json.loads((study.folder / "compiler_settings.json").read_text())
    wins = [
        p
        for p in study.pairs
        if p["approach"] in ("C", "D")
        and p["reference"] == "B"
        and p["equal_budget"]
        and p["outcome"] == "win"
    ]
    wins.sort(
        key=lambda p: (
            *(-p[k + "_reduction"] for k in METRICS),
            p["circuit_id"],
            p["topology"],
            p["approach"] != "D",
        )
    )
    seen = set()
    exports = []
    failures = []
    for pair in wins:
        key = (
            pair["circuit_id"],
            pair["topology"],
            pair["best_candidate_id"],
            pair["best_seed"],
        )
        if key[:2] in seen:
            continue
        try:
            circuits, details = _reproduce(study, pair, settings)
        except (ValueError, KeyError, OSError) as exc:
            failures.append([key, str(exc)])
            continue
        seen.add(key[:2])
        name = f"{len(exports) + 1:02}_{key[0]}_{key[1]}_{pair['approach']}"
        dest = out / "discoveries" / name
        dest.mkdir(parents=True)
        for label, circuit in circuits.items():
            save_qpy(circuit, dest / f"{label}.qpy")
        (dest / "discovery.json").write_text(json.dumps(details, indent=2))
        exports.append((name, pair))
        if len(exports) == 5:
            break
    (out / "replay_failures.json").write_text(json.dumps(failures, indent=2))
    return exports, failures
