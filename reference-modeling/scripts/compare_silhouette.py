#!/usr/bin/env python3
"""Measure how a rendered silhouette differs from the source silhouette.

usage: compare_silhouette.py source_mask.png render.png [--mm-per-px S] [--max PX | --max-pct P] [--crop X Y W H] [--ignore i.png]
Same camera and size. A render with transparency uses its alpha; otherwise white = subject.
--crop compares one component; --max-pct sets the limit as a percentage of that component's longest side.
--ignore: white where something stands in front of the subject on the photo (scaffolding, leaves); not compared.
Reports size and direction of the worst differences per region. Needs numpy, opencv.
"""
import argparse, sys

import cv2
import numpy as np


def load(path):
    i = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if i is None:
        sys.exit("cannot read " + path)
    if i.ndim == 3:
        cut = i.shape[2] == 4 and np.ptp(i[..., 3]) > 0
        i = i[..., 3] if cut else cv2.cvtColor(i[..., :3], cv2.COLOR_BGR2GRAY)
    return (i > 127).astype(np.uint8)


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("source"); ap.add_argument("render")
ap.add_argument("--mm-per-px", type=float); ap.add_argument("--max", type=float, default=3.0)
ap.add_argument("--max-pct", type=float); ap.add_argument("--crop", type=int, nargs=4); ap.add_argument("--ignore")
a = ap.parse_args()
s, r = load(a.source), load(a.render)
if s.shape != r.shape:
    sys.exit("sizes differ")
if a.ignore:
    skip = load(a.ignore)
    if skip.shape != s.shape:
        sys.exit("--ignore must have the size of the images")
    s[skip > 0] = r[skip > 0] = 0
if a.crop:
    x, y, w, h = a.crop
    s, r = s[y:y + h, x:x + w], r[y:y + h, x:x + w]
if not s.any() or not r.any():
    sys.exit("empty silhouette")
if s.all() or r.all():
    sys.exit("silhouette fills the whole image: render with a transparent film, or make a mask")
iou = (s & r).sum() / (s | r).sum()
# signed distance to the source edge, sampled on the render edge, and the reverse for missing parts
sd = lambda m: cv2.distanceTransform(1 - m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) - np.maximum(cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) - 1, 0)
edge = lambda m: np.argwhere(m & (1 - cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3)))))
er, es = edge(r), edge(s)
d = np.r_[sd(s)[er[:, 0], er[:, 1]], -sd(r)[es[:, 0], es[:, 1]]]
at = np.r_[er, es]
y0, x0 = es.min(0); y1, x1 = es.max(0) + 1
if a.max_pct:
    a.max = max(1.5, a.max_pct / 100 * max(y1 - y0, x1 - x0))   # below 1.5 px is pixel noise
unit = lambda v: f"{abs(v):.1f} px" + (f" ({abs(v) * a.mm_per_px:.1f} mm)" if a.mm_per_px else "")
print("region (row, column of a 4x4 grid over the source, from top left)")
rows = []
gy = np.clip((at[:, 0] - y0) * 4 // (y1 - y0), 0, 3); gx = np.clip((at[:, 1] - x0) * 4 // (x1 - x0), 0, 3)
for i in range(4):
    for j in range(4):
        v = d[(gy == i) & (gx == j)]
        if len(v):
            rows.append((v[np.abs(v).argmax()], i + 1, j + 1))
for v, i, j in sorted(rows, key=lambda t: -abs(t[0])):
    if abs(v) > a.max:
        print(f"  {i},{j}: model {'too large' if v > 0 else 'too small'} by {unit(v)}")
worst = np.abs(d).max()
print(f"RESULT IoU {iou:.4f}, mean {unit(np.abs(d).mean())}, worst {unit(worst)}")
sys.exit(0 if worst <= a.max else 1)
