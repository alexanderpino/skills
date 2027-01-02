"""Shapes that Blender makes itself, ready to use as part: native.box, native.extrude, ... No own algorithms.
Every shape stands on z = 0 around x = y = 0, unless said otherwise. Lengths in metres.
detail is the largest distance between a round shape and its facets; without it facets lie at most 0.5 mm from the circle, with 64 segments or more.
UVs are in metres and v runs up, so one tiling texture has the same scale on every part. On a cone or sphere it is stretched
where the shape is narrower than its widest place; on a round sweep they run from 0 to 1."""
import json, math

import bmesh, bpy
from mathutils import Matrix, Vector


def read_json(path):
    """not from common.py: a project may have a parts/common.py of its own, and that one would be found first"""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def around(radius, detail=None, segments=None):
    """Segments of a circle, from how far its facets may lie from the true circle (detail, in m): so a large circle gets more.
    Without detail: half a millimetre, and never fewer than 64 (32 for what is under a centimetre). Always a multiple of 4, so that its width and depth are exact."""
    if segments:
        return max(3, round(segments))
    n = math.pi / math.acos(max(-1, 1 - min(detail or .0005, radius) / radius)) if radius > 0 else 8      # why: 0.5 mm, unseen from a metre
    return max(8 if detail else 32 if radius < .005 else 64, min(4096, 4 * math.ceil(n / 4 - 1e-9)))


def unwrap(bm, radius=None):
    """UVs in metres: every face flat, u level and v up the slope. With a radius u runs around the z axis instead."""
    for k in [k for k in bm.loops.layers.uv.keys() if k != "UVMap"]:
        bm.loops.layers.uv.remove(bm.loops.layers.uv[k])
    uv = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")      # one name, so that wall and cut-out share it
    for f in bm.faces:
        n = f.normal if f.normal.length else f.calc_center_median().normalized()
        if abs(n.z) > .999 or radius and abs(n.z) > .99:      # why: lies flat
            for l in f.loops:
                l[uv].uv = l.vert.co.x, l.vert.co.y
            continue
        side = Vector((-n.y, n.x, 0)).normalized()
        up = n.cross(side)
        mid = f.calc_center_median()
        at = math.atan2(mid.y, mid.x)
        for l in f.loops:
            p = l.vert.co
            u = p.dot(side)
            if radius:
                turn = math.atan2(p.y, p.x) - at if math.hypot(p.x, p.y) > 1e-9 else 0
                u = (at + (turn + math.pi) % (2 * math.pi) - math.pi) * radius
            l[uv].uv = u, p.dot(up)
    return bm


def smooth(bm):
    """Round looks round: only edges sharper than 30 degrees stay sharp."""
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(30)      # why: the usual angle for this in Blender
    return bm


def rounding(width, detail=None):
    """Segments of a rounded edge that wide, for a BEVEL modifier: a quarter circle by the same rule. A small one stays a chamfer."""
    fine = min(detail or .0005, width)
    return max(1, min(64, math.ceil(math.pi / 4 / math.acos(1 - fine / width) - 1e-9))) if width > 0 else 1


def _bend(pieces, detail, closed):
    """Points on Bezier pieces, so many that no chord lies further than detail from the curve."""
    out = []
    for p in pieces:
        a, b, c, d = (Vector((*q, *(0,) * (3 - len(q)))) for q in p)
        bow = max((a - 2 * b + c).length, (b - 2 * c + d).length)
        n = max(1, math.ceil(math.sqrt(.75 * bow / detail)))      # why: the bound for a cubic
        for k in range(n):
            t = k / n
            q = (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d
            out.append(list(q)[:len(p[0])])
    return out if closed else out + [list(pieces[-1][3])]


def _points(outline, detail=None):
    """A list of points, or a file of trace_outline.py (mm), fit_curve.py or {"unit": "m", "points": [...]}. Returns (outer, holes).
    detail: how far a chord may lie from a Bezier curve, 0.1 mm when not given."""
    if isinstance(outline, str):
        d = read_json(outline)
        by = {"m": 1, "cm": .01, "mm": .001}[d.get("unit", "mm")]      # why: units
        if "bezier" in d:
            fine = detail or .0001      # why: a tenth of a millimetre is out of sight
            scale = lambda ps: [[[a * by for a in q] for q in p] for p in ps]
            return _bend(scale(d["bezier"]), fine, d.get("closed", True)), [_bend(scale(h), fine, True) for h in d.get("bezier_holes", [])]
        return [[a * by for a in p] for p in d["points"]], [[[a * by for a in p] for p in h] for h in d.get("holes", [])]
    return outline, []


def _shapes(outline, detail=None):
    """[(outer, holes)]: one of an outline, more of a file of trace_mark.py (letters)."""
    if isinstance(outline, str):
        d = read_json(outline)
        if "shapes" in d:
            by = {"m": 1, "cm": .01, "mm": .001}[d.get("unit", "mm")]      # why: units
            fine = detail or .00001      # why: letters are small and looked at closely
            line = lambda ps: _bend([[[a * by for a in q] for q in p] for p in ps], fine, True)
            return [(line(e["bezier"]), [line(h) for h in e.get("bezier_holes", [])]) for e in d["shapes"]]
    return [_points(outline, detail)]


def _curve(lines, closed, dims="3D"):
    c = bpy.data.curves.new("curve", "CURVE")
    c.dimensions = dims
    for points in lines:
        s = c.splines.new("POLY")
        s.points.add(len(points) - 1)
        for p, q in zip(s.points, points):
            p.co = (*q, *(0,) * (3 - len(q)), 1)
        s.use_cyclic_u = closed
    return c


def box(width, depth, height, pivot=(0, 0, -1)):
    """pivot: where the origin lies, from -1 to 1 along x, y and z. A door leaf: [-1, 0, -1]; a beam in a wall: [0, 1, 0]."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co = [(c - p / 2) * s for c, p, s in zip(v.co, pivot, (width, depth, height))]
    bm.normal_update()
    return unwrap(bm)


def plate(width, depth, height, corner, detail=None):
    """A slab with rounded corners, seen from above: pickup, lid, sign, table top. corner = half the depth gives round ends."""
    n, pts = around(corner, detail) // 4, []
    for cx, cy, a0 in ((1, 1, 0), (-1, 1, 1), (-1, -1, 2), (1, -1, 3)):
        for k in range(n + 1):
            a = math.pi / 2 * (a0 + k / n)
            p = cx * (width / 2 - corner) + corner * math.cos(a), cy * (depth / 2 - corner) + corner * math.sin(a)
            if not pts or math.dist(p, pts[-1]) > 1e-7:
                pts.append(p)
    return extrude(pts, height)


def wall(width, height, depth):
    """A facade: from x = 0 to width, z = 0 to height, outside at y = 0 looking to -y. Made for hosts and at {s, z, out}."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co = (v.co.x + .5) * width, (v.co.y + .5) * depth, (v.co.z + .5) * height
    bm.normal_update()
    return unwrap(bm)


def _slice(profile, arc, facing, n, ring=False):
    """Solid piece of a turned shape: arc degrees of it, its middle looking in direction facing. profile: [distance from the axis,
    height]; it is closed along the axis, or in itself when it is a ring."""
    if not 0 < arc < 360:
        raise ValueError(f"arc is in degrees, above 0 and below 360 (leave it out for the whole), not {arc:g}")
    if not ring:
        profile = [(0, profile[0][1])] * (profile[0][0] > 1e-9) + [tuple(p) for p in profile] + [(0, profile[-1][1])] * (profile[-1][0] > 1e-9)
    n, bm, rows = max(1, math.ceil(n * arc / 360)), bmesh.new(), []
    for k in range(n + 1):
        t = math.radians(facing + arc * (k / n - .5))
        rows.append([bm.verts.new((r * math.cos(t), r * math.sin(t), z)) for r, z in profile])
    m = len(profile)
    for a, b in zip(rows, rows[1:]):
        for i in range(m if ring else m - 1):
            j = (i + 1) % m
            bm.faces.new((a[i], a[j], b[j], b[i]))
    bm.faces.new(rows[0])
    bm.faces.new(rows[-1][::-1])
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-7)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    return smooth(unwrap(bm, max(r for r, _ in profile)))


def cylinder(diameter, height, top=None, detail=None, segments=None, arc=None, facing=0):
    """Also a cone: top is the diameter above. arc: only so many degrees of it, its middle looking in direction facing (degrees
    from x): 180 is an apse or, laid down, a barrel vault. The flat sides run to the axis."""
    top = diameter if top is None else top
    if arc is not None:
        return _slice([(diameter / 2, 0), (top / 2, height)], arc, facing, around(max(diameter, top) / 2, detail, segments))
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=around(max(diameter, top) / 2, detail, segments), radius1=diameter / 2, radius2=top / 2, depth=height)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, height / 2))
    bm.normal_update()
    return smooth(unwrap(bm, max(diameter, top) / 2))


def prism(sides, across, height, face=0):
    """Tower with sides: across is measured between two faces, face is the direction in degrees in which one of them looks."""
    bm = bmesh.new()
    r = across / 2 / math.cos(math.pi / sides)
    bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=r, radius2=r, depth=height)
    bm.verts.ensure_lookup_table()
    now = math.atan2(bm.verts[0].co.y, bm.verts[0].co.x)
    bmesh.ops.rotate(bm, verts=bm.verts, matrix=Matrix.Rotation(math.radians(face) + math.pi / sides - now, 3, "Z"))
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, height / 2))
    bm.normal_update()
    return unwrap(bm)


def torus(diameter, thickness, detail=None, segments=None, arc=None, facing=0):
    """Ring around its own middle, lying flat; diameter is that of the heart line. arc: only so many degrees, as an arch or a handle."""
    if not 0 < thickness < diameter:
        raise ValueError(f"a ring of {diameter:g} cannot be {thickness:g} thick")
    n, m = around((diameter + thickness) / 2, detail, segments), max(8, around(thickness / 2, detail, segments and max(8, segments // 3)))
    rim = [(diameter / 2 + thickness / 2 * math.cos(2 * math.pi * k / m), thickness / 2 * math.sin(2 * math.pi * k / m)) for k in range(m)]
    if arc is not None:
        return _slice(rim, arc, facing, n, True)
    bm = bmesh.new()
    rows = [[bm.verts.new((r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z)) for r, z in rim] for k in range(n)]
    for k in range(n):
        for i in range(m):
            a, b, j = rows[k], rows[(k + 1) % n], (i + 1) % m
            bm.faces.new((a[i], b[i], b[j], a[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    return smooth(unwrap(bm, diameter / 2))


def sphere(diameter, detail=None, segments=None, arc=None, facing=0, bottom=-90, top=90):
    """Around its own middle. arc: only so many degrees around, its middle looking in direction facing: 180 is half a ball standing up.
    bottom, top: from and to which latitude in degrees: bottom 0 is a dome."""
    n = around(diameter / 2, detail, segments)
    if arc is not None or bottom > -90 or top < 90:
        if not -90 <= bottom < top <= 90:
            raise ValueError("a sphere runs from bottom to top, between -90 and 90 degrees")
        k = max(2, math.ceil(n / 2 * (top - bottom) / 180))
        side = [(diameter / 2 * math.cos(t), diameter / 2 * math.sin(t)) for t in (math.radians(bottom + (top - bottom) * i / k) for i in range(k + 1))]
        side = [(0 if r < 1e-9 else r, z) for r, z in side]
        return _slice(side, arc, facing, n) if arc is not None else lathe(side, segments=n)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=n, v_segments=n // 2, radius=diameter / 2)
    bm.normal_update()
    return smooth(unwrap(bm, diameter / 2))


def extrude(outline, height, upright=False, holes=None, detail=None, bevel=0, grow=0):
    """Outline (file or points [x, y]) with thickness. upright: the outline stands in x and z and goes back to y = height, for walls.
    bevel: slanted edge of that width, within the outline and the height: for raised letters use this, no BEVEL modifier, which stops at the
    shortest edge of a curve. grow: the outline moved outward, for a border of even width around a logo."""
    lines = []
    for outer, inside in _shapes(outline, detail):
        lines += [outer, *inside]
    c = _curve([*lines, *(holes or [])], True, "2D")
    if bevel * 2 >= height:
        raise ValueError(f"a bevel of {bevel} on both faces does not fit in a height of {height}")
    c.fill_mode, c.extrude, c.bevel_depth, c.offset = "BOTH", height / 2 - bevel, bevel, grow - bevel
    bm = _to_bmesh(c)
    for v in bm.verts:
        x, y, z = v.co
        v.co = (x, height / 2 - z, y) if upright else (x, y, z + height / 2)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    return smooth(unwrap(bm))


def _to_bmesh(curve):
    o = bpy.data.objects.new("curve", curve)
    bm = bmesh.new()
    bm.from_mesh(o.to_mesh())
    o.to_mesh_clear()
    bpy.data.objects.remove(o)
    bpy.data.curves.remove(curve)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    return bm


def sweep(points, diameter=None, profile=None, closed=False, detail=None, segments=None, flow=False):
    """A string, cable, gutter or moulding along points [x, y, z] (for instance a path of anchors). Round: stays a Blender curve.
    With a profile of points [to the right when you walk along the path, up]: a mesh with mitred corners.
    flow: a smooth line through the points (cable, hose, handrail, road), as fine as detail asks; without it the path has corners."""
    if flow:
        points = [r[0] for r in _between([[(*p, *(0,) * (3 - len(p)))] for p in points], None, closed, detail or .0005)]
    if profile is None:
        c = _curve([points], closed)
        c.twist_mode, c.use_fill_caps = "Z_UP", not closed
        c.bevel_depth, c.bevel_resolution = diameter / 2, (around(diameter / 2, detail, segments) - 4) // 2
        return c
    at = [Vector((*p, *(0,) * (3 - len(p)))) for p in points]
    shape, n, rings = _points(profile, detail)[0], len(at), []
    if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(shape, shape[1:] + shape[:1])) < 0:
        shape = shape[::-1]
    step = [(at[(k + 1) % n] - at[k]).normalized() for k in range(n if closed else n - 1)]
    for k in range(n):
        ways = [step[(k - 1) % n], step[k]] if closed else [step[max(k - 1, 0)], step[min(k, n - 2)]]
        sides = [w.cross(Vector((0, 0, 1))).normalized() if abs(w.z) < .999 else Vector((1, 0, 0)) for w in ways]      # why: straight up has no side
        ups = [a.cross(w) for a, w in zip(sides, ways)]
        side, up = ((a + b) / max(.1, 1 + a.dot(b)) for a, b in (sides, ups))
        rings.append([at[k] + side * x + up * z for x, z in shape])
    return loft(rings, around=closed)


def _between(rings, steps, around, detail=None):
    """Extra cross-sections on a smooth line through the given ones. steps None: so many that no chord lies further than detail from it."""
    P, n, out = [[Vector(p) for p in r] for r in rings], len(rings), []
    for i in range(n if around else n - 1):
        pick = (lambda k: P[k % n]) if around else (lambda k: P[min(max(k, 0), n - 1)])
        a, b, c, d = (pick(k) for k in (i - 1, i, i + 1, i + 2))
        far = lambda p, q: max(max((x - y).length for x, y in zip(p, q)), 1e-9)
        l0, l1, l2 = far(a, b), far(b, c), far(c, d)
        lines, bow = [], 0.0
        for p, q, u, v in zip(a, b, c, d):
            m0 = (u - q) if p == q else ((q - p) / l0 * l1 + (u - q) / l1 * l0) / (l0 + l1) * l1      # slopes that respect uneven spacing
            m1 = (u - q) if v == u else ((u - q) / l1 * l2 + (v - u) / l2 * l1) / (l1 + l2) * l1
            lines.append((q, m0, u, m1))
            bow = max(bow, (u - q - m0 * 2 / 3 - m1 / 3).length, (u - q - m0 / 3 - m1 * 2 / 3).length)      # as Bezier handles, see _bend
        parts = max(1, math.ceil(math.sqrt(.75 * bow / detail) - 1e-9)) if steps is None else steps + 1
        for s in range(parts):
            t, row = s / parts, []
            for q, m0, u, m1 in lines:
                row.append((2 * t ** 3 - 3 * t * t + 1) * q + (t ** 3 - 2 * t * t + t) * m0 + (3 * t * t - 2 * t ** 3) * u + (t ** 3 - t * t) * m1)
            out.append(row)
    return out if around else out + [P[-1]]


def loft(rings, around=False, caps=True, between=0, flow=False, detail=None):
    """Surface from cross-section to cross-section: necks, hulls, limbs, mouldings. rings: lists of equally many points [x, y, z],
    in the same order. around: the last joins the first. flow: a smooth surface through the sections, for a panel, hull or body of
    which a few were measured, with as many extra ones as detail asks; between: a fixed number of extra ones instead."""
    n = len(rings[0])
    if any(len(r) != n for r in rings):
        raise ValueError(f"every cross-section needs the same number of points, not {sorted({len(r) for r in rings})}")
    if between or flow:
        rings = _between(rings, between or None, around, detail or .0005)
    bm = bmesh.new()
    vs = [[bm.verts.new(p) for p in r] for r in rings]
    skin = []
    for j, (a, b) in enumerate(zip(vs, vs[1:] + (vs[:1] if around else []))):
        for k in range(n):
            skin.append((bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k])), j, k))
    if caps and not around:
        bm.faces.new(vs[0][::-1])
        bm.faces.new(vs[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    unwrap(bm)      # the caps; the skin gets one piece: u around, v along, in metres, so that grain runs on from ring to ring
    uv = bm.loops.layers.uv["UVMap"]
    pts = [[Vector(p) for p in r] for r in rings]
    us = [[0.0] for _ in pts]
    for r, u in zip(pts, us):
        for k in range(n):
            u.append(u[-1] + (r[(k + 1) % n] - r[k]).length)
    along = [0.0]
    for a, b in zip(pts, pts[1:] + (pts[:1] if around else [])):
        along.append(along[-1] + sum((q - p).length for p, q in zip(a, b)) / n)
    last = len(pts) - 1
    for f, j, k in skin:
        j2 = j + 1 if j < last else 0
        corner = {a_: (us[j_][k_], along[j + d_]) for a_, j_, k_, d_ in ((vs[j][k], j, k, 0), (vs[j][(k + 1) % n], j, k + 1, 0), (vs[j2][(k + 1) % n], j2, k + 1, 1), (vs[j2][k], j2, k, 1))}
        for l in f.loops:
            l[uv].uv = corner[l.vert]
    return smooth(bm)


def text(body, size, depth, font=None):
    """Letters lying flat, read from above, centred on the origin. font: a file .ttf or .otf, otherwise Blender's own."""
    c = bpy.data.curves.new("text", "FONT")
    c.body, c.size, c.extrude, c.align_x, c.align_y = str(body), size, depth / 2, "CENTER", "CENTER"
    if font:
        c.font = bpy.data.fonts.load(font)
    bm = _to_bmesh(c)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, depth / 2))
    return unwrap(bm)


def lathe(profile, detail=None, segments=None, arc=None, facing=0):
    """Turned shape: points [distance from the axis, height] from bottom to top, spun around z. arc and facing as for a cylinder."""
    pts = _points(profile, detail)[0]
    if arc is not None:
        return _slice(pts, arc, facing, around(max(r for r, _ in pts), detail, segments))
    bm = bmesh.new()
    vs = [bm.verts.new((r, 0, z)) for r, z in pts]
    es = [bm.edges.new(p) for p in zip(vs, vs[1:])]
    bmesh.ops.spin(bm, geom=vs + es, cent=(0, 0, 0), axis=(0, 0, 1), angle=2 * math.pi, steps=around(max(r for r, _ in pts), detail, segments), use_merge=True)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-7)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return smooth(unwrap(bm, max(r for r, _ in pts)))


def screw(head, height, drive="slot", slot=0.0, depth=0.0, round_=0.0, edge=0.0, detail=None):
    """Head of a screw, its seat at z = 0. head: diameter, height: of its rim above the seat; round_: how far the middle stands higher.
    drive: slot, cross or hex; slot: width of the slot (hex: across the flats), depth: how deep. edge: rounding of the rim.
    Lay the slot with turn, never all the same way. A countersunk one: sink the node, and give the ground its hole."""
    n = 8 if round_ else 1
    rim = height - edge
    line = [(0, 0), (head / 2, 0), (head / 2, rim)] + [(head / 2 - edge * (1 - math.cos(a)), rim + edge * math.sin(a)) for a in (math.pi / 6 * k for k in (1, 2, 3)) if edge]
    top, r = line[-1][1], line[-1][0]
    line += [(r * (1 - k / n), top + round_ * (1 - (1 - k / n) ** 2)) for k in range(1, n + 1)]
    bm = lathe(line, detail)
    if not slot or not depth:
        return bm
    high = top + round_
    cut = [prism(6, slot, depth * 2)] if drive == "hex" else [box(head * (1.2 if drive == "slot" else .6), slot, depth * 2), box(slot, head * .6, depth * 2)][:1 if drive == "slot" else 2]
    a = bpy.data.meshes.new("head"); bm.to_mesh(a); bm.free()
    o = bpy.data.objects.new("head", a); bpy.context.scene.collection.objects.link(o)
    tools = []
    for c in cut:
        lo = min(v.co.z for v in c.verts)
        bmesh.ops.translate(c, verts=c.verts, vec=(0, 0, high - depth - lo))
        m = bpy.data.meshes.new("cut"); c.to_mesh(m); c.free()
        t = bpy.data.objects.new("cut", m); bpy.context.scene.collection.objects.link(t); tools.append(t)
        k = o.modifiers.new("cut", "BOOLEAN"); k.object, k.operation, k.solver = t, "DIFFERENCE", "EXACT"
    bpy.context.view_layer.update()
    done = bmesh.new(); e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); done.from_mesh(e.to_mesh()); e.to_mesh_clear()
    for x in [o, *tools]:
        m = x.data; bpy.data.objects.remove(x); bpy.data.meshes.remove(m)
    done.normal_update()
    return smooth(unwrap(done))


def arch_line(width, height, arch="flat", detail=None, bar=0):
    """Outline [x, z] of an opening, counter-clockwise from the bottom left. bar: the same line, that much further inside."""
    w, top = width / 2 - bar, height - bar
    if arch == "flat":
        head = [(w, top), (-w, top)]
    elif height < (width / 2 if arch == "round" else width * math.sin(math.pi / 3)) - 1e-9:
        raise ValueError(f"a {arch} arch {width:g} wide cannot be only {height:g} high")
    elif arch == "round":
        n, z = around(width / 2, detail) // 2, height - width / 2
        head = [(w * math.cos(math.pi * k / n), z + w * math.sin(math.pi * k / n)) for k in range(n + 1)]
    elif arch == "pointed":
        n, z, r = around(width, detail) // 6 + 1, height - width * math.sin(math.pi / 3), width - bar
        end = math.acos(width / 2 / r)
        right = [(-width / 2 + r * math.cos(end * k / n), z + r * math.sin(end * k / n)) for k in range(n + 1)]
        head = right + [(-x, y) for x, y in right[-2::-1]]
    else:
        raise ValueError(f"arch is flat, round or pointed, not {arch}")
    return [(-w, bar), (w, bar), *head]


def hole(width, height, depth, arch="flat", detail=None):
    """What an opening removes from a wall: bottom in the middle at (0, 0), from in front of the face (y = 0) to depth behind it.
    arch: flat, round (half circle on top), pointed. height is the whole height."""
    out = depth / 10 + .01      # why: only sticks out in front so that the cut is clean
    bm = extrude(arch_line(width, height, arch, detail), depth + out, upright=True)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, -out, 0))
    return bm


def frame(width, height, bar, depth, arch="flat", detail=None):
    """Frame of a window or door that follows the same arch as hole; bar is how wide it looks from the front. Goes back from y = 0."""
    return extrude(arch_line(width, height, arch, detail), depth, upright=True, holes=[arch_line(width, height, arch, detail, bar)])


def pane(width, height, bar, depth, arch="flat", detail=None):
    """Glass or panel that fills that frame."""
    return extrude(arch_line(width, height, arch, detail, bar), depth, upright=True)


def gable(width, height, rise, depth):
    """A wall with a point, like wall: height at the sides, rise above that in the middle."""
    return extrude([(0, 0), (width, 0), (width, height), (width / 2, height + rise), (0, height)], depth, upright=True)


def join(shapes, places=None):
    """Several shapes in one mesh, each moved to its place [x, y, z]: the lights of one window, the posts between them."""
    out = bmesh.new()
    out.loops.layers.uv.new("UVMap")
    for k, bm in enumerate(shapes):
        if places:
            bmesh.ops.translate(bm, verts=bm.verts, vec=places[k])
        me = bpy.data.meshes.new("join")
        bm.to_mesh(me)
        bm.free()
        out.from_mesh(me)
        bpy.data.meshes.remove(me)
    return out


def points(places, turn=None, size=None):
    """Only vertices, for the node group place: one instance per point. turn in degrees and size per point are
    optional; size is one number, or [x, y, z] for a tree that is taller than wide."""
    me = bpy.data.meshes.new("points")
    me.from_pydata([tuple(p) for p in places], [], [])
    for name, v in (("turn", [[math.radians(a) for a in t] for t in turn] if turn else [[0, 0, 0]] * len(places)), ("size", [list(s) if isinstance(s, (list, tuple)) else [s] * 3 for s in size] if size else [[1, 1, 1]] * len(places))):
        me.attributes.new(name, "FLOAT_VECTOR", "POINT").data.foreach_set("vector", [a for t in v for a in t])
    return me


def rows(width, length, across, along, shift=0, lift=0, missing=0, seed=0):
    """Places for tiles, stones, slates: rows of across wide, along long, every second row moved by shift. For the group place.
    lift: how far the low end of a slate lies on the row below it (its thickness); without it they lie in one plane and flicker.
    missing: part that is gone, from 0 to 1."""
    import random
    r, turn = random.Random(seed), -math.degrees(math.atan2(lift, along))
    nx, ny = round(width / across), round(length / along)
    at = [(x * across + across / 2 - width / 2 + (shift if y % 2 else 0), y * along, lift) for y in range(ny) for x in range(nx - (1 if shift and y % 2 else 0))]
    at = [p for p in at if r.random() >= missing]
    return points(at, turn=[(turn, 0, 0)] * len(at))
