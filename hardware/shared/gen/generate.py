#!/usr/bin/env python3
"""Write the sheets and the schematic project. --check rejects drift."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402
from core import Symbol, render  # noqa: E402

REPO = HERE.parents[2]


def project_files(variant: str) -> dict[str, str]:
    def table(kind, suffix):
        uri = '${KIPRJMOD}/../../shared/lib/' + spec.LIB + suffix
        return f'({kind}\n  (version 7)\n  (lib (name "{spec.LIB}") (type "KiCad") (uri "{uri}") (options "") (descr "Shared library"))\n)\n'
    pro = {'meta': {'filename': f'{variant}.kicad_pro', 'version': 3}, 'sheets': [], 'text_variables': {},
           'erc': {'erc_exclusions': []}}
    cad = f'hardware/{variant}/cad'
    return {f'{cad}/{variant}.kicad_pro': json.dumps(pro, indent=2) + '\n',
            f'{cad}/sym-lib-table': table('sym_lib_table', '.kicad_sym'),
            f'{cad}/fp-lib-table': table('fp_lib_table', '.pretty')}


def files() -> dict[str, str]:
    text = (HERE.parent / 'lib' / f'{spec.LIB}.kicad_sym').read_text()
    library = {name: Symbol.load(text, spec.LIB, name) for name in {p.symbol for s in spec.SHEETS for p in s.parts}}
    rendered = render(spec.SHEETS, 'Draft for review. Physical hold, see the verification page.', library, spec.GLOBAL,
                      spec.VARIANTS, '../../shared')
    out = {f'hardware/shared/{s.name}.kicad_sch': rendered[f'child:{s.name}'] for s in spec.SHEETS}
    for v in spec.VARIANTS:
        out[f'hardware/{v}/cad/{v}.kicad_sch'] = rendered[f'root:{v}']
        out |= project_files(v)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    generated = files()
    if a.check:
        drift = [k for k, v in generated.items() if not (REPO / k).exists() or (REPO / k).read_text() != v]
        for k in drift:
            print('DRIFT', k)
        if not drift:
            print(f'PASS {len(generated)} schematic files match the generator')
        return 1 if drift else 0
    for k, v in generated.items():
        (REPO / k).parent.mkdir(parents=True, exist_ok=True)
        (REPO / k).write_text(v)
    print(f'{len(generated)} files written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
