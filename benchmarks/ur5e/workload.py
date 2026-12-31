"""Fixed, continuous UR5e transfers and shared constant joint limits."""

import numpy as np

# Transfer end poses: shoulder pan, planar reach, height above shoulder,
# wrist roll (radians and metres). End legs move vertically at fixed orientation.
CASES = {
    "short": ((-0.4, 0.43, 0.24, 0.1), (0.45, 0.54, 0.23, 0.5)),
    "cross": ((-1.15, 0.48, 0.28, -0.5), (1.05, 0.37, 0.34, 0.75)),
    "reach": ((0.9, 0.32, 0.32, 1.0), (-0.6, 0.62, 0.24, -0.7)),
}
KNOTS = np.linspace(0, 1, 41)
POINTS = 75  # grid points of every engine that uses a grid
GRID = np.linspace(0, 1, POINTS)
# TOPPRA3 adds points at both ends and at the knots. From 39 it gets to 75 on every move.
TOPPRA3_GRID = np.linspace(0, 1, 39)
VELOCITY = np.pi  # rad/s
ACCELERATION = 15.0  # rad/s²
JERK = 200.0  # rad/s³
CYCLE = 0.002  # seconds
FILTER = 0.001  # rad, for the waypoints given to zuegig


def vertical(pose, dz):
    """UR5e elbow-up IK in the shoulder plane. Keep wrist pitch fixed."""
    pan, radius, height, roll = pose
    z = height + dz
    upper, fore = 0.425, 0.3922
    elbow = np.arccos((radius**2 + z**2 - upper**2 - fore**2) / (2 * upper * fore))
    lift = -np.arctan2(z, radius) - np.arctan2(fore * np.sin(elbow), upper + fore * np.cos(elbow))
    one = np.ones_like(z)
    return np.column_stack((pan * one, lift, elbow, -np.pi / 2 - lift - elbow, -np.pi / 2 * one, roll * one))


def ramp(s, center):
    """Integral of a smoothstep across a 10% blend window."""
    t = np.clip((s - center + 0.05) / 0.1, 0, 1)
    return 0.1 * (t**3 - 0.5 * t**4) + np.maximum(s - center - 0.05, 0)


def waypoints(case):
    start, end = CASES[case]
    first, last = ramp(KNOTS, 0.25), ramp(KNOTS, 0.75)
    approach = vertical(start, 0.15 * (1 - 4 * (KNOTS - first)))
    depart = vertical(end, 0.15 * 4 * last)
    transfer = (2 * (first - last))[:, None]
    return approach + transfer * (depart[0] - approach[-1]) + (depart - depart[0])


def filter_waypoints(way, threshold):
    """Indices of the waypoints to keep: the others are near the line between their neighbors.

    The rule of Ruckig's filter_intermediate_positions(): a waypoint can go if one point on
    the straight line between the kept waypoints is within `threshold` of it in every joint.
    """
    rows = way.tolist()

    def near(start, end):
        for point in rows[start + 1 : end]:
            low, high = 0.0, 1.0
            for x, x0, x1 in zip(point, rows[start], rows[end], strict=True):
                if x1 == x0:
                    if abs(x - x0) > threshold:
                        return False
                    continue
                center, reach = (x - x0) / (x1 - x0), threshold / abs(x1 - x0)
                low, high = max(low, center - reach), min(high, center + reach)
                if low > high:
                    return False
        return True

    kept = [0]
    for end in range(2, len(rows)):
        if not near(kept[-1], end):
            kept.append(end - 1)
    return [*kept, len(rows) - 1]


def sample_times(duration):
    """One global 2 ms clock and the exact endpoint, included once."""
    if not np.isfinite(duration) or duration <= 0:
        raise ValueError(f"Expected a finite positive duration, got {duration}")
    ticks = np.arange(int(duration / CYCLE) + 1) * CYCLE
    if duration - ticks[-1] > 4 * np.spacing(duration):
        return np.append(ticks, duration)
    ticks[-1] = duration
    return ticks
