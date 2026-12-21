#!/usr/bin/env bash
# Builds the vegam promo video: records the demo footage, renders the frames, synthesizes
# the music and muxes them.
#
#   cd promo && npm ci && ./build.sh [JOBS] [FORMAT]
#
# FORMAT is h (1920 x 1080, build/vegam-promo.mp4), v (1080 x 1920 for phones,
# build/vegam-promo-vertical.mp4) or both (the default). JOBS (default 3) is how many
# browsers record or render at once. BPM (default 84) sets the tempo of the music and the cut.
# Needs Node 20+, Python 3 with numpy and scipy, ffmpeg and curl. Footage already in
# build/footage or build/footage-v is reused; delete a demo's folder to record it again.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(dirname "$HERE")
JOBS=${1:-3}; FORMAT=${2:-both}; PORT=${PORT:-8765}; BPM=${BPM:-84}
BUILD="$HERE/build"; mkdir -p "$BUILD/fonts"

# Check the tools first, so a missing one doesn't stop the build halfway.
python3 -c 'import numpy, scipy' 2>/dev/null || {
  echo "build.sh: music.py needs numpy and scipy: python3 -m pip install -r requirements.txt" >&2; exit 1; }
for t in node ffmpeg curl; do command -v $t >/dev/null || { echo "build.sh: $t not found" >&2; exit 1; }; done
[ -d "$HERE/node_modules/puppeteer" ] || { echo "build.sh: run npm ci in promo/ first" >&2; exit 1; }

# Fonts (SIL Open Font License): Inter and JetBrains Mono from Google Fonts.
font() {  # family weight file
  [ -s "$BUILD/fonts/$3" ] && return
  local css url
  css=$(curl -fsSL -A 'Mozilla/5.0' "https://fonts.googleapis.com/css2?family=$1:wght@$2")
  url=$(grep -o 'https://[^)]*\.ttf' <<<"$css" | head -1)
  curl -fsSL "$url" -o "$BUILD/fonts/$3"
}
for w in 400 500 600 700 800; do font Inter $w Inter-$w.ttf; done
font 'JetBrains+Mono' 400 JetBrainsMono-Regular.ttf
font 'JetBrains+Mono' 600 JetBrainsMono-SemiBold.ttf

# Serve the repository: the demos, and this folder as /promo/.
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$ROOT" >/dev/null 2>&1 &
SERVER=$!; trap 'kill $SERVER' EXIT; sleep 1

python3 "$HERE/music.py" "$BUILD/music.wav" "$BPM"
N=$(python3 -c "print(round(14 * 2.4 * 100 / $BPM * 30))")   # 14 bars at 30 fps

build() {  # suffix shots-file size query output
  local sfx=$1 shots=$2 size=$3 query=$4 out=$5
  local foot="$BUILD/footage$sfx" frames="$BUILD/frames$sfx"
  mkdir -p "$foot" "$frames"
  # 1. Footage: 5 s per demo at 30 fps, full screen, dark theme, with a slow camera move.
  grep -v '^#' "$HERE/$shots" | while read -r demo warm orbit dolly turn zoom; do
    [ -z "$demo" ] && continue
    [ -s "$foot/$demo/f00149.jpg" ] && continue
    echo "node '$HERE/record.mjs' http://127.0.0.1:$PORT/$demo/ '$foot/$demo' --warm $warm --orbit $orbit --dolly $dolly --turn ${turn:-0} --zoom ${zoom:-0} $size"
  done | xargs -P "$JOBS" -I{} sh -c '{}' || {
    echo "build.sh: some demos failed to record (see above). Run build.sh again to record just those, with fewer JOBS if WebGL failed." >&2; exit 1; }
  # 2. Frames, split across JOBS browsers.
  local step=$(( (N + JOBS - 1) / JOBS )) pids=() ok=1
  for j in $(seq 0 $((JOBS - 1))); do
    node "$HERE/render.mjs" "http://127.0.0.1:$PORT/promo/index.html?bpm=$BPM$query" "$frames" $((j * step)) $(((j + 1) * step)) &
    pids+=($!)
  done
  # Wait for the renders only: the web server is a background job too and never exits.
  for p in "${pids[@]}"; do wait "$p" || ok=0; done
  [ $ok = 1 ] || { echo "build.sh: rendering failed (see above); try fewer JOBS" >&2; exit 1; }
  # 3. Video with the music.
  ffmpeg -y -loglevel error -framerate 30 -i "$frames/f%05d.jpg" -i "$BUILD/music.wav" \
    -c:v libx264 -preset slow -crf 21 -maxrate 9M -bufsize 18M -pix_fmt yuv420p \
    -c:a aac -b:a 256k -shortest -movflags +faststart "$BUILD/$out"
  echo "$BUILD/$out"
}
[ "$FORMAT" != v ] && build "" shots.txt "" "" vegam-promo.mp4
[ "$FORMAT" != h ] && build "-v" shots-v.txt "--w 1080 --h 1920" "&v=1" vegam-promo-vertical.mp4
exit 0
