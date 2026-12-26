#!/usr/bin/env python3
"""embed_assets.py <figure.svg> <asset_map.json> [style_config.json]
                  [--asset-dir DIR] [--no-auto-place] [--report PATH]

v3.2 asset injection with collision-aware automatic placement.

1. Placeholder slots: <g class="asset-slot" data-asset="ID" x y width height/>
2. Image references:  <image href="sample_tube.svg" .../>  (also xlink:href)
3. id/class/aria-label/title matched group/element (self-drawn icon) -> replaced
   by the real provided asset scaled to that element's bbox.
4. Auto-placement (default on): any asset assigned to this figure in
   asset_map.json but not yet present is placed:
     a. inside the node rect whose label matches asset-id tokens (token / prefix),
     b. else at the position hint (top-right etc.) or a consistent top-right
        corner of the canvas (same rule across figures).
   Embedded groups carry data-asset="ID"; optional --report writes placements.

Accepts canonical asset_map/v3 (from normalize_assets_map.py) as well as legacy
shapes via extract_entries(). Asset source resolution: canonical source_file_abs,
source_file relative to map/SVG/--asset-dir, or <asset_dir>/<id>.svg.
Recolor rules come from style_config.asset_registry[ID].recolor (or mapping
entry recolor). SVG assets embed real vector geometry; raster assets embed as
base64 data URI (honestly recorded).
Stdlib only.
"""
import base64
import json
import mimetypes
import os
import re
import sys
import xml.etree.ElementTree as ET

from normalize_assets_map import extract_entries, find_source_file, norm_id, scan_svg, stem_of

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

HEX_RE = re.compile(r"^#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?$")


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def q(tag):
    return f"{{{SVG_NS}}}{tag}"


def get_href(el):
    return el.get("href") or el.get(f"{{{XLINK_NS}}}href") or el.get("xlink:href")


def collect_hex_maps(obj, out):
    if isinstance(obj, dict):
        if obj and all(isinstance(k, str) and HEX_RE.match(k.strip()) and isinstance(v, str) and HEX_RE.match(v.strip())
                       for k, v in obj.items()):
            for k, v in obj.items():
                out[k.strip().lower()] = v.strip().lower()
            return
        for v in obj.values():
            collect_hex_maps(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_hex_maps(v, out)


def recolor_text(frag, rules):
    for src, dst in rules.items():
        frag = re.sub(re.escape(src), dst, frag, flags=re.IGNORECASE)
    return frag


def load_asset(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".svg":
        tree = ET.parse(path)
        root = tree.getroot()
        vb = root.get("viewBox")
        w = h = None
        if vb:
            parts = re.split(r"[ ,]+", vb.strip())
            if len(parts) == 4:
                try:
                    w, h = float(parts[2]), float(parts[3])
                except ValueError:
                    pass
        if w is None:
            m = re.match(r"([\d.]+)", str(root.get("width", "") or ""))
            w = float(m.group(1)) if m else 100.0
        if h is None:
            m = re.match(r"([\d.]+)", str(root.get("height", "") or ""))
            h = float(m.group(1)) if m else 100.0
        frag = []
        for el in root:
            inner = "".join(ET.tostring(c, encoding="unicode") for c in el) if local(el.tag) == "defs" else ET.tostring(el, encoding="unicode")
            frag.append(inner)
        text = "\n".join(frag)
        text = re.sub(r' xmlns(?::\w+)?="[^"]+"', "", text)
        text = re.sub(r"<(?!/)(\w+):", r"<\1", text)
        text = re.sub(r"</(\w+):", r"</\1", text)
        return {"kind": "svg", "content": text, "w": w, "h": h}
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    mime = mimetypes.guess_type(path)[0] or "image/png"
    return {"kind": "raster", "content": f"data:{mime};base64,{b64}", "w": 64.0, "h": 64.0}


def build_group(asset_id, asset, x, y, width, height, recolor_rules):
    scale = min(float(width) / asset["w"], float(height) / asset["h"]) if asset["w"] and asset["h"] else 1.0
    g = ET.Element(q("g"))
    g.set("class", "asset")
    g.set("data-asset", asset_id)
    g.set("transform", f"translate({float(x):.1f} {float(y):.1f}) scale({scale:.3f})")
    if asset["kind"] == "svg":
        frag = recolor_text(asset["content"], recolor_rules)
        wrapper = ET.fromstring(f'<g xmlns="{SVG_NS}">{frag}</g>')
        for child in list(wrapper):
            g.append(child)
    else:
        img = ET.SubElement(g, q("image"))
        img.set("x", "0"); img.set("y", "0")
        img.set("width", f"{asset['w']:g}"); img.set("height", f"{asset['h']:g}")
        img.set("href", asset["content"])
    return g


# ---------- geometry helpers (no transforms) ----------

def parse_viewbox(root):
    vb = root.get("viewBox")
    if vb:
        parts = re.split(r"[ ,]+", vb.strip())
        if len(parts) == 4:
            try:
                return [float(p) for p in parts]
            except ValueError:
                pass
    try:
        w = float(re.match(r"[\d.]+", str(root.get("width", "800"))).group(0))
        h = float(re.match(r"[\d.]+", str(root.get("height", "600"))).group(0))
        return [0.0, 0.0, w, h]
    except Exception:
        return [0.0, 0.0, 800.0, 600.0]


def element_bbox(el):
    tag = local(el.tag)
    try:
        f = lambda v, d=0.0: float(v) if v not in (None, "") else d
        if tag == "rect":
            x, y, w, h = f(el.get("x")), f(el.get("y")), f(el.get("width")), f(el.get("height"))
            return (x, y, x + w, y + h) if w > 0 and h > 0 else None
        if tag == "circle":
            cx, cy, r = f(el.get("cx")), f(el.get("cy")), f(el.get("r"))
            return (cx - r, cy - r, cx + r, cy + r) if r > 0 else None
        if tag == "ellipse":
            cx, cy, rx, ry = f(el.get("cx")), f(el.get("cy")), f(el.get("rx")), f(el.get("ry"))
            return (cx - rx, cy - ry, cx + rx, cy + ry) if rx > 0 and ry > 0 else None
        if tag == "image":
            x, y, w, h = f(el.get("x")), f(el.get("y")), f(el.get("width")), f(el.get("height"))
            return (x, y, x + w, y + h) if w > 0 and h > 0 else None
        if tag in ("line",):
            x1, y1, x2, y2 = f(el.get("x1")), f(el.get("y1")), f(el.get("x2")), f(el.get("y2"))
            return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        if tag in ("polygon", "polyline"):
            nums = [float(v) for v in re.findall(r"-?[\d.]+", el.get("points", "") or "")]
            if len(nums) >= 2:
                xs, ys = nums[0::2], nums[1::2]
                return (min(xs), min(ys), max(xs), max(ys))
        if tag == "g":
            boxes = [element_bbox(c) for c in el]
            boxes = [b for b in boxes if b]
            if boxes:
                return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))
    except Exception:
        return None
    return None


def rects_with_labels(root):
    """Return list of label-bearing object boxes {x,y,w,h,label,shape}."""
    vb = parse_viewbox(root)
    rects, texts = [], []
    for el in root.iter():
        tag = local(el.tag)
        if tag in ("rect", "circle", "ellipse", "polygon", "polyline"):
            if tag == "rect" and el.get("class") == "background":
                continue
            b = element_bbox(el)
            if not b:
                continue
            x1, y1, x2, y2 = b
            if (x1 <= vb[0] and y1 <= vb[1] and (x2 - x1) >= vb[2] * 0.95
                    and (y2 - y1) >= vb[3] * 0.95):
                continue
            rects.append({"x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1,
                          "label": "", "shape": tag})
        elif tag == "text":
            t = "".join(el.itertext()).strip()
            if t:
                try:
                    tx = float(el.get("x", 0) or 0)
                    ty = float(el.get("y", 0) or 0)
                except ValueError:
                    tx = ty = 0
                texts.append((tx, ty, t))
    for tx, ty, t in texts:
        best = None
        for r in rects:
            if r["x"] - 4 <= tx <= r["x"] + r["w"] + 4 and r["y"] <= ty <= r["y"] + r["h"] + 14:
                area = r["w"] * r["h"]
                if best is None or area < best[0]:
                    best = (area, r)
        if best is not None:
            best[1]["label"] = (best[1]["label"] + " " + t).strip()
    return rects, vb


SYNONYM_GROUPS = [
    {"tube", "testtube", "sample", "vial", "试管", "样品"},
    {"incubator", "culture", "oven", "chamber", "培养箱", "培养"},
    {"reader", "plate", "microplate", "detector", "assay", "spectro", "酶标仪", "读板", "检测仪", "孔板"},
    {"flask", "beaker", "bottle", "vessel", "烧瓶", "烧杯", "瓶"},
    {"microscope", "scope", "显微镜"},
    {"centrifuge", "spin", "离心机", "离心"},
    {"pcr", "cycler", "thermal", "扩增仪"},
    {"gel", "electrophoresis", "电泳"},
    {"cell", "dish", "细胞", "培养皿"},
    {"pipette", "pipet", "tip", "移液器", "移液枪", "枪头"},
    {"dna", "helix", "核酸"},
    {"rna", "核酸"},
    {"protein", "enzyme", "catalyst", "蛋白", "酶", "催化剂"},
    {"substrate", "reactant", "底物", "反应物"},
    {"product", "output", "产物", "输出"},
    {"antibody", "抗体"},
    {"bacteria", "microbe", "菌"},
    {"mouse", "animal", "小鼠", "动物"},
]
SYN_LOWER = [{x.lower() for x in g} for g in SYNONYM_GROUPS]
ASSET_STOP = {"icon", "asset", "img", "image", "svg", "png", "flat", "new", "v1", "v2"}


def _id_tokens(asset_id):
    aid = str(asset_id or "")
    aid = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", aid)
    raw = [t.lower() for t in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", aid) if t]
    toks = [t for t in raw if len(t) >= 2 and t not in ASSET_STOP]
    # keep joined form for camelCase ids too
    compact = "".join(raw)
    return toks, compact


def _synonyms(tokens, compact):
    out = set(tokens)
    if compact:
        out.add(compact)
    for group in SYN_LOWER:
        hit = any(t in group for t in out) or any(any(t in g or g in t for g in group) for t in tokens if len(t) >= 3)
        if hit:
            out |= group
    return out


def token_match(asset_id, label):
    if not label:
        return False
    lab_raw = str(label).lower()
    lab_compact = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", lab_raw)
    toks, compact = _id_tokens(asset_id)
    sem = _synonyms(toks, compact)
    for tok in sem:
        if len(tok) >= 2 and (tok in lab_raw or tok in lab_compact):
            return True
    # reverse direction: a meaningful label word contained in the asset id
    lab_words = [w for w in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", lab_raw) if len(w) >= 3]
    for w in lab_words:
        if w in compact or any(w in s or s in w for s in sem if len(s) >= 3):
            return True
    for tok in toks:
        if tok in lab_raw or (len(tok) >= 4 and len(lab_compact) >= 4 and tok[:4] == lab_compact[:4]):
            return True
    return False


def asset_meta_text(path, cache):
    """Extract title/desc/aria-label hints from an asset SVG (cached)."""
    if not path or path in cache:
        return cache.get(path, "")
    text = ""
    if path.lower().endswith(".svg"):
        try:
            root = ET.parse(path).getroot()
            parts = []
            for el in root.iter():
                tag = local(el.tag)
                if tag in ("title", "desc"):
                    parts.append("".join(el.itertext()).strip())
                for a in ("aria-label", "id", "class"):
                    v = el.get(a)
                    if v:
                        parts.append(v)
            text = " ".join(p for p in parts if p)
        except Exception:
            text = ""
    cache[path] = text
    return text


def semantic_label_match(asset_id, entry, label, source_path, meta_cache):
    """Return match source ('id'/'source-stem'/'asset-metadata') or ''."""
    if not label:
        return ""
    if token_match(asset_id, label):
        return "id"
    sf = entry.get("source_file") if isinstance(entry, dict) else ""
    stem = stem_of(sf or "")
    if stem and stem.lower() != str(asset_id).lower() and token_match(stem, label):
        return "source-stem"
    meta = asset_meta_text(source_path, meta_cache)
    if meta and token_match(meta, label):
        return "asset-metadata"
    return ""


# ---------- collision-aware placement helpers ----------

def text_boxes(root):
    """Approximate bboxes (x0,y0,x1,y1) of all <text> labels in the figure."""
    out = []
    for el in root.iter():
        if local(el.tag) != "text":
            continue
        txt = "".join(el.itertext()).strip()
        if not txt:
            continue
        try:
            x = float(el.get("x", 0) or 0)
            y = float(el.get("y", 0) or 0)
        except ValueError:
            x = y = 0.0
        try:
            fs = float(str(el.get("font-size") or 16).replace("px", "").strip())
        except ValueError:
            fs = 16.0
        anchor = (el.get("text-anchor") or "start").lower()
        w = len(txt) * fs * 0.6
        x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        out.append((x0, y - fs * 0.9, x0 + w, y + fs * 0.3))
    return out


def box_overlap(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy


def placement_score(rect_box, tboxes, placed_boxes):
    """Penalise overlap with text labels (x2) and already-placed assets."""
    return (2.0 * sum(box_overlap(rect_box, b) for b in tboxes)
            + sum(box_overlap(rect_box, b) for b in placed_boxes))


def main():
    args = sys.argv[1:]
    asset_dir = None
    auto_place = True
    report_path = None
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--asset-dir" and i + 1 < len(args):
            asset_dir = args[i + 1]; i += 2
        elif args[i] == "--report" and i + 1 < len(args):
            report_path = args[i + 1]; i += 2
        elif args[i] == "--no-auto-place":
            auto_place = False; i += 1
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 2:
        print("usage: embed_assets.py <figure.svg> <asset_map.json> [style_config.json] "
              "[--asset-dir DIR] [--no-auto-place] [--report PATH]")
        sys.exit(2)
    svg_path, map_path = positional[0], positional[1]
    cfg = {}
    if len(positional) > 2:
        with open(positional[2], encoding="utf-8-sig") as f:
            cfg = json.load(f)

    with open(map_path, encoding="utf-8-sig") as f:
        amap = json.load(f)

    series_dir = os.path.dirname(os.path.abspath(svg_path))
    if asset_dir is None:
        # prefer directory of the input series (two levels up from output/figures)
        cand = os.path.abspath(os.path.join(series_dir, "..", "..", "inputs", "series"))
    else:
        cand = asset_dir
    base_dir = os.path.dirname(os.path.abspath(map_path))
    search_dir = asset_dir or (cand if os.path.isdir(cand) else series_dir)

    tree = ET.parse(svg_path)
    root = tree.getroot()
    fid = stem_of(svg_path)
    vb = parse_viewbox(root)

    entries = extract_entries(amap, {fid})
    # canonical absolute paths + recolor from mapping entries if present
    map_recolors = {}
    if isinstance(amap, dict) and isinstance(amap.get("mapping"), list):
        for m in amap["mapping"]:
            if isinstance(m, dict) and m.get("asset_id"):
                aid = norm_id(m["asset_id"])
                if m.get("source_file_abs") and aid in entries:
                    entries[aid]["source_file_abs"] = m["source_file_abs"]
                if m.get("recolor"):
                    map_recolors[aid] = m["recolor"]
    registry = cfg.get("asset_registry", {}) if isinstance(cfg, dict) else {}

    def find_asset(aid, hint_name=None):
        e = entries.get(aid) or {}
        cands = []
        if e.get("source_file_abs"):
            cands.append(e["source_file_abs"])
        sf = e.get("source_file")
        if sf:
            cands += [sf, os.path.join(base_dir, sf), os.path.join(search_dir, os.path.basename(sf)),
                      os.path.join(series_dir, os.path.basename(sf))]
        if hint_name:
            cands += [os.path.join(base_dir, hint_name), os.path.join(search_dir, hint_name),
                      os.path.join(series_dir, hint_name),
                      os.path.join(search_dir, os.path.splitext(hint_name)[0] + ".svg")]
        for ext in (".svg", ".png", ".jpg", ".jpeg"):
            cands.append(os.path.join(search_dir, aid + ext))
        cands.append(os.path.join(series_dir, aid + ".svg"))
        for p in cands:
            if p and os.path.exists(p):
                return p
        return find_source_file(sf or aid + ".svg", series_dir if not os.path.isdir(search_dir) else search_dir, base_dir)

    def recolor_for(aid):
        rules = {}
        collect_hex_maps((registry.get(aid) or {}).get("recolor"), rules)
        if not rules:
            collect_hex_maps(map_recolors.get(aid), rules)
        if not rules:
            collect_hex_maps((entries.get(aid) or {}).get("extra", {}).get("recolor"), rules)
        return rules

    def id_for_filename(fn):
        stem = norm_id(stem_of(fn))
        for aid, e in entries.items():
            if norm_id(stem_of(e.get("source_file", ""))) == stem or aid == stem:
                return aid
        return stem

    changed = 0
    missing = []
    placements = []
    embedded_ids = set()
    asset_warnings = []
    meta_cache = {}

    # collect existing data-asset marks
    def existing_marks():
        return {norm_id(el.get("data-asset")) for el in root.iter() if el.get("data-asset")}
    marks = existing_marks()

    # 1) placeholder slots
    for el in list(root.iter()):
        if local(el.tag) == "g" and el.get("class") == "asset-slot":
            aid = norm_id(el.get("data-asset") or "")
            p = find_asset(aid)
            if not p:
                missing.append(aid)
                continue
            x, y = float(el.get("x", 0) or 0), float(el.get("y", 0) or 0)
            w, h = float(el.get("width", 64) or 64), float(el.get("height", 64) or 64)
            grp = build_group(aid, load_asset(p), x, y, w, h, recolor_for(aid))
            parent = next((par for par in root.iter() if el in list(par)), None)
            if parent is not None:
                idx = list(parent).index(el)
                parent.remove(el)
                parent.insert(idx, grp)
                changed += 1
                embedded_ids.add(aid)
                placements.append({"asset_id": aid, "figure_id": fid, "mode": "slot", "x": x, "y": y, "w": w, "h": h})

    # 2) <image href="asset.svg">
    for el in list(root.iter()):
        if local(el.tag) != "image":
            continue
        href = get_href(el)
        if not href or href.startswith("data:"):
            continue
        aid = id_for_filename(href)
        p = find_asset(aid, os.path.basename(href))
        if not p:
            missing.append(href)
            continue
        x = float(el.get("x", 0) or 0); y = float(el.get("y", 0) or 0)
        w = float(el.get("width", 64) or 64); h = float(el.get("height", 64) or 64)
        grp = build_group(aid, load_asset(p), x, y, w, h, recolor_for(aid))
        parent = next((par for par in root.iter() if el in list(par)), None)
        if parent is not None:
            idx = list(parent).index(el)
            parent.remove(el)
            parent.insert(idx, grp)
            changed += 1
            embedded_ids.add(aid)
            placements.append({"asset_id": aid, "figure_id": fid, "mode": "image-href", "x": x, "y": y, "w": w, "h": h})

    marks = existing_marks() | embedded_ids

    # 3) replace self-drawn elements whose id/class/aria-label/title match an asset
    for aid, e in list(entries.items()):
        if aid in marks:
            continue
        target_el = None
        for el in root.iter():
            if local(el.tag) == "defs":
                continue
            hints = " ".join(str(el.get(a) or "") for a in ("id", "class", "aria-label"))
            hints = (hints + " " + ("".join(t.text or "" for t in el if local(t.tag) == "title"))).lower()
            hints_n = norm_id(hints) or ""
            if aid and (aid == hints_n or (len(aid) >= 4 and aid in hints_n)):
                b = element_bbox(el)
                if b and (b[2] - b[0]) > 2 and (b[3] - b[1]) > 2:
                    target_el = el
                    break
        if target_el is not None:
            p = find_asset(aid)
            if not p:
                missing.append(aid)
                continue
            b = element_bbox(target_el)
            x, y, w, h = b[0], b[1], b[2] - b[0], b[3] - b[1]
            grp = build_group(aid, load_asset(p), x, y, w, h, recolor_for(aid))
            parent = next((par for par in root.iter() if target_el in list(par)), None)
            if parent is not None:
                idx = list(parent).index(target_el)
                parent.remove(target_el)
                parent.insert(idx, grp)
                changed += 1
                embedded_ids.add(aid)
                placements.append({"asset_id": aid, "figure_id": fid, "mode": "id-replace", "x": x, "y": y, "w": w, "h": h})
                marks.add(aid)

    # 4) auto-place remaining assets assigned to this figure
    marks = existing_marks() | embedded_ids
    if auto_place:
        rects, vb2 = rects_with_labels(root)
        tboxes = text_boxes(root)
        placed_boxes = [(pl["x"], pl["y"], pl["x"] + pl["w"], pl["y"] + pl["h"])
                        for pl in placements if pl.get("figure_id") == fid]
        for aid, e in list(entries.items()):
            if aid in marks:
                continue
            assigned = e.get("figures") or []
            if fid not in assigned and assigned:
                continue
            p = find_asset(aid)
            if not p:
                missing.append(aid)
                continue
            reg_entry = registry.get(aid) if isinstance(registry, dict) else None
            reg_entry = reg_entry if isinstance(reg_entry, dict) else {}
            size = 48.0
            if isinstance(reg_entry.get("size"), (int, float)):
                size = min(max(float(reg_entry["size"]), 16.0), 160.0)
            elif isinstance(reg_entry.get("scale"), (int, float)):
                size = min(max(48.0 * float(reg_entry["scale"]), 16.0), 160.0)
            place = None
            # 0) explicit placement / position in style_config.asset_registry
            explicit = str(reg_entry.get("placement") or reg_entry.get("position") or "").strip().lower()
            margin = 20.0
            corners = [
                ("top-right", vb2[0] + vb2[2] - size - margin, vb2[1] + margin),
                ("top-left", vb2[0] + margin, vb2[1] + margin),
                ("bottom-right", vb2[0] + vb2[2] - size - margin, vb2[1] + vb2[3] - size - margin),
                ("bottom-left", vb2[0] + margin, vb2[1] + vb2[3] - size - margin),
            ]
            explicit_xy = reg_entry.get("xy") if isinstance(reg_entry.get("xy"), dict) else None
            if explicit_xy and all(isinstance(explicit_xy.get(k), (int, float)) for k in ("x", "y")):
                w = float(explicit_xy.get("w", size)) if isinstance(explicit_xy.get("w"), (int, float)) else size
                h = float(explicit_xy.get("h", size)) if isinstance(explicit_xy.get("h"), (int, float)) else size
                place = {"mode": "explicit-placement", "x": float(explicit_xy["x"]), "y": float(explicit_xy["y"]),
                         "w": w, "h": h}
            elif explicit in dict((c[0], c) for c in corners):
                _, ex, ey = dict((c[0], c) for c in corners)[explicit]
                place = {"mode": "explicit-placement", "corner": explicit, "x": ex, "y": ey,
                         "w": size, "h": size}
            if place is None:
                # a) node-label match among all label-bearing object shapes
                candidates = []
                for r in rects:
                    msrc = semantic_label_match(aid, e, r.get("label", ""), p, meta_cache)
                    if msrc:
                        candidates.append((r, msrc))
                if candidates:
                    r, match_src = min(candidates, key=lambda rr: rr[0]["w"] * rr[0]["h"])
                    sz = min(max(min(r["w"] * 0.22, r["h"] * 0.42), 20.0), 64.0)
                    pad = 6.0
                    cand_pos = [
                        ("top-right", r["x"] + r["w"] - sz - pad, r["y"] + pad),
                        ("top-left", r["x"] + pad, r["y"] + pad),
                        ("bottom-right", r["x"] + r["w"] - sz - pad, r["y"] + r["h"] - sz - pad),
                        ("bottom-left", r["x"] + pad, r["y"] + r["h"] - sz - pad),
                    ]
                    scored = []
                    for idx, (pname, px, py) in enumerate(cand_pos):
                        sc = placement_score((px, py, px + sz, py + sz), tboxes, placed_boxes)
                        scored.append((sc, idx, pname, px, py))
                    best = min(scored, key=lambda t: (t[0], t[1]))
                    place = {"mode": "node-label", "position": best[2],
                             "x": best[3], "y": best[4], "w": sz, "h": sz,
                             "matched_label": r.get("label", ""),
                             "semantic_match": True,
                             "semantic_source": match_src,
                             "text_overlap": round(best[0], 2)}
                elif assigned and fid in assigned:
                    # b) consistent canvas corner, collision-aware (fixed priority on ties)
                    scored = []
                    for idx, (cname, cx, cy) in enumerate(corners):
                        sc = placement_score((cx, cy, cx + size, cy + size), tboxes, placed_boxes)
                        scored.append((sc, idx, cname, cx, cy))
                    best = min(scored, key=lambda t: (t[0], t[1]))
                    place = {"mode": "consistent-corner", "corner": best[2],
                             "x": best[3], "y": best[4], "w": size, "h": size,
                             "semantic_match": False,
                             "semantic_source": "canvas-corner",
                             "text_overlap": round(best[0], 2)}
                    asset_warnings.append(
                        f"asset {aid}: no label semantic match; placed at {best[2]} corner of {fid}")
            if place is None:
                # not assigned to this figure: skip silently
                continue
            grp = build_group(aid, load_asset(p), place["x"], place["y"], place["w"], place["h"], recolor_for(aid))
            root.append(grp)
            changed += 1
            embedded_ids.add(aid)
            placements.append({"asset_id": aid, "figure_id": fid, **place})
            placed_boxes.append((place["x"], place["y"], place["x"] + place["w"], place["y"] + place["h"]))
            marks.add(aid)

    if missing:
        print(f"WARNING: asset(s) not found / not embedded: {missing}")
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    print(f"embedded {changed} asset occurrence(s) into {svg_path}")
    for pl in placements:
        print(f"  placed {pl['asset_id']} via {pl['mode']} at ({pl['x']:.0f},{pl['y']:.0f}) {pl['w']:.0f}x{pl['h']:.0f}")

    if report_path:
        data = {"figure_id": fid, "svg": svg_path, "embedded_count": changed,
                "embedded_assets": sorted(embedded_ids), "placements": placements,
                "missing": missing, "warnings": asset_warnings}
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
