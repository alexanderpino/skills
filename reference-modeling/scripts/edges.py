#!/usr/bin/env python3
"""Measure edges on a photo, and compare the edges of the model with it. A help for measuring, never a source of shape.

edges.py snap photo.png probes.json out_prefix
    You point, the script measures. A probe is a line across ONE thing you have recognised, starting and ending just
    outside it: {"probes":[{"id":"slit","what":"window slit, 2nd from top","a":[x,y],"b":[x,y],"ref":"tower"}, ...]}
    It finds the two outer edges to a fraction of a pixel, and gives the size relative to the probe named in ref.
    An edge where only the brightness changes can be the border of a shadow. Then the size is withheld until the probe
    says why it is not: "not_shadow": "same slit in the photo of 2019, taken in other light".
    Look at <prefix>.png: every probe enlarged, with the edges found.
edges.py compare photo.png lines.npz [--reach 40] [--top 12]
    lines.npz from model_lines.py. Two lists: objects that are measurably too wide, narrow, high, low or out of place;
    and objects where the script has no answer (maybe a shadow, several edges, nothing there). It does not see things
    that are on the photo but not in the model: compare_tiles.py does.
Exit 1 when something was withheld or refused, or when the camera is off as a whole.
"""
import argparse, sys

import cv2
import numpy as np

from common import read_json, write_json


def linear(img):
    v = img[..., ::-1].astype(np.float32) / 255
    return np.where(v <= .04045, v / 12.92, ((v + .055) / 1.055) ** 2.4)


def only_light(p, q):
    """Can the step between two linear RGB colours be sun and shade on one surface?"""
    p, q = np.asarray(p, float) + .004, np.asarray(q, float) + .004
    r = np.log(np.maximum(p, q) / np.minimum(p, q)) * np.where(p > q, 1, -1)
    if r.mean() < 0:
        r = -r
    # deep black beside a lit surface: an opening or a dark object, daylight shade is never that dark
    if min(p.mean(), q.mean()) < .024 and r.mean() > np.log(5):
        return False
    # shade is darker in all three colours, by about the same factor, blue losing least
    return r.min() > 0 and r.max() - r.min() < 0.3 + 0.35 * r.mean() and r[0] >= r[2] - .12


def snap(a):
    img = cv2.imread(a.photo)
    if img is None:
        sys.exit("cannot read the photo")
    probes = read_json(a.probes)["probes"]
    lab = cv2.cvtColor(img.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    lin, out, held, strips = linear(img), {}, 0, []
    for p in probes:
        A, B = np.array(p["a"], float), np.array(p["b"], float)
        L = float(np.linalg.norm(B - A))
        res = out[p["id"]] = {"what": p.get("what", ""), "problem": None}
        if not p.get("what"):
            res["problem"] = "say in 'what' which thing this is"
        elif L < 8:
            res["problem"] = "probe shorter than 8 px: use a larger image"
        elif min(A.min(), B.min()) < 0 or max(A[0], B[0]) > img.shape[1] - 1 or max(A[1], B[1]) > img.shape[0] - 1:
            res["problem"] = "probe leaves the image"
        if res["problem"]:
            continue
        u = (B - A) / L
        n = np.array([-u[1], u[0]])
        band = np.arange(-(k := int(p.get("band", max(2, min(6, round(L / 8)))))), k + 1)
        t = np.arange(0, L, .25)
        P = A + t[:, None, None] * u + band[None, :, None] * n
        take = lambda src: cv2.remap(src, P[..., 0].astype(np.float32), P[..., 1].astype(np.float32), cv2.INTER_LINEAR)
        prof = cv2.GaussianBlur(take(lab).mean(1), (1, 25), 0, sigmaY=3.2)
        g = np.linalg.norm(np.gradient(prof, .25, axis=0), axis=1)
        top = [i for i in range(2, len(g) - 2) if g[i] >= g[i - 1] and g[i] > g[i + 1]]
        strong = [i for i in top if g[i] > max(1.0, .3 * g.max())]
        if len(strong) < 2 or t[strong[-1]] - t[strong[0]] < 2:
            res["problem"] = "no two clear edges on this line"
            continue
        i, j = strong[0], strong[-1]        # the outermost ones; what lies between belongs to the thing
        if t[i] > .45 * L or L - t[j] > .45 * L:
            res["problem"] = "an edge lies far from the end of the probe: start and end just outside the thing"
        # a second edge close to an outer one: the probe may reach into what lies behind the thing
        near = max(3.0, .12 * (t[j] - t[i]))
        for end, one in (("first", i), ("second", j)):
            if any(k != one and abs(t[k] - t[one]) < near and g[k] > .5 * g[one] for k in strong):
                res["problem"] = f"two edges close together at the {end} end: which one is it? Let the probe start between them"

        def fine(i):
            y = g[i - 1:i + 2]
            return t[i] + .25 * .5 * (y[0] - y[2]) / (y[0] - 2 * y[1] + y[2] - 1e-9)
        e1, e2 = fine(i), fine(j)
        rgb = take(lin).mean(1)
        at = lambda s: rgb[int(np.clip(s / .25, 0, len(rgb) - 1))]
        gapw = min(2.5, (e2 - e1) / 3)
        light = [only_light(at(e - gapw), at(e + gapw)) for e in (e1, e2)]
        size = e2 - e1
        res.update(size_px=round(float(size), 2), about=round(float(max(.3, .02 * size)), 2), edges=[(A + e * u).round(2).tolist() for e in (e1, e2)],
                   maybe_shadow=[n for n, l in zip(("first", "second"), light) if l])
        if any(light) and not p.get("not_shadow") and not res["problem"]:
            res["problem"] = f"{' and '.join(res['maybe_shadow'])} edge can be a shadow: only the brightness changes. Look, then say why not in not_shadow"
        # enlarged picture
        c, half = (A + B) / 2, L * .75 + 6
        x0, y0 = (np.maximum(0, c - half)).astype(int); x1, y1 = (c + half).astype(int)
        crop = img[y0:y1, x0:x1]
        z = 320 / max(crop.shape[:2])
        big = cv2.resize(crop, None, fx=z, fy=z, interpolation=cv2.INTER_CUBIC)
        for e, l in zip((e1, e2), light):
            m = [(((A + e * u + s * n * max(4, L / 6)) - (x0, y0) + .5) * z).astype(int).tolist() for s in (-1, 1)]
            cv2.line(big, m[0], m[1], (0, 165, 255) if l else (0, 255, 0), 2, cv2.LINE_AA)
        big = cv2.copyMakeBorder(big, 0, 320 - big.shape[0] if big.shape[0] < 320 else 0, 0, 320 - big.shape[1] if big.shape[1] < 320 else 0, cv2.BORDER_CONSTANT)
        bar = np.full((24, 320, 3), 255, np.uint8)
        cv2.putText(bar, f"{p['id']}  {size:.1f} px  orange = maybe shadow", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, .42, (0, 0, 0), 1, cv2.LINE_AA)
        strips.append(np.vstack([bar, big[:320, :320]]))
    for p in probes:
        r = out[p["id"]]
        if r["problem"]:
            held += 1
            for k in ("size_px", "about", "edges"):
                r.pop(k, None)
            print(f"{p['id']:14s} WITHHELD  {r['problem']}")
            continue
        text = f"{p['id']:14s} {r['size_px']:7.2f} px +/- {r['about']}"
        ref = out.get(p.get("ref"))
        if p.get("ref"):
            if ref and ref.get("size_px") and not ref["problem"]:
                r["ratio"] = round(r["size_px"] / ref["size_px"], 4)
                text += f"   {r['ratio']:.3f} x {p['ref']}"
            else:
                text += f"   NO RATIO: {p['ref']} was withheld, solve that one first"
        print(text + (f"   not a shadow: {p['not_shadow']}" if r["maybe_shadow"] else ""))
    write_json(a.prefix + ".json", out, indent=1)
    if strips:
        while len(strips) % 4:
            strips.append(np.full_like(strips[0], 255))
        cv2.imwrite(a.prefix + ".png", np.vstack([np.hstack(strips[k:k + 4]) for k in range(0, len(strips), 4)]))
    print(f"RESULT {len(probes) - held} measured, {held} withheld; look at {a.prefix}.png before using a number")
    return 1 if held else 0


def compare(a):
    img, d = cv2.imread(a.photo), np.load(a.lines)
    if img is None or [img.shape[1], img.shape[0]] != d["image"].tolist():
        sys.exit("photo and camera do not have the same size")
    owner, names, step = d["owner"], d["names"], float(d["step"])
    lab = cv2.GaussianBlur(cv2.cvtColor(img.astype(np.float32) / 255, cv2.COLOR_BGR2LAB), (0, 0), max(1.0, .5 * step))
    gx, gy = (cv2.Sobel(lab, cv2.CV_32F, *k) for k in ((1, 0), (0, 1)))
    # per direction: strength relative to the surroundings, so that sunny and shaded parts count alike
    norm = []
    for g in (gx, gy):
        s = np.linalg.norm(g, axis=2)
        norm.append(s / (s + 1.5 * cv2.blur(s, (61, 61)) + 1))
    rows, look = [], []
    lin = linear(cv2.GaussianBlur(img, (0, 0), 1.2))
    H, W = img.shape[:2]
    for k in range(1, len(names)):
        y, x = np.nonzero(owner == k)
        if len(x) < 12:
            continue
        only = (owner == k).astype(np.float32)
        sx = cv2.GaussianBlur(cv2.Sobel(only, cv2.CV_32F, 1, 0) ** 2, (0, 0), 2)[y, x]
        sy = cv2.GaussianBlur(cv2.Sobel(only, cv2.CV_32F, 0, 1) ** 2, (0, 0), 2)[y, x]
        px, py = (x + .5) * step + d["corner"][0], (y + .5) * step + d["corner"][1]
        cx, cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2
        sides = {"left": (sx > 2 * sy) & (x < cx), "right": (sx > 2 * sy) & (x > cx), "top": (sy > 2 * sx) & (y < cy), "bottom": (sy > 2 * sx) & (y > cy)}
        found, plain = {}, []
        for side, m in sides.items():
            size = (np.ptp(x) if side in ("left", "right") else np.ptp(y)) * step
            reach = int(np.clip(max(.15 * size, min(.45 * size, 14)), 8, a.reach))
            if m.sum() < 10:
                continue
            # only the outermost line of this side
            v = (x if side in ("left", "right") else y)[m]
            edge = v.min() if side in ("left", "top") else v.max()
            q = np.abs(v - edge) <= max(4, .12 * (np.ptp(x) if side in ("left", "right") else np.ptp(y)))
            X, Y = px[m][q], py[m][q]
            if len(X) < 8:
                continue
            across = side in ("left", "right")
            field = norm[0] if across else norm[1]

            def beside(s, g=4 + step):
                """Colour difference across the edge, at shift s."""
                at = lambda e: np.median(lab[np.clip(Y + (0 if across else s + e), 0, H - 1).astype(int), np.clip(X + (s + e if across else 0), 0, W - 1).astype(int)], 0)
                return float(np.linalg.norm(at(-g) - at(g)))
            shifts = np.arange(-reach, reach + .5, .5)
            sc = np.array([cv2.remap(field, (X + (s if across else 0) - .5).astype(np.float32)[None], (Y + (0 if across else s) - .5).astype(np.float32)[None],
                                     cv2.INTER_LINEAR, borderValue=0).mean() for s in shifts])
            best = sc.max()
            i = min(np.nonzero(sc > .95 * best)[0], key=lambda i: abs(shifts[i]))
            clear = best - np.median(sc)
            rival = sc[np.abs(shifts - shifts[i]) > 3].max(initial=0)
            # an edge where the model says it should be wins from a stronger one elsewhere: that is often a shadow
            near = np.nonzero(np.abs(shifts) <= 2)[0]
            n = near[sc[near].argmax()]
            if sc[n] - np.median(sc) > .4 * clear and 0 < n < len(sc) - 1 and sc[n] >= max(sc[n - 1], sc[n + 1]):
                found[side] = float(shifts[n])
                plain.append(beside(shifts[n]))
                continue
            if clear < .1:
                look.append((str(names[k]), side, "no edge there"))
            elif abs(shifts[i]) > .9 * reach:
                look.append((str(names[k]), side, "no edge nearby, it may lie further away"))
            elif rival < .9 * best:
                s, g = shifts[i], 3 + step
                at = lambda e: np.median(lin[np.clip(Y + (0 if across else s + e), 0, H - 1).astype(int), np.clip(X + (s + e if across else 0), 0, W - 1).astype(int)], 0)
                if only_light(at(-g), at(g)):
                    look += [(str(names[k]), side, "maybe a shadow")] if abs(s) >= 4 else []
                else:
                    found[side] = float(s)
                    plain.append(beside(s))
            else:
                look.append((str(names[k]), side, "several edges"))
        if found and max(plain) < 6:      # the same surface on both sides: a joint, not the border of an object
            look.append((str(names[k]), "whole object", "only joints or texture there, probably not on the photo at this place"))
        elif found:
            rows.append((str(names[k]), found, np.ptp(x) * step, np.ptp(y) * step))
    if not rows:
        print("RESULT no usable edges: the photo is too blurred, or the camera is wrong")
        return 1
    every = {ax: [v for _, f, *_ in rows for s, v in f.items() if s in ax] for ax in (("left", "right"), ("top", "bottom"))}
    off = [float(np.median(v)) if len(v) >= 6 else 0.0 for v in every.values()]
    if max(map(abs, off)) > 2:
        print(f"RESULT the whole model lies {off[0]:+.1f}, {off[1]:+.1f} px off. Correct the camera first; single objects say nothing yet")
        return 1

    def verdict(f, w, h):
        say = []
        for lo, hi, size, big, small in (("left", "right", w, "wide", "narrow"), ("top", "bottom", h, "high", "low")):
            if lo in f and hi in f:
                grow, move = f[hi] - f[lo], (f[hi] + f[lo]) / 2
                if abs(grow) >= 4 and abs(grow) > .02 * size:
                    say.append((abs(grow), f"{abs(grow):.0f} px too {small if grow > 0 else big} ({100 * abs(grow) / max(size, 1):.0f}%)"))
                if abs(move) >= 4:
                    say.append((abs(move), f"should move {move:+.0f} px {'sideways' if lo == 'left' else 'vertically'}"))
            else:
                say += [(abs(f[s]), f"{s} edge lies {f[s]:+.0f} px away on the photo") for s in (lo, hi) if s in f and abs(f[s]) >= 4]
        return say
    # only the largest fault per object: the smaller ones usually follow from it
    said = sorted(((max(s)[0], n, max(s)[1]) for n, f, w, h in rows if (s := verdict(f, w, h))), reverse=True)
    for _, n, t in said[:a.top]:
        print(f"{n:24s} {t}")
    if len(said) > a.top:
        print(f"... and {len(said) - a.top} smaller ones; fix these first")
    unsure = {}
    for n, side, why in look:
        unsure.setdefault(n, {}).setdefault(why, []).append(side)
    if unsure:
        print("LOOK YOURSELF, no answer from the script:")
        for n, w in sorted(unsure.items(), key=lambda t: -sum(map(len, t[1].values())))[:a.top]:
            print(f"  {n:22s} " + "; ".join(f"{', '.join(v)}: {k}" for k, v in w.items()))
    print(f"RESULT {len(rows)} objects compared, {len(said)} measurably different. No finding is no proof that the rest is right. Look at each place before changing the model")
    return 0


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = ap.add_subparsers(dest="cmd", required=True)
s = sub.add_parser("snap", allow_abbrev=False)
for n in ("photo", "probes", "prefix"):
    s.add_argument(n)
c = sub.add_parser("compare", allow_abbrev=False)
c.add_argument("photo"); c.add_argument("lines"); c.add_argument("--reach", type=int, default=40); c.add_argument("--top", type=int, default=12)
a = ap.parse_args()
sys.exit(snap(a) if a.cmd == "snap" else compare(a))
