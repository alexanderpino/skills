#!/usr/bin/env python3
"""Turn a flat artwork on a photo (mural, stained glass, sign, tiles, carved panel) into a straight texture.

usage: flatten_image.py photo.jpg out.png --corners X Y X Y X Y X Y --size W H [--px-per-m N] [--shape mask.png]
--corners  top left, top right, bottom right, bottom left on the photo, of a rectangle around the artwork
--size     real width and height of that rectangle in metres, from the measurement book
--px-per-m texture resolution; default is what the photo really holds, never more
--shape    writes this mask, drawn on the photo in white, as transparency (arched window, irregular mural)
Exit 1 when the corners are crossed, the photo is too small (under 200 px) or the size does not fit the picture.
Light, shadow and reflections on the photo stay in: remove them before use as base colour. Needs numpy, opencv.
"""
import argparse, sys

import cv2
import numpy as np

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
ap.add_argument("photo"); ap.add_argument("out")
ap.add_argument("--corners", type=float, nargs=8, required=True); ap.add_argument("--size", type=float, nargs=2, required=True)
ap.add_argument("--px-per-m", type=float); ap.add_argument("--shape")
a = ap.parse_args()
img = cv2.imread(a.photo)
if img is None:
    sys.exit("cannot read the photo")
c, (w, h) = np.array(a.corners, np.float32).reshape(4, 2), a.size
if not (w > 0 and h > 0):
    sys.exit("--size must be above zero")
if (c < 0).any() or (c > [img.shape[1], img.shape[0]]).any():
    sys.exit("refused: a corner lies outside the photo")
e = np.roll(c, -1, 0) - c
turn = e[:, 0] * np.roll(e, -1, 0)[:, 1] - e[:, 1] * np.roll(e, -1, 0)[:, 0]
if not (turn > 0).all():
    sys.exit("refused: corners must run top left, top right, bottom right, bottom left")
side = np.linalg.norm(e, axis=1)
across, up = (side[0] + side[2]) / 2, (side[1] + side[3]) / 2
if min(across, up) < 200:
    sys.exit(f"refused: the artwork is only {across:.0f} x {up:.0f} px on this photo. Find a larger one")
stretch = (across / up) / (w / h)
if not 1 / 2.5 < stretch < 2.5:
    sys.exit(f"refused: the picture is {across / up:.2f} times as wide as high, the size says {w / h:.2f}. Wrong size, corners or too slanted a view")
holds = max(across / w, up / h)
ppm = min(a.px_per_m or holds, holds)
if a.px_per_m and a.px_per_m > holds:
    print(f"NOTE  the photo holds {holds:.0f} px per metre, not {a.px_per_m:.0f}")
W, H = round(w * ppm), round(h * ppm)
M = cv2.getPerspectiveTransform(c, np.float32([[0, 0], [W, 0], [W, H], [0, H]]))
out = cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_AREA if ppm < holds else cv2.INTER_CUBIC)
if a.shape:
    m = cv2.imread(a.shape, 0)
    if m is None or m.shape != img.shape[:2]:
        sys.exit("--shape must have the size of the photo")
    out = np.dstack([out, cv2.warpPerspective(m, M, (W, H))])
cv2.imwrite(a.out, out)
print(f"RESULT {W} x {H} px for {w:g} x {h:g} m, {ppm:.0f} px per metre")
