"""Summarize paired outcomes from a completed QProbe run."""

import argparse
import json
from pathlib import Path

from qprobe.reporting.analysis import load_study


def comparisons(folder: Path):
    study = load_study(folder)
    if sum(map(len, study.attempts.values())) != study.env["attempts"]:
        raise ValueError("Attempt log and run totals disagree")
    for topology in ("all_to_all", "linear"):
        for arm, reference in (
            ("B", "A"),
            ("C", "A"),
            ("D", "A"),
            ("C", "B"),
            ("D", "B"),
        ):
            pairs = [
                r
                for r in study.pairs
                if (r["topology"], r["approach"], r["reference"])
                == (topology, arm, reference)
            ]
            changes = [
                r["two_qubit_gate_count_reduction"]
                for r in pairs
                if r["outcome"] != "unavailable"
            ]
            yield {
                "topology": topology,
                "approach": arm,
                "reference": reference,
                "better": sum(r["outcome"] == "win" for r in pairs),
                "tied": sum(r["outcome"] == "tie" for r in pairs),
                "worse": sum(r["outcome"] == "loss" for r in pairs),
                "missing_winner": len(pairs) - len(changes),
                "shortfalls": sum(r["budget_status"] == "incomplete" for r in pairs),
                "fewer_two_qubit": sum(x > 0 for x in changes),
                "more_two_qubit": sum(x < 0 for x in changes),
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    for record in comparisons(args.directory):
        print(json.dumps(record))
