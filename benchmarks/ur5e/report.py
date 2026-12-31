"""Plot UR5e summaries or regenerate them from local trials without solver dependencies."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import numpy as np

STYLES = {
    "vegam": ("vegam (TOPPRA)", "#007765", "o"),
    "toppra_cpp_optimized": ("TOPPRA C++ (patched)", "#1463b0", "D"),
    "toppra_cpp": ("TOPPRA C++", "#bb481d", "^"),
    "toppra_python": ("TOPPRA Python", "#7950b4", "s"),
    "vegam_toppra3": ("vegam (TOPPRA3)", "#0b7285", "P"),
    "vegam_zuegig": ("vegam (zuegig)", "#b0267a", "X"),
}
TITLES = {
    "cubic": "Cubic spline",
    "constant": "Constant acceleration",
    "quintic": "Quintic spline (TOPPRA3)",
    "waypoints": "Through the waypoints (zuegig)",
}
# Shown below the second-order engines in every chart.
THIRD_ORDER = ("quintic", "waypoints")
PHASES = {
    "preprocessing_ms": "Preprocessing",
    "parameterization_ms": "Solving",
    "construction_ms": "Construction",
    "postprocessing_ms": "Sampling",
}
INK = "#152c40"
SUBTLE = "#4a6176"


def write_csv(filename, rows):
    with filename.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def aggregate(rows, per_path):
    groups = defaultdict(list)
    for row in rows:
        case = row["case"] if per_path else "all"
        groups[row["output"], case, row["engine"]].append(row)
    results = []
    for (output, case, engine), group in sorted(groups.items()):
        result = dict(
            output=output,
            case=case,
            engine=engine,
            grid_points=round(float(np.median([float(r["grid_points"]) for r in group])), 10),
            trials=len(group),
        )
        for metric in (
            "samples",
            "duration_s",
            "compute_ms",
            "preprocessing_ms",
            "solving_ms",
            "postprocessing_ms",
            "parameterization_ms",
            "construction_ms",
        ):
            p10, median, p90 = np.percentile([float(r[metric]) for r in group], [10, 50, 90])
            result[metric] = round(float(median), 10)
            if metric.endswith("_ms"):
                result[metric.removesuffix("_ms") + "_p10_ms"] = round(float(p10), 10)
                result[metric.removesuffix("_ms") + "_p90_ms"] = round(float(p90), 10)
        results.append(result)
    return results


def chart(output, pooled, by_path, third_pooled, third_by_path, target):
    from matplotlib.figure import Figure
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator

    fig = Figure(figsize=(14.6, 9.6), facecolor="white")
    fig.text(0.071, 0.942, "UR5e   /   " + TITLES[output], size=23, weight="bold", color=INK)
    fig.text(
        0.071,
        0.905,
        "Constant joint limits (±π rad/s, ±15 rad/s², ±200 rad/s³ for TOPPRA3 and zuegig)    •    "
        "The same 75 grid points    •    Position samples every 2 ms",
        size=11.5,
        color=SUBTLE,
    )
    layout = fig.add_gridspec(
        2, 12, left=0.17, right=0.969, top=0.84, bottom=0.11, hspace=0.52, wspace=1.8, height_ratios=[1.25, 1]
    )
    total = fig.add_subplot(layout[0, :7])
    motion = fig.add_subplot(layout[0, 8:])
    phases = [fig.add_subplot(layout[1, 3 * i : 3 * i + 3]) for i in range(len(PHASES))]

    rows = {r["engine"]: r for r in pooled}
    for r in third_pooled:
        rows[r["engine"]] = r
    ordered = [engine for engine in STYLES if engine in rows]
    y = np.arange(len(ordered))
    labels = [
        f"{STYLES[e][0]}\n({'waypoints' if e == 'vegam_zuegig' else 'n'}={int(round(rows[e]['grid_points']))})"
        for e in ordered
    ]

    def style_log_x(axis, title, show_ylabels, headroom=1.8):
        axis.set_title(title, loc="left", pad=12, fontsize=13.5, color=INK, weight="bold")
        axis.set_xscale("log")
        lo, hi = axis.get_xlim()
        axis.set_xlim(max(lo, 1e-4), hi * headroom)
        lo, hi = axis.get_xlim()
        step = (1, 2, 5) if hi / lo < 160 else (1,)
        values = [k * 10.0**i for i in range(-10, 5) for k in step if lo < k * 10.0**i < hi]
        if len(values) < 2:
            values = np.geomspace(lo, hi, 4)[1:-1]
        axis.xaxis.set_major_locator(FixedLocator(values))
        axis.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:.8f}".rstrip("0").rstrip(".")))
        axis.xaxis.set_minor_locator(NullLocator())
        axis.set_yticks(y, labels if show_ylabels else [""] * len(y))
        axis.invert_yaxis()
        axis.tick_params(colors=SUBTLE, labelsize=9.5, length=0, pad=6)
        axis.spines[:].set_visible(False)
        axis.set_axisbelow(True)
        axis.grid(axis="x", color="#d9e2ec", linewidth=0.9)

    def draw_bars(axis, title, metric, show_ylabels, headroom=1.8):
        stem = metric.removesuffix("_ms")
        for idx, engine in enumerate(ordered):
            r = rows[engine]
            _, color, _ = STYLES[engine]
            val = max(r[metric], 1e-5)
            p10 = max(r[stem + "_p10_ms"], 1e-5)
            p90 = max(r[stem + "_p90_ms"], 1e-5)
            axis.barh(idx, val, height=0.56, color=color, alpha=0.86)
            axis.plot([p10, p90], [idx, idx], color=INK, linewidth=1.6, zorder=4)
            axis.annotate(
                f"{r[metric]:.3f}",
                (max(val, p90), idx),
                xytext=(5, 0),
                textcoords="offset points",
                va="center",
                color=INK,
                fontsize=9.2,
                weight="bold" if metric == "compute_ms" else "normal",
            )
        style_log_x(axis, title, show_ylabels, headroom=headroom)

    draw_bars(total, "Total compute time (ms)", "compute_ms", show_ylabels=True, headroom=1.6)
    for i, (axis, phase) in enumerate(zip(phases, PHASES, strict=True)):
        draw_bars(axis, PHASES[phase] + " (ms)", phase, show_ylabels=(i == 0), headroom=2.2)

    cases = sorted({r["case"] for r in by_path})
    by_case = {(r["engine"], r["case"]): r["duration_s"] for r in (*by_path, *third_by_path)}
    for case, marker, color in zip(cases, ("s", "D", "o"), ("#4a6176", "#1463b0", "#007765"), strict=True):
        xs = [by_case[e, case] for e in ordered if (e, case) in by_case]
        ys = [idx for idx, e in enumerate(ordered) if (e, case) in by_case]
        motion.scatter(xs, ys, label=case.capitalize(), marker=marker, color=color, s=46, zorder=4)
    motion.set_title("Trajectory duration (s)", loc="left", pad=12, fontsize=13.5, color=INK, weight="bold")
    motion.set_yticks(y, [""] * len(y))
    motion.invert_yaxis()
    motion.tick_params(colors=SUBTLE, labelsize=9.5, length=0, pad=6)
    motion.spines[:].set_visible(False)
    motion.set_axisbelow(True)
    motion.grid(axis="x", color="#d9e2ec", linewidth=0.9)
    motion.grid(axis="y", color="#edf1f5", linewidth=0.8)
    motion.margins(x=0.14)
    motion.legend(
        frameon=False,
        loc="lower left",
        bbox_to_anchor=(0.0, 1.0),
        ncol=3,
        fontsize=9.5,
        labelcolor=INK,
        columnspacing=1.0,
        handletextpad=0.3,
    )
    motion.set_title("Trajectory duration (s)", loc="left", pad=28, fontsize=13.5, color=INK, weight="bold")

    fig.text(
        0.071,
        0.026,
        "Bars show medians; whiskers span 10th–90th percentiles across paths and repeats. "
        "n is the number of grid points, the same for every engine with a grid.\n"
        "TOPPRA3 uses QuinticSpline with enforcement on. "
        "zuegig has no grid and chooses its own motion between the waypoints.",
        fontsize=10.0,
        color=SUBTLE,
    )
    fig.savefig(target, dpi=135)


def read_summary(filename):
    with filename.open(newline="") as f:
        return [
            {k: v if k in ("engine", "case", "output") else float(v) for k, v in row.items()}
            for row in csv.DictReader(f)
        ]


def summarize(directory):
    trials = directory / "trials.csv"
    if trials.exists():
        with trials.open(newline="") as f:
            rows = list(csv.DictReader(f))
        write_csv(directory / "summary.csv", aggregate(rows, per_path=True))
        write_csv(directory / "scaling.csv", aggregate(rows, per_path=False))

    pooled = read_summary(directory / "scaling.csv")
    by_path = read_summary(directory / "summary.csv")
    third_pooled = [r for r in pooled if r["output"] in THIRD_ORDER]
    third_by_path = [r for r in by_path if r["output"] in THIRD_ORDER]
    for output in sorted({r["output"] for r in pooled} - set(THIRD_ORDER)):
        chart(
            output,
            [r for r in pooled if r["output"] == output],
            [r for r in by_path if r["output"] == output],
            third_pooled,
            third_by_path,
            directory / f"{output}.png",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    summarize(parser.parse_args().directory)
