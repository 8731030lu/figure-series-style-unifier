#!/usr/bin/env python3
"""normalize_assets_map.py <input_assets_map.json|-> <series_dir> <out_asset_map.json>
                          [--case-id ID] [--style-config style_config.json]

v3.1: normalize any plausible assets_map.json schema into the canonical
asset_map/v3 structure, enriched with references found inside the series SVGs.

Accepted input shapes (auto-detected, can be mixed):
  1. {"mapping": [{"asset_id": "sample_tube", "source_file": "sample_tube.svg",
                    "usage": {"figure_id": "series_a", ...} | [ ... ]}]}
  2. {"sample_tube": "sample_tube.svg"} or {"sample_tube": {"file": ..., "figures": [...]}}
  3. {"series_a": ["sample_tube", "plate_reader"], ...}  (figure -> asset ids)
  4. [{"asset_id": ..., "figure_id": ..., "source_file": ...}, ...]
  5. {"assets": [...]} / nested variants (recursive scan as fallback)
  Also accepted: "-" or "none" as first arg to build purely from the series dir.

SVG references scanned per series_*.svg:
  - <image href="sample_tube.svg">          -> image-href
  - <g class="asset-slot" data-asset="ID">  -> asset-slot
  - id/class/aria-label/<title> matching ID -> id-match
  - label text matching asset-id tokens      -> label-match
Assets referenced/declared in the map are merged with these observations.
Canonical output includes mapping[].usage[] with figure_id/position/count,
reference_in_input, source_file (basename, portable) + source_file_abs (runtime),
reuse_rules, unassigned_assets and diagnostics.

Stdlib only.
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

IMAGE_EXTS = (".svg", ".png", ".jpg", ".jpeg", ".webp")


def local(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def norm_id(s):
    if not isinstance(s, str):
        return None
    s = s.strip()
    if not s:
        return None
    return re.sub(r"[^a-z0-9_\-]+", "_", s.lower()).strip("_")


def stem_of(p):
    return os.path.splitext(os.path.basename(str(p).replace("\\", "/")))[0]


def find_source_file(name, series_dir, base_dir):
    if not name:
        return None
    cands = [name, os.path.join(base_dir, name), os.path.join(series_dir, name),
             os.path.join(series_dir, os.path.basename(str(name).replace("\\", "/")))]
    for c in cands:
        if c and os.path.exists(c) and os.path.isfile(c):
            return os.path.abspath(c)
    # try matching stem with any known ext in series dir
    if os.path.isdir(series_dir):
        stem = stem_of(name)
        for f in os.listdir(series_dir):
            if stem_of(f) == stem and f.lower().endswith(IMAGE_EXTS):
                return os.path.abspath(os.path.join(series_dir, f))
    return None


def scan_svg(path):
    """Extract asset references, labels and node rects from one series SVG."""
    root = ET.parse(path).getroot()
    info = {"image_refs": {}, "slot_refs": {}, "id_refs": {}, "labels": [], "rects": []}
    for el in root.iter():
        tag = local(el.tag)
        if tag == "image":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or el.get("xlink:href") or ""
            if href and not href.startswith("data:"):
                info["image_refs"][norm_id(stem_of(href))] = {
                    "x": el.get("x", "0"), "y": el.get("y", "0"),
                    "width": el.get("width", ""), "height": el.get("height", "")}
        if tag == "g" and el.get("data-asset"):
            aid = norm_id(el.get("data-asset"))
            info["slot_refs"][aid] = {"x": el.get("x", "0"), "y": el.get("y", "0"),
                                      "width": el.get("width", ""), "height": el.get("height", "")}
        if tag == "text":
            t = "".join(el.itertext()).strip()
            if t:
                info["labels"].append(t)
        # id/class/aria-label/title hints
        for attr in ("id", "class", "aria-label", "title"):
            v = el.get(attr)
            if v:
                info["id_refs"].setdefault(norm_id(v), []).append(tag)
        if tag == "title" and el.text:
            info["id_refs"].setdefault(norm_id(el.text), []).append("title")
        if tag == "rect":
            try:
                x = float(el.get("x", 0) or 0); y = float(el.get("y", 0) or 0)
                w = float(el.get("width", 0) or 0); h = float(el.get("height", 0) or 0)
                if w > 0 and h > 0 and el.get("class") != "background":
                    info["rects"].append({"x": x, "y": y, "w": w, "h": h})
            except ValueError:
                pass
    return info


def scan_series(series_dir):
    out = {}
    if not os.path.isdir(series_dir):
        return out
    for f in sorted(os.listdir(series_dir)):
        if not f.lower().endswith(".svg"):
            continue
        if not f.startswith("series"):
            continue
        fid = stem_of(f)
        try:
            out[fid] = scan_svg(os.path.join(series_dir, f))
        except Exception as e:  # noqa
            out[fid] = {"error": str(e), "image_refs": {}, "slot_refs": {}, "id_refs": {}, "labels": [], "rects": []}
    return out


def collect_figure_ids(obj, known_fids, out):
    """Collect figure ids from strings/keys that match known figure ids."""
    if isinstance(obj, str):
        if obj in known_fids:
            out.append(obj)
    elif isinstance(obj, list):
        for v in obj:
            collect_figure_ids(v, known_fids, out)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in known_fids:
                out.append(k)
            collect_figure_ids(v, known_fids, out)


def entry_figures(entry, known_fids):
    """Extract figure ids from an asset entry dict."""
    figs = []

    def add(fid):
        if isinstance(fid, str) and fid and fid not in figs:
            figs.append(fid)

    for key in ("figure_id", "figure", "fig", "stage", "used_in", "figures", "figure_ids", "targets"):
        if key in entry:
            v = entry[key]
            if isinstance(v, str):
                add(v)
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, str):
                        add(x)
                    elif isinstance(x, dict):
                        for kk in ("figure_id", "figure", "id"):
                            if isinstance(x.get(kk), str):
                                add(x[kk])
            elif isinstance(v, dict):
                for kk in v:
                    if kk in known_fids or kk.startswith("series"):
                        add(kk)
    usage = entry.get("usage")
    if isinstance(usage, dict):
        usage = [usage]
    if isinstance(usage, list):
        for u in usage:
            if isinstance(u, dict):
                for kk in ("figure_id", "figure", "fig"):
                    if isinstance(u.get(kk), str):
                        add(u[kk])
            elif isinstance(u, str):
                add(u)
    return figs


def extract_entries(data, known_fids):
    """Return dict asset_id -> {source_file, figures:[...], position, count, extra}."""
    entries = {}

    def ensure(aid):
        aid = norm_id(aid)
        if not aid:
            return None
        return entries.setdefault(aid, {"asset_id": aid, "source_file": None, "figures": [],
                                        "position": "", "count": None, "extra": {}})

    def add_fig(e, fid):
        if isinstance(fid, str) and fid and fid not in e["figures"]:
            e["figures"].append(fid)

    def src_from(d):
        for k in ("source_file", "file", "path", "src", "svg", "filename", "asset_file"):
            if isinstance(d.get(k), str):
                return d[k]
        return None

    def from_entry_dict(d):
        aid = d.get("asset_id") or d.get("asset") or d.get("icon") or d.get("id") or d.get("name")
        if not isinstance(aid, str):
            return
        e = ensure(aid)
        if e is None:
            return
        s = src_from(d)
        if s:
            e["source_file"] = s
        for fid in entry_figures(d, known_fids):
            add_fig(e, fid)
        for k in ("position", "slot", "location", "placement"):
            if isinstance(d.get(k), str):
                e["position"] = d[k]
                break
        if isinstance(d.get("count"), (int, str)):
            e["count"] = d["count"]
        for k, v in d.items():
            if k not in ("asset_id", "asset", "icon", "id", "name", "source_file", "file", "path",
                         "src", "figure_id", "figure", "figures", "usage", "position", "count",
                         "slot", "location", "placement", "render", "recolor", "color_map"):
                e["extra"][k] = v

    def walk(obj, context_fid=None):
        if isinstance(obj, dict):
            # shape: mapping list / list under assets
            if isinstance(obj.get("mapping"), list):
                for m in obj["mapping"]:
                    if isinstance(m, dict):
                        from_entry_dict(m)
                    elif isinstance(m, str):
                        e = ensure(m)
                        if e and context_fid:
                            add_fig(e, context_fid)
                return
            if isinstance(obj.get("assets"), list):
                for m in obj["assets"]:
                    if isinstance(m, dict):
                        from_entry_dict(m)
                    elif isinstance(m, str):
                        e = ensure(m)
                        if e and context_fid:
                            add_fig(e, context_fid)
            # shape: single asset entry
            if any(isinstance(obj.get(k), str) for k in ("asset_id", "asset", "icon")):
                from_entry_dict(obj)
                return
            for k, v in obj.items():
                kn = norm_id(k)
                # figure -> assets shape
                if k in known_fids or (isinstance(k, str) and k.startswith("series")):
                    if isinstance(v, list):
                        for item in v:
                            if isinstance(item, str):
                                e = ensure(item)
                                if e:
                                    add_fig(e, k)
                            elif isinstance(item, dict):
                                a = item.get("asset_id") or item.get("asset") or item.get("id") or item.get("name")
                                if isinstance(a, str):
                                    e = ensure(a)
                                    if e:
                                        add_fig(e, k)
                                        s = src_from(item)
                                        if s:
                                            e["source_file"] = s
                            # also merge figure-level entries
                            walk(item, k) if isinstance(item, dict) else None
                    elif isinstance(v, dict):
                        # figure -> {asset_id: position/desc}
                        for ak, av in v.items():
                            if ak in ("style", "palette", "note", "figure_id"):
                                continue
                            e = ensure(ak)
                            if e:
                                add_fig(e, k)
                                if isinstance(av, str):
                                    e["position"] = av
                                elif isinstance(av, dict):
                                    s = src_from(av)
                                    if s:
                                        e["source_file"] = s
                    elif isinstance(v, str):
                        e = ensure(v)
                        if e:
                            add_fig(e, k)
                    continue
                # asset -> path / dict shape
                if isinstance(v, str) and (v.lower().endswith(IMAGE_EXTS) or "." not in v):
                    if k.lower() in ("schema", "case_id", "note", "source", "version"):
                        continue
                    e = ensure(k)
                    if e:
                        e["source_file"] = v
                    continue
                if isinstance(v, dict):
                    # asset -> {...}
                    looks_asset = any(kk in v for kk in ("source_file", "file", "path", "src", "figures",
                                                         "figure_id", "usage", "recolor")) or \
                        any(kk in known_fids for kk in v)
                    if looks_asset and kn not in ("reuse_rules", "diagnostics"):
                        e = ensure(k)
                        if e:
                            if isinstance(v.get("source_file") or v.get("file") or v.get("path"), str):
                                e["source_file"] = v.get("source_file") or v.get("file") or v.get("path")
                            for fid in entry_figures(v, known_fids):
                                add_fig(e, fid)
                            for kk in ("position", "slot", "location", "placement"):
                                if isinstance(v.get(kk), str):
                                    e["position"] = v[kk]
                                    break
                            for kk, vv in v.items():
                                if kk in known_fids:
                                    add_fig(e, kk)
                                    if isinstance(vv, str):
                                        e["position"] = vv
                            continue
                    walk(v, context_fid)
                    continue
                if isinstance(v, list):
                    # list of asset strings under some key
                    if v and all(isinstance(x, str) for x in v):
                        for x in v:
                            if x.lower().endswith(IMAGE_EXTS) or x in entries:
                                e = ensure(x if not x.lower().endswith(IMAGE_EXTS) else stem_of(x))
                                if e:
                                    if x.lower().endswith(IMAGE_EXTS):
                                        e["source_file"] = x
                                    if context_fid:
                                        add_fig(e, context_fid)
                            elif context_fid:
                                e = ensure(x)
                                if e:
                                    add_fig(e, context_fid)
                    else:
                        for x in v:
                            walk(x, context_fid)
                    continue
        elif isinstance(obj, list):
            for x in obj:
                walk(x, context_fid)
        elif isinstance(obj, str):
            if obj.lower().endswith(IMAGE_EXTS):
                e = ensure(stem_of(obj))
                if e:
                    e["source_file"] = obj

    walk(data)
    return entries


def merge_observations(entries, series_info, series_dir, map_dir, known_fids):
    """Merge SVG references/labels into entries; return diagnostics."""
    diag = {"references": {}, "label_matches": {}, "unassigned": []}
    # add assets referenced in SVGs that were not in the map
    referenced = set()
    for fid, info in series_info.items():
        for d in (info["image_refs"], info["slot_refs"]):
            referenced |= {k for k in d if k}
        for k in info["id_refs"]:
            referenced.add(k)
    for aid in referenced:
        if aid and aid not in entries:
            # only add if an asset file with that stem exists in series dir
            p = find_source_file(aid, series_dir, map_dir)
            if p:
                entries[aid] = {"asset_id": aid, "source_file": os.path.basename(p),
                                "figures": [], "position": "", "count": None, "extra": {}}

    # existing asset files in series dir (not series_*.svg)
    asset_file_stems = {}
    if os.path.isdir(series_dir):
        for f in os.listdir(series_dir):
            if f.lower().endswith(IMAGE_EXTS) and not f.startswith("series"):
                asset_file_stems[norm_id(stem_of(f))] = f
    for aid, fn in asset_file_stems.items():
        if aid not in entries:
            # only include files referenced or declared; unreferenced loose files stay out
            continue
        if not entries[aid].get("source_file"):
            entries[aid]["source_file"] = fn

    for aid, e in entries.items():
        refs = []
        for fid, info in series_info.items():
            found = None
            if aid in info["image_refs"]:
                found = "image-href"
                if fid not in e["figures"]:
                    e["figures"].append(fid)
            elif aid in info["slot_refs"]:
                found = "asset-slot"
                if fid not in e["figures"]:
                    e["figures"].append(fid)
            elif any(aid and (aid == k or (len(aid) >= 3 and aid in (k or ""))) for k in info["id_refs"]):
                found = "id-match"
                if fid not in e["figures"]:
                    e["figures"].append(fid)
            if found:
                refs.append({"figure_id": fid, "type": found})
        # label match fallback: tokens of asset id appear in figure labels
        tokens = [t for t in re.split(r"[_\-]+", aid) if len(t) >= 3]
        label_hits = []
        if tokens:
            for fid, info in series_info.items():
                low = " ".join(info["labels"]).lower()
                if any(tok in low for tok in tokens):
                    label_hits.append(fid)
        if not e["figures"] and label_hits:
            e["figures"] = list(label_hits)
            refs = [{"figure_id": fid, "type": "label-match"} for fid in label_hits]
        if not e["figures"]:
            diag["unassigned"].append(aid)
        diag["references"][aid] = refs or ([{"figure_id": fid, "type": "map-only"} for fid in e["figures"]])
        if label_hits:
            diag["label_matches"][aid] = label_hits
        # resolve source file
        p = find_source_file(e.get("source_file") or aid, series_dir, map_dir)
        if p:
            e["source_file"] = os.path.basename(p)
            e["source_file_abs"] = p
        elif e.get("source_file"):
            e["source_file_abs"] = None
    return diag


def main():
    args = sys.argv[1:]
    case_id = ""
    style_cfg_path = ""
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--case-id" and i + 1 < len(args):
            case_id = args[i + 1]; i += 2
        elif args[i] == "--style-config" and i + 1 < len(args):
            style_cfg_path = args[i + 1]; i += 2
        else:
            positional.append(args[i]); i += 1
    if len(positional) < 3:
        print("usage: normalize_assets_map.py <input_assets_map.json|-> <series_dir> <out_asset_map.json> "
              "[--case-id ID] [--style-config style_config.json]")
        sys.exit(2)
    map_arg, series_dir, out_path = positional[:3]
    series_dir = os.path.abspath(series_dir)
    map_dir = os.path.dirname(os.path.abspath(map_arg)) if map_arg not in ("-", "none", "") else series_dir

    raw = None
    if map_arg not in ("-", "none", "") and os.path.exists(map_arg):
        with open(map_arg, encoding="utf-8-sig") as f:
            raw = json.load(f)

    series_info = scan_series(series_dir)
    known_fids = set(series_info.keys())
    entries = extract_entries(raw, known_fids) if raw is not None else {}
    diag = merge_observations(entries, series_info, series_dir, map_dir, known_fids)

    cfg = {}
    if style_cfg_path and os.path.exists(style_cfg_path):
        with open(style_cfg_path, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    registry = cfg.get("asset_registry", {}) if isinstance(cfg, dict) else {}

    mapping = []
    for aid in sorted(entries):
        e = entries[aid]
        usage = []
        for fid in e["figures"]:
            u = {"figure_id": fid, "position": e.get("position") or "",
                 "count": int(e["count"]) if str(e.get("count", "")).isdigit() else 1,
                 "render": "as-defined-in-style_config.asset_registry"}
            usage.append(u)
        rec = e.get("extra", {}).get("recolor") or e.get("extra", {}).get("color_map")
        if rec is None and isinstance(registry.get(aid), dict):
            rec = registry[aid].get("recolor")
        item = {
            "asset_id": aid,
            "source_file": e.get("source_file") or "",
            "source_file_abs": e.get("source_file_abs") or "",
            "reference_in_input": ",".join(sorted({r["type"] for r in diag["references"].get(aid, [])})) or "map-only",
            "usage": usage,
        }
        if rec:
            item["recolor"] = rec
        if e.get("extra"):
            item["extra"] = e["extra"]
        mapping.append(item)

    out = {
        "schema": "asset_map/v3",
        "note": "Canonical asset map: input assets_map normalized + SVG references observed; usage lists per figure.",
        "case_id": case_id,
        "generated_by": "normalize_assets_map.py",
        "source_assets_map": raw,
        "mapping": mapping,
        "reuse_rules": {
            "same_asset_same_style": True,
            "new_figure_reuses_existing_entries": True,
            "existing_entries_not_modified_unless_case_requires": True,
        },
        "unassigned_assets": diag["unassigned"],
        "diagnostics": {
            "series_figures": sorted(known_fids),
            "references": diag["references"],
            "label_matches": diag["label_matches"],
            "unassigned": diag["unassigned"],
        },
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"wrote {out_path}: {len(mapping)} asset(s)")
    for m in mapping:
        figs = [u["figure_id"] for u in m["usage"]]
        print(f"  {m['asset_id']}: src={m['source_file'] or '-'} figures={figs} ref={m['reference_in_input']}")
    if diag["unassigned"]:
        print(f"UNASSIGNED assets (no figure info or reference): {diag['unassigned']}")


if __name__ == "__main__":
    main()
