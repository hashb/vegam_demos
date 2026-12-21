// Shared WASM replay module (used by both browser dashboard and tests/fuzz-smoke.mjs).

function flattenRows(rows) {
  const n = rows.length;
  const dof = rows[0].length;
  const out = new Float64Array(n * dof);
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < dof; j++) out[i * dof + j] = rows[i][j];
  }
  return out;
}

function peakRatioPerJoint(arr, dof, lim, sArr, scaleSpec) {
  let maxRatio = 0;
  let worstJoint = 0;
  const n = sArr ? sArr.length : Math.floor(arr.length / dof);
  const scaleAt = (s) => {
    if (!scaleSpec || !scaleSpec.s?.length) return 1;
    const ks = scaleSpec.s;
    const kv = scaleSpec.v;
    if (s <= ks[0]) return Math.max(kv[0], 1e-12);
    if (s >= ks[ks.length - 1]) return Math.max(kv[kv.length - 1], 1e-12);
    for (let i = 1; i < ks.length; i++) {
      if (s <= ks[i]) {
        const ds = ks[i] - ks[i - 1];
        const w = ds > 0 ? (s - ks[i - 1]) / ds : 0;
        return Math.max(kv[i - 1] + w * (kv[i] - kv[i - 1]), 1e-12);
      }
    }
    return 1;
  };
  for (let k = 0; k < n; k++) {
    const sc = sArr && scaleSpec ? scaleAt(sArr[k]) : 1;
    const base = k * dof;
    for (let j = 0; j < dof; j++) {
      const limJ = lim[j] * sc;
      if (!(limJ > 0) || !Number.isFinite(limJ)) continue;
      const r = Math.abs(arr[base + j]) / limJ;
      if (r > maxRatio) {
        maxRatio = r;
        worstJoint = j;
      }
    }
  }
  return { maxRatio, worstJoint };
}

/**
 * Re-solve a WASM-replayable specimen using the prebuilt vegam WASM module.
 * Frees all embind objects in finally.
 */
export function replaySpecimen(vegam, specimen, sampleCount = 301) {
  if (!specimen?.wasm_replayable) {
    throw new Error('Specimen is not WASM-replayable.');
  }
  const dof = specimen.dof;
  const flatWp = flattenRows(specimen.waypoints);
  let basePath = null;
  let path = null;
  let limits = null;
  let res = null;

  try {
    if (specimen.path_type === 'blended') {
      const tol = Array.isArray(specimen.blend_tolerance)
        ? specimen.blend_tolerance
        : specimen.blend_tolerance;
      path = vegam.Path.blendedWaypoints(flatWp, dof, tol);
    } else if (specimen.path_type === 'hermite') {
      const flatDer = flattenRows(specimen.hermite_derivatives);
      path = vegam.Path.cubicHermiteSpline(
        flatWp,
        flatDer,
        dof,
        specimen.path_positions,
      );
    } else if (specimen.path_type === 'spline_smoothed') {
      const bc = specimen.bc_type || 'clamped';
      basePath = specimen.path_positions
        ? vegam.Path.cubicSpline(flatWp, dof, bc, specimen.path_positions)
        : vegam.Path.cubicSpline(flatWp, dof, bc);
      path = basePath.smooth(specimen.smooth_tolerance);
    } else {
      const bc = specimen.bc_type || 'clamped';
      path = specimen.path_positions
        ? vegam.Path.cubicSpline(flatWp, dof, bc, specimen.path_positions)
        : vegam.Path.cubicSpline(flatWp, dof, bc);
    }

    limits = new vegam.Constraints();
    const scale = specimen.scale || undefined;
    if (specimen.vmax) limits.jointVelocity(specimen.vmax, scale);
    if (specimen.amax) limits.jointAcceleration(specimen.amax, scale);
    if (specimen.jmax) limits.jointJerk(specimen.jmax, scale);

    const opt = specimen.options || {};
    const planOpts = {
      algorithm: opt.algorithm || specimen.algorithm || 'auto',
      enforcement: opt.enforcement !== false,
    };
    if (opt.intervals > 0) planOpts.intervals = opt.intervals;
    if (opt.duration > 0) planOpts.duration = opt.duration;
    if (opt.cycle_time > 0) planOpts.cycleTime = opt.cycle_time;

    const t0 = performance.now();
    res = vegam.plan(path, limits, planOpts);
    const solveMs = performance.now() - t0;

    const out = {
      ok: Boolean(res.ok),
      status: res.status,
      message: res.message || '',
      solveMs,
      duration: res.duration ?? null,
      maxLimitRatio: res.maxLimitRatio ?? null,
      timeScaling: res.timeScaling ?? null,
      dof,
      vRatio: null,
      aRatio: null,
      jRatio: null,
      worstJoint: 0,
      samples: null,
      pathSamples: null,
      waypointTimes: null,
      waypointS: null,
    };

    const wpCount = specimen.waypoints.length;
    let rawWpos = typeof path.waypointPositions === 'function' ? path.waypointPositions() : null;
    if ((!rawWpos || rawWpos.length !== wpCount) && basePath && typeof basePath.waypointPositions === 'function') {
      rawWpos = basePath.waypointPositions();
    }
    const hasExactWpos = rawWpos && rawWpos.length === wpCount;

    if (res.trajectory) {
      const T = res.duration;
      const n = Math.max(2, sampleCount);
      const times = new Float64Array(n);
      if (T > 0) {
        for (let i = 0; i < n; i++) times[i] = (T * i) / (n - 1);
      }
      const evalRes = res.trajectory.evalAt(times);
      const sArr = evalRes.s || null;
      const vr = specimen.vmax ? peakRatioPerJoint(evalRes.qd, dof, specimen.vmax, sArr, scale) : { maxRatio: 0, worstJoint: 0 };
      const ar = specimen.amax ? peakRatioPerJoint(evalRes.qdd, dof, specimen.amax, sArr, scale) : { maxRatio: 0, worstJoint: 0 };
      const jr = specimen.jmax ? peakRatioPerJoint(evalRes.qddd, dof, specimen.jmax, sArr, scale) : { maxRatio: 0, worstJoint: 0 };

      out.vRatio = specimen.vmax ? vr.maxRatio : null;
      out.aRatio = specimen.amax ? ar.maxRatio : null;
      out.jRatio = specimen.jmax ? jr.maxRatio : null;
      out.worstJoint = ar.maxRatio >= vr.maxRatio && ar.maxRatio >= jr.maxRatio
        ? ar.worstJoint
        : (jr.maxRatio >= vr.maxRatio ? jr.worstJoint : vr.worstJoint);

      out.samples = {
        t: Array.from(times),
        s: sArr ? Array.from(sArr) : null,
        q: Array.from(evalRes.q),
        qd: Array.from(evalRes.qd),
        qdd: Array.from(evalRes.qdd),
        qddd: Array.from(evalRes.qddd),
        dof,
      };
      if (hasExactWpos && typeof res.trajectory.timeAtPathPosition === 'function') {
        const timesAtWp = Array.from(rawWpos, (s) => res.trajectory.timeAtPathPosition(s));
        if (timesAtWp.every((tv) => Number.isFinite(tv))) {
          out.waypointTimes = timesAtWp.map((tv) => Math.max(0, Math.min(T, tv)));
        }
      }
    } else if (path) {
      const [s0, s1] = path.interval();
      const n = Math.max(2, sampleCount);
      const sGrid = new Float64Array(n);
      for (let i = 0; i < n; i++) sGrid[i] = s0 + ((s1 - s0) * i) / (n - 1);
      const qPath = path.eval(sGrid, 0);
      out.pathSamples = {
        s: Array.from(sGrid),
        q: Array.from(qPath),
        dof,
      };
      if (hasExactWpos) {
        const sList = Array.from(rawWpos);
        if (sList.every((sv) => Number.isFinite(sv))) {
          out.waypointS = sList;
        }
      }
    }

    return out;
  } finally {
    res?.trajectory?.delete?.();
    limits?.delete?.();
    path?.delete?.();
    basePath?.delete?.();
  }
}

export function buildPythonReproducer(sp) {
  const lines = [
    'import numpy as np',
    'import vegam',
    'from vegam import constraint',
    '',
    `waypoints = np.array(${JSON.stringify(sp.waypoints)})`,
  ];
  if (sp.path_type === 'blended') {
    lines.push(`path = vegam.BlendedPath(waypoints, ${JSON.stringify(sp.blend_tolerance)})`);
  } else if (sp.path_type === 'hermite') {
    lines.push(`derivs = np.array(${JSON.stringify(sp.hermite_derivatives)})`);
    lines.push(`s_pos = np.array(${JSON.stringify(sp.path_positions)})`);
    lines.push('path = vegam.PiecewisePolyPath.cubic_hermite_spline(waypoints, derivs, s_pos)');
  } else if (sp.path_type === 'spline_smoothed') {
    lines.push(`raw = vegam.SplineInterpolator(waypoints, bc_type=${JSON.stringify(sp.bc_type || 'clamped')})`);
    lines.push(`path = vegam.smooth_path(raw, ${sp.smooth_tolerance})`);
  } else {
    const posArg = sp.path_positions ? `, path_positions=np.array(${JSON.stringify(sp.path_positions)})` : '';
    lines.push(`path = vegam.SplineInterpolator(waypoints${posArg}, bc_type=${JSON.stringify(sp.bc_type || 'clamped')})`);
  }
  if (sp.scale) {
    lines.push(`scale = lambda s: float(np.interp(s, ${JSON.stringify(sp.scale.s)}, ${JSON.stringify(sp.scale.v)}))`);
  }
  const sArg = sp.scale ? ', scale=scale' : '';
  lines.push('limits = [');
  if (sp.vmax) lines.push(`    constraint.JointVelocity(${JSON.stringify(sp.vmax)}${sArg}),`);
  else if (sp.vmax_asym) lines.push(`    constraint.JointVelocity(${JSON.stringify(sp.vmax_asym)}${sArg}),`);
  if (sp.amax) lines.push(`    constraint.JointAcceleration(${JSON.stringify(sp.amax)}${sArg}),`);
  else if (sp.amax_asym) lines.push(`    constraint.JointAcceleration(${JSON.stringify(sp.amax_asym)}${sArg}),`);
  if (sp.jmax) lines.push(`    constraint.JointJerk(${JSON.stringify(sp.jmax)}${sArg}),`);
  else if (sp.jmax_asym) lines.push(`    constraint.JointJerk(${JSON.stringify(sp.jmax_asym)}${sArg}),`);
  lines.push(']');
  const optParts = [`algorithm=${JSON.stringify(sp.options?.algorithm || sp.algorithm || 'auto')}`];
  if (sp.options?.intervals > 0) optParts.push(`intervals=${sp.options.intervals}`);
  if (sp.options?.duration > 0) optParts.push(`duration=${sp.options.duration}`);
  if (sp.options?.cycle_time > 0) optParts.push(`cycle_time=${sp.options.cycle_time}`);
  lines.push(`result = vegam.plan(path, limits, ${optParts.join(', ')})`);
  lines.push('print(result.status, result.data.message, result.trajectory.duration if result.trajectory else None)');
  return lines.join('\n');
}
