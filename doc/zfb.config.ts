import { defineConfig } from "zfb/config";
import { zudoDoc } from "@takazudo/zudo-doc/config";

// The one config file for this project's doc site (@takazudo/zudo-doc). It
// must stay free of `node:*` imports and must not import `circuit.config.ts`
// (epic #1 Config contract, item 4): `zfb.config.ts` is evaluated through
// esbuild with `--platform=neutral`, a graph the circuit config never joins.
const site = zudoDoc({
  siteName: "tzdm-mix5",
  siteUrl: "https://tzdm-mix5.zudolab.dev",
  siteDescription: "Five-input attenuverting mixer for Eurorack 3U with a master level and a clip lamp. Digital design; nothing built or measured.",
  trailingSlash: true,
  // Required by the v1 asset URLs (FOOTPRINT_ASSET_BASE / MODEL_ASSET_BASE
  // in the package are root-absolute) — this already is the default, kept
  // explicit so it is never accidentally changed.
  base: "/",
  // ADR-020: templates set the locale explicitly.
  defaultLocale: "en",
  // Graphite is zudo-doc's default look; the allowlist keeps the other packs out of the build.
  themePack: "graphite",
  themePacks: ["graphite"],
  llmsTxt: true,
  favicon: { svg: "/favicon.svg" },
  metaTags: {
    description: true,
    keywords: false,
    ogImage: false,
    ogSiteName: true,
    twitterCard: "summary",
  },
  cjkFriendly: true,
  dynamicPageTransition: true,
  docHistory: false,
  docSources: [],
  assetViewer: false,
  strictContentBridge: true,
  // These routes exist only for the default docsDir and never inside an
  // archived version directory; this project has no `versions` config, but
  // the prefixes stay explicit so a later version addition does not 404 them.
  defaultLocaleOnlyPrefixes: [
    "/docs/components/",
  ],
  chromeBindingsModule: "./src/chrome-bindings.tsx",
  headerNav: [
    { label: "Project", path: "/docs/project", categoryMatch: "project" },
    { label: "Architecture", path: "/docs/architecture", categoryMatch: "architecture" },
    { label: "Decisions", path: "/docs/decisions", categoryMatch: "decisions" },
    { label: "Verification", path: "/docs/verification", categoryMatch: "verification" },
    {
      label: "Components",
      path: "/docs/components",
      categoryMatch: "components",
    },
  ],
  headerRightItems: [
    { type: "component", component: "theme-toggle" },
    { type: "component", component: "search" },
  ],
  footer: {
    links: [],
    copyright: "Built with zudo-circuit-doc on zudo-doc.",
  },
});

// zfb's source-level `linkValidation` (which zudoDoc() switches on) only sees
// anchor ids written as a literal `id` on an intrinsic element, never the id a
// component such as the generated pages' `<EvidenceAnchor>` renders — so it
// warned "broken link: #fact-…" / "#src-…" for every in-page evidence link
// (#52, #68). The built-HTML scan in `pnpm check:site` (`check:links
// --strict-anchors --strict-broken`) sees rendered ids and checks every page,
// and `resolveMarkdownLinks` still warns on unresolvable `.md` links, so the
// source-level check adds nothing but noise here.
delete site.markdown?.features?.linkValidation;

export default defineConfig(site);
