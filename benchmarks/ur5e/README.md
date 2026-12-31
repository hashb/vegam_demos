# UR5e trajectory scaling

**vegam had the lowest median compute time for both constant-acceleration and
cubic-spline output** in this run of `vegam v0.0.7`, recorded in a 14-core Linux VM
on Apple silicon. Each library
solved the same three blended UR5e moves using its own default joint-limit
constraints and default auto-proposed grid, returning joint positions every 2 ms.
`vegam (TOPPRA3)` adds a ±200 rad/s³ joint jerk limit with quintic-spline output
and continuous limit enforcement. `vegam (zuegig)` has the same three limits and
passes through 18 of the 41 waypoints, but chooses the motion between them. It took
1.323 ms, about twice as long as TOPPRA3, and its motions were 13–19% shorter.

## Constant acceleration

![Constant acceleration compute time, motion duration and phase timings](results/apple-silicon/constant.png)

Each row summarizes 300 trials (100 repeats × 3 moves). Compute times are in
milliseconds.

| Library | Median grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) | Limit violations |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| vegam (TOPPRA) | 182 | 0.046 | 0.110 | 0.003 | 0.017 | **0.176** | 1.243 | 0 |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 178 | 0.070 | 0.152 | 0.004 | 0.042 | 0.270 | 1.236 | 5 acceleration |
| TOPPRA C++ | 178 | 0.187 | 0.171 | 0.004 | 0.061 | 0.423 | 1.236 | 5 acceleration |
| TOPPRA Python | 159 | 1.586 | 1.393 | 0.094 | 0.514 | 3.645 | 1.236 | 5 acceleration |
| vegam (TOPPRA3, quintic) | 75 | 0.033 | 0.568 | 0.002 | 0.016 | **0.621** | 1.572 | 0 |
| vegam (zuegig) | 18 waypoints | 0.150 | 1.157 | 0.001 | 0.014 | **1.323** | 1.338 | 0 |

## Cubic spline

![Cubic spline compute time, motion duration and phase timings](results/apple-silicon/cubic.png)

| Library | Median grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) | Limit violations |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| vegam (TOPPRA) | 182 | 0.039 | 0.103 | 0.012 | 0.013 | **0.167** | 1.243 | 6 velocity, 54 acceleration |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 178 | 0.068 | 0.149 | 0.026 | 0.038 | 0.282 | 1.236 | 2 velocity, 41 acceleration |
| TOPPRA C++ | 178 | 0.179 | 0.165 | 3.491 | 0.061 | 3.896 | 1.236 | 2 velocity, 41 acceleration |
| TOPPRA Python | 159 | 1.485 | 1.336 | 0.193 | 0.025 | 3.043 | 1.236 | 3 velocity, 48 acceleration |
| vegam (TOPPRA3, quintic) | 75 | 0.033 | 0.568 | 0.002 | 0.016 | **0.621** | 1.572 | 0 |
| vegam (zuegig) | 18 waypoints | 0.150 | 1.157 | 0.001 | 0.014 | **1.323** | 1.338 | 0 |

The largest difference on cubic output comes from constructing the spline:
baseline TOPPRA C++ took **3.491 ms** vs **0.026 ms** for the patched build and
**0.012 ms** for vegam. The [patch](https://github.com/hashb/toppra/pull/5)
replaces repeated dense factorizations with one tridiagonal solve across joints
and uses Horner's method for evaluation.

## Reading the results

Bars show measured medians on log axes, with horizontal whiskers spanning the
10th–90th percentiles across repeats and paths. `n` is the median auto-proposed
grid size for each engine across the three moves. zuegig has no grid, so its row
shows the number of waypoints it passed through.

A limit violation is a stretch in which one joint stays more than 0.1% over its
limit. The tables count them over all three moves on samples every 0.1 ms. With
constant acceleration they stay within 0.6% of the limit. The cubic spline goes up
to 22% (vegam), 15% (TOPPRA Python) and 13% (TOPPRA C++) over the acceleration
limit, because it only meets the solved speeds at the grid points. The second-order
engines have no jerk limit, so their jerk is not checked.

[Per-path results](results/apple-silicon/summary.csv) ·
[Pooled results](results/apple-silicon/scaling.csv) · [Limit checks and joint displacement](results/apple-silicon/checks.csv)

## What is timed

Each call starts with the same 41 six-joint waypoints and ends with an array of
joint positions. Compute times use wall-clock milliseconds. All six
configurations run through Python, including both C++ bindings.

| Phase | Included work |
|---|---|
| Preprocessing | Fit the natural cubic input path (for zuegig, filter the waypoints instead), construct default joint-limit constraints, propose default gridpoints (where done at setup), and initialize the solver. |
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

`vegam` lets `vegam.SplineInterpolator(way, bc_type="natural")` auto-select
normalized chord-length knot positions `t`, while TOPPRA Python and TOPPRA C++
use uniform `np.linspace(0, 1, 41)`. Each library uses its own built-in default
joint constraints and default auto-proposed grid (`propose_gridpoints()` /
`proposeGridpoints()` / vegam's default grid). Second-order engines run without
extra limit enforcement; `vegam (TOPPRA3)` uses `vegam.fast_plan_options()`
with continuous limit enforcement and `QuinticSpline` output. `vegam (zuegig)`
calls `vegam.plan_waypoints()` with its default options.

zuegig needs only the waypoints that shape the motion, so the benchmark first drops
those within 0.001 rad of the straight line between their neighbors, in every joint.
This is the rule of Ruckig's `filter_intermediate_positions()`, written in Python in
[`workload.py`](workload.py), and its 0.12 ms count as preprocessing. 18 waypoints
remain on each move, and the motion stays within 0.01 rad of the path that the other
engines follow (`path_deviation_rad` in the limit checks). Without the filter, zuegig
took 3.060 ms for motions up to 1.5% longer. A larger threshold shortens the motion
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
