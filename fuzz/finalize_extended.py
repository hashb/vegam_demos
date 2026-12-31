#!/usr/bin/env python3
"""Enrich vegam_fuzz_1m raw_summary.json with verified issue metadata and generate plots."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _SCRIPT_DIR.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from fuzz.explain import enrich_directory  # noqa: E402
from fuzz.issues import ISSUE_MAP, ISSUES, REPOS  # noqa: E402
from fuzz.plot_results import plot_all  # noqa: E402

# Family order in ../vegam/tests/fuzz/families.hpp. The seeds of a family start at
# base_seed + its place in this list * SEED_STRIDE, whichever families a run includes.
FAMILY_ORDER = (
    "hairpin_reversals",
    "micro_motions",
    "stationary_and_duplicates",
    "singularity_jumps",
    "dense_smooth_knots",
    "limit_overshoot_enforcement",
    "scaling_and_stiff_ratios",
    "boundary_acceleration_vibration",
    "franka_1khz_cycle_quantize",
    "path_varying_limits",
    "cartesian_tool_and_redundant",
    "dynamic_torque_and_rate",
    "target_duration_sd",
    "bimanual_and_action_chunks",
    "position_bounded_blending",
    "monotonicity_and_invariance",
    "adversarial_invalid_inputs",
    "toppra_vs_toppra3_parity",
    "zuegig",
    "cartesian_6dof_flips",
)
SEED_STRIDE = 10_000_000


def finalize(target_dir: Path, *, planner: str = "mixed", plot: bool = True) -> None:
    raw_path = target_dir / "raw_summary.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))

    raw["meta"]["planner"] = planner

    # Enrich families with verified repos & issue links from fuzz/issues.py
    fam_by_id = {}
    for fam in raw["families"]:
        fid = fam["id"]
        fam["seed_start"] = raw["meta"]["base_seed"] + FAMILY_ORDER.index(fid) * SEED_STRIDE
        matched = [it for it in ISSUES if fid in it["families"]]
        fam["repos"] = sorted({it["repo"] for it in matched})
        fam["issues"] = [
            {
                "id": it["id"],
                "repo": it["repo"],
                "number": it["number"],
                "url": it["url"],
                "title": it["title"],
                "state": it["state"],
            }
            for it in matched
        ]
        fam_by_id[fid] = fam

    # Build 12-repository coverage array
    repo_summaries = []
    for repo in REPOS:
        rid = repo["id"]
        repo_issues = [it for it in ISSUES if it["repo"] == rid]
        linked_fams = sorted({fid for it in repo_issues for fid in it["families"] if fid in fam_by_id})
        cases = sum(fam_by_id[fid]["cases"] for fid in linked_fams)
        ok_sum = sum(fam_by_id[fid]["passed"] + fam_by_id[fid]["expected_reject"] for fid in linked_fams)
        repo_summaries.append({
            "id": rid,
            "name": repo["name"],
            "url": repo["url"],
            "focus": repo["focus"],
            "issue_count": len(repo_issues),
            "families": linked_fams,
            "cases": cases,
            "solver_fail": sum(fam_by_id[fid]["solver_fail"] for fid in linked_fams),
            "oracle_fail": sum(fam_by_id[fid]["oracle_fail"] for fid in linked_fams),
            "exception": sum(fam_by_id[fid]["exception"] for fid in linked_fams),
            "pass_rate_pct": round(100.0 * ok_sum / cases, 4) if cases else 0.0,
            "issues": [
                {
                    "id": it["id"],
                    "number": it["number"],
                    "state": it["state"],
                    "title": it["title"],
                    "summary": it["summary"],
                    "url": it["url"],
                    "families": it["families"],
                }
                for it in repo_issues
            ],
        })

    raw["meta"]["total_repos"] = len(REPOS)
    raw["meta"]["total_issues"] = len(ISSUES)
    raw["repos"] = repo_summaries

    (target_dir / "summary.json").write_text(json.dumps(raw, indent=2), encoding="utf-8")

    csv_fields = [
        "id", "name", "cases", "passed", "expected_reject",
        "solver_fail", "oracle_fail", "exception", "pass_rate_pct",
        "p50_ms", "p95_ms", "max_ms", "worst_v_ratio", "worst_a_ratio",
        "worst_j_ratio", "worst_aux_ratio", "slow_count", "worst_time_scaling",
        "wasm_replayable",
    ]
    with (target_dir / "summary.csv").open("w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=csv_fields)
        w.writeheader()
        for fs in raw["families"]:
            w.writerow({k: fs.get(k) for k in csv_fields})

    # Silence unused import check while guaranteeing single source of truth
    assert ISSUE_MAP
    enrich_directory(target_dir)
    print(f"Finalized {target_dir / 'summary.json'} and {target_dir / 'summary.csv'}")
    if plot:
        plot_all(target_dir, target_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description="Finalize C++17 extended fuzz summary.json and plots.")
    parser.add_argument("--dir", type=str, required=True, help="Directory containing raw_summary.json.")
    parser.add_argument("--planner", choices=("mixed", "toppra3", "zuegig"), default="mixed", help="The --planner of the run.")
    parser.add_argument("--no-plot", action="store_true", help="Skip generating PNG plots.")
    args = parser.parse_args()
    finalize(Path(args.dir).resolve(), planner=args.planner, plot=not args.no_plot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
