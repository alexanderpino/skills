"""Pure lines of the model as a photo camera sees them: from shape only, without light, texture or grain.

blender -b model.blend --python-exit-code 3 -P model_lines.py -- camera.json out_prefix [--width 1600] [--crop X Y W H]
python model_lines.py -- camera.json out_prefix --blend model.blend      (with the bpy package)
camera.json comes from solve_camera.py. Writes <prefix>.npz for edges.py compare, and <prefix>.png to look at.
A line is drawn where another object begins, where the surface jumps in depth, or where it bends by more than 25 degrees.
"""
import argparse, os, sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import camera, cli_args, rays, save_png


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("camera"); ap.add_argument("prefix"); ap.add_argument("--blend")
    ap.add_argument("--width", type=int, default=1600); ap.add_argument("--crop", type=int, nargs=4, help="in pixels of the photo")
    a = ap.parse_args(argv)
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    cam = camera(a.camera)
    w, h = cam["image"]
    x0, y0, cw, ch = a.crop or (0, 0, w, h)
    step = max(1.0, cw / a.width)
    nx, ny = int(cw / step), int(ch / step)
    cx, cy = cam["principal"]
    M, f = Matrix(cam["matrix_world"]), cam["focal_px"]
    eye, turn = M.translation, M.to_3x3()
    for o in bpy.context.scene.objects:      # rays see what the viewport shows, so hide what does not render
        if o.hide_render:
            o.hide_viewport = True
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ray_to, copies = rays(dg)
    names, ids = {}, np.zeros((ny, nx), np.int32)
    depth, normal = np.full((ny, nx), np.inf, np.float32), np.zeros((ny, nx, 3), np.float32)
    for j in range(ny):
        v = -(y0 + (j + .5) * step - cy) / f
        for i in range(nx):
            ray = turn @ Vector(((x0 + (i + .5) * step - cx) / f, v, -1))
            hit = ray_to(eye, ray)
            if hit:
                at, n, _, k = hit
                key = (copies[k][0], tuple(round(v, 3) for v in copies[k][1].translation))     # copies of one object stay apart
                ids[j, i] = names.setdefault(key, len(names) + 1)
                depth[j, i] = (at - eye).length
                normal[j, i] = n
    if not names:
        sys.exit("the camera sees nothing of the model: other axes or units?")
    owner = np.zeros_like(ids)
    for ax in (0, 1):
        s1 = (slice(None, -1), slice(None)) if ax == 0 else (slice(None), slice(None, -1))
        s2 = (slice(1, None), slice(None)) if ax == 0 else (slice(None), slice(1, None))
        d1, d2 = depth[s1], depth[s2]
        near = np.minimum(d1, d2)
        with np.errstate(invalid="ignore"):
            jump = np.abs(d1 - d2) > 0.02 * near
        bend = (normal[s1] * normal[s2]).sum(-1) < np.cos(np.radians(25))
        edge = (ids[s1] != ids[s2]) | ((jump | bend) & (ids[s1] > 0) & (ids[s2] > 0))
        first = edge & (d1 <= d2)       # the line belongs to what is in front
        owner[s1][first] = ids[s1][first]
        other = edge & ~first
        owner[s2][other] = ids[s2][other]
    label = [""] * (len(names) + 1)
    for (n, at), k in names.items():
        label[k] = n
    np.savez_compressed(a.prefix + ".npz", owner=owner, names=np.array(label), step=step, corner=np.array([x0, y0]), image=np.array([w, h]))
    save_png(a.prefix + ".png", np.repeat((255 - (owner > 0).astype(np.uint8) * 255)[..., None], 3, 2))
    print(f"RESULT lines of {len(names)} objects, {nx} x {ny}, in {a.prefix}.npz")


main()
