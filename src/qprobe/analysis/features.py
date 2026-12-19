"""Input circuit descriptors independent of compilation outcomes."""

import json
from collections import Counter
from dataclasses import asdict, dataclass

import networkx as nx
from qiskit import QuantumCircuit
from qiskit.circuit import Gate

from .structure import interaction_graph, iter_gates

ROTATIONS = frozenset(
    [
        "r",
        "rx",
        "ry",
        "rz",
        "crx",
        "cry",
        "crz",
        "rxx",
        "ryy",
        "rzz",
        "rzx",
        "rv",
        "mcrx",
        "mcry",
        "mcrz",
    ]
)


@dataclass(frozen=True)
class CircuitFeatures:
    """Structural features of a single circuit before compilation."""

    num_qubits: int
    total_gate_count: int
    single_qubit_gate_count: int
    two_qubit_gate_count: int
    multi_qubit_gate_count: int
    circuit_depth: int
    two_qubit_gate_depth: int
    gate_frequencies: dict[str, int]
    rotation_gate_count: int
    cx_count: int
    cz_count: int
    swap_count: int
    two_qubit_gate_ratio: float
    interaction_edge_count: int
    average_degree: float
    maximum_degree: int
    graph_density: float

    def to_json(self, *, indent: int | None = None) -> str:
        return json.dumps(asdict(self), sort_keys=True, indent=indent)


def extract_features(circuit: QuantumCircuit) -> CircuitFeatures:
    """Measure top-level gates and unweighted graph topology."""
    graph = interaction_graph(circuit)
    names: Counter[str] = Counter()
    widths: Counter[int] = Counter()
    for item in iter_gates(circuit):
        names[item.operation.name] += 1
        widths[len(item.qubits)] += 1

    total = names.total()
    n = circuit.num_qubits
    edges = graph.number_of_edges()
    return CircuitFeatures(
        num_qubits=n,
        total_gate_count=total,
        single_qubit_gate_count=widths[1],
        two_qubit_gate_count=widths[2],
        multi_qubit_gate_count=sum(
            count for width, count in widths.items() if width >= 3
        ),
        circuit_depth=circuit.depth(lambda item: isinstance(item.operation, Gate)),
        two_qubit_gate_depth=circuit.depth(
            lambda item: isinstance(item.operation, Gate) and len(item.qubits) == 2
        ),
        gate_frequencies=dict(names),
        rotation_gate_count=sum(names[name] for name in ROTATIONS),
        cx_count=names["cx"],
        cz_count=names["cz"],
        swap_count=names["swap"],
        two_qubit_gate_ratio=widths[2] / total if total else 0.0,
        interaction_edge_count=edges,
        average_degree=2 * edges / n if n else 0.0,
        maximum_degree=max((degree for _, degree in graph.degree), default=0),
        graph_density=float(nx.density(graph)),
    )
