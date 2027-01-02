"""Small helpers shared by the other modules."""
import html
import re
import unicodedata

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
SIZE = re.compile(r"^(0|\d*\.?\d+(px|rem|ms|s))$")
TRACKING = re.compile(r"^(normal|0|-?\d*\.?\d+(em|px|rem))$")
CLAMP = re.compile(r"^clamp\(\s*[\d.]+(px|rem)\s*,[\d.\s+*a-z%-]+,\s*[\d.]+(px|rem)\s*\)$")


def e(value):
    return html.escape(str(value), quote=True)


def linear(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]


def luminance(hex_colour):
    r, g, b = linear(hex_colour)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def ink_on(hex_colour):
    return max(("#111111", "#FFFFFF"), key=lambda ink: contrast(ink, hex_colour))


def slug(text):
    plain = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    out = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    return out or "u" + "".join(f"{ord(c):x}" for c in str(text))[:16]


def money(value, currency, lang="en"):
    text = f"{value:,.0f}"
    return e(f"{currency} {text.replace(',', '.') if lang == 'nl' else text}")


def px(value):
    """Largest size in px that a CSS size can become; used for exports that cannot hold a fluid size."""
    found = re.findall(r"([\d.]+)(px|rem)", str(value))
    return max((float(n) * (16 if u == "rem" else 1) for n, u in found), default=16.0)


def totals(items):
    """Sums as (low, high). 'essential' leaves out what most people already own; that is what the budget is tested against."""
    def add(rows):
        return (sum(i.get("number", 1) * i.get("low", 0) for i in rows), sum(i.get("number", 1) * i.get("high", i.get("low", 0)) for i in rows))
    buy = [i for i in items if not i.get("have")]
    keep = [i for i in buy if not i.get("if_missing")]
    new = [i for i in keep if i.get("price") != "second-hand" and not re.search(r"reserve|onvoorzien|contingency", i["item"], re.I)]
    base = add(new)[0]
    return {"total": add(buy), "keep": add(keep), "essential": add([i for i in keep if i.get("priority", 2) == 1]),
            "found": round(100 * add([i for i in new if i.get("price") == "found"])[0] / base) if base else 100}
