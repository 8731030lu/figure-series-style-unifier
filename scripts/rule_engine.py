#!/usr/bin/env python3
"""rule_engine.py — shared selector engine for style_config.custom_rules.

Used by restyle_series_svg.py (apply rules to figure SVGs) and
verify_figures.py (C13: assert every rule took effect).

Rule schema:
  {
    "id": "r1",
    "source_path": "style.objects.tube.render",   # provenance (optional)
    "raw": "original text from style.json",       # provenance (optional)
    "figures": ["series_a"],                      # optional scope; default all
    "enabled": true,
    "selector": {
       "tag": "rect" | ["rect","circle"] | "text" | "g",
       "class": "special", "id": "node1", "data_role": "tube",
       "aria_label": "sample",
       "label_contains": "Sample", "label_regex": "^Step\\\\s*1"
    },
    "attrs": {"stroke": "#2C6FBB", "stroke_dasharray": "4 2", "rx": 2,
              "stroke_width": 2, "font_size": 14, "fill": "#FFFFFF", ...},
    "text": {"font_size": 14, "font_weight": "bold", "fill": "#1A1A1A",
             "text_anchor": "middle"}
  }

Selector semantics:
  * If label_contains/label_regex is present:
      - tag "text" (or no tag) -> matches the <text> elements whose text matches.
      - shape tag (rect/circle/ellipse/polygon/polyline/line/path/g) -> matches
        the smallest shape of that tag whose bbox contains a matching text's
        (x,y); the matching <text> elements are returned as `texts` so the
        optional `text` attribute dict is applied/verified on them.
  * Otherwise matches elements by tag/class/id/data_role/aria_label directly.

Attribute names are normalized (underscores -> hyphens; text_fill -> fill).
Stdlib only.
"""
import math
import re
import xml.etree.ElementTree as ET

SHAPE_TAGS = {"rect", "circle", "ellipse", "polygon", "polyline", "line", "path", "g"}
SHAPE_KINDS = {"cylinder", "document", "parallelogram", "hexagon", "diamond", "pill"}
TEXT_ATTR_KEYS = {"font-family", "font-size", "font-weight", "font-style",
                  "text-anchor", "fill", "stroke", "stroke-width", "opacity",
                  "fill-opacity", "stroke-opacity", "letter-spacing"}
NUMERIC_ATTRS = {"stroke-width", "font-size", "rx", "ry", "opacity",
                 "fill-opacity", "stroke-opacity"}

ATTR_ALIASES = {
    "text_fill": "fill",
    "stroke_width": "stroke-width",
    "stroke_dasharray": "stroke-dasharray",
    "stroke_linecap": "stroke-linecap",
    "stroke_linejoin": "stroke-linejoin",
    "font_family": "font-family",
    "font_size": "font-size",
    "font_weight": "font-weight",
    "font_style": "font-style",
    "text_anchor": "text-anchor",
    "fill_opacity": "fill-opacity",
    "stroke_opacity": "stroke-opacity",
    "letter_spacing": "letter-spacing",
}


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def norm_attr_name(k):
    k = str(k).strip().lower().replace("_", "-")
    raw = str(k).strip().lower()
    if raw in ATTR_ALIASES:
        return ATTR_ALIASES[raw]
    return k


def norm_attr_value(attr, v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return " ".join(str(x) for x in v)
    if isinstance(v, float):
        return f"{v:g}"
    s = str(v).strip()
    if attr in NUMERIC_ATTRS:
        try:
            return f"{float(s):g}"
        except ValueError:
            return s
    if attr == "stroke-dasharray":
        return " ".join(re.split(r"[\s,]+", s.strip())) if s.strip().lower() != "none" else "none"
    if attr in ("fill", "stroke", "color", "flood-color"):
        return s.lower()
    return s


# ---------- inline style helpers ----------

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
    prop = prop.lower()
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
    decls = [d for d in style_decls(el) if d[0].lower() != prop.lower()]
    if decls:
        el.set("style", "; ".join(f"{k}:{v}" for k, v in decls))
    elif el.get("style") is not None:
        del el.attrib["style"]


def get_attr_resolved(el, attr):
    """Presentation attribute unless an inline style overrides it."""
    v = style_get(el, attr)
    if v is not None:
        return v.strip()
    v = el.get(attr)
    return v.strip() if isinstance(v, str) else v


def set_attr_resolved(el, attr, value):
    value = str(value)
    el.set(attr, value)
    # inline style would override the presentation attribute: update/remove it
    if style_get(el, attr) is not None:
        style_set(el, attr, value)


# ---------- geometry ----------

def _num(v, default=0.0):
    try:
        return float(str(v).replace("px", "").strip())
    except (TypeError, ValueError):
        return default


def element_bbox(el):
    tag = local(el.tag)
    try:
        if tag == "rect":
            x, y, w, h = _num(el.get("x")), _num(el.get("y")), _num(el.get("width")), _num(el.get("height"))
            return (x, y, x + w, y + h) if w > 0 and h > 0 else None
        if tag == "circle":
            cx, cy, r = _num(el.get("cx")), _num(el.get("cy")), _num(el.get("r"))
            return (cx - r, cy - r, cx + r, cy + r) if r > 0 else None
        if tag == "ellipse":
            cx, cy, rx, ry = _num(el.get("cx")), _num(el.get("cy")), _num(el.get("rx")), _num(el.get("ry"))
            return (cx - rx, cy - ry, cx + rx, cy + ry) if rx > 0 and ry > 0 else None
        if tag == "line":
            x1, y1, x2, y2 = _num(el.get("x1")), _num(el.get("y1")), _num(el.get("x2")), _num(el.get("y2"))
            return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        if tag in ("polygon", "polyline"):
            nums = [float(v) for v in re.findall(r"-?[\d.]+", el.get("points", "") or "")]
            if len(nums) >= 2:
                xs, ys = nums[0::2], nums[1::2]
                return (min(xs), min(ys), max(xs), max(ys))
        if tag == "text":
            x, y = _num(el.get("x")), _num(el.get("y"))
            fs = _num(el.get("font-size") or style_get(el, "font-size"), 16.0)
            txt = "".join(el.itertext()).strip()
            w = len(txt) * fs * 0.6
            anchor = (el.get("text-anchor") or style_get(el, "text-anchor") or "start").lower()
            x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
            return (x0, y - fs * 0.85, x0 + w, y + fs * 0.25)
        if tag == "g":
            boxes = [element_bbox(c) for c in el]
            boxes = [b for b in boxes if b]
            if boxes:
                return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))
    except Exception:
        return None
    return None


def iter_figure_elements(root):
    """Yield elements in document order, skipping defs and embedded assets."""
    def walk(el, in_asset=False):
        tag = local(el.tag)
        if tag == "g" and el.get("data-asset"):
            return
        if tag in ("defs", "filter", "lineargradient", "radialgradient", "clippath",
                   "mask", "pattern", "symbol", "marker", "title", "desc", "metadata"):
            return
        if tag != "svg":
            yield el
        for c in list(el):
            yield from walk(c, in_asset)

    yield from walk(root)


def text_content(el):
    return "".join(el.itertext()).strip()


def _label_matcher(selector):
    contains = selector.get("label_contains")
    regex = selector.get("label_regex")
    if contains is None and regex is None:
        return None

    def match(t):
        if contains is not None and str(contains).lower() not in t.lower():
            return False
        if regex is not None and not re.search(str(regex), t):
            return False
        return True

    return match


def _base_match(el, selector, tag_set):
    tag = local(el.tag)
    if tag in ("svg", "defs", "filter", "lineargradient", "radialgradient", "title",
               "desc", "metadata", "symbol", "clippath", "mask", "pattern", "marker"):
        return False
    if tag_set and tag not in tag_set:
        return False
    if "id" in selector:
        if str(el.get("id") or "") != str(selector["id"]):
            return False
    if "class" in selector:
        wanted = selector["class"].split() if isinstance(selector["class"], str) else list(selector["class"])
        tokens = (el.get("class") or "").split()
        if not all(w in tokens for w in wanted):
            return False
    if "data_role" in selector:
        if str(el.get("data-role") or "") != str(selector["data_role"]):
            return False
    if "aria_label" in selector:
        if str(selector["aria_label"]).lower() not in str(el.get("aria-label") or "").lower():
            return False
    return True


def parse_selector(selector):
    sel = selector or {}
    tags = sel.get("tag", sel.get("tags"))
    if isinstance(tags, str):
        tag_set = {tags.lower()}
    elif isinstance(tags, (list, tuple)) and tags:
        tag_set = {str(t).lower() for t in tags}
    else:
        tag_set = None
    return sel, tag_set


def find_matches(root, selector):
    """Return {"elements": [...], "texts": [...]} matching selector."""
    sel, tag_set = parse_selector(selector)
    if not sel:
        return {"elements": [], "texts": [], "error": "empty selector"}
    label_match = _label_matcher(sel)
    all_els = list(iter_figure_elements(root))
    text_els = [el for el in all_els if local(el.tag) == "text"]

    if label_match is not None:
        matched_texts = [t for t in text_els if text_content(t) and label_match(text_content(t))]
        if not matched_texts:
            return {"elements": [], "texts": []}
        if (tag_set and tag_set <= {"text"}) or (not tag_set):
            # no shape tag: target the text elements themselves
            return {"elements": matched_texts, "texts": matched_texts}
        want_tags = tag_set & SHAPE_TAGS if tag_set else SHAPE_TAGS
        if not want_tags:
            want_tags = {"rect"}
        shapes = [el for el in all_els if local(el.tag) in want_tags and _base_match(el, sel, want_tags)]
        chosen = []
        for t in matched_texts:
            tx = _num(t.get("x"))
            ty = _num(t.get("y"))
            cands = []
            for s in shapes:
                bb = element_bbox(s)
                if not bb:
                    continue
                margin = 14.0 if local(s.tag) == "rect" else 6.0
                if bb[0] - margin <= tx <= bb[2] + margin and bb[1] - margin <= ty <= bb[3] + margin:
                    cands.append((max(bb[2] - bb[0], 1.0) * max(bb[3] - bb[1], 1.0), s))
            if cands:
                cands.sort(key=lambda x: x[0])
                chosen.append(cands[0][1])
        # dedupe preserving order
        seen = set()
        elements = []
        for el in chosen:
            if id(el) not in seen:
                seen.add(id(el))
                elements.append(el)
        return {"elements": elements, "texts": matched_texts}

    matched = [el for el in all_els if _base_match(el, sel, tag_set)]
    texts = [el for el in matched if local(el.tag) == "text"]
    return {"elements": matched, "texts": texts}


def _shape_points(kind, x, y, w, h):
    """Polygon points approximating a schematic outline inside bbox (x,y,w,h)."""
    if kind == "parallelogram":
        slant = min(w * 0.18, h * 0.5, 28.0)
        return [(x + slant, y), (x + w, y), (x + w - slant, y + h), (x, y + h)]
    if kind == "hexagon":
        cut = min(w * 0.18, 28.0)
        return [(x + cut, y), (x + w - cut, y), (x + w, y + h / 2.0),
                (x + w - cut, y + h), (x + cut, y + h), (x, y + h / 2.0)]
    if kind == "diamond":
        return [(x + w / 2.0, y), (x + w, y + h / 2.0),
                (x + w / 2.0, y + h), (x, y + h / 2.0)]
    if kind == "pill":
        r = min(h / 2.0, w / 2.0)
        pts = []
        # right semicircle (from top to bottom)
        for i in range(13):
            a = -math.pi / 2 + math.pi * i / 12.0
            pts.append((x + w - r + r * math.cos(a), y + h / 2.0 + r * math.sin(a)))
        # left semicircle (from bottom to top)
        for i in range(13):
            a = math.pi / 2 + math.pi * i / 12.0
            pts.append((x + r + r * math.cos(a), y + h / 2.0 + r * math.sin(a)))
        return pts
    if kind == "document":
        wave = min(h * 0.16, 10.0)
        ybase = y + h - wave
        pts = [(x, y), (x + w, y), (x + w, ybase)]
        n = 16
        for i in range(n + 1):
            t = 1.0 - i / float(n)  # right -> left
            px = x + w * t
            py = ybase + wave * 0.55 * math.sin(2.0 * math.pi * t)
            pts.append((px, py))
        pts.append((x, ybase))
        return pts
    if kind == "cylinder":
        ry = min(h * 0.18, 16.0)
        pts = []
        # top ellipse upper half: left -> right
        for i in range(13):
            a = math.pi - math.pi * i / 12.0  # pi -> 0
            pts.append((x + w / 2.0 + (w / 2.0) * math.cos(a),
                        y + ry + ry * math.sin(a)))
        # right side down then bottom ellipse lower half: right -> left
        for i in range(13):
            a = 0.0 + math.pi * i / 12.0  # 0 -> pi
            pts.append((x + w / 2.0 + (w / 2.0) * math.cos(a),
                        y + h - ry + ry * math.sin(a)))
        return pts
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def _apply_shape_action(root, rule, matches):
    """Insert a declarative overlay shape path after each matched rect and hide
    the original rect (display:none). Overlay carries data-rule-overlay/kind."""
    kind = str(rule.get("shape") or "").strip().lower()
    if kind not in SHAPE_KINDS:
        return 0
    rid = str(rule.get("id") or rule.get("source_path") or "rule")
    parent_map = {}
    for p in root.iter():
        for c in list(p):
            parent_map[c] = p
    applied = 0
    for el in matches["elements"]:
        if local(el.tag) != "rect":
            continue
        bb = element_bbox(el)
        if not bb:
            continue
        w = bb[2] - bb[0]
        h = bb[3] - bb[1]
        if w <= 0 or h <= 0:
            continue
        pts = _shape_points(kind, bb[0], bb[1], w, h)
        d = "M " + " L ".join(f"{px:.2f},{py:.2f}" for px, py in pts) + " Z"
        ns = ""
        if "}" in el.tag:
            ns = el.tag.split("}", 1)[0] + "}"
        path = ET.Element(ns + "path")
        path.set("d", d)
        for attr in ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity",
                     "opacity", "stroke-linecap", "stroke-linejoin"):
            v = get_attr_resolved(el, attr)
            if v is not None:
                path.set(attr, v)
        if path.get("fill") is None:
            path.set("fill", "none")
        if path.get("stroke") is None:
            path.set("stroke", "none")
        path.set("data-rule-overlay", rid)
        path.set("data-rule-kind", "shape")
        path.set("data-shape-kind", kind)
        # copy dasharray if the original carried one (e.g. via earlier attrs rule)
        dash = get_attr_resolved(el, "stroke-dasharray")
        if dash:
            path.set("stroke-dasharray", dash)
        parent = parent_map.get(el)
        if parent is None:
            continue
        parent.insert(list(parent).index(el) + 1, path)
        # hide the original rect while keeping it in the tree (C1 counts stay)
        if style_get(el, "display") is not None:
            style_set(el, "display", "none")
        else:
            el.set("display", "none")
        applied += 1
    return applied


def apply_rule(root, rule):
    """Apply one rule. Returns {"elements": n, "texts": n}."""
    sel = rule.get("selector") or {}
    matches = find_matches(root, sel)
    attrs = {norm_attr_name(k): v for k, v in (rule.get("attrs") or {}).items()}
    text_attrs = {norm_attr_name(k): v for k, v in (rule.get("text") or {}).items()}
    ne = 0
    nt = 0
    for el in matches["elements"]:
        for attr, v in attrs.items():
            set_attr_resolved(el, attr, norm_attr_value(attr, v))
        ne += 1
    for el in matches["texts"]:
        for attr, v in text_attrs.items():
            set_attr_resolved(el, attr, norm_attr_value(attr, v))
        nt += 1
    shape_kind = str(rule.get("shape") or "").strip().lower()
    if shape_kind:
        ne = max(ne, _apply_shape_action(root, rule, matches))
    return {"elements": ne, "texts": nt}


def check_rule_on_root(root, rule):
    """Return list of problems for one rule on one SVG root."""
    problems = []
    sel = rule.get("selector") or {}
    matches = find_matches(root, sel)
    if not matches["elements"] and not matches["texts"]:
        problems.append("selector matched nothing")
        return problems
    attrs = {norm_attr_name(k): v for k, v in (rule.get("attrs") or {}).items()}
    text_attrs = {norm_attr_name(k): v for k, v in (rule.get("text") or {}).items()}

    def compare(el, attr, expected, role):
        actual = get_attr_resolved(el, attr)
        if actual is None:
            problems.append(f"{role}<{local(el.tag)}> missing attr {attr} (expected {expected})")
            return
        a_norm = norm_attr_value(attr, actual)
        e_norm = norm_attr_value(attr, expected)
        if attr in NUMERIC_ATTRS:
            try:
                if abs(float(actual) - float(expected)) <= 1e-6:
                    return
            except (TypeError, ValueError):
                pass
        if a_norm != e_norm:
            problems.append(f"{role}<{local(el.tag)}> attr {attr}={actual!r} != expected {expected!r}")

    for el in matches["elements"]:
        for attr, v in attrs.items():
            compare(el, attr, v, "element")
    if text_attrs:
        if not matches["texts"]:
            problems.append("rule has text attrs but no matched <text> elements")
        for el in matches["texts"]:
            for attr, v in text_attrs.items():
                compare(el, attr, v, "text")
    shape_kind = str(rule.get("shape") or "").strip().lower()
    if shape_kind:
        if shape_kind not in SHAPE_KINDS:
            problems.append(f"unknown shape kind: {shape_kind}")
        else:
            rid = str(rule.get("id") or rule.get("source_path") or "rule")
            overlays = [el for el in root.iter()
                        if local(el.tag) == "path" and el.get("data-rule-overlay") == rid
                        and el.get("data-rule-kind") == "shape"
                        and el.get("data-shape-kind") == shape_kind]
            matched_rects = [el for el in matches["elements"] if local(el.tag) == "rect"]
            if not matched_rects:
                problems.append("shape action matched no rect elements")
            elif len(overlays) < len(matched_rects):
                problems.append(f"shape overlays missing: found {len(overlays)} expected {len(matched_rects)}")
            for el in matched_rects:
                if str(get_attr_resolved(el, "display") or "").lower() != "none":
                    problems.append("original rect not hidden (display != none)")
    return problems


def rule_scope_figures(rule):
    figs = rule.get("figures")
    if isinstance(figs, str):
        return [figs]
    if isinstance(figs, list):
        return [str(f) for f in figs]
    return None


def rule_enabled(rule):
    v = rule.get("enabled", True)
    if isinstance(v, str):
        return v.strip().lower() not in ("false", "0", "no", "off")
    return bool(v)
