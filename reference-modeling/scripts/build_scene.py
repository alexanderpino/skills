"""Check a scene, ask it questions, and build it in Blender. The scene is data; this reader is the same for every project.

python build_scene.py -- scene --check                          read and check only, no Blender needed
python build_scene.py -- scene --where "w014"                   place, turn and size in the world     --tree   the hierarchy
python build_scene.py -- scene --find tag=glass type=window*    also host= parent= below= file= material= name= or an id pattern
blender -b --python-exit-code 3 -P build_scene.py -- scene model.blend          build
python build_scene.py -- scene model.blend                      build with the bpy package
Options: --book measurements.csv  --sources sources.md  --materials materials.csv   (these files when they exist)
         --only TowerN     this node with all below it, into a file of its own (repeat for more)
         --set detail=0.01 another value for a setting under vars, for a quick look or an LOD (repeat for more)
         --plan            what the next build would add, change and take away, and whether model.blend was changed by hand
         --gate            open questions count as errors
         --checked w014 sheet.png --photo p3   note in checked.csv that this node was compared with photo p3 of sources.md;
                                    expires when it changes. p3 must be on disk, and no render
                                    --measured photo_mask.png render.png  also measures the outline (render_view.py --mask
                                    makes the render); the gate report tells measured from looked at
         --fresh           make every shape again, and drop what was changed in model.blend by hand
Beside the scene folder: parts/*.py (shapes), formulas.py, rules.py, surfaces.py, nodegroups.py, systems/*.py, after/*.py.
Format and examples: references/build-structure.md. Every build starts from an empty file; only shapes whose code, sizes and
input files are unchanged are taken from the last model.blend, so building again always equals building fresh.
"""
import argparse, contextlib, csv, datetime, glob, hashlib, importlib.util, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True      # a quick edit of the same length would otherwise run the old code
from common import DRAFT, cli_args, is_picture, is_render, num, picture_of, read_bytes, read_csv, read_json, seen_from, write_json
from contact import Contact
from gate import inputs
from scene_graph import OWN, Scene, clean, degrees_of
from scene_values import Q


class Stop(Exception):
    pass


READ = []      # files opened since the last part began
sys.addaudithook(lambda event, args: READ.append(args[0]) if event == "open" and isinstance(args[0], str) else None)


def digest(path):
    return hashlib.sha1(read_bytes(path)).hexdigest()


class Builder:
    def __init__(self, scene, out, materials, fresh, only, about=None):
        import bpy
        self.bpy, self.scene, self.out, self.only = bpy, scene, os.path.abspath(out), only
        self.record = os.path.splitext(self.out)[0] + ".built.json"
        self.fresh, self.root, self.about = fresh, scene.root, about or {}
        self.rows = {r["material"]: r for r in read_csv(materials, ["material"])} if materials else {}
        self.imported, self.takes_ = {}, {}
        self.modules, self.materials, self.groups, self.made, self.kept = {}, {}, {}, 0, 0
        self.shapes, self.objects, self.cut = {}, {}, {}
        # every file that can influence a shape
        files = sorted(f for f in glob.glob(os.path.join(glob.escape(self.root), "parts", "**", "*"), recursive=True) if os.path.isfile(f) and "__pycache__" not in f)
        self.code = [(os.path.relpath(f, self.root), digest(f)) for f in files + [os.path.join(HERE, m + "_parts.py") for m in OWN]] + [bpy.app.version_string]

    def fault(self, n, text):
        self.scene.fault(n and n.id, (n.id + ": " if n else "") + text)

    # -------------------------------------------------------- code of the project
    @contextlib.contextmanager
    def among(self, folder):
        """Files of the project can import each other, at the top or inside a function, without clashing with those of the skill."""
        if folder == HERE:
            yield
            return
        beside = {os.path.basename(f)[:-3] for f in glob.glob(os.path.join(glob.escape(folder), "*.py"))}
        ours = self.imported.setdefault(folder, {})
        away = {k: sys.modules.pop(k) for k in beside if k in sys.modules}      # a helper called common.py is not ours
        sys.modules.update(ours)
        sys.path.insert(0, folder)
        try:
            yield
        finally:
            sys.path.remove(folder)
            ours.update({k: sys.modules.pop(k) for k in beside if k in sys.modules})
            sys.modules.update(away)

    def module(self, name, folder):
        """Loaded by its path, so that no name can clash with a script of the skill."""
        if (folder, name) not in self.modules:
            path = os.path.join(folder, name + ".py")
            spec = importlib.util.spec_from_file_location(f"project_{os.path.basename(folder)}_{name}", path)
            mod = importlib.util.module_from_spec(spec)
            with self.among(folder):
                exec(compile(read_bytes(path), path, "exec"), mod.__dict__)
            self.modules[folder, name] = mod
        return self.modules[folder, name]

    # -------------------------------------------------------- materials
    def material(self, name):
        bpy = self.bpy
        if name in self.materials:
            return self.materials[name]
        m = None
        if os.path.exists(os.path.join(self.root, "surfaces.py")):
            m = self.module("surfaces", self.root).make(name, self.rows.get(name))
            if m is not None and not isinstance(m, bpy.types.Material):
                raise Stop(f"surfaces.make({name}) returned {type(m).__name__}, not a material")
        if m is None:
            row = self.rows.get(name)
            m = bpy.data.materials.new(name if row else "PLACEHOLDER_" + name)
            if not m.node_tree:
                m.use_nodes = True
            p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
            h = (row or {}).get("base", "")
            if len(h) == 7 and h[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in h[1:]):
                lin = lambda c: c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
                p.inputs["Base Color"].default_value = (*(lin(int(h[k:k + 2], 16) / 255) for k in (1, 3, 5)), 1)
            if row:
                p.inputs["Metallic"].default_value = num(row.get("metal")) or 0
                r = [num(k) for k in row.get("roughness", "").split("-")]
                p.inputs["Roughness"].default_value = sum(r) / len(r) if None not in r else .5
        self.materials[name] = m
        return m

    # -------------------------------------------------------- shapes
    def arguments(self, n):
        """Sizes as Python receives them: files as full path, paths of anchors as points around this node."""
        import mathutils
        inputs = []

        def one(v):
            if isinstance(v, dict) and "file" in v:
                p = os.path.join(self.root, v["file"])
                inputs.append((v["file"], digest(p)))
                return p
            if isinstance(v, dict) and "path" in v:
                back = mathutils.Matrix(self.scene.nodes[n.id].world.tolist()).inverted()
                return [[round(c, 9) for c in back @ self.anchor(n, a)] for a in v["path"]]
            if isinstance(v, dict) and "node" in v:
                raise Stop("a part does not get other nodes. Use an anchor, a path, or a modifier that names the node")
            return [one(x) for x in v] if isinstance(v, list) else v
        return {k: one(v) for k, v in n.size.items()}, inputs

    def anchor(self, n, name):
        import mathutils
        who, _, point = name.rpartition(".")
        t = self.scene.nodes.get(who)
        if t is None or t.world is None:
            raise Stop(f"anchor {name}: {who} does not stand anywhere")
        if point == "origin":
            return mathutils.Vector(t.world[:3, 3])
        have = self.shapes.get(who, {}).get("anchors", {})
        if point not in have:
            raise Stop(f"{who} has no anchor {point}. It has: {', '.join(sorted(have)) or 'only origin'}")
        return mathutils.Matrix(t.world.tolist()) @ mathutils.Vector([a * b for a, b in zip(have[point], t.mirror)])

    def call(self, n, what, args):
        """Run a part and bring what it returns into one form: {"meshes": {name: data}, "anchors": {}, "opening": data or None}."""
        bpy = self.bpy
        import bmesh, inspect
        module, _, func = what.partition(".")
        f = getattr(self.module(module + "_parts", HERE) if module in OWN else self.module(module, os.path.join(self.root, "parts")), func)
        want = inspect.signature(f).parameters
        free = any(p.kind == p.VAR_KEYWORD for p in want.values())
        args = {k: v for k, v in args.items() if k in want or free}
        if "seed" in want and "seed" not in args:
            args["seed"] = int(hashlib.sha1(n.id.encode()).hexdigest()[:8], 16)
        if "detail" in want and "detail" not in args and "detail" in self.scene.names.vars:
            args["detail"] = self.scene.names.vars["detail"].x
        before = set(bpy.data.objects.keys())
        given = {os.path.realpath(v) for v in args.values() if isinstance(v, str)}
        READ.clear()
        with self.among(HERE if module in OWN else os.path.join(self.root, "parts")):
            got = f(**args)
        home = os.path.realpath(self.root) + os.sep
        secret = sorted({p[len(home):] for p in map(os.path.realpath, READ) if p.startswith(home) and p not in given and not p.startswith(home + "parts" + os.sep) and os.path.isfile(p)})
        if secret:
            raise Stop(f"{what} reads {', '.join(secret)} by itself, so a change there would go unnoticed. Give it as a size: {{file: {secret[0]}, source: ...}}")
        parts = got if isinstance(got, dict) else {"meshes": {"": got}}
        if set(parts) - {"meshes", "anchors", "opening"}:
            raise Stop(f"{what} returned a dict with {', '.join(sorted(set(parts) - {'meshes', 'anchors', 'opening'}))}; it may hold meshes, anchors and opening")

        def data(x, name):
            if isinstance(x, bmesh.types.BMesh):
                me = bpy.data.meshes.new(func)
                x.to_mesh(me)
                x.free()
                x = me
            elif isinstance(x, tuple) and len(x) == 2:
                me = bpy.data.meshes.new(func)
                me.from_pydata([tuple(v) for v in x[0]], [], [tuple(f) for f in x[1]])
                x = me
            elif isinstance(x, dict) and "bones" in x:
                return x
            elif not isinstance(x, (bpy.types.Mesh, bpy.types.Curve)):
                raise Stop(f"{what} returned {type(x).__name__}. A part returns a Mesh, a Curve, a bmesh, (vertices, faces), {{'bones': ...}}, or a dict of these under meshes")
            if isinstance(x, bpy.types.Mesh) and (not len(x.vertices) or x.validate()):
                raise Stop(f"{what} returned an empty or broken shape{' for ' + name if name else ''}")
            return x
        out = {"meshes": {k: data(v, k) for k, v in (parts.get("meshes") or {}).items() if v is not None},
               "anchors": {k: [float(c) for c in v] for k, v in (parts.get("anchors") or {}).items()},
               "opening": data(parts["opening"], "opening") if parts.get("opening") is not None else None,
               "left_out": sorted(k for k, v in (parts.get("meshes") or {}).items() if v is None)}
        out["anchors"] = {**self.corners(out["meshes"].values()), **out["anchors"]}
        extra = set(bpy.data.objects.keys()) - before if len(bpy.data.objects) != len(before) else ()
        if extra:
            raise Stop(f"{what} puts objects in the scene. A part only returns shapes")
        return out

    def landed(self, n, parent):
        """Where a node lands on the surface of another, seen straight down that node's own z axis. Without its modifiers."""
        import numpy as np
        from mathutils import Matrix, Vector
        from mathutils.bvhtree import BVHTree
        who, (x, y, r, lean) = n.anchor.rpartition(".")[0], n.on
        t = self.scene.nodes[who]
        if who not in self.grounds:
            vs, fs = [], []
            for m in self.shapes[who]["meshes"].values():
                if isinstance(m, self.bpy.types.Mesh):
                    k = len(vs)
                    vs += [v.co.copy() for v in m.vertices]
                    fs += [[k + i for i in p.vertices] for p in m.polygons]
            self.grounds[who] = BVHTree.FromPolygons(vs, fs) if fs else None, max((v.z for v in vs), default=0)
        tree, top = self.grounds[who]
        ring = [(x, y)] + ([(x + r * math.cos(a * math.pi / 4), y + r * math.sin(a * math.pi / 4)) for a in range(8)] if r else [])
        hits = [tree.ray_cast(Vector((*p, top + 1)), Vector((0, 0, -1))) if tree else (None,) for p in ring]
        if any(h[0] is None for h in hits):
            raise Stop(f"at: {who} has no surface below x {x:.3f}, y {y:.3f}" + (f" with {r:.3f} around it" if r else ""))
        up, p = hits[0][1], hits[0][0]
        if r:      # rests on the rim: square on its mean plane, or level on the highest point
            q = [h[0] for h in hits[1:]]
            up = sum(((q[(k + 2) % 8] - q[k]).cross(q[(k + 4) % 8] - q[k]).normalized() for k in range(8)), Vector()).normalized()
            p.z = sum(h.z for h in q) / 8 if lean else max(h.z for h in q)
        m = Matrix.Translation(p)
        if lean:
            m = m @ Vector((0, 0, 1)).rotation_difference(up).to_matrix().to_4x4()
        flip = np.diag([*t.mirror, 1.0])
        m = np.array(t.world) @ flip @ np.array(m) @ flip
        return np.linalg.inv(parent.world) @ m if parent else m

    def corners(self, shapes):
        """Anchors every shape has: the middle of each side, or the ends of a curve."""
        pts = [v.co for m in shapes if isinstance(m, self.bpy.types.Mesh) for v in m.vertices]
        if not pts:
            ends = [p.co for m in shapes if isinstance(m, self.bpy.types.Curve) for s in list(m.splines)[:1] for w in [s.bezier_points if s.type == "BEZIER" else s.points] if len(w) for p in (w[0], w[-1])]
            return {k: list(p)[:3] for k, p in zip(("start", "end"), ends)}
        lo, hi = ([f(p[k] for p in pts) for k in range(3)] for f in (min, max))
        mid = [(a + b) / 2 for a, b in zip(lo, hi)]
        put = lambda k, v: [*mid[:k], v, *mid[k + 1:]]
        return {"center": mid, "left": put(0, lo[0]), "right": put(0, hi[0]), "front": put(1, lo[1]), "back": put(1, hi[1]), "bottom": put(2, lo[2]), "top": put(2, hi[2])}

    def key(self, what, args, n):
        import inspect
        auto = [n.id if self.takes(what, "seed") and "seed" not in args else "", self.scene.names.vars["detail"].x if "detail" in self.scene.names.vars and self.takes(what, "detail") else ""]
        return hashlib.sha1(json.dumps([self.code, what, clean(args), auto], sort_keys=True).encode()).hexdigest()[:16]

    def takes(self, what, name):
        if what not in self.takes_:
            module, _, func = what.partition(".")
            f = getattr(self.module(module + "_parts", HERE) if module in OWN else self.module(module, os.path.join(self.root, "parts")), func)
            self.takes_[what] = set(f.__code__.co_varnames[:f.__code__.co_argcount + f.__code__.co_kwonlyargcount])
        return name in self.takes_[what]

    def shape(self, n, what):
        """The shape of a node: made now, made before in this build, or taken from the last model."""
        bpy = self.bpy
        args, inputs = self.arguments(n)
        key = self.key(what, {**args, "_files": inputs}, n)
        if key in self.known:
            return self.known[key]
        old = self.old.get(key)
        if old is not None:
            got = {"meshes": {k: self.loaded[m] for k, m in old["meshes"].items()}, "anchors": old["anchors"], "opening": self.loaded[old["opening"]] if old["opening"] else None, "left_out": old.get("left_out", [])}
            self.kept += 1
        else:
            got = self.call(n, what, args)
            self.made += 1
        got["key"] = key
        for k, me in [*got["meshes"].items(), ("opening", got["opening"])]:
            if isinstance(me, bpy.types.Mesh):
                me.name = f"{key}|{k}"
        self.known[key] = got
        return got

    def dressed(self, got, name, n):
        """The mesh with the materials and the mirror of this node; equal ones are shared."""
        bpy = self.bpy
        me = got["meshes"][name]
        mat = n.material.get(name, n.material.get("")) if isinstance(n.material, dict) else n.material
        extra = set(n.material) - set(got["meshes"]) - set(got.get("left_out", ())) - {""} if isinstance(n.material, dict) else ()
        if extra:
            raise Stop(f"material names {', '.join(sorted(extra))}, but the part has {', '.join(sorted([*got['meshes'], *got.get('left_out', ())]))}")
        if mat is None and isinstance(n.material, dict):
            self.scene.notes.append((n.id, f"{n.id}: {name or 'its shape'} has no material"))
        slots = mat if isinstance(mat, list) else [mat] if mat else []
        flip = tuple(n.mirror)
        k = (got["key"], name, tuple(slots), flip)
        if k in self.final:
            return self.final[k]
        if isinstance(me, dict):
            self.final[k] = me
            return me
        own = me.copy()
        if min(flip) < 0 and isinstance(own, bpy.types.Mesh) and "turn" in own.attributes:      # places for a node group turn along
            for a in own.attributes["turn"].data:
                a.vector = [v * flip[0] * flip[1] * flip[2] * flip[i] for i, v in enumerate(a.vector)]
        if min(flip) < 0:
            import mathutils
            own.transform(mathutils.Matrix.Diagonal((*flip, 1)))
            if flip[0] * flip[1] * flip[2] < 0 and isinstance(own, bpy.types.Mesh):
                own.flip_normals()
        if slots or len(own.materials):
            while len(own.materials) < len(slots):
                own.materials.append(None)
            for i, s in enumerate(slots):
                own.materials[i] = self.material(s)
        self.final[k] = own
        return own

    # -------------------------------------------------------- objects
    def make(self, name, data, n, collection):
        bpy = self.bpy
        o = bpy.data.objects.new(name, data)
        if o.name != name:
            raise Stop(f"the name {name} is taken by another object")
        collection.objects.link(o)
        o["node"] = n.id
        return o

    def collection(self, name, hide=False):
        bpy = self.bpy
        c = self.collections.get(name)
        if c is None:
            c = self.collections[name] = bpy.data.collections.new(name)
            bpy.context.scene.collection.children.link(c)
            c.hide_render = hide
        return c

    def build(self):
        bpy = self.bpy
        import mathutils
        self.grounds = {}
        self.known, self.final, self.collections, self.old, self.loaded = {}, {}, {}, {}, {}
        rec = read_json(self.record) if os.path.exists(self.record) else {}
        exists = os.path.exists(self.out)
        if exists and not self.fresh and rec.get("sha1") != digest(self.out):
            raise Stop(f"{os.path.basename(self.out)} was changed since the last build, by hand or by another script. Put that change in the scene, a part, or after/*.py; --fresh drops it")
        if exists and self.only and not self.fresh and rec.get("only") != sorted(self.only):
            raise Stop(f"{os.path.basename(self.out)} holds another selection. Give --only its own output file")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if exists and not self.fresh and rec.get("code") == json.loads(json.dumps(self.code)):
            self.old = rec["shapes"]
            names = {m for s in self.old.values() for m in [*s["meshes"].values(), s["opening"]] if m}
            with bpy.data.libraries.load(self.out, link=False) as (have, get):
                get.meshes = [m for m in have.meshes if m in names]
            for lib in list(bpy.data.libraries):      # else Blender refuses to write over it
                bpy.data.libraries.remove(lib)
            self.loaded = dict(zip([m.name for m in get.meshes if m], [m for m in get.meshes if m]))
            self.old = {k: s for k, s in self.old.items() if all(m in self.loaded for m in [*s["meshes"].values(), s["opening"]] if m)}
        nodes = self.scene.nodes
        for n in nodes.values():
            try:
                self.one(n)
            except Stop as e:
                self.fault(n, str(e))
            except Exception as e:
                self.fault(n, f"{n.part or 'node'} stopped: {type(e).__name__}: {e}" + self.line_of(e))
        if not self.scene.errors:
            self.weights()
            try:
                self.stand()
            except Stop as e:
                self.scene.errors.append(("pose", str(e)))
            self.run("systems")
            for n in nodes.values():
                self.dress(n)
            self.motions()
            self.run("after")
            bpy.context.view_layer.update()
            if not self.scene.errors:
                self.look()
            if not self.scene.errors:
                self.lost(rec)
        if self.scene.errors:
            return None
        # keep the raw shapes for the next build
        keep = {}
        for k, g in self.known.items():
            if all(isinstance(m, bpy.types.Mesh) for m in [*g["meshes"].values(), *([g["opening"]] if g["opening"] else [])]):
                keep[k] = {"meshes": {a: m.name for a, m in g["meshes"].items()}, "anchors": g["anchors"], "opening": g["opening"].name if g["opening"] else None, "left_out": g.get("left_out", [])}
                for m in [*g["meshes"].values(), *([g["opening"]] if g["opening"] else [])]:
                    m.use_fake_user = True
        for m in self.loaded.values():
            if not m.users:
                bpy.data.meshes.remove(m)
        bpy.context.preferences.filepaths.save_version = 0
        part = self.out + ".part.blend"      # so that a crash never leaves half a file
        bpy.ops.wm.save_as_mainfile(filepath=part, compress=True)
        os.replace(part, self.out)
        people = {p.name for o in bpy.data.objects if o.type == "ARMATURE" for p in self.above(o)}
        world = {i: {"parent": n.parent, "up": n.host or n.parent, "materials": sorted({m for m in (n.material.values() if isinstance(n.material, dict) else [n.material]) if isinstance(m, str)}), "world": clean(n.world.tolist()), "size": clean(n.size), "tags": n.tags, "type": n.type, "file": n.file, "key": self.scene.key(n), "look": self.scene.key(n, pose=False), **({"figure": True} if self.alive([*n.pieces, *(self.objects[i].children_recursive if i in self.objects and i in people else ())]) else {}),
                     "anchors": self.shapes.get(i, {}).get("anchors", {})} for i, n in nodes.items()}
        write_json(self.record, {"sha1": digest(self.out), "only": sorted(self.only), "code": self.code, "shapes": keep, "target": self.scene.target, "paint": list(self.rows.values()), "nodes": world, "loose": self.loose,
                   "waived": waivers(self.scene)[1], **{k: v for k, v in self.about.items() if k != "removed"}})
        return f"{len(bpy.data.objects)} objects, {len(self.known)} shapes: {self.made} made, {self.kept} kept"

    @staticmethod
    def line_of(e):
        t = e.__traceback__
        last = ""
        while t:
            f = t.tb_frame.f_code.co_filename
            if HERE not in f or "_parts.py" in f:
                last = f" ({os.path.basename(f)} line {t.tb_lineno})"
            t = t.tb_next
        return last

    def one(self, n):
        bpy = self.bpy
        import mathutils, numpy as np
        if n.world is None:      # stands on an anchor, or below something that does
            p = self.scene.nodes.get(n.parent)
            if n.on:
                n.local = self.landed(n, p) @ n.local
            elif n.anchor:
                there = self.anchor(n, n.anchor)
                w = mathutils.Matrix(p.world.tolist()).inverted() @ there if p else there
                n.local[:3, 3] += np.array(w)
            n.world = (p.world if p else np.eye(4)) @ n.local
        got = self.shape(n, n.part) if n.part else {"meshes": {}, "anchors": {}, "opening": None}
        if n.source and len(got["meshes"]) > 1:
            got = self.joined(n, got)
        self.shapes[n.id] = got
        home = self.collection("Sources", True) if n.source else self.collection(n.component)
        single = list(got["meshes"]) == [""]
        main = self.make(n.id, None if not single or isinstance(got["meshes"][""], dict) else self.dressed(got, "", n), n, home)
        if single and isinstance(got["meshes"][""], dict):
            bpy.data.objects.remove(main)
            main = self.skeleton(n, got["meshes"][""], home)
        parent = self.objects.get(n.parent)
        main.parent = parent
        if n.bone:
            if parent is None or parent.type != "ARMATURE" or n.bone not in parent.data.bones:
                raise Stop(f"bone {n.bone} does not exist in {n.parent}")
            main.parent_type, main.parent_bone = "BONE", n.bone
            b = parent.data.bones[n.bone]      # places are measured from the parent itself, not from the tip of the bone
            main.matrix_parent_inverse = (b.matrix_local @ mathutils.Matrix.Translation((0, b.length, 0))).inverted()
        loc, rot, _ = mathutils.Matrix(n.local.tolist()).decompose()
        main.location, main.rotation_euler = loc, rot.to_euler()
        pieces = [main]
        if not single:
            for k in got["meshes"]:
                piece = self.make(f"{n.id}.{k}", self.dressed(got, k, n), n, home)
                piece.parent = main
                pieces.append(piece)
        for o in pieces:
            if n.source:
                o.hide_render = True      # only what is placed from it shows
            if n.evidence:
                o["evidence"] = json.dumps(n.evidence)
            if n.tags:
                o["tags"] = " ".join(n.tags)
            if n.name:
                o["title"] = n.name
        for k, v in n.data.items():
            main[k] = v
        self.objects[n.id] = main
        n.pieces = [o for o in pieces if o.type != "EMPTY"]
        if n.opening and n.host and self.scene.nodes[n.host].part:      # with --only the wall can be absent
            data = got["opening"] if n.opening is True else None
            wall = self.scene.nodes[n.host].material
            inside = n.inside or (wall if isinstance(wall, str) else wall[0] if isinstance(wall, list) else None)
            if isinstance(n.opening, dict):
                s = self.shape(n, n.opening["part"])
                data = s["meshes"].get("")
            if data is None:
                raise Stop(f"opening: {n.part or 'without a part, a node'} returns no opening. Return one, or write opening: {{part: native.hole}}")
            cutter = self.make("CUT_" + n.id, self.dressed({"meshes": {"": data}, "key": data.name}, "", type("N", (), {"material": inside, "mirror": n.mirror})), n, self.collection("Openings", True))
            cutter.parent, cutter.display_type, cutter.hide_render = main, "WIRE", True
            self.cut.setdefault(n.host, []).append((n, cutter))

    def joined(self, n, got):
        """A node group places one object, so the meshes of a source become one, each with its own material."""
        import bmesh
        slots, bm = [], bmesh.new()
        for k in got["meshes"]:
            me = self.dressed(got, k, n)
            at = len(slots)
            slots += list(me.materials) or [None]
            before = len(bm.faces)
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()
            for f in bm.faces[before:]:
                f.material_index += at
        me = self.bpy.data.meshes.new(n.id)
        bm.to_mesh(me)
        bm.free()
        for m in slots:
            me.materials.append(m)
        n.material, n.mirror_done = None, True
        self.final[got["key"] + n.id, "", (), tuple(n.mirror)] = me
        return {**got, "key": got["key"] + n.id, "meshes": {"": me}}

    def skeleton(self, n, given, home):
        """Bones from {"bones": {name: {"head": .., "tail": .., "parent": ..}}}, made in Blender's own edit mode."""
        bpy = self.bpy
        arm = bpy.data.armatures.new(n.id)
        o = self.make(n.id, arm, n, home)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        flip = lambda p: [a * b for a, b in zip(p, n.mirror)]
        for k, b in given["bones"].items():
            e = arm.edit_bones.new(k)
            e.head, e.tail = flip(b["head"]), flip(b["tail"])
        for k, b in given["bones"].items():
            if b.get("parent"):
                if b["parent"] not in arm.edit_bones:
                    bpy.ops.object.mode_set(mode="OBJECT")
                    raise Stop(f"bone {k}: parent {b['parent']} does not exist")
                arm.edit_bones[k].parent = arm.edit_bones[b["parent"]]
                arm.edit_bones[k].use_connect = bool(b.get("connect"))
        bpy.ops.object.mode_set(mode="OBJECT")
        self.posed = getattr(self, "posed", []) + [(n, o, given["bones"], flip)]
        return o

    def stand(self):
        """The pose of a skeleton, after the skin has its weights. Per bone, points in the space of the skeleton:
        aim: [x, y, z]                 it points there
        reach: [x, y, z], bend: [..]   its tail gets there by turning it and the bone above; the joint between them goes toward bend
        face: [x, y, z]                it turns about its own length until its front points there (chest, head, palm)
        look: [x, y, z]                its front points straight there (head, eyes): turns and nods at once
        front: [x, y, z]               which way its front points in the rest pose; without it the way the whole figure faces"""
        from body import Body
        Matrix, Vector = self.mathutils_()
        for n, o, bones, flip in getattr(self, "posed", []):
            view = self.bpy.context.view_layer
            jobs, me = {}, None
            for k, b in bones.items():
                if set(b) - {"head", "tail", "parent", "connect", "aim", "reach", "bend", "face", "look", "front"}:
                    raise Stop(f"{n.id}: bone {k} does not know {', '.join(sorted(set(b) - {'head', 'tail', 'parent', 'connect', 'aim', 'reach', 'bend', 'face', 'look', 'front'}))}")
                if b.get("aim") and any(c.get("parent") == k and c.get("reach") for c in bones.values()):
                    raise Stop(f"{n.id}: bone {k}: aim would be undone by the bone below it that has to reach")
                if (b.get("face") or b.get("look")) and not b.get("front"):
                    me = me or Body(o)
                    if me.front0() is None:
                        raise Stop(f"{n.id}: bone {k}: which way does it face? Give front: [x, y, z], its front in the rest pose")
                if b.get("face") and any(c.get("parent") == k and c.get("reach") for c in bones.values()):
                    raise Stop(f"{n.id}: bone {k}: face would turn away the bone below it that has to reach. Turn the hand instead")
                if b.get("aim"):
                    jobs[k] = [(k, Vector(flip(b["aim"])))]
                if b.get("reach"):
                    if not b.get("parent") or not b.get("bend"):
                        raise Stop(f"{n.id}: bone {k}: reach needs a parent bone and bend, a point the joint goes toward")
                    jobs[b["parent"]] = [(b["parent"], k, Vector(flip(b["reach"])), Vector(flip(b["bend"])))]

            def turn(k, to):
                view.update()
                p = o.pose.bones[k]
                at = p.head.copy()
                spin = (p.tail - at).rotation_difference(to - at)
                p.matrix = Matrix.Translation(at) @ spin.to_matrix().to_4x4() @ Matrix.Translation(-at) @ p.matrix

            def front(k):
                rest = o.data.bones[k].matrix_local.to_3x3()
                f = Vector(flip(bones[k]["front"])).normalized() if bones[k].get("front") else me.front0()
                return (o.pose.bones[k].matrix.to_3x3() @ rest.inverted() @ f).normalized()

            def spin(k, q):
                p = o.pose.bones[k]
                at = p.head.copy()
                p.matrix = Matrix.Translation(at) @ q.to_matrix().to_4x4() @ Matrix.Translation(-at) @ p.matrix

            def turn_front(k):
                b = bones.get(k, {})
                if b.get("look"):
                    view.update()
                    spin(k, front(k).rotation_difference(Vector(flip(b["look"])) - o.pose.bones[k].head))
                if b.get("face"):
                    view.update()
                    p = o.pose.bones[k]
                    axis = (p.tail - p.head).normalized()
                    flat = lambda v: v - axis * v.dot(axis)
                    a, c = flat(front(k)), flat(Vector(flip(b["face"])) - p.head)
                    if a.length < 1e-6 or c.length < 1e-6:
                        raise Stop(f"{n.id}: bone {k}: face lies along the bone itself, so turning it changes nothing. Use look or aim")
                    spin(k, a.rotation_difference(c))
            for p in o.data.bones:      # parents come first in this list
                if not jobs.get(p.name):
                    turn_front(p.name)
                for j in jobs.get(p.name, []):
                    if len(j) == 2:
                        turn(*j)
                        turn_front(p.name)
                        continue
                    k, low, to, bend = j
                    view.update()
                    a, l1, l2 = o.pose.bones[k].head.copy(), o.data.bones[k].length, o.data.bones[low].length
                    d = (to - a).length
                    if d > l1 + l2 + 1e-6 or d < abs(l1 - l2):
                        raise Stop(f"{n.id}: {low} cannot get there: {d * 1000:.0f} mm away, and {k} with {low} reach {abs(l1 - l2) * 1000:.0f} to {(l1 + l2) * 1000:.0f} mm. "
                                   f"People move the seat, lean or take a step; do not stretch the arm")
                    x = (to - a).normalized()
                    side = bend - a - x * (bend - a).dot(x)
                    if side.length < 1e-6:
                        raise Stop(f"{n.id}: {low}: bend lies on the line to reach, so it says nothing about where the joint goes")
                    c = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)
                    turn(k, a + x * l1 * c + side.normalized() * l1 * max(0, 1 - c * c) ** .5)
                    turn(low, to)
                    view.update()
                    if (off := (o.pose.bones[low].tail - to).length) > .002:
                        raise Stop(f"{n.id}: {low} ends {off * 1000:.0f} mm beside its goal: does it start at the end of {k}?")
                    turn_front(low)
            view.update()

    def above(self, o):
        while o.parent:
            o = o.parent
            yield o

    def alive(self, objects):
        """A skeleton with a head and legs."""
        rigs = [o for o in objects if o.type == "ARMATURE"]
        if rigs:
            from body import part
        return any({"head", "thigh"} <= {part(b.name) for b in o.data.bones} for o in rigs)

    def mathutils_(self):
        from mathutils import Matrix, Vector
        return Matrix, Vector

    def weights(self):
        """A mesh with an ARMATURE modifier but no weights gets Blender's automatic ones."""
        for n in self.scene.nodes.values():
            for m in n.modifiers:
                if m["type"] == "ARMATURE":
                    rig = self.objects.get((m["set"].get("object") or ({},))[0].get("node"))
                    for o in n.pieces:
                        if rig and o.type == "MESH" and not len(o.vertex_groups):
                            bpy = self.bpy
                            o.data = o.data.copy()
                            keep = o.parent, o.matrix_basis.copy()
                            bpy.context.view_layer.update()
                            with bpy.context.temp_override(object=rig, active_object=rig, selected_objects=[o], selected_editable_objects=[o]):
                                bpy.ops.object.parent_set(type="ARMATURE_AUTO")
                            o.modifiers.clear()
                            o.parent, o.matrix_basis = keep
                            o.matrix_parent_inverse.identity()

    # -------------------------------------------------------- modifiers, node groups, motion
    def dress(self, n):
        bpy = self.bpy
        if not n.pieces and n.modifiers:
            return self.fault(n, "has modifiers but no shape")
        steps = list(n.modifiers)
        if n.id in self.cut and not any(m.get("from") == "openings" for m in steps):
            steps.insert(0, {"type": "BOOLEAN", "from": "openings", "set": {}})
        for o in n.pieces:
            if o.type not in ("MESH", "CURVE"):
                continue
            for m in steps:
                try:
                    if m.get("from") == "openings":
                        if n.id not in self.cut:
                            continue
                        c = bpy.data.collections.get("OPENINGS_" + n.id) or bpy.data.collections.new("OPENINGS_" + n.id)
                        for _, cutter in self.cut[n.id]:
                            if cutter.name not in c.objects:
                                c.objects.link(cutter)
                        mod = o.modifiers.new("Openings", "BOOLEAN")
                        quick = "MANIFOLD" in mod.bl_rna.properties["solver"].enum_items      # 30 times faster than EXACT, from Blender 4.5; look() falls back on that
                        mod.operation, mod.operand_type, mod.collection, mod.solver, mod.material_mode = "DIFFERENCE", "COLLECTION", c, "MANIFOLD" if quick else "EXACT", "TRANSFER"
                    elif "from" in m:
                        raise Stop("from knows only openings")
                    else:
                        mod = o.modifiers.new(m["type"].title(), m["type"])
                        if mod is None:
                            raise Stop(f"does not fit a {o.type.lower()}")
                    if m["type"] == "NODES":
                        self.nodekit.apply(mod, self.group(m["group"]), {k: self.objects[v["node"]] if isinstance(v, dict) else v for k, v in m["inputs"].items()})
                        continue
                    if m["type"] == "BEVEL":      # Blender stops a bevel at the shortest edge, so on a curve nothing is left of it, without a word
                        mod.use_clamp_overlap = False
                    self.fill(mod, m["set"], n)
                    if m["type"] == "BEVEL" and "segments" not in m["set"]:      # a larger rounding gets more; segments: 1 is a flat chamfer
                        from native_parts import rounding
                        mod.segments = rounding(mod.width, self.scene.names.vars["detail"].x if "detail" in self.scene.names.vars else None)
                except Exception as e:
                    self.fault(n, f"modifier {m['type']}: {e}")
            if n.id in self.cut and o.type == "MESH" and any(p.use_smooth for p in o.data.polygons):
                self.nodekit.apply(o.modifiers.new("Smooth", "NODES"), self.group("smooth_by_angle"), {"Angle": math.radians(30)})      # else the cut leaves streaks
            for m in n.constraints:
                try:
                    c = o.constraints.new(m["type"])
                    self.fill(c, m["set"], n)
                except Exception as e:
                    self.fault(n, f"constraint {m['type']}: {e}")

    def fill(self, mod, given, n):
        for k, (v, loose, kind) in given.items():
            p = mod.bl_rna.properties.get(k)
            if p is None or p.is_readonly:
                raise Stop(f"has no setting {k}. It has: {', '.join(q.identifier for q in mod.bl_rna.properties if not q.is_readonly and q.identifier not in ('rna_type', 'name', 'type'))}")
            if p.type == "FLOAT" and isinstance(v, (int, float)) and v and not isinstance(v, bool):
                turns = p.unit == "ROTATION"
                if loose and not (p.subtype in ("FACTOR", "PERCENTAGE") or turns and v % 90 == 0):
                    raise Stop(f"{k}: {v} is a loose number. Give it a row in the book, or {{value, unit{': deg' if turns else ''}, why}}")
                if loose and turns:
                    v = math.radians(v)
                if kind and (kind == "deg") != turns and p.unit in ("ROTATION", "LENGTH"):
                    raise Stop(f"{k} is {'an angle' if turns else 'a length'}, not {'degrees' if kind == 'deg' else 'metres'}")
            elif p.type == "FLOAT" and loose and isinstance(v, list) and any(x not in (0, 1, -1) for x in v):
                raise Stop(f"{k}: {v} holds loose numbers. Give them rows in the book, or {{value, unit, why}}")
            if isinstance(v, dict):
                v = self.objects[v["node"]] if "node" in v else self.bpy.data.collections[v["collection"]]
            elif p.type == "INT" and not isinstance(v, list):
                v = round(v)
            elif p.type == "ENUM" and p.is_enum_flag:
                v = set(v if isinstance(v, list) else [v])
            setattr(mod, k, v)

    @property
    def nodekit(self):
        import nodekit
        return nodekit

    def group(self, name):
        """A node group made from code: nodegroups.py of the project first, then the one of the skill."""
        if name not in self.groups:
            for folder in (self.root, HERE):
                if os.path.exists(os.path.join(folder, "nodegroups.py")):
                    f = getattr(self.module("nodegroups", folder), name, None)
                    if f:
                        self.groups[name] = f()
                        break
            else:
                raise Stop(f"no function {name} in nodegroups.py")
        return self.groups[name]

    def motions(self):
        """Hinge, slide and spin stay data for the engine; what follows another part also gets a driver here."""
        follow, posed = [], []
        for n in self.scene.nodes.values():
            if not n.motion:
                continue
            o, k = self.objects[n.id], "xyz".index(n.motion["axis"])
            if n.motion["joint"] != "slide" and o.parent_type != "BONE":      # the joint turns first, so about the own axis of a part that stands askew
                m = o.matrix_basis.to_3x3()
                o.rotation_mode = ("XYZ", "YXZ", "ZXY")[k]
                o.rotation_euler = m.to_euler(o.rotation_mode)
            turned = n.motion["joint"] != "slide"
            sign = n.mirror[k] * (n.mirror[0] * n.mirror[1] * n.mirror[2] if turned else 1)
            given = {**n.motion, **({"range": sorted(float(sign * v) for v in n.motion["range"])} if "range" in n.motion else {}), **({"pose": float(sign * n.motion["pose"])} if "pose" in n.motion else {})}
            o["motion"] = json.dumps(given)
            if given.get("pose"):
                posed.append((o, k, turned, given["pose"]))
            f = n.motion.get("follows")
            if f:
                lead = self.scene.nodes[f["node"]]
                if not lead.motion:
                    self.fault(n, f"follows {lead.id}, which has no motion")
                    continue
                turn = lead.motion["joint"] != "slide"
                sign2 = lead.mirror["xyz".index(lead.motion["axis"])] * (lead.mirror[0] * lead.mirror[1] * lead.mirror[2] if turn else 1)
                follow.append((n, o, k, turned, lead, turn, float(f["ratio"] * sign * sign2)))
        for n, o, k, turned, lead, turn, ratio in follow:
            src, j = self.objects[lead.id], "xyz".index(lead.motion["axis"])
            way, along = src.matrix_basis.to_3x3().col[j], o.matrix_basis.to_3x3().col[k]
            for a in (k,) if turned else [a for a in range(3) if abs(along[a]) > 1e-9]:
                path = "rotation_euler" if turned else "location"
                start = float(getattr(o, path)[a])
                d, moved = o.driver_add(path, a).driver, []
                for b in (j,) if turn else [b for b in range(3) if abs(way[b]) > 1e-9]:      # what the leading part moved about or along its own axis
                    v = d.variables.new()
                    v.name, there = "xyz"[b], "rotation_euler" if turn else "location"
                    v.targets[0].id, v.targets[0].data_path = src, f"{there}[{b}]"
                    moved.append(f"({v.name} - {float(getattr(src, there)[b])!r}) * {1.0 if turn else float(way[b])!r}")
                d.expression = f"{start!r} + ({' + '.join(moved)}) * {ratio * (1.0 if turned else float(along[a]))!r}"
                self.bpy.context.view_layer.update()
                if not d.is_valid:
                    self.fault(n, f"its driver does not work: {d.expression}")

        for o, k, turned, pose in posed:      # last, so that what follows goes along
            if turned:
                o.rotation_euler[k] += math.radians(pose)
            else:
                o.location += o.matrix_basis.to_3x3().col[k] * pose

    def run(self, folder):
        """systems/*.py: component = "collision", def run(obj, value, node), for each node with that field in data.
        after/*.py: def run(objects, scene), once, for cameras, lights and animation clips."""
        bpy = self.bpy
        for path in sorted(glob.glob(os.path.join(glob.escape(self.root), folder, "*.py"))):
            name = os.path.basename(path)[:-3]
            before = {o.name for o in bpy.data.objects}
            bpy.context.view_layer.update()
            stands = {o.name: (o.matrix_world.copy(), self.points_of(o)) for n in self.scene.nodes.values() for o in (self.objects[n.id], *n.pieces)}
            try:
                mod = self.module(name, os.path.join(self.root, folder))
                if folder == "after":
                    mod.run(self.objects, self.scene)
                else:
                    if not hasattr(mod, "component"):
                        raise Stop('needs a line  component = "..."')
                    for n in self.scene.nodes.values():
                        if mod.component in n.data:
                            for new in mod.run(self.objects[n.id], n.data[mod.component], n) or []:
                                if not new.users_collection:
                                    self.collection(n.component).objects.link(new)
            except Exception as e:
                self.fault(None, f"{folder}/{name}.py: {type(e).__name__ + ': ' if not isinstance(e, Stop) else ''}{e}{self.line_of(e)}")
                continue
            bpy.context.view_layer.update()
            moved = [i for i, (m, s) in stands.items() if i in bpy.data.objects and (max(abs(a - b) for r, q in zip(m, bpy.data.objects[i].matrix_world) for a, b in zip(r, q)) > 1e-5 or s != self.points_of(bpy.data.objects[i]))]
            if moved:
                self.fault(None, f"{folder}/{name}.py moves, turns or bends {', '.join(moved[:6])}{f' and {len(moved) - 6} more' if len(moved) > 6 else ''} after building, so what belongs to it stays behind. Places belong in the scene: turn the node that carries everything")
            loose = [o.name for o in bpy.data.objects if o.name not in before and self.alive([o]) and not any(p.name in self.objects for p in self.above(o))]
            if loose:
                self.fault(None, f"{folder}/{name}.py brings in {', '.join(loose[:4])}, a body that hangs from no node, so no check knows it. Give it a node, {{\"id\": \"Driver\", \"tags\": [\"person\"]}}, and parent it to objects[\"Driver\"]")
            for o in bpy.data.objects:
                if o.name not in before:
                    o["made_by"] = f"{folder}/{name}"
                    if not o.users_collection:
                        self.collection("Extra").objects.link(o)

    # -------------------------------------------------------- does it hold?
    def points_of(self, o):
        """Fingerprint of a shape, to see whether somebody moved its points."""
        me = o.data
        if not isinstance(me, self.bpy.types.Mesh):
            return None
        import numpy as np
        v = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", v)
        return len(v), hash(v.tobytes())

    def look(self):
        """Openings really cut, what should touch does, and nothing floats, sinks away or sticks through a roof."""
        bpy = self.bpy
        import numpy as np
        from mathutils import Matrix, Vector
        from mathutils.bvhtree import BVHTree
        dg = bpy.context.evaluated_depsgraph_get()
        trees = {}

        def tree(n, cut=True, own=False):
            """own: in the axes of the node, because far from the origin the precision is too coarse"""
            if (n.id, cut, own) not in trees:
                vs, fs = [], []
                to = self.objects[n.id].matrix_world.inverted() if own else Matrix()
                for o in n.pieces:
                    if o.type == "ARMATURE":
                        continue
                    ev = o.evaluated_get(dg)
                    me = ev.to_mesh() if cut else o.data
                    if hasattr(me, "polygons"):
                        k = len(vs)
                        way = to @ o.matrix_world
                        vs += [way @ v.co for v in me.vertices]
                        fs += [[k + i for i in p.vertices] for p in me.polygons]
                    if cut:
                        ev.to_mesh_clear()
                trees[n.id, cut, own] = BVHTree.FromPolygons(vs, fs) if fs else None
            return trees[n.id, cut, own]

        def inside(t, p):
            """Count the walls in five directions; one ray can run along an edge."""
            votes = 0
            for way in ((.267, .534, .802), (-.71, .31, .63), (.41, -.83, .37), (-.23, -.57, -.79), (.87, .19, -.45)):
                way, hits, at = Vector(way).normalized(), 0, p
                while hits < 1000:
                    q, _, _, _ = t.ray_cast(at, way)
                    if q is None:
                        break
                    hits, at = hits + 1, q + way * 1e-5
                votes += hits % 2
            return votes > 2
        missed = {}
        raw = {}      # hosts whose own modifiers come before the openings: compare with those, not with the bare shape
        early = {i: [m for o in self.scene.nodes[i].pieces for m in o.modifiers if m.type == "BOOLEAN" and m.operand_type == "COLLECTION"] for i in self.cut
                 if any(o.modifiers and o.modifiers[0].type != "BOOLEAN" for o in self.scene.nodes[i].pieces)}
        if early:
            for ms in early.values():
                for m in ms:
                    m.show_viewport = False
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            raw = {i: tree(self.scene.nodes[i], True, True) for i in early}
            trees.clear()
            for ms in early.values():
                for m in ms:
                    m.show_viewport = True
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
        for host, cutters in list(self.cut.items()):
            h = self.scene.nodes[host]
            before, after, back = raw[host] if host in raw else tree(h, False, True), tree(h, True, True), self.objects[host].matrix_world.inverted()
            boxes = []
            for n, c in cutters:
                here = back @ c.matrix_world
                pts = [here @ v.co for v in c.data.vertices]
                away = here.to_3x3() @ Vector((0, 1, 0))
                faces = [list(f.vertices) for f in c.data.polygons]
                own, holes = BVHTree.FromPolygons(pts, faces), self.islands(faces)
                gone = 0
                for part in holes:      # two lights side by side are two holes, with a post between them that stays
                    vs = [c.data.vertices[k].co for k in sorted({k for f in part for k in faces[f]})]
                    lo_, hi_ = ([f(v[k] for v in vs) for k in range(3)] for f in (min, max))
                    at = lambda *t: here @ Vector([a + (b - a) * (.5 + u / 2) for a, b, u in zip(lo_, hi_, t)])
                    test = [at(0, 0, 0) + away * s * k for s in (0, 1, -1) for k in (0, .02, .1, .25)]
                    test += [at(*(s if k == i else 0 for i in range(3))) for k in range(3) for s in (.9, .8, -.8, -.9)]
                    test = [p for p in test if inside(own, p)]
                    if not test:      # a ring or a corner is hollow in the middle: just below its faces
                        deep = min(b - a for a, b in zip(lo_, hi_)) / 50
                        test = [p for p in (here @ (c.data.polygons[f].center - c.data.polygons[f].normal * deep) for f in part[:60]) if inside(own, p)]
                    was = [p for p in test if before and inside(before, p)]
                    if not was:
                        gone += 1
                    elif after is None or any(inside(after, p) for p in was):
                        missed.setdefault(host, {})[n.id] = n
                        break
                if gone:
                    self.fault(n, (f"{gone} of its {len(holes)} holes do" if len(holes) > 1 else "its opening does") + f" not go into {host}. Is it on the face (out: 0), and does the host reach there?")
                loc = np.array([list(p) for p in pts])
                boxes.append((n.id, loc.min(0), loc.max(0), pts, [list(f.vertices) for f in c.data.polygons]))
            boxes.sort(key=lambda b: b[1][0])
            for i, (a, lo, hi, p1, f1) in enumerate(boxes):
                for b, lo2, hi2, p2, f2 in boxes[i + 1:]:
                    if lo2[0] >= hi[0] - 1e-6:
                        break
                    if (np.minimum(hi, hi2) - np.maximum(lo, lo2) > 1e-6).all():
                        # a turned opening does not fill its box: shrink one a little and see whether they really meet
                        mid = sum(p1, Vector()) / len(p1)
                        t1, t2 = BVHTree.FromPolygons([mid + (v - mid) * .999 for v in p1], f1), BVHTree.FromPolygons(p2, f2)
                        if not t1.overlap(t2) and not inside(t2, p1[0].lerp(mid, .01)) and not inside(t1, p2[0].lerp(sum(p2, Vector()) / len(p2), .01)):
                            continue
                        self.scene.fault(a, f"{a}: its opening overlaps that of {b}")
        slow = [i for i in missed if any(m.type == "BOOLEAN" and m.operand_type == "COLLECTION" and m.solver == "MANIFOLD" for o in self.scene.nodes[i].pieces for m in o.modifiers)]
        if slow and not self.scene.errors:      # all at once, then look once more
            for i in slow:
                for o in self.scene.nodes[i].pieces:
                    for m in o.modifiers:
                        if m.type == "BOOLEAN" and m.operand_type == "COLLECTION":
                            m.solver = "EXACT"
                self.scene.notes.append((i, f"{i}: Blender's quick Boolean did not cut everything, mostly because the shape is not closed; the slow one is used"))
            return self.look()
        for host, ns in missed.items():
            for n in ns.values():
                self.fault(n, f"its opening was not cut from {host}. Is {host} a closed shape, and does the opening go clearly deeper than the wall, not just as deep?")
        below = {}
        for n in self.scene.nodes.values():
            for up in {n.parent, n.host} - {None}:
                below.setdefault(up, []).append(n)
        joined = {}

        def shape(n):
            """Tree and points of one node in the world."""
            t = tree(n) if n.pieces else None
            if t is None:
                return None
            pts = []
            for o in n.pieces:
                if o.type == "ARMATURE":
                    continue
                ev = o.evaluated_get(dg) if o.modifiers or not hasattr(o.data, "polygons") else None
                pts += [o.matrix_world @ v.co for v in (ev.to_mesh() if ev else o.data).vertices]
                if ev:
                    ev.to_mesh_clear()
            return t, pts[::max(1, len(pts) // 2000)]

        def whole(n):
            if n.pieces:
                return shape(n)
            if n.id not in joined:
                vs, fs, todo = [], [], list(below.get(n.id, []))
                while todo:
                    k = todo.pop()
                    todo += below.get(k.id, [])
                    for o in [o for o in k.pieces if o.type != "ARMATURE"]:
                        ev = o.evaluated_get(dg)
                        me, at = ev.to_mesh(), len(vs)
                        vs += [o.matrix_world @ v.co for v in me.vertices]
                        fs += [[at + i for i in p.vertices] for p in me.polygons]
                        ev.to_mesh_clear()
                joined[n.id] = (BVHTree.FromPolygons(vs, fs), vs) if fs else None
            return joined[n.id]
        round_of = lambda n: max(num(str(k)) or 0 for k in (n.size.get("detail"), getattr(n, "auto", 0), 0))
        for n in self.scene.nodes.values():
            for c in n.relations:
                if c["kind"] == "aligned" and not c.get("done"):
                    self.scene.aligned(n, self.scene.nodes[c["target"]], c)
                if c["kind"] in ("meets", "carried_by", "passes_through"):
                    a, b = n, self.scene.nodes[c["target"]]
                    ta, tb = whole(a), whole(b)      # of a group: all that hangs from it
                    if ta is None or tb is None:
                        self.scene.notes.append((n.id, f"{n.id}: {c['kind']} {b.id} cannot be measured, one of them has no shape"))
                    elif not ta[0].overlap(tb[0]):
                        gap = min(min(tb[0].find_nearest(p)[3] for p in ta[1]), min(ta[0].find_nearest(p)[3] for p in tb[1]))
                        round_ = max(num(str(k)) or 0 for k in (a.size.get("detail"), b.size.get("detail"), getattr(a, "auto", 0), getattr(b, "auto", 0), 0))      # facets lie inside the circle
                        if gap > c["tol"] + round_:
                            self.scene.rule(n, c["kind"], f"stands {gap:.3f} m away from {b.id}, allowed {c['tol']:g}")
        if not self.scene.errors:
            self.touching([n for n in self.scene.nodes.values() if n.pieces and not n.source], shape, inside, round_of)
        if self.groups:
            for n in self.scene.nodes.values():
                for o in n.pieces:
                    if any(m.type == "NODES" for m in o.modifiers):
                        for w in self.nodekit.warnings(o):
                            self.fault(n, w)

    def lost(self, rec):
        """A shape from a file or a script, asked for in the same way as last time, may not silently lose a piece."""
        import numpy as np
        self.loose = {}
        for n in self.scene.nodes.values():
            if not n.made and not any(isinstance(v, dict) and "file" in v for v in n.size.values()):
                continue
            boxes = []
            for o in n.pieces:
                if o.type == "MESH" and len(o.data.vertices):
                    v = np.empty(len(o.data.vertices) * 3)
                    o.data.vertices.foreach_get("co", v)
                    v = v.reshape(-1, 3)
                    whole = np.ptp(v, axis=0).max()
                    for f in self.islands([tuple(p.vertices) for p in o.data.polygons]):
                        w = v[sorted({i for k in f for i in o.data.polygons[k].vertices})]
                        if np.ptp(w, axis=0).max() > .05 * whole:
                            boxes.append([*w.min(0), *w.max(0)])
            self.loose[n.id] = {"as": self.scene.key(n, False), "boxes": clean(boxes)}
            old = rec.get("loose", {}).get(n.id)
            if not old or old["as"] != self.loose[n.id]["as"] or n.id in self.about.get("removed", ()):
                continue
            new = np.array(boxes).reshape(-1, 6)
            for b in np.array(old["boxes"]).reshape(-1, 6):
                size = np.maximum(b[3:] - b[:3], 1e-9)
                pad = .02 * size.max()      # a flat piece has no depth to share
                shared = (np.minimum(new[:, 3:], b[3:]) - np.maximum(new[:, :3], b[:3]) + pad) / (size + pad)
                if not (shared > .5).all(1).any():
                    self.fault(n, f"a loose piece of {' x '.join(f'{s:.2f}' for s in size)} m is gone since the last build, though the scene asks for the same. Meant to? --removed {n.id}")

    def touching(self, nodes, shape, inside, round_of):
        """What contact.py finds, one line per kind of part."""
        import numpy as np
        dg, seen = self.bpy.context.evaluated_depsgraph_get(), {}

        def closed(n):
            """Nearly every edge has two faces; else nobody can say what lies inside."""
            if n.id not in seen:
                edges = open_ = 0
                for o in n.pieces:
                    if o.type != "ARMATURE":
                        ev = o.evaluated_get(dg)
                        me = ev.to_mesh()
                        use = np.zeros(len(me.loops), np.int32)
                        me.loops.foreach_get("edge_index", use)
                        use = np.bincount(use, minlength=len(me.edges))
                        edges, open_ = edges + len(use), open_ + int((use != 2).sum())
                        ev.to_mesh_clear()
                seen[n.id] = open_ <= .01 * edges
            return seen[n.id]
        c = Contact(nodes, shape, inside, round_of, closed)
        c.all = self.scene.nodes
        found = {}
        for rule, who, text in c.run():
            n = self.scene.nodes[who]
            above = [self.scene.nodes[u] for u in c.up(who) if u in self.scene.nodes]
            by = next((u for u in above if any(isinstance(w, dict) and w.get("rule") == rule for w in u.waive)), None)
            if by is not None:
                self.scene.rule(by, rule, text, who)
            else:
                found.setdefault((rule, n.type or n.part, n.host or n.parent), []).append((n, text))
        self.about["open shells"] = len(c.unsure)
        if c.unsure:
            self.scene.notes.append((None, f"{len(c.unsure)} shapes are open shells, so nobody can say what is buried in them: {', '.join(sorted(c.unsure)[:6])}{' ...' if len(c.unsure) > 6 else ''}. Look there yourself"))
        for (rule, _, _), ns in found.items():
            n, text = ns[0]
            self.scene.rule(n, rule, text + (f". The same for {len(ns) - 1} more: {', '.join(k.id for k, _ in ns[1:6])}{' ...' if len(ns) > 6 else ''}" if len(ns) > 1 else ""))

    @staticmethod
    def islands(faces):
        """Faces that hang together, as lists of face numbers."""
        top = {}

        def root(v):
            while top.setdefault(v, v) != v:
                top[v] = top[top[v]]
                v = top[v]
            return v
        for f in faces:
            for v in f[1:]:
                top[root(v)] = root(f[0])
        out = {}
        for i, f in enumerate(faces):
            out.setdefault(root(f[0]), []).append(i)
        return list(out.values())


# ------------------------------------------------------------ the program
def show(scene, found, record):
    built = read_json(record)["nodes"] if record and os.path.exists(record) else {}
    import numpy as np
    for n in found:
        w = n.world if n.world is not None else np.array(built[n.id]["world"]) if n.id in built else None
        print(f"{n.id}" + (f"  ({n.name})" if n.name else "") + f"   {n.type or n.part or 'no shape'}   in {n.file}" + (f"   tags {' '.join(n.tags)}" if n.tags else ""))
        if w is None:
            print(f"     stands on anchor {n.anchor or 'of a node above it'}: known after building")
        else:
            print(("     as last built  " if n.world is None else "     world  ") + ", ".join(f"{v:.3f}" for v in w[:3, 3]) + " m   turned " + ", ".join(f"{v:.1f}" for v in degrees_of(w[:3, :3])) + " deg" + (f"   mirrored {''.join(a for a, m in zip('xyz', n.mirror) if m < 0)}" if min(n.mirror) < 0 else ""))
        print("     from " + (n.parent or "the world") + ": " + ", ".join(f"{v:.3f}" for v in n.at) + (f"   size {json.dumps(clean(n.size))}" if n.size else ""))


def waivers(scene):
    """(lines to print, {rule and reason: how often}); a text that differs only in its numbers is one reason."""
    same = {}
    for rule, why, by, who in dict.fromkeys(scene.waived):
        same.setdefault((rule, re.sub(r"\d+", "#", why)), []).append((why, by, who))
    lines = [f"{v[0][2]}{f' and {len(v) - 1} more' if len(v) > 1 else ''}: {rule} waived: {v[0][0]} ({v[0][1]})" for (rule, _), v in same.items()]
    return lines, {f"{rule}: {why}": len(v) for (rule, why), v in same.items()}


def checks(scene, folder, mark):
    kids = {}
    for n in scene.nodes.values():
        kids.setdefault(n.host or n.parent, []).append(n.id)

    def below(who):
        out, todo = [], [who]
        while todo:
            out.append(todo.pop())
            todo += kids.get(out[-1], [])
        return out

    def key(who):      # of a component: of all that hangs from it. A photo may show another setting (--set)
        ids = below(who)
        return scene.key(scene.nodes[who], pose=False) if len(ids) == 1 else hashlib.sha1("".join(i + scene.key(scene.nodes[i], pose=False) for i in sorted(ids)).encode()).hexdigest()[:12]
    path = os.path.join(folder, "checked.csv")
    rows = read_csv(path, ["id", "image", "date", "key"]) if os.path.exists(path) else []
    if mark:
        who, image, photo, measure = mark
        if who not in scene.nodes:
            sys.exit(f"--checked {who}: no such node")
        if not (scene.nodes[who].host or scene.nodes[who].parent) and any(kids.get(k) for k in kids.get(who, [])):
            sys.exit(f"--checked {who}: that is the whole subject at once. Compare its components one by one: {', '.join(kids[who][:8])}")
        if not os.path.exists(image) or not is_picture(image):
            sys.exit(f"--checked: {image} is no picture. Put photo and render side by side in one, look at it, then note it")
        if not photo:
            sys.exit("--checked needs the photo it was compared with:  --checked ID sheet.png --photo p3  (its id in sources.md)")
        real, why = picture_of(photo, scene.photos or {}, folder)
        if not real:
            sys.exit(f"--photo: {why}")
        if is_render(image):
            sys.exit(f"--checked: {image} is a render alone. Put the photo beside it in one picture (closeups.py does that), look at it, then note it")
        if read_bytes(real) == read_bytes(image):
            sys.exit(f"--checked: {image} is the photo alone. Put the render beside it in one picture, look at it, then note it")
        worst = ""
        if measure:      # the outline of the photo against a render through the same camera
            import subprocess
            r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "compare_silhouette.py"), *measure], capture_output=True, text=True)
            got = re.search(r"RESULT .*worst ([\d.]+) px", r.stdout)
            if r.returncode or not got:
                sys.exit(f"--measured: the outlines differ, so this is not noted:\n{(r.stdout + r.stderr).strip()[-600:]}")
            if not is_render(measure[1]):
                sys.exit(f"--measured: {measure[1]} is no render of this model. Make it with render_view.py --mask")
            worst = got[1]
        rows = [r for r in rows if r["id"] != who] + [{"id": who, "image": seen_from(image, folder), "date": datetime.date.today().isoformat(), "key": key(who), "photo": photo, "worst_px": worst}]
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, ["id", "image", "date", "key", "photo", "worst_px"], restval="")
            w.writeheader()
            w.writerows(rows)
    valid = {r["id"] for r in rows if r["id"] in scene.nodes and key(r["id"]) == r["key"] and r.get("photo")}
    good = {i for w in valid for i in below(w)}
    for r in rows:
        if r["id"] in scene.nodes and r["id"] not in valid:
            scene.notes.append((r["id"], f"{r['id']}: changed since it was compared with {r['image']} on {r['date']}. Compare again" if r.get("photo") else f"{r['id']}: compared with {r['image']}, but with which photo? Note it again with --photo"))
    return good, [n.id for n in scene.nodes.values() if n.part and not n.source and n.id not in good]


def plan(scene, out, record):
    """The scene against the last build. Nothing is made."""
    if not os.path.exists(record) or not os.path.exists(out):
        return print(f"PLAN nothing built yet: {len(scene.nodes)} nodes will be made")
    was = read_json(record)
    if was["sha1"] != digest(out):
        print(f"PLAN {os.path.basename(out)} was changed since the last build, outside the scene. Building will refuse until that change is in the scene, or with --fresh")
    code = {k: v for k, v in was["code"][:-1] if "_parts.py" not in os.path.basename(k)}
    now = {os.path.relpath(f, scene.root): digest(f) for f in glob.glob(os.path.join(glob.escape(scene.root), "parts", "**", "*"), recursive=True) if os.path.isfile(f) and "__pycache__" not in f}
    files = sorted(k for k in {*code, *now} if code.get(k) != now.get(k))
    lists = {"+ new": [i for i in scene.nodes if i not in was["nodes"]],
             "~ changed": [i for i, n in scene.nodes.items() if i in was["nodes"] and was["nodes"][i].get("key") != scene.key(n)],
             "- gone": [i for i in was["nodes"] if i not in scene.nodes]}
    for k, ids in lists.items():
        if ids:
            print(f"PLAN {k}: {len(ids)}: {', '.join(ids[:12])}{' ...' if len(ids) > 12 else ''}")
    if files:
        print(f"PLAN code changed, so all shapes are made again: {', '.join(files)}")
    if not files and not any(lists.values()):
        print("PLAN no changes in the scene (surfaces.py, systems/ and after/ are not compared)")


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("scene"); ap.add_argument("out", nargs="?")
    ap.add_argument("--book", default="measurements.csv"); ap.add_argument("--sources"); ap.add_argument("--materials")
    ap.add_argument("--only", action="append", default=[]); ap.add_argument("--set", action="append", default=[], dest="settings")
    ap.add_argument("--where", nargs="+", default=[]); ap.add_argument("--find", nargs="+"); ap.add_argument("--checked", nargs=2, metavar=("ID", "IMAGE")); ap.add_argument("--photo", help="with --checked: id in sources.md of the photo it was compared with")
    ap.add_argument("--measured", nargs=2, metavar=("PHOTO_MASK", "RENDER"), help="with --checked: also compare the outlines, with compare_silhouette.py")
    ap.add_argument("--removed", action="append", default=[], metavar="ID")
    for f in ("--check", "--plan", "--tree", "--fresh", "--gate"):
        ap.add_argument(f, action="store_true")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.scene):
        sys.exit(f"{a.scene} is no folder")
    if a.out and not os.path.basename(a.out).startswith(DRAFT):      # its real name comes from gate.py
        a.out = os.path.join(os.path.dirname(a.out), DRAFT + os.path.basename(a.out))
    beside = lambda given, name: given or (p if os.path.exists(p := os.path.join(os.path.dirname(os.path.abspath(a.book)), name)) else None)
    scene = Scene(a.scene, a.book, beside(a.sources, "sources.md") or "", a.settings)
    if a.only:
        scene.only(a.only)
    record = os.path.splitext(os.path.abspath(a.out))[0] + ".built.json" if a.out else None
    if a.where or a.find:
        found = [n for w in a.where for n in scene.find(w)] if a.where else scene.find(*a.find)
        if a.where:
            show(scene, found, record)
        else:
            print("\n".join(n.id for n in found))
        faults = len(dict.fromkeys(text for _, text in scene.errors))
        print(f"RESULT {len(found)} found" + (f"; the scene has {faults} errors, see --check" if faults else ""))
        return 0 if found else 1
    if a.tree:
        kids = {}
        for n in scene.nodes.values():
            kids.setdefault(n.parent, []).append(n)
        stack = [(n, 0) for n in reversed(kids.get(None, []))]
        while stack:
            n, d = stack.pop()
            print("  " * d + n.id + (f"  [{n.type or n.part}]" if n.type or n.part else "") + (f"  ({n.name})" if n.name else ""))
            stack += [(k, d + 1) for k in reversed(kids.get(n.id, []))]
    good, todo = checks(scene, os.path.dirname(os.path.abspath(a.book)), [*a.checked, a.photo, a.measured] if a.checked else None)
    done, t = None, scene.target
    if a.plan:
        if not a.out:
            sys.exit("--plan needs the .blend to compare with")
        if not scene.errors:
            plan(scene, a.out, record)
        a.check = True
    if a.gate:
        for who, text in scene.open:
            scene.fault(who, text)
    if a.out and not a.check and not scene.errors:
        import bpy
        if t.get("app") != "blender":
            scene.fault(None, f"target is {t or 'missing'}. This builder makes target: {{app: blender, version: \"{bpy.app.version_string.rpartition('.')[0]}\"}}. For another program see build-structure.md")
        else:
            if str(t.get("version")) != bpy.app.version_string.rpartition(".")[0]:
                scene.notes.append((None, f"target is Blender {t.get('version')}, this is {bpy.app.version_string}. Names of settings and nodes can differ"))
            try:
                base = os.path.dirname(os.path.abspath(a.out))
                seen = lambda p: seen_from(p, base)
                more = {os.path.join(scene.root, v["file"]) for n in scene.nodes.values() for v in n.size.values() if isinstance(v, dict) and "file" in v}
                more |= {p for p in (beside(a.sources, "sources.md"), beside(a.materials, "materials.csv")) if p}
                about = {"scene": seen(a.scene), "book": seen(a.book), "settings": a.settings, "inputs": inputs(base, seen(a.scene), seen(a.book), more), "removed": a.removed}
                done = Builder(scene, a.out, beside(a.materials, "materials.csv"), a.fresh, a.only, about).build()
            except Stop as e:
                scene.fault(None, str(e))
            except (RuntimeError, OSError) as e:
                scene.fault(None, f"Blender: {e}")
    for _, text in dict.fromkeys(scene.notes):
        print("NOTE", text)
    for text in waivers(scene)[0]:
        print("NOTE", text)
    if not a.gate:
        for _, text in dict.fromkeys(scene.open):
            print("OPEN", text)
    faults = list(dict.fromkeys(text for _, text in scene.errors))
    for text in faults[:60]:
        print("FAIL", text)
    if len(faults) > 60:
        print(f"FAIL ... and {len(faults) - 60} more")
    if scene.estimated:
        who = sorted({w for w, _, _ in scene.estimated})
        print(f"HAND {len(scene.estimated)} numbers in {len(who)} nodes rest on the evidence of their node alone, not on a checked row of the book. Show the user: {', '.join(who[:8])}{' ...' if len(who) > 8 else ''}")
    if scene.names.vars:
        print("     settings: " + ", ".join(f"{k} = {v.x}" for k, v in scene.names.vars.items()))
    if todo:
        print(f"     never compared with a photo, or changed since: {len(todo)} of {sum(bool(n.part) and not n.source for n in scene.nodes.values())} parts")
    if done:
        print(f"     {os.path.basename(a.out)} is a draft: gate.py {os.path.basename(a.out)} runs the checks for its size and gives it its name")
    print(f"RESULT {len(scene.nodes)} nodes, {len(faults)} errors, {len(dict.fromkeys(scene.open))} open" + (f"; {done}" if done else "; nothing written" if a.out and not a.check else ""))
    sys.stdout.flush()
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
