#!/usr/bin/env python3
"""apply_rule_worksheet.py <worksheet.json> <style_config.json> [--out PATH] [--report PATH]

v3.3: validate an agent-filled rule worksheet and patch style_config.json:

  * custom_rule  -> append a validated rule to custom_rules, set
                    handling="custom_rule", rule_id, mapped_to
  * mapped_manual -> handling="mapped_manual", mapped_to required
  * ignored_with_reason / manual_svg_edit -> handling set, note/mapped_to required
  * needs_redraw -> handling="needs_redraw" (C14 stays unresolved on purpose)

Validation is strict: selector keys / attr keys / rule keys must come from the
allowed vocabulary (typos are rejected, not silently ignored); rule ids must be
unique; every entry needs a decision (unless the config already has a non-empty
handling and the entry decision is blank). Stdlib only.
"""
import json
import os
import sys

try:
    from rule_engine import TEXT_ATTR_KEYS, norm_attr_name
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rule_engine import TEXT_ATTR_KEYS, norm_attr_name

SELECTOR_KEYS = {"tag", "tags", "class", "id", "data_role", "aria_label",
                 "label_contains", "label_regex"}
RULE_KEYS = {"id", "source_path", "raw", "figures", "enabled", "selector", "attrs", "text", "shape"}
SHAPE_KINDS = {"cylinder", "document", "parallelogram", "hexagon", "diamond", "pill"}
ATTR_KEYS = {"fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
             "stroke-linejoin", "opacity", "fill-opacity", "stroke-opacity",
             "rx", "ry", "font-family", "font-size", "font-weight", "font-style",
             "text-anchor", "letter-spacing"}
DECISIONS = {"custom_rule", "mapped_manual", "ignored_with_reason", "manual_svg_edit",
             "needs_redraw"}


def validate_rule(rule, rid_seen):
    """Return list of error strings for one custom_rules entry."""
    errs = []
    if not isinstance(rule, dict):
        return ["rule must be an object"]
    extra = set(rule.keys()) - RULE_KEYS
    if extra:
        errs.append(f"rule has unknown keys: {sorted(extra)}")
    rid = str(rule.get("id") or "").strip()
    if not rid:
        errs.append("rule.id is required")
    elif rid in rid_seen:
        errs.append(f"duplicate rule id: {rid}")
    sel = rule.get("selector")
    if not isinstance(sel, dict) or not sel:
        errs.append("rule.selector must be a non-empty object")
    else:
        bad = set(sel.keys()) - SELECTOR_KEYS
        if bad:
            errs.append(f"unknown selector keys: {sorted(bad)}")
        if "tag" in sel or "tags" in sel:
            tags = sel.get("tag", sel.get("tags"))
            allowed_tags = {"rect", "circle", "ellipse", "polygon", "polyline", "line",
                            "path", "g", "text"}
            if isinstance(tags, str):
                if tags not in allowed_tags:
                    errs.append(f"unsupported tag selector: {tags}")
            elif isinstance(tags, list):
                badt = [t for t in tags if t not in allowed_tags]
                if badt:
                    errs.append(f"unsupported tag selector(s): {badt}")
            else:
                errs.append("tag selector must be a string or list of strings")
        if not any(k in sel for k in ("tag", "tags", "class", "id", "data_role",
                                      "aria_label", "label_contains", "label_regex")):
            errs.append("selector has no matching condition")
    for field in ("attrs", "text"):
        d = rule.get(field)
        if d is None:
            continue
        if not isinstance(d, dict):
            errs.append(f"rule.{field} must be an object")
            continue
        for k in d.keys():
            nk = norm_attr_name(k)
            if field == "text":
                if nk not in TEXT_ATTR_KEYS:
                    errs.append(f"unsupported text attr: {k}")
            else:
                if nk not in ATTR_KEYS:
                    errs.append(f"unsupported attr: {k}")
    if "shape" in rule:
        sk = str(rule.get("shape") or "").strip().lower()
        if sk not in SHAPE_KINDS:
            errs.append(f"unsupported shape kind: {rule.get('shape')!r} (allowed: {sorted(SHAPE_KINDS)})")
    if not rule.get("attrs") and not rule.get("text") and not rule.get("shape"):
        errs.append("rule must define attrs, text and/or shape")
    return errs


def main():
    args = sys.argv[1:]
    out_path = None
    report_path = None
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--out" and i + 1 < len(args):
            out_path = args[i + 1]; i += 2
        elif args[i] == "--report" and i + 1 < len(args):
            report_path = args[i + 1]; i += 2
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 2:
        print("usage: apply_rule_worksheet.py <worksheet.json> <style_config.json> "
              "[--out PATH] [--report PATH]")
        sys.exit(2)
    ws_path, cfg_path = positional[:2]
    out_path = out_path or cfg_path
    with open(ws_path, encoding="utf-8-sig") as f:
        ws = json.load(f)
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    if not isinstance(ws, dict) or ws.get("schema") != "rule_worksheet/v1":
        print("ERROR: not a rule_worksheet/v1 document")
        sys.exit(2)

    resolution = cfg.get("unmapped_resolution")
    if not isinstance(resolution, list):
        resolution = []
        cfg["unmapped_resolution"] = resolution
    res_by_path = {str(item.get("path")): item for item in resolution if isinstance(item, dict)}
    rules = cfg.get("custom_rules")
    if not isinstance(rules, list):
        rules = []
        cfg["custom_rules"] = rules
    rid_seen = set()
    for r in rules:
        if isinstance(r, dict) and r.get("id"):
            rid_seen.add(str(r["id"]))

    errors, applied, kept, needs_redraw = [], [], 0, []
    entries = ws.get("entries") or []
    for idx, e in enumerate(entries):
        if not isinstance(e, dict):
            errors.append(f"entry #{idx}: not an object")
            continue
        path = str(e.get("path") or "")
        decision = str(e.get("decision") or "").strip()
        res = res_by_path.get(path)
        if res is None:
            errors.append(f"{path}: path not present in style_config.unmapped_resolution")
            continue
        if not decision:
            if str(res.get("handling") or "").strip():
                kept += 1
                continue
            errors.append(f"{path}: missing decision")
            continue
        if decision not in DECISIONS:
            errors.append(f"{path}: unknown decision {decision!r}")
            continue
        note = str(e.get("note") or "").strip()
        mapped_to = str(e.get("mapped_to") or "").strip()
        if decision == "custom_rule":
            rule = e.get("rule")
            rerrs = validate_rule(rule, rid_seen)
            if rerrs:
                errors.extend(f"{path}: {x}" for x in rerrs)
                continue
            rule = dict(rule)
            rule["id"] = str(rule["id"]).strip()
            rule.setdefault("source_path", path)
            rule.setdefault("raw", e.get("raw_value"))
            rid_seen.add(rule["id"])
            rules.append(rule)
            res["handling"] = "custom_rule"
            res["rule_id"] = rule["id"]
            res["mapped_to"] = f"custom_rules[{len(rules) - 1}]"
            if note:
                res["note"] = note
            applied.append({"path": path, "decision": decision, "rule_id": rule["id"]})
        elif decision == "mapped_manual":
            if not mapped_to:
                errors.append(f"{path}: mapped_manual requires mapped_to")
                continue
            res["handling"] = "mapped_manual"
            res["mapped_to"] = mapped_to
            if note:
                res["note"] = note
            applied.append({"path": path, "decision": decision, "mapped_to": mapped_to})
        elif decision in ("ignored_with_reason", "manual_svg_edit"):
            if not (note or mapped_to):
                errors.append(f"{path}: {decision} requires note or mapped_to")
                continue
            res["handling"] = decision
            res["mapped_to"] = mapped_to or note
            if note:
                res["note"] = note
            applied.append({"path": path, "decision": decision})
        elif decision == "needs_redraw":
            if not note:
                errors.append(f"{path}: needs_redraw requires note explaining the requirement")
                continue
            res["handling"] = "needs_redraw"
            res["mapped_to"] = ""
            res["note"] = note
            needs_redraw.append(path)
            applied.append({"path": path, "decision": decision})

    if errors:
        print(f"ERROR: worksheet validation failed ({len(errors)} issue(s)):")
        for e in errors:
            print("  - " + e)
        if report_path:
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump({"ok": False, "errors": errors}, f, ensure_ascii=False, indent=2)
        sys.exit(1)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    report = {"ok": True, "applied": applied, "kept_existing": kept,
              "needs_redraw": needs_redraw, "custom_rules_total": len(rules),
              "out": os.path.abspath(out_path)}
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"worksheet applied: {len(applied)} updated, {kept} kept, "
          f"{len(needs_redraw)} need redraw -> {out_path}")
    if needs_redraw:
        print("NOTE: needs_redraw entries stay unresolved by design (C14 will fail): " + str(needs_redraw))


if __name__ == "__main__":
    main()
