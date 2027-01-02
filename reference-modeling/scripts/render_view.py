#!/usr/bin/env python3
"""Render the model exactly as a photo sees it, so that the compare scripts have something to measure.

blender -b DRAFT_model.blend --python-exit-code 3 -P render_view.py -- camera.json out.png [--mask]
python render_view.py -- camera.json out.png --blend DRAFT_model.blend [--mask]          (with the bpy package)
  camera.json of solve_camera.py: the same size, lens, place and shift as the photo it was solved on.
A flat subject seen head-on (a guitar, a door, a dial) has no camera that can be trusted. Straighten the photo instead, and render
the model square to the same face:
python render_view.py -- straight.json out.png --flat --corner X Y Z --right X Y Z [--up 0 0 1] --blend DRAFT_model.blend [--mask]
  straight.json of straighten.py (it must know metres); --corner is where across 0, up 0 of that face lies in the model, in metres,
  --right the direction of across. Only what lies in that face is compared rightly: say so with the result.
--mask: a transparent ground, so that compare_silhouette.py reads the outline:
  compare_silhouette.py photo_mask.png out.png --mm-per-px ...       and for edges inside it  edges.py compare
--only Part: this part with all below it, alone. --samples 32. --light as in closeups.py.
"""
import argparse, math, os, sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import camera, cli_args, read_json, told


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("view"); ap.add_argument("out"); ap.add_argument("--blend"); ap.add_argument("--mask", action="store_true")
    ap.add_argument("--flat", action="store_true"); ap.add_argument("--corner", type=float, nargs=3); ap.add_argument("--right", type=float, nargs=3)
    ap.add_argument("--up", type=float, nargs=3, default=(0, 0, 1)); ap.add_argument("--only"); ap.add_argument("--samples", type=int, default=32)
    ap.add_argument("--light", choices=("auto", "force", "off"), default="auto")
    a = ap.parse_args(argv)
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    if not bpy.data.filepath:
        sys.exit("give the model: --blend DRAFT_model.blend")
    sc = bpy.context.scene
    c = bpy.data.cameras.new("view"); co = bpy.data.objects.new("view", c)
    sc.collection.objects.link(co); sc.camera = co
    c.clip_start, c.clip_end = 1e-3, 1e5
    if a.flat:
        d = read_json(a.view)
        if not d.get("px_per_m") or "photo_to_face" not in d:
            sys.exit(f"{a.view}: not from straighten.py, or it knows proportions only. Give that face a known size first")
        if not a.corner or not a.right:
            sys.exit("--flat needs --corner X Y Z (where across 0, up 0 of the face lies in the model) and --right X Y Z (the direction of across)")
        (W, H), ppm, lo = d["image"], d["px_per_m"], d.get("origin", [0, 0])
        x, up = Vector(a.right).normalized(), Vector(a.up).normalized()
        if abs(x.dot(up)) > 1e-3:
            sys.exit("--right and --up are not at right angles")
        z = x.cross(up)
        mid = Vector(a.corner) + x * (lo[0] + W / ppm / 2) + up * (lo[1] + H / ppm / 2)
        far = 2 * max((o.matrix_world.translation - mid).length + max(o.dimensions) for o in sc.objects) + 1
        M = Matrix((x, up, z)).transposed().to_4x4()
        M.translation = mid + z * far
        co.matrix_world, c.type, c.ortho_scale, c.sensor_fit = M, "ORTHO", max(W, H) / ppm, "AUTO"
        c.clip_end = 3 * far
    else:
        cam = camera(a.view)
        (W, H), f, (cx, cy) = cam["image"], cam["focal_px"], cam["principal"]
        co.matrix_world = Matrix(cam["matrix_world"])
        c.sensor_fit, c.sensor_width = "HORIZONTAL", 36      # why: 36, any width will do
        c.lens, c.shift_x, c.shift_y = f / W * 36, -(cx - W / 2) / W, (cy - H / 2) / W
    if a.only:
        if a.only not in bpy.data.objects:
            sys.exit(f"--only {a.only}: no such object")
        keep = {bpy.data.objects[a.only], *bpy.data.objects[a.only].children_recursive}
        for o in sc.objects:
            if o not in keep and o.type not in ("LIGHT", "CAMERA"):
                o.hide_render = True
    sc.view_settings.view_transform = "Standard"
    sc.render.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", 8 if a.mask else a.samples, False
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = int(W), int(H), 100
    sc.render.image_settings.file_format, sc.render.use_border = "PNG", False
    sc.render.film_transparent = a.mask
    if a.mask:
        sc.render.image_settings.color_mode = "RGBA"
    lit = any(o.type == "LIGHT" and not o.hide_render for o in sc.objects) or sc.world and sc.world.node_tree and any(n.type == "TEX_ENVIRONMENT" for n in sc.world.node_tree.nodes)
    if a.light == "force" or a.light == "auto" and not lit:
        w = bpy.data.worlds.new("plain")
        if hasattr(w, "use_nodes"):
            w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[0].default_value, sc.world = (.4, .4, .4, 1), w
        s = bpy.data.lights.new("plain", "SUN"); s.energy, s.angle = 3, .2
        so = bpy.data.objects.new("plain", s); sc.collection.objects.link(so)
        so.matrix_world = co.matrix_world @ Matrix.Rotation(math.radians(-35), 4, "X") @ Matrix.Rotation(math.radians(-30), 4, "Y")
    sc.render.filepath = os.path.abspath(a.out)
    bpy.ops.render.render(write_still=True)
    print(f"RESULT {a.out}: {int(W)} x {int(H)} px, " + ("square to the face, only what lies in it is in its place" if a.flat else "as the photo sees it") +
          (". Now: compare_silhouette.py <mask of the photo> " + a.out if a.mask else ". Put it beside the photo, or use it in edges.py compare"))
    return 0


if __name__ == "__main__":
    told(main)
