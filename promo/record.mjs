// Frame-exact recording of one demo page, full screen, with a slow camera move.
//
//   node record.mjs URL OUT_DIR [--warm 6] [--secs 5] [--fps 30] [--theme dark] [--orbit PX] [--dolly WHEEL] [--w 1920] [--h 1080]
//
// The page's requestAnimationFrame and performance.now run on a virtual clock that
// advances 1/fps per frame, so the capture is smooth however slow WebGL is. Planning
// still runs in the page's Web Workers in real time; the warm-up gives it time to finish.
// --orbit drags the canvas sideways by PX pixels over the clip (OrbitControls) and
// --dolly scrolls the wheel by WHEEL in total (negative moves in).
import fs from 'node:fs';
import path from 'node:path';
import { launch, openPage } from './browser.mjs';

const argv = process.argv.slice(2);
const [url, outDir] = argv;
const opt = { warm: 6, secs: 5, fps: 30, theme: 'dark', orbit: 0, dolly: 0, w: 1920, h: 1080 };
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
for (let i = 0; i < Math.round(opt.warm * opt.fps); i++) { await step(); await sleep(15); }

fs.mkdirSync(outDir, { recursive: true });
const n = Math.round(opt.secs * opt.fps);
let mx = opt.w * 0.5, my = opt.h * 0.42;
if (opt.orbit) { await page.mouse.move(mx, my); await page.mouse.down(); }
for (let i = 0; i < n; i++) {
  if (opt.orbit) { mx += opt.orbit / n; await page.mouse.move(mx, my); }
  if (opt.dolly) await page.mouse.wheel({ deltaY: opt.dolly / n });
  await step();
  await sleep(5);
  await page.screenshot({ path: path.join(outDir, `f${String(i).padStart(5, '0')}.jpg`), type: 'jpeg', quality: 92 });
}
if (opt.orbit) await page.mouse.up();
await browser.close();
console.log(outDir, n, 'frames');
