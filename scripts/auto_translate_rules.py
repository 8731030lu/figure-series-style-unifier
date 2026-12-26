#!/usr/bin/env python3
"""auto_translate_rules.py <style_config.json> <inventory.json> <output_dir>
                           [--out PATH] [--report PATH] [--no-docs]

v3.4 deterministic auto-closure of common UNMAPPED style.json directives so the
runtime agent does not have to hand-fill the worksheet for predictable rules:

  * documentation-only keys (note/comment/description/remark/说明/备注) are
    closed as ignored_with_reason;
  * object-specific directives whose key or value expresses a mechanical
    attribute (dash pattern, stroke width, opacity, corner radius, hex/palette
    fill/stroke, bold/italic, font size/family, text anchor, one of the six
    shape kinds) are translated into validated `custom_rules` entries;
  * the target figure object is located from restyled output candidates (or
    the input SVGs via inventory): object-name tokens are matched against the
    candidate's id/class/aria-label/labels_inside to obtain a verifiable
    selector. When no confident candidate exists the entry is LEFT UNRESOLVED
    for the agent worksheet — no guessing.

Rules are validated with apply_rule_worksheet.validate_rule; rule ids are
unique. Output config preserves all other fields. Stdlib only.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from make_rule_worksheet import figure_candidates, infer_kind  # noqa: E402
from apply_rule_worksheet import validate_rule  # noqa: E402

GENERIC = {"box", "boxes", "rect", "rectangle", "node", "nodes", "circle", "ellipse",
           "oval", "line", "arrow", "arrows", "connector", "panel", "frame", "card",
           "group", "shape", "object", "objects", "item", "items", "border", "outline",
           "框", "节点", "圆", "对象", "图形"}
SHAPE_WORDS = {"cylinder", "document", "parallelogram", "hexagon", "diamond", "pill"}
SHAPE_SYNONYMS = {"胶囊": "pill", "胶囊形": "pill", "圆柱": "cylinder", "圆柱体": "cylinder",
                  "文档": "document", "六边形": "hexagon", "菱形": "diamond", "平行四边形": "parallelogram"}
DOC_KEYS = {"note", "notes", "comment", "comments", "description", "desc", "remark",
            "remarks", "说明", "备注", "备注说明"}
COLOR_WORDS = {
    "primary": "primary", "primary_color": "primary", "主色": "primary",
    "secondary": "secondary", "secondary_color": "secondary", "辅助色": "secondary",
    "accent": "accent", "accent_color": "accent", "强调色": "accent",
    "muted": "muted", "muted_color": "muted", "次要色": "muted",
    "text": "text", "text_color": "text", "文字色": "text",
    "background": "background", "bg": "background", "背景": "background",
}


def tokens_of(name):
    """Split an object identifier into meaningful lowercase tokens."""
    name = str(name or "")
    # split camelCase then non-alnum
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    parts = [p.lower() for p in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", name) if p]
    out = []
    for p in parts:
        if p in GENERIC:
            continue
        # CJK single chars are poor tokens; keep CJK runs >=2 chars
        if re.search(r"[\u4e00-\u9fff]", p) and len(p) < 2:
            continue
        out.append(p)
    return out


def tag_from_tokens(tokens, obj_name):
    low = (obj_name or "").lower()
    if any(t in low for t in ("circle", "round", "circle_", "圆")) or "circle" in tokens:
        return "circle"
    if any(t in low for t in ("ellipse", "oval", "椭圆")) or "ellipse" in tokens:
        return "ellipse"
    if any(t in low for t in ("diamond", "hexagon")):
        return "polygon"
    if any(t in low for t in ("arrow", "connector", "line", "link", "箭头", "连线")):
        return "line"
    if any(t in low for t in ("text", "title", "label", "caption", "heading", "note",
                              "文字", "文本", "标题", "标签", "标注")):
        return "text"
    if any(t in low for t in ("icon", "asset", "图标", "素材")):
        return "g"
    if any(t in low for t in ("box", "rect", "card", "panel", "node", "frame", "框", "节点")):
        return "rect"
    return ""


def parse_hex(s):
    if not isinstance(s, str):
        return None
    m = re.search(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", s)
    if not m:
        return None
    h = m.group(0).lower()
    if len(h) == 4:
        h = "#" + "".join(c * 2 for c in h[1:])
    return h


def palette_value(word, cfg):
    pal = cfg.get("palette", {}) if isinstance(cfg.get("palette"), dict) else {}
    obj = pal.get("object_colors", {}) if isinstance(pal.get("object_colors"), dict) else {}
    if word in obj and isinstance(obj[word], str):
        return obj[word]
    if word in pal and isinstance(pal[word], str):
        return pal[word]
    return None


def parse_directive(path, raw_value, cfg):
    """Return (attrs, text, shape) from a path/raw value, or empty dicts."""
    last = path.split(".")[-1].lower()
    obj = path.split(".")[-2] if "." in path else ""
    raw = raw_value if isinstance(raw_value, str) else json.dumps(raw_value, ensure_ascii=False)
    kl = path.lower()
    low = raw.lower().strip()
    attrs, text, shape = {}, {}, None

    # ---- shape words ----
    for w in SHAPE_WORDS:
        if re.search(r"\b" + w + r"\b", low) or w in kl:
            shape = w
            break
    for zh, w in SHAPE_SYNONYMS.items():
        if zh in raw or zh in path:
            shape = w
            break
    if shape:
        return attrs, text, shape

    # ---- stroke dasharray ----
    if any(t in kl for t in ("dash", "虚线")) or any(t in low for t in ("dash", "虚线", "dotted")):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:px)?\s*[\s,/]\s*(\d+(?:\.\d+)?)", raw)
        if m:
            attrs["stroke-dasharray"] = f"{m.group(1)} {m.group(2)}"
        elif "dotted" in low or "点" in raw:
            attrs["stroke-dasharray"] = "2 2"
        else:
            attrs["stroke-dasharray"] = "6 3"

    # ---- numeric attributes ----
    nums = re.findall(r"\d+(?:\.\d+)?", raw)
    if any(t in kl for t in ("stroke_width", "strokewidth", "line_width", "linewidth",
                             "border_width", "线宽", "描边宽")) and nums:
        attrs["stroke-width"] = nums[0]
    if "opacity" in kl or "透明度" in path:
        if nums:
            v = float(nums[0])
            if "%" in raw:
                v = v / 100.0
            elif v > 1.0:
                v = v / 100.0
            if any(t in kl for t in ("fill", "填充")):
                attrs["fill-opacity"] = f"{v:g}"
            elif any(t in kl for t in ("stroke", "描边")):
                attrs["stroke-opacity"] = f"{v:g}"
            else:
                attrs["opacity"] = f"{v:g}"
    if any(t in kl for t in ("rx", "radius", "corner", "圆角")) and "font" not in kl and nums \
            and not any(t in kl for t in ("dash", "虚线")):
        attrs["rx"] = nums[0]
        attrs["ry"] = nums[0]
    # stroke caps / joins (mechanical SVG stroke attributes)
    if any(t in kl for t in ("linecap", "line_cap", "strokecap", "stroke_cap", "线帽", "端点")) or \
            (last == "cap" and "stroke" in kl):
        m = re.search(r"\b(round|square|butt)\b", low)
        if m:
            attrs["stroke-linecap"] = m.group(1)
    if any(t in kl for t in ("linejoin", "line_join", "strokejoin", "stroke_join", "线接", "连接")) or \
            (last == "join" and "stroke" in kl):
        m = re.search(r"\b(round|bevel|miter)\b", low)
        if m:
            attrs["stroke-linejoin"] = m.group(1)

    # ---- fill / stroke colours ----
    h = parse_hex(raw)
    color_role = None
    for w, role in COLOR_WORDS.items():
        if w in low:
            color_role = role
            break
    color_val = h
    if not color_val and color_role:
        color_val = palette_value(color_role, cfg)
    if color_val:
        if any(t in kl for t in ("stroke", "描边", "border")) and "width" not in kl and "宽" not in path:
            if "dash" not in kl and "虚线" not in kl:
                attrs["stroke"] = color_val
        elif any(t in kl for t in ("fill", "bg", "background", "填充", "底色", "color", "颜色")):
            if not any(t in kl for t in ("stroke", "描边")):
                attrs["fill"] = color_val
            elif "fill" in kl:
                attrs["fill"] = color_val

    # ---- typography ----
    truthy = not re.search(r"^(false|no|none|0|off|否|不)$", low)
    if any(t in kl for t in ("font_weight", "fontweight", "font-weight", "字重")):
        nw = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", raw)]
        if truthy and (re.search(r"\b(bold|semibold|demibold|black|heavy)\b|粗体|加粗", low)
                       or any(x >= 600 for x in nw)):
            text["font-weight"] = "bold"
        elif re.search(r"\b(normal|regular)\b|常规|正常", low):
            text["font-weight"] = "normal"
    elif truthy and (re.search(r"\bbold\b|粗体|加粗", low) or any(t in kl for t in ("bold", "粗体", "加粗"))):
        text["font-weight"] = "bold"
    if truthy and (re.search(r"\bitalic\b|斜体", low) or any(t in kl for t in ("italic", "斜体"))):
        text["font-style"] = "italic"
    font_size_key = (any(t in kl for t in ("font_size", "fontsize", "font_pt", "text_size",
                                           "title_size", "label_size", "字号", "字体大小"))
                     or (last in ("size", "size_pt") and any(t in kl for t in
                          ("font", "text", "label", "title", "字体", "文字", "标题", "标签"))))
    if font_size_key and nums:
        text["font-size"] = nums[0]
    if any(t in kl for t in ("font_family", "fontfamily", "font_family_name", "typeface",
                             "type_face", "font_name", "fontname", "字族", "字体")) and \
            not any(t in kl for t in ("size", "字号", "weight", "粗", "style", "斜")):
        m = re.search(r"['\"]([^'\"]+)['\"]", raw)
        fam = m.group(1).strip() if m else raw.strip()
        if fam and len(fam) <= 80 and not re.search(r"[{};]", fam):
            text["font-family"] = fam
    if any(t in kl for t in ("letter_spacing", "letterspacing", "字间距", "字距")) and nums:
        text["letter-spacing"] = nums[0]
    if any(t in kl for t in ("anchor", "align", "对齐")):
        m = re.search(r"\b(start|end|middle|left|center|centre|right)\b", low)
        if m:
            a = {"left": "start", "center": "middle", "centre": "middle", "right": "end"}.get(m.group(1), m.group(1))
            text["text-anchor"] = a
    return attrs, text, shape


def collect_candidates(inv, output_dir, cache):
    cands = []
    for fig in inv.get("figures", []):
        fid = fig.get("id")
        if not fid:
            continue
        cand_paths = [os.path.join(output_dir, "figures", f"{fid}.svg")]
        if fig.get("source"):
            cand_paths.append(fig["source"])
        if fig.get("svg"):
            cand_paths.append(os.path.join(output_dir, fig["svg"]))
        path = next((p for p in cand_paths if os.path.isfile(p)), None)
        if not path:
            continue
        if path in cache:
            fc = cache[path]
        else:
            try:
                fc = figure_candidates(path)
            except Exception:
                fc = {"figure_id": fid, "labels": [], "candidates": []}
            cache[path] = fc
        for c in fc.get("candidates", []):
            if c.get("tag") not in ("rect", "circle", "ellipse", "polygon", "polyline",
                                    "line", "path", "text", "g"):
                continue
            if c.get("tag") == "g" and not any(c.get(k) for k in ("id", "class", "data_role", "aria_label")):
                continue
            cands.append(c)
    return cands


def pick_selector(obj_name, tokens, desired_tag, cands):
    """Score candidates against object-name tokens; return selector or None."""
    scored = []
    for c in cands:
        tag = c.get("tag")
        if not tag:
            continue
        if tokens:
            sc = 0
            idc = (c.get("id") or "").lower()
            cls = (c.get("class") or "").lower()
            aria = (c.get("aria_label") or "").lower()
            role = (c.get("data_role") or "").lower()
            labs = [str(x) for x in (c.get("labels_inside") or []) if str(x).strip()]
            for tok in tokens:
                if tok in idc:
                    sc += 5
                if tok in cls:
                    sc += 4
                if tok in aria:
                    sc += 4
                if tok in role:
                    sc += 4
                for lab in labs:
                    ll = lab.lower()
                    if tok == ll or tok in re.split(r"[^0-9a-zA-Z\u4e00-\u9fff]+", ll):
                        sc += 3
                    elif tok in ll:
                        sc += 2
            if sc <= 0:
                continue
            if desired_tag and tag == desired_tag:
                sc += 2
            # prefer shapes containing label over groups/paths
            if tag in ("rect", "circle", "ellipse"):
                sc += 1
            scored.append((sc, c, tag, labs, idc, cls, aria))
        else:
            if desired_tag and tag == desired_tag:
                scored.append((2, c, tag, [], (c.get("id") or "").lower(),
                               (c.get("class") or "").lower(), (c.get("aria_label") or "").lower()))
    if not scored:
        if tokens:
            return None
        if desired_tag:
            return {"tag": desired_tag}
        return None
    best = max(s[0] for s in scored)
    top = [s for s in scored if s[0] == best]
    # choose stable target: prefer explicit id/class match, then shortest label
    top.sort(key=lambda s: (0 if (s[4] or s[5]) else 1,
                             min([len(l) for l in s[3]] or [999]),
                             s[2], str(s[1].get("labels_inside"))))
    sc, c, tag, labs, idc, cls, aria = top[0]
    # if several distinct labels tie, prefer the one supported by most candidates
    if tokens and labs:
        from collections import Counter
        cnt = Counter()
        for s in scored:
            if s[0] >= best - 1:
                for l in s[3]:
                    if any(t in l.lower() for t in tokens):
                        cnt[l] += 1
        if cnt:
            common = cnt.most_common(1)[0][0]
            # use exact candidate label to keep rule deterministic
            lab = min((l for l in cnt if any(t in l.lower() for t in tokens)), key=len)
            if any(t in common.lower() for t in tokens):
                lab = common
            return {"tag": tag, "label_contains": lab} if not (idc and any(t in idc for t in tokens)) else \
                {"tag": tag, "id": c.get("id")}
    if idc and any(t in idc for t in tokens):
        return {"tag": tag, "id": c.get("id")}
    if aria and any(t in aria for t in tokens):
        return {"tag": tag, "aria_label": c.get("aria_label")}
    if labs:
        # prefer label containing any token
        hit = next((l for l in labs if any(t in l.lower() for t in tokens)), labs[0])
        return {"tag": tag, "label_contains": hit}
    if cls and any(t in cls for t in tokens):
        # class selector takes single token/class name
        ctok = next((p for p in re.split(r"\s+", (c.get("class") or "").strip()) if p.lower() in cls), None)
        if ctok:
            return {"tag": tag, "class": ctok}
    return None


def main():
    args = sys.argv[1:]
    out_path = None
    report_path = None
    auto_docs = True
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--out" and i + 1 < len(args):
            out_path = args[i + 1]; i += 2
        elif args[i] == "--report" and i + 1 < len(args):
            report_path = args[i + 1]; i += 2
        elif args[i] == "--no-docs":
            auto_docs = False; i += 1
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 3:
        print("usage: auto_translate_rules.py <style_config.json> <inventory.json> <output_dir> "
              "[--out PATH] [--report PATH] [--no-docs]")
        sys.exit(2)
    cfg_path, inv_path, output_dir = positional[:3]
    out_path = out_path or cfg_path
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    with open(inv_path, encoding="utf-8-sig") as f:
        inv = json.load(f)

    resolution = cfg.get("unmapped_resolution")
    if not isinstance(resolution, list):
        resolution = []
        cfg["unmapped_resolution"] = resolution
    rules = cfg.get("custom_rules")
    if not isinstance(rules, list):
        rules = []
        cfg["custom_rules"] = rules
    rid_seen = {str(r.get("id")) for r in rules if isinstance(r, dict) and r.get("id")}
    cache = {}
    cands = None

    report = {"auto_rules": [], "auto_ignored": [], "left_unresolved": [],
              "skipped_existing": [], "errors": []}
    for item in resolution:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "")
        handling = str(item.get("handling") or "").strip()
        if handling and handling.lower() not in ("todo", "unresolved", "pending"):
            report["skipped_existing"].append(path)
            continue
        raw = item.get("raw_value")
        raw_str = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        last = path.split(".")[-1].lower()
        sug = item.get("suggestion") if isinstance(item.get("suggestion"), dict) else {}

        # documentation-only lines: close as ignored_with_reason (non-visual)
        if auto_docs and (last in DOC_KEYS or infer_kind(path, raw, sug) == "documentation"):
            item["handling"] = "ignored_with_reason"
            item["mapped_to"] = "documentation-only"
            item["note"] = "documentation/comment leaf in style.json; no visual requirement"
            report["auto_ignored"].append({"path": path, "reason": "documentation-only"})
            continue

        attrs, text, shape = parse_directive(path, raw, cfg)
        if not attrs and not text and not shape:
            report["left_unresolved"].append({"path": path, "reason": "no mechanical translation"})
            continue

        obj_name = path.split(".")[-2] if "." in path else ""
        tokens = tokens_of(obj_name)
        desired_tag = tag_from_tokens(tokens, obj_name)
        if shape:
            desired_tag = "rect"
        if tokens and desired_tag in ("g",):
            # asset/icon substitution is handled by embed_assets, not custom_rules
            report["left_unresolved"].append({"path": path, "reason": "asset/icon target handled by embed_assets"})
            continue
        if cands is None:
            cands = collect_candidates(inv, output_dir, cache)
        selector = pick_selector(obj_name, tokens, desired_tag, cands)
        if not selector:
            report["left_unresolved"].append({"path": path, "reason": "no confident target object in figures"})
            continue

        base = re.sub(r"[^0-9a-zA-Z_]+", "_", path.replace("style.", "")).strip("_")[:48] or "rule"
        rid = "auto_" + base
        n = 2
        while rid in rid_seen:
            rid = f"auto_{base}_{n}"
            n += 1
        rule = {"id": rid, "source_path": path, "raw": raw_str, "selector": selector}
        if attrs:
            rule["attrs"] = attrs
        if text:
            rule["text"] = text
        if shape:
            rule["shape"] = shape
        errs = validate_rule(rule, rid_seen)
        if errs:
            report["errors"].append({"path": path, "errors": errs})
            report["left_unresolved"].append({"path": path, "reason": "translated rule failed validation"})
            continue
        rules.append(rule)
        rid_seen.add(rid)
        item["handling"] = "custom_rule"
        item["rule_id"] = rid
        item["mapped_to"] = f"custom_rules[{len(rules) - 1}]"
        item["note"] = "auto-translated by auto_translate_rules.py (verify with C13/C14)"
        report["auto_rules"].append({"path": path, "rule_id": rid, "selector": selector,
                                     "attrs": attrs, "text": text, "shape": shape})

    unresolved = [str(x.get("path")) for x in resolution
                  if isinstance(x, dict) and (not str(x.get("handling") or "").strip()
                                              or str(x.get("handling")).lower() in ("todo", "unresolved", "pending"))]
    report["unresolved_after"] = unresolved
    report["entries_total"] = len(resolution)
    cfg["auto_translation"] = {
        "auto_rules": len(report["auto_rules"]),
        "auto_ignored": len(report["auto_ignored"]),
        "left_unresolved": unresolved,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    if report_path:
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"auto_translate_rules: {len(report['auto_rules'])} rule(s), "
          f"{len(report['auto_ignored'])} doc leaf(ies), {len(unresolved)} left unresolved -> {out_path}")
    for r in report["auto_rules"]:
        print(f"  AUTO RULE {r['rule_id']} <- {r['path']} selector={r['selector']} "
              f"attrs={r['attrs']} text={r['text']} shape={r['shape']}")
    for u in report["left_unresolved"]:
        print(f"  UNRESOLVED {u['path']} ({u['reason']})")


if __name__ == "__main__":
    main()
