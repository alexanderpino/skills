#!/usr/bin/env python3
"""Things that give light and can be switched: a bulb, a street lamp, a candle, a sign, a dashboard, a lava lamp, a blade of light.

usage: light_up.py lights.json --blend model.blend --out lit.blend [--state on]      also from after/*.py: light_up("lights.json", "on")
lights.json: a list, one entry per thing that is switched at once
[{"name": "DeskLamp", "seen_on": "p4", "seen_off": "p5", "proof": "p6: 806 lm, 2700 K on the box",
  "glow": ["Bulb"], "lumen": 806, "kelvin": 2700, "covers": ["Shade"],
  "states": {"off": 0, "dim": 0.3, "on": 1}}]
name       also the name of an empty with the property `level`: 0 off, 1 on. Animate that, or set it in an engine; everything follows
glow       the objects that make the light themselves: bulb, tube, flame, LED, screen; not the shade it shines through
seen_on    a photo (or frame) of it burning; seen_off: one of it switched off. Off is not on without light: another colour, often another shape
lumen      all of its light, in lumen. Or candela_m2 for what is known by how bright it looks (a screen, a sign, a glowing knob)
kelvin     colour of white light, 1000 to 20000. Or colour: [r, g, b], linear, for coloured light
proof      where those two come from. Fiction has no lumen: "designed: ..." with what it is as bright as
covers     glass, shade or diffuser around it. Is it shut in by something light cannot get through, that is refused
beam       degrees: it shines one way through a reflector or lens (torch, spot, headlight): a spot of that width is added, along `aim`: [0, 0, -1]
lamp       true: adds a point light instead of letting the mesh light the scene: for EEVEE and engines, and for tiny bulbs that make grain in Cycles
states     level per state. Or {"level": 0, "hide": ["Blobs"], "show": ["ColdWax"]} when things come and go; "bent" from off to on is up to you
Numbers: 1 watt in Blender stands for 683 lumen, as in glTF, so lamps, screens and export agree. Do not mix with a sun of 1000 W/m2: daylight of
100000 lux is 146. An evening room then needs exposure +4: the line LOOK says how much, for the light level you name with --lux.
"""
import argparse, json, math, os, re, sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, read_json

LMW = 683.0
KEYS = {"name", "glow", "seen_on", "seen_off", "lumen", "candela_m2", "kelvin", "colour", "proof", "covers", "beam", "aim", "lamp", "states"}


class Refused(ValueError):
    pass


def white(kelvin):
    """Linear RGB of a glowing black body, luminance 1."""
    t = float(kelvin)      # why: fit of the Planckian locus by Kim and others (2002), good from 1667 K; below that its red end is used
    t = max(t, 1667)
    x = -.2661239e9 / t ** 3 - .2343589e6 / t ** 2 + .8776956e3 / t + .17991 if t < 4000 else -3.0258469e9 / t ** 3 + 2.1070379e6 / t ** 2 + .2226347e3 / t + .24039
    y = (-1.1063814 * x ** 3 - 1.3481102 * x ** 2 + 2.18555832 * x - .20219683 if t < 2222 else -.9549476 * x ** 3 - 1.37418593 * x ** 2 + 2.09137015 * x - .16748867 if t < 4000
         else 3.081758 * x ** 3 - 5.8733867 * x ** 2 + 3.75112997 * x - .37001483)
    c = np.array([[3.2406, -1.5372, -.4986], [-.9689, 1.8758, .0415], [.0557, -.204, 1.057]]) @ (x / y, 1, (1 - x - y) / y)
    return even(np.clip(c, 0, None))


def even(c):
    c = np.array(c, float)
    return c / (c @ (.2126, .7152, .0722))


def check(d):
    who = d.get("name") or "?"
    odd = set(d) - KEYS
    if odd:
        raise Refused(f"{who}: unknown: {', '.join(sorted(odd))}")
    if not d.get("name") or not d.get("glow"):
        raise Refused(f"{who}: name, and glow: which objects make the light?")
    for k in ("seen_on", "seen_off"):
        if not re.search(r"\b[a-z]+\d+\b|^designed: \S+ \S+", str(d.get(k, ""))):
            raise Refused(f"{who}: {k}: a photo from sources.md of it switched {k[5:]}" + (". A lamp that is off is not the same picture without light: white glass turns grey or yellow, wax lies at the bottom, a blade is gone" if k == "seen_off" else ""))
    if ("lumen" in d) == ("candela_m2" in d):
        raise Refused(f"{who}: how bright? lumen (on the box, in the data sheet) or candela_m2 (screens, signs), one of them")
    if ("kelvin" in d) == ("colour" in d):
        raise Refused(f"{who}: kelvin for white light or colour for coloured, one of them")
    if "kelvin" in d and not 1000 <= d["kelvin"] <= 20000:
        raise Refused(f"{who}: {d['kelvin']} K: white light runs from 1000 to 20000")
    if len(str(d.get("proof", "")).split()) < 2:
        raise Refused(f"{who}: proof: where do brightness and colour come from? A guess looks like a toy or like a floodlight")
    s = d.get("states") or {}
    level = {k: (v.get("level") if isinstance(v, dict) else v) for k, v in s.items()}
    if not all(isinstance(v, (int, float)) and 0 <= v <= 10 for v in level.values()) or 0 not in level.values() or not any(v > 0 for v in level.values()):
        raise Refused(f"{who}: states: levels, with one of 0 and one above it, as in {{\"off\": 0, \"on\": 1}}")
    if "beam" in d and not 1 <= d["beam"] <= 175:
        raise Refused(f"{who}: beam: 1 to 175 degrees; all around has no beam")


def area(o):
    m = o.matrix_world; me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh(); s = 0
    for p in me.polygons:
        q = [m @ me.vertices[i].co for i in p.vertices]
        s += sum((q[i] - q[0]).cross(q[i + 1] - q[0]).length for i in range(1, len(q) - 1)) / 2
    return s


def lets_through(o, i):
    """Does light get through this face at all: glass, alpha, translucent, or skin-deep scattering."""
    m = o.material_slots[i].material if i < len(o.material_slots) else None
    if m is None or not m.node_tree:
        return False
    trees, todo = [], [m.node_tree]
    while todo:
        t = todo.pop()
        if t in trees:
            continue
        trees.append(t)
        for n in t.nodes:
            if n.type == "GROUP" and n.node_tree:
                todo.append(n.node_tree)
            if n.type in ("BSDF_GLASS", "BSDF_TRANSPARENT", "BSDF_REFRACTION", "BSDF_TRANSLUCENT", "SUBSURFACE_SCATTERING"):
                return True
            if n.type == "BSDF_PRINCIPLED" and any(k in n.inputs and (n.inputs[k].is_linked or (n.inputs[k].default_value < 1 if k == "Alpha" else n.inputs[k].default_value > 0)) for k in ("Alpha", "Transmission Weight", "Subsurface Weight")):
                return True
    return False


def gets_out(glow, n=400):
    """The part of its light that reaches the open, counting what lets light through as open."""
    dg, rng, out, tried = bpy.context.evaluated_depsgraph_get(), np.random.default_rng(1), 0, 0
    for o in glow:
        me, m = o.data, o.matrix_world; r = m.to_3x3().inverted().transposed(); faces = list(me.polygons)
        for k in rng.integers(0, len(faces), n // len(glow)):
            p, no = m @ faces[k].center, (r @ faces[k].normal).normalized()
            d = Vector(rng.normal(size=3)).normalized(); d = d if d.dot(no) > 0 else -d
            at, open_ = p + no * 1e-5, True
            for _ in range(24):
                hit, q, _, i, who, _ = bpy.context.scene.ray_cast(dg, at, d)
                if not hit:
                    break
                if who.original not in glow and not lets_through(who.original, who.evaluated_get(dg).data.polygons[i].material_index):
                    open_ = (q - p).length > 40 * max(o.dimensions)      # why: a wall across the room is where the light should go
                    break
                at = q + d * 1e-5
            out += open_; tried += 1
    return out / max(tried, 1)


def driven(owner, path, rig, factor):
    f = owner.driver_add(path).driver; f.type = "SCRIPTED"
    v = f.variables.new(); v.name = "level"; v.targets[0].id = rig; v.targets[0].data_path = '["level"]'
    f.expression = f"level * {factor:.8g}"


def light_up(spec, state=None, lux=None):
    if isinstance(spec, (str, os.PathLike)):
        spec = read_json(spec)
    spec = spec if isinstance(spec, list) else [spec]
    O, out = bpy.data.objects, []
    bpy.context.view_layer.update()
    for d in spec:
        check(d)
        gone = [n for k in ("glow", "covers") for n in d.get(k, ()) if n not in O] + [n for s in d["states"].values() if isinstance(s, dict) for n in (*s.get("hide", ()), *s.get("show", ())) if n not in O]
        if gone:
            raise Refused(f"{d['name']}: no object {', '.join(gone)}")
        glow = [O[n] for n in d["glow"]]
        A = sum(area(o) for o in glow)
        if A < 1e-9:
            raise Refused(f"{d['name']}: {', '.join(d['glow'])} has no surface to give light")
        colour = white(d["kelvin"]) if "kelvin" in d else even(d["colour"])
        L = d.get("candela_m2") or d["lumen"] / (math.pi * A)
        lm = d.get("lumen") or L * math.pi * A
        if L > 6e7:      # why: a tungsten filament shines with some 1e7 cd/m2, the sun with 1.6e9
            raise Refused(f"{d['name']}: {L:.1e} cd/m2 on {A * 1e4:.3g} cm2: brighter than a glowing filament. Is the surface too small, or do the lumens belong to another part?")
        full = max(d["states"], key=lambda k: d["states"][k].get("level") if isinstance(d["states"][k], dict) else d["states"][k])
        come_and_go(d["states"], full); bpy.context.view_layer.update()      # as it stands when it burns
        if lm > 1 and "beam" not in d and gets_out(glow) < .02:
            raise Refused(f"{d['name']}: hardly any light gets out: {', '.join(d['glow'])} is shut in. Which of {', '.join(d.get('covers', ())) or 'its covers'} is glass or cloth? Give that a material that lets light through, or leave an opening")
        rig = O.get(d["name"])
        if rig is not None and (rig.type != "EMPTY" or "level" not in rig):
            raise Refused(f"{d['name']}: an object with that name is there already; the switch needs a name of its own")
        if rig is None:
            rig = O.new(d["name"], None); bpy.context.scene.collection.objects.link(rig); rig.empty_display_size = .05
            rig.location = sum((o.matrix_world @ (sum((Vector(c) for c in o.bound_box), Vector()) / 8) for o in glow), Vector()) / len(glow)
        rig["level"] = 0.0; rig.id_properties_ui("level").update(min=0, soft_max=1)
        rig["lumen"], rig["states"] = float(lm), json.dumps(d["states"])      # travels along in the extras of glTF
        own = "beam" in d or d.get("lamp")
        for o in glow:
            slots = o.material_slots if len(o.material_slots) else [o.data.materials.append(bpy.data.materials.new(f"{o.name} glow")) or o.material_slots[0]]
            for s in slots:
                m = s.material or bpy.data.materials.new(f"{o.name} glow")
                if m.users > 1 and not m.get("switch") == d["name"]:      # why: what shares its material would light up too
                    m = m.copy(); m.name = f"{o.name} glow"
                s.material = m; m["switch"] = d["name"]
                if not m.node_tree:
                    m.use_nodes = True
                p = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                if p is None:
                    raise Refused(f"{d['name']}: the material of {o.name} has no Principled BSDF to switch")
                p.inputs["Emission Color"].default_value = (*(colour / colour.max()), 1)
                strength = p.inputs["Emission Strength"]; strength.driver_remove("default_value")
                for n in [n for n in m.node_tree.nodes if n.name.startswith("outside only")]:
                    m.node_tree.nodes.remove(n)
                if lets_through(o, s.slot_index):      # why: the inside of clear or milky glass would shine too, and give a third more light than the box says
                    g, k = m.node_tree.nodes.new("ShaderNodeNewGeometry"), m.node_tree.nodes.new("ShaderNodeMath"); g.name = k.name = "outside only"
                    k.operation = "MULTIPLY_ADD"; m.node_tree.links.new(g.outputs["Backfacing"], k.inputs[0]); m.node_tree.links.new(k.outputs[0], strength)
                    driven(k.inputs[1], "default_value", rig, -L / LMW * colour.max()); driven(k.inputs[2], "default_value", rig, L / LMW * colour.max())
                else:
                    driven(strength, "default_value", rig, L / LMW * colour.max())
            o.visible_diffuse = not own      # why: with a lamp beside it, its light would count twice
        old = O.get(f"{d['name']} light")
        if old:
            bpy.data.objects.remove(old)
        if own:
            kind = "SPOT" if "beam" in d else "POINT"
            l = bpy.data.lights.new(f"{d['name']} light", kind); o = O.new(l.name, l); bpy.context.scene.collection.objects.link(o)
            o.parent = rig; o.location = (0, 0, 0); l.color = colour / colour.max(); l.shadow_soft_size = max(min(g.dimensions) for g in glow) / 2
            w = lm / LMW
            if kind == "SPOT":      # why: Blender's spot of P watt shines as a bulb of P watt would, in its cone only
                half = math.radians(d["beam"] / 2); w *= 2 / (1 - math.cos(half)); l.spot_size = 2 * half; l.spot_blend = .3
                o.rotation_euler = Vector(d.get("aim", (0, 0, -1))).to_track_quat("-Z", "Y").to_euler()
            driven(l, "energy", rig, w * colour.max())
            for g in glow:
                g.visible_shadow = False
        name = state if state is not None else full
        if name not in d["states"]:
            raise Refused(f"{d['name']}: no state {name}: {', '.join(d['states'])}")
        switch(rig, name)
        out.append((d["name"], name, lm, L))
        print(f"LIGHT {d['name']}: {lm:.3g} lm from {A * 1e4:.3g} cm2, so {L:.2g} cd/m2; {name}")
    lux = lux or 100
    print(f"LOOK at {lux:g} lux an exposure of {math.log2(math.pi * LMW / lux):+.1f} shows a surface as light as it is. The lamp itself may burn out white: on photos it does")
    return out


def come_and_go(states, state):
    """What a state hides is there in the others, what it shows is not."""
    for k, v in sorted(states.items(), key=lambda x: x[0] == state):
        for n in (*v.get("hide", ()), *v.get("show", ())) if isinstance(v, dict) else ():
            gone = (n in v.get("hide", ())) == (k == state)
            bpy.data.objects[n].hide_render = bpy.data.objects[n].hide_viewport = gone


def switch(rig, state):
    """Set one light to a state. For an animation: key rig["level"], and hide_render of what comes and goes."""
    states = json.loads(rig["states"]); s = states[state]
    come_and_go(states, state)
    rig["level"] = float(s.get("level") if isinstance(s, dict) else s); rig["state"] = state
    rig.update_tag(); bpy.context.view_layer.update()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("spec"); ap.add_argument("--blend", required=True); ap.add_argument("--out", required=True); ap.add_argument("--state"); ap.add_argument("--lux", type=float)
    a = ap.parse_args(cli_args())
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    try:
        done = light_up(a.spec, a.state, a.lux)
    except Refused as e:
        sys.exit(f"refused: {e}")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))
    print(f"RESULT {len(done)} switched. Render it on and off from the same place, beside the two photos")


if __name__ == "__main__":
    main()
