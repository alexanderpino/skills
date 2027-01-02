#!/usr/bin/env python3
"""Turn a flat face on a photo (facade, side of a cabinet, door) square to the viewer, so that places and proportions on it can be read.

usage: straighten.py photo.jpg out.png face.json [--camera camera.json] [--focal-px F | --focal-35 F] [--at X Y ...]
face.json is one of these, best first (x and y are pixels, y down; lengths in metres):
 {"corner": [x,y,z], "right": [x,y,z], "size": [width, height]}     with --camera of solve_camera.py: lower left corner of the
                                                                    face, any point to the right of it; "up": [0,0,1] by default
 {"points": [[across, up, px, py], ...]}                            5+ places on the face with a known position
 {"across": [[x,y,x,y], ...], "up": [[x,y,x,y], ...], "known": [x,y,x,y, metres]}
                                                                    2+ level and 2+ upright edges of the face, far apart. Without
                                                                    "known" it gives proportions only
 "area": [x,y, x,y, ...] with points or lines: what to show; otherwise what the points or lines enclose
--at   also prints where these places of the photo lie on the face, and which way something deeper shifts there. That turns the
       side of a reveal into a size: visible width of the side / shift per metre = depth of the reveal
Writes out.png and out.json (px_per_m, and photo_to_face as 3 x 3 matrix). Needs numpy, opencv. Exit 1 when it is not to be trusted.
Only what lies IN the face becomes right: whatever sticks out or lies back shifts, and the script says by how much.
Keep the original for solve_camera.py and the compare scripts: a straightened picture no longer fits a camera.
"""
import argparse, math, os, sys

import cv2
import numpy as np

from common import camera, read_json, write_json


def on(H, p):
    q = np.c_[np.asarray(p, float).reshape(-1, 2), np.ones(len(np.asarray(p, float).reshape(-1, 2)))] @ np.asarray(H).T
    return q[:, :2] / q[:, 2:]


def vanish(lines, c, s):
    """Where lines that are parallel in reality meet, as a direction in units of the picture."""
    L = []
    for x1, y1, x2, y2 in lines:
        a, b = np.array([(x1 - c[0]) / s, (y1 - c[1]) / s, 1]), np.array([(x2 - c[0]) / s, (y2 - c[1]) / s, 1])
        n = np.cross(a, b)
        L.append(n / np.linalg.norm(n[:2]) * math.dist((x1, y1), (x2, y2)))
    v = np.linalg.svd(np.array(L))[2][-1]
    return v / np.linalg.norm(v)


def from_lines(d, c, s, f):
    """face -> photo, focal length. The scale is still free."""
    v, w = vanish(d["across"], c, s), vanish(d["up"], c, s)
    own = None
    if abs(v[2]) > 1e-9 and abs(w[2]) > 1e-9:
        q = -(v[:2] @ w[:2]) / (v[2] * w[2])
        own = math.sqrt(q) * s if q > 0 else None
    f = f or own
    if f is None:
        return None, None, None
    K = np.array([[f, 0, c[0]], [0, f, c[1]], [0, 0, 1.0]])
    a, b = (np.array([k[0] * s / f, k[1] * s / f, k[2]]) for k in (v, w))
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    skew = abs(90 - math.degrees(math.acos(np.clip(a @ b, -1, 1))))
    mid = np.mean([p for l in d["across"] + d["up"] for p in (l[:2], l[2:])], axis=0)
    t = np.linalg.inv(K) @ [*mid, 1]
    H = K @ np.c_[a, b, t]
    x0, x1, y1 = on(H, [[0, 0], [.01, 0], [0, .01]])
    H = H @ np.diag([1 if x1[0] > x0[0] else -1, 1 if y1[1] < x0[1] else -1, 1.0])      # to the right, and up
    return H, f, skew


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("photo"); ap.add_argument("out"); ap.add_argument("face"); ap.add_argument("--camera")
    ap.add_argument("--focal-px", type=float); ap.add_argument("--focal-35", type=float); ap.add_argument("--at", type=float, nargs="+", default=[])
    a = ap.parse_args()
    img = cv2.imread(a.photo)
    if img is None:
        sys.exit("cannot read the photo")
    h, w = img.shape[:2]
    d, c, s = read_json(a.face), np.array([w / 2, h / 2]), max(w, h)
    f = a.focal_px or (a.focal_35 * math.hypot(w, h) / 43.27 if a.focal_35 else None)
    unit, doubt = "m", None
    if "corner" in d:
        if not a.camera:
            sys.exit("corner and right are places in the world: give --camera, or use points or lines")
        cam = camera(a.camera)
        c = np.array(cam["principal"], float)
        if cam["image"] != [w, h]:
            sys.exit(f"refused: the camera belongs to a picture of {cam['image'][0]} x {cam['image'][1]}, this one is {w} x {h}")
        M, f = np.array(cam["matrix_world"], float), cam["focal_px"]
        P, right, up = (np.array(d[k] if k in d else (0, 0, 1), float) for k in ("corner", "right", "up"))
        up /= np.linalg.norm(up)
        across = right - P
        across -= up * (across @ up)
        if np.linalg.norm(across) < 1e-6:
            sys.exit("right must lie beside corner, not above it")
        across /= np.linalg.norm(across)
        R = M[:3, :3].T
        flip = np.diag([1, -1, -1.0])      # Blender looks along -z, pictures count down
        K = np.array([[f, 0, c[0]], [0, f, c[1]], [0, 0, 1.0]])
        H = K @ flip @ np.c_[R @ across, R @ up, R @ (P - M[:3, 3])]
        W, T = d["size"]
        frame = np.array([[0, 0], [W, 0], [W, T], [0, T]], float)
        if ((frame @ H[2, :2].reshape(2, 1)).ravel() + H[2, 2] <= 0).any():
            sys.exit("refused: part of the face lies behind the camera")
        q = on(H, frame)
        if (q[1] - q[0])[0] * (q[3] - q[0])[1] - (q[1] - q[0])[1] * (q[3] - q[0])[0] > 0:
            sys.exit("refused: the camera sees this face from behind. Is right really on the right, seen from outside?")
        doubt = cam.get("rms_px")
    elif "points" in d:
        p = np.array(d["points"], float)
        if len(p) < 5:
            sys.exit("4 points always fit, right or wrong: give 5 or more, spread over the face")
        H = cv2.findHomography(p[:, :2], p[:, 2:])[0]
        off = np.linalg.norm(on(np.linalg.inv(H), p[:, 2:]) - p[:, :2], axis=1)
        size = np.ptp(p[:, :2], axis=0).max()
        print(f"      points fit within {off.max() * 1000:.0f} mm")
        if off.max() > .01 * size:
            sys.exit(f"refused: point {off.argmax() + 1} is {off.max():.3f} m off. Wrong position, wrong pixel, or not in this face")
        frame = p[:, :2]
        doubt = float(np.linalg.norm(on(H, p[:, :2]) - p[:, 2:], axis=1).max())
    elif "across" in d and "up" in d:
        if len(d["across"]) < 2 or len(d["up"]) < 2:
            sys.exit("give 2 or more level and 2 or more upright edges")
        H, f0, skew = from_lines(d, c, s, f)
        if H is None:
            sys.exit("refused: these lines do not tell the focal length (one direction stays parallel on the photo). Read it from the EXIF data: --focal-px or --focal-35")
        if skew > 3:
            sys.exit(f"refused: with this focal length the two directions stand {90 - skew:.0f} degrees apart instead of 90. Wrong edge, wrong focal length, or a cropped or already corrected photo")
        if not f:
            print(f"      focal length from the lines: {f0:.0f} px")
        ends = np.array([p for l in d["across"] + d["up"] for p in (l[:2], l[2:])], float)
        # how much do proportions change when every end is read a pixel wrong?
        rng, ratio = np.random.default_rng(0), []
        box = lambda G: np.ptp(on(np.linalg.inv(G), ends), axis=0)
        for _ in range(200):
            e = {k: (np.array(d[k], float) + rng.normal(0, 1, (len(d[k]), 4))).tolist() for k in ("across", "up")}
            G, _, _ = from_lines(e, c, s, f)
            if G is not None:
                b = box(G); ratio.append(b[0] / b[1])
        b = box(H)
        wrong = 100 * float(np.std(ratio)) / (b[0] / b[1]) if len(ratio) > 150 else 100
        print(f"      width against height is uncertain by {2 * wrong:.1f}% when the ends are read to a pixel")
        if 2 * wrong > 5:
            sys.exit("refused: too uncertain. Use longer edges, further apart, or give the focal length")
        if "known" in d:
            k = d["known"]
            H = H @ np.diag([1, 1, k[4] / math.dist(*on(np.linalg.inv(H), [k[:2], k[2:4]]))])
            H = H / H[2, 2]
        else:
            unit = "x the width"
        frame = on(np.linalg.inv(H), ends)
        f = f0
    else:
        sys.exit("face.json holds corner and right, points, or across and up")
    back = np.linalg.inv(H)
    if "area" in d:
        frame = on(back, np.array(d["area"], float).reshape(-1, 2))
    lo, hi = frame.min(0), frame.max(0)
    if unit != "m":      # proportions: the shown width is 1
        k = hi[0] - lo[0]
        H = H @ np.diag([k, k, 1]); back = np.linalg.inv(H); lo, hi = lo / k, hi / k
    # from where was it seen?
    corners = np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]])
    q = on(H, corners)
    fine = [np.linalg.norm(on(H, p + np.array(v) * 1e-4) - on(H, p)) / 1e-4 for p in corners for v in ((1, 0), (0, 1))]      # px per metre, per corner and direction
    if f:
        N = np.linalg.inv(np.array([[f, 0, c[0]], [0, f, c[1]], [0, 0, 1.0]])) @ H
        size = np.linalg.norm(N[:, 0])
        n = np.cross(N[:, 0], N[:, 1]); n /= np.linalg.norm(n)
        eye = -np.linalg.inv(np.c_[N[:, 0] / size, N[:, 1] / size, n]) @ (N[:, 2] / size)      # the camera, seen from the face
        shift = lambda p: (eye[:2] - p) / abs(eye[2])      # per metre deeper
        mid = N @ [*((lo + hi) / 2), 1]; mid /= np.linalg.norm(mid)
        slant = math.degrees(math.acos(min(1, abs(n @ mid))))
        print(f"      seen {slant:.0f} degrees from square: what sticks out 10 cm from the face shifts by {10 * math.tan(math.radians(slant)):.0f} cm (sills, balconies, eaves, glass in its reveal)")
        if slant > 70:
            sys.exit("refused: seen along the wall. Find a photo from further to the front")
    else:
        shift = None
        print("NOTE  the angle of view is unknown without a focal length. What sticks out of the face or lies back is shifted")
    ppm = min(max(fine), 6000 / max(hi - lo))      # nothing is gained by more
    W, T = (np.ceil((hi - lo) * ppm)).astype(int)
    view = np.array([[ppm, 0, -lo[0] * ppm], [0, -ppm, hi[1] * ppm], [0, 0, 1]])
    out = cv2.warpPerspective(img, view @ back, (int(W), int(T)), flags=cv2.INTER_CUBIC, borderValue=(255, 0, 255))
    cv2.imwrite(a.out, out)
    write_json(os.path.splitext(a.out)[0] + ".json", {"image": [int(W), int(T)], "unit": unit, "px_per_m": ppm, "origin": lo.tolist(), "photo_to_face": (back / back[2, 2]).tolist(), "traced_from": os.path.basename(a.photo)})
    if unit == "m":
        print(f"      one pixel of the photo is {1000 / max(fine):.0f} to {1000 / min(fine):.0f} mm on the face" + (f"; the fit is {doubt:.1f} px off" if doubt is not None else ""))
    if ((q < 0) | (q > [w, h])).any():
        print("NOTE  part of the face lies outside the photo: pink in the picture")
    for p, m in zip(np.reshape(a.at, (-1, 2)), on(back, np.reshape(a.at, (-1, 2)))) if a.at else []:
        deep = shift(m) if shift else None
        print(f"AT    {p[0]:g}, {p[1]:g} -> {m[0]:.3f}, {m[1]:.3f}" + (f"   1 m deeper shifts {abs(deep[0]):.2f} {'right' if deep[0] > 0 else 'left'}, {abs(deep[1]):.2f} {'up' if deep[1] > 0 else 'down'}" if deep is not None else ""))
    print(f"RESULT {W} x {T} px, {hi[0] - lo[0]:.2f} x {hi[1] - lo[1]:.2f} {unit}, {ppm:.1f} px per {'m' if unit == 'm' else 'width'}")


main()
