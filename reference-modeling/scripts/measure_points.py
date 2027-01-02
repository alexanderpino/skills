#!/usr/bin/env python3
"""Where are these places in reality? From two or more photos with solved cameras: the spot where the lines of sight cross.

usage: measure_points.py points.json points.csv [--px 2] [--ply cloud.ply]        (needs numpy)
{"cameras": ["north.json", "east.json", ...],
 "points": {"ridge_e": {"north.json": [x,y], "east.json": [x,y]},          the same place on 2+ photos, in pixels; 3 check each other
            "door_l":  {"north.json": [x,y], "west.json": [x,y], "on": "Wall_n*"}},      on: the object it must lie on, for check_cloud.py
 "sizes": {"hall width": ["door_l", "door_r"], "tower height": ["tower_top", "tower_foot", "z"]}}      distance, or along x, y or z
Point at things that are truly one place: a corner of stone, a joint, the top of a cone; not the outline of something round, a shadow
or a reflection. Writes points.csv (id,x,y,z,margin,on) as input for the book, the scene and check_cloud.py (kind: named).
A place seen under a narrow angle is uncertain in depth, and its margin says so. Refused: under 2 degrees, behind a camera, and when
the lines of sight pass each other. The margin counts clicking, not an error in the cameras.
"""
import argparse, csv, json, os, sys

import numpy as np

from common import camera, text, told


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("points"); ap.add_argument("out"); ap.add_argument("--px", type=float, default=2); ap.add_argument("--ply")
    a = ap.parse_args()
    d, folder = json.loads(text(a.points)), os.path.dirname(os.path.abspath(a.points))
    cams = {}
    for name in d["cameras"]:
        c = camera(os.path.join(folder, name))
        M = np.array(c["matrix_world"], float)
        cams[name] = M[:3, 3], M[:3, :3], c["focal_px"], np.array(c["principal"], float)

    def pixel(P, c):
        q = (P - c[0]) @ c[1]
        return np.array([-q[0] / q[2], q[1] / q[2]]) * c[2] + c[3], -q[2]

    def solve(seen):
        A, b = np.zeros((3, 3)), np.zeros(3)      # nearest to all lines, then as exact as possible in pixels
        for n, px in seen.items():
            e, R, f, m = cams[n]
            w = R @ np.array([(px[0] - m[0]) / f, -(px[1] - m[1]) / f, -1])
            w /= np.linalg.norm(w)
            Q = np.eye(3) - np.outer(w, w)
            A, b = A + Q, b + Q @ e
        P = np.linalg.solve(A, b)
        off = lambda P: np.concatenate([pixel(P, cams[n])[0] - px for n, px in seen.items()])
        for _ in range(10):
            h = 1e-5 * max(1, np.abs(P).max())
            J = np.array([(off(P + h * k) - off(P - h * k)) / (2 * h) for k in np.eye(3)]).T
            step = np.linalg.lstsq(J, -off(P), rcond=None)[0]
            P = P + step
            if np.abs(step).max() < 1e-7:
                break
        return P, off(P).reshape(-1, 2), J
    bad, got = 0, {}
    for name, e in d["points"].items():
        seen = {k: np.array(v, float) for k, v in e.items() if k != "on"}
        if set(seen) - set(cams):
            sys.exit(f"{name}: {sorted(set(seen) - set(cams))[0]} is not among the cameras")
        if len(seen) < 2:
            print(f"FAIL {name}: on {len(seen)} photo. One line of sight has no end: show it on a second photo")
            bad += 1
            continue
        P, off, J = solve(seen)
        far, ways = np.linalg.norm(off, axis=1), [(P - cams[k][0]) / np.linalg.norm(P - cams[k][0]) for k in seen]
        wide = max(np.degrees(np.arccos(np.clip(u @ v, -1, 1))) for u in ways for v in ways)
        cov = np.linalg.pinv(J.T @ J) * a.px ** 2
        margin = float(np.sqrt(np.linalg.eigvalsh(cov)[-1]))
        why = ("behind a camera" if min(pixel(P, cams[k])[1] for k in seen) <= 0 else
               f"seen under {wide:.1f} degrees only: photos from further apart" if wide < 2 else
               f"the lines of sight pass each other by {far.max():.0f} px" if far.max() > 3 * a.px else "")
        if why and "pass" in why and len(seen) > 2:      # does it fit without one of them?
            rest = {k: np.linalg.norm(solve({n: v for n, v in seen.items() if n != k})[1], axis=1).max() for k in seen}
            k = min(rest, key=rest.get)
            why += f". Without {k} the others agree: a wrong click there, or another place" if rest[k] < 2 * a.px else ". Not the same place on all photos?"
        elif "pass" in why:
            why += ". Not the same place on both, or a wrong camera"
        if why:
            print(f"FAIL {name}: {why}")
            bad += 1
            continue
        got[name] = P, cov, margin, e.get("on", "")
        print(f"ok   {name}: x {P[0]:.3f}  y {P[1]:.3f}  z {P[2]:.3f}  +/- {margin:.3f} m; {len(seen)} photos, {wide:.0f} degrees" + ("" if len(seen) > 2 else ", nothing checks it"))
    for name, s in d.get("sizes", {}).items():
        if s[0] not in got or s[1] not in got:
            print(f"FAIL {name}: {s[0] if s[0] not in got else s[1]} was not measured")
            bad += 1
            continue
        w = got[s[0]][0] - got[s[1]][0]
        u = np.eye(3)["xyz".index(s[2])] if len(s) > 2 else w / np.linalg.norm(w)
        print(f"size {name}: {abs(w @ u):.3f} +/- {np.sqrt(u @ (got[s[0]][1] + got[s[1]][1]) @ u):.3f} m")
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "x", "y", "z", "margin", "on"])
        w.writerows([n, *(f"{v:.4f}" for v in P), f"{m:.4f}", on] for n, (P, _, m, on) in got.items())
    if a.ply:
        with open(a.ply, "w") as f:
            f.write(f"ply\nformat ascii 1.0\nelement vertex {len(got)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n")
            f.writelines(f"{P[0]:.5f} {P[1]:.5f} {P[2]:.5f}\n" for P, *_ in got.values())
    print(f"RESULT {len(got)} places measured, {bad} refused")
    return int(bool(bad))


if __name__ == "__main__":
    told(main)
