"""Review exports with stable bytes, for the board and the panel (KiCad's python + kicad-cli)."""
from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path
import re
import shutil
import sys

import pcbnew

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_geometry as G  # noqa: E402
import spec  # noqa: E402
from board_tools import kicad  # noqa: E402

GERBER_LAYERS = 'F.Cu,B.Cu,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,F.Paste,B.Paste,Edge.Cuts'


def natural(ref: str):
    return re.match(r'\D*', ref)[0], int(re.search(r'\d+', ref)[0])


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def gerbers(pcb: Path, out: Path) -> list[str]:
    """Gerber and Excellon files for review only."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    kicad('pcb', 'export', 'gerbers', '--no-x2', '--subtract-soldermask', '-l', GERBER_LAYERS, '-o', out, pcb)
    kicad('pcb', 'export', 'drill', '--excellon-separate-th', '--excellon-units', 'mm', '-o', f'{out}/', pcb)
    for f in sorted(out.iterdir()):
        t = re.sub(r'^.*TF\.CreationDate.*\n', '', f.read_text(), flags=re.M)
        t = re.sub(r'^(; DRILL file .*?) date \S+', r'\1', t, flags=re.M)
        t = re.sub(r'^(G04 Created by KiCad.*?) date [^*]*', r'\1', t, flags=re.M)
        t = re.sub(r'"CreationDate": "[^"]*"', '"CreationDate": ""', t)
        f.write_text(t)
    return sorted(f.name for f in out.iterdir())


def layer_svg(pcb: Path, out: Path, layers: str, mirror: bool = False) -> None:
    kicad('pcb', 'export', 'svg', '--black-and-white', '--mode-single', '--page-size-mode', '2', '--exclude-drawing-sheet',
          '--drill-shape-opt', '2', '-l', layers, *(['--mirror'] if mirror else []), '-o', out, pcb)
    out.write_text(re.sub(r' date [0-9T:-]+ ', ' ', out.read_text()))


def render(pcb: Path, out: Path, side: str, width: int, height: int) -> None:
    """KiCad 3D render. Not byte-stable: look at it, do not compare it."""
    kicad('pcb', 'render', '--side', side, '--quality', 'basic', '--background', 'opaque', '-w', width, '-h', height, '-o', out, pcb)


def parts(pcb: Path) -> dict[str, dict]:
    """Placed parts from the board file, checked against the library pads and the placement transform."""
    out = {}
    for fp in pcbnew.LoadBoard(str(pcb)).GetFootprints():
        x, y, rot = fp.GetPosition().x / 1e6, fp.GetPosition().y / 1e6, fp.GetOrientationDegrees()
        name, rear, nets = fp.GetFPID().GetLibItemName().wx_str(), fp.IsFlipped(), {}
        if rear == (name in spec.FRONT):
            raise SystemExit(f'{pcb.name}: {fp.GetReference()} is on the wrong side')
        lib = G.pads(name)
        for pad in fp.Pads():
            want = G.place(('circle', *lib[pad.GetNumber()]['at'], 0), x, y, rot, rear)
            have = (pad.GetPosition().x / 1e6, pad.GetPosition().y / 1e6)
            if max(abs(have[0] - want[1]), abs(have[1] - want[2])) > 1e-3:
                raise SystemExit(f'{pcb.name}: {fp.GetReference()} pad {pad.GetNumber()} is at {have}, transform gives {want[1:3]}')
            nets[pad.GetNumber()] = pad.GetNetname()
        ref = fp.GetReference()
        out[ref] = dict(ref=ref, x=x, y=y, rot=rot, rear=rear, footprint=name, value=fp.GetValue(), nets=nets,
                        **{k.lower(): fp.GetFieldText(k) for k in ('MPN', 'Manufacturer', 'LCSC')})
    return dict(sorted(out.items(), key=lambda kv: natural(kv[0])))


def bom(pcb: Path, out: Path) -> None:
    lines: dict[str, list[dict]] = {}
    for part in parts(pcb).values():
        lines.setdefault(part['mpn'], []).append(part)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator='\n')
    writer.writerow(['Designator', 'Quantity', 'Value', 'Manufacturer', 'MPN', 'Footprint', 'LCSC'])
    for mpn, group in lines.items():
        p = group[0]
        writer.writerow([','.join(q['ref'] for q in group), len(group), p['value'], p['manufacturer'], mpn, p['footprint'], p['lcsc']])
    out.write_text(buffer.getvalue())


def centroid(fp) -> tuple[float, float]:
    """Middle of the plated pads of a through-hole part, whose footprint origin is pin 1 or the shaft. A surface-mount part has its origin there."""
    at = [(p.GetPosition().x / 1e6, p.GetPosition().y / 1e6) for p in fp.Pads() if p.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH]
    if not fp.GetAttributes() & pcbnew.FP_THROUGH_HOLE:
        return fp.GetPosition().x / 1e6, fp.GetPosition().y / 1e6
    return tuple((min(axis) + max(axis)) / 2 for axis in zip(*at))


def soldered(pcb: Path) -> dict:
    """Footprints of all parts that are soldered, front and rear, by reference. Holes and bare pads have no MPN."""
    found = {fp.GetReference(): fp for fp in pcbnew.LoadBoard(str(pcb)).GetFootprints() if fp.HasField('MPN') and fp.GetFieldText('MPN')}
    return dict(sorted(found.items(), key=lambda kv: natural(kv[0])))


def placement(pcb: Path, out: Path) -> None:
    """Placement file of every soldered part, in JLCPCB's column format: it asks for the centroid of surface-mount and through-hole parts,
    https://jlcpcb.com/help/article/pick-place-file-for-pcb-assembly. Y points up, as in KiCad's own export.

    Rotations are KiCad's. The assembly house has to confirm them against its own part library."""
    rows = []
    for ref, fp in soldered(pcb).items():
        x, y = centroid(fp)
        rows.append(f'{ref},{x:.4f}mm,{-y:.4f}mm,{"Bottom" if fp.IsFlipped() else "Top"},{fp.GetOrientationDegrees() % 360:g}')
    out.write_text('\n'.join(['Designator,Mid X,Mid Y,Layer,Rotation', *rows]) + '\n')


def placement_faults(pcb: Path, bom_file: Path, text: str) -> list[str]:
    """Differences between a placement file, the parts list and the board."""
    listed = [ref for row in csv.DictReader(bom_file.open()) for ref in row['Designator'].split(',')]
    rows, board, faults = list(csv.DictReader(io.StringIO(text))), soldered(pcb), []
    if sorted(r['Designator'] for r in rows) != sorted(listed):
        faults.append(f'parts differ from the parts list: {sorted(set(listed) ^ {r["Designator"] for r in rows})}')
    for row in rows:
        fp = board.get(row['Designator'])
        if fp is None:
            faults.append(f'{row["Designator"]} is not on the board')
            continue
        x, y = float(row['Mid X'].removesuffix('mm')), -float(row['Mid Y'].removesuffix('mm'))
        pads = [p.GetPosition() for p in fp.Pads()]
        xs, ys = [p.x / 1e6 for p in pads], [p.y / 1e6 for p in pads]
        if not (min(xs) - 1e-3 <= x <= max(xs) + 1e-3 and min(ys) - 1e-3 <= y <= max(ys) + 1e-3):
            faults.append(f'{row["Designator"]} is not between its pads')
        if (row['Layer'] == 'Bottom') != fp.IsFlipped():
            faults.append(f'{row["Designator"]} is on the other side')
        if abs((float(row['Rotation']) - fp.GetOrientationDegrees() + 180) % 360 - 180) > 1e-3:
            faults.append(f'{row["Designator"]} is turned')
    return faults


def check_placement(pcb: Path, bom_file: Path, placement_file: Path) -> None:
    """Stop when the placement file does not hold every part of the parts list at its place, or when a planted fault stays unseen."""
    text = placement_file.read_text()
    if faults := placement_faults(pcb, bom_file, text):
        raise SystemExit(f'FAIL {placement_file.name}: ' + '; '.join(faults))
    head, first, *rest = text.splitlines()
    ref, x, y, layer, turn = first.split(',')
    planted = {'a missing part': None, 'the wrong side': (ref, x, y, {'Top': 'Bottom', 'Bottom': 'Top'}[layer], turn),
               'a turned part': (ref, x, y, layer, f'{(float(turn) + 90) % 360:g}'), 'a moved part': (ref, f'{float(x[:-2]) + 30:.4f}mm', y, layer, turn)}
    for name, row in planted.items():
        if not placement_faults(pcb, bom_file, '\n'.join([head, *([','.join(row)] if row else []), *rest])):
            raise SystemExit(f'FAIL {placement_file.name}: {name} was not reported')


def assembly_drawing(pcb: Path, out: Path, title: str, scale: float = 8.0) -> None:
    """SVG with the front view and the mirrored rear view: outline, bodies, pads and references."""
    placed = parts(pcb)
    bb = pcbnew.LoadBoard(str(pcb)).GetBoardEdgesBoundingBox()
    half = 0.025  # the bounding box includes half the 0.05 outline stroke
    x0, y0 = bb.GetLeft() / 1e6 + half, bb.GetTop() / 1e6 + half
    x1, y1 = bb.GetRight() / 1e6 - half, bb.GetBottom() / 1e6 - half
    w, h, gap, top = x1 - x0, y1 - y0, 14.0, 12.0
    n = lambda v: f'{v:.3f}'.rstrip('0').rstrip('.')
    items = []
    for rear, label, ox in ((False, 'Front (jack side)', 6.0), (True, 'Rear (parts side)', 6.0 + w + gap)):
        px = lambda x: ox + (x1 - x if rear else x - x0)
        py = lambda y: top + y - y0

        def draw(shape, style):
            if shape[0] == 'circle':
                return f'<circle cx="{n(px(shape[1]))}" cy="{n(py(shape[2]))}" r="{n(shape[3] / 2)}" class="{style}"/>'
            _, ax, ay, bx, by = shape
            return (f'<rect x="{n(min(px(ax), px(bx)))}" y="{n(py(ay))}" width="{n(bx - ax)}" height="{n(by - ay)}" class="{style}"/>')
        items += [f'<text x="{n(ox)}" y="{n(top - 2)}">{label}</text>',
                  f'<rect x="{n(ox)}" y="{n(top)}" width="{n(w)}" height="{n(h)}" class="edge"/>']
        notes = []
        for ref, p in placed.items():
            through = p['footprint'] in spec.THROUGH_HOLE
            where = (p['x'], p['y'], p['rot'], p['rear'])
            here = p['rear'] == rear
            if not (here or through):
                continue
            body = G.features(p['footprint'])[0]['shape'] if p['footprint'] in G.KIND else G.courtyard(p['footprint'])
            outline = G.place(body, *where)
            items.append(draw(outline, 'body' if here else 'hidden'))
            if p['footprint'] in (spec.JACK_FP, spec.POT_FP) and not rear:
                items.append(draw(('circle', p['x'], p['y'], 6.0), 'body'))
            for name in G.pads(p['footprint']):
                shape = G.place(G.pad_shape(name, p['footprint']), *where)
                # Pin 1 and cathodes are filled; so is the tip of a jack.
                items.append(draw(shape, 'pad mark' if name in ('1', 'T') and p['footprint'][:2] not in ('R_', 'C_') else 'pad'))
            if outline[0] == 'circle':
                _, cx, cy, d = outline
                outline = ('rect', cx - d / 2, cy - d / 2, cx + d / 2, cy + d / 2)
            cx, cy = (outline[1] + outline[3]) / 2, (outline[2] + outline[4]) / 2
            if here:
                small = min(outline[3] - outline[1], outline[4] - outline[2]) < 4
                turn = small and outline[4] - outline[2] > outline[3] - outline[1]
                notes.append(f'<text x="{n(px(cx))}" y="{n(py(cy) + (0.35 if small else 0.7))}" class="ref{" small" if small else ""}"'
                             + (f' transform="rotate(-90 {n(px(cx))} {n(py(cy))})"' if turn else '') + f'>{ref}</text>')
        items += notes
    page_w, page_h = max(2 * w + gap + 12, 62), h + top + 18
    foot = [title, 'Filled pads: jack tip, pin 1, diode and lamp cathode.',
            '1. JLCPCB solders all parts. Every front part lies flat on the board.',
            '2. Clear rod over the lamp D3, pocket down.',
            '3. Panel, washers and nuts.']
    items += [f'<text x="6" y="{n(top + h + 4 + 2.1 * i)}" class="note">{t}</text>' for i, t in enumerate(foot)]
    out.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{n(page_w * scale)}" height="{n(page_h * scale)}" viewBox="0 0 {n(page_w)} {n(page_h)}">\n'
        '<style>text{font:1.8px sans-serif;fill:#111}.note{font-size:1.4px}.ref{font-size:2px;font-weight:bold;text-anchor:middle;'
        'paint-order:stroke;stroke:#fff;stroke-width:.35}.small{font-size:1px;stroke-width:.25}'
        'rect,circle{fill:none;stroke:#111;stroke-width:.1}'
        '.edge{stroke-width:.25}.hidden{stroke-dasharray:.6 .4;stroke:#777}.pad{fill:#fff}.mark{fill:#111}</style>\n'
        '<rect width="100%" height="100%" style="fill:#fff;stroke:none"/>\n' + '\n'.join(items) + '\n</svg>\n')
