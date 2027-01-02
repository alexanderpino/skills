#!/usr/bin/env python3
"""Read the colour of a material from a photo, instead of choosing a hex by eye.

usage: sample_colour.py sources.md p3 X Y W H [--white X Y W H]
  p3: the photo, by its id in sources.md; it must be on disk and no render. X Y W H: a box in pixels on an evenly lit, clean piece
  of the material, away from highlights and shadow. --white: a box on something that is white or grey in reality (paper, a wall,
  a grey card), to take the colour of the light out.
Prints the sRGB hex for the column base of materials.csv, and the words for its note:  sampled: p3 X Y W H; white: X Y W H
check_materials.py --final reads the same box again and compares. A photo is no measurement: exposure shifts how light it is, so
the lightness is yours to judge against a known material; the hue is what this protects.
Refuses a box that is blown out, black, or holds a pattern instead of one colour (then base is texture). Needs numpy, Pillow.
"""
import argparse, os, sys

import numpy as np

from common import picture_of, read_sources


def linear(c):
    c = np.asarray(c, float) / 255
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def srgb(l):
    l = np.clip(l, 0, 1)
    return np.where(l <= .0031308, l * 12.92, 1.055 * l ** (1 / 2.4) - .055) * 255


def lab(rgb):
    """CIE Lab (D65) of an sRGB colour, 0-255."""
    x, y, z = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]]) @ linear(rgb) / (.9505, 1, 1.089)
    f = lambda t: np.cbrt(t) if t > .008856 else 7.787 * t + 16 / 116
    return np.array([116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))])


def sample(path, box, white=None):
    """(sRGB colour, problem or "")"""
    from PIL import Image, ImageOps
    im = np.asarray(ImageOps.exif_transpose(Image.open(path)).convert("RGB"))

    def cut(b, what):
        x, y, w, h = (int(round(v)) for v in b)
        if w < 6 or h < 6 or x < 0 or y < 0 or x + w > im.shape[1] or y + h > im.shape[0]:
            sys.exit(f"{what} {x} {y} {w} {h} lies outside the picture ({im.shape[1]} x {im.shape[0]}) or is under 6 px")
        return im[y:y + h, x:x + w].reshape(-1, 3)
    px = cut(box, "box")
    mid = np.median(px, 0)
    why = ""
    if (px.max(1) >= 250).mean() > .1:
        why = "a tenth of the box is blown out: a highlight. Move it"
    elif mid.max() < 8:
        why = "the box is black: a shadow says nothing about the colour"
    elif np.percentile(np.abs(px.astype(float) - mid).sum(1), 90) > 90:      # why: sRGB steps over three channels; a grain or pattern, not one colour
        why = "the box holds a pattern or an edge, not one colour. A smaller box, or base is texture"
    lin = linear(mid)
    if white is not None:
        ref = linear(np.median(cut(white, "--white"), 0))
        if ref.min() < .02:
            sys.exit("--white is nearly black: choose something white or grey that is lit like the material")
        lin = lin * ref.mean() / ref
    return srgb(lin), why


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("sources"); ap.add_argument("photo"); ap.add_argument("box", type=float, nargs=4, metavar=("X", "Y", "W", "H"))
    ap.add_argument("--white", type=float, nargs=4, metavar=("X", "Y", "W", "H"))
    a = ap.parse_args()
    src, _ = read_sources(a.sources)
    path, why = picture_of(a.photo, src, os.path.dirname(os.path.abspath(a.sources)))
    if not path:
        sys.exit(f"refused: {why}")
    c, why = sample(path, a.box, a.white)
    if why:
        print("FAIL", why)
        return 1
    box = " ".join(f"{v:g}" for v in a.box)
    print(f"RESULT base #{''.join(f'{int(round(v)):02x}' for v in c)}   note:  sampled: {a.photo} {box}" + ("; white: " + " ".join(f"{v:g}" for v in a.white) if a.white else "") +
          ("" if a.white else "\nNOTE  no --white: the colour of the light is still in it. Is there something white or grey in the photo?"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
