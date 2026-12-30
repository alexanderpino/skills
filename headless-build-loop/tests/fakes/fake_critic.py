#!/usr/bin/env python3
"""Stand-in critic/advisor. argv[1]: smart | garbage | pass | advisor."""
import json
import os
import sys
from pathlib import Path

prompt = sys.stdin.read()
mode = sys.argv[1] if len(sys.argv) > 1 else "smart"
fake = Path(os.environ.get("FAKE_DIR", ".fake"))
fake.mkdir(exist_ok=True)
k = len(list(fake.glob(f"{mode}-*.txt"))) + 1
(fake / f"{mode}-{k}.txt").write_text(prompt, encoding="utf-8")

if mode == "advisor":
    print("- ADVICE-MARKER keep add() pure and test the empty case")
elif mode == "garbage":
    print("I think it looks fine overall!")
elif mode == "pass":
    print('```json\n{"verdict": "pass", "findings": []}\n```')
else:
    if "handle_empty" in prompt:
        print('Looks good.\n```json\n{"verdict": "pass", "findings": [{"severity": "low", '
              '"title": "naming nit", "where": "src/calc.py:4", "evidence": "", "fix": ""}]}\n```')
    else:
        print("```json\n" + json.dumps({"verdict": "fail", "findings": [
            {"severity": "medium", "title": "empty input not handled", "where": "src/calc.py:1",
             "evidence": "no handle_empty", "fix": "add handle_empty"}]}) + "\n```")
