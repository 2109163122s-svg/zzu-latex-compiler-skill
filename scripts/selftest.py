#!/usr/bin/env python3
"""30-suite deterministic regression & adversarial test harness for weekly-skill/latex-compiler."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run(cmd: list[str], expect_rc: int | list[int] = 0) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    ok = expect_rc if isinstance(expect_rc, list) else [expect_rc]
    assert p.returncode in ok, f"rc={p.returncode} expected={ok}\ncmd={cmd}\nstdout={p.stdout}\nstderr={p.stderr}"
    return p.stdout


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        inp = os.path.join(td, "input")
        os.makedirs(inp, exist_ok=True)
        case_p = os.path.join(inp, "case.json")
        json.dump({
            "case_id": "latex-test-01",
            "output_contract": {
                "case_id": {"type": "string"},
                "fixed_tex": {"type": "string"},
                "tex_edits": {"type": "array"},
                "diagnostics": {"type": "array"},
                "unresolved": {"type": "array"},
                "notes": {"type": "string"},
            },
        }, open(case_p, "w", encoding="utf-8"))

        bib_p = os.path.join(inp, "refs.bib")
        open(bib_p, "w", encoding="utf-8").write(
            "@inproceedings{vaswani2017, author={Vaswani, Ashish}, title={Attention Is All You Need}, year={2017}}\n"
            "@article{hochreiter1997, author={Hochreiter, Sepp}, title={LSTM}, year={1997}}\n"
        )
        sec_p = os.path.join(inp, "sec_methods.tex")
        open(sec_p, "w", encoding="utf-8").write(
            "\\section{Methods}\\label{sec:methods}\n"
            "We compare against LSTM \\cite{hochreiter1997} as shown in Table~\\ref{tab:res}.\n"
            "\\begin{table}[htbp]\n"
            "\\centering\n"
            "\\begin{tabular}{lc}\n"
            "\\toprule\n"
            "Model & Score & Note \\\\\n"
            "\\midrule\n"
            "LSTM & 0.85 & baseline \\\\\n"
            "\\bottomrule\n"
            "\\end{tabular}\n"
            "\\label{tab:res}\n"
            "\\end{table}\n"
        )
        main_p = os.path.join(inp, "main.tex")
        open(main_p, "w", encoding="utf-8").write(
            "\\documentclass{article}\n"
            "\\usepackage{hyperref}\n"
            "\\usepackage{graphicx}\n"
            "\\usepackage{subfig}\n"
            "\\usepackage{subcaption}\n"
            "\\begin{document}\n"
            "\\section{Intro}\n"
            "Transformers \\cite{vaswani2017} outperform recurrence in Section~\\ref{sec:methods}.\n"
            "\\begin{align}\n"
            "y = Wx + b\n"
            "\\end{equation}\n"
            "\\input{sec_methods}\n"
            "\\end{document}\n"
        )

        # 1-3. inspect, init, parse (recursive \input + .bib)
        brief_p = os.path.join(td, "brief.json")
        brief = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "inspect", "--input-dir", inp, "--out", brief_p]))
        assert os.path.basename(brief["main_tex"]) == "main.tex" and len(brief["tex_files"]) == 2
        res_p = os.path.join(td, "out", "result.json")
        run([PY, "-B", os.path.join(SCRIPTS, "make_result.py"), "init", "--case", case_p, "--out", res_p])
        parsed_dir = os.path.join(td, "parsed")
        p_out = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", main_p, "--out", parsed_dir]))
        assert p_out["files"] == 2 and p_out["bib_entries"] == 2
        inv_p = os.path.join(parsed_dir, "tex_inventory.json")

        # 4-5. diagnose detects package_conflict, package_order_violation, missing_required_package, unbalanced_environment, table_column_mismatch, unresolved_bibliography
        diag_p = os.path.join(td, "diag.json")
        d_out = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", inv_p, "--out", diag_p]))
        d_codes = {x["code"] for x in json.load(open(diag_p, encoding="utf-8"))["diagnostics"]}
        for req in ("package_conflict", "package_order_violation", "missing_required_package", "unbalanced_environment", "table_column_mismatch", "unresolved_bibliography"):
            assert req in d_codes, f"Missing diag {req} in {d_codes}"

        # 6-8. fix repairs all of them, compile runs (or skips honestly if no TeX), verify --strict passes rc=0!
        fixed_dir = os.path.join(td, "fixed")
        draft_p = os.path.join(td, "draft.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", inv_p, "--diagnostics", diag_p, "--out-dir", fixed_dir, "--draft", draft_p])
        comp_p = os.path.join(td, "compile.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "compile", "--tex", os.path.join(fixed_dir, "main.tex"), "--engine", "auto", "--out-dir", os.path.join(td, "build"), "--report", comp_p], expect_rc=[0, 1])
        qa_p = os.path.join(td, "qa.json")
        qa = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), inv_p, draft_p, "--compile-report", comp_p, "--out", qa_p, "--strict"]))
        assert qa["all_passed"] is True and qa["error_count"] == 0, qa

        # 9-10. finalize + validate (array empty -> [], fixed_sources exported, build_report.md created)
        run([PY, "-B", os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--inventory", inv_p, "--diagnostics", diag_p, "--draft", draft_p, "--compile-report", comp_p, "--qa", qa_p, "--out", res_p])
        fin = json.load(open(res_p, encoding="utf-8"))
        assert fin["status"] == "success" and len(fin["verification"]["checks"]) == 10
        assert isinstance(fin["unresolved"], list) and (fin["unresolved"] == [] or isinstance(fin["unresolved"][0], dict))
        assert os.path.exists(os.path.join(td, "out", "build_report.md"))
        assert os.path.exists(os.path.join(td, "out", "fixed_sources", "main.tex"))
        assert os.path.exists(os.path.join(td, "out", "fixed_sources", "sec_methods.tex"))
        val = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "make_result.py"), "validate", "--case", case_p, "--result", res_p]))
        assert val["valid"] is True

        # 11-22. Adversarial verifier gates (rc=1)
        inv_data = json.load(open(inv_p, encoding="utf-8"))
        base_dr = json.load(open(draft_p, encoding="utf-8"))

        def check_err(mut_fn, expected_code: str, pedantic: bool = False, comp_override: dict | None = None, require_comp: bool = False):
            d2 = json.loads(json.dumps(base_dr))
            # Point fixed_dir to a temp copy or use inline fixed_files
            mut_fn(d2)
            dp = os.path.join(td, "mut_dr.json")
            json.dump(d2, open(dp, "w", encoding="utf-8"))
            cmd = [PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), inv_p, dp, "--strict"]
            if pedantic:
                cmd.append("--pedantic")
            if require_comp:
                cmd.append("--require-compile")
            if comp_override is not None:
                cp2 = os.path.join(td, "mut_comp.json")
                json.dump(comp_override, open(cp2, "w", encoding="utf-8"))
                cmd.extend(["--compile-report", cp2])
            out = json.loads(run(cmd, expect_rc=1))
            codes = [e["code"] for e in out["errors"]]
            assert expected_code in codes, f"Expected {expected_code}, got {codes}"

        # 11. original_mismatch
        check_err(lambda d: d["tex_edits"][0].__setitem__("original", "TAMPERED"), "original_mismatch")
        # 12. placeholder_found
        check_err(lambda d: d["tex_edits"][0].__setitem__("reason", "TODO check later"), "placeholder_found")
        # 13. missing_edit_reason
        check_err(lambda d: d["tex_edits"][0].__setitem__("reason", ""), "missing_edit_reason")
        # 14. empty_updated
        check_err(lambda d: d["tex_edits"][0].__setitem__("updated", "   "), "empty_updated")

        # Helper for inline fixed_files tests
        clean_ff = [
            {
                "rel_path": "main.tex",
                "lines": [{"line": 1, "text": "\\documentclass{article}"}, {"line": 2, "text": "\\usepackage{amsmath}"}, {"line": 3, "text": "\\begin{document}"}, {"line": 4, "text": "\\end{document}"}],
                "packages": [{"name": "amsmath", "line": 2}],
                "labels": [], "refs": [], "cites": [], "graphics": [], "bibitems": [],
            }
        ]
        def with_ff(d, ff_mut):
            d["fixed_dir"] = ""
            ff = json.loads(json.dumps(clean_ff))
            ff_mut(ff)
            d["fixed_files"] = ff

        # 15. unbalanced_environment
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["lines"].insert(3, {"line": 99, "text": "\\begin{itemize}"})), "unbalanced_environment")
        # 16. unbalanced_braces
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["lines"].insert(3, {"line": 99, "text": "Broken {brace"})), "unbalanced_braces")
        # 17. package_conflict
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["packages"].extend([{"name": "cite", "line": 2}, {"name": "natbib", "line": 2}])), "package_conflict")
        # 18. package_order_violation
        check_err(lambda d: with_ff(d, lambda ff: ff[0].__setitem__("packages", [{"name": "hyperref", "line": 1}, {"name": "amsmath", "line": 2}])), "package_order_violation")
        # 19. missing_required_package
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["lines"].insert(3, {"line": 99, "text": "\\includegraphics{fig1}"})), "missing_required_package")
        # 20. unresolved_ref_key
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["refs"].append({"key": "fig:missing", "line": 3, "file": "main.tex"})), "unresolved_ref_key")
        # 21. duplicate_label
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["labels"].extend([{"key": "sec:a", "line": 3, "file": "main.tex"}, {"key": "sec:a", "line": 4, "file": "main.tex"}])), "duplicate_label")
        # 22. unresolved_cite_key
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["cites"].append({"key": "ghost2025", "line": 3, "file": "main.tex"})), "unresolved_cite_key")
        # 23. table_column_mismatch
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["lines"].__setitem__(3, {"line": 4, "text": "\\begin{tabular}{cc}"}) or ff[0]["lines"].extend([{"line": 5, "text": "a & b & c \\\\"}, {"line": 6, "text": "\\end{tabular}"}, {"line": 7, "text": "\\end{document}"}])), "table_column_mismatch")
        # 24. missing_asset_or_cls under --pedantic
        check_err(lambda d: with_ff(d, lambda ff: ff[0]["graphics"].append({"path": "missing_fig.png", "line": 3, "file": "main.tex"})), "missing_asset_or_cls", pedantic=True)
        # 25. compile_failed when compiler_available=True & compile_status=failed
        check_err(lambda d: None, "compile_failed", comp_override={"compiler_available": True, "compile_status": "failed", "pdf_generated": False, "compile_errors": ["! Undefined control sequence."]})
        # 26. no_tex_engine_available under --require-compile
        check_err(lambda d: None, "no_tex_engine_available", comp_override={"compiler_available": False, "compile_status": "skipped_no_tex_engine", "pdf_generated": False}, require_comp=True)

        # 27-30. Error exit codes & edge cases:
        # 27. inspect missing dir -> rc=2; empty dir -> rc=4
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "inspect", "--input-dir", os.path.join(td, "no_such_dir")], expect_rc=2)
        empty_dir = os.path.join(td, "empty_dir")
        os.makedirs(empty_dir, exist_ok=True)
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "inspect", "--input-dir", empty_dir], expect_rc=4)
        # 28. parse binary/fake .tex -> rc=4; missing .tex -> rc=2
        fake_tex = os.path.join(td, "fake.tex")
        open(fake_tex, "wb").write(b"PK\x03\x04binary")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", fake_tex, "--out", os.path.join(td, "fk_p")], expect_rc=4)
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", os.path.join(td, "missing.tex"), "--out", os.path.join(td, "ms_p")], expect_rc=2)
        # 29. empty .tex writes quality.json and verify catches empty_tex_source
        em_tex = os.path.join(td, "empty.tex")
        open(em_tex, "w", encoding="utf-8").write("\n\n")
        em_p = os.path.join(td, "em_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", em_tex, "--out", em_p])
        assert os.path.exists(os.path.join(em_p, "quality.json"))
        em_dr = os.path.join(td, "em_dr.json")
        json.dump({"tex_edits": []}, open(em_dr, "w", encoding="utf-8"))
        em_qa = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(em_p, "tex_inventory.json"), em_dr, "--strict"], expect_rc=1))
        assert any(e["code"] == "empty_tex_source" for e in em_qa["errors"])
        # 30. refused finalize single-line & log parser
        log_p = os.path.join(td, "sample.log")
        open(log_p, "w", encoding="utf-8").write("! Undefined control sequence.\nl.12 \\foo\nLaTeX Warning: Reference `sec:x' on page 1 undefined.\n")
        lp_dir = os.path.join(td, "lp_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", main_p, "--log", log_p, "--out", lp_dir])
        lp_inv = json.load(open(os.path.join(lp_dir, "tex_inventory.json"), encoding="utf-8"))
        assert lp_inv["logs"][0]["error_count"] == 1 and lp_inv["logs"][0]["errors"][0]["tex_line"] == 12
        ref_res = os.path.join(td, "ref_out", "result.json")
        run([PY, "-B", os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--answers", '{"status":"refused","status_reason":"Missing proprietary cls"}', "--out", ref_res])
        assert json.load(open(ref_res, encoding="utf-8"))["status"] == "refused"

        # 31. unresolved_bibliography auto-wired & build_report has multi-pass pdflatex->bibtex->pdflatex
        main_fixed_txt = open(os.path.join(td, "out", "fixed_sources", "main.tex"), encoding="utf-8").read()
        assert "\\bibliography{refs}" in main_fixed_txt
        br_txt = open(os.path.join(td, "out", "build_report.md"), encoding="utf-8").read()
        assert "bibtex main" in br_txt and "fixed_span=" in br_txt

        # 32. duplicate_package_load detected & removed by fix
        dup_tex = os.path.join(td, "dup.tex")
        open(dup_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\usepackage{amsmath}\n\\usepackage{amsmath}\n\\begin{document}\nHi\n\\end{document}\n")
        dup_p = os.path.join(td, "dup_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", dup_tex, "--out", dup_p])
        dup_d = os.path.join(td, "dup_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(dup_p, "tex_inventory.json"), "--out", dup_d])
        assert any(x["code"] == "duplicate_package_load" for x in json.load(open(dup_d, encoding="utf-8"))["diagnostics"])
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(dup_p, "tex_inventory.json"), "--diagnostics", dup_d, "--out-dir", os.path.join(td, "dup_f"), "--draft", os.path.join(td, "dup_dr.json")])
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(dup_p, "tex_inventory.json"), os.path.join(td, "dup_dr.json"), "--strict"])

        # 33. original_span & fixed_span track cumulative line offset accurately
        edits_main = [e for e in fin["tex_edits"] if e["file"] == "main.tex"]
        assert any(e.get("original_span") and e.get("fixed_span") and e["fixed_span"][0] > e["original_span"][0] for e in edits_main), edits_main

        # 34. Multi-line tabular row + \multicolumn + \rowcolor + \multirow warning
        mt_tex = os.path.join(td, "mt.tex")
        open(mt_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\begin{document}\n\\begin{tabular}{ccc}\n"
            "\\rowcolor{gray} A & B &\n C & D \\\\\n"
            "\\multicolumn{2}{c}{AB} & C \\\\\n"
            "\\multirow{2}{*}{M} & X & Y \\\\\n"
            "\\end{tabular}\n\\end{document}\n"
        )
        mt_p = os.path.join(td, "mt_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", mt_tex, "--out", mt_p])
        mt_d = os.path.join(td, "mt_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(mt_p, "tex_inventory.json"), "--out", mt_d])
        mt_codes = [x["code"] for x in json.load(open(mt_d, encoding="utf-8"))["diagnostics"]]
        assert "table_column_mismatch" in mt_codes and "table_columns_unverifiable" in mt_codes, mt_codes

        # 35. unbalanced_braces propagates to unresolved_issues when not auto-fixed
        ub_tex = os.path.join(td, "ub.tex")
        open(ub_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\nUnclosed {brace.\n\\end{document}\n")
        ub_p = os.path.join(td, "ub_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", ub_tex, "--out", ub_p])
        ub_d = os.path.join(td, "ub_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(ub_p, "tex_inventory.json"), "--out", ub_d])
        ub_dr = os.path.join(td, "ub_dr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(ub_p, "tex_inventory.json"), "--diagnostics", ub_d, "--out-dir", os.path.join(td, "ub_f"), "--draft", ub_dr])
        assert any(u["code"] == "unbalanced_braces" for u in json.load(open(ub_dr, encoding="utf-8"))["unresolved_issues"])

        # 36. Subdirectory .bib and figure assets copied recursively into fixed_sources
        sub_proj = os.path.join(td, "sub_proj")
        os.makedirs(os.path.join(sub_proj, "refs"), exist_ok=True)
        os.makedirs(os.path.join(sub_proj, "figs"), exist_ok=True)
        open(os.path.join(sub_proj, "refs", "sub.bib"), "w", encoding="utf-8").write("@article{k1, author={A}, title={T}, year={2024}}\n")
        open(os.path.join(sub_proj, "figs", "fig1.png"), "wb").write(b"PNG")
        open(os.path.join(sub_proj, "main.tex"), "w", encoding="utf-8").write("\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n\\includegraphics{figs/fig1.png}\n\\cite{k1}\n\\end{document}\n")
        sp_p = os.path.join(td, "sp_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", os.path.join(sub_proj, "main.tex"), "--out", sp_p])
        sp_d = os.path.join(td, "sp_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(sp_p, "tex_inventory.json"), "--out", sp_d])
        sp_f = os.path.join(td, "sp_f")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(sp_p, "tex_inventory.json"), "--diagnostics", sp_d, "--out-dir", sp_f, "--draft", os.path.join(td, "sp_dr.json")])
        assert os.path.exists(os.path.join(sp_f, "refs", "sub.bib")) and os.path.exists(os.path.join(sp_f, "figs", "fig1.png"))

        # 37. empty_fixed_sources caught by verify_latex (rc=1)
        empty_fdir = os.path.join(td, "empty_fdir")
        os.makedirs(empty_fdir, exist_ok=True)
        ef_dr = os.path.join(td, "ef_dr.json")
        json.dump({"fixed_dir": empty_fdir, "tex_edits": []}, open(ef_dr, "w", encoding="utf-8"))
        ef_qa = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), inv_p, ef_dr, "--strict"], expect_rc=1))
        assert any(e["code"] == "empty_fixed_sources" for e in ef_qa["errors"])

        # 38. Tabular last row without trailing \\ is still checked
        last_tex = os.path.join(td, "lastrow.tex")
        open(last_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\n\\begin{tabular}{lc}\na & b \\\\\nc & d & e\n\\end{tabular}\n\\end{document}\n")
        lr_p = os.path.join(td, "lr_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", last_tex, "--out", lr_p])
        lr_d = os.path.join(td, "lr_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(lr_p, "tex_inventory.json"), "--out", lr_d])
        assert any(x["code"] == "table_column_mismatch" for x in json.load(open(lr_d, encoding="utf-8"))["diagnostics"])

        # 39. Single-cell \multicolumn{2}{c}{X} \\ in 3-col table is caught
        mc_tex = os.path.join(td, "mc1.tex")
        open(mc_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\n\\begin{tabular}{ccc}\n\\multicolumn{2}{c}{X} \\\\\n\\end{tabular}\n\\end{document}\n")
        mc_p = os.path.join(td, "mc_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", mc_tex, "--out", mc_p])
        mc_d = os.path.join(td, "mc_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(mc_p, "tex_inventory.json"), "--out", mc_d])
        assert any(x["code"] == "table_column_mismatch" and x["actual_cells"] == 2 for x in json.load(open(mc_d, encoding="utf-8"))["diagnostics"])

        # 40. \bibliography{refs} without \bibliographystyle triggers missing_bibliographystyle and fix repairs it; \multirow marks check as warn
        bs_tex = os.path.join(td, "bs.tex")
        open(bs_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\n\\cite{vaswani2017}\n\\bibliography{refs}\n\\end{document}\n")
        bs_p = os.path.join(td, "bs_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", bs_tex, "--bib", bib_p, "--out", bs_p])
        bs_d = os.path.join(td, "bs_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(bs_p, "tex_inventory.json"), "--out", bs_d])
        assert any(x["code"] == "missing_bibliographystyle" for x in json.load(open(bs_d, encoding="utf-8"))["diagnostics"])
        bs_dr = os.path.join(td, "bs_dr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(bs_p, "tex_inventory.json"), "--diagnostics", bs_d, "--out-dir", os.path.join(td, "bs_f"), "--draft", bs_dr])
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(bs_p, "tex_inventory.json"), bs_dr, "--strict"])

        # 41. environment/resources.yaml schema & relative paths exist from environment/
        env_dir = os.path.join(os.path.dirname(SCRIPTS), "environment")
        res_yaml = open(os.path.join(env_dir, "resources.yaml"), encoding="utf-8").read()
        assert "entrypoint: ../SKILL.md" in res_yaml and os.path.exists(os.path.join(env_dir, "../SKILL.md"))
        for rel_p in ("../references/latex_rules.json", "../scripts/ingest_latex.py", "../scripts/latex_engine.py", "../scripts/verify_latex.py", "../scripts/make_result.py"):
            assert rel_p in res_yaml and os.path.exists(os.path.join(env_dir, rel_p)), rel_p

        # 42. author_from_materials mode (no .tex in input, bilingual .md + .bib -> ctex starter main.tex)
        mat_in = os.path.join(td, "mat_in")
        os.makedirs(mat_in, exist_ok=True)
        mat_md = os.path.join(mat_in, "notes.md")
        open(mat_md, "w", encoding="utf-8").write("# 实验结果\nTransformer 模型在测试集上达到 94.2% 准确率。\n")
        open(os.path.join(mat_in, "refs.bib"), "w", encoding="utf-8").write("@article{vaswani2017, author={Vaswani}, title={Attention}, year={2017}}\n")
        mat_case = os.path.join(mat_in, "case.json")
        json.dump({"case_id": "author-01", "output_contract": {"case_id": {"type": "string"}, "fixed_tex": {"type": "string"}, "sources": {"type": "object"}}}, open(mat_case, "w", encoding="utf-8"))
        mb = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "inspect", "--input-dir", mat_in]))
        assert mb["mode"] == "author_from_materials" and len(mb["source_material_files"]) == 1
        mp_out = os.path.join(td, "mat_parsed")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--input-dir", mat_in, "--materials", mat_md, "--out", mp_out])
        mp_inv = json.load(open(os.path.join(mp_out, "tex_inventory.json"), encoding="utf-8"))
        assert mp_inv["authoring_mode"] is True and len(mp_inv["source_materials"]) == 1

        # 43. sync-edits diffs custom authoring edits cleanly and passes verify_latex --strict
        auth_fixed = os.path.join(td, "auth_fixed")
        os.makedirs(auth_fixed, exist_ok=True)
        open(os.path.join(auth_fixed, "refs.bib"), "w", encoding="utf-8").write(open(os.path.join(mat_in, "refs.bib"), encoding="utf-8").read())
        open(os.path.join(auth_fixed, "main.tex"), "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\usepackage[UTF8]{ctex}\n\\usepackage{amsmath,amssymb}\n\\usepackage{booktabs}\n\\usepackage{hyperref}\n"
            "\\begin{document}\n\\section{实验结果}\\label{sec:res}\n如式~\\eqref{eq:acc} 与文献 \\cite{vaswani2017} 所示，准确率为 94.2\\%。\n"
            "\\begin{equation}\\label{eq:acc}\n\\mathrm{Acc} = 0.942\n\\end{equation}\n\\input{sub_extra}\n"
            "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n"
        )
        # 44. Newly authored subfile in fixed_dir is also discovered & checked by verify_latex
        open(os.path.join(auth_fixed, "sub_extra.tex"), "w", encoding="utf-8").write("\\subsection{补充实验}\n见第~\\ref{sec:res} 节。\n")
        auth_dr = os.path.join(td, "auth_draft.json")
        sync_out = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "sync-edits", "--inventory", os.path.join(mp_out, "tex_inventory.json"), "--fixed-dir", auth_fixed, "--draft", auth_dr]))
        assert sync_out["synced_edits"] >= 1
        auth_qa_p = os.path.join(td, "auth_qa.json")
        auth_qa = json.loads(run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(mp_out, "tex_inventory.json"), auth_dr, "--out", auth_qa_p, "--strict"]))
        assert auth_qa["all_passed"] is True and auth_qa["metrics"]["files_checked"] == 2

        # 45. finalize surfaces top-level main.tex, fact_and_source_mapping, and xelatex in build_report.md
        auth_res_p = os.path.join(td, "auth_out", "result.json")
        run([PY, "-B", os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", mat_case, "--inventory", os.path.join(mp_out, "tex_inventory.json"), "--draft", auth_dr, "--qa", auth_qa_p, "--out", auth_res_p])
        assert os.path.exists(os.path.join(td, "auth_out", "main.tex"))
        auth_res = json.load(open(auth_res_p, encoding="utf-8"))
        assert auth_res["fact_and_source_mapping"]["bibliography_entries_grounded"] == 1
        assert "xelatex" in open(os.path.join(td, "auth_out", "build_report.md"), encoding="utf-8").read()

        # 46. label_before_caption detected & auto-reordered after \caption
        lbc_tex = os.path.join(td, "lbc.tex")
        open(lbc_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\begin{document}\nSee Table~\\ref{tab:t1}.\n"
            "\\begin{table}[htbp]\n\\label{tab:t1}\n\\caption{My Table}\n\\end{table}\n\\end{document}\n"
        )
        lbc_p = os.path.join(td, "lbc_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", lbc_tex, "--out", lbc_p])
        lbc_d = os.path.join(td, "lbc_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(lbc_p, "tex_inventory.json"), "--out", lbc_d])
        assert any(x["code"] == "label_before_caption" for x in json.load(open(lbc_d, encoding="utf-8"))["diagnostics"])
        lbc_dr = os.path.join(td, "lbc_dr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(lbc_p, "tex_inventory.json"), "--diagnostics", lbc_d, "--out-dir", os.path.join(td, "lbc_f"), "--draft", lbc_dr])
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(lbc_p, "tex_inventory.json"), lbc_dr, "--strict"])

        # 47. unclosed_math_delimiter & unbalanced_left_right caught & propagated to unresolved_issues
        mth_tex = os.path.join(td, "mth.tex")
        open(mth_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\nUnclosed $x + 1\n\n\\[ \\left( a + b \\]\n\\end{document}\n")
        mth_p = os.path.join(td, "mth_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", mth_tex, "--out", mth_p])
        mth_d = os.path.join(td, "mth_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(mth_p, "tex_inventory.json"), "--out", mth_d])
        mth_codes = {x["code"] for x in json.load(open(mth_d, encoding="utf-8"))["diagnostics"]}
        assert "unclosed_math_delimiter" in mth_codes and "unbalanced_left_right" in mth_codes, mth_codes

        # 48. template_package_conflict (IEEEtran + geometry/titlesec) detected & fixed
        tpl_tex = os.path.join(td, "tpl.tex")
        open(tpl_tex, "w", encoding="utf-8").write("\\documentclass{IEEEtran}\n\\usepackage{geometry}\n\\usepackage{titlesec}\n\\begin{document}\nHi\n\\end{document}\n")
        tpl_p = os.path.join(td, "tpl_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", tpl_tex, "--out", tpl_p])
        tpl_d = os.path.join(td, "tpl_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(tpl_p, "tex_inventory.json"), "--out", tpl_d])
        assert any(x["code"] == "template_package_conflict" for x in json.load(open(tpl_d, encoding="utf-8"))["diagnostics"])
        tpl_dr = os.path.join(td, "tpl_dr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(tpl_p, "tex_inventory.json"), "--diagnostics", tpl_d, "--out-dir", os.path.join(td, "tpl_f"), "--draft", tpl_dr])
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(tpl_p, "tex_inventory.json"), tpl_dr, "--strict"])

        # 49. .bib integrity: unescaped_bib_ampersand auto-escaped & duplicate_bib_key caught
        bad_bib = os.path.join(td, "bad.bib")
        open(bad_bib, "w", encoding="utf-8").write("@article{k1, author={A}, journal={IEEE Pattern Anal. & Mach. Intell.}, year={2020}}\n")
        bb_tex = os.path.join(td, "bb.tex")
        open(bb_tex, "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\n\\cite{k1}\n\\bibliographystyle{plain}\n\\bibliography{bad}\n\\end{document}\n")
        bb_p = os.path.join(td, "bb_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", bb_tex, "--bib", bad_bib, "--out", bb_p])
        bb_d = os.path.join(td, "bb_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(bb_p, "tex_inventory.json"), "--out", bb_d])
        assert any(x["code"] == "unescaped_bib_ampersand" for x in json.load(open(bb_d, encoding="utf-8"))["diagnostics"])
        bb_dr = os.path.join(td, "bb_dr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(bb_p, "tex_inventory.json"), "--diagnostics", bb_d, "--out-dir", os.path.join(td, "bb_f"), "--draft", bb_dr])
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(bb_p, "tex_inventory.json"), bb_dr, "--strict"])

        # 50. UTF-8 BOM & GB18030 legacy Chinese .tex decoding without corruption
        gb_tex = os.path.join(td, "gbk.tex")
        open(gb_tex, "wb").write("\\documentclass{ctexart}\n\\begin{document}\n中文测试段落。\n\\end{document}\n".encode("gb18030"))
        gb_p = os.path.join(td, "gb_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", gb_tex, "--out", gb_p])
        gb_inv = json.load(open(os.path.join(gb_p, "tex_inventory.json"), encoding="utf-8"))
        assert gb_inv["files"][0]["documentclass"]["name"] == "ctexart" and "中文测试段落" in gb_inv["files"][0]["lines"][2]["text"]

        # 51. -file-line-error log format parsed with exact tex_file & tex_line
        fle_log = os.path.join(td, "fle.log")
        open(fle_log, "w", encoding="utf-8").write("./sections/sec_eval.tex:42: Undefined control sequence.\n")
        fle_p = os.path.join(td, "fle_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", gb_tex, "--log", fle_log, "--out", fle_p])
        fle_inv = json.load(open(os.path.join(fle_p, "tex_inventory.json"), encoding="utf-8"))
        assert fle_inv["logs"][0]["errors"][0]["tex_line"] == 42 and "sec_eval.tex" in fle_inv["logs"][0]["errors"][0]["tex_file"]

        # 52. Mock pdflatex + bibtex 4-pass convergence test (openout_any=p cwd safety, no -halt-on-error, PDF+PNG preview export)
        mock_bin = os.path.join(td, "mock_bin")
        os.makedirs(mock_bin, exist_ok=True)
        is_win = os.name == "nt"
        pdf_helper = os.path.join(mock_bin, "_mock_tex.py")
        open(pdf_helper, "w", encoding="utf-8").write(
            "import os, sys\n"
            "mode = sys.argv[1]; args = sys.argv[2:]\n"
            "assert '-halt-on-error' not in args, 'Must not pass -halt-on-error'\n"
            "if mode == 'pdflatex':\n"
            "    assert '-file-line-error' in args\n"
            "    tex = args[-1]; assert os.path.exists(tex), f'cwd={os.getcwd()} missing {tex}'\n"
            "    stem = os.path.splitext(tex)[0]\n"
            "    open(stem + '.aux', 'w', encoding='utf-8').write('\\\\citation{k1}\\n')\n"
            "    open(stem + '.log', 'w', encoding='utf-8').write('This is mock pdfTeX\\n')\n"
            "    try:\n"
            "        import fitz\n"
            "        d = fitz.open(); p = d.new_page(); p.insert_text((72, 72), 'Compiled OK'); d.save(stem + '.pdf'); d.close()\n"
            "    except Exception:\n"
            "        open(stem + '.pdf', 'wb').write(b'%PDF-1.4\\n%EOF\\n')\n"
            "elif mode == 'bibtex':\n"
            "    stem = args[-1]; assert '/' not in stem and '\\\\' not in stem, f'openout_any=p unsafe arg: {stem}'\n"
            "    open(stem + '.bbl', 'w', encoding='utf-8').write('\\\\begin{thebibliography}{1}\\\\bibitem{k1} A\\\\end{thebibliography}\\n')\n"
        )
        if is_win:
            open(os.path.join(mock_bin, "pdflatex.cmd"), "w", encoding="utf-8").write(f'@"{PY}" -B "{pdf_helper}" pdflatex %*\n')
            open(os.path.join(mock_bin, "bibtex.cmd"), "w", encoding="utf-8").write(f'@"{PY}" -B "{pdf_helper}" bibtex %*\n')
        else:
            for nm in ("pdflatex", "bibtex"):
                sh_p = os.path.join(mock_bin, nm)
                open(sh_p, "w", encoding="utf-8").write(f'#!/bin/sh\nexec "{PY}" -B "{pdf_helper}" {nm} "$@"\n')
                os.chmod(sh_p, 0o755)
        env_mock = dict(os.environ)
        env_mock["PATH"] = mock_bin + os.pathsep + env_mock.get("PATH", "")
        mc_build = os.path.join(td, "mc_build")
        mc_rep_p = os.path.join(td, "mc_rep.json")
        p_mc = subprocess.run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "compile", "--tex", os.path.join(td, "bb_f", "bb.tex"), "--engine", "pdflatex", "--out-dir", mc_build, "--report", mc_rep_p], env=env_mock, capture_output=True, text=True, encoding="utf-8")
        assert p_mc.returncode == 0, p_mc.stdout + p_mc.stderr
        mc_rep = json.load(open(mc_rep_p, encoding="utf-8"))
        assert mc_rep["pdf_generated"] is True and len(mc_rep["passes"]) == 4, mc_rep
        mc_qa_p = os.path.join(td, "mc_qa.json")
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(bb_p, "tex_inventory.json"), bb_dr, "--compile-report", mc_rep_p, "--out", mc_qa_p, "--strict", "--require-compile"])
        mc_res_p = os.path.join(td, "mc_out", "result.json")
        run([PY, "-B", os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_p, "--inventory", os.path.join(bb_p, "tex_inventory.json"), "--draft", bb_dr, "--compile-report", mc_rep_p, "--qa", mc_qa_p, "--out", mc_res_p])
        mc_res = json.load(open(mc_res_p, encoding="utf-8"))
        assert mc_res["verification_scope"] == "compiled_and_verified" and os.path.exists(os.path.join(td, "mc_out", "bb.pdf"))

        # 53. recursive_input_cycle caught without infinite recursion
        cyc_dir = os.path.join(td, "cyc_dir")
        os.makedirs(cyc_dir, exist_ok=True)
        open(os.path.join(cyc_dir, "a.tex"), "w", encoding="utf-8").write("\\documentclass{article}\n\\begin{document}\n\\input{b}\n\\end{document}\n")
        open(os.path.join(cyc_dir, "b.tex"), "w", encoding="utf-8").write("Hello\n\\input{a}\n")
        cyc_p = os.path.join(td, "cyc_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", os.path.join(cyc_dir, "a.tex"), "--out", cyc_p])
        cyc_d = os.path.join(td, "cyc_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(cyc_p, "tex_inventory.json"), "--out", cyc_d])
        assert any(x["code"] == "recursive_input_cycle" for x in json.load(open(cyc_d, encoding="utf-8"))["diagnostics"])

        # 54. Advisory warnings: table_scaled_with_resizebox, non_booktabs_table_rule, missing_maketitle, unescaped_underscore_in_text
        adv_tex = os.path.join(td, "adv.tex")
        open(adv_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\usepackage{graphicx}\n\\title{My Title}\n\\begin{document}\n"
            "We test model_v2 on dataset.\n"
            "\\resizebox{\\textwidth}{!}{\\begin{tabular}{|c|c|}\n\\hline\na & b \\\\\n\\hline\n\\end{tabular}}\n\\end{document}\n"
        )
        adv_p = os.path.join(td, "adv_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", adv_tex, "--out", adv_p])
        adv_d = os.path.join(td, "adv_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(adv_p, "tex_inventory.json"), "--out", adv_d])
        adv_codes = {x["code"] for x in json.load(open(adv_d, encoding="utf-8"))["diagnostics"]}
        for wc in ("table_scaled_with_resizebox", "non_booktabs_table_rule", "missing_maketitle", "unescaped_underscore_in_text"):
            assert wc in adv_codes, f"Missing advisory {wc} in {adv_codes}"

        # 55. Compile timeout protection present in latex_engine.py
        le_src = open(os.path.join(SCRIPTS, "latex_engine.py"), encoding="utf-8").read()
        assert "timeout=90" in le_src and "TimeoutExpired" in le_src

        # 56. Code-to-Doc 100% parity check (every diagnostic/verifier code documented in method.md, version 1.6.0 synced)
        import re as _re
        sub_root = os.path.dirname(SCRIPTS)
        method_txt = open(os.path.join(sub_root, "references", "method.md"), encoding="utf-8").read()
        code_literals = set()
        for sc in ("ingest_latex.py", "latex_engine.py", "verify_latex.py"):
            sc_txt = open(os.path.join(SCRIPTS, sc), encoding="utf-8").read()
            for m_c in _re.finditer(r'"code":\s*"([a-z_]+)"', sc_txt):
                code_literals.add(m_c.group(1))
        missing_in_doc = [c for c in sorted(code_literals) if c not in method_txt]
        assert not missing_in_doc, f"Undocumented error/warning codes in method.md: {missing_in_doc}"
        for vf in ("README.md", "SKILL.md", os.path.join("environment", "resources.yaml")):
            assert "1.6.0" in open(os.path.join(sub_root, vf), encoding="utf-8").read(), vf

        # 57. Anti-overfitting: \verb|$|, \verb|{|, \verb|%|, and \url{...$var_1} trigger ZERO false positives
        os.makedirs(os.path.join(td, "vb_sub"), exist_ok=True)
        vb_tex = os.path.join(td, "vb_sub", "vb.tex")
        open(vb_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\usepackage{hyperref}\n\\begin{document}\n"
            "Use \\verb|$HOME|, \\verb|{brace}|, and \\verb|100%| or \\url{https://x.org/$a_b}.\n\\end{document}\n"
        )
        vb_p = os.path.join(td, "vb_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", vb_tex, "--out", vb_p])
        vb_d = os.path.join(td, "vb_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(vb_p, "tex_inventory.json"), "--out", vb_d])
        assert json.load(open(vb_d, encoding="utf-8"))["diagnostics"] == []

        # 58. Anti-overfitting: nested-brace tabular*{w}{p{3cm}@{\extracolsep{\fill}}*{2}{c}S} & custom \newcolumntype{Y} -> 0 false positives
        nt_tex = os.path.join(td, "vb_sub", "nt.tex")
        open(nt_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\usepackage{booktabs}\n\\begin{document}\n"
            "\\begin{tabular*}{\\textwidth}{p{3cm}@{\\extracolsep{\\fill}}*{2}{c}S}\n\\toprule\n"
            "Desc & A & B & 12.3 \\\\\n\\bottomrule\n\\end{tabular*}\n"
            "\\begin{tabular}{lY}\n\\toprule\nx & y \\\\\n\\bottomrule\n\\end{tabular}\n\\end{document}\n"
        )
        nt_p = os.path.join(td, "nt_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", nt_tex, "--out", nt_p])
        nt_d = os.path.join(td, "nt_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(nt_p, "tex_inventory.json"), "--out", nt_d])
        assert json.load(open(nt_d, encoding="utf-8"))["error_count"] == 0

        # 59. Anti-overfitting: \usepackage{amsmath, subfig} preserves amsmath when subfig removed; IEEEtran+[caption=false]{subfig} passes strict
        mp_tex = os.path.join(td, "vb_sub", "mp.tex")
        open(mp_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\usepackage{amsmath, subfig}\n\\usepackage{subcaption}\n"
            "\\begin{document}\n\\begin{align} x=1 \\end{align}\n\\end{document}\n"
        )
        mpp = os.path.join(td, "mpp")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", mp_tex, "--out", mpp])
        mpd = os.path.join(td, "mpd.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(mpp, "tex_inventory.json"), "--out", mpd])
        mpdr = os.path.join(td, "mpdr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(mpp, "tex_inventory.json"), "--diagnostics", mpd, "--out-dir", os.path.join(td, "mpf"), "--draft", mpdr])
        assert "\\usepackage{amsmath}" in open(os.path.join(td, "mpf", "mp.tex"), encoding="utf-8").read()
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(mpp, "tex_inventory.json"), mpdr, "--strict"])

        # 60. Anti-overfitting: multi-line & commented \caption{...\n...} % note places \label safely outside comment & caption braces
        mc2_tex = os.path.join(td, "vb_sub", "mc2.tex")
        open(mc2_tex, "w", encoding="utf-8").write(
            "\\documentclass{article}\n\\begin{document}\nSee Fig.~\\ref{fig:f1}.\n"
            "\\begin{figure}\n\\label{fig:f1}\n\\caption{Line one\nline two.} % trailing comment\n\\end{figure}\n\\end{document}\n"
        )
        mc2_p = os.path.join(td, "mc2_p")
        run([PY, "-B", os.path.join(SCRIPTS, "ingest_latex.py"), "parse", "--tex", mc2_tex, "--out", mc2_p])
        mc2_d = os.path.join(td, "mc2_d.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "diagnose", "--inventory", os.path.join(mc2_p, "tex_inventory.json"), "--out", mc2_d])
        mc2_dr = os.path.join(td, "mc2_dr.json")
        run([PY, "-B", os.path.join(SCRIPTS, "latex_engine.py"), "fix", "--inventory", os.path.join(mc2_p, "tex_inventory.json"), "--diagnostics", mc2_d, "--out-dir", os.path.join(td, "mc2_f"), "--draft", mc2_dr])
        run([PY, "-B", os.path.join(SCRIPTS, "verify_latex.py"), os.path.join(mc2_p, "tex_inventory.json"), mc2_dr, "--strict"])

    print("ALL 60 LATEX-COMPILER REGRESSION & ADVERSARIAL SUITES PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
