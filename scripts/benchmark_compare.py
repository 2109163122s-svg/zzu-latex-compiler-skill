#!/usr/bin/env python3
"""Deterministic A/B evaluator on examples/ab_eval_cases.json."""
from __future__ import annotations

import argparse
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import verify_latex


def run_ab_eval() -> dict:
    cases_path = os.path.join(os.path.dirname(SCRIPT_DIR), "examples", "ab_eval_cases.json")
    data = json.load(open(cases_path, encoding="utf-8"))
    inv = data["inventory"]

    def summarize(draft: dict) -> dict:
        rep = verify_latex.verify(inv, draft, strict=True, pedantic=True)
        return {
            "all_passed": rep["all_passed"],
            "error_count": rep["error_count"],
            "error_codes": [e["code"] for e in rep["errors"]],
            "metrics": rep["metrics"],
        }

    return {
        "schema": "weekly-skill.latex_ab_eval/1",
        "base_agent": summarize(data["base_agent_output"]),
        "skill_agent": summarize(data["skill_output"]),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ab-eval", action="store_true", required=True)
    ap.parse_args(argv)
    out = run_ab_eval()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
