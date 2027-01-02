#!/usr/bin/env python3
"""Overlay a render on its source image: source in grey, render edges in red.

usage: overlay.py source.png render.png out.png   (needs Pillow; same camera and aspect ratio)
"""
import sys

from PIL import Image, ImageFilter, ImageOps

if len(sys.argv) != 4:
    sys.exit(__doc__)
src = ImageOps.exif_transpose(Image.open(sys.argv[1])).convert("RGB")
ren = Image.open(sys.argv[2]).convert("RGBA")
if abs(src.width / src.height - ren.width / ren.height) > 0.01:
    sys.exit("aspect ratios differ: render with the source camera first")
ren = ren.resize(src.size)
flat = Image.alpha_composite(Image.new("RGBA", src.size, "white"), ren).convert("L")
edges = flat.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 30 else 0)
w, h = src.size
border = Image.new("L", src.size, 0)
border.paste(edges.crop((2, 2, w - 2, h - 2)), (2, 2))
base = ImageOps.grayscale(src).convert("RGB")
base.paste((255, 0, 0), mask=border)
base.save(sys.argv[3])
