import csv
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from qiskit import QuantumCircuit, qpy

from qprobe.compilers import (
    CompilationConfig,
    CompilationResult,
    CompiledMetrics,
    QiskitCompilerAdapter,
)
from qprobe.experiments.design import best_index, load_config, schedule
from qprobe.experiments.runner import run_arm, run_experiment
from qprobe.verification import QiskitUnitaryVerifier, VerificationStatus

CONFIG = Path(__file__).resolve().parents[1] / "configs/poc.yaml"
MAIN = CONFIG.parents[1] / "benchmarks/main"


def read(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def test_schedule_and_budget():
    exp = load_config(CONFIG, False)["experiment"]
    a, b, c, d = [schedule(key, exp["transpiler_seeds"], 25) for key in "ABCD"]
    assert len(a) == 1 and a[0] == b[0] == c[0] == d[0]
    assert a[0].seed == 42
    assert len(b) == len(c) == len(d) == 20
    assert {slot.candidate_index for slot in b} == {0}
    assert {slot.seed for slot in c} == {42}
    assert [slot.seed for slot in b] == [slot.seed for slot in d] == list(range(42, 62))
    assert (
        [slot.candidate_index for slot in c]
        == [slot.candidate_index for slot in d]
        == list(range(20))
    )


def test_selection_filters_and_stable_ties():
    q = QuantumCircuit(2)
    ref = QiskitUnitaryVerifier().verify_mutation(q, q)

    def entry(two, depth, total):
        metrics = CompiledMetrics(total, total - two, two, two, depth, two, 0.01)
        return CompilationResult(
            "ref",
            CompilationConfig(42),
            "test",
            compiled_circuit=q,
            metrics=metrics,
            equivalence=ref,
        )

    invalid = [
        replace(entry(0, 0, 0), equivalence=replace(ref, status=status))
        for status in (
            VerificationStatus.NOT_EQUIVALENT,
            VerificationStatus.INCONCLUSIVE,
        )
    ]
    invalid.append(replace(entry(0, 0, 0), failure_reason="invalid basis"))
    assert best_index(invalid) is None
    valid = [
        entry(2, 2, 3),
        entry(1, 6, 6),
        entry(1, 5, 9),
        entry(1, 5, 8),
        entry(1, 5, 8),
    ]
    assert best_index(invalid + valid) == 6


def test_failures_consume_budget(tmp_path):
    q = QuantumCircuit(1)
    exp = load_config(CONFIG, False)["experiment"]
    with patch(
        "qiskit.transpile", side_effect=RuntimeError("test failure")
    ) as compiler:
        summary = run_arm(
            tmp_path,
            QiskitCompilerAdapter(CompilationConfig(42)),
            "B",
            q,
            [q],
            ["x"],
            exp,
            {},
            [],
        )
    assert (
        summary["failed_attempts"] == summary["attempts"] == compiler.call_count == 20
    )
    assert not summary["success"] and summary["best_file"] is None
    attempts = read(tmp_path / "attempts.csv")
    assert len(attempts) == 20
    assert all(
        r["selected"] == "False" and "test failure" in r["failure_reason"]
        for r in attempts
    )


def test_shortfall(tmp_path):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["experiment"]["max_generation_attempts"] = 1
    path = tmp_path / "short.yaml"
    path.write_text(yaml.safe_dump(cfg))
    folder = run_experiment(path, smoke=True, output=tmp_path, dataset=MAIN)
    for row in read(folder / "summary.csv"):
        if row["approach"] in ("C", "D"):
            assert row["generation_attempts"] == "1"
            assert row["attempts"] == "2"
            assert "generation limit reached" in row["shortfall_reason"]
        else:
            assert not row["shortfall_reason"]


def test_smoke_reproducibility_and_artifacts(tmp_path):
    runs = [
        run_experiment(CONFIG, smoke=True, output=tmp_path, dataset=MAIN)
        for _ in range(2)
    ]

    def stable(rows):
        return [
            {k: v for k, v in row.items() if not k.endswith("_seconds")} for row in rows
        ]

    for name in ("attempts.csv", "summary.csv", "mutation_histories.jsonl"):

        def records(folder, name=name):
            if name.endswith("jsonl"):
                return [
                    json.loads(line)
                    for line in (folder / name).read_text().splitlines()
                ]
            return read(folder / name)

        assert stable(records(runs[0])) == stable(records(runs[1]))
    folder = runs[0]
    attempts = read(folder / "attempts.csv")
    summary = read(folder / "summary.csv")
    assert len(attempts) == 40 and len(summary) == 16
    common = {
        "circuit_id",
        "approach",
        "topology",
        "success",
        "mutation_seed",
        "two_qubit_gate_count",
        "total_gate_count",
        "circuit_depth",
        "verification_seconds",
        "transpilation_seconds",
    }
    assert (
        common
        | {
            "selected",
            "failure_reason",
            "attempt",
            "seed_transpiler",
            "candidate_id",
            "candidate_index",
            "attempt_seconds",
            "verification_status",
        }
        <= attempts[0].keys()
    )
    assert (
        common
        | {
            "best_attempt",
            "best_file",
            "budget",
            "attempts",
            "failed_attempts",
            "shortfall_reason",
            "mutation_generation_seconds",
            "mutation_verification_seconds",
            "end_to_end_seconds",
        }
        <= summary[0].keys()
    )
    assert json.loads((folder / "environment.json").read_text())["status"] == "complete"
    assert (
        json.loads((folder / "compiler_settings.json").read_text())["linear"][
            "qubits_initially_zero"
        ]
        is False
    )
    for name in {r["circuit_id"] for r in summary}:
        streams = []
        for t in ("linear", "all_to_all"):
            subset = [
                r for r in attempts if r["circuit_id"] == name and r["topology"] == t
            ]
            for arm in "CD":
                ids = [r["candidate_id"] for r in subset if r["approach"] == arm]
                assert len(set(ids)) == 3
                streams.append(ids)
        assert all(stream == streams[0] for stream in streams)
    for row in summary:
        with (folder / row["best_file"]).open("rb") as f:
            (winner,) = qpy.load(f)
        with (folder / "original_circuits" / (row["circuit_id"] + ".qpy")).open(
            "rb"
        ) as f:
            (original,) = qpy.load(f)
        assert winner.layout is not None
        assert QiskitUnitaryVerifier().verify_transpiled(original, winner)


@pytest.mark.parametrize("seeds", [[43, 42], [42, 42], [42]])
def test_bad_schedule(tmp_path, seeds):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["experiment"]["transpiler_seeds"] = seeds
    path = tmp_path / "invalid.yaml"
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError):
        load_config(path, False)


def test_default_schedule_without_optional_seed_list(tmp_path):
    cfg = yaml.safe_load(CONFIG.read_text())
    del cfg["experiment"]["transpiler_seeds"]
    path = tmp_path / "default.yaml"
    path.write_text(yaml.safe_dump(cfg))
    assert load_config(path, False)["experiment"]["transpiler_seeds"] == list(
        range(42, 62)
    )


@pytest.mark.parametrize("field", ["max_generation_attempts", "max_mutation_depth"])
def test_float_generation_limits_rejected(field, tmp_path):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["experiment"][field] = 1.5
    path = tmp_path / "invalid.yaml"
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match="integers"):
        load_config(path, False)
