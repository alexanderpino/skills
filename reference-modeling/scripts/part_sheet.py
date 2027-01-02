#!/usr/bin/env python3
"""Every different part by itself: flags for shapes that are probably wrong, and a picture of each from four sides.

blender -b DRAFT_model.blend --python-exit-code 3 -P part_sheet.py -- parts_alone/ [Part ...] [--brief brief.md]
python part_sheet.py -- parts_alone/ --blend DRAFT_model.blend                    (with the bpy package)
A part in the whole model is a few pixels, and its faults hide there: a cover that is not quite symmetrical, an outline that wobbles.
Alone, in plain grey and raking light, they show. Copies share one picture, so a thousand slates are one part. Every different
shape is measured; pictures are made of a choice, --max 60: first what was flagged, then the key parts of brief.md, what
parts.csv names, then the shapes with the most copies, since a fault in those is repeated everywhere. What got no picture is told. Names: only these parts.
Writes parts_alone/<Part>.png (face on, from the side, from the end, three-quarter) and parts_alone/review.csv: part, copies, flags.
LOOK at each picture, beside the photo of that part, and give them to an agent that did not build it: which part looks wrong, and why?
Flags, measured on the mesh:
  FAIL nearly symmetrical   symmetrical about no axis, and about one nearly: its mirror image lies 0.3 to 6% of its size beside it.
                            A shape traced by hand. Fit it with fit_curve.py --symmetric; so in the photo: --lopsided-ok Part.
                            A part that is symmetrical one way (a taper, an egg, a gear) only gets a NOTE about the other
  FAIL wobbles              the outline turns left and right again and again, unevenly: a raw trace. Fit it with fit_curve.py.
                            Even teeth or lobes get a NOTE to count them; --wobble-ok Part for a torn or serrated edge
  NOTE corners              sharp corners in an otherwise flowing outline: are they there on the photo?
  NOTE facets               any curved surface, not only circles: flat pieces lie further than 1/1000 of the part from the curve
--flags: only measure, no pictures (gate.py does that for size M and L). Exit 1 on FAIL.
"""
import argparse, csv, math, os, re, sys

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, read_csv, text, told

NEAR, FAR = .003, .06      # why: share of its size; below is the same within its facets, above is another shape on purpose


def halves(bm, size):
    """[(axis, largest distance between the part and its mirror image)] for the axes it is nearly symmetrical about."""
    tree = BVHTree.FromBMesh(bm)
    pts = [v.co.copy() for v in bm.verts]
    pts = pts[::max(1, len(pts) // 3000)]
    lo, hi = (Vector([f(p[k] for p in pts) for k in range(3)]) for f in (min, max))
    out = []
    for k in range(3):
        c, worst = (lo[k] + hi[k]) / 2, 0.0
        for p in pts:
            q = p.copy(); q[k] = 2 * c - p[k]
            worst = max(worst, tree.find_nearest(q)[3] or 0)
            if worst > FAR * size:
                break
        out.append((k, worst))
    return out


def outlines(bm, thin):
    """Closed runs of points around the flat faces that look along the thin axis: the outline as it was drawn."""
    flat = {f for f in bm.faces if abs(f.normal[thin]) > .985}
    top = max((f.calc_center_median()[thin] for f in flat), default=0)
    flat = {f for f in flat if abs(f.calc_center_median()[thin] - top) < 1e-5}
    nxt = {}
    for f in flat:
        for l in f.loops:
            if sum(g in flat for g in l.edge.link_faces) == 1:
                nxt[l.vert] = l.link_loop_next.vert
    runs = []
    while nxt:
        a = next(iter(nxt)); run = []
        while a in nxt:
            run.append(a); a = nxt.pop(a)
        runs.append([Vector([v.co[k] for k in range(3) if k != thin]) for v in run])
    return runs


def flow(run):
    """(times the curve changes its turn, points where it turns at all, sharp corners in a flowing run)"""
    n = len(run)
    turn = []
    for i in range(n):
        a, b = run[i] - run[i - 1], run[(i + 1) % n] - run[i]
        turn.append(math.degrees(math.atan2(a.x * b.y - a.y * b.x, a.dot(b))) if a.length > 1e-9 and b.length > 1e-9 else 0)
    bent = [t for t in turn if abs(t) > .3]      # why: degrees; below this a straight run of points
    at = [i for i, t in enumerate(turn) if abs(t) > .3]
    where = [at[i] for i in range(len(at)) if turn[at[i]] * turn[at[(i + 1) % len(at)]] < 0]
    flips = len(where)
    steps = np.diff(where + [where[0] + n]) if flips > 2 else np.array([1.0, 9.0])
    even = bool(steps.std() < .25 * steps.mean())      # why: teeth of a gear come at one pitch, a shaking hand does not
    calm = float(np.median(np.abs(turn))) < 3
    corners = sum(1 for i in range(n) if abs(turn[i]) > 12 and abs(turn[i - 1]) < 3 and abs(turn[(i + 1) % n]) < 3) if calm else 0
    return flips, len(bent), corners, even


def judge(o, dg, lopsided, wobbly=False):
    """(FAIL lines, NOTE lines) for one part."""
    ev = o.evaluated_get(dg)
    bm = bmesh.new(); bm.from_mesh(ev.to_mesh()); ev.to_mesh_clear()
    bm.normal_update()
    fails, notes = [], []
    if len(bm.verts) < 8:
        bm.free()
        return fails, notes
    ext = [max(v.co[k] for v in bm.verts) - min(v.co[k] for v in bm.verts) for k in range(3)]
    size, sc = max(ext), max(map(abs, o.matrix_world.to_scale()))
    thin = int(np.argmin(ext))
    flat_ = ext[thin] < .4 * sorted(ext)[1]
    sides = [(k, d) for k, d in halves(bm, size) if not (flat_ and k == thin)]      # top and bottom of a plate differ by design
    near = [(k, d) for k, d in sides if NEAR * size < d <= FAR * size]
    exact = any(d <= NEAR * size for k, d in sides)      # symmetrical about one axis: a taper, an egg, a gear. Then the rest is its shape
    if near and exact:
        k, d = min(near, key=lambda t: t[1])
        notes.append(f"symmetrical one way, and nearly so about its {'xyz'[k]} axis ({d / size:.1%}): a taper or an egg is fine, a slip is not")
    elif near and not lopsided:
        k, d = min(near, key=lambda t: t[1])
        fails.append(f"nearly symmetrical about its {'xyz'[k]} axis: the halves differ by up to {d * sc * 1000:.2f} mm ({d / size:.1%} of its size). Nothing is made nearly symmetrical: "
                     f"fit its outline with fit_curve.py --symmetric. So in the photo, or hand-made, worn, scanned? Then fit_curve.py --lopsided \"why\", "
                     f"or on the node  waive: [{{rule: symmetry, reason: ..., source: p3}}]; the report tells it")
    if flat_:
        for run in outlines(bm, thin):
            if len(run) < 12:
                continue
            flips, bent, corners, even = flow(run)
            if flips >= 10 and even:
                notes.append(f"{flips // 2} teeth or lobes, evenly spaced: count them on the photo")
            elif flips >= 10 and flips > .2 * bent and not wobbly:
                fails.append(f"its outline wobbles: in {bent} points the curve changes its turn {flips} times, unevenly. That is a trace as it was read. Fit it: fit_curve.py. "
                             f"Really so on the photo (a torn or serrated edge)? On the node  waive: [{{rule: flow, reason: ..., source: p3}}]")
            elif flips > 4:
                notes.append(f"its outline changes {flips} times between hollow and round: does the photo show each of those?")
            elif corners:
                notes.append(f"{corners} sharp corners in an otherwise flowing outline: are they there on the photo?")
    worst = 0.0      # how far flat pieces lie from the curve they stand for, on any curved surface
    for e in bm.edges:
        if len(e.link_faces) == 2 and all(f.smooth for f in e.link_faces) and .02 < (turn := e.calc_face_angle(0)) < .61:      # why: 1 to 35 degrees; more is an edge
            worst = max(worst, min(f.calc_area() for f in e.link_faces) / max(e.calc_length(), 1e-9) * turn / 8)      # sagitta of an arc
    if worst > size / 1000 and size * sc > .004:      # why: three pixels when the part fills a picture 3000 wide
        notes.append(f"facets: its curves are built of flat pieces that lie up to {worst * sc * 1000:.3g} mm beside the curve, which shows when the part fills the picture. A smaller detail, "
                     f"flow: true on a loft or sweep, or more segments")
    bm.free()
    return fails, notes


def picture(sc, cam, o, dg, path, px, save):
    """Four views of one part: face on, side, end, three-quarter."""
    ev = o.evaluated_get(dg)
    box = [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    mid = sum(box, Vector()) / 8
    r = max((p - mid).length for p in box) or 1e-3
    ext = [max(Vector(c)[k] for c in ev.bound_box) - min(Vector(c)[k] for c in ev.bound_box) for k in range(3)]
    order = sorted(range(3), key=lambda k: ext[k])      # thin, middle, long
    R = ev.matrix_world.to_3x3().normalized()
    ax = [R.col[k].normalized() for k in range(3)]
    views = [(ax[order[0]], ax[order[1]]), (ax[order[1]], ax[order[0]]), (ax[order[2]], ax[order[0]]), ((ax[order[0]] + ax[order[1]] * .7 + ax[order[2]] * .7).normalized(), ax[order[1]])]
    tiles = []
    for way, up in views:
        z = way.normalized(); x = up.cross(z).normalized(); y = z.cross(x)
        M = Matrix((x, y, z)).transposed().to_4x4(); M.translation = mid + z * 4 * r
        cam.matrix_world, cam.data.ortho_scale = M, 2.3 * r
        cam.data.clip_start, cam.data.clip_end = r / 100, 10 * r
        sc.render.filepath = path + "_v.png"
        bpy.ops.render.render(write_still=True)
        i = bpy.data.images.load(sc.render.filepath); buf = np.empty(len(i.pixels), np.float32); i.pixels.foreach_get(buf)
        tiles.append(buf.reshape(px, px, i.channels)[::-1, :, :3].copy()); bpy.data.images.remove(i)
    os.remove(path + "_v.png")
    gap = np.ones((px, 6, 3), np.float32)
    save(np.concatenate([t for k, v in enumerate(tiles) for t in ((gap, v) if k else (v,))], 1), path + ".png")


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("out"); ap.add_argument("parts", nargs="*"); ap.add_argument("--blend"); ap.add_argument("--brief", default="brief.md")
    ap.add_argument("--max", type=int, default=60); ap.add_argument("--px", type=int, default=360); ap.add_argument("--samples", type=int, default=24)
    ap.add_argument("--flags", action="store_true"); ap.add_argument("--lopsided-ok", action="append", default=[]); ap.add_argument("--wobble-ok", action="append", default=[]); ap.add_argument("--inventory", default="parts.csv")
    a = ap.parse_args(argv)
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    if not bpy.data.filepath:
        sys.exit("give the model: --blend DRAFT_model.blend")
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    copies, first = {}, {}
    for i in dg.object_instances:
        o = i.object.original
        by = i.parent.original if i.is_instance and i.parent else o
        if o.type != "MESH" or by.hide_render or not i.show_self or o.name.startswith(("CUT_", "COL_", "UCX_", "LOD")):
            continue
        key = (o.data.name, tuple(m.type for m in o.modifiers))
        copies[key] = copies.get(key, 0) + 1
        first.setdefault(key, o)
    of = lambda o, names: any(o.name == n or o.name.startswith(n + ".") or any(p.name == n for p in _up(o)) for n in names)
    keys = []
    if os.path.exists(a.brief):
        k = re.search(r"^#+\s*key parts\s*$(.*?)(?=^#|\Z)", text(a.brief), re.I | re.M | re.S)
        keys = re.findall(r"^\s*[-*]\s*`?([\w.]+)", k[1], re.M) if k else []
    todo = [(k, o) for k, o in first.items() if not a.parts or of(o, a.parts)]
    if not todo and a.flags:
        print("RESULT 0 different parts, 0 probably wrong")
        return 0
    if not todo:
        sys.exit("no such parts in the model")
    found = {k: judge(o, dg, of(o, a.lopsided_ok), of(o, a.wobble_ok)) for k, o in todo}
    listed = []
    if os.path.exists(a.inventory):      # what the inventory names comes before what merely has many copies
        import fnmatch
        pats = [r.get("object", "") for r in read_csv(a.inventory)]
        listed = [k for k, o in todo if any(p and fnmatch.fnmatchcase(o.name, p) for p in pats)]      # every different shape is measured; pictures of a choice
    todo.sort(key=lambda t: (not found[t[0]][0], not of(t[1], keys), not found[t[0]][1], t[0] not in listed, -copies[t[0]], t[1].name))
    shown_ = len(todo) if a.flags else a.max
    rest = todo[shown_:]
    rows, bad = [], 0
    if not a.flags:
        os.makedirs(a.out, exist_ok=True)
        cam = bpy.data.objects.new("alone", bpy.data.cameras.new("alone")); cam.data.type = "ORTHO"
        sc.collection.objects.link(cam); sc.camera = cam
        clay = bpy.data.materials.new("alone"); clay.diffuse_color = (.6, .6, .6, 1)
        bpy.context.view_layer.material_override = clay
        w = bpy.data.worlds.new("alone")
        if hasattr(w, "use_nodes"):
            w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[0].default_value, sc.world = (.25, .25, .25, 1), w
        for o in sc.objects:
            if o.type == "LIGHT":
                o.hide_render = True
        sun = bpy.data.objects.new("alone", bpy.data.lights.new("alone", "SUN")); sun.data.energy, sun.data.angle = 4, .05
        sc.collection.objects.link(sun); sun.parent = cam
        sun.matrix_local = Matrix.Rotation(math.radians(-62), 4, "X") @ Matrix.Rotation(math.radians(-25), 4, "Y")      # why: raking, so that relief and edges show
        sc.view_settings.view_transform = "Standard"
        sc.render.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", a.samples, False
        sc.render.resolution_x = sc.render.resolution_y = a.px
        sc.render.resolution_percentage, sc.render.image_settings.file_format, sc.render.film_transparent, sc.render.use_border = 100, "PNG", False, False
        shown = [o for o in sc.objects if not o.hide_render and o.type not in ("LIGHT", "CAMERA")]
        for o in shown:
            o.hide_render = True
    for n_, (key, o) in enumerate(todo):
        fails, notes = found[key]
        name = re.sub(r"[^A-Za-z0-9_.-]", "-", o.name)
        if not a.flags and n_ < shown_:
            o.hide_render = False
            picture(sc, cam, o, bpy.context.evaluated_depsgraph_get(), os.path.join(os.path.abspath(a.out), name), a.px, _save)
            o.hide_render = True
        for t in fails:
            print(f"FAIL {o.name}: {t}")
        for t in notes:
            print(f"NOTE  {o.name}: {t}")
        bad += bool(fails)
        rows.append({"part": o.name, "copies": copies[key], "picture": "" if a.flags or n_ >= shown_ else name + ".png", "flags": "; ".join(["FAIL " + t.split(":")[0] for t in fails] + ["NOTE " + t.split(":")[0] for t in notes])})
    if not a.flags:
        with open(os.path.join(a.out, "review.csv"), "w", newline="", encoding="utf-8") as f:
            w_ = csv.DictWriter(f, ["part", "copies", "picture", "flags"]); w_.writeheader(); w_.writerows(rows)
    if rest:
        print(f"NOTE  {len(rest)} more different parts were measured but have no picture (--max {a.max}): {', '.join(o.name for _, o in rest[:8])}{' ...' if len(rest) > 8 else ''}. Name them to see them")
    print(f"RESULT {len(rows)} different parts" + ("" if a.flags else f" in {a.out}, each from four sides") + f", {bad} probably wrong" + ("" if a.flags else ". Look at each beside its photo; then let an agent that did not build it name the ones that look wrong"))
    return int(bool(bad))


def _up(o):
    while o.parent:
        o = o.parent
        yield o


def _save(arr, path):
    h, w = arr.shape[:2]
    i = bpy.data.images.new("sheet", w, h, alpha=False)
    i.pixels.foreach_set(np.ascontiguousarray(np.dstack([arr, np.ones((h, w), np.float32)])[::-1], np.float32).ravel())
    i.filepath_raw, i.file_format = os.path.abspath(path), "PNG"
    i.save()
    bpy.data.images.remove(i)


if __name__ == "__main__":
    told(main)
