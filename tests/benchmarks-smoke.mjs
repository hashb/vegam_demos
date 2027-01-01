// Run with node tests/benchmarks-smoke.mjs from the gallery root.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import createVegam from '../wasm/vegam/vegam.js';
import {
  bookshelf, grids, jerkLimit, playbackLoop, replay, sampleIndex, transfer, waypointCounts, waypointReplay,
} from '../benchmarks/web/motion.js';

const vegam = await createVegam();
const read = path => readFileSync(new URL('../benchmarks/' + path, import.meta.url), 'utf8');
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, `${a} differs from ${b}`);
const peak = values => Math.max(...values.map(Math.abs));

// A new frame clock ignores the click time and any time spent paused.
const play = playbackLoop(0, 1);
close(play(1000, 1), 0);
close(play(1200, 1), 0.2);
const resume = playbackLoop(0.2, 1);
close(resume(5000, 1), 0.2);
close(resume(5500, 2), 0.2); // one whole loop
close(resume(9000, 0.25), 0.075); // carry the remainder into the next loop
close(resume(9500, 1, false), 0.575); // disabling looping preserves the current position
assert.equal(resume(10000, 1, false), 1); // finish at the final pose, even after a late frame
const once = playbackLoop(0, 1);
close(once(0, 1, false), 0);
close(once(1100, 1, true), 0.1); // enable looping mid-move
const times = {t: [0, 0.002, 0.004, 0.0041], duration: 0.0041};
assert.equal(sampleIndex(times, -0.01), 0);
assert.equal(sampleIndex(times, 1), 3);

function checkPlayback(samples) {
  const advance = playbackLoop(0, samples.duration);
  for (const now of [0, 16, 32, 1000, 5000, 10000]) {
    const progress = advance(now, 2);
    assert.ok(progress >= 0 && progress < 1);
    const index = sampleIndex(samples, progress);
    assert.ok(Number.isFinite(samples.t[index]));
    assert.ok(Number.isFinite(samples.qddd[6 * index + 5]));
  }
}

const rows = read('ur5e/results/apple-silicon/summary.csv').trim().split('\n').slice(1);
const recordedMoves = new Set();
const recordedToppra3 = new Set();
const recordedZuegig = new Set();
for (const line of rows) {
  const [output, move, engine, n, , , duration] = line.split(',');
  assert.ok(['constant', 'quintic', 'waypoints'].includes(output));
  assert.ok(+n >= 3 && +duration > 0, `invalid summary row: ${line}`);
  if (output === 'constant' && engine === 'vegam') recordedMoves.add(move);
  if (output === 'quintic' && engine === 'vegam_toppra3') recordedToppra3.add(move);
  if (output === 'waypoints' && engine === 'vegam_zuegig') recordedZuegig.add(move);
}
assert.deepEqual([...recordedMoves].sort(), ['cross', 'reach', 'short']);
assert.deepEqual([...recordedToppra3].sort(), ['cross', 'reach', 'short']);
assert.deepEqual([...recordedZuegig].sort(), ['cross', 'reach', 'short']);

// The page adds these up over the moves of one engine and output.
const [checkNames, ...checkRows] = read('ur5e/results/apple-silicon/checks.csv').trim().split('\n').map(line => line.split(','));
assert.equal(checkRows.length, rows.length);
for (const values of checkRows) {
  const row = Object.fromEntries(checkNames.map((name, i) => [name, values[i]]));
  const thirdOrder = ['vegam_toppra3', 'vegam_zuegig'].includes(row.engine);
  assert.equal(row.waypoints, '18');
  // Every engine makes the same move, so the joints travel almost equally far.
  assert.ok(Math.abs(row.displacement_rad / {short: 3.301, cross: 5.527, reach: 6.145}[row.case] - 1) < 0.005);
  for (const name of ['velocity', 'acceleration', 'jerk']) {
    const violations = row[name + '_violations'];
    if (name === 'jerk' && !thirdOrder) assert.equal(violations, '');
    else assert.equal(+violations > 0, +row[`peak_${name}_ratio`] > 1.001, `${row.engine} ${row.case} ${name}`);
    if (thirdOrder) assert.equal(violations, '0');
  }
}

// The tables shown without scripts repeat the recorded results.
const parse = path => {
  const [names, ...lines] = read(path).trim().split('\n').map(line => line.split(','));
  return lines.map(values => Object.fromEntries(names.map((name, i) => [name, values[i]])));
};
const tables = [...read('index.html').matchAll(/<noscript>\s*<table[\s\S]*?<\/noscript>/g)].map(([table]) =>
  [...table.matchAll(/<tr><th scope="row">.*<\/tr>/g)].map(([row]) =>
    [...row.matchAll(/<t[hd][^>]*>([^<]*)</g)].map(cell => cell[1])));
assert.equal(tables.length, 2);
const scenes = parse('results/apple-silicon/scene_retiming/summary.csv');
const jerkOf = (name, method) => +scenes.find(r => r.case === name && r.method === method).j_ratio;
assert.deepEqual(tables[0], [...new Set(scenes.map(r => r.case))].map(name => [
  (name[0].toUpperCase() + name.slice(1)).replaceAll('_', ' '),
  jerkOf(name, 'TOPPRA').toFixed(1) + '×', jerkOf(name, 'TOPPRA3').toFixed(2) + '×',
]));
const speeds = parse('ur5e/results/apple-silicon/scaling.csv');
const checked = parse('ur5e/results/apple-silicon/checks.csv');
const baseline = speeds.find(r => r.engine === 'toppra_python').compute_ms;
assert.deepEqual(tables[1], [
  ['vegam', 'vegam TOPPRA'], ['toppra_cpp_optimized', 'TOPPRA C++ (patched)'], ['toppra_cpp', 'TOPPRA C++'],
  ['toppra_python', 'TOPPRA Python'], ['vegam_toppra3', 'vegam TOPPRA3'], ['vegam_zuegig', 'vegam zuegig'],
].map(([engine, name]) => {
  const row = speeds.find(r => r.engine === engine);
  const violations = checked.filter(r => r.engine === engine).reduce((sum, r) =>
    sum + +r.velocity_violations + +r.acceleration_violations + +r.jerk_violations, 0);
  return [name, ['vegam_toppra3', 'vegam_zuegig'].includes(engine) ? 'Yes' : 'No', (+row.compute_ms).toFixed(3) + ' ms',
    (baseline / row.compute_ms).toFixed(2) + '×', (+row.duration_s).toFixed(3) + ' s', String(violations)];
}));

let count = 0;
for (const move of ['cross', 'reach', 'short']) {
  for (const n of grids) {
    const second = replay(vegam, move, n, false);
    const third = replay(vegam, move, n, true);
    for (const samples of [second, third]) {
      checkPlayback(samples);
      assert.ok(samples.ms >= 0);
      close(samples.t[0], 0);
      close(samples.t[1], 0.002);
      close(samples.t.at(-1), samples.duration);
      for (const key of ['q', 'qd', 'qdd', 'qddd']) {
        assert.equal(samples[key].length, 6 * samples.t.length);
        assert.ok(samples[key].every(Number.isFinite));
      }
    }
    for (let j = 0; j < 6; j++) {
      close(second.q[j], third.q[j]);
      close(second.q.at(j - 6), third.q.at(j - 6));
    }
    assert.ok(peak(second.qddd) > jerkLimit);
    assert.ok(peak(third.qddd) <= jerkLimit);
    count++;
  }
}
assert.equal(count, 3 * grids.length);

// Same default 11-pose inputs solved with the native zuegig (v0.0.7).
const native = { reach: 1.2406253007444352, cross: 1.3866110321911198, short: 0.9605833869534457 };
for (const [move, duration] of Object.entries(native)) {
  const poses = transfer(move);
  for (const n of waypointCounts) {
    const samples = waypointReplay(vegam, move, n);
    checkPlayback(samples);
    assert.ok(samples.ms >= 0);
    if (n === 11) close(samples.duration, duration);
    assert.equal(samples.waypointTimes.length, n);
    close(samples.t.at(-1), samples.duration);
    close(samples.t[1], 0.002);
    assert.ok(peak(samples.qd) <= Math.PI + 1e-6);
    assert.ok(peak(samples.qdd) <= 15 + 1e-6);
    assert.ok(peak(samples.qddd) <= jerkLimit + 1e-6);
    // Reconstruct each pose from the closest 2 ms sample using velocity.
    // With acceleration <= 15 rad/s² the remainder is below 8e-6 rad.
    samples.waypointTimes.forEach((t, i) => {
      const k = i === n - 1 ? samples.t.length - 1 : Math.round(t / 0.002);
      for (let j = 0; j < 6; j++) {
        const q = samples.q[k*6+j] + (t - samples.t[k]) * samples.qd[k*6+j];
        assert.ok(Math.abs(q - poses[i * (40 / (n - 1)) * 6 + j]) < 8e-6);
      }
    });
  }
}

const points = JSON.parse(read('web/bookshelf-small-16.json'));
const second = bookshelf(vegam, points, false);
const third = bookshelf(vegam, points, true);
const wrist = sample => peak(sample.qddd.filter((_, i) => i % 6 === 4)) / jerkLimit;
// Native scene study, bookshelf_small input 16. The step comes from the
// path tangent and solved grid speeds, independent of the jerk plot samples.
assert.equal(second.t.length, 4001);
assert.equal(third.t.length, 4001);
assert.equal(second.step.joint, 4);
close(second.step.time, 1.621844512647061);
close(second.step.magnitude, 8.96204068212206);
close(wrist(second), 57.12014420679063);
assert.ok(wrist(third) <= 1);
close(second.duration, 1.715545111859205);
close(third.duration, 1.7881499320550265);
console.log(`${2 * count} grid replays, ${3 * waypointCounts.length} waypoint replays and both bookshelf trajectories passed.`);
