"""pcbnew building blocks of the board and the panel (KiCad's python only).

Coordinates are front-view panel millimetres, X right, Y down. Files are written shifted by ORIGIN so that the
board, the panel and the assembly model share one frame.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET

import pcbnew

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
LIBRARY = ROOT / f'hardware/shared/lib/{spec.LIB}.pretty'
NS = uuid.UUID('7d4e48eb-0068-4d3e-ab4a-8645fce36e33')
ORIGIN = (100.0, 100.0)
# Keep one plugin alive: pcbnew.FootprintLoad drops its plugin between calls.
_IO = pcbnew.PCB_IO_KICAD_SEXPR()

# JLCPCB two-layer capabilities as used by tzdm-ao (capabilities page fetched 2026-12-17); project minima at or above them.
RULES = '''(version 1)
(rule "track width" (constraint track_width (min 0.20mm)))
(rule "clearance" (constraint clearance (min 0.15mm)))
(rule "via size" (constraint via_diameter (min 0.5mm)))
(rule "via hole" (condition "A.Type == 'Via'") (constraint hole_size (min 0.3mm)))
(rule "pth annular" (condition "A.Type == 'Pad' && A.Pad_Type == 'Through-hole'") (constraint annular_width (min 0.20mm)))
(rule "hole to hole" (constraint hole_to_hole (min 0.45mm)))
(rule "pth to copper" (condition "A.Pad_Type == 'Through-hole' || B.Pad_Type == 'Through-hole'") (constraint hole_clearance (min 0.28mm)))
(rule "copper to edge" (constraint edge_clearance (min 0.30mm)))
(rule "silk clearance" (layer "?.Silkscreen") (constraint silk_clearance (min 0.15mm)))
(rule "silk text" (layer "?.Silkscreen") (constraint text_height (min 1.0mm)) (constraint text_thickness (min 0.15mm)))
'''
# The jacks sit closer than their courtyards on purpose. A variant that uses this must check body, pad and terminal
# clearances itself (model_geometry.py).
INTERLOCKED_JACKS = ('(rule "jack courtyards: replaced by the body and terminal clearance check"'
                     ' (condition "A.Reference == \'J*\' || B.Reference == \'J*\'") (constraint courtyard_clearance) (severity ignore))\n')


def mm(v: float) -> int:
    return pcbnew.FromMM(float(v))


def at(x: float, y: float):
    return pcbnew.VECTOR2I(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))


def kicad(*args) -> str:
    r = subprocess.run(['kicad-cli', *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'kicad-cli {" ".join(map(str, args))} failed: {r.stdout}{r.stderr}')
    return r.stdout


def new_board(thickness: float, title: str, revision: str):
    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    board.GetDesignSettings().SetBoardThickness(mm(thickness))
    block = board.GetTitleBlock()
    block.SetTitle(title)
    block.SetRevision(revision)
    block.SetComment(0, 'Draft for review. Physical hold.')
    return board


def _schematic(variant: str):
    """Component links and nets from KiCad's netlist, so that DRC schematic parity holds."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / 'net.xml'
        kicad('sch', 'export', 'netlist', '--format', 'kicadxml', '-o', out,
              ROOT / 'hardware' / variant / 'cad' / f'{variant}.kicad_sch')
        root = ET.parse(out).getroot()
    comps = {}
    for c in root.iter('comp'):
        sheet = c.find('sheetpath')
        fields = {f.get('name'): f.text or '' for f in c.iter('field')}
        comps[c.get('ref')] = dict(value=c.findtext('value'), sheet=sheet.get('names'),
                                   file=next(p.get('value') for p in c.iter('property') if p.get('name') == 'Sheetfile'),
                                   footprint=c.findtext('footprint').split(':')[1],
                                   path=sheet.get('tstamps') + c.findtext('tstamps').split()[0],
                                   fields={k: fields.get(k, '') for k in ('MPN', 'Manufacturer', 'LCSC', 'Role')})
    nets = {(n.get('ref'), n.get('pin')): net.get('name') for net in root.iter('net') for n in net.iter('node')}
    return comps, nets


def place_parts(board, variant: str, positions: dict[str, tuple[float, float, float]]) -> None:
    """positions: {ref: (x, y, KiCad rotation)}; every part of the variant must be given.

    Panel parts (spec.FRONT) go on the front. Everything else goes on the rear: seen from the front, its local y is mirrored before it
    turns, exactly as KiCad stores it (model_geometry.xform)."""
    comps, nets = _schematic(variant)
    if set(comps) != set(positions):
        raise SystemExit(f'{variant}: placed {sorted(positions)}, schematic has {sorted(comps)}')
    items = {}
    for name in sorted(set(nets.values())):
        items[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(items[name])
    for ref, (x, y, rot) in sorted(positions.items()):
        c = comps[ref]
        fp = _IO.FootprintLoad(str(LIBRARY), c['footprint'])
        fp.SetFPID(pcbnew.LIB_ID(spec.LIB, c['footprint']))
        fp.SetReference(ref)
        fp.SetValue(c['value'])
        fp.SetPath(pcbnew.KIID_PATH(c['path']))
        fp.SetSheetname(c['sheet'])
        fp.SetSheetfile(c['file'])
        board.Add(fp)
        fp.SetPosition(at(x, y))
        if c['footprint'] not in spec.FRONT:
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM)
        fp.SetOrientationDegrees(rot)
        for pad in fp.Pads():
            pad.SetNet(items[nets[ref, pad.GetNumber()]])
        for k, v in c['fields'].items():
            fp.SetField(k, v)
            fp.GetField(k).SetVisible(False)
        fp.Reference().SetVisible(False)


def _shape(board, kind, layer, width):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(kind)
    s.SetLayer(layer)
    s.SetWidth(mm(width))
    board.Add(s)
    return s


def line(board, layer, a, b, width=0.15):
    s = _shape(board, pcbnew.SHAPE_T_SEGMENT, layer, width)
    s.SetStart(at(*a))
    s.SetEnd(at(*b))


def circle(board, layer, centre, diameter, width=0.15):
    s = _shape(board, pcbnew.SHAPE_T_CIRCLE, layer, width)
    s.SetCenter(at(*centre))
    s.SetEnd(at(centre[0] + diameter / 2, centre[1]))


def outline(board, x0, y0, x1, y1):
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        line(board, pcbnew.Edge_Cuts, a, b, 0.05)


def track(board, net: str, points, layer=pcbnew.B_Cu, width=0.25):
    for a, b in zip(points, points[1:]):
        t = pcbnew.PCB_TRACK(board)
        t.SetLayer(layer)
        t.SetWidth(mm(width))
        t.SetStart(at(*a))
        t.SetEnd(at(*b))
        t.SetNet(board.FindNet(net))
        board.Add(t)


def via(board, net: str, x: float, y: float, diameter: float = 0.6, drill: float = 0.3) -> None:
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(at(x, y))
    v.SetWidth(mm(diameter))
    v.SetDrill(mm(drill))
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetNet(board.FindNet(net))
    board.Add(v)


def gnd_pour(board, x0, y0, x1, y1, clearance=0.25, thermal_gap=0.3, spoke=0.5):
    """GND on both layers inside the given rectangle, with thermal reliefs for hand soldering."""
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        z = pcbnew.ZONE(board)
        z.SetLayer(layer)
        z.SetNet(board.FindNet(spec.GND))
        z.SetZoneName(f'GND {board.GetLayerName(layer)}')
        z.SetLocalClearance(mm(clearance))
        z.SetMinThickness(mm(0.25))
        z.SetThermalReliefGap(mm(thermal_gap))
        z.SetThermalReliefSpokeWidth(mm(spoke))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.AddPolygon(pcbnew.VECTOR_VECTOR2I([at(x0, y0), at(x1, y0), at(x1, y1), at(x0, y1)]))
        board.Add(z)


def text(board, value, x, y, layer=pcbnew.B_SilkS, size=1.0, thickness=0.15, angle=0):
    """Rear layers are mirrored, so the text reads normally from the back."""
    t = pcbnew.PCB_TEXT(board)
    t.SetText(value)
    t.SetLayer(layer)
    t.SetPosition(at(x, y))
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(thickness))
    t.SetTextAngleDegrees(angle)
    t.SetMirrored(layer in (pcbnew.B_SilkS, pcbnew.B_Fab, pcbnew.B_Cu))
    board.Add(t)


def npth(board, ref, x, y, diameter, value):
    """Unplated panel hole."""
    fp = pcbnew.FOOTPRINT(board)
    fp.SetFPID(pcbnew.LIB_ID('panel', f'NPTH_D{diameter:.2f}'))
    fp.SetReference(ref)
    fp.SetValue(value)
    for item in (fp.Reference(), fp.Value()):
        item.SetVisible(False)
        item.SetLayer(pcbnew.F_Fab)
    fp.SetAttributes(pcbnew.FP_EXCLUDE_FROM_POS_FILES | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_BOARD_ONLY)
    pad = pcbnew.PAD(fp)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetSize(pcbnew.VECTOR2I(mm(diameter), mm(diameter)))
    pad.SetDrillSize(pcbnew.VECTOR2I(mm(diameter), mm(diameter)))
    pad.SetLayerSet(pad.UnplatedHoleMask())
    fp.Add(pad)
    board.Add(fp)
    fp.SetPosition(at(x, y))


def save(board, path: Path, extra_rules: str | None = '') -> None:
    """Fill zones and write path with stable bytes. extra_rules None writes no rules file (panels)."""
    # KiCad orders items by UUID when saving, so every item needs a stable one before the save.
    n = 0
    for item in [*board.GetDrawings(), *board.GetTracks(), *board.Zones(), *board.GetFootprints()]:
        n += 1
        item.SetUuid(pcbnew.KIID(str(uuid.uuid5(NS, f'{path.name}:{n}'))))
    board.BuildConnectivity()  # without it the filler finds no ground items and removes the whole pour as islands
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    project = path.with_suffix('.kicad_pro')
    keep = project.read_bytes() if project.exists() else None  # SaveBoard rewrites the generated project file
    pcbnew.SaveBoard(str(path), board)
    if keep is None:
        project.unlink(missing_ok=True)
    else:
        project.write_bytes(keep)
    count = iter(range(1, 1_000_000))
    path.write_text(re.sub(r'\(uuid "[0-9a-f-]{36}"\)', lambda m: f'(uuid "{uuid.uuid5(NS, f"{path.name}:file:{next(count)}")}")',
                           path.read_text()))
    if extra_rules is not None:
        path.with_suffix('.kicad_dru').write_text(RULES + extra_rules)


def panel_project(path: Path) -> None:
    """Project file for a panel: its holes are generated footprints without a library."""
    pro = {'board': {'design_settings': {'meta': {'version': 2}, 'rule_severities': {
        'lib_footprint_issues': 'ignore', 'lib_footprint_mismatch': 'ignore'}}}, 'meta': {'filename': path.name, 'version': 3}}
    path.write_text(json.dumps(pro, indent=2) + '\n')


def drc(path: Path, parity: bool = True) -> list[str]:
    """Every DRC, unconnected-item and schematic-parity finding. An empty list is a pass."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / 'drc.json'
        kicad('pcb', 'drc', '--severity-all', '--format', 'json', *(['--schematic-parity'] if parity else []), '-o', out, path)
        report = json.loads(out.read_text())
    return [f'{kind}: {v["type"]}: {v["description"]} ' + '; '.join(i['description'] for i in v['items'])
            for kind in ('violations', 'unconnected_items', 'schematic_parity') for v in report.get(kind, [])]


def pad_nets(path: Path) -> dict[str, set]:
    """{net name: {(ref, pad)}} of a board file, in the shape verify.check_nets() takes."""
    out: dict[str, set] = {}
    for fp in pcbnew.LoadBoard(str(path)).GetFootprints():
        for pad in fp.Pads():
            if pad.GetNumber():
                out.setdefault(pad.GetNetname(), set()).add((fp.GetReference(), pad.GetNumber()))
    return out
