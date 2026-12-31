"""Benchmark continuous UR5e trajectories through 2 ms joint position samples."""

# Set thread limits before importing the numerical libraries.
# ruff: noqa: E402
import argparse
import multiprocessing
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter_ns

for variable in ("OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np
import toppra
from report import STYLES, summarize, write_csv
from workload import (
    ACCELERATION,
    CASES,
    FILTER,
    GRID,
    JERK,
    KNOTS,
    POINTS,
    TOPPRA3_GRID,
    VELOCITY,
    filter_waypoints,
    sample_times,
    waypoints,
)

import vegam
import vegam.compat.toppra as compat

SECOND_ORDER_ENGINES = ("vegam", "toppra_python", "toppra_cpp", "toppra_cpp_optimized")
ENGINES = tuple(STYLES)
OUTPUTS = {"cubic": "ParametrizeSpline", "constant": "ParametrizeConstAccel"}
# Jerk-limited engines have one kind of output each. zuegig takes the waypoints themselves.
THIRD_ORDER_ENGINES = {"quintic": "vegam_toppra3", "waypoints": "vegam_zuegig"}
PATHS = {case: waypoints(case) for case in CASES}
VLIM = np.full(6, VELOCITY)
ALIM = np.full(6, ACCELERATION)
JLIM = np.full(6, JERK)
CHECK_STEP = 1e-4  # seconds, finer than the 2 ms output to find short violations


def load_cpp(directory):
    # Each build exports the same pybind11 module name, so load each in its own process.
    global cpp
    sys.path.insert(0, str(directory))
    import toppra_int as cpp

    if Path(cpp.__file__).resolve().parent != directory:
        raise ImportError(f"Expected {cpp.__name__} in {directory}")
    print("Loaded", cpp.__file__, flush=True)


def prepare(engine, way):
    if engine == "vegam":
        path = vegam.SplineInterpolator(way, KNOTS, bc_type="natural")
        constraints = [
            vegam.constraint.JointVelocity(VLIM),
            vegam.constraint.JointAcceleration(ALIM),
        ]
        options = vegam.PlanOptions(enforcement=vegam.LimitEnforcementOptions(enabled=False))
        options.gridpoints = GRID
        solver = vegam.algorithm.TOPPRA(path, constraints, options)
    elif engine == "vegam_toppra3":
        path = vegam.SplineInterpolator(way, KNOTS, bc_type="natural")
        constraints = [
            vegam.constraint.JointVelocity(VLIM),
            vegam.constraint.JointAcceleration(ALIM),
            vegam.constraint.JointJerk(JLIM),
        ]
        options = vegam.fast_plan_options()
        options.gridpoints = TOPPRA3_GRID
        solver = vegam.algorithm.TOPPRA3(path, constraints, options)
    elif engine == "vegam_zuegig":
        # No path to fit: zuegig chooses the motion between the waypoints that remain.
        path = way[filter_waypoints(way, FILTER)]
        solver = [
            vegam.constraint.JointVelocity(VLIM),
            vegam.constraint.JointAcceleration(ALIM),
            vegam.constraint.JointJerk(JLIM),
        ]
    elif engine == "toppra_python":
        path = toppra.SplineInterpolator(KNOTS, way, bc_type="natural")
        constraints = [
            toppra.constraint.JointVelocityConstraint(VLIM),
            toppra.constraint.JointAccelerationConstraint(ALIM),
        ]
        solver = toppra.algorithm.TOPPRA(constraints, path, gridpoints=GRID, solver_wrapper="seidel")
    else:
        bc = cpp.BoundaryCond("natural")
        path = cpp.PiecewisePolyPath.CubicSpline(way, KNOTS, [bc, bc])
        constraints = [
            cpp.LinearJointVelocity(-VLIM, VLIM),
            cpp.LinearJointAcceleration(-ALIM, ALIM),
        ]
        solver = cpp.TOPPRA(constraints, path)
        solver.setGridpoints(GRID)
    return path, solver


def solve(engine, path, solver):
    if engine == "vegam_zuegig":
        result = vegam.plan_waypoints(path, solver)
        if not result.ok:
            raise RuntimeError(f"{engine} solve failed: {result.data.status} ({result.data.message})")
        return result
    if engine in ("vegam", "vegam_toppra3"):
        data = solver.compute_parameterization()
        if data.status != vegam.ReturnCode.OK:
            raise RuntimeError(f"{engine} solve failed: {data.status} ({data.message})")
        return data
    if engine == "toppra_python":
        speeds = solver.compute_parameterization(0, 0)[1]
        if speeds is None:
            raise RuntimeError("toppra_python solve failed")
        return solver.problem_data.gridpoints, speeds
    if solver.computePathParametrization(0, 0) != cpp.ReturnCode.OK:
        raise RuntimeError(f"{engine} solve failed")
    data = solver.parametrizationData
    return data.gridpoints, data.parametrization  # C++ constructors take squared speeds.


def construct(engine, output, path, solver, solved):
    if engine == "vegam":
        if output == "constant":
            return solved.gridpoints, solver.core.make_parameterizer()
        speeds, _ = solved._toppra_profile()
        return solved.gridpoints, compat.ParametrizeSpline(path, solved.gridpoints, speeds)
    if engine == "vegam_toppra3":
        return solved.gridpoints, solver.core.make_parameterizer()
    if engine == "vegam_zuegig":
        return path, solved.trajectory
    grid, profile = solved
    api = toppra if engine == "toppra_python" else cpp
    return grid, getattr(api, OUTPUTS[output])(path, grid, profile)


def limit_use(trajectory, engine):
    """Peak use of each limit, and how often a joint goes over it.

    One violation is a stretch in which one joint stays more than 0.1% over its limit.
    The second-order engines have no jerk limit, so their jerk is left blank.
    """
    times = np.linspace(0, trajectory.duration, int(np.ceil(trajectory.duration / CHECK_STEP)) + 1)
    result = {}
    for order, (name, limit) in enumerate((("velocity", VLIM), ("acceleration", ALIM), ("jerk", JLIM)), 1):
        if name == "jerk" and engine not in THIRD_ORDER_ENGINES.values():
            result |= {"peak_jerk_ratio": "", "jerk_violations": ""}
            continue
        ratio = np.abs(trajectory(times, order)) / limit
        over = np.pad(ratio > 1.001, ((1, 0), (0, 0)))
        result[f"peak_{name}_ratio"] = float(ratio.max())
        result[f"{name}_violations"] = int(np.sum(over[1:] & ~over[:-1]))
    return result


def path_deviation(trajectory, way):
    """Largest distance, in the worst joint, from the smooth path through all waypoints."""
    path = vegam.SplineInterpolator(way, KNOTS, bc_type="natural")(np.linspace(0, 1, 4001))
    samples = trajectory(np.linspace(0, trajectory.duration, 1001))
    return max(float(np.min(np.max(np.abs(path - q), axis=1))) for q in samples)


def trial(engine, case, output, check=False):
    way = PATHS[case]
    t0 = perf_counter_ns()
    path, solver = prepare(engine, way)
    t1 = perf_counter_ns()
    solved = solve(engine, path, solver)
    t2 = perf_counter_ns()
    grid, trajectory = construct(engine, output, path, solver, solved)
    duration = float(trajectory.duration)
    t3 = perf_counter_ns()
    times = sample_times(duration)
    positions = trajectory(times)
    t4 = perf_counter_ns()

    if check:
        if engine == "vegam_zuegig":
            arrivals = np.asarray(trajectory.waypoint_times)
            if arrivals.shape != (len(path),) or not np.all(np.diff(arrivals) > 0):
                raise ValueError(f"Invalid waypoint times for {engine}")
            np.testing.assert_allclose(trajectory(arrivals), path, atol=1e-7, rtol=0)
        else:
            if len(grid) != POINTS or not np.all(np.diff(grid) > 0):
                raise ValueError(f"Invalid grid for {engine}: {len(grid)} points")
            np.testing.assert_allclose(grid[[0, -1]], path.path_interval, atol=1e-12, rtol=0)
        if engine == "vegam" and solver.options.enforcement.enabled:
            raise ValueError("Unexpected enforcement on second-order vegam")
        if engine == "vegam_toppra3" and not solved.limits_satisfied:
            raise ValueError(f"TOPPRA3 did not satisfy limits on {case}")
        if engine in ("toppra_cpp", "toppra_cpp_optimized") and not trajectory.validate():
            raise ValueError(f"Invalid C++ trajectory for {engine}")
        if positions.shape != (len(times), 6) or not np.isfinite(positions).all():
            raise ValueError(f"Invalid sampled positions for {engine}")
        # zuegig integrates its motion from the start, so it ends a few nanoradians off.
        tolerance = 1e-7 if engine == "vegam_zuegig" else 1e-9
        np.testing.assert_allclose(positions[[0, -1]], way[[0, -1]], atol=tolerance, rtol=0)
        if engine in THIRD_ORDER_ENGINES.values():
            np.testing.assert_allclose(trajectory(np.array([0.0, duration]), 1), 0, atol=1e-6)
            speeds = None
        else:
            if engine == "vegam":
                speeds, _ = solved._toppra_profile()
            elif engine == "toppra_python":
                speeds = solved[1]
            else:
                speeds = np.sqrt(solved[1])
            np.testing.assert_allclose(speeds[[0, -1]], 0, atol=1e-8)
            if not np.isfinite(speeds).all() or not np.all(speeds[1:-1] > 0):
                raise ValueError(f"Unexpected interior stop for {engine}")
        ratios = dict(grid_points=len(grid), duration_s=duration, **limit_use(trajectory, engine))
        ratios["path_deviation_rad"] = path_deviation(trajectory, way) if engine == "vegam_zuegig" else ""
        phases = np.linspace(0, 1, 1001)
        comparison = None
        if engine in ("toppra_cpp", "toppra_cpp_optimized"):
            comparison = (speeds, duration, trajectory(phases * duration), path(phases))
        return comparison, ratios
    return dict(
        case=case,
        engine=engine,
        output=output,
        grid_points=len(grid),
        samples=len(times),
        duration_s=duration,
        preprocessing_ms=(t1 - t0) / 1e6,
        solving_ms=(t3 - t1) / 1e6,
        parameterization_ms=(t2 - t1) / 1e6,
        construction_ms=(t3 - t2) / 1e6,
        postprocessing_ms=(t4 - t3) / 1e6,
        compute_ms=(t4 - t0) / 1e6,
    )


def measure(workers, args):
    def call(engine, *params):
        return workers[engine].submit(trial, engine, *params).result()

    rng = random.Random(891)
    rows, checks = [], []
    for output in filter(OUTPUTS.get, args.outputs):
        for case in CASES:
            comparisons = {}
            for engine in SECOND_ORDER_ENGINES:
                comp, ratios = call(engine, case, output, True)
                comparisons[engine] = comp
                checks.append(dict(case=case, output=output, engine=engine, **ratios))
            for x, y, tol in zip(
                comparisons["toppra_cpp_optimized"],
                comparisons["toppra_cpp"],
                (1e-5, 1e-5, 1e-5, 1e-10),
                strict=True,
            ):
                np.testing.assert_allclose(x, y, atol=tol, rtol=0, err_msg=f"cpp mismatch {(case, output)}")
            # The same path, grid and limits: every second-order engine must find the same motion.
            durations = [row["duration_s"] for row in checks[-len(SECOND_ORDER_ENGINES) :]]
            np.testing.assert_allclose(durations, durations[0], atol=1e-5, rtol=0, err_msg=f"durations {case}")
            jobs = list(SECOND_ORDER_ENGINES)
            for rep in range(-args.warmups, args.reps):
                rng.shuffle(jobs)
                for engine in jobs:
                    row = call(engine, case, output)
                    if rep >= 0:
                        rows.append(dict(repetition=rep, **row))
        print(f"Validated and measured {output}", flush=True)

    for output in filter(THIRD_ORDER_ENGINES.get, args.outputs):
        engine = THIRD_ORDER_ENGINES[output]
        for case in CASES:
            _, ratios = call(engine, case, output, True)
            checks.append(dict(case=case, output=output, engine=engine, **ratios))
            for rep in range(-args.warmups, args.reps):
                row = call(engine, case, output)
                if rep >= 0:
                    rows.append(dict(repetition=rep, **row))
        print(f"Validated and measured {output} ({engine})", flush=True)
    return rows, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    outputs = [*OUTPUTS, *THIRD_ORDER_ENGINES]
    parser.add_argument("--outputs", nargs="+", choices=outputs, default=outputs)
    parser.add_argument("--reps", type=int, default=100)
    parser.add_argument("--warmups", type=int, default=3)
    parser.add_argument("--stock", type=Path, default=Path("build/stock"))
    parser.add_argument("--optimized", type=Path, default=Path("build/optimized"))
    parser.add_argument("--directory", type=Path, default=Path("build/ur5e"))
    args = parser.parse_args()
    if args.reps < 1 or args.warmups < 0:
        parser.error("Use positive reps and nonnegative warmups")
    if len(set(args.outputs)) != len(args.outputs):
        parser.error("Use distinct outputs")
    if args.stock.resolve() == args.optimized.resolve():
        parser.error("The two C++ builds must be separate")
    with ExitStack() as stack:
        workers = {}
        builds = {"toppra_cpp": args.stock, "toppra_cpp_optimized": args.optimized}
        for engine in ENGINES:
            directory = builds.get(engine)
            pool = ProcessPoolExecutor(
                1,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=load_cpp if directory else None,
                initargs=(directory.resolve(),) if directory else (),
            )
            workers[engine] = stack.enter_context(pool)
        rows, checks = measure(workers, args)
    args.directory.mkdir(parents=True, exist_ok=True)
    write_csv(args.directory / "trials.csv", rows)
    write_csv(args.directory / "checks.csv", checks)
    summarize(args.directory)


if __name__ == "__main__":
    main()
