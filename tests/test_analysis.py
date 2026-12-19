import json
from dataclasses import asdict

import networkx as nx
import pytest
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.dagcircuit import DAGCircuit

from qprobe.analysis import CircuitFeatures, extract_features, interaction_graph, to_dag
from qprobe.reporting.metrics import CompilationMetrics


@pytest.mark.parametrize("n", [0, 1, 4])
def test_empty(n):
    circuit = QuantumCircuit(n)
    assert set(interaction_graph(circuit)) == set(range(n))
    values = asdict(extract_features(circuit))
    assert values.pop("num_qubits") == n
    assert values.pop("gate_frequencies") == {}
    assert all(value == 0 for value in values.values())


def test_bell():
    circuit = QuantumCircuit(2)
    circuit.h(0)
    circuit.cx(0, 1)
    features = extract_features(circuit)
    assert features == CircuitFeatures(
        2, 2, 1, 1, 0, 2, 1, {"h": 1, "cx": 1}, 0, 1, 0, 0, 0.5, 1, 1.0, 1, 1.0
    )
    assert json.loads(features.to_json()) == asdict(features)


def test_ghz_with_idle_qubit():
    circuit = QuantumCircuit(5)
    circuit.h(0)
    for target in range(1, 4):
        circuit.cx(0, target)
    features = extract_features(circuit)
    assert features.circuit_depth == 4
    assert features.two_qubit_gate_depth == 3
    assert features.cx_count == features.interaction_edge_count == 3
    assert features.average_degree == 1.2
    assert features.maximum_degree == 3
    assert features.graph_density == 0.3
    assert interaction_graph(circuit).degree[4] == 0


def test_bound_rotations_and_parallel_depth():
    theta = Parameter("theta")
    circuit = QuantumCircuit(4)
    circuit.rx(theta, 0)
    circuit.ry(theta, 1)
    circuit.rz(theta, 0)
    circuit.rzz(theta, 0, 1)
    circuit.cz(2, 3)
    bound = circuit.assign_parameters({theta: 0.5})
    original = bound.copy()
    features = extract_features(bound)
    assert features.rotation_gate_count == 4
    assert features.cz_count == 1
    assert features.circuit_depth == 3
    assert features.two_qubit_gate_depth == 1
    assert bound == original


def test_clique_weights_and_direction():
    circuit = QuantumCircuit(4)
    circuit.ccx(0, 1, 2)
    circuit.cx(1, 0)
    circuit.swap(0, 1)
    graph = interaction_graph(circuit)
    assert not graph.is_directed()
    assert nx.get_edge_attributes(graph, "weight") == {(0, 1): 3, (0, 2): 1, (1, 2): 1}
    features = extract_features(circuit)
    assert features.multi_qubit_gate_count == features.swap_count == 1
    assert features.two_qubit_gate_count == 2
    assert features.maximum_degree == 2
    assert features.average_degree == 1.5
    assert features.graph_density == 0.5


def test_non_gates_and_full_dag():
    circuit = QuantumCircuit(2, 1)
    circuit.h(0)
    circuit.barrier()
    circuit.measure(0, 0)
    circuit.reset(1)
    original = circuit.copy()
    features = extract_features(circuit)
    assert features.gate_frequencies == {"h": 1}
    assert features.total_gate_count == features.circuit_depth == 1
    assert features.interaction_edge_count == features.two_qubit_gate_depth == 0
    dag = to_dag(circuit)
    assert isinstance(dag, DAGCircuit)
    assert dag.count_ops() == circuit.count_ops()
    assert circuit == original


def test_compilation_metrics_are_separate():
    circuit = QuantumCircuit(2)
    circuit.cx(0, 1)
    circuit.cx(0, 1)
    before = extract_features(circuit)
    after = extract_features(QuantumCircuit(2))
    metrics = CompilationMetrics.compare(before, after)
    assert metrics == CompilationMetrics(2, 2, 2)
    assert asdict(metrics).keys().isdisjoint(json.loads(before.to_json()))


@pytest.mark.parametrize("analyze", [extract_features, interaction_graph, to_dag])
def test_invalid_input(analyze):
    with pytest.raises(TypeError, match="QuantumCircuit"):
        analyze(None)


def test_barrier_synchronizes_without_adding_a_layer():
    circuit = QuantumCircuit(2)
    circuit.h(0)
    circuit.barrier()
    circuit.x(1)
    assert extract_features(circuit).circuit_depth == 2
