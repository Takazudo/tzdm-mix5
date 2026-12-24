#!/usr/bin/env python3
"""Write every generated file from layout.py (KiCad's python + trimesh).

    /usr/bin/python3 hardware/tzdm-mix5-3u/cad/build.py [--renders DIR]

--renders also writes KiCad pictures to DIR. They are for looking at and are not committed.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
CAD = Path(__file__).resolve().parent
sys.path[:0] = [str(CAD), str(CAD.parents[1] / 'shared/gen'), str(CAD.parents[1] / 'shared/panel')]
import pcbnew  # noqa: E402

import board_tools as T  # noqa: E402
import exports as X  # noqa: E402
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import panel_art as A  # noqa: E402
from panel import PANEL as FACE  # noqa: E402

PCB, PANEL = CAD / f'{L.VARIANT}.kicad_pcb', CAD / f'{L.VARIANT}-panel.kicad_pcb'
LAYERS = {L.F: pcbnew.F_Cu, L.B: pcbnew.B_Cu}


def draw_board():
    board = T.new_board(L.BOARD_T, L.VARIANT, L.REVISION)
    T.place_parts(board, L.VARIANT, L.positions())
    (x0, x1), (y0, y1) = L.BOARD_X, L.BOARD_Y
    T.outline(board, x0, y0, x1, y1)
    tracks, vias = L.copper()
    for net, layer, width, points in tracks:
        T.track(board, net, points, LAYERS[layer], width)
    for net, x, y in vias:
        T.via(board, net, x, y)
    T.gnd_pour(board, x0 + L.POUR_INSET, y0 + L.POUR_INSET, x1 - L.POUR_INSET, y1 - L.POUR_INSET)
    silk(board)
    return board


def silk(board):
    """Rear marks. Test points are existing pads: the label stands beside the pad with that net."""
    rear = pcbnew.B_SilkS
    for ref, (x, y, _) in L.JACKS.items():
        if ref == 'J6':         # its output resistor stands behind this jack
            T.text(board, f'{ref} {T.spec.JACKS[ref]}', x - 1.8, y - 3.05, angle=90)
        else:
            T.text(board, f'{ref} {T.spec.JACKS[ref]}', x, y + 0.8)
    for ref, (x, y, _) in L.POTS.items():
        T.text(board, f'{ref} {T.spec.POTS[ref]}', x, y + (9.95 if ref == 'RV4' else 2.6))     # the amplifiers stand behind RV4
    T.text(board, f'{L.VARIANT} {L.REVISION}', 14.0, 42.0, size=1.2, thickness=0.18, angle=90)
    T.text(board, 'UP', 14.0, 12.8, size=1.2, thickness=0.18)
    for wing in (-0.7, 0.7):
        T.line(board, rear, (14.0, 10.4), (14.0 + wing, 11.4))
    T.text(board, 'D3 CLIP', 14.0, 94.6)
    for layer in (rear, pcbnew.F_SilkS):
        T.text(board, 'K', 10.1, 99.85, layer=layer)
    T.text(board, 'GND', 2.7, 100.6)
    T.text(board, 'OUT', 4.55, 104.0, angle=90)
    T.text(board, 'VEE', 5.6, 107.4)
    T.text(board, 'VCC', 25.3, 105.0)
    T.text(board, 'SUM', 16.6, 71.0)
    # The pin 1 ring of the header stands between RED and STRIPE.
    T.text(board, '-12 V RED', 14.9, 109.01)
    T.text(board, 'STRIPE', 6.9, 109.01)
    T.text(board, '+12 V', 22.7, 109.01)


def draw_panel():
    if faults := A.check(FACE):
        raise SystemExit('FAIL panel print: ' + '; '.join(faults))
    panel = T.new_board(L.PANEL_T, f'{L.VARIANT} panel', L.REVISION)
    T.outline(panel, 0, 0, L.PANEL_W, L.PANEL_H)
    for ref, (x, y, _) in L.JACKS.items():
        T.npth(panel, f'B{ref}', x, y, L.JACK_BORE_D, ref)
    for ref, (x, y, _) in L.POTS.items():
        T.npth(panel, f'B{ref}', x, y, L.POT_BORE_D, ref)
    for ref, (x, y, _) in L.LAMP.items():
        T.npth(panel, f'B{ref}', x, y, L.LAMP_BORE_D, ref)
    A.screws_on(panel, FACE)
    A.print_on(panel, FACE)
    return panel


def write(board, path: Path = PCB) -> None:
    T.save(board, path, T.INTERLOCKED_JACKS)


def build() -> None:
    write(draw_board())
    T.panel_project(PANEL.with_suffix('.kicad_pro'))
    T.save(draw_panel(), PANEL, None)


def export() -> None:
    drawings, fab = CAD / 'drawings', CAD / 'fab'
    drawings.mkdir(exist_ok=True)
    fab.mkdir(exist_ok=True)
    X.gerbers(PCB, fab / 'gerber')
    X.gerbers(PANEL, fab / 'panel-gerber')
    X.bom(PCB, fab / f'{L.VARIANT}-bom.csv')
    X.placement(PCB, fab / f'{L.VARIANT}-placement.csv')
    X.check_placement(PCB, fab / f'{L.VARIANT}-bom.csv', fab / f'{L.VARIANT}-placement.csv')
    X.assembly_drawing(PCB, drawings / f'{L.VARIANT}-assembly.svg', L.VARIANT)
    X.layer_svg(PCB, drawings / 'board-front-copper.svg', 'F.Cu,Edge.Cuts')
    X.layer_svg(PCB, drawings / 'board-rear-copper.svg', 'B.Cu,Edge.Cuts', mirror=True)
    (drawings / 'panel-front.svg').write_text(A.svg(FACE))
    G.write_glb(PCB, A.meshes(FACE, L.BOARD_T + G.FRONT_Z), CAD / f'assembly/{L.VARIANT}-assembly.glb', X.parts(PCB), L.BOARD_T, L.PANEL_T,
                nuts=A.nut_colours(FACE))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--renders', type=Path)
    a = ap.parse_args()
    build()
    export()
    if a.renders:
        a.renders.mkdir(parents=True, exist_ok=True)
        for pcb, name in ((PCB, 'board'), (PANEL, 'panel')):
            for side, view in (('top', 'front'), ('bottom', 'rear')):
                X.render(pcb, a.renders / f'{name}-{view}.png', side, 600, 1800)


if __name__ == '__main__':
    main()
