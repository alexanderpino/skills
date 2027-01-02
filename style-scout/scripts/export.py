"""Everything that is not the board itself: markdown, tokens, CSS, native theme files, shopping list."""
import base64
import csv
import io
import re
from urllib.parse import quote

from common import contrast, ink_on, linear, money, px, slug, totals
from schema import DIGITAL, ORDER, PAIRS, ROWS, aspect_label, labels


def with_mode(page, mode):
    """Show a proof in the mode the direction was designed for."""
    return page.replace("<html", f'<html data-theme="{mode}"', 1) if mode in ("light", "dark") else page


def stack(t):
    return [t["family"]] + [f.strip().strip("'\"") for f in t.get("fallback", "sans-serif").split(",")]


def css_stack(t):
    return ", ".join(f if f in ("serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy", "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded") else f'"{f}"' for f in stack(t))


def font_css(d, root, embed=False):
    out, seen = "", set()
    for t in d.get("type", []):
        key = (t["family"], t.get("file"), t.get("file_weight", t.get("weight")))
        if t.get("file") and key not in seen:
            seen.add(key)
            name = t["file"].split("/")[-1]
            src = f"data:font/{name.split('.')[-1]};base64,{base64.b64encode((root / t['file']).read_bytes()).decode()}" if embed else f"fonts/{name}"
            out += f"@font-face {{ font-family: \"{t['family']}\"; src: url(\"{src}\"); font-weight: {t.get('file_weight', t.get('weight', 400))}; font-display: swap; }}\n"
    return out


def build_css(d):
    lines = [f"--color-{slug(c['name'])}: {c['hex'].lower()};" for c in d.get("palette", [])]
    lines += [f"--font-{slug(t['role'])}: {css_stack(t)};" for t in d.get("type", [])]
    lines += [f"--{s['kind']}-{slug(s['name'])}: {s['value']};" for s in d.get("scale", [])]
    fonts = {t["role"]: t for t in d.get("type", [])}
    for s in d.get("text_styles", []):
        k, t = slug(s["name"]), fonts[s["font"]]
        lines += [f"--type-{k}: {s.get('weight', t.get('weight', 400)):g} {s['size']}/{s['line']:g} var(--font-{slug(s['font'])});", f"--type-{k}-tracking: {s.get('tracking', 'normal')};"]
        lines += [f"--type-{k}-measure: {s['measure']};"] if s.get("measure") else []
    modes = {m: [f"--role-{slug(r['role'])}: var(--color-{slug(r[m])});" for r in d.get("roles", []) if m in r] for m in ("light", "dark")}
    light, dark = modes["light"], modes["dark"]

    def block(selector, rows, pad=""):
        return f"{pad}{selector} {{\n" + "".join(f"{pad}  {x}\n" for x in rows) + f"{pad}}}\n"
    both = light and dark
    css = block(":root", lines + (light or dark) + [f"color-scheme: {'light dark' if both else 'light' if light else 'dark'};"])
    if both:
        css += "@media (prefers-color-scheme: dark) {\n" + block(':root:not([data-theme="light"])', dark, "  ") + "}\n"
        css += block(':root[data-theme="dark"]', dark + ["color-scheme: dark;"]) + block(':root[data-theme="light"]', ["color-scheme: light;"])
    css += "@media (prefers-reduced-motion: reduce) {\n  *, ::before, ::after { animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; }\n}\n"
    for s in d.get("text_styles", []):
        k = slug(s["name"])
        css += f".type-{k} {{ font: var(--type-{k}); letter-spacing: var(--type-{k}-tracking);{f' max-width: var(--type-{k}-measure);' if s.get('measure') else ''} }}\n"
    return css


def colour_token(hex_colour, description=""):
    value = {"colorSpace": "srgb", "components": [round(int(hex_colour[i:i + 2], 16) / 255, 4) for i in (1, 3, 5)], "hex": hex_colour.lower()}
    return {"$type": "color", "$value": value, **({"$description": description} if description else {})}


def dimension(value, kind="dimension"):
    """DTCG sizes hold one number in px or rem (or ms, s). A fluid size exports its maximum and keeps the original beside it."""

    m = re.fullmatch(r"(-?\d*\.?\d+)(px|rem|ms|s)", value)
    if m:
        n = float(m.group(1))
        return {"$type": kind, "$value": {"value": int(n) if n == int(n) else n, "unit": m.group(2)}}
    return {"$type": "dimension", "$value": {"value": px(value) if value != "0" else 0, "unit": "px"}, "$extensions": {"style-scout.css": value}}


def build_tokens(d, purpose):
    """Design Tokens Community Group format, 2025.10. Values without a standard type sit under $extensions."""
    tokens = {"color": {slug(c["name"]): colour_token(c["hex"], c["role"]) for c in d.get("palette", [])}}
    for mode in ("light", "dark"):
        roles = {slug(r["role"]): {"$type": "color", "$value": f"{{color.{slug(r[mode])}}}"} for r in d.get("roles", []) if mode in r}
        if roles:
            tokens.setdefault("role", {})[mode] = roles
    fonts = {t["role"]: t for t in d.get("type", [])}
    for t in fonts.values():
        tokens.setdefault("font", {})[slug(t["role"])] = {"$type": "fontFamily", "$value": stack(t)}
    for s in d.get("text_styles", []):
        t = fonts[s["font"]]
        value = {"fontFamily": f"{{font.{slug(s['font'])}}}", "fontSize": dimension(s["size"])["$value"], "fontWeight": s.get("weight", t.get("weight", 400)),
                 "letterSpacing": {"value": tracking(s), "unit": "px"}, "lineHeight": s["line"]}
        tokens.setdefault("text", {})[slug(s["name"])] = {"$type": "typography", "$value": value, "$description": s["use"], **({"$extensions": {"style-scout.css": s["size"]}} if "clamp" in s["size"] else {})}
    for s in d.get("scale", []):
        tokens.setdefault(s["kind"], {})[slug(s["name"])] = dimension(s["value"], "duration" if s["kind"] == "duration" else "dimension")
    if d.get("materials") and purpose == "game":
        tokens["material"] = {slug(m["name"]): {**colour_token(m["hex"], m["wear"]), "$extensions": {"style-scout.pbr": {
            "baseColorLinear": [round(c, 4) for c in linear(m["hex"])], "roughness": m["roughness"], "metallic": m["metallic"], **{k: m[k] for k in ("tiling", "extra") if m.get(k)}}}} for m in d["materials"]}
    return tokens


def camel(text):
    first, *rest = slug(text).split("-")
    name = first + "".join(w.capitalize() for w in rest)
    return name if name[0].isalpha() else "c" + name


SWIFT_WEIGHTS = ("ultraLight", "thin", "light", "regular", "medium", "semibold", "bold", "heavy", "black")


def tracking(s):
    """Letter spacing in px."""
    m = re.fullmatch(r"(-?\d*\.?\d+)(em|px|rem)", str(s.get("tracking", "")))
    return round(float(m.group(1)) * {"em": px(s["size"]), "px": 1, "rem": 16}[m.group(2)], 3) if m else 0


def seconds(value):
    return float(value[:-2]) / 1000 if value.endswith("ms") else float(value.rstrip("s") or 0)


def swift(d):
    names, roles, both = {c["name"]: c["hex"][1:].upper() for c in d["palette"]}, d["roles"], all("light" in r and "dark" in r for r in d["roles"])
    fonts, out = {t["role"]: t for t in d["type"]}, ["// Generated by style-scout from board.json. Starting point: compile and review before use.", "// Needs the fonts as TTF or OTF in the app bundle; WOFF2 does not load there.", "import SwiftUI", "", "enum Theme {"]
    for r in roles:
        light, dark = names[r.get("light", r.get("dark"))], names[r.get("dark", r.get("light"))]
        out.append(f"    static let {camel(r['role'])} = Color(light: 0x{light}, dark: 0x{dark})" if both else f"    static let {camel(r['role'])} = Color(hex: 0x{light})")
    out.append("")
    for s in d.get("text_styles", []):
        out.append(f"    /// {s['use']}. Line height {s['line']:g}. Grows with the reader's text size.")
        t, size = fonts[s["font"]], px(s["size"])
        weight = s.get("weight", t.get("weight", 400))
        out.append(f"    static let {camel(s['name'])}Text = Font.custom(\"{t['family']}\", size: {size:g}, relativeTo: .{s.get('ios', 'body')}).weight(.{SWIFT_WEIGHTS[min(8, max(0, round(weight / 100) - 1))]})")
        out.append(f"    static let {camel(s['name'])}Tracking: CGFloat = {tracking(s):g}  // .tracking(...)")
        out.append(f"    static let {camel(s['name'])}LineSpacing: CGFloat = {max(0, size * (s['line'] - 1.2)):.1f}  // .lineSpacing(...), on top of the font's own; wrap in @ScaledMetric so that it grows with the text")
        out += [f"    // {size:g} pt gets huge at accessibility sizes: limit it with .dynamicTypeSize(...DynamicTypeSize.accessibility1)"] if size > 40 else []
    out += [f"    static let {camel(s['kind'] + '-' + s['name'])}: CGFloat = {px(s['value']):g}" for s in d.get("scale", []) if s["kind"] in ("space", "radius", "border")]
    out += [f"    static let {camel(s['kind'] + '-' + s['name'])}: Double = {seconds(s['value']):g}" for s in d.get("scale", []) if s["kind"] == "duration"]
    out += ["}", "", "extension Color {", "    init(hex: UInt32) {", "        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255, blue: Double(hex & 0xFF) / 255)", "    }"]
    if both:
        out += ["    init(light: UInt32, dark: UInt32) {", "        self.init(UIColor { $0.userInterfaceStyle == .dark ? UIColor(Color(hex: dark)) : UIColor(Color(hex: light)) })", "    }"]
    return "\n".join(out + ["}"]) + "\n"


M3 = {"background": ("background", "inverseOnSurface"), "surface": ("surface", "surfaceVariant", "surfaceContainerLowest", "surfaceContainerLow", "surfaceContainer", "surfaceContainerHigh", "surfaceContainerHighest"),
      "text": ("onBackground", "onSurface", "inverseSurface"), "text-muted": ("onSurfaceVariant",), "border": ("outline", "outlineVariant"),
      "action": ("primary", "secondary", "tertiary", "surfaceTint"), "on-action": ("onPrimary", "onSecondary", "onTertiary", "inversePrimary"), "danger": ("error",),
      # what Compose uses for the selected tab, chips and the floating button; own roles with these names win
      "action-soft": ("primaryContainer", "secondaryContainer", "tertiaryContainer"), "on-action-soft": ("onPrimaryContainer", "onSecondaryContainer", "onTertiaryContainer")}


def kotlin(d):
    names, out = {c["name"]: c["hex"][1:].upper() for c in d["palette"]}, [
        "// Generated by style-scout from board.json. Starting point: compile and review before use.", "package theme", "", "import androidx.compose.material3.darkColorScheme",
        "import androidx.compose.material3.lightColorScheme", "import androidx.compose.ui.graphics.Color", "import androidx.compose.ui.text.TextStyle", "import androidx.compose.ui.text.font.FontWeight",
        "import androidx.compose.ui.unit.dp", "import androidx.compose.ui.unit.sp", ""]
    for m in ("light", "dark"):
        known = {r["role"] for r in d["roles"]}
        soft = [] if {"action-soft", "on-action-soft"} <= known else [{**r, "role": r["role"] + "-soft"} for r in d["roles"] if r["role"] in ("action", "on-action")]
        rows = [f"    {slot} = Color(0xFF{names[r[m]]})," for r in [r for r in d["roles"] if not (soft and r["role"].endswith("action-soft"))] + soft if m in r for slot in M3.get(r["role"], ())]
        extra = [f"val {camel(r['role'])}{m.capitalize()} = Color(0xFF{names[r[m]]})" for r in d["roles"] if m in r and r["role"] not in M3]
        if rows:
            error = next((names[r[m]] for r in d["roles"] if m in r and r["role"] == "danger"), None)
            rows += [f"    onError = Color(0xFF{ink_on('#' + error)[1:]}),", f"    errorContainer = Color(0xFF{error}),", f"    onErrorContainer = Color(0xFF{ink_on('#' + error)[1:]}),"] if error else []
            out += [f"val {m.capitalize()}Colors = {m}ColorScheme("] + rows + [")"] + extra + [""]
    out.append("// Load the fonts (TTF or OTF, not WOFF2) as a FontFamily and add fontFamily = ... to each style.")
    fonts = {t["role"]: t for t in d["type"]}
    for s in d.get("text_styles", []):
        out.append(f"val {camel(s['name'])}Text = TextStyle(fontSize = {px(s['size']):g}.sp, lineHeight = {px(s['size']) * s['line']:g}.sp, fontWeight = FontWeight({s.get('weight', fonts[s['font']].get('weight', 400)):g}), letterSpacing = {tracking(s):g}.sp) // {fonts[s['font']]['family']}: {s['use']}")
    out += [f"val {camel(s['kind'] + '-' + s['name'])} = {px(s['value']):g}.dp" for s in d.get("scale", []) if s["kind"] in ("space", "radius", "border")]
    out += [f"const val {camel(s['kind'] + '-' + s['name'])}Ms = {seconds(s['value']) * 1000:.0f}" for s in d.get("scale", []) if s["kind"] == "duration"]
    return "\n".join(out) + "\n"


def build_csv(d, lang):
    L, buffer = labels(lang), io.StringIO()
    writer = csv.writer(buffer, delimiter=";" if lang == "nl" else ",")

    def num(v):
        return f"{v:.2f}".replace(".", ",") if lang == "nl" else f"{v:.2f}"

    def safe(v):
        return "'" + v if v and str(v)[0] in "=+-@\t" else v
    writer.writerow([L["priority"], L["shopping"], L["spec"], L["number"], f"min {L['unit']}", f"max {L['unit']}", f"min {L['sum']}", f"max {L['sum']}", L["price"], "url", L["calculation"], L["delivery"], L["search"], L["alternative"], L["bought"]])
    for i in sorted((i for i in d["shopping"] if not i.get("have")), key=lambda i: i.get("priority", 2)):
        n, low, high = i.get("number", 1), i["low"], i.get("high", i["low"])
        writer.writerow([i.get("priority", 2), safe(i["item"]), safe(i.get("spec", "")), num(n) if n != int(n) else int(n), num(low), num(high), num(low * n), num(high * n), L[i["price"]], i.get("url", ""), safe(i.get("calculation", "")), safe(i.get("delivery", "")), safe(i.get("search", "")), safe(i.get("alternative", "")), ""])
    return buffer.getvalue()


def link(path):
    return quote(str(path).split("/")[-1])


def build_model_briefs(board, lang):
    """One brief per object, for whoever models it: what the style demands, which sources to start from, what is still unknown."""
    L, purpose, files = labels(lang), board["brief"]["purpose"], {}
    refs = {r["id"]: r for r in board["references"]}
    for d in board["directions"]:
        sub = f"{slug(d['name'])}/" if len(board["directions"]) > 1 else ""
        for m in d.get("models", []):
            out = [f"# {m['name']}", "", f"{L['request']}: {board['brief']['request']}", "", f"{d['name']}: {d['idea']}", ""]
            uses = [u.lower() for u in m.get("uses", [])]

            def mine(rows, field):
                return [r for r in rows if not uses or r[field].lower() in uses]
            skip = ("name", "signs", "uses", "image", "parts")
            out += [f"- {L.get(f, f)}: {L.get(m[f], m[f]) if f == 'status' else m[f]}" for f in ROWS["models"][0] if f not in skip and m.get(f)]
            out += ["", f"## {L['parts']}", ""] + [f"- {p}" for p in m["parts"]] if m.get("parts") else []
            up = "../../" if sub else "../"
            out += ["", f"![{m['name']}]({up}img/{sub}{link(m['image'])})"] if m.get("image") else []
            key = next((s for s in d.get("studies", []) if s["kind"] in ("key", "room")), None)
            out += ["", f"{L['key_image']}:", "", f"![{key['caption']}]({up}img/{sub}{link(key['image'])})"] if key else []
            if uses and mine(d.get("lighting", []), "state"):
                out += ["", f"## {L['lighting']}", ""] + [f"- **{x['state']}**: {x['key']}; {x['contrast']}; {x['atmosphere']}" for x in mine(d["lighting"], "state")]
            if uses and mine(d.get("tech", []), "item"):
                out += ["", f"## {L['tech']}", ""] + [f"- {t['item']}: {t['value']} ({L.get(t['status'], t['status'])})" for t in mine(d["tech"], "item")]
            signs = [f"- {x}" for x in m["signs"]] if m.get("signs") else [f"- **{g['sign']}** {g['shown']}" for g in d.get("signature", [])]
            out += ["", f"## {L['signature']}", ""] + signs + (["", f"{L['avoid']}: {', '.join(d['anti_mood'])}"] if d.get("anti_mood") else [])
            if mine(d.get("materials", []), "name"):
                out += ["", f"## {L['materials']}", "", f"| | Hex | {L['roughness']} | {L['metallic']} | {L['wear']} |", "|---|---|---|---|---|"]
                out += [f"| {x['name']} | {x['hex']} | {x.get('roughness', '')} | {x.get('metallic', '')} | {x['wear']} |" for x in mine(d["materials"], "name")]
            out += ["", f"## {L['sources']}", ""] * any(b in refs for b in m["basis"]) + [f"- {refs[b]['title']}, {refs[b].get('creator', '')} {refs[b].get('url', '')} ({L[refs[b]['read']]}): {refs[b]['takeaway']}" for b in m["basis"] if b in refs]
            out += ["", L["model_gap"]]
            files[f"models/{sub}{slug(m['name'])}.md"] = "\n".join(out) + "\n"
    return files


def build_markdown(board, lang):
    L, brief = labels(lang), board["brief"]
    purpose, cur = brief["purpose"], brief.get("currency", "€")
    numbers = {r["id"]: i for i, r in enumerate(board["references"], 1)}

    def basis(item):
        return " [" + ", ".join(str(numbers.get(b, L["inferred"])) for b in item["basis"]) + "]" if item.get("basis") else ""

    def cell(v):
        return (", ".join(v) if isinstance(v, list) else str(v)).replace("|", "\\|").replace("\n", " ")

    def span(i):
        n, low, high = i.get("number", 1), i["low"], i.get("high", i["low"])
        return f"{low * n:g}" + (f"-{high * n:g}" if high != low else "")

    def table(heads, rows):
        return ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)] + ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows]
    out = [f"# {board['title']}", ""]
    for key, value in (("request", brief["request"]), ("audience", brief["audience"]), ("recommendation", board.get("recommendation")), ("assumptions", brief.get("assumptions")), ("questions", brief.get("open_questions"))):
        out += ([f"{L[key]}:", ""] + [f"- {v}" for v in value] + [""] if isinstance(value, list) else [f"{L[key]}: {value}", ""]) if value else []
    for d in board["directions"]:
        sub = f"{slug(d['name'])}/" if len(board["directions"]) > 1 else ""
        out += [f"## {d['name']}", "", d["idea"], "", ", ".join(d.get("mood", [])), ""]
        out += [f"{L['avoid']}: {', '.join(d['anti_mood'])}", ""] if d.get("anti_mood") else []
        for s in d.get("studies", []):
            out += [f"![{s['caption']}](img/{sub}{link(s['image'])})", "", s["caption"], ""]
        out += [f"- [{p['name']}](proof/{sub}{link(p['file'])}): {p['shows']} {p.get('learned', '')}" for p in d.get("proof", [])] + ([""] if d.get("proof") else [])
        names, roles = {c["name"]: c["hex"] for c in d.get("palette", [])}, {r["role"]: r for r in d.get("roles", [])}
        parts = {
            "signature": [f"{i}. **{g['sign']}** {g['shown']}{basis(g)}" for i, g in enumerate(d.get("signature", []), 1)],
            "mix": [f"- **{aspect_label(m['aspect'], lang)}** ({m['from']}): {m['choice']}{basis(m)}" for m in d.get("mix", [])],
            "motifs": [f"- **{m['name']}**: {m['use']}{basis(m)}" for m in d.get("motifs", [])],
            "rules": [f"- **{aspect_label(p['aspect'], lang)}**: {p['rule']} {p['why']}{basis(p)}" for p in d.get("principles", [])],
            "lists": [f"- {L['list_' + k]}: {x}" for k in ("do", "dont") for x in d.get(k, [])]}
        if names:
            parts["palette"] = table(["", "Hex", "", "%", ""], [(c["name"], f"`{c['hex'].upper()}`", ", ".join(filter(None, [c["role"], c.get("finish")])), c.get("share", ""), basis(c)) for c in d["palette"]])
        if roles:
            def value(r, m):
                if m not in r:
                    return ""
                on = dict.fromkeys(list(PAIRS.get(r["role"], ((), 0))[0]) + r.get("on", []))
                return f"{r[m]} `{names[r[m]].upper()}` " + ", ".join(f"{contrast(names[r[m]], names[roles[o][m]]):.1f}:1 {L['on']} {o}" for o in on if o in roles)
            parts["roles"] = table(["", L["light_mode"], L["dark_mode"]], [(f"`{r['role']}`", value(r, "light"), value(r, "dark")) for r in roles.values()])
        if d.get("plan"):
            p = d["plan"]
            parts["plan"] = [f"{p['width']} x {p['depth']} cm", ""] + [f"- {i['name']}: {i['w']} x {i['d']} cm, x {i['x']}, y {i['y']}" for i in p["items"]] + [f"- {L.get(q['kind'], q['kind'])} {q.get('n', q.get('name', ''))}: x {q['x']}, y {q['y']}" for q in p.get("points", [])]
        if d.get("walls"):
            parts["walls"] = [f"- **{w['name']}** ({w['width']} x {w['height']} cm): " + ", ".join(f"{i['name']} {i['w']} x {i['h']}" for i in w["items"]) + f". {w.get('note', '')}" for w in d["walls"]]
        if d.get("shopping"):
            t = totals(d["shopping"])
            parts["shopping"] = table([L["priority"], "", L["spec"], L["number"], L["price"], "", L["alternative"]], [
                (i.get("priority", ""), i["item"], i.get("spec", ""), i.get("number", 1), L["have"] if i.get("have") else f"{cur} {span(i)}", "" if i.get("have") else f"{L[i['price']]} {i.get('url', '')}", i.get("alternative", ""))
                for i in sorted(d["shopping"], key=lambda i: i.get("priority", 9))]) + [""] + [f"{L[k]}: {money(t[k][0], cur, lang)} - {money(t[k][1], cur, lang)}  " for k in ("essential", "keep", "total")] + [L["found_share"].format(t["found"])]
        for part, (fields, _) in ROWS.items():
            if d.get(part) and part not in parts and part not in ("studies", "proof", "principles"):
                used = [f for f in fields if f != "image" and any(f in r for r in d[part])]
                heads = [L["fallback_content"] if (part, f) == ("content", "fallback") else L.get(f, f) if k else "" for k, f in enumerate(used)]
                pictures = [f"![{r['who']}](img/{sub}{link(r['image'])})" for r in d[part] if r.get("image")] if part == "clothing" else []
                parts[part] = pictures + [""] * bool(pictures) + table(heads + [""], [[L.get(r.get(f), r.get(f)) if f in ("status", "certainty", "from", "seen", "price") and isinstance(r.get(f), str) else r.get(f, "") for f in used] + [basis(r)] for r in d[part]])
        order = ORDER[purpose].replace("|", "").split()
        for key in order + [k for k in parts if k not in order]:
            if parts.get(key):
                out += [f"### {L.get(key, key)}" if key != "lists" else f"### {L['list_do']} / {L['list_dont']}", ""] + parts[key] + [""]
    out += [f"## {L['prior']}", ""] + ([L["prior_after"], ""] if board["prior_written"] == "after" else []) + [f"- {L[p['verdict']]}: {p['guess']} {p.get('now', '')}{basis(p)}" for p in board["prior"]] + [""]
    out += [f"## {L['sources']}", ""] + [f"{i}. {r['title']}, {r.get('creator', '')} {r.get('url', '')} ({L[r['read']]}). {L['take']}: {r['takeaway']} {L['ignore'] + ': ' + r['ignore'] if r.get('ignore') else ''}" for i, r in enumerate(board["references"], 1)]
    return "\n".join(out) + "\n"
