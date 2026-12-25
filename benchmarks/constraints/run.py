"""Time the same plans with two builds of constraint_scaling, then summarize and plot the results."""

import argparse
import csv
import io
import subprocess
from pathlib import Path

from constraint_plots import VERSIONS, aggregate, plot_all, slowest_paths, write_csv


def read(binary, mode, stepped=False):
    cmd = [str(binary.resolve())]
    if stepped:
        cmd.append("--stepped")
    cmd.append(mode)
    result = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True)
    return list(csv.DictReader(io.StringIO(result.stdout)))


def measure(builds, cases, reps, stepped=False):
    """Time each case with one build right after the other, so that both see the same machine speed."""
    extra = ["--stepped"] if stepped else []
    workers = {
        version: subprocess.Popen(
            [str(binary.resolve()), *extra, "time"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        for version, binary in builds.items()
    }
    trials = []
    try:
        for rep in range(-1, reps):  # the first pass is a warm-up
            print(f"Repetition {rep + 1}/{reps}", flush=True)
            for i, case in enumerate(cases):
                for version in list(workers)[:: -1 if (rep + i) % 2 else 1]:
                    worker = workers[version]
                    worker.stdin.write(" ".join(case.values()) + "\n")
                    answer = worker.stdout.readline()
                    if not answer:
                        raise RuntimeError(f"The {version} build stopped at {case}")
                    if rep >= 0:
                        trials.append(dict(case, version=version, rep=rep, compute_ms=float(answer)))
    finally:
        for worker in workers.values():
            worker.stdin.close()
            worker.wait()
    return trials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True, help="constraint_scaling built with the older vegam")
    parser.add_argument("--after", type=Path, required=True, help="constraint_scaling built with the newer vegam")
    parser.add_argument("--directory", type=Path, default=Path("build/constraints"))
    parser.add_argument("--reps", type=int, default=9, help="timed plans per case and build")
    parser.add_argument(
        "--stepped",
        action="store_true",
        help="scale all limits except JointTorque to 30%% on the outer thirds of the path",
    )
    args = parser.parse_args()
    if args.reps < 1:
        parser.error("Reps must be positive")

    builds = dict(zip(VERSIONS, (args.before, args.after), strict=True))
    checks = [
        dict(row, version=version)
        for version, binary in builds.items()
        for row in read(binary, "check", stepped=args.stepped)
    ]
    fields = ("length", "path", "constraints", "enforcement")
    cases = [{k: row[k] for k in fields} for row in checks if row["version"] == "before"]
    trials = measure(builds, cases, args.reps, stepped=args.stepped)
    summary = aggregate(trials, checks)
    slowest = slowest_paths(summary)
    positions = [
        row for row in read(args.after, "paths", stepped=args.stepped) if slowest[row["length"]] == row["path"]
    ]

    args.directory.mkdir(parents=True, exist_ok=True)
    write_csv(args.directory / "trials.csv", trials)
    write_csv(args.directory / "summary.csv", summary)
    write_csv(args.directory / "paths.csv", positions)
    plot_all(args.directory, stepped=args.stepped)


if __name__ == "__main__":
    main()
