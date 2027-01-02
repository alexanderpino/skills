#!/usr/bin/env python3
"""Builds every template with dummy files and checks that bad data is refused. Run after changing a script."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKIP = ("states", "file", "image", "fallback", "role", "family", "size", "aspect", "value")


def own(v, key=""):
    """Make the example text different from the template, as a user would."""
    if isinstance(v, dict):
        return {k: own(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [own(x, key) for x in v]
    return v + ("/x" if v.startswith("http") else " x") if isinstance(v, str) and len(v) > 11 and key not in SKIP else v


def build(folder, board, *more):
    (folder / "board.json").write_text(json.dumps(board), encoding="utf-8")
    return subprocess.run([sys.executable, str(HERE / "build_board.py"), str(folder / "board.json"), *more], stdout=subprocess.PIPE, stderr=subprocess.PIPE)


BAD = {"wrong purpose": lambda b: b["brief"].update(purpose="boat"), "no directions": lambda b: b.update(directions=[]), "bad colour": lambda b: b["directions"][0]["palette"][0].update(hex="red"),
       "unknown source": lambda b: b["directions"][0]["principles"][0].update(basis=["r99"]), "file outside": lambda b: b["references"][0].update(image="../x.png", license="own")}


def main():
    failed = 0
    for template in sorted((HERE.parent / "assets" / "templates").glob("*.json")):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            text = template.read_text(encoding="utf-8").replace("example.org", "site.test").replace("EXAMPLE", "Some")
            board = own(json.loads(text))
            d = board["directions"][0]
            for row, field in [(s, "image") for s in d.get("studies", [])] + [(p, "file") for p in d.get("proof", [])]:
                target = folder / row[field]
                target.parent.mkdir(exist_ok=True)
                target.write_text((HERE.parent / "assets" / "proof.html").read_text(encoding="utf-8") if field == "file" else "x" * 4000, encoding="utf-8")
            done = build(folder, board, "--out", str(folder / "out"))
            ok = done.returncode == 0 and (folder / "out" / "moodboard.html").stat().st_size > 5000
            print(f"{'ok  ' if ok else 'FAIL'} {template.stem}" + ("" if ok else "\n" + done.stderr.decode("utf-8", "replace")))
            failed += not ok
            for name, spoil in BAD.items():
                copy = json.loads(json.dumps(board))
                spoil(copy)
                done = build(folder, copy, "--check")
                if done.returncode != 1 or b"Traceback" in done.stderr:
                    print(f"FAIL {template.stem}: {name} was not refused properly")
                    failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
