#!/usr/bin/env python3
"""Close-ups of every key part, photo and render cut to the same rectangle, side by side. Finds what a view of the whole hides.

blender -b DRAFT_model.blend --python-exit-code 3 -P closeups.py -- photo.png camera.json closeups/ [Part Part@left ...] [--brief brief.md]
python closeups.py -- photo.png camera.json closeups/ ... --blend DRAFT_model.blend      (with the bpy package)
Without names: the entries under  ## Key parts  in brief.md. A name also takes what hangs from it. The whole always comes along.
camera.json of solve_camera.py; the photo is the picture that camera was solved on. --margin 0.35: how much around the part
Writes closeups/<camera>_<part>.png (left the photo, right the model; LOOK at each: count the pieces in it, then edges, letters, gloss)
and adds its rows to closeups/blind.csv, ready for blind_test.py make. --samples 48, --light: a plain grey sky and sun when the scene
has no light. With --light force also instead of the light of the scene.
"""
import argparse, csv, math, os, re, sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import camera, cli_args, read_csv, text, told


def box(o, dg):
    e = o.evaluated_get(dg)
    return [e.matrix_world @ Vector(c) for c in e.bound_box] if o.type in ("MESH", "CURVE", "FONT", "SURFACE") else []


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("photo"); ap.add_argument("camera"); ap.add_argument("out"); ap.add_argument("parts", nargs="*")
    ap.add_argument("--brief", default="brief.md"); ap.add_argument("--blend"); ap.add_argument("--margin", type=float, default=.35)
    ap.add_argument("--samples", type=int, default=48); ap.add_argument("--size", type=int, default=900); ap.add_argument("--light", choices=("auto", "force", "off"), default="auto")
    a = ap.parse_args(argv)
    photo, cam = os.path.abspath(a.photo), camera(a.camera)
    img = bpy.data.images.load(photo) if os.path.exists(photo) else sys.exit(f"{a.photo} does not exist")
    if tuple(img.size) != tuple(cam["image"]):
        sys.exit(f"the photo is {img.size[0]} x {img.size[1]}, the camera was solved on {cam['image'][0]} x {cam['image'][1]}")
    names = a.parts
    if not names and os.path.exists(a.brief):
        k = re.search(r"^#+\s*key parts\s*$(.*?)(?=^#|\Z)", text(a.brief), re.I | re.M | re.S)
        names = re.findall(r"^\s*[-*]\s*`?([\w.]+)", k[1], re.M) if k else []
    if not names:
        sys.exit("no parts: name them, or list them in brief.md under  ## Key parts  as  - NameInTheScene: what to look at")
    raw = np.empty(img.size[0] * img.size[1] * img.channels, np.float32); img.pixels.foreach_get(raw)
    pix = raw.reshape(img.size[1], img.size[0], img.channels)[::-1]
    pix = np.dstack([pix[..., :3] if img.channels > 2 else np.repeat(pix[..., :1], 3, 2), np.ones(pix.shape[:2], np.float32)])
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    sc = bpy.context.scene
    if not bpy.data.filepath:
        sys.exit("give the model: --blend DRAFT_model.blend")
    sc.view_settings.view_transform = "Standard"      # AgX makes white grey, on purpose, for beauty
    dg = bpy.context.evaluated_depsgraph_get()
    M, f, (cx, cy), (W, H) = Matrix(cam["matrix_world"]), cam["focal_px"], cam["principal"], cam["image"]
    into = M.inverted()

    def seen(objs):
        q = [into @ p for o in objs if not o.hide_render for p in box(o, dg)]
        q = [p for p in q if p.z < -1e-6]
        return np.array([[cx + f * p.x / -p.z, cy - f * p.y / -p.z] for p in q])

    def below(o):
        return [o, *o.children_recursive]
    c = bpy.data.cameras.new("closeup"); co = bpy.data.objects.new("closeup", c)
    sc.collection.objects.link(co); co.matrix_world = M; sc.camera = co
    c.sensor_fit, c.sensor_width, c.clip_start, c.clip_end = "HORIZONTAL", 36, 1e-3, 1e5      # why: 36, any width will do
    sc.render.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", a.samples, False
    sc.render.resolution_percentage, sc.render.image_settings.file_format, sc.render.use_border = 100, "PNG", False
    if a.light == "force" or a.light == "auto" and not any(o.type == "LIGHT" for o in sc.objects) and not (sc.world and sc.world.node_tree and any(n.type == "TEX_ENVIRONMENT" for n in sc.world.node_tree.nodes)):
        for o in sc.objects:
            if o.type == "LIGHT":
                o.hide_render = True
        w = bpy.data.worlds.new("plain"); w.color = (.4, .4, .4)
        if hasattr(w, "use_nodes"):
            w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[0].default_value, sc.world = (.4, .4, .4, 1), w
        s = bpy.data.lights.new("plain", "SUN"); s.energy, s.angle = 3, .2
        so = bpy.data.objects.new("plain", s); so.matrix_world = M @ Matrix.Rotation(math.radians(-35), 4, "X") @ Matrix.Rotation(math.radians(-30), 4, "Y"); sc.collection.objects.link(so)
        print("NOTE  the scene has no light, so a plain sky and sun were used. Gloss and shadow then differ from the photo for that reason")
    os.makedirs(a.out, exist_ok=True)
    view, rows, bad = os.path.splitext(os.path.basename(a.camera))[0], [], 0
    save = lambda arr, path: _save(arr, path)
    everything = [o for o in sc.objects if box(o, dg) and not o.hide_render]
    for name in ["whole_" + view, *names]:
        who = name.partition("@")[0]
        objs = everything if name.startswith("whole_") else below(bpy.data.objects[who]) if who in bpy.data.objects else []
        p = seen(objs)
        if not len(p):
            print(f"FAIL {name}: no such object in the model, or it lies behind this camera"); bad += 1
            continue
        lo, hi = p.min(0), p.max(0)
        m = a.margin * max(hi - lo) if not name.startswith("whole_") else .03 * max(hi - lo)
        lo, hi = np.floor(np.maximum(lo - m, 0)), np.ceil(np.minimum(hi + m, (W, H)))
        w, h = (hi - lo).astype(int)
        if min(w, h) < 8:
            print(f"NOTE  {name}: outside this photo"); continue
        k = a.size / max(w, h)
        c.lens, c.shift_x, c.shift_y = f / w * 36, -((cx - lo[0]) - w / 2) / w, ((cy - lo[1]) - h / 2) / w
        sc.render.resolution_x, sc.render.resolution_y = round(w * k), round(h * k)
        file = f"{view}_{re.sub(r'[^A-Za-z0-9_-]', '-', name)}"
        sc.render.filepath = os.path.join(os.path.abspath(a.out), file + "_render.png")
        bpy.ops.render.render(write_still=True)
        r = bpy.data.images.load(sc.render.filepath); buf = np.empty(len(r.pixels), np.float32); r.pixels.foreach_get(buf)
        rh, rw = r.size[1], r.size[0]
        mine = buf.reshape(rh, rw, r.channels)[::-1]
        yy, xx = lo[1] + (np.arange(rh) + .5) * h / rh - .5, lo[0] + (np.arange(rw) + .5) * w / rw - .5
        y0, x0 = np.clip(np.floor(yy), 0, H - 2).astype(int), np.clip(np.floor(xx), 0, W - 2).astype(int)
        fy, fx = np.clip(yy - y0, 0, 1)[:, None, None], np.clip(xx - x0, 0, 1)[None, :, None]
        his = (pix[y0][:, x0] * (1 - fx) + pix[y0][:, x0 + 1] * fx) * (1 - fy) + (pix[y0 + 1][:, x0] * (1 - fx) + pix[y0 + 1][:, x0 + 1] * fx) * fy
        _save(np.concatenate([his, np.ones((rh, 12, 4), np.float32), np.dstack([mine[..., :3], np.ones((rh, rw), np.float32)])], 1), os.path.join(a.out, file + ".png"))
        bpy.data.images.remove(r)
        x, y, X, Y = lo[0], lo[1], hi[0], hi[1]
        rows.append({"id": name if name.startswith("whole_") or "@" in name else name + "@" + view, "photo": os.path.relpath(photo, os.path.abspath(a.out)), "photo_corners": f"{x:g} {y:g} {X:g} {y:g} {X:g} {Y:g} {x:g} {Y:g}",
                     "render": file + "_render.png", "render_corners": f"0 0 {rw} 0 {rw} {rh} 0 {rh}", "size": f"{w} {h}", "photo_mask": "", "render_mask": ""})
        print(f"ok   {name}: {w} x {h} px on the photo" + (". Little to see at that size: is there a close-up?" if max(w, h) < 120 and not name.startswith("whole_") else ""))
    path = os.path.join(a.out, "blind.csv")
    old = read_csv(path) if os.path.exists(path) else []
    new = {r["id"] for r in rows}
    with open(path, "w", newline="", encoding="utf-8") as f_:
        w_ = csv.DictWriter(f_, ["id", "photo", "photo_corners", "render", "render_corners", "size", "photo_mask", "render_mask"])
        w_.writeheader(); w_.writerows([r for r in old if r["id"] not in new and (r["id"].startswith("whole_") or r["id"].partition("@")[0] in bpy.data.objects)] + rows)
    print(f"RESULT {len(rows)} close-ups in {a.out}, and their rows in blind.csv. Look at each one first")
    return int(bool(bad))


def _save(arr, path):
    h, w = arr.shape[:2]
    i = bpy.data.images.new("sheet", w, h, alpha=True)
    i.pixels.foreach_set(np.ascontiguousarray(arr[::-1], np.float32).ravel())
    i.filepath_raw, i.file_format = os.path.abspath(path), "PNG"
    i.save()
    bpy.data.images.remove(i)


if __name__ == "__main__":
    told(main)
