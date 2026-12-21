# Promo video

Scripts that render the 40-second vegam promo video, with music, from the demo
pages in this repository. There are two formats: landscape (1920x1080) and
vertical for phones (1080x1920). Both run at 30 fps.

```sh
cd promo
npm ci
python3 -m pip install -r requirements.txt   # numpy and scipy, for the music
./build.sh 4 both   # 4 browsers at a time
```

`build.sh [JOBS] [h|v|both]` writes `build/vegam-promo.mp4` (landscape, `h`)
and `build/vegam-promo-vertical.mp4` (vertical, `v`), or both by default. Set `BPM` to change
the tempo: the cut and the music both follow it, so `BPM=100` gives a faster
34-second cut with shorter holds on the titles. The default is 84.

Needs Node 20+, Python 3 with `numpy` and `scipy`, `ffmpeg` and `curl`. On
the first run `build.sh` downloads the Inter and JetBrains Mono fonts from
Google Fonts (SIL Open Font License). Set `CHROME` to use a Chrome or
Chromium other than the one `npm ci` installs.

## How it works

1. **Footage.** `record.mjs` opens each demo in `shots.txt` (`shots-v.txt`
   for the vertical cut, in a tall window), fills the window with the 3D view
   (`fullbleed.js`), and records 5 s at 30 fps while it drags the camera
   slowly around the cell. The cut uses the first 4 s of each recording.
   Each line of the shot list can also turn and zoom the camera before the
   clip starts, which the vertical cut uses to fit each cell in a tall
   frame. The page's animation clock is stepped
   one frame at a time, so the capture is smooth however slow WebGL is.
   Planning still runs in the page's workers in real time; the warm-up in
   `shots.txt` gives it time to finish.
2. **Frames.** `index.html` and `fx.js` composite each frame in WebGL2: color
   grade, bloom, chromatic aberration, grain, the titles and six transitions
   (lens iris, noise dissolve, glitch, zoom blur, whip pan and cut). Every
   frame depends only on its index, so `render.mjs` renders ranges in
   parallel. Add `?v=1` to the page address for the vertical layout.
3. **Music.** `music.py` synthesizes the track at the chosen tempo from
   oscillators and noise, with no samples. The cut follows the same beat
   grid: at 84 BPM one bar is about 2.86 s.

The adhesive dispensing demo shows an empty 3D view in a window taller than it
is wide, so the vertical cut crops its landscape footage instead (`VCROP` in
`fx.js`).

Both browsers use SwiftShader for WebGL so that frames match across machines.
Set `GPU=1` to use the GPU instead (Metal on macOS), which is much faster
but can differ in small details. If a page can't get a WebGL context, that
clip or range fails and the build stops; run it again with fewer JOBS, and it
redoes only what's missing. Imports from jsDelivr are served from `node_modules` at the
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
