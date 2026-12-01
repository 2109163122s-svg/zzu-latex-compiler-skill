#!/usr/bin/env python3
"""Deterministic 7-dimension LaTeX Writing & Compilation verifier."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import ingest_latex
import latex_engine

PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|XXX|PLACEHOLDER)\b", re.I)
RULES_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "references", "latex_rules.json")


def verify(inv: dict, draft: dict, compile_rec: dict | None = None, strict: bool = False, pedantic: bool = False, require_compile: bool = False) -> dict:
    errors, warnings = [], []
    rules = json.load(open(RULES_PATH, encoding="utf-8"))

    # Build baseline line lookup: (rel_path, line_no) -> original text
    orig_files = {}
    for f in inv.get("files", []):
        orig_files[f["rel_path"]] = {ln["line"]: ln["text"] for ln in f.get("lines", [])}

    if not orig_files or inv.get("total_lines", 0) == 0 or not any(
        t.strip() for lm in orig_files.values() for t in lm.values()
    ):
        errors.append({"code": "empty_tex_source", "detail": "No non-empty LaTeX lines in tex_inventory.json"})

    # 1. Verify tex_edits[] against original baseline & check placeholders/reasons
    edits = draft.get("tex_edits") or []
    for ed in edits:
        eid = ed.get("edit_id", "?")
        rf = ed.get("file", "")
        lno = ed.get("line", 0)
        orig = ed.get("original", "")
        upd = ed.get("updated", "")
        reason = (ed.get("reason") or "").strip()

        if rf in orig_files and lno in orig_files[rf]:
            base_line = orig_files[rf][lno]
            if orig.strip() != base_line.strip():
                errors.append({"code": "original_mismatch", "edit_id": eid, "file": rf, "line": lno,
                               "detail": f"{eid} ({rf}:{lno}): original does not match tex_inventory.json"})
        if PLACEHOLDER_RE.search(upd) or PLACEHOLDER_RE.search(reason):
            errors.append({"code": "placeholder_found", "edit_id": eid, "detail": f"Placeholder found in {eid}"})
        if not upd.strip():
            errors.append({"code": "empty_updated", "edit_id": eid, "detail": f"Empty updated line in {eid}"})
        if upd.strip() != orig.strip() and len(reason) < 4:
            errors.append({"code": "missing_edit_reason", "edit_id": eid, "detail": f"Modified line {eid} requires non-empty reason"})

    # 2-6. Re-inspect actual fixed files on disk (or fallback to inline fixed_files in draft for unit tests)
    fixed_dir = draft.get("fixed_dir") or ""
    fixed_parsed = []
    if fixed_dir and os.path.isdir(fixed_dir):
        seen_rel = set()
        for f in inv.get("files", []):
            fp = os.path.join(fixed_dir, f["rel_path"])
            if os.path.exists(fp):
                fixed_parsed.append(ingest_latex.parse_tex_file(fp, fixed_dir))
                seen_rel.add(f["rel_path"])
        for dp, _, fns in os.walk(fixed_dir):
            for fn in sorted(fns):
                if fn.lower().endswith(".tex"):
                    fp = os.path.join(dp, fn)
                    rel = os.path.relpath(fp, fixed_dir).replace("\\", "/")
                    if rel not in seen_rel:
                        fixed_parsed.append(ingest_latex.parse_tex_file(fp, fixed_dir))
                        seen_rel.add(rel)
        if not fixed_parsed:
            errors.append({"code": "empty_fixed_sources", "detail": f"No .tex files found in fixed_dir: {fixed_dir}"})
    elif isinstance(draft.get("fixed_files"), list):
        fixed_parsed = draft["fixed_files"]

    all_labels = {}
    all_pkgs = {}
    for ff in fixed_parsed:
        rel = ff["rel_path"]
        for d in latex_engine.check_env_and_braces(ff.get("lines", []), rel):
            if d.get("severity") == "warning":
                warnings.append({"code": d["code"], "file": rel, "line": d["line"], "detail": d["root_cause"]})
            else:
                errors.append({"code": d["code"], "file": rel, "line": d["line"], "detail": d["root_cause"]})
        for p in ff.get("packages", []):
            all_pkgs.setdefault(p["name"], []).append((rel, p["line"]))
        for lb in ff.get("labels", []):
            k = lb["key"]
            if k in all_labels:
                errors.append({"code": "duplicate_label", "file": rel, "line": lb["line"], "detail": f"Duplicate \\label{{{k}}}"})
            else:
                all_labels[k] = lb

    # Duplicate package loads
    for pkg_name, occs in all_pkgs.items():
        if len(occs) >= 2:
            errors.append({"code": "duplicate_package_load", "package": pkg_name,
                           "detail": f"Package '{pkg_name}' loaded {len(occs)} times in preamble"})

    # Unresolved bibliography wiring & missing \bibliographystyle
    has_any_cites = any(ff.get("cites") for ff in fixed_parsed)
    has_any_bib_cmd = any(ff.get("has_bibliography_cmd") or re.search(r"\\(?:bibliography|addbibresource|printbibliography)\b|\\begin\{thebibliography\}", "\n".join(x["text"] for x in ff.get("lines", []))) for ff in fixed_parsed)
    if has_any_cites and not has_any_bib_cmd:
        errors.append({"code": "unresolved_bibliography", "detail": "Project uses \\cite{...} without \\bibliography, \\addbibresource, or thebibliography"})
    else:
        has_bib = any(ff.get("has_bib_cmd") or re.search(r"\\bibliography\{", "\n".join(x["text"] for x in ff.get("lines", []))) for ff in fixed_parsed)
        has_style = any(ff.get("has_bibstyle_cmd") or ff.get("has_biblatex_cmd") or re.search(r"\\(?:bibliographystyle|addbibresource|printbibliography)\b|\\begin\{thebibliography\}", "\n".join(x["text"] for x in ff.get("lines", []))) for ff in fixed_parsed)
        if has_bib and not has_style:
            errors.append({"code": "missing_bibliographystyle", "detail": "\\bibliography{...} used without \\bibliographystyle{...}"})

    # Package conflicts & template-forbidden packages
    for c in rules.get("package_conflicts", []):
        if c["a"] in all_pkgs and c["b"] in all_pkgs:
            errors.append({"code": "package_conflict", "packages": [c["a"], c["b"]], "detail": c["reason"]})

    doc_cls = next((ff["documentclass"] for ff in fixed_parsed if ff.get("documentclass")), None)
    if doc_cls:
        t_forb = (rules.get("template_forbidden_packages") or {}).get(doc_cls["name"].lower())
        if t_forb:
            for fp_pkg in t_forb.get("packages", []):
                if fp_pkg in all_pkgs:
                    msg_t = {"code": "template_package_conflict", "package": fp_pkg, "documentclass": doc_cls["name"],
                             "detail": f"'{fp_pkg}' may conflict with class '{doc_cls['name']}': {t_forb['reason']}"}
                    (errors if pedantic else warnings).append(msg_t)

    # Re-audit .bib files inside fixed_dir when citations/bibliography are used
    if (has_any_cites or has_any_bib_cmd) and fixed_dir and os.path.isdir(fixed_dir):
        for dp, _, fns in os.walk(fixed_dir):
            for fn in sorted(fns):
                if fn.lower().endswith(".bib"):
                    _, b_iss = ingest_latex.parse_bib_file(os.path.join(dp, fn), fixed_dir)
                    for bi in b_iss:
                        errors.append({"code": bi["code"], "file": bi["file"], "line": bi["line"], "detail": bi["root_cause"]})
    else:
        for bi in inv.get("bib_issues") or []:
            errors.append({"code": bi["code"], "file": bi["file"], "line": bi["line"], "detail": bi["root_cause"]})

    # Hyperref load order
    if "hyperref" in all_pkgs:
        h_rel, h_line = all_pkgs["hyperref"][0]
        for rule in rules.get("package_order_rules", []):
            if rule["pkg"] == "hyperref":
                for mf in rule["must_follow"]:
                    if mf in all_pkgs and all_pkgs[mf][0][0] == h_rel and all_pkgs[mf][0][1] > h_line:
                        errors.append({"code": "package_order_violation", "file": h_rel, "line": h_line,
                                       "detail": f"hyperref (line {h_line}) loaded before {mf} (line {all_pkgs[mf][0][1]})"})
                for mp in rule["must_precede"]:
                    if mp in all_pkgs and all_pkgs[mp][0][0] == h_rel and all_pkgs[mp][0][1] < h_line:
                        errors.append({"code": "package_order_violation", "file": h_rel, "line": h_line,
                                       "detail": f"hyperref (line {h_line}) loaded after {mp}"})

    # Missing required packages
    cmd_req = rules.get("command_requires_package", {})
    reported_missing_pkgs = set()
    for ff in fixed_parsed:
        rel = ff["rel_path"]
        for item in ff.get("lines", []):
            code = latex_engine.strip_comment(item["text"])
            for cmd, req_pkg in cmd_req.items():
                if req_pkg in all_pkgs or req_pkg in reported_missing_pkgs:
                    continue
                hit = re.search(re.escape(cmd) + r"(?![a-zA-Z])", code) if cmd.startswith("\\") else f"\\begin{{{cmd}}}" in code
                if hit:
                    reported_missing_pkgs.add(req_pkg)
                    errors.append({"code": "missing_required_package", "file": rel, "line": item["line"],
                                   "detail": f"'{cmd}' requires \\usepackage{{{req_pkg}}}"})

    # Unresolved \ref / \cite / graphics
    bib_keys = {e["key"] for e in inv.get("bib_entries", [])}
    for ff in fixed_parsed:
        bib_keys.update(ff.get("bibitems", []))
    base_dir = fixed_dir or inv.get("base_dir", "")

    for ff in fixed_parsed:
        for rf in ff.get("refs", []):
            if rf["key"] not in all_labels:
                errors.append({"code": "unresolved_ref_key", "file": rf["file"], "line": rf["line"],
                               "detail": f"Unresolved \\ref{{{rf['key']}}}"})
        for ct in ff.get("cites", []):
            if ct["key"] not in bib_keys:
                errors.append({"code": "unresolved_cite_key", "file": ct["file"], "line": ct["line"],
                               "detail": f"Unresolved \\cite{{{ct['key']}}}"})
        for gr in ff.get("graphics", []):
            gp = gr["path"]
            found = base_dir and (os.path.exists(os.path.join(base_dir, gp)) or any(
                os.path.exists(os.path.join(base_dir, gp + ext)) for ext in (".pdf", ".png", ".jpg", ".jpeg", ".eps")
            ))
            if not found:
                msg = {"code": "missing_asset_or_cls", "file": gr["file"], "line": gr["line"],
                       "detail": f"Missing graphics asset '{gp}'"}
                (errors if pedantic else warnings).append(msg)

    for cyc in inv.get("input_cycles") or []:
        errors.append({"code": "recursive_input_cycle", "detail": f"Recursive \\input cycle involving '{cyc.get('target')}'"})

    # 7. Compilation check
    comp_avail = bool(compile_rec and compile_rec.get("compiler_available"))
    comp_ok = bool(compile_rec and compile_rec.get("pdf_generated") and compile_rec.get("compile_status") == "success")
    if compile_rec is not None:
        if comp_avail and not comp_ok:
            errors.append({"code": "compile_failed", "detail": f"TeX compilation failed: {compile_rec.get('compile_errors', [])[:2]}"})
        elif not comp_avail:
            msg = {"code": "no_tex_engine_available", "detail": "No TeX binary in PATH; verification is static_ast_only"}
            (errors if require_compile else warnings).append(msg)

    all_passed = len(errors) == 0
    return {
        "schema": "weekly-skill.latex_qa/1",
        "mode": "pedantic" if pedantic else ("strict" if strict else "standard"),
        "verification_scope": "compiled_and_verified" if comp_ok else "static_ast_only",
        "compilation_verified": comp_ok,
        "all_passed": all_passed,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": {
            "files_checked": len(fixed_parsed) or len(orig_files),
            "edits_count": len(edits),
            "labels_count": len(all_labels),
            "bib_keys_count": len(bib_keys),
            "compiler_available": comp_avail,
            "pdf_generated": comp_ok,
        },
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory")
    ap.add_argument("draft")
    ap.add_argument("--compile-report", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--pedantic", action="store_true")
    ap.add_argument("--require-compile", action="store_true")
    a = ap.parse_args(argv)

    for p in (a.inventory, a.draft):
        if not os.path.exists(p):
            print(json.dumps({"error": f"File not found: {p}"}))
            return 2
    inv = json.load(open(a.inventory, encoding="utf-8"))
    dr = json.load(open(a.draft, encoding="utf-8"))
    comp = json.load(open(a.compile_report, encoding="utf-8")) if a.compile_report and os.path.exists(a.compile_report) else None

    rep = verify(inv, dr, comp, strict=a.strict, pedantic=a.pedantic, require_compile=a.require_compile)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        json.dump(rep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
