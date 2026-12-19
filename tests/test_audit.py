"""Regression tests for audit findings and optional archived replay."""

import json
from pathlib import Path

import numpy as np
import pytest
from qiskit import QuantumCircuit, transpile
from qiskit.circuit.library import UnitaryGate
from qiskit.quantum_info import Operator
from qiskit.transpiler import CouplingMap

from qprobe.compilers import CompilationConfig, QiskitCompilerAdapter
from qprobe.experiments.storage import fingerprint
from qprobe.reporting.discoveries import load, replay
from qprobe.verification import QiskitUnitaryVerifier, VerificationStatus

ARCHIVE = (
    Path(__file__).resolve().parents[1]
    / "results/qprobe_poc_full_20261219T183747131324Z"
)


def test_composite_definition_distinguishes_same_named_gates():
    def wrapped(gate):
        inner = QuantumCircuit(1, name="custom")
        getattr(inner, gate)(0)
        outer = QuantumCircuit(1)
        outer.append(inner.to_gate(), [0])
        return outer

    assert fingerprint(wrapped("x")) != fingerprint(wrapped("z"))
    assert fingerprint(wrapped("x")) == fingerprint(wrapped("x"))


def test_invalid_components_cannot_cancel_before_validation():
    inner = QuantumCircuit(1)
    for scale in (2, 0.5):
        inner.append(UnitaryGate(np.eye(2) * scale, check_input=False), [0])
    outer = QuantumCircuit(1)
    outer.append(inner.to_gate(), [0])
    ref = QuantumCircuit(1)
    check = QiskitUnitaryVerifier().verify_mutation(ref, outer)
    assert check.status is VerificationStatus.INCONCLUSIVE
    for q in (inner, outer):
        result = QiskitCompilerAdapter(CompilationConfig(42)).compile(
            ref, input_id="bad", candidate=q
        )
        assert not result and "Non-unitary" in result.failure_reason
        assert result.compiled_circuit is None


def _basis_indices(positions):
    """Map little-endian logical basis indices to physical wire order."""
    return [
        sum(((i >> j) & 1) << p for j, p in enumerate(positions))
        for i in range(1 << len(positions))
    ]


def _independent_check(original, compiled):
    layout = compiled.layout
    rows = _basis_indices(layout.final_index_layout())
    columns = _basis_indices(layout.initial_index_layout())
    matrix = Operator(compiled).data[np.ix_(rows, columns)]
    phase = np.vdot(original, matrix)
    assert abs(phase) > 0
    np.testing.assert_allclose(
        original, matrix * phase.conjugate() / abs(phase), rtol=0, atol=1e-10
    )


@pytest.mark.skipif(not ARCHIVE.exists(), reason="Historical QPY bundle is outside Git")
@pytest.mark.parametrize("rank", range(1, 6))
def test_reproduce_archived_discovery(rank):
    (case,) = (ARCHIVE / "analysis/discoveries").glob(f"{rank:02}_*")
    info = json.loads((case / "discovery.json").read_text())
    original = load(case / "original.qpy")
    mutated = load(case / "mutated.qpy")
    assert fingerprint(replay(original, info["mutation"])) == fingerprint(mutated)
    unitary = Operator(original).data
    np.testing.assert_allclose(unitary, Operator(mutated).data, rtol=0, atol=1e-10)
    config = info["compiler"].copy()
    topology = config.pop("topology")
    config.pop("transpiler_seeds")
    make_map = CouplingMap.from_line if topology == "linear" else CouplingMap.from_full
    scores = {}
    for label in ("standard", "multi_seed", "improved"):
        saved = load(case / f"{label}.qpy")
        config["seed_transpiler"] = info["seeds"][label]
        fresh = transpile(
            mutated if label == "improved" else original,
            coupling_map=make_map(original.num_qubits),
            **config,
        )
        assert fingerprint(fresh) == fingerprint(saved)
        for op in ("initial_index_layout", "routing_permutation", "final_index_layout"):
            assert getattr(saved.layout, op)() == getattr(fresh.layout, op)()
        for circuit in (fresh, saved):
            _independent_check(unitary, circuit)
        scores[label] = (
            sum(len(i.qubits) == 2 for i in fresh.data),
            fresh.depth(),
            fresh.size(),
        )
        assert scores[label] == tuple(
            info["scores"][label][key]
            for key in ("two_qubit_gate_count", "circuit_depth", "total_gate_count")
        )
    assert scores["improved"] < scores["multi_seed"]


def test_valid_basis_name_does_not_authorize_another_gate(monkeypatch):
    from qiskit.circuit import Gate

    fake = QuantumCircuit(1)
    fake.append(Gate("x", 1, []), [0])
    monkeypatch.setattr("qiskit.transpile", lambda *args, **kwargs: fake)
    result = QiskitCompilerAdapter(CompilationConfig(42)).compile(
        QuantumCircuit(1), input_id="fake"
    )
    assert not result and "basis" in result.failure_reason


def test_control_target_and_reversed_pair_rules():
    from random import Random

    from qprobe.mutations import CommutationMutation

    for gate, wire, expected in [
        ("z", 0, True),
        ("x", 1, True),
        ("x", 0, False),
        ("z", 1, False),
    ]:
        q = QuantumCircuit(2)
        q.cx(0, 1)
        getattr(q, gate)(wire)
        edit = CommutationMutation().propose(q, Random(3))
        assert (edit is not None) == expected
        if edit:
            assert edit.replacement[1].qubits == tuple(q.qubits)


@pytest.mark.skipif(not ARCHIVE.exists(), reason="Historical QPY bundle is outside Git")
def test_reproduce_archived_report(tmp_path, monkeypatch):
    import sys

    from qprobe.cli import main

    output = tmp_path / "report"
    monkeypatch.setattr(
        sys, "argv", ["qprobe", "report", str(ARCHIVE), "--output", str(output)]
    )
    main()
    for filename in (
        "analysis_summary.csv",
        "strategy_summary.csv",
        "per_circuit_comparison.csv",
        "audit.json",
    ):
        assert (output / filename).read_bytes() == (
            ARCHIVE / "analysis" / filename
        ).read_bytes()
    assert json.loads((output / "replay_failures.json").read_text()) == []
    assert len(list((output / "discoveries").glob("*/discovery.json"))) == 5
