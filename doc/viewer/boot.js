// Page shell for the 3D viewer: lazy start, WebGL detection, drawing fallback and error states.
// Three.js and the models are only downloaded once start() runs.
const $ = (id) => document.getElementById(id);
const stage = $('stage');
const variant = document.body.dataset.variant;
const embedded = document.documentElement.hasAttribute('data-embed');
let viewer = null;
let starting = null;

function status(text) { $('status').textContent = text; }

function fitFrame() {
  if (!embedded) return;
  try {
    const frame = window.frameElement;
    if (frame) frame.style.height = Math.ceil(document.body.getBoundingClientRect().height) + 'px';
  } catch { /* cross-origin parent: keep the authored height */ }
}

function showFallback(reason, code) {
  stage.dataset.state = code === 'webgl' ? 'fallback' : 'error';
  stage.dataset.error = code;
  $('fallback').hidden = false;
  $('error').hidden = false;
  $('error').textContent = reason;
  $('controls').disabled = true;
  $('poster').hidden = false;
  $('start').hidden = code === 'webgl';
  $('start').textContent = 'Try again';
  status(code === 'webgl' ? 'The layout drawing is shown instead of the 3D view.' : 'The 3D view stopped. The layout drawing is shown below.');
  fitFrame();
}

function webglAvailable() {
  try {
    const canvas = document.createElement('canvas');
    return Boolean(window.WebGLRenderingContext && (canvas.getContext('webgl2') || canvas.getContext('webgl')));
  } catch { return false; }
}

const ui = {
  status,
  enabled(kind) {
    return new Set([...document.querySelectorAll(`[data-${kind}]`)].filter((input) => input.checked).map((input) => input.dataset[kind]));
  },
  exploded: () => $('explode').checked,
  pressed(name) {
    for (const button of document.querySelectorAll('button[data-view]')) button.setAttribute('aria-pressed', String(button.dataset.view === name));
  },
  resetInputs() {
    $('explode').checked = false;
    for (const input of document.querySelectorAll('[data-part],[data-layer]')) input.checked = input.defaultChecked;
  },
};

function fail(error) {
  console.warn('3D viewer:', error);
  viewer?.dispose();
  viewer = null;
  const code = error?.code ?? (error?.name === 'AbortError' ? 'missing' : 'parse');
  const message = code === 'webgl' ? `WebGL is not available, so the 3D view cannot run. ${error.message ?? ''}`
    : code === 'stale' || code === 'integrity' || code === 'missing' ? error.message
      : `The 3D model could not be shown: ${error?.message ?? error}`;
  showFallback(message.trim(), code);
}

async function start() {
  if (viewer || starting) return starting;
  if (!webglAvailable()) {
    fail(Object.assign(new Error('Your browser or device has WebGL turned off.'), { code: 'webgl' }));
    return;
  }
  $('error').hidden = true;
  $('start').disabled = true;
  stage.dataset.state = 'loading';
  stage.removeAttribute('data-error');
  status('Downloading the 3D viewer…');
  starting = (async () => {
    try {
      const { createViewer } = await import('./scene.js');
      const started = viewer = createViewer({ variant, host: stage, ui, onError: fail });
      await started.load();
      if (viewer !== started) return;
      $('poster').hidden = true;
      $('controls').disabled = false;
      $('fallback').hidden = true;
      fitFrame();
    } catch (error) {
      // A page that is being left has already disposed the viewer; one that failed has already shown why.
      if (viewer || stage.dataset.state === 'loading') fail(error);
    } finally {
      $('start').disabled = false;
      starting = null;
    }
  })();
  return starting;
}

$('start').addEventListener('click', () => { start(); });
for (const button of document.querySelectorAll('button[data-view]')) button.addEventListener('click', () => viewer?.preset(button.dataset.view));
$('reset').addEventListener('click', () => viewer?.reset());
$('explode').addEventListener('change', () => viewer?.applyExplode());
for (const input of document.querySelectorAll('[data-part],[data-layer]')) input.addEventListener('change', () => viewer?.applyVisibility());
window.addEventListener('pagehide', () => { viewer?.dispose(); viewer = null; });
// A page restored from the back/forward cache keeps the DOM of the disposed viewer: return to the idle state.
window.addEventListener('pageshow', (event) => {
  if (!event.persisted || viewer || starting) return;
  stage.dataset.state = 'idle';
  stage.removeAttribute('data-error');
  $('controls').disabled = true;
  $('poster').hidden = false;
  $('start').hidden = false;
  $('start').disabled = false;
  $('error').hidden = true;
  $('fallback').hidden = true;
  status('Not loaded. No model is downloaded until you load it.');
  if (!webglAvailable()) fail(Object.assign(new Error('Your browser or device has WebGL turned off.'), { code: 'webgl' }));
  else if (!embedded) start();
});

if (embedded) {
  $('open-large').hidden = false;
  new ResizeObserver(fitFrame).observe(document.body);
  fitFrame();
  try {
    const parentRoot = window.top.document.documentElement;
    new MutationObserver(() => {
      const mode = parentRoot.dataset.theme;
      if (mode) { document.documentElement.dataset.theme = mode; document.documentElement.style.colorScheme = mode; }
    }).observe(parentRoot, { attributes: true, attributeFilter: ['data-theme'] });
  } catch { /* not same-origin */ }
} else {
  $('open-large').hidden = true;
  // The standalone page loads the model as soon as the view is on screen.
  const io = new IntersectionObserver((entries) => {
    if (entries.some((entry) => entry.isIntersecting)) { io.disconnect(); start(); }
  }, { rootMargin: '200px' });
  io.observe(stage);
}
if (!webglAvailable()) fail(Object.assign(new Error('Your browser or device has WebGL turned off.'), { code: 'webgl' }));
