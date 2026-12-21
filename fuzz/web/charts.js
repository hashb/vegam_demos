// Zero-dependency SVG charts matching vegam_demos theme variables.

const NS = 'http://www.w3.org/2000/svg';

function el(tag, attrs = {}, parent = null) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  if (parent) parent.append(node);
  return node;
}

function fmtNum(v) {
  if (!Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  if (a === 0) return '0';
  if (a >= 1000) return v.toExponential(1);
  if (a >= 100) return v.toFixed(0);
  if (a >= 10) return v.toFixed(1);
  if (a >= 1) return v.toFixed(2);
  return v.toFixed(3);
}

function showTip(tip, container, evt, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  const rect = container.getBoundingClientRect();
  const x = evt.clientX - rect.left;
  const y = evt.clientY - rect.top;
  tip.style.left = (x > rect.width * 0.58 ? 'auto' : Math.min(rect.width - 10, x + 12) + 'px');
  tip.style.right = (x > rect.width * 0.58 ? Math.max(6, rect.width - x + 12) + 'px' : 'auto');
  tip.style.top = Math.max(4, Math.min(rect.height - 60, y - 10)) + 'px';
}

function makeTip(container) {
  let tip = container.querySelector('.chart-tip');
  if (!tip) {
    tip = document.createElement('div');
    tip.className = 'chart-tip';
    tip.hidden = true;
    container.append(tip);
  }
  return tip;
}

export function renderHistogram(container, hist, { label = 'Ratio', zoom = true } = {}) {
  container.innerHTML = '';
  container.classList.add('chart-host');
  const tip = makeTip(container);
  const w = Math.max(300, Math.floor(container.clientWidth || 500));
  const h = 250;
  const pad = { l: 48, r: 18, t: 18, b: 36 };
  const iw = w - pad.l - pad.r;
  const ih = h - pad.t - pad.b;

  const edges = hist.edges || [];
  const counts = hist.counts || [];
  const n = counts.length;
  if (!n) {
    container.textContent = 'No data available.';
    return;
  }

  const maxC = Math.max(1, ...counts, hist.overflow || 0);
  const barSlots = n + (hist.overflow > 0 ? 1 : 0);
  const xMin = edges[0];
  const xMax = edges[edges.length - 1];
  const slotW = iw / barSlots;

  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, width: w, height: h }, container);

  // Horizontal grid lines
  for (let i = 0; i <= 4; i++) {
    const val = (maxC * i) / 4;
    const yy = pad.t + ih - (ih * i) / 4;
    el('line', { x1: pad.l, x2: pad.l + iw, y1: yy, y2: yy, class: 'rule' }, svg);
    const tx = el('text', { x: pad.l - 8, y: yy + 4, 'text-anchor': 'end' }, svg);
    tx.textContent = Math.round(val).toString();
  }

  // Bars
  for (let i = 0; i < n; i++) {
    const c = counts[i];
    const bh = (ih * c) / maxC;
    const bx = pad.l + i * slotW + 1;
    const bw = Math.max(1, slotW - 2);
    const by = pad.t + ih - bh;
    const mid = 0.5 * (edges[i] + edges[i + 1]);
    const color = mid > 1.005 ? 'var(--fail)' : (mid > 1.0 ? 'var(--warn)' : 'var(--blue)');
    const rect = el('rect', {
      x: bx, y: by, width: bw, height: Math.max(bh, c > 0 ? 1.5 : 0),
      rx: 2, fill: color, opacity: 0.88, class: 'hist-bar',
    }, svg);
    rect.addEventListener('pointermove', (e) => {
      showTip(
        tip, container, e,
        `<strong>${label}: [${edges[i].toFixed(3)}, ${edges[i + 1].toFixed(3)}]</strong><br>${c.toLocaleString()} cases`,
      );
    });
    rect.addEventListener('pointerleave', () => { tip.hidden = true; });
  }

  // Overflow bin if present
  if (hist.overflow > 0) {
    const c = hist.overflow;
    const bh = (ih * c) / maxC;
    const bx = pad.l + n * slotW + 1;
    const bw = Math.max(1, slotW - 2);
    const by = pad.t + ih - bh;
    const rect = el('rect', {
      x: bx, y: by, width: bw, height: Math.max(bh, 2),
      rx: 2, fill: 'var(--fail)', class: 'hist-bar',
    }, svg);
    rect.addEventListener('pointermove', (e) => {
      showTip(tip, container, e, `<strong>&gt; ${xMax.toFixed(3)} overflow</strong><br>${c.toLocaleString()} cases`);
    });
    rect.addEventListener('pointerleave', () => { tip.hidden = true; });
    const ot = el('text', { x: bx + bw / 2, y: pad.t + ih + 16, 'text-anchor': 'middle', fill: 'var(--fail)' }, svg);
    ot.textContent = '>' + xMax.toFixed(2);
  }

  // X ticks
  const tickStep = Math.max(1, Math.floor(n / 6));
  for (let i = 0; i <= n; i += tickStep) {
    const tx = pad.l + i * slotW;
    const t = el('text', { x: tx, y: pad.t + ih + 16, 'text-anchor': 'middle' }, svg);
    t.textContent = edges[i].toFixed(zoom ? 3 : 2);
  }

  // Limit = 1.000 reference line
  if (xMin <= 1.0 && xMax >= 1.0) {
    const frac = (1.0 - xMin) / (xMax - xMin);
    const lx = pad.l + frac * n * slotW;
    el('line', {
      x1: lx, x2: lx, y1: pad.t, y2: pad.t + ih,
      stroke: 'var(--fail)', 'stroke-width': 1.6, 'stroke-dasharray': '4 3',
    }, svg);
    const lt = el('text', { x: lx + 4, y: pad.t + 10, fill: 'var(--fail)', 'font-weight': 600 }, svg);
    lt.textContent = '1.000';
  }

  const xl = el('text', { x: pad.l + iw / 2, y: h - 4, 'text-anchor': 'middle' }, svg);
  xl.textContent = `Peak ${label} (underflow < ${xMin.toFixed(zoom ? 3 : 2)}: ${(hist.underflow || 0).toLocaleString()} · total: ${(hist.total || 0).toLocaleString()})`;
}

export function renderScatter(container, points, { logY = true, onSelect = null, allowAnyClick = false } = {}) {
  container.innerHTML = '';
  container.classList.add('chart-host');
  const tip = makeTip(container);
  const w = Math.max(300, Math.floor(container.clientWidth || 500));
  const h = 250;
  const pad = { l: 50, r: 16, t: 16, b: 36 };
  const iw = w - pad.l - pad.r;
  const ih = h - pad.t - pad.b;

  const valid = points.filter((p) => p.solve_ms > 0 && p.dof > 0 && p.n_waypoints > 0);
  if (!valid.length) {
    container.textContent = 'No scatter points.';
    return;
  }

  const xs = valid.map((p) => p.dof * p.n_waypoints);
  const ys = valid.map((p) => p.solve_ms);
  const lxMin = Math.log10(Math.max(1, Math.min(...xs)));
  const lxMax = Math.log10(Math.max(10, Math.max(...xs) * 1.1));
  const yMin = logY ? Math.log10(Math.max(0.01, Math.min(...ys) * 0.8)) : 0;
  const yMax = logY ? Math.log10(Math.max(1, Math.max(...ys) * 1.3)) : Math.max(1, Math.max(...ys) * 1.1);

  const mapX = (v) => pad.l + ((Math.log10(Math.max(1, v)) - lxMin) / Math.max(1e-6, lxMax - lxMin)) * iw;
  const mapY = (v) => {
    const val = logY ? Math.log10(Math.max(0.01, v)) : v;
    return pad.t + ih - ((val - yMin) / Math.max(1e-6, yMax - yMin)) * ih;
  };

  const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, width: w, height: h }, container);

  // Y grid
  for (let i = 0; i <= 4; i++) {
    const val = yMin + ((yMax - yMin) * i) / 4;
    const yy = pad.t + ih - (ih * i) / 4;
    el('line', { x1: pad.l, x2: pad.l + iw, y1: yy, y2: yy, class: 'rule' }, svg);
    const tx = el('text', { x: pad.l - 7, y: yy + 4, 'text-anchor': 'end' }, svg);
    tx.textContent = fmtNum(logY ? 10 ** val : val);
  }
  // X grid
  const xTicks = [10, 30, 100, 300, 1000].filter((v) => Math.log10(v) >= lxMin - 0.1 && Math.log10(v) <= lxMax + 0.1);
  for (const xv of xTicks) {
    const xx = mapX(xv);
    el('line', { x1: xx, x2: xx, y1: pad.t, y2: pad.t + ih, class: 'rule' }, svg);
    const tx = el('text', { x: xx, y: pad.t + ih + 16, 'text-anchor': 'middle' }, svg);
    tx.textContent = String(xv);
  }

  const colOf = (o) => {
    if (o === 'ORACLE_FAIL') return 'var(--fail)';
    if (o === 'SOLVER_FAIL') return 'var(--warn)';
    if (o === 'EXCEPTION') return 'var(--purple)';
    if (o === 'EXPECTED_REJECT') return 'var(--teal)';
    return 'var(--blue)';
  };

  // Draw passing points first, failures on top
  const ordered = [
    ...valid.filter((p) => p.outcome === 'PASS' || p.outcome === 'EXPECTED_REJECT'),
    ...valid.filter((p) => p.outcome !== 'PASS' && p.outcome !== 'EXPECTED_REJECT'),
  ];

  for (const p of ordered) {
    const isFail = p.outcome !== 'PASS' && p.outcome !== 'EXPECTED_REJECT';
    const hasSpec = Boolean(p.specimen_id);
    const canClick = (hasSpec || allowAnyClick) && Boolean(onSelect);
    const c = el('circle', {
      cx: mapX(p.dof * p.n_waypoints).toFixed(1),
      cy: mapY(p.solve_ms).toFixed(1),
      r: isFail ? 4.2 : (hasSpec ? 3.5 : 2.6),
      fill: colOf(p.outcome),
      opacity: isFail ? 0.92 : (hasSpec ? 0.85 : 0.42),
      stroke: hasSpec ? 'var(--text)' : 'none',
      'stroke-width': hasSpec ? 0.9 : 0,
      class: canClick ? 'pt clickable' : 'pt',
    }, svg);
    c.addEventListener('pointermove', (e) => {
      const ratios = [
        p.v_ratio != null ? `v=${p.v_ratio.toFixed(3)}` : null,
        p.a_ratio != null ? `a=${p.a_ratio.toFixed(3)}` : null,
        p.j_ratio != null ? `j=${p.j_ratio.toFixed(3)}` : null,
      ].filter(Boolean).join(' · ');
      const hint = hasSpec
        ? '<br><em>Click to open in inspector</em>'
        : (allowAnyClick ? '<br><em>Click to load on demand</em>' : '');
      showTip(
        tip, container, e,
        `<strong>${p.family}</strong> · seed ${p.seed}<br>` +
        `${p.outcome} (${p.status})<br>` +
        `${p.dof} DOF × ${p.n_waypoints} pts · ${p.solve_ms.toFixed(2)} ms` +
        (ratios ? `<br>${ratios}` : '') + hint,
      );
    });
    c.addEventListener('pointerleave', () => { tip.hidden = true; });
    if (canClick) {
      c.addEventListener('click', () => onSelect(p.specimen_id || `${p.family}:${p.seed}`));
    }
  }

  const xl = el('text', { x: pad.l + iw / 2, y: h - 4, 'text-anchor': 'middle' }, svg);
  xl.textContent = 'Complexity (DOF × waypoints, log scale)';
  const yl = el('text', {
    x: 12, y: pad.t + ih / 2, 'text-anchor': 'middle',
    transform: `rotate(-90 12 ${pad.t + ih / 2})`,
  }, svg);
  yl.textContent = 'Solve ms';
}

export function renderTraces(container, traceData) {
  container.innerHTML = '';
  const {
    t, q, qd, qdd, qddd,
    lims = {},
    jointLabel = 'Joint',
    xLabel = 't',
    xUnit = 's',
    emptyLabel = 'No trajectory (solve failed)',
    posTitle = null,
    waypoints = null,
  } = traceData;
  if (!t || !t.length) {
    container.textContent = 'No trajectory samples for this specimen.';
    return;
  }

  const panels = [
    { key: 'q', title: posTitle || `Position · ${jointLabel}`, unit: 'rad', values: q, limit: null, color: 'var(--blue)' },
    { key: 'qd', title: `Velocity · ${jointLabel}`, unit: 'rad/s', values: qd, limit: lims.v ?? null, color: 'var(--teal)' },
    { key: 'qdd', title: `Acceleration · ${jointLabel}`, unit: 'rad/s²', values: qdd, limit: lims.a ?? null, color: 'var(--orange)' },
    { key: 'qddd', title: `Jerk · ${jointLabel}`, unit: 'rad/s³', values: qddd, limit: lims.j ?? null, color: 'var(--purple)' },
  ];

  const tMin = t[0];
  const tMax = Math.max(t[t.length - 1], tMin + 1e-9);
  const w = Math.max(300, Math.floor((container.clientWidth || 720) / 2) - 16);
  const h = 148;
  const pad = { l: 54, r: 14, t: 12, b: 22 };
  const iw = w - pad.l - pad.r;
  const ih = h - pad.t - pad.b;

  const cursors = [];
  const readouts = [];

  for (const p of panels) {
    const hasValues = Array.isArray(p.values) && p.values.length > 0;
    const card = document.createElement('div');
    card.className = 'trace-card';
    const head = document.createElement('div');
    head.className = 'trace-head';
    const limText = p.limit != null && Number.isFinite(p.limit) ? ` (±${fmtNum(p.limit)})` : '';
    const peak = hasValues ? Math.max(0, ...p.values.map((v) => Math.abs(v))) : 0;
    const over = hasValues && p.limit != null && peak > p.limit * 1.005;
    const defaultText = hasValues
      ? `peak ${fmtNum(peak)} ${p.unit}`
      : (p.limit != null && Number.isFinite(p.limit) ? 'unsolved' : 'unconstrained');
    head.innerHTML = `<span style="--c:${p.color}">${p.title}${limText}</span>` +
      `<output class="${over ? 'over' : ''}">${defaultText}</output>`;
    card.append(head);

    const validWps = p.key === 'q' && Array.isArray(waypoints)
      ? waypoints.filter((pt) => pt && Number.isFinite(pt.x) && Number.isFinite(pt.y))
      : [];

    let lo;
    let hi;
    if (hasValues) {
      lo = Math.min(...p.values);
      hi = Math.max(...p.values);
      if (validWps.length) {
        for (const pt of validWps) {
          lo = Math.min(lo, pt.y);
          hi = Math.max(hi, pt.y);
        }
      }
      if (p.limit != null && Number.isFinite(p.limit)) {
        lo = Math.min(lo, -p.limit);
        hi = Math.max(hi, p.limit);
      }
      const span = Math.max(hi - lo, 1e-6);
      lo -= span * 0.1;
      hi += span * 0.1;
    } else if (p.limit != null && Number.isFinite(p.limit) && p.limit > 0) {
      lo = -p.limit * 1.15;
      hi = p.limit * 1.15;
    } else {
      lo = -1;
      hi = 1;
    }

    const mapX = (tv) => pad.l + ((tv - tMin) / (tMax - tMin)) * iw;
    const mapY = (vv) => pad.t + ih - ((vv - lo) / (hi - lo)) * ih;

    const svg = el('svg', { viewBox: `0 0 ${w} ${h}`, width: w, height: h }, card);

    // Zero line
    if (lo <= 0 && hi >= 0) {
      el('line', { x1: pad.l, x2: pad.l + iw, y1: mapY(0), y2: mapY(0), class: 'zero' }, svg);
    }

    // Danger shading & dashed ±limit lines
    if (p.limit != null && Number.isFinite(p.limit)) {
      const yHi = mapY(p.limit);
      const yLo = mapY(-p.limit);
      if (yHi > pad.t) {
        el('rect', { x: pad.l, y: pad.t, width: iw, height: Math.max(0, yHi - pad.t), fill: 'var(--fail)', opacity: 0.07 }, svg);
      }
      if (yLo < pad.t + ih) {
        el('rect', { x: pad.l, y: yLo, width: iw, height: Math.max(0, pad.t + ih - yLo), fill: 'var(--fail)', opacity: 0.07 }, svg);
      }
      for (const lv of [p.limit, -p.limit]) {
        el('line', {
          x1: pad.l, x2: pad.l + iw, y1: mapY(lv), y2: mapY(lv),
          stroke: 'var(--fail)', 'stroke-width': 1.1, 'stroke-dasharray': '4 3', opacity: 0.85,
        }, svg);
      }
    }

    // Y ticks (min / mid / max)
    for (const [yy, vv] of [[pad.t + 8, hi], [pad.t + ih / 2 + 4, 0.5 * (lo + hi)], [pad.t + ih, lo]]) {
      const tx = el('text', { x: pad.l - 6, y: yy, 'text-anchor': 'end' }, svg);
      tx.textContent = fmtNum(vv);
    }
    // X ticks
    for (let i = 0; i <= 2; i++) {
      const tv = tMin + ((tMax - tMin) * i) / 2;
      const tx = el('text', { x: mapX(tv), y: h - 4, 'text-anchor': i === 0 ? 'start' : (i === 2 ? 'end' : 'middle') }, svg);
      tx.textContent = xUnit ? `${tv.toFixed(3)}${xUnit}` : `${xLabel}=${tv.toFixed(2)}`;
    }

    if (hasValues) {
      // Signal polyline
      const d = p.values.map((v, i) => `${i === 0 ? 'M' : 'L'}${mapX(t[i]).toFixed(1)},${mapY(v).toFixed(1)}`).join('');
      el('path', { d, fill: 'none', stroke: p.color, 'stroke-width': 1.8, 'stroke-linejoin': 'round' }, svg);
      for (const pt of validWps) {
        el('circle', {
          cx: mapX(pt.x).toFixed(1),
          cy: mapY(pt.y).toFixed(1),
          r: 0.8,
          fill: 'var(--wp-dot, #ff6b00)',
          'pointer-events': 'none',
        }, svg);
      }
    } else {
      const et = el('text', {
        x: pad.l + iw / 2,
        y: pad.t + ih / 2 + 4,
        'text-anchor': 'middle',
        fill: 'var(--muted)',
        opacity: 0.8,
      }, svg);
      et.textContent = emptyLabel;
    }

    const cur = el('line', { x1: pad.l, x2: pad.l, y1: pad.t, y2: pad.t + ih, stroke: 'var(--text)', 'stroke-width': 1, opacity: 0.55, visibility: 'hidden' }, svg);
    cursors.push({ cur, mapX, hasValues });
    readouts.push({ out: head.querySelector('output'), p, defaultText, hasValues });

    svg.addEventListener('pointermove', (e) => {
      const r = svg.getBoundingClientRect();
      const px = ((e.clientX - r.left) / r.width) * w;
      const frac = Math.max(0, Math.min(1, (px - pad.l) / iw));
      const tv = tMin + frac * (tMax - tMin);
      const idx = Math.min(t.length - 1, Math.max(0, Math.round(frac * (t.length - 1))));
      for (const c of cursors) {
        if (!c.hasValues) continue;
        const cx = c.mapX(t[idx]).toFixed(1);
        c.cur.setAttribute('x1', cx);
        c.cur.setAttribute('x2', cx);
        c.cur.setAttribute('visibility', 'visible');
      }
      for (const ro of readouts) {
        if (!ro.hasValues) continue;
        ro.out.textContent = `${xLabel}=${tv.toFixed(3)}${xUnit} · ${fmtNum(ro.p.values[idx])} ${ro.p.unit}`;
      }
    });
    svg.addEventListener('pointerleave', () => {
      for (const c of cursors) c.cur.setAttribute('visibility', 'hidden');
      for (const ro of readouts) ro.out.textContent = ro.defaultText;
    });

    container.append(card);
  }
}
