from math import pi
from random import Random
from unittest.mock import Mock

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.quantum_info import Operator

from qprobe.mutations import (
    CommutationMutation,
    IdentityInsertionMutation,
    MutationEngine,
    RotationSplittingMutation,
    circuit_fingerprint,
)
from qprobe.verification import QiskitUnitaryVerifier, VerificationStatus


def single(strategy, circuit, seed=42):
    return MutationEngine((strategy,)).generate(circuit, seed=seed, max_attempts=1)


@pytest.mark.parametrize(
    "first,second,allowed",
    [
        ("z", "cx", True),
        ("x", "cx", True),
        ("x", "z", False),
        ("h", "z", False),
        ("h", "x", True),
    ],
)
def test_commutation(first, second, allowed):
    q = QuantumCircuit(2, global_phase=0.41)
    getattr(q, first)(int(first == "x" and second == "cx"))
    if second == "cx":
        q.cx(0, 1)
    else:
        getattr(q, second)(int(second == "x"))
    out = single(CommutationMutation(), q)
    assert bool(out) == allowed
    if allowed:
        assert list(out[0].candidate.data) == list(reversed(q.data))
        assert out[0].candidate.global_phase == q.global_phase


def test_priority_and_unavailable():
    q = QuantumCircuit(3)
    q.h(2)
    q.z(0)
    q.cx(0, 1)
    (result,) = single(CommutationMutation(), q)
    assert result.history[0].operation_indices == (1, 2)
    assert not single(RotationSplittingMutation(), q)
    assert not single(IdentityInsertionMutation(), QuantumCircuit())
    q.rx(Parameter("a"), 1)
    assert not single(RotationSplittingMutation(), q)
    q = QuantumCircuit(1)
    q.z(0)
    q.barrier()
    q.s(0)
    assert not single(CommutationMutation(), q)


def test_identity_locations():
    q = QuantumCircuit(3)
    q.z(0)
    q.y(1)
    results = MutationEngine((IdentityInsertionMutation(),)).generate(
        q, seed=4, count=36, max_attempts=500
    )
    locations = set()
    for result in results:
        (rec,) = result.history
        (i,) = rec.operation_indices
        a, b = rec.new_operations
        assert a == b and not rec.original_operations
        assert list(result.candidate.data) == list(q.data[:i]) + [a, b] + list(
            q.data[i:]
        )
        locations.add((i, a.operation.name, rec.affected_qubits))
    for i in range(3):
        assert (i, "h", (1,)) in locations
        assert (i, "x", (2,)) in locations
        assert (i, "cx", (0, 2)) in locations
    assert (
        len(results) == len({circuit_fingerprint(r.candidate) for r in results}) == 36
    )
    assert (
        len(
            MutationEngine((IdentityInsertionMutation(),)).generate(
                QuantumCircuit(1), seed=1, count=5, max_attempts=20
            )
        )
        == 2
    )


@pytest.mark.parametrize("axis", ["rx", "ry", "rz"])
@pytest.mark.parametrize("angle", [0.3, -0.7, 0, 3 * pi])
def test_rotation(axis, angle):
    q = QuantumCircuit(2)
    q.h(0)
    getattr(q, axis)(angle, 1)
    q.x(1)
    (result,) = single(RotationSplittingMutation(), q)
    a, b, c, d = result.candidate.data
    assert a == q.data[0] and d == q.data[2]
    assert b.qubits == c.qubits == q.data[1].qubits
    assert b.operation.name == c.operation.name == axis
    x, y = b.operation.params[0], c.operation.params[0]
    assert x + y == pytest.approx(angle)
    if angle:
        assert 0.2 <= x / angle <= 0.8
    else:
        assert x == y == 0


def test_depth_reproducibility_and_original_reference():
    q = QuantumCircuit(2)
    q.rx(0.3, 0)
    q.cx(0, 1)
    verifier = Mock(wraps=QiskitUnitaryVerifier())
    engine = MutationEngine(verifier=verifier)

    def run():
        return engine.generate(q, seed=16, count=15, max_depth=3, max_attempts=30)

    first, second = run(), run()
    assert {len(r.history) for r in first} == {1, 2, 3}
    assert [(r.history, r.candidate) for r in first] == [
        (r.history, r.candidate) for r in second
    ]
    assert all(call.args[0] is q for call in verifier.verify_mutation.call_args_list)
    assert verifier.verify_mutation.call_count >= 2 * sum(len(r.history) for r in first)
    for depth in (0, 4):
        with pytest.raises(ValueError):
            engine.generate(q, seed=0, max_depth=depth)


@pytest.mark.parametrize(
    "status", [VerificationStatus.INCONCLUSIVE, VerificationStatus.NOT_EQUIVALENT]
)
def test_rejection_limit(status):
    verifier = Mock()
    verifier.verify_mutation.return_value.status = status
    engine = MutationEngine((IdentityInsertionMutation(),), verifier)
    assert engine.generate(QuantumCircuit(1), seed=2, max_attempts=4) == []
    assert verifier.verify_mutation.call_count == 4


def test_fingerprint():
    def build(angle=1.0, wire=0, phase=0, reverse=False):
        q = QuantumCircuit(2, global_phase=phase)
        q.rx(angle, wire)
        q.z(1)
        if reverse:
            q.data = list(reversed(q.data))
        return circuit_fingerprint(q)

    assert build() == build()
    assert (
        len(
            {
                build(),
                build(angle=1.0000000001),
                build(wire=1),
                build(phase=0.1),
                build(reverse=True),
            }
        )
        == 5
    )


@pytest.mark.parametrize(
    "strategy",
    [CommutationMutation(), IdentityInsertionMutation(), RotationSplittingMutation()],
    ids=lambda s: type(s).__name__,
)
@pytest.mark.parametrize("seed", range(100))
def test_random_equivalence(strategy, seed):
    rng = Random(seed)
    q = QuantumCircuit(rng.randint(2, 4), global_phase=rng.uniform(0, 2 * pi))
    for _ in range(rng.randint(1, 8)):
        a, b = rng.sample(range(q.num_qubits), 2)
        if rng.random() < 0.5:
            q.cx(a, b)
        else:
            rng.choice([q.h, q.s, q.x, q.y])(a)
    rng.choice([q.rx, q.ry, q.rz])(rng.uniform(-10, 10), b)
    q.z(a)
    q.cx(a, b)
    before = q.copy()
    (result,) = single(strategy, q, seed)
    assert q == before and result.candidate is not q
    assert result.verification.status is VerificationStatus.EQUIVALENT
    assert result.candidate.global_phase == q.global_phase
    assert circuit_fingerprint(q) != circuit_fingerprint(result.candidate)
    assert result.history[0].strategy_name == type(strategy).__name__
    assert np.allclose(
        Operator(q).data, Operator(result.candidate).data, atol=1e-10, rtol=1e-10
    )
