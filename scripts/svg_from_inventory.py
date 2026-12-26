#!/usr/bin/env python3
"""svg_from_inventory.py <inventory.json> <style_config.json> <out_dir>

Deterministic SVG writer (v3.1 fallback path for raster input / new figures).
For each figure in inventory.json, writes <out_dir>/figures/<id>.svg using the
style system. Layout: automatic horizontal row / vertical column (per figure
orientation), or explicit node coordinates when inventory supplies x/y/w/h.

inventory.json schema (per figure):
  {
    "id": "fig1",
    "svg": "figures/fig1.svg",
    "orientation": "horizontal",          # horizontal | vertical
    "canvas": {"width": 800, "height": 600},
    "nodes": [
      {"id": "n1", "shape": "rect", "label": "Substrate",
       "fill": null, "stroke": null,      # optional per-node override (HEX)
       "asset": "flask_icon", "asset_placement": "above",   # optional
       "x": null, "y": null, "w": null, "h": null},         # optional pin
      {"id": "n2", "shape": "circle", "label": "Active site"}
    ],
    "connections": [{"from": "n1", "to": "n2", "arrow": true}]
  }

Text is written as real <text> elements; data objects are real vector
elements; no bitmap is ever embedded. Stdlib only.
"""
import json
import os
import sys

SHAPE_DEFAULTS = {
    "rect": {"w": 150, "h": 70, "fill": "#FFFFFF", "stroke": "#2C6FBB"},
    "rounded": {"w": 150, "h": 70},
    "pill": {"w": 160, "h": 60},
    "circle": {"r": 64, "fill": "#EAF3FC", "stroke": "#2C6FBB"},
    "ellipse": {"rx": 70, "ry": 50, "fill": "#EAF3FC", "stroke": "#2C6FBB"},
    "diamond": {"w": 150, "h": 92},
    "hexagon": {"w": 160, "h": 76},
    "parallelogram": {"w": 170, "h": 72},
    "cylinder": {"w": 130, "h": 100},
    "document": {"w": 140, "h": 96},
}


def norm_shape(name):
    s = str(name or "rect").strip().lower().replace("-", "_")
    aliases = {"box": "rect", "round_rect": "rounded", "rounded_rect": "rounded",
               "capsule": "pill", "rhombus": "diamond", "cyl": "cylinder",
               "doc": "document"}
    s = aliases.get(s, s)
    return s if s in SHAPE_DEFAULTS else "rect"


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


def resolve_colors(cfg):
    pal = cfg.get("palette", {})
    obj = pal.get("object_colors", {})
    typ = cfg.get("typography", {})
    stroke = cfg.get("stroke", {})
    return {
        "bg": pal.get("background", "#FFFFFF"),
        "text": typ.get("text_fill", pal.get("text", "#1A1A1A")),
        "family": typ.get("family", "Arial, Helvetica, sans-serif"),
        "label_pt": typ.get("label_size_pt", 11),
        "title_pt": typ.get("title_size_pt", 16),
        "box_fill": obj.get("box", SHAPE_DEFAULTS["rect"]["fill"]),
        "box_stroke": obj.get("box_stroke", SHAPE_DEFAULTS["rect"]["stroke"]),
        "circle_fill": obj.get("circle", SHAPE_DEFAULTS["circle"]["fill"]),
        "circle_stroke": obj.get("circle_stroke", SHAPE_DEFAULTS["circle"]["stroke"]),
        "arrow": obj.get("arrow") or stroke.get("color") or "#5B6770",
        "line_w": stroke.get("width", 2.0),
        "rx": cfg.get("object_rules", {}).get("box", {}).get("rx", 6),
    }


def layout(fig, cols):
    orient = (fig.get("orientation") or "horizontal").lower()
    nodes = fig.get("nodes", [])
    canvas = fig.get("canvas") or {}
    W = int(canvas.get("width", 800))
    H = int(canvas.get("height", 600))
    margin = int(fig.get("margin", 60))
    gap = int(fig.get("gap", 70))

    # explicit pins win per node; unpinned nodes use auto placement
    pinned = all(n.get("x") is not None and n.get("y") is not None for n in nodes)
    placed = []
    if pinned:
        for n in nodes:
            shp = norm_shape(n.get("shape"))
            w = n.get("w") or (SHAPE_DEFAULTS[shp].get("w") or
                               (2 * SHAPE_DEFAULTS[shp].get("rx", 0)) or 140)
            h = n.get("h") or (SHAPE_DEFAULTS[shp].get("h") or
                               (2 * SHAPE_DEFAULTS[shp].get("ry", 0)) or 70)
            placed.append((n["id"], n["x"], n["y"], w, h))
    else:
        sizes = []
        total = 0
        for n in nodes:
            shp = norm_shape(n.get("shape"))
            if shp == "circle":
                d = n.get("d") or 2 * (SHAPE_DEFAULTS["circle"]["r"])
            elif shp == "ellipse":
                d = n.get("d") or 2 * (SHAPE_DEFAULTS["ellipse"]["rx"])
            else:
                lbl = n.get("label", "")
                d = n.get("w") or max(SHAPE_DEFAULTS[shp].get("w", 150),
                                      len(lbl) * 11 + 56)
            sizes.append(d)
            total += d
        if orient.startswith("vert"):
            span = H - 2 * margin
            avail = max(1, span - gap * (len(nodes) - 1))
            scale = min(1.0, avail / max(1, total))
            y = margin
            for n, d in zip(nodes, sizes):
                shp = norm_shape(n.get("shape"))
                w = min(max(d, 150), W - 2 * margin)
                h = (SHAPE_DEFAULTS.get(shp, {}).get("h") or 70) * scale
                if shp == "circle":
                    h = w
                x = (W - w) / 2
                placed.append((n["id"], x, y, w, h))
                y += h + gap * 0.8
        else:
            span = W - 2 * margin
            avail = max(1, span - gap * (len(nodes) - 1))
            scale = min(1.0, avail / max(1, total))
            x = margin
            for n, d in zip(nodes, sizes):
                shp = norm_shape(n.get("shape"))
                w = min(d * scale, span)
                h = SHAPE_DEFAULTS.get(shp, {}).get("h") or 70
                if shp == "circle":
                    h = w
                y = (H - h) / 2
                placed.append((n["id"], x, y, w, h))
                x += w + gap
    # partial pins: override auto entries for nodes with explicit x/y
    pinned_ids = [t[0] for t in placed]
    for n in nodes:
        if n.get("x") is not None and n.get("y") is not None:
            shp = norm_shape(n.get("shape"))
            w = n.get("w") or (SHAPE_DEFAULTS[shp].get("w") or
                               (2 * SHAPE_DEFAULTS[shp].get("rx", 0)) or 140)
            h = n.get("h") or (SHAPE_DEFAULTS[shp].get("h") or
                               (2 * SHAPE_DEFAULTS[shp].get("ry", 0)) or 70)
            entry = (n["id"], n["x"], n["y"], w, h)
            if n["id"] in pinned_ids:
                placed[pinned_ids.index(n["id"])] = entry
            else:
                placed.append(entry)
    return W, H, {t[0]: t for t in placed}


def shape_svg(n, x, y, w, h, cols):
    shp = norm_shape(n.get("shape"))
    fill = n.get("fill") or (cols["circle_fill"] if shp in ("circle", "ellipse") else cols["box_fill"])
    stroke = n.get("stroke") or (cols["circle_stroke"] if shp in ("circle", "ellipse") else cols["box_stroke"])
    sw = cols["line_w"]
    if shp == "circle":
        r = min(w, h) / 2
        cx, cy = x + w / 2, y + h / 2
        return (f'<circle class="circle" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    if shp == "ellipse":
        rx, ry = w / 2, h / 2
        cx, cy = x + w / 2, y + h / 2
        return (f'<ellipse class="ellipse" cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    if shp == "diamond":
        cx, cy = x + w / 2, y + h / 2
        pts = f"{cx:.1f},{y:.1f} {x+w:.1f},{cy:.1f} {cx:.1f},{y+h:.1f} {x:.1f},{cy:.1f}"
        return (f'<polygon class="diamond" points="{pts}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    if shp in ("hexagon", "parallelogram"):
        if shp == "hexagon":
            off = w * 0.22
            pts = [(x + off, y), (x + w - off, y), (x + w, y + h / 2),
                   (x + w - off, y + h), (x + off, y + h), (x, y + h / 2)]
        else:
            off = w * 0.18
            pts = [(x + off, y), (x + w, y), (x + w - off, y + h), (x, y + h)]
        pstr = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        return (f'<polygon class="{shp}" points="{pstr}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    if shp == "cylinder":
        ry = min(h * 0.12, 16.0)
        cx = x + w / 2
        d = (f"M {x:.1f} {y+ry:.1f} L {x:.1f} {y+h-ry:.1f} "
             f"A {w/2:.1f} {ry:.1f} 0 0 0 {x+w:.1f} {y+h-ry:.1f} "
             f"L {x+w:.1f} {y+ry:.1f}")
        return (f'<g class="shape-cylinder"><path d="{d}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="{sw}"/>'
                f'<ellipse cx="{cx:.1f}" cy="{y+ry:.1f}" rx="{w/2:.1f}" ry="{ry:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/></g>')
    if shp == "document":
        wave = min(h * 0.16, 14.0)
        d = (f"M {x:.1f} {y:.1f} L {x+w:.1f} {y:.1f} L {x+w:.1f} {y+h-wave:.1f} "
             f"Q {x+w*0.75:.1f} {y+h:.1f} {x+w*0.5:.1f} {y+h-wave:.1f} "
             f"T {x:.1f} {y+h-wave:.1f} Z")
        return (f'<path class="document" d="{d}" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="{sw}"/>')
    rx = min(w, h) / 2 if shp == "pill" else (min(cols["rx"], min(w, h) / 2) if shp == "rounded" else cols["rx"])
    return (f'<rect class="rect" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')


def label_pos(n, x, y, w, h):
    if n["shape"] == "circle":
        return x + w / 2, y + h / 2 + 4
    return x + w / 2, y + h / 2 + 4


def center(pid, placed):
    nid, x, y, w, h = placed[pid]
    return x + w / 2, y + h / 2


def boundary_point(box, toward, margin=4.0):
    """Point where a ray from box centre toward `toward` crosses the bbox edge."""
    _, x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return cx, cy
    hw, hh = max(w / 2 - margin, 1.0), max(h / 2 - margin, 1.0)
    tx = hw / abs(dx) if abs(dx) > 1e-9 else float("inf")
    ty = hh / abs(dy) if abs(dy) > 1e-9 else float("inf")
    t = min(tx, ty)
    return cx + dx * t, cy + dy * t


def arrow_path(placed, frm, to, cols):
    src_c = center(frm, placed)
    dst_c = center(to, placed)
    x1, y1 = boundary_point(placed[frm], dst_c)
    x2, y2 = boundary_point(placed[to], src_c)
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    if length < 1e-6:
        return ""
    ux, uy = dx / length, dy / length
    head_len = max(8.0, cols["line_w"] * 4.0)
    head_half = head_len * 0.45
    bx, by = x2 - ux * head_len, y2 - uy * head_len
    nx, ny = -uy, ux
    pts = [(x2, y2),
           (bx + nx * head_half, by + ny * head_half),
           (bx - nx * head_half, by - ny * head_half)]
    pstr = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
    return (f'<path class="path" d="M {x1:.1f} {y1:.1f} L {x2:.1f} {y2:.1f}" '
            f'fill="none" stroke="{cols["arrow"]}" stroke-width="{cols["line_w"]}"/>'
            f'<polygon class="arrowhead" points="{pstr}" fill="{cols["arrow"]}"/>')


def write_figure(fig, cfg, out_dir):
    cols = resolve_colors(cfg)
    W, H, placed = layout(fig, cols)
    nodes = fig.get("nodes", [])
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">',
             f'<rect class="background" x="0" y="0" width="{W}" height="{H}" fill="{cols["bg"]}"/>']
    for n in nodes:
        nid = n["id"]
        _, x, y, w, h = placed[nid]
        parts.append(shape_svg(n, x, y, w, h, cols))
        assets = []
        if isinstance(n.get("assets"), list):
            assets.extend(str(a) for a in n["assets"] if a)
        if n.get("asset") and str(n["asset"]) not in assets:
            assets.append(str(n["asset"]))
        if assets:
            placement = n.get("asset_placement", "above")
            size = float(n.get("asset_size", 64))
            for ai, aid in enumerate(assets):
                if placement == "below":
                    ay = y + h + 12 + ai * (size + 4)
                elif placement in ("left", "right"):
                    ay = y + h / 2 - size / 2
                else:
                    ay = y - size - 14 - ai * (size + 4)
                if placement == "left":
                    ax = x - size - 12
                elif placement == "right":
                    ax = x + w + 12 + ai * (size + 4)
                else:
                    ax = x + w / 2 - size / 2 + ai * (size + 4)
                if ay < 8:
                    ay = min(y + h + 12 + ai * (size + 4), max(8.0, H - size - 8))
                if ay + size > H - 8:
                    ay = max(8.0, y - size - 14 - ai * (size + 4))
                ax = max(8.0, min(ax, max(8.0, W - size - 8)))
                parts.append(f'<g class="asset-slot" data-node="{esc(nid)}" data-asset="{esc(aid)}" '
                             f'x="{ax:.1f}" y="{ay:.1f}" width="{size:g}" height="{size:g}"/>')
        lx, ly = label_pos(n, x, y, w, h)
        parts.append(f'<text class="text" x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" '
                     f'font-family="{esc(cols["family"])}" font-size="{cols["label_pt"]}" fill="{cols["text"]}">{esc(n.get("label", ""))}</text>')
    for c in fig.get("connections", []):
        if c["from"] in placed and c["to"] in placed:
            parts.append(arrow_path(placed, c["from"], c["to"], cols))
    parts.append("</svg>")
    out = os.path.join(out_dir, fig.get("svg") or f"figures/{fig['id']}.svg")
    os.makedirs(os.path.dirname(out) or out_dir, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    print(f"wrote {out}")


def main():
    if len(sys.argv) < 4:
        print("usage: svg_from_inventory.py <inventory.json> <style_config.json> <out_dir>")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        inv = json.load(f)
    with open(sys.argv[2], encoding="utf-8-sig") as f:
        cfg = json.load(f)
    for fig in inv.get("figures", []):
        write_figure(fig, cfg, sys.argv[3])


if __name__ == "__main__":
    main()
