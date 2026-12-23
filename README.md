# tzdm-mix5

**Look at [tzdm-central](https://github.com/Takazudo/tzdm-central#readme) first.** It has the index of all tzdm modules, the shared parts and circuits, the common dimensions and rules, and the combined holds. This repository holds only what belongs to tzdm-mix5.

Five-input attenuverting mixer for Eurorack 3U, 6HP, from Takazudo Modular (tzdm). Each input has a knob from −1 through 0 to +1. A LEVEL knob sets the output, and a red lamp shows clipping.

The digital design is complete: circuit, simulation, part evidence, board, panel and 3D model. The module is on physical hold: nothing is ordered, built or measured.

- [Documentation site with 3D viewer](https://tzdm-mix5.zudolab.dev/) ([source](doc/src/content/docs/project/index.mdx), [deployment](circuit/WORKFLOW.md#deployment))
- [Board and panel](hardware/tzdm-mix5-3u/README.md)
- [Shared hardware and tools](hardware/shared/README.md)
- [Workflow](circuit/WORKFLOW.md)

```sh
pnpm install
pnpm dev                       # documentation site
bash verification/validate.sh  # offline checks
bash verification/kicad.sh     # KiCad 10.0.9 checks
python3 hardware/shared/sim/run.py  # simulation: ngspice 42 and numpy, downloads the TI model
node verification/browser.mjs  # 3D viewer and page screenshots, after pnpm build; needs Playwright
```
