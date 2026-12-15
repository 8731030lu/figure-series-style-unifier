#!/usr/bin/env python3
"""build_result.py <case.json> <output_dir> [result_template.json]

Assemble /app/output/result.json:
  - case_id from case.json,
  - mandatory fields from case's output_contract (tolerant key names),
  - standard fields (status, figures, style_config, asset_map, checks, notes)
    merged from the template and from <output_dir>/checks.json when present.

The agent MUST still review the produced file against the exact contract
field names before final delivery. Stdlib only.
"""
import json
import os
import sys


def find_contract(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if kl in ("output_contract", "outputs", "required_outputs", "output_spec") or "contract" in kl or "交付" in k:
                out.append(v)
            find_contract(v, out)
    elif isinstance(obj, list):
        for v in obj:
            find_contract(v, out)


def case_id_of(case):
    for k in ("case_id", "id", "challenge_id"):
        v = case.get(k) if isinstance(case, dict) else None
        if isinstance(v, str) and v:
            return v
    return ""


def main():
    if len(sys.argv) < 3:
        print("usage: build_result.py <case.json> <output_dir> [result_template.json]")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as f:
        case = json.load(f)
    outdir = sys.argv[2]
    tpl_path = sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(__file__), "..", "templates", "result.json")
    with open(tpl_path, encoding="utf-8") as f:
        res = json.load(f)

    res["case_id"] = case_id_of(case)
    res["status"] = "completed"

    contracts = []
    find_contract(case, contracts)
    mandatory = {}
    for c in contracts:
        if isinstance(c, dict):
            for key in ("fields", "required_fields", "result_fields", "require"):
                if isinstance(c.get(key), list):
                    for fname in c[key]:
                        mandatory.setdefault(fname, None)
    for fname in mandatory:
        if fname not in res or res[fname] in (None, ""):
            res[fname] = None  # agent must fill from actual outputs

    res["figures"] = []
    figdir = os.path.join(outdir, "figures")
    if os.path.isdir(figdir):
        for name in sorted(os.listdir(figdir)):
            if name.endswith(".svg"):
                fid = name[:-4]
                png = name[:-4] + ".png"
                res["figures"].append({
                    "id": fid,
                    "svg": f"figures/{name}",
                    "png": f"figures/{png}" if os.path.exists(os.path.join(figdir, png)) else "",
                    "checks": {},
                })

    for p in ("style_config.json", "asset_map.json"):
        if os.path.exists(os.path.join(outdir, p)):
            res[p.rstrip(".json") if p != "style_config.json" else "style_config"] = p
    checks_path = os.path.join(outdir, "checks.json")
    if os.path.exists(checks_path):
        with open(checks_path, encoding="utf-8") as f:
            checks = json.load(f)
        for r in checks.get("figures", []):
            for fig in res["figures"]:
                if fig["id"] == r["figure"]:
                    fig["checks"] = r["checks"]
        allpass = checks.get("all_pass", False)
        res["checks"] = {**res.get("checks", {}), "all_pass": allpass}
        if not allpass and res["status"] == "completed":
            res["status"] = "partial"

    res["notes"] = res.get("notes", "") + " [review contract field names before delivery]"
    out = os.path.join(outdir, "result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"wrote {out}; mandatory fields detected: {list(mandatory)}")


if __name__ == "__main__":
    main()
