"""Same-width Qiskit compilation with layout-aware verification."""

from dataclasses import replace
from time import perf_counter

import qiskit
from qiskit import QuantumCircuit
from qiskit.circuit import Barrier, Gate
from qiskit.circuit.library import get_standard_gate_name_mapping
from qiskit.transpiler import CouplingMap

from qprobe.analysis import extract_features
from qprobe.verification import (
    EquivalenceVerifier,
    QiskitUnitaryVerifier,
    VerificationStatus,
)
from qprobe.verification.unitary import validate_unitary_input

from .base import (
    CompilationConfig,
    CompilationResult,
    CompiledMetrics,
    CompilerAdapter,
    LayoutMetadata,
    Topology,
)


def _target(config: CompilationConfig, width: int) -> CouplingMap:
    if width < 1:
        raise ValueError("Target requires at least one qubit")
    if type(config.seed_transpiler) is not int or config.seed_transpiler < 0:
        raise ValueError("seed_transpiler must be a nonnegative integer")
    if type(
        config.optimization_level
    ) is not int or config.optimization_level not in range(4):
        raise ValueError("optimization_level must be 0 through 3")
    if not 0 <= config.approximation_degree <= 1:
        raise ValueError("approximation_degree must be between 0 and 1")
    if not isinstance(config.qubits_initially_zero, bool):
        raise TypeError("qubits_initially_zero must be boolean")
    gates = get_standard_gate_name_mapping()
    if not config.basis_gates or any(
        not isinstance(gates.get(name), Gate) or gates[name].num_qubits > 2
        for name in config.basis_gates
    ):
        raise ValueError("Target basis must contain standard one- or two-qubit gates")
    topology = Topology(config.topology)
    if topology == Topology.LINEAR:
        return CouplingMap.from_line(width, bidirectional=True)
    return CouplingMap.from_full(width, bidirectional=True)


def _validate_output(
    circuit: QuantumCircuit, config: CompilationConfig, coupling: CouplingMap
) -> LayoutMetadata:
    if circuit.num_qubits != coupling.size():
        raise ValueError("Compiler changed circuit width")
    edges = set(coupling.get_edges())
    standard = get_standard_gate_name_mapping()
    for item in circuit.data:
        op = item.operation
        if isinstance(op, Barrier):
            continue
        if (
            not isinstance(op, Gate)
            or op.name not in config.basis_gates
            or op.base_class is not standard[op.name].base_class
        ):
            raise ValueError(f"Operation outside target basis: {op.name}")
        wires = tuple(circuit.find_bit(q).index for q in item.qubits)
        if len(wires) > 2 or (len(wires) == 2 and wires not in edges):
            raise ValueError(f"Illegal connection for {op.name} on {wires}")
    layout = circuit.layout
    if layout is None:
        raise ValueError("Missing transpiler layout")
    metadata = LayoutMetadata(
        tuple(layout.initial_index_layout()),
        tuple(layout.routing_permutation()),
        tuple(layout.final_index_layout()),
    )
    expected = list(range(circuit.num_qubits))
    for permutation in (
        metadata.initial_layout,
        metadata.routing_permutation,
        metadata.final_layout,
    ):
        if sorted(permutation) != expected:
            raise ValueError("Invalid layout permutation")
    if metadata.final_layout != tuple(
        metadata.routing_permutation[i] for i in metadata.initial_layout
    ):
        raise ValueError("Inconsistent initial and final layouts")
    return metadata


def _metrics(circuit: QuantumCircuit, elapsed: float) -> CompiledMetrics:
    features = extract_features(circuit)
    return CompiledMetrics(
        features.total_gate_count,
        features.single_qubit_gate_count,
        features.two_qubit_gate_count,
        features.cx_count,
        features.circuit_depth,
        features.two_qubit_gate_depth,
        elapsed,
    )


class QiskitCompilerAdapter(CompilerAdapter):
    def __init__(
        self, config: CompilationConfig, verifier: EquivalenceVerifier | None = None
    ):
        self.config = config
        self.verifier = verifier if verifier is not None else QiskitUnitaryVerifier()

    def compile(
        self,
        original: QuantumCircuit,
        *,
        input_id: str,
        candidate: QuantumCircuit | None = None,
        seed_transpiler: int | None = None,
    ) -> CompilationResult:
        config = (
            self.config
            if seed_transpiler is None
            else replace(self.config, seed_transpiler=seed_transpiler)
        )
        result = CompilationResult(input_id, config, qiskit.__version__)
        stage = "target"
        try:
            source = original if candidate is None else candidate
            if source.num_qubits != original.num_qubits:
                raise ValueError("Input width differs from logical reference")
            coupling = _target(config, original.num_qubits)
            if candidate is not None:
                stage = "candidate validation"
                validate_unitary_input(candidate)
            stage = "transpilation"
            start = perf_counter()
            compiled = qiskit.transpile(
                source,
                optimization_level=config.optimization_level,
                basis_gates=list(config.basis_gates),
                coupling_map=coupling,
                approximation_degree=config.approximation_degree,
                qubits_initially_zero=config.qubits_initially_zero,
                seed_transpiler=config.seed_transpiler,
                num_processes=1,
            )
            elapsed = perf_counter() - start
            result = replace(
                result, compiled_circuit=compiled, transpilation_seconds=elapsed
            )
            stage = "hardware validation"
            layout = _validate_output(compiled, config, coupling)
            result = replace(result, layout=layout, metrics=_metrics(compiled, elapsed))
            stage = "verification"
            check = self.verifier.verify_transpiled(original, compiled)
            result = replace(result, equivalence=check)
            if check.status is not VerificationStatus.EQUIVALENT:
                return replace(
                    result,
                    failure_reason=f"{stage}: {check.status.value}: {check.failure_reason}",
                )
            return result
        except Exception as exc:  # noqa: BLE001 - preserve backend failures per experiment
            if stage == "transpilation":
                result = replace(result, transpilation_seconds=perf_counter() - start)
            return replace(
                result, failure_reason=f"{stage}: {type(exc).__name__}: {exc}"
            )
