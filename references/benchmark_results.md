# 本地实测基准报告（Benchmark Results）

> **重要声明**：以下全部数据来自本地合成测试集与真实双组对照（`scripts/selftest.py`、`scripts/benchmark_compare.py --ab-eval` 与 `references/real_ab.md`），**不是平台隐藏案例成绩**。

## 1. 56 项回归与对抗核验测试（`scripts/selftest.py`）
运行 `python3 scripts/selftest.py`（零外部 TeX 依赖，内置沙箱仿真编译与代码—文档一致性审计），**56/56 项全通过**：
1–10. `inspect`（含 `PermissionError` `rc=5`）、`init`、`parse`（递归 `\input` 与子目录 `.bib`）、`diagnose`、`fix`、`compile`、`verify_latex --strict`、`finalize` 与 `validate` 全流程通过；
11–26. 对抗门禁拦截（`rc=1`）：`original_mismatch`、`placeholder_found`、`missing_edit_reason`、`empty_updated`、`unbalanced_environment`、`unbalanced_braces`、`package_conflict`、`package_order_violation`、`missing_required_package`、`unresolved_ref_key`、`duplicate_label`、`unresolved_cite_key`、`table_column_mismatch`、`missing_asset_or_cls`、`compile_failed`、`no_tex_engine_available`；
27–40. 缺目录/空目录/二进制/空 `.tex`/`.log` 解析、`unresolved_bibliography`、`missing_bibliographystyle`、`duplicate_package_load`、`original_span`/`fixed_span` 累计偏移、跨行 `tabular` + 末行无 `\\` + 单 cell `\multicolumn` + `\rowcolor` + `\multirow`（`table_columns_unverifiable`）、`empty_fixed_sources` 与子目录资源递归导出；
41–45. `environment/resources.yaml` 相对路径存在性校验、无初始 `.tex` 的双语科研材料起草模式（`author_from_materials` + `ctex`）、`sync-edits` 行级差分同步、新增子文件自动纳入校验及 `fact_and_source_mapping` 导出；
46–52. 浮动体 `label_before_caption` 语义错位自动重排、行内 `$` 未闭合（`unclosed_math_delimiter`）与 `\left`/`\right` 失衡（`unbalanced_left_right`）、期刊模板冲突宏包移除（`template_package_conflict`）、`.bib` 重复键与未转义 `&` 自动转义、UTF-8 BOM / GB18030 中文编码解码、`-file-line-error` 日志解析，以及仿真 `pdflatex`+`bibtex` 4 轮收敛（验证 `openout_any=p` 安全同目录 `cwd`、无 `-halt-on-error` 与 PDF→PNG 预览图生成）；
53–56. 循环 `\input` 防死锁拦截（`recursive_input_cycle`）、版式与三线表审美告警（`table_scaled_with_resizebox`、`non_booktabs_table_rule`、`missing_maketitle`、`unescaped_underscore_in_text`）、90s 编译超时防挂起保护，以及全量错误/告警码与 `method.md`/版本号 100% 自动对齐校验。

## 2. 多文件单元测试（`python3 scripts/benchmark_compare.py --ab-eval`，合成夹具）
> **就地声明**：本节仅用于验证 `verify_latex.py` 在多文件场景（`main.tex` + `sec_eval.tex`）下对错误输出与正确输出的区分能力，**非真实 Agent 产物**（真实同模型对照见 [real_ab.md](real_ab.md)）。
- `base_agent_output`（合成错例）：`all_passed: false`（`6` 处硬错：`original_mismatch`、`missing_edit_reason`、`unbalanced_environment`、`unresolved_bibliography`、`package_order_violation`、`unresolved_cite_key`）
- `skill_output`（标准通过样例）：`all_passed: true`（`0` 错误，`files_checked: 2`）
