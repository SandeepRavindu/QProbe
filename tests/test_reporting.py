import json
from pathlib import Path

import pytest

from qprobe.experiments.runner import run_experiment
from qprobe.reporting.analysis import (
    aggregate,
    duration,
    load_study,
    outcome,
    read_csv,
    reduction,
    running_minima,
    verified,
    write_csv,
)
from qprobe.reporting.report import generate_report

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "base,value,expected",
    [
        (5, 3, (2, 40)),
        (4, 6, (-2, -50)),
        (0, 0, (0, None)),
        (0, 2, (-2, None)),
        (None, 1, (None, None)),
        (2, "", (None, None)),
        ("NaN", 4, (None, None)),
    ],
)
def test_reduction(base, value, expected):
    assert reduction(base, value) == expected


def test_missing_and_failed_records():
    row = {
        "success": "True",
        "verification_status": "EQUIVALENT",
        "two_qubit_gate_count": 4,
        "circuit_depth": 5,
        "total_gate_count": 8,
    }
    assert outcome((1, 5, 7), (2, 3, 6)) == "win"
    assert outcome((2, 3, 4), (2, 3, 4)) == "tie"
    assert outcome((3, 1, 1), (2, 4, 4)) == "loss"
    assert outcome(None, None) == "unavailable"
    assert duration([0.1, None]) is None
    assert not verified(dict(row, circuit_depth=""))
    bad = dict(row, verification_status="INCONCLUSIVE", two_qubit_gate_count=0)
    assert not verified(bad)
    assert not verified(dict(row, verification_status="NOT_EQUIVALENT"))
    assert list(running_minima([bad, row, bad, dict(row, two_qubit_gate_count=2)])) == [
        None,
        4,
        4,
        2,
    ]


@pytest.fixture
def smoke(tmp_path):
    return run_experiment(
        ROOT / "configs/poc.yaml",
        smoke=True,
        output=tmp_path,
        dataset=ROOT / "benchmarks/main",
    )


def test_pair_keys_incomplete_and_failure(smoke):
    rows = read_csv(smoke / "attempts.csv")
    # A verified-looking summary cannot override an inconclusive selected attempt.
    rows[0]["verification_status"] = "INCONCLUSIVE"
    del rows[9]
    write_csv(smoke / "attempts.csv", rows[::-1])
    study = load_study(smoke)
    assert len(study.pairs) == 24
    by_key = {
        (p["circuit_id"], p["topology"], p["approach"], p["reference"]): p
        for p in study.pairs
    }
    cid = rows[0]["circuit_id"]
    assert by_key[cid, "all_to_all", "B", "A"]["outcome"] == "unavailable"
    assert by_key[cid, "linear", "B", "A"]["outcome"] != "unavailable"
    assert not by_key[cid, "all_to_all", "D", "B"]["equal_budget"]
    grouped = [
        r
        for r in aggregate(study.pairs)
        if r["group"] == "all"
        and r["topology"] == "all_to_all"
        and r["approach"] == "D"
        and r["reference"] == "B"
    ]
    assert {r["budget_status"]: r["n"] for r in grouped} == {
        "complete": 1,
        "incomplete": 1,
    }


def test_generate_report(smoke):
    report = generate_report(smoke)
    folder = report.parent
    assert "Paired design" in report.read_text()
    assert len(read_csv(folder / "per_circuit_comparison.csv")) == 24
    assert len(read_csv(folder / "analysis_summary.csv")) > 12
    assert len(list((folder / "figures").glob("*.png"))) == 9
    assert len(list((folder / "figures").glob("*.svg"))) == 9
    assert json.loads((folder / "audit.json").read_text())[
        "compilation_verification"
    ] == {"EQUIVALENT": 40}
    with pytest.raises(FileExistsError):
        generate_report(smoke)


@pytest.mark.parametrize(
    "field,value", [("seed_transpiler", "123"), ("candidate_id", "wrong")]
)
def test_corrupted_pairing_is_rejected(smoke, field, value):
    rows = read_csv(smoke / "attempts.csv")
    rows[-1][field] = value
    write_csv(smoke / "attempts.csv", rows)
    with pytest.raises(ValueError, match="Unpaired"):
        load_study(smoke)


def test_replay_rejects_misreported_operations(smoke):
    from qprobe.reporting.discoveries import load, replay

    event = next(h for h in load_study(smoke).histories if h["outcome"] == "accepted")
    q = load(smoke / "original_circuits" / (event["circuit_id"] + ".qpy"))
    event["history"][0]["new_operations"][0]["qubits"] = [99]
    with pytest.raises(ValueError, match="history"):
        replay(q, event)
