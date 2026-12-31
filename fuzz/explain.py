#!/usr/bin/env python3
"""Deterministic plain-English failure explanations for vegam TOPP fuzz results.

Runs automatically inside ``fuzz/run_fuzz.py`` and ``fuzz/finalize_extended.py``
so updating tests or running new campaigns produces readable notes without an LLM.
Can also be run standalone: ``python fuzz/explain.py --dir fuzz/results/extended-1m``.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

CHECK_LABELS: dict[str, str] = {
    "invalid_duration": "Invalid trajectory duration",
    "non_finite_eval": "Non-finite trajectory output (NaN/Inf)",
    "boundary_pos": "Endpoint position mismatch",
    "output_type_endpoints": "Output mode endpoint mismatch",
    "boundary_vel": "Non-zero start/end velocity",
    "boundary_acc": "Non-zero start/end acceleration",
    "vel_limit": "Joint velocity limit exceeded",
    "acc_limit": "Joint acceleration limit exceeded",
    "jerk_limit": "Joint jerk limit exceeded",
    "fd_vel_tick": "Controller-tick velocity exceeded",
    "fd_acc_tick": "Controller-tick acceleration exceeded",
    "fd_jerk_tick": "Controller-tick jerk exceeded",
    "sample_at_cycle_error": "Controller-tick sampling failed",
    "tool_vel_limit": "Tool speed limit exceeded",
    "tool_acc_limit": "Tool acceleration limit exceeded",
    "tool_jerk_limit": "Tool jerk limit exceeded",
    "torque_limit": "Joint torque limit exceeded",
    "torque_rate_limit": "Joint torque-rate limit exceeded",
    "path_adherence": "Trajectory left the joint path",
    "position_bound": "Joint position limit exceeded",
    "non_monotonic_times": "Non-increasing knot times",
    "non_monotonic_s": "Path progress went backward",
    "inverse_lookup_bounds": "Path-to-time lookup out of range",
    "inverse_lookup_error": "Path-to-time lookup inaccurate",
    "cycle_quantize": "Controller tick alignment",
    "target_duration_mismatch": "Target duration missed",
    "scaling_invariance": "Limit scaling invariance failed",
    "limit_monotonicity": "Tighter limits ran faster",
    "reparam_invariance": "Path reparameterization changed timing",
    "output_type_duration": "Output modes disagreed on duration",
    "toppra3_faster_than_toppra": "Jerk-limited ran faster than 2nd-order",
    "rejection_message": "Empty exception message",
    "rejection_missing": "Missing rejection result",
    "expected_reject_but_ok": "Invalid input was accepted",
    "wrong_reject_status": "Unexpected rejection code",
    "empty_reject_message": "Empty failure message",
    "waypoint_interpolation": "Trajectory missed a waypoint",
    "waypoint_times_size": "Wrong number of waypoint times",
    "waypoint_time_bounds": "Waypoint times out of order",
    "path_deviation_limit": "Strayed too far from the waypoint polyline",
    "discontinuity": "Jump in the motion",
    "arc_length_bloat": "Detour between waypoints",
    "blended_arc_bloat": "Detour around blended corners",
    "tool_arc_bloat": "Detour of the tool",
    "speed_chatter": "Speed goes up and down repeatedly",
    "resampling_chatter": "Speed chatter after adding waypoints",
    "resampling_invariance": "Adding waypoints changed the duration",
    "dense_reversal": "Moved backward between dense waypoints",
    "collinear_reversal": "Moved backward on a straight line",
    "collinear_deviation": "Left a straight line",
    "collinear_slowdown": "Slower than a direct straight-line move",
    "polygon_slowdown": "Slower than stopping at each corner",
    "slower_than_stop_all": "Slower than stopping at each waypoint",
    "toppra3_slowdown": "TOPPRA3 much slower than TOPPRA",
    "zuegig_vs_toppra3_slowdown": "zuegig much slower than TOPPRA3",
    "zuegig_resample_slowdown": "Adding waypoints slowed zuegig down",
    "zuegig_resample_reversal": "Adding waypoints made zuegig move backward",
    "zuegig_exception": "zuegig raised an exception",
}

STATUS_LABELS: dict[str, str] = {
    "OK": "Solved successfully",
    "ERR_UNKNOWN": "Unexpected internal error",
    "ERR_FAIL_CONTROLLABLE": "Path infeasible under limits",
    "ERR_FAIL_FORWARD_PASS": "Forward pass failed",
    "ERR_UNINITIALIZED": "Solver not initialized",
    "ERR_FAIL_FEASIBLE": "Feasible set computation failed",
    "ERR_FAIL_JERK_REFINEMENT": "Jerk refinement failed",
    "ERR_LIMITS_NOT_SATISFIED": "Limits not satisfied",
    "ERR_TARGET_DURATION": "Target duration unreachable",
    "ERR_INVALID_INPUT": "Invalid input",
}

_PATH_TYPE_LABELS: dict[str, str] = {
    "spline": "cubic spline",
    "blended": "corner-blended path",
    "hermite": "cubic Hermite spline",
    "spline_smoothed": "smoothed cubic spline",
    "invalid": "deliberately invalid input",
    "zuegig": "motion",
}

_FAMILY_HUMAN_CONTEXT: dict[str, str] = {
    "hairpin_reversals": "sharp reversal or closed-loop path",
    "micro_motions": "tiny sub-milliradian displacement",
    "stationary_and_duplicates": "stationary or repeated-waypoint path",
    "singularity_jumps": "wrist-singularity jump or jagged RRT path",
    "dense_smooth_knots": "high-density smooth spline",
    "limit_overshoot_enforcement": "coarse-grid spline with strict limit checks",
    "scaling_and_stiff_ratios": "extreme speed/accel/jerk scaling ratio",
    "boundary_acceleration_vibration": "smooth start/stop boundary acceleration test",
    "franka_1khz_cycle_quantize": "Franka Research 3 controller-tick alignment test",
    "path_varying_limits": "path with a position-varying slowdown zone",
    "cartesian_tool_and_redundant": "Cartesian tool-space limit test",
    "dynamic_torque_and_rate": "rigid-body torque and torque-rate test",
    "target_duration_sd": "requested target-duration test",
    "bimanual_and_action_chunks": "bimanual or noisy policy action-chunk path",
    "position_bounded_blending": "path touching joint position limits",
    "monotonicity_and_invariance": "metamorphic scaling/consistency check",
    "adversarial_invalid_inputs": "invalid input contract test",
    "toppra_vs_toppra3_parity": "2nd-order vs jerk-limited comparison",
    "zuegig": "motion planned through waypoints",
    "cartesian_6dof_flips": "6-joint Cartesian path with wrist flips",
}


def _humanize_code(code: str) -> str:
    txt = code.replace("ERR_", "").replace("_", " ").strip().lower()
    return txt[:1].upper() + txt[1:] if txt else "Unknown issue"


def _fmt_tick(cycle_time: float) -> str:
    ms = cycle_time * 1000.0
    hz = 1.0 / cycle_time if cycle_time > 0 else 0.0
    ms_str = f"{ms:g} ms"
    return f"{ms_str} ({hz:,.0f} Hz)" if hz >= 1.0 else ms_str


def _expand_note(note: str) -> str:
    if not note:
        return ""
    s = note
    s = re.sub(r"\bFR3\b", "Franka Research 3 arm", s)
    m = re.search(r"dt=(\d+(?:\.\d+)?)ms", s)
    if m:
        ms = float(m.group(1))
        hz = 1000.0 / ms if ms > 0 else 0.0
        s = re.sub(r"dt=\d+(?:\.\d+)?ms", f"snapped to {ms:g} ms ({hz:,.0f} Hz) control ticks", s)
    s = s.replace("raw duplicates", "uncleaned repeated or near-duplicate waypoints")
    s = s.replace("deduped", "after removing duplicate waypoints")
    s = s.replace("bc=clamped", "zero start/end path slope (clamped)")
    s = s.replace("bc=natural", "zero start/end path curvature (natural)")
    s = s.replace("bc=not-a-knot", "not-a-knot boundary conditions")
    s = re.sub(r"slowdown factor=([0-9.]+)", r"a slowdown zone dropping limits to \1× normal", s)
    return s


def _describe_test(sp: dict[str, Any]) -> str:
    dof = sp.get("dof") or 0
    n_wp = sp.get("n_waypoints") or 0
    ptype = _PATH_TYPE_LABELS.get(sp.get("path_type", ""), sp.get("path_type", "path"))
    algo_raw = (sp.get("options", {}).get("algorithm") or sp.get("algorithm") or "auto").lower()
    algo = {
        "toppra3": "jerk-limited TOPPRA3",
        "toppra": "2nd-order TOPPRA",
        "zuegig": "zuegig",
        "auto": "auto-selected solver",
    }.get(algo_raw, algo_raw)
    ct = float((sp.get("options") or {}).get("cycle_time") or 0.0)
    td = float((sp.get("options") or {}).get("duration") or 0.0)
    note_txt = _expand_note(sp.get("note") or "")
    ctx = _FAMILY_HUMAN_CONTEXT.get(sp.get("family", ""), "")

    head = f"{dof}-joint {ptype} through {n_wp} waypoints" if dof and n_wp else (ctx or "Fuzz test case")
    if sp.get("path_type") == "invalid":
        return f"Deliberately invalid {dof}-joint input ({note_txt or 'contract test'}) — expected to be rejected cleanly with an error message."

    parts = [f"{head}, planned with {algo}"]
    if ct > 0:
        parts.append(f"and rounded to {_fmt_tick(ct)} controller ticks")
    elif td > 0:
        parts.append(f"targeting a {td:.3f} s total duration")
    sent = " ".join(parts) + "."
    if note_txt and note_txt not in sent:
        sent += f" Scenario: {note_txt}."
    return sent


def _explain_check(check: str, sp: dict[str, Any]) -> str:
    nat = sp.get("native") or {}
    opts = sp.get("options") or {}
    ct = float(opts.get("cycle_time") or 0.0)
    dur = nat.get("duration_s")
    vr = nat.get("v_ratio")
    ar = nat.get("a_ratio")
    jr = nat.get("j_ratio")
    note = _expand_note(sp.get("note") or "")

    if check == "cycle_quantize":
        tick_str = _fmt_tick(ct) if ct > 0 else "controller"
        extra = ""
        if dur is not None and ct > 0:
            ticks = dur / ct
            err = abs(ticks - round(ticks))
            extra = (
                f" For this trajectory (~{dur:.4f} s), the unrounded floating-point duration fell slightly off an exact"
                " integer tick boundary"
            )
            if err > 0:
                extra += f" (drift {err:.2e} ticks vs the 1e-6 tick tolerance)."
            else:
                extra += " by just over the 1e-6 tick tolerance (raw float precision exceeded the rounded display value)."
        return (
            f"The planner was asked to make the total duration an exact whole number of {tick_str} ticks, "
            "so a real-time robot controller finishes cleanly on a tick boundary. "
            "The solver reported OK, but the returned duration missed an integer tick count by more than 1e-6 ticks."
            + extra
        )

    if check == "vel_limit":
        pct = f"{(vr - 1.0) * 100:.2f}%" if vr is not None else "more than 0.5%"
        ratio_txt = f"{vr:.4f}× ({pct} over)" if vr is not None else "above 1.005×"
        where = f" on a path with {note}" if note else ""
        return (
            f"Between grid points, joint velocity reached {ratio_txt} of the declared limit, "
            f"exceeding the checker's 0.5% tolerance{where}."
        )

    if check == "acc_limit":
        pct = f"{(ar - 1.0) * 100:.2f}%" if ar is not None else "more than 0.5%"
        ratio_txt = f"{ar:.4f}× ({pct} over)" if ar is not None else "above 1.005×"
        where = f" on a path with {note}" if note else ""
        return (
            f"Between grid points, joint acceleration reached {ratio_txt} of the declared limit, "
            f"exceeding the checker's 0.5% tolerance{where}."
        )

    if check == "jerk_limit":
        pct = f"{(jr - 1.0) * 100:.2f}%" if jr is not None else "more than 0.5%"
        ratio_txt = f"{jr:.4f}× ({pct} over)" if jr is not None else "above 1.005×"
        return f"Joint jerk reached {ratio_txt} of the declared limit, exceeding the checker's 0.5% tolerance."

    if check in ("fd_vel_tick", "fd_acc_tick", "fd_jerk_tick"):
        kind = {"fd_vel_tick": "velocity", "fd_acc_tick": "acceleration", "fd_jerk_tick": "jerk"}[check]
        return (
            f"When sampled at exact controller ticks and numerically differentiated, the commanded {kind} "
            "exceeded the allowed limit (planning-to-execution gap)."
        )

    if check == "boundary_pos":
        return "The planned trajectory's start or end joint position did not match the input path endpoints within 1e-7 rad."
    if check == "boundary_vel":
        return "The robot was not at rest (|velocity| > 1e-4) at the start or end of the trajectory."
    if check == "boundary_acc":
        return "Acceleration was expected to be zero at the start and end for smooth stopping, but stayed above tolerance."
    if check == "non_finite_eval":
        return "Evaluating the trajectory produced NaN or infinite values."
    if check == "invalid_duration":
        return "The returned trajectory duration was negative, NaN/Inf, or zero for a non-stationary path."
    if check == "path_adherence":
        return "The time-parameterized joint positions drifted off the input geometric path q(s) by more than 1e-7."
    if check == "position_bound":
        return "The blended or smoothed path stepped outside the declared joint position bounds."
    if check == "non_monotonic_times":
        return "Arrival times at successive grid points went backward instead of increasing."
    if check == "non_monotonic_s":
        return "Path progress s(t) moved backward along the path during playback."
    if check in ("inverse_lookup_bounds", "inverse_lookup_error"):
        return "Mapping a path position s back to its arrival time via time_at_path_position did not round-trip accurately."
    if check == "target_duration_mismatch":
        return "The returned trajectory duration did not match the explicitly requested target duration."
    if check == "scaling_invariance":
        return "Scaling all limits down by factor k did not stretch trajectory duration by 1/k as physics requires."
    if check == "limit_monotonicity":
        return "Cutting velocity, acceleration, and jerk limits in half unexpectedly produced a shorter duration."
    if check == "reparam_invariance":
        return "Rescaling the path parameter s changed the physical trajectory duration."
    if check == "toppra3_faster_than_toppra":
        return "Adding a jerk constraint unexpectedly produced a shorter duration than solving without one."
    if check in ("tool_vel_limit", "tool_acc_limit", "tool_jerk_limit"):
        kind = {"tool_vel_limit": "speed", "tool_acc_limit": "acceleration", "tool_jerk_limit": "jerk"}[check]
        return f"Cartesian end-effector {kind} exceeded the declared tool-space limit."
    if check in ("torque_limit", "torque_rate_limit"):
        kind = "torque" if check == "torque_limit" else "torque rate"
        return f"Required joint {kind} from the inverse-dynamics model exceeded its declared limit."
    if check == "expected_reject_but_ok":
        return "A deliberately invalid or infeasible input was accepted as OK instead of being rejected."
    if check == "empty_reject_message":
        return "The solver rejected the input but returned an empty diagnostic message."

    label = CHECK_LABELS.get(check, _humanize_code(check))
    return f"The '{label}' verification check failed on this trajectory."


def _explain_exception(msg: str, note: str = "") -> tuple[str, str]:
    m = re.search(r"blend at waypoint (\d+) would be shorter than ([^\s]+) of the path \(([^\s]+) of ([^\s)]+)\)", msg)
    if m:
        wp_i, thresh, actual, total = m.groups()
        return (
            "Path blend too short",
            f"Path construction stopped before planning because waypoint {wp_i} sat almost directly on top of a neighbor, "
            f"shrinking the corner blend to {actual} out of {total} path length (below the {thresh} safety limit). "
            "Removing near-duplicate waypoints beforehand prevents this.",
        )
    if "outside the joint position bounds" in msg:
        return (
            "Input exceeds position bounds",
            "The input path exceeded the joint position limits by more than the smoothing tolerance, so smoothing refused to proceed.",
        )
    if "could not satisfy the position bounds" in msg:
        return (
            "Position bounds infeasible",
            "Path smoothing could not find a curve that stayed within the declared joint position bounds.",
        )
    clean_note = f" ({_expand_note(note)})" if note else ""
    snippet = msg.strip().splitlines()[0][:180] if msg.strip() else "an unhandled error was raised"
    return (
        "Unhandled exception",
        f"An exception interrupted path construction or planning{clean_note}: {snippet}",
    )


def _explain_solver_fail(status: str, msg: str, note: str = "") -> tuple[str, str]:
    label = STATUS_LABELS.get(status, _humanize_code(status))
    dup_hint = (
        " In this test the path had uncleaned repeated or near-duplicate waypoints, which create tiny ultra-sharp segments."
        if "duplicate" in note.lower()
        else ""
    )
    vm = re.search(r"violation ratio ([0-9.eE+-]+)", msg)
    ratio_hint = f" (worst jerk violation ratio reached {vm.group(1)}×)" if vm else ""
    if status == "ERR_FAIL_JERK_REFINEMENT":
        return (
            label,
            f"The jerk-limited solver (TOPPRA3) could not find a smooth speed profile that met all jerk limits "
            f"even after refining the grid{ratio_hint}.{dup_hint}",
        )
    if status == "ERR_FAIL_FORWARD_PASS":
        return (
            label,
            f"After computing feasible speed bounds, the solver's forward integration pass failed to produce a valid "
            f"speed profile across the path{ratio_hint}.{dup_hint}",
        )
    if status == "ERR_FAIL_CONTROLLABLE":
        return (
            label,
            f"The solver found no feasible speed profile satisfying all constraints along the path.{dup_hint}",
        )
    if status == "ERR_TARGET_DURATION":
        return (
            label,
            "The requested target duration is shorter than the fastest feasible trajectory for these limits.",
        )
    if status == "ERR_LIMITS_NOT_SATISFIED":
        return (
            label,
            "After iterative tightening and slowdown retries, the output trajectory still exceeded a declared limit.",
        )
    first_line = msg.strip().splitlines()[0][:180] if msg.strip() else status
    return (label, f"The planner did not succeed ({status}): {first_line}.{dup_hint}")


def explain_specimen(sp: dict[str, Any]) -> dict[str, Any]:
    """Return plain-English ``{title, summary, why_failed}`` for a single specimen."""
    outcome = sp.get("outcome", "")
    status = sp.get("status", "")
    msg = sp.get("message") or ""
    note = sp.get("note") or ""
    checks = sp.get("failed_checks") or []
    summary = _describe_test(sp)

    if outcome == "PASS":
        return {"title": "Passed all checks", "summary": summary, "why_failed": None}
    if outcome == "EXPECTED_REJECT":
        return {
            "title": "Rejected as expected",
            "summary": summary,
            "why_failed": None,
        }
    if outcome == "ORACLE_FAIL":
        if checks:
            title = " & ".join(CHECK_LABELS.get(c, _humanize_code(c)) for c in checks[:2])
            if len(checks) > 2:
                title += f" (+{len(checks) - 2})"
            why = " ".join(_explain_check(c, sp) for c in checks)
        else:
            title = "Verification check failed"
            why = f"The solver returned OK, but a post-solve invariant failed ({msg[:180] or 'no extra message'})."
        return {"title": title, "summary": summary, "why_failed": why}
    if outcome == "SOLVER_FAIL":
        title, why = _explain_solver_fail(status, msg, note)
        return {"title": title, "summary": summary, "why_failed": why}
    # EXCEPTION
    title, why = _explain_exception(msg, note)
    return {"title": title, "summary": summary, "why_failed": why}


def explain_family_reason(
    family: dict[str, Any], reason_entry: dict[str, Any], sample_msg: str = "", planner: str = "mixed"
) -> dict[str, Any]:
    """Return a readable note entry for a ``family.top_failure_reasons`` item."""
    reason = str(reason_entry.get("reason") or "")
    count = int(reason_entry.get("count") or 0)
    prefix, _, body = reason.partition(":")
    dummy_note = "raw duplicates" if family.get("id") == "stationary_and_duplicates" else ""

    if prefix == "SOLVER_FAIL":
        label, text = _explain_solver_fail(body, sample_msg, dummy_note)
    elif prefix == "EXCEPTION":
        label, text = _explain_exception(sample_msg, dummy_note)
    elif prefix == "ORACLE_FAIL":
        checks = [c.strip() for c in body.split(",") if c.strip()]
        label = " & ".join(CHECK_LABELS.get(c, _humanize_code(c)) for c in checks[:2]) or "Verification failure"
        fake_sp = {
            "family": family.get("id", ""),
            "note": dummy_note,
            "options": {"cycle_time": 0.001 if family.get("id") == "franka_1khz_cycle_quantize" else 0.0},
            "native": {
                "v_ratio": family.get("worst_v_ratio"),
                "a_ratio": family.get("worst_a_ratio"),
                "j_ratio": family.get("worst_j_ratio"),
            },
        }
        if planner == "zuegig" and family.get("id") == "path_varying_limits":
            text = (
                "zuegig uses one limit per waypoint segment and samples a limit function to find the lowest value there. "
                "These cases drop the limits over only 0.1–5% of the path, and the drop fell between two samples. "
                "Limits given as points instead of a function are not sampled."
            )
        elif checks == ["vel_limit"] and family.get("worst_v_ratio") is not None:
            vr = family["worst_v_ratio"]
            text = (
                f"Joint velocity peaked up to {vr:.4f}× (+{(vr - 1.0) * 100:.2f}% over the limit) between grid points "
                "on paths with steep slowdown ramps, exceeding the 0.5% verification margin."
            )
        elif checks == ["acc_limit"] and family.get("worst_a_ratio") is not None:
            ar = family["worst_a_ratio"]
            text = (
                f"Joint acceleration peaked up to {ar:.4f}× (+{(ar - 1.0) * 100:.2f}% over the limit) between grid points "
                "on paths with steep slowdown ramps, exceeding the 0.5% verification margin."
            )
        elif checks == ["cycle_quantize"]:
            text = (
                "The solver returned OK when snapping duration to exact 1 ms (1,000 Hz) controller ticks, "
                "but the returned duration drifted slightly past the 1e-6 tick tolerance."
            )
        else:
            text = " ".join(_explain_check(c, fake_sp) for c in checks) or f"Check failed: {body}."
    else:
        label = _humanize_code(reason)
        text = sample_msg[:180] if sample_msg else f"Recorded failure code: {reason}."

    return {"reason": reason, "label": label, "count": count, "plain_english": text}


def _collect_sample_messages(target_dir: Path, specimens: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """Find one representative message per (family, outcome:detail) from logs or specimens."""
    msgs: dict[tuple[str, str], str] = {}
    for sp in specimens:
        if sp.get("outcome") in ("PASS", "EXPECTED_REJECT"):
            continue
        fam = sp.get("family", "")
        out = sp.get("outcome", "")
        checks = sp.get("failed_checks") or []
        key_tag = f"{out}:{','.join(checks) if checks else sp.get('status', '')}"
        if (fam, key_tag) not in msgs and sp.get("message"):
            msgs[(fam, key_tag)] = sp["message"]
        if (fam, out) not in msgs and sp.get("message"):
            msgs[(fam, out)] = sp["message"]

    for fname in ("failures.jsonl", "trials.jsonl"):
        log_path = target_dir / fname
        if not log_path.exists():
            continue
        with log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                out = r.get("outcome", "")
                if out in ("PASS", "EXPECTED_REJECT"):
                    continue
                fam = r.get("family", "")
                checks = r.get("failed_checks") or []
                key_tag = f"{out}:{','.join(checks) if checks else r.get('status', '')}"
                if r.get("message"):
                    msgs.setdefault((fam, key_tag), r["message"])
                    msgs.setdefault((fam, out), r["message"])
    return msgs


def enrich_directory(target_dir: Path) -> None:
    """Attach deterministic plain-English notes to summary.json and specimens.json."""
    target_dir = Path(target_dir)
    sum_path = target_dir / "summary.json"
    spec_path = target_dir / "specimens.json"

    summary = json.loads(sum_path.read_text(encoding="utf-8"))
    spec_bundle = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {"specimens": []}
    specimens = spec_bundle.get("specimens") or []
    sample_msgs = _collect_sample_messages(target_dir, specimens)

    planner = (summary.get("meta") or {}).get("planner", "mixed")
    for fam in summary.get("families", []):
        fid = fam.get("id", "")
        notes = []
        for entry in fam.get("top_failure_reasons", []):
            reason = entry.get("reason", "")
            prefix = reason.split(":", 1)[0]
            msg = sample_msgs.get((fid, reason)) or sample_msgs.get((fid, prefix)) or ""
            notes.append(explain_family_reason(fam, entry, msg, planner))
        fam["failure_notes"] = notes

    for sp in specimens:
        sp["plain_english"] = explain_specimen(sp)

    sum_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if spec_path.exists():
        spec_path.write_text(json.dumps(spec_bundle, indent=2), encoding="utf-8")
    print(f"Enriched plain-English notes in {target_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate plain-English failure explanations for fuzz results.")
    parser.add_argument("--dir", type=str, required=True, help="Directory containing summary.json and specimens.json.")
    args = parser.parse_args()
    enrich_directory(Path(args.dir).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
