# 最小调用示例（Minimal Example）

> **说明**：本示例演示 6 步标准调用流程与预期结构，非平台正式案例数据。

## 输入目录
- `case.json`：`{"case_id": "latex-demo-01", "output_contract": {"case_id": {"type": "string"}, "fixed_tex": {"type": "string"}, "tex_edits": {"type": "array"}, "diagnostics": {"type": "array"}, "notes": {"type": "string"}}}`
- `main.tex`：包含 `hyperref` 置于 `amsmath` 之前、缺少 `\usepackage{booktabs}`、`\begin{align}` 误写为 `\end{equation}`、`tabular{lc}` 某行有 3 列等典型错误。

## 调用命令
```bash
python3 scripts/ingest_latex.py inspect --input-dir ./demo --out ./work/case_brief.json
python3 scripts/make_result.py init --case ./demo/case.json --out ./out/result.json
python3 scripts/ingest_latex.py parse --tex ./demo/main.tex --out ./work/parsed
python3 scripts/latex_engine.py diagnose --inventory ./work/parsed/tex_inventory.json --out ./work/diagnostics.json
python3 scripts/latex_engine.py fix --inventory ./work/parsed/tex_inventory.json --diagnostics ./work/diagnostics.json --out-dir ./work/fixed --draft ./work/latex_draft.json
python3 scripts/latex_engine.py compile --tex ./work/fixed/main.tex --engine auto --out-dir ./work/build --report ./work/compile_report.json
python3 scripts/verify_latex.py ./work/parsed/tex_inventory.json ./work/latex_draft.json --compile-report ./work/compile_report.json --out ./work/qa_report.json --strict
python3 scripts/make_result.py finalize --case ./demo/case.json --inventory ./work/parsed/tex_inventory.json --diagnostics ./work/diagnostics.json --draft ./work/latex_draft.json --compile-report ./work/compile_report.json --qa ./work/qa_report.json --out ./out/result.json
python3 scripts/make_result.py validate --case ./demo/case.json --result ./out/result.json
```
