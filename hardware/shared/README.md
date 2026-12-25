# Shared hardware

| Path | Purpose |
| --- | --- |
| `gen/spec.py` | Parts, sheets and nets: the only circuit source |
| `gen/generate.py` | Writes the sheets `power` and `mixer` and the module schematic (`--check` compares) |
| `gen/library.py` | Symbols, footprints and package models (`--check` compares with the receipt; `--sources DIR` rebuilds from checkouts of tzdm-ao, tzdm-osc and tzdm-central in one folder) |
| `gen/verify.py` | ERC and circuit rules (`--mutate` proves that faults are rejected) |
| `gen/board_tools.py` | Board building: part placement on both sides, tracks, vias, ground pour, silk, panel holes, stable save, DRC |
| `panel/` | Panel generator, an unchanged copy from [tzdm-central](https://github.com/Takazudo/tzdm-central/tree/main/panels). `python3 hardware/shared/panel/sync.py --check` compares it. Change it in central, not here |
| `gen/exports.py` | Review Gerbers, parts list, placement file, assembly drawing, layer SVG, render |
| `gen/model_geometry.py` | Jack, potentiometer, lamp, header and cable shapes from their drawings, part envelopes, clearance and conflict helpers, assembly GLB, CAD receipts |
| `sim/network.py` | Linear model of the mixer: gains, offsets, noise, electrical centre |
| `sim/run.py` | Worst cases from `network.py`, then ngspice with the TI op amp model; writes `sim/results.json` |
| `test/test_tools.py` | End-to-end trial of the tools on a throwaway board; also the shortest usage example |

Run with KiCad 10.0.9, `/usr/bin/python3` (for `pcbnew`), numpy 2.5.3 and trimesh 5.2.6. The simulation needs ngspice 42 and numpy.

## Frame and sides

Front view, millimetres, X right, Y down. Board files are shifted by `board_tools.ORIGIN` (100, 100). Jacks, potentiometers
and the lamp are on the front, every other part is on the rear. A jack at rotation 0 has its origin on the barrel axis, the
sleeve pad above it and the tip pad below. A potentiometer has its origin on the shaft axis and its three terminals below. A
rear part mirrors its local Y before it turns, as KiCad stores it: `model_geometry.xform()`.

`model_geometry.placed_features()` gives every body, terminal and cable envelope in board coordinates, with Z as the
height above the front face. `conflicts()` lists the ones that come too close.

Pad 1 of the lamp is the cathode, as in every KiCad LED footprint. The Everlight drawing numbers the leads the other way.

## Simulation

`sim/run.py --check` runs offline and fails when the circuit has changed after the recorded run. The full run downloads
the TI OPAx197 model and checks its hash. TI does not allow the model to be redistributed, so never commit it. The
diodes are data-sheet fits copied from tzdm-ao.

R6 and R7 must stay equal, and so must C3 and C4: `gen/verify.py` checks it.

## Holds

The jack holes come from the maker's drawing; no real jack has been tried in them. The footprint is a copy of the
central one: change it in [tzdm-central](https://github.com/Takazudo/tzdm-central/tree/main/catalog), not here. Nut, washer, knob, terminal and cable bend sizes are trial values.
