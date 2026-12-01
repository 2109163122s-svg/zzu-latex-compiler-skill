# zzu-latex-compiler-skill (`weekly-skill/latex-compiler 1.6.0`)

面向 **Bohrium AI Product Challenge｜写作13｜LaTeX 写作与编译** 的可验证 LaTeX 工程诊断、模板适配、材料起草与可复现多轮构建 Skill。

## 四大交付闭环对照
| 考察焦点 | 核心实现脚本与机制 | 可核验产物 |
|-|-|-|
| **编译得通** | `latex_engine.py diagnose / compile` 全量根因扫描（不卡首条报错），自动选择 `pdflatex`/`xelatex` + `bibtex`/`biber` 多轮收敛并导出 PNG 预览 | `compile_report.json`、`main.pdf`、`preview_page1.png` |
| **改得对** | `fix` + `sync-edits` 自动修复导言区/跨行 `tabular`/文献接入，并将手工改稿自动差分同步为带 `original_span → fixed_span` 的 `tex_edits[]` | `latex_draft.json`、`qa_report.json` |
| **交得可用** | `make_result.py finalize` 导出顶层 `main.tex` + `fixed_sources/`（递归保留子目录 `.tex`/`.bib`/`.cls`/图档）与 `fact_and_source_mapping` | `result.json`、`fixed_sources/` |
| **复现得了** | 自动输出多轮收敛构建命令、引擎与环境边界声明（无编译器时诚实降级 `static_ast_only`） | `build_report.md`、`environment/resources.yaml` |

## 目录结构
- `SKILL.md`：6 步工作流（兼容已有 `.tex` 修复与从科研材料起草双模式）、预算分配与异常处置手册
- `environment/resources.yaml`：标准相对路径资源清单与运行环境声明
- `scripts/ingest_latex.py`：主/子 `.tex`、`.bib`、`.cls`/`.sty`、`.log` 及 `.md`/`.csv`/PDF 科研材料解析（`rc=2/4/5` 分离）
- `scripts/latex_engine.py`：根因诊断（`diagnose`）、安全修复（`fix`）、编辑差分同步（`sync-edits`）与多轮编译预览（`compile`）
- `scripts/verify_latex.py`：7 维确定性门禁（26 类细粒度错误/告警码，含 90s 编译防死锁保护）
- `scripts/make_result.py`：全契约 `result.json`（10 项独立检查 + `fact_and_source_mapping`）与 `build_report.md` 导出
- `scripts/benchmark_compare.py`：多文件 `--ab-eval` 可复算评测工具
- `scripts/selftest.py`：60 项回归、防过拟合与文档一致性测试套件

## 快速本地验证
```bash
python3 scripts/selftest.py
python3 scripts/benchmark_compare.py --ab-eval
```
