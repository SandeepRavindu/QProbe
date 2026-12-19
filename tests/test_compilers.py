from dataclasses import replace
from unittest.mock import patch

import pytest
import qiskit
from qiskit import QuantumCircuit
from qiskit.quantum_info import Operator

from qprobe.compilers import CompilationConfig, QiskitCompilerAdapter, Topology
from qprobe.mutations import MutationEngine, circuit_fingerprint
from qprobe.verification import VerificationStatus


def triangle():
    q = QuantumCircuit(3)
    q.h(0)
    q.cx(0, 2)
    q.cx(1, 2)
    q.cx(0, 1)
    return q


@pytest.mark.parametrize("topology", list(Topology))
def test_reproducible_compilation(topology):
    q = triangle()
    snapshot = q.copy()
    config = CompilationConfig(seed_transpiler=42, topology=topology)
    adapter = QiskitCompilerAdapter(config)
    first, second = [adapter.compile(q, input_id="baseline") for _ in range(2)]
    assert first.success and second.success, (
        first.failure_reason,
        second.failure_reason,
    )
    assert first.qiskit_version == qiskit.__version__
    assert first.input_id == "baseline"
    assert first.layout == second.layout
    assert first.layout.final_layout == tuple(
        first.layout.routing_permutation[i] for i in first.layout.initial_layout
    )
    if topology == Topology.LINEAR:
        assert first.layout.routing_permutation != (0, 1, 2)
    assert circuit_fingerprint(first.compiled_circuit) == circuit_fingerprint(
        second.compiled_circuit
    )
    assert replace(first.metrics, transpilation_seconds=0) == replace(
        second.metrics, transpilation_seconds=0
    )
    for result in (first, second):
        compiled = result.compiled_circuit
        assert compiled.num_qubits == 3
        assert set(compiled.count_ops()) <= set(config.basis_gates)
        assert result.equivalence.status is VerificationStatus.EQUIVALENT
        assert Operator(q).equiv(Operator.from_circuit(compiled))
        m = result.metrics
        assert m.transpilation_seconds > 0
        assert m.total_gate_count == compiled.size()
        assert m.cx_count == m.two_qubit_gate_count == compiled.count_ops()["cx"]
        assert m.single_qubit_gate_count == compiled.size() - m.cx_count
        assert m.circuit_depth == compiled.depth()
        assert m.two_qubit_gate_depth == compiled.depth(lambda op: len(op.qubits) == 2)
        for op in compiled.data:
            if len(op.qubits) == 2 and topology == Topology.LINEAR:
                a, b = (compiled.find_bit(bit).index for bit in op.qubits)
                assert abs(a - b) == 1
    assert q == snapshot


@pytest.mark.parametrize("topology", list(Topology))
def test_controlled_baseline_and_mutation(topology):
    q = triangle()
    candidate = MutationEngine().generate(q, seed=10)[0].candidate
    config = CompilationConfig(seed_transpiler=12, topology=topology)
    adapter = QiskitCompilerAdapter(config)
    with patch("qiskit.transpile", wraps=qiskit.transpile) as spy:
        baseline = adapter.compile(q, input_id="base")
        mutation = adapter.compile(
            q, input_id="candidate", candidate=candidate, seed_transpiler=22
        )
    assert baseline.success and mutation.success
    assert baseline.config == config
    assert mutation.config == replace(config, seed_transpiler=22)
    assert spy.call_count == 2
    for call, seed in zip(spy.call_args_list, (12, 22), strict=True):
        kwargs = call.kwargs.copy()
        coupling = kwargs.pop("coupling_map")
        assert coupling.size() == 3
        assert set(coupling.get_edges()) == {
            (a, b)
            for a in range(3)
            for b in range(3)
            if a != b and (topology == Topology.ALL_TO_ALL or abs(a - b) == 1)
        }
        assert kwargs == {
            "seed_transpiler": seed,
            "optimization_level": 3,
            "basis_gates": ["rz", "sx", "x", "cx"],
            "qubits_initially_zero": False,
            "approximation_degree": 1.0,
            "num_processes": 1,
        }


def test_nonlocal_cx_on_line():
    q = QuantumCircuit(4)
    q.cx(0, 3)
    result = QiskitCompilerAdapter(
        CompilationConfig(42, topology=Topology.LINEAR)
    ).compile(q, input_id="cx")
    assert result.success and result.metrics.cx_count >= 1
    c = result.compiled_circuit
    for op in c.data:
        if len(op.qubits) == 2:
            a, b = (c.find_bit(bit).index for bit in op.qubits)
            assert abs(a - b) == 1


@pytest.mark.parametrize("topology", list(Topology))
def test_single_qubit(topology):
    q = QuantumCircuit(1)
    q.h(0)
    result = QiskitCompilerAdapter(CompilationConfig(42, topology=topology)).compile(
        q, input_id="one"
    )
    assert result.success and result.layout.initial_layout == (0,)


@pytest.mark.parametrize(
    "options",
    [
        {"topology": "ring"},
        {"basis_gates": []},
        {"basis_gates": ["bogus"]},
        {"optimization_level": 4},
        {"approximation_degree": 1.2},
        {"seed_transpiler": None},
    ],
)
def test_invalid_config(options):
    adapter = QiskitCompilerAdapter(replace(CompilationConfig(42), **options))
    result = adapter.compile(triangle(), input_id="invalid")
    assert not result.success and result.failure_reason.startswith("target:")
    assert result.compiled_circuit is result.metrics is result.equivalence is None


def test_seed_required():
    with pytest.raises(TypeError):
        CompilationConfig()


def test_transpiler_failure():
    with patch("qiskit.transpile", side_effect=RuntimeError("compiler failed")):
        result = QiskitCompilerAdapter(CompilationConfig(42)).compile(
            triangle(), input_id="error"
        )
    assert not result.success and "compiler failed" in result.failure_reason
    assert result.equivalence is None


@pytest.mark.parametrize("issue", ["width", "basis", "connection", "layout"])
def test_invalid_compiler_output(issue):
    bad = QuantumCircuit(4 if issue == "width" else 3)
    if issue == "basis":
        bad.h(0)
    elif issue == "connection":
        bad.cx(0, 2)
    adapter = QiskitCompilerAdapter(CompilationConfig(42, topology=Topology.LINEAR))
    with patch("qiskit.transpile", return_value=bad):
        result = adapter.compile(triangle(), input_id="invalid_output")
    assert not result.success and issue in result.failure_reason
    assert result.equivalence is None


def test_candidate_checked_against_original():
    q = triangle()
    bad = q.copy()
    bad.x(1)
    adapter = QiskitCompilerAdapter(CompilationConfig(42))
    result = adapter.compile(q, input_id="incorrect", candidate=bad)
    assert (
        not result.success
        and result.equivalence.status is VerificationStatus.NOT_EQUIVALENT
    )
    assert "verification" in result.failure_reason
    wrong = adapter.compile(q, input_id="wide", candidate=QuantumCircuit(4))
    assert not wrong.success and "width" in wrong.failure_reason


def test_inconclusive_fails():
    q = QuantumCircuit(9)
    q.x(1)
    result = QiskitCompilerAdapter(CompilationConfig(42)).compile(q, input_id="large")
    assert (
        not result.success
        and result.equivalence.status is VerificationStatus.INCONCLUSIVE
    )
    assert "8 qubits" in result.failure_reason
