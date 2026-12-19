"""QProbe circuit analysis, datasets and representation experiments."""

import argparse
import platform
from pathlib import Path

import qiskit

from .analysis import extract_features


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check Python and Qiskit transpilation")
    commands.add_parser("analyze", help="Print Bell circuit features as JSON")
    for name, help_text in (
        ("generate-benchmarks", "Freeze the 30-circuit main study dataset"),
        ("generate-diagnostics", "Write separate correctness fixtures"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--output", type=Path, required=True)
    run = commands.add_parser("run", help="Run the paired representation experiment")
    run.add_argument("--config", type=Path, required=True)
    run.add_argument(
        "--smoke", action="store_true", help="First two circuits, up to three slots"
    )
    report = commands.add_parser("report", help="Analyze a completed experiment")
    report.add_argument("directory", type=Path)
    report.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.command == "report":
        from .reporting.report import generate_report

        try:
            print(generate_report(args.directory, args.output))
        except (ValueError, OSError, KeyError) as exc:
            parser.error(str(exc))
        return

    if args.command == "run":
        from .experiments.runner import run_experiment

        try:
            run_experiment(args.config, smoke=args.smoke)
        except (ValueError, OSError, KeyError) as exc:
            parser.error(str(exc))
        return

    if args.command in ("generate-benchmarks", "generate-diagnostics"):
        from .benchmarks import generate_benchmarks

        diagnostic = args.command == "generate-diagnostics"
        try:
            manifest = generate_benchmarks(args.output, diagnostic=diagnostic)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        print(
            f"Validated {len(list(args.output.glob('*.qpy')))} circuits in {manifest}"
        )
        return

    circuit = qiskit.QuantumCircuit(2)
    circuit.h(0)
    circuit.cx(0, 1)
    if args.command == "analyze":
        print(extract_features(circuit).to_json(indent=2))
        return

    print(f"Python {platform.python_version()}")
    print(f"Qiskit {qiskit.__version__}")
    qiskit.transpile(circuit, basis_gates=["rz", "sx", "x", "cx"])
    print("Environment operational. Two-qubit transpilation succeeded.")
