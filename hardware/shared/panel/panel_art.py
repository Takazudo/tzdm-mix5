"""Print, screw holes and 3D mesh of a tzdm panel: black anodised aluminium with one white print.

Master: tzdm-central, panels/. Every module keeps an identical copy in hardware/shared/panel/ (see panels/README.md).
Style guide: https://tzdm.zudolab.dev/docs/architecture/panels/

A module describes its panel once, from the positions in its own layout.py:

    Panel('mix5', 30.0, 128.5, parts=[Part('J1', 'in', 6.35, 17.55, 'IN 1'), ...], signal=[['J1', 'RV1'], ...])

and draw(panel) returns the print as polygons in millimetres, X right, Y down, origin at the top left corner of the panel.
Move a part and the lines, names and gaps follow. Needs numpy, contourpy, shapely and fonttools; mesh() needs trimesh too.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import functools
import itertools
import math
from pathlib import Path
import re

import numpy as np
from shapely import affinity, make_valid, set_precision
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import polygonize, unary_union

ASSETS = Path(__file__).resolve().parent / 'assets'
BLACK, WHITE = '#1b1c1f', '#eeeeea'
H_3U, H_1U = 128.5, 39.65

THICKNESS = 1.5                             # aluminium
# M3 screw holes: length across the panel, height, centre from the side. The owner tuned them on the aluminium zudo-blanks:
# panels/alumi-blanks-v1-3U-4hp, -2hp and -1hp of https://github.com/Takazudo/zudo-blanks
SCREW_HOLES = {'wide': (10.28, 3.2, 6.045), 'slot': (5.2, 3.2, 3.505), 'fit': (3.2, 3.2, 2.5)}
SCREW_Y = 3.0                               # centre from the upper or lower edge
WIDE_FROM = 6                               # HP
HP = 5.08
MARGIN = 0.6                                # no print nearer to the panel edge
MIN_LINE = 0.25
THINNEST = 0.15                             # JLCCNC prints no line below this, silkscreen or laser
LINE_TOP, LINE_FOOT = 0.25, 0.95            # line width at the top and at the foot of the panel
FIRST, PITCH = 0.95, 3.1                    # first line from the bare metal round a part, then from line to line

STEP = 0.08                                 # sampling grid of the distance field
BARE = {'knob': 5.5, 'octave': 8.0, 'toggle': 4.1, 'button': 2.1, 'lamp': 1.6, 'post': 1.2, 'in': 4.7, 'out': 4.7, 'link': 4.7}     # radius without print; jacks 4.7, trimmers 4.2
HARDWARE = {'knob': 5.0, 'trimmer': 3.5, 'octave': 7.5, 'toggle': 4.0, 'button': 2.15, 'post': 2.75, 'in': 4.5, 'out': 4.5, 'link': 4.5}     # radius of what covers the panel; 4.5 is the 9 mm washer under a jack nut, the octave switch has the 15 mm knob
JACKS = ('in', 'out', 'link')
SIZE = {'lamp': 1.9, 'toggle': 2.0}         # type size of a name in mm, 2.4 otherwise; capitals are 0.7 of it
NAME_Y = {'knob': 7.9, 'trimmer': 6.55, 'toggle': -7.4}      # name below or above its part, -6.55 otherwise
SCREW_HEAD = 6.0
WINDOW_WEB = 1.0                            # metal between a window and the next one or the panel edge


@dataclass
class Part:
    ref: str
    kind: str                               # in, out, link (jacks), knob, trimmer (thin shaft without a knob), octave, toggle, button, lamp, post, window
    x: float
    y: float
    name: str = ''
    bore: float = 7.0
    bipolar: bool = False                   # knob or trimmer with its zero in the middle: a mark at the top, - and + at the ends
    ends: tuple = ()                        # names of the switch positions: up, down
    middle: tuple = ()                      # third position of a switch: (name, dx, dy)
    sideways: tuple = ()                    # names of the positions of a lever that moves left and right: left, centre, right
    red: bool = False                       # colour of a lamp in pictures
    dx: float = 0.0
    dy: float | None = None
    size: float | None = None
    window: tuple = ()                      # opening of a window: width, height, corner radius; x and y are its middle


@dataclass
class Panel:
    name: str                               # without tzdm-
    w: float
    h: float
    parts: list
    signal: list = field(default_factory=list)      # signal path: lists of part references and (x, y) points
    holes: list = field(default_factory=list)       # further slots: (x, y, length, width)
    screw: str = ''                         # 'fit' where print or parts leave no room for the hole that belongs to the width
    foot_line: bool = False                 # one line between the lower screw hole and the name, where bare metal there looks empty
    one_line_name: bool = False             # 2HP only: the short name on one line, where the names under the jacks take the room of the second line

    def __getitem__(self, ref):
        return next(p for p in self.parts if p.ref == ref)

    @property
    def full(self):
        return 'tzdm-' + self.name

    def points(self, line):
        return [(self[p].x, self[p].y) if isinstance(p, str) else p for p in line]


def screw_kind(w: float) -> str:
    """The hole that belongs to a panel width: the wide slot from 6HP, the short one below."""
    return 'wide' if w > WIDE_FROM * HP - 1 else 'slot'


def screws(panel: Panel) -> list[tuple[float, float, float, float]]:
    """(x, y, length, height) of the two screw holes: top right and bottom left. The other two corners are free for logo and name."""
    length, height, side = SCREW_HOLES[panel.screw or screw_kind(panel.w)]
    if panel.screw == 'fit':                # a round hole has no play, so both stand on the 5.08 mm grid; 2.5 mm on the 1HP blank
        side = (panel.w - HP * round(panel.w / HP - 1)) / 2
    return [(round(panel.w - side, 3), SCREW_Y, length, height), (round(side, 3), round(panel.h - SCREW_Y, 3), length, height)]


def screw_heads(panel: Panel) -> list[LineString]:
    """Where the middle of an M3 screw can stand in each hole."""
    return [LineString([(x - k, y), (x + k, y)]) for x, y, length, _ in screws(panel) for k in [(length - 3.0) / 2]]


# --- type and logo --------------------------------------------------------------------------------------------

@functools.cache
def _font(weight):
    from fontTools.ttLib import TTFont
    font = TTFont(ASSETS / f'jost-{weight}.ttf')
    return font, font.getBestCmap(), font.getGlyphSet(), font['head'].unitsPerEm


def _curve(points, n):
    """Bezier curve of any degree as n straight pieces, without its first point."""
    out = []
    for i in range(1, n + 1):
        t, p = i / n, points
        while len(p) > 1:
            p = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(p, p[1:])]
        out.append(p[0])
    return out


def _signed(ring):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2


def _winding(rings, q):
    """How often the rings go round a point."""
    turns = 0
    for r in rings:
        for a, b in zip(r, r[1:] + r[:1]):
            if (a[1] <= q.y) != (b[1] <= q.y) and (a[0] + (q.y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])) > q.x:
                turns += 1 if b[1] > a[1] else -1
    return turns


def _shape(rings):
    """Rings of one glyph. Strokes may overlap, as in the 4 of Jost, so a face counts when the rings go round it at all."""
    rings = [r for r in rings if len(r) > 2]
    lines = unary_union([LineString(r + r[:1]) for r in rings])
    return unary_union([f for f in polygonize(lines) if _winding(rings, f.representative_point())])


@functools.cache
def _glyph(char, weight):
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.basePen import decomposeQuadraticSegment
    font, cmap, glyphs, upm = _font(weight)
    pen = DecomposingRecordingPen(glyphs)
    glyphs[cmap[ord(char)]].draw(pen)
    rings = []
    for op, args in pen.value:
        if op == 'moveTo':
            rings.append([args[0]])
        elif op == 'lineTo':
            rings[-1].append(args[0])
        elif op == 'qCurveTo':
            for a, b in decomposeQuadraticSegment(args):
                rings[-1] += _curve([rings[-1][-1], a, b], 6)
        elif op == 'curveTo':
            rings[-1] += _curve([rings[-1][-1], *args], 8)
    return affinity.scale(_shape(rings), 1 / upm, -1 / upm, origin=(0, 0)), font['hmtx'][cmap[ord(char)]][0] / upm


def text_width(value, size, weight=700, spacing=0.1):
    return (sum(_glyph(c, weight)[1] for c in value) + spacing * (len(value) - 1)) * size


def text(x, y, value, size, weight=700, spacing=0.1, anchor='middle'):
    """Outlined text. y is the middle of the capitals."""
    x -= {'start': 0, 'middle': 0.5, 'end': 1}[anchor] * text_width(value, size, weight, spacing)
    out = []
    for c in value:
        shape, advance = _glyph(c, weight)
        out.append(affinity.translate(affinity.scale(shape, size, size, origin=(0, 0)), x, y + 0.35 * size))
        x += (advance + spacing) * size
    return unary_union(out)


LOGO_SIZES = 3.75, 5.1, 5.3, 5.7, 6.2      # heights in mm that panels/redraw_logo.py of tzdm-central drew the logo for
LOGO_PARTS = {'bird': (0, 1), 'block': (10 / 9, 923.2 / 900), 'all': (0, 1923.2 / 900)}     # left edge and width at height 1


def svg_paths(source):
    """The filled areas of the paths in an SVG file, even-odd."""
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.svgLib.path import parse_path
    found = []
    for tag in re.findall(r'<path\b[^>]*>', source):
        pen = RecordingPen()
        parse_path(re.search(r'\bd="([^"]*)"', tag)[1], pen)
        rings = []
        for op, args in pen.value:
            if op == 'moveTo':
                rings.append([args[0]])
            elif op in ('lineTo', 'curveTo', 'qCurveTo'):
                rings[-1] += _curve([rings[-1][-1], *args], 1 if op == 'lineTo' else 6)
        out = Polygon()
        for r in rings:
            if len(r) > 2:
                out = out.symmetric_difference(make_valid(Polygon(r)))
        if move := re.search(r'translate\(([-.\d]+)[ ,]([-.\d]+)\)', tag):
            out = affinity.translate(out, float(move[1]), float(move[2]))
        found.append(out)
    return found


@functools.cache
def _logos():
    """The logo as redrawn for panels: (bird, block with the letters) at height 1 for each size."""
    shapes = svg_paths((ASSETS / 'panel-logo.svg').read_text())
    out, top = {}, 0.0
    for i, h in enumerate(LOGO_SIZES):
        out[h] = [affinity.scale(affinity.translate(s, 0, -top), 1 / h, 1 / h, origin=(0, 0)) for s in shapes[2 * i:2 * i + 2]]
        top += h + 1
    return out


def logo_width(part, h):
    return LOGO_PARTS[part][1] * h


def logo(part, x, y, h):
    """Logo with its top left corner at (x, y) and height h, from the drawing for the next smaller size: enlarging keeps lines wide enough."""
    sizes = [size for size in LOGO_SIZES if size <= h + 1e-6]
    if not sizes:
        raise ValueError(f'the logo is drawn for {LOGO_SIZES[0]} mm and more, not for {h}')
    bird, block = _logos()[sizes[-1]]
    shape = {'bird': bird, 'block': block, 'all': unary_union([bird, block])}[part]
    return affinity.translate(affinity.scale(shape, h, h, origin=(0, 0)), x - LOGO_PARTS[part][0] * h, y)


def thin(shape, width=None):
    """The places where a shape is narrower than the print allows. Sharp corners do not count."""
    r = (width or THINNEST) / 2 - 0.0005
    rest = polygons(shape.difference(shape.buffer(-r).buffer(r * 1.03)))
    return [p for p in rest if max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) > 0.2]


# --- names ----------------------------------------------------------------------------------------------------

def polar(p, r, deg):
    a = math.radians(deg)
    return p.x + r * math.sin(a), p.y - r * math.cos(a)


def labels(panel):
    """(part, x, y, text, type size) of every name, switch position and mark."""
    out = []
    for p in panel.parts:
        if p.name:
            out.append((p, p.x + p.dx, p.y + (NAME_Y.get(p.kind, -6.55) if p.dy is None else p.dy), p.name, p.size or SIZE.get(p.kind, 2.4)))
        if p.ends:
            for t, dy in zip(p.ends, (-5.35, 5.4)):
                out.append((p, p.x, p.y + dy, t, 2.0 if len(t) == 1 else 1.65))
        if p.sideways:
            out += [(p, p.x + dx, p.y + dy, t, 2.0) for t, (dx, dy) in zip(p.sideways, ((-5.0, -3.9), (0.0, -5.35), (5.0, -3.9)), strict=True)]
        if p.middle:
            out.append((p, p.x + p.middle[1], p.y + p.middle[2], p.middle[0], 1.4))
        if p.kind == 'knob' and p.bipolar:
            out += [(p, p.x + dx, p.y + 5.65, t, 2.0) for t, dx in (('\u2212', -5.2), ('+', 5.2))]
        if p.kind == 'trimmer' and p.bipolar:
            out += [(p, p.x + dx, p.y + 3.9, t, 2.0) for t, dx in (('\u2212', -4.7), ('+', 4.7))]
        if p.kind == 'octave':
            # Alps drawing 7: the flat faces down at the first position, so a D knob starts at the top and turns 30 degrees per step
            out += [(p, *polar(p, 10.0, 30 * i), t, 1.8) for i, t in enumerate(('\u22122', '\u22121', '0', '+1', '+2', '+3'))]
    # A name near the side moves inwards until it fits
    half = lambda t, s: text_width(t, s) / 2 + 0.7
    return [(p, min(max(x, half(t, s)), panel.w - half(t, s)), y, t, s) for p, x, y, t, s in out]


def _to_window(X, Y, p):
    """Distance from points to the edge of a window, negative inside."""
    w, h, r = p.window
    a, b = np.abs(X - p.x) - w / 2 + r, np.abs(Y - p.y) - h / 2 + r
    return np.hypot(np.maximum(a, 0), np.maximum(b, 0)) + np.minimum(np.maximum(a, b), 0) - r


def name_print(panel):
    """(bare fields, print) of all names."""
    fields, ink = [], []
    for _, x, y, t, s in labels(panel):
        w, g = text_width(t, s) / 2 + 0.35, 0.0 if t in '\u2212+' else 0.3
        fields.append(box(x - w - g, y - s / 2 - g, x + w + g, y + s / 2 + g))
        ink.append(text(x, y, t, s))
    return fields, ink


def title(panel):
    """(bare fields, print) of the logo at the top left and the module name at the bottom right."""
    w, h, name = panel.w, panel.h, panel.full
    if panel.one_line_name and not (w < 12 and h > 60):
        raise ValueError(f'{name}: the one-line name is for 2HP panels of 3U')
    beside = w - screw_heads(panel)[1].bounds[2] - SCREW_HEAD / 2 - 0.2      # room beside a screw head
    if h < 60:                              # 1U: a little smaller, because the jacks sit closer
        s = min(3.1, 2.7 * (beside - 1.4) / text_width(name, 2.7, 600, 0.06))
        tw, y = text_width(name, s, 600, 0.06), h - 3.0
        return ([box(0.7, 0.7, 1.8 + logo_width('all', 5.3), 7.0), box(w - 1.9 - tw, y - s * 0.75, w, h)],
                [logo('all', 1.2, 1.2, 5.3), text(w - 1.4, y, name, s, 600, 0.06, 'end')])
    if w < 12:                              # 2HP: nothing is free beside a screw, so both stand inside the screws
        lh, short = 3.75, panel.name
        names = [text(w / 2, h - 9.95, 'tzdm-', 2.35, 700, 0.04), text(w / 2, h - 7.5, short, 2.35, 700, 0.04)]
        if panel.one_line_name:
            names = [text(w / 2, h - 7.35, short, min(2.35, 2.35 * (w - 1.3) / text_width(short, 2.35, 700, 0.04)), 700, 0.04)]
        return ([box(0, 6.2, w, 6.2 + lh + 0.9), box(0, h - 11.4, w, h - 5.9)],
                [logo('all', (w - logo_width('all', lh)) / 2, 6.6, lh), *names])
    if w < 18:                              # 3HP: one half of the logo in each free corner, the name above the lower screw
        lh = 5.7
        s = min(2.35, 1.75 * (w - 1.8) / text_width(name, 1.75, 600))
        return ([box(0.6, 0.8, 1.8 + logo_width('block', lh), 1.7 + lh), box(w - 7.2, h - 7.1, w - 0.6, h - 0.6), box(0.5, h - 9.75, w - 0.5, h - 7.25)],
                [logo('block', 1.2, 1.2, lh), logo('bird', w - 1.2 - logo_width('bird', lh), h - 6.8, lh), text(w / 2, h - 8.4, name, s, 600)])
    lh = min(6.2, (beside - 1.2) / logo_width('all', 1))
    s = min(3.1, 2.7 * (beside - 1.4) / text_width(name, 2.7, 600, 0.06))
    tw, y = text_width(name, s, 600, 0.06), h - 3.0
    return ([box(0.7, 0.8, 1.7 + logo_width('all', lh), 1.8 + lh), box(w - 1.9 - tw, y - s * 0.75, w, y + s * 0.75)],
            [logo('all', 1.2, 1.3, lh), text(w - 1.4, y, name, s, 600, 0.06, 'end')])


# --- the lines ------------------------------------------------------------------------------------------------

def _segment(X, Y, a, b):
    vx, vy = b[0] - a[0], b[1] - a[1]
    t = np.clip(((X - a[0]) * vx + (Y - a[1]) * vy) / (vx * vx + vy * vy), 0, 1)
    return np.hypot(X - a[0] - t * vx, Y - a[1] - t * vy)


def contour_lines(panel, fields):
    """Outlines of the parts and the signal path at even distances, thin at the top and heavy at the foot."""
    import contourpy
    X, Y = np.meshgrid(np.arange(0, panel.w + STEP, STEP), np.arange(0, panel.h + STEP, STEP))
    d = np.full_like(X, 99.0)
    for p in panel.parts:
        d = np.minimum(d, _to_window(X, Y, p) if p.window else np.hypot(X - p.x, Y - p.y) - BARE.get(p.kind, 4.2))
    for line in panel.signal:
        P = panel.points(line)
        for a, b in zip(P, P[1:]):
            d = np.minimum(d, _segment(X, Y, a, b))
    edge = 8 if panel.h > 60 else 4
    t = np.clip((Y - edge) / (panel.h - 2 * edge), 0, 1)
    width = LINE_TOP + (LINE_FOOT - LINE_TOP) * t ** 1.3
    k = np.maximum(np.round((d - FIRST) / PITCH), 0)
    ink = width / 2 - np.abs(d - FIRST - k * PITCH)
    # Bare metal behind names and logo and round the screw holes and slots
    for f in fields:
        x0, y0, x1, y1 = f.bounds
        ink = np.minimum(ink, np.maximum(np.maximum(x0 - X, X - x1), np.maximum(y0 - Y, Y - y1)))
    for x, y, length, height in screws(panel) + panel.holes:
        ink = np.minimum(ink, np.hypot(np.maximum(np.abs(X - x) - (length - height) / 2, 0), Y - y) - height / 2 - 0.45)
    # Rounded, so that the last bit of a processor's arithmetic cannot change a file
    ink = np.pad(np.round(ink, 6), 1, constant_values=-1.0)
    out = []
    for points, offsets in zip(*contourpy.contour_generator(z=ink, name='serial', fill_type='OuterOffset').filled(0.0, np.inf)):
        rings = [(points[a:b] - 1) * STEP for a, b in zip(offsets[:-1], offsets[1:])]
        area = [abs(np.dot(r[:-1, 0], r[1:, 1]) - np.dot(r[1:, 0], r[:-1, 1])) / 2 for r in rings]
        if len(rings[0]) < 5 or area[0] <= 0.25:
            continue                        # crumbs between two names or in a corner
        ring = [LineString(r).simplify(0.012).coords for r, a in zip(rings, area) if len(r) > 4 and a > 0.25]
        out.append(make_valid(Polygon(ring[0], ring[1:])))
    # Ends that run out thinner than a printable line, and what is left of a line after that
    art = unary_union(out).intersection(box(MARGIN, MARGIN, panel.w - MARGIN, panel.h - MARGIN))
    art = art.intersection(art.buffer(-0.45 * MIN_LINE).buffer(0.55 * MIN_LINE))
    return unary_union([p for p in polygons(art) if max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) > 2.5])


def clear_foot(panel, art, name):
    """Bare metal round the lower screw hole and up to the module name, so that no line touches either of them.

    name: the bare field behind the module name. Lines above that strip stay whole."""
    w, h = panel.w, panel.h
    x, y, length, height = screws(panel)[1]
    beside = w >= 18                        # the name stands beside the hole, on 2HP and 3HP above it
    x0, y0, _, y1 = name.bounds
    top = y - height / 2 - 0.45 if beside else y1 - 0.1
    strip = unary_union([box(-1, top, x0 + 0.2, h + 1), box(x0, y0, w + 1, h + 1)]) if beside else box(-1, top, w + 1, h + 1)
    pen = 0.42 * LINE_FOOT
    keep = []
    for line in polygons(art):
        cut_off = []
        for p in polygons(line.intersection(strip)):
            a, b, c, d = p.bounds
            # A line that only dips into the strip from above is not cut
            if not (beside and c < x0 + 0.3 and b < top + 0.05 and d < top + 1.0 and line.bounds[1] < top - 0.5):
                cut_off.append(p)
        if not cut_off:
            keep.append(line)
            continue
        rest = line.difference(unary_union(cut_off).buffer(0.02))
        if h > 60:                          # no thin wedges at the cut
            near = unary_union(cut_off).buffer(3.2)
            rest = unary_union([rest.difference(near), rest.intersection(rest.buffer(-pen).buffer(1.15 * pen)).intersection(near)]).buffer(0.004)
        keep += [p for p in polygons(rest) if max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) > 4.5]
    if beside and h > 60:                   # short pieces that are left alone above the strip
        keep = [p for p in keep if p.bounds[1] <= top - 3 or p.bounds[2] - p.bounds[0] >= 6]
    if panel.foot_line:
        # The longest of the removed lines comes back with round ends, 2 mm from the hole and 1.6 mm from the name
        room = box(x + length / 2 + 2.0, top - 1.5, x0 - 1.1, h - MARGIN)
        pen = 0.40 * LINE_FOOT
        back = [p for p in polygons(art.intersection(room).buffer(-pen).buffer(1.12 * pen)) if p.bounds[3] > top]
        if not beside or not back:
            raise ValueError(f'{panel.full}: no line to bring back at the foot')
        keep.append(max(back, key=lambda p: p.bounds[2] - p.bounds[0]))
    return unary_union(keep)


def polygons(shape) -> list:
    if shape.geom_type == 'Polygon':
        return [] if shape.is_empty else [shape]
    return [p for g in getattr(shape, 'geoms', ()) for p in polygons(g)]


@functools.cache
def _draw(key):
    panel = _PANELS[key]
    name_fields, names = name_print(panel)
    title_fields, titles = title(panel)
    art = clear_foot(panel, contour_lines(panel, name_fields + title_fields), title_fields[-1])     # the last field is that of the module name
    marks = [box(p.x - 0.4, p.y - top, p.x + 0.4, p.y - foot) for p in panel.parts if p.bipolar
             for top, foot in [{'knob': (7.6, 5.35), 'trimmer': (5.9, 4.1)}[p.kind]]]
    art = unary_union([art, *marks]).difference(unary_union(name_fields))
    art = unary_union([art, *names]).difference(unary_union(title_fields))
    art = unary_union([art, *titles]).intersection(box(MARGIN, MARGIN, panel.w - MARGIN, panel.h - MARGIN))
    pieces = [p for p in polygons(set_precision(art, 0.001)) if p.area > 0.01]
    return MultiPolygon(sorted(pieces, key=lambda p: tuple(round(v, 3) for v in p.bounds)))


_PANELS: dict = {}


def draw(panel: Panel) -> MultiPolygon:
    """The whole white print."""
    key = repr(panel)
    _PANELS[key] = panel
    return _draw(key)


def _opening(p):
    w, h, r = p.window
    return box(p.x - w / 2 + r, p.y - h / 2 + r, p.x + w / 2 - r, p.y + h / 2 - r).buffer(r, 16)


def cut(panel: Panel):
    """The metal: the outline without its holes."""
    holes = [_opening(p) if p.window else Point(p.x, p.y).buffer(p.bore / 2, 16) for p in panel.parts]
    for x, y, length, width in screws(panel) + panel.holes:
        k = (length - width) / 2
        holes.append((LineString([(x - k, y), (x + k, y)]) if k > 0 else Point(x, y)).buffer(width / 2, 16))
    return box(0, 0, panel.w, panel.h).difference(unary_union(holes))


# --- outputs --------------------------------------------------------------------------------------------------

def _path(shape):
    number = lambda v: f'{v:.3f}'.rstrip('0').rstrip('.')
    ring = lambda r: 'M' + ' '.join(f'{number(x)} {number(y)}' for x, y in list(r.coords)[:-1]) + 'z'
    return ''.join(ring(r) for p in polygons(shape) for r in (p.exterior, *p.interiors))


def svg(panel: Panel) -> str:
    """The panel at its real size: metal with its holes, and the print as outlines without fonts."""
    w, h = panel.w, panel.h
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">\n<title>{panel.full} panel</title>\n'
            f'<path id="metal" fill="{BLACK}" fill-rule="evenodd" d="{_path(cut(panel))}"/>\n'
            f'<path id="print" fill="{WHITE}" fill-rule="evenodd" d="{_path(draw(panel))}"/>\n</svg>\n')


def print_on(board, panel: Panel, origin=(100.0, 100.0)) -> None:
    """Add the print to a pcbnew board as filled polygons on F.Silkscreen."""
    import pcbnew
    point = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(round(origin[0] + x, 3)), pcbnew.FromMM(round(origin[1] + y, 3)))
    for p in draw(panel).geoms:
        chain = pcbnew.SHAPE_POLY_SET()
        for i, ring in enumerate((p.exterior, *p.interiors)):
            chain.NewOutline() if i == 0 else chain.NewHole()
            for x, y in list(ring.coords)[:-1]:
                q = point(x, y)
                chain.Append(q.x, q.y, 0, i - 1)
        chain.Fracture()
        shape = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_POLY)
        shape.SetLayer(pcbnew.F_SilkS)
        shape.SetPolyShape(chain)
        shape.SetFilled(True)
        shape.SetWidth(0)
        board.Add(shape)


def screws_on(board, panel: Panel, origin=(100.0, 100.0)) -> None:
    """Add the screw holes H1 (top right) and H2 (bottom left) to a pcbnew board."""
    for ref, hole in zip(('H1', 'H2'), screws(panel)):
        slot_on(board, ref, *hole, origin=origin)


def slot_on(board, ref: str, x: float, y: float, length: float, width: float, value: str = 'M3', origin=(100.0, 100.0)) -> None:
    """Add an unplated slot, or a round hole when both sizes are equal, to a pcbnew board, long side across the panel."""
    import pcbnew
    mm = pcbnew.FromMM
    fp = pcbnew.FOOTPRINT(board)
    fp.SetFPID(pcbnew.LIB_ID('panel', f'NPTH_{length:.2f}x{width:.2f}'))
    fp.SetReference(ref)
    fp.SetValue(value)
    fp.SetAttributes(pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES | pcbnew.FP_BOARD_ONLY)
    for item in (fp.Reference(), fp.Value()):
        item.SetVisible(False)
        item.SetLayer(pcbnew.F_Fab)
    pad = pcbnew.PAD(fp)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    pad.SetShape(pcbnew.PAD_SHAPE_OVAL if length > width else pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetDrillShape(pcbnew.PAD_DRILL_SHAPE_OBLONG if length > width else pcbnew.PAD_DRILL_SHAPE_CIRCLE)
    pad.SetSize(pcbnew.VECTOR2I(mm(length), mm(width)))
    pad.SetDrillSize(pcbnew.VECTOR2I(mm(length), mm(width)))
    pad.SetLayerSet(pcbnew.PAD.UnplatedHoleMask())
    fp.Add(pad)
    fp.SetPosition(pcbnew.VECTOR2I(mm(origin[0] + x), mm(origin[1] + y)))
    board.Add(fp)


def window_on(board, part: Part, origin=(100.0, 100.0)) -> None:
    """Add the outline of a window to Edge.Cuts of a pcbnew board."""
    import pcbnew
    point = lambda x, y: pcbnew.VECTOR2I(pcbnew.FromMM(round(origin[0] + part.x + x, 3)), pcbnew.FromMM(round(origin[1] + part.y + y, 3)))
    w, h, r = part.window
    a, b, k = w / 2, h / 2, r * (1 - math.sqrt(0.5))
    sides = [((r - a, -b), (a - r, -b)), ((a, r - b), (a, b - r)), ((a - r, b), (r - a, b)), ((-a, b - r), (-a, r - b))]
    corners = [((a - r, -b), (a - k, k - b), (a, r - b)), ((a, b - r), (a - k, b - k), (a - r, b)),
               ((r - a, b), (k - a, b - k), (-a, b - r)), ((-a, r - b), (k - a, k - b), (r - a, -b))]
    for points in [s for s in sides if math.dist(*s) > 1e-6] + corners:     # a slot with round ends has no short sides
        shape = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT if len(points) == 2 else pcbnew.SHAPE_T_ARC)
        if len(points) == 2:
            shape.SetStart(point(*points[0]))
            shape.SetEnd(point(*points[1]))
        else:
            shape.SetArcGeometry(*(point(*q) for q in points))
        shape.SetLayer(pcbnew.Edge_Cuts)
        shape.SetWidth(pcbnew.FromMM(0.05))
        board.Add(shape)


def meshes(panel: Panel, lift: float, thickness: float = THICKNESS, origin=(100.0, 100.0)) -> list:
    """Metal and print as trimesh meshes in the frame of KiCad's GLB: metres, X right, Y out of the panel front, Z = KiCad Y.

    lift: height of the panel's rear face."""
    import shapely
    import trimesh

    def flat(shape, y, up):
        points, faces, seen = [], [], {}
        for tri in shapely.constrained_delaunay_triangles(shape).geoms:
            ring = list(tri.exterior.coords)[:3]
            if (_signed(ring) > 0) == up:       # Z runs down the panel, so a ring that faces the viewer turns the other way
                ring.reverse()
            face = []
            for q in ring:
                if q not in seen:
                    seen[q] = len(points)
                    points.append((q[0], y, q[1]))
                face.append(seen[q])
            faces.append(face)
        return points, faces

    def build(parts, colour, metallic, rough):
        points, faces = [], []
        for p, f in parts:
            faces += [[i + len(points) for i in tri] for tri in f]
            points += p
        v = (np.array(points) + [origin[0], 0, origin[1]]) / 1000
        rgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        material = trimesh.visual.material.PBRMaterial(baseColorFactor=[round(255 * c) for c in linear] + [255], metallicFactor=metallic, roughnessFactor=rough)
        return trimesh.Trimesh(v, np.array(faces), process=False, visual=trimesh.visual.TextureVisuals(material=material))

    metal = set_precision(cut(panel), 0.001)
    walls = []
    for i, ring in enumerate((metal.exterior, *metal.interiors)):
        P = list(ring.coords)
        left = (_signed(P[:-1]) > 0) == (i == 0)     # the metal is at the left of the ring
        for a, b in zip(P, P[1:]):
            q = [(a[0], lift, a[1]), (b[0], lift, b[1]), (b[0], lift + thickness, b[1]), (a[0], lift + thickness, a[1])]
            walls.append((q, [(0, 2, 1), (0, 3, 2)] if left else [(0, 1, 2), (0, 2, 3)]))
    top = lift + thickness
    return [build([flat(metal, lift, False), flat(metal, top, True), *walls], BLACK, 0.35, 0.5),
            build([flat(p, top + 0.02, True) for q in draw(panel).geoms for p in polygons(q.simplify(0.02))], WHITE, 0.0, 0.9)]


# --- checks ---------------------------------------------------------------------------------------------------

def check(panel: Panel) -> list[str]:
    """Names, logo, screw holes and lines against holes, hardware, screws, each other and the edges. Empty when everything fits."""
    out, size = [], lambda p: HARDWARE.get(p.kind, p.bore / 2 if p.kind == 'lamp' else 4.0)
    boxes = [(f'{p.ref} {t}', text(x, y, t, s).bounds) for p, x, y, t, s in labels(panel)]
    boxes += [('title', b.bounds) for b in title(panel)[1]]
    heads = screw_heads(panel)              # a screw stands anywhere along its slot
    gap = lambda b, q, r: math.hypot(max(b[0] - q[0], 0, q[0] - b[2]), max(b[1] - q[1], 0, q[1] - b[3])) - r
    windows, round_parts = ([p for p in panel.parts if bool(p.window) == k] for k in (True, False))
    openings = {p.ref: _opening(p) for p in windows}
    for n, b in boxes:
        out += [f'{n}: {box(*b).distance(o):.2f} mm to {ref}' for ref, o in openings.items() if box(*b).distance(o) < 0.3]
        for p in round_parts:
            if gap(b, (p.x, p.y), size(p)) < 0.15:
                out.append(f'{n}: {gap(b, (p.x, p.y), size(p)):.2f} mm to {p.ref}')
        if any(box(*b).distance(q) - SCREW_HEAD / 2 < 0.1 for q in heads):
            out.append(f'{n}: under a screw head')
        if min(b[0], b[1], panel.w - b[2], panel.h - b[3]) < MARGIN - 1e-6:
            out.append(f'{n}: at the edge')
    for (n, a), (k, b) in itertools.combinations(boxes, 2):
        if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
            out.append(f'{n} on {k}')
    for q in heads:
        out += [f'screw head at {p.ref}' for p in round_parts if q.distance(Point(p.x, p.y)) < SCREW_HEAD / 2 + size(p)]
    covers = [('a screw head', q, SCREW_HEAD / 2) for q in heads] + [(p.ref, Point(p.x, p.y), size(p)) for p in round_parts]
    for ref, o in openings.items():
        out += [f'{ref}: under {n}' for n, q, r in covers if o.distance(q) < r]
        out += [f'{ref}: meets {k}' for k, other in openings.items() if k < ref and o.distance(other) < WINDOW_WEB]
        if o.difference(box(WINDOW_WEB, WINDOW_WEB, panel.w - WINDOW_WEB, panel.h - WINDOW_WEB)).area > 1e-9:
            out.append(f'{ref}: at the edge')
    art, metal = draw(panel), cut(panel)
    if lost := art.difference(metal.buffer(-0.2)).area:
        out.append(f'{lost:.2f} mm2 of print within 0.2 mm of a hole or edge')
    out += [f'print thinner than {THINNEST} mm at {p.centroid.x:.1f}, {p.centroid.y:.1f}' for p in thin(art)]
    return out


def strip_play(panel: Panel, screw: float = 3.0) -> float:
    """Play left sideways at each of the two screws on a threaded strip, whose holes stand every 5.08 mm. Negative: the holes are that much too short."""
    (x1, _, length, _), (x2, *_) = screws(panel)
    apart = x1 - x2
    return (length - screw - abs(apart - HP * round(apart / HP))) / 2


def nut_colours(panel: Panel) -> dict[str, tuple[int, int, int]]:
    """Dress nuts: black at inputs and linked jacks, red at outputs. {reference: RGB} for the 3D model."""
    return {p.ref: (190, 34, 44) if p.kind == 'out' else (34, 35, 39) for p in panel.parts if p.kind in JACKS}
