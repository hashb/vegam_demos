#!/usr/bin/env bash
# Builds the vegam promo video: records the demo footage, renders the frames, synthesizes
# the music and muxes them into promo/build/vegam-promo.mp4.
#
#   cd promo && npm install && ./build.sh [JOBS]
#
# Needs Node 20+, Python 3 with numpy and scipy, ffmpeg and curl. JOBS (default 3) is how many
# browsers record or render at once. Footage already in build/footage is reused; delete a
# demo's folder to record it again.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(dirname "$HERE"); JOBS=${1:-3}; PORT=${PORT:-8765}
BUILD="$HERE/build"; mkdir -p "$BUILD/footage" "$BUILD/frames" "$BUILD/fonts"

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

# 1. Footage: 5 s per demo at 30 fps, full screen, dark theme, with a slow camera move.
grep -v '^#' "$HERE/shots.txt" | while read -r demo warm orbit dolly; do
  [ -z "$demo" ] && continue
  [ -s "$BUILD/footage/$demo/f00149.jpg" ] && continue
  echo "node '$HERE/record.mjs' http://127.0.0.1:$PORT/$demo/ '$BUILD/footage/$demo' --warm $warm --orbit $orbit --dolly $dolly"
done | xargs -P "$JOBS" -I{} sh -c '{}'

# 2. Frames: 1008 at 30 fps, split across JOBS browsers.
N=1008; STEP=$(( (N + JOBS - 1) / JOBS ))
for j in $(seq 0 $((JOBS - 1))); do
  node "$HERE/render.mjs" "http://127.0.0.1:$PORT/promo/index.html" "$BUILD/frames" $((j * STEP)) $(((j + 1) * STEP)) &
done
wait

# 3. Music, then the video.
python3 "$HERE/music.py" "$BUILD/music.wav"
ffmpeg -y -loglevel error -framerate 30 -i "$BUILD/frames/f%05d.jpg" -i "$BUILD/music.wav" \
  -c:v libx264 -preset slow -crf 21 -maxrate 9M -bufsize 18M -pix_fmt yuv420p \
  -c:a aac -b:a 256k -shortest -movflags +faststart "$BUILD/vegam-promo.mp4"
echo "$BUILD/vegam-promo.mp4"
