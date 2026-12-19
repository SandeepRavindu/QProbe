"""Post-compilation outcomes kept separate from model inputs."""

from dataclasses import dataclass

from qprobe.analysis import CircuitFeatures


@dataclass(frozen=True)
class CompilationMetrics:
    """Absolute reductions, with positive values indicating improvement."""

    gates_removed: int
    depth_reduction: int
    two_qubit_gates_removed: int

    @classmethod
    def compare(
        cls, before: CircuitFeatures, after: CircuitFeatures
    ) -> "CompilationMetrics":
        return cls(
            before.total_gate_count - after.total_gate_count,
            before.circuit_depth - after.circuit_depth,
            before.two_qubit_gate_count - after.two_qubit_gate_count,
        )
