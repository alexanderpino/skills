"""Starter: a lit 3D view of a room, built from board.json, so that image, plan and walls cannot disagree.

  pip install bpy        (or run inside Blender: blender -b -P room_scene.py -- board.json day img/day.png)
  python room_scene.py board.json evening img/evening.png            fast test, about a minute
  python room_scene.py board.json evening img/evening.png --final    larger and cleaner, 5-10 minutes on two cores

It gives room, openings, wall items, furniture as boxes, lamps from the plan, and day or evening light.
Copy it next to board.json and replace boxes by real shapes in `furniture`: legs, cushions, shelves with things on them.
That detail makes the picture; the light and the sizes are already right. Always test small first.
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
BOARD, MODE, OUT, FINAL = json.loads(Path(ARGS[0]).read_text(encoding="utf-8")), ARGS[1], Path(ARGS[2]).resolve(), "--final" in ARGS
D = BOARD["directions"][0]
PLAN = D["plan"]
W, T = PLAN["width"], PLAN["depth"]
H = PLAN.get("height") or max([w["height"] for w in D.get("walls", [])] + [260])
EVENING = MODE != "day"
bpy.ops.wm.read_factory_settings(use_empty=True)
SCENE = bpy.context.scene
MATS = {}


def at(x, y, z):
    """Plan centimetres to metres; y runs down on the plan."""
    return Vector((x / 100, -y / 100, z / 100))


def mat(colour, rough=0.7, metal=0.0, grain=0):
    """grain 1, 2 or 3: wood running along x, y or z."""
    key = (colour, rough, metal, grain)
    if key not in MATS:
        m = MATS[key] = bpy.data.materials.new(str(key))
        m.use_nodes = True
        n, links = m.node_tree.nodes, m.node_tree.links
        b = n["Principled BSDF"]
        rgb = [((int(colour[i:i + 2], 16) / 255 + 0.055) / 1.055) ** 2.4 for i in (1, 3, 5)]
        b.inputs["Base Color"].default_value = rgb + [1]
        b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = rough, metal
        if grain:
            noise, mix, place, coord = (n.new(k) for k in ("ShaderNodeTexNoise", "ShaderNodeMix", "ShaderNodeMapping", "ShaderNodeTexCoord"))
            mix.data_type = "RGBA"
            place.inputs["Scale"].default_value = [1.5 if k == grain - 1 else 22 for k in range(3)]
            mix.inputs[6].default_value, mix.inputs[7].default_value = [c * 0.55 for c in rgb] + [1], [min(1, c * 1.35) for c in rgb] + [1]
            links.new(coord.outputs["Object"], place.inputs[0])
            links.new(place.outputs[0], noise.inputs["Vector"])
            links.new(noise.outputs[0], mix.inputs[0])
            links.new(mix.outputs[2], b.inputs["Base Color"])
    return MATS[key]


def box(x, y, z, w, d, h, material, bevel=0.6):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at(x + w / 2, y + d / 2, z + h / 2))
    o = bpy.context.object
    o.dimensions = (w / 100, d / 100, h / 100)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(material)
    if bevel:
        b = o.modifiers.new("bevel", "BEVEL")
        b.width, b.segments = min(bevel, min(w, d, h) * 0.45) / 100, 3
    return o


def light(kind, where, watt, colour, size, target=None):
    data = bpy.data.lights.new("light", kind)
    data.energy, data.color = watt, colour
    if kind == "AREA":
        data.shape, data.size, data.size_y = "RECTANGLE", size[0] / 100, size[1] / 100
    else:
        data.shadow_soft_size = size / 100
    o = bpy.data.objects.new("light", data)
    o.location = where
    if target:
        o.rotation_euler = (target - where).to_track_quat("-Z", "Y").to_euler()
    SCENE.collection.objects.link(o)


def along(side, a, size, low, high, thick, inside):
    """A box against a wall; a runs from the left or top of the plan. inside: into the room or into the wall."""
    off = 0 if inside else -thick
    return {"top": (a, off, low, size, thick, high - low), "bottom": (a, T - thick - off, low, size, thick, high - low),
            "left": (off, a, low, thick, size, high - low), "right": (W - thick - off, a, low, thick, size, high - low)}[side]


def shell():
    painted = {w.get("side"): w for w in D.get("walls", [])}
    plain = max(D["palette"], key=lambda c: c.get("share", 0))["hex"]
    box(-15, -15, -5, W + 30, T + 30, 5, mat(PLAN.get("floor", "#B08D62"), 0.5, grain=2), 0)
    box(-15, -15, H, W + 30, T + 30, 5, mat("#F2EEE4", 0.9), 0)
    for side, length in (("top", W), ("bottom", W), ("left", T), ("right", T)):
        colour = mat(painted.get(side, {}).get("hex", plain), 0.85)
        start = 0
        for o in sorted((o for o in PLAN["openings"] if o["wall"] == side and o["kind"] != "radiator"), key=lambda o: o["at"]):
            low, top = (0, o.get("top", 205)) if o["kind"] == "door" else (o.get("sill", 80), o.get("top", 220))
            box(*along(side, start, o["at"] - start, 0, H, 15, False), colour, 0) if o["at"] > start else None
            box(*along(side, o["at"], o["size"], 0, low, 15, False), colour, 0) if low else None
            box(*along(side, o["at"], o["size"], top, H, 15, False), colour, 0)
            start = o["at"] + o["size"]
            if o["kind"] == "door":
                box(*along(side, o["at"], o["size"], 0, top, 5, False), mat("#E9E4D8", 0.5))
                continue
            for a, s, z1, z2 in ((o["at"], o["size"], low, low + 6), (o["at"], o["size"], top - 6, top), (o["at"], 6, low, top), (start - 6, 6, low, top), (o["at"] + o["size"] / 2 - 2, 4, low, top)):
                box(*along(side, a, s, z1, z2, 7, False), mat("#F4F1E8", 0.4))
            x, y, z, ww, d, h = along(side, o["at"], o["size"], low, top, 30, False)
            where = at(x + ww / 2, y + d / 2, z + h / 2)
            inward = {"top": (0, -1, 0), "bottom": (0, 1, 0), "left": (1, 0, 0), "right": (-1, 0, 0)}[side]
            light("AREA", where, 4 if EVENING else 260, (0.35, 0.5, 1) if EVENING else (0.86, 0.93, 1), (o["size"], top - low), where + Vector(inward))
        box(*along(side, start, length - start, 0, H, 15, False), colour, 0) if start < length else None
        for o in (o for o in PLAN["openings"] if o["wall"] == side and o["kind"] == "radiator"):
            box(*along(side, o["at"], o["size"], 12, 65, 8, True), mat("#F4F4F2", 0.4))
    names = {i["name"].strip().lower() for i in PLAN["items"]}
    for side, wall in painted.items():
        if side:
            for i in wall["items"]:
                if i["name"].strip().lower() not in names:
                    a = i["x"] if side in ("top", "right") else wall["width"] - i["x"] - i["w"]
                    box(*along(side, a, i["w"], i["y"], i["y"] + i["h"], i.get("depth", 3), True), mat(i.get("hex", "#CFC8B8"), 0.6))


def furniture(items):
    """Replace boxes by real shapes here, one 'if' per piece."""
    for i in items:
        colour = mat(i.get("hex", "#A08C70"), 0.95 if i.get("flat") else 0.7)
        if i.get("flat"):
            box(i["x"], i["y"], 0, i["w"], i["d"], 1.2, colour)
        elif "table" in i["name"].lower() or "tafel" in i["name"].lower():
            h = i.get("h", 75)
            box(i["x"], i["y"], h - 4, i["w"], i["d"], 4, mat(i.get("hex", "#6B4A2C"), 0.45, grain=1 if i["w"] > i["d"] else 2))
            for x in (i["x"] + 4, i["x"] + i["w"] - 10):
                for y in (i["y"] + 4, i["y"] + i["d"] - 10):
                    box(x, y, 0, 6, 6, h - 4, mat(i.get("hex", "#6B4A2C"), 0.45, grain=3))
        elif any(w in i["name"].lower() for w in ("sofa", "bank", "couch")) and i.get("h", 75) > 60:
            back = i.get("back") or ("left" if i["x"] < 10 else "right" if i["x"] + i["w"] > W - 10 else "top" if i["y"] < 10 else "bottom")
            box(i["x"], i["y"], 8, i["w"], i["d"], 34, colour, 5)
            x, y, w, d = {"left": (i["x"], i["y"], 22, i["d"]), "right": (i["x"] + i["w"] - 22, i["y"], 22, i["d"]), "top": (i["x"], i["y"], i["w"], 22), "bottom": (i["x"], i["y"] + i["d"] - 22, i["w"], 22)}[back]
            box(x, y, 8, w, d, i.get("h", 80) - 8, colour, 5)
        else:
            box(i["x"], i["y"], 0, i["w"], i["d"], i.get("h", 75), colour)


def lamps():
    for p in (p for p in PLAN.get("points", []) if p["kind"] == "lamp"):
        hanging = any(q["kind"] == "ceiling" and abs(q["x"] - p["x"]) + abs(q["y"] - p["y"]) < 60 for q in PLAN["points"])
        z = p.get("h", 150 if hanging else 130)
        bpy.ops.mesh.primitive_cone_add(vertices=40, radius1=0.17, radius2=0.07, depth=0.18, end_fill_type="NOTHING", location=at(p["x"], p["y"], z + 9))
        bpy.context.object.data.materials.append(mat("#B98E4A", 0.35, 1))
        box(p["x"] - 0.5, p["y"] - 0.5, z + 18 if hanging else 0, 1, 1, H - z - 18 if hanging else z, mat("#23211F"), 0)
        light("POINT", at(p["x"], p["y"], z + 4), 28 if EVENING else 3, (1, 0.62, 0.3), 4)


def camera():
    side = PLAN.get("view_from", "bottom")
    where, to = {"bottom": ((W * 0.72, T - 12), (W * 0.42, 0)), "top": ((W * 0.28, 12), (W * 0.58, T)), "left": ((12, T * 0.72), (W, T * 0.42)), "right": ((W - 12, T * 0.28), (0, T * 0.58))}[side]
    data = bpy.data.cameras.new("camera")
    data.angle = math.radians(78)
    o = bpy.data.objects.new("camera", data)
    o.location = at(*where, 150)
    o.rotation_euler = (at(*to, 105) - o.location).to_track_quat("-Z", "Y").to_euler()
    SCENE.collection.objects.link(o)
    SCENE.camera = o


shell()
furniture(D["other_plans"][0]["items"] if EVENING and D.get("other_plans") else PLAN["items"])
lamps()
camera()
world = bpy.data.worlds.new("world")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.85, 0.78, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.02 if EVENING else 1.5
SCENE.world = world
SCENE.render.engine = "CYCLES"
SCENE.cycles.device = "CPU"
SCENE.cycles.samples = 48 if FINAL else 16
SCENE.cycles.use_denoising = True
SCENE.render.resolution_x, SCENE.render.resolution_y = (1280, 800) if FINAL else (560, 350)
SCENE.view_settings.view_transform = "AgX"
SCENE.view_settings.exposure = 1.0 if EVENING else 1.2
SCENE.render.filepath = str(OUT)
bpy.ops.render.render(write_still=True)
print("written:", OUT)
