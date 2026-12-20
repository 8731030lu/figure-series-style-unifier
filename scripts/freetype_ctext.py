#!/usr/bin/env python3
"""freetype_ctext.py — optional ctypes binding to the system FreeType library.

Used by render_svg_png.py's stdlib backend to draw real Unicode/CJK glyphs
without any Python third-party package: only the system FreeType shared
library is needed (often present via poppler/fontconfig/matplotlib installs).
If the library or face cannot be loaded, callers fall back to ttf_raster.py
(pure Python TrueType glyf parser) and finally to placeholder boxes.

Public API:
  find_freetype() -> path or None
  FreeTypeFont(font_path)  .glyph_mask(ch, size_px) -> mask dict or None
                           .family / .num_glyphs
Mask dict matches ttf_raster.TTFFont.glyph_mask:
  {"w","h","alpha" (bytes), "dx","dy","advance"}
"""
import ctypes
import ctypes.util
import os
import sys

c_long = ctypes.c_long
c_int = ctypes.c_int
c_uint = ctypes.c_uint
c_ushort = ctypes.c_ushort
c_ubyte = ctypes.c_ubyte
c_short = ctypes.c_short
c_void_p = ctypes.c_void_p
POINTER = ctypes.POINTER
byref = ctypes.byref

FT_LOAD_RENDER = 1 << 2
FT_PIXEL_MODE_GRAY = 2


class FT_Generic(ctypes.Structure):
    _fields_ = [("data", c_void_p), ("finalizer", c_void_p)]


class FT_Vector(ctypes.Structure):
    _fields_ = [("x", c_long), ("y", c_long)]


class FT_BBox(ctypes.Structure):
    _fields_ = [("xMin", c_long), ("yMin", c_long), ("xMax", c_long), ("yMax", c_long)]


class FT_Glyph_Metrics(ctypes.Structure):
    _fields_ = [("width", c_long), ("height", c_long),
                ("horiBearingX", c_long), ("horiBearingY", c_long),
                ("horiAdvance", c_long), ("vertBearingX", c_long),
                ("vertBearingY", c_long), ("vertAdvance", c_long)]


class FT_Bitmap(ctypes.Structure):
    _fields_ = [("rows", c_uint), ("width", c_uint), ("pitch", c_int),
                ("buffer", c_void_p), ("num_grays", c_ushort),
                ("pixel_mode", c_ubyte), ("palette_mode", c_ubyte),
                ("palette", c_void_p)]


class FT_GlyphSlotRec(ctypes.Structure):
    _fields_ = [("library", c_void_p), ("face", c_void_p), ("next", c_void_p),
                ("glyph_index", c_uint), ("generic", FT_Generic),
                ("metrics", FT_Glyph_Metrics),
                ("linearHoriAdvance", c_long), ("linearVertAdvance", c_long),
                ("advance", FT_Vector), ("format", c_uint),
                ("bitmap", FT_Bitmap), ("bitmap_left", c_int),
                ("bitmap_top", c_int)]


class FT_FaceRec(ctypes.Structure):
    _fields_ = [("num_faces", c_long), ("face_index", c_long),
                ("face_flags", c_long), ("style_flags", c_long),
                ("num_glyphs", c_long), ("family_name", ctypes.c_char_p),
                ("style_name", ctypes.c_char_p),
                ("num_fixed_sizes", c_int), ("available_sizes", c_void_p),
                ("num_charmaps", c_int), ("charmaps", c_void_p),
                ("generic", FT_Generic), ("bbox", FT_BBox),
                ("units_per_EM", c_ushort), ("ascender", c_short),
                ("descender", c_short), ("height", c_short),
                ("max_advance_width", c_short), ("max_advance_height", c_short),
                ("underline_position", c_short), ("underline_thickness", c_short),
                ("glyph", POINTER(FT_GlyphSlotRec)),
                ("size", c_void_p), ("charmap", c_void_p)]


def find_freetype():
    cands = []
    try:
        fl = ctypes.util.find_library("freetype")
        if fl:
            cands.append(fl)
    except Exception:
        pass
    cands += ["freetype.dll", "libfreetype.dll", "libfreetype.so.6", "libfreetype.so",
              "libfreetype.6.dylib", "libfreetype.dylib"]
    for c in cands:
        try:
            ctypes.CDLL(c)
            return c
        except OSError:
            continue
    return None


class FreeTypeFont:
    def __init__(self, font_path, lib_path=None):
        if not font_path or not os.path.exists(font_path):
            raise RuntimeError(f"font not found: {font_path}")
        lib_path = lib_path or find_freetype()
        if not lib_path:
            raise RuntimeError("FreeType library not found")
        self.lib_path = lib_path
        self.lib = ctypes.CDLL(lib_path)
        self._lib = c_void_p()
        if self.lib.FT_Init_FreeType(byref(self._lib)) != 0:
            raise RuntimeError("FT_Init_FreeType failed")
        self.lib.FT_New_Face.argtypes = [c_void_p, ctypes.c_char_p, c_long, POINTER(POINTER(FT_FaceRec))]
        self.lib.FT_New_Face.restype = c_int
        self.lib.FT_Done_Face.argtypes = [POINTER(FT_FaceRec)]
        self.lib.FT_Done_Face.restype = c_int
        self.lib.FT_Set_Pixel_Sizes.argtypes = [POINTER(FT_FaceRec), c_uint, c_uint]
        self.lib.FT_Set_Pixel_Sizes.restype = c_int
        self.lib.FT_Load_Char.argtypes = [POINTER(FT_FaceRec), ctypes.c_ulong, ctypes.c_int32]
        self.lib.FT_Load_Char.restype = c_int
        self.lib.FT_Get_Char_Index.argtypes = [POINTER(FT_FaceRec), ctypes.c_ulong]
        self.lib.FT_Get_Char_Index.restype = c_uint
        self.face = POINTER(FT_FaceRec)()
        rc = self.lib.FT_New_Face(self._lib, str(font_path).encode("utf-8"), 0, byref(self.face))
        if rc != 0:
            raise RuntimeError(f"FT_New_Face failed ({rc}) for {font_path}")
        self.family = (self.face.contents.family_name or b"").decode("utf-8", "replace")
        self.num_glyphs = int(self.face.contents.num_glyphs)
        self._size = None
        self._cache = {}
        self._missing_cache = {}

    def _set_size(self, size_px):
        sz = max(1, int(round(float(size_px))))
        if self._size != sz:
            if self.lib.FT_Set_Pixel_Sizes(self.face, 0, sz) != 0:
                raise RuntimeError("FT_Set_Pixel_Sizes failed")
            self._size = sz
        return sz

    def glyph_mask(self, ch, size_px):
        key = (ch, round(float(size_px), 1))
        if key in self._cache:
            return self._cache[key]
        cp = ord(ch)
        if key not in self._missing_cache:
            idx = self.lib.FT_Get_Char_Index(self.face, cp)
            self._missing_cache[key] = (idx == 0 and ch not in (" ", "\u00a0"))
        if self._missing_cache[key]:
            self._cache[key] = None
            return None
        self._set_size(size_px)
        rc = self.lib.FT_Load_Char(self.face, cp, FT_LOAD_RENDER)
        if rc != 0:
            self._cache[key] = None
            return None
        slot = self.face.contents.glyph
        if not slot:
            self._cache[key] = None
            return None
        s = slot.contents
        bm = s.bitmap
        w = int(bm.width)
        h = int(bm.rows)
        pitch = int(bm.pitch)
        alpha = b""
        if w > 0 and h > 0 and bm.buffer:
            raw = ctypes.string_at(bm.buffer, pitch * h)
            if pitch == w:
                alpha = raw
            elif pitch > 0:
                alpha = b"".join(raw[y * pitch:y * pitch + w] for y in range(h))
            else:
                alpha = b"".join(raw[y * (-pitch):y * (-pitch) + w] for y in range(h))
            if bm.pixel_mode != FT_PIXEL_MODE_GRAY:
                # convert monochrome/other modes to 0/255
                if bm.pixel_mode == 1:  # MONO
                    out = bytearray(w * h)
                    for y in range(h):
                        row = raw[y * abs(pitch):(y + 1) * abs(pitch)]
                        for x in range(w):
                            if x // 8 < len(row) and (row[x // 8] & (0x80 >> (x % 8))):
                                out[y * w + x] = 255
                    alpha = bytes(out)
                else:
                    alpha = bytes(255 if a else 0 for a in alpha)
        adv = s.advance.x / 64.0
        res = {"w": w, "h": h, "alpha": alpha,
               "dx": int(s.bitmap_left), "dy": -int(s.bitmap_top),
               "advance": float(adv)}
        self._cache[key] = res
        return res


if __name__ == "__main__":
    import json
    if len(sys.argv) < 3:
        print("usage: freetype_ctext.py <font.ttf> <text> [size_px]")
        sys.exit(2)
    font = FreeTypeFont(sys.argv[1])
    text = sys.argv[2]
    size = float(sys.argv[3]) if len(sys.argv) > 3 else 24.0
    print(json.dumps({"lib": font.lib_path, "family": font.family, "glyphs": font.num_glyphs},
                     ensure_ascii=False))
    for ch in text:
        m = font.glyph_mask(ch, size)
        if m is None:
            print(f"  {ch!r}: MISSING")
        else:
            print(f"  ch U+{ord(ch):04X}: w={m['w']} h={m['h']} dx={m['dx']} dy={m['dy']} "
                  f"adv={m['advance']:.2f} ink={sum(1 for a in m['alpha'] if a > 32)}")
