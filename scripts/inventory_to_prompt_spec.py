#!/usr/bin/env python3
"""inventory_to_prompt_spec.py <inventory.json> <style_config.json> <out.txt>
                               [--figure ID] [--reference PNG]

v3.4 prompt fallback for raster-only inputs / new figures where no SVG exists
yet: mechanically derives STYLE BLOCK + CONTENT SPEC from inventory.json and
style_config.json so an image-generation/editing model can produce or restyle a
figure without hand-written descriptions. Labels are copied verbatim from the
inventory; missing details are marked UNKNOWN instead of invented. Stdlib only.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    from svg_to_prompt_spec import style_block
except Exception:  # pragma: no cover
    style_block = None


def build_spec(inv, cfg, figure_id=None, reference=None):
    figs = inv.get("figures", []) if isinstance(inv, dict) else []
    if figure_id:
        figs = [f for f in figs if f.get("id") == figure_id]
    lines = []
    if style_block:
        lines.append(style_block(cfg))
    else:
        lines.append("[STYLE BLOCK]\n" + json.dumps(cfg.get("palette", {}), ensure_ascii=False))
    lines.append("")
    lines.append("[CONTENT SPEC]")
    for fig in figs:
        fid = fig.get("id", "figure")
        orient = fig.get("orientation") or "horizontal"
        aspect = fig.get("aspect_ratio") or "unknown aspect"
        vb = fig.get("viewBox") or []
        lines.append(f"Figure: {fid}")
        lines.append(f"  Canvas/orientation: {orient}, aspect {aspect}"
                     + (f", viewBox {vb}" if vb else ""))
        if fig.get("objects"):
            objs = ", ".join(f"{k}={v}" for k, v in sorted(fig["objects"].items()))
            lines.append(f"  Object counts (must match): {objs}")
        labels = fig.get("labels") or []
        lines.append(f"  Verbatim labels ({len(labels)}):")
        for lab in labels:
            lines.append(f"    - \"{lab}\"")
        if fig.get("nodes"):
            lines.append("  Nodes:")
            for n in fig["nodes"]:
                nid = n.get("id") or "?"
                shape = n.get("shape") or "rect"
                label = n.get("label") or ""
                pos = ""
                if all(isinstance(n.get(k), (int, float)) for k in ("x", "y", "w", "h")):
                    pos = f" bbox=({n['x']},{n['y']},{n['w']},{n['h']})"
                asset = f" asset={n.get('asset')}" if n.get("asset") else ""
                lines.append(f"    - {nid}: shape={shape}{pos}{asset}; label=\"{label}\"")
        if fig.get("connections"):
            lines.append("  Connections:")
            for c in fig["connections"]:
                arrow = "arrow" if c.get("arrow", True) else "line"
                lines.append(f"    - {c.get('from')} -> {c.get('to')} ({arrow})")
        if fig.get("assets_used"):
            lines.append(f"  Assets referenced: {', '.join(fig['assets_used'])}")
        if fig.get("colors_seen"):
            lines.append(f"  Input colours seen (remap to STYLE BLOCK palette): {', '.join(fig['colors_seen'])}")
        if fig.get("fonts_seen"):
            lines.append(f"  Input fonts seen (remap to STYLE BLOCK font): {', '.join(fig['fonts_seen'])}")
        lines.append("")
    if reference:
        lines.append(f"Reference image for layout/content: {reference}")
    lines.append("Preservation instruction: preserve the exact layout, orientation, node count, "
                 "every label verbatim (including punctuation and language), arrow directions and "
                 "relative positions from the source/description; only apply the unified STYLE BLOCK "
                 "rendering; do not add, remove, translate or rewrite any content. Output editable SVG "
                 "text and vector shapes (no flattened text, no full-page bitmap).")
    return "\n".join(lines)


def main():
    args = sys.argv[1:]
    figure_id = None
    reference = None
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--figure" and i + 1 < len(args):
            figure_id = args[i + 1]; i += 2
        elif args[i] == "--reference" and i + 1 < len(args):
            reference = args[i + 1]; i += 2
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 3:
        print("usage: inventory_to_prompt_spec.py <inventory.json> <style_config.json> <out.txt> "
              "[--figure ID] [--reference PNG]")
        sys.exit(2)
    inv_path, cfg_path, out_path = positional[:3]
    with open(inv_path, encoding="utf-8-sig") as f:
        inv = json.load(f)
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    spec = build_spec(inv, cfg, figure_id=figure_id, reference=reference)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(spec)
    print(f"wrote {out_path} ({len(spec)} chars; {len(inv.get('figures', []))} figure(s))")


if __name__ == "__main__":
    main()
