// Picture of all panels for the style guide: node panels/overview.mjs <folder with the module checkouts>
import { existsSync, globSync, readFileSync } from 'node:fs';
import { chromium } from 'playwright';

const folder = process.argv[2];
if (!folder || !existsSync(folder)) throw new Error('Give the folder with the module checkouts');
const { modules } = JSON.parse(readFileSync(new URL('../catalog/hub.json', import.meta.url), 'utf8'));
const panels = modules.flatMap(({ id }) => globSync(`${folder}/${id}/hardware/**/panel-front.svg`, { exclude: (p) => String(p).includes('fab') }))
  .map((path) => ({ path, svg: readFileSync(path, 'utf8') }));
const height = ({ svg }) => Number(svg.match(/viewBox="0 0 [\d.]+ ([\d.]+)"/)[1]);
const row = (list) => `<p>${list.map(({ svg }) => svg).join('')}</p>`;
const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
const page = await browser.newPage({ deviceScaleFactor: 1, viewport: { width: 2000, height: 1000 } });
await page.setContent(`<style>body{margin:0}main{display:inline-block;background:#c9c8c4;padding:24px}
  p{display:flex;gap:14px;margin:0}p+p{margin-top:18px}svg{zoom:1.15;flex:none}</style>
  <main>${row(panels.filter((p) => height(p) > 100))}${row(panels.filter((p) => height(p) < 100))}</main>`);
await page.locator('main').screenshot({ path: 'doc/public/img/panels.png' });
await browser.close();
console.log(`${panels.length} panels: ${panels.map(({ path }) => path.split('hardware/')[1].split('/')[0]).join(', ')}`);
