#!/usr/bin/env python3
"""Project symbol, footprint and 3D model library.

    python3 library.py --sources DIR           # rebuild from checkouts of the source repositories below DIR
    python3 library.py --check                        # offline: committed files match the receipt and the generated files
    python3 library.py --check --sources DIR   # also rebuild from the checkouts and compare

Most symbols, footprints and package models are copies from tzdm-ao and tzdm-osc with only the library name changed: pads
and drills are untouched; the potentiometer footprint is the master copy of tzdm-central. The symbols of the fuse and the lamp and the lamp footprint are drawn here, and the models of the
jack, the potentiometer, the lamp and the header come from model_geometry.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402
from core import block  # noqa: E402

LIBDIR = HERE.parent / 'lib'
SOURCES = {'ao': ('https://github.com/Takazudo/tzdm-ao', 'ba6106f16a77505a587bb8daa672a2745f8407d5'),
           'osc': ('https://github.com/Takazudo/tzdm-osc', '87f8784da3b4b57fe1f4a2c9a7a963c74fe0aa1e'),
           'central': ('https://github.com/Takazudo/tzdm-central', '889b09c55b233bce86bba1597c8affa99267cc2b')}
LIB = {repo: f'hardware/shared/lib/tzdm-{repo}' for repo in SOURCES}
SYM = f'{spec.LIB}.kicad_sym'
RECEIPT = 'library-receipts.json'
# symbol here: name in tzdm-ao
SYMBOLS = {**{n: n for n in ('WQP518MA', 'OPA4197IPWR', 'LM393BIPWR', 'D_Schottky', 'Conn_02x05_Odd_Even', 'R', 'C', 'PWR_FLAG')},
           'PTV09A': 'PTV09A-4025F-B103'}
LAMP = f'{spec.LIB}.pretty/{spec.LAMP_FP}.kicad_mod'
FOOTPRINTS = sorted({p.footprint.split(':')[1] for s in spec.SHEETS for p in s.parts if p.footprint} - {spec.LAMP_FP})
FROM_OSC = (spec.HEADER_FP,)
MASTER = f'catalog/footprints/{spec.POT_FP}.kicad_mod'       # in tzdm-central
# KiCad 10.0.9 package models as merged meshes for the 3D views; the through-hole parts are drawn by model_geometry.py.
MESHES = [f for f in FOOTPRINTS if f not in spec.THROUGH_HOLE]
MESH_LICENCE = 'KiCad libraries licence: https://www.kicad.org/libraries/license/'

_FONT = '(effects (font (size 1.27 1.27)){})'
POLYFUSE = f"""(symbol "Polyfuse"
    (pin_numbers (hide yes))
    (pin_names (offset 0) (hide yes))
    (exclude_from_sim no) (in_bom yes) (on_board yes)
    (property "Reference" "F" (at 2.54 1.27 0) {_FONT.format(' (justify left)')})
    (property "Value" "Polyfuse" (at 2.54 -1.27 0) {_FONT.format(' (justify left)')})
    (property "Footprint" "" (at 0 0 0) {_FONT.format(' (hide yes)')})
    (property "Datasheet" "" (at 0 0 0) {_FONT.format(' (hide yes)')})
    (property "Description" "Resettable fuse, polymeric positive temperature coefficient" (at 0 0 0) {_FONT.format(' (hide yes)')})
    (symbol "Polyfuse_0_1"
      (rectangle (start -0.762 2.54) (end 0.762 -2.54) (stroke (width 0.254) (type default)) (fill (type none)))
      (polyline (pts (xy 0 2.54) (xy 0 -2.54)) (stroke (width 0) (type default)) (fill (type none)))
      (polyline (pts (xy -1.524 2.54) (xy -1.524 1.524) (xy 1.524 -1.524) (xy 1.524 -2.54)) (stroke (width 0) (type default)) (fill (type none)))
    )
    (symbol "Polyfuse_1_1"
      (pin passive line (at 0 3.81 270) (length 1.27) (name "" {_FONT.format('')}) (number "1" {_FONT.format('')}))
      (pin passive line (at 0 -3.81 90) (length 1.27) (name "" {_FONT.format('')}) (number "2" {_FONT.format('')}))
    )
  )"""



_HIDE = _FONT.format(' (hide yes)')
# Pin numbers are the pads of the lamp footprint. Everlight numbers its leads the other way round: 1 anode, 2 cathode.
LED = f"""(symbol "LED"
    (pin_numbers (hide yes))
    (pin_names (offset 1.016) (hide yes))
    (exclude_from_sim no) (in_bom yes) (on_board yes)
    (property "Reference" "D" (at 0 3.81 0) {_FONT.format('')})
    (property "Value" "LED" (at 0 -3.81 0) {_FONT.format('')})
    (property "Footprint" "" (at 0 0 0) {_HIDE})
    (property "Datasheet" "" (at 0 0 0) {_HIDE})
    (property "Description" "Light emitting diode, pin 1 cathode, pin 2 anode" (at 0 0 0) {_HIDE})
    (symbol "LED_0_1"
      (polyline (pts (xy -1.27 -1.27) (xy -1.27 1.27)) (stroke (width 0.254) (type default)) (fill (type none)))
      (polyline (pts (xy -1.27 0) (xy 1.27 0)) (stroke (width 0) (type default)) (fill (type none)))
      (polyline (pts (xy 1.27 -1.27) (xy 1.27 1.27) (xy -1.27 0) (xy 1.27 -1.27)) (stroke (width 0.254) (type default)) (fill (type none)))
      (polyline (pts (xy -0.508 1.524) (xy -2.032 3.048) (xy -1.27 3.048) (xy -2.032 3.048) (xy -2.032 2.286)) (stroke (width 0) (type default)) (fill (type none)))
    )
    (symbol "LED_1_1"
      (pin passive line (at -3.81 0 0) (length 2.54) (name "K" {_FONT.format('')}) (number "1" {_FONT.format('')}))
      (pin passive line (at 3.81 0 180) (length 2.54) (name "A" {_FONT.format('')}) (number "2" {_FONT.format('')}))
    )
  )"""
DRAWN = (POLYFUSE, LED)


def lamp_footprint() -> bytes:
    """3 mm lamp with the lens on the origin. Everlight drawing: pitch 2.54, leads 0.5 (0.71 over the corners), flat at the cathode."""
    name, flat, r = spec.LAMP_FP, -1.75, 2.12
    line = lambda layer, width, *points: [f'  (fp_line (start {ax:g} {ay:g}) (end {bx:g} {by:g}) (stroke (width {width}) (type solid)) (layer "{layer}"))'
                                          for (ax, ay), (bx, by) in zip(points, points[1:])]
    ring = lambda layer, d, width: f'  (fp_circle (center 0 0) (end {d / 2:g} 0) (stroke (width {width}) (type solid)) (fill none) (layer "{layer}"))'
    text = lambda key, value, y, layer: f'  (property "{key}" "{value}" (at 0 {y:g} 0) (layer "{layer}") (effects (font (size 1 1) (thickness 0.15))))'
    e = 2.45
    out = [f'(footprint "{name}"', '  (version 20260206)', '  (generator "tzdm_mix5_library")', '  (generator_version "10.0")', '  (layer "F.Cu")',
           '  (descr "Everlight 204-10SURD/S530-A3, 3 mm through-hole LED, pad 1 cathode, lens axis at the origin")', text('Reference', 'REF**', -3.6, 'F.SilkS'),
           text('Value', name, 3.6, 'F.Fab'), '  (attr through_hole)', ring('F.Fab', 4.0, 0.1), ring('F.Fab', 3.0, 0.1), *line('F.Fab', 0.1, (flat, -0.97), (flat, 0.97)),
           *line('F.CrtYd', 0.05, (-e, -e), (e, -e), (e, e), (-e, e), (-e, -e)),
           # The bar is the cathode side; the arcs leave the pads free.
           *line('F.SilkS', 0.2, (-2.5, -1.2), (-2.5, 1.2)),
           *(f'  (fp_arc (start {-0.9:g} {s * 1.92:g}) (mid 0 {s * r:g}) (end 0.9 {s * 1.92:g}) (stroke (width 0.15) (type solid)) (layer "F.SilkS"))' for s in (-1, 1)),
           *(f'  (pad "{n}" thru_hole {shape} (at {x} 0) (size 1.8 1.8) (drill 0.9) (layers "*.Cu" "*.Mask"))' for n, shape, x in (('1', 'rect', -1.27), ('2', 'circle', 1.27)))]
    model = f'  (model "${{KIPRJMOD}}/../../shared/lib/{shape_file(name)}" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))'
    return '\n'.join([*out, '  (embedded_fonts no)', model, ')', '']).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def shape_file(fp: str) -> str:
    return f'{spec.LIB}.3dshapes/{fp}.wrl'


def drawn() -> dict[str, tuple[bytes, str]]:
    """{file: (bytes, generator)} of everything made by this repository. The shapes read the footprints of the library."""
    import model_geometry
    return {shape_file(fp): (model_geometry.wrl(fp).encode(), 'model_geometry') for fp in model_geometry.KIND} | {
        LAMP: (lamp_footprint(), 'library')}


def build(paths: dict[str, Path]) -> dict[str, bytes]:
    def show(repo, path):
        return subprocess.run(['git', '-C', str(paths[repo]), 'show', f'{SOURCES[repo][1]}:{path}'], check=True, capture_output=True).stdout
    at = lambda name: 'osc' if name in FROM_OSC else 'ao'
    # file here: (repository, path there)
    sources = {SYM: ('ao', f'{LIB["ao"]}.kicad_sym')}
    sources |= {f'{spec.LIB}.pretty/{f}.kicad_mod': (at(f), f'{LIB[at(f)]}.pretty/{f}.kicad_mod') for f in FOOTPRINTS}
    sources[f'{spec.LIB}.pretty/{spec.POT_FP}.kicad_mod'] = ('central', MASTER)
    sources[f'{spec.LIB}.3dshapes/IC_TSSOP-14_4.4x5.0.wrl'] = ('ao', f'{LIB["ao"]}.3dshapes/IC_TSSOP-14_4.4x5.0.wrl')
    meshes = {'ao': 'hardware/shared/models/kicad-packages', 'osc': 'hardware/shared/lib/packages'}
    sources |= {f'packages/{f}.glb': (at(f), f'{meshes[at(f)]}/{f}.glb') for f in MESHES}
    raw = {k: show(*v) for k, v in sources.items()}
    out = {k: v.replace(f'tzdm-{sources[k][0]}'.encode(), spec.LIB.encode()) if k.endswith('.kicad_mod') else v for k, v in raw.items()}
    text = raw[SYM].decode()
    symbols = [block(text, f'(symbol "{there}"').replace('tzdm-ao', spec.LIB).replace(there, name) for name, there in SYMBOLS.items()] + [*DRAWN]
    out[SYM] = ('(kicad_symbol_lib\n  (version 20241209)\n  (generator "tzdm_mix5_library")\n  (generator_version "10.0")\n  '
                + '\n  '.join(symbols) + '\n)\n').encode()
    made = drawn()
    out |= {k: v for k, (v, _) in made.items()}
    manifest = json.loads(show('ao', f'{meshes["ao"]}/manifest.json'))['packages']
    osc_receipt = json.loads(show('osc', 'hardware/shared/lib/library-receipts.json'))['files']
    receipt = {'sources': {k: {'repository': url, 'commit': commit} for k, (url, commit) in SOURCES.items()}, 'files': {}}
    for k, v in out.items():
        entry = {'sha256': sha(v)}
        if k in sources:
            entry |= {'repository': sources[k][0], 'from': sources[k][1], 'source_sha256': sha(raw[k])}
            entry['change'] = 'selected symbols, library name; fuse and lamp symbols drawn by library.py' if k == SYM else 'library name only' if v != raw[k] else 'none'
        else:
            entry['generated_by'] = f'hardware/shared/gen/{made[k][1]}.py'
        if k.startswith('packages/') and sources[k][0] == 'osc':
            entry |= {f: osc_receipt[k][f] for f in ('fidelity', 'licence', 'step', 'step_sha256')}
        elif k.startswith('packages/'):
            m = manifest[Path(k).stem]
            entry |= {'fidelity': f'family: {m["note"]}; display only, not proven for the fitted part', 'licence': MESH_LICENCE,
                      'step': f'kicad-packages3D 10.0.9 {m["step"]}', 'step_sha256': m['step_sha256']}
        receipt['files'][k] = entry
    return out | {RECEIPT: (json.dumps(receipt, indent=2) + '\n').encode()}


def check() -> list[str]:
    receipt = json.loads((LIBDIR / RECEIPT).read_text())
    problems = [f'{k}: differs from the receipt' for k, v in receipt['files'].items() if sha((LIBDIR / k).read_bytes()) != v['sha256']]
    present = {str(p.relative_to(LIBDIR)) for p in LIBDIR.rglob('*') if p.is_file()}
    problems += [f'{k}: not in the receipt' for k in sorted(present - set(receipt['files']) - {RECEIPT})]
    problems += [f'{k}: differs from {tool}.py' for k, (v, tool) in drawn().items() if (LIBDIR / k).read_bytes() != v]
    library = (LIBDIR / SYM).read_text()
    problems += [f'{SYM}: a symbol differs from library.py' for symbol in DRAWN if symbol not in library]
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--sources', type=Path)
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    paths = {r: a.sources / url.rsplit('/', 1)[1] for r, (url, _) in SOURCES.items()} if a.sources else {}
    if not a.check and not paths:
        ap.error('--sources DIR is required to rebuild')
    files = build(paths) if paths else {}
    if a.check:
        problems = check() + [f'{k}: differs from a rebuild' for k, v in files.items() if (LIBDIR / k).read_bytes() != v]
        for p in problems:
            print('FAIL', p)
        if not problems:
            print('PASS library matches its receipt' + (' and a rebuild from its sources' if files else ''))
        return 1 if problems else 0
    for k, v in files.items():
        (LIBDIR / k).parent.mkdir(parents=True, exist_ok=True)
        (LIBDIR / k).write_bytes(v)
    print(f'{len(files)} files written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
