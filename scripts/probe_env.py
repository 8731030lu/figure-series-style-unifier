#!/usr/bin/env python3
"""probe_env.py [work_dir]

v3.2 environment probe. Checks, in one deterministic pass:
  - Python interpreter + optional modules (cairosvg, svglib, reportlab, PIL,
    matplotlib, playwright, fitz, wand, pyvips, resvg_py, skia, tkinter) and pip;
  - CLI converters (rsvg-convert, inkscape, resvg, convert/magick, mutool,
    soffice/libreoffice, wkhtmltoimage);
  - headless browsers (chromium/chrome/msedge via PATH + common install paths);
  - Node modules (canvas / sharp / playwright / puppeteer / @resvg/resvg-js);
  - CJK-capable fonts in common font directories;
  - ordered PNG backend recommendations with exact command templates
    (including this package's built-in render_svg_png.py backends; the pure
    stdlib backend is always available as the final fallback).

Writes <work_dir>/tool_inventory.json when work_dir is given; always prints a
compact summary. Exit code is 0 even if nothing but stdlib is available (the
caller decides how to degrade). Stdlib only.
"""
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys


def find_module(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def find_tool(name):
    return shutil.which(name)


def find_first_path(paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def probe_fonts():
    """Return list of CJK-capable font files found in common directories."""
    keywords = ("notosanscjk", "notoserifcjk", "notosanssc", "notoserifsc", "notosans",
                "sourcehansans", "sourcehanserif", "wqy", "wenquanyi", "simhei", "simsun",
                "msyh", "yahei", "dengxian", "pingfang", "hiragino", "droidsansfallback",
                "arialuni", "songti", "kaiti", "fangsong", "stheit", "stheiti")
    exts = (".ttf", ".otf", ".ttc", ".otc")
    dirs = []
    if platform.system() == "Windows":
        dirs += [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    elif platform.system() == "Darwin":
        dirs += ["/System/Library/Fonts", "/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    else:
        dirs += ["/usr/share/fonts", "/usr/local/share/fonts", "/usr/share/fonts/truetype",
                 "/usr/share/fonts/opentype", "/usr/share/fonts/truetype/noto",
                 os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts")]
    found = []
    seen = set()
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            # limit traversal depth relative to base
            if root[len(d):].count(os.sep) > 4:
                continue
            for f in files:
                if not f.lower().endswith(exts):
                    continue
                low = f.lower().replace(" ", "").replace("-", "").replace("_", "")
                if any(k in low for k in keywords):
                    p = os.path.join(root, f)
                    if p not in seen:
                        seen.add(p)
                        found.append(p)
            if len(found) >= 40:
                break
        if len(found) >= 40:
            break
    # also ask matplotlib's font manager if present (captures fonts in other locations)
    try:
        from matplotlib import font_manager  # type: ignore
        for fe in font_manager.fontManager.ttflist:
            low = os.path.basename(fe.fname).lower().replace(" ", "").replace("-", "").replace("_", "")
            if any(k in low for k in keywords) and fe.fname not in seen:
                seen.add(fe.fname)
                found.append(fe.fname)
    except Exception:
        pass
    return sorted(found)


def probe_node_modules(node_path):
    """Return {module: bool} for SVG-capable Node packages, if node exists."""
    out = {}
    for name in ("canvas", "sharp", "playwright", "puppeteer", "@resvg/resvg-js"):
        ok = False
        if node_path:
            try:
                r = subprocess.run([node_path, "-e",
                                    f"try{{require.resolve({json.dumps(name)});process.exit(0)}}catch(e){{process.exit(1)}}"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                ok = r.returncode == 0
            except Exception:
                ok = False
        out[name] = ok
    return out


def probe_freetype():
    """Return path/name of a loadable FreeType shared library, or ''."""
    try:
        import ctypes
        import ctypes.util
    except Exception:
        return ""
    cands = []
    try:
        fl = ctypes.util.find_library("freetype")
        if fl:
            cands.append(fl)
    except Exception:
        pass
    cands += ["freetype.dll", "libfreetype.dll", "libfreetype.so.6", "libfreetype.so",
              "libfreetype.6.dylib", "libfreetype.dylib"]
    for c in cands:
        try:
            ctypes.CDLL(c)
            return c
        except OSError:
            continue
    return ""


def probe_pip():
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "--version"],
                           capture_output=True, timeout=12, text=True, errors="replace")
        if r.returncode == 0:
            return {"available": True, "version": (r.stdout or "").strip().splitlines()[0][:160]}
    except Exception:
        pass
    return {"available": False, "version": ""}


def main():
    work_dir = sys.argv[1] if len(sys.argv) > 1 else ""
    pkg_scripts = os.path.dirname(os.path.abspath(__file__))

    modules = {}
    for m in ("cairosvg", "svglib", "reportlab", "PIL", "matplotlib", "numpy",
              "playwright", "fitz", "wand", "pyvips", "resvg_py", "skia", "tkinter"):
        modules[m] = find_module(m)

    tool_names = ["rsvg-convert", "inkscape", "resvg", "convert", "magick", "mutool",
                  "chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
                  "chrome", "msedge", "wkhtmltoimage", "soffice", "libreoffice",
                  "xvfb-run", "node", "npx", "npm"]
    tools = {t: find_tool(t) for t in tool_names}
    # ImageMagick's convert is shadowed by Windows' convert.exe (filesystem tool)
    if tools.get("convert") and os.path.basename(tools["convert"]).lower() == "convert.exe" and platform.system() == "Windows":
        # verify it's ImageMagick by checking magick.exe nearby or magick presence
        d = os.path.dirname(tools["convert"])
        if not (os.path.exists(os.path.join(d, "magick.exe"))):
            tools["convert"] = None
    node_modules = probe_node_modules(tools.get("node"))
    pip_info = probe_pip()
    freetype_lib = probe_freetype()
    ttf_parser_script = os.path.join(pkg_scripts, "ttf_raster.py")
    text_engines = []
    if freetype_lib:
        text_engines.append("freetype")
    if os.path.exists(ttf_parser_script):
        text_engines.append("ttf_raster")
    text_engines.append("bitmap_ascii_plus_boxes")

    browser_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable", "/snap/bin/chromium",
        "/opt/google/chrome/chrome", "/opt/microsoft/msedge/msedge",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    browser = None
    browser_kind = ""
    for t in ("msedge", "chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if tools.get(t):
            browser = tools[t]
            browser_kind = t
            break
    if not browser:
        browser = find_first_path(browser_paths)
        if browser:
            browser_kind = os.path.basename(browser)

    fonts_cjk = probe_fonts()

    renderer_script = os.path.join(pkg_scripts, "render_svg_png.py")
    candidates = []

    def add(name, ok, kind, path, template):
        candidates.append({"name": name, "available": bool(ok), "kind": kind,
                           "path": path or "", "command_template": template})

    add("cairosvg", modules.get("cairosvg"), "python-module", "",
        "python -c \"import cairosvg; cairosvg.svg2png(url='in.svg', write_to='out.png', output_width=1600)\"")
    add("rsvg-convert", bool(tools.get("rsvg-convert")), "cli", tools.get("rsvg-convert") or "",
        "rsvg-convert -w 1600 -h 1200 in.svg -o out.png")
    add("inkscape", bool(tools.get("inkscape")), "cli", tools.get("inkscape") or "",
        "inkscape in.svg --export-filename=out.png --export-width=1600")
    add("resvg", bool(tools.get("resvg")), "cli", tools.get("resvg") or "",
        "resvg --width 1600 in.svg out.png")
    add("imagemagick", bool(tools.get("magick") or tools.get("convert")), "cli",
        tools.get("magick") or tools.get("convert") or "",
        "magick -density 200 in.svg out.png")
    add("mutool", bool(tools.get("mutool")), "cli", tools.get("mutool") or "",
        "mutool draw -o out.png in.svg")
    add("libreoffice", bool(tools.get("soffice") or tools.get("libreoffice")), "cli",
        tools.get("soffice") or tools.get("libreoffice") or "",
        "soffice --headless --convert-to png --outdir . in.svg")
    add("browser", bool(browser), "headless-browser", browser or "",
        f"\"{browser or '<browser>'}\" --headless=new --disable-gpu --no-sandbox --hide-scrollbars "
        "--user-data-dir=<tmp> --window-size=800,600 --screenshot=out.png \"file:///abs/in.svg\"")
    add("node_sharp", bool(tools.get("node") and node_modules.get("sharp")), "node-module",
        tools.get("node") or "", "node -e \"require('sharp')('in.svg').png().toFile('out.png')\"")
    add("node_resvg", bool(tools.get("node") and node_modules.get("@resvg/resvg-js")), "node-module",
        tools.get("node") or "",
        "node -e \"const{Resvg}=require('@resvg/resvg-js');...\"")
    add("builtin_matplotlib", modules.get("matplotlib"), "builtin-renderer", renderer_script if os.path.exists(renderer_script) else "",
        "python render_svg_png.py in.svg out.png --backend matplotlib")
    add("builtin_pil", modules.get("PIL"), "builtin-renderer", renderer_script if os.path.exists(renderer_script) else "",
        "python render_svg_png.py in.svg out.png --backend pil")
    add("builtin_stdlib", os.path.exists(renderer_script), "builtin-renderer",
        renderer_script if os.path.exists(renderer_script) else "",
        "python render_svg_png.py in.svg out.png --backend stdlib")

    available = [c for c in candidates if c["available"]]
    recommended = available[0]["name"] if available else "none"
    fallback_order = [c["name"] for c in candidates]

    inventory = {
        "schema": "tool_inventory/v2",
        "generated_by": "probe_env.py",
        "platform": platform.platform(),
        "python": {"version": sys.version.split()[0], "executable": sys.executable},
        "pip": pip_info,
        "modules": modules,
        "tools": {k: (v or "") for k, v in tools.items()},
        "node_modules": node_modules,
        "browser": {"path": browser or "", "kind": browser_kind},
        "freetype": {"available": bool(freetype_lib), "path": freetype_lib},
        "stdlib_text_engines": text_engines,
        "fonts_cjk": fonts_cjk,
        "cjk_font_available": bool(fonts_cjk),
        "png_backends": candidates,
        "recommended_png_backend": recommended,
        "fallback_order": fallback_order,
        "package_scripts": sorted(f for f in os.listdir(pkg_scripts) if f.endswith(".py")),
    }

    print(f"python {inventory['python']['version']} ({sys.executable})")
    print("modules available: " + (", ".join(k for k, v in modules.items() if v) or "none"))
    print("tools available: " + (", ".join(k for k, v in tools.items() if v) or "none"))
    print("node modules available: " + (", ".join(k for k, v in node_modules.items() if v) or "none"))
    print(f"pip: {'available' if pip_info['available'] else 'unavailable'}")
    print(f"browser: {browser or 'none'}")
    print(f"freetype: {freetype_lib or 'not found'} (stdlib text engines: {', '.join(text_engines)})")
    print(f"CJK fonts found: {len(fonts_cjk)}" + (f" (e.g. {os.path.basename(fonts_cjk[0])})" if fonts_cjk else ""))
    print(f"recommended PNG backend: {recommended} (fallback order: {' > '.join(fallback_order)})")

    if work_dir:
        os.makedirs(work_dir, exist_ok=True)
        out = os.path.join(work_dir, "tool_inventory.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(inventory, f, ensure_ascii=False, indent=2)
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
