# 真实同模型公平 A/B 对照实测报告（`weekly-skill/latex-compiler 1.2.0`）

> **声明**：本报告记录在本地对两套多文件 LaTeX 工程进行的**同模型（`flash`）、同输入、同规范**公平对照实测结果，**不是平台隐藏案例成绩**。

## 1. 案例一（`ab-latex-compiler-01`，7 类标准缺陷）

| 对照组 | 模型 | 会话 ID（transcript） | 决策轮次 / 墙钟耗时 | 修复完整度 | 契约与可追溯性 |
|-|-|-|-|-|-|
| **Arm A-fair（无 Skill）** | `flash` | `aeb73806` (`arm_a_fair_latex.json`) | 20 步 / **60 s**（`04:31:49Z → 04:32:49Z`） | **7/7** | 自定义 `line_start`/`replacement` 字段（`verify_latex` 因缺 `updated` 报 `empty_updated`，属字段失配而非源码错误） |
| **Arm B（加载本 Skill）** | `flash` | `ff3796a5` (`arm_b_latex.json`) | **12 步（−40%）/ 29 s（−51.7%）**（`04:47:02Z → 04:47:31Z`） | **7/7**（打平） | 零契约失配（`verify_latex --strict` `rc=0`），含 `original_span → fixed_span` 偏移与多轮 `build_report.md` |

> **效率口径说明**：Arm A-fair 逐条调用工具（13 次），Arm B 按 `SKILL.md` 6 步流水线批量串联执行（5 次 shell 调用封装约 9 次脚本调用），因此**以决策轮次（20→12）与墙钟耗时（60 s→29 s）作为可比效率指标**，不直接对单次/批量工具调用数做简单相减。

## 2. 案例二（`ab-latex-hard-02`，级联截断日志 + 缺失 `ieeeconf.cls` + 跨行 `\multicolumn` 宽表）

输入包含在第一条 `File 'ieeeconf.cls' not found` 即中止的 `build.log`、主文件与子文件 `sections/sec_table.tex`、子目录 `refs/sub.bib`、重复 `amsmath`、`cite`+`natbib` 冲突、`hyperref` 错序、缺 `\bibliographystyle`、`\begin{align}...\end{equation}` 错配，以及含 `\multicolumn{2}{c}{Group A} & Metric \\`（3 列 vs 4 列）与末行无 `\\` 的 5 列超宽行。

| 对照组 | 会话 ID（transcript） | 决策轮次 / 墙钟耗时 | 关键行为与工程安全性对比 |
|-|-|-|-|
| **Arm A-fair（无 Skill）** | `b15d7b9a` (`arm_a_fair_hard.json`) | 20 步 / **80 s**（`04:56:35Z → 04:57:55Z`） | 未经确认即手工删改表格内容（删去 `& extra` 并改写 `\multicolumn`），且无 `original_span`/`fixed_span` 偏移与多轮 `build_report.md`；`verify_latex` 报 7× `empty_updated`（字段失配） |
| **Arm B（加载本 Skill `1.2.0`）** | `107c4738` (`arm_b_hard.json`) | **16 步（−20%）/ 35 s（−56.3%）**（`04:56:36Z → 04:57:11Z`） | 自动修复 6 处确定性导言区/环境/`\bibliographystyle` 错误；**对 3 列/5 列混杂的表格列数冲突严格拦截（`rc=1`，`2× table_column_mismatch`）而非擅自删改数据**，并诚实标记 `ieeeconf.cls` 缺失与 `status: "partial"` |

## 3. 如何复核（Audit Guide）
全部脱敏会话记录已打包于 `references/transcripts/`：
- `arm_a_fair_latex.json` / `arm_b_latex.json`（案例一）
- `arm_a_fair_hard.json` / `arm_b_hard.json`（案例二）
