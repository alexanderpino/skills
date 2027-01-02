#!/usr/bin/env python3
"""Fit a simple shape on the edges of a tower, wing, roof, apse, dome, column, knob or ring in one or more photos with solved cameras.
A few numbers follow from many edge points, so it is steadier than clicking a width.

usage: fit_shape.py tower.json [--out fit.json] [--px 2] [--tol 0.1] [--snap 6] [--draw prefix]      (needs numpy, scipy; opencv to draw or snap)
{"shape": "cylinder",                 with "arc": 180 half of one: apse, half-round tower against a wall; lying down (axis x or y) a
                                      barrel vault. Any number of degrees; null: find it. Its flat sides run to the axis
                                      Or one of these:
      cone      also a tapering tower                 ball
      box       block, wing, square tower             dome     ball that is higher or lower than its radius
      prism     as many equal "sides": 6, 8, ...      ring     torus: tyre, moulding round a column, ring handle
      pyramid   the same with a slope: spire, tapering tower; "sides": 4 when not given
 "sides": 8,                          of a prism or pyramid; their radius is from the middle to a flat side, not to a corner
 "axis": "z",                         x or y for something that lies down
 "lean": false,                       true: let the axis lean, as with an old tower
 "rims": {"foot": 0.0, "eave": null}, circles around it, with their height when known, else null
 "known": {"radius": 3.2},            optional: any number the script prints that is known, such as radius, width, depth, turn (degrees),
                                      or "middle": [x, y] in metres ([x, y, z] of ball, dome and ring)
 "photos": [{"camera": "north.json", "photo": "north.jpg",      two or more from different sides; three with corners or arc
             "edges": [[x,y], ...],                             points on the left AND right outline, spread over the height
                                                                (ring: on its outer and its inner outline)
             "corners": [[x,y], ...],                           box, prism, pyramid: points on upright corners seen inside the outline
             "rims": {"foot": [[x,y], ...]},                    points on the visible part of a rim
             "ends": [[x,y], [x,y]],                            ring that does not go all round (arch, handle): the middle of its two ends
             "apex": [x,y]}]}                                   point of a cone or pyramid
One photo alone cannot tell near and small from far and large: it then needs a known radius or middle, or a rim of known height.
Prints the numbers with their margin, and per place how far the real thing departs from the ideal shape. Nothing old is a perfect
cylinder: the shape is the base, the departure is a finding. Exit 1 when the photos cannot fix the shape, or when it departs more
than --tol (default 3% of the radius): then it is another shape, a wrong click or a wrong camera.
--snap N   moves each edge point to the sharpest edge within N pixels, across the outline, and fits again. Look at the drawing after.
"""
import argparse, json, os, sys

import numpy as np

from common import camera, text, told

OUT_OF = .03      # why: part of the radius that masonry, thatch or a worn knob may depart and still be called round


FLAT = ("box", "prism", "pyramid", "slice")      # section with corners, or a flat side
KINDS = ("cylinder", "cone", "ball", "dome", "ring", *FLAT[:-1])


class Shape:
    def __init__(self, d, folder):
        self.d, self.kind, self.folder = d, d.get("shape"), folder
        if self.kind not in KINDS:
            sys.exit(f"shape: one of {', '.join(KINDS)}")
        if "arc" in d:
            if self.kind != "cylinder" or d["arc"] is not None and not 10 <= d["arc"] < 360:
                sys.exit("arc: degrees of a cylinder, from 10 to under 360, or null. A ring has ends; the outline of a ball does not change")
            self.kind = "slice"
        self.point = self.kind in ("ball", "dome", "ring")      # has a middle in space, no sides that run on
        self.sides = d.get("sides", 4) if self.kind in ("prism", "pyramid") else 0
        if self.kind == "prism" and not d.get("sides") or self.sides and not 3 <= self.sides <= 40:
            sys.exit("sides: how many? Count them on the photo: 3 to 40")
        self.turn = {"x": [1, 2, 0], "y": [2, 0, 1], "z": [0, 1, 2]}.get(d.get("axis", "z")) or sys.exit("axis: x, y or z")      # so that the axis is the third
        self.views = []
        for p in d["photos"]:
            c = camera(os.path.join(folder, p["camera"]))
            M = np.array(c["matrix_world"], float)
            self.views.append({**p, "eye": M[:3, 3][self.turn], "R": M[:3, :3][self.turn], "f": c["focal_px"], "c": np.array(c["principal"], float)})
        self.known = d.get("known", {})
        self.rims = d.get("rims", {})
        self.free = [k for k, z in self.rims.items() if z is None]
        for v in self.views:
            for k in v.get("rims", {}):
                if k not in self.rims:
                    sys.exit(f"rims: {k} is used on a photo; name it at the top with its height, or null")
        n = sum(len(v.get("edges", [])) for v in self.views)
        if n < 4:
            sys.exit("edges: 4 or more points, on the left and the right outline")
        if any("corners" in v for v in self.views) and self.kind not in ("box", "prism", "pyramid"):
            sys.exit("corners: only of a box, prism or pyramid")
        if any("apex" in v for v in self.views) and self.kind not in ("cone", "pyramid"):
            sys.exit("apex: only of a cone or pyramid")
        if self.point and (self.rims or d.get("lean") or any("apex" in v for v in self.views)):
            sys.exit(f"a {self.kind} has no rims, apex or lean")
        self.names = (["x", "y", "z"] if self.point else ["x", "y"]) + (["width", "depth"] if self.kind == "box" else ["radius"])
        self.names += ["thickness"] * (self.kind == "ring") + ["height"] * (self.kind == "dome") + ["turn"] * (self.kind in FLAT) + ["arc"] * (self.kind == "slice")
        self.names += ["taper"] * (self.kind in ("cone", "pyramid")) + ["lean_x", "lean_y"] * bool(d.get("lean")) + [f"height of {k}" for k in self.free]
        self.fixed = {}
        if self.kind == "slice" and d["arc"] is not None:
            self.fixed["arc"] = np.radians(d["arc"])
        for k, value in self.known.items():
            if k != "middle":
                if k not in self.names or k == "taper" or k == "radius" and "taper" in self.names:
                    sys.exit(f"known {k}: a {self.kind} has {', '.join(n for n in self.names if n != 'taper')}" + (". The radius changes with the height: give a rim with its height" if "taper" in self.names else ""))
                self.fixed[k] = np.radians(value) if k == "turn" or k.startswith("lean") else value
        if "middle" in self.known:
            m = np.array([*self.known["middle"], 0][:3], float)
            m = m[self.turn] if self.point else m
            self.fixed.update(zip(("x", "y", "z") if self.point else ("x", "y"), m))
        self.vary = [k for k in self.names if k not in self.fixed]
        self.level = 0.0      # height at which x, y and radius of a cone or leaning axis are given

    def rays(self, v, px):
        p = np.array(px, float).reshape(-1, 2)
        d = np.c_[(p[:, 0] - v["c"][0]) / v["f"], -(p[:, 1] - v["c"][1]) / v["f"], -np.ones(len(p))] @ v["R"].T
        return d / np.linalg.norm(d, axis=1)[:, None]

    def full(self, x):
        return {**self.fixed, **dict(zip(self.vary, x))}

    def section(self, q, z=None):
        """Corners of the section round its middle, at height z."""
        s = 1 if z is None or not q.get("taper") else (q["radius"] + q["taper"] * (z - self.level)) / q["radius"]
        if self.kind == "box":
            p = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)]) * (q["width"] / 2, q["depth"] / 2)
        elif self.kind == "slice":
            t = np.linspace(-.5, .5, 61) * np.clip(q["arc"], .1, 2 * np.pi)
            p = q["radius"] * np.c_[np.cos(t), np.sin(t)]
            if q["arc"] < np.pi:
                p = np.vstack([p, [0, 0]])
        else:
            t = (np.arange(self.sides) + .5) * 2 * np.pi / self.sides
            p = q["radius"] / np.cos(np.pi / self.sides) * np.c_[np.cos(t), np.sin(t)]
        c, n = np.cos(q["turn"]), np.sin(q["turn"])
        return s * p @ np.array([[c, n], [-n, c]])

    def upright(self, q, v, px, inner=False):
        """Pixels from each point to the outline that the corners draw on this photo, positive outside; inner: to the nearest corner."""
        p, rise = np.array(px, float).reshape(-1, 2), max(q.get("radius", q.get("width", 1)), .01)
        zs = (self.level, self.level + rise)
        mid = axis(self, q, zs)
        sec = self.section(q)
        heart = mid + [*((sec.min(0) + sec.max(0)) / 2), 0]      # of half a cylinder the axis may lie on its outline
        low, high = (np.c_[mid[i, :2] + self.section(q, z), np.full(len(self.section(q, z)), z)] for i, z in enumerate(zs))
        A, B, C = place(v, low), place(v, high), place(v, heart)
        n = lambda a, b: np.stack([-(b - a)[..., 1], (b - a)[..., 0]], -1) / np.maximum(np.linalg.norm(b - a, axis=-1), 1e-9)[..., None]
        d = ((p[:, None] - A) * n(A, B)).sum(-1)      # to every corner line
        if inner:
            return d[np.arange(len(p)), np.abs(d).argmin(1)]
        right = np.sign(((p - C[0]) * n(C[0], C[1])).sum(-1))
        flip = np.where((n(A, B) @ n(C[0], C[1])) < 0, -1, 1)
        return (d * flip * right[:, None]).min(1)

    def edge(self, q, v, px):
        """Metres between the ray and the outline of the shape, positive outside; the distance to it; the height there."""
        r, eye = self.rays(v, px), v["eye"]
        if self.kind == "ring":
            return self.torus(q, r, eye)
        if self.point:      # a dome is a ball in a room that is stretched
            k = np.array([1, 1, q["radius"] / max(q["height"], 1e-6) if self.kind == "dome" else 1])
            to = (np.array([q["x"], q["y"], q["z"]]) - eye) * k
            w = r * k
            t = (w @ to) / (w ** 2).sum(1)
            if self.kind == "dome":
                return np.linalg.norm(w * t[:, None] - to, axis=1) - q["radius"], t, eye[2] + r[:, 2] * t
            return np.linalg.norm(eye + r * t[:, None] - (eye + to), axis=1) - q["radius"], t, (eye + r * t[:, None])[:, 2]
        lean, taper = np.array([q.get("lean_x", 0), q.get("lean_y", 0)]), q.get("taper", 0)
        a = eye[:2] - [q["x"], q["y"]] - lean * (eye[2] - self.level)      # beside the axis, at the eye
        b = r[:, :2] - lean * r[:, 2:]      # and how that changes along the ray
        B = np.maximum(np.linalg.norm(b, axis=1), 1e-9)
        t = -(b @ a) / B ** 2 if b.ndim == 2 else 0
        if self.kind in FLAT:
            return self.upright(q, v, px) * t / v["f"], t, eye[2] + r[:, 2] * t
        h = np.linalg.norm(a + b * t[:, None], axis=1)      # nearest to the axis
        k = np.clip(taper * r[:, 2] / B, -.999, .999)
        t2 = t + h * k / np.sqrt(1 - k ** 2) / B      # nearest to the skin
        radius = q["radius"] + taper * (eye[2] + r[:, 2] * t - self.level)
        return h * np.sqrt(1 - k ** 2) - radius, t2, eye[2] + r[:, 2] * t2

    def torus(self, q, r, eye):
        """Where the ray comes nearest to the heart line of the ring: before or behind, whichever is the outline."""
        c, R, k = np.array([q["x"], q["y"], q["z"]]), q["radius"], q["thickness"] / 2
        lean = np.array([q.get("lean_x", 0), q.get("lean_y", 0), 1])
        up = lean / np.linalg.norm(lean)
        mid, reach = r @ (c - eye), 1.6 * (abs(R) + abs(k))

        def far(t):
            p = eye + r[:, None] * t[..., None] - c
            h = p @ up
            return np.hypot(np.linalg.norm(p - h[..., None] * up, axis=-1) - R, h)
        t = mid[:, None] + np.linspace(-1, 1, 161) * reach
        f = far(t)
        low = np.pad((f[:, 1:-1] <= f[:, :-2]) & (f[:, 1:-1] <= f[:, 2:]), ((0, 0), (1, 1)))
        low[~low.any(1), f.argmin(1)[~low.any(1)]] = True
        i = np.where(low, np.abs(f - k), np.inf).argmin(1)
        t0, step, n = t[np.arange(len(r)), i], t[:, 1] - t[:, 0], np.arange(len(r))
        for _ in range(3):      # the bottom of the parabola through three places
            a, b, c3 = (far((t0 + s * step)[:, None])[:, 0] for s in (-1, 0, 1))
            bow = np.maximum(a - 2 * b + c3, 1e-12)
            t0 = t0 + step * np.clip((a - c3) / 2 / bow, -1, 1)
            step = step / 8
        return far(t0[:, None])[:, 0] - k, t0, eye[2] + r[:, 2] * t0

    def rim(self, q, v, name, px):
        r, eye = self.rays(v, px), v["eye"]
        z = self.rims[name] if self.rims[name] is not None else q[f"height of {name}"]
        dz = np.where(np.abs(r[:, 2]) < 1e-6, 1e-6, r[:, 2])
        t = (z - eye[2]) / dz
        p = eye[:2] + r[:, :2] * t[:, None]
        mid = [q["x"] + q.get("lean_x", 0) * (z - self.level), q["y"] + q.get("lean_y", 0) * (z - self.level)]
        if self.kind in FLAT:      # distance to the nearest side, or how far within
            s = self.section(q, z)
            w = np.roll(s, -1, 0) - s
            n = np.c_[w[:, 1], -w[:, 0]] / np.maximum(np.linalg.norm(w, axis=1), 1e-9)[:, None]
            out = (((p - mid)[:, None] - s) * n).sum(-1).max(1)
        else:
            out = np.linalg.norm(p - mid, axis=1) - q["radius"] - q.get("taper", 0) * (z - self.level)
        steep = np.maximum(np.abs(r[:, 2]), .02)      # a flat look at a rim says little about the place on it
        return np.where(t > 0, out * steep, 1e3), np.abs(t)

    def parts(self, x):
        """(what, camera, pixels off) for each group of points."""
        q, out = self.full(x), []
        for v in self.views:
            if v.get("edges"):
                g, t, _ = self.edge(q, v, v["edges"])
                out.append(("edges", v, np.where(t > .01, g / np.maximum(t, .01) * v["f"], 1e3)))
            if v.get("corners"):
                out.append(("corners", v, np.clip(self.upright(q, v, v["corners"], True), -1e4, 1e4)))
            for k, px in v.get("rims", {}).items():
                g, t = self.rim(q, v, k, px)
                out.append((f"rim {k}", v, g / np.maximum(t, .01) * v["f"]))
            if v.get("apex"):
                taper = q["taper"] if abs(q["taper"]) > 1e-6 else 1e-6
                z = self.level - q["radius"] / taper
                P = axis(self, q, [z])
                out.append(("apex", v, np.clip(place(v, P)[0] - v["apex"], -1e4, 1e4)))
        return out

    def misses(self, x):
        """All points, in pixels."""
        return np.concatenate([p for _, _, p in self.parts(x)])

    def sound(self, x):
        """Sizes above zero, in front of every camera, no dome like a needle or a sheet."""
        q = self.full(x)
        if min(q.get(k, 1) for k in SIZES) <= 0 or self.kind == "dome" and not .15 < q["height"] / q["radius"] < 7:
            return False
        P = np.array([[q["x"], q["y"], q["z"]]]) if self.point else axis(self, q, [self.level])
        return all((-((P - v["eye"]) @ v["R"])[0, 2]) > .01 for v in self.views)

    def solve(self, start=None):
        from scipy.optimize import least_squares
        self.found = []
        v = max(self.views, key=lambda v: len(v.get("edges", [])))
        r = self.rays(v, v["edges"])
        way, best = r.mean(0) / np.linalg.norm(r.mean(0)), None
        wide = np.linalg.norm(r - way, axis=1).mean()
        eyes = np.array([w["eye"] for w in self.views])
        reach = max(np.linalg.norm(np.ptp(eyes, 0)), 1e-3)
        turns = {"box": (0, .4, .8, 1.2), "slice": tuple(np.arange(12) * np.pi / 6)}.get(self.kind, tuple(np.arange(3) * 2 * np.pi / 3 / self.sides) if self.sides else (0,))
        turns = (0,) if "turn" in self.fixed else turns
        tries = [(m * s, u) for s in ({1.0, reach} if len(self.views) > 1 else {1.0}) for m in np.geomspace(.2, 300, 14 if len(turns) == 1 else 9) for u in turns]
        if len(self.views) > 1 and start is None:      # where the views cross
            ways = np.array([(lambda k: k / np.linalg.norm(k))(self.rays(w, w["edges"]).mean(0)) for w in self.views if w.get("edges")])
            N = [np.eye(3) - np.outer(k, k) for k in ways]
            cross = np.linalg.lstsq(sum(N), sum(n @ w["eye"] for n, w in zip(N, [w for w in self.views if w.get("edges")])), rcond=None)[0]
            tries = [(float((cross - v["eye"]) @ way) * m, u) for m in (1, .9, 1.1) for u in turns] + tries * (len(turns) == 1)
        for far, turn in ([(None, 0)] if start is not None else [t for t in tries if t[0] > 0]):
            if start is None:
                p = v["eye"] + way * far
                self.level = 0.0
                heights = v["eye"][2] + r[:, 2] * far
                self.level = float(heights.mean())
                x0 = {"x": p[0], "y": p[1], "z": p[2], "radius": wide * far * (.8 if self.kind == "ring" else 1), "width": 1.6 * wide * far, "depth": 1.6 * wide * far, "height": wide * far, "thickness": .4 * wide * far, "turn": turn, "arc": np.pi, "taper": -.1, "lean_x": 0, "lean_y": 0, **{f"height of {k}": self.level for k in self.free}}
                if self.kind == "slice":      # its axis does not lie in the middle of what is seen
                    x0["radius"] *= 1.2
                    x0["x"] -= .4 * x0["radius"] * np.cos(turn)
                    x0["y"] -= .4 * x0["radius"] * np.sin(turn)
                x = np.array([x0[k] for k in self.vary])
            else:
                x = start
            try:
                s = least_squares(self.misses, x, loss="soft_l1", f_scale=3, x_scale=np.maximum(np.abs(x), .01), max_nfev=300)
            except ValueError:
                continue
            if self.sound(s.x):
                self.found.append((s.x, s.cost, self.level))
                if best is None or s.cost < best[0].cost:
                    best = s, self.level
        if best is None:
            sys.exit("refused: no shape fits these points")
        good = lambda s: np.median(np.abs(self.misses(s.x))) < 2 and s.cost < 9 * len(s.fun)      # pixels
        few = len(self.views) < 3      # then two different shapes may fit equally well: look for both
        if start is None and self.kind in FLAT and (few or not good(best[0])):      # shapes with corners have false bottoms: try more places
            luck, x1 = np.random.default_rng(1), best[0].x
            self.level = best[1]
            big = max(self.full(x1).get(k, 0) for k in SIZES)
            for _ in range(40 if few else 60):
                x = np.array([luck.uniform(0, 2 * np.pi) if k == "turn" else w * luck.uniform(.6, 1.5) if k in SIZES else w + big * luck.uniform(-1, 1) if k in "xy" else w for k, w in zip(self.vary, x1)])
                s = least_squares(self.misses, x, loss="soft_l1", f_scale=3, x_scale=np.maximum(np.abs(x), .01), max_nfev=200)
                if self.sound(s.x):
                    self.found.append((s.x, s.cost, self.level))
                    if s.cost < best[0].cost:
                        best = s, self.level
                if good(best[0]) and not few:
                    break
        self.level = best[1]
        return best[0].x


SIZES = ("radius", "width", "depth", "height", "thickness")


def place(v, P):
    """Pixels, also of what lies just out of sight."""
    c = (P - v["eye"]) @ v["R"]
    z = np.minimum(c[:, 2], -.01)
    return np.c_[-c[:, 0] / z * v["f"] + v["c"][0], c[:, 1] / z * v["f"] + v["c"][1]]


def pixel(v, P):
    c = (np.atleast_2d(P) - v["eye"]) @ v["R"]
    c = c[c[:, 2] < -.01]
    return np.c_[-c[:, 0] / c[:, 2] * v["f"] + v["c"][0], c[:, 1] / c[:, 2] * v["f"] + v["c"][1]]


def snap(s, x, reach, folder):
    """Edge points to the sharpest edge near them, across the outline."""
    import cv2
    moved = 0
    q = s.full(x)
    for v in s.views:
        im = cv2.imread(os.path.join(folder, v.get("photo", "")), 0)
        if im is None:
            sys.exit(f"--snap needs the photo of {v['camera']}")
        im = cv2.GaussianBlur(im, (0, 0), 1).astype(np.float32)
        p = np.array(v.get("edges", []), float).reshape(-1, 2)
        if not len(p):
            continue
        g0 = s.edge(q, v, p)[0]
        n = np.c_[s.edge(q, v, p + [1, 0])[0] - g0, s.edge(q, v, p + [0, 1])[0] - g0]
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        steps = np.arange(-reach - 1, reach + 1.01, .5)
        at = (p[:, None] + n[:, None] * steps[None, :, None]).astype(np.float32)
        line = cv2.remap(im, at[..., 0], at[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        sharp = np.abs(line[:, 4:] - line[:, :-4])[:, :]      # over two pixels
        k = sharp.argmax(1)
        ok = sharp.max(1) > 12      # why: grey levels; less is noise in a sky
        new = p + n * (steps[2:-2][k] * ok)[:, None]
        moved += int((np.linalg.norm(new - p, axis=1) > .4).sum())
        v["edges"] = new.tolist()
    return moved


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("shape"); ap.add_argument("--out"); ap.add_argument("--px", type=float, default=2); ap.add_argument("--tol", type=float)
    ap.add_argument("--snap", type=float); ap.add_argument("--draw", metavar="PREFIX")
    a = ap.parse_args()
    folder = os.path.dirname(os.path.abspath(a.shape))
    s = Shape(json.loads(text(a.shape)), folder)
    if not s.vary:
        sys.exit("known: everything is given, so there is nothing to fit")
    x = s.solve()
    twins(s, x, a.px)
    if a.snap:
        n = snap(s, x, a.snap, folder)
        print(f"NOTE  {n} edge points moved to a sharper edge within {a.snap:g} px. Look at the drawing: ivy, a drainpipe or a shadow has edges too")
        x = s.solve(x)
    q = s.full(x)
    # margin: what --px of clicking does to each number
    J = np.array([(s.misses(x + e) - s.misses(x - e)) / 2e-4 for e in np.eye(len(x)) * 1e-4]).T
    scale = np.maximum(np.linalg.norm(J, axis=0), 1e-12)
    sv = np.linalg.svd(J / scale, compute_uv=False)
    cov = np.linalg.pinv(J.T @ J) * a.px ** 2
    rms = np.sqrt((s.misses(x) ** 2).mean())
    m = dict(zip(s.vary, np.sqrt(np.maximum(np.diag(cov), 0)) * max(1, rms / a.px)))      # a poor fit is less certain than the clicks
    if s.kind != "ring" and sum(len({bool(k) for k in side(s, q, v)}) == 2 for v in s.views if v.get("edges")) < min(2, len(s.views)):
        sys.exit("refused: give points on the left AND the right outline, on at least two photos; from one side alone another shape further off fits as well")
    if sv[-1] < 1e-5 or len(s.misses(x)) < len(x) or any(m.get(k, 0) > .25 * q[k] for k in SIZES if k in q):
        sys.exit("refused: these photos do not fix the shape. " + ("One photo cannot tell near and small from far and large: add a photo from another side, a known radius or middle, or a rim of known height"
                 if len(s.views) == 1 else "Take photos from further apart, or add a rim of known height" + (", or points on a corner inside the outline" if s.kind in ("box", "prism", "pyramid") else "")))
    names = {"x": "xyz"[s.turn[0]], "y": "xyz"[s.turn[1]], "z": "xyz"[s.turn[2]]}
    long_ = names["z"]
    if "turn" in q:
        whole = {"box": np.pi, "slice": 2 * np.pi}.get(s.kind) or 2 * np.pi / s.sides
        q["turn"] = (q["turn"] + 1e-9) % whole
    for k in s.names:
        if k == "turn":
            print(f"      turn: {np.degrees(q[k]):.2f}" + (f" +/- {np.degrees(m[k]):.2f}" if k in m else "") + {"box": f" degrees from {names['x']} to its width", "slice": f" degrees from {names['x']} to where it bulges"}.get(s.kind, f" degrees from {names['x']} to the first flat side"))
        elif k == "arc":
            print(f"      arc: {np.degrees(q[k]):.1f} degrees" + (f" +/- {np.degrees(m[k]):.1f}" if k in m else ", as given"))
        elif k == "taper" or k.startswith("lean"):
            m.setdefault(k, 0)
            deg = np.degrees(np.arctan(q[k]))
            what = "slope of the side" if k == "taper" else f"lean towards {names[k[-1]]}"
            print(f"      {what}: {deg:.2f} +/- {np.degrees(m[k]):.2f} degrees" + (", no more than the margin: leave it out" if k != "taper" and abs(q[k]) < 2 * m[k] else ""))
        else:
            at = f" at {long_} {s.level:.2f}" if not s.point and k in ("x", "y", "radius") and ("taper" in q or s.d.get("lean")) else ""
            print(f"      {names.get(k, k)}{at}: {q[k]:.3f}" + (f" +/- {m[k]:.3f} m" if k in m else " m, as given"))
    if "taper" in q:
        for k, z in s.rims.items():
            z = q[f"height of {k}"] if z is None else z
            print(f"      radius at {k}: {q['radius'] + q['taper'] * (z - s.level):.3f} m")
        print(f"      apex at {long_} {s.level - q['radius'] / q['taper']:.3f} m" if abs(q["taper"]) > 1e-4 else "      no taper: it is a " + ("cylinder" if s.kind == "cone" else "prism"))
    if s.kind == "ring":
        for v in s.views:
            for e in v.get("ends", []):
                r = s.rays(v, [e])[0]
                t = np.linspace(0, 2 * np.pi, 7201)
                P = np.c_[q["x"] + q["radius"] * np.cos(t), q["y"] + q["radius"] * np.sin(t), 0 * t + q["z"]] - v["eye"]      # leaning: near enough
                k = np.linalg.norm(P - (P @ r)[:, None] * r, axis=1).argmin()
                print(f"      {v['camera']}: an end at {np.degrees(t[k]):.1f} degrees from {names['x']}")
    if s.kind == "cylinder" and len(s.views) < 4:
        print("NOTE  an octagon passes for a cylinder on so few photos. Look whether it has sides")
    if s.kind in ("box", "prism", "pyramid") and not any(v.get("corners") for v in s.views):
        print("NOTE  from the outline alone a box and an octagon can look the same. Give points on a corner inside the outline (corners), and count the sides")
    tol, found = a.tol or OUT_OF * q.get("radius", min(q.get("width", 9e9), q.get("depth", 9e9)) / 2), []
    for v in s.views:
        if v.get("edges"):
            g, t, z = s.edge(q, v, v["edges"])
            for p, d, far, h, right in zip(v["edges"], g, t, z, side(s, q, v)):
                found.append((float(d), 3 * a.px * far / v["f"], f"{v['camera']}, {'right' if right else 'left'} outline at {long_} {h:.2f}"))
    worst = sorted(found, key=lambda f: -abs(f[0]))
    real = [f for f in worst if abs(f[0]) > f[1]]
    for d, _, where in real[:8]:
        print(f"      {where}: the real thing lies {abs(d):.3f} m {'outside' if d > 0 else 'inside'} the ideal shape")
    if not real:
        print("      no departure from the ideal shape beyond the margin of clicking")
    big = max(q.get(k, 0) for k in SIZES)
    print(f"NOTE  the margins count clicking and how well it fits, not the cameras. A scale that is 1% off, in the sizes behind the cameras, comes on top: {big / 100:.3f} m here")
    if s.kind in FLAT and len(s.views) < 3:
        print("NOTE  three or more photos are better for a shape with corners or an arc")
    if len(s.views) == 1:
        print("NOTE  one photo: it says nothing about the sides you do not see")
    lost = [f for f in worst if abs(f[0]) > max(tol, f[1])]
    far = {v["camera"]: float(np.median(s.edge(q, v, v["edges"])[1])) if v.get("edges") else 0 for v in s.views}
    for what, v, p in s.parts(x):
        off = np.abs(p) * (far[v["camera"]] or max(far.values())) / v["f"]
        if what != "edges" and (np.abs(p) > 3 * a.px).any() and off.max() > tol:
            lost.append((off.max(), 0, what))
            print(f"FAIL  {v['camera']}, {what}: point {int(np.abs(p).argmax()) + 1} lies {np.abs(p).max():.0f} px = {off.max():.2f} m off. Wrong height, wrong click, or it belongs to something else")
    bad = bool(lost)
    print(f"{'FAIL' if bad else 'ok  '}  {len(found)} edge points on {len(s.views)} photos lie within {abs(worst[0][0]):.3f} m of the {s.kind if s.kind != 'slice' else 'piece of a cylinder'}; allowed {tol:.3f}"
          + (". Another shape (cone, sides, lean, several floors each with its own radius), a wrong click or a wrong camera" if bad else ". Use the shape as base; build a departure only where the photo shows it"))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"shape": s.kind, "axis": s.d.get("axis", "z"), "at_height": s.level, "values": {names.get(k, k): float(np.degrees(q[k]) if k in ("turn", "arc") else q[k]) for k in s.names}, "margin": {names.get(k, k): float(np.degrees(w) if k in ("turn", "arc") else w) for k, w in m.items()},
                       "departures": [{"where": w, "metres": d} for d, _, w in real], "ok": not bad}, f, indent=1)
    if a.draw:
        draw(s, q, a.draw, folder)
    return int(bad)


def twins(s, x, px):
    """Stop when another shape fits about as well: the photos cannot tell which is real."""
    q = s.full(x)
    big, own = max(q.get(k, 0) for k in SIZES), min(c for _, c, _ in s.found)
    if s.kind == "slice" and s.d["arc"] is None:
        whole = Shape({**{k: v for k, v in s.d.items() if k != "arc"}}, s.folder)
        for a, b in zip(whole.views, s.views):
            a["edges"] = b.get("edges", [])
        w = whole.solve()
        if (whole.misses(w) ** 2).sum() / 2 < 1.5 * own + 4 * px ** 2:
            sys.exit(f"refused: a whole cylinder of radius {whole.full(w)['radius']:.3f} fits as well, so nothing shows that this is only a part. Leave arc out, or give the degrees you see")
    for y, cost, level in s.found:
        p = s.full(y)
        up = (level - s.level) if s.d.get("lean") else 0
        apart = max(abs(p["x"] + up * p.get("lean_x", 0) - q["x"]), abs(p["y"] + up * p.get("lean_y", 0) - q["y"]), abs(p.get("z", 0) - q.get("z", 0)))
        if s.kind in FLAT and cost < 1.5 * own + 4 * px ** 2 and apart > .08 * big:
            words = lambda w: ", ".join(f"{k} {w[k]:.2f}" for k in ("x", "y", *SIZES) if k in w)
            sys.exit(f"refused: two different shapes fit these photos equally well: {words(q)}; or {words(p)}. Add a third photo from another side, or something known: radius, width, middle")


def side(s, q, v):
    """For each edge point: right of the axis on the photo?"""
    p = np.array(v.get("edges", []), float).reshape(-1, 2)
    if not len(p):
        return []
    _, _, z = s.edge(q, v, p)
    if s.point:
        return (p[:, 0] > pixel(v, np.array([q["x"], q["y"], q["z"]]))[0, 0]).tolist()
    a = pixel(v, axis(s, q, [z.min() - 1e-3, z.max() + 1e-3]))
    if len(a) < 2:
        return (p[:, 0] > v["c"][0]).tolist()
    a = a[np.argsort(-a[:, 1])] if abs(np.ptp(a[:, 1])) > abs(np.ptp(a[:, 0])) else a      # from low to high
    w = a[1] - a[0]
    return ((p[:, 1] - a[0, 1]) * w[0] - (p[:, 0] - a[0, 0]) * w[1] > 0).tolist()


def axis(s, q, zs):
    zs = np.array(zs, float)
    return np.c_[q["x"] + q.get("lean_x", 0) * (zs - s.level), q["y"] + q.get("lean_y", 0) * (zs - s.level), zs]


def draw(s, q, prefix, folder):
    import cv2
    t = np.linspace(0, 2 * np.pi, 73)
    for i, v in enumerate(s.views):
        im = cv2.imread(os.path.join(folder, v.get("photo", "")))
        if im is None:
            print(f"NOTE  no photo to draw on for {v['camera']}")
            continue
        w = max(1, round(max(im.shape) / 900))
        if s.kind == "ring":
            up = np.array([q.get("lean_x", 0), q.get("lean_y", 0), 1.0])
            up /= np.linalg.norm(up)
            e1 = np.cross(up, [0, 1, 0])
            e1 /= np.linalg.norm(e1)
            e2, c = np.cross(up, e1), np.array([q["x"], q["y"], q["z"]])
            heart = lambda r, h: c + r * (np.cos(t)[:, None] * e1 + np.sin(t)[:, None] * e2) + h * up
            k = q["thickness"] / 2
            rings = [heart(q["radius"] + k * np.cos(w), k * np.sin(w)) for w in np.arange(12) * np.pi / 6]
            P = np.empty((0, 3))
        elif s.point:
            up = q["height"] if s.kind == "dome" else q["radius"]
            u = np.linspace(-1, 1, 40)
            P = np.concatenate([np.c_[q["x"] + q["radius"] * np.sqrt(1 - k * k) * np.cos(t), q["y"] + q["radius"] * np.sqrt(1 - k * k) * np.sin(t), 0 * t + q["z"] + up * k] for k in u])
            rings = []
        else:
            _, _, z = s.edge(q, v, v["edges"]) if v.get("edges") else (0, 0, np.array([s.level]))
            zs = [z.min(), z.max(), *(q[f"height of {k}"] if h is None else h for k, h in s.rims.items())]
            if v.get("apex"):
                zs.append(s.level - q["radius"] / q["taper"])
            rings = []
            for k in (min(zs), max(zs)):
                if s.kind in FLAT:
                    c = s.section(q, k)
                    rings.append(axis(s, q, [k]) + np.c_[c, 0 * c[:, 0]][[*range(len(c)), 0]])
                    continue
                r = max(q["radius"] + q.get("taper", 0) * (k - s.level), 0)
                rings.append(axis(s, q, [k]) + np.c_[r * np.cos(t), r * np.sin(t), 0 * t])
            P = np.concatenate(rings)
        flat = pixel(v, P)
        if len(flat) > 2:
            cv2.polylines(im, [cv2.convexHull(np.round(flat).astype(np.int32))], True, (0, 0, 255), 2 * w, cv2.LINE_AA)
        for r in rings:
            cv2.polylines(im, [np.round(pixel(v, r)).astype(np.int32)], False, (0, 200, 255), w, cv2.LINE_AA)
        for p in [*v.get("edges", []), *v.get("corners", []), *(p for r in v.get("rims", {}).values() for p in r)]:
            cv2.circle(im, (int(round(p[0])), int(round(p[1]))), 4 * w, (0, 255, 0), w, cv2.LINE_AA)
        cv2.imwrite(f"{prefix}_{i + 1}.png", im)
    print(f"      drawn: {prefix}_1.png ... red is the shape, green what you clicked")


if __name__ == "__main__":
    told(main)
