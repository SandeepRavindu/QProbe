"""Exact local rewrite rules for logical circuits."""

from itertools import pairwise
from math import isfinite
from random import Random

from qiskit import QuantumCircuit
from qiskit.circuit import CircuitInstruction, Gate
from qiskit.circuit.library import (
    CXGate,
    CZGate,
    HGate,
    PhaseGate,
    RXGate,
    RYGate,
    RZGate,
    SdgGate,
    SGate,
    TdgGate,
    TGate,
    XGate,
    YGate,
    ZGate,
)

from .base import Edit, MutationStrategy

_X = {XGate, RXGate}
_Y = {YGate, RYGate}
_Z = {ZGate, RZGate, PhaseGate, SGate, SdgGate, TGate, TdgGate, CZGate}


def _overlap_commutes(a: CircuitInstruction, b: CircuitInstruction) -> bool:
    """Conservative algebraic rules. Never discard a relative minus sign."""
    left, right = a.operation.base_class, b.operation.base_class
    if any(left in axis and right in axis for axis in (_X, _Y, _Z)):
        return True
    if left is CXGate and right is CXGate:
        return a.qubits[0] != b.qubits[1] and a.qubits[1] != b.qubits[0]
    if right is CXGate:
        a, b = b, a
        left, right = right, left
    if left is CXGate:
        target = a.qubits[1]
        return (right in _Z and target not in b.qubits) or (
            right in _X and b.qubits == (target,)
        )
    return False


class CommutationMutation(MutationStrategy):
    def propose(self, circuit: QuantumCircuit, rng: Random) -> Edit | None:
        overlap, disjoint = [], []
        for i, (a, b) in enumerate(pairwise(circuit.data)):
            if not isinstance(a.operation, Gate) or not isinstance(b.operation, Gate):
                continue
            if a == b:
                continue
            if set(a.qubits).isdisjoint(b.qubits):
                disjoint.append(i)
            elif _overlap_commutes(a, b):
                overlap.append(i)
        if not (overlap or disjoint):
            return None
        i = rng.choice(overlap or disjoint)
        return Edit(i, 2, (circuit.data[i + 1], circuit.data[i]))


class IdentityInsertionMutation(MutationStrategy):
    def propose(self, circuit: QuantumCircuit, rng: Random) -> Edit | None:
        if not circuit.num_qubits:
            return None
        gates = [HGate, XGate]
        if circuit.num_qubits >= 2:
            gates.append(CXGate)
        gate = rng.choice(gates)()
        wires = tuple(rng.sample(circuit.qubits, gate.num_qubits))
        item = CircuitInstruction(gate, wires)
        return Edit(rng.randrange(len(circuit.data) + 1), 0, (item, item))


class RotationSplittingMutation(MutationStrategy):
    def propose(self, circuit: QuantumCircuit, rng: Random) -> Edit | None:
        choices = []
        for i, item in enumerate(circuit.data):
            gate = item.operation
            if (
                gate.base_class in (RXGate, RYGate, RZGate)
                and not gate.is_parameterized()
            ):
                angle = float(gate.params[0])
                if isfinite(angle):
                    choices.append((i, item, angle))
        if not choices:
            return None
        i, item, angle = rng.choice(choices)
        first = angle * rng.uniform(0.2, 0.8)
        gate_type = item.operation.base_class
        return Edit(
            i,
            1,
            tuple(
                item.replace(operation=gate_type(value, label=item.operation.label))
                for value in (first, angle - first)
            ),
        )
