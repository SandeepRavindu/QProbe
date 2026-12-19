"""Read-only structural views of Qiskit circuits."""

from collections.abc import Iterator
from itertools import combinations

import networkx as nx
from qiskit import QuantumCircuit
from qiskit.circuit import CircuitInstruction, Gate
from qiskit.converters import circuit_to_dag
from qiskit.dagcircuit import DAGCircuit


def _validate(circuit: QuantumCircuit) -> None:
    if not isinstance(circuit, QuantumCircuit):
        raise TypeError("Expected a Qiskit QuantumCircuit")


def iter_gates(circuit: QuantumCircuit) -> Iterator[CircuitInstruction]:
    """Yield top-level Gate instructions without decomposing them."""
    _validate(circuit)
    for item in circuit.data:
        if isinstance(item.operation, Gate):
            yield item


def interaction_graph(circuit: QuantumCircuit) -> nx.Graph:
    """Add one unit of weight per unordered operand pair per gate."""
    _validate(circuit)
    graph = nx.Graph()
    graph.add_nodes_from(range(circuit.num_qubits))
    for item in iter_gates(circuit):
        indices = (circuit.find_bit(q).index for q in item.qubits)
        for u, v in combinations(indices, 2):
            if graph.has_edge(u, v):
                graph[u][v]["weight"] += 1
            else:
                graph.add_edge(u, v, weight=1)
    return graph


def to_dag(circuit: QuantumCircuit) -> DAGCircuit:
    """Convert the full circuit, including non-gate instructions."""
    _validate(circuit)
    return circuit_to_dag(circuit, copy_operations=True)
