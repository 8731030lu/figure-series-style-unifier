#!/usr/bin/env python3
"""visual_qa.py <inventory.json> <style_config.json> <output_dir>
               [--render-dir DIR] [--report PATH]

v3.4 deterministic post-render visual QA (stdlib only, no vision model needed):
  * every figure PNG exists, header matches inventory orientation;
  * sampled palette compliance (C9-like), blank/near-blank detection;
  * content ink bounding box + margins (detect clipped/off-canvas drawings);
  * placeholder-glyph detection from render reports (stdlib_info / warnings),
    escalated to an error when the figure contains non-ASCII labels;
  * cross-figure canvas-aspect consistency warnings;
  * svg_audit warnings from restyle_report.json.
Writes JSON (default <output_dir>/visual_qa.json) and returns exit 0 when no
error-level issues remain, 1 otherwise.
"""
import json
import os
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import verify_figures as vf  # noqa: E402


def has_non_ascii(texts):
    return any(any(ord(ch) > 127 for ch in str(t)) for t in texts)


def local_tag(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def svg_content_audit(svg_path, labels):
    """Return (texts, missing_labels, feature_warnings) for an output SVG."""
    try:
        root = ET.parse(svg_path).getroot()
    except Exception as e:
        return None, [], [f"SVG parse error: {e}"]
    texts = []
    features = {}
    for el in root.iter():
        tag = local_tag(el.tag)
        if tag == "text":
            texts.append("".join(el.itertext()).strip())
        if tag in ("use", "symbol", "marker", "clipPath", "mask", "pattern",
                   "textPath", "foreignObject"):
            features[tag] = features.get(tag, 0) + 1
    norm_texts = {t.strip() for t in texts if t.strip()}
    missing = [str(lab) for lab in labels or [] if str(lab).strip()
               and str(lab).strip() not in norm_texts]
    fwarn = [f"{k} x{v} present; review visual fidelity" for k, v in sorted(features.items())]
    if not texts and labels:
        fwarn.append("SVG contains no <text> elements while inventory has labels")
    return texts, missing, fwarn


def inspect_png(png_path, allowed, bg_rgb=(255, 255, 255), step=4):
    hdr = vf.png_header(png_path)
    if hdr is None:
        return {"readable": False, "error": "not a PNG"}
    out = {"readable": True, "width": hdr["width"], "height": hdr["height"]}
    decoded = vf.png_decode(png_path)
    if decoded is None:
        out["decodable"] = False
        return out
    out["decodable"] = True
    w, h, rows = decoded
    ratio, total = vf.pixel_palette_match(w, h, rows, allowed, step=step, tol=70)
    out["palette_ratio"] = round(ratio, 4)
    out["sampled_pixels"] = total
    bg = bg_rgb
    sampled = 0
    nonbg = 0
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(0, h, step):
        row = rows[y]
        for x in range(0, w, step):
            r, g, b = row[x]
            sampled += 1
            dist = abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2])
            if dist > 24:
                nonbg += 1
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    out["ink_ratio"] = round(nonbg / float(sampled or 1), 4)
    if maxx >= 0:
        out["content_bbox_px"] = [minx, miny, maxx, maxy]
        out["margins_px"] = {"left": minx, "top": miny, "right": w - 1 - maxx, "bottom": h - 1 - maxy}
    else:
        out["content_bbox_px"] = None
    return out


def main():
    args = sys.argv[1:]
    render_dir = None
    report_path = None
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--render-dir" and i + 1 < len(args):
            render_dir = args[i + 1]; i += 2
        elif args[i] == "--report" and i + 1 < len(args):
            report_path = args[i + 1]; i += 2
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 3:
        print("usage: visual_qa.py <inventory.json> <style_config.json> <output_dir> "
              "[--render-dir DIR] [--report PATH]")
        sys.exit(2)
    inv_path, cfg_path, out_dir = positional[:3]
    with open(inv_path, encoding="utf-8-sig") as f:
        inv = json.load(f)
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    try:
        allowed = vf.palette_set(cfg)
    except Exception:
        allowed = {"#ffffff", "#000000"}
    pal = cfg.get("palette", {}) if isinstance(cfg.get("palette"), dict) else {}
    bg_hex = str(pal.get("background") or "#FFFFFF").lower()
    bg_rgb = vf.hex_rgb(bg_hex) if re_match_hex(bg_hex) else (255, 255, 255)

    # render reports keyed by svg basename
    render_by_fig = {}
    if render_dir and os.path.isdir(render_dir):
        for name in sorted(os.listdir(render_dir)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(render_dir, name), encoding="utf-8-sig") as f:
                    rep = json.load(f)
            except Exception:
                continue
            svg = rep.get("svg") or ""
            fid = os.path.splitext(os.path.basename(svg))[0] if svg else os.path.splitext(name)[0]
            render_by_fig[fid] = rep
    audit_by_fig = {}
    rp = os.path.join(out_dir, "restyle_report.json")
    if os.path.exists(rp):
        try:
            with open(rp, encoding="utf-8-sig") as f:
                rr = json.load(f)
            for fr in rr.get("figures", []):
                audit_by_fig[fr.get("figure_id") or os.path.splitext(fr.get("file", ""))[0]] = fr.get("svg_audit", {})
        except Exception:
            pass

    report = {"schema": "visual_qa/v1", "ok": True, "figures": [], "series_issues": [], "warnings": []}
    aspects = []
    for fig in inv.get("figures", []):
        fid = fig.get("id", "?")
        svg_path = os.path.join(out_dir, fig.get("svg") or f"figures/{fid}.svg")
        png_path = os.path.join(out_dir, fig.get("png") or f"figures/{fid}.png")
        finfo = {"figure": fid, "svg": os.path.relpath(svg_path, out_dir) if os.path.exists(svg_path) else "",
                 "png": os.path.relpath(png_path, out_dir) if os.path.exists(png_path) else "",
                 "issues": [], "warnings": []}
        if not os.path.exists(svg_path):
            finfo["issues"].append({"level": "error", "code": "svg_missing", "detail": svg_path})
        else:
            texts, missing_l, feature_warns = svg_content_audit(svg_path, fig.get("labels") or [])
            if texts is None:
                finfo["issues"].append({"level": "error", "code": "svg_unreadable",
                                        "detail": feature_warns[0] if feature_warns else "SVG parse error"})
                feature_warns = []
            elif missing_l:
                finfo["issues"].append({"level": "error", "code": "labels_missing",
                                        "detail": f"{len(missing_l)} label(s) not found as <text>: {missing_l[:6]}"})
            for fw in feature_warns:
                finfo["warnings"].append({"level": "warn", "code": "svg_feature", "detail": fw})
        if not os.path.exists(png_path):
            finfo["issues"].append({"level": "error", "code": "png_missing", "detail": png_path})
        else:
            png_info = inspect_png(png_path, allowed, bg_rgb=bg_rgb)
            finfo.update(png_info)
            if not png_info.get("readable"):
                finfo["issues"].append({"level": "error", "code": "png_unreadable", "detail": png_info.get("error")})
            elif png_info.get("decodable"):
                if png_info.get("palette_ratio", 1.0) < 0.95:
                    finfo["issues"].append({"level": "error", "code": "palette_drift",
                                            "detail": f"palette ratio {png_info['palette_ratio']} < 0.95"})
                if png_info.get("ink_ratio", 1.0) < 0.002:
                    finfo["issues"].append({"level": "error", "code": "blank_png",
                                            "detail": f"ink ratio {png_info.get('ink_ratio')} (near blank)"})
                margins = png_info.get("margins_px") or {}
                tight = {k: v for k, v in margins.items() if isinstance(v, (int, float)) and v <= 1}
                if tight and png_info.get("content_bbox_px"):
                    finfo["warnings"].append({"level": "warn", "code": "content_touches_edge",
                                              "detail": f"ink touches canvas edge: {tight}"})
                w, h = png_info["width"], png_info["height"]
                if w and h:
                    aspects.append(round(w / float(h), 4))
                orient = str(fig.get("orientation") or "").lower()
                if orient == "horizontal" and w < h:
                    finfo["issues"].append({"level": "error", "code": "orientation_mismatch",
                                            "detail": f"expected horizontal, PNG {w}x{h}"})
                if orient == "vertical" and w > h:
                    finfo["issues"].append({"level": "error", "code": "orientation_mismatch",
                                            "detail": f"expected vertical, PNG {w}x{h}"})
            else:
                finfo["warnings"].append({"level": "warn", "code": "png_not_decodable",
                                          "detail": "stdlib checker skipped; verify by vision"})
        rep = render_by_fig.get(fid) or {}
        info = rep.get("stdlib_info") if isinstance(rep.get("stdlib_info"), dict) else {}
        ph = int(info.get("placeholder_glyphs") or 0)
        warns = rep.get("warnings") or []
        ph_warn = any("placeholder boxes" in str(x) for x in warns)
        non_ascii = has_non_ascii(fig.get("labels", []))
        if ph > 0 or ph_warn:
            msg = {"level": "error" if non_ascii else "warn", "code": "placeholder_glyphs",
                   "detail": f"placeholder glyphs={ph} (engine={info.get('text_engine', 'unknown')})"}
            (finfo["issues"] if non_ascii else finfo["warnings"]).append(msg)
        for wmsg in warns:
            if "placeholder boxes" in str(wmsg):
                continue
            finfo["warnings"].append({"level": "warn", "code": "render_warning", "detail": str(wmsg)})
        if rep.get("backend"):
            finfo["png_backend"] = rep.get("backend")
            finfo["text_engine"] = info.get("text_engine") or ""
        aud = audit_by_fig.get(fid) or {}
        for aw in aud.get("warnings") or []:
            finfo["warnings"].append({"level": "warn", "code": "svg_audit", "detail": aw})
        if rep.get("backend") == "stdlib" and any(
                int(aud.get(k) or 0) > 0
                for k in ("use", "symbol", "marker", "clipPath", "mask", "pattern", "tspan", "external_image")):
            finfo["warnings"].append({
                "level": "warn", "code": "complex_svg_stdlib_fallback",
                "detail": "complex SVG dialect rendered by stdlib fallback; verify with vision/browser"})
        finfo["ok"] = not any(x.get("level") == "error" for x in finfo["issues"])
        if not finfo["ok"]:
            report["ok"] = False
        report["figures"].append(finfo)

    if len(set(aspects)) > 1:
        report["series_issues"].append({"level": "warn", "code": "aspect_mismatch",
                                        "detail": f"different PNG aspect ratios across series: {sorted(set(aspects))}"})
    report["summary"] = {
        "figures": len(report["figures"]),
        "errors": sum(1 for f in report["figures"] for i in f["issues"] if i.get("level") == "error"),
        "warnings": sum(1 for f in report["figures"] for i in f["warnings"]) + len(report["series_issues"]),
        "ok": report["ok"],
    }
    out = report_path or os.path.join(out_dir, "visual_qa.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"wrote {out}: figures={report['summary']['figures']} errors={report['summary']['errors']} "
          f"warnings={report['summary']['warnings']} ok={report['ok']}")
    for f in report["figures"]:
        for msg in f["issues"] + f["warnings"]:
            print(f"  [{msg['level'].upper()}] {f['figure']} {msg['code']}: {msg['detail']}")
    sys.exit(0 if report["ok"] else 1)


def re_match_hex(s):
    import re
    return bool(re.fullmatch(r"#[0-9a-f]{6}", str(s or "").lower()))


if __name__ == "__main__":
    main()
