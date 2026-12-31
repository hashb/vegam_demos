# UR5e trajectory scaling

**vegam had the lowest median compute time** in this run of `vegam v0.0.7`, recorded in
a 14-core Linux VM on Apple silicon. Every engine went through the same 18 waypoints on
each of three blended UR5e moves, with its own default joint-limit constraints, and
returned joint positions every 2 ms. `vegam (TOPPRA3)` adds a ±200 rad/s³ joint jerk
limit with quintic-spline output and continuous limit enforcement. `vegam (zuegig)` has
the same three limits but chooses the motion between the waypoints. It took 1.188 ms,
2.3 times as long as TOPPRA3, and its motions were 8–13% shorter.

## Results

![Constant acceleration compute time, motion duration and phase timings](results/apple-silicon/constant.png)

Each row summarizes 300 trials (100 repeats × 3 moves). Compute times are in
milliseconds.

| Library | Median grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) | Limit violations |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| vegam (TOPPRA) | 195 | 0.029 | 0.075 | 0.002 | 0.013 | **0.119** | 1.234 | 0 |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 166 | 0.043 | 0.130 | 0.003 | 0.035 | 0.208 | 1.235 | 3 acceleration |
| TOPPRA C++ | 166 | 0.084 | 0.142 | 0.003 | 0.053 | 0.282 | 1.235 | 3 acceleration |
| TOPPRA Python | 157 | 1.451 | 1.322 | 0.088 | 0.492 | 3.365 | 1.235 | 3 acceleration |
| vegam (TOPPRA3) | 62 | 0.028 | 0.471 | 0.002 | 0.014 | **0.515** | 1.456 | 0 |
| vegam (zuegig) | – | 0.023 | 1.151 | 0.000 | 0.013 | **1.188** | 1.338 | 0 |

The [patched build](https://github.com/hashb/toppra/pull/5) replaces repeated dense
factorizations in the spline fit with one tridiagonal solve across joints and uses
Horner's method for evaluation.

## Reading the results

Bars show measured medians on log axes, with horizontal whiskers spanning the
10th–90th percentiles across repeats and paths. `n` is the median auto-proposed
grid size for each engine across the three moves. zuegig has no grid.

A limit violation is a stretch in which one joint stays more than 0.1% over its
limit. The tables count them over all three moves on samples every 0.1 ms. They
stay within 0.7% of the limit. The second-order engines have no jerk limit, so their
jerk is not checked. `displacement_rad` in the limit checks adds up how far all six
joints move: 15 rad over the three moves, within 0.3% for every engine.

[Per-path results](results/apple-silicon/summary.csv) ·
[Pooled results](results/apple-silicon/scaling.csv) · [Limit checks and joint displacement](results/apple-silicon/checks.csv)

## What is timed

Each call starts with the same 18 six-joint waypoints and ends with an array of
joint positions. Compute times use wall-clock milliseconds. All six
configurations run through Python, including both C++ bindings.

| Phase | Included work |
|---|---|
| Preprocessing | Fit the natural cubic input path (not for zuegig), construct default joint-limit constraints, propose default gridpoints (where done at setup), and initialize the solver. |
| Solving | Compute the rest-to-rest speed profile, or the whole motion for zuegig (`parameterization_ms`). |
| Construction | Construct the constant-acceleration or quintic-spline trajectory (`construction_ms`). |
| Sampling | Create one time array and evaluate **positions only** in one batch every 2 ms from zero. Include the exact endpoint once, even when the last interval is shorter. |

The CSV also retains `solving_ms` for the combined solve and construction time.
`compute_ms` spans all four phases. `duration_s` is the time the robot would
take to execute the move. Solver setup deferred by a library until its solve
call counts toward solving. Compare totals when that distinction matters.

Each engine has a persistent worker so the two C++ modules can share a name.
The runner executes one call at a time and shuffles the four second-order
libraries each round with seed 891. Imports, worker communication, waypoint
generation, validation and plotting are outside the timer. For each path
and engine there are three warm-ups and 100 timed calls. Phase medians
are computed independently, so only individual trial times add up exactly.

## Paths and limits

[Short, Cross and Reach](workload.py) differ in shoulder sweep, reach and wrist
rotation. Each is a single continuous solve with constant joint limits of
±π rad/s velocity and ±15 rad/s² acceleration (plus ±200 rad/s³ jerk for
`vegam (TOPPRA3)` and `vegam (zuegig)`). The first and last 20% of the waypoints move the tool 12 cm
vertically at fixed orientation, smoothly blended into the transfer.

Each move is defined by 41 waypoints. zuegig passes through every waypoint it gets, so the
benchmark first drops those that do not shape the motion: the ones within 0.001 rad of
the straight line between their neighbors, in every joint. This is the rule of Ruckig's
`filter_intermediate_positions()`, written in Python in [`workload.py`](workload.py). It
runs before the timer starts and keeps 18 waypoints on each move. Every engine gets
these 18.

The TOPPRA engines fit a natural cubic spline through them at their original positions in
`np.linspace(0, 1, 41)`, so all time the same path. It stays within 0.004 rad of the path
through all 41 waypoints, and the motion of zuegig within 0.01 rad (`path_deviation_rad`
in the limit checks). With all 41 waypoints, zuegig took about 3 ms.

Each library uses its own built-in default joint constraints and default auto-proposed
grid (`propose_gridpoints()` / `proposeGridpoints()` / vegam's default grid).
Second-order engines run without extra limit enforcement; `vegam (TOPPRA3)` uses
`vegam.fast_plan_options()` with continuous limit enforcement and `QuinticSpline`
output. `vegam (zuegig)` calls `vegam.plan_waypoints()` with its default options.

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
  --outputs constant --reps 1 --warmups 0
```
