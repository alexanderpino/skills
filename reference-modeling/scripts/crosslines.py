#!/usr/bin/env python3
"""Middle, division and rhythm of a rectangular face on a slanted photo, from its corners alone: the diagonals of a rectangle
cross in its real middle, however slanted the photo. No camera and no size needed.

usage: crosslines.py face.json [--photo photo.jpg out.png] [--px 2]     (needs numpy; opencv for the picture)
{"corners": [[x,y], [x,y], [x,y], [x,y]],      lower left, lower right, upper right, upper left, in pixels, y down
 "size": [12.4, null],                         optional: real width and height in metres, null when unknown
 "divide": [4, 2],                             optional: columns and rows, to see whether windows and storeys follow them
 "grid": 1.0,                                  instead of divide: squares of so many metres, from the lower left corner; needs size
 "points": {"door": [x,y]},                    where do these lie on the face?
 "middle": ["door"],                           these ought to lie halfway across
 "rows": {"windows": [[x,y], [x,y], null, [x,y]]},   one row of repeated things, in order, the same point of each. Are they
                                               evenly spaced? null: hidden on the photo, the script says where it must be
 "circles": {"rose": [[x,y], ...]},             5+ points on the rim of something round in this face, spread around: is it really
                                               round, how large, and where is its middle? (Not the middle of the ellipse.) Without
                                               both sizes: how much wider than high the face is, if this is a circle
 "lines": {"sills": {"px": [[x,y], ...], "at": [0, 1, 2, 3]}}}   4+ points on one straight line and their real places along it, in
                                               any unit; at may be left out when they ought to be evenly spaced. This is the cross
                                               ratio: it needs no corners. null in px: hidden, the script says where it must be
Only "lines"? Then corners may be left out.
--photo draws it all, with a name in every square (A1 is lower left). Draw the same face.json over a render from the same camera,
and photo and model can be compared square by square.
--px: how precisely the points were clicked. Every answer carries its margin from that. Exit 1 when the corners are no face seen
from outside, and when something lies further from its middle or rhythm than three times the margin.
Only for what lies in one flat face that is really rectangular; take the corners far apart, and remove lens distortion first.
Without a size it gives parts of the width and height (0 to 1), never metres.
"""
import argparse, json, sys

import numpy as np

from common import text, told


def to_face(corners):
    """3 x 3 matrix from pixels to the unit square."""
    A, b = [], []
    for (x, y), (u, v) in zip(corners, ((0, 0), (1, 0), (1, 1), (0, 1))):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        b += [u, v]
    return np.append(np.linalg.solve(np.array(A, float), np.array(b, float)), 1).reshape(3, 3)


def on(H, p):
    q = H @ (p[0], p[1], 1)
    return q[:2] / q[2]


def margin(f, values, px):
    """How far f moves when each clicked number is px off, together."""
    v = np.array(values, float)
    base = np.array(f(v), float)
    d = [np.array(f(v + px * e), float) - base for e in np.eye(len(v))]
    return base, np.sqrt((np.array(d) ** 2).sum(0))


def check_lines(d, px):
    """Cross ratio: places on a straight line keep one relation, however slanted the photo. Returns (faults, points to draw)."""
    bad, draw = 0, []
    for name, e in d.get("lines", {}).items():
        row = e["px"] if isinstance(e, dict) else e
        real = np.array(e.get("at", range(len(row))) if isinstance(e, dict) else range(len(row)), float)
        seen = [k for k, p in enumerate(row) if p]
        if len(seen) < 4 or len(real) != len(row) or len(set(real)) != len(real):
            sys.exit(f"lines: {name} needs 4 or more visible points, and as many different places in at. Three always fit")
        u = (real - real.mean()) / np.ptp(real)

        def fit(v):
            """How far each point is off along the line and beside it; then the places expected for all."""
            p = v.reshape(-1, 2)
            mid = p.mean(0)
            way = np.linalg.svd(p - mid)[2][0]
            t, side = (p - mid) @ way, (p - mid) @ (-way[1], way[0])
            k = np.ptp(t)
            A = np.c_[u[seen], np.ones(len(seen)), -u[seen] * t / k]      # t = (a u + b) / (c u + 1)
            a, b, c = np.linalg.lstsq(A, t / k, rcond=None)[0]
            all_ = (a * u + b) / (c * u + 1) * k
            return np.concatenate([t - all_[seen], side, (mid + all_[:, None] * way).ravel()])
        r, m = margin(fit, [v for k in seen for v in row[k]], px)
        n = len(seen)
        along, bent = np.abs(r[:n]) > 3 * np.maximum(m[:n], .1), np.abs(r[n:2 * n]) > 3 * np.maximum(m[n:2 * n], .1)
        bad += bool(along.any() or bent.any())
        what = "do not lie on one straight line" if bent.any() else "do not fit their places" if along.any() else "fit their places"
        print(f"{'FAIL' if along.any() or bent.any() else 'ok  '} {name}: {n} points {what}" + (f", up to {np.abs(r[:2 * n]).max():.0f} px off" if along.any() or bent.any() else f" within {np.abs(r[:n]).max():.1f} px"))
        for k, p in enumerate(row):
            q, w = r[2 * n + 2 * k:][:2], m[2 * n + 2 * k:][:2]
            if not p:
                print(f"     number {k + 1}, hidden: expected at {q[0]:.0f}, {q[1]:.0f} px +/- {np.hypot(*w):.0f}. An expectation, no evidence")
            draw.append((p or q, f"{name} {k + 1}" + ("" if p else "?")))
    return bad, draw


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("face"); ap.add_argument("--photo", nargs=2, metavar=("PHOTO", "OUT")); ap.add_argument("--px", type=float, default=2)
    a = ap.parse_args()
    d = json.loads(text(a.face))
    bad, draw = check_lines(d, a.px)
    if "corners" not in d:
        if not d.get("lines") or {"points", "rows", "circles", "grid", "divide", "middle"} & set(d):
            sys.exit("corners are missing: only lines can do without")
        print(f"RESULT {bad} not where they were expected")
        return int(bool(bad))
    c = np.array(d["corners"], float)
    if c.shape != (4, 2):
        sys.exit("corners: four points of [x, y]")
    if c[:2, 1].mean() < c[2:, 1].mean():
        sys.exit("refused: the lower corners lie above the upper ones on the photo. Order: lower left, lower right, upper right, upper left, with y down")
    if c[[0, 3], 0].mean() > c[[1, 2], 0].mean():
        sys.exit("refused: the left corners lie to the right of the others. Order: lower left, lower right, upper right, upper left")
    e = np.roll(c, -1, 0) - c
    turn = e[:, 0] * np.roll(e, -1, 0)[:, 1] - e[:, 1] * np.roll(e, -1, 0)[:, 0]
    if not (turn < 0).all():
        sys.exit("refused: the corners are no rectangle seen from outside. Order: lower left, lower right, upper right, upper left")
    size, flat = d.get("size") or [None, None], c.ravel()
    place = lambda p: margin(lambda v: on(to_face(v[:8].reshape(4, 2)), v[8:]), [*flat, *p], a.px)
    pixel = lambda uv: on(np.linalg.inv(to_face(c)), uv)

    def say(u, m, k):
        return f"{u:.3f} +/- {m:.3f}" + (f" = {u * size[k]:.3f} +/- {m * size[k]:.3f} m" if size[k] else "")
    mid = pixel((.5, .5))
    print(f"middle: the diagonals cross at {mid[0]:.0f}, {mid[1]:.0f} px; the middle between the corners by eye would be {c.mean(0)[0]:.0f}, {c.mean(0)[1]:.0f}")
    for name, p in d.get("points", {}).items():
        at, m = place(p)
        print(f"{name}: across {say(at[0], m[0], 0)}; up {say(at[1], m[1], 1)}")
        draw.append((p, name))
    for name in d.get("middle", []):
        if name not in d.get("points", {}):
            sys.exit(f"middle: {name} is not among the points")
        at, m = place(d["points"][name])
        off = abs(at[0] - .5) > 3 * m[0]
        bad += off
        print(f"{'FAIL' if off else 'ok  '} {name} {'does not lie' if off else 'lies'} halfway: {say(at[0], m[0], 0)}")
    for name, row in d.get("rows", {}).items():
        seen = [k for k, p in enumerate(row) if p]
        if len(seen) < 3:
            sys.exit(f"rows: {name} needs 3 or more visible places; with 2 every row is even")
        got = [place(row[k])[0] for k in seen]
        axis = int(np.ptp([g[1] for g in got]) > np.ptp([g[0] for g in got]))      # beside or above each other
        across, spots = np.mean([g[1 - axis] for g in got]), [v for k in seen for v in row[k]]

        def rhythm(use):
            """Of the places in use: first, step, and how far every place is from it. The margin follows the corners along with the row."""
            def f(v):
                H = to_face(v[:8].reshape(4, 2))
                at = np.array([on(H, p)[axis] for p in v[8:].reshape(-1, 2)])
                step, first = np.polyfit([seen[i] for i in use], at[use], 1)
                return [first, step, *(at - first - step * np.array(seen))]
            return margin(f, [*flat, *spots], a.px)
        every = list(range(len(seen)))
        r, m = rhythm(every)
        off = [i for i in every if abs(r[2 + i]) > 3 * m[2 + i]]
        if off and len(seen) > 3:      # one that is out bends the line: does the rest agree without it?
            for i in sorted(every, key=lambda i: -abs(r[2 + i])):
                r2, m2 = rhythm([k for k in every if k != i])
                if all(abs(r2[2 + k]) <= 3 * m2[2 + k] for k in every if k != i):
                    r, m, off = r2, m2, [i]
                    break
        first, step = r[:2]
        use = [k for k in every if k not in off] if len(off) == 1 else every

        def later(k):
            """Place of number k, with a margin that grows the further it lies from what is seen."""
            def f(v):
                H = to_face(v[:8].reshape(4, 2))
                at = np.array([on(H, p)[axis] for p in v[8:].reshape(-1, 2)])
                b, a_ = np.polyfit([seen[i] for i in use], at[use], 1)
                return [a_ + b * k]
            return margin(f, [*flat, *spots], a.px)[1][0]
        bad += bool(off)
        print(f"{'FAIL' if off else 'ok  '} {name}: {'not evenly spaced' if off else 'evenly spaced'}, step {say(step, m[1], axis)}")
        for i in off:
            print(f"     number {seen[i] + 1} lies {say(r[2 + i], m[2 + i], axis)} from the rhythm. Real, or another size, or clicked wrong? Look")
        for k in range(len(row)):
            if row[k]:
                draw.append((row[k], f"{name} {k + 1}"))
            else:
                p = pixel((first + step * k, across) if axis == 0 else (across, first + step * k))
                print(f"     number {k + 1}, hidden: expected at {p[0]:.0f}, {p[1]:.0f} px, {say(first + step * k, later(k), axis)}. An expectation, no evidence")
                draw.append((p, f"{name} {k + 1}?"))
    rings = []
    for name, rim in d.get("circles", {}).items():
        if len(rim) < 5:
            sys.exit(f"circles: {name} needs 5 or more points, spread around the rim")
        both = bool(size[0] and size[1])

        def ring(v):
            """Upright ellipse in the face: middle and half axes, then how far each point is off as part of the size."""
            H, p = to_face(v[:8].reshape(4, 2)), v[8:].reshape(-1, 2)
            p = np.array([on(H, k) for k in p]) * (size if both else (1, 1))
            mid = p.mean(0)
            q = (p - mid) / (sz := np.ptp(p, 0).max())
            if both:      # a circle
                x = np.linalg.lstsq(np.c_[2 * q, np.ones(len(q))], (q ** 2).sum(1), rcond=None)[0]
                rx = ry = (x[2] + x[0] ** 2 + x[1] ** 2) ** .5
                o = x[:2]
            else:
                x = np.linalg.lstsq(np.c_[q[:, 0], q[:, 1] ** 2, q[:, 1], np.ones(len(q))], q[:, 0] ** 2, rcond=None)[0]      # x2 = a x - b y2 + ...
                o = np.array([x[0] / 2, -x[2] / 2 / x[1]])
                rx = max(x[3] + o[0] ** 2 - x[1] * o[1] ** 2, 0) ** .5
                ry = rx / max(-x[1], 1e-9) ** .5
            return [*(mid + o * sz), rx * sz, ry * sz, *(np.hypot(*((q - o) / (rx, ry)).T) - 1)]
        r, m = margin(ring, [*flat, *(v for p in rim for v in p)], a.px)
        off = (np.abs(r[4:]) > 3 * np.maximum(m[4:], 1e-3)).any()
        bad += off
        if both:
            print(f"{'FAIL' if off else 'ok  '} {name}: {'not round' if off else 'round'}, diameter {2 * r[2]:.3f} +/- {2 * m[2]:.3f} m, middle {r[0]:.3f} m across, {r[1]:.3f} m up" + (f"; up to {np.abs(r[4:]).max() * r[2]:.3f} m off. Not round, not in this face, or a size of the face is wrong" if off else ""))
        else:
            ratio = r[3] / r[2]
            print(f"{'FAIL' if off else 'ok  '} {name}: middle {r[0]:.3f} across, {r[1]:.3f} up" + (". No circle or ellipse that stands upright in this face" if off else f". If it is a circle, the face is {ratio:.3f} +/- {ratio * np.hypot(m[2] / r[2], m[3] / r[3]):.3f} times as wide as high"))
        t = np.linspace(0, 2 * np.pi, 73)
        rings.append(np.array([pixel(((r[0] + r[2] * np.cos(k)) / (size[0] if both else 1), (r[1] + r[3] * np.sin(k)) / (size[1] if both else 1))) for k in t]))
        draw.append((pixel((r[0] / (size[0] if both else 1), r[1] / (size[1] if both else 1))), name))
    if d.get("grid"):
        if not all(size) or not 0 < d["grid"] < max(size):
            sys.exit("grid: squares in metres need both sizes of the face, and must fit in it. Not known? Use divide")
        cuts = [[i * d["grid"] / s for i in range(int(s / d["grid"] - 1e-6) + 1)] + [1] for s in size]
    else:
        cuts = [[i / n for i in range(n + 1)] for n in d.get("divide", [2, 2])]
    if max(map(len, cuts)) > 200:
        sys.exit("more than 200 squares in a row: take larger ones")
    for k, name in enumerate(("columns", "rows")):
        if d.get("divide") or d.get("grid"):
            print(f"{name}: " + "; ".join("{:.0f}, {:.0f}".format(*pixel((u, 0) if k == 0 else (0, u))) for u in cuts[k][1:-1]) + (" px along the lower edge" if k == 0 else " px along the left edge"))
    if a.photo:
        import cv2
        im = cv2.imread(a.photo[0])
        if im is None:
            sys.exit(f"cannot read {a.photo[0]}")
        w, q = max(1, round(max(im.shape) / 900)), lambda p: tuple(int(round(v)) for v in p)
        for u in cuts[0]:
            cv2.line(im, q(pixel((u, 0))), q(pixel((u, 1))), (255, 200, 0), w, cv2.LINE_AA)
        for u in cuts[1]:
            cv2.line(im, q(pixel((0, u))), q(pixel((1, u))), (255, 200, 0), w, cv2.LINE_AA)
        if d.get("divide") or d.get("grid"):
            for i, (u, u2) in enumerate(zip(cuts[0], cuts[0][1:])):
                for j, (v, v2) in enumerate(zip(cuts[1], cuts[1][1:])):
                    letter = (chr(64 + i // 26) if i > 25 else "") + chr(65 + i % 26)
                    p = pixel(((u + u2) / 2, (v + v2) / 2))
                    wide = np.linalg.norm(pixel((u2, (v + v2) / 2)) - pixel((u, (v + v2) / 2)))
                    if wide > 22 * w:      # else the names cover the photo
                        cv2.putText(im, f"{letter}{j + 1}", q((p[0] - 9 * w, p[1] + 5 * w)), cv2.FONT_HERSHEY_SIMPLEX, .4 * w, (255, 200, 0), w, cv2.LINE_AA)
        cv2.line(im, q(c[0]), q(c[2]), (0, 0, 255), w, cv2.LINE_AA)
        cv2.line(im, q(c[1]), q(c[3]), (0, 0, 255), w, cv2.LINE_AA)
        for ring_ in rings:
            cv2.polylines(im, [np.round(ring_).astype(np.int32)], False, (0, 255, 255), w, cv2.LINE_AA)
        for p, t in draw:
            cv2.circle(im, q(p), 4 * w, (0, 255, 0), w, cv2.LINE_AA)
            cv2.putText(im, t, q((p[0] + 6 * w, p[1] - 6 * w)), cv2.FONT_HERSHEY_SIMPLEX, .5 * w, (0, 255, 0), w, cv2.LINE_AA)
        cv2.imwrite(a.photo[1], im)
    print(f"RESULT {bad} not where they were expected. The margins count {a.px:g} px of clicking, not lens distortion or a face that is not flat")
    return int(bool(bad))


if __name__ == "__main__":
    told(main)
