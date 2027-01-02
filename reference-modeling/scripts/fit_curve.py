#!/usr/bin/env python3
"""Turn a traced outline into a few smooth Bezier pieces, with a corner only where there is one: guitar body, car side, volute, dome.

usage: fit_curve.py traced.json curve.json [--tol 0.3] [--corner 40] (--symmetric | --lopsided "why, on which photo" | --open)      (needs numpy)
traced.json   of trace_outline.py or fit_outline.py, or {"unit": "mm", "points": [[x,y], ...], "holes": [...]}
--tol      how far the curve may lie from the trace, in the unit of the file. Take the error of the trace (a pixel or two): smaller
           copies its jitter, larger rounds things off
--corner   a turn sharper than this many degrees stays a corner
Symmetry  is always tested, about any axis. Most made things have it: covers, bodies, bottles, cars. Off by no more than the trace is
           uncertain? Then the thing is symmetrical and the trace is not
--symmetric  makes both halves exactly alike, from the mean of the two, with a smooth line or a corner on the axis. Refused when they
           differ more than --allow (default 2.5 times --tol: what the trace explains): then it is not symmetrical, or the photo is slanted. Holes follow the
           axis of the outline: one on the axis becomes symmetrical, two others each other's mirror image
--lopsided it is not symmetrical, why, and the photo that shows it; the gate reports it to the user. A closed outline needs one of the two
--open     the points are a line and no closed outline, such as a profile for native.lathe
curve.json holds "bezier": pieces of four points [begin, handle, handle, end]. Every native part that takes an outline or profile reads
it, and its detail then decides how many points it gets; so near and far versions share one curve.
Exit 1 when it takes nearly as many pieces as there were points: then the trace is jitter, or has more detail than --tol allows.
"""
import argparse, json, sys

import numpy as np

from common import text, told


def unit(v):
    return v / (np.linalg.norm(v) or 1)


def at(b, t):
    t = np.asarray(t, float)[:, None]
    return (1 - t) ** 3 * b[0] + 3 * (1 - t) ** 2 * t * b[1] + 3 * (1 - t) * t ** 2 * b[2] + t ** 3 * b[3]


def even(p, step):
    """Points at equal distances along a line, its own points at the ends."""
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.linspace(0, d[-1], max(8, int(np.ceil(d[-1] / step)) + 1))
    return np.c_[np.interp(s, d, p[:, 0]), np.interp(s, d, p[:, 1])]


def one(p, a, b):
    """Best single piece through p with directions a and b at its ends, and how far it is off (largest, and where)."""
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    t, long_ = d / (d[-1] or 1), d[-1]
    for _ in range(12):
        B0, B1, B2, B3 = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3
        rest = p - (B0 + B1)[:, None] * p[0] - (B2 + B3)[:, None] * p[-1]
        A = np.stack([B1[:, None] * a, B2[:, None] * b], -1).reshape(-1, 2)
        k = np.linalg.lstsq(A, rest.ravel(), rcond=None)[0]
        k = np.where((k > 1e-3 * long_) & (k < long_), k, long_ / 3)
        c = np.array([p[0], p[0] + k[0] * a, p[-1] + k[1] * b, p[-1]])
        q = at(c, t)
        # the nearest place on the curve for every point
        s = t[:, None]
        v = 3 * ((1 - s) ** 2 * (c[1] - c[0]) + 2 * (1 - s) * s * (c[2] - c[1]) + s ** 2 * (c[3] - c[2]))
        w = 6 * ((1 - s) * (c[2] - 2 * c[1] + c[0]) + s * (c[3] - 2 * c[2] + c[1]))
        under = (v ** 2).sum(1) + ((q - p) * w).sum(1)
        t = np.clip(t - ((q - p) * v).sum(1) / np.where(np.abs(under) < 1e-12, 1e-12, under), 0, 1)
        t = np.maximum.accumulate(t)
        t[0], t[-1] = 0, 1
    far = np.linalg.norm(at(c, t) - p, axis=1)
    return c, far.max(), int(far.argmax())


def pieces(p, a, b, tol, w):
    if len(p) < 4 or np.linalg.norm(np.diff(p, axis=0), axis=1).sum() < 1e-9:
        return [np.array([p[0], p[0] + (p[-1] - p[0]) / 3, p[0] + (p[-1] - p[0]) * 2 / 3, p[-1]])]
    c, far, k = one(p, a, b)
    if far <= tol or len(p) < 8:
        return [c]
    k = min(max(k, 3), len(p) - 4)
    m = unit(p[min(k + w, len(p) - 1)] - p[max(k - w, 0)])      # they join smoothly
    return pieces(p[:k + 1], a, -m, tol, w) + pieces(p[k:], m, b, tol, w)


def reflect(p, a, m):
    """Mirrored in the line through m in direction a."""
    w = np.array([np.cos(a), np.sin(a)])
    return 2 * (m + ((p - m) @ w)[:, None] * w) - p


def axis_of(p):
    """(angle, point, mean and largest distance between the outline and its mirror image) for the best axis."""
    p = even(np.vstack([p, p[0]]), np.linalg.norm(np.ptp(p, 0)) / 90)[:-1]
    seg = np.linalg.norm(np.roll(p, -1, 0) - p, axis=1)
    m = ((p + np.roll(p, -1, 0)) / 2 * seg[:, None]).sum(0) / seg.sum()
    big, best = np.linalg.norm(np.ptp(p, 0)), None
    off = lambda a, s: apart(reflect(p, a, m + s * np.array([-np.sin(a), np.cos(a)])), p)
    first = sorted((np.sqrt((off(a, 0) ** 2).mean()), a) for a in np.arange(60) * np.pi / 60)[:3]
    for _, a in first:
        s, da, ds = 0.0, np.pi / 60, big / 60
        for _ in range(9):
            tries = [(np.sqrt((off(a + i * da, s + j * ds) ** 2).mean()), a + i * da, s + j * ds) for i in (-1, -.5, 0, .5, 1) for j in (-1, -.5, 0, .5, 1)]
            r, a, s = min(tries)
            da, ds = da / 2, ds / 2
        if best is None or r < best[0]:
            best = r, a, m + s * np.array([-np.sin(a), np.cos(a)])
    r, a, at_ = best
    d = apart(reflect(p, a, at_), p)
    return a, at_, r, d.max(), p[apart(p, reflect(p, a, at_)).argmax()], np.ptp((p - at_) @ (-np.sin(a), np.cos(a)))


def halves(points, a, m, tol, corner):
    """Exactly symmetrical pieces about the axis, from the mean of both halves."""
    p = np.array(points, float)[:, :2]
    p = even(np.vstack([p, p[0]]), max(tol / 2, np.linalg.norm(np.ptp(p, 0)) / 3000))[:-1]
    q = reflect(p, a, m)
    c, d = q, np.roll(q, -1, 0) - q
    mean = np.empty_like(p)
    for i in range(0, len(p), 400):      # halfway to the nearest place on the mirror image
        t = np.clip(((p[i:i + 400, None] - c) * d).sum(-1) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
        n = c + t[..., None] * d
        k = np.linalg.norm(p[i:i + 400, None] - n, axis=-1).argmin(1)
        mean[i:i + 400] = (p[i:i + 400] + n[np.arange(len(k)), k]) / 2
    w, n = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    s = (mean - m) @ n
    cuts = [i for i in range(len(s)) if (s[i] >= 0) != (s[i - 1] >= 0)]
    if len(cuts) != 2:
        sys.exit(f"refused: the outline crosses its axis {len(cuts)} times, and only 2 can be made symmetrical. Split it")
    i, j = cuts if s[cuts[0]] >= 0 else cuts[::-1]
    half = mean[np.arange(i, j if j > i else j + len(s)) % len(s)]
    on = lambda u, v: m + w * np.interp(0, *zip(*sorted([((u - m) @ n, (u - m) @ w), ((v - m) @ n, (v - m) @ w)])))
    half = np.vstack([on(mean[i - 1], half[0]), half, on(half[-1], mean[j])])
    k = max(3, int(3 * tol / max(np.linalg.norm(half[2] - half[1]), 1e-9)), len(half) // 60)
    ends = []
    for q in (half, half[::-1]):      # square to the axis is smooth there, else it is a point
        u = unit(q[min(k, len(q) - 1)] - q[0])
        ends.append(n if u @ n > np.cos(np.radians(corner / 2)) else None)
    got, corners = fit(half, False, tol, corner, ends)
    other = [reflect(c[::-1], a, m) for c in got[::-1]]
    return got + other, corners


def fit(points, closed, tol, corner, ends=(None, None)):
    """(pieces, corners)"""
    p = np.array(points, float)[:, :2]
    p = p[np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-9]]
    if closed and np.linalg.norm(p[0] - p[-1]) > 1e-9:
        p = np.vstack([p, p[0]])
    raw = p.copy()
    round_ = np.linalg.norm(np.diff(p, axis=0), axis=1).sum()
    step = max(min(tol, round_ / 200), round_ / 6000)
    p = even(p, step)
    n, w = len(p) - closed, max(2, int(round(3 * tol / step)))
    if closed:
        p = p[:-1]
    i = np.arange(n)
    near = lambda k: p[k % n] if closed else p[np.clip(k, 0, n - 1)]
    a, b = p - near(i - w), near(i + w) - p
    turn = np.degrees(np.abs(np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(1))))
    if not closed:
        turn[:w] = turn[-w:] = 0
    sharp = [k for k in np.nonzero(turn > corner)[0] if turn[k] >= max(turn[(k + j) % n] if closed or 0 <= k + j < n else 0 for j in range(-w, w + 1))]
    keep = []
    for k in sharp:      # equal neighbours are one corner
        if not keep or k - keep[-1] > w:
            keep.append(int(k))
    if closed and len(keep) > 1 and keep[0] + n - keep[-1] <= w:
        keep.pop()
    cuts = keep if closed else [0, *keep, n - 1]
    for k in keep:      # even steps cut a corner off: back to the point of the trace itself
        o = np.linalg.norm(raw - p[k], axis=1)
        p[k] = raw[o.argmin()] if o.min() < 2 * step else p[k]
    way = lambda q: unit(q[min(w, len(q) - 1)] - q[0])
    v = max(w, n // 120)      # a direction from a longer stretch does not follow the jitter
    if closed and not cuts:      # no corner at all: begin where it is flattest, and join smoothly there
        k = int(np.convolve(np.r_[turn, turn[:2 * w]], np.ones(2 * w + 1), "valid")[:n].argmin()) + w
        q = near(np.arange(k, k + n + 1))
        m = unit(near(np.array([k + v]))[0] - near(np.array([k - v]))[0])
        return pieces(q, m, -m, tol, v), []
    out = []
    for k, m in zip(cuts, cuts[1:] + ([cuts[0] + n] if closed else [])):
        q = near(np.arange(k, m + 1))
        out += pieces(q, ends[0] if ends[0] is not None and k == 0 and not closed else way(q), ends[1] if ends[1] is not None and m == n - 1 and not closed else way(q[::-1]), tol, v)
    return out, [p[k] for k in keep]


def near_on(p, q):
    """For each of p the nearest place on the closed line q."""
    d = np.roll(q, -1, 0) - q
    t = np.clip(((p[:, None] - q) * d).sum(-1) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
    n = q + t[..., None] * d
    return n[np.arange(len(p)), np.linalg.norm(p[:, None] - n, axis=-1).argmin(1)]


def round_(p):
    """(middle, radius, largest distance from it) of the best circle."""
    x, *_ = np.linalg.lstsq(np.c_[2 * p, np.ones(len(p))], (p ** 2).sum(1), rcond=None)
    r = np.sqrt(max(x[2] + x[:2] @ x[:2], 0))
    return (x[:2], float(r), float(abs(np.linalg.norm(p - x[:2], axis=1) - r).max())) if len(p) > 7 else None


def arcs(m, r):
    k, c = .5522847498 * r, []      # why: four cubic pieces make a circle to 0.03%
    for i in range(4):
        u, v = np.array([[np.cos(i * np.pi / 2), np.sin(i * np.pi / 2)], [-np.sin(i * np.pi / 2), np.cos(i * np.pi / 2)]])
        c.append(np.array([m + r * u, m + r * u + k * v, m + r * v + k * u, m + r * v]))
    return c


def put(out, name, got, twins):
    b = [[q.tolist() for q in c] for c in got]
    if name == "outline":
        out["bezier"] = b
        out.setdefault("bezier_holes", [])
    else:
        out["bezier_holes"].append(b)
        twins[int(name.split()[1]) - 1] = b


def apart(p, q):
    """For each of p the distance to the closed line q."""
    a, b = q, np.roll(q, -1, 0)
    d = b - a
    t = np.clip(((p[:, None] - a) * d).sum(-1) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
    return np.linalg.norm(p[:, None] - a - t[..., None] * d, axis=-1).min(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("traced"); ap.add_argument("out"); ap.add_argument("--tol", type=float, default=.3); ap.add_argument("--corner", type=float, default=40)
    ap.add_argument("--symmetric", action="store_true"); ap.add_argument("--allow", type=float); ap.add_argument("--lopsided", default="", metavar="WHY", help="it is not symmetrical, and the photo that shows it"); ap.add_argument("--open", action="store_true")
    a = ap.parse_args()
    d = json.loads(text(a.traced))
    if len(d.get("shapes", [])) == 1:      # a small part traced by trace_mark.py
        from trace_mark import flat
        e = d.pop("shapes")[0]
        d.pop("mark", None)
        d["points"], d["holes"] = flat(e["bezier"], 20).tolist(), [flat(h, 20).tolist() for h in e["bezier_holes"]]
    if "shapes" in d:
        sys.exit("this file holds a mark of several shapes, and those are curves already: give it to native.extrude")
    if "bezier" in d:
        sys.exit("this file holds Bezier pieces already: give the trace")
    if len(d.get("points", [])) < (2 if a.open else 3) or a.tol <= 0:
        sys.exit("points: a traced outline, and --tol above 0")
    by = d.get("unit", "mm")
    out, bad = {k: v for k, v in d.items() if k not in ("points", "holes")}, 0
    out["unit"], out["closed"] = by, not a.open
    if a.lopsided:
        out["lopsided"] = a.lopsided
    main_axis, twins = None, {}
    for name, line in [("outline", d["points"]), *((f"hole {i + 1}", h) for i, h in enumerate(d.get("holes", [])))]:
        ring_ = not a.open or name != "outline"
        if ring_:
            flat_ = np.array(line, float)[:, :2]
            circle = round_(flat_)
            if name != "outline" and a.symmetric and main_axis:      # a hole belongs to the axis of the whole
                ang, mid, limit_ = main_axis
                far_ = [(apart(reflect(flat_, ang, mid), np.array(h, float)[:, :2]).max(), k) for k, h in enumerate(d["holes"])]
                most, twin = min(far_)
                me_ = int(name.split()[1]) - 1
                if most > limit_:
                    bad += 1
                    print(f"FAIL {name}: no hole lies opposite it, the nearest is {most:.2f} off. Then the part is not symmetrical, or a hole is missing")
                    continue
                if twin < me_ and twin in twins:
                    out["bezier_holes"].append([[q.tolist() for q in reflect(np.array(c), ang, mid)] for c in np.array(twins[twin])[::-1, ::-1]])
                    print(f"ok   {name}: mirror image of hole {twin + 1}")
                    continue
                if twin != me_:
                    line, circle = ((flat_ + near_on(flat_, reflect(np.array(d["holes"][twin], float)[:, :2], ang, mid))) / 2).tolist(), None
                rms, where, wide = 0, flat_[0], np.ptp(flat_, 0).max()
                if twin == me_:
                    pass
            else:
                ang, mid, rms, most, where, wide = axis_of(flat_)
            sure, allow = most <= 2.5 * a.tol, a.allow or 2.5 * a.tol
            if name == "outline":
                main_axis = ang, mid, allow
            deg = np.degrees(ang) % 180
            if circle and circle[2] <= 1.5 * a.tol:
                got, corners = arcs(*circle[:2]), []
                print(f"ok   {name}: a circle, diameter {2 * circle[1]:.3f} at {circle[0][0]:.3f}, {circle[0][1]:.3f}. Compare that with the book")
                put(out, name, got, twins)
                continue
            print(f"     {name}: best axis at {deg:.1f} degrees through {mid[0]:.1f}, {mid[1]:.1f}; the halves differ {rms:.2f} {by} on average, at most {most:.2f} at {where[0]:.1f}, {where[1]:.1f}")
            if a.symmetric and most > allow:
                bad += 1
                print(f"FAIL {name}: {most:.2f} is more than the {allow:.2f} that may be evened out. Not symmetrical in reality? Then --lopsided \"what breaks it, on which photo\". Else: a slanted photo (straighten it first), a shadow, or something lies over it")
            elif not a.symmetric and not a.lopsided:
                bad += name == "outline"
                print(f"{'FAIL' if name == 'outline' else 'NOTE '} {name}: say which it is: --symmetric, or --lopsided \"what breaks it, on which photo\"")
            if not a.symmetric and most <= allow:
                print(f"NOTE  {name}: " + ("symmetrical as far as the trace can tell. Use --symmetric" if sure else "nearly symmetrical. Made things rarely are nearly: look at that place. Slant, shadow, something over it? Then --symmetric. Seen in reality? Then write that down with its photo"))
        if a.symmetric and ring_ and most <= allow and (name == "outline" or twin == me_):
            got, corners = halves(line, ang, mid, a.tol, a.corner)
            out.setdefault("symmetric", []).append({"what": name, "axis_deg": round(float(deg), 3), "through": np.round(mid, 4).tolist(), "evened_out": round(float(most), 3)})
        else:
            got, corners = fit(line, ring_, a.tol, a.corner)
        curve = np.concatenate([at(c, np.linspace(0, 1, 60)[:-1]) for c in got])
        far = apart(np.array(line, float)[:, :2], np.vstack([curve, got[-1][3]]) if a.open else curve).max()
        limit = 2 * a.tol + (most / 2 if a.symmetric and ring_ else 0)
        many = len(got) > max(8, len(line) / 3)
        bad += many or far > limit
        print(f"{'FAIL' if many or far > limit else 'ok  '} {name}: {len(line)} points became {len(got)} pieces, at most {far:.2f} {by} from the trace"
              + (". Nearly as many as there were points: jitter, or --tol is finer than the trace" if many else ""))
        for c in corners[:12]:
            print(f"     corner at {c[0]:.1f}, {c[1]:.1f}. Is there one in reality?")
        bends = []      # where it changes from hollow to round
        for c in got:
            t = np.linspace(.02, .98, 25)[:, None]
            v = (1 - t) ** 2 * (c[1] - c[0]) + 2 * (1 - t) * t * (c[2] - c[1]) + t ** 2 * (c[3] - c[2])
            w = (1 - t) * (c[2] - 2 * c[1] + c[0]) + t * (c[3] - 2 * c[2] + c[1])
            k = 2 / 3 * (v[:, 0] * w[:, 1] - v[:, 1] * w[:, 0]) / np.maximum((v ** 2).sum(1), 1e-12) ** 1.5
            bends += [(np.sign(k_), q) for k_, q in zip(k, at(c, t[:, 0]))]
        runs = []
        for k, q in bends:
            if not runs or runs[-1][0] != k:
                runs.append((k, [q]))
            else:
                runs[-1][1].append(q)
        ring = not a.open or name != "outline"
        if ring and len(runs) > 1 and runs[0][0] == runs[-1][0]:
            runs[0] = (runs[0][0], runs.pop()[1] + runs[0][1])

        def rise(q):
            """How far a stretch stands off from the line between its ends."""
            q = np.array(q)
            w = unit(q[-1] - q[0])
            return np.abs((q - q[0]) @ (-w[1], w[0])).max()
        runs = [r for r in runs if rise(r[1]) > a.tol]      # less is no bend but jitter
        turns = [(np.array(r[1][-1]) + m[1][0]) / 2 for r, m in zip(runs, runs[1:] + (runs[:1] if ring else [])) if r[0] != m[0]]
        print(f"     changes {len(turns)} times between hollow and round" + (": " + "; ".join(f"{x:.0f}, {y:.0f}" for x, y in turns[:10]) + ". As many as you see on the photo? More is a bump, fewer something smoothed away" if turns else ""))
        put(out, name, [np.round(c, 6) for c in got], twins)
    if not out.get("bezier_holes"):
        out.pop("bezier_holes", None)
    if bad:
        print(f"RESULT refused, {a.out} was not written")
        return 1
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f)
    return 0


if __name__ == "__main__":
    told(main)
