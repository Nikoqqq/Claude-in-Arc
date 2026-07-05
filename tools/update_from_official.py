#!/usr/bin/env python3
"""
update_from_official.py — re-base the Claude-in-Arc patch onto the newest
official "Claude for Chrome" extension build.

What it does
------------
1. Computes the official extension ID from the `key` in an existing patched
   manifest (so the ID — and therefore native-messaging host registration —
   stays stable).
2. Downloads the latest official CRX from the Chrome Web Store and extracts it.
3. Scaffolds a new `<version>_0/` build directory from the official files.
4. Re-applies the Arc patch:
     - copies the 8 hand-written Arc asset files,
     - patches manifest.json (name/description, content scripts, WAR),
     - rewrites service-worker-loader.js to wrap the official SW with the shims,
     - patches sidepanel.html / options.html / pairing.html,
     - performs the sidepanel-bundle surgery (overlayWhitelist prelude +
       "View Mode" submenu) with auto-detected minified aliases.
5. Validates that every manifest-referenced asset exists and the bundle parses.

This automates the *deterministic* parts. The bundle surgery auto-detects the
React component aliases from the official "Language" submenu; if Anthropic ever
restructures that menu the script will stop and tell you which anchor is missing
so you can adjust ARC_PATCH below.

Usage
-----
    python3 tools/update_from_official.py                 # uses ./1.0.66_0 as source of `key`
    python3 tools/update_from_official.py --src 1.0.77_0  # use a different patched build for the key
    python3 tools/update_from_official.py --crx path.crx  # skip download, use a local CRX

Requires: python3 (stdlib only). `node` is optional (used for an ESM parse check).
"""
import argparse, base64, hashlib, json, os, re, shutil, struct, subprocess, sys, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The 8 hand-written Arc files that are copied verbatim into every build.
ARC_FILES = [
    "arc-adapter.js", "arc-bridge-interceptor.js", "arc-sidepanel-shim.js",
    "arc-zoom-handler.js", "claude-panel-injector.js", "cmd-e-fallback.js",
    "theme-init.js", "viewport-override.js",
]

THEME_SCRIPT = """    <script>
      // Set initial theme mode based on system preference
      (function () {
        const isDark = window.matchMedia(
          "(prefers-color-scheme: dark)",
        ).matches;
        document.documentElement.setAttribute(
          "data-mode",
          isDark ? "dark" : "light",
        );
        // Listen for system theme changes
        window
          .matchMedia("(prefers-color-scheme: dark)")
          .addEventListener("change", (e) => {
            document.documentElement.setAttribute(
              "data-mode",
              e.matches ? "dark" : "light",
            );
          });
      })();
    </script>
"""

SIDEPANEL_PRELUDE = (
    "window._currentTabHost='';window._overlayWhitelist=[];"
    "chrome.storage.local.get({overlayWhitelist:[]},r=>{window._overlayWhitelist=r.overlayWhitelist||[]});"
    "chrome.storage.onChanged.addListener((c,a)=>{if(a==='local'&&c.overlayWhitelist)window._overlayWhitelist=c.overlayWhitelist.newValue||[]});"
    "const _updHost=tId=>{chrome.tabs.get(tId,t=>{if(t&&t.url)try{window._currentTabHost=new URL(t.url).hostname}catch(e){}})};"
    "chrome.tabs.onActivated.addListener(i=>_updHost(i.tabId));"
    "chrome.tabs.onUpdated.addListener((id,i,t)=>{if(t.active)_updHost(id)});"
    "chrome.tabs.query({active:true,currentWindow:true},ts=>{if(ts[0]&&ts[0].url)try{window._currentTabHost=new URL(ts[0].url).hostname}catch(e){}});"
)

ARC_NAME = "Claude in Arc"
ARC_DESC = ("Claude in Arc — Anthropic's official Claude for Chrome extension, "
            "patched to run in Arc Browser with an injected sidebar panel, "
            "Desktop integration and tab grouping.")
ARC_VERSION_NAME = "v0.4"

ARC_CONTENT_SCRIPTS = [
    {"js": ["assets/claude-panel-injector.js"], "matches": ["<all_urls>"], "run_at": "document_idle"},
    {"js": ["assets/viewport-override.js"], "matches": ["<all_urls>"], "run_at": "document_start", "world": "MAIN"},
]
ARC_WAR = {"matches": ["<all_urls>"], "resources": ["sidepanel.html", "assets/*", "public/*"]}


def ext_id_from_key(key_b64):
    der = base64.b64decode(key_b64)
    digest = hashlib.sha256(der).hexdigest()
    return "".join(chr(ord("a") + int(c, 16)) for c in digest[:32])


def download_crx(ext_id, dest):
    url = ("https://clients2.google.com/service/update2/crx?response=redirect"
           "&acceptformat=crx2,crx3&prodversion=120.0"
           f"&x=id%3D{ext_id}%26installsource%3Dondemand%26uc")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Chrome/120.0.0.0"})
    with urllib.request.urlopen(req) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    return dest


def crx_to_zip(crx_path, zip_path):
    data = open(crx_path, "rb").read()
    assert data[:4] == b"Cr24", "not a CRX file"
    ver = struct.unpack("<I", data[4:8])[0]
    if ver == 3:
        hlen = struct.unpack("<I", data[8:12])[0]
        start = 12 + hlen
    else:  # crx2
        pub, sig = struct.unpack("<II", data[8:16])
        start = 16 + pub + sig
    open(zip_path, "wb").write(data[start:])


def patch_manifest(off_manifest, key_b64):
    m = dict(off_manifest)
    m.pop("update_url", None)
    m["name"] = ARC_NAME
    m["description"] = ARC_DESC
    m["version_name"] = ARC_VERSION_NAME
    m["key"] = key_b64
    cs = list(m.get("content_scripts", []))
    have = {tuple(c.get("js", [])) for c in cs}
    for extra in ARC_CONTENT_SCRIPTS:
        if tuple(extra["js"]) not in have:
            cs.append(extra)
    m["content_scripts"] = cs
    war = list(m.get("web_accessible_resources", []))
    if not any("sidepanel.html" in w.get("resources", []) for w in war):
        war.append(ARC_WAR)
    m["web_accessible_resources"] = war
    # Broaden CSP connect-src for the embedded panel (subdomain API calls).
    csp = m.get("content_security_policy", {}).get("extension_pages", "")
    for host in ["https://*.anthropic.com", "https://*.claude.ai", "https://*.claudeusercontent.com"]:
        if host not in csp:
            csp = csp.replace("connect-src 'self'", "connect-src 'self' " + host, 1)
    if csp:
        m.setdefault("content_security_policy", {})["extension_pages"] = csp
    return m


def patch_loader(build):
    sw = None
    for f in os.listdir(os.path.join(build, "assets")):
        if re.match(r"service-worker\.ts-[A-Za-z0-9_]+\.js$", f):
            sw = f
            break
    if not sw:
        sys.exit("ERROR: could not find official service-worker.ts bundle in assets/")
    content = (
        "import './assets/arc-sidepanel-shim.js';\n"
        f"import './assets/{sw}';\n"
        "import './assets/arc-bridge-interceptor.js';\n"
        "import './assets/arc-zoom-handler.js';\n"
        "import './assets/arc-adapter.js';\n"
    )
    open(os.path.join(build, "service-worker-loader.js"), "w").write(content)
    return sw


def patch_html(build):
    # sidepanel.html: title + theme-init + cmd-e-fallback
    p = os.path.join(build, "sidepanel.html")
    s = open(p).read()
    s = re.sub(r"<title>[^<]*</title>", "<title>Claude in Arc</title>", s, count=1)
    s = s.replace('<script type="module"',
                  '<script src="/assets/theme-init.js"></script>\n    <script type="module"', 1)
    s = s.replace("</body>", '  <script src="/assets/cmd-e-fallback.js"></script>\n  </body>', 1)
    open(p, "w").write(s)
    # options.html + pairing.html: inline theme script
    for name in ("options.html", "pairing.html"):
        p = os.path.join(build, name)
        if not os.path.exists(p):
            continue
        s = open(p).read()
        if "prefers-color-scheme" not in s:
            s = s.replace('<script type="module"', THEME_SCRIPT + '    <script type="module"', 1)
            open(p, "w").write(s)


def _match_delims(s, open_paren_idx):
    """Return index just after the delimiter that closes the one at open_paren_idx,
    respecting () [] {} and string literals."""
    i = open_paren_idx
    depth = 0
    instr = None
    esc = False
    while i < len(s):
        ch = s[i]
        if instr:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == instr:
                instr = None
        else:
            if ch in "\"'`":
                instr = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
                if depth == 0:
                    return i + 1
        i += 1
    raise ValueError("unbalanced delimiters")


def patch_sidepanel_bundle(build):
    assets = os.path.join(build, "assets")
    bundle = None
    for f in os.listdir(assets):
        if re.match(r"sidepanel-[A-Za-z0-9_]+\.js$", f) and not f.endswith(".css"):
            bundle = os.path.join(assets, f)
            break
    if not bundle:
        sys.exit("ERROR: could not find official sidepanel-*.js bundle")
    s = open(bundle).read()
    if "window._overlayWhitelist" in s:
        print("  bundle already patched, skipping")
        return bundle
    # Locate the Language submenu group and capture its minified aliases.
    lang = s.find('defaultMessage:"Language"')
    if lang < 0:
        sys.exit("ERROR: 'Language' submenu anchor not found — menu structure changed; "
                 "update patch_sidepanel_bundle() aliases manually.")
    # The group wrapper directly precedes the trigger's inner flex div. Find the
    # closest such opener before the Language text (a plain rfind on 'l.jsxs('
    # would land on the inner l.jsxs("div") instead).
    # Minified aliases may contain '$' (e.g. "$t"), so match [\w$]+, not \w+.
    A = r"([\w$]+)"
    grp = None
    for mm in re.finditer(
        r'l\.jsxs\(' + A + r',\{children:\[l\.jsx\(' + A + r',\{children:l\.jsxs\("div",\{className:"flex items-center gap-2 w-full"', s):
        if mm.start() < lang and (grp is None or mm.start() > grp.start()):
            grp = mm
    if not grp:
        sys.exit("ERROR: could not locate the Language menu group opener; patch manually.")
    gstart = grp.start()
    region = s[gstart:gstart + 1400]
    # chevron = the trailing size-16 icon (the leading one is the language glyph)
    chev = re.findall(r'l\.jsx\(' + A + r',\{size:16,className:"text-text-300"\}\)', region)
    portal = re.search(r'\}\)\}\),l\.jsx\(' + A + r',\{children:l\.jsx\(' + A + r',\{ref:', region)
    item = re.search(r'children:[\w$]+\.map\([\w$]+=>l\.jsx\(' + A + r',', region)
    check = re.search(r'l\.jsx\(' + A + r',\{size:14', region)
    if not (len(chev) >= 2 and portal and item and check):
        sys.exit("ERROR: could not auto-detect all menu aliases; patch the bundle manually.\n"
                 f"  chev={chev} portal={bool(portal)} item={bool(item)} check={bool(check)}")
    Grp, Trig = grp.group(1), grp.group(2)
    Chev = chev[-1]
    Portal, Content = portal.group(1), portal.group(2)
    Item = item.group(1)
    Check = check.group(1)
    print(f"  aliases: group={Grp} trigger={Trig} chevron={Chev} portal={Portal} content={Content} item={Item} check={Check}")
    # find end of the Language group
    popen = gstart + len("l.jsxs")
    end = _match_delims(s, popen)
    vm = (
        f'l.jsxs({Grp},{{children:[l.jsx({Trig},{{children:l.jsxs("div",{{className:"flex items-center gap-2 w-full",children:['
        'l.jsxs("svg",{xmlns:"http://www.w3.org/2000/svg",width:16,height:16,viewBox:"0 0 24 24",fill:"none",stroke:"currentColor",strokeWidth:2,strokeLinecap:"round",strokeLinejoin:"round",className:"text-text-300",children:['
        'l.jsx("circle",{cx:12,cy:5,r:1}),l.jsx("circle",{cx:12,cy:12,r:1}),l.jsx("circle",{cx:12,cy:19,r:1})]}),'
        f'l.jsx("span",{{className:"flex-1 text-sm",children:"View Mode"}}),l.jsx({Chev},{{size:16,className:"text-text-300"}})]}})}}),'
        f'l.jsx({Portal},{{children:l.jsx({Content},{{side:"bottom",align:"start",sideOffset:0,className:"font-base !min-w-44 language-submenu",children:["squish","iframe"].map(mode=>'
        f'l.jsx({Item},{{onSelect:()=>{{chrome.storage.local.get({{overlayWhitelist:[]}},res=>{{let wl=res.overlayWhitelist||[];const host=window._currentTabHost;if(!host)return;if(mode==="iframe"){{if(!wl.includes(host))wl.push(host);}}else{{wl=wl.filter(h=>h!==host);}}chrome.storage.local.set({{overlayWhitelist:wl}});}});}},'
        f'trailing:(window._overlayWhitelist.includes(window._currentTabHost)?"iframe":"squish")===mode?l.jsx({Check},{{size:14,className:"text-accent-200"}}):void 0,'
        'children:l.jsx("span",{className:"text-sm",children:mode==="squish"?"Squeeze (Default)":"Overlay (iFrame)"})},mode))})})]})'
    )
    new = SIDEPANEL_PRELUDE + s[:end] + "," + vm + s[end:]
    open(bundle, "w").write(new)
    print(f"  injected prelude ({len(SIDEPANEL_PRELUDE)}b) + View Mode menu ({len(vm)}b)")
    return bundle


def validate(build):
    m = json.load(open(os.path.join(build, "manifest.json")))
    missing = []

    def chk(p):
        if "*" in p:
            return
        if not os.path.exists(os.path.join(build, p)):
            missing.append(p)

    chk(m["background"]["service_worker"])
    for cs in m["content_scripts"]:
        for j in cs["js"]:
            chk(j)
    for w in m["web_accessible_resources"]:
        for r in w["resources"]:
            chk(r)
    chk(m["options_page"]); chk(m["icons"]["128"]); chk(m["storage"]["managed_schema"])
    if missing:
        print("  VALIDATION FAILED — missing files:", missing)
        return False
    print("  manifest references OK")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="1.0.77_0",
                    help="most recent patched build dir — source of the `key` AND the canonical "
                         "hand-written Arc asset files (which carry the latest fixes). Always point "
                         "this at the newest <version>_0 folder, not an older one.")
    ap.add_argument("--crx", help="use a local CRX instead of downloading")
    ap.add_argument("--workdir", default="/tmp/claude-in-arc-update")
    args = ap.parse_args()

    src = os.path.join(ROOT, args.src)
    key_b64 = json.load(open(os.path.join(src, "manifest.json")))["key"]
    ext_id = ext_id_from_key(key_b64)
    print(f"Extension ID: {ext_id}")

    os.makedirs(args.workdir, exist_ok=True)
    crx = args.crx or os.path.join(args.workdir, "official.crx")
    if not args.crx:
        print("Downloading latest official CRX...")
        download_crx(ext_id, crx)
    zpath = os.path.join(args.workdir, "official.zip")
    crx_to_zip(crx, zpath)
    off = os.path.join(args.workdir, "official")
    shutil.rmtree(off, ignore_errors=True)
    os.makedirs(off)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(off)
    off_manifest = json.load(open(os.path.join(off, "manifest.json")))
    version = off_manifest["version"]
    print(f"Official version: {version}")

    build = os.path.join(ROOT, f"{version}_0")
    if os.path.exists(build):
        sys.exit(f"ERROR: {build} already exists; remove it first to re-build.")
    shutil.copytree(off, build)

    # The Web Store CRX ships _metadata/verified_contents.json; names starting
    # with '_' are reserved, so an unpacked load fails if we keep it.
    meta = os.path.join(build, "_metadata")
    if os.path.isdir(meta):
        shutil.rmtree(meta)
        print("Stripped _metadata (reserved name; breaks unpacked loads)")

    for f in ARC_FILES:
        shutil.copy(os.path.join(src, "assets", f), os.path.join(build, "assets", f))
    print(f"Copied {len(ARC_FILES)} Arc asset files")

    json.dump(patch_manifest(off_manifest, key_b64),
              open(os.path.join(build, "manifest.json"), "w"), indent=2)
    print("Patched manifest.json")
    sw = patch_loader(build); print(f"Patched service-worker-loader.js -> {sw}")
    patch_html(build); print("Patched HTML files")
    patch_sidepanel_bundle(build)

    ok = validate(build)
    try:
        bundle = [f for f in os.listdir(os.path.join(build, "assets")) if re.match(r"sidepanel-\w+\.js$", f)][0]
        subprocess.run(["node", "--input-type=module", "--experimental-vm-modules", "-e",
                        f"const vm=await import('vm');const fs=await import('fs');"
                        f"new vm.SourceTextModule(fs.readFileSync('{os.path.join(build,'assets',bundle)}','utf8'));"
                        f"console.log('  sidepanel bundle ESM parse OK')"],
                       check=False)
    except Exception:
        pass
    print(f"\n{'DONE' if ok else 'COMPLETED WITH WARNINGS'}: built {build}")
    print("Load it unpacked at arc://extensions (Developer mode → Load unpacked).")


if __name__ == "__main__":
    main()
