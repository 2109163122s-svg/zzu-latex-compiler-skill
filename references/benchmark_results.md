# 本地实测基准报告（Benchmark Results）

> **重要声明**：以下全部数据来自本地合成测试集与真实双组对照（`scripts/selftest.py`、`scripts/benchmark_compare.py --ab-eval` 与 `references/real_ab.md`），**不是平台隐藏案例成绩**。

## 1. 36 项回归与对抗核验测试（`scripts/selftest.py`）
运行 `python3 scripts/selftest.py`（零二进制依赖），**36/36 项全通过**：
1–10. `inspect`（含 `PermissionError` `rc=5`）、`init`、`parse`（递归 `\input` 与子目录 `.bib`）、`diagnose`、`fix`、`compile`（环境感知）、`verify_latex --strict`、`finalize` 与 `validate` 全流程通过；
11–26. 对抗门禁拦截（`rc=1`）：`original_mismatch`、`placeholder_found`、`missing_edit_reason`、`empty_updated`、`unbalanced_environment`、`unbalanced_braces`、`package_conflict`、`package_order_violation`、`missing_required_package`、`unresolved_ref_key`、`duplicate_label`、`unresolved_cite_key`、`table_column_mismatch`、`missing_asset_or_cls`、`compile_failed`、`no_tex_engine_available`；
27–30. 缺目录/空目录/二进制/空 `.tex`/`.log` 解析与 `refused` 单行校验；
31–36. `unresolved_bibliography` 自动接入 `\bibliographystyle{plain}\bibliography{refs}` 与 `build_report.md` 多轮编译命令、`duplicate_package_load`、`original_span`/`fixed_span` 累计行偏移追踪、跨物理多行 `tabular` + `\multicolumn` + `\rowcolor` + `\multirow` 未覆盖显式告警、`unbalanced_braces` 透传 `unresolved_issues`、子目录 `.bib` 与图档递归导出。

## 2. 多文件单元测试（`python3 scripts/benchmark_compare.py --ab-eval`，合成夹具）
> **就地声明**：本节仅用于验证 `verify_latex.py` 在多文件场景（`main.tex` + `sec_eval.tex`）下对错误输出与正确输出的区分能力，**非真实 Agent 产物**（真实同模型对照见 [real_ab.md](real_ab.md)）。
- `base_agent_output`（合成错例）：`all_passed: false`（`6` 处硬错：`original_mismatch`、`missing_edit_reason`、`unbalanced_environment`、`unresolved_bibliography`、`package_order_violation`、`unresolved_cite_key`）
- `skill_output`（标准通过样例）：`all_passed: true`（`0` 错误，`files_checked: 2`）
