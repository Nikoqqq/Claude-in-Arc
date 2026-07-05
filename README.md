# Claude in Arc

A deep patching toolkit designed to inject Anthropic's Official Claude Chrome Extension natively into Arc Browser's visual structure.

Because Arc doesn't officially support Chrome's `chrome.sidePanel` APIs natively yet, this project intercepts the extension's unpacked local files and re-wires them to run as an injected iFrame, matching Arc's aesthetic perfectly.

## What's New in v0.4

- **Rebased onto the official Claude for Chrome `1.0.79` base** (was `1.0.77`) — the current Web Store version. Built with `tools/update_from_official.py`, which downloads the official CRX, re-applies the Arc patch and validates the result.
- **Interceptor v0.5.x**: trusted-like input emulation for `isTrusted`-gated UIs (ARIA dropdowns etc.) and CSP-safe JavaScript evaluation, so `javascript_tool` now also works on strict-CSP sites where plain `eval()` is blocked.
- **Fixed "Load unpacked" failures**: the Web Store CRX ships a `_metadata/` folder (a Chromium-reserved name) that previously leaked into the repo builds and made Arc/Chrome refuse the folder. Builds are now stripped of it, and the updater does this automatically.
- **Maintenance docs & tooling**: [`PORTING.md`](PORTING.md) (the layer-don't-fork patch recipe), [`AUDIT.md`](AUDIT.md) (v0.3-era audit), [`ROADMAP.md`](ROADMAP.md) and `tools/update_from_official.py` for one-command rebases onto future official versions (imported from the EthanPany fork).

## What's New in v0.3

- **Rebased onto the official Claude for Chrome `1.0.77` base** (was `1.0.66`), bringing Mermaid diagram rendering, KaTeX math, and the Slack / Google Docs / Sheets / Slides / Outlook connectors to the Arc side panel.
- **Expanded the Arc bridge interceptor** so far more MCP browser tools work without Chrome's Debugger Protocol (which Arc blocks). On top of tabs / navigate / screenshot, the patched build now handles `javascript_tool`, `read_page`, `find`, `form_input`, `read_console_messages`, and full `computer` actions (wait / scroll / zoom plus best-effort click / type / key). The interceptor runs tool calls through Arc-safe `chrome.scripting` / `chrome.tabs` APIs instead of CDP, so fully DOM-driven automation is possible with no screenshots required.
- **Known Arc limits** (these genuinely need the Debugger Protocol, which Arc blocks): `file_upload`; in-page `eval` is blocked on strict-CSP sites such as Gmail, so `javascript_tool` won't run there; and a screenshot of a non-foreground tab can be a stale frame, so verify background tabs with `read_page` / `javascript_tool` instead.

## What's New in v0.2

- Added **View Mode** selection — switch between two sidepanel injection modes: Squeeze (Default) and Overlay (iFrame)
- Established connection with Claude Desktop via Native Messaging
- Bug fixes

![View Mode setting location](view-mode.png)

## Installation

1. Download or clone this repository.
2. If you have the official **Claude** extension from the Chrome Web Store installed, **remove it first** (`arc://extensions` → Claude → Remove). This build keeps the official extension ID — that's what keeps Claude Desktop native messaging working — so Arc can only run one of the two at a time.
3. Open `arc://extensions`, enable **Developer mode** (top-right), click **Load unpacked** and select the `1.0.79_0` folder.
4. Open any normal webpage and press **⌘E** (or click the Claude toolbar icon).

(The previous `1.0.77_0` / `1.0.66_0` builds remain in the repo for reference.)

## Updating to a new official version

```bash
python3 tools/update_from_official.py --src 1.0.79_0
```

This downloads the newest official CRX, re-applies the Arc patch on top of it and validates the build. See [`PORTING.md`](PORTING.md) for what the patch touches and what to do if the auto-detection ever fails.

## Uninstallation

Go to `arc://extensions` and click **Remove Extension**.

## Credits

- [chxsong/Claude-in-Arc](https://github.com/chxsong/Claude-in-Arc) — the original deep-patch approach, View Mode and the bridge interceptor.
- [giannisanni/Claude-in-Arc](https://github.com/giannisanni/Claude-in-Arc) — the 1.0.77 rebase and the interceptor v0.4–v0.5 line this build ships.
- [EthanPany/Claude-in-Arc](https://github.com/EthanPany/Claude-in-Arc) — porting guide, audit and the `update_from_official.py` tool.
