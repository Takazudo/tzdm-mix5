#!/usr/bin/env python3
"""Board checks with KiCad: rebuild, design rules, nets, copper isolation and failing mutations.

    /usr/bin/python3 hardware/tzdm-mix5-3u/test/board.py
"""
from __future__ import annotations

import filecmp
from pathlib import Path
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[3]
VARIANT = 'tzdm-mix5-3u'
SOURCES = {'layout.py', 'panel.py', 'build.py', 'width_study.py', 'width-study.md', 'fp-lib-table', 'sym-lib-table',
           f'{VARIANT}.kicad_pro', f'{VARIANT}.kicad_sch'}


def tree(cad: Path) -> set[str]:
    return {f.relative_to(cad).as_posix() for f in cad.rglob('*') if f.is_file() and f.suffix not in ('.pyc', '.kicad_prl', '.lck')}


def main() -> int:
    committed = REPO / 'hardware' / VARIANT / 'cad'
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(REPO / 'hardware', Path(d) / 'hardware')
        cad = Path(d) / 'hardware' / VARIANT / 'cad'
        for name in tree(cad) - SOURCES:
            (cad / name).unlink()
        sys.path[:0] = [str(cad), str(cad.parent / 'test')]
        import build as B
        import copper
        T, L = B.T, B.L

        B.build()
        B.export()
        if tree(cad) != tree(committed):
            raise SystemExit(f'FAIL generated files differ: {sorted(tree(cad) ^ tree(committed))}')
        _, changed, errors = filecmp.cmpfiles(cad, committed, sorted(tree(cad)), shallow=False)
        if changed or errors:
            raise SystemExit(f'FAIL rebuild differs from the committed files: {changed + errors}')
        print(f'PASS rebuild: {len(tree(cad) - SOURCES)} generated files are identical, with the assembly model and part lists')

        import verify
        nets = T.spec.nets(VARIANT)
        findings = (T.drc(B.PCB) + T.drc(B.PANEL, parity=False) + verify.check_nets(VARIANT, T.pad_nets(B.PCB))
                    + copper.check(B.PCB, nets))
        if findings:
            raise SystemExit('FAIL\n  ' + '\n  '.join(findings))
        print('PASS design rules with schematic parity: 0 violations, 0 unconnected; pad nets pass the circuit rules')
        print(f'PASS copper traced without net names: {len(set(nets.values()) - {None})} separate nets, every open pin alone, ground poured on both sides')

        front, rear = B.LAYERS[L.F], B.LAYERS[L.B]
        tip = lambda n: L.JACKS[f'J{n}'][1] + L.TIP
        switch = L.JACKS['J6'][1] + B.G.pads(T.spec.JACK_FP)['TN']['at'][1]

        def bridge(net, *points, layer=front):  # drawn on one net, so only its copper tells
            return lambda pcb: T.track(pcb, net, points, layer)

        def cut(net, layer):
            def change(pcb):
                for t in list(pcb.GetTracks()):
                    if t.GetNetname() == net and t.GetClass() == 'PCB_TRACK' and t.GetLayer() == layer:
                        pcb.Delete(t)
            return change

        def no_ground(pcb):
            for z in list(pcb.Zones()):
                pcb.Delete(z)

        faults = {'a bridge from IN 1 to IN 2': (bridge('/mixer/IN1', (L.JACK_X, tip(1)), (3.0, tip(1) + 2), (3.0, tip(2) - 2), (L.JACK_X, tip(2))), '/mixer/IN1'),
                  'a bridge between the summing nets': (bridge('/mixer/SUM_A', (L.POT_X + 2.5, 45.0), (L.POT_X - 2.5, 45.0)), '/mixer/SUM_A'),
                  'a cut summing net': (cut('/mixer/SUM_B', front), '/mixer/SUM_B'), 'a cut wiper': (cut('/mixer/WIPER5', rear), '/mixer/WIPER5'),
                  'an op amp without its negative supply': (cut('VEE', front), 'VEE'), 'a cut level wiper': (cut('/mixer/LEVEL', front), '/mixer/LEVEL'),
                  'missing ground copper': (no_ground, 'ground pour on F.Cu'),
                  'a connected switch pad at OUT': (bridge('/mixer/OUT', (L.JACK_X, switch), (4.3, switch + 2)), 'J6.TN')}
        for label, (change, want) in faults.items():
            pcb = B.draw_board()
            change(pcb)
            B.write(pcb)
            seen, rules = [f for f in copper.check(B.PCB, nets) if want in f], T.drc(B.PCB)
            if not seen or not rules:
                raise SystemExit(f'FAIL accepts {label}: copper {seen}, design rules {rules}')
            print(f'PASS rejects {label}: {seen[0]}; design rules report {len(rules)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
