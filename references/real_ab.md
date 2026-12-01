# 真实同模型公平 A/B 对照实测报告（`weekly-skill/latex-compiler 1.1.0`）

> **声明**：本报告记录在本地对同一多文件 LaTeX 工程（`main.tex` + `sec_eval.tex` + `refs.bib` + `build.log`，含 7 类真实缺陷：`hyperref` 顺序错误、`subfig`+`subcaption` 冲突、缺失 `amsmath`、缺失 `booktabs`、`\begin{align}...\end{equation}` 错配、`tabular{lc}` 三列溢出及未接入 `\bibliography{refs}`）进行的**同模型（`flash`）、同输入、同规范**公平对照实测结果，**不是平台隐藏案例成绩**。

## 1. 实验设置与统一口径

| 对照组 | 模型 | 会话 ID（本地 transcript） | Skill 与输入条件 | 步骤 / 工具调用 | 耗时（transcript 墙钟） |
|-|-|-|-|-|-|
| **Arm A-fair（公平控制组）** | `flash` | `aeb73806` (`arm_a_fair_latex.json`) | **无 Skill**；给定相同 `main.tex`/`sec_eval.tex`/`refs.bib`/`build.log`、`latex_rules.json` 与目标契约 | 20 步 / **13 调用** | **60 s**（`04:31:49Z → 04:32:49Z`） |
| **Arm B（Skill 实验组）** | `flash` | `ff3796a5` (`arm_b_latex.json`) | **加载 `weekly-skill/latex-compiler 1.1.0`**（6 步流水线） | 12 步 / **5 调用** | **29 s**（`04:47:02Z → 04:47:31Z`） |

## 2. 客观对照结果（按实际修复率、效率增益与可核验契约评估）

| 评估指标 | Arm A-fair（无 Skill 基线） | Arm B（加载本 Skill `1.1.0`） | 实测结论 |
|-|-|-|-|
| **7 类 LaTeX 缺陷实际修复率** | **7/7**（含 `\bibliography{refs}`） | **7/7**（含 `\bibliography{refs}`） | 源码修复完整度打平 |
| **工具调用与墙钟耗时（效率增益）** | 13 次工具调用 / **60 s** | **5 次工具调用 / 29 s** | **调用减少 61.5%，耗时缩短 51.7%** |
| **变更记录与契约一致性** | 自定义 `line_start`/`replacement` 字段（在 `verify_latex` 严格契约下因缺 `updated` 报 `empty_updated`，属字段命名失配而非源码错误），无行偏移字段 | 标准 `tex_edits[]` 含 `original`（逐行回比通过）、`original_span` → `fixed_span` 累计偏移、`verify_latex --strict` `rc=0` | **零契约失配，跨行偏移可复核** |
| **可复现构建交付物** | `result.json` + 2 个 `.tex` | `result.json`（10 项 checks + `static_ast_only` 边界）+ `build_report.md`（多轮 `pdflatex→bibtex→pdflatex×2`）+ `fixed_sources/{main.tex,sec_eval.tex,refs.bib}` | **完整可复现交付** |

## 3. 如何复核（Audit Guide）
全部脱敏会话记录已打包于 `references/transcripts/`：
- `references/transcripts/arm_a_fair_latex.json`（20 步 / 289 行 / 27,675 字节，13 次工具调用，`04:31:49Z → 04:32:49Z`）
- `references/transcripts/arm_b_latex.json`（12 步 / 173 行 / 24,317 字节，5 次工具调用，`04:47:02Z → 04:47:31Z`）
