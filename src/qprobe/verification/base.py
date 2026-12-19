"""Contracts for circuit verification."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum

from qiskit import QuantumCircuit


class VerificationStatus(StrEnum):
    EQUIVALENT = "EQUIVALENT"
    NOT_EQUIVALENT = "NOT_EQUIVALENT"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class VerificationResult:
    status: VerificationStatus
    method: str
    elapsed_seconds: float
    atol: float
    rtol: float
    failure_reason: str | None = None

    def __bool__(self) -> bool:
        return self.status is VerificationStatus.EQUIVALENT


class EquivalenceVerifier(ABC):
    @abstractmethod
    def verify_mutation(
        self, original: QuantumCircuit, mutated: QuantumCircuit
    ) -> VerificationResult:
        """Compare logical circuits in wire order."""

    @abstractmethod
    def verify_transpiled(
        self, original: QuantumCircuit, compiled: QuantumCircuit
    ) -> VerificationResult:
        """Compare a logical circuit with its layout-corrected compilation."""
