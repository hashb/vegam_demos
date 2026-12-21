// Frame-exact recording of one demo page, full screen, with a slow camera move.
//
//   node record.mjs URL OUT_DIR [--warm 6] [--secs 5] [--fps 30] [--theme dark] [--orbit PX] [--dolly WHEEL]
//                [--turn PX] [--zoom WHEEL] [--w 1920] [--h 1080]
//
// The page's requestAnimationFrame and performance.now run on a virtual clock that
// advances 1/fps per frame, so the capture is smooth however slow WebGL is. Planning
// still runs in the page's Web Workers in real time; the warm-up gives it time to finish.
// --orbit drags the canvas sideways by PX pixels over the clip (OrbitControls) and
// --dolly scrolls the wheel by WHEEL in total (negative moves in, positive out). --turn and --zoom set up
// the camera the same way before the warm-up, to frame the cell before the clip starts.
import fs from 'node:fs';
import path from 'node:path';
import { launch, openPage } from './browser.mjs';

const argv = process.argv.slice(2);
const [url, outDir] = argv;
const opt = { turn: 0, zoom: 0, warm: 6, secs: 5, fps: 30, theme: 'dark', orbit: 0, dolly: 0, w: 1920, h: 1080 };
for (let i = 2; i < argv.length; i += 2) {
  const k = argv[i].replace(/^--/, ''), v = argv[i + 1];
  opt[k] = isNaN(+v) ? v : +v;
}
const fullbleed = fs.readFileSync(new URL('./fullbleed.js', import.meta.url), 'utf8');

const browser = await launch(opt.w, opt.h);
const page = await openPage(browser, { theme: opt.theme });
await page.evaluateOnNewDocument(() => {
  let virt = 0, id = 0;
  const queue = new Map();
  performance.now = () => virt;
  window.requestAnimationFrame = (cb) => { queue.set(++id, cb); return id; };
  window.cancelAnimationFrame = (i) => queue.delete(i);
  window.__vstep = (ms) => {
    virt += ms;
    const cbs = [...queue.values()]; queue.clear();
    for (const cb of cbs) { try { cb(virt); } catch (e) { console.error(e?.stack || e); } }
  };
});
await page.goto(url, { waitUntil: 'load', timeout: 180000 });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const dt = 1000 / opt.fps;
const step = () => page.evaluate((d) => window.__vstep(d), dt);
for (let i = 0; i < 40; i++) { await step(); await sleep(100); }   // modules, WASM and workers load
await page.evaluate(fullbleed);
// OrbitControls ignores the wheel while a drag is in progress, so drags and wheel steps
// take turns: each frame presses, moves and releases, then scrolls.
const sx = opt.w * 0.5, sy = opt.h * 0.42;
const drag = async (dx) => { await page.mouse.move(sx, sy); await page.mouse.down(); await page.mouse.move(sx + dx, sy, { steps: 2 }); await page.mouse.up(); };
for (let i = 0; i < 20 && (opt.turn || opt.zoom); i++) {
  if (opt.turn) await drag(opt.turn / 20);
  if (opt.zoom) { await page.mouse.move(sx, sy); await page.mouse.wheel({ deltaY: opt.zoom / 20 }); }
  await step();
}
for (let i = 0; i < Math.round(opt.warm * opt.fps); i++) { await step(); await sleep(15); }

fs.mkdirSync(outDir, { recursive: true });
const n = Math.round(opt.secs * opt.fps);
for (let i = 0; i < n; i++) {
  if (opt.orbit) await drag(opt.orbit / n);
  if (opt.dolly) { await page.mouse.move(sx, sy); await page.mouse.wheel({ deltaY: opt.dolly / n }); }
  await step();
  await sleep(5);
  await page.screenshot({ path: path.join(outDir, `f${String(i).padStart(5, '0')}.jpg`), type: 'jpeg', quality: 92 });
}
await browser.close();
if (page.webglFailed) {
  // Frames from a page without WebGL are blank: drop them so the next build records the clip again.
  fs.rmSync(outDir, { recursive: true, force: true });
  console.error(`${outDir}: the page could not create a WebGL context; try again with fewer JOBS`);
  process.exit(1);
}
console.log(outDir, n, 'frames');
