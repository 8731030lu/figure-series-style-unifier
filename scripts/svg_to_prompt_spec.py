#!/usr/bin/env python3
"""svg_to_prompt_spec.py <final.svg> <style_config.json> <out.txt> [--reference PNG]

Mechanically derive a deterministic image-model prompt from the FINAL restyled
SVG so the fallback path (no browser / converter / matplotlib / Pillow) never
relies on hand-written figure descriptions:

  * STYLE BLOCK  : palette, object colours, fonts, stroke widths, flat rules
                   (taken from style_config.json, the single source of truth)
  * CONTENT SPEC : canvas size/orientation, every node (shape, bbox, fill,
                   stroke, corner radius) with its verbatim label, every label
                   verbatim, every connector endpoint/colour, embedded assets
                   with their transform, and a strict preservation instruction.

The prompt lists labels exactly as they appear in the SVG (<text> content) and
never invents content. Optional --reference PNG points the image model at a
rendered reference image (e.g. from render_svg_png.py --backend stdlib).

Stdlib only.
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

try:
    from rule_engine import (element_bbox, get_attr_resolved, iter_figure_elements,
                             local, text_content)
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rule_engine import (element_bbox, get_attr_resolved, iter_figure_elements,
                             local, text_content)


def norm_hex_maybe(v):
    if not v:
        return v
    s = str(v).strip().lower()
    if re.match(r"^#[0-9a-f]{6}$", s):
        return s.upper()
    if re.match(r"^#[0-9a-f]{3}$", s):
        return ("#" + "".join(c * 2 for c in s[1:])).upper()
    return s


def style_block(cfg):
    pal = cfg.get("palette", {}) if isinstance(cfg.get("palette"), dict) else {}
    oc = pal.get("object_colors", {}) if isinstance(pal.get("object_colors"), dict) else {}
    typo = cfg.get("typography", {}) if isinstance(cfg.get("typography"), dict) else {}
    stroke = cfg.get("stroke", {}) if isinstance(cfg.get("stroke"), dict) else {}
    colors = []
    for v in list(pal.values()) + list(oc.values()):
        if isinstance(v, str):
            h = norm_hex_maybe(v)
            if isinstance(h, str) and h.startswith("#") and h not in colors:
                colors.append(h)
    family = typo.get("family") or "Arial, Helvetica, sans-serif"
    sw = stroke.get("width", 2.0)
    try:
        sw_s = f"{float(sw):g}"
    except (TypeError, ValueError):
        sw_s = str(sw)
    text_fill = norm_hex_maybe(typo.get("text_fill") or pal.get("text") or "#1A1A1A")
    bg = norm_hex_maybe(pal.get("background") or "#FFFFFF")
    lines = [
        "[STYLE BLOCK]",
        f"Flat 2D vector scientific schematic; background {bg}; no shadows, no gradients, no 3D bevels.",
        f"Palette (use only these colours unless a listed material colour requires otherwise): {', '.join(colors)}.",
        f"Node boxes: fill {norm_hex_maybe(oc.get('box', '#FFFFFF'))}, stroke {norm_hex_maybe(oc.get('box_stroke', pal.get('primary', '#2C6FBB')))}, stroke-width {sw_s}, rounded corners rx={cfg.get('object_rules', {}).get('box', {}).get('rx', 6)}.",
        f"Circles/ellipses: fill {norm_hex_maybe(oc.get('circle', '#EAF3FC'))}, stroke {norm_hex_maybe(oc.get('circle_stroke', pal.get('primary', '#2C6FBB')))}, stroke-width {sw_s}.",
        f"Connectors/arrows: stroke {norm_hex_maybe(oc.get('arrow', stroke.get('color', '#5B6770')))}, stroke-width {sw_s}, solid.",
        f"Labels: font-family {family}; fill {text_fill}; all labels editable text; keep every label exactly as written.",
        "Materials: keep supplied material icons in their given colours (unless a recolor is listed); never approximate or redraw them.",
        "[/STYLE BLOCK]",
    ]
    return "\n".join(lines)


def parse_viewbox(root):
    vb = root.get("viewBox")
    if vb:
        parts = [float(p) for p in re.split(r"[ ,]+", vb.strip())]
        if len(parts) == 4:
            return parts
    w = float(re.sub(r"[^\d.]", "", root.get("width") or "300") or 300)
    h = float(re.sub(r"[^\d.]", "", root.get("height") or "150") or 150)
    return [0.0, 0.0, w, h]


def fmt_num(v):
    return f"{v:.1f}".rstrip("0").rstrip(".")


def build_spec(svg_path, cfg, reference=None):
    root = ET.parse(svg_path).getroot()
    vb = parse_viewbox(root)
    w, h = vb[2], vb[3]
    orientation = "landscape" if w >= h else "portrait"
    fid = os.path.splitext(os.path.basename(svg_path))[0]
    els = list(iter_figure_elements(root))
    texts = [el for el in els if local(el.tag) == "text" and text_content(el)]
    text_items = []
    for t in texts:
        bb = element_bbox(t)
        text_items.append({"el": t, "text": text_content(t), "bbox": bb,
                           "x": bb[0] if bb else 0.0, "y": (bb[1] + bb[3]) / 2 if bb else 0.0})

    def labels_in(bbox, margin=6.0):
        if not bbox:
            return []
        out = []
        for ti in text_items:
            cx = (ti["bbox"][0] + ti["bbox"][2]) / 2 if ti["bbox"] else ti["x"]
            cy = (ti["bbox"][1] + ti["bbox"][3]) / 2 if ti["bbox"] else ti["y"]
            if bbox[0] - margin <= cx <= bbox[2] + margin and bbox[1] - margin <= cy <= bbox[3] + margin:
                out.append(ti["text"])
        return out

    shape_tags = ("rect", "circle", "ellipse")
    nodes = []
    used_labels = set()
    for el in els:
        tag = local(el.tag)
        if tag not in shape_tags:
            continue
        bb = element_bbox(el)
        if not bb:
            continue
        # skip full-canvas background rects
        if tag == "rect" and bb[2] - bb[0] >= w * 0.98 and bb[3] - bb[1] >= h * 0.98:
            continue
        fill = get_attr_resolved(el, "fill") or "none"
        stroke = get_attr_resolved(el, "stroke") or "none"
        sw = get_attr_resolved(el, "stroke-width") or ""
        rx = get_attr_resolved(el, "rx") or ""
        labs = labels_in(bb)
        for l in labs:
            used_labels.add(l)
        extra = []
        if rx:
            extra.append(f"rx={rx}")
        if sw:
            extra.append(f"stroke-width={sw}")
        desc = (f"{tag} bbox=({fmt_num(bb[0])},{fmt_num(bb[1])},{fmt_num(bb[2]-bb[0])}x{fmt_num(bb[3]-bb[1])}) "
                f"fill={norm_hex_maybe(fill)} stroke={norm_hex_maybe(stroke)}")
        if extra:
            desc += " " + " ".join(extra)
        if labs:
            desc += " label=" + json.dumps(labs, ensure_ascii=False)
        nodes.append(desc)

    free_labels = [ti["text"] for ti in text_items if ti["text"] not in used_labels]
    all_labels = [ti["text"] for ti in text_items]

    connections = []
    for el in els:
        tag = local(el.tag)
        if tag == "line":
            try:
                x1, y1 = float(el.get("x1", 0)), float(el.get("y1", 0))
                x2, y2 = float(el.get("x2", 0)), float(el.get("y2", 0))
            except ValueError:
                continue
            col = get_attr_resolved(el, "stroke") or get_attr_resolved(el, "fill") or "none"
            connections.append(f"line ({fmt_num(x1)},{fmt_num(y1)}) -> ({fmt_num(x2)},{fmt_num(y2)}) "
                               f"stroke={norm_hex_maybe(col)}")
        elif tag in ("polyline", "path"):
            bb = element_bbox(el)
            if not bb:
                continue
            col = get_attr_resolved(el, "stroke")
            if col and col.lower() != "none":
                connections.append(f"{tag} bbox=({fmt_num(bb[0])},{fmt_num(bb[1])},"
                                   f"{fmt_num(bb[2]-bb[0])}x{fmt_num(bb[3]-bb[1])}) "
                                   f"stroke={norm_hex_maybe(col)}")

    assets = []
    for el in root.iter():
        if local(el.tag) == "g" and el.get("data-asset"):
            assets.append({"id": el.get("data-asset"), "transform": el.get("transform") or "",
                           "class": el.get("class") or ""})

    counts = {}
    for el in els:
        t = local(el.tag)
        counts[t] = counts.get(t, 0) + 1

    lines = [style_block(cfg), ""]
    lines.append(f"CONTENT SPEC — figure {fid} ({orientation}, {fmt_num(w)}x{fmt_num(h)} px, "
                 f"viewBox {' '.join(fmt_num(v) for v in vb)})")
    lines.append(f"Canvas: {fmt_num(w)} x {fmt_num(h)} px, background {norm_hex_maybe(cfg.get('palette', {}).get('background', '#FFFFFF'))}.")
    lines.append(f"Nodes ({len(nodes)}):")
    for i, n in enumerate(nodes, 1):
        lines.append(f"  {i}. {n}")
    if free_labels:
        lines.append(f"Standalone labels ({len(free_labels)}): {json.dumps(free_labels, ensure_ascii=False)}")
    lines.append(f"All labels verbatim (must appear exactly, no translation/renaming): {json.dumps(all_labels, ensure_ascii=False)}")
    if connections:
        lines.append(f"Connections ({len(connections)}):")
        for i, c in enumerate(connections, 1):
            lines.append(f"  {i}. {c}")
    if assets:
        lines.append(f"Assets ({len(assets)}):")
        for a in assets:
            lines.append(f"  - asset {json.dumps(a['id'])} transform={json.dumps(a['transform'])}")
    other = {k: v for k, v in counts.items() if k not in ("rect", "circle", "ellipse", "text", "g", "line")}
    if other:
        lines.append("Other elements: " + ", ".join(f"{k} x{v}" for k, v in sorted(other.items())))
    lines.append("")
    if reference:
        lines.append(f"Reference image: {os.path.abspath(reference)} — use it only as the layout/composition reference; "
                     "keep every label exactly as listed above and match the palette and stroke rules.")
    lines.append("Preserve instruction: reproduce exactly the nodes, labels, connections, assets and relative positions listed "
                 "above on the same canvas; do not add, remove, rename, translate or restyle any label; "
                 "do not invent scientific content; follow the STYLE BLOCK palette and flat-vector rules.")
    return "\n".join(lines) + "\n"


def main():
    args = [a for a in sys.argv[1:]]
    reference = None
    if "--reference" in args:
        i = args.index("--reference")
        if i + 1 < len(args):
            reference = args[i + 1]
            del args[i:i + 2]
    if len(args) < 3:
        print("usage: svg_to_prompt_spec.py <final.svg> <style_config.json> <out.txt> [--reference PNG]")
        sys.exit(2)
    svg_path, cfg_path, out_txt = args[:3]
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    text = build_spec(svg_path, cfg, reference=reference)
    os.makedirs(os.path.dirname(os.path.abspath(out_txt)), exist_ok=True)
    with open(out_txt, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote prompt spec {out_txt} ({len(text)} chars)")


if __name__ == "__main__":
    main()
