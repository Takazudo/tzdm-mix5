#!/usr/bin/env python3
"""Simulate the mixer and write results.json.

    python3 hardware/shared/sim/run.py            # fetch the TI model if needed, run every gate, write results.json
    python3 hardware/shared/sim/run.py --check    # offline: the recorded results belong to the current circuit

Both the ngspice deck and the linear model in network.py are built from gen/spec.py. The linear model finds the worst knob
positions and tolerances and gives the noise; ngspice then runs those cases with the TI op amp model. TI's licence does not
allow redistribution, so the op amp model stays in the git-ignored cache and only its URL and hashes are recorded here.
Needs ngspice 42 and numpy.
"""
from __future__ import annotations

import argparse
import cmath
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
from itertools import product
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / 'gen'), str(HERE)]
import spec  # noqa: E402
from verify import LM393, OPA, OPA_VM, OPA_VP  # noqa: E402

if '--check' not in sys.argv:  # the offline check runs in CI without numpy
    import network as N

RESULTS = HERE / 'results.json'
CACHE = ROOT / '.circuit-cache/models/SBOMA34'
MODEL = {'part': 'OPA4197IPWR (the model covers OPAx197)', 'title': 'TI OPAx197 PSpice Model (Rev. D), Final 1.3',
         'url': 'https://www.ti.com/lit/zip/SBOMA34',
         'zip_sha256': '9e55fcaa23d54cee025dda3fa9872b11c41c531f82e0802c2b93d51e943666e5',
         'file': 'OPAx197.LIB', 'file_sha256': 'fc5b020e63346e511bd808bf41c856b0150b000bcf8a41fe00eeececb1f422a5'}
# The model's noise generators have zero DC, AC and transient output but stall ngspice's operating point search.
NOISE = re.compile(r'(?s)\.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0\.1 GLF=0\.1352 RNV=35\.8\n.*?\.ENDS  VNSE_OPAx197')
NOISELESS = '.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0.1 GLF=0.1352 RNV=35.8\nVNOISELESS 1 2 0\n.ENDS  VNSE_OPAx197'

VOS_MAX, IB_MAX = 100e-6, 20e-12          # OPA4197 limits at 25 C (SBOS737)
OPA_IN_A = 0.010                          # OPA4197 input current limit
IQ_MAX = 4 * 1.5e-3 + 0.8e-3              # four amplifiers over temperature, and the LM393B
CMP_VIO, CMP_IB = 2.5e-3, 25e-9           # LM393B limits at 25 C
FUSE_R = 4.5                              # 1206L016 R1max, one hour after reflow or a trip
R_0603_W, R_1206_W = 0.1, 0.25            # RC0603 and RC1206 rating at 70 C
END = 0.01                                # PTV09 residual resistance: 1 % of the track at most
CABLES = (0, 1e-9, 10e-9)
STRAYS = (5e-12, 60e-12)
KNOBS = {'left': 0.0, 'centre': 0.5, 'right': 1.0}
AMPLIFIERS = {'A': 1, 'B': 2, 'C': 3}
TOLERANCE = {**{f'R{n}': 0.01 for n in (1, 8, 9, 10, 11, 12)}, 'R6': 0.001, 'R7': 0.001, 'RV1': 0.2, 'RV6': 0.2}
# LM393B as a switch: 110 mV typical at 2.4 mA. LED: 1.7 V at 2.5 mA and 2.0 V at 20 mA, the typical curve of the 3 mm lamp fitted before; the APG1005SEC/E-T has the same 2.0 V at 20 mA.
PARTS = ('.model S_LM393 SW (VT=0 VH=10u RON=46 ROFF=1e9)', '.model D_LAMP D (IS=2.2e-17 N=2 RS=11)')


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def circuit_digest() -> str:
    """Hash of everything the results are built from: values, nets, models and these scripts."""
    parts = {r: p['value'] for r, p in spec.placed().items()}
    nets = sorted((r, p, n or '') for (r, p), n in spec.nets().items())
    return sha(json.dumps([parts, nets, MODEL['file_sha256'], *(sha((HERE / f).read_bytes()) for f in ('diodes.lib', 'network.py', 'run.py'))]).encode())


def model() -> Path:
    zipped = CACHE / 'SBOMA34.zip'
    if not zipped.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(MODEL['url'], headers={'User-Agent': 'Mozilla/5.0'})
        data = urllib.request.urlopen(request, timeout=60).read()
        if sha(data) == MODEL['zip_sha256']:
            zipped.write_bytes(data)
    else:
        data = zipped.read_bytes()
    if sha(data) != MODEL['zip_sha256']:
        raise SystemExit('NOT RUN: the TI model archive differs from the recorded hash; review the new revision')
    text = zipfile.ZipFile(io.BytesIO(data)).read(MODEL['file'])
    if sha(text) != MODEL['file_sha256']:
        raise SystemExit('NOT RUN: the TI model file differs from the recorded hash')
    patched, count = NOISE.subn(NOISELESS, text.decode('latin-1').replace('\r\n', '\n'))
    if count != 1:
        raise SystemExit('NOT RUN: the noise generator patch does not apply')
    out = CACHE / 'patched.lib'
    out.write_text(patched, encoding='latin-1')
    return out


def node(net: str | None) -> str:
    return '0' if net == spec.GND else re.sub(r'\W+', '_', net or 'nc').strip('_').lower()


def mix(net: str) -> str:
    return node(f'/mixer/{net}')


def deck(library: Path, control: str, knobs, inputs=None, rail=12.0, vos=(0, 0, 0, 0), load=(100e3, 0), overrides=None, end=0.0, stray=(), loop=None,
         off=False, cmp_offset=0.0) -> str:
    """knobs: network.knobs(); inputs: {channel: source}, the others are grounded; load: ohm and farad at OUT; stray: extra
    capacitors (net, net, farad); loop: amplifier that gets the loop-gain injection sources."""
    placed, nets, v = spec.placed(), spec.nets(), N.values() | (overrides or {})
    at = lambda ref, pin: node(nets[ref, pin])
    lines = ['* tzdm-mix5', f'.include "{library}"', f'.include "{HERE / "diodes.lib"}"', *PARTS,
             # Gear: trapezoidal integration collapses on the model's 1 F internal nodes (found in tzdm-ao).
             '.options method=gear abstol=1e-10']
    for ref, p in placed.items():
        kind = p['MPN']
        if kind == 'HYCW-PJ301CM-146B' and ref != 'J6':
            lines.append(f'VIN{ref[1:]} {at(ref, "T")} 0 {(inputs or {}).get(int(ref[1:]), "DC 0")}')
        elif kind == 'HYCW-PJ301CM-146B':
            lines += [f'RLOAD {at(ref, "T")} 0 {load[0]:g}', *([f'CLOAD {at(ref, "T")} 0 {load[1]:g}'] if load[1] else [])]
        elif ref[:2] == 'RV':
            x = end + (1 - 2 * end) * knobs[ref]
            lines += [f'{ref}A {at(ref, "1")} {at(ref, "2")} {max(v[ref] * x, 0.01):g}', f'{ref}B {at(ref, "2")} {at(ref, "3")} {max(v[ref] * (1 - x), 0.01):g}']
        elif p['footprint'] == spec.HEADER_FP:
            lines += [f'VRAIL{pin} {at(ref, pin)} 0 DC {0 if off else dc}' for pin, dc in (('9', rail), ('1', -rail))]
        elif kind == 'OPA4197IPWR' and off:
            continue          # the model has no unpowered state; the source current bounds the input current instead
        elif kind == 'OPA4197IPWR':
            for k, (s, (o, i, q)) in enumerate(OPA.items()):
                own = f'{at(ref, o)}_amp' if loop == s else None
                lines += [f'VOS{s} vp{s} {at(ref, q)} DC {vos[k]:g}', f'X{s} vp{s} {at(ref, i)} {at(ref, OPA_VP)} {at(ref, OPA_VM)} {own or at(ref, o)} OPAx197']
                if own:
                    lines += [f'VINJ {own} {at(ref, o)} DC 0 AC 1', f'IINJ 0 {at(ref, o)} DC 0 AC 0']
        elif kind == 'LM393BIPWR':
            for n, (o, i, q) in enumerate(LM393):
                lines += [f'VIO{n} cm{n} {at(ref, i)} DC {cmp_offset:g}', f'S{n} {at(ref, o)} {at(ref, "4")} cm{n} {at(ref, q)} S_LM393']
        elif kind.startswith('APG1005'):
            lines.append(f'DLAMP {at(ref, "2")} {at(ref, "1")} D_LAMP')
        elif kind == 'SS14-E3/61T':
            lines.append(f'D{ref} {at(ref, "2")} {at(ref, "1")} D_SS14_TYP')
        elif kind == '1206L016WR':
            lines.append(f'R{ref} {at(ref, "1")} {at(ref, "2")} {FUSE_R}')
        elif ref[0] in 'RC':
            lines.append(f'{ref} {at(ref, "1")} {at(ref, "2")} {v[ref]:g}')
        else:
            raise SystemExit(f'no model for {ref} {kind}')
    lines += [f'CSTRAY{n} {mix(a)} {mix(b) if b else 0} {c:g}' for n, (a, b, c) in enumerate(stray)]
    return '\n'.join([*lines, '.control', 'set numdgt=12', control, '.endc', '.end']) + '\n'


def spice(text: str) -> list[list[list[float]]]:
    """Rows of numbers of every out* file that the deck wrote with wrdata."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / '.spiceinit').write_text('set ngbehavior=psa\nset num_threads=1\nset noaskquit\n')
        (Path(d) / 'deck.cir').write_text(text)
        r = subprocess.run(['ngspice', '-b', 'deck.cir'], cwd=d, capture_output=True, text=True, timeout=300, env=dict(os.environ, HOME=d))
        files = sorted(Path(d).glob('out*'))
        if not files or re.search(r'(?m)^Error|Timestep too small|aborted', r.stdout + r.stderr):
            raise RuntimeError('ngspice failed:\n' + (r.stdout + r.stderr)[-2500:])
        return [[[float(v) for v in line.split()] for line in f.read_text().splitlines() if line.strip()] for f in files]


def ramp(library, names, knobs, volts=None, stop='5m', **kw) -> list[list[float]]:
    """Rows of values while the supplies rise in 1 ms and the inputs then ramp to volts from 2 to 3 ms.

    A direct operating point can land on a second solution of the TI model; a real start does not reach it."""
    inputs = {n: f'PWL(0 0 2m 0 3m {x:g})' for n, x in (volts or {}).items()}
    for step in ('10u', '7u', '4u', '2u', '1u'):          # the model sometimes needs another time grid to converge
        text = deck(library, f'tran {step} {stop} uic\nwrdata out ' + ' '.join(names), knobs, inputs, **kw)
        text = re.sub(r'(?m)^(VRAIL.*) DC (\S+)$', r'\1 PWL(0 0 1m \2)', text)
        try:
            return [row[1::2] for row in spice(text)[0]]          # wrdata repeats the time before every value
        except RuntimeError as problem:
            failure = problem
    raise failure


def settled(*args, **kw) -> list[float]:
    return ramp(*args, **kw)[-1]


def gain(library, channel, knobs, freqs=(1e3, 20e3), **kw) -> list[complex]:
    """Complex gain from one input jack to the OUT jack."""
    control = '\n'.join(f'ac lin 1 {f:g} {f:g}\nwrdata out{n} v({mix("OUT")})' for n, f in enumerate(freqs))
    return [complex(*rows[0][1:3]) for rows in spice(deck(library, control, knobs, {channel: 'DC 0 AC 1'}, **kw))]


def loop_gain(library, amplifier, knobs, **kw):
    """(phase margin, crossover) by Middlebrook's double injection at the amplifier output."""
    d = node(spec.nets()['U1', OPA[amplifier][0]])
    # Voltage injection gives Tv from the two sides of VINJ, current injection gives Ti from the two currents.
    control = (f'ac dec 100 1k 100meg\nlet tv=-v({d}_amp)/v({d})\nwrdata out1 tv\n'
               f'alter vinj ac=0\nalter iinj ac=1\nac dec 100 1k 100meg\nlet ti=-i(vinj)/(i(vinj)+1)\nwrdata out2 ti')
    v, i = spice(deck(library, control, knobs, loop=amplifier, **kw))
    phase, last = 0.0, None
    for (f, a, b), (_, c, e) in zip(v, i):
        tv, ti = complex(a, b), complex(c, e)
        t = (tv * ti - 1) / (tv + ti + 2)
        phase = cmath.phase(t) if last is None else phase + cmath.phase(t / last)
        last = t
        if abs(t) < 1:
            return math.degrees(phase) + 180, f
    raise RuntimeError('no crossover')


def lamp(library, rail, sign, overrides, offset) -> dict:
    """Where the lamp turns on while SUM ramps through the supply: share of the supply, error of SUM there, lamp current."""
    names = [f'v({n})' for n in (mix('IN1'), mix('SUM'), mix('LAMP_K'), mix('LAMP_A'), 'vcc', 'vee')]
    rows = ramp(library, names, N.knobs([1, 1, .5, .5, .5]), {1: sign * 6.5, 2: sign * 6.5}, rail=rail, overrides=overrides, cmp_offset=offset)
    dark = lambda r: r[2] > r[5] + 2
    started = next(i for i, r in enumerate(rows) if r[4] > rail - 1 and r[5] < 1 - rail and dark(r) and abs(r[0]) < 1e-3)
    on = next(r for i, r in enumerate(rows) if i > started and not dark(r))
    slope = 2 * N.Network(N.knobs([1, 1, .5, .5, .5]), overrides).gains(0.0, 'SUM')[0].real
    last = rows[-1]
    return {'share': on[1] / (on[4] if sign > 0 else on[5]), 'error': abs(on[1] / (slope * on[0]) - 1), 'peak': last[1],
            'current': (last[4] - last[3]) / N.values()['R19']}


def corners(refs):
    v = N.values()
    return [{r: v[r] * (1 + TOLERANCE[r] * s) for r, s in zip(refs, signs)} for signs in product((-1, 1), repeat=len(refs))]


db = lambda x: 20 * math.log10(abs(x))

GATES = {
    'gain': ('Gain of each channel, fully right and fully left, LEVEL full', '1.00 to 1.10 with the right sign, over part tolerances and 1 % end resistance'),
    'clip A': ('Amplifier A with five +/-5 V inputs, 11.4 V bus', 'stays linear for every sign and knob end'),
    'leak': ('Channel at its electrical centre, the others centred', '-60 dB or less at 1 kHz, -40 dB or less at 20 kHz, with 5 % capacitors and 0.05 pF of stray capacitance'),
    'response': ('Response at 20 kHz, one channel at full', 'within 1 dB of 1 kHz'),
    'dc': ('DC at OUT, inputs grounded, any knob position, 25 C', '5 mV or less'),
    'noise': ('Noise at OUT, 20 Hz to 20 kHz, knobs centred', '100 uV RMS or less'),
    'loop': ('Loop phase margin of amplifiers A, B and C', '45 degrees or more; knobs left, centred and right, 5 and 60 pF on the summing nodes, 0 to 10 nF at the jack'),
    'lamp': ('Clip lamp, both polarities, 11.4 to 12.6 V bus', 'lights at 85 to 95 % of the op amp supply, before SUM flattens'),
    'faults': ('OUT shorted to GND; +/-12 V on all inputs, module off and on', f'parts inside their ratings: 1 k {R_1206_W} W, 100 k {R_0603_W} W, op amp inputs {OPA_IN_A * 1e3:.0f} mA'),
}


def gates(library: Path | None) -> dict:
    table = {}

    def gate(key, result, passed, **detail):
        name, limit = GATES[key]
        table[name] = {'limit': limit, 'result': result, 'status': 'PASS' if passed else 'FAIL', **detail}
    v, others = N.values(), [.5] * 4
    one = lambda x, n=1: N.knobs([x if k == n else .5 for k in N.CHANNELS])

    # Worst cases from the linear model
    refs = ('R1', 'R6', 'R7', 'R8', 'RV1', 'RV6')
    cases = {}
    for x in (0.0, 1.0):
        found = [(abs(N.Network(one(x), o, e).gains(10)[0]), i, e) for i, o in enumerate(corners(refs)) for e in (0.0, END)]
        cases[x] = [min(found), max(found)]
    ends = list(product((0, 1), repeat=5))
    level_a = max((5 * abs(N.Network(N.knobs(w)).gains(0, 'SUM_A_OUT')).sum(), w) for w in ends)
    errors = lambda w: abs(N.Network(N.knobs(w)).offset_gains())
    worst = max(product((0, .5, 1), repeat=5), key=lambda w: errors(w).sum())
    signs = [math.copysign(1, g) for g in N.Network(N.knobs(worst)).offset_gains()]
    bias = 3 * IB_MAX * v['R8'] + IB_MAX * (v['R9'] + v['R12'])          # far above the exact sum, and still small
    noise = {name: N.Network(N.knobs([x] * 5)).noise() * 1e6 for name, x in KNOBS.items()}
    gate('noise', f'{noise["centre"]:.0f} uV', noise['centre'] <= 100, basis='Linear model: resistor noise and the typical noise of the op amp. ngspice does not run it, '
         'because the noise sources of the TI model are removed.', other_positions=f'{noise["right"]:.0f} uV with all knobs right, {noise["left"]:.0f} uV left')
    report = {'linear model': {'gain over tolerances': {('right' if x else 'left'): [round(c[0], 4) for c in cs] for x, cs in cases.items()},
                               'gain at knob positions 0, 1/4, 1/2, 3/4 and 1': [round(N.Network(one(x)).gains(10)[0].real, 3) + 0.0 for x in (0, .25, .5, .75, 1)],
                               'highest output of amplifier A with five 5 V inputs (V)': round(level_a[0], 2)}}
    if library is None:
        for key in GATES:
            if key != 'noise':
                table[GATES[key][0]] = {'limit': GATES[key][1], 'result': 'the TI model could not be fetched', 'status': 'NOT RUN'}
        return {'gates': table, 'report': report}

    jobs, pool = {}, ThreadPoolExecutor(os.cpu_count())
    run = lambda key, f, *a, **kw: jobs.setdefault(key, pool.submit(f, library, *a, **kw))
    for n in N.CHANNELS:
        for x in (0.0, 1.0):
            run(('gain', x, n), gain, n, one(x, n))
    for x, cs in cases.items():
        for label, (_, i, e) in zip(('least', 'most'), cs):
            run(('gain', x, label), gain, 1, one(x), overrides=corners(refs)[i], end=e)
    names = [f'v({mix(n)})' for n in ('SUM_A', 'SUM_A_OUT', 'SUM', 'SUM_B')]
    # All current into A in one direction, and that with one knob or one sign turned over
    for sign in (1, -1):
        run(('clip A', sign, 'all'), settled, names, N.knobs([1] * 5), {n: 5 * sign for n in N.CHANNELS}, rail=11.4)
        run(('clip A', sign, 'one knob left'), settled, names, N.knobs([1, 1, 1, 1, 0]), {n: 5 * sign for n in N.CHANNELS}, rail=11.4)
        # Three channels into A and two into B with the signs that keep SUM inside its range
        run(('clip A', sign, 'SUM in range'), settled, names, N.knobs([1, 1, 1, 0, 0]), {n: 5 * sign for n in N.CHANNELS}, rail=11.4)
    for name, over in {'nominal': {}, 'C3 +5 %, C4 -5 %': {'C3': v['C3'] * 1.05, 'C4': v['C4'] * .95}, 'C3 -5 %, C4 +5 %': {'C3': v['C3'] * .95, 'C4': v['C4'] * 1.05}}.items():
        for to in ('SUM_A', 'SUM_B'):
            run(('leak', name, to), gain, 1, one(N.centre(overrides=over)), overrides=over, stray=[('IN1', to, 0.05e-12), ('SUM_A', None, 20e-12), ('SUM_B', None, 20e-12)])
    run(('dc', 1), settled, [f'v({mix("OUT")})'], N.knobs(worst), vos=[s * VOS_MAX for s in signs])
    run(('dc', -1), settled, [f'v({mix("OUT")})'], N.knobs(worst), vos=[-s * VOS_MAX for s in signs])
    for name, x in KNOBS.items():
        for c in STRAYS:
            for a in 'AB':
                run(('loop', a, name, f'{c * 1e12:g} pF'), loop_gain, a, N.knobs([x] * 5), stray=[('SUM_A', None, c), ('SUM_B', None, c)])
        for cable in CABLES:
            run(('loop', 'C', name, f'{cable * 1e9:g} nF'), loop_gain, 'C', N.knobs(others + [.5], x), load=(100e3, cable))
    for rail in (11.4, 12.0, 12.6):
        for sign in (1, -1):
            for label, s in (('early', -1), ('nominal', 0), ('late', 1)):
                # Late: a higher threshold, a smaller share of SUM, and the comparator offset against it
                t = 0.01 * s
                over = {'R13': v['R13'] * (1 + t), 'R14': v['R14'] * (1 - t), **{r: v[r] * (1 - t) for r in ('R15', 'R17')}, **{r: v[r] * (1 + t) for r in ('R16', 'R18')}}
                run(('lamp', rail, sign, label), lamp, rail, sign, over, -s * (CMP_VIO + CMP_IB * 50e3))
    short = [f'v({mix(n)})' for n in ('DRIVE', 'OUT')]
    for sign in (1, -1):
        full = {n: 12 * sign for n in N.CHANNELS}
        run(('short', sign), settled, short, N.knobs([1] * 5), full, rail=12.6, load=(1e-3, 0))
        for off in (True, False):
            for x in KNOBS.values():
                run(('abuse', sign, off, x), settled, [f'i(vin{n})' for n in N.CHANNELS] + [f'v({mix(n)})' for n in ('SUM_A', 'SUM_B')], N.knobs([x] * 5), full, rail=12.6, off=off)
    supply = ['i(vrail9)', 'i(vrail1)']
    run(('supply', 'idle'), settled, supply, N.knobs([.5] * 5))
    run(('supply', 'lamp on'), settled, supply, N.knobs([1] * 5), {n: 5 for n in N.CHANNELS})
    r = {k: j.result() for k, j in jobs.items()}
    pick = lambda head: {k[1:]: x for k, x in r.items() if k[0] == head}

    found = {k: x[0].real for k, x in pick('gain').items()}
    good = all((g > 0) == (k[0] == 1.0) and 1.0 <= abs(g) <= 1.1 for k, g in found.items())
    part = lambda x: [abs(g) for k, g in found.items() if k[0] == x]
    gate('gain', f'right +{min(part(1.0)):.3f} to +{max(part(1.0)):.3f}, left -{min(part(0.0)):.3f} to -{max(part(0.0)):.3f}', good,
         nominal=f'{found[1.0, 1]:+.3f} and {found[0.0, 1]:+.3f} on every channel', note='The corners of all parts together, found with the linear model and run with the TI model.')
    a = pick('clip A')
    off_zero = max(abs(x[0]) for x in a.values())
    gate('clip A', f'highest output {max(abs(x[1]) for x in a.values()):.2f} V, inverting input within {off_zero * 1e3:.2f} mV of 0 V', off_zero <= 1e-3,
         note='Every knob end and sign was ranked with the linear model; the largest cases ran with the TI model.')
    leaks = pick('leak')
    at1, at20 = (max(((db(x[i]), k) for k, x in leaks.items())) for i in (0, 1))
    gate('leak', f'{at1[0]:.1f} dB at 1 kHz, {at20[0]:.1f} dB at 20 kHz', at1[0] <= -60 and at20[0] <= -40, worst=', stray to '.join(at20[1]),
         nominal=f'{max(db(x[1]) for k, x in leaks.items() if k[0] == "nominal"):.1f} dB at 20 kHz')
    drop = {k: db(x[1] / x[0]) for k, x in pick('gain').items()}
    gate('response', f'{min(drop.values()):+.2f} dB', all(abs(x) <= 1 for x in drop.values()))
    dc = max(abs(x[0]) for x in pick('dc').values()) + bias
    gate('dc', f'{dc * 1e3:.2f} mV', dc <= 5e-3, worst=f'knobs at {", ".join(f"{w:g}" for w in worst)} (0 left, 1 right), all offsets at 100 uV and adding up')
    margins = pick('loop')
    least = {amp: min((x[0], k, x[1]) for k, x in margins.items() if k[0] == amp) for amp in AMPLIFIERS}
    gate('loop', ', '.join(f'{amp} {x[0]:.0f}' for amp, x in least.items()) + ' degrees', all(x[0] >= 45 for x in least.values()),
         worst='; '.join(f'{amp}: {k[1]}, {k[2]}, crossover {f / 1e6:.2f} MHz' for amp, (_, k, f) in least.items()))
    lamps = pick('lamp')
    share = sorted(x['share'] for x in lamps.values())
    current = [x['current'] for x in lamps.values()]
    gate('lamp', f'{share[0] * 100:.1f} to {share[-1] * 100:.1f} % of the supply', 0.85 <= share[0] and share[-1] <= 0.95 and all(x['error'] < 0.01 for x in lamps.values()),
         nominal=', '.join(f'{k[0]} V {"+" if k[1] > 0 else "-"}{abs(x["share"] * 100):.1f} %' for k, x in lamps.items() if k[2] == 'nominal'),
         linear=f'SUM is within {max(x["error"] for x in lamps.values()) * 100:.2f} % of its ideal value when the lamp lights',
         lamp_current=f'{min(current) * 1e3:.1f} to {max(current) * 1e3:.1f} mA')
    drive = max(abs(x[0] - x[1]) for x in pick('short').values())
    total = max(sum(abs(i) for i in x[:5]) for x in pick('abuse').values())
    each = max(abs(i) for x in pick('abuse').values() for i in x[:5])
    gate('faults', f'1 k {drive ** 2 / v["R11"] * 1e3:.0f} mW; inputs {each * 1e3:.2f} mA each, {total * 1e3:.2f} mA together',
         drive ** 2 / v['R11'] <= R_1206_W and total <= OPA_IN_A and each ** 2 * v['R1'] <= R_0603_W,
         note='An unpowered op amp has no model. The 100 k resistors bound the current into every summing node.')
    lamp_w = max(current) ** 2 * v['R19']
    report |= {'phase margin (degrees)': {' / '.join(k): round(x[0], 1) for k, x in margins.items()},
               'supply current at 12 V (mA)': {**{name: {'+12 V': round(abs(x[0]) * 1e3, 1), '-12 V': round(abs(x[1]) * 1e3, 1)} for (name,), x in pick('supply').items()},
                                                'budget: data sheet maxima, lamp on, OUT shorted at the rail': round((IQ_MAX + max(current) + 12 / 22.1e3 + drive / v['R11']) * 1e3, 1)},
               'lamp resistor (mW)': round(lamp_w * 1e3)}
    return {'gates': {GATES[k][0]: table[GATES[k][0]] for k in GATES}, 'report': report}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if a.check:
        data = json.loads(RESULTS.read_text())
        if data['circuit_sha256'] != circuit_digest():
            print('FAIL the circuit changed after the simulation: run hardware/shared/sim/run.py')
            return 1
        bad = {k: g['status'] for k, g in data['gates'].items() if g['status'] != 'PASS'}
        print(f'FAIL simulation gates {bad}' if bad else f'PASS {len(data["gates"])} recorded simulation gates belong to this circuit')
        return 1 if bad else 0
    try:
        library = model()
    except (OSError, SystemExit) as problem:
        library = None
        print(problem)
    version = re.search(r'ngspice-(\d+)', subprocess.run(['ngspice', '--version'], capture_output=True, text=True).stdout)[1]
    out = {'circuit_sha256': circuit_digest(), 'ngspice': version, 'model': MODEL,
           'model_note': 'The noise generators inside the op amp model are removed for convergence. The LM393B is a switch, the LED and the Schottky diodes are data-sheet fits. 25 C, typical op amp except the offset.',
           **gates(library)}
    RESULTS.write_text(json.dumps(out, indent=2) + '\n')
    for name, g in out['gates'].items():
        print(g['status'], name + ':', g['result'], g.get('worst', ''))
    return 0 if all(g['status'] == 'PASS' for g in out['gates'].values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
