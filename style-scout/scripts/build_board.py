#!/usr/bin/env python3
"""Build a mood board, a style guide and machine-readable files from one board.json.

  python build_board.py board.json --out out/     build everything
  python build_board.py board.json --check        only validate
  python build_board.py --template game --to board.json   write a complete example to start from

Standard library only, Python 3.8 or newer. Exits with 1 and a list of problems if the data is invalid.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

from common import slug  # noqa: E402
from export import build_css, build_csv, build_markdown, build_model_briefs, build_tokens, font_css, kotlin, swift, with_mode  # noqa: E402
from render import Board  # noqa: E402
from schema import DIGITAL, PURPOSES  # noqa: E402
from validate import validate  # noqa: E402


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("board", type=Path, nargs="?")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--template", choices=PURPOSES)
    parser.add_argument("--to", type=Path, help="with --template: file to write (never overwrites)")
    args = parser.parse_args()
    if args.template:
        text = (Path(__file__).resolve().parent.parent / "assets" / "templates" / f"{args.template}.json").read_text(encoding="utf-8")
        if not args.to:
            print(text)
        elif args.to.exists():
            print(f"error: {args.to} already exists", file=sys.stderr)
            return 1
        else:
            args.to.parent.mkdir(parents=True, exist_ok=True)
            args.to.write_bytes(text.encode("utf-8"))
            print(f"written: {args.to}")
        return 0
    if not args.board:
        parser.error("give a board.json, or --template")
    try:
        raw = args.board.read_bytes()
        board = json.loads(raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as problem:
        print(f"error: cannot read {args.board}: {problem}", file=sys.stderr)
        return 1
    root = args.board.resolve().parent
    errors, warnings = validate(board, root)
    for w in warnings:
        print(f"warning: {w}")
    for problem in errors:
        print(f"error: {problem}", file=sys.stderr)
    if errors:
        print(f"{len(errors)} errors, {len(warnings)} warnings")
        return 1

    lang = "nl" if board.get("lang", "en").lower().split("-")[0] == "nl" else "en"
    purpose, several = board["brief"]["purpose"], len(board["directions"]) > 1
    files, tokens, copies = {}, {}, []
    for d in board["directions"]:
        tail, sub = (f"-{slug(d['name'])}", f"{slug(d['name'])}/") if several else ("", "")
        tokens[slug(d["name"])] = build_tokens(d, purpose)
        if purpose in DIGITAL:
            files[f"tokens{tail}.css"] = font_css(d, root) + build_css(d)
            platforms = [p.lower() for p in board["brief"].get("platforms", [])]
            if "ios" in platforms and board["brief"]["stage"] == "develop":
                files[f"Theme{tail}.swift"] = swift(d)
            if "android" in platforms and board["brief"]["stage"] == "develop":
                files[f"Theme{tail}.kt"] = kotlin(d)
        if any(not i.get("have") for i in d.get("shopping", [])):
            files[f"shopping-list{tail}.csv"] = "\ufeff" + build_csv(d, lang)
        for p in d.get("proof", []):
            text = (root / p["file"]).read_text(encoding="utf-8")
            text = with_mode(text, p.get("mode") or board["brief"].get("mode"))
            files[f"proof/{sub}{Path(p['file']).name}"] = text.replace("<!-- tokens -->", f'<link rel="stylesheet" href="../{"../" if several else ""}tokens{tail}.css">')
        copies += [(root / s["image"], f"img/{sub}") for s in d.get("studies", []) + [c for c in d.get("clothing", []) + d.get("models", []) if c.get("image")]]
        copies += [(root / t["file"], "fonts") for t in d.get("type", []) if t.get("file") and purpose in DIGITAL]
    files["tokens.json"] = json.dumps(tokens if several else next(iter(tokens.values())), indent=2, ensure_ascii=False) + "\n"
    files["style-guide.md"] = build_markdown(board, lang)
    files["moodboard.html"] = Board(board, root, lang).page()
    files.update(build_model_briefs(board, lang))
    if args.check:  # everything was generated in memory, so a build will work as well
        print(f"0 errors, {len(warnings)} warnings")
        return 0
    inputs = {args.board.resolve()} | {source.resolve() for source, _ in copies} | {(root / p["file"]).resolve() for d in board["directions"] for p in d.get("proof", [])}
    clash = [str(args.out / n) for n in list(files) + [str(Path(f) / s.name) for s, f in copies] if (args.out / n).resolve() in inputs]
    if clash:
        print(f"error: --out would overwrite your own source: {', '.join(clash)}; choose another folder", file=sys.stderr)
        return 1
    for name, content in files.items():
        target = args.out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))  # bytes, so that Windows leaves the line ends alone
    for source, folder in copies:
        (args.out / folder).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, args.out / folder / source.name)
    print(f"written to {args.out}: {', '.join(sorted(files))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
