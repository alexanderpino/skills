#!/usr/bin/env python3
"""Check the inventory of parts and features: size M and L.

usage: check_parts.py parts.csv measurements.csv sources.md [--final]
Before building: every component has two or more shape-defining dimensions and every feature a photo.
The column product says which bought part it is, product_src its own sources; see bought-parts.md:
  Acme T-200 | like Acme T-200     sources that prove its shape, and two rows in the book about this part that rest on them
  standard: M3 DIN 7985            one source      |  minor: <why>   not worth a search; never for a key part of brief.md
  own | empty                      made for this subject          |  unknown   with in note  searched: <where, words>, <where, words>
The column moves says whether it can be set in more than one way (seat, steering wheel, mirror, headrest, bridge saddle):
  fixed: <why>                     |  adjustable: <what, how far>; set: <the setting that is built>; p1: <its setting there>; p4: ...
                                   each photo of seen_in by name, because two photos can show one part in two settings
Something cannot be had? Keep the type, and in note  gap: <what>; searched: ...  It then is a question for the user.
--final: no feature is still open, and every deviation is explained, every gap answered by the user. Exit 1 on errors.
"""
import argparse, fnmatch, os, re, sys

from common import blocked, num, read_csv, read_sources, refs, remade, text

COLS = ["component", "feature", "count", "seen_in", "object", "state", "note", "product"]
STATES = ("open", "matched", "differs", "left_out")
# Words for what is nearly always bought; such a row must say which one it is. en, nl, de; singular, words and endings are matched below.
# It only reminds: anything else that is for sale belongs in the column too.
BOUGHT = set("""screw bolt nut washer rivet tuner machinehead saddle tailpiece tremolo pickup knob switch jack ferrule tyre tire rim hubcap steering mirror
headlight taillight lamp bulb wiper pedal hinge handle doorhandle lock latch tap faucet valve bearing caster castor plug socket sprocket speaker gauge exhaust radiator
schroef bout moer sluitring stemmechaniek stemsleutel knop schakelaar band velg stuur spiegel koplamp achterlicht ruitenwisser pedaal scharnier deurkruk slot kraan lager
zwenkwiel stekker stopcontact luidspreker uitlaat radiator schraube mutter mechanik reifen felge lenkrad scheinwerfer scharnier turgriff stecker steckdose auspuff""".split())
PHRASES = ("machine head", "tuning machine", "tuning peg", "steering wheel", "door handle", "strap button", "guitar bridge", "brake disc", "light switch")
# What its user can set; such a row must say so. Only a reminder too, like BOUGHT.
ADJUST = set("""seat backrest headrest armrest footrest recliner steering mirror visor handlebar saddle tremolo sunshade louver louvre
stoel rugleuning hoofdsteun armleuning stuur spiegel zonneklep zadel sitz lehne kopfstutze armlehne lenkrad spiegel sattel""".split())
KNOWN = ("sourced", "derived", "analogue", "estimated", "assumed", "designed")


def is_bought(words, known=BOUGHT, phrases=PHRASES):
    """The word that gives it away, also in the plural."""
    low = words.lower().replace("ü", "u")
    hit = next((p for p in phrases if re.search(p + r"s?\b", low)), None)
    if hit:
        return hit
    for w in re.findall(r"[a-zäöß]+", low):
        for q in (w, w[:-1] if w.endswith(("s", "n")) else w, w[:-2] if w.endswith(("es", "en")) else w):
            for v in (q, q[:-1] if len(q) > 3 and q[-1] == q[-2] else q, q[:-1] + "f" if q.endswith("v") else q, q + "e"):
                if v in known:
                    return w
    return None


def about(b, r):
    """Is this row of the book about this feature?"""
    comp, _, rest = b["part"].partition("/")
    words = [w[:max(4, len(w) - 2)] for w in re.findall(r"[a-zäöüß]{3,}", r["feature"].lower())]
    mark = r["object"].split("*")[0]
    return comp == r["component"] and any(w in rest.lower() for w in words) or len(mark) > 2 and mark in b.get("check", "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("parts"); ap.add_argument("book"); ap.add_argument("sources"); ap.add_argument("--final", action="store_true"); ap.add_argument("--brief")
    a = ap.parse_args()
    src, errors = read_sources(a.sources)
    rows, book = read_csv(a.parts, COLS), read_csv(a.book, ["part", "value", "status", "shape"])
    if not rows:
        errors.append("inventory is empty")
    tally, settable = {}, []
    groups = {k: [] for k in ("identified", "like", "standard", "gap", "unknown", "minor", "own, though such parts are usually bought")}
    by = {b["id"]: b for b in book if b.get("id")}

    def roots(i, path=()):
        """Sources a row rests on, also through other rows."""
        out = set()
        for x in refs(by[i].get("source", "")) if i in by and i not in path else ():
            out |= roots(x, path + (i,)) if x in by and x not in src else {x}
        return out
    brief = a.brief or os.path.join(os.path.dirname(os.path.abspath(a.parts)), "brief.md")
    keys = re.search(r"^#+\s*key parts\s*$(.*?)(?=^#|\Z)", text(brief), re.I | re.M | re.S) if os.path.exists(brief) else None
    keys = re.findall(r"^\s*[-*]\s*`?([\w.]+)", keys[1], re.M) if keys else []
    for r in rows:
        name, st = f"{r['component']}/{r['feature']}", r["state"]
        tally.setdefault(r["component"], dict.fromkeys(STATES, 0))
        if st not in STATES:
            errors.append(f"{name}: state must be one of {', '.join(STATES)}")
            continue
        tally[r["component"]][st] += 1
        if not r["count"].isdigit() or int(r["count"]) < 1:
            errors.append(f"{name}: count must be a whole number")
        seen = refs(r["seen_in"])
        if not seen or any(s not in src for s in seen):
            errors.append(f"{name}: seen_in must name sources from sources.md")
        for s, why in remade(src, seen):
            errors.append(f"{name}: {s} {why}")
        for s in blocked(src, seen, name):
            errors.append(f"{name}: hidden or under construction on {s}, leave it out of seen_in and find another photo")
        if st != "left_out" and not r["object"]:
            errors.append(f"{name}: no object pattern, so the model cannot be checked")
        if st in ("differs", "left_out") and not r["note"]:
            errors.append(f"{name}: {st} needs a note")
        moves = r.get("moves", "")
        turns = moves.partition(":")[0].strip().lower()
        word = is_bought(r["feature"], ADJUST, ())
        if st == "left_out":
            pass
        elif turns == "adjustable":
            told = {k.strip().lower(): v.strip() for k, _, v in (p.partition(":") for p in moves.split(";"))}
            if not re.search(r"\d", told.get("adjustable", "")):
                errors.append(f"{name}: adjustable: <what moves, and how far, such as tilts 0 to 40 deg>")
            if not told.get("set"):
                errors.append(f"{name}: adjustable, but which setting is built? moves:  set: <setting>")
            lost = [s for s in seen if not told.get(s.lower())]
            if len(seen) > 1 and lost:
                errors.append(f"{name}: adjustable, so say how it stands on each photo: {'; '.join(s + ': <setting>' for s in lost)}. A difference between two photos can be the setting, not the shape")
            settable.append(f"{name} ({told.get('set', '?')})")
        elif turns == "fixed":
            if word and not moves.partition(":")[2].strip():
                errors.append(f"{name}: fixed: <how you know>")
        elif moves or word:
            errors.append(f"{name}: {f'{word!r} can usually be set by its user' if word else f'moves is {moves!r}'}. Fill the column moves:  adjustable: <what, how far>; set: <setting built>; <photo>: <its setting>  or  fixed: <how you know>")
        what, own_src, note = r["product"], refs(r.get("product_src", "")), r["note"].lower()
        kind = what.partition(":")[0].strip().lower()
        gap = re.search(r"gap:\s*([^;]+)", r["note"], re.I)
        looked = re.search(r"searched:\s*([^;]+(?:;(?!\s*(?:gap|user):)[^;]+)*)", r["note"], re.I)
        looked = [w for w in re.split(r"[,;]| and ", looked[1]) if len(w.strip()) > 3] if looked else []
        need = "searched: <two or more searches: where, with which words>"
        if st == "left_out":
            pass
        elif not what or kind == "own":
            word = is_bought(f"{r['component']} {r['feature']}")
            if word and not (kind == "own" and r["note"]):
                errors.append(f"{name}: '{word}' is nearly always bought. Fill product: maker and type, like <maker type>, standard: <number and size>, minor: <why>, unknown; or own, with in note how you know it was made for this subject")
            if word and kind == "own":
                groups["own, though such parts are usually bought"].append(name)
        elif kind == "minor":
            if not what.partition(":")[2].strip():
                errors.append(f"{name}: minor: <why it is not worth a search: a few pixels at the closest view, hidden, background>")
            for k in keys:
                if fnmatch.fnmatchcase(k, r["object"]):
                    errors.append(f"{name}: {k} is a key part in brief.md, so it is not minor")
            groups["minor"].append(name)
        elif kind == "standard":
            if not re.search(r"\d", what) or not own_src or any(x not in src for x in own_src):
                errors.append(f"{name}: standard: <number and size, such as M3 DIN 7985>, with one source in product_src")
            groups["standard"].append(name)
        elif kind == "unknown":
            if len(looked) < 2:
                errors.append(f"{name}: product unknown needs in note  {need}")
            groups["unknown"].append(name)
        else:
            like = kind.startswith("like ")
            groups["like" if like else "identified"].append(f"{name} ({what})")
            if like and not r["note"]:
                errors.append(f"{name}: {what}: note says what differs on the photo")
            if any(x not in src for x in own_src) or not own_src and not gap:
                errors.append(f"{name}: {what} needs product_src: sources of the loose part itself, from sources.md. Not to be had? Keep the type, and write in note  gap: <what is missing>; {need}")
                continue
            errors += [f"{name}: {x} {why}" for x, why in remade(src, own_src)]
            proves = set().union(*(src[x]["proves"] or set() for x in own_src)) if own_src else set()
            mine = [b for b in book if b["shape"] == "yes" and b["status"] in KNOWN and num(b["value"]) and about(b, r) and set(own_src) & roots(b["id"])]
            miss = [t for t, bad in (("shape: photos or a drawing of the loose part", "shape" not in proves), (f"sizes: {len(mine)} of 2 shape-defining rows in the book that are about this part (part: {name}...) and rest on {', '.join(own_src) or 'its own source'}", len(mine) < 2)) if bad]
            if miss and not (gap and len(looked) > 1):
                errors.append(f"{name}: {what}: not enough of its own. Missing: {'; '.join(miss)}. Look further, or write in note  gap: <what is missing>; {need}")
            elif miss:
                groups["gap"].append(f"{name} ({what}): {gap[1].strip()}")
                if a.final and "user:" not in note:
                    errors.append(f"{name}: gap not settled: {gap[1].strip()}. Ask the user once for all gaps together, and put the answer in note:  user: <their words>")
        if a.final and st == "open":
            errors.append(f"{name}: still open")
    for c in tally:
        own = [b for b in book if b["part"].startswith(c + "/") and b["shape"] == "yes" and b["status"] in KNOWN and num(b["value"])]
        if len(own) < 2:
            errors.append(f"{c}: only {len(own)} shape-defining dimensions of its own in the measurement book. Their column part must begin with {c}/, such as {c}/width")
    for c in sorted({b["part"].split("/")[0] for b in book if "/" in b["part"]} - set(tally)):
        errors.append(f"{c}: in the measurement book, but without a feature inventory. What stands before / in the column part is the component")
    for e in errors:
        print("ERROR", e)
    for c, t in tally.items():
        print(f"{c}: " + ", ".join(f"{v} {k}" for k, v in t.items() if v))
    for k, v in groups.items():
        if v:
            print(f"BOUGHT {k}: {len(v)}: " + "; ".join(v[:12]) + (" ..." if len(v) > 12 else ""))
    if settable:
        print(f"ADJUSTABLE {len(settable)}, built as: " + "; ".join(settable[:12]) + (" ..." if len(settable) > 12 else ""))
    print(f"RESULT {len(tally)} components, {len(rows)} features, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
