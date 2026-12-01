# 真实同模型公平 A/B 对照实测报告（`weekly-skill/latex-compiler 1.0.0`）

> **声明**：本报告记录在本地对同一多文件 LaTeX 工程（`main.tex` + `sec_eval.tex` + `refs.bib` + `build.log`，含 `hyperref` 顺序错误、`subfig`+`subcaption` 冲突、缺失 `amsmath`/`booktabs`、`\begin{align}...\end{equation}` 错配与 `tabular{lc}` 三列溢出）进行的**同模型（`flash`）、同输入、同规范**公平对照实测结果，**不是平台隐藏案例成绩**。

## 1. 实验设置与统一口径

| 对照组 | 模型 | 会话 ID（本地 transcript） | Skill 与输入条件 | 步骤 / 工具调用 | 耗时（transcript 墙钟） |
|-|-|-|-|-|-|
| **Arm A-fair（公平控制组）** | `flash` | `aeb73806` (`arm_a_fair_latex.json`) | **无 Skill**；给定相同 `main.tex`/`sec_eval.tex`/`refs.bib`/`build.log`、`latex_rules.json` 与目标契约 | 20 步 / 5 调用 | **60 s**（`04:31:49Z → 04:32:49Z`） |
| **Arm B（Skill 实验组）** | `flash` | `6459928f` (`arm_b_latex.json`) | **加载 `weekly-skill/latex-compiler 1.0.0`**（6 步流水线） | 18 步 / 8 调用 | **43 s**（`04:31:50Z → 04:32:33Z`） |

## 2. 确定性复核对照结果（同一 `tex_inventory.json` 下 `verify_latex.py --strict`）

| 评估指标 | Arm A-fair（同输入与规则） | Arm B（加载本 Skill） | 实测结论 |
|-|-|-|-|
| 源码级修复（宏包/环境/表格） | 修复了主要源码错误 | 修复全部 5 处源码根因 | 均完成源码修复 |
| **行级变更审计与门禁（`verify_latex.py --strict`）** | **`rc=1`（`error_count: 4`，4× `empty_updated`，缺标准 `original`/`updated` 逐行记录）** | **`rc=0`（`all_passed: true`，`error_count: 0`，`warning_count: 1`）** | **Arm B 零错误通过** |
| **诚实边界与可复现交付** | 仅输出自定义 `result.json` 与 2 个 `.tex` | 输出 `result.json`（10 项 checks + `static_ast_only` 边界）+ `build_report.md` + `fixed_sources/{main.tex,sec_eval.tex,refs.bib}` | 完整可复现交付物 |
| **端到端墙钟耗时** | 60 s（20 步） | **43 s（18 步）** | **Arm B 更快且更稳定** |

## 3. 如何复核（Audit Guide）
全部脱敏会话记录已打包于 `references/transcripts/`：
- `references/transcripts/arm_a_fair_latex.json`（20 步 / 289 行 / 27,675 字节，`04:31:49Z → 04:32:49Z`）
- `references/transcripts/arm_b_latex.json`（18 步 / 258 行 / 33,450 字节，`04:31:50Z → 04:32:33Z`）
