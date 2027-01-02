"""Floor plan and wall drawings: checks that furniture fits and people can walk, and draws both to scale."""
from collections import deque

from common import e, ink_on

STEP = 5  # cm per cell when looking for a route


def door_zone(o, w, h):
    s, at = o["size"], o["at"]
    return {"top": (at, 0, s, s), "bottom": (at, h - s, s, s), "left": (0, at, s, s), "right": (w - s, at, s, s)}[o["wall"]]


def overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def box(i):
    return i["x"], i["y"], i["w"], i["d"]


def reachable(plan, solid, start, half):
    """Cells a person of width 2*half can reach from start. Furniture and walls keep their distance."""
    w, h = plan["width"], plan["depth"]
    free = set()
    for cx in range(int(w // STEP)):
        for cy in range(int(h // STEP)):
            x, y = cx * STEP + STEP / 2, cy * STEP + STEP / 2
            if half <= x <= w - half and half <= y <= h - half and not any(
                    i["x"] - half < x < i["x"] + i["w"] + half and i["y"] - half < y < i["y"] + i["d"] + half for i in solid):
                free.add((cx, cy))
    near = [c for c in free if abs(c[0] * STEP + STEP / 2 - start[0]) + abs(c[1] * STEP + STEP / 2 - start[1]) < 110]
    seen, queue = set(near), deque(near)
    while queue:
        x, y = queue.popleft()
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c in free and c not in seen:
                seen.add(c)
                queue.append(c)
    return [(x * STEP + STEP / 2, y * STEP + STEP / 2) for x, y in seen]


def check_plan(plan, where, err, warn):
    w, h = plan["width"], plan["depth"]
    if not (120 <= w <= 3000 and 120 <= h <= 3000):
        err(where, f"{w} x {h}: sizes are in centimetres")
        return
    good = []
    for i in plan["items"]:
        if i["w"] <= 0 or i["d"] <= 0:
            err(f"{where} / {i['name']}", "width and depth must be above 0")
        elif i["x"] < 0 or i["y"] < 0 or i["x"] + i["w"] > w or i["y"] + i["d"] > h:
            err(f"{where} / {i['name']}", "sticks out of the room")
        elif not i.get("flat"):
            good.append(i)
    for a in range(len(good)):
        for b in range(a + 1, len(good)):
            if overlap(box(good[a]), box(good[b])) and not (good[a].get("tucked") or good[b].get("tucked")):
                err(where, f"{good[a]['name']} and {good[b]['name']} overlap ('flat': true for rugs, 'tucked': true for a chair or bench partly under a table)")
    for p in plan.get("points", []):
        if p["kind"] not in ("socket", "ceiling", "tv", "lamp"):
            err(where, f"point '{p['kind']}' must be socket, ceiling, tv or lamp")
        if not (0 <= p["x"] <= w and 0 <= p["y"] <= h):
            err(where, f"the {p['kind']} at {p['x']}, {p['y']} is outside the room")
    if plan.get("view_from", "bottom") not in ("top", "right", "bottom", "left"):
        err(where, "view_from must be top, right, bottom or left")
    doors, centres = [], []
    for o in plan["openings"]:
        if o["wall"] not in ("top", "right", "bottom", "left") or o["kind"] not in ("door", "window", "radiator"):
            err(where, "an opening needs kind door, window or radiator and wall top, right, bottom or left")
            continue
        length = w if o["wall"] in ("top", "bottom") else h
        if o["at"] < 0 or o["size"] <= 0 or o["at"] + o["size"] > length:
            err(where, f"the {o['kind']} on the {o['wall']} wall sticks out (wall is {length} cm)")
            continue
        mid, zone = o["at"] + o["size"] / 2, door_zone(o, w, h)
        centre = {"top": (mid, 45), "bottom": (mid, h - 45), "left": (45, mid), "right": (w - 45, mid)}[o["wall"]]
        if o["kind"] == "door":
            doors.append(centre)
            for i in good:
                if overlap(zone, box(i)):
                    warn(where, f"{i['name']} stands within reach of a door")
        else:
            depth = 15 if o["kind"] == "radiator" else 60
            strip = {"top": (o["at"], 0, o["size"], depth), "bottom": (o["at"], h - depth, o["size"], depth), "left": (0, o["at"], depth, o["size"]), "right": (w - depth, o["at"], depth, o["size"])}[o["wall"]]
            for i in good:
                if overlap(strip, box(i)):
                    if o["kind"] == "radiator":
                        warn(where, f"{i['name']} stands against a radiator; keep at least 15 cm free")
                    elif "h" not in i:
                        warn(where, f"{i['name']} stands at a window; give its height 'h' so that it can be checked")
                    elif i["h"] > o.get("sill", 80):
                        warn(where, f"{i['name']} ({i['h']} cm high) stands in front of a window")
        centres.append((o, centre))
    for i in good:
        for side, need in (i.get("clear") or {}).items():
            if side not in ("top", "right", "bottom", "left") or not isinstance(need, (int, float)):
                err(f"{where} / {i['name']}", "'clear' is like {\"bottom\": 80}: free cm on a side")
                continue
            x, y, ww, d = box(i)
            zone = {"top": (x, y - need, ww, need), "bottom": (x, y + d, ww, need), "left": (x - need, y, need, d), "right": (x + ww, y, need, d)}[side]
            if zone[0] < 0 or zone[1] < 0 or zone[0] + zone[2] > w or zone[1] + zone[3] > h:
                warn(where, f"{i['name']} has less than {need} cm free on its {side} side: the wall is there")
            for other in good:
                if other is not i and overlap(zone, box(other)):
                    warn(where, f"{i['name']} has less than {need} cm free on its {side} side: {other['name']} is there")
    if not doors:
        warn(where, "no door drawn, so walking routes are not checked")
        return
    wide, narrow = reachable(plan, good, doors[0], 38), reachable(plan, good, doors[0], 28)

    def distance(points, b):
        return min((max(b[0] - x, 0, x - b[0] - b[2]) + max(b[1] - y, 0, y - b[1] - b[3]) for x, y in points), default=1e9)
    for o, c in centres:
        if c != doors[0] and o["kind"] in ("door", "window"):
            spot = (c[0] - 40, c[1] - 40, 80, 80)
            if distance(narrow, spot) > 25:
                warn(where, f"no walking route of 60 cm from the door to the {o['kind']} on the {o['wall']} wall")
            elif o["kind"] == "door" and distance(wide, spot) > 25:
                warn(where, f"the route between the doors is narrower than 80 cm")
    for i in good:
        if distance(narrow, box(i)) > 45:
            warn(where, f"{i['name']} cannot be reached by a 60 cm walkway")


def fit_text(text, x, y, width, size, fill, flat=False):
    words, lines = str(text).split(), [""]
    longest = max((len(t) for t in words), default=1)
    size = max(min(size, width / (longest * 0.56)), size * 0.5)
    for word in words:
        if lines[-1] and len(lines[-1] + " " + word) * size * 0.54 > width:
            lines.append("")
        lines[-1] = (lines[-1] + " " + word).strip()
    top = y if flat else y - (len(lines) - 1) * size * 0.55 + size * 0.35
    return "".join(f'<text x="{x:.1f}" y="{top + k * size * 1.1:.1f}" font-size="{size:.1f}" text-anchor="middle" fill="{fill}">{e(t)}</text>' for k, t in enumerate(lines))


def plan_svg(plan, L):
    w, h, m = plan["width"], plan["depth"], 46
    fs = max(w, h) / 36
    alt = f"{L['plan']}: {w} x {h} cm. " + ", ".join(f"{i['name']} {i['w']} x {i['d']}" for i in plan["items"])
    out = [f'<svg class="plan" viewBox="{-m} {-m} {w + 2 * m} {h + 2 * m}" role="img" aria-label="{e(alt)}" style="max-width:{min(900, round(w * 1.6))}px">'
           f'<rect x="-8" y="-8" width="{w + 16}" height="{h + 16}" fill="#3A3A38"/><rect width="{w}" height="{h}" fill="#FAF9F6"/>']
    for i in sorted(plan["items"], key=lambda i: not i.get("flat")):
        fill = i.get("hex") or ("#EDE8DD" if i.get("flat") else "#D9D4C8")
        out.append(f'<rect x="{i["x"]}" y="{i["y"]}" width="{i["w"]}" height="{i["d"]}" rx="3" fill="{e(fill)}" stroke="#3A3A38" stroke-width="1.5"/>')
        upright = i["d"] > i["w"] * 1.8 and i["w"] < 70 and not i.get("flat")
        cx, cy = i["x"] + i["w"] / 2, i["y"] + i["d"] / 2
        span = i["d"] - 6
        if not i.get("flat") and any(abs(p["x"] - cx) < i["w"] / 2 and abs(p["y"] - cy) < fs * (2.5 if upright else 1.3) for p in plan.get("points", [])):
            cy += i["d"] / 4 if upright else min(fs * 1.5, max(0, i["d"] / 2 - fs * .7))  # a lamp sits on the name
            span = i["d"] / 2 - fs
        if upright:
            out.append(f'<g transform="rotate(-90 {cx} {cy})">{fit_text(i["name"], cx, cy, span, fs, ink_on(fill))}</g>')
        else:
            out.append(fit_text(i["name"], cx, i["y"] + fs * 1.2 if i.get("flat") else cy, i["w"] - 6, fs, ink_on(fill), i.get("flat")))
    for o in plan["openings"]:
        s, at = o["size"], o["at"]
        x, y, dx, dy = {"top": (at, -8, s, 8), "bottom": (at, h, s, 8), "left": (-8, at, 8, s), "right": (w, at, 8, s)}[o["wall"]]
        if o["kind"] == "radiator":
            x, y, dx, dy = {"top": (at, 0, s, 8), "bottom": (at, h - 8, s, 8), "left": (0, at, 8, s), "right": (w - 8, at, 8, s)}[o["wall"]]
        fill = {"door": "#FAF9F6", "window": "#9CC3D8", "radiator": "#C98A6B"}[o["kind"]]
        out.append(f'<rect x="{x}" y="{y}" width="{dx}" height="{dy}" fill="{fill}"/>')
        if o["kind"] == "door":
            arc = {"top": f"M{at} 0V{s}A{s} {s} 0 0 0 {at + s} 0", "bottom": f"M{at} {h}V{h - s}A{s} {s} 0 0 1 {at + s} {h}",
                   "left": f"M0 {at}H{s}A{s} {s} 0 0 1 0 {at + s}", "right": f"M{w} {at}H{w - s}A{s} {s} 0 0 0 {w} {at + s}"}[o["wall"]]
            out.append(f'<path d="{arc}" fill="none" stroke="#3A3A38" stroke-width="1.5" stroke-dasharray="5 4"/>')
    r, used = fs * 0.75, []
    for p in plan.get("points", []):
        x, y, kind = p["x"], p["y"], p["kind"]
        used.append(kind)
        if kind == "lamp":
            out.append(f'<circle cx="{x}" cy="{y}" r="{r:.1f}" fill="#F2C14E" stroke="#3A3A38" stroke-width="1.5"/><text x="{x}" y="{y + fs * .33:.1f}" font-size="{fs * .95:.1f}" text-anchor="middle">{e(p.get("n", ""))}</text>')
        elif kind == "ceiling":
            out.append(f'<path d="M{x - r} {y}H{x + r}M{x} {y - r}V{y + r}" stroke="#B3261E" stroke-width="3"/>')
        else:
            out.append(f'<rect x="{x - r * .7:.1f}" y="{y - r * .7:.1f}" width="{r * 1.4:.1f}" height="{r * 1.4:.1f}" fill="{"#B3261E" if kind == "socket" else "#3E6FA3"}"/>')
    out.append(f'<text x="{w / 2}" y="-20" font-size="{fs:.1f}" text-anchor="middle">{w} cm</text>'
               f'<text transform="translate(-20 {h / 2}) rotate(-90)" font-size="{fs:.1f}" text-anchor="middle">{h} cm</text></svg>')
    key = {"lamp": "#F2C14E", "socket": "#B3261E", "ceiling": "#B3261E", "tv": "#3E6FA3"}
    marks = {"lamp": "1", "ceiling": "+"}
    legend = ", ".join(f'<span class="key" style="background:{key[k] if k != "ceiling" else "none"};color:{"#B3261E" if k == "ceiling" else "#111"}">{marks.get(k, "")}</span> {e(L[k])}' for k in dict.fromkeys(used) if k in key)
    return "".join(out) + (f'<p class="k">{legend}</p>' if legend else "")


def wall_svg(wall, L):
    """The wall to scale with numbers in it; names and sizes stand in a list below, where they can be read."""
    w, h, m = wall["width"], wall["height"], 34
    fs = max(w, h) / 38
    alt = f"{wall['name']}: " + ", ".join(i["name"] for i in wall["items"])
    out = [f'<svg class="plan" viewBox="{-m} {-m * .4} {w + 2 * m} {h + m * 1.6}" role="img" aria-label="{e(alt)}"><rect width="{w}" height="{h}" fill="{e(wall.get("hex", "#EFEBE2"))}" stroke="#3A3A38" stroke-width="2"/>']
    marks, rows = "", ""
    for n, i in enumerate(wall["items"], 1):
        y = h - i["y"] - i["h"]
        cx, cy = i["x"] + i["w"] / 2, y + i["h"] / 2
        shape = f'<ellipse cx="{cx}" cy="{cy}" rx="{i["w"] / 2}" ry="{i["h"] / 2}"' if i.get("round") else f'<rect x="{i["x"]}" y="{y}" width="{i["w"]}" height="{i["h"]}" rx="2"'
        dash = ' stroke-dasharray="6 4"' if i.get("have") else ""
        out.append(f'{shape} fill="{e(i.get("hex", "#CFC8B8"))}" stroke="#3A3A38" stroke-width="1.4"{dash}/>')
        if min(i["w"], i["h"]) < fs * 2:  # small things keep their shape visible: the number goes beside them
            cy = y - fs if y > fs * 2 else y + i["h"] + fs
        marks += f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{fs * .8:.1f}" fill="#fff" stroke="#3A3A38"/><text x="{cx:.1f}" y="{cy + fs * .33:.1f}" font-size="{fs:.1f}" text-anchor="middle">{n}</text>'
        rows += f'<li>{e(i["name"])}: {i["w"]:g} x {i["h"]:g} cm' + (f', {i["y"]:g} {e(L["from_floor"])}' if i["y"] else "") + (f' ({e(L["have"])})' if i.get("have") else "") + "</li>"
    out.append(f'{marks}<text x="{w / 2}" y="{h + m * .8}" font-size="{fs:.1f}" text-anchor="middle">{w} cm</text><text transform="translate({-m * .4} {h / 2}) rotate(-90)" font-size="{fs:.1f}" text-anchor="middle">{h} cm</text></svg>')
    return f'<h4>{e(wall["name"])}</h4>{"".join(out)}<ol class="wall">{rows}</ol>' + (f'<p>{e(wall["note"])}</p>' if wall.get("note") else "")


def shade(hex_colour, factor):
    return "#" + "".join(f"{max(0, min(255, round(int(hex_colour[i:i + 2], 16) * factor))):02X}" for i in (1, 3, 5))


def turn(plan, side):
    """Map plan coordinates to (across, away) for someone standing at the given side and looking in."""
    w, d = plan["width"], plan["depth"]
    return {"bottom": (w, d, lambda x, y: (x, d - y)), "top": (w, d, lambda x, y: (w - x, y)),
            "left": (d, w, lambda x, y: (y, x)), "right": (d, w, lambda x, y: (d - y, w - x))}[side]


def room_svg(plan, walls, L):
    """A plain one-point perspective: proportions and colours, no style. It cannot contradict the plan, because it is the plan."""
    side = plan.get("view_from", "bottom")
    wide, deep, place = turn(plan, side)
    high = plan.get("height") or max([w["height"] for w in walls] + [260])
    eye, back, lens = 150, max(wide, deep) * 0.55, 900 / (wide * 1.0)
    scale = max(wide, deep) * 0.55

    def p(x, z, up):
        f = scale / (z + back)
        return f"{450 + (x - wide / 2) * f * lens:.1f},{(eye - up) * f * lens:.1f}"

    def face(points, fill, line="#0004"):
        return f'<polygon points="{" ".join(p(*q) for q in points)}" fill="{fill}" stroke="{line}" stroke-width="1"/>'
    order = ("top", "right", "bottom", "left")
    turnby = order.index(side)
    far, right, left = order[(turnby + 2) % 4], order[(turnby - 1) % 4], order[(turnby + 1) % 4]
    painted = {w.get("side"): w for w in walls if w.get("side")}
    sizes = {"top": plan["width"], "bottom": plan["width"], "left": plan["depth"], "right": plan["depth"]}

    def on_wall(name, at):
        """Point on a wall, 'at' cm from the left as you face that wall."""
        x, y = {"top": (at, 0), "right": (plan["width"], at), "bottom": (plan["width"] - at, plan["depth"]), "left": (0, plan["depth"] - at)}[name]
        return place(x, y)

    def patch(name, at, size, low, top, fill):
        (x1, z1), (x2, z2) = on_wall(name, at), on_wall(name, at + size)
        return face([(x1, z1, low), (x2, z2, low), (x2, z2, top), (x1, z1, top)], fill)
    out = [face([(0, 0, 0), (wide, 0, 0), (wide, deep, 0), (0, deep, 0)], plan.get("floor", "#C9B79C")), face([(0, 0, high), (wide, 0, high), (wide, deep, high), (0, deep, high)], "#FAF9F6")]
    for name, tone in ((left, 0.93), (right, 0.93), (far, 1.0)):
        out.append(patch(name, 0, sizes[name], 0, high, shade(painted.get(name, {}).get("hex", "#EFEBE2"), tone)))
        for o in (o for o in plan["openings"] if o["wall"] == name):
            at = o["at"] if name in ("top", "right") else sizes[name] - o["at"] - o["size"]
            low, top, fill = {"door": (0, o.get("top", 205), "#DAD5C9"), "window": (o.get("sill", 80), o.get("top", 220), "#BFD9E6"), "radiator": (10, 65, "#F4F4F2")}[o["kind"]]
            out.append(patch(name, at, o["size"], low, min(top, high), fill))
        for i in painted.get(name, {}).get("items", []):
            if i["name"].strip().lower() not in {x["name"].strip().lower() for x in plan["items"]}:
                out.append(patch(name, i["x"], i["w"], i["y"], i["y"] + i["h"], i.get("hex", "#CFC8B8")))
    things = []
    for i in plan["items"]:
        (x1, z1), (x2, z2) = place(i["x"], i["y"]), place(i["x"] + i["w"], i["y"] + i["d"])
        things.append((min(x1, x2), max(x1, x2), max(min(z1, z2), 2), max(z1, z2), 1 if i.get("flat") else i.get("h", 75), i.get("hex") or ("#EDE8DD" if i.get("flat") else "#B9B2A3"), i))
    for x1, x2, z1, z2, up, fill, i in sorted(things, key=lambda t: (not t[6].get("flat"), -t[2])):
        if not i.get("flat"):
            if x2 < wide / 2:
                out.append(face([(x2, z1, 0), (x2, z2, 0), (x2, z2, up), (x2, z1, up)], shade(fill, 0.78)))
            if x1 > wide / 2:
                out.append(face([(x1, z1, 0), (x1, z2, 0), (x1, z2, up), (x1, z1, up)], shade(fill, 0.78)))
            out.append(face([(x1, z1, 0), (x2, z1, 0), (x2, z1, up), (x1, z1, up)], shade(fill, 0.92)))
        if up < eye:
            out.append(face([(x1, z1, up), (x2, z1, up), (x2, z2, up), (x1, z2, up)], shade(fill, 1.06)))
    top, bottom = (eye - high) * scale / (back + deep * 0.12) * lens, eye * scale / (back + deep * 0.06) * lens
    return f'<svg class="plan" viewBox="0 {top:.0f} 900 {bottom - top:.0f}" role="img" aria-label="{e(L["view"])}">{"".join(out)}</svg><p class="k">{e(L["view_note"])}</p>'
