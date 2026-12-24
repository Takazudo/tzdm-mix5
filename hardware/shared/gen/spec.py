"""The circuit: one mixer sheet and one power entry sheet, placed on one board.

This is the only maintained electrical source. Every pin of every part is listed; None is a deliberate no-connect.
Orderable identities live here once; the evidence for them is in the component owner bundles.
"""
from __future__ import annotations

from core import Instance, Part, Sheet, designator

LIB = 'tzdm-mix5'
JACK_FP, POT_FP, LAMP_FP = 'Jack_3.5mm_QingPu_WQP518MA', 'PTV09A-4020F', 'LED_D3.0mm_Everlight_204-10SURD'
HEADER_FP = 'IDC-Header_2x05_XUNPU_Vertical'
FRONT = (JACK_FP, POT_FP, LAMP_FP)                      # panel parts; everything else is on the rear
THROUGH_HOLE = (*FRONT, HEADER_FP)                     # soldered by hand, not in the placement file
GND, VCC, VEE = 'GND', 'VCC', 'VEE'
GLOBAL = (GND, VCC, VEE)
CHANNELS = (1, 2, 3, 4, 5)
JACKS = {**{f'J{n}': f'IN {n}' for n in CHANNELS}, 'J6': 'OUT'}
POTS = {**{f'RV{n}': f'MIX {n}' for n in CHANNELS}, 'RV6': 'LEVEL'}

_R, _C = 'R_0603_1608Metric', 'C_0603_1608Metric'
# kind: (symbol, prefix, value, footprint, MPN, manufacturer, LCSC code; empty = none)
LINES = {
    'jack': ('WQP518MA', 'J', 'WQP518MA', JACK_FP, 'WQP518MA', 'Qingpu', ''),
    'pot': ('PTV09A', 'RV', '100k linear', POT_FP, 'PTV09A-4025F-B104', 'Bourns', 'C5830005'),
    # Zero in the middle, so with a centre click: https://tzdm.zudolab.dev/docs/architecture/rules/
    'click pot': ('PTV09A', 'RV', '100k linear', POT_FP, 'PTV09A-4225F-B104', 'Bourns', 'C5848796'),
    'lamp': ('LED', 'D', 'red 3 mm', LAMP_FP, '204-10SURD/S530-A3', 'Everlight', 'C99772'),
    'opamp': ('OPA4197IPWR', 'U', 'OPA4197IPWR', 'TSSOP-14_4.4x5mm_P0.65mm', 'OPA4197IPWR', 'Texas Instruments', 'C2057327'),
    'comparator': ('LM393BIPWR', 'U', 'LM393BIPWR', 'TSSOP-8_4.4x3mm_P0.65mm', 'LM393BIPWR', 'Texas Instruments', 'C2869777'),
    'schottky': ('D_Schottky', 'D', 'SS14', 'D_SMA', 'SS14-E3/61T', 'Vishay', 'C47460'),
    'fuse': ('Polyfuse', 'F', '160mA 30V PTC', 'R_1206_3216Metric', '1206L016WR', 'Littelfuse', 'C151161'),
    'header': ('Conn_02x05_Odd_Even', 'P', 'IDC2.54-01-05PZS', HEADER_FP, 'IDC2.54-01-05PZS', 'XUNPU', 'C7501626'),
    '4.7k': ('R', 'R', '4.7k 1%', _R, 'RC0603FR-074K7L', 'YAGEO', 'C99782'),
    '8.2k': ('R', 'R', '8.2k 1%', _R, 'RC0603FR-078K2L', 'YAGEO', 'C114637'),
    '10k': ('R', 'R', '10k 1%', _R, 'RC0603FR-0710KL', 'YAGEO', 'C98220'),
    '12.1k': ('R', 'R', '12.1k 1%', _R, 'RC0603FR-0712K1L', 'YAGEO', 'C123417'),
    '40k': ('R', 'R', '40k 0.1%', _R, 'RT0603BRD0740KL', 'YAGEO', 'C861392'),
    '100k': ('R', 'R', '100k 1%', _R, 'RC0603FR-07100KL', 'YAGEO', 'C14675'),
    '107k': ('R', 'R', '107k 1%', _R, 'RC0603FR-07107KL', 'YAGEO', 'C245894'),
    '1M': ('R', 'R', '1M 1%', _R, 'RC0603FR-071ML', 'YAGEO', 'C105578'),
    '1k': ('R', 'R', '1k 1%', 'R_1206_3216Metric', 'RC1206FR-071KL', 'YAGEO', 'C131398'),
    '22p': ('C', 'C', '22p 50V C0G', _C, 'CC0603JRNPO9BN220', 'YAGEO', 'C105620'),
    '1n': ('C', 'C', '1n 50V C0G', _C, 'CL10C102JB8NNNC', 'Samsung Electro-Mechanics', 'C163508'),
    '100n': ('C', 'C', '100n 50V X7R', _C, 'CC0603KRX7R9BB104', 'YAGEO', 'C14663'),
    '10u': ('C', 'C', '10u 50V X5R', 'C_1206_3216Metric', 'CL31A106KBHNNNE', 'Samsung Electro-Mechanics', 'C13585'),
}


def _part(kind: str, ordinal: int, column: float, row: float, pins: dict[str, str | None], role: str, unit: int = 1) -> Part:
    symbol, prefix, value, fp, mpn, maker, lcsc = LINES[kind]
    return Part(symbol, prefix, ordinal, round(38.1 + 50.8 * column, 4), round(38.1 + 45.72 * row, 4), pins, value, f'{LIB}:{fp}',
                {'MPN': mpn, 'Manufacturer': maker, 'LCSC': lcsc, 'Role': role}, unit)


def _flag(ordinal: int, column: float, row: float, net: str) -> Part:
    return Part('PWR_FLAG', '#FLG', ordinal, round(38.1 + 50.8 * column, 4), round(38.1 + 45.72 * row, 4), {'1': net}, 'PWR_FLAG', flag=True)


def _power() -> Sheet:
    pins = {'1': 'NEG_RAW', '2': 'NEG_RAW', **{str(n): GND for n in range(3, 9)}, '9': 'POS_RAW', '10': 'POS_RAW'}
    return Sheet('power', 'Power entry', (
        _part('header', 1, 0, 1, pins, 'Eurorack 10-pin: 1-2 -12 V (red stripe), 3-8 GND, 9-10 +12 V'),
        _part('schottky', 1, 1.5, 0, {'1': 'POS_D', '2': 'POS_RAW'}, '+12 V reverse polarity'),
        _part('fuse', 1, 2.5, 0, {'1': 'POS_D', '2': VCC}, '+12 V resettable fuse'),
        _part('10u', 1, 3.5, 0, {'1': VCC, '2': GND}, 'VCC bulk'),
        _part('schottky', 2, 1.5, 1.5, {'1': 'NEG_RAW', '2': 'NEG_D'}, '-12 V reverse polarity'),
        _part('fuse', 2, 2.5, 1.5, {'1': 'NEG_D', '2': VEE}, '-12 V resettable fuse'),
        _part('10u', 2, 3.5, 1.5, {'1': GND, '2': VEE}, 'VEE bulk'),
        *(_flag(n, n - 0.5, 3, net) for n, net in enumerate((GND, VCC, VEE), 1))))


# Sections as (output, inverting, non-inverting) pins
OPAMP = {1: ('1', '2', '3'), 2: ('7', '6', '5'), 3: ('8', '9', '10'), 4: ('14', '13', '12')}
COMPARATOR = {1: ('1', '2', '3'), 2: ('7', '6', '5')}


def _mixer() -> Sheet:
    def section(kind, ref, unit, column, row, out, inv, non, role):
        o, i, p = (OPAMP if kind == 'opamp' else COMPARATOR)[unit]
        return _part(kind, ref, column, row, {o: out, i: inv, p: non}, role, unit)

    def channel(n):
        row = n - 1
        # Clockwise turns the current into SUM_A, which is inverted twice; counter-clockwise into SUM_B, inverted once.
        return (_part('jack', n, 0, row, {'T': f'IN{n}', 'S': GND, 'TN': GND}, f'IN {n}; the switch contact grounds an unpatched input'),
                _part('100k', n, 0.9, row, {'1': f'IN{n}', '2': f'WIPER{n}'}, f'IN {n} input resistor'),
                _part('click pot', n, 1.8, row, {'1': 'SUM_B', '2': f'WIPER{n}', '3': 'SUM_A', '4': GND, '5': GND}, f'MIX {n}'))
    quad, window = 'two summing stages and the output driver', 'clip window comparator'
    return Sheet('mixer', 'Five inputs, two summing nodes, level, output and clip lamp', (
        *(p for n in CHANNELS for p in channel(n)),
        section('opamp', 1, 1, 3.3, 0, 'SUM_A_OUT', 'SUM_A', GND, quad),
        _part('40k', 6, 4.1, 0, {'1': 'SUM_A_OUT', '2': 'SUM_A'}, 'feedback of amplifier A; equal to R7'),
        _part('22p', 3, 4.7, 0, {'1': 'SUM_A_OUT', '2': 'SUM_A'}, 'feedback of amplifier A; equal to C4'),
        _part('40k', 7, 5.3, 0, {'1': 'SUM_A_OUT', '2': 'SUM_B'}, 'transfer from A to B; equal to R6'),
        _part('22p', 4, 5.9, 0, {'1': 'SUM_A_OUT', '2': 'SUM_B'}, 'transfer from A to B; equal to C3'),
        section('opamp', 1, 2, 3.3, 1, 'SUM', 'SUM_B', GND, quad),
        _part('107k', 8, 4.1, 1, {'1': 'SUM', '2': 'SUM_B'}, 'feedback of amplifier B; sets the gain with the input resistors'),
        _part('22p', 5, 4.7, 1, {'1': 'SUM', '2': 'SUM_B'}, 'feedback of amplifier B'),
        _part('pot', 6, 5.4, 1, {'1': GND, '2': 'LEVEL', '3': 'SUM', '4': GND, '5': GND}, 'LEVEL'),
        _part('1M', 9, 3.3, 2, {'1': 'LEVEL', '2': GND}, 'output amplifier bias if the LEVEL wiper opens'),
        _part('4.7k', 10, 3.8, 2, {'1': 'LEVEL', '2': 'LEVEL_IN'}, 'output amplifier input series'),
        section('opamp', 1, 3, 4.5, 2, 'DRIVE', 'SENSE_OUT', 'LEVEL_IN', quad),
        _part('1n', 6, 5.1, 2, {'1': 'DRIVE', '2': 'SENSE_OUT'}, 'OUT loop compensation'),
        _part('1k', 11, 5.7, 2, {'1': 'DRIVE', '2': 'OUT'}, 'OUT short protection'),
        _part('10k', 12, 6.2, 2, {'1': 'OUT', '2': 'SENSE_OUT'}, 'OUT feedback from the jack'),
        _part('jack', 6, 6.9, 2, {'T': 'OUT', 'S': GND, 'TN': None}, 'OUT'),
        _part('100k', 13, 3.3, 3, {'1': 'SUM', '2': 'CLIP'}, 'clip sense divider, before LEVEL'),
        _part('100k', 14, 3.8, 3, {'1': 'CLIP', '2': GND}, 'clip sense divider'),
        _part('12.1k', 15, 3.3, 4, {'1': VCC, '2': 'CLIP_HI'}, 'upper clip threshold'),
        _part('10k', 16, 3.8, 4, {'1': 'CLIP_HI', '2': GND}, 'upper clip threshold'),
        _part('12.1k', 17, 4.3, 4, {'1': VEE, '2': 'CLIP_LO'}, 'lower clip threshold'),
        _part('10k', 18, 4.8, 4, {'1': 'CLIP_LO', '2': GND}, 'lower clip threshold'),
        section('comparator', 2, 1, 4.5, 3, 'LAMP_K', 'CLIP', 'CLIP_HI', window),
        section('comparator', 2, 2, 5.4, 3, 'LAMP_K', 'CLIP_LO', 'CLIP', window),
        _part('8.2k', 19, 6.2, 3, {'1': VCC, '2': 'LAMP_A'}, 'clip lamp current, rail to rail'),
        _part('lamp', 3, 6.9, 3, {'1': 'LAMP_K', '2': 'LAMP_A'}, 'CLIP lamp'),
        section('opamp', 1, 4, 5.4, 4, 'PARK', 'PARK', GND, quad),
        _part('opamp', 1, 0, 5, {'4': VCC, '11': VEE}, quad, 5),
        _part('100n', 7, 0.6, 5, {'1': VCC, '2': GND}, 'VCC decoupling of U1'),
        _part('100n', 8, 1.1, 5, {'1': GND, '2': VEE}, 'VEE decoupling of U1'),
        _part('comparator', 2, 1.8, 5, {'8': VCC, '4': VEE}, window, 3),
        _part('100n', 9, 2.4, 5, {'1': VCC, '2': GND}, 'VCC decoupling of U2'),
        _part('100n', 10, 2.9, 5, {'1': GND, '2': VEE}, 'VEE decoupling of U2')))


SHEETS = (_power(), _mixer())
VARIANT = 'tzdm-mix5-3u'
VARIANTS = {VARIANT: (f'{VARIANT}: five-input attenuverting mixer', tuple(Instance(s, s, {}, {}) for s in ('power', 'mixer')))}


def _parts(variant: str):
    sheets = {s.name: s for s in SHEETS}
    return [(designator(p, inst), inst, p) for inst in VARIANTS[variant][1] for p in sheets[inst.sheet].parts if not p.flag]


def placed(variant: str = VARIANT) -> dict[str, dict]:
    """{reference: {kind fields}} of every part with a footprint, for the board, the parts list and the checks."""
    return {ref: dict(value=p.value, footprint=p.footprint.split(':')[1], sheet=inst.sheet, **p.attributes) for ref, inst, p in _parts(variant)}


def nets(variant: str = VARIANT) -> dict[tuple[str, str], str | None]:
    """(reference, pin) to KiCad net name; None is unconnected."""
    return {(ref, pin): net if net is None or net in GLOBAL else f'/{inst.name}/{net}' for ref, inst, p in _parts(variant) for pin, net in p.pins.items()}
