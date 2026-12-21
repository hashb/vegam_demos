// Renders frames [FROM, TO) of the promo compositor (index.html + fx.js) to JPEGs.
//   node render.mjs URL OUT_DIR FROM TO
// A URL with v=1 renders the vertical cut (1080 x 1920).
import path from 'node:path';
import fs from 'node:fs';
import { launch, openPage } from './browser.mjs';

const [url, out, from, to] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });
const vertical = new URL(url).searchParams.get('v') === '1';
const browser = await launch(vertical ? 1080 : 1920, vertical ? 1920 : 1080);
const page = await openPage(browser);
page.on('console', (m) => m.type() === 'error' && console.error(m.text().slice(0, 400)));
await page.goto(url, { waitUntil: 'load' });
await page.evaluate(() => window.ready).catch(() => {});
if (page.webglFailed || !(await page.evaluate(() => window.TOTAL_FRAMES))) { console.error('render: no WebGL context; try again with fewer JOBS'); process.exit(1); }
const end = Math.min(+to, await page.evaluate(() => window.TOTAL_FRAMES));
for (let i = +from; i < end; i++) {
  await page.evaluate((k) => window.renderFrame(k), i);
  await page.screenshot({ path: path.join(out, `f${String(i).padStart(5, '0')}.jpg`), type: 'jpeg', quality: 94 });
}
await browser.close();
console.log('frames', from, 'to', end);
