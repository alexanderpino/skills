#!/usr/bin/env python3
"""Pull a traced outline onto known dimensions: the dimensions decide the size, the trace only the shape between them.

usage: fit_outline.py traced.json fitted.json --length MM [--span POS=MM ...] [--axis x|y] [--max-pct 3]
                      [--check POS=MM ...] [--check-pct 1]
--length  known overall size along the axis (guitar: body length)
--span    known size across, at POS mm from the low end of the axis; repeat for each one
          (guitar: lower bout, waist, upper bout)
--check   a known size across that is NOT used for the fit: does the result predict it? Keep one back when there are three or more
Between spans the correction runs smoothly. Exit 1 when a correction exceeds --max-pct: then the trace, the
scale or the dimension is wrong, and stretching would hide that. Needs numpy, scipy.
"""
import argparse, re, sys

import numpy as np
from scipy.interpolate import PchipInterpolator

from common import read_json, write_json


def across(c, pos):
    """Lowest and highest crossing of a closed curve at pos along the axis."""
    a, b = c, np.roll(c, -1, axis=0)
    hit = (a[:, 0] <= pos) != (b[:, 0] <= pos)
    if not hit.any():
        sys.exit(f"span position {pos:g} lies outside the outline")
    a, b = a[hit], b[hit]
    v = a[:, 1] + (pos - a[:, 0]) / (b[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    return v.min(), v.max()


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("traced"); ap.add_argument("out")
ap.add_argument("--length", type=float, required=True)
ap.add_argument("--span", action="append", default=[])
ap.add_argument("--check", action="append", default=[]); ap.add_argument("--check-pct", type=float, default=1.0)
ap.add_argument("--axis", choices="xy", default="x")
ap.add_argument("--max-pct", type=float, default=3.0)
a = ap.parse_args()
if not (np.isfinite(a.length) and a.length > 0):
    sys.exit("--length must be above zero")
if any(not re.fullmatch(r"[\d.]+=[\d.]+", s) for s in [*a.span, *a.check]):
    sys.exit("write each span as POS=MM with decimal points, such as 90=320.5")
d = read_json(a.traced)
order = [0, 1] if a.axis == "x" else [1, 0]
curves = [np.array(c, float)[:, order] for c in [d["points"], *d.get("holes", [])]]
# extra points, so that long straight pieces can follow the correction
curves = [np.concatenate([p + (q - p) * np.linspace(0, 1, max(1, int(np.ceil(np.linalg.norm(q - p) / 2))), endpoint=False)[:, None]
                          for p, q in zip(c, np.roll(c, -1, axis=0))]) for c in curves]
low, got = curves[0][:, 0].min(), np.ptp(curves[0][:, 0])
k = a.length / got
report = [("length", got, a.length)]
for c in curves:
    c[:, 0] = (c[:, 0] - low) * k
mid = (curves[0][:, 1].min() + curves[0][:, 1].max()) / 2
pos, fac = [], []
for s in sorted(a.span, key=lambda t: float(t.split("=")[0])):
    p, want = map(float, s.split("="))
    if not (np.isfinite(p) and np.isfinite(want) and want > 0):
        sys.exit(f"span {s}: both numbers must be real and the size above zero")
    lo, hi = across(curves[0], p)
    pos.append(p); fac.append(want / (hi - lo)); report.append((f"span at {p:g}", hi - lo, want))
if len(pos) > 1:
    f = PchipInterpolator(pos, fac)
    factor = lambda x: f(np.clip(x, pos[0], pos[-1]))
else:
    factor = lambda x: np.full(len(x), fac[0] if fac else k)
for c in curves:
    c[:, 1] = mid + (c[:, 1] - mid) * factor(c[:, 0])
worst = 0
for name, g, w in report:
    pct = 100 * (w / g - 1)
    worst = max(worst, abs(pct))
    print(f"{name:14s} traced {g:8.2f} mm, known {w:8.2f} mm, corrected {pct:+.2f}%")
if worst > a.max_pct:
    print(f"RESULT refused: correction {worst:.1f}% exceeds {a.max_pct:g}%. Check trace, scale and source")
    sys.exit(1)
missed = 0
for s in a.check:
    p, want = map(float, s.split("="))
    lo, hi = across(curves[0], p)
    off = 100 * ((hi - lo) / want - 1)
    missed += abs(off) > a.check_pct
    print(f"{'FAIL' if abs(off) > a.check_pct else 'ok  '} kept back at {p:g}: predicted {hi - lo:.2f} mm, known {want:.2f} mm, {off:+.2f}%")
if missed:
    print("RESULT refused: a size that was kept back does not come out. A span at the wrong position, a tilted photo, or another variant")
    sys.exit(1)
if len(a.span) > 2 and not a.check:
    print("NOTE  every known size was used, so nothing tests the result. Keep one back with --check")
out = [np.round(c[:, order], 3).tolist() for c in curves]
write_json(a.out, {**d, "points": out[0], "holes": out[1:], "fitted_to": {"length": a.length, "spans": a.span}})
print(f"RESULT fitted, largest correction {worst:.2f}%")
