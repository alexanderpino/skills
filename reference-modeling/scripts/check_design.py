#!/usr/bin/env python3
"""Is an invented subject made of real ones? The whole is new, every part has a parent. See references/invented.md.

usage: check_design.py folder [--gate]        folder holds brief.md, sources.md, measurements.csv and the tables below
Without --gate what is not there yet is OPEN, with it an error. Exit 1 on errors.
brief.md       design: own | user: <their words that it may be invented>
               where: ... / who: ... / built: 1871 / of: ... / for: ...        the story, one line each
               silhouette: B | user: <their words>                            chosen from silhouettes/A.png, B.png, C.png: white on black
examples.csv   example,name,place,built,material,differs,sources
               five real ones or more; differs: in what it is unlike the others; sources: ids, among them a photo (a drawing for what is gone) and a text with sizes
sizes.csv      example,size,value,unit,source        size: the id of the row in measurements.csv that means the same thing. The number stands in the saved source
ratios.csv     ratio,over,under,deviate              over and under: such ids. The design stays between the smallest and largest example (5% room),
               or deviate says  user: <their words>
parents.csv    part,parents,taken,changed,why        part: component of parts.csv, or an object of the scene. parents: examples, or  user: <their words>
rules.csv      rule,kind,check,source,why            kind: stands, works, people, time or place. check: a comparison of ids and built, lengths in metres:
               wall_base >= 0.12 * base_d            two sides or more with < <= > >= and + - * /
"""
import argparse, ast, operator, os, re, sys

from common import LENGTH, blocked, copies, design, has, num, picture_of, read_csv, read_sources, refs, stated, words_of

KINDS = ("stands", "works", "people", "time", "place")
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
CMP = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b + 1e-9, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b - 1e-9}


def judge(rule, names):
    """(holds, the numbers of each side) of a comparison; ValueError with what is wrong in it."""
    def ev(n):
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise ValueError(f"{n.id} is no row of the book with a number")
            used.add(n.id)
            return names[n.id]
        raise ValueError("only ids, numbers, + - * / and < <= > >=")
    used = set()
    try:
        t = ast.parse(rule, mode="eval").body
    except SyntaxError:
        raise ValueError("cannot be read")
    if not isinstance(t, ast.Compare) or any(type(o) not in CMP for o in t.ops):
        raise ValueError("is no comparison with < <= > or >=")
    try:
        v = [ev(n) for n in [t.left, *t.comparators]]
    except ZeroDivisionError:
        raise ValueError("divides by zero")
    if not used:
        raise ValueError("names nothing of the design")
    return all(CMP[type(o)](a, b) for o, a, b in zip(t.ops, v, v[1:])), " / ".join(f"{x:.4g}" for x in v)


def shape(path):
    """A silhouette on a grid of its own height, standing in the middle."""
    import cv2
    import numpy as np
    m = cv2.imread(path, 0)
    if m is None:
        return None
    m = m > 127
    if not .005 < m.mean() < .9:
        return None
    y, x = np.nonzero(m)
    m = m[y.min():y.max() + 1, x.min():x.max() + 1].astype(np.uint8) * 255
    k = 200 / m.shape[0]
    m = cv2.resize(m, (max(1, round(m.shape[1] * k)), 200), interpolation=cv2.INTER_AREA) > 127
    out = np.zeros((200, 1600), bool)
    w = min(m.shape[1], 1600)
    out[:, 800 - w // 2:800 - w // 2 + w] = m[:, :w]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("folder"); ap.add_argument("--gate", action="store_true")
    a = ap.parse_args()
    at = lambda f: os.path.join(a.folder, f)
    errors, later, notes = [], [], []
    bad, open_ = errors.append, (errors if a.gate else later).append
    d = design(at("brief.md"))
    if d is None:
        sys.exit("refused: brief.md has no line  design: own | user: <their words>. A subject that exists is built from its own sources, and its parts are not mixed (analogues.md)")
    if not os.path.exists(at("sources.md")):
        sys.exit("sources.md is missing: the real ones are sources")
    src, wrong = read_sources(at("sources.md"))
    errors += wrong

    def table(name, cols):
        if not os.path.exists(at(name)):
            open_(f"{name} is missing: columns {', '.join(cols)}")
            return []
        return read_csv(at(name), cols)
    # ---- the story
    for k in ("where", "who", "built", "of", "for"):
        if len(d.get(k, "").split()) < (1 if k in ("built", "of") else 3):
            open_(f"story: {k}: {dict(where='on what, in which sea, climate and country', who='who had it built, and with what means', built='the year', of='of which material', **{'for': 'what it has to do there'})[k]}? One line in brief.md")
    built = num(re.sub(r"\D.*", "", d.get("built", "")))
    if d.get("built") and built is None:
        bad("story: built: needs a year in figures")
    # ---- the real ones
    ex, seen = {}, {}
    for r in table("examples.csv", ["example", "name", "place", "built", "material", "differs", "sources"]):
        i = r["example"]
        if not i or i in ex:
            bad(f"examples.csv: {i or '?'}: id missing or duplicate")
        ex[i] = r
        ids = refs(r["sources"])
        lost = [s for s in ids if s not in src]
        if lost:
            bad(f"{i}: {', '.join(lost)}: not in sources.md")
        seen_as = {(src[s]["kind"] or ("",))[0] for s in ids if s in src and picture_of(s, src, a.folder)[0]} & {"photo", "drawing", "scan"}
        if not seen_as:
            open_(f"{i} {r['name']}: no picture of it on disk among its sources. fetch_image.py saves one")
        elif "photo" not in seen_as:
            notes.append(f"{i} {r['name']} is known from a drawing only; for one that still stands, find a photo")
        if num(re.sub(r"\D.*", "", r["built"])) is None:
            bad(f"{i} {r['name']}: built: the year in figures")
        if len(r["differs"].split()) < 2:
            bad(f"{i} {r['name']}: differs: in what is it unlike the others? They were chosen for that")
        elif r["differs"].lower() in seen:
            bad(f"{i} differs from the others just as {seen[r['differs'].lower()]} does. Look for one that is really different")
        seen[r["differs"].lower()] = i
    if len(ex) < 5:
        open_(f"{len(ex)} real examples; five or more, chosen to differ")
    elif len({r["place"].lower() for r in ex.values()}) < 3 or len({r["material"].lower() for r in ex.values()}) < 2:
        bad("the examples are of one kind: at least three places and two materials, else the design is their average")
    # ---- the book
    book = {r["id"]: r for r in read_csv(at("measurements.csv"), ["id", "value", "unit", "status"])} if os.path.exists(at("measurements.csv")) else {}
    if not book:
        open_("measurements.csv is missing or empty")
    size = {i: num(r["value"]) * LENGTH.get(r["unit"], 1) for i, r in book.items() if num(r["value"]) is not None and r["unit"] != "text" and r["status"] not in ("unknown", "left_out")}
    # ---- their sizes
    real = {}
    for r in table("sizes.csv", ["example", "size", "value", "unit", "source"]):
        who, v = f"sizes.csv: {r['example']} {r['size']}", num(r["value"])
        if r["example"] not in ex:
            bad(f"{who}: no such example"); continue
        if r["size"] not in book:
            (bad if book else open_)(f"{who}: no row {r['size']} in the book to compare it with"); continue
        if v is None or v <= 0 or r["unit"] not in LENGTH and r["unit"] not in ("count", "ratio", "deg"):
            bad(f"{who}: value and unit"); continue
        ids = refs(r["source"])
        if not ids or any(s not in src for s in ids):
            bad(f"{who}: its source is not in sources.md"); continue
        if not any("dimension" in (src[s]["proves"] or ()) for s in ids):
            bad(f"{who}: {', '.join(ids)} states no sizes (proves: dimension)"); continue
        texts = [t for s in ids for f in copies(s, src, a.folder) if (t := words_of(f)) is not None]
        if not texts and not any(copies(s, src, a.folder) for s in ids):
            open_(f"{who}: no copy of {', '.join(ids)} on disk, so nobody can check it. fetch_image.py <address> sources/{ids[0]} --text")
        elif texts and not any(stated(v, r["unit"], t) for t in texts):
            bad(f"{who}: {v:g} {r['unit']} does not stand in the copy of {', '.join(ids)}")
        real.setdefault(r["size"], {})[r["example"]] = v * LENGTH.get(r["unit"], 1)
    # ---- proportions
    n = 0
    for r in table("ratios.csv", ["ratio", "over", "under", "deviate"]):
        o, u = r["over"], r["under"]
        if o not in book or u not in book:
            (bad if book else open_)(f"ratio {r['ratio']}: {o if o not in book else u} is no row of the book"); continue
        both = {e: real[o][e] / real[u][e] for e in real.get(o, {}) if e in real.get(u, {})}
        if len(both) < 3:
            open_(f"ratio {r['ratio']}: both sizes are known of {len(both)} examples; three or more, else there is no range"); continue
        if o not in size or u not in size:
            open_(f"ratio {r['ratio']}: {o if o not in size else u} has no value yet"); continue
        n += 1
        v, lo, hi = size[o] / size[u], min(both, key=both.get), max(both, key=both.get)
        t = f"ratio {r['ratio']}: {v:.3g}; the examples go from {both[lo]:.3g} ({ex[lo]['name']}) to {both[hi]:.3g} ({ex[hi]['name']})"
        if both[lo] * .95 <= v <= both[hi] * 1.05:
            notes.append(t)
        elif has("user", r["deviate"]):
            notes.append(t + f". Outside it on purpose: {r['deviate']}")
        else:
            bad(t + ". Bring it back, or let the user choose it:  deviate: user: <their words>")
    if n < 3 and os.path.exists(at("ratios.csv")):
        open_(f"{n} proportions compared; three or more, those that make the outline first")
    # ---- a parent for every part
    parts, inv = {}, sorted({r["component"] for r in read_csv(at("parts.csv"), ["component", "state"]) if r["state"] != "left_out"}) if os.path.exists(at("parts.csv")) else []
    used, straight = {}, []
    for r in table("parents.csv", ["part", "parents", "taken", "changed", "why"]):
        p = r["part"]
        if not p or p in parts:
            bad(f"parents.csv: {p or '?'}: part missing or twice")
        parts[p] = r
        if has("user", r["parents"]):
            continue
        ids = refs(r["parents"])
        if not ids:
            open_(f"{p}: no parent. Which real one is it taken from? Nobody's but the user's own idea does without:  user: <their words>"); continue
        lost = [e for e in ids if e not in ex]
        if lost:
            bad(f"{p}: {', '.join(lost)}: not in examples.csv"); continue
        if len(r["taken"].split()) < 3:
            bad(f"{p}: taken: what exactly, so that it can be laid beside the photo? Not 'the style'")
        if not r["changed"]:
            bad(f"{p}: changed: what is different here, or  nothing")
        if len(r["why"].split()) < 3:
            bad(f"{p}: why does it fit this place, time and use?")
        for e in ids:
            used.setdefault(e, []).append(p)
            y = num(re.sub(r"\D.*", "", ex[e]["built"]))
            if built and y and y > built + 10 and not has("earlier", r["why"]):
                bad(f"{p}: its parent {ex[e]['name']} is of {y:.0f}, later than the story ({built:.0f}). Take an older one, or say in why  earlier: <where this was already done>")
            shut = blocked(src, refs(ex[e]["sources"]), p)
            if shut:
                notes.append(f"{p}: is hidden on {', '.join(shut)}")
        if len(ids) == 1 and r["changed"].lower().startswith(("nothing", "no ", "none")):
            straight.append(p)
    lost = [p for p in inv if p not in parts]
    if lost:
        open_(f"{', '.join(lost[:8])}{' ...' if len(lost) > 8 else ''}: in parts.csv, without a row in parents.csv")
    if parts and len(parts) < 5:
        open_(f"{len(parts)} parts have a parent; take the thing apart further, five or more")
    if len(parts) >= 5:
        for e, ps in used.items():
            if len(ps) > .4 * len(parts):
                bad(f"{ex[e]['name']} is parent of {len(ps)} of {len(parts)} parts: that is a copy of it with other trimmings. At most 40%")
        if len(used) < 3 and used:
            bad(f"all parts come from {len(used)} example{'s' if len(used) > 1 else ''}; three or more")
        if len(straight) > len(parts) / 4:
            bad(f"{len(straight)} parts are taken over unchanged ({', '.join(straight[:5])}). Made for another place, size and year they would not be the same")
        idle = [ex[e]["name"] for e in ex if e not in used]
        if idle:
            notes.append(f"no part comes from {', '.join(idle)}")
    # ---- what makes it stand and work
    kinds = {}
    for r in table("rules.csv", ["rule", "kind", "check", "source", "why"]):
        if r["kind"] not in KINDS:
            bad(f"rule {r['rule']}: kind is one of {', '.join(KINDS)}"); continue
        kinds.setdefault(r["kind"], []).append(r["rule"])
        ids = refs(r["source"])
        if not ids or any(s not in src for s in ids):
            bad(f"rule {r['rule']}: by which source? An id of sources.md. A rule from memory is what this list is there to prevent")
        try:
            ok, nums = judge(r["check"], {**size, **({"built": built} if built else {})})
        except ValueError as e:
            (open_ if "no row of the book" in str(e) else bad)(f"rule {r['rule']}: {r['check']}: {e}"); continue
        if ok:
            notes.append(f"rule {r['rule']}: holds, {nums}")
        else:
            bad(f"rule {r['rule']}: {r['check']} does not hold: {nums}. {r['why']}")
    if os.path.exists(at("rules.csv")):
        gone = [k for k in KINDS if k not in kinds]
        if gone:
            open_(f"rules.csv: no rule of the kind {', '.join(gone)}")
        if len(kinds.get("people", ())) < 3:
            open_("rules.csv: three sizes or more that belong to people: a door, a step, a railing. They tell the eye how large it is")
    # ---- the outline that was chosen
    have = [f for f in ("A", "B", "C", "D", "E") if os.path.exists(at(f"silhouettes/{f}.png"))]
    if len(have) < 3:
        open_("silhouettes/A.png, B.png, C.png: three outlines, white on black, for the user to choose from before any detail")
    else:
        s = {f: shape(at(f"silhouettes/{f}.png")) for f in have}
        for f, m in s.items():
            if m is None:
                bad(f"silhouettes/{f}.png: no white shape on black")
        for i, f in enumerate(have):
            for g in have[:i]:
                if s[f] is not None and s[g] is not None:
                    same = (s[f] & s[g]).sum() / (s[f] | s[g]).sum()
                    if same > .88:      # why: two towers of one height whose width differs by a tenth overlap for some 90%
                        bad(f"silhouettes {g} and {f} are the same for {same:.0%}: no choice. Differ in slenderness, steps, crown, what stands beside it")
    if not d.get("silhouette"):
        open_("brief.md:  silhouette: B | user: <their words>")
    elif d["silhouette"] not in have:
        bad(f"silhouette: {d['silhouette']}: there is no silhouettes/{d['silhouette']}.png")
    for tag, items in (("ERROR", errors), ("OPEN ", later), ("NOTE ", notes)):
        for t in items:
            print(tag, t)
    print(f"RESULT {len(ex)} examples, {len(parts)} parts with a parent, {n} proportions, {sum(map(len, kinds.values()))} rules; {len(errors)} errors, {len(later)} open. No script sees whether it is beautiful, or one whole: look, and ask the user")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
