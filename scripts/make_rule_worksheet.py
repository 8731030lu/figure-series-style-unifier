#!/usr/bin/env python3
"""make_rule_worksheet.py <style_config.json> <inventory.json> <output_dir> <out.json>
                         [--md PATH]

v3.3: turn every UNMAPPED style.json field (unmapped_resolution) into a
constrained worksheet for the runtime agent:

  * per entry: original path/raw value, build_style_config suggestion, kind hint
    (expressible / asset_substitution / needs_redraw / needs_review),
  * candidate elements from the restyled figure SVGs (tag / id / class /
    data-role / aria-label / label text / bbox) so the agent can pick a
    verifiable selector instead of guessing,
  * the exact allowed selector / attribute / decision vocabulary, plus a ready
    rule skeleton.

The agent fills `decision` (+ `mapped_to` / `note` / `rule`) and passes the
worksheet to apply_rule_worksheet.py, which validates it and patches
style_config.json (custom_rules + unmapped_resolution). Stdlib only.
"""
import json
import os
import re
import sys

try:
    from rule_engine import (TEXT_ATTR_KEYS, element_bbox, iter_figure_elements,
                             local, text_content)
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rule_engine import (TEXT_ATTR_KEYS, element_bbox, iter_figure_elements,
                             local, text_content)

ALLOWED_SELECTOR_KEYS = ["tag", "tags", "class", "id", "data_role", "aria_label",
                         "label_contains", "label_regex"]
ALLOWED_ATTR_KEYS = ["fill", "stroke", "stroke_width", "stroke_dasharray",
                     "stroke_linecap", "stroke_linejoin", "opacity", "fill_opacity",
                     "stroke_opacity", "rx", "ry", "font_family", "font_size",
                     "font_weight", "font_style", "text_anchor", "letter_spacing"]
ALLOWED_DECISIONS = ["custom_rule", "mapped_manual", "ignored_with_reason",
                     "manual_svg_edit", "needs_redraw"]

SHP = ("rect", "circle", "ellipse", "polygon", "polyline", "line", "path")


def _num(v):
    try:
        return float(str(v).replace("px", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _text_items(root):
    out = []
    for el in iter_figure_elements(root):
        if local(el.tag) != "text":
            continue
        t = text_content(el)
        if not t:
            continue
        bb = element_bbox(el)
        out.append({"text": t, "bbox": bb})
    return out


def _inside(pt, bb, margin=10.0):
    if not bb or not pt:
        return False
    cx = (pt[0] + pt[2]) / 2.0
    cy = (pt[1] + pt[3]) / 2.0
    return bb[0] - margin <= cx <= bb[2] + margin and bb[1] - margin <= cy <= bb[3] + margin


def figure_candidates(svg_path, max_elements=80):
    import xml.etree.ElementTree as ET
    root = ET.parse(svg_path).getroot()
    t_items = _text_items(root)
    candidates = []
    labels = [ti["text"] for ti in t_items]
    for el in iter_figure_elements(root):
        tag = local(el.tag)
        if tag == "text":
            t = text_content(el)
            if not t:
                continue
            bb = element_bbox(el)
            if not bb:
                continue
            w = bb[2] - bb[0]
            h = bb[3] - bb[1]
            candidates.append({"tag": "text",
                               "id": el.get("id") or "",
                               "class": el.get("class") or "",
                               "data_role": el.get("data-role") or "",
                               "aria_label": el.get("aria-label") or "",
                               "bbox": [round(bb[0], 1), round(bb[1], 1), round(w, 1), round(h, 1)],
                               "labels_inside": [t]})
            if len(candidates) >= max_elements:
                break
            continue
        if tag not in SHP and tag != "g":
            continue
        bb = element_bbox(el)
        if not bb:
            continue
        w = bb[2] - bb[0]
        h = bb[3] - bb[1]
        if tag == "rect" and w > 5000:  # never
            continue
        # skip full-canvas backgrounds (huge, no label, no id/class)
        if tag == "rect" and not el.get("id") and not el.get("class"):
            vb = [float(x) for x in re.split(r"[ ,]+", root.get("viewBox") or "0 0 100 100") if x]
            if len(vb) == 4 and w >= vb[2] * 0.97 and h >= vb[3] * 0.97:
                continue
        labs = []
        for ti in t_items:
            if _inside(ti["bbox"], bb):
                labs.append(ti["text"])
        cand = {"tag": tag,
                "id": el.get("id") or "",
                "class": el.get("class") or "",
                "data_role": el.get("data-role") or "",
                "aria_label": el.get("aria-label") or "",
                "bbox": [round(bb[0], 1), round(bb[1], 1), round(w, 1), round(h, 1)],
                "labels_inside": labs}
        # skip pure groups with no distinguishing info
        if tag == "g" and not any(cand[k] for k in ("id", "class", "data_role", "aria_label")) and not labs:
            continue
        candidates.append(cand)
        if len(candidates) >= max_elements:
            break
    return {"figure_id": os.path.splitext(os.path.basename(svg_path))[0],
            "labels": labels, "candidates": candidates}


def infer_kind(path, value, suggestion):
    raw_txt = json.dumps(value, ensure_ascii=False).lower() if not isinstance(value, str) else value.lower()
    kl = path.lower()
    last = kl.split(".")[-1]
    sug = suggestion or {}
    if last in ("note", "comment", "description", "desc", "remark", "remarks",
                "说明", "备注", "备注说明"):
        return "documentation"
    if any(t in raw_txt for t in ("redraw", "re-draw", "重现", "重绘", "视角", "剖面", "构图", "layout change")):
        return "needs_redraw"
    if any(t in raw_txt or t in kl for t in ("icon", "asset", "logo", "素材", "图标", "svg")):
        return "asset_substitution"
    if sug.get("suggested_target"):
        return "expressible"
    if any(t in kl for t in ("dash", "dasharray", "虚线")) or \
            any(t in raw_txt for t in ("dash", "dotted", "dashed", "虚线", "bold", "italic", "粗体",
                                       "斜体", "rounded", "pill", "capsule", "outline",
                                       "stroke", "fill", "color")):
        return "expressible"
    return "needs_review"


def suggested_rule(entry, path=""):
    """Give a concrete skeleton when the raw text / path hints at a simple rule."""
    raw = entry.get("raw_value")
    txt = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    low = txt.lower()
    kl = str(path).lower()
    attrs, text = {}, {}
    numeric_pair = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:px)?[\s,/]+(\d+(?:\.\d+)?)\s*", txt)
    if numeric_pair and ("dash" in kl or "虚线" in kl):
        attrs["stroke_dasharray"] = f"{numeric_pair.group(1)} {numeric_pair.group(2)}"
    elif "dash" in low or "虚线" in txt or "dash" in kl:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:px)?[\s,/]+(\d+(?:\.\d+)?)", txt)
        if m:
            attrs["stroke_dasharray"] = f"{m.group(1)} {m.group(2)}"
        elif "dotted" in low or "点" in txt:
            attrs["stroke_dasharray"] = "2 2"
        else:
            attrs["stroke_dasharray"] = "6 3"
    if "bold" in low or "粗" in txt:
        text["font_weight"] = "bold"
    if "italic" in low or "斜" in txt:
        text["font_style"] = "italic"
    if not attrs and not text:
        return None
    return {"id": "", "selector": {"tag": "rect", "label_contains": "<replace with a label below>"},
            "attrs": attrs, "text": text}


def main():
    args = [a for a in sys.argv[1:]]
    md_path = None
    if "--md" in args:
        i = args.index("--md")
        md_path = args[i + 1]
        del args[i:i + 2]
    if len(args) < 4:
        print("usage: make_rule_worksheet.py <style_config.json> <inventory.json> "
              "<output_dir> <out.json> [--md PATH]")
        sys.exit(2)
    cfg_path, inv_path, outdir, out_json = args[:4]
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    with open(inv_path, encoding="utf-8-sig") as f:
        inv = json.load(f)
    resolution = cfg.get("unmapped_resolution")
    if not isinstance(resolution, list):
        resolution = []
        for item in cfg.get("coverage", []):
            if item.get("status") != "mapped":
                resolution.append({"path": item.get("path", "?"), "raw_value": item.get("value"),
                                   "handling": "", "mapped_to": "", "rule_id": "",
                                   "suggestion": {}})

    figs = []
    fig_dir = os.path.join(outdir, "figures")
    series_dir = inv.get("series_dir") or ""
    for fig in inv.get("figures", []):
        fid = fig.get("id") or fig.get("figure_id")
        if not fid:
            continue
        cands = [os.path.join(fig_dir, f"{fid}.svg")]
        if series_dir:
            cands.append(os.path.join(series_dir, f"{fid}.svg"))
        svg_rel = fig.get("svg")
        if svg_rel:
            cands.append(os.path.join(outdir, svg_rel))
            cands.append(os.path.join(series_dir, os.path.basename(svg_rel)))
        svg = next((p for p in cands if os.path.isfile(p)), None)
        if svg:
            try:
                figs.append(figure_candidates(svg))
            except Exception as e:  # noqa
                figs.append({"figure_id": fid, "labels": [], "candidates": [], "error": str(e)})

    entries = []
    for item in resolution:
        path = item.get("path", "?")
        raw_value = item.get("raw_value")
        sug = item.get("suggestion") or {}
        kind = infer_kind(path, raw_value, sug)
        entries.append({
            "path": path,
            "raw_value": raw_value,
            "suggestion": sug,
            "kind_hint": kind,
            "suggested_rule": suggested_rule({"raw_value": raw_value}, path) if kind == "expressible" else None,
            "decision": "",
            "mapped_to": "",
            "note": "",
            "rule": None,
        })

    worksheet = {
        "schema": "rule_worksheet/v1",
        "note": "Fill `decision` for every entry, then run apply_rule_worksheet.py. "
                "decisions: custom_rule (fill `rule`), mapped_manual (fill `mapped_to`), "
                "ignored_with_reason / manual_svg_edit (fill `note` or `mapped_to`), "
                "needs_redraw (fill `note`; C14 stays unresolved on purpose). "
                "kind_hint=documentation usually means decision=ignored_with_reason.",
        "source_style_config": os.path.abspath(cfg_path),
        "allowed": {
            "selector_keys": ALLOWED_SELECTOR_KEYS,
            "attr_keys": ALLOWED_ATTR_KEYS,
            "text_keys": sorted(TEXT_ATTR_KEYS),
            "decisions": ALLOWED_DECISIONS,
            "rule_keys": ["id", "source_path", "raw", "figures", "enabled", "selector", "attrs", "text", "shape"],
            "shape_kinds": ["cylinder", "document", "parallelogram", "hexagon", "diamond", "pill"],
        },
        "figures": figs,
        "entries": entries,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(worksheet, f, ensure_ascii=False, indent=2)
    print(f"wrote worksheet {out_json} ({len(entries)} entries, {len(figs)} figures)")

    if md_path:
        lines = ["# Rule worksheet", "",
                 f"Source: `{os.path.basename(cfg_path)}` — {len(entries)} UNMAPPED entries.", "",
                 "Allowed selector keys: " + ", ".join(ALLOWED_SELECTOR_KEYS),
                 "",
                 "Allowed attr keys: " + ", ".join(ALLOWED_ATTR_KEYS),
                 "",
                 "Allowed decisions: " + ", ".join(ALLOWED_DECISIONS), "",
                 "Example custom_rule:",
                 "```json",
                 json.dumps({"id": "r1", "selector": {"tag": "rect", "label_contains": "Sample"},
                             "attrs": {"stroke_dasharray": "6 3"}, "text": {"font_weight": "bold"}},
                            ensure_ascii=False, indent=2),
                 "```", ""]
        lines.append("## Figures and candidate elements")
        for fg in figs:
            lines.append(f"### {fg['figure_id']}")
            lines.append("Labels: " + json.dumps(fg.get("labels", []), ensure_ascii=False))
            lines.append("")
            lines.append("| tag | id | class | data-role | bbox (x,y,w,h) | labels inside |")
            lines.append("|---|---|---|---|---|---|")
            for c in fg.get("candidates", [])[:40]:
                lines.append(f"| {c['tag']} | {c['id']} | {c['class']} | {c['data_role']} | "
                             f"{c['bbox']} | {', '.join(c['labels_inside'])} |")
            lines.append("")
        lines.append("## UNMAPPED entries")
        for i, e in enumerate(entries, 1):
            lines.append(f"### {i}. `{e['path']}` ({e['kind_hint']})")
            lines.append(f"- raw: `{json.dumps(e['raw_value'], ensure_ascii=False)}`")
            sug = e.get("suggestion") or {}
            lines.append(f"- suggestion: target={sug.get('suggested_target')} value={sug.get('suggested_value')} "
                         f"confidence={sug.get('confidence')} ({sug.get('reason', '')})")
            if e.get("suggested_rule"):
                lines.append("- rule skeleton: `" + json.dumps(e["suggested_rule"], ensure_ascii=False) + "`")
            lines.append("- decision: (fill custom_rule / mapped_manual / ignored_with_reason / "
                         "manual_svg_edit / needs_redraw)")
            lines.append("")
        os.makedirs(os.path.dirname(os.path.abspath(md_path)), exist_ok=True)
        with open(md_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        print(f"wrote worksheet markdown {md_path}")


if __name__ == "__main__":
    main()
