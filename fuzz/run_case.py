#!/usr/bin/env python3
"""Unified deterministic single-case runner for the vegam TOPP fuzzing suites.

Materializes any single case from the 1M C++17 suite (``extended-1m``) or the
9.3K Python suite (``standard``) on demand with zero per-case disk storage.

Accepted case reference formats:
  - ``cpp:<family>:<seed>``  (canonical 1M C++17 ID)
  - ``py:<family>:<seed>``   (canonical Python ID)
  - ``<family>:<seed>``      (uses --dataset engine)
  - ``<family>#<k>``         (0-based index within family)
  - ``#<global_idx>`` or ``<global_idx>``  (0-based index across dataset)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _SCRIPT_DIR.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from fuzz.explain import explain_specimen  # noqa: E402

DATASETS: dict[str, dict[str, Any]] = {
    "extended-1m": {
        "dir": _ROOT_DIR / "fuzz" / "results" / "extended-1m",
        "engine": "cpp",
        "stride": 10_000_000,
        "strict": False,
    },
    "extended-1m-strict": {
        "dir": _ROOT_DIR / "fuzz" / "results" / "extended-1m-strict",
        "engine": "cpp",
        "stride": 10_000_000,
        "strict": True,
    },
    "extended-1m-toppra3": {
        "dir": _ROOT_DIR / "fuzz" / "results" / "extended-1m-toppra3",
        "engine": "cpp",
        "stride": 10_000_000,
        "strict": False,
        "planner": "toppra3",
    },
    "extended-1m-toppra3-strict": {
        "dir": _ROOT_DIR / "fuzz" / "results" / "extended-1m-toppra3-strict",
        "engine": "cpp",
        "stride": 10_000_000,
        "strict": True,
        "planner": "toppra3",
    },
    "extended-1m-zuegig": {
        "dir": _ROOT_DIR / "fuzz" / "results" / "extended-1m-zuegig",
        "engine": "cpp",
        "stride": 10_000_000,
        "strict": False,
        "planner": "zuegig",
    },
    "standard": {
        "dir": _ROOT_DIR / "fuzz" / "results",
        "engine": "py",
        "stride": 100_000,
        "strict": False,
    },
    "standard-strict": {
        "dir": _ROOT_DIR / "fuzz" / "results" / "strict",
        "engine": "py",
        "stride": 100_000,
        "strict": True,
    },
}

_UINT64_MAX = (1 << 64) - 1
_INDEX_CACHE: dict[str, dict[str, Any]] = {}
_INDEX_LOCK = threading.Lock()
_CPP_BIN = _ROOT_DIR / "build" / "fuzz" / "native" / "vegam_fuzz_1m"


def cpp_binary_path() -> Path:
    return _CPP_BIN


def load_dataset_index(dataset_name: str = "extended-1m") -> dict[str, Any]:
    if dataset_name not in DATASETS:
        raise ValueError(f"Unknown dataset '{dataset_name}'. Expected one of: {', '.join(DATASETS)}.")
    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(dataset_name)
        if cached is not None:
            return cached

        cfg = DATASETS[dataset_name]
        ds_dir: Path = cfg["dir"]
        summary_path = ds_dir / "summary.json"
        if not summary_path.exists():
            raise FileNotFoundError(f"Missing summary.json at {summary_path}")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        meta = summary.get("meta") or {}
        base_seed = int(meta.get("base_seed", 20261221))
        total_cases = int(meta.get("total_cases", 0))
        stride = int(cfg["stride"])
        engine = str(cfg["engine"])

        families: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        cursor = 0
        for idx, fam in enumerate(summary.get("families") or []):
            fid = str(fam["id"])
            cases = int(fam["cases"])
            seed_start = int(fam.get("seed_start", base_seed + idx * stride))
            entry = {
                "idx": idx,
                "id": fid,
                "name": str(fam.get("name") or fid),
                "cases": cases,
                "seed_start": seed_start,
                "seed_end": seed_start + cases,
                "global_start": cursor,
                "global_end": cursor + cases,
            }
            families.append(entry)
            by_id[fid] = entry
            cursor += cases

        index = {
            "dataset": dataset_name,
            "dir": ds_dir,
            "engine": engine,
            "stride": stride,
            "base_seed": base_seed,
            "total_cases": total_cases or cursor,
            "families": families,
            "by_id": by_id,
        }
        _INDEX_CACHE[dataset_name] = index
        return index


def _engine_to_dataset(engine: str, dataset: str = "") -> str:
    """The given dataset if the engine produced it, else the engine's own with the same preset."""
    cfg = DATASETS.get(dataset, {})
    if cfg.get("engine") == engine:
        return dataset
    strict = bool(cfg.get("strict", False))
    if engine == "cpp":
        return "extended-1m-strict" if strict else "extended-1m"
    if engine == "py":
        return "standard-strict" if strict else "standard"
    raise ValueError(f"Unknown engine '{engine}'. Expected 'cpp' or 'py'.")


def _build_ref_info(index: dict[str, Any], fam: dict[str, Any], seed: int, engine: str | None = None) -> dict[str, Any]:
    eng = engine or index["engine"]
    family_index: int | None = None
    global_index: int | None = None
    if fam["seed_start"] <= seed < fam["seed_end"]:
        family_index = seed - fam["seed_start"]
        global_index = fam["global_start"] + family_index
    fid = fam["id"]
    return {
        "engine": eng,
        "dataset": index["dataset"],
        "strict": bool(DATASETS.get(index["dataset"], {}).get("strict", False)),
        "family": fid,
        "seed": seed,
        "case_id": f"{eng}:{fid}:{seed}",
        "id": f"{fid}:{seed}",
        "family_index": family_index,
        "family_cases": fam["cases"],
        "global_index": global_index,
        "total_cases": index["total_cases"],
    }


def _parse_uint(raw: str, label: str) -> int:
    if not raw or not raw.isdigit():
        raise ValueError(f"Invalid {label} '{raw}': expected a non-negative integer.")
    val = int(raw, 10)
    if val < 0 or val > _UINT64_MAX:
        raise ValueError(f"{label.capitalize()} {val} is out of uint64 range.")
    return val


def parse_case_ref(
    ref: str,
    dataset: str = "extended-1m",
    default_engine: str | None = None,
) -> dict[str, Any]:
    text = (ref or "").strip()
    if not text:
        raise ValueError("Empty case reference.")

    if default_engine is not None and default_engine not in ("cpp", "py"):
        raise ValueError(f"Invalid engine '{default_engine}'. Expected 'cpp' or 'py'.")

    # 1. Global index: "#543210" or "543210"
    if text.startswith("#") or text.isdigit():
        raw_idx = text[1:] if text.startswith("#") else text
        gidx = _parse_uint(raw_idx, "global index")
        target_ds = _engine_to_dataset(default_engine, dataset) if default_engine else dataset
        index = load_dataset_index(target_ds)
        if gidx >= index["total_cases"]:
            raise ValueError(
                f"Global index {gidx} out of range for dataset '{index['dataset']}' "
                f"(0..{index['total_cases'] - 1})."
            )
        for fam in index["families"]:
            if fam["global_start"] <= gidx < fam["global_end"]:
                seed = fam["seed_start"] + (gidx - fam["global_start"])
                return _build_ref_info(index, fam, seed, index["engine"])
        raise ValueError(f"Global index {gidx} did not map to any family.")

    # 2. Canonical engine-prefixed ID: "cpp:<family>:<seed>" or "py:<family>:<seed>"
    if ":" in text:
        parts = text.split(":")
        if len(parts) == 3 and parts[0] in ("cpp", "py"):
            eng, fam_id, seed_str = parts
            index = load_dataset_index(_engine_to_dataset(eng, dataset))
            fam = index["by_id"].get(fam_id)
            if fam is None:
                raise ValueError(f"Unknown family '{fam_id}'.")
            seed = _parse_uint(seed_str, "seed")
            return _build_ref_info(index, fam, seed, eng)
        if len(parts) == 2:
            fam_id, seed_str = parts
            target_ds = _engine_to_dataset(default_engine, dataset) if default_engine else dataset
            index = load_dataset_index(target_ds)
            fam = index["by_id"].get(fam_id)
            if fam is None:
                raise ValueError(f"Unknown family '{fam_id}'.")
            seed = _parse_uint(seed_str, "seed")
            return _build_ref_info(index, fam, seed, default_engine or index["engine"])
        raise ValueError(
            f"Invalid case reference '{text}'. Expected cpp:<family>:<seed>, py:<family>:<seed>, "
            "<family>:<seed>, <family>#<k>, or #<global_idx>."
        )

    # 3. Family-relative index: "<family>#<k>"
    if "#" in text:
        parts = text.split("#")
        if len(parts) != 2:
            raise ValueError(f"Invalid family index reference '{text}'. Expected <family>#<k>.")
        fam_id, k_str = parts[0].strip(), parts[1].strip()
        target_ds = _engine_to_dataset(default_engine, dataset) if default_engine else dataset
        index = load_dataset_index(target_ds)
        fam = index["by_id"].get(fam_id)
        if fam is None:
            raise ValueError(f"Unknown family '{fam_id}'.")
        k = _parse_uint(k_str, "family index")
        if k >= fam["cases"]:
            raise ValueError(
                f"Index {k} out of range for family '{fam_id}' in '{index['dataset']}' "
                f"(0..{fam['cases'] - 1})."
            )
        seed = fam["seed_start"] + k
        return _build_ref_info(index, fam, seed, default_engine or index["engine"])

    raise ValueError(
        f"Unrecognized case reference '{text}'. Expected cpp:<family>:<seed>, py:<family>:<seed>, "
        "<family>:<seed>, <family>#<k>, or #<global_idx>."
    )


def _minimal_specimen(
    family: str,
    seed: int,
    outcome: str,
    status: str,
    message: str,
    failed_checks: list[str],
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    r = report or {}
    return {
        "id": f"{family}:{seed}",
        "family": family,
        "seed": seed,
        "outcome": outcome,
        "status": status,
        "message": message,
        "failed_checks": failed_checks,
        "algorithm": r.get("algorithm") or "auto",
        "dof": int(r.get("dof") or 0),
        "n_waypoints": int(r.get("n_waypoints") or 0),
        "wasm_replayable": False,
        "outlier": False,
        "path_type": "invalid",
        "waypoints": [],
        "options": {
            "algorithm": r.get("algorithm") or "auto",
            "intervals": 0,
            "duration": 0,
            "cycle_time": 0,
            "enforcement": True,
        },
        "native": {
            "solve_ms": r.get("solve_ms"),
            "duration_s": r.get("duration_s"),
            "n_gridpoints": int(r.get("n_gridpoints") or 0),
            "v_ratio": r.get("v_ratio"),
            "a_ratio": r.get("a_ratio"),
            "j_ratio": r.get("j_ratio"),
            "fd_a_ratio": r.get("fd_a_ratio"),
            "aux_ratio": r.get("aux_ratio"),
            "end_accel_ratio": r.get("end_accel_ratio"),
            "time_scaling": r.get("time_scaling"),
            "stationary": bool(r.get("stationary", False)),
        },
    }


def _run_cpp_case(family: str, seed: int, *, strict: bool = False, planner: str = "mixed") -> dict[str, Any]:
    if not _CPP_BIN.exists():
        raise FileNotFoundError(
            f"Native C++17 binary not found at {_CPP_BIN}. Build it with: bash scripts/fuzz.sh 1m-quick"
        )
    preset_flag = "--strict" if strict else "--fast"
    proc = subprocess.run(
        [str(_CPP_BIN), "--case", f"{family}:{seed}", preset_flag, "--planner", planner],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        try:
            err_obj = json.loads(err_text)
            err_text = str(err_obj.get("error") or err_text)
        except json.JSONDecodeError:
            pass
        raise RuntimeError(f"vegam_fuzz_1m failed ({proc.returncode}): {err_text}")
    try:
        sp = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Failed to parse vegam_fuzz_1m JSON output: {exc}") from exc
    sp["id"] = f"{family}:{seed}"
    return sp


def _run_py_case(family: str, seed: int, *, strict: bool = False) -> dict[str, Any]:
    from fuzz.families import FAMILY_MAP, set_strict_options  # lazy import so C++ mode stays fast

    fam = FAMILY_MAP.get(family)
    if fam is None:
        raise ValueError(f"Unknown Python family '{family}'.")
    set_strict_options(strict)
    try:
        report, sp = fam.fn(int(seed))
    except Exception as exc:
        return _minimal_specimen(
            family,
            seed,
            "EXCEPTION",
            type(exc).__name__,
            str(exc)[:240],
            ["python_exception"],
        )
    if sp is None:
        return _minimal_specimen(
            family,
            seed,
            str(report.get("outcome") or "EXCEPTION"),
            str(report.get("status") or "UNKNOWN"),
            str(report.get("message") or ""),
            list(report.get("failed_checks") or []),
            report=report,
        )
    sp = dict(sp)
    sp["id"] = f"{family}:{seed}"
    sp.setdefault("family", family)
    sp.setdefault("seed", seed)
    sp.setdefault("outcome", report.get("outcome", "UNKNOWN"))
    sp.setdefault("status", report.get("status", "UNKNOWN"))
    sp.setdefault("message", report.get("message", ""))
    sp.setdefault("failed_checks", report.get("failed_checks", []))
    return sp


def run_case_specimen(ref_info: dict[str, Any]) -> dict[str, Any]:
    eng = ref_info["engine"]
    fam = ref_info["family"]
    seed = int(ref_info["seed"])
    ds_cfg = DATASETS.get(ref_info.get("dataset") or "", {})
    strict = bool(ref_info.get("strict", ds_cfg.get("strict", False)))
    if eng == "cpp":
        planner = ds_cfg.get("planner", "mixed")
        sp = _run_cpp_case(fam, seed, strict=strict, planner=planner)
    elif eng == "py":
        sp = _run_py_case(fam, seed, strict=strict)
    else:
        raise ValueError(f"Unsupported engine '{eng}'.")

    sp["id"] = ref_info["id"]
    sp["case_id"] = ref_info["case_id"]
    sp["engine"] = eng
    sp["family_index"] = ref_info["family_index"]
    sp["family_cases"] = ref_info["family_cases"]
    sp["global_index"] = ref_info["global_index"]
    sp["total_cases"] = ref_info["total_cases"]
    flags = ""
    if eng == "cpp" and ds_cfg.get("planner"):
        flags += f" --planner {ds_cfg['planner']}"
    if strict:
        flags += " --preset strict"
    sp["local_cmd"] = f"bash scripts/fuzz.sh case {ref_info['case_id']}{flags}"
    sp["plain_english"] = explain_specimen(sp)
    return sp


def _build_zuegig_reproducer(sp: dict[str, Any]) -> str:
    lines = [
        "import numpy as np",
        "import vegam",
        "from vegam import constraint",
        "",
        f"waypoints = np.array({json.dumps(sp.get('waypoints') or [])})",
    ]
    scale = sp.get("scale")
    if scale:
        lines.append(f"scale = lambda s: float(np.interp(s, {json.dumps(scale['s'])}, {json.dumps(scale['v'])}))")
    s_arg = ", scale=scale" if scale else ""
    lines.append("limits = [")
    for key, cls in (("vmax", "JointVelocity"), ("amax", "JointAcceleration"), ("jmax", "JointJerk")):
        limit = sp.get(key) or sp.get(f"{key}_asym")
        # zuegig only takes symmetric jerk limits
        if limit and key == "jmax" and not sp.get(key):
            limit = [min(-lo, hi) for lo, hi in limit]
        if limit:
            lines.append(f"    constraint.{cls}({json.dumps(limit)}{s_arg}),")
    lines.append("]")
    opts = sp.get("options") or {}
    args = [f"{key}=np.array({json.dumps(sp[key])})" for key in ("lower_bound", "upper_bound") if sp.get(key)]
    args += [f"{key}={opts[key]}" for key in ("duration", "cycle_time") if (opts.get(key) or 0) > 0]
    if sp.get("family") == "zuegig":
        lines.append("# Some cases of this family also set max_path_deviation or a limit step at each waypoint.")
        lines.append("# The saved case does not hold those, so the duration can differ.")
    lines.append(f"result = vegam.plan_waypoints({', '.join(['waypoints', 'limits', *args])})")
    lines.append("print(result.status, result.data.message, result.trajectory.duration if result.trajectory else None)")
    return "\n".join(lines)


def build_python_reproducer(sp: dict[str, Any]) -> str:
    """Mirror fuzz/web/replay.js buildPythonReproducer for CLI --repro output."""
    if sp.get("algorithm") == "zuegig":
        return _build_zuegig_reproducer(sp)
    lines = [
        "import numpy as np",
        "import vegam",
        "from vegam import constraint",
    ]
    if sp.get("tool_chain"):
        lines.append("from fuzz.kinematics import make_fr3_like_chain, make_ur5_like_chain")
    if sp.get("dynamics_dof"):
        lines.append("from fuzz.kinematics import PlanarArmDynamics")
    lines.extend([
        "",
        f"waypoints = np.array({json.dumps(sp.get('waypoints') or [])})",
    ])
    ptype = sp.get("path_type")
    lb = sp.get("lower_bound")
    ub = sp.get("upper_bound")
    if ptype == "blended":
        extra_args = []
        if lb is not None and ub is not None:
            extra_args.append(f"lower_bound=np.array({json.dumps(lb)})")
            extra_args.append(f"upper_bound=np.array({json.dumps(ub)})")
        suffix = (", " + ", ".join(extra_args)) if extra_args else ""
        lines.append(f"path = vegam.BlendedPath(waypoints, {json.dumps(sp.get('blend_tolerance'))}{suffix})")
    elif ptype == "hermite":
        lines.append(f"derivs = np.array({json.dumps(sp.get('hermite_derivatives') or [])})")
        lines.append(f"s_pos = np.array({json.dumps(sp.get('path_positions') or [])})")
        lines.append("path = vegam.PiecewisePolyPath.cubic_hermite_spline(waypoints, derivs, s_pos)")
    elif ptype == "linear_smoothed":
        lines.append(
            "coeffs = [np.stack([waypoints[i + 1] - waypoints[i], waypoints[i]]) for i in range(len(waypoints) - 1)]"
        )
        lines.append("raw = vegam.PiecewisePolyPath(coeffs, [float(i) for i in range(len(waypoints))])")
        if lb is not None and ub is not None:
            lines.append(
                f"sopts = vegam.PathSmoothingOptions(lower_bound=np.array({json.dumps(lb)}), "
                f"upper_bound=np.array({json.dumps(ub)}))"
            )
            lines.append(f"path = vegam.smooth_path(raw, {json.dumps(sp.get('smooth_tolerance'))}, options=sopts)")
        else:
            lines.append(f"path = vegam.smooth_path(raw, {json.dumps(sp.get('smooth_tolerance'))})")
    elif ptype == "spline_smoothed":
        bc = json.dumps(sp.get("bc_type") or "clamped")
        lines.append(f"raw = vegam.SplineInterpolator(waypoints, bc_type={bc})")
        if lb is not None and ub is not None:
            lines.append(
                f"sopts = vegam.PathSmoothingOptions(lower_bound=np.array({json.dumps(lb)}), "
                f"upper_bound=np.array({json.dumps(ub)}))"
            )
            lines.append(f"path = vegam.smooth_path(raw, {json.dumps(sp.get('smooth_tolerance'))}, options=sopts)")
        else:
            lines.append(f"path = vegam.smooth_path(raw, {json.dumps(sp.get('smooth_tolerance'))})")
    else:
        pos = sp.get("path_positions")
        pos_arg = f", path_positions=np.array({json.dumps(pos)})" if pos else ""
        if sp.get("bc_order") and sp.get("bc_start") is not None and sp.get("bc_end") is not None:
            order = int(sp["bc_order"])
            bc = (
                f"(({order}, np.array({json.dumps(sp['bc_start'])})), "
                f"({order}, np.array({json.dumps(sp['bc_end'])})))"
            )
        else:
            bc = json.dumps(sp.get("bc_type") or "clamped")
        lines.append(f"path = vegam.SplineInterpolator(waypoints{pos_arg}, bc_type={bc})")

    scale = sp.get("scale")
    if scale:
        lines.append(f"scale = lambda s: float(np.interp(s, {json.dumps(scale['s'])}, {json.dumps(scale['v'])}))")
    s_arg = ", scale=scale" if scale else ""
    tool_chain = sp.get("tool_chain")
    tool_scale = sp.get("tool_scale")
    ts_arg = ""
    if tool_chain:
        fn = "make_fr3_like_chain" if "fr3" in tool_chain else "make_ur5_like_chain"
        lines.append(f"chain = {fn}()")
        if tool_scale:
            lines.append(
                f"tool_scale = lambda s: float(np.interp(s, {json.dumps(tool_scale['s'])}, {json.dumps(tool_scale['v'])}))"
            )
            ts_arg = ", scale=tool_scale"
    dyn_dof = sp.get("dynamics_dof")
    if dyn_dof:
        lines.append(f"dyn = PlanarArmDynamics({int(dyn_dof)})")

    lines.append("limits = [")
    if sp.get("vmax"):
        lines.append(f"    constraint.JointVelocity({json.dumps(sp['vmax'])}{s_arg}),")
    elif sp.get("vmax_asym"):
        lines.append(f"    constraint.JointVelocity({json.dumps(sp['vmax_asym'])}{s_arg}),")
    if sp.get("amax"):
        lines.append(f"    constraint.JointAcceleration({json.dumps(sp['amax'])}{s_arg}),")
    elif sp.get("amax_asym"):
        lines.append(f"    constraint.JointAcceleration({json.dumps(sp['amax_asym'])}{s_arg}),")
    if sp.get("jmax"):
        lines.append(f"    constraint.JointJerk({json.dumps(sp['jmax'])}{s_arg}),")
    elif sp.get("jmax_asym"):
        lines.append(f"    constraint.JointJerk({json.dumps(sp['jmax_asym'])}{s_arg}),")
    if tool_chain:
        is_axis = sp.get("tool_mode") == "axis"
        if sp.get("tool_v_lim"):
            vval = sp["tool_v_lim"]
            cls = "ToolVelocity" if is_axis else "ToolVelocityNorm"
            lit = json.dumps(vval if is_axis else (vval[0] if isinstance(vval, list) else vval))
            lines.append(f"    constraint.{cls}(chain.tool_vel, {lit}{ts_arg}),")
        if sp.get("tool_a_lim"):
            aval = sp["tool_a_lim"]
            cls = "ToolAcceleration" if is_axis else "ToolAccelerationNorm"
            lit = json.dumps(aval if is_axis else (aval[0] if isinstance(aval, list) else aval))
            lines.append(f"    constraint.{cls}(chain.tool_acc, {lit}{ts_arg}),")
        if sp.get("tool_j_lim"):
            jval = sp["tool_j_lim"]
            cls = "ToolJerk" if is_axis else "ToolJerkNorm"
            lit = json.dumps(jval if is_axis else (jval[0] if isinstance(jval, list) else jval))
            lines.append(f"    constraint.{cls}(chain.tool_jerk, {lit}{ts_arg}),")
    if dyn_dof:
        if sp.get("tau_lim"):
            lines.append(f"    constraint.JointTorque(dyn.inv_dyn, {json.dumps(sp['tau_lim'])}),")
        if sp.get("tau_dot_lim"):
            lines.append(
                f"    constraint.JointTorqueRate.from_inverse_dynamics_dot(dyn.inv_dyn_dot, {json.dumps(sp['tau_dot_lim'])}),"
            )
    lines.append("]")
    opts = sp.get("options") or {}
    algo = opts.get("algorithm") or sp.get("algorithm") or "auto"
    opt_parts = [f"algorithm={json.dumps(algo)}"]
    if (opts.get("intervals") or 0) > 0:
        opt_parts.append(f"intervals={opts['intervals']}")
    if sp.get("gridpoints"):
        opt_parts.append(f"gridpoints=np.array({json.dumps(sp['gridpoints'])})")
    if (opts.get("duration") or 0) > 0:
        opt_parts.append(f"duration={opts['duration']}")
    if (opts.get("cycle_time") or 0) > 0:
        opt_parts.append(f"cycle_time={opts['cycle_time']}")
    if opts.get("output"):
        opt_parts.append(f"parameterizer={json.dumps(opts['output'])}")
    if opts.get("strict"):
        lines.append(f"options = vegam.strict_plan_options({', '.join(opt_parts)})")
        lines.append("result = vegam.plan(path, limits, options=options)")
    else:
        lines.append(f"result = vegam.plan(path, limits, {', '.join(opt_parts)})")
    lines.append("print(result.status, result.data.message, result.trajectory.duration if result.trajectory else None)")
    return "\n".join(lines)


def _format_text(sp: dict[str, Any]) -> str:
    n = sp.get("native") or {}
    g_str = (
        f"#{sp['global_index']:,} / {sp['total_cases']:,}"
        if sp.get("global_index") is not None
        else f"custom seed (dataset size {sp.get('total_cases', 0):,})"
    )
    f_str = (
        f"{sp['family']}#{sp['family_index']:,} / {sp['family_cases']:,}"
        if sp.get("family_index") is not None
        else f"{sp['family']} (seed {sp['seed']})"
    )
    ratios = []
    for k, label in (("v_ratio", "v"), ("a_ratio", "a"), ("j_ratio", "j"), ("fd_a_ratio", "fd_a"), ("aux_ratio", "aux")):
        val = n.get(k)
        if val is not None:
            ratios.append(f"{label}={val:.5f}")
    pe = sp.get("plain_english") or {}
    lines = [
        f"Case ID:      {sp['case_id']}",
        f"Index:        {g_str}  ({f_str})",
        f"Outcome:      {sp['outcome']} · {sp['status']}",
        f"Timing:       solve_ms={n.get('solve_ms')} · duration_s={n.get('duration_s')}",
        f"Ratios:       {' · '.join(ratios) if ratios else '—'}",
        f"Shape:        {sp.get('dof')} DOF, {sp.get('n_waypoints')} waypoints, {sp.get('path_type')}",
    ]
    if sp.get("failed_checks"):
        lines.append(f"Failed checks: {', '.join(sp['failed_checks'])}")
    if sp.get("message"):
        lines.append(f"Message:      {sp['message']}")
    if pe.get("summary"):
        lines.append(f"Tested:       {pe['summary']}")
    if pe.get("why_failed"):
        lines.append(f"Why failed:   {pe['why_failed']}")
    lines.append(f"Local cmd:    {sp['local_cmd']}")
    lines.append(f"Python repro: {sp['local_cmd']} --repro")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect any single vegam TOPP fuzz test case deterministically.")
    parser.add_argument("case_id", help="cpp:<family>:<seed>, py:<family>:<seed>, <family>:<seed>, <family>#<k>, or #<global_idx>")
    parser.add_argument("--dataset", choices=sorted(DATASETS), default="extended-1m", help="Default dataset for unqualified references.")
    parser.add_argument("--engine", choices=("cpp", "py"), default=None, help="Override execution engine (cpp or py).")
    parser.add_argument("--json", action="store_true", help="Emit full specimen JSON.")
    parser.add_argument("--preset", choices=("fast", "strict"), default=None, help="Override PlanOptions preset (fast or strict).")
    parser.add_argument("--planner", choices=("mixed", "toppra3", "zuegig"), default=None, help="C++ suite run to take the case from (default: mixed, which draws TOPPRA or TOPPRA3).")
    parser.add_argument("--repro", action="store_true", help="Emit a standalone Python reproducer script.")
    args = parser.parse_args()

    dataset = args.dataset
    if args.planner is not None:
        suffix = "" if args.planner == "mixed" else f"-{args.planner}"
        dataset = f"extended-1m{suffix}"
        if args.preset == "strict" and f"{dataset}-strict" in DATASETS:
            dataset += "-strict"

    try:
        ref = parse_case_ref(args.case_id, dataset=dataset, default_engine=args.engine)
        if args.preset is not None:
            ref["strict"] = args.preset == "strict"
        sp = run_case_specimen(ref)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(sp, indent=2))
    elif args.repro:
        print(build_python_reproducer(sp))
    else:
        print(_format_text(sp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
