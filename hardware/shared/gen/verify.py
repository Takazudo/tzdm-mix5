#!/usr/bin/env python3
"""Schematic gate, from KiCad's own ERC and netlist exports.

    python3 verify.py [--mutate]

check_nets() traces the circuit from the jacks and the header with the data sheet pin numbers below, without reading
the nets of the specification: it also runs on the board's pad nets. The netlist is then compared with the specification,
and every part with the component inventory. --mutate breaks a copy once per rule and requires the matching finding.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402

REPO = HERE.parents[2]
KICAD = '10.0.9'
INVENTORY = REPO / '.claude/skills/component-spec-audit/references/inventory.json'

# Data sheet pins. OPA4197 PW package (TI SBOS737): out, in-, in+ per section; V+ 4, V- 11.
OPA = {'A': ('1', '2', '3'), 'B': ('7', '6', '5'), 'C': ('8', '9', '10'), 'D': ('14', '13', '12')}
OPA_VP, OPA_VM = '4', '11'
LM393 = (('1', '2', '3'), ('7', '6', '5'))         # TI SLCS005, PW package: out, in-, in+ per half; VCC 8, GND 4
LM_VP, LM_VM = '8', '4'
CCW, WIPER, CW, MOUNTS = '1', '2', '3', ('4', '5')  # Bourns PTV09 data sheet: 1 is the counter-clockwise end, seen from the shaft
CATHODE, ANODE = '1', '2'                          # D_SMA and the lamp footprint: pad 1 is the cathode
HEADER = {'-12': ('1', '2'), 'gnd': ('3', '4', '5', '6', '7', '8'), '+12': ('9', '10')}  # Doepfer A-100 10-pin bus
KINDS = {line[4]: kind for kind, line in spec.LINES.items()}
FIELDS = ('MPN', 'Manufacturer', 'LCSC')


def kicad(*args) -> str:
    r = subprocess.run(['kicad-cli', *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'kicad-cli {" ".join(map(str, args))} failed: {r.stdout}{r.stderr}')
    return r.stdout.strip()


def read_netlist(path: Path):
    """({net name: set of (ref, pin)}, {ref: (MPN, manufacturer, LCSC code, footprint)})."""
    root = ET.parse(path).getroot()
    nets = {n.get('name'): {(x.get('ref'), x.get('pin')) for x in n.iter('node')} for n in root.iter('net')}
    parts = {c.get('ref'): (*(c.findtext(f'fields/field[@name="{f}"]') or '' for f in FIELDS), c.findtext('footprint').split(':')[-1])
             for c in root.iter('comp')}
    return nets, parts


class Trace:
    """Follows nets through parts, and collects findings instead of stopping."""

    def __init__(self, nets, kinds):
        self.nets, self.kinds, self.errors = nets, kinds, []
        self.at = {node: name for name, nodes in nets.items() for node in nodes}

    def need(self, ok, message):
        if not ok:
            self.errors.append(message)
        return ok

    def on(self, net, kind):
        """Pins of one kind of part on a net."""
        return sorted(n for n in self.nets.get(net, ()) if self.kinds.get(n[0]) == kind)

    def through(self, net, kind, label):
        """(reference, net on the other side) of the only two-pin part of this kind on a net."""
        found = self.on(net, kind)
        if not self.need(len(found) == 1, f'{label}: expected one {kind} on {net}, found {[r for r, _ in found]}'):
            return None, None
        ref, pin = found[0]
        return ref, self.at.get((ref, '2' if pin == '1' else '1'))

    def between(self, a, b, kind, label):
        """The only two-pin part of this kind on net a, which must end on net b."""
        ref, end = self.through(a, kind, label)
        self.need(ref is None or end == b, f'{label}: the {kind} on {a} ends on {end}, not {b}')
        return ref

    def members(self, net, want, label):
        self.need(self.nets.get(net, set()) == set(want),
                  f'{label}: {net} holds {sorted(self.nets.get(net, set()) ^ set(want), key=str)} more or less than expected')


def check_nets(variant: str, nets: dict[str, set], kinds: dict[str, str] | None = None) -> list[str]:
    """Findings of the circuit rules on {net name: {(ref, pin)}}, from a schematic or from board pads."""
    kinds = kinds or {ref: KINDS[p['MPN']] for ref, p in spec.placed(variant).items()}
    t = Trace(nets, kinds)
    gnd, vcc, vee = spec.GND, spec.VCC, spec.VEE
    header = [r for r, k in kinds.items() if k == 'header']
    t.need(len(header) == 1, f'expected one header, found {header}')
    rail = {name: {t.at.get((header[0], p)) for p in pins} for name, pins in HEADER.items()}
    t.need(rail['gnd'] == {gnd}, f'header ground pins are on {rail["gnd"]}')
    for name, supply, first, second in (('+12', vcc, ANODE, CATHODE), ('-12', vee, CATHODE, ANODE)):
        if not t.need(len(rail[name]) == 1, f'header {name} V pins are on {rail[name]}'):
            continue
        raw = next(iter(rail[name]))
        ref, middle = t.through(raw, 'schottky', f'{name} V entry')
        if ref is None:
            continue
        t.need(t.at.get((ref, first)) == raw and t.at.get((ref, second)) == middle, f'{name} V entry: {ref} is reversed')
        t.members(raw, [(header[0], p) for p in HEADER[name]] + [(ref, first)], f'{name} V entry')
        fuse, end = t.through(middle, 'fuse', f'{name} V entry')
        t.need(end == supply, f'{name} V entry: the fuse feeds {end}, not {supply}')
        t.members(middle, [(ref, second), (fuse, '1')], f'{name} V entry')
        bulk = [r for r, _ in t.on(supply, '10u') if {t.at.get((r, '1')), t.at.get((r, '2'))} == {supply, gnd}]
        t.need(len(bulk) == 1, f'{supply} has bulk capacitors {bulk}')

    # Mixer. Everything is found from the jacks: J1 to J5 are the inputs, J6 is the output.
    amps, cmps = ([r for r, k in kinds.items() if k == kind] for kind in ('opamp', 'comparator'))
    if not t.need(len(amps) == 1 and len(cmps) == 1, f'expected one op amp and one comparator, found {amps + cmps}'):
        return [f'{variant}: {e}' for e in t.errors]
    amp, cmp_ = amps[0], cmps[0]
    pin = lambda ref, number: t.at.get((ref, number))
    ends = lambda net, ref: [(ref, p) for p in '12' if pin(ref, p) == net]
    t.need(pin(amp, OPA_VP) == vcc and pin(amp, OPA_VM) == vee, f'{amp} supply pins are wrong')
    t.need(pin(cmp_, LM_VP) == vcc and pin(cmp_, LM_VM) == vee, f'{cmp_} supply pins are wrong')
    section = lambda out: next((OPA[n] for n in OPA if pin(amp, OPA[n][0]) == out), None)
    inputs, pots = [f'J{n}' for n in spec.CHANNELS], {}
    sums = {CW: set(), CCW: set()}
    for jack in (*inputs, 'J6'):
        t.need(pin(jack, 'S') == gnd, f'{jack}: sleeve is on {pin(jack, "S")}')
    for n, jack in zip(spec.CHANNELS, inputs):
        t.need(pin(jack, 'TN') == gnd, f'{jack}: the switch contact is on {pin(jack, "TN")}, not {gnd}')
        tip = pin(jack, 'T')
        r_in, wiper = t.through(tip, '100k', f'IN {n}')
        t.members(tip, [(jack, 'T'), *ends(tip, r_in)], f'IN {n} tip')
        found = t.on(wiper, 'click pot')
        if not t.need(found == [(f'RV{n}', WIPER)], f'IN {n}: the input resistor does not reach the wiper of RV{n} but {found}'):
            continue
        pots[n] = found[0][0]
        t.members(wiper, [(r_in, '2' if pin(r_in, '2') == wiper else '1'), found[0]], f'IN {n} wiper')
        for end in sums:
            sums[end].add(pin(pots[n], end))
    for ref in [r for r, k in kinds.items() if k in ('pot', 'click pot')]:
        for number in MOUNTS:
            t.need(pin(ref, number) == gnd, f'{ref}: mounting tab {number} is on {pin(ref, number)}')
    if not t.need(all(len(s) == 1 for s in sums.values()) and sums[CW] != sums[CCW] and len(pots) == 5,
                  f'the clockwise ends are on {sorted(map(str, sums[CW]))} and the counter-clockwise ends on {sorted(map(str, sums[CCW]))}'):
        return [f'{variant}: {e}' for e in t.errors]
    sum_a, sum_b = sums[CW].pop(), sums[CCW].pop()
    of = {name: next((n for n in OPA if pin(amp, OPA[n][1]) == net), None) for name, net in (('A', sum_a), ('B', sum_b))}
    if not t.need(None not in of.values(), f'the clockwise ends must reach the inverting input of amplifier A and the others that of B, found {of}'):
        return [f'{variant}: {e}' for e in t.errors]
    out_a, out_b = (pin(amp, OPA[of[k]][0]) for k in 'AB')
    for k in 'AB':
        t.need(pin(amp, OPA[of[k]][2]) == gnd, f'amplifier {k}: the non-inverting input is on {pin(amp, OPA[of[k]][2])}')

    def bridge(a, b, kind, label):
        """The parts of one kind between two nets; exactly one is wanted."""
        found = [r for r, k in kinds.items() if k == kind and {pin(r, '1'), pin(r, '2')} == {a, b}]
        t.need(len(found) == 1, f'{label}: expected one {kind} between {a} and {b}, found {found}')
        return found[0] if found else None
    # The same two parts around A and from A to B: only then does a centred knob cancel, also at high frequencies.
    parts_a = [bridge(sum_a, out_a, k, 'feedback of amplifier A') for k in ('40k', '22p')]
    parts_x = [bridge(out_a, sum_b, k, 'transfer from A to B') for k in ('40k', '22p')]
    parts_b = [bridge(sum_b, out_b, k, 'feedback of amplifier B') for k in ('107k', '22p')]
    level = next((r for r, _ in t.on(out_b, 'pot')), None)
    t.need(level is not None and pin(level, CW) == out_b and pin(level, CCW) == gnd, f'LEVEL: {level} is not wired from {gnd} (1) to the output of amplifier B (3)')
    sense, clip = t.through(out_b, '100k', 'clip lamp input, before LEVEL')
    t.members(sum_a, [(amp, OPA[of['A']][1]), *((p, CW) for p in pots.values()), *(e for r in parts_a for e in ends(sum_a, r))], 'summing node A')
    t.members(sum_b, [(amp, OPA[of['B']][1]), *((p, CCW) for p in pots.values()), *(e for r in parts_x + parts_b for e in ends(sum_b, r))], 'summing node B')
    t.members(out_a, [(amp, OPA[of['A']][0]), *(e for r in parts_a + parts_x for e in ends(out_a, r))], 'output of amplifier A')
    t.members(out_b, [(amp, OPA[of['B']][0]), (level, CW), *ends(out_b, sense), *(e for r in parts_b for e in ends(out_b, r))], 'output of amplifier B')

    # Output stage
    wiper = pin(level, WIPER)
    bias = t.between(wiper, gnd, '1M', 'LEVEL wiper')
    series, plus = t.through(wiper, '4.7k', 'LEVEL wiper')
    t.members(wiper, [(level, WIPER), *ends(wiper, bias), *ends(wiper, series)], 'LEVEL wiper')
    out = pin('J6', 'T')
    switch = pin('J6', 'TN')
    t.need(switch is None or (len(nets[switch]) == 1 and switch.startswith('unconnected-')), f'J6: the switch contact is on {switch}')
    r_out, drive = t.through(out, '1k', 'OUT')
    r_back, back = t.through(out, '10k', 'OUT feedback, from the jack')
    t.members(out, [('J6', 'T'), *ends(out, r_out), *ends(out, r_back)], 'OUT tip')
    driver = section(drive)
    if t.need(driver is not None, f'OUT: {drive} is not an op amp output'):
        t.need(pin(amp, driver[1]) == back and pin(amp, driver[2]) == plus, 'OUT: the driver inputs are wrong')
        c_out = t.between(back, drive, '1n', 'OUT loop compensation')
        t.members(back, [(amp, driver[1]), *ends(back, r_back), *ends(back, c_out)], 'OUT inverting input')
        t.members(drive, [(amp, driver[0]), *ends(drive, r_out), *ends(drive, c_out)], 'OUT driver')
        t.members(plus, [(amp, driver[2]), *ends(plus, series)], 'OUT driver input')
        spare = [s for n, s in OPA.items() if n not in of.values() and s != driver]
        for o, i, p in spare:
            t.need(pin(amp, p) == gnd and pin(amp, o) == pin(amp, i) and nets.get(pin(amp, o)) == {(amp, o), (amp, i)}, f'the unused amplifier at pin {o} is not parked')

    # Clip lamp: SUM / 2 against 0.45 of each supply, both comparators pull the lamp to VEE
    low = next((r for r, _ in t.on(clip, '100k') if r != sense), None)
    t.need(low is not None and {pin(low, '1'), pin(low, '2')} == {clip, gnd}, f'clip sense divider: {low} does not go to {gnd}')
    t.members(clip, [*ends(clip, sense), *ends(clip, low), *((cmp_, h[k]) for h in LM393 for k in (1, 2) if pin(cmp_, h[k]) == clip)], 'clip sense')
    over = [h for h in LM393 if pin(cmp_, h[1]) == clip]           # sinks when SUM is above the reference
    under = [h for h in LM393 if pin(cmp_, h[2]) == clip]          # sinks when SUM is below it
    if t.need(len(over) == len(under) == 1, f'clip comparator inputs: {len(over)} half watches the upper and {len(under)} the lower limit'):
        for half, other, supply in ((over[0], 2, vcc), (under[0], 1, vee)):
            ref = pin(cmp_, half[other])
            top, foot = bridge(supply, ref, '12.1k', f'clip threshold at {supply}'), bridge(ref, gnd, '10k', f'clip threshold at {supply}')
            t.members(ref, [(cmp_, half[other]), *ends(ref, top), *ends(ref, foot)], f'clip threshold at {supply}')
    lamp = next(r for r, k in kinds.items() if k == 'lamp')
    r_lamp, anode = t.through(vcc, '8.2k', 'clip lamp supply')
    t.need(pin(lamp, ANODE) == anode, f'clip lamp: the anode is on {pin(lamp, ANODE)}, not at the lamp resistor')
    cathode = pin(lamp, CATHODE)
    t.members(cathode, [(lamp, CATHODE), *((cmp_, h[0]) for h in LM393)], 'clip lamp cathode')
    t.members(anode, [(lamp, ANODE), *ends(anode, r_lamp)], 'clip lamp anode')

    for supply in (vcc, vee):
        n = sum(1 for r, _ in t.on(supply, '100n') if gnd in (pin(r, '1'), pin(r, '2')))
        t.need(n == 2, f'{supply} has {n} decoupling capacitors, needs 2')
    t.members(vee, [n for n in nets.get(vee, ()) if kinds.get(n[0]) in ('fuse', '10u', '100n', '12.1k')] + [(amp, OPA_VM), (cmp_, LM_VM)], 'VEE')
    t.members(vcc, [n for n in nets.get(vcc, ()) if kinds.get(n[0]) in ('fuse', '10u', '100n', '12.1k', '8.2k')] + [(amp, OPA_VP), (cmp_, LM_VP)], 'VCC')
    return [f'{variant}: {e}' for e in t.errors]


def inventory(variant: str) -> dict[str, tuple]:
    out = {}
    for line in json.loads(INVENTORY.read_text())['lines']:
        out |= {p['refdes']: (line['mpn'], line['manufacturer'], line['lcsc']) for p in line['placements'] if p['board'] == variant and not p['dnp']}
    return out


def check(root: Path, variant: str, erc=True) -> list[str]:
    sch = root / 'hardware' / variant / 'cad' / f'{variant}.kicad_sch'
    errors = []
    with tempfile.TemporaryDirectory() as d:
        if erc:
            kicad('sch', 'erc', '--severity-all', '--format', 'json', '-o', f'{d}/erc.json', sch)
            report = json.loads(Path(f'{d}/erc.json').read_text())
            errors += [f'{variant}: ERC {v["type"]}: {v["description"]}' for s in report['sheets'] for v in s['violations']]
        kicad('sch', 'export', 'netlist', '--format', 'kicadxml', '-o', f'{d}/net.xml', sch)
        nets, parts = read_netlist(Path(f'{d}/net.xml'))
    unknown = {r: p[0] for r, p in parts.items() if p[0] not in KINDS}
    if unknown:
        return errors + [f'{variant}: unknown parts {unknown}']
    errors += check_nets(variant, nets, {r: KINDS[p[0]] for r, p in parts.items()})
    at = {node: name for name, nodes in nets.items() for node in nodes}
    for pin, want in spec.nets(variant).items():
        have = at.pop(pin, None)
        if have != want and not (want is None and (have or '').startswith('unconnected-')):
            errors.append(f'{variant}: {pin} is on {have}, the specification says {want}')
    errors += [f'{variant}: unexpected pin {pin}' for pin in at]
    if (want := {r: (p['MPN'], p['Manufacturer'], p['LCSC'], p['footprint']) for r, p in spec.placed(variant).items()}) != parts:
        errors.append(f'{variant}: parts differ from the specification: {sorted(set(parts.items()) ^ set(want.items()))}')
    have = {r: p[:3] for r, p in parts.items()}
    if (listed := inventory(variant)) != have:
        errors.append(f'{variant}: parts differ from the inventory: {sorted(set(have.items()) ^ set(listed.items()))}')
    return errors


def move(node, net):
    """Mutation: put one pin on another net. Nets are named by one of their pins."""
    def change(nets):
        target = next(k for k, v in nets.items() if net in v or k == net)
        for nodes in nets.values():
            nodes.discard(node)
        nets[target].add(node)
    return change


def swap(ref):
    def change(nets):
        a, b = (next(k for k, v in nets.items() if (ref, p) in v) for p in '12')
        nets[a].remove((ref, '1')), nets[b].remove((ref, '2')), nets[a].add((ref, '2')), nets[b].add((ref, '1'))
    return change


def join(a, b):
    def change(nets):
        x, y = (next(k for k, v in nets.items() if n in v) for n in (a, b))
        nets[x] |= nets.pop(y)
    return change


def both(*changes):
    return lambda nets: [change(nets) for change in changes]


def exchange(a, b):
    """Mutation: two pins trade their nets."""
    def change(nets):
        x, y = (next(k for k, v in nets.items() if n in v) for n in (a, b))
        nets[x].remove(a), nets[y].remove(b), nets[x].add(b), nets[y].add(a)
    return change


# rule: (expected finding, change to the netlist)
MUTATIONS = {
    'one potentiometer turned around': (r'the clockwise ends are on', exchange(('RV3', '1'), ('RV3', '3'))),
    'every potentiometer turned around': (r'feedback of amplifier A: expected one 40k', both(*(exchange((f'RV{n}', '1'), (f'RV{n}', '3')) for n in spec.CHANNELS))),
    'an input on the wrong potentiometer': (r'does not reach the wiper of RV1', exchange(('R1', '2'), ('R2', '2'))),
    'swapped input jacks': (r'IN 1: the input resistor does not reach the wiper of RV1', exchange(('J1', 'T'), ('J2', 'T'))),
    'an input without its resistor': (r'IN 4: expected one 100k', join(('J4', 'T'), ('RV4', '2'))),
    'a wiper on a summing node': (r'does not reach the wiper of RV5', move(('RV5', '2'), ('U1', '2'))),
    'no transfer from A to B': (r'transfer from A to B: expected one 40k', move(('R7', '2'), 'GND')),
    'no capacitor beside the transfer resistor': (r'transfer from A to B: expected one 22p', move(('C4', '2'), 'GND')),
    'both capacitors at amplifier A': (r'feedback of amplifier A: expected one 22p', move(('C4', '2'), ('U1', '2'))),
    'the gain resistor at amplifier A': (r'feedback of amplifier (A|B)', exchange(('R8', '1'), ('R6', '1'))),
    'swapped inputs of amplifier B': (r'must reach the inverting input', exchange(('U1', '5'), ('U1', '6'))),
    'summing nodes joined': (r'the clockwise ends are on', join(('U1', '2'), ('U1', '6'))),
    'LEVEL turned around': (r'LEVEL: RV6 is not wired', exchange(('RV6', '1'), ('RV6', '3'))),
    'the lamp after LEVEL': (r'clip lamp input, before LEVEL: expected one 100k', move(('R13', '1'), ('RV6', '2'))),
    'OUT feedback before the 1k': (r'OUT feedback, from the jack: expected one 10k', move(('R12', '1'), ('U1', '8'))),
    'OUT compensation to ground': (r'OUT loop compensation', move(('C6', '1'), 'GND')),
    'swapped inputs of the output driver': (r'OUT: the driver inputs are wrong', exchange(('U1', '9'), ('U1', '10'))),
    'a floating spare amplifier': (r'unused amplifier at pin 14 is not parked', move(('U1', '12'), ('U1', '14'))),
    'an upper comparator with swapped inputs': (r'clip comparator inputs: 0 half watches the upper and 2', exchange(('U2', '2'), ('U2', '3'))),
    'a lower comparator with swapped inputs': (r'clip comparator inputs: 2 half watches the upper and 0', exchange(('U2', '5'), ('U2', '6'))),
    'swapped clip thresholds': (r'clip threshold at VCC: expected one 12.1k', exchange(('U2', '3'), ('U2', '6'))),
    'a reversed lamp': (r'clip lamp: the anode is on', swap('D3')),
    'lamp current into ground': (r'clip lamp cathode', move(('D3', '1'), 'GND')),
    'one comparator output not on the lamp': (r'clip lamp cathode', move(('U2', '7'), 'GND')),
    'swapped comparator supplies': (r'U2 supply pins are wrong', exchange(('U2', '4'), ('U2', '8'))),
    'swapped op amp supplies': (r'U1 supply pins are wrong', exchange(('U1', '4'), ('U1', '11'))),
    'an unpatched input that floats': (r'J2: the switch contact is on', move(('J2', 'TN'), ('J2', 'T'))),
    'a connected OUT switch contact': (r'J6: the switch contact is on', move(('J6', 'TN'), 'GND')),
    'a sleeve off ground': (r'J4: sleeve is on', move(('J4', 'S'), ('J3', 'T'))),
    'a floating potentiometer housing': (r'RV2: mounting tab 5', move(('RV2', '5'), ('RV2', '2'))),
    'a reversed Schottky on +12 V': (r'\+12 V entry: D1 is reversed', swap('D1')),
    'a reversed Schottky on -12 V': (r'-12 V entry: D2 is reversed', swap('D2')),
    'swapped header rails': (r'entry: D[12] is reversed', both(exchange(('P1', '1'), ('P1', '9')), exchange(('P1', '2'), ('P1', '10')))),
    'a header ground pin on a rail': (r'header ground pins', move(('P1', '3'), ('P1', '1'))),
    'a missing decoupling capacitor': (r'VEE has 1 decoupling', move(('C10', '2'), 'GND')),
}


def mutate() -> int:
    variant = spec.VARIANT
    clean: dict[str, set] = {}
    for pin, net in spec.nets(variant).items():
        clean.setdefault(net or f'unconnected-({pin[0]}-{pin[1]})', set()).add(pin)
    assert not check_nets(variant, clean)
    for label, (pattern, change) in MUTATIONS.items():
        nets = {k: set(v) for k, v in clean.items()}
        change(nets)
        found = [e for e in check_nets(variant, nets) if re.search(pattern, e)]
        if not found:
            print(f'FAIL accepts {label}: {check_nets(variant, nets)}')
            return 1
        print(f'PASS rejects {label}: {found[0]}')
    # The same rules on edited schematic files, to prove that the KiCad export path reaches them.
    files = {
        'a schematic with an open net': (r'transfer from A to B|output of amplifier A', 'mixer', '(label "SUM_A_OUT"', '(label "OPEN"', 0),
        'a schematic with another resistor': (r'differ from the inventory', 'mixer', '"RC1206FR-071KL"', '"RC0603FR-0710KL"', 0),
    }
    for label, (pattern, sheet, old, new, nth) in files.items():
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(REPO / 'hardware', Path(d) / 'hardware', ignore=shutil.ignore_patterns('fab', 'assembly', 'drawings', '*.glb'))
            path = Path(d) / f'hardware/shared/{sheet}.kicad_sch'
            pieces = path.read_text().split(old)
            path.write_text(old.join(pieces[:nth + 1]) + new + old.join(pieces[nth + 1:]))
            found = [e for e in check(Path(d), variant, erc=False) if re.search(pattern, e)]
        if not found:
            print(f'FAIL accepts {label}')
            return 1
        print(f'PASS rejects {label}: {found[0][:160]}')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--mutate', action='store_true')
    a = ap.parse_args()
    if (v := kicad('version')) != KICAD:
        raise SystemExit(f'requires KiCad {KICAD}, found {v}')
    with ThreadPoolExecutor() as pool:
        errors = [e for found in pool.map(lambda v: check(REPO, v), spec.VARIANTS) for e in found]
    for e in errors:
        print('FAIL', e)
    if errors:
        return 1
    print(f'PASS schematic: ERC empty, circuit rules, specification and inventory agree')
    return mutate() if a.mutate else 0


if __name__ == '__main__':
    raise SystemExit(main())
