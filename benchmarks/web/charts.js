import {jerkLimit} from './motion.js';

const engines = {
  vegam: ['vegam (2nd order)', 'blue'],
  toppra_cpp_optimized: ['TOPPRA C++ (patched)', 'teal', 'https://github.com/hashb/toppra/pull/5'],
  toppra_cpp: ['TOPPRA C++', 'purple'],
  toppra_python: ['TOPPRA Python', 'orange'],
  vegam_toppra3: ['vegam (3rd order, TOPPRA3)', 'green'],
  vegam_zuegig: ['vegam (3rd order, zuegig)', 'pink'],
};
// The jerk-limited engines have one output each, shown with either parameterizer.
const ownOutput = {vegam_toppra3: 'quintic', vegam_zuegig: 'waypoints'};
// The rows of the engine speed section, in one bordered group per order.
const shortNames = {vegam: 'vegam TOPPRA', vegam_toppra3: 'vegam TOPPRA3', vegam_zuegig: 'vegam zuegig'};
const rowLabel = ({engine}) => shortNames[engine] ?? engineLabel(engines[engine]);
const orders = [['second', '2nd order', 'no jerk limit'], ['third', '3rd order', 'limits jerk']];
const grouped = (rows, draw) => orders.map(([order, name, note], i) => `<div class="order ${order}">
  <h4><b>${name}</b> ${note}</h4>${rows.filter(row => (row.engine in ownOutput) === (i === 1)).map(draw).join('')}</div>`).join('');
// zuegig has no grid, so its grid_points are the waypoints that its filter keeps.
const waypoints = row => row.engine === 'vegam_zuegig' ? row.grid_points : 41;
// Joint travel over all three moves.
const displacement = (checks, {engine, output}) => checks
  .filter(r => r.engine === engine && r.output === output)
  .reduce((sum, r) => sum + r.displacement_rad, 0).toFixed(2) + ' rad';

function engineLabel([name, , url]) {
  return url ? `<a href="${url}" target="_blank" rel="noopener" title="View the spline patch on GitHub (opens in a new tab)">${name}</a>` : name;
}

const phases = [
  ['Preprocessing', 'preprocessing_ms', 'pre'],
  ['Solving', 'parameterization_ms', 'solve'],
  ['Construction', 'construction_ms', 'construct'],
  ['Sampling', 'postprocessing_ms', 'post'],
];
const $ = id => document.getElementById(id);
const peak = values => Math.max(...values.map(Math.abs));
const label = (x, y, value, anchor = 'middle') =>
  `<text x="${x}" y="${y}" text-anchor="${anchor}">${value}</text>`;
const rule = (x1, y1, x2, y2, cls = 'rule') =>
  `<line class="${cls}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
const path = (values, x, y) => 'M' + values.map((v, i) => x(i).toFixed(2) + ',' + y(v).toFixed(2)).join('L');
const jointValues = (data, joint) => Array.from(data.filter((_, i) => i % 6 === joint));

// Keep the paths static during animation. Move just the cursors and readouts.
export function traces(samples, joint) {
  const channels = [
    ['Velocity', 'qd', 'blue', 'rad/s'],
    ['Acceleration', 'qdd', 'purple', 'rad/s²'],
    ['Jerk', 'qddd', 'orange', 'rad/s³'],
  ];
  const container = $('traces');
  container.innerHTML = channels.map(([title, , color, unit]) => `
    <div class="trace" style="--color:var(--${color})">
      <div class="row"><span>${title}</span><output aria-live="off"><b></b> ${unit}</output></div>
      <svg aria-label="${title} in ${unit}" role="img"></svg>
    </div>`).join('');
  const left = 39, right = container.clientWidth - 8;
  const x = i => left + (right - left) * samples.t[i] / samples.duration;
  const cursors = channels.map(([, key, color], index) => {
    const div = container.children[index], svg = div.querySelector('svg');
    const values = jointValues(samples[key], joint);
    const height = svg.clientHeight - (index === 2 ? 20 : 0);
    const max = Number(peak(values).toPrecision(2)) || 1;
    const y = v => height / 2 - (height / 2 - 10) * v / max;
    const step = samples.waypointTimes && key === 'qddd';
    const d = step ? 'M' + values.map((v, i) =>
      x(i).toFixed(2) + (i ? 'V' : ',') + y(v).toFixed(2)).join('H') : path(values, x, y);
    let grid = '';
    for (let i = 0; i <= 4; i++) {
      const px = left + (right - left) * i / 4;
      if (!samples.waypointTimes) grid += rule(px, 8, px, height - 8);
      if (index === 2) grid += label(px, height + 12, (samples.duration * i / 4).toFixed(2) + ' s',
        i === 4 ? 'end' : i === 0 ? 'start' : 'middle');
    }
    for (const time of samples.waypointTimes || []) {
      const px = left + (right - left) * time / samples.duration;
      grid += rule(px, 8, px, height - 8);
    }
    for (const v of [max, 0, -max]) {
      grid += rule(left, y(v), right, y(v), v ? 'rule' : 'zero') + label(left - 7, y(v) + 4, v, 'end');
    }
    svg.innerHTML = `${grid}
      <path d="${d}L${right},${y(0)}H${left}Z" fill="var(--${color})" fill-opacity=".09"/>
      <path d="${d}" stroke="var(--${color})" stroke-width="1.8" fill="none" stroke-linejoin="round"/>
      <g><line y1="4" y2="${height-4}" stroke="var(--muted)" stroke-opacity=".65"/>
        <circle r="4.5" fill="var(--${color})" stroke="var(--surface)" stroke-width="2"/></g>`;
    const cursor = svg.querySelector('g'), dot = svg.querySelector('circle'), output = div.querySelector('b');
    return i => {
      cursor.setAttribute('transform', `translate(${x(i)} 0)`);
      dot.setAttribute('cy', y(values[i]));
      output.textContent = Math.abs(values[i]) < 0.005 ? '0.00' : values[i].toFixed(2);
    };
  });
  return {
    seek: clientX => (clientX - container.getBoundingClientRect().left - left) / (right - left),
    update: i => cursors.forEach(update => update(i)),
  };
}

export function jerkComparison(a, b) {
  const series = [a, b].map(sample => jointValues(sample.qddd, 4).map(v => v / jerkLimit));
  const [first, second] = series.map(peak);
  $('finding').innerHTML = `TOPPRA’s largest acceleration step was <strong>${a.step.magnitude.toFixed(2)} rad/s²</strong> on Wrist 2 at ${a.step.time.toFixed(3)} s.
    TOPPRA3 kept jerk within ±${jerkLimit} rad/s³ and took ${Math.round(1000 * (b.duration - a.duration))} ms longer on this move.`;
  $('peaks').innerHTML = `<span style="--color:var(--orange)">TOPPRA estimated peak <b>${first.toFixed(1)}×</b></span>
    <span style="--color:var(--blue)">TOPPRA3 peak <b>${second.toFixed(3)}×</b></span><span>Limit ±${jerkLimit} rad/s³</span>`;
  const plot = $('jerkPlot');
  plot.innerHTML = '<svg></svg>';
  const svg = plot.firstChild;
  function draw() {
    const zoom = $('zoom').value === 'limit';
    const ticks = zoom ? [-2, -1, 0, 1, 2] : [-80, -10, -1, 0, 1, 10, 80];
    // Linear inside the band, logarithmic outside so the smaller series stays visible.
    const transform = v => zoom || Math.abs(v) <= 1 ? v : Math.sign(v) * (1 + Math.log10(Math.abs(v)));
    const left = 46, right = svg.clientWidth - 12, bottom = svg.clientHeight - 32, top = 32;
    const x = t => left + t / 2 * (right - left);
    const y = v => (bottom + top - transform(v) / transform(ticks.at(-1)) * (bottom - top)) / 2;
    let html = label(0, 12, zoom ? 'Jerk / limit · linear, peaks clipped' : 'Jerk / limit · log scale beyond ±1×', 'start');
    html += `<rect x="${left}" y="${y(1)}" width="${right-left}" height="${y(-1)-y(1)}" fill="var(--green)" opacity=".09"/>`;
    for (const v of ticks) {
      html += label(left-8, y(v)+4, v+'×', 'end') + (Math.abs(v) === 1 ?
        `<path d="M${left} ${y(v)}H${right}" stroke="var(--green)" stroke-dasharray="5 4"/>`
        : rule(left, y(v), right, y(v), v ? 'rule' : 'zero'));
    }
    for (let t = 0; t <= 2; t += right < 450 ? 0.5 : 0.25) {
      html += label(x(t), bottom+23, t+' s') + rule(x(t), top, x(t), bottom);
    }
    html += `<clipPath id="window"><rect x="${left}" y="${top}" width="${right-left}" height="${bottom-top}"/></clipPath>`;
    series.forEach((values, i) => {
      const data = i ? b : a;
      html += `<path clip-path="url(#window)" stroke="var(--${i ? 'blue' : 'orange'})" stroke-width="${i ? 2 : 1.35}"
        fill="none" stroke-linejoin="round" d="${path(values, k => x(data.t[k]), y)}"/>`;
    });
    if (!zoom) {
      const idx = series[0].findIndex(v => Math.abs(v) === first);
      const px = x(a.t[idx]), py = y(series[0][idx]);
      html += `<circle cx="${px}" cy="${py}" r="4" fill="var(--orange)"/>` +
        label(px - 10, py + (py > bottom/2 ? -6 : 6), first.toFixed(1) + '×', 'end');
    }
    svg.innerHTML = html;
  }
  new ResizeObserver(draw).observe(plot);
  $('zoom').onchange = draw;
}

// Both checked-in summaries contain unquoted scalar fields.
export async function summary(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Cannot load ${url}`);
  const [header, ...rows] = (await response.text()).trim().split(/\r?\n/);
  const names = header.split(',');
  return rows.map(row => Object.fromEntries(row.split(',').map((v, i) =>
    [names[i], v !== '' && Number.isFinite(Number(v)) ? Number(v) : v])));
}

// Violations of one engine over all moves, by limit order.
const limits = ['velocity', 'acceleration', 'jerk'];
function violations(checks, {engine, output}) {
  const own = checks.filter(r => r.engine === engine && r.output === output);
  const counts = limits.map(name => own.reduce((sum, r) => sum + (r[name + '_violations'] || 0), 0));
  const found = limits.map((name, i) => counts[i] && `${counts[i]} ${name}`).filter(Boolean);
  if (!found.length) return {text: 'No limit violations', title: ''};
  const worst = limits.map((name, i) => {
    if (!counts[i]) return '';
    const over = 100 * (Math.max(...own.map(r => r['peak_' + name + '_ratio'])) - 1);
    return `${name[0].toUpperCase() + name.slice(1)} up to ${over.toFixed(1)}% over its limit`;
  }).filter(Boolean);
  return {text: 'Over limit: ' + found.join(', '), title: worst.join('. ')};
}

function motions(rows, checks) {
  const longest = Math.max(...rows.map(r => r.duration_s));
  $('motions').innerHTML = grouped(rows, row => {
    const {text, title} = violations(checks, row);
    return `<div class="bar">
      <div class="row"><span>${rowLabel(row)}</span><strong>${row.duration_s.toFixed(3)} s</strong></div>
      <div class="track"><i style="width:${100*row.duration_s/longest}%"></i></div>
      <div class="parts${title ? ' over' : ''}" title="${title}">${text}</div></div>`;
  });
}

function bars(rows, checks) {
  const baseline = rows.find(r => r.engine === 'toppra_python').compute_ms;
  const best = Math.min(...rows.map(r => r.compute_ms));
  $('bars').innerHTML = grouped(rows, row => {
    const [name] = engines[row.engine];
    const ratio = baseline / row.compute_ms;
    const text = ratio === 1 ? '1× baseline' : ratio > 1 ? ratio.toFixed(2)+'× faster' : (1/ratio).toFixed(2)+'× slower';
    return `<div class="bar">
      <div class="row"><span>${rowLabel(row)}</span><strong>${text}</strong></div>
      <div class="track" title="${ratio === 1 ? name : text + ' than baseline TOPPRA Python'}"><i style="width:${100*best/row.compute_ms}%"></i></div>
      <div class="parts">${waypoints(row)} waypoints · ${displacement(checks, row)} · ${row.compute_p10_ms.toFixed(3)}–${row.compute_p90_ms.toFixed(3)} ms</div></div>`;
  });
  $('phases').innerHTML = phases.map(([label, , color]) =>
    `<span style="--color:var(--${color})">${label}</span>`).join('');
  const stock = rows.find(r => r.engine === 'toppra_cpp');
  const construction = stock.output === 'cubic' ? 'fit the cubic spline' : 'construct the constant-acceleration trajectory';
  $('phaseNote').textContent = `Stock TOPPRA C++ took ${stock.parameterization_ms.toFixed(3)} ms to solve for path speeds and ${stock.construction_ms.toFixed(3)} ms to ${construction}.`;
  $('stacks').innerHTML = grouped(rows, row => {
    const total = phases.reduce((sum, [, key]) => sum + row[key], 0);
    const pieces = phases.map(([label, key, color]) => {
      const value = row[key].toFixed(3);
      return `<i title="${label} · ${value} ms" style="--color:var(--${color});width:${100*row[key]/total}%"></i>`;
    });
    return `<div class="bar">
      <div class="row"><span>${rowLabel(row)}</span><strong>${row.compute_ms.toFixed(3)} ms</strong></div>
      <div class="track">${pieces.join('')}</div>
      <div class="parts">${phases.map(([label, key, color]) => `<span style="--color:var(--${color})" title="${label}">${row[key].toFixed(3)} ms</span>`).join('')}</div></div>`;
  });
}

export function comparison(data, checks) {
  const type = $('output').value;
  const rows = Object.keys(engines)
    .map(engine => data.find(r => r.engine === engine && r.output === (ownOutput[engine] ?? type)))
    .filter(Boolean);
  bars(rows, checks);
  motions(rows, checks);
  const v2 = rows.find(r => r.engine === 'vegam');
  const v3 = rows.find(r => r.engine === 'vegam_toppra3');
  const zuegig = rows.find(r => r.engine === 'vegam_zuegig');
  $('tradeText').textContent = v2 && v3 && zuegig
    ? `Second-order vegam solves in ${v2.compute_ms.toFixed(3)} ms (median duration ${v2.duration_s.toFixed(3)} s); third-order TOPPRA3 enforces ±${jerkLimit} rad/s³ jerk limits in ${v3.compute_ms.toFixed(3)} ms (median duration ${v3.duration_s.toFixed(3)} s). zuegig has the same limits and passes through ${zuegig.grid_points} of the 41 waypoints, but chooses the motion between them. It takes ${zuegig.compute_ms.toFixed(3)} ms for a shorter motion (median duration ${zuegig.duration_s.toFixed(3)} s).`
    : 'Each point shows the median compute time and trajectory duration on each library’s default auto-proposed grid.';
  $('tradeTitle').textContent = $('output').selectedOptions[0].text + ' + TOPPRA3 and zuegig';
  $('engines').innerHTML = Object.values(engines).map(engine =>
    `<span style="--color:var(--${engine[1]})">${engineLabel(engine)}</span>`).join('');
  const plot = $('scatter');
  plot.innerHTML = '<svg></svg>';
  const svg = plot.firstChild;
  const left = 46, right = plot.clientWidth-15, bottom = svg.clientHeight-49, top = 28;
  const ticks = [0.1, 0.2, 0.5, 1, 2, 5];
  const x = v => left + (right-left) * Math.log(v/0.09) / Math.log(ticks.at(-1)*1.2/0.09);
  const yMin = 1.20, yMax = 1.65;
  const y = v => bottom - (bottom-top)*(v-yMin)/(yMax-yMin);
  let html = label(0, 12, 'Motion duration (s)', 'start') + label((left+right)/2, bottom+44, 'Compute time (ms) · log scale');
  for (const v of ticks) html += rule(x(v), top, x(v), bottom) + label(x(v), bottom+20, v);
  for (const v of [1.20, 1.30, 1.40, 1.50, 1.60]) html += rule(left, y(v), right, y(v)) + label(left-8, y(v)+4, v.toFixed(2), 'end');
  const details = r => ` · ${waypoints(r)} waypoints · ${displacement(checks, r)} · ${r.compute_ms.toFixed(3)} ms compute · ${r.duration_s.toFixed(5)} s motion`;
  function inspect(r) {
    $('inspection').innerHTML = engineLabel(engines[r.engine]);
    $('inspection').append(details(r));
  }
  for (const r of rows) {
    const color = 'var(--'+engines[r.engine][1]+')';
    const cx = x(r.compute_ms), cy = y(r.duration_s);
    html += `<circle cx="${cx}" cy="${cy}" r="6" tabindex="0"
      aria-label="${engines[r.engine][0]}${details(r)}" fill="${color}" stroke="var(--surface)" stroke-width="2"/>`;
  }
  svg.innerHTML = html;
  if (rows[0]) inspect(rows[0]);
  svg.querySelectorAll('circle').forEach((dot, i) => {
    dot.onpointerenter = dot.onfocus = dot.onclick = () => inspect(rows[i]);
  });
}
