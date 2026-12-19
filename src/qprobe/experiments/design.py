"""Paired compilation design and deterministic selection."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from qprobe.compilers import CompilationResult, Topology
from qprobe.verification import VerificationStatus


def load_config(path: Path, smoke: bool) -> dict:
    cfg = yaml.safe_load(path.read_text())
    exp = cfg["experiment"]
    budget = exp["compilation_budget"]
    seeds = exp.get("transpiler_seeds", list(range(42, 62)))
    if type(budget) is not int or type(exp["root_seed"]) is not int:
        raise ValueError("Budget and root seed must be integers")
    if not 1 <= budget <= len(seeds) or seeds[0] != 42 or len(set(seeds)) != len(seeds):
        raise ValueError("Require distinct seeds starting at 42 covering the budget")
    if any(type(seed) is not int or seed < 0 for seed in seeds):
        raise ValueError("Expected nonnegative integer seeds")
    if (
        type(exp["max_generation_attempts"]) is not int
        or type(exp["max_mutation_depth"]) is not int
    ):
        raise ValueError("Generation limit and depth must be integers")
    if exp["max_generation_attempts"] < 0 or not 1 <= exp["max_mutation_depth"] <= 3:
        raise ValueError("Invalid generation limit or depth")
    if cfg["objective"] != {
        "primary": "two_qubit_count",
        "secondary": "depth",
        "tertiary": "total_gate_count",
    }:
        raise ValueError("Unsupported objective")
    if cfg["verification"]["max_qubits"] != 8:
        raise ValueError("The current verifier supports an eight-qubit limit")
    if set(cfg["topologies"]) != set(Topology) or len(cfg["topologies"]) != 2:
        raise ValueError("Both topologies are required exactly once")
    if cfg["compiler"]["qubits_initially_zero"] is not False:
        raise ValueError("Full-unitary experiments require qubits_initially_zero=false")
    if not exp["name"].replace("_", "").isalnum():
        raise ValueError("Invalid experiment name")
    if smoke:
        budget = min(3, budget)
    exp["smoke"] = smoke
    exp["compilation_budget"] = budget
    exp["transpiler_seeds"] = seeds[:budget]
    return cfg


@dataclass(frozen=True)
class Slot:
    number: int
    candidate_index: int
    seed: int


def schedule(approach: str, seeds: list[int], available: int) -> list[Slot]:
    """Index zero always means the original logical circuit."""
    if approach not in ("A", "B", "C", "D"):
        raise ValueError("Unknown approach")
    mutated = approach in ("C", "D")
    limit = 1 if approach == "A" else len(seeds)
    if mutated:
        limit = min(limit, available + 1)
    return [
        Slot(i + 1, i if mutated else 0, seed if approach in ("B", "D") else seeds[0])
        for i, seed in enumerate(seeds[:limit])
    ]


def eligible(result: CompilationResult) -> bool:
    return (
        result.success
        and result.equivalence is not None
        and result.equivalence.status is VerificationStatus.EQUIVALENT
        and result.compiled_circuit is not None
        and result.metrics is not None
    )


def best_index(results: list[CompilationResult]) -> int | None:
    def score(i):
        m = results[i].metrics
        return m.two_qubit_gate_count, m.circuit_depth, m.total_gate_count

    return min(
        (i for i, r in enumerate(results) if eligible(r)), key=score, default=None
    )


def shortfall(audit, missing: int) -> str:
    if not missing:
        return ""
    counts = Counter(a.outcome for a in audit)
    cause = (
        "no applicable edit"
        if audit and not audit[-1].history
        else "generation limit reached"
    )
    return f"{missing} missing: {cause}; {dict(counts)}"
