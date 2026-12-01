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
| ② 环境与括号平衡 | `\begin{env}...\end{env}` 成对匹配，花括号 `{}` 与数学定界符 `$` / `\[` 闭合 | `unbalanced_environment` / `unbalanced_braces` / `unclosed_math_delimiter` |
| ③ 导言区宏包规范 | 拦截互斥宏包（`subfig`+`subcaption`、`cite`+`natbib`）、重复加载、`hyperref` 加载顺序及缺失宏包 | `package_conflict` / `duplicate_package_load` / `package_order_violation` / `missing_required_package` |
| ④ 交叉引用一致性 | `\ref`/`\eqref`/`\cref` 须有对应 `\label`，拦截重复 `\label` | `unresolved_ref_key` / `duplicate_label` |
| ⑤ 文献引用与 `.bib` 同步 | `\cite{}` 键须存在于 `.bib` 或 `\bibitem`，且须接入 `\bibliography` 与 `\bibliographystyle` | `unresolved_cite_key` / `unresolved_bibliography` / `missing_bibliographystyle` |
| ⑥ 表格列数与资源存在性 | 跨物理多行 `tabular`（含 `\multicolumn`）列数须一致，`\multirow` 显式标未覆盖；`\includegraphics` 与 `.cls` 须存在 | `table_column_mismatch` / `table_columns_unverifiable` / `missing_asset_or_cls` |
| ⑦ 修改理由、占位符与编译结果 | 改动行必有非空 `reason`、零 `TODO/TBD`；若已执行真实编译则须退出码为 0 | `missing_edit_reason` / `placeholder_found` / `compile_failed` / `no_tex_engine_available` |
