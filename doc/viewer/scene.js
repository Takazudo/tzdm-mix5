import * as T from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

/* global __VIEWERS__ */
// Expected hashes, sizes and node groups, fixed when the site was built (doc/viewer/build.mjs).
const VIEWERS = __VIEWERS__;
const EXPLODE_M = 0.025;

export class ModelError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

const hex = (buffer) => [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, '0')).join('');

async function fetchVerified(file, signal) {
  let response;
  try { response = await fetch(file.url, { signal, cache: 'no-cache' }); }
  catch (error) { if (signal.aborted) throw error; throw new ModelError('missing', `Model download failed: ${error.message}`); }
  if (!response.ok) throw new ModelError('missing', `Model missing: ${file.url} answered HTTP ${response.status}.`);
  const bytes = await response.arrayBuffer();
  if (!globalThis.crypto?.subtle) throw new ModelError('integrity', 'This browser cannot compute SHA-256 here, so the model cannot be verified and is not drawn.');
  const actual = hex(await crypto.subtle.digest('SHA-256', bytes));
  if (actual !== file.sha256 || bytes.byteLength !== file.bytes) {
    throw new ModelError('stale', `Model rejected: ${file.url} has SHA-256 ${actual} (${bytes.byteLength} bytes), but this page was built for ${file.sha256} (${file.bytes} bytes). A stale or altered model is never drawn.`);
  }
  return bytes;
}

export function createViewer({ variant, host, ui, onError }) {
  const config = VIEWERS[variant];
  if (!config) throw new ModelError('config', `No viewer configuration for ${variant}`);
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = T.SRGBColorSpace;
  host.append(renderer.domElement);
  const scene = new T.Scene();
  const camera = new T.OrthographicCamera(-50, 50, 50, -50, 0.1, 5000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = false;
  controls.minZoom = 0.3;
  controls.maxZoom = 40;
  controls.keys = {};
  // KiCad GLB: metres, X right, +Y out of the board's front face, +Z = KiCad Y (down).
  // Display: millimetres, +Z toward the viewer of the panel front, +Y up.
  const root = new T.Group();
  root.rotation.x = Math.PI / 2;
  root.scale.setScalar(1000);
  scene.add(root, new T.HemisphereLight(0xffffff, 0x60646a, 1.7));
  for (const [position, intensity] of [[[60, 90, 140], 1.8], [[-80, -30, -120], 1.2], [[120, 10, 20], 0.7]]) {
    const light = new T.DirectionalLight(0xffffff, intensity);
    light.position.set(...position);
    scene.add(light);
  }
  let disposed = false, frame = 0, frames = 0, current = null, request = null, view = 'iso';
  const events = new AbortController();
  const on = (element, type, listener) => element?.addEventListener(type, listener, { signal: events.signal });

  function render() {
    if (disposed || frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      if (disposed) return;
      renderer.render(scene, camera);
      host.dataset.frame = String(++frames);
    });
  }
  function resize() {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    if (current) fit(); else render();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  controls.addEventListener('change', render);
  on(renderer.domElement, 'webglcontextlost', (event) => { event.preventDefault(); onError(new ModelError('context-lost', 'The browser stopped the 3D view.')); });

  function free(object) {
    object?.traverse((o) => {
      o.geometry?.dispose();
      for (const m of [].concat(o.material ?? [])) m.dispose();
    });
  }
  function visibleBox() {
    root.updateMatrixWorld(true);
    const box = new T.Box3();
    current?.meshes.forEach(({ object }) => { if (object.visible) box.expandByObject(object); });
    return box;
  }
  function fit(direction) {
    const box = visibleBox();
    if (box.isEmpty()) { ui.status('Nothing is visible. Tick a part or layer, or press Reset.'); render(); return; }
    const center = box.getCenter(new T.Vector3());
    const dir = (direction ?? camera.position.clone().sub(controls.target)).clone().normalize();
    if (dir.lengthSq() < 0.5) dir.set(1, 0.8, 1.2).normalize();
    const right = new T.Vector3().crossVectors(camera.up, dir).normalize();
    const up = new T.Vector3().crossVectors(dir, right).normalize();
    const aspect = host.clientWidth / Math.max(1, host.clientHeight);
    let half = 1;
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
      const p = new T.Vector3(x, y, z).sub(center);
      half = Math.max(half, Math.abs(p.dot(up)), Math.abs(p.dot(right)) / aspect);
    }
    half *= 1.12;
    Object.assign(camera, { left: -half * aspect, right: half * aspect, top: half, bottom: -half, zoom: 1 });
    const distance = box.getSize(new T.Vector3()).length() * 2 + 20;
    controls.target.copy(center);
    camera.position.copy(center).addScaledVector(dir, distance);
    camera.far = distance * 4;
    camera.updateProjectionMatrix();
    controls.update();
    render();
  }
  const DIRECTIONS = { front: [0, 0, 1], back: [0, 0, -1], side: [1, 0, 0], iso: [1, 0.8, 1.2] };
  function preset(name) {
    view = name;
    host.dataset.preset = name;
    ui.pressed(name);
    fit(new T.Vector3(...DIRECTIONS[name]));
  }
  function applyVisibility() {
    if (!current) return;
    const parts = ui.enabled('part'), layers = ui.enabled('layer');
    for (const { object, part, layer } of current.meshes) object.visible = parts.has(part) && layers.has(layer);
    render();
  }
  function applyExplode() {
    if (!current) return;
    const offset = ui.exploded() ? EXPLODE_M : 0;
    for (const { object, original } of current.panel) object.position.y = original + offset;
    host.dataset.exploded = String(Boolean(offset));
    fit();
  }
  function reset() {
    ui.resetInputs();
    applyVisibility();
    if (current) for (const { object, original } of current.panel) object.position.y = original;
    host.dataset.exploded = 'false';
    preset('iso');
  }

  async function load() {
    request?.abort();
    const controller = request = new AbortController();
    const timer = setTimeout(() => controller.abort(), 60000);
    host.dataset.state = 'loading';
    ui.status('Downloading and verifying the assembly model…');
    try {
      const bytes = await fetchVerified(config, controller.signal);
      const gltf = await new GLTFLoader().parseAsync(bytes, '');
      if (disposed || controller.signal.aborted) {
        free(gltf.scene);
        if (disposed) return;
        throw new ModelError('missing', 'Loading the model took too long.');
      }
      const next = { group: gltf.scene, meshes: [], panel: [] };
      let mapped = 0, total = 0;
      gltf.scene.traverse((object) => {
        if (object.isMesh) total++;
        const node = gltf.parser.associations.get(object)?.nodes;
        if (node === undefined || !(object.isMesh || object.children.some((c) => c.isMesh))) return;
        const groups = config.nodes[node];
        if (!groups) {
          if (object.isMesh) throw new ModelError('parse', `Model node ${node} is not in the build-time map.`);
          return;
        }
        mapped++;
        // A multi-primitive glTF mesh becomes a group of meshes; all of them share the node's groups.
        for (const mesh of object.isMesh ? [object] : object.children.filter((c) => c.isMesh)) {
          const material = mesh.material.clone();
          mesh.material.dispose();
          material.side = T.DoubleSide;
          if (material.opacity < 1) { material.transparent = true; material.depthWrite = false; }
          mesh.material = material;
          if (groups[1] === 'silk') mesh.renderOrder = 2;
          next.meshes.push({ object: mesh, part: groups[0], layer: groups[1] });
        }
        if (groups[0] === 'panel' || groups[0] === 'hardware') next.panel.push({ object, original: object.position.y });
      });
      if (total !== next.meshes.length || mapped !== Object.keys(config.nodes).length) {
        throw new ModelError('parse', `Model has ${total} meshes on ${mapped} nodes, which disagrees with the build-time map.`);
      }
      if (current) { root.remove(current.group); free(current.group); }
      current = next;
      root.add(next.group);
      host.dataset.state = 'ready';
      ui.status(`Showing the assembly model. Verified SHA-256 ${config.sha256.slice(0, 12)}…`);
      reset();
    } finally {
      clearTimeout(timer);
    }
  }

  on(host, 'keydown', (event) => {
    if (!current || event.altKey || event.ctrlKey || event.metaKey) return;
    const key = event.key;
    const presets = { f: 'front', b: 'back', s: 'side', i: 'iso' };
    if (presets[key.toLowerCase()]) { preset(presets[key.toLowerCase()]); event.preventDefault(); return; }
    if (key === '0') { reset(); event.preventDefault(); return; }
    const offset = camera.position.clone().sub(controls.target);
    if (['+', '=', '-', '_'].includes(key)) {
      camera.zoom = T.MathUtils.clamp(camera.zoom * (key === '-' || key === '_' ? 1 / 1.15 : 1.15), controls.minZoom, controls.maxZoom);
      camera.updateProjectionMatrix();
    } else if (key.startsWith('Arrow')) {
      const x = key === 'ArrowLeft' ? -1 : key === 'ArrowRight' ? 1 : 0;
      const y = key === 'ArrowUp' ? 1 : key === 'ArrowDown' ? -1 : 0;
      if (event.shiftKey) {
        const step = (camera.top - camera.bottom) / camera.zoom * 0.06;
        const move = new T.Vector3(-x * step, -y * step, 0).applyQuaternion(camera.quaternion);
        controls.target.add(move);
        camera.position.add(move);
      } else {
        const s = new T.Spherical().setFromVector3(offset);
        s.theta -= x * 0.15;
        s.phi -= y * 0.15;
        s.makeSafe();
        offset.setFromSpherical(s);
        camera.position.copy(controls.target).add(offset);
      }
    } else return;
    event.preventDefault();
    controls.update();
    render();
  });

  function dispose() {
    if (disposed) return;
    disposed = true;
    request?.abort();
    events.abort();
    observer.disconnect();
    cancelAnimationFrame(frame);
    controls.dispose();
    if (current) free(current.group);
    renderer.dispose();
    renderer.forceContextLoss();
    renderer.domElement.remove();
  }
  resize();
  return { load, preset, reset, applyVisibility, applyExplode, dispose, get view() { return view; } };
}
