#!/usr/bin/env python3
"""Give a face an expression muscle by muscle: cheeks, lids and brows with the mouth, and brows, lashes and teeth along with the skin.

usage: pose_face.py face.json --blend figure.blend --body Body [--out posed.blend]        in after/people.py:  from pose_face import face; face(body, "face.json")
Before pose_figure.py bends the neck: it measures on the face as it was modelled, upright, any size, looking along -y (or give "front": [0, 1, 0]).

face.json  {"feels": "pleased to see somebody she knows", "when": "she came in a few seconds ago", "seen_in": "p14",
            "units": {"12": 0.5, "6": 0.45, "7": 0.2, "25": 0.3, "1": [0.1, 0.2]},
            "follow": ["Eyebrows", "Eyelashes", "Teeth", "Tongue"], "eyes": "Eyes", "look": [0.3, -2, 1.5]}
units      numbers of the Facial Action Coding System with how strong, 0 to 1, as read from the photo: trace .1, slight .25, clear .45, strong .7, all he can 1.
           Two numbers: his left, his right.
  brow     1 inner brow up (frontalis, middle)  2 outer brow up (frontalis, sides)  4 brows down and together (corrugator)
  eye      5 upper lid up (levator)  6 cheek up, crow's feet (outer orbicularis oculi)  7 lids tight (inner orbicularis)  43 lids sink (levator lets go)
  cheek    9 nose wrinkled  10 upper lip up  13 cheeks blown
  mouth    12 corners up and back (zygomaticus)  14 dimple, corner pressed in (buccinator)  15 corners down (depressor anguli oris)  16 lower lip down
           17 chin up (mentalis)  18 lips pursed, a kiss  22 lips turned outward (oo, a soft kiss)  20 corners sideways (risorius)  23 lips tight  24 lips pressed  25 lips apart  26 jaw drops
when       what happened and how long ago. Anger is fierce at first, then tight, tired or nearly blank: the photo is of that moment
extreme    true: the peak itself, a scream or roaring laugh. Then also "scene": what the body does and what in the picture causes it, or "animated": true
polite     true: a smile for the form, small, that need not reach the eyes. Else a smile without cheeks and lids is refused
follow     separate meshes on the skin or in the mouth; each gets the same keys, so that an exported animation moves them too
head       {"tilt": 7, "turn": -12, "nod": 4}: how he holds it on the photo, in degrees: left ear down, face to his left, chin down; the eyes stay on
           their point. Asked for with a head of make_head.py. "straight: in the barber's chair" for the rare one who does
eyes       the mesh with both eyeballs, and look: the point they look at. Leave both out when the skeleton has eye bones: pose_figure.py turns those
folds      depth in mm of the lines where the skin is pushed together, .2 for somebody of 25, .6 for 60, 0 or left out for a game: there read the attributes
           squeeze, fold_line, fold_depth, cheek_fold and cheek_fold_depth in your own shader, or bake them
wet        false: leaves the materials of eyes, teeth and tongue as they are; else they get a wet coat, and teeth the light that enamel lets through
keys       {"6": ["myCheekL", "myCheekR"]} for a body with other names of its own; ARKit's 52 and MakeHuman's own units are known, also as browDown_L
A head with eyes, teeth and gums in one mesh: put the skin in a vertex group named skin.
Prints what the skin really does in mm. A key that hardly moves anything expresses nothing, whatever its value.
"""
import argparse, math, os, re, sys

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, read_json

ZONE = {"brow": (1, 2, 4), "eye": (5, 6, 7, 43), "cheek": (9, 10, 13), "mouth": (12, 14, 15, 16, 17, 18, 20, 22, 23, 24, 25, 26)}
# why: per unit the shapes that make it, with their share of its strength; {} is Left and Right, or left and right. First ARKit, then MakeHuman
SHAPES = {1: ({"browInnerUp": 1}, {"browInnerUp{}": 1}, {"eyebrows-{}-inner-up": 1}), 2: ({"browOuterUp{}": 1}, {"eyebrows-{}-extern-up": 1}), 4: ({"browDown{}": 1}, {"eyebrows-{}-down": 1}),
          5: ({"eyeWide{}": 1}, {"eye-{}-opened-up": 1}), 6: ({"cheekRaiser{}": 1}, {"cheekSquint{}": 1, "eyeSquint{}": .35}, {"eye-{}-slit": .6}), 7: ({"eyeSquint{}": 1}, {"eye-{}-slit": 1}), 43: ({"eyeBlink{}": 1}, {"eye-{}-closure": 1}),
          9: ({"noseSneer{}": 1}, {"nose-{}-elevation": 1}), 10: ({"mouthUpperUp{}": 1}, {"mouth-elevation": 1}), 13: ({"cheekPuff": 1}, {"cheekPuff{}": 1}),
          12: ({"mouthSmile{}": 1}, {"mouth-corner-puller": 1}), 14: ({"mouthDimple{}": 1}, {"mouth-retraction": 1}), 15: ({"mouthFrown{}": 1}, {"mouth-depression-retraction": 1}), 16: ({"mouthLowerDown{}": 1}, {"mouth-depression": 1}),
          17: ({"mouthShrugLower": 1}, {}), 18: ({"mouthPucker": 1}, {"mouth-pursing": 1}), 22: ({"mouthFunnel": 1}, {}), 20: ({"mouthStretch{}": 1}, {"mouth-retraction": 1}), 23: ({"mouthPress{}": .6}, {"mouth-compression": .6}),
          24: ({"mouthPress{}": 1}, {"mouth-compression": 1}), 25: ({"mouthLowerDown{}": .8, "mouthUpperUp{}": .35}, {"mouth-parling": 1}), 26: ({"jawOpen": .6}, {"mouth-open": .6})}
FULL = {12: 16.0, 6: 7.9}      # why: mm that corner and cheek travel in the widest of four posed smiles, 100 people scanned (Fishman and others 2022); the smallest gave 9.2 and 4.5
FORWARD = .7      # why: in the same scans the cheek goes up at 51 to 59 degrees from the face, so for every mm up some .7 outward
AGAINST = ((12, 15, "corners up and down"), (5, 43, "upper lid up and down"), (5, 7, None), (18, 20, "lips pursed and stretched"), (24, 25, "lips pressed and apart"), (22, 24, "lips turned out and pressed"), (24, 26, "lips pressed and jaw dropped"))


class Refused(ValueError):
    pass


def compose(spec):
    """{unit: (left, right)} after asking whether muscles would do that together; and what is worth a remark."""
    units, notes = {}, []
    for k, v in spec.get("units", {}).items():
        if not str(k).isdigit() or not any(int(k) in z for z in ZONE.values()):
            raise Refused(f"unit {k}: one of {', '.join(str(u) for z in ZONE.values() for u in z)}")
        v = v if isinstance(v, (list, tuple)) else (v, v)
        if len(v) != 2 or not all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in v):
            raise Refused(f"unit {k}: a strength from 0 to 1, or two of them: his left, his right")
        if max(v):
            units[int(k)] = tuple(float(x) for x in v)
    top = {u: max(units.get(u, (0,))) for z in ZONE.values() for u in z}
    if not units:
        raise Refused("no units. A face at rest is no neutral mask either: 43 at .1 and 25 or 26 at a trace, or 24, as the photo shows")
    if len(str(spec.get("feels", "")).split()) < 3:
        raise Refused("feels: in some words, what about and how much. The same muscles for everybody make puppets")
    if len(str(spec.get("when", "")).split()) < 3:
        raise Refused("when: what happened and how long ago. A feeling runs its course: fierce at first, then held, fading or hidden, and each of those is another face")
    if spec.get("extreme") and not spec.get("animated") and len(str(spec.get("scene", "")).split()) < 4:
        raise Refused("extreme without scene: a peak on a face alone freezes into a grimace. What does the body do, and what in the picture causes it? Is only the head in view, then the moment before or after: every unit at about .6 of this")
    if not re.search(r"\b[a-z]+\d+\b", str(spec.get("seen_in", ""))):
        raise Refused("seen_in: the photo or frame of a person with this expression, from sources.md. The strengths are read there, not thought up")
    smile = top[12]
    if smile >= .15 and not spec.get("polite") and top[6] < .5 * smile:      # why: the strength of 6 and 12 goes up together (r = .64 over 751 smiles, Girard and others 2019)
        raise Refused(f"12 at {smile:g} with 6 at {top[6]:g}: the mouth smiles and the eyes do not. A smile pushes the cheeks up against the lower lids: 6 at least half of 12. Only for the form? polite: true, and small")
    if spec.get("polite") and smile > .4:
        raise Refused(f"polite with 12 at {smile:g}: a smile that wide reaches the eyes, also when posed. At most .4, or add 6")
    if smile >= .6 and top[25] + top[26] < .15:
        notes.append("a smile this wide usually bares the upper teeth: 25")
    if smile >= .6 and top[25] >= .25 and top[26] < .2:      # why: seen in renders: an opening just as high as the row of teeth is a picture stuck in a slot
        notes.append("teeth bared and the jaw as good as shut: the lower lip runs right along the teeth, and that looks stuck on. 26 at .25 or more leaves a dark gap below them. Clenched on the photo? Then the lower teeth show too")
    for a, b, what in AGAINST:
        if what and min(top[a], top[b]) >= .3:
            raise Refused(f"{a} and {b} together, {what}: those muscles pull against each other. One of them is only a trace")
    if smile >= .3 and max(top[9], top[10]) >= .15:      # why: in a laugh the corners take the upper lip along; it lies thin and slack over the teeth. Pulled up by itself it stands off them like a shelf, and nobody can do that and laugh
        raise Refused(f"{9 if top[9] >= .15 else 10} in a smile lifts the middle of the upper lip: that is a snarl. 12 alone bares the teeth, with 25 for how far")
    if smile >= .4 and top[4] >= .2 and not spec.get("animated"):      # why: the same laugh with a frown was judged more malicious on a still than in motion (Hofmann 2014, 110 people, one avatar)
        raise Refused(f"4 at {top[4]:g} in a smile: on a still a laugh with the brows pulled down looks malicious. A trace at most, or animated: true")
    if top[4] >= .3 and top[2] >= .3 and top[1] < .15:
        raise Refused("4 and 2 without 1: the middle of the brow goes down while the outside goes up. That is a cartoon villain")
    zones = [z for z, us in ZONE.items() if any(top[u] >= .08 for u in us)]
    strong = max(top.values())
    if strong >= .3 and len({"up" if z in ("brow", "eye") else "low" for z in zones}) < 2 and not spec.get("polite"):
        raise Refused(f"only {' and '.join(zones)} move. An expression this strong is in the upper and the lower face: which lids, brows, cheeks or lips go along on the photo?")
    if sum(1 for u in top.values() if u >= .85) >= 2 and not spec.get("extreme"):
        raise Refused("two units or more at .85 and up: grimacing. What people do unposed is smaller. A scream or a laugh on the photo? extreme: true")
    if len(units) >= 3 and all(abs(a - b) < .02 for a, b in units.values()):
        notes.append("left and right are exactly equal. Real faces differ a little, most in brows and lids: some hundredths, not a crooked mouth")
    return units, notes


def coords(key):
    a = np.empty(len(key.data) * 3, np.float64)
    key.data.foreach_get("co", a)
    return a.reshape(-1, 3)


class Face:
    def __init__(self, body, front=(0, -1, 0), names=None):
        if body.type != "MESH" or not body.data.shape_keys:
            raise Refused(f"{body.name} has no shape keys. MPFB: load the pack with ARKit's face units on the body; another model: which shapes or bones move its face?")
        self.body, self.keys = body, body.data.shape_keys.key_blocks
        self.front = Vector(front).normalized()
        self.base = coords(self.keys[0])
        self.skin = np.ones(len(self.base), bool)
        g = body.vertex_groups.get("body")      # MakeHuman carries helper points beside the skin
        own = body.vertex_groups.get("skin")      # a head with eyes, teeth and gums in one mesh
        if own:
            self.skin = np.array([any(x.group == own.index for x in v.groups) for v in body.data.vertices])
        elif g and any(n.name == "HelperGeometry" for n in body.vertex_groups):
            self.skin = np.array([any(x.group == g.index for x in v.groups) for v in body.data.vertices])
        self.names = {}
        have = {re.sub(r"^.*[.:/$]", "", k.name).lower(): k.name for k in self.keys}
        have.update({re.sub("_l$", "left", re.sub("_r$", "right", n)): k for n, k in have.items()})      # heads made from scans write browDown_L
        self.have, self.scanned = have, bool(body.get("own_keys"))      # scanned: made by make_head.py from scans of people, who are the measure themselves
        for u, ways in SHAPES.items():
            own = (names or {}).get(str(u))
            if own:
                own = [own] * 2 if isinstance(own, str) else own
                gone = [n for n in own if n not in self.keys]
                if gone:
                    raise Refused(f"keys: {', '.join(gone)}: {body.name} has no such shape")
                self.names[u] = [{own[0]: 1}, {own[1]: 1}]
                continue
            for way in ways:
                sides = []
                for side in ("Left", "Right"):
                    s = {n.format(side if n[0] != "e" or "-" not in n else side.lower()) if "-" not in n else n.format(side.lower()): w for n, w in way.items()}
                    sides.append({have[n.lower()]: w for n, w in s.items() if n.lower() in have} if all(n.lower() in have for n in s) else {})
                if way and all(sides):
                    self.names[u] = sides
                    break
        # the face as it stands now, with what makes it this person
        self.now = self.base + sum(((coords(k) - self.base) * k.value for k in self.keys[1:] if k.value and not k.mute), np.zeros_like(self.base))
        self.scale = body.matrix_world.to_scale().x * 1000

    def move(self, name):
        return coords(self.keys[name]) - self.base

    def values(self, units):
        """{shape: value}: units that use one shape add up, to a little over 1 at most."""
        out, lost = {}, []
        smile, drop = max(units.get(12, (0,))), max(units.get(26, (0,)))
        for u, sides in units.items():
            if u not in self.names:
                lost.append(u); continue
            for v, shapes in zip(sides, self.names[u]):
                for n, w in shapes.items():
                    if u == 25 and re.match(r"mouth(Upper|Lower)", n) and (smile >= .25 or drop >= .15):
                        w = (.5 if smile >= .25 else .9) if "Upper" in n else .8 if smile >= .25 else .1      # why: a smile draws the upper lip off the upper teeth from its corners; lifted in the middle it is a snarl, a dropped jaw bares them too; and the lower lip is drawn down in a bow, as far as 25 says, apart from the jaw. Without a smile it stays along the lower teeth
                    both = self.names[u][0].get(n) is not None and self.names[u][1].get(n) is not None
                    out[n] = min(1.3, out.get(n, 0) + v * w * (.5 if both else 1))
        have = {k.name.lower(): k.name for k in self.keys}
        if drop and max(units.get(25, (0,))) < .1 and "mouthclose" in have and drop < .4:      # the jaw hangs a little behind lips that still touch
            out[have["mouthclose"]] = out.get("jawOpen", 0)
        return out, lost

    def most(self, u, side):
        """The point of the skin that a unit moves most on one side, and how far, in mm."""
        d = sum(self.move(m) * w for m, w in self.names[u][side].items())
        size = np.linalg.norm(d, axis=1) * self.skin * (self.sides() * (1 if side == 0 else -1) > 0)
        i = int(size.argmax())
        return i, size[i] * self.scale

    def calibrate(self, units):
        """The same number means the same movement on every body: 1 on unit 12 is a corner that goes 16 mm, the widest smile measured."""
        out = dict(units)
        for u, mm in FULL.items():
            if u in units and u in self.names and not (self.scanned and u == 6):
                size = [self.most(u, s)[1] for s in (0, 1)]
                if min(size) < .25 * mm:
                    raise Refused(f"the shape for {u} on {self.body.name} moves the skin {min(size):.1f} mm at full strength, on people that is {mm}: it expresses nothing. Repair the shape, or name another under keys")
                out[u] = tuple(v * mm / s for v, s in zip(units[u], size))
        return out

    def volume(self, change):
        """Cheeks do not slide, they are pushed together: up and also forward. Shapes made in a hurry only slide; what is missing is added as a shape of its own."""
        if 6 not in self.names:
            return None
        d = np.linalg.norm(sum(self.move(m) * w for s in self.names[6] for m, w in s.items()), axis=1) * self.skin
        w = np.clip(d / d.max() * 1.6 - .15, 0, 1)      # why: the middle of what unit 6 moves, fading out
        lids = self.lids()
        for _, low, gap in lids or ():
            far = np.linalg.norm(self.now - self.now[low], axis=1) / gap
            w *= np.clip((far - .7) / 1.2, 0, 1)      # why: the lid itself stays on the eyeball
        me = bpy.data.meshes.new("tmp"); me.from_pydata([tuple(p) for p in self.now + change], [], [tuple(q.vertices) for q in self.body.data.polygons]); me.update()
        n = np.array([v.normal for v in me.vertices])
        bpy.data.meshes.remove(me)
        n[:, 2] = 0
        n /= np.maximum(np.linalg.norm(n, axis=1), .3)[:, None]
        miss = np.clip((.55 if self.scanned else FORWARD) * np.maximum(change[:, 2], 0) - (change * n).sum(1), 0, None) * w
        for a, b in [tuple(np.array([e.vertices for e in self.body.data.edges]).T)] * 6:      # why: smoothed six times over the neighbours, so that no edge shows
            s, k = miss.copy(), np.ones(len(miss))
            np.add.at(s, a, miss[b]); np.add.at(s, b, miss[a]); np.add.at(k, a, 1); np.add.at(k, b, 1)
            miss = s / k
        out = n * miss[:, None]
        left, mm = np.array(Vector((0, 0, 1)).cross(self.front)), 1 / self.scale
        for _, low, gap in lids or ():      # why: who really laughs gets a roll below the lashes: the muscle around the eye bunches up there. Without it eyes only look sleepy or sly
            up = np.clip(change[low][2] / (.12 * gap), 0, 1); h = self.now - self.now[low]
            roll = np.exp(-((h[:, 2] / mm + 4.2) / 2.3) ** 2 - (h @ left / mm / 9.5) ** 2) * self.skin * (np.linalg.norm(h, axis=1) < 22 * mm)
            out += np.array(self.front)[None] * (1.5 * mm * up * roll)[:, None] + np.array((0, 0, .5 * mm))[None] * (up * roll)[:, None]
        return out

    def lower_lids(self, change, most):
        """Back down what the lower lids rise more than `most` mm; the cheek below stays up, so that it bunches into the roll of a laugh."""
        out, left = np.zeros_like(change), np.array(Vector((0, 0, 1)).cross(self.front))
        for _, low, _ in self.lids() or ():
            rise = change[low][2] * self.scale
            if rise > most:
                d = (self.now - self.now[low]) * self.scale; z = d[:, 2]
                w = np.exp(-(d @ left / 15) ** 4 - np.where(z > 0, z / 6, z / 5) ** 2) * self.skin * (np.linalg.norm(d, axis=1) < 26)
                out[:, 2] -= w * np.clip(change[:, 2], 0, None) * (1 - most / rise)
        return out

    def off_the_eyes(self, change, eyes):
        """Lids slide over the eyeball and never into it: what goes through comes out again, away from the middle of the eye."""
        M = self.body.matrix_world.inverted() @ eyes.matrix_world
        p = np.array([M @ v.co for v in eyes.data.vertices])
        tree = BVHTree.FromPolygons([Vector(v) for v in p], [tuple(q.vertices) for q in eyes.data.polygons])
        to, more, mm = self.now + change, np.zeros_like(change), 1 / self.scale
        half = self.eye_halves(p)
        for side in (half, ~half):
            mid = (p[side].min(0) + p[side].max(0)) / 2
            r = (p[side].max(0) - p[side].min(0)).max() / 2
            near = np.flatnonzero(self.skin & (np.linalg.norm(to - mid, axis=1) < 1.35 * r) & (np.linalg.norm(change, axis=1) > .05 * mm))      # why: only what moved, close to the ball
            for i in near:
                out = to[i] - mid
                far = np.linalg.norm(out)
                hit = tree.ray_cast(Vector(mid + out / far * 2 * r), Vector(-out), 2 * r)[0]
                was = np.linalg.norm(self.now[i] - mid)
                if hit is not None:
                    need = min((Vector(hit) - Vector(mid)).length + .7 * mm, max(was, far))      # why: the skin is smoothed inward when it is subdivided; no further out than it stood
                    if far < need:
                        more[i] = out / far * (need - far)
        return more

    def eye_halves(self, p):
        left = p @ np.array(Vector((0, 0, 1)).cross(self.front))
        return left > left.mean()

    def squeeze(self, change):
        """Where the skin is pushed together, and which way: (0 to 1 per point, direction). There it folds: crow's feet, beside the mouth, between the brows, across the forehead."""
        e = np.array([x.vertices for x in self.body.data.edges])
        a, b = self.now, self.now + change
        d = a[e[:, 1]] - a[e[:, 0]]
        l0, l1 = np.linalg.norm(d, axis=1), np.linalg.norm(b[e[:, 1]] - b[e[:, 0]], axis=1)
        s = np.clip(1 - l1 / np.maximum(l0, 1e-9), 0, None) * self.skin[e[:, 0]] * self.skin[e[:, 1]]
        d /= np.maximum(l0, 1e-9)[:, None]
        t = np.zeros((len(a), 3, 3))
        for k in (0, 1):
            np.add.at(t, e[:, k], s[:, None, None] * d[:, :, None] * d[:, None, :])
        n = np.bincount(e.ravel(), minlength=len(a))[:, None, None]
        t /= np.maximum(n, 1)
        for _ in range(3):      # why: neighbours agree on the direction after three rounds
            u, k = t.copy(), np.ones(len(a))
            for i, j in ((0, 1), (1, 0)):
                np.add.at(u, e[:, i], t[e[:, j]]); np.add.at(k, e[:, i], 1)
            t = u / k[:, None, None]
        w, v = np.linalg.eigh(t)
        way = v[:, :, 2]
        way *= np.where(way @ np.array((.35, .1, .93)) < 0, -1, 1)[:, None]      # why: one sign for all, so that lines run on from point to point
        return np.clip(w[:, 2] / .12, 0, 1), way      # why: .12 is what a quarter shorter along one direction gives; there a fold is at its deepest

    def lines(self, press, way):
        """(phase in lines, depth 0 to 1) per point: a height over the skin that climbs along the squeeze, one per fold, so that folds run on across the mesh."""
        a, mm = self.now, 1 / self.scale
        near = np.full(len(a), 1e9)
        for up, low, gap in self.lids() or ():
            near = np.minimum(near, np.linalg.norm(a - (self.now[up] + self.now[low]) / 2, axis=1))
        far = np.clip((near / mm - 25) / 20, 0, 1)      # why: up to 25 mm around the eye skin is thin and folds finely, from 45 mm on it folds in one or two
        apart = (3.5 + 8.5 * far) * mm
        depth = press ** 1.5
        lids = self.lids()
        if lids:      # why: young and old fold in these places and not on the cheekbone: a fan from the outer corner of the eye, between and above the brows
            height = np.mean([self.now[up][2] for up, _, _ in lids])
            depth *= np.maximum(np.clip((44 - near / mm) / 12, 0, 1), np.clip(((a[:, 2] - height) / mm - 12) / 6, 0, 1))
            if self.scanned:      # why: beside the nose and under the eye real skin bulges in a laugh, it does not pleat; lines drawn there look like scratches. Only from the outer half of the eye outward, and above the brows
                left = np.array(Vector((0, 0, 1)).cross(self.front)); mid = np.mean([self.now[up] for up, _, _ in lids], axis=0) @ left
                half = np.mean([abs(self.now[up] @ left - mid) for up, _, _ in lids])
                depth *= np.maximum(np.clip((np.abs(a @ left - mid) - half - 6 * mm) / (9 * mm), 0, 1), np.clip(((a[:, 2] - height) / mm - 12) / 6, 0, 1))
        if 12 in self.names:      # why: the lips themselves and the skin right above them stretch and flatten, they do not pleat
            c = [self.now[self.most(12, s)[0]] for s in (0, 1)]
            left = np.array(Vector((0, 0, 1)).cross(self.front))
            wide = abs((c[0] - c[1]) @ left) / 2
            x, z = np.abs((a - (c[0] + c[1]) / 2) @ left), a[:, 2] - (c[0][2] + c[1][2]) / 2
            lips = (x < 1.1 * wide) & (z > -20 * mm) & (z < 22 * mm)
            depth = np.where(lips, 0, depth)
        e = np.array([q.vertices for q in self.body.data.edges])
        e = e[self.skin[e[:, 0]] & self.skin[e[:, 1]]]
        w = np.sqrt(press[e[:, 0]] * press[e[:, 1]]) + 1e-4
        t = way[e[:, 0]] / apart[e[:, 0]][:, None] + way[e[:, 1]] / apart[e[:, 1]][:, None]
        goal = (t / 2 * (a[e[:, 1]] - a[e[:, 0]])).sum(1)
        n = len(a)
        def fit(x):
            d = w * (x[e[:, 1]] - x[e[:, 0]])
            return np.bincount(e[:, 1], d, n) - np.bincount(e[:, 0], d, n) + 1e-7 * x
        r = np.bincount(e[:, 1], w * goal, n) - np.bincount(e[:, 0], w * goal, n)
        x, p, rr = np.zeros(n), r.copy(), r @ r
        for _ in range(600):      # why: conjugate gradients; far less than a hundredth of a line off after some hundreds
            q = fit(p); k = rr / (p @ q); x += k * p; r -= k * q; new = r @ r
            if new < 1e-14:
                break
            p = r + new / rr * p; rr = new
        return x, depth

    def groove(self, change):
        """The fold from the wing of the nose around the corner of the mouth: (mm outside of it per point, how deep 0 to 1 per side), or None."""
        lids = self.lids()
        if 12 not in self.names or not lids:
            return None
        a, mm = self.now, 1 / self.scale
        left, front = np.array(Vector((0, 0, 1)).cross(self.front)), np.array(self.front)
        corner = [self.now[self.most(12, s)[0]] for s in (0, 1)]
        eyes = [(self.now[u] + self.now[l]) / 2 for u, l, _ in lids]
        mid = ((corner[0] + corner[1]) / 2) @ left
        apart = abs((eyes[0] - eyes[1]) @ left)
        z = (corner[0][2] + corner[1][2]) / 2
        nose = self.skin & (np.abs(a @ left - mid) < .12 * apart) & (a[:, 2] > z + .2 * apart) & (a[:, 2] < eyes[0][2])
        if not nose.any():
            return None
        tip = a[nose][(a[nose] @ front).argmax()]
        out, deep = np.full(len(a), -25.0), np.zeros(len(a))
        for s, side in enumerate((1, -1)):
            wide = side * (corner[s] @ left - mid)
            # why: the fold starts at the wing of the nose, a little over a quarter of the distance between the pupils aside, and passes the corner of the mouth by a centimetre
            p0, p2 = np.array((.29 * apart, tip[2] + 2 * mm)), np.array((wide + 11 * mm, corner[s][2] - 4 * mm))
            p1 = (p0 + p2) / 2 + np.array((4 * mm, 4 * mm))
            t = np.linspace(0, 1, 60)[:, None]
            line = (1 - t) ** 2 * p0 + 2 * t * (1 - t) * p1 + t * t * p2
            q = np.stack((side * (a @ left - mid), a[:, 2]), 1)
            mine = np.flatnonzero(self.skin & (q[:, 0] > 0) & (np.abs(q[:, 1] - z) < apart) & (a @ front > tip @ front - 60 * mm))
            d = np.linalg.norm(q[mine][:, None] - line[None], axis=2)
            k = d.argmin(1)
            tangent = np.gradient(line, axis=0)[k]
            off = q[mine] - line[k]
            sign = np.sign(tangent[:, 1] * -off[:, 0] + tangent[:, 0] * off[:, 1])
            out[mine] = sign * np.minimum(d.min(1) / mm, 25)
            i = self.most(12, s)[0]
            # why: it fades out over 6 mm past its ends, and from 12 to 20 mm aside
            ends = np.where((k == 0) | (k == 59), np.clip(1 - d.min(1) / (6 * mm), 0, 1), np.sin(np.pi * np.clip(t[k, 0] * .8 + .15, 0, 1)) ** .5)
            deep[mine] = (.25 if self.scanned else 1) * min(1.0, float(np.linalg.norm(change[i])) * self.scale / 13) * ends * np.clip((20 - d.min(1) / mm) / 8, 0, 1)
        return out, deep

    def sides(self):
        """Which points lie on his left: +x when he looks along -y."""
        left = Vector((0, 0, 1)).cross(self.front)
        return self.now @ np.array(left)

    def lids(self):
        """Per eye (upper lid point, lower lid point, opening): where the blink moves most, and what it lands on."""
        out = []
        for sign, side in ((1, 0), (-1, 1)):
            shapes = self.names.get(43)
            if not shapes:
                return None
            d = sum(self.move(n) * w for n, w in shapes[side].items())
            size = np.linalg.norm(d, axis=1) * self.skin * (self.sides() * sign > 0)
            up = int(size.argmax())
            if size[up] <= 0:
                return None
            goal = self.now[up] + d[up]
            far = np.linalg.norm(self.now - goal, axis=1) + (~self.skin) * 1e9 + (size > .5 * size[up]) * 1e9
            out.append((up, int(far.argmin()), size[up]))
        return out

    def report(self, change):
        """What the skin does, in mm: {name: value}."""
        k, out = self.scale, {}
        lids = self.lids()
        if lids:
            for (up, low, gap), n in zip(lids, ("left", "right")):
                out[f"eye {n} open"] = 1 + (change[up][2] - change[low][2]) / gap
                out[f"lower lid {n}"] = change[low][2] * k
        for u, what in ((12, "mouth corner"), (6, "cheek"), (4, "brow")):
            if u in self.names:
                for side, n in ((0, "left"), (1, "right")):
                    i = self.most(u, side)[0]
                    out[f"{what} {n}"] = float(np.linalg.norm(change[i])) * k * (1 if change[i][2] >= 0 else -1)
        return out


def parts(mesh):
    """Loose pieces: a number per vertex."""
    up = list(range(len(mesh.vertices)))
    def root(i):
        while up[i] != i:
            up[i] = up[up[i]]; i = up[i]
        return i
    for a, b in (e.vertices for e in mesh.edges):
        up[root(a)] = root(b)
    return np.array([root(i) for i in range(len(up))])


def rigid(a, b):
    """Turn and shift that lay points a on b best."""
    ca, cb = a.mean(0), b.mean(0)
    u, _, vt = np.linalg.svd((a - ca).T @ (b - cb))
    r = vt.T @ np.diag((1, 1, np.sign(np.linalg.det(vt.T @ u.T)))) @ u.T
    return r, cb - r @ ca


def strands(f, thing, shapes):
    """Hairs have no shape keys: each goes along with the bit of skin at its root and turns with it. For a picture; an animation needs them bound to the skin."""
    c, M = thing.data, f.body.matrix_world.inverted() @ thing.matrix_world
    at = c.attributes.get("at_rest")
    p = np.empty(len(c.points) * 3, np.float32)
    if at:
        at.data.foreach_get("vector", p)
    else:
        c.points.foreach_get("position", p)
        c.attributes.new("at_rest", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", p)
    R, t = np.array(M.to_3x3()), np.array(M.translation)
    p = p.reshape(-1, 3) @ R.T + t
    first = np.array([q.first_point_index for q in c.curves]); many = np.diff(np.append(first, len(p)))
    tris = [(q.vertices[0], q.vertices[i], q.vertices[i + 1]) for q in f.body.data.polygons if all(f.skin[v] for v in q.vertices) for i in range(1, len(q.vertices) - 1)]
    tree, tris = BVHTree.FromPolygons([Vector(v) for v in f.now], tris), np.array(tris)
    found = [tree.find_nearest(Vector(p[i])) for i in first]
    tri = tris[[q[2] for q in found]]; hit = np.array([q[0] for q in found])
    to = f.now + sum((f.move(n) * v for n, v in shapes.items()), np.zeros_like(f.base))
    def frame(a):
        x, y = a[:, 1] - a[:, 0], a[:, 2] - a[:, 0]
        z = np.cross(x, y); x = x / np.linalg.norm(x, axis=1)[:, None]; z /= np.linalg.norm(z, axis=1)[:, None]
        return np.stack((x, np.cross(z, x), z), 2)
    a, b = f.now[tri], to[tri]
    e1, e2, h = a[:, 1] - a[:, 0], a[:, 2] - a[:, 0], hit - a[:, 0]      # where on its triangle a root stands
    d11, d12, d22, h1, h2 = (e1 * e1).sum(1), (e1 * e2).sum(1), (e2 * e2).sum(1), (h * e1).sum(1), (h * e2).sum(1)
    k = d11 * d22 - d12 ** 2
    u, w = np.clip((d22 * h1 - d12 * h2) / k, 0, 1), np.clip((d11 * h2 - d12 * h1) / k, 0, 1)
    new = b[:, 0] + (b[:, 1] - b[:, 0]) * u[:, None] + (b[:, 2] - b[:, 0]) * w[:, None]
    turn = frame(b) @ frame(a).transpose(0, 2, 1)
    if len(first) < 5000:      # why: a lash on one small twisted triangle of the lid stands across the eye; lashes and brows turn as their neighbours do
        turn = np.array([turn[np.argpartition(((new - x) ** 2).sum(1), min(14, len(new) - 1))[:14]].mean(0) for x in new])
        s, _, v = np.linalg.svd(turn)
        turn = s @ v
    i = np.repeat(np.arange(len(first)), many)
    q = np.einsum("nij,nj->ni", turn[i], p - hit[i]) + new[i]
    c.points.foreach_set("position", ((q - t) @ np.linalg.inv(R).T).astype(np.float32).ravel())
    c.update_tag()


def follow(f, thing, shapes):
    """Give a mesh on or in the face the same keys as the skin. On the skin it moves as the skin below it; teeth and tongue are bone: the lower ones turn with the jaw, the upper ones stay."""
    if thing.get("own_keys"):
        for k in thing.data.shape_keys.key_blocks[1:]:
            k.value = shapes.get(k.name, 0)
            k.slider_max = max(1, k.value)
        return
    if thing.type == "CURVES":
        return strands(f, thing, shapes)
    M = f.body.matrix_world.inverted() @ thing.matrix_world
    me = thing.data
    p = np.array([M @ v.co for v in me.vertices])
    inside = bool(re.search(r"teeth|tooth|tongue|gum|dent", thing.name, re.I))
    back = np.array(M.inverted().to_3x3())
    if not me.shape_keys:
        thing.shape_key_add(name="Basis", from_mix=False)
    if inside:
        piece, low = parts(me), np.ones(len(p), bool)
        if not re.search(r"tongue|lower|bottom", thing.name, re.I):
            jaw = next((n for n in shapes if re.search(r"jawopen|mouth-open", n, re.I)), None) or next((k.name for k in f.keys if re.search(r"jawopen|mouth-open", k.name, re.I)), None)
            high = np.ptp(p[:, 2])
            whole = {i for i in set(piece) if np.ptp(p[piece == i][:, 2]) > .6 * high}      # gums above and below in one piece, or a set of teeth in one
            mid = {i: p[piece == i].mean(0) for i in sorted(set(piece) - whole)}
            line = (p[:, 2].min() + p[:, 2].max()) / 2
            under = {}
            for i, m in mid.items():      # rows of teeth curve: a tooth belongs below when it is lower than the ones around the same place in the arch
                near = sorted(mid.values(), key=lambda q: math.dist(q[:2], m[:2]))[:6]
                under[i] = m[2] < (sum(q[2] for q in near) / len(near) if len(mid) > 6 else line)
            low = np.array([under.get(i, False) for i in piece])
            loose = np.flatnonzero([i in whole for i in piece])
            if len(loose) and len(mid) > 3:      # each bit of gum goes with the tooth beside it
                teeth = np.flatnonzero([i in mid for i in piece])
                tree = KDTree(len(teeth))
                for n, i in enumerate(teeth):
                    tree.insert(p[i], n)
                tree.balance()
                low[loose] = [low[teeth[tree.find(p[i])[1]]] for i in loose]
            else:
                low[loose] = p[loose, 2] < line
    else:
        faces = [tuple(q.vertices) for q in f.body.data.polygons if all(f.skin[i] for i in q.vertices)]
        tris = [(q[0], q[i], q[i + 1]) for q in faces for i in range(1, len(q) - 1)]
        tree = BVHTree.FromPolygons([Vector(v) for v in f.now], tris)
        spots = []
        for q in p:
            at, _, i, _ = tree.find_nearest(Vector(q))
            t = tris[i]
            a, b, c = (Vector(f.now[k]) for k in t)
            n = (b - a).cross(c - a)
            w = [max(0, (c - b).cross(at - b).dot(n)), max(0, (a - c).cross(at - c).dot(n)), max(0, (b - a).cross(at - a).dot(n))]
            s = sum(w) or 1
            spots.append((t, [x / s for x in w] if sum(w) else (1, 0, 0)))
        ti, wi = np.array([t for t, _ in spots]), np.array([w for _, w in spots])
    start = np.array([v.co for v in me.vertices])
    for name, value in shapes.items():
        d = f.move(name)
        if inside:
            if not re.search(r"jaw|mouth-open", name, re.I):
                continue
            size = np.linalg.norm(d, axis=1) * f.skin
            bone = np.flatnonzero(size > .85 * size.max())      # why: lower lip and front of the chin; the teeth right behind them go down as far, or a dropped jaw bares the lower ones as in a skull
            r, t = rigid(f.now[bone], f.now[bone] + d[bone])
            go = np.where(low[:, None], p @ r.T + t - p, 0)
        else:
            go = (d[ti] * wi[..., None]).sum(1)
        k = me.shape_keys.key_blocks.get(name) or thing.shape_key_add(name=name, from_mix=False)
        k.data.foreach_set("co", (start + go @ back.T).ravel())
        k.slider_max = max(1, value)
        k.value = value
    me.update()


def seat_teeth(f, thing):
    """The edge of the upper front teeth stands a little below the upper lip, also at rest. Sets that came with a body often sit too high: then the lower teeth show and the upper ones never."""
    if not any(re.search("jawopen", k.name, re.I) for k in f.keys):
        return
    mm, left = 1 / f.scale, np.array(Vector((0, 0, 1)).cross(f.front))
    d = np.linalg.norm(f.move(next(k.name for k in f.keys if re.search("jawopen", k.name, re.I))), axis=1) * f.skin
    corner = [f.now[f.most(12, s)[0]] for s in (0, 1)] if 12 in f.names else None
    if corner is None:
        return
    mid = (corner[0] + corner[1]) @ left / 2
    middle = f.skin & (np.abs(f.now @ left - mid) < 4 * mm)
    low = np.flatnonzero(middle & (d > .9 * d.max()))
    if not len(low):
        return
    line = f.now[low][:, 2].max()      # where the lips meet
    M = f.body.matrix_world.inverted() @ thing.matrix_world
    p = np.array([M @ v.co for v in thing.data.vertices])
    piece = parts(thing.data)
    front = [p[piece == i] for i in set(piece) if (piece == i).sum() < len(p) / 4 and abs(p[piece == i].mean(0) @ left - mid) < 7 * mm]
    if len(front) < 2:
        return
    height = sorted(q[:, 2].mean() for q in front)
    upper = [q for q in front if q[:, 2].mean() > (height[0] + height[-1]) / 2]
    edge = min(q[:, 2].min() for q in upper)
    off = (line - 2 * mm) - edge      # why: at rest 1.9 mm of the upper incisor shows on men and 3.4 on women (Vig and Brundo 1978)
    if abs(off) > 1.5 * mm:
        shift = np.array(M.inverted().to_3x3()) @ np.array((0, 0, off))
        for block in thing.data.shape_keys.key_blocks if thing.data.shape_keys else ():
            block.data.foreach_set("co", (coords(block) + shift).ravel())
        thing.data.vertices.foreach_set("co", (np.array([v.co for v in thing.data.vertices]) + shift).ravel())
        thing.data.update()
        print(f"{thing.name} moved {abs(off) * f.scale:.1f} mm {'up' if off > 0 else 'down'}: the edge of the upper front teeth belongs some 2 mm below where the lips meet")


def turn_eyes(f, eyes, point):
    """Each eyeball toward the point about its own middle; the lids go along up and down."""
    me = eyes.data
    M = eyes.matrix_world
    p = np.array([M @ v.co for v in me.vertices])
    left = np.array(Vector((0, 0, 1)).cross(f.front))
    half = p @ left > (p @ left).mean()
    front, seen = np.array(f.front), []
    for side in (half, ~half):
        q = p[side]
        mid = (q.min(0) + q.max(0)) / 2
        to = Vector(np.array(point, float) - mid).normalized()
        turn = f.front.rotation_difference(to)
        yaw = math.degrees(math.atan2(to.dot(Vector(left)), to.dot(f.front))); pitch = math.degrees(math.asin(to.z))
        if abs(yaw) > 35 or abs(pitch) > 30:
            raise Refused(f"look: the eyes would turn {yaw:.0f} degrees aside and {pitch:.0f} up. Beyond some 20 people turn their head: pose_figure.py")
        seen.append((yaw, pitch))
        # why: people do not see along the middle of the pupil. It stands about 5 degrees further out than the look (measured on hundreds of eyes, PMC4341357); aimed straight at the point, both eyes squint a little and stare through you
        out5 = Matrix.Rotation(math.radians(5 if side is half else -5), 3, "Z") if abs(f.front.z) < .3 else Matrix.Identity(3)
        r = np.array(out5 @ turn.to_matrix())
        p[side] = (q - mid) @ r.T + mid
    inv = np.array(M.inverted())
    q = p @ inv[:3, :3].T + inv[:3, 3]
    if me.shape_keys:
        k = eyes.shape_key_add(name="look", from_mix=False); k.data.foreach_set("co", q.ravel()); k.value = 1
    else:
        me.vertices.foreach_set("co", q.ravel())
    me.update()
    out = {}
    for (yaw, pitch), side in zip(seen, ("Left", "Right")):
        for way, angle in (("up" if pitch > 0 else "down", pitch), ("out" if (yaw > 0) == (side == "Left") else "in", yaw)):
            n = f.have.get(f"eyelook{way}{side.lower()}")
            if n:
                out[n] = min(1, abs(angle) / 30)      # why: the shape stands for the eye turned as far as it goes, some 30 degrees. The upper lid goes along for three quarters of that, not a little
    return out, seen


def awake(f, eyes, change, units, seen):
    """How the lids stand on the iris, in mm from its middle. White below it or a lid on the pupil: refused, unless the face asks for it."""
    at, me = eyes.data.attributes.get("eye"), eyes.data
    if not at:
        return ["the iris is not marked, so nobody measured the lids on it. Look close: the upper lid covers its top by 1 to 2 mm, the lower one just touches it"]
    R = np.empty(len(me.vertices) * 3, np.float32); at.data.foreach_get("vector", R); R = R.reshape(-1, 3) * 1000
    M = f.body.matrix_world.inverted() @ eyes.matrix_world
    p = np.array([M @ v.co for v in (me.shape_keys.key_blocks["look"].data if me.shape_keys and "look" in me.shape_keys.key_blocks else me.vertices)])
    to, half, bad = (f.base + change) * f.scale, f.eye_halves(p), []; p = p * f.scale; left, front, lids = np.array(Vector((0, 0, 1)).cross(f.front)), np.array(f.front), f.lids()
    for k, (side, n) in enumerate(((half, "left"), (~half, "right"))):
        c = p[side & (np.hypot(R[:, 0], R[:, 2]) < 5.9) & (R[:, 1] < 0)].mean(0); d = to - c      # 5.9: half the width of an iris, about the same for everybody
        z = d[f.skin & (np.abs(d @ left) < 2.2) & (np.abs(d[:, 2]) < 14) & (np.abs(d @ front) < 9)][:, 2]
        if len(z) >= 8 and (z > 0).any() and (z < 0).any():
            up, low = z[z > 0].min(), -z[z < 0].max()
        elif lids:      # a coarse skin: the two points where the blink meets
            up, low = d[lids[k][0]][2], -d[lids[k][1]][2]
        else:
            continue
        c0 = np.array([M @ me.vertices[i].co for i in np.where(side & (np.hypot(R[:, 0], R[:, 2]) < 5.9) & (R[:, 1] < 0))[0]]).mean(0) * f.scale; rest = f.base * f.scale - c0; own = rest[lids[k][0]][2] if lids else 4      # where the blink meets, on the face at rest
        least = float(np.clip(.62 * own, 1.4, 2.6))      # why: eyes that are narrow of their own are not sleepy; the lid is compared with the same face at rest
        u = lambda a: units.get(a, (0, 0))[k]
        print(f"iris {n:14}upper lid {up:.1f} mm above its middle, lower lid {low:.1f} below; awake and calm {own:.1f} on this face, on many some 4 and 6")
        if low > 6.7 and u(5) < .15 and u(26) < .5 and seen[k][1] < 12:
            bad.append(f"{low - 5.9:.1f} mm of white below his {n} iris: he gazes up into nothing. Eyeball lower or lower lid up (7); startled? 5")
        if up < least and u(43) < .25 and u(6) + u(7) < .9:
            bad.append(f"the upper lid hangs {up:.1f} mm above the middle of his {n} pupil: he has not slept for days. Less of 43; tired on the photo? 43 at .25 or more")
    if bad:
        raise Refused("; ".join(bad))
    return []


def hold(rig, how):
    """Tilt, turn and nod in degrees, a bit more than half in the skull and the rest low in the neck. Returns where the skull went."""
    bpy.context.view_layer.update()
    if how is None or isinstance(how, str):
        if not re.match(r"straight: \S+ \S+", how or ""):
            raise Refused('head: how is it held on the photo? {"tilt": 7, "turn": -12, "nod": 4}: his left ear down, face to his left, chin down, in degrees. Hardly anybody holds it straight; "straight: in the dentist\'s chair" when he does')
        how = {}
    odd = set(how) - {"tilt", "turn", "nod"}
    if odd:
        raise Refused(f"head: unknown: {', '.join(sorted(odd))}")
    t, u, n = (float(how.get(k, 0)) for k in ("tilt", "turn", "nod"))
    if abs(t) > 35 or abs(u) > 70 or abs(n) > 45:      # why: about as far as a neck goes without the chest
        raise Refused(f"head: tilt {t:g}, turn {u:g}, nod {n:g}: further than a neck goes. The chest goes along")
    if how and max(abs(t), abs(n)) < 1.5 and abs(u) < 4:
        raise Refused("head: as good as straight, and that looks like a dummy. Read it off the photo, or say why: \"straight: <why>\"")
    for name, part in (("neck", .4), ("head", .6)):
        b = rig.pose.bones[name]; rest = b.bone.matrix_local.to_3x3()
        r = Matrix.Rotation(math.radians(u * part), 3, "Z") @ Matrix.Rotation(math.radians(n * part), 3, "X") @ Matrix.Rotation(math.radians(t * part), 3, "Y")
        b.rotation_mode = "QUATERNION"; b.rotation_quaternion = (rest.inverted() @ r @ rest).to_quaternion()
    bpy.context.view_layer.update()
    b = rig.pose.bones["head"]
    return rig.matrix_world @ b.matrix @ b.bone.matrix_local.inverted() @ rig.matrix_world.inverted()


def crossing(f, change):
    """How many bits of skin went through one another by the expression: lips through lips, a lid through the cheek."""
    faces = [tuple(p.vertices) for p in f.body.data.polygons if all(f.skin[v] for v in p.vertices)]
    sets = [set(q) for q in faces]
    def pairs(at):
        t = BVHTree.FromPolygons([Vector(v) for v in at], faces)
        return {(a, b) for a, b in t.overlap(t) if a < b and not sets[a] & sets[b]}
    new = pairs(f.now + change) - pairs(f.now)
    return len(new), (np.mean([(f.now + change)[faces[a][0]] for a, _ in new], axis=0) if new else None)


def folds(body, depth, scale):
    """Lines in the skin where it is squeezed, across the direction it is squeezed in: a bump in every material of the body that has a Principled BSDF."""
    trees = {}
    def inside(t):
        if t and t.name not in trees:
            trees[t.name] = t
            for n in t.nodes:
                if n.type == "GROUP":
                    inside(n.node_tree)
    for s in body.material_slots:
        if s.material:
            inside(s.material.node_tree)
    for nt in trees.values():
        if not any(n.type == "BSDF_PRINCIPLED" for n in nt.nodes):
            continue
        N, L = nt.nodes, nt.links.new
        for n in [n for n in N if n.name.startswith("folds ")]:
            if n.type == "BUMP" and n.inputs["Normal"].is_linked:      # put back what it was fed with
                for l in list(n.outputs[0].links):
                    L(n.inputs["Normal"].links[0].from_socket, l.to_socket)
            N.remove(n)
        def new(kind, **kw):
            n = N.new(kind); n.name = "folds " + n.name
            for k, v in kw.items():
                setattr(n, k, v)
            return n
        def math_(op, a, b):
            n = new("ShaderNodeMath", operation=op)
            for s, v in zip(n.inputs, (a, b)):
                if hasattr(v, "links"):
                    L(v, s)
                elif v is not None:
                    s.default_value = v
            return n.outputs[0]
        at = {k: new("ShaderNodeAttribute", attribute_name=k) for k in ("fold_line", "fold_depth")}
        where = new("ShaderNodeTexCoord")
        noise = new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = .06 * scale; noise.inputs["Detail"].default_value = 2      # why: lines wander over some 15 mm
        L(where.outputs["Object"], noise.inputs["Vector"])
        phase = math_("MULTIPLY", math_("ADD", at["fold_line"].outputs["Fac"], math_("MULTIPLY", noise.outputs[0], 1.6)), 2 * math.pi)
        line = math_("POWER", math_("ADD", math_("MULTIPLY", math_("COSINE", phase, None), .5), .5), 4)      # why: narrow grooves between wide ridges
        height = math_("MULTIPLY", math_("MULTIPLY", line, at["fold_depth"].outputs["Fac"]), -1)
        g = {k: new("ShaderNodeAttribute", attribute_name=k).outputs["Fac"] for k in ("cheek_fold", "cheek_fold_depth")}
        def hump(at_, wide):
            return math_("EXPONENT", math_("MULTIPLY", math_("POWER", math_("DIVIDE", math_("SUBTRACT", g["cheek_fold"], at_), wide), 2), -1), None)
        roll = math_("SUBTRACT", math_("MULTIPLY", hump(4.5, 4.5), 1.6), math_("MULTIPLY", hump(0, 1.3), 1.5))      # why: a soft roll of cheek some 5 mm outside of a crease of 2 to 3 mm
        height = math_("ADD", height, math_("MULTIPLY", roll, g["cheek_fold_depth"]))
        for p in [n for n in N if n.type == "BSDF_PRINCIPLED"]:
            b = new("ShaderNodeBump"); b.inputs["Strength"].default_value = 1; b.inputs["Distance"].default_value = depth / 1000 * (1000 / scale if scale != 1000 else 1)
            L(height, b.inputs["Height"])
            if p.inputs["Normal"].is_linked:
                L(p.inputs["Normal"].links[0].from_socket, b.inputs["Normal"])
            L(b.outputs[0], p.inputs["Normal"])


def eye_lines(f, units, depth):
    """The fine lines of an eye, drawn where they run on people, for a head that remembers its skin at rest (attribute `rest`): the crease of the upper lid, always; crow's feet and folds below the eye as far as 6 and 7 pull. The mesh is too coarse to show them by itself."""
    body, lids = f.body, f.lids()
    rest = body.data.attributes.get("rest")
    if not rest or not lids:
        return
    R = np.empty(len(f.now) * 3, np.float32); rest.data.foreach_get("vector", R); R = R.reshape(-1, 3) * 1000
    W, H, X, Z = 1600, 1100, 80.0, 55.0      # picture of the eyes seen from the front, .1 mm a point
    x, z = np.meshgrid((np.arange(W) + .5) / W * 2 * X - X, (np.arange(H) + .5) / H * 2 * Z - Z)
    h, rng = np.zeros((H, W)), np.random.default_rng(int(abs(R[lids[0][0]][0]) * 1000))
    ridge = lambda d, w: np.exp(-(d / w) ** 2)
    for side, (up, low, gap) in enumerate(lids):
        blink = np.linalg.norm(sum(f.move(n) * w for n, w in f.names[43][side].items()), axis=1) * f.skin
        lid = R[blink > .25 * blink.max()]
        s = 1 if side == 0 else -1
        ends = np.percentile(lid[:, 0] * s, (1, 99)); mid, half = ends.mean(), np.ptp(ends) / 2
        u, zu, zl = (x * s - mid) / half, R[up][2], R[low][2]; zc = zl + .35 * (zu - zl)
        pull = lambda a: (units[a][side] if isinstance(units[a], (list, tuple)) else units[a]) if a in units else 0
        laugh = min(1.0, .7 * pull(6) + .5 * pull(7))
        wave = .25 * np.sin(x * .9 + side) + .18 * np.sin(x * 2.1 + 2 * side)
        # crease of the upper lid, some 4 mm above the lashes, over the outer corner a little further
        line = zc + (zu - zc) * (1 - u ** 2) + 4.2 - 1.2 * u ** 2
        h -= 1.5 * ridge(z - line - .3 * wave, .55) * np.clip((1.12 - np.abs(u)) / .3, 0, 1)
        h += .7 * ridge(z - line - 1.9, 1.5) * np.clip((1.12 - np.abs(u)) / .3, 0, 1)
        # two folds below the roll of the lower lid, from the inner third out into the crow's feet
        for down, deep, a, b in ((6.6, .8, -.55, 1.15), (9.3, .55, -.2, 1.3), (3.4, .45, -.75, .95)):
            line = zc + (zl - zc) * (1 - u ** 2) - down * (1 - .42 * np.clip(u, -.6, 1.3) ** 2)
            h -= laugh * deep * ridge(z - line - wave, .45) * np.clip((u - a) / .35, 0, 1) * np.clip((b - u) / .35, 0, 1)
        # crow's feet: a fan from just inside the outer corner
        du, dz = x * s - (mid + .72 * half), z - zc; r, turn = np.hypot(du, dz), np.degrees(np.arctan2(dz, du))
        for at, long, deep in ((31, 15, .7), (15, 20, 1), (-1, 22, 1), (-17, 21, .95), (-33, 17, .65)):
            at, long = at + rng.normal(0, 2.5), long * rng.uniform(.85, 1.1)
            bend = at + (r - 10) * .5 * np.sign(at + 1) + 1.5 * np.sin(r * .8 + at)
            h -= laugh * deep * ridge(np.radians(turn - bend) * r, .42 + .012 * r) * np.clip((r - 8.5) / 4, 0, 1) * np.clip((long - r) / 7, 0, 1) * (du > 0)
    img = bpy.data.images.get(f"{body.name} eye lines") or bpy.data.images.new(f"{body.name} eye lines", W, H, float_buffer=True, is_data=True)
    px = np.ones((H, W, 4), np.float32); px[..., :3] = (np.clip(h, -2, 2) / 4 + .5)[..., None]
    img.pixels.foreach_set(px.ravel()); img.update(); img.pack()
    for slot in body.material_slots:
        nt = slot.material.node_tree if slot.material else None
        p = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None) if nt else None
        if p is None:
            continue
        b = nt.nodes.get("eye lines bump")
        if b is None:
            a, m, t, b = (nt.nodes.new(k) for k in ("ShaderNodeAttribute", "ShaderNodeSeparateXYZ", "ShaderNodeTexImage", "ShaderNodeBump")); c = nt.nodes.new("ShaderNodeCombineXYZ")
            a.attribute_name = "rest"; t.image = img; t.extension, t.interpolation = "EXTEND", "Cubic"; b.name = "eye lines bump"
            nt.links.new(a.outputs["Vector"], m.inputs[0])
            for i, (o, size) in enumerate((("X", X), ("Z", Z))):
                q = nt.nodes.new("ShaderNodeMath"); q.operation = "MULTIPLY_ADD"; q.inputs[1].default_value = 1000 / (2 * size); q.inputs[2].default_value = .5
                nt.links.new(m.outputs[o], q.inputs[0]); nt.links.new(q.outputs[0], c.inputs[i])
            nt.links.new(c.outputs[0], t.inputs[0]); nt.links.new(t.outputs[0], b.inputs["Height"])
            b.inputs["Strength"].default_value = 1
            if p.inputs["Normal"].is_linked:
                nt.links.new(p.inputs["Normal"].links[0].from_socket, b.inputs["Normal"])
            nt.links.new(b.outputs[0], p.inputs["Normal"])
        b.inputs["Distance"].default_value = .004 * depth / .55      # why: the picture runs over 4 mm


def moist(things):
    """Eyes, teeth and tongue are wet. Imported ones are mostly dull and grey: an eye without a reflection is dead, a grey tooth rotten."""
    for o in things:
        if o.get("own_look"):
            continue
        kind = "eye" if re.search(r"eye(?!l|b)", o.name, re.I) else "tooth" if re.search(r"teeth|tooth|dent", o.name, re.I) else "tongue" if re.search(r"tongue", o.name, re.I) else None
        for s in o.material_slots if kind else ():
            for p in [n for n in s.material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"] if s.material and s.material.node_tree else ():
                def put(name, value):
                    if name in p.inputs and not p.inputs[name].is_linked:
                        p.inputs[name].default_value = value
                put("Roughness", .35); put("Coat Weight", 1); put("Coat Roughness", .02 if kind == "eye" else .12); put("Coat IOR", 1.34)      # why: tear film and saliva are nearly water
                if kind == "tooth":      # why: enamel lets light through some millimetres; without it teeth in the shade of the lip go grey
                    put("Subsurface Weight", .5); put("Subsurface Radius", (1, .85, .65)); put("Subsurface Scale", .002)
                    nt, base = s.material.node_tree, p.inputs["Base Color"]
                    image = next((n.image for n in nt.nodes if n.type == "TEX_IMAGE" and n.image), None)
                    if base.is_linked and image and not nt.nodes.get("enamel") and len(image.pixels):
                        px = np.array(image.pixels[:], np.float32).reshape(-1, image.channels)[:, :3].max(1)
                        light = float(np.percentile(px, 90)) ** 2.2      # why: gums are darker than teeth, so the lightest tenth is enamel
                        if light < .5:      # why: enamel reflects some .6 to .7; pictures of teeth in free sets are often grey
                            grey = base.links[0].from_node
                            for i in grey.inputs if grey.type in ("MIX_RGB", "MIX") else ():
                                if i.type == "RGBA" and not i.is_linked and len({round(v, 3) for v in i.default_value[:3]}) == 1 and i.default_value[0] < .9:
                                    i.default_value = (1, 1, 1, 1)
                            up = nt.nodes.new("ShaderNodeVectorMath"); up.name = "enamel"; up.operation = "MULTIPLY"
                            up.inputs[1].default_value = [.62 / light * c for c in (1, .97, .9)]
                            nt.links.new(base.links[0].from_socket, up.inputs[0]); nt.links.new(up.outputs[0], base)


def face(body, spec):
    """Set the expression; returns what the skin did."""
    if isinstance(spec, (str, os.PathLike)):
        spec = read_json(spec)
    odd = set(spec) - {"feels", "seen_in", "units", "polite", "extreme", "when", "scene", "animated", "head", "follow", "eyes", "look", "keys", "front", "folds", "wet"}
    if odd:
        raise Refused(f"unknown: {', '.join(sorted(odd))}")
    bpy.context.view_layer.update()
    units, notes = compose(spec)
    rig, look = bpy.data.objects.get(body.get("rig", "")), spec.get("look")
    if rig:
        held = hold(rig, spec.get("head"))
        look = tuple(held.inverted() @ Vector(look)) if look else None      # the eyes stay on their point when the head turns
        for b in rig.pose.bones:
            b.rotation_quaternion = (1, 0, 0, 0)
        bpy.context.view_layer.update()
    elif "head" in spec:
        raise Refused("head: this body has no neck of make_head.py. pose_figure.py poses the head of a whole figure")
    for n in ("face volume", "face lids"):
        if n in body.data.shape_keys.key_blocks:
            body.data.shape_keys.key_blocks[n].value = 0
    f = Face(body, spec.get("front", (0, -1, 0)), spec.get("keys"))
    mine = {n for sides in f.names.values() for s in sides for n in s}
    for n in mine:
        f.keys[n].value = 0
    f = Face(body, spec.get("front", (0, -1, 0)), spec.get("keys"))
    shapes, lost = f.values(f.calibrate(units))
    if lost:
        raise Refused(f"{body.name} has no shape for {', '.join(map(str, lost))}. Load a set that has them, sculpt them, or name your own under keys; leaving out part of an expression makes a mask")
    if ("look" in spec) != ("eyes" in spec):
        raise Refused("look and eyes go together: the point, and the mesh with both eyeballs")
    if "eyes" in spec:
        if spec["eyes"] not in bpy.data.objects:
            raise Refused(f"eyes: no object {spec['eyes']}")
        more, seen = turn_eyes(f, bpy.data.objects[spec["eyes"]], look)
        shapes.update(more)
        print("eyes: " + "; ".join(f"{n} {abs(y):.0f} degrees to his {'left' if y > 0 else 'right'}, {abs(p):.0f} {'up' if p > 0 else 'down'}" for (y, p), n in zip(seen, ("left", "right"))))
    change = sum((f.move(n) * v for n, v in shapes.items()), np.zeros_like(f.base))
    if units.get(6) or units.get(12):
        more = f.volume(change)
        if more is not None and np.abs(more).max() * f.scale > .2:      # why: less than that nobody sees
            k = f.keys.get("face volume") or body.shape_key_add(name="face volume", from_mix=False)
            f.keys = body.data.shape_keys.key_blocks
            k.data.foreach_set("co", (f.base + more).ravel())
            shapes["face volume"] = 1.0
            change = change + more
            print(f"cheeks pushed out by {np.abs(more).max() * f.scale:.1f} mm more than the shapes do, as key 'face volume'")
    if units.get(12) and f.scanned:      # why: the cheek folds over the corner of the mouth. Drawn as a line it is a scratch; it is a step in the shape: the cheek comes forward, the lip side lies behind it
        side = f.groove(change)
        if side is not None:
            off, deep = side; out = np.array(f.front) * ((5 * np.exp(-((off - 6) / 5) ** 2) - 2.2 * np.exp(-((off + 1) / 2.6) ** 2)) * deep / f.scale)[:, None]
            k = f.keys.get("face step") or body.shape_key_add(name="face step", from_mix=False); f.keys = body.data.shape_keys.key_blocks
            k.data.foreach_set("co", (f.base + out).ravel()); shapes["face step"] = 1.0; change = change + out
            print(f"fold from nose to mouth: a step of {np.ptp(np.linalg.norm(out, axis=1)) * f.scale:.1f} mm, as key 'face step'")
    if units.get(6) or units.get(7):      # why: seen beside photos of people who laugh: the lid comes up to the iris and leaves the pupil free. Higher, and the eye sinks away behind it while the mouth has fun
        out = f.lower_lids(change, 4.2 if spec.get("extreme") else 2.3)
        if np.abs(out).max() > 0:
            k = f.keys.get("face lower lids") or body.shape_key_add(name="face lower lids", from_mix=False); f.keys = body.data.shape_keys.key_blocks
            k.data.foreach_set("co", (f.base + out).ravel()); shapes["face lower lids"] = 1.0; change = change + out
            print(f"lower lids held back by {np.abs(out).max() * f.scale:.1f} mm, as key 'face lower lids'")
    if "eyes" in spec:
        out = f.off_the_eyes(change, bpy.data.objects[spec["eyes"]])
        if np.abs(out).max() > 0:
            k = f.keys.get("face lids") or body.shape_key_add(name="face lids", from_mix=False)
            f.keys = body.data.shape_keys.key_blocks
            k.data.foreach_set("co", (f.base + out).ravel())
            shapes["face lids"] = 1.0
            change = change + out
            print(f"lids kept off the eyeball: {np.linalg.norm(out, axis=1).max() * f.scale:.1f} mm, as key 'face lids'")
        notes += awake(f, bpy.data.objects[spec["eyes"]], change, units, seen)
    n, at = crossing(f, change)
    if n:
        notes.append(f"{n} pairs of faces of the skin go through each other, around {', '.join(f'{x:.3f}' for x in body.matrix_world @ Vector(at))}: pressed lips do that unseen; anywhere else less of the units there")
    press, way = f.squeeze(change)
    phase, depth = f.lines(press, way)
    cheek = f.groove(change) if units.get(12) or units.get(9) or units.get(10) else None
    beside, deep = cheek if cheek is not None else (np.full(len(press), -25.0), np.zeros(len(press)))
    for name, values in (("squeeze", press), ("fold_line", phase), ("fold_depth", depth), ("cheek_fold", beside), ("cheek_fold_depth", deep)):
        at = body.data.attributes.get(name) or body.data.attributes.new(name, "FLOAT", "POINT")
        at.data.foreach_set("value", np.ascontiguousarray(values, np.float32))
    if spec.get("wet", True):
        moist([bpy.data.objects[n] for n in (*spec.get("follow", ()), spec.get("eyes")) if n and n in bpy.data.objects])
    if spec.get("folds"):
        folds(body, float(spec["folds"]), f.scale)
        eye_lines(f, units, float(spec["folds"]))
    got = f.report(change)
    for n, v in shapes.items():
        f.keys[n].slider_max = max(1, v)
        f.keys[n].value = v
    gone = [n for n in spec.get("follow", ()) if n not in bpy.data.objects]
    if gone:
        raise Refused(f"follow: no object {', '.join(gone)}")
    for n in spec.get("follow", ()):
        if re.search(r"teeth|dent", n, re.I) and not bpy.data.objects[n].get("own_keys"):
            seat_teeth(f, bpy.data.objects[n])
        follow(f, bpy.data.objects[n], shapes)
    fam = [o for o in bpy.data.objects if o.type in ("MESH", "CURVES") and o is not body and o.name not in (*spec.get("follow", ()), spec.get("eyes")) and re.search(r"brow|lash|teeth|gums|mouth|tongue|beard|stubble|moustache|mustache", o.name, re.I)]
    if fam:
        notes.append(f"{', '.join(o.name for o in fam)}: not under follow, so they stay where they were while the skin moves")
    for k, v in got.items():
        print(f"{k:18s} {v:.0%}" if "open" in k else f"{k:18s} {v:+.1f} mm" + (" up" if v > 0 else " down" if v < 0 else ""))
    corner, lid = max(got.get(f"mouth corner {s}", 0) for s in ("left", "right")), [got[k] for k in got if k.startswith("eye")]
    if corner > 4 and lid and not spec.get("polite") and min(lid) > .95:      # why: from some 4 mm on a smile is plain to see, and by then the lids of an eye that is 10 mm open have come closer by a millimetre
        raise Refused(f"the mouth corners go up {corner:.0f} mm and the eyes stay {min(lid):.0%} open: the shapes for 6 and 7 of this body do too little. More of 7, or repair the shape")
    if lid and max(lid) > 1.25 and not spec.get("extreme"):
        raise Refused(f"the eyes stand {max(lid):.0%} open: a stare. Less of 5; surprise and fear on photos are smaller than one thinks")
    if rig:
        hold(rig, spec.get("head"))
    for n in notes:
        print("NOTE", n)
    print(f"RESULT {len(units)} units in {sum(1 for z in ZONE.values() if any(u in units for u in z))} of 4 parts of the face, {len(spec.get('follow', ()))} meshes follow. Now look: front and three quarters, beside {spec['seen_in']}")
    return got


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("spec"); ap.add_argument("--blend", required=True); ap.add_argument("--body", required=True); ap.add_argument("--out")
    a = ap.parse_args(cli_args())
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    if a.body not in bpy.data.objects:
        sys.exit(f"no object {a.body} in {a.blend}")
    try:
        face(bpy.data.objects[a.body], a.spec)
    except Refused as e:
        sys.exit(f"refused: {e}")
    if a.out:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))


if __name__ == "__main__":
    main()
