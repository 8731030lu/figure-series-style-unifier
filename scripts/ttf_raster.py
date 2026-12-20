#!/usr/bin/env python3
"""ttf_raster.py — pure-stdlib TrueType (glyf) glyph rasterizer for render_svg_png.py.

Parses OpenType/TrueType fonts with TrueType outlines (tables head, hhea, maxp,
hmtx, cmap format 4/12, loca, glyf), including TTC collections and composite
glyphs. CFF/CFF2 fonts (no glyf table) are reported as unsupported so callers
can fall back to placeholder boxes.

Provides:
  TTFFont(path)     .glyph_id(codepoint) / .advance_units(gid)
                    .glyph_mask(codepoint, size_px, ss=2) -> dict or None
                    .units_per_em / .ascent / .descent / .family_hint
Mask dict: {"w", "h", "alpha" (bytes w*h 0..255), "dx", "dy", "advance"}
  dx, dy = top-left offset relative to (pen_x, baseline_y) with y down.
Zero third-party dependencies; used by the stdlib backend when ctypes
FreeType is unavailable.
"""
import math
import os
import struct
import sys


class UnsupportedFont(Exception):
    pass


def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _s16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def _s32(b, o):
    return struct.unpack_from(">i", b, o)[0]


def _f2dot14(b, o):
    return _s16(b, o) / 16384.0


class TTFFont:
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        d = self.data
        base = 0
        if len(d) >= 12 and d[:4] == b"ttcf":
            n = _u32(d, 8)
            if n < 1:
                raise UnsupportedFont("empty TTC")
            base = _u32(d, 12)
        tag = d[base:base + 4]
        if tag == b"OTTO":
            raise UnsupportedFont("CFF/OTTO outlines are not supported by ttf_raster")
        if tag not in (b"\x00\x01\x00\x00", b"true", b"ttf "):
            raise UnsupportedFont(f"unsupported sfnt version {tag!r}")
        num_tables = _u16(d, base + 4)
        tables = {}
        for i in range(num_tables):
            rec = base + 12 + 16 * i
            ttag = d[rec:rec + 4].decode("latin-1")
            off = _u32(d, rec + 8)
            length = _u32(d, rec + 12)
            tables[ttag] = (off, length)
        self.tables = tables
        for req in ("head", "hhea", "maxp", "hmtx", "cmap", "loca", "glyf"):
            if req not in tables:
                raise UnsupportedFont(f"missing table {req} (CFF font?)")
        head = tables["head"][0]
        self.units_per_em = _u16(d, head + 18)
        self.index_to_loc_format = _s16(d, head + 50)
        self.xmin = _s16(d, head + 36)
        self.ymin = _s16(d, head + 38)
        self.xmax = _s16(d, head + 40)
        self.ymax = _s16(d, head + 42)
        hhea = tables["hhea"][0]
        self.ascent = _s16(d, hhea + 4)
        self.descent = _s16(d, hhea + 6)
        self.num_hmetrics = _u16(d, hhea + 34)
        self.num_glyphs = _u16(d, tables["maxp"][0] + 4)
        self._load_hmtx()
        self._load_loca()
        self._load_cmap()
        self._glyph_cache = {}
        self._mask_cache = {}

    # ---------- tables ----------
    def _load_hmtx(self):
        d = self.data
        off, length = self.tables["hmtx"]
        self._advances = []
        for i in range(self.num_hmetrics):
            self._advances.append(_u16(d, off + 4 * i))
        if self.num_hmetrics == 0:
            self._last_advance = self.units_per_em
        else:
            self._last_advance = self._advances[-1]

    def _load_loca(self):
        d = self.data
        off, length = self.tables["loca"]
        n = self.num_glyphs + 1
        self._loca = []
        if self.index_to_loc_format == 0:
            for i in range(n):
                self._loca.append(_u16(d, off + 2 * i) * 2)
        else:
            for i in range(n):
                self._loca.append(_u32(d, off + 4 * i))

    def _load_cmap(self):
        d = self.data
        off, length = self.tables["cmap"]
        n = _u16(d, off + 2)
        subtables = []
        for i in range(n):
            rec = off + 4 + 8 * i
            pid = _u16(d, rec)
            eid = _u16(d, rec + 2)
            sub = off + _u32(d, rec + 4)
            fmt = _u16(d, sub)
            subtables.append((pid, eid, fmt, sub))
        # prefer format 12 (full unicode), then format 4 (BMP)
        self.cmap12 = None
        self.cmap4 = None
        for pid, eid, fmt, sub in subtables:
            if fmt == 12 and self.cmap12 is None:
                self.cmap12 = sub
            elif fmt == 4 and self.cmap4 is None:
                self.cmap4 = sub
        if self.cmap12 is None and self.cmap4 is None:
            raise UnsupportedFont("no cmap format 4 or 12 subtable")
        if self.cmap12 is not None:
            d = self.data
            ng = _u32(d, self.cmap12 + 12)
            self._cmap12_groups = []
            for i in range(ng):
                g = self.cmap12 + 16 + 12 * i
                self._cmap12_groups.append((_u32(d, g), _u32(d, g + 4), _u32(d, g + 8)))
        if self.cmap4 is not None:
            d = self.data
            st = self.cmap4
            seg_x2 = _u16(d, st + 6)
            seg = seg_x2 // 2
            self._seg = seg
            end_off = st + 14
            start_off = end_off + 2 * seg + 2
            delta_off = start_off + 2 * seg
            range_off = delta_off + 2 * seg
            self._end = [_u16(d, end_off + 2 * i) for i in range(seg)]
            self._start = [_u16(d, start_off + 2 * i) for i in range(seg)]
            self._delta = [_s16(d, delta_off + 2 * i) for i in range(seg)]
            self._range = [_u16(d, range_off + 2 * i) for i in range(seg)]
            self._range_base = range_off
            # validate monotonic ends
            self._cmap4_ok = all(self._end[i] >= self._start[i] for i in range(seg))

    # ---------- cmap lookup ----------
    def glyph_id(self, cp):
        if self.cmap12 is not None:
            groups = self._cmap12_groups
            lo, hi = 0, len(groups) - 1
            while lo <= hi:
                mid = (lo + hi) // 2
                s, e, g0 = groups[mid]
                if cp < s:
                    hi = mid - 1
                elif cp > e:
                    lo = mid + 1
                else:
                    return g0 + (cp - s)
        if self.cmap4 is not None and getattr(self, "_cmap4_ok", False):
            d = self.data
            cp16 = cp
            if cp16 > 0xFFFF:
                return 0
            seg = self._seg
            i = 0
            # linear/binary search over endCodes (sorted)
            lo, hi = 0, seg - 1
            found = -1
            while lo <= hi:
                mid = (lo + hi) // 2
                if self._end[mid] < cp16:
                    lo = mid + 1
                else:
                    found = mid
                    hi = mid - 1
            if found < 0:
                return 0
            i = found
            if self._start[i] > cp16:
                return 0
            if self._range[i] == 0:
                return (cp16 + self._delta[i]) & 0xFFFF
            addr = self._range_base + 2 * i + self._range[i] + 2 * (cp16 - self._start[i])
            if addr + 2 > len(d):
                return 0
            gid = _u16(d, addr)
            if gid == 0:
                return 0
            return (gid + self._delta[i]) & 0xFFFF
        return 0

    def advance_units(self, gid):
        if gid < len(self._advances):
            return self._advances[gid]
        return self._last_advance

    # ---------- glyf ----------
    def _glyph_bytes(self, gid):
        if gid < 0 or gid + 1 >= len(self._loca):
            return b""
        start = self._loca[gid]
        end = self._loca[gid + 1]
        if end <= start:
            return b""
        off, _ = self.tables["glyf"]
        return self.data[off + start:off + end]

    def contours(self, gid, depth=0):
        """Return list of contours; each contour = list of (x,y,on_curve)."""
        if gid in self._glyph_cache:
            return self._glyph_cache[gid]
        if depth > 8:
            return []
        g = self._glyph_bytes(gid)
        if len(g) < 10:
            self._glyph_cache[gid] = []
            return []
        ncont = _s16(g, 0)
        if ncont == 0:
            self._glyph_cache[gid] = []
            return []
        if ncont > 0:
            res = self._simple_contours(g, ncont)
        else:
            res = self._composite_contours(g, depth)
        self._glyph_cache[gid] = res
        return res

    def _simple_contours(self, g, ncont):
        o = 10
        end_pts = []
        for _ in range(ncont):
            end_pts.append(_u16(g, o))
            o += 2
        npts = end_pts[-1] + 1
        instr_len = _u16(g, o)
        o += 2 + instr_len
        flags = []
        while len(flags) < npts:
            f = g[o]
            o += 1
            flags.append(f)
            if f & 0x08:  # repeat
                rep = g[o]
                o += 1
                flags.extend([f] * rep)
        flags = flags[:npts]
        xs = []
        x = 0
        for f in flags:
            if f & 0x02:  # x-short
                dx = g[o]
                o += 1
                x += dx if (f & 0x10) else -dx
            elif not (f & 0x10):
                x += _s16(g, o)
                o += 2
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 0x04:  # y-short
                dy = g[o]
                o += 1
                y += dy if (f & 0x20) else -dy
            elif not (f & 0x20):
                y += _s16(g, o)
                o += 2
            ys.append(y)
        contours = []
        start = 0
        for e in end_pts:
            if e < start or e >= npts:
                start = e + 1
                continue
            c = []
            for i in range(start, e + 1):
                c.append((xs[i], ys[i], bool(flags[i] & 0x01)))
            if c:
                contours.append(c)
            start = e + 1
        return contours

    def _composite_contours(self, g, depth):
        contours = []
        o = 10
        while True:
            if o + 4 > len(g):
                break
            flags = _u16(g, o)
            comp_gid = _u16(g, o + 2)
            o += 4
            if flags & 0x0001:  # ARG_1_AND_2_ARE_WORDS
                if o + 4 > len(g):
                    break
                arg1 = _s16(g, o)
                arg2 = _s16(g, o + 2)
                o += 4
            else:
                if o + 2 > len(g):
                    break
                arg1 = struct.unpack_from(">b", g, o)[0]
                arg2 = struct.unpack_from(">b", g, o + 1)[0]
                o += 2
            a, b, c, d = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:  # WE_HAVE_A_SCALE
                a = d = _f2dot14(g, o)
                o += 2
            elif flags & 0x0040:  # X_AND_Y_SCALE
                a = _f2dot14(g, o)
                d = _f2dot14(g, o + 2)
                o += 4
            elif flags & 0x0080:  # TWO_BY_TWO
                a = _f2dot14(g, o)
                b = _f2dot14(g, o + 2)
                c = _f2dot14(g, o + 4)
                d = _f2dot14(g, o + 6)
                o += 8
            dx = dy = 0.0
            if flags & 0x0002:  # ARGS_ARE_XY_VALUES (offsets)
                dx, dy = float(arg1), float(arg2)
            sub = self.contours(comp_gid, depth + 1)
            for cnt in sub:
                trans = []
                for (x, y, on) in cnt:
                    nx = a * x + c * y + dx
                    ny = b * x + d * y + dy
                    trans.append((nx, ny, on))
                contours.append(trans)
            if not (flags & 0x0020):  # MORE_COMPONENTS
                break
        return contours

    # ---------- outline to polygons ----------
    @staticmethod
    def _flatten_contour(cnt, steps=8):
        """TrueType quadratic contour -> polygon points (closed)."""
        if not cnt:
            return []
        n = len(cnt)
        # find starting on-curve point
        start_idx = None
        for i, (x, y, on) in enumerate(cnt):
            if on:
                start_idx = i
                break
        pts = []
        if start_idx is None:
            # all off-curve: start at implied midpoint of last and first
            x0, y0, _ = cnt[-1]
            x1, y1, _ = cnt[0]
            start = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)
            seq = [(p[0], p[1], False) for p in cnt]
        else:
            start = (cnt[start_idx][0], cnt[start_idx][1])
            seq = [(p[0], p[1], p[2]) for p in (cnt[start_idx + 1:] + cnt[:start_idx])]
        cur = start
        pts.append(cur)
        i = 0
        m = len(seq)
        while i < m:
            x, y, on = seq[i]
            if on:
                pts.append((x, y))
                cur = (x, y)
                i += 1
            else:
                # off-curve control; next point may be on or off
                if i + 1 < m:
                    nx, ny, non = seq[i + 1]
                    if non:
                        pts.append((nx, ny))
                        cur = (nx, ny)
                        i += 2
                    else:
                        mid = ((x + nx) / 2.0, (y + ny) / 2.0)
                        # quadratic cur -> control(x,y) -> mid
                        for k in range(1, steps + 1):
                            t = k / float(steps)
                            bx = (1 - t) ** 2 * cur[0] + 2 * (1 - t) * t * x + t * t * mid[0]
                            by = (1 - t) ** 2 * cur[1] + 2 * (1 - t) * t * y + t * t * mid[1]
                            pts.append((bx, by))
                        cur = mid
                        i += 1
                else:
                    # last point off-curve -> close to start
                    for k in range(1, steps + 1):
                        t = k / float(steps)
                        bx = (1 - t) ** 2 * cur[0] + 2 * (1 - t) * t * x + t * t * start[0]
                        by = (1 - t) ** 2 * cur[1] + 2 * (1 - t) * t * y + t * t * start[1]
                        pts.append((bx, by))
                    cur = start
                    i += 1
        return pts

    def glyph_polygons(self, gid):
        polys = []
        for cnt in self.contours(gid):
            poly = self._flatten_contour(cnt)
            if len(poly) >= 3:
                polys.append(poly)
        return polys

    def glyph_mask(self, ch, size_px, ss=2):
        """Rasterize char to an alpha mask via even-odd scanline fill."""
        key = (ch, round(float(size_px), 2), ss)
        if key in self._mask_cache:
            return self._mask_cache[key]
        cp = ord(ch)
        gid = self.glyph_id(cp)
        scale = float(size_px) / float(self.units_per_em or 1000)
        adv = self.advance_units(gid) * scale
        if gid == 0 and ch not in (" ", "\u00a0"):
            # .notdef: report missing so caller can draw a placeholder box
            self._mask_cache[key] = None
            return None
        polys = self.glyph_polygons(gid)
        if not polys:
            res = {"w": 0, "h": 0, "alpha": b"", "dx": 0, "dy": 0, "advance": adv}
            self._mask_cache[key] = res
            return res
        xs = [p[0] for poly in polys for p in poly]
        ys = [p[1] for poly in polys for p in poly]
        gxmin, gxmax = min(xs), max(xs)
        gymin, gymax = min(ys), max(ys)
        # pixel-space bbox relative to baseline origin (y down)
        x0f = math.floor(gxmin * scale) - 1
        x1f = math.ceil(gxmax * scale) + 1
        ytop = math.ceil(gymax * scale) + 1     # font y up -> top above baseline
        ybot = math.floor(gymin * scale) - 1    # negative below baseline
        w = max(1, x1f - x0f)
        h = max(1, ytop - ybot)
        W, H = w * ss, h * ss
        mask = bytearray(W * H)

        def to_px(x, y):
            return ((x * scale - x0f) * ss, (ytop - y * scale) * ss)

        for poly in polys:
            pts = [to_px(x, y) for x, y in poly]
            n = len(pts)
            ymin = max(0, int(math.floor(min(p[1] for p in pts))))
            ymax = min(H - 1, int(math.ceil(max(p[1] for p in pts))))
            edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
            for y in range(ymin, ymax + 1):
                yc = y + 0.5
                cross = []
                for (xa, ya), (xb, yb) in edges:
                    if (ya <= yc < yb) or (yb <= yc < ya):
                        cross.append(xa + (yc - ya) * (xb - xa) / (yb - ya))
                if len(cross) < 2:
                    continue
                cross.sort()
                row = y * W
                for i in range(0, len(cross) - 1, 2):
                    xa = max(0, int(round(cross[i])))
                    xb = min(W, int(round(cross[i + 1])))
                    if xb > xa:
                        mask[row + xa:row + xb] = b"\xff" * (xb - xa)
        # even-odd: regions covered by two overlapping contours would cancel;
        # TrueType relies on winding direction, typical glyphs are fine with
        # union of separately filled contours (holes are separate inner
        # contours already excluded by scanline even-odd within one poly pass
        # only when edges are combined; combine all polys into one edge set).
        # Recompute with combined edges for proper holes:
        all_edges = []
        for poly in polys:
            pts = [to_px(x, y) for x, y in poly]
            n = len(pts)
            for i in range(n):
                all_edges.append((pts[i], pts[(i + 1) % n]))
        mask = bytearray(W * H)
        for y in range(H):
            yc = y + 0.5
            cross = []
            for (xa, ya), (xb, yb) in all_edges:
                if (ya <= yc < yb) or (yb <= yc < ya):
                    cross.append(xa + (yc - ya) * (xb - xa) / (yb - ya))
            if len(cross) < 2:
                continue
            cross.sort()
            row = y * W
            for i in range(0, len(cross) - 1, 2):
                xa = max(0, int(round(cross[i])))
                xb = min(W, int(round(cross[i + 1])))
                if xb > xa:
                    mask[row + xa:row + xb] = b"\xff" * (xb - xa)
        # downsample ss x ss box filter
        if ss > 1:
            alpha = bytearray(w * h)
            inv = 255.0 / (ss * ss)
            for yy in range(h):
                for xx in range(w):
                    tot = 0
                    base_y = yy * ss
                    for sy in range(ss):
                        row = (base_y + sy) * W + xx * ss
                        for sx in range(ss):
                            tot += mask[row + sx]
                    alpha[yy * w + xx] = int(tot * inv / 255.0 + 0.5)
            alpha = bytes(alpha)
        else:
            alpha = bytes(mask)
        res = {"w": w, "h": h, "alpha": alpha,
               "dx": x0f, "dy": -ytop, "advance": adv}
        self._mask_cache[key] = res
        return res


if __name__ == "__main__":
    # tiny self-test: rasterize a string into a PGM-like text summary
    if len(sys.argv) < 3:
        print("usage: ttf_raster.py <font.ttf> <text> [size_px]")
        sys.exit(2)
    font = TTFFont(sys.argv[1])
    text = sys.argv[2]
    size = float(sys.argv[3]) if len(sys.argv) > 3 else 24.0
    print(f"font={os.path.basename(sys.argv[1])} upem={font.units_per_em} glyphs={font.num_glyphs}")
    for ch in text:
        m = font.glyph_mask(ch, size)
        if m is None:
            print(f"  {ch!r}: MISSING")
        else:
            print(f"  {ch!r}: w={m['w']} h={m['h']} dx={m['dx']} dy={m['dy']} adv={m['advance']:.2f} "
                  f"ink={sum(1 for a in m['alpha'] if a > 32)}")
