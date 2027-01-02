#!/usr/bin/env python3
"""How far does it stick out? From two photos of the same thing, the camera moved aside in between: what lies in one flat plane is laid
on itself, and what still shifts lies above or below it. For knobs, covers, frames, reveals, carving; and whether something is painted or real.

usage: relief.py relief.json relief_out [--map]        (needs numpy, opencv, scipy)
{"photos": ["a.jpg", "b.jpg", "c.jpg"],                the same specimen in the same setting; c is the check, from yet another place
 "plane": [[x,y], [x,y], [x,y], ...],                  on photo a: a polygon around the flat part everything is measured from; relief inside it is allowed
 "known": {"from": [x,y], "to": [x,y], "mm": 71.5},    on photo a: two places IN that plane and the distance between them, from the book: "row": "m3"
 "areas": {"knob_top": [[x,y], [x,y], [x,y]]},         on photo a: a polygon on each part, inside its edges, on one flat or gently round face
 "points": {"screw": {"a.jpg": [x,y], "b.jpg": [x,y], "c.jpg": [x,y]}},     without grain or marks to follow: the same place clicked on each photo
 "thing": [[x,y], ...],                                 on photo a: a polygon around the thing itself, when it was turned or shoved between the photos
 "marks": {"screw1": {"a.jpg": [x,y], "b.jpg": [x,y], "c.jpg": [x,y]}},     when gloss or plain colour leaves too little to follow: 8 or more
                                                       places clicked on each photo, most in the plane, some above or below it: add "off": true to those. Only these then
                                                       tell where the camera stood
 "range_mm": [-40, 60],                                where to look, + is toward the camera. Default: a third of the plane's size either way
 "focal_px": [3000, 3000, 3000], "principal": [[x,y], ...]}     only when the photo has no EXIF (focal length in pixels), or was cropped
Writes relief_out.csv (id,height_mm,margin_mm,...), relief_out.json for the book (status estimated; method  relief: relief_out.json knob_top;
searched: ...; tol at least the margin), relief_out_aligned.png: grey lies in the plane, red and blue rims stick out or lie deeper.
--map: relief_out_map.png, height as colour. To look at and to hold the model against; no mesh is made of it.

Taking the photos: move the camera aside by a tenth to a third of its distance, aim at the same place, same zoom, same light, thing untouched.
Turning on the spot and zooming give no depth, and are refused. Lacquer, chrome and glass mislead: a reflection moves along with you.
Two photos of two specimens, or of one that was set otherwise in between, are refused as far as it shows. Two photos check nothing: take three.
"""
import argparse, csv, json, math, os, sys

import numpy as np

from common import is_render, num, text, told

LEAST, WEAK = 2.0, 5.0      # why: degrees between the two views; below 2 half a pixel is worth more than the relief itself
TURNED = 4.0                # why: degrees; a plane found from a hundred places gives below 2 when nothing moved
LONG = 2400                 # why: px; larger photos give no more places to match, only more time


def focal(path, shape):
    """Focal length in pixels from EXIF; None without."""
    try:
        from PIL import Image
        e = Image.open(path).getexif()
        f35 = e.get_ifd(0x8769).get(0xA405)
        return float(f35) * math.hypot(*shape[:2]) / 43.27 if f35 else None      # why: 43.27 mm is the diagonal of 36 x 24 mm film
    except Exception:
        return None


def features(grey, mask=None):
    import cv2
    k = min(1.0, LONG / max(grey.shape))
    g = cv2.resize(grey, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else grey
    p, d = cv2.SIFT_create(12000, contrastThreshold=.02).detectAndCompute(g, None)
    return (np.array([q.pt for q in p], float) + .5) / k - .5 if p else np.zeros((0, 2)), d


def matches(fa, fb):
    """The same places on both photos, each the best of the other."""
    import cv2
    if fa[1] is None or fb[1] is None or len(fa[0]) < 8 or len(fb[0]) < 8:
        return np.zeros((0, 2)), np.zeros((0, 2))
    m = cv2.BFMatcher(cv2.NORM_L2)
    go = {q[0].queryIdx: q[0].trainIdx for q in m.knnMatch(fa[1], fb[1], 2) if len(q) == 2 and q[0].distance < .78 * q[1].distance}
    back = {q[0].queryIdx: q[0].trainIdx for q in m.knnMatch(fb[1], fa[1], 1) if q}
    ij = [(i, j) for i, j in go.items() if back.get(j) == i]
    return fa[0][[i for i, _ in ij]], fb[0][[j for _, j in ij]]


def apply(H, p):
    q = np.c_[p, np.ones(len(p))] @ H.T
    return q[:, :2] / q[:, 2:]


def inside(poly, p):
    import cv2
    c = np.float32(poly).reshape(-1, 1, 2)
    return np.array([cv2.pointPolygonTest(c, (float(x), float(y)), False) >= 0 for x, y in p], bool)


def area(poly):
    x, y = np.array(poly, float).T
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


class Pair:
    """Photo a with one other photo: the plane laid on itself, and where the second camera stood. Unit of length: distance from camera a to the plane."""

    def __init__(self, a, b, Ka, Kb, plane, name, fa, fb, thing=None, marks=((), ()), off=()):
        import cv2
        self.a, self.b, self.Ka, self.Kb, self.plane, self.name = a, b, Ka, Kb, np.array(plane, float), name
        p, q = matches(fa, fb)
        if thing and len(p):
            own = inside(thing, p)
            p, q = p[own], q[own]
        self.found = p, q
        clicked = len(marks[0])
        if clicked:
            p, q = marks
        near = inside(plane, p) if len(p) else np.zeros(0, bool)
        if clicked:
            near &= ~np.array(off, bool)
        if near.sum() < (8 if clicked >= 8 else 16):
            sys.exit(f"refused: {name}: only {near.sum()} places of the plane were found on both photos. Not the same thing, too different in light or angle, or nothing on it to follow")
        grain = max(1.0, max(a.shape) / LONG)
        H, ok = cv2.findHomography(p[near].astype(np.float64), q[near].astype(np.float64), cv2.USAC_MAGSAC, 1.6 * grain, maxIters=20000, confidence=.9999)
        ok = ok.ravel().astype(bool) if H is not None else np.zeros(near.sum(), bool)
        if ok.sum() < (7 if clicked >= 8 else 12) or ok.sum() < .15 * near.sum():
            sys.exit(f"refused: {name}: {ok.sum()} of {near.sum()} places in the polygon lie in one plane. Is that part really flat, and is it the same thing on both photos?")
        flat = p[near][ok]
        spread = cv2.contourArea(cv2.convexHull(np.float32(flat))) / area(plane)
        if spread < .25:
            sys.exit(f"refused: {name}: the places found cover only {spread:.0%} of the plane. Draw the polygon where there is something to follow, or stick marks on it")
        self.rms = float(np.sqrt(np.mean(np.sum((apply(H, flat) - q[near][ok]) ** 2, 1))))
        self.count, self.H, self.flat = int(ok.sum()), H, (flat, q[near][ok])
        self.off = [(x, y) for x, y in zip(p, q) if np.hypot(*(apply(H, x[None])[0] - y)) > 3 * grain]      # what does not lie in the plane tells how the camera moved
        self.grain = grain
        if not thing:
            self.rest(p[~near], q[~near])
        self.solve(Ka, Kb)

    def rest(self, p, q):
        """Did the thing stay where it was on its floor or wall? Two flat parts of one still scene shift alike but for one direction; a turn shows as an angle, whatever the lens."""
        import cv2
        if len(p) < 40:
            return
        G, m = cv2.findHomography(p.astype(np.float64), q.astype(np.float64), cv2.USAC_MAGSAC, 1.6 * self.grain, maxIters=20000, confidence=.9999)
        if G is None or m.sum() < max(40, .5 * len(p)):
            return
        turn = max(abs(np.degrees(np.angle(np.linalg.eigvals(np.linalg.inv(G) @ self.H)))) % 180)
        if min(turn, 180 - turn) > TURNED:
            sys.exit(f"refused: {self.name}: the thing was turned by about {min(turn, 180 - turn):.0f} degrees on its background between these photos. Give thing: a polygon around it, so that only its own places are used")

    def solve(self, Ka, Kb):
        import cv2
        Hn = np.linalg.inv(Kb) @ self.H @ Ka
        _, Rs, ts, ns = cv2.decomposeHomographyMat(Hn, np.eye(3))
        rays = np.c_[self.plane, np.ones(len(self.plane))] @ np.linalg.inv(Ka).T
        found = []
        for R, t, n in zip(Rs, ts, ns):
            n, t = n.ravel(), t.ravel()
            if (rays @ n > 1e-6).all():
                X = rays / (rays @ n)[:, None]
                if ((X @ R.T + t)[:, 2] > 0).all():
                    found.append((R, t, n))
        if len(self.off) >= 12:      # all places together, for a plane alone says little about how the camera turned
            x, y = (np.vstack([np.array(v), u]) for v, u in zip(zip(*self.off), self.flat))
            un = lambda p, K: (np.c_[p, np.ones(len(p))] @ np.linalg.inv(K).T)[:, :2]
            E, m = cv2.findEssentialMat(un(x, Ka), un(y, Kb), np.eye(3), method=cv2.RANSAC, prob=.9999, threshold=1.2 * self.grain / Ka[0, 0])
            for e in np.split(E, len(E) // 3) if E is not None else ():
                _, R, t, _ = cv2.recoverPose(e, un(x, Ka), un(y, Kb), np.eye(3), mask=m.copy())
                # the plane that goes with it: R + t n' = Hn, up to a factor
                k = np.median(np.linalg.svd(Hn, compute_uv=False))
                Hs = Hn / k * np.sign(np.linalg.det(Hn))
                t = t.ravel()
                n = (Hs - R).T @ t / (t @ t)
                if (rays @ n > 1e-6).all() or (rays @ -n > 1e-6).all():
                    n = n if (rays @ n > 0).all() else -n
                    s = np.linalg.norm(n)
                    found.append((R, t * s, n / s))
            found = [w for w in (self.refine(w) for w in found) if (rays @ w[2] > 1e-6).all()]
        s = np.linalg.svd(Hn, compute_uv=False)
        if s[0] / s[2] - 1 < math.radians(LEAST):      # a turn alone changes no length; what else is in it is the step aside over the distance
            sys.exit(f"refused: {self.name}: the camera was only turned between these, which gives no depth. Move it aside by a tenth to a third of the distance, and aim at the same place")
        if not found:
            sys.exit(f"refused: {self.name}: no place of the camera explains how the plane shifted. Were these photos cropped (give principal) or taken with another lens (focal_px)?")
        self.ways = sorted(found, key=lambda s: -self.fits(s)[0])
        self.R, self.t, self.n = self.ways[0]
        self.agree, self.others = self.fits(self.ways[0])
        P = self.on_plane(self.plane.mean(0)[None])[0]
        C = -self.R.T @ self.t
        self.angle = math.degrees(math.acos(np.clip(np.dot(P, P - C) / np.linalg.norm(P) / np.linalg.norm(P - C), -1, 1)))

    def refine(self, way):
        """The camera movement that serves the plane and everything outside it best."""
        import cv2
        from scipy.optimize import least_squares
        R0, t0, n0 = way
        (p, q), (x, y) = self.flat, (np.array(v) for v in zip(*self.off))
        x, y = (np.c_[v, np.ones(len(v))] for v in (x, y))
        Ai, Bi = np.linalg.inv(self.Ka), np.linalg.inv(self.Kb)
        u = np.linalg.svd(n0[None])[2][1:]

        def parts(v):
            n = n0 + v[6:] @ u
            return cv2.Rodrigues(v[:3])[0] @ R0, t0 + v[3:6], n / np.linalg.norm(n)

        def miss(v):
            R, t, n = parts(v)
            a = (apply(self.Kb @ (R + np.outer(t, n)) @ Ai, p) - q) / self.grain
            F = Bi.T @ np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]]) @ R @ Ai
            l, m = x @ F.T, y @ F
            d = np.sum(y * l, 1) / np.sqrt(l[:, 0] ** 2 + l[:, 1] ** 2 + m[:, 0] ** 2 + m[:, 1] ** 2 + 1e-30) / self.grain
            return np.r_[a.ravel(), d]
        try:
            return parts(least_squares(miss, np.zeros(8), loss="cauchy", f_scale=.5, x_scale=[.01] * 3 + [max(.01, np.linalg.norm(t0))] * 3 + [.1] * 2, max_nfev=200).x)
        except ValueError:
            return way

    def fits(self, way):
        """How many places outside the plane lie on the line where this camera movement wants them, and of how many."""
        if not self.off:
            return 0, 0
        R, t, n = way
        T = np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]])
        F = np.linalg.inv(self.Kb).T @ T @ R @ np.linalg.inv(self.Ka)
        x, y = (np.c_[np.array(v), np.ones(len(v))] for v in zip(*self.off))
        l, m = x @ F.T, y @ F
        d = np.abs(np.sum(y * l, 1)) / np.sqrt(l[:, 0] ** 2 + l[:, 1] ** 2 + m[:, 0] ** 2 + m[:, 1] ** 2 + 1e-30)
        return int((d < 1.5 * self.grain).sum()), len(self.off)

    def on_plane(self, p, h=0.0):
        r = np.c_[p, np.ones(len(p))] @ np.linalg.inv(self.Ka).T
        return r * ((1 - h) / (r @ self.n))[:, None]

    def at(self, h):
        """Homography from photo a to the other for everything at height h, toward the camera."""
        return self.Kb @ (self.R + np.outer(self.t, self.n) / (1 - h)) @ np.linalg.inv(self.Ka)

    def per_px(self, p, h=0.0):
        """Height that one pixel of shift stands for, at this place."""
        e = 1e-4
        return e / max(1e-12, np.hypot(*(apply(self.at(h + e), p[None]) - apply(self.at(h), p[None]))[0]))

    def height(self, p, q, lo, hi):
        """(height, how far the lines of sight miss each other in px) of one place seen at p and q."""
        # photo b shows it at  M0 + M1 / (1 - h)
        Ki, r = np.linalg.inv(self.Ka), np.r_[p, 1.0]
        a, b = self.Kb @ self.R @ Ki @ r, self.Kb @ self.t * float(self.n @ Ki @ r)
        # (a + s b) crosses q: least squares for s = 1 / (1 - h)
        u, v = a[:2] - q * a[2], b[:2] - q * b[2]
        s = -float(u @ v) / max(float(v @ v), 1e-30)
        if s <= 0 or not lo <= 1 - 1 / s <= hi:
            return None, 1e9
        w = a + s * b
        return 1 - 1 / s, float(np.hypot(*(w[:2] / w[2] - q)))

    def follow(self, p, lo, hi, half):
        """Height of a small patch around p: (height, likeness) or a word that says why not."""
        import cv2
        x0, y0 = np.round(p).astype(int)
        if x0 < half or y0 < half or x0 + half >= self.a.shape[1] or y0 + half >= self.a.shape[0]:
            return "at the edge of the photo"
        A = self.a[y0 - half:y0 + half + 1, x0 - half:x0 + half + 1].astype(np.float32)
        gx, gy = np.gradient(A)[1], np.gradient(A)[0]
        c = np.array([x0, y0], float)
        way = apply(self.at(hi * .5 + 1e-3), c[None])[0] - apply(self.at(lo * .5 - 1e-3), c[None])[0]
        back = np.linalg.inv(self.at(0))
        way = apply(back, (apply(self.at(0), c[None])[0] + way / max(np.hypot(*way), 1e-9))[None])[0] - c
        way /= max(np.hypot(*way), 1e-9)
        if A.std() < 4 or np.sqrt(np.mean((gx * way[0] + gy * way[1]) ** 2)) < 1.0:      # why: grey values of 255; less is noise of the camera
            return "nothing on it to follow"
        A = (A - A.mean()) / A.std()
        g = np.arange(-half, half + 1, dtype=float)
        X, Y = np.meshgrid(x0 + g, y0 + g)
        grid = np.stack([X.ravel(), Y.ravel()], 1)

        def like(h, aside=0.0):
            q = apply(self.at(h), grid) + aside
            B = cv2.remap(self.b, q[:, 0].reshape(A.shape).astype(np.float32), q[:, 1].reshape(A.shape).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(np.float32)
            s = B.std()
            return float((A * (B - B.mean())).mean() / s) if s > 1 else -1.0
        step = .5 * self.per_px(c)
        hs = np.arange(lo, hi + step, step)
        if len(hs) > 1500:
            hs = np.linspace(lo, hi, 1500)
        v = np.array([like(h) for h in hs])
        k = int(np.argmax(v))
        if v[k] < .8:
            return "not found again on the other photo"
        if k in (0, len(hs) - 1):
            return "at the end of range_mm: widen it"
        far = np.abs(np.arange(len(hs)) - k) > 5
        if far.any() and v[far].max() > v[k] - .04:
            return "fits at several heights: a repeating or straight pattern"
        fine = np.linspace(hs[k - 1], hs[k + 1], 13)
        w = np.array([like(h) for h in fine])
        j = min(max(int(np.argmax(w)), 1), 11)
        den = w[j - 1] - 2 * w[j] + w[j + 1]
        h = fine[j] + (fine[1] - fine[0]) * (.5 * (w[j - 1] - w[j + 1]) / den if den < -1e-9 else 0)
        line = apply(self.at(h + 1e-3), c[None])[0] - apply(self.at(h), c[None])[0]
        side = np.array([-line[1], line[0]]) / max(np.hypot(*line), 1e-12)
        if max(like(h, side * s) for s in (-4, -3, -2, 2, 3, 4)) > w.max() + .02:
            return "shifts another way than its place allows: a reflection, or it was moved"
        return h, float(w.max())


def spots(poly, n, half):
    """Places spread over a polygon, a little inside its rim."""
    import cv2
    poly = np.array(poly, float)
    lo, hi = poly.min(0), poly.max(0)
    step = max(2.0, math.sqrt(area(poly) / n))
    g = np.stack(np.meshgrid(np.arange(lo[0] + step / 2, hi[0], step), np.arange(lo[1] + step / 2, hi[1], step)), -1).reshape(-1, 2)
    c = np.float32(poly).reshape(-1, 1, 2)
    return np.array([p for p in g if cv2.pointPolygonTest(c, (float(p[0]), float(p[1])), True) > half * .7] or [poly.mean(0)])


def middle(v):
    v = np.array(v, float)
    m = float(np.median(v))
    return m, 1.4826 * float(np.median(np.abs(v - m)))


def measure(pair, mm, d, names, rng):
    """{name: (height mm, margin mm, places, reason)} of one pair; and the noise found on the plane itself."""
    lo, hi = (v / mm for v in rng)
    centre = pair.plane.mean(0)
    one = pair.per_px(centre) * mm      # mm for one pixel
    half = int(np.clip(round(max(pair.a.shape) / 260), 7, 15))
    out, seen = {}, []
    keep = [p for p in spots(pair.plane, 60, half) if not any(inside(q, p[None])[0] for q in d.get("areas", {}).values())]
    for p in keep:
        r = pair.follow(p, lo, hi, half)
        if isinstance(r, str):
            r = pair.follow(p, lo, hi, 2 * half)
        if not isinstance(r, str):
            seen.append(r[0] * mm)
    # the plane judged by its own measure: most of it must come out at zero
    m0, s0 = middle(seen) if len(seen) >= 5 else (0.0, 0.0)
    low = [v for v in seen if abs(v) < 3 * one + 1e-9]
    noise = max(.25 * one, pair.rms / math.sqrt(2) * one / 2, float(np.sqrt(np.mean(np.square(low)))) if len(low) >= 5 else .5 * one)
    for name, poly in d.get("areas", {}).items():
        got, why = [], {}
        small = max(4, min(half, int(math.sqrt(area(poly)) / 5)))
        for p, q in zip(*pair.found):      # places matched by themselves
            if inside(poly, p[None])[0]:
                h, gap = pair.height(p, q, lo, hi)
                if gap < 1.2 * pair.grain:
                    got.append(h * mm)
        for p in spots(poly, 40, small):
            r = pair.follow(p, lo, hi, small)
            if isinstance(r, str) and math.sqrt(area(poly)) > 6 * small:      # a larger piece may hold something to follow
                r = pair.follow(p, lo, hi, 2 * small)
            if isinstance(r, str):
                why[r] = why.get(r, 0) + 1
            else:
                got.append(r[0] * mm)
        lost = sum(v for k, v in why.items() if k.startswith(("not found", "shifts")))
        if len(got) < 3 or lost > len(got):
            out[name] = None, None, len(got), max(why, key=why.get) if why else "too small on the photo"
            continue
        h, s = middle(got)
        f = 1 - h / mm      # one pixel is worth less nearer the camera
        out[name] = h, 2 * math.hypot(noise * f, s / math.sqrt(len(got))) + max(0, s - noise), len(got), ""
    for name, at in d.get("points", {}).items():
        p, q = np.array(at[names[0]], float), np.array(at.get(names[1], [np.nan] * 2), float)
        if not np.isfinite(q).all():
            continue
        h, gap = pair.height(p, q, lo, hi)
        if h is None:
            out[name] = None, None, 0, "outside range_mm: widen it, or it is not the same place"
        elif gap > 4 * pair.grain:
            out[name] = None, None, 0, f"the two clicks miss each other by {gap:.0f} px: not the same place"
        else:
            out[name] = h * mm, 2 * pair.per_px(p, h) * mm * 1.5 * pair.grain, 1, ""      # why: 1.5 px, how well a corner is clicked on two photos
    return out, noise, len(low), len(keep)


def main():
    import cv2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("given"); ap.add_argument("out"); ap.add_argument("--map", action="store_true")
    a = ap.parse_args()
    d, folder = json.loads(text(a.given)), os.path.dirname(os.path.abspath(a.given))
    names = d["photos"]
    if len(names) < 2:
        sys.exit("refused: two photos at least; a third one checks the other two")
    if not (d.get("areas") or d.get("points")):
        sys.exit("refused: nothing to measure: areas or points")
    pics, Ks, notes = [], [], []
    for i, n in enumerate(names):
        path = os.path.join(folder, n)
        img = cv2.imread(path, 0)
        if img is None:
            sys.exit(f"cannot read {n}")
        if is_render(path) and not d.get("render"):
            sys.exit(f"refused: {n} was rendered by Blender, not photographed")
        f = (d.get("focal_px") or [None] * len(names))[i] or focal(path, img.shape)
        if not f:
            sys.exit(f"refused: {n} has no focal length in its EXIF. Use the original file instead of a copy from a chat or a site, or let solve_camera.py find it from places whose distances you know, and give focal_px")
        c = d["principal"][i] if d.get("principal") else [(img.shape[1] - 1) / 2, (img.shape[0] - 1) / 2]
        pics.append(img); Ks.append(np.array([[f, 0, c[0]], [0, f, c[1]], [0, 0, 1]], float))
    for i in range(len(pics)):
        for j in range(i):
            if pics[i].shape == pics[j].shape and np.abs(pics[i].astype(int) - pics[j]).mean() < 1:
                sys.exit(f"refused: {names[i]} and {names[j]} are the same picture")
    plane, k = d["plane"], d["known"]
    if len(plane) < 3 or area(plane) < 40 * 40:
        sys.exit("refused: plane needs three corners or more around a flat part, larger than 40 px across")
    ends = np.array([k["from"], k["to"]], float)
    if not num(k["mm"]) or k["mm"] <= 0:
        sys.exit("refused: known.mm must be a size above zero")
    if np.hypot(*(ends[1] - ends[0])) < .1 * math.sqrt(area(plane)):
        sys.exit("refused: the known size is very short beside the plane, so a pixel at its ends spoils every height. Take a longer one")
    feats, marks = [features(p) for p in pics], list((d.get("marks") or {}).values())
    if marks and len(marks) < 8:
        sys.exit("refused: marks: 8 or more, for with fewer a wrong click cannot be told")
    all_, used = {}, []
    for j in range(1, len(pics)):
        pair = Pair(pics[0], pics[j], Ks[0], Ks[j], plane, f"{names[0]} and {names[j]}", feats[0], feats[j], d.get("thing"),
                    [np.array([m[names[k]] for m in marks if names[0] in m and names[j] in m], float).reshape(-1, 2) for k in (0, j)],
                    [bool(m.get("off")) for m in marks if names[0] in m and names[j] in m])
        if pair.angle < LEAST:
            sys.exit(f"refused: {pair.name}: the views differ by only {pair.angle:.1f} degrees at the plane. The camera was turned, zoomed or hardly moved: that gives no depth. Move it aside by a tenth to a third of the distance")
        if pair.others >= 25 and pair.agree < .4 * pair.others:
            sys.exit(f"refused: {pair.name}: of {pair.others} places outside the plane only {pair.agree} moved as one camera makes them move. Another specimen, something was moved in between, or strong reflections")
        if pair.angle < WEAK:
            notes.append(f"{pair.name}: only {pair.angle:.1f} degrees between the views, so the margins are wide")

        def scale(p):
            P = p.on_plane(ends)
            return k["mm"] / np.linalg.norm(P[0] - P[1])
        mm = scale(pair)
        size = math.sqrt(area(plane)) * np.linalg.norm(np.subtract(*pair.on_plane(plane_mid(plane)))) * mm
        rng = d.get("range_mm") or [-size / 3, size / 3]
        if not rng[0] < rng[1] or rng[1] >= .8 * mm:
            sys.exit(f"refused: range_mm {rng}: from low to high, and less than the distance of the camera ({mm:.0f} mm)")
        two = (names[0], names[j])
        got, noise, flat, tried = measure(pair, mm, d, two, rng)
        # was the other explanation of the same shift just as good?
        if len(pair.ways) > 1:
            f0, f1 = pair.fits(pair.ways[0])[0], pair.fits(pair.ways[1])[0]
            if f0 < 8 or f1 > .8 * f0:
                keep = pair.R, pair.t, pair.n
                pair.R, pair.t, pair.n = pair.ways[1]
                other, *_ = measure(pair, scale(pair), d, two, rng)
                pair.R, pair.t, pair.n = keep
                here = lambda g: sum(v[2] for v in g.values() if v[0] is not None)
                if here(other) > here(got) * 1.3:
                    pair.R, pair.t, pair.n = pair.ways[1]; mm = scale(pair); got, noise, flat, tried = measure(pair, mm, d, two, rng)
                elif here(other) > here(got) * .7 and any(got[i][0] is not None and other[i][0] is not None and abs(got[i][0] - other[i][0]) > got[i][1] for i in got):
                    sys.exit(f"refused: {pair.name}: two places of the camera explain the shift equally well and give other heights. Let more be on the photos that lies outside the plane, or add a photo from another side")
        # a focal length that is a little off
        keep = pair.R, pair.t, pair.n, pair.Ka, pair.Kb, pair.ways, pair.agree, pair.others, pair.angle
        shift = {}
        S = np.diag([1.03, 1.03, 1])
        try:
            pair.Ka, pair.Kb = pair.Ka @ S, pair.Kb @ S
            pair.solve(pair.Ka, pair.Kb)
            m2 = scale(pair)
            for i, (h, *_) in got.items():
                if h is not None:
                    c = np.mean(d["areas"][i], 0) if i in d.get("areas", {}) else np.array(d["points"][i][names[0]], float)
                    want = apply(keep[4] @ (keep[0] + np.outer(keep[1], keep[2]) / (1 - h / mm)) @ np.linalg.inv(keep[3]), c[None])[0]
                    hs = np.linspace(h - abs(h) * .3 - noise, h + abs(h) * .3 + noise, 201) / m2
                    shift[i] = abs(hs[int(np.argmin([np.hypot(*(apply(pair.at(x), c[None])[0] - want)) for x in hs]))] * m2 - h)
        except SystemExit:
            pass
        pair.R, pair.t, pair.n, pair.Ka, pair.Kb, pair.ways, pair.agree, pair.others, pair.angle = keep
        print(f"{pair.name}: {pair.count} places in the plane, {pair.rms / pair.grain:.2f} px; views {pair.angle:.0f} degrees apart; {pair.agree} of {pair.others} places outside it agree; one pixel is {pair.per_px(pair.plane.mean(0)) * mm:.2f} mm")
        print(f"   camera {mm / 1000:.2f} m from the plane. Is that right? If not, focal_px, principal or the known size is wrong")
        if tried >= 8 and flat < .5 * tried:
            notes.append(f"{pair.name}: only {flat} of {tried} places tried on the plane came out in it: little to follow there, or it is not flat")
        for i, (h, m, n, why) in got.items():
            all_.setdefault(i, []).append((names[j], h, None if h is None else m + shift.get(i, abs(h) * .03), n, why))
        used.append((pair, mm, rng))
    rows, bad = [], 0
    for i, v in all_.items():
        ok = [e for e in v if e[1] is not None]
        if not ok:
            bad += 1
            print(f"FAIL {i}: not measured: {v[0][4]}")
            continue
        vague = [e for e in v if e[1] is None and "several heights" in e[4]]
        if vague and len(ok) < 2:
            bad += 1
            print(f"FAIL {i}: not measured: on {vague[0][0]} it {vague[0][4]}, so the one other photo proves nothing")
            continue
        w = np.array([1 / max(e[2], 1e-6) ** 2 for e in ok])
        h = float(np.dot(w, [e[1] for e in ok]) / w.sum())
        worst = max((abs(p[1] - q[1]) - p[2] - q[2], p, q) for p in ok for q in ok)
        if worst[0] > 0:
            bad += 1
            print(f"FAIL {i}: the photos contradict each other: {worst[1][1]:.1f} mm with {worst[1][0]}, {worst[2][1]:.1f} mm with {worst[2][0]}. A reflection, or it was moved")
            continue
        m = max(min(e[2] for e in ok), max(abs(e[1] - h) for e in ok))
        for e in v:
            if e[1] is None:
                notes.append(f"{i}: on {e[0]} {e[4]}")
        checked = len(ok) > 1
        flat = abs(h) <= m
        print(f"ok   {i}: {h:+.1f} mm, within {m:.1f}" + (" : cannot be told from flat" if flat else "") + ("" if checked else " ; two photos, so nothing checks it"))
        rows.append({"id": i, "height_mm": round(h, 2), "margin_mm": round(m, 2), "photos": " ".join([names[0]] + [e[0] for e in ok]), "places": sum(e[3] for e in ok), "checked": "yes" if checked else "no"})
    with open(a.out + ".csv", "w", newline="", encoding="utf-8") as f:
        c = csv.DictWriter(f, ["id", "height_mm", "margin_mm", "photos", "places", "checked"]); c.writeheader(); c.writerows(rows)
    with open(a.out + ".json", "w", encoding="utf-8") as f:
        json.dump({"relief": {r["id"]: r for r in rows}, "photos": names, "known": k}, f, indent=1)
    pair, mm, rng = used[0]
    B = cv2.warpPerspective(pics[1], np.linalg.inv(pair.H), pics[0].shape[::-1])
    cv2.imwrite(a.out + "_aligned.png", np.dstack([B, B, pics[0]]))
    if a.map:
        chart(pair, mm, rng, a.out + "_map.png")
    for t in notes:
        print("NOTE ", t)
    print(f"RESULT {len(rows)} heights, {bad} not measured. Look at {a.out}_aligned.png: is everything grey that you call flat?")
    return int(bad > 0)


def plane_mid(plane):
    """Two places one pixel apart in the middle of the plane."""
    c = np.mean(plane, 0)
    return np.array([c, c + [1, 0]])


def chart(pair, mm, rng, path):
    """Height as colour over the plane; grey where nothing could be followed."""
    import cv2
    lo, hi = pair.plane.min(0), pair.plane.max(0)
    k = min(1.0, 900 / max(hi - lo))
    w, h = np.ceil((hi - lo) * k).astype(int) + 1
    S = np.array([[1 / k, 0, lo[0]], [0, 1 / k, lo[1]], [0, 0, 1]])
    warp = lambda img, M: cv2.warpPerspective(img, M, (int(w), int(h)), flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP).astype(np.float32)
    A, box = warp(pair.a, S), lambda v: cv2.boxFilter(v, -1, (11, 11))
    ma = box(A); sa = np.sqrt(np.maximum(box(A * A) - ma * ma, 1e-3))
    n = int(np.clip((rng[1] - rng[0]) / (pair.per_px(pair.plane.mean(0)) * mm / k) * 2, 24, 160))
    best, where, zs = np.full(A.shape, -1.0, np.float32), np.zeros(A.shape, np.float32), np.linspace(*rng, n)
    for z in zs:
        B = warp(pair.b, pair.at(z / mm) @ S)
        mb = box(B); c = (box(A * B) - ma * mb) / (sa * np.sqrt(np.maximum(box(B * B) - mb * mb, 1e-3)))
        up = c > best
        best[up], where[up] = c[up], z
    good = (best > .75) & (sa > 3)
    if good.any():
        top = [float(v) for v in np.percentile(where[good], [2, 98])]
    else:
        top = list(rng)
    far = max(abs(top[0]), abs(top[1]), 1e-6)
    col = cv2.applyColorMap(np.uint8(np.clip(where / far * 127 + 128, 0, 255)), cv2.COLORMAP_TURBO)
    col[~good] = np.dstack([A] * 3)[~good] * .5 + 60
    mask = np.zeros(A.shape, np.uint8)
    cv2.fillPoly(mask, [np.int32(np.round((pair.plane - lo) * k))], 1)
    col[mask == 0] = 255
    bar = np.full((34, col.shape[1], 3), 255, np.uint8)
    bar[4:14] = cv2.applyColorMap(np.linspace(0, 255, col.shape[1]).astype(np.uint8)[None], cv2.COLORMAP_TURBO)
    for x, t in ((2, f"{-far:.0f} mm"), (col.shape[1] // 2 - 4, "0"), (max(0, col.shape[1] - 70), f"+{far:.0f} mm")):
        cv2.putText(bar, t, (x, 29), cv2.FONT_HERSHEY_SIMPLEX, .42, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(path, np.vstack([col, bar]))


if __name__ == "__main__":
    told(main)
