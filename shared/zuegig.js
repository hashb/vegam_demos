// zuegig behind the same interface as a vegam.plan() result.
//
// zuegig chooses the motion between the waypoints itself, so its trajectory has
// no position along the demo's path. The demos use that position to find limit
// zones, events and progress. `positions` gives it at each waypoint, and it is
// interpolated over the arrival times in between.

function interpolate(x, xs, ys) {
  if (!(x > xs[0])) return ys[0];
  let lo = 0, hi = xs.length - 1;
  if (x >= xs[hi]) return ys[hi];
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (xs[mid] <= x) lo = mid;
    else hi = mid;
  }
  return ys[lo] + (ys[hi] - ys[lo]) * (x - xs[lo]) / (xs[hi] - xs[lo]);
}

/**
 * A limit schedule {s, v} over the path, for the waypoints at `positions`.
 * zuegig puts waypoint i of n at i / (n - 1) and holds the tightest limit on
 * each segment.
 */
export function onWaypoints({ s, v }, positions) {
  const index = Float64Array.from(positions, (_, i) => i / Math.max(1, positions.length - 1));
  return { s: Array.from(s, (x) => interpolate(x, positions, index)), v };
}

/**
 * Plan through `waypoints` (flat, row-major) with zuegig. `limits` may hold joint
 * velocity, acceleration and jerk limits only. The other options go to
 * vegam.planWaypoints().
 */
export function planWaypoints(vegam, waypoints, dof, limits, { positions, ...options } = {}) {
  const result = vegam.planWaypoints(waypoints, dof, limits, options);
  if (!result.ok) return result;
  const inner = result.trajectory;
  const times = inner.waypointTimes();
  const at = positions ?? Float64Array.from(times, (_, i) => i / Math.max(1, times.length - 1));
  if (at.length !== times.length) {
    inner.delete();
    throw new Error(`zuegig kept ${times.length} of ${at.length} waypoints`);
  }
  const placed = (samples) => ({ ...samples, s: Float64Array.from(samples.t, (t) => interpolate(t, times, at)) });
  return {
    ...result,
    trajectory: {
      sample: (dt) => placed(inner.sample(dt)),
      evalAt: (t) => placed(inner.evalAt(t)),
      timeAtPathPosition: (s) => interpolate(s, at, times),
      waypointTimes: () => times,
      duration: () => inner.duration(),
      delete: () => inner.delete(),
    },
  };
}
