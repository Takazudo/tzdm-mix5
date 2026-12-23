# Agent instructions

Read [circuit/WORKFLOW.md](circuit/WORKFLOW.md) first. It is the canonical workflow for this circuit project; this file only points to it.

- Exact-component evidence lives in the owner bundles under `.claude/skills/component-*/`, indexed by `.claude/skills/component-spec-audit/references/inventory.json`. Cross-component rules live in `.claude/skills/circuit-spec-integration/references/rules.json`.
- Run `pnpm circuit:check` before editing and again after.
- Never hand-edit the generated pages under `doc/src/content/docs/components/`; change the evidence and run `pnpm circuit:generate`.

## Look at tzdm-central first

[Takazudo/tzdm-central](https://github.com/Takazudo/tzdm-central) is the hub of all tzdm modules ([site](https://tzdm.zudolab.dev/docs/project/)). Read there before you change something that other modules share:

- [Shared parts](https://tzdm.zudolab.dev/docs/project/catalog/), before choosing a part. Central holds the master record of every part that several modules use.
- [Shared circuits](https://tzdm.zudolab.dev/docs/architecture/shared-circuits/), [dimensions](https://tzdm.zudolab.dev/docs/architecture/dimensions/) and [common rules](https://tzdm.zudolab.dev/docs/architecture/rules/).
- [Holds](https://tzdm.zudolab.dev/docs/verification/holds/) and [bench tests](https://tzdm.zudolab.dev/docs/verification/bench/) of all modules.

`circuit/jacks.json` says what each jack accepts or gives. Change it with the circuit. The `signals` job in GitHub compares it with all other modules and simulates patches with them; [how to run it here](https://github.com/Takazudo/tzdm-central/blob/main/signals/README.md).

`node circuit/checks/central-parts.mjs` compares this repository's copies of shared part records with the central commit in `circuit/central-parts.json`. Change a shared fact in central first, then here, then run it with `--update <central checkout>`. Do not edit the lock file by hand, except for the reason of a deviation. The script is an identical copy of `catalog/central-parts.mjs` in central.
