"""Names and signal path printed on the panel. The positions come from layout.py; panel_art.py draws the rest."""
from __future__ import annotations

import layout as L
import panel_art as A

NAMES = {'J6': 'OUT', 'RV6': 'LEVEL'} | {f'J{n}': f'IN {n}' for n in range(1, 6)} | {f'RV{n}': f'MIX {n}' for n in range(1, 6)}
PANEL = A.Panel(
    'mix5', L.PANEL_W, L.PANEL_H,
    [A.Part(r, 'out' if r == 'J6' else 'in', x, y, NAMES[r], L.JACK_BORE_D) for r, (x, y, _) in L.JACKS.items()]
    + [A.Part(r, 'knob', x, y, NAMES[r], L.POT_BORE_D, bipolar=r != 'RV6') for r, (x, y, _) in L.POTS.items()]
    + [A.Part('D3', 'lamp', *L.LAMP['D3'][:2], 'CLIP', L.LAMP_BORE_D, red=True, dy=-3.6)],
    [[f'J{n}', f'RV{n}'] for n in range(1, 6)] + [[f'RV{n}', f'RV{n + 1}'] for n in range(1, 6)] + [['RV6', 'D3'], ['D3', 'J6']])
