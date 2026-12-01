# 方法论与 7 维核验定义（Method）

## 1. 核心工程流程
1. **多文件源码与日志解析（`ingest_latex.py`）**：
   - 自动识别主 `.tex`（含 `\documentclass`）并递归解析 `\input{}` / `\include{}` 子文件、`.bib` 文献库、`.cls`/`.sty` 与 `.log` 编译日志；
   - 保留每个文件精确的 `file` + `line` 行号基线，对不存在路径返回 `rc=2`，对空文件或不支持的二进制格式返回 `rc=4`。
2. **根因诊断、最小修复与差分同步（`latex_engine.py diagnose / fix / sync-edits`）**：
   - 结合静态 AST 规则（`references/latex_rules.json`）与 `.log` 报错定位根因，执行最小侵入修复并写入带逐行 `original` / `original_span` / `fixed_span` / `reason` 的 `tex_edits[]`；
   - 支持从 `.md`/`.txt`/`.csv`/PDF 科研材料初始化标准 `.tex` 骨架（`author_from_materials` 模式），并在完成定制化公式、三线表、双语或模板改写后通过 `sync-edits` 基于 `difflib` 自动对齐原稿基线；
   - 缺失的 `.cls` 模板、外部图片或 `.bib` 条目绝不凭空伪造，统一写入 `unresolved_issues[]`。
3. **环境感知多轮编译与预览（`latex_engine.py compile`）**：
   - 探测真实可用引擎（含中文/双语自动优选 `xelatex`，含 `biblatex` 自动调用 `biber`）；编译成功时自动渲染 PDF 页面 PNG 预览；不可用时诚实标记 `compiler_available: false` 与 `verification_scope: "static_ast_only"`。

## 2. 7 维确定性门禁（`verify_latex.py`）
| 维度 | 核验内容 | 对应错误/告警码 |
|-|-|-|
| ① 原稿一致防自证 | `tex_edits[].original` 与 `tex_inventory.json` 逐行一致，禁止空源码、空改写或空交付目录 | `original_mismatch` / `empty_tex_source` / `empty_updated` / `empty_fixed_sources` |
| ② 环境与数学定界符平衡 | `\begin{env}...\end{env}` 成对匹配，花括号 `{}`、行内 `$`、`\left`/`\right` 闭合，正文裸 `_` 提示，拦截循环 `\input` | `unbalanced_environment` / `unbalanced_braces` / `unclosed_math_delimiter` / `unbalanced_left_right` / `unescaped_underscore_in_text` / `recursive_input_cycle` |
| ③ 导言区与模板宏包规范 | 拦截互斥宏包、模板禁用宏包（`IEEEtran`/`acmart` 等）、重复加载、`hyperref` 顺序、缺失宏包及 `\title` 缺 `\maketitle` 提示 | `package_conflict` / `template_package_conflict` / `duplicate_package_load` / `package_order_violation` / `missing_required_package` / `missing_maketitle` |
| ④ 交叉引用与浮动体语义 | `\ref`/`\eqref`/`\cref` 须有对应 `\label`，拦截重复 `\label`、浮动体 `\label` 置于 `\caption` 之前及无 `\caption` 浮动体告警 | `unresolved_ref_key` / `duplicate_label` / `label_before_caption` / `label_without_caption` |
| ⑤ 文献引用与 `.bib` 完整性 | `\cite{}` 键须存在，须接入 `\bibliography` 与 `\bibliographystyle`，拦截 `.bib` 重复键与未转义 `&` | `unresolved_cite_key` / `unresolved_bibliography` / `missing_bibliographystyle` / `duplicate_bib_key` / `unescaped_bib_ampersand` |
| ⑥ 表格列数、三线表与资源 | 跨行 `tabular`（含 `\multicolumn`）列数一致，`\multirow` 显式标未覆盖，提示 `\resizebox` 缩放与非 `booktabs` 竖线/`\hline`，检查图档与 `.cls` | `table_column_mismatch` / `table_columns_unverifiable` / `table_scaled_with_resizebox` / `non_booktabs_table_rule` / `missing_asset_or_cls` |
| ⑦ 修改理由、占位符与编译结果 | 改动行必有非空 `reason`、零 `TODO/TBD`；若已执行真实编译则须退出码为 0 | `missing_edit_reason` / `placeholder_found` / `compile_failed` / `no_tex_engine_available` |
