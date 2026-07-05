# Claude in Arc — Audit (v0.3 / official 1.0.77)

> **Provenance:** this audit was written against the EthanPany `update-official-1.0.77`
> build. This repo ships the giannisanni line of the Arc runtime files (interceptor
> v0.5.x), which shares the same architecture but has evolved further; treat file-level
> details below as v0.3-era reference.

A multi-agent audit was run over the patch while re-basing onto official 1.0.77.
Every finding below was independently, adversarially verified against the actual
code (26 findings confirmed). Status reflects what shipped in `1.0.77_0/`.

## 1. Port correctness — GREEN

The 1.0.77 re-base loads cleanly. All verified:

- Every hashed official asset referenced by `manifest.json`
  (`content-script.ts-loader-DKJzsl7H.js`, `accessibility-tree.js-CCweLwU2.js`,
  `agent-visual-indicator.js-CW8zgsee.js`, `onboarding-prompts-CWLEgoC0.js`,
  `content-script.ts-zjy42LA0.js`) exists in `assets/`.
- `service-worker-loader.js` imports `arc-sidepanel-shim.js` **before** the
  official `service-worker.ts-VqkQnN68.js`, then the three post-shims — correct
  order (the shim must install the `sidePanel`/`tabGroups` polyfills before
  official code references them).
- 1.0.77 opens the panel via `sidePanel.setOptions` + `sidePanel.open`, both
  intercepted by the shim polyfill. No new uncovered panel-open path.
- `web_accessible_resources` exposes `sidepanel.html`, `assets/*`, `public/*` to
  `<all_urls>` — sufficient for the injected iframe. No stale 1.0.66 hashes
  remain.

## 2. Arc tab-management — FIXED

**Root cause (confirmed):** `arc-sidepanel-shim.js` stubbed `chrome.tabs.group`
to return `-1`, which is exactly `chrome.tabGroups.TAB_GROUP_ID_NONE`. The
official `groupTabInOwnWindow` stores that as `chromeGroupId`, so every group the
agent created was tagged "no group". Downstream:

- `chrome.tabs.query({groupId:-1})` returns Arc's *ungrouped* tabs → corrupts the
  agent's session tab list;
- service-worker indicator handlers short-circuit on `TAB_GROUP_ID_NONE`;
- `tabGroups.update` was a no-op, so agent status colors/titles never rendered.

Aggravating: the 1.0.77 polyfill was **byte-identical** to 1.0.66 despite 1.0.77
adding ~30 new `tabGroups.*` call sites.

**Fix shipped:** a synthetic in-memory registry in `arc-sidepanel-shim.js`
(`_groupTabs`/`_tabGroup`/`_groupMeta`):

- `tabs.group` allocates **positive** ids (never `-1`) and records membership;
- `tabs.query`/`tabs.get` reflect the synthetic `groupId` back, and a
  `query({groupId})` is answered from the registry instead of returning `[]`;
- `tabGroups.get` throws for unknown ids (like the native API, so the official
  `group_gone` recovery works); `update`/`query`/`move` are registry-backed;
- group event listeners are no-op stubs.

> Note: this makes grouping *correct and non-corrupting*. Visually surfacing
> these as real Arc **Folders/Spaces** is not possible (Arc exposes no such API
> to extensions) — see `ROADMAP.md` for what's feasible instead.

## 2b. Computer-use input (click / type / scroll) — FIXED

**Empirically diagnosed in a live Arc instance** (not inferred). Driving Arc
through the official Claude-for-Chrome bridge, a `left_click` returns verbatim:

> `Action "left_click" requires the Chrome Debugger Protocol which is not available in Arc. Supported actions via the Arc interceptor: screenshot.`

**Root cause:** the official extension performs *every* `computer` action —
clicks, typing, scrolling, **and** its screenshots — over the Chrome DevTools
Protocol (`chrome.debugger` → `Input.dispatchMouseEvent` / `Page.captureScreenshot`,
in `mcpPermissions-*.js`). **Arc does not expose `chrome.debugger`/CDP to
extensions at all.** Screenshots survive only because they fall back to
`chrome.tabs.captureVisibleTab` (no debugger needed); the agent's screenshot
action itself never calls `captureVisibleTab` (0 references) — it's CDP. So the
observable symptom is exactly "screenshot works, nothing else does." (The same
root cause makes the MCP `javascript_tool` time out — it uses CDP
`Runtime.evaluate`.)

Confirmed reachable alternative: **`chrome.scripting.executeScript` *does* work
in Arc** (verified live — `get_page_text` round-trips through it).

**Fix shipped** (`arc-bridge-interceptor.js` → `0.3.0`): the `computer` handler
no longer rejects input. It synthesizes DOM events via `executeScript` (MAIN
world) — `left_click` / `right_click` / `double_click` / `triple_click`,
`hover`, `left_click_drag`, `type`, `key`, `scroll`, `mouse_move`. Screenshot
coordinates (device px from `captureVisibleTab`) are divided by
`devicePixelRatio` and resolved with `document.elementFromPoint`; clicks fire a
full pointer+mouse sequence, typing uses the native value setter + `InputEvent`
(React-compatible), `key` maps named keys and submits forms on Enter, `scroll`
walks to the nearest scrollable ancestor.

> **Known ceiling (inherent, not a bug):** synthetic events carry
> `isTrusted=false` and run in the page's DOM only. They cannot drive *native
> browser UI* — the OS file picker, native `<select>` popups, `alert()`/`confirm`
> dialogs — or reach **cross-origin child iframes**. A small set of sites that
> hard-gate on `isTrusted` may ignore them. For ordinary links, buttons, inputs,
> and menus it behaves like a real click. This is the maximum achievable without
> CDP; a full fix would require Arc to expose `chrome.debugger`.
>
> **Validation status:** the two load-bearing facts (no CDP in Arc; `executeScript`
> works in Arc) are confirmed live. End-to-end synthetic clicking in the loaded
> build is pending a manual smoke-test in Arc (the harness here can't load the
> unpacked build or run non-CDP custom JS in Arc to self-drive it).

## 3. Bugs

| ID | Sev | File | Status |
|----|-----|------|--------|
| B1 | P0 | `arc-adapter.js` | **Fixed** — `execute_script` origin gate used `startsWith('https://claude.ai')` (matches `claude.ai.attacker.com`). Now exact-origin via `URL`. `world` pinned to `ISOLATED`. |
| B3 | P1 | `claude-panel-injector.js` | **Fixed** — `showPanel` set `panelVisible=true` even when the extension context was invalid, leaving an empty panel squeezing the page and inverting the next toggle. Now bails before mutating state. |
| B4 | P1 | `claude-panel-injector.js` | **Fixed** — `SHOW_INJECTED_PANEL` only *read* `_lastToggleTime`, never set it, so a near-simultaneous TOGGLE closed the just-opened panel (open-then-close flicker). Now records the action. |
| B6 | P2 | `arc-sidepanel-shim.js` | **Fixed** — the 5s tool-call recovery timer was never cleared on an early result, leaking a timer per tool call. Now `clearTimeout`-ed in `onToolResult`. |
| B8 | P2 | `viewport-override.js` | **Fixed** — `remove()` didn't symmetrically delete the `body.clientWidth` / `visualViewport.width` overrides. Now restored (values already self-corrected via `reduction=0`, but the accessors lingered). |
| B2 | P0* | `claude-panel-injector.js` | **Deferred** — on `google.*` hosts in *Overlay* mode, `document.body.innerHTML = '<iframe…>'` wipes live DOM (e.g. a half-written Gmail draft) and whitelist changes call `location.reload()`. Only triggers on the opt-in Overlay path. Recommended: drop the destructive shell and use the CSS-squeeze path for Google too. |
| B5 | P1 | `claude-panel-injector.js` | **Deferred** — `applyFixToElements` does `querySelectorAll('*')` + `getComputedStyle` + `getBoundingClientRect` per element, run twice per squeeze and again on every zoom change → multi-hundred-ms jank on Gmail/Docs. Recommended: narrow candidates, batch reads/writes in a single rAF, drop the duplicate 100ms re-scan. |
| B7 | P2 | `claude-panel-injector.js` | **Deferred** — panel iframe granted `clipboard/microphone/camera/display-capture` with no `sandbox`. Acceptable (src is always an extension URL) but worth scoping to features actually used. |

\* B2/B5 are deferred because the fixes change UX semantics on the opt-in Overlay
path; they're documented here so they're a deliberate next step rather than a
silent gap.

## 4. Leftover debug instrumentation (info)

`claude-panel-injector.js` and `arc-sidepanel-shim.js` carry `_agentProbe` /
`_shimLog` "agent log" scaffolding with a hardcoded `sessionId: '60806f'`. The
shim ring is gated behind `ARC_SHIM_DEBUG = false` (off), and the injector probe
only fires `chrome.runtime.sendMessage` no-ops. Harmless but worth stripping in a
cleanup pass.
