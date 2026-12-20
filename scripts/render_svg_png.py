#!/usr/bin/env python3
"""render_svg_png.py <input.svg> <output.png> [--width W] [--height H]
                    [--backend auto|matplotlib|pil|stdlib|browser|cairosvg|rsvg|inkscape|resvg|magick]
                    [--report PATH] [--no-cjk-font] [--no-external]

v3.2 self-contained SVG -> PNG renderer used when the container has no known
converter/browser. Parses the SVG subset produced by restyle_series_svg.py and
the provided assets:

  shapes : rect (incl. rounded), circle, ellipse, line, polyline, polygon,
           path (M/L/H/V/C/S/Q/T/A/Z, arcs and curves flattened to polylines)
  text   : x/y, font-size, font-family, font-weight, text-anchor, fill
           (CJK-aware font lookup; graceful warning if no CJK font exists)
  groups : translate/scale/rotate/matrix transforms, inherited fill/stroke
  images : embedded data: URI raster assets (e.g. provided PNG assets)

Backends:
  cairosvg -> external CLI (rsvg-convert/inkscape/resvg/magick) -> headless
  browser -> built-in matplotlib (Agg) -> built-in Pillow (supersampled)
  -> built-in pure-stdlib rasterizer (zero third-party dependencies).
`--backend auto` tries them in that order (env SVG2PNG_BACKEND overrides,
SVG2PNG_NO_EXTERNAL / --no-external skips external tools & browser).
The stdlib backend draws shapes/strokes exactly with a bundled ASCII bitmap
font and placeholder boxes for non-ASCII glyphs (reported as warnings).
Prints the backend used and any warnings; optional --report writes a JSON
record for diagnostics.

Stdlib + optional matplotlib/PIL only.
"""
import base64
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib

from ascii_font_data import ASCII_FONT, ASCII_FONT_METRICS

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
RGB_RE = re.compile(r"^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+))?\s*\)$")
NAMED = {"black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0), "blue": (0, 0, 255),
         "green": (0, 128, 0), "gray": (128, 128, 128), "grey": (128, 128, 128),
         "orange": (255, 165, 0), "purple": (128, 0, 128), "yellow": (255, 255, 0),
         "navy": (0, 0, 128), "teal": (0, 128, 128)}
NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
LAST_STDLIB_INFO = {}


# ---------------- colour ----------------

def parse_color(v, gradients=None):
    """Return (r,g,b,a) floats 0..1 or None for none/unresolvable."""
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("", "none", "transparent"):
        return None
    if s.startswith("url("):
        m = re.search(r"#([^)]+)\)", s)
        if m and gradients and m.group(1) in gradients:
            return parse_color(gradients[m.group(1)])
        return None
    if s in NAMED:
        r, g, b = NAMED[s]
        return (r / 255.0, g / 255.0, b / 255.0, 1.0)
    m = HEX_RE.match(s)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        a = 1.0
        if len(h) == 8:
            a = int(h[6:8], 16) / 255.0
            h = h[:6]
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, a)
    m = RGB_RE.match(s)
    if m:
        r, g, b = (int(m.group(i)) for i in (1, 2, 3))
        a = float(m.group(4)) if m.group(4) is not None else 1.0
        return (min(255, r) / 255.0, min(255, g) / 255.0, min(255, b) / 255.0, a)
    return None


# ---------------- transforms ----------------

IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)  # a,b,c,d,e,f


def mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def mat_apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def mat_scale(m):
    a, b, c, d, _, _ = m
    return math.sqrt(abs(a * d - b * c)) or 1.0


def parse_transform(s):
    m = IDENT
    if not s:
        return m
    for name, args in re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", s):
        nums = [float(x) for x in re.findall(NUM_RE, args)]
        name = name.lower()
        if name == "translate":
            tx = nums[0] if nums else 0.0
            ty = nums[1] if len(nums) > 1 else 0.0
            t = (1, 0, 0, 1, tx, ty)
        elif name == "scale":
            sx = nums[0] if nums else 1.0
            sy = nums[1] if len(nums) > 1 else sx
            t = (sx, 0, 0, sy, 0, 0)
        elif name == "rotate" and nums:
            ang = math.radians(nums[0])
            ca, sa = math.cos(ang), math.sin(ang)
            t = (ca, sa, -sa, ca, 0, 0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                t = mat_mul((1, 0, 0, 1, cx, cy), mat_mul(t, (1, 0, 0, 1, -cx, -cy)))
        elif name == "matrix" and len(nums) >= 6:
            t = tuple(nums[:6])
        elif name in ("skewx", "skewy") and nums:
            th = math.tan(math.radians(nums[0]))
            t = (1, 0, th, 1, 0, 0) if name == "skewx" else (1, th, 0, 1, 0, 0)
        else:
            continue
        m = mat_mul(m, t)
    return m


# ---------------- path parsing ----------------

def tokenize_path(d):
    toks = []
    i, n = 0, len(d)
    while i < n:
        c = d[i]
        if c.isalpha():
            toks.append(c)
            i += 1
        elif c in " \t\r\n,":
            i += 1
        else:
            m = NUM_RE.match(d, i)
            if not m:
                i += 1
                continue
            toks.append(float(m.group(0)))
            i = m.end()
    return toks


def arc_points(p0, rx, ry, phi_deg, large_arc, sweep, p1):
    if rx == 0 or ry == 0:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg % 360)
    dx, dy = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1p = math.cos(phi) * dx + math.sin(phi) * dy
    y1p = -math.sin(phi) * dx + math.cos(phi) * dy
    lam = x1p * x1p / (rx * rx) + y1p * y1p / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(large_arc) == bool(sweep):
        co = -co
    cxp = co * (rx * y1p / ry)
    cyp = co * (-ry * x1p / rx)
    cx = math.cos(phi) * cxp - math.sin(phi) * cyp + (p0[0] + p1[0]) / 2.0
    cy = math.sin(phi) * cxp + math.cos(phi) * cyp + (p0[1] + p1[1]) / 2.0

    def angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        ln = math.hypot(ux, uy) * math.hypot(vx, vy)
        ang = math.acos(max(-1.0, min(1.0, dot / ln))) if ln else 0.0
        if ux * vy - uy * vx < 0:
            ang = -ang
        return ang

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = angle(1, 0, ux, uy)
    dtheta = angle(ux, uy, vx, vy)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi
    steps = max(8, int(abs(dtheta) / (math.pi / 24)) + 1)
    pts = []
    for k in range(1, steps + 1):
        th = theta1 + dtheta * k / steps
        x, y = rx * math.cos(th), ry * math.sin(th)
        pts.append((cx + math.cos(phi) * x - math.sin(phi) * y,
                    cy + math.sin(phi) * x + math.cos(phi) * y))
    return pts


def parse_path(d):
    """Return list of subpaths {"pts": [(x,y)...], "closed": bool}."""
    toks = tokenize_path(d or "")
    i, n = 0, len(toks)
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    prev_ctrl = None
    prev_cmd = None
    subpaths = []
    cur_pts = []

    def flush(closed):
        nonlocal cur_pts
        if len(cur_pts) >= 2:
            subpaths.append({"pts": cur_pts[:], "closed": closed})
        cur_pts = []

    def num():
        nonlocal i
        v = toks[i]
        i += 1
        return v

    cmd = None
    while i < n:
        if isinstance(toks[i], str):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                if cur_pts:
                    flush(True)
                    cur = start
                prev_cmd = cmd
                prev_ctrl = None
                continue
        if cmd is None:
            break
        rel = cmd.islower()
        C = cmd.upper()
        if C == "M":
            x, y = num(), num()
            if rel:
                x += cur[0]; y += cur[1]
            flush(False)
            cur = (x, y); start = cur; cur_pts = [cur]
            cmd = "l" if rel else "L"
            prev_ctrl = None
        elif C == "L":
            x, y = num(), num()
            if rel:
                x += cur[0]; y += cur[1]
            cur = (x, y); cur_pts.append(cur); prev_ctrl = None
        elif C == "H":
            x = num()
            if rel:
                x += cur[0]
            cur = (x, cur[1]); cur_pts.append(cur); prev_ctrl = None
        elif C == "V":
            y = num()
            if rel:
                y += cur[1]
            cur = (cur[0], y); cur_pts.append(cur); prev_ctrl = None
        elif C in ("C", "S"):
            if C == "C":
                x1, y1, x2, y2, x, y = num(), num(), num(), num(), num(), num()
                if rel:
                    x1 += cur[0]; y1 += cur[1]; x2 += cur[0]; y2 += cur[1]; x += cur[0]; y += cur[1]
            else:
                x2, y2, x, y = num(), num(), num(), num()
                if rel:
                    x2 += cur[0]; y2 += cur[1]; x += cur[0]; y += cur[1]
                if prev_cmd in ("C", "c", "S", "s") and prev_ctrl:
                    x1, y1 = 2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1]
                else:
                    x1, y1 = cur
            p0 = cur
            for k in range(1, 17):
                t = k / 16.0; mt = 1 - t
                cur_pts.append((mt ** 3 * p0[0] + 3 * mt * mt * t * x1 + 3 * mt * t * t * x2 + t ** 3 * x,
                                mt ** 3 * p0[1] + 3 * mt * mt * t * y1 + 3 * mt * t * t * y2 + t ** 3 * y))
            cur = (x, y); prev_ctrl = (x2, y2)
        elif C in ("Q", "T"):
            if C == "Q":
                x1, y1, x, y = num(), num(), num(), num()
                if rel:
                    x1 += cur[0]; y1 += cur[1]; x += cur[0]; y += cur[1]
            else:
                x, y = num(), num()
                if rel:
                    x += cur[0]; y += cur[1]
                if prev_cmd in ("Q", "q", "T", "t") and prev_ctrl:
                    x1, y1 = 2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1]
                else:
                    x1, y1 = cur
            p0 = cur
            for k in range(1, 13):
                t = k / 12.0; mt = 1 - t
                cur_pts.append((mt * mt * p0[0] + 2 * mt * t * x1 + t * t * x,
                                mt * mt * p0[1] + 2 * mt * t * y1 + t * t * y))
            cur = (x, y); prev_ctrl = (x1, y1)
        elif C == "A":
            rx, ry, rot, laf, sf, x, y = num(), num(), num(), num(), num(), num(), num()
            if rel:
                x += cur[0]; y += cur[1]
            cur_pts.extend(arc_points(cur, rx, ry, rot, int(laf) != 0, int(sf) != 0, (x, y)))
            cur = (x, y); prev_ctrl = None
        else:
            i += 1
            continue
        prev_cmd = cmd
    flush(False)
    return subpaths


# ---------------- SVG parsing ----------------

def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def sample_ellipse(cx, cy, rx, ry, n=64):
    return [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n)]


def rounded_rect_points(x, y, w, h, rx, ry=None):
    if rx <= 0 and (ry is None or ry <= 0):
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    if ry is None:
        ry = rx
    rx = min(rx, w / 2.0)
    ry = min(ry, h / 2.0)
    pts = []
    corners = [((x + w - rx, y + ry), -math.pi / 2, 0),
               ((x + w - rx, y + h - ry), 0, math.pi / 2),
               ((x + rx, y + h - ry), math.pi / 2, math.pi),
               ((x + rx, y + ry), math.pi, 3 * math.pi / 2)]
    for (cx, cy), a0, a1 in corners:
        for k in range(9):
            a = a0 + (a1 - a0) * k / 8.0
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return pts


def collect_gradients(root):
    grads = {}
    for el in root.iter():
        tag = local(el.tag)
        if tag in ("linearGradient", "radialGradient"):
            gid = el.get("id")
            col = None
            for s in el.iter():
                if local(s.tag) == "stop":
                    col = s.get("stop-color") or s.get("style", "").split("stop-color:")[-1].split(";")[0] if s.get("stop-color") or "stop-color:" in (s.get("style") or "") else None
                    if col:
                        break
            if gid and col:
                grads[gid] = col.strip()
    return grads


def parse_svg(path):
    tree = ET.parse(path)
    root = tree.getroot()
    vb = root.get("viewBox")
    if vb:
        parts = [float(p) for p in re.split(r"[ ,]+", vb.strip())]
        if len(parts) != 4:
            parts = [0.0, 0.0, 300.0, 150.0]
    else:
        def num(v, d):
            m = re.match(r"[\d.]+", str(v or ""))
            return float(m.group(0)) if m else d
        parts = [0.0, 0.0, num(root.get("width"), 300.0), num(root.get("height"), 150.0)]
    viewbox = parts
    grads = collect_gradients(root)
    primitives = []
    warnings = []
    text_fonts = set()

    def parse_style_attr(s):
        out = {}
        for decl in (s or "").split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                out[k.strip().lower()] = v.strip()
        return out

    def resolve_stroke_width(st, m):
        try:
            sw = float(str(st.get("stroke-width", "1")).replace("px", "").strip())
        except ValueError:
            sw = 1.0
        return sw * mat_scale(m)

    def walk(el, state, m):
        tag = local(el.tag)
        if tag in ("defs", "filter", "linearGradient", "radialGradient", "clipPath",
                   "mask", "pattern", "symbol", "marker", "title", "desc", "metadata"):
            return
        if str(el.get("display") or "").strip().lower() == "none":
            return
        if re.search(r"display\s*:\s*none", el.get("style") or "", re.I):
            return
        m2 = mat_mul(m, parse_transform(el.get("transform")))
        st = dict(state)
        for attr in ("fill", "stroke", "stroke-width", "font-family", "font-size",
                     "font-weight", "text-anchor", "opacity", "fill-opacity", "stroke-opacity"):
            v = el.get(attr)
            if v is not None and v != "inherit":
                st[attr] = v
        for k, v in parse_style_attr(el.get("style")).items():
            if k in ("fill", "stroke", "stroke-width", "font-family", "font-size",
                     "font-weight", "text-anchor", "opacity", "fill-opacity", "stroke-opacity"):
                st[k] = v

        if tag in ("svg", "g", "a"):
            for c in list(el):
                walk(c, st, m2)
            return

        fill = parse_color(st.get("fill", "#000000"), grads)
        stroke = parse_color(st.get("stroke", "none"), grads)
        lw = resolve_stroke_width(st, m2)
        # opacity multiplies alpha
        try:
            op = float(st.get("opacity", "1"))
        except ValueError:
            op = 1.0
        if op < 1.0:
            if fill:
                fill = (fill[0], fill[1], fill[2], fill[3] * op)
            if stroke:
                stroke = (stroke[0], stroke[1], stroke[2], stroke[3] * op)

        def add_poly(pts, closed, fill_c, stroke_c):
            if not pts:
                return
            if len(pts) < 2:
                return
            primitives.append({"kind": "polygon" if closed else "polyline", "pts": pts,
                               "fill": fill_c if closed else None,
                               "stroke": stroke_c, "lw": lw})

        def tf(pts):
            return [mat_apply(m2, x, y) for x, y in pts]

        if tag == "rect":
            try:
                x = float(el.get("x", 0) or 0); y = float(el.get("y", 0) or 0)
                w = float(el.get("width", 0) or 0); h = float(el.get("height", 0) or 0)
                rx = float(el.get("rx", 0) or 0); ry = float(el.get("ry", rx) or rx)
            except ValueError:
                return
            if w <= 0 or h <= 0:
                return
            pts = rounded_rect_points(x, y, w, h, rx, ry)
            add_poly(tf(pts), True, fill, stroke)
        elif tag == "circle":
            try:
                cx = float(el.get("cx", 0) or 0); cy = float(el.get("cy", 0) or 0); r = float(el.get("r", 0) or 0)
            except ValueError:
                return
            if r > 0:
                add_poly(tf(sample_ellipse(cx, cy, r, r, 72)), True, fill, stroke)
        elif tag == "ellipse":
            try:
                cx = float(el.get("cx", 0) or 0); cy = float(el.get("cy", 0) or 0)
                rx = float(el.get("rx", 0) or 0); ry = float(el.get("ry", 0) or 0)
            except ValueError:
                return
            if rx > 0 and ry > 0:
                add_poly(tf(sample_ellipse(cx, cy, rx, ry, 72)), True, fill, stroke)
        elif tag == "line":
            try:
                pts = [(float(el.get("x1", 0) or 0), float(el.get("y1", 0) or 0)),
                       (float(el.get("x2", 0) or 0), float(el.get("y2", 0) or 0))]
            except ValueError:
                return
            primitives.append({"kind": "polyline", "pts": tf(pts), "fill": None, "stroke": stroke or fill, "lw": lw})
        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(NUM_RE, el.get("points", "") or "")]
            pts = list(zip(nums[0::2], nums[1::2]))
            if pts:
                add_poly(tf(pts), tag == "polygon", fill, stroke)
        elif tag == "path":
            for sp in parse_path(el.get("d", "")):
                add_poly(tf(sp["pts"]), sp["closed"], fill, stroke)
        elif tag == "text":
            txt = "".join(el.itertext())
            if not txt.strip():
                return
            try:
                x = float(el.get("x", 0) or 0); y = float(el.get("y", 0) or 0)
            except ValueError:
                x = y = 0.0
            tx, ty = mat_apply(m2, x, y)
            try:
                fs = float(str(st.get("font-size", 16)).replace("px", "").strip())
            except ValueError:
                fs = 16.0
            fs = fs * mat_scale(m2)
            anchor = str(st.get("text-anchor", "start")).lower()
            fam = str(st.get("font-family", "Arial, sans-serif"))
            weight = str(st.get("font-weight", "normal"))
            text_fonts.add(fam)
            primitives.append({"kind": "text", "text": txt.strip(), "x": tx, "y": ty,
                               "size": fs, "family": fam, "weight": weight,
                               "anchor": anchor if anchor in ("start", "middle", "end") else "start",
                               "fill": fill or (0.0, 0.0, 0.0, 1.0)})
        elif tag == "image":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or el.get("xlink:href") or ""
            try:
                x = float(el.get("x", 0) or 0); y = float(el.get("y", 0) or 0)
                w = float(el.get("width", 0) or 0); h = float(el.get("height", 0) or 0)
            except ValueError:
                return
            if href.startswith("data:"):
                try:
                    head, b64 = href.split(",", 1)
                    raw = base64.b64decode(b64)
                except Exception:
                    return
            elif href:
                p = os.path.join(os.path.dirname(os.path.abspath(path)), href)
                if os.path.exists(p):
                    with open(p, "rb") as f:
                        raw = f.read()
                else:
                    return
            else:
                return
            if w > 0 and h > 0:
                # apply translation+scale (ignore rotation for images)
                p0 = mat_apply(m2, x, y)
                p1 = mat_apply(m2, x + w, y + h)
                primitives.append({"kind": "image", "data": raw,
                                   "x": min(p0[0], p1[0]), "y": min(p0[1], p1[1]),
                                   "w": abs(p1[0] - p0[0]), "h": abs(p1[1] - p0[1])})

    walk(root, {"fill": "#000000", "stroke": "none", "stroke-width": "1",
                "font-family": "Arial, sans-serif", "font-size": "16", "text-anchor": "start"}, IDENT)
    return {"width": viewbox[2], "height": viewbox[3], "viewbox": viewbox,
            "primitives": primitives, "warnings": warnings, "text_fonts": sorted(text_fonts)}


# ---------------- font lookup ----------------

CJK_FONT_HINTS = ("notosanscjk", "notosanssc", "notoserifcjk", "sourcehansans", "wqy",
                  "wenquanyi", "simhei", "simsun", "msyh", "yahei", "dengxian",
                  "pingfang", "hiragino", "droidsansfallback", "arialuni", "songti",
                  "kaiti", "fangsong", "stheit")


class FontLocator:
    def __init__(self, no_cjk_font=False):
        self.cache = {}
        self.cjk_path = None if no_cjk_font else self._find_cjk()
        self.no_cjk_font = no_cjk_font
        self.warnings = []

    def _font_dirs(self):
        dirs = []
        if os.name == "nt":
            dirs += [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")]
        elif sys.platform == "darwin":
            dirs += ["/System/Library/Fonts", "/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
        else:
            dirs += ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
                     os.path.expanduser("~/.local/share/fonts")]
        return [d for d in dirs if d and os.path.isdir(d)]

    def _find_cjk(self):
        # 1) matplotlib font manager (if available)
        try:
            from matplotlib import font_manager  # type: ignore
            for fe in font_manager.fontManager.ttflist:
                low = os.path.basename(fe.fname).lower().replace(" ", "").replace("-", "").replace("_", "")
                if any(k in low for k in CJK_FONT_HINTS):
                    return fe.fname
        except Exception:
            pass
        # 2) filesystem scan
        for d in self._font_dirs():
            for root, _, files in os.walk(d):
                if root[len(d):].count(os.sep) > 4:
                    continue
                for f in files:
                    if not f.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
                        continue
                    low = f.lower().replace(" ", "").replace("-", "").replace("_", "")
                    if any(k in low for k in CJK_FONT_HINTS):
                        return os.path.join(root, f)
        return None

    def resolve(self, family, text):
        has_cjk = any(ord(ch) > 0x2E7F for ch in text)
        key = (family.lower(), has_cjk)
        if key in self.cache:
            return self.cache[key]
        path = None
        if has_cjk:
            path = self.cjk_path
            if path is None:
                self.warnings.append(f"no CJK font found for text: {text[:24]}")
        if path is None:
            fams = [f.strip().strip("'\"") for f in str(family).split(",")]
            try:
                from matplotlib import font_manager  # type: ignore
                for fam in fams:
                    if fam.lower() in ("sans-serif", "serif", "monospace", "cursive", "fantasy"):
                        continue
                    try:
                        p = font_manager.findfont(font_manager.FontProperties(family=fam), fallback_to_default=False)
                        if p and os.path.exists(p):
                            path = p
                            break
                    except Exception:
                        continue
            except Exception:
                path = None
        self.cache[key] = path
        return path


# ---------------- matplotlib backend ----------------

def render_matplotlib(parsed, out_path, out_w, out_h, bg="#ffffff", no_cjk_font=False):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.patches import Polygon as MplPolygon
    from matplotlib.font_manager import FontProperties
    from matplotlib import image as mpimg

    dpi = 100.0
    vb = parsed["viewbox"]
    vbx, vby, vbw, vbh = vb
    scale = out_w / vbw
    lw_scale = scale * 72.0 / dpi
    fig = Figure(figsize=(out_w / dpi, out_h / dpi), dpi=dpi, facecolor=bg)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(vbx, vbx + vbw)
    ax.set_ylim(vby + vbh, vby)
    ax.axis("off")
    ax.set_facecolor(bg)
    locator = FontLocator(no_cjk_font=no_cjk_font)

    def to_rgba(c):
        if c is None:
            return "none"
        return (c[0], c[1], c[2], c[3])

    for pr in parsed["primitives"]:
        k = pr["kind"]
        if k in ("polygon", "polyline"):
            pts = pr["pts"]
            if len(pts) < 2:
                continue
            closed = (k == "polygon")
            face = to_rgba(pr.get("fill")) if closed else "none"
            edge = to_rgba(pr.get("stroke"))
            lw_pt = max(0.1, float(pr.get("lw", 1.0)) * lw_scale)
            poly = MplPolygon(pts, closed=closed, facecolor=face, edgecolor=edge,
                              linewidth=lw_pt if edge != "none" else 0.0,
                              joinstyle="round", capstyle="round", antialiased=True)
            ax.add_patch(poly)
        elif k == "text":
            fsize = max(1.0, float(pr["size"]) * lw_scale)
            fpath = locator.resolve(pr.get("family", ""), pr["text"])
            if fpath:
                fp = FontProperties(fname=fpath, size=fsize)
            else:
                fams = [f.strip().strip("'\"") for f in str(pr.get("family", "Arial")).split(",") if f.strip()]
                fp = FontProperties(family=fams or ["DejaVu Sans"], size=fsize,
                                    weight="bold" if str(pr.get("weight", "")).lower() in ("bold", "600", "700") else "normal")
            ha = {"start": "left", "middle": "center", "end": "right"}.get(pr.get("anchor", "start"), "left")
            ax.text(pr["x"], pr["y"], pr["text"], fontproperties=fp, color=to_rgba(pr.get("fill")),
                    ha=ha, va="baseline", zorder=10)
        elif k == "image":
            try:
                img = mpimg.imread(io.BytesIO(pr["data"]))
                ax.imshow(img, extent=(pr["x"], pr["x"] + pr["w"], pr["y"] + pr["h"], pr["y"]),
                          aspect="auto", zorder=1, interpolation="bilinear")
            except Exception:
                continue
    canvas.print_png(out_path)
    return locator.warnings


# ---------------- PIL backend ----------------

def render_pil(parsed, out_path, out_w, out_h, bg="#ffffff", no_cjk_font=False):
    from PIL import Image, ImageDraw, ImageFont

    vb = parsed["viewbox"]
    vbx, vby, vbw, vbh = vb
    ss = 2  # supersampling factor
    scale = out_w / vbw
    W, H = out_w * ss, out_h * ss
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img, "RGBA")
    locator = FontLocator(no_cjk_font=no_cjk_font)
    font_cache = {}

    def pt(x, y):
        return ((x - vbx) * scale * ss, (y - vby) * scale * ss)

    def rgb(c):
        return (int(round(c[0] * 255)), int(round(c[1] * 255)), int(round(c[2] * 255)),
                int(round(c[3] * 255)))

    def get_font(pr):
        fpath = locator.resolve(pr.get("family", ""), pr["text"])
        key = (fpath, round(pr["size"] * scale * ss))
        if key in font_cache:
            return font_cache[key]
        size_px = max(1, int(round(pr["size"] * scale * ss)))
        if fpath:
            try:
                f = ImageFont.truetype(fpath, size_px)
            except Exception:
                f = ImageFont.load_default()
        else:
            f = ImageFont.load_default()
        font_cache[key] = f
        return f

    for pr in parsed["primitives"]:
        k = pr["kind"]
        if k in ("polygon", "polyline"):
            pts = [pt(x, y) for x, y in pr["pts"]]
            if len(pts) < 2:
                continue
            w = max(1, int(round(float(pr.get("lw", 1.0)) * scale * ss)))
            if k == "polygon" and pr.get("fill"):
                draw.polygon(pts, fill=rgb(pr["fill"]))
            if pr.get("stroke"):
                stroke = rgb(pr["stroke"])
                if k == "polygon":
                    draw.line(pts + [pts[0], pts[1]], fill=stroke, width=w, joint="curve")
                else:
                    draw.line(pts, fill=stroke, width=w, joint="curve")
        elif k == "text":
            x, y = pt(pr["x"], pr["y"])
            font = get_font(pr)
            anchor = {"start": "ls", "middle": "ms", "end": "rs"}.get(pr.get("anchor", "start"), "ls")
            try:
                draw.text((x, y), pr["text"], font=font, fill=rgb(pr.get("fill") or (0, 0, 0, 1)), anchor=anchor)
            except Exception:
                draw.text((x, y), pr["text"], font=font, fill=rgb(pr.get("fill") or (0, 0, 0, 1)))
        elif k == "image":
            try:
                im2 = Image.open(io.BytesIO(pr["data"])).convert("RGBA")
                wpx = max(1, int(round(pr["w"] * scale * ss)))
                hpx = max(1, int(round(pr["h"] * scale * ss)))
                im2 = im2.resize((wpx, hpx), Image.LANCZOS)
                x, y = pt(pr["x"], pr["y"])
                img.paste(im2, (int(round(x)), int(round(y))), im2)
            except Exception:
                continue
    if ss != 1:
        img = img.resize((out_w, out_h), Image.LANCZOS)
    img.save(out_path, "PNG")
    return locator.warnings


# ---------------- pure-stdlib backend ----------------

def _png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png_rgb(path, W, H, canvas):
    stride = W * 3
    raw = bytearray()
    for y in range(H):
        raw.append(0)
        raw += canvas[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(_png_chunk(b"IHDR", ihdr))
        f.write(_png_chunk(b"IDAT", zlib.compress(bytes(raw), 6)))
        f.write(_png_chunk(b"IEND", b""))


def render_stdlib(parsed, out_path, out_w, out_h, bg="#ffffff", no_cjk_font=False, font_path=None):
    """Pure-stdlib rasterizer: scanline polygon fill + thick polyline strokes +
    bundled ASCII bitmap font. Non-ASCII glyphs use real outlines via the
    system FreeType shared library (ctypes) or the pure-Python TrueType parser
    (ttf_raster.py); only if both fail do they become placeholder boxes.
    Zero Python third-party dependencies, zero external CLI tools."""
    vb = parsed["viewbox"]
    vbx, vby, vbw, vbh = vb
    sx = out_w / vbw if vbw else 1.0
    sy = out_h / vbh if vbh else 1.0
    lw_scale = (sx + sy) / 2.0
    W, H = out_w, out_h
    bg_c = parse_color(bg) or (1.0, 1.0, 1.0, 1.0)
    bg_b = bytes((int(round(bg_c[0] * 255)), int(round(bg_c[1] * 255)), int(round(bg_c[2] * 255))))
    canvas = bytearray(bg_b * (W * H))
    warnings = []
    stats = {"polygons": 0, "strokes": 0, "texts": 0, "cjk_boxes": 0, "real_glyphs": 0,
             "engine_missing": 0, "images_skipped": 0}

    # ---- Unicode text engine selection (for non-ASCII glyphs) ----
    engine = None
    engine_kind = None
    engine_warning = ""
    font_file = None
    if not no_cjk_font:
        if font_path and os.path.exists(font_path):
            font_file = font_path
        else:
            try:
                font_file = FontLocator().cjk_path
            except Exception:
                font_file = None
        if font_file:
            pref = os.environ.get("SVG2PNG_TEXT_ENGINE", "auto").strip().lower() or "auto"
            if pref in ("auto", "freetype"):
                try:
                    from freetype_ctext import FreeTypeFont
                    engine = FreeTypeFont(font_file)
                    engine_kind = "freetype"
                except Exception as e:  # noqa
                    engine_warning = f"freetype unavailable: {e}"
            if engine is None and pref in ("auto", "ttf_raster"):
                try:
                    from ttf_raster import TTFFont
                    engine = TTFFont(font_file)
                    engine_kind = "ttf_raster"
                except Exception as e:  # noqa
                    engine_warning = (engine_warning + "; " if engine_warning else "") + \
                                     f"ttf_raster unavailable: {e}"
            if engine is None and pref not in ("auto", "freetype", "ttf_raster", "bitmap"):
                engine_warning += f"; unknown SVG2PNG_TEXT_ENGINE={pref!r}"
    LAST_STDLIB_INFO.clear()
    LAST_STDLIB_INFO.update({"text_engine": engine_kind or "none",
                             "font_file": font_file or "",
                             "engine_warning": engine_warning,
                             "real_glyphs": 0, "placeholder_glyphs": 0})

    def to_px(x, y):
        return ((x - vbx) * sx, (y - vby) * sy)

    def c255(c):
        return (int(round(max(0.0, min(1.0, c[0])) * 255)),
                int(round(max(0.0, min(1.0, c[1])) * 255)),
                int(round(max(0.0, min(1.0, c[2])) * 255)))

    def fill_span(y, x0, x1, rb, alpha):
        if y < 0 or y >= H:
            return
        x0 = max(0, x0)
        x1 = min(W, x1)
        if x1 <= x0:
            return
        base = (y * W + x0) * 3
        if alpha >= 0.999:
            canvas[base:base + (x1 - x0) * 3] = rb * (x1 - x0)
            return
        r, g, b = rb
        for i in range(base, base + (x1 - x0) * 3, 3):
            canvas[i] = int(canvas[i] * (1 - alpha) + r * alpha + 0.5)
            canvas[i + 1] = int(canvas[i + 1] * (1 - alpha) + g * alpha + 0.5)
            canvas[i + 2] = int(canvas[i + 2] * (1 - alpha) + b * alpha + 0.5)

    def fill_polygon(pts, color):
        if len(pts) < 3 or not color or color[3] <= 0:
            return
        alpha = color[3]
        rb = bytes(c255(color))
        n = len(pts)
        ys = [p[1] for p in pts]
        y0 = max(0, int(math.floor(min(ys))))
        y1 = min(H - 1, int(math.ceil(max(ys))))
        edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            xs = []
            for (xa, ya), (xb, yb) in edges:
                if (ya <= yc < yb) or (yb <= yc < ya):
                    xs.append(xa + (yc - ya) * (xb - xa) / (yb - ya))
            if len(xs) < 2:
                continue
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                xa = int(round(xs[i]))
                xb = int(round(xs[i + 1]))
                if xb <= xa:
                    xb = xa + 1
                fill_span(y, xa, xb, rb, alpha)
        stats["polygons"] += 1

    def stroke_poly(pts, closed, lw_px, color):
        if len(pts) < 2 or not color or color[3] <= 0 or lw_px <= 0:
            return
        alpha = color[3]
        r, g, b = c255(color)
        rad = max(0.5, lw_px / 2.0)
        segs = list(zip(pts, pts[1:]))
        if closed and len(pts) > 2:
            segs.append((pts[-1], pts[0]))
        r2 = rad * rad
        for (x1, y1), (x2, y2) in segs:
            dx, dy = x2 - x1, y2 - y1
            L2 = dx * dx + dy * dy
            if L2 == 0:
                continue
            minx = max(0, int(math.floor(min(x1, x2) - rad - 1)))
            maxx = min(W - 1, int(math.ceil(max(x1, x2) + rad + 1)))
            miny = max(0, int(math.floor(min(y1, y2) - rad - 1)))
            maxy = min(H - 1, int(math.ceil(max(y1, y2) + rad + 1)))
            for y in range(miny, maxy + 1):
                py = y + 0.5
                rowbase = y * W
                for x in range(minx, maxx + 1):
                    px = x + 0.5
                    t = ((px - x1) * dx + (py - y1) * dy) / L2
                    if t < 0.0:
                        t = 0.0
                    elif t > 1.0:
                        t = 1.0
                    qx = x1 + t * dx - px
                    qy = y1 + t * dy - py
                    if qx * qx + qy * qy <= r2:
                        idx = (rowbase + x) * 3
                        if alpha >= 0.999:
                            canvas[idx] = r
                            canvas[idx + 1] = g
                            canvas[idx + 2] = b
                        else:
                            canvas[idx] = int(canvas[idx] * (1 - alpha) + r * alpha + 0.5)
                            canvas[idx + 1] = int(canvas[idx + 1] * (1 - alpha) + g * alpha + 0.5)
                            canvas[idx + 2] = int(canvas[idx + 2] * (1 - alpha) + b * alpha + 0.5)
        stats["strokes"] += 1

    def draw_text(pr):
        txt = str(pr.get("text", ""))
        if not txt:
            return
        color = pr.get("fill") or (0.0, 0.0, 0.0, 1.0)
        alpha = color[3]
        rb = bytes(c255(color))
        size = max(1.0, float(pr.get("size", 16.0)))
        design_size, design_h, ascent = ASCII_FONT_METRICS
        k = size / design_size
        x, y = to_px(pr["x"], pr["y"])
        bold = str(pr.get("weight", "")).lower() in ("bold", "600", "700", "800", "900")

        def adv_of(ch):
            if ch in ASCII_FONT:
                return ASCII_FONT[ch][0] * k
            return size * 1.0

        total = sum(adv_of(ch) for ch in txt)
        anchor = pr.get("anchor", "start")
        if anchor == "middle":
            x0 = x - total / 2.0
        elif anchor == "end":
            x0 = x - total
        else:
            x0 = x
        top = y - ascent * k

        cursor = x0
        for ch in txt:
            if ch in ASCII_FONT:
                adv, gw, hx = ASCII_FONT[ch]
                gh = design_h
                rows = bytes.fromhex(hx)
                nbytes = (gw + 7) // 8
                for gy in range(gh):
                    off = gy * nbytes
                    py0 = top + gy * k
                    iy0 = int(round(py0))
                    iy1 = max(iy0 + 1, int(round(py0 + k)))
                    for gx in range(gw):
                        if rows[off + (gx // 8)] & (1 << (7 - (gx % 8))):
                            px0 = cursor + gx * k
                            ix0 = int(round(px0))
                            ix1 = max(ix0 + 1, int(round(px0 + k)))
                            for yy in range(iy0, iy1):
                                fill_span(yy, ix0, ix1, rb, alpha)
                                if bold:
                                    fill_span(yy, ix0 + 1, ix1 + 1, rb, alpha)
                cursor += adv * k
            else:
                drawn = False
                if engine is not None:
                    try:
                        m = engine.glyph_mask(ch, size)
                    except Exception as e:  # noqa
                        m = None
                        engine_warning_local = f"engine glyph error: {e}"
                        if engine_warning_local not in engine_warning:
                            pass
                    if m is not None:
                        mw, mh, alpha_m = int(m.get("w", 0)), int(m.get("h", 0)), m.get("alpha", b"")
                        left = int(round(cursor + m.get("dx", 0)))
                        topy = int(round(y + m.get("dy", 0)))
                        if mw > 0 and mh > 0 and alpha_m:
                            r_, g_, b_ = rb
                            for my in range(mh):
                                cy = topy + my
                                if cy < 0 or cy >= H:
                                    continue
                                rowoff = my * mw
                                for mx in range(mw):
                                    a = alpha_m[rowoff + mx]
                                    if not a:
                                        continue
                                    cx = left + mx
                                    if cx < 0 or cx >= W:
                                        continue
                                    idx = (cy * W + cx) * 3
                                    af = (a / 255.0) * alpha
                                    if af >= 0.999:
                                        canvas[idx] = r_
                                        canvas[idx + 1] = g_
                                        canvas[idx + 2] = b_
                                    else:
                                        canvas[idx] = int(canvas[idx] * (1 - af) + r_ * af + 0.5)
                                        canvas[idx + 1] = int(canvas[idx + 1] * (1 - af) + g_ * af + 0.5)
                                        canvas[idx + 2] = int(canvas[idx + 2] * (1 - af) + b_ * af + 0.5)
                        cursor += float(m.get("advance", size))
                        stats["real_glyphs"] += 1
                        drawn = True
                    else:
                        stats["engine_missing"] += 1
                if not drawn:
                    stats["cjk_boxes"] += 1
                    bw = size * 0.92
                    bh = size * 0.92
                    bx0 = int(round(cursor + size * 0.04))
                    bx1 = int(round(cursor + size * 0.04 + bw))
                    by0 = int(round(y - size * 0.86))
                    by1 = int(round(y - size * 0.86 + bh))
                    t = max(1, int(round(max(1.0, size / 14.0))))
                    for yy in range(by0, by0 + t):
                        fill_span(yy, bx0, bx1, rb, alpha)
                    for yy in range(by1 - t, by1):
                        fill_span(yy, bx0, bx1, rb, alpha)
                    for yy in range(by0, by1):
                        fill_span(yy, bx0, bx0 + t, rb, alpha)
                        fill_span(yy, bx1 - t, bx1, rb, alpha)
                    cx = (bx0 + bx1) // 2
                    cy = (by0 + by1) // 2
                    fill_span(cy, cx - 1, cx + 2, rb, alpha)
                    cursor += size * 1.0
        stats["texts"] += 1

    for pr in parsed["primitives"]:
        kind = pr["kind"]
        if kind in ("polygon", "polyline"):
            pts = [to_px(px, py) for px, py in pr["pts"]]
            if kind == "polygon":
                fill_polygon(pts, pr.get("fill"))
                stroke_poly(pts, True, float(pr.get("lw", 1.0)) * lw_scale, pr.get("stroke"))
            else:
                stroke_poly(pts, False, float(pr.get("lw", 1.0)) * lw_scale, pr.get("stroke") or pr.get("fill"))
        elif kind == "text":
            draw_text(pr)
        elif kind == "image":
            stats["images_skipped"] += 1

    if stats["cjk_boxes"]:
        if engine_kind:
            warnings.append(f"stdlib backend: {stats['cjk_boxes']} non-ASCII glyphs drawn as placeholder boxes "
                            f"(text engine {engine_kind} active but glyphs missing/unsupported)")
        else:
            extra = f" ({engine_warning})" if engine_warning else ""
            warnings.append(f"stdlib backend: {stats['cjk_boxes']} non-ASCII glyphs drawn as placeholder boxes "
                            f"(no usable Unicode font engine; use matplotlib/pil/browser backend){extra}")
    if stats["images_skipped"]:
        warnings.append(f"stdlib backend: {stats['images_skipped']} embedded raster image(s) skipped")
    if no_cjk_font:
        warnings.append("stdlib backend: --no-cjk-font active (non-ASCII glyphs cannot be rendered anyway)")
    LAST_STDLIB_INFO.update({"text_engine": engine_kind or "none",
                             "font_file": font_file or "",
                             "engine_warning": engine_warning,
                             "real_glyphs": stats["real_glyphs"],
                             "placeholder_glyphs": stats["cjk_boxes"],
                             "engine_missing_glyphs": stats["engine_missing"]})
    write_png_rgb(out_path, W, H, canvas)
    return warnings


# ---------------- external backends ----------------

def find_browser():
    for n in ("msedge", "chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
              "/usr/bin/google-chrome-stable", "/opt/google/chrome/chrome"):
        if os.path.exists(p):
            return p
    return None


def png_size(path):
    try:
        with open(path, "rb") as f:
            data = f.read(33)
        if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
            return None
        w, h = struct.unpack(">II", data[16:24])
        return w, h
    except Exception:
        return None


def run_cmd(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode, (r.stderr or b"").decode("utf-8", "ignore")[-300:]
    except Exception as e:  # noqa
        return 1, str(e)


def try_external(svg_path, out_path, out_w, out_h, backend):
    if backend == "cairosvg":
        try:
            import cairosvg  # type: ignore
            cairosvg.svg2png(url=svg_path, write_to=out_path, output_width=int(out_w), output_height=int(out_h))
            return os.path.exists(out_path)
        except Exception:
            return False
    if backend in ("rsvg", "rsvg-convert"):
        exe = shutil.which("rsvg-convert")
        if not exe:
            return False
        rc, _ = run_cmd([exe, "-w", str(out_w), "-h", str(out_h), svg_path, "-o", out_path])
        return rc == 0 and os.path.exists(out_path)
    if backend == "inkscape":
        exe = shutil.which("inkscape")
        if not exe:
            return False
        rc, _ = run_cmd([exe, svg_path, "--export-filename=" + out_path, f"--export-width={out_w}"])
        return rc == 0 and os.path.exists(out_path)
    if backend == "resvg":
        exe = shutil.which("resvg")
        if not exe:
            return False
        rc, _ = run_cmd([exe, "--width", str(out_w), svg_path, out_path])
        return rc == 0 and os.path.exists(out_path)
    if backend == "magick":
        exe = shutil.which("magick") or shutil.which("convert")
        if not exe:
            return False
        rc, _ = run_cmd([exe, "-density", "200", svg_path, out_path])
        return rc == 0 and os.path.exists(out_path)
    if backend == "browser":
        exe = find_browser()
        if not exe:
            return False
        # only pixel-exact when output equals viewBox size; otherwise rely on builtin scaling
        if abs(out_w - out_h) < 0 and False:
            return False
        ud = tempfile.mkdtemp(prefix="browser_shot_")
        url = "file:///" + os.path.abspath(svg_path).replace("\\", "/")
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
               f"--user-data-dir={ud}", f"--screenshot={os.path.abspath(out_path)}",
               f"--window-size={int(out_w)},{int(out_h)}", url]
        rc, _ = run_cmd(cmd, timeout=60)
        shutil.rmtree(ud, ignore_errors=True)
        return os.path.exists(out_path)
    return False


def main():
    args = sys.argv[1:]
    backend = "auto"
    out_w = out_h = None
    report_path = None
    no_cjk_font = False
    no_external = False
    font_file = os.environ.get("SVG2PNG_FONT_FILE", "") or None
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--backend" and i + 1 < len(args):
            backend = args[i + 1].lower(); i += 2
        elif args[i] == "--width" and i + 1 < len(args):
            out_w = int(float(args[i + 1])); i += 2
        elif args[i] == "--height" and i + 1 < len(args):
            out_h = int(float(args[i + 1])); i += 2
        elif args[i] == "--report" and i + 1 < len(args):
            report_path = args[i + 1]; i += 2
        elif args[i] == "--font-file" and i + 1 < len(args):
            font_file = args[i + 1]; i += 2
        elif args[i] == "--no-cjk-font":
            no_cjk_font = True; i += 1
        elif args[i] == "--no-external":
            no_external = True; i += 1
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 2:
        print("usage: render_svg_png.py <input.svg> <output.png> [--width W] [--height H] "
              "[--backend auto|matplotlib|pil|stdlib|browser|cairosvg|rsvg|inkscape|resvg|magick] "
              "[--report PATH] [--font-file PATH] [--no-cjk-font] [--no-external]")
        sys.exit(2)
    env_backend = os.environ.get("SVG2PNG_BACKEND", "").strip().lower()
    if backend == "auto" and env_backend:
        backend = env_backend
    if os.environ.get("SVG2PNG_NO_EXTERNAL", "").strip().lower() not in ("", "0", "false", "no"):
        no_external = True
    svg_path, out_path = positional[0], positional[1]
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    parsed = parse_svg(svg_path)
    vbw, vbh = parsed["width"], parsed["height"]
    if out_w is None and out_h is None:
        out_w, out_h = int(round(vbw)), int(round(vbh))
    elif out_w is None:
        out_w = int(round(out_h * vbw / vbh))
    elif out_h is None:
        out_h = int(round(out_w * vbh / vbw))

    order = ["cairosvg", "rsvg", "inkscape", "resvg", "magick", "browser",
             "matplotlib", "pil", "stdlib"]
    if no_external:
        order = ["matplotlib", "pil", "stdlib"]
    if backend != "auto":
        order = [backend]

    used = None
    warnings = []
    errors = []
    for b in order:
        if b in ("cairosvg", "rsvg", "inkscape", "resvg", "magick"):
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            ok = try_external(svg_path, out_path, out_w, out_h, b)
        elif b == "browser":
            if abs(out_w - round(vbw)) > 1 or abs(out_h - round(vbh)) > 1:
                errors.append("browser skipped for non-1:1 output size (use builtin for scaling)")
                continue
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            ok = try_external(svg_path, out_path, out_w, out_h, b)
        elif b == "matplotlib":
            try:
                warnings = render_matplotlib(parsed, out_path, out_w, out_h, no_cjk_font=no_cjk_font)
                ok = os.path.exists(out_path)
            except Exception as e:  # noqa
                errors.append(f"matplotlib: {e}")
                ok = False
        elif b == "pil":
            try:
                warnings = render_pil(parsed, out_path, out_w, out_h, no_cjk_font=no_cjk_font)
                ok = os.path.exists(out_path)
            except Exception as e:  # noqa
                errors.append(f"pil: {e}")
                ok = False
        elif b == "stdlib":
            try:
                warnings = render_stdlib(parsed, out_path, out_w, out_h, no_cjk_font=no_cjk_font,
                                         font_path=font_file)
                ok = os.path.exists(out_path)
            except Exception as e:  # noqa
                errors.append(f"stdlib: {e}")
                ok = False
        else:
            errors.append(f"unknown backend: {b}")
            ok = False
        if ok and png_size(out_path):
            used = b
            break

    if not used:
        print("ERROR: no backend could render the SVG -> PNG")
        for e in errors:
            print("  " + e)
        sys.exit(1)

    w_h = png_size(out_path)
    print(f"rendered {svg_path} -> {out_path} via {used} "
          f"({w_h[0]}x{w_h[1]}, target {out_w}x{out_h})")
    for w in warnings:
        print("WARN: " + w)
    if report_path:
        rep = {"svg": svg_path, "png": out_path, "backend": used,
               "width": w_h[0], "height": w_h[1], "target_width": out_w,
               "target_height": out_h, "warnings": warnings,
               "no_cjk_font": no_cjk_font, "no_external": no_external,
               "attempt_errors": errors}
        if used == "stdlib" and LAST_STDLIB_INFO:
            rep["stdlib_info"] = dict(LAST_STDLIB_INFO)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
