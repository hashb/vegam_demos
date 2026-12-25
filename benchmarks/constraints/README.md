# Planning time by constraint and path length

How much time does each built-in constraint add to `vegam::plan()`, and how does
that change with the length of the path? This benchmark adds all 11 constraints
one by one on a UR5e with a 5 kg payload, with limit enforcement on and off, and
compares two versions of vegam:

- **main** at [`f110d38`](https://github.com/hashb/vegam/commit/f110d38)
- **PR 58** at [`a5ec91b`](https://github.com/hashb/vegam/pull/58), which speeds up
  the third-order and tool constraints

With all 11 constraints and enforcement on, PR 58 plans the slowest paths **2.1 to 3.9 times
faster** than main:

| Path | Main, enforcement on (ms) | PR 58, on (ms) | Main, off (ms) | PR 58, off (ms) |
|---|---:|---:|---:|---:|
| Very short | 19.0 | **9.1** | 5.0 | 5.8 |
| Short | 22.2 | **5.7** | 5.9 | 5.4 |
| Medium | 40.1 | **13.3** | 12.3 | 8.4 |
| Long | 129.6 | **43.6** | 68.6 | 33.9 |

With enforcement off, PR 58 is slower than main on the very short path once joint jerk is
included, and on the short path with some of the constraint sets.

Each plot shows the slowest of four random paths, with its joint positions at the bottom.

## Very short path

![Planning time and joint positions of the very short path](results/very-short.png)

## Short path

![Planning time and joint positions of the short path](results/short.png)

## Medium path

![Planning time and joint positions of the medium path](results/medium.png)

## Long path

![Planning time and joint positions of the long path](results/long.png)

[Results of all 16 paths](results/summary.csv) · [Plotted paths](results/paths.csv)

## Reading the results

- **Adding a constraint can make planning faster.** With PR 58, adding joint jerk on the
  medium path lowers the time from 6.8 to 4.6 ms and the calls of the robot model
  from 7,539 to 1,192. Joint jerk switches `plan()` from TOPPRA to TOPPRA3, which
  evaluates the model less often.
- **With enforcement off, motions can exceed their limits** between grid points.
  The worst motion of main reaches 1.68 times a limit and that of PR 58 1.23 times. With
  enforcement on, no motion of either exceeds a limit by more than 0.06%.
- Both versions find nearly the same motions. With enforcement on, the durations differ
  by less than 0.5%.

## Paths and limits

| Length | Waypoints | Largest joint move between waypoints |
|---|---:|---:|
| Very short | 2 | 0.1 rad |
| Short | 3 | 0.5 rad |
| Medium | 10 | 0.5 rad |
| Long | 40 | 0.5 rad |

The paths are cubic splines through random waypoints (seed 1). Three of the four paths
of each length have natural ends and the fourth has clamped ends. Paths on which the robot
cannot hold the payload within the torque limits are replaced. The slowest path is the
one with the largest total planning time over all cases and both versions.

| Constraint | Limit |
|---|---|
| Joint velocity | π rad/s |
| Joint acceleration | 15 rad/s² |
| Joint torque | 60% of the rated torque (90 Nm, wrists 16.8 Nm) |
| Joint jerk | 150 rad/s³ |
| Joint torque rate | 3× the rated torque per second (450 Nm/s, wrists 84 Nm/s) |
| Tool velocity, acceleration, jerk (norm) | 1 m/s, 5 m/s², 50 m/s³ |
| Tool velocity, acceleration, jerk (per axis) | 80% of the norm limits |

Torques come from the [inverse dynamics](../../ext/robot_model.hpp) of the demos and
the tool motion from a [closed-form recursion](ur5e_model.hpp), both plain C++. A slower
robot model would raise the times of the torque and tool constraints.

The torques include the inertia of the motors, which a URDF leaves out: 1.92 kg m² at
joints 1 to 3 and 0.21 kg m² at the wrists. They do not include friction. The recorded results
above are from before the motors were added.

## What is timed

The timer covers one call to `plan()` with `fastPlanOptions()`, including the choice of the
grid. Building the path and the constraints is outside. "Enforcement off" also turns off
the refinement of the grid. The [runner](run.py) keeps one process per version and times each
case in both, one right after the other in alternating order, after one warm-up. The plots
show the fastest of nine plans, which is the least affected by other load on the machine.
The CSV also has the medians, the calls of the robot model per plan and the worst ratio
to a limit at 20,001 instants of the motion.

The recorded run used one core of a cloud server with an Intel Xeon at 2.1 GHz, Ubuntu 24.04,
GCC 13.3, Eigen 3.4.0 and Release builds. Its times cannot be compared with those of the
other benchmarks, which were recorded on an Apple M4 Max.

## Stepped limits option

Pass `--stepped` (or `STEPPED=1`) to scale every limit except `JointTorque` to 30% on the
first and last thirds of each path (`[0, 1/3)` and `[2/3, 1]`) and 100% on the middle third
(`[1/3, 2/3)`). `JointTorque` stays constant so the same 16 UR5e paths remain feasible.
`--stepped` is supported by `constraint_scaling`, [run.py](run.py),
[constraint_plots.py](constraint_plots.py), and `scripts/bench.sh constraints`.

## Reproduce

From the demos repository root, with the [prerequisites](../#reproduce) installed, run

```sh
make bench-constraints
```

This builds both versions and writes the CSVs and plots to `build/bench/results/constraints/`
in about five minutes. TOPPRA is not needed. Run `make bench-constraints-stepped` (or
`make bench-constraints STEPPED=1`) to run the stepped-limits variant into
`build/bench/results/constraints-stepped/`. Add `PUBLISH=1` to replace the recorded results in
this folder (or `results/stepped/` when `STEPPED=1`), and override `BEFORE_REV`/`AFTER_REV` (or
change `before_rev` and `after_rev` in the [build script](../../scripts/bench.sh) and the labels
in [constraint_plots.py](constraint_plots.py)) to compare other versions. `make bench-plots`
redraws the plots from the CSVs.
