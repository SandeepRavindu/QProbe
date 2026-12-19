"""Dataset integrity checks and experiment artifacts."""

import csv
import hashlib
import json
from pathlib import Path

from qiskit import qpy

from qprobe.mutations import circuit_fingerprint


def fingerprint(q):
    return hashlib.sha256(repr(circuit_fingerprint(q)).encode()).hexdigest()


def cohort(folder: Path):
    manifest = folder / "benchmark_manifest.csv"
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    if digest != (folder / "benchmark_manifest.csv.sha256").read_text().split()[0]:
        raise ValueError("Manifest checksum mismatch")
    with manifest.open(newline="") as f:
        records = list(csv.DictReader(f))
    if len(records) != 30 or len({r["structural_fingerprint"] for r in records}) != 30:
        raise ValueError("Expected the 30 distinct frozen benchmarks")
    circuits = []
    for row in records:
        path = folder / row["file_path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["qpy_sha256"]:
            raise ValueError(f"QPY checksum mismatch: {path}")
        with path.open("rb") as f:
            (q,) = qpy.load(f)
        if (
            q.name != row["circuit_id"]
            or fingerprint(q) != row["structural_fingerprint"]
        ):
            raise ValueError(f"Unexpected circuit: {path}")
        circuits.append((row["circuit_family"], q))
    return digest, circuits


def save_qpy(q, path):
    with path.open("xb") as f:
        qpy.dump(q, f)
    with path.open("rb") as f:
        (restored,) = qpy.load(f)
    if fingerprint(restored) != fingerprint(q):
        raise ValueError(f"QPY structure changed: {path}")
    if q.layout is not None:
        for attr in (
            "initial_index_layout",
            "routing_permutation",
            "final_index_layout",
        ):
            if getattr(q.layout, attr)() != getattr(restored.layout, attr)():
                raise ValueError(f"QPY layout changed: {path}")


def write_rows(path, rows):
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        if f.tell() == 0:
            writer.writeheader()
        writer.writerows(rows)


def operation_record(q, item):
    return {
        "name": item.operation.name,
        "qubits": [q.find_bit(w).index for w in item.qubits],
        "params": [float(p) for p in item.operation.params],
    }


def log_history(path, q, seed, audit, ids):
    accepted = 0
    with path.open("a", encoding="utf-8") as f:
        for number, trial in enumerate(audit, 1):
            if trial.outcome == "accepted":
                accepted += 1
            edits = [
                {
                    "strategy": r.strategy_name,
                    "operation_indices": r.operation_indices,
                    "affected_qubits": r.affected_qubits,
                    "random_seed": r.random_seed,
                    "original_operations": [
                        operation_record(q, i) for i in r.original_operations
                    ],
                    "new_operations": [
                        operation_record(q, i) for i in r.new_operations
                    ],
                }
                for r in trial.history
            ]
            entry = {
                "circuit_id": q.name,
                "mutation_seed": seed,
                "generation_attempt": number,
                "candidate_id": ids[accepted] if trial.outcome == "accepted" else None,
                "outcome": trial.outcome,
                "failure_reason": trial.reason,
                "generation_seconds": trial.generation_seconds,
                "verification_seconds": trial.verification_seconds,
                "history": edits,
            }
            f.write(json.dumps(entry) + "\n")
