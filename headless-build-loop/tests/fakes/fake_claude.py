#!/usr/bin/env python3
"""Stand-in for `claude -p` in tests. Mode via FAKE_MODE: converge | stall | error | sleep."""
import json
import os
import re
import sys
import time
from pathlib import Path

prompt = sys.stdin.read()
argv = sys.argv[1:]
fake = Path(os.environ.get("FAKE_DIR", ".fake"))
fake.mkdir(exist_ok=True)
k = len(list(fake.glob("prompt-*.txt"))) + 1
(fake / f"prompt-{k}.txt").write_text(prompt, encoding="utf-8")
(fake / f"argv-{k}.json").write_text(json.dumps(argv), encoding="utf-8")
mode = os.environ.get("FAKE_MODE", "converge")
if mode == "sleep":
    (fake / "sleeper").write_text(str(os.getpid()))
    time.sleep(60)
if mode == "error":
    print("boom", file=sys.stderr)
    sys.exit(1)

if "Phase: prepare" in prompt:
    m = re.search(r"Write (\S+?tasks\.md)", prompt)
    p = Path(m.group(1))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("- [ ] AC: adding works\n- [ ] implement add in src/calc.py\n", encoding="utf-8")
else:
    tasks = Path(re.search(r"every task in (\S+) is done", prompt).group(1))
    builds = len([p for p in fake.glob("prompt-*.txt") if "Phase: build" in p.read_text(encoding="utf-8")])
    Path("src").mkdir(exist_ok=True)
    if mode == "stall" or builds == 1:
        Path("src/calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    elif builds == 2:
        Path("src/calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("- [ ]", "- [x]"), encoding="utf-8")
    else:
        Path("src/calc.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef handle_empty():\n    return 0\n", encoding="utf-8")
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("- [ ]", "- [x]"), encoding="utf-8")

sid = "sess-fake"
print(json.dumps({"type": "system", "subtype": "init", "session_id": sid}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": "BUILDER-SECRET-REASONING all done", "session_id": sid,
                  "total_cost_usd": 0.01}))
