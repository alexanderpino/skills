#!/usr/bin/env python3
"""Compare horizontal sections of the model with a scan or a plan: shape, number of sides, size, place and rotation.

python check_sections.py sections.csv out_prefix --blend model.blend        (with the bpy package)
blender -b model.blend --python-exit-code 3 -P check_sections.py -- sections.csv --slice slices.npz
python check_sections.py sections.csv out_prefix --slices slices.npz         (the same in two steps)
Options: --offset X Y Z  added to the model to reach the coordinates of the source (scene with a local origin)
         --component tower_n  only this one (repeat for more)

sections.csv: component,object,source,heights,band,region,at,tol,tol_deg,note
  object    name patterns, separated by ;            heights  in metres, in the coordinates of the source, by ;
  source    points: .las .laz .ply .npy or text with x y z per line; outline: .json {"unit":"m","points":[[x,y],...]}, or the
            result of trace_outline.py (mm). Empty = there is none
  band      points up to this far above and below a height count (m), default 0.15
  region    xmin ymin xmax ymax: only points in here; empty = around the model. Give it when other walls stand near
  at        outline only: "x y" or "x y degrees" puts its origin there; "centre" compares shape and size, not the place
  tol       metres, for size, place and deviation    tol_deg  default 2
  note      a component without a source fails, until this says  accepted: <words of the user>
Writes <prefix>_<component>.png: blue = source, orange = model. Rotation is given as the direction a FACE looks,
in degrees from +x; corners lie half a side further. Exit 1 on differences and on anything not measured.
"""
import argparse, fnmatch, math, os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, num, read_csv, read_json

COLS = ["component", "object", "source", "heights", "tol", "note"]
SIDES = (3, 5, 6, 7, 8, 10, 12)


# ---------------------------------------------------------------- the model
def cut(objects, z, dg):
    """Line pieces (n,2,2) where the plane z cuts the faces of these objects."""
    out = []
    for o in objects:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        v, t = np.empty(len(me.vertices) * 3), np.empty(len(me.loop_triangles) * 3, np.int64)
        me.vertices.foreach_get("co", v); me.loop_triangles.foreach_get("vertices", t)
        M = np.array(ev.matrix_world)
        v = v.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
        ev.to_mesh_clear()
        p = v[t.reshape(-1, 3)]
        up = p[:, :, 2] > z
        p, up = p[up.any(1) & ~up.all(1)], up[up.any(1) & ~up.all(1)]
        if not len(p):
            continue
        ends = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            d = np.where(up[:, i] != up[:, j], p[:, j, 2] - p[:, i, 2], 1)
            ends.append(p[:, i, :2] + (p[:, j, :2] - p[:, i, :2]) * ((z - p[:, i, 2]) / d)[:, None])
        ends = np.stack(ends, 1)
        out.append(ends[np.stack([up[:, 0] != up[:, 1], up[:, 1] != up[:, 2], up[:, 2] != up[:, 0]], 1)].reshape(-1, 2, 2))
    return np.concatenate(out) if out else np.zeros((0, 2, 2))


def slice_model(rows, offset, blend):
    import bpy
    if blend:
        if not os.path.exists(blend):
            sys.exit(f"{blend} does not exist")
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(blend))
    bpy.context.view_layer.update()
    dg, out = bpy.context.evaluated_depsgraph_get(), {}
    for r in rows:
        names = [p.strip() for p in r["object"].split(";") if p.strip()]
        objs = [o for o in bpy.context.scene.objects if o.type in ("MESH", "CURVE", "SURFACE") and not o.hide_render
                and any(fnmatch.fnmatchcase(o.name, p) for p in names)]
        for z in heights(r):
            out[f"{r['component']}|{z:g}"] = cut(objs, z - offset[2], dg) + np.array(offset[:2])
    return out


def heights(r):
    z = [num(h) for h in r["heights"].replace(";", " ").split()]
    if not z or None in z:
        sys.exit(f"{r['component']}: heights must be numbers separated by ;")
    return z


# ---------------------------------------------------------------- the source
def read_points(path):
    kind = os.path.splitext(path)[1].lower()
    if kind in (".las", ".laz"):
        try:
            import laspy
        except ImportError:
            sys.exit("pip install laspy lazrs  (needed for .las and .laz)")
        f = laspy.read(path)
        return np.column_stack([f.x, f.y, f.z])
    if kind == ".ply":
        with open(path, "rb") as f:
            head = f.read(65536).split(b"end_header", 1)
            lines = head[0].decode("ascii", "replace").split("\n")
            begin = len(head[0]) + len(b"end_header") + (2 if head[-1][:2] == b"\r\n" else 1)
            types = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4", "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}
            words, count, cols, first = [l.split() for l in lines], 0, [], None
            for w in words:
                if w[:1] == ["element"]:
                    first = first or w[1]
                    here = w[1] == "vertex"
                    count = int(w[2]) if here else count
                elif w[:1] == ["property"] and here:
                    cols.append((w[-1], types.get(w[1], "")))
            form = next((w[1] for w in words if w[:1] == ["format"]), "")
            if first != "vertex" or not {"x", "y", "z"} <= {c for c, _ in cols} or "" in dict(cols).values() or len(head) < 2:
                sys.exit(f"{path}: no point cloud with x, y and z")
            f.seek(begin)
            if form == "ascii":
                v = np.loadtxt([f.readline().decode() for _ in range(count)], ndmin=2)
                return v[:, [[c for c, _ in cols].index(k) for k in "xyz"]]
            v = np.frombuffer(f.read(), np.dtype([(c, (">" if "big" in form else "<") + t) for c, t in cols]), count)
            return np.column_stack([v[k] for k in "xyz"]).astype(float)
    if kind == ".npy":
        return np.load(path)[:, :3].astype(float)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            first = f.readline()
        sep = next((c for c in ",;" if c in first), None)
        return np.loadtxt(path, delimiter=sep, usecols=(0, 1, 2), ndmin=2, skiprows=0 if num(first.replace(sep or " ", " ").split()[0]) is not None else 1)
    except (ValueError, IndexError):
        sys.exit(f"{path}: expected x y z on each line")


def read_outline(path, at):
    d = read_json(path)
    p = np.array(d["points"], float) * {"m": 1, "mm": .001, "cm": .01}[d.get("unit", "mm")]
    if at and at != "centre":
        v = [num(k) for k in at.split()]
        if None in v or len(v) not in (2, 3):
            sys.exit(f"at: '{at}' must be x y, x y degrees, or centre")
        t = math.radians(v[2] if len(v) == 3 else 0)
        p = p @ np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]]) + v[:2]
    return along(np.stack([p, np.roll(p, -1, 0)], 1))


def along(seg, n=1500):
    """Evenly spread points on line pieces."""
    length = np.linalg.norm(seg[:, 1] - seg[:, 0], axis=1)
    if not length.sum():
        return np.zeros((0, 2))
    s = (np.arange(n) + .5) / n * length.sum()
    end = np.cumsum(length)
    k = np.minimum(np.searchsorted(end, s), len(seg) - 1)
    t = 1 - (end[k] - s) / np.maximum(length[k], 1e-12)
    return seg[k, 0] + (seg[k, 1] - seg[k, 0]) * t[:, None]


def outside(seg):
    """The outer line of a section as points: inner wall faces and rooms do not count."""
    import cv2
    lo, hi = seg.min((0, 1)), seg.max((0, 1))
    px = max(hi - lo) / 1600
    if not px:
        return np.zeros((0, 2))
    shape = np.ceil((hi - lo) / px).astype(int) + 9
    img = np.zeros(shape[::-1], np.uint8)
    for p, q in np.round((seg - lo) / px + 4).astype(int):
        cv2.line(img, p.tolist(), q.tolist(), 255, 1)
    img = cv2.morphologyEx(img, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cs, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    pts = [(c[:, 0].astype(float) - 4) * px + lo for c in cs if len(c) > 20]
    return along(np.concatenate([np.stack([p, np.roll(p, -1, 0)], 1) for p in pts])) if pts else np.zeros((0, 2))


# ---------------------------------------------------------------- recognising a shape
def off(kind, v, p):
    """Signed distance of points to a shape. v: cx cy half-size(s) rotation"""
    q = p - v[:2]
    if kind == "round":
        return np.hypot(*q.T) - v[2]
    a = v[-1]
    if kind == "rectangle":
        x, y = q @ [math.cos(a), math.sin(a)], q @ [-math.sin(a), math.cos(a)]
        return np.maximum(np.abs(x) - v[2], np.abs(y) - v[3])
    part = 2 * math.pi / kind
    t = (np.arctan2(q[:, 1], q[:, 0]) - a + part / 2) % part - part / 2
    return np.hypot(*q.T) * np.cos(t) - v[2]


def fit(p, kinds=("round", "rectangle", *SIDES)):
    """[(score, kind, values)] best first, for the shapes that explain the points about equally well."""
    from scipy.optimize import least_squares
    if len(p) > 500:
        p = p[np.linspace(0, len(p) - 1, 500).astype(int)]
    mid = (np.percentile(p, 2, 0) + np.percentile(p, 98, 0)) / 2
    r = float(np.median(np.linalg.norm(p - mid, axis=1)))
    if r <= 0:
        return []
    floor, res = 0.004 * r, []
    for k in kinds:
        turn = [None] if k == "round" else np.arange(6) * (math.pi / 2 if k == "rectangle" else 2 * math.pi / k) / 6
        best = None
        for t in turn:
            start = [*mid, r] if t is None else [*mid, r, r, t] if k == "rectangle" else [*mid, r, t]
            s = least_squares(lambda v: off(k, v, p), start, loss="soft_l1", f_scale=0.02 * r, x_scale=[r] * (len(start) - (t is not None)) + [1] * (t is not None))
            if best is None or s.cost < best.cost:
                best = s
        n = min(len(p), 200)
        res.append((n * math.log(2 * best.cost / len(p) + floor ** 2) + len(best.x) * math.log(n), k, best.x))
    res.sort(key=lambda e: e[0])
    return [e for e in res if e[0] < res[0][0] + 12]


def describe(kind, v):
    deg = math.degrees(v[-1])
    if kind == "round":
        return f"round, diameter {2 * v[2]:.2f} m"
    if kind == "rectangle":
        w, h = 2 * abs(v[2]), 2 * abs(v[3])
        return f"rectangle {w:.2f} x {h:.2f} m, faces at {deg % 90:.1f} deg"
    return f"{kind} sides, {2 * v[2]:.2f} m across the faces, faces at {deg % (360 / kind):.1f} deg (corners at {(deg + 180 / kind) % (360 / kind):.1f})"


def differences(kind, m, s, tol, tol_deg, place):
    out = []
    if place and np.hypot(*(m[:2] - s[:2])) > tol:
        out.append("stands {:+.2f}, {:+.2f} m from its place".format(*(m[:2] - s[:2])))
    if kind == "rectangle":
        part = 90
        d = (math.degrees(m[4] - s[4]) + 45) % 90 - 45
        swap = round((math.degrees(m[4] - s[4]) - d) / 90) % 2
        pairs = [(m[2], s[3 if swap else 2]), (m[3], s[2 if swap else 3])]
        pairs = [(2 * abs(x), 2 * abs(y)) for x, y in pairs]
    else:
        part = 0 if kind == "round" else 360 / kind
        d = (math.degrees(m[-1] - s[-1]) + part / 2) % part - part / 2 if part else 0
        pairs = [(2 * m[2], 2 * s[2])]
    for x, y in pairs:
        if abs(x - y) > tol:
            out.append(f"{abs(x - y):.2f} m too {'wide' if x > y else 'narrow'} ({x:.2f}, source {y:.2f})")
    if part and abs(d) > tol_deg:
        out.append(f"turned {d:+.1f} deg" + (". That is half a side: were corners read as faces?" if kind != "rectangle" and abs(abs(d) - part / 2) < 3 else ""))
    return out


def panel(src, mod, title, lines, side=520):
    import cv2
    img = np.full((side + 96, side, 3), 255, np.uint8)
    both = np.concatenate([k for k in (src, mod) if len(k)] or [np.zeros((1, 2))])
    lo, hi = np.percentile(both, .5, 0), np.percentile(both, 99.5, 0)
    s = (side - 40) / max(1e-6, *(hi - lo))
    at = lambda p: np.round(np.column_stack([(p[:, 0] - (lo + hi)[0] / 2) * s + side / 2, side / 2 - (p[:, 1] - (lo + hi)[1] / 2) * s])).astype(int)
    for pts, col, r in ((mod, (0, 130, 255), 2), (src, (200, 80, 20), 1)):
        for x, y in at(pts) if len(pts) else []:
            if 0 <= x < side and 0 <= y < side:
                cv2.circle(img, (int(x), int(y)), r, col, -1)
    for k, t in enumerate([title, *lines][:5]):
        cv2.putText(img, t[:88], (6, side + 16 + 18 * k), cv2.FONT_HERSHEY_SIMPLEX, .36, (0, 0, 0), 1, cv2.LINE_AA)
    return img


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("table"); ap.add_argument("prefix", nargs="?")
    ap.add_argument("--blend"); ap.add_argument("--slice"); ap.add_argument("--slices")
    ap.add_argument("--offset", type=float, nargs=3, default=(0, 0, 0)); ap.add_argument("--component", action="append", default=[])
    a = ap.parse_args(argv)
    rows = [r for r in read_csv(a.table, COLS) if not a.component or r["component"] in a.component]
    if not rows:
        sys.exit("no component to check")
    if a.slice:
        np.savez_compressed(a.slice, **slice_model(rows, a.offset, a.blend))
        print(f"RESULT sections written to {a.slice}")
        return 0
    if not a.prefix or not (a.blend or a.slices):
        ap.error("give out_prefix, and --blend or --slices")
    model = dict(np.load(a.slices)) if a.slices else slice_model(rows, a.offset, a.blend)
    import cv2
    cache, bad, open_, good = {}, 0, 0, 0
    folder = os.path.dirname(os.path.abspath(a.table))
    for r in rows:
        name, tol, tol_deg = r["component"], num(r["tol"]), num(r.get("tol_deg")) or 2
        if not r["source"]:
            ok = r["note"].lower().startswith("accepted:") and len(r["note"]) > 12
            print(f"{'OPEN' if ok else 'FAIL'} {name}: NOT MEASURED, no scan or plan. " + (r["note"] if ok else "Look for a plan or roof outline, or ask the user"))
            open_ += ok; bad += not ok
            continue
        if not tol or tol < 0:
            sys.exit(f"{name}: tol must be a number above zero, in metres")
        path = os.path.join(folder, r["source"])
        if not os.path.exists(path):
            sys.exit(f"{name}: {r['source']} does not exist")
        plan, at, band = path.lower().endswith(".json"), r.get("at", ""), num(r.get("band")) or .15
        if path not in cache and not plan:
            cache[path] = read_points(path)
        panels = []
        for z in heights(r):
            seg = model.get(f"{name}|{z:g}")
            if seg is None:
                sys.exit(f"{name}: height {z:g} is not in the slices, make them again")
            mod = outside(seg) if len(seg) else np.zeros((0, 2))
            where, notes, faults = f"{name} at {z:g} m", [], []
            if plan:
                src = read_outline(path, at)
            else:
                c = cache[path]
                c = c[np.abs(c[:, 2] - z) <= band]
                box = [num(k) for k in r.get("region", "").split()]
                if box and (len(box) != 4 or None in box):
                    sys.exit(f"{name}: region must be xmin ymin xmax ymax")
                if not box and len(mod):
                    m = max(1.5 * tol, .15 * float(np.ptp(mod, 0).max()))
                    box = [*(mod.min(0) - m), *(mod.max(0) + m)]
                src = c[(c[:, 0] >= box[0]) & (c[:, 1] >= box[1]) & (c[:, 0] <= box[2]) & (c[:, 1] <= box[3]), :2] if box else c[:0, :2]
            if len(mod) < 20:
                faults.append(f"the model has nothing here ({r['object']})")
            elif len(src) < 12:
                notes.append(f"NOT MEASURED, only {len(src)} points")
            else:
                if at == "centre":
                    src = src + (mod.min(0) + mod.max(0) - src.min(0) - src.max(0)) / 2
                shapes = fit(src)
                size = float(np.ptp(src, 0).max())
                best = shapes[0]
                loose = np.percentile(np.abs(off(best[1], best[2], src)), 80) > .03 * size
                seen = len(set(((np.arctan2(*(src - best[2][:2]).T[::-1]) + math.pi) / (2 * math.pi) * 24).astype(int) % 24)) / 24
                from scipy.spatial import cKDTree
                d = cKDTree(mod).query(src)[0]
                if plan:
                    d = np.r_[d, cKDTree(src).query(mod)[0]]
                notes.append(f"source to model: half within {np.median(d):.2f} m, 90% within {np.percentile(d, 90):.2f} m")
                mk = fit(mod)[0]
                odd = np.percentile(np.abs(off(mk[1], mk[2], mod)), 80) > .03 * size
                if seen < .65:
                    notes.append(f"NOT MEASURED, only {100 * seen:.0f}% of the outline was scanned")
                elif loose or odd:
                    notes.append("no simple shape, compared by distance" if loose and odd else f"{'model' if loose else 'source'} is {describe(*(mk if loose else best)[1:])}, the other is not a simple shape")
                    if np.percentile(d, 90) > tol:
                        faults.append(f"10% lies more than {np.percentile(d, 90):.2f} m away, allowed {tol:g} m")
                else:
                    kinds = [e[1] for e in shapes]
                    notes.append("source " + describe(*best[1:]) + (f" (could also be {', '.join(f'{k} sides' if isinstance(k, int) else k for k in kinds[1:4])})" if len(kinds) > 1 else ""))
                    notes.append("model  " + describe(*mk[1:]))
                    if mk[1] in kinds:
                        faults += differences(mk[1], mk[2], next(e[2] for e in shapes if e[1] == mk[1]), tol, tol_deg, at != "centre")
                    else:
                        faults.append("wrong shape")
                    if not faults and np.median(d) > tol:
                        faults.append(f"half lies more than {np.median(d):.2f} m away, allowed {tol:g} m")
            unknown = not faults and any("NOT MEASURED" in n for n in notes)
            accepted = unknown and r["note"].lower().startswith("accepted:") and len(r["note"]) > 12
            good += not faults and not unknown; open_ += accepted; bad += bool(faults) or unknown and not accepted
            print(f"{'ok  ' if not faults and not unknown else 'OPEN' if accepted else 'FAIL'} {where}" + (": " + "; ".join(faults) if faults else ""))
            for n in notes:
                print("     " + n)
            panels.append(panel(src, mod, where, ["; ".join(faults) or "no difference" if not unknown else "not measured", *notes[::-1]]))
        cv2.imwrite(f"{a.prefix}_{name.replace('/', '_')}.png", np.hstack(panels))
    print(f"RESULT {good} sections agree, {bad} differ or are not measured, {open_} accepted without measurement" + (". No scan or plan? Then the user may accept that: note  accepted: <their words>" if bad and not good else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
