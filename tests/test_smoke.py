import json
import platform
import subprocess
from importlib.metadata import version

from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import Operator


def test_two_qubit_transpilation():
    circuit = QuantumCircuit(2)
    circuit.h(0)
    circuit.cx(0, 1)
    basis = ["rz", "sx", "x", "cx"]

    compiled = transpile(circuit, basis_gates=basis, seed_transpiler=42)

    assert compiled.num_qubits == 2
    assert set(compiled.count_ops()) <= set(basis)
    assert Operator(compiled).equiv(Operator(circuit))


def test_doctor():
    result = subprocess.run(
        ["qprobe", "doctor"], check=True, capture_output=True, text=True
    )
    assert f"Python {platform.python_version()}" in result.stdout
    assert f"Qiskit {version('qiskit')}" in result.stdout
    assert "Environment operational" in result.stdout


def test_analyze():
    output = subprocess.check_output(["qprobe", "analyze"], text=True)
    features = json.loads(output)
    assert len(features) == 17
    assert features["gate_frequencies"] == {"h": 1, "cx": 1}
    assert features["two_qubit_gate_ratio"] == 0.5
