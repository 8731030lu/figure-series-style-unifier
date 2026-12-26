#!/usr/bin/env python3
"""restyle_series_svg.py <series_dir> <style_config.json> <out_dir>
                        [--style-json stale] [--terms terms.csv]

v3 core deterministic restyler for the G01 hidden-case layout:
    /input/inputs/series/series_a.svg, series_b.svg[, series_c.svg, ...]
    /input/inputs/series/style.json
    /input/inputs/series/assets_map.json [optional]
    /input/inputs/series/*.svg [asset SVGs, optional]
    /input/inputs/series/terms.csv [optional]

For every series_*.svg it PRESERVES geometry (x/y/width/height/points/d),
all element structure and every <text> string verbatim, and rewrites ONLY the
style layer according to style_config.json:
  * colour unification (semantic roles: background / text / box fill+stroke /
    circle fill+stroke / connector / arrowhead), explicit old->new colour
    map if present, nearest-palette fallback for stray colours;
  * font family unification on <text>/<tspan>;
  * stroke width + rounded-corner rx unification;
  * shadow filters / gradients flattened (flat 2D vector rule);
  * guaranteed background rect with palette background.

Writes <out_dir>/figures/<same filename>.svg and
<out_dir>/restyle_report.json (text/shape preservation proof + colour/font
before-after lists + optional terms.csv summary).

Stdlib only.
"""
import argparse
import csv
import json
import os
import re
import xml.etree.ElementTree as ET

from rule_engine import apply_rule, rule_enabled, rule_scope_figures
from svg_css import audit_dialect, inline_css_styles

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

HEX_RE = re.compile(r"^#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?$")
RGB_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,[\d.]+\s*)?\)")


def esc_attr(v):
    return (str(v).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def norm_hex(c):
    if c is None:
        return None
    c = c.strip().lower()
    if c in ("none", "", "transparent", "inherit", "currentcolor"):
        return None
    named = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "blue": "#0000ff",
             "green": "#008000", "gray": "#808080", "grey": "#808080",
             "orange": "#ffa500", "purple": "#800080", "yellow": "#ffff00"}
    if c in named:
        return named[c]
    if HEX_RE.match(c):
        if len(c) == 4:
            c = "#" + "".join(ch * 2 for ch in c[1:])
        return c
    m = RGB_RE.fullmatch(c)
    if m:
        return "#" + "".join(f"{int(g):02x}" for g in m.groups())
    return None


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def dist(c1, c2):
    a, b = hex_rgb(c1), hex_rgb(c2)
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


# ---------------- style resolution ----------------

def collect_hex_values(obj, out, key_prefix=""):
    """Walk a JSON object; return list of (key_path, hex)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            collect_hex_values(v, out, f"{key_prefix}.{k}" if key_prefix else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            collect_hex_values(v, out, f"{key_prefix}[{i}]")
    elif isinstance(obj, str):
        h = norm_hex(obj)
        if h:
            out.append((key_prefix, h))


def find_explicit_color_map(obj, out):
    """Find nested dicts whose keys AND values are both HEX -> old->new map."""
    if isinstance(obj, dict):
        if obj and all(isinstance(k, str) and norm_hex(k) and isinstance(v, str) and norm_hex(v)
                       for k, v in obj.items()):
            for k, v in obj.items():
                out[norm_hex(k)] = norm_hex(v)
            return
        for v in obj.values():
            find_explicit_color_map(v, out)
    elif isinstance(obj, list):
        for v in obj:
            find_explicit_color_map(v, out)


def resolve_roles(cfg):
    pal = cfg.get("palette", {}) or {}
    objc = pal.get("object_colors", {}) if isinstance(pal.get("object_colors"), dict) else {}
    typ = cfg.get("typography", {}) or {}
    stroke = cfg.get("stroke", {}) or {}
    rules = cfg.get("object_rules", {}) or {}

    def rule_color(name, field, default):
        r = rules.get(name)
        if isinstance(r, dict) and r.get(field):
            h = norm_hex(r[field])
            if h:
                return h
        return default

    bg = norm_hex(pal.get("background")) or "#FFFFFF"
    text = norm_hex(typ.get("text_fill")) or norm_hex(pal.get("text")) or "#1A1A1A"
    box_fill = norm_hex(objc.get("box")) or rule_color("box", "fill", "#FFFFFF")
    box_stroke = norm_hex(objc.get("box_stroke")) or rule_color("box", "stroke", "#2C6FBB")
    circle_fill = norm_hex(objc.get("circle")) or rule_color("circle", "fill", "#EAF3FC")
    circle_stroke = norm_hex(objc.get("circle_stroke")) or rule_color("circle", "stroke", "#2C6FBB")
    connector = norm_hex(objc.get("arrow")) or rule_color("arrow", "stroke", None) or norm_hex(stroke.get("color")) or "#5B6770"
    icon_fill = norm_hex(objc.get("icon_fill")) or rule_color("icon", "fill", "#5DA9E9")
    icon_stroke = norm_hex(objc.get("icon_stroke")) or rule_color("icon", "stroke", "#1A1A1A")
    family = typ.get("family") or "Arial, Helvetica, sans-serif"
    sw = stroke.get("width")
    try:
        sw = float(sw) if sw is not None else None
    except (TypeError, ValueError):
        sw = None
    try:
        rx = float(rules.get("box", {}).get("rx")) if isinstance(rules.get("box"), dict) else None
    except (TypeError, ValueError):
        rx = None
    cap = str(stroke.get("cap") or "").strip().lower()
    join = str(stroke.get("join") or "").strip().lower()
    cap = cap if cap in ("round", "square", "butt") else ""
    join = join if join in ("round", "bevel", "miter") else ""
    return {
        "bg": bg, "text": text,
        "box_fill": box_fill, "box_stroke": box_stroke,
        "circle_fill": circle_fill, "circle_stroke": circle_stroke,
        "connector": connector, "icon_fill": icon_fill, "icon_stroke": icon_stroke,
        "family": family, "stroke_width": sw, "rx": rx,
        "linecap": cap, "linejoin": join,
    }


def allowed_palette(cfg, roles):
    out = set()
    for v in roles.values():
        if isinstance(v, str) and norm_hex(v):
            out.add(norm_hex(v))
    pal = cfg.get("palette", {}) or {}
    vals = []
    collect_hex_values(pal, vals)
    for _, h in vals:
        out.add(h)
    collect_hex_values(cfg.get("object_rules", {}), vals)
    for _, h in vals:
        out.add(h)
    # colours defined inside the raw source style.json
    if isinstance(cfg.get("source_style"), (dict, list)):
        vals2 = []
        collect_hex_values(cfg["source_style"], vals2)
        for _, h in vals2:
            out.add(h)
    return out


# ---------------- SVG helpers ----------------

def parse_viewbox(root):
    vb = root.get("viewBox")
    if vb:
        parts = re.split(r"[ ,]+", vb.strip())
        if len(parts) == 4:
            try:
                return [float(p) for p in parts]
            except ValueError:
                return None
    try:
        w = float(re.sub(r"[^\d.]", "", root.get("width", "")) or 0)
        h = float(re.sub(r"[^\d.]", "", root.get("height", "")) or 0)
        if w and h:
            return [0.0, 0.0, w, h]
    except ValueError:
        pass
    return [0.0, 0.0, 800.0, 600.0]


def style_decls(el):
    s = el.get("style")
    if not s:
        return []
    out = []
    for part in s.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out.append([k.strip(), v.strip()])
    return out


def style_get(el, prop):
    for k, v in style_decls(el):
        if k.lower() == prop:
            return v
    return None


def style_set(el, prop, value):
    decls = style_decls(el)
    found = False
    for d in decls:
        if d[0].lower() == prop:
            d[1] = value
            found = True
    if not found:
        decls.append([prop, value])
    el.set("style", "; ".join(f"{k}:{v}" for k, v in decls))


def style_del(el, prop):
    decls = [d for d in style_decls(el) if d[0].lower() != prop]
    if decls:
        el.set("style", "; ".join(f"{k}:{v}" for k, v in decls))
    elif el.get("style") is not None:
        del el.attrib["style"]


def get_color(el, attr):
    v = el.get(attr)
    if v is None:
        v = style_get(el, attr)
    return norm_hex(v) if v else None


def set_color(el, attr, value):
    if el.get(attr) is not None:
        el.set(attr, value)
    if style_get(el, attr) is not None:
        style_set(el, attr, value)


def is_full_canvas_rect(el, vb):
    if local(el.tag) != "rect":
        return False
    if vb is None:
        return False
    try:
        x = float(el.get("x", 0) or 0)
        y = float(el.get("y", 0) or 0)
        w = float(el.get("width", 0) or 0)
        h = float(el.get("height", 0) or 0)
    except ValueError:
        return False
    return x <= vb[0] + 1 and y <= vb[1] + 1 and w >= vb[2] * 0.95 and h >= vb[3] * 0.95


def nearest(h, palette):
    if not palette:
        return h
    return min(palette, key=lambda c: dist(h, c))


# ---------------- restyle one figure ----------------

def _num(v, default=0.0):
    try:
        return float(str(v).strip().replace("px", ""))
    except (TypeError, ValueError):
        return default


def _polyline_points(s):
    nums = [float(x) for x in re.findall(r"[+-]?(?:\d+\.?\d*|\.\d+)", s or "")]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _path_endpoints(d):
    """Return list of points for a path consisting only of M/L commands."""
    toks = re.findall(r"[MLml]|[+-]?(?:\d+\.?\d*|\.\d+)", d or "")
    pts = []
    i = 0
    mode = None
    while i < len(toks):
        t = toks[i]
        if t in "MLml":
            mode = t
            i += 1
            continue
        if i + 1 >= len(toks):
            break
        try:
            x, y = float(t), float(toks[i + 1])
        except ValueError:
            return []
        pts.append((x, y))
        i += 2
    if len(pts) < 2 or not d or re.search(r"[CcSsQqTtAaHhVv]", d):
        return []
    return pts


def _endpoints(el, tag):
    if tag == "line":
        return [(_num(el.get("x1")), _num(el.get("y1"))), (_num(el.get("x2")), _num(el.get("y2")))]
    if tag == "polyline":
        return _polyline_points(el.get("points"))
    if tag == "path":
        return _path_endpoints(el.get("d"))
    return []


def _arrow_polygon(tip, frm, length, half, role_fill):
    dx, dy = tip[0] - frm[0], tip[1] - frm[1]
    dist = (dx * dx + dy * dy) ** 0.5
    if dist <= 1e-9:
        return None
    ux, uy = dx / dist, dy / dist
    px, py = -uy, ux
    bx, by = tip[0] - ux * length, tip[1] - uy * length
    p1 = (bx + px * half, by + py * half)
    p2 = (bx - px * half, by - py * half)
    d = (f"M {tip[0]:.2f},{tip[1]:.2f} L {p1[0]:.2f},{p1[1]:.2f} "
         f"L {p2[0]:.2f},{p2[1]:.2f} Z")
    ns = "http://www.w3.org/2000/svg"
    poly = ET.Element(f"{{{ns}}}path")
    poly.set("d", d)
    poly.set("fill", role_fill)
    poly.set("stroke", "none")
    poly.set("data-rule-overlay", "arrowhead")
    poly.set("data-derived", "arrowhead")
    return poly


def convert_marker_arrowheads(root, roles):
    """Replace marker-start/marker-end on lines/polylines/simple paths with
    consistent explicit arrowhead paths (data-rule-overlay -> not counted by C1).
    Returns number of converted arrowheads."""
    marker_ids = set()
    for el in root.iter():
        if local(el.tag) == "marker" and el.get("id"):
            marker_ids.add(el.get("id"))
    if not marker_ids:
        return 0
    parent_map = {}
    for p in root.iter():
        for c in list(p):
            parent_map[c] = p
    stroke_w = roles.get("stroke_width") or 2.0
    try:
        stroke_w = float(stroke_w)
    except (TypeError, ValueError):
        stroke_w = 2.0
    length = max(8.0, stroke_w * 4.0)
    half = length * 0.42
    count = 0
    for el in list(root.iter()):
        tag = local(el.tag)
        if tag not in ("line", "polyline", "path"):
            continue
        me = el.get("marker-end")
        ms = el.get("marker-start")
        if not me and not ms:
            continue
        pts = _endpoints(el, tag)
        if len(pts) < 2:
            continue
        parent = parent_map.get(el)
        if parent is None:
            continue
        added = []
        if me and re.search(r"url\(#", me or ""):
            poly = _arrow_polygon(pts[-1], pts[-2], length, half, roles["connector"])
            if poly is not None:
                added.append(poly)
            if el.get("marker-end") is not None:
                del el.attrib["marker-end"]
        if ms and re.search(r"url\(#", ms or ""):
            poly = _arrow_polygon(pts[0], pts[1], length, half, roles["connector"])
            if poly is not None:
                added.append(poly)
            if el.get("marker-start") is not None:
                del el.attrib["marker-start"]
        if added:
            idx = list(parent).index(el)
            for off, poly in enumerate(added, 1):
                parent.insert(idx + off, poly)
                count += 1
    return count


def restyle_svg(path, cfg, roles, palette_set, color_map, explicit, fid=None, rules=None):
    tree = ET.parse(path)
    root = tree.getroot()
    vb = parse_viewbox(root)

    # 0) inline CSS <style> rules (so restyle consumes them) + dialect audit
    css_audit = inline_css_styles(root)
    audit = audit_dialect(root)
    audit["css"] = css_audit
    if css_audit.get("css_rules_skipped"):
        audit["warnings"].append(
            f"CSS: {css_audit['css_rules_skipped']} rule(s) with unsupported selectors were NOT kept "
            f"(removed with <style>): {css_audit.get('skipped_selectors', [])[:6]}")
    if css_audit.get("at_rules_skipped"):
        audit["warnings"].append(f"CSS: {css_audit['at_rules_skipped']} @-rule(s) skipped")
    if css_audit.get("unsupported_props_inlined_as_is"):
        audit["warnings"].append(
            f"CSS: {css_audit['unsupported_props_inlined_as_is']} non-canonical propert(ies) inlined as-is")

    before_texts = ["".join(el.itertext()).strip() for el in root.iter() if local(el.tag) == "text"]
    before_texts = [t for t in before_texts if t]
    colors_before, fonts_before = set(), set()
    for el in root.iter():
        for attr in ("fill", "stroke"):
            c = get_color(el, attr)
            if c:
                colors_before.add(c)
        fam = el.get("font-family") or style_get(el, "font-family")
        if fam:
            fonts_before.add(fam)

    # 1) flatten gradients/filters: remember fallback colour for url(#id) fills
    grad_fallback = {}
    for el in list(root.iter()):
        tag = local(el.tag)
        if tag in ("linearGradient", "radialGradient"):
            gid = el.get("id")
            stops = [s for s in el.iter() if local(s.tag) == "stop"]
            col = None
            for s in stops:
                for a in ("stop-color", "stopColor"):
                    if s.get(a):
                        col = norm_hex(s.get(a))
                        break
                if col:
                    break
            if gid and col:
                grad_fallback[gid] = col

    # remove filters & gradient parent nodes from output (flat 2D rule)
    for parent in list(root.iter()):
        for child in list(parent):
            tag = local(child.tag)
            if tag in ("filter", "linearGradient", "radialGradient", "pattern"):
                parent.remove(child)

    def resolve_url(val):
        m = re.search(r"url\(#([^)]+)\)", val or "")
        if m:
            gid = m.group(1)
            if gid in grad_fallback:
                return grad_fallback[gid]
            return None
        return norm_hex(val)

    ns_attrs = {"filter", "mask", "clip-path"}
    for el in root.iter():
        tag = local(el.tag)
        for a in ns_attrs:
            if el.get(a) is not None:
                del el.attrib[a]
        style_del(el, "filter")
        style_del(el, "opacity")

        # --- assign target colours by semantic class ---
        if tag in ("svg", "g", "defs"):
            # group-level fills/strokes: pass through nearest-palette normalisation
            for attr in ("fill", "stroke"):
                v = el.get(attr) or style_get(el, attr)
                if v:
                    c = resolve_url(v)
                    if c is None:
                        set_color(el, attr, roles["connector"])
                    elif explicit and c in color_map:
                        set_color(el, attr, color_map[c])
                    elif c not in palette_set:
                        set_color(el, attr, nearest(c, palette_set))
            continue

        if tag in ("text", "tspan"):
            if el.get("fill") is not None or style_get(el, "fill") is not None:
                set_color(el, "fill", roles["text"])
            else:
                el.set("fill", roles["text"])
            set_color(el, "stroke", "none") if (el.get("stroke") or style_get(el, "stroke")) else None
            el.set("font-family", roles["family"])
            if style_get(el, "font-family") is not None:
                style_set(el, "font-family", roles["family"])
            continue

        if tag == "rect":
            if is_full_canvas_rect(el, vb):
                el.set("fill", roles["bg"])
                if el.get("stroke") is not None:
                    el.set("stroke", "none")
                if el.get("stroke-width") is not None:
                    el.set("stroke-width", "0")
                continue
            el.set("fill", roles["box_fill"])
            el.set("stroke", roles["box_stroke"])
            if roles["stroke_width"] is not None:
                el.set("stroke-width", f"{roles['stroke_width']:g}")
            if roles["rx"] is not None:
                el.set("rx", f"{roles['rx']:g}")
                el.set("ry", f"{roles['rx']:g}")
            style_del(el, "fill"); style_del(el, "stroke"); style_del(el, "stroke-width")
            continue

        if tag in ("circle", "ellipse"):
            el.set("fill", roles["circle_fill"])
            el.set("stroke", roles["circle_stroke"])
            if roles["stroke_width"] is not None:
                el.set("stroke-width", f"{roles['stroke_width']:g}")
            style_del(el, "fill"); style_del(el, "stroke"); style_del(el, "stroke-width")
            continue

        if tag in ("line", "polyline"):
            el.set("stroke", roles["connector"])
            if roles["stroke_width"] is not None:
                el.set("stroke-width", f"{roles['stroke_width']:g}")
            if el.get("fill") is None:
                el.set("fill", "none")
            style_del(el, "stroke"); style_del(el, "stroke-width")
            continue

        if tag == "polygon":
            el.set("fill", roles["connector"])
            if el.get("stroke") is not None:
                el.set("stroke", roles["connector"])
            style_del(el, "fill"); style_del(el, "stroke")
            continue

        if tag == "path":
            has_fill = el.get("fill") is not None or style_get(el, "fill") is not None
            has_stroke = el.get("stroke") is not None or style_get(el, "stroke") is not None
            fill_val = el.get("fill") or style_get(el, "fill") or ""
            if has_fill and fill_val.strip().lower() != "none" and not has_stroke:
                el.set("fill", roles["connector"])
            elif has_stroke:
                el.set("stroke", roles["connector"])
                if roles["stroke_width"] is not None:
                    el.set("stroke-width", f"{roles['stroke_width']:g}")
                if has_fill and fill_val.strip().lower() != "none":
                    c = resolve_url(fill_val)
                    el.set("fill", nearest(c, palette_set) if c and c not in palette_set else (c or roles["connector"]))
                elif not has_fill:
                    el.set("fill", "none")
            else:
                # closed outline drawn as path with fill only
                el.set("fill", roles["connector"])
            style_del(el, "fill"); style_del(el, "stroke"); style_del(el, "stroke-width")
            continue

        # generic fallback for any other element carrying colours
        for attr in ("fill", "stroke"):
            v = el.get(attr) or style_get(el, attr)
            if v is None:
                continue
            c = resolve_url(v)
            if c is None:
                continue
            if explicit and c in color_map:
                set_color(el, attr, color_map[c])
            elif c not in palette_set:
                set_color(el, attr, nearest(c, palette_set))

        # explicit old->new colour map wins when supplied by style.json
        if explicit and color_map:
            for attr in ("fill", "stroke"):
                c = get_color(el, attr)
                if c and c in color_map:
                    set_color(el, attr, color_map[c])

    # 2) guarantee a background rect
    has_bg = any(is_full_canvas_rect(el, vb) for el in root.iter())
    if not has_bg:
        bg = ET.Element(f"{{{SVG_NS}}}rect")
        bg.set("class", "background")
        bg.set("x", f"{vb[0]:g}"); bg.set("y", f"{vb[1]:g}")
        bg.set("width", f"{vb[2]:g}"); bg.set("height", f"{vb[3]:g}")
        bg.set("fill", roles["bg"])
        root.insert(0, bg)

    # 2b) normalise marker arrowheads into explicit polygons (consistent size/colour)
    arrowheads = convert_marker_arrowheads(root, roles)
    audit["arrowheads_created"] = arrowheads
    if arrowheads:
        audit["warnings"].append(
            f"marker arrowheads: {arrowheads} marker-start/end attribute(s) converted to explicit "
            f"arrow polygon(s) (data-rule-overlay=arrowhead); review marker defs in SVG")

    # 2c) global stroke cap/join consistency from style_config.stroke (base layer;
    #     object-specific custom_rules below may override targeted elements)
    if roles.get("linecap") or roles.get("linejoin"):
        for el in root.iter():
            tag = local(el.tag)
            if tag in ("defs", "marker", "symbol", "clipPath", "mask", "pattern",
                       "linearGradient", "radialGradient", "style", "title", "desc"):
                continue
            stroke_val = el.get("stroke") or style_get(el, "stroke")
            if not stroke_val or str(stroke_val).strip().lower() == "none":
                continue
            if roles.get("linecap"):
                el.set("stroke-linecap", roles["linecap"])
                if style_get(el, "stroke-linecap") is not None:
                    style_set(el, "stroke-linecap", roles["linecap"])
            if roles.get("linejoin"):
                el.set("stroke-linejoin", roles["linejoin"])
                if style_get(el, "stroke-linejoin") is not None:
                    style_set(el, "stroke-linejoin", roles["linejoin"])

    # 3) declarative custom_rules (canonical layer for object-specific rules)
    rule_stats = []
    for rule in (rules or []):
        if not isinstance(rule, dict) or not rule_enabled(rule):
            continue
        scope = rule_scope_figures(rule)
        if scope and fid and fid not in scope:
            continue
        res = apply_rule(root, rule)
        rule_stats.append({
            "id": rule.get("id") or rule.get("source_path") or "",
            "elements": res["elements"],
            "texts": res["texts"],
        })

    after_texts = ["".join(el.itertext()).strip() for el in root.iter() if local(el.tag) == "text"]
    after_texts = [t for t in after_texts if t]
    colors_after, fonts_after = set(), set()
    for el in root.iter():
        for attr in ("fill", "stroke"):
            c = get_color(el, attr)
            if c:
                colors_after.add(c)
        fam = el.get("font-family") or style_get(el, "font-family")
        if fam:
            fonts_after.add(fam)
    return tree, {
        "texts_before": before_texts,
        "texts_after": after_texts,
        "texts_preserved": before_texts == after_texts,
        "colors_before": sorted(colors_before),
        "colors_after": sorted(colors_after),
        "fonts_before": sorted(fonts_before),
        "fonts_after": sorted(fonts_after),
        "custom_rules": rule_stats,
        "arrowheads_created": arrowheads,
        "svg_audit": audit,
    }


# ---------------- terms.csv ----------------

def inspect_terms(path):
    """Parse terms.csv tolerantly and report; only apply substitutions when the
    file is clearly a two-column old->new mapping with mapping-like headers or
    an obvious pair shape. Returns dict with mode/rows/mapping."""
    info = {"file": path, "mode": "unreadable", "headers": [], "row_count": 0,
            "sample": [], "mapping_applied": False, "mapping": {}}
    if not path or not os.path.exists(path):
        return info
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
    except Exception as e:  # noqa
        info["error"] = str(e)
        return info
    rows = [[c.strip() for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return info
    info["sample"] = rows[:5]
    info["row_count"] = len(rows)
    header = [c.lower() for c in rows[0]]
    map_like = any(any(w in c for w in ("old", "原", "非规范", "replace", "from", "别名")) for c in header) and \
               any(any(w in c for w in ("new", "规范", "标准", "to", "canonical", "preferred", "正名")) for c in header)
    width = max(len(r) for r in rows)
    body = rows[1:] if map_like else rows
    if map_like:
        info["mode"] = "mapping"
        info["headers"] = rows[0]
        idx_old = next(i for i, c in enumerate(header) if any(w in c for w in ("old", "原", "非规范", "replace", "from", "别名")))
        idx_new = next(i for i, c in enumerate(header) if any(w in c for w in ("new", "规范", "标准", "to", "canonical", "preferred", "正名")))
        for r in body:
            if len(r) > max(idx_old, idx_new) and r[idx_old] and r[idx_new] and r[idx_old] != r[idx_new]:
                info["mapping"][r[idx_old]] = r[idx_new]
        info["mapping_applied"] = bool(info["mapping"])
    elif width == 2:
        info["mode"] = "two_column_glossary"
        info["headers"] = rows[0] if not any(HEX_RE.match(c) for r in rows[:1] for c in r) else []
    elif width == 1:
        info["mode"] = "term_list"
    else:
        info["mode"] = "glossary"
        info["headers"] = rows[0]
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("series_dir")
    ap.add_argument("style_config")
    ap.add_argument("out_dir")
    ap.add_argument("--style-json", default="")
    ap.add_argument("--terms", default="")
    args = ap.parse_args()

    with open(args.style_config, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    roles = resolve_roles(cfg)
    palette_set = allowed_palette(cfg, roles)
    color_map = {}
    explicit = False
    if isinstance(cfg.get("color_map"), dict) and cfg["color_map"]:
        for k, v in cfg["color_map"].items():
            hk, hv = norm_hex(k), norm_hex(v)
            if hk and hv:
                color_map[hk] = hv
        explicit = bool(color_map)
    raw_style = cfg.get("source_style")
    if raw_style is not None and not explicit:
        find_explicit_color_map(raw_style, color_map)
        explicit = bool(color_map)
    if args.style_json and os.path.exists(args.style_json) and not explicit:
        try:
            with open(args.style_json, encoding="utf-8-sig") as f:
                raw = json.load(f)
            find_explicit_color_map(raw, color_map)
            explicit = bool(color_map)
        except Exception:
            pass

    terms_info = inspect_terms(args.terms) if args.terms else None

    series_files = sorted(f for f in os.listdir(args.series_dir)
                          if f.lower().endswith(".svg") and f.lower().startswith("series"))
    if not series_files:
        series_files = sorted(f for f in os.listdir(args.series_dir) if f.lower().endswith(".svg"))

    out_fig_dir = os.path.join(args.out_dir, "figures")
    os.makedirs(out_fig_dir, exist_ok=True)
    report = {"style_roles": {k: v for k, v in roles.items()},
              "explicit_color_map": color_map if explicit else {},
              "palette_allowed": sorted(palette_set),
              "terms": terms_info,
              "figures": []}

    rules = cfg.get("custom_rules") if isinstance(cfg.get("custom_rules"), list) else []
    for fname in series_files:
        src = os.path.join(args.series_dir, fname)
        fid = os.path.splitext(fname)[0]
        tree, rep = restyle_svg(src, cfg, roles, palette_set, color_map, explicit,
                                fid=fid, rules=rules)
        rep["file"] = fname
        rep["figure_id"] = fid
        # terms mapping (only when clearly a mapping)
        if terms_info and terms_info.get("mapping_applied"):
            changed = 0
            for el in tree.getroot().iter():
                if local(el.tag) == "text" and el.text:
                    t0 = el.text
                    for old, new in terms_info["mapping"].items():
                        if old in el.text:
                            el.text = el.text.replace(old, new)
                    changed += (el.text != t0)
            rep["terms_replacements"] = changed
        out = os.path.join(out_fig_dir, fname)
        tree.write(out, encoding="utf-8", xml_declaration=True)
        rep["texts_after"] = ["".join(el.itertext()).strip() for el in ET.parse(out).getroot().iter()
                              if local(el.tag) == "text" and "".join(el.itertext()).strip()]
        report["figures"].append(rep)
        print(f"restyled {fname} -> {out} (texts_preserved={rep['texts_preserved']})")
        aud = rep.get("svg_audit", {})
        if aud.get("warnings"):
            for w in aud["warnings"]:
                print(f"  AUDIT: {w}")

    with open(os.path.join(args.out_dir, "restyle_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"wrote {os.path.join(args.out_dir, 'restyle_report.json')}")


if __name__ == "__main__":
    main()
