"""Export the finished .blend for an engine. The .blend itself stays as it is.

blender -b model.blend --python-exit-code 3 -P export_model.py -- model.glb        or .fbx
python export_model.py -- model.glb --blend model.blend                            with the bpy package
  --only TowerN     this object with all below it (repeat for more)
  --instancing      .glb only: also store scattered parts as EXT_mesh_gpu_instancing. Small, but they lose their names and
                    the engine must support it; deliver it beside a normal file that was checked

Blender's own exporter drops what a node tree places. Here every placed stone, slate or leaf becomes a real object
(Stone, Stone.0002, ...) that shares one mesh, so  count:Stone*  holds in the .blend and in the export.
Only a model that passed gate.py is exported under the name you give; any other becomes DRAFT_<name>.
Modifiers are applied, cutters and sources stay out, custom properties (motion, tags, evidence) go along.
Check the result:  verify_model.py -- measurements.csv --blend model.glb
"""
import argparse, collections, json, os, sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DRAFT, cli_args, read_json
from gate import stale, verdict

SOLID = ("MESH", "CURVE", "SURFACE", "FONT", "META")


def passed(blend):
    log, name = os.path.join(os.path.dirname(blend), "gates.json"), os.path.basename(blend)
    d = read_json(log) if os.path.exists(log) else {}
    return name in d and not name.startswith(DRAFT) and verdict(d[name]).startswith("PASSED") and not stale(os.path.dirname(blend), name, d[name], d)


def make_real(chosen):
    """What node trees place becomes objects. Returns {name: number}."""
    dg = bpy.context.evaluated_depsgraph_get()
    found, inside = [], set()
    for i in dg.object_instances:
        if i.is_instance and i.show_self and i.parent and i.object.type in SOLID:
            o, by = i.object.original, i.parent.original
            if by.hide_render or chosen is not None and by not in chosen:
                continue
            if o == by:      # a curve shows up like this too, as the mesh made of it
                if any(m.type == "NODES" for m in by.modifiers):
                    inside.add(by.name)
            else:
                found.append((o, by, i.matrix_world.copy()))
    if inside:
        sys.exit(f"FAIL {', '.join(sorted(inside))}: the node tree instances geometry it made itself, which no exporter keeps. Let a part make it and place that, or turn Realize on")
    # one at its own size keeps the plain name, so that a check such as Stone:x measures a real one
    found.sort(key=lambda f: abs(f[2].to_scale().x - f[0].matrix_world.to_scale().x))
    names = {o: o.name for o, _, _ in found}
    for o in names:
        o.name = "SOURCE_" + o.name
    made, given = collections.Counter(), {}
    for o, by, world in found:
        if o not in given:      # with its modifiers
            ev = o.evaluated_get(dg)
            given[o] = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        made[o] += 1
        new = bpy.data.objects.new(names[o] if made[o] == 1 else f"{names[o]}.{made[o]:04d}", given[o])
        for c in by.users_collection:
            c.objects.link(new)
        for k in o.keys():
            new[k] = o[k]
        new.parent, new.matrix_basis = by, by.matrix_world.inverted() @ world
        if chosen is not None:
            chosen.add(new)
    for by in {by for _, by, _ in found}:
        for m in [m for m in by.modifiers if m.type == "NODES"]:
            by.modifiers.remove(m)
    return {names[o]: n for o, n in made.items()}


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("out"); ap.add_argument("--blend"); ap.add_argument("--only", action="append", default=[])
    ap.add_argument("--instancing", action="store_true")
    a = ap.parse_args(argv)
    kind = os.path.splitext(a.out)[1].lower()
    if kind not in (".glb", ".gltf", ".fbx"):
        sys.exit("export to .glb, .gltf or .fbx")
    if a.blend:
        if not os.path.exists(a.blend):
            sys.exit(f"{a.blend} does not exist")
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    bpy.context.view_layer.update()
    chosen = None
    if a.only:
        missing = [n for n in a.only if n not in bpy.data.objects]
        if missing:
            sys.exit(f"--only: no object {', '.join(missing)}")
        chosen = {o for n in a.only for o in (bpy.data.objects[n], *bpy.data.objects[n].children_recursive)}
    if not passed(os.path.abspath(a.blend or bpy.data.filepath)) and not os.path.basename(a.out).startswith(DRAFT):
        a.out = os.path.join(os.path.dirname(a.out), DRAFT + os.path.basename(a.out))
        print(f"NOTE  this model did not pass gate.py (or changed since), so this is a draft: {a.out}")
    made = make_real(chosen)
    bpy.context.view_layer.update()
    for o in bpy.context.view_layer.objects:
        o.select_set(chosen is None or o in chosen)
    hidden = {o.name for c in bpy.data.collections if c.hide_render for o in c.all_objects}
    want = [o for o in bpy.context.view_layer.objects if o.select_get() and o.type in SOLID and not o.hide_render and o.name not in hidden]
    out = os.path.abspath(a.out)
    if kind == ".fbx":
        for o in bpy.context.view_layer.objects:
            o.select_set(o.select_get() and not o.hide_render and o.name not in hidden)
        bpy.ops.export_scene.fbx(filepath=out, use_selection=True, use_custom_props=True, use_mesh_modifiers=True, add_leaf_bones=False)
    else:
        bpy.ops.export_scene.gltf(filepath=out, export_format="GLB" if kind == ".glb" else "GLTF_SEPARATE", export_apply=True, export_extras=True, export_yup=True,
                                  use_renderable=True, use_selection=bool(a.only), export_gpu_instances=a.instancing)
    if kind != ".fbx" and not a.instancing:      # does the file hold what the model shows?
        import struct
        if kind == ".glb":
            with open(out, "rb") as f:
                f.seek(12); n, _ = struct.unpack("<I4s", f.read(8)); d = json.loads(f.read(n))
        else:
            d = read_json(out)
        there = {n.get("name") for n in d.get("nodes", []) if "mesh" in n}
        dg, lost = bpy.context.evaluated_depsgraph_get(), []
        for o in sorted((o for o in want if o.name not in there), key=lambda o: o.name):
            ev = o.evaluated_get(dg)
            if len(ev.to_mesh().polygons):
                lost.append(o.name)
            ev.to_mesh_clear()
        if lost:
            sys.exit(f"FAIL {len(lost)} visible objects are not in {a.out}: {', '.join(lost[:8])}")
    print(f"RESULT {a.out}: {len(want)} objects, {os.path.getsize(out) / 1e6:.2f} MB" + (", placed parts: " + ", ".join(f"{k} {n}x" for k, n in made.items()) if made else ""))
    sys.stdout.flush()


main()
