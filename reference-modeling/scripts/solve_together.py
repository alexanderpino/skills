#!/usr/bin/env python3
"""Where did the photographers stand, when nobody knows a position? From the same places pointed at on photos by different people.

usage: solve_together.py photos.json out_folder [--px 3]        (needs numpy, scipy, opencv)
{"photos": {"p3": {"image": [4000, 3000], "focal_35": 28, "when": "1998"},      focal_px or focal_35 (EXIF, as on 35 mm film), or neither: then it is searched
            "p7": {"image": [1600, 1067], "when": "2021"}},                     "principal": [x, y] when cropped: the middle of the original, in pixels of this one
 "points": {"gable_top": {"p3": [2011, 640], "p7": [802, 211], "p9": [...]}},   the same place in pixels, on 2 photos or more; 10 to 15 of them, spread in depth
 "size":  {"from": "door_l", "to": "door_r", "m": 1.02, "source": "s2"},        gives the scale
 "check": {"from": "foot_w", "to": "gable_top", "m": 11.4, "source": "s5"},     another size, kept out: it must come out by itself
 "up": ["foot_w", "corner_w"], "along": ["foot_w", "foot_e"], "origin": "foot_w"}      up: from low to high along a plumb edge, or "level": three places of one height
It has to be the same specimen. It may have changed: only what stayed the same finds the cameras. A place that does not fit takes no part and is named:
moved, or pointed at wrongly; look which. What changed is measured from the photos of one time (when), two or more, and the row says of which time.
Places to trust: corners of stone, joints, screws. Not outlines of something round, shadows, leaves, people.
Writes <photo>.json per photo (as solve_camera.py does; for measure_points.py and compare.py) and points.csv: id,x,y,z,margin,photos,when,status.
Seen on two photos only: estimated, for a shift along a line of sight stays unseen. Exit 1 when the cameras are not to be trusted.
"""
import argparse, csv, itertools, math, os, sys

import cv2
import numpy as np
from scipy.optimize import least_squares

from common import read_json, write_json


class Refused(ValueError):
    pass


def rays(px, c, f):
    return np.array([(px[0] - c[0]) / f, (px[1] - c[1]) / f, 1.0])


def cross(lines):
    """Nearest place to lines of sight (eye, direction), and the widest angle between them in degrees."""
    A, b = np.zeros((3, 3)), np.zeros(3)
    for e, d in lines:
        N = np.eye(3) - np.outer(d, d); A += N; b += N @ e
    wide = max(math.degrees(math.acos(min(1, abs(a[1] @ c[1])))) for a, c in itertools.combinations(lines, 2))
    return np.linalg.solve(A + 1e-12 * np.eye(3), b), wide


class Views:
    def __init__(self, d, px):
        self.px, self.names = px, list(d["photos"])
        self.c, self.w, self.f0 = {}, {}, {}
        for n, p in d["photos"].items():
            w, h = p["image"]; self.w[n] = max(w, h); self.c[n] = np.array(p.get("principal", (w / 2, h / 2)), float)
            self.f0[n] = p.get("focal_px") or (p["focal_35"] / 36 * max(w, h) if p.get("focal_35") else None)
        self.seen = {k: {n: np.array(v, float) for n, v in s.items()} for k, s in d["points"].items()}

    def pack(self, cams, pts, ids):
        return np.concatenate([np.concatenate([cams[n] for n in self.names])] + [pts[k] for k in ids])

    def residuals(self, ids):
        rows = [(i, self.names.index(n), k, n) for i, k in enumerate(ids) for n in self.seen[k]]
        I, C = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
        x = np.array([self.seen[k][n] - self.c[n] for _, _, k, n in rows]); m = 7 * len(self.names)
        hold = [(7 * j, math.log(self.f0[n])) for j, n in enumerate(self.names) if self.f0[n]]
        loose = [(7 * j, math.log(1.2 * self.w[n])) for j, n in enumerate(self.names) if not self.f0[n]]
        def res(v):
            cam, X = v[:m].reshape(-1, 7), v[m:].reshape(-1, 3)
            R = np.array([cv2.Rodrigues(q)[0] for q in cam[:, 1:4]])
            q = np.einsum("nij,nj->ni", R[C], X[I]) + cam[C, 4:]
            z = np.where(np.abs(q[:, 2]) < 1e-6, 1e-6, q[:, 2])
            out = (np.exp(cam[C, 0])[:, None] * q[:, :2] / z[:, None] - x) / self.px
            out = np.where((q[:, 2] <= 0)[:, None], 50 + np.abs(out).clip(0, 50), out)
            # why: a lens given by the photo is right within some 2%; one that is not given lies mostly between a wide angle and a long lens
            soft = [(v[i] - g) / .02 for i, g in hold] + [(v[i] - g) / .8 for i, g in loose] + [cam[0, 1:].sum() * 0]
            return np.concatenate((out.ravel(), soft))
        return res, rows

    def fit(self, cams, pts, ids, loss="soft_l1"):
        res, rows = self.residuals(ids)
        r = least_squares(res, self.pack(cams, pts, ids), loss=loss, x_scale="jac", max_nfev=60)
        m = 7 * len(self.names); cams = {n: r.x[7 * j:7 * j + 7] for j, n in enumerate(self.names)}
        pts = {k: r.x[m + 3 * i:m + 3 * i + 3] for i, k in enumerate(ids)}
        e = np.linalg.norm(res(r.x)[:2 * len(rows)].reshape(-1, 2), axis=1) * self.px
        worst = {}
        for (_, _, k, n), v in zip(rows, e):
            if v > worst.get(k, (-1,))[0]:
                worst[k] = (v, n)
        return cams, pts, worst, r, float(np.sqrt((e ** 2).mean()))

    def line(self, cams, n, px):
        f, R, t = math.exp(cams[n][0]), cv2.Rodrigues(cams[n][1:4])[0], cams[n][4:]
        d = R.T @ rays(px, self.c[n], f)
        return -R.T @ t, d / np.linalg.norm(d)

    def start(self, a, b, k0):
        """Two photos first, then every other photo that sees enough of what they fixed."""
        f = {n: self.f0[n] or k0 * self.w[n] for n in self.names}
        both = [k for k, s in self.seen.items() if a in s and b in s]
        if len(both) < 6:
            return None
        p, q = (np.array([rays(self.seen[k][n], self.c[n], f[n])[:2] for k in both]) for n in (a, b))
        try:
            E, ok = cv2.findEssentialMat(p, q, np.eye(3), method=cv2.RANSAC, prob=.9999, threshold=2 * self.px / min(f[a], f[b]))
            if E is None or E.shape != (3, 3):
                return None
            _, R, t, _ = cv2.recoverPose(E, p, q, np.eye(3), mask=ok.copy())
        except cv2.error:
            return None
        cams = {a: np.r_[math.log(f[a]), np.zeros(6)], b: np.r_[math.log(f[b]), cv2.Rodrigues(R)[0].ravel(), t.ravel()]}
        pts, left = {}, [n for n in self.names if n not in cams]
        while True:
            for k, s in self.seen.items():
                there = [n for n in s if n in cams]
                if len(there) > 1:
                    pts[k] = cross([self.line(cams, n, s[n]) for n in there])[0]
            best = max(left, key=lambda n: sum(n in self.seen[k] for k in pts), default=None)
            if best is None:
                return cams, pts
            ks = [k for k in pts if best in self.seen[k]]
            if len(ks) < 5:
                return None
            K = np.array([[f[best], 0, 0], [0, f[best], 0], [0, 0, 1.0]]); X = np.array([pts[k] for k in ks]); x = np.array([self.seen[k][best] - self.c[best] for k in ks])
            try:
                ok, rv, tv, _ = cv2.solvePnPRansac(X, x, K, None, reprojectionError=6 * self.px, flags=cv2.SOLVEPNP_SQPNP, iterationsCount=300)
            except cv2.error:
                ok = False
            if not ok:
                return None
            cams[best] = np.r_[math.log(f[best]), rv.ravel(), tv.ravel()]; left.remove(best)


def solve(d, px):
    cv2.setRNGSeed(1)
    v = Views(d, px); best = None
    known = all(v.f0.values())
    for a, b in itertools.permutations(v.names, 2):
        for k0 in ((1.2,) if known else (.8, 1.2, 1.8, 2.8)):
            s = v.start(a, b, k0)
            if s is None or len(s[1]) < len(v.seen):
                continue
            try:
                r = v.fit(*s, list(v.seen))
            except (ValueError, np.linalg.LinAlgError):
                continue
            if best is None or r[3].cost < best[3].cost:
                best = r
    if best is None:
        raise Refused("no cameras fit these places. Eight or more places that every photo shares, or a photo between two that differ much")
    cams, pts, worst, r, rms = best; out, ids = {}, list(v.seen)
    while True:      # who does not fit goes, one at a time, the one whose absence helps most
        limit = max(3 * px, 4 * float(np.median([e for e, _ in worst.values()])))
        bad = sorted((k for k in ids if worst[k][0] > limit), key=lambda k: -worst[k][0])[:4]
        if not bad or len(ids) < 7:
            break
        tries = [(k, v.fit(cams, pts, [i for i in ids if i != k])) for k in bad]
        k, (cams, pts, worst, r, rms) = min(tries, key=lambda t: t[1][3].cost)
        ids.remove(k); out[k] = None
    for k in list(out):      # with good cameras it may fit after all
        X, _ = cross([v.line(cams, n, x) for n, x in v.seen[k].items()])
        off = {n: float(np.linalg.norm(math.exp(cams[n][0]) * (q := cv2.Rodrigues(cams[n][1:4])[0] @ X + cams[n][4:])[:2] / q[2] + v.c[n] - x)) for n, x in v.seen[k].items()}
        if max(off.values()) < 3 * px:
            ids.append(k); pts[k] = X; del out[k]
        else:
            out[k] = off
    cams, pts, worst, r, rms = v.fit(cams, pts, ids, "linear")
    return v, cams, pts, worst, r, rms, ids, out


def frame(d, pts):
    """Turn, scale and origin from its own space to the world: z up, in metres."""
    def way(pair, word):
        gone = [k for k in pair if k not in pts]
        if gone:
            raise Refused(f"{word}: {', '.join(gone)} is not among the places that stayed the same")
        return pts[pair[1]] - pts[pair[0]]
    s = d["size"]; scale = s["m"] / np.linalg.norm(way((s["from"], s["to"]), "size"))
    if d.get("up"):
        z = way(d["up"], "up")
    elif len(d.get("level", ())) == 3:
        z = np.cross(way(d["level"][:2], "level"), way(d["level"][::2], "level"))
    else:
        raise Refused("up: two places on a plumb edge, from low to high, or level: three places of one height. Else the model leans")
    z = z / np.linalg.norm(z)
    x = way(d["along"], "along") if d.get("along") else np.cross(z, (0, 0, 1)) + np.cross(z, (1, 0, 0)) * 1e-3
    x = x - z * (x @ z); x /= np.linalg.norm(x)
    return np.array((x, np.cross(z, x), z)), scale, pts[d["origin"]] if d.get("origin") in pts else np.mean(list(pts.values()), axis=0)


def ask(d):
    if len(d.get("photos", {})) < 3:
        raise Refused("photos: three or more. With two, a place that moved along a line of sight fits all the same")
    if len(d.get("points", {})) < 8:
        raise Refused(f"points: {len(d.get('points', {}))}. Point at 10 to 15 places; eight must have stayed the same")
    for k, s in d["points"].items():
        odd = set(s) - set(d["photos"])
        if odd or len(s) < 2:
            raise Refused(f"{k}: " + (f"no photo {', '.join(sorted(odd))}" if odd else "on one photo only: it says nothing"))
    for word in ("size", "check"):
        s = d.get(word) or {}
        if not all(s.get(x) for x in ("from", "to", "m", "source")):
            raise Refused(f"{word}: from, to, m and source. " + ("Photos alone have no scale" if word == "size" else "One size gives the scale and proves nothing; a second one, from a source, shows that it is right"))
    if {d["size"]["from"], d["size"]["to"]} == {d["check"]["from"], d["check"]["to"]}:
        raise Refused("check is the same size as size: that always fits")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("photos"); ap.add_argument("out"); ap.add_argument("--px", type=float, default=3, help="how exactly was pointed, in pixels")
    a = ap.parse_args(); d = read_json(a.photos)
    try:
        ask(d); v, cams, pts, worst, r, rms, ids, out = solve(d, a.px); T, scale, zero = frame(d, pts)
    except Refused as e:
        sys.exit(f"refused: {e}")
    warn, when = [], {n: str(p.get("when", "")) for n, p in d["photos"].items()}
    place = lambda X: T @ (X - zero) * scale
    if len(ids) < 8:
        warn.append(f"only {len(ids)} places agree; eight or more must have stayed the same")
    if len(out) > .3 * len(v.seen):
        warn.append(f"{len(out)} of {len(v.seen)} places do not go with the rest: which of the two groups moved? Point at more of what surely stayed: masonry, frame, bolts")
    for n in v.names:
        k = sum(n in v.seen[i] for i in ids)
        if k < 6:
            warn.append(f"{n} sees {k} of the places that fit; six or more")
    wide = {k: cross([v.line(cams, n, x) for n, x in v.seen[k].items()])[1] for k in ids}
    if np.median(list(wide.values())) < 6:
        warn.append(f"the photos are taken from nearly the same side ({np.median(list(wide.values())):.0f} degrees apart): depth is a guess. One from further round")
    P = np.array([place(pts[k]) for k in ids]); sv = np.linalg.svd(P - P.mean(0), compute_uv=False)
    if sv[2] < .03 * sv[0]:
        warn.append("all places lie in one plane: the lens cannot be told from the distance. Add places in front of it or behind it")
    m, J = 7 * len(v.names), r.jac; s2 = max(1 / a.px ** 2, 2 * r.cost / max(1, J.shape[0] - J.shape[1] + 7))      # as exact as the places turned out to be, but never better than a pixel
    u, sig, vt = np.linalg.svd(J, full_matrices=False); keep = sig > sig[0] * 1e-9; keep &= np.arange(len(sig)) < J.shape[1] - 7      # 7: place, turn and size of the whole are free
    C = (vt[keep].T / sig[keep] ** 2) @ vt[keep] * s2
    def spread(i, j):      # 2 sigma of a distance between two places, as a part of it
        g = np.zeros(J.shape[1]); q = pts[i] - pts[j]; q = q / np.linalg.norm(q); g[m + 3 * ids.index(i):][:3] = q; g[m + 3 * ids.index(j):][:3] = -q
        return 2 * math.sqrt(g @ C @ g) / np.linalg.norm(pts[i] - pts[j])
    margin = {k: 2 * math.sqrt(np.trace(C[m + 3 * i:m + 3 * i + 3, m + 3 * i:m + 3 * i + 3])) * scale for i, k in enumerate(ids)}
    c = d["check"]
    if c["from"] in ids and c["to"] in ids:
        got = float(np.linalg.norm(place(pts[c["from"]]) - place(pts[c["to"]]))); off = got / c["m"] - 1
        far = min(.03, max(.01, spread(c["from"], c["to"]) + spread(d["size"]["from"], d["size"]["to"])))
        print(f"check  {c['from']} to {c['to']}: {got:.3f} m, by {c['source']} {c['m']:g} m: {off:+.1%}")
        if abs(off) > far:
            warn.append(f"the size that was kept out is {off:+.1%} off: one of the two sizes, or a place, is wrong")
    else:
        warn.append("check: its places did not stay the same, so nothing proves the scale")
    for n in v.names:
        g = float(np.sqrt(C[7 * v.names.index(n)][7 * v.names.index(n)]) * 200)
        print(f"{n:14}lens {math.exp(cams[n][0]) / v.w[n] * 36:5.1f} mm (35 mm film) +-{g:.0f}%{'' if v.f0[n] else ', found'}   {sum(n in v.seen[i] for i in ids)} places")
    big = float(np.linalg.norm(np.ptp(P, axis=0))); mm = float(np.median(list(margin.values())))
    if mm > .04 * big:      # why: a lens and the depth can trade places; then width is right and depth is not
        warn.append(f"places can be {mm:.2f} m off, {mm / big:.0%} of the whole: a photo from further round, more places near and far, or the focal length of a photo from its EXIF")
    limit = max(2 * a.px, .002 * max(v.w.values()))
    if rms > limit:
        warn.append(f"rms {rms:.1f} px is above {limit:.1f} px")
    os.makedirs(a.out, exist_ok=True); rows = []
    for n in v.names:
        R, t, f = cv2.Rodrigues(cams[n][1:4])[0], cams[n][4:], math.exp(cams[n][0]); w, h = d["photos"][n]["image"]; M = np.eye(4)
        M[:3, :3] = T @ R.T @ np.diag([1, -1, -1]); M[:3, 3] = place(-R.T @ t)      # as solve_camera.py: from OpenCV to Blender
        write_json(os.path.join(a.out, n + ".json"), {"image": [w, h], "focal_px": f, "sensor_width_mm": 36.0, "lens_mm": f / w * 36.0, "sensor_fit": "HORIZONTAL", "principal": v.c[n].tolist(),
                   "shift_x": (w / 2 - v.c[n][0]) / w, "shift_y": (v.c[n][1] - h / 2) / w, "matrix_world": M.tolist(), "rms_px": rms, "together": True, "trusted": not warn, "warnings": warn}, indent=1)
    for k in ids:
        rows.append([k, *(f"{q:.4f}" for q in place(pts[k])), f"{margin[k]:.4f}", len(v.seen[k]), "", "derived" if len(v.seen[k]) > 2 and not warn else "estimated"])
    for k, off in out.items():
        print(f"OUT    {k}: {', '.join(f'{n} {e:.0f} px' for n, e in off.items())} beside where the rest puts it: moved, or pointed at wrongly. Look at it on every photo")
        for t in sorted({when[n] for n in v.seen[k]} - {""}):
            there = [n for n in v.seen[k] if when[n] == t]
            if len(there) > 1:
                X, wide_ = cross([v.line(cams, n, v.seen[k][n]) for n in there]); fits = max(float(np.linalg.norm(math.exp(cams[n][0]) * (q := cv2.Rodrigues(cams[n][1:4])[0] @ X + cams[n][4:])[:2] / q[2] + v.c[n] - v.seen[k][n])) for n in there)
                if fits < 3 * a.px and wide_ > 4:
                    mm = 2 * a.px * np.mean([np.linalg.norm(X - v.line(cams, n, v.seen[k][n])[0]) / math.exp(cams[n][0]) for n in there]) / math.sin(math.radians(wide_)) * scale
                    rows.append([k, *(f"{q:.4f}" for q in place(X)), f"{mm:.4f}", len(there), t, "derived" if len(there) > 2 and not warn else "estimated"]); print(f"       as it was in {t}, from {', '.join(there)}: in points.csv")
    with open(os.path.join(a.out, "points.csv"), "w", newline="", encoding="utf-8") as h:
        csv.writer(h).writerows([["id", "x", "y", "z", "margin", "photos", "when", "status"], *rows])
    for x in warn:
        print("FAIL  ", x)
    print(f"RESULT {len(ids)} places on {len(v.names)} photos, rms {rms:.1f} px, margin {np.median(list(margin.values())) * 1000:.0f} mm in the middle: " + ("NOT TRUSTED" if warn else "trusted"))
    sys.exit(1 if warn else 0)


if __name__ == "__main__":
    main()
