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
      strict: Boolean(opt.strict),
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

function buildZuegigReproducer(sp) {
  const lines = [
    'import numpy as np',
    'import vegam',
    'from vegam import constraint',
    '',
    `waypoints = np.array(${JSON.stringify(sp.waypoints || [])})`,
  ];
  if (sp.scale) {
    lines.push(`scale = lambda s: float(np.interp(s, ${JSON.stringify(sp.scale.s)}, ${JSON.stringify(sp.scale.v)}))`);
  }
  const sArg = sp.scale ? ', scale=scale' : '';
  lines.push('limits = [');
  for (const [key, cls] of [['vmax', 'JointVelocity'], ['amax', 'JointAcceleration'], ['jmax', 'JointJerk']]) {
    let limit = sp[key] || sp[`${key}_asym`];
    // zuegig only takes symmetric jerk limits
    if (limit && key === 'jmax' && !sp.jmax) limit = limit.map(([lo, hi]) => Math.min(-lo, hi));
    if (limit) lines.push(`    constraint.${cls}(${JSON.stringify(limit)}${sArg}),`);
  }
  lines.push(']');
  const args = ['waypoints', 'limits'];
  for (const key of ['lower_bound', 'upper_bound']) {
    if (sp[key]) args.push(`${key}=np.array(${JSON.stringify(sp[key])})`);
  }
  for (const key of ['duration', 'cycle_time']) {
    if ((sp.options?.[key] || 0) > 0) args.push(`${key}=${sp.options[key]}`);
  }
  if (sp.family === 'zuegig') {
    lines.push('# Some cases of this family also set max_path_deviation or a limit step at each waypoint.');
    lines.push('# The saved case does not hold those, so the duration can differ.');
  }
  lines.push(`result = vegam.plan_waypoints(${args.join(', ')})`);
  lines.push('print(result.status, result.data.message, result.trajectory.duration if result.trajectory else None)');
  return lines.join('\n');
}

export function buildPythonReproducer(sp) {
  if (sp.algorithm === 'zuegig') return buildZuegigReproducer(sp);
  const lines = [
    'import numpy as np',
    'import vegam',
    'from vegam import constraint',
  ];
  if (sp.tool_chain) {
    lines.push('from fuzz.kinematics import make_fr3_like_chain, make_ur5_like_chain');
  }
  if (sp.dynamics_dof) {
    lines.push('from fuzz.kinematics import PlanarArmDynamics');
  }
  lines.push('', `waypoints = np.array(${JSON.stringify(sp.waypoints)})`);
  const lb = sp.lower_bound;
  const ub = sp.upper_bound;
  if (sp.path_type === 'blended') {
    const extra = [];
    if (lb != null && ub != null) {
      extra.push(`lower_bound=np.array(${JSON.stringify(lb)})`);
      extra.push(`upper_bound=np.array(${JSON.stringify(ub)})`);
    }
    const suffix = extra.length ? `, ${extra.join(', ')}` : '';
    lines.push(`path = vegam.BlendedPath(waypoints, ${JSON.stringify(sp.blend_tolerance)}${suffix})`);
  } else if (sp.path_type === 'hermite') {
    lines.push(`derivs = np.array(${JSON.stringify(sp.hermite_derivatives)})`);
    lines.push(`s_pos = np.array(${JSON.stringify(sp.path_positions)})`);
    lines.push('path = vegam.PiecewisePolyPath.cubic_hermite_spline(waypoints, derivs, s_pos)');
  } else if (sp.path_type === 'linear_smoothed') {
    lines.push('coeffs = [np.stack([waypoints[i + 1] - waypoints[i], waypoints[i]]) for i in range(len(waypoints) - 1)]');
    lines.push('raw = vegam.PiecewisePolyPath(coeffs, [float(i) for i in range(len(waypoints))])');
    if (lb != null && ub != null) {
      lines.push(`sopts = vegam.PathSmoothingOptions(lower_bound=np.array(${JSON.stringify(lb)}), upper_bound=np.array(${JSON.stringify(ub)}))`);
      lines.push(`path = vegam.smooth_path(raw, ${JSON.stringify(sp.smooth_tolerance)}, options=sopts)`);
    } else {
      lines.push(`path = vegam.smooth_path(raw, ${JSON.stringify(sp.smooth_tolerance)})`);
    }
  } else if (sp.path_type === 'spline_smoothed') {
    lines.push(`raw = vegam.SplineInterpolator(waypoints, bc_type=${JSON.stringify(sp.bc_type || 'clamped')})`);
    if (lb != null && ub != null) {
      lines.push(`sopts = vegam.PathSmoothingOptions(lower_bound=np.array(${JSON.stringify(lb)}), upper_bound=np.array(${JSON.stringify(ub)}))`);
      lines.push(`path = vegam.smooth_path(raw, ${JSON.stringify(sp.smooth_tolerance)}, options=sopts)`);
    } else {
      lines.push(`path = vegam.smooth_path(raw, ${JSON.stringify(sp.smooth_tolerance)})`);
    }
  } else {
    const posArg = sp.path_positions ? `, path_positions=np.array(${JSON.stringify(sp.path_positions)})` : '';
    const bc = (sp.bc_order && sp.bc_start != null && sp.bc_end != null)
      ? `((${sp.bc_order}, np.array(${JSON.stringify(sp.bc_start)})), (${sp.bc_order}, np.array(${JSON.stringify(sp.bc_end)})))`
      : JSON.stringify(sp.bc_type || 'clamped');
    lines.push(`path = vegam.SplineInterpolator(waypoints${posArg}, bc_type=${bc})`);
  }
  if (sp.scale) {
    lines.push(`scale = lambda s: float(np.interp(s, ${JSON.stringify(sp.scale.s)}, ${JSON.stringify(sp.scale.v)}))`);
  }
  const sArg = sp.scale ? ', scale=scale' : '';
  let tsArg = '';
  if (sp.tool_chain) {
    const fn = sp.tool_chain.includes('fr3') ? 'make_fr3_like_chain' : 'make_ur5_like_chain';
    lines.push(`chain = ${fn}()`);
    if (sp.tool_scale) {
      lines.push(`tool_scale = lambda s: float(np.interp(s, ${JSON.stringify(sp.tool_scale.s)}, ${JSON.stringify(sp.tool_scale.v)}))`);
      tsArg = ', scale=tool_scale';
    }
  }
  if (sp.dynamics_dof) {
    lines.push(`dyn = PlanarArmDynamics(${sp.dynamics_dof})`);
  }
  lines.push('limits = [');
  if (sp.vmax) lines.push(`    constraint.JointVelocity(${JSON.stringify(sp.vmax)}${sArg}),`);
  else if (sp.vmax_asym) lines.push(`    constraint.JointVelocity(${JSON.stringify(sp.vmax_asym)}${sArg}),`);
  if (sp.amax) lines.push(`    constraint.JointAcceleration(${JSON.stringify(sp.amax)}${sArg}),`);
  else if (sp.amax_asym) lines.push(`    constraint.JointAcceleration(${JSON.stringify(sp.amax_asym)}${sArg}),`);
  if (sp.jmax) lines.push(`    constraint.JointJerk(${JSON.stringify(sp.jmax)}${sArg}),`);
  else if (sp.jmax_asym) lines.push(`    constraint.JointJerk(${JSON.stringify(sp.jmax_asym)}${sArg}),`);
  if (sp.tool_chain) {
    const isAxis = sp.tool_mode === 'axis';
    if (sp.tool_v_lim) {
      const lit = JSON.stringify(isAxis ? sp.tool_v_lim : (Array.isArray(sp.tool_v_lim) ? sp.tool_v_lim[0] : sp.tool_v_lim));
      lines.push(`    constraint.${isAxis ? 'ToolVelocity' : 'ToolVelocityNorm'}(chain.tool_vel, ${lit}${tsArg}),`);
    }
    if (sp.tool_a_lim) {
      const lit = JSON.stringify(isAxis ? sp.tool_a_lim : (Array.isArray(sp.tool_a_lim) ? sp.tool_a_lim[0] : sp.tool_a_lim));
      lines.push(`    constraint.${isAxis ? 'ToolAcceleration' : 'ToolAccelerationNorm'}(chain.tool_acc, ${lit}${tsArg}),`);
    }
    if (sp.tool_j_lim) {
      const lit = JSON.stringify(isAxis ? sp.tool_j_lim : (Array.isArray(sp.tool_j_lim) ? sp.tool_j_lim[0] : sp.tool_j_lim));
      lines.push(`    constraint.${isAxis ? 'ToolJerk' : 'ToolJerkNorm'}(chain.tool_jerk, ${lit}${tsArg}),`);
    }
  }
  if (sp.dynamics_dof) {
    if (sp.tau_lim) lines.push(`    constraint.JointTorque(dyn.inv_dyn, ${JSON.stringify(sp.tau_lim)}),`);
    if (sp.tau_dot_lim) lines.push(`    constraint.JointTorqueRate.from_inverse_dynamics_dot(dyn.inv_dyn_dot, ${JSON.stringify(sp.tau_dot_lim)}),`);
  }
  lines.push(']');
  const optParts = [`algorithm=${JSON.stringify(sp.options?.algorithm || sp.algorithm || 'auto')}`];
  if (sp.options?.intervals > 0) optParts.push(`intervals=${sp.options.intervals}`);
  if (sp.gridpoints) optParts.push(`gridpoints=np.array(${JSON.stringify(sp.gridpoints)})`);
  if (sp.options?.duration > 0) optParts.push(`duration=${sp.options.duration}`);
  if (sp.options?.cycle_time > 0) optParts.push(`cycle_time=${sp.options.cycle_time}`);
  if (sp.options?.output) optParts.push(`parameterizer=${JSON.stringify(sp.options.output)}`);
  if (sp.options?.strict) {
    lines.push(`options = vegam.strict_plan_options(${optParts.join(', ')})`);
    lines.push('result = vegam.plan(path, limits, options=options)');
  } else {
    lines.push(`result = vegam.plan(path, limits, ${optParts.join(', ')})`);
  }
  lines.push('print(result.status, result.data.message, result.trajectory.duration if result.trajectory else None)');
  return lines.join('\n');
}
