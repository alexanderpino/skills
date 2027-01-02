"""Find faces that point inward. Offline renders hide them; an engine that skips back faces shows holes there.

blender -b model.blend --python-exit-code 3 -P check_backfaces.py -- out_prefix --camera cam1.json [--camera cam2.json]
python check_backfaces.py -- out_prefix --camera cam1.json --blend model.blend      (with the bpy package)
--around 8       cameras in a circle around the model, also when no camera is solved
--double "Leaf*" object that is double-sided on purpose (repeat for more). Give its material two sides in the export too
--limit 0.5      percent of the visible model that may be a back face, per camera     --width 800  rays per row
Looks from each camera at the first face it meets, as an engine does. Writes <prefix>_<camera>.png: grey = front,
red = back, blue = double-sided on purpose. Lists the objects that cause it. Exit 1 above the limit.
"""
import argparse, collections, fnmatch, math, os, sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, rays, read_json, save_png


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("prefix"); ap.add_argument("--blend"); ap.add_argument("--camera", action="append", default=[])
    ap.add_argument("--around", type=int, default=0); ap.add_argument("--double", action="append", default=[])
    ap.add_argument("--limit", type=float, default=0.5); ap.add_argument("--width", type=int, default=800)
    a = ap.parse_args(argv)
    if a.blend:
        if not os.path.exists(a.blend):
            sys.exit(f"{a.blend} does not exist")
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    if not a.camera and not a.around:
        ap.error("give --camera camera.json or --around 8")
    scene = bpy.context.scene
    for o in scene.objects:      # rays see what the viewport shows, so hide what does not render
        if o.hide_render:
            o.hide_viewport = True
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    cams = []
    for path in a.camera:
        c = read_json(path)
        cams.append((os.path.splitext(os.path.basename(path))[0], Matrix(c["matrix_world"]), c["focal_px"], *c["image"], *c.get("principal", [c["image"][0] / 2, c["image"][1] / 2])))
    if a.around:
        pts = [i.matrix_world @ Vector(c) for i in dg.object_instances if i.object.type == "MESH" for c in i.object.bound_box]
        if not pts:
            sys.exit("no visible geometry")
        lo, hi = (Vector([f(p[k] for p in pts) for k in range(3)]) for f in (min, max))
        mid, r = (lo + hi) / 2, (hi - lo).length / 2
        for k in range(a.around):
            t = 2 * math.pi * k / a.around
            up = math.radians(20 if k % 2 == 0 else 45)
            way = Vector((math.cos(t) * math.cos(up), math.sin(t) * math.cos(up), math.sin(up)))
            cams.append((f"around{k}", Matrix.Translation(mid + way * 2.6 * r) @ way.to_track_quat("Z", "Y").to_matrix().to_4x4(), 1000, 1000, 1000, 500, 500))
    ray_to, copies = rays(dg)
    fails = 0
    wanted = lambda n: any(fnmatch.fnmatchcase(n, p) for p in a.double)
    for name, M, f, w, h, cx, cy in cams:
        step = max(1.0, w / a.width)
        nx, ny = int(w / step), int(h / step)
        eye, turn = M.translation, M.to_3x3()
        pic = np.full((ny, nx, 3), 255, np.uint8)
        red, seen = collections.Counter(), collections.Counter()
        for j in range(ny):
            v = -((j + .5) * step - cy) / f
            for i in range(nx):
                ray = (turn @ Vector((((i + .5) * step - cx) / f, v, -1))).normalized()
                hit = ray_to(eye, ray)
                if not hit:
                    continue
                name_ = copies[hit[3]][0]
                facing, both = -ray.dot(hit[1]), wanted(name_)
                seen[name_] += 1
                if facing < 0 and not both:
                    red[name_] += 1
                pic[j, i] = (90, 120, 220) if both else (225, 30, 30) if facing < 0 else [int(90 + 130 * facing)] * 3
        save_png(f"{a.prefix}_{name}.png", pic)
        total = sum(seen.values())
        if not total:
            print(f"FAIL {name}: the camera sees nothing of the model")
            fails += 1
            continue
        share = 100 * sum(red.values()) / total
        fails += share > a.limit
        print(f"{'FAIL' if share > a.limit else 'ok  '} {name}: {share:.2f}% back faces, limit {a.limit:g}%")
        for n, k in red.most_common(8):
            if k >= 5 or share > a.limit:
                print(f"     {n}: {k} of its {seen[n]} pixels{'  <- largely inside out' if k > .5 * seen[n] else ''}")
    print(f"RESULT {len(cams)} cameras, {fails} above the limit")
    sys.stdout.flush()
    sys.exit(1 if fails else 0)


main()
