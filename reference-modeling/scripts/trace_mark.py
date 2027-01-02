#!/usr/bin/env python3
"""Logo, lettering, number, emblem or inlay as clean curves: straight strokes straight, corners sharp, parallel edges parallel.

usage: trace_mark.py mark.svg out.json --width MM [--fill COLOUR]                  best: the real drawing (needs numpy); width of that colour
       trace_mark.py photo.jpg out.json --corners X Y X Y X Y X Y --size W H     from a photo: a rectangle around the mark, lying in its
                 [--mark light|dark] [--curved] [--ignore-px 12]                 face: top left, top right, bottom right, bottom left; W H in mm
Look for the .svg first (press kit, Wikimedia Commons, a manual in PDF saved as SVG), then for the font (native.text), then for the
largest square-on photo. Tracing a photo comes last: one pixel is easily 2% of the height of a letter.
From a photo it finds the edges finer than a pixel, lays straight lines along straight edges, lets those meet in a sharp corner, makes
edges that are nearly parallel parallel, and keeps Bezier curves for the rest (--curved: only curves, for handwriting).
Writes out.json for native.extrude ("shapes", each with its openings; mm, y up, origin in the middle of --size) and out_check.png: the
photo squared up and large with the result over it, and the result alone. LOOK at it: count letters, openings and corners.
Exit 1 when the mark is too small on the photo (under 24 px high), or the curves lie more than a pixel off.
"""
import argparse, json, math, os, re, sys

import numpy as np

from common import text, told

BIG = 1200      # why: pixels; working size of the squared up picture, so that edges are found between pixels


def numbers(s):
    return [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", s or "")]


def matrix(s):
    M = np.eye(3)
    for name, v in re.findall(r"(\w+)\s*\(([^)]*)\)", s or ""):
        v, T = numbers(v), np.eye(3)
        if name == "matrix":
            T[:2] = [[v[0], v[2], v[4]], [v[1], v[3], v[5]]]
        elif name == "translate":
            T[:2, 2] = v[0], v[1] if len(v) > 1 else 0
        elif name == "scale":
            T[0, 0], T[1, 1] = v[0], v[-1]
        elif name == "rotate":
            c, s_ = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            T[:2, :2] = [[c, -s_], [s_, c]]
            if len(v) == 3:
                T[:2, 2] = np.array(v[1:]) - T[:2, :2] @ v[1:]
        elif name in ("skewX", "skewY"):
            T[(0, 1) if name == "skewX" else (1, 0)] = math.tan(math.radians(v[0]))
        M = M @ T
    return M


def arc(p, rx, ry, turn, large, sweep, q):
    """An SVG arc as cubic pieces."""
    if not rx or not ry or np.allclose(p, q):
        return [line(p, q)]
    t = math.radians(turn)
    R, r = np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]]), np.abs([rx, ry])
    d = R @ (p - q) / 2
    r = r * max(1, math.sqrt(((d / r) ** 2).sum()))
    low = (r[0] * d[1]) ** 2 + (r[1] * d[0]) ** 2
    c = (-1 if large == sweep else 1) * math.sqrt(max(0, (r[0] * r[1]) ** 2 - low) / low) * np.array([r[0] * d[1] / r[1], -r[1] * d[0] / r[0]])
    mid = R.T @ c + (p + q) / 2
    a, b = (math.atan2(v[1], v[0]) for v in ((d - c) / r, (-d - c) / r))
    w = b - a + (2 * math.pi if sweep and b < a else -2 * math.pi if not sweep and b > a else 0)
    n, out = max(1, math.ceil(abs(w) / (math.pi / 2) - 1e-9)), []
    h = 4 / 3 * math.tan(w / n / 4)
    for i in range(n):
        s, e = a + w * i / n, a + w * (i + 1) / n
        u = ((math.cos(s), math.sin(s)), (math.cos(s) - h * math.sin(s), math.sin(s) + h * math.cos(s)), (math.cos(e) + h * math.sin(e), math.sin(e) - h * math.cos(e)), (math.cos(e), math.sin(e)))
        out.append([R.T @ (np.array(v) * r) + mid for v in u])
    return out


def line(a, b):
    return [a, a + (b - a) / 3, a + (b - a) * 2 / 3, b]


def path(d):
    """Closed rings of cubic pieces."""
    rings, ring, p, first, last, cmd = [], [], np.zeros(2), np.zeros(2), None, ""
    words, i = [], 0
    for c, rest in re.findall(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)", d):
        if c in "Aa":      # its flags may stand without a space
            num_ = r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)[\s,]*"
            rest = " ".join(" ".join(m) for m in re.findall(num_ * 3 + r"([01])[\s,]*([01])[\s,]*" + num_ * 2, rest))
        words += [c, *re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", rest)]

    def take(n):
        nonlocal i
        i += n
        return np.array([float(w) for w in words[i - n:i]])

    def close():
        nonlocal ring
        if ring:
            rings.append(ring + ([line(p, first)] if np.linalg.norm(p - first) > 1e-9 else []))
        ring = []
    while i < len(words):
        if words[i].isalpha():
            cmd, i = words[i], i + 1
            if cmd in "zZ":
                close()
                p, last = first, None
                continue
        C, base = cmd.upper(), p if cmd.islower() else np.zeros(2)
        was, last = last, None
        if C == "M":
            close()
            p = first = base + take(2)
            cmd = "l" if cmd == "m" else "L"
            continue
        if C == "L":
            new = [line(p, base + take(2))]
        elif C == "H":
            new = [line(p, np.array([base[0] + take(1)[0], p[1]]))]
        elif C == "V":
            new = [line(p, np.array([p[0], base[1] + take(1)[0]]))]
        elif C in "CS":
            a = base + take(2) if C == "C" else 2 * p - was[1] if was and was[0] == "C" else p
            b = base + take(2)
            new, last = [[p, a, b, base + take(2)]], ("C", b)
        elif C in "QT":
            a = base + take(2) if C == "Q" else 2 * p - was[1] if was and was[0] == "Q" else p
            q = base + take(2)
            new, last = [[p, p + (a - p) * 2 / 3, q + (a - q) * 2 / 3, q]], ("Q", a)
        elif C == "A":
            v = take(7)
            if not {v[3], v[4]} <= {0, 1}:
                raise ValueError("an arc with its flags written together; save the drawing again from a drawing program")
            new = arc(p, v[0], v[1], v[2], bool(v[3]), bool(v[4]), base + v[5:])
        else:
            raise ValueError(f"unknown command {cmd} in a path")
        ring += new
        p = new[-1][3]
    close()
    return rings


def turns(q, p):
    """How often the closed line p winds around q."""
    a, b = p, np.roll(p, -1, 0)
    side = (b[:, 0] - a[:, 0]) * (q[1] - a[:, 1]) - (q[0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    return int(((a[:, 1] <= q[1]) & (b[:, 1] > q[1]) & (side > 0)).sum() - ((a[:, 1] > q[1]) & (b[:, 1] <= q[1]) & (side < 0)).sum())


def crossing(f, g=None):
    """Do two lines, or one with itself, cross?"""
    g_ = f if g is None else g
    a, b, c, d = f, np.roll(f, -1, 0), g_, np.roll(g_, -1, 0)
    if g is not None and ((f.max(0) < g.min(0)) | (g.max(0) < f.min(0))).any():
        return False
    x = lambda p, q, r: (q[:, None, 0] - p[:, None, 0]) * (r[None, :, 1] - p[:, None, 1]) - (q[:, None, 1] - p[:, None, 1]) * (r[None, :, 0] - p[:, None, 0])
    tiny = 1e-9 * np.ptp(f, 0).max() ** 2
    s1, s2, s3, s4 = x(a, b, c), x(a, b, d), x(c, d, a).T, x(c, d, b).T
    return bool(((s1 * s2 < 0) & (s3 * s4 < 0) & (np.minimum(abs(s1), abs(s2)) > tiny) & (np.minimum(abs(s3), abs(s4)) > tiny)).any())


def shown(rings, rule):
    """Those rings of one path that are a border between inside and outside, by its fill rule."""
    f = [flat(r, 8) for r in rings]
    out = []
    for i, p in enumerate(f):
        q = p[0]
        around = sum(turns(q, g) for j, g in enumerate(f) if j != i)
        size = np.ptp(p, 0).max() * 1e-4
        own = next((t for t in (turns(p[0] + size * np.array([math.cos(a), math.sin(a)]), p) for a in np.arange(8) * math.pi / 4) if t), 0)
        if rule == "evenodd" or (around == 0) != (around + own == 0):
            out.append(rings[i])
    return out


def drawn(name):
    """([(colour, rings, cut off by a clip or mask?)], what was left out) of an svg, all in the units of its viewBox."""
    import xml.etree.ElementTree as ET
    paths, no, root = [], set(), ET.fromstring(text(name))
    named = {e.get("id"): e for e in root.iter() if e.get("id")}
    css = {}
    for e in root.iter():
        if e.tag.rpartition("}")[2] == "style":
            for who, what in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", e.text or "", flags=re.S)):
                for w in who.split(","):
                    css.setdefault(w.strip(), {}).update(re.findall(r"([\w-]+)\s*:\s*([^;]+)", what))

    def walk(e, M, style, deep=0):
        tag = e.tag.rpartition("}")[2]
        if tag in ("defs", "clipPath", "mask", "metadata", "title", "desc", "style", "linearGradient", "radialGradient", "pattern", "marker") or tag == "symbol" and not style.get("used"):
            return
        keys = ("fill", "stroke", "display", "visibility", "opacity", "fill-opacity", "fill-rule", "clip-path", "mask")
        own = {k: e.get(k) for k in keys if e.get(k)}
        for w in (tag, *("." + c for c in (e.get("class") or "").split()), "#" + (e.get("id") or "")):
            own.update(css.get(w, {}))
        own.update(re.findall(r"([\w-]+)\s*:\s*([^;]+)", e.get("style") or ""))
        own = {k: v.replace("!important", "").strip().lower() for k, v in own.items()}
        see = float((numbers(own.get("opacity", "1")) or [1])[0])
        look = {**style, **own, "see": style.get("see", 1) * see, "used": False}
        if look.get("display") == "none":
            return
        M = M @ matrix(e.get("transform"))
        if own.get("mask", "none") != "none":
            look["clips"] = [*style.get("clips", ()), None]
        if own.get("clip-path", "none") != "none":      # a straight window that cuts nothing off does no harm: every pdf has them
            c = named.get(re.sub(r"^url\(['\"]?#|['\"]?\)$", "", own["clip-path"]))
            box = None
            if c is not None and len(c) == 1:
                k, N = c[0], M @ matrix(c.get("transform")) @ matrix(c[0].get("transform"))
                v = numbers(k.get("d"))
                if k.tag.endswith("rect"):
                    x, y, w, h = ((numbers(k.get(q)) or [0])[0] for q in ("x", "y", "width", "height"))
                    pts = [(x, y), (x + w, y + h)]
                elif k.tag.endswith("path") and not re.search(r"[CcSsQqTtAa]", k.get("d") or ""):
                    q = [flat(ring, 1) for ring in path(k.get("d"))]
                    q = q[0] if len(q) == 1 else np.zeros((0, 2))
                    pts = [q.min(0), q.max(0)] if len(q) and all(min(abs(p - q.min(0))[i], abs(p - q.max(0))[i]) < 1e-3 * np.ptp(q, 0).max() for p in q for i in (0, 1)) else []
                else:
                    pts = []
                if len(pts) and abs(N[0, 1]) + abs(N[1, 0]) < 1e-9:
                    b = np.array([(N @ [*p, 1])[:2] for p in pts])
                    box = b.min(0), b.max(0)
            look["clips"] = [*style.get("clips", ()), box]

        def g(k):

            if "%" in (e.get(k) or ""):
                sys.exit(f"refused: {tag} has {k} in %. Save the drawing with real sizes")
            return (numbers(e.get(k)) or [0])[0]
        d = e.get("d") if tag == "path" else None
        if tag in ("polygon", "polyline"):
            d = "M" + (e.get("points") or "") + "Z"
        elif tag == "rect":
            x, y, w, h = map(g, ("x", "y", "width", "height"))
            r, s = g("rx") or g("ry"), g("ry") or g("rx")
            d = f"M{x} {y}h{w}v{h}h{-w}z" if not r else f"M{x + r} {y}h{w - 2 * r}a{r} {s} 0 0 1 {r} {s}v{h - 2 * s}a{r} {s} 0 0 1 {-r} {s}h{2 * r - w}a{r} {s} 0 0 1 {-r} {-s}v{2 * s - h}a{r} {s} 0 0 1 {r} {-s}z"
        elif tag in ("circle", "ellipse"):
            x, y, r, s = g("cx"), g("cy"), g("r") or g("rx"), g("r") or g("ry")
            d = f"M{x - r} {y}a{r} {s} 0 1 0 {2 * r} 0a{r} {s} 0 1 0 {-2 * r} 0z"
        elif tag == "use":
            to = next((v for k, v in e.attrib.items() if k.rpartition("}")[2] == "href"), "")
            t = named.get(to[1:]) if to.startswith("#") else None
            if t is None or deep > 12:
                no.add("a shape kept elsewhere (use)")
            else:
                N, box = M @ matrix(f"translate({g('x')},{g('y')})"), numbers(t.get("viewBox"))
                if t.tag.endswith("symbol") and len(box) == 4 and g("width") and g("height"):
                    k = min(g("width") / box[2], g("height") / box[3])
                    N = N @ matrix(f"translate({(g('width') - k * box[2]) / 2},{(g('height') - k * box[3]) / 2}) scale({k}) translate({-box[0]},{-box[1]})")
                walk(t, N, {**look, "used": True}, deep + 1)
        elif tag in ("text", "image"):
            no.add(tag)
        fill = look.get("fill", "black")
        blind = fill in ("none", "transparent") or re.fullmatch(r"(?:rgba|hsla)\(.*[,/]\s*0*\.?0*%?\s*\)", fill) or look["see"] == 0 or look.get("visibility") in ("hidden", "collapse") or (numbers(look.get("fill-opacity", "1")) or [1])[0] == 0
        if d and blind:
            no.update({"lines without fill"} if look.get("stroke", "none") != "none" else ())
        elif d:
            rings = [r for r in ([[(M @ [*q, 1])[:2] for q in piece] for piece in ring] for ring in path(d)) if np.ptp(flat(r, 8), 0).max() > 0]
            fill = {"#000": "black", "#000000": "black", "#fff": "white", "#ffffff": "white", "currentcolor": "black"}.get(fill, fill)
            rings = shown(rings, look.get("fill-rule", "nonzero"))
            cut = False
            for box in look.get("clips", ()):
                if rings and box is None:
                    cut = True
                elif rings:
                    p = np.concatenate([flat(q, 8) for q in rings])
                    slack = .004 * np.ptp(p, 0).max()
                    if (p.max(0) < box[0]).any() or (p.min(0) > box[1]).any():
                        rings = []      # wholly outside the window
                    else:
                        cut |= bool((p.min(0) < box[0] - slack).any() or (p.max(0) > box[1] + slack).any())
            if rings:
                paths.append((fill, rings, cut))
        for k in e:
            walk(k, M, look, deep)
    walk(root, np.eye(3), {})
    return paths, no


def from_svg(name, want):
    paths, no = drawn(name)
    if any(cut for *_, cut in paths):
        sys.exit("refused: a clip path or mask cuts through shapes of this drawing. Cut the shapes themselves in a drawing program, then save again")
    paths = [p[:2] for p in paths]
    if no:
        print(f"NOTE  left out: {', '.join(sorted(no))}. In a drawing program turn text and strokes into paths, then save again")
    if not paths:
        sys.exit("refused: the drawing holds no filled shape")
    fills = list(dict.fromkeys(c for c, _ in paths))
    if len(fills) > 1 and want not in fills:
        sys.exit(f"the drawing has {len(fills)} colours: {', '.join(fills)}. Make them one by one, each with its own height or material: --fill \"{fills[-1]}\". A colour that is only the background is none of them")
    if len(fills) > 1:
        lo, hi = (lambda p: (p.min(0), p.max(0)))(np.concatenate([flat(r) for c, rs in paths if c == want for r in rs]))
    rings = []
    for c, rs in paths:
        if len(fills) == 1 or c == want:      # painted over the same colour changes nothing
            rings += [r for r in rs if not any(sum(turns(flat(r, 8)[0], flat(q, 8)) != 0 for q in rings) % 2 for _ in (0,))]
        elif rings:      # another colour painted on it takes a piece away
            f = [flat(q, 8) for q in rings]
            rings += [r for r in rs if sum(turns(flat(r, 8)[0], q) != 0 for q in f) % 2 and not any(crossing(flat(r, 8), q) for q in f)]
    f = [flat(r, 8) for r in rings]
    if any(crossing(p) for p in f) or any(crossing(p, q) for i, p in enumerate(f) for q in f[:i]):
        sys.exit("refused: shapes overlap or cross themselves. Unite them in a drawing program (Inkscape: Path, Union), then save again. For lettering in a font: native.text")
    return rings


# ---------------------------------------------------------------- photo
def squared(img, c, w, h, big=BIG):
    """What lies in the rectangle, seen square on; how many of its pixels one pixel of the photo covers; its pixels per unit of size."""
    import cv2
    up = big / max(w, h)
    W, H = int(round(w * up)), int(round(h * up))
    M = cv2.getPerspectiveTransform(c.astype(np.float32), np.float32([[0, 0], [W, 0], [W, H], [0, H]]))
    side = np.linalg.norm(np.roll(c, -1, 0) - c, axis=1)
    return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE), max(W / max(side[0], side[2]), H / max(side[1], side[3])), up


def soft(pic, mark):
    """0 for the ground, 1 for the mark, between the two along its edges."""
    import cv2
    f = pic.astype(np.float32) / 255
    lab, lit = cv2.cvtColor(f, cv2.COLOR_BGR2LAB), np.where(f > .04045, ((f + .055) / 1.055) ** 2.4, f / 12.92)      # a lens blurs light, not the numbers of sRGB
    h, w = lab.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y = x / w * 2 - 1, y / h * 2 - 1
    T = np.stack([np.ones_like(x), x, y, x * y, x * x, y * y], -1)
    rim = np.zeros((h, w), bool); k = max(3, int(.05 * min(h, w))); rim[:k] = rim[-k:] = True; rim[:, :k] = rim[:, -k:] = True
    rim &= np.linalg.norm(lab - np.median(lab[rim], 0), axis=2) < 25
    for img, high in ((lab, 0), (lit, 1)):      # light that falls off over the ground, told by the border
        c = np.linalg.lstsq(T[rim][::7], img[rim][::7], rcond=None)[0]
        ground = T @ c
        if high:
            img *= np.clip(ground.mean((0, 1)) / np.maximum(ground, 1e-3), .4, 2.5)
        else:
            img += ground.mean((0, 1)) - ground
    small = cv2.resize(lab, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA).reshape(-1, 3)
    cv2.setRNGSeed(1)
    kind = cv2.kmeans(small, 2, None, (3, 30, .1), 4, cv2.KMEANS_PP_CENTERS)[1].ravel()
    a, b = (np.median(small[kind == k], 0) for k in (0, 1))
    if np.linalg.norm(a - b) < 25:
        sys.exit("refused: mark and ground hardly differ in colour here. Another photo, or find it drawn")
    if (a[0] > b[0]) != (mark == "light"):
        a, b = b, a
    way = a - b
    s = np.clip(((lab - b) @ way) / (way @ way), 0, 1)
    if (s > .8).sum() > 50 and (s < .2).sum() > 50:
        a, b = np.median(lit[s > .8], 0), np.median(lit[s < .2], 0)
        way = a - b
        s = np.where((s > .02) & (s < .98), np.clip(((lit - b) @ way) / (way @ way), 0, 1), s)
    return s


def rims(s, px, least):
    """Rings where the mark is at half its strength, finer than a pixel."""
    import cv2
    s = np.pad(cv2.GaussianBlur(s, (0, 0), max(.6, .35 * px)), 2)
    cs, _ = cv2.findContours((s > .5).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    gy, gx = np.gradient(s)
    out = []
    for c in cs:
        if cv2.contourArea(c) < least * px * px or len(c) < 12:
            continue
        p = c.reshape(-1, 2).astype(np.float32)
        for _ in range(3):      # from the edge of a pixel to the place where it is really half
            v, a, b = (cv2.remap(m.astype(np.float32), p[:, 0], p[:, 1], cv2.INTER_LINEAR).ravel() for m in (s, gx, gy))
            g = np.c_[a, b]
            p = (p + np.clip(((.5 - v) / np.maximum((g ** 2).sum(1), 1e-5))[:, None] * g, -1.5, 1.5)).astype(np.float32)
        out.append(p.astype(float) - 1.5)
    return out


def along(q):
    """Best straight line: (middle, direction, offsets to one side)."""
    m = q.mean(0)
    w = np.linalg.svd(q - m, full_matrices=False)[2][0]
    w = w if w @ (q[-1] - q[0]) > 0 else -w
    return m, w, (q - m) @ (-w[1], w[0])


def strokes(p, px):
    """Stretches of a ring: (points, their middle part, straight?)."""
    import cv2
    n = len(p)

    def judge(q):
        cut = min(int(len(q) * .3), int(1.3 * px) + 1)      # the photo rounds corners: judge the middle
        mid = q[cut:len(q) - cut]
        if np.linalg.norm(q[-1] - q[0]) <= 4 * px or len(mid) <= 5:
            return mid, False
        off, k = along(mid)[2], len(mid) // 3
        bow = abs(off[k:-k].mean() - (off[:k].mean() + off[-k:].mean()) / 2)      # a slow curve is cut in chords too
        return mid, bool(np.sqrt((off ** 2).mean()) < .25 * px and bow < .28 * px)
    keys = cv2.approxPolyDP(p.astype(np.float32).reshape(-1, 1, 2), .75 * px, True).reshape(-1, 2)
    at, out = sorted({int(((p - k) ** 2).sum(1).argmin()) for k in keys}), []
    for a, b in zip(at, at[1:] + [at[0] + n]):
        q = p[np.arange(a, b + 1) % n]
        out.append((q, *judge(q)))
    i = 0
    while i < len(out) and len(out) > 3:      # one edge that was cut in two
        a, b = out[i], out[(i + 1) % len(out)]
        way = [along(e[0])[1] for e in (a, b)]
        if (a[2] or b[2]) and way[0] @ way[1] > .995:
            q = np.vstack([a[0], b[0][1:]])
            mid, straight = judge(q)
            if straight:
                out[i] = q, mid, True
                out.pop((i + 1) % len(out))
                i = 0
                continue
        i += 1
    n = len(out)
    curved = set()
    for i in range(n) if n > 3 else ():      # a round letter falls into short straight pieces: do two of them lie on one smooth bend?
        a, b = out[i], out[(i + 1) % n]
        la, lb = (np.linalg.norm(e[0][-1] - e[0][0]) for e in (a, b))
        turn = math.degrees(math.acos(np.clip(along(a[0])[1] @ along(b[0])[1], -1, 1)))
        if a[2] and b[2] and turn < 50 and max(la, lb) < 4 * min(la, lb):
            q = np.vstack([a[0], b[0][1:]])
            m, w, _ = along(q)
            x, y = (q - m) @ w, (q - m) @ (-w[1], w[0])
            off = y - np.polyval(np.polyfit(x, y, 2), x)
            corner = np.abs(off[max(0, len(a[0]) - 1 - int(2 * px)):len(a[0]) + int(2 * px)]).max()
            if np.sqrt((off ** 2).mean()) < .22 * px and corner < .4 * px:
                curved |= {i, (i + 1) % n}
    return [(q, m, ok and i not in curved) for i, (q, m, ok) in enumerate(out)]


def families(all_, px):
    """Directions that edges share, the longest first."""
    e, out = [(np.linalg.norm(q[-1] - q[0]), math.atan2(*along(m)[1][::-1]) % math.pi) for parts in all_ for q, m, ok in parts if ok], []
    while e:
        a = max(e)[1]
        near = [(l, (b - a + math.pi / 2) % math.pi - math.pi / 2) for l, b in e]
        same = [abs(d) < max(math.radians(1.2), .9 * px / l) for l, d in near]
        w = [l ** 3 for (l, _), s in zip(near, same) if s]      # why: the angle of an edge is as sure as its length to the power 3
        out.append(a + sum(k * d for k, d in zip(w, [d for (_, d), s in zip(near, same) if s])) / sum(w))
        e = [v for v, s in zip(e, same) if not s]
    return out


def rebuild(parts, px, angles):
    """Bezier ring from those stretches: lines that meet in sharp corners, and curves between them."""
    from fit_curve import fit
    n, lines = len(parts), []
    for q, mid, ok in parts:
        if ok:
            m, w, _ = along(mid)
            a, long_ = math.atan2(w[1], w[0]), np.linalg.norm(q[-1] - q[0])
            for f in angles:
                d = (a - f + math.pi / 2) % math.pi - math.pi / 2
                if abs(d) < max(math.radians(1.2), .9 * px / long_):
                    a -= d
                    break
            lines.append((m, np.array([math.cos(a), math.sin(a)])))
        else:
            lines.append(None)
    def meet(a, b):
        D = np.c_[a[1], -b[1]]
        return a[0] + a[1] * np.linalg.solve(D, b[0] - a[0])[0] if abs(np.linalg.det(D)) > .12 else None
    keep = []
    for i in range(n):      # a tiny stretch between two straight edges is their corner, rounded off by the photo
        q, drop = parts[i][0], False
        a, b = lines[i - 1], lines[(i + 1) % n]
        if not lines[i] and a and b and n > 3 and np.linalg.norm(q[-1] - q[0]) < 3.2 * px:
            x = meet(a, b)
            drop = x is not None and np.linalg.norm(q - x, axis=1).min() < 1.6 * px
        if not drop:
            keep.append(i)
    parts, lines = [parts[i] for i in keep], [lines[i] for i in keep]
    n = len(parts)
    if not any(lines):
        return None
    on = lambda l, q: l[0] + l[1] * ((q - l[0]) @ l[1])
    ends = [[None, None] for _ in parts]
    for i in range(n):
        j, q = (i + 1) % n, parts[i][0][-1]
        a, b = lines[i], lines[j]
        x = None
        if a and b:
            x = meet(a, b)
            x = x if x is not None and min(np.linalg.norm(x - q), np.linalg.norm(x - parts[j][0][0])) < 4 * px else None      # else a tip that was cut off
        ends[i][1] = x if x is not None else on(a, q) if a else q
        ends[j][0] = x if x is not None else on(b, q) if b else q
    start, k, out = next(i for i in range(n) if lines[i]), 0, []
    while k < n:
        i = (start + k) % n
        if lines[i]:
            out.append(line(*ends[i]))
            j = (i + 1) % n
            if lines[j] and np.linalg.norm(ends[i][1] - ends[j][0]) > 1e-6:
                out.append(line(ends[i][1], ends[j][0]))
            k += 1
            continue
        run = []      # everything up to the next line is one curve
        while k < n and not lines[(start + k) % n]:
            run += parts[(start + k) % n][0][:-1].tolist()
            k += 1
        a, b = ends[(i - 1) % n][1], ends[(start + k) % n][0]
        out += [list(g) for g in fit([a, *run[1:], b], False, .45 * px, 50)[0]] if len(run) > 3 else [line(np.array(a), np.array(b))]
    return out


def flat(ring, n=24):
    t = np.linspace(0, 1, n, endpoint=False)[:, None]
    return np.concatenate([(1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t ** 2 * c + t ** 3 * d for a, b, c, d in (np.array(p, float) for p in ring)])


def nested(rings):
    """[(outer ring, its openings)]"""
    f = [flat(r, 8) for r in rings]
    area = [abs((p[:, 0] * np.roll(p[:, 1], -1) - p[:, 1] * np.roll(p[:, 0], -1)).sum()) / 2 for p in f]

    def within(q, p):
        a, b = p, np.roll(p, -1, 0)
        hit = (a[:, 1] > q[1]) != (b[:, 1] > q[1])
        return (a[hit, 0] + (q[1] - a[hit, 1]) / (b[hit, 1] - a[hit, 1]) * (b[hit, 0] - a[hit, 0]) > q[0]).sum() % 2 == 1
    n = range(len(f))
    over = [[j for j in n if area[j] > area[i] and np.mean([within(q, f[j]) for q in f[i][::max(1, len(f[i]) // 7)]]) > .5] for i in n]
    return [(rings[i], [rings[j] for j in n if len(over[j]) == len(over[i]) + 1 and i in over[j]]) for i in n if len(over[i]) % 2 == 0]


def from_photo(a):
    """(rings, function to mm, what is known about its quality, fault?)"""
    import cv2
    from fit_curve import apart, fit
    img = cv2.imread(a.image)
    if img is None:
        sys.exit("cannot read the photo")
    if not a.corners or not a.size or min(a.size) <= 0:
        sys.exit("a photo needs --corners and --size: a rectangle around the mark, in its face, and its real size in mm")
    c = np.array(a.corners, float).reshape(4, 2)
    e = np.roll(c, -1, 0) - c
    if not (e[:, 0] * np.roll(e, -1, 0)[:, 1] - e[:, 1] * np.roll(e, -1, 0)[:, 0] > 0).all():
        sys.exit("refused: corners must run top left, top right, bottom right, bottom left")
    pic, px, up = squared(img, c, *a.size)
    s = soft(pic, a.mark)
    got = rims(s, px, a.ignore_px)
    if not got:
        sys.exit("refused: nothing stands out here. Is the mark light or dark?")
    out_ = [p.min() < 1.5 or (p > np.array(s.shape[::-1]) - 1.5).any() for p in got]
    big = max(np.ptp(p, 0).max() for p in got)
    if any(out_) and all(np.ptp(p, 0).max() < .2 * big for p, o in zip(got, out_) if o):      # specks of the ground
        got = [p for p, o in zip(got, out_) if not o]
    elif any(out_):
        sys.exit("refused: the mark touches the rectangle. Take it a little larger, with only ground around it; what does not belong to it, such as a string, must be painted out first")
    high = max(np.ptp(p[:, 1]) for p in got) / px
    if high < 24:
        sys.exit(f"refused: its largest letter is {high:.0f} px high on this photo, so one pixel is {100 / high:.0f}% of it. Look for the .svg, the font or a close-up")
    deep = cv2.distanceTransform((s > .5).astype(np.uint8), cv2.DIST_L2, 5)
    ridge = deep[(deep >= cv2.dilate(deep, np.ones((3, 3)))) & (deep > .5)]
    width = 2 * float(np.median(ridge)) / px
    thin = 2 * float(np.percentile(ridge, 10)) / px
    parts = [strokes(p, px) for p in got]
    angles = families(parts, px)
    rings = [(None if a.curved else rebuild(q, px, angles)) or [list(b) for b in fit(p, True, .45 * px, 45)[0]] for p, q in zip(got, parts)]
    worst = 0
    for p, r in zip(got, rings):
        worst = max(worst, float(np.percentile(apart(p[::3], flat(r)), 97)) / px)      # corners apart: the photo rounds them
    # the curves against the photo itself, not against what was made of it
    f = cv2.GaussianBlur(pic, (0, 0), max(.6, .5 * px)).astype(np.float32)
    edge = np.sqrt(sum(np.gradient(f[..., k])[0] ** 2 + np.gradient(f[..., k])[1] ** 2 for k in range(3)))
    curve = np.concatenate([flat(q, 12) for q in rings])
    line_ = np.ones(s.shape, np.uint8)
    for q in rings:
        cv2.polylines(line_, [np.round(flat(q)).astype(np.int32)], True, 0)
    strong = .35 * float(np.percentile(cv2.dilate(edge, np.ones((3, 3)))[line_ == 0], 60))
    at = np.clip(np.round(curve).astype(int), 0, np.array(s.shape[::-1]) - 1)
    k = 2 * int(1.5 * px) + 3
    nothing = float((cv2.dilate(edge, np.ones((k, k)))[at[:, 1], at[:, 0]] < strong).mean())
    away = (cv2.distanceTransform(line_, cv2.DIST_L2, 5) > 2.5 * px + 2) & (edge > strong) & (edge >= cv2.dilate(edge, np.ones((3, 3))) - 1e-3)
    other = away.sum() / max(1, away.sum() + (line_ == 0).sum())
    bad = worst > 1 or nothing > .1
    if nothing > .1:
        print(f"FAIL {100 * nothing:.0f}% of the curve lies where the photo shows no edge: metal, a reflection or an uneven ground was taken for the mark. Another photo, or the drawing or font")
    if other > .05:
        print("NOTE  the photo has strong edges that no curve follows, blue on the check picture: a second colour or border, relief that only shows as shadow, strings, wood? Then this is not the whole mark")
    print(f"{'FAIL' if bad else 'ok  '} curves lie within {worst:.2f} px of the edges on the photo, {100 * worst / high:.1f}% of the height")
    print(f"     {0 if a.curved else sum(k[2] for q in parts for k in q)} straight edges in {len(angles)} directions; largest letter {high:.0f} px high, strokes about {width:.1f} px wide")
    if high < 120:
        print(f"NOTE  small on this photo: details are certain to about {50 / high:.1f}% of the height. Did you look for the .svg, the font and a close-up?")
    if thin < 3.5:
        print("NOTE  the thinnest strokes are about {:.1f} px wide. Strokes this thin come out too thick or too thin. Measure the width on a close-up, or draw their middle line and use native.sweep with that width".format(thin))
    sheet, clean = pic.copy(), np.full_like(pic, 255)
    sheet[cv2.dilate(away.astype(np.uint8), np.ones((3, 3))) > 0] = (255, 80, 0)
    ink = [np.round((flat(r) - .5) * 8).astype(np.int32) for r in rings]
    cv2.polylines(sheet, ink, True, (0, 0, 255), 2, cv2.LINE_AA, 3)
    cv2.fillPoly(clean, ink, (30, 30, 30), cv2.LINE_AA, 3)
    cv2.imwrite(os.path.splitext(a.out)[0] + "_check.png", (np.vstack if pic.shape[1] > pic.shape[0] else np.hstack)([sheet, clean]))
    return rings, lambda q: (np.array(q) / up - np.array(a.size) / 2) * [1, -1], {"from": "photo", "height_px": round(high, 1), "off_px": round(worst, 2), "ok": not bad}, bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("image"); ap.add_argument("out"); ap.add_argument("--width", type=float)
    ap.add_argument("--corners", type=float, nargs=8); ap.add_argument("--size", type=float, nargs=2); ap.add_argument("--mark", choices=("light", "dark"), default="light")
    ap.add_argument("--fill", help="svg with more than one colour: which one"); ap.add_argument("--curved", action="store_true"); ap.add_argument("--ignore-px", type=float, default=12, help="specks smaller than this many pixels of the photo")
    a = ap.parse_args()
    if not os.path.exists(a.image):
        sys.exit(f"{a.image} does not exist")
    if a.image.lower().endswith(".svg"):
        if not a.width or a.width <= 0:
            sys.exit("--width: the real width of the mark in mm, from the measurement book")
        rings, bad = from_svg(a.image, (a.fill or "").strip().lower()), False
        p = np.concatenate([flat(r) for r in rings])
        lo, hi = p.min(0), p.max(0)
        k = a.width / (hi - lo)[0]
        move, mark = lambda q: (np.array(q) - (lo + hi) / 2) * [k, -k], {"from": "svg", "ok": True}
    else:
        rings, move, mark, bad = from_photo(a)
    size = np.ptp(np.concatenate([move(flat(r)) for r in rings]), 0)
    mm = lambda r: [[move(q).round(5).tolist() for q in p] for p in r]
    shapes = nested(rings)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"traced_from": os.path.basename(a.image), "unit": "mm", "mark": mark, "shapes": [{"bezier": mm(r), "bezier_holes": [mm(h) for h in hs]} for r, hs in shapes]}, f)
    print(f"RESULT {len(shapes)} shapes with {sum(len(h) for _, h in shapes)} openings, {size[0]:.2f} x {size[1]:.2f} mm. Is that what you count on the photo?")
    return int(bad)


if __name__ == "__main__":
    told(main)
