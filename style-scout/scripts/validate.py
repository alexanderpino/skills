"""Checks a board: first its structure, then its content. Returns readable problems, never a traceback."""
import difflib
import json
import math
import re
from pathlib import Path

from common import CLAMP, HEX, SIZE, TRACKING, contrast, slug, totals
from schema import (ASPECTS, BOARD, BRIEF, CONCEPT, DEVELOP, DIGITAL, IOS_STYLES, NEED_ASPECTS, NEED_COUNT, NEED_PROOF, NEED_STUDIES, OTHER_DIRECTION, PAIRS, PLATFORMS, PRIOR,
                    PURPOSES, REFERENCE, ROLES, ROWS, SCALE_KINDS, STUDY_KINDS, aspect_key)

IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")
FONTS = (".woff2", ".woff", ".ttf", ".otf")


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fits(value, kind):
    if kind == "text":
        return isinstance(value, str) and value.strip() != ""
    if kind == "number":
        return is_number(value)
    if kind == "true/false":
        return isinstance(value, bool)
    if kind == "list of text":
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if kind == "list of numbers":
        return isinstance(value, list) and all(is_number(v) for v in value)
    if kind == "list":
        return isinstance(value, list)
    if kind == "object":
        return isinstance(value, dict)
    return isinstance(value, str) and bool(HEX.match(value))


PLACEHOLDERS = {"Direction name", "The reason", "Strongest sign", "Second sign", "Third sign", "Fourth sign", "Fifth sign", "Where it is visible", "What we take from it", "What we leave", "What this image proves", "Why this face"}


class Checker:
    def __init__(self, board, root):
        self.board, self.root, self.errors, self.warnings = board, Path(root).resolve(), [], []

    def err(self, where, text):
        self.errors.append(f"{where}: {text}")

    def warn(self, where, text):
        self.warnings.append(f"{where}: {text}")

    # ---- structure

    def obj(self, value, fields, where, required=()):
        if not isinstance(value, dict):
            self.err(where, f"expected an object, got {value!r:.40}")
            return False
        for key in required:
            if key not in value:
                self.err(where, f"missing '{key}'")
        for key, v in value.items():
            if key not in fields:
                self.err(where, f"unknown field '{key}'; known: {', '.join(fields)}")
            elif not fits(v, fields[key]):
                self.err(f"{where}.{key}", f"expected {fields[key]}, got {v!r:.50}")
        return True

    def structure(self):
        b = self.board
        if not self.obj(b, BOARD, "board", ("title", "brief", "prior", "prior_written", "directions", "references")):
            return
        if isinstance(b.get("brief"), dict):
            self.obj(b["brief"], BRIEF, "brief", ("request", "purpose", "stage", "audience"))
        for key, fields, required in (("prior", PRIOR, ("guess", "verdict")), ("references", REFERENCE, ("id", "title", "takeaway", "read"))):
            for n, row in enumerate(b.get(key) if isinstance(b.get(key), list) else []):
                self.obj(row, fields, f"{key}[{n}]", required)
        for n, d in enumerate(b.get("directions") if isinstance(b.get("directions"), list) else []):
            where = f"directions[{n}]"
            if not isinstance(d, dict):
                self.err(where, "expected an object")
                continue
            for key in ("name", "idea"):
                if key not in d:
                    self.err(where, f"missing '{key}'")
            for key, v in d.items():
                if key in ROWS:
                    fields, required = ROWS[key]
                    if not isinstance(v, list):
                        self.err(f"{where}.{key}", "expected a list")
                        continue
                    for k, row in enumerate(v):
                        self.obj(row, {**fields, "basis": "list of text"}, f"{where}.{key}[{k}]", required)
                elif key in OTHER_DIRECTION:
                    if not fits(v, OTHER_DIRECTION[key]):
                        self.err(f"{where}.{key}", f"expected {OTHER_DIRECTION[key]}, got {v!r:.50}")
                else:
                    self.err(where, f"unknown part '{key}'")
            self.plan_structure(d.get("plan"), d, f"{where}.plan")
            for k, other in enumerate(d.get("other_plans") if isinstance(d.get("other_plans"), list) else []):
                if isinstance(other, dict):
                    self.plan_structure(other, {}, f"{where}.other_plans[{k}]", named=True)
                else:
                    self.err(f"{where}.other_plans[{k}]", "expected an object")

    def plan_structure(self, plan, d, p, named=False):
        where = p.rsplit(".", 1)[0]
        if isinstance(plan, dict):
            self.obj(plan, {"name": "text", "width": "number", "depth": "number", "height": "number", "items": "list", "openings": "list", "points": "list", "view_from": "text", "floor": "colour like #A1B2C3"}, p, ("name", "items") if named else ("width", "depth", "items", "openings"))
            specs = {"items": ({"name": "text", "x": "number", "y": "number", "w": "number", "d": "number", "h": "number", "hex": "colour like #A1B2C3", "flat": "true/false", "tucked": "true/false", "seats": "number", "clear": "object"}, ("name", "x", "y", "w", "d")),
                     "openings": ({"kind": "text", "wall": "text", "at": "number", "size": "number", "sill": "number", "top": "number"}, ("kind", "wall", "at", "size")),
                     "points": ({"n": "number", "kind": "text", "name": "text", "x": "number", "y": "number"}, ("kind", "x", "y"))}
            for key, (fields, required) in specs.items():
                for k, row in enumerate(plan.get(key) if isinstance(plan.get(key), list) else []):
                    self.obj(row, fields, f"{p}.{key}[{k}]", required)
        for n, wall in enumerate(d.get("walls") if isinstance(d.get("walls"), list) else []):
            p = f"{where}.walls[{n}]"
            if self.obj(wall, {"name": "text", "side": "text", "width": "number", "height": "number", "hex": "colour like #A1B2C3", "items": "list", "note": "text"}, p, ("name", "width", "height", "items")):
                for k, row in enumerate(wall.get("items") if isinstance(wall.get("items"), list) else []):
                    self.obj(row, {"name": "text", "x": "number", "y": "number", "w": "number", "h": "number", "hex": "colour like #A1B2C3", "round": "true/false", "label": "true/false", "buy": "text", "have": "true/false"}, f"{p}.items[{k}]", ("name", "x", "y", "w", "h"))

    # ---- content

    def file(self, name, kinds, where):
        path = (self.root / name).resolve()
        if self.root not in path.parents:
            self.err(where, f"{name} is outside the board's folder")
        elif path.suffix.lower() not in kinds:
            self.err(where, f"{name} is not one of {', '.join(kinds)}")
        elif not path.is_file():
            self.err(where, f"file not found: {name}")
        else:
            return path

    def unique(self, rows, field, where):
        seen = {}
        for r in rows:
            s = slug(r.get(field, ""))
            if s in seen:
                self.err(where, f"'{r.get(field)}' and '{seen[s]}' get the same technical name '{s}'; rename one")
            seen[s] = r.get(field)

    def basis(self, item, where, need_source=False):
        basis = item.get("basis", [])
        if not basis:
            self.err(where, "no basis; give reference ids or 'inferred'")
        elif need_source and basis == ["inferred"]:
            self.err(where, "this verdict needs a source; if nothing was found use the verdict 'not found'")
        for b in basis:
            if b != "inferred" and b not in self.refs:
                self.err(where, f"unknown source '{b}'")
            self.used.add(b)

    def content(self):
        b, brief = self.board, self.board["brief"]
        self.refs, self.used = {}, set()
        purpose, stage = brief["purpose"], brief["stage"]
        if purpose not in PURPOSES:
            self.err("brief.purpose", f"must be one of {', '.join(PURPOSES)}; it decides content and tone")
            return
        if stage not in ("concept", "develop"):
            self.err("brief.stage", "must be 'concept' or 'develop'")
            return
        if b.get("lang") and not re.match(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$", b["lang"]):
            self.err("lang", "use a language code such as nl or en")
        if purpose == "website" and not brief.get("action"):
            self.err("brief.action", "name the one action the site must lead to, and how (form, phone, order)")
        if purpose == "app" and not brief.get("platforms"):
            self.err("brief.platforms", "list the platforms: ios, android, web, desktop")
        for p in brief.get("platforms", []):
            if p not in PLATFORMS:
                self.err("brief.platforms", f"'{p}' must be one of {', '.join(PLATFORMS)}")
        if brief.get("mode", "light") not in ("light", "dark"):
            self.err("brief.mode", "must be light or dark")
        if not re.match(r"^[^\s<>&\"']{1,4}$", brief.get("currency", "€")):
            self.err("brief.currency", "use a sign or a three-letter code")
        if brief.get("use", "wear") not in ("wear", "draw"):
            self.err("brief.use", "must be wear (real clothes) or draw (figures in a picture, film or game)")
        for r in b["references"]:
            where = f"reference {r['id']}"
            if r["id"] in self.refs:
                self.err(where, "id used twice")
            self.refs[r["id"]] = r
            if r["read"] not in ("page", "viewed", "excerpt", "supplied"):
                self.err(where, "'read' must be page (opened), viewed (an image you really looked at), excerpt (search result only) or supplied (from the user)")
            if r.get("url") and not re.match(r"^https?://[^\s]+$", r["url"]):
                self.err(where, "url must start with http:// or https://")
            if not r.get("url") and r["read"] != "supplied":
                self.err(where, "needs a url")
            if "example.org" in r.get("url", "") or r["title"].startswith("EXAMPLE"):
                self.err(where, "left over from the template; replace it with a source you found")
            if r.get("image"):
                self.file(r["image"], IMAGES, where)
                if not r.get("license"):
                    self.err(where, "an embedded image needs a 'license'")
        self.prior()
        if stage == "concept" and len(b["directions"]) < 2:
            self.warn("directions", "a concept round normally shows 2 or 3 to choose from")
        if len(b["directions"]) > 1 and not b.get("recommendation"):
            self.warn("recommendation", "missing; say which direction you would choose and why")
        if not b["directions"]:
            self.err("directions", "needs at least one")
        self.unique(b["directions"], "name", "directions")
        for d in b["directions"]:
            self.direction(d, d["name"], purpose, stage, brief)
        for rid in self.refs:
            if rid not in self.used:
                self.warn(f"reference {rid}", "supports nothing on the board; use it or drop it")

    def prior(self):
        b = self.board
        if b["prior_written"] not in ("before", "after"):
            self.err("prior_written", "must be 'before' or 'after' the research; be honest, the board shows it")
        if len(b["prior"]) < 3:
            self.err("prior", "needs at least 3 first guesses")
        for p in b["prior"]:
            where = f"prior / {p['guess'][:40]}"
            if p["verdict"] not in ("confirmed", "changed", "dropped", "not found"):
                self.err(where, "verdict must be confirmed, changed, dropped or not found")
            elif p["verdict"] != "not found":
                self.basis(p, where, need_source=p["verdict"] != "dropped")
        if b["prior"] and all(p["verdict"] == "confirmed" for p in b["prior"]):
            self.warn("prior", "the research only confirmed the first guesses; search again with the Counter lens")

    def direction(self, d, where, purpose, stage, brief):
        needed = CONCEPT[purpose] + (DEVELOP[purpose] if stage == "develop" else ())
        for part in needed:
            if not d.get(part):
                self.err(where, f"a {stage} {purpose} direction needs '{part}' (see references/{'' if purpose == 'clothing' else 'purposes/'}{purpose}.md)")
        if d.get("pillars") and not 3 <= len(d["pillars"]) <= 4:
            self.warn(where, f"{len(d['pillars'])} pillars; only 3 or 4 are remembered")
        ideas = own = 0
        thin = []
        for part, (fields, required) in ROWS.items():
            for row in d.get(part, []):
                name = f"{where} / {part} / {str(row.get(next(iter(fields)), ''))[:40]}"
                if "basis" in required or row.get("basis"):
                    self.basis(row, name)
                if part in ("signature", "principles", "motifs", "mix"):
                    ideas += 1
                    own += row["basis"] == ["inferred"]
                    sources = [self.refs[x]["read"] for x in row["basis"] if x in self.refs]
                    if sources and all(s == "excerpt" for s in sources):
                        thin.append(name.split(" / ", 1)[1])
                        if part == "signature" and d[part].index(row) < 3 and "inferred" not in row["basis"]:
                            self.err(name, "one of the three strongest signs rests only on a search excerpt; open a source, or add 'inferred' so that readers see it is your own judgement")
        if ideas and own / ideas > 0.4:
            self.warn(where, f"{own} of {ideas} style choices rest on own judgement alone; research those further")
        if thin:
            self.warn(where, f"only search excerpts support {'; '.join(thin[:6])}{' and more' if len(thin) > 6 else ''}; open the page or find a better source")
        signature = d.get("signature", [])
        least = 3 if purpose in DIGITAL and not d.get("mix") else 5
        if (signature or d.get("mix")) and len(signature) < least:
            self.err(where, f"needs at least {least} ranked recognition signs in 'signature' (see references/named-styles.md)")
        if stage == "develop":
            have = {aspect_key(p["aspect"]) for p in d.get("principles", [])}
            missing = [ASPECTS[a][0] for a in NEED_ASPECTS[purpose] if a not in have]
            if missing:
                self.err(f"{where} / principles", f"needs a rule about {', '.join(missing)}")
            for part, count in NEED_COUNT.get(purpose, {}).items():
                if d.get(part) and len(d[part]) < count:
                    self.err(f"{where} / {part}", f"needs at least {count}, has {len(d[part])}")
        self.visuals(d, where, purpose, stage)
        people = {c["who"].strip().lower() for c in d.get("clothing", [])}
        for who in brief.get("people", []):
            if who.strip().lower() not in people:
                self.err(f"{where} / clothing", f"'{who}' was asked for but has no row with that 'who'")
        if d.get("clothing") and stage == "develop" and not any(s["kind"] == "figure" for s in d.get("studies", [])):
            self.err(f"{where} / studies", "clothing needs an image of kind 'figure' that shows the silhouettes side by side")
        self.clothing(d, where, purpose, stage, brief)
        self.shopping(d, where, brief)
        for m in d.get("models", []):
            if m.get("image"):
                self.file(m["image"], IMAGES, f"{where} / models / {m['name']}")
            known = {x[f].lower() for p, f in (("materials", "name"), ("tech", "item"), ("lighting", "state")) for x in d.get(p, [])}
            for u in m.get("uses", []):
                if u.lower() not in known:
                    self.err(f"{where} / models / {m['name']}", f"'uses': '{u}' is not the name of a material, technical row or lighting state")
            missing = [f for f in ("size", "distance", "parts", "budget", "deliver") if not m.get(f)]
            if purpose == "game" and stage == "develop" and missing:
                self.warn(f"{where} / models / {m['name']}", f"a modeller will ask about: {', '.join(missing)} ('open' is an answer)")
            if m["status"] not in ("real", "analogue", "invented"):
                self.err(f"{where} / models / {m['name']}", "status must be real, analogue (after dated examples) or invented")
        for row in d.get("materials", []):
            name = f"{where} / materials / {row['name']}"
            for f in ("roughness", "metallic"):
                if purpose == "game" and f not in row:
                    self.err(name, f"needs '{f}'")
                if f in row and not 0 <= row[f] <= 1:
                    self.err(name, f"{f} must be between 0 and 1")
            if 0.05 < row.get("metallic", 0) < 0.95:
                self.warn(name, "metallic is normally 0 or 1; in between only for dirt or worn paint on metal, say so in 'wear'")
            if purpose == "home" and not row.get("finish"):
                self.err(name, "needs a 'finish' in everyday words")
        self.palette(d, where, purpose)
        for t in d.get("type", []):
            name = f"{where} / type / {t['family']}"
            if t.get("file"):
                self.file(t["file"], FONTS, name)
            if not 1 <= t.get("weight", 400) <= 1000 or not re.match(r"^\d{1,4}( \d{1,4})?$", t.get("file_weight", "400")):
                self.err(name, "weight is a number up to 1000; file_weight is like '400' or '100 900'")
            if not re.match(r"^[\w \-.]+$", t["family"]) or not re.match(r"^[\w \-.,'\"]*$", t.get("fallback", "")):
                self.err(name, "family and fallback may hold letters, digits, spaces, - and commas")
        for part, field in (("palette", "name"), ("materials", "name"), ("type", "role"), ("roles", "role"), ("text_styles", "name")):
            self.unique(d.get(part, []), field, f"{where} / {part}")
        for kind in SCALE_KINDS:
            self.unique([s for s in d.get("scale", []) if s["kind"] == kind], "name", f"{where} / scale / {kind}")
        if purpose in DIGITAL:
            self.digital(d, where)
        if purpose == "home":
            self.home(d, where, brief, stage)

    def visuals(self, d, where, purpose, stage):
        kinds = set()
        for s in d.get("studies", []):
            path = self.file(s["image"], IMAGES, f"{where} / studies")
            if path and path.suffix.lower() != ".svg" and path.stat().st_size < 3000:
                self.warn(f"{where} / studies", f"{s['image']} is nearly empty; is it a placeholder?")
            kinds.add(s["kind"])
            if s["kind"] not in STUDY_KINDS:
                self.err(f"{where} / studies", f"kind '{s['kind']}' must be one of {', '.join(STUDY_KINDS)}")
        if stage == "develop":
            for kind in NEED_STUDIES.get(purpose, ()):
                if kind not in kinds:
                    self.err(f"{where} / studies", f"a developed {purpose} direction needs an image of kind '{kind}'")
        elif purpose == "home" and not d.get("studies") and not d.get("walls"):
            self.err(where, "show it: a wall drawing ('walls') or a study")
        for part, field in (("studies", "image"), ("proof", "file"), ("clothing", "image")):
            self.unique([{"f": Path(r[field]).name} for r in d.get(part, []) if r.get(field)], "f", f"{where} / {part} files")
        self.proofs(d, where, purpose, stage)

    def palette(self, d, where, purpose):
        palette = d.get("palette", [])
        shares = [c["share"] for c in palette if "share" in c]
        if purpose not in DIGITAL and palette:
            if len(shares) < len(palette):
                self.err(f"{where} / palette", "every colour needs a 'share' in percent")
            elif min(shares) <= 0:
                self.err(f"{where} / palette", "shares must be above 0")
            elif abs(sum(shares) - 100) > 1:
                self.warn(f"{where} / palette", f"shares add up to {sum(shares)}, not 100")
        names = {c["name"]: c["hex"] for c in palette}
        for pair in d.get("text_pairs", []):
            if not isinstance(pair, list) or len(pair) != 2 or any(p not in names for p in pair):
                self.err(f"{where} / text_pairs", f"{pair} must name two palette colours")
            elif contrast(names[pair[0]], names[pair[1]]) < 4.5:
                self.warn(f"{where} / text_pairs", f"{pair[0]} on {pair[1]} is {contrast(names[pair[0]], names[pair[1]]):.1f}:1, below 4.5:1")

    def digital(self, d, where):
        names, roles = {c["name"]: c["hex"] for c in d.get("palette", [])}, {r["role"]: r for r in d.get("roles", [])}
        if roles:
            modes = [m for m in ("light", "dark") if any(m in r for r in roles.values())]
            if not modes:
                self.err(f"{where} / roles", "give each role a palette colour for 'light' and/or 'dark'")
            for wanted in ROLES:
                if wanted not in roles:
                    self.err(f"{where} / roles", f"missing role '{wanted}'")
            for name, r in roles.items():
                for m in modes:
                    if m not in r:
                        self.err(f"{where} / roles / {name}", f"has no colour for {m} mode")
                    elif r[m] not in names:
                        self.err(f"{where} / roles / {name}", f"'{r[m]}' is not in the palette")
                standard, least = PAIRS.get(name, ((name[3:],), 4.5) if name.startswith("on-") else ((), 3.0))
                need = max(r.get("min", 4.5 if name not in PAIRS else least), 3.0)
                if r.get("min", 9) < 3:
                    self.err(f"{where} / roles / {name}", "'min' below 3 is never acceptable")
                for on in dict.fromkeys(list(standard) + r.get("on", [])):
                    if on not in roles:
                        if on in r.get("on", []):
                            self.err(f"{where} / roles / {name}", f"'on' names an unknown role '{on}'")
                        continue
                    for m in modes:
                        a, b = names.get(r.get(m)), names.get(roles[on].get(m))
                        if a and b and contrast(a, b) < need:
                            self.err(f"{where} / roles", f"{name} on {on} ({m}) is {contrast(a, b):.1f}:1, needs {need}:1")
        kinds = {v.get("kind") for v in d.get("voice", [])}
        for kind in ("headline", "sentence", "button", "error"):
            if d.get("voice") and kind not in kinds:
                self.err(f"{where} / voice", f"one row needs \"kind\": \"{kind}\"; the board uses its text")
        for r in d.get("rivals", []):
            if r["seen"] not in ("screenshot", "text", "excerpt"):
                self.err(f"{where} / rivals / {r['name']}", "'seen' must be screenshot, text (page read, not looked at) or excerpt")
        if d.get("rivals") and not any(r["seen"] == "screenshot" for r in d["rivals"]):
            self.warn(f"{where} / rivals", "none was really looked at; take screenshots where the session allows it, or say that their look is unknown")
        fonts = {t["role"] for t in d.get("type", [])}
        for s in d.get("text_styles", []):
            name = f"{where} / text_styles / {s['name']}"
            if s["font"] not in fonts:
                self.err(name, f"font '{s['font']}' is not a role in 'type' ({', '.join(fonts)})")
            if not (SIZE.match(s["size"]) or CLAMP.match(s["size"])):
                self.err(name, "size must be like 1rem, 17px or clamp(2rem, 5vw, 5rem)")
            if not TRACKING.match(s.get("tracking", "normal")):
                self.err(name, "tracking must be like -0.01em, with a point and a plain minus sign")
            if s.get("ios", "body") not in IOS_STYLES:
                self.err(name, f"ios must be one of {', '.join(IOS_STYLES)}")
            if not 1 <= s.get("weight", 400) <= 1000:
                self.err(name, "weight must be between 1 and 1000")
            if not 0.8 <= s["line"] <= 2.2:
                self.err(name, "line is a factor such as 1.5")
        for s in d.get("scale", []):
            if s["kind"] not in SCALE_KINDS or not (SIZE.match(s["value"]) or CLAMP.match(s["value"])):
                self.err(f"{where} / scale / {s['name']}", f"kind must be {', '.join(SCALE_KINDS)}; value like 16px, 1rem, 200ms or clamp(...); a full round is 999px. Text sizes go in text_styles")

    def proofs(self, d, where, purpose, stage):
        from export import build_css
        proofs, modes = d.get("proof", []), {m for r in d.get("roles", []) for m in ("light", "dark") if m in r}
        for p in proofs:
            name = f"{where} / proof / {p['name']}"
            path = self.file(p["file"], (".html",), name)
            if p.get("mode") and p["mode"] not in modes:
                self.err(name, f"mode must be {' or '.join(sorted(modes)) or 'light or dark'}")
            if any(not 200 <= w <= 2600 for w in p.get("widths", [390])) or not p.get("widths", [390]):
                self.err(name, "'widths' needs at least one width between 200 and 2600")
            if not 200 <= p.get("height", 760) <= 6000:
                self.err(name, "'height' must be between 200 and 6000")
            if not path:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                self.err(name, "save the file as UTF-8")
                continue
            if "<!-- tokens -->" not in text:
                self.err(name, "put <!-- tokens --> in the head, so that it uses the board's own values")
            try:
                css = build_css(d)
            except (KeyError, ValueError):
                css = ""
            known = set(re.findall(r"(--[\w-]+)\s*:", css + text))
            for lost in sorted({v for v in re.findall(r"var\((--[\w-]+)\s*\)", text)} - known) if css else []:
                near = difflib.get_close_matches(lost, known, 1)
                self.err(name, f"{lost} does not exist{f'; did you mean {near[0]}?' if near else ''}")
            plain = re.sub(r"<svg.*?</svg>", "", text, flags=re.S)
            if re.search(r"#[0-9a-fA-F]{6}\b", plain):
                self.warn(name, "contains colour codes; use var(--role-...) so that it follows the board")
            for link in re.findall(r"(?:src|href)\s*=\s*[\"']([^\"'#]+)", plain):
                if not re.match(r"^(data:|https?:|mailto:|tel:)", link) and re.search(r"\.(png|jpe?g|webp|gif|svg|css|js|woff2?)$", link):
                    self.err(name, f"'{link}' will not load on the board; put it in the file itself (data: or inline SVG/CSS)")
        if stage != "develop" or purpose not in DIGITAL:
            return
        if len(proofs) < NEED_PROOF[purpose]:
            self.err(f"{where} / proof", f"a developed {purpose} direction needs {NEED_PROOF[purpose]} real screens or sections, has {len(proofs)}")
        if proofs and not any(min(p.get("widths", [390])) <= 430 for p in proofs):
            self.err(f"{where} / proof", "none is shown at phone width")
        if purpose == "website" and proofs and not any(max(p.get("widths", [390])) >= 1000 for p in proofs):
            self.err(f"{where} / proof", "none is shown at desktop width")
        if purpose == "app":
            if len([p for p in proofs if "step" in p]) < 2:
                self.err(f"{where} / proof", "show the main task as a flow: number its screens with 'step' (at least 2)")
            for system in {"ios", "android"} & set(self.board["brief"].get("platforms", [])):
                if not any(p.get("platform") == system for p in proofs):
                    self.err(f"{where} / proof", f"no screen shows how it looks on {system}; give a proof 'platform': '{system}'")
            if not any("<script" in (self.root / p["file"]).read_text(encoding="utf-8", errors="replace") for p in proofs if (self.root / p["file"]).is_file()):
                self.warn(f"{where} / proof", "no screen responds to a tap; make the main task work with a few lines of inline script")
            used = {p.get("mode", self.board["brief"].get("mode", "light")) for p in proofs}
            if modes == {"light", "dark"} and used != modes:
                self.err(f"{where} / proof", "both colour modes are promised; show at least one screen in each ('mode')")

    def clothing(self, d, where, purpose, stage, brief):
        for c in d.get("clothing", []):
            if c.get("image"):
                self.file(c["image"], IMAGES, f"{where} / clothing / {c['who']}")
            if stage == "develop" and brief.get("use", "wear") == "wear" and purpose == "clothing" and not c.get("outer"):
                self.warn(f"{where} / clothing / {c['who']}", "what goes over it outdoors or in the cold? Fill in 'outer', or say none")
        wearers = {c["who"].strip().lower() for c in d.get("clothing", [])}
        for b in d.get("breakdown", []):
            name = f"{where} / breakdown / {b['who']}, {b['garment']}"
            if b["who"].strip().lower() not in wearers | {"all", "everyone", "iedereen"}:
                self.err(name, "this person has no row in 'clothing'")
            if b["certainty"] not in ("documented", "plausible", "invented"):
                self.err(name, "certainty must be documented, plausible or invented")
            elif b["certainty"] == "documented" and b["basis"] == ["inferred"]:
                self.err(name, "documented needs a source")
            if purpose == "clothing" and brief.get("use", "wear") == "wear" and b.get("from") not in ("borrow", "hire", "buy", "make", "own"):
                self.err(name, "'from' must be borrow, hire, buy, make or own")
        if d.get("breakdown"):
            for who in sorted(wearers - {b["who"].strip().lower() for b in d["breakdown"]}):
                self.err(f"{where} / breakdown", f"'{who}' has no garments listed")
        if purpose == "clothing" and stage == "develop":
            need = sum(b.get("low", 0) * b.get("number", 1) for b in d.get("breakdown", []) if b.get("from") != "own")
            have = sum(i.get("low", 0) * i.get("number", 1) for i in d.get("shopping", []) if not i.get("have"))
            if d.get("shopping") and need > have + 1:
                self.warn(f"{where} / shopping", f"the garments add up to {need:g}, the list only to {have:g}")
            blind = [c["who"] for c in d.get("clothing", []) if not any(self.refs.get(x, {}).get("read") in ("viewed", "supplied") for x in c["basis"])]
            if blind:
                self.warn(f"{where} / clothing", f"no dated image seen for {', '.join(blind)}; the board says so on their card")
            if not any(s["kind"] == "back" for s in d.get("studies", [])):
                self.err(f"{where} / studies", "add an image of kind 'back': coats, bonnets and uniforms are known from behind")
            if brief.get("use", "wear") == "wear" and not d.get("shopping"):
                self.err(f"{where} / shopping", "clothes to wear need costs: hire, buy or make, and a cheap version")

    def home(self, d, where, brief, stage):
        from floorplan import check_plan
        plan = d.get("plan")
        if plan:
            check_plan(plan, f"{where} / plan", self.err, self.warn)
            numbers = {p.get("n") for p in plan.get("points", []) if p["kind"] == "lamp"}
            if d.get("lights") and len(numbers) < len(d["lights"]):
                self.err(f"{where} / plan", f"{len(d['lights'])} lamps but {len(numbers)} numbered lamp points; draw every lamp, with 'n' in the order of 'lights'")
            if not any(p["kind"] in ("socket", "ceiling") for p in plan.get("points", [])):
                self.err(f"{where} / plan", "no sockets or ceiling points; draw them, or assume them and say so")
            for other in d.get("other_plans", []):
                check_plan({**plan, "points": [], **other}, f"{where} / {other['name']}", self.err, self.warn)
            if brief.get("seats"):
                most = max(sum(i.get("seats", 0) for i in p["items"]) for p in [plan] + d.get("other_plans", []))
                if most < brief["seats"]:
                    self.err(f"{where} / plan", f"{brief['seats']:g} people must be able to sit, the plans show {most:g} seats ('seats' on chairs, benches and sofas)")
            if d.get("other_plans") and not d.get("changeover"):
                self.err(f"{where} / changeover", "two uses: say what moves where, in how many minutes")
        for w in d.get("walls", []):
            name = f"{where} / walls / {w['name']}"
            if w.get("side", "top") not in ("top", "right", "bottom", "left"):
                self.err(name, "side must be top, right, bottom or left, as on the plan")
            elif plan and w.get("side"):
                length = plan["width"] if w["side"] in ("top", "bottom") else plan["depth"]
                if abs(length - w["width"]) > 2:
                    self.err(name, f"is {w['width']} cm wide, but that wall is {length} cm on the plan")
            listed = {i["item"] for i in d.get("shopping", [])}
            for i in w["items"]:
                if i["x"] < 0 or i["y"] < 0 or i["w"] <= 0 or i["h"] <= 0 or i["x"] + i["w"] > w["width"] + 1 or i["y"] + i["h"] > w["height"] + 1:
                    self.err(name, f"{i['name']} sticks out or has no size")
                if i.get("buy") and i["buy"] not in listed and stage == "develop":
                    self.err(name, f"{i['name']}: '{i['buy']}' is not on the shopping list")
                if not i.get("buy") and not i.get("have") and stage == "develop":
                    self.err(name, f"{i['name']}: say where it comes from: 'buy' (name on the shopping list) or 'have': true")

    def shopping(self, d, where, brief):
        items, before = d.get("shopping", []), len(self.errors)
        for i in items:
            name = f"{where} / shopping / {i['item']}"
            if i.get("url") and not re.match(r"^https?://[^\s]+$", i["url"]):
                self.err(name, "url must start with http:// or https://")
            if i.get("have"):
                continue
            if "low" not in i:
                self.err(name, "needs a price: 'low', and 'high' when it varies")
            elif i["low"] < 0 or i.get("number", 1) <= 0:
                self.err(name, "price and number cannot be negative")
            elif i.get("high", i["low"]) < i["low"]:
                self.err(name, "'high' is below 'low'")
            if i.get("price") not in ("found", "estimate", "second-hand"):
                self.err(name, "'price' must be found (then also url), estimate or second-hand")
            elif i["price"] == "found" and not i.get("url"):
                self.err(name, "a price that was found needs the url where it was found")
            if i.get("priority") not in (1, 2, 3):
                self.err(name, "'priority' must be 1 (essential), 2 or 3")
        if not items or len(self.errors) > before:
            return
        t, budget = totals(items), brief.get("budget")
        if budget and t["keep"][1] <= budget < t["total"][1]:
            self.warn(where, f"with the things marked if_missing it costs up to {t['total'][1]:.0f}, above the budget of {budget:g}; say so in the recommendation")
        if not budget:
            self.warn(where, "no budget in the brief; ask, or state the level you assumed")
        elif t["essential"][0] > budget:
            self.err(where, f"even the cheapest essentials cost {t['essential'][0]:.0f}, above the budget of {budget:g}")
        elif t["essential"][1] > budget:
            self.warn(where, f"the essentials can cost {t['essential'][1]:.0f}, above the budget of {budget:g}; say where to save")
        elif t["keep"][1] > budget:
            self.warn(where, f"everything together can cost {t['keep'][1]:.0f}, above the budget of {budget:g}; say what to skip")
        if t["found"] < 50:
            self.warn(where, f"only {t['found']}% of what is bought new has a looked-up price; look up the biggest items")
        if not any(re.search(r"reserve|onvoorzien|contingency", i["item"], re.I) for i in items):
            self.warn(where, "no line for the unexpected; add a reserve of about 10%")

    def leftovers(self):
        """Text that is still exactly the example text."""
        path = Path(__file__).resolve().parent.parent / "assets" / "templates" / f"{self.board['brief']['purpose']}.json"
        if not path.is_file():
            return

        def texts(v, key=""):
            if isinstance(v, dict):
                for k, x in v.items():
                    yield from texts(x, k)
            elif isinstance(v, list):
                for x in v:
                    yield from texts(x, key)
            elif isinstance(v, str) and len(v) > 11 and key not in ("states", "file", "image", "fallback", "role", "family", "size"):
                yield v
        example = set(texts(json.loads(path.read_text(encoding="utf-8"))))
        left = [t for t in dict.fromkeys(texts(self.board)) if t in example]
        for t in left[:12]:  # short names may be right by chance, whole sentences are not
            if len(t) > 28 or t in PLACEHOLDERS:
                self.err("left over from the template", f"'{t[:70]}'")
            elif len(t) > 20:
                self.warn("left over from the template", f"'{t[:70]}'")


def validate(board, root):
    c = Checker(board, root)
    c.structure()
    if not c.errors:
        c.content()
        if board["brief"].get("purpose") in PURPOSES:
            c.leftovers()
    return list(dict.fromkeys(c.errors)), list(dict.fromkeys(c.warnings))
