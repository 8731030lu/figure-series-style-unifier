#!/usr/bin/env python3
"""path_b_finish.py <inventory.json> <style_config.json> <out_dir>
                    [--work-dir DIR] [--source-dir DIR] [--asset-map PATH]
                    [--case case.json] [--render-backend auto|stdlib|...]
                    [--generated-png-dir DIR] [--no-render] [--quiet]

v3.4.1 one-command closure for SKILL Path B (raster-only inputs / new figures):
after the runtime agent writes a manually inspected inventory.json, this runs
svg_from_inventory -> optional asset embedding -> render -> verify_figures ->
visual_qa -> diagnostics.json -> build_result/result.json. It never invents
scientific content and never hides failures; missing labels/checks surface in
checks.json, visual_qa.json and result status. Stdlib only.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(os.path.dirname(SCRIPTS), "templates")
RASTER_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


def run_script(name, args, cwd, steps, timeout=300, quiet=False):
    script = os.path.join(SCRIPTS, name)
    cmd = [sys.executable, script] + [str(a) for a in args]
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
        rc, out_t, err_t = p.returncode, p.stdout or "", p.stderr or ""
    except Exception as e:  # noqa
        rc, out_t, err_t = -1, "", str(e)
    entry = {"script": name, "args": [str(a) for a in args], "rc": rc,
             "stdout_tail": "\n".join(out_t.strip().splitlines()[-8:]),
             "stderr_tail": "\n".join(err_t.strip().splitlines()[-8:]) if err_t.strip() else ""}
    steps.append(entry)
    if not quiet:
        print(f"[{name}] {'OK' if rc == 0 else 'RC=' + str(rc)}")
        for ln in entry["stdout_tail"].splitlines()[-2:]:
            print("   " + ln)
    return rc, out_t, err_t


def find_case_near(inv_path, source_dir, explicit):
    if explicit:
        return os.path.abspath(explicit) if os.path.exists(explicit) else ""
    cands = []
    if source_dir:
        cur = os.path.abspath(source_dir)
        for _ in range(5):
            cands.append(os.path.join(cur, "case.json"))
            cur = os.path.dirname(cur)
    cur = os.path.dirname(os.path.abspath(inv_path))
    for _ in range(4):
        cands.append(os.path.join(cur, "case.json"))
        cur = os.path.dirname(cur)
    for p in cands:
        if os.path.exists(p):
            return p
    return ""


def build_asset_map(inv, out_dir, source_dir):
    """Derive a minimal canonical mapping from a Path B inventory when possible."""
    asset_files = inv.get("asset_files") if isinstance(inv.get("asset_files"), dict) else {}
    used = {}
    for fig in inv.get("figures", []) or []:
        fid = fig.get("id")
        if not fid:
            continue
        ids = []
        for k in ("assets_used", "assets_expected"):
            v = fig.get(k)
            if isinstance(v, list):
                ids.extend(str(x) for x in v if x)
        for n in fig.get("nodes", []) or []:
            if n.get("asset"):
                ids.append(str(n["asset"]))
            if isinstance(n.get("assets"), list):
                ids.extend(str(x) for x in n["assets"] if x)
        for aid in ids:
            used.setdefault(aid, set()).add(fid)
    if not used and asset_files:
        for aid in asset_files:
            used.setdefault(str(aid), set())
    if not used:
        return None
    mapping = []
    for aid in sorted(used):
        path = asset_files.get(aid) if isinstance(asset_files.get(aid), str) else ""
        if not path and source_dir and os.path.isdir(source_dir):
            for f in sorted(os.listdir(source_dir)):
                stem = os.path.splitext(f)[0]
                if stem == aid and f.lower().endswith((".svg", ".png", ".jpg", ".jpeg")):
                    path = os.path.join(source_dir, f)
                    break
        if not path or not os.path.exists(path):
            continue
        mapping.append({"asset_id": aid, "figures": sorted(used.get(aid, [])),
                        "source_file": os.path.abspath(path), "confidence": "inventory"})
    if not mapping:
        return None
    amap = {"schema": "asset_map/v3", "case_id": inv.get("case_id", ""),
            "mapping": mapping, "unassigned_assets": [],
            "generated_by": "path_b_finish.py inventory-derived"}
    out = os.path.join(out_dir, "asset_map.json")
    write_json(out, amap)
    return out


def main():
    args = sys.argv[1:]
    opts = {"work_dir": None, "source_dir": None, "asset_map": None, "case": None,
            "render_backend": os.environ.get("SVG2PNG_BACKEND", "auto"),
            "generated_png_dir": None, "render": True, "quiet": False}
    pos = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--work-dir" and i + 1 < len(args):
            opts["work_dir"] = os.path.abspath(args[i + 1]); i += 2
        elif a == "--source-dir" and i + 1 < len(args):
            opts["source_dir"] = os.path.abspath(args[i + 1]); i += 2
        elif a == "--asset-map" and i + 1 < len(args):
            opts["asset_map"] = os.path.abspath(args[i + 1]); i += 2
        elif a == "--case" and i + 1 < len(args):
            opts["case"] = os.path.abspath(args[i + 1]); i += 2
        elif a == "--render-backend" and i + 1 < len(args):
            opts["render_backend"] = args[i + 1]; i += 2
        elif a == "--generated-png-dir" and i + 1 < len(args):
            opts["generated_png_dir"] = os.path.abspath(args[i + 1]); i += 2
        elif a == "--no-render":
            opts["render"] = False; i += 1
        elif a == "--quiet":
            opts["quiet"] = True; i += 1
        else:
            pos.append(a); i += 1
    if len(pos) < 3:
        print("usage: path_b_finish.py <inventory.json> <style_config.json> <out_dir> "
              "[--work-dir DIR] [--source-dir DIR] [--asset-map PATH] [--case case.json] "
              "[--render-backend ...] [--generated-png-dir DIR] [--no-render] [--quiet]")
        sys.exit(2)
    inv_path, cfg_path, out_dir = [os.path.abspath(p) for p in pos[:3]]
    work_dir = opts["work_dir"] or os.path.join(os.path.dirname(out_dir), "work_path_b")
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "figures"), exist_ok=True)
    os.makedirs(os.path.join(work_dir, "render"), exist_ok=True)
    inv = load_json(inv_path, None)
    cfg = load_json(cfg_path, None)
    if not isinstance(inv, dict) or not inv.get("figures"):
        print(f"ERROR: inventory has no figures: {inv_path}")
        sys.exit(1)
    if not isinstance(cfg, dict):
        print(f"ERROR: style_config unreadable: {cfg_path}")
        sys.exit(1)

    steps = []
    diagnostics = {
        "schema": "diagnostics/v3.4",
        "note": "Generated by path_b_finish.py (v3.4.1 Path B closure); manual inventory is preserved verbatim.",
        "case_id": inv.get("case_id", ""),
        "started_at": utc_now(), "finished_at": "", "generated_at": "",
        "pipeline": "v3.4.1-path-b-finish",
        "skill_dir": os.path.dirname(SCRIPTS),
        "cwd": os.getcwd(),
        "paths": {"inventory": inv_path, "style_config": cfg_path, "work": work_dir,
                  "output": out_dir, "source_dir": opts["source_dir"] or ""},
        "environment": {"python_available": True, "image_tool": "",
                        "image_tool_reference_mode": "", "png_backend_used": "",
                        "tool_inventory": "", "cjk_font_available": False,
                        "freetype_available": False, "stdlib_text_engine": "",
                        "used_stdlib_placeholder_glyphs": False},
        "phases": {"P0_input_discovery": "done", "P1_inventory": "done",
                   "P2_style_config": "done", "P3_assets_normalize": "pending",
                   "P4_restyle_and_render": "pending", "P5_verify": "pending",
                   "P6_deliver": "pending"},
        "style_coverage": {}, "svg_audit": {},
        "budget": {"model_requests_used_approx": 0, "regeneration_hits": 0,
                   "degradation_triggered": False},
        "steps": steps, "warnings": [], "failures": [],
        "path_b": True, "manual_inventory": inv_path,
    }

    style_out = os.path.join(out_dir, "style_config.json")
    if os.path.abspath(cfg_path) != os.path.abspath(style_out):
        shutil.copyfile(cfg_path, style_out)

    # 1) deterministic SVG writer from manual inventory
    rc_s, _, _ = run_script("svg_from_inventory.py", [inv_path, style_out, out_dir],
                            work_dir, steps, quiet=opts["quiet"])
    if rc_s != 0:
        diagnostics["failures"].append("svg_from_inventory failed")
        diagnostics["finished_at"] = utc_now()
        write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
        sys.exit(1)

    # 2) assets: explicit map wins, else existing output map, else inventory-derived
    asset_map_out = os.path.join(out_dir, "asset_map.json")
    if opts["asset_map"] and os.path.exists(opts["asset_map"]):
        shutil.copyfile(opts["asset_map"], asset_map_out)
    elif not os.path.exists(asset_map_out):
        derived = build_asset_map(inv, out_dir, opts["source_dir"])
        if not derived:
            write_json(asset_map_out, {"schema": "asset_map/v3", "case_id": diagnostics["case_id"],
                                       "mapping": [], "generated_by": "path_b_finish.py"})
    amap = load_json(asset_map_out, {}) or {}
    embed_reports = []
    if (amap.get("mapping") or []):
        asset_dir = opts["source_dir"] or os.path.dirname(inv_path)
        for fig in inv.get("figures", []):
            fid = fig.get("id")
            svg_out = os.path.join(out_dir, fig.get("svg") or f"figures/{fid}.svg")
            if not os.path.exists(svg_out):
                continue
            rp = os.path.join(work_dir, f"embed_{fid}.json")
            run_script("embed_assets.py", [svg_out, asset_map_out, style_out,
                                            "--asset-dir", asset_dir, "--report", rp],
                       work_dir, steps, quiet=opts["quiet"])
            er = load_json(rp, None)
            if er:
                embed_reports.append(er)
    for er in embed_reports:
        diagnostics["warnings"].extend(str(x) for x in er.get("warnings", []) or [])
        for m in er.get("missing", []) or []:
            diagnostics["warnings"].append(f"asset not embedded: {m}")
    diagnostics["embed_reports"] = embed_reports
    diagnostics["phases"]["P3_assets_normalize"] = "done"

    # 3) PNG: copied generated images when supplied, otherwise deterministic render
    render_reports = []
    if opts["render"]:
        gen_dir = opts["generated_png_dir"]
        for fig in inv.get("figures", []):
            fid = fig.get("id")
            svg_out = os.path.join(out_dir, fig.get("svg") or f"figures/{fid}.svg")
            png_out = os.path.join(out_dir, fig.get("png") or f"figures/{fid}.png")
            if not os.path.exists(svg_out):
                continue
            copied = False
            if gen_dir and os.path.isdir(gen_dir):
                for ext in (".png", ".jpg", ".jpeg", ".webp"):
                    gp = os.path.join(gen_dir, fid + ext)
                    if os.path.exists(gp):
                        if ext != ".png":
                            diagnostics["warnings"].append(
                                f"generated {os.path.basename(gp)} copied as {os.path.basename(png_out)}; "
                                f"extension change recorded honestly")
                        shutil.copyfile(gp, png_out)
                        copied = True
                        break
            if copied:
                continue
            rp = os.path.join(work_dir, "render", f"{fid}.json")
            run_script("render_svg_png.py", [svg_out, png_out, "--backend", opts["render_backend"],
                                             "--report", rp], work_dir, steps, quiet=opts["quiet"])
            rr = load_json(rp, None)
            if rr:
                render_reports.append(rr)
    diagnostics["render_reports"] = render_reports
    diagnostics["generated_png_dir"] = opts["generated_png_dir"] or ""

    # 4) verify + visual QA
    verify_args = [inv_path, style_out, out_dir, "--assets-map", asset_map_out]
    verify_rc, _, _ = run_script("verify_figures.py", verify_args, work_dir, steps,
                                 quiet=opts["quiet"])
    checks = load_json(os.path.join(out_dir, "checks.json"), {}) or {}
    diagnostics["verify"] = {"rc": verify_rc, "all_pass": checks.get("all_pass")}
    vqa_rc, _, _ = run_script("visual_qa.py", [inv_path, style_out, out_dir,
                                               "--render-dir", os.path.join(work_dir, "render"),
                                               "--report", os.path.join(out_dir, "visual_qa.json")],
                              work_dir, steps, quiet=opts["quiet"])
    vqa = load_json(os.path.join(out_dir, "visual_qa.json"), {}) or {}
    diagnostics["visual_qa"] = vqa.get("summary", {"ok": vqa_rc == 0})
    if not vqa.get("ok", True):
        diagnostics["warnings"].append("visual_qa reported error-level issues (see visual_qa.json)")

    backends = sorted({r.get("backend") for r in render_reports if r.get("backend")})
    engines = sorted({(r.get("stdlib_info") or {}).get("text_engine")
                      for r in render_reports if (r.get("stdlib_info") or {}).get("text_engine")})
    diagnostics["environment"]["png_backend_used"] = ", ".join(backends) or (
        "generated-png" if opts["generated_png_dir"] else "")
    diagnostics["environment"]["stdlib_text_engine"] = ", ".join(engines)
    diagnostics["phases"]["P4_restyle_and_render"] = "done" if opts["render"] else "skipped"
    diagnostics["phases"]["P5_verify"] = "done" if checks else "failed"
    diagnostics["failures"] = [s for s in steps if s["rc"] not in (0, 1)]
    if not checks.get("all_pass", False):
        diagnostics["failures"].append({"script": "verify_figures.py",
                                        "detail": "some checks failed (see checks.json)"})
    diagnostics["style_coverage"] = {"mapped": 0, "unmapped": 0, "unmapped_paths": [],
                                     "worksheet_used": False, "custom_rules_count": 0,
                                     "shape_rules_count": 0, "needs_redraw_paths": []}

    # 5) result + final diagnostics
    case_path = find_case_near(inv_path, opts["source_dir"], opts["case"])
    if not case_path:
        case_path = os.path.join(work_dir, "case_min.json")
        write_json(case_path, {"case_id": inv.get("case_id", "")})
    write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)
    run_script("build_result.py", [case_path, out_dir, os.path.join(TEMPLATES, "result.json")],
               work_dir, steps, quiet=opts["quiet"])
    result_path = os.path.join(out_dir, "result.json")
    result_obj = load_json(result_path, {}) or {}
    status_reasons = []
    if checks and not checks.get("all_pass", False):
        status_reasons.append("verify_figures checks failed")
    if vqa and not vqa.get("ok", True):
        status_reasons.append("visual_qa reported error-level issues")
    if result_path and os.path.exists(result_path):
        result_obj["diagnostics"] = "diagnostics.json"
        if os.path.exists(os.path.join(out_dir, "visual_qa.json")):
            result_obj["visual_qa"] = "visual_qa.json"
        result_obj["status"] = "completed" if not status_reasons else "partial"
        if status_reasons:
            result_obj["status_reasons"] = status_reasons
        base_notes = result_obj.get("notes") or "figure-series-style-unifier path_b_finish.py pipeline"
        result_obj["notes"] = (base_notes + (" Status partial: " + "; ".join(status_reasons) + "."
                                             if status_reasons else ""))
        # keep summary_markdown/summary.md synced with final status/notes
        try:
            if SCRIPTS not in sys.path:
                sys.path.insert(0, SCRIPTS)
            import build_result as br
            case_obj = load_json(case_path, {})
            txt = br.make_summary_markdown(result_obj, out_dir, case_obj)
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
        f"PATH B closure: case={diagnostics['case_id']} figures={len(inv.get('figures', []))} "
        f"verify_all_pass={checks.get('all_pass')} visual_qa_ok={vqa.get('ok')} status={diagnostics['status']}"
        + ("; " + "; ".join(status_reasons) if status_reasons else ""))
    write_json(os.path.join(out_dir, "diagnostics.json"), diagnostics)

    print("=" * 60)
    print(f"path_b_finish summary: case={diagnostics['case_id']} figures={len(inv.get('figures', []))} "
          f"verify_all_pass={checks.get('all_pass')} visual_qa_ok={vqa.get('ok')} status={diagnostics['status']}")
    for w in diagnostics["warnings"][:6]:
        print(f"  WARN: {w}")
    print(f"outputs: {out_dir} (result.json, checks.json, diagnostics.json, visual_qa.json)")
    print("=" * 60)
    sys.exit(0 if os.path.exists(result_path) and os.path.exists(os.path.join(out_dir, "diagnostics.json")) else 1)


if __name__ == "__main__":
    main()
