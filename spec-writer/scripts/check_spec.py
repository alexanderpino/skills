"""Mechanical checks for spec-writer output. Standard library only.

    python3 check_spec.py gherkin <file.feature|file.md>   # self-check 6 (.md: first ```gherkin fence)
    python3 check_spec.py delta   <openspec delta spec.md> # reference checks 4-6

Exit 0 when every check passes (or with --help), 1 with one line per problem,
2 on a usage error or an unreadable file.
What it cannot judge (vague words, observability, boundaries) stays with the
agent's self-check; this covers only what a parser can decide.

Gherkin: full structure checks for English. Under a non-English
`# language:` header it only reports English keywords mixed in; the rest of
that file's structure needs cucumber-js or the agent's eye, and it says so.
"""
import re
import sys

STEP_KEYWORDS_EN = ("Given ", "When ", "Then ", "And ", "But ", "* ")
BLOCK_KEYWORDS_EN = ("Feature:", "Rule:", "Background:", "Scenario:", "Example:",
                     "Scenario Outline:", "Scenario Template:", "Examples:", "Scenarios:")
OUT_OF_DELTA = ("out of scope", "open questions", "glossary", "implementation constraints")


def gherkin_text(path, text):
    """The Gherkin itself: the whole file, or the first ```gherkin fence of a Markdown file."""
    if path.endswith(".feature"):
        return text
    m = re.search(r"```gherkin\n(.*?)```", text, re.S)
    return m.group(1) if m else None


def check_gherkin(path, text):
    problems = []
    g = gherkin_text(path, text)
    if g is None:
        return ["no ```gherkin fence found"]
    lines = [l.rstrip() for l in g.splitlines()]
    body = [l.strip() for l in lines
            if l.strip() and not l.strip().startswith(("#", "@"))]
    header = next((l.strip() for l in lines if l.strip().startswith("# language:")), None)
    lang = header.split(":", 1)[1].strip() if header else "en"
    if not body:
        return ["the Gherkin block is empty"]
    if lang == "en":
        if not body[0].startswith("Feature:"):
            problems.append(f"first keyword line is not 'Feature:': {body[0]!r}")
        in_steps_container = False
        for l in body:
            if l.startswith(("Background:", "Scenario:", "Example:", "Scenario Outline:", "Scenario Template:")):
                in_steps_container = True
            elif l.startswith(("Feature:", "Rule:")):
                in_steps_container = False
            elif l.startswith(STEP_KEYWORDS_EN) and not in_steps_container:
                problems.append(f"step outside a Background or Scenario: {l!r}")
    else:
        for l in body:
            if l.startswith(BLOCK_KEYWORDS_EN + STEP_KEYWORDS_EN[:5]):
                problems.append(f"English keyword under '# language: {lang}': {l!r}")
        problems.append(f"note: '# language: {lang}': only mixed-in English keywords were "
                        "checked; check the rest by eye or with cucumber-js")
    # every <placeholder> in an English outline must be an Examples column
    for outline in re.split(r"\n\s*(?=Scenario Outline:|Scenario Template:|Scenario:|Example:|Rule:)", g):
        if lang != "en" or not outline.lstrip().startswith(("Scenario Outline:", "Scenario Template:")):
            continue
        head = re.split(r"\n\s*(?:Examples|Scenarios):", outline)[0]
        holders = set(re.findall(r"<([^<>\s=]+)>", head))
        if not holders:
            continue
        cols = set()
        for table in re.findall(r"(?:Examples|Scenarios):[^\n]*\n\s*\|([^\n]*)\|", outline):
            cols |= {c.strip() for c in table.split("|")}
        for h in sorted(holders - cols):
            problems.append(f"placeholder <{h}> has no Examples column")
    n = g.count("[proposed]")
    if n:
        problems.append(f"{n} [proposed] marker(s) left: a draft, not a final spec")
    return problems


def check_delta(path, text):
    problems = []
    if "```" in text:
        problems.append("code fence in the delta: steps inside it are not read")
    for word in OUT_OF_DELTA:
        # as a heading or a bold label, the forms archive mishandles
        if re.search(r"^(#+\s*|\*\*)" + re.escape(word), text, re.I | re.M):
            problems.append(f"'{word}' section in the delta: it belongs in the chat or design.md")
    section = None
    for i, line in enumerate(text.splitlines(), 1):
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("### ") and section and section.endswith("Requirements"):
            if not line.startswith("### Requirement:"):
                problems.append(f"line {i}: '{line.strip()}' in {section}: archive aborts on it")
        elif re.match(r"\s*-\s*(Given|When|Then|And)\b", line):
            problems.append(f"line {i}: step without bold keyword fails --strict: {line.strip()!r}")
    purpose = re.search(r"^## Purpose\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if purpose and len(purpose.group(1).strip()) < 50:
        problems.append("## Purpose is under 50 characters: the archived main spec fails --strict")
    for name, desc in re.findall(r"^### Requirement: ([^\n]+)\n(.*?)(?=^#### |^### |\Z)", text, re.S | re.M):
        if "SHALL" not in desc and "MUST" not in desc and "**Reason**" not in desc:
            problems.append(f"requirement '{name.strip()}' has no SHALL or MUST in its description")
    n = text.count("[proposed]")
    if n:
        problems.append(f"{n} [proposed] marker(s) left: archive would copy them into the main spec")
    return problems


def main(argv):
    if len(argv) == 2 and argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if len(argv) != 3 or argv[1] not in ("gherkin", "delta"):
        print(__doc__.strip())
        return 2
    try:
        with open(argv[2], encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f"cannot read {argv[2]}: {e}")
        return 2
    problems = (check_gherkin if argv[1] == "gherkin" else check_delta)(argv[2], text)
    for p in problems:
        print(p)
    if not problems:
        print("ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
