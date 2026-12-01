#!/usr/bin/env python3
"""Deterministic LaTeX root-cause diagnoser, minimal safe fixer, and environment-aware multi-pass compiler."""
from __future__ import annotations

import argparse
import difflib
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
    # Neutralize inline \verb|...| first so %, $, {, } inside \verb never trigger false positives
    s = re.sub(r"\\verb\*?([^a-zA-Z0-9\s]).*?\1", lambda m: " " * len(m.group(0)), line)
    out = []
    for i, ch in enumerate(s):
        if ch == "%" and (i == 0 or s[i - 1] != "\\"):
            break
        out.append(ch)
    return "".join(out)


def _strip_brace_group(s: str, start_brace: int) -> int:
    """Return index just after matching '}' starting at s[start_brace] == '{'."""
    depth = 0
    i = start_brace
    while i < len(s):
        if s[i] == "{" and (i == 0 or s[i - 1] != "\\"):
            depth += 1
        elif s[i] == "}" and (i == 0 or s[i - 1] != "\\"):
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(s)


def extract_tabular_spec(code: str) -> str | None:
    """Extract column spec from \\begin{tabular}{spec}, \\begin{tabular*}{w}{spec}, or \\begin{tabularx}{w}{spec}."""
    m = re.search(r"\\begin\{(tabular\*?|tabularx|longtable)\}", code)
    if not m:
        return None
    ename = m.group(1)
    pos = m.end()
    # Skip optional [pos] argument
    while pos < len(code) and code[pos].isspace():
        pos += 1
    if pos < len(code) and code[pos] == "[":
        eb = code.find("]", pos)
        if eb != -1:
            pos = eb + 1
    # tabular* and tabularx take a {width} brace group before {spec}
    if ename in ("tabular*", "tabularx"):
        while pos < len(code) and code[pos].isspace():
            pos += 1
        if pos < len(code) and code[pos] == "{":
            pos = _strip_brace_group(code, pos)
    while pos < len(code) and code[pos].isspace():
        pos += 1
    if pos < len(code) and code[pos] == "{":
        end_p = _strip_brace_group(code, pos)
        return code[pos + 1 : end_p - 1]
    return None


def count_tabular_cols(spec: str) -> int:
    """Count declared columns in a tabular spec supporting nested p{}, @{}, !{}, >{}, <{}, *{n}{}, S/X."""
    # Expand *{n}{subspec} iteratively (supports single-level or nested repeats)
    s = spec
    for _ in range(3):
        m = re.search(r"\*\{(\d+)\}\{", s)
        if not m:
            break
        n = int(m.group(1))
        b_start = m.end() - 1
        b_end = _strip_brace_group(s, b_start)
        inner = s[b_start + 1 : b_end - 1]
        s = s[: m.start()] + (inner * n) + s[b_end:]

    out_cols = 0
    i = 0
    while i < len(s):
        ch = s[i]
        if ch in "@!><":
            i += 1
            while i < len(s) and s[i].isspace():
                i += 1
            if i < len(s) and s[i] == "{":
                i = _strip_brace_group(s, i)
            continue
        if ch in "pPmMbBwW":
            # w{align}{width} has two brace groups; p/m/b have one
            n_grp = 2 if ch in "wW" else 1
            i += 1
            for _ in range(n_grp):
                while i < len(s) and s[i].isspace():
                    i += 1
                if i < len(s) and s[i] == "{":
                    i = _strip_brace_group(s, i)
            out_cols += 1
            continue
        if ch in "lcrXSs":
            out_cols += 1
            i += 1
            if ch in "Ss" and i < len(s) and s[i] == "[":
                eb = s.find("]", i)
                i = (eb + 1) if eb != -1 else len(s)
            continue
        if ch in " |\t\r\n":
            i += 1
            continue
        # Unrecognized custom \newcolumntype letter -> return 0 (unverifiable, do not false-positive!)
        return 0
    return out_cols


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


def evaluate_tabular_row(row_text: str, declared: int, rel_path: str, row_line: int) -> dict | None:
    """Evaluate a complete logical tabular row (possibly spanning multiple physical lines)."""
    cleaned = re.sub(r"\\(?:rowcolor|cellcolor)(?:\[[^\]]*\])?\{[^}]*\}", "", row_text)
    cleaned = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})", "", cleaned)
    if "\\multirow" in cleaned:
        return {"file": rel_path, "line": row_line, "code": "table_columns_unverifiable", "severity": "warning",
                "root_cause": "Row uses \\multirow; static column count cannot be guaranteed",
                "suggested_fix": "Verify \\multirow and \\cline alignment manually"}
    mc_cols = 0
    mc_spans = re.findall(r"\\multicolumn\{(\d+)\}\{[^}]*\}\{", cleaned)
    for sp in mc_spans:
        mc_cols += int(sp)
    # Count '&' separators outside braces; each \multicolumn occupies 1 '&'-delimited slot
    slots = count_row_ampersands(cleaned) + 1
    actual_cells = slots - len(mc_spans) + mc_cols
    if declared > 0 and actual_cells != declared:
        return {"file": rel_path, "line": row_line, "code": "table_column_mismatch", "severity": "error",
                "declared_cols": declared, "actual_cells": actual_cells,
                "root_cause": f"Row has {actual_cells} cells but tabular declares {declared} columns",
                "suggested_fix": f"Adjust row '&' count or update tabular spec to {actual_cells} columns"}
    return None


def check_env_and_braces(lines: list[dict], rel_path: str) -> list[dict]:
    diags = []
    env_stack = []
    brace_depth = 0
    tab_col_stack = []
    tab_row_buf = []
    tab_row_start = None
    float_caption_stack = []  # list of [env_name, seen_caption_bool]
    left_count = 0
    right_count = 0
    para_dollar_count = 0
    para_dollar_line = None
    in_verbatim = False

    for item in lines:
        lno = item["line"]
        raw_text = item["text"]
        if re.search(r"\\begin\{(?:verbatim|lstlisting|minted)\}", raw_text):
            in_verbatim = True
        if re.search(r"\\end\{(?:verbatim|lstlisting|minted)\}", raw_text):
            in_verbatim = False
            continue
        if in_verbatim:
            continue

        code = strip_comment(raw_text)
        if not code.strip():
            if para_dollar_count % 2 == 1:
                diags.append({"file": rel_path, "line": para_dollar_line or lno, "code": "unclosed_math_delimiter", "severity": "error",
                              "root_cause": "Unclosed inline math delimiter '$' before paragraph break",
                              "suggested_fix": "Close missing '$' or escape literal dollar as '\\$'"})
            para_dollar_count = 0
            para_dollar_line = None
            continue

        # Count single inline $ (excluding \$, $$, \url/\href/\path, and tabular header specs)
        if "\\begin{tabular" not in code and not any(e[0] in ("tikzpicture", "pgfpicture") for e in env_stack):
            scrub_d = re.sub(r"\\(?:url|path)\{[^}]*\}|\\href\{[^}]*\}", "", code)
            no_esc_d = re.sub(r"\\\$", "", scrub_d)
            no_disp_d = no_esc_d.replace("$$", "")
            d_cnt = no_disp_d.count("$")
            if d_cnt > 0 and para_dollar_line is None:
                para_dollar_line = lno
            para_dollar_count += d_cnt

        left_count += len(re.findall(r"\\left(?![a-zA-Z])", code))
        right_count += len(re.findall(r"\\right(?![a-zA-Z])", code))

        op, cl = count_unescaped_braces(code)
        brace_depth += op - cl
        if brace_depth < 0:
            diags.append({"file": rel_path, "line": lno, "code": "unbalanced_braces", "severity": "error",
                          "root_cause": "Extra closing brace '}'", "suggested_fix": "Remove stray '}' or add matching '{'"})
            brace_depth = 0

        # Track tabular environments and multi-line row buffers (nested-brace safe!)
        tspec = extract_tabular_spec(code)
        if tspec is not None:
            tab_col_stack.append(count_tabular_cols(tspec))
            tab_row_buf.clear()
            tab_row_start = None

        for bm in BEGIN_RE.finditer(code):
            en = bm.group(1)
            env_stack.append((en, lno))
            if en in ("figure", "figure*", "table", "table*"):
                float_caption_stack.append([en, False, []])

        # Check \caption vs \label order inside figure/table floats
        if float_caption_stack:
            cap_pos = code.find("\\caption")
            lbl_m = re.search(r"\\label\{([^}]+)\}", code)
            if cap_pos != -1 and (not lbl_m or cap_pos < lbl_m.start()):
                for p_line, p_lbl in float_caption_stack[-1][2]:
                    diags.append({"file": rel_path, "line": p_line, "caption_line": lno, "code": "label_before_caption", "severity": "error",
                                  "label": p_lbl,
                                  "root_cause": f"\\label{{{p_lbl}}} (line {p_line}) placed before \\caption (line {lno}) in {float_caption_stack[-1][0]}; \\ref binds to section instead of float",
                                  "suggested_fix": "Move \\label after \\caption"})
                float_caption_stack[-1][2].clear()
                float_caption_stack[-1][1] = True
            elif lbl_m and not float_caption_stack[-1][1] and not tab_col_stack:
                if cap_pos != -1 and lbl_m.start() < cap_pos:
                    diags.append({"file": rel_path, "line": lno, "caption_line": lno, "code": "label_before_caption", "severity": "error",
                                  "label": lbl_m.group(1),
                                  "root_cause": f"\\label{{{lbl_m.group(1)}}} placed before \\caption on line {lno}",
                                  "suggested_fix": "Move \\label after \\caption"})
                    float_caption_stack[-1][1] = True
                else:
                    float_caption_stack[-1][2].append((lno, lbl_m.group(1)))

        for em in END_RE.finditer(code):
            ename = em.group(1)
            if ename in ("figure", "figure*", "table", "table*") and float_caption_stack:
                fl_env, fl_seen, fl_pend = float_caption_stack.pop()
                if not fl_seen and fl_pend:
                    for p_line, p_lbl in fl_pend:
                        diags.append({"file": rel_path, "line": p_line, "code": "label_without_caption", "severity": "warning",
                                      "label": p_lbl,
                                      "root_cause": f"\\label{{{p_lbl}}} in {fl_env} without \\caption; \\ref may not bind to float number",
                                      "suggested_fix": "Add \\caption before \\label if float numbering is intended"})
            if ename in ("tabular", "tabular*", "tabularx", "longtable") and tab_col_stack:
                if tab_row_buf:
                    joined = " ".join(tab_row_buf)
                    res = evaluate_tabular_row(joined, tab_col_stack[-1], rel_path, tab_row_start or lno)
                    if res:
                        diags.append(res)
                tab_col_stack.pop()
                tab_row_buf.clear()
                tab_row_start = None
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

        if tab_col_stack and "\\begin{tabular" not in code and "\\end{tabular" not in code:
            stripped = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})", "", code).strip()
            if stripped:
                if tab_row_start is None:
                    tab_row_start = lno
                tab_row_buf.append(code)
                if "\\\\" in code:
                    joined = " ".join(tab_row_buf)
                    res = evaluate_tabular_row(joined, tab_col_stack[-1], rel_path, tab_row_start)
                    if res:
                        diags.append(res)
                    tab_row_buf.clear()
                    tab_row_start = None

    for open_env, open_line in env_stack:
        diags.append({"file": rel_path, "line": open_line, "code": "unbalanced_environment", "severity": "error",
                      "open_env": open_env, "root_cause": f"Unclosed \\begin{{{open_env}}} opened at line {open_line}",
                      "suggested_fix": f"Insert \\end{{{open_env}}}"})
    if brace_depth > 0:
        diags.append({"file": rel_path, "line": lines[-1]["line"] if lines else 1, "code": "unbalanced_braces", "severity": "error",
                      "root_cause": f"{brace_depth} unclosed '{{' brace(s) at end of file",
                      "suggested_fix": "Close missing '}' brace(s)"})
    if para_dollar_count % 2 == 1:
        diags.append({"file": rel_path, "line": para_dollar_line or (lines[-1]["line"] if lines else 1), "code": "unclosed_math_delimiter", "severity": "error",
                      "root_cause": "Unclosed inline math delimiter '$' at end of file",
                      "suggested_fix": "Close missing '$' or escape literal dollar as '\\$'"})
    if left_count != right_count:
        diags.append({"file": rel_path, "line": lines[-1]["line"] if lines else 1, "code": "unbalanced_left_right", "severity": "error",
                      "root_cause": f"Unbalanced \\left ({left_count}) vs \\right ({right_count}) delimiters",
                      "suggested_fix": "Pair every \\left with a matching \\right (or \\right.)"})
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

    # Duplicate package loads in the same file
    for pkg_name, occs in all_pkgs.items():
        if len(occs) >= 2:
            for rel, lno in occs[1:]:
                diags.append({"file": rel, "line": lno, "code": "duplicate_package_load", "severity": "error",
                              "package": pkg_name, "root_cause": f"Package '{pkg_name}' loaded multiple times (first at line {occs[0][1]})",
                              "suggested_fix": f"Remove duplicate \\usepackage{{{pkg_name}}} at line {lno}"})

    # Package conflicts
    for c in rules.get("package_conflicts", []):
        if c["a"] in all_pkgs and c["b"] in all_pkgs:
            drop = c["a"] if c["a"] in ("subfig", "subfigure", "cite") else c["b"]
            rel, lno = all_pkgs[drop][0]
            diags.append({"file": rel, "line": lno, "code": "package_conflict", "severity": c.get("severity", "error"),
                          "packages": [c["a"], c["b"]], "drop_pkg": drop, "root_cause": c["reason"],
                          "suggested_fix": f"Remove conflicting package '{drop}'"})

    # Template-specific discouraged packages (advisory warning so intentional prompt overrides are never destructively deleted)
    if doc_cls:
        t_forb = (rules.get("template_forbidden_packages") or {}).get(doc_cls["name"].lower())
        if t_forb:
            for fp_pkg in t_forb.get("packages", []):
                if fp_pkg in all_pkgs:
                    rel, lno = all_pkgs[fp_pkg][0]
                    diags.append({"file": rel, "line": lno, "code": "template_package_conflict", "severity": "warning",
                                  "package": fp_pkg, "documentclass": doc_cls["name"],
                                  "root_cause": f"'{fp_pkg}' may conflict with class '{doc_cls['name']}': {t_forb['reason']}",
                                  "suggested_fix": f"Verify whether \\usepackage{{{fp_pkg}}} should be removed for {doc_cls['name']}"})

    # BibTeX internal syntax/integrity issues (duplicate keys, unescaped '&')
    for bi in inv.get("bib_issues") or []:
        diags.append({
            "file": bi["file"],
            "line": bi["line"],
            "code": bi["code"],
            "severity": "error",
            "root_cause": bi["root_cause"],
            "suggested_fix": "Escape '&' as '\\&' in BibTeX field" if bi["code"] == "unescaped_bib_ampersand" else f"Deduplicate BibTeX key '{bi.get('key', '')}'",
        })

    # Recursive \input cycle check
    for cyc in inv.get("input_cycles") or []:
        diags.append({
            "file": main_file,
            "line": 1,
            "code": "recursive_input_cycle",
            "severity": "error",
            "root_cause": f"Recursive \\input/\\include cycle detected involving '{cyc.get('target')}'",
            "suggested_fix": "Break circular \\input dependency",
        })

    # Advisory typography, table-style, & template metadata diagnostics (warnings)
    has_title = False
    has_maketitle = False
    math_like_envs = {"equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*", "eqnarray", "tikzpicture", "tabular", "tabular*"}
    for f in inv.get("files", []):
        rel = f["rel_path"]
        in_math_env = 0
        for item in f.get("lines", []):
            lno = item["line"]
            code = strip_comment(item["text"])
            if not code.strip():
                continue
            for bm in BEGIN_RE.finditer(code):
                if bm.group(1) in math_like_envs:
                    in_math_env += 1
            for em in END_RE.finditer(code):
                if em.group(1) in math_like_envs and in_math_env > 0:
                    in_math_env -= 1
            if "\\title{" in code:
                has_title = True
            if "\\maketitle" in code:
                has_maketitle = True
            if re.search(r"\\(?:resizebox|scalebox)\b", code):
                diags.append({"file": rel, "line": lno, "code": "table_scaled_with_resizebox", "severity": "warning",
                              "root_cause": "\\resizebox/\\scalebox distorts font sizes in tables/floats",
                              "suggested_fix": "Prefer tabularx, p{...} columns, or \\small instead of geometric scaling"})
            tm = TABULAR_RE.search(code)
            if tm and "|" in tm.group(1):
                diags.append({"file": rel, "line": lno, "code": "non_booktabs_table_rule", "severity": "warning",
                              "root_cause": "Vertical rules '|' in tabular violate academic three-line (booktabs) style",
                              "suggested_fix": "Remove '|' from column spec and use \\toprule/\\midrule/\\bottomrule"})
            elif "\\hline" in code:
                diags.append({"file": rel, "line": lno, "code": "non_booktabs_table_rule", "severity": "warning",
                              "root_cause": "\\hline used instead of booktabs three-line rules",
                              "suggested_fix": "Replace \\hline with \\toprule, \\midrule, and \\bottomrule"})
            # Bare '_' outside math/commands
            if in_math_env == 0 and "_" in code and not code.lstrip().startswith("\\"):
                scrub = re.sub(r"\$[^$]*\$|\\\[.*?\\\]|\\\(.*?\\\)", "", code)
                scrub = re.sub(r"\\[a-zA-Z*]+(?:\[[^\]]*\])*\{[^{}]*\}", "", scrub)
                scrub = re.sub(r"\\verb([^a-zA-Z0-9]).*?\1", "", scrub)
                if re.search(r"(?<!\\)_", scrub):
                    diags.append({"file": rel, "line": lno, "code": "unescaped_underscore_in_text", "severity": "warning",
                                  "root_cause": "Unescaped '_' in text mode may trigger 'Missing $ inserted'",
                                  "suggested_fix": "Escape as '\\_' in prose or wrap math identifier in '$...$'"})

    if has_title and not has_maketitle and doc_cls and doc_cls["name"].lower() not in ("standalone", "minimal", "beamer", "letter"):
        diags.append({"file": main_file, "line": doc_cls["line"], "code": "missing_maketitle", "severity": "warning",
                      "root_cause": "\\title{...} defined without \\maketitle; title block will not render",
                      "suggested_fix": "Insert \\maketitle after \\begin{document} (or after \\begin{abstract}...\\end{abstract} in acmart)"})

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

    # Unresolved bibliography wiring (\cite used without \bibliography / \addbibresource / thebibliography)
    has_any_cites = any(f.get("cites") for f in inv.get("files", []))
    has_any_bib_cmd = any(f.get("has_bibliography_cmd") for f in inv.get("files", []))
    if has_any_cites and not has_any_bib_cmd:
        bib_files = inv.get("bib_files") or []
        main_end_line = 1
        for f in inv.get("files", []):
            if f["rel_path"] == main_file and f.get("lines"):
                main_end_line = f["lines"][-1]["line"]
                for ln in f["lines"]:
                    if "\\end{document}" in strip_comment(ln["text"]):
                        main_end_line = ln["line"]
                        break
        diags.append({"file": main_file, "line": main_end_line, "code": "unresolved_bibliography", "severity": "error",
                      "bib_files": bib_files,
                      "root_cause": "Project uses \\cite{...} without \\bibliography, \\addbibresource, or thebibliography",
                      "suggested_fix": f"Insert \\bibliographystyle{{plain}} and \\bibliography{{{os.path.splitext(bib_files[0])[0]}}} before \\end{{document}}" if bib_files else "Provide a .bib file and \\bibliography{...}"})
    elif any(f.get("has_bib_cmd") for f in inv.get("files", [])) and not any(f.get("has_bibstyle_cmd") or f.get("has_biblatex_cmd") for f in inv.get("files", [])):
        for f in inv.get("files", []):
            if f.get("has_bib_cmd"):
                bib_ln = next((ln["line"] for ln in f.get("lines", []) if "\\bibliography{" in strip_comment(ln["text"])), 1)
                diags.append({"file": f["rel_path"], "line": bib_ln, "code": "missing_bibliographystyle", "severity": "error",
                              "root_cause": "\\bibliography{...} used without \\bibliographystyle{...} (bibtex will fail with 'found no \\bibstyle command')",
                              "suggested_fix": "Insert \\bibliographystyle{plain} before \\bibliography{...}"})
                break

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


def remove_pkg_from_usepackage_line(orig: str, drop_pkg: str) -> str:
    """Remove only drop_pkg from \\usepackage[opts]{p1, p2}; comment out line only if drop_pkg was the sole package."""
    def repl(m):
        opts = f"[{m.group(1)}]" if m.group(1) is not None else ""
        pkgs = [p.strip() for p in m.group(2).split(",") if p.strip()]
        kept = [p for p in pkgs if p != drop_pkg]
        if not kept:
            return f"% [removed {drop_pkg}] " + m.group(0)
        return f"\\usepackage{opts}{{{', '.join(kept)}}}"
    return re.sub(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]+)\}", repl, orig, count=1)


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
        file_edits = []

        def rec_file(line: int, orig: str, upd: str, cat: str, reason: str):
            if orig == upd:
                return
            file_edits.append({
                "file": rel,
                "line": line,
                "original": orig,
                "updated": upd,
                "category": cat,
                "reason": reason,
            })

        # 1. Fix mismatched \end{...}, package conflicts, duplicate packages, and table column mismatches
        for d in f_diags:
            if d["code"] == "unbalanced_environment" and d.get("open_env") and d.get("close_env"):
                idx = d["line"] - 1
                if 0 <= idx < len(lines):
                    orig = lines[idx]
                    upd = orig.replace(f"\\end{{{d['close_env']}}}", f"\\end{{{d['open_env']}}}", 1)
                    if upd != orig:
                        lines[idx] = upd
                        rec_file(d["line"], orig, upd, "unbalanced_environment",
                                 f"Matched \\end{{{d['open_env']}}} to \\begin{{{d['open_env']}}} (line {d['open_line']})")
            elif d["code"] == "package_conflict":
                idx = d["line"] - 1
                if 0 <= idx < len(lines):
                    orig = lines[idx]
                    drop = d.get("drop_pkg") or (d.get("packages") or [""])[-1]
                    if drop and drop in orig and not orig.lstrip().startswith("%"):
                        upd = remove_pkg_from_usepackage_line(orig, drop)
                        lines[idx] = upd
                        rec_file(d["line"], orig, upd, "package_conflict", d["root_cause"])
            elif d["code"] == "duplicate_package_load":
                idx = d["line"] - 1
                if 0 <= idx < len(lines):
                    orig = lines[idx]
                    pkg_d = d.get("package", "")
                    if pkg_d and not orig.lstrip().startswith("%"):
                        upd = remove_pkg_from_usepackage_line(orig, pkg_d)
                        lines[idx] = upd
                        rec_file(d["line"], orig, upd, "duplicate_package_load", d["root_cause"])
            elif d["code"] == "label_before_caption":
                idx = d["line"] - 1
                lbl_k = d.get("label", "")
                cap_idx = (d["caption_line"] - 1) if d.get("caption_line") else next((j for j in range(idx + 1, min(idx + 25, len(lines))) if "\\caption" in strip_comment(lines[j])), None)
                if cap_idx is not None and cap_idx != idx and lbl_k and f"\\label{{{lbl_k}}}" in lines[idx]:
                    # Walk forward from cap_idx until \caption{...} braces close so multi-line or commented captions never swallow \label
                    end_cap_idx = cap_idx
                    b_bal = 0
                    started = False
                    for j in range(cap_idx, min(cap_idx + 15, len(lines))):
                        c_part = strip_comment(lines[j])
                        if j == cap_idx:
                            cp = c_part.find("\\caption")
                            c_part = c_part[cp:] if cp != -1 else c_part
                        op_c, cl_c = count_unescaped_braces(c_part)
                        if op_c > 0:
                            started = True
                        b_bal += op_c - cl_c
                        end_cap_idx = j
                        if started and b_bal <= 0:
                            break
                    orig_lbl = lines[idx]
                    upd_lbl = orig_lbl.replace(f"\\label{{{lbl_k}}}", f"% [moved after caption] \\label{{{lbl_k}}}", 1)
                    lines[idx] = upd_lbl
                    rec_file(d["line"], orig_lbl, upd_lbl, "label_before_caption", d["root_cause"])
                    orig_cap = lines[end_cap_idx]
                    upd_cap = orig_cap + f"\n\\label{{{lbl_k}}}"
                    lines[end_cap_idx] = upd_cap
                    rec_file(end_cap_idx + 1, orig_cap, upd_cap, "label_before_caption", f"Placed \\label{{{lbl_k}}} on clean line after \\caption")
                else:
                    unresolved.append(d)
            elif d["code"] == "table_column_mismatch" and d.get("actual_cells") and d.get("declared_cols"):
                for i in range(min(d["line"] - 1, len(lines) - 1), -1, -1):
                    tspec_old = extract_tabular_spec(lines[i])
                    if tspec_old is not None:
                        if i not in fixed_tabular_lines:
                            fixed_tabular_lines.add(i)
                            orig = lines[i]
                            diff = d["actual_cells"] - d["declared_cols"]
                            if diff > 0:
                                new_spec = tspec_old + ("c" * diff)
                                upd = orig.replace("{" + tspec_old + "}", "{" + new_spec + "}", 1)
                                if upd != orig:
                                    lines[i] = upd
                                    rec_file(i + 1, orig, upd, "table_column_mismatch",
                                             f"Expanded tabular spec from {d['declared_cols']} to {d['actual_cells']} columns")
                        break
            elif d["code"] == "unresolved_bibliography":
                bib_files = d.get("bib_files") or inv.get("bib_files") or []
                idx = d["line"] - 1
                if bib_files and 0 <= idx < len(lines):
                    stem = os.path.splitext(bib_files[0])[0].replace("\\", "/")
                    orig = lines[idx]
                    bib_block = f"\\bibliographystyle{{plain}}\n\\bibliography{{{stem}}}\n"
                    upd = bib_block + orig if "\\end{document}" in strip_comment(orig) else orig + "\n" + bib_block.rstrip("\n")
                    lines[idx] = upd
                    rec_file(d["line"], orig, upd, "unresolved_bibliography",
                             f"Added \\bibliographystyle{{plain}} and \\bibliography{{{stem}}} so \\cite keys resolve")
                else:
                    unresolved.append(d)
            elif d["code"] == "missing_bibliographystyle":
                idx = d["line"] - 1
                if 0 <= idx < len(lines):
                    orig = lines[idx]
                    upd = "\\bibliographystyle{plain}\n" + orig
                    lines[idx] = upd
                    rec_file(d["line"], orig, upd, "missing_bibliographystyle",
                             "Inserted \\bibliographystyle{plain} before \\bibliography{...}")
            elif d["code"] in ("unbalanced_braces", "unclosed_math_delimiter", "unbalanced_left_right", "recursive_input_cycle", "unresolved_ref_key", "unresolved_cite_key", "missing_asset_or_cls", "duplicate_label", "table_columns_unverifiable"):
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
                    rec_file(h_idx + 1, orig_h, upd_h, "package_order_violation",
                             "Reordered \\usepackage{hyperref} to load after standard packages and before cleveref")

                if all_missing_pkgs or move_h:
                    anchor_idx = c_idx
                    orig_anchor = lines[anchor_idx]
                    prefix = "".join(f"\\usepackage{{{p}}}\n" for p in all_missing_pkgs)
                    if move_h:
                        prefix += orig_h + "\n"
                    elif h_idx is not None and all_missing_pkgs:
                        anchor_idx = h_idx
                        orig_anchor = lines[anchor_idx]
                    upd_anchor = prefix + orig_anchor
                    lines[anchor_idx] = upd_anchor
                    cat = "missing_required_package" if all_missing_pkgs else "package_order_violation"
                    rsn = (f"Added missing required package(s): {', '.join(all_missing_pkgs)}" if all_missing_pkgs else "") + ("; placed hyperref after standard packages" if move_h else "")
                    rec_file(anchor_idx + 1, orig_anchor, upd_anchor, cat, rsn.strip("; "))

        # 3. Unclosed environments at EOF
        for d in f_diags:
            if d["code"] == "unbalanced_environment" and not d.get("close_env") and d.get("open_env"):
                if lines:
                    orig_last = lines[-1]
                    upd_last = orig_last + f"\n\\end{{{d['open_env']}}}"
                    lines[-1] = upd_last
                    rec_file(len(lines), orig_last, upd_last, "unbalanced_environment",
                             f"Closed unclosed \\begin{{{d['open_env']}}} from line {d['open_line']}")

        # Compute exact original_span & fixed_span with cumulative line_offset in ascending line order
        offset = 0
        for fe in sorted(file_edits, key=lambda x: x["line"]):
            edit_seq += 1
            added = fe["updated"].count("\n") - fe["original"].count("\n")
            l0 = fe["line"]
            fe["edit_id"] = f"E{edit_seq:03d}"
            fe["original_span"] = [l0, l0]
            fe["fixed_span"] = [l0 + offset, l0 + offset + added]
            fe["lines_added"] = added
            offset += added
            edits.append(fe)

        out_fp = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(os.path.abspath(out_fp)), exist_ok=True)
        open(out_fp, "w", encoding="utf-8").write("\n".join(lines) + "\n")

    # Also handle BibTeX diagnostics (auto-escape unescaped '&' in copied .bib, flag duplicate_bib_key)
    bib_diags = [d for d in diag_rep.get("diagnostics", []) if d["code"] in ("unescaped_bib_ampersand", "duplicate_bib_key")]
    for d in bib_diags:
        if d["code"] == "duplicate_bib_key":
            unresolved.append(d)

    # Recursively copy .bib / .cls / .sty / .bst / graphic assets preserving relative paths
    base_dir = inv.get("base_dir", "")
    if base_dir and os.path.isdir(base_dir) and os.path.abspath(base_dir) != os.path.abspath(out_dir):
        for dp, _, fns in os.walk(base_dir):
            for fn in sorted(fns):
                if fn.lower().endswith((".bib", ".cls", ".sty", ".bst", ".png", ".pdf", ".jpg", ".jpeg", ".eps")):
                    src_p = os.path.join(dp, fn)
                    rel_a = os.path.relpath(src_p, base_dir)
                    dst_p = os.path.join(out_dir, rel_a)
                    os.makedirs(os.path.dirname(os.path.abspath(dst_p)), exist_ok=True)
                    shutil.copy2(src_p, dst_p)

    # Auto-escape unescaped '&' in copied .bib files (non-URL/DOI lines)
    if any(d["code"] == "unescaped_bib_ampersand" for d in bib_diags):
        for dp, _, fns in os.walk(out_dir):
            for fn in sorted(fns):
                if fn.lower().endswith(".bib"):
                    bp = os.path.join(dp, fn)
                    b_lines = open(bp, encoding="utf-8", errors="replace").read().splitlines()
                    new_b = []
                    for bln in b_lines:
                        if not re.search(r"^\s*(?:url|doi|howpublished)\s*=", bln, re.I):
                            bln = re.sub(r"(?<!\\)&", r"\\&", bln)
                        new_b.append(bln)
                    open(bp, "w", encoding="utf-8").write("\n".join(new_b) + "\n")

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


def cmd_sync_edits(inv_path: str, fixed_dir: str, draft_path: str, default_reason: str) -> int:
    """Recompute line-accurate tex_edits[] by diffing fixed_dir against tex_inventory.json after manual/LLM authoring."""
    inv = json.load(open(inv_path, encoding="utf-8"))
    prev_reasons = {}
    prev_unresolved = []
    if os.path.exists(draft_path):
        prev = json.load(open(draft_path, encoding="utf-8"))
        prev_unresolved = prev.get("unresolved_issues") or []
        for e in prev.get("tex_edits") or []:
            prev_reasons[(e.get("file"), e.get("line"))] = (e.get("category", "manual_edit"), e.get("reason", ""))

    edits = []
    seq = 0
    for f in inv.get("files", []):
        rel = f["rel_path"]
        fp = os.path.join(fixed_dir, rel)
        if not os.path.exists(fp):
            continue
        orig_lines = [x["text"] for x in f.get("lines", [])]
        new_lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
        sm = difflib.SequenceMatcher(a=orig_lines, b=new_lines, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            anchor_idx = min(i1, len(orig_lines) - 1) if orig_lines else 0
            lno = anchor_idx + 1
            orig_first = orig_lines[anchor_idx] if orig_lines else ""
            if tag == "insert":
                ins_block = "\n".join(new_lines[j1:j2])
                upd_str = (ins_block + "\n" + orig_first) if i1 < len(orig_lines) else (orig_first + "\n" + ins_block)
            elif tag == "delete":
                upd_str = f"% [removed lines {i1+1}..{i2}]"
            else:
                upd_str = "\n".join(new_lines[j1:j2]) or f"% [cleared line {lno}]"
            cat, rsn = prev_reasons.get((rel, lno), ("task_authoring_or_fix", default_reason))
            if not rsn or len(rsn.strip()) < 4:
                rsn = default_reason
            seq += 1
            edits.append({
                "edit_id": f"E{seq:03d}",
                "file": rel,
                "line": lno,
                "original_span": [lno, max(lno, i2)],
                "fixed_span": [j1 + 1, max(j1 + 1, j2)],
                "lines_added": (j2 - j1) - (i2 - i1),
                "original": orig_first,
                "updated": upd_str,
                "category": cat,
                "reason": rsn,
            })

    inv_rels = {f["rel_path"] for f in inv.get("files", [])}
    new_files = []
    if os.path.isdir(fixed_dir):
        for dp, _, fns in os.walk(fixed_dir):
            for fn in sorted(fns):
                if fn.lower().endswith(".tex"):
                    rel_n = os.path.relpath(os.path.join(dp, fn), fixed_dir).replace("\\", "/")
                    if rel_n not in inv_rels:
                        new_files.append(rel_n)

    draft = {
        "schema": "weekly-skill.latex_draft/1",
        "main_file": inv.get("main_file"),
        "fixed_dir": os.path.abspath(fixed_dir),
        "tex_edits": edits,
        "new_files": new_files,
        "unresolved_issues": prev_unresolved,
    }
    os.makedirs(os.path.dirname(os.path.abspath(draft_path)), exist_ok=True)
    json.dump(draft, open(draft_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"draft": os.path.abspath(draft_path), "synced_edits": len(edits)}, ensure_ascii=False, indent=2))
    return 0


def cmd_compile(tex_path: str, engine: str, out_dir: str, report_path: str) -> int:
    os.makedirs(out_dir, exist_ok=True)
    tools = detect_tex_tools()
    tex_raw = open(tex_path, encoding="utf-8", errors="replace").read() if os.path.exists(tex_path) else ""
    needs_unicode_tex = bool(re.search(r"[\u4e00-\u9fff]|\\usepackage(?:\[[^\]]*\])?\{(?:ctex|xeCJK|fontspec)\}|\\documentclass(?:\[[^\]]*\])?\{ctex", tex_raw))
    if engine != "auto":
        chosen = engine
    elif needs_unicode_tex and "xelatex" in tools:
        chosen = "xelatex"
    elif needs_unicode_tex and "lualatex" in tools:
        chosen = "lualatex"
    else:
        chosen = next((e for e in TEX_ENGINES if e in tools), None)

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
            "preview_pngs": [],
            "compile_errors": [],
            "compile_warnings": [],
            "note": "No TeX distribution binary (pdflatex/xelatex/lualatex) found in PATH; static AST verification only.",
        }
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        json.dump(rec, open(report_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0

    work_dir = os.path.dirname(os.path.abspath(tex_path))
    abs_out = os.path.abspath(out_dir)
    tex_bn = os.path.basename(tex_path)
    stem = os.path.splitext(tex_bn)[0]
    # Stage project files into abs_out and run with cwd=abs_out so TeX Live openout_any=p never blocks bibtex/biber
    if os.path.abspath(work_dir) != abs_out:
        for dp, _, fns in os.walk(work_dir):
            for fn in sorted(fns):
                sp = os.path.join(dp, fn)
                rel_s = os.path.relpath(sp, work_dir)
                dp_dst = os.path.join(abs_out, rel_s)
                os.makedirs(os.path.dirname(dp_dst), exist_ok=True)
                if os.path.abspath(sp) != os.path.abspath(dp_dst):
                    shutil.copy2(sp, dp_dst)

    passes = []
    env = dict(os.environ)
    env["BIBINPUTS"] = abs_out + os.pathsep + work_dir + os.pathsep + env.get("BIBINPUTS", "")
    env["TEXINPUTS"] = abs_out + os.pathsep + work_dir + os.pathsep + env.get("TEXINPUTS", "")

    timed_out = False

    def run_pass(cmd: list[str]) -> int:
        nonlocal timed_out
        try:
            p = subprocess.run(cmd, cwd=abs_out, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            passes.append({"cmd": " ".join(cmd), "cwd": abs_out, "returncode": p.returncode})
            return p.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            passes.append({"cmd": " ".join(cmd), "cwd": abs_out, "returncode": 124, "timed_out": True})
            return 124

    # Use -file-line-error -interaction=nonstopmode (without -halt-on-error) to collect ALL errors across subfiles
    chosen_bin = tools[chosen]
    rc = run_pass([chosen_bin, "-file-line-error", "-interaction=nonstopmode", tex_bn])
    bcf_p = os.path.join(abs_out, stem + ".bcf")
    aux_p = os.path.join(abs_out, stem + ".aux")
    if os.path.exists(bcf_p) and "biber" in tools:
        run_pass([tools["biber"], stem])
        rc = run_pass([chosen_bin, "-file-line-error", "-interaction=nonstopmode", tex_bn])
        if rc == 0:
            rc = run_pass([chosen_bin, "-file-line-error", "-interaction=nonstopmode", tex_bn])
    elif os.path.exists(aux_p):
        aux_txt = open(aux_p, encoding="utf-8", errors="replace").read()
        if "\\citation" in aux_txt and "bibtex" in tools:
            run_pass([tools["bibtex"], stem])
            rc = run_pass([chosen_bin, "-file-line-error", "-interaction=nonstopmode", tex_bn])
            if rc == 0:
                rc = run_pass([chosen_bin, "-file-line-error", "-interaction=nonstopmode", tex_bn])

    pdf_p = os.path.join(abs_out, stem + ".pdf")
    pdf_ok = os.path.exists(pdf_p) and rc == 0
    pages = 0
    preview_pngs = []
    if pdf_ok:
        try:
            import fitz  # type: ignore
            d = fitz.open(pdf_p)
            pages = len(d)
            for p_idx in range(min(pages, 3)):
                pix = d[p_idx].get_pixmap(dpi=150)
                png_p = os.path.join(abs_out, f"preview_page{p_idx+1}.png")
                pix.save(png_p)
                preview_pngs.append(png_p)
            d.close()
        except Exception:
            pass

    log_p = os.path.join(abs_out, stem + ".log")
    comp_errs, comp_warns = [], []
    if os.path.exists(log_p):
        for ln in open(log_p, encoding="utf-8", errors="replace"):
            s_ln = ln.strip()
            if s_ln.startswith("!") or re.match(r"^(\.?/?[^\s:]+\.tex):(\d+):\s*(.+)$", s_ln):
                comp_errs.append(s_ln)
            elif "Warning:" in s_ln:
                comp_warns.append(s_ln)

    if timed_out:
        comp_errs.insert(0, "Compilation pass timed out after 90s (possible infinite macro loop or recursive \\input)")

    rec = {
        "schema": "weekly-skill.latex_compile/1",
        "compiler_available": True,
        "available_tools": tools,
        "engine_used": chosen,
        "compile_status": "timed_out" if timed_out else ("success" if pdf_ok else "failed"),
        "passes": passes,
        "pdf_generated": pdf_ok,
        "pdf_path": pdf_p if pdf_ok else None,
        "pdf_pages": pages,
        "preview_pngs": preview_pngs,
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

    ps = sub.add_parser("sync-edits")
    ps.add_argument("--inventory", required=True)
    ps.add_argument("--fixed-dir", required=True)
    ps.add_argument("--draft", required=True)
    ps.add_argument("--reason", default="Applied task-requested LaTeX authoring and structural edits")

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
    if a.cmd == "sync-edits":
        return cmd_sync_edits(a.inventory, a.fixed_dir, a.draft, a.reason)
    if a.cmd == "compile":
        return cmd_compile(a.tex, a.engine, a.out_dir, a.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
