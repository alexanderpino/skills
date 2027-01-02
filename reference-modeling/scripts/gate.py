#!/usr/bin/env python3
"""Run every check a model of this size needs, and give it its real name only when they pass.

python gate.py DRAFT_model.blend           passed: becomes model.blend, and may be exported under its real name
python gate.py DRAFT_lod2.blend --form     another form of a model that passed: an LOD, a game version, an exported .glb
python gate.py report                      the block that heads report.md and your last message to the user
                                           --merged when parts were joined or left out on purpose: the report counts them
Options: --brief brief.md, --blender blender (when the bpy package is missing), and for --form  --max-tris N --low COLL

build_scene.py always writes DRAFT_<name>. brief.md, beside the book, holds a line  size: S, M or L.
A gate you leave out needs a line in brief.md with the user's own words, and stays in the report as SKIPPED:
    skip: sections | user: "no scan, compare by eye"
Gates: scene     built by build_scene.py, whole, not changed since, no errors and no open questions     (cannot be skipped)
       book      check_book.py --gate, against the copy the user approved; brief.md says  approved: <date> | user: <words>;
                 every published number stands in a copy of its source on disk; every row has a check or a use in the scene
       model     verify_model.py: sizes, places, nothing that no row knows. M, L: no razor-sharp edges (L: key and bought parts),
                 no shape that is nearly symmetrical or wobbles (part_sheet.py), nothing built from a photo alone outside parts.csv
       faces     check_backfaces.py. A leaf, flag or pane of one sheet has  tags: [two_sided]  in the scene
       origin    a shape with made_by is measured by the book or compared with a photo. M, L: does it hold several tall
                 pieces, then each has its own height in the book: top:Castle:x0 y0 x1 y1
       materials check_materials.py --final, and the model against it              M, L
       compared  every component compared with a photo (build_scene.py --checked)  M, L
       blind     blind_test.py: a new agent could not surely tell photo from model on the key details, logos and lettering   M, L
       parts     check_parts.py --final, and counted in the model: small parts too            M, L
       sections  check_sections.py                                                 L
       scan      check_cloud.py: the model against the clouds in clouds.csv. Asked whenever that file exists, and for M and L
                 when sources.md holds a scan
       design    check_design.py: an invented subject has real parents, part by part. Asked when brief.md says  design: own
       figures   check_pose.py: people and animals against poses.csv. Asked for every size when the model holds any
Results go to gates.json, with what changed on the way: size, approved book, failed rounds. It cannot see whether the user's words are real, or whether a comparison was any good.
"""
import argparse, datetime, fnmatch, hashlib, importlib.util, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from contact import kinds
from common import DRAFT, LENGTH, design, figure_kind, final_name, num, read_bytes, read_csv, read_json, read_sources, refs, seen_from, text

SIZES = {"S": ("scene", "book", "model", "faces", "origin")}
SIZES["M"] = SIZES["S"] + ("materials", "compared", "blind", "parts")
SIZES["L"] = SIZES["M"] + ("sections",)


def digest(path):
    """Of brief.md only size and skips count, of sources.md only the tables: notes may go on."""
    name = os.path.basename(path)
    if name == "brief.md":
        return hashlib.sha1(repr(brief(path)).encode()).hexdigest()
    if name == "blind_log.json":      # more rounds afterwards spoil nothing
        return "kept"
    if name == "sources.md":
        return hashlib.sha1("\n".join(l.strip() for l in text(path).splitlines() if l.strip().startswith("|")).encode()).hexdigest()
    return hashlib.sha1(read_bytes(path)).hexdigest()


def tools():
    """Scripts of the skill that differ from the ones that were delivered."""
    path = os.path.join(HERE, "manifest.json")
    if not os.path.exists(path):
        return ["manifest.json is missing"]
    know = read_json(path)
    now = {f: hashlib.sha1(read_bytes(os.path.join(HERE, f)).replace(b"\r\n", b"\n")).hexdigest() for f in os.listdir(HERE) if f.endswith(".py")}
    return sorted(f for f in {*know, *now} if know.get(f) != now.get(f))


def brief(path):
    if not os.path.exists(path):
        sys.exit(f"{path} does not exist. It holds the scope, with a line  size: S, M or L")
    t = text(path)
    size = re.search(r"^[\s>*_#-]*size[\s*_]*:[\s*_]*([SML])\b(?!\s*(?:,|/|or\b)\s*[SML]\b)", t, re.I | re.M)
    if not size:
        sys.exit(f"{path} has no line  size: S, M or L. The size decides which checks are needed")
    skips = {}
    for m in re.finditer(r"^[\s>*_-]*skip:\s*(\w+)\s*\|(.*)$", t, re.I | re.M):
        name, words = m[1].lower(), re.search(r"user:\s*(\S.*)", m[2], re.I)
        if name not in SIZES["L"] + ("scan", "figures", "design"):
            sys.exit(f"{path}: skip: {name}: there is no such gate. Gates: {', '.join(SIZES['L'])}, scan, figures, design")
        if name == "scene":
            sys.exit(f"{path}: the gate scene cannot be skipped")
        if not words:
            sys.exit(f"{path}: skip: {name} needs the user's own words:  skip: {name} | user: ...")
        skips[name] = words[1].strip()
    return size[1].upper(), skips


def inventory(path):
    """{component/feature: (count, object, why it is not judged like the rest or "")}"""
    out = {}
    for q in read_csv(path, ["component", "feature", "count", "object", "state"]) if os.path.exists(path) else ():
        kind = q.get("product", "").partition(":")[0].strip().lower()
        out[f"{q['component']}/{q['feature']}"] = (q["count"], q["object"], "left_out" if q["state"] == "left_out" else kind if kind in ("minor", "standard", "own", "unknown") else "")
    return out


def moved(was, now):
    """What the user has not seen: parts added or gone, another count or object, and rows that got an easier test."""
    out = [f"{i} is new" for i in now if i not in was] + [f"{i} is gone (use state left_out)" for i in was if i not in now]
    for i in [i for i in now if i in was]:
        out += [f"{i} {k} {a or 'empty'} -> {b or 'empty'}" for k, a, b in zip(("count", "object"), was[i], now[i]) if a != b]
        if now[i][2] and now[i][2] != was[i][2]:
            out.append(f"{i} became {now[i][2]}")
    return out


def under2(p, h, graph, up):
    """Is piece p part h, or below it?"""
    n = p
    while n is not None:
        if n is h:
            return True
        n = graph.nodes.get(up(n))
    return False


class Gate:
    def __init__(self, a, model):
        self.a, self.model, self.done, self.numbers, self.last = a, os.path.abspath(model), {}, {}, []

    def call(self, script, *args, blend=None):
        """(passed, the lines that matter)"""
        path = os.path.join(HERE, script)
        if blend is None or importlib.util.find_spec("bpy"):
            cmd = [sys.executable, path, *(["--"] if blend else []), *args, *(["--blend", blend] if blend else [])]
        elif blend.endswith(".blend"):
            cmd = [self.a.blender, "-b", blend, "--python-exit-code", "3", "-P", path, "--", *args]
        else:
            cmd = [self.a.blender, "-b", "--python-exit-code", "3", "-P", path, "--", *args, "--blend", blend]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=self.folder, env={**os.environ, "PYTHONUTF8": "1"})
        except OSError as e:
            return False, [f"{script} cannot be started: {e}. Give --blender"]
        lines = [l.strip() for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip()]
        self.last = lines
        bad = [l for l in lines if re.match(r"FAIL|ERROR|refused", l)] or [l for l in lines if re.match(r"OPEN|WARN", l)]
        return r.returncode == 0, bad or lines[-1:]

    def beside(self, name):
        return os.path.join(self.folder, name)

    def clouds(self):
        path = self.beside("clouds.csv")
        return [path, *(self.beside(r["file"]) for r in read_csv(path, ["file"]))] if os.path.exists(path) else []

    def need(self, name, why):
        return None if os.path.exists(self.beside(name)) else (False, [f"{name} is missing: {why}"])

    # ------------------------------------------------------------ the gates
    def scene(self):
        rec = self.rec
        if rec["sha1"] != digest(self.model):
            return False, ["the .blend was changed after the build. Put that change in the scene and build again"]
        if rec["only"]:
            return False, [f"holds only {', '.join(rec['only'])}. Build the whole model"]
        was = rec["inputs"]
        now = inputs(self.root, rec["scene"], rec["book"], [os.path.join(self.root, f) for f in was])
        other = sorted(k for k in {*was, *now} if was.get(k) != now.get(k))
        if other:
            return False, [f"built from older files: {', '.join(other[:6])}{' ...' if len(other) > 6 else ''}. Build again"]
        s = self.graph
        for who, t in s.open:
            s.fault(who, t)
        faults = list(dict.fromkeys(t for _, t in s.errors))
        read = sorted({me for me, _, _ in s.estimated})
        self.numbers["read from a photo"] = read
        if self.size != "S":      # a size without a row of the book rests on the place it was read
            bare = [i for i in read if i in s.nodes and not s.nodes[i].evidence.get("box_px")]
            faults += [f"{', '.join(bare[:8])}{' ...' if len(bare) > 8 else ''}: sizes read from a photo, and no box_px in their evidence that says where. Give the box, or give the sizes rows in the book"] if bare else []
        return not faults, faults

    def book(self):
        rows = [r for r in read_csv(self.rec["book_path"], ["id", "shape", "unit", "status", "method", "check"]) if r["shape"] == "yes" and r["unit"] in LENGTH and r["status"] not in ("unknown", "left_out")]
        free = [r["id"] for r in rows if not r["check"] or r["check"].startswith("manual:")]
        self.numbers["by eye"] = free
        self.numbers["shapes"] = len(rows)
        miss = self.need("measurements.approved.csv", "the copy of the book the user approved")
        ok, lines = self.call("check_book.py", self.rec["book_path"], self.beside("sources.md"), "--gate", "--parts-apart", *([] if miss else ["--approved", self.beside("measurements.approved.csv")]))
        self.numbers["book"] = next((l for l in self.last if l.startswith("published")), "")
        self.numbers["typed"] = [l[6:] for l in self.last if l.startswith("NOTE  typed: ")]
        self.numbers["by user"] = [r["id"] for r in read_csv(self.rec["book_path"]) if re.search(r"measured by (the )?user", r["method"], re.I)]
        self.numbers["words"] = sorted({m for r in read_csv(self.rec["book_path"]) for m in re.findall(r"user:\s*([^;]+)", r["method"])})
        if miss:
            ok, lines = False, miss[1] + ([] if ok else lines)
        said = re.search(r"^[\s>*_-]*approved:\s*(\S[^|]*)\|\s*user:\s*(\S.*)$", text(self.a.brief or self.beside("brief.md")), re.I | re.M)
        self.numbers["approved"] = f"{said[1].strip()}, \"{said[2].strip()[:80]}\"" if said else ""
        if not said and not miss:
            ok, lines = False, ([] if ok else lines) + ["brief.md does not say that the user approved the book. After they did:  approved: <date> | user: <their words>"]
        every = read_csv(self.rec["book_path"])
        named = {w for r in every for w in refs(r.get("source", "")) + re.findall(r"[A-Za-z_]\w*", r.get("method", ""))}
        idle = [r["id"] for r in every if r["unit"] in (*LENGTH, "count") and r["status"] not in ("unknown", "left_out") and not r["check"] and r["id"] not in self.graph.names.used and r["id"] not in named]
        if idle:
            ok, lines = False, ([] if ok else lines) + [f"{', '.join(idle[:8])}{' ...' if len(idle) > 8 else ''}: in the book, but no check measures them and the scene uses them nowhere: nothing shows they are in the model. Fill check (count:Hole*, Hole.001:x), or use $id in the scene"]
        if self.size != "S" and len(free) > len(rows) / 2:
            ok, lines = False, ([] if ok else lines) + [f"{len(free)} of {len(rows)} sizes that make the shape are measured by no script: {', '.join(free[:8])}{' ...' if len(free) > 8 else ''}. Heights: top:Part; places: origin:Part:x; sizes: Part:x"]
        return ok, lines

    def model_(self):
        parts = ["--parts", self.beside("parts.csv")] if os.path.exists(self.beside("parts.csv")) else []
        sharp = [n.id for n in self.graph.nodes.values() if "sharp_edges" in n.tags]
        self.numbers["sharp"] = sharp
        t = text(self.a.brief or self.beside("brief.md"))
        keys = re.search(r"^#+\s*key parts\s*$(.*?)(?=^#|\Z)", t, re.I | re.M | re.S)
        close = {"S": [], "M": ["all"]}.get(self.size, re.findall(r"^\s*[-*]\s*`?([\w.]+)", keys[1], re.M) if keys else [])      # L: what is seen close
        if self.size == "L" and os.path.exists(self.beside("parts.csv")):
            close += [q["object"] for q in read_csv(self.beside("parts.csv"), ["object", "state"]) if q["object"] and q["state"] != "left_out" and q.get("product", "").partition(":")[0].strip().lower() not in ("", "own", "minor")]
        edges = [k for n in close for k in ("--edges", n)] + [k for n in sharp for k in ("--sharp-ok", n)]
        ok, lines = self.call("verify_model.py", self.rec["book_path"], *parts, *edges, blend=self.model)
        self.numbers["by hand"] = sum(l.startswith("HAND") for l in self.last)
        PLAIN = {"native." + k for k in "box cylinder sphere torus plate wall gable prism hole frame pane text points rows screw join".split()}
        drawn = [n for n in self.graph.nodes.values() if n.part and not n.source and "mark" not in kinds(n) and str(n.part) not in PLAIN and not str(n.part).startswith("grown.")]
        if drawn and self.size != "S":      # shapes from a trace: nearly symmetrical or wobbling is a hand that drew it
            waived = lambda n, rule: any(isinstance(w, dict) and w.get("rule") == rule and w.get("reason") for w in n.waive or [])
            said, torn = [n.id for n in drawn if waived(n, "symmetry")], [n.id for n in drawn if waived(n, "flow")]
            self.numbers["lopsided nodes"] = said + torn
            for n in drawn:
                for v in n.size.values():
                    f = os.path.join(self.graph.root, v["file"]) if isinstance(v, dict) and "file" in v else ""
                    try:
                        said += [n.id] if f.endswith(".json") and read_json(f).get("lopsided") else []
                    except (OSError, ValueError, AttributeError):
                        pass
            hand = self.last
            ok2, lines2 = self.call("part_sheet.py", "parts_alone", *[n.id for n in drawn], "--flags", *[k for i in said for k in ("--lopsided-ok", i)], *[k for i in torn for k in ("--wobble-ok", i)], blend=self.model)
            self.last = hand
            if not ok2:
                ok, lines = False, ([] if ok else lines) + [l[5:] for l in lines2 if l.startswith("FAIL")]
        alone = [l[5:] for l in self.last if l.startswith("HAND") and "objects rest on" in l]
        if alone and self.size != "S":      # what was added from a photo alone is counted and judged like the rest
            ok, lines = False, ([] if ok else lines) + [f"{l}. Size {self.size}: give them a row in parts.csv, or sizes in the book" for l in alone]
        return ok, lines

    def faces(self):
        flat = [n.id for n in self.graph.nodes.values() if "two_sided" in n.tags]
        self.numbers["two-sided"] = len(flat)
        with tempfile.TemporaryDirectory() as t:      # its pictures only matter when it fails
            ok, lines = self.call("check_backfaces.py", os.path.join(t, "faces"), "--around", "8", "--width", "300", *[k for i in flat for k in ("--double", i, "--double", i + ".*")], blend=self.model)
        return ok, lines + ([] if ok else ["For pictures: check_backfaces.py faces --around 8"])

    def origin(self):
        self.numbers["lopsided"] = []
        for n in self.graph.nodes.values():
            for v in n.size.values():
                f = os.path.join(self.graph.root, v["file"]) if isinstance(v, dict) and "file" in v else ""
                if f.endswith(".json") and os.path.exists(f):
                    d = read_json(f)
                    if isinstance(d, dict) and d.get("lopsided"):
                        self.numbers["lopsided"].append(f"{n.id}: {str(d['lopsided'])[:60]}")
        checks_ = [r["check"] for r in read_csv(self.rec["book_path"], ["check"])]
        rows = [r["check"].split(":") for r in read_csv(self.rec["book_path"], ["check"]) if r["check"] and not r["check"].startswith(("manual:", "count:", "object:"))]
        named = {w.rstrip("+") for r in rows for w in r}
        loose = [n for n in self.graph.nodes.values() if n.made and n.id not in self.good and not any(w == n.id or w.startswith(n.id + ".") for w in named)]
        self.numbers["own shapes"] = sum(bool(n.made) or str(n.part).partition(".")[0] not in ("native", "grown") for n in self.graph.nodes.values() if n.part and not n.source)
        faults = [f"{n.id}: {n.made[0][0]} was made by {n.made[0][1]}, and nothing measured or compared it" for n in loose]
        for n in self.graph.nodes.values() if self.size != "S" else ():
            tall = self.towers(n) if n.made and "mark" not in kinds(n) else []
            boxes = [[float(v) for v in c.split(":")[2].replace(",", " ").split()] for c in checks_ if c.startswith((f"top:{n.id}:", f"top:{n.id}."))]
            bare = [t for t in tall if not any(len(b) == 4 and b[0] <= t[0] <= b[2] and b[1] <= t[1] <= b[3] for b in boxes)]
            if len(tall) > 1 and bare:
                faults.append(f"{n.id}: one mesh with {len(tall)} tall pieces, and no height of its own in the book for those at " + "; ".join(f"x {x:.1f} y {y:.1f}, top {z:.2f}" for x, y, z in bare[:5]) + f". Give each a row:  top:{n.id}:x0 y0 x1 y1")
        return not faults, faults

    def towers(self, n):
        """Middle and top of each loose piece that reaches a third as high as the whole, in the world."""
        import itertools
        import numpy as np
        e, M = self.rec.get("loose", {}).get(n.id), np.array(self.rec["nodes"].get(n.id, {}).get("world") or np.eye(4))
        out = []
        for b in e["boxes"] if e else ():
            c = np.array([[b[i], b[j], b[k], 1] for i, j, k in itertools.product((0, 3), (1, 4), (2, 5))]) @ M.T
            out.append((c[:, :3].min(0), c[:, :3].max(0)))
        if not out or max(b[2] for _, b in out) - min(a[2] for a, _ in out) < 1:      # why: a metre; letters and tuners are no towers
            return []
        low, high = min(a[2] for a, _ in out), max(b[2] for _, b in out)
        return [(*((a + b) / 2)[:2], b[2]) for a, b in out if b[2] - a[2] > .25 * (high - low) and b[2] - low > .3 * (high - low)]

    def materials(self):
        miss = self.need("materials.csv", "the material book")
        if miss:
            return miss
        ok, lines = self.call("check_materials.py", self.beside("materials.csv"), self.beside("sources.md"), "--final")
        ok2, lines2 = self.call("verify_model.py", self.rec["book_path"], "--materials", self.beside("materials.csv"), blend=self.model)
        lines2 = [l for l in lines2 if "material" in l]
        return ok and (ok2 or not lines2), ([] if ok else lines) + lines2

    def compared(self):
        """Below the subject, every branch with shapes: compared as a whole, or something in it."""
        self.numbers["pictures"] = len({r["image"] for r in self.marks if r["id"] in self.good})
        self.numbers["photos"] = sorted({r.get("photo", "") for r in self.marks if r["id"] in self.good} - {""})
        self.numbers["measured"] = [sum(bool(r.get("worst_px")) == k for r in self.marks if r["id"] in self.good) for k in (True, False)]
        kids = {}
        for n in self.graph.nodes.values():
            kids.setdefault(n.host or n.parent, []).append(n)

        def below(n):
            out, todo = [], [n]
            while todo:
                k = todo.pop()
                out.append(k)
                todo += kids.get(k.id, [])
            return out
        tops = kids.get(None, [])
        while len(tops) == 1 and not tops[0].part and kids.get(tops[0].id):
            tops = kids[tops[0].id]
        bare = {}
        for t in tops:
            all_ = below(t)
            if any(k.part for k in all_) and not t.source and not any(k.id in self.good for k in all_):
                bare.setdefault(re.sub(r"[.\d]+$", "", t.id), []).append(t.id)
        return not bare, [f"{ids[0]}{f' and {len(ids) - 1} like it' if len(ids) > 1 else ''}: no comparison with a photo. Look at both side by side, then build_scene.py -- scene --checked {ids[0]} sheet.png --photo <its id in sources.md>" for ids in bare.values()]

    def blind(self):
        """Every key part and logo, on the model as it is now. What is still seen after three repairs goes into the report."""
        miss = self.need("blind_log.json", "a new agent has not yet tried to tell photo from model on the small details. See blind_test.py")
        if miss:
            return miss
        from blind_test import kept, state
        rounds, log = {}, read_json(self.beside("blind_log.json"))
        loose = [str(e.get("date", "?")) for e in log if not kept(os.path.dirname(self.beside("blind_log.json")), e)]
        if loose:
            return False, [f"{len(loose)} rounds in blind_log.json ({', '.join(loose[:3])}) are not what blind_test.py scored: key, answers and pictures in blind_rounds/ are missing or say something else. Do not write the log by hand; make a new round and take a new judge"]
        for e in log:
            for i, r in e["details"].items():
                last = rounds.setdefault(i, [])
                if last and last[-1]["state"] == r["state"]:      # nothing was repaired: no new round, and a second judge does not wipe out the first
                    if last[-1]["seen"] and not (r["grave"] and not last[-1]["grave"]):
                        continue
                    last.pop()
                last.append(r)
        gone = [i for i in rounds if not i.startswith("whole_") and i.partition("@")[0] not in self.rec["nodes"]]
        for i in gone:      # taken out of the model since: the whole views judge that
            del rounds[i]
        own = design(self.a.brief or self.beside("brief.md"))
        if own and "whole_invented" not in rounds:
            return False, ["an invented subject is tested among real ones: blind_test.py odd, with photos of five that were not its examples"]
        self.numbers["blind"] = len(rounds)
        self.numbers["still seen"] = [f"{i}: {r[-1]['why'][:80]}" for i, r in rounds.items() if r[-1]["seen"] and not r[-1]["grave"] and len(r) >= 3]
        faults = [f"{i}: {'grave difference' if r[-1]['grave'] else 'seen through'} in round {len(r)}: {r[-1]['why'][:120]}. Repair, then a new round" for i, r in rounds.items() if r[-1]["seen"] and (r[-1]["grave"] or len(r) < 3)]
        old = [i for i, r in rounds.items() if r[-1]["state"] != state(self.rec, i)]
        faults += [f"{', '.join(old[:6])}: changed since the blind test. Render and test again"] if old else []
        tested = {i.partition("@")[0] for i in rounds}
        if own:      # its details have no photo of themselves; they were laid beside those of their parents
            return not faults, faults
        faults += [f"{n.id}: a logo or lettering that was in no blind test" for n in self.graph.nodes.values() if n.part and not n.source and "mark" in kinds(n) and n.id not in tested]
        t = text(self.a.brief or self.beside("brief.md"))
        keys = re.search(r"^#+\s*key parts\s*$(.*?)(?=^#|\Z)", t, re.I | re.M | re.S)
        keys = re.findall(r"^\s*[-*]\s*`?([\w.]+)", keys[1], re.M) if keys else []
        if not keys:
            faults.append("brief.md names no key parts:  ## Key parts  and below it  - NameInTheScene: what to look at")
        if 0 < len(keys) < 3 < len([n for n in self.graph.nodes.values() if n.part and not n.source and not n.copy]):
            faults.append(f"only {len(keys)} key parts in brief.md: at least 3, and the small ones among them")
        faults += [f"{k}: a key part of brief.md that is not in the model" for k in keys if k not in self.graph.nodes]
        faults += [f"{k}: a key part that was in no blind test" for k in keys if k in self.graph.nodes and k not in tested]
        if os.path.exists(self.beside("parts.csv")):      # what stands in the inventory was seen by a judge, at least once per kind
            for q in read_csv(self.beside("parts.csv"), ["object", "state"]):
                small = q.get("product", "").lower().startswith(("minor", "standard"))
                if q["object"] and q["state"] != "left_out" and not small and not any(fnmatch.fnmatchcase(k, q["object"]) for k in tested):
                    faults.append(f"{q['object']}: in parts.csv, and in no blind test of its own")
        self.numbers["grave"] = sum(r["grave"] for e in rounds.values() for r in e)
        return not faults, faults

    def parts(self):
        got = (self.need("parts.csv", "the inventory of every component") or
               self.call("check_parts.py", self.beside("parts.csv"), self.rec["book_path"], self.beside("sources.md"), "--final"))
        self.numbers["bought"] = [l[7:] for l in self.last if l.startswith("BOUGHT")]
        if not os.path.exists(self.beside("parts.csv")):
            return got
        ok, lines = got
        lines = [] if ok else list(lines)
        if not os.path.exists(self.beside("parts.approved.csv")):
            lines.append("parts.approved.csv is missing: the copy of parts.csv the user approved, together with the book")
        else:
            lines += [f"parts.csv changed since the approval: {t}. Show the user, then a new parts.approved.csv" for t in moved(inventory(self.beside("parts.approved.csv")), inventory(self.beside("parts.csv")))]
        up = lambda n: n.host or n.parent
        self.numbers["adjustable"] = next((l[11:] for l in self.last if l.startswith("ADJUSTABLE")), "")
        for q in read_csv(self.beside("parts.csv"), ["object", "state"]):
            if q["state"] != "left_out" and q.get("moves", "").lower().startswith("adjustable"):      # the part, a piece of it, or what carries it
                hit = [n for n in self.graph.nodes.values() if fnmatch.fnmatchcase(n.id, q["object"])]
                free = {i for n in self.graph.nodes.values() if n.motion for i in (n.id, up(n))} | {n.id for n in hit if (c := self.graph.nodes.get(up(n))) is not None and c.motion}
                if hit and not any(n.id in free for n in hit):
                    lines.append(f"{q.get('component', '')}/{q.get('feature', '')}: adjustable, but {hit[0].id} has no motion in the scene, so it cannot be put in the setting of a photo. "
                                 f"motion: {{joint: hinge, axis: x, range: [0, 40], pose: $setting}}, see rigging.md")
            what = q.get("product", "")
            kind = what.partition(":")[0].strip().lower()
            if q["state"] == "left_out" or not what or kind in ("own", "minor", "standard", "unknown"):
                continue
            hit = [n for n in self.graph.nodes.values() if fnmatch.fnmatchcase(n.id, q["object"])]
            if not hit:
                continue
            def under(i):      # the part itself, or a piece of it
                n = self.graph.nodes.get(i)
                while n is not None:
                    if n in hit:
                        return True
                    n = self.graph.nodes.get(up(n))
                return False
            name = f"{q.get('component', '')}/{q.get('feature', '')} ({what})"
            pieces = [n for n in self.graph.nodes.values() if n.part and not n.source and under(n.id)]
            one = min((sum(under2(p, h, self.graph, up) for p in pieces) for h in hit), default=0)
            drawn = any(isinstance(v, dict) and "file" in v for p in pieces for v in p.size.values()) or any(str(p.part).partition(".")[0] not in ("native", "grown") or p.made for p in pieces)
            if one < 2 and not drawn:
                lines.append(f"{name}: built as one {pieces[0].part if pieces else 'empty node'}. A bought part is built from the pieces it is made of, or from an outline of its own (bought-parts.md)")
            own = refs(q.get("product_src", ""))
            seen = [m for m in self.marks if m.get("photo") in own and m["id"] in self.good and under(m["id"])]
            if own and not seen:
                lines.append(f"{name}: never compared with a picture of the loose part. Put both side by side, then build_scene.py -- scene --checked {hit[0].id} sheet.png --photo {own[0]}")
        return not lines, lines

    def sections(self):
        """Accepted by the user without measuring is no pass."""
        ok, lines = self.sections_()
        n = [int(k) for k in re.findall(r"(\d+) (?:sections agree|accepted)", self.last[-1] if self.last else "")]
        self.numbers["sections"] = n
        return "SKIPPED" if ok and n[:1] == [0] else ok, ["accepted without measuring any section"] if ok else lines

    def sections_(self):
        miss = self.need("sections.csv", "heights at which plan shape and size are compared")
        if miss:
            return miss
        out = self.beside("sections")
        if importlib.util.find_spec("bpy"):
            path = os.path.join(HERE, "check_sections.py")
            r = subprocess.run([sys.executable, path, self.beside("sections.csv"), out, "--blend", self.model], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=self.folder, env={**os.environ, "PYTHONUTF8": "1"})
            self.last = lines = [l.strip() for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip()]
            return r.returncode == 0, [l for l in lines if l.startswith("FAIL")] or lines[-1:]
        ok, lines = self.call("check_sections.py", self.beside("sections.csv"), "--slice", out + ".npz", blend=self.model)
        return self.call("check_sections.py", self.beside("sections.csv"), out, "--slices", out + ".npz") if ok else (ok, lines)

    def scan(self):
        ok, lines = self.need("clouds.csv", "sources.md holds a scan, so the model is laid on it. See check_cloud.py") or self.call("check_cloud.py", self.beside("clouds.csv"), blend=self.model)
        self.numbers["clouds"] = next((l[7:] for l in reversed(self.last) if l.startswith("RESULT")), "") if os.path.exists(self.beside("clouds.csv")) else ""
        return ok, lines

    def design(self):
        return self.call("check_design.py", self.folder, "--gate")

    def figures(self):
        ok, lines = self.need("poses.csv", "there are people or animals in the model. What they do, touch and look at comes from photos: people-and-poses.md") or self.call("check_pose.py", self.beside("poses.csv"), self.beside("sources.md"), blend=self.model)
        if os.path.exists(self.beside("poses.csv")):      # numbers do not say whether it looks alive: that takes a photo beside it
            seen, rows = {m["id"] for m in self.marks if m["id"] in self.good}, read_csv(self.beside("poses.csv"), ["figure"])
            bare = [r["figure"] for r in rows if (hit := [i for i in self.graph.nodes if fnmatch.fnmatchcase(i, r["figure"])]) and not seen & set(hit)]
            if bare:
                ok, lines = False, ([] if ok else lines) + [f"{', '.join(bare[:6])}: never laid beside a photo of somebody doing the same. Side view and front view, then build_scene.py -- scene --checked {bare[0]} sheet.png --photo <id>"]
        self.numbers["figures"] = [l for l in self.last if l.startswith("RESULT") or "by the word of the builder" in l] if os.path.exists(self.beside("poses.csv")) else []
        return ok, lines

    # ------------------------------------------------------------ running them
    def load(self):
        path = os.path.splitext(self.model)[0] + ".built.json"
        if not os.path.exists(path):
            sys.exit(f"{os.path.basename(self.model)} was not made by build_scene.py: {os.path.basename(path)} is missing. A model without its scene cannot pass")
        self.rec = read_json(path)
        if "inputs" not in self.rec:
            sys.exit(f"{os.path.basename(path)} is of an older version of the skill. Build again")
        base = os.path.dirname(self.model)
        self.rec["book_path"] = os.path.normpath(os.path.join(base, self.rec["book"]))
        self.root = base
        self.folder = os.path.dirname(self.rec["book_path"])

    def run(self, wanted, skips):
        from build_scene import checks
        from scene_graph import Scene
        self.graph = Scene(os.path.join(self.root, self.rec["scene"]), self.rec["book_path"], self.beside("sources.md") if os.path.exists(self.beside("sources.md")) else "", self.rec["settings"])
        self.good, todo = checks(self.graph, self.folder, None)
        shapes = [n for n in self.graph.nodes.values() if n.part and not n.source]
        self.numbers["parts"] = len(shapes)
        self.numbers["never compared"] = len(todo)
        self.numbers["waived"] = self.rec["waived"]
        self.numbers["open shells"] = self.rec.get("open shells", 0)
        path = self.beside("checked.csv")
        self.marks = read_csv(path) if os.path.exists(path) else []
        for g in wanted:
            if g in skips:
                self.done[g] = {"result": "SKIPPED", "why": skips[g], "count": 0}
                continue
            ok, lines = getattr(self, "model_" if g == "model" else g)()
            lines = [l for l in lines if l] if ok in (False, "SKIPPED") else []
            self.done[g] = {"result": ok if isinstance(ok, str) else "PASSED" if ok else "FAILED", "why": lines[0] if lines else "", "count": len(lines)}
            print(f"{g:<10} {self.done[g]['result']}")
            for l in lines[:12]:
                print("    " + l)
            if len(lines) > 12:
                print(f"    ... and {len(lines) - 12} more")
            sys.stdout.flush()


def inputs(root, scene, book, more=()):
    """{file: sha1} of everything a build reads, seen from the folder of the .blend."""
    project, found = os.path.dirname(os.path.abspath(os.path.join(root, scene))), {}
    tops = [os.path.join(root, scene)] + [os.path.join(project, d) for d in ("parts", "systems", "after")]
    files = [os.path.join(d, f) for t in tops for d, _, fs in os.walk(t) if "__pycache__" not in d for f in fs]
    folder = os.path.dirname(os.path.join(root, book))
    files += [os.path.join(project, f) for f in ("formulas.py", "rules.py", "surfaces.py", "nodegroups.py")]
    files += [os.path.join(root, book), os.path.join(folder, "sources.md"), os.path.join(folder, "materials.csv")]
    for f in [*files, *more]:
        if os.path.isfile(f):
            found[seen_from(f, root)] = digest(f)
    return found


def stale(base, name, e, log):
    """Why a passed result no longer counts, or ''."""
    if e.get("form_of") and log.get(e["form_of"], {}).get("sha1") != e.get("of"):
        return f"made from an earlier {e['form_of']}. Export and measure it again"
    path = os.path.join(base, name)
    if not os.path.exists(path):
        return "the file is gone"
    if digest(path) != e["sha1"]:
        return "the file was changed afterwards"
    old = [f for f, h in e.get("inputs", {}).items() if not os.path.exists(os.path.join(base, f)) or digest(os.path.join(base, f)) != h]
    return f"changed since: {', '.join(old[:4])}{' ...' if len(old) > 4 else ''}" if old else ""


def history(d, g, size):
    """What moved between the rounds: the size, the approved book, how often it failed."""
    now, was = datetime.date.today().isoformat(), d.get("_last", {})
    told = d.setdefault("_history", [])
    if was.get("size", size) != size:
        told.append(f"size was {was['size']} until {now}, now {size}")
    path = g.beside("measurements.approved.csv")
    book = {r["id"]: f"{r['value']} {r['unit']} {r['status']}" for r in read_csv(path)} if os.path.exists(path) else {}
    if was.get("book") and book:
        diff = [f"{i} {was['book'].get(i, 'new')} -> {book.get(i, 'gone')}" for i in dict.fromkeys([*was["book"], *book]) if was["book"].get(i) != book.get(i)]
        if diff:
            told.append(f"the approved book was replaced, {now}: {'; '.join(diff[:4])}{f' and {len(diff) - 4} more' if len(diff) > 4 else ''}")
    parts = {i: list(v) for i, v in inventory(g.beside("parts.approved.csv")).items()}
    diff = moved(was["parts"], parts) if was.get("parts") and parts else []
    if diff:
        told.append(f"the approved list of parts was replaced, {now}: {'; '.join(diff[:4])}{f' and {len(diff) - 4} more' if len(diff) > 4 else ''}")
    d["_last"] = {"size": size, "book": book or was.get("book", {}), "parts": parts or was.get("parts", {})}


def verdict(e):
    n = [g["result"] for g in e["gates"].values()]
    return "DRAFT, " + f"{n.count('FAILED')} of {len(n)} gates failed" if "FAILED" in n else "PASSED" + (f", {n.count('SKIPPED')} skipped by the user" if "SKIPPED" in n else "") + (f", {len(e['numbers']['still seen'])} details still give it away" if e.get("numbers", {}).get("still seen") else "")


def report(base):
    path = os.path.join(base, "gates.json")
    if not os.path.exists(path):
        print(f"```\nDRAFT: no gates.json in {os.path.abspath(base)}, so no gate was run there\n```")
        return 1
    d, bad = read_json(path), False
    print("```")
    for name, e in d.items():
        if name.startswith("_"):
            continue
        old = stale(base, name, e, d)
        bad |= bool(old) or "FAILED" in [g["result"] for g in e["gates"].values()]
        what = "form of " + e["form_of"] if e.get("form_of") else "size " + e["size"]
        print(f"{name}: {'OUT OF DATE, ' + old if old else verdict(e)}   ({what}, {e['date']})")
        for g, r in e["gates"].items():
            more = f"  user: {r['why']}" if r["result"] == "SKIPPED" else f"  {r['count']}: {r['why'][:150]}" if r["result"] == "FAILED" else ""
            print(f"  {g:<10} {r['result']}{more}")
        if e.get("absent"):
            print(f"  not measured in this form (joined or left out): {e['absent']}")
        if e.get("size"):
            rest = [g for g in SIZES["L"] if g not in e["gates"]]
            if rest:
                print(f"  not asked for size {e['size']}: {', '.join(rest)}")
            n = e["numbers"]
            some = lambda v, k=6: ", ".join(map(str, v[:k])) + (" ..." if len(v) > k else "")
            print(f"  book: {n.get('book') or 'not read'}" + (f"; approved {n['approved']}" if n.get("approved") else ""))
            if n.get("read from a photo"):
                print(f"  sizes read from a photo, without a row in the book: {len(n['read from a photo'])} parts ({some(n['read from a photo'])})")
            if n.get("photos"):
                print(f"  compared with: {some(n['photos'], 10)}; outline measured: {n['measured'][0]}, only looked at: {n['measured'][1]}")
            print(f"  sizes that make the shape: {n.get('shapes', 0)}, of which measured by no script: {len(n.get('by eye', []))}" + (f" ({some(n['by eye'])})" if n.get("by eye") else ""))
            print(f"  parts: {n['parts']}, never compared with a photo: {n['never compared']}" + (f"; the rest on {n['pictures']} pictures" if n.get("pictures") else "") + f"; shapes from own code or files: {n.get('own shapes', '?')}")
            for k, v in sorted(n["waived"].items(), key=lambda w: -w[1])[:5]:
                print(f"  waived {v} times: {k[:140]}")
            if len(n["waived"]) > 5:
                print(f"  and {len(n['waived']) - 5} other reasons to waive a rule")
            if n.get("lopsided nodes"):
                print(f"  shapes waived as lopsided or torn, by the word of the builder: {some(n['lopsided nodes'])}")
            if n.get("adjustable"):
                print(f"  adjustable parts: {n['adjustable']}")
            for t in n.get("figures", []):
                print(f"  people and animals: {t.partition(' ')[2].strip()}")
            for t in n.get("typed", []):
                print(f"  {t}")
            if n.get("by user"):
                print(f"  sizes measured by the user: {len(n['by user'])} ({some(n['by user'])})")
            if n.get("sharp"):
                print(f"  parts with razor-sharp edges, by the word of the builder: {len(n['sharp'])} ({some(n['sharp'])})")
            for k, t in (("open shells", "open shells, not judged on what lies inside"), ("two-sided", "parts called two-sided"), ("by hand", "rows judged by hand")):
                if n.get(k):
                    print(f"  {n[k]} {t}")
            if n.get("sections"):
                print(f"  sections measured: {n['sections'][0]}, accepted without: {n['sections'][-1]}")
            if n.get("blind"):
                print(f"  blind test: {n['blind']} details, grave differences found on the way: {n.get('grave', 0)}, still seen through after three rounds: {len(n.get('still seen', []))}" + (f" ({some(n['still seen'], 4)})" if n.get("still seen") else ""))
            if n.get("clouds"):
                print(f"  laid on measured points: {n['clouds']}")
            if e.get("settings"):
                print(f"  built with: {', '.join(e['settings'])}")
            for l in n.get("bought", []):
                print("  bought parts, " + l)
            if n.get("lopsided"):
                print("  outlines that are not symmetrical, by the words of the builder: " + some(n["lopsided"], 5))
            if n.get("words"):
                print("  words of the user in the book: " + "; ".join(f'"{w.strip()[:60]}"' for w in n["words"][:8]) + (f" and {len(n['words']) - 8} more" if len(n["words"]) > 8 else ""))
        elif e.get("measured"):
            print(f"  {e['measured']}")
        if e.get("tools"):
            print(f"  scripts of the skill were changed: {', '.join(e['tools'])}")
    for t in d.get("_history", []):
        print(f"  {t}")
    strange = [f for f in sorted(os.listdir(base)) if f.endswith((".blend", ".glb", ".gltf", ".fbx")) and not f.startswith(DRAFT) and f not in d]
    if strange:
        print(f"  never went through the gate: {', '.join(strange[:8])}")
    print("```")
    return int(bad)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("model", help="DRAFT_name.blend, or  report"); ap.add_argument("folder", nargs="?", default=".")
    ap.add_argument("--brief"); ap.add_argument("--blender", default="blender"); ap.add_argument("--form", action="store_true")
    ap.add_argument("--merged", action="store_true"); ap.add_argument("--max-tris"); ap.add_argument("--low")
    a = ap.parse_args()
    if a.model == "report":
        return report(a.folder)
    if not os.path.exists(a.model):
        sys.exit(f"{a.model} does not exist")
    g, name = Gate(a, a.model), os.path.basename(a.model)
    base = os.path.dirname(g.model)
    if a.form:      # an export often lies in a folder below the model
        up = base
        for _ in range(3):
            if os.path.exists(os.path.join(up, "gates.json")):
                base, name = up, seen_from(g.model, up)
                break
            up = os.path.dirname(up)
    log = os.path.join(base, "gates.json")
    d = read_json(log) if os.path.exists(log) else {}
    entry = {"date": datetime.date.today().isoformat(), "tools": tools()}
    if a.form:
        whole = [n for n, e in d.items() if not n.startswith("_") and e.get("size") and "PASSED" in verdict(e) and not stale(base, n, e, d)]
        if not whole:
            sys.exit("--form is for another form of a model that passed, and none has passed (or it changed since). First the model itself")
        real = os.path.join(os.path.dirname(name), final_name(os.path.basename(name))).replace(os.sep, "/")
        if real in whole:
            sys.exit(f"{real} is the model that passed. --form is for another file: an export, an LOD")
        rec = os.path.splitext(g.model)[0] + ".built.json"
        if name.endswith(".blend") and not os.path.exists(rec):
            entry["note"] = "not made by build_scene.py"
        g.folder = os.path.dirname(os.path.join(base, d[whole[0]]["book"]))
        ok, lines = g.call("verify_model.py", os.path.join(base, d[whole[0]]["book"]), *(["--merged"] if a.merged else []), *(["--max-tris", a.max_tris] if a.max_tris else []), *(["--low", a.low] if a.low else []), blend=g.model)
        g.done = {"model": {"result": "PASSED" if ok else "FAILED", "why": "" if ok else lines[0], "count": 0 if ok else len(lines)}}
        for l in ([] if ok else lines[:12]):
            print("    " + l)
        entry |= {"form_of": whole[0], "of": d[whole[0]]["sha1"], "measured": next((l for l in g.last if l.startswith("RESULT")), "")[7:] + (f"; {entry['note']}" if "note" in entry else ""), "absent": sum(l.startswith("OPEN") for l in g.last)}
    else:
        if not name.endswith(".blend"):
            sys.exit("the gates measure a .blend. For an export, add --form")
        g.load()
        g.size, skips = brief(a.brief or g.beside("brief.md"))
        size = g.size
        wanted, have = SIZES[size], os.path.exists(g.beside("clouds.csv"))
        if have or size != "S" and os.path.exists(g.beside("sources.md")) and any((s["kind"] or ("",))[0] == "scan" and not s["locked"] for s in read_sources(g.beside("sources.md"))[0].values()):
            wanted += ("scan",)
        if any(figure_kind(i, v.get("tags") or []) or v.get("figure") and "thing" not in (v.get("tags") or []) for i, v in g.rec["nodes"].items()):
            wanted += ("figures",)
        if design(a.brief or g.beside("brief.md")):
            wanted += ("design",)
        g.run(wanted, skips)
        entry |= {"size": size, "numbers": g.numbers, "book": g.rec["book"], "inputs": {**g.rec["inputs"]}, "settings": g.rec["settings"]}
        for f in [a.brief or g.beside("brief.md"), g.beside("measurements.approved.csv"), g.beside("parts.csv"), g.beside("parts.approved.csv"), g.beside("checked.csv"), g.beside("poses.csv"), g.beside("blind_log.json"), *g.clouds(), *(g.beside(p) for p in {r["image"] for r in g.marks if r["id"] in g.good})]:
            if os.path.exists(f):
                entry["inputs"][seen_from(f, base)] = digest(f)
        history(d, g, size)
    entry["gates"] = g.done
    failed = [k for k, r in g.done.items() if r["result"] == "FAILED"]
    real = os.path.join(os.path.dirname(name), final_name(os.path.basename(name))).replace(os.sep, "/")
    twin = os.path.join(os.path.dirname(name), DRAFT + os.path.basename(real)).replace(os.sep, "/")
    if not failed and real != name:
        shutil.copyfile(g.model, os.path.join(base, real))
    elif failed and real != name and os.path.exists(os.path.join(base, real)) and real in d:
        print(f"{real} is still the version that passed on {d[real]['date']}")
    entry["sha1"] = digest(g.model)
    d.pop(name, None)
    d[name if failed else real] = entry
    if not failed:
        d.pop(twin, None)
    with open(log, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    print(f"RESULT {name}: {verdict(entry)}" + ("" if failed else f"; it is now {real}") + (f". Scripts of the skill were changed: {', '.join(entry['tools'])}" if entry["tools"] else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
