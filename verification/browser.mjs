// Browser check of the built site: the 3D viewer, the drawing fallback, a tampered model, and page screenshots.
//   node verification/browser.mjs [output dir]     needs `playwright` and a finished `pnpm build`
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, statSync } from 'node:fs';
import { extname, join, resolve } from 'node:path';

const { chromium } = createRequire(import.meta.url)('playwright');
const root = resolve('doc/dist'), out = resolve(process.argv[2] ?? 'visual-results');
const variants = JSON.parse(readFileSync('circuit/publication/viewers.json')).variants.map((v) => v.id);
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.wasm': 'application/wasm', '.json': 'application/json' };
mkdirSync(out, { recursive: true });

const server = createServer((request, response) => {
  let path = join(root, decodeURIComponent(new URL(request.url, 'http://x').pathname));
  try {
    if (statSync(path).isDirectory()) path = join(path, 'index.html');
    const body = readFileSync(path);
    response.writeHead(200, { 'content-type': TYPES[extname(path)] ?? 'application/octet-stream' }).end(body);
  } catch { response.writeHead(404).end(); }
}).listen(0);
await new Promise((done) => server.once('listening', done));
const base = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader'] });
const failures = [];
const expect = (ok, label) => { console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`); if (!ok) failures.push(label); };
const state = (page, value) => page.waitForSelector(`#stage[data-state="${value}"]`, { timeout: 45000 }).then(() => true, () => false);

async function open(path, { width = 1280, height = 900, scheme = 'light', prepare } = {}) {
  const page = await browser.newPage({ viewport: { width, height }, colorScheme: scheme });
  page.errors = [];
  page.on('pageerror', (error) => page.errors.push(error.message));
  await prepare?.(page);
  await page.goto(base + path);
  return page;
}

for (const id of variants) {
  const page = await open(`/viewer/${id}/`);
  expect(await state(page, 'ready'), `${id}: the model loads and passes its hash check`);
  for (const view of ['front', 'back', 'side', 'iso']) {
    await page.click(`[data-view="${view}"]`);
    await page.waitForTimeout(150);
    await page.locator('#stage').screenshot({ path: join(out, `${id}-${view}.png`) });
  }
  await page.check('#explode');
  expect(await page.getAttribute('#stage', 'data-exploded') === 'true', `${id}: the exploded view works`);
  await page.locator('#stage').screenshot({ path: join(out, `${id}-exploded.png`) });
  expect(page.errors.length === 0, `${id}: no page errors ${page.errors.join('; ')}`);
  await page.close();

  const noWebgl = await open(`/viewer/${id}/`, { prepare: (p) => p.addInitScript(() => { HTMLCanvasElement.prototype.getContext = () => null; }) });
  expect(await state(noWebgl, 'fallback') && await noWebgl.isVisible('#fallback img'), `${id}: without WebGL the assembly drawing is shown`);
  await noWebgl.close();

  const tampered = await open(`/viewer/${id}/`, { prepare: (p) => p.route('**/*.glb', async (route) => {
    const response = await route.fetch(); const body = await response.body(); body[body.length - 1] ^= 1; await route.fulfill({ response, body });
  }) });
  expect(await state(tampered, 'error'), `${id}: a changed model is refused`);
  await tampered.close();
}

const pages = ['/', '/docs/project/', '/docs/architecture/', '/docs/verification/', ...variants.flatMap((id) => [`/docs/project/${id}/`, `/docs/project/${id}/bom/`])];
for (const [name, width, height, scheme] of [['desktop-light', 1280, 900, 'light'], ['mobile-dark', 390, 844, 'dark'], ['desktop-dark', 1280, 900, 'dark'], ['mobile-light', 390, 844, 'light']]) {
  await Promise.all(pages.map(async (path) => {
    const page = await open(path, { width, height, scheme });
    await page.waitForTimeout(1500);
    if (await page.locator('[data-mermaid]').count()) {
      await page.waitForFunction(() => [...document.querySelectorAll('[data-mermaid]')].every((d) => d.querySelector('svg')), null, { timeout: 30000 })
        .catch(() => failures.push(`${name} ${path}: a diagram is not drawn`));
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (overflow > 0 || page.errors.length) failures.push(`${name} ${path}: overflow ${overflow}, errors ${page.errors.join('; ')}`);
    await page.screenshot({ path: join(out, `${name}${path.replaceAll('/', '_')}.png`), fullPage: true });
    await page.close();
  }));
  console.log(`Captured ${pages.length} pages, ${name}`);
}
await browser.close();
server.close();
if (failures.length) { console.error('FAIL browser checks:\n  ' + failures.join('\n  ')); process.exit(1); }
console.log('PASS browser checks');
