#!/usr/bin/env python3
"""What one photo tells through its vanishing points: are the lines right, where is the horizon, how high are things, and where
does a wall along the street stand? For places that solve_camera.py cannot reach, and as an independent check on it.

usage: horizon.py lines.json [--photo photo.jpg out.png] [--px 2]      (needs numpy; opencv for the picture)
{"image": [w, h],                      "principal": [x, y] when cropped, "focal_px": when known
 "level": {"street": [[x,y, x,y], ...],     lines that are level and parallel in reality (sills, eaves, kerbs, joints): one group
           "side": [[x,y, x,y], ...]},      per direction, 2+ lines each, far apart; with 3+ each group checks itself
 "up": [[x,y, x,y], ...],                   upright lines, when the camera was tilted
 "square": ["street", "side"],              two directions at right angles: gives the focal length
 "known": {"foot": [x,y], "top": [x,y], "metres": 2.0}     one upright thing of known height on the ground, or "eye": 1.6 (camera height)
 "heights": {"lamp": {"foot": [x,y], "top": [x,y]}},       how high are these? Foot on the same level ground
 "feet": {"door": [x,y]},                                  where on the ground? right of and ahead of the camera
 "walls": {"left": {"along": "street", "foot": [x,y]}}}    how far beside the camera runs this wall? Any point of its foot
Checks: lines of a group meet in one point; the points of 3+ level directions lie on one line, the horizon; upright lines agree.
With one level direction only, the horizon is taken level: hold for a photo that was not tilted sideways.
Everything carries the margin of --px clicking. Focal length unknown? Then it tries wide angle to short telephoto and the margin shows
what that costs: little for a wall seen along the street, much for a distance ahead. Without "known" or "eye": no metres.
Exit 1 when a check fails or the lines cannot give an answer. Street that slopes, lens that bends lines: not counted.
"""
import argparse, json, sys

import numpy as np

from common import text, told
from crosslines import margin

FOCAL = (.7, 1, 1.5, 2.2)      # why: 25 to 80 mm on full frame, as parts of the longest side


def unit(v):
    return v / (np.linalg.norm(v) or 1)


def meet(lines):
    """Where these lines (n x 4) come together, as a point that may lie infinitely far away."""
    p, q = np.c_[lines[:, :2], np.ones(len(lines))], np.c_[lines[:, 2:], np.ones(len(lines))]
    n = np.cross(p, q)
    n /= np.linalg.norm(n[:, :2], axis=1)[:, None]      # n . point is now a distance
    w = np.linalg.norm(lines[:, 2:] - lines[:, :2], axis=1)      # a long line says more
    return np.linalg.svd(n * w[:, None])[2][-1]


def stray(lines, v):
    """How far the end of each line is from the line through its middle to the meeting point."""
    out = []
    for l in lines:
        mid, half = (l[:2] + l[2:]) / 2, (l[2:] - l[:2]) / 2
        way = unit(v[:2] - v[2] * mid)
        out.append(half[0] * way[1] - half[1] * way[0])
    return out


class View:
    """All answers from one set of clicked numbers; run again with each number moved, for the margin."""

    def __init__(self, d, focal=None):
        w, h = d["image"]
        self.s, self.c = max(w, h), np.array(d.get("principal", [w / 2, h / 2]), float)
        self.d, self.notes = d, []
        at = lambda a: (np.array(a, float).reshape(-1, 2) - self.c) / self.s
        self.groups = {k: at(v).reshape(-1, 4) for k, v in d.get("level", {}).items()}
        self.at = lambda p: np.array([*at(p)[0], 1.0])
        self.v = {k: meet(v) for k, v in self.groups.items()}
        self.up = meet(at(d["up"]).reshape(-1, 4)) if d.get("up") else None
        self.focal = focal / self.s if focal else None
        if d.get("focal_px"):
            self.focal = d["focal_px"] / self.s
        elif d.get("square"):
            a, b = (self.v[k] for k in d["square"])
            f2 = -(a[:2] @ b[:2]) / (a[2] * b[2]) if a[2] and b[2] else -1
            self.focal = f2 ** .5 if f2 > 0 else float("nan")
        vs = np.array([unit(v) for v in self.v.values()])
        if len(vs) > 1:
            l = np.linalg.svd(vs)[2][-1]
        elif self.up is not None:      # through the only point, square to the uprights in the middle
            n = unit(self.up[:2])      # from the middle of the picture to where the uprights meet
            l = np.array([n[0] * vs[0][2], n[1] * vs[0][2], -(n @ vs[0][:2])])
        else:
            l = np.cross(vs[0], [1, 0, 0])      # level, through the only point
        l = l / np.linalg.norm(l[:2])
        self.l = l if l[1] > 0 else -l      # positive below the horizon
        self.plumb = self.up if self.up is not None else np.array([self.l[0] * (f2 := self.focal ** 2), self.l[1] * f2, self.l[2]]) if self.focal and self.focal == self.focal else np.array([*self.l[:2], 0])
        self.eye = d.get("eye")
        if d.get("known"):
            k = self.at(d["known"]["foot"])
            self.eye = d["known"]["metres"] * self.high(k, self.level_with(k)) / self.high(k, self.at(d["known"]["top"]))

    def level_with(self, foot):
        """The place right above a foot, at the height of the camera."""
        p = np.cross(np.cross(foot, self.plumb), self.l)
        return p / p[2]

    def high(self, foot, top):
        """Height in an unknown unit that is the same everywhere on this ground."""
        return np.linalg.norm(np.cross(foot, top)) / ((self.l @ foot) * np.linalg.norm(np.cross(self.plumb, top)))

    def height(self, h):
        f = self.at(h["foot"])
        return self.eye * self.high(f, self.at(h["top"])) / self.high(f, self.level_with(f))

    def ground(self, foot):
        """Place on the ground in camera axes, and which way is up."""
        f = self.focal
        n = -unit(np.array([self.l[0] * f, self.l[1] * f, self.l[2]]))
        r = np.array([foot[0] / f, foot[1] / f, 1])
        return r * self.eye / -(n @ r), n

    def spot(self, foot):
        p, n = self.ground(self.at(foot))
        ahead = unit(np.array([0, 0, 1]) - n[2] * n)
        return [p @ np.cross(ahead, n), p @ ahead]

    def beside(self, w):
        p, n = self.ground(self.at(w["foot"]))
        v = self.v[w["along"]]
        way = unit(np.array([v[0] / self.focal, v[1] / self.focal, v[2]]))
        way = unit(way - (way @ n) * n) * (1 if way[2] > 0 else -1)
        return p @ np.cross(way, n)


def clicks(d):
    """Every clicked number in the file, with the way to put another in its place."""
    out = []

    def walk(o):
        for k, v in (o.items() if isinstance(o, dict) else enumerate(o)):
            if isinstance(v, (dict, list)):
                walk(v)
            elif isinstance(v, (int, float)) and not isinstance(o, dict):
                out.append((o, k))
    for key in ("level", "up", "known", "heights", "feet", "walls"):
        if key in d:
            walk({key: d[key]})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("lines"); ap.add_argument("--photo", nargs=2, metavar=("PHOTO", "OUT")); ap.add_argument("--px", type=float, default=2)
    a = ap.parse_args()
    d = json.loads(text(a.lines))
    if not d.get("level") or any(len(v) < 2 for v in d["level"].values()) or len(d.get("up", [0, 0])) < 2:
        sys.exit("level needs at least one direction, and every direction and up 2 or more lines")
    names = {*d["level"]}
    wrong = [k for k in [*d.get("square", []), *(w["along"] for w in d.get("walls", {}).values())] if k not in names]
    if wrong:
        sys.exit(f"{wrong[0]} is no direction under level")
    metric = d.get("known") or d.get("eye")
    if not metric and any(d.get(k) for k in ("heights", "feet", "walls")):
        sys.exit("heights, feet and walls need one known height on the same ground (known), or the height of the camera (eye)")
    base = clicks(d)
    start = [o[k] for o, k in base]

    def ask(f, focal=None):
        def g(v):
            for (o, k), x in zip(base, v):
                o[k] = x
            return np.atleast_1d(np.array(f(View(d, focal)), float))
        try:
            return margin(g, start, a.px)
        finally:
            g(start)
    view, bad = View(d), 0
    s = view.s
    pix = lambda v: f"{v[0] / v[2] * s + view.c[0]:.0f}, {v[1] / v[2] * s + view.c[1]:.0f} px" if abs(v[2]) > 1e-4 else "infinitely far: seen square on"
    for k, g in [*view.groups.items(), *([("up", None)] if view.up is not None else [])]:
        lines = (lambda w, k=k: w.groups[k]) if g is not None else lambda w: ((np.array(d["up"], float).reshape(-1, 2) - w.c) / w.s).reshape(-1, 4)
        v = view.v[k] if g is not None else view.up
        n = len(lines(view))
        if n < 3:
            print(f"      {k}: meets at {pix(v)}; 2 lines always meet, a third would check them")
            continue
        r, m = ask(lambda w, k=k: np.array(stray(lines(w), w.v[k] if k in w.v else w.up)) * w.s)
        off = [i for i in range(n) if abs(r[i]) > 3 * max(m[i], .1)]
        bad += bool(off)
        print(f"{'FAIL' if off else 'ok  '}  {k}: {n} lines meet at {pix(v)}" + (f", but line {', '.join(str(i + 1) for i in off)} runs {max(abs(r[i]) for i in off):.0f} px past it. Not parallel in reality, or clicked wrong" if off else ""))
    if len(names) > 2:
        r, m = ask(lambda w: [abs(unit(v) @ unit(w.l)) for v in w.v.values()])      # abs: a point far away may flip sides
        off = [k for k, x, y in zip(d["level"], r, m) if abs(x) > 3 * max(y, 1e-4)]
        bad += bool(off)
        print(f"{'FAIL' if off else 'ok  '}  horizon: {len(names)} level directions {'do not share one: one of them slopes, or is drawn wrong' if off else 'share one'}")
    l = view.l
    at = lambda x: ((-(l[0] * (x - view.c[0]) / s + l[2]) / l[1]) * s + view.c[1]) if abs(l[1]) > 1e-9 else float("nan")
    print(f"      horizon: from {at(0):.0f} px at the left edge to {at(d['image'][0]):.0f} px at the right" + ("" if len(names) > 1 or view.up is not None else ", taken level because there is one direction"))
    if len(names) > 1 and view.up is not None and abs(view.up[2]) > 1e-3:
        # the uprights point straight at the horizon through the middle of the picture
        r, m = ask(lambda w: [w.s * ((w.up[:2] / w.up[2]) @ (-unit(w.l[:2])[1], unit(w.l[:2])[0]))])
        off = abs(r[0]) > 3 * max(m[0], 1) and abs(r[0]) > .02 * s
        bad += bool(off)
        print(f"{'FAIL' if off else 'ok  '}  uprights and horizon {'point ' + format(abs(r[0]), '.0f') + ' px beside the middle of the picture. Cropped? Then give principal' if off else 'agree on the middle of the picture'}")
    known = bool(view.focal)
    if view.focal and view.focal != view.focal:
        print("FAIL  square: these two directions cannot be at right angles in this photo, or one is seen square on. Is it cropped? Then give principal")
        bad, known = bad + 1, False
        d.pop("square")
    elif d.get("square"):
        r, m = ask(lambda w: w.focal * w.s)
        weak = m[0] > .1 * r[0]
        bad += bool(weak)
        print(f"{'FAIL' if weak else 'ok  '}  focal length {r[0]:.0f} +/- {m[0]:.0f} px" + (": too uncertain, the lines run too square to the view" if weak else ""))
    if metric:
        guess = [None] if known else [k * s for k in FOCAL]

        def tell(name, f, words):
            """The answer, and as margin what clicking and an unknown focal length do."""
            got = [ask(f, k) for k in guess]
            v = np.array([g[0] for g in got])
            mid, m = (v.max(0) + v.min(0)) / 2, np.ptp(v, 0) / 2 + np.max([g[1] for g in got], 0)
            print(f"      {name}: " + ", ".join(w.format(abs(x) if "|" in w else x, y).replace("|", "left" if x < 0 else "right") for w, x, y in zip(words, mid, m)))
        if d.get("known"):
            tell("camera", lambda w: w.eye, ["{:.2f} +/- {:.2f} m above the ground"])
        for k, h in d.get("heights", {}).items():
            tell(k, lambda w, h=h: w.height(h), ["{:.2f} +/- {:.2f} m high"])
        low = [k for k, p in [*d.get("feet", {}).items(), *((k, w["foot"]) for k, w in d.get("walls", {}).items())] if view.l @ view.at(p) <= .005]
        if low:
            sys.exit(f"{low[0]}: its foot lies on or above the horizon. On level ground every foot is below it")
        for k in d.get("feet", {}):
            tell(k, lambda w, k=k: w.spot(w.d["feet"][k]), ["{:.2f} +/- {:.2f} m to the |", "{:.2f} +/- {:.2f} m ahead"])
        for k in d.get("walls", {}):
            tell(k, lambda w, k=k: w.beside(w.d["walls"][k]), ["runs {:.2f} +/- {:.2f} m to the | of the camera"])
        if not known:
            print("NOTE  focal length unknown, so the margins cover 25 to 80 mm. A second direction at right angles (square), or focal_px, narrows them")
    if a.photo:
        import cv2
        im = cv2.imread(a.photo[0])
        if im is None:
            sys.exit(f"cannot read {a.photo[0]}")
        w, q = max(1, round(max(im.shape) / 900)), lambda x, y: (int(np.clip(round(x), -30000, 30000)), int(np.clip(round(y), -30000, 30000)))
        colours = [(0, 0, 255), (0, 200, 0), (255, 120, 0), (200, 0, 200)]
        for i, (k, v) in enumerate([*view.v.items(), *([("up", view.up)] if view.up is not None else [])]):
            for x0, y0, x1, y1 in np.array(d["level"].get(k, d.get("up", [])), float).reshape(-1, 4):
                cv2.line(im, q(x0, y0), q(x1, y1), colours[i % 4], 2 * w, cv2.LINE_AA)
                if abs(v[2]) > 1e-3:
                    cv2.line(im, q((x0 + x1) / 2, (y0 + y1) / 2), q(v[0] / v[2] * s + view.c[0], v[1] / v[2] * s + view.c[1]), colours[i % 4], w, cv2.LINE_AA)
        if at(0) == at(0):
            cv2.line(im, q(0, at(0)), q(im.shape[1], at(im.shape[1])), (0, 255, 255), w, cv2.LINE_AA)
        cv2.imwrite(a.photo[1], im)
    print(f"RESULT {bad} checks failed. The margins count {a.px:g} px of clicking, not a sloping street or a lens that bends lines" + ("; nor a camera held askew: with one direction and no up, 1 degree is easily 5 cm" if len(names) == 1 and view.up is None else ""))
    return int(bool(bad))


if __name__ == "__main__":
    told(main)
