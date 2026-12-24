#!/usr/bin/env python3
"""End-to-end check of the shared board tools on throwaway boards (KiCad's python + trimesh).

    /usr/bin/python3 hardware/shared/test/test_tools.py [--keep DIR]

Builds a widely spaced trial board and panel in a temporary copy of the hardware folder: panel parts on the
front, the others on the rear, ground poured and one net routed. It then requires that only the unrouted nets
are reported, that the board nets match the specification, that a second build has identical bytes, that the
assembly model, parts list and placement file hold every part, and that a missing track, a short between two inputs
and a part under a jack terminal are reported. The trial spacing is not a design: the real geometry is in the cad folder.
"""
from __future__ import annotations

import argparse
import csv
import json
import multiprocessing
from pathlib import Path
import shutil
import struct
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]


def build(T, cad: Path, variant: str, fault: str = ''):
    placed, nets = T.spec.placed(variant), T.spec.nets(variant)
    front_parts = [r for r, p in placed.items() if p['footprint'] in T.spec.FRONT]
    rear = [r for r in placed if r not in front_parts]
    positions = {r: (8.0 + 160.0 * (i // 6), 10.0 + 24.0 * (i % 6), 0.0) for i, r in enumerate(front_parts)}
    # Rear parts in columns between the columns of panel parts, turned through all four directions.
    positions |= {r: (28.0 + 24.0 * (i % 5), 24.0 + 24.0 * (i // 5), 90.0 * (i % 4)) for i, r in enumerate(rear)}
    height = max(y for _, y, _ in positions.values()) + 22.0
    board = T.new_board(1.6, f'{variant} tool trial', 'trial')
    T.place_parts(board, variant, positions)
    T.outline(board, 0, 0, 200, height)
    pads = {(fp.GetReference(), p.GetNumber()): (p.GetPosition().x / 1e6 - T.ORIGIN[0], p.GetPosition().y / 1e6 - T.ORIGIN[1])
            for fp in board.GetFootprints() for p in fp.Pads()}
    if fault != 'open':
        (ax, ay), (bx, by) = pads['J1', 'T'], pads['R1', '1']
        T.track(board, nets['J1', 'T'], [(ax, ay), (15.0, ay), (15.0, by - 3.0), (bx, by - 3.0), (bx, by)])
    if fault == 'short':
        (ax, ay), (bx, by) = pads['J2', 'T'], pads['J3', 'T']
        T.track(board, nets['J2', 'T'], [(ax, ay), (2.0, ay), (2.0, by), (bx, by)])
    T.gnd_pour(board, 0.5, 0.5, 199.5, height - 0.5)
    for i in range(int(height // 8) - 1):
        T.via(board, T.spec.GND, 150.0, 8.0 * i + 6.0)
    T.text(board, variant[-2:].upper(), 150, 2.0)
    pcb, panel = cad / f'{variant}.kicad_pcb', cad / f'{variant}-panel.kicad_pcb'
    T.save(board, pcb, T.INTERLOCKED_JACKS)
    front = T.new_board(1.6, f'{variant} panel trial', 'trial')
    T.outline(front, -1, -1, 201, height + 1)
    for i, r in enumerate(front_parts, 1):
        T.npth(front, f'H{i}', *positions[r][:2], 6.2, r)
    T.panel_project(panel.with_suffix('.kicad_pro'))
    T.save(front, panel, None)
    return pcb, panel


UNROUTED = 'unconnected_items: '


def exercise(T, X, G, verify, work: Path, variant: str) -> None:
    cad = work / 'hardware' / variant / 'cad'
    project = (cad / f'{variant}.kicad_pro').read_bytes()
    pcb, panel = build(T, cad, variant)
    drc = T.drc(pcb)
    findings = [f for f in drc if not f.startswith(UNROUTED)] + T.drc(panel, parity=False)
    findings += verify.check_nets(variant, T.pad_nets(pcb))
    findings += [f for f in drc if f.startswith(UNROUTED) and ('[GND]' in f or ('of J1' in f and 'of R1 ' in f))]
    if findings:
        raise SystemExit(f'FAIL {variant}:\n  ' + '\n  '.join(findings))
    first = (pcb.read_bytes(), panel.read_bytes())
    build(T, cad, variant)
    assert (pcb.read_bytes(), panel.read_bytes()) == first, 'second build differs'
    assert (cad / f'{variant}.kicad_pro').read_bytes() == project, 'project file changed'
    out = work / 'out' / variant
    out.mkdir(parents=True)
    placed, kinds = X.parts(pcb), {r: p['MPN'] for r, p in T.spec.placed(variant).items()}
    assert {r: p['mpn'] for r, p in placed.items()} == kinds, 'parts on the board differ from the specification'
    solids = [f for p in placed.values() for f in G.placed_features(p, 1.6, 1.6)]
    assert not G.conflicts(solids), G.conflicts(solids)
    under = dict(placed['R1'], x=placed['J1']['x'], y=placed['J1']['y'] + 4.92)
    if not any('terminal-T' in c for c in G.conflicts(G.placed_features(under, 1.6) + solids)):
        raise SystemExit(f'FAIL {variant}: a part under a jack terminal was not reported')
    for name in ('a.glb', 'b.glb'):
        G.write_glb(pcb, panel, out / name, placed, 1.6, 1.6)
    glb = (out / 'a.glb').read_bytes()
    assert glb == (out / 'b.glb').read_bytes(), 'second model differs'
    nodes = {n.get('name', '') for n in json.loads(glb[20:20 + struct.unpack('<I', glb[12:16])[0]])['nodes']}
    first_feature = {T.spec.JACK_FP: 'body~front~derived', T.spec.POT_FP: 'body~front~derived', T.spec.LAMP_FP: 'chip~front~derived',
                     T.spec.HEADER_FP: 'insulator~rear~derived'}
    want = {f'{r}~{first_feature.get(p["footprint"], "package~rear~family")}' for r, p in placed.items()}
    assert want <= nodes, f'missing from the model: {sorted(want - nodes)}'
    files = X.gerbers(pcb, out / 'gerber')
    assert all(any(f'{side}_Paste' in f for f in files) for side in 'FB'), 'a paste layer is missing'
    X.bom(pcb, out / 'bom.csv')
    assert sum(int(row['Quantity']) for row in csv.DictReader((out / 'bom.csv').open())) == len(kinds), 'the parts list is not complete'
    X.placement(pcb, out / 'placement.csv')
    listed = {row.split(',')[0] for row in (out / 'placement.csv').read_text().splitlines()[1:]}
    assert listed == {r for r, p in placed.items() if p['footprint'] not in T.spec.THROUGH_HOLE}, 'the placement file does not list exactly the surface-mount parts'
    X.assembly_drawing(pcb, out / 'assembly.svg', variant)
    X.layer_svg(pcb, out / 'rear.svg', 'B.Cu,B.Silkscreen,Edge.Cuts', mirror=True)
    X.render(pcb, out / 'rear.png', 'bottom', 600, 900)
    print(f'PASS {variant}: only unrouted nets reported, parity clean, rebuild identical, {len(placed)} parts in the model and lists')
    for fault, want in {'open': (UNROUTED, 'of J1', 'of R1 '), 'short': ('IN2]', 'IN3]')}.items():
        broken, _ = build(T, cad, variant, fault)
        if not any(all(w in f for w in want) for f in T.drc(broken)):
            raise SystemExit(f'FAIL {variant}: {fault} was not reported')
    print(f'PASS {variant}: rejects a missing track, a short between two inputs and a part under a jack terminal')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--keep', type=Path, help='new directory to keep the trial files in')
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as d:
        work = a.keep or Path(d) / 'work'
        shutil.copytree(ROOT / 'hardware', work / 'hardware')
        sys.path.insert(0, str(work / 'hardware/shared/gen'))
        import board_tools
        import exports
        import model_geometry
        import verify
        jobs = [multiprocessing.get_context('fork').Process(target=exercise, args=(board_tools, exports, model_geometry, verify, work, v))
                for v in board_tools.spec.VARIANTS]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join()
    return 1 if any(job.exitcode for job in jobs) else 0


if __name__ == '__main__':
    raise SystemExit(main())
