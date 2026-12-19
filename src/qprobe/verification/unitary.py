"""Small-circuit verification by dense operator comparison."""

from dataclasses import dataclass
from math import isfinite
from time import perf_counter

from qiskit import QuantumCircuit
from qiskit.circuit import Barrier, ControlFlowOp, Gate, Measure, Reset
from qiskit.quantum_info import Operator

from .base import EquivalenceVerifier, VerificationResult, VerificationStatus

MAX_QUBITS = 8


def validate_unitary_input(circuit: QuantumCircuit) -> None:
    """Reject unsupported instructions before composition or optimization can hide them."""
    if not isinstance(circuit, QuantumCircuit):
        raise TypeError("Expected a QuantumCircuit")
    if circuit.num_qubits > MAX_QUBITS:
        raise ValueError("Verification is limited to 8 qubits")
    if circuit.parameters:
        raise ValueError("Unbound parameters")
    for item in circuit.data:
        op = item.operation
        if isinstance(op, Measure):
            raise TypeError("Measurement is unsupported")
        if isinstance(op, Reset):
            raise TypeError("Reset is unsupported")
        if isinstance(op, ControlFlowOp) or getattr(op, "condition", None) is not None:
            raise ValueError("Classical conditions and control flow are unsupported")
        if isinstance(op, Barrier):
            continue
        if item.clbits or not isinstance(op, Gate):
            raise ValueError(f"Unsupported non-gate instruction: {op.name}")
        # Qiskit to_gate() wraps its definition in a generic Gate. A unitary
        # product alone cannot establish that every suboperation is supported.
        if (
            op.base_class is Gate or not op.base_class.__module__.startswith("qiskit.")
        ) and op.definition is not None:
            validate_unitary_input(op.definition)
        # Check individual gates so two invalid matrices cannot cancel out.
        _check_unitary(Operator(op), op.name)


def _check_unitary(operator: Operator, name: str) -> None:
    if not operator.is_unitary(atol=1e-8, rtol=1e-8):
        raise ValueError(f"Non-unitary operation: {name}")


@dataclass(frozen=True)
class QiskitUnitaryVerifier(EquivalenceVerifier):
    atol: float = 1e-8
    rtol: float = 1e-8

    def __post_init__(self) -> None:
        for value in (self.atol, self.rtol):
            if not isfinite(value) or value < 0:
                raise ValueError("Tolerances must be finite and nonnegative")

    def verify_mutation(
        self, original: QuantumCircuit, mutated: QuantumCircuit
    ) -> VerificationResult:
        return self._verify(original, mutated, layout_aware=False)

    def verify_transpiled(
        self, original: QuantumCircuit, compiled: QuantumCircuit
    ) -> VerificationResult:
        return self._verify(original, compiled, layout_aware=True)

    def _verify(
        self, original: QuantumCircuit, candidate: QuantumCircuit, *, layout_aware: bool
    ) -> VerificationResult:
        start = perf_counter()
        method = (
            "Operator.equiv (layout-aware)"
            if layout_aware
            else "Operator.equiv (logical)"
        )

        def result(
            status: VerificationStatus, reason: str | None = None
        ) -> VerificationResult:
            return VerificationResult(
                status, method, perf_counter() - start, self.atol, self.rtol, reason
            )

        stage = "original"
        try:
            validate_unitary_input(original)
            stage = "candidate"
            validate_unitary_input(candidate)
            if original.num_qubits != candidate.num_qubits:
                return result(
                    VerificationStatus.NOT_EQUIVALENT, "Different qubit counts"
                )
            stage = "operator construction"
            left = Operator(original)
            right = (
                Operator.from_circuit(candidate)
                if layout_aware
                else Operator(candidate)
            )
            _check_unitary(left, "original")
            _check_unitary(right, "candidate")
            stage = "comparison"
            if left.equiv(right, atol=self.atol, rtol=self.rtol):
                return result(VerificationStatus.EQUIVALENT)
            return result(
                VerificationStatus.NOT_EQUIVALENT,
                "Operators differ even after allowing global phase",
            )
        except Exception as exc:  # noqa: BLE001
            # Qiskit and custom gates can raise different backend exceptions.
            return result(
                VerificationStatus.INCONCLUSIVE, f"{stage}: {type(exc).__name__}: {exc}"
            )
