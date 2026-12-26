#!/usr/bin/env python3
"""build_result.py <case.json> <output_dir> [result_template.json]

v3: assemble /app/output/result.json.
  - case_id from case.json;
  - mandatory fields collected from the case's output_contract with tolerant
    matching: any dict whose key contains "contract"/"output"/"交付" is
    inspected; lists under keys fields/required_fields/result_fields/require/
    mandatory/必填 are collected, and a "properties"/"fields" object's own
    keys are collected as mandatory field names too;
  - standard fields (status, figures, style_config, asset_map, checks, notes)
    merged from template and from <output_dir>/checks.json; status becomes
    "partial" when any check failed;
  - diagnostics path recorded when <output_dir>/diagnostics.json exists.

The agent must still compare the produced file against the exact contract
field names before final delivery. Stdlib only.
"""
import json
import os
import sys


def find_contract_objects(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = k.lower()
            if ("contract" in kl or "output" in kl or "交付" in k or "required" in kl):
                if isinstance(v, (dict, list)):
                    out.append(v)
            find_contract_objects(v, out)
    elif isinstance(obj, list):
        for v in obj:
            find_contract_objects(v, out)


def collect_mandatory(obj, out):
    if isinstance(obj, dict):
        for key in ("fields", "required_fields", "result_fields", "require", "mandatory", "必填", "required"):
            v = obj.get(key)
            if isinstance(v, list):
                for fname in v:
                    if isinstance(fname, str):
                        out.setdefault(fname, None)
            elif isinstance(v, dict):
                for fname in v:
                    out.setdefault(str(fname), None)
        for key in ("properties", "fields"):
            v = obj.get(key)
            if isinstance(v, dict):
                for fname in v:
                    out.setdefault(str(fname), None)
        for v in obj.values():
            collect_mandatory(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_mandatory(v, out)


def case_id_of(case):
    for k in ("case_id", "id", "challenge_id"):
        v = case.get(k) if isinstance(case, dict) else None
        if isinstance(v, str) and v:
            return v
    return ""


def github_url_of(outdir):
    """Read the public repository URL from GITHUB_URL.txt (outdir or skill root)."""
    pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(outdir, "GITHUB_URL.txt"), os.path.join(pkg_root, "GITHUB_URL.txt")):
        if not os.path.exists(p):
            continue
        try:
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if s.startswith(("http://", "https://")):
                        return s
        except OSError:
            pass
    return ""


def list_output_artifacts(outdir):
    """Relative paths of actual delivered files under outdir (deterministic)."""
    out = []
    for root, dirs, files in os.walk(outdir):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".git", ".pytest_cache"))
        for name in sorted(files):
            if name.endswith((".pyc", ".pyo")):
                continue
            rel = os.path.relpath(os.path.join(root, name), outdir).replace("\\", "/")
            out.append(rel)
    return sorted(out)


def make_summary_markdown(res, outdir, case):
    """Deterministic Markdown delivery summary built only from actual artifacts."""
    figs = res.get("figures", []) if isinstance(res.get("figures"), list) else []
    checks = res.get("checks", {}) if isinstance(res.get("checks"), dict) else {}
    lines = [
        f"# Figure series delivery summary — {res.get('case_id') or 'case'}",
        "",
        f"- Status: `{res.get('status', 'unknown')}`",
        f"- Figures delivered: {len(figs)}",
    ]
    if figs:
        lines.append("- Figure outputs: " + ", ".join(
            f"`{f.get('id', '?')}` SVG=`{f.get('svg', '')}` PNG=`{f.get('png', '')}`" for f in figs))
    for key, label in (("style_config", "Style config"), ("asset_map", "Asset map"),
                       ("diagnostics", "Diagnostics"), ("visual_qa", "Visual QA"),
                       ("requirements", "Requirements")):
        v = res.get(key)
        if v:
            lines.append(f"- {label}: `{v}`")
    if checks:
        lines.append(f"- Checks: all_pass=`{checks.get('all_pass')}`")
    if res.get("github_url"):
        lines.append(f"- Public repository: {res['github_url']}")
    reasons = res.get("status_reasons")
    if isinstance(reasons, list) and reasons:
        lines.append("- Status reasons: " + "; ".join(str(x) for x in reasons))
    notes = str(res.get("notes") or "").strip()
    if notes:
        lines.extend(["", "## Notes", "", notes])
    return "\n".join(lines).rstrip() + "\n"


def main():
    if len(sys.argv) < 3:
        print("usage: build_result.py <case.json> <output_dir> [result_template.json]")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        case = json.load(f)
    outdir = sys.argv[2]
    tpl_path = sys.argv[3] if len(sys.argv) > 3 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "templates", "result.json")
    with open(tpl_path, encoding="utf-8-sig") as f:
        res = json.load(f)

    res["case_id"] = case_id_of(case)
    res["status"] = "completed"

    contracts = []
    find_contract_objects(case, contracts)
    mandatory = {}
    for c in contracts:
        collect_mandatory(c, mandatory)
    for fname in mandatory:
        if fname not in res or res[fname] in (None, ""):
            res[fname] = None  # filled below from actual outputs when aliases match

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
            res["style_config" if p == "style_config.json" else "asset_map"] = p
    if os.path.exists(os.path.join(outdir, "diagnostics.json")):
        res["diagnostics"] = "diagnostics.json"
    checks_path = os.path.join(outdir, "checks.json")
    if os.path.exists(checks_path):
        with open(checks_path, encoding="utf-8-sig") as f:
            checks = json.load(f)
        for r in checks.get("figures", []):
            for fig in res["figures"]:
                if fig["id"] == r["figure"]:
                    fig["checks"] = r["checks"]
        allpass = checks.get("all_pass", False)
        res["checks"] = {**res.get("checks", {}), "all_pass": allpass}
        if not allpass:
            res["status"] = "partial"

    if not res.get("notes"):
        res["notes"] = "Generated by figure-series-style-unifier v3 pipeline; see diagnostics.json for tools, sources and limitations."

    # v3.4.1: public repo URL and deterministic Markdown summary from real artifacts
    github_url = github_url_of(outdir)
    if github_url:
        res["github_url"] = github_url
    summary_text = make_summary_markdown(res, outdir, case)
    res["summary_markdown"] = summary_text
    summary_path = os.path.join(outdir, "summary.md")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary_text)
    artifacts = list_output_artifacts(outdir)
    if not res.get("outputs"):
        res["outputs"] = artifacts

    # v3.4: fill mandatory contract fields from actual artifacts via tolerant aliases
    filled, missing = {}, []
    for fname in mandatory:
        if res.get(fname) not in (None, "", [], {}):
            filled[fname] = "<present>"
            continue
        fl = fname.lower()
        val = None
        if "case" in fl and "id" in fl or fl in ("caseid",):
            val = res.get("case_id")
        elif any(t in fl for t in ("github", "repo", "repository", "代码库", "仓库")) and \
                any(t in fl for t in ("url", "link", "链接", "地址", "github", "repo", "repository")):
            val = github_url or None
        elif "status" in fl or "状态" in fname:
            val = res.get("status")
        elif ("svg" in fl or "矢量" in fname) and any(t in fl for t in ("figure", "image", "figures", "图稿", "插图")) or fl.endswith("_svg"):
            val = [f["svg"] for f in res.get("figures", []) if f.get("svg")]
        elif ("png" in fl or "preview" in fl or "预览" in fname) and any(t in fl for t in ("figure", "image", "figures", "图稿", "插图")):
            val = [f["png"] for f in res.get("figures", []) if f.get("png")]
        elif any(t in fl for t in ("figure", "figures", "image", "images", "图稿", "插图")):
            val = res.get("figures")
        elif any(t in fl for t in ("style_config", "styleconfig", "style", "样式", "配色", "配置")):
            val = "style_config.json" if os.path.exists(os.path.join(outdir, "style_config.json")) else None
        elif any(t in fl for t in ("asset", "mapping", "素材", "映射", "对应")):
            val = "asset_map.json" if os.path.exists(os.path.join(outdir, "asset_map.json")) else None
        elif any(t in fl for t in ("check", "verif", "校验", "检查")):
            val = res.get("checks") or {}
        elif any(t in fl for t in ("diagnostic", "诊断")):
            val = "diagnostics.json" if os.path.exists(os.path.join(outdir, "diagnostics.json")) else None
        elif any(t in fl for t in ("visual", "qa")):
            val = "visual_qa.json" if os.path.exists(os.path.join(outdir, "visual_qa.json")) else None
        elif any(t in fl for t in ("requirement", "contract", "契约", "要求")):
            val = "requirements.json" if os.path.exists(os.path.join(outdir, "requirements.json")) else None
        elif any(t in fl for t in ("summary", "abstract", "overview", "摘要", "总结", "概述")) or fl == "description":
            val = summary_text
        elif any(t in fl for t in ("outputs", "output_files", "outputfiles", "artifacts", "artifact",
                                    "deliverables", "deliverable", "files", "交付物", "交付文件")):
            val = artifacts
        elif any(t in fl for t in ("note", "notes", "说明", "备注")):
            val = res.get("notes")
        elif "png" in fl or "preview" in fl or "预览" in fname:
            val = [f["png"] for f in res.get("figures", []) if f.get("png")]
        elif "svg" in fl:
            val = [f["svg"] for f in res.get("figures", []) if f.get("svg")]
        if val not in (None, "", [], {}):
            res[fname] = val
            filled[fname] = val if not isinstance(val, (list, dict)) else f"<{type(val).__name__}>"
        else:
            missing.append(fname)
    # Recompute summary now that mandatory aliases are filled; keep summary.md in sync.
    summary_text = make_summary_markdown(res, outdir, case)
    res["summary_markdown"] = summary_text
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary_text)
    if isinstance(res.get("outputs"), list) and "result.json" not in res["outputs"]:
        res["outputs"].append("result.json")
    res["contract_fields_filled"] = filled
    if missing:
        res["contract_fields_missing"] = missing
    out = os.path.join(outdir, "result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"wrote {out}; mandatory fields detected: {list(mandatory)}; filled: {sorted(filled)}; missing: {missing}")


if __name__ == "__main__":
    main()
