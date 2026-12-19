"""Bounded candidate generation and structural deduplication."""

from dataclasses import dataclass
from random import Random
from time import perf_counter

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import Gate

from qprobe.verification import (
    EquivalenceVerifier,
    QiskitUnitaryVerifier,
    VerificationStatus,
)

from .base import Edit, MutationRecord, MutationResult, MutationStrategy
from .strategies import (
    CommutationMutation,
    IdentityInsertionMutation,
    RotationSplittingMutation,
)


def _parameter(value):
    if isinstance(value, np.ndarray):
        return (value.dtype.str, value.shape, value.tobytes())
    if isinstance(value, (float, int, np.number)):
        return value
    return repr(value)


def circuit_fingerprint(circuit: QuantumCircuit) -> tuple:
    """Hashable ordered structure, independent of circuit names and metadata."""
    operations = []
    for item in circuit.data:
        op = item.operation
        # Keep existing keys stable for standard gates in the frozen cohort.
        parameters = tuple(_parameter(p) for p in op.params)
        if (
            isinstance(op, Gate)
            and (
                op.base_class is Gate
                or not op.base_class.__module__.startswith("qiskit.")
            )
            and op.definition is not None
        ):
            parameters += (("definition", circuit_fingerprint(op.definition)),)
        operations.append(
            (
                op.base_class,
                op.name,
                getattr(op, "ctrl_state", None),
                parameters,
                tuple(circuit.find_bit(q).index for q in item.qubits),
                tuple(circuit.find_bit(c).index for c in item.clbits),
            )
        )
    return (
        circuit.num_qubits,
        circuit.num_clbits,
        circuit.global_phase,
        tuple(operations),
    )


def _apply(circuit: QuantumCircuit, edit: Edit, name: str, seed: int) -> MutationRecord:
    start, stop = edit.index, edit.index + edit.remove
    if not 0 <= start <= stop <= len(circuit.data):
        raise ValueError("Invalid edit range")
    data = list(circuit.data)
    old = tuple(data[start:stop])
    wires = {
        circuit.find_bit(q).index
        for item in old + edit.replacement
        for q in item.qubits
    }
    data[start:stop] = edit.replacement
    circuit.data = data
    return MutationRecord(
        name,
        tuple(range(start, stop)) or (start,),
        tuple(sorted(wires)),
        old,
        edit.replacement,
        seed,
    )


@dataclass(frozen=True)
class GenerationAttempt:
    outcome: str
    generation_seconds: float
    verification_seconds: float
    history: tuple[MutationRecord, ...]
    reason: str | None


class MutationEngine:
    def __init__(
        self,
        strategies: tuple[MutationStrategy, ...] | None = None,
        verifier: EquivalenceVerifier | None = None,
    ):
        self.strategies = (
            strategies
            if strategies is not None
            else (
                CommutationMutation(),
                IdentityInsertionMutation(),
                RotationSplittingMutation(),
            )
        )
        if not self.strategies:
            raise ValueError("At least one strategy is required")
        self.verifier = verifier if verifier is not None else QiskitUnitaryVerifier()

    def _step(self, candidate: QuantumCircuit, rng: Random) -> MutationRecord | None:
        strategies = list(self.strategies)
        rng.shuffle(strategies)
        for strategy in strategies:
            step_seed = rng.getrandbits(64)
            edit = strategy.propose(candidate, Random(step_seed))
            if edit is not None:
                return _apply(candidate, edit, type(strategy).__name__, step_seed)
        return None

    def generate(
        self,
        original: QuantumCircuit,
        *,
        seed: int,
        count: int = 1,
        max_depth: int = 1,
        max_attempts: int = 100,
        audit: list[GenerationAttempt] | None = None,
    ) -> list[MutationResult]:
        """Return up to count unique candidates. Each attempt starts from the original."""
        if not 1 <= max_depth <= 3 or count < 0 or max_attempts < 0:
            raise ValueError("Depth must be 1–3 and limits must be nonnegative")
        if original.parameters or not original.num_qubits:
            return []
        rng = Random(seed)
        results = []
        seen = {circuit_fingerprint(original)}
        for _ in range(max_attempts):
            if len(results) >= count:
                break
            start = perf_counter()
            candidate = original.copy()
            history = []
            verification_seconds = 0.0
            reason = None
            for _ in range(rng.randint(1, max_depth)):
                record = self._step(candidate, rng)
                if record is None:
                    outcome = "unavailable"
                    reason = "No applicable strategy"
                    break
                history.append(record)
                verification = self.verifier.verify_mutation(original, candidate)
                if audit is not None:
                    verification_seconds += verification.elapsed_seconds
                if verification.status is not VerificationStatus.EQUIVALENT:
                    outcome = verification.status.value
                    reason = verification.failure_reason
                    break
            else:
                key = circuit_fingerprint(candidate)
                if key in seen:
                    outcome = "duplicate"
                else:
                    outcome = "accepted"
                    seen.add(key)
                    results.append(
                        MutationResult(candidate, tuple(history), verification)
                    )
            if audit is not None:
                audit.append(
                    GenerationAttempt(
                        outcome,
                        perf_counter() - start - verification_seconds,
                        verification_seconds,
                        tuple(history),
                        reason,
                    )
                )
            if not history:
                break
        return results
