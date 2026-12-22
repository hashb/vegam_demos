"""How waypoint tolerances affect motion duration and compute cost."""

from argparse import Namespace
from functools import partial

import numpy as np

from study import check_limits, measure, plan_options

DOF = 6
VLIM, ALIM, JLIM = 2.0, 8.0, 80.0
SETS = [(4, 1.5), (8, 1.5), (20, 1.5), (40, 0.3), (300, 0.15)]  # waypoints, amplitude
TOLERANCES = [1e-4, 1e-3, 0.01, 0.05, 0.2, np.inf]
LONG_TOLERANCES = [0.01, 0.05]
DEVIATIONS = [0.05, 0.2]


def line_positions(waypoints):
    return np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(waypoints, axis=0), axis=1))])


def lines(waypoints):
    """The piecewise linear path through the waypoints, parameterized by
    the length along the lines (as BlendedPath)."""
    import vegam as ta

    ss = line_positions(waypoints)
    coefficients = [
        np.vstack([(b - a) / (s1 - s0), a])
        for a, b, s0, s1 in zip(waypoints[:-1], waypoints[1:], ss[:-1], ss[1:], strict=False)
    ]
    return ta.PiecewisePolyPath(coefficients, list(ss))


def options(parser):
    parser.add_argument("--paths", type=int, default=6)
    parser.add_argument("--samples", type=int, default=20001)
    parser.add_argument("--seed", type=int, default=0)


def prepare(wp, kind, value, limits, preset="default"):
    import vegam
    from vegam import algorithm, constraint

    pcs = [
        constraint.JointVelocity(limits[0]),
        constraint.JointAcceleration(limits[1]),
        constraint.JointJerk(limits[2]),
    ]
    if kind == "stop":
        opts = plan_options(vegam, preset)
        return [
            algorithm.TOPPRA3(vegam.BlendedPath(wp[i : i + 2], tolerance=0.01), pcs, options=opts)
            for i in range(len(wp) - 1)
        ]
    if kind == "line":
        # Smooth on the grid TOPPRA3 proposes for the lines, and solve on it.
        path = lines(wp)
        grid = algorithm.TOPPRA3(path, pcs).gridpoints
        opts = plan_options(vegam, preset, gridpoints=grid)
        return [algorithm.TOPPRA3(vegam.smooth_path(path, value, grid), pcs, options=opts)]
    if kind == "blend":
        path = vegam.BlendedPath(wp, tolerance=value)
    else:
        path = vegam.SplineInterpolator(wp, line_positions(wp), bc_type="clamped")
    return [algorithm.TOPPRA3(path, pcs, options=plan_options(vegam, preset))]


def run(args):
    preset = getattr(args, "preset", "default")
    rng = np.random.default_rng(args.seed)
    limits = [np.full(DOF, bound) for bound in (VLIM, ALIM, JLIM)]
    check = partial(check_limits, limits=limits, count=args.samples)
    for count, amplitude in SETS:
        is_long = count >= 300
        tolerances = LONG_TOLERANCES if is_long else TOLERANCES
        n_paths = min(args.paths, 2) if is_long else args.paths
        run_args = (
            Namespace(**{**vars(args), "reps": min(args.reps, 1), "warmups": min(args.warmups, 1)})
            if is_long
            else args
        )
        variants = [("Stop at each", "stop", 0)]
        variants.extend((f"Blend {v:g}" if np.isfinite(v) else "Unbounded blend", "blend", v) for v in tolerances)
        if count < 40:
            variants.extend((f"Deviation {v:g}", "line", v) for v in DEVIATIONS)
        variants.append(("Cubic spline", "spline", 0))
        for key in range(n_paths):
            wp = rng.uniform(-amplitude, amplitude, (count, DOF))
            for method, kind, value in variants:
                yield from measure(
                    run_args, str(count), method, key, partial(prepare, wp, kind, value, limits, preset), check
                )
