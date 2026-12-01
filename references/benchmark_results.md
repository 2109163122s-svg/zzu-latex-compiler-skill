# 本地实测基准报告（Benchmark Results）

> **重要声明**：以下全部数据来自本地合成测试集与真实双组对照（`scripts/selftest.py`、`scripts/benchmark_compare.py --ab-eval` 与 `references/real_ab.md`），**不是平台隐藏案例成绩**。

## 1. 45 项回归与对抗核验测试（`scripts/selftest.py`）
运行 `python3 scripts/selftest.py`（零二进制依赖），**45/45 项全通过**：
1–10. `inspect`（含 `PermissionError` `rc=5`）、`init`、`parse`（递归 `\input` 与子目录 `.bib`）、`diagnose`、`fix`、`compile`（环境感知）、`verify_latex --strict`、`finalize` 与 `validate` 全流程通过；
11–26. 对抗门禁拦截（`rc=1`）：`original_mismatch`、`placeholder_found`、`missing_edit_reason`、`empty_updated`、`unbalanced_environment`、`unbalanced_braces`、`package_conflict`、`package_order_violation`、`missing_required_package`、`unresolved_ref_key`、`duplicate_label`、`unresolved_cite_key`、`table_column_mismatch`、`missing_asset_or_cls`、`compile_failed`、`no_tex_engine_available`；
27–30. 缺目录/空目录/二进制/空 `.tex`/`.log` 解析与 `refused` 单行校验；
31–40. `unresolved_bibliography`、`missing_bibliographystyle`、`duplicate_package_load`、`original_span`/`fixed_span` 累计行偏移、跨物理多行 `tabular` + 末行无 `\\` + 单 cell `\multicolumn` + `\rowcolor` + `\multirow`（`table_columns_unverifiable`）、`empty_fixed_sources` 拦截与子目录资源递归导出；
41–45. `environment/resources.yaml` 相对路径存在性校验、无初始 `.tex` 的科研材料双语起草模式（`author_from_materials` + `ctex`）、手工改稿后的 `sync-edits` 行级差分同步、新增子文件自动纳入 `verify_latex` 校验，以及顶层 `main.tex` + `fact_and_source_mapping` + `xelatex` 构建报告导出。

## 2. 多文件单元测试（`python3 scripts/benchmark_compare.py --ab-eval`，合成夹具）
> **就地声明**：本节仅用于验证 `verify_latex.py` 在多文件场景（`main.tex` + `sec_eval.tex`）下对错误输出与正确输出的区分能力，**非真实 Agent 产物**（真实同模型对照见 [real_ab.md](real_ab.md)）。
- `base_agent_output`（合成错例）：`all_passed: false`（`6` 处硬错：`original_mismatch`、`missing_edit_reason`、`unbalanced_environment`、`unresolved_bibliography`、`package_order_violation`、`unresolved_cite_key`）
- `skill_output`（标准通过样例）：`all_passed: true`（`0` 错误，`files_checked: 2`）
