#!/usr/bin/env python3
"""run_case.py <case.json | input_dir> <work_dir> <out_dir> [options]

v3.4 single-entry orchestrator for the figure-series style unification skill.
Runs the deterministic pipeline from ANY current working directory (all helper
scripts are resolved relative to this file, never to cwd):

  inspect_case -> extract_requirements -> build_style_config
  -> normalize_assets_map -> auto_translate_rules (+ worksheet if unresolved)
  -> restyle_series_svg -> embed_assets -> render_svg_png
  -> verify_figures -> visual_qa -> diagnostics.json -> build_result/result.json
  -> contract/requirements check inside diagnostics.json

Options:
  --render-backend auto|matplotlib|pil|stdlib|browser|...   (default auto)
  --no-auto-rules     skip deterministic auto_translate_rules
  --no-embed          skip embed_assets
  --no-render         skip PNG rendering (not recommended)
  --report PATH       copy final diagnostics also to PATH
  --quiet             only print the final summary

Exit code: 0 when the core pipeline produced figures + checks + result.json
(verify/visual-QA failures are reported in diagnostics/checks, not raised as a
crash); 1 only when a critical input/pipeline step prevented delivery.
Stdlib only.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PKG_DIR = os.path.dirname(SCRIPTS)
TEMPLATES = os.path.join(PKG_DIR, "templates")
RASTER_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def raster_files_in(series_dir):
    if not series_dir or not os.path.isdir(series_dir):
        return []
    return sorted(os.path.abspath(os.path.join(series_dir, f)) for f in os.listdir(series_dir)
                  if f.lower().endswith(RASTER_EXTS) and not f.startswith("."))


def asset_consistency_warnings(inv, amap):
    """Warn when inventory expects assets that canonical mapping does not cover."""
    warnings = []
    expected = set()
    inv_exp = inv.get("assets_expected") if isinstance(inv, dict) else None
    if isinstance(inv_exp, dict):
        for v in inv_exp.values():
            if isinstance(v, list):
                expected.update(str(x) for x in v if x)
    elif isinstance(inv_exp, list):
        expected.update(str(x) for x in inv_exp if x)
    for fig in (inv.get("figures", []) if isinstance(inv, dict) else []):
        fe = fig.get("assets_expected")
        if isinstance(fe, list):
            expected.update(str(x) for x in fe if x)
        elif isinstance(fe, dict):
            for v in fe.values():
                if isinstance(v, list):
                    expected.update(str(x) for x in v if x)
    map_ids = set()
    for m in (amap.get("mapping", []) if isinstance(amap, dict) else []):
        if isinstance(m, dict):
            if m.get("asset_id"):
                map_ids.add(str(m["asset_id"]))
            elif m.get("asset"):
                map_ids.add(str(m["asset"]))
    missing = sorted(a for a in expected if a not in map_ids)
    if expected and not map_ids:
        warnings.append(f"assets expected {sorted(expected)} but normalized mapping is empty "
                        f"(check assets_map.json schema / normalize_assets_map diagnostics)")
    elif missing:
        warnings.append(f"expected assets missing from normalized mapping: {missing}")
    return warnings


def find_input_files(input_arg):
    """Return (case_path, task_path, input_dir)."""
    if os.path.isdir(input_arg):
        in_dir = os.path.abspath(input_arg)
        case_path = os.path.join(in_dir, "case.json")
        if not os.path.exists(case_path):
            found = None
            for root, dirs, files in os.walk(in_dir):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
                if "case.json" in files:
                    found = os.path.join(root, "case.json")
                    break
            case_path = found or case_path
        task_path = os.path.join(in_dir, "task.md")
        if not os.path.exists(task_path):
            alt = os.path.join(os.path.dirname(case_path), "task.md")
            if os.path.exists(alt):
                task_path = alt
    else:
        case_path = os.path.abspath(input_arg)
        in_dir = os.path.dirname(case_path)
        task_path = os.path.join(in_dir, "task.md")
    return case_path, task_path if os.path.exists(task_path) else "", in_dir


def find_series_dir(case_dir, input_dir, inv):
    if isinstance(inv, dict) and inv.get("series_dir") and os.path.isdir(inv["series_dir"]):
        return inv["series_dir"]
    cands = [os.path.join(case_dir, "inputs", "series"), os.path.join(case_dir, "series"),
             os.path.join(case_dir, "inputs"), os.path.join(input_dir, "inputs", "series"),
             os.path.join(input_dir, "series"), case_dir, input_dir]
    seen = set()
    for c in cands:
        c = os.path.abspath(c)
        if c in seen or not os.path.isdir(c):
            continue
        seen.add(c)
        svgs = [f for f in os.listdir(c) if f.lower().endswith(".svg") and not f.startswith(".")]
        if svgs:
            return c
    # raster-only / image series fallback (path B inputs)
    for c in cands:
        c = os.path.abspath(c)
        if c in seen and not os.path.isdir(c):
            continue
        if os.path.isdir(c) and (raster_files_in(c) or
                                 any(f.lower().endswith(".svg") and not f.startswith(".")
                                     for f in os.listdir(c))):
            return c
    return ""


def run_script(name, args, work_dir, steps, timeout=240, quiet=False, env_extra=None):
    script = os.path.join(SCRIPTS, name)
    cmd = [sys.executable, script] + [str(a) for a in args]
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if env_extra:
        env.update(env_extra)
    try:
        p = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
        rc = p.returncode
        out_t, err_t = p.stdout or "", p.stderr or ""
    except Exception as e:  # noqa
        rc = -1
        out_t, err_t = "", str(e)
    entry = {
        "script": name,
        "args": [str(a) for a in args],
        "rc": rc,
        "stdout_tail": "\n".join(out_t.strip().splitlines()[-8:]),
        "stderr_tail": "\n".join(err_t.strip().splitlines()[-8:]) if err_t.strip() else "",
    }
    steps.append(entry)
    if not quiet:
        tag = "OK" if rc == 0 else f"RC={rc}"
        print(f"[{name}] {tag}")
        for ln in entry["stdout_tail"].splitlines()[-3:]:
            print("   " + ln)
        if rc not in (0, 1) and entry["stderr_tail"]:
            print("   STDERR: " + entry["stderr_tail"].splitlines()[-1])
    return rc, out_t, err_t


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def check_requirements(req, out_dir, result_obj):
    missing_files = []
    for f in req.get("required_files", []):
        if not f:
            continue
        cands = [f if os.path.isabs(f) else os.path.join(out_dir, f),
                 os.path.join(out_dir, os.path.basename(f))]
        if not any(os.path.exists(p) for p in cands):
            missing_files.append(f)
    missing_fields = []
    for field in req.get("mandatory_result_fields", []):
        v = result_obj.get(field) if isinstance(result_obj, dict) else None
        if v is None or v == "" or v == [] or v == {}:
            missing_fields.append(field)
    return {"required_files": len(req.get("required_files", [])),
            "missing_required_files": missing_files,
            "mandatory_result_fields": len(req.get("mandatory_result_fields", [])),
            "missing_result_fields": missing_fields}


def main():
    args = sys.argv[1:]
    opts = {"render_backend": os.environ.get("SVG2PNG_BACKEND", "auto"), "auto_rules": True,
            "embed": True, "render": True, "report": None, "quiet": False}
    positional = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--render-backend" and i + 1 < len(args):
            opts["render_backend"] = args[i + 1]; i += 2
        elif a == "--no-auto-rules":
            opts["auto_rules"] = False; i += 1
        elif a == "--no-embed":
            opts["embed"] = False; i += 1
        elif a == "--no-render":
            opts["render"] = False; i += 1
        elif a == "--report" and i + 1 < len(args):
            opts["report"] = args[i + 1]; i += 2
        elif a == "--quiet":
            opts["quiet"] = True; i += 1
        else:
            positional.append(a); i += 1
    if len(positional) < 3:
        print("usage: run_case.py <case.json|input_dir> <work_dir> <out_dir> "
              "[--render-backend auto|...] [--no-auto-rules] [--no-embed] [--no-render] "
              "[--report PATH] [--quiet]")
        sys.exit(2)

    case_arg, work_dir, out_dir = [os.path.abspath(p) for p in positional[:3]]
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "figures"), exist_ok=True)
    os.makedirs(os.path.join(work_dir, "render"), exist_ok=True)

    case_path, task_path, input_dir = find_input_files(case_arg)
    if not os.path.exists(case_path):
        print(f"ERROR: case.json not found (tried {case_path})")
        sys.exit(1)
    case_dir = os.path.dirname(case_path)
    started_at = utc_now()
    steps = []
    diagnostics = {
        "schema": "diagnostics/v3.4",
        "note": "Generated by run_case.py v3.4; includes template-compatible fields plus steps/auto_translation/visual_qa/contract_check.",
        "case_id": "",
        "started_at": started_at,
        "finished_at": "",
        "generated_at": started_at,
        "pipeline": "v3.4-run-case",
        "skill_dir": PKG_DIR,
        "cwd": os.getcwd(),
        "paths": {"case": case_path, "task": task_path, "work": work_dir, "output": out_dir},
        "environment": {
            "python_available": True,
            "image_tool": "",
            "image_tool_reference_mode": "",
            "png_backend_used": "",
            "tool_inventory": "",
            "cjk_font_available": False,
            "freetype_available": False,
            "stdlib_text_engine": "",
            "used_stdlib_placeholder_glyphs": False,
        },
        "phases": {
            "P0_input_discovery": "pending",
            "P1_inventory": "pending",
            "P2_style_config": "pending",
            "P3_assets_normalize": "pending",
            "P4_restyle_and_render": "pending",
            "P5_verify": "pending",
            "P6_deliver": "pending",
        },
        "style_coverage": {},
        "svg_audit": {},
        "budget": {"model_requests_used_approx": 0, "regeneration_hits": 0,
                   "degradation_triggered": False},
        "steps": steps,
        "warnings": [],
        "failures": [],
    }

    # 0) environment probe + requirements (both also needed for Path B raster-only cases)
    run_script("probe_env.py", [work_dir], work_dir, steps, timeout=120, quiet=True)
    tool_inv_path = os.path.join(work_dir, "tool_inventory.json")
    tool_inv = load_json(tool_inv_path, {}) or {}
    if os.path.exists(tool_inv_path):
        diagnostics["environment"]["tool_inventory"] = "tool_inventory.json"
    diagnostics["environment"]["freetype_available"] = bool((tool_inv.get("freetype") or {}).get("available"))
    diagnostics["environment"]["cjk_font_available"] = bool(tool_inv.get("cjk_font_available"))
    diagnostics["phases"]["P0_input_discovery"] = "done"

    req_path = os.path.join(work_dir, "requirements.json")
    run_script("extract_requirements.py", [case_path, task_path or "-", req_path],
               work_dir, steps, quiet=opts["quiet"])
    req = load_json(req_path, {}) or {}
    if os.path.exists(req_path):
        shutil.copyfile(req_path, os.path.join(out_dir, "requirements.json"))
    diagnostics["case_id"] = req.get("case_id") or ""

    # 1) inventory
    rc, _, _ = run_script("inspect_case.py", [case_path, work_dir], work_dir, steps, quiet=opts["quiet"])
    inv_path = os.path.join(work_dir, "inventory.json")
    inv = load_json(inv_path)
    series_dir = find_series_dir(case_dir, input_dir, inv)
    diagnostics["paths"]["series_dir"] = series_dir
    style_json = os.path.join(series_dir, "style.json") if series_dir else ""
    terms_csv = os.path.join(series_dir, "terms.csv") if series_dir else ""
    assets_map_in = os.path.join(series_dir, "assets_map.json") if series_dir else ""
    for k, p in (("style_json", style_json), ("terms_csv", terms_csv), ("assets_map_in", assets_map_in)):
        diagnostics["paths"][k] = p if p and os.path.exists(p) else ""

    if not isinstance(inv, dict) or not inv.get("figures"):
        skeleton = load_json(os.path.join(work_dir, "inventory_skeleton.json"), {}) or {}
        diagnostics["case_id"] = diagnostics["case_id"] or skeleton.get("case_id", "")
        raster_files = raster_files_in(series_dir)
        diagnostics["raster_only"] = bool(raster_files)
        diagnostics["raster_files"] = raster_files
        # still produce style_config if style.json is present (usable by SKILL Path B)
        tpl_style = os.path.join(TEMPLATES, "style_config.json")
        cfg_path = os.path.join(work_dir, "style_config.json")
        if style_json and os.path.exists(style_json):
            style_args = [case_path, tpl_style, cfg_path, style_json]
            run_script("build_style_config.py", style_args, work_dir, steps, quiet=opts["quiet"])
            if os.path.exists(cfg_path):
                shutil.copyfile(cfg_path, os.path.join(out_dir, "style_config.json"))
                diagnostics["phases"]["P2_style_config"] = "done"
        if raster_files:
            tpl_inv = {
                "case_id": diagnostics["case_id"],
                "source_dir": series_dir,
                "_instructions": "Fill this template with vision-inspected content; do not invent labels. "
                                 "Replace orientation/canvas/labels/nodes/connections/assets_used; "
                                 "then run path_b_finish.py.",
                "figures": [
                    {"id": os.path.splitext(os.path.basename(p))[0],
                     "source": p,
                     "svg": f"figures/{os.path.splitext(os.path.basename(p))[0]}.svg",
                     "png": f"figures/{os.path.splitext(os.path.basename(p))[0]}.png",
                     "orientation": "UNKNOWN_HORIZONTAL_OR_VERTICAL",
                     "canvas": {"width": 0, "height": 0},
                     "labels": [], "nodes": [], "connections": [], "assets_used": []}
                    for p in raster_files
                ],
                "asset_files": {
                    os.path.splitext(f)[0]: os.path.abspath(os.path.join(series_dir, f))
                    for f in sorted(os.listdir(series_dir))
                    if f.lower().endswith((".svg", ".png", ".jpg", ".jpeg"))
                    and os.path.abspath(os.path.join(series_dir, f)) not in set(raster_files)
                },
            }
            tpl_inv_path = os.path.join(work_dir, "raster_inventory_template.json")
            write_json(tpl_inv_path, tpl_inv)
            pbf = os.path.join(SCRIPTS, "path_b_finish.py")
            path_b = {
                "schema": "path_b_next_steps/v1",
                "case_id": diagnostics["case_id"],
                "reason": "no SVG series found; raster inputs require SKILL.md Path B",
                "raster_files": raster_files,
                "raster_inventory_template": tpl_inv_path,
                "style_json": diagnostics["paths"].get("style_json", ""),
                "style_config": os.path.join(out_dir, "style_config.json") if os.path.exists(os.path.join(out_dir, "style_config.json")) else "",
                "requirements": os.path.join(out_dir, "requirements.json") if os.path.exists(os.path.join(out_dir, "requirements.json")) else "",
                "steps": [
                    "1. Use the vision tool to inspect each raster figure (orientation, canvas, node count, verbatim labels, layout, connections, assets).",
                    f"2. Copy {tpl_inv_path} to <work>/inventory_manual.json and fill it; keep labels verbatim and never invent content.",
                    f"3. Optional prompt spec per figure: python {SCRIPTS}/inventory_to_prompt_spec.py <work>/inventory_manual.json <out>/style_config.json <work>/prompt_<id>.txt --figure <id> --reference <raster.png>",
                    f"4. Run: python {pbf} <work>/inventory_manual.json <out>/style_config.json <out> --work-dir <work> --source-dir {series_dir}",
                    "5. If an image/edit tool produced PNGs, add --generated-png-dir <dir> to step 4; otherwise step 4 keeps deterministic SVG+PNG fallback.",
                    "6. Check <out>/checks.json, visual_qa.json, diagnostics.json and result.json; record actual method/limits in result.json notes.",
                ],
            }
            write_json(os.path.join(work_dir, "path_b_next_steps.json"), path_b)
            diagnostics["path_b_next_steps"] = "path_b_next_steps.json"
            note = ("PATH B required: raster inputs detected (" + ", ".join(os.path.basename(x) for x in raster_files)
                    + "). run_case.py does not guess raster content; inspect visually, write inventory.json, "
                      "then use inventory_to_prompt_spec.py / svg_from_inventory.py as described in SKILL.md.")
            diagnostics["notes"] = note
            diagnostics["failures"].append("no SVG figures; raster-only input requires SKILL Path B")
            diagnostics["phases"]["P1_inventory"] = "blocked_raster_only"
            diagnostics["finished_at"] = utc_now()
            write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
            print(note)
            print(f"wrote {os.path.join(work_dir, 'path_b_next_steps.json')} and {os.path.join(out_dir, 'diagnostics.json')}")
            sys.exit(2)
        diagnostics["failures"].append("inspect_case produced no inventory.json figures")
        diagnostics["notes"] = "No SVG series or raster images found near case.json."
        diagnostics["phases"]["P1_inventory"] = "failed"
        diagnostics["finished_at"] = utc_now()
        print("ERROR: inspect_case produced no inventory.json (no SVG/raster series found near case.json)")
        write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
        sys.exit(1)

    diagnostics["case_id"] = inv.get("case_id") or diagnostics["case_id"]
    diagnostics["phases"]["P1_inventory"] = "done"
    diagnostics["environment"]["python_available"] = True

    # 2) style_config
    tpl_style = os.path.join(TEMPLATES, "style_config.json")
    cfg_path = os.path.join(work_dir, "style_config.json")
    style_args = [case_path, tpl_style, cfg_path]
    if style_json and os.path.exists(style_json):
        style_args.append(style_json)
    run_script("build_style_config.py", style_args, work_dir, steps, quiet=opts["quiet"])
    if not os.path.exists(cfg_path):
        diagnostics["failures"].append("build_style_config failed")
        diagnostics["notes"] = "build_style_config.py failed; no style_config.json produced."
        diagnostics["finished_at"] = utc_now()
        print("ERROR: build_style_config failed")
        write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
        sys.exit(1)
    shutil.copyfile(cfg_path, os.path.join(work_dir, "style_config_initial.json"))
    diagnostics["phases"]["P2_style_config"] = "done"
    diagnostics["warnings"].extend(load_json(cfg_path, {}).get("_warnings", []) or [])

    # 4) assets normalization
    asset_map_out = os.path.join(out_dir, "asset_map.json")
    norm_args = [assets_map_in if (assets_map_in and os.path.exists(assets_map_in)) else "-",
                 series_dir, asset_map_out, "--case-id", diagnostics["case_id"] or "",
                 "--style-config", cfg_path]
    run_script("normalize_assets_map.py", norm_args, work_dir, steps, quiet=opts["quiet"])
    if not os.path.exists(asset_map_out):
        write_json(asset_map_out, {"schema": "asset_map/v3", "case_id": diagnostics["case_id"],
                                   "mapping": [], "generated_by": "run_case.py fallback"})
    amap = load_json(asset_map_out, {}) or {}
    diagnostics["assets"] = {"mapping_count": len(amap.get("mapping", []) or []),
                             "unassigned": amap.get("unassigned_assets", [])}
    asset_expected_warns = asset_consistency_warnings(inv, amap)
    diagnostics["warnings"].extend(asset_expected_warns)
    diagnostics["phases"]["P3_assets_normalize"] = "done"

    # 5) deterministic auto translation of common UNMAPPED directives
    auto_report = {}
    if opts["auto_rules"]:
        rc, _, _ = run_script("auto_translate_rules.py", [cfg_path, inv_path, out_dir,
                                                          "--out", cfg_path,
                                                          "--report", os.path.join(work_dir, "auto_rules_report.json")],
                              work_dir, steps, quiet=opts["quiet"])
        auto_report = load_json(os.path.join(work_dir, "auto_rules_report.json"), {}) or {}
        diagnostics["auto_translation"] = {
            "auto_rules": len(auto_report.get("auto_rules", [])),
            "auto_ignored": len(auto_report.get("auto_ignored", [])),
            "left_unresolved": auto_report.get("left_unresolved", []),
        }
        if auto_report.get("auto_rules"):
            print(f"  auto-translated {len(auto_report['auto_rules'])} rule(s): "
                  + ", ".join(r["rule_id"] for r in auto_report["auto_rules"]))
    # worksheet for remaining unresolved entries (agent review)
    cfg_now = load_json(cfg_path, {}) or {}
    unresolved = [x for x in cfg_now.get("unmapped_resolution", []) or []
                  if isinstance(x, dict) and (not str(x.get("handling") or "").strip()
                                              or str(x.get("handling")).lower() in ("todo", "unresolved", "pending"))]
    if unresolved:
        run_script("make_rule_worksheet.py", [cfg_path, inv_path, out_dir,
                                              os.path.join(work_dir, "worksheet.json"),
                                              "--md", os.path.join(work_dir, "worksheet.md")],
                   work_dir, steps, quiet=opts["quiet"])
        diagnostics["worksheet"] = os.path.join(work_dir, "worksheet.json")
        diagnostics["warnings"].append(f"{len(unresolved)} UNMAPPED style.json field(s) still need review "
                                       f"(see worksheet.json / worksheet.md)")

    # 6) restyle
    restyle_args = [series_dir, cfg_path, out_dir]
    if terms_csv and os.path.exists(terms_csv):
        restyle_args += ["--terms", terms_csv]
    run_script("restyle_series_svg.py", restyle_args, work_dir, steps, quiet=opts["quiet"])
    style_out = os.path.join(out_dir, "style_config.json")
    shutil.copyfile(cfg_path, style_out)

    # 7) embed assets
    embed_reports = []
    if opts["embed"] and (amap.get("mapping") or []):
        for fig in inv.get("figures", []):
            fid = fig.get("id")
            svg_out = os.path.join(out_dir, "figures", f"{fid}.svg")
            if not os.path.exists(svg_out):
                continue
            rp = os.path.join(work_dir, f"embed_{fid}.json")
            run_script("embed_assets.py", [svg_out, asset_map_out, style_out,
                                           "--asset-dir", series_dir, "--report", rp],
                       work_dir, steps, quiet=opts["quiet"])
            er = load_json(rp, None)
            if er:
                embed_reports.append(er)
    diagnostics["embed_reports"] = embed_reports
    asset_warnings = []
    for er in embed_reports:
        for m in er.get("missing", []) or []:
            asset_warnings.append(f"asset not found / not embedded: {m}")
        for ew in er.get("warnings", []) or []:
            asset_warnings.append(str(ew))
        for pl in er.get("placements", []) or []:
            to = pl.get("text_overlap")
            if isinstance(to, (int, float)) and to > 0:
                asset_warnings.append(f"asset {pl.get('asset_id')} overlaps text (score {to}) in {pl.get('figure_id')}")
    diagnostics["warnings"].extend(asset_warnings)

    # 8) render PNG
    render_reports = []
    if opts["render"]:
        for fig in inv.get("figures", []):
            fid = fig.get("id")
            svg_out = os.path.join(out_dir, "figures", f"{fid}.svg")
            png_out = os.path.join(out_dir, "figures", f"{fid}.png")
            if not os.path.exists(svg_out):
                continue
            rp = os.path.join(work_dir, "render", f"{fid}.json")
            run_script("render_svg_png.py", [svg_out, png_out, "--backend", opts["render_backend"],
                                             "--report", rp], work_dir, steps, timeout=300,
                       quiet=opts["quiet"])
            rr = load_json(rp, None)
            if rr:
                render_reports.append(rr)
    diagnostics["render_reports"] = render_reports

    # 9) verify
    verify_args = [inv_path, style_out, out_dir]
    if terms_csv and os.path.exists(terms_csv):
        verify_args += ["--terms", terms_csv]
    verify_args += ["--assets-map", asset_map_out]
    oc_candidates = [os.path.join(case_dir, "output_contract.json"),
                     os.path.join(input_dir, "output_contract.json")]
    oc_path = next((p for p in oc_candidates if os.path.exists(p)), "")
    if oc_path:
        verify_args.append(oc_path)
    verify_rc, _, _ = run_script("verify_figures.py", verify_args, work_dir, steps, quiet=opts["quiet"])
    checks = load_json(os.path.join(out_dir, "checks.json"), {}) or {}
    diagnostics["verify"] = {"rc": verify_rc, "all_pass": checks.get("all_pass")}

    # 10) visual QA
    vqa_rc, _, _ = run_script("visual_qa.py", [inv_path, style_out, out_dir,
                                               "--render-dir", os.path.join(work_dir, "render"),
                                               "--report", os.path.join(out_dir, "visual_qa.json")],
                              work_dir, steps, quiet=opts["quiet"])
    vqa = load_json(os.path.join(out_dir, "visual_qa.json"), {}) or {}
    diagnostics["visual_qa"] = vqa.get("summary", {"ok": vqa_rc == 0})
    if not vqa.get("ok", True):
        diagnostics["warnings"].append("visual_qa reported error-level issues (see visual_qa.json)")

    # 11) per-figure diagnostics
    figures_summary = []
    for fig in inv.get("figures", []):
        fid = fig.get("id")
        rv = next((r for r in render_reports if os.path.splitext(os.path.basename(r.get("svg", "")))[0] == fid), {})
        ev = next((e for e in embed_reports if e.get("figure_id") == fid), {})
        figures_summary.append({
            "id": fid,
            "svg": f"figures/{fid}.svg" if os.path.exists(os.path.join(out_dir, "figures", f"{fid}.svg")) else "",
            "png": f"figures/{fid}.png" if os.path.exists(os.path.join(out_dir, "figures", f"{fid}.png")) else "",
            "png_backend": rv.get("backend", ""),
            "stdlib_info": rv.get("stdlib_info", {}),
            "render_warnings": rv.get("warnings", []),
            "assets_embedded": ev.get("embedded_assets", []),
            "placements": ev.get("placements", []),
            "orientation": fig.get("orientation", ""),
            "objects": fig.get("objects", {}),
            "labels_count": len(fig.get("labels", [])),
        })
    diagnostics["figures"] = figures_summary
    audit_warnings = []
    rr = load_json(os.path.join(out_dir, "restyle_report.json"), {}) or {}
    for fr in rr.get("figures", []):
        for w in (fr.get("svg_audit") or {}).get("warnings", []) or []:
            audit_warnings.append(f"{fr.get('figure_id')}: {w}")
    diagnostics["svg_audit_warnings"] = audit_warnings

    # 12) template-aligned diagnostics views (style coverage / svg audit / environment)
    cfg_final = load_json(cfg_path, {}) or {}
    coverage = cfg_final.get("coverage", []) if isinstance(cfg_final.get("coverage"), list) else []
    unmapped_entries = cfg_final.get("unmapped_resolution", []) if isinstance(cfg_final.get("unmapped_resolution"), list) else []
    cov_summary = cfg_final.get("coverage_summary", {}) if isinstance(cfg_final.get("coverage_summary"), dict) else {}
    unmapped_paths = [str(c.get("path")) for c in coverage if isinstance(c, dict) and c.get("status") == "UNMAPPED"]
    if not unmapped_paths:
        unmapped_paths = [str(e.get("path")) for e in unmapped_entries if isinstance(e, dict) and e.get("path")]
    mapped_n = sum(1 for c in coverage if isinstance(c, dict) and c.get("status") == "mapped")
    if not coverage:
        mapped_n = cov_summary.get("mapped", cov_summary.get("mapped_count", 0)) or 0
    rules_list = cfg_final.get("custom_rules", []) if isinstance(cfg_final.get("custom_rules"), list) else []
    handlings = []
    needs_redraw = []
    for e in unmapped_entries:
        if not isinstance(e, dict):
            continue
        h = str(e.get("handling") or "").strip()
        if h:
            handlings.append(h)
        if h.lower() == "needs_redraw":
            needs_redraw.append(str(e.get("path")))

    def series_check(key):
        for r in checks.get("figures", []):
            if key in (r.get("checks") or {}):
                return (r.get("checks") or {}).get(key, {}).get("pass")
        return None

    diagnostics["style_coverage"] = {
        "mapped": mapped_n,
        "unmapped": len(unmapped_paths),
        "unmapped_paths": unmapped_paths,
        "unmapped_handling": ", ".join(sorted(set(handlings))),
        "worksheet_used": bool(diagnostics.get("worksheet")),
        "custom_rules_count": len(rules_list),
        "shape_rules_count": sum(1 for r in rules_list if isinstance(r, dict) and r.get("shape")),
        "needs_redraw_paths": needs_redraw,
        "c13_custom_rules_pass": series_check("c13_custom_rules"),
        "c14_unmapped_resolution_pass": series_check("c14_unmapped_resolution"),
    }
    audit_summary = {"style_blocks_inlined": 0, "css_rules_applied": 0, "css_rules_skipped": 0,
                     "use_count": 0, "symbol_count": 0, "marker_count": 0, "warnings": audit_warnings}
    for fr in rr.get("figures", []):
        aud = fr.get("svg_audit") or {}
        css = aud.get("css") if isinstance(aud.get("css"), dict) else {}
        audit_summary["style_blocks_inlined"] += int(css.get("style_blocks") or 0)
        audit_summary["css_rules_applied"] += int(css.get("css_rules_applied") or 0)
        audit_summary["css_rules_skipped"] += int(css.get("css_rules_skipped") or 0)
        audit_summary["use_count"] += int(aud.get("use") or 0)
        audit_summary["symbol_count"] += int(aud.get("symbol") or 0)
        audit_summary["marker_count"] += int(aud.get("marker") or 0)
    diagnostics["svg_audit"] = audit_summary

    backends = sorted({r.get("backend") for r in render_reports if r.get("backend")})
    engines = sorted({(r.get("stdlib_info") or {}).get("text_engine")
                      for r in render_reports if (r.get("stdlib_info") or {}).get("text_engine")})
    placeholder_any = any(
        int((r.get("stdlib_info") or {}).get("placeholder_glyphs") or 0) > 0
        or any("placeholder boxes" in str(w) for w in (r.get("warnings") or []))
        for r in render_reports)
    diagnostics["environment"]["png_backend_used"] = ", ".join(backends)
    diagnostics["environment"]["stdlib_text_engine"] = ", ".join(engines)
    diagnostics["environment"]["used_stdlib_placeholder_glyphs"] = placeholder_any
    diagnostics["phases"]["P4_restyle_and_render"] = "done" if opts["render"] else "skipped"
    diagnostics["phases"]["P5_verify"] = "done" if checks else "failed"

    # 13) build_result (after diagnostics.json exists so it is referenced), contract check + honest status
    stages = diagnostics["steps"]
    write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
    run_script("build_result.py", [case_path, out_dir, os.path.join(TEMPLATES, "result.json")],
               work_dir, steps, quiet=opts["quiet"])
    result_path = os.path.join(out_dir, "result.json")
    result_obj = load_json(result_path, {}) or {}
    treq = load_json(os.path.join(out_dir, "requirements.json"), {}) or {}
    contract_check = check_requirements(treq, out_dir, result_obj)
    diagnostics["contract_check"] = contract_check
    if contract_check["missing_required_files"]:
        diagnostics["warnings"].append("required files missing: " + str(contract_check["missing_required_files"]))
    if contract_check["missing_result_fields"]:
        diagnostics["warnings"].append("mandatory result fields empty: " + str(contract_check["missing_result_fields"]))
    diagnostics["steps"] = stages
    diagnostics["failures"] = [s for s in steps if s["rc"] not in (0, 1)]
    if not checks.get("all_pass", False):
        diagnostics["failures"].append({"script": "verify_figures.py", "detail": "some checks failed (see checks.json)"})

    status_reasons = []
    if checks and not checks.get("all_pass", False):
        status_reasons.append("verify_figures checks failed")
    if vqa and not vqa.get("ok", True):
        status_reasons.append("visual_qa reported error-level issues")
    if contract_check["missing_required_files"]:
        status_reasons.append("required files missing: " + ", ".join(contract_check["missing_required_files"]))
    if contract_check["missing_result_fields"]:
        status_reasons.append("mandatory result fields missing: " + ", ".join(contract_check["missing_result_fields"]))
    result_obj = load_json(result_path, {}) or {}
    if result_path and os.path.exists(result_path):
        result_obj["diagnostics"] = "diagnostics.json"
        result_obj["requirements"] = "requirements.json" if os.path.exists(os.path.join(out_dir, "requirements.json")) else ""
        if os.path.exists(os.path.join(out_dir, "visual_qa.json")):
            result_obj["visual_qa"] = "visual_qa.json"
        result_obj["status"] = "completed" if not status_reasons else "partial"
        if status_reasons:
            result_obj["status_reasons"] = status_reasons
        base_notes = result_obj.get("notes") or "figure-series-style-unifier v3.4 run_case.py pipeline; see diagnostics.json"
        if status_reasons:
            result_obj["notes"] = base_notes + " Status partial: " + "; ".join(status_reasons) + "."
        else:
            result_obj["notes"] = base_notes
        try:
            if SCRIPTS not in sys.path:
                sys.path.insert(0, SCRIPTS)
            import build_result as br
            result_obj["github_url"] = br.github_url_of(out_dir) or result_obj.get("github_url", "")
            txt = br.make_summary_markdown(result_obj, out_dir, load_json(case_path, {}) or {})
            result_obj["summary_markdown"] = txt
            with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
                f.write(txt)
        except Exception:
            pass
        write_json(result_path, result_obj)
    diagnostics["status"] = "completed" if not status_reasons else "partial"
    diagnostics["status_reasons"] = status_reasons
    diagnostics["phases"]["P6_deliver"] = "done" if os.path.exists(result_path) else "failed"
    diagnostics["finished_at"] = utc_now()
    diagnostics["generated_at"] = diagnostics["finished_at"]
    diagnostics["notes"] = (
        f"case={diagnostics['case_id']} figures={len(inv.get('figures', []))} "
        f"verify_all_pass={checks.get('all_pass')} visual_qa_ok={vqa.get('ok')} "
        f"auto_rules={len(auto_report.get('auto_rules', [])) if auto_report else 0} "
        f"unresolved={len(unresolved)} status={diagnostics['status']}"
        + ("; " + "; ".join(status_reasons) if status_reasons else "")
    )
    write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
    if opts["report"]:
        write_json(opts["report"], diagnostics)

    # final summary
    auto_n = len(auto_report.get("auto_rules", [])) if auto_report else 0
    print("=" * 60)
    print(f"run_case summary: case={diagnostics['case_id']} figures={len(inv.get('figures', []))} "
          f"auto_rules={auto_n} unresolved={len(unresolved)} verify_all_pass={checks.get('all_pass')} "
          f"visual_qa_ok={vqa.get('ok')}")
    if checks.get("all_pass") is not True:
        for r in checks.get("figures", []):
            for k, ch in r.get("checks", {}).items():
                if ch.get("pass") is False:
                    print(f"  CHECK FAIL {r.get('figure')}.{k}: {ch.get('detail')}")
    for w in diagnostics["warnings"][:6]:
        print(f"  WARN: {w}")
    print(f"outputs: {out_dir} (result.json, checks.json, diagnostics.json, visual_qa.json)")
    print("=" * 60)


if __name__ == "__main__":
    main()
