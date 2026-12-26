#!/usr/bin/env python3
"""verify_figures.py <inventory.json> <style_config.json> <output_dir>
                     [--terms FILE] [--assets-map FILE] [output_contract.json]

v3.2 quantitative checks. Stdlib only.

SVG checks (per figure):
  C1 object counts by tag vs inventory.objects
  C2 every inventory label appears verbatim in <text>; extra texts flagged
  C3 every fill/stroke colour (hex, rgb(), named) lies in palette U asset
     colours U source-asset colours U {white, black}
  C4 all font-family first-names inside typography.family list
PNG checks (per figure, pure-stdlib):
  C6 PNG header readable + orientation matches inventory
  C9 pixel-level palette match (>=95% sampled pixels within tolerance) —
     supported for 8-bit non-interlaced PNG (gray/RGB/RGBA/palette); other
     formats are SKIPPED (pass null), never a failure
Series-level:
  C8 union of SVG colours across figures subset of allowed set
  C10 terms coverage (inventory.terms_required or --terms file first column)
  C11 asset presence (every asset id from --assets-map appears in some figure;
      inventory.assets_expected {figure: [ids]} checked per figure)
  C12 strict style.json conformance (style_strict_palette/font/stroke/rx +
      flat vector: no filters/gradient url fills)
  C13 custom_rules took effect (selector matched + attrs/text hold everywhere)
  C14 unmapped_resolution closure (every UNMAPPED style.json field resolved)
Checks are pass/fail/skipped; exit 0 iff nothing failed.
"""
import csv
import json
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib

try:
    from rule_engine import check_rule_on_root, rule_enabled, rule_scope_figures
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rule_engine import check_rule_on_root, rule_enabled, rule_scope_figures

NS_RE = re.compile(r"^\{.*\}")


def local(tag):
    return NS_RE.sub("", tag)


# ---------- colour helpers ----------

def norm_color(c):
    if c is None:
        return None
    c = c.strip().lower()
    if not c or c in ("none", "transparent", "inherit"):
        return None
    named = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "blue": "#0000ff",
             "green": "#008000", "gray": "#808080", "grey": "#808080",
             "orange": "#ffa500", "purple": "#800080", "yellow": "#ffff00"}
    if c in named:
        return named[c]
    if re.fullmatch(r"#[0-9a-f]{6}", c):
        return c
    if re.fullmatch(r"#[0-9a-f]{3}", c):
        return "#" + "".join(ch * 2 for ch in c[1:])
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,[\d.]+\s*)?\)", c)
    if m:
        return "#" + "".join(f"{int(g):02x}" for g in m.groups())
    return c


def hex_rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


# ---------- SVG parsing ----------

def is_background_rect(el, vb):
    if local(el.tag) != "rect":
        return False
    if el.get("class") == "background":
        return True
    if el.get("stroke"):
        return False
    if vb is None:
        return False
    try:
        x, y = float(el.get("x", 0)), float(el.get("y", 0))
        w, h = float(el.get("width", 0)), float(el.get("height", 0))
    except ValueError:
        return False
    return x <= 0 and y <= 0 and w >= vb[2] * 0.95 and h >= vb[3] * 0.95


def collect_svg(path):
    tree = ET.parse(path)
    root = tree.getroot()
    vb = None
    vbs = root.get("viewBox")
    if vbs:
        parts = re.split(r"[ ,]+", vbs.strip())
        if len(parts) == 4:
            try:
                vb = [float(p) for p in parts]
            except ValueError:
                vb = None
    counts, texts, colors, fonts, asset_marks = {}, [], set(), set(), []
    sws, rxs = set(), set()
    flat = {"filters": 0, "url_refs": 0}

    def walk(el):
        tag = local(el.tag)
        # non-rendered definition containers must not inflate node counts/colours
        if tag in ("defs", "symbol", "marker", "clipPath", "mask", "pattern",
                   "style", "title", "desc", "metadata"):
            return
        # embedded asset groups: record mark, do not count their inner geometry
        if tag == "g" and el.get("data-asset"):
            asset_marks.append(el.get("data-asset"))
            return
        # external asset reference (<image href="asset.svg">) is tracked via C11, not as figure object
        if tag == "image":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or el.get("xlink:href") or ""
            if href and not href.startswith("data:"):
                return
        if is_background_rect(el, vb):
            return
        if tag in ("rect", "circle", "ellipse", "path", "polygon", "polyline", "line", "text", "image"):
            if not el.get("data-rule-overlay"):
                counts[tag] = counts.get(tag, 0) + 1
        if tag == "text":
            t = "".join(el.itertext()).strip()
            if t:
                texts.append(t)
        for attr in ("fill", "stroke", "stop-color"):
            v = el.get(attr)
            if v:
                if "url(" in v:
                    flat["url_refs"] += 1
                c = norm_color(v)
                if c:
                    colors.add(c)
        fam = el.get("font-family") or el.get("font_family")
        if fam:
            fonts.add(fam)
        st = el.get("style") or ""
        for m in re.finditer(r"font-family\s*:\s*([^;]+)", st):
            fonts.add(m.group(1).strip())
        for m in re.finditer(r"(?:fill|stroke)\s*:\s*([^;]+)", st):
            raw = m.group(1).strip()
            if "url(" in raw:
                flat["url_refs"] += 1
            c = norm_color(raw)
            if c and not c.startswith("url("):
                colors.add(c)
        if el.get("filter"):
            flat["filters"] += 1
        if el.get("stroke-width") is not None:
            sws.add(el.get("stroke-width"))
        if tag == "rect" and el.get("rx") is not None:
            rxs.add(el.get("rx"))
        for child in list(el):
            walk(child)

    walk(root)
    return counts, texts, colors, fonts, asset_marks, sws, rxs, flat


# ---------- allowed colour set ----------

def walk_hex(obj, out):
    if isinstance(obj, dict):
        for v in obj.values():
            walk_hex(v, out)
    elif isinstance(obj, list):
        for v in obj:
            walk_hex(v, out)
    elif isinstance(obj, str):
        c = norm_color(obj)
        if c and re.fullmatch(r"#[0-9a-f]{6}", c):
            out.add(c)


def palette_set(cfg):
    out = set()
    pal = cfg.get("palette", {})
    for v in pal.values():
        if isinstance(v, str):
            out.add(norm_color(v))
        elif isinstance(v, dict):
            for vv in v.values():
                if isinstance(vv, str):
                    out.add(norm_color(vv))
    walk_hex(cfg.get("asset_registry", {}), out)
    walk_hex(cfg.get("object_rules", {}), out)
    if isinstance(cfg.get("source_style"), (dict, list)):
        walk_hex(cfg["source_style"], out)
    return {c for c in out if c}


def asset_file_colors(fig, assets_map_data, assets_map_dir=""):
    """Colours of the provided asset SVG files (allowed to remain unchanged)."""
    out = set()
    paths = {}
    for aid, path in (fig.get("assets") or {}).items():
        paths[aid] = path

    def resolve(p):
        if not p:
            return p
        if os.path.exists(p):
            return p
        if assets_map_dir:
            q = os.path.join(assets_map_dir, os.path.basename(p))
            if os.path.exists(q):
                return q
        return p

    if isinstance(assets_map_data, dict):
        def walk(obj, parent_id=None):
            if isinstance(obj, dict):
                aid = parent_id
                if isinstance(obj.get("asset_id"), str):
                    aid = obj["asset_id"]
                    for k in ("source_file", "file", "path", "src"):
                        if isinstance(obj.get(k), str):
                            paths[aid] = resolve(obj[k])
                for k, v in obj.items():
                    if isinstance(v, str) and v.lower().endswith(".svg") and k in ("source_file", "file", "path", "src"):
                        continue
                    if isinstance(v, (dict, list)):
                        walk(v, aid)
            elif isinstance(obj, list):
                for v in obj:
                    walk(v, parent_id)
        walk(assets_map_data)
    for aid, path in paths.items():
        path = resolve(path)
        if path and os.path.exists(path):
            try:
                _, _, colors, _, _, _, _, _ = collect_svg(path)
                out |= colors
            except Exception:
                pass
    return out


# ---------- pure-stdlib PNG ----------

def png_header(path):
    """Return dict(width,height,bit_depth,color_type,interlace) or None."""
    try:
        with open(path, "rb") as f:
            data = f.read(64)
    except OSError:
        return None
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if len(data) < 33 or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    bitd, ct, _, _, interlace = struct.unpack(">BBBBB", data[24:29])
    return {"width": w, "height": h, "bit_depth": bitd, "color_type": ct, "interlace": interlace}


def png_decode(path):
    """Return (w, h, rows of (r,g,b)) for 8-bit non-interlaced PNG.
    Supports colour types 0 (gray), 2 (RGB), 3 (palette), 4 (gray+a), 6 (RGBA).
    Returns None for unsupported bit depths / interlacing / corrupt files."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, w, h, bitd, ct, interlace, idat, plte = 8, 0, 0, 0, 0, 0, b"", b""
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + ln]
        if typ == b"IHDR":
            w, h = struct.unpack(">II", chunk[:8])
            bitd, ct, _, _, interlace = struct.unpack(">BBBBB", chunk[8:13])
        elif typ == b"PLTE":
            plte = chunk
        elif typ == b"IDAT":
            idat += chunk
        elif typ == b"IEND":
            break
        pos += 12 + ln
    if bitd != 8 or interlace != 0 or ct not in (0, 2, 3, 4, 6):
        return None
    if ct == 3 and not plte:
        return None
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    try:
        raw = zlib.decompress(idat)
    except zlib.error:
        return None
    stride = w * channels
    if len(raw) < h * (stride + 1):
        return None
    out, prev, i = [], None, 0
    for _ in range(h):
        ft = raw[i]
        i += 1
        line = bytearray(raw[i:i + stride])
        i += stride
        bpp = channels
        if ft == 1:
            for j in range(bpp, stride):
                line[j] = (line[j] + line[j - bpp]) & 0xFF
        elif ft == 2 and prev is not None:
            for j in range(stride):
                line[j] = (line[j] + prev[j]) & 0xFF
        elif ft == 3 and prev is not None:
            for j in range(stride):
                a = line[j - bpp] if j >= bpp else 0
                line[j] = (line[j] + ((a + prev[j]) >> 1)) & 0xFF
        elif ft == 4 and prev is not None:
            for j in range(stride):
                a = line[j - bpp] if j >= bpp else 0
                b = prev[j]
                c = prev[j - bpp] if j >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[j] = (line[j] + pr) & 0xFF
        out.append(line)
        prev = line
    rows = []
    for line in out:
        row = []
        if ct == 3:
            for j in range(0, stride):
                idx = line[j] * 3
                if idx + 2 < len(plte):
                    row.append((plte[idx], plte[idx + 1], plte[idx + 2]))
                else:
                    row.append((255, 255, 255))
        else:
            for j in range(0, stride, channels):
                if ct == 0:
                    row.append((line[j], line[j], line[j]))
                elif ct == 4:
                    g, a = line[j], line[j + 1]
                    row.append((g, g, g) if a >= 128 else (255, 255, 255))
                elif ct == 2:
                    row.append((line[j], line[j + 1], line[j + 2]))
                else:
                    r, g, b, a = line[j], line[j + 1], line[j + 2], line[j + 3]
                    row.append((r, g, b) if a >= 128 else (255, 255, 255))
        rows.append(row)
    return w, h, rows


def pixel_palette_match(w, h, rows, allowed, step=4, tol=70):
    targets = [hex_rgb(c) for c in allowed if c and re.fullmatch(r"#[0-9a-f]{6}", c)]
    targets += [(255, 255, 255), (0, 0, 0)]
    total = good = 0
    for y in range(0, h, step):
        row = rows[y]
        for x in range(0, w, step):
            r, g, b = row[x]
            best = min((abs(r - tr) + abs(g - tg) + abs(b - tb)) for tr, tg, tb in targets)
            total += 1
            if best <= tol * 3:
                good += 1
    return (good / total if total else 0.0), total


def aspect_ok(orientation, w, h, tol=0.12):
    if not orientation:
        return True
    ratio = w / h if h else 0
    if orientation.lower().startswith("horiz"):
        return ratio >= 1.0 - tol
    if orientation.lower().startswith("vert"):
        return ratio <= 1.0 + tol
    return True


# ---------- terms.csv ----------

def terms_requirements(terms_path):
    """Return (required_terms, mapping_new_terms). Tolerant to schema."""
    t_req, t_map = [], []
    if not terms_path or not os.path.exists(terms_path):
        return t_req, t_map
    try:
        with open(terms_path, newline="", encoding="utf-8-sig") as f:
            rows = [[c.strip() for c in r] for r in csv.reader(f)]
    except Exception:
        return t_req, t_map
    rows = [r for r in rows if any(r)]
    if not rows:
        return t_req, t_map
    header = [c.lower() for c in rows[0]]
    is_map = any(any(w in c for w in ("old", "原", "非规范", "from", "别名")) for c in header) and \
             any(any(w in c for w in ("new", "规范", "to", "canonical", "preferred")) for c in header)
    if is_map:
        idx_new = next(i for i, c in enumerate(header) if any(w in c for w in ("new", "规范", "to", "canonical", "preferred")))
        for r in rows[1:]:
            if len(r) > idx_new and r[idx_new]:
                t_map.append(r[idx_new])
        return [], t_map
    # skip obvious header row
    body = rows[1:] if any(any(w in c for w in ("term", "术语", "词条", "name")) for c in header) else rows
    for r in body:
        if r and r[0] and len(r[0]) <= 60:
            t_req.append(r[0])
    return t_req, t_map


META_KEYS = {"source_file", "source_file_abs", "file", "path", "src", "note", "schema",
             "case_id", "reuse_rules", "description", "position", "render", "count",
             "figure_id", "generated_by", "reference_in_input", "source_assets_map",
             "unassigned_assets", "diagnostics", "asset_id", "asset", "usage", "figures"}


def expected_assets_by_figure(data):
    """figure_id -> [asset_id] extracted tolerantly from any assets_map shape."""
    out = {}

    def add(fid, aid):
        if isinstance(fid, str) and isinstance(aid, str) and fid and aid:
            out.setdefault(fid, set()).add(aid)

    def walk(obj, aid=None):
        if isinstance(obj, dict):
            cur = aid
            for k in ("asset_id", "asset", "icon"):
                if isinstance(obj.get(k), str):
                    cur = obj[k]
            usage = obj.get("usage")
            if isinstance(usage, dict):
                usage = [usage]
            if isinstance(usage, list):
                for u in usage:
                    if isinstance(u, dict):
                        add(u.get("figure_id") or u.get("figure"), cur)
            for k in ("figure_id", "figure"):
                if isinstance(obj.get(k), str):
                    add(obj[k], cur)
            figs = obj.get("figures")
            if isinstance(figs, list):
                for f in figs:
                    if isinstance(f, str):
                        add(f, cur)
                    elif isinstance(f, dict):
                        add(f.get("figure_id") or f.get("figure"), cur)
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    walk(v, cur)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, aid)

    walk(data)
    return {k: sorted(v) for k, v in out.items()}


def asset_ids_from_map(data):
    ids = set()
    if isinstance(data, dict):
        if isinstance(data.get("asset_id"), str):
            ids.add(data["asset_id"])
        if isinstance(data.get("asset"), str):
            ids.add(data["asset"])
        for k, v in data.items():
            if isinstance(v, str) and v.lower().endswith(".svg"):
                if k not in META_KEYS:
                    ids.add(k)
                ids.add(os.path.splitext(os.path.basename(v))[0])
            elif isinstance(v, (dict, list)):
                ids |= asset_ids_from_map(v)
    elif isinstance(data, list):
        for v in data:
            ids |= asset_ids_from_map(v)
    return {i for i in ids if i and i not in META_KEYS}


# ---------- main ----------

def main():
    args = sys.argv[1:]
    terms_path = ""
    assets_map_path = ""
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--terms" and i + 1 < len(args):
            terms_path = args[i + 1]; i += 2
        elif args[i] == "--assets-map" and i + 1 < len(args):
            assets_map_path = args[i + 1]; i += 2
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 3:
        print("usage: verify_figures.py <inventory.json> <style_config.json> <output_dir> "
              "[--terms FILE] [--assets-map FILE] [output_contract.json]")
        sys.exit(2)
    inv_path, cfg_path, outdir = positional[:3]

    with open(inv_path, encoding="utf-8-sig") as f:
        inv = json.load(f)
    with open(cfg_path, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    assets_map_data = {}
    assets_map_dir = os.path.dirname(os.path.abspath(assets_map_path)) if assets_map_path else ""
    if assets_map_path and os.path.exists(assets_map_path):
        try:
            with open(assets_map_path, encoding="utf-8-sig") as f:
                assets_map_data = json.load(f)
        except Exception:
            assets_map_data = {}

    allowed = palette_set(cfg)
    family_list = [x.strip().lower() for x in
                   (cfg.get("typography", {}).get("family") or "Arial, Helvetica, sans-serif").split(",")]
    results = []
    series_colors = set()
    series_allowed = set(allowed)
    series_asset_colors = set()
    all_texts = []
    all_asset_marks = []
    series_fonts_first = set()
    series_sws = set()
    series_rxs = set()
    series_flat = {"filters": 0, "url_refs": 0}
    map_expected = expected_assets_by_figure(assets_map_data) if assets_map_data else {}
    fig_paths = {}

    for fig in inv.get("figures", []):
        fid = fig.get("id", "?")
        r = {"figure": fid, "checks": {}}
        fig_asset_colors = asset_file_colors(fig, assets_map_data, assets_map_dir)
        allowed_fig = allowed | fig_asset_colors
        series_allowed |= allowed_fig
        series_asset_colors |= fig_asset_colors
        svg = fig.get("svg") or f"figures/{fid}.svg"
        png = fig.get("png") or f"figures/{fid}.png"
        svg_path = os.path.join(outdir, svg)
        png_path = os.path.join(outdir, png)
        fig_paths[fid] = svg_path

        if os.path.exists(svg_path):
            try:
                counts, texts, colors, fonts, marks, sws, rxs, flat = collect_svg(svg_path)
            except ET.ParseError as e:
                r["checks"]["c1_c2_c3_c4"] = {"pass": False, "detail": f"SVG parse error: {e}"}
                results.append(r)
                continue
            series_colors |= colors
            all_texts.extend(texts)
            all_asset_marks.extend(marks)
            series_fonts_first |= {f.split(",")[0].strip().lower() for f in fonts}
            series_sws |= sws
            series_rxs |= rxs
            series_flat["filters"] += flat["filters"]
            series_flat["url_refs"] += flat["url_refs"]

            exp_objs = fig.get("objects", {})
            if exp_objs:
                obj_ok, obj_detail = True, []
                for k, v in exp_objs.items():
                    got = counts.get(k, 0)
                    if got != v:
                        obj_ok = False
                        obj_detail.append(f"{k}: expected {v}, got {got}")
                r["checks"]["c1_node_counts"] = {"pass": obj_ok,
                                                 "detail": "; ".join(obj_detail) or "all object counts match"}

            if "labels" in fig:
                missing = [l for l in fig.get("labels", []) if not any(l in t for t in texts)]
                extra = [t for t in texts if not any(l in t for l in fig.get("labels", []))]
                r["checks"]["c2_labels"] = {"pass": not missing,
                                            "detail": {"missing": missing, "unexpected_extra": extra[:10]}}

            bad = sorted(c for c in colors if c and not c.startswith("url(") and c not in allowed_fig)
            r["checks"]["c3_palette"] = {"pass": not bad,
                                         "detail": f"colors outside palette: {bad[:10]}" if bad else "all SVG colors in palette"}

            used_firsts = {f.split(",")[0].strip().lower() for f in fonts}
            bad_fonts = sorted(used_firsts - set(family_list))
            r["checks"]["c4_fonts"] = {"pass": not bad_fonts,
                                       "detail": f"fonts: {sorted(used_firsts)} vs allowed {family_list}" if bad_fonts else "all font families in style config"}

            exp_assets = list(fig.get("assets_expected") or []) + list(map_expected.get(fid, []))
            exp_assets = sorted(set(exp_assets))
            if exp_assets:
                miss_a = [a for a in exp_assets if a not in marks and a not in svg]
                r["checks"]["c11_assets"] = {"pass": not miss_a,
                                             "detail": f"missing assets: {miss_a}" if miss_a else f"assets present: {exp_assets}"}
        else:
            r["checks"]["c1_c2_c3_c4"] = {"pass": False, "detail": f"SVG missing: {svg_path}"}

        if os.path.exists(png_path):
            hdr = png_header(png_path)
            if hdr is None:
                r["checks"]["c6_png"] = {"pass": False, "detail": f"not a readable PNG: {png_path}"}
            else:
                r["checks"]["c6_png"] = {"pass": aspect_ok(fig.get("orientation"), hdr["width"], hdr["height"]),
                                         "detail": f"PNG {hdr['width']}x{hdr['height']} bit_depth={hdr['bit_depth']} color_type={hdr['color_type']}"}
                decoded = png_decode(png_path)
                if decoded is None:
                    r["checks"]["c9_png_palette"] = {"pass": None,
                                                      "detail": "SKIPPED: PNG format not decodable by stdlib checker (bit depth / interlace); verify by vision"}
                else:
                    w, h, rows = decoded
                    ratio, total = pixel_palette_match(w, h, rows, allowed_fig)
                    pct = float(fig.get("palette_pct", 0.95))
                    tol = float(fig.get("palette_tol", 70))
                    r["checks"]["c9_png_palette"] = {
                        "pass": ratio >= pct,
                        "detail": f"{ratio:.3f} of {total} sampled pixels within tol of palette (threshold {pct})",
                    }
        else:
            r["checks"]["c6_png"] = {"pass": None, "detail": f"PNG not provided at {png_path} (check output_contract)"}
        results.append(r)

    series_checks = {}
    extra = sorted(series_colors - series_allowed)
    series_checks["c8_series_colors"] = {
        "pass": not extra,
        "detail": f"union of series SVG colors outside palette: {extra[:10]}" if extra else "all series SVG colors in palette",
    }

    # C10 terms coverage
    terms_required, terms_mapped_new = [], []
    if inv.get("terms_required"):
        terms_required = list(inv["terms_required"])
    elif terms_path:
        terms_required, terms_mapped_new = terms_requirements(terms_path)
    required = list(terms_required) + list(terms_mapped_new)
    if required or inv.get("terms_required") is not None or terms_path:
        joined = "\n".join(all_texts)
        miss_t = [t for t in required if t not in joined]
        series_checks["c10_terms"] = {
            "pass": (not miss_t) if required else None,
            "detail": (f"missing terms: {miss_t[:15]} (of {len(required)})" if miss_t else
                       (f"all {len(required)} terms present" if required else "no terms provided; skipped")),
        }

    # C11 assets presence across series
    asset_ids = asset_ids_from_map(assets_map_data) if assets_map_data else set()
    if asset_ids:
        joined_svg_name = " ".join(all_asset_marks)
        miss_a = []
        for aid in sorted(asset_ids):
            if aid not in all_asset_marks and aid not in joined_svg_name:
                miss_a.append(aid)
        series_checks["c11_assets_present"] = {
            "pass": not miss_a,
            "detail": f"assets not embedded anywhere: {miss_a}" if miss_a else f"all {len(asset_ids)} asset ids embedded",
        }

    # C12 strict style.json conformance (only constraints derived from style.json itself)
    strict_pal = cfg.get("style_strict_palette")
    strict_font = cfg.get("style_strict_font")
    strict_sw = cfg.get("style_strict_stroke_width")
    strict_rx = cfg.get("style_strict_rx")
    if any(v is not None for v in (strict_pal, strict_font, strict_sw, strict_rx)):
        problems = []
        # v3.4: object-specific overrides translated into scoped custom_rules are legit
        override_sw, override_rx, override_fonts = set(), set(), set()
        for rule in (cfg.get("custom_rules") if isinstance(cfg.get("custom_rules"), list) else []):
            if not isinstance(rule, dict):
                continue
            sp = str(rule.get("source_path") or "").lower()
            if not any(t in sp for t in ("object_specific", "objectspecific", "override", "specific",
                                         "per_object", "对象专属", "特定", "个别")):
                continue
            for field in ("attrs", "text"):
                d = rule.get(field) if isinstance(rule.get(field), dict) else {}
                for k, v in d.items():
                    nk = str(k).lower().replace("_", "-")
                    if nk in ("stroke-width", "rx", "ry"):
                        try:
                            fv = float(str(v).replace("px", "").strip())
                        except (TypeError, ValueError):
                            continue
                        if nk == "stroke-width":
                            override_sw.add(fv)
                        else:
                            override_rx.add(fv)
                    if nk == "font-family" and isinstance(v, str):
                        override_fonts.add(v.split(",")[0].strip().lower())
        if strict_pal:
            allowed_strict = {norm_color(x) for x in strict_pal} | {"#ffffff", "#000000"} | series_asset_colors
            walk_hex(cfg.get("asset_registry", {}), allowed_strict)
            stray = sorted(c for c in series_colors - allowed_strict if c)
            if stray:
                problems.append(f"colors outside style.json palette: {stray[:10]}")
        if strict_font:
            want_font = str(strict_font).split(",")[0].strip().lower()
            bad_f = sorted(f for f in series_fonts_first if f != want_font and f not in override_fonts)
            if bad_f:
                problems.append(f"fonts not matching style.json font {want_font}: {bad_f}")
        if strict_sw is not None:
            try:
                want_w = float(strict_sw)
            except (TypeError, ValueError):
                want_w = None
            if want_w is not None:
                bad_w = []
                for s in series_sws:
                    try:
                        fv = float(s)
                        if abs(fv - want_w) > 1e-6 and not any(abs(fv - o) <= 1e-6 for o in override_sw):
                            bad_w.append(s)
                    except (TypeError, ValueError):
                        bad_w.append(s)
                if bad_w:
                    problems.append(f"stroke widths != {want_w:g}: {sorted(bad_w)}")
        if strict_rx is not None:
            try:
                want_r = float(strict_rx)
            except (TypeError, ValueError):
                want_r = None
            if want_r is not None:
                bad_r = []
                for s in series_rxs:
                    try:
                        fv = float(s)
                        if abs(fv - want_r) > 1e-6 and not any(abs(fv - o) <= 1e-6 for o in override_rx):
                            bad_r.append(s)
                    except (TypeError, ValueError):
                        bad_r.append(s)
                if bad_r:
                    problems.append(f"rect rx != {want_r:g}: {sorted(bad_r)}")
        rules_cfg = cfg.get("object_rules", {}) if isinstance(cfg.get("object_rules"), dict) else {}
        flat_required = any(isinstance(rules_cfg.get(c), dict) and
                            (rules_cfg[c].get("shadow") is False or rules_cfg[c].get("gradient") is False)
                            for c in ("box", "circle", "icon", "arrow"))
        if flat_required and (series_flat["filters"] or series_flat["url_refs"]):
            problems.append(f"flat-vector violation: filters={series_flat['filters']} url_fills={series_flat['url_refs']}")
        series_checks["c12_style_conformance"] = {
            "pass": not problems,
            "detail": "; ".join(problems) if problems else "output conforms to style.json strict constraints (palette/font/stroke/rx/flat)",
        }
    else:
        series_checks["c12_style_conformance"] = {"pass": None, "detail": "no style.json strict constraints; skipped"}

    # C13 declarative custom_rules must actually take effect (see rule_engine.py)
    rules_cfg = cfg.get("custom_rules") if isinstance(cfg.get("custom_rules"), list) else []
    if rules_cfg:
        rule_problems, active = [], 0
        for rule in rules_cfg:
            if not isinstance(rule, dict):
                rule_problems.append("invalid custom_rules entry (not an object)")
                continue
            if not rule_enabled(rule):
                continue
            active += 1
            rid = str(rule.get("id") or rule.get("source_path") or f"rule#{active}")
            scope = rule_scope_figures(rule)
            target_fids = scope if scope else sorted(fig_paths)
            matched_any = False
            local_probs = []
            for fid in target_fids:
                p = fig_paths.get(fid)
                if not p or not os.path.exists(p):
                    local_probs.append(f"{fid}: svg missing")
                    continue
                try:
                    root = ET.parse(p).getroot()
                except ET.ParseError as e:
                    local_probs.append(f"{fid}: parse error {e}")
                    continue
                pr = check_rule_on_root(root, rule)
                if pr == ["selector matched nothing"]:
                    if scope:
                        local_probs.append(f"{fid}: selector matched nothing")
                else:
                    matched_any = True
                    for x in pr:
                        local_probs.append(f"{fid}: {x}")
            if not matched_any and not any("svg missing" in x for x in local_probs):
                if not scope:
                    local_probs.append("selector matched nothing in any figure")
            for x in local_probs:
                rule_problems.append(f"{rid}: {x}")
        if active:
            series_checks["c13_custom_rules"] = {
                "pass": not rule_problems,
                "detail": ("; ".join(rule_problems[:12]) if rule_problems else
                           f"all {active} custom_rules took effect"),
            }
        else:
            series_checks["c13_custom_rules"] = {"pass": None, "detail": "no enabled custom_rules; skipped"}
    else:
        series_checks["c13_custom_rules"] = {"pass": None, "detail": "no custom_rules defined; skipped"}

    # C14 UNMAPPED style.json fields must be explicitly resolved
    resolution = cfg.get("unmapped_resolution") if isinstance(cfg.get("unmapped_resolution"), list) else []
    if resolution:
        unresolved = []
        for item in resolution:
            if not isinstance(item, dict):
                unresolved.append(str(item)[:40])
                continue
            path = str(item.get("path") or "?")
            h = str(item.get("handling") or "").strip()
            if not h or h.lower() in ("todo", "unresolved", "pending", "needs_redraw"):
                unresolved.append(path + (" (needs_redraw)" if h.lower() == "needs_redraw" else ""))
                continue
            if h.lower() in ("mapped_manual", "custom_rule"):
                if not (str(item.get("mapped_to") or "").strip() or str(item.get("rule_id") or "").strip()):
                    unresolved.append(path + " (handling requires mapped_to or rule_id)")
        series_checks["c14_unmapped_resolution"] = {
            "pass": not unresolved,
            "detail": (f"unresolved UNMAPPED style.json fields: {unresolved[:12]}" if unresolved else
                       f"all {len(resolution)} unmapped style.json fields resolved"),
        }
    elif cfg.get("style_json_present"):
        series_checks["c14_unmapped_resolution"] = {"pass": True, "detail": "no unmapped style.json fields"}
    else:
        series_checks["c14_unmapped_resolution"] = {"pass": None, "detail": "no style.json provided; skipped"}

    results.insert(0, {"figure": "__series__", "checks": series_checks})

    all_pass = all(ch.get("pass") is not False for r in results for ch in r["checks"].values())
    report = {"all_pass": all_pass, "figures": results}
    out = os.path.join(outdir, "checks.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"wrote {out}")
    for r in results:
        for k, ch in r["checks"].items():
            mark = "PASS" if ch.get("pass") is True else ("SKIP" if ch.get("pass") is None else "FAIL")
            print(f"[{mark}] {r['figure']}.{k}: {ch.get('detail')}")
    print("ALL PASS" if all_pass else "SOME CHECKS FAILED")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
