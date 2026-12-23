"""Check exactly what the built site publishes. Run after `pnpm build`; --self-test proves the rejections."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

SITE = 'https://tzdm-mix5.zudolab.dev/'
CONTENT = Path('doc/src/content/docs')
FIXED = {'404.html', 'index.html', '__zfb/routes.json', 'llms.txt', 'llms-full.txt', 'search-index.json', 'robots.txt',
         'theme-packs/index.json', 'theme-packs/graphite/meta.json', 'theme-packs/graphite/pack.css'}
BUNDLE = re.compile(r'assets/(islands[-.\w]*|styles)-[a-z0-9]{8}\.(js|mjs|wasm|css)')
DENIED = re.compile(rb'/workspace/|/Users/|/home/(?!runner/\.cargo/)|ghp_[a-zA-Z0-9]{30}|PRIVATE KEY')
VIEWERS = json.loads(Path('circuit/publication/viewers.json').read_text())['variants']
# Written by doc/viewer/build.mjs, which pins the models; the models themselves are listed in assets.json.
VIEWER_CODE = {'viewer/boot.js', 'viewer/scene.js', 'viewer/viewer.css', 'viewer/THREE-LICENSE.txt',
               *(f'viewer/{v["id"]}/index.html' for v in VIEWERS)}
PRIVATE_LINK = re.compile(rb'/docs/claude/|/files/|@[\w.-]+\.(?:com|dev)\b')


class Page(HTMLParser):
    def __init__(self, name):
        super().__init__()
        self.name, self.ids, self.canonical = name, set(), None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            if attrs['id'] in self.ids:
                sys.exit(f"Duplicate id {attrs['id']} in {self.name}")
            self.ids.add(attrs['id'])
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonical = attrs['href']


def routes():
    """Every authored or generated page, except zudo-doc's ignored claude* resource folders."""
    out = set()
    for page in CONTENT.rglob('*.md*'):
        parts = page.relative_to(CONTENT).with_suffix('').parts
        if not parts[0].startswith('claude'):
            out.add('/'.join(('docs', *(parts[:-1] if parts[-1] == 'index' else parts), 'index.html')))
    return out


def files(folder):
    for path in sorted(folder.rglob('*')):
        if path.is_symlink():
            sys.exit(f'Link in {folder}: {path}')
        if path.is_file():
            yield path.relative_to(folder).as_posix(), path.read_bytes()


def check(root=Path('doc/dist'), public=Path('doc/public')):
    allowed = {a['path'] for a in json.loads(Path('circuit/publication/assets.json').read_text())['assets']} | VIEWER_CODE
    published = dict(files(public))
    if extra := set(published) - allowed:
        sys.exit(f'Unlisted public asset {sorted(extra)}')
    if absent := allowed - set(published):
        sys.exit(f'Missing public asset {sorted(absent)}')
    models = {f'viewer/{v["id"]}/{v["id"]}-assembly.glb': v['sha256'] for v in VIEWERS}
    for name, data in published.items():
        if name.endswith('.glb') and hashlib.sha256(data).hexdigest() != models.get(name):
            sys.exit(f'Public model {name} differs from circuit/publication/viewers.json')
        if match := re.fullmatch(r'img/([\w-]+)/(layout|panel)\.svg', name):
            variant, kind = match.groups()
            source = Path(f'hardware/{variant}/cad/drawings', 'panel-front.svg' if kind == 'panel' else f'{variant}-assembly.svg')
            if not source.exists() or source.read_bytes() != data:
                sys.exit(f'Public asset {name} differs from {source}')
    missing = FIXED | routes() | set(published)
    for name, data in files(root):
        if name in published and data != published[name]:
            sys.exit(f'Built asset {name} differs from doc/public')
        if name in missing:
            missing.remove(name)
        elif not BUNDLE.fullmatch(name):
            sys.exit(f'Unexpected output {name}')
        if DENIED.search(data) or (name.endswith(('.html', '.json', '.txt')) and PRIVATE_LINK.search(data)):
            sys.exit(f'Denied bytes in {name}')
        if name.endswith('index.html'):
            page = Page(name)
            page.feed(data.decode())
            if page.canonical != SITE + name.removesuffix('index.html'):
                sys.exit(f'Invalid canonical {page.canonical} in {name}')
    if missing:
        sys.exit(f'Missing output {sorted(missing)}')


def self_test():
    page = 'docs/project/index.html'
    faults = {
        'an unlisted public file': ('Unlisted public asset', lambda r, p: (p / 'stray.glb').write_bytes(b'glTF')),
        'an unexpected built file': ('Unexpected output', lambda r, p: (r / 'stray.glb').write_bytes(b'glTF')),
        'a changed model': ('differs from circuit/publication/viewers.json', lambda r, p: [
            f.write_bytes(f.read_bytes() + b'x') for f in p.rglob('*.glb')]),
        'a changed built asset': ('differs from doc/public', lambda r, p: (r / 'favicon.svg').write_bytes(b'<svg/>')),
        'a local path': ('Denied bytes', lambda r, p: (r / page).write_bytes((r / page).read_bytes() + b'/Users/x')),
        'a missing page': ('Missing output', lambda r, p: (r / page).unlink()),
        'a foreign canonical link': ('Invalid canonical', lambda r, p: (r / page).write_text(re.sub(
            r'<link[^>]*canonical[^>]*>', '<link rel="canonical" href="https://example.org/">', (r / page).read_text()))),
    }
    if not VIEWERS:
        del faults['a changed model']
        print('NOT RUN rejects a changed model: no viewer model is published yet')
    for label, (want, mutate) in faults.items():
        with tempfile.TemporaryDirectory() as tmp:
            root, public = Path(tmp) / 'dist', Path(tmp) / 'public'
            shutil.copytree('doc/dist', root)
            shutil.copytree('doc/public', public)
            mutate(root, public)
            try:
                check(root, public)
            except SystemExit as error:
                if want not in str(error):
                    sys.exit(f'Self-test: {label} failed for the wrong reason: {error}')
                print(f'PASS rejects {label}')
            else:
                sys.exit(f'Self-test: {label} was not rejected')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    else:
        check()
        print('PASS published files, routes, canonical links, IDs and denied bytes')
