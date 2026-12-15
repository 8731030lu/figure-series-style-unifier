#!/usr/bin/env python3
"""build_style_config.py <case.json> <template.json> <out_style_config.json>

Merge case-provided style rules (any of: style, style_rules, palette, font...)
onto the template defaults. Priority: case rules > template defaults.
Stdlib only.
"""
import json
import sys


def find_in(obj, keys, acc):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in keys:
                acc.append((k, v))
            find_in(v, keys, acc)
    elif isinstance(obj, list):
        for v in obj:
            find_in(v, keys, acc)


def deep_merge(base, extra):
    if isinstance(base, dict) and isinstance(extra, dict):
        out = dict(base)
        for k, v in extra.items():
            out[k] = deep_merge(out.get(k), v) if k in out else v
        return out
    return extra


def main():
    if len(sys.argv) < 4:
        print("usage: build_style_config.py <case.json> <template.json> <out_style_config.json>")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as f:
        case = json.load(f)
    with open(sys.argv[2], encoding="utf-8") as f:
        tpl = json.load(f)

    hits = []
    find_in(case, {"style", "palette", "font", "color", "配色", "样式", "字体"}, hits)
    extra = {}
    for k, v in hits:
        if isinstance(v, dict):
            for kk, vv in v.items():
                if kk in extra and isinstance(extra[kk], dict) and isinstance(vv, dict):
                    extra[kk].update(vv)
                else:
                    extra[kk] = vv

    merged = deep_merge(tpl, extra)
    with open(sys.argv[3], "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    print(f"merged {len(hits)} style-rule block(s) from case into {sys.argv[3]}")


if __name__ == "__main__":
    main()
