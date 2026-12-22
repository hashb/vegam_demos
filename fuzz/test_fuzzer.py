"""Tests for fuzzer portability, slow-trajectory reporting, rejection checks, and platform detection."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fuzz.families import _gen_adversarial_invalid_inputs, _gen_bimanual_and_action_chunks
from fuzz.oracle import CaseSpec, verify_rejection


def _find_cpp_bin() -> Path | None:
    env = os.environ.get("VEGAM_FUZZ_BIN")
    if env and Path(env).is_file():
        return Path(env)
    for cand in (
        Path("/tmp/build-fuzz/vegam_fuzz_1m"),
        _ROOT / "build" / "fuzz" / "native" / "vegam_fuzz_1m",
    ):
        if cand.is_file():
            return cand
    return None


def test_c2_slow_bimanual_action_chunk_seeds() -> None:
    for seed in [21561255, 21561237]:
        report, _ = _gen_bimanual_and_action_chunks(seed)
        assert report["outcome"] == "PASS", f"seed {seed}: {report}"
        assert report["time_scaling"] > 1.05, f"seed {seed}: {report['time_scaling']}"
        assert report["slow_trajectory"] is True, f"seed {seed} was not counted as slow"
    for seed in [21561281, 21561267]:
        report, _ = _gen_bimanual_and_action_chunks(seed)
        assert report["outcome"] == "PASS", f"seed {seed}: {report}"
        assert report["slow_trajectory"] is (report["time_scaling"] > 1.05)


def test_c4_python_all_invalid_modes_pass() -> None:
    for mode in range(10):
        report, _ = _gen_adversarial_invalid_inputs(2000 + mode)
        assert report["outcome"] == "EXPECTED_REJECT", f"mode {mode}: {report}"


def test_c4_python_unrelated_exception_fails() -> None:
    spec = CaseSpec(
        family="adversarial_invalid_inputs",
        seed=0,
        algorithm="auto",
        dof=3,
        n_waypoints=4,
        expect_reject=True,
        expect_exc_type="ValueError",
        expect_msg_substr="non-negative",
    )
    bad = verify_rejection(spec, raised=RuntimeError("x"))
    assert bad["outcome"] == "ORACLE_FAIL"
    assert "wrong_reject_exception" in bad["failed_checks"]

    spec_status = CaseSpec(
        family="adversarial_invalid_inputs",
        seed=4,
        algorithm="auto",
        dof=3,
        n_waypoints=4,
        expect_reject=True,
        expect_status="ERR_FAIL_CONTROLLABLE",
        expect_msg_substr="zero limit",
    )
    bad2 = verify_rejection(spec_status, raised=RuntimeError("x"))
    assert bad2["outcome"] == "ORACLE_FAIL"
    assert "unexpected_reject_exception" in bad2["failed_checks"]


def test_c1_c4_c8_cpp_fuzzer() -> None:
    cpp_bin = _find_cpp_bin()
    if cpp_bin is None:
        pytest.skip("vegam_fuzz_1m binary not built")

    # C1: deterministic portable case generation across all 18 families (2 seeds each)
    from fuzz.families import FAMILIES

    for fam in (f.id for f in FAMILIES):
        for seed in (1001, 1002):
            out1 = subprocess.check_output([str(cpp_bin), "--case", f"{fam}:{seed}"], text=True)
            out2 = subprocess.check_output([str(cpp_bin), "--case", f"{fam}:{seed}"], text=True)
            d1 = json.loads(out1)
            d2 = json.loads(out2)
            assert d1["waypoints"] == d2["waypoints"], f"Non-deterministic waypoints for {fam}:{seed}"
            assert d1.get("vmax") == d2.get("vmax"), f"Non-deterministic vmax for {fam}:{seed}"
            wp0 = d1["waypoints"][0] if d1.get("waypoints") else []
            print(f"C1 {fam}:{seed} wp0={wp0[:3]} vmax={d1.get('vmax', d1.get('vmax_asym'))}")

    # C4: all 10 invalid-input modes pass strict status/exception/message checks
    for mode in range(10):
        out = subprocess.check_output(
            [str(cpp_bin), "--case", f"adversarial_invalid_inputs:{2000 + mode}"], text=True
        )
        d = json.loads(out)
        assert d["outcome"] == "EXPECTED_REJECT", f"C++ mode {mode}: {d}"

    # C8 + C2: summary records real platform and slow_count fields
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.check_call(
            [
                str(cpp_bin),
                "--total",
                "180",
                "--seed",
                "777000000",
                "--threads",
                "2",
                "--skip-narrow-drops",
                "--output-dir",
                tmp,
            ]
        )
        summary = json.loads((Path(tmp) / "raw_summary.json").read_text(encoding="utf-8"))
        plat = summary["meta"]["platform"]
        if platform.system() == "Linux":
            assert "Linux" in plat, f"Expected Linux platform, got {plat!r}"
        elif platform.system() == "Darwin":
            assert "macOS" in plat, f"Expected macOS platform, got {plat!r}"
        assert "slow_count" in summary["totals"]
        for fam_entry in summary["families"]:
            assert "slow_count" in fam_entry
            assert "worst_time_scaling" in fam_entry
        assert summary["meta"]["preset"] == "default"


def test_python_conservative_preset() -> None:
    from fuzz.families import (
        _gen_hairpin_reversals,
        _gen_path_varying_limits,
        set_conservative_options,
        use_conservative_options,
    )

    prev = use_conservative_options()
    set_conservative_options(True)
    try:
        rep_h, sp_h = _gen_hairpin_reversals(1001)
        rep_v, sp_v = _gen_path_varying_limits(1000)
        assert rep_h["outcome"] == "PASS", rep_h
        assert rep_v["outcome"] == "PASS", rep_v
        assert sp_h["options"]["conservative"] is True
        assert sp_v["options"]["conservative"] is True
    finally:
        set_conservative_options(prev)

    _, sp_def = _gen_hairpin_reversals(1001)
    assert sp_def["options"]["conservative"] is False


def test_cpp_conservative_preset() -> None:
    cpp_bin = _find_cpp_bin()
    if cpp_bin is None:
        pytest.skip("vegam_fuzz_1m binary not built")

    raw = subprocess.check_output(
        [str(cpp_bin), "--case", "hairpin_reversals:1001", "--conservative"], text=True
    )
    sp = json.loads(raw)
    assert sp["outcome"] == "PASS", sp
    assert sp["options"]["conservative"] is True

    with tempfile.TemporaryDirectory() as tmp:
        subprocess.check_call(
            [
                str(cpp_bin),
                "--total",
                "180",
                "--seed",
                "777000000",
                "--threads",
                "2",
                "--conservative",
                "--skip-narrow-drops",
                "--output-dir",
                tmp,
            ]
        )
        summary = json.loads((Path(tmp) / "raw_summary.json").read_text(encoding="utf-8"))
        assert summary["meta"]["preset"] == "conservative"
        assert summary["totals"]["solver_fail"] == 0
        assert summary["totals"]["oracle_fail"] == 0
        assert summary["totals"]["exception"] == 0
