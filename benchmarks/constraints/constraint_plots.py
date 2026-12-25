"""Plot planning time by constraint set from summary.csv and paths.csv."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import numpy as np

VERSIONS = {
    "before": ("vegam main (f110d38)", "#257de0"),
    "after": ("vegam PR 58 (a5ec91b)", "#f47230"),
}
CONSTRAINTS = (
    "Joint velocity",
    "+ Joint acceleration",
    "+ Joint torque",
    "+ Joint jerk",
    "+ Joint torque rate",
    "+ Tool velocity (norm)",
    "+ Tool acceleration (norm)",
    "+ Tool jerk (norm)",
    "+ Tool velocity (per axis)",
    "+ Tool acceleration (per axis)",
    "+ Tool jerk (per axis)",
)
LENGTHS = {"very-short": "Very short", "short": "Short", "medium": "Medium", "long": "Long"}
JOINTS = {
    "Shoulder pan": "#00b894",
    "Shoulder lift": "#f2a600",
    "Elbow": "#ee7fac",
    "Wrist 1": "#008a17",
    "Wrist 2": "#6a4ce2",
    "Wrist 3": "#ec4647",
}
INK = "#172f46"
MUTED = "#4a6176"
KEYS = ("length", "path", "constraints", "enforcement", "version")


def write_csv(filename, rows):
    with filename.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(filename):
    with filename.open(newline="") as f:
        return list(csv.DictReader(f))


def aggregate(trials, checks):
    """Fastest and median time of each case, next to the results of its check."""
    times = defaultdict(list)
    for row in trials:
        times[tuple(row[k] for k in KEYS)].append(float(row["compute_ms"]))
    rows = []
    for check in checks:
        key = tuple(check[k] for k in KEYS)
        rows.append(
            dict(
                zip(KEYS, key, strict=True),
                trials=len(times[key]),
                compute_ms=round(min(times[key]), 4),
                median_ms=round(float(np.median(times[key])), 4),
                duration_s=check["duration_s"],
                calls=check["calls"],
                worst_ratio=check["worst_ratio"],
            )
        )
    return rows


def slowest_paths(summary):
    """The path of each length that takes longest to plan, over all cases and both versions."""
    totals = defaultdict(lambda: defaultdict(float))
    for row in summary:
        totals[row["length"]][row["path"]] += float(row["compute_ms"])
    return {length: max(paths, key=paths.get) for length, paths in totals.items()}


def style(axis, title, x_label):
    axis.set_title(title, loc="left", pad=12, size=13.5, color=INK, weight="bold")
    axis.set_xlabel(x_label, color=MUTED, size=10.5)
    axis.tick_params(colors=MUTED, length=0, labelsize=10, pad=6)
    axis.spines[:].set_visible(False)
    axis.set_axisbelow(True)


def plot(length, rows, positions, target, stepped=False):
    """One figure for the slowest path of a length. `rows` and `positions` are of that path only."""
    from matplotlib.figure import Figure

    figure = Figure(figsize=(15, 13.5), facecolor="white")
    layout = figure.add_gridspec(
        2, 2, left=0.2, right=0.965, top=0.855, bottom=0.06, hspace=0.3, wspace=0.1, height_ratios=[2.5, 1]
    )
    q = np.array([[float(row[f"q{j}"]) for j in range(1, 7)] for row in positions])
    s = np.array([float(row["s"]) for row in positions])
    waypoint = np.array([row["waypoint"] == "1" for row in positions])
    travel = np.linalg.norm(np.diff(q, axis=0), axis=1).sum()
    title_suffix = " (stepped limits)" if stepped else ""
    subtitle_tail = "Stepped 30/100/30% (torque constant)" if stepped else "Each row keeps every constraint above it"
    figure.text(
        0.035, 0.96, f"{LENGTHS[length]} path{title_suffix}: planning time as each constraint is added", size=21,
        weight="bold", color=INK,
    )  # fmt: skip
    figure.text(
        0.035,
        0.935,
        f"UR5e with a 5 kg payload    •    {waypoint.sum()} waypoints, {travel:.2g} rad of joint travel    •    "
        f"Slowest of four paths    •    Automatic grid    •    {subtitle_tail}",
        size=11.5,
        color=MUTED,
    )

    y = np.arange(len(CONSTRAINTS))
    time = {(r["version"], r["enforcement"], int(r["constraints"])): float(r["compute_ms"]) for r in rows}
    bars = [figure.add_subplot(layout[0, i]) for i in range(2)]
    for axis, enforcement, title in zip(
        bars, ("on", "off"), ("Enforcement on (default)", "Enforcement off"), strict=True
    ):
        style(axis, title, "Planning time (ms)")
        for i, (version, (label, color)) in enumerate(VERSIONS.items()):
            values = [time[version, enforcement, n + 1] for n in y]
            container = axis.barh(y + 0.38 * (i - 0.5), values, height=0.34, color=color, label=label)
            labels = [f"{v:.2f}" if v < 0.995 else f"{v:.1f}" for v in values]
            axis.bar_label(container, labels, padding=5, color=INK, size=10)
        axis.set_xlim(0, 1.1 * max(time.values()))
        axis.set_ylim(len(y) - 0.45, -0.55)
        axis.set_yticks(y, CONSTRAINTS if enforcement == "on" else [])
        axis.tick_params(axis="y", labelsize=11.5, labelcolor=INK)
        axis.grid(axis="x", color="#e1e9f0", linewidth=0.9)
    figure.legend(
        *bars[0].get_legend_handles_labels(), loc="upper left", bbox_to_anchor=(0.028, 0.925), ncol=2, fontsize=12,
        frameon=False, labelcolor=INK, handlelength=1, handleheight=1,
    )  # fmt: skip

    axis = figure.add_subplot(layout[1, :])
    x_label = (
        "Path position (0 to 1, dots mark the waypoints; shaded outer thirds use 30% limits except torque)"
        if stepped
        else "Path position (0 to 1, dots mark the waypoints)"
    )
    style(axis, "Joint positions along the path (rad)", x_label)
    if stepped:
        for lo, hi in ((0.0, 1.0 / 3.0), (2.0 / 3.0, 1.0)):
            axis.axvspan(lo, hi, color="#e1e9f0", alpha=0.45, zorder=0)
        for boundary in (1.0 / 3.0, 2.0 / 3.0):
            axis.axvline(boundary, color="#b7c6d4", linestyle="--", linewidth=1, zorder=1)
    for values, (joint, color) in zip(q.T, JOINTS.items(), strict=True):
        axis.plot(s, values, color=color, linewidth=2, label=joint)
        axis.plot(s[waypoint], values[waypoint], "o", color=color, ms=6, markeredgecolor="white", markeredgewidth=0.8)
    axis.margins(x=0.01, y=0.08)
    axis.grid(color="#e1e9f0", linewidth=0.9)
    axis.legend(
        loc="lower right", bbox_to_anchor=(1.005, 1), ncol=6, fontsize=10.5, frameon=False, labelcolor=INK,
        handlelength=1.4, columnspacing=1.4,
    )  # fmt: skip
    figure.savefig(target, dpi=120)


def plot_all(directory, stepped=False):
    summary = read_csv(directory / "summary.csv")
    positions = read_csv(directory / "paths.csv")
    for length, path in slowest_paths(summary).items():
        rows = [r for r in summary if (r["length"], r["path"]) == (length, path)]
        plot(length, rows, [r for r in positions if r["length"] == length], directory / f"{length}.png", stepped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--stepped", action="store_true", help="annotate plots for stepped 30/100/30%% limits")
    args = parser.parse_args()
    plot_all(args.directory, stepped=args.stepped)
