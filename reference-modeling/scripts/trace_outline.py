#!/usr/bin/env python3
"""Trace a silhouette from an image into a curve in millimetres.

usage: trace_outline.py photo.png out_prefix (--mask m.png | --box x y w h) (--mm-per-px S | --plane plane.json)
                        [--epsilon 0.2] [--ref-nearer 15 --distance 1500]
--mask   white = subject, or a cut-out with transparency; from a segmentation model or a hand-placed polygon. Best quality.
--box    rough box around the subject; separated with GrabCut. Works on a calm background.
--plane  {"points":[[X_mm,Y_mm,px,py], ...]} 4+ points in the plane of the outline, for a perspective photo.
--ref-nearer  the thing that gave --mm-per-px lies so many mm nearer to the camera than the outline (a fretboard on a body: +15;
         behind it: a negative number), at --distance mm from the camera. What is nearer looks larger; this corrects the scale.
Openings (sound hole, pickup cavity, window) come out as separate curves in "holes".
Writes <prefix>.json (points and holes in mm, y up), .svg and _check.png. LOOK at _check.png. Needs numpy, opencv.
Exit 1 when the subject is cut off by the border (--allow-cut), falls apart in pieces (--largest) or the plane does not fit.
"""
import argparse, os, sys

import cv2
import numpy as np

from common import read_json, write_json

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("image"); ap.add_argument("prefix")
g = ap.add_mutually_exclusive_group(required=True)
g.add_argument("--mask"); g.add_argument("--box", type=int, nargs=4)
s = ap.add_mutually_exclusive_group(required=True)
s.add_argument("--mm-per-px", type=float); s.add_argument("--plane")
ap.add_argument("--epsilon", type=float, default=0.2, help="simplification tolerance in mm")
ap.add_argument("--min-px", type=int, default=500, help="refuse when the subject is smaller than this many pixels")
ap.add_argument("--min-hole-px", type=float, default=100, help="ignore openings with a smaller area")
ap.add_argument("--allow-cut", action="store_true"); ap.add_argument("--largest", action="store_true", help="trace only the largest piece")
ap.add_argument("--ref-nearer", type=float); ap.add_argument("--distance", type=float, help="camera to the outline, in mm")
a = ap.parse_args()
if a.ref_nearer is not None:
    if a.plane:
        sys.exit("--ref-nearer belongs to --mm-per-px; with --plane the points must lie in the plane of the outline")
    if a.distance is None:
        sys.exit("the distance decides: the scale is off by " + ", ".join(f"{100 * a.ref_nearer / d:.1f}% at {d / 1000:g} m" for d in (1000, 2000, 4000)) + ". Give --distance, or a known size in the plane of the outline")
    if a.distance <= abs(a.ref_nearer):
        sys.exit("--distance is from the camera to the outline, in mm")
    a.mm_per_px *= a.distance / (a.distance - a.ref_nearer)
    print(f"NOTE  scale corrected by {100 * (a.distance / (a.distance - a.ref_nearer) - 1):+.2f}% for the depth of the reference")

img = cv2.imread(a.image)
if img is None:
    sys.exit("cannot read image")
if a.mask:
    mask = cv2.imread(a.mask, cv2.IMREAD_UNCHANGED)
    if mask is not None and mask.dtype != np.uint8:
        mask = (mask / max(1, mask.max()) * 255).astype(np.uint8)
    if mask is not None and mask.ndim == 3:
        cut = mask.shape[2] == 4 and np.ptp(mask[..., 3]) > 0
        mask = mask[..., 3] if cut else cv2.cvtColor(mask[..., :3], cv2.COLOR_BGR2GRAY)
    if mask is None or mask.shape != img.shape[:2]:
        sys.exit("mask must match the image size")
    mask = (mask > 127).astype(np.uint8)
else:
    m = np.zeros(img.shape[:2], np.uint8)
    cv2.grabCut(img, m, tuple(a.box), np.zeros((1, 65)), np.zeros((1, 65)), 8, cv2.GC_INIT_WITH_RECT)
    mask = ((m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

# blur before contouring at the half level gives sub-pixel, stair-free edges
if not mask.any():
    sys.exit("nothing found")
up, pad = 4, 6
bx, by, bw, bh = cv2.boundingRect(mask)
if (bx < 1 or by < 1 or bx + bw > mask.shape[1] - 1 or by + bh > mask.shape[0] - 1) and not a.allow_cut:
    sys.exit("refused: the subject touches the image border, so it is cut off or the mask is wrong (--allow-cut to accept)")
part = cv2.copyMakeBorder(mask[by:by + bh, bx:bx + bw], pad, pad, pad, pad, cv2.BORDER_CONSTANT)
big = cv2.resize(cv2.GaussianBlur(part.astype(np.float32), (0, 0), 1.0), None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
cs, tree = cv2.findContours((big > 0.5).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
if not cs:
    sys.exit("nothing found")
to_px = lambda k: (k.reshape(-1, 2).astype(np.float64) + 0.5) / up - 0.5 + [bx - pad, by - pad]
outer = max((i for i in range(len(cs)) if tree[0][i][3] < 0), key=lambda i: cv2.contourArea(cs[i]))
px = to_px(cs[outer])
rest = [cv2.contourArea(c) for i, c in enumerate(cs) if tree[0][i][3] < 0 and i != outer]
if rest and max(rest) > 0.02 * cv2.contourArea(cs[outer]) and not a.largest:
    sys.exit("refused: the mask falls apart in several pieces. Fix the mask, trace each piece, or use --largest")
long_side = float(np.ptp(px, axis=0).max())
if long_side < a.min_px:
    sys.exit(f"refused: subject is only {long_side:.0f} px long (minimum {a.min_px}; --min-px. A small part, cover or button: trace_mark.py finds edges between the pixels, then fit_curve.py --symmetric), so one pixel is "
             f"{100 / long_side:.2f}% of its size. Find a larger image; enlarging this one adds no information")
hole_px = [to_px(c) for c, t in zip(cs, tree[0]) if t[3] == outer and cv2.contourArea(c) / up ** 2 >= a.min_hole_px]

if a.plane:
    P = np.array(read_json(a.plane)["points"], float)
    if len(P) < 4:
        sys.exit("plane needs 4+ points")
    H, _ = cv2.findHomography(P[:, 2:], P[:, :2])
    fit = np.linalg.norm(cv2.perspectiveTransform(P[None, :, 2:], H)[0] - P[:, :2], axis=1)
    to_mm = lambda q: cv2.perspectiveTransform(q[None], H)[0]
    note = "" if len(P) > 4 else " (4 points always fit: add one to test it)"
    print(f"plane fit: max error {fit.max():.2f} mm{note}")
    if fit.max() > 0.01 * np.ptp(P[:, :2], axis=0).max():
        sys.exit(f"refused: point {fit.argmax() + 1} does not fit the plane. Check its position and pixel")
    # squeeze of the plane at the subject's centre gives the viewing tilt
    q = px.mean(0)
    J = np.array([(cv2.perspectiveTransform((q + d)[None, None], H) - cv2.perspectiveTransform((q - d)[None, None], H))[0, 0] / 2
                  for d in np.eye(2)])
    sv = np.linalg.svd(J, compute_uv=False)
    tilt = float(np.degrees(np.arccos(sv[1] / sv[0])))
    print(f"viewing tilt about {tilt:.0f} degrees")
    if tilt > 10:
        print(f"WARN sides become visible: a part D thick shifts the outline by up to {np.tan(np.radians(tilt)):.2f} x D. "
              "Use a straighter photo, or a mask of the front face only")
else:
    to_mm = lambda q: q * [a.mm_per_px, -a.mm_per_px]
simple = lambda q: cv2.approxPolyDP(to_mm(q).astype(np.float32)[:, None], a.epsilon, True)[:, 0].astype(float)
curve, holes = simple(px), [simple(q) for q in hole_px]
lo, hi = curve.min(0), curve.max(0)
write_json(a.prefix + ".json", {"unit": "mm", "closed": True, "traced_from": os.path.basename(a.image), "points": np.round(curve, 3).tolist(),
           "holes": [np.round(q, 3).tolist() for q in holes]})
path = " ".join("M" + " L".join(f"{x - lo[0]:.3f},{hi[1] - y:.3f}" for x, y in q) + " Z" for q in [curve, *holes])
W, Hh = hi - lo
with open(a.prefix + ".svg", "w", encoding="utf-8") as f_:
    f_.write(
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.3f}mm" height="{Hh:.3f}mm" viewBox="0 0 {W:.3f} {Hh:.3f}">'
    f'<path d="{path}" fill="none" stroke="black" stroke-width="0.3"/></svg>')
chk = img.copy()
lines_ = [np.round(q * 16).astype(np.int32) for q in [px, *hole_px]]
cv2.polylines(chk, lines_, True, (255, 255, 0), 3, cv2.LINE_AA, 4)      # two colours: red alone is lost on a red subject
cv2.polylines(chk, lines_, True, (0, 0, 255), 1, cv2.LINE_AA, 4)
cv2.imwrite(a.prefix + "_check.png", chk)
print(f"RESULT {len(curve)} points, {W:.1f} x {Hh:.1f} mm, {len(holes)} openings")
