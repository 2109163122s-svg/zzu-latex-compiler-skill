# 字段词典（Field Dictionary）

| 字段 | 类型 | 含义 |
|-|-|-|
| `case_id` | string | 来自 `case.json` 的输入案例唯一标识 |
| `status` | string | `success`（全部门禁通过且存在有效改动/校验源码）、`partial`（静态通过但缺失编译器/存在告警或阻塞）、`refused` / `undeterminable`（输入拒绝或无法判定） |
| `case_status` | string | `complete` / `incomplete` / `blocked` |
| `verification_scope` | string | `compiled_and_verified`（真实 TeX 多轮编译并验证通过）或 `static_ast_only`（环境无 TeX 编译器，仅静态 AST/交叉引用/门禁校验） |
| `compilation_verified` | boolean | 是否经过真实 TeX 发行版编译并生成 PDF |
| `compile_record` | object | 编译命令、引擎版本、编译轮次、退出码、生成的 PDF 页数及日志告警/错误摘要 |
| `tex_edits` | array | 逐条源码修改记录（`edit_id`, `file`, `line`, `original_span`, `fixed_span`, `lines_added`, `original`, `updated`, `category`, `reason`）；`original` 须与 `tex_inventory.json` 逐行一致 |
| `fact_and_source_mapping` | object | 输入 `.tex` 行数/SHA256 基线、科研材料来源清单、`.bib` 引用溯源计数及渲染预览文件列表 |
| `rendered_previews` | array | 真实编译产出的 PDF 与页面 PNG 预览文件名列表（无编译器时为空列表 `[]`） |
| `diagnostics` | array | 定位到的源码问题（`file`, `line`, `code`, `severity`, `root_cause`, `suggested_fix`） |
| `unresolved_issues` | array | 未能自动解决且须人工或环境补齐的问题（如缺失 `.cls` 模板、缺失图档、缺失 `.bib` 条目或无 TeX 引擎） |
| `not_reported` | array | 缺失材料、未提供字段或未验证项清单 |
| `uncertainty` | array | 静态验证边界、编译警告及人工确认提示 |
| `verification.checks` | array | 10 项独立确定性核验结果 |
