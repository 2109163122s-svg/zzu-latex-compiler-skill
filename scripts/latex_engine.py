#!/usr/bin/env python3
"""Deterministic LaTeX root-cause diagnoser, minimal safe fixer, and environment-aware multi-pass compiler."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "references", "latex_rules.json")

STD_CLASSES = {"article", "report", "book", "letter", "beamer", "memoir", "proc", "minimal", "standalone", "ctexart", "ctexrep", "ctexbook", "ieeetran", "acmart", "llncs", "elsarticle", "revtex4-2", "svjour3"}
TEX_ENGINES = ("pdflatex", "xelatex", "lualatex")
BIB_ENGINES = ("bibtex", "biber")

BEGIN_RE = re.compile(r"\\begin\{([a-zA-Z0-9_*]+)\}")
END_RE = re.compile(r"\\end\{([a-zA-Z0-9_*]+)\}")
TABULAR_RE = re.compile(r"\\begin\{tabular\*?\}(?:\{[^}]*\})?\{([^}]+)\}")


def strip_comment(line: str) -> str:
    out = []
    for i, ch in enumerate(line):
        if ch == "%" and (i == 0 or line[i - 1] != "\\"):
            break
        out.append(ch)
    return "".join(out)


def count_tabular_cols(spec: str) -> int:
    """Count declared columns in a tabular column specification (e.g. 'lcc', '|p{3cm}|r|')."""
    s = re.sub(r"@\{[^}]*\}", "", spec)
    s = re.sub(r"[pPmMbB]\{[^}]*\}", "X", s)
    s = re.sub(r"\*\{(\d+)\}\{([^}]+)\}", lambda m: m.group(2) * int(m.group(1)), s)
    return len(re.findall(r"[lcrX]", s))


def count_row_ampersands(row: str) -> int:
    """Count unescaped '&' separators outside braces in a table row."""
    cnt = 0
    depth = 0
    for i, ch in enumerate(row):
        if ch == "{" and (i == 0 or row[i - 1] != "\\"):
            depth += 1
        elif ch == "}" and (i == 0 or row[i - 1] != "\\") and depth > 0:
            depth -= 1
        elif ch == "&" and depth == 0 and (i == 0 or row[i - 1] != "\\"):
            cnt += 1
    return cnt


def count_unescaped_braces(line: str) -> tuple[int, int]:
    opens = closes = 0
    for i, ch in enumerate(line):
        if ch == "{" and (i == 0 or line[i - 1] != "\\"):
            opens += 1
        elif ch == "}" and (i == 0 or line[i - 1] != "\\"):
            closes += 1
    return opens, closes


def check_env_and_braces(lines: list[dict], rel_path: str) -> list[dict]:
    diags = []
    env_stack = []
    brace_depth = 0
    tab_col_stack = []

    for item in lines:
        lno = item["line"]
        code = strip_comment(item["text"])
        if not code.strip():
            continue

        op, cl = count_unescaped_braces(code)
        brace_depth += op - cl
        if brace_depth < 0:
            diags.append({"file": rel_path, "line": lno, "code": "unbalanced_braces", "severity": "error",
                          "root_cause": "Extra closing brace '}'", "suggested_fix": "Remove stray '}' or add matching '{'"})
            brace_depth = 0

        # Track tabular environments and row cell counts
        tm = TABULAR_RE.search(code)
        if tm:
            tab_col_stack.append(count_tabular_cols(tm.group(1)))

        for bm in BEGIN_RE.finditer(code):
            env_stack.append((bm.group(1), lno))
        for em in END_RE.finditer(code):
            ename = em.group(1)
            if ename in ("tabular", "tabular*") and tab_col_stack:
                tab_col_stack.pop()
            if not env_stack:
                diags.append({"file": rel_path, "line": lno, "code": "unbalanced_environment", "severity": "error",
                              "env": ename, "root_cause": f"Unexpected \\end{{{ename}}} without matching \\begin",
                              "suggested_fix": f"Remove stray \\end{{{ename}}} or add \\begin{{{ename}}}"})
            elif env_stack[-1][0] != ename:
                open_env, open_line = env_stack.pop()
                diags.append({"file": rel_path, "line": lno, "code": "unbalanced_environment", "severity": "error",
                              "open_env": open_env, "close_env": ename, "open_line": open_line,
                              "root_cause": f"\\begin{{{open_env}}} (line {open_line}) closed by \\end{{{ename}}}",
                              "suggested_fix": f"Change \\end{{{ename}}} to \\end{{{open_env}}}"})
            else:
                env_stack.pop()

        if tab_col_stack and "&" in code and "\\begin{tabular" not in code and "\\end{tabular" not in code and "\\\\" in code:
            declared = tab_col_stack[-1]
            # Exclude \multicolumn cells from strict mismatch if present
            if "\\multicolumn" not in code:
                cells = count_row_ampersands(code) + 1
                if declared > 0 and cells != declared:
                    diags.append({"file": rel_path, "line": lno, "code": "table_column_mismatch", "severity": "error",
                                  "declared_cols": declared, "actual_cells": cells,
                                  "root_cause": f"Row has {cells} cells but tabular declares {declared} columns",
                                  "suggested_fix": f"Adjust row '&' count or update tabular spec to {cells} columns"})

    for open_env, open_line in env_stack:
        diags.append({"file": rel_path, "line": open_line, "code": "unbalanced_environment", "severity": "error",
                      "open_env": open_env, "root_cause": f"Unclosed \\begin{{{open_env}}} opened at line {open_line}",
                      "suggested_fix": f"Insert \\end{{{open_env}}}"})
    if brace_depth > 0:
        diags.append({"file": rel_path, "line": lines[-1]["line"] if lines else 1, "code": "unbalanced_braces", "severity": "error",
                      "root_cause": f"{brace_depth} unclosed '{{' brace(s) at end of file",
                      "suggested_fix": "Close missing '}' brace(s)"})
    return diags


def cmd_diagnose(inv_path: str, out_path: str) -> int:
    inv = json.load(open(inv_path, encoding="utf-8"))
    rules = json.load(open(RULES_PATH, encoding="utf-8"))
    base_dir = inv.get("base_dir", "")
    diags = []

    all_labels = {}
    all_pkgs = {}
    doc_cls = None
    main_file = inv.get("main_file")

    for f in inv.get("files", []):
        rel = f["rel_path"]
        diags.extend(check_env_and_braces(f["lines"], rel))
        if f.get("documentclass"):
            doc_cls = f["documentclass"]
        for p in f.get("packages", []):
            all_pkgs.setdefault(p["name"], []).append((rel, p["line"]))
        for lb in f.get("labels", []):
            k = lb["key"]
            if k in all_labels:
                diags.append({"file": rel, "line": lb["line"], "code": "duplicate_label", "severity": "error",
                              "key": k, "root_cause": f"Duplicate \\label{{{k}}} (first defined in {all_labels[k]['file']}:{all_labels[k]['line']})",
                              "suggested_fix": f"Rename duplicate \\label{{{k}}}"})
            else:
                all_labels[k] = lb

    # Package conflicts
    for c in rules.get("package_conflicts", []):
        if c["a"] in all_pkgs and c["b"] in all_pkgs:
            drop = c["a"] if c["a"] in ("subfig", "subfigure", "cite") else c["b"]
            rel, lno = all_pkgs[drop][0]
            diags.append({"file": rel, "line": lno, "code": "package_conflict", "severity": c.get("severity", "error"),
                          "packages": [c["a"], c["b"]], "drop_pkg": drop, "root_cause": c["reason"],
                          "suggested_fix": f"Remove conflicting package '{drop}'"})

    # Hyperref load order
    if "hyperref" in all_pkgs:
        h_rel, h_line = all_pkgs["hyperref"][0]
        for rule in rules.get("package_order_rules", []):
            if rule["pkg"] == "hyperref":
                for mf in rule["must_follow"]:
                    if mf in all_pkgs and all_pkgs[mf][0][0] == h_rel and all_pkgs[mf][0][1] > h_line:
                        diags.append({"file": h_rel, "line": h_line, "code": "package_order_violation", "severity": "error",
                                      "root_cause": f"hyperref (line {h_line}) loaded before {mf} (line {all_pkgs[mf][0][1]})",
                                      "suggested_fix": "Move \\usepackage{hyperref} after other packages (before cleveref)"})
                for mp in rule["must_precede"]:
                    if mp in all_pkgs and all_pkgs[mp][0][0] == h_rel and all_pkgs[mp][0][1] < h_line:
                        diags.append({"file": h_rel, "line": h_line, "code": "package_order_violation", "severity": "error",
                                      "root_cause": f"hyperref (line {h_line}) loaded after {mp} (line {all_pkgs[mp][0][1]})",
                                      "suggested_fix": f"Move \\usepackage{{hyperref}} before \\usepackage{{{mp}}}"})

    # Missing required packages for used commands
    cmd_req = rules.get("command_requires_package", {})
    for f in inv.get("files", []):
        rel = f["rel_path"]
        for item in f.get("lines", []):
            code = strip_comment(item["text"])
            for cmd, req_pkg in cmd_req.items():
                if req_pkg in all_pkgs:
                    continue
                if cmd.startswith("\\"):
                    hit = re.search(re.escape(cmd) + r"(?![a-zA-Z])", code)
                else:
                    hit = f"\\begin{{{cmd}}}" in code
                if hit:
                    diags.append({"file": rel, "line": item["line"], "code": "missing_required_package", "severity": "error",
                                  "package": req_pkg, "command": cmd,
                                  "root_cause": f"'{cmd}' requires \\usepackage{{{req_pkg}}}",
                                  "suggested_fix": f"Add \\usepackage{{{req_pkg}}} to preamble"})
                    all_pkgs.setdefault(req_pkg, [])  # report once per missing pkg

    # Unresolved \ref and \cite
    bib_keys = {e["key"] for e in inv.get("bib_entries", [])}
    for f in inv.get("files", []):
        bib_keys.update(f.get("bibitems", []))

    for f in inv.get("files", []):
        for rf in f.get("refs", []):
            if rf["key"] not in all_labels:
                diags.append({"file": rf["file"], "line": rf["line"], "code": "unresolved_ref_key", "severity": "error",
                              "key": rf["key"], "root_cause": f"\\ref{{{rf['key']}}} has no matching \\label",
                              "suggested_fix": f"Define \\label{{{rf['key']}}} or fix typo"})
        for ct in f.get("cites", []):
            if ct["key"] not in bib_keys:
                diags.append({"file": ct["file"], "line": ct["line"], "code": "unresolved_cite_key", "severity": "error",
                              "key": ct["key"], "root_cause": f"\\cite{{{ct['key']}}} not found in .bib or \\bibitem",
                              "suggested_fix": f"Add '{ct['key']}' to .bib or correct citation key"})
        for gr in f.get("graphics", []):
            gp = gr["path"]
            found = os.path.exists(os.path.join(base_dir, gp)) or any(
                os.path.exists(os.path.join(base_dir, gp + ext)) for ext in (".pdf", ".png", ".jpg", ".jpeg", ".eps")
            )
            if not found:
                diags.append({"file": gr["file"], "line": gr["line"], "code": "missing_asset_or_cls", "severity": "error",
                              "asset": gp, "root_cause": f"Graphics file '{gp}' not found in project directory",
                              "suggested_fix": f"Provide '{gp}' or fix relative path"})

    # Missing custom .cls check
    if doc_cls:
        cname = doc_cls["name"].lower()
        local_cls_lower = {x.lower() for x in inv.get("local_cls_sty", [])}
        if cname not in STD_CLASSES and f"{cname}.cls" not in local_cls_lower:
            diags.append({"file": main_file, "line": doc_cls["line"], "code": "missing_asset_or_cls", "severity": "warning",
                          "cls": doc_cls["name"], "root_cause": f"Custom class '{doc_cls['name']}.cls' not bundled locally (requires TeX tree)",
                          "suggested_fix": f"Bundle '{doc_cls['name']}.cls' or verify installed in TeX distribution"})

    rep = {
        "schema": "weekly-skill.latex_diagnostics/1",
        "diagnostics_count": len(diags),
        "error_count": sum(1 for d in diags if d["severity"] == "error"),
        "warning_count": sum(1 for d in diags if d["severity"] == "warning"),
        "diagnostics": diags,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    json.dump(rep, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"out": os.path.abspath(out_path), "diagnostics_count": len(diags), "error_count": rep["error_count"], "warning_count": rep["warning_count"]}, ensure_ascii=False, indent=2))
    return 0


def cmd_fix(inv_path: str, diag_path: str, out_dir: str, draft_path: str) -> int:
    inv = json.load(open(inv_path, encoding="utf-8"))
    diag_rep = json.load(open(diag_path, encoding="utf-8"))
    os.makedirs(out_dir, exist_ok=True)

    edits = []
    unresolved = []
    diags_by_file = {}
    for d in diag_rep.get("diagnostics", []):
        diags_by_file.setdefault(d.get("file"), []).append(d)

    edit_seq = 0

    def record_edit(rel_file: str, line: int, orig: str, upd: str, cat: str, reason: str):
        nonlocal edit_seq
        if orig == upd:
            return
        edit_seq += 1
        edits.append({
            "edit_id": f"E{edit_seq:03d}",
            "file": rel_file,
            "line": line,
            "original": orig,
            "updated": upd,
            "category": cat,
            "reason": reason,
        })

    all_missing_pkgs = sorted({d["package"] for d in diag_rep.get("diagnostics", []) if d["code"] == "missing_required_package" and d.get("package")})

    for f in inv.get("files", []):
        rel = f["rel_path"]
        lines = [item["text"] for item in f["lines"]]
        f_diags = diags_by_file.get(rel, [])
        fixed_tabular_lines = set()

        # 1. Fix mismatched \end{...}, package conflicts, and table column mismatches
        for d in f_diags:
            if d["code"] == "unbalanced_environment" and d.get("open_env") and d.get("close_env"):
                idx = d["line"] - 1
                if 0 <= idx < len(lines):
                    orig = lines[idx]
                    upd = orig.replace(f"\\end{{{d['close_env']}}}", f"\\end{{{d['open_env']}}}", 1)
                    if upd != orig:
                        lines[idx] = upd
                        record_edit(rel, d["line"], orig, upd, "unbalanced_environment",
                                    f"Matched \\end{{{d['open_env']}}} to \\begin{{{d['open_env']}}} (line {d['open_line']})")
            elif d["code"] == "package_conflict":
                idx = d["line"] - 1
                if 0 <= idx < len(lines):
                    orig = lines[idx]
                    drop = d.get("drop_pkg") or (d.get("packages") or [""])[-1]
                    if drop and drop in orig and not orig.lstrip().startswith("%"):
                        upd = f"% [removed conflicting {drop}] " + orig
                        lines[idx] = upd
                        record_edit(rel, d["line"], orig, upd, "package_conflict", d["root_cause"])
            elif d["code"] == "table_column_mismatch" and d.get("actual_cells") and d.get("declared_cols"):
                # Expand nearest preceding tabular spec at most once
                for i in range(min(d["line"] - 1, len(lines) - 1), -1, -1):
                    tm = TABULAR_RE.search(lines[i])
                    if tm:
                        if i not in fixed_tabular_lines:
                            fixed_tabular_lines.add(i)
                            orig = lines[i]
                            diff = d["actual_cells"] - d["declared_cols"]
                            if diff > 0:
                                new_spec = tm.group(1) + ("c" * diff)
                                upd = orig.replace("{" + tm.group(1) + "}", "{" + new_spec + "}", 1)
                                if upd != orig:
                                    lines[i] = upd
                                    record_edit(rel, i + 1, orig, upd, "table_column_mismatch",
                                                f"Expanded tabular spec from {d['declared_cols']} to {d['actual_cells']} columns")
                        break
            elif d["code"] in ("unresolved_ref_key", "unresolved_cite_key", "missing_asset_or_cls", "duplicate_label"):
                unresolved.append(d)

        # 2. Add missing required packages & reorder hyperref in main file preamble (preserving 1-based line indices!)
        if f.get("documentclass"):
            doc_idx = next((i for i, ln in enumerate(lines) if "\\begin{document}" in strip_comment(ln)), None)
            if doc_idx is not None:
                h_idx = next((i for i in range(doc_idx) if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*hyperref", strip_comment(lines[i]))), None)
                c_idx = next((i for i in range(doc_idx) if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*cleveref", strip_comment(lines[i]))), doc_idx)
                move_h = False
                orig_h = ""
                if h_idx is not None and (h_idx < c_idx - 1 or any(i > h_idx for i in range(doc_idx) if "\\usepackage" in strip_comment(lines[i]) and "cleveref" not in lines[i])):
                    move_h = True
                    orig_h = lines[h_idx]
                    upd_h = f"% [moved hyperref] {orig_h}"
                    lines[h_idx] = upd_h
                    record_edit(rel, h_idx + 1, orig_h, upd_h, "package_order_violation",
                                "Reordered \\usepackage{hyperref} to load after standard packages and before cleveref")

                if all_missing_pkgs or move_h:
                    anchor_idx = c_idx
                    orig_anchor = lines[anchor_idx]
                    prefix = "".join(f"\\usepackage{{{p}}}\n" for p in all_missing_pkgs)
                    if move_h:
                        prefix += orig_h + "\n"
                    elif h_idx is not None and all_missing_pkgs:
                        # hyperref is already after other packages, insert missing_pkgs before hyperref
                        anchor_idx = h_idx
                        orig_anchor = lines[anchor_idx]
                    upd_anchor = prefix + orig_anchor
                    lines[anchor_idx] = upd_anchor
                    cat = "missing_required_package" if all_missing_pkgs else "package_order_violation"
                    rsn = (f"Added missing required package(s): {', '.join(all_missing_pkgs)}" if all_missing_pkgs else "") + ("; placed hyperref after standard packages" if move_h else "")
                    record_edit(rel, anchor_idx + 1, orig_anchor, upd_anchor, cat, rsn.strip("; "))

        # 3. Unclosed environments at EOF (e.g. missing \end{document} or \end{itemize})
        for d in f_diags:
            if d["code"] == "unbalanced_environment" and not d.get("close_env") and d.get("open_env"):
                if lines:
                    orig_last = lines[-1]
                    upd_last = orig_last + f"\n\\end{{{d['open_env']}}}"
                    lines[-1] = upd_last
                    record_edit(rel, len(lines), orig_last, upd_last, "unbalanced_environment",
                                f"Closed unclosed \\begin{{{d['open_env']}}} from line {d['open_line']}")

        out_fp = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(os.path.abspath(out_fp)), exist_ok=True)
        open(out_fp, "w", encoding="utf-8").write("\n".join(lines) + "\n")

    # Copy .bib / .cls / .sty / asset files if present in base_dir
    base_dir = inv.get("base_dir", "")
    if base_dir and os.path.isdir(base_dir) and os.path.abspath(base_dir) != os.path.abspath(out_dir):
        for fn in os.listdir(base_dir):
            if fn.lower().endswith((".bib", ".cls", ".sty", ".bst")):
                shutil.copy2(os.path.join(base_dir, fn), os.path.join(out_dir, fn))

    draft = {
        "schema": "weekly-skill.latex_draft/1",
        "main_file": inv.get("main_file"),
        "fixed_dir": os.path.abspath(out_dir),
        "tex_edits": edits,
        "unresolved_issues": unresolved,
    }
    os.makedirs(os.path.dirname(os.path.abspath(draft_path)), exist_ok=True)
    json.dump(draft, open(draft_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"draft": os.path.abspath(draft_path), "fixed_dir": os.path.abspath(out_dir), "edits_count": len(edits), "unresolved_count": len(unresolved)}, ensure_ascii=False, indent=2))
    return 0


def detect_tex_tools() -> dict:
    found = {}
    for t in TEX_ENGINES + BIB_ENGINES + ("latexmk", "chktex"):
        p = shutil.which(t)
        if p:
            found[t] = p
    return found


def cmd_compile(tex_path: str, engine: str, out_dir: str, report_path: str) -> int:
    os.makedirs(out_dir, exist_ok=True)
    tools = detect_tex_tools()
    chosen = engine if engine != "auto" else next((e for e in TEX_ENGINES if e in tools), None)

    if not chosen or chosen not in tools:
        rec = {
            "schema": "weekly-skill.latex_compile/1",
            "compiler_available": False,
            "available_tools": tools,
            "engine_requested": engine,
            "compile_status": "skipped_no_tex_engine",
            "passes": [],
            "pdf_generated": False,
            "pdf_path": None,
            "pdf_pages": 0,
            "compile_errors": [],
            "compile_warnings": [],
            "note": "No TeX distribution binary (pdflatex/xelatex/lualatex) found in PATH; static AST verification only.",
        }
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        json.dump(rec, open(report_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0

    work_dir = os.path.dirname(os.path.abspath(tex_path))
    tex_bn = os.path.basename(tex_path)
    stem = os.path.splitext(tex_bn)[0]
    passes = []

    def run_pass(cmd: list[str]) -> int:
        p = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
        passes.append({"cmd": " ".join(cmd), "returncode": p.returncode})
        return p.returncode

    rc = run_pass([chosen, "-interaction=nonstopmode", "-halt-on-error", "-output-directory", out_dir, tex_bn])
    # Run bibtex/biber if needed and available
    aux_p = os.path.join(out_dir, stem + ".aux")
    if rc == 0 and os.path.exists(aux_p):
        aux_txt = open(aux_p, encoding="utf-8", errors="replace").read()
        if "\\citation" in aux_txt and "bibtex" in tools:
            run_pass(["bibtex", os.path.join(out_dir, stem)])
            rc = run_pass([chosen, "-interaction=nonstopmode", "-halt-on-error", "-output-directory", out_dir, tex_bn])
            if rc == 0:
                rc = run_pass([chosen, "-interaction=nonstopmode", "-halt-on-error", "-output-directory", out_dir, tex_bn])

    pdf_p = os.path.join(out_dir, stem + ".pdf")
    pdf_ok = os.path.exists(pdf_p) and rc == 0
    pages = 0
    if pdf_ok:
        try:
            import fitz  # type: ignore
            d = fitz.open(pdf_p)
            pages = len(d)
            d.close()
        except Exception:
            pages = 0

    log_p = os.path.join(out_dir, stem + ".log")
    comp_errs, comp_warns = [], []
    if os.path.exists(log_p):
        for ln in open(log_p, encoding="utf-8", errors="replace"):
            if ln.startswith("!"):
                comp_errs.append(ln.strip())
            elif "Warning:" in ln:
                comp_warns.append(ln.strip())

    rec = {
        "schema": "weekly-skill.latex_compile/1",
        "compiler_available": True,
        "available_tools": tools,
        "engine_used": chosen,
        "compile_status": "success" if pdf_ok else "failed",
        "passes": passes,
        "pdf_generated": pdf_ok,
        "pdf_path": pdf_p if pdf_ok else None,
        "pdf_pages": pages,
        "compile_errors": comp_errs[:30],
        "compile_warnings": comp_warns[:30],
    }
    os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
    json.dump(rec, open(report_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    return 0 if pdf_ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    pd = sub.add_parser("diagnose")
    pd.add_argument("--inventory", required=True)
    pd.add_argument("--out", required=True)

    pf = sub.add_parser("fix")
    pf.add_argument("--inventory", required=True)
    pf.add_argument("--diagnostics", required=True)
    pf.add_argument("--out-dir", required=True)
    pf.add_argument("--draft", required=True)

    pc = sub.add_parser("compile")
    pc.add_argument("--tex", required=True)
    pc.add_argument("--engine", default="auto", choices=["auto", "pdflatex", "xelatex", "lualatex"])
    pc.add_argument("--out-dir", required=True)
    pc.add_argument("--report", required=True)

    a = ap.parse_args(argv)
    if a.cmd == "diagnose":
        return cmd_diagnose(a.inventory, a.out)
    if a.cmd == "fix":
        return cmd_fix(a.inventory, a.diagnostics, a.out_dir, a.draft)
    if a.cmd == "compile":
        return cmd_compile(a.tex, a.engine, a.out_dir, a.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
