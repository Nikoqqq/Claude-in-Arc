# Roadmap — Arc-native ideas

Feasible enhancements that make Claude feel more native in Arc, ranked by
value / effort. Everything here is achievable within MV3 content-script /
extension constraints — Arc exposes **no** private API to extensions (no Spaces,
Folders, command-bar, or split-view hooks), so these work *with* the page and
the standard `chrome.*` surface, not Arc internals.

### Shipped in v0.3

- **Close (×) button** on the panel (requested on r/ArcBrowser) — hover-reveal,
  top-left, calls `hidePanel()`. (`claude-panel-injector.js`)
- **Non-CDP computer-use input** — Arc has no Chrome DevTools Protocol, so the
  agent could only screenshot. The bridge interceptor now synthesizes click /
  type / key / scroll / hover / drag as DOM events via `executeScript`. See
  [`AUDIT.md`](AUDIT.md) §2b. (`arc-bridge-interceptor.js`)

### Known ceiling (no extension API can cross it)

- Synthetic input can't drive **native browser UI** (OS file picker, native
  `<select>` popups, `alert`/`confirm`) or reach **cross-origin child iframes**,
  because Arc withholds `chrome.debugger`/CDP. A handful of sites that gate on
  `event.isTrusted` may also ignore synthetic clicks. Only Arc shipping CDP (or a
  private automation API) would close this fully.

### High value / low effort

1. **Match Arc's active theme color.** Arc themes the page chrome; the injected
   panel is a fixed `#f9f9f8` / `#1a1a1a`. Sample the page's resolved
   `--arc-*`/`theme-color` or background and tint the panel border/header to blend
   in. (`claude-panel-injector.js` shadow-DOM styles.)

2. **Remember panel width per-Space-ish context.** Persist `panelWidth` keyed by
   hostname (or window) so the panel reopens at the size you last used on that
   site, instead of one global default.

3. **Drag-to-resize handle.** The panel is fixed-width with min/max constants
   already defined; add a left-edge drag handle that writes `panelWidth` live.

### High value / medium effort

4. **Fix the Overlay-mode Google path (B2/B5).** Replace the destructive
   `body.innerHTML` iframe-shell with the CSS-squeeze path for Google too, and
   batch the fixed-element scan into a single rAF. Removes data-loss risk and the
   biggest perf jank. (Also closes two audit findings.)

5. **"Peek"-style quick-ask.** A lightweight keyboard-triggered prompt bar
   (separate from the full panel) that sends the current selection/page to Claude
   and shows a short answer inline — mirrors Arc's fast, ephemeral interactions
   without needing the full sidebar.

6. **Per-site default View Mode in Options.** The View Mode submenu sets
   Squeeze/Overlay per host today; surface the `overlayWhitelist` as an editable
   list in `options.html` so users can manage it in one place.

### Speculative / higher effort

7. **Split-view awareness.** When Arc shows two tabs side-by-side, the squeeze
   math assumes one full-width page. Detect a narrowed viewport and clamp panel
   width / switch to Overlay automatically.

8. **Strip debug scaffolding + a real debug toggle.** Remove the hardcoded
   `_agentProbe`/`sessionId:'60806f'` instrumentation and replace with a single
   opt-in debug flag in Options (the shim already has `ARC_SHIM_DEBUG`).

> Out of scope (no extension API): real Arc Folders/Spaces grouping, command-bar
> integration, Little Arc, Boosts injection points. The synthetic tab-group
> registry (see `AUDIT.md` §2) is the closest feasible substitute for grouping.
