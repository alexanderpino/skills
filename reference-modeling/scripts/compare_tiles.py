#!/usr/bin/env python3
"""Compare photo and render tile by tile, so that small deviations are not lost in the whole.

compare_tiles.py photo.png render.png out_prefix --mask photo_mask.png [--ignore i.png] [--tiles 8] [--crop X Y W H] [--top 12]
Same camera and size, render with a transparent film. --mask: the subject on the PHOTO in white, so that a part missing
from the render is seen too. --ignore: white where something stands in front of it on the photo. For each tile:
  match    how well shapes and lines agree, 1 = same      shift   where the lines of the photo lie, relative to the render, in px
  detail   fine texture of the render against the photo: 0.5 = half as much (too smooth), 2 = twice as much (too busy)
  colour   colour difference left after evening out exposure and white balance of the whole picture
Writes <prefix>.csv with every tile, worst first, and <prefix>_sheet_N.png: photo, render and mix of the worst tiles, enlarged.
The numbers only decide where to look: light, shadow and dirt in the photo count too, so nearly every tile differs, also of a
good model. Tiles on a sheet have sheet > 0.
"""
import argparse, csv, sys

import cv2
import numpy as np



COLS = "tile,x,y,w,h,match,shift_x,shift_y,detail,colour,sheet".split(",")


def lines(gray):
    g = cv2.GaussianBlur(gray, (0, 0), 1.0)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("photo"); ap.add_argument("render"); ap.add_argument("prefix")
    ap.add_argument("--tiles", type=int, default=8, help="tiles along the longest side of the subject")
    ap.add_argument("--crop", type=int, nargs=4); ap.add_argument("--top", type=int, default=12); ap.add_argument("--mask", required=True); ap.add_argument("--ignore")
    a = ap.parse_args()
    photo, ren = cv2.imread(a.photo), cv2.imread(a.render, cv2.IMREAD_UNCHANGED)
    if photo is None or ren is None:
        sys.exit("cannot read the images")
    if photo.shape[:2] != ren.shape[:2]:
        sys.exit("sizes differ: render with the camera and size of the photo")
    if ren.dtype != np.uint8:
        ren = (ren / np.iinfo(ren.dtype).max * 255).astype(np.uint8)
    if ren.ndim == 2:
        ren = cv2.cvtColor(ren, cv2.COLOR_GRAY2BGR)
    want = cv2.imread(a.mask, 0)
    skip = cv2.imread(a.ignore, 0) if a.ignore else np.zeros(photo.shape[:2], np.uint8)
    if want is None or skip is None or want.shape != photo.shape[:2] or skip.shape != photo.shape[:2]:
        sys.exit("masks must match the image size")
    if ren.shape[2] == 4:
        there = ren[..., 3] > 127
    else:
        print("WARN render has no transparent film: its background counts as model")
        there = np.ones(photo.shape[:2], bool)
    want = want > 127
    mask = ((want | (there if ren.shape[2] == 4 else False)) & (skip <= 127)).astype(np.uint8)
    # where the render has nothing, show flat magenta: a missing part must stand out
    ren = np.where(there[..., None], ren[..., :3], np.array([255, 0, 255], np.uint8))
    if a.crop:
        x, y, w, h = a.crop
        photo, ren, mask, want, there = (i[y:y + h, x:x + w] for i in (photo, ren, mask, want, there))
    else:
        x = y = 0
    if not mask.any():
        sys.exit("no subject in this area")
    bx, by, bw, bh = cv2.boundingRect(mask)
    size = max(24, int(np.ceil(max(bw, bh) / a.tiles)))
    if max(bw, bh) < 24 * a.tiles:
        print(f"WARN only {max(bw, bh)} px long: larger images or a --crop show more")
    # the photo behind the subject is not part of the comparison
    ren = np.where(mask[..., None] > 0, ren, photo)
    lab = [cv2.cvtColor(i.astype(np.float32) / 255, cv2.COLOR_BGR2LAB) for i in (photo, ren)]
    on = mask > 0
    both = on & want & there
    if not both.any():
        sys.exit("photo and render have no subject in common here: check the camera")
    even = np.median(lab[0][both], 0) - np.median(lab[1][both], 0)
    fine = [np.abs(l[..., 0] - cv2.GaussianBlur(l[..., 0], (0, 0), 2.5)) for l in lab]
    grad = [lines(l[..., 0]) for l in lab]
    pad = max(6, size // 6)
    wide = cv2.copyMakeBorder(grad[0], pad, pad, pad, pad, cv2.BORDER_REFLECT)
    found = []
    for j, ty in enumerate(range(by, by + bh, size)):
        for i, tx in enumerate(range(bx, bx + bw, size)):
            x0, y0 = min(tx, max(0, mask.shape[1] - size)), min(ty, max(0, mask.shape[0] - size))
            box = np.s_[y0:y0 + size, x0:x0 + size]
            m = on[box]
            if m.mean() < 0.15:
                continue
            piece = grad[1][box]
            match, sx, sy = 1.0, 0, 0
            if piece.std() > 0.3 or grad[0][box].std() > 0.3:
                area = wide[y0:y0 + piece.shape[0] + 2 * pad, x0:x0 + piece.shape[1] + 2 * pad]
                score = cv2.matchTemplate(area, piece, cv2.TM_CCOEFF_NORMED) if piece.std() > 1e-3 else np.zeros((2 * pad + 1,) * 2)
                score = np.nan_to_num(score, nan=0, posinf=0, neginf=0)
                _, best, _, (px, py) = cv2.minMaxLoc(score)
                match = float(score[pad, pad])
                if best > 0.35 and best - match > 0.05:      # a clearly better place nearby
                    sx, sy = px - pad, py - pad
            detail = float((fine[1][box][m].mean() + 0.05) / (fine[0][box][m].mean() + 0.05))
            colour = float(np.linalg.norm(lab[0][box][m].mean(0) - lab[1][box][m].mean(0) - even))
            rank = (1 - max(match, 0)) + 0.35 * abs(np.log2(detail)) + colour / 20 + 0.1 * min(np.hypot(sx, sy), 10)
            found.append((rank, f"r{j + 1}c{i + 1}", x0, y0, piece.shape[1], piece.shape[0], match, sx, sy, detail, colour))
    found.sort(reverse=True)
    cell, per = 300, 6
    with open(a.prefix + ".csv", "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(COLS)
        for k, (_, name, tx, ty, tw, th, match, sx, sy, detail, colour) in enumerate(found):
            out.writerow([name, tx + x, ty + y, tw, th, f"{match:.2f}", sx, sy, f"{detail:.2f}", f"{colour:.1f}", k // per + 1 if k < a.top else 0, "", ""])
    for n in range(0, min(a.top, len(found)), per):
        strips = []
        for _, name, tx, ty, tw, th, match, sx, sy, detail, colour in found[n:n + per]:
            e = size // 4       # some surroundings, to recognise the place
            box = np.s_[max(0, ty - e):ty + th + e, max(0, tx - e):tx + tw + e]
            pair = [photo[box], ren[box], cv2.addWeighted(photo[box], .5, ren[box], .5, 0)]
            pair = [cv2.resize(p, (cell, cell), interpolation=cv2.INTER_CUBIC) for p in pair]
            bar = np.full((26, 3 * cell, 3), 255, np.uint8)
            cv2.putText(bar, f"{name}  photo | render | mix   match {match:.2f}  shift {sx},{sy}  detail {detail:.2f}  colour {colour:.0f}",
                        (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
            strips.append(np.vstack([bar, np.hstack(pair)]))
        cv2.imwrite(f"{a.prefix}_sheet_{n // per + 1}.png", np.vstack(strips))
    for _, name, tx, ty, tw, th, match, sx, sy, detail, colour in found[:a.top]:
        gone = 1 - (there | ~on)[ty:ty + th, tx:tx + tw].mean()
        say = ["MISSING in the render"] if gone > 0.3 else [f"lines lie {sx:+d},{sy:+d} px away"] if sx or sy else []
        say += ["shapes differ"] if match < 0.3 and not say else []
        say += ["too smooth"] if detail < 0.6 else ["too busy"] if detail > 1.7 else []
        say += ["colour differs"] if colour > 8 else []
        print(f"{name:7s} match {match:5.2f}  detail {detail:4.2f}  colour {colour:4.1f}  {', '.join(say)}")
    print(f"RESULT {len(found)} tiles of {size} px; look at {a.prefix}_sheet_*.png")
    return 0


sys.exit(main())
