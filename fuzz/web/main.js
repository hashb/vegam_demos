import createVegam from '../../wasm/vegam/vegam.js';
import { renderHistogram, renderScatter, renderTraces } from './charts.js';
import { buildPythonReproducer, replaySpecimen } from './replay.js';

const $ = (id) => document.getElementById(id);

let summary = null;
let specimens = [];
let specById = new Map();
let wasmVegam = null;
let currentSpecimen = null;
let currentSpecimenKey = null;
let currentWasmResult = null;
let currentDatasetDir = 'results/extended-1m';
let onDemandHealth = null;
let onDemandSpecs = new Map();
let datasetIndex = null;
let navState = { mode: 'curated', family: '', pos: 0, total: 0 };
let failPageCache = new Map();
let loadSeq = 0;
let wasmLoadFailed = false;
let failDialogOffset = 0;
let failDialogTotal = 0;
const FAIL_PAGE_SIZE = 50;
const ONDEMAND_CACHE_MAX = 25;
let sortKey = 'failures';
let sortDir = -1;

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
));

const CHECK_AREAS = [
  {
    id: 'finiteness',
    num: '1',
    title: 'Finiteness & duration',
    desc: 'All evaluated positions, derivatives, and path parameters are finite with valid duration (0 only when stationary).',
    rule: 'finite(q, q̇, q̈, q⃛, s) · T > 0',
    kind: 'oracle',
    tokens: ['invalid_duration', 'non_finite_eval'],
  },
  {
    id: 'endpoint_pos',
    num: '2',
    title: 'Endpoint positions',
    desc: 'Trajectory starts and ends on the exact geometric path endpoints. zuegig also passes through every waypoint.',
    rule: '‖q(0) - q_path(s₀)‖∞, ‖q(T) - q_path(s₁)‖∞ ≤ 1e-7',
    kind: 'oracle',
    tokens: ['boundary_pos', 'output_type_endpoints', 'waypoint_interpolation'],
  },
  {
    id: 'boundary_vel',
    num: '3',
    title: 'Rest-to-rest boundary velocities',
    desc: 'Joint velocity starts and finishes at rest.',
    rule: '‖q̇(0)‖∞, ‖q̇(T)‖∞ ≤ 1e-4',
    kind: 'oracle',
    tokens: ['boundary_vel'],
  },
  {
    id: 'boundary_acc',
    num: '4',
    title: 'Zero terminal acceleration (TOPPRA3)',
    desc: 'Verifies smooth start/stop when zero_end_acceleration is enabled (stop-vibration issues).',
    rule: '‖q̈(0)‖∞, ‖q̈(T)‖∞ ≤ 1e-2 (abs or rel)',
    kind: 'oracle',
    tokens: ['boundary_acc'],
  },
  {
    id: 'kinematic_limits',
    num: '5',
    title: 'Dense kinematic limits (v / a / j)',
    desc: 'Velocity, acceleration, and TOPPRA3 jerk stay within symmetric, asymmetric, or path-varying scale(s) bounds.',
    rule: 'max_ratio(q̇, q̈, q⃛) ≤ 1.005 (2,001 pts near limit)',
    kind: 'oracle',
    tokens: ['vel_limit', 'acc_limit', 'jerk_limit'],
  },
  {
    id: 'tick_realizability',
    num: '6',
    title: 'Controller-tick realizability',
    desc: 'Finite-difference derivatives at 1 ms / 4 ms controller ticks stay within declared bounds.',
    rule: 'fd_v, fd_a ≤ 1.02 · fd_j ≤ 1.05',
    kind: 'oracle',
    tokens: ['fd_vel_tick', 'fd_acc_tick', 'fd_jerk_tick', 'sample_at_cycle_error'],
  },
  {
    id: 'tool_torque',
    num: '7',
    title: 'Tool, torque & path adherence',
    desc: 'Analytical 6/7-DOF Cartesian tool norms, 2/3-DOF Newton-Euler torque & torque rate, and 7-DOF adherence to q(s).',
    rule: 'tool/τ/τ̇ ratio ≤ 1.02 · path err ≤ 1e-7',
    kind: 'oracle',
    tokens: ['tool_vel_limit', 'tool_acc_limit', 'tool_jerk_limit', 'torque_limit', 'torque_rate_limit', 'path_adherence', 'path_deviation_limit'],
  },
  {
    id: 'position_bounds',
    num: '8',
    title: 'Joint position bounds',
    desc: 'Bounded BlendedPath and smooth_path trajectories stay inside [lower_bound, upper_bound].',
    rule: 'lb - 1e-6 ≤ q(t) ≤ ub + 1e-6',
    kind: 'oracle',
    tokens: ['position_bound'],
  },
  {
    id: 'monotonicity_lookup',
    num: '9',
    title: 'Monotonicity & inverse lookup',
    desc: 'Knot arrival times and s(t) stay non-decreasing and time_at_path_position round-trips accurately.',
    rule: 'Δt ≥ 0, Δs ≥ 0 · |s(t(s_k)) - s_k| ≤ max(1e-4·L, 1e-6)',
    kind: 'oracle',
    tokens: ['non_monotonic_times', 'non_monotonic_s', 'inverse_lookup_bounds', 'inverse_lookup_error', 'waypoint_time_bounds', 'waypoint_times_size'],
  },
  {
    id: 'cycle_target_inv',
    num: '10',
    title: 'Cycle quantization, target T & invariance',
    desc: 'Exact integer cycle_time ticks, target-duration (SD) accuracy, scaling invariance, and limit monotonicity.',
    rule: '|T/dt - round(T/dt)| ≤ 1e-6 · |T - T*| ≤ max(1e-3·T*, 1e-4)',
    kind: 'oracle',
    tokens: ['cycle_quantize', 'target_duration_mismatch', 'scaling_invariance', 'limit_monotonicity', 'reparam_invariance', 'output_type_duration', 'toppra3_faster_than_toppra'],
  },
  {
    id: 'motion_quality',
    num: 'Q',
    title: 'Motion quality (C++ suite)',
    desc: 'No detours, backward motion, or repeated speed changes, and no motion that is much slower than a simple reference.',
    rule: 'e.g. zuegig T ≤ 1.65 · T(TOPPRA3) + 0.1 s',
    kind: 'oracle',
    tokens: ['arc_length_bloat', 'blended_arc_bloat', 'tool_arc_bloat', 'speed_chatter', 'resampling_chatter', 'resampling_invariance', 'dense_reversal', 'collinear_reversal', 'collinear_deviation', 'collinear_slowdown', 'polygon_slowdown', 'slower_than_stop_all', 'discontinuity', 'toppra3_slowdown', 'zuegig_vs_toppra3_slowdown', 'zuegig_resample_slowdown', 'zuegig_resample_reversal'],
  },
  {
    id: 'solver_convergence',
    num: 'S',
    title: 'Solver convergence (feasible paths)',
    desc: 'Feasible paths should return ReturnCode::OK without failing jerk refinement or the forward pass.',
    rule: 'status == OK on feasible inputs',
    kind: 'solver',
    tokens: [],
  },
  {
    id: 'construction_safety',
    num: 'E',
    title: 'Construction & exception safety',
    desc: 'Tracks unhandled exceptions thrown during path construction or solving (e.g. near-duplicate BlendedWaypoints).',
    rule: '0 unexpected C++ / Python exceptions',
    kind: 'exception',
    tokens: [],
  },
];

const pillClass = (outcome) => {
  if (outcome === 'PASS') return 'ok';
  if (outcome === 'EXPECTED_REJECT') return 'reject';
  if (outcome === 'SOLVER_FAIL') return 'warn';
  if (outcome === 'EXCEPTION') return 'exc';
  return 'fail';
};

function jumpToFamilyFailures(familyId) {
  const sel = $('specFilter');
  const failVal = `fail:${familyId}`;
  const famVal = `fam:${familyId}`;
  if (onDemandHealth?.ok && Array.from(sel.options).some((o) => o.value === failVal)) {
    sel.value = failVal;
    applyFilterSelection();
  } else if (Array.from(sel.options).some((o) => o.value === famVal)) {
    sel.value = famVal;
    applyFilterSelection();
    if (!onDemandHealth?.ok) {
      const famList = filteredSpecimens();
      const firstFail = famList.find((s) => s.outcome !== 'PASS' && s.outcome !== 'EXPECTED_REJECT');
      if (firstFail) {
        $('specSelect').value = firstFail.id;
        selectSpecimen(firstFail.id);
      }
    }
  }
  $('inspector').scrollIntoView({ behavior: 'smooth' });
}

function matchReasonToArea(reason) {
  if (reason.startsWith('SOLVER_FAIL:')) return 'solver_convergence';
  if (reason.startsWith('EXCEPTION:')) return 'construction_safety';
  const payload = reason.includes(':') ? reason.split(':').slice(1).join(':') : reason;
  const checks = payload.split(',').map((s) => s.trim()).filter(Boolean);
  const ids = [];
  for (const ch of checks) {
    const area = CHECK_AREAS.find((a) => a.tokens.includes(ch));
    if (area && !ids.includes(area.id)) ids.push(area.id);
  }
  return ids.length ? ids : null;
}

function renderChecksAndHotspots() {
  const fams = summary.families || [];
  const t = summary.totals || {};

  // 1. Hotspots panel (families with failures)
  const failingFams = fams
    .filter((f) => f.solver_fail + f.oracle_fail + f.exception > 0)
    .sort((a, b) => (b.solver_fail + b.oracle_fail + b.exception) - (a.solver_fail + a.oracle_fail + a.exception));
  const cleanCount = fams.length - failingFams.length;

  const hp = $('hotspotsPanel');
  if (!failingFams.length) {
    hp.innerHTML = `<div class="hotspots-head" style="margin-bottom:0"><div><h3>Failure hotspots</h3><p>All ${fams.length} families passed 100.00% of cases in this dataset.</p></div><span class="pill ok">0 failures</span></div>`;
  } else {
    const cardsHtml = failingFams.map((f) => {
      const totalF = f.solver_fail + f.oracle_fail + f.exception;
      const cls = f.oracle_fail > 0 ? '' : (f.solver_fail > 0 ? 'warn' : 'exception');
      const noteMap = new Map((f.failure_notes || []).map((n) => [n.reason, n]));
      const reasonPills = (f.top_failure_reasons || []).map((r) => {
        const pcls = r.reason.startsWith('ORACLE_FAIL:') ? 'fail' : (r.reason.startsWith('SOLVER_FAIL:') ? 'warn' : 'exc');
        const note = noteMap.get(r.reason);
        const label = note?.label || r.reason.replace(/^ORACLE_FAIL:/, '').replace(/^SOLVER_FAIL:/, '').replace(/^EXCEPTION:/, 'exc:');
        return `<span class="pill ${pcls}" title="${esc(r.reason)}">${esc(label)} · ${r.count.toLocaleString()}</span>`;
      }).join('');
      const notesHtml = (f.failure_notes || []).length
        ? `<div class="hotspot-notes">${f.failure_notes.map((n) =>
            `<div><strong>${esc(n.label)}:</strong> ${esc(n.plain_english)}</div>`,
          ).join('')}</div>`
        : '';
      const maxR = Math.max(f.worst_v_ratio || 0, f.worst_a_ratio || 0, f.worst_j_ratio || 0);
      return `
        <div class="hotspot-card ${cls}">
          <div class="hotspot-top">
            <strong>${esc(f.name)}</strong>
            <span>${totalF.toLocaleString()} / ${f.cases.toLocaleString()} (${f.pass_rate_pct.toFixed(2)}%)</span>
          </div>
          <div class="hotspot-reasons">${reasonPills}</div>
          ${notesHtml}
          <div class="hotspot-foot">
            <span>${maxR > 1.005 ? `worst ratio ${maxR.toFixed(3)}` : `${f.solver_fail} solver · ${f.oracle_fail} oracle · ${f.exception} exc`}</span>
            <button type="button" data-hotspot-fam="${esc(f.id)}">Inspect failures</button>
          </div>
        </div>`;
    }).join('');
    hp.innerHTML = `
      <div class="hotspots-head">
        <div>
          <h3>Failure hotspots (${failingFams.length} of ${fams.length} families)</h3>
          <p>Only these families recorded failures; the other ${cleanCount} families passed 100.00% across all ${fams.filter((f) => f.solver_fail + f.oracle_fail + f.exception === 0).reduce((s, f) => s + f.cases, 0).toLocaleString()} cases.</p>
        </div>
        <span class="pill ok">${cleanCount} / ${fams.length} clean</span>
      </div>
      <div class="hotspots-grid">${cardsHtml}</div>`;
    hp.querySelectorAll('[data-hotspot-fam]').forEach((btn) => {
      btn.addEventListener('click', () => jumpToFamilyFailures(btn.dataset.hotspotFam));
    });
  }

  // 2. Check-area cards with live failure aggregation
  const stats = new Map(CHECK_AREAS.map((a) => [a.id, { count: 0, byFam: new Map(), reasons: new Set() }]));
  for (const f of fams) {
    for (const r of (f.top_failure_reasons || [])) {
      const m = matchReasonToArea(r.reason);
      const targets = Array.isArray(m) ? m : (m ? [m] : []);
      for (const id of targets) {
        const st = stats.get(id);
        st.count += r.count;
        st.byFam.set(f.id, { name: f.name, count: (st.byFam.get(f.id)?.count || 0) + r.count });
        const shortLabel = r.reason.split(':').slice(1).join(':') || r.reason;
        st.reasons.add(shortLabel);
      }
    }
  }

  const grid = $('checksGrid');
  grid.innerHTML = CHECK_AREAS.map((a) => {
    const st = stats.get(a.id);
    const hasFail = st.count > 0;
    const cardCls = hasFail ? (a.kind === 'solver' ? 'has-warn' : (a.kind === 'exception' ? 'has-exc' : 'has-fail')) : '';
    const badgeCls = hasFail ? (a.kind === 'solver' ? 'warn' : (a.kind === 'exception' ? 'exc' : 'fail')) : 'ok';
    const badgeText = hasFail ? `${st.count.toLocaleString()} fail${st.count === 1 ? '' : 's'}` : '0 fails';
    const famButtons = hasFail
      ? [...st.byFam.entries()].map(([fid, info]) =>
          `<button type="button" class="pill ${badgeCls}" data-check-fam="${esc(fid)}" title="Open failing specimens in ${esc(info.name)}">${esc(info.name)} (${info.count.toLocaleString()}) →</button>`,
        ).join('') + [...st.reasons].slice(0, 3).map((lbl) => `<span class="pill">${esc(lbl)}</span>`).join('')
      : `<span class="pill ok">Passed in all families</span>`;
    return `
      <article class="check-card ${cardCls}">
        <div class="check-top">
          <strong>${esc(a.num)}. ${esc(a.title)}</strong>
          <span class="pill ${badgeCls}">${esc(badgeText)}</span>
        </div>
        <div class="check-desc">${esc(a.desc)}</div>
        <div class="check-rule">${esc(a.rule)}</div>
        <div class="check-affected">${famButtons}</div>
      </article>`;
  }).join('');

  grid.querySelectorAll('[data-check-fam]').forEach((btn) => {
    btn.addEventListener('click', () => jumpToFamilyFailures(btn.dataset.checkFam));
  });

  // 3. Outcome categories legend with live counts
  const outcomes = [
    { key: 'PASS', cls: 'ok', count: t.passed || 0, text: 'Feasible input solved OK and passed all 10 oracle checks.' },
    { key: 'EXPECTED_REJECT', cls: 'reject', count: t.expected_reject || 0, text: 'Invalid or infeasible short input cleanly rejected with a message.' },
    { key: 'SOLVER_FAIL', cls: 'warn', count: t.solver_fail || 0, text: 'Feasible input returned non-OK (e.g. jerk refinement / forward pass).' },
    { key: 'ORACLE_FAIL', cls: 'fail', count: t.oracle_fail || 0, text: 'Solver returned OK, but an oracle invariant failed (e.g. overshoot, tick drift).' },
    { key: 'EXCEPTION', cls: 'exc', count: t.exception || 0, text: 'Unhandled exception thrown during path construction or planning.' },
  ];
  $('outcomesLegend').innerHTML = outcomes.map((o) => `
    <div class="outcome-item">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px">
        <span class="pill ${o.cls}">${esc(o.key)}</span>
        <strong>${o.count.toLocaleString()}</strong>
      </div>
      <span>${esc(o.text)}</span>
    </div>`).join('');
}

function renderKPIs() {
  const m = summary.meta;
  const t = summary.totals;
  const fails = t.solver_fail + t.oracle_fail + t.exception;
  const worstRatio = Math.max(t.worst_v_ratio || 0, t.worst_a_ratio || 0, t.worst_j_ratio || 0);
  const presetLabel = m.planner === 'toppra3' ? ` (TOPPRA3, ${m.preset} options)`
    : (m.planner === 'zuegig' ? ' (zuegig)' : (m.preset ? ` (${m.preset} options)` : ''));
  $('heroIntro').textContent =
    `vegam v${m.vegam_version}${presetLabel} tested on ${m.total_cases.toLocaleString()} seeded cases across ` +
    `${m.total_families} issue-driven families grounded in ${m.total_issues} verified bugs from ` +
    `${m.total_repos} robotics repositories (${m.elapsed_s}s, ${Math.round(m.cases_per_sec).toLocaleString()} cases/s).`;

  const cards = [
    { label: 'Total cases', value: m.total_cases.toLocaleString(), sub: `${m.total_families} families · ${m.platform}`, cls: '' },
    { label: 'Pass rate', value: `${t.pass_rate_pct.toFixed(2)}%`, sub: `${t.passed.toLocaleString()} pass · ${t.expected_reject.toLocaleString()} expected reject`, cls: t.pass_rate_pct >= 99 ? 'ok' : (t.pass_rate_pct >= 95 ? 'warn' : 'fail') },
    { label: 'Failures', value: fails.toLocaleString(), sub: `${t.solver_fail} solver · ${t.oracle_fail} oracle · ${t.exception} exc`, cls: fails === 0 ? 'ok' : (t.oracle_fail > 0 ? 'fail' : 'warn') },
    { label: 'Solve latency', value: `${(t.median_solve_ms ?? 0).toFixed(2)} ms`, sub: `p95 ${(t.p95_solve_ms ?? 0).toFixed(2)} ms · max ${(t.max_solve_ms ?? 0).toFixed(1)} ms`, cls: '' },
    { label: 'Worst v / a / j', value: worstRatio ? worstRatio.toFixed(3) : '—', sub: `v ${(t.worst_v_ratio ?? 0).toFixed(3)} · a ${(t.worst_a_ratio ?? 0).toFixed(3)} · j ${(t.worst_j_ratio ?? 0).toFixed(3)}`, cls: worstRatio > 1.005 ? 'fail' : 'ok' },
    { label: 'Repos & issues', value: `${m.total_repos} / ${m.total_issues}`, sub: `vegam v${m.vegam_version} · seed ${m.base_seed}`, cls: '' },
  ];
  $('kpis').innerHTML = cards.map((c) =>
    `<div class="kpi"><span>${esc(c.label)}</span><strong class="${c.cls}">${esc(c.value)}</strong><small>${esc(c.sub)}</small></div>`,
  ).join('');
}

function populateRepoFilter() {
  const sel = $('repoFilter');
  sel.innerHTML = '<option value="all">All 12 repositories</option>' +
    summary.repos.map((r) => `<option value="${esc(r.id)}">${esc(r.id)} (${r.issue_count})</option>`).join('');
}

function renderFamilies() {
  const q = $('famSearch').value.trim().toLowerCase();
  const repoFilter = $('repoFilter').value;
  const outFilter = $('outcomeFilter').value;

  let rows = [...summary.families];
  if (repoFilter !== 'all') rows = rows.filter((f) => f.repos.includes(repoFilter));
  if (outFilter === 'failing') rows = rows.filter((f) => f.solver_fail + f.oracle_fail + f.exception > 0);
  if (outFilter === 'perfect') rows = rows.filter((f) => f.solver_fail + f.oracle_fail + f.exception === 0);
  if (q) {
    rows = rows.filter((f) =>
      f.name.toLowerCase().includes(q) ||
      f.id.toLowerCase().includes(q) ||
      f.description.toLowerCase().includes(q) ||
      f.issues.some((it) => it.id.toLowerCase().includes(q) || it.title.toLowerCase().includes(q)),
    );
  }

  const getVal = (f) => {
    if (sortKey === 'failures') return f.solver_fail + f.oracle_fail + f.exception;
    if (sortKey === 'pass_rate') return f.pass_rate_pct;
    if (sortKey === 'p95') return f.p95_ms || 0;
    if (sortKey === 'cases') return f.cases;
    if (sortKey === 'ratio') return Math.max(f.worst_v_ratio || 0, f.worst_a_ratio || 0, f.worst_j_ratio || 0);
    return f.name.toLowerCase();
  };
  rows.sort((a, b) => {
    const va = getVal(a);
    const vb = getVal(b);
    if (va < vb) return -1 * sortDir;
    if (va > vb) return 1 * sortDir;
    return a.name.localeCompare(b.name);
  });

  const tbody = $('famRows');
  tbody.innerHTML = rows.map((f) => {
    const tot = Math.max(1, f.cases);
    const seg = (n, col) => n > 0 ? `<i style="width:${(100 * n) / tot}%;background:${col}"></i>` : '';
    const bar = seg(f.passed, 'var(--ok)') + seg(f.expected_reject, 'var(--reject)') +
      seg(f.solver_fail, 'var(--warn)') + seg(f.oracle_fail, 'var(--fail)') + seg(f.exception, 'var(--purple)');
    const maxR = Math.max(f.worst_v_ratio || 0, f.worst_a_ratio || 0, f.worst_j_ratio || 0);
    const rCls = maxR > 1.005 ? 'style="color:var(--fail);font-weight:650"' : '';
    const fails = f.solver_fail + f.oracle_fail + f.exception;
    const pills = f.issues.slice(0, 5).map((it) => {
      const shortRepo = it.repo.split('/')[1];
      return `<a class="pill" href="${esc(it.url)}" target="_blank" rel="noopener" title="${esc(it.title)}">${esc(shortRepo)}#${it.number}</a>`;
    }).join('') + (f.issues.length > 5 ? `<span class="pill">+${f.issues.length - 5}</span>` : '');
    const failNote = fails > 0 ? ` · ${fails} fail` : '';
    return `
      <tr>
        <td class="fam-name">
          <strong>${esc(f.name)}</strong>
          <small>${esc(f.description)}</small>
        </td>
        <td><div class="issue-pills">${pills}</div></td>
        <td class="num">${f.cases.toLocaleString()}</td>
        <td>
          <strong>${f.pass_rate_pct.toFixed(2)}%</strong><span style="font-size:11.5px;color:var(--muted)">${failNote}</span>
          <div class="outcome-bar" title="PASS ${f.passed}, REJECT ${f.expected_reject}, SOLVER_FAIL ${f.solver_fail}, ORACLE_FAIL ${f.oracle_fail}, EXC ${f.exception}">${bar}</div>
        </td>
        <td class="num">${f.p50_ms != null ? f.p50_ms.toFixed(2) : '—'} / ${f.p95_ms != null ? f.p95_ms.toFixed(2) : '—'}</td>
        <td class="num" ${rCls}>${maxR > 0 ? maxR.toFixed(3) : '—'}</td>
        <td class="num"><button type="button" data-inspect-fam="${esc(f.id)}">Inspect</button></td>
      </tr>`;
  }).join('');

  tbody.querySelectorAll('[data-inspect-fam]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const famVal = `fam:${btn.dataset.inspectFam}`;
      const sel = $('specFilter');
      if (Array.from(sel.options).some((o) => o.value === famVal)) {
        sel.value = famVal;
      }
      applyFilterSelection();
      $('inspector').scrollIntoView({ behavior: 'smooth' });
    });
  });
}

function renderDistributions() {
  const metric = $('histMetric').value;
  const zoom = $('histZoom').value === 'zoom';
  const labelMap = { v_ratio: 'Velocity ratio', a_ratio: 'Acceleration ratio', j_ratio: 'Jerk ratio' };
  renderHistogram($('histPlot'), summary.histograms[metric][zoom ? 'zoom' : 'full'], {
    label: labelMap[metric],
    zoom,
  });
  renderScatter($('scatterPlot'), summary.scatter_sample || [], {
    logY: $('scatterLog').checked,
    allowAnyClick: Boolean(onDemandHealth?.ok),
    onSelect: (sid) => {
      loadCaseOnDemand(sid, { scroll: true });
    },
  });
  const strip = $('statusStrip');
  const items = Object.entries(summary.status_counts || {});
  strip.innerHTML = '<strong style="font-size:12.5px;margin-right:6px">Statuses:</strong>' +
    items.map(([k, v]) => `<span class="pill ${k === 'OK' ? 'ok' : (k.startsWith('ERR_') ? 'warn' : '')}">${esc(k)}: ${v.toLocaleString()}</span>`).join('');
}

function renderRepos() {
  $('repoGrid').innerHTML = summary.repos.map((r) => {
    const fails = r.solver_fail + r.oracle_fail + r.exception;
    const badgeCls = !r.cases ? '' : fails === 0 ? 'ok' : (r.pass_rate_pct >= 97 ? 'warn' : 'fail');
    const issuesHtml = r.issues.map((it) =>
      `<div class="repo-issue"><a href="${esc(it.url)}" target="_blank" rel="noopener">#${it.number}</a><span>${esc(it.title)}</span></div>`,
    ).join('');
    return `
      <article class="repo-card">
        <h3>
          <a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.id)} ↗</a>
          <span class="pill ${badgeCls}">${r.cases ? `${r.pass_rate_pct.toFixed(1)}%` : 'not in this run'}</span>
        </h3>
        <p>${esc(r.focus)}</p>
        <div class="repo-issues">${issuesHtml}</div>
        <div class="repo-stats">
          <span>${r.issue_count} issues</span>
          <span>${r.families.length} families</span>
          <span>${r.cases.toLocaleString()} cases</span>
          ${fails > 0 ? `<span style="color:var(--fail);margin-left:auto">${fails} fails</span>` : '<span style="color:var(--ok);margin-left:auto">0 fails</span>'}
        </div>
      </article>`;
  }).join('');
}

function populateSpecFilter() {
  const sel = $('specFilter');
  const prevVal = sel.value;
  const dsName = datasetNameFromDir(currentDatasetDir);
  const dsHealth = onDemandHealth?.datasets?.[dsName];
  const fams = summary.families || [];

  if (onDemandHealth?.ok && datasetIndex) {
    const totalCases = datasetIndex.totalCases;
    const failTotal = dsHealth?.failures_indexed ?? fams.reduce((acc, f) => acc + f.solver_fail + f.oracle_fail + f.exception, 0);
    const failingFams = fams.filter((f) => f.solver_fail + f.oracle_fail + f.exception > 0);
    let html = '';
    if (failTotal > 0) {
      html += `<option value="fail_all">All failures (${failTotal.toLocaleString()})</option>`;
    }
    html += `<option value="all">All cases (${totalCases.toLocaleString()})</option>`;
    html += `<option value="curated">Curated highlights (${specimens.length})</option>`;
    if (failingFams.length) {
      html += '<optgroup label="Failures by family">' + failingFams.map((f) => {
        const fc = f.solver_fail + f.oracle_fail + f.exception;
        return `<option value="fail:${esc(f.id)}">${esc(f.name)} — failures (${fc.toLocaleString()})</option>`;
      }).join('') + '</optgroup>';
    }
    html += `<optgroup label="All families (${totalCases.toLocaleString()})">` + fams.map((f) => {
      const fc = f.solver_fail + f.oracle_fail + f.exception;
      const failTag = fc > 0 ? ` · ${fc.toLocaleString()} fail${fc === 1 ? '' : 's'}` : '';
      return `<option value="fam:${esc(f.id)}">${esc(f.name)} (${f.cases.toLocaleString()}${failTag})</option>`;
    }).join('') + '</optgroup>';
    sel.innerHTML = html;
  } else {
    const failCount = specimens.filter((s) => s.outcome !== 'PASS' && s.outcome !== 'EXPECTED_REJECT').length;
    const outCount = specimens.filter((s) => s.outlier || (s.outcome !== 'PASS' && s.outcome !== 'EXPECTED_REJECT')).length;
    sel.innerHTML =
      `<option value="curated">Curated specimens (${specimens.length})</option>` +
      `<option value="failures">Failures & outliers (${outCount})</option>` +
      `<option value="fail_only">Failures only (${failCount})</option>` +
      '<optgroup label="Families (curated)">' + fams.map((f) => {
        const cnt = specimens.filter((s) => s.family === f.id).length;
        return `<option value="fam:${esc(f.id)}">${esc(f.name)} (${cnt})</option>`;
      }).join('') + '</optgroup>';
  }

  if (prevVal && Array.from(sel.options).some((o) => o.value === prevVal)) {
    sel.value = prevVal;
  }
}

function filteredSpecimens() {
  const flt = $('specFilter').value;
  if (flt === 'curated' || flt === 'all') return specimens;
  if (flt === 'failures') return specimens.filter((s) => s.outlier || (s.outcome !== 'PASS' && s.outcome !== 'EXPECTED_REJECT'));
  if (flt === 'fail_only') return specimens.filter((s) => s.outcome !== 'PASS' && s.outcome !== 'EXPECTED_REJECT');
  if (flt.startsWith('fam:')) {
    const fid = flt.slice(4);
    return specimens.filter((s) => s.family === fid);
  }
  return specimens.filter((s) => s.family === flt);
}

function datasetNameFromDir(dir) {
  const d = String(dir || '');
  const extended = d.match(/extended-1m[\w-]*/);
  if (extended) return extended[0];
  if (d.includes('strict')) return 'standard-strict';
  return 'standard';
}

function buildDatasetIndex(sum) {
  const isCpp = String(sum?.meta?.engine || '').includes('C++');
  const engine = isCpp ? 'cpp' : 'py';
  const stride = isCpp ? 10000000 : 100000;
  const baseSeed = Number(sum?.meta?.base_seed ?? 20261221);
  const families = [];
  const byId = new Map();
  let cursor = 0;
  (sum?.families || []).forEach((fam, idx) => {
    const cases = Number(fam.cases || 0);
    const seedStart = Number(fam.seed_start ?? baseSeed + idx * stride);
    const entry = {
      idx,
      id: fam.id,
      cases,
      seedStart,
      seedEnd: seedStart + cases,
      globalStart: cursor,
      globalEnd: cursor + cases,
    };
    families.push(entry);
    byId.set(fam.id, entry);
    cursor += cases;
  });
  return {
    engine,
    stride,
    baseSeed,
    totalCases: Number(sum?.meta?.total_cases || cursor),
    families,
    byId,
  };
}

// The run_case.py options that plan a case the way the active dataset did
function caseFlags() {
  const dataset = datasetNameFromDir(currentDatasetDir);
  const planner = dataset.match(/toppra3|zuegig/);
  return (planner ? ` --planner ${planner[0]}` : '') + (dataset.endsWith('strict') ? ' --preset strict' : '');
}

function formatCaseIdentity(sp) {
  if (sp.case_id) {
    return {
      caseId: sp.case_id,
      engine: sp.engine || sp.case_id.split(':')[0],
      familyIndex: sp.family_index ?? null,
      familyCases: sp.family_cases ?? null,
      globalIndex: sp.global_index ?? null,
      totalCases: sp.total_cases ?? null,
      localCmd: sp.local_cmd || `bash scripts/fuzz.sh case ${sp.case_id}`,
    };
  }
  const eng = datasetIndex?.engine || 'cpp';
  const caseId = `${eng}:${sp.family}:${sp.seed}`;
  const fam = datasetIndex?.byId.get(sp.family);
  let familyIndex = null;
  let globalIndex = null;
  if (fam && sp.seed >= fam.seedStart && sp.seed < fam.seedEnd) {
    familyIndex = sp.seed - fam.seedStart;
    globalIndex = fam.globalStart + familyIndex;
  }
  return {
    caseId,
    engine: eng,
    familyIndex,
    familyCases: fam?.cases ?? null,
    globalIndex,
    totalCases: datasetIndex?.totalCases ?? null,
    localCmd: `bash scripts/fuzz.sh case ${caseId}${caseFlags()}`,
  };
}

function showOnDemandMsg(text, isError = false) {
  const box = $('onDemandMsg');
  if (!box) return;
  if (!text) {
    box.hidden = true;
    box.textContent = '';
    box.className = 'ondemand-note';
    return;
  }
  box.hidden = false;
  box.textContent = text;
  box.className = 'ondemand-note' + (isError ? ' err' : '');
}

function updateNavControls() {
  const posEl = $('casePosLabel');
  const prevBtn = $('casePrevBtn');
  const nextBtn = $('caseNextBtn');
  const randBtn = $('caseRandBtn');
  const listBtn = $('browseFailsBtn');
  const isStream = navState.mode !== 'curated' && Boolean(onDemandHealth?.ok);
  if (posEl) {
    if (navState.total <= 0) {
      posEl.textContent = '—';
    } else if (navState.mode === 'failures') {
      posEl.textContent = `${(navState.pos + 1).toLocaleString()} / ${navState.total.toLocaleString()}`;
    } else {
      posEl.textContent = `#${navState.pos.toLocaleString()} / ${navState.total.toLocaleString()}`;
    }
  }
  if (prevBtn) prevBtn.disabled = !isStream || navState.pos <= 0 || navState.total <= 0;
  if (nextBtn) nextBtn.disabled = !isStream || navState.total <= 0 || navState.pos + 1 >= navState.total;
  if (randBtn) randBtn.disabled = !isStream || navState.total <= 1;
  if (listBtn) listBtn.hidden = !(isStream && navState.mode === 'failures');
}

function updateOnDemandUI() {
  updateNavControls();
}

async function fetchFailuresPageCached(family, pageIdx) {
  const dsName = datasetNameFromDir(currentDatasetDir);
  const key = `${dsName}|${family}|${pageIdx}`;
  if (failPageCache.has(key)) return failPageCache.get(key);
  const params = new URLSearchParams({
    dataset: dsName,
    offset: String(pageIdx * FAIL_PAGE_SIZE),
    limit: String(FAIL_PAGE_SIZE),
  });
  if (family) params.set('family', family);
  const res = await fetch(`/api/fuzz/failures?${params.toString()}`);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  const entry = { total: data.total, items: data.items || [] };
  failPageCache.set(key, entry);
  return entry;
}

async function loadNavPosition(pos) {
  if (!onDemandHealth?.ok) return;
  const maxPos = navState.total > 0 ? navState.total - 1 : 0;
  const targetPos = Math.max(0, Math.min(maxPos, pos));
  navState.pos = targetPos;
  updateNavControls();
  const seq = ++loadSeq;
  showOnDemandMsg('');

  if (navState.mode === 'failures') {
    const pageIdx = Math.floor(targetPos / FAIL_PAGE_SIZE);
    const inPage = targetPos % FAIL_PAGE_SIZE;
    const posEl = $('casePosLabel');
    if (posEl) posEl.textContent = 'Loading…';
    try {
      const page = await fetchFailuresPageCached(navState.family, pageIdx);
      if (seq !== loadSeq) return;
      navState.total = page.total;
      const item = page.items[inPage];
      if (!item) {
        updateNavControls();
        showOnDemandMsg('No failure at this position.', true);
        return;
      }
      await loadCaseOnDemand(item.case_id, { keepNav: true, seq });
    } catch (err) {
      if (seq !== loadSeq) return;
      updateNavControls();
      showOnDemandMsg(`Could not load failure #${targetPos + 1}: ${err.message}`, true);
    }
    return;
  }

  if (navState.mode === 'all') {
    await loadCaseOnDemand(`#${targetPos}`, { keepNav: true, seq });
    return;
  }
  if (navState.mode === 'family' && navState.family) {
    await loadCaseOnDemand(`${navState.family}#${targetPos}`, { keepNav: true, seq });
  }
}

function applyFilterSelection() {
  const flt = $('specFilter').value;
  const isCuratedChoice = !onDemandHealth?.ok || flt === 'curated' || flt === 'failures' || flt === 'fail_only';
  if (isCuratedChoice) {
    $('specSelect').hidden = false;
    $('caseNav').hidden = true;
    navState = { mode: 'curated', family: '', pos: 0, total: 0 };
    updateNavControls();
    populateSpecimens(true);
    return;
  }

  $('specSelect').hidden = true;
  $('caseNav').hidden = false;
  const dsName = datasetNameFromDir(currentDatasetDir);
  const dsHealth = onDemandHealth?.datasets?.[dsName];
  if (flt === 'fail_all') {
    navState = { mode: 'failures', family: '', pos: 0, total: dsHealth?.failures_indexed ?? 0 };
  } else if (flt.startsWith('fail:')) {
    const fid = flt.slice(5);
    const f = (summary.families || []).find((x) => x.id === fid);
    navState = { mode: 'failures', family: fid, pos: 0, total: f ? (f.solver_fail + f.oracle_fail + f.exception) : 0 };
  } else if (flt === 'all') {
    navState = { mode: 'all', family: '', pos: 0, total: datasetIndex?.totalCases ?? 0 };
  } else if (flt.startsWith('fam:')) {
    const fid = flt.slice(4);
    const fam = datasetIndex?.byId.get(fid);
    navState = { mode: 'family', family: fid, pos: 0, total: fam?.cases ?? 0 };
  }
  updateNavControls();
  loadNavPosition(0);
}

function renderSpecSelectOptions(selectedVal) {
  const list = filteredSpecimens();
  const sel = $('specSelect');
  const onDemandList = Array.from(onDemandSpecs.values()).reverse();
  let html = '';
  if (list.length) {
    html += list.map((s) => {
      const mr = Math.max(s.native?.v_ratio || 0, s.native?.a_ratio || 0, s.native?.j_ratio || 0);
      const tag = mr > 0 ? ` · maxR=${mr.toFixed(3)}` : '';
      return `<option value="${esc(s.id)}">${esc(s.outcome)} · ${esc(s.family)} #${s.seed}${tag}</option>`;
    }).join('');
  }
  if (onDemandList.length) {
    html += '<optgroup label="Loaded on demand">' + onDemandList.map((s) => {
      const mr = Math.max(s.native?.v_ratio || 0, s.native?.a_ratio || 0, s.native?.j_ratio || 0);
      const tag = mr > 0 ? ` · maxR=${mr.toFixed(3)}` : '';
      return `<option value="${esc(s.case_id)}">${esc(s.outcome)} · ${esc(s.case_id)}${tag}</option>`;
    }).join('') + '</optgroup>';
  }
  if (!html) {
    sel.innerHTML = '<option value="">No specimens match filter</option>';
    return '';
  }
  sel.innerHTML = html;
  const hasSelected = selectedVal && (list.some((s) => s.id === selectedVal) || onDemandSpecs.has(selectedVal));
  if (hasSelected) sel.value = selectedVal;
  return sel.value;
}

function populateSpecimens(selectFirst) {
  const sel = $('specSelect');
  const nextVal = renderSpecSelectOptions(selectFirst ? '' : sel.value);
  if (!nextVal) {
    currentSpecimen = null;
    currentSpecimenKey = null;
    $('tracesGrid').innerHTML = '<div style="padding:18px;color:var(--muted)">No matching specimens in this dataset.</div>';
    if ($('inspectorIdBar')) $('inspectorIdBar').innerHTML = '';
    return;
  }
  selectSpecimen(nextVal);
}

function renderIdBar(sp) {
  const bar = $('inspectorIdBar');
  if (!bar) return;
  const info = formatCaseIdentity(sp);
  const idxParts = [];
  if (info.globalIndex != null && info.totalCases != null) {
    idxParts.push(`#${info.globalIndex.toLocaleString()} / ${info.totalCases.toLocaleString()}`);
  }
  if (info.familyIndex != null && info.familyCases != null) {
    idxParts.push(`${sp.family}#${info.familyIndex.toLocaleString()} / ${info.familyCases.toLocaleString()}`);
  }
  const idxText = idxParts.join(' · ') || 'Custom seed';
  bar.innerHTML =
    `<span class="id-label">Case ID</span>` +
    `<code class="case-id-code" id="caseIdCode" title="Click to copy Case ID">${esc(info.caseId)}</code>` +
    `<span class="id-idx">${esc(idxText)}</span>` +
    `<span class="id-actions">` +
    `<button type="button" id="copyCaseIdBtn">Copy ID</button>` +
    `<button type="button" id="copyLocalCmdBtn" title="${esc(info.localCmd)}">Local cmd</button>` +
    `<button type="button" id="copyReproBtn">Python repro</button>` +
    `</span>`;

  const bindCopy = (btnId, text, label) => {
    const btn = $(btnId);
    if (!btn) return;
    btn.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = 'Copied!';
        setTimeout(() => { btn.textContent = label; }, 1400);
      } catch {
        btn.textContent = 'Copy failed';
      }
    });
  };
  bindCopy('copyCaseIdBtn', info.caseId, 'Copy ID');
  bindCopy('copyLocalCmdBtn', info.localCmd, 'Local cmd');
  bindCopy('copyReproBtn', buildPythonReproducer(sp), 'Python repro');
  const codeEl = $('caseIdCode');
  if (codeEl) {
    codeEl.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(info.caseId);
        codeEl.textContent = 'Copied!';
        setTimeout(() => { codeEl.textContent = info.caseId; }, 1100);
      } catch { /* ignore clipboard errors */ }
    });
  }
}

function chordPositions(waypoints, xMin, xMax) {
  if (!Array.isArray(waypoints) || !waypoints.length) return [];
  const s = [0];
  for (let i = 1; i < waypoints.length; i++) {
    let d2 = 0;
    for (let j = 0; j < waypoints[i].length; j++) {
      const dj = (waypoints[i][j] ?? 0) - (waypoints[i - 1][j] ?? 0);
      d2 += dj * dj;
    }
    s.push(s[i - 1] + Math.sqrt(d2));
  }
  const total = s[s.length - 1];
  if (!(total > 0)) {
    const denom = Math.max(1, waypoints.length - 1);
    return waypoints.map((_, i) => xMin + ((xMax - xMin) * i) / denom);
  }
  return s.map((sv) => xMin + ((xMax - xMin) * sv) / total);
}

function drawInspectorTraces() {
  if (!currentSpecimen) return;
  const sp = currentSpecimen;
  const jSel = $('jointSelect');
  const ji = Math.max(0, Math.min(sp.dof - 1, Number(jSel.value) || 0));
  const wpDots = (xs, colIdx) => (Array.isArray(sp.waypoints) && Array.isArray(xs) && xs.length === sp.waypoints.length
    ? sp.waypoints.map((row, k) => ({ x: xs[k], y: row[colIdx] }))
    : null);

  if (currentWasmResult?.samples) {
    const sm = currentWasmResult.samples;
    const n = sm.t.length;
    const col = (arr) => Array.from({ length: n }, (_, i) => arr[i * sm.dof + ji]);
    const wpX = currentWasmResult.waypointTimes || chordPositions(sp.waypoints, sm.t[0], sm.t[n - 1]);
    renderTraces($('tracesGrid'), {
      t: sm.t,
      q: col(sm.q),
      qd: col(sm.qd),
      qdd: col(sm.qdd),
      qddd: col(sm.qddd),
      lims: {
        v: sp.vmax ? sp.vmax[ji] : null,
        a: sp.amax ? sp.amax[ji] : null,
        j: sp.jmax ? sp.jmax[ji] : null,
      },
      jointLabel: `J${ji + 1}`,
      waypoints: wpDots(wpX, ji),
    });
    return;
  }
  if (sp.native_trace) {
    const nt = sp.native_trace;
    const nji = nt.joint ?? 0;
    const wpX = chordPositions(sp.waypoints, nt.t[0], nt.t[nt.t.length - 1]);
    renderTraces($('tracesGrid'), {
      t: nt.t,
      q: nt.q,
      qd: nt.qd,
      qdd: nt.qdd,
      qddd: nt.qddd,
      lims: {
        v: sp.vmax ? sp.vmax[nji] : (sp.vmax_asym ? Math.max(...sp.vmax_asym[nji].map(Math.abs)) : null),
        a: sp.amax ? sp.amax[nji] : (sp.amax_asym ? Math.max(...sp.amax_asym[nji].map(Math.abs)) : null),
        j: sp.jmax ? sp.jmax[nji] : (sp.jmax_asym ? Math.max(...sp.jmax_asym[nji].map(Math.abs)) : null),
      },
      jointLabel: `J${nji + 1} (native worst)`,
      waypoints: wpDots(wpX, nji),
    });
    return;
  }
  const symLim = (symArr, asymArr, j) => {
    if (symArr && symArr[j] != null) return symArr[j];
    if (asymArr && asymArr[j]) return Math.max(...asymArr[j].map(Math.abs));
    return null;
  };
  if (currentWasmResult?.pathSamples) {
    const ps = currentWasmResult.pathSamples;
    const n = ps.s.length;
    const col = (arr) => Array.from({ length: n }, (_, i) => arr[i * ps.dof + ji]);
    const wpX = currentWasmResult.waypointS || chordPositions(sp.waypoints, ps.s[0], ps.s[n - 1]);
    renderTraces($('tracesGrid'), {
      t: ps.s,
      q: col(ps.q),
      qd: null,
      qdd: null,
      qddd: null,
      lims: {
        v: symLim(sp.vmax, sp.vmax_asym, ji),
        a: symLim(sp.amax, sp.amax_asym, ji),
        j: symLim(sp.jmax, sp.jmax_asym, ji),
      },
      jointLabel: `J${ji + 1}`,
      posTitle: `Geometric path q(s) · J${ji + 1}`,
      xLabel: 's',
      xUnit: '',
      emptyLabel: `Solve failed (${currentWasmResult.status || sp.status})`,
      waypoints: wpDots(wpX, ji),
    });
    return;
  }
  if (Array.isArray(sp.waypoints) && sp.waypoints.length >= 2) {
    const wps = sp.waypoints;
    const s = [0];
    for (let i = 1; i < wps.length; i++) {
      let d2 = 0;
      for (let j = 0; j < wps[i].length; j++) {
        const dj = (wps[i][j] ?? 0) - (wps[i - 1][j] ?? 0);
        d2 += dj * dj;
      }
      s.push(s[i - 1] + Math.sqrt(d2));
    }
    const qCol = wps.map((row) => row[ji] ?? 0);
    renderTraces($('tracesGrid'), {
      t: s,
      q: qCol,
      qd: null,
      qdd: null,
      qddd: null,
      lims: {
        v: symLim(sp.vmax, sp.vmax_asym, ji),
        a: symLim(sp.amax, sp.amax_asym, ji),
        j: symLim(sp.jmax, sp.jmax_asym, ji),
      },
      jointLabel: `J${ji + 1}`,
      posTitle: `Input waypoints · J${ji + 1}`,
      xLabel: 's',
      xUnit: '',
      emptyLabel: sp.status || 'No trajectory',
      waypoints: s.map((sx, k) => ({ x: sx, y: qCol[k] })),
    });
    return;
  }
  $('tracesGrid').innerHTML = `<div style="padding:18px;color:var(--muted)">No trajectory trace (${esc(sp.status)}: ${esc(sp.message || sp.note || 'rejected input')}).</div>`;
}

function selectSpecimen(sid) {
  const sp = onDemandSpecs.get(sid) || specById.get(sid);
  if (!sp) return;
  currentSpecimen = sp;
  currentSpecimenKey = sid;
  currentWasmResult = null;
  renderIdBar(sp);

  const jSel = $('jointSelect');
  jSel.innerHTML = Array.from({ length: sp.dof }, (_, i) => `<option value="${i}">J${i + 1}</option>`).join('');
  const canPickJoint = sp.dof > 1 && (sp.wasm_replayable || (Array.isArray(sp.waypoints) && sp.waypoints.length >= 2 && !sp.native_trace));
  jSel.disabled = !canPickJoint;

  let wasmHeader = sp.wasm_replayable
    ? (wasmLoadFailed ? 'WASM (unavailable)' : 'WASM (loading…)')
    : 'WASM (native only)';
  let wasmDur = '—';
  let wasmMs = '—';

  if (sp.wasm_replayable && wasmVegam) {
    try {
      currentWasmResult = replaySpecimen(wasmVegam, sp, 321);
      const ver = wasmVegam.version?.() || summary.meta.vegam_version;
      wasmHeader = `WASM (v${ver} · ${currentWasmResult.status})`;
      wasmDur = currentWasmResult.duration != null ? `${currentWasmResult.duration.toFixed(4)} s` : '—';
      wasmMs = `${currentWasmResult.solveMs.toFixed(2)} ms`;
      jSel.value = String(currentWasmResult.worstJoint || 0);
    } catch (err) {
      wasmHeader = 'WASM (replay error)';
      wasmMs = err.message;
    }
  } else if (sp.native_trace) {
    jSel.value = String(sp.native_trace.joint ?? 0);
  }

  const n = sp.native || {};
  const natRatios = [
    n.v_ratio != null ? `v=${n.v_ratio.toFixed(3)}` : null,
    n.a_ratio != null ? `a=${n.a_ratio.toFixed(3)}` : null,
    n.j_ratio != null ? `j=${n.j_ratio.toFixed(3)}` : null,
    n.aux_ratio != null ? `aux=${n.aux_ratio.toFixed(3)}` : null,
  ].filter(Boolean).join(' · ') || '—';
  const wasmRatios = currentWasmResult
    ? [
        currentWasmResult.vRatio != null ? `v=${currentWasmResult.vRatio.toFixed(3)}` : null,
        currentWasmResult.aRatio != null ? `a=${currentWasmResult.aRatio.toFixed(3)}` : null,
        currentWasmResult.jRatio != null ? `j=${currentWasmResult.jRatio.toFixed(3)}` : null,
      ].filter(Boolean).join(' · ') || '—'
    : '—';

  $('inspectorMeta').innerHTML = `
    <div class="meta-box"><span>Outcome / Status</span><strong><span class="pill ${pillClass(sp.outcome)}">${esc(sp.outcome)}</span> ${esc(sp.status)}</strong></div>
    <div class="meta-box"><span>Native (solve · T)</span><strong>${n.solve_ms != null ? n.solve_ms.toFixed(2) + ' ms' : '—'} · ${n.duration_s != null ? n.duration_s.toFixed(4) + ' s' : '—'}</strong></div>
    <div class="meta-box"><span>${esc(wasmHeader)}</span><strong>${esc(wasmMs)} · ${esc(wasmDur)}</strong></div>
    <div class="meta-box"><span>Peak ratios (native / WASM)</span><strong>${esc(natRatios)}<br><small style="color:var(--muted);font-weight:450">${esc(wasmRatios)}</small></strong></div>
  `;

  const checks = (sp.failed_checks || []).length ? `Failed checks: ${sp.failed_checks.join(', ')}` : '';
  const fam = summary.families.find((f) => f.id === sp.family);
  const issueLinks = (fam?.issues || []).slice(0, 4).map((it) =>
    `<a class="pill" href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.repo.split('/')[1])}#${it.number}</a>`,
  ).join('');
  const pe = sp.plain_english || null;
  const fallbackSummary = `${sp.dof}-joint ${sp.path_type} through ${sp.n_waypoints} waypoints${sp.note ? ` (${sp.note})` : ''}.`;
  const techTags = [
    checks ? `<span class="code-tag">${esc(checks)}</span>` : null,
    sp.note ? `<span class="code-tag">${esc(sp.note)}</span>` : null,
    `<span class="code-tag">${esc(`${sp.dof} DOF, ${sp.n_waypoints} waypoints, ${sp.path_type}`)}</span>`,
  ].filter(Boolean).join(' ');

  const exBox = $('inspectorExplain');
  const isFail = sp.outcome === 'ORACLE_FAIL' || sp.outcome === 'SOLVER_FAIL' || sp.outcome === 'EXCEPTION';
  exBox.hidden = false;
  exBox.className = 'inspector-explain' + (isFail ? ` ${pillClass(sp.outcome)}` : '');
  const headTitle = isFail
    ? (pe?.title ? `Why this failed — ${pe.title}` : 'Why this failed')
    : 'What was tested';
  const headHtml =
    `<div class="explain-head">` +
    `<strong>${esc(headTitle)}</strong>` +
    `<span class="explain-tags">${techTags}<span class="issue-pills">${issueLinks}</span></span>` +
    `</div>`;
  if (isFail) {
    const why = pe?.why_failed || sp.message || 'This test case did not pass verification.';
    exBox.innerHTML =
      headHtml +
      `<span>${esc(why)}</span>` +
      `<span class="sub"><strong>What was tested:</strong> ${esc(pe?.summary || fallbackSummary)}</span>`;
  } else {
    exBox.innerHTML = headHtml + `<span class="sub">${esc(pe?.summary || fallbackSummary)}</span>`;
  }

  drawInspectorTraces();
}

function renderAll({ skipInitialNav = false } = {}) {
  renderKPIs();
  renderChecksAndHotspots();
  populateRepoFilter();
  renderFamilies();
  renderDistributions();
  renderRepos();
  populateSpecFilter();
  if (!skipInitialNav) applyFilterSelection();
}

function lookupLocalSpecimen(rawRef) {
  const ref = String(rawRef || '').trim();
  if (!ref) return null;
  if (onDemandSpecs.has(ref)) return ref;
  if (specById.has(ref)) return ref;
  const parts = ref.split(':');
  if (parts.length === 3 && (parts[0] === 'cpp' || parts[0] === 'py')) {
    const bare = `${parts[1]}:${parts[2]}`;
    if (datasetIndex && parts[0] === datasetIndex.engine && specById.has(bare)) return bare;
  }
  return null;
}

async function loadCaseOnDemand(rawRef, { scroll = false, keepNav = false, seq = null } = {}) {
  const ref = String(rawRef || '').trim();
  if (!ref) {
    showOnDemandMsg('Enter a case reference such as #543210, path_varying_limits#0, or family:seed.', true);
    return;
  }
  const mySeq = seq ?? ++loadSeq;
  showOnDemandMsg('');

  const syncNavToSpecimen = (sp) => {
    if (keepNav || !onDemandHealth?.ok || !datasetIndex) return;
    const info = formatCaseIdentity(sp);
    if (info.engine !== datasetIndex.engine) return;
    if (navState.mode === 'family' && navState.family === sp.family && info.familyIndex != null) {
      navState.pos = info.familyIndex;
      navState.total = info.familyCases ?? navState.total;
    } else if (info.globalIndex != null) {
      navState = { mode: 'all', family: '', pos: info.globalIndex, total: datasetIndex.totalCases };
      $('specFilter').value = 'all';
      $('specSelect').hidden = true;
      $('caseNav').hidden = false;
    }
    updateNavControls();
  };

  const localKey = lookupLocalSpecimen(ref);
  if (localKey) {
    const sp = onDemandSpecs.get(localKey) || specById.get(localKey);
    if (keepNav) {
      updateNavControls();
    } else if (onDemandHealth?.ok && datasetIndex) {
      syncNavToSpecimen(sp);
    } else if (!onDemandSpecs.has(localKey)) {
      $('specFilter').value = 'curated';
      $('specSelect').hidden = false;
      $('caseNav').hidden = true;
      renderSpecSelectOptions(localKey);
    } else {
      $('specSelect').value = localKey;
    }
    selectSpecimen(localKey);
    if (scroll) $('inspector').scrollIntoView({ behavior: 'smooth' });
    return;
  }

  if (!onDemandHealth?.ok) {
    showOnDemandMsg('Static server mode: start the local API server with `bash scripts/fuzz.sh serve` to load any of the 1M cases on demand.', true);
    return;
  }

  const posEl = $('casePosLabel');
  const dsName = datasetNameFromDir(currentDatasetDir);
  if (posEl && keepNav) posEl.textContent = 'Loading…';

  try {
    const url = `/api/fuzz/case?id=${encodeURIComponent(ref)}&dataset=${encodeURIComponent(dsName)}`;
    const res = await fetch(url);
    const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
    if (mySeq !== loadSeq) return;
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    const key = data.case_id || data.id;
    if (!onDemandSpecs.has(key) && onDemandSpecs.size >= ONDEMAND_CACHE_MAX) {
      const oldestKey = onDemandSpecs.keys().next().value;
      onDemandSpecs.delete(oldestKey);
    }
    onDemandSpecs.set(key, data);
    if (!keepNav) syncNavToSpecimen(data);
    renderSpecSelectOptions(key);
    selectSpecimen(key);
    try {
      const u = new URL(location.href);
      u.searchParams.set('case', key);
      history.replaceState(null, '', u);
    } catch { /* ignore history errors */ }
    if (scroll) $('inspector').scrollIntoView({ behavior: 'smooth' });
  } catch (err) {
    if (mySeq !== loadSeq) return;
    showOnDemandMsg(`Could not load "${ref}": ${err.message}`, true);
  } finally {
    if (mySeq === loadSeq) updateNavControls();
  }
}

async function loadFailuresPage(offset = 0) {
  const dsName = datasetNameFromDir(currentDatasetDir);
  const fam = $('failFamFilter')?.value || '';
  const outcome = $('failOutFilter')?.value || '';
  const params = new URLSearchParams({
    dataset: dsName,
    offset: String(Math.max(0, offset)),
    limit: String(FAIL_PAGE_SIZE),
  });
  if (fam) params.set('family', fam);
  if (outcome) params.set('outcome', outcome);

  const tbody = $('failuresTbody');
  tbody.innerHTML = '<tr><td colspan="5" style="color:var(--muted);padding:16px">Loading failures…</td></tr>';
  try {
    const res = await fetch(`/api/fuzz/failures?${params.toString()}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

    failDialogOffset = data.offset;
    failDialogTotal = data.total;
    const famSel = $('failFamFilter');
    if (famSel.options.length <= 1 && Array.isArray(data.families)) {
      famSel.innerHTML = '<option value="">All families</option>' +
        data.families.map((f) => `<option value="${esc(f)}">${esc(f)}</option>`).join('');
      if (fam) famSel.value = fam;
    }

    const start = data.total ? data.offset + 1 : 0;
    const end = Math.min(data.offset + (data.items?.length || 0), data.total);
    $('failPageInfo').textContent = `${start}–${end} of ${data.total.toLocaleString()} (dataset total: ${(data.total_all ?? data.total).toLocaleString()})`;
    $('failPrevPageBtn').disabled = data.offset <= 0;
    $('failNextPageBtn').disabled = end >= data.total;

    if (!data.items?.length) {
      tbody.innerHTML = '<tr><td colspan="5" style="color:var(--muted);padding:16px">No failures match the selected filters.</td></tr>';
      return;
    }
    tbody.innerHTML = data.items.map((it) => {
      const checks = (it.failed_checks || []).join(', ');
      const detail = checks ? `${it.status} · ${checks}` : (it.status || it.message || '');
      const ratios = [
        it.v_ratio != null ? `v=${Number(it.v_ratio).toFixed(4)}` : null,
        it.a_ratio != null ? `a=${Number(it.a_ratio).toFixed(4)}` : null,
        it.j_ratio != null ? `j=${Number(it.j_ratio).toFixed(4)}` : null,
        it.fd_a_ratio != null ? `fd_a=${Number(it.fd_a_ratio).toFixed(4)}` : null,
      ].filter(Boolean).join(' · ') || '—';
      return `<tr data-case-id="${esc(it.case_id)}">
        <td><code>${esc(it.case_id)}</code></td>
        <td><span class="pill ${pillClass(it.outcome)}">${esc(it.outcome)}</span></td>
        <td style="max-width:340px">${esc(detail)}</td>
        <td style="white-space:nowrap;font-family:ui-monospace,monospace;font-size:11.5px">${esc(ratios)}</td>
        <td><button type="button" data-load-case="${esc(it.case_id)}">Load</button></td>
      </tr>`;
    }).join('');
    tbody.querySelectorAll('tr[data-case-id]').forEach((tr) => {
      tr.addEventListener('click', () => {
        $('failuresDialog').close();
        loadCaseOnDemand(tr.dataset.caseId, { scroll: true });
      });
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" style="color:var(--fail);padding:16px">Failed to load failure index: ${esc(err.message)}</td></tr>`;
  }
}

function applyData(newSummary, newSpecimens, { skipInitialNav = false } = {}) {
  summary = newSummary;
  datasetIndex = buildDatasetIndex(newSummary);
  specimens = newSpecimens || [];
  specById = new Map(specimens.map((s) => [s.id, s]));
  renderAll({ skipInitialNav });
  updateOnDemandUI();
}

function updateDatasetLinks(baseDir) {
  const ov = `${baseDir}/overview.png`;
  const mx = `${baseDir}/issues_matrix.png`;
  $('overviewLink').href = ov;
  $('overviewLink').dataset.plotImg = ov;
  $('matrixLink').href = mx;
  $('matrixLink').dataset.plotImg = mx;
  $('summaryJsonLink').href = `${baseDir}/summary.json`;
  $('summaryCsvLink').href = `${baseDir}/summary.csv`;
  $('specimensJsonLink').href = `${baseDir}/specimens.json`;
}

function resolveDatasetDir(dataset, preset, planner) {
  if (dataset === 'standard' || dataset === 'results') {
    return preset === 'strict' ? 'results/strict' : 'results';
  }
  const suffix = planner === 'mixed' ? '' : `-${planner}`;
  return `results/extended-1m${suffix}${preset === 'strict' ? '-strict' : ''}`;
}

// Only the C++ suite runs with one planner, and zuegig has no strict options.
function syncPlannerSelects() {
  const planner = $('plannerSelect');
  const preset = $('presetSelect');
  planner.disabled = $('datasetSelect').value === 'standard';
  if (planner.disabled) planner.value = 'mixed';
  preset.disabled = planner.value === 'zuegig';
  if (preset.disabled) preset.value = 'fast';
  const note = {
    toppra3: 'TOPPRA3 plans every family that it can. The families for invalid input, the TOPPRA comparison, zuegig and 6-joint Cartesian paths are left out.',
    zuegig: 'zuegig gets only the waypoints and the joint limits of each case and chooses its own motion between them. Families with tool or torque limits are left out.',
  }[planner.value];
  $('plannerNote').hidden = !note;
  $('plannerNote').textContent = note || '';
}

function selectedDatasetDir() {
  const dataset = $('datasetSelect')?.value || 'extended-1m';
  const preset = $('presetSelect')?.value || 'fast';
  return resolveDatasetDir(dataset, preset, $('plannerSelect')?.value || 'mixed');
}

async function loadDataset(baseDir, { skipInitialNav = false } = {}) {
  const reqSeq = ++loadSeq;
  const preset = $('presetSelect')?.value || 'fast';
  const dataset = $('datasetSelect')?.value || 'extended-1m';
  currentDatasetDir = baseDir;
  onDemandSpecs.clear();
  failPageCache.clear();
  if ($('failFamFilter')) $('failFamFilter').innerHTML = '<option value="">All families</option>';
  showOnDemandMsg('');
  updateDatasetLinks(baseDir);
  $('heroIntro').textContent = `Loading ${baseDir} results…`;
  const [sumRes, specRes] = await Promise.all([
    fetch(`${baseDir}/summary.json`),
    fetch(`${baseDir}/specimens.json`),
  ]);
  if (reqSeq !== loadSeq) return;
  if (!sumRes.ok) {
    if (preset === 'strict') {
      const cmd = dataset === 'standard' ? 'make fuzz-both PUBLISH=1' : 'make fuzz-1m-both PUBLISH=1';
      throw new Error(`Strict results (${baseDir}) have not been published yet. Run ${cmd} to generate them.`);
    }
    throw new Error(`Failed to load ${baseDir}/summary.json (HTTP ${sumRes.status})`);
  }
  const sumJson = await sumRes.json();
  const specJson = specRes.ok ? await specRes.json() : { specimens: [] };
  if (reqSeq !== loadSeq) return;
  applyData(sumJson, specJson.specimens || [], { skipInitialNav });
}

async function checkOnDemandHealth() {
  try {
    const res = await fetch('/api/fuzz/health', { cache: 'no-store' });
    if (!res.ok) return null;
    const data = await res.json();
    return data?.ok ? data : null;
  } catch {
    return null;
  }
}

async function boot() {
  const params = new URLSearchParams(location.search);
  const requestedDataset = params.get('dataset');
  const requestedPreset = params.get('preset');
  const requestedPlanner = params.get('planner');
  const requestedCase = params.get('case');
  if (requestedDataset && $('datasetSelect') && Array.from($('datasetSelect').options).some((o) => o.value === requestedDataset)) {
    $('datasetSelect').value = requestedDataset;
  }
  if (requestedPreset && $('presetSelect') && Array.from($('presetSelect').options).some((o) => o.value === requestedPreset)) {
    $('presetSelect').value = requestedPreset;
  }
  if (Array.from($('plannerSelect').options).some((o) => o.value === requestedPlanner)) {
    $('plannerSelect').value = requestedPlanner;
  }
  syncPlannerSelects();
  const initialDir = selectedDatasetDir();
  currentDatasetDir = initialDir;
  updateDatasetLinks(initialDir);
  $('heroIntro').textContent = `Loading ${initialDir} results…`;

  const [health, sumRes, specRes] = await Promise.all([
    checkOnDemandHealth(),
    fetch(`${initialDir}/summary.json`),
    fetch(`${initialDir}/specimens.json`),
  ]);
  onDemandHealth = health;
  if (!sumRes.ok) {
    const preset = $('presetSelect')?.value || 'fast';
    if (preset === 'strict') {
      const dataset = $('datasetSelect')?.value || 'extended-1m';
      const cmd = dataset === 'standard' ? 'make fuzz-both PUBLISH=1' : 'make fuzz-1m-both PUBLISH=1';
      throw new Error(`Strict results (${initialDir}) have not been published yet. Run ${cmd} to generate them.`);
    }
    throw new Error(`Failed to load ${initialDir}/summary.json (HTTP ${sumRes.status})`);
  }
  const sumJson = await sumRes.json();
  const specJson = specRes.ok ? await specRes.json() : { specimens: [] };
  applyData(sumJson, specJson.specimens || [], { skipInitialNav: Boolean(requestedCase) });

  if (requestedCase) {
    await loadCaseOnDemand(requestedCase, { scroll: true });
  }

  createVegam().then((mod) => {
    wasmVegam = mod;
    if (currentSpecimenKey) selectSpecimen(currentSpecimenKey);
    else if (currentSpecimen) selectSpecimen(currentSpecimen.id);
  }).catch((err) => {
    wasmLoadFailed = true;
    if (currentSpecimenKey) selectSpecimen(currentSpecimenKey);
    console.warn('Could not load vegam WASM:', err);
  });
}

// Event bindings
['famSearch', 'repoFilter', 'outcomeFilter'].forEach((id) => {
  $(id).addEventListener('input', renderFamilies);
  $(id).addEventListener('change', renderFamilies);
});
$('sortSelect').addEventListener('change', (e) => {
  const [k, d] = e.target.value.split(':');
  sortKey = k;
  sortDir = Number(d);
  renderFamilies();
});
['histMetric', 'histZoom', 'scatterLog'].forEach((id) => {
  $(id).addEventListener('change', renderDistributions);
});
$('specFilter').addEventListener('change', applyFilterSelection);
$('specSelect').addEventListener('change', (e) => selectSpecimen(e.target.value));
$('jointSelect').addEventListener('change', drawInspectorTraces);
$('caseIdInput')?.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter') return;
  e.preventDefault();
  const raw = ($('caseIdInput').value || '').trim();
  if (!raw) return;
  if (navState.mode === 'failures' && /^\d+$/.test(raw)) {
    const n = Number(raw);
    if (n >= 1 && n <= navState.total) {
      loadNavPosition(n - 1);
      return;
    }
  }
  loadCaseOnDemand(raw, { scroll: false });
});
$('casePrevBtn')?.addEventListener('click', () => {
  if (navState.pos > 0) loadNavPosition(navState.pos - 1);
});
$('caseNextBtn')?.addEventListener('click', () => {
  if (navState.pos + 1 < navState.total) loadNavPosition(navState.pos + 1);
});
$('caseRandBtn')?.addEventListener('click', () => {
  if (navState.total > 1) loadNavPosition(Math.floor(Math.random() * navState.total));
});
$('browseFailsBtn')?.addEventListener('click', () => {
  const famSel = $('failFamFilter');
  if (famSel && navState.family) {
    if (!Array.from(famSel.options).some((o) => o.value === navState.family)) {
      const opt = document.createElement('option');
      opt.value = navState.family;
      opt.textContent = navState.family;
      famSel.append(opt);
    }
    famSel.value = navState.family;
  } else if (famSel) {
    famSel.value = '';
  }
  $('failuresDialog').showModal();
  loadFailuresPage(0);
});
$('failuresDialogClose')?.addEventListener('click', () => $('failuresDialog').close());
$('failuresDialog')?.addEventListener('click', (e) => { if (e.target === $('failuresDialog')) $('failuresDialog').close(); });
$('failFamFilter')?.addEventListener('change', () => loadFailuresPage(0));
$('failOutFilter')?.addEventListener('change', () => loadFailuresPage(0));
$('failPrevPageBtn')?.addEventListener('click', () => loadFailuresPage(Math.max(0, failDialogOffset - FAIL_PAGE_SIZE)));
$('failNextPageBtn')?.addEventListener('click', () => {
  if (failDialogOffset + FAIL_PAGE_SIZE < failDialogTotal) {
    loadFailuresPage(failDialogOffset + FAIL_PAGE_SIZE);
  }
});

// Dataset and Plan options switchers
function reloadSelectedDataset() {
  syncPlannerSelects();
  const url = new URL(location.href);
  for (const [name, id, initial] of [['dataset', 'datasetSelect', 'extended-1m'], ['planner', 'plannerSelect', 'mixed'], ['preset', 'presetSelect', 'fast']]) {
    if ($(id).value === initial) url.searchParams.delete(name);
    else url.searchParams.set(name, $(id).value);
  }
  url.searchParams.delete('case');
  history.replaceState(null, '', url);
  loadDataset(selectedDatasetDir()).catch((err) => {
    $('heroIntro').textContent = err.message;
  });
}
$('datasetSelect')?.addEventListener('change', reloadSelectedDataset);
$('plannerSelect').addEventListener('change', reloadSelectedDataset);
$('presetSelect')?.addEventListener('change', reloadSelectedDataset);

// Local summary.json loader
$('loadFile').addEventListener('change', async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    if (data.families && data.totals && data.meta) {
      applyData(data, specimens);
    } else if (data.specimens) {
      specimens = data.specimens;
      specById = new Map(specimens.map((s) => [s.id, s]));
      populateSpecFilter();
      applyFilterSelection();
    } else {
      alert('Expected a fuzz summary.json or specimens.json file.');
    }
  } catch (err) {
    alert('Could not parse JSON: ' + err.message);
  }
});

// Static plot zoom dialog
const dlg = $('plotDialog');
document.querySelectorAll('[data-plot-img]').forEach((a) => {
  a.addEventListener('click', (e) => {
    e.preventDefault();
    $('plotDialogTitle').textContent = a.dataset.plotTitle;
    $('plotDialogImg').src = a.dataset.plotImg;
    dlg.showModal();
  });
});
$('plotDialogClose').addEventListener('click', () => dlg.close());
dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });

// Re-render responsive SVG charts on resize and theme toggle
let resizeTimer;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (!summary) return;
    renderDistributions();
    drawInspectorTraces();
  }, 120);
});
window.addEventListener('themechange', () => {
  if (!summary) return;
  renderDistributions();
  drawInspectorTraces();
});

boot().catch((err) => {
  $('heroIntro').textContent = 'Failed to load fuzz results: ' + err.message;
});
