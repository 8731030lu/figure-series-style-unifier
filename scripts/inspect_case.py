#!/usr/bin/env python3
"""inspect_case.py <case.json> [work_dir]

Parse a Playground case.json with unknown schema and print:
  - full key tree with value types,
  - candidate paths for figures, assets, style, mapping, output_contract,
  - node/asset counts when lists of objects are found.

Stdlib only. Read-only; writes inventory.json skeleton into work_dir if given.
"""
import json
import os
import sys


def walk(obj, path, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}"
            out.append((p, type(v).__name__, len(v) if isinstance(v, (list, dict, str)) else v))
            walk(v, p, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:20]):
            p = f"{path}[{i}]"
            out.append((p, type(v).__name__, len(v) if isinstance(v, (list, dict, str)) else v))
            walk(v, p, out)


def main():
    if len(sys.argv) < 2:
        print("usage: inspect_case.py <case.json> [work_dir]")
        sys.exit(2)
    with open(sys.argv[1], "r", encoding="utf-8") as f:
        case = json.load(f)

    tree = []
    walk(case, "$", tree)
    print("== key tree (path | type | len/value) ==")
    for p, t, v in tree:
        print(f"{p}\t{t}\t{v}")

    def match(p, keys):
        pl = p.lower()
        return any(k in pl for k in keys)

    figures = [p for p, t, v in tree if match(p, ["fig", "figure", "panel", "stage", "图", "页"]) and not match(p, ["contract", "rules", "style", "config"])]
    assets = [p for p, t, v in tree if match(p, ["asset", "material", "icon", "素材", "图标"])]
    style = [p for p, t, v in tree if match(p, ["style", "palette", "font", "color", "样式", "配色", "字体", "reference", "参考"])]
    mapping = [p for p, t, v in tree if match(p, ["mapping", "map", "对应", "assign"])]
    contract = [p for p, t, v in tree if match(p, ["contract", "output", "required", "交付", "结果"])]

    print("\n== candidate paths ==")
    print("figures:", figures)
    print("assets:", assets)
    print("style:", style)
    print("mapping:", mapping)
    print("contract:", contract)

    def case_id():
        for k in ("case_id", "id", "challenge_id"):
            if isinstance(case.get(k), str):
                return case[k]
        return ""

    skeleton = {
        "case_id": case_id(),
        "figures": [],
        "assets": [],
        "style_rules": {},
        "mapping": {},
        "output_contract": {},
        "candidate_paths": {"figures": figures, "assets": assets, "style": style, "mapping": mapping, "contract": contract},
    }
    if len(sys.argv) > 2:
        os.makedirs(sys.argv[2], exist_ok=True)
        out = os.path.join(sys.argv[2], "inventory_skeleton.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(skeleton, f, ensure_ascii=False, indent=2)
        print(f"\nwrote {out} (fill in by following SKILL.md phase 1)")
    else:
        print(json.dumps(skeleton, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
