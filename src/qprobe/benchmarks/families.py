"""Fixed recipes for the first representation-sensitivity cohort."""

from dataclasses import dataclass
from math import pi
from random import Random

from qiskit import QuantumCircuit


@dataclass(frozen=True)
class Benchmark:
    circuit: QuantumCircuit
    family: str
    seed: int
    parameters: dict


def _random_layers(q: QuantumCircuit, rng: Random, *, clifford: bool) -> dict:
    gates = ("h", "s", "sdg", "x") if clifford else ("rx", "ry", "rz")
    entanglers = ("cx",) if clifford else ("cx", "cz")
    layers = 6 if clifford else 5
    for _ in range(layers):
        for wire in range(q.num_qubits):
            gate = getattr(q, rng.choice(gates))
            if clifford:
                gate(wire)
            else:
                gate(rng.uniform(-pi, pi), wire)
        wires = list(range(q.num_qubits))
        rng.shuffle(wires)
        for a, b in zip(wires[::2], wires[1::2], strict=True):
            getattr(q, rng.choice(entanglers))(a, b)
    return {
        "layers": layers,
        "single_uniform": gates,
        "pair_uniform": entanglers,
        "pairing": "shuffled matching",
        "angle_range": None if clifford else [-pi, pi],
    }


def _qft(q: QuantumCircuit, *, swaps: bool) -> dict:
    n = q.num_qubits
    for target in reversed(range(n)):
        q.h(target)
        for control in reversed(range(target)):
            q.cp(pi / 2 ** (target - control), target, control)
    if swaps:
        for i in range(n // 2):
            q.swap(i, n - 1 - i)
    return {"final_swaps": swaps, "stages": n, "approximation_degree": 0}


def _qaoa(q: QuantumCircuit, rng: Random) -> dict:
    n = q.num_qubits
    q.h(range(n))
    angles = []
    for _ in range(2):
        gamma, beta = rng.uniform(0, pi), rng.uniform(0, pi)
        angles.append([gamma, beta])
        for start in (0, 1):
            for a in range(start, n, 2):
                q.rzz(2 * gamma, a, (a + 1) % n)
        q.rx(2 * beta, range(n))
    return {
        "layers": 2,
        "graph": "cycle",
        "gamma_beta": angles,
        "cost": "ZZ",
        "mixer": "X",
    }


def _hardware_efficient(q: QuantumCircuit, rng: Random) -> dict:
    for _ in range(3):
        for wire in range(q.num_qubits):
            q.ry(rng.uniform(-pi, pi), wire)
            q.rz(rng.uniform(-pi, pi), wire)
        for start in (0, 1):
            for a in range(start, q.num_qubits - 1, 2):
                q.cx(a, a + 1)
    return {
        "layers": 3,
        "rotations": ["ry", "rz"],
        "angle_range": [-pi, pi],
        "entangler": "even then odd linear cx",
    }


def main_benchmarks() -> list[Benchmark]:
    """Enumerate the fixed design without consulting any compiler results."""
    families = ("clifford", "rotation_entangling", "qft", "qaoa", "hardware_efficient")
    cohort = []
    for index, family in enumerate(families, 1):
        for n in (4, 6, 8):
            for instance in (1, 2):
                seed = 1000 * index + 10 * n + instance
                rng = Random(seed)
                q = QuantumCircuit(n, name=f"{family}_{n}q_{instance}")
                if family == "qft":
                    params = _qft(q, swaps=instance == 1)
                elif family == "qaoa":
                    params = _qaoa(q, rng)
                elif family == "hardware_efficient":
                    params = _hardware_efficient(q, rng)
                else:
                    params = _random_layers(q, rng, clifford=family == "clifford")
                cohort.append(Benchmark(q, family, seed, params))
    return cohort


def diagnostics() -> list[Benchmark]:
    commute = QuantumCircuit(2, name="diagnostic_commutation")
    commute.z(0)
    commute.cx(0, 1)
    commute.x(1)
    identity = QuantumCircuit(2, name="diagnostic_identity")
    identity.h(0)
    identity.h(0)
    identity.x(1)
    identity.x(1)
    identity.cx(0, 1)
    identity.cx(0, 1)
    return [
        Benchmark(q, "diagnostic", 0, {"purpose": "correctness only"})
        for q in (commute, identity)
    ]
