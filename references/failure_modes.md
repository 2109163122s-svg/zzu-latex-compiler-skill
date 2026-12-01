# 典型失败模式与处置边界（Failure Modes）

| 失败模式 | 触发条件 | 本 Skill 处置 |
|-|-|-|
| 级联报错停在第一条 | 导言区缺 `amsmath` 或 `\begin{align}` 拼写错导致后续几十条 `Undefined control sequence` | `diagnose` 按导言区→环境→数学→表格→引用优先级一次列出全部根因 |
| `hyperref` 顺序或宏包冲突 | `hyperref` 置于 `amsmath`/`algorithm` 之前，或同时加载 `subfig` 与 `subcaption` | 自动将 `hyperref` 移至导言区末尾（`cleveref` 之前），移除冲突旧包 |
| 表格 `Extra alignment tab` | `tabular{lcc}` 声明 3 列但某行出现 3 个 `&`（4 单元格） | 精确报告文件与行号，自动补齐列格式或标记超宽/合并冲突 |
| 交叉引用 `??` 或悬空 `\cite` | 仅编译 1 轮或 `\ref`/`\cite` 拼写与 `\label`/`.bib` 不一致 | 静态阶段直接拦截 `unresolved_ref_key` / `unresolved_cite_key`；编译阶段自动多轮收敛 |
| 沙箱无 TeX 发行版或缺 `.cls` | 容器未安装 `pdflatex`/`xelatex` 或缺少期刊私有 `.cls` | 绝不伪造编译成功；明确写入 `verification_scope: "static_ast_only"` 与 `unresolved_issues[]` |
| 篡改 `original` 绕过门禁 | Agent 同步改写 `tex_edits[].original` 伪造零错误 | `verify_latex.py` 强制回比 `tex_inventory.json` 原文，触发 `original_mismatch` (`rc=1`) |
