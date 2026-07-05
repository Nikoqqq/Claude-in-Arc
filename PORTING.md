# Porting / maintenance guide

This repo tracks Anthropic's official **Claude for Chrome** extension and
re-applies a small, well-contained Arc patch on top of each new version.

## Design principle: layer, don't fork

The official bundles are **never edited** (except one minified surgery, below).
All Arc behavior lives in standalone files, so a version bump is mostly a copy +
a few thin edits.

### The patch surface

**Added files** (`assets/`, hand-written, copied verbatim between versions):
`arc-adapter.js`, `arc-bridge-interceptor.js`, `arc-sidepanel-shim.js`,
`arc-zoom-handler.js`, `claude-panel-injector.js`, `cmd-e-fallback.js`,
`theme-init.js`, `viewport-override.js`.

**Edited files:**

- `manifest.json` — name/description/`version_name`, keep the official `key`
  (preserves the extension ID → native messaging host), drop `update_url`, add
  the `claude-panel-injector.js` + `viewport-override.js` content scripts and the
  `<all_urls>` → `sidepanel.html`/`assets/*`/`public/*` web-accessible block,
  broaden CSP `connect-src` for the embedded panel.
- `service-worker-loader.js` — import `arc-sidepanel-shim.js` **before** the
  official `service-worker.ts-*.js`, then `arc-bridge-interceptor.js`,
  `arc-zoom-handler.js`, `arc-adapter.js`.
- `sidepanel.html` — title → "Claude in Arc", add `theme-init.js` before the
  module script and `cmd-e-fallback.js` before `</body>`.
- `options.html` / `pairing.html` — reference `assets/theme-init.js` before the
  module script (an inline bootstrap would violate the extension-page CSP
  `script-src 'self'`, which allows no inline scripts).
- `sidepanel-*.js` (minified bundle) — **the only bundle surgery**:
  1. prepend a ~690-byte prelude that tracks the active tab host and mirrors the
     `overlayWhitelist` storage key onto `window`;
  2. inject a "View Mode" submenu (Squeeze / Overlay) immediately after the
     official "Language" submenu, reusing that submenu's minified React aliases.

## Updating: the easy way

```bash
python3 tools/update_from_official.py
```

It will (defaulting `--src` to the newest patched build, currently `1.0.77_0`):

1. read the official `key` and copy the **canonical hand-written Arc files** from
   `--src`, and compute the extension ID (`fcoeoabgfenejglbffodgkkbkcdhcgfn`);
   always run with `--src` pointing at the most recent `<version>_0` folder, since
   that's where the latest fixes to the Arc files live;
2. download the latest official CRX, extract it, and create `<version>_0/`;
3. copy the 8 Arc files and apply every edit above;
4. perform the bundle surgery, **auto-detecting** the React aliases from the
   official "Language" submenu (group/trigger/chevron/portal/content/item/check);
5. validate that all manifest references exist and the bundle parses as ESM.

Flags: `--crx path.crx` (use a local CRX), `--src 1.0.77_0` (read the key from a
different build).

## When auto-detection fails

The bundle surgery depends on the official settings menu still containing a
**"Language" submenu** built from the same component shape
(`l.jsxs(Group,{children:[l.jsx(Trigger,{children:l.jsxs("div",{className:"flex items-center gap-2 w-full"…`).
If Anthropic restructures that menu, the script stops with a clear error naming
the missing anchor. To fix:

1. Open the new `sidepanel-*.js` and find `defaultMessage:"Language"`.
2. Identify the seven minified aliases around it (the menu-group wrapper, submenu
   trigger, the trailing chevron icon, the submenu portal + content, the menu
   item, and the check icon).
3. Update the regexes / alias capture in `patch_sidepanel_bundle()` in
   `tools/update_from_official.py`, or hand-edit the bundle following the same
   structure used in `1.0.77_0/assets/sidepanel-*.js`.

The injected View Mode block is plain data — only the alias names change between
versions.

## Verifying a build

```bash
# every manifest-referenced asset exists, JSON valid, SW imports resolve:
python3 tools/update_from_official.py --crx <already-downloaded>.crx   # re-runs validation
# or load 1.0.77_0/ unpacked at arc://extensions and toggle with Cmd/Ctrl+E.
```
