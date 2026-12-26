#!/usr/bin/env python3
"""inspect_case.py <case.json> [work_dir]

v3: parse a Playground case.json with unknown schema AND (when
<case_dir>/inputs/series exists, i.e. the known hidden-case layout) build a
ready-to-use inventory.json from series_*.svg + style.json + assets_map.json +
terms.csv.

Outputs when work_dir given:
  - <work_dir>/inventory_skeleton.json  (case.json key tree candidates)
  - <work_dir>/inventory.json           (only if inputs/series exists)
    figures[]: id, svg, source, orientation, aspect_ratio, viewBox,
               objects{}, labels[] (verbatim <text>), colors_seen[], fonts_seen[],
               stroke_widths[], rx_values[], filters, assets_used[], assets{}
    terms_required[] / terms_mapping{} / assets_expected{} as available.

Stdlib only. Read-only on inputs; writes only into work_dir.
"""
import csv
import json
import os
import re
import sys
import xml.etree.ElementTree as ET


def walk(obj, path, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}"
            out.append((p, type(v).__name__, len(v) if isinstance(v, (list, dict, str)) else v))
            walk(v, p, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:20]):
            p = f"{path}[{i}]"
            out.append((p, type(v).__name__, len(v) if isinstance(v, (list, dict, str)) else v))
            walk(v, p, out)


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def norm_color(c):
    if not c:
        return None
    c = c.strip().lower()
    named = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "blue": "#0000ff",
             "green": "#008000", "gray": "#808080", "grey": "#808080"}
    if c in named:
        return named[c]
    if re.fullmatch(r"#[0-9a-f]{6}", c):
        return c
    if re.fullmatch(r"#[0-9a-f]{3}", c):
        return "#" + "".join(ch * 2 for ch in c[1:])
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,[\d.]+\s*)?\)", c)
    if m:
        return "#" + "".join(f"{int(g):02x}" for g in m.groups())
    return None


def _is_full_canvas(el, vb):
    """True when a rect covers (almost) the whole viewBox (background heuristic)."""
    try:
        rx = float(el.get("x", 0) or 0)
        ry = float(el.get("y", 0) or 0)
        rw = float(el.get("width", 0) or 0)
        rh = float(el.get("height", 0) or 0)
        return abs(rx) < 1e-6 and abs(ry) < 1e-6 and rw >= 0.95 * vb[2] and rh >= 0.95 * vb[3]
    except Exception:
        return False


def parse_series_svg(path):
    tree = ET.parse(path)
    root = tree.getroot()
    vb = None
    vbs = root.get("viewBox")
    if vbs:
        parts = re.split(r"[ ,]+", vbs.strip())
        if len(parts) == 4:
            try:
                vb = [float(p) for p in parts]
            except ValueError:
                vb = None
    if vb is None:
        def num(x, d=0.0):
            m = re.match(r"[\d.]+", str(x or ""))
            return float(m.group(0)) if m else d
        vb = [0.0, 0.0, num(root.get("width"), 800.0), num(root.get("height"), 600.0)]

    objects, labels, colors, fonts, sws, rxs, assets_used = {}, [], set(), set(), set(), set(), []
    filters = 0
    non_rendered = ("defs", "symbol", "marker", "clipPath", "mask", "pattern",
                    "style", "title", "desc", "metadata")

    def walk(el):
        nonlocal filters
        tag = local(el.tag)
        if tag in non_rendered:
            return
        is_bg = (tag == "rect" and (el.get("class") == "background" or (
            not el.get("stroke") and str(el.get("x", "0")) in ("0", "0.0") and
            str(el.get("y", "0")) in ("0", "0.0") and
            _is_full_canvas(el, vb))))
        # external <image href="asset.svg"> is an asset reference, not a figure object
        is_ext_image = False
        if tag == "image":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or ""
            if href and not href.startswith("data:"):
                is_ext_image = True
        if tag in ("rect", "circle", "ellipse", "path", "polygon", "polyline", "line", "text", "image") and not is_bg and not is_ext_image:
            objects[tag] = objects.get(tag, 0) + 1
        if tag == "text":
            t = "".join(el.itertext()).strip()
            if t:
                labels.append(t)
        for a in ("fill", "stroke"):
            h = norm_color(el.get(a))
            if h:
                colors.add(h)
        st = el.get("style") or ""
        for m in re.finditer(r"(?:fill|stroke)\s*:\s*([^;]+)", st):
            h = norm_color(m.group(1))
            if h:
                colors.add(h)
        fam = el.get("font-family")
        if fam:
            fonts.add(fam)
        if el.get("stroke-width"):
            sws.add(el.get("stroke-width"))
        if el.get("rx") is not None:
            rxs.add(el.get("rx"))
        if el.get("filter"):
            filters += 1
        if tag == "image":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or ""
            if href:
                assets_used.append(os.path.basename(href))
        if el.get("data-asset"):
            assets_used.append(el.get("data-asset"))
        for child in list(el):
            walk(child)

    walk(root)

    if vb[2] and vb[3]:
        ratio = vb[2] / vb[3]
    else:
        ratio = 0
    orientation = "horizontal" if vb[2] >= vb[3] else "vertical"
    return {
        "orientation": orientation,
        "aspect_ratio": f"{vb[2]:g}:{vb[3]:g}",
        "viewBox": vb,
        "objects": objects,
        "labels": labels,
        "colors_seen": sorted(colors),
        "fonts_seen": sorted(fonts),
        "stroke_widths": sorted(sws),
        "rx_values": sorted(rxs),
        "filters": filters,
        "assets_used": assets_used,
    }


def parse_terms(path):
    req, mapping = [], {}
    if not path or not os.path.exists(path):
        return req, mapping
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [[c.strip() for c in r] for r in csv.reader(f)]
    except Exception:
        return req, mapping
    rows = [r for r in rows if any(r)]
    if not rows:
        return req, mapping
    header = [c.lower() for c in rows[0]]
    is_map = any(any(w in c for w in ("old", "原", "非规范", "from", "别名")) for c in header) and \
             any(any(w in c for w in ("new", "规范", "to", "canonical", "preferred")) for c in header)
    if is_map:
        i_old = next(i for i, c in enumerate(header) if any(w in c for w in ("old", "原", "非规范", "from", "别名")))
        i_new = next(i for i, c in enumerate(header) if any(w in c for w in ("new", "规范", "to", "canonical", "preferred")))
        for r in rows[1:]:
            if len(r) > max(i_old, i_new) and r[i_old] and r[i_new]:
                mapping[r[i_old]] = r[i_new]
        req = list(dict.fromkeys(mapping.values()))
        return req, mapping
    body = rows[1:] if any(any(w in c for w in ("term", "术语", "词条", "name")) for c in header) else rows
    req = [r[0] for r in body if r and r[0] and len(r[0]) <= 60]
    return list(dict.fromkeys(req)), mapping


def assets_expected_from_map(amap):
    """figure_id -> [asset_id] when the map has asset_id + usage.figure_id."""
    out = {}
    def walk(obj, current_asset=None):
        if isinstance(obj, dict):
            aid = obj.get("asset_id") if isinstance(obj.get("asset_id"), str) else current_asset
            if isinstance(obj.get("figure_id"), str) and aid:
                out.setdefault(obj["figure_id"], []).append(aid)
            for v in obj.values():
                walk(v, aid)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, current_asset)
    walk(amap)
    return out


def main():
    if len(sys.argv) < 2:
        print("usage: inspect_case.py <case.json> [work_dir]")
        sys.exit(2)
    case_path = os.path.abspath(sys.argv[1])
    with open(case_path, "r", encoding="utf-8-sig") as f:
        case = json.load(f)

    tree = []
    walk(case, "$", tree)
    print("== key tree (path | type | len/value) ==")
    for p, t, v in tree:
        print(f"{p}\t{t}\t{v}")

    def match(p, keys):
        pl = p.lower()
        return any(k in pl for k in keys)

    figures = [p for p, t, v in tree if match(p, ["fig", "figure", "panel", "stage", "图", "页"]) and not match(p, ["contract", "rules", "style", "config"])]
    assets = [p for p, t, v in tree if match(p, ["asset", "material", "icon", "素材", "图标"])]
    style = [p for p, t, v in tree if match(p, ["style", "palette", "font", "color", "样式", "配色", "字体", "reference", "参考"])]
    mapping = [p for p, t, v in tree if match(p, ["mapping", "map", "对应", "assign"])]
    contract = [p for p, t, v in tree if match(p, ["contract", "output", "required", "交付", "结果"])]

    print("\n== candidate paths ==")
    print("figures:", figures)
    print("assets:", assets)
    print("style:", style)
    print("mapping:", mapping)
    print("contract:", contract)

    def case_id():
        for k in ("case_id", "id", "challenge_id"):
            if isinstance(case.get(k), str):
                return case[k]
        return ""

    skeleton = {
        "case_id": case_id(),
        "figures": [],
        "assets": [],
        "style_rules": {},
        "mapping": {},
        "output_contract": {},
        "candidate_paths": {"figures": figures, "assets": assets, "style": style, "mapping": mapping, "contract": contract},
    }

    base_dir = os.path.dirname(os.path.abspath(case_path))
    series_dir_cands = [os.path.join(base_dir, "inputs", "series"),
                        os.path.join(base_dir, "series"),
                        os.path.join(base_dir, "inputs"),
                        base_dir]
    series_dir = next((c for c in series_dir_cands if os.path.isdir(c) and
                       any(f.lower().endswith(".svg") for f in os.listdir(c))), "")
    if not series_dir:
        found = []
        for root, dirs, files in os.walk(base_dir):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
            depth = os.path.relpath(root, base_dir).count(os.sep)
            if depth > 3:
                dirs[:] = []
                continue
            svgs = [f for f in files if f.lower().endswith(".svg")]
            if svgs:
                score = 1
                bn = os.path.basename(root).lower()
                if "series" in bn:
                    score = 2
                if any(f.startswith("series") for f in svgs):
                    score = 3
                found.append((score, -depth, root))
        if found:
            found.sort(reverse=True)
            series_dir = found[0][2]
    inv = None
    if series_dir and os.path.isdir(series_dir):
        svg_files = sorted(f for f in os.listdir(series_dir) if f.lower().endswith(".svg") and f.startswith("series"))
        if not svg_files:
            svg_files = sorted(f for f in os.listdir(series_dir) if f.lower().endswith(".svg"))
        terms_req, terms_map = parse_terms(os.path.join(series_dir, "terms.csv"))
        amap_path = os.path.join(series_dir, "assets_map.json")
        amap = {}
        if os.path.exists(amap_path):
            try:
                with open(amap_path, encoding="utf-8-sig") as f:
                    amap = json.load(f)
            except Exception:
                amap = {}
        assets_files = {}
        for f in os.listdir(series_dir):
            if f.lower().endswith((".svg", ".png", ".jpg", ".jpeg")) and not f.startswith("series"):
                assets_files[os.path.splitext(f)[0]] = os.path.abspath(os.path.join(series_dir, f))
        inv_figs = []
        for fname in svg_files:
            info = parse_series_svg(os.path.join(series_dir, fname))
            fid = os.path.splitext(fname)[0]
            if terms_map:
                info["source_labels"] = list(info["labels"])
                new_labels = []
                for t in info["labels"]:
                    for old, new in terms_map.items():
                        t = t.replace(old, new)
                    new_labels.append(t)
                info["labels"] = new_labels
            info.update({"id": fid, "svg": f"figures/{fname}", "png": f"figures/{fid}.png",
                         "source": os.path.join(series_dir, fname)})
            inv_figs.append(info)
        inv = {
            "case_id": case_id(),
            "series_dir": series_dir,
            "figures": inv_figs,
            "terms_required": terms_req,
            "terms_mapping": terms_map,
            "assets_expected": assets_expected_from_map(amap),
            "asset_files": assets_files,
        }
        print(f"\n== series inventory: {len(inv_figs)} figure(s) from {series_dir} ==")
        for f in inv_figs:
            print(f"  {f['id']}: objects={f['objects']} labels={len(f['labels'])} "
                  f"fonts={f['fonts_seen']} stroke_widths={f['stroke_widths']} rx={f['rx_values']} filters={f['filters']}")
        if terms_req:
            print(f"  terms_required: {terms_req[:10]}{'...' if len(terms_req) > 10 else ''}")
        if amap:
            print(f"  assets_map entries: {len(amap.get('mapping', [])) if isinstance(amap, dict) else '?'}; "
                  f"asset files: {sorted(assets_files)}")

    if len(sys.argv) > 2:
        os.makedirs(sys.argv[2], exist_ok=True)
        out = os.path.join(sys.argv[2], "inventory_skeleton.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(skeleton, f, ensure_ascii=False, indent=2)
        print(f"\nwrote {out}")
        if inv is not None:
            out2 = os.path.join(sys.argv[2], "inventory.json")
            with open(out2, "w", encoding="utf-8") as f:
                json.dump(inv, f, ensure_ascii=False, indent=2)
            print(f"wrote {out2} (ready for restyle/verify)")
    else:
        print(json.dumps(skeleton if inv is None else inv, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
