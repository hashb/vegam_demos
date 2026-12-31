// Every demo that can switch to zuegig, planned with it. Run with
// node tests/zuegig-smoke.mjs [demo…] from the gallery root.
// zuegig chooses its own motion between the waypoints and checks no collisions,
// so this checks what the demos rely on: joint limits, waypoints and clearance.
import assert from 'node:assert/strict';
import createVegam from '../wasm/vegam/vegam.js';
import createVamp from '../wasm/vamp/ur5_wasm.js';
import { DEFAULT_LIMITS, HOME, TOTES } from '../bin-picking/cell.js';
import { createVampCollision } from '../bin-picking/vamp-collision.js';

const planner = 'zuegig';
const DOF = 6;
const [vegam, vamp] = await Promise.all([createVegam(), createVamp()]);

const seconds = (x) => `${x.toFixed(3)} s`;
const peak = (values) => values.reduce((a, b) => Math.max(a, b), 0);

// Largest joint speed and acceleration, as a fraction of the limits, from the samples.
function load({ t, q }, { velocity, acceleration }, dof = DOF) {
  let v = 0, a = 0;
  for (let i = 1; i + 1 < t.length; ++i) {
    const h0 = t[i] - t[i - 1], h1 = t[i + 1] - t[i];
    if (h0 < 1e-3 || h1 < 1e-3) continue;
    for (let j = 0; j < dof; ++j) {
      const v0 = (q[i * dof + j] - q[(i - 1) * dof + j]) / h0;
      const v1 = (q[(i + 1) * dof + j] - q[i * dof + j]) / h1;
      v = Math.max(v, Math.abs(v0) / velocity[j], Math.abs(v1) / velocity[j]);
      a = Math.max(a, 2 * Math.abs(v1 - v0) / (h0 + h1) / acceleration[j]);
    }
  }
  return { v, a };
}
function holds(move, limits, name) {
  const { v, a } = load(move, limits);
  assert.ok(v <= 1.002, `${name}: joint speed ${v}`);
  assert.ok(a <= 1.005, `${name}: joint acceleration ${a}`);
}
// How many samples hit the boxes.
function hits(move, obstacles) {
  const { env, valid } = createVampCollision(vamp, obstacles);
  try {
    let n = 0;
    for (let i = 0; i < move.t.length; ++i) if (!valid(Array.from(move.q.subarray(i * DOF, (i + 1) * DOF)))) ++n;
    return n;
  } finally {
    env.delete();
  }
}

const demos = {
  async rack() {
    const { createPlanner } = await import('../lab-transport/planner-core.js');
    const { LAB_OBSTACLES } = await import('../lab-transport/cell.js');
    const p = createPlanner(vegam);
    const a = p.planTransport(), b = p.planTransport(undefined, planner);
    for (const key of ['carry', 'empty']) {
      holds(b.jointOnly[key], DEFAULT_LIMITS, `rack ${key}`);
      assert.equal(hits(b.jointOnly[key], LAB_OBSTACLES), 0, `rack ${key} collision`);
    }
    assert.equal(b.protected.carry.duration, a.protected.carry.duration, 'the friction limit stays with TOPPRA3');
    p.delete();
    return [a.jointOnly.carry.duration, b.jointOnly.carry.duration];
  },
  async pipette() {
    const { createPipettePlanner } = await import('../lab-transport/pipette-planner.js');
    const { PIPETTE_OBSTACLES } = await import('../lab-transport/pipette-cell.js');
    const p = createPipettePlanner(vegam);
    const a = p.planPipette(), b = p.planPipette(undefined, planner);
    for (const key of ['baseline', 'returnMove']) {
      holds(b[key], DEFAULT_LIMITS, `pipette ${key}`);
      assert.equal(hits(b[key], PIPETTE_OBSTACLES), 0, `pipette ${key} collision`);
    }
    p.delete();
    return [a.baseline.duration, b.baseline.duration];
  },
  async film() {
    const { createFilmPlanner } = await import('../motion-control-filming/planner-core.js');
    const p = createFilmPlanner(vegam);
    const a = p.planModes(3), b = p.planModes(3, planner);
    assert.ok(b.joint.motion.every(Number.isFinite));
    p.delete();
    return [a.joint.duration, b.joint.duration];
  },
  async 'two-robot'() {
    const { createDualArmPlanner } = await import('../two-robot-sync/planner-core.js');
    const p = createDualArmPlanner(vegam);
    const a = p.plan(), b = p.plan({ planner });
    for (const mode of ['independent', 'endSynced', 'stepSynced', 'coupled']) {
      const m = b[mode];
      holds({ t: m.t, q: m.qA }, DEFAULT_LIMITS, `two-robot ${mode} A`);
      holds({ t: m.t, q: m.qB }, DEFAULT_LIMITS, `two-robot ${mode} B`);
      if (mode !== 'independent') assert.ok(Math.abs(m.arrivalGap) < 1e-6, `${mode}: arms arrive ${m.arrivalGap} s apart`);
    }
    assert.ok(b.coupled.peakSpanErrMm < 10, `the panel is strained by ${b.coupled.peakSpanErrMm} mm`);
    assert.ok(b.coupled.peakSpanErrMm < b.independent.peakSpanErrMm);
    p.delete();
    return [a.coupled.duration, b.coupled.duration];
  },
  async 'machine-tending'() {
    const { createPlanner } = await import('../machine-tending/planner-core.js');
    const { CELL_BOXES, DOOR } = await import('../machine-tending/cell.js');
    const p = createPlanner({ vegam, vamp });
    const a = p.planModes(), b = p.planModes({ planner });
    for (const mode of ['paced', 'rush']) for (const m of b[mode].moves) {
      holds(m, DEFAULT_LIMITS, `${mode} ${m.name}`);
      const boxes = m.shutter || /Pace|Exterior/.test(m.name) ? [...CELL_BOXES, DOOR] : CELL_BOXES;
      assert.equal(hits(m, boxes), 0, `${mode} ${m.name} collision`);
      assert.ok(peak(m.torque) <= 1, `${mode} ${m.name}: joint torque ${peak(m.torque)}`);
    }
    return [a.paced.duration, b.paced.duration];
  },
  async 'bin-picking'() {
    const { createPlanner } = await import('../bin-picking/planner-core.js');
    const p = createPlanner({ vegam, vamp, limits: DEFAULT_LIMITS });
    const src = TOTES.source, dst = TOTES.target;
    const qStart = p.solveIk([src.center[0] + 0.05, src.center[1] - 0.04, src.top + 0.08], [0, 0, -1], HOME, { requireValid: false });
    const req = { qStart, carry: { height: 0.1 }, drop: [dst.center[0], dst.center[1], dst.top + 0.35],
      next: { point: [src.center[0] - 0.1, src.center[1] + 0.06, src.top + 0.05], normal: [0.2, 0, 0.98] } };
    let out;
    for (const [name, settings] of [['blended', {}], ['rest-to-rest', { blend: false }], ['stop at release', { flyBy: false }]]) {
      const geom = p.buildCycle(req, settings);
      const a = p.timeParameterize(geom, settings), b = p.timeParameterize(geom, { ...settings, planner });
      holds(b, DEFAULT_LIMITS, `bin-picking ${name}`);
      assert.equal(b.collisions, 0, `bin-picking ${name} collision`);
      assert.ok(b.tRelease > 0 && b.tRelease < b.duration, `bin-picking ${name} release at ${b.tRelease}`);
      out ??= [a.duration, b.duration];
    }
    return out;
  },
  async palletizing() {
    const { createPlanner, DEFAULT_SETTINGS } = await import('../palletizing/planner-core.js');
    const { placements, LIMITS } = await import('../palletizing/cell.js');
    const { cellBoxes, caseBox, collision } = await import('../palletizing/collision.js');
    const p = createPlanner({ vegam });
    const s = { ...DEFAULT_SETTINGS, planner };
    const all = placements(s.pattern, s.layers);
    const k0 = p.tuneFixed(DEFAULT_SETTINGS), k = p.tuneFixed(s);
    let out;
    // Placement 8 needs the smaller path deviation to clear the conveyor stop
    for (const pl of all.filter(({ index }) => index % 4 === 0 || index === all.length - 1)) for (const mode of ['fixed', 'max']) {
      const a = p.planCycle(pl, DEFAULT_SETTINGS, mode, k0), b = p.planCycle(pl, s, mode, k);
      const boxes = [...cellBoxes(pl.layer === 0), ...all.slice(0, pl.index).map((c) => caseBox(c, c.layer === pl.layer - 1))];
      const ret = [...cellBoxes(), ...all.slice(0, pl.index + 1).map((c) => caseBox(c))];
      for (const [move, holding, bs] of [[b.carry, true, boxes], [b.ret, false, ret]]) {
        holds(move, LIMITS, `palletizing ${mode} ${pl.index}`);
        for (let i = 0; i < move.t.length; ++i) {
          const c = collision(Array.from(move.q.subarray(i * DOF, (i + 1) * DOF)), holding, bs);
          assert.ok(!c, `palletizing ${mode} ${pl.index}: ${c?.robot} hits ${c?.obstacle}`);
        }
      }
      out ??= [a.cycleTime, b.cycleTime];
    }
    return out;
  },
  async spray() {
    const { createSprayPlanner } = await import('../spray-painting/planner-core.js');
    const p = createSprayPlanner(vegam);
    const a = p.plan(), b = p.plan({ planner });
    holds(b.joint, DEFAULT_LIMITS, 'spray');
    assert.equal(b.joint.passes.length, a.joint.passes.length);
    b.joint.passes.flat().forEach((t, i, all) => assert.ok(!i || t > all[i - 1]));
    assert.ok(Math.abs(b.joint.mean - a.joint.mean) < 0.1 * a.joint.mean, 'mean coating');
    p.delete();
    return [a.joint.duration, b.joint.duration];
  },
  async dispensing() {
    const { pattern, plan } = await import('../adhesive-dispensing/planner.js');
    let out;
    for (const [part, name] of [['glass', 'perimeter'], ['glass', 'inset'], ['gearbox', 'perimeter'], ['gearbox', 'inner']]) {
      const points = pattern(part, name);
      const a = plan(vegam, points, 0.2), b = plan(vegam, points, 0.2, planner);
      assert.ok(b.joint.uniformity >= a.joint.uniformity - 0.05, `${part} ${name}: uniformity ${b.joint.uniformity}`);
      out ??= [a.joint.duration, b.joint.duration];
    }
    return out;
  },
  async welding() {
    const { createPlanner } = await import('../arc-welding/planner-core.js');
    const { collision, cellBoxes } = await import('../arc-welding/collision.js');
    const { LIMITS } = await import('../arc-welding/cell.js');
    const p = createPlanner({ vegam });
    const a = p.plan(p.buildProgram({}), 'joint'), b = p.plan(p.buildProgram({ planner }), 'joint');
    const boxes = cellBoxes();
    holds(b, LIMITS, 'welding');
    let last = 0;
    for (const arc of b.arcs) { assert.ok(arc.on >= last && arc.off > arc.on); last = arc.off; }
    for (let i = 0; i < b.t.length; ++i)
      assert.equal(collision(Array.from(b.q.subarray(i * DOF, (i + 1) * DOF)), boxes), null, `welding collision at ${b.t[i]}`);
    return [a.duration, b.duration];
  },
  async drawing() {
    const { createDrawingPlanner, PEN_JOINT_LIMITS } = await import('../robot-drawing/planner-core.js');
    const p = createDrawingPlanner(vegam);
    const a = p.plan(), b = p.plan({ planner });
    holds(b.jointsOnly, PEN_JOINT_LIMITS, 'drawing');
    return [a.jointsOnly.duration, b.jointsOnly.duration];
  },
  async drilling() {
    const { createDrillingPlanner } = await import('../hole-drilling/planner-core.js');
    const p = createDrillingPlanner(vegam);
    const a = p.plan(), b = p.plan({ planner });
    holds(b.noWrench, { velocity: DEFAULT_LIMITS.velocity, acceleration: [22, 22, 28, 40, 40, 40] }, 'drilling');
    return [a.noWrench.duration, b.noWrench.duration];
  },
  async inspection() {
    const m = await import('../inspection/planner-core.js');
    const p = m.createPlanner({ vegam });
    const { LIMITS, BOARD_TOP } = await import('../inspection/cell.js');
    const tour = p.buildTour();
    const a = p.plan(tour, 'stop', m.DEFAULT_SETTINGS), b = p.plan(tour, 'stop', { ...m.DEFAULT_SETTINGS, planner });
    holds(b, LIMITS, 'inspection');
    for (let i = 0; i < b.t.length; ++i) assert.ok(b.cam[3 * i + 2] > BOARD_TOP + 0.1, 'camera above the board');
    assert.equal(b.captures.length, a.captures.length);
    assert.ok(peak(b.captures.map((c) => c.blur)) < 0.1, 'the camera stops at each capture');
    return [a.duration, b.duration];
  },
};

for (const name of process.argv.length > 2 ? process.argv.slice(2) : Object.keys(demos)) {
  const [toppra3, zuegig] = await demos[name]();
  console.log(`${name}: ${seconds(toppra3)}, with zuegig ${seconds(zuegig)}`);
}
