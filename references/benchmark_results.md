# 本地实测基准报告（Benchmark Results）

> **重要声明**：以下全部数据来自本地合成测试集与真实双组对照（`scripts/selftest.py`、`scripts/benchmark_compare.py --ab-eval` 与 `references/real_ab.md`），**不是平台隐藏案例成绩**。

## 1. 30 项回归与对抗核验测试（`scripts/selftest.py`）
运行 `python3 scripts/selftest.py`（零二进制依赖），**30/30 项全通过**：
1–3. `inspect` 识别主 `.tex`、`\input` 子文件与 `.bib`；`init` 落盘诚实骨架；`parse` 递归解析多文件并保留精确行号原文基线 `tex_inventory.json`；
4–5. `diagnose` 一次检出 `package_conflict`、`package_order_violation`、`missing_required_package`（含子文件引用的 `booktabs`）、`unbalanced_environment` 与 `table_column_mismatch`；
6–10. `fix` 保持 1-based 行号不偏移并生成 `tex_edits[]`；`compile` 环境感知（无 TeX 引擎时诚实输出 `static_ast_only`）；`verify_latex.py --strict` 通过 `rc=0`；`finalize` + `validate` 同步导出 `result.json`（10 项独立 checks）、`fixed_sources/` 与 `build_report.md`；
11–26. 对抗门禁拦截（`rc=1`）：`original_mismatch`、`placeholder_found`、`missing_edit_reason`、`empty_updated`、`unbalanced_environment`、`unbalanced_braces`、`package_conflict`、`package_order_violation`、`missing_required_package`、`unresolved_ref_key`、`duplicate_label`、`unresolved_cite_key`、`table_column_mismatch`、`missing_asset_or_cls`（`--pedantic`）、`compile_failed` 与 `no_tex_engine_available`（`--require-compile`）；
27–30. `inspect` 缺目录 `rc=2` / 空目录 `rc=4`；二进制伪 `.tex` `rc=4` / 缺文件 `rc=2`；空 `.tex` 写 `quality.json` 且触发 `empty_tex_source`；`.log` 错误行号解析与 `refused` 单行 `finalize`。

## 2. 可复算单元测试（`python3 scripts/benchmark_compare.py --ab-eval`，对手为人工构造夹具，非真实 Agent 产物）
> **就地声明**（引自 `examples/ab_eval_cases.json` `_notice`）：*Synthetic deterministic adversarial unit-test fixture for `benchmark_compare.py --ab-eval` (not an official challenge case).*
- `base_agent_output`（人工构造错例）：`all_passed: false`（`5` 处硬错：`original_mismatch`、`missing_edit_reason`、`unbalanced_environment`、`package_order_violation`、`unresolved_cite_key`）
- `skill_output`（标准通过样例）：`all_passed: true`（`0` 错误）
