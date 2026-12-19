"""Paired analysis of the saved run, with explicit eligibility and missingness."""

import csv
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from statistics import mean, median

import yaml
from qiskit import qpy

from qprobe.experiments.storage import fingerprint

METRICS = ("two_qubit_gate_count", "circuit_depth", "total_gate_count")
ARMS = "ABCD"


def number(value):
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if isfinite(x) else None


def reduction(base, value):
    base, value = number(base), number(value)
    if base is None or value is None:
        return None, None
    delta = base - value
    return delta, (100 * delta / base if base else None)


def score(row):
    values = tuple(number(row.get(k)) for k in METRICS)
    if any(v is None or v < 0 or not v.is_integer() for v in values):
        return None
    return tuple(map(int, values))


def verified(row):
    return (
        row.get("success") == "True"
        and row.get("verification_status") == "EQUIVALENT"
        and not row.get("failure_reason")
        and score(row) is not None
    )


def outcome(current, reference):
    if current is None or reference is None:
        return "unavailable"
    if current == reference:
        return "tie"
    return "win" if current < reference else "loss"


def stat(values, fn=mean):
    valid = [x for x in values if x is not None]
    return fn(valid) if valid else None


def duration(values):
    values = [number(v) for v in values]
    return None if None in values else sum(values)


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows):
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@dataclass
class Study:
    folder: Path
    env: dict
    histories: list
    attempts: dict
    arms: dict
    pairs: list
    strategies: list


def _arm(summary, trials):
    expected = int(summary["budget"])
    slots = [int(t["attempt"]) for t in trials]
    if len(slots) != len(set(slots)):
        raise ValueError("Duplicate compilation slot")
    complete = (
        slots == list(range(1, expected + 1))
        and number(summary["attempts"]) == expected
        and not summary["shortfall_reason"]
    )
    best = min((t for t in trials if verified(t)), key=score, default=None)
    valid = (
        best is not None
        and summary["success"] == "True"
        and score(best) == score(summary)
        and number(summary["best_attempt"]) == int(best["attempt"])
        and best["candidate_id"] == summary["best_candidate_id"]
        and number(summary["best_seed"]) == number(best["seed_transpiler"])
        and [t for t in trials if t["selected"] == "True"] == [best]
    )
    slot = int(best["attempt"]) if valid else None
    seconds = None
    if valid:
        prefix = [t for t in trials if int(t["attempt"]) <= slot]
        if len(prefix) == slot:
            seconds = duration(
                [
                    summary["mutation_generation_seconds"],
                    summary["mutation_verification_seconds"],
                    *(t["attempt_seconds"] for t in prefix),
                ]
            )
    return {
        **summary,
        "complete": complete,
        "actual_attempts": len(trials),
        "invalid_attempts": sum(not verified(t) for t in trials),
        "score": score(best) if valid else None,
        "discovery_attempt": slot,
        "discovery_seconds_estimate": seconds,
        "runtime": number(summary["end_to_end_seconds"]),
        "audit": "verified" if valid else "missing, inconsistent or unverified winner",
    }


def _pair(cid, top, arm, ref, group):
    a, b = group.get(arm, {}), group.get(ref, {})
    info = next(iter(group.values()))
    full = a.get("complete") and b.get("complete")
    row = {
        "circuit_id": cid,
        "topology": top,
        "circuit_family": info["circuit_family"],
        "number_of_qubits": info["number_of_qubits"],
        "approach": arm,
        "reference": ref,
        "budget_status": "complete" if full else "incomplete",
        "equal_budget": bool(full and a["budget"] == b["budget"]),
        "outcome": outcome(a.get("score"), b.get("score")),
    }
    for prefix, entry in (("", a), ("reference_", b)):
        for k in (
            "budget",
            "actual_attempts",
            "invalid_attempts",
            "shortfall_reason",
            "audit",
            "discovery_attempt",
            "discovery_seconds_estimate",
            "runtime",
            "best_candidate_id",
            "best_seed",
        ):
            row[prefix + k] = entry.get(k)
    for i, k in enumerate(METRICS):
        x = a["score"][i] if a.get("score") else None
        y = b["score"][i] if b.get("score") else None
        row[k], row["reference_" + k] = x, y
        row[k + "_reduction"], row[k + "_pct"] = reduction(y, x)
    return row


def _strategy_counts(attempts, arms, histories):
    names = {
        (h["circuit_id"], h["candidate_id"]): " + ".join(
            e["strategy"].removesuffix("Mutation") for e in h["history"]
        )
        for h in histories
        if h["outcome"] == "accepted"
    }
    buckets = defaultdict(Counter)
    changes = defaultdict(list)
    for (cid, top, arm), trials in attempts.items():
        if arm not in ("C", "D"):
            continue
        for t in trials:
            if int(t["candidate_index"]) == 0:
                continue
            strategy = names.get((cid, t["candidate_id"]), "Unknown")
            for ref in ("A", "B"):
                base = arms.get((cid, top, ref), {})
                own = arms.get((cid, top, arm), {})
                status = (
                    "complete"
                    if base.get("complete") and own.get("complete")
                    else "incomplete"
                )
                counts = buckets[top, arm, ref, strategy, status]
                value = score(t) if verified(t) else None
                result = outcome(value, base.get("score"))
                if result != "unavailable":
                    for i, metric in enumerate(METRICS):
                        changes[top, arm, ref, strategy, status, metric].append(
                            base["score"][i] - value[i]
                        )
                counts[result] += 1
                counts["attempts"] += 1
                counts["selected_wins"] += int(
                    result == "win"
                    and own.get("discovery_attempt") == int(t["attempt"])
                )
    return [
        {
            "topology": t,
            "approach": a,
            "reference": b,
            "strategy": s,
            "budget_status": status,
            **{
                key: c[key]
                for key in (
                    "attempts",
                    "win",
                    "tie",
                    "loss",
                    "unavailable",
                    "selected_wins",
                )
            },
            "win_pct": 100 * c["win"] / c["attempts"],
            **{
                f"{metric}_reduction_{fn.__name__}": stat(
                    changes[t, a, b, s, status, metric], fn
                )
                for metric in METRICS
                for fn in (mean, median, sum)
            },
        }
        for (t, a, b, s, status), c in sorted(buckets.items())
    ]


def _check_controls(folder, attempts, histories, summaries):
    """Detect crossed seeds or inputs even when winner scores still match."""
    cfg = yaml.safe_load((folder / "experiment_config.yaml").read_text())
    exp = cfg["experiment"]
    seeds = exp["transpiler_seeds"]
    compiler = json.loads((folder / "compiler_settings.json").read_text())
    if (
        len(seeds) != exp["compilation_budget"]
        or seeds[0] != 42
        or len(set(seeds)) != len(seeds)
    ):
        raise ValueError("Invalid experiment seed schedule")
    for topology in cfg["topologies"]:
        expected = {
            **cfg["compiler"],
            "topology": topology,
            "seed_transpiler": 42,
            "transpiler_seeds": seeds,
            "num_processes": 1,
        }
        if compiler.get(topology) != expected:
            raise ValueError(f"Inconsistent compiler settings for {topology}")
    ids = {}
    for path in (folder / "original_circuits").glob("*.qpy"):
        with path.open("rb") as f:
            (original,) = qpy.load(f)
        ids[path.stem] = [fingerprint(original)]
    mutation_seeds = {}
    for draw in histories:
        cid = draw["circuit_id"]
        if (
            mutation_seeds.setdefault(cid, draw["mutation_seed"])
            != draw["mutation_seed"]
        ):
            raise ValueError(f"Inconsistent generation seed for {cid}")
        if draw["outcome"] == "accepted":
            candidate = draw["candidate_id"]
            if not candidate or candidate in ids[cid]:
                raise ValueError(f"Duplicate or missing candidate for {cid}")
            ids[cid].append(candidate)
    observed = set()
    for row in summaries:
        arm = row["approach"]
        if number(row["budget"]) != (1 if arm == "A" else len(seeds)):
            raise ValueError("Summary disagrees with configured budget")
        observed.add((row["circuit_id"], row["topology"]))
    for (cid, top, arm), trials in attempts.items():
        if cid not in ids or top not in cfg["topologies"] or arm not in ARMS:
            raise ValueError(f"Unknown experiment group {(cid, top, arm)}")
        observed.add((cid, top))
        for trial in trials:
            slot = int(trial["attempt"]) - 1
            if not 0 <= slot < (1 if arm == "A" else len(seeds)):
                raise ValueError("Attempt outside configured budget")
            index = slot if arm in ("C", "D") else 0
            seed = seeds[slot] if arm in ("B", "D") else 42
            if (
                number(trial["seed_transpiler"]) != seed
                or number(trial["candidate_index"]) != index
                or index >= len(ids[cid])
                or trial["candidate_id"] != ids[cid][index]
                or (
                    cid in mutation_seeds
                    and int(trial["mutation_seed"]) != mutation_seeds[cid]
                )
            ):
                raise ValueError(
                    f"Unpaired compilation slot for {cid}, {top}, {arm}, attempt {slot + 1}"
                )
    if observed != {(cid, top) for cid in ids for top in cfg["topologies"]}:
        raise ValueError("Missing or unexpected circuit and topology group")


def load_study(folder: Path) -> Study:
    env = json.loads((folder / "environment.json").read_text())
    if env["status"] != "complete":
        raise ValueError("Run has not completed")
    histories = [
        json.loads(line)
        for line in (folder / "mutation_histories.jsonl").read_text().splitlines()
    ]

    def key(r):
        return r["circuit_id"], r["topology"], r["approach"]

    attempts = defaultdict(list)
    for t in read_csv(folder / "attempts.csv"):
        attempts[key(t)].append(t)
    for trials in attempts.values():
        trials.sort(key=lambda r: int(r["attempt"]))
    arms = {}
    groups = defaultdict(dict)
    summaries = read_csv(folder / "summary.csv")
    _check_controls(folder, attempts, histories, summaries)
    for row in summaries:
        k = key(row)
        if k in arms:
            raise ValueError(f"Duplicate arm {k}")
        arms[k] = _arm(row, attempts[k])
        groups[k[:2]][k[2]] = arms[k]
    for k in attempts:
        if k not in arms:
            row = attempts[k][0]
            groups[k[:2]][k[2]] = {
                **row,
                "actual_attempts": len(attempts[k]),
                "audit": "missing summary",
            }
    if not groups:
        raise ValueError("No experiment records")
    pairs = [
        _pair(cid, top, a, b, g)
        for (cid, top), g in sorted(groups.items())
        for b in "AB"
        for a in ARMS
        if a != b
    ]
    return Study(
        folder,
        env,
        histories,
        dict(attempts),
        arms,
        pairs,
        _strategy_counts(attempts, arms, histories),
    )


def aggregate(pairs):
    groups = defaultdict(list)
    for p in pairs:
        for dimension in ("all", "circuit_family", "number_of_qubits"):
            key = (
                p["topology"],
                p["approach"],
                p["reference"],
                p["budget_status"],
                p["equal_budget"],
                dimension,
                p.get(dimension, "all"),
            )
            groups[key].append(p)
    rows = []
    for (top, a, b, status, equal, dim, label), group in sorted(groups.items()):
        totals = Counter(r["outcome"] for r in group)
        data = {
            "topology": top,
            "approach": a,
            "reference": b,
            "budget_status": status,
            "equal_budget": equal,
            "group": dim,
            "value": label,
            "n": len(group),
            **{key: totals[key] for key in ("win", "tie", "loss", "unavailable")},
            "win_pct": 100 * totals["win"] / len(group),
        }
        for k in METRICS:
            for suffix in ("_reduction", "_pct"):
                col = k + suffix
                values = [p[col] for p in group if p[col] is not None]
                data[col + "_n"] = len(values)
                data[col + "_mean"] = stat(values)
                data[col + "_median"] = stat(values, median)
                if suffix == "_reduction":
                    data[col + "_sum"] = stat(values, sum)
        for k in ("discovery_attempt", "discovery_seconds_estimate", "runtime"):
            data[k + "_mean"] = stat(p[k] for p in group)
            data[k + "_median"] = stat((p[k] for p in group), median)
        rows.append(data)
    return rows


def running_minima(trials):
    """Failures spend a slot and preserve the previous verified minimum."""
    best = None
    for trial in trials:
        if verified(trial):
            count = score(trial)[0]
            best = count if best is None else min(best, count)
        yield best
