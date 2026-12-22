#!/usr/bin/env bash
# Run the issue-driven TOPP fuzzing suites (Python 9.3K or native C++17 1M) or redraw plots.
set -euo pipefail
cd "$(dirname "$0")/.."

mode=${1:-all}
shift || true
case "$mode" in
  all|quick|plots|1m|1m-quick|1m-plots|serve|case) ;;
  *) echo "Usage: bash scripts/fuzz.sh [all|quick|plots|1m|1m-quick|1m-plots|serve|case] [--publish]" >&2; exit 2 ;;
esac

publish=0
for arg in "$@"; do
  if [[ "$arg" == "--publish" ]]; then publish=1; fi
done

export MPLCONFIGDIR="$PWD/build/fuzz/matplotlib" MPLBACKEND=Agg

pick_python() {
  if [[ -x "$PWD/build/bench/env/bin/python" ]] && "$PWD/build/bench/env/bin/python" -c "import vegam, numpy, matplotlib" 2>/dev/null; then
    echo "$PWD/build/bench/env/bin/python"
  elif [[ -x "$PWD/../vegam/.venv/bin/python" ]] && "$PWD/../vegam/.venv/bin/python" -c "import vegam, numpy, matplotlib" 2>/dev/null; then
    echo "$PWD/../vegam/.venv/bin/python"
  elif command -v python3 >/dev/null && python3 -c "import vegam, numpy, matplotlib" 2>/dev/null; then
    command -v python3
  elif command -v uv >/dev/null; then
    local env_dir="$PWD/build/fuzz/env"
    if [[ ! -x "$env_dir/bin/python" ]]; then
      uv venv --python 3.12 "$env_dir" >&2
    fi
    uv pip install --python "$env_dir/bin/python" pyvegam numpy matplotlib >&2
    echo "$env_dir/bin/python"
  else
    echo "Install uv or provide a Python environment with vegam, numpy, and matplotlib." >&2
    exit 1
  fi
}

build_cpp_fuzzer() {
  local bdir="$PWD/build/fuzz/native"
  local vegam_src="${VEGAM_SOURCE_DIR:-$PWD/../vegam}"
  local prefix="${CMAKE_PREFIX_PATH:-}"
  if [[ -d "$PWD/build/bench/eigen" ]]; then
    prefix="$PWD/build/bench/eigen${prefix:+:$prefix}"
  fi
  cmake -S fuzz -B "$bdir" -DCMAKE_BUILD_TYPE=Release \
    -DVEGAM_SOURCE_DIR="$vegam_src" \
    ${prefix:+-DCMAKE_PREFIX_PATH="$prefix"}
  cmake --build "$bdir" -j
}

PY="$(pick_python)"

case "$mode" in
  plots)
    mkdir -p "$PWD/build/fuzz/plots"
    "$PY" fuzz/plot_results.py --input-dir fuzz/results --output-dir build/fuzz/plots
    ;;
  quick)
    "$PY" fuzz/run_fuzz.py --quick --output-dir build/fuzz/quick --plot
    ;;
  all)
    if [[ "$publish" == 1 ]]; then
      "$PY" fuzz/run_fuzz.py --cases-per-family 600 --output-dir fuzz/results --plot
    else
      "$PY" fuzz/run_fuzz.py --cases-per-family 600 --output-dir build/fuzz/results --plot
    fi
    ;;
  1m-plots)
    mkdir -p "$PWD/build/fuzz/1m-plots"
    "$PY" fuzz/plot_results.py --input-dir fuzz/results/extended-1m --output-dir build/fuzz/1m-plots
    ;;
  1m-quick)
    build_cpp_fuzzer
    rc=0
    "$PWD/build/fuzz/native/vegam_fuzz_1m" --total 10000 --output-dir "$PWD/build/fuzz/1m-quick" || rc=$?
    "$PY" fuzz/finalize_extended.py --dir "$PWD/build/fuzz/1m-quick"
    exit "$rc"
    ;;
  1m)
    build_cpp_fuzzer
    local_out="$PWD/build/fuzz/extended-1m"
    if [[ "$publish" == 1 ]]; then local_out="$PWD/fuzz/results/extended-1m"; fi
    rc=0
    "$PWD/build/fuzz/native/vegam_fuzz_1m" --total 1000000 --output-dir "$local_out" || rc=$?
    "$PY" fuzz/finalize_extended.py --dir "$local_out"
    exit "$rc"
    ;;
  serve)
    "$PY" fuzz/serve.py "$@"
    ;;
  case)
    "$PY" fuzz/run_case.py "$@"
    ;;
esac
