"""Joint 3 acceleration for the "Up to third order" plot: the README example path,
timed with velocity and acceleration limits, then with a jerk limit added.

    pip install pyvegam==0.0.4 numpy
    python promo/accel.py promo/accel.json
"""

import json
import sys

import numpy as np

import vegam
from vegam import constraint

waypoints = np.array([
    [0.0, -1.2, 1.4, -1.6, -1.5, 0.0],
    [0.6, -1.0, 1.0, -1.2, -1.2, 0.4],
    [1.2, -0.6, 0.4, -1.4, -1.0, 0.9],
    [1.6, -0.9, 0.9, -1.8, -1.4, 1.2],
])
path = vegam.SplineInterpolator(waypoints, bc_type="clamped")
base = [constraint.JointVelocity(2.0 * np.ones(6)), constraint.JointAcceleration(5.0 * np.ones(6))]
out = {}
for name, limits in [("toppra", base), ("toppra3", base + [constraint.JointJerk(30.0 * np.ones(6))])]:
    result = vegam.plan(path, limits)
    if not result.ok:
        raise RuntimeError(result.data.message)
    traj = result.trajectory
    t = np.linspace(0, traj.duration, 600)
    _, qd, qdd, _ = traj.eval_derivatives(t)
    out[name] = {"T": float(traj.duration), "qdd": qdd[:, 2].round(4).tolist(), "qd": qd[:, 2].round(4).tolist()}
    print(name, f"{traj.duration:.3f} s")
json.dump(out, open(sys.argv[1] if len(sys.argv) > 1 else "accel.json", "w"))
