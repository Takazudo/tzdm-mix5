#!/usr/bin/env python3
"""Mechanical fit and placement of the committed board and panel files. Standard library only.

    python3 hardware/tzdm-mix5-3u/test/fit.py [--mutate] [--report]

Positions are read back from the .kicad_pcb files, not from layout.py. Every limit below is a calculation from drawings,
maximum part heights and project trial values; none of it is fit proof.
"""
from __future__ import annotations

import argparse
import copy
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
CAD = HERE.parent / 'cad'
sys.path[:0] = [str(CAD), str(HERE.parents[1] / 'shared/gen')]
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import spec  # noqa: E402
from core import child, children, parse  # noqa: E402

JACK, POT, LAMP, POWER = (G.P[k] for k in ('jack', 'pot', 'lamp', 'power'))
ORIGIN = 100.0          # board_tools.ORIGIN, which needs pcbnew to import
BODY_TOL = JACK['tolerance']
POT_TOL = 0.30          # trial, on the potentiometer body
AXIS_ERR = 0.10         # part or card placement error, as used for tzdm-ao
ROUTE_TOL = 0.20        # routed board edge
BORE_TOL = 0.10
CARD_MAX_H = 110.0
EDGE_COPPER = 0.30
HOLE_TO_HOLE = 0.45
SCREW_HEAD_D = 6.0      # trial M3 oval head
PLUG_D, PLUG_D_WIDE = 8.0, 10.0  # trial plug barrels; only the first is a limit
PLUG_ALLOW = 0.6        # combined barrel diameter and position allowance, as used for tzdm-ao
KNOB_ALLOW = 0.4        # trial: knob diameter and shaft position
WEB_MIN = 1.0           # trial panel material beside a hole
SLOT_WEB_MIN = 0.5      # trial panel material between a screw slot and the panel side
PANEL_T_TOL = 0.10      # relative
NUT_TOL = 0.10
SPARE_THREAD_MIN = 0.3  # trial: the whole nut is on the thread, with some thread left
SHAFT_TOL = 0.5         # Bourns shaft length
KNOB_GRIP = 10.0        # trial shaft length in front of the panel
PRINT_TOL = 0.2                     # trial: diameter or length of the printed lamp rod
SLOT = L.HP * L.HP_PITCH
SLOT_SIDE = (SLOT - L.PANEL_W) / 2  # half of the gap to the next panel
RAIL_Y = 9.0            # trial: rails and their screws stay above this line and below its mirror image
SOCKET_TOL = 0.075      # half of the +/-0.15 on the socket width and length
SOLDER_GAP = 0.35       # trial room between the shroud and a pad that is soldered by hand
PART_GAP = 0.25         # trial room between a courtyard and such a pad, as in tzdm-vcf; the courtyard adds 0.25 to the part
PIN1_MARK = 0.27        # the TSSOP-14 courtyard is this much wider on the pin 1 side, for the printed mark only
SHROUD_TOL = 0.15       # XUNPU drawing: +/-0.30 on the length, half of it here; the width has half as much
SIDE_GAP = 0.2          # trial room between a rear part and the side of the shroud
DECOUPLING_MAX = 3.0    # brief: 100 nF within 3 mm of the supply pin
NEAR_MAX = 4.5          # trial: input resistor to its jack tip, feedback parts to their op amp pins
SUM_MAX = 90.0          # trial track length of a summing net: 66 mm past the pots and the links at the amplifiers
SUM_APART = 0.6         # trial distance from a summing net to tracks of other signals on the same side of the board
SUMMING = ('SUM_A', 'SUM_B')
JOINED = {'SUM_A': ('SUM_A_OUT',), 'SUM_B': ('SUM_A_OUT', 'SUM')}  # nets on the feedback parts of these nodes
QUIET_FROM = ('IN1', 'IN2', 'IN3', 'IN4', 'IN5', 'SUM', 'LEVEL', 'DRIVE', 'OUT', 'CLIP', 'LAMP_K', 'LAMP_A', 'VCC', 'VEE')


def _rect(tree):
    xs, ys = [], []
    for s in children(tree, 'gr_line'):
        if child(s, 'layer')[1] == 'Edge.Cuts':
            for p in (child(s, 'start'), child(s, 'end')):
                xs.append(float(p[1]) - ORIGIN)
                ys.append(float(p[2]) - ORIGIN)
    return ('rect', min(xs), min(ys), max(xs), max(ys))


def _parts(tree):
    out = {}
    for fp in children(tree, 'footprint'):
        name = {p[1]: p[2] for p in children(fp, 'property')}
        at = [float(v) for v in child(fp, 'at')[1:]]
        ref = name['Reference']
        out[ref] = dict(ref=ref, x=at[0] - ORIGIN, y=at[1] - ORIGIN, rot=(at + [0.0])[2], value=name['Value'],
                        rear=child(fp, 'layer')[1] == 'B.Cu', footprint=fp[1].split(':')[-1],
                        nets={p[1]: (child(p, 'net') or [''])[-1] for p in children(fp, 'pad')},
                        drill=[float(child(p, 'drill')[1]) for p in children(fp, 'pad') if child(p, 'drill') and child(p, 'drill')[1] != 'oval'],
                        slot=[tuple(map(float, child(p, 'drill')[2:4])) for p in children(fp, 'pad') if child(p, 'drill') and child(p, 'drill')[1] == 'oval'])
    return out


def _tracks(tree) -> dict[str, list]:
    """{net without its sheet: [(start, end, width, layer)]}."""
    out: dict[str, list] = {}
    for t in children(tree, 'segment'):
        a, b = (tuple(float(v) - ORIGIN for v in child(t, k)[1:]) for k in ('start', 'end'))
        out.setdefault(child(t, 'net')[1].split('/')[-1], []).append((a, b, float(child(t, 'width')[1]), child(t, 'layer')[1]))
    return out


def read() -> dict:
    """Everything the checks need, from the two board files."""
    board, panel = (parse((CAD / f'{L.VARIANT}{s}.kicad_pcb').read_text()) for s in ('', '-panel'))
    thickness = lambda t: float(child(child(t, 'general'), 'thickness')[1])
    holes = _parts(panel)
    return dict(card=_rect(board), face=_rect(panel), card_t=thickness(board), panel_t=thickness(panel), tracks=_tracks(board), parts=_parts(board),
                bores={p['value']: (p['x'], p['y'], p['drill'][0]) for r, p in holes.items() if r.startswith('B')},
                fix={r: (round(p['x'], 3), round(p['y'], 3), *p['slot'][0]) for r, p in holes.items() if r.startswith('H')})


def inside(shape, rect) -> float:
    """Smallest distance from a shape to the inside of a rectangle; negative when it sticks out."""
    if shape[0] == 'circle':
        r = shape[3] / 2
        shape = ('rect', shape[1] - r, shape[2] - r, shape[1] + r, shape[2] + r)
    return min(shape[1] - rect[1], shape[2] - rect[2], rect[3] - shape[3], rect[4] - shape[4])


def solids(d: dict) -> list[dict]:
    """Every body, terminal, joint, knob and cable envelope of the module in board coordinates."""
    return [f for p in d['parts'].values() for f in G.placed_features(p, d['card_t'], d['panel_t'])]


def pad(p: dict, name: str):
    return G.place(G.pad_shape(name, p['footprint']), p['x'], p['y'], p['rot'], p['rear'])


def pads(p: dict) -> list:
    return [pad(p, n) for n in G.pads(p['footprint'])]


def middle(shape) -> tuple[float, float]:
    return (shape[1], shape[2]) if shape[0] == 'circle' else ((shape[1] + shape[3]) / 2, (shape[2] + shape[4]) / 2)


def length(d: dict, net: str) -> float:
    return sum(math.dist(a, b) for a, b, *_ in d['tracks'][net])


def _segment_gap(s, t) -> float:
    """Edge to edge distance of two straight tracks."""
    (a, b, w, _), (c, e, v, _) = s, t
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if side(a, b, c) * side(a, b, e) < 0 and side(c, e, a) * side(c, e, b) < 0:
        return -(w + v) / 2

    def point(p, q, r):
        dx, dy = r[0] - q[0], r[1] - q[1]
        k = ((p[0] - q[0]) * dx + (p[1] - q[1]) * dy) / ((dx * dx + dy * dy) or 1)
        k = min(1.0, max(0.0, k))
        return math.hypot(p[0] - q[0] - k * dx, p[1] - q[1] - k * dy)
    return min(point(a, c, e), point(b, c, e), point(c, a, b), point(e, a, b)) - (w + v) / 2


def apart(d: dict, one: str, two: str) -> float:
    """Smallest gap between the tracks of two nets on the same side of the board."""
    return min((_segment_gap(s, t) for s in d['tracks'][one] for t in d['tracks'].get(two, ()) if s[3] == t[3]), default=math.inf)


def crossings(d: dict) -> list[float]:
    """Angles in degrees at which other tracks cross the summing nets on the opposite side of the board."""
    out = []
    for net in SUMMING:
        for other, tracks in d['tracks'].items():
            for s in d['tracks'][net]:
                for t in tracks if other not in (net, spec.GND, *JOINED[net]) else ():
                    if s[3] != t[3] and _segment_gap(s, t) < 0:
                        angle = abs(math.degrees(math.atan2(s[1][1] - s[0][1], s[1][0] - s[0][0]) - math.atan2(t[1][1] - t[0][1], t[1][0] - t[0][0]))) % 180
                        out.append(min(angle, 180 - angle))
    return out


def measure(d: dict) -> list[tuple[str, float, float, str]]:
    """(check, nominal, what is left after the allowance, meaning of the allowance). Left over below 0 fails."""
    rows = []

    def row(name, nominal, allowance, why):
        rows.append((name, round(nominal, 3) + 0.0, round(nominal - allowance, 3) + 0.0, why))

    parts, card, face, every = d['parts'], d['card'], d['face'], solids(d)
    of = lambda fp: {r: p for r, p in parts.items() if p['footprint'] == fp}
    jacks, pots, lamp, header = of(spec.JACK_FP), of(spec.POT_FP), of(spec.LAMP_FP), parts['P1']
    front = {**jacks, **pots, **lamp}
    f = {(s['ref'], s['name']): s for s in every}
    shape = lambda ref, name: f[ref, name]['shape']
    gap = lambda one, two: min((G.clearance(a, b) for ra, a in one for rb, b in two if ra != rb), default=math.inf)
    named = lambda refs, *names: [(r, shape(r, n)) for r in refs for n in names]
    copper = lambda refs: [(r, c) for r in refs for c in pads(parts[r])]
    terminals = lambda refs: [(s['ref'], s['shape']) for s in every if s['ref'] in refs and s['name'].startswith('terminal')]

    # Parts on the front of the board
    row('jack body to the next jack body', gap(named(jacks, 'body'), named(jacks, 'body')), 2 * BODY_TOL + 2 * AXIS_ERR, 'body 0.15 and position 0.10, both jacks')
    row('jack body to the next jack pad copper', gap(named(jacks, 'body'), copper(jacks)), BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('jack body to a potentiometer body', gap(named(jacks, 'body'), named(pots, 'body')), BODY_TOL + POT_TOL / 2 + 2 * AXIS_ERR, 'bodies 0.15 and 0.15, position 0.10 both')
    row('potentiometer body to the next potentiometer body', gap(named(pots, 'body'), named(pots, 'body')), POT_TOL + 2 * AXIS_ERR, 'bodies 0.15, position 0.10, both')
    row('potentiometer body to the next terminal pad', gap(named(pots, 'body'), [(r, pad(p, n)) for r, p in pots.items() for n in '123']), POT_TOL / 2 + AXIS_ERR, 'body 0.15, position 0.10')
    row('jack or potentiometer body to another part\'s pad copper', min(gap(named(jacks, 'body'), copper([*pots, *lamp, 'P1'])), gap(named(pots, 'body'), copper([*jacks, *lamp, 'P1']))),
        BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    play = (max(d['bores'][r][2] for r in lamp) - LAMP['lens_d'] + BORE_TOL + PRINT_TOL) / 2      # the rod off the middle of its hole
    row('lamp rod to a jack or potentiometer body', gap(named(lamp, 'rod'), named([*jacks, *pots], 'body')), play + PRINT_TOL / 2 + BODY_TOL + AXIS_ERR,
        f'rod off the middle {play:.2f}, rod 0.10, body 0.15, position 0.10')
    row('hole of one part to a hole of the next', gap(terminals([*front, 'P1']), terminals([*front, 'P1'])), HOLE_TO_HOLE, 'hole to hole 0.45')
    row('pad copper to the card edge', min(inside(c, card) for _, c in copper(parts)), EDGE_COPPER, 'copper to edge 0.30')
    row('front bodies inside the card', min(inside(s, card) for _, s in named([*jacks, *pots], 'body')), BODY_TOL, 'body 0.15')

    # Card and panel outline
    sides = lambda s: min(s[1] - face[1], face[3] - s[3])
    row('card height below 110', CARD_MAX_H - (card[4] - card[2]), ROUTE_TOL, 'routed edge 0.20')
    row('card inside the 30.48 slot', sides(card) + SLOT_SIDE, ROUTE_TOL + AXIS_ERR, 'routed edge 0.20, position 0.10')
    row('card away from the rails', min(card[2] - RAIL_Y, (face[4] - RAIL_Y) - card[4]), ROUTE_TOL / 2 + AXIS_ERR, 'trial rail line 9.0 from both panel ends, edge 0.10, position 0.10')
    row('panel width inside 6HP', SLOT - (face[3] - face[1]), 0.0, 'none')

    # Panel holes
    if set(d['bores']) != set(front) or {r: h[2:] for r, h in d['fix'].items()} != dict.fromkeys(L.FIX, (L.FIX_L, L.FIX_D)):
        raise SystemExit('FAIL panel holes do not match the jacks, potentiometers, lamp and two screw slots')
    off = lambda r: max(abs(d['bores'][r][0] - parts[r]['x']), abs(d['bores'][r][1] - parts[r]['y']))
    row('panel hole centre to part axis (0.01 limit)', 0.01 - max(map(off, front)), 0.0, 'none')
    radial = lambda refs, dia: min((d['bores'][r][2] - dia) / 2 - off(r) for r in refs)
    row('jack thread in its panel hole, radial', radial(jacks, JACK['thread_d']), (BORE_TOL + BODY_TOL) / 2 + AXIS_ERR, 'hole 0.10 and thread 0.15 on diameter, position 0.10')
    row('jack step beyond the edge of its panel hole, at the corners', math.hypot(JACK['step_w'], JACK['step_l']) / 2 - max(d['bores'][r][2] for r in d['bores'] if r.startswith('J')) / 2,
        (L.JACK_BORE_D - JACK['thread_d'] + BORE_TOL) / 2 + BODY_TOL + 0.5, 'thread at the side of its hole 0.55, step 0.15, trial 0.5')
    row('potentiometer shaft in its panel hole, radial', radial(pots, POT['shaft_d']), BORE_TOL / 2 + 2 * AXIS_ERR, 'hole 0.10 on diameter, position 0.20')
    row('lamp rod tip in its panel hole, radial', radial(lamp, LAMP['lens_d']), (BORE_TOL + PRINT_TOL) / 2, 'hole 0.10 and rod 0.20 on diameter')
    row('lamp rod foot beyond the edge of its panel hole, all round', min(LAMP['rod_d'] - d['bores'][r][2] for r in lamp) / 2 - play, PRINT_TOL / 2 + BORE_TOL / 2, 'rod and hole at their limits')
    row('lamp rod foot to the LED', LAMP['pocket_d'] / 2 - math.hypot(LAMP['chip_l'], LAMP['chip_w']) / 2, play + PRINT_TOL / 2 + 2 * AXIS_ERR, f'rod off the middle {play:.2f}, rod 0.10, position 0.10 both')
    row('ceiling of the lamp rod pocket above the LED', LAMP['pocket_h'] - LAMP['chip_h'], PRINT_TOL + 0.1, 'rod 0.20, solder 0.10')
    row('room for the lamp rod between board and panel', G.FRONT_Z - LAMP['rod_h'], BODY_TOL, 'jack 0.15; two more lengths are at hand')
    circle = lambda x, y, dia: ('circle', x, y, dia)
    bores = [circle(*h) for h in d['bores'].values()]
    slots = [('rect', x - length / 2, y - width / 2, x + length / 2, y + width / 2) for x, y, length, width in d['fix'].values()]
    pairs = lambda shapes: min(G.clearance(a, b) for i, a in enumerate(shapes) for b in shapes[:i])
    row('panel material beside a hole', min(inside(h, face) for h in bores), WEB_MIN - BORE_TOL / 2, 'trial minimum 1.0')
    row('panel material beside a screw slot', min(inside(s, face) for s in slots), SLOT_WEB_MIN + BORE_TOL / 2, 'trial minimum 0.5 at the round end of the slot')
    row('panel material between holes', pairs(bores + slots), WEB_MIN, 'trial minimum 1.0')

    # In front of the panel
    heads = [circle(x + k * (length - width) / 2, y, SCREW_HEAD_D) for x, y, length, width in d['fix'].values() for k in (-1, -0.5, 0, 0.5, 1)]    # anywhere along the slot
    nuts = [s for _, s in named(jacks, 'washer')]
    knobs = [s for _, s in named(pots, 'knob')]
    plugs = {w: [circle(p['x'], p['y'], w) for p in jacks.values()] for w in (PLUG_D, PLUG_D_WIDE)}
    row('screw head inside the panel sides, middle of the slot', min(sides(('rect', x - SCREW_HEAD_D / 2, 0, x + SCREW_HEAD_D / 2, 0)) for x, *_ in d['fix'].values()), AXIS_ERR, 'position 0.10')
    row('screw head to a washer, knob or 8 mm plug', min(G.clearance(a, b) for a in heads for b in nuts + knobs + plugs[PLUG_D]), PLUG_ALLOW, 'trial 0.6')
    row('washer inside the panel sides', min(sides(('rect', s[1] - s[3] / 2, 0, s[1] + s[3] / 2, 0)) for s in nuts), AXIS_ERR, 'position 0.10')
    row('knob inside the panel sides', min(sides(('rect', s[1] - s[3] / 2, 0, s[1] + s[3] / 2, 0)) for s in knobs), KNOB_ALLOW, 'trial 0.4')
    row('knob to the next knob', pairs(knobs), 2 * KNOB_ALLOW, 'trial 0.4 both')
    row('knob to a washer', min(G.clearance(a, b) for a in knobs for b in nuts), KNOB_ALLOW, 'trial 0.4')
    row('knob to an 8 mm plug', min(G.clearance(a, b) for a in knobs for b in plugs[PLUG_D]), KNOB_ALLOW + PLUG_ALLOW / 2, 'trial 0.4 and 0.3')
    row('8 mm plug to the next plug in the column', pairs(plugs[PLUG_D]), PLUG_ALLOW, 'trial 0.6')
    lens = [s for _, s in named(lamp, 'lens')]
    row('lamp rod tip to a knob, washer or 8 mm plug', min(G.clearance(a, b) for a in lens for b in knobs + nuts + plugs[PLUG_D]), KNOB_ALLOW, 'trial 0.4')
    beside = lambda w: min(p['x'] for p in jacks.values()) + SLOT - max(p['x'] for p in pots.values()) - (w + POT['knob_d']) / 2
    row('knob to an 8 mm plug of the same module next door', beside(PLUG_D), KNOB_ALLOW + PLUG_ALLOW / 2, 'trial 0.4 and 0.3')

    # Rear parts, header and cable
    package = [(s['ref'], s['shape']) for s in every if s['name'] == 'package']
    shroud, cable = shape('P1', 'insulator'), shape('P1', 'idc-socket')
    unmarked = [(r, ('rect', s[1], s[2], s[3] - PIN1_MARK, s[4]) if r == 'U1' else s) for r, s in package]
    row('rear part to a pad soldered by hand', gap(unmarked, copper([*front, 'P1'])), PART_GAP, 'trial 0.25 from the courtyard, without the printed pin 1 mark of U1')
    row('rear part to the next rear part', gap(package, package), 0.0, 'courtyards, none')
    row('rear parts inside the card', min(inside(s, card) for _, s in package), 0.0, 'courtyards, none')
    row('shroud inside the card', inside(shroud, card), SHROUD_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('shroud to a pad soldered from the rear', gap([('P1', shroud)], copper(front)), SHROUD_TOL / 2 + SOLDER_GAP, 'body 0.075, trial 0.35')
    row('rear part beside the shroud', gap(package, [('P1', shroud)]), SHROUD_TOL + SIDE_GAP, 'body 0.15, trial 0.2')
    row('tallest surface-mount part below the shroud', POWER['body_depth'] - max(G.HEIGHTS[p['footprint']] + p.get('raised', 0) for p in parts.values() if p['footprint'] in G.HEIGHTS), 1.0, 'maximum part height, trial 1.0')
    hit = G.conflicts(every)
    row('colliding bodies, terminals, knobs and cable in this module' + (f' ({hit[0]})' if hit else ''), -float(len(hit)), 0.0, 'none')
    shift = lambda s: ('rect', s[1] + SLOT, s[2], s[3] + SLOT, s[4]) if s[0] == 'rect' else ('circle', s[1] + SLOT, *s[2:])
    hit = [c for c in G.conflicts(every + [dict(s, ref='next ' + s['ref'], shape=shift(s['shape'])) for s in every]) if c.count('next ') == 1]
    row('collisions with the same module next door' + (f' ({hit[0]})' if hit else ''), -float(len(hit)), 0.0, 'none')
    row('cable socket inside the panel sides', sides(cable), SOCKET_TOL + AXIS_ERR, 'socket 0.075, position 0.10')
    row('cable socket above the lower rail line', face[4] - RAIL_Y - cable[4], SOCKET_TOL + AXIS_ERR, 'socket 0.075, position 0.10')

    # Electrical placement
    span = lambda a, b: math.dist(middle(a), middle(b))
    to = lambda ref, pin, other, its: span(pad(parts[ref], pin), pad(parts[other], its))
    rails = (('U1', '4', 'C7', '1'), ('U1', '11', 'C8', '2'), ('U2', '8', 'C9', '1'), ('U2', '4', 'C10', '2'))
    row('100 nF within 3 mm of its supply pin', DECOUPLING_MAX - max(to(*r) for r in rails), 0.0, 'pad centres')
    row('input resistor within 4.5 mm of its jack tip', NEAR_MAX - max(to(f'J{n}', 'T', f'R{n}', '1') for n in spec.CHANNELS), 0.0, 'pad centres')
    loops = (('U1', '1', 'C3', '1'), ('U1', '2', 'C3', '2'), ('U1', '2', 'R6', '2'), ('U1', '7', 'C5', '1'), ('U1', '6', 'C5', '2'), ('U1', '6', 'R8', '2'), ('U1', '8', 'C6', '1'), ('U1', '9', 'C6', '2'))
    row('feedback parts within 4.5 mm of their op amp pins', NEAR_MAX - max(to(*r) for r in loops), 0.0, 'pad centres')
    clockwise = lambda p: (middle(pad(p, '3'))[0] - middle(pad(p, '1'))[0] if p['nets']['3'].endswith('/SUM_A') or p['nets']['1'] == spec.GND else -1.0)
    row('clockwise end of every potentiometer at the right, terminals down', min(clockwise(p) if middle(pad(p, '2'))[1] > p['y'] else -1.0 for p in pots.values()), 0.0,
        'seen from the front, clockwise moves the wiper to terminal 3; terminal 3 carries SUM_A, or SUM at LEVEL')
    row('summing nets shorter than 90 mm each', SUM_MAX - max(length(d, n) for n in SUMMING), 0.0, 'all tracks of a net')
    row('summing nets to tracks of other signals on the same side', min(apart(d, n, o) for n in SUMMING for o in QUIET_FROM if o not in JOINED[n]), SUM_APART, 'trial 0.6')
    row('tracks behind the summing nets cross at right angles', min(crossings(d)) - 90.0, 0.0, 'degrees off 90')

    # Stack
    row('drawn panel thickness', 0.001 - abs(d['panel_t'] - L.PANEL_T), 0.0, 'none')
    row('drawn card thickness', 0.001 - abs(d['card_t'] - L.BOARD_T), 0.0, 'none')
    row('shortest terminal beyond the card rear', min(p['terminal_len'] for p in (JACK, POT, POWER)) - d['card_t'], 0.25 + d['card_t'] * 0.1 + 0.5,
        'terminal 0.25, card 10 %, trial 0.5 solder length')
    row('jack bodies seat on the panel before the potentiometers', G.FRONT_Z - POT['housing_depth'] - POT['front_feature'], BODY_TOL + POT_TOL, 'bodies 0.15 and 0.30')
    for t in (L.PANEL_T,):
        row(f'spare thread in front of the nut, {t} panel', JACK['bushing_h'] - JACK['collar_h'] - t - JACK['washer_h'] - JACK['nut_h'],
            BODY_TOL + t * PANEL_T_TOL + NUT_TOL + SPARE_THREAD_MIN, 'thread 0.15, panel 10 %, nut 0.10, trial 0.3 left')
        row(f'shaft in front of the panel for the knob, {t} panel', POT['shaft_l'] - G.FRONT_Z - t, KNOB_GRIP + SHAFT_TOL + t * PANEL_T_TOL, 'trial grip 10.0, shaft 0.5, panel 10 %')
        row(f'lamp rod in front of the panel, {t} panel', LAMP['rod_h'] + LAMP['lens_l'] - G.FRONT_Z - t, PRINT_TOL + BODY_TOL + t * PANEL_T_TOL, 'rod 0.20, jack 0.15, panel 10 %')
    return rows


def reported(d: dict) -> list[str]:
    """Values without a pass limit."""
    f = {(s['ref'], s['name']): s for s in solids(d)}
    deep = lambda name: G.FRONT_Z - f['P1', name]['z'][0]
    cable = f['P1', 'idc-socket']['shape']
    jacks = sorted((p['x'], p['y']) for p in d['parts'].values() if p['footprint'] == spec.JACK_FP)
    pots = [(p['x'], p['y']) for p in d['parts'].values() if p['footprint'] == spec.POT_FP]
    pitch = min(b[1] - a[1] for a, b in zip(jacks, jacks[1:]))
    gaps = {n: sorted((round(apart(d, n, o), 2), o) for o in QUIET_FROM if apart(d, n, o) < math.inf) for n in SUMMING}
    tip = lambda n, net: min(math.dist(middle(pad(d['parts'][f'J{n}'], 'T')), middle(pad(d['parts'][f'RV{n}'], p))) for p in ('1' if net == 'SUM_B' else '3'))
    return [f'depth behind the panel: {deep("insulator"):.1f} to the shroud, {deep("idc-socket"):.1f} to the top of the mated cable socket, '
            f'{deep("cable-bend"):.1f} with the {POWER["bend"]:.0f} mm trial cable bend',
            f'cable socket X {cable[1]:.2f} to {cable[3]:.2f}, Y {cable[2]:.2f} to {cable[4]:.2f}: {d["face"][4] - cable[4]:.2f} above the lower panel end',
            f'card below the last jack axis: {d["card"][4] - jacks[-1][1]:.1f} to the card end, {middle(cable)[1] - jacks[-1][1]:.1f} to the header middle',
            f'10 mm plugs: {pitch - PLUG_D_WIDE:.2f} between plugs in the column, {pots[0][0] - jacks[0][0] - 11.0:.2f} to a 12 mm knob in the same row, '
            f'{jacks[0][0] + SLOT - pots[0][0] - 11.0:.2f} to a knob of the same module next door',
            *(f'{n}: {length(d, n):.1f} mm of track; nearest on the same side: ' + ', '.join(f'{o} {g:.2f}' for g, o in gaps[n][:5])
              + f'; {tip(1, n):.1f} from its terminals to the jack tip of the same row' for n in SUMMING),
            f'{len(crossings(d))} tracks cross behind the summing nets']


def failures(d: dict) -> list[str]:
    return [f'{name}: {left:+.3f} left' for name, _, left, _ in measure(d) if left < -1e-6]


def _part(d, ref, dx=0.0, dy=0.0, bore=True, **fields):
    p = d['parts'][ref]
    d['parts'][ref] = dict(p, x=p['x'] + dx, y=p['y'] + dy, **fields)
    if bore and ref in d['bores']:
        x, y, dia = d['bores'][ref]
        d['bores'][ref] = (x + dx, y + dy, dia)


def _all(d, prefix, **kw):
    for r in [r for r in d['bores'] if r.startswith(prefix)]:
        _part(d, r, **kw)


def _set(d, key, **fields):
    names = ('_', 'x0', 'y0', 'x1', 'y1')
    d[key] = tuple(fields.get(n, v) for n, v in zip(names, d[key]))


def _hole(d, ref, dia):
    d['bores'][ref] = (*d['bores'][ref][:2], dia)


def _track(d, net, *points, layer=L.F):
    d['tracks'][net] = [*d['tracks'][net], *((a, b, 0.25, layer) for a, b in zip(points, points[1:]))]


def _swap_ends(d):
    nets = d['parts']['RV2']['nets']
    _part(d, 'RV2', nets={**nets, '1': nets['3'], '3': nets['1']})


def _slot(d, ref, dx=0.0, dy=0.0):
    x, y, *size = d['fix'][ref]
    d['fix'][ref] = (x + dx, y + dy, *size)


MUTATIONS = {
    'overlapping jacks': ('jack body to the next jack body', lambda d: _part(d, 'J2', dy=-7.0)),
    'jacks too close to each other\'s pads': ('next jack pad copper', lambda d: _part(d, 'J2', dy=-4.0)),
    'potentiometers that stand together': ('next potentiometer body', lambda d: _part(d, 'RV2', dy=-6.0)),
    'potentiometer terminals under the next body': ('next terminal pad', lambda d: _part(d, 'RV2', dy=-4.0)),
    'the pot column moved to the jacks': ('jack body to a potentiometer body', lambda d: _all(d, 'RV', dx=-6.6)),
    'a header under a jack': ('another part\'s pad copper', lambda d: _part(d, 'P1', dy=-9.0)),
    'a lamp against the jack': ('lamp rod to a jack', lambda d: _part(d, 'D3', dx=-0.6)),
    'holes that meet': ('hole of one part', lambda d: _part(d, 'J6', dy=-13.2)),
    'a column moved up': ('pad copper to the card edge', lambda d: _all(d, 'J', dy=-1.1)),
    'a jack past the card side': ('front bodies inside the card', lambda d: _all(d, 'J', dx=-1.7)),
    'a card that is too tall': ('card height', lambda d: _set(d, 'card', y1=d['card'][4] + 0.2)),
    'a card that is too wide': ('card inside the 30.48 slot', lambda d: _set(d, 'card', x1=d['card'][3] + 0.3)),
    'a card at the rail': ('card away from the rails', lambda d: _set(d, 'card', y0=9.1)),
    'a panel wider than 6HP': ('panel width', lambda d: _set(d, 'face', x1=30.6)),
    'a shifted panel hole': ('panel hole centre', lambda d: _part(d, 'J3', dx=0.1, bore=False)),
    'a small jack hole': ('jack thread', lambda d: _hole(d, 'J3', 6.2)),
    'a wide jack hole': ('jack step', lambda d: _hole(d, 'J3', 9.0)),
    'a small shaft hole': ('potentiometer shaft', lambda d: _hole(d, 'RV3', 6.4)),
    'a small lamp hole': ('lamp rod tip in its', lambda d: _hole(d, 'D3', 3.2)),
    'a lamp hole that swallows the rod': ('foot beyond the edge', lambda d: _hole(d, 'D3', 3.8)),
    'a large shaft hole': ('panel material beside', lambda d: _hole(d, 'RV3', 13.0)),
    'a lamp hole at the shaft hole': ('panel material between', lambda d: _part(d, 'D3', dx=3.3)),
    'a screw slot at the side': ('beside a screw slot', lambda d: _slot(d, 'H2', dx=-0.5)),
    'a screw slot near a front part': ('screw head to a washer', lambda d: _slot(d, 'H1', dy=12.0)),
    'a washer past the panel side': ('washer inside', lambda d: _all(d, 'J', dx=-2.4)),
    'a knob past the panel side': ('knob inside', lambda d: _all(d, 'RV', dx=1.1)),
    'knobs that touch': ('knob to the next knob', lambda d: _part(d, 'RV2', dy=-4.0)),
    'a knob over a washer': ('knob to a washer', lambda d: _all(d, 'RV', dx=-6.2)),
    'a knob against a plug': ('knob to an 8 mm plug:', lambda d: _all(d, 'RV', dx=-5.8)),
    'plugs that touch in the column': ('8 mm plug to the next plug', lambda d: _part(d, 'J2', dy=-8.0)),
    'a lamp under a knob': ('lamp rod tip to a knob', lambda d: _part(d, 'D3', dx=1.7)),
    'a knob against the module next door': ('plug of the same module next door', lambda d: _all(d, 'RV', dx=3.5)),
    'a part on a potentiometer joint': ('soldered by hand', lambda d: _part(d, 'C8', dy=-0.3)),
    'two rear parts on each other': ('next rear part', lambda d: _part(d, 'R8', dy=-0.2)),
    'a part past the card side': ('rear parts inside', lambda d: _part(d, 'C1', dx=1.0)),
    'a shroud past the card end': ('shroud inside the card', lambda d: _part(d, 'P1', dy=0.3)),
    'a shroud at the LEVEL terminals': ('shroud to a pad', lambda d: _part(d, 'P1', dy=-1.6)),
    'a diode against the shroud': ('beside the shroud', lambda d: _part(d, 'D1', dx=-0.2)),
    'a tall rear part': ('tallest surface-mount part', lambda d: _part(d, 'C2', raised=7.0)),
    'a header behind the lamp joints': ('colliding bodies', lambda d: _part(d, 'P1', dy=-14.0)),
    'a module that reaches next door': ('next door', lambda d: _part(d, 'P1', dx=8.0)),
    'a cable past the panel side': ('cable socket inside', lambda d: _part(d, 'P1', dx=6.5)),
    'a cable at the rail': ('lower rail line', lambda d: _part(d, 'P1', dy=2.3)),
    'a distant 100 nF capacitor': ('100 nF within', lambda d: _part(d, 'C10', dx=-3.0)),
    'a distant input resistor': ('input resistor', lambda d: _part(d, 'R3', dx=3.0)),
    'a distant feedback capacitor': ('feedback parts', lambda d: _part(d, 'C3', dy=5.0)),
    'a potentiometer with swapped ends': ('clockwise end', _swap_ends),
    'a potentiometer turned around': ('clockwise end', lambda d: _part(d, 'RV2', rot=180.0)),
    'a long summing net': ('summing nets shorter', lambda d: _track(d, 'SUM_B', (20.25, 24.55), (20.25, 11.0), (24.0, 11.0))),
    'an input beside a summing net': ('tracks of other signals', lambda d: _track(d, 'IN2', (6.35, 38.97), (19.9, 38.97), (19.9, 45.0))),
    'a track that follows behind a summing net': ('right angles', lambda d: _track(d, 'WIPER2', (19.0, 42.0), (22.0, 48.0), layer=L.B)),
    'a thick panel': ('drawn panel thickness', lambda d: d.update(panel_t=3.0)),
    'a thick card': ('beyond the card rear', lambda d: d.update(card_t=3.0)),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--mutate', action='store_true')
    ap.add_argument('--report', action='store_true', help='print every value as a Markdown table')
    a = ap.parse_args()
    good = read()
    rows = measure(good)
    if a.report:
        print('| Check | Nominal | Left after allowance | Allowance |\n| --- | --- | --- | --- |')
        for name, nominal, left, why in rows:
            print(f'| {name[0].upper() + name[1:]} | {nominal:.3f} | {left:.3f} | {why} |')
    for line in reported(good):
        print('REPORT', line)
    if bad := failures(good):
        print('\n'.join(f'FAIL {b}' for b in bad))
        return 1
    print(f'PASS fit: {len(rows)} checks on the committed board and panel')
    for label, (want, change) in MUTATIONS.items() if a.mutate else ():
        d = copy.deepcopy(good)
        change(d)
        hit = [f for f in failures(d) if want in f]
        if not hit:
            print(f'FAIL accepts {label}: {failures(d)}')
            return 1
        print(f'PASS rejects {label}: {hit[0]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
