#!/usr/bin/env python3
"""svg_css.py — CSS <style> inlining + SVG dialect audit for restyle_series_svg.py.

inline_css_styles(root):
  * parses simple CSS (<style> text): tag / .class / #id compound selectors,
    comma selector lists, declarations `prop: value;`;
  * cascades by specificity (id > class > tag), later rule wins on ties;
    existing inline style always wins over stylesheet declarations;
  * writes the winning supported declarations into the element's inline style
    (so restyle's get_color/style_get see them; restyle then rewrites/unifies
    them normally), and removes the <style> elements so stale CSS cannot
    override the unified palette/fonts;
  * reports unsupported selectors / at-rules honestly in the audit dict
    (they are NOT silently kept: stale colour/font rules must not survive).

audit_dialect(root):
  counts SVG features outside the deterministic restyle subset so the agent
  can review them: use/symbol/marker/clipPath/mask/pattern, tspan, image,
  embedded data-URI images, filter/gradient definitions.

Stdlib only.
"""
import re
import xml.etree.ElementTree as ET

SUPPORTED_CSS_PROPS = {
    "fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
    "stroke-linejoin", "opacity", "fill-opacity", "stroke-opacity",
    "font-family", "font-size", "font-weight", "font-style", "text-anchor",
    "letter-spacing", "rx", "ry",
}


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _strip_comments(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def parse_css(text):
    """Return (rules, skipped_at_rules). rules: list of {selectors:[...], decls:{}}"""
    text = _strip_comments(text or "")
    # remove @-rules blocks/statements for now (record them)
    skipped_at = re.findall(r"@[a-zA-Z-]+[^{;]*", text)
    text = re.sub(r"@[a-zA-Z-]+[^{]*\{[^}]*\}", " ", text)
    text = re.sub(r"@[a-zA-Z-]+[^;]*;", " ", text)
    rules = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        sel_txt = m.group(1).strip()
        body = m.group(2)
        if not sel_txt:
            continue
        decls = {}
        for part in body.split(";"):
            if ":" not in part:
                continue
            k, v = part.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if k and v:
                decls[k] = v
        if not decls:
            continue
        selectors = [s.strip() for s in sel_txt.split(",") if s.strip()]
        rules.append({"selectors": selectors, "decls": decls})
    return rules, skipped_at


_SEL_RE = re.compile(r"^([a-zA-Z][\w-]*)?((?:[.#][\w-]+)*)$")


def parse_selector(sel):
    """Return dict(tag, ids, classes, specificity) or None if unsupported."""
    s = sel.strip()
    m = _SEL_RE.match(s)
    if not m:
        return None
    tag = (m.group(1) or "").lower() or None
    rest = m.group(2) or ""
    ids, classes = [], []
    for tok in re.findall(r"[.#][\w-]+", rest):
        if tok.startswith("."):
            classes.append(tok[1:])
        else:
            ids.append(tok[1:])
    if not tag and not ids and not classes:
        return None
    spec = (len(ids), len(classes), 1 if tag else 0)
    return {"tag": tag, "ids": ids, "classes": classes, "specificity": spec}


def selector_matches(el, ps):
    tag = local(el.tag).lower()
    if ps["tag"] and tag != ps["tag"]:
        return False
    if ps["ids"]:
        eid = el.get("id") or ""
        if any(i != eid for i in ps["ids"]):
            return False
    if ps["classes"]:
        toks = (el.get("class") or "").split()
        if any(c not in toks for c in ps["classes"]):
            return False
    return True


def _style_props(el):
    out = {}
    s = el.get("style")
    if not s:
        return out
    for part in s.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k = k.strip().lower()
            if k and k not in out:
                out[k] = v.strip()
    return out


def inline_css_styles(root):
    """Inline <style> CSS into elements and remove <style> nodes. Returns audit."""
    style_els = [el for el in root.iter() if local(el.tag) == "style"]
    audit = {"style_blocks": len(style_els), "css_rules": 0, "css_rules_applied": 0,
             "css_rules_skipped": 0, "skipped_selectors": [], "at_rules_skipped": 0,
             "declarations_inlined": 0, "unsupported_props_inlined_as_is": 0}
    if not style_els:
        return audit
    css_text = "\n".join("".join(el.itertext()) for el in style_els)
    rules, skipped_at = parse_css(css_text)
    audit["at_rules_skipped"] = len(skipped_at)
    audit["css_rules"] = len(rules)
    parsed_rules = []
    for order, rule in enumerate(rules):
        parsed_sels = []
        unsupported = []
        for s in rule["selectors"]:
            ps = parse_selector(s)
            if ps is None:
                unsupported.append(s)
            else:
                parsed_sels.append(ps)
        if unsupported:
            audit["css_rules_skipped"] += 1
            audit["skipped_selectors"].extend(unsupported[:8])
        if parsed_sels:
            parsed_rules.append({"sels": parsed_sels, "decls": rule["decls"], "order": order})
    supported_props = set(SUPPORTED_CSS_PROPS)
    other_props = set()
    for pr in parsed_rules:
        other_props |= (set(pr["decls"].keys()) - supported_props)
    audit["unsupported_props_inlined_as_is"] = len(other_props)

    # include all elements (including text/tspan) except the style nodes themselves
    for el in root.iter():
        tag = local(el.tag)
        if tag in ("style", "defs", "title", "desc", "metadata"):
            continue
        if tag == "svg":
            continue
        winners = {}  # prop -> (specificity, order, value)
        for pr in parsed_rules:
            best_spec = None
            for ps in pr["sels"]:
                if selector_matches(el, ps):
                    if best_spec is None or ps["specificity"] > best_spec:
                        best_spec = ps["specificity"]
            if best_spec is None:
                continue
            for prop, val in pr["decls"].items():
                cand = (best_spec, pr["order"], val)
                cur = winners.get(prop)
                if cur is None or (cand[0], cand[1]) >= (cur[0], cur[1]):
                    winners[prop] = cand
            audit.setdefault("_matched_rules", set()).add(pr["order"])
        if not winners:
            continue
        existing = _style_props(el)
        changed = False
        for prop, (_spec, _order, val) in winners.items():
            if prop in existing:
                continue  # inline style wins over stylesheet
            existing[prop] = val
            changed = True
            audit["declarations_inlined"] += 1
        if changed:
            el.set("style", "; ".join(f"{k}:{v}" for k, v in existing.items()))

    audit["css_rules_applied"] = len(audit.pop("_matched_rules", set()))
    # remove style nodes so no stale CSS overrides the restyled presentation
    for parent in list(root.iter()):
        for child in list(parent):
            if local(child.tag) == "style":
                parent.remove(child)
    return audit


def audit_dialect(root):
    """Count SVG dialect features needing review."""
    counts = {"use": 0, "symbol": 0, "marker": 0, "clipPath": 0, "mask": 0,
              "pattern": 0, "tspan": 0, "image": 0, "data_uri_image": 0,
              "external_image": 0, "filter_defs": 0, "gradient_defs": 0,
              "textPath": 0, "foreignObject": 0, "nested_svg": 0, "rotate_transform": 0}
    for el in root.iter():
        tag = local(el.tag)
        if tag in counts:
            counts[tag] += 1
        if tag == "svg" and el is not root:
            counts["nested_svg"] += 1
        if "rotate(" in str(el.get("transform") or ""):
            counts["rotate_transform"] += 1
        if tag == "image":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or el.get("xlink:href") or ""
            if href.startswith("data:"):
                counts["data_uri_image"] += 1
            elif href:
                counts["external_image"] += 1
        if tag in ("filter",):
            counts["filter_defs"] += 1
        if tag in ("linearGradient", "radialGradient"):
            counts["gradient_defs"] += 1
    counts["warnings"] = []
    for k in ("use", "symbol", "marker", "clipPath", "mask", "pattern", "tspan",
              "textPath", "foreignObject", "nested_svg", "rotate_transform", "external_image"):
        if counts.get(k):
            counts["warnings"].append(f"{k} x{counts[k]} present (not fully rewritten by deterministic restyle; review in final SVG)")
    return counts
