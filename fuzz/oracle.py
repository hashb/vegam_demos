"""10-invariant verification oracle for vegam TOPP planning results."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np


@dataclass
class CaseSpec:
    """Metadata describing a planned fuzz case and its expected invariants."""

    family: str
    seed: int
    algorithm: str  # "toppra" | "toppra3" | "auto"
    dof: int
    n_waypoints: int
    vmax: np.ndarray | None = None
    amax: np.ndarray | None = None
    jmax: np.ndarray | None = None
    v_scale: Callable[[float], float] | None = None
    a_scale: Callable[[float], float] | None = None
    j_scale: Callable[[float], float] | None = None
    scale_s: list[float] | None = None
    tool_chain: Any | None = None
    tool_v_lim: float | np.ndarray | None = None
    tool_a_lim: float | np.ndarray | None = None
    tool_j_lim: float | np.ndarray | None = None
    tool_scale: Callable[[float], float] | None = None
    tool_scale_s: list[float] | None = None
    dynamics: Any | None = None
    tau_lim: np.ndarray | None = None
    tau_dot_lim: np.ndarray | None = None
    lower_bound: np.ndarray | None = None
    upper_bound: np.ndarray | None = None
    target_duration: float = 0.0
    cycle_time: float = 0.0
    expect_reject: bool = False
    expect_status: str | None = None
    expect_exc_type: str | None = None
    expect_msg_substr: str | None = None
    expected_zero_end_accel: bool = False
    n_samples: int = 1001
    limit_tol: float = 5e-3
    aux_tol: float = 1e-2
    check_jerk: bool = False
    check_path_adherence: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def _normalize_bounds(lim: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(lim, dtype=float)
    if arr.ndim == 2:
        return arr[:, 0], arr[:, 1]
    return -arr, arr


def _max_bound_ratio(
    values: np.ndarray,
    lim: np.ndarray,
    s_vals: np.ndarray | None = None,
    scale_fn: Callable[[float], float] | None = None,
) -> tuple[float, int, int]:
    """Return (max_ratio, worst_sample_idx, worst_joint_idx)."""
    lo, hi = _normalize_bounds(lim)
    if scale_fn is not None and s_vals is not None:
        scales = np.array([max(float(scale_fn(float(sv))), 1e-12) for sv in s_vals], dtype=float)[:, None]
        lo_m = lo[None, :] * scales
        hi_m = hi[None, :] * scales
    else:
        lo_m = lo[None, :]
        hi_m = hi[None, :]

    ratios = np.zeros_like(values, dtype=float)
    pos_mask = values > 0
    neg_mask = values < 0

    with np.errstate(divide="ignore", invalid="ignore"):
        # Positive violations against upper bound
        hi_finite = np.isfinite(hi_m)
        if np.any(hi_finite):
            hi_pos = hi_m > 0
            r_hi = np.where(
                pos_mask & hi_finite & hi_pos,
                values / np.where(hi_pos, hi_m, 1.0),
                np.where(pos_mask & hi_finite & (hi_m <= 0), np.inf, 0.0),
            )
            ratios = np.maximum(ratios, r_hi)
        # Negative violations against lower bound
        lo_finite = np.isfinite(lo_m)
        if np.any(lo_finite):
            lo_neg = lo_m < 0
            r_lo = np.where(
                neg_mask & lo_finite & lo_neg,
                values / np.where(lo_neg, lo_m, -1.0),
                np.where(neg_mask & lo_finite & (lo_m >= 0), np.inf, 0.0),
            )
            ratios = np.maximum(ratios, r_lo)
        # Handle strictly positive lower bound (value < lo) or strictly negative upper bound (value > hi)
        if np.any(lo_m > 0):
            below = (values < lo_m) & (lo_m > 0)
            ratios = np.maximum(ratios, np.where(below, np.inf, 0.0))
        if np.any(hi_m < 0):
            above = (values > hi_m) & (hi_m < 0)
            ratios = np.maximum(ratios, np.where(above, np.inf, 0.0))

    if ratios.size == 0:
        return 0.0, 0, 0
    flat_idx = int(np.argmax(ratios))
    si, ji = divmod(flat_idx, ratios.shape[1])
    return float(ratios[si, ji]), int(si), int(ji)


def _safe_float(x: Any, default: float | None = None) -> float | None:
    if x is None:
        return default
    v = float(x)
    return v if np.isfinite(v) else None


def verify_rejection(
    spec: CaseSpec,
    *,
    raised: Exception | None = None,
    result: Any | None = None,
    solve_ms: float = 0.0,
) -> dict[str, Any]:
    """Verify an invalid/infeasible input was cleanly rejected with diagnostics."""
    base = {
        "family": spec.family,
        "seed": spec.seed,
        "algorithm": spec.algorithm,
        "dof": spec.dof,
        "n_waypoints": spec.n_waypoints,
        "n_gridpoints": 0,
        "solve_ms": round(float(solve_ms), 4),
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
        "slow_trajectory": False,
        "stationary": False,
        "failed_checks": [],
    }
    if raised is not None:
        exc_name = type(raised).__name__
        if isinstance(raised, (ValueError, TypeError, RuntimeError)):
            msg = str(raised).strip()
            if not msg:
                base.update(
                    outcome="ORACLE_FAIL",
                    status=exc_name,
                    message="Rejected with empty exception message",
                    failed_checks=["rejection_message"],
                )
                return base
            if spec.expect_status and not spec.expect_exc_type:
                base.update(
                    outcome="ORACLE_FAIL",
                    status=exc_name,
                    message=f"Expected status {spec.expect_status}, got exception {exc_name}: {msg[:180]}",
                    failed_checks=["unexpected_reject_exception"],
                )
                return base
            if spec.expect_exc_type and exc_name != spec.expect_exc_type:
                base.update(
                    outcome="ORACLE_FAIL",
                    status=exc_name,
                    message=f"Expected exception {spec.expect_exc_type}, got {exc_name}: {msg[:180]}",
                    failed_checks=["wrong_reject_exception"],
                )
                return base
            if spec.expect_msg_substr and spec.expect_msg_substr.lower() not in msg.lower():
                base.update(
                    outcome="ORACLE_FAIL",
                    status=exc_name,
                    message=f"Expected message containing {spec.expect_msg_substr!r}, got: {msg[:180]}",
                    failed_checks=["wrong_reject_message"],
                )
                return base
            base.update(outcome="EXPECTED_REJECT", status=exc_name, message=msg[:240])
            return base
        base.update(
            outcome="EXCEPTION",
            status=exc_name,
            message=str(raised)[:240],
            failed_checks=["unexpected_exception"],
        )
        return base

    if result is None:
        base.update(
            outcome="ORACLE_FAIL",
            status="NONE",
            message="No exception and no PlanResult returned",
            failed_checks=["rejection_missing"],
        )
        return base

    status_name = result.status.name
    msg = (result.data.message or "").strip()
    base["status"] = status_name
    base["message"] = msg[:240]
    base["n_gridpoints"] = int(len(result.data.gridpoints)) if result.data.gridpoints is not None else 0

    if result.ok:
        base.update(
            outcome="ORACLE_FAIL",
            failed_checks=["expected_reject_but_ok"],
            message=f"Expected rejection ({spec.expect_status or spec.expect_exc_type or 'non-OK'}), got OK",
        )
        return base

    if spec.expect_exc_type and not spec.expect_status:
        base.update(
            outcome="ORACLE_FAIL",
            failed_checks=["expected_exception_got_result"],
            message=f"Expected exception {spec.expect_exc_type}, got {status_name}: {msg[:180]}",
        )
        return base

    if spec.expect_status and status_name != spec.expect_status:
        base.update(
            outcome="ORACLE_FAIL",
            failed_checks=["wrong_reject_status"],
            message=f"Expected status {spec.expect_status}, got {status_name}: {msg[:180]}",
        )
        return base

    if not msg:
        base.update(
            outcome="ORACLE_FAIL",
            failed_checks=["empty_reject_message"],
            message=f"Rejected with {status_name} but empty message",
        )
        return base

    if spec.expect_msg_substr and spec.expect_msg_substr.lower() not in msg.lower():
        base.update(
            outcome="ORACLE_FAIL",
            failed_checks=["wrong_reject_message"],
            message=f"Expected message containing {spec.expect_msg_substr!r}, got: {msg[:180]}",
        )
        return base

    base["outcome"] = "EXPECTED_REJECT"
    return base


def _downsample_trace(
    ts: np.ndarray,
    q: np.ndarray,
    qd: np.ndarray,
    qdd: np.ndarray,
    qddd: np.ndarray,
    joint: int,
    max_pts: int = 120,
) -> dict[str, Any]:
    if len(ts) > max_pts:
        idx = np.unique(np.linspace(0, len(ts) - 1, max_pts, dtype=int))
    else:
        idx = np.arange(len(ts))
    def _rnd(arr: np.ndarray) -> list[float]:
        return [round(float(x), 6) if np.isfinite(x) else 0.0 for x in arr]
    return {
        "t": _rnd(ts[idx]),
        "q": _rnd(q[idx, joint]),
        "qd": _rnd(qd[idx, joint]),
        "qdd": _rnd(qdd[idx, joint]),
        "qddd": _rnd(qddd[idx, joint]),
        "joint": int(joint),
    }


def _scale_profile_times(traj: Any, T: float, s_knots: list[float] | None, seg_samples: int = 64) -> np.ndarray:
    if not s_knots or len(s_knots) < 2 or not (T > 0.0):
        return np.empty(0, dtype=float)
    pts: list[np.ndarray] = []
    for k in range(len(s_knots) - 1):
        t0 = float(np.clip(traj.time_at_path_position(float(s_knots[k])), 0.0, T))
        t1 = float(np.clip(traj.time_at_path_position(float(s_knots[k + 1])), 0.0, T))
        if not np.isfinite(t0):
            continue
        if not np.isfinite(t1) or t1 <= t0:
            pts.append(np.array([t0], dtype=float))
        else:
            pts.append(np.linspace(t0, t1, seg_samples, dtype=float))
    return np.concatenate(pts) if pts else np.empty(0, dtype=float)


def verify_plan_result(
    path: Any,
    result: Any,
    spec: CaseSpec,
    solve_ms: float,
    *,
    capture_trace: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Run all 10 oracle checks on a vegam PlanResult.

    Returns ``(metrics_dict, optional_native_trace_dict)``.
    """
    if spec.expect_reject:
        return verify_rejection(spec, result=result, solve_ms=solve_ms), None

    data = result.data
    status_name = result.status.name
    n_grid = int(len(data.gridpoints)) if data.gridpoints is not None else 0
    ts_val = _safe_float(data.time_scaling, 1.0)
    report: dict[str, Any] = {
        "family": spec.family,
        "subkind": "",
        "seed": spec.seed,
        "algorithm": spec.algorithm,
        "dof": spec.dof,
        "n_waypoints": spec.n_waypoints,
        "n_gridpoints": n_grid,
        "solve_ms": round(float(solve_ms), 4),
        "duration_s": None,
        "v_ratio": None,
        "a_ratio": None,
        "j_ratio": None,
        "fd_v_ratio": None,
        "fd_a_ratio": None,
        "fd_j_ratio": None,
        "aux_ratio": None,
        "end_accel_ratio": None,
        "time_scaling": ts_val,
        "slow_trajectory": bool(result.ok and ts_val is not None and ts_val > 1.05),
        "stationary": bool(data.stationary),
        "status": status_name,
        "message": (data.message or "")[:240],
        "failed_checks": [],
    }

    if not result.ok or result.trajectory is None:
        report["outcome"] = "SOLVER_FAIL"
        report["failure_position"] = _safe_float(data.failure_position)
        report["solver_max_ratio"] = _safe_float(data.max_limit_ratio)
        return report, None

    traj = result.trajectory
    T = float(traj.duration)
    s0, s1 = [float(x) for x in path.path_interval]
    path_len = float(s1 - s0)
    failed: list[str] = []
    worst_joint = 0

    # Check 1: Finiteness & duration
    stationary = bool(data.stationary)
    if not np.isfinite(T) or T < 0.0 or (not stationary and T == 0.0):
        failed.append("invalid_duration")
        report["outcome"] = "ORACLE_FAIL"
        report["failed_checks"] = failed
        report["duration_s"] = _safe_float(T)
        return report, None

    report["duration_s"] = round(T, 8)
    grid_times = np.asarray(traj.times, dtype=float)
    if stationary:
        q_start = np.asarray(path.eval(np.array([s0]))[0], dtype=float)
        q_end = np.asarray(path.eval(np.array([s1]))[0], dtype=float)
        q_t0 = np.asarray(traj.eval(np.array([0.0]))[0], dtype=float)
        if not np.all(np.isfinite(q_t0)) or np.max(np.abs(q_t0 - q_start)) > 1e-7 or np.max(np.abs(q_t0 - q_end)) > 1e-7:
            failed.append("boundary_pos")
        report["v_ratio"] = 0.0
        report["a_ratio"] = 0.0
        report["j_ratio"] = 0.0
        report["fd_v_ratio"] = 0.0
        report["fd_a_ratio"] = 0.0
        report["fd_j_ratio"] = 0.0
        report["end_accel_ratio"] = 0.0
        report["failed_checks"] = failed
        report["outcome"] = "ORACLE_FAIL" if failed else "PASS"
        trace = None
        if capture_trace:
            trace = {"t": [0.0, 0.0], "q": [float(q_t0[0]), float(q_t0[0])], "qd": [0.0, 0.0], "qdd": [0.0, 0.0], "qddd": [0.0, 0.0], "joint": 0}
        return report, trace

    # Build dense evaluation grid merging uniform samples + knot arrival times + scale-profile zones
    uniform = np.linspace(0.0, T, spec.n_samples)
    knots = np.clip(grid_times, 0.0, T)
    extra_parts = [uniform, knots]
    for s_knots in (spec.scale_s, spec.tool_scale_s):
        st = _scale_profile_times(traj, T, s_knots)
        if len(st):
            extra_parts.append(st)
    ts = np.unique(np.concatenate(extra_parts))
    if len(ts) < 2:
        ts = np.array([0.0, T], dtype=float)

    q, qd, qdd, qddd = traj.eval_derivatives(ts)
    s_arr, sd, sdd, sddd = traj.eval_path_position(ts)

    for arr in (q, qd, qdd, qddd, s_arr, sd, sdd, sddd):
        if not np.all(np.isfinite(arr)):
            failed.append("non_finite_eval")
            report["outcome"] = "ORACLE_FAIL"
            report["failed_checks"] = failed
            return report, None

    # Check 2: Boundary positions
    p_ends = path.eval(np.array([s0, s1]))
    pos_err = max(float(np.max(np.abs(q[0] - p_ends[0]))), float(np.max(np.abs(q[-1] - p_ends[1]))))
    if pos_err > 1e-7:
        failed.append("boundary_pos")

    # Check 3: Rest-to-rest boundary velocities
    v_end_err = max(float(np.max(np.abs(qd[0]))), float(np.max(np.abs(qd[-1]))))
    if v_end_err > 1e-4:
        failed.append("boundary_vel")

    # Check 4: Boundary accelerations (TOPPRA3 with zero_end_acceleration=True)
    end_acc_abs = max(float(np.max(np.abs(qdd[0]))), float(np.max(np.abs(qdd[-1]))))
    if spec.amax is not None:
        lo_a, hi_a = _normalize_bounds(spec.amax)
        a_ref = np.maximum(np.maximum(np.abs(lo_a), np.abs(hi_a)), 1e-9)
        a_ref = np.where(np.isfinite(a_ref), a_ref, 1.0)
        end_acc_ratio = max(
            float(np.max(np.abs(qdd[0]) / a_ref)),
            float(np.max(np.abs(qdd[-1]) / a_ref)),
        )
    else:
        end_acc_ratio = end_acc_abs
    report["end_accel_ratio"] = _safe_float(end_acc_ratio)
    if spec.expected_zero_end_accel and end_acc_abs > 1e-2 and end_acc_ratio > 1e-2:
        failed.append("boundary_acc")

    # Check 5: Dense kinematic limits
    if spec.vmax is not None:
        vr, _, vj = _max_bound_ratio(qd, spec.vmax, s_arr, spec.v_scale)
        report["v_ratio"] = _safe_float(vr)
        if vr > 1.0 + spec.limit_tol:
            failed.append("vel_limit")
            worst_joint = vj
    if spec.amax is not None:
        ar, _, aj = _max_bound_ratio(qdd, spec.amax, s_arr, spec.a_scale)
        report["a_ratio"] = _safe_float(ar)
        if ar > 1.0 + spec.limit_tol:
            failed.append("acc_limit")
            worst_joint = aj
        elif worst_joint == 0:
            worst_joint = aj
    if spec.jmax is not None:
        jr, _, jj = _max_bound_ratio(qddd, spec.jmax, s_arr, spec.j_scale)
        report["j_ratio"] = _safe_float(jr)
        if spec.check_jerk and jr > 1.0 + spec.limit_tol:
            failed.append("jerk_limit")
            worst_joint = jj

    # Check 6: Controller-tick finite-difference realizability
    if spec.cycle_time > 0.0 and T >= spec.cycle_time:
        try:
            tc, qc, qdc, qddc, qdddc = traj.sample_at_cycle(spec.cycle_time)
            dt_arr = np.diff(tc)
            if len(dt_arr) >= 1 and np.all(dt_arr > 0):
                dt = dt_arr[:, None]
                fd_v = np.diff(qc, axis=0) / dt
                fd_a = np.diff(qdc, axis=0) / dt
                sc_mid = 0.5 * (traj.eval_path_position(tc)[0][:-1] + traj.eval_path_position(tc)[0][1:])
                if spec.vmax is not None:
                    fvr, _, _ = _max_bound_ratio(fd_v, spec.vmax, sc_mid, spec.v_scale)
                    report["fd_v_ratio"] = _safe_float(fvr)
                    if fvr > 1.02:
                        failed.append("fd_vel_tick")
                if spec.amax is not None:
                    far, _, _ = _max_bound_ratio(fd_a, spec.amax, sc_mid, spec.a_scale)
                    report["fd_a_ratio"] = _safe_float(far)
                    if far > 1.02:
                        failed.append("fd_acc_tick")
                if spec.check_jerk and spec.jmax is not None and len(tc) >= 3:
                    fd_j = np.diff(qddc, axis=0) / dt
                    fjr, _, _ = _max_bound_ratio(fd_j, spec.jmax, sc_mid, spec.j_scale)
                    report["fd_j_ratio"] = _safe_float(fjr)
                    if fjr > 1.05:
                        failed.append("fd_jerk_tick")
        except Exception:
            failed.append("sample_at_cycle_error")
    elif T > 1e-4:
        dt_u = min(0.004, T / 50.0)
        n_u = int(min(2001, max(20, np.floor(T / dt_u) + 1)))
        tu = np.linspace(0.0, T, n_u)
        dt = float(tu[1] - tu[0])
        qu, qdu, qddu, _ = traj.eval_derivatives(tu)
        su_mid = 0.5 * (traj.eval_path_position(tu)[0][:-1] + traj.eval_path_position(tu)[0][1:])
        if spec.vmax is not None:
            fvr, _, _ = _max_bound_ratio(np.diff(qu, axis=0) / dt, spec.vmax, su_mid, spec.v_scale)
            report["fd_v_ratio"] = _safe_float(fvr)
        if spec.amax is not None:
            far, _, _ = _max_bound_ratio(np.diff(qdu, axis=0) / dt, spec.amax, su_mid, spec.a_scale)
            report["fd_a_ratio"] = _safe_float(far)
        if spec.check_jerk and spec.jmax is not None:
            fjr, _, _ = _max_bound_ratio(np.diff(qddu, axis=0) / dt, spec.jmax, su_mid, spec.j_scale)
            report["fd_j_ratio"] = _safe_float(fjr)

    # Check 7: Tool / Torque / Torque-rate & path adherence
    aux_ratio = 0.0
    if spec.tool_chain is not None:
        # Subsample up to 251 points for fast Python FK evaluation
        sub_idx = np.unique(np.linspace(0, len(ts) - 1, min(len(ts), 251), dtype=int))
        chain = spec.tool_chain
        tvs = []
        tas = []
        tjs = []
        for idx in sub_idx:
            _, v, a, j = chain.tool_state(q[idx], qd[idx], qdd[idx], qddd[idx])
            tvs.append(v)
            tas.append(a)
            tjs.append(j)
        tv_arr = np.asarray(tvs, dtype=float)
        ta_arr = np.asarray(tas, dtype=float)
        tj_arr = np.asarray(tjs, dtype=float)
        s_sub = s_arr[sub_idx]
        scales = (
            np.array([max(float(spec.tool_scale(float(sv))), 1e-12) for sv in s_sub], dtype=float)
            if spec.tool_scale is not None
            else np.ones(len(s_sub), dtype=float)
        )
        if spec.tool_v_lim is not None:
            lv = np.asarray(spec.tool_v_lim, dtype=float)
            if lv.ndim == 0:
                r = float(np.max(np.linalg.norm(tv_arr, axis=1) / (float(lv) * scales)))
            else:
                r, _, _ = _max_bound_ratio(tv_arr, lv, s_sub, spec.tool_scale)
            aux_ratio = max(aux_ratio, r)
            if r > 1.0 + spec.aux_tol:
                failed.append("tool_vel_limit")
        if spec.tool_a_lim is not None:
            la = np.asarray(spec.tool_a_lim, dtype=float)
            if la.ndim == 0:
                r = float(np.max(np.linalg.norm(ta_arr, axis=1) / (float(la) * scales)))
            else:
                r, _, _ = _max_bound_ratio(ta_arr, la, s_sub, spec.tool_scale)
            aux_ratio = max(aux_ratio, r)
            if r > 1.0 + spec.aux_tol:
                failed.append("tool_acc_limit")
        if spec.tool_j_lim is not None and spec.check_jerk:
            lj = np.asarray(spec.tool_j_lim, dtype=float)
            if lj.ndim == 0:
                r = float(np.max(np.linalg.norm(tj_arr, axis=1) / (float(lj) * scales)))
            else:
                r, _, _ = _max_bound_ratio(tj_arr, lj, s_sub, spec.tool_scale)
            aux_ratio = max(aux_ratio, r)
            if r > 1.0 + spec.aux_tol:
                failed.append("tool_jerk_limit")

    if spec.check_path_adherence:
        sub_idx = np.unique(np.linspace(0, len(ts) - 1, min(len(ts), 121), dtype=int))
        q_on_path = path.eval(s_arr[sub_idx])
        path_err = float(np.max(np.abs(q[sub_idx] - q_on_path)))
        if path_err > 1e-7:
            failed.append("path_adherence")

    if spec.dynamics is not None:
        sub_idx = np.unique(np.linspace(0, len(ts) - 1, min(len(ts), 251), dtype=int))
        dyn = spec.dynamics
        taus = np.array([dyn.inv_dyn(q[i], qd[i], qdd[i]) for i in sub_idx], dtype=float)
        if spec.tau_lim is not None:
            tr, _, tj = _max_bound_ratio(taus, spec.tau_lim)
            aux_ratio = max(aux_ratio, tr)
            if tr > 1.0 + spec.aux_tol:
                failed.append("torque_limit")
                worst_joint = tj
        if spec.tau_dot_lim is not None and spec.check_jerk:
            tdots = np.array([dyn.inv_dyn_dot(q[i], qd[i], qdd[i], qddd[i]) for i in sub_idx], dtype=float)
            tdr, _, tdj = _max_bound_ratio(tdots, spec.tau_dot_lim)
            aux_ratio = max(aux_ratio, tdr)
            if tdr > 1.0 + spec.aux_tol:
                failed.append("torque_rate_limit")
                worst_joint = tdj

    if spec.tool_chain is not None or spec.dynamics is not None:
        report["aux_ratio"] = _safe_float(aux_ratio)

    # Check 8: Joint position bounds
    if spec.lower_bound is not None and spec.upper_bound is not None:
        lb = np.asarray(spec.lower_bound, dtype=float)[None, :]
        ub = np.asarray(spec.upper_bound, dtype=float)[None, :]
        if np.any(q < lb - 1e-6) or np.any(q > ub + 1e-6):
            failed.append("position_bound")

    # Check 9: Monotonicity & inverse lookup round-trip
    if len(grid_times) >= 2 and np.any(np.diff(grid_times) < -1e-12):
        failed.append("non_monotonic_times")
    if np.any(np.diff(s_arr) < -1e-9):
        failed.append("non_monotonic_s")
    if path_len > 0:
        wpos = getattr(path, "waypoint_positions", None)
        if wpos is not None and len(wpos) >= 3:
            interior = np.asarray(wpos, dtype=float)
            interior = interior[(interior > s0 + 1e-9 * path_len) & (interior < s1 - 1e-9 * path_len)]
            if len(interior) > 8:
                interior = interior[np.linspace(0, len(interior) - 1, 8, dtype=int)]
            s_tests = interior
        else:
            s_tests = np.linspace(s0 + 0.1 * path_len, s1 - 0.1 * path_len, 6)
        inv_tol = max(1e-4 * path_len, 1e-6)
        for st in s_tests:
            t_s = float(traj.time_at_path_position(float(st)))
            if not np.isfinite(t_s) or t_s < -1e-9 or t_s > T + 1e-9:
                failed.append("inverse_lookup_bounds")
                break
            s_rt = float(traj.eval_path_position(np.array([np.clip(t_s, 0.0, T)]))[0][0])
            if abs(s_rt - float(st)) > inv_tol:
                failed.append("inverse_lookup_error")
                break

    # Check 10: Cycle-time & target duration
    if spec.cycle_time > 0.0:
        ticks = T / spec.cycle_time
        if abs(ticks - round(ticks)) > 1e-6:
            failed.append("cycle_quantize")
    if spec.target_duration > 0.0:
        if abs(T - spec.target_duration) > max(1e-3 * spec.target_duration, 1e-4):
            failed.append("target_duration_mismatch")

    report["failed_checks"] = failed
    report["outcome"] = "ORACLE_FAIL" if failed else "PASS"

    trace = _downsample_trace(ts, q, qd, qdd, qddd, worst_joint) if capture_trace else None
    return report, trace
