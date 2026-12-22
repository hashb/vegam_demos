"""18 issue-grounded TOPP fuzzing families covering 12 robotics repositories."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import vegam
from vegam import constraint

from .issues import ISSUES
from .kinematics import PlanarArmDynamics, make_fr3_like_chain, make_ur5_like_chain
from .oracle import CaseSpec, verify_plan_result, verify_rejection


@dataclass(frozen=True)
class FamilySpec:
    id: str
    name: str
    description: str
    repos: tuple[str, ...]
    issues: tuple[str, ...]
    wasm_replayable: bool
    default_weight: float
    fn: Callable[[int], tuple[dict[str, Any], dict[str, Any] | None]]


_UR5_CHAIN = make_ur5_like_chain()
_FR3_CHAIN = make_fr3_like_chain()
_DYN_2DOF = PlanarArmDynamics(2)
_DYN_3DOF = PlanarArmDynamics(3)


def _round_nested(val: Any, sig: int = 7) -> Any:
    if isinstance(val, np.ndarray):
        return _round_nested(val.tolist(), sig)
    if isinstance(val, (list, tuple)):
        return [_round_nested(x, sig) for x in val]
    if isinstance(val, (float, np.floating)):
        f = float(val)
        if not np.isfinite(f):
            return None
        return float(f"{f:.{sig}g}")
    if isinstance(val, (int, np.integer)):
        return int(val)
    return val


def _make_piecewise_scale(knots_s: list[float], knots_v: list[float]) -> Callable[[float], float]:
    ks = np.asarray(knots_s, dtype=float)
    kv = np.asarray(knots_v, dtype=float)

    def _scale(s: float) -> float:
        return float(np.interp(float(s), ks, kv))

    return _scale


_USE_CONSERVATIVE: bool = False


def set_conservative_options(enabled: bool) -> None:
    """Select conservative_plan_options() (True) or default_plan_options() (False)."""
    global _USE_CONSERVATIVE
    _USE_CONSERVATIVE = bool(enabled)


def use_conservative_options() -> bool:
    return _USE_CONSERVATIVE


def _make_plan_options(**kwargs: Any) -> Any:
    if _USE_CONSERVATIVE:
        fn = getattr(vegam, "conservative_plan_options", None)
        if fn is None:
            raise RuntimeError(
                "Installed vegam package does not provide conservative_plan_options(). "
                "Install vegam from a checkout with PR #26+."
            )
        return fn(**kwargs)
    return vegam.default_plan_options(**kwargs)


def _plan_with_preset(path: Any, limits: list[Any], **kwargs: Any) -> Any:
    if "options" not in kwargs:
        kwargs = {"options": _make_plan_options(), **kwargs}
    return vegam.plan(path, limits, **kwargs)


def _plan_timed(path: Any, limits: list[Any], **kwargs: Any) -> tuple[Any, float]:
    t0 = time.perf_counter_ns()
    res = _plan_with_preset(path, limits, **kwargs)
    ms = (time.perf_counter_ns() - t0) / 1e6
    return res, ms


def _base_specimen(
    spec: CaseSpec,
    report: dict[str, Any],
    *,
    wasm_replayable: bool,
    path_type: str,
    waypoints: np.ndarray | list[Any],
    full_precision: bool = False,
    bc_type: str | None = None,
    bc_order: int | None = None,
    bc_start: np.ndarray | None = None,
    bc_end: np.ndarray | None = None,
    blend_tolerance: float | list[float] | None = None,
    path_positions: np.ndarray | None = None,
    hermite_derivatives: np.ndarray | None = None,
    smooth_tolerance: float | None = None,
    scale_spec: dict[str, list[float]] | None = None,
    tool_scale_spec: dict[str, list[float]] | None = None,
    tool_mode: str | None = None,
    gridpoints: np.ndarray | None = None,
    intervals: int = 0,
    output_type: str | None = None,
    note: str | None = None,
    native_trace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sig = 17 if full_precision else 12
    payload: dict[str, Any] = {
        "family": spec.family,
        "seed": spec.seed,
        "outcome": report["outcome"],
        "status": report.get("status", ""),
        "message": report.get("message", ""),
        "failed_checks": report.get("failed_checks", []),
        "algorithm": spec.algorithm,
        "dof": spec.dof,
        "n_waypoints": spec.n_waypoints,
        "wasm_replayable": bool(wasm_replayable),
        "path_type": path_type,
        "waypoints": _round_nested(waypoints, sig),
        "native": {
            "solve_ms": report.get("solve_ms"),
            "duration_s": report.get("duration_s"),
            "n_gridpoints": report.get("n_gridpoints"),
            "v_ratio": report.get("v_ratio"),
            "a_ratio": report.get("a_ratio"),
            "j_ratio": report.get("j_ratio"),
            "fd_a_ratio": report.get("fd_a_ratio"),
            "aux_ratio": report.get("aux_ratio"),
            "end_accel_ratio": report.get("end_accel_ratio"),
            "time_scaling": report.get("time_scaling"),
            "stationary": report.get("stationary", False),
        },
        "options": {
            "algorithm": spec.algorithm,
            "intervals": int(intervals),
            "duration": float(spec.target_duration) if spec.target_duration else 0.0,
            "cycle_time": float(spec.cycle_time) if spec.cycle_time else 0.0,
            "enforcement": True,
            "conservative": bool(_USE_CONSERVATIVE),
        },
    }
    if report.get("subkind"):
        payload["subkind"] = report["subkind"]
    if bc_type is not None:
        payload["bc_type"] = bc_type
    if bc_order is not None and bc_start is not None and bc_end is not None:
        payload["bc_order"] = int(bc_order)
        payload["bc_start"] = _round_nested(bc_start, sig)
        payload["bc_end"] = _round_nested(bc_end, sig)
    if blend_tolerance is not None:
        payload["blend_tolerance"] = _round_nested(blend_tolerance, sig)
    if path_positions is not None:
        payload["path_positions"] = _round_nested(path_positions, sig)
    if hermite_derivatives is not None:
        payload["hermite_derivatives"] = _round_nested(hermite_derivatives, sig)
    if smooth_tolerance is not None:
        payload["smooth_tolerance"] = float(smooth_tolerance)
    if spec.lower_bound is not None and spec.upper_bound is not None:
        payload["lower_bound"] = _round_nested(spec.lower_bound, 12)
        payload["upper_bound"] = _round_nested(spec.upper_bound, 12)
    if scale_spec is not None:
        payload["scale"] = _round_nested(scale_spec, 12)
    if spec.tool_chain is not None:
        payload["tool_chain"] = spec.tool_chain.name
        is_axis = tool_mode == "axis" or (
            isinstance(spec.tool_v_lim, np.ndarray) and spec.tool_v_lim.ndim >= 1
        )
        payload["tool_mode"] = "axis" if is_axis else "norm"
        if spec.tool_v_lim is not None:
            v_arr = np.atleast_1d(np.asarray(spec.tool_v_lim, dtype=float))
            payload["tool_v_lim"] = _round_nested(v_arr, 12)
        if spec.tool_a_lim is not None:
            a_arr = np.atleast_1d(np.asarray(spec.tool_a_lim, dtype=float))
            payload["tool_a_lim"] = _round_nested(a_arr, 12)
        if spec.tool_j_lim is not None:
            j_arr = np.atleast_1d(np.asarray(spec.tool_j_lim, dtype=float))
            payload["tool_j_lim"] = _round_nested(j_arr, 12)
        if tool_scale_spec is not None:
            payload["tool_scale"] = _round_nested(tool_scale_spec, 12)
    if spec.dynamics is not None:
        payload["dynamics_dof"] = int(spec.dynamics.dof)
        if spec.tau_lim is not None:
            payload["tau_lim"] = _round_nested(spec.tau_lim, 12)
        if spec.tau_dot_lim is not None:
            payload["tau_dot_lim"] = _round_nested(spec.tau_dot_lim, 12)
    if gridpoints is not None:
        payload["gridpoints"] = _round_nested(gridpoints, 15)
    if output_type is not None:
        payload["options"]["output"] = output_type
    if spec.vmax is not None and np.asarray(spec.vmax).ndim == 1:
        payload["vmax"] = _round_nested(spec.vmax, 12)
    elif spec.vmax is not None:
        payload["vmax_asym"] = _round_nested(spec.vmax, 12)
    if spec.amax is not None and np.asarray(spec.amax).ndim == 1:
        payload["amax"] = _round_nested(spec.amax, 12)
    elif spec.amax is not None:
        payload["amax_asym"] = _round_nested(spec.amax, 12)
    if spec.jmax is not None and np.asarray(spec.jmax).ndim == 1:
        payload["jmax"] = _round_nested(spec.jmax, 12)
    elif spec.jmax is not None:
        payload["jmax_asym"] = _round_nested(spec.jmax, 12)
    if note:
        payload["note"] = note
    if native_trace is not None:
        payload["native_trace"] = native_trace
    return payload


# ---------------------------------------------------------------------------
# Family 1: hairpin_reversals
# ---------------------------------------------------------------------------
def _gen_hairpin_reversals(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(2, 8))
    mode = seed % 3
    if mode == 0:
        # Exact 180-degree foldback A -> B -> A (-> C)
        a = rng.uniform(-1.5, 1.5, dof)
        step = rng.uniform(-1.2, 1.2, dof)
        if np.linalg.norm(step) < 0.2:
            step[0] = 0.8
        b = a + step
        wps = np.array([a, b, a]) if rng.random() < 0.5 else np.array([a, b, a, a + 0.7 * step])
    elif mode == 1:
        # Near-180-degree hairpin (175 - 179.99 deg)
        a = rng.uniform(-1.5, 1.5, dof)
        d = rng.uniform(-1.0, 1.0, dof)
        d = d / max(np.linalg.norm(d), 1e-3) * rng.uniform(0.4, 1.5)
        b = a + d
        ortho = rng.normal(0.0, 1.0, dof)
        ortho -= (np.dot(ortho, d) / np.dot(d, d)) * d
        ortho /= max(np.linalg.norm(ortho), 1e-6)
        ang = 10.0 ** rng.uniform(-4.0, -1.0)
        c = a + ortho * (np.linalg.norm(d) * np.tan(ang))
        wps = np.array([a, b, c])
    else:
        # Closed loop returning close to start (moveit1#2495)
        n_wp = int(rng.integers(4, 9))
        start = rng.uniform(-1.2, 1.2, dof)
        mid = start + rng.uniform(-0.8, 0.8, (n_wp - 2, dof))
        eps = rng.normal(0.0, 10.0 ** rng.uniform(-6.0, -2.0), dof)
        wps = np.vstack([start[None, :], mid, (start + eps)[None, :]])

    use_blend = bool(rng.random() < 0.55)
    algo = "toppra3" if rng.random() < 0.6 else "toppra"
    blend_tol = float(10.0 ** rng.uniform(-3.5, -0.8)) if use_blend else None
    bc_type = str(rng.choice(["clamped", "natural", "not-a-knot"]))
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type=bc_type)

    vmax = rng.uniform(1.0, 3.5, dof)
    amax = rng.uniform(3.0, 12.0, dof)
    jmax = rng.uniform(20.0, 120.0, dof) if algo == "toppra3" else None
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="hairpin_reversals", seed=seed, algorithm=algo, dof=dof, n_waypoints=len(wps),
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, bc_type=None if use_blend else bc_type,
        blend_tolerance=blend_tol, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 2: micro_motions
# ---------------------------------------------------------------------------
def _gen_micro_motions(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    mode = seed % 3
    if mode == 0:
        # Gripper tiny back-and-forth (toppra#15)
        dof = 2
        amp = 10.0 ** rng.uniform(-8.0, -4.0)
        base = rng.uniform(-0.5, 0.5, dof)
        wps = np.array([base, base + np.array([-amp, amp]), base])
    elif mode == 1:
        # Mixed-magnitude tiny 6-DOF move (toppra#17 / #26)
        dof = 6
        base = rng.uniform(-1.5, 1.5, dof)
        scale = 10.0 ** rng.uniform(-7.5, -4.5)
        delta = rng.uniform(-1.0, 1.0, dof) * scale
        wps = np.array([base, base + delta])
    else:
        dof = int(rng.integers(1, 8))
        n_wp = int(rng.integers(2, 7))
        base = rng.uniform(-1.0, 1.0, dof)
        amp = 10.0 ** rng.uniform(-7.5, -4.0)
        wps = base[None, :] + rng.uniform(-amp, amp, (n_wp, dof))

    use_blend = bool(len(wps) >= 3 and rng.random() < 0.4)
    blend_tol = float(10.0 ** rng.uniform(-8.0, -5.0)) if use_blend else None
    algo = "toppra3" if rng.random() < 0.5 else "toppra"
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type="clamped")

    vmax = rng.uniform(0.5, 5.0, dof)
    amax = rng.uniform(1.0, 20.0, dof)
    jmax = rng.uniform(10.0, 200.0, dof) if algo == "toppra3" else None
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="micro_motions", seed=seed, algorithm=algo, dof=dof, n_waypoints=len(wps),
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, full_precision=True,
        bc_type=None if use_blend else "clamped",
        blend_tolerance=blend_tol, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 3: stationary_and_duplicates
# ---------------------------------------------------------------------------
def _gen_stationary_and_duplicates(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(2, 8))
    mode = seed % 4
    base = rng.uniform(-1.5, 1.5, dof)
    dedup = False
    if mode == 0:
        # Pure stationary path
        n_wp = int(rng.integers(2, 6))
        wps = np.repeat(base[None, :], n_wp, axis=0)
    elif mode == 1:
        # GCS-style leading and trailing stationary runs (drake#21381)
        mid = base + rng.uniform(-1.0, 1.0, (int(rng.integers(2, 5)), dof))
        lead = np.repeat(mid[0:1], int(rng.integers(2, 4)), axis=0)
        trail = np.repeat(mid[-1:], int(rng.integers(2, 4)), axis=0)
        wps = np.vstack([lead, mid[1:-1], trail]) if len(mid) > 2 else np.vstack([lead, trail])
    elif mode == 2:
        # Mid-path exact duplicates and near-duplicates (1e-11 .. 1e-6)
        raw = base + rng.uniform(-1.2, 1.2, (int(rng.integers(3, 6)), dof))
        rows = [raw[0]]
        for i in range(1, len(raw)):
            rows.append(raw[i])
            if rng.random() < 0.65:
                eps = 0.0 if rng.random() < 0.5 else 10.0 ** rng.uniform(-11.0, -6.0)
                rows.append(raw[i] + rng.uniform(-eps, eps, dof))
        wps = np.array(rows)
        dedup = bool(rng.random() < 0.5)
    else:
        # Near-coincident waypoints with remove_duplicate_waypoints
        raw = base + rng.uniform(-1.0, 1.0, (4, dof))
        wps = np.vstack([raw[0], raw[0] + rng.uniform(-1e-7, 1e-7, dof), raw[1], raw[2], raw[2] + rng.uniform(-1e-8, 1e-8, dof), raw[3]])
        dedup = True

    if dedup:
        wps = vegam.remove_duplicate_waypoints(wps, 1e-5)
        if len(wps) == 1:
            wps = np.vstack([wps[0], wps[0]])

    use_blend = bool(rng.random() < 0.55)
    blend_tol = 0.02 if use_blend else None
    algo = "toppra3" if rng.random() < 0.5 else "toppra"
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type="clamped")

    vmax = rng.uniform(1.0, 3.0, dof)
    amax = rng.uniform(3.0, 10.0, dof)
    jmax = rng.uniform(20.0, 100.0, dof) if algo == "toppra3" else None
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="stationary_and_duplicates", seed=seed, algorithm=algo, dof=dof, n_waypoints=len(wps),
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, full_precision=True,
        bc_type=None if use_blend else "clamped",
        blend_tolerance=blend_tol,
        note="deduped" if dedup else "raw duplicates",
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 4: singularity_jumps
# ---------------------------------------------------------------------------
def _gen_singularity_jumps(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.choice([6, 7]))
    mode = seed % 2
    n_wp = int(rng.integers(12, 32))
    if mode == 0:
        # Wrist-singularity IK jump: tiny sub-mm steps with abrupt 0.6-2.2 rad flip (roboplan#435)
        q = rng.uniform(-1.0, 1.0, dof)
        rows = [q.copy()]
        jump_idx = int(rng.integers(3, n_wp - 3))
        wrist_j = dof - 2
        for i in range(1, n_wp):
            if i == jump_idx:
                q = q.copy()
                q[wrist_j] += float(rng.choice([-1.0, 1.0]) * rng.uniform(0.6, 2.2))
                q[wrist_j - 1] += float(rng.uniform(-0.8, 0.8))
            else:
                q = q + rng.uniform(-1e-3, 1e-3, dof)
            rows.append(q.copy())
        wps = np.array(rows)
    else:
        # Jagged RRT-Connect zig-zag (MPlib#12)
        q = rng.uniform(-1.2, 1.2, dof)
        rows = [q.copy()]
        for _ in range(1, n_wp):
            step = rng.uniform(-0.7, 0.7, dof)
            if rng.random() < 0.4:
                step = -0.8 * (rows[-1] - rows[-2]) + rng.uniform(-0.2, 0.2, dof) if len(rows) > 1 else step
            q = q + step
            rows.append(q.copy())
        wps = np.array(rows)

    use_blend = bool(rng.random() < 0.65)
    blend_tol = float(10.0 ** rng.uniform(-2.5, -0.9)) if use_blend else None
    bc_type = str(rng.choice(["clamped", "natural"]))
    algo = "toppra3" if rng.random() < 0.55 else "toppra"
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type=bc_type)

    vmax = rng.uniform(1.2, 3.0, dof)
    amax = rng.uniform(4.0, 12.0, dof)
    jmax = rng.uniform(30.0, 150.0, dof) if algo == "toppra3" else None
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="singularity_jumps", seed=seed, algorithm=algo, dof=dof, n_waypoints=len(wps),
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, bc_type=None if use_blend else bc_type,
        blend_tolerance=blend_tol, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 5: dense_smooth_knots
# ---------------------------------------------------------------------------
def _gen_dense_smooth_knots(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    mode = seed % 6
    intervals = 0
    subkind = ""
    if mode == 0:
        # 1-DOF sweep -2pi to +2pi with ~150-350 knots (moveit1#2183, toppra#244)
        dof = 1
        n_wp = int(rng.integers(100, 320))
        s = np.linspace(0.0, 1.0, n_wp)
        q0 = -2.0 * np.pi + 4.0 * np.pi * s + rng.uniform(-0.02, 0.02) * np.sin(6.0 * np.pi * s)
        wps = q0[:, None]
        intervals = int(rng.choice([0, 400, 800, 1000]))
    elif mode == 1:
        # Smooth multi-DOF sinusoidal/elliptical spline (drake#20619, toppra#55)
        dof = int(rng.integers(3, 8))
        n_wp = int(rng.integers(60, 220))
        t = np.linspace(0.0, 1.0, n_wp)
        wps = np.zeros((n_wp, dof), dtype=float)
        for j in range(dof):
            f1 = rng.uniform(0.5, 2.5)
            f2 = rng.uniform(1.0, 4.0)
            wps[:, j] = rng.uniform(0.3, 1.2) * np.sin(2 * np.pi * f1 * t + rng.uniform(0, 6.28)) + \
                        rng.uniform(0.05, 0.3) * np.cos(2 * np.pi * f2 * t + rng.uniform(0, 6.28))
    elif mode == 2:
        dof = int(rng.integers(2, 7))
        n_wp = int(rng.integers(60, 160))
        t = np.linspace(0.0, 1.0, n_wp)
        # Polynomial-like curve with small perturbation
        wps = np.column_stack([
            rng.uniform(-1.5, 1.5) * np.sin(np.pi * t * rng.uniform(0.8, 2.2) + rng.uniform(0, 3.14))
            for _ in range(dof)
        ])
    else:
        dof = int(rng.integers(3, 7))
        n_wp = int(rng.integers(6, 14))
        wps = rng.uniform(-1.5, 1.5, (n_wp, dof))

    explicit_grid = mode >= 3
    if explicit_grid:
        algo = "toppra3" if rng.random() < 0.5 else "toppra"
    else:
        algo = "toppra3" if (mode != 0 and rng.random() < 0.4) or (mode == 0 and intervals <= 400 and rng.random() < 0.4) else "toppra"
    path = vegam.SplineInterpolator(wps, bc_type="clamped")
    s0, s1 = (float(x) for x in path.path_interval)
    L = s1 - s0
    gridpoints: np.ndarray | None = None
    scale_spec: dict[str, list[float]] | None = None
    scale_fn: Callable[[float], float] | None = None
    if mode == 3:
        subkind = "gridpoints_uniform"
        ng = int(rng.integers(40, 120))
        gridpoints = np.linspace(s0, s1, ng + 1)
    elif mode == 4:
        subkind = "gridpoints_uneven"
        ng = int(rng.integers(40, 120))
        gs = [s0]
        for i in range(1, ng):
            u = i / ng
            warped = 0.5 - 0.5 * np.cos(np.pi * u)
            jitter = float(rng.uniform(-0.15, 0.15)) / ng
            gs.append(max(gs[-1] + 1e-6 * L, min(s1 - 1e-6 * L * (ng - i), s0 + (warped + jitter) * L)))
        gs.append(s1)
        gridpoints = np.array(sorted(gs), dtype=float)
    elif mode == 5:
        subkind = "gridpoints_kink_aligned"
        low = float(rng.uniform(0.2, 0.5))
        ks = [s0, s0 + 0.25 * L, s0 + 0.35 * L, s0 + 0.65 * L, s0 + 0.75 * L, s1]
        kv = [1.0, 1.0, low, low, 1.0, 1.0]
        scale_spec = {"s": ks, "v": kv}
        scale_fn = _make_piecewise_scale(ks, kv)
        ng = int(rng.integers(40, 100))
        raw_gs = sorted(list(np.linspace(s0, s1, ng + 1)) + ks[1:-1])
        dedup: list[float] = [raw_gs[0]]
        for g in raw_gs[1:]:
            if g - dedup[-1] >= 1e-9 * L:
                dedup.append(float(g))
        dedup[0] = s0
        dedup[-1] = s1
        gridpoints = np.array(dedup, dtype=float)

    vmax = rng.uniform(1.5, 3.5, dof)
    amax = rng.uniform(4.0, 14.0, dof)
    jmax = rng.uniform(30.0, 180.0, dof) if algo == "toppra3" else None
    if scale_fn is not None:
        lims = [constraint.JointVelocity(vmax, scale=scale_fn), constraint.JointAcceleration(amax, scale=scale_fn)]
        if jmax is not None:
            lims.append(constraint.JointJerk(jmax, scale=scale_fn))
    else:
        lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
        if jmax is not None:
            lims.append(constraint.JointJerk(jmax))

    kwargs: dict[str, Any] = {"algorithm": algo}
    if gridpoints is not None:
        kwargs["gridpoints"] = gridpoints
    elif intervals > 0:
        kwargs["intervals"] = intervals
    res, ms = _plan_timed(path, lims, **kwargs)
    spec = CaseSpec(
        family="dense_smooth_knots", seed=seed, algorithm=algo, dof=dof, n_waypoints=len(wps),
        vmax=vmax, amax=amax, jmax=jmax,
        v_scale=scale_fn, a_scale=scale_fn, j_scale=scale_fn,
        scale_s=scale_spec["s"] if scale_spec is not None else None,
        check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    report["subkind"] = subkind
    note_suffix = subkind if subkind else f"intervals={intervals or 'auto'}"
    specimen = _base_specimen(
        spec, report, wasm_replayable=(not explicit_grid and len(wps) <= 200),
        full_precision=True,
        path_type="spline", waypoints=wps,
        bc_type="clamped", intervals=intervals,
        scale_spec=scale_spec, gridpoints=gridpoints,
        note=f"{len(wps)} knots, {note_suffix}",
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 6: limit_overshoot_enforcement
# ---------------------------------------------------------------------------
def _gen_limit_overshoot_enforcement(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    mode = seed % 3
    dof = int(rng.integers(2, 11)) if mode == 1 else int(rng.integers(3, 8))
    n_wp = int(rng.integers(5, 16))
    wps = rng.uniform(-1.8, 1.8, (n_wp, dof))
    intervals = int(rng.choice([20, 35, 50, 80]))
    asym = bool(rng.random() < 0.5)
    algo = "toppra3" if rng.random() < 0.55 else "toppra"

    if mode == 1:
        # C1 cubic Hermite spline with asymmetric accel bounds (toppra#198).
        # TOPPRA3 requires C2 paths, so test C1 Hermite with 2nd-order TOPPRA.
        algo = "toppra"
        s = np.sort(np.concatenate([[0.0], rng.uniform(0.05, 0.95, n_wp - 2), [1.0]])) * rng.uniform(1.0, 10.0)
        # Ensure strictly increasing s
        for i in range(1, len(s)):
            if s[i] <= s[i - 1] + 1e-2:
                s[i] = s[i - 1] + 0.05
        derivs = rng.uniform(-1.5, 1.5, (n_wp, dof))
        path = vegam.PiecewisePolyPath.cubic_hermite_spline(wps, derivs, s)
        path_type = "hermite"
        path_pos = s
        h_deriv = derivs
    else:
        path = vegam.SplineInterpolator(wps, bc_type="clamped")
        path_type = "spline"
        path_pos = None
        h_deriv = None

    if asym:
        v_hi = rng.uniform(0.8, 3.0, dof)
        v_lo = -rng.uniform(0.4, 2.5, dof)
        vmax = np.column_stack([v_lo, v_hi])
        a_hi = rng.uniform(1.5, 12.0, dof)
        a_lo = -rng.uniform(0.8, 8.0, dof)
        amax = np.column_stack([a_lo, a_hi])
        jmax = np.column_stack([-rng.uniform(15.0, 100.0, dof), rng.uniform(20.0, 150.0, dof)]) if algo == "toppra3" else None
    else:
        vmax = rng.uniform(0.5, 3.5, dof)
        amax = rng.uniform(0.5, 10.0, dof)
        jmax = rng.uniform(15.0, 120.0, dof) if algo == "toppra3" else None

    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax))

    res, ms = _plan_timed(path, lims, algorithm=algo, intervals=intervals)
    spec = CaseSpec(
        family="limit_overshoot_enforcement", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"), n_samples=2001,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=(not asym),
        path_type=path_type, waypoints=wps, bc_type="clamped" if path_type == "spline" else None,
        path_positions=path_pos, hermite_derivatives=h_deriv, intervals=intervals,
        note=f"{'asymmetric' if asym else 'symmetric'}, {path_type}, intervals={intervals}",
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 7: scaling_and_stiff_ratios
# ---------------------------------------------------------------------------
def _gen_scaling_and_stiff_ratios(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(2, 7))
    n_wp = int(rng.integers(3, 8))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))
    mode = seed % 4

    algo = "toppra3"
    if mode == 0:
        # Critical Ruckig boundary: a_max^2 / j_max == v_max (ruckig#273)
        v0 = rng.uniform(0.5, 5.0, dof)
        a0 = rng.uniform(1.0, 20.0, dof)
        j0 = (a0 ** 2) / v0
        vmax, amax, jmax = v0, a0, j0
        path = vegam.SplineInterpolator(wps, bc_type="clamped")
        note = "critical a^2/j == v"
        k_check = None
    elif mode == 1:
        # Extreme jerk > 1e4..5e5 (ruckig#54)
        vmax = rng.uniform(1.0, 5.0, dof)
        amax = rng.uniform(5.0, 30.0, dof)
        jmax = 10.0 ** rng.uniform(4.0, 5.7) * np.ones(dof)
        path = vegam.SplineInterpolator(wps, bc_type="clamped")
        note = f"extreme jerk {jmax[0]:.0f}"
        k_check = None
    elif mode == 2:
        # Tiny velocity/accel scaling factors 1e-3..1e-1 (moveit2#3779, moveit1#3450)
        sc = float(10.0 ** rng.uniform(-3.0, -1.0))
        vmax = rng.uniform(1.0, 3.0, dof) * sc
        amax = rng.uniform(3.0, 10.0, dof) * (sc ** 2)
        jmax = rng.uniform(20.0, 100.0, dof) * (sc ** 3)
        path = vegam.SplineInterpolator(wps, bc_type="clamped")
        note = f"tiny limit scale {sc:.3g}"
        k_check = sc
    else:
        # Path-parameter length scaling L in [1e-4, 1e4]
        L = float(10.0 ** rng.uniform(-4.0, 4.0))
        vmax = rng.uniform(1.0, 3.0, dof)
        amax = rng.uniform(3.0, 10.0, dof)
        jmax = rng.uniform(20.0, 100.0, dof)
        path_pos = np.linspace(0.0, L, n_wp)
        path = vegam.SplineInterpolator(wps, path_pos, bc_type="clamped")
        note = f"path length L={L:.3g}"
        k_check = None

    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax), constraint.JointJerk(jmax)]
    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="scaling_and_stiff_ratios", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=True, expected_zero_end_accel=True,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)

    # Extra scaling invariance check for mode 2 (compare base vs scaled duration)
    if mode == 2 and report["outcome"] == "PASS" and k_check is not None:
        base_lims = [
            constraint.JointVelocity(vmax / k_check),
            constraint.JointAcceleration(amax / (k_check ** 2)),
            constraint.JointJerk(jmax / (k_check ** 3)),
        ]
        r_base = _plan_with_preset(path, base_lims, algorithm=algo)
        if r_base.ok and r_base.trajectory is not None and r_base.trajectory.duration > 0:
            expected_T = float(r_base.trajectory.duration) / k_check
            rel_err = abs(report["duration_s"] - expected_T) / expected_T
            if rel_err > 5e-3:
                report["failed_checks"].append("scaling_invariance")
                report["outcome"] = "ORACLE_FAIL"
                report["message"] = f"Scaling invariance err {rel_err:.4f} (got {report['duration_s']:.4f} vs {expected_T:.4f})"

    specimen = _base_specimen(
        spec, report, wasm_replayable=(mode != 3),
        path_type="spline", waypoints=wps, bc_type="clamped",
        path_positions=path_pos if mode == 3 else None,
        note=note, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 8: boundary_acceleration_vibration
# ---------------------------------------------------------------------------
def _gen_boundary_acceleration_vibration(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(2, 8))
    mode = seed % 4
    n_wp = 2 if mode == 0 else int(rng.integers(3, 9))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))

    if mode == 0:
        # Short triangular move (tesseract#790)
        wps[1] = wps[0] + rng.uniform(-0.12, 0.12, dof)
        bc_spec: Any = "clamped"
        bc_label = "clamped"
    elif mode == 1:
        bc_label = "natural"
        bc_spec = "natural"
    elif mode == 2:
        bc_label = "not-a-knot"
        bc_spec = "not-a-knot"
    else:
        # Manual 1st or 2nd derivative BCs (pyroboplan#105)
        order = int(rng.choice([1, 2]))
        bc_order = order
        bc_start = rng.uniform(-1.0, 1.0, dof)
        bc_end = rng.uniform(-1.0, 1.0, dof)
        bc_l = (order, bc_start)
        bc_r = (order, bc_end)
        bc_spec = (bc_l, bc_r)
        bc_label = f"manual_order_{order}"

    path = vegam.SplineInterpolator(wps, bc_type=bc_spec)
    vmax = rng.uniform(1.5, 3.5, dof)
    amax = rng.uniform(3.0, 12.0, dof)
    jmax = rng.uniform(20.0, 120.0, dof)
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax), constraint.JointJerk(jmax)]
    opts = _make_plan_options(algorithm="toppra3")
    t3 = opts.toppra3
    t3.zero_end_acceleration = True
    opts.toppra3 = t3
    res, ms = _plan_timed(path, lims, options=opts)
    spec = CaseSpec(
        family="boundary_acceleration_vibration", seed=seed, algorithm="toppra3", dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=True, expected_zero_end_accel=True,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=(mode in (0, 1, 2)),
        path_type="spline", waypoints=wps, bc_type=bc_label if mode in (0, 1, 2) else None,
        bc_order=bc_order if mode == 3 else None,
        bc_start=bc_start if mode == 3 else None,
        bc_end=bc_end if mode == 3 else None,
        note=f"bc={bc_label}", native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 9: franka_1khz_cycle_quantize
# ---------------------------------------------------------------------------
_FR3_VMAX = np.array([2.175, 2.175, 2.175, 2.175, 2.61, 2.61, 2.61], dtype=float)
_FR3_AMAX = np.array([15.0, 7.5, 10.0, 12.5, 15.0, 20.0, 20.0], dtype=float)
_FR3_JMAX = np.array([7500.0, 3750.0, 5000.0, 6250.0, 7500.0, 10000.0, 10000.0], dtype=float)


def _gen_franka_1khz_cycle_quantize(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = 7
    n_wp = int(rng.integers(3, 12))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))
    scale = float(rng.uniform(0.15, 1.0))
    vmax = _FR3_VMAX * scale
    amax = _FR3_AMAX * scale
    # Mix full FR3 jerk limits with stricter cobot jerk caps (50..500)
    jmax = _FR3_JMAX * scale if rng.random() < 0.5 else rng.uniform(50.0, 500.0, dof)
    cycle_time = float(rng.choice([0.001, 0.004]))
    use_blend = bool(rng.random() < 0.55)
    blend_tol = float(rng.uniform(0.005, 0.08)) if use_blend else None
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type="clamped")

    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax), constraint.JointJerk(jmax)]
    res, ms = _plan_timed(path, lims, algorithm="toppra3", cycle_time=cycle_time)
    spec = CaseSpec(
        family="franka_1khz_cycle_quantize", seed=seed, algorithm="toppra3", dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, cycle_time=cycle_time,
        check_jerk=True, expected_zero_end_accel=True, n_samples=2001,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, bc_type=None if use_blend else "clamped",
        blend_tolerance=blend_tol,
        note=f"FR3 scale={scale:.2f}, dt={cycle_time*1000:.0f}ms",
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 10: path_varying_limits
# ---------------------------------------------------------------------------
def _gen_path_varying_limits(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(3, 8))
    n_wp = int(rng.integers(4, 10))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))
    use_blend = bool(rng.random() < 0.5)
    blend_tol = 0.03 if use_blend else None
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type="clamped")
    s0, s1 = [float(x) for x in path.path_interval]
    L = s1 - s0

    # Piecewise-linear profile with slow start/end or mid-path slowdown zone (drake#17131, tesseract#164)
    low = float(rng.uniform(0.12, 0.45))
    mode = seed % 3
    subkind = ""
    if mode == 0:
        ks = [s0, s0 + 0.25 * L, s0 + 0.30 * L, s0 + 0.70 * L, s0 + 0.75 * L, s1]
        kv = [1.0, 1.0, low, low, 1.0, 1.0]
    elif mode == 1:
        ks = [s0, s0 + 0.15 * L, s0 + 0.50 * L, s0 + 0.85 * L, s1]
        kv = [low, 1.0, 1.0, low, low]
    else:
        subkind = "narrow_limit_drop"
        drop_frac = float(10.0 ** rng.uniform(-3.0, np.log10(0.05)))
        center = float(rng.uniform(0.15, 0.85))
        a = max(0.01, center - 0.5 * drop_frac)
        b = min(0.99, a + drop_frac)
        ramp = max(1e-5, 0.15 * (b - a))
        ks = [s0, s0 + max(1e-6, a - ramp) * L, s0 + a * L, s0 + b * L, s0 + min(1.0 - 1e-6, b + ramp) * L, s1]
        kv = [1.0, 1.0, low, low, 1.0, 1.0]
    scale_fn = _make_piecewise_scale(ks, kv)
    algo = "toppra3" if rng.random() < 0.6 else "toppra"

    vmax = rng.uniform(1.5, 3.5, dof)
    amax = rng.uniform(4.0, 12.0, dof)
    jmax = rng.uniform(30.0, 120.0, dof) if algo == "toppra3" else None
    lims = [constraint.JointVelocity(vmax, scale=scale_fn), constraint.JointAcceleration(amax, scale=scale_fn)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax, scale=scale_fn))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="path_varying_limits", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, v_scale=scale_fn, a_scale=scale_fn, j_scale=scale_fn,
        scale_s=ks,
        check_jerk=(algo == "toppra3"), expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    report["subkind"] = subkind
    specimen = _base_specimen(
        spec, report, wasm_replayable=True, full_precision=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, bc_type=None if use_blend else "clamped",
        blend_tolerance=blend_tol, scale_spec={"s": ks, "v": kv},
        note=f"slowdown factor={low:.2f}" + (f" ({subkind})" if subkind else ""), native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 11: cartesian_tool_and_redundant
# ---------------------------------------------------------------------------
def _gen_cartesian_tool_and_redundant(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    use_fr3 = bool(seed % 2 == 1)
    use_axis = bool((seed // 2) % 2 == 1)
    chain = _FR3_CHAIN if use_fr3 else _UR5_CHAIN
    dof = chain.dof
    n_wp = int(rng.integers(3, 7))
    wps = rng.uniform(-1.1, 1.1, (n_wp, dof))
    path = vegam.SplineInterpolator(wps, bc_type="clamped")
    s0, s1 = [float(x) for x in path.path_interval]
    L = s1 - s0

    algo = "toppra3" if rng.random() < 0.55 else "toppra"
    vmax = np.full(dof, 2.5, dtype=float)
    amax = np.full(dof, 8.0, dtype=float)
    jmax = np.full(dof, 80.0, dtype=float) if algo == "toppra3" else None

    tv_lim: float | np.ndarray
    ta_lim: float | np.ndarray
    tj_lim: float | np.ndarray | None
    if use_axis:
        tv_lim = rng.uniform(0.25, 1.2, 3)
        ta_lim = rng.uniform(1.5, 6.0, 3)
        tj_lim = rng.uniform(20.0, 100.0, 3) if algo == "toppra3" else None
    else:
        tv_lim = float(rng.uniform(0.25, 1.2))
        ta_lim = float(rng.uniform(1.5, 6.0))
        tj_lim = float(rng.uniform(20.0, 100.0)) if algo == "toppra3" else None
    use_scale = bool(rng.random() < 0.4)
    tool_scale_spec = (
        {"s": [s0, s0 + 0.35 * L, s0 + 0.65 * L, s1], "v": [1.0, 0.5, 0.5, 1.0]}
        if use_scale
        else None
    )
    tool_scale = _make_piecewise_scale(tool_scale_spec["s"], tool_scale_spec["v"]) if tool_scale_spec else None

    lims: list[Any] = [
        constraint.JointVelocity(vmax),
        constraint.JointAcceleration(amax),
    ]
    if use_axis:
        lims.append(constraint.ToolVelocity(chain.tool_vel, tv_lim, scale=tool_scale))
        lims.append(constraint.ToolAcceleration(chain.tool_acc, ta_lim, scale=tool_scale))
        if jmax is not None and tj_lim is not None:
            lims.append(constraint.JointJerk(jmax))
            lims.append(constraint.ToolJerk(chain.tool_jerk, tj_lim, scale=tool_scale))
    else:
        lims.append(constraint.ToolVelocityNorm(chain.tool_vel, tv_lim, scale=tool_scale))
        lims.append(constraint.ToolAccelerationNorm(chain.tool_acc, ta_lim, scale=tool_scale))
        if jmax is not None and tj_lim is not None:
            lims.append(constraint.JointJerk(jmax))
            lims.append(constraint.ToolJerkNorm(chain.tool_jerk, tj_lim, scale=tool_scale))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="cartesian_tool_and_redundant", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax,
        tool_chain=chain, tool_v_lim=tv_lim, tool_a_lim=ta_lim, tool_j_lim=tj_lim,
        tool_scale=tool_scale,
        tool_scale_s=tool_scale_spec["s"] if tool_scale_spec is not None else None,
        check_jerk=(algo == "toppra3"), expected_zero_end_accel=(algo == "toppra3"),
        check_path_adherence=use_fr3, aux_tol=2e-2,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    report["subkind"] = "tool_per_axis" if use_axis else "tool_norm"
    specimen = _base_specimen(
        spec, report, wasm_replayable=False, full_precision=True, path_type="spline",
        waypoints=wps, bc_type="clamped",
        tool_scale_spec=tool_scale_spec,
        tool_mode="axis" if use_axis else "norm",
        note=f"{chain.name} {'per-axis' if use_axis else 'norm'}" + (" (scaled)" if use_scale else ""),
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 12: dynamic_torque_and_rate
# ---------------------------------------------------------------------------
def _gen_dynamic_torque_and_rate(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dyn = _DYN_3DOF if (seed % 2 == 1) else _DYN_2DOF
    dof = dyn.dof
    n_wp = int(rng.integers(3, 7))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))
    path = vegam.SplineInterpolator(wps, bc_type="clamped")

    # Compute peak gravity torque along path so tau_lim is always statically feasible
    s_grid = np.linspace(0.0, 1.0, 81)
    q_grid = path.eval(s_grid)
    g_peaks = np.max(np.abs(np.array([dyn.gravity(qg) for qg in q_grid])), axis=0)
    margin_mult = rng.uniform(1.6, 3.2)
    tau_lim = np.maximum(g_peaks * margin_mult, np.full(dof, 2.0))

    algo = "toppra3" if rng.random() < 0.55 else "toppra"
    vmax = np.full(dof, 3.0, dtype=float)
    tau_dot_lim = tau_lim * rng.uniform(8.0, 25.0) if algo == "toppra3" else None

    lims: list[Any] = [
        constraint.JointVelocity(vmax),
        constraint.JointTorque(dyn.inv_dyn, tau_lim),
    ]
    if tau_dot_lim is not None:
        lims.append(constraint.JointTorqueRate.from_inverse_dynamics_dot(dyn.inv_dyn_dot, tau_dot_lim))

    res, ms = _plan_timed(path, lims, algorithm=algo)
    spec = CaseSpec(
        family="dynamic_torque_and_rate", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, dynamics=dyn, tau_lim=tau_lim, tau_dot_lim=tau_dot_lim,
        check_jerk=(algo == "toppra3"), expected_zero_end_accel=False, aux_tol=2e-2,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=False, path_type="spline",
        waypoints=wps, bc_type="clamped",
        note=f"{dof}-DOF planar ID, margin={margin_mult:.2f}x gravity",
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 13: target_duration_sd
# ---------------------------------------------------------------------------
def _gen_target_duration_sd(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(2, 7))
    n_wp = int(rng.integers(3, 9))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))
    algo = "toppra3" if rng.random() < 0.55 else "toppra"
    path = vegam.SplineInterpolator(wps, bc_type="clamped")
    vmax = rng.uniform(1.0, 3.0, dof)
    amax = rng.uniform(3.0, 10.0, dof)
    jmax = rng.uniform(25.0, 120.0, dof) if algo == "toppra3" else None
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims.append(constraint.JointJerk(jmax))

    r_min = _plan_with_preset(path, lims, algorithm=algo)
    if not r_min.ok or r_min.trajectory is None or r_min.trajectory.duration <= 1e-4:
        spec = CaseSpec(
            family="target_duration_sd", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
            vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        )
        report, trace = verify_plan_result(path, r_min, spec, r_min.data.compute_time * 1000.0, capture_trace=True)
        return report, _base_specimen(spec, report, wasm_replayable=True, path_type="spline", waypoints=wps, bc_type="clamped", native_trace=trace)

    t_min = float(r_min.trajectory.duration)
    feasible_target = bool(seed % 4 != 0)
    factor = float(rng.uniform(1.15, 3.8)) if feasible_target else float(rng.uniform(0.35, 0.72))
    t_target = t_min * factor

    res, ms = _plan_timed(path, lims, algorithm=algo, duration=t_target)
    spec = CaseSpec(
        family="target_duration_sd", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, target_duration=t_target,
        expect_reject=(not feasible_target),
        expect_status="ERR_TARGET_DURATION" if not feasible_target else None,
        check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True, path_type="spline",
        waypoints=wps, bc_type="clamped",
        note=f"t_target={t_target:.3f}s ({factor:.2f}x t_min={t_min:.3f}s)",
        native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 14: bimanual_and_action_chunks
# ---------------------------------------------------------------------------
def _gen_bimanual_and_action_chunks(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    mode = seed % 2
    if mode == 0:
        # 14-DOF bimanual trajectory with 2 step-like gripper channels (RoboTwin#14)
        dof = 14
        n_wp = int(rng.integers(15, 40))
        t = np.linspace(0.0, 1.0, n_wp)
        wps = np.zeros((n_wp, dof), dtype=float)
        for j in range(6):
            wps[:, j] = rng.uniform(-1.0, 1.0) * np.sin(np.pi * t * rng.uniform(0.5, 2.0) + rng.uniform(0, 3.14))
            wps[:, j + 7] = rng.uniform(-1.0, 1.0) * np.cos(np.pi * t * rng.uniform(0.5, 2.0) + rng.uniform(0, 3.14))
        # Step-like gripper channels at indices 6 and 13
        g1 = int(rng.integers(3, n_wp - 3))
        g2 = int(rng.integers(3, n_wp - 3))
        wps[g1:, 6] = 1.0
        wps[g2:, 13] = 1.0
        blend_tol = float(rng.uniform(0.02, 0.08))
        path = vegam.BlendedPath(wps, blend_tol)
        path_type = "blended"
        smooth_tol = None
        note = f"14-DOF bimanual + gripper steps, {n_wp} pts"
    else:
        # Noisy 20-55 step policy action chunk smoothed + retimed (roboplan#191, moveit2#2556)
        dof = int(rng.choice([6, 7]))
        n_wp = int(rng.integers(20, 50))
        t = np.linspace(0.0, 1.0, n_wp)
        clean = np.column_stack([rng.uniform(-1.0, 1.0) * np.sin(np.pi * t * rng.uniform(0.5, 1.8) + rng.uniform(0, 3.14)) for _ in range(dof)])
        wps = clean + rng.normal(0.0, rng.uniform(0.005, 0.03), clean.shape)
        raw = vegam.SplineInterpolator(wps, bc_type="clamped")
        smooth_tol = float(rng.uniform(0.02, 0.08))
        path = vegam.smooth_path(raw, smooth_tol)
        blend_tol = None
        path_type = "spline_smoothed"
        note = f"noisy action chunk {n_wp} pts, smooth={smooth_tol:.3f}"

    vmax = rng.uniform(1.5, 3.0, dof)
    amax = rng.uniform(4.0, 10.0, dof)
    jmax = rng.uniform(30.0, 120.0, dof)
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax), constraint.JointJerk(jmax)]
    res, ms = _plan_timed(path, lims, algorithm="toppra3")
    spec = CaseSpec(
        family="bimanual_and_action_chunks", seed=seed, algorithm="toppra3", dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=True, expected_zero_end_accel=True,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    specimen = _base_specimen(
        spec, report, wasm_replayable=True, full_precision=True, path_type=path_type,
        waypoints=wps, bc_type="clamped" if path_type == "spline_smoothed" else None,
        blend_tolerance=blend_tol, smooth_tolerance=smooth_tol,
        note=note, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 15: position_bounded_blending
# ---------------------------------------------------------------------------
def _gen_position_bounded_blending(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    is_long = (seed % 50 == 49)
    dof = int(rng.integers(4, 7)) if is_long else int(rng.integers(3, 8))
    n_wp = int(rng.integers(300, 2001)) if is_long else int(rng.integers(4, 10))
    lb = -rng.uniform(1.0, 2.0, dof)
    ub = rng.uniform(1.0, 2.0, dof)
    if is_long:
        wps = np.zeros((n_wp, dof), dtype=float)
        wps[0] = rng.uniform(0.5 * lb, 0.5 * ub, dof)
        for i in range(1, n_wp):
            nxt = wps[i - 1] + rng.uniform(-0.12, 0.12, dof)
            wps[i] = np.clip(nxt, lb + 0.02, ub - 0.02)
    else:
        wps = rng.uniform(lb, ub, (n_wp, dof))
        # Force several interior waypoints right onto or within margin of joint bounds (roboplan#375, toppra#250)
        for _ in range(max(1, n_wp // 2)):
            wi = int(rng.integers(0, n_wp))
            ji = int(rng.integers(0, dof))
            margin = float(rng.uniform(0.0, 0.04))
            wps[wi, ji] = lb[ji] + margin if rng.random() < 0.5 else ub[ji] - margin

    subkind = ""
    smooth_tol: float | None = None
    blend_tol: float | None = None
    if is_long or seed % 2 == 0:
        blend_tol = float(rng.uniform(0.01, 0.05) if is_long else rng.uniform(0.01, 0.15))
        path = vegam.BlendedPath(wps, blend_tol, lower_bound=lb, upper_bound=ub)
        path_type = "blended"
        if is_long:
            subkind = "long_blended_path"
            note = f"BlendedPath bounded long ({n_wp} wps), tol={blend_tol:.3f}"
        else:
            note = f"BlendedPath bounded, tol={blend_tol:.3f}"
    else:
        # Smooth a C0 piecewise-linear path whose segments lie strictly inside [lb, ub],
        # avoiding cubic-spline inter-waypoint overshoot exceeding the smoothing tube.
        coeffs = [np.stack([wps[i + 1] - wps[i], wps[i]]) for i in range(len(wps) - 1)]
        raw = vegam.PiecewisePolyPath(coeffs, [float(i) for i in range(len(wps))])
        smooth_tol = float(rng.uniform(0.01, 0.1))
        path = vegam.smooth_path(raw, smooth_tol, options=vegam.PathSmoothingOptions(lower_bound=lb, upper_bound=ub))
        path_type = "linear_smoothed"
        note = f"smooth_path(linear) bounded, tol={smooth_tol:.3f}"

    vmax = rng.uniform(1.2, 3.0, dof)
    amax = rng.uniform(4.0, 12.0, dof)
    jmax = rng.uniform(30.0, 120.0, dof)
    lims = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax), constraint.JointJerk(jmax)]
    res, ms = _plan_timed(path, lims, algorithm="toppra3")
    spec = CaseSpec(
        family="position_bounded_blending", seed=seed, algorithm="toppra3", dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, lower_bound=lb, upper_bound=ub,
        check_jerk=True, expected_zero_end_accel=True,
    )
    report, trace = verify_plan_result(path, res, spec, ms, capture_trace=True)
    report["subkind"] = subkind
    specimen = _base_specimen(
        spec, report, wasm_replayable=False, full_precision=True, path_type=path_type,
        waypoints=wps, bc_type=None,
        blend_tolerance=blend_tol, smooth_tolerance=smooth_tol,
        note=note, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 16: monotonicity_and_invariance
# ---------------------------------------------------------------------------
def _gen_monotonicity_and_invariance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(3, 8))
    n_wp = int(rng.integers(4, 10))
    wps = rng.uniform(-1.5, 1.5, (n_wp, dof))
    mode = seed % 3
    algo = "toppra3" if (mode == 0 or rng.random() < 0.5) else "toppra"

    vmax = rng.uniform(1.5, 3.5, dof)
    amax = rng.uniform(4.0, 12.0, dof)
    jmax = rng.uniform(30.0, 120.0, dof) if algo == "toppra3" else None
    lims_base = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    if jmax is not None:
        lims_base.append(constraint.JointJerk(jmax))

    path = vegam.SplineInterpolator(wps, bc_type="clamped")
    res_base, ms = _plan_timed(path, lims_base, algorithm=algo)
    spec = CaseSpec(
        family="monotonicity_and_invariance", seed=seed, algorithm=algo, dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=(algo == "toppra3"),
        expected_zero_end_accel=(algo == "toppra3"),
    )
    report, trace = verify_plan_result(path, res_base, spec, ms, capture_trace=True)
    note = ""
    if report["outcome"] == "PASS":
        t_base = float(report["duration_s"])
        if mode == 0:
            # Limit monotonicity: halving limits must NOT shorten duration (ruckig#17, #52)
            tight = [constraint.JointVelocity(0.5 * vmax), constraint.JointAcceleration(0.5 * amax)]
            if jmax is not None:
                tight.append(constraint.JointJerk(0.5 * jmax))
            r2 = _plan_with_preset(path, tight, algorithm=algo)
            note = "limit-halving monotonicity"
            if not r2.ok or r2.trajectory is None:
                report["outcome"] = "SOLVER_FAIL"
                report["status"] = r2.status.name
                report["message"] = f"Tightened solve failed: {r2.data.message}"
            elif r2.trajectory.duration < t_base * (1.0 - 2e-3):
                report["outcome"] = "ORACLE_FAIL"
                report["failed_checks"].append("limit_monotonicity")
                report["message"] = f"Halving limits shortened T: {t_base:.5f} -> {r2.trajectory.duration:.5f}"
        elif mode == 1:
            # Path reparameterization invariance: scaling s by alpha preserves T
            alpha = float(10.0 ** rng.uniform(-3.0, 3.0))
            s_scaled = np.asarray(path.waypoint_positions, dtype=float) * alpha
            # Fall back to uniform strictly increasing s if coincident
            if len(s_scaled) != len(wps) or np.any(np.diff(s_scaled) <= 0):
                s_scaled = np.linspace(0.0, alpha, len(wps))
            path2 = vegam.SplineInterpolator(wps, s_scaled, bc_type="clamped")
            r2 = _plan_with_preset(path2, lims_base, algorithm=algo)
            note = f"s-reparam alpha={alpha:.3g}"
            if not r2.ok or r2.trajectory is None:
                report["outcome"] = "SOLVER_FAIL"
                report["status"] = r2.status.name
                report["message"] = f"Reparam solve failed: {r2.data.message}"
            elif abs(r2.trajectory.duration - t_base) > max(3e-3 * t_base, 1e-4):
                report["outcome"] = "ORACLE_FAIL"
                report["failed_checks"].append("reparam_invariance")
                report["message"] = f"Reparam changed T: {t_base:.5f} vs {r2.trajectory.duration:.5f} (alpha={alpha:.3g})"
        else:
            # ConstAccel vs QuinticSpline consistency on 2nd-order TOPPRA (toppra#230)
            lims2 = lims_base[:2]
            if algo == "toppra3":
                r_base2 = _plan_with_preset(path, lims2, algorithm="toppra")
                t_ref = float(r_base2.trajectory.duration) if (r_base2.ok and r_base2.trajectory is not None) else t_base
                q_c = r_base2.trajectory.eval(np.array([0.0, t_ref])) if (r_base2.ok and r_base2.trajectory is not None) else res_base.trajectory.eval(np.array([0.0, t_base]))
            else:
                t_ref = t_base
                q_c = res_base.trajectory.eval(np.array([0.0, t_base]))
            r2 = _plan_with_preset(path, lims2, algorithm="toppra", parameterizer="QuinticSpline")
            note = "ConstAccel vs QuinticSpline"
            if not r2.ok or r2.trajectory is None:
                report["outcome"] = "SOLVER_FAIL"
                report["status"] = r2.status.name
                report["message"] = f"QuinticSpline solve failed: {r2.data.message}"
            else:
                q_s = r2.trajectory.eval(np.array([0.0, r2.trajectory.duration]))
                if np.max(np.abs(q_c - q_s)) > 1e-6:
                    report["outcome"] = "ORACLE_FAIL"
                    report["failed_checks"].append("output_type_endpoints")
                elif abs(r2.trajectory.duration - t_ref) > max(5e-2 * t_ref, 5e-3):
                    report["outcome"] = "ORACLE_FAIL"
                    report["failed_checks"].append("output_type_duration")
                    report["message"] = f"ConstAccel {t_ref:.4f} vs QuinticSpline {r2.trajectory.duration:.4f}"

    specimen = _base_specimen(
        spec, report, wasm_replayable=True, path_type="spline",
        waypoints=wps, bc_type="clamped", note=note, native_trace=trace,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 17: adversarial_invalid_inputs
# ---------------------------------------------------------------------------
def _gen_adversarial_invalid_inputs(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    mode = seed % 10
    dof = int(rng.integers(2, 7))
    wps = rng.uniform(-1.0, 1.0, (4, dof))
    if np.linalg.norm(wps[1] - wps[0]) < 0.05:
        wps[1, 0] += 0.5
    expect_table: list[tuple[str | None, str | None, str]] = [
        (None, "ValueError", "non-negative"),
        (None, "ValueError", "lower"),
        (None, "ValueError", "non-negative"),
        (None, "ValueError", "finite"),
        ("ERR_FAIL_CONTROLLABLE", None, "zero limit"),
        ("ERR_INVALID_INPUT", None, "dof mismatch"),
        ("ERR_INVALID_INPUT", None, "discontinuous"),
        ("ERR_INVALID_INPUT", None, "strictly increasing"),
        ("ERR_INVALID_INPUT", None, "target duration"),
        ("ERR_INVALID_INPUT", None, "cycle time"),
    ]
    exp_status, exp_exc, exp_msg = expect_table[mode]
    spec = CaseSpec(
        family="adversarial_invalid_inputs", seed=seed, algorithm="auto", dof=dof, n_waypoints=4,
        expect_reject=True, expect_status=exp_status, expect_exc_type=exp_exc, expect_msg_substr=exp_msg,
    )
    notes = [
        "negative velocity limit",
        "crossed asymmetric bounds",
        "NaN in velocity limit",
        "Inf in waypoints",
        "zero velocity limit on moving joint",
        "mismatched constraint DOF",
        "discontinuous C0 piecewise-linear path",
        "non-monotonic gridpoints",
        "negative target duration",
        "negative cycle_time",
    ]
    note = notes[mode]
    t0 = time.perf_counter_ns()
    try:
        if mode == 0:
            v = np.ones(dof)
            v[int(rng.integers(0, dof))] = -float(rng.uniform(0.1, 5.0))
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(v), constraint.JointAcceleration(np.ones(dof))])
        elif mode == 1:
            b = np.column_stack([np.full(dof, 2.0), np.full(dof, -2.0)])
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(b), constraint.JointAcceleration(np.ones(dof))])
        elif mode == 2:
            v = np.ones(dof)
            v[0] = float("nan")
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(v), constraint.JointAcceleration(np.ones(dof))])
        elif mode == 3:
            bad = wps.copy()
            bad[1, 0] = float("inf")
            path = vegam.SplineInterpolator(bad)
            res = vegam.plan(path, [constraint.JointVelocity(np.ones(dof)), constraint.JointAcceleration(np.ones(dof))])
        elif mode == 4:
            # Ensure joint 0 moves significantly
            wps[:, 0] = np.array([0.0, 0.5, 1.0, 1.5])
            v = np.ones(dof)
            v[0] = 0.0
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(v), constraint.JointAcceleration(np.ones(dof))])
        elif mode == 5:
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(np.ones(dof + 1)), constraint.JointAcceleration(np.ones(dof))])
        elif mode == 6:
            # C0 piecewise-linear with sharp corner (degree 1)
            coeffs = [np.stack([wps[i + 1] - wps[i], wps[i]]) for i in range(len(wps) - 1)]
            path = vegam.PiecewisePolyPath(coeffs, [float(i) for i in range(len(wps))])
            res = vegam.plan(path, [constraint.JointVelocity(np.ones(dof)), constraint.JointAcceleration(np.full(dof, 5.0))])
        elif mode == 7:
            path = vegam.SplineInterpolator(wps)
            bad_grid = np.array([0.0, 0.5, 0.4, 1.0])
            res = vegam.plan(path, [constraint.JointVelocity(np.ones(dof)), constraint.JointAcceleration(np.ones(dof))], gridpoints=bad_grid)
        elif mode == 8:
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(np.ones(dof)), constraint.JointAcceleration(np.ones(dof))], duration=-0.5)
        else:
            path = vegam.SplineInterpolator(wps)
            res = vegam.plan(path, [constraint.JointVelocity(np.ones(dof)), constraint.JointAcceleration(np.ones(dof))], cycle_time=-0.004)
        ms = (time.perf_counter_ns() - t0) / 1e6
        report = verify_rejection(spec, result=res, solve_ms=ms)
    except Exception as exc:
        ms = (time.perf_counter_ns() - t0) / 1e6
        report = verify_rejection(spec, raised=exc, solve_ms=ms)

    specimen = _base_specimen(
        spec, report, wasm_replayable=False, path_type="invalid",
        waypoints=np.where(np.isfinite(wps), wps, 0.0), note=note,
    )
    return report, specimen


# ---------------------------------------------------------------------------
# Family 18: toppra_vs_toppra3_parity
# ---------------------------------------------------------------------------
def _gen_toppra_vs_toppra3_parity(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = np.random.default_rng(seed)
    dof = int(rng.integers(3, 8))
    n_wp = int(rng.integers(4, 11))
    wps = rng.uniform(-1.6, 1.6, (n_wp, dof))
    use_blend = bool(rng.random() < 0.5)
    blend_tol = float(rng.uniform(0.01, 0.1)) if use_blend else None
    path = vegam.BlendedPath(wps, blend_tol) if use_blend else vegam.SplineInterpolator(wps, bc_type="clamped")

    vmax = rng.uniform(1.2, 3.5, dof)
    amax = rng.uniform(3.0, 12.0, dof)
    jmax = rng.uniform(20.0, 150.0, dof)
    lims2 = [constraint.JointVelocity(vmax), constraint.JointAcceleration(amax)]
    lims3 = lims2 + [constraint.JointJerk(jmax)]

    r2, ms2 = _plan_timed(path, lims2, algorithm="toppra")
    r3, ms3 = _plan_timed(path, lims3, algorithm="toppra3")

    spec = CaseSpec(
        family="toppra_vs_toppra3_parity", seed=seed, algorithm="toppra3", dof=dof, n_waypoints=n_wp,
        vmax=vmax, amax=amax, jmax=jmax, check_jerk=True, expected_zero_end_accel=True,
    )
    report, trace = verify_plan_result(path, r3, spec, ms3, capture_trace=True)
    note = ""
    if not r2.ok or r2.trajectory is None:
        report["outcome"] = "SOLVER_FAIL"
        report["status"] = f"TOPPRA:{r2.status.name}"
        report["message"] = f"TOPPRA baseline failed: {r2.data.message}"
    elif report["outcome"] == "PASS":
        t2 = float(r2.trajectory.duration)
        t3 = float(report["duration_s"])
        note = f"T3/T2={t3/t2:.3f}x, ms={ms3:.2f}/{ms2:.2f}"
        if t3 < t2 * (1.0 - 2e-3):
            report["outcome"] = "ORACLE_FAIL"
            report["failed_checks"].append("toppra3_faster_than_toppra")
            report["message"] = f"TOPPRA3 ({t3:.5f}s) < TOPPRA ({t2:.5f}s)"

    specimen = _base_specimen(
        spec, report, wasm_replayable=True,
        path_type="blended" if use_blend else "spline",
        waypoints=wps, bc_type=None if use_blend else "clamped",
        blend_tolerance=blend_tol, note=note, native_trace=trace,
    )
    return report, specimen


def _family_entry(
    fid: str,
    name: str,
    description: str,
    wasm_replayable: bool,
    default_weight: float,
    fn: Callable[[int], tuple[dict[str, Any], dict[str, Any] | None]],
) -> FamilySpec:
    matched_issues = [it for it in ISSUES if fid in it["families"]]
    repos = tuple(sorted({it["repo"] for it in matched_issues}))
    issue_ids = tuple(it["id"] for it in matched_issues)
    return FamilySpec(
        id=fid,
        name=name,
        description=description,
        repos=repos,
        issues=issue_ids,
        wasm_replayable=wasm_replayable,
        default_weight=default_weight,
        fn=fn,
    )


FAMILIES: list[FamilySpec] = [
    _family_entry(
        "hairpin_reversals", "Hairpin reversals",
        "Exact 180° foldbacks, near-180° hairpins, and return-to-start loops across blended and spline paths.",
        True, 1.0, _gen_hairpin_reversals,
    ),
    _family_entry(
        "micro_motions", "Micro motions",
        "Tiny 1e-8 to 1e-4 rad displacements and mixed-magnitude gripper moves that trigger LP NaNs or clamping.",
        True, 1.0, _gen_micro_motions,
    ),
    _family_entry(
        "stationary_and_duplicates", "Stationary & duplicates",
        "Pure stationary paths, GCS flat terminal runs, and repeated/near-duplicate waypoints (raw and deduplicated).",
        True, 1.0, _gen_stationary_and_duplicates,
    ),
    _family_entry(
        "singularity_jumps", "Singularity IK jumps",
        "Sub-millimeter steps interrupted by sudden 0.6–2.2 rad wrist flips and jagged RRT-Connect zig-zags.",
        True, 1.0, _gen_singularity_jumps,
    ),
    _family_entry(
        "dense_smooth_knots", "Dense smooth knots",
        "60–320 knot C2 splines including 1-DOF ±2π sweeps and dense N=400–1000 grids.",
        True, 0.5, _gen_dense_smooth_knots,
    ),
    _family_entry(
        "limit_overshoot_enforcement", "Limit overshoot",
        "2–10 DOF sharp splines and C1 Hermite paths with symmetric and asymmetric bounds on coarse grids.",
        True, 1.0, _gen_limit_overshoot_enforcement,
    ),
    _family_entry(
        "scaling_and_stiff_ratios", "Scaling & stiff ratios",
        "Critical a²/j==v boundary, extreme jerk >1e5, tiny limit scales, and path length scaling invariance.",
        True, 1.0, _gen_scaling_and_stiff_ratios,
    ),
    _family_entry(
        "boundary_acceleration_vibration", "Boundary acceleration",
        "Short triangular profiles and manual/clamped/natural BCs checking zero start/end velocity and acceleration.",
        True, 1.0, _gen_boundary_acceleration_vibration,
    ),
    _family_entry(
        "franka_1khz_cycle_quantize", "FR3 1 kHz quantization",
        "7-DOF Franka FR3 limits quantized to 1 ms and 4 ms ticks with finite-difference realizability checks.",
        True, 1.0, _gen_franka_1khz_cycle_quantize,
    ),
    _family_entry(
        "path_varying_limits", "Path-varying limits",
        "Piecewise-linear and step-like scale(s) profiles with sharp slowdown zones across velocity, accel, and jerk.",
        True, 1.0, _gen_path_varying_limits,
    ),
    _family_entry(
        "cartesian_tool_and_redundant", "Cartesian tool & 7-DOF",
        "Analytical 6-DOF UR5-like and 7-DOF FR3-like tool velocity/accel/jerk norms plus joint-path adherence.",
        False, 0.2, _gen_cartesian_tool_and_redundant,
    ),
    _family_entry(
        "dynamic_torque_and_rate", "Torque & torque rate",
        "Analytical 2-DOF and 3-DOF rigid-body inverse dynamics with JointTorque and JointTorqueRate limits.",
        False, 0.4, _gen_dynamic_torque_and_rate,
    ),
    _family_entry(
        "target_duration_sd", "Target duration (SD)",
        "Feasible stretched durations (1.15–3.8× T_min) and infeasible short targets expecting ERR_TARGET_DURATION.",
        True, 1.0, _gen_target_duration_sd,
    ),
    _family_entry(
        "bimanual_and_action_chunks", "Bimanual & action chunks",
        "14-DOF bimanual moves with step-like gripper channels and noisy 20–50 step policy chunks.",
        True, 0.35, _gen_bimanual_and_action_chunks,
    ),
    _family_entry(
        "position_bounded_blending", "Position-bounded blending",
        "Waypoints placed on or near joint bounds using BlendedPath and smooth_path position limits.",
        False, 1.0, _gen_position_bounded_blending,
    ),
    _family_entry(
        "monotonicity_and_invariance", "Metamorphic invariance",
        "Halving limits must not shorten duration; s-reparameterization invariance; ConstAccel vs QuinticSpline.",
        True, 1.0, _gen_monotonicity_and_invariance,
    ),
    _family_entry(
        "adversarial_invalid_inputs", "Adversarial invalid inputs",
        "Negative/crossed/NaN/Inf limits, zero moving-joint limits, C0 paths, bad grids, and negative durations.",
        False, 1.0, _gen_adversarial_invalid_inputs,
    ),
    _family_entry(
        "toppra_vs_toppra3_parity", "TOPPRA vs TOPPRA3",
        "Paired 2nd-order vs 3rd-order solves checking duration ordering, jerk enforcement, and runtime overhead.",
        True, 1.0, _gen_toppra_vs_toppra3_parity,
    ),
]

FAMILY_MAP: dict[str, FamilySpec] = {f.id: f for f in FAMILIES}
