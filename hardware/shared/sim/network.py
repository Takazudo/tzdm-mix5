"""Linear model of the mixer sheet, built from gen/spec.py (needs numpy).

Op amps have the data sheet's typical gain-bandwidth product and open-loop gain. It answers the questions that take many
knob and tolerance combinations or that the TI model cannot answer here: worst cases, DC offset and noise.
"""
from __future__ import annotations

import math
import re

import numpy as np

import spec

GBW, AOL = 10e6, 1e6                       # OPA4197, SBOS737: 10 MHz typical, 120 dB minimum
EN_WHITE, EN_FLICKER = 21.36e-18, 8.889e-15  # V2/Hz and V2: fits the 5.5 nV at 1 kHz and 10.5 nV at 100 Hz of SBOS737
IN = 1.5e-15                               # A per root Hz
KT4 = 4 * 1.380649e-23 * 298.15
CHANNELS = spec.CHANNELS


def value(text: str) -> float:
    number, unit = re.match(r'([\d.]+)([pnukM]?)', text).groups()
    return float(number) * {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'k': 1e3, 'M': 1e6, '': 1}[unit]


def values() -> dict[str, float]:
    """{reference: ohm or farad} of every resistor, capacitor and potentiometer of the mixer sheet."""
    return {r: value(p['value']) for r, p in spec.placed().items() if re.match(r'(R|C|RV)\d', r)}


class Network:
    """knobs: {RVn: 0 (counter-clockwise) to 1}; end: resistance left at both ends of a track, relative to it."""

    def __init__(self, knobs: dict[str, float], overrides: dict[str, float] | None = None, end: float = 0.0, stray=()):
        v = values() | (overrides or {})
        nets = {k: n for k, n in spec.nets().items() if n and not n.startswith('/power/')}
        ground = {spec.GND, spec.VCC, spec.VEE, *(f'/mixer/IN{n}' for n in CHANNELS)}     # sources and supplies are AC ground
        self.inputs = {f'/mixer/IN{n}': n for n in CHANNELS}
        self.r, self.c, self.amps = [], [], []
        for ref, p in spec.placed().items():
            if p['sheet'] != 'mixer':
                continue
            at = lambda pin: nets.get((ref, pin))
            if ref.startswith('RV'):
                x = end + (1 - 2 * end) * knobs.get(ref, 0.5)
                self.r += [(at('1'), at('2'), max(v[ref] * x, 0.01)), (at('2'), at('3'), max(v[ref] * (1 - x), 0.01))]
            elif re.match(r'R\d', ref):
                self.r.append((at('1'), at('2'), v[ref]))
            elif re.match(r'C\d', ref):
                self.c.append((at('1'), at('2'), v[ref]))
            elif p['MPN'] == 'OPA4197IPWR':
                self.amps = [(at(o), at(i), at(q)) for o, i, q in spec.OPAMP.values()]
        self.c += list(stray)
        used = {n for a, z, _ in (*self.r, *self.c) for n in (a, z)} | {n for amp in self.amps for n in amp}
        self.index = {n: i for i, n in enumerate(sorted(used - ground))}

    def _matrix(self, f: float):
        """Admittances with every op amp output row replaced by its gain equation, and the couplings to the inputs."""
        n, s = len(self.index), 2j * math.pi * f
        g, b = np.zeros((n, n), complex), np.zeros((n, len(CHANNELS)), complex)
        for a, z, y in [*((a, z, 1 / r) for a, z, r in self.r), *((a, z, s * c) for a, z, c in self.c)]:
            for one, two in ((a, z), (z, a)):
                if one in self.index:
                    g[self.index[one], self.index[one]] += y
                    if two in self.index:
                        g[self.index[one], self.index[two]] -= y
                    elif two in self.inputs:
                        b[self.index[one], self.inputs[two] - 1] += y
        gain = AOL / (1 + 1j * f * AOL / GBW)
        for out, inv, non in self.amps:
            row = self.index[out]
            g[row], b[row] = 0, 0
            g[row, row] = 1
            g[row, self.index[inv]] += gain
            if non in self.index:
                g[row, self.index[non]] -= gain
        return g, b, gain

    def gains(self, f: float, net: str = 'OUT') -> np.ndarray:
        """Complex gain from each input jack to a net."""
        g, b, _ = self._matrix(f)
        return np.linalg.solve(g, b)[self.index[f'/mixer/{net}']]

    def offset_gains(self, net: str = 'OUT') -> np.ndarray:
        """DC gain from the input offset of each op amp to a net."""
        g, _, gain = self._matrix(0.0)
        rhs = np.zeros((len(self.index), len(self.amps)), complex)
        for k, (out, _, _) in enumerate(self.amps):
            rhs[self.index[out], k] = gain
        return np.linalg.solve(g, rhs)[self.index[f'/mixer/{net}']].real

    def noise(self, low=20.0, high=20e3, points=120, net='OUT') -> float:
        """RMS volts: resistor noise, op amp voltage and current noise."""
        freqs, density = np.geomspace(low, high, points), []
        for f in freqs:
            g, _, gain = self._matrix(f)
            pick = np.zeros(len(self.index), complex)
            pick[self.index[f'/mixer/{net}']] = 1
            to = np.linalg.solve(g.T, pick)          # volts at the net for one ampere into each node
            # The rows of op amp outputs hold gain equations, so a current into an output does nothing.
            outputs = {out for out, _, _ in self.amps}
            h = lambda node: 0 if node not in self.index or node in outputs else to[self.index[node]]
            total = sum(KT4 / r * abs(h(a) - h(z)) ** 2 for a, z, r in self.r)
            for out, inv, non in self.amps:
                total += abs(to[self.index[out]] * gain) ** 2 * (EN_WHITE + EN_FLICKER / f) + IN ** 2 * (abs(h(inv)) ** 2 + abs(h(non)) ** 2)
            density.append(total)
        return math.sqrt(np.trapezoid(density, freqs))


def knobs(positions, level=1.0) -> dict[str, float]:
    return {**{f'RV{n}': x for n, x in zip(CHANNELS, positions)}, 'RV6': level}


def centre(level=1.0, **kw) -> float:
    """Position of knob 1 where input 1 cancels at DC while the others stand at one half."""
    at = lambda x: Network(knobs([x, .5, .5, .5, .5], level), **kw).gains(0.0)[0].real
    low, high = 0.4, 0.6
    for _ in range(50):
        middle = (low + high) / 2
        low, high = (middle, high) if at(middle) < 0 else (low, middle)
    return (low + high) / 2
