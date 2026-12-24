"""Turn the recorded runs into Rerun files: one .rrd per motion, with plan and RTDE feedback per joint."""

import sys

import numpy as np
import rerun as rr
import rerun.blueprint as rrb

BLUE, ORANGE, AQUA, YELLOW, GRAY = (51, 140, 237), (231, 102, 36), (0, 168, 136), (210, 142, 5), (138, 138, 138)
SIX = (BLUE, ORANGE, AQUA, YELLOW, (226, 77, 139), (10, 172, 35))  # one per joint
JOINTS = ("J1 base", "J2 shoulder", "J3 elbow", "J4 wrist 1", "J5 wrist 2", "J6 wrist 3")
LIMIT = 0.6 * np.array([150, 150, 150, 28, 28, 28])  # torque limit of the plans (Nm)
# Motor inertia seen at the joint, from the simulator's own joint_size*_eseries.conf: rotor * gear^2.
ROTOR = np.array([1.8774e-4] * 3 + [2.0767e-5] * 3) * 101**2
VECTORS = {"J": JOINTS, "TCP": ("x", "y", "z", "rx", "ry", "rz"), "xyz": ("x", "y", "z")}
PLOTTED = {"target_q", "actual_q", "target_qd", "actual_qd", "target_qdd", "target_moment", "actual_current_as_torque"}


def convert(name, folder):
    a = np.load(f"{folder}/{name}.npz")
    seq = a["output_int_register_24"].astype(int)
    first = int(np.argmax(seq == 0))  # controller step that used setpoint 0
    t = a["timestamp"] - a["timestamp"][first]
    n = len(a["plan_t"])
    # The servo filter delays the motion: find the delay that fits the position best.
    delay = min(range(60), key=lambda d: np.sum((a["target_q"][first + d : first + d + n] - a["plan_q"]) ** 2))

    rec = rr.RecordingStream("vegam_ursim_ur5e", recording_id=f"ursim-{name}")
    rec.save(f"{folder}/{name}.rrd")
    rec.send_recording_name(f"UR5e in URSim: {name}")

    def log(path, times, values, label=None, color=None, width=1.5):
        if label:
            rec.log(
                path,
                rr.SeriesLines(names=label, colors=[color] if isinstance(color, tuple) else color, widths=width),
                static=True,
            )
        rec.send_columns(path, [rr.TimeColumn("robot_time", duration=times)], rr.Scalars.columns(scalars=values))

    sent = a["plan_t"]
    accel = np.gradient(a["actual_qd"], 0.002, axis=0)
    shifted = slice(first + delay, first + delay + n)
    for j, joint in enumerate(JOINTS):
        key = f"J{j + 1}"
        for group, plan, signals in (
            ("position", "q", [("target_q", "RTDE target"), ("actual_q", "RTDE actual")]),
            ("velocity", "qd", [("target_qd", "RTDE target"), ("actual_qd", "RTDE actual")]),
            ("acceleration", "qdd", [("target_qdd", "RTDE target")]),
            (
                "torque",
                "tau",
                [("target_moment", "RTDE target"), ("actual_current_as_torque", "RTDE actual (from current)")],
            ),
        ):
            for (field, label), color, width in zip(signals, (ORANGE, AQUA), (3.5, 1.5), strict=False):
                log(f"{group}/{key}/{field}", t, a[field][:, j], label, color, width)
            log(f"{group}/{key}/plan", sent, a[f"plan_{plan}"][:, j], "vegam plan", BLUE)
        log(f"acceleration/{key}/derived", t, accel[:, j], "derived from actual velocity", AQUA)
        log(
            f"torque/{key}/plan_without_motor",
            sent,
            (a["plan_tau"] - ROTOR * a["plan_qdd"])[:, j],
            "vegam plan without motor inertia",
            YELLOW,
        )
        for sign, side in ((1, "upper"), (-1, "lower")):
            log(f"torque/{key}/limit_{side}", t[[0, -1]], np.full(2, sign * LIMIT[j]), "plan limit", GRAY, 1)
        error = (a["actual_q"][shifted] - a["plan_q"])[:, j] * 1e3
        log(f"tracking_error/{key}", sent, error, joint, SIX[j])

    for field in a.files:
        if field.startswith("plan_") or field in PLOTTED or field in ("timestamp", "host_time"):
            continue
        values = a[field]
        if values.ndim == 1:
            log(f"rtde/{field}", t, values)
        else:
            joint_wise = (
                "TCP" not in field and "tcp" not in field and "wrench" not in field and field != "payload_inertia"
            )
            names = VECTORS["J" if joint_wise and values.shape[1] == 6 else "TCP" if values.shape[1] == 6 else "xyz"]
            log(f"rtde/{field}", t, values, list(names), list(SIX[: len(names)]))
    wall = np.diff(a["host_time"], prepend=a["host_time"][0]) * 1e3
    log("timing/wall_ms_per_step", t, wall, "wall time per 2 ms robot step (ms)", BLUE)
    log("timing/setpoint", t, seq.astype(float), "setpoint used", ORANGE)

    units = {"position": "rad", "velocity": "rad/s", "acceleration": "rad/s²", "torque": "Nm"}
    grids = [
        rrb.Grid(
            *[
                rrb.TimeSeriesView(
                    origin=f"/{g}/J{j + 1}",
                    name=f"{joint}: {g} ({u})",
                    plot_legend=rrb.PlotLegend(rrb.Corner2D.RightTop, visible=j == 5),
                )
                for j, joint in enumerate(JOINTS)
            ],
            grid_columns=3,
            name=g.capitalize(),
        )
        for g, u in units.items()
    ]
    other = rrb.Vertical(
        rrb.TimeSeriesView(
            origin="/tracking_error", name=f"Position error without the {delay * 2} ms servo delay (mrad)"
        ),
        rrb.TimeSeriesView(
            origin="/timing", contents="/timing/wall_ms_per_step", name="Wall time per 2 ms robot step (ms)"
        ),
        rrb.TimeSeriesView(origin="/rtde", contents="/rtde/actual_current", name="Motor current (A)"),
        name="Tracking, timing, current",
    )
    rec.send_blueprint(rrb.Blueprint(rrb.Tabs(grids[3], *grids[:3], other, active_tab=0), collapse_panels=True))
    rec.flush()
    torque, plan = a["target_moment"][shifted], a["plan_tau"]
    rms = lambda x: np.sqrt(np.mean(x**2, axis=0)).round(2).tolist()
    print(
        f"{name}: wrote {folder}/{name}.rrd, delay {delay * 2} ms, largest position error after it "
        f"{np.abs(a['actual_q'][shifted] - a['plan_q']).max() * 1e3:.2f} mrad\n"
        f"  peak torque / plan limit: plan {np.max(np.abs(plan) / LIMIT):.3f}, "
        f"simulator {np.max(np.abs(torque) / LIMIT):.3f}\n"
        f"  simulator torque minus plan, rms per joint (Nm): {rms(torque - plan)}, "
        f"without motor inertia in the plan: {rms(torque - plan + ROTOR * a['plan_qdd'])}"
    )


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "runs"
    for motion in ("very-short", "short", "medium", "long"):
        convert(motion, folder)
