---
name: weekly-skill
description: Deterministic LaTeX writing, multi-file project ingestion, root-cause error diagnosis & minimal repair, preamble/package conflict & duplicate load resolution, bibliography wiring, multi-line table/math/cross-ref validation, line-offset traceability, environment-aware multi-pass compilation, and 7-dimension verification skill. Use whenever a task involves writing, fixing, refactoring, validating, or compiling LaTeX manuscripts.
---

# 写作13｜LaTeX 写作与编译（`1.2.0`）：结构诊断、最小修复与可复现构建

本 Skill 将科研 LaTeX 工程（主 `.tex`、`\\input{}` 子文件、`.bib`、`.cls`/`.sty` 与 `.log` 编译日志）转化为**结构平衡、宏包无冲突/无重复、跨物理多行表格列数与交叉引用一致、参考文献完整接入、修改跨度逐行可追溯、可复现多轮编译**的完整交付集（`result.json`、`fixed_sources/` 与 `build_report.md`）。

## 定位 `SKILL_DIR`
执行任何命令前，按顺序定位脚本目录：
```bash
if [ -d "/skills/weekly-skill/scripts" ]; then SKILL_DIR="/skills/weekly-skill";
elif [ -d "./submission/scripts" ]; then SKILL_DIR="./submission";
else SKILL_DIR="$(pwd)"; fi
```

## 6 步确定性工作流

1. **工程扫描（`ingest_latex.py inspect`）**
   ```bash
   python3 "$SKILL_DIR/scripts/ingest_latex.py" inspect --input-dir /input --out /app/work/case_brief.json
   ```
   - 缺目录返回 `rc=2`，空目录返回 `rc=4`，权限不足返回 `rc=5`。自动识别主 `.tex`（含 `\documentclass`）、子文件、`.bib`、`.cls`/`.sty` 与 `case.json` 契约键。
2. **诚实初始化（`make_result.py init`）**
   ```bash
   python3 "$SKILL_DIR/scripts/make_result.py" init --case /input/case.json --out /app/output/result.json
   ```
3. **行级基线解析（`ingest_latex.py parse`）**
   ```bash
   python3 "$SKILL_DIR/scripts/ingest_latex.py" parse --tex "$MAIN_TEX" --out /app/work/parsed
   ```
   - 递归解析 `\input`/`\include` 与子目录 `.bib`，保留每个文件的精确行号原文基线 `tex_inventory.json`。二进制或不支持格式返回 `rc=4`。
4. **根因诊断、最小修复与环境感知编译（`latex_engine.py`）**
   ```bash
   python3 "$SKILL_DIR/scripts/latex_engine.py" diagnose --inventory /app/work/parsed/tex_inventory.json --out /app/work/diagnostics.json
   python3 "$SKILL_DIR/scripts/latex_engine.py" fix --inventory /app/work/parsed/tex_inventory.json --diagnostics /app/work/diagnostics.json --out-dir /app/work/fixed --draft /app/work/latex_draft.json
   python3 "$SKILL_DIR/scripts/latex_engine.py" compile --tex /app/work/fixed/main.tex --engine auto --out-dir /app/work/build --report /app/work/compile_report.json
   ```
   - `fix` 为每条 `tex_edits[]` 写入 `original_span`、`fixed_span` 与 `lines_added` 累计行偏移，自动接入 `unresolved_bibliography` 与 `missing_bibliographystyle`，去重 `duplicate_package_load`，并递归导出子目录 `.bib`/图档资源。
   - 若环境中存在 `pdflatex`/`xelatex`/`lualatex`，自动执行多轮编译（含 `bibtex`）并记录页数与日志；若无 TeX 二进制，诚实写入 `compiler_available: false` 与 `verification_scope: "static_ast_only"`，**绝不伪造编译成功**。
5. **7 维确定性门禁（`verify_latex.py`）**
   ```bash
   python3 "$SKILL_DIR/scripts/verify_latex.py" /app/work/parsed/tex_inventory.json /app/work/latex_draft.json --compile-report /app/work/compile_report.json --out /app/work/qa_report.json --strict
   ```
   - 校验原稿行级一致（拦截 `original_mismatch`、`empty_fixed_sources`）、环境/括号平衡、宏包冲突/顺序/`duplicate_package_load`、`\ref`/`\cite`/`unresolved_bibliography`/`missing_bibliographystyle`、跨行 `tabular` 列数（`\multirow` 标 `table_columns_unverifiable`）、零占位符与编译结果。
6. **终态打包与契约校验（`make_result.py finalize / validate`）**
   ```bash
   python3 "$SKILL_DIR/scripts/make_result.py" finalize --case /input/case.json --inventory /app/work/parsed/tex_inventory.json --diagnostics /app/work/diagnostics.json --draft /app/work/latex_draft.json --compile-report /app/work/compile_report.json --qa /app/work/qa_report.json --out /app/output/result.json
   python3 "$SKILL_DIR/scripts/make_result.py" validate --case /input/case.json --result /app/output/result.json
   ```
   - `build_report.md` 同步输出多轮收敛命令（`pdflatex → bibtex → pdflatex ×2`）与 `original_span → fixed_span` 偏移索引。

## 红线约束
- **禁止篡改 `original`**：`tex_edits[].original` 必须与 `tex_inventory.json` 逐行一致，不得交付空 `fixed_sources/`（触发 `empty_fixed_sources`）。
- **禁止隐瞒未校验项**：`table_columns_unverifiable`（如含 `\multirow`）为告警且须在 `unresolved_issues` 中声明，不得当作已校验。
- **禁止编造缺失资源**：缺失 `.cls`、图档或 `.bib` 条目一律写入 `unresolved_issues[]`；无 TeX 编译器时必须标注 `compilation_verified: false`。
- **禁止输出占位符**：严禁出现 `TODO`/`TBD`/`FIXME`/`XXX`/`PLACEHOLDER`。
