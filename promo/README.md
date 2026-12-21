# Promo video

Scripts that render the 34-second vegam promo video (1080p, 30 fps, with music)
from the demo pages in this repository.

```sh
cd promo
npm ci
./build.sh 4        # 4 browsers at a time; writes build/vegam-promo.mp4
```

Needs Node 20+, Python 3 with `numpy` and `scipy`, `ffmpeg` and `curl`. On
the first run `build.sh` downloads the Inter and JetBrains Mono fonts from
Google Fonts (SIL Open Font License). Set `CHROME` to use a Chrome or
Chromium other than the one `npm ci` installs.

## How it works

1. **Footage.** `record.mjs` opens each demo in `shots.txt`, fills the window
   with the 3D view (`fullbleed.js`), and records 5 s at 30 fps while it drags
   the camera slowly around the cell. The page's animation clock is stepped
   one frame at a time, so the capture is smooth however slow WebGL is.
   Planning still runs in the page's workers in real time; the warm-up in
   `shots.txt` gives it time to finish.
2. **Frames.** `index.html` and `fx.js` composite each frame in WebGL2: color
   grade, bloom, chromatic aberration, grain, the titles and six transitions
   (lens iris, noise dissolve, glitch, zoom blur, whip pan and cut). Every
   frame depends only on its index, so `render.mjs` renders ranges in
   parallel.
3. **Music.** `music.py` synthesizes a 100 BPM track from oscillators and
   noise, with no samples. The cut follows the same beat grid: one bar is
   2.4 s.

Both browsers use SwiftShader for WebGL so that frames match across machines.
Set `GPU=1` to use the GPU instead, which is much faster but can differ in
small details. Imports from jsDelivr are served from `node_modules` at the
versions pinned in `package.json`, and requests to any other host are dropped.

## Sources for the words and numbers

- Copy: [vegam.fyi](https://vegam.fyi/) and the
  [vegam README](https://github.com/hashb/vegam).
- "0.22 ms": the median compute time of vegam v0.0.2 for a UR5e move in
  [benchmarks/ur5e](../benchmarks/ur5e/) (constant-acceleration output,
  321 grid points, 60 trials, Apple M4 Max). "Fastest of four TOPP-RA
  engines at every grid size tested" is that benchmark's summary. The
  conditions are on screen.
- The acceleration plot: `accel.py` times the README example path with
  pyvegam 0.0.2, without and with a joint jerk limit, and writes
  `accel.json`. The jerk-limited move is longer (1.90 s against 1.70 s), and
  the plot's time axis shows that.
