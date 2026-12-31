"""Regression checks for the UR5e fixtures and timing boundaries."""

import numpy as np
import pytest
from report import aggregate
from run import OUTPUTS, PATHS, THIRD_ORDER_ENGINES, joint_displacement, limit_use, prepare, solve, trial
from workload import CASES, CYCLE, FILTER, VELOCITY, filter_waypoints, sample_times


@pytest.mark.parametrize("duration", [0.0003, CYCLE, 0.01, 1.776, 1.7791])
def test_sampling_clock(duration):
    times = sample_times(duration)
    np.testing.assert_array_equal(times[:-1], np.arange(len(times) - 1) * CYCLE)
    assert times[-1] == duration
    assert 0 < times[-1] - times[-2] <= CYCLE + 1e-14


@pytest.mark.parametrize("case", CASES)
def test_vertical_legs_and_auto_vegam(case):
    path, solver = prepare("vegam", PATHS[case])
    # vegam auto-selects chord-length knot positions on [0, 1].
    assert path.waypoint_positions[0] == 0.0
    assert path.waypoint_positions[-1] == pytest.approx(1.0)
    assert not np.allclose(path.waypoint_positions, np.linspace(0, 1, len(PATHS[case])))

    # First and last 20% of waypoints move vertically with fixed wrist orientation.
    for lo, hi, displacement in [(0, 8, -0.12), (32, 40, 0.12)]:
        s0, s1 = path.waypoint_positions[lo], path.waypoint_positions[hi]
        pan, lift, elbow, wrist, pitch, roll = path(np.linspace(s0, s1, 1001)).T
        for angle in (pan, lift + elbow + wrist, pitch, roll):
            np.testing.assert_allclose(angle, angle[0], atol=1e-4)
        radius = 0.425 * np.cos(lift) + 0.3922 * np.cos(lift + elbow)
        height = -0.425 * np.sin(lift) - 0.3922 * np.sin(lift + elbow)
        np.testing.assert_allclose(radius, radius[0], atol=4e-5)
        assert abs((height[-1] - height[0]) - displacement) < 4e-5

    data = solve("vegam", path, solver)
    speeds, _ = data._toppra_profile()
    assert np.all(speeds[1:-1] > 0)


@pytest.mark.parametrize("output", OUTPUTS)
def test_trial_and_summary(output):
    rows = [trial("vegam", case, output) for case in CASES]
    for r in rows:
        assert r["solving_ms"] == pytest.approx(r["parameterization_ms"] + r["construction_ms"])
        assert r["compute_ms"] == pytest.approx(r["preprocessing_ms"] + r["solving_ms"] + r["postprocessing_ms"])
        assert r["samples"] == len(sample_times(r["duration_s"]))
    assert len(aggregate(rows, per_path=True)) == len(CASES)
    (pooled,) = aggregate(rows, per_path=False)
    assert pooled["compute_ms"] == np.median([r["compute_ms"] for r in rows])


@pytest.mark.parametrize("output", THIRD_ORDER_ENGINES)
def test_third_order_trial(output):
    _, ratios = trial(THIRD_ORDER_ENGINES[output], "reach", output, check=True)
    assert ratios["peak_velocity_ratio"] <= 1.01
    assert ratios["peak_acceleration_ratio"] <= 1.01
    assert ratios["peak_jerk_ratio"] <= 1.01
    for name in ("velocity", "acceleration", "jerk"):
        assert ratios[f"{name}_violations"] == 0


@pytest.mark.parametrize("case", CASES)
def test_filtered_waypoints_stay_near_their_lines(case):
    way = PATHS[case]
    kept = filter_waypoints(way, FILTER)
    assert kept[0] == 0 and kept[-1] == len(way) - 1
    assert 2 < len(kept) < len(way)
    for a, b in zip(kept, kept[1:], strict=False):
        line = way[a] + np.linspace(0, 1, 20001)[:, None] * (way[b] - way[a])
        for point in way[a + 1 : b]:
            assert np.abs(line - point).max(axis=1).min() <= FILTER + 1e-5
    _, ratios = trial("vegam_zuegig", case, "waypoints", check=True)
    assert ratios["grid_points"] == len(kept)
    assert ratios["path_deviation_rad"] < 0.011


def test_filter_keeps_corners():
    way = np.array([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [2.0, 1.0], [2.0, 2.0]])
    assert filter_waypoints(way, 0.01) == [0, 2, 4]
    assert filter_waypoints(way[:, ::-1], 0.01) == [0, 2, 4]


def test_displacement_adds_up_all_joints():
    class Trajectory:
        duration = 1.0

        def __call__(self, times):
            # Joint 0 moves 1 rad and back, joint 1 moves 0.5 rad.
            values = np.zeros((len(times), 6))
            values[:, 0] = 1 - np.abs(2 * times - 1)
            values[:, 1] = -0.5 * times
            return values

    assert joint_displacement(Trajectory()) == pytest.approx(2.5)


def test_violation_count():
    class Trajectory:
        duration = 1.0

        def __call__(self, times, order):
            # Joint 0 goes over the velocity limit twice, joint 1 once.
            values = np.zeros((len(times), 6))
            if order == 1:
                values[:, 0] = 1.2 * VELOCITY * np.sin(2 * np.pi * times)
                values[:, 1] = -1.1 * VELOCITY * (times > 0.5)
            return values

    use = limit_use(Trajectory(), "vegam")
    assert use["velocity_violations"] == 3
    assert use["peak_velocity_ratio"] == pytest.approx(1.2)
    assert use["acceleration_violations"] == 0
    assert use["jerk_violations"] == ""
