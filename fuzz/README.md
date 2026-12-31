# vegam TOPP fuzzing suite

An issue-driven, large-scale fuzzing suite and interactive visualization dashboard for [vegam](https://github.com/hashb/vegam).

Open the [interactive dashboard](https://demos.vegam.fyi/fuzz/) (or serve the repository root and visit `/fuzz/`) to explore pass rates, peak kinematic limit ratios, the same cases planned only by TOPPRA3 or zuegig, solve latency scaling, live WebAssembly specimen replay, and the 12-repository issue coverage matrix.

## Audited repositories (12 repos · 77 verified issues)

- `hungpham2511/toppra` — LP precision, micro motions, dense knots, acceleration breaches, jerk requests, boundary accelerations, knot lookups
- `moveit/moveit2` — TOTG/TOPP-RA accel breaches, scaling factors, Ruckig smoothing, controller-tick realizability
- `moveit/moveit1` — sparse-path glitches, static segments, return-to-start failures, tiny scaling hangs, 360-pt sweeps
- `tesseract-robotics/tesseract_planning` — 180° hairpin reversals, per-state scaling, short triangular profiles, redundant TCP path adherence
- `pantor/ruckig` — critical `a²/j == v` boundary, extreme jerk >1e5, limit monotonicity, inverse position lookup
- `RobotLocomotion/drake` — dense C² splines, GCS stationary segments, path-varying Cartesian limits
- `ArrebolBlack/franka-control` — FR3 7-DOF 1 kHz / 1 ms cycle quantization and torque-rate envelope
- `haosulab/MPlib` — jagged RRT-Connect paths, desired-duration (SD) TOPP, structured failure diagnostics
- `sea-bass/pyroboplan` — TOPP-RA baseline and cubic spline boundary conditions
- `dimensionalOS/dimos` — strict input/DOF validation contracts
- `RoboTwin-Platform/RoboTwin` — 14-DOF bimanual trajectories with step-like gripper channels
- `open-planning/roboplan` — spline overshoot, noisy action chunks, tight position bounds, wrist-singularity IK jumps

## 10-invariant oracle (`fuzz/oracle.py`)

Every non-rejection case is checked for:
1. Finite outputs and valid duration (handling `stationary=True` paths with `T=0`).
2. Exact boundary positions at `t=0` and `t=T` (`<= 1e-7`).
3. Rest-to-rest boundary velocities (`<= 1e-4`).
4. Zero start/end acceleration on `TOPPRA3` with `zero_end_acceleration=True`.
5. Dense kinematic limits (velocity, acceleration, and jerk for `TOPPRA3`) on merged uniform + knot times (`<= 1.005`).
6. Controller-tick finite-difference realizability (`sample_at_cycle` when `cycle_time > 0`).
7. Exact analytical Cartesian tool limits (UR5-like 6-DOF & FR3-like 7-DOF, plus joint-path adherence) and exact analytical 2/3-DOF rigid-body `JointTorque` / `JointTorqueRate` limits.
8. Joint position bounds on bounded `BlendedPath` and `smooth_path`.
9. Monotonic knot times, monotonic `s(t)`, and `time_at_path_position` round-trip accuracy.
10. Exact `cycle_time` quantization and target-duration (`duration > 0`) accuracy.

## Recorded results (vegam v0.0.7)

Recorded in a 14-core Linux VM on Apple silicon. No run had a solver failure or an exception,
so every failure is a check that failed after the solver returned OK.

| Suite | Planner | Options | Families | Pass rate | Failures | Median solve (ms) |
|---|---|---|---:|---:|---:|---:|
| Python 9.3K | mixed | fast | 18 | 99.78% | 20 | 0.80 |
| Python 9.3K | mixed | strict | 18 | 99.96% | 4 | 2.29 |
| C++ 1M | mixed | fast | 20 | 99.86% | 1,431 | 1.04 |
| C++ 1M | mixed | strict | 20 | 99.95% | 511 | 2.53 |
| C++ 1M | TOPPRA3 | fast | 16 | 99.74% | 2,561 | 1.03 |
| C++ 1M | TOPPRA3 | strict | 16 | 99.90% | 964 | 2.84 |
| C++ 1M | zuegig | – | 14 | 98.36% | 16,373 | 0.67 |

"Mixed" draws TOPPRA or TOPPRA3 at random for each case, plus the families made for zuegig and
for 6-joint Cartesian paths in the C++ suite. The TOPPRA3 and zuegig runs plan every family they
can with one planner, on the same seeds. zuegig gets only the waypoints and the joint limits, so
its solve times and durations are for a different problem than TOPPRA3's.

Almost all failures come from the path-varying limits family, mostly from drops over only
0.1–5% of the path. The TOPPRA and TOPPRA3 grid can miss part of such a drop. zuegig reads a
limit function at nine positions per waypoint segment, and misses it completely if the drop
falls in between. That happens in more than half of these narrow drops. Limits given as points
(`{s, v}` in JavaScript) are not sampled and do not have this gap.

## Run locally

### Extended 1,000,000-case native C++17 suite (`vegam/tests/fuzz/`)

```sh
make fuzz-1m         # Build vegam_fuzz_1m, run 1,000,000 cases + plots into build/fuzz/extended-1m/
make fuzz-1m-quick   # Run 10,000 cases + plots into build/fuzz/1m-quick/
make fuzz-1m-plots   # Redraw PNG plots from fuzz/results/extended-1m/summary.json
```

Add `--planner toppra3` or `--planner zuegig` to plan every family that fits with one planner.
To publish updated 1M results to `fuzz/results/extended-1m[-toppra3|-zuegig][-strict]/`:

```sh
bash scripts/fuzz.sh 1m --publish
bash scripts/fuzz.sh 1m --planner toppra3 --publish
bash scripts/fuzz.sh 1m --planner zuegig --publish
```

Use the same option to look at one case of such a run:

```sh
bash scripts/fuzz.sh case 'path_varying_limits#11' --planner zuegig
```

### Standard 9,270-case Python suite (`fuzz/run_fuzz.py`)

```sh
make fuzz         # Run 9,270 cases + plots into build/fuzz/results/
make fuzz-quick   # Run 773 cases + plots into build/fuzz/quick/
make fuzz-plots   # Redraw PNG plots from fuzz/results/summary.json
```

Raw per-trial logs (`fuzz/**/trials.jsonl`, `fuzz/**/failures.jsonl`, `fuzz/**/raw_summary.json`) are gitignored; `summary.json`, `summary.csv`, `specimens.json`, `overview.png`, and `issues_matrix.png` are committed for every dataset.

## Tests

```sh
node tests/fuzz-smoke.mjs
```
