# UR5e trajectory scaling

**vegam had the lowest median compute time for both constant-acceleration and
cubic-spline output** in this run of `vegam v0.0.7`, recorded in a 14-core Linux VM
on Apple silicon. Each library
solved the same three blended UR5e moves on the same 75 grid points, using its own
default joint-limit constraints and returning joint positions every 2 ms. The four
second-order engines find the same motion, so only their compute times differ.
`vegam (TOPPRA3)` adds a ±200 rad/s³ joint jerk limit with quintic-spline output
and continuous limit enforcement. `vegam (zuegig)` has the same three limits and
passes through 18 of the 41 waypoints, but chooses the motion between them. It took
1.314 ms, about a third longer than TOPPRA3, and its motions were 8–13% shorter.

## Constant acceleration

![Constant acceleration compute time, motion duration and phase timings](results/apple-silicon/constant.png)

Each row summarizes 300 trials (100 repeats × 3 moves). Compute times are in
milliseconds.

| Library | Grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) | Limit violations |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| vegam (TOPPRA) | 75 | 0.031 | 0.024 | 0.002 | 0.013 | **0.072** | 1.248 | 12 acceleration |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 75 | 0.026 | 0.059 | 0.002 | 0.033 | 0.120 | 1.248 | 12 acceleration |
| TOPPRA C++ | 75 | 0.101 | 0.064 | 0.002 | 0.050 | 0.218 | 1.248 | 12 acceleration |
| TOPPRA Python | 75 | 0.391 | 0.617 | 0.045 | 0.467 | 1.532 | 1.248 | 12 acceleration |
| vegam (TOPPRA3, quintic) | 75 | 0.031 | 0.944 | 0.002 | 0.015 | **0.992** | 1.451 | 0 |
| vegam (zuegig) | 18 waypoints | 0.146 | 1.153 | 0.000 | 0.013 | **1.314** | 1.338 | 0 |

## Cubic spline

![Cubic spline compute time, motion duration and phase timings](results/apple-silicon/cubic.png)

| Library | Grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) | Limit violations |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| vegam (TOPPRA) | 75 | 0.030 | 0.025 | 0.008 | 0.010 | **0.072** | 1.248 | 4 velocity, 48 acceleration |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 75 | 0.025 | 0.059 | 0.011 | 0.029 | 0.124 | 1.248 | 4 velocity, 48 acceleration |
| TOPPRA C++ | 75 | 0.099 | 0.064 | 0.303 | 0.047 | 0.513 | 1.248 | 4 velocity, 48 acceleration |
| TOPPRA Python | 75 | 0.383 | 0.610 | 0.130 | 0.021 | 1.148 | 1.248 | 4 velocity, 48 acceleration |
| vegam (TOPPRA3, quintic) | 75 | 0.031 | 0.944 | 0.002 | 0.015 | **0.992** | 1.451 | 0 |
| vegam (zuegig) | 18 waypoints | 0.146 | 1.153 | 0.000 | 0.013 | **1.314** | 1.338 | 0 |

The largest difference on cubic output comes from constructing the spline:
baseline TOPPRA C++ took **0.303 ms** vs **0.011 ms** for the patched build and
**0.008 ms** for vegam. The [patch](https://github.com/hashb/toppra/pull/5)
replaces repeated dense factorizations with one tridiagonal solve across joints
and uses Horner's method for evaluation.

## Reading the results

Bars show measured medians on log axes, with horizontal whiskers spanning the
10th–90th percentiles across repeats and paths. `n` is the number of
grid points, 75 for every engine and move. zuegig has no grid, so its row shows the
number of waypoints it passed through.

A limit violation is a stretch in which one joint stays more than 0.1% over its
limit. The tables count them over all three moves on samples every 0.1 ms. With
constant acceleration the second-order engines go up to 10% over the acceleration
limit, and with the cubic spline up to 17%, because they only check the limits at the
grid points. All four have the same violations. They have no jerk limit, so their jerk
is not checked. TOPPRA3 checks between the grid points and stays within its limits.

[Per-path results](results/apple-silicon/summary.csv) ·
[Pooled results](results/apple-silicon/scaling.csv) · [Limit checks](results/apple-silicon/checks.csv)

## What is timed

Each call starts with the same 41 six-joint waypoints and ends with an array of
joint positions. Compute times use wall-clock milliseconds. All six
configurations run through Python, including both C++ bindings.

| Phase | Included work |
|---|---|
| Preprocessing | Fit the natural cubic input path (for zuegig, filter the waypoints instead), construct default joint-limit constraints, and initialize the solver with its grid. |
| Solving | Compute the rest-to-rest speed profile, or the whole motion for zuegig (`parameterization_ms`). |
| Construction | Fit the cubic spline or construct the constant-acceleration / quintic-spline trajectory (`construction_ms`). |
| Sampling | Create one time array and evaluate **positions only** in one batch every 2 ms from zero. Include the exact endpoint once, even when the last interval is shorter. |

The CSV also retains `solving_ms` for the combined solve and construction time.
`compute_ms` spans all four phases. `duration_s` is the time the robot would
take to execute the move. Solver setup deferred by a library until its solve
call counts toward solving. Compare totals when that distinction matters.

Each engine has a persistent worker so the two C++ modules can share a name.
The runner executes one call at a time and shuffles the four second-order
libraries each round with seed 891. Imports, worker communication, waypoint
generation, validation and plotting are outside the timer. For each path,
output and engine there are three warm-ups and 100 timed calls. Phase medians
are computed independently, so only individual trial times add up exactly.

## Paths and limits

[Short, Cross and Reach](workload.py) differ in shoulder sweep, reach and wrist
rotation. Each is a single continuous solve with constant joint limits of
±π rad/s velocity and ±15 rad/s² acceleration (plus ±200 rad/s³ jerk for
`vegam (TOPPRA3)` and `vegam (zuegig)`). The first and last 20% of the waypoints move the tool 12 cm
vertically at fixed orientation, smoothly blended into the transfer.

Every path goes through the same 41 waypoints at uniform knots, `np.linspace(0, 1, 41)`,
and each library uses its built-in default joint constraints. The second-order engines
solve on `np.linspace(0, 1, 75)` without extra limit enforcement. The runner checks
that each engine has 75 grid points and that the four durations agree.

`vegam (TOPPRA3)` uses `vegam.fast_plan_options()` with continuous limit enforcement
and `QuinticSpline` output. It adds grid points at both ends and at the knots, so it
starts from 39 points and solves on 75. This is slower than its own choice of 64 to 68
points, which takes about 0.6 ms for the same durations to within 0.1%.
`vegam (zuegig)` calls `vegam.plan_waypoints()` with its default options.

zuegig needs only the waypoints that shape the motion, so the benchmark first drops
those within 0.001 rad of the straight line between their neighbors, in every joint.
This is the rule of Ruckig's `filter_intermediate_positions()`, written in Python in
[`workload.py`](workload.py), and its 0.12 ms count as preprocessing. 18 waypoints
remain on each move, and the motion stays within 0.01 rad of the path that the other
engines follow (`path_deviation_rad` in the limit checks). Without the filter, zuegig
took about 3 ms for motions up to 1.5% longer. With 75 waypoints sampled from the path
it took about 6 ms for motions 3–5% longer, because it has to pass through each one. A larger threshold shortens the motion
further but lets it leave the path: at 0.1 rad, 4 waypoints remain and it strays by
up to 0.5 rad.

## Reproduce

From the demos repository root, with the [prerequisites](../#reproduce) installed, run

```sh
make bench-ur5e
```

The [build script](../../scripts/bench.sh) pins vegam at `v0.0.7` (`ff7ceb8`) and
builds both C++ variants in isolation. The published run used clang 21. The baseline uses the
[trajectory bindings](https://github.com/hashb/toppra/pull/4) at `7a7bbca`.
[TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) at `125d6fc`
adds the spline changes on top of those bindings.

To customize a run after setup, pass options to the Python runner directly:

```sh
build/bench/env/bin/python benchmarks/ur5e/run.py \
  --stock build/bench/stock --optimized build/bench/patched \
  --outputs cubic --reps 1 --warmups 0
```
