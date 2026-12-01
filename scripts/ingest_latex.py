#!/usr/bin/env python3
"""Ingest and structurally index LaTeX projects (.tex, subfiles, .bib, .cls, .log) with line-accurate baselines."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

INSTRUCTION_NAMES = {"case.json", "task.md", "readme.md", "instructions.md", "prompt.md"}
TEX_EXTS = {".tex"}
BIB_EXTS = {".bib"}
LOG_EXTS = {".log"}
CLS_EXTS = {".cls", ".sty"}
BINARY_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".eps", ".zip", ".docx", ".doc", ".xlsx", ".pptx"}

PKG_RE = re.compile(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]+)\}")
DOC_CLS_RE = re.compile(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]+)\}")
INPUT_RE = re.compile(r"\\(?:input|include)\{([^}]+)\}")
BEGIN_RE = re.compile(r"\\begin\{([a-zA-Z0-9_*]+)\}")
END_RE = re.compile(r"\\end\{([a-zA-Z0-9_*]+)\}")
LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
REF_RE = re.compile(r"\\(?:eq|auto|page|c|C)?ref\{([^}]+)\}")
CITE_RE = re.compile(r"\\cite[a-zA-Z*]*\{([^}]+)\}")
INC_GRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
TABULAR_RE = re.compile(r"\\begin\{tabular\*?\}(?:\{[^}]*\})?\{([^}]+)\}")
BIB_ENTRY_RE = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.I)


def sha256_16(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def strip_comment(line: str) -> str:
    # Neutralize inline \verb|...| first so %, $, {, } inside \verb never trigger false positives
    s = re.sub(r"\\verb\*?([^a-zA-Z0-9\s]).*?\1", lambda m: " " * len(m.group(0)), line)
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "%" and (i == 0 or s[i - 1] != "\\"):
            break
        out.append(ch)
        i += 1
    return "".join(out)


FILE_LINE_ERR_RE = re.compile(r"^(\.?/?[^\s:]+\.tex):(\d+):\s*(.+)$")


def decode_bytes_smart(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def parse_bib_file(path: str, base_dir: str | None = None) -> tuple[list[dict], list[dict]]:
    raw = decode_bytes_smart(open(path, "rb").read())
    rel = os.path.relpath(path, base_dir).replace("\\", "/") if base_dir else os.path.basename(path)
    entries = []
    issues = []
    seen_keys = {}
    lines = raw.splitlines()
    for lno, ln in enumerate(lines, 1):
        m = BIB_ENTRY_RE.search(ln)
        if m:
            et = m.group(1).lower()
            if et in ("string", "preamble", "comment"):
                continue
            k = m.group(2).strip()
            if k in seen_keys:
                issues.append({"file": rel, "line": lno, "code": "duplicate_bib_key", "key": k, "first_line": seen_keys[k],
                               "root_cause": f"Duplicate BibTeX entry key '{k}' (first at line {seen_keys[k]})"})
            else:
                seen_keys[k] = lno
            entries.append({"key": k, "entry_type": et, "source_file": rel, "line": lno})
        rest_ln = ln[m.end():] if m else ln
        if not re.search(r"^\s*(?:url|doi|howpublished)\s*=", rest_ln, re.I):
            # Detect unescaped '&' inside BibTeX text fields (causes Misplaced alignment tab & in .bbl)
            if re.search(r"(?<!\\)&", strip_comment(rest_ln)):
                issues.append({"file": rel, "line": lno, "code": "unescaped_bib_ampersand",
                               "root_cause": "Unescaped '&' in BibTeX field breaks .bbl compilation; escape as '\\&'"})
    return entries, issues


def parse_log_file(path: str) -> dict:
    raw = decode_bytes_smart(open(path, "rb").read())
    lines = raw.splitlines()
    errors = []
    warnings = []
    for idx, ln in enumerate(lines, 1):
        flm = FILE_LINE_ERR_RE.match(ln.strip())
        if flm:
            errors.append({"log_line": idx, "tex_file": flm.group(1), "tex_line": int(flm.group(2)), "message": flm.group(3).strip()})
        elif ln.startswith("!"):
            ctx_line = None
            for nxt in lines[idx : idx + 4]:
                lm = re.match(r"^l\.(\d+)\b", nxt.strip())
                if lm:
                    ctx_line = int(lm.group(1))
                    break
            errors.append({"log_line": idx, "tex_line": ctx_line, "message": ln.strip()})
        elif "LaTeX Warning:" in ln or ("Package " in ln and "Warning:" in ln):
            warnings.append({"log_line": idx, "message": ln.strip()})
    return {"source_file": os.path.basename(path), "error_count": len(errors), "warning_count": len(warnings), "errors": errors[:50], "warnings": warnings[:50]}


def parse_tex_file(path: str, base_dir: str) -> dict:
    raw_bytes = open(path, "rb").read()
    if raw_bytes.startswith(b"PK\x03\x04") or b"\x00" in raw_bytes[:2048]:
        raise ValueError(f"Binary stream detected in {path}")
    text = decode_bytes_smart(raw_bytes)
    lines = text.splitlines()
    rel = os.path.relpath(path, base_dir).replace("\\", "/")

    doc_class = None
    packages = []
    inputs = []
    labels = []
    refs = []
    cites = []
    graphics = []
    bibitems = []

    for lno, raw_ln in enumerate(lines, 1):
        code = strip_comment(raw_ln)
        if not code.strip():
            continue
        dm = DOC_CLS_RE.search(code)
        if dm and doc_class is None:
            doc_class = {"name": dm.group(2).strip(), "options": (dm.group(1) or "").strip(), "line": lno}
        for pm in PKG_RE.finditer(code):
            opts = (pm.group(1) or "").strip()
            for p in pm.group(2).split(","):
                if p.strip():
                    packages.append({"name": p.strip(), "options": opts, "line": lno})
        for im in INPUT_RE.finditer(code):
            tgt = im.group(1).strip()
            if not tgt.endswith(".tex"):
                tgt_tex = tgt + ".tex"
            else:
                tgt_tex = tgt
            inputs.append({"target": tgt_tex, "line": lno})
        for lm in LABEL_RE.finditer(code):
            labels.append({"key": lm.group(1).strip(), "line": lno, "file": rel})
        for rm in REF_RE.finditer(code):
            for k in rm.group(1).split(","):
                if k.strip():
                    refs.append({"key": k.strip(), "line": lno, "file": rel})
        for cm in CITE_RE.finditer(code):
            for k in cm.group(1).split(","):
                if k.strip():
                    cites.append({"key": k.strip(), "line": lno, "file": rel})
        for gm in INC_GRAPHICS_RE.finditer(code):
            graphics.append({"path": gm.group(1).strip(), "line": lno, "file": rel})
        for bm in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", code):
            bibitems.append(bm.group(1).strip())

    return {
        "rel_path": rel,
        "abs_path": os.path.abspath(path),
        "sha256_16": sha256_16(path),
        "line_count": len(lines),
        "lines": [{"line": i, "text": ln} for i, ln in enumerate(lines, 1)],
        "documentclass": doc_class,
        "packages": packages,
        "inputs": inputs,
        "labels": labels,
        "refs": refs,
        "cites": cites,
        "graphics": graphics,
        "bibitems": bibitems,
        "has_begin_document": any("\\begin{document}" in strip_comment(ln) for ln in lines),
        "has_end_document": any("\\end{document}" in strip_comment(ln) for ln in lines),
        "has_bibliography_cmd": any(
            re.search(r"\\(?:bibliography|addbibresource|printbibliography)\b|\\begin\{thebibliography\}", strip_comment(ln))
            for ln in lines
        ),
        "has_bib_cmd": any(re.search(r"\\bibliography\{", strip_comment(ln)) for ln in lines),
        "has_bibstyle_cmd": any(re.search(r"\\bibliographystyle\{", strip_comment(ln)) for ln in lines),
        "has_biblatex_cmd": any(re.search(r"\\(?:addbibresource|printbibliography)\b|\\begin\{thebibliography\}", strip_comment(ln)) for ln in lines),
    }


MATERIAL_EXTS = {".md", ".txt", ".json", ".csv", ".tsv", ".pdf"}
FIGURE_EXTS = {".png", ".jpg", ".jpeg", ".eps", ".svg"}


def extract_material_text(path: str) -> tuple[dict | None, int, dict]:
    ext = os.path.splitext(path)[1].lower()
    bn = os.path.basename(path)
    if ext == ".pdf":
        try:
            import fitz  # type: ignore
            doc = fitz.open(path)
            if doc.is_encrypted:
                return None, 5, {"fatal": "encrypted", "path": path, "message": "Encrypted PDF requires password"}
            pages = [p.get_text("text").strip() for p in doc]
            doc.close()
            txt = "\n\n".join(x for x in pages if x)
            if not txt.strip():
                return None, 4, {"fatal": "no_text", "path": path, "message": "Scanned PDF without extractable text layer"}
            return {"file": bn, "sha256_16": sha256_16(path), "format": "pdf", "pages": len(pages), "text": txt[:40000]}, 0, {}
        except ImportError:
            return None, 3, {"fatal": "no_backend", "path": path, "message": "pymupdf not installed for PDF extraction"}
    raw = open(path, encoding="utf-8", errors="replace").read()
    return {"file": bn, "sha256_16": sha256_16(path), "format": ext.lstrip("."), "chars": len(raw), "text": raw[:40000]}, 0, {}


def cmd_inspect(input_dir: str, out_path: str | None) -> int:
    info = {
        "input_dir": os.path.abspath(input_dir),
        "mode": "repair_or_adapt",
        "tex_files": [],
        "bib_files": [],
        "cls_sty_files": [],
        "log_files": [],
        "source_material_files": [],
        "figure_files": [],
        "asset_files": [],
        "instruction_files": [],
        "main_tex": None,
        "contract_keys": [],
        "case": None,
    }
    if not os.path.exists(input_dir) or not os.path.isdir(input_dir):
        if out_path:
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            json.dump(info, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps({"fatal": "not_found", "input_dir": os.path.abspath(input_dir)}, ensure_ascii=False, indent=2))
        return 2

    try:
        for dp, _, fns in os.walk(input_dir):
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                ext = os.path.splitext(fn)[1].lower()
                rel = os.path.relpath(fp, input_dir).replace("\\", "/")
                entry = {"path": fp, "rel": rel, "bytes": os.path.getsize(fp)}
                if fn.lower() in INSTRUCTION_NAMES or "contract" in fn.lower():
                    info["instruction_files"].append(entry)
                elif ext in TEX_EXTS:
                    info["tex_files"].append(entry)
                elif ext in BIB_EXTS:
                    info["bib_files"].append(entry)
                elif ext in CLS_EXTS:
                    info["cls_sty_files"].append(entry)
                elif ext in LOG_EXTS:
                    info["log_files"].append(entry)
                elif ext in MATERIAL_EXTS:
                    info["source_material_files"].append(entry)
                elif ext in FIGURE_EXTS:
                    info["figure_files"].append(entry)
                else:
                    info["asset_files"].append(entry)
    except PermissionError as exc:
        print(json.dumps({"fatal": "permission_denied", "input_dir": os.path.abspath(input_dir), "message": str(exc)}, ensure_ascii=False, indent=2))
        return 5

    # Identify main tex file (contains \documentclass)
    for tf in info["tex_files"]:
        txt = open(tf["path"], encoding="utf-8", errors="replace").read()
        if "\\documentclass" in txt:
            info["main_tex"] = tf["path"]
            break
    if not info["main_tex"] and info["tex_files"]:
        info["main_tex"] = sorted(info["tex_files"], key=lambda x: -x["bytes"])[0]["path"]
    info["mode"] = "repair_or_adapt" if info["main_tex"] else "author_from_materials"

    cp = next((f["path"] for f in info["instruction_files"] if os.path.basename(f["path"]).lower() == "case.json"), None)
    if cp and os.path.exists(cp):
        c = json.load(open(cp, encoding="utf-8"))
        info["case"] = c
        oc = c.get("output_contract")
        if isinstance(oc, dict):
            info["contract_keys"] = list((oc.get("properties") or oc.get("fields") or oc).keys())
        elif isinstance(oc, list):
            info["contract_keys"] = [x.get("name") or x.get("field") or x for x in oc]

    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        json.dump(info, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    if not (info["tex_files"] or info["bib_files"] or info["source_material_files"] or info["instruction_files"]):
        print(json.dumps({"fatal": "empty_input", "input_dir": os.path.abspath(input_dir)}, ensure_ascii=False, indent=2))
        return 4

    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_parse(tex_path: str | None, bib_paths: list[str], log_paths: list[str], mat_paths: list[str], input_dir: str | None, out_dir: str) -> int:
    os.makedirs(out_dir, exist_ok=True)
    materials = []
    for mp in mat_paths:
        if not os.path.exists(mp):
            err = {"fatal": "not_found", "path": mp}
            json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
            print(json.dumps(err))
            return 2
        m_doc, m_rc, m_err = extract_material_text(mp)
        if m_doc is None:
            json.dump(m_err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
            print(json.dumps(m_err))
            return m_rc
        materials.append(m_doc)

    authoring_mode = False
    if not tex_path:
        if not materials and not input_dir:
            err = {"fatal": "not_found", "message": "Either --tex or --materials/--input-dir is required"}
            json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
            print(json.dumps(err))
            return 2
        authoring_mode = True
        starter_dir = os.path.join(out_dir, "starter")
        os.makedirs(starter_dir, exist_ok=True)
        src_root = os.path.abspath(input_dir) if input_dir and os.path.isdir(input_dir) else (os.path.dirname(os.path.abspath(mat_paths[0])) if mat_paths else starter_dir)
        # Copy any .bib / .cls / .sty / figures into starter_dir
        cls_name = "article"
        for dp, _, fns in os.walk(src_root):
            for fn in sorted(fns):
                if fn.lower().endswith((".bib", ".cls", ".sty", ".bst", ".png", ".pdf", ".jpg", ".jpeg", ".eps")):
                    sp = os.path.join(dp, fn)
                    rel_s = os.path.relpath(sp, src_root)
                    if fn.lower().endswith(".pdf") and any(os.path.abspath(sp) == os.path.abspath(m) for m in mat_paths):
                        continue
                    dp_out = os.path.join(starter_dir, rel_s)
                    os.makedirs(os.path.dirname(os.path.abspath(dp_out)), exist_ok=True)
                    if os.path.abspath(sp) != os.path.abspath(dp_out):
                        import shutil
                        shutil.copy2(sp, dp_out)
                    if fn.lower().endswith(".cls") and cls_name == "article":
                        cls_name = os.path.splitext(fn)[0]
        has_cjk = any(re.search(r"[\u4e00-\u9fff]", m.get("text", "")) for m in materials)
        starter_lines = [
            f"\\documentclass{{{cls_name}}}",
            *(["\\usepackage[UTF8]{ctex}"] if has_cjk else []),
            "\\usepackage{amsmath,amssymb}",
            "\\usepackage{booktabs}",
            "\\usepackage{graphicx}",
            "\\usepackage{hyperref}",
            "\\begin{document}",
            "\\section{Introduction}",
            "Starter scaffold initialized from provided source materials.",
            "\\end{document}",
        ]
        tex_path = os.path.join(starter_dir, "main.tex")
        open(tex_path, "w", encoding="utf-8").write("\n".join(starter_lines) + "\n")

    if not os.path.exists(tex_path):
        err = {"fatal": "not_found", "path": tex_path}
        json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
        print(json.dumps(err))
        return 2

    ext = os.path.splitext(tex_path)[1].lower()
    if ext in BINARY_EXTS:
        err = {"fatal": "unsupported_format", "message": f"Main TeX input cannot be binary format: {ext}"}
        json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
        print(json.dumps(err))
        return 4

    base_dir = os.path.dirname(os.path.abspath(tex_path))
    parsed_files = []
    seen_paths = set()
    active_stack = []
    missing_subfiles = []
    input_cycles = []

    def visit(fp: str):
        ap = os.path.abspath(fp)
        if ap in active_stack:
            input_cycles.append({"target": os.path.relpath(ap, base_dir).replace("\\", "/")})
            return
        if ap in seen_paths:
            return
        seen_paths.add(ap)
        active_stack.append(ap)
        info = parse_tex_file(ap, base_dir)
        parsed_files.append(info)
        for imp in info["inputs"]:
            sub_fp = os.path.join(base_dir, imp["target"])
            if os.path.exists(sub_fp):
                visit(sub_fp)
            else:
                missing_subfiles.append({"parent": info["rel_path"], "line": imp["line"], "target": imp["target"]})
        active_stack.pop()

    try:
        visit(tex_path)
    except ValueError as exc:
        err = {"fatal": "unsupported_format", "message": str(exc)}
        json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
        print(json.dumps(err))
        return 4

    # Auto-discover referenced .bib files (or sibling .bib when \cite is used) if not explicitly provided
    if not bib_paths:
        ref_bibs = []
        for pf in parsed_files:
            for ln in pf.get("lines", []):
                c_ln = strip_comment(ln["text"])
                for bm in re.finditer(r"\\(?:bibliography|addbibresource)\{([^}]+)\}", c_ln):
                    for part in bm.group(1).split(","):
                        b_rel = part.strip()
                        if b_rel and not b_rel.lower().endswith(".bib"):
                            b_rel += ".bib"
                        cand = os.path.join(base_dir, b_rel)
                        if os.path.exists(cand) and cand not in ref_bibs:
                            ref_bibs.append(cand)
        if ref_bibs:
            bib_paths.extend(ref_bibs)
        elif any(pf.get("cites") for pf in parsed_files) or authoring_mode:
            for dp, _, fns in os.walk(base_dir):
                for fn in sorted(fns):
                    if fn.lower().endswith(".bib"):
                        bib_paths.append(os.path.join(dp, fn))

    bib_entries = []
    bib_issues = []
    for bp in bib_paths:
        if not os.path.exists(bp):
            err = {"fatal": "not_found", "path": bp}
            json.dump(err, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)
            print(json.dumps(err))
            return 2
        ents, iss = parse_bib_file(bp, base_dir)
        bib_entries.extend(ents)
        bib_issues.extend(iss)

    logs = []
    for lp in log_paths:
        if os.path.exists(lp):
            logs.append(parse_log_file(lp))

    local_cls = [fn for fn in sorted(os.listdir(base_dir)) if fn.lower().endswith((".cls", ".sty"))]
    total_lines = sum(f["line_count"] for f in parsed_files)
    if total_lines == 0 or not any(ln["text"].strip() for f in parsed_files for ln in f["lines"]):
        q = {"warning": "empty_tex_source", "lines": 0, "message": "No non-empty lines found in LaTeX source"}
        json.dump(q, open(os.path.join(out_dir, "quality.json"), "w", encoding="utf-8"), indent=2)

    inv = {
        "schema": "weekly-skill.latex_inventory/1",
        "authoring_mode": authoring_mode,
        "base_dir": base_dir,
        "main_file": os.path.basename(tex_path),
        "files_count": len(parsed_files),
        "total_lines": total_lines,
        "files": parsed_files,
        "missing_subfiles": missing_subfiles,
        "input_cycles": input_cycles,
        "bib_files": [os.path.relpath(b, base_dir).replace("\\", "/") for b in bib_paths],
        "bib_entries": bib_entries,
        "bib_issues": bib_issues,
        "local_cls_sty": local_cls,
        "logs": logs,
        "source_materials": [{"file": m["file"], "sha256_16": m["sha256_16"], "format": m["format"]} for m in materials],
    }
    json.dump(inv, open(os.path.join(out_dir, "tex_inventory.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    if materials:
        json.dump(materials, open(os.path.join(out_dir, "source_materials_extract.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    scaffold = {"tex_edits": []}
    json.dump(scaffold, open(os.path.join(out_dir, "work_scaffold.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    digest = [
        f"# LaTeX Project Digest (`{os.path.basename(tex_path)}`)\n",
        f"- Mode: **{'author_from_materials' if authoring_mode else 'repair_or_adapt'}**",
        f"- Files: **{len(parsed_files)}**, Total Lines: **{total_lines}**, Bib Entries: **{len(bib_entries)}**, Materials: **{len(materials)}**",
        f"- Local `.cls`/`.sty`: `{local_cls}`",
    ]
    if missing_subfiles:
        digest.append(f"- Missing subfiles: `{missing_subfiles}`")
    for m in materials:
        digest.append(f"\n## Material: `{m['file']}` (`{m['format']}`)\n\n{m['text'][:2500]}")
    open(os.path.join(out_dir, "digest.md"), "w", encoding="utf-8").write("\n".join(digest) + "\n")

    print(json.dumps({"out": os.path.abspath(out_dir), "authoring_mode": authoring_mode, "main_tex": os.path.abspath(tex_path), "files": len(parsed_files), "total_lines": total_lines, "bib_entries": len(bib_entries), "materials": len(materials), "missing_subfiles": len(missing_subfiles)}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("inspect")
    pi.add_argument("--input-dir", default="/input")
    pi.add_argument("--out", default=None)

    pp = sub.add_parser("parse")
    pp.add_argument("--tex", default=None)
    pp.add_argument("--bib", nargs="*", default=[])
    pp.add_argument("--log", nargs="*", default=[])
    pp.add_argument("--materials", nargs="*", default=[])
    pp.add_argument("--input-dir", default=None)
    pp.add_argument("--out", default="/app/work/parsed")

    a = ap.parse_args(argv)
    if a.cmd == "inspect":
        return cmd_inspect(a.input_dir, a.out)
    if a.cmd == "parse":
        return cmd_parse(a.tex, a.bib, a.log, a.materials, a.input_dir, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
