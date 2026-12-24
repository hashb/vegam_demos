# Benchmark motions on a simulated UR5e

`bash benchmarks/ursim/run.sh` plans the slowest path of each length from the
[constraint benchmark](../constraints/) with all 11 constraints and enforcement on, runs the motions in
URSim 5.26.3 with `servoj`, and writes one Rerun file per motion to `build/ursim/runs`. It needs Docker,
uv and an earlier `make bench-constraints`. Open a file with
`uvx --from rerun-sdk==0.47.0 rerun build/ursim/runs/medium.rrd`.

- **Commands:** a setpoint goes out over RTDE for every 2 ms controller step (`lookahead_time=0.03`,
  `gain=2000`). The controller echoes the number of each setpoint it used, so skips and repeats are counted.
- **Feedback:** every RTDE packet is kept, with all the fields in `rtde_log.py`.
- **Payload:** 5 kg at the flange, as in the plans.

What the signals mean:

| Name in Rerun | Source |
|---|---|
| `plan` | the planned motion and the torque of the planner's UR5e model |
| `target_*` | RTDE targets: what the controller commands after the `servoj` filter |
| `actual_*` | RTDE actual values. URSim has no physics, so they equal the targets |
| `acceleration/*/derived` | difference of the actual velocity, since RTDE has no actual joint acceleration |
| `torque/*/plan_without_motor` | the plan's torque without motor inertia, as a URDF alone would give |

On Apple silicon the simulator is emulated and takes about 3 ms for each 2 ms step. The motions are right in
robot time (`robot_time` in Rerun), but they do not run in real time.
