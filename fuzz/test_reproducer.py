"""Tests that saved fuzz specimens replay accurately via build_python_reproducer (C7)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fuzz.families import FAMILY_MAP
from fuzz.run_case import build_python_reproducer


def _find_cpp_bin() -> Path | None:
    env = os.environ.get("VEGAM_FUZZ_BIN")
    if env and Path(env).is_file():
        return Path(env)
    for cand in (
        Path("/tmp/build-fuzz/vegam_fuzz_1m"),
        _ROOT / "build" / "fuzz" / "native" / "vegam_fuzz_1m",
    ):
        if cand.is_file():
            return cand
    return None


def _run_repro(sp: dict[str, Any]) -> tuple[str, float | None]:
    script = build_python_reproducer(sp)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    tokens = proc.stdout.strip().split()
    status = tokens[0]
    dur_tok = tokens[-1]
    dur = None if dur_tok == "None" else float(dur_tok)
    return status, dur


_PY_REPRO_CASES = [
    ("hairpin_reversals", 1001),
    ("micro_motions", 1002),
    ("dense_smooth_knots", 1003),  # mode 3: uniform explicit gridpoints
    ("dense_smooth_knots", 1004),  # mode 4: uneven explicit gridpoints
    ("dense_smooth_knots", 1005),  # mode 5: kink-aligned explicit gridpoints
    ("limit_overshoot_enforcement", 1001),
    ("limit_overshoot_enforcement", 1002),
    ("scaling_and_stiff_ratios", 1003),  # mode 3: explicit path_positions
    ("boundary_acceleration_vibration", 1003),  # mode 3: manual BCs
    ("franka_1khz_cycle_quantize", 1001),
    ("path_varying_limits", 1000),
    ("path_varying_limits", 1002),  # mode 2: narrow limit drop
    ("cartesian_tool_and_redundant", 1000),  # UR5 norm
    ("cartesian_tool_and_redundant", 1002),  # UR5 per-axis
    ("cartesian_tool_and_redundant", 1003),  # FR3 per-axis
    ("dynamic_torque_and_rate", 1000),  # 2-DOF
    ("dynamic_torque_and_rate", 1001),  # 3-DOF
    ("target_duration_sd", 1001),  # feasible target
    ("bimanual_and_action_chunks", 1000),  # blended 14-DOF
    ("bimanual_and_action_chunks", 1001),  # noisy spline_smoothed
    ("position_bounded_blending", 1000),  # blended bounded
    ("position_bounded_blending", 1001),  # linear_smoothed bounded
]


@pytest.mark.parametrize("family,seed", _PY_REPRO_CASES)
def test_python_reproducer_matches_duration(family: str, seed: int) -> None:
    report, specimen = FAMILY_MAP[family].fn(seed)
    assert report["outcome"] == "PASS", f"{family}:{seed} did not pass: {report}"
    orig_dur = float(specimen["native"]["duration_s"])
    status, repro_dur = _run_repro(specimen)
    assert status.endswith("OK"), f"{family}:{seed} repro failed: {status}"
    assert repro_dur is not None
    tol = max(1e-3 * orig_dur, 1e-5)
    assert abs(repro_dur - orig_dur) <= tol, (
        f"{family}:{seed} duration mismatch: orig={orig_dur:.6f}s repro={repro_dur:.6f}s"
    )


def test_cpp_reproducer_matches_duration() -> None:
    cpp_bin = _find_cpp_bin()
    if cpp_bin is None:
        pytest.skip("vegam_fuzz_1m binary not built")

    cpp_cases = [
        ("hairpin_reversals", 1001),
        ("dense_smooth_knots", 1003),
        ("dense_smooth_knots", 1004),
        ("dense_smooth_knots", 1005),
        ("scaling_and_stiff_ratios", 1003),
        ("boundary_acceleration_vibration", 1003),
        ("path_varying_limits", 1000),
        ("cartesian_tool_and_redundant", 1000),
        ("cartesian_tool_and_redundant", 1002),
        ("dynamic_torque_and_rate", 1000),
        ("dynamic_torque_and_rate", 1001),
        ("position_bounded_blending", 1000),
        ("position_bounded_blending", 1001),
    ] + [("bimanual_and_action_chunks", 1001 + 2 * i) for i in range(20)]
    for fam, seed in cpp_cases:
        raw = subprocess.check_output([str(cpp_bin), "--case", f"{fam}:{seed}"], text=True)
        sp = json.loads(raw)
        if sp["outcome"] != "PASS":
            continue
        orig_dur = float(sp["native"]["duration_s"])
        status, repro_dur = _run_repro(sp)
        assert status.endswith("OK"), f"cpp:{fam}:{seed} repro failed: {status}"
        assert repro_dur is not None
        # A rounding difference between the two builds can settle the smoothing of a noisy
        # path on another curve within its tolerance.
        rel = 0.2 if sp["path_type"] == "spline_smoothed" else 1e-3
        tol = max(rel * orig_dur, 1e-5)
        assert abs(repro_dur - orig_dur) <= tol, (
            f"cpp:{fam}:{seed} duration mismatch: orig={orig_dur:.6f}s repro={repro_dur:.6f}s"
        )


def test_zuegig_reproducer_matches_duration() -> None:
    cpp_bin = _find_cpp_bin()
    if cpp_bin is None:
        pytest.skip("vegam_fuzz_1m binary not built")
    # The last two are from the zuegig family, without the settings that a saved case leaves out
    for ref in (
        "hairpin_reversals:1001",
        "path_varying_limits:1000",
        "target_duration_sd:1001",
        "position_bounded_blending:1000",
        "zuegig:1005",
        "zuegig:1011",
    ):
        # The zuegig family is part of the mixed run only
        planner = "mixed" if ref.startswith("zuegig:") else "zuegig"
        raw = subprocess.check_output([str(cpp_bin), "--case", ref, "--planner", planner], text=True)
        sp = json.loads(raw)
        assert sp["outcome"] == "PASS", ref
        assert sp["algorithm"] == "zuegig", ref
        assert "vegam.plan_waypoints(" in build_python_reproducer(sp)
        orig_dur = float(sp["native"]["duration_s"])
        status, repro_dur = _run_repro(sp)
        assert status.endswith("OK"), f"{ref} repro failed: {status}"
        assert repro_dur is not None
        assert abs(repro_dur - orig_dur) <= max(1e-3 * orig_dur, 1e-5), (
            f"{ref} duration mismatch: orig={orig_dur:.6f}s repro={repro_dur:.6f}s"
        )


def test_case_refs_keep_the_planner_dataset() -> None:
    from fuzz.run_case import DATASETS, parse_case_ref

    for dataset, cfg in DATASETS.items():
        if cfg["engine"] != "cpp":
            continue
        # The seeds of a family do not depend on which families a run includes
        ref = parse_case_ref("monotonicity_and_invariance#0", dataset=dataset)
        assert ref["seed"] == 20261221 + 15 * 10_000_000, dataset
        assert parse_case_ref(ref["case_id"], dataset=dataset)["dataset"] == dataset
        other = parse_case_ref("py:hairpin_reversals:1001", dataset=dataset)
        assert other["dataset"] == ("standard-strict" if cfg["strict"] else "standard")


def test_python_strict_reproducer_matches_duration() -> None:
    from fuzz.families import set_strict_options, use_strict_options

    prev = use_strict_options()
    for family, seed in (("hairpin_reversals", 1001), ("bimanual_and_action_chunks", 1001)):
        set_strict_options(True)
        try:
            report, specimen = FAMILY_MAP[family].fn(seed)
        finally:
            set_strict_options(prev)
        assert report["outcome"] == "PASS", f"{family}:{seed}: {report}"
        assert specimen["options"]["strict"] is True
        script = build_python_reproducer(specimen)
        assert "strict_plan_options" in script
        orig_dur = float(specimen["native"]["duration_s"])
        status, repro_dur = _run_repro(specimen)
        assert status.endswith("OK"), f"strict {family}:{seed}: {status}"
        assert repro_dur is not None
        tol = max(1e-3 * orig_dur, 1e-5)
        assert abs(repro_dur - orig_dur) <= tol, (
            f"strict {family}:{seed} mismatch: orig={orig_dur:.6f}s repro={repro_dur:.6f}s"
        )
