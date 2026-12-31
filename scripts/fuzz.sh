#!/usr/bin/env bash
# Run the issue-driven TOPP fuzzing suites (Python 9.3K or native C++17 1M) or redraw plots.
set -euo pipefail
cd "$(dirname "$0")/.."

mode=${1:-all}
shift || true
case "$mode" in
  all|quick|plots|both|both-quick|1m|1m-quick|1m-plots|1m-both|1m-both-quick|all-both|serve|case) ;;
  *) echo "Usage: bash scripts/fuzz.sh [all|quick|plots|both|both-quick|1m|1m-quick|1m-plots|1m-both|1m-both-quick|all-both|serve|case] [--preset fast|strict] [--planner mixed|toppra3|zuegig] [--publish]" >&2; exit 2 ;;
esac

publish=0
preset="fast"
planner="mixed"
pass_args=()
if [[ "$mode" == case || "$mode" == serve ]]; then
  # run_case.py and serve.py parse their own options
  pass_args=("$@")
  set --
fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --publish)
      publish=1
      shift
      ;;
    --preset)
      preset="${2:-}"
      shift 2
      ;;
    --planner)
      planner="${2:-}"
      shift 2
      ;;
    *)
      pass_args+=("$1")
      shift
      ;;
  esac
done
case "$preset" in
  fast|strict) ;;
  *) echo "Invalid --preset '$preset' (expected fast or strict)." >&2; exit 2 ;;
esac
# The native suite can plan every family that fits with one planner. The Python suite
# has no such option: it always uses TOPPRA and TOPPRA3.
case "$planner" in
  mixed) planner_suffix="" ;;
  toppra3|zuegig) planner_suffix="-$planner" ;;
  *) echo "Invalid --planner '$planner' (expected mixed, toppra3, or zuegig)." >&2; exit 2 ;;
esac
if [[ "$planner" != mixed && "$mode" != 1m* ]]; then
  echo "--planner is only supported with the 1m modes." >&2
  exit 2
fi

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

python_out_dir() {
  local p=$1 is_quick=${2:-0}
  if [[ "$is_quick" == 1 ]]; then
    if [[ "$p" == strict ]]; then echo "$PWD/build/fuzz/quick-strict"; else echo "$PWD/build/fuzz/quick"; fi
  elif [[ "$publish" == 1 ]]; then
    if [[ "$p" == strict ]]; then echo "$PWD/fuzz/results/strict"; else echo "$PWD/fuzz/results"; fi
  else
    if [[ "$p" == strict ]]; then echo "$PWD/build/fuzz/results/strict"; else echo "$PWD/build/fuzz/results"; fi
  fi
}

cpp_out_dir() {
  local p=$1 is_quick=${2:-0}
  local name="$planner_suffix"
  if [[ "$p" == strict ]]; then name+="-strict"; fi
  if [[ "$is_quick" == 1 ]]; then
    echo "$PWD/build/fuzz/1m-quick$name"
  elif [[ "$publish" == 1 ]]; then
    echo "$PWD/fuzz/results/extended-1m$name"
  else
    echo "$PWD/build/fuzz/extended-1m$name"
  fi
}

run_python_fuzz() {
  local p=$1 is_quick=${2:-0}
  local out_dir
  out_dir="$(python_out_dir "$p" "$is_quick")"
  local args=(--preset "$p" --output-dir "$out_dir" --plot)
  if [[ "$is_quick" == 1 ]]; then
    args+=(--quick)
  else
    args+=(--cases-per-family 600)
  fi
  echo "Running Python fuzz (preset=$p) -> $out_dir"
  "$PY" fuzz/run_fuzz.py "${args[@]}"
}

run_cpp_fuzz() {
  local p=$1 total=$2 is_quick=${3:-0}
  local out_dir
  out_dir="$(cpp_out_dir "$p" "$is_quick")"
  local preset_flag="--fast"
  if [[ "$p" == strict ]]; then preset_flag="--strict"; fi
  echo "Running C++ fuzz (planner=$planner, preset=$p, total=$total) -> $out_dir"
  local rc=0
  "$PWD/build/fuzz/native/vegam_fuzz_1m" --total "$total" "$preset_flag" --planner "$planner" --output-dir "$out_dir" || rc=$?
  "$PY" fuzz/finalize_extended.py --dir "$out_dir" --planner "$planner"
  return "$rc"
}

PY="$(pick_python)"

case "$mode" in
  plots)
    in_dir="$(python_out_dir "$preset" 0)"
    if [[ "$publish" == 0 ]]; then in_dir="fuzz/results$([[ "$preset" == strict ]] && echo /strict || true)"; fi
    mkdir -p "$PWD/build/fuzz/plots"
    "$PY" fuzz/plot_results.py --input-dir "$in_dir" --output-dir build/fuzz/plots
    ;;
  quick)
    run_python_fuzz "$preset" 1
    ;;
  all)
    run_python_fuzz "$preset" 0
    ;;
  both-quick)
    rc=0
    run_python_fuzz fast 1 || rc=$?
    run_python_fuzz strict 1 || rc=$?
    exit "$rc"
    ;;
  both)
    rc=0
    run_python_fuzz fast 0 || rc=$?
    run_python_fuzz strict 0 || rc=$?
    exit "$rc"
    ;;
  1m-plots)
    in_dir="fuzz/results/extended-1m$planner_suffix$([[ "$preset" == strict ]] && echo -strict || true)"
    mkdir -p "$PWD/build/fuzz/1m-plots"
    "$PY" fuzz/plot_results.py --input-dir "$in_dir" --output-dir build/fuzz/1m-plots
    ;;
  1m-quick)
    build_cpp_fuzzer
    run_cpp_fuzz "$preset" 10000 1
    ;;
  1m)
    build_cpp_fuzzer
    run_cpp_fuzz "$preset" 1000000 0
    ;;
  1m-both-quick)
    build_cpp_fuzzer
    rc=0
    run_cpp_fuzz fast 10000 1 || rc=$?
    run_cpp_fuzz strict 10000 1 || rc=$?
    exit "$rc"
    ;;
  1m-both)
    build_cpp_fuzzer
    rc=0
    run_cpp_fuzz fast 1000000 0 || rc=$?
    run_cpp_fuzz strict 1000000 0 || rc=$?
    exit "$rc"
    ;;
  all-both)
    build_cpp_fuzzer
    rc=0
    run_python_fuzz fast 0 || rc=$?
    run_python_fuzz strict 0 || rc=$?
    run_cpp_fuzz fast 1000000 0 || rc=$?
    run_cpp_fuzz strict 1000000 0 || rc=$?
    exit "$rc"
    ;;
  serve)
    "$PY" fuzz/serve.py "${pass_args[@]}"
    ;;
  case)
    "$PY" fuzz/run_case.py "${pass_args[@]}"
    ;;
esac
