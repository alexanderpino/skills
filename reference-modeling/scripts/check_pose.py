#!/usr/bin/env python3
"""Do the people and animals in the scene sit, stand and look like living ones?

blender -b DRAFT_model.blend --python-exit-code 3 -P check_pose.py -- poses.csv sources.md
python check_pose.py -- poses.csv sources.md --blend DRAFT_model.blend            (with the bpy package)
A figure is a node with tag person or animal, or a name that ends so (Driver, YoungPilot, Cow.003); tag thing for a car called Beetle.
poses.csv, a row per figure or pattern (Cow*):
  figure,doing,seen_in,ways,contacts,shows,comfort,looks_at,face,state,note
  doing      person: who; what and where; since when or how hard; what acts on the body (bend, wind, cold, sun, slope, load) or nothing:
             a father of 45 on his way to the holiday; drives on an empty motorway; in his seventh hour; low sun from the left: face
             (what one sees of it: a feature that also stands under shows, or face)
             A racing driver in his third lap sits otherwise. Animal: what it does, at which moment
  seen_in    two or more photos (or frames of film) of somebody doing just that, from two sides:  p11 side; p12 front
  ways       person: how else do people do this? two or more, each with its photo:  one hand on top, elbow on the door (p11); 9 and 3 (p14)
             The one in doing is chosen from these, and fits who it is and what the original shows
             an activity nobody photographed? The nearest one, and say so in doing
  contacts   Hand.L>SteeringWheel grip; Hand.R>own Thigh.R rest; Hips>Seat soft; Foot.R>Accelerator
             Hand, Elbow, Hips, Back, Knee, Foot, Head, a bone, or an object of the figure > what it touches; own: on itself; soft gives way (60 mm; soft 90 for a bed). A hand says how: grip (closed around it),
             rest (lies on it) or touch (a finger on a button). More than 60 mm soft: note soft: <what, by which source>. Person: both hands and both feet, or  Hand.R free: hangs, half open
             In water or tall grass: Hips>Water in
  shows      person: four or more different things the photos show, about three parts of the body or more, measured on the figure:
             Hand.L above Hand.R; Hand.L level Hand.R; Elbow.L away; Elbow.R near; Elbow.L bent; Knee.R straight; Wrist.L straight
             Back round; Back straight; Torso back; Torso forward; Torso upright; Head turned; Head tilted
             Foot.L ahead Foot.R; Hand.R behind Hip.R; Chest turned; Chest leans L; Neck forward; Shoulder.R below Shoulder.L; Hip.R above Hip.L
             (above, below, level, ahead, behind: 40 mm, shoulders 12, hips 8; away, near: upper arm more or less than 20 degrees sideways from the body;
              straight: under 25 degrees; back round: 20 degrees or more rounder than standing, 8 for who stands;
              torso back or forward: 10; head turned: 10, tilted: 5; chest turned against the hips: 5; neck forward: 20)
  comfort    person who stays so for longer: what people were found to choose here, from a study, standard or maker, with its source:
             torso 20-30; trunk-thigh 90-115; knee 99-138; elbow 86-164; shoulder 19-75 (s7)     degrees as such studies give them:
             inner angles, 180 is straight; torso from upright; shoulder between upper arm and trunk.  Or  none: <where searched, which words>
  looks_at   an object, or  nothing: <why>
  face       what the photos show: eyes on the road, lips closed, no smile; or  hidden: <helmet, back to the camera>. Animals: ears, mouth
  state      still, or moving (then its weight need not lie above its feet)
  note       scan: <source> (a scanned person without a skeleton)
             carries: <object> <kg> kg (weight leans the other way)     weighs: <kg> kg (else 75: a child, an animal with a load)
             upright: <why> (a soldier at attention)     mirrored: <why> (racing grip)     alike: <why> (a parade)     joint: <which: why> (Hip.L: a gymnast; frees that joint alone)
Measured on the posed mesh:
  contacts touch: gap at most 8 mm, no deeper than 10 mm, 60 when soft; nothing else runs through the figure
  a grip is closed: palm on it, and the ends of three fingers or more, without the thumb, around it; tips alone are a claw
  person: elbows, knees and hips within what people can bend, knees not backwards, not all joints straight, left and right not each
          other's mirror image, both arms neither, fingers never stiff, weight above the feet, the face toward what it looks at and
          the eyes on it
  back:   three pieces or more, no plank, no zigzag, not hollow in a seat; whoever sits down gets a rounder back than he has standing
          (asked: 9 degrees, as with a lumbar support; most seats give 30 and more); shoulders and hips not square to each other
  two people do not wear the same face
  groups: no pose more often than once in 12, not all facing one way
The skeleton is read by body.py: Rigify, MakeHuman or MPFB, Mixamo, game mannequins, and names like UpperArm.L. Its rest pose must be
the standing one it came with; do not apply the pose as rest pose. Exit 1 on FAIL.
"""
import argparse, fnmatch, math, os, re, sys

import bpy
import bmesh
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import convex_hull_2d

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from body import Body, angle, part, side
from common import blocked, cli_args, copies, figure_kind, is_picture, is_render, read_csv, read_json, read_sources, refs, told

COLS = ["figure", "doing", "seen_in", "contacts", "looks_at", "face", "state"]
VIEWS = {"side", "left", "right", "front", "back", "behind", "above", "top", "below", "threequarter"}
BODY = re.compile(r"^(?:(Back) (round|straight)|(Torso) (back|forward|upright)|(Head) (turned|tilted)|(Chest) (turned)|(Neck) (forward)|(Chest) (leans [LR]))$")
SHOWN = re.compile(r"^([A-Za-z]+(?:\.[LR])?)\s+(above|below|level|ahead|behind|away|near|bent|straight)(?:\s+([A-Za-z]+(?:\.[LR])?))?$")
RANGE = re.compile(r"(torso|trunk-thigh|knee|elbow|shoulder)\s+(\d+)\s*(?:-|to)\s*(\d+)", re.I)
HELD = re.compile(r"wheel|lever|handle|rail|yoke|stick|handlebar|throttle|grip|knob", re.I)
LIMIT = {"elbow": 150, "knee": 161, "hip": 134}      # why: the larger mean of women and men of 20 to 44, CDC Normal Joint Range of Motion Study; knee: young men on their heels, PMC8961915
SLACK = 6      # why: degrees; people differ, and bones of a rig are not the axes of a joint
SOFT, GAP, HARD, FLESH = .06, .008, .01, .028      # why: metres; what a cushion gives, what the eye takes for touching, skin and cloth
ALIAS = {"hand": ("hand",), "foot": ("foot",), "hips": ("pelvis", "thigh"), "hip": ("pelvis", "thigh"), "back": ("spine",), "chest": ("spine",), "head": ("head",), "neck": ("neck",),
         "thigh": ("thigh",), "shin": ("shin",), "forearm": ("forearm",), "upperarm": ("upperarm",), "shoulder": ("clavicle", "upperarm")}


class Figure:
    def __init__(self, name, kind, below, dg, seat=None):
        self.name, self.kind, self.dg = name, kind, dg
        hidden = not any(bpy.data.objects[i].type == "MESH" and not bpy.data.objects[i].hide_render for i in below if i in bpy.data.objects) if seat else False
        self.objects = [bpy.data.objects[i] for i in below if i in bpy.data.objects]
        self.objects += [c for o in self.objects for c in o.children_recursive if c not in self.objects]
        self.objects = list(dict.fromkeys(self.objects))
        rigs = [o for o in self.objects if o.type == "ARMATURE"] + [m.object for o in self.objects for m in o.modifiers if m.type == "ARMATURE" and m.object]
        self.rig = max(rigs, key=lambda o: len(o.data.bones), default=None)
        first = next((o for o in self.objects if o.type == "MESH"), None)
        shift = seat @ first.matrix_world.inverted() if hidden and first else Matrix()      # a hidden source is judged where its first copy stands
        self.body = Body(self.rig, kind == "animal", shift) if self.rig else None
        self.bound = not self.rig
        self.armless = {}
        self.points, self.area, self.faces, self.trees = [], [], [], []      # (place, bone it belongs to, object); (middle, area); corners into points
        for o in self.objects:
            if o.type != "MESH" or o.hide_render and not hidden:
                continue
            self.bound |= o.parent_type == "BONE" or any(m.type == "ARMATURE" and m.object == self.rig and m.show_render for m in o.modifiers)
            ev = o.evaluated_get(dg); me = ev.to_mesh(); at = len(self.points)
            M = shift @ ev.matrix_world
            own = [g.name for g in o.vertex_groups]
            know = {i for i, n in enumerate(own) if self.rig and n in self.rig.data.bones}
            for v in me.vertices:
                g = max((g for g in v.groups if g.group in know), key=lambda g: g.weight, default=None)
                self.points.append((M @ v.co, own[g.group] if g else o.parent_bone or o.name, o.name))
            for p in me.polygons:
                self.area.append((M @ p.center, p.area))
                self.faces.append([at + i for i in (p.vertices if M.determinant() > 0 else reversed(p.vertices))])
            self.trees.append(BVHTree.FromPolygons([p for p, *_ in self.points[at:]], [[i - at for i in f] for f in self.faces if f[0] >= at]))
            ev.to_mesh_clear()

    def within(self, p):
        """How deep a point lies in this body, 0 outside."""
        return max((t.find_nearest(p)[3] for t in self.trees if inside(t, p)), default=0)

    def owners(self, name):
        """Names of bones that a word in poses.csv stands for."""
        word, s = re.sub(r"[^a-z]", "", name.partition(".")[0].lower()), side(name)
        if self.body and word in ALIAS:
            some = set()
            for k in ALIAS[word]:
                for t in ({s} if s else {"", "L", "R"}):
                    some |= self.body.skin_of(k, t)
            if some:
                return some
        if self.rig and name in self.rig.data.bones:
            k = self.body.kind.get(name)
            deep = k in (None, "hand", "foot", "head", "finger")      # the hips do not stand for the whole body that hangs from them
            return {name, *((b.name for b in self.rig.data.bones[name].children_recursive) if deep and k else ())}
        return set()

    def region(self, name):
        word, s = name.partition(".")[0].lower(), side(name)
        if self.body and word in ("elbow", "knee", "wrist") and (at := self.body.joint(word, s)) is not None:
            return [p for p, g, o in self.points if (p - at).length < .09]      # why: metres, half a joint
        some = self.owners(name)
        if word == "hips" and self.kind == "person":      # what one sits on: not the thigh further on
            at = [j for s in "LR" if (j := self.body.joint("hip", s)) is not None]
            near = [p for p, g, o in self.points if g in some and min((p - j).length for j in at) < .115 * self.body.tall * self.body.scale]
            if near:
                return near
        if some:
            return [p for p, g, o in self.points if g in some]
        return [p for p, g, o in self.points if fnmatch.fnmatchcase(o, name)] or ([p for p, g, o in self.points] if name == self.name else [])

    def skin(self, name):
        some = self.owners(name)
        word = name.partition(".")[0].lower()
        if self.body and word in ("elbow", "knee", "wrist") and (at := self.body.joint(word, side(name))) is not None:
            fs = [f for f in self.faces if all((self.points[i][0] - at).length < .1 for i in f)]
            return BVHTree.FromPolygons([p for p, *_ in self.points], fs) if fs else None
        fs = [f for f in self.faces if all(self.points[i][1] in some for i in f)]
        return BVHTree.FromPolygons([p for p, *_ in self.points], fs) if fs else None

    def without_arm(self, s):
        """The skin of the whole figure but one arm."""
        if s not in self.armless:
            arm = {n for k in ("upperarm", "forearm", "hand", "finger") for n in self.body.bones.get((k, s), [])}
            rest = [t for t in self.faces if not any(self.points[i][1] in arm for i in t)]
            self.armless[s] = BVHTree.FromPolygons([p for p, *_ in self.points], rest) if rest else None
        return self.armless[s]

    def signature(self):
        """Directions of the bones that make the pose, each seen from the figure itself."""
        if not self.rig:
            return None
        b = self.body
        w, up_ = b.across("hip"), b.way("spine")
        if w is None or up_ is None:
            return {p.name: (p.tail - p.head).normalized() for p in self.rig.pose.bones if p.length > 1e-6 and b.kind.get(p.name) not in (None, "finger", "eye")}
        w = w.normalized(); x = up_.cross(w).normalized()
        see = Matrix((w, x, w.cross(x)))      # from its own hips, wherever they stand and whichever way they face
        return {n: (see @ (b.now[n][1] - b.now[n][0])).normalized() for n, k in b.kind.items() if k not in ("finger", "eye")}


WAYS = [Vector(v).normalized() for v in ((.577, .211, .789), (-.31, .87, .39), (.12, -.44, .89))]


def inside(t, p):
    """An odd number of walls on the way out, for two of three directions."""
    votes = 0
    for w in WAYS:
        n, q = 0, p
        while n < 60:
            hit, _, _, d = t.ray_cast(q, w)
            if hit is None:
                break
            n, q = n + 1, hit + w * 1e-5
        votes += n % 2
    return votes > 1


class Copy:
    """One instance of a collection, a scatter or a node tree, as an object to run into."""
    parent, type = None, "MESH"

    def __init__(self, name, matrix, points, faces):
        self.name, self.key, self.matrix_world, self.points, self.faces = name, f"{name} {tuple(matrix.translation)}", matrix, points, faces
        self.bound_box = [Vector([g(p[k] for p in points) for k, g in enumerate(q)]) for q in ((min, min, min), (max, min, min), (min, max, min), (min, min, max), (max, max, min), (max, min, max), (min, max, max), (max, max, max))]


def corners(o):
    return list(o.bound_box) if isinstance(o, Copy) else [o.matrix_world @ Vector(c) for c in o.bound_box]


def copies_near(dg, figures, known):
    """Instances that come near a figure and are not a figure themselves."""
    boxes = [[Vector([g(p[k] for p, *_ in f.points) for k in range(3)]) for g in (min, max)] for f in figures if f.points]
    out = []
    for i in dg.object_instances:
        o = i.object
        if not i.is_instance or o.type != "MESH" or not i.show_self or o.original in known or not shown(o.original, True):
            continue
        M = i.matrix_world.copy()
        box = [M @ Vector(c) for c in o.bound_box]
        if not any(all(min(c[k] for c in box) < hi[k] + .02 and max(c[k] for c in box) > lo[k] - .02 for k in range(3)) for lo, hi in boxes):
            continue
        me = o.data
        out.append(Copy(o.original.name, M, [M @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons]))
    return out


class Things:
    """Trees of what stands around, made once."""

    def __init__(self, dg):
        self.dg, self.trees, self.tris = dg, {}, {}

    def tree(self, o):
        name = getattr(o, "key", None) or o.name
        if name not in self.trees:
            bm = bmesh.new()
            if isinstance(o, Copy):
                vs = [bm.verts.new(p) for p in o.points]
                for f in o.faces:
                    if len(set(f)) > 2:
                        try:
                            bm.faces.new([vs[i] for i in f])
                        except ValueError:      # the same face twice
                            pass
            else:
                ev = o.evaluated_get(self.dg)
                bm.from_mesh(ev.to_mesh()); ev.to_mesh_clear(); bm.transform(ev.matrix_world)
            if o.matrix_world.determinant() < 0:
                bmesh.ops.reverse_faces(bm, faces=bm.faces)      # a mirror turns its skin inside out
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)      # an imported cube has 24 corners and would count as open
            bmesh.ops.triangulate(bm, faces=bm.faces)
            self.tris[name] = [[v.co.copy() for v in f.verts] for f in bm.faces]
            self.trees[name] = (BVHTree.FromBMesh(bm) if bm.faces else None, all(e.is_manifold for e in bm.edges))
            bm.free()
        return self.trees[name]

    def depth(self, o, p):
        """Positive inside, negative outside, in metres."""
        t, shut = self.tree(o)
        if t is None:
            return -1e9
        at, normal, _, d = t.find_nearest(p)
        return d if shut and d > 1e-6 and (p - at).dot(normal) < 0 and inside(t, p) else -d

    def through(self, o, f, near=()):
        """How deep the surface of an object lies in a body: also for thin things and open ones, which nothing can lie inside of."""
        t, _ = self.tree(o)
        if t is None:
            return 0
        hit = {i for b in f.trees for i, _ in t.overlap(b)}
        lo, hi = (Vector([g(p[k] for p, *_ in f.points) for k in range(3)]) for g in (min, max))
        if near:      # only where they touch: a hand on the cushion says nothing about the hips
            lo, hi = (Vector([g(p[k] for p in near) + e for k in range(3)]) for g, e in ((min, -.02), (max, .02)))
        worst, spots = 0.0, []
        for i in list(hit)[:3000]:
            a, b, c = self.tris[getattr(o, "key", None) or o.name][i]
            n = max(2, min(200, int(max((b - a).length, (c - a).length, (c - b).length) / .02)))      # why: metres between the places that are tried
            for j in range(n + 1):
                for k in {0, (n - j) // 2, n - j}:
                    p = a + (b - a) * (j / n) + (c - a) * (k / n)
                    if all(lo[x] < p[x] < hi[x] for x in range(3)):
                        spots.append(p)
        for p in thin(spots, 600):
            worst = max(worst, f.within(p))
        return worst


def thin(pts, n=1500):
    return pts[::max(1, len(pts) // n)]


def back(f, note, bad):
    """The back of one person."""
    b = f.body
    if re.search(r"upright:\s*\S", note, re.I):
        return
    n, now = len(b.segments()), b.pitch()
    if n < 3:
        bad(f"its back has {n} bone{'' if n == 1 else 's'}, so it cannot bend: a doll. Give it three or more, from the pelvis to the neck")
        return
    if now:
        curve = sum(abs(q - p) for p, q in zip(now, now[1:]))
        sat = [180 - angle(b.way("spine"), t) for s_ in "LR" if (t := b.way("thigh", s_))]
        if curve < (10 if sat and min(sat) > 50 else 4) and abs(b.bent() or 0) < 9:
            bad(f"its back is a plank, bent {curve:.0f} degrees over its whole length. Nobody sits or stands so. See the back in people-and-poses.md")
        s = b.sway(); d = [q - p for p, q in zip(s, s[1:])]
        if sum(map(abs, d)) - abs(sum(d)) > 24:
            bad(f"its back zigzags to the side, {', '.join(f'{x:.0f}' for x in s)} degrees from below: one curve, or an S at most")
        sits = [180 - angle(b.way("spine"), t) for s_ in "LR" if (t := b.way("thigh", s_))]
        rest = [180 - angle(b.way("spine", "", True), t) for s_ in "LR" if (t := b.way("thigh", s_, True))]
        more = b.bent()
        loose = re.search(r"joint:[^;]*\b(back|neck)", note, re.I)
        was = b.pitch(True)
        steps = [(q - p) - (q0 - p0) for p, q, p0, q0 in zip(now, now[1:], was, was[1:])]
        if not loose and steps and max(map(abs, steps)) > max(38, 110 / n):
            bad(f"its back has a kink: {max(steps, key=abs):.0f} degrees between two pieces that lie one above the other. A curve is shared by all of them")
        elif not loose and len(steps) > 1 and sum(map(abs, steps)) - abs(sum(steps)) > 36:
            bad(f"its back goes back and forth, {', '.join(f'{x:.0f}' for x in steps)} degrees from below compared with standing. One curve, or one that turns once at the neck")
        if more is not None and (more > 95 or more < -45) and not loose:
            bad(f"its back is bent {abs(more):.0f} degrees {'forward' if more > 0 else 'backward'} from standing: more than a spine can")
        if sits and min(sits) > 50:
            if rest and max(rest) < 30 and more is not None:
                if more < 9:
                    bad(f"it sits with the back it stands with: between pelvis and chest only {more:.0f} degrees rounder than in the rest pose, so only the hips were bent. People get some 10 degrees rounder in a seat with lumbar support, 30 on an upright chair, 45 on a stool: "
                        f"roll the pelvis back and let the chest come forward over it")
            elif now[-1] - now[0] < 5:
                bad(f"its back is hollow while it sits: the chest leans {now[0] - now[-1]:.0f} degrees further back than the pelvis. In a seat the pelvis rolls back and the back gets round")
    wide, low = b.across("shoulder"), b.across("hip")
    if wide and low and angle(wide, low) < 3 and b.way("spine").z > .5 and not re.search(r"mirrored:\s*\S", note, re.I):
        bad("shoulders and hips are square to each other, as on a shop dummy. One shoulder lower or further forward, the chest a little turned, one hip higher: which of these do the photos show?")


def person(f, note, bad, say):
    """Joints of one person."""
    b = f.body
    lost = [f"{k}.{s}" for k in ("upperarm", "forearm", "thigh", "shin") for s in "LR" if b.way(k, s) is None]
    if lost or b.way("spine") is None:
        bad(f"bones not found: {', '.join(lost or ['spine'])}. Name them so, with L and R, and the joints can be measured")
        return False
    bend, up = {}, b.way("spine")
    for s in "LR":
        bend["elbow", s] = angle(b.way("upperarm", s), b.way("forearm", s))
        bend["knee", s] = angle(b.way("thigh", s), b.way("shin", s))
        bend["hip", s] = 180 - angle(up, b.way("thigh", s))
        bend["shoulder", s] = 180 - angle(up, b.way("upperarm", s))
        toe, shin = b.way("foot", s), b.way("shin", s)
        if toe and bend["knee", s] > 10 and b.way("thigh", s).cross(shin).normalized().dot(shin.cross(toe).normalized()) > .3 and angle(shin, toe) > 40:      # knee and ankle turn opposite ways
            bad(f"knee {s} bends the wrong way: the shin folds forward, to where the toes point")
    if b.mirrored:
        bad("its skeleton is mirrored by a negative scale: left is right, and nothing can be measured or exported. Pose the other side instead")
        return False
    free = lambda what: bool(re.search(rf"joint:[^;]*\b{what}", note, re.I))      # only the joint that the note names
    supple = re.search(r"\bsupple:[^;]*\bp\d+", note, re.I)      # loose ligaments, seen on a photo: a dancer, Down syndrome, many children
    for (j, s), a in bend.items():
        most = LIMIT.get(j, 999) + (15 if supple else 0) + (max(0, b.bent() or 0) if j == "hip" else 0)      # the lower back takes part when a knee comes to the chest
        if a > most + SLACK and not free(j):
            bad(f"{j} {s} is bent {a:.0f} degrees; people of 20 to 44 reach about {most:.0f} on average")
    for s in "LR":      # why: the muscles at the back of the thigh run over hip and knee both. With the knee straight healthy adults get their leg 40 to 85 degrees up (averages of studies, PMC3541198); 100 leaves a spread of 15
        if bend["knee", s] < 25 and (a := bend["hip", s] - max(0, b.bent() or 0)) > (130 if supple else 100) and not free("hip"):
            bad(f"leg {s} is straight and stands {a:.0f} degrees from the trunk: the muscles behind the thigh do not let it. Bend the knee, or lean the trunk back. A dancer? note: joint: Hip.{s} (a dancer, p3)")
    for limb, k, s in [(l, k, s) for l, k in (("elbow", ("upperarm", "forearm")), ("knee", ("thigh", "shin"))) for s in "LR"]:
        axis = b.hinge0(limb, s)
        if limb == "elbow" and axis and bend[limb, s] > 25 and not free(limb) and (b.turn[b.first(k[0], s)] @ axis).dot(b.way(k[0], s).cross(b.way(k[1], s)).normalized()) < -.3:
            bad(f"{limb} {s} bends the wrong way for its upper arm: turn the arm about its own length until the hinge fits, or the elbow is broken")
        if limb == "elbow" and (h := b.way("hand", s)) and (w := angle(b.way("forearm", s), h)) > 70 and not free("wrist"):
            bad(f"wrist {s} is folded {w:.0f} degrees; that is about all a wrist does, and nobody holds it so. note: joint: Wrist (<why>), when the photos show it")
    turn, tilt, chest, _ = turned(b)
    for s in "LR":
        if (a := b.forearm_turn(s)) is not None and abs(a) > 100 and not free("forearm"):
            bad(f"forearm {s} is wrung {abs(a):.0f} degrees with the palm {'down' if a > 0 else 'up'}; it turns about 77 to 91 either way. Turn the whole arm from the shoulder, elbow out or in")
        if (a := b.ankle_roll(s)) is not None and a > 45 and not free("ankle"):
            bad(f"foot {s} is rolled {a:.0f} degrees aside on its shin; an ankle does 20 to 35")
        k, g = b.first("shin", s), b.first("foot", s)
        if k and g and b.front0():
            shin = b.way("shin", s)
            v, w = (x - shin * x.dot(shin) for x in (b.turn[k] @ b.front0(), b.turn[g] @ b.front0()))
            if v.length > .3 and w.length > .3 and (a := angle(v, w)) > 50 and not free("ankle"):
                bad(f"foot {s} is turned {a:.0f} degrees on its shin; the toes follow the knee within about 30")
        t_, w0 = b.first("thigh", s), b.across("hip", True)
        if k and t_ and w0:
            aside = abs(angle(b.way("shin", s), b.turn[t_] @ w0) - angle(b.way("shin", s, True), w0))
            if aside > 25 and not free("knee"):
                bad(f"knee {s} is bent {aside:.0f} degrees sideways: it is a hinge. Turn the thigh about its length")
        behind = b.way("upperarm", s).dot(-(b.turn[b.segments()[-1]] @ b.front0())) if b.front0() else 0
        if behind > math.sin(math.radians(68)) and not free("shoulder"):
            bad(f"upper arm {s} stands {math.degrees(math.asin(min(1, behind))):.0f} degrees behind the back; a shoulder does about 60")
        root = b.segments()[0]
        if t_ and abs(a := twist(b, root, t_, b.way("thigh", s, True))) > (150 if min(bend["hip", s], bend["knee", s]) > 50 else 75) and not free("hip"):      # why: folded up, a thigh that is also spread turns further by this measure
            bad(f"the whole leg {s} is turned {abs(a):.0f} degrees about its length in the hip; a hip does about 45. Where does the knee point?")
        if b.front0():
            back_ = -math.degrees(math.asin(max(-1, min(1, b.way("thigh", s).dot((b.turn[root] @ b.front0()).normalized())))))
            if back_ > 45 and not free("hip"):
                bad(f"leg {s} stands {back_:.0f} degrees behind the pelvis; a hip does about 20 to 30")
        u_ = b.first("upperarm", s)
        if u_ and abs(a := twist(b, b.segments()[-1], u_, b.way("upperarm", s, True))) > 140 and not free("shoulder"):
            bad(f"upper arm {s} is turned {abs(a):.0f} degrees about its length in the shoulder")
        c = b.first("clavicle", s)
        w = b.across("shoulder", True)
        if c and w:
            chest_ = b.segments()[-1]
            out = (w * (1 if s == "R" else -1)).normalized()
            lift = angle(b.turn[c] @ out, b.turn[chest_] @ b._up()) - angle(out, b._up())
            if lift < -35 and not free("shoulder"):
                bad(f"shoulder {s} is pulled up {-lift:.0f} degrees, to the ear")
    head = b.first("head")
    if head and b.front0() and not free("neck"):
        up_, chest_ = b.turn[head] @ b._up(), b.turn[b.segments()[-1]]
        ahead, side_ = chest_ @ b.front0(), chest_ @ b._up().cross(b.front0())
        nod, aside = math.degrees(math.atan2(up_.dot(ahead), up_.dot(chest_ @ b._up()))), 90 - angle(up_, side_)
        if nod < -70 or nod > 75:
            bad(f"the head is {'thrown back' if nod < 0 else 'bent forward'} {abs(nod):.0f} degrees on the chest: more than a neck does")
        if abs(aside) > 50:
            bad(f"the head hangs {abs(aside):.0f} degrees to one side: a neck does about 45")
    chain = (b.bones.get(("neck", "")) or []) + ([head] if head else [])
    if chain and b.front0() and not free("neck"):
        side_, up0 = b.across("shoulder", True).normalized(), b._up()
        nod_ = lambda n_: math.degrees(math.atan2((b.turn[b.segments()[-1]].transposed() @ b.turn[n_] @ up0).dot(b.front0()), (b.turn[b.segments()[-1]].transposed() @ b.turn[n_] @ up0).dot(up0)))
        v = [0] + [nod_(n_) for n_ in chain]
        jumps = [q - p for p, q in zip(v, v[1:])]
        if sum(map(abs, jumps)) - abs(sum(jumps)) > 70:
            bad(f"neck and head are bent against each other, {', '.join(f'{x:.0f}' for x in jumps)} degrees: the head sticks out like a tortoise's")
    if turn is not None and turn > 85 and not free("neck"):
        bad(f"the head is turned {turn:.0f} degrees on the chest: a neck does about 80")
    if chest is not None and chest > 60 and not free("back"):
        bad(f"the chest is turned {chest:.0f} degrees on the hips: a back does about 45")
    if all(bend[j, s] < 5 for j in ("elbow", "knee") for s in "LR"):
        bad("elbows and knees are all straight: a doll. Relaxed joints are a little bent")
    if not re.search(r"mirrored:\s*\S", note, re.I):
        same = {j: abs(bend[j, "L"] - bend[j, "R"]) < 4 for j in ("elbow", "knee", "hip", "shoulder")}
        if all(same.values()) and not ((turn or 0) > 10 and (chest or 0) > 5):
            bad("left and right are each other's mirror image. Living bodies do not sit or stand so: one hand higher, one foot forward, weight on one side. On purpose? note: mirrored: <why>")
        elif not (told_hang := len(re.findall(r"hand\.[LR]\s+free[^;]*hang", CONTACTS.get(f.name, ""), re.I)) == 2) and all(abs(bend[j, "L"] - bend[j, "R"]) < 8 for j in ("elbow", "shoulder")) and (h := [b.joint("wrist", s) for s in "LR"]) and None not in h and abs(h[0].z - h[1].z) < .04 and max(bend["elbow", s] for s in "LR") > 25:
            bad("both arms are each other's mirror image, with the hands at one height. Few people hold them so for long. On the photos too? note: mirrored: <why>")
    if all(bend["hip", s] < 35 for s in "LR") and not re.search(r"(mirrored|upright):\s*\S", note, re.I) and b.way("spine").z > .8:      # somebody who stands
        ahead = Vector((0, 0, 1)).cross(b.across("hip")).normalized()
        gap = lambda j, d: abs((b.joint(j, "L") - b.joint(j, "R")).dot(d)) if None not in (b.joint(j, "L"), b.joint(j, "R")) else 0
        signs = {"one hip higher": gap("hip", Vector((0, 0, 1))) > .012, "one shoulder lower": gap("shoulder", Vector((0, 0, 1))) > .015, "one foot ahead": gap("ankle", ahead) > .06, "the head turned": (turn or 0) > 10,
                 "the elbows bent differently": abs(bend["elbow", "L"] - bend["elbow", "R"]) > 10, "one knee eased": abs(bend["knee", "L"] - bend["knee", "R"]) > 8, "the chest turned": (chest or 0) > 6, "leaning": abs(lean(b) or 0) > 8}
        if sum(signs.values()) < 2:
            bad(f"stands like a shop dummy: of {', '.join(signs)} it has {'only ' + next(k for k, v in signs.items() if v) if any(signs.values()) else 'nothing'}. Which do the photos show? A guard: note: upright: <why>")
    back(f, note, bad)
    return True


def turned(b):
    """(head turned on the chest, head tilted, chest turned against hips, neck forward) in degrees, or None."""
    up, w, low = Vector((0, 0, 1)), b.across("shoulder"), b.across("hip")
    head = b.first("head")
    face, axis = b.front(head) if head else None, b.way("head")
    spine, turn = b.way("spine"), None
    if face and w and spine:      # about the length of the back, over the whole circle
        flat = lambda v: v - spine * v.dot(spine)
        chest0 = flat(spine.cross(w))
        if flat(face).length > .2 and chest0.length > 1e-6:
            turn = angle(flat(face), chest0)
    tilt = abs(90 - angle(axis, w)) if axis and w else None
    chest = None
    if w and low:
        axis_ = b.way("spine")
        chest = angle(w - axis_ * w.dot(axis_), low - axis_ * low.dot(axis_))
    a, c = b.joint("nape"), b.now[head][0] if head else None
    ahead = up.cross(low).normalized() if low else None
    fore = math.degrees(math.atan2((c - a).dot(ahead), (c - a).z)) if ahead and c is not None and a is not None and (c - a).length > .01 else None
    return turn, tilt, chest, fore


def sideways(b):
    """Of the torso from upright: positive to the right."""
    up, w = b.way("spine"), b.across("hip")
    if up is None or w is None:
        return None
    w = Vector((w.x, w.y, 0))
    return math.degrees(math.atan2(up.dot(w.normalized()), up.z)) if w.length > 1e-6 else None


def lean(b):
    """Of the torso from upright: positive back."""
    up, low = b.way("spine"), b.across("hip")
    if up is None or low is None:
        return None
    return math.degrees(math.atan2(-up.dot(Vector((0, 0, 1)).cross(low).normalized()), up.z))


def comfortable(f, row, bad):
    """Joints against the ranges people were found to choose."""
    b, up = f.body, f.body.way("spine")
    for what, lo, hi in RANGE.findall(row.get("comfort", "")):
        what, lo, hi = what.lower(), float(lo), float(hi)
        for s in "LR" if what != "torso" else ("",):
            v = [b.way(k, s) for k in {"trunk-thigh": ("thigh",), "knee": ("thigh", "shin"), "elbow": ("upperarm", "forearm"), "shoulder": ("upperarm",)}.get(what, ())]
            if None in v or up is None:
                continue
            a = {"torso": lambda: abs(lean(b) or 0), "trunk-thigh": lambda: angle(up, v[0]), "knee": lambda: 180 - angle(*v), "elbow": lambda: 180 - angle(*v), "shoulder": lambda: angle(-up, v[0])}[what]()
            if not lo - 5 <= a <= hi + 5:      # why: degrees; two people measure an angle about so differently
                bad(f"{what}{' ' + s if s else ''} is {a:.0f} degrees; people were found to choose {lo:.0f} to {hi:.0f} here. Move the seat, or, when the photos do show it so, take this joint out of comfort and put it under shows")


def seen_so(f, row, bad):
    """The features read from the photos, on the figure."""
    b = f.body
    for t in [t.strip() for t in row.get("shows", "").split(";") if t.strip()]:
        if m := BODY.match(t):
            what, how = [g for g in m.groups() if g]
            p = b.pitch()
            turn, tilt, chest, fore = turned(b)
            standing = [180 - angle(b.way("spine", "", True), v) for s_ in "LR" if (v := b.way("thigh", s_, True))]      # a rest pose that sits already says nothing
            have = {"Back": (b.bent() if standing and max(standing) < 30 else p[-1] - p[0]) if len(p) > 1 else None, "Torso": lean(b), "Head": turn if how == "turned" else tilt, "Chest": sideways(b) if how.startswith("leans") else chest, "Neck": fore}[what]
            legs = [180 - angle(b.way("spine"), v) for s_ in "LR" if (v := b.way("thigh", s_))]
            least = 20 if legs and max(legs) > 50 else 8
            if have is None:
                bad(f"shows: {t!r} cannot be measured: bones of {what.lower()}, arms or legs are missing")
            elif not {"round": have >= least, "straight": abs(have) < least, "back": have > 10, "forward": have < -10 if what == "Torso" else have >= 20, "upright": abs(have) <= 10, "turned": have >= (5 if what == "Chest" else 10), "tilted": have >= 5, "leans L": have <= -5, "leans R": have >= 5}[how]:
                bad(f"the photos show {t}; here it is {abs(have):.0f} degrees" + ((" back" if have > 0 else " forward") if what == "Torso" else " hollow" if what == "Back" and have < 0 else ""))
            continue
        m = SHOWN.match(t)
        spot = lambda n: b.joint({"hand": "knuckles", "foot": "ankle", "head": "crown"}.get(n.partition(".")[0].lower(), n.partition(".")[0].lower()), side(n))
        try:
            a, c = spot(m[1]) if m else None, spot(m[3]) if m and m[3] else None
        except (KeyError, TypeError):
            a = c = None
        if a is None or m[2] in ("above", "below", "level", "ahead", "behind") and c is None:
            bad(f"shows: {t!r} cannot be measured. Write  Hand.L above Hand.R, Elbow.L away, Elbow.R near, Knee.L bent, Wrist.L straight, Back round, Head turned")
            continue
        s, k = side(m[1]), m[1].partition(".")[0].lower()
        if m[2] in ("ahead", "behind"):
            w = b.across("hip")
            far = (a - c).dot(Vector((0, 0, 1)).cross(w).normalized()) * 1000 if w else 0
            if (far < 40) if m[2] == "ahead" else (far > -40):
                bad(f"the photos show {t}; here {m[1]} is {abs(far):.0f} mm {'ahead' if far > 0 else 'behind'}")
        elif m[2] != "level" and m[2] in ("above", "below") and k != m[3].partition(".")[0].lower() and (r_ := [b.joint({"hand": "knuckles", "foot": "ankle", "head": "crown"}.get(n.partition(".")[0].lower(), n.partition(".")[0].lower()), side(n), True) for n in (m[1], m[3])]) and None not in r_ and ((r_[0] - r_[1]).dot(b._up()) * b.scale > .04) == (m[2] == "above") and k not in ("hand", "elbow") and m[3].partition(".")[0].lower() not in ("hand", "elbow"):
            bad(f"shows: {t!r} is true of everybody who stands, so it says nothing about this pose")
        elif m[2] in ("above", "below", "level"):
            up, least = (a.z - c.z) * 1000, {"shoulder": 12, "hip": 8}.get(k, 40)
            if not {"above": up > least, "below": up < -least, "level": abs(up) <= least}[m[2]]:
                bad(f"the photos show {t}; here {m[1]} is {abs(up):.0f} mm {'higher' if up > 0 else 'lower'}")
        elif m[2] in ("away", "near"):
            arm = b.way("upperarm", s)
            if k != "elbow" or arm is None:
                bad(f"shows: {t!r}: away and near are for elbows")
            else:
                out = b.across("shoulder").normalized() * (1 if s == "R" else -1)
                off = 90 - angle(arm, out)
                if (off > 20) != (m[2] == "away"):
                    bad(f"the photos show {t}; here the upper arm stands {off:.0f} degrees sideways from the body")
        else:
            two = {"elbow": ("upperarm", "forearm"), "knee": ("thigh", "shin"), "wrist": ("forearm", "hand")}.get(k)
            if not two or b.way(two[0], s) is None or b.way(two[1], s) is None:
                bad(f"shows: {t!r}: bent and straight are for elbow, knee and wrist")
            elif ((off := angle(b.way(two[0], s), b.way(two[1], s))) < 25) != (m[2] == "straight"):
                bad(f"the photos show {t}; here it is bent {off:.0f} degrees")


def fingers(f, s):
    """{finger: [bend of each joint]} of one hand, and the skin of the last two pieces of each finger but the thumb."""
    b, bend, skin = f.body, {}, {}
    chains, thumb = b.chains(s)
    for i, c in enumerate(chains):
        line = [b.now[n][0] for n in c] + [b.now[c[-1]][1]]
        ways = [q - p for p, q in zip(line, line[1:])]
        if (first := b.way("hand", s)) and i != thumb:
            ways = [first] + ways
        n, axis = b.turn[b.first("hand", s)] @ b.palm0(s) if i != thumb and b.palm0(s) else None, None
        if n:      # about the axis a finger closes on: backwards is negative
            axis = b.way("hand", s).cross(n).normalized()
        bend[c[0]] = [angle(p, q) if not axis or angle(p, q) < 10 or p.cross(q).normalized().dot(axis) > -.5 else -angle(p, q) for p, q in zip(ways, ways[1:])] or [0]
        if i != thumb:
            skin[c[0]] = [p for p, g, o in f.points if g in c[-2:]] if len(c) > 2 else [p for p, g, o in f.points if g == c[-1]]
    return bend, skin


def hand(f, s, how, goal, name, things, bad, say):
    """One hand on what it holds or lies on."""
    b = f.body
    bend, skin = fingers(f, s)
    palm = thin([p for p, g, o in f.points if g in b.bones.get(("hand", s), [])], 400)
    near = lambda ps, far=.012: bool(ps) and max(things.depth(o, p) for o in goal for p in thin(ps, 200)) > -far      # why: 12 mm, skin and play
    if how == "touch" and HELD.search(name):
        bad(f"hand {s} only touches {name}. Something to hold is held (grip) or leaned on (rest)")
    if how in ("grip", "rest") and palm and not near(palm, .015):
        bad(f"hand {s} {'holds' if how == 'grip' else 'lies on'} {name} with its finger tips: a claw. The palm lies against it" + (", and the fingers close around it" if how == "grip" else ""))
    elif how == "grip" and len(skin) >= 3 and (n := sum(near(p) for p in skin.values())) < 3:
        bad(f"an open hand: only {n} fingers of hand {s} close around {name}. The last two pieces of three fingers lie against what is held")
    if not bend:
        say(f"hand {s} has no finger bones: do its fingers lie as on the photo?")
        return
    most, least = max(max(v) for v in bend.values()), min(min(v) for v in bend.values())
    if least < -40:
        bad(f"a finger of hand {s} is bent {-least:.0f} degrees backwards")
    if how == "rest" and len(skin) >= 4 and sum(near(p) for p in skin.values()) < 2 and goal:
        bad(f"hand {s} lies on {name} with its fingers in the air: at least two come down on it")
    if how == "grip" and goal and palm:
        balled = [k for k, v in bend.items() if k in skin and max(v) > 80 and skin[k] and not near(skin[k], .015)]
        if balled:
            bad(f"{len(balled)} finger{'s' if len(balled) > 1 else ''} of hand {s} balled beside {name} instead of around it")
    if how == "grip" and most < 12:
        bad(f"the fingers of hand {s} are straight, while it holds {name}")
    elif how != "grip" and most < 8:
        bad(f"the fingers of hand {s} are stiff as sticks. A hand at rest is a little curled, each finger differently")


def up(o):
    while o.parent:
        o = o.parent
        yield o


def contacts(f, row, things, others, bad, say):
    """(what it touches, points of the feet it stands on, whether it only stands)"""
    touched, feet, only, carried = [], [], True, 0
    wet = {re.sub(r"\s+in$", "", c.partition(">")[2].strip()) for c in row["contacts"].split(";") if re.search(r">.* in\s*$", c)}      # to the waist in water
    for c in [c.strip() for c in row["contacts"].split(";") if c.strip()]:
        a, _, b = (x.strip() for x in c.partition(">"))
        if not b:      # Hand.R free: hangs, half open
            a = re.sub(r"\s+free\b.*", "", a)
            seen = re.search(r"\(\s*\w*\d\w*\s*\)", c)
            if f.body and f.kind == "person" and row["state"].lower() == "still" and not seen and part(a) in ("hand", "foot"):
                if part(a) == "hand" and (u := f.body.way("upperarm", side(a))) and angle(u, Vector((0, 0, -1))) > 40 and not re.search(rf"elbow\.?{side(a)}\s*>", row["contacts"], re.I):
                    bad(f"{a} is free, and its upper arm is held {angle(u, Vector((0, 0, -1))):.0f} degrees from the plumb line. Nobody holds an arm in the air for nothing: let it hang or rest, or name the photo that shows it:  {a} free: waves (p12)")
                if part(a) == "foot" and (q := f.region(a)):
                    low = min(p.z for p in q)
                    ground = min(p.z for p, *_ in f.points)
                    if low - ground > .04 and not re.search(r"hips?|back|chest", row["contacts"], re.I) or low - ground > .04 and f.body.way("shin", side(a)).z > -.35 and not any((p - q_).length < .05 for p in thin(q, 40) for q_ in thin([p for p, g, o in f.points if side(g) != side(a) and side(g)], 300)):
                        bad(f"{a} is free, and the leg is held out in the air, {(low - ground) * 1000:.0f} mm up. What carries it? Or the photo that shows it:  {a} free: swings (p12)")
            if part(a) == "hand" and f.body and "hang" in c.lower() and f.kind == "person" and (u := f.body.way("upperarm", side(a))) and angle(u, Vector((0, 0, -1))) > 40:
                bad(f"{a} is said to hang, and its upper arm stands {angle(u, Vector((0, 0, -1))):.0f} degrees from the plumb line")
            if part(a) == "hand" and f.body and "hang" in c.lower() and (w := f.body.joint("wrist", side(a))) and (e := f.body.joint("elbow", side(a))) and w.z > e.z:
                bad(f"{a} is said to hang, and is held up: its wrist is {(w.z - e.z) * 1000:.0f} mm above the elbow. What holds it there?")
            if part(a) == "hand" and f.body and (pts := thin(f.region(a), 400)):
                on = next((o for o in others if o.name not in wet and max(things.depth(o, p) for p in pts) > -.012), None)
                if on:
                    bad(f"{a} is called free, and touches {on.name}. Say how: grip, rest or touch")
                hand(f, side(a), "free", [], "", things, bad, say)
            continue
        how = (re.search(r" (grip|rest|touch)\b", b) or ("", ""))[1]
        m = re.search(r" soft\b\s*(\d+)?", b)
        soft, b = (min(float(m[1] or (30 if part(a) == "foot" else SOFT * 1000)), 200) / 1000 if m else 0), re.sub(r"\s+(soft\b(\s+\d+)?|(grip|rest|touch|in)\b)", "", b).strip()
        s, pts = side(a), f.region(a)
        if soft > (.03 if part(a) == "foot" else SOFT) and not re.search(r"soft:\s*\S+", row.get("note", ""), re.I):
            bad(f"contact {c}: {soft * 1000:.0f} mm is deep. What gives way so far, and by which source?  note: soft: <mattress of 20 cm foam (s7)>")
        if b.startswith("own "):
            b = b[4:].strip()
            skin = f.skin(b)
            if not pts or skin is None:
                bad(f"contact {c}: the figure has no {a if not pts else b}")
                continue
            hit = [(skin.find_nearest(p), p) for p in thin(pts)]
            gap, deep = min(h[3] for h, p in hit), max((h[3] for h, p in hit if h[3] < .06 and (p - h[0]).normalized().dot(h[1]) < -.7), default=0)
            if f.body and part(a) == "hand" and (rest := f.without_arm(s)):      # against the whole body: under an armpit the skin of the arm alone says nothing
                deep = max((rest.find_nearest(p)[3] for p in thin(pts, 500) if inside(rest, p)), default=0)
            if gap > GAP:
                bad(f"{a} does not touch its own {b}: {gap * 1000:.0f} mm between them")
            elif deep > .015:
                bad(f"{a} sinks {deep * 1000:.0f} mm into its own {b}")
            if part(a) == "hand" and f.body:
                hand(f, s, "", [], b, things, bad, say)
            continue
        goal = [o for o in others if fnmatch.fnmatchcase(o.name, b) or any(fnmatch.fnmatchcase(p.name, b) for p in up(o))]
        if not pts or not goal:
            bad(f"contact {c}: {'the figure has no ' + a if not pts else 'the model has no ' + b}")
            continue
        if b.strip("*?") == "":
            bad(f"contact {c}: name what it touches")
            continue
        real = [o for o in goal if max(things.depth(o, p) for p in thin(pts, 300)) > -.02]      # of all that hangs below the name only what it reaches
        touched += real or goal
        was, only = only, only and part(a) == "foot"
        carried += 1
        if re.search(r" in$", c):
            if how or not re.search(r"water|sea|lake|river|pool|bath|foam|grass|hay|straw|corn|reed|leaves|snow|mud|sand|blanket|duvet|sheet|quilt", b, re.I) and not re.search(r"\bin:\s*\S+ \S+", row.get("note", ""), re.I):
                bad(f"contact {c}: in is for water, grass, snow, bedclothes. Something else? note: in: <what it is and why he is in it>")
            if max(max(things.depth(o, p) for o in goal) for p in thin(pts)) < 0:
                bad(f"contact {c}: {a} is not in {b}")
            continue
        if part(a) == "hand" and max(max(max(q[k] for q in corners(o)) - min(q[k] for q in corners(o)) for k in range(3)) for o in goal) < .6:
            carried -= 1; only = was      # what a hand holds up carries nobody
        deep = max(max(things.depth(o, p) for o in goal) for p in thin(pts))
        if deep < -GAP:
            bad(f"{a} does not touch {b}: {-deep * 1000:.0f} mm between them")
        elif deep <= (soft or HARD) and (d := max(things.through(o, f, pts) for o in goal)) > (soft or HARD) + HARD:
            bad(f"{b} lies {d * 1000:.0f} mm inside the figure where they touch")
        elif deep > max(soft, FLESH if part(a) in ("pelvis", "spine", "thigh") or a.partition(".")[0].lower() in ("hips", "back") else HARD):
            bad(f"{a} sinks {deep * 1000:.0f} mm into {b}")
        if part(a) == "foot":
            feet += thin(pts)
        if part(a) == "hand" and f.body and f.kind == "person":
            hand(f, s, how, goal, b, things, bad, say)
    if not carried and row["state"].lower() == "still":
        bad("is still, and nothing carries it: name what it stands, sits or lies on")
    return touched, feet, only


def look(f, row, bad, say):
    """Face and eyes toward what it looks at."""
    goal, b = row["looks_at"], f.body
    if not goal or goal.lower().startswith("nothing"):
        return
    at = bpy.data.objects.get(goal)
    if at is None:
        bad(f"looks_at {goal}: no such object. An empty in the scene will do for a point on the road")
        return
    there = sum((at.matrix_world @ Vector(c) for c in at.bound_box), Vector()) / 8 if at.type == "MESH" else at.matrix_world.translation
    head = b.first("head") if b else None
    face = None if not head else b.way("head") if f.kind == "animal" else b.front(head)      # the head bone of an animal runs along its muzzle
    if face is None:
        say("no head bone found, so the direction of its look was not measured")
        return
    eyes = [e for s in ("L", "R", "") for e in b.bones.get(("eye", s), [])]
    mid = sum((b.now[e][0] for e in eyes), Vector()) / len(eyes) if eyes else b.joint("eyes")
    off = angle(face, there - mid)
    if off > 35:      # why: degrees; further aside than this the head turns along
        bad(f"its face points {off:.0f} degrees away from {goal}")
    elif not eyes:
        if off > 25:
            bad(f"its face points {off:.0f} degrees away from {goal}, and it has no eye bones that could make up for it. Turn the head further")
        elif off > 10:
            say(f"its face points {off:.0f} degrees away from {goal} and it has no eye bones: are its eyes turned there?")
    elif f.kind == "person":
        worst = max(angle(b.front(e), there - b.now[e][0]) for e in eyes)
        if worst > 12:
            bad(f"its eyes look {worst:.0f} degrees past {goal}. Turn them there: a look at nothing makes a doll")


CONTACTS = {}


def twist(b, base, n, axis):
    """How far a bone is turned about its own rest direction, seen from the bone or part it hangs on."""
    q = (b.turn[base].transposed() @ b.turn[n]).to_quaternion()
    a = math.degrees(2 * math.atan2(Vector((q.x, q.y, q.z)).dot(axis), q.w))
    return (a + 180) % 360 - 180


def check(f, row, things, others, dg):
    CONTACTS[f.name] = row["contacts"]
    fails, notes = [], []
    bad, say, note = fails.append, notes.append, row.get("note", "")
    touched, feet, only = contacts(f, row, things, others, bad, say)
    pts = thin([p for p, *_ in f.points])
    if pts:
        lo, hi = (Vector([g(p[k] for p in pts) for k in range(3)]) for g in (min, max))
        for o in others:
            if o in touched:
                continue
            box = corners(o)
            if any(max(c[k] for c in box) < lo[k] or min(c[k] for c in box) > hi[k] for k in range(3)):
                continue
            deep = sorted((things.depth(o, p) for p in pts), reverse=True)
            if deep[min(2, len(deep) - 1)] > HARD:
                bad(f"{o.name} runs {deep[0] * 1000:.0f} mm into the figure")
            elif (d := things.through(o, f)) > .02:      # why: metres; a belt or strap presses in a little
                bad(f"{o.name} runs through the figure, {d * 1000:.0f} mm deep")
    if not f.bound:
        bad("its skin does not follow its bones: no ARMATURE modifier, no part on a bone. The skeleton is posed, the body is not")
    if f.body and max((angle(f.body.turn[n] @ v, f.body.turn[f.body.segments()[0]] @ v) for n, k in f.body.kind.items() if k in ("neck", "head", "upperarm", "forearm", "thigh", "shin") for v in (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))), default=99) < 3 and f.body.segments():
        say("is in the pose its skeleton came with. Did nobody pose it?")
    if f.kind == "person":
        if f.body:
            deep, share = leg_depth(f)
            if deep > .035 or share > .045:      # why: crossed thighs press into each other at one place, 26 mm in a pose that is right; melted legs over their length
                bad(f"the legs run through each other, {deep * 1000:.0f} mm deep, {share:.0%} of the skin below the thigh")
            for s in "LR":
                deep = own_depth(f, s)
                if deep > .03:      # why: metres; skin and flesh give way so much
                    bad(f"forearm or hand {s} goes {deep * 1000:.0f} mm into its own body")
        if not f.body:
            if not re.search(r"scan:\s*\S", note, re.I):
                bad("has no skeleton, so nobody can measure how it sits. Give it bones; a scan of a real person?  note: scan: <source>")
        elif person(f, note, bad, say):
            seen_so(f, row, bad)
            comfortable(f, row, bad)
    if f.kind == "person" and f.body and row["state"].lower() == "still" and (u := f.body.way("spine")) and u.z < .5 and not re.search(r"(^|;)\s*head\s*>|>\s*own head", row["contacts"], re.I) and re.search(r"(hips|back|chest)\s*>", row["contacts"], re.I) and u.z < .35:
        bad("lies, and nothing carries its head: Head>Pillow soft, Head>Floor, or a hand under it")
    if f.kind == "animal" and f.body and not re.search(r"joint:\s*\S", note, re.I):
        for n, k in f.body.kind.items():
            up_ = f.rig.data.bones[n].parent
            if up_ and up_.name in f.body.turn and k in ("neck", "head", "thigh", "shin", "foot", "upperarm", "forearm", "spine"):
                a = math.degrees((f.body.turn[up_.name].transposed() @ f.body.turn[n]).to_quaternion().angle)
                a = min(a, 360 - a)
                if a > (45 if k == "spine" else 110):
                    bad(f"bone {n} is turned {a:.0f} degrees from how it stands at rest. Does this animal bend so far there? Beside the photo; note: joint: <why>")
    if row["state"].lower() == "still" and feet and only and len(feet) > 2:
        mid = weight(f, note, others, bad).to_2d()
        flat = [p.to_2d() for p in feet]
        hull = [flat[i] for i in convex_hull_2d(flat)]
        if len(hull) > 2:
            turn = 1 if sum(a.cross(b) for a, b in zip(hull, hull[1:] + hull[:1])) > 0 else -1
            out = -min(turn * (b - a).cross(mid - a) / max((b - a).length, 1e-9) for a, b in zip(hull, hull[1:] + hull[:1]))
            if out > .02:      # why: metres; the shares of weight are means, and shoes reach a little further than feet
                bad(f"would fall over: its weight hangs {out * 1000:.0f} mm outside its feet. Lean the other way, a foot under it, or a hand on something. Something heavy in his hands? note: carries: <object> <kg> kg")
    look(f, row, bad, say)
    return fails, notes


# why: share of the body's weight, mean of women and men (Zatsiorsky, adjusted by de Leva 1996, J. Biomechanics 29:1223). Arms and hands are much skin and little weight, the trunk the other way round
MASS = {"head": .068, "trunk": .430, "upperarm": .0263, "forearm": .015, "hand": .0059, "thigh": .1447, "shin": .0457, "foot": .0133}


def weight(f, note, others, bad):
    """Centre of weight: people by what each part of a body weighs, animals by volume, with what they carry."""
    spots = []
    if f.kind == "person" and f.body:
        part_of = {b: (k, s) for k in ("upperarm", "forearm", "hand", "thigh", "shin", "foot") for s in "LR" for b in f.body.skin_of(k, s)}
        part_of.update({b: ("head", "") for b in f.body.skin_of("head")})
        got = {}
        for q, (p, a) in zip(f.faces, f.area):
            g = got.setdefault(part_of.get(f.points[q[0]][1], ("trunk", "")), [Vector(), 0]); g[0] += p * a; g[1] += a
        spots = [(p / a, MASS[k]) for (k, _), (p, a) in got.items() if a > 0]
    elif f.points:      # why: nobody weighed the parts of most animals; volume times one density comes close
        at, mid, v, c = [p for p, *_ in f.points], f.points[0][0], 0, Vector()
        for q in f.faces:
            for i in range(1, len(q) - 1):
                x, y, z = (at[j] - mid for j in (q[0], q[i], q[i + 1])); d = x.dot(y.cross(z)) / 6; v += d; c += (x + y + z) / 4 * d
        if abs(v) > .04 * sum(a for _, a in f.area) ** 1.5:      # a closed skin; a ball has .094
            spots = [(mid + c / v, 1)]
    if not spots:
        spots = [(p, a) for p, a in f.area] or [(Vector(), 1)]
    m = sum(w for _, w in spots); mid = sum((p * w for p, w in spots), Vector()) / m
    own = float((re.search(r"weighs:\s*([\d.]+)\s*kg", note) or [0, 75])[1])      # why: kg; 75 is a middling adult, a child or a cow says so itself
    load, all_ = Vector(), 0
    for name, kg in re.findall(r"carries:\s*(\S+)\s+([\d.]+)\s*kg", note):
        o = next((o for o in others if o.name == name), None)
        if o is None:
            bad(f"carries: no object {name}"); continue
        load += sum(corners(o), Vector()) / 8 * float(kg); all_ += float(kg)
    return (mid * own + load) / (own + all_)


def leg_depth(f):
    """How deep one leg lies in the other: shin, foot and the thigh further on than a hand from the hip."""
    b, worst, share = f.body, 0, 0
    for s, t in ("LR", "RL"):
        mine, his = ({n for k in ("thigh", "shin", "foot") for n in b.skin_of(k, x)} for x in (s, t))
        hip, knee = b.joint("hip", s), b.joint("knee", s)
        rest = [q for q in f.faces if all(f.points[i][1] in his for i in q)]
        if not rest or hip is None or knee is None:
            return 0, 0
        tree = BVHTree.FromPolygons([p for p, *_ in f.points], rest)
        far = (knee - hip).length * .55
        spots = [p for p, g, o in f.points if g in mine]
        if len(spots) < 600:      # a coarse body: also along its edges
            spots += [f.points[i][0].lerp(f.points[j][0], k / 12) for q in f.faces if all(f.points[i][1] in mine for i in q) for i, j in zip(q, [*q[1:], q[0]]) for k in range(1, 12) if (f.points[i][0] - f.points[j][0]).length > .06]
        pts = thin([p for p in spots if (p - hip).length > far], 700)
        k = min(5, len(pts) // 60)      # a coarse body has few points
        deep = sorted((r for p in pts for at, m, _, r in [tree.find_nearest(p)] if (p - at).dot(m) < 0 and r < .1 and inside(tree, p)), reverse=True)
        worst, share = max(worst, deep[k] if len(deep) > k else 0), max(share, sum(r > .008 for r in deep) / max(1, len(pts)))
    return worst, share


def own_depth(f, s):
    """How deep a forearm with its hand lies in the rest of its own body."""
    b = f.body
    arm = {n for k in ("forearm", "hand", "finger") for n in b.bones.get((k, s), [])}
    pts, elbow, t = [p for p, g, o in f.points if g in arm], b.joint("elbow", s), f.without_arm(s)
    if t is None or not pts or elbow is None:
        return 0
    deep = sorted((r for p in thin(pts, 600) if (p - elbow).length > .06 for at, m, _, r in [t.find_nearest(p)] if (p - at).dot(m) < 0 and r < .12 and inside(t, p)), reverse=True)
    return deep[min(5, len(deep) - 1)] if len(deep) > 5 else 0


def shown(o, copy=False):
    """Rendered, and something solid: a box of haze is no obstacle."""
    if not copy and (o.hide_render or o.users_collection and all(c.hide_render for c in o.users_collection)):
        return False
    mats = [m.material for m in o.material_slots if m.material and m.material.node_tree]
    ends = [n for m in mats for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
    return not (ends and len(ends) == len(o.material_slots) and all(n.inputs["Volume"].is_linked and not n.inputs["Surface"].is_linked for n in ends))


def copies_stand(f, row, things, others, seats):
    """Feet of each copy on the ground."""
    foot = [c for c in row["contacts"].split(";") if ">" in c and part(c.partition(">")[0]) == "foot"]
    if len(seats) < 2 or not foot:
        return []
    a, _, b = (x.strip() for x in foot[0].partition(">"))
    b = b.split()[0]
    goal, pts = [o for o in others if fnmatch.fnmatchcase(o.name, b)], thin(f.region(a), 60)
    off = []
    for m in seats[1:] if goal and pts else ():
        M = m @ seats[0].inverted()
        deep = max(max(things.depth(o, M @ p) for o in goal) for p in pts)
        if not -.02 < deep < .04:      # why: metres; from a little further away than the first
            off.append(deep)
    return [f"{len(off)} of its {len(seats)} copies float above or sink into {b}, up to {max(map(abs, off)) * 1000:.0f} mm"] if off else []


def book(rows, src, kinds, home):
    """What poses.csv itself lacks: {figure: row}, faults."""
    out, faults = {}, []
    for r in rows:
        name, say = r["figure"], lambda t: faults.append(f"{r['figure']}: {t}")
        hit = [f for f in kinds if fnmatch.fnmatchcase(f, name)]
        if not hit:
            say("no such figure in the model")
            continue
        out.update({f: r for f in hit})
        man = any(kinds[f] == "person" for f in hit)
        if len(r["doing"].split()) < 2:
            say("doing: what does it do, at which moment?")
        acts = [p.strip() for p in r["doing"].split(";") if p.strip()]
        if man and len(acts) > 3 and not acts[3].lower().startswith("nothing"):
            sign = acts[3].rpartition(":")[2].strip()
            if ":" not in acts[3] or sign.lower() != "face" and sign not in [t.strip() for t in r.get("shows", "").split(";")]:
                say(f"doing: {acts[3]!r}: and what does one see of it on the body? Name a feature that also stands under shows, or face:  a heavy bag on the right: Chest leans L;  low sun from the left: face")
        if man and any(len(p) < 6 or len(p.split()) < 2 for p in acts[:3]):
            say("doing: single words or letters say nothing about who he is, what he does and since when")
        if man and len([p for p in r["doing"].split(";") if p.strip()]) < 4:
            say("doing: four things, with ; between them: who it is; what he does and where; since when or how hard; what acts on his body, or nothing. A racing driver in his third lap sits and holds the wheel otherwise than a father with 1000 km to go:  "
                "a father of 45 on his way to the holiday; drives on an empty motorway; in his seventh hour; low sun from the left: face")
        seen = refs(r["seen_in"])
        photos = [s for s in dict.fromkeys(seen) if s in src and (src[s].get("kind") or ("",))[0] in ("photo", "scan")]
        if len(photos) < 2:
            say("seen_in names fewer than two photos of somebody doing just this. A pose from memory looks like a doll: look up how hands, feet, back and head are held")
        for s in photos:
            files = [p for p in copies(s, src, home) if is_picture(p)]
            if not files:
                say(f"seen_in: there is no picture of {s} on disk. Fetch it: fetch_image.py <address> refs/{s}")
            elif all(is_render(p) for p in files):
                say(f"seen_in: {s} was rendered by Blender: a figure of yours, no photo")
        if len(photos) >= 2 and len({w for w in re.findall(r"[a-z]+", r["seen_in"].lower()) if w in VIEWS}) < 2:
            say("seen_in: from which side is each photo? Two sides are needed, as  p11 side; p12 front. From one side nobody sees how far an elbow stands from the body")
        for i in re.findall(r"scan:\s*(\w+)", r.get("note", "")):
            if i not in src or (src[i].get("kind") or ("",))[0] != "scan":
                say(f"note: scan: {i} is no source of the kind scan in {os.path.basename(home) or 'sources.md'}")
        for i in re.findall(r"soft:[^;]*", r.get("note", ""), re.I):
            if not set(refs(re.sub(r"[()]", " ", i))) & set(src):
                say(f"note: {i.strip()}: by which source? Its id between brackets: soft: mattress of 20 cm foam (s7)")
        for s in blocked(src, photos, name):
            say(f"hidden on {s}, so that photo does not show it")
        done = [c.strip() for c in r["contacts"].split(";") if c.strip()]
        if not done and r["state"].lower() != "moving":
            say("contacts: what does it touch? Foot.L>Ground at least")
        if man:
            if len({re.sub(r"\(.*?\)", "", w).strip().lower() for w in r.get("ways", "").split(";") if len(re.sub(r"\(.*?\)|[^a-zA-Z0-9 ]", "", w).split()) > 1 and set(refs(re.sub(r"[()]", " ", w))) & set(src)}) < 2:
                say("ways: how do people do this? Two or more, each with its photo:  one hand on top, elbow on the door (p11); 9 and 3 (p14)")
            who = {(part(a) if part(a) != "finger" else "hand", side(a)) for a in (re.sub(r"\s+free\b.*", "", c.partition(">")[0].strip()) for c in done)}
            for limb in ("hand", "foot"):
                for s in "LR":
                    if done and (limb, s) not in who:
                        say(f"contacts: what does {limb.title()}.{s} do? It rests, holds, or  {limb.title()}.{s} free: hangs, half open")
            for c in done:
                if ">" in c and part(c.partition(">")[0]) == "hand" and "own " not in c and not re.search(r" (grip|rest|touch)\b", c):
                    say(f"{c}: how? grip, rest or touch")
            ease = r.get("comfort", "")
            if r["state"].lower() == "still" and not (len(RANGE.findall(ease)) > 1 and set(refs(re.sub(r"[()]", " ", ease))) & set(src) or re.search(r"none:\s*\S+\s+\S+", ease, re.I)):
                say("comfort: in which angles do people choose to stay here? Two or more with their source, as  trunk-thigh 90-115; knee 99-138 (s7);  or  none: <where searched, which words>")
            told_ = {re.sub(r"^(\S+) below (\S+)$", r"\2 above \1", t.strip()) for t in r.get("shows", "").split(";") if t.strip()}
            stiff = [t for t in told_ if re.search(r"\b(straight|upright|near|level)\b", t)]
            if len(told_) >= 4 and len(told_) - len(stiff) < 2:
                say(f"shows: {'; '.join(stiff[:4])} describe a dummy as well. Two features at least that make this pose this pose: what is bent, higher, ahead, turned, tilted, leaning or away?")
            if len(told_) < 4 or len({re.split(r"[.\s]", t)[0] for t in told_}) < 3:
                say("shows: four or more different things, about three parts of the body or more, the photos show and that can be measured, as  Hand.L above Hand.R; Elbow.L away; Back round; Head turned")
        if not r["looks_at"]:
            say("looks_at: an object, or  nothing: <asleep, eyes closed>")
        if len({w for w in re.findall(r"[a-z]{3,}", r["face"].lower())}) < 2:
            say("face: what do the photos show? eyes, mouth, brows; or  hidden: <by what>")
        if r["state"].lower() not in ("still", "moving"):
            say("state is still or moving")
    faults += [f"{f}: a figure without a row in poses.csv (tag thing when it is none)" for f in kinds if f not in out]
    faces = {}
    for r in rows:
        if any(kinds.get(f) == "person" and fnmatch.fnmatchcase(f, r["figure"]) for f in kinds) and not r["face"].lower().startswith("hidden"):
            faces.setdefault(re.sub(r"\W+", " ", r["face"].lower()).strip(), []).append(r["figure"])
    faults += [f"{', '.join(v)}: the same face, word for word. Two people in one place look, think and hold their mouth differently" for k, v in faces.items() if k and len(v) > 1]
    return out, faults


def alike(a, b, sorts):
    """Two skeletons in one pose: of trunk, head, arms and legs only one is held differently."""
    if a.keys() != b.keys():
        return False
    where = {"spine": "trunk", "neck": "head", "head": "head", "upperarm": "arm", "forearm": "arm", "thigh": "leg", "shin": "leg"}
    return len({(where[sorts[k]], side(k) if where[sorts[k]] in ("arm", "leg") else "") for k in a if sorts.get(k) in where and angle(a[k], b[k]) > 8}) < 2


def groups(figures, seats, rows):
    """Herds and crowds: poses that return, and heads all one way. seats: {figure: [world matrices of its copies]}"""
    fails = []
    for kind in ("person", "animal"):
        those = [f for f in figures if f.kind == kind and not re.search(r"alike:\s*\S", rows.get(f.name, {}).get("note", ""), re.I)]
        n = sum(len(seats[f.name]) for f in those)
        if n < 2:
            continue
        piles = []
        for f in those:
            sig, shape = f.signature(), tuple(sorted(o.data.name for o in f.objects if o.type == "MESH"))
            for p in piles:
                if p["shape"] == shape and (not sig or not p["sig"]) or sig and p["sig"] and alike(sig, p["sig"], f.body.kind):
                    p["n"] += len(seats[f.name]); p["who"].append(f.name)
                    break
            else:
                piles.append({"sig": sig, "shape": shape, "n": len(seats[f.name]), "who": [f.name]})
        most, may = max(piles, key=lambda p: p["n"]), math.ceil(n / 12)
        if most["n"] > may:
            fails.append(f"{kind}s: {most['n']} of {n} have exactly the same pose ({', '.join(most['who'][:4])}{' ...' if len(most['who']) > 4 else ''}), or differ only in a head or one arm; at most {may}. In a herd or crowd each stands, looks and holds its head in its own way: "
                         f"another pose per copy, or note  alike: <a parade>")
        hips = {f.name: f.body.across("hip") if f.body else None for f in those}
        legs = []
        for f in those:
            sig = f.signature() if f.rig and f.body.across("hip") is not None else None
            if sig:
                q = {n: v for n, v in sig.items() if f.body.kind.get(n) in ("thigh", "shin")}
                p = next((p for p in legs if p[0].keys() == q.keys() and all(angle(q[n], p[0][n]) < 5 for n in q)), None)
                if p:
                    p[1].append(f.name)
                else:
                    legs.append((q, [f.name]))
        same = max((p[1] for p in legs), key=len, default=[])
        if n > 3 and len(same) > max(2, n / 3) and most["n"] <= may:
            fails.append(f"{kind}s: {len(same)} of {n} stand or sit on exactly the same legs ({', '.join(same[:4])}): one pose with other arms. Weight on the other leg, feet closer, one step ahead")
        ways = [((m @ seats[f.name][0].inverted()).to_3x3() @ hips[f.name] if hips[f.name] else m.to_3x3().col[0]).to_2d() for f in those for m in seats[f.name]]
        if n > 3 and all(w.length > 1e-6 for w in ways) and all(abs(math.degrees(ways[0].angle_signed(w, 0))) < 5 for w in ways):
            fails.append(f"{kind}s: all {n} face exactly the same way")
    return fails


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("poses"); ap.add_argument("sources"); ap.add_argument("--blend")
    a = ap.parse_args(argv)
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    if not bpy.data.filepath:
        sys.exit("give the model: --blend DRAFT_model.blend")
    rec = read_json(os.path.splitext(bpy.data.filepath)[0] + ".built.json")["nodes"]
    kinds, below = figures_of(rec)
    known = {o for ids in below.values() for i in ids if i in bpy.data.objects for o in [bpy.data.objects[i], *bpy.data.objects[i].children_recursive]}
    loose = [o.name for o in bpy.data.objects if o.type == "ARMATURE" and o not in known and "thing" not in (rec.get(o.name, {}).get("tags") or []) and {"head", "thigh"} <= {part(b.name) for b in o.data.bones}]
    if loose:
        print(f"FAIL {', '.join(loose[:6])}: a skeleton with a head and legs that nobody called a person or an animal. Tag its node: person, animal or thing")
        return 1
    if not kinds:
        print("RESULT no people or animals")
        return 0
    if not os.path.exists(a.poses):
        sys.exit(f"{a.poses} is missing, and there are figures in the model: {', '.join(list(kinds)[:8])}. See people-and-poses.md")
    rows, faults = book(read_csv(a.poses, COLS), read_sources(a.sources)[0], kinds, os.path.dirname(os.path.abspath(a.sources)))
    dg = bpy.context.evaluated_depsgraph_get()
    seats, first = {f: [] for f in kinds}, {}
    of = {i: f for f, all_ in below.items() for i in all_}
    for i in dg.object_instances:
        o = i.object.original
        if i.is_instance and i.show_self and o.type == "MESH" and o.name in of and first.setdefault(of[o.name], o) == o:
            seats[of[o.name]].append(i.matrix_world.copy())
    for f in kinds:
        if not seats[f] and f in bpy.data.objects:
            seats[f].append(bpy.data.objects[f].matrix_world.copy())
    figures, things, n = [Figure(f, k, below[f], dg, seats[f][0] if seats[f] else None) for f, k in kinds.items()], Things(dg), len(faults)
    around_ = copies_near(dg, figures, known)
    for t in faults:
        print("FAIL", t)
    for f in figures:
        if f.name not in rows:
            continue
        mine = set(f.objects)
        others = [o for o in bpy.context.view_layer.objects if o.type == "MESH" and o not in mine and shown(o) and not o.name.startswith(("CUT_", "COL_", "UCX_"))] + around_
        fails, notes = check(f, rows[f.name], things, others, dg)
        fails += copies_stand(f, rows[f.name], things, others, seats[f.name])
        n += len(fails)
        for t in fails:
            print(f"FAIL {f.name}: {t}")
        for t in notes:
            print(f"NOTE  {f.name}: {t}")
        for w in re.findall(r"(?:scan|upright|mirrored|alike|joint):[^;]+", rows[f.name].get("note", ""), re.I):
            print(f"NOTE  {f.name}: by the word of the builder: {w.strip()}")
    crowd = groups(figures, seats, rows)
    for t in crowd:
        print("FAIL", t)
    n += len(crowd)
    print(f"RESULT {len(figures)} figures, {sum(map(len, seats.values()))} with their copies, {n} faults. Now look at each beside its photos: hands, feet, back, head, face")
    return int(bool(n))


def figures_of(nodes):
    """({figure: person or animal}, {figure: ids of all that hangs from it}) from the nodes of .built.json; the topmost node counts."""
    kids = {}
    for i, v in nodes.items():
        kids.setdefault(v.get("up"), []).append(i)
    kinds, below = {}, {}

    def walk(i):
        k = figure_kind(i, v.get("tags") or []) if (v := nodes.get(i)) is not None else None
        if not k:
            for c in kids.get(i, []):
                walk(c)
            return
        kinds[i], todo, below[i] = k, [i], []
        while todo:
            below[i].append(todo.pop()); todo += kids.get(below[i][-1], [])
    for i in [i for i, v in nodes.items() if v.get("up") not in nodes]:
        walk(i)
    return kinds, below


if __name__ == "__main__":
    told(main)
