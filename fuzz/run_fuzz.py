#!/usr/bin/env python3
"""Parallel runner for the issue-driven vegam TOPP fuzzing suite."""

from __future__ import annotations

import argparse
import csv
import json
import multiprocessing as mp
import os
import platform
import sys
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import vegam

# Allow running either as `python fuzz/run_fuzz.py` or `python -m fuzz.run_fuzz`
_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _SCRIPT_DIR.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from fuzz.explain import enrich_directory  # noqa: E402
from fuzz.families import FAMILIES, FAMILY_MAP, set_conservative_options  # noqa: E402
from fuzz.issues import ISSUE_MAP, ISSUES, REPOS  # noqa: E402


def _worker(task: tuple[str, int, bool, bool]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Top-level picklable worker executing a single (family_id, seed, want_specimen, conservative) fuzz case."""
    family_id, seed, want_specimen, conservative = task
    set_conservative_options(conservative)
    fam = FAMILY_MAP[family_id]
    try:
        report, specimen = fam.fn(seed)
        if not want_specimen and report["outcome"] in ("PASS", "EXPECTED_REJECT"):
            # Skip returning specimen for bulk passing cases unless outlier or requested
            max_r = max(
                float(report.get("v_ratio") or 0.0),
                float(report.get("a_ratio") or 0.0),
                float(report.get("j_ratio") or 0.0),
                float(report.get("aux_ratio") or 0.0),
            )
            if max_r <= 1.0005:
                specimen = None
        return report, specimen
    except Exception as exc:
        tb = traceback.format_exc(limit=3)
        report = {
            "family": family_id,
            "seed": seed,
            "outcome": "EXCEPTION",
            "status": type(exc).__name__,
            "message": f"{exc} | {tb.splitlines()[-2].strip() if len(tb.splitlines()) >= 2 else ''}"[:240],
            "failed_checks": ["python_exception"],
            "algorithm": "unknown",
            "dof": 0,
            "n_waypoints": 0,
            "n_gridpoints": 0,
            "solve_ms": 0.0,
            "duration_s": None,
            "v_ratio": None,
            "a_ratio": None,
            "j_ratio": None,
            "fd_v_ratio": None,
            "fd_a_ratio": None,
            "fd_j_ratio": None,
            "aux_ratio": None,
            "end_accel_ratio": None,
            "time_scaling": None,
            "stationary": False,
        }
        return report, None


def _build_histogram(values: list[float], edges: np.ndarray, *, overflow: bool = True) -> dict[str, Any]:
    if not values:
        return {"edges": [float(x) for x in edges], "counts": [0] * (len(edges) - 1), "overflow": 0, "underflow": 0, "total": 0}
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    counts, _ = np.histogram(arr, bins=edges)
    under = int(np.sum(arr < edges[0]))
    over = int(np.sum(arr > edges[-1])) if overflow else 0
    return {
        "edges": [round(float(x), 6) for x in edges],
        "counts": [int(c) for c in counts],
        "underflow": under,
        "overflow": over,
        "total": int(len(arr)),
    }


def _select_specimens(
    failure_specimens: dict[str, list[dict[str, Any]]],
    outlier_specimens: dict[str, list[dict[str, Any]]],
    rep_specimens: dict[str, list[dict[str, Any]]],
    max_failures: int = 44,
    max_reps_per_family: int = 2,
) -> tuple[list[dict[str, Any]], dict[tuple[str, int], str]]:
    """Curate a compact, representative specimen set for specimens.json."""
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    id_map: dict[tuple[str, int], str] = {}

    # 1. Failures first, round-robin across families so every failing family gets represented
    fail_lists = [list(v) for v in failure_specimens.values() if v]
    idx = 0
    while len(selected) < max_failures and fail_lists:
        progressed = False
        for lst in fail_lists:
            if idx < len(lst) and len(selected) < max_failures:
                sp = lst[idx]
                key = (sp["family"], sp["seed"])
                if key not in seen:
                    seen.add(key)
                    sid = f"{sp['family']}:{sp['seed']}"
                    sp["id"] = sid
                    selected.append(sp)
                    id_map[key] = sid
                    progressed = True
        if not progressed:
            break
        idx += 1

    # 2. Top near-limit outliers (worst v/a/j ratios that still passed)
    all_outliers = []
    for lst in outlier_specimens.values():
        all_outliers.extend(lst)
    def _outlier_score(sp: dict[str, Any]) -> float:
        n = sp.get("native", {})
        return max(float(n.get("v_ratio") or 0), float(n.get("a_ratio") or 0), float(n.get("j_ratio") or 0), float(n.get("aux_ratio") or 0))
    all_outliers.sort(key=_outlier_score, reverse=True)
    added_outliers = 0
    for sp in all_outliers:
        if added_outliers >= 14:
            break
        key = (sp["family"], sp["seed"])
        if key not in seen:
            seen.add(key)
            sid = f"{sp['family']}:{sp['seed']}"
            sp["id"] = sid
            sp["outlier"] = True
            selected.append(sp)
            id_map[key] = sid
            added_outliers += 1

    # 3. Representative passing/expected-reject cases per family
    for fam in FAMILIES:
        lst = rep_specimens.get(fam.id, [])
        taken = 0
        for sp in lst:
            if taken >= max_reps_per_family:
                break
            key = (sp["family"], sp["seed"])
            if key not in seen:
                seen.add(key)
                sid = f"{sp['family']}:{sp['seed']}"
                sp["id"] = sid
                selected.append(sp)
                id_map[key] = sid
                taken += 1

    return selected, id_map


def _safe_max(vals: list[float]) -> float | None:
    arr = [v for v in vals if v is not None and np.isfinite(v)]
    return round(float(max(arr)), 6) if arr else None


def _safe_pct(vals: list[float], q: float) -> float | None:
    arr = [v for v in vals if v is not None and np.isfinite(v)]
    return round(float(np.percentile(arr, q)), 4) if arr else None


def run(args: argparse.Namespace) -> int:
    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    selected_fams = FAMILIES
    if args.families:
        wanted = {x.strip() for x in args.families.split(",") if x.strip()}
        unknown = wanted - set(FAMILY_MAP.keys())
        if unknown:
            print(f"Unknown families: {sorted(unknown)}", file=sys.stderr)
            return 2
        selected_fams = [f for f in FAMILIES if f.id in wanted]

    conservative = bool(getattr(args, "conservative", False) or getattr(args, "preset", "default") == "conservative")
    preset_name = "conservative" if conservative else "default"
    set_conservative_options(conservative)

    base_n = 50 if args.quick else args.cases_per_family
    tasks: list[tuple[str, int, bool, bool]] = []
    for fi, fam in enumerate(selected_fams):
        count = base_n if args.uniform else max(10, int(round(base_n * fam.default_weight)))
        fam_base_seed = args.seed + fi * 100_000
        # Capture specimens for the first 3 seeds of each family deterministically
        for i in range(count):
            tasks.append((fam.id, fam_base_seed + i, i < 3, conservative))

    workers = max(1, min(args.workers, len(tasks)))
    print(f"Running {len(tasks)} fuzz cases across {len(selected_fams)} families (workers={workers}, vegam={vegam.__version__}, preset={preset_name})...")

    t0 = time.perf_counter()
    trials_path = out_dir / "trials.jsonl"

    reports: list[dict[str, Any]] = []
    failure_specimens: dict[str, list[dict[str, Any]]] = defaultdict(list)
    outlier_specimens: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rep_specimens: dict[str, list[dict[str, Any]]] = defaultdict(list)

    with trials_path.open("w", encoding="utf-8") as log_f:
        if workers == 1:
            it = map(_worker, tasks)
            pool = None
        else:
            pool = mp.Pool(processes=workers)
            it = pool.imap_unordered(_worker, tasks, chunksize=16)

        try:
            for done, (report, specimen) in enumerate(it, 1):
                reports.append(report)
                log_f.write(json.dumps(report) + "\n")
                if specimen is not None:
                    fid = report["family"]
                    outcome = report["outcome"]
                    if outcome in ("SOLVER_FAIL", "ORACLE_FAIL", "EXCEPTION"):
                        if len(failure_specimens[fid]) < 8:
                            failure_specimens[fid].append(specimen)
                    else:
                        if len(rep_specimens[fid]) < 3:
                            rep_specimens[fid].append(specimen)
                        max_r = max(
                            float(report.get("v_ratio") or 0.0),
                            float(report.get("a_ratio") or 0.0),
                            float(report.get("j_ratio") or 0.0),
                            float(report.get("aux_ratio") or 0.0),
                        )
                        if max_r > 1.0005 and len(outlier_specimens[fid]) < 4:
                            outlier_specimens[fid].append(specimen)
                if done % 1000 == 0 or done == len(tasks):
                    el = time.perf_counter() - t0
                    print(f"  [{done:>5}/{len(tasks)}] {el:5.1f}s ({done/max(el,1e-6):.0f} cases/s)", flush=True)
        finally:
            if pool is not None:
                pool.close()
                pool.join()

    elapsed = time.perf_counter() - t0
    reports.sort(key=lambda r: (r["family"], r["seed"]))

    specimens, specimen_id_map = _select_specimens(failure_specimens, outlier_specimens, rep_specimens)

    # Aggregate global & per-family metrics
    by_family: dict[str, list[dict[str, Any]]] = defaultdict(list)
    status_counts: Counter[str] = Counter()
    subkind_counts: Counter[str] = Counter()
    outcome_counts: Counter[str] = Counter()
    all_solve_ms: list[float] = []
    all_v: list[float] = []
    all_a: list[float] = []
    all_j: list[float] = []
    all_fda: list[float] = []
    all_slow_count = 0
    all_worst_ts = 0.0
    all_worst_slow_seed: int | None = None

    for r in reports:
        by_family[r["family"]].append(r)
        outcome_counts[r["outcome"]] += 1
        status_counts[str(r.get("status", "UNKNOWN"))] += 1
        if r.get("subkind"):
            subkind_counts[str(r["subkind"])] += 1
        if r.get("solve_ms") is not None and r["solve_ms"] >= 0:
            all_solve_ms.append(float(r["solve_ms"]))
        if r.get("v_ratio") is not None:
            all_v.append(float(r["v_ratio"]))
        if r.get("a_ratio") is not None:
            all_a.append(float(r["a_ratio"]))
        if r.get("j_ratio") is not None:
            all_j.append(float(r["j_ratio"]))
        if r.get("fd_a_ratio") is not None:
            all_fda.append(float(r["fd_a_ratio"]))
        if r.get("slow_trajectory"):
            all_slow_count += 1
            tsv = float(r.get("time_scaling") or 0.0)
            if tsv > all_worst_ts:
                all_worst_ts = tsv
                all_worst_slow_seed = int(r["seed"])

    family_summaries: list[dict[str, Any]] = []
    for fam in selected_fams:
        rows = by_family.get(fam.id, [])
        oc = Counter(r["outcome"] for r in rows)
        n_ok = oc["PASS"] + oc["EXPECTED_REJECT"]
        ms_vals = [float(r["solve_ms"]) for r in rows if r.get("solve_ms") is not None]
        v_vals = [float(r["v_ratio"]) for r in rows if r.get("v_ratio") is not None]
        a_vals = [float(r["a_ratio"]) for r in rows if r.get("a_ratio") is not None]
        j_vals = [float(r["j_ratio"]) for r in rows if r.get("j_ratio") is not None]
        aux_vals = [float(r["aux_ratio"]) for r in rows if r.get("aux_ratio") is not None]
        slow_rows = [r for r in rows if r.get("slow_trajectory")]
        worst_slow_row = max(slow_rows, key=lambda r: float(r.get("time_scaling") or 0.0), default=None)
        reasons: Counter[str] = Counter()
        for r in rows:
            if r["outcome"] in ("SOLVER_FAIL", "ORACLE_FAIL", "EXCEPTION"):
                tag = r["outcome"] + ":" + (",".join(r.get("failed_checks") or []) or str(r.get("status", "")))
                reasons[tag] += 1
        family_summaries.append({
            "id": fam.id,
            "name": fam.name,
            "description": fam.description,
            "wasm_replayable": fam.wasm_replayable,
            "repos": list(fam.repos),
            "issues": [
                {
                    "id": iid,
                    "repo": ISSUE_MAP[iid]["repo"],
                    "number": ISSUE_MAP[iid]["number"],
                    "url": ISSUE_MAP[iid]["url"],
                    "title": ISSUE_MAP[iid]["title"],
                    "state": ISSUE_MAP[iid]["state"],
                }
                for iid in fam.issues
            ],
            "cases": len(rows),
            "passed": oc["PASS"],
            "expected_reject": oc["EXPECTED_REJECT"],
            "solver_fail": oc["SOLVER_FAIL"],
            "oracle_fail": oc["ORACLE_FAIL"],
            "exception": oc["EXCEPTION"],
            "pass_rate_pct": round(100.0 * n_ok / len(rows), 2) if rows else 0.0,
            "p50_ms": _safe_pct(ms_vals, 50),
            "p95_ms": _safe_pct(ms_vals, 95),
            "max_ms": _safe_max(ms_vals),
            "worst_v_ratio": _safe_max(v_vals),
            "worst_a_ratio": _safe_max(a_vals),
            "worst_j_ratio": _safe_max(j_vals),
            "worst_aux_ratio": _safe_max(aux_vals),
            "slow_count": len(slow_rows),
            "worst_time_scaling": round(float(worst_slow_row["time_scaling"]), 5) if worst_slow_row else None,
            "worst_slow_seed": int(worst_slow_row["seed"]) if worst_slow_row else None,
            "top_failure_reasons": [{"reason": k, "count": v} for k, v in reasons.most_common(5)],
        })

    # Repo coverage summaries (all 12 repos)
    fam_by_id = {f["id"]: f for f in family_summaries}
    repo_summaries: list[dict[str, Any]] = []
    for repo in REPOS:
        rid = repo["id"]
        repo_issues = [it for it in ISSUES if it["repo"] == rid]
        linked_fams = sorted({fid for it in repo_issues for fid in it["families"] if fid in fam_by_id})
        cases = sum(fam_by_id[fid]["cases"] for fid in linked_fams)
        ok_sum = sum(fam_by_id[fid]["passed"] + fam_by_id[fid]["expected_reject"] for fid in linked_fams)
        sf_sum = sum(fam_by_id[fid]["solver_fail"] for fid in linked_fams)
        of_sum = sum(fam_by_id[fid]["oracle_fail"] for fid in linked_fams)
        ex_sum = sum(fam_by_id[fid]["exception"] for fid in linked_fams)
        repo_summaries.append({
            "id": rid,
            "name": repo["name"],
            "url": repo["url"],
            "focus": repo["focus"],
            "issue_count": len(repo_issues),
            "families": linked_fams,
            "cases": cases,
            "solver_fail": sf_sum,
            "oracle_fail": of_sum,
            "exception": ex_sum,
            "pass_rate_pct": round(100.0 * ok_sum / cases, 2) if cases else 0.0,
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

    # Stratified scatter sample (~1200 points, always including all failures and specimens)
    rng = np.random.default_rng(args.seed + 999)
    must_keep = [r for r in reports if r["outcome"] in ("SOLVER_FAIL", "ORACLE_FAIL", "EXCEPTION") or (r["family"], r["seed"]) in specimen_id_map]
    must_keys = {(r["family"], r["seed"]) for r in must_keep}
    if len(must_keep) > 600:
        # Cap extreme failure floods while keeping diversity across families
        must_keep = [must_keep[i] for i in np.linspace(0, len(must_keep) - 1, 600, dtype=int)]
    pool_pass = [r for r in reports if (r["family"], r["seed"]) not in must_keys and r.get("solve_ms", 0) > 0]
    target_pass = max(0, 1200 - len(must_keep))
    if len(pool_pass) > target_pass:
        pick_idx = rng.choice(len(pool_pass), size=target_pass, replace=False)
        chosen_pass = [pool_pass[int(i)] for i in pick_idx]
    else:
        chosen_pass = pool_pass

    scatter_sample = []
    for r in must_keep + chosen_pass:
        key = (r["family"], r["seed"])
        pt = {
            "family": r["family"],
            "seed": r["seed"],
            "dof": r["dof"],
            "n_waypoints": r["n_waypoints"],
            "solve_ms": round(float(r["solve_ms"]), 3),
            "duration_s": round(float(r["duration_s"]), 4) if r.get("duration_s") is not None else None,
            "v_ratio": round(float(r["v_ratio"]), 5) if r.get("v_ratio") is not None else None,
            "a_ratio": round(float(r["a_ratio"]), 5) if r.get("a_ratio") is not None else None,
            "j_ratio": round(float(r["j_ratio"]), 5) if r.get("j_ratio") is not None else None,
            "outcome": r["outcome"],
            "status": r.get("status", ""),
        }
        if key in specimen_id_map:
            pt["specimen_id"] = specimen_id_map[key]
        scatter_sample.append(pt)

    # Histograms (zoomed near 1.0 + full + log-spaced solve_ms)
    zoom_edges = np.linspace(0.95, 1.02, 29)
    full_edges = np.linspace(0.0, 1.2, 25)
    ms_edges = np.geomspace(0.02, 500.0, 26)
    histograms = {
        "v_ratio": {
            "zoom": _build_histogram(all_v, zoom_edges),
            "full": _build_histogram(all_v, full_edges),
        },
        "a_ratio": {
            "zoom": _build_histogram(all_a, zoom_edges),
            "full": _build_histogram(all_a, full_edges),
        },
        "j_ratio": {
            "zoom": _build_histogram(all_j, zoom_edges),
            "full": _build_histogram(all_j, full_edges),
        },
        "solve_ms": _build_histogram(all_solve_ms, ms_edges),
    }

    total_cases = len(reports)
    total_ok = outcome_counts["PASS"] + outcome_counts["EXPECTED_REJECT"]
    summary: dict[str, Any] = {
        "meta": {
            "vegam_version": getattr(vegam, "__version__", "unknown"),
            "preset": preset_name,
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "platform": f"{platform.system()} {platform.machine()}",
            "python_version": platform.python_version(),
            "workers": workers,
            "base_seed": args.seed,
            "total_cases": total_cases,
            "total_families": len(selected_fams),
            "total_repos": len(REPOS),
            "total_issues": len(ISSUES),
            "elapsed_s": round(elapsed, 2),
            "cases_per_sec": round(total_cases / max(elapsed, 1e-6), 1),
        },
        "totals": {
            "passed": outcome_counts["PASS"],
            "expected_reject": outcome_counts["EXPECTED_REJECT"],
            "solver_fail": outcome_counts["SOLVER_FAIL"],
            "oracle_fail": outcome_counts["ORACLE_FAIL"],
            "exception": outcome_counts["EXCEPTION"],
            "pass_rate_pct": round(100.0 * total_ok / total_cases, 2) if total_cases else 0.0,
            "median_solve_ms": _safe_pct(all_solve_ms, 50),
            "p95_solve_ms": _safe_pct(all_solve_ms, 95),
            "p99_solve_ms": _safe_pct(all_solve_ms, 99),
            "max_solve_ms": _safe_max(all_solve_ms),
            "worst_v_ratio": _safe_max(all_v),
            "worst_a_ratio": _safe_max(all_a),
            "worst_j_ratio": _safe_max(all_j),
            "worst_fd_a_ratio": _safe_max(all_fda),
            "slow_count": all_slow_count,
            "worst_time_scaling": round(all_worst_ts, 5) if all_slow_count else None,
            "worst_slow_seed": all_worst_slow_seed,
        },
        "status_counts": dict(status_counts.most_common()),
        "subkind_counts": dict(sorted(subkind_counts.items())),
        "families": family_summaries,
        "repos": repo_summaries,
        "histograms": histograms,
        "scatter_sample": scatter_sample,
    }

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out_dir / "specimens.json").write_text(
        json.dumps({"meta": summary["meta"], "specimens": specimens}, indent=2),
        encoding="utf-8",
    )
    enrich_directory(out_dir)

    csv_fields = [
        "id", "name", "cases", "passed", "expected_reject",
        "solver_fail", "oracle_fail", "exception", "pass_rate_pct",
        "p50_ms", "p95_ms", "max_ms", "worst_v_ratio", "worst_a_ratio",
        "worst_j_ratio", "worst_aux_ratio", "slow_count", "worst_time_scaling",
        "wasm_replayable",
    ]
    with (out_dir / "summary.csv").open("w", newline="", encoding="utf-8") as cf:
        w = csv.DictWriter(cf, fieldnames=csv_fields)
        w.writeheader()
        for fs in family_summaries:
            w.writerow({k: fs.get(k) for k in csv_fields})

    # Print summary table
    print("\n" + "=" * 124)
    print(
        f"{'Family':<32} {'N':>5} {'Pass%':>7} {'SF':>4} {'OF':>4} {'EX':>3} "
        f"{'p50ms':>7} {'p95ms':>7} {'maxV':>7} {'maxA':>7} {'maxJ':>7} {'Slow':>5} {'maxTS':>7}"
    )
    print("-" * 124)
    for fs in family_summaries:
        def _f(v: float | None, fmt: str = "{:.3f}") -> str:
            return fmt.format(v) if v is not None else "—"
        print(
            f"{fs['id']:<32} {fs['cases']:>5} {fs['pass_rate_pct']:>6.2f}% "
            f"{fs['solver_fail']:>4} {fs['oracle_fail']:>4} {fs['exception']:>3} "
            f"{_f(fs['p50_ms'], '{:.2f}'):>7} {_f(fs['p95_ms'], '{:.2f}'):>7} "
            f"{_f(fs['worst_v_ratio']):>7} {_f(fs['worst_a_ratio']):>7} {_f(fs['worst_j_ratio']):>7} "
            f"{fs['slow_count']:>5} {_f(fs['worst_time_scaling']):>7}"
        )
    print("-" * 124)
    t = summary["totals"]
    print(
        f"{'TOTAL':<32} {total_cases:>5} {t['pass_rate_pct']:>6.2f}% "
        f"{t['solver_fail']:>4} {t['oracle_fail']:>4} {t['exception']:>3} "
        f"{t['median_solve_ms'] or 0:>7.2f} {t['p95_solve_ms'] or 0:>7.2f} "
        f"{t['worst_v_ratio'] or 0:>7.3f} {t['worst_a_ratio'] or 0:>7.3f} {t['worst_j_ratio'] or 0:>7.3f} "
        f"{t['slow_count']:>5} {t['worst_time_scaling'] or 0:>7.3f}"
    )
    if t["slow_count"]:
        worst_notes = [
            f"{fs['id']}:{fs['worst_slow_seed']} ({fs['worst_time_scaling']:.3f}x)"
            for fs in family_summaries
            if fs["slow_count"] > 0
        ]
        print(f"Slow (time_scaling > 1.05): {t['slow_count']} · worst: " + ", ".join(worst_notes))
    if subkind_counts:
        print("Subkinds: " + ", ".join(f"{k}={v}" for k, v in sorted(subkind_counts.items())))
    print(f"Elapsed: {elapsed:.2f}s ({summary['meta']['cases_per_sec']:.0f} cases/s) · Specimens saved: {len(specimens)}")
    print(f"Output: {out_dir}")

    if args.plot:
        from fuzz.plot_results import plot_all
        plot_all(out_dir, out_dir)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Issue-driven TOPP fuzzing suite for vegam.")
    parser.add_argument("--cases-per-family", type=int, default=600, help="Base case count per family (scaled by default_weight unless --uniform).")
    parser.add_argument("--uniform", action="store_true", help="Run the exact same case count for every family.")
    parser.add_argument("--quick", action="store_true", help="Quick smoke run (50 base cases per family).")
    parser.add_argument("--families", type=str, default="", help="Comma-separated subset of family IDs.")
    parser.add_argument("--seed", type=int, default=20261221, help="Base PRNG seed.")
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 4, 12), help="Worker processes.")
    parser.add_argument("--output-dir", type=str, default=str(_SCRIPT_DIR / "results"), help="Directory for output files.")
    parser.add_argument("--preset", choices=("default", "conservative"), default="default", help="vegam PlanOptions preset (default or conservative).")
    parser.add_argument("--conservative", action="store_true", help="Shorthand for --preset conservative.")
    parser.add_argument("--plot", action="store_true", help="Generate overview.png and issues_matrix.png.")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
