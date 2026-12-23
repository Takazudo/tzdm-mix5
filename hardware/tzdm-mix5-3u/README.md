# tzdm-mix5-3u

Five-input attenuverting mixer for Eurorack 3U, 6HP. J1 to J5 are IN 1 to IN 5, J6 is OUT. RV1 to RV5 are the MIX knobs, RV6 is LEVEL and D3 is the CLIP lamp. The power header is shrouded. Digital work on physical hold.

- `cad/layout.py` is the only source of the board and panel geometry, including every track and via. After a change, run `/usr/bin/python3 cad/build.py` (KiCad 10.0.9, trimesh) and `python3 cad/width_study.py`, then commit every file they write. `--renders DIR` also writes pictures to look at.
- `cad/panel.py` holds the names on the panel and the signal path of its lines. Positions come from `layout.py`, the look from `hardware/shared/panel/`.
- `cad/tzdm-mix5-3u.kicad_sch` and `.kicad_pro` come from `hardware/shared/gen/`.
- `cad/fab/` holds Gerbers, drill files, the parts list and the placement file for review only. `cad/assembly/` holds the 3D model.
- `test/check.sh` (needs KiCad) covers the rebuild, design rules, nets and copper isolation, and repeats the centre-leak limit with the stray capacitance of the finished tracks. `test/offline.sh` (Python standard library) covers the mechanical fit and the placement limits. All of them include failing mutations. `python3 test/fit.py --report` prints every value.

## Rules for the tracks

`SUM_A` (terminal 3 of every MIX potentiometer) and `SUM_B` (terminal 1) are the sensitive nets.

- They run straight down the front, 5 mm apart, with the amplifiers and their feedback parts in the middle of the column.
- Each input resistor stands at its jack. Its wiper track runs on the rear and crosses `SUM_B` at a right angle.
- The other vertical signals and the supplies run on the front between the two columns, at least 1 mm away from the summing nets.
- The comparator, the lamp resistors and the power entry stay at the lower end.

See the [board page](../../doc/src/content/docs/project/tzdm-mix5-3u/index.mdx) for results and holds, and [shared hardware](../shared/README.md) for the board tools.
