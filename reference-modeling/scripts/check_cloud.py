#!/usr/bin/env python3
"""Lay the model on measured points: a laser scan, a point cloud from photos, or the points of measure_points.py.

python check_cloud.py clouds.csv --blend DRAFT_model.blend [--draw prefix]        (with the bpy package)
blender -b DRAFT_model.blend --python-exit-code 3 -P check_cloud.py -- clouds.csv
clouds.csv: file,kind,tol,offset,region,ignore,note
  file     .las .laz .ply .npy, text with x y z per line, or .csv of measure_points.py (id,x,y,z,margin,on)
  kind     air    measured from above: compares the highest point in each square with the model seen from above. Walls are not judged
           full   points on all sides (scanner on the ground, photos from all around, a hand scanner around a guitar)
           named  few points with a name; every one must lie on the model, or on the object named under on
  tol      metres the model may be off; not smaller than the points themselves are exact
  offset   x y z added to the points to reach the coordinates of the model
  region   xmin ymin xmax ymax in model coordinates: only judge here       ignore  the same, more by ; : trees, scaffolding, cars
  note     a cloud that may not decide yet: accepted: <words of the user>
Fails when a part lies more than tol off as a whole, or a patch lies more than twice tol off: too high, missing, or not in the scan.
Points of plants and noise that a .las names as such are left out. Prints what it could not judge. Exit 1 on differences.
"""
import argparse, collections, os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, num, read_csv, save_png

COLS = ["file", "kind", "tol"]
MOST = 400000      # why: points; more says no more and takes long


def points(path):
    if os.path.splitext(path)[1].lower() in (".las", ".laz"):
        try:
            import laspy
        except ImportError:
            sys.exit("pip install laspy lazrs  (needed for .las and .laz), or save the points as .npy first")
        f = laspy.read(path)
        kind = np.asarray(f.classification)
        return np.column_stack([f.x, f.y, f.z])[~np.isin(kind, (3, 4, 5, 7, 18))]      # why: plants and noise in the LAS standard
    from check_sections import read_points
    return read_points(path)


def numbers(s, n, what):
    v = [num(k) for k in s.split()]
    if len(v) != n or None in v:
        sys.exit(f"{what}: '{s}' must be {n} numbers with a space between")
    return v


def inside(p, box):
    return (p[:, 0] >= box[0]) & (p[:, 1] >= box[1]) & (p[:, 0] <= box[2]) & (p[:, 1] <= box[3])


def patches(cells):
    """Groups of cells that touch, largest first; cells: integer tuples."""
    left, out = set(cells), []
    size = len(next(iter(left))) if left else 0
    near = np.stack(np.meshgrid(*[(-1, 0, 1)] * size), -1).reshape(-1, size) if size else []
    while left:
        todo = [left.pop()]
        group = []
        while todo:
            c = todo.pop()
            group.append(c)
            for d in near:
                k = tuple(int(a + b) for a, b in zip(c, d))
                if k in left:
                    left.remove(k)
                    todo.append(k)
        out.append(group)
    return sorted(out, key=len, reverse=True)


def spacing(p, flat):
    """Usual distance from a point to its neighbour."""
    from mathutils.kdtree import KDTree
    q = p[np.random.default_rng(0).permutation(len(p))[:60000]]
    share = len(q) / len(p)
    tree = KDTree(len(q))
    for i, v in enumerate(q):
        tree.insert((v[0], v[1], 0 if flat else v[2]), i)
    tree.balance()
    d = [tree.find_n((v[0], v[1], 0 if flat else v[2]), 2)[-1][2] for v in q[:400]]
    return float(np.median(d)) * share ** .5


def common_shift(diff, tol):
    """The whole model off by the same amount means a wrong offset, not a hundred wrong parts."""
    m = float(np.median(diff))
    return m if abs(m) > tol and np.mean(np.abs(diff - m) < tol) > .6 else 0


def from_above(p, r, tol, skin, names, tell, draw):
    from mathutils import Vector
    cell = max(.5 * min(1, tol / .15), 1.6 * spacing(p, True))      # why: half a metre for a building, less for a finer cloud
    low = p[:, :2].min(0)
    k = np.floor((p[:, :2] - low) / cell).astype(int)
    order = np.lexsort((p[:, 2], k[:, 1], k[:, 0]))
    k, z = k[order], p[order, 2]
    last = np.r_[(k[1:] != k[:-1]).any(1), True]
    high = {tuple(c): h for c, h in zip(k[last].tolist(), z[last])}
    top, got, off, skipped = float(skin.high) + 10, {}, {}, 0
    for c, h in high.items():
        x, y = low + (np.array(c) + .5) * cell
        hits = [skin.ray(Vector((x + a * cell, y + b * cell, top)), Vector((0, 0, -1))) for a, b in ((0, 0), (-.45, -.45), (.45, -.45), (.45, .45), (-.45, .45))]
        zs = [w[0].z for w in hits if w]
        if not zs:
            got[c] = (None, h)
            continue
        if len(zs) < 5 or max(zs) - min(zs) > max(1.2 * cell, 2 * tol):      # an edge or a steep face: which of the two did the scan hit?
            around = [high[n] for n in ((c[0] + a, c[1] + b) for a in (-1, 0, 1) for b in (-1, 0, 1)) if n in high]
            if min(zs) - 2 * tol <= max(around) and max(zs) + 2 * tol >= min(around):
                skipped += 1
                continue
        got[c] = (hits[0][3] if hits[0] else next(w for w in hits if w)[3], h)
        off[c] = (max(zs) + min(zs)) / 2 - h if len(zs) == 5 else max(zs) - h
    bad, area = 0, cell * cell
    if not off:
        tell("FAIL", "no square holds both points and model. Is the offset right?")
        return 1
    shift = common_shift(np.array(list(off.values())), tol)
    if shift:
        tell("FAIL", f"the whole model lies {abs(shift):.2f} m {'above' if shift > 0 else 'below'} the scan. Check the offset, or the ground level, first; the rest is judged without that")
        bad += 1
    of = collections.defaultdict(list)
    for c, d in off.items():
        of[names[got[c][0]]].append(d - shift)
    told = set()
    for name, d in sorted(of.items(), key=lambda e: -len(e[1]) * abs(np.median(e[1]))):
        m = float(np.median(d))
        if len(d) >= 6 and abs(m) > tol:
            bad += 1
            told.add(name)
            tell("FAIL", f"{name}: {abs(m):.2f} m too {'high' if m > 0 else 'low'}, over {len(d) * area:.4g} m2 (allowed {tol:g})")
    wrong = {c for c, d in off.items() if abs(d - shift) > 2 * tol}
    for g in patches({c for c in wrong if off[c] - shift > 0}) + patches({c for c in wrong if off[c] - shift < 0}):
        who = collections.Counter(names[got[c][0]] for c in g).most_common(1)[0][0]
        if len(g) < 5 or who in told and len(g) < .5 * len(of[who]) + 5:
            continue
        x, y = low + (np.mean(g, 0) + .5) * cell
        m = float(np.median([off[c] - shift for c in g]))
        bad += who not in told
        tell("     " if who in told else "FAIL", f"around x {x:.1f} y {y:.1f}, {len(g) * area:.4g} m2 of {who}: the model is {abs(m):.2f} m {'higher than the scan: too high, or not there in reality' if m > 0 else 'lower than the scan: too low, or something is missing on top'}")
    bare = {c for c, (o, h) in got.items() if o is None}
    ground = np.median([h for c, (o, h) in got.items() if o is None]) if bare else 0
    for g in patches({c for c in bare if got[c][1] - ground > max(2, 6 * tol)})[:6]:
        if len(g) >= 12:
            x, y = low + (np.mean(g, 0) + .5) * cell
            tell("NOTE", f"around x {x:.1f} y {y:.1f}: {len(g) * area:.4g} m2 up to {max(got[c][1] for c in g) - ground:.1f} m above the ground in the scan, and no model. A tree, a neighbour, or a part you forgot")
    tell("NOTE", f"{len(off)} squares of {cell:.2f} m compared, {skipped} on edges and steep faces not judged; walls are not judged from above")
    if draw:
        n = np.array(list(got))
        im = np.full((n[:, 1].max() + 1, n[:, 0].max() + 1, 3), 255, np.uint8)
        for c, (o, h) in got.items():
            v = 0 if o is None else min(1, abs(off.get(c, 0) - shift) / (4 * tol))
            im[c[1], c[0]] = (200, 200, 200) if o is None else (255, int(255 * (1 - v)), int(255 * (1 - v))) if off.get(c, 0) > shift else (int(255 * (1 - v)), int(255 * (1 - v)), 255)
        im = np.repeat(np.repeat(im[::-1], z_ := max(1, 900 // max(im.shape)), 0), z_, 1)
        save_png(draw, im)
        tell("NOTE", f"drawn: {draw}. Seen from above; red = model too high, blue = too low, white = right, grey = no model")
    return bad


def all_round(p, r, tol, skin, names, tell):
    from mathutils import Vector
    from mathutils.kdtree import KDTree
    size = tol
    k = np.unique(np.floor(p / size).astype(np.int64), axis=0, return_index=True)[1]
    p = p[np.sort(k)]
    if len(p) > MOST:
        p = p[np.random.default_rng(0).permutation(len(p))[:MOST]]
    gap = spacing(p, False)
    d, who = np.empty(len(p)), np.empty(len(p), int)
    shifts = np.empty((len(p), 3))
    for i, v in enumerate(p):
        at, n, f, far = skin.tree.find_nearest(Vector(v))
        shifts[i] = v - np.array(at)
        d[i], who[i] = far * (1 if (Vector(v) - at).dot(n) >= 0 else -1), skin.owner[f]
    bad, near = 0, np.abs(d) < 10 * tol
    lo, hi = np.array(skin.box[0]) - 2 * tol, np.array(skin.box[1]) + 2 * tol
    within = ((p >= lo) & (p <= hi)).all(1)
    if near.sum() < .3 * within.sum() or not near.any():
        tell("FAIL", f"only {near.sum()} of {within.sum()} points lie near the model. Is the offset right, and are both in metres?")
        return 1
    m = np.median(shifts[near], 0)
    of = collections.defaultdict(list)
    for i in np.nonzero(near)[0]:
        of[names[who[i]]].append(d[i])
    told = set()
    for name, v in sorted(of.items(), key=lambda e: -len(e[1]) * abs(np.median(e[1]))):
        m = float(np.median(v))
        if len(v) >= 20 and abs(m) > tol:
            bad += 1
            told.add(name)
            tell("FAIL", f"{name}: its surface lies {abs(m):.4g} m too far {'in' if m > 0 else 'out'}, over {len(v)} points (allowed {tol:g})")
    big = max(4 * tol, 3 * gap)
    cells = collections.defaultdict(list)
    for i in np.nonzero((np.abs(d) > 2 * tol) & within)[0]:
        cells[tuple(np.floor(p[i] / big).astype(int).tolist())].append(i)
    for g in patches(cells)[:25]:
        i = np.array([k for c in g for k in cells[c]])
        who_ = collections.Counter(names[k] for k in who[i]).most_common(1)[0][0]
        if len(i) < 12 or len(g) < 2 or who_ in told and np.abs(d[i]).max() < 10 * tol:
            continue
        c, e = p[i].mean(0), np.ptp(p[i], 0)
        bad += 1
        tell("FAIL", f"around x {c[0]:.4g} y {c[1]:.4g} z {c[2]:.4g}, {' x '.join(f'{k:.3g}' for k in e)} m, near {who_}: points up to {np.abs(d[i]).max():.3g} m {'outside the model: something is missing, or stands elsewhere' if np.median(d[i]) > 0 else 'inside the model: it is too large here, or something is not there in reality'}")
    # the other way round: model where nothing was measured
    tree = KDTree(len(p))
    for i, v in enumerate(p):
        tree.insert(v, i)
    tree.balance()
    lone, seen = collections.Counter(), collections.Counter()
    for c, a, o in skin.middles(30000):
        seen[names[o]] += a
        lone[names[o]] += a * (tree.find(c)[2] > max(4 * tol, 4 * gap))
    empty = [f"{n} ({100 * lone[n] / seen[n]:.0f}%)" for n in sorted(lone, key=lambda n: -lone[n]) if lone[n] > .5 * seen[n]]
    if empty:
        tell("NOTE", f"no points near {len(empty)} parts: {', '.join(empty[:8])}{' ...' if len(empty) > 8 else ''}. Hidden from the scanner, or not there in reality? Look")
    tell("NOTE", f"{len(p)} points, {100 * np.mean(np.abs(d[within]) < tol) if within.any() else 0:.0f}% of those around the model within {tol:g} m; {int((~within).sum())} lie outside it and are not judged")
    return bad


def by_name(rows, r, tol, skin, names, tell):
    import fnmatch
    from mathutils import Vector
    bad, shift = 0, [num(v) for v in (r.get("offset") or "0 0 0").split()]
    for q in rows:
        v = [num(q[k]) for k in "xyz"]
        if None in v:
            sys.exit(f"{q['id']}: x, y and z must be numbers")
        v = Vector([a + b for a, b in zip(v, shift)])
        slack = max(tol, 2 * (num(q.get("margin", "")) or 0))
        on, best = q.get("on", ""), None
        if on:
            use = [i for i, n in enumerate(names) if fnmatch.fnmatchcase(n, on)]
            if not use:
                bad += 1
                tell("FAIL", f"{q['id']}: there is no object {on}")
                continue
            tree, _ = skin.only(frozenset(use))
            at, n, f, far = tree.find_nearest(v)
            name = on
        else:
            at, n, f, far = skin.tree.find_nearest(v)
            name = names[skin.owner[f]]
        w = v - at
        if far > slack:
            bad += 1
            tell("FAIL", f"{q['id']}: {far:.3f} m from {name} (allowed {slack:.3g}); it lies {', '.join(f'{abs(a):.3f} {b if a > 0 else c}' for a, b, c in zip(w, ('to +x', 'to +y', 'higher'), ('to -x', 'to -y', 'lower')) if abs(a) > .2 * far)}")
    tell("NOTE", f"{len(rows)} named points, {len(rows) - bad} on the model")
    return bad


class Skin:
    """The visible model as one tree of faces."""

    def __init__(self, dg):
        from common import faces
        from mathutils.bvhtree import BVHTree
        self.vs, self.fs, self.owner, self.copies = faces(dg)
        if not self.fs:
            sys.exit("the model holds no visible shape")
        self.tree = BVHTree.FromPolygons(self.vs, self.fs)
        v = np.array(self.vs)
        self.box, self.high, self.parts = (v.min(0), v.max(0)), v[:, 2].max(), {}

    def ray(self, eye, way):
        at, n, k, d = self.tree.ray_cast(eye, way)
        return None if at is None else (at, n, d, self.owner[k])

    def only(self, use):
        if use not in self.parts:
            from mathutils.bvhtree import BVHTree
            fs = [f for f, o in zip(self.fs, self.owner) if o in use]
            self.parts[use] = BVHTree.FromPolygons(self.vs, fs), fs
        return self.parts[use]

    def middles(self, n):
        v, rng = np.array(self.vs), np.random.default_rng(0)
        for k in rng.permutation(len(self.fs))[:n]:
            q = v[list(self.fs[k])]
            area = np.linalg.norm(np.cross(q[1:-1] - q[0], q[2:] - q[0]), axis=1).sum() / 2
            yield q.mean(0), area, self.owner[k]


def main():
    import bpy
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("clouds"); ap.add_argument("--blend"); ap.add_argument("--draw")
    a = ap.parse_args(argv)
    rows = read_csv(a.clouds, COLS)
    if not rows:
        sys.exit(f"{a.clouds} holds no clouds")
    if a.blend:
        if not os.path.exists(a.blend):
            sys.exit(f"{a.blend} does not exist")
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    for o in bpy.context.scene.objects:
        if o.hide_render:
            o.hide_viewport = True
    bpy.context.view_layer.update()
    skin = Skin(bpy.context.evaluated_depsgraph_get())
    names, bad, waived = [n for n, _ in skin.copies], 0, 0
    folder = os.path.dirname(os.path.abspath(a.clouds))
    for i, r in enumerate(rows):
        path, tol = os.path.join(folder, r["file"]), num(r["tol"])
        if not os.path.exists(path):
            sys.exit(f"{r['file']} does not exist")
        if not tol or tol <= 0 or r["kind"] not in ("air", "full", "named"):
            sys.exit(f"{r['file']}: kind must be air, full or named, and tol a number of metres above 0")
        said = []

        def tell(tag, line):
            said.append((tag, line))
        if r["kind"] == "named":
            n = by_name(read_csv(path, ["id", "x", "y", "z"]), r, tol, skin, names, tell)
        else:
            p = points(path)
            p = p[np.isfinite(p).all(1)] + numbers(r.get("offset") or "0 0 0", 3, "offset")
            keep = np.ones(len(p), bool)
            if r.get("region"):
                keep &= inside(p, numbers(r["region"], 4, "region"))
            for box in filter(str.strip, r.get("ignore", "").split(";")):
                keep &= ~inside(p, numbers(box, 4, "ignore"))
            p = p[keep]
            if len(p) < 50:
                sys.exit(f"{r['file']}: only {len(p)} points are left to judge with")
            n = from_above(p, r, tol, skin, names, tell, f"{a.draw}_{i + 1}.png" if a.draw else "") if r["kind"] == "air" else all_round(p, r, tol, skin, names, tell)
        ok = r.get("note", "").lower().startswith("accepted:") and len(r["note"]) > 12
        for tag, line in said:
            print(("OPEN" if ok and tag == "FAIL" else tag) + "  " + line)
        print(f"{'ok  ' if not n else 'OPEN' if ok else 'FAIL'}  {r['file']} ({r['kind']}): {n} differences" + (f"; {r['note']}" if n and ok else ""))
        bad += bool(n) and not ok
        waived += bool(n) and ok
    print(f"RESULT {len(rows) - bad - waived} clouds agree, {bad} differ, {waived} accepted by the user although they differ")
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
