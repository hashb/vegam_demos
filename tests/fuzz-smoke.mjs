// Run with node tests/fuzz-smoke.mjs from the gallery root.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import createVegam from '../wasm/vegam/vegam.js';
import { replaySpecimen } from '../fuzz/web/replay.js';

const readJson = (rel) => JSON.parse(readFileSync(new URL('../' + rel, import.meta.url), 'utf8'));

function checkDataset(dir, minCases, expectedFamilies, planner) {
  const summary = readJson(`${dir}/summary.json`);
  const specBundle = readJson(`${dir}/specimens.json`);

  assert.ok(summary.meta && summary.totals && Array.isArray(summary.families) && Array.isArray(summary.repos));
  assert.equal(summary.repos.length, 12, `${dir}: expected 12 repos, got ${summary.repos.length}`);
  assert.equal(summary.families.length, expectedFamilies, `${dir}: expected ${expectedFamilies} families, got ${summary.families.length}`);
  assert.ok(summary.meta.total_cases >= minCases, `${dir}: expected >= ${minCases} cases, got ${summary.meta.total_cases}`);
  assert.ok(Number.isFinite(summary.totals.pass_rate_pct));
  assert.ok(summary.totals.median_solve_ms >= 0 && Number.isFinite(summary.totals.median_solve_ms));

  if (minCases === 1000000) assert.equal(summary.meta.planner, planner, `${dir}: wrong planner`);

  let sumCases = 0;
  for (const fam of summary.families) {
    assert.ok(fam.cases > 0, `${dir}: family ${fam.id} has 0 cases`);
    if (!['zuegig', 'cartesian_6dof_flips'].includes(fam.id)) {
      assert.ok(fam.issues.length > 0, `${dir}: family ${fam.id} has no mapped issues`);
    }
    assert.equal(
      fam.passed + fam.expected_reject + fam.solver_fail + fam.oracle_fail + fam.exception,
      fam.cases,
      `${dir}: outcome counts do not sum to cases for ${fam.id}`,
    );
    sumCases += fam.cases;
  }
  assert.equal(sumCases, summary.meta.total_cases, `${dir}: family case sum mismatch`);

  for (const repo of summary.repos) {
    assert.ok(repo.issue_count >= 1, `${dir}: repo ${repo.id} has no issues`);
    // A run with one planner leaves out the only family of some repositories
    if (!['toppra3', 'zuegig'].includes(planner)) assert.ok(repo.cases > 0, `${dir}: repo ${repo.id} has 0 linked cases`);
  }

  assert.ok(Array.isArray(specBundle.specimens) && specBundle.specimens.length >= expectedFamilies);
  return { summary, specBundle };
}

function replayCheck(vegam, label, specBundle, maxReplays, datasetVersion) {
  const sameVersion = datasetVersion === vegam.version();
  const replayable = specBundle.specimens.filter((s) => s.wasm_replayable);
  assert.ok(replayable.length >= 12, `${label}: expected >= 12 WASM-replayable specimens, got ${replayable.length}`);

  const seenFam = new Set();
  const picked = [];
  for (const sp of replayable) {
    if (!seenFam.has(sp.family)) {
      seenFam.add(sp.family);
      picked.push(sp);
    }
  }
  for (const sp of replayable) {
    if (picked.length >= maxReplays) break;
    if (!picked.includes(sp)) picked.push(sp);
  }

  let okCount = 0;
  let rejCount = 0;
  for (const sp of picked) {
    const res = replaySpecimen(vegam, sp, 101);
    if (sp.outcome === 'EXPECTED_REJECT') {
      assert.equal(res.ok, false, `${label}: expected WASM rejection for ${sp.id}`);
      assert.ok(res.message.length > 0, `${label}: empty rejection message for ${sp.id}`);
      rejCount++;
    } else if (sp.outcome === 'PASS') {
      assert.equal(res.ok, true, `${label}: WASM failed on passing specimen ${sp.id}: ${res.status} ${res.message}`);
      if (sp.native.duration_s != null && sp.native.duration_s > 0) {
        if (sp.path_type === 'spline_smoothed') {
          assert.ok(res.duration > 0 && Number.isFinite(res.duration), `${label}: invalid WASM duration for ${sp.id}`);
          if (res.vRatio != null) assert.ok(res.vRatio <= 1.005, `${label}: WASM vRatio ${res.vRatio} > 1.005 for ${sp.id}`);
          if (res.aRatio != null) assert.ok(res.aRatio <= 1.005, `${label}: WASM aRatio ${res.aRatio} > 1.005 for ${sp.id}`);
          if (res.jRatio != null) assert.ok(res.jRatio <= 1.005, `${label}: WASM jRatio ${res.jRatio} > 1.005 for ${sp.id}`);
        } else {
          // Keep strict 2% parity when WASM matches the dataset version; allow up to 15%
          // cross-version drift (e.g. v0.0.2 WASM vs v0.0.3 native grid/default changes).
          const relTol = sameVersion ? 0.02 : 0.15;
          const tol = Math.max(relTol * sp.native.duration_s, 2e-3);
          assert.ok(
            Math.abs(res.duration - sp.native.duration_s) <= tol,
            `${label}: duration mismatch for ${sp.id}: WASM ${res.duration} vs native ${sp.native.duration_s}`,
          );
        }
      }
      if (res.samples) {
        assert.ok(res.samples.q.every(Number.isFinite), `${label}: non-finite q in ${sp.id}`);
        assert.ok(res.samples.qd.every(Number.isFinite), `${label}: non-finite qd in ${sp.id}`);
        assert.ok(res.samples.qdd.every(Number.isFinite), `${label}: non-finite qdd in ${sp.id}`);
        assert.ok(res.samples.qddd.every(Number.isFinite), `${label}: non-finite qddd in ${sp.id}`);
      }
      okCount++;
    }
  }
  return { replayed: picked.length, okCount, rejCount };
}

const std = checkDataset('fuzz/results', 5000, 18);
const stdStrict = checkDataset('fuzz/results/strict', 5000, 18);
const ext = checkDataset('fuzz/results/extended-1m', 1000000, 20, 'mixed');
const extStrict = checkDataset('fuzz/results/extended-1m-strict', 1000000, 20, 'mixed');
const toppra3 = checkDataset('fuzz/results/extended-1m-toppra3', 1000000, 16, 'toppra3');
const toppra3Strict = checkDataset('fuzz/results/extended-1m-toppra3-strict', 1000000, 16, 'toppra3');
const zuegig = checkDataset('fuzz/results/extended-1m-zuegig', 1000000, 14, 'zuegig');
for (const { summary } of [ext, extStrict, toppra3, toppra3Strict, zuegig]) {
  assert.equal(summary.meta.total_cases, 1000000, 'Expected exactly 1000000 extended cases');
  assert.equal(summary.meta.vegam_version, ext.summary.meta.vegam_version);
}
assert.ok(zuegig.specBundle.specimens.every((s) => s.algorithm === 'zuegig'));

const vegam = await createVegam();
const rStd = replayCheck(vegam, 'standard', std.specBundle, 20, std.summary.meta.vegam_version);
const rExt = replayCheck(vegam, 'extended-1m', ext.specBundle, 20, ext.summary.meta.vegam_version);

const rToppra3 = replayCheck(vegam, 'extended-1m-toppra3', toppra3.specBundle, 20, toppra3.summary.meta.vegam_version);

console.log(
  `fuzz-smoke passed (wasm v${vegam.version()}): standard (${std.summary.meta.total_cases} cases, ${rStd.replayed} replays/${rStd.okCount} ok), ` +
  `standard-strict (${stdStrict.summary.meta.total_cases} cases), ` +
  `extended-1m (${ext.summary.meta.total_cases} cases, ${rExt.replayed} replays/${rExt.okCount} ok), ` +
  `extended-1m-strict (${extStrict.summary.meta.total_cases} cases), ` +
  `toppra3 (${rToppra3.replayed} replays/${rToppra3.okCount} ok), toppra3-strict, zuegig.`,
);
