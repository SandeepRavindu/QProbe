"""Static, vector-friendly paper figures drawn from complete-budget records."""

from collections import Counter
from statistics import mean

import matplotlib as mpl
import numpy as np
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, PercentFormatter

from .analysis import ARMS, METRICS, running_minima, stat

COLORS = dict(zip(ARMS, ["#53667b", "#3065b0", "#be5518", "#00796b"], strict=True))
INK = "#182e44"
TOPS = {"all_to_all": "All-to-all", "linear": "Linear"}
LABELS = [
    "A   Standard",
    "B   Multi-seed",
    "C   Fixed-seed mutations",
    "D   Multi-seed mutations",
]


def canvas(title, subtitle, n=2, height=4.6):
    fig = Figure(figsize=(10.8, height), facecolor="white")
    fig.text(0.065, 0.94, title, fontsize=16, weight="bold", color=INK, va="top")
    fig.text(0.065, 0.85, subtitle, fontsize=10, color="#415971", va="top")
    axes = fig.subplots(1, n, squeeze=False)[0]
    fig.subplots_adjust(left=0.09, right=0.965, top=0.68, bottom=0.18, wspace=0.29)
    for ax in axes:
        ax.set_axisbelow(True)
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=6, colors=INK)
        ax.grid(axis="y", color="#dce4ec", linewidth=0.8)
        ax.yaxis.set_major_locator(MaxNLocator(5))
    return fig, axes


def save(fig, folder, name):
    for fmt in ("png", "svg"):
        fig.savefig(
            folder / f"{name}.{fmt}",
            dpi=300,
            bbox_inches="tight",
            pad_inches=0.2,
            metadata={"Date": None} if fmt == "svg" else {},
        )
    fig.clear()


def _legend(fig, arms=ARMS):
    fig.legend(
        [mpl.patches.Patch(color=COLORS[a]) for a in arms],
        [LABELS[ARMS.index(a)] for a in arms],
        loc="lower center",
        ncol=len(arms),
        frameon=False,
    )


def _bar_panels(study, folder):
    for runtime in (False, True):
        if runtime:
            fig, axes = canvas(
                "End-to-end cost per circuit",
                "Mean seconds per approach including shared preparation for C and D. Whiskers span the middle 50%.",
            )
        else:
            fig, axes = canvas(
                "Two-qubit gates in the selected circuits",
                "Mean count per verified winner. Labels show the means across complete runs.",
            )
        for (top, title), ax in zip(TOPS.items(), axes, strict=True):
            ax.set_title(title)
            for i, a in enumerate(ARMS):
                vals = [
                    r["runtime"] if runtime else r["score"][0]
                    for (_, t, b), r in study.arms.items()
                    if (t, b) == (top, a)
                    and r["complete"]
                    and (
                        r["runtime"] is not None if runtime else r["score"] is not None
                    )
                ]
                if vals:
                    m = mean(vals)
                    ax.bar(i, m, color=COLORS[a], width=0.62)
                    hi = m
                    if runtime:
                        lo, hi = np.percentile(vals, [25, 75])
                        ax.vlines(i, lo, hi, color=INK, lw=1.6)
                        ax.hlines([lo, hi], i - 0.07, i + 0.07, color=INK)
                    ax.annotate(
                        f"{m:.2f}",
                        (i, max(m, hi)),
                        xytext=(0, 5),
                        textcoords="offset points",
                        ha="center",
                        weight="bold",
                    )
            ax.set_xticks(range(4), list(ARMS))
            ax.margins(y=0.22)
            ax.set_ylabel("Seconds" if runtime else "Mean two-qubit count")
        _legend(fig)
        save(fig, folder, "08_runtime" if runtime else "01_two_qubit_counts")


def _distribution(pairs, folder):
    fig, axes = canvas(
        "Distribution of percentage reductions",
        "Against standard Qiskit (A), both topologies. Each dot is a circuit–topology pair. Negative values indicate increases.",
        3,
    )
    for ax, k, title in zip(
        axes, METRICS, ["Two-qubit gates", "Depth", "Total gates"], strict=True
    ):
        ax.set_title(title)
        ax.axvline(0, color="#859ab2", ls="--", lw=1)
        for y, arm in enumerate("DCB"):
            values = [
                p[k + "_pct"]
                for p in pairs
                if p["reference"] == "A"
                and p["approach"] == arm
                and p[k + "_pct"] is not None
            ]
            # Vertically stack identical values without perturbing their percentages.
            for x, count in Counter(values).items():
                offsets = np.arange(count) - (count - 1) / 2
                ax.scatter(
                    [x] * count,
                    y + offsets * 0.012,
                    s=12,
                    color=COLORS[arm],
                    alpha=0.65,
                    edgecolors="none",
                )
        ax.set_yticks(range(3), list("DCB"))
        ax.set_ylim(-0.54, 2.54)
        ax.xaxis.set_major_locator(MaxNLocator(4))
        ax.xaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    save(fig, folder, "02_percentage_distribution")


def _outcomes(pairs, folder):
    fig, axes = canvas(
        "Paired outcomes against multi-seed Qiskit",
        "Complete budgets. A uses one attempt. C and D have the same budget as B. Counts include ties.",
    )
    palette = {
        "win": "#00796b",
        "tie": "#d9e3ef",
        "loss": "#be5518",
        "unavailable": "#66548e",
    }
    for ax, (top, title) in zip(axes, TOPS.items(), strict=True):
        ax.set_title(title)
        for y, arm in enumerate("DCA"):
            counts = Counter(
                p["outcome"]
                for p in pairs
                if (p["topology"], p["approach"], p["reference"]) == (top, arm, "B")
            )
            start = 0
            for category, color in palette.items():
                width = counts[category]
                if width:
                    ax.barh(y, width, left=start, height=0.58, color=color)
                    ax.text(
                        start + width / 2,
                        y,
                        str(width),
                        ha="center",
                        va="center",
                        color=INK if category == "tie" else "white",
                        weight="bold",
                    )
                    start += width
        ax.set_yticks(range(3), list("DCA"))
        ax.set_xlabel("Circuit pairs")
        ax.xaxis.set_major_locator(MaxNLocator(6, integer=True))
    fig.legend(
        [mpl.patches.Patch(color=c) for c in palette.values()],
        [s.title() for s in palette],
        loc="lower center",
        ncol=4,
        frameon=False,
    )
    save(fig, folder, "03_paired_outcomes")


def _groups(pairs, folder):
    for key, no, name in (
        ("circuit_family", "04", "circuit family"),
        ("number_of_qubits", "05", "qubit count"),
    ):
        fig, axes = canvas(
            "Win rate by " + name,
            "Share beating standard Qiskit (A) on the ordered three-metric objective. Ties and failed pairs stay in the denominator.",
        )
        labels = sorted({p[key] for p in pairs})
        for ax, (top, title) in zip(axes, TOPS.items(), strict=True):
            ax.set_title(title)
            for i, a in enumerate("BCD"):
                for j, label in enumerate(labels):
                    vals = [
                        p["outcome"] == "win"
                        for p in pairs
                        if (p[key], p["topology"], p["approach"], p["reference"])
                        == (label, top, a, "A")
                    ]
                    if vals:
                        x = j + (i - 1) * 0.24
                        ax.bar(x, mean(vals), width=0.21, color=COLORS[a])
                        ax.plot(x, mean(vals), marker="_", ms=7, color=COLORS[a])
            ax.set_xticks(
                range(len(labels)),
                [
                    {
                        "rotation_entangling": "Rotation",
                        "hardware_efficient": "Ansatz",
                        "clifford": "Clifford",
                    }.get(v, v.upper())
                    for v in labels
                ],
                fontsize=9,
            )
            ax.set_ylim(-0.025, 1.05)
            ax.yaxis.set_major_formatter(PercentFormatter(1))
        _legend(fig, "BCD")
        save(fig, folder, no + "_" + key)


def _connectivity(pairs, folder):
    fig, axes = canvas(
        "Connectivity and optimization outcomes",
        "Win rate on the ordered objective. Each topology uses its own paired reference and complete budgets.",
    )
    for ax, ref, title in zip(axes, "AB", ["Against A", "Against B"], strict=True):
        ax.set_title(title)
        arms = ARMS.replace(ref, "")
        for i, (top, color) in enumerate(
            zip(TOPS, ["#3065b0", "#00796b"], strict=True)
        ):
            for j, a in enumerate(arms):
                vals = [
                    p["outcome"] == "win"
                    for p in pairs
                    if (p["topology"], p["approach"], p["reference"]) == (top, a, ref)
                ]
                if vals:
                    x = j + (i - 0.5) * 0.36
                    ax.bar(x, mean(vals), width=0.32, color=color)
                    ax.annotate(
                        f"{mean(vals):.1%}",
                        (x, mean(vals)),
                        xytext=(0, 5),
                        textcoords="offset points",
                        ha="center",
                        fontsize=9,
                    )
        ax.set_xticks(range(3), list(arms))
        ax.set_ylim(0, max(0.15, ax.get_ylim()[1] * 1.18))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
    fig.legend(
        [mpl.patches.Patch(color=c) for c in ("#3065b0", "#00796b")],
        list(TOPS.values()),
        loc="lower center",
        ncol=2,
        frameon=False,
    )
    save(fig, folder, "06_connectivity")


def _curves(study, folder):
    fig, axes = canvas(
        "Best verified two-qubit count by budget",
        "Mean running minimum. A ends at one call. Coincident curves share the same values. Panels use separate scales.",
    )
    for ax, (top, title) in zip(axes, TOPS.items(), strict=True):
        ax.set_title(title)
        for a, style in zip("BCDA", ["-", "--", ":", "-"], strict=True):
            columns = []
            for key, trials in study.attempts.items():
                if key[1:] != (top, a) or not study.arms.get(key, {}).get("complete"):
                    continue
                for i, best in enumerate(running_minima(trials)):
                    if i >= len(columns):
                        columns.append([])
                    columns[i].append(best)
            ax.plot(
                range(1, len(columns) + 1),
                [stat(c) for c in columns],
                color=COLORS[a],
                ls=style,
                marker="o" if a == "A" else None,
                lw=3 if a == "B" else 2.2,
                zorder=5 if a == "A" else 2,
            )
        ax.set_xlabel("Compilation attempts")
        ax.xaxis.set_major_locator(MaxNLocator(6, integer=True))
        ax.set_ylabel("Two-qubit gates")
        ax.ticklabel_format(axis="y", useOffset=False)
    _legend(fig)
    save(fig, folder, "07_budget_curve")


def _strategies(study, folder):
    fig, axes = canvas(
        "Mutation opportunities and wins",
        "Individual C and D compilations against the best B result. Shared candidates count once per execution. Complete budgets only.",
    )
    data = [
        r
        for r in study.strategies
        if r["reference"] == "B" and r["budget_status"] == "complete"
    ]
    names = sorted({r["strategy"] for r in data})
    for ax, key, title in zip(
        axes,
        ("attempts", "win"),
        ("Mutation compilations", "Strict wins over B"),
        strict=True,
    ):
        ax.set_title(title)
        for i, arm in enumerate("CD"):
            for j, name in enumerate(names):
                v = sum(
                    r[key]
                    for r in data
                    if r["strategy"] == name and r["approach"] == arm
                )
                x = j + (i - 0.5) * 0.36
                ax.bar(x, v, width=0.32, color=COLORS[arm])
                ax.annotate(
                    str(v),
                    (x, v),
                    xytext=(0, 4),
                    textcoords="offset points",
                    ha="center",
                    weight="bold",
                )
        ax.set_xticks(
            range(len(names)),
            [
                s.replace("Insertion", "\ninsertion").replace(
                    "Splitting", "\nsplitting"
                )
                for s in names
            ],
            fontsize=9,
        )
        ax.set_ylim(0, max(1, ax.get_ylim()[1] * 1.16))
        ax.yaxis.set_major_locator(MaxNLocator(5, integer=True))
    _legend(fig, "CD")
    save(fig, folder, "09_strategy")


def render(study, folder):
    folder.mkdir()
    pairs = [p for p in study.pairs if p["budget_status"] == "complete"]
    with mpl.rc_context(
        {
            "font.family": "DejaVu Sans",
            "font.size": 10,
            "axes.titleweight": "bold",
            "axes.titlecolor": INK,
            "text.color": INK,
            "axes.labelcolor": INK,
            "svg.fonttype": "none",
            "svg.hashsalt": "qprobe",
        }
    ):
        _bar_panels(study, folder)
        _distribution(pairs, folder)
        _outcomes(pairs, folder)
        _groups(pairs, folder)
        _connectivity(pairs, folder)
        _curves(study, folder)
        _strategies(study, folder)
