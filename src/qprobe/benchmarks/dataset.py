"""Write and validate a frozen QPY dataset before publishing it."""

import csv
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import qiskit
from qiskit import qpy
from qiskit.circuit import Gate
from qiskit.quantum_info import Operator

from qprobe.analysis import extract_features
from qprobe.mutations import circuit_fingerprint

from .families import Benchmark, diagnostics, main_benchmarks


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_circuit(folder: Path, item: Benchmark) -> dict:
    q = item.circuit
    if (
        q.parameters
        or q.num_clbits
        or q.num_ancillas
        or any(
            not isinstance(inst.operation, Gate)
            or not Operator(inst.operation).is_unitary()
            for inst in q.data
        )
    ):
        raise ValueError(f"Unsupported circuit {q.name}")
    path = folder / f"{q.name}.qpy"
    with path.open("xb") as stream:
        qpy.dump(q, stream)
    with path.open("rb") as stream:
        (loaded,) = qpy.load(stream)
    key = circuit_fingerprint(q)
    if circuit_fingerprint(loaded) != key or loaded.name != q.name:
        raise ValueError(f"QPY round trip failed for {q.name}")
    features = extract_features(loaded)
    return {
        "circuit_id": q.name,
        "circuit_family": item.family,
        "number_of_qubits": q.num_qubits,
        "generation_seed": item.seed,
        "generation_parameters": json.dumps(item.parameters, sort_keys=True),
        "gate_count": features.total_gate_count,
        "two_qubit_gate_count": features.two_qubit_gate_count,
        "depth": features.circuit_depth,
        "file_path": path.name,
        "gate_frequencies": json.dumps(features.gate_frequencies, sort_keys=True),
        "structural_fingerprint": _sha(repr(key).encode()),
        "qpy_sha256": _sha(path.read_bytes()),
        "qiskit_version": qiskit.__version__,
    }


def generate_benchmarks(output: Path, *, diagnostic: bool = False) -> Path:
    """Publish atomically, accepting an existing dataset only if identical."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = "diagnostic_manifest.csv" if diagnostic else "benchmark_manifest.csv"
    cohort = diagnostics() if diagnostic else main_benchmarks()
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "dataset"
        stage.mkdir()
        rows = [_write_circuit(stage, item) for item in cohort]
        if len({row["structural_fingerprint"] for row in rows}) != len(rows):
            raise ValueError("Duplicate benchmark structure")
        with (stage / manifest).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(
                stream, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
        checksum = _sha((stage / manifest).read_bytes())
        (stage / f"{manifest}.sha256").write_text(
            f"{checksum}  {manifest}\n", encoding="ascii"
        )
        if output.exists() and any(output.iterdir()):
            expected = {p.name for p in stage.iterdir()}
            if {p.name for p in output.iterdir()} != expected or any(
                not (output / name).is_file()
                or (stage / name).read_bytes() != (output / name).read_bytes()
                for name in expected
            ):
                raise ValueError(
                    f"Refusing to change frozen dataset in {output}. Choose a new output directory."
                )
        else:
            stage.rename(output)
    return output / manifest
