"""Tests for the constraint benchmark's summary and its committed results."""

from pathlib import Path

import pytest
from constraint_plots import CONSTRAINTS, LENGTHS, VERSIONS, aggregate, plot_all, read_csv, slowest_paths, write_csv

RESULTS = Path(__file__).parent / "results"


def test_aggregate_and_slowest_path():
    trials, checks = [], []
    for version, path, times in [
        ("before", 0, (5, 3)),
        ("after", 0, (2, 1)),
        ("before", 1, (2, 2)),
        ("after", 1, (9, 3)),
    ]:
        case = dict(length="short", path=str(path), constraints="1", enforcement="on", version=version)
        trials += [dict(case, compute_ms=str(t)) for t in times]
        checks.append(dict(case, duration_s="1", calls="0", worst_ratio="1"))
    rows = aggregate(trials, checks)
    assert [r["compute_ms"] for r in rows] == [3, 1, 2, 3]
    assert [r["median_ms"] for r in rows] == [4, 1.5, 2, 6]
    assert all(r["trials"] == 2 for r in rows)
    assert slowest_paths(rows) == {"short": "1"}


def test_committed_results(tmp_path):
    summary, positions = read_csv(RESULTS / "summary.csv"), read_csv(RESULTS / "paths.csv")
    assert len(summary) == len(LENGTHS) * 4 * len(CONSTRAINTS) * 2 * len(VERSIONS)
    # Enforced motions stay within their limits, and both versions find the same ones.
    durations = {}
    for row in summary:
        if row["enforcement"] == "on":
            assert float(row["worst_ratio"]) < 1.001
            durations.setdefault((row["length"], row["path"], row["constraints"]), []).append(float(row["duration_s"]))
    for before, after in durations.values():
        assert after == pytest.approx(before, rel=0.02)
    slowest = slowest_paths(summary)
    assert {(r["length"], r["path"]) for r in positions} == set(slowest.items())

    write_csv(tmp_path / "summary.csv", summary)
    write_csv(tmp_path / "paths.csv", positions)
    plot_all(tmp_path)
    for length in LENGTHS:
        assert (tmp_path / f"{length}.png").read_bytes().startswith(b"\x89PNG")


def test_stepped_plots_and_runner_flags(tmp_path, monkeypatch):
    import run as constraint_run

    summary, positions = read_csv(RESULTS / "summary.csv"), read_csv(RESULTS / "paths.csv")
    write_csv(tmp_path / "summary.csv", summary)
    write_csv(tmp_path / "paths.csv", positions)
    plot_all(tmp_path, stepped=True)
    for length in LENGTHS:
        assert (tmp_path / f"{length}.png").read_bytes().startswith(b"\x89PNG")

    seen = []

    class FakeResult:
        stdout = "length,path,constraints,enforcement,duration_s,calls,worst_ratio\n"

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        return FakeResult()

    monkeypatch.setattr(constraint_run.subprocess, "run", fake_run)
    binary = tmp_path / "constraint_scaling"
    constraint_run.read(binary, "check", stepped=False)
    constraint_run.read(binary, "check", stepped=True)
    assert seen[0] == [str(binary.resolve()), "check"]
    assert seen[1] == [str(binary.resolve()), "--stepped", "check"]

    popen_cmds = []

    class FakeStdin:
        def write(self, _):
            pass

        def close(self):
            pass

    class FakeStdout:
        def readline(self):
            return "1.25\n"

    class FakeProc:
        def __init__(self, cmd, **kwargs):
            popen_cmds.append(cmd)
            self.stdin = FakeStdin()
            self.stdout = FakeStdout()

        def wait(self):
            return 0

    monkeypatch.setattr(constraint_run.subprocess, "Popen", FakeProc)
    cases = [{"length": "short", "path": "0", "constraints": "1", "enforcement": "on"}]
    constraint_run.measure({"before": binary, "after": binary}, cases, reps=1, stepped=True)
    assert popen_cmds == [[str(binary.resolve()), "--stepped", "time"]] * 2
