#!/usr/bin/env python3
"""Copies of the panel generator in the modules, standard library only.

In tzdm-central:   python3 panels/sync.py <module checkout>/hardware/shared/panel ...     write the copy and its SOURCE.json
In a module:       python3 hardware/shared/panel/sync.py --check                          the copy is unchanged

Commit panels/ in central first: SOURCE.json names the commit that the copy was taken from.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FILES = ('panel_art.py', 'sync.py', 'assets/jost-600.ttf', 'assets/jost-700.ttf', 'assets/OFL.txt', 'assets/panel-logo.svg')


def hashes(folder: Path) -> dict[str, str]:
    return {f: hashlib.sha256((folder / f).read_bytes()).hexdigest() if (folder / f).is_file() else 'missing' for f in FILES}


def check(folder: Path = HERE) -> None:
    want = json.loads((folder / 'SOURCE.json').read_text())
    if wrong := [f for f, h in hashes(folder).items() if want['files'].get(f) != h]:
        raise SystemExit(f'FAIL the panel generator differs from tzdm-central {want["commit"][:7]}: {", ".join(wrong)}. Change it in tzdm-central, then copy it again')
    print(f'PASS panel generator is the copy of tzdm-central {want["commit"][:7]}')


def copy(targets: list[str]) -> None:
    git = lambda *args: subprocess.run(['git', '-C', str(HERE), *args], check=True, capture_output=True, text=True).stdout.strip()
    if git('status', '--porcelain', '--', '.'):
        raise SystemExit('FAIL commit panels/ first')
    source = {'repository': 'Takazudo/tzdm-central', 'path': 'panels', 'commit': git('log', '-1', '--format=%H', '--', '.'), 'files': hashes(HERE)}
    for target in map(Path, targets):
        for f in FILES:
            (target / f).parent.mkdir(parents=True, exist_ok=True)
            (target / f).write_bytes((HERE / f).read_bytes())
        (target / 'SOURCE.json').write_text(json.dumps(source, indent=2) + '\n')
        check(target)


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        check()
    elif sys.argv[1:] and not sys.argv[1].startswith('-'):
        copy(sys.argv[1:])
    else:
        raise SystemExit(__doc__)
