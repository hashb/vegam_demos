#!/usr/bin/env bash
# Rebuild the recorded benchmark workloads without modifying source checkouts.
set -euo pipefail
cd "$(dirname "$0")/.."
mode=${1:-all}
shift || true
case "$mode" in
  all|quick|ur5e|constraints|plots|both|both-quick) ;;
  *) echo "Usage: bash scripts/bench.sh [all|quick|ur5e|constraints|plots|both|both-quick] [--preset fast|strict|both] [--stepped] [--publish]" >&2; exit 2 ;;
esac

preset="fast"
publish=0
stepped=0
if [[ "$mode" == both || "$mode" == both-quick ]]; then
  preset="both"
fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --preset)
      preset="${2:-}"
      shift 2
      ;;
    --stepped)
      stepped=1
      shift
      ;;
    --publish)
      publish=1
      shift
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done
case "$preset" in
  fast|strict|both) ;;
  *) echo "Invalid --preset '$preset' (expected fast, strict, or both)." >&2; exit 2 ;;
esac
if [[ "$stepped" == 1 && "$mode" != constraints ]]; then
  echo "--stepped is only supported with the constraints mode." >&2
  exit 2
fi

work="$PWD/build/bench"
results="$work/results"
if [[ "$publish" == 1 ]]; then
  results="$PWD/benchmarks/results/apple-silicon"
fi
export MPLCONFIGDIR="$work/matplotlib" MPLBACKEND=Agg
studies=(solver_scaling waypoint_quality grid_convergence path_blending scene_retiming)

require() {
  command -v "$1" >/dev/null || { echo "Install $1 before running the benchmarks." >&2; exit 1; }
}

require uv
if [[ ! -x "$work/env/bin/python" ]]; then uv venv --python 3.12.13 "$work/env"; fi
export VIRTUAL_ENV="$work/env"
export PATH="$VIRTUAL_ENV/bin:$PATH"
uv pip install numpy==2.5.5 matplotlib==3.11.2

if [[ "$mode" == plots ]]; then
  results="$work/plots"
  mkdir -p "$results/ur5e"
  cp benchmarks/ur5e/results/apple-silicon/{summary,scaling}.csv "$results/ur5e/"
  python benchmarks/ur5e/report.py "$results/ur5e"
  mkdir -p "$results/constraints"
  cp benchmarks/constraints/results/{summary,paths}.csv "$results/constraints/"
  python benchmarks/constraints/constraint_plots.py "$results/constraints"
  for study in "${studies[@]}"; do
    mkdir -p "$results/$study"
    cp "benchmarks/results/apple-silicon/$study/summary.csv" "$results/$study/"
    python benchmarks/run_study.py "$study" --directory "$results/$study" --plot-only
  done
  echo "Benchmark plots: $results"
  exit 0
fi

for tool in git cmake curl tar; do require "$tool"; done
mkdir -p "$work/src"
export CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-4}
export CMAKE_PREFIX_PATH="$work/eigen${CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}"

# Use local Git objects when available, otherwise fetch just the pinned commit.
# Export into a separate tree so neither the build nor checkout touches user files.
export_source() {
  local repo=$1 remote=$2 rev=$3 dest=$4
  if [[ -f "$dest/.exported" ]]; then return; fi
  if ! git -C "$repo" cat-file -e "$rev^{commit}" 2>/dev/null; then
    repo="$work/src/$rev.git"
    git init --quiet --bare "$repo"
    if ! git -C "$repo" fetch --depth=1 "$remote" "$rev"; then
      echo "Could not fetch $rev from $remote. Check repository access or provide a local checkout containing this commit." >&2
      exit 1
    fi
  fi
  mkdir -p "$dest"
  git -C "$repo" archive "$rev" | tar -x -C "$dest"
  touch "$dest/.exported"
}

vegam_src_arg="${VEGAM_SOURCE_DIR:-../vegam}"

# The constraint benchmark compares two vegam versions and needs nothing else.
if [[ "$mode" == constraints ]]; then
  before_rev=${BEFORE_REV:-f110d38720765f9397224be503a6e3af191062ac}  # main
  after_rev=${AFTER_REV:-a5ec91b16e90afe71fd0d272056536c948a02de9}  # https://github.com/hashb/vegam/pull/58
  uv pip install ninja==1.13.2
  for rev in "$before_rev" "$after_rev"; do
    export_source "$vegam_src_arg" https://github.com/hashb/vegam.git "$rev" "$work/src/$rev"
  done
  bash "$work/src/$before_rev/tools/install_eigen.sh" "$work/eigen" 3.4.0 > "$work/eigen.log" || {
    tail -20 "$work/eigen.log" >&2
    exit 1
  }
  for rev in "$before_rev" "$after_rev"; do
    cmake -S benchmarks/constraints -B "$work/constraints-$rev" -GNinja -DCMAKE_BUILD_TYPE=Release \
      -DVEGAM_SOURCE_DIR="$work/src/$rev"
    cmake --build "$work/constraints-$rev"
  done
  constraint_args=()
  if [[ "$stepped" == 1 ]]; then
    constraint_args=(--stepped)
    if [[ "$publish" == 1 ]]; then
      results="$PWD/benchmarks/constraints/results/stepped"
    else
      results="$results/constraints-stepped"
    fi
  elif [[ "$publish" == 1 ]]; then
    results="$PWD/benchmarks/constraints/results"
  else
    results="$results/constraints"
  fi
  python benchmarks/constraints/run.py --before "$work/constraints-$before_rev/constraint_scaling" \
    --after "$work/constraints-$after_rev/constraint_scaling" --directory "$results" \
    "${constraint_args[@]+"${constraint_args[@]}"}"
  echo "Benchmark reports: $results"
  exit 0
fi

vegam_rev=ff7ceb8a8bee2366a5cc7681e771464f0a589fae  # v0.0.7
stock_rev=7a7bbcaa1a47c324964d4f013a1e21642edc9eac
patched_rev=125d6fcca23a46d68b2a3cbb16f407325c8a5f38
vamp_rev=7a5052da0565ac17825af217ea82978ad46b28f6
stock="$work/src/$stock_rev"
patched="$work/src/$patched_rev"

if [[ "${VEGAM_USE_LOCAL:-0}" == 1 ]]; then
  vegam="$(cd "$vegam_src_arg" && pwd)"
else
  vegam="$work/src/$vegam_rev"
  export_source "$vegam_src_arg" https://github.com/hashb/vegam.git "$vegam_rev" "$vegam"
fi
export_source "${TOPPRA_SOURCE_DIR:-../toppra}" https://github.com/hashb/toppra.git "$stock_rev" "$stock"
export_source "${TOPPRA_SOURCE_DIR:-../toppra}" https://github.com/hashb/toppra.git "$patched_rev" "$patched"

uv pip install scipy==1.18.1 Cython==3.3.2 \
  setuptools==84.2.1 wheel==0.48.0 pybind11==3.0.1 nanobind==3.1.0 \
  scikit-build-core==0.12.2 ninja==1.13.2 pytest
bash "$vegam/tools/install_eigen.sh" "$work/eigen" 3.4.0 > "$work/eigen.log" || {
  tail -20 "$work/eigen.log" >&2
  exit 1
}
uv pip install --no-build-isolation --reinstall-package toppra -e "$stock/python"
# Always rebuild, so that a cached wheel never hides a change of revision or compiler.
uv pip install --no-build-isolation --no-cache --reinstall-package vegam "$vegam" -Ccmake.build-type=Release -Ccmake.define.CMAKE_CXX_STANDARD=17

build_variant() {
  cmake -S benchmarks/ur5e -B "$work/$1" -GNinja -DCMAKE_BUILD_TYPE=Release \
    -DTOPPRA_SOURCE_DIR="$2" -DPython_EXECUTABLE="$VIRTUAL_ENV/bin/python" \
    -Dpybind11_DIR="$(python -m pybind11 --cmakedir)"
  cmake --build "$work/$1"
}
build_variant stock "$stock"
build_variant patched "$patched"

fetch_resource() {
  local file=$1 blob=$2
  curl -fsSL --retry 3 "https://raw.githubusercontent.com/KavrakiLab/vamp/$vamp_rev/resources/$file" \
    -o "$resources/$file"
  if [[ "$(git hash-object "$resources/$file")" != "$blob" ]]; then
    echo "Unexpected contents for VAMP resource $file" >&2
    exit 1
  fi
}

if [[ "$mode" != ur5e ]]; then
  cmake -S benchmarks -B "$work/native" -GNinja -DCMAKE_BUILD_TYPE=Release -DVEGAM_SOURCE_DIR="$vegam"
  cmake --build "$work/native"
  uv pip install fire==0.7.1 tqdm==4.70.2 pyyaml==6.0.5 typing-extensions==4.16.0
  uv pip install --no-build-isolation vamp-planner==0.6.4 \
    -C 'cmake.define.VAMP_ROBOT_MODULES=ur5;panda' -C 'cmake.define.VAMP_ROBOT_STRUCTS=UR5;Panda'
  resources="$work/src/$vamp_rev/resources"
  if [[ ! -s "$resources/ur5/problems.json" ]]; then
    mkdir -p "$resources/ur5"
    fetch_resource problem_tar_to_pkl_json.py 5cc080ab27f8f96216f982dc643edc2c2f23c389
    fetch_resource ur5/problems.tar.bz2 2d2600d8cf31da0f97b4d58cefec571492289846
    python "$resources/problem_tar_to_pkl_json.py" --robot ur5
  fi
fi

# Keep the smoke run separate so it never replaces the full set of results.
is_quick=0
if [[ "$mode" == quick || "$mode" == both-quick ]]; then
  is_quick=1
  results="$work/quick"
fi

# Let the machine settle after the builds. Timings taken right after them are up to 1.5x slower.
if [[ "$is_quick" == 0 ]]; then sleep 30; fi

ur5e_args=()
if [[ "$is_quick" == 1 ]]; then
  ur5e_args=(--warmups 0 --reps 1)
fi
ur5e_results="$results/ur5e"
if [[ "$publish" == 1 && "$is_quick" == 0 ]]; then
  ur5e_results="$PWD/benchmarks/ur5e/results/apple-silicon"
fi
python benchmarks/ur5e/run.py --stock "$work/stock" --optimized "$work/patched" \
  --directory "$ur5e_results" "${ur5e_args[@]}"

if [[ "$mode" != ur5e ]]; then
  if [[ "$preset" == both ]]; then
    presets=(fast strict)
  else
    presets=("$preset")
  fi
  for p in "${presets[@]}"; do
    out_root="$results"
    if [[ "$p" == strict ]]; then
      out_root="$results/strict"
    fi
    for study in "${studies[@]}"; do
      study_args=(--directory "$out_root/$study" --preset "$p")
      case "$study" in
        # These solves take well under a millisecond, so they need more repeats for a stable median.
        solver_scaling|waypoint_quality) study_args+=(--bin-dir "$work/native" --warmups 3 --reps 50) ;;
        scene_retiming) study_args+=(--vamp-resources "$resources") ;;
      esac
      if [[ "$is_quick" == 1 ]]; then
        study_args+=(--warmups 0 --reps 1)
        case "$study" in
          grid_convergence|scene_retiming) study_args+=(--problems 2) ;;
          path_blending) study_args+=(--paths 1) ;;
        esac
      fi
      echo "Running $study (preset=$p)"
      python benchmarks/run_study.py "$study" "${study_args[@]}"
    done
  done
fi
echo "Benchmark reports: $results"
