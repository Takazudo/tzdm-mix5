---
name: component-hoauc-hycw-pj301cm-146b
description: "Resolve the exact HOAUC HYCW-PJ301CM-146B 3.5 mm panel jack (PJ-301CM, LCSC C56407603): identity, order codes, pins, limits, project nets and open checks. Use whenever this jack, its footprint, a substitution or bring-up is relevant."
---

# HOAUC HYCW-PJ301CM-146B: evidence owner

Run `pnpm circuit:check`, read every local JSON record, and cite fact and source IDs with their conditions and locators. Keep `SOURCE UNAVAILABLE`, `UNSOURCED` and `NEEDS BENCH` as they are; never replace evidence for the exact order code with memory, family data or a same-name part of another maker.

The shared facts are copies of the master record in [tzdm-central](https://github.com/Takazudo/tzdm-central). Change them there first.

## Human component reference

- [rec-hycw-pj301cm-146b](/docs/components/records/hycw-pj301cm-146b/): HOAUC HYCW-PJ301CM-146B (3.5 mm mono panel jack with switch, threaded bushing, 3 PCB terminals (THT))

See the [component catalog](/docs/components/catalog/) and [cross-component rules](/docs/components/integration/). The generated pages show only records selected in `circuit/publication/selection.json`; these JSON files remain the evidence source.

## Open review points

- The owner chose this jack on 2026-12-25 in place of the Qingpu WQP518MA, which JLCPCB could not supply. **The two do not share a footprint:** the terminals differ by 0.1 to 0.4 mm.
- The drawing is a copy on the distributor host and names the part PJ-301CM. Identity, pins and sizes stay open until one real jack has been measured.
- The symbol and footprint are copies of the masters in tzdm-central; `hardware/shared/gen/library.py` takes them at a fixed commit. The model comes from `hardware/shared/gen/model_geometry.py`.
