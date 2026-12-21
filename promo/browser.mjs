// Shared headless Chrome setup for record.mjs and render.mjs.
//
// - WebGL runs on SwiftShader (CPU) unless GPU=1, so frames come out the same on any machine.
//   With GPU=1 Chrome uses the GPU (Metal on macOS) and falls back to SwiftShader if it can't.
// - Imports from cdn.jsdelivr.net are served from this folder's node_modules, pinned in
//   package.json to the versions the demo pages import, so a render works offline too.
// - Requests to any other host (analytics, fonts) are dropped.
// Set CHROME to use a Chrome or Chromium binary other than the one puppeteer installed.
import puppeteer from 'puppeteer';
import fs from 'node:fs';
import path from 'node:path';

const NM = path.join(path.dirname(new URL(import.meta.url).pathname), 'node_modules');
const CDN = 'https://cdn.jsdelivr.net/npm/';
const TYPES = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.wasm': 'application/wasm', '.json': 'application/json' };

export async function launch(width, height) {
  const args = ['--hide-scrollbars', '--no-sandbox', '--enable-webgl', '--ignore-gpu-blocklist'];
  if (process.env.GPU !== '1') args.push('--use-gl=angle', '--use-angle=swiftshader');
  else if (process.platform === 'darwin') args.push('--use-angle=metal', '--enable-gpu');
  else args.push('--enable-gpu');
  args.push('--enable-unsafe-swiftshader');
  return puppeteer.launch({
    // The GPU path uses Chrome's full headless mode: the slimmer headless shell often has no GPU
    // WebGL on macOS.
    executablePath: process.env.CHROME || undefined, headless: process.env.GPU === '1' ? true : 'shell',
    args, protocolTimeout: 900000,
    defaultViewport: { width, height, deviceScaleFactor: 1 },
  });
}

export async function openPage(browser, { theme = 'dark', log = true } = {}) {
  const page = await browser.newPage();
  await page.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: theme }]);
  await page.setRequestInterception(true);
  page.on('request', (req) => {
    const u = req.url();
    if (u.startsWith(CDN)) {
      const p = u.slice(CDN.length).split('?')[0].replace(/^(@[^/]+\/[^@/]+|[^@/]+)@[^/]+/, '$1');
      let f = path.join(NM, p);
      if (!fs.existsSync(f) && f.endsWith('.min.js')) f = f.replace(/\.min\.js$/, '.js');
      if (fs.existsSync(f)) {
        return req.respond({ status: 200, headers: { 'Access-Control-Allow-Origin': '*' },
          contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f) });
      }
      return req.continue();
    }
    if (!/^(http:\/\/127\.0\.0\.1|data:|blob:)/.test(u)) return req.abort();
    req.continue();
  });
  page.webglFailed = false;
  page.on('pageerror', (e) => {
    if (/WebGL context/i.test(e.message)) page.webglFailed = true;
    if (log) console.error('pageerror', e.message.slice(0, 500));
  });
  return page;
}
