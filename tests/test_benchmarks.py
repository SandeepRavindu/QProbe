import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from subprocess import run

import pytest
from qiskit import qpy
from qiskit.circuit import Gate
from qiskit.circuit.library import QFTGate
from qiskit.quantum_info import Clifford, Operator

from qprobe.benchmarks import generate_benchmarks, main_benchmarks
from qprobe.mutations import circuit_fingerprint

ROOT = Path(__file__).resolve().parents[1] / "benchmarks"


def rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def load(path):
    with path.open("rb") as stream:
        (circuit,) = qpy.load(stream)
    return circuit


def test_cohort_design():
    circuits = main_benchmarks()
    assert len(circuits) == 30
    assert len({circuit_fingerprint(b.circuit) for b in circuits}) == 30
    families = ("clifford", "rotation_entangling", "qft", "qaoa", "hardware_efficient")
    assert Counter((b.family, b.circuit.num_qubits) for b in circuits) == {
        (family, n): 2 for family in families for n in (4, 6, 8)
    }
    for b in circuits:
        if b.family == "clifford":
            Clifford(b.circuit)


def test_saved_circuits():
    folder = ROOT / "main"
    manifest = folder / "benchmark_manifest.csv"
    records = rows(manifest)
    assert len(records) == len(list(folder.glob("*.qpy"))) == 30
    assert len({r["structural_fingerprint"] for r in records}) == 30
    assert (
        hashlib.sha256(manifest.read_bytes()).hexdigest()
        == (folder / "benchmark_manifest.csv.sha256").read_text().split()[0]
    )
    for record, item in zip(records, main_benchmarks(), strict=True):
        path = folder / record["file_path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == record["qpy_sha256"]
        q = load(path)
        assert q.name == record["circuit_id"] == item.circuit.name
        assert q.num_qubits == int(record["number_of_qubits"])
        assert not q.parameters and not q.num_ancillas and not q.num_clbits
        assert all(isinstance(inst.operation, Gate) for inst in q.data)
        assert Operator(q).is_unitary()
        assert circuit_fingerprint(q) == circuit_fingerprint(item.circuit)
        assert int(record["gate_count"]) == q.size()
        assert int(record["two_qubit_gate_count"]) == sum(
            len(inst.qubits) == 2 for inst in q.data
        )
        assert int(record["depth"]) == q.depth()
        assert json.loads(record["gate_frequencies"]) == q.count_ops()
        assert item.seed == int(record["generation_seed"])


def test_qft_bit_order():
    for n in (4, 6, 8):
        swapped, plain = [
            item.circuit
            for item in main_benchmarks()
            if item.family == "qft" and item.circuit.num_qubits == n
        ]
        assert Operator(swapped).equiv(Operator(QFTGate(n)))
        assert not Operator(swapped).equiv(Operator(plain))
        for i in range(n // 2):
            plain.swap(i, n - 1 - i)
        assert Operator(swapped).equiv(Operator(plain))


def test_reproducibility_and_freeze(tmp_path):
    folder = tmp_path / "main"
    run(["qprobe", "generate-benchmarks", "--output", str(folder)], check=True)
    manifest = generate_benchmarks(folder)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == {
        p.name: p.read_bytes() for p in (ROOT / "main").iterdir()
    }
    manifest.write_text("changed")
    with pytest.raises(ValueError, match="frozen"):
        generate_benchmarks(folder)
    assert manifest.read_text() == "changed"


def test_diagnostics_separate(tmp_path):
    manifest = generate_benchmarks(tmp_path / "diagnostics", diagnostic=True)
    assert manifest.read_bytes() == (ROOT / "diagnostics" / manifest.name).read_bytes()
    cases = rows(manifest)
    assert {r["circuit_id"] for r in cases} == {
        "diagnostic_commutation",
        "diagnostic_identity",
    }
    assert not {r["circuit_id"] for r in cases}.intersection(
        r["circuit_id"] for r in rows(ROOT / "main" / "benchmark_manifest.csv")
    )
    commute, identity = [load(manifest.parent / r["file_path"]) for r in cases]
    assert Operator(identity).equiv(Operator.from_label("II"))
    reversed_order = commute.copy()
    reversed_order.data = list(reversed(commute.data))
    assert Operator(commute).equiv(Operator(reversed_order))
