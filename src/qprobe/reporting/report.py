"""Generate a self-contained descriptive study report from persisted results."""

import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .analysis import (
    METRICS,
    aggregate,
    load_study,
    running_minima,
    verified,
    write_csv,
)
from .discoveries import export_discoveries
from .figures import TOPS, render


def fmt(x):
    return "—" if x is None else f"{x:.3f}".rstrip("0").rstrip(".")


def rate(n, total):
    return f"{100 * n / total:.2f}%" if total else "undefined"


def table(header, rows):
    def line(cells):
        return "| " + " | ".join(map(str, cells)) + " |"

    return "\n".join(
        [line(header), line(["---"] * len(header)), *(line(r) for r in rows)]
    )


def audit(study):
    checks = Counter()
    failures = Counter()
    for trials in study.attempts.values():
        for r in trials:
            checks[r["verification_status"] or "missing"] += 1
            if not verified(r):
                failures[r["failure_reason"] or "Invalid status or metrics"] += 1
    draws = Counter(h["outcome"] for h in study.histories)
    return {
        "compilation_verification": checks,
        "failed_or_invalid": failures,
        "generation_outcomes": draws,
        "unusable_summaries": sum(r["score"] is None for r in study.arms.values()),
        "incomplete_arms": sum(not r["complete"] for r in study.arms.values()),
    }


def _findings(study):
    pairs = [
        p
        for p in study.pairs
        if p["approach"] == "D" and p["reference"] == "B" and p["equal_budget"]
    ]
    valid = [p for p in pairs if p["outcome"] != "unavailable"]
    if not valid:
        return "There are no eligible equal-budget D–B pairs. The hypothesis cannot be assessed."
    primary = [p["two_qubit_gate_count_reduction"] for p in valid]
    wins = [p for p in valid if p["outcome"] == "win"]
    losses = sum(p["outcome"] == "loss" for p in valid)
    depth = sum(
        p["two_qubit_gate_count_reduction"] == 0 and p["circuit_depth_reduction"] > 0
        for p in wins
    )
    fewer = sum(x > 0 for x in primary)
    statement = (
        "These data do not support the hypothesis that multi-seed mutation search reduces two-qubit gate count beyond multi-seed Qiskit."
        if not fewer
        else "The primary objective improved in some cases. These descriptive comparisons do not establish a general advantage."
    )
    identical = sum(
        list(running_minima(study.attempts[p["circuit_id"], p["topology"], "B"]))
        == list(running_minima(study.attempts[p["circuit_id"], p["topology"], "D"]))
        for p in valid
    )
    return (
        f"**{statement}** D used fewer two-qubit gates than B in {fewer} of {len(valid)} verified equal-budget circuit–topology pairs "
        f"and more in {sum(x < 0 for x in primary)}. "
        f"D won the ordered comparison in {len(wins)} pairs, tied in {len(valid) - len(wins) - losses} and lost in {losses}. "
        f"Depth decided {depth} wins and total gates decided {len(wins) - depth - fewer}. "
        f"{len(pairs) - len(valid)} complete pairs lacked two usable winners. "
        f"The B and D running two-qubit minima matched at every budget slot in {identical} of {len(valid)} pairs."
    )


def _text(study, summary, stats, exports, failures, out):
    env = study.env
    rows = [r for r in summary if r["group"] == "all"]
    complete = [r for r in rows if r["budget_status"] == "complete"]
    cfg = json.loads((study.folder / "compiler_settings.json").read_text())
    settings = next(iter(cfg.values()))
    n = sum(stats["compilation_verification"].values())
    lines = [
        "# Quantum compiler representation sensitivity",
        f"Run `{env['experiment_id']}` · Qiskit {env['qiskit']} · {n:,} compiler calls · {env['end_to_end_seconds']:.2f} s wall time",
        _findings(study),
        "## Paired design",
        (
            f"Each circuit is paired only within its topology. A compiles the original once. B compiles it across {len(settings['transpiler_seeds'])} seeds. "
            "C searches verified mutations at the first seed. D uses the same mutations as C with B’s seed schedule. All include the original first. "
            "D versus B controls the seed schedule and compilation budget. C versus B changes both representation and seed allocation. "
            "Against A the search methods also have more compilation opportunities."
        ),
        (
            "Lower two-qubit count wins, then lower depth, then fewer total gates. Exact ties retain the earliest verified attempt. "
            "Each winner is checked against the attempt log. A failed, unverified or inconsistent winner is unavailable. "
            "The win denominator includes ties, losses and unavailable pairs. Only paired numeric results contribute to reductions."
        ),
        "## Outcomes at complete budgets",
    ]

    def outcomes(items):
        return table(
            [
                "Topology",
                "Pair",
                "N",
                "Wins",
                "Ties",
                "Losses",
                "Unavailable",
                "Win rate",
            ],
            [
                [
                    TOPS[r["topology"]],
                    r["approach"] + " vs " + r["reference"],
                    r["n"],
                    r["win"],
                    r["tie"],
                    r["loss"],
                    r["unavailable"],
                    rate(r["win"], r["n"]),
                ]
                for r in items
            ],
        )

    lines.append(outcomes(complete))
    lines += [
        "## Gate and depth reductions",
        (
            "Cells give **sum / mean / median** in absolute units. Positive reductions favor the approach. Negative values are regressions. "
            "A lower two-qubit count can win even with a larger total gate count. Percentages use 100 × (reference − approach) / reference. "
            "For a zero reference the absolute change remains defined and the percentage is blank. The CSV includes the valid sample count for each statistic."
        ),
        table(
            ["Topology", "Pair", "Two-qubit gates", "Depth", "Total gates"],
            [
                [
                    TOPS[r["topology"]],
                    r["approach"] + " vs " + r["reference"],
                    *[
                        " / ".join(
                            fmt(r[k + "_reduction_" + f])
                            for f in ("sum", "mean", "median")
                        )
                        for k in METRICS
                    ],
                ]
                for r in complete
            ],
        ),
        "## Incomplete budgets",
    ]
    short = [r for r in rows if r["budget_status"] == "incomplete"]
    lines.append(
        outcomes(short)
        if short
        else "All recorded groups reached their planned budgets."
    )
    lines += [
        "## Discovery cost",
        (
            "Cells give **mean / median**. The discovery slot is the first verified occurrence of the final best score. "
            "Time to discovery is an estimate from cumulative attempt durations through that slot plus all upfront generation and logical verification time for C and D. "
            "Exact discovery timestamps were not recorded. Full cost includes persistence. Each mutation approach is charged the shared preparation cost for standalone comparisons. "
            "These costs cannot be summed to reconstruct wall time. Runtime measures depend on execution order and system load."
        ),
        table(
            [
                "Topology",
                "Approach",
                "Discovery slot",
                "Estimated seconds to best",
                "Full seconds",
            ],
            [
                [
                    TOPS[r["topology"]],
                    r["approach"],
                    *[
                        " / ".join(fmt(r[k + "_" + f]) for f in ("mean", "median"))
                        for k in (
                            "discovery_attempt",
                            "discovery_seconds_estimate",
                            "runtime",
                        )
                    ],
                ]
                for r in complete
                if r["reference"] == ("B" if r["approach"] == "A" else "A")
            ],
        ),
    ]
    draws = stats["generation_outcomes"]
    count = sum(draws.values())
    rejected = count - draws["accepted"] - draws["duplicate"]
    lines += [
        "## Generation and verification",
        table(
            ["Generation outcome", "Draws", "Rate"],
            [
                [label, v, rate(v, count)]
                for label, v in (
                    ("Accepted", draws["accepted"]),
                    ("Duplicate", draws["duplicate"]),
                    ("Other rejection", rejected),
                )
            ],
        ),
        table(
            ["Compiled verification", "Calls", "Rate"],
            [[k, v, rate(v, n)] for k, v in stats["compilation_verification"].items()],
        ),
        (
            f"Failed or invalid compiler calls numbered {sum(stats['failed_or_invalid'].values())}. "
            f"{stats['unusable_summaries']} recorded summaries lacked a usable winner. "
            "Generation draws are counted once per input. Duplicate draws already passed logical verification. "
            "Separate logical checks inside multi-step draws cannot be counted individually from the history log."
        ),
        "## Mutation strategies",
        (
            "Each row compares individual mutation compilations with the best B result on the same input. "
            "Selected wins count only winning mutations that also became the approach winner. Multiple attempts may beat B on one circuit. "
            "The strategy mix depends on available edits, so these rates are descriptive."
        ),
        table(
            [
                "Topology",
                "Arm",
                "Strategy",
                "Calls",
                "Wins",
                "Ties",
                "Losses",
                "Unavailable",
                "Selected wins",
            ],
            [
                [
                    TOPS[r["topology"]],
                    r["approach"],
                    r["strategy"],
                    r["attempts"],
                    r["win"],
                    r["tie"],
                    r["loss"],
                    r["unavailable"],
                    r["selected_wins"],
                ]
                for r in study.strategies
                if r["reference"] == "B" and r["budget_status"] == "complete"
            ],
        ),
        "## Interpretation and scope",
        (
            "This is one frozen cohort with one mutation stream per circuit and one seed schedule. Both topologies reuse logical circuits. "
            "The pairs are dependent and are not independent replications. A result for an individual circuit does not establish statistical significance or a general compiler advantage."
        ),
        "## Reproduced discoveries",
        (
            "Ranked by absolute two-qubit, depth and total gate reductions against B in that order. One entry per circuit and topology, with ties ordered by ID, topology and then D before C. "
            "Each exported edit was replayed and all three compiled outputs were recompiled and checked. "
            f"There were {len(failures)} replay failures. See [replay log](replay_failures.json)."
        ),
    ]
    if exports:
        lines.append(
            table(
                [
                    "Reproduction record",
                    "Arm",
                    "Two-qubit reduction",
                    "Depth reduction",
                    "Gate reduction",
                ],
                [
                    [
                        f"[{name}](discoveries/{name}/discovery.json)",
                        p["approach"],
                        *[fmt(p[k + "_reduction"]) for k in METRICS],
                    ]
                    for name, p in exports
                ],
            )
        )
    else:
        lines.append("No eligible matched-budget mutation win was reproduced.")
    lines += [
        "## Data and figures",
        "[Grouped statistics](analysis_summary.csv) · [All comparisons](per_circuit_comparison.csv) · [Strategy results](strategy_summary.csv) · [Verification audit](audit.json)",
        (
            "The grouped statistics include circuit family and qubit count within each topology. Figures use complete budgets. "
            "Budget curves carry the last verified minimum through failures and omit prefixes without a verified result. Coincident curves can overlap."
        ),
    ]
    for path in sorted((out / "figures").glob("*.png")):
        caption = path.stem.replace("_", " ")
        lines.append(
            f"![{caption}](figures/{path.name})\n\n[Vector figure {caption}](figures/{path.stem}.svg)"
        )
    return "\n\n".join(lines) + "\n"


def generate_report(folder: Path, output: Path | None = None) -> Path:
    folder = Path(folder)
    output = output or folder / "analysis"
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(
            f"Output already exists: {output}. Choose a fresh --output directory."
        )
    study = load_study(folder)
    summary = aggregate(study.pairs)
    stats = audit(study)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        out = Path(tmp) / "analysis"
        out.mkdir()
        write_csv(out / "analysis_summary.csv", summary)
        write_csv(out / "per_circuit_comparison.csv", study.pairs)
        write_csv(out / "strategy_summary.csv", study.strategies)
        (out / "audit.json").write_text(json.dumps(stats, indent=2))
        exports, failures = export_discoveries(study, out)
        render(study, out / "figures")
        (out / "research_report.md").write_text(
            _text(study, summary, stats, exports, failures, out), encoding="utf-8"
        )
        out.rename(output)
    return output / "research_report.md"
