// Verifies and publishes the interactive 3D viewers listed in circuit/publication/viewers.json.
//   node doc/viewer/build.mjs              verify, then write doc/public/viewer/ and doc/public/img/
//   node doc/viewer/build.mjs --check      verify only (no writes)
//   node doc/viewer/build.mjs --self-test  prove tampered, stale and unlisted inputs are rejected
//   node doc/viewer/build.mjs --pin        record the current model and source hashes for review in the diff
import { createHash } from 'node:crypto';
import { copyFileSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const SPEC = 'circuit/publication/viewers.json';
const ASSETS = 'circuit/publication/assets.json';
const OUT = 'doc/public/viewer';

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const read = (path) => readFileSync(join(ROOT, path));
const cad = (id) => `hardware/${id}/cad`;
const model = (id) => `${cad(id)}/assembly/${id}-assembly.glb`;
const published = (id) => `viewer/${id}/${id}-assembly.glb`;
const sources = (id) => [`${cad(id)}/${id}.kicad_pcb`, `${cad(id)}/${id}-panel.kicad_pcb`, 'hardware/shared/gen/model_geometry.py'];
const drawing = (id) => `/img/${id}/layout.svg`;
const panel = (id) => `/img/${id}/panel.svg`;

function glbJson(bytes) {
  if (bytes.length < 20 || bytes.readUInt32LE(0) !== 0x46546c67 || bytes.readUInt32LE(4) !== 2) throw new Error('not a glTF 2.0 binary');
  if (bytes.readUInt32LE(8) !== bytes.length) throw new Error('GLB length header disagrees with the file size');
  if (bytes.readUInt32LE(16) !== 0x4e4f534a) throw new Error('first GLB chunk is not JSON');
  return JSON.parse(bytes.subarray(20, 20 + bytes.readUInt32LE(12)).toString('utf8'));
}

// Layer of a KiCad GLB material, from its base colour (KiCad writes one material per layer).
function layerOf(material) {
  if (!material) return 'body';
  const [r, g, b] = material.pbrMetallicRoughness?.baseColorFactor ?? [1, 1, 1, 1];
  const near = (c) => Math.abs(r - c[0]) < 0.03 && Math.abs(g - c[1]) < 0.03 && Math.abs(b - c[2]) < 0.03;
  if (material.alphaMode === 'BLEND' && Math.max(r, g, b) < 0.3) return 'mask';
  // The panel is no circuit board: colours of hardware/shared/panel/panel_art.py
  if (near([0.012, 0.012, 0.012])) return 'metal';
  if (near([0.855, 0.855, 0.824])) return 'print';
  if (Math.min(r, g, b) > 0.85) return 'silk';
  if (near([0.42, 0.45, 0.29])) return 'substrate';
  if (material.alphaMode !== 'BLEND' && (near([0.7, 0.61, 0]) || near([0.5, 0.5, 0.5]))) return 'pads';
  throw new Error(`unclassified material colour ${[r, g, b].map((v) => v.toFixed(3))}`);
}

// Part nodes are named REF~feature~group~fidelity by hardware/shared/gen/model_geometry.py.
const PART = /^([A-Z]+\d+)~[A-Za-z0-9-]+~(front|rear|hardware|harness)~(derived|envelope|family)$/;

// node index -> [part, layer]. Every mesh node must be classified, or the build stops.
function classify(json, refs) {
  const nodes = {}, seen = new Set();
  json.nodes.forEach((node, index) => {
    if (node.mesh === undefined) return;
    const materials = new Set(json.meshes[node.mesh].primitives.map((p) => p.material));
    if (materials.size !== 1) throw new Error(`node ${index} mixes materials`);
    const [material] = materials;
    const layer = layerOf(material === undefined ? null : json.materials[material]);
    const name = node.name ?? '';
    const part = PART.exec(name);
    if (part) {
      if (!refs.includes(part[1])) throw new Error(`node "${name}" names a part that is not on the board`);
      if (layer !== 'body') throw new Error(`part node "${name}" carries a board material`);
      seen.add(part[1]);
      nodes[index] = [part[2], part[3]];
    } else {
      const body = /^(board|panel)(_\d+)?$/.exec(name);
      if (!body || layer === 'body') throw new Error(`unknown node "${name}"`);
      nodes[index] = [body[1], layer];
    }
  });
  const missing = refs.filter((ref) => !seen.has(ref));
  if (missing.length) throw new Error(`parts without a model: ${missing.join(' ')}`);
  return nodes;
}

function boardRefs(id, readSource) {
  const rows = readSource(`${cad(id)}/fab/${id}-bom.csv`).toString('utf8');
  return [...rows.matchAll(/^"?([A-Z]+\d+(?:,[A-Z]+\d+)*)"?,/gm)].flatMap((m) => m[1].split(','));
}

function verify(spec, readSource = read) {
  const problems = [], config = {};
  const listed = new Set(JSON.parse(readSource(ASSETS)).assets.map((a) => a.path));
  for (const variant of spec.variants) {
    const { id } = variant;
    const bytes = readSource(model(id));
    if (sha256(bytes) !== variant.sha256 || bytes.length !== variant.bytes) problems.push(`${id}: the model differs from the reviewed pin`);
    for (const path of sources(id)) if (sha256(readSource(path)) !== variant.sources[path]) problems.push(`${id}: stale model, ${path} changed after the pin`);
    if (!listed.delete(published(id))) problems.push(`${id}: the model is not listed in ${ASSETS}`);
    try {
      config[id] = { url: '/' + published(id), sha256: variant.sha256, bytes: variant.bytes, nodes: classify(glbJson(bytes), boardRefs(id, readSource)) };
    } catch (error) { problems.push(`${id}: ${error.message}`); }
  }
  for (const path of listed) if (path.endsWith('.glb')) problems.push(`${path}: listed in ${ASSETS} but not a viewer model`);
  return { problems, config };
}

const escape = (value) => String(value).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const PARTS = { board: 'Board', panel: 'Panel', front: 'Jacks, potentiometers and lamp', rear: 'Rear parts and power header', hardware: 'Knobs, nuts and washers (trial)', harness: 'Power cable plug and bend (trial)' };
const HIDDEN = new Set(['harness']);
const LAYERS = { substrate: 'Board substrate', mask: 'Solder mask', silk: 'Silkscreen', pads: 'Exposed pads', metal: 'Panel metal', print: 'Panel print', derived: 'Shapes from maker drawings (not vendor CAD)', family: 'KiCad package models (display only)', envelope: 'Envelopes and trial sizes' };

function page(spec, variant, nodes) {
  const { id } = variant;
  const docs = `/docs/project/${id}/`;
  const used = (index) => new Set(Object.values(nodes).map((groups) => groups[index]));
  const boxes = (kind, labels, index) => Object.keys(labels).filter((key) => used(index).has(key))
    .map((key) => `<label class="check"><input type="checkbox" data-${kind}="${key}"${HIDDEN.has(key) ? '' : ' checked'}> ${escape(labels[key])}</label>`).join('');
  const image = `<img src="${drawing(id)}" alt="Front and rear assembly drawing of ${id}">`;
  const rows = [[basename(model(id)), variant.sha256], ...Object.entries(variant.sources).map(([path, hash]) => [basename(path), hash])]
    .map(([name, hash]) => `<tr><th scope="row"><code>${escape(name)}</code></th><td><code class="hash">${hash}</code></td></tr>`).join('\n');
  return `<!doctype html>
<html lang="en" data-theme-pack="graphite">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${id} 3D viewer | tzdm-mix5</title>
<meta name="description" content="Interactive 3D view of the ${id} board, panel and parts. Digital model on physical hold.">
<link rel="canonical" href="${spec.site}/viewer/${id}/">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/theme-packs/graphite/pack.css">
<link rel="stylesheet" href="/viewer/viewer.css">
<script>(function(){var d=document.documentElement,m="light";try{if(top!==self&&top.document.documentElement.dataset.theme)m=top.document.documentElement.dataset.theme;else{var s=localStorage.getItem("zudo-doc-theme");m=s==="light"||s==="dark"?s:matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}}catch(e){m=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}d.dataset.theme=m;d.style.colorScheme=m;if(top!==self)d.dataset.embed="";})();</script>
</head>
<body data-variant="${id}">
<header class="site"><a href="${docs}">← ${id}</a><span>3D viewer</span></header>
<main>
<div class="heading"><h1>${id} in 3D</h1><span class="badge">Physical hold</span></div>
<div class="workspace">
<section class="stage-column" aria-label="3D view">
<div id="stage" tabindex="0" data-state="idle" role="application" aria-roledescription="3D model viewer" aria-label="${id} model" aria-describedby="help">
<div id="poster">${image}<button id="start" type="button">Load 3D model</button></div>
</div>
<div class="state-row"><p id="status" role="status" aria-live="polite">Not loaded. No model is downloaded until you load it.</p><a id="open-large" href="/viewer/${id}/" target="_top">Open the larger viewer</a></div>
<p id="error" role="alert" hidden></p>
<p id="help" class="help">Drag to rotate, right-drag or Shift-drag to pan, wheel to zoom. Touch: one finger rotates, two fingers pan and zoom. Keyboard on the view: arrows rotate, Shift+arrows pan, + and − zoom, F B S I pick a view, 0 resets.</p>
</section>
<aside>
<fieldset id="controls" disabled>
<legend class="sr-only">View controls</legend>
<p class="label">View</p>
<div class="buttons"><button type="button" data-view="front" aria-pressed="false">Front</button><button type="button" data-view="back" aria-pressed="false">Back</button><button type="button" data-view="side" aria-pressed="false">Side</button><button type="button" data-view="iso" aria-pressed="true">Iso</button><button type="button" id="reset">Reset</button></div>
<label class="check"><input type="checkbox" id="explode"> Exploded: panel lifted off the board</label>
<fieldset><legend>Parts</legend>${boxes('part', PARTS, 0)}</fieldset>
<fieldset><legend>Layers</legend>${boxes('layer', LAYERS, 1)}</fieldset>
</fieldset>
</aside>
</div>
<section id="fallback" hidden aria-labelledby="fallback-title">
<h2 id="fallback-title">Assembly drawing</h2>
<figure>${image}</figure>
</section>
<section class="info" aria-labelledby="info-title">
<h2 id="info-title">What the model shows</h2>
<ul class="notes">
<li>The board comes from the KiCad files. Copper under the solder mask is not drawn.</li>
<li>The panel is 2.0 mm black anodised aluminium with white print, drawn by the same program as its KiCad file. Nut colours: black for inputs, red for outputs.</li>
<li>Jacks, potentiometers, lamp and the power header are built from their manufacturer drawings. They are not vendor CAD, and the terminals, knobs, nuts, washers and the power cable use trial sizes.</li>
<li>The other rear parts are generic KiCad package models.</li>
<li>This is a digital model, not proof that the parts fit.</li>
</ul>
<details><summary>Model and source hashes (SHA-256)</summary>
<p class="fine">The viewer refuses to draw a download whose hash differs from the first row.</p>
<div class="table"><table><tbody>
${rows}
</tbody></table></div>
</details>
</section>
<footer><a href="${docs}" target="_top">Back to ${id}</a> · <a href="/viewer/THREE-LICENSE.txt">Three.js ${spec.three} MIT licence</a></footer>
</main>
<script type="module" src="/viewer/boot.js"></script>
</body>
</html>
`;
}

async function build(spec, config) {
  const { build: esbuild } = await import('esbuild');
  const three = JSON.parse(read('node_modules/three/package.json'));
  if (three.version !== spec.three) throw new Error(`Review the Three.js pin: installed ${three.version}, reviewed ${spec.three}`);
  rmSync(join(ROOT, OUT), { recursive: true, force: true });
  for (const variant of spec.variants) {
    mkdirSync(join(ROOT, OUT, variant.id), { recursive: true });
    copyFileSync(join(ROOT, model(variant.id)), join(ROOT, 'doc/public', published(variant.id)));
    mkdirSync(join(ROOT, 'doc/public/img', variant.id), { recursive: true });
    copyFileSync(join(ROOT, cad(variant.id), 'drawings', `${variant.id}-assembly.svg`), join(ROOT, 'doc/public', drawing(variant.id)));
    copyFileSync(join(ROOT, cad(variant.id), 'drawings/panel-front.svg'), join(ROOT, 'doc/public', panel(variant.id)));
    writeFileSync(join(ROOT, OUT, variant.id, 'index.html'), page(spec, variant, config[variant.id].nodes));
  }
  const common = { bundle: true, format: 'esm', minify: true, target: 'es2022', legalComments: 'inline', logLevel: 'warning', absWorkingDir: ROOT };
  await esbuild({ ...common, entryPoints: ['doc/viewer/scene.js'], outfile: join(OUT, 'scene.js'), define: { __VIEWERS__: JSON.stringify(config) } });
  await esbuild({ ...common, entryPoints: ['doc/viewer/boot.js'], outfile: join(OUT, 'boot.js'), external: ['./scene.js'] });
  copyFileSync(join(ROOT, 'doc/viewer/viewer.css'), join(ROOT, OUT, 'viewer.css'));
  copyFileSync(join(ROOT, 'node_modules/three/LICENSE'), join(ROOT, OUT, 'THREE-LICENSE.txt'));
}

function selfTest(spec) {
  if (!spec.variants.length) {
    console.log('NOT RUN viewer self-test: no viewer model is published yet');
    return;
  }
  const { id } = spec.variants[0];
  if (verify(spec).problems.length) throw new Error('self-test baseline is not clean');
  const renamed = (from, to) => (bytes) => {
    const text = bytes.toString('latin1').replaceAll(from, to);
    if (text.length !== bytes.length) throw new Error('self-test rename must keep the length');
    return Buffer.from(text, 'latin1');
  };
  const assets = (edit) => (bytes) => { const json = JSON.parse(bytes); edit(json); return Buffer.from(JSON.stringify(json)); };
  for (const [label, path, change, want] of [
    ['a tampered model', model(id), (b) => { const c = Buffer.from(b); c[c.length - 1] ^= 1; return c; }, /differs from the reviewed pin/],
    ['a model older than its board', sources(id)[0], (b) => Buffer.concat([b, Buffer.from('\n')]), /stale model/],
    ['an unknown model node', model(id), renamed('J1~body~front', 'J1~body~fromt'), /unknown node/],
    ['a part without a model', model(id), renamed('"J1~', '"J2~'), /parts without a model: J1/],
    ['an unlisted model', ASSETS, assets((j) => { j.assets = j.assets.filter((a) => a.path !== published(id)); }), /not listed/],
    ['a listed model without a viewer', ASSETS, assets((j) => { j.assets.push({ path: 'viewer/stray.glb', reason: 'x' }); }), /stray\.glb: listed/],
  ]) {
    const { problems } = verify(spec, (p) => (p === path ? change(read(p)) : read(p)));
    if (!problems.some((p) => want.test(p))) throw new Error(`self-test: ${label} was not rejected: ${JSON.stringify(problems)}`);
    console.log(`PASS rejects ${label}`);
  }
}

const spec = JSON.parse(read(SPEC));
const mode = process.argv[2];
if (mode === '--self-test') selfTest(spec);
else if (mode === '--pin') {
  for (const variant of spec.variants) {
    const bytes = read(model(variant.id));
    Object.assign(variant, { sha256: sha256(bytes), bytes: bytes.length, sources: Object.fromEntries(sources(variant.id).map((p) => [p, sha256(read(p))])) });
  }
  writeFileSync(join(ROOT, SPEC), JSON.stringify(spec, null, 2) + '\n');
  console.log(`Pinned ${spec.variants.length} models in ${SPEC}. Review the diff.`);
} else {
  const { problems, config } = verify(spec);
  if (problems.length) {
    console.error('FAIL viewer models:\n  ' + problems.join('\n  '));
    process.exit(1);
  }
  if (mode !== '--check') await build(spec, config);
  console.log(`PASS ${spec.variants.length} viewer models match their pins and sources`);
}
