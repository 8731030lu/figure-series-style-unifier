#!/usr/bin/env python3
"""build_style_config.py <case.json> <template.json> <out_style_config.json> [style_json]

v3.2: merge unified style rules onto the template defaults with a full
AUDITABLE coverage ledger.

Priority (high -> low): inputs/series/style.json  >  case.json style blocks  >  template.

Every leaf of style.json is classified and recorded in out["coverage"]:
    {"source": "style_json"|"case", "path": "palette.primary", "value": "#...",
     "status": "mapped"|"UNMAPPED", "mapped_to": "palette.primary", "confidence": 1.0}
Unmapped leaves are kept in out["style_extra"] and printed as "UNMAPPED ...".

Also writes:
  - out["constraints"]: canonical list of concrete constraints applied;
  - out["style_strict_palette"] / ["style_strict_font"] /
    ["style_strict_stroke_width"] / ["style_strict_rx"]: constraint values derived
    ONLY from style.json (used by verify_figures.py C12 conformance check);
  - out["source_style"]: raw style.json; out["color_map"]: explicit old->new HEX map.

Tolerant to schema variation: named roles EN/ZH, palette lists, nested
object_rules, rgb()/rgba()/3-digit/8-digit/named colours, numeric strings,
boolean strings, font dicts/lists, per-object rule blocks.

Stdlib only.
"""
import copy
import json
import re
import sys

NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "blue": "#0000ff",
    "green": "#008000", "gray": "#808080", "grey": "#808080", "orange": "#ffa500",
    "purple": "#800080", "yellow": "#ffff00", "navy": "#000080", "teal": "#008080",
}
HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
RGB_RE = re.compile(r"^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+[\d.]+)?\s*\)$")
MERGE_KEYS = {"palette", "typography", "stroke", "object_rules", "layout",
              "asset_registry", "consistency_locks"}

PALETTE_KEYS = ("palette", "colors", "colour", "color_palette", "palette_hex", "配色", "色板", "颜色")
FONT_KEYS = ("font", "typography", "typeface", "字体", "字族")
RULES_KEYS = ("object_rules", "objectrules", "object_rules_config", "object_styles",
              "object_style", "object_drawing", "object_visual", "画法", "对象样式")
LAYOUT_KEYS = ("layout", "布局")
ASSET_KEYS = ("asset_registry", "assets", "asset", "素材")
CONSISTENCY_KEYS = ("consistency", "locks", "约束", "一致性")

# Only fields that the restyle/verify pipeline actually consumes may be marked
# "mapped" inside object_rules; anything else becomes UNMAPPED (handled through
# unmapped_resolution / custom_rules) so no rule is silently dropped.
RULE_FILL_KEYS = {"fill", "color", "background", "底色", "fill_color", "fillcolor",
                  "bg", "bg_color", "surface", "填充", "填充色"}
RULE_STROKE_KEYS = {"stroke", "border", "outline", "描边", "stroke_color", "strokecolor",
                    "border_color", "border_color_hex", "描边色"}
RULE_RX_KEYS = {"rx", "ry", "radius", "corner_radius", "rounded", "圆角"}
RULE_SW_KEYS = {"stroke_width", "stroke-width", "width", "line_width", "linewidth", "线宽"}
RULE_BOOL_KEYS = {"shadow", "gradient", "3d", "阴影", "渐变", "drop_shadow",
                  "box_shadow", "linear_gradient"}
RULE_STR_KEYS = {"style", "arrowhead", "render", "shape"}


def norm_hex(v):
    if not isinstance(v, str):
        return None
    s = v.strip().lower()
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    if HEX_RE.match(s):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        elif len(h) == 8:
            h = h[:6]
        return "#" + h
    m = RGB_RE.match(s)
    if m:
        return "#" + "".join(f"{min(255, int(g)):02x}" for g in m.groups())
    return None


def norm_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "yes", "1", "on", "是"):
            return True
        if s in ("false", "no", "0", "off", "否"):
            return False
    if isinstance(v, (int, float)):
        return bool(v)
    return None


def to_float(v):
    try:
        return float(str(v).strip().rstrip("px").rstrip("pt"))
    except (TypeError, ValueError):
        return None


def deep_merge(base, extra):
    if isinstance(base, dict) and isinstance(extra, dict):
        out = dict(base)
        for k, v in extra.items():
            out[k] = deep_merge(out.get(k), v) if k in out else v
        return out
    return extra


def find_in(obj, keys, acc):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if any(kk in kl for kk in keys):
                acc.append((k, v))
            find_in(v, keys, acc)
    elif isinstance(obj, list):
        for v in obj:
            find_in(v, keys, acc)


def canonical_role(key):
    kl = str(key).lower()
    if any(x in kl for x in ("background", "bg", "背景")):
        return "palette", "background"
    if any(x in kl for x in ("circle", "椭圆", "圆")) and any(x in kl for x in ("stroke", "border", "outline", "描边")):
        return "object_colors", "circle_stroke"
    if any(x in kl for x in ("circle", "椭圆")):
        return "object_colors", "circle"
    if any(x in kl for x in ("box", "node", "card", "surface", "panel", "rect", "框", "节点")) or \
            kl in ("fill", "底色", "填充", "填充色"):
        if any(x in kl for x in ("stroke", "border", "outline", "描边")):
            return "object_colors", "box_stroke"
        return "object_colors", "box"
    if any(x in kl for x in ("arrow", "connector", "edge", "箭头", "连线")):
        return "object_colors", "arrow"
    if any(x in kl for x in ("text", "foreground", "fg", "ink", "文字")):
        return "text", None
    if any(x in kl for x in ("accent", "highlight", "强调")):
        return "palette", "accent"
    if any(x in kl for x in ("secondary", "sub", "辅")):
        return "palette", "secondary"
    if any(x in kl for x in ("primary", "main", "主")):
        return "palette", "primary"
    if any(x in kl for x in ("muted", "gray", "grey", "neutral", "次要")):
        return "palette", "muted"
    if any(x in kl for x in ("stroke", "border", "outline", "描边")):
        return "object_colors", "box_stroke"
    return None, None


class Normalizer:
    def __init__(self, out):
        self.out = out
        self.coverage = []
        self.mapped_targets = set()
        self.palette_from_style = False
        self.style_hexes = set()
        self.source = "case"
        self.color_map = {}

    # ---------- audit helpers ----------
    def cov(self, path, value, target=None, status="mapped", confidence=1.0):
        p = ".".join(str(x) for x in path)
        item = {"source": self.source, "path": p, "value": value, "status": status,
                "mapped_to": target, "confidence": confidence}
        self.coverage.append(item)
        if status == "mapped" and target:
            self.mapped_targets.add(target)
        return item

    def unmapped(self, path, value):
        p = ".".join(str(x) for x in path)
        self.out.setdefault("style_extra", {})[p] = value
        self.cov(path, value, None, "UNMAPPED", 0.0)

    def unmapped_tree(self, path, value):
        """Record every leaf under an object-specific block as UNMAPPED so it is
        translated into a scoped custom_rule instead of mutating global object_rules."""
        if isinstance(value, dict):
            for kk, vv in value.items():
                self.unmapped_tree(path + [kk], vv)
        elif isinstance(value, list) and all(isinstance(x, (dict, list)) for x in value) and value:
            for i, vv in enumerate(value):
                self.unmapped_tree(path + [i], vv)
        else:
            self.unmapped(path, value)

    # ---------- destination writers ----------
    def set_role_color(self, target, sub, hexv, path, confidence=1.0):
        if target == "palette" and sub:
            self.out.setdefault("palette", {})[sub] = hexv
            self.cov(path, hexv, f"palette.{sub}", "mapped", confidence)
        elif target == "object_colors" and sub:
            self.out.setdefault("palette", {}).setdefault("object_colors", {})[sub] = hexv
            self.cov(path, hexv, f"palette.object_colors.{sub}", "mapped", confidence)
        elif target == "text":
            self.out.setdefault("typography", {})["text_fill"] = hexv
            self.out.setdefault("palette", {})["text"] = hexv
            self.cov(path, hexv, "typography.text_fill", "mapped", confidence)
        else:
            return False
        self.palette_from_style = True
        self.style_hexes.add(hexv)
        return True

    def apply_palette(self, block, path):
        pal = self.out.setdefault("palette", {})
        if isinstance(block, list):
            hexes = [norm_hex(x) for x in block if norm_hex(x)]
            if hexes:
                pal["style_palette"] = hexes
                for i, h in enumerate(hexes):
                    self.style_hexes.add(h)
                    self.cov(path + [i], h, f"palette.style_palette[{i}]", "mapped", 0.9)
                self.palette_from_style = True

                def lum(h):
                    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
                    return 0.299 * r + 0.587 * g + 0.114 * b

                darkest = min(hexes, key=lum)
                if lum(darkest) < 130:
                    self.out.setdefault("typography", {})["text_fill"] = darkest
                    pal["text"] = darkest
                pal["primary"] = hexes[0]
                pal["secondary"] = hexes[1] if len(hexes) > 1 else hexes[0]
                pal["accent"] = hexes[2] if len(hexes) > 2 else hexes[-1]
                if len(hexes) > 3:
                    pal["muted"] = hexes[3]
                oc = pal.setdefault("object_colors", {})
                oc["box"] = "#FFFFFF"
                oc["box_stroke"] = hexes[0]
                oc["circle"] = hexes[1] if len(hexes) > 1 else "#FFFFFF"
                oc["circle_stroke"] = hexes[0]
                oc["arrow"] = hexes[2] if len(hexes) > 2 else hexes[-1]
                oc["icon_fill"] = hexes[1] if len(hexes) > 1 else hexes[0]
                oc["icon_stroke"] = hexes[0]
            return
        if not isinstance(block, dict):
            self.unmapped(path, block)
            return
        for k, v in block.items():
            cpath = path + [k]
            if isinstance(v, str):
                h = norm_hex(v)
                if h:
                    target, sub = canonical_role(k)
                    if self.set_role_color(target, sub, h, cpath):
                        continue
                    # unknown named palette colour: keep it, low confidence
                    pal[k] = h
                    self.style_hexes.add(h)
                    self.palette_from_style = True
                    self.cov(cpath, v, f"palette.{k}", "mapped", 0.5)
                    continue
                self.unmapped(cpath, v)
            elif isinstance(v, dict):
                if k.lower() in ("object_colors", "objects", "object", "对象色"):
                    self.apply_palette(v, cpath)
                else:
                    # e.g. {"primary": {"hex": "#..."}} or nested role dict
                    found = False
                    for kk in ("hex", "color", "value", "fill", "stroke"):
                        if isinstance(v.get(kk), str) and norm_hex(v[kk]):
                            h = norm_hex(v[kk])
                            target, sub = canonical_role(k)
                            if self.set_role_color(target, sub, h, cpath + [kk]):
                                found = True
                                break
                    if not found:
                        self.apply_palette(v, cpath)
            elif isinstance(v, list):
                self.apply_palette(v, cpath)
            else:
                self.unmapped(cpath, v)

    def apply_font(self, block, path):
        typ = self.out.setdefault("typography", {})
        if isinstance(block, str):
            typ["family"] = block
            self.cov(path, block, "typography.family")
            return
        if isinstance(block, list):
            fams = [str(x) for x in block if isinstance(x, str)]
            if fams:
                typ["family"] = ", ".join(fams)
                self.cov(path, block, "typography.family")
            else:
                self.unmapped(path, block)
            return
        if isinstance(block, dict):
            for k, v in block.items():
                cpath = path + [k]
                kl = k.lower()
                if any(t in kl for t in ("family", "name", "font", "字族", "字体")):
                    if isinstance(v, str):
                        typ["family"] = v
                        self.cov(cpath, v, "typography.family")
                        continue
                    if isinstance(v, list) and all(isinstance(x, str) for x in v) and v:
                        typ["family"] = ", ".join(v)
                        self.cov(cpath, v, "typography.family")
                        continue
                if any(t in kl for t in ("size", "pt", "字号")) and isinstance(v, (int, float, str)):
                    fv = to_float(v)
                    key = "label_size_pt"
                    if "title" in kl or "标题" in kl:
                        key = "title_size_pt"
                    elif "annot" in kl or "注释" in kl or "caption" in kl:
                        key = "annotation_size_pt"
                    if fv is not None:
                        typ[key] = fv
                        self.cov(cpath, v, f"typography.{key}")
                    else:
                        typ[k] = v
                        self.cov(cpath, v, f"typography.{k}", "mapped", 0.7)
                elif any(t in kl for t in ("weight", "weight", "粗细")) and isinstance(v, str):
                    key = "title_weight" if ("title" in kl or "标题" in kl) else "label_weight"
                    typ[key] = v
                    self.cov(cpath, v, f"typography.{key}")
                elif any(t in kl for t in ("color", "fill", "颜色")) and norm_hex(v):
                    h = norm_hex(v)
                    typ["text_fill"] = h
                    self.out.setdefault("palette", {})["text"] = h
                    self.style_hexes.add(h)
                    self.palette_from_style = True
                    self.cov(cpath, v, "typography.text_fill")
                elif isinstance(v, str):
                    typ[k] = v
                    self.cov(cpath, v, f"typography.{k}", "mapped", 0.6)
                else:
                    self.unmapped(cpath, v)
            return
        self.unmapped(path, block)

    def apply_object_block(self, key, block, path):
        """A per-object rule dict, e.g. {"box": {"fill":..,"stroke":..,"rx":..}}."""
        target, sub = canonical_role(key)
        cls = None
        kl = key.lower()
        if target == "object_colors" and sub in ("box", "box_stroke"):
            cls = "box"
        elif target == "object_colors" and sub in ("circle", "circle_stroke"):
            cls = "circle"
        elif target == "object_colors" and sub == "arrow":
            cls = "arrow"
        elif any(t in kl for t in ("icon", "asset", "素材", "图标")):
            cls = "icon"

        if isinstance(block, str) and norm_hex(block) and target == "object_colors":
            self.set_role_color("object_colors", sub, norm_hex(block), path)
            return
        if not isinstance(block, dict):
            self.unmapped(path, block)
            return

        rules = self.out.setdefault("object_rules", {})
        if cls is None:
            # Unknown object class: restyle cannot consume it -> UNMAPPED (audited)
            self.unmapped(path, block)
            return
        cr = rules.setdefault(cls, {})
        for k, v in block.items():
            cpath = path + [k]
            kl = k.lower()
            h = norm_hex(v)
            if h and kl in RULE_FILL_KEYS:
                cr[k] = h
                self.palette_from_style = True
                self.style_hexes.add(h)
                self._sync_rule_to_palette(cls, "fill", h)
                self.cov(cpath, v, f"object_rules.{cls}.{k}")
            elif h and kl in RULE_STROKE_KEYS:
                cr[k] = h
                self.palette_from_style = True
                self.style_hexes.add(h)
                self._sync_rule_to_palette(cls, "stroke", h)
                self.cov(cpath, v, f"object_rules.{cls}.{k}")
            elif kl in RULE_RX_KEYS and to_float(v) is not None:
                cr["rx"] = to_float(v)
                self.cov(cpath, v, f"object_rules.{cls}.rx")
            elif kl in RULE_SW_KEYS and to_float(v) is not None:
                cr["stroke_width"] = to_float(v)
                self.cov(cpath, v, f"object_rules.{cls}.stroke_width")
            elif kl in RULE_BOOL_KEYS and norm_bool(v) is not None:
                cr[kl] = norm_bool(v)
                self.cov(cpath, v, f"object_rules.{cls}.{kl}")
            elif kl in RULE_STR_KEYS and isinstance(v, str):
                cr[kl] = v
                self.cov(cpath, v, f"object_rules.{cls}.{kl}", "mapped", 0.8)
            else:
                # unsupported sub-field (e.g. dash pattern, notes): expose as UNMAPPED
                self.cov(cpath, v, None, "UNMAPPED", 0.0)
                self.out.setdefault("style_extra", {})[".".join(map(str, cpath))] = v

    def _sync_rule_to_palette(self, cls, kind, h):
        oc = self.out.setdefault("palette", {}).setdefault("object_colors", {})
        if cls == "box":
            oc["box" if kind == "fill" else "box_stroke"] = h
        elif cls == "circle":
            oc["circle" if kind == "fill" else "circle_stroke"] = h
        elif cls == "arrow" and kind == "stroke":
            oc["arrow"] = h
        elif cls == "icon":
            oc["icon_fill" if kind == "fill" else "icon_stroke"] = h

    def apply_rules_dict(self, block, path):
        if not isinstance(block, dict):
            self.unmapped(path, block)
            return
        for k, v in block.items():
            cpath = path + [k]
            kl = k.lower()
            if isinstance(v, dict):
                # direct canonical block keys inside object_rules
                if kl in ("box", "circle", "arrow", "icon", "line", "connector", "arrowhead", "node", "rect"):
                    self.apply_object_block(k, v, cpath)
                else:
                    self.apply_object_block(k, v, cpath)
            elif isinstance(v, list):
                self.out.setdefault("object_rules", {})[k] = v
                for i, vv in enumerate(v):
                    self.cov(cpath + [i], vv, f"object_rules.{k}[{i}]", "mapped", 0.6)
            else:
                self.out.setdefault("object_rules", {})[k] = v
                self.cov(cpath, v, f"object_rules.{k}", "mapped", 0.7)

    def apply_asset_registry(self, block, path):
        if not isinstance(block, dict):
            self.out.setdefault("style_extra", {})[".".join(map(str, path))] = block
            self.cov(path, block, None, "UNMAPPED", 0.0)
            return
        reg = self.out.setdefault("asset_registry", {})
        for k, v in block.items():
            cpath = path + [k]
            if isinstance(v, dict):
                reg[k] = deep_merge(reg.get(k, {}), v)
                for kk, vv in v.items():
                    self.cov(cpath + [kk], vv, f"asset_registry.{k}.{kk}", "mapped", 0.9)
            elif isinstance(v, str):
                reg.setdefault(k, {})["source_file"] = v
                self.cov(cpath, v, f"asset_registry.{k}.source_file", "mapped", 0.8)
            else:
                self.cov(cpath, v, f"asset_registry.{k}", "mapped", 0.5)

    def apply_dict(self, node, path):
        # explicit old->new HEX map?
        if node and all(isinstance(k, str) and norm_hex(k) and isinstance(v, str) and norm_hex(v)
                        for k, v in node.items()):
            for k, v in node.items():
                self.color_map[norm_hex(k)] = norm_hex(v)
                self.cov(path + [k], v, "color_map", "mapped", 1.0)
            return

        for k, v in node.items():
            kl = k.lower()
            cpath = path + [k]

            # object-specific blocks are scoped overrides, never global object_rules
            if any(t in kl for t in ("object_specific", "objectspecific", "object-specific",
                                     "per_object", "per-object", "object_override",
                                     "objectoverride", "对象专属", "特定对象", "对象个别")):
                self.unmapped_tree(cpath, v)
                continue

            if any(t in kl for t in ("color_map", "colour_map", "recolor_map", "colors_map",
                                     "颜色映射", "替换色")) and isinstance(v, dict):
                if v and all(isinstance(kk, str) and norm_hex(kk) and isinstance(vv, str) and norm_hex(vv)
                             for kk, vv in v.items()):
                    for kk, vv in v.items():
                        self.color_map[norm_hex(kk)] = norm_hex(vv)
                        self.cov(cpath + [kk], vv, "color_map", "mapped", 1.0)
                else:
                    self.unmapped(cpath, v)
                continue

            if any(tok == kl or tok in kl for tok in PALETTE_KEYS) and not any(
                    tok in kl for tok in ("font", "字体", "layout", "布局", "asset", "素材")):
                if isinstance(v, (dict, list)):
                    self.apply_palette(v, cpath)
                    continue
            if any(t in kl for t in FONT_KEYS):
                self.apply_font(v, cpath)
                continue
            if any(t in kl for t in ("stroke", "line", "线")) and any(
                    t in kl for t in ("width", "thick", "粗细", "线宽", "宽")):
                fv = to_float(v)
                if fv is not None:
                    self.out.setdefault("stroke", {})["width"] = fv
                    self.cov(cpath, v, "stroke.width")
                    continue
            if kl in ("stroke", "line", "lines") and isinstance(v, dict):
                self.out["stroke"] = deep_merge(self.out.get("stroke", {}), v)
                for kk, vv in v.items():
                    kl2 = kk.lower()
                    if any(t in kl2 for t in ("width", "thick", "粗细", "线宽")) and to_float(vv) is not None:
                        fv = to_float(vv)
                        self.out["stroke"]["width"] = fv
                        if kk != "width":
                            self.out["stroke"][kk] = fv
                        self.cov(cpath + [kk], vv, "stroke.width")
                        continue
                    if norm_hex(vv) and kl2 in ("color", "colour", "颜色"):
                        self.style_hexes.add(norm_hex(vv))
                        self.palette_from_style = True
                    self.cov(cpath + [kk], vv, f"stroke.{kk}", "mapped", 0.9)
                continue
            if any(t in kl for t in ("radius", "rx", "corner", "圆角")):
                fv = to_float(v)
                if fv is not None:
                    self.out.setdefault("object_rules", {}).setdefault("box", {})["rx"] = fv
                    self.out["object_rules"].setdefault("circle", {})["rx"] = fv
                    self.cov(cpath, v, "object_rules.box.rx")
                    continue
            if any(t in kl for t in ("shadow", "gradient", "3d", "阴影", "渐变")) and norm_bool(v) is not None:
                b = norm_bool(v)
                for cls in ("box", "circle", "icon"):
                    self.out.setdefault("object_rules", {}).setdefault(cls, {})[kl.replace("阴影", "shadow").replace("渐变", "gradient")] = b
                self.cov(cpath, v, f"object_rules.*.{kl}")
                continue
            if any(t in kl for t in RULES_KEYS):
                if isinstance(v, dict):
                    self.apply_rules_dict(v, cpath)
                    continue
            if any(t in kl for t in LAYOUT_KEYS) and isinstance(v, dict):
                self.out["layout"] = deep_merge(self.out.get("layout", {}), v)
                for kk, vv in v.items():
                    self.cov(cpath + [kk], vv, f"layout.{kk}", "mapped", 0.9)
                continue
            if any(t in kl for t in ASSET_KEYS) and isinstance(v, dict):
                self.apply_asset_registry(v, cpath)
                continue
            if any(t in kl for t in CONSISTENCY_KEYS):
                if isinstance(v, list):
                    self.out["consistency_locks"] = list(v)
                    for i, vv in enumerate(v):
                        self.cov(cpath + [i], vv, f"consistency_locks[{i}]", "mapped", 0.8)
                elif isinstance(v, dict):
                    self.out["consistency_locks"] = dict(v)
                    for kk, vv in v.items():
                        self.cov(cpath + [kk], vv, f"consistency_locks.{kk}", "mapped", 0.8)
                elif isinstance(v, str):
                    self.out.setdefault("consistency_locks", [])
                    self.cov(cpath, v, None, "UNMAPPED", 0.0)
                    self.out.setdefault("style_extra", {})[".".join(map(str, cpath))] = v
                continue

            # generic nested containers
            if isinstance(v, dict):
                # object-class style dict such as {"box": {"fill":...}} at top level
                target, sub = canonical_role(k)
                if (target == "object_colors") or any(t in kl for t in ("icon", "asset", "素材", "图标", "arrow", "arrowhead")):
                    self.apply_object_block(k, v, cpath)
                    continue
                # recurse to find nested recognized rules
                before = len(self.coverage)
                self.apply_dict(v, cpath)
                if len(self.coverage) == before:
                    self.unmapped(cpath, v)
                continue
            if isinstance(v, list):
                hexes = [norm_hex(x) for x in v]
                if hexes and all(hexes):
                    self.apply_palette(v, cpath)
                    continue
                if all(isinstance(x, dict) for x in v) and v:
                    for i, x in enumerate(v):
                        self.apply_dict(x, cpath + [i])
                    continue
                if any(t in kl for t in FONT_KEYS):
                    self.apply_font(v, cpath)
                    continue
                if any(t in kl for t in CONSISTENCY_KEYS):
                    self.out["consistency_locks"] = list(v)
                    for i, vv in enumerate(v):
                        self.cov(cpath + [i], vv, f"consistency_locks[{i}]", "mapped", 0.8)
                    continue
                self.unmapped(cpath, v)
                continue

            # scalar dispatch
            h = norm_hex(v)
            target, sub = canonical_role(k)
            if h and target:
                if self.set_role_color(target, sub, h, cpath):
                    continue
            if any(t in kl for t in ("font", "字体", "字族", "typeface")) and isinstance(v, str):
                self.out.setdefault("typography", {})["family"] = v
                self.cov(cpath, v, "typography.family")
                continue
            if isinstance(v, str) and any(t in kl for t in ("color", "colour", "fill", "stroke", "hex", "色")):
                if h:
                    if not (h and target):
                        # known colour word but unknown role: attach via apply_palette single role
                        self.apply_palette({k: v}, cpath[:-1])
                    continue
            self.unmapped(cpath, v)

    # ---------- post-processing ----------
    def finalize(self, style_json_present):
        out = self.out
        pal = out.setdefault("palette", {})
        oc = pal.setdefault("object_colors", {})
        rules = out.setdefault("object_rules", {})
        typ = out.setdefault("typography", {})
        stroke = out.setdefault("stroke", {})

        # 1) synchronize palette object_colors <-> object_rules (style-mapped side wins)
        pairs = [
            (("palette.object_colors.box", "palette.object_colors.box_fill"), "object_rules.box.fill", "box", "fill"),
            (("palette.object_colors.box_stroke",), "object_rules.box.stroke", "box", "stroke"),
            (("palette.object_colors.circle",), "object_rules.circle.fill", "circle", "fill"),
            (("palette.object_colors.circle_stroke",), "object_rules.circle.stroke", "circle", "stroke"),
            (("palette.object_colors.arrow",), "object_rules.arrow.stroke", "arrow", "stroke"),
            (("palette.object_colors.icon_fill",), "object_rules.icon.fill", "icon", "fill"),
            (("palette.object_colors.icon_stroke",), "object_rules.icon.stroke", "icon", "stroke"),
        ]
        for pal_keys, rule_key, cls, kind in pairs:
            pal_has = any(k in self.mapped_targets for k in pal_keys)
            rule_has = rule_key in self.mapped_targets
            if pal_has and not rule_has:
                h = None
                for k in pal_keys:
                    sub = k.split(".")[-1]
                    if sub in oc:
                        h = oc[sub]
                        break
                if h:
                    rules.setdefault(cls, {})[kind] = h
                    self.mapped_targets.add(rule_key)
            elif rule_has and not pal_has:
                h = rules.get(cls, {}).get(kind)
                if h:
                    sub = "box" if (cls == "box" and kind == "fill") else \
                          "box_stroke" if cls == "box" else \
                          "circle" if (cls == "circle" and kind == "fill") else \
                          "circle_stroke" if cls == "circle" else \
                          "arrow" if cls == "arrow" else \
                          "icon_fill" if (cls == "icon" and kind == "fill") else "icon_stroke"
                    oc[sub] = h
                    self.mapped_targets.add(f"palette.object_colors.{sub}")

        # object_rules stroke widths -> stroke.width
        widths = []
        for cls in ("box", "circle", "arrow"):
            r = rules.get(cls)
            if isinstance(r, dict) and r.get("stroke_width") is not None:
                widths.append(r["stroke_width"])
        if widths and "stroke.width" not in self.mapped_targets:
            stroke["width"] = widths[0]
        elif "stroke.width" in self.mapped_targets and stroke.get("width") is not None:
            for cls in ("box", "circle", "arrow"):
                if isinstance(rules.get(cls), dict):
                    rules[cls]["stroke_width"] = stroke["width"]

        # icon / box rx from box rx when not separately set
        try:
            rx_val = float(rules.get("box", {}).get("rx")) if rules.get("box", {}).get("rx") is not None else None
        except (TypeError, ValueError):
            rx_val = None
        if rx_val is not None:
            for cls in ("box", "circle"):
                r = rules.setdefault(cls, {})
                if r.get("rx") is None:
                    r["rx"] = rx_val

        # 2) if style.json supplied palette info, derive un-mapped roles from it
        if self.palette_from_style:
            primary = pal.get("primary") if "palette.primary" in self.mapped_targets else None
            secondary = pal.get("secondary") if "palette.secondary" in self.mapped_targets else None
            accent = pal.get("accent") if "palette.accent" in self.mapped_targets else None
            text_c = pal.get("text") if "typography.text_fill" in self.mapped_targets else None
            base_stroke = oc.get("box_stroke") if "palette.object_colors.box_stroke" in self.mapped_targets else None
            base_stroke = base_stroke or primary or next(iter(sorted(self.style_hexes)), "#1A1A1A")
            if "palette.object_colors.box_stroke" not in self.mapped_targets:
                oc["box_stroke"] = base_stroke
            if "palette.object_colors.circle_stroke" not in self.mapped_targets:
                oc["circle_stroke"] = base_stroke
            if "palette.object_colors.box" not in self.mapped_targets and "object_rules.box.fill" not in self.mapped_targets:
                oc["box"] = "#FFFFFF"
            if "palette.object_colors.circle" not in self.mapped_targets:
                oc["circle"] = secondary or "#FFFFFF"
            if "palette.object_colors.arrow" not in self.mapped_targets:
                oc["arrow"] = accent or secondary or base_stroke
            if "palette.object_colors.icon_fill" not in self.mapped_targets:
                oc["icon_fill"] = secondary or primary or base_stroke
            if "palette.object_colors.icon_stroke" not in self.mapped_targets:
                oc["icon_stroke"] = base_stroke
            if "typography.text_fill" not in self.mapped_targets:
                if text_c:
                    typ["text_fill"] = text_c
                else:
                    dark = min(self.style_hexes, key=lambda h: 0.299 * int(h[1:3], 16) + 0.587 * int(h[3:5], 16) + 0.114 * int(h[5:7], 16)) if self.style_hexes else "#1A1A1A"
                    lum = 0.299 * int(dark[1:3], 16) + 0.587 * int(dark[3:5], 16) + 0.114 * int(dark[5:7], 16)
                    typ["text_fill"] = dark if lum < 130 else "#1A1A1A"
            pal["text"] = typ.get("text_fill", "#1A1A1A")
            # mirror derived roles into object_rules
            if isinstance(rules.get("box"), dict):
                rules["box"]["fill"] = oc.get("box", rules["box"].get("fill", "#FFFFFF"))
                rules["box"]["stroke"] = oc.get("box_stroke", rules["box"].get("stroke"))
            if isinstance(rules.get("circle"), dict):
                rules["circle"]["fill"] = oc.get("circle", rules["circle"].get("fill"))
                rules["circle"]["stroke"] = oc.get("circle_stroke", rules["circle"].get("stroke"))
            if isinstance(rules.get("arrow"), dict):
                rules["arrow"]["stroke"] = oc.get("arrow", rules["arrow"].get("stroke"))
            if isinstance(rules.get("icon"), dict):
                rules["icon"]["fill"] = oc.get("icon_fill", rules["icon"].get("fill"))
                rules["icon"]["stroke"] = oc.get("icon_stroke", rules["icon"].get("stroke"))

        # 3) constraints + strict values for verify C12
        constraints = []
        for item in self.coverage:
            if item["status"] != "mapped":
                continue
            t = item["mapped_to"]
            if not t:
                continue
            if t.startswith("palette.") or t.startswith("object_rules.") or t == "typography.text_fill":
                if norm_hex(item["value"]):
                    constraints.append({"type": "color", "target": t, "value": norm_hex(item["value"])})
            elif t == "typography.family":
                constraints.append({"type": "font_family", "target": t, "value": item["value"]})
            elif t == "stroke.width":
                fv = to_float(item["value"])
                if fv is not None:
                    constraints.append({"type": "stroke_width", "target": t, "value": fv})
            elif t.endswith(".rx"):
                fv = to_float(item["value"])
                if fv is not None:
                    constraints.append({"type": "rx", "target": t, "value": fv})
            elif any(k in t for k in ("shadow", "gradient")):
                constraints.append({"type": "boolean", "target": t, "value": norm_bool(item["value"])})
        out["constraints"] = constraints
        out["coverage"] = self.coverage

        # custom_rules layer + unmapped_resolution skeleton (audit closure)
        out.setdefault("custom_rules", [])
        resolution = []
        for item in self.coverage:
            if item["status"] == "mapped":
                continue
            value = item["value"]
            key = item["path"].split(".")[-1]
            sug = {"suggested_target": None, "suggested_value": None, "confidence": 0.0, "reason": ""}
            h = norm_hex(value)
            if h:
                target, sub = canonical_role(key)
                if target == "palette" and sub:
                    sug.update(suggested_target=f"palette.{sub}", suggested_value=h, confidence=0.8,
                               reason="value is a colour; key maps to palette role")
                elif target == "object_colors" and sub:
                    sug.update(suggested_target=f"palette.object_colors.{sub}", suggested_value=h,
                               confidence=0.8, reason="value is a colour; key maps to object role")
                elif target == "text":
                    sug.update(suggested_target="typography.text_fill", suggested_value=h,
                               confidence=0.8, reason="value is a colour; key suggests text colour")
                elif any(t in key.lower() for t in ("color", "colour", "fill", "stroke", "色")):
                    sug.update(suggested_target="palette.muted", suggested_value=h, confidence=0.35,
                               reason="value is a colour but role unclear; review custom_rules/palette")
            else:
                fv = to_float(value)
                b = norm_bool(value)
                kl = key.lower()
                if fv is not None:
                    if any(t in kl for t in ("width", "thick", "线宽", "粗细")):
                        sug.update(suggested_target="stroke.width", suggested_value=fv, confidence=0.7,
                                   reason="numeric value; key suggests stroke width")
                    elif any(t in kl for t in ("radius", "rx", "圆角")):
                        sug.update(suggested_target="object_rules.box.rx", suggested_value=fv, confidence=0.7,
                                   reason="numeric value; key suggests corner radius")
                    elif any(t in kl for t in ("size", "字号", "pt")):
                        sug.update(suggested_target="typography.label_size_pt", suggested_value=fv, confidence=0.5,
                                   reason="numeric value; key suggests font size")
                elif b is not None and any(t in kl for t in ("shadow", "gradient", "3d", "阴影", "渐变")):
                    sug.update(suggested_target="object_rules.box.shadow" if "shadow" in kl or "阴影" in key else
                               "object_rules.box.gradient", suggested_value=b, confidence=0.7,
                               reason="boolean value; key suggests shadow/gradient switch")
                elif isinstance(value, str) and any(t in kl for t in ("font", "typeface", "字体", "字族")):
                    sug.update(suggested_target="typography.family", suggested_value=value, confidence=0.8,
                               reason="string value; key suggests font family")
            resolution.append({"path": item["path"], "raw_value": value,
                               "handling": "", "mapped_to": "", "rule_id": "",
                               "suggestion": sug})
        out["unmapped_resolution"] = resolution

        strict_pal = None
        if self.style_hexes:
            strict_pal = sorted(set(self.style_hexes) | {"#ffffff", "#000000"})
        out["style_strict_palette"] = strict_pal
        out["style_strict_font"] = typ.get("family") if "typography.family" in self.mapped_targets else None
        sw_mapped = ("stroke.width" in self.mapped_targets) or any("stroke_width" in t for t in self.mapped_targets)
        out["style_strict_stroke_width"] = stroke.get("width") if sw_mapped else None
        out["style_strict_rx"] = rx_val if any("rx" in t for t in self.mapped_targets) else None
        out["style_json_present"] = bool(style_json_present)

        # 4) coverage summary (printed)
        unmapped = [c for c in self.coverage if c["status"] != "mapped"]
        summary = {
            "source": self.source,
            "total_leaves": len(self.coverage),
            "mapped": len(self.coverage) - len(unmapped),
            "unmapped": len(unmapped),
            "unmapped_paths": [c["path"] for c in unmapped],
        }
        out.setdefault("coverage_summary", {})[self.source] = summary
        return summary


def collect_all_hexes(obj, out):
    """Collect every HEX/rgb() colour string anywhere in style.json (even unmapped)."""
    if isinstance(obj, str):
        h = norm_hex(obj)
        if h:
            out.add(h)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            h = norm_hex(k)
            if h:
                out.add(h)
            collect_all_hexes(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_all_hexes(v, out)


def main():
    if len(sys.argv) < 4:
        print("usage: build_style_config.py <case.json> <template.json> <out_style_config.json> [style_json]")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        case = json.load(f)
    with open(sys.argv[2], encoding="utf-8-sig") as f:
        tpl = json.load(f)

    out = json.loads(json.dumps(tpl))  # deep copy
    out.setdefault("style_extra", {})
    out.setdefault("asset_registry", {})
    norm = Normalizer(out)

    # 1) case.json style-like blocks (lower priority)
    norm.source = "case"
    hits = []
    find_in(case, {"style", "palette", "font", "color", "asset", "registry", "recolor",
                   "配色", "样式", "字体", "素材"}, hits)
    for k, v in hits:
        if isinstance(v, dict):
            norm.apply_dict(v, ["case", k])

    # 2) inputs/series/style.json (highest priority, overwrites case/template)
    style_json_path = sys.argv[4] if len(sys.argv) > 4 else ""
    if style_json_path and not style_json_path.lower().endswith(".json"):
        style_json_path += ".json"
    style = None
    if style_json_path:
        try:
            with open(style_json_path, encoding="utf-8-sig") as f:
                style = json.load(f)
            norm.source = "style_json"
            if isinstance(style, dict):
                norm.apply_dict(style, ["style"])
            elif isinstance(style, list):
                norm.apply_palette(style, ["style"])
            else:
                norm.unmapped(["style"], style)
            # every colour leaf counts toward the strict allowed palette
            collect_all_hexes(style, norm.style_hexes)
            out["source_style"] = style
            out["style_source_path"] = style_json_path
        except FileNotFoundError:
            style = None
        except Exception as e:  # noqa
            out.setdefault("style_extra", {})["style_json_error"] = str(e)

    summary = norm.finalize(style is not None)
    if norm.color_map:
        out["color_map"] = norm.color_map
    if isinstance(style, dict):
        cmap = {}
        # any explicit old->new map was already found by apply_dict; keep also nested scan fallback
        out.setdefault("color_map", {})
    out.pop("color_map", None) if not out.get("color_map") else None

    with open(sys.argv[3], "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"wrote {sys.argv[3]} (style_json={style_json_path or 'none'})")
    print(f"coverage[{summary['source']}]: mapped={summary['mapped']} unmapped={summary['unmapped']} total={summary['total_leaves']}")
    for p in summary["unmapped_paths"]:
        print(f"UNMAPPED: {p} (kept in style_extra; review manually)")


if __name__ == "__main__":
    main()
