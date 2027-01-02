"""The mood board as one self-contained HTML page."""
import base64
import mimetypes

from common import contrast, e, ink_on, luminance, money, slug, totals
from floorplan import plan_svg, room_svg, wall_svg
from schema import DIGITAL, ORDER, PAIRS, ROWS, aspect_label, labels
from export import build_css, font_css, with_mode

CARDS = ("pillars", "zones", "lighting", "readability", "components", "pages", "content", "rivals", "voice", "acceptance", "lights", "steps", "seasons", "changeover", "models", "platform_notes", "kit")
TABLES = ("tech", "room")
TRANSLATED = ("status", "certainty", "from", "seen", "price")


def data_uri(path):
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


class Board:
    def __init__(self, board, root, lang):
        self.board, self.root, self.lang, self.L = board, root, lang, labels(lang)
        self.brief, self.purpose = board["brief"], board["brief"]["purpose"]
        self.refs = {r["id"]: r for r in board["references"]}
        self.numbers = {rid: i for i, rid in enumerate(self.refs, 1)}
        self.fonts = []

    def basis(self, item):
        marks = [f'<a href="#ref-{self.numbers[b]}">{self.numbers[b]}</a>' if b in self.numbers else e(self.L["inferred"]) for b in item.get("basis", [])]
        return f' <span class="basis">[{", ".join(marks)}]</span>' if marks else ""

    def rows(self, items, head, body):
        return "<dl>" + "".join(f'<div class="rule"><dt>{e(head(i))}</dt><dd>{body(i)}{self.basis(i)}</dd></div>' for i in items) + "</dl>" if items else ""

    def text(self, field, value):
        return e(self.L.get(value, value)) if field in TRANSLATED else e(", ".join(value) if isinstance(value, list) else value)

    def cards(self, part, rows):
        fields = list(ROWS[part][0])
        out = ""
        for row in rows:
            body = "".join(f'<p><span class="k">{e(self.label(part, f))}</span> {self.text(f, row[f])}</p>' for f in fields[1:] if row.get(f) and f not in ("kind", "image"))
            body = (f'<img src="{data_uri(self.root / row["image"])}" alt="">' if row.get("image") else "") + body
            out += f'<div class="card"><h4>{e(row[fields[0]])}</h4>{body}{self.basis(row)}</div>'
        return f'<div class="cards">{out}</div>' if out else ""

    def label(self, part, field):
        return self.L["fallback_content"] if (part, field) == ("content", "fallback") else self.L.get(field, field)

    def table(self, part, rows):
        fields = [f for f in ROWS[part][0] if any(r.get(f) for r in rows)]
        if not rows:
            return ""
        head = "".join(f"<th>{e(self.label(part, f)) if k else ''}</th>" for k, f in enumerate(fields))
        body = "".join("<tr>" + "".join(f"<{'th' if not k else 'td'}>{self.text(f, r.get(f, ''))}</{'th' if not k else 'td'}>" for k, f in enumerate(fields)) + "</tr>" for r in rows)
        return self.scroll(part, f"<table><tr>{head}</tr>{body}</table>")

    def scroll(self, part, inner):
        return f'<div class="scroll" tabindex="0" role="region" aria-label="{e(self.L.get(part, part))}">{inner}</div>'

    def clothing(self, d):
        """Recognition and the usual mistake first, then everything needed to make or draw it."""
        out, order = "", ["difference", "avoid"] + [f for f in ROWS["clothing"][0] if f not in ("who", "image", "difference", "avoid")]
        for row in d.get("clothing", []):
            picture = f'<img src="{data_uri(self.root / row["image"])}" alt="{e(row["who"])}: {e(row["silhouette"])}">' if row.get("image") else ""
            def lines(names):
                return "".join(f'<p><span class="k">{e(self.L["not"] if f == "avoid" else self.L.get(f, f))}</span> {self.text(f, row[f])}</p>' for f in names if row.get(f))
            first = ("difference", "avoid", "role", *(() if d.get("breakdown") else ("garments",)), "head", "shoes", "outer")
            rest = lines([f for f in order if f not in first])
            seen = any(self.refs.get(b, {}).get("read") in ("viewed", "supplied") for b in row["basis"])
            body = lines(first) + (f'<p class="k">{e(self.L["no_image"])}</p>' if self.purpose == "clothing" and not seen else "") + (f'<details class="more"><summary>{e(self.L["notes"])}</summary>{rest}</details>' if rest else "")
            out += f'<div class="card person">{picture}<div><h4>{e(row["who"])}</h4>{body}{self.basis(row)}</div></div>'
        return f'<div class="cards people">{out}</div>' if out else ""

    def breakdown(self, d):
        """One printable worksheet per person: what, from where, and a box to tick."""
        L, lang, cur, groups, out = self.L, self.lang, self.brief.get("currency", "€"), {}, ""
        for b in d.get("breakdown", []):
            groups.setdefault(b["who"], []).append(b)
        pictures = {c["who"].strip().lower(): c.get("image") for c in d.get("clothing", [])}
        for who, rows in groups.items():
            image, items = pictures.get(who.strip().lower()), ""
            for b in rows:
                count = f'{b["number"]:g} x ' if b.get("number", 1) != 1 else ""
                price = ""
                if "low" in b:
                    price = money(b["low"], cur, lang) + (f' - {money(b["high"], cur, lang)}' if b.get("high", b["low"]) != b["low"] else "") + (f' ({e(L.get(b["price"], b["price"]))})' if b.get("price") else "")
                more = "".join(f'<br><span class="k">{e(L[f])}</span> {e(b[f])}' for f in ("fabric", "fastening", "washing", "lender", "alter", "notes") if b.get(f))
                items += (f'<li><span class="box"></span><div><b>{count}{e(b["garment"])}</b>, {e(L.get(b.get("from"), ""))}{", " if b.get("from") else ""}<small>{e(L[b["certainty"]])}</small>{self.basis(b)}{more}</div><div class="price">{price}</div></li>')
            sizes = f'<p><span class="k">{e(L["sizes"])}:</span> {e(L["size_list"])}</p>' if self.brief.get("use", "wear") == "wear" else ""
            picture = f'<img src="{data_uri(self.root / image)}" alt="">' if image else ""
            out += f'<div class="sheet">{picture}<div><h4>{e(who)}</h4>{sizes}<ul class="shop">{items}</ul></div></div>'
        return out

    # ---- parts

    def palette(self, d):
        L, items, pairs = self.L, "", ""
        for c in d.get("palette", []):
            more = [c["role"]] + ([f"{c['share']:g}%"] if "share" in c and self.purpose not in DIGITAL else [])
            if self.purpose == "home":
                more += [c.get("finish", ""), L["reflect"].format(round(luminance(c["hex"]) * 100))]
            items += (f'<li><span class="chip" style="background:{c["hex"]}"></span><div><b>{e(c["name"])}</b> <code>{c["hex"].upper()}</code>'
                      f'<br>{e(", ".join(filter(None, more)))}{self.basis(c)}</div></li>')
        names = {c["name"]: c["hex"] for c in d.get("palette", [])}
        for fg, bg in d.get("text_pairs", []):
            ratio = contrast(names[fg], names[bg])
            pairs += f'<p class="pair" style="color:{names[fg]};background:{names[bg]}">{e(fg)} / {e(bg)}: {L["contrast_word"]} {ratio:.1f}:1{", " + L["low"] if ratio < 4.5 else ""}</p>'
        return f'<ul class="colours">{items}</ul>{pairs}' if items else ""

    def materials(self, d):
        L, out = self.L, ""
        for m in d.get("materials", []):
            rough, metal = m.get("roughness", 0.6), m.get("metallic", 0)
            shine, spread, edge = round((1 - rough) * 0.85 + 0.08, 2), round(14 + rough * 50), round(0.45 + metal * 0.3, 2)
            ball = (f"radial-gradient(circle at 34% 28%,rgba(255,255,255,{shine}),rgba(255,255,255,0) {spread}%),"
                    f"radial-gradient(circle at 40% 35%,rgba(0,0,0,0) 35%,rgba(0,0,0,{edge}) 100%),{m['hex']}")
            values = e(m.get("finish", ""))
            if self.purpose == "game":
                values = f'<code>{m["hex"].upper()}</code> ' + e(", ".join([f"{L[f]} {m[f]:g}" for f in ("roughness", "metallic") if f in m] + [m[f] for f in ("tiling", "extra") if m.get(f)]))
            out += (f'<div class="mat"><div class="ball" style="background:{ball}"></div><div><b>{e(m["name"])}</b><br><small>{values}</small>'
                    f'<p>{e(m["wear"])}{self.basis(m)}</p></div></div>')
        return f'<div class="mats">{out}</div>' if out else ""

    def type(self, d):
        out = ""
        for t in d.get("type", []):
            note = "" if t.get("file") else f" ({self.L['fallback']})"
            out += (f'<div class="spec"><p class="sample" style="font-family:{e(t["_stack"])};font-weight:{t.get("weight", 400)}">{e(t["sample"])}</p>'
                    f'<p><b>{e(t["role"])}:</b> {e(t["family"])}{e(note)}. {e(t["why"])} {e(t.get("rejected", ""))}{self.basis(t)}</p></div>')
        return out

    def text_styles(self, d):
        fonts, out = {t["role"]: t for t in d.get("type", [])}, ""
        for s in d.get("text_styles", []):
            t = fonts[s["font"]]
            out += (f'<tr><th><code>{e(slug(s["name"]))}</code><br><small>{e(s["size"])} / {s["line"]:g}{" / " + e(s["tracking"]) if s.get("tracking") else ""}</small></th>'
                    f'<td style="font-family:{e(t["_stack"])};font-weight:{s.get("weight", t.get("weight", 400))};font-size:min({s["size"]},3.2rem);line-height:{s["line"]};letter-spacing:{e(s.get("tracking", "normal"))}">{e(s.get("sample") or t["sample"][:60])}</td>'
                    f'<td>{e(s["use"])}</td></tr>')
        return self.scroll("text_styles", f"<table>{out}</table>") if out else ""

    def modes(self, d):
        return [m for m in ("light", "dark") if any(m in r for r in d.get("roles", []))]

    def roles(self, d):
        L, names = self.L, {c["name"]: c["hex"] for c in d.get("palette", [])}
        roles, rows = {r["role"]: r for r in d.get("roles", [])}, ""
        modes = self.modes(d)
        for r in roles.values():
            cells = ""
            for m in modes:
                hx = names[r[m]]
                on = dict.fromkeys(list(PAIRS.get(r["role"], ((), 0))[0]) + r.get("on", []))
                checks = ", ".join(f"{contrast(hx, names[roles[o][m]]):.1f}:1 {L['on']} {o}" for o in on if o in roles)
                cells += f'<td><span class="dot" style="background:{hx}"></span>{e(r[m])} <code>{hx.upper()}</code><br><small>{e(checks)}</small></td>'
            rows += f'<tr><th><code>{e(r["role"])}</code></th>{cells}</tr>'
        head = "".join(f"<th>{e(L[m + '_mode'])}</th>" for m in modes)
        return self.scroll("roles", f"<table><tr><th></th>{head}</tr>{rows}</table>") if rows else ""

    def states(self, d):
        """Button, field and message drawn in every state, in every colour mode, with the board's own values."""
        names, roles = {c["name"]: c["hex"] for c in d.get("palette", [])}, {r["role"]: r for r in d.get("roles", [])}
        if not roles or any(p.get("states") for p in d.get("proof", [])):
            return ""  # a proof shows the real components in their states
        L, voice = self.L, {v.get("kind"): v["write"] for v in reversed(d.get("voice", []))}
        types = d.get("type", [])
        sample = types[-1]["sample"] if types else ""
        sample = voice.get("field") or sample
        sample = sample if len(sample) <= 26 else sample[:26].rsplit(" ", 1)[0].rstrip(",;:. ")
        stack = types[min(1, len(types) - 1)]["_stack"] if types else "sans-serif"
        radius = next((s["value"] for s in d.get("scale", []) if s["kind"] == "radius"), "4px")
        out = ""
        for m in self.modes(d):
            c = {k: names[r[m]] for k, r in roles.items()}
            pressed = c.get("action-pressed") or f"color-mix(in srgb,{c['action']} 82%,{c['text']})"
            button = {"default": f"background:{c['action']};color:{c['on-action']}", "pressed": f"background:{pressed};color:{c['on-action']}",
                      "focus": f"background:{c['action']};color:{c['on-action']};outline:3px solid {c['focus']};outline-offset:3px",
                      "disabled": f"background:{c['surface']};color:{c['text-muted']};border:1px dashed {c['border']}",
                      "loading": f"background:{c['action']};color:{c['on-action']};opacity:.75"}
            base = f"background:{c['background']};color:{c['text']};border-radius:{radius};"
            field = {"default": f"border:1px solid {c['border']}", "focus": f"border:1px solid {c['border']};outline:3px solid {c['focus']};outline-offset:1px",
                     "disabled": f"border:1px dashed {c['border']};color:{c['text-muted']}", "error": f"border:2px solid {c['danger']}"}
            buttons = "".join(f'<div><small style="color:{c["text-muted"]}">{e(L["s_" + k])}</small><span class="btn" style="{v};border-radius:{radius}">{e(voice.get("button", ""))}{" …" if k == "loading" else ""}</span></div>' for k, v in button.items())
            error = f'<small style="color:{c["danger"]}">{e(voice["field-error"])}</small>' if voice.get("field-error") else ""
            fields = "".join(f'<div><small style="color:{c["text-muted"]}">{e(L["s_" + k])}</small><span class="fake" style="{base}{v}">{e(sample)}</span>{error if k == "error" else ""}</div>' for k, v in field.items())
            out += f'<div class="tile" style="background:{c["surface"]};color:{c["text"]};font-family:{e(stack)}"><div class="states">{buttons}</div><div class="states">{fields}</div><p class="msg" style="{base}border:1px solid {c["border"]}"><small>{e(L["s_message"])}</small>{e(voice.get("message") or voice.get("error", ""))}</p></div>'
        return f'<div class="tiles wide">{out}</div>'

    def scale(self, d):
        rows = ""
        for s in d.get("scale", []):
            v = e(s["value"])
            show = {"space": f'<i style="width:{v};height:14px;background:currentColor"></i>', "radius": f'<i style="width:44px;height:30px;border:2px solid;border-radius:{v}"></i>',
                    "border": f'<i style="width:60px;border-top:{v} solid"></i>'}.get(s["kind"], "")
            rows += f'<tr><th><code>{e(s["kind"])}-{e(slug(s["name"]))}</code></th><td>{v}</td><td>{show}</td><td>{e(s.get("use", ""))}</td></tr>'
        return self.scroll("scale", f"<table>{rows}</table>") if rows else ""

    def shopping(self, d):
        L, items, cur, lang = self.L, d.get("shopping", []), self.brief.get("currency", "€"), self.lang
        if not items:
            return ""
        t, out = totals(items), ""
        for key in ("essential", "keep", "total"):
            if key != "keep" or any(i.get("if_missing") for i in items):
                out += f'<p><b>{e(L[key])}:</b> {money(t[key][0], cur, lang)} - {money(t[key][1], cur, lang)}</p>'
        if self.brief.get("budget"):
            out += f'<p><b>{e(L["budget"])}:</b> {money(self.brief["budget"], cur, lang)}</p>'
        out += f'<p class="k">{e(L["found_share"].format(t["found"]))}</p><ul class="shop">'
        for i in sorted(items, key=lambda i: (bool(i.get("have")), i.get("priority", 2))):
            n, low, high = i.get("number", 1), i.get("low", 0), i.get("high", i.get("low", 0))
            price = L["have"] if i.get("have") else money(low * n, cur, lang) + (f" - {money(high * n, cur, lang)}" if high != low else "")
            kind = "" if i.get("have") else L[i["price"]]
            link = f' <a href="{e(i["url"])}" rel="noopener" target="_blank">{e(i.get("shop") or L["found"])}</a>' if i.get("url") else f' {e(i.get("shop", ""))}'
            more = "".join(f'<br><span class="k">{e(L[f])}</span> {e(i[f])}' for f in ("calculation", "delivery", "search", "alternative") if i.get(f))
            out += (f'<li><span class="n">{"" if i.get("have") else i.get("priority", 2)}</span><div><b>{f"{n:g} x " if n != 1 else ""}{e(i["item"])}{" *" if i.get("if_missing") else ""}</b>{self.basis(i)}<br>{e(i.get("spec", ""))}{more}</div>'
                    f'<div class="price"><b>{e(price)}</b><br><small>{e(kind)}{link}</small></div></li>')
        return out + "</ul>"

    def proofs(self, n, d):
        """Live screens or sections in a sandbox, so that they can be looked at on the board itself."""
        out, css = "", font_css(d, self.root, embed=True) + build_css(d)
        for p in sorted(d.get("proof", []), key=lambda p: p.get("step", 99)):
            page = (self.root / p["file"]).read_text(encoding="utf-8").replace("<!-- tokens -->", f"<style>{css}</style>")
            page = with_mode(page, p.get("mode") or self.brief.get("mode"))
            height = int(p.get("height", 760))
            step = f'{self.L["step"]} {p["step"]:g}. ' if "step" in p else ""
            mode = (f', {self.L[p["platform"]]}' if p.get("platform") in ("ios", "android") else "") + (f', {self.L[p["mode"] + "_mode"]}' if p.get("mode") else "")
            for w in p.get("widths", [390]):
                wide = w > 600
                zoom = f'<div class="frame{" wide" if wide else ""}" style="--w:{int(w)};--h:{height}"><iframe sandbox="allow-scripts" title="{e(p["name"])} {int(w)} px" srcdoc="{e(page)}"></iframe></div>'
                out += f'<figure class="shot{" wide" if wide else ""}">{zoom}<figcaption><b>{e(step)}{e(p["name"])}</b>, {int(w)} px{e(mode)}. {e(p["shows"]) if w == p.get("widths", [390])[0] else ""}{" " + e(self.L["learned"]) + ": " + e(p["learned"]) if p.get("learned") and w == p.get("widths", [390])[0] else ""}</figcaption></figure>'
        return f'<div class="shots{" pairs" if self.purpose == "website" else ""}">{out}</div>' if out else ""

    def images(self, d):
        main, rest = "", ""
        for s in d.get("studies", []):
            uri = data_uri(self.root / s["image"])
            fig = f'<img src="{uri}" alt="{e(s["caption"])}"><figcaption>{e(s["caption"])} ({e(self.L.get(s["license"].lower(), s["license"]))})</figcaption>'
            if s["kind"] in ("key", "figure", "room") and not main:
                main = f"<figure>{fig}</figure>"
                if self.purpose == "game":
                    main += f'<div class="greys"><img class="grey" src="{uri}" alt=""><img class="grey small" src="{uri}" alt=""></div><p class="note">{e(self.L["grey"])}</p>'
            else:
                mark = {"right": self.L["list_do"], "wrong": self.L["list_dont"]}.get(s["kind"])
                rest += f'<figure{" class=full" if s["kind"] in ("plan", "section", "callout", "back", "silhouette") else ""}>{f"<b class=mark>{e(mark)}</b>" if mark else ""}{fig}</figure>'
        return main + (f'<div class="studies">{rest}</div>' if rest else "")

    # ---- page

    def direction(self, n, d):
        L, palette = self.L, d.get("palette", [])
        for k, t in enumerate(d.get("type", [])):
            t["_stack"] = f"'{t['family']}', {t.get('fallback', 'sans-serif')}"
            if t.get("file"):
                self.fonts.append(f"@font-face{{font-family:'b{n}-{k}';font-weight:{t.get('file_weight', t.get('weight', 400))};src:url({data_uri(self.root / t['file'])})}}")
                t["_stack"] = f"'b{n}-{k}', {t.get('fallback', 'sans-serif')}"
        names, roles = {c["name"]: c["hex"] for c in palette}, {r["role"]: r for r in d.get("roles", [])}
        if roles:
            mode = self.brief.get("mode") if self.brief.get("mode") in self.modes(d) else self.modes(d)[0]
            base, ink, title = (names[roles[r][mode]] for r in ("background", "text", "text"))
        else:
            base = max(palette, key=lambda c: c.get("share", 0))["hex"] if palette else "#E8E8E6"
            ink = ink_on(base)
            strong = [c["hex"] for c in palette if contrast(c["hex"], base) >= 4.5]
            title = max(strong, key=lambda c: contrast(c, base)) if strong else ink
        head = d["type"][0] if d.get("type") else {"_stack": "inherit", "weight": 600}
        bar = "".join(f'<div style="flex:{max(c.get("share", 100 / len(palette)), 1.5)};background:{c["hex"]}"></div>' for c in palette)
        signature = "".join(f'<li><b>{e(g["sign"])}</b> {e(g["shown"])}{self.basis(g)}</li>' for g in d.get("signature", []))
        parts = {
            "signature": f"<ol>{signature}</ol>" if signature else "",
            "mix": self.rows(d.get("mix"), lambda m: aspect_label(m["aspect"], self.lang), lambda m: f'<b>{e(m["from"])}:</b> {e(m["choice"])}'),
            "motifs": self.rows(d.get("motifs"), lambda m: m["name"], lambda m: e(m["use"])),
            "rules": self.rows(d.get("principles"), lambda p: aspect_label(p["aspect"], self.lang), lambda p: f'<b>{e(p["rule"])}</b> {e(p["why"])}'),
            "plan": self.plans(d), "walls": "".join(wall_svg(w, L) for w in d.get("walls", [])),
            "lists": '<div class="lists">' + "".join(f'<div><h4>{e(L["list_" + k])}</h4><ul>{"".join(f"<li>{e(x)}</li>" for x in d[k])}</ul></div>' for k in ("do", "dont") if d.get(k)) + "</div>" if d.get("do") or d.get("dont") else ""}
        for key in ("palette", "materials", "type", "text_styles", "roles", "states", "scale", "shopping", "clothing", "breakdown"):
            parts[key] = getattr(self, key)(d)
        for key in CARDS:
            rows = d.get(key, [])
            if key == "lights":
                rows = [{**r, "name": f"{i}. {r['name']}"} for i, r in enumerate(rows, 1)]
            parts[key] = self.cards(key, rows)
        for key in TABLES:
            parts[key] = self.table(key, d.get(key, []))

        def blocks(keys):
            return "".join((f'<h3>{e(L[k])}</h3>' if k != "lists" else "") + parts[k] for k in keys if parts.get(k))
        front, back = (x.split() for x in ORDER[self.purpose].split("|"))
        back += [k for k in parts if k not in front + back]
        inner = blocks(back)
        back_html = f'<details><summary>{e(L["maker"])}</summary>{inner}</details>' if inner else ""
        anti = f'<p>{e(L["avoid"])}: {e(", ".join(d["anti_mood"]))}</p>' if d.get("anti_mood") else ""
        return (f'<section><header style="background:{base};color:{ink}"><h2 style="font-family:{e(head["_stack"])};font-weight:{head.get("weight", 400)};color:{title}">{e(d["name"])}</h2>'
                f'<p class="idea">{e(d["idea"])}</p><p class="mood">{e(", ".join(d.get("mood", [])))}</p>{anti}</header>{self.proofs(n, d) + self.images(d) if self.purpose in DIGITAL else self.images(d) + self.proofs(n, d)}'
                f'<div class="bar">{bar}</div><div class="body">{blocks(front)}{back_html}</div></section>')

    def plans(self, d):
        plan, L = d.get("plan"), self.L
        if not plan:
            return ""
        out = (f"<h4>{e(plan['name'])}</h4>" if plan.get("name") else "") + plan_svg(plan, L)
        for other in d.get("other_plans", []):
            out += f"<h4>{e(other['name'])}</h4>" + plan_svg({**plan, **other}, L)
        return out + f"<h4>{e(L['view'])}</h4>" + room_svg(plan, d.get("walls", []), L)

    def reference_board(self):
        """References grouped by subject, each with what to take and what to ignore."""
        L, groups = self.L, {}
        for rid, r in self.refs.items():
            groups.setdefault(r.get("subject", ""), []).append((self.numbers[rid], r))
        out = ""
        for subject, rows in groups.items():
            items = ""
            for n, r in rows:
                picture = f'<img src="{data_uri(self.root / r["image"])}" alt="{e(r["title"])}">' if r.get("image") else ""
                link = f'<a href="{e(r["url"])}" rel="noopener" target="_blank">{e(r["title"])}</a>' if r.get("url") else e(r["title"])
                by = ", ".join(e(r[k]) for k in ("creator", "year", "license") if r.get(k))
                items += (f'<li id="ref-{n}" value="{n}">{picture}<b>{link}</b>{f" ({by})" if by else ""}, <i>{e(L[r["read"]])}</i><br><span class="k">{e(L["take"])}</span> {e(r["takeaway"])}'
                          + (f'<br><span class="k">{e(L["ignore"])}</span> {e(r["ignore"])}' if r.get("ignore") else "") + "</li>")
            out += (f"<h4>{e(subject)}</h4>" if subject else "") + f'<ol class="refs">{items}</ol>'
        return f'<h3>{e(L["board"] if any(groups) else L["sources"])}</h3><div class="refboard">{out}</div>'

    def page(self):
        L, board, brief = self.L, self.board, self.brief
        sections = "".join(self.direction(n, d) for n, d in enumerate(board["directions"]))
        decisive = [p for p in board["prior"] if p.get("decisive")]

        def guesses(items):
            return self.rows(items, lambda p: L[p["verdict"]], lambda p: f'<b>{e(p["guess"])}</b> {e(p.get("now", ""))}')
        intro = f'<p><b>{e(L["concept"])}</b></p>' if brief["stage"] == "concept" else ""
        if any(r["status"] == "assumed" for d in board["directions"] for r in d.get("room", [])):
            intro += f'<p class="alert"><b>{e(L["unmeasured"])}</b></p>'
        for key, value in (("request", brief["request"]), ("audience", brief["audience"]), ("recommendation", board.get("recommendation")),
                           ("assumptions", brief.get("assumptions")), ("questions", brief.get("open_questions"))):
            if value:
                intro += (f'<p><b>{e(L[key])}</b></p><ul class="plain">' + "".join(f"<li>{e(v)}</li>" for v in value) + "</ul>") if isinstance(value, list) else f'<p><b>{e(L[key])}:</b> {e(value)}</p>'
        after = f'<p>{e(L["prior_after"])}</p>' if board["prior_written"] == "after" else ""
        top = f'<h3>{e(L["prior"])}</h3>{guesses(decisive)}' if decisive else ""
        rest = [p for p in board["prior"] if not p.get("decisive")]
        bottom = f'<h3>{e(L["prior"])}</h3>{after}{guesses(rest)}' if rest else after
        return (f'<!DOCTYPE html><html lang="{e(board.get("lang", "en"))}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{e(board["title"])}</title><style>{"".join(self.fonts)}{CSS}</style></head><body><main><h1>{e(board["title"])}</h1>{intro}{top}{sections}'
                f'{self.reference_board()}{bottom}</main><script>{FIT}</script></body></html>')


# Frames are scaled to the width they really get; without scripts the CSS below falls back to fixed steps.
FIT = """(function(){function f(){document.querySelectorAll('.frame').forEach(function(x){x.style.setProperty('--s',x.clientWidth/parseFloat(x.style.getPropertyValue('--w')))})}f();addEventListener('resize',f);addEventListener('beforeprint',function(){document.querySelectorAll('details').forEach(function(d){d.open=true})})})()"""

CSS = """
*{box-sizing:border-box}body{margin:0;background:#F4F4F2;color:#1B1B1A;font:16px/1.55 system-ui,sans-serif;overflow-wrap:break-word}
main{max-width:1080px;margin:auto;padding:28px 16px 64px}h1{font-size:1.5rem;line-height:1.2;margin:0 0 12px}
p{margin:0 0 10px;max-width:68ch}a{color:inherit}a:focus-visible,summary:focus-visible,.scroll:focus-visible{outline:3px solid #2457C5;outline-offset:2px}section{margin:32px 0;background:#fff}
header{padding:clamp(28px,7vw,76px) clamp(18px,5vw,56px)}h2{font-size:clamp(2.1rem,8vw,4.6rem);line-height:1.05;margin:0 0 20px;text-wrap:balance}
.idea{font-size:1.15rem}.mood{font-weight:600}.bar{display:flex;height:clamp(56px,10vw,110px)}
.body{padding:12px clamp(18px,5vw,56px) 40px}h3{font-size:1.25rem;margin:36px 0 14px}h4{font-size:1rem;margin:0 0 8px}
ul,ol{margin:0;padding-left:1.3em}.colours{list-style:none;padding:0;display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));margin-bottom:18px}
.colours li{display:flex;gap:12px}.chip{flex:0 0 52px;height:52px;border:1px solid #0002}.pair{padding:12px 14px;margin:14px 0 0}
.mats{display:grid;gap:24px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}.mat{display:flex;gap:16px}.ball{flex:0 0 84px;height:84px;border-radius:50%}
.sample{font-size:clamp(1.5rem,5vw,2.6rem);line-height:1.2;margin-bottom:6px}.spec{margin-bottom:24px}
dl{margin:0}.rule{padding:12px 0;border-top:1px solid #0002;display:grid;gap:4px 24px;grid-template-columns:9rem 1fr}dt{color:#5A5A57}dd{margin:0;max-width:68ch}
.cards{display:grid;gap:0 32px;grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr))}.card{padding:14px 0;border-top:1px solid #0002}.card p{margin:0 0 6px}.k{color:#5A5A57}
.lists{display:grid;gap:20px 32px;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));margin-top:32px}.basis{font-size:.82em;color:#5A5A57}
.scroll{overflow-x:auto;background:linear-gradient(90deg,#fff 30%,#fff0),linear-gradient(90deg,#fff0,#fff 70%) 100% 0,radial-gradient(farthest-side at 0 50%,#0003,#0000),radial-gradient(farthest-side at 100% 50%,#0003,#0000) 100% 0;background-repeat:no-repeat;background-size:40px 100%,40px 100%,14px 100%,14px 100%;background-attachment:local,local,scroll,scroll}
table{border-collapse:collapse;min-width:100%;font-size:.95rem}th,td{text-align:left;vertical-align:top;padding:9px 16px 9px 0;border-top:1px solid #0002;min-width:7.5rem;overflow-wrap:normal}th{font-weight:600}
td i{display:inline-block}.dot{display:inline-block;width:16px;height:16px;border:1px solid #0003;margin-right:8px;vertical-align:-2px}
.tiles{display:grid;gap:20px}.tile{padding:24px;border:1px solid #0002}.states{display:flex;flex-wrap:wrap;gap:18px;margin-bottom:18px}.states small{display:block;margin-bottom:5px}.fake{display:block;padding:11px 12px;min-width:150px}
.btn{display:inline-block;padding:12px 18px;font-weight:600;white-space:nowrap}.plan{width:100%;height:auto;font-family:inherit;display:block;margin-bottom:10px}.key{display:inline-block;width:18px;height:18px;text-align:center;font-size:12px;line-height:18px;font-weight:700}
figure{margin:0}figure img{display:block;width:100%;max-height:1100px;object-fit:contain;background:#ECEBE7}figcaption{padding:10px clamp(18px,5vw,56px);font-size:.9rem;color:#4A4A47}
.studies{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}.studies figcaption{padding:8px 16px}.mark{display:block;padding:8px 16px}.grey{filter:grayscale(1)}.greys{display:flex;align-items:flex-end;gap:16px;padding:0 clamp(18px,5vw,56px)}.greys img{width:min(440px,62%)}.greys .small{width:150px;min-width:0;flex:0 1 150px}.note{padding:8px clamp(18px,5vw,56px);font-size:.9rem;color:#4A4A47;max-width:none}
.shots{display:flex;flex-wrap:wrap;gap:24px;padding:24px clamp(12px,4vw,40px);background:#ECEBE7}.shot{width:min(100%,300px)}.shot.wide{width:100%}.pairs .shot:not(.wide){width:min(100%,230px)}.pairs .shot.wide{flex:1 1 560px;width:auto;min-width:min(100%,420px)}.plain{margin-bottom:12px}.alert{padding:12px 14px;border:2px solid #8A4B12;background:#FFF6EA}.sheet{display:flex;gap:20px;border-top:2px solid #0003;padding:18px 0}.sheet>div{flex:1;min-width:0}.sheet img{width:130px;object-fit:contain;align-self:flex-start}.box{width:15px;height:15px;border:1.5px solid;display:inline-block;margin-top:4px}.more{margin:6px 0;border:0}.more summary{font-size:.95rem;padding:10px 0}.full{grid-column:1/-1}.msg{padding:12px 14px;margin:0}.msg small{display:block}.people{grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr))}.person{display:flex;gap:16px}.person img{width:110px;object-fit:contain;align-self:flex-start}.person>div{min-width:0}.shot figcaption{padding:8px 0}
.frame{--s:calc(312/var(--w));position:relative;overflow:hidden;width:100%;height:calc(var(--h)*var(--s)*1px);background:#fff}.frame iframe{border:0;width:calc(var(--w)*1px);height:calc(var(--h)*1px);transform:scale(var(--s));transform-origin:0 0}
.frame.wide{--s:calc(960/var(--w));width:100%}@media(max-width:1080px){.frame.wide{--s:calc(700/var(--w))}}@media(max-width:780px){.frame.wide{--s:calc(330/var(--w))}}
details{margin-top:36px;border-top:2px solid #0003}summary{padding:16px 0;font-weight:600;font-size:1.1rem;cursor:pointer}
.shop{list-style:none;padding:0;margin-top:14px}.shop li{display:grid;grid-template-columns:1.4rem 1fr auto;gap:10px;padding:11px 0;border-top:1px solid #0002}.price{text-align:right;max-width:10.5rem}.wall{columns:2 260px;margin-bottom:14px}.card>img{max-width:100%;max-height:260px;margin-bottom:8px}.n{color:#5A5A57}
.refboard{columns:2 330px;column-gap:40px}.refboard h4{margin-top:14px;break-after:avoid}.refs li{margin-bottom:14px;break-inside:avoid}.refs img{display:block;max-width:100%;max-height:320px;margin-bottom:6px}
@media(max-width:560px){.sheet{display:block}.sheet img{margin-bottom:10px}.rule{grid-template-columns:1fr}}@media print{.sheet{break-before:page}.scroll{overflow:visible;background:none}table{table-layout:fixed;font-size:.75rem}th,td{min-width:0;overflow-wrap:anywhere}details>*{display:block}header,.chip,.bar div{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""
