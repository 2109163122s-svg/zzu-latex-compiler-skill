# zzu-latex-compiler-skill (`weekly-skill/latex-compiler 1.0.0`)

面向 **Bohrium AI Product Challenge｜写作13｜LaTeX 写作与编译** 的可验证 LaTeX 工程诊断、最小修复与可复现构建 Skill。

## 目录结构
- `SKILL.md`：6 步工作流、红线约束与异常处理手册
- `scripts/ingest_latex.py`：主/子 `.tex`、`.bib`、`.cls`/`.sty` 与 `.log` 行级基线解析（`rc=2` 缺文件 / `rc=4` 空输入或二进制）
- `scripts/latex_engine.py`：根因诊断（`diagnose`）、最小安全修复（`fix`）与环境感知多轮编译（`compile`）
- `scripts/verify_latex.py`：7 维确定性门禁（`original_mismatch`、环境/括号平衡、宏包冲突与顺序、`\ref`/`\cite` 一致性、表格列数、零占位符与编译状态）
- `scripts/make_result.py`：全契约 `result.json`（10 项独立检查）+ `fixed_sources/` + `build_report.md` 导出
- `scripts/benchmark_compare.py`：可复算 `--ab-eval` 单元测试工具
- `scripts/selftest.py`：30 项回归与对抗测试套件

## 快速本地验证
```bash
python3 scripts/selftest.py
python3 scripts/benchmark_compare.py --ab-eval
```
