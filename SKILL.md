---
name: weekly-skill
description: Deterministic LaTeX writing, template migration, multi-file project ingestion, root-cause error diagnosis & minimal repair, preamble/package conflict & duplicate load resolution, bibliography wiring, multi-line table/math/cross-ref validation, line-offset diff syncing, CJK/multi-pass compilation with PDF/PNG previews, and 7-dimension verification skill. Use whenever a task involves writing, migrating, fixing, refactoring, validating, or compiling LaTeX manuscripts.
---

# 写作13｜LaTeX 写作与编译（`1.6.0`）：结构诊断、模板迁入、最小修复与可复现构建

本 Skill 面向科研 LaTeX 工程修复、模板适配与从科研材料（Markdown / `.txt` / `.json` / `.csv` / PDF）起草编译任务，围绕四大交付准则构建确定性闭环：
1. **编译得通（`latex_engine.py diagnose / compile`）**：不卡在 `.log` 第一条级联报错，按导言区→环境→公式→跨行表格→交叉引用→文献库全量定位根因；自动识别中英双语（`xelatex`）与 `bibtex`/`biber` 执行多轮收敛并渲染 PDF/PNG 页面预览；无 TeX 发行版时诚实降级为 `static_ast_only`。
2. **改得对（`latex_engine.py fix / sync-edits`）**：修复宏包互斥与重复加载、`hyperref` 顺序、`\begin`/`\end` 错配、跨物理多行 `tabular`（含 `\multicolumn`）与 `\bibliographystyle`；Agent 完成任务特定的公式、三线表、双语或模板必填项编辑后，通过 `sync-edits` 自动生成与原稿逐行对齐的 `tex_edits[]`（含 `original_span` → `fixed_span` 偏移）。
3. **交得可用（`make_result.py finalize`）**：同步交付可继续编辑的 `main.tex`、`fixed_sources/`（递归保留子目录 `.tex`/`.bib`/`.cls`/图档）、全契约 `result.json`（含 `fact_and_source_mapping` 事实溯源）与真实编译预览。
4. **复现得了（`build_report.md`）**：自动记录引擎选择、多轮收敛命令（如 `pdflatex → bibtex → pdflatex ×2` 或 `xelatex`）、行偏移映射及未决外部依赖（`unresolved_issues[]`）。

---

## 执行前路径约定（每段命令自洽定位 `SKILL_DIR`）

```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/ingest_latex.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app . -maxdepth 4 -name 'ingest_latex.py' 2>/dev/null | head -n 1)")/.." && pwd)"
```

---

## 6 步确定性工作流（64 次请求 / 900 秒预算）

### Step 1：探测 `/input` 工程模式与契约并初始化诚实骨架（预算 ≤ 3 次请求）
```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/ingest_latex.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app . -maxdepth 4 -name 'ingest_latex.py' 2>/dev/null | head -n 1)")/.." && pwd)"
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/ingest_latex.py" inspect --input-dir /input --out /app/work/case_brief.json
python3 "$SKILL_DIR/scripts/make_result.py" init --case /input/case.json --out /app/output/result.json
```
- 阅读 `/input/task.md` 与 `/app/work/case_brief.json`（识别 `mode`: `repair_or_adapt` 已有 `.tex` 修复/迁入，或 `author_from_materials` 从科研材料起草 `.tex`）。
- 异常退出码：`rc=2` 路径不存在、`rc=4` 空目录、`rc=5` 权限不足。

### Step 2：建立行级原文基线与科研材料提取（预算 ≤ 3 次请求）
```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/ingest_latex.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app . -maxdepth 4 -name 'ingest_latex.py' 2>/dev/null | head -n 1)")/.." && pwd)"
# 若已有主 .tex：
python3 "$SKILL_DIR/scripts/ingest_latex.py" parse --tex "$MAIN_TEX" [--materials ...] --out /app/work/parsed
# 若无初始 .tex（从材料起草模式）：
python3 "$SKILL_DIR/scripts/ingest_latex.py" parse --input-dir /input --materials <MATERIAL_FILES...> --out /app/work/parsed
```
- 递归解析 `\input`/`\include` 子文件、子目录 `.bib`、`.cls` 与 `.log`，生成 `tex_inventory.json` 与 `digest.md`。

### Step 3：全量根因诊断与确定性安全修复（预算 ≤ 4 次请求）
```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/latex_engine.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app . -maxdepth 4 -name 'latex_engine.py' 2>/dev/null | head -n 1)")/.." && pwd)"
python3 "$SKILL_DIR/scripts/latex_engine.py" diagnose --inventory /app/work/parsed/tex_inventory.json --out /app/work/diagnostics.json
python3 "$SKILL_DIR/scripts/latex_engine.py" fix --inventory /app/work/parsed/tex_inventory.json --diagnostics /app/work/diagnostics.json --out-dir /app/work/fixed --draft /app/work/latex_draft.json
```
- 自动修复 `package_conflict`（支持同一 `\usepackage{a,b}` 行内精细剥离冲突包而不误删同列合法包）、`duplicate_package_load`、`package_order_violation`（`hyperref` 置后）、`missing_required_package`、`unbalanced_environment`、`label_before_caption`（跨行或带注释 `\caption` 安全后移 `\label`）、`unresolved_bibliography`、`missing_bibliographystyle` 及 `.bib` 未转义 `&`（`unescaped_bib_ampersand`）；对 `template_package_conflict` 采用非破坏性告警提示，避免误删模板特定参数包。

### Step 4：按 `task.md` 完成内容/公式/三线表/模板编辑并同步行级差异（预算 ≤ 15 次请求）
- 对照 `/input/task.md` 与原科研材料，在 `/app/work/fixed/` 下完成题目要求的全部具体写作或改稿动作（如模板必填项 `\title`/`\author`/摘要、多行对齐公式与 `\label`/`\eqref`、`booktabs` 三线表列宽与数值核对、双语段落等），**严禁新增材料外事实或编造数值/引用**。
- 完成手工/智能编辑后，必须运行 `sync-edits` 自动生成与 `tex_inventory.json` 100% 对齐的 `original`、`original_span` → `fixed_span` 与 `lines_added`：
```bash
python3 "$SKILL_DIR/scripts/latex_engine.py" sync-edits --inventory /app/work/parsed/tex_inventory.json --fixed-dir /app/work/fixed --draft /app/work/latex_draft.json --reason "Fulfilled task.md requirements and repaired LaTeX structure"
```

### Step 5：环境感知多轮编译与 7 维确定性门禁（预算 ≤ 8 次请求）
```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/verify_latex.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app . -maxdepth 4 -name 'verify_latex.py' 2>/dev/null | head -n 1)")/.." && pwd)"
python3 "$SKILL_DIR/scripts/latex_engine.py" compile --tex /app/work/fixed/main.tex --engine auto --out-dir /app/work/build --report /app/work/compile_report.json
python3 "$SKILL_DIR/scripts/verify_latex.py" /app/work/parsed/tex_inventory.json /app/work/latex_draft.json --compile-report /app/work/compile_report.json --out /app/work/qa_report.json --strict
```
- 若 `compile_status == "failed"` 或 `verify_latex.py` 返回 `rc=1`（如 `original_mismatch`、`empty_fixed_sources`、`unclosed_math_delimiter`、`unbalanced_left_right`、`template_package_conflict`、`label_before_caption`、`table_column_mismatch`、`unresolved_ref_key`、`unresolved_cite_key`、`duplicate_bib_key`、`unescaped_bib_ampersand`、`compile_failed`），定位报错行修改 `/app/work/fixed/`，重跑 `sync-edits → compile → verify_latex` 直至 `all_passed: true`。

### Step 6：导出全契约 `result.json`、可编辑源码、预览图与复现报告并终检（预算 ≤ 4 次请求）
```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/make_result.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app . -maxdepth 4 -name 'make_result.py' 2>/dev/null | head -n 1)")/.." && pwd)"
python3 "$SKILL_DIR/scripts/make_result.py" finalize \
  --case /input/case.json \
  --inventory /app/work/parsed/tex_inventory.json \
  --diagnostics /app/work/diagnostics.json \
  --draft /app/work/latex_draft.json \
  --compile-report /app/work/compile_report.json \
  --qa /app/work/qa_report.json \
  --out /app/output/result.json
python3 "$SKILL_DIR/scripts/make_result.py" validate --case /input/case.json --result /app/output/result.json
```

---

## 红线约束与异常处置手册
- **禁止篡改 `original` 或交付空目录**：`tex_edits[].original` 须与 `tex_inventory.json` 逐行一致；空 `fixed_sources/` 触发硬错误 `empty_fixed_sources`。
- **禁止隐瞒静态不可判定项**：含 `\multirow` 的复杂表格触发 `table_columns_unverifiable` 告警，须保留在 `unresolved_issues[]` 且对应自检项记 `warn`，不得冒充已校验。
- **禁止编造缺失资源或编译状态**：缺失私有 `.cls`、字体、外部图档或 `.bib` 条目一律如实写入 `unresolved_issues[]`；无 TeX 编译器时必须保持 `compilation_verified: false` 与 `verification_scope: "static_ast_only"`。
- **加密/扫描件材料处置**：加密 PDF（`rc=5`）通过 `finalize --answers '{"status":"refused","status_reason":"encrypted PDF"}'` 落盘；纯扫描无文字层（`rc=4`）记 `status: "undeterminable"`。
- **零占位符**：严禁残留 `TODO` / `TBD` / `FIXME` / `XXX` / `PLACEHOLDER`。
