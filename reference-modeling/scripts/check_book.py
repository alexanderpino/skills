#!/usr/bin/env python3
"""Validate measurements.csv against sources.md.

usage: check_book.py measurements.csv sources.md [--gate] [--approved measurements.approved.csv]
Exit 1 on errors; with --gate also when a shape-defining row is still unknown.
--approved compares with the copy the user approved: a changed, removed or newly guessed row is an error until shown.
sources.md holds a markdown table with at least the columns "id" and "rank", in any order. An optional column
"access" set to paid or preview marks a source that has not been obtained; "hidden" names the parts that are
covered or not in their normal state on an image (scaffolding, building work), or all.
The column "proves" says what each source is evidence for, one or more of:
  dimension  states sizes      ratio  drawn or seen square-on, proportions can be read
  shape      an image          colour  colour and material      intent  a design idea, not what was made
The column "kind" says what is really in the picture: text, drawing, photo, scan; or somebody's version of the subject:
render, scale model, replica, ai; or unsure. The second group may not be cited, unless it says what it was measured
from: "render; basis: laser scan 2019 by ...". ai and unsure never.
A length may only be sourced or derived from "dimension"; from images alone it is estimated.
Measured through a solved camera? Then method names it, camera: north.json (beside the book), and it must be trusted.
A size from a shop page is estimated too: method says seller: <what it states> and compared: <photo or size that agrees>.
Height above a flat part, from two photos: estimated, method  relief: relief_out.json <id>  (relief.py).
designed: only when brief.md says  design: own | user: <their words>; method  parent:, ratio:, rule:  or  user:  (check_design.py).
sum: a + b + c in method says that these rows together make this one, such as window axes and piers that make a facade. They are
added up, also when the row has its own source; the difference may be no more than the tolerances together.
A calculation such as "m1 / 2" in method is recalculated from the rows it names.
"""
import argparse, ast, operator, os, re, sys

from common import LENGTH, WORDS, blocked, copies, design, fetched, has, num, plain, read_csv, read_json, read_sources, refs, remade, stated, text, words_of
from same_sizes import differs, groups, together

COLS = ["id", "part", "value", "unit", "status", "shape", "source", "method", "check"]
STATUS = ("sourced", "derived", "analogue", "estimated", "assumed", "designed")
UNITS = {*LENGTH, "deg", "text", "count", "ratio"}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}
TRACED = re.compile(r"\btrac(e|ed|ing)\b", re.I)


def calculate(method, row, book):
    """Value of a plain formula over row ids, in the unit of this row; None when it is not such a formula."""
    try:
        tree = ast.parse(method.split(";")[0].split("=")[0].strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None

    def ev(n):
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id in book:
            r, v = book[n.id], num(book[n.id]["value"])
            if v is None:
                raise ValueError
            if r["unit"] in LENGTH and row["unit"] in LENGTH:
                return v * LENGTH[r["unit"]] / LENGTH[row["unit"]]
            return v
        raise ValueError
    try:
        return ev(tree) if any(isinstance(n, ast.Name) for n in ast.walk(tree)) else None
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def proof(r, value, cited, src, folder, bad, notes, typed):
    """A published number stands in a copy of its source on disk. Returns 1 when it was read from a picture by eye."""
    files = [f for s in cited for f in copies(s, src, folder)]
    if not files:
        bad(f"no copy of {' or '.join(cited)} on disk, so nobody can check this number. Save the page as text: fetch_image.py <address> sources/{cited[0]} --text; "
            f"or write what it says to sources/{cited[0]}.txt, a pdf or drawing as it is. Measured by the user? Then method says  measured by user")
        return 0
    for f in [f for f in files if f.lower().endswith((*WORDS, ".pdf")) and fetched(f) is False]:
        bad(f"{os.path.basename(f)} was changed after fetch_image.py saved it, so it proves nothing. Fetch it again under another name")
        files.remove(f)
    if not files:
        return 0
    texts = [(f, words_of(f)) for f in files]
    names = ", ".join(os.path.basename(f) for f, _ in texts[:3])
    quote = re.search(r'quote:\s*"([^"]+)"', r["method"].replace("\u201c", '"').replace("\u201d", '"'))
    read = [t for _, t in texts if t is not None]
    if read:
        if quote and not any(plain(quote[1]) in plain(t) for t in read):
            bad(f'the quote "{quote[1][:60]}" does not stand in {names}')
        elif quote and not stated(value, r["unit"], quote[1]):
            if re.search(r"\d", quote[1]) and re.search(r"\d\s*(mm|cm|m|in|inch|ft|\"|')", quote[1], re.I) and r["unit"] in LENGTH:
                bad(f"the quote does not hold {value:g} {r['unit']}, in any unit of length")
            else:      # words, or a way of writing that is not read here: the user judges it
                notes.append(f"{r['id']} {r['part']}: {value:g} {r['unit']} rests on the words \"{quote[1][:60]}\", which no script can read as that number. Show it to the user")
        elif not any((plain(quote[1]) in plain(t)) if quote else stated(value, r["unit"], t) for f, t in texts if t is not None and (fetched(f) or f.lower().endswith(".pdf"))):
            for s in cited:      # the number stands only in a text that was written here
                if any(not fetched(f) and f.lower().endswith(WORDS) for f in copies(s, src, folder)):
                    typed.setdefault(s, []).append(r["id"])
        if not quote and not any(stated(value, r["unit"], t) for t in read):
            bad(f"{value:g} {r['unit']} does not stand in {names}, in any unit. A wrong number? Written otherwise there? Then method says  quote: \"the words as they stand there\"")
        return 0
    box = re.search(r"\bread:\s*(?:(\S+\.\w+)\s+)?(-?[\d.]+)[ ,]+(-?[\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)", r["method"])
    if not box:
        bad(f"{names} is a picture or cannot be read here, so say where the number stands: method  read: x y w h  in pixels of that file" + ("; of a pdf  quote: \"its words\"" if any(f.lower().endswith(".pdf") for f in files) else ""))
        return 0
    x, y, w, h = (float(v) for v in box.groups()[1:])
    if w < 20 or h < 8:      # why: px; a figure smaller than this cannot be read
        bad(f"read: the box is {w:g} x {h:g} px, too small to hold a number that can be read")
    try:
        from PIL import Image
        sizes = [Image.open(f).size for f in files if not f.lower().endswith(".pdf")]
    except Exception:
        sizes = []
    if sizes and not any(0 <= x and 0 <= y and x + w <= s[0] and y + h <= s[1] for s in sizes):
        bad(f"read: the box lies outside {names}")
    return 1


def compare(old, book):
    """Differences with the approved copy: (needs the user, only to be told)."""
    ask, tell = [], []
    for i, o in old.items():
        r = book.get(i)
        if r is None:
            ask.append(f"{i} {o['part']}: removed (use status left_out)")
            continue
        for k in ("part", "value", "unit", "tol", "status", "shape", "check"):
            was, now = o.get(k, ""), r.get(k, "")
            if was == now or num(was) is not None and num(was) == num(now):
                continue
            filled = k == "check" and not was or o["status"] == "unknown" and r["status"] in ("sourced", "derived")
            (tell if filled else ask).append(f"{i} {r['part']}: {k} was '{was}', is now '{now}'")
    for i, r in book.items():
        if i not in old:
            (tell if r["status"] in ("sourced", "derived") else ask).append(f"{i} {r['part']}: new row, {r['status']}")
    return ask, tell


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("book"); ap.add_argument("sources"); ap.add_argument("--gate", action="store_true")
    ap.add_argument("--approved"); ap.add_argument("--parts-apart", action="store_true", help="gate.py checks parts.csv by itself")
    a = ap.parse_args()
    src, errors = read_sources(a.sources)
    rows = read_csv(a.book, COLS)
    if src and all(s["kind"] is None for s in src.values()):
        errors.append(f"sources.md: add the column kind (photo, drawing, text, scan, render, scale model, replica, ai, unsure): is it the subject, or a model of it?")
    if src and all(s["proves"] is None for s in src.values()):
        errors.append("sources.md: add the column proves (dimension, ratio, shape, colour, intent) to the table")
    if not rows:
        errors.append("book is empty")
    book, open_rows, notes = {}, [], []
    for r in rows:
        if not r["id"] or r["id"] in book:
            errors.append(f"{r['id'] or '?'}: id missing or duplicate")
        if r["id"] in src:
            errors.append(f"{r['id']}: same id as a source, rename one")
        book[r["id"]] = r

    def roots(i, path=()):
        """What a value finally rests on: ranks A/B/C, a soft status, or a problem text."""
        if i in path:
            return {f"circular derivation via {i}"}
        if i in src:
            return {f"source {i} is paid or preview only: not obtained"} if src[i]["locked"] else {src[i]["rank"]}
        r = book.get(i)
        if r is None:
            return {f"'{i}' is neither a source nor a row"}
        if r["status"] in ("assumed", "estimated", "designed"):
            return {r["status"]}
        if r["status"] not in STATUS:
            return {f"rests on row {i}, which is {r['status'] or 'empty'}"}
        out = {"analogue"} if r["status"] == "analogue" else set()
        for s in refs(r["source"]):
            out |= roots(s, path + (i,))
        return out

    traced, by_eye, typed, here = 0, 0, {}, os.path.dirname(os.path.abspath(a.sources))
    own = design(os.path.join(here, "brief.md"))
    for r in rows:
        i, st, how, cited = r["id"], r["status"], r["method"], refs(r["source"])
        bad = lambda t: errors.append(f"{i}: {t}")
        if r["shape"] not in ("yes", "no"):
            bad("shape must be yes or no")
        if st == "unknown":
            if r["shape"] != "no":
                open_rows.append(f"{i} {r['part']}")
            continue
        if st == "left_out":
            if not has("user", how):
                bad("left_out needs the approval of the user in method (user: their words)")
            continue
        if st not in STATUS:
            bad(f"status '{st}' does not exist")
            continue
        value = num(r["value"])
        if r["unit"] not in UNITS:
            bad(f"unit '{r['unit']}' is not one of {', '.join(sorted(UNITS))}")
        elif r["unit"] == "text":
            if not r["value"]:
                bad("no value")
        elif value is None:
            bad(f"value '{r['value']}' is not a plain number (use a decimal point; unit 'text' for non-dimensions)")
        elif value <= 0 and not r["check"].startswith(("origin:", "angle:", "tilt:", "gap:", "joint:", "courses:", "top:", "symmetry:")) and not re.match(r"manual:\s*[xyzs]\s+of\s", r["check"]):
            bad("a size must be above zero. A place may lie below it: say so in check, origin:Part:z or manual:z of Part")
        if r.get("tol") and (num(r["tol"]) or 0) <= 0:
            bad("tol must be a number above zero, in the unit of the row")
        elif r.get("tol") and value and st != "estimated" and not r["check"].startswith(("origin:", "top:", "symmetry:", "gap:", "angle:", "tilt:", "joint:", "courses:")):
            share = num(r["tol"]) / abs(value)
            if share >= 0.5:
                bad(f"tol is {share:.0%} of the value, so nothing is checked")
            elif share > 0.05:
                notes.append(f"{i} {r['part']}: wide tolerance, {share:.0%} of the value. Show it to the user")
        if r["shape"] == "yes" and r["unit"] != "text" and (not r["check"] or r["check"].startswith("manual:")):
            notes.append(f"{i} {r['part']}: no script measures this shape. Fill the check column, or show it to the user")

        named = re.findall(r"\bcamera:\s*([^\s;,]+)", how, re.I)
        for cam in dict.fromkeys(named + re.findall(r"[^\s;,:]+\.json", how)):
            path = os.path.join(os.path.dirname(os.path.abspath(a.book)), cam)
            try:
                c = read_json(path)
            except (OSError, ValueError):
                c = None
            if cam in named and not isinstance(c, dict):
                bad(f"{cam} does not exist or is no camera. After camera: comes the file solve_camera.py wrote")
            elif isinstance(c, dict) and ("matrix_world" in c or cam in named) and not c.get("trusted"):
                bad(f"{cam} is not trusted, so nothing can be measured with it. An offset does not repair it: solve it again, or use another photo")
        for f, what in re.findall(r"\brelief:\s*([^\s;,]+\.json)\s+([\w.@-]+)", how, re.I):      # height from two photos, relief.py
            try:
                got = read_json(os.path.join(os.path.dirname(os.path.abspath(a.book)), f))["relief"][what]
                h, m = abs(float(got["height_mm"])), float(got["margin_mm"])
            except (OSError, ValueError, KeyError, TypeError):
                bad(f"relief: {f} {what}: no such height. After relief: come the .json that relief.py wrote and the name in it")
                continue
            if value is None or r["unit"] not in LENGTH or abs(abs(value) * LENGTH[r["unit"]] * 1000 - h) > max(.05, m / 2):
                bad(f"relief.py measured {h:g} mm for {what}, not {r['value']} {r['unit']}")
            elif (num(r.get("tol")) or 0) * LENGTH[r["unit"]] * 1000 < m * .99:
                bad(f"tol must be {m:g} mm or more, the margin of relief.py")
            elif got.get("checked") != "yes":
                notes.append(f"{i} {r['part']}: height from two photos, which nothing checks. A third photo would")
        if st == "designed":
            if own is None:
                bad("designed is for an invented subject only, and brief.md does not say  design: own | user: <their words>. What exists has a size: find it, or let the user assume it")
            elif not has("user|parent|ratio|rule", how):
                bad("designed needs its ground in method: parent: <example>, ratio: <name in ratios.csv>, rule: <name in rules.csv>, or user: <their words>")
            continue
        if st == "assumed":
            if not has("user", how):
                bad("assumed needs the approval of the user in method (user: their words)")
            continue
        if not cited:
            bad("no source")
            continue
        for s, why in remade(src, cited):
            bad(f"{s} {why}")
        for s in blocked(src, cited, r["part"]):
            bad(f"this part is hidden or under construction on {s}: do not cite it here, find another image")
        base = roots(i)
        if st == "estimated":
            lost = [t for s in cited for t in roots(s) if len(t) > 1 and t not in STATUS]
            for t in lost:
                bad(t)
            if has("seller", how):      # a size from a shop page
                if not has("compared", how):
                    bad("a size from a seller needs 'compared: <photo or other size that agrees>' in method: it may be of the box, or of another version")
            elif not has("reference|camera|straightened|relief", how):
                bad("estimated needs 'reference: <object of known size in the photo and its size>' in method, or camera:, straightened: or relief: with the file. From a shop page: seller: and compared:")
            if not has("searched", how):
                bad("estimated needs 'searched: <where a published dimension was looked for>' in method")
            if not num(r.get("tol")) and r["unit"] != "count":
                bad("estimated needs a tol: how far off can it be?")
            continue
        soft = {"A", "B", "C", "assumed", "analogue", "estimated", "designed"}
        errors += [f"{i}: {b}" for b in sorted(base - soft)]
        if r["unit"] != "text" and st in ("sourced", "derived"):
            length, trace = r["unit"] in LENGTH, st == "derived" and TRACED.search(how)
            weak = [s for s in cited if s in src and src[s]["proves"] is not None
                    and not src[s]["proves"] & ({"dimension"} if length else {"dimension", "ratio", "shape"})]
            if trace and length:
                if not any(s in book or s in src and s not in weak for s in cited):
                    bad("a trace has no size of its own: also cite the row that sets the scale")
            elif weak:
                bad(f"{', '.join(weak)} shows no {'dimensions' if length else 'proportions'}. From an image alone the status is estimated")
        if st == "sourced":
            if any(s in book for s in cited):
                bad("based on another row, so status is derived")
            elif re.search(r"measured by (the )?user", how, re.I):
                if not has("user", how):
                    bad("measured by user needs their words too:  measured by user; user: \"nut 43 mm, with calipers\"")
                elif any(re.match(r"https?://", f, re.I) for s in cited if s in src for f in src[s]["files"]):
                    bad("measured by user, but its source is a web page. The user's own measurement is a source of its own: a row in sources.md, with their note or photo as file")
            elif a.gate and r["unit"] != "text" and value is not None:
                by_eye += proof(r, value, [s for s in cited if s in src], src, here, bad, notes, typed)
            if (r["shape"] == "yes" and r["unit"] != "text" and len({src[s]["url"] for s in cited if s in src}) < 2
                    and not has("searched", how) and not re.search(r"measured by (the )?user", how, re.I)):
                bad("only one source; add a second, or note in method where you looked (searched: ...)")
        for s in re.findall(r"\bsum:\s*([^;]+)", how, re.I):
            total, slack = calculate(re.sub(r"\bx\b", "*", s), r, book), 0
            for p in re.findall(r"[A-Za-z_]\w*", s):
                if p in book and num(book[p]["value"]) is not None and book[p]["unit"] in LENGTH and r["unit"] in LENGTH:
                    k = LENGTH[book[p]["unit"]] / LENGTH[r["unit"]]
                    slack += (num(book[p].get("tol")) or abs(num(book[p]["value"])) / 100) * k
            if total is None or value is None or r["unit"] not in LENGTH:
                bad(f"sum: {s.strip()}: write it with ids of rows that have a length, as  sum: pier * 2 + bay * 5")
            elif abs(total - value) > slack + (num(r.get("tol")) or abs(value) / 100):
                bad(f"sum: {s.strip()} makes {total:.4g} {r['unit']}, not {value:g}: one of these is wrong, or something between them is missing")
        if st == "derived":
            if TRACED.search(how):
                traced += 1
                if not has("searched", how):
                    bad("traced, but method does not say where a published dimension was searched (searched: ...)")
            else:
                got = calculate(how, r, book)
                if got is not None and value is not None and abs(got - value) > 0.005 * abs(value):
                    bad(f"'{how}' gives {got:.4g}, not {value:g}")
                if got is None and not re.search(r"\d\s*[-+*/x^]|[-+*/x^]\s*\d", how):
                    bad("derived needs a calculation in method; a size judged by eye from a photo is 'estimated'")
        if st == "analogue":
            if len(set(cited) & set(src)) < 2:
                bad("analogue needs two or more documented examples as source")
            for word, hint in (("comparable", "why these examples fit"), ("period|kin", "their dates; for animals kin: <related species>"),
                               ("searched", "where the part itself was looked for")):
                if not has(word, how):
                    bad(f"analogue, but method lacks '{word.split('|')[0]}: ...' ({hint})")
        if r["unit"] != "text" and "C" in base:
            bad("rests on a rank C source, which may not supply dimensions. Scaled from a photo? Then status is estimated")
        for k, word in (("analogue", "an analogue"), ("assumed", "an assumption"), ("estimated", "an estimate"), *(() if own else (("designed", "something invented"),))):
            if k in base and st != k:
                notes.append(f"{i} {r['part']}: rests on {word}")
    alike = {}      # parts with one name, read from images
    for r in rows:
        v, t = num(r["value"]), num(r.get("tol"))
        if v and r["unit"] in LENGTH and (r["status"] == "estimated" or r["status"] == "derived" and TRACED.search(r["method"])):
            alike.setdefault((re.sub(r"\d+", "", r["part"].lower()).strip(), r["unit"]), []).append((r["id"], v, min(abs(t or v / 100), abs(v) / 50), False))
    for (part, unit), rs in alike.items():
        for g in groups(rs):
            if differs(g):
                notes.append(f"{', '.join(k[0] for k in g)}: {part} {g[0][1]:g} to {g[-1][1]:g} {unit}: one size, read {len(g)} times? Then one row, {together(g):g}, with the readings in method")
    if typed:
        brief = os.path.join(here, "brief.md")
        said = [m for m in re.findall(r"^[\s>*_-]*typed:\s*([^|]+)\|\s*user:\s*(\S.*)$", text(brief) if os.path.exists(brief) else "", re.I | re.M)]
        seen = {s for m in said for s in re.findall(r"\w+", m[0])}
        for s, ids in typed.items():
            which = f"{len(ids)} numbers ({', '.join(ids[:6])}{' ...' if len(ids) > 6 else ''}) stand only in a text of {s} that was not fetched"
            if s in seen:
                notes.append(f"typed: {which}; the user has seen it")
            else:
                errors.append(f"{which}, so it proves only what was typed. Fetch it: fetch_image.py <address> sources/{s} --text. The site refuses, or it is the user's own note? "
                              f"Show the user the text and the address, then in brief.md:  typed: {s} | user: <their words>")
    if by_eye:
        notes.append(f"{by_eye} numbers were read from a drawing by eye (read: x y w h). Show those places to the user")
    if a.approved:
        ask, tell = compare({r["id"]: r for r in read_csv(a.approved, COLS)}, book)
        errors += [f"changed since the approval, show the user: {t}" for t in ask]
        notes += [f"since the approval: {t}" for t in tell]
    for tag, items in (("ERROR", errors), ("NOTE ", notes), ("OPEN ", open_rows)):
        for t in items:
            print(tag, t)
    n = lambda st: sum(r["status"] == st for r in rows)
    made_up = f", designed {n('designed')}" if own else ""
    print(f"published {n('sourced')}, calculated {n('derived') - traced}, traced {traced}, analogue {n('analogue')}, "
          f"estimated {n('estimated')}, assumed {n('assumed')}{made_up}, unknown {n('unknown')}, left out {n('left_out')}")
    soft = n("analogue") + n("estimated") + n("assumed")
    if rows and soft > len(rows) / 2:
        print("NOTE  more than half of the book is not proven: say so at the gate, passing checks will not mean accuracy")
    print(f"{len(rows)} rows, {len(errors)} errors, {len(open_rows)} shape-defining unknown")
    if a.gate and not a.parts_apart:      # the list of parts is judged before building, not when all is made
        folder = os.path.dirname(os.path.abspath(a.book))
        brief, parts = os.path.join(folder, "brief.md"), os.path.join(folder, "parts.csv")
        said = text(brief) if os.path.exists(brief) else ""
        if re.search(r"^\W*size\W+[ML]\b", said, re.I | re.M) and not re.search(r"skip:\s*parts", said, re.I):
            if not os.path.exists(parts):
                print("ERROR parts.csv is missing: size M and L list their parts before building, and which of them are bought. See bought-parts.md")
                return 1
            import subprocess
            sys.stdout.flush()
            if subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "check_parts.py"), parts, a.book, a.sources]).returncode:
                return 1
    return 1 if errors or (a.gate and open_rows) else 0


if __name__ == "__main__":
    sys.exit(main())
