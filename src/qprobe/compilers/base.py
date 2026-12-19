"""Experiment settings and compiler-independent result contracts."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum

from qiskit import QuantumCircuit

from qprobe.verification import VerificationResult


class Topology(StrEnum):
    ALL_TO_ALL = "all_to_all"
    LINEAR = "linear"


@dataclass(frozen=True)
class CompilationConfig:
    seed_transpiler: int
    optimization_level: int = 3
    basis_gates: tuple[str, ...] = ("rz", "sx", "x", "cx")
    topology: Topology = Topology.ALL_TO_ALL
    approximation_degree: float = 1.0
    qubits_initially_zero: bool = False

    def __post_init__(self) -> None:
        # Snapshot caller-supplied lists for repeatable experiments.
        object.__setattr__(self, "basis_gates", tuple(self.basis_gates))


@dataclass(frozen=True)
class CompiledMetrics:
    total_gate_count: int
    single_qubit_gate_count: int
    two_qubit_gate_count: int
    cx_count: int
    circuit_depth: int
    two_qubit_gate_depth: int
    transpilation_seconds: float


@dataclass(frozen=True)
class LayoutMetadata:
    initial_layout: tuple[int, ...]
    routing_permutation: tuple[int, ...]
    final_layout: tuple[int, ...]


@dataclass(frozen=True)
class CompilationResult:
    input_id: str
    config: CompilationConfig
    qiskit_version: str
    compiled_circuit: QuantumCircuit | None = None
    layout: LayoutMetadata | None = None
    metrics: CompiledMetrics | None = None
    equivalence: VerificationResult | None = None
    failure_reason: str | None = None

    transpilation_seconds: float = 0.0
    success: bool = field(init=False)

    def __post_init__(self) -> None:
        verified = self.failure_reason is None and bool(self.equivalence)
        object.__setattr__(self, "success", verified)

    def __bool__(self) -> bool:
        return self.success


class CompilerAdapter(ABC):
    @abstractmethod
    def compile(
        self,
        original: QuantumCircuit,
        *,
        input_id: str,
        candidate: QuantumCircuit | None = None,
        seed_transpiler: int | None = None,
    ) -> CompilationResult:
        """Compile the baseline or a candidate, always checking against original."""
