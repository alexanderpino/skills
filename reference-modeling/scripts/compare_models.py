"""Is everything of the old model in the new one? For moving a script or model to another form or program.

python compare_models.py -- old.blend new.blend [--tol 1] [--skip "HB_*"] [--expect "Tower*"]      .blend, .glb, .gltf or .fbx; tol in mm
Names may differ: every visible part is matched by its box in the world, so a screw that was forgotten shows up by its old name.
MISSING  nothing of about that size stands there       MOVED  the nearest match is further off than --tol; gives how far;
         an error, unless --expect names the old part: say beforehand what a repair may move, all else must stay
EXTRA    in the new model only                         Exit 1 when something is missing or moved.
A box says nothing about shape or material: look at renders of both from the same camera as well.
"""
import argparse, collections, fnmatch, os, re, sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args

SOLID = ("MESH", "CURVE", "SURFACE", "FONT", "META")


def boxes(path, skip):
    kind = os.path.splitext(path)[1].lower()
    if not os.path.exists(path):
        sys.exit(f"{path} does not exist")
    if kind == ".blend":
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(path))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        {".glb": bpy.ops.import_scene.gltf, ".gltf": bpy.ops.import_scene.gltf, ".fbx": bpy.ops.import_scene.fbx}[kind](filepath=os.path.abspath(path))
    bpy.context.view_layer.update()
    dg, names, out, seen = bpy.context.evaluated_depsgraph_get(), [], [], {}
    for i in dg.object_instances:
        o = i.object.original
        by = i.parent.original if i.is_instance and i.parent else o
        if o.type not in SOLID or by.hide_render or not i.show_self or i.is_instance and o == by or any(fnmatch.fnmatchcase(o.name, s) for s in skip):
            continue
        if o.name not in seen:
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            v = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", v)
            seen[o.name] = v.reshape(-1, 3).astype(float) if len(me.polygons) else None
            ev.to_mesh_clear()
        if seen[o.name] is not None:
            m = np.array(i.matrix_world)
            p = seen[o.name] @ m[:3, :3].T + m[:3, 3]
            names.append(o.name)
            out.append([*p.min(0), *p.max(0)])
    return names, np.array(out).reshape(-1, 6) * 1000


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old"); ap.add_argument("new"); ap.add_argument("--tol", type=float, default=1); ap.add_argument("--skip", action="append", default=[])
    ap.add_argument("--expect", action="append", default=[], help="parts that may move")
    a = ap.parse_args(argv)
    (na, A), (nb, B) = boxes(a.old, a.skip), boxes(a.new, a.skip)
    if not len(A) or not len(B):
        sys.exit("FAIL one of the models holds no visible shape")
    free_a, free_b, pairs, near = set(range(len(A))), set(range(len(B))), [], []
    reach = np.maximum(a.tol, np.maximum((A[:, 3:] - A[:, :3]).max(1), 1e-6) / 2)
    for i in range(len(A)):      # row by row: a table of all against all does not fit in memory for a castle
        d = np.abs(A[i] - B).max(1)
        near += [(d[j], i, int(j)) for j in np.argsort(d)[:40] if d[j] <= reach[i]]
    far = {}
    for d, i, j in sorted(near):      # the best pairs first, each part once
        if i in free_a and j in free_b:
            pairs.append((i, j)); free_a.discard(i); free_b.discard(j); far[i, j] = d
    group = lambda ids, names: collections.Counter(re.sub(r"\d+", "#", names[i]) for i in ids)
    for name, n in sorted(group(free_a, na).items()):
        print(f"MISSING {n} x {name}")
    stray = 0
    for i, j in sorted(pairs, key=lambda p: -far[p]):
        if far[i, j] > a.tol:
            meant = any(fnmatch.fnmatchcase(na[i], p) for p in a.expect)
            stray += not meant
            print(f"MOVED {na[i]} -> {nb[j]}: {far[i, j]:.2f} mm" + (", as expected" if meant else ""))
    for name, n in sorted(group(free_b, nb).items()):
        print(f"EXTRA {n} x {name}")
    good = [far[p] for p in pairs if far[p] <= a.tol]
    print(f"RESULT {len(A)} old parts, {len(B)} new: {len(good)} within {a.tol:g} mm ({sum(g <= .1 for g in good)} within 0.1), {len(pairs) - len(good)} moved, {len(free_a)} missing, {len(free_b)} extra")
    sys.stdout.flush()
    sys.exit(1 if free_a or stray else 0)


main()
