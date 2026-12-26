#!/usr/bin/env python3
"""extract_requirements.py <case.json> <task.md|-> <out_requirements.json>

v3.4 deterministic requirements extractor for hidden-case contracts:
  * recursively finds contract-like objects in case.json and collects
    mandatory result field names (same tolerant rules as build_result.py),
    required file names (require_files/files/deliverables/...), directory hints
    and allowed formats;
  * scans task.md for mentioned file names and verbatim constraint lines
    (must / 必须 / 不得 / 不要 / 保留 / 禁止 / at least / do not ...);
  * writes a checklist JSON consumed by run_case.py and diagnostics.json.
Stdlib only.
"""
import json
import os
import re
import sys

REQ_FILE_KEYS = ("require_files", "required_files", "requirefiles", "requiredfiles",
                 "deliverables", "deliverable_files", "required_outputs", "output_files",
                 "outputfiles", "artifacts", "files_to_deliver", "files", "交付文件", "交付物", "必需文件")
REQ_FIELD_KEYS = ("fields", "required_fields", "result_fields", "require", "mandatory",
                  "必填", "required", "properties")
CONSTRAINT_HINTS = ("必须", "不得", "不要", "禁止", "需", "保留", "至少", "最多", "不能",
                    "必须使用", "务必", "must", "must not", "do not", "don't", "required",
                    "should", "at least", "at most", "preserve", "keep", "never")
FILE_RE = re.compile(r"[A-Za-z0-9_./\-\u4e00-\u9fff]+\.(?:svg|png|json|jsonl|csv|tsv|md|txt|ya?ml|toml|py|sh|js|html|css|pdf|docx?|pptx?)")
DIR_RE = re.compile(r"(?:figures?|assets?|output|working|work)/|/app/[A-Za-z0-9_./\-]+")


def find_contract_objects(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if ("contract" in kl or "output" in kl or "交付" in str(k) or "required" in kl):
                if isinstance(v, (dict, list)):
                    out.append(v)
            find_contract_objects(v, out)
    elif isinstance(obj, list):
        for v in obj:
            find_contract_objects(v, out)


def collect_fields(obj, out):
    if isinstance(obj, dict):
        for key in REQ_FIELD_KEYS:
            v = obj.get(key)
            if isinstance(v, list):
                for x in v:
                    if isinstance(x, str) and x.strip():
                        out.setdefault(x.strip(), None)
            elif isinstance(v, dict):
                for x in v.keys():
                    if isinstance(x, str) and x.strip():
                        out.setdefault(x.strip(), None)
        for v in obj.values():
            collect_fields(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_fields(v, out)


def collect_files(obj, out):
    if isinstance(obj, dict):
        for key in REQ_FILE_KEYS:
            v = obj.get(key)
            if isinstance(v, list):
                for x in v:
                    if isinstance(x, str):
                        out["files"].add(x.strip())
                    elif isinstance(x, dict):
                        for kk in ("path", "file", "name", "filename"):
                            if isinstance(x.get(kk), str):
                                out["files"].add(x[kk].strip())
            elif isinstance(v, str):
                out["files"].add(v.strip())
            elif isinstance(v, dict):
                for kk in v.keys():
                    if isinstance(kk, str):
                        out["files"].add(kk.strip())
        for kk in ("figures_dir", "assets_dir", "output_dir", "work_dir"):
            v = obj.get(kk)
            if isinstance(v, str) and v.strip():
                out["dirs"].add(v.strip())
        for kk in ("formats", "file_types", "extensions"):
            v = obj.get(kk)
            if isinstance(v, list):
                for x in v:
                    if isinstance(x, str):
                        out["formats"].add(x.strip())
        for v in obj.values():
            collect_files(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_files(v, out)


def case_id_of(case):
    for k in ("case_id", "id", "challenge_id"):
        v = case.get(k) if isinstance(case, dict) else None
        if isinstance(v, str) and v:
            return v
    return ""


def scan_task_md(text):
    files = []
    constraints = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        for m in FILE_RE.finditer(s):
            f = m.group(0).strip(".,;:，。；：")
            if f and f not in files:
                files.append(f)
        low = s.lower()
        if any(h in s or h in low for h in CONSTRAINT_HINTS):
            if len(s) <= 300:
                constraints.append(s)
            else:
                constraints.append(s[:300] + "...")
    return files, constraints[:60]


def main():
    if len(sys.argv) < 4:
        print("usage: extract_requirements.py <case.json> <task.md|-> <out_requirements.json>")
        sys.exit(2)
    case_path, task_path, out_path = sys.argv[1:4]
    with open(case_path, encoding="utf-8-sig") as f:
        case = json.load(f)
    contracts = []
    find_contract_objects(case, contracts)
    mandatory = {}
    cf = {"files": set(), "dirs": set(), "formats": set()}
    for c in contracts:
        collect_fields(c, mandatory)
        collect_files(c, cf)
    task_text = ""
    if task_path and task_path != "-" and os.path.exists(task_path):
        with open(task_path, encoding="utf-8-sig", errors="replace") as f:
            task_text = f.read()
    task_files, constraints = scan_task_md(task_text)
    req = {
        "schema": "requirements/v1",
        "case_id": case_id_of(case),
        "case_path": os.path.abspath(case_path),
        "task_path": os.path.abspath(task_path) if task_path != "-" else "",
        "mandatory_result_fields": sorted(mandatory.keys()),
        "required_files": sorted(cf["files"]),
        "dir_hints": sorted(cf["dirs"]),
        "formats": sorted(cf["formats"]),
        "task_files_mentioned": task_files,
        "task_constraints": constraints,
        "contract_field_count": len(mandatory),
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(req, f, ensure_ascii=False, indent=2)
    print(f"wrote {out_path}: fields={len(req['mandatory_result_fields'])} "
          f"files={len(req['required_files'])} task_files={len(task_files)} "
          f"constraints={len(constraints)}")


if __name__ == "__main__":
    main()
