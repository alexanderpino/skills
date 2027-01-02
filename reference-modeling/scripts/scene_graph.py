"""Read, check and query a scene without Blender. build_scene.py is the program; references/build-structure.md is the format."""
import ast, copy, fnmatch, glob, hashlib, importlib.util, json, math, os, re, sys, types

import numpy as np

from common import LENGTH, blocked, figure_kind, read_bytes, read_csv, read_json, read_sources, remade, text
from contact import NEEDS as BELONGS, kinds
from same_sizes import differs, groups, sure, together
from scene_values import ANGLE, FREE, LONG, Names, Q, Wrong, evaluate, number, plain

TOP = {"format", "unit", "target", "vars", "types", "nodes"}
TYPE = {"build", "material", "size", "tags", "opening", "nodes", "motion", "data", "source"}
NODE = TYPE - {"nodes"} | {"id", "name", "type", "parent", "host", "at", "turn", "mirror", "evidence", "relations", "repeat", "nudge", "bone", "waive", "when"}
BUILD = {"part", "modifiers", "constraints", "also"}      # also: modifiers on top of those of the type
EVIDENCE = {"photo", "drawing", "scan", "source", "box_px", "hidden", "decided", "note"}
KINDS = {"carried_by", "meets", "passes_through", "serves", "aligned", "driven_by", "in_front_of"}
BENDS = {"SIMPLE_DEFORM", "LATTICE", "CURVE", "WARP", "WAVE", "CAST", "SHRINKWRAP", "HOOK"}      # move the shape, not what sits on it
LEANS = {"lean", "leaning", "tilt", "shear", "skew", "slant"}
REPEAT = {"count", "step", "turn", "except"}
NEEDS = {"BEVEL": "width", "SOLIDIFY": "thickness", "DISPLACE": "strength", "REMESH": "voxel_size", "WIREFRAME": "thickness"}      # Blender's default would be an invented size
AUTO = ("seed", "detail")
LETTERS = {"logo", "text", "letter", "letters", "script", "brand", "number", "serial", "inlay", "monogram", "crest", "tekst", "letters", "nummer", "merk"}      # drawn from a file, these are marks too
OWN = ("native", "grown")      # shapes that come with the skill: native_parts.py, grown_parts.py


def turning(deg):
    (a, b, c), (d, e, f) = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[b * c, d * e * c - a * f, a * e * c + d * f], [b * f, d * e * f + a * c, a * e * f - d * c], [-e, d * b, a * b]])


def degrees_of(m):
    y = -math.asin(max(-1, min(1, m[2, 0])))
    if abs(m[2, 0]) > 1 - 1e-9:
        return [math.degrees(math.atan2(-m[1, 2], m[1, 1])), math.degrees(y), 0.0]
    return [math.degrees(math.atan2(m[2, 1], m[2, 2])), math.degrees(y), math.degrees(math.atan2(m[1, 0], m[0, 0]))]


def clean(v):
    """For hashing and saving: no numpy, no float noise."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    return round(float(v), 9) + 0.0 if isinstance(v, (float, np.floating)) else v


def once(pairs):
    """A key that stands twice would silently win from the first."""
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"{k} stands twice in one block")
        d[k] = v
    return d


def yaml_loader(yaml):
    class Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
        pass

    def block(loader, node):
        loader.flatten_mapping(node)
        try:
            return once([(loader.construct_object(k, deep=True), loader.construct_object(v, deep=True)) for k, v in node.value])
        except ValueError as e:
            raise ValueError(f"line {node.start_mark.line + 1}: {e}")
    # yes, no, on and off are words here, not true and false
    Loader.yaml_implicit_resolvers = {k: [(t, r) for t, r in v if t != "tag:yaml.org,2002:bool" or k in "tTfF"] for k, v in Loader.yaml_implicit_resolvers.items()}
    Loader.add_constructor("tag:yaml.org,2002:map", block)
    return Loader


class Scene:
    def __init__(self, folder, book, sources="sources.md", settings=()):
        self.folder, self.root = folder, os.path.dirname(os.path.abspath(folder.rstrip("/\\")))
        self.errors, self.notes, self.open, self.estimated, self.waived, self.book_path = [], [], [], [], [], book
        self.seeds, self.digests, self.models = {}, {}, None
        self.target, self.types, self.names, raw = {}, {}, Names(), []
        self.names.read_book(book)
        for where, d in self.read_files():
            raw += self.take(where, d)
        for s in settings:      # --set detail=0.01, for a quick look
            k, _, v = s.partition("=")
            if k not in self.names.vars and k != "detail":
                sys.exit(f"--set {k}: the scene has no such setting. There are: {', '.join(self.names.vars) or 'none'}")
            try:
                try:
                    v = v == "true" if v in ("true", "false") else int(v) if v.lstrip("-").isdigit() else float(v)
                except ValueError:
                    pass
                self.names.change(k, v)
            except Wrong as e:
                sys.exit(f"--set {s}: {e}")
        for e in self.names.read_formulas(os.path.join(self.root, "formulas.py")):      # after --set: a formula may use a setting
            self.fault(None, e)
        self.photos, bad = read_sources(sources) if os.path.exists(sources) else (None, [])
        for e in bad:
            self.fault(None, e)
        self.globals = {str(n.get("id")) for _, _, n in raw}
        self.list, self.off = [], set()
        for where, scale, n in raw:
            self.expand(n, where, scale, "", None, {}, self.globals, 0)
        self.nodes = {}
        for n in self.list:
            if n.id in self.nodes:
                self.fault(n.id, f"{n.file} {n.id}: exists twice (also in {self.nodes[n.id].file})")
            self.nodes[n.id] = n
        self.off -= set(self.nodes)      # two variants with one id, of which one is on
        self.switch_off()
        if not self.order():
            return
        self.place()
        self.belongs()
        self.relations()
        self.same_sizes()
        self.look_at_code()
        for k in self.names.vars:
            if k not in self.names.used and k != "detail" and not self.errors:
                self.notes.append((None, f"setting {k} is used nowhere"))

    def switch_off(self):
        """when: false takes away the node with everything below it, on it or related to it."""
        gone = lambda i: i and any(i == o or i.startswith(o + ".") for o in self.off)
        while True:
            more = [n.id for n in self.nodes.values() if gone(n.parent) or gone(n.id)]
            if not more:
                break
            self.off |= set(more)
            for i in more:
                del self.nodes[i]
        for n in self.nodes.values() if self.off else []:
            n.relations = [c for c in n.relations if not gone(c["target"])]
            names = lambda m: [v["node"] for v in [*(m.get("inputs") or {}).values(), *[x[0] for x in (m.get("set") or {}).values()]] if isinstance(v, dict) and "node" in v]
            n.modifiers, n.constraints = ([m for m in k if not any(map(gone, names(m)))] for k in (n.modifiers, n.constraints))
            if n.motion and n.motion.get("follows") and gone(n.motion["follows"]["node"]):
                n.motion = {k: v for k, v in n.motion.items() if k != "follows"}

    # -------------------------------------------------------- reading
    def fault(self, who, text):
        self.errors.append((who, text))

    def read_files(self):
        files = sorted(f for f in glob.glob(os.path.join(glob.escape(self.folder), "*")) if f.lower().endswith((".json", ".yaml", ".yml")))
        if not files:
            sys.exit(f"no .yaml or .json files in {self.folder}")
        for f in files:
            where = os.path.basename(f)
            try:
                if f.lower().endswith(".json"):
                    d = read_json(f, object_pairs_hook=once)
                else:
                    try:
                        import yaml
                    except ImportError:
                        sys.exit("YAML needs the package pyyaml, which Blender's own Python lacks. Install it there, or write .json")
                    try:
                        d = yaml.load(read_bytes(f), yaml_loader(yaml))
                    except yaml.YAMLError as e:
                        raise ValueError(e)
            except ValueError as e:
                self.fault(where, f"{where}: {e}")
                continue
            yield where, d

    def take(self, where, d):
        if not isinstance(d, dict) or not isinstance(d.get("nodes", []), list) or not isinstance(d.get("types", {}), dict):
            self.fault(where, f"{where}: must hold nodes (a list) and may hold types (by name), vars, unit, target, format")
            return []
        if d.get("format") != 1:
            self.fault(where, f"{where}: write format: 1 at the top" + (". This looks like the older form with prefabs; see build-structure.md" if "prefabs" in d else ""))
            return []
        for k in set(d) - TOP:
            self.fault(where, f"{where}: unknown key {k}. Allowed: {', '.join(sorted(TOP))}")
        t = d.get("target")
        if t:
            if self.target and t != self.target:
                self.fault(where, f"{where}: target {t} differs from {self.target} in another file")
            self.target = t
        if d.get("unit", "m") != "m":
            self.fault(where, f"{where}: a scene is written in m, since nobody can tell whether a bare 64 is a length or a count. Other units stand in the book, or in {{value: 5, unit: mm, why: ...}}")
        for e in self.names.read_vars(d.get("vars") or {}, where):
            self.fault(where, e)
        for name, t in d.get("types", {}).items():
            if name in self.types:
                self.fault(where, f"{where}: type {name} exists twice")
            extra = set(t or {}) - TYPE if isinstance(t, dict) else {"(no fields)"}
            if extra:
                self.fault(where, f"{where}: type {name} has unknown keys {', '.join(sorted(extra))}")
            self.types[name] = t if isinstance(t, dict) else {}
        out = []
        for n in d.get("nodes", []):
            if isinstance(n, dict):
                out.append((where, 1, n))
            else:
                self.fault(where, f"{where}: a node is a set of fields, not {n!r}")
        return out

    # -------------------------------------------------------- writing out types and repeats
    def expand(self, n, where, scale, prefix, above, local, siblings, depth):
        name = prefix + str(n.get("id", ""))
        try:
            if not n.get("id"):
                raise Wrong("node without id")
            extra = set(n) - NODE
            if extra:
                raise Wrong(f"unknown keys {', '.join(sorted(map(str, extra)))}" + (". except goes inside repeat: {count, step, except: {3: ...}}" if "except" in extra else ""))
            if depth > 8:
                raise Wrong(f"type {n.get('type')} contains itself")
            if "when" in n:
                on = evaluate(n["when"], self.names, local, lambda x: None).x
                if not isinstance(on, bool):
                    raise Wrong(f"when is true or false, mostly a setting such as $show.screws, not {on!r}")
                if not on:
                    self.off.add(name)
                    return
            rep = n.get("repeat")
            if rep is None:
                return self.one(n, name, where, scale, prefix, above, local, siblings, depth)
            if not isinstance(rep, dict) or set(rep) - REPEAT or "count" not in rep:
                raise Wrong(f"repeat has count, step, turn and except, not {rep}")
            count = number(evaluate(rep["count"], self.names, local, self.refuse), "count")
            changes = {int(k): v for k, v in (rep.get("except") or {}).items()}
            if [k for k in changes if not 1 <= k <= count]:
                raise Wrong(f"repeat.except names {sorted(changes)}, but there are {count}")
            for k in range(1, count + 1):
                c = changes.get(k) or {}
                wrong = set(c) - (NODE - {"id", "repeat"} | {"skip"}) if isinstance(c, dict) else {str(c)}
                if wrong:
                    raise Wrong(f"repeat.except {k}: unknown keys {', '.join(sorted(map(str, wrong)))}")
                if c.get("skip") or "when" in c and not evaluate(c["when"], self.names, {**local, "i": Q(k)}, lambda x: None).x:
                    continue
                mixed = {a: {**n[a], **v} if isinstance(v, dict) and isinstance(n.get(a), dict) and a != "at" else v for a, v in c.items()}
                self.one({**n, **mixed}, f"{name}.{k:03d}", where, scale, prefix, above, {**local, "i": Q(k)}, siblings, depth,
                         {**rep, "step": (0, 0, 0)} if "at" in c else rep, k - 1)
        except (Wrong, KeyError, TypeError, AttributeError, ValueError) as e:
            self.fault(name or where, f"{where} {name or '?'}: {e if isinstance(e, Wrong) else f'wrong form ({type(e).__name__}: {e})'}")

    @staticmethod
    def refuse(v):
        raise Wrong(f"{v:g} is a loose number. Give it a row in the book and write $row, give the node evidence, or write {{value, unit, why}}")

    def one(self, n, me, where, scale, prefix, above, local, siblings, depth, rep=None, k=0):
        t, local = {}, {**local, "_id": Q(me)}
        if "type" in n:
            if n["type"] not in self.types:
                raise Wrong(f"type {n['type']} does not exist")
            t = self.types[n["type"]]
        ref = lambda name: prefix + str(name) if str(name).split(".")[0] in siblings and prefix else str(name)
        ev = self.evidence(n.get("evidence"), me)
        based = bool(set(ev) & {"photo", "drawing", "scan", "source"})

        def loose(field):
            def take(v):
                if field.rpartition(".")[2] in FREE:
                    return
                if not based:
                    self.refuse(v)
                box = ev.get("box_px")
                if box and box[2] - box[0] < 20 and box[3] - box[1] < 20:      # why: px; a pixel more or less is then 5% or more
                    raise Wrong(f"box_px is {box[2] - box[0]:g} x {box[3] - box[1]:g} px: too small to read a size from. Find a closer photo, or give the size a row in the book")
                self.estimated.append((me, field, v))
            return take

        def get(v, field, own=None, by=1):
            q = evaluate(v, self.names, {**local, **(own or {})}, loose(field))
            return Q(q.x * by, q.size, q.deg, q.known) if by != 1 and isinstance(v, (int, float)) and not isinstance(v, bool) else q

        if not all(isinstance(x.get("tags", []), list) for x in (n, t)):
            raise Wrong("tags is a list: [floor, stone]")
        own = {}
        dropped = {k for k, v in (n.get("size") or {}).items() if v is None}
        for key, v in (n.get("size") or {}).items():
            if v is None:
                continue
            own[key] = key in ANGLE and self.quarter(v, "turn") or get(v, f"size.{key}", None, scale)
        for key, v in (t.get("size") or {}).items():
            if key not in own and key not in dropped:
                own[key] = evaluate(v, self.names, {**local, **own}, (lambda x: None) if key in FREE else self.refuse)
        for key, q in own.items():
            if isinstance(q.x, (int, float)) and not isinstance(q.x, bool):
                if key in LONG and q.deg or key in ANGLE and q.size:
                    raise Wrong(f"size.{key} is {'a length' if key in LONG else 'an angle'}, but {q.x:g} is {'degrees' if q.deg else 'metres'}")
                if key in LONG and q.x < 0:
                    raise Wrong(f"size.{key} is {q.x:g}. The other side is made with mirror or at")
        r = types.SimpleNamespace(id=me, name=n.get("name", ""), type=n.get("type", ""), file=where, source=bool(n.get("source", t.get("source", False))),
                                  size={a: plain(b) for a, b in own.items()}, evidence=ev, tags=[*t.get("tags", []), *n.get("tags", [])], waive=n.get("waive") or [],
                                  raw=json.dumps(n, default=str), given=n, copy=rep is not None, host=ref(n["host"]) if n.get("host") else None, bone=n.get("bone"), needs=set(), on=None, made=[])
        r.parent = ref(n["parent"]) if n.get("parent") else r.host or above
        if n.get("parent") and r.host and r.parent != r.host:
            raise Wrong("has both parent and host. What has a host hangs from that host")
        # place and turn
        at, r.anchor, extra = n.get("at", (0, 0, 0)), None, 0
        if isinstance(at, dict):
            if "surface" in at:      # lies on the surface of another node, straight below x, y
                if set(at) - {"surface", "x", "y", "r", "out", "lean"} or not {"x", "y"} <= set(at) or not isinstance(at.get("lean", False), bool):
                    raise Wrong("at with surface takes x, y (seen along the z axis of that node), perhaps out, r (its own radius, so that no edge sinks in), and lean: true to stand square on the surface")
                who = ref(at["surface"])
                r.on = tuple(number(self.quarter(at[k], "place") or get(at[k], f"at.{k}", own, scale), "place") for k in ("x", "y", "r") if k in at or k != "r")
                r.on = (*r.on, 0)[:3] + (at.get("lean", False),)
                r.anchor, r.parent = who + ".surface", r.parent if n.get("parent") else who
                r.needs.add(who)
                at = (0, 0, at.get("out", 0))
            elif "anchor" in at:
                if "." not in str(at["anchor"]) or str(at["anchor"]).rpartition(".")[2].isdigit():
                    raise Wrong(f"anchor {at['anchor']}: write Node.anchor, as in {at['anchor']}.origin")
                if set(at) - {"anchor", "offset"}:
                    raise Wrong("at with an anchor takes only anchor and offset")
                r.anchor = ref(at["anchor"])
                r.parent = r.parent if n.get("parent") else r.anchor.rpartition(".")[0]
                r.needs.add(r.anchor.rpartition(".")[0])
                at = at.get("offset", (0, 0, 0))
            else:
                form = {"s", "z", "out"} if "s" in at else {"angle", "r", "z", "out"}
                if set(at) - form:
                    raise Wrong(f"at is [x, y, z], {{s, z, out}}, {{angle, r, z, out}}, {{anchor, offset}} or {{surface, x, y, r, out, lean}}, not {at}")
                p = {a: number(a == "angle" and self.quarter(v, "turn") or get(v, f"at.{a}", own, 1 if a == "angle" else scale), "turn" if a == "angle" else "place") for a, v in at.items()}
                if "s" in at:
                    at = (p["s"], -p.get("out", 0), p.get("z", 0))
                else:
                    if "angle" not in p or "r" not in p:
                        raise Wrong("a place on a round host needs angle and r")
                    a, d = math.radians(p["angle"]), p["r"] + p.get("out", 0)
                    at, extra = (d * math.cos(a), d * math.sin(a), p.get("z", 0)), p["angle"] + 90
                at = [Q(v) for v in at]
        three = lambda v, field, kind, by=1: [number(x if isinstance(x, Q) else self.quarter(x, kind) or get(x, field, own, by), None if isinstance(x, Q) else kind) for x in v]
        if not isinstance(at, (list, tuple)) or len(at) != 3 or not isinstance(n.get("turn", (0, 0, 0)), (list, tuple)) or len(n.get("turn", (0, 0, 0))) != 3:
            raise Wrong("at and turn have three values")
        r.at, r.turn = three(at, "at", "place", scale), three(n.get("turn", (0, 0, 0)), "turn", "turn")
        if rep:
            step, spin = three(rep.get("step", (0, 0, 0)), "step", "place", scale), three(rep.get("turn", (0, 0, 0)), "repeat.turn", "turn")
            r.at, r.turn = [a + k * s for a, s in zip(r.at, step)], [a + k * s for a, s in zip(r.turn, spin)]
        if n.get("nudge"):
            d = n["nudge"]
            if set(d) - {"at", "turn", "why"} or not str(d.get("why", "")).strip():
                raise Wrong("nudge has at, turn and a why")
            free = lambda v: plain(evaluate(v, self.names, {**local, **own}, lambda x: None))
            r.at = [a + b * scale for a, b in zip(r.at, map(free, d.get("at", (0, 0, 0))))]
            r.turn = [a + b for a, b in zip(r.turn, map(free, d.get("turn", (0, 0, 0))))]
        r.turn[2] += extra
        r.flip = np.array([-1.0 if a in str(n.get("mirror", "")) else 1.0 for a in "xyz"])
        if set(str(n.get("mirror", ""))) - set("xyz"):
            raise Wrong("mirror is x, y or z")
        # how it is made
        b = {**(t.get("build") or {}), **(n.get("build") or {})}
        if set(b) - BUILD:
            raise Wrong(f"build has part, modifiers and constraints, not {', '.join(sorted(set(b) - BUILD))}")
        b["modifiers"] = [*(b.get("modifiers") or []), *(b.get("also") or [])]
        r.part = b.get("part")
        env = {**local, **own}
        def wanted(m):
            on = evaluate(m["when"], self.names, env, lambda x: None).x if isinstance(m, dict) and "when" in m else True
            if not isinstance(on, bool):
                raise Wrong(f"when is true or false, not {on!r}")
            return on
        r.modifiers = [self.settings({k: v for k, v in m.items() if k != "when"} if isinstance(m, dict) else m, env, ref, r, "modifier") for m in b.get("modifiers") or [] if wanted(m)]
        r.constraints = [self.settings(m, env, ref, r, "constraint") for m in b.get("constraints") or []]
        mats = [m for m in (t.get("material"), n.get("material")) if m is not None]
        r.material = {**mats[0], **mats[1]} if len(mats) == 2 and all(isinstance(m, dict) for m in mats) else mats[-1] if mats else None
        if isinstance(r.material, dict):      # null takes one of the type away
            r.material = {a: m for a, m in r.material.items() if m is not None}
        fine = lambda m: isinstance(m, str) or isinstance(m, list) and all(isinstance(x, str) for x in m)
        if not (r.material is None or fine(r.material) or isinstance(r.material, dict) and all(map(fine, r.material.values()))):
            raise Wrong(f"material is a name, a list of names, or names per part, not {r.material}")
        name_of = lambda m: str(plain(evaluate(m, self.names, env))) if m.startswith("$") else m
        swap = lambda m: name_of(m) if isinstance(m, str) else [name_of(x) for x in m] if isinstance(m, list) else {a: swap(x) for a, x in m.items()}
        r.material = swap(r.material) if r.material is not None else None
        r.opening, r.inside = n.get("opening", t.get("opening")), None
        if isinstance(r.material, dict) and "opening" in r.material:      # what the sides of the hole look like
            r.inside = r.material.pop("opening")
        if r.opening not in (None, True, False) and not (isinstance(r.opening, dict) and set(r.opening) == {"part"}):
            raise Wrong("opening is true (the part returns it) or {part: module.function}")
        if r.opening and not r.host:
            raise Wrong("has an opening but no host to cut it from. Write host instead of parent, or opening: false")
        for key, v in r.size.items():
            self.refs_in(v, ref, r)
        # what it does and what it goes with
        r.motion, r.data = (self.deep(n.get(k_, t.get(k_)) or {}, env, ref, r, k_) for k_ in ("motion", "data"))
        if r.motion:
            if set(r.motion) - {"joint", "axis", "range", "follows", "pose"} or r.motion.get("joint") not in ("hinge", "slide", "spin") or r.motion.get("axis") not in ("x", "y", "z"):
                raise Wrong("motion has joint (hinge, slide, spin), axis (x, y, z), range [from, to] and perhaps pose, or follows {node, ratio}")
            f, turns = r.motion.get("follows"), r.motion["joint"] != "slide"
            if f is not None and (not isinstance(f, dict) or set(f) != {"node", "ratio"}):
                raise Wrong(f"motion.follows is {{node, ratio}}, not {f}")
            if "pose" in r.motion:      # where it stands now, within its range
                v = (n.get("motion") if "pose" in (n.get("motion") or {}) else t.get("motion"))["pose"]
                r.motion["pose"] = number(turns and self.quarter(v, "turn") or evaluate(v, self.names, env, self.refuse), "turn" if turns else "place")
                if f:
                    raise Wrong("motion: what follows another part gets its pose from that part")
            if "range" in r.motion:
                given = (n.get("motion") or t.get("motion"))["range"]
                if not isinstance(given, list) or len(given) != 2:
                    raise Wrong("motion.range is [from, to]")
                r.motion["range"] = [number(turns and self.quarter(v, "turn") or evaluate(v, self.names, env, self.refuse), "turn" if turns else "place") for v in given]
                if not min(r.motion["range"]) - 1e-9 <= r.motion.get("pose", min(r.motion["range"])) <= max(r.motion["range"]) + 1e-9:
                    raise Wrong(f"motion.pose {r.motion['pose']:g} lies outside range {r.motion['range']}")
        r.relations = []
        for c in n.get("relations") or []:
            if not isinstance(c, dict) or c.get("kind") not in KINDS or "target" not in c or set(c) - {"kind", "target", "axis", "tol", "in"}:
                raise Wrong(f"a relation has kind ({', '.join(sorted(KINDS))}), target, and perhaps axis, tol and in (how deep), not {c}")
            if c.get("axis", "z") not in ("x", "y", "z") or isinstance(c.get("tol"), str) and not c["tol"].startswith("$"):
                raise Wrong(f"relation {c['kind']}: axis is x, y or z, and tol a length with a source")
            tol = plain(evaluate(c["tol"], self.names, env, self.refuse)) if "tol" in c else .005
            r.relations.append({"kind": c["kind"], "target": ref(c["target"]), "axis": c.get("axis", "z"), "tol": tol,
                                **({"in": plain(evaluate(c["in"], self.names, env, self.refuse))} if "in" in c else {})})
        self.list.append(r)
        inner = t.get("nodes") or []
        for c in inner:
            self.expand(c, where, 1, me + ".", me, own, {str(x.get("id")) for x in inner}, depth + 1)

    @staticmethod
    def quarter(v, kind):
        """0 and quarter turns need no source."""
        if isinstance(v, (int, float)) and not isinstance(v, bool) and (v == 0 or kind == "turn" and v % 90 == 0):
            return Q(v, None)

    def refs_in(self, v, ref, r):
        if isinstance(v, dict) and "path" in v:
            for p in v["path"]:
                if not isinstance(p, str) or "." not in p or p.rpartition(".")[2].isdigit():
                    raise Wrong(f"path: {p} is no anchor. Write Node.anchor, as in {str(p) + '.origin'}")
            v["path"] = [ref(p) for p in v["path"]]
            r.needs |= {p.rpartition(".")[0] for p in v["path"]}
        elif isinstance(v, dict) and "node" in v:
            v["node"] = ref(v["node"])
        elif isinstance(v, dict) and "file" in v:
            if not os.path.exists(os.path.join(self.root, v["file"])):
                raise Wrong(f"file {v['file']} does not exist in {self.root}")
            # a shape needs a source as much as a size does
            of = v.pop("source", None) or next((r.evidence[k] for k in ("drawing", "scan", "photo", "source") if k in r.evidence), None)
            if not of:
                raise Wrong(f"file {v['file']}: where does this shape come from? Give the node evidence, or write {{file: {v['file']}, source: p1}}. A shape you made up is no source")
            self.evidence({"source": of}, r.id)
            proves = self.photos[of]["proves"]
            if proves is not None and "shape" not in proves:
                raise Wrong(f"file {v['file']}: {of} proves {', '.join(sorted(proves))} in sources.md, not shape")
            by = v.pop("made_by", None)
            if by is not None:
                if by != "hand" and not os.path.isfile(os.path.join(self.root, str(by))):
                    raise Wrong(f"file {v['file']}: made_by {by} is no script of the project, nor  hand")
                r.made.append((v["file"], str(by)))
            elif not self.comes_from(os.path.join(self.root, v["file"]), self.photos[of]["files"]):
                raise Wrong(f"file {v['file']} is not {of} itself, nor traced from it (trace_outline.py writes that down). A source for the place is no source for the shape. Say who made it:  made_by: tools/roof.py, or  made_by: hand")
        elif isinstance(v, list):
            for x in v:
                self.refs_in(x, ref, r)

    def comes_from(self, path, original):
        """Is this file the source, or traced from its picture?"""
        names = {os.path.splitext(os.path.basename(o.strip().replace("\\", "/")))[0].lower() for o in original for o in re.split(r"[;,]", o)} - {""}
        if path.lower().endswith(".json"):
            try:
                d = json.loads(text(path))
            except ValueError:
                return False
            made = os.path.splitext(str(d.get("traced_from", "")).lower())[0] if isinstance(d, dict) else ""
            if any(made == n or re.match(re.escape(n) + r"[-_. ]", made) for n in names):      # also from a crop: front_tower.png
                return True
        folders = {self.root, os.path.dirname(os.path.abspath(self.book_path))}
        return any(os.path.isfile(p) and self.digest(p) == self.digest(path) for p in (os.path.join(f, o.strip()) for f in folders for o in original))

    def settings(self, m, env, ref, r, what):
        """A modifier or constraint with the names Blender uses. Each value becomes (value, loose or not, angle or not)."""
        if not isinstance(m, dict) or "type" not in m:
            raise Wrong(f"a {what} has a type and the names of Blender's own settings, not {m}")

        def one(v, strict=False):
            seen = []
            q = evaluate(v, self.names, env, seen.append)
            if strict and any(x != 1 for x in seen):
                self.refuse(next(x for x in seen if x != 1))
            x = plain(q)
            self.refs_in(x, ref, r)
            if q.x == [] or isinstance(q.x, list):
                return [math.radians(k.x) if k.deg else plain(k) for k in q.x], bool(seen), None
            return (math.radians(x) if q.deg else x), bool(seen), "deg" if q.deg else "length" if q.size else None
        if m["type"] == "NODES":
            if set(m) - {"type", "group", "inputs"} or "group" not in m:
                raise Wrong(f"a NODES modifier has group and inputs, not {', '.join(sorted(set(m) - {'type', 'group', 'inputs'})) or 'group left out'}")
            return {"type": "NODES", "group": m["group"], "inputs": {k: one(v, "seed" not in k.lower())[0] for k, v in (m.get("inputs") or {}).items()}}
        need = NEEDS.get(m["type"])
        if what == "modifier" and need and need not in m:
            raise Wrong(f"{m['type']} needs {need}, otherwise Blender's own default becomes a size")
        return {"type": m["type"], **({"from": m["from"]} if "from" in m else {}), "set": {k: one(v) for k, v in m.items() if k not in ("type", "from")}}

    def deep(self, v, env, ref, r, field):
        """data and motion: $names are filled in at any depth; numbers need a source like everywhere."""
        if isinstance(v, dict) and not set(v) & {"rule", "value", "file", "random"}:
            return {k: (ref(x) if k == "node" else self.deep(x, env, ref, r, f"{field}.{k}")) for k, x in v.items()}
        if isinstance(v, list):
            return [self.deep(x, env, ref, r, field) for x in v]
        if isinstance(v, (bool, type(None))) or isinstance(v, int) and v in (0, 1, -1) or field in ("motion.range", "motion.pose") and isinstance(v, (int, float)):
            return v      # checked with its kind afterwards
        return plain(evaluate(v, self.names, env, self.refuse))

    def evidence(self, e, me):
        if e is None:
            return {}
        if not isinstance(e, dict) or set(e) - EVIDENCE:
            raise Wrong(f"evidence has {', '.join(sorted(EVIDENCE))}, not {e}")
        for k in ("photo", "drawing", "scan", "source"):
            if k in e:
                if self.photos is None:
                    raise Wrong("evidence names a source, but there is no sources.md beside the book (or give --sources)")
                if e[k] not in self.photos:
                    raise Wrong(f"evidence.{k}: {e[k]} is not in sources.md")
                kind = (self.photos[e[k]]["kind"] or ("",))[0]
                if k != "source" and kind and kind != k:
                    raise Wrong(f"evidence.{k}: {e[k]} is a {kind} in sources.md")
                for i, why in remade(self.photos, [e[k]]):
                    raise Wrong(f"evidence: {i} {why}")
                if blocked(self.photos, [e[k]], me.replace(".", "/")):
                    raise Wrong(f"evidence: {e[k]} does not show this part in its normal state (hidden in sources.md)")
        if "box_px" in e and (not isinstance(e["box_px"], list) or len(e["box_px"]) != 4):
            raise Wrong("box_px is [left, top, right, bottom] in pixels")
        for side, by in (e.get("hidden") or {}).items():
            how = (e.get("decided") or {}).get(side)
            if not how:
                self.open.append((me, f"{me}: {side} was hidden behind {by}, so it is not measured. Find another photo, or ask the user; then write evidence.decided.{side}"))
        return e

    # -------------------------------------------------------- order and places
    def order(self):
        state, out = {}, []
        for start in self.nodes.values():
            stack = [(start, None)]
            while stack:
                n, todo = stack.pop()
                if todo is None:
                    if state.get(n.id):
                        continue
                    state[n.id] = 1
                    todo = [d for d in {n.parent, *n.needs} if d]
                    for d in [d for d in todo if d not in self.nodes and not self.broken(d)]:
                        many = any(k.startswith(d + ".") for k in self.nodes)
                        self.fault(n.id, f"{n.file} {n.id}: {'parent' if d == n.parent else 'node'} {d} " + ("is repeated: name one of them, as in " + d + ".001" if many else "is switched off by when" if d in self.off else "does not exist"))
                    todo = sorted(d for d in todo if d in self.nodes)
                if todo:
                    d = self.nodes[todo[0]]
                    stack.append((n, todo[1:]))
                    if state.get(d.id) == 1:
                        self.fault(n.id, f"{n.id}: depends on itself through {d.id}")
                        return False
                    stack.append((d, None))
                elif state[n.id] != 2:
                    state[n.id] = 2
                    out.append(n)
        self.nodes = {n.id: n for n in out}
        return True

    def broken(self, name):
        """A node with a fault of its own is not made; what names it needs no second message."""
        return any(who and (name == who or name.startswith(who + ".")) for who, _ in self.errors)

    def place(self):
        """Matrices, with mirrors carried down to everything below. None below an anchor: known after building."""
        above = {n.parent for n in self.nodes.values()}
        for n in self.nodes.values():
            if n.parent in self.nodes and self.nodes[n.parent].source and not n.source:
                self.fault(n.id, f"{n.id}: hangs from {n.parent}, a source, of which only the shape itself is placed. Make them one part")
        for n in self.nodes.values():
            p = self.nodes.get(n.parent)
            down = p.mirror if p else np.ones(3)
            n.component = p.component if p and p.parent or p and n.id not in above else n.id      # a collection in Blender
            n.path = (p.path if p else "") + "/" + n.id
            n.local = np.eye(4)
            n.local[:3, :3], n.local[:3, 3] = down[:, None] * turning(n.turn) * down, down * n.at
            n.mirror = down * n.flip
            n.world = None if n.anchor or p is not None and p.world is None else (p.world if p else np.eye(4)) @ n.local
            for o in [n.host] if n.host else []:
                if o in self.nodes and not self.nodes[o].part:
                    self.fault(n.id, f"{n.id}: host {o} has no shape of its own to stand on")

    def same_sizes(self):
        """Parts alike whose sizes or places differ by less than can be read get one value. Only for what was read from an image."""
        read = {}

        def error(n, key, value):
            """What one pixel is worth here, from the box this part has on its photo; without a box 1%."""
            box, k = n.evidence.get("box_px"), 0 if key in ("width", "diameter", "s") else 1
            real = n.size.get(("width", "height")[k], n.size.get("diameter") if not k else None)
            if box and isinstance(real, (int, float)) and box[k + 2] > box[k]:
                return abs(real) / (box[k + 2] - box[k])
            return abs(value) / 100 if key not in ("s", "z") and {"photo", "scan"} & set(n.evidence) else None

        def take(n, group, key, raw, value):
            if isinstance(raw, str) and raw.lstrip("-").startswith("$"):
                err, fixed = self.names.sure.get(raw.lstrip("-")[1:], (None, False))
            else:
                err, fixed = error(n, key, value) if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw else None, False
            if err and err > 0:
                read.setdefault((group, key), []).append((n.id, value, err, fixed))
        for n in self.nodes.values():
            own = re.sub(r"[.\d]+$", "", n.id.rpartition(".")[2] if not n.id.rpartition(".")[2].isdigit() else n.id.rpartition(".")[0])      # a washer and a post are both cylinders, not one kind of part
            kind = n.type or (n.part and (f"{own} ({n.part})" if n.part.partition(".")[0] in OWN else n.part)) or ("opening" if n.opening else None)
            if not kind:
                continue
            if any(isinstance(w, dict) and w.get("rule") == "same_size" for w in n.waive):
                self.rule(n, "same_size", "")      # checks reason and source, and tells
                continue
            for key, raw in (n.given.get("size") or {}).items():
                if isinstance(n.size.get(key), (int, float)):
                    take(n, kind, key, raw, n.size[key])
            at = n.given.get("at")
            if n.host and not n.anchor and at is not None:
                side = f"{'openings' if n.opening else kind} in {n.host}"
                raw = {"s": at.get("s"), "z": at.get("z")} if isinstance(at, dict) else {"s": at[0], "z": at[2]}
                for key, v in (("s", n.at[0]), ("z", n.at[2])):
                    if raw[key] is not None and not (n.copy and key == "s"):
                        take(n, side, key, raw[key], v)
        for (kind, key), rs in read.items():
            what = {"s": "places along", "z": "heights of"}.get(key, f"{key} of") + f" {kind}"
            found = groups(rs)
            for g in found:
                if differs(g) and not all(r[3] for r in g):
                    names = [r[0] for r in g]
                    if not sure(g):
                        self.notes.append((names[0], f"{what}: {g[0][1]:.3f} ({names[0]}) and {g[-1][1]:.3f} ({names[-1]}) may be one size, {together(g):g}, for all that can be read ({max(r[2] for r in g):.3f} m a pixel). Look at a sharper photo, or ask"))
                        continue
                    self.rule(self.nodes[names[0]], "same_size", f"{what}: {len(g)} readings from {g[0][1]:.3f} to {g[-1][1]:.3f} m ({', '.join(names[:6])}{' ...' if len(names) > 6 else ''}) "
                              f"are one size for all that can be read there ({max(r[2] for r in g):.3f} m a pixel). Give them one row in the book: {together(g):g}. Really different? Waive it with the photo that shows it")
            if key == "s":      # evenly spaced?
                rows = {}
                for r in rs:
                    n = self.nodes[r[0]]
                    rows.setdefault((n.type, round(n.at[2], 2)), []).append(r)
                for row in rows.values():
                    row.sort(key=lambda r: r[1])
                    gaps = [q[1] - p[1] for p, q in zip(row, row[1:])]
                    if len(gaps) > 1 and 1e-6 < max(gaps) - min(gaps) <= 2 * max(r[2] for r in row):
                        self.notes.append((row[0][0], f"{what}: {', '.join(r[0] for r in row[:6])} stand {min(gaps):.3f} to {max(gaps):.3f} m apart, evenly as far as can be read. Use repeat with one step of {(row[-1][1] - row[0][1]) / len(gaps):.3f}"))

    def belongs(self):
        """What sits on a wall is placed on that wall, a roof says what carries it, and what bends takes along what sits on it."""
        on, told = {}, set()
        for n in self.nodes.values():
            if n.host or n.on:
                on.setdefault(n.host or n.parent, []).append(n.id)
        for n in self.nodes.values():
            at, wall = n.given.get("at"), self.nodes.get(n.host or n.parent)
            if n.id.rpartition(".")[2].isdigit() and int(n.id.rpartition(".")[2]) > 1 and n.copy and not n.waive and n.id.rpartition(".")[0] in told:
                continue      # one message for the whole row
            before = len(self.errors)
            if wall is not None and "roof" not in kinds(n) and wall.part and (wall.part in ("native.wall", "native.gable") or "wall" in kinds(wall)) and isinstance(at, list) and any(v != 0 for v in at) and (n.part or n.opening) and "wall" not in kinds(n):
                self.rule(n, "on_its_wall", f"stands on {wall.id} with loose x, y and z. Write host: {wall.id} and at: {{s, z, out}}, or {{angle, r, z, out}} on a round one")
            for kind in kinds(n):
                if kind in BELONGS and (n.part or any(k.parent == n.id for k in self.nodes.values())):
                    has, u = set(), n
                    while u is not None:      # planes of a roof: said once, on the roof
                        if u is n or kind in kinds(u):
                            has |= {c["kind"] for c in u.relations} | ({"host"} if u.host else set()) | ({"surface"} if u.on else set())
                        u = self.nodes.get(u.parent)
                    if not has & set(BELONGS[kind]):
                        ways = [w if w in ("host", "surface") else f"relation {w}" for w in BELONGS[kind]]
                        self.rule(n, "belongs", f"is {'an' if kind[0] in 'aeiou' else 'a'} {kind} and does not say what it sits on. Needs {' or '.join(ways)}")
            if str(n.part).startswith("grown.") and not n.copy:
                past = [k for k in ("fate", "light", "wind", "slope", "lean", "fork", "broken", "dead", "topped", "scars", "stubs") if n.size.get(k)]
                if n.part == "grown.tree" and not past and "fate" not in n.size:
                    self.rule(n, "natural", "is a perfect tree, and those stand only at the nursery. Give it a past: fate (a wood), light, wind, slope, broken ...; no photo of this very tree is needed. Is it one particular tree that really stands so straight? Then fate: {value: 0, unit: ratio, why: <its photo>}")
                damp = n.size.get("moss")
                if damp and (not isinstance(damp, (list, tuple)) or damp[-1]) and not re.search(r"moss.{0,500}?\b[ps]\d+\b", n.raw + json.dumps(self.types.get(n.type) or {}, default=str), re.S):
                    self.rule(n, "moss", "has moss, and nothing says that it grows on trees there, or on which side. A photo of trees at that place (p3), or a source on its climate and wind (s4), in the why of moss")
                if n.size.get("vary") == 0:
                    self.rule(n, "natural", "has vary 0: no two leaves or stones are alike")
                if n.size.get("seed") is not None:
                    twin = self.seeds.setdefault((n.part, str(n.size["seed"]), n.type), n.id) if n.part != "grown.tree" or n.size.get("leaves") else n.id
                    if twin != n.id:
                        self.rule(n, "natural", f"has the seed of {twin}, so it is its copy. Leave seed out: every node then gets its own")
            loose_ = {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+", n.id.rpartition("/")[2])} & LETTERS and any(isinstance(v, dict) and "file" in v for v in n.size.values())
            outline = n.size.get("outline") if n.part == "native.extrude" else None
            if isinstance(outline, dict) and str(outline.get("file", "")).endswith(".json") and os.path.exists(os.path.join(self.root, outline["file"])):
                try:
                    d = json.loads(text(os.path.join(self.root, outline["file"])))
                    if d.get("traced_from") and len(d.get("points", [])) > 30 and not {"symmetric", "lopsided", "mark", "shapes"} & set(d):
                        self.rule(n, "symmetry", "is built from a raw trace. fit_curve.py makes flowing lines of it, and asks whether it is symmetrical")
                except (ValueError, AttributeError):
                    pass
            letters = str(n.part).startswith("native.text")
            if ("mark" in kinds(n) or loose_ or letters) and n.part and not n.source:
                files = [os.path.join(self.root, v["file"]) for v in n.size.values() if isinstance(v, dict) and "file" in v]
                good = letters and isinstance(n.size.get("font"), dict) and "file" in n.size["font"]      # a typeface with its source; any font at hand is not the maker's
                for f in files:
                    try:
                        good |= bool(json.loads(text(f)).get("mark", {}).get("ok")) if f.lower().endswith(".json") else f.lower().endswith((".png", ".jpg", ".jpeg", ".tif", ".exr"))
                    except (ValueError, AttributeError, OSError):
                        pass
                if not good:
                    self.rule(n, "mark", "is a logo or lettering, and its shape comes from no drawing, font or trace_mark.py. A typeface is given with its source, font: {file: fonts/x.ttf, source: s5}; any font at hand is not the maker's. Small letters traced like an outline wobble, and give the model away")
            for m in n.modifiers:
                if m["type"] in BENDS and on.get(n.id):
                    self.rule(n, "bends", f"{m['type']} bends it, but {', '.join(on[n.id][:4])} on it would stay where they are. Lean the node that carries them all with turn, or build the bend in its parts")
            if len(self.errors) > before:
                told.add(n.id.rpartition(".")[0])

    def relations(self):
        for n in self.nodes.values():
            for c in n.relations:
                t = self.nodes.get(c["target"])
                if t is None:
                    self.broken(c["target"]) or self.fault(n.id, f"{n.file} {n.id}: relation {c['kind']} names {c['target']}, which does not exist")
                elif c["kind"] == "aligned" and n.world is not None and t.world is not None:
                    self.aligned(n, t, c)      # what stands on an anchor: after building
            for m in n.modifiers + n.constraints:
                for v in [x for x in (m.get("inputs") or {}).values()] + [x[0] for x in (m.get("set") or {}).values()]:
                    if isinstance(v, dict) and "node" in v and v["node"] not in self.nodes and not self.broken(v["node"]):
                        self.fault(n.id, f"{n.file} {n.id}: {m['type']} names {v['node']}, which does not exist")
            f = n.motion.get("follows") if n.motion else None
            if f and not self.broken(str(f.get("node"))) and (f.get("node") not in self.nodes or not isinstance(f.get("ratio"), (int, float))):
                self.fault(n.id, f"{n.file} {n.id}: motion.follows needs an existing node and a ratio")
        path = os.path.join(self.root, "rules.py")
        if os.path.exists(path):
            view = View(self)
            space = {"__name__": "rules", "__file__": path}
            try:
                exec(compile(read_bytes(path), path, "exec"), space)
                for name, f in list(space.items()):
                    if isinstance(f, types.FunctionType) and not name.startswith("_") and f.__code__.co_argcount == 1:
                        for who, text in f(view) or []:
                            self.rule(self.nodes[who], name, text)
            except Exception as e:
                self.fault(None, f"rules.py: {type(e).__name__}: {e}")

    def aligned(self, n, t, c):
        k = "xyz".index(c["axis"])
        d, c["done"] = n.world[k, 3] - t.world[k, 3], True
        if abs(d) > c["tol"]:
            self.rule(n, "aligned", f"stands {abs(d):.3f} m {'above' if d > 0 and k == 2 else 'below' if k == 2 else 'beside'} {t.id}, but should be aligned with it")

    def rule(self, n, name, text, about=None):
        """A broken rule is an error, unless the node waives it with a reason and a source."""
        for w in n.waive:
            if isinstance(w, dict) and w.get("rule") == name:
                if not str(w.get("reason", "")).strip() or not (str(w.get("source", "")).startswith("user:") or self.photos and w.get("source") in self.photos):
                    self.fault(n.id, f"{n.id}: waive {name} needs a reason, and a source from sources.md or  user: <their words>")
                else:
                    self.waived.append((name, str(w["reason"]).strip(), str(w["source"]), about or n.id))
                return
        self.fault(n.id, f"{n.id}: {text}  (rule {name})")

    # -------------------------------------------------------- the code of the parts
    def look_at_code(self):
        """The function must exist and take these sizes; sizes may not hide in the code. Read as text, so no Blender is needed."""
        known = {}
        for n in self.nodes.values():
            for what in [n.part] + ([n.opening["part"]] if isinstance(n.opening, dict) else []):
                if not what:
                    continue
                module, _, func = str(what).partition(".")
                if module not in known:
                    known[module] = self.functions(module)
                if known[module] is None or func not in known[module]:
                    self.fault(n.id, f"{n.id}: " + (f"parts/{module}.py" if module not in OWN else module) + f" has no function {func or '(write module.function)'}")
                    continue
                a = known[module][func]
                names = [x.arg for x in a.args + a.kwonlyargs]
                must = [x.arg for x in a.args[:len(a.args) - len(a.defaults)]] + [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None]
                if "detail" in names and "detail" not in n.size and "detail" in self.names.vars:
                    n.auto = self.names.vars["detail"].x
                bad = [f"has no size called {x}" for x in n.size if what == n.part and x not in names and not a.kwarg and not isinstance(n.opening, dict)]
                bad += [f"needs {x} in size" for x in must if x not in n.size and x not in AUTO]
                for b in bad:
                    self.fault(n.id, f"{n.id}: {what} {b}. It takes: {', '.join(names)}")
        takes = lambda what: next(([x.arg for x in a.args + a.kwonlyargs] + (["*"] if a.kwarg else []) for a in [(known.get(str(what).partition(".")[0]) or {}).get(str(what).partition(".")[2])] if a), [])
        for n in self.nodes.values():
            fits = {*takes(n.part), *takes(n.opening["part"] if isinstance(n.opening, dict) else None)}
            if n.size and "*" not in fits and (not n.part or isinstance(n.opening, dict)):
                text = json.dumps(self.types.get(n.type) or {}, default=str) + n.raw
                for x in sorted(set(n.size) - fits):
                    if f"${x}" not in text:
                        self.fault(n.id, f"{n.id}: size {x} is used by nothing. {'It takes: ' + ', '.join(sorted(fits)) if fits else 'This node has no part, and its type does not name it'}")
        for sub in ("parts/*.py", "systems/*.py", "formulas.py"):
            for f in sorted(glob.glob(os.path.join(glob.escape(self.root), sub))):
                self.numbers_in(f)

    def functions(self, module):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), module + "_parts.py") if module in OWN else os.path.join(self.root, "parts", module + ".py")
        if not os.path.exists(path):
            return None
        try:
            return {f.name: f.args for f in ast.parse(read_bytes(path)).body if isinstance(f, ast.FunctionDef)}
        except SyntaxError as e:
            self.fault(None, f"{os.path.relpath(path, self.root)}: {e}")

    def numbers_in(self, path):
        text = read_bytes(path).decode("utf-8")
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            return self.fault(None, f"{os.path.relpath(path, self.root)}: {e}")
        lines, short = text.splitlines(), os.path.relpath(path, self.root)
        excused = lambda k: "# why:" in lines[k.lineno - 1] or "# why:" in lines[(k.end_lineno or k.lineno) - 1]
        for k in ast.walk(tree):
            if isinstance(k, ast.Constant) and isinstance(k.value, float) and k.value not in (0, .5, 1, 2) and abs(k.value) > 1e-4 and not excused(k):
                self.fault(None, f"{short} line {k.lineno}: the number {k.value:g} stands in the code. Pass it as a size, or end the line with  # why: ...")
            if isinstance(k, ast.Call) and "parts" in short and (k.func.id if isinstance(k.func, ast.Name) else getattr(k.func, "attr", "")) in self.functions("native"):
                for v in [*k.args, *[w.value for w in k.keywords if w.arg not in FREE + ("sides",)]]:
                    for c in [v] if isinstance(v, ast.Constant) else [v.left, v.right] if isinstance(v, ast.BinOp) and all(isinstance(x, ast.Constant) for x in (v.left, v.right)) else []:
                        if isinstance(c.value, int) and not isinstance(c.value, bool) and abs(c.value) > 1 and not excused(k):
                            self.fault(None, f"{short} line {k.lineno}: the size {c.value} stands in the code. Pass it as a size, or end the line with  # why: ...")
            if isinstance(k, ast.FunctionDef) and "parts" in short:
                for v in [*k.args.args, *k.args.kwonlyargs]:
                    if v.arg.lower() in LEANS:
                        self.fault(None, f"{short} line {k.lineno}: {k.name} leans its own points ({v.arg}), and what sits on it stays behind. Build it straight and turn the node that carries everything")
            if isinstance(k, ast.FunctionDef) and "formulas" not in short:
                for d in k.args.defaults + [d for d in k.args.kw_defaults if d]:
                    v = [x.value for x in ast.walk(d) if isinstance(x, ast.Constant)]
                    if any(isinstance(x, (int, float)) and not isinstance(x, bool) and x for x in v) and not excused(d):
                        self.fault(None, f"{short} line {d.lineno}: {k.name} has a built-in size as default. Leave it out, so that the scene must give it")
                    if "parts" in short and isinstance(d, ast.Constant) and d.value is True and not excused(d):
                        self.fault(None, f"{short} line {d.lineno}: {k.name} makes something that nobody asked for (a default of True). Leave it out, so that the scene says yes, with its evidence")

    # -------------------------------------------------------- questions
    def find(self, *wanted):
        """Nodes by id pattern, or by tag=..., type=..., host=..., parent=..., file=..., material=...; all must hold."""
        out = []
        for n in self.nodes.values():
            for w in wanted:
                key, eq, pat = w.partition("=")
                if not eq:
                    ok = fnmatch.fnmatchcase(n.id, w)
                elif key == "tag":
                    ok = any(fnmatch.fnmatchcase(t, pat) for t in n.tags)
                elif key == "below":
                    ok = f"/{pat}/" in n.path
                elif key in ("type", "host", "parent", "file", "material", "name"):
                    ok = fnmatch.fnmatchcase(str(getattr(n, key) or ""), pat) or key == "material" and pat in json.dumps(n.material)
                else:
                    sys.exit(f"--find knows tag, type, host, parent, below, file, material, name; not {key}")
                if not ok:
                    break
            else:
                out.append(n)
        return out

    def key(self, n, code=True, pose=True):
        """Changes when anything about this node changes: for checks against a photo. Without pose: the same part in another setting is the same part."""
        files = [self.digest(os.path.join(self.root, v["file"])) for v in n.size.values() if isinstance(v, dict) and "file" in v]
        files += [self.digest(os.path.join(self.root, "parts", str(p).partition(".")[0] + ".py")) for p in (n.part, n.opening["part"] if isinstance(n.opening, dict) else None) if p and p.partition(".")[0] not in OWN]
        if figure_kind(n.id, n.tags):      # a body that after/*.py brings in and poses: another pose has to be compared again
            files += [self.digest(f) for f in sorted(glob.glob(os.path.join(glob.escape(self.root), "after", "*.*"))) if f.endswith((".py", ".json")) and n.id in os.path.basename(f) + text(f)]
            said = " ".join(text(f) for f in sorted(glob.glob(os.path.join(glob.escape(self.root), "after", "*.py"))) if n.id in text(f))
            files += [self.digest(p) for p in self.brought() if os.path.basename(p) in said]
            files += [self.digest(q) for f in sorted(glob.glob(os.path.join(glob.escape(self.root), "after", "*.py"))) if n.id in text(f) for p in sorted(set(re.findall(r"""["']([^"']+\.(?:blend|glb|gltf|fbx))["']""", text(f)))) for q in sorted({os.path.normpath(os.path.join(d, p)) for d in (self.root, os.path.dirname(f), os.path.dirname(self.root))}) if os.path.exists(q)]
        d = [files if code else [], n.opening, n.inside, n.constraints, n.data, n.motion if pose or not n.motion else {k: v for k, v in n.motion.items() if k != "pose"}, n.type, n.parent, n.at, n.turn, list(n.mirror), n.size, n.part, n.modifiers, n.material, n.anchor, getattr(n, "auto", None), n.on]
        return hashlib.sha1(json.dumps(clean(d), sort_keys=True).encode()).hexdigest()[:12]

    def digest(self, path):
        if path not in self.digests:
            self.digests[path] = hashlib.sha1(read_bytes(path)).hexdigest() if os.path.exists(path) else ""
        return self.digests[path]

    def brought(self):
        """Models lying in the project, looked for once. Other projects beside it are none of its business: what comes from there is named with its path."""
        if self.models is None:
            self.models = sorted(os.path.join(d, f) for d, _, fs in os.walk(self.root) for f in fs if f.endswith((".blend", ".glb", ".gltf", ".fbx")))
        return self.models

    def only(self, chosen):
        """Keep these nodes with all below them; what is above only carries place and turn. Faults elsewhere no longer count."""
        for c in chosen:
            if c not in self.nodes:
                self.fault(c, f"--only {c}: no such node")
        below = {n.id for n in self.nodes.values() if any(f"/{c}/" in n.path + "/" for c in chosen)}
        while True:      # and what they need: anchors, modifiers that name another node
            more = {d for i in below for d in self.nodes[i].needs if d in self.nodes} - below
            more |= ({self.nodes[i].motion["follows"]["node"] for i in below if self.nodes[i].motion and self.nodes[i].motion.get("follows")} & set(self.nodes)) - below
            more |= {v["node"] for i in below for m in self.nodes[i].modifiers + self.nodes[i].constraints for v in list((m.get("inputs") or {}).values()) + [x[0] for x in (m.get("set") or {}).values()]
                     if isinstance(v, dict) and v.get("node") in self.nodes} - below
            if not more:
                break
            below |= more
        above = {i for b in below for i in self.nodes[b].path.split("/")[1:]} - below
        for i in above:
            n = self.nodes[i]
            self.nodes[i] = types.SimpleNamespace(**{**vars(n), "part": None, "inside": None, "modifiers": [], "constraints": [], "opening": None, "data": {}, "motion": {}, "relations": []})
        gone = [e for e in self.errors if e[0] and e[0] not in below | above | set(chosen)]
        self.errors = [e for e in self.errors if e not in gone]
        if gone:
            self.notes.append((None, f"{len(gone)} errors outside {', '.join(chosen)} are not shown"))
        self.nodes = {i: n for i, n in self.nodes.items() if i in below | above}
        for n in self.nodes.values():
            n.relations = [c for c in n.relations if c["target"] in below]
        self.open = [e for e in self.open if e[0] in below]


class View:
    """What rules.py sees: scene.nodes by id, scene.find(...), and per node id, type, tags, size, at, world [x, y, z], relations."""
    def __init__(self, scene):
        self.nodes = {i: types.SimpleNamespace(id=i, type=n.type, part=n.part, tags=n.tags, size=copy.deepcopy(n.size), at=list(n.at), parent=n.parent, host=n.host,
                                               world=None if n.world is None else [float(v) for v in n.world[:3, 3]], relations=n.relations, evidence=n.evidence,
                                               material=n.material, opening=n.opening) for i, n in scene.nodes.items()}
        self._find = scene.find

    def find(self, *wanted):
        return [self.nodes[n.id] for n in self._find(*wanted)]
