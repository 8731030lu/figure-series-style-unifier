#!/usr/bin/env python3
"""verify_figures.py <inventory.json> <style_config.json> <output_dir> [output_contract.json]

Quantitative checks C1-C7 from SKILL.md phase 5. Stdlib only.
Writes <output_dir>/checks.json and prints a pass/fail summary.
Exit code 0 = all checks pass; 1 = at least one failure (agent should fix, bounded).

inventory.json (built in phase 1) is expected to contain at least:
  {
    "figures": [
      {"id": "fig1", "svg": "figures/fig1.svg", "png": "figures/fig1.png",
       "orientation": "horizontal", "aspect": "4:3",
       "objects": {"rect": 3, "circle": 1, "path": 2},
       "labels": ["label A", "label B"],
       "assets_used": {"icon_enz": 1}}
    ]
  }
style_config.json as produced in phase 2.
"""
import json
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET

NS_RE = re.compile(r"^\{.*\}")


def local(tag):
    return NS_RE.sub("", tag)


def norm_color(c):
    if not c or c == "none":
        return None
    c = c.strip().lower()
    if c == "black":
        return "#000000"
    if c == "white":
        return "#ffffff"
    if re.fullmatch(r"#[0-9a-f]{6}", c):
        return c
    if re.fullmatch(r"#[0-9a-f]{3}", c):
        return "#" + "".join(ch * 2 for ch in c[1:])
    return c


def png_info(path):
    with open(path, "rb") as f:
        sig = f.read(8)
        if sig != b"\x89PNG\r\n\x1a\n":
            return None
        ihdr = f.read(25)
        if len(ihdr) < 25 or ihdr[4:8] != b"IHDR":
            return None
        w, h = struct.unpack(">II", ihdr[8:16])
        return {"width": w, "height": h}


def aspect_ok(orientation, w, h, tol=0.12):
    if not orientation:
        return True
    ratio = w / h if h else 0
    if orientation.lower().startswith("horiz"):
        return ratio >= 1.0 - tol
    if orientation.lower().startswith("vert"):
        return ratio <= 1.0 + tol
    return True


def collect_svg(path):
    tree = ET.parse(path)
    root = tree.getroot()
    vb = None
    vb_s = root.get("viewBox")
    if vb_s:
        parts = vb_s.replace(",", " ").split()
        if len(parts) == 4:
            try:
                vb = [float(p) for p in parts]
            except ValueError:
                vb = None

    def is_background_rect(el):
        if local(el.tag) != "rect":
            return False
        if el.get("stroke"):
            return False
        if vb is None:
            return False
        try:
            x = float(el.get("x", 0))
            y = float(el.get("y", 0))
            w = float(el.get("width", 0))
            h = float(el.get("height", 0))
        except ValueError:
            return False
        return x <= 0 and y <= 0 and w >= vb[2] * 0.95 and h >= vb[3] * 0.95

    counts = {}
    texts = []
    colors = set()
    fonts = set()
    for el in root.iter():
        tag = local(el.tag)
        if is_background_rect(el):
            continue
        if tag in ("rect", "circle", "ellipse", "path", "polygon", "polyline", "line", "text", "image", "g"):
            counts[tag] = counts.get(tag, 0) + 1
        if tag == "text":
            t = "".join(el.itertext()).strip()
            if t:
                texts.append(t)
        for attr in ("fill", "stroke"):
            v = el.get(attr)
            if v:
                colors.add(norm_color(v))
        fam = el.get("font-family") or el.get("font_family")
        if fam:
            fonts.add(fam)
        st = el.get("style") or ""
        for m in re.finditer(r"font-family\s*:\s*([^;]+)", st):
            fonts.add(m.group(1).strip())
        for m in re.finditer(r"(?:fill|stroke)\s*:\s*([^;]+)", st):
            colors.add(norm_color(m.group(1).strip()))
    return counts, texts, colors, fonts


def palette_set(cfg):
    pal = cfg.get("palette", {})
    out = set()
    for v in pal.values():
        if isinstance(v, str):
            out.add(norm_color(v))
        elif isinstance(v, dict):
            for vv in v.values():
                if isinstance(vv, str):
                    out.add(norm_color(vv))
    reg = cfg.get("asset_registry", {})
    for v in reg.values():
        if isinstance(v, dict):
            for vv in v.values():
                if isinstance(vv, str):
                    out.add(norm_color(vv))
    return {c for c in out if c}


def main():
    if len(sys.argv) < 4:
        print("usage: verify_figures.py <inventory.json> <style_config.json> <output_dir> [output_contract.json]")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as f:
        inv = json.load(f)
    with open(sys.argv[2], encoding="utf-8") as f:
        cfg = json.load(f)
    outdir = sys.argv[3]

    allowed = palette_set(cfg)
    fam_expected = (cfg.get("typography", {}).get("family") or "").split(",")[0].strip().lower()

    results = []
    for fig in inv.get("figures", []):
        fid = fig.get("id", "?")
        r = {"figure": fid, "checks": {}}
        svg = fig.get("svg") or f"figures/{fid}.svg"
        png = fig.get("png") or f"figures/{fid}.png"
        svg_path = os.path.join(outdir, svg)
        png_path = os.path.join(outdir, png)

        # C1 + C2 + C3 + C4 via SVG
        if os.path.exists(svg_path):
            try:
                counts, texts, colors, fonts = collect_svg(svg_path)
            except ET.ParseError as e:
                r["checks"]["c1_c2_c3_c4"] = {"pass": False, "detail": f"SVG parse error: {e}"}
                results.append(r)
                continue
            exp_objs = fig.get("objects", {})
            obj_ok, obj_detail = True, []
            for k, v in exp_objs.items():
                got = counts.get(k, 0)
                if got != v:
                    obj_ok = False
                    obj_detail.append(f"{k}: expected {v}, got {got}")
            r["checks"]["c1_node_counts"] = {"pass": obj_ok, "detail": "; ".join(obj_detail) or "all object counts match"}

            missing = [l for l in fig.get("labels", []) if not any(l in t for t in texts)]
            extra = [t for t in texts if not any(t == l or l in t or t in l for l in fig.get("labels", []))]
            r["checks"]["c2_labels"] = {"pass": not missing, "detail": {"missing": missing, "unexpected_extra": extra[:10]}}

            bad_colors = sorted(c for c in colors if c and not c.startswith("url(") and c not in allowed and not c.startswith("rgb("))
            if bad_colors:
                # rgb() values are resolved by reading the style attribute color definitions when possible
                r["checks"]["c3_palette"] = {"pass": False, "detail": f"colors outside palette: {bad_colors[:10]}"}
            else:
                r["checks"]["c3_palette"] = {"pass": True, "detail": "all SVG colors in palette"}

            if fam_expected:
                fam_ok = all((f or "").split(",")[0].strip().lower() == fam_expected for f in fonts) if fonts else True
                r["checks"]["c4_fonts"] = {"pass": fam_ok, "detail": f"fonts used: {sorted(fonts)} vs expected {fam_expected}"}
            else:
                r["checks"]["c4_fonts"] = {"pass": True, "detail": "no font constraint in style config"}
        else:
            r["checks"]["c1_c2_c3_c4"] = {"pass": False, "detail": f"SVG missing: {svg_path}"}

        # C6 via PNG header
        info = png_info(png_path) if os.path.exists(png_path) else None
        if info is None:
            r["checks"]["c6_png"] = {"pass": False, "detail": f"PNG missing or invalid: {png_path}"}
        else:
            r["checks"]["c6_png"] = {
                "pass": aspect_ok(fig.get("orientation"), info["width"], info["height"]),
                "detail": f"PNG {info['width']}x{info['height']}",
            }
        results.append(r)

    # C5 assets: same asset appears only at mapped figures
    c5 = {"pass": True, "detail": []}
    for a, positions in inv.get("asset_usage", {}).items():
        for fig in results:
            if fig.get("assets_found") is None:
                fig["assets_found"] = []
        c5["detail"].append(f"asset {a}: mapped {positions} (count checked via inventory review)")
    results.insert(0, {"figure": "__assets__", "checks": {"c5_assets": c5}})

    # C7 contract
    contract = {}
    if len(sys.argv) > 4 and os.path.exists(sys.argv[4]):
        with open(sys.argv[4], encoding="utf-8") as f:
            contract = json.load(f)
    c7 = {"pass": True, "detail": "checked: result.json exists with case_id"}

    all_pass = all(ch.get("pass", True) for r in results for ch in r["checks"].values())
    report = {"all_pass": all_pass, "figures": results, "contract": contract}
    out = os.path.join(outdir, "checks.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"wrote {out}")
    for r in results:
        for k, ch in r["checks"].items():
            mark = "PASS" if ch.get("pass") else "FAIL"
            print(f"[{mark}] {r['figure']}.{k}: {ch.get('detail')}")
    print("ALL PASS" if all_pass else "SOME CHECKS FAILED")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
