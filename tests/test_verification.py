import math

import pytest
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.circuit.library import UnitaryGate
from qiskit.quantum_info import Operator
from qiskit.transpiler import CouplingMap

from qprobe.verification import QiskitUnitaryVerifier, VerificationStatus

verifier = QiskitUnitaryVerifier()
EQ = VerificationStatus.EQUIVALENT
NE = VerificationStatus.NOT_EQUIVALENT
UNKNOWN = VerificationStatus.INCONCLUSIVE


@pytest.mark.parametrize("gate", ["h", "x"])
def test_cancellation(gate):
    circuit = QuantumCircuit(1)
    for _ in range(2):
        getattr(circuit, gate)(0)
    result = verifier.verify_mutation(circuit, QuantumCircuit(1))
    assert result and result.status is EQ
    assert result.atol == result.rtol == 1e-8
    assert result.elapsed_seconds >= 0
    assert "logical" in result.method
    assert result.failure_reason is None


def test_rotation_merging_and_tolerance():
    a, b = QuantumCircuit(1), QuantumCircuit(1)
    a.rz(0.3, 0)
    a.rz(0.5, 0)
    b.rz(0.8, 0)
    assert verifier.verify_mutation(a, b).status is EQ
    b.rz(1e-6, 0)
    assert verifier.verify_mutation(a, b).status is NE
    loose = QiskitUnitaryVerifier(atol=1e-5, rtol=0)
    assert loose.verify_mutation(a, b).status is EQ
    assert QiskitUnitaryVerifier(atol=0, rtol=1e-5).verify_mutation(a, b).status is EQ


@pytest.mark.parametrize("phase", [math.pi, 0.713])
def test_global_phase(phase):
    a, b = QuantumCircuit(1), QuantumCircuit(1, global_phase=phase)
    a.id(0)
    assert verifier.verify_mutation(a, b).status is EQ


def test_distinct_gates_and_relative_phase():
    a, b = QuantumCircuit(1), QuantumCircuit(1)
    a.h(0)
    b.x(0)
    assert verifier.verify_mutation(a, b).status is NE
    z = QuantumCircuit(1)
    z.z(0)
    assert verifier.verify_mutation(z, QuantumCircuit(1)).status is NE


def test_cx_direction():
    a, b = QuantumCircuit(2), QuantumCircuit(2)
    a.cx(0, 1)
    b.cx(1, 0)
    assert verifier.verify_mutation(a, b).status is NE


@pytest.mark.parametrize(
    "check", [verifier.verify_mutation, verifier.verify_transpiled]
)
def test_width(check):
    result = check(QuantumCircuit(2), QuantumCircuit(3))
    assert not result and result.status is NE
    assert "qubit counts" in result.failure_reason
    assert check(QuantumCircuit(9), QuantumCircuit(9)).status is UNKNOWN


def test_limit_and_barriers():
    a = QuantumCircuit(8)
    a.barrier()
    assert verifier.verify_mutation(a, QuantumCircuit(8)).status is EQ


@pytest.mark.parametrize(
    "kind", ["measurement", "reset", "control flow", "unbound", "non-unitary", "delay"]
)
def test_unsupported(kind):
    circuit = QuantumCircuit(1, 1)
    if kind == "measurement":
        circuit.measure(0, 0)
    elif kind == "reset":
        circuit.reset(0)
    elif kind == "control flow":
        with circuit.if_test((circuit.clbits[0], True)):
            circuit.x(0)
    elif kind == "unbound":
        circuit.rx(Parameter("theta"), 0)
    elif kind == "delay":
        circuit.delay(10, 0)
    else:
        for scale in [2.0, 0.5]:
            circuit.append(
                UnitaryGate([[scale, 0], [0, scale]], check_input=False), [0]
            )
    for result in (
        verifier.verify_mutation(circuit, QuantumCircuit(1)),
        verifier.verify_transpiled(QuantumCircuit(1), circuit),
    ):
        assert not result and result.status is UNKNOWN
        assert kind in result.failure_reason.lower()


@pytest.mark.parametrize("routed", [False, True])
def test_layout_correction(routed):
    original = QuantumCircuit(3)
    original.h(0)
    original.cx(0, 1)
    original.x(2)
    compiled = transpile(
        original,
        initial_layout=[2, 0, 1],
        coupling_map=CouplingMap.from_line(3) if routed else CouplingMap.from_full(3),
        routing_method="basic",
        optimization_level=0,
        seed_transpiler=42,
    )
    assert compiled.layout.initial_index_layout() == [2, 0, 1]
    assert (compiled.layout.routing_permutation() != [0, 1, 2]) == routed
    assert verifier.verify_mutation(original, compiled).status is NE
    snapshot = compiled.copy()
    result = verifier.verify_transpiled(original, compiled)
    assert result.status is EQ and "layout-aware" in result.method
    assert compiled == snapshot
    compiled.x(1)
    assert verifier.verify_transpiled(original, compiled).status is NE


def test_backend_failure(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("comparison failed")

    monkeypatch.setattr(Operator, "equiv", fail)
    result = verifier.verify_mutation(QuantumCircuit(1), QuantumCircuit(1))
    assert not result and result.status is UNKNOWN
    assert "comparison failed" in result.failure_reason


@pytest.mark.parametrize("invalid", [-1, math.inf, math.nan])
def test_invalid_tolerances(invalid):
    with pytest.raises(ValueError):
        QiskitUnitaryVerifier(atol=invalid)
