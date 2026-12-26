import createVegam from '../../wasm/vegam/vegam.js';
import {bookshelf, grids, playbackLoop, replay, sampleIndex, waypointCounts} from './motion.js';
import {comparison, jerkComparison, summary, traces} from './charts.js';

const $ = id => document.getElementById(id);
const time = $('time');
const play = $('play');
const loop = $('loop');
let solver, samples, view, chart, timings, bookshelfPoints;
// Show the transfer on first load, then play the whole move unless scrubbed.
let progress = 0.60, preview = true, playing = false, advance, frame;

const presets = [$('preset'), $('studyPreset')].filter(Boolean);
const activePreset = () => $('preset')?.value || 'fast';
const isStrict = () => activePreset() === 'strict';
const studyRoot = () => isStrict() ? 'results/m4-max/strict' : 'results/m4-max';
const studyLinks = [...document.querySelectorAll('.studies a[href^="results/"]')].map(el => ({
  el,
  study: el.getAttribute('href').split('/')[2],
}));

function paint() {
  const index = sampleIndex(samples, progress);
  view?.pose(samples.q.subarray(6*index, 6*index+6));
  chart.update(index);
  time.value = progress;
  time.style.setProperty('--progress', progress * 100 + '%');
  const elapsed = samples.t[index].toFixed(3) + ' s';
  $('elapsed').value = elapsed;
  time.setAttribute('aria-valuetext', elapsed);
}

function toggle(on) {
  playing = on;
  cancelAnimationFrame(frame);
  play.setAttribute('aria-label', playing ? 'Pause' : progress === 1 ? 'Replay' : 'Play');
  $('playIcon').setAttribute('d', playing ? 'M5 3h5v18H5ZM14 3h5v18h-5Z' : 'M6 3v18l15-9Z');
  if (playing) {
    if (preview || progress === 1) {
      progress = 0;
      paint();
    }
    preview = false;
    advance = playbackLoop(progress, samples.duration);
    frame = requestAnimationFrame(tick);
  }
}
function tick(now) {
  if (!playing) return;
  progress = advance(now, Number($('rate').value), loop.getAttribute('aria-pressed') === 'true');
  paint();
  if (progress === 1) toggle(false);
  else frame = requestAnimationFrame(tick);
}
function scrub(fraction) {
  preview = false;
  progress = Math.min(1, Math.max(0, fraction));
  toggle(false);
  paint();
}
play.onclick = () => toggle(!playing);
loop.onclick = () => {
  const enabled = loop.getAttribute('aria-pressed') !== 'true';
  loop.setAttribute('aria-pressed', String(enabled));
  loop.title = enabled ? 'Disable looping' : 'Enable looping';
};
time.oninput = () => scrub(Number(time.value));
$('traces').onpointerdown = e => {
  if (!chart || play.disabled) return;
  $('traces').setPointerCapture(e.pointerId);
  scrub(chart.seek(e.clientX));
};
$('traces').onpointermove = e => {
  if ($('traces').hasPointerCapture(e.pointerId)) scrub(chart.seek(e.clientX));
};

function redraw() {
  if (!samples) return;
  chart = traces(samples, $('joint').selectedIndex);
  paint();
}
$('joint').onchange = redraw;
new ResizeObserver(redraw).observe($('traces'));

const waypointMode = () => $('solver').value === 'waypoint';
const waypointSlider = $('waypoints');
let worker;

function showReplay(result) {
  samples = result;
  const ver = solver.version ? ' v' + solver.version() : '';
  $('status').textContent = samples.waypointTimes ? `Live WASM${ver} · Experimental` : `Live WASM${ver}`;
  $('status').classList.add('live');
  $('solve').textContent = samples.ms.toFixed(2) + ' ms';
  $('duration').textContent = samples.duration.toFixed(3) + ' s';
  view?.path(samples);
  play.disabled = time.disabled = false;
  redraw();
}

function failed(message) {
  $('status').textContent = 'Solve failed';
  $('liveNote').textContent = message;
}

function run() {
  const waypoint = waypointMode();
  $('grid').parentElement.hidden = waypoint;
  waypointSlider.parentElement.hidden = !waypoint;
  const count = waypointCounts[waypointSlider.value];
  waypointSlider.nextElementSibling.value = count;
  waypointSlider.setAttribute('aria-valuetext', count + ' waypoints');
  waypointSlider.style.setProperty('--progress', 100 * waypointSlider.value / waypointSlider.max + '%');
  if (!solver) return;
  // Cancel stale computations before changing the move or solver.
  worker?.terminate();
  worker = null;
  if (progress === 1) progress = 0;
  toggle(false);
  play.disabled = time.disabled = true;
  $('status').classList.remove('live');
  $('status').textContent = 'Solving…';
  $('solve').textContent = $('duration').textContent = '—';
  const move = $('move').value;
  try {
    if (waypoint) {
      $('liveNote').textContent = 'Experimental · Waypoint Solver chooses the path between ' + count +
        ' poses with fixed joint limits of π rad/s, 15 rad/s² and 200 rad/s³. Vertical guides mark arrivals. Capped at 11 waypoints (21+ currently fails smoothing on Reach and Cross in v0.0.6).';
      worker = new Worker(new URL('./waypoint-worker.js', import.meta.url), {type: 'module'});
      worker.onmessage = ({data}) => {
        worker.terminate();
        worker = null;
        if (data.error) failed(data.error);
        else showReplay(data.result);
      };
      worker.onerror = event => failed(event.message || 'Could not load the waypoint solver.');
      worker.postMessage({move, count});
      return;
    }
    const jerk = $('solver').value === 'TOPPRA3';
    const strict = isStrict();
    const presetNote = strict ? ' Using strict PlanOptions.' : '';
    $('liveNote').textContent = (jerk ?
      'TOPPRA3 limits jerk to ±200 rad/s³. Traces sample the trajectory every 2 ms.' :
      'TOPPRA leaves jerk unconstrained. Jerk is estimated from changes in acceleration at 2 ms intervals.') + presetNote;
    showReplay(replay(solver, move, grids[$('grid').value], jerk, strict));
  } catch (error) {
    failed(error.message);
  }
}
$('move').onchange = $('solver').onchange = waypointSlider.oninput = run;

function renderJerkComparison() {
  if (!solver || !bookshelfPoints) return;
  try {
    const strict = isStrict();
    jerkComparison(bookshelf(solver, bookshelfPoints, false, strict), bookshelf(solver, bookshelfPoints, true, strict));
  } catch (error) {
    $('jerkPlot').textContent = 'Unable to run the scene comparison. ' + error.message;
  }
}

function updateStudyLinks() {
  const root = studyRoot();
  for (const {el, study} of studyLinks) el.href = `${root}/${study}/report.png`;
  const sceneCsv = $('sceneCsvLink');
  if (sceneCsv) sceneCsv.href = `${root}/scene_retiming/summary.csv`;
}

let sceneLoadSeq = 0;
function loadSceneSummary() {
  const seq = ++sceneLoadSeq;
  const root = studyRoot();
  const strict = isStrict();
  summary(`${root}/scene_retiming/summary.csv`).then(rows => {
    if (seq !== sceneLoadSeq) return;
    const second = rows.filter(r => r.method === 'TOPPRA');
    const medians = second.map(r => r.j_ratio);
    const label = strict ? ' (strict preset)' : '';
    $('sceneSummary').textContent = `At this sampling density${label}, TOPPRA’s median peak jerk ranged from ${Math.min(...medians).toFixed(1)}× to ${Math.max(...medians).toFixed(1)}× the limit across seven UR5 scene families.`;
  }).catch(() => {
    if (seq !== sceneLoadSeq) return;
    $('sceneSummary').textContent = strict ?
      'Published scene retiming CSV for the strict preset is not available yet. Run make bench-both PUBLISH=1 to generate it.' :
      'Unable to load scene retiming summary.';
  });
}

function setPreset(value) {
  for (const select of presets) select.value = value;
  updateStudyLinks();
  loadSceneSummary();
  renderJerkComparison();
  if (!waypointMode()) run();
}
for (const select of presets) select.onchange = () => setPreset(select.value);

function recorded() {
  if (timings) comparison(timings);
}
const outputs = [$('output'), $('tradeOutput')];
function setOutput(value) {
  for (const select of outputs) select.value = value;
  recorded();
}
for (const select of outputs) select.onchange = () => setOutput(select.value);
new ResizeObserver(recorded).observe($('scatter'));
const gridSlider = $('grid');
function setGrid(value) {
  gridSlider.value = value;
  gridSlider.style.setProperty('--progress', 100 * value / gridSlider.max + '%');
  gridSlider.setAttribute('aria-valuetext', grids[value] + ' points');
  gridSlider.nextElementSibling.value = grids[value];
  if (!waypointMode()) run();
}
gridSlider.oninput = () => setGrid(gridSlider.value);
updateStudyLinks();
setGrid(gridSlider.value);

summary('ur5e/results/m4-max/scaling.csv').then(rows => {
  timings = rows;
  recorded();
}).catch(error => { $('bars').textContent = error.message; });

loadSceneSummary();

import('./scene.js').then(module => module.createView($('arm'))).then(scene => {
  view = scene;
  $('reset').hidden = false;
  $('reset').onclick = view.reset;
  $('viewHint').textContent = '·  Drag to orbit';
  if (samples) {
    view.path(samples);
    paint();
  }
}).catch(error => {
  console.warn(error);
  $('viewHint').textContent = '·  3D unavailable';
});

try {
  solver = await createVegam();
  run();
  bookshelfPoints = await fetch('web/bookshelf-small-16.json').then(r => r.json());
  renderJerkComparison();
} catch (error) {
  if (!solver) $('status').textContent = 'WebAssembly unavailable';
  $('jerkPlot').textContent = 'Unable to run the scene comparison. ' + error.message;
}
