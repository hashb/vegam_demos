#!/usr/bin/env python3
"""Generate static matplotlib figures from fuzz summary.json (and optional trials.jsonl)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


COLORS = {
    "pass": "#1f65d0",
    "expected_reject": "#008b82",
    "solver_fail": "#de6324",
    "oracle_fail": "#d92d20",
    "exception": "#8852db",
    "muted": "#59616c",
    "grid": "#dfe2e6",
    "text": "#191919",
}


def _style_ax(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(COLORS["grid"])
    ax.spines["bottom"].set_color(COLORS["grid"])
    ax.tick_params(colors=COLORS["muted"], labelsize=8.5)
    ax.grid(axis="x", color=COLORS["grid"], linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)


def plot_overview(summary: dict, out_path: Path) -> None:
    fams = summary["families"]
    labels = [f["name"] for f in fams][::-1]
    fams_rev = list(reversed(fams))
    y = np.arange(len(fams_rev))

    fig, axes = plt.subplots(2, 2, figsize=(15, 10.5), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    meta = summary["meta"]
    tot = summary["totals"]
    fig.suptitle(
        f"vegam v{meta['vegam_version']} TOPP Fuzzing Overview  ·  "
        f"{meta['total_cases']:,} cases  ·  {meta['total_families']} families  ·  "
        f"{meta['total_repos']} repos ({meta['total_issues']} issues)  ·  "
        f"Pass rate: {tot['pass_rate_pct']:.2f}%",
        fontsize=12.5,
        fontweight="bold",
        color=COLORS["text"],
        y=0.98,
    )

    # Panel 1: Stacked pass/fail bar by family (%)
    ax = axes[0, 0]
    p_pct = np.array([100.0 * f["passed"] / max(f["cases"], 1) for f in fams_rev])
    r_pct = np.array([100.0 * f["expected_reject"] / max(f["cases"], 1) for f in fams_rev])
    sf_pct = np.array([100.0 * f["solver_fail"] / max(f["cases"], 1) for f in fams_rev])
    of_pct = np.array([100.0 * f["oracle_fail"] / max(f["cases"], 1) for f in fams_rev])
    ex_pct = np.array([100.0 * f["exception"] / max(f["cases"], 1) for f in fams_rev])

    ax.barh(y, p_pct, height=0.68, color=COLORS["pass"], label="PASS")
    ax.barh(y, r_pct, left=p_pct, height=0.68, color=COLORS["expected_reject"], label="EXPECTED_REJECT")
    ax.barh(y, sf_pct, left=p_pct + r_pct, height=0.68, color=COLORS["solver_fail"], label="SOLVER_FAIL")
    ax.barh(y, of_pct, left=p_pct + r_pct + sf_pct, height=0.68, color=COLORS["oracle_fail"], label="ORACLE_FAIL")
    ax.barh(y, ex_pct, left=p_pct + r_pct + sf_pct + of_pct, height=0.68, color=COLORS["exception"], label="EXCEPTION")
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8)
    ax.set_xlim(0, 100)
    ax.set_xlabel("Share of cases (%)", fontsize=9, color=COLORS["muted"])
    ax.set_title("Outcome breakdown by family", fontsize=10.5, fontweight="bold", loc="left", color=COLORS["text"])
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.29), ncol=3, frameon=False, fontsize=7.5)
    _style_ax(ax)

    # Panel 2: Solve time p50 / p95 / max (log scale)
    ax = axes[0, 1]
    p50 = np.array([max(f["p50_ms"] or 0.01, 0.01) for f in fams_rev])
    p95 = np.array([max(f["p95_ms"] or 0.01, 0.01) for f in fams_rev])
    mx = np.array([max(f["max_ms"] or 0.01, 0.01) for f in fams_rev])
    for yi, a, b, c in zip(y, p50, p95, mx):
        ax.plot([a, c], [yi, yi], color="#cbd5e1", linewidth=2.0, zorder=1)
        ax.plot([a, b], [yi, yi], color=COLORS["pass"], linewidth=4.0, alpha=0.85, zorder=2)
    ax.scatter(p50, y, color="#0f172a", s=16, zorder=3, label="p50")
    ax.scatter(p95, y, color=COLORS["pass"], s=20, marker="D", zorder=3, label="p95")
    ax.scatter(mx, y, color=COLORS["solver_fail"], s=18, marker="^", zorder=3, label="max")
    ax.set_xscale("log")
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8)
    ax.set_xlabel("Solve time (ms, log scale)", fontsize=9, color=COLORS["muted"])
    ax.set_title("Solve latency distribution by family", fontsize=10.5, fontweight="bold", loc="left", color=COLORS["text"])
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.25), ncol=3, frameon=False, fontsize=8)
    _style_ax(ax)

    # Panel 3: Peak limit ratio histograms near 1.000
    ax = axes[1, 0]
    hists = summary["histograms"]
    for key, label, col in (
        ("v_ratio", "Velocity ratio", "#1f65d0"),
        ("a_ratio", "Acceleration ratio", "#de6324"),
        ("j_ratio", "Jerk ratio (TOPPRA3)", "#008b82"),
    ):
        zh = hists[key]["zoom"]
        edges = np.asarray(zh["edges"], dtype=float)
        centers = 0.5 * (edges[:-1] + edges[1:])
        counts = np.asarray(zh["counts"], dtype=float)
        ax.plot(centers, counts, linewidth=2.0, color=col, label=f"{label} (>{edges[-1]:.2f}: {zh['overflow']})")
        ax.fill_between(centers, counts, alpha=0.10, color=col)
    ax.axvline(1.0, color=COLORS["oracle_fail"], linestyle="--", linewidth=1.3, label="Limit = 1.000")
    ax.set_xlabel("Peak sampled ratio (value / limit)", fontsize=9, color=COLORS["muted"])
    ax.set_ylabel("Case count", fontsize=9, color=COLORS["muted"])
    ax.set_title("Peak kinematic limit ratios (near 1.000)", fontsize=10.5, fontweight="bold", loc="left", color=COLORS["text"])
    ax.legend(loc="upper left", frameon=False, fontsize=7.8)
    ax.grid(True, color=COLORS["grid"], linewidth=0.7, alpha=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(COLORS["grid"])
    ax.spines["bottom"].set_color(COLORS["grid"])
    ax.tick_params(colors=COLORS["muted"], labelsize=8.5)

    # Panel 4: Complexity vs Solve time scatter
    ax = axes[1, 1]
    pts = summary.get("scatter_sample", [])
    outcome_styles = [
        ("PASS", COLORS["pass"], 0.35, 14),
        ("EXPECTED_REJECT", COLORS["expected_reject"], 0.6, 18),
        ("SOLVER_FAIL", COLORS["solver_fail"], 0.9, 32),
        ("ORACLE_FAIL", COLORS["oracle_fail"], 0.95, 36),
        ("EXCEPTION", COLORS["exception"], 0.95, 36),
    ]
    for outcome, col, alpha, sz in outcome_styles:
        sub = [p for p in pts if p["outcome"] == outcome and p["solve_ms"] and p["solve_ms"] > 0]
        if not sub:
            continue
        xs = np.array([max(1, p["dof"] * p["n_waypoints"]) for p in sub], dtype=float)
        ys = np.array([p["solve_ms"] for p in sub], dtype=float)
        ax.scatter(xs, ys, c=col, alpha=alpha, s=sz, edgecolors="none", label=f"{outcome} ({len(sub)})")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Problem size (DOF × waypoints, log scale)", fontsize=9, color=COLORS["muted"])
    ax.set_ylabel("Solve time (ms, log scale)", fontsize=9, color=COLORS["muted"])
    ax.set_title("Solve time vs problem complexity", fontsize=10.5, fontweight="bold", loc="left", color=COLORS["text"])
    ax.legend(loc="upper left", frameon=False, fontsize=7.5)
    ax.grid(True, color=COLORS["grid"], linewidth=0.7, alpha=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(COLORS["grid"])
    ax.spines["bottom"].set_color(COLORS["grid"])
    ax.tick_params(colors=COLORS["muted"], labelsize=8.5)

    plt.subplots_adjust(left=0.145, right=0.97, top=0.91, bottom=0.10, wspace=0.33, hspace=0.46)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_issues_matrix(summary: dict, out_path: Path) -> None:
    repos = summary["repos"]
    repos_rev = list(reversed(repos))
    y = np.arange(len(repos_rev))
    names = [r["id"] for r in repos_rev]
    issue_counts = np.array([r["issue_count"] for r in repos_rev])
    cases = np.array([r["cases"] for r in repos_rev])
    pass_rates = np.array([r["pass_rate_pct"] for r in repos_rev])
    fails = np.array([r["solver_fail"] + r["oracle_fail"] + r["exception"] for r in repos_rev])

    fig, axes = plt.subplots(1, 3, figsize=(14.5, 6.2), dpi=180, gridspec_kw={"width_ratios": [1.0, 1.15, 1.15]})
    fig.patch.set_facecolor("#ffffff")
    meta = summary["meta"]
    fig.suptitle(
        f"12-Repository TOPP Issue Coverage  ·  {meta['total_issues']} verified issues mapped to {meta['total_families']} fuzz families",
        fontsize=12,
        fontweight="bold",
        color=COLORS["text"],
        y=0.97,
    )

    # Col 1: Mapped issues per repo
    ax = axes[0]
    ax.barh(y, issue_counts, height=0.62, color=COLORS["pass"])
    for yi, v in zip(y, issue_counts):
        ax.text(v + 0.35, yi, str(int(v)), va="center", fontsize=8.5, color=COLORS["text"], fontweight="bold")
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=8.5)
    ax.set_xlim(0, max(issue_counts.max() * 1.18, 4))
    ax.set_xlabel("Verified issues mapped", fontsize=9, color=COLORS["muted"])
    ax.set_title("Issues audited", fontsize=10, fontweight="bold", loc="left", color=COLORS["text"])
    _style_ax(ax)

    # Col 2: Total fuzz cases linked to repo
    ax = axes[1]
    ax.barh(y, cases, height=0.62, color=COLORS["expected_reject"])
    for yi, v in zip(y, cases):
        ax.text(v + cases.max() * 0.02, yi, f"{int(v):,}", va="center", fontsize=8.5, color=COLORS["text"])
    ax.set_yticks(y)
    ax.set_yticklabels([""] * len(y))
    ax.set_xlim(0, max(cases.max() * 1.24, 100))
    ax.xaxis.set_major_locator(plt.MaxNLocator(5))
    ax.xaxis.set_major_formatter(
        plt.FuncFormatter(lambda val, _: f"{int(round(val/1000))}K" if val >= 1000 else str(int(round(val))))
    )
    ax.set_xlabel("Linked fuzz cases", fontsize=9, color=COLORS["muted"])
    ax.set_title("Fuzz volume per repo", fontsize=10, fontweight="bold", loc="left", color=COLORS["text"])
    _style_ax(ax)

    # Col 3: Pass rate % and failure count badges
    ax = axes[2]
    bar_cols = [COLORS["pass"] if pr >= 99.5 else (COLORS["solver_fail"] if pr >= 95.0 else COLORS["oracle_fail"]) for pr in pass_rates]
    ax.barh(y, pass_rates, height=0.62, color=bar_cols)
    for yi, pr, fc in zip(y, pass_rates, fails):
        badge = f"{pr:.2f}% ({fc} fail)" if fc else f"{pr:.2f}%"
        ax.text(min(pr, 99.5) + 0.8 if pr < 78 else pr - 1.2, yi, badge,
                va="center", ha="left" if pr < 78 else "right",
                fontsize=8, color=COLORS["text"] if pr < 78 else "#ffffff", fontweight="bold")
    ax.set_yticks(y)
    ax.set_yticklabels([""] * len(y))
    ax.set_xlim(0, 100)
    ax.set_xlabel("Aggregate pass rate (%)", fontsize=9, color=COLORS["muted"])
    ax.set_title("Pass rate on linked families", fontsize=10, fontweight="bold", loc="left", color=COLORS["text"])
    _style_ax(ax)

    plt.subplots_adjust(left=0.22, right=0.97, top=0.87, bottom=0.12, wspace=0.12)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def plot_all(input_dir: Path, output_dir: Path) -> None:
    summary = json.loads((input_dir / "summary.json").read_text(encoding="utf-8"))
    output_dir.mkdir(parents=True, exist_ok=True)
    plot_overview(summary, output_dir / "overview.png")
    plot_issues_matrix(summary, output_dir / "issues_matrix.png")
    print(f"Wrote {output_dir / 'overview.png'} and {output_dir / 'issues_matrix.png'}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render static matplotlib plots from fuzz summary.json.")
    parser.add_argument("--input-dir", type=str, default=str(Path(__file__).resolve().parent / "results"))
    parser.add_argument("--output-dir", type=str, default="")
    args = parser.parse_args()
    in_dir = Path(args.input_dir).resolve()
    out_dir = Path(args.output_dir).resolve() if args.output_dir else in_dir
    plot_all(in_dir, out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
