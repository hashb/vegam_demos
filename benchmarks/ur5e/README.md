# UR5e trajectory scaling

**vegam had the lowest median compute time for both constant-acceleration and
cubic-spline output** in this Apple M4 Max run (`vegam v0.0.6`). Each library
solved the same three blended UR5e moves using its own default joint-limit
constraints and default auto-proposed grid, returning joint positions every 2 ms.
`vegam (TOPPRA3)` adds a ±200 rad/s³ joint jerk limit with quintic-spline output
and continuous limit enforcement.

## Constant acceleration

![Constant acceleration compute time, motion duration and phase timings](results/m4-max/constant.png)

Each row summarizes 60 trials (20 repeats × 3 moves). Compute times are in
milliseconds.

| Library | Median grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| vegam (TOPPRA) | 182 | 0.038 | 0.097 | 0.003 | 0.015 | **0.154** | 1.243 |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 178 | 0.067 | 0.146 | 0.003 | 0.035 | 0.252 | 1.236 |
| TOPPRA C++ | 178 | 0.190 | 0.170 | 0.003 | 0.059 | 0.423 | 1.236 |
| TOPPRA Python | 159 | 1.294 | 1.086 | 0.075 | 0.380 | 2.925 | 1.236 |
| vegam (TOPPRA3, quintic) | 75 | 0.031 | 1.346 | 0.002 | 0.014 | **1.388** | 1.576 |

## Cubic spline

![Cubic spline compute time, motion duration and phase timings](results/m4-max/cubic.png)

| Library | Median grid `n` | Preprocessing (ms) | Solving (ms) | Construction (ms) | Sampling (ms) | Total (ms) | Duration (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| vegam (TOPPRA) | 182 | 0.036 | 0.096 | 0.012 | 0.011 | **0.154** | 1.243 |
| [TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) | 178 | 0.065 | 0.141 | 0.021 | 0.032 | 0.262 | 1.236 |
| TOPPRA C++ | 178 | 0.183 | 0.167 | 3.412 | 0.060 | 3.832 | 1.236 |
| TOPPRA Python | 159 | 1.230 | 1.064 | 0.162 | 0.017 | 2.484 | 1.236 |
| vegam (TOPPRA3, quintic) | 75 | 0.031 | 1.346 | 0.002 | 0.014 | **1.388** | 1.576 |

The largest difference on cubic output comes from constructing the spline:
baseline TOPPRA C++ took **3.412 ms** vs **0.021 ms** for the patched build and
**0.012 ms** for vegam. The [patch](https://github.com/hashb/toppra/pull/5)
replaces repeated dense factorizations with one tridiagonal solve across joints
and uses Horner's method for evaluation.

## Reading the results

Bars show measured medians on log axes, with horizontal whiskers spanning the
10th–90th percentiles across repeats and paths. `n` is the median auto-proposed
grid size for each engine across the three moves.

[Per-path results](results/m4-max/summary.csv) ·
[Pooled results](results/m4-max/scaling.csv) · [Limit checks](results/m4-max/checks.csv)

## What is timed

Each call starts with the same 41 six-joint waypoints and ends with an array of
joint positions. Compute times use wall-clock milliseconds. All five
configurations run through Python, including both C++ bindings.

| Phase | Included work |
|---|---|
| Preprocessing | Fit the natural cubic input path, construct default joint-limit constraints, propose default gridpoints (where done at setup), and initialize the solver. |
| Solving | Compute the rest-to-rest speed profile (`parameterization_ms`). |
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
output and engine there are three warm-ups and 20 timed calls. Phase medians
are computed independently, so only individual trial times add up exactly.

## Paths and limits

[Short, Cross and Reach](workload.py) differ in shoulder sweep, reach and wrist
rotation. Each is a single continuous solve with constant joint limits of
±π rad/s velocity and ±15 rad/s² acceleration (plus ±200 rad/s³ jerk for
`vegam (TOPPRA3)`). The first and last 20% of the waypoints move the tool 12 cm
vertically at fixed orientation, smoothly blended into the transfer.

`vegam` lets `vegam.SplineInterpolator(way, bc_type="natural")` auto-select
normalized chord-length knot positions `t`, while TOPPRA Python and TOPPRA C++
use uniform `np.linspace(0, 1, 41)`. Each library uses its own built-in default
joint constraints and default auto-proposed grid (`propose_gridpoints()` /
`proposeGridpoints()` / vegam's default grid). Second-order engines run without
extra limit enforcement; `vegam (TOPPRA3)` uses `vegam.fast_plan_options()`
with continuous limit enforcement and `QuinticSpline` output.

## Reproduce

From the demos repository root, with the [prerequisites](../#reproduce) installed, run

```sh
make bench-ur5e
```

The [build script](../../scripts/bench.sh) pins vegam at `v0.0.6` (`1b3a7ec`) and
builds both C++ variants in isolation. The baseline uses the
[trajectory bindings](https://github.com/hashb/toppra/pull/4) at `7a7bbca`.
[TOPPRA C++ (patched)](https://github.com/hashb/toppra/pull/5) at `125d6fc`
adds the spline changes on top of those bindings.

To customize a run after setup, pass options to the Python runner directly:

```sh
build/bench/env/bin/python benchmarks/ur5e/run.py \
  --stock build/bench/stock --optimized build/bench/patched \
  --outputs cubic --reps 1 --warmups 0
```
