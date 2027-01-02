#!/usr/bin/env python3
"""Recover the camera of a photo from points whose real position is known.

usage: solve_camera.py points.json camera.json [--focal-px F | --focal-35 F] [--tol 0.1]   (needs numpy, scipy, opencv)
       solve_camera.py points1.json camera1.json --cross points2.json camera2.json [--tol 0.2]
--cross solves nothing. It takes the points both photos share (same id), computes where the two lines of sight meet, and
compares that with the position given for the point: this finds a wrong position that one camera hides. tol in metres.
points.json: {"image":[w,h], "points":[{"id":"fret1_bass","xyz":[m,m,m],"px":[x,y]}, ...]}
xyz in the model's own axes (Blender: Z up). Use 6+ points, spread out and not all in one plane.
If all points lie in one plane, add "seen_from":[x,y,z], a point on the side the camera is on: a mirrored photo
otherwise gives a perfect fit from the wrong side.
"check": true on a point keeps it out of the fit: the camera must predict it. Keep out 3 or more: one at each end, one low.
--tol: how far off it may be at the subject, in metres; the limit in pixels alone says little about a large subject.
"principal":[x,y] when the photo was cropped: the middle of the original, in pixels of this one.
Assumes little lens distortion and no shift lens or perspective correction. Exit 1 when the result is not trustworthy.
"""
import argparse, sys

import cv2
import numpy as np
from scipy.optimize import least_squares

from common import read_json, write_json


def project(p, X, c):
    R = cv2.Rodrigues(p[1:4])[0]
    q = X @ R.T + p[4:7]
    return np.exp(p[0]) * q[:, :2] / q[:, 2:] + c, q[:, 2]


def solve(X, x, c, w, fixed=None):
    best = None
    for f in ([fixed] if fixed else np.geomspace(0.5 * w, 8 * w, 9)):
        K = np.array([[f, 0, c[0]], [0, f, c[1]], [0, 0, 1.0]])
        try:
            ok, rv, tv = cv2.solvePnP(X, x, K, None, flags=cv2.SOLVEPNP_SQPNP)
        except cv2.error:       # numerically hopeless focal length
            ok = False
        if not ok:
            continue
        p0 = np.r_[np.log(f), rv.ravel(), tv.ravel()]
        free = slice(1, 7) if fixed else slice(0, 7)

        def res(v):
            p = p0.copy(); p[free] = v
            return (project(p, X, c)[0] - x).ravel()

        try:
            r = least_squares(res, p0[free], x_scale="jac")
        except (ValueError, FloatingPointError):
            continue
        p = p0.copy(); p[free] = r.x
        if (project(p, X, c)[1] <= 0).any():
            continue
        if best is None or r.cost < best[1].cost:
            best = (p, r)
    return best


def cross(one, two, tol):
    """Where do two solved cameras see the points they share?"""
    def load(points, camera):
        d, c = read_json(points), read_json(camera)
        M = np.array(c["matrix_world"])
        if not c.get("trusted"):      # may be the very reason to compare
            print(f"NOTE  {camera} is not trusted: {'; '.join(c.get('warnings', []))}")
        m = c.get("principal", [c["image"][0] / 2, c["image"][1] / 2])
        rays = {}
        for p in d["points"]:
            v = M[:3, :3] @ [(p["px"][0] - m[0]) / c["focal_px"], -(p["px"][1] - m[1]) / c["focal_px"], -1]
            rays[str(p["id"])] = (np.array(p["xyz"], float), M[:3, 3], v / np.linalg.norm(v))
        return rays
    a, b = load(*one), load(*two)
    shared = [i for i in a if i in b]
    if len(shared) < 3:
        sys.exit(f"only {len(shared)} shared points, 3 or more are needed (same id in both files)")
    bad = 0
    for i in shared:
        (X, p, u), (X2, q, v) = a[i], b[i]
        angle = np.degrees(np.arccos(np.clip(u @ v, -1, 1)))
        if min(angle, 180 - angle) < 5:
            print(f"HAND  {i}: both photos look from nearly the same side ({angle:.0f} deg), no answer")
            continue
        s, t = np.linalg.lstsq(np.stack([u, -v], 1), q - p, rcond=None)[0]
        P, Q = p + s * u, q + t * v
        miss, away = np.linalg.norm(P - Q), np.linalg.norm((P + Q) / 2 - X)
        t = []
        if np.linalg.norm(X - X2) > 1e-6:
            t.append("the two files give different positions")
        if miss > tol:
            t.append(f"lines of sight pass {miss:.2f} m apart: not the same thing in both photos, or a camera is wrong")
        elif away > tol:
            t.append(f"seen {away:.2f} m from the given position, at " + ", ".join(f"{k:.2f}" for k in (P + Q) / 2))
        bad += bool(t)
        print(f"{'FAIL ' if t else 'ok   '} {i}: " + ("; ".join(t) or f"within {max(miss, away):.2f} m"))
    print(f"RESULT {len(shared)} shared points, {bad} do not agree. Correct the worst one first and solve both cameras again: it bends the rest")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("points"); ap.add_argument("out")
    ap.add_argument("--focal-px", type=float, help="known focal length: focal_mm / sensor_width_mm * image_width_px")
    ap.add_argument("--focal-35", type=float, help="35 mm equivalent from the EXIF data")
    ap.add_argument("--cross", nargs=2, metavar=("POINTS2", "CAMERA2")); ap.add_argument("--tol", type=float)
    a = ap.parse_args()
    if a.cross:
        sys.exit(cross((a.points, a.out), a.cross, a.tol or .2))
    d = read_json(a.points)
    w, h = d["image"]
    if a.focal_35 and "principal" in d:
        sys.exit("--focal-35 counts for the whole photo, and principal says this one is cropped. Give --focal-px: focal_mm / sensor_width_mm * width of the ORIGINAL in pixels")
    if a.focal_35:      # equivalence is defined by the image diagonal
        a.focal_px = a.focal_35 / 43.267 * float(np.hypot(w, h))
    c = np.array(d.get("principal", [w / 2, h / 2]), float)
    kept = [p for p in d["points"] if p.get("check")]      # not used for solving
    d["points"] = [p for p in d["points"] if not p.get("check")]
    ids = [str(p["id"]) for p in d["points"]]
    X = np.array([p["xyz"] for p in d["points"]], float)
    x = np.array([p["px"] for p in d["points"]], float)
    if len(X) < 6:
        sys.exit("need at least 6 points" + (", besides those marked check" if kept else ""))
    sol = solve(X, x, c, w, a.focal_px)
    if sol is None:
        sys.exit("no solution: check point order and axes")
    p, r = sol
    err = np.linalg.norm(project(p, X, c)[0] - x, axis=1)
    rms = float(np.sqrt((err ** 2).mean()))
    warn = []

    # which focal lengths fit about equally well (1 px click noise or worse)? Catches head-on photos of
    # flat subjects, where a perfect fit says nothing about the focal length.
    sigma = max(1.0, float(np.sqrt(2 * r.cost / max(1, 2 * len(X) - 7))))
    fpct = 0.0
    if not a.focal_px:
        for k in (1.03, 1.06, 1.1, 1.15, 1.25, 1.5, 2.0):
            near = [solve(X, x, c, w, np.exp(p[0]) * q) for q in (k, 1 / k)]
            if any(s and 2 * (s[1].cost - r.cost) < sigma ** 2 for s in near):
                fpct = 100 * (k - 1)
        if fpct > 10:
            warn.append(f"focal length can be off by {fpct:.0f}% or more: add points off the plane, or pass --focal-px")
    # camera position uncertainty (2 sigma) relative to distance
    center = lambda v: -cv2.Rodrigues(v[1:4])[0].T @ v[4:7]
    n = 6 if a.focal_px else 7
    G = np.zeros((3, 7))
    for i in range(7):
        e = np.zeros(7); e[i] = 1e-6
        G[:, i] = (center(p + e) - center(p - e)) / 2e-6
    G = G[:, 7 - n:]
    cov = sigma ** 2 * G @ np.linalg.pinv(r.jac.T @ r.jac) @ G.T
    pos = float(200 * np.sqrt(max(0, np.trace(cov))) / np.linalg.norm(center(p) - X.mean(0)))
    if pos > 15:
        warn.append(f"camera position may be off by {pos:.0f}% of the distance: spread the points in depth")
    # leave one out: does the camera predict a point it has not seen?
    loo, without, moved = [], [], []
    for i in range(len(X)):
        k = np.arange(len(X)) != i
        s = solve(X[k], x[k], c, w, a.focal_px) if k.sum() >= 5 else None
        moved.append(float(100 * np.linalg.norm(center(s[0]) - center(p)) / np.linalg.norm(center(p) - X.mean(0))) if s else float("inf"))
        loo.append(float(np.linalg.norm(project(s[0], X[i:i+1], c)[0][0] - x[i])) if s else float("inf"))
        without.append(float(np.sqrt(2 * s[1].cost / k.sum())) if s else float("inf"))
    limit = 0.005 * max(w, h)
    away = lambda P: np.linalg.norm(np.array(P, float) - center(p), axis=-1)      # one pixel at that distance, in metres
    metre = lambda e, P: float(e * away(P) / np.exp(p[0]))
    rms_m = float(np.sqrt(np.mean([metre(e, P) ** 2 for e, P in zip(err, X)])))
    if a.tol and rms_m > a.tol:
        warn.append(f"the points are {rms_m:.2f} m off on average, more than --tol {a.tol:g}")
    seen = []
    for q in kept:
        e = float(np.linalg.norm(project(p, np.array([q["xyz"]], float), c)[0][0] - q["px"]))
        seen.append({"id": str(q["id"]), "px": e, "m": metre(e, q["xyz"])})
        if seen[-1]["m"] > a.tol if a.tol else e > 2 * limit:
            warn.append(f"point {q['id']}, kept out of the fit, is predicted {seen[-1]['m']:.2f} m ({e:.0f} px) off")
    if rms > limit:
        warn.append(f"rms {rms:.1f} px is above {limit:.1f} px")
    # one wrong point drags the whole camera along, so ask: does the rest fit far better without it?
    worst = int(np.argmin(without))
    if len(X) > 6 and rms > max(2, 0.0007 * max(w, h)) and without[worst] < 0.4 * rms:
        warn.append(f"point {ids[worst]} does not agree with the others (rms {without[worst]:.1f} px without it): wrong position or wrong pixel?")
    if max(moved) > 15:
        warn.append(f"the camera leans on point {ids[int(np.argmax(moved))]}: without it, it moves {max(moved):.0f}% of the distance. Add points around it")
    mid = X.mean(0)
    _, sv, axes = np.linalg.svd(X - mid)
    if sv[2] < 0.01 * sv[0]:
        side = d.get("seen_from")
        if side is None:
            warn.append('all points lie in one plane: add "seen_from", or a point off the plane')
        elif np.dot(axes[2], center(p) - mid) * np.dot(axes[2], np.array(side, float) - mid) <= 0:
            warn.append("the camera ends up on the wrong side: is the photo mirrored?")
    if np.median(loo) > 2 * limit:
        warn.append("unseen points are predicted badly")

    R = cv2.Rodrigues(p[1:4])[0]
    M = np.eye(4)
    M[:3, :3] = R.T @ np.diag([1, -1, -1])      # OpenCV camera axes to Blender camera axes
    M[:3, 3] = -R.T @ p[4:7]
    f = float(np.exp(p[0]))
    write_json(a.out, {"image": [w, h], "focal_px": f, "sensor_width_mm": 36.0, "lens_mm": f / w * 36.0,
               "sensor_fit": "HORIZONTAL", "principal": c.tolist(), "shift_x": (w / 2 - c[0]) / w, "shift_y": (c[1] - h / 2) / w, "matrix_world": M.tolist(), "rms_px": rms, "rms_m": rms_m, "kept_out": seen,
               "focal_uncertainty_pct": fpct, "position_uncertainty_pct": pos, "trusted": not warn, "warnings": warn}, indent=1)
    for i in np.argsort(-err):
        print(f"{ids[i]:20s} error {err[i]:6.2f} px   when left out {loo[i]:7.2f} px, camera moves {moved[i]:5.1f}%")
    for q in seen:
        print(f"{q['id']:20s} kept out: predicted {q['px']:.2f} px off, {q['m']:.3f} m")
    if len(seen) < 3:
        print(f"NOTE  {len(seen)} points were kept out of the fit. Mark 3 or more with \"check\": true, or nothing shows that the camera is right elsewhere")
    if not a.tol:
        print("NOTE  no --tol: what is good enough at the subject, in metres?")
    print(f"RESULT focal {f:.0f} px, rms {rms:.2f} px = {rms_m:.3f} m at the subject, focal +/-{fpct:.0f}%, position +/-{pos:.0f}%")
    for t in warn:
        print("WARN", t)
    sys.exit(1 if warn else 0)


main()
