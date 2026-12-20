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
    "circle": {"r": 64, "fill": "#EAF3FC", "stroke": "#2C6FBB"},
    "ellipse": {"rx": 70, "ry": 50, "fill": "#EAF3FC", "stroke": "#2C6FBB"},
}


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
        "arrow": stroke.get("color", "#5B6770"),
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
            w = n.get("w") or (SHAPE_DEFAULTS[n["shape"]].get("w") or 140)
            h = n.get("h") or (SHAPE_DEFAULTS[n["shape"]].get("h") or 70)
            placed.append((n["id"], n["x"], n["y"], w, h))
    else:
        sizes = []
        total = 0
        for n in nodes:
            if n["shape"] == "circle":
                d = n.get("d") or 2 * (SHAPE_DEFAULTS["circle"]["r"])
            elif n["shape"] == "ellipse":
                d = n.get("d") or 2 * (SHAPE_DEFAULTS["ellipse"]["rx"])
            else:
                lbl = n.get("label", "")
                d = n.get("w") or max(SHAPE_DEFAULTS["rect"]["w"], len(lbl) * 11 + 56)
            sizes.append(d)
            total += d
        if orient.startswith("vert"):
            span = H - 2 * margin
            avail = max(1, span - gap * (len(nodes) - 1))
            scale = min(1.0, avail / max(1, total))
            y = margin
            for n, d in zip(nodes, sizes):
                w = min(max(d, 150), W - 2 * margin)
                h = (SHAPE_DEFAULTS.get(n["shape"], {}).get("h") or 70) * scale
                if n["shape"] == "circle":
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
                w = min(d * scale, span)
                h = SHAPE_DEFAULTS.get(n["shape"], {}).get("h") or 70
                if n["shape"] == "circle":
                    h = w
                y = (H - h) / 2
                placed.append((n["id"], x, y, w, h))
                x += w + gap
    # partial pins: override auto entries for nodes with explicit x/y
    pinned_ids = [t[0] for t in placed]
    for n in nodes:
        if n.get("x") is not None and n.get("y") is not None:
            w = n.get("w") or (SHAPE_DEFAULTS[n["shape"]].get("w") or 140)
            h = n.get("h") or (SHAPE_DEFAULTS[n["shape"]].get("h") or 70)
            entry = (n["id"], n["x"], n["y"], w, h)
            if n["id"] in pinned_ids:
                placed[pinned_ids.index(n["id"])] = entry
            else:
                placed.append(entry)
    return W, H, {t[0]: t for t in placed}


def shape_svg(n, x, y, w, h, cols):
    fill = n.get("fill") or (cols["circle_fill"] if n["shape"] == "circle" else cols["box_fill"])
    stroke = n.get("stroke") or (cols["circle_stroke"] if n["shape"] == "circle" else cols["box_stroke"])
    sw = cols["line_w"]
    if n["shape"] == "circle":
        r = min(w, h) / 2
        cx, cy = x + w / 2, y + h / 2
        return (f'<circle class="circle" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    if n["shape"] == "ellipse":
        rx, ry = w / 2, h / 2
        cx, cy = x + w / 2, y + h / 2
        return (f'<ellipse class="ellipse" cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    rx = cols["rx"]
    return (f'<rect class="rect" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')


def label_pos(n, x, y, w, h):
    if n["shape"] == "circle":
        return x + w / 2, y + h / 2 + 4
    return x + w / 2, y + h / 2 + 4


def center(pid, placed):
    nid, x, y, w, h = placed[pid]
    return x + w / 2, y + h / 2


def arrow_path(placed, frm, to, cols):
    x1, y1 = center(frm, placed)
    x2, y2 = center(to, placed)
    orient = "h" if abs(x2 - x1) >= abs(y2 - y1) else "v"
    if orient == "h":
        sgn = 1 if x2 > x1 else -1
        sx, ex = x1 + sgn * 28, x2 - sgn * 28
        d = f"M {sx:.1f} {y1:.1f} L {ex:.1f} {y2:.1f}"
        tip = (x2, y2)
    else:
        sgn = 1 if y2 > y1 else -1
        sy, ey = y1 + sgn * 28, y2 - sgn * 28
        d = f"M {x1:.1f} {sy:.1f} L {x2:.1f} {ey:.1f}"
        tip = (x2, y2)
    head = (f'<polygon class="arrowhead" points="{tip[0]-sgn*8:.1f},{tip[1]-sgn*8:.1f} '
            f'{tip[0]+sgn*8:.1f},{tip[1]-sgn*8:.1f} {tip[0]:.1f},{tip[1]:.1f}" '
            f'fill="{cols["arrow"]}"/>') if orient == "h" else (
            f'<polygon class="arrowhead" points="{tip[0]-8:.1f},{tip[1]-sgn*8:.1f} '
            f'{tip[0]+8:.1f},{tip[1]-sgn*8:.1f} {tip[0]:.1f},{tip[1]:.1f}" '
            f'fill="{cols["arrow"]}"/>')
    return (f'<path class="path" d="{d}" fill="none" stroke="{cols["arrow"]}" '
            f'stroke-width="{cols["line_w"]}"/>' + head)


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
        if n.get("asset"):
            ax = x + w / 2 - 32
            ay = y - 84 if n.get("asset_placement", "above") == "above" else y + h + 20
            parts.append(f'<g class="asset-slot" data-node="{esc(nid)}" data-asset="{esc(n["asset"])}" '
                         f'x="{ax:.1f}" y="{ay:.1f}" width="64" height="64"/>')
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
