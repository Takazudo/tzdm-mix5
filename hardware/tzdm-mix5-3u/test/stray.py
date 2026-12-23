#!/usr/bin/env python3
"""Stray capacitance from each input to the summing nets of the finished board, and the centre leak it causes (KiCad's python + numpy).

    /usr/bin/python3 hardware/tzdm-mix5-3u/test/stray.py [--cell 0.6]

A small electrostatic model per channel: the copper of one row, both ground pours, the jack tip contact and the inside of
the potentiometer are cut into small charged patches in a uniform dielectric. The estimate leans to the high side: FR-4
stands everywhere, also where there is air, and neither the potentiometer case nor anything outside the row is a shield. The
contact inside the jack and the resistance element are trial shapes. Hum pickup and real parts remain bench items.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'cad'), str(HERE.parents[1] / 'shared/gen'), str(HERE.parents[1] / 'shared/sim')]
import numpy as np  # noqa: E402
import pcbnew  # noqa: E402

import layout as L  # noqa: E402
import network as N  # noqa: E402
import spec  # noqa: E402

PCB = HERE.parent / 'cad' / f'{L.VARIANT}.kicad_pcb'
EPS = 4.4 * 8.854e-15               # F/mm, FR-4
ABOVE, BELOW = 6.5, 11.5            # height of the row window over and under the shaft axis, mm
CONTACT_W, CONTACT_H = 2.0, 9.0     # trial: tip contact through the whole jack body
ELEMENT_Z, ELEMENT_R = 5.0, 4.0     # trial: resistance element of the potentiometer
SUM_TO_GROUND = 20e-12              # as in shared/sim/run.py
LIMITS = {1e3: -60.0, 20e3: -40.0}


def patches(board, row: int, cell: float, fault=()):
    """[(conductor, x, y, z, area)] of one row; every net that is not of interest counts as ground."""
    y0, y1 = L.ROWS[row - 1] - ABOVE, L.ROWS[row - 1] + BELOW
    names = {f'/mixer/{n}': n.rstrip('12345') for n in (f'IN{row}', f'WIPER{row}')} | {f'/mixer/{n}': n for n in ('SUM_A', 'SUM_B')}
    name = lambda net: names.get(net, 'GND')
    out = []
    z = {pcbnew.F_Cu: 0.0, pcbnew.B_Cu: -L.BOARD_T}

    def strip(net, a, b, width, height, step=0.5):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out.extend((net, a[0] + (b[0] - a[0]) * (i + .5) / n, a[1] + (b[1] - a[1]) * (i + .5) / n, height, max(math.dist(a, b) / n, 0.1) * width)
                   for i in range(n))

    mm = lambda p: (p.x / 1e6 - 100, p.y / 1e6 - 100)
    for t in board.GetTracks():
        if t.GetClass() == 'PCB_TRACK':
            strip(name(t.GetNetname()), mm(t.GetStart()), mm(t.GetEnd()), t.GetWidth() / 1e6, z[t.GetLayer()])
    for net, a, b, width, layer in fault:
        strip(net, a, b, width, z[{L.F: pcbnew.F_Cu, L.B: pcbnew.B_Cu}[layer]])
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            x, y = mm(pad.GetPosition())
            box = pad.GetBoundingBox()
            w, h = box.GetWidth() / 1e6, box.GetHeight() / 1e6
            for layer in z:
                if pad.IsOnLayer(layer):
                    nx, ny = (max(1, round(v / 0.6)) for v in (w, h))
                    out.extend((name(pad.GetNetname()), x + w * ((i + .5) / nx - .5), y + h * ((j + .5) / ny - .5), z[layer], w * h / nx / ny)
                               for i in range(nx) for j in range(ny))
    for zone in board.Zones():
        for layer in z:
            if zone.IsOnLayer(layer):
                fill = zone.GetFilledPolysList(layer)
                for i in range(math.ceil(L.PANEL_W / cell)):
                    for j in range(math.ceil((y1 - y0) / cell)):
                        x, y = (i + .5) * cell, y0 + (j + .5) * cell
                        if fill.Contains(pcbnew.VECTOR2I(int((x + 100) * 1e6), int((y + 100) * 1e6))):
                            out.append(('GND', x, y, z[layer], cell * cell))
    jx, jy, _ = L.JACKS[f'J{row}']
    px, py, _ = L.POTS[f'RV{row}']
    for k in range(9):          # front and rear face of the tip contact
        out.append(('IN', jx, jy + L.TIP, (k + .5) * CONTACT_H / 9, 2 * CONTACT_W * CONTACT_H / 9))
    for net, dx in (('SUM_B', -2.5), ('WIPER', 0.0), ('SUM_A', 2.5)):
        for k in range(5):      # terminal and its way to the element
            out.append((net, px + dx, py + L.TERMINALS, k + .5, 2.0))
    for k in range(-6, 7):      # element, split at the wiper in the middle of its travel
        angle = math.radians(k * 22.0)
        net = 'WIPER' if k == 0 else 'SUM_A' if k > 0 else 'SUM_B'
        out.append((net, px + ELEMENT_R * math.sin(angle), py - ELEMENT_R * math.cos(angle), ELEMENT_Z, 1.5 * 2.0))
    return [p for p in out if y0 <= p[2] <= y1]


def capacitance(items) -> dict[tuple[str, str], float]:
    """Farads from the input and the wiper to each summing net."""
    x, y, z, area = (np.array([p[i] for p in items]) for i in (1, 2, 3, 4))
    r = np.sqrt((x[:, None] - x) ** 2 + (y[:, None] - y) ** 2 + (z[:, None] - z) ** 2)
    own = np.sqrt(area) / 3.525     # mean potential of an evenly charged square
    near = np.maximum(own[:, None], own)
    potential = 1 / np.maximum(r, near)
    np.fill_diagonal(potential, 1 / own)
    net = np.array([p[0] for p in items])
    q = np.linalg.solve(potential, np.stack([net == n for n in ('IN', 'WIPER')], 1).astype(float)) * 4 * math.pi * EPS
    return {(a, b): max(0.0, -q[net == b, i].sum()) for i, a in enumerate(('IN', 'WIPER')) for b in ('SUM_A', 'SUM_B')}


def leak(c: dict[tuple[str, str], float]) -> dict[float, float]:
    """Worst dB over 5 % capacitors with the channel at its electrical centre. All channels are the same circuit."""
    v, worst = N.values(), {f: -math.inf for f in LIMITS}
    stray = [('/mixer/IN1' if a == 'IN' else '/mixer/WIPER1', f'/mixer/{b}', value) for (a, b), value in c.items()]
    stray += [(f'/mixer/{n}', spec.GND, SUM_TO_GROUND) for n in ('SUM_A', 'SUM_B')]
    for s in (0, 1, -1):
        over = {'C3': v['C3'] * (1 + .05 * s), 'C4': v['C4'] * (1 - .05 * s)}
        x = N.centre(overrides=over)
        net = N.Network(N.knobs([x, .5, .5, .5, .5]), over, stray=stray)
        for f in worst:
            worst[f] = max(worst[f], 20 * math.log10(abs(net.gains(f)[0])))
    return worst


def run(cell: float, fault=(), rows=spec.CHANNELS):
    board = pcbnew.LoadBoard(str(PCB))
    out = {}
    for row in rows:
        c = capacitance(patches(board, row, cell, fault))
        out[row] = (c, leak(c))
    return out


passes = lambda result: all(worst[f] <= limit for _, worst in result.values() for f, limit in LIMITS.items())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--cell', type=float, default=0.6, help='size of the ground patches, mm')
    a = ap.parse_args()
    result = run(a.cell)
    for row, (c, worst) in result.items():
        print(f'REPORT channel {row}: ' + ', '.join(f'{a}-{b} {v * 1e15:.1f} fF' for (a, b), v in c.items())
              + ', leak ' + ', '.join(f'{v:.1f} dB at {f / 1e3:g} kHz' for f, v in worst.items()))
    if not passes(result):
        print('FAIL centre leak with the stray capacitance of the finished tracks')
        return 1
    print('PASS centre leak with the stray capacitance of the finished tracks: ' + ', '.join(f'{max(w[f] for _, w in result.values()):.1f} dB at {f / 1e3:g} kHz (limit {limit:g})' for f, limit in LIMITS.items()))
    # An input track that runs beside SUM_B for a whole row must fail
    beside = [('IN', (19.8, L.ROWS[1] - ABOVE), (19.8, L.ROWS[1] + BELOW), 0.25, L.F)]
    if passes(run(a.cell, beside, [2])):
        print('FAIL accepts an input track beside a summing net')
        return 1
    print('PASS rejects an input track beside a summing net')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
