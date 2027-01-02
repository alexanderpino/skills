"""Compare a Blender model with the measurement book and check mesh health. Exit 1 on failure.

blender -b model.blend --python-exit-code 3 -P verify_model.py -- measurements.csv [options]
python verify_model.py -- measurements.csv --blend model.blend      (with the bpy package)
--blend also takes an exported .glb, .gltf or .fbx: it is imported into an empty scene and measured there.

Tolerance: the optional column tol of a row (absolute, in the unit of the row), otherwise
  --tol 0.01  relative, for sizes and distances    --tol-pos 0.001  metres, for origin:    --tol-deg 0.5  degrees
Scope:
  --component tower_n      only rows whose part starts with tower_n/ (repeat for more)
  --partial                objects that do not exist yet are listed as OPEN instead of failing (blockout);
                           the same for placeholders and for objects nothing accounts for
  --merged                 parts that were joined for a game are listed as OPEN instead of failing; the rest stays strict
Extra checks:
  --parts parts.csv        count the features of the inventory in the model
  --materials m.csv        compare the materials with the material book
  --landmarks l.csv        every defining tree exists as its own object, within 1 m of its x,y (--offset X Y when the
                           scene has a local origin); optional column height: within 10%
  --max-tris N --low COLL  triangle budget for collection COLL, instances included
  --edges all | --edges Tuner --edges Bridge   these parts, with all below them, may have no razor-sharp edges: outward edges
                           of more than 60 degrees between two faces that are both wide enough to show it. Real edges are rounded
                           or chamfered, and that catches the light. --sharp-ok Blade  for a part that is sharp in the photos

Every visible object must be accounted for by a row of the book (its check names the object), --parts or --landmarks.
A part whose scene node names a photo, drawing, scan or source as evidence counts too, and is listed as HAND: its place and
size were read from an image. What nobody knows, no source knows: it fails. LOD1_Door, COL_Door and UCX_Door count as the part Door.

Forms of the check column:
  Door:x               size of the object along its own x axis, so rotation does not matter
  Door+:x              the same including all child objects and what is scattered on them
  distance:HubF:HubR   distance between two object origins (wheelbase, pivots, frets)
  origin:Door:z        world coordinate of the object's origin (pivot height)
  top:Tower            world height of its highest point; top:Castle:12 -8 20 0  only within x0 y0 x1 y1: the eaves of one
                       tower in a mesh that holds more. + includes children (top:Tower+)
  symmetry:Cover:x     largest difference between the left and right half of a part, seen along its own axes, about its middle; value 0
                       and tol say how exact. symmetry:Car+:y the same with all below it (leave out what is not alike, by its own row)
  angle:Neck:Head:x    angle in degrees between the x axes of two objects (unit deg)
  moves:Door:rz:0:70   steps a separate object through its range about or along its own axis (rx ry rz in degrees,
                       tx ty tz in the unit of the row) and fails when it runs into something, or sinks deeper into
                       what it already touches. value = the range (70)
  tilt:Wall:z          degrees between the object's own axis and vertical (lean of a wall or tower)
  gap:Roots:Wall       smallest distance between two objects, 0 when they touch; + includes children (Roots+)
  count:Screw*         number of visible objects with this name pattern, instances included (unit count)
                       An opening (hole, window) counts and is measured by what it cut away: count:Hole*, Hole.001:x
  object:Terrain*      only accounts for objects that have no single size (terrain, scattered plants); unit text
  joint:Gutter:Roof    largest distance between a strip (gutter, trim, coping, skirting) and what it should follow, over its
                       whole length: gap: is already 0 when they touch in one place. Name the strip first
  courses:Wall         largest angle between level and the rows of a brick or stone texture (along U) on upright faces
                       (value 0, deg); fails too when the rows are not equally high everywhere
  manual:reason        cannot be measured here; listed as HAND, to be checked by hand and reported
Output: FAIL = wrong, HAND = check it yourself, OPEN = not checked, WARN = look at it.
"""
import argparse, collections, fnmatch, json, math, os, re, sys

import bpy      # first: the bpy package provides the other two
import bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_materials import roughness
from common import LENGTH, cli_args, has, num, read_csv

HELPER = re.compile(r"^(LOD\d+|COL|UCX)_")        # simpler copies of a part, for distance and collision
SOLID = ("MESH", "CURVE", "SURFACE", "FONT", "META")


where = {}      # per check: the place to look at
placed = collections.defaultdict(list)      # original object -> [(who placed it, matrix)], from node trees and instancing


class Bad(Exception):
    pass


class Missing(Bad):
    pass


def obj(name):
    o = bpy.data.objects.get(name)
    if o is None:
        raise Missing(f"object '{name}' does not exist")
    if o.type in SOLID and o.hide_render and name not in placed:
        raise Bad(f"object '{name}' is hidden in renders")
    return o


def axis(a):
    if a not in ("x", "y", "z"):
        raise Bad(f"axis '{a}' must be x, y or z")
    return "xyz".index(a)


def world_mesh(o, dg):
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    v = [ev.matrix_world @ p.co for p in me.vertices]
    f = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return v, f


def family(o):
    return [p for p in (o, *o.children_recursive) if p.type in SOLID and not p.hide_render]


def size(name, ax, dg):
    whole = name.endswith("+") and name not in bpy.data.objects
    o = obj(name[:-1] if whole else name)
    to_own = o.matrix_world.to_quaternion().to_matrix().transposed()
    parts = family(o) if whole else [o] if o.type in SOLID else []
    hole = bpy.data.objects.get("CUT_" + o.name)      # an opening has no mesh of its own: what was cut away is its size
    if not parts and hole is not None:
        parts = [hole]
    vals = [(to_own @ v)[ax] for p in parts for v in world_mesh(p, dg)[0]]
    if whole:
        own = {p.name for p in parts}
        for n, places in placed.items():
            back = bpy.data.objects[n].matrix_world.inverted()
            here = [m @ back for by, m in places if by in own]
            pts = world_mesh(bpy.data.objects[n], dg)[0] if here else []
            vals += [(to_own @ (m @ v))[ax] for m in here for v in pts]
    if not vals:
        raise Bad(f"'{name}' has no geometry (use {name}+ to include children)")
    return max(vals) - min(vals)


def moves(rest, unit):
    """Step an object through its range; returns the range. Raises when it hits something it does not touch at rest."""
    try:
        name, kind, lo, hi = rest.split(":")
        lo, hi = float(lo), float(hi)
        ax = Vector([c == kind[1] for c in "xyz"])
        good = kind[0] in "rt" and ax.length == 1 and hi > lo and (kind[0] == "r") == (unit == "deg")
    except (ValueError, IndexError):
        good = False
    if not good:
        raise Bad("write moves:Object:rz:0:70 (deg) or moves:Object:tz:0:12 (length)")
    o = obj(name)
    own = family(o)
    if not own:
        raise Bad(f"'{name}' has no geometry of its own to move")
    dg = bpy.context.evaluated_depsgraph_get()
    world, back = o.matrix_world.copy(), o.matrix_world.inverted()
    mine = [m for m in (world_mesh(p, dg) for p in own) if m[1]]
    points = [v for m in mine for v in m[0]]
    pivot = world.translation
    reach = max((v - pivot).length for v in points) + (0 if kind[0] == "r" else max(abs(lo), abs(hi)) * LENGTH[unit])
    others = []
    for p in bpy.context.scene.objects:
        if p.type in SOLID and not p.hide_render and p not in own and not HELPER.match(p.name):
            v, f = world_mesh(p, dg)
            if f:
                tree = BVHTree.FromPolygons(v, f)
                if tree.find_nearest(pivot)[3] <= reach:
                    others.append((p.name, tree, v[::len(v) // 3000 + 1]))
    small = min(max(v[k] for v in points) - min(v[k] for v in points) for k in range(3))
    allowed = max(0.0003, 0.03 * small)

    def depth(tree, verts):
        """How deep the points lie inside a closed mesh, in metres."""
        worst = 0.0
        for v in verts:
            at, normal, _, d = tree.find_nearest(v)
            if at is not None and d > worst and (v - at).dot(normal) < 0:
                worst = d
        return worst

    # small steps, or a thin obstacle is jumped over
    steps = max(12, min(180, math.ceil((hi - lo) / 2))) if kind[0] == "r" else 40
    rest, hit = {}, {}
    for k in range(-1, steps + 1):
        v = 0 if k < 0 else lo + (hi - lo) * k / steps
        turn = Matrix.Rotation(math.radians(v), 4, ax) if kind[0] == "r" else Matrix.Translation(ax * v * LENGTH[unit])
        turn = world @ turn @ back
        now = [([turn @ p for p in m[0]], m[1]) for m in mine]
        trees = [BVHTree.FromPolygons(*m) for m in now]
        for n, tree, verts in others:
            if n in hit or not any(tree.overlap(t) for t in trees):
                if k < 0:
                    rest[n] = None
                continue
            deep = max(max(depth(tree, m[0][::len(m[0]) // 3000 + 1]), depth(t, verts)) for m, t in zip(now, trees))
            if k < 0:
                rest[n] = deep
            elif rest[n] is None or deep > rest[n] + allowed:
                hit[n] = v
    if hit:
        raise Bad(f"moving '{name}' runs into " + ", ".join(f"{n} at {v:g} {unit}" for n, v in hit.items()))
    return hi - lo


def evidence(o):
    """The source in the scene node of this object, or of the node it is a part of."""
    name = o.name
    while o:
        try:
            e = json.loads(o.get("evidence", "{}"))
        except (TypeError, ValueError):
            e = {}
        for k in ("photo", "drawing", "scan", "source"):
            if isinstance(e, dict) and e.get(k):
                return e[k]
        o = o.parent if o.parent and (name.startswith(o.parent.name + ".") or o.get("made_by")) else None      # a body brought in by after/*.py has the names of its maker


def pick(name):
    whole = name.endswith("+") and name not in bpy.data.objects
    o = obj(name[:-1] if whole else name)
    return family(o) if whole else [o]


def symmetry(name, ax, dg):
    k, into = axis(ax), obj(name[:-1] if name.endswith("+") and name not in bpy.data.objects else name).matrix_world.inverted()
    size_ = [c.length for c in into.inverted().to_3x3().col]
    vs, fs = [], []
    for v, f in (world_mesh(p, dg) for p in pick(name) if p.type in SOLID):
        n = len(vs)
        vs += [Vector([(into @ p)[i] * size_[i] for i in range(3)]) for p in v]
        fs += [tuple(n + i for i in q) for q in f]
    if not fs:
        raise Bad(f"'{name}' has no geometry")
    mid = (min(v[k] for v in vs) + max(v[k] for v in vs)) / 2
    tree, far = BVHTree.FromPolygons(vs, fs), 0
    for f in fs:
        for p in (sum((vs[i] for i in f), Vector()) / len(f), vs[f[0]]):
            q = p.copy()
            q[k] = 2 * mid - q[k]
            far = max(far, tree.find_nearest(q)[3])
    return far


def gap(a, b, dg):
    sides = [[m for m in (world_mesh(p, dg) for p in pick(n) if p.type in SOLID) if m[1]] for n in (a, b)]
    if not all(sides):
        raise Bad("gap needs two objects with geometry")
    best = math.inf
    for va, fa in sides[0]:
        ta = BVHTree.FromPolygons(va, fa)
        for vb, fb in sides[1]:
            tb = BVHTree.FromPolygons(vb, fb)
            if ta.overlap(tb):
                return 0.0
            best = min(best, min(tb.find_nearest(v)[3] for v in va), min(ta.find_nearest(v)[3] for v in vb))
    return best


def named(spec):
    """Name patterns of the objects a check speaks about."""
    kind, _, rest = spec.partition(":")
    if kind == "manual" or not rest:
        return []
    if kind in ("count", "object"):
        return [rest]
    if kind in ("distance", "gap", "joint"):
        names = rest.split(":")
    elif kind == "angle":
        names = rest.split(":")[:2]
    elif kind in ("origin", "tilt", "moves", "courses", "top"):
        names = rest.split(":")[:1]
    else:
        names = [spec.rpartition(":")[0]]
    plain = [n[:-1] if n.endswith("+") and n not in bpy.data.objects else n for n in names]
    return [re.sub(r"([\[*?])", r"[\1]", n) for n in plain]


def joint(a, b, dg):
    """Largest distance along strip a to b, and where."""
    from mathutils.kdtree import KDTree
    strips = [m for m in (world_mesh(p, dg) for p in pick(a) if p.type in SOLID) if m[1]]
    other = [BVHTree.FromPolygons(*m) for m in (world_mesh(p, dg) for p in pick(b) if p.type in SOLID) if m[1]]
    if not strips or not other:
        raise Bad("joint needs two objects with geometry")
    every = [v for m in strips for v in m[0]]
    reach = max(max(v[k] for v in every) - min(v[k] for v in every) for k in range(3)) / 24
    at = []
    for v, f in strips:
        for i, j in {tuple(sorted((g[k], g[k - 1]))) for g in f for k in range(len(g))}:
            n = min(200, int((v[i] - v[j]).length / (reach / 3)) + 1)
            at += [v[i].lerp(v[j], k / n) for k in range(n + 1)]
    at = at[::len(at) // 6000 + 1]
    away = []
    for p in at:
        near = []
        for t in other:
            q, normal, _, d = t.find_nearest(p)
            near.append(0.0 if (p - q).dot(normal) < 0 and d < reach else d)
        away.append(min(near))
    tree = KDTree(len(at))
    for k, p in enumerate(at):
        tree.insert(p, k)
    tree.balance()      # the far side of the strip is no gap: each place counts with its nearest neighbour
    along = [min(away[k] for _, k, _ in tree.find_range(p, reach)) for p in at]
    k = max(range(len(at)), key=along.__getitem__)
    return along[k], at[k]


def top(rest, dg):
    """Highest point in the world, perhaps within a rectangle seen from above; faces that run across its border count up to it."""
    name, _, box = rest.partition(":")
    try:
        x0, y0, x1, y1 = [float(v) for v in box.replace(",", " ").split()] if box else (-math.inf, -math.inf, math.inf, math.inf)
        good = x0 < x1 and y0 < y1
    except ValueError:
        good = False
    if not good:
        raise Bad("write top:Object or top:Object:x0 y0 x1 y1 in metres, seen from above, smallest first")
    best = -math.inf
    for v, faces in (world_mesh(p, dg) for p in pick(name) if p.type in SOLID):
        for f in faces if box else ():
            poly = [v[i] for i in f]
            for k, side, sign in ((0, x0, 1), (0, x1, -1), (1, y0, 1), (1, y1, -1)):
                out = []
                for a, b in zip(poly, poly[1:] + poly[:1]):
                    da, db = sign * (a[k] - side), sign * (b[k] - side)
                    if da >= 0:
                        out.append(a)
                    if da * db < 0:
                        out.append(a.lerp(b, da / (da - db)))
                poly = out
            best = max([best, *(p.z for p in poly)])
        if not box:
            best = max([best, *(p.z for p in v)])
    if best == -math.inf:
        raise Bad(f"'{name}' has no geometry" + (" in that rectangle" if box else ""))
    return best


def courses(name, dg):
    """Largest slope in degrees of the U direction on upright faces."""
    worst, heights = 0.0, []
    for o in pick(name):
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        if not me.uv_layers:
            raise Bad(f"'{o.name}' has no UVs, so its rows cannot be measured: judge by eye with manual:")
        uv, M = me.uv_layers.active.data, ev.matrix_world
        me.calc_loop_triangles()
        faces = []
        for t in me.loop_triangles:
            p = [M @ me.vertices[i].co for i in t.vertices]
            q = [uv[i].uv for i in t.loops]
            e, f = p[1] - p[0], p[2] - p[0]
            n = e.cross(f)
            (a, b), (c, d) = q[1] - q[0], q[2] - q[0]
            det = a * d - b * c
            if n.length > 0 and abs(n.normalized().z) < .3 and abs(det) > 1e-12:
                faces.append((n.length, (e * d - f * b) / det, (f * a - e * c) / det))
        ev.to_mesh_clear()
        total = sum(k[0] for k in faces)
        for area, u, v in faces:
            if area > .001 * total:
                worst = max(worst, math.degrees(math.asin(min(1, abs(u.normalized().z)))))
                heights.append(v.length)
    if not heights:
        raise Bad(f"'{name}' has no upright faces with UVs")
    if max(heights) > 1.02 * min(heights):
        raise Bad(f"rows of '{name}' are not equally high: one texture repeat is {min(heights):.3f} to {max(heights):.3f} m")
    return worst


def measure(spec, unit, dg):
    """(value in metres or degrees, kind)"""
    kind, _, rest = spec.partition(":")
    if kind == "moves":
        v = moves(rest, unit)
        return (v, "angle") if unit == "deg" else (v * LENGTH[unit], "size")
    if kind == "distance" and rest.count(":") == 1:
        a, b = map(obj, rest.split(":"))
        return (a.matrix_world.translation - b.matrix_world.translation).length, "size"
    if kind == "origin" and rest.count(":") == 1:
        n, a = rest.split(":")
        return obj(n).matrix_world.translation[axis(a)], "position"
    if kind == "symmetry" and rest.count(":") == 1:
        return symmetry(*rest.split(":"), dg), "size"
    if kind == "top" and rest:
        return top(rest, dg), "position"
    if kind == "tilt" and rest.count(":") == 1:
        n, a = rest.split(":")
        return math.degrees(obj(n).matrix_world.to_3x3().col[axis(a)].angle(Vector((0, 0, 1)))), "angle"
    if kind == "gap" and rest.count(":") == 1:
        return gap(*rest.split(":"), dg), "position"
    if kind == "joint" and rest.count(":") == 1:
        d, p = joint(*rest.split(":"), dg)
        where[spec] = f"widest at {p.x:.2f}, {p.y:.2f}, {p.z:.2f}"
        return d, "position"
    if kind == "courses" and rest:
        return courses(rest, dg), "angle"
    if kind == "angle" and rest.count(":") == 2:
        a, b, ax = rest.split(":")
        u, v = (obj(n).matrix_world.to_3x3().col[axis(ax)] for n in (a, b))
        return math.degrees(u.angle(v)), "angle"
    name, _, ax = spec.rpartition(":")
    if not name:
        raise Bad(f"cannot read check '{spec}'")
    return size(name, axis(ax), dg), "size"


def varies(socket, seen=None):
    """Does something with a pattern (texture, vertex colour, geometry, group) feed this input?"""
    for l in socket.links:
        n = l.from_node
        if n.type.startswith("TEX_") or n.type in ("VERTEX_COLOR", "ATTRIBUTE", "NEW_GEOMETRY", "AMBIENT_OCCLUSION", "GROUP", "BEVEL", "SCRIPT"):
            return True
        if any(varies(i) for i in n.inputs if i.is_linked):
            return True
    return False


def image_range(socket):
    """5th and 95th percentile of an image that feeds the input directly, else None."""
    n = socket.links[0].from_node if socket.links else None
    if n is None or n.type != "TEX_IMAGE" or n.image is None or not n.image.has_data and not n.image.packed_file and not n.image.filepath:
        return None
    import numpy as np
    px = np.empty(len(n.image.pixels), np.float32)
    if not len(px):
        return None
    n.image.pixels.foreach_get(px)
    v = px.reshape(-1, n.image.channels)[:, 0]
    return float(np.percentile(v, 5)), float(np.percentile(v, 95))


def check_materials(path, used, fails, warns, manual, component=False):
    """used: {material name: object names}; for one component, materials of other components are no fault"""
    srgb = lambda v: 255 * (12.92 * v if v <= 0.0031308 else 1.055 * max(v, 0) ** (1 / 2.4) - 0.055)
    listed = set()
    for r in read_csv(path, ["material", "base", "metal", "roughness", "coat", "note"]):
        name = r["material"]
        bad = lambda t: fails.append(f"material {name}: {t}")
        eye = lambda t: manual.append(f"material {name}: {t}")
        listed.add(name)
        if name not in used:
            if component:
                continue
            bad("not used on any visible object")
            continue
        m = bpy.data.materials[name]
        node = next((n for n in (m.node_tree.nodes if m.node_tree else []) if n.type == "BSDF_PRINCIPLED"), None)
        if node is None:
            eye("no Principled BSDF, judge it by eye and check the export")
            continue
        get = lambda *names: next((node.inputs[n] for n in names if n in node.inputs), None)
        base, metal, rough, coat = get("Base Color"), get("Metallic"), get("Roughness"), get("Coat Weight", "Clearcoat")
        if r["base"] == "texture":
            if not varies(base):
                bad("base colour is one flat colour, book says texture")
        elif base.is_linked:
            eye(f"base colour comes from nodes, compare it with {r['base']}")
        else:
            is_, should = [srgb(v) for v in base.default_value[:3]], [int(r["base"].lstrip("#")[k:k + 2], 16) for k in (0, 2, 4)]
            if max(abs(p - q) for p, q in zip(is_, should)) > 8:
                bad("base colour is #" + "".join(f"{min(255, round(v)):02x}" for v in is_) + f", book says {r['base']}")
        for label, socket, want in (("metallic", metal, num(r["metal"]) or 0), ("clear coat", coat, num(r["coat"]) or 0)):
            if socket is None:
                continue
            if socket.is_linked:
                eye(f"{label} comes from nodes, book says {want:g}")
            elif abs(socket.default_value - want) > 0.05:
                bad(f"{label} is {socket.default_value:g}, book says {want:g}")
        lo, hi = roughness(r["roughness"]) or (0, 1)
        if not varies(rough):
            value = None if rough.is_linked else rough.default_value
            if not has("uniform", r["note"]):
                bad(f"roughness is one flat value, book says {r['roughness']}")
            elif value is None:
                eye("roughness is a fixed value from nodes")
            elif not lo - .02 <= value <= hi + .02:
                bad(f"roughness {value:g} is outside {r['roughness']}")
        else:
            span = image_range(rough)
            if span is None:
                eye(f"roughness comes from nodes, does it run from {lo:g} to {hi:g}?")
            elif span[1] < lo or span[0] > hi or span[1] - span[0] < 0.02:
                bad(f"roughness map runs from {span[0]:.2f} to {span[1]:.2f}, book says {r['roughness']}")
    for name in sorted(set(used) - listed):
        fails.append(f"material {name or '(none)'}: on {', '.join(sorted(used[name])[:3])}, but not in the material book")


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("book")
    for n in ("--blend", "--low", "--parts", "--materials", "--landmarks"):
        ap.add_argument(n)
    ap.add_argument("--tol", type=float, default=0.01); ap.add_argument("--tol-deg", type=float, default=0.5)
    ap.add_argument("--tol-pos", type=float, default=0.001); ap.add_argument("--max-tris", type=int)
    ap.add_argument("--offset", type=float, nargs=2, default=(0, 0))
    ap.add_argument("--component", action="append", default=[]); ap.add_argument("--partial", action="store_true")
    ap.add_argument("--merged", action="store_true")
    ap.add_argument("--edges", action="append", default=[]); ap.add_argument("--sharp-ok", action="append", default=[])
    a = ap.parse_args(argv)
    if a.max_tris and not a.low:
        ap.error("--max-tris needs --low COLLECTION, else the high-poly model is counted too")
    exported = False
    if a.blend:
        path, kind = os.path.abspath(a.blend), os.path.splitext(a.blend)[1].lower()
        if not os.path.exists(path):
            sys.exit(f"{a.blend} does not exist")
        exported = kind != ".blend"
        if exported:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            if kind in (".glb", ".gltf"):
                bpy.ops.import_scene.gltf(filepath=path)
            elif kind == ".fbx":
                bpy.ops.import_scene.fbx(filepath=path)
            else:
                sys.exit("--blend takes .blend, .glb, .gltf or .fbx")
        else:
            bpy.ops.wm.open_mainfile(filepath=path)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    for i in dg.object_instances:
        if i.is_instance and i.parent and i.object.original != i.parent.original:
            placed[i.object.original.name].append((i.parent.original.name, i.matrix_world.copy()))
    fails, warns, manual, loose = [], [], [], []
    checked = total = 0
    inside = lambda part: not a.component or any(part.startswith(c.rstrip("/") + "/") for c in a.component)

    counts, everywhere, own = [], [], []     # own: patterns of the chosen components
    if a.parts:
        for r in read_csv(a.parts, ["component", "feature", "count", "object", "state"]):
            if r["state"] != "left_out":
                everywhere.append(r["object"])
                own += [r["object"]] if inside(r["component"] + "/") else []
    if a.landmarks:
        everywhere += [re.sub(r"([\[*?])", r"[\1]", r["object"]) for r in read_csv(a.landmarks, ["object"])]
    for r in read_csv(a.book, ["id", "part", "value", "unit", "status", "shape", "check"]):
        if r["status"] in ("unknown", "left_out"):
            continue
        everywhere += named(r["check"])
        if not inside(r["part"]):
            continue
        own += named(r["check"])
        if r["check"].startswith("object:"):
            counts.append((r, True))
            continue
        if r["check"].startswith("count:"):
            counts.append((r, False))
            total += 1
            continue
        total += 1
        label, spec, unit = f"{r['id']} {r['part']}", r["check"], r["unit"]
        if unit == "text" or spec.startswith("manual:"):
            manual.append(f"{label}: {r['value']} {spec[7:]}".rstrip())
            continue
        if not spec:
            (fails if r["shape"] == "yes" else loose).append(f"{label}: not checked, fill the check column")
            continue
        try:
            if unit not in LENGTH and unit != "deg":
                raise Bad(f"unit '{unit}' cannot be measured, use manual:")
            got, kind = measure(spec, unit, dg)
            dg = bpy.context.evaluated_depsgraph_get()
            if (kind == "angle") != (unit == "deg"):
                raise Bad(f"unit '{unit}' does not fit this check")
            if num(r["value"]) is None:
                raise Bad(f"value '{r['value']}' is not a number")
            f = 1 if unit == "deg" else LENGTH[unit]
            want = num(r["value"]) * f
        except Missing as e:
            (loose if a.partial or a.merged else fails).append(f"{label}: {e}")
            continue
        except Bad as e:
            fails.append(f"{label}: {e}")
            continue
        checked += 1
        tol = (num(r.get("tol")) or 0) * f or {"angle": a.tol_deg, "position": a.tol_pos, "size": a.tol * abs(want)}[kind]
        if abs(got - want) > tol * 1.0001 + 1e-6:
            s = (lambda v: f"{v:.2f} deg") if kind == "angle" else (lambda v: f"{v * 1000:.2f} mm")
            fails.append(f"{label} [{spec}]: want {s(want)}, got {s(got)}, difference {s(got - want)}, allowed {s(tol)}" + (f", {where[spec]}" if spec in where else ""))

    # everything that really renders, instances included
    low = None
    if a.low:
        coll = bpy.data.collections.get(a.low)
        if coll is None:
            fails.append(f"collection '{a.low}' does not exist")
        low = {o.name for o in coll.all_objects} if coll else set()
    shown, budget = collections.Counter(), collections.Counter()
    for i in dg.object_instances:
        o = i.object.original
        by = i.parent.original if i.is_instance and i.parent else o      # what is scattered may be hidden itself
        if o.type not in SOLID or by.hide_render or not i.show_self or i.is_instance and o == by:
            continue
        shown[o.name] += 1
        if low is None or o.name in low or (i.is_instance and i.parent and i.parent.original.name in low):
            budget[o.name] += 1
    holes = [o.name[4:] for o in bpy.data.objects if o.name.startswith("CUT_") and o.name[4:] not in shown]
    count = lambda pattern: sum(n for name, n in shown.items() if fnmatch.fnmatchcase(name, pattern)) + sum(fnmatch.fnmatchcase(h, pattern) for h in holes)
    tris, used = 0, collections.defaultdict(set)
    hits = lambda name, patterns: any(fnmatch.fnmatchcase(name, p) for p in patterns)
    mine = lambda name: not a.component or hits(name, own)
    later = lambda name: loose if a.partial or not mine(name) else fails      # another component may be unfinished

    for r, only in counts:
        label, pattern, n = f"{r['id']} {r['part']}", r["check"].partition(":")[2], 0
        n = count(pattern)
        if len(re.sub(r"\[.*?\]|[*?]", "", pattern)) < 3:
            fails.append(f"{label}: pattern '{pattern}' is too wide, it would account for anything")
        elif only and not n:
            (loose if a.partial or a.merged else fails).append(f"{label}: no visible object '{pattern}'")
        elif only:
            manual.append(f"{label}: {n} x {pattern}, judge by eye")
        else:
            checked += 1
            if r["unit"] != "count" or n != num(r["value"]):
                (loose if (a.partial or a.merged) and not n else fails).append(f"{label}: book says {r['value']} {r['unit']}, model has {n} ({pattern})")
    everywhere = [p for p in everywhere if len(re.sub(r"\[.*?\]|[*?]", "", p)) >= 3 or p in bpy.data.objects]
    by_photo = collections.defaultdict(list)
    copies = {}
    for name in sorted(shown):
        first = re.sub(r"\.\d{4}$", "", name)      # what export_model.py made of a placed part
        if first != name and first in shown and bpy.data.objects[first].data.name.split(".")[0] == bpy.data.objects[name].data.name.split(".")[0]:
            copies[name] = first
            continue
        if not hits(HELPER.sub("", name), everywhere) and not name.upper().startswith("PLACEHOLDER"):
            seen = evidence(bpy.data.objects[name])
            if seen:
                by_photo[seen].append(name)
                continue
            (loose if a.partial or a.component else fails).append(f"object {name}: in no row of the book, so without a source. Add its row or evidence, or remove it")
    for k, names in sorted(by_photo.items()):
        manual.append(f"{len(names)} objects rest on {k} alone, estimated and not measured: {', '.join(names[:4])}{' ...' if len(names) > 4 else ''}")
    for name, places in sorted(placed.items()):
        by = [m.to_scale().x / (bpy.data.objects[name].matrix_world.to_scale().x or 1) for _, m in places]
        if shown[name] and max(by) - min(by) > 1e-3 or by and abs(by[0] - 1) > 1e-3:
            manual.append(f"{name}: placed {len(by)} times at {min(by):.2f} to {max(by):.2f} of its size. Does a source show that spread?")

    for name in shown:
        o = bpy.data.objects[name]
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        tris += len(me.loop_triangles) * budget[name]
        for k in {p.material_index for p in me.polygons}:
            m = me.materials[k] if k < len(me.materials) else None
            if mine(name):
                used[m.original.name if m else ""].add(name)
            elif m and m.name.upper().startswith("PLACEHOLDER"):
                loose.append(f"material {m.name}: still a placeholder, outside this component")
            nodes = m.node_tree.nodes if m and m.node_tree else []
            if o.type == "MESH" and not me.uv_layers and any(n.type == "TEX_IMAGE" and not n.inputs["Vector"].is_linked for n in nodes):
                later(name).append(f"{name}: material {m.name} uses an image, but the mesh has no UVs")
        if budget[name] and low is not None and o.type == "MESH" and not me.uv_layers:
            warns.append(f"{name}: no UVs, so nothing can be baked onto it")
        if o.type == "MESH" and not exported:      # exports split vertices at seams, which says nothing about holes
            bm = bmesh.new(); bm.from_mesh(me)
            open_edges = sum(1 for e in bm.edges if not e.is_manifold)
            of = lambda names: any(n == "all" or name == n or name.startswith(n + ".") or fnmatch.fnmatchcase(name, n) for n in names)
            if of(a.edges) and not of(a.sharp_ok) and bm.verts:
                big = max(max(v.co[k] for v in bm.verts) - min(v.co[k] for v in bm.verts) for k in range(3))
                razor = 0.0
                for e in bm.edges:
                    if len(e.link_faces) != 2 or e.calc_face_angle_signed(0) < math.radians(60):
                        continue
                    span = e.calc_length()
                    if span > 1e-12 and min(f.calc_area() for f in e.link_faces) / span > .02 * big:      # why: on a strip narrower than this no rounding shows
                        razor += span
                tiny = [m.width * max(map(abs, o.matrix_world.to_scale())) for m in o.modifiers if m.type == "BEVEL" and m.width * max(map(abs, o.matrix_world.to_scale())) < 5e-5]
                if tiny:      # why: 0.05 mm; under that it is there for the check, not for the light
                    later(name).append(f"{name}: a bevel of {tiny[0] * 1000:.4f} mm rounds nothing. Read the real radius from a close-up")
                if razor > .25 * big:      # why: a few short corners are no look; a quarter of its size is
                    sc_ = max(map(abs, o.matrix_world.to_scale()))
                    later(name).append(f"{name}: {razor * sc_ * 1000:.0f} mm of razor-sharp edges. Real edges are rounded or chamfered, which is what catches the light: "
                                       f"give it modifiers: [{{type: BEVEL, width: $edge}}] or the bevel of its part, with the radius from a close-up. Sharp in the photos too? tags: [sharp_edges]")
            bm.free()
            if open_edges:
                warns.append(f"{name}: {open_edges} non-manifold edges (fine only for intentional open surfaces)")
        ev.to_mesh_clear()
        sc = o.matrix_world.to_scale()
        if o.matrix_world.determinant() < 0:
            warns.append(f"{name}: mirrored, check normals and text after export")
        same = max(map(abs, sc)) - min(map(abs, sc)) < 1e-4
        if any(abs(abs(s) - 1) > 1e-4 for s in sc) and not (same and o.data.users > 1):
            later(name).append(f"{name}: scale not applied ({', '.join(f'{s:.3g}' for s in sc)})")

    for kind, names in (("object", shown), ("material", used)):
        for n in sorted(names):
            if n.upper().startswith("PLACEHOLDER"):
                (loose if a.partial or a.component and kind == "object" else fails).append(f"{kind} {n}: still a placeholder")

    if a.parts:
        for r in read_csv(a.parts, ["component", "feature", "count", "object", "state"]):
            if r["state"] == "left_out" or not inside(r["component"] + "/"):
                continue
            n = count(r["object"])
            if n != (num(r["count"]) or 0):
                fails.append(f"{r['component']}/{r['feature']}: photos show {r['count']}, model has {n} ({r['object']})")
    if a.landmarks:
        for r in read_csv(a.landmarks, ["name", "x", "y", "object"]):
            o = bpy.data.objects.get(r["object"])
            if o is None or not any(shown[p.name] for p in family(o)):
                fails.append(f"landmark {r['name']}: object '{r['object']}' is not in the model")
                continue
            x, y = num(r["x"]), num(r["y"])
            at = o.matrix_world.translation
            away = math.inf if x is None or y is None else math.hypot(at.x + a.offset[0] - x, at.y + a.offset[1] - y)
            if away > 1:
                fails.append(f"landmark {r['name']}: stands {away:.1f} m from its position (scene with a local origin? use --offset)")
            tall = num(r.get("height"))
            if tall:
                z = [v.z for p in family(o) for v in world_mesh(p, dg)[0]]
                if abs(max(z) - min(z) - tall) > 0.1 * tall:
                    fails.append(f"landmark {r['name']}: {max(z) - min(z):.1f} m high, should be {tall:g} m")
    if a.materials:
        check_materials(a.materials, used, fails, warns, manual, bool(a.component))
    if a.low and not tris:
        fails.append(f"collection '{a.low}' holds no visible geometry")
    if a.max_tris and tris > a.max_tris:
        fails.append(f"triangles {tris} over budget {a.max_tris}")
    if not checked:
        fails.append("no dimension was checked")
    for tag, items in (("WARN", warns), ("OPEN", loose), ("HAND", manual), ("FAIL", fails)):
        for x in items:
            print(tag, x)
    print(f"RESULT {checked} of {total} rows measured, {len(manual)} by hand, {len(loose)} open, "
          f"{tris} triangles{' in ' + a.low if a.low else ''}, {len(fails)} failures")
    sys.stdout.flush()
    sys.exit(1 if fails else 0)


main()
