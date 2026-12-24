#!/usr/bin/env bash
# Replay the slowest benchmark path of each length on a simulated UR5e and write Rerun files to build/ursim/runs.
# Needs Docker, uv and the build of `make bench-constraints`.
set -euo pipefail
cd "$(dirname "$0")/../.."
rev=a5ec91b16e90afe71fd0d272056536c948a02de9 # https://github.com/hashb/vegam/pull/58
planner="build/bench/constraints-$rev/constraint_scaling"
image=universalrobots/ursim_e-series:5.26.3
out=build/ursim
mkdir -p "$out/runs"

cmake --build "$(dirname "$planner")"
printf '%s 3 11 on\n' very-short short medium long | "$planner" motions > "$out/motions.csv"

if ! docker ps --format '{{.Names}}' | grep -qx vegam-ursim; then
  # Only the robot's screen is published, and only on this computer: http://localhost:6080/vnc.html
  docker run -d --rm --name vegam-ursim --platform linux/amd64 -e ROBOT_MODEL=UR5 -p 127.0.0.1:6080:6080 "$image"
fi
docker build -q -t vegam-ursim-client benchmarks/ursim
docker run --rm --network container:vegam-ursim -v "$PWD/benchmarks/ursim:/work:ro" -v "$PWD/$out:/data" \
  vegam-ursim-client python -u replay.py --motions /data/motions.csv --out /data/runs
uv run --no-project --python 3.12 --with rerun-sdk==0.47.0 --with numpy python benchmarks/ursim/to_rrd.py "$out/runs"
echo "Stop the simulator with: docker stop vegam-ursim"
