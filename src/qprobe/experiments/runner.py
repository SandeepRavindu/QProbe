"""Run four independently budgeted arms on a shared candidate stream."""

import json
import os
import platform
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import qiskit
import yaml

from qprobe.compilers import (
    CompilationConfig,
    CompiledMetrics,
    QiskitCompilerAdapter,
    Topology,
)
from qprobe.mutations import MutationEngine
from qprobe.verification import QiskitUnitaryVerifier

from .design import best_index, eligible, load_config, schedule, shortfall
from .storage import cohort, fingerprint, log_history, save_qpy, write_rows


def _metrics(result):
    return {
        field.name: getattr(result.metrics, field.name, None)
        if result is not None
        else None
        for field in fields(CompiledMetrics)
        if field.name != "transpilation_seconds"
    }


def run_arm(folder, compiler, approach, original, candidates, ids, exp, context, audit):
    start = perf_counter()
    mutated = approach in ("C", "D")
    slots = schedule(approach, exp["transpiler_seeds"], len(candidates) - 1)
    common = {**context, "approach": approach}
    results = []
    attempts = []
    for slot in slots:
        index = slot.candidate_index
        begin = perf_counter()
        result = compiler.compile(
            original,
            input_id=ids[index],
            candidate=candidates[index] if index else None,
            seed_transpiler=slot.seed,
        )
        elapsed = perf_counter() - begin
        results.append(result)
        check = result.equivalence
        attempts.append(
            {
                **common,
                "attempt": slot.number,
                "candidate_index": index,
                "candidate_id": ids[index],
                "seed_transpiler": slot.seed,
                "success": eligible(result),
                "verification_status": check.status.value
                if check is not None
                else "NOT_RUN",
                "failure_reason": result.failure_reason,
                "layout": json.dumps(asdict(result.layout)) if result.layout else None,
                **_metrics(result),
                "transpilation_seconds": result.transpilation_seconds,
                "verification_seconds": check.elapsed_seconds
                if check is not None
                else 0.0,
                "attempt_seconds": elapsed,
            }
        )
    winner = best_index(results)
    best = results[winner] if winner is not None else None
    for i, row in enumerate(attempts):
        row["selected"] = i == winner
    write_rows(folder / "attempts.csv", attempts)
    filename = None
    if best is not None:
        filename = f"best_circuits/{original.name}_{context['topology']}_{approach}.qpy"
        save_qpy(best.compiled_circuit, folder / filename)
    budget = 1 if approach == "A" else exp["compilation_budget"]
    shared = audit if mutated else []
    generation = sum(t.generation_seconds for t in shared)
    logical_check = sum(t.verification_seconds for t in shared)
    compiled_check = sum(a["verification_seconds"] for a in attempts)
    arm_time = perf_counter() - start
    summary = {
        **common,
        "budget": budget,
        "attempts": len(attempts),
        "failed_attempts": sum(not a["success"] for a in attempts),
        "generation_attempts": len(shared),
        "unique_mutations": len(candidates) - 1 if mutated else 0,
        "shortfall_reason": shortfall(shared, budget - len(attempts)),
        "success": best is not None,
        "best_attempt": winner + 1 if best is not None else None,
        "best_candidate_id": best.input_id if best is not None else None,
        "best_seed": best.config.seed_transpiler if best is not None else None,
        "best_file": filename,
        **_metrics(best),
        "mutation_generation_seconds": generation,
        "mutation_verification_seconds": logical_check,
        "compiled_verification_seconds": compiled_check,
        "verification_seconds": logical_check + compiled_check,
        "transpilation_seconds": sum(a["transpilation_seconds"] for a in attempts),
        "arm_seconds": arm_time,
        "end_to_end_seconds": arm_time + generation + logical_check,
    }
    write_rows(folder / "summary.csv", [summary])
    return summary


def run_experiment(
    config: Path,
    *,
    smoke=False,
    output=Path("results"),
    dataset=Path("benchmarks/main"),
) -> Path:
    start = perf_counter()
    cfg = load_config(config, smoke)
    exp = cfg["experiment"]
    digest, inputs = cohort(dataset)
    if smoke:
        inputs = inputs[:2]
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    mode = "smoke" if smoke else "full"
    folder = output / f"{exp['name']}_{mode}_{timestamp}"
    folder.mkdir(parents=True)
    for directory in ("original_circuits", "best_circuits"):
        (folder / directory).mkdir()
    (folder / "mutation_histories.jsonl").touch()
    (folder / "experiment_config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    env = {
        "experiment_id": folder.name,
        "python": platform.python_version(),
        "qiskit": qiskit.__version__,
        "platform": platform.platform(),
        "manifest_sha256": digest,
        "status": "running",
        "threads": {
            key: os.getenv(key) for key in ("OPENBLAS_NUM_THREADS", "RAYON_NUM_THREADS")
        },
    }
    envfile = folder / "environment.json"
    envfile.write_text(json.dumps(env, indent=2))
    verifier = QiskitUnitaryVerifier(
        atol=cfg["verification"]["atol"], rtol=cfg["verification"]["rtol"]
    )
    engine = MutationEngine(verifier=verifier)
    adapters = {
        t: QiskitCompilerAdapter(
            CompilationConfig(
                seed_transpiler=42, topology=Topology(t), **cfg["compiler"]
            ),
            verifier,
        )
        for t in cfg["topologies"]
    }
    settings = {
        t: {
            **asdict(adapter.config),
            "num_processes": 1,
            "transpiler_seeds": exp["transpiler_seeds"],
        }
        for t, adapter in adapters.items()
    }
    (folder / "compiler_settings.json").write_text(json.dumps(settings, indent=2))
    print(folder, flush=True)
    summaries = []
    for index, (family, q) in enumerate(inputs):
        seed = exp["root_seed"] + index
        save_qpy(q, folder / "original_circuits" / f"{q.name}.qpy")
        audit = []
        mutations = engine.generate(
            q,
            seed=seed,
            count=exp["compilation_budget"] - 1,
            max_depth=exp["max_mutation_depth"],
            max_attempts=exp["max_generation_attempts"],
            audit=audit,
        )
        candidates = [q] + [m.candidate for m in mutations]
        ids = [fingerprint(c) for c in candidates]
        if len(ids) != len(set(ids)) or any(not m.verification for m in mutations):
            raise ValueError("Invalid mutation stream")
        log_history(folder / "mutation_histories.jsonl", q, seed, audit, ids)
        for topology, adapter in adapters.items():
            context = {
                "circuit_id": q.name,
                "circuit_family": family,
                "number_of_qubits": q.num_qubits,
                "topology": topology,
                "mutation_seed": seed,
            }
            for approach in "ABCD":
                summaries.append(
                    run_arm(
                        folder,
                        adapter,
                        approach,
                        q,
                        candidates,
                        ids,
                        exp,
                        context,
                        audit,
                    )
                )
        print(
            f"{index + 1}/{len(inputs)} {q.name}: {len(mutations)} mutations in {len(audit)} draws",
            flush=True,
        )
    env.update(
        status="complete",
        end_to_end_seconds=perf_counter() - start,
        attempts=sum(s["attempts"] for s in summaries),
        failed_attempts=sum(s["failed_attempts"] for s in summaries),
        shortfalls=sum(bool(s["shortfall_reason"]) for s in summaries),
        no_winner=sum(not s["success"] for s in summaries),
    )
    envfile.write_text(json.dumps(env, indent=2))
    print(
        f"{env['attempts']} compilations, {env['failed_attempts']} failed, {env['shortfalls']} shortfalls, {env['no_winner']} arms without a winner"
    )
    return folder
