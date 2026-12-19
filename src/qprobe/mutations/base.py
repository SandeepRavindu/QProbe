"""Contracts for local edits and independently verified candidates."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from random import Random

from qiskit import QuantumCircuit
from qiskit.circuit import CircuitInstruction

from qprobe.verification import VerificationResult


@dataclass(frozen=True)
class Edit:
    """Replace a contiguous range, or insert at index when remove is zero."""

    index: int
    remove: int
    replacement: tuple[CircuitInstruction, ...]


class MutationStrategy(ABC):
    @abstractmethod
    def propose(self, circuit: QuantumCircuit, rng: Random) -> Edit | None:
        """Read the circuit and propose one edit, or None if unavailable."""


@dataclass(frozen=True)
class MutationRecord:
    strategy_name: str
    operation_indices: tuple[int, ...]
    affected_qubits: tuple[int, ...]
    original_operations: tuple[CircuitInstruction, ...]
    new_operations: tuple[CircuitInstruction, ...]
    random_seed: int


@dataclass(frozen=True)
class MutationResult:
    candidate: QuantumCircuit
    history: tuple[MutationRecord, ...]
    verification: VerificationResult
