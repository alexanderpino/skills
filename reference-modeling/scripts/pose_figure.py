#!/usr/bin/env python3
"""Pose a person with a skeleton in words of the body: hips on the seat, back round, palm on the wheel, eyes on the road.

For a body that a script, file or add-on brought in (MakeHuman, MPFB, Mixamo, Rigify; body.py reads its bones). The scene has a node
{"id": "Driver", "tags": ["person"], "evidence": {"photo": "p11"}} without a shape; after/people.py brings the body in, hangs it there and poses it:
    import os, bpy
    from pose_figure import pose
    def run(objects, scene):
        with bpy.data.libraries.load("bodies.blend") as (have, get): get.objects = ["DriverRig", "DriverBody"]
        for o in get.objects: bpy.context.scene.collection.objects.link(o)
        rig = bpy.data.objects["DriverRig"]; rig.parent = objects["Driver"]
        pose(rig, os.path.join(os.path.dirname(__file__), "Driver.pose.json"))
Alone, to try: python pose_figure.py Driver.pose.json --rig DriverRig --blend try.blend --out tried.blend

Driver.pose.json, points and directions in the world, metres and degrees; read them off your photos, none has a default that is right:
{"pelvis": {"at": [0, 0, .32], "facing": [0, 1, 0], "torso": 24, "side": 2, "turn": 3, "on": "SeatCushion", "sink": 25, "against": "Backrest"},
            at: middle between both hip joints. torso: how far it leans back in all, from hips to shoulders, as studies and photos give it;
            the pelvis rolls along. side: left hip higher. turn: to the left.
            stand: "L": who stands: as high as this leg, nearly straight, carries; at is then only the place above the floor
            on, sink: goes up or down until thighs and seat press so many mm into that object; against: back until the back touches it
            lie: "back", "front", "left" or "right" is down, with crown: [x, y, 0], the way the head lies; roll: further over; no torso then.
            Hips and shoulders both come down on `on`. On the back with crown [0, 1, 0] his left hand is at +x; on the front at -x
 "back":   {"round": 40, "turn": -6, "side": -3}       round: so much rounder than standing, most of it low: about 10 in a seat with
            lumbar support, 30 on an upright chair, 45 on a stool, 55 slumped or cross-legged (people-and-poses.md)
            turn: chest to the left on the hips, away from the arm that reaches; side: chest leans to its right
 "neck":   {"forward": 15}
 "head":   {"look": "RoadPoint", "tilt": 4, "eyes": 6} look: object or point; tilt: crown to the right, from upright (lying: from the spine);
            eyes: so many degrees are left to the eyes, the head stops short; on: "Pillow": neck and head sink until it is carried
 "Shoulder.L": {"up": 4, "forward": 8}                 an arm that reaches takes its shoulder along
 "Hand.L": {"grip": "SteeringWheel", "at": [-.17, .41, .62], "elbow": [-.5, 0, .3], "fingers": [0, .3, 1]}
            grip: closes the fingers around it one by one; at: near the place of the palm, on the side the palm comes from
            rest: "Door" or "own Thigh.R", "own Upperarm.R" (arms folded): the palm lies on it and each finger comes down until it touches
                  along: .6, from: [0, 1, 0] instead of at: 60% down that arm or leg, the palm coming from there: moves with the limb
            touch: "Button": the tip of the forefinger is at that point
            free: "hangs" (bend: of the elbow, 18), or with at (where the wrist is), elbow and palm. curl: [index, middle, ring, little], else at ease
            elbow: a point it goes toward; up to 50 degrees aside of it when forearm and wrist are more at ease there; swivel: 0 keeps it exactly
            elbow_on: "Door": the elbow lies on that, near the point elbow; shoulder and hand must both be within reach of it
            fingers: which way they point; without it in line with the forearm. palm: which way it faces; without it square to the surface
            tips: {"index": [x, y, z], "thumb": [x, y, z]}: these finger tips there: strings, keys, a pen
 "Foot.L": {"at": [-.12, .85, .02], "knee": [-.2, .5, 1], "toes": [0, 1, .4]}     at: on the floor below the ankle; toes: which way, up when the ball is on a pedal (the heel stands)
            on: "Mattress", "Wall": sole or foot comes to lie on that. instep: true: kneeling, the top of the foot on the floor. without toes: the foot hangs easily from the shin and at is the ankle itself: legs crossed, lying, a leg pulled up}
Limbs stay within what joints do: a forearm that would be wrung, a wrist or ankle that would be folded is told or refused.
Animals: pose_bones(rig, {...}), bone by bone; its form stands at that function.
What is out of reach is refused: people move the seat or lean. Then check_pose.py, and your eyes beside the photos.
"""
import argparse, math, os, re, sys

import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from body import Body, angle, pronation
from common import cli_args, read_json, told

KEYS = {"pelvis": {"at", "facing", "torso", "side", "turn", "on", "sink", "stand", "against", "lie", "crown", "roll"}, "back": {"round", "turn", "side"}, "neck": {"forward"}, "head": {"look", "tilt", "eyes", "on"},
        "Shoulder": {"up", "forward"}, "Hand": {"grip", "rest", "touch", "free", "at", "elbow", "fingers", "palm", "curl", "bend", "tips", "swivel", "along", "from", "elbow_on"}, "Foot": {"at", "knee", "toes", "on", "instep"}}
WRUNG, FOLDED, ROLLED = 95, 68, 28      # why: degrees; a forearm turns 77 to 91 either way (CDC averages); a wrist bends some 60 to 80 and a foot rolls some 20 to 35 at most, and nobody holds the end of that for long
EASE = (22, 28, 34, 40)      # why: degrees in the middle joint of a hand at ease, forefinger to little finger: more toward the little one
UP = Vector((0, 0, 1))


class Refused(ValueError):
    pass


def frame(a, b):
    """Axes from a direction and a second one that need not be square to it."""
    a = a.normalized(); b = b - a * b.dot(a)
    if b.length < 1e-6:
        raise Refused("two directions of one part lie along each other: choose another")
    b.normalize()
    return Matrix((a, b, a.cross(b))).transposed()


class Posing:
    def __init__(self, rig):
        self.rig = rig
        size = [c.length for c in rig.matrix_world.to_3x3().col]
        if rig.matrix_world.determinant() < 0 or max(size) > 1.01 * min(size):
            raise Refused(f"{rig.name} is mirrored or stretched by its scale {[round(x, 3) for x in rig.matrix_world.to_scale()]}. Apply the scale first")
        if rig.animation_data and (rig.animation_data.action or rig.animation_data.nla_tracks or rig.animation_data.drivers):
            print(f"NOTE  {rig.name} came with an animation, which would undo the pose: taken off")
            rig.animation_data_clear()
        rig.data.pose_position = "POSE"
        for b in rig.pose.bones:
            b.matrix_basis = Matrix()
            for c in b.constraints:
                c.mute = True
        self.fresh()
        b = self.body
        lost = [f"{k}.{s}" for k in ("upperarm", "forearm", "thigh", "shin") for s in "LR" if b.way(k, s) is None]
        if lost or b.front0() is None or len(b.segments()) < 1:
            raise Refused(f"bones not found: {', '.join(lost) or 'spine or hips'}. See body.py for the names that are read")
        if len(b.segments()) < 3:
            print(f"NOTE  its back has {len(b.segments())} bones: it can hardly get round")
        dead = [o.name for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers) and (o.hide_viewport or not o.visible_get() or not all(m.show_viewport for m in o.modifiers if m.type == "ARMATURE"))]
        if dead:
            raise Refused(f"{', '.join(dead)}: hidden, or its Armature modifier is switched off in the viewport, so its skin cannot be measured")
        self.meshes = [o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)]
        line = [set([n] + [p.name for p in rig.data.bones[n].parent_recursive]) for n in (b.first("thigh", "L"), b.first("thigh", "R"), b.segments()[-1])]
        both = set.intersection(*line)
        if not both:
            raise Refused("legs and back hang from no common bone, as in a generated Rigify rig, where controls hold them together. Pose its metarig, bound to the body, or a skeleton of deform bones only")
        self.root = max(both, key=lambda n: len(rig.data.bones[n].parent_recursive))
        self.loose = b.segments()[1:]      # the lowest piece goes with the pelvis
        self.skin0()

    def fresh(self):
        bpy.context.view_layer.update()
        self.body = Body(self.rig)

    def skin(self, names):
        """Points of the skin, now, that belong most to these bones."""
        out, dg = [], bpy.context.evaluated_depsgraph_get()
        for o in self.meshes:
            own = {g.index for g in o.vertex_groups if g.name in names}
            if not own:
                continue
            ev = o.evaluated_get(dg)
            if len(ev.data.vertices) != len(o.data.vertices):
                raise Refused(f"{o.name}: something changes the number of points of its skin. Pose first, add that afterwards")
            if o.name not in self.most:
                self.most[o.name] = [max(v.groups, key=lambda g: g.weight if g.group in self.known[o.name] else -1).group if v.groups else -1 for v in o.data.vertices]
            out += [ev.matrix_world @ ev.data.vertices[i].co for i, g in enumerate(self.most[o.name]) if g in own]
        return out

    def skin0(self):
        """What the rest pose tells: height of the ankle above the sole, the palm above the bones."""
        b = self.body
        self.most, self.known = {}, {o.name: {g.index for g in o.vertex_groups if g.name in self.rig.data.bones} for o in self.meshes}
        to3 = self.rig.matrix_world.to_3x3().normalized()
        self.sole, self.palm, self.thick = {}, {}, {}
        for s in "LR":
            e, o = b.joint("elbow", s), (b.joint("wrist", s) - b.joint("elbow", s)).normalized()
            far = sorted((p - e).length for p in self.skin(b.skin_of("upperarm", s) | b.skin_of("forearm", s)) if abs((p - e).dot(o)) < .02)
            self.thick[s] = far[len(far) // 6] - .003 if far else .035      # from the joint to the skin of the elbow
            pts = self.skin(b.skin_of("foot", s))
            u = to3 @ b._up()
            at = b.joint("ankle", s)
            self.sole[s] = max((at - p).dot(u) for p in pts) if pts and at is not None else 0
            n, d = b.palm0(s), b.way("hand", s, True)
            if n is None or d is None:
                continue
            n, d = to3 @ n, to3 @ d
            wrist, k = b.joint("wrist", s), b.joint("knuckles", s)
            mid = wrist + (k - wrist) * .72      # why: the hollow of the hand, where a rim lies, is nearer the knuckles than the wrist
            pts = [p for p in self.skin(set(b.bones.get(("hand", s), []))) if ((p - mid) - n * (p - mid).dot(n)).length < .018]
            self.palm[s] = ((mid - wrist).dot(d), max(((p - mid).dot(n) for p in pts), default=.02), (mid - wrist) - d * (mid - wrist).dot(d))

    # ---------------------------------------------------------------- turning bones
    def spin(self, bone, q):
        """Turn a bone about its own joint, by a turn of the world."""
        p, M = self.rig.pose.bones[bone], self.rig.matrix_world
        w = M @ p.matrix
        at = w.translation.copy()
        p.matrix = M.inverted() @ Matrix.Translation(at) @ q.to_matrix().to_4x4() @ Matrix.Translation(-at) @ w
        self.fresh()

    def orient(self, bone, was, now):
        """Bring a bone from its rest pose so that the frame `was` (in the skeleton at rest) becomes `now` (in the world)."""
        turn = now @ was.transposed()
        self.spin(bone, (turn @ self.body.turn[bone].transposed()).to_quaternion())

    def limb(self, s, high, low, joints, goal, toward, word, hand=None):
        """Two pieces to a point, with the hinge of elbow or knee on the side of `toward`."""
        b = self.body
        a, m, e = (b.joint(j, s) for j in joints)
        l1, l2, d = (m - a).length, (e - m).length, (goal - a).length
        if not abs(l1 - l2) < d < (l1 + l2) * .999:
            raise Refused(f"{word}.{s} cannot get there: {d * 1000:.0f} mm from {joints[0]} to {joints[2]}, and it reaches {abs(l1 - l2) * 1000:.0f} to {(l1 + l2) * 1000:.0f}, quite straight. {joints[0].title()} is at {[round(x, 3) for x in a]}. People move the seat, lean, or bring the shoulder forward; do not stretch the limb")
        x = (goal - a).normalized()
        side_ = toward - a - x * (toward - a).dot(x)
        if side_.length < 1e-4:
            raise Refused(f"{word}.{s}: the point for {joints[1]} lies on the line to the goal, so it says nothing")
        c = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)
        r = l1 * math.sqrt(max(0, 1 - c * c))
        mid = a + x * l1 * c + side_.normalized() * r
        if hand:      # the elbow swings to where the forearm is not wrung and the wrist lies easy, as people do without a thought
            d_, n_, most = hand
            ax = b.elbow_axis(s)

            def cost(t):
                m_ = a + x * l1 * c + (Quaternion(x, math.radians(t)) @ side_).normalized() * r
                turned_ = pronation(m_ - a, goal - m_, n_, s, ax) or 0
                return (max(0, abs(turned_) - 55) / 15) ** 2 + (max(0, angle(goal - m_, d_) - 20) / 15) ** 2 + (t / 30) ** 2
            best = min(range(-int(most), int(most) + 1, 5), key=lambda t: (cost(t), abs(t)))
            mid = a + x * l1 * c + (Quaternion(x, math.radians(best)) @ side_).normalized() * r
        f0 = b.front0()
        for kind, k, p, q in (("elbow" if high == "upperarm" else "knee", high, a, mid), (None, low, mid, goal)):
            d0 = b.way(k, s, True)
            axis0 = b.way(high, s, True).cross(b.way(low, s, True))
            straight = b.way(high, s, True).cross(f0 if high == "upperarm" else -f0)
            axis0 = axis0 if axis0.length > .05 and angle(axis0, straight) < 35 else straight
            self.orient(b.first(k, s), frame(d0, axis0), frame(q - p, (mid - a).cross(goal - mid)))
            b = self.body
        off = (b.joint(joints[2], s) - goal).length
        if off > .003:
            raise Refused(f"{word}.{s} ends {off * 1000:.0f} mm beside its goal: is something else driving these bones?")

    # ---------------------------------------------------------------- parts
    def trunk(self, g):
        from check_pose import lean
        b = self.body
        p, k = g.get("pelvis", {}), g.get("back", {})
        self.lies = p.get("lie")
        if self.lies:
            crown = Vector(p.get("crown", (0, 0, 0))); crown.z = 0
            if self.lies not in ("back", "front", "left", "right") or crown.length < 1e-6:
                raise Refused("pelvis: lie is back, front, left or right, with crown: [x, y, 0], the way the head lies")
            if {"torso", "side", "facing", "stand", "against"} & set(p):
                raise Refused("pelvis: who lies has no torso, side, facing, stand or against: use crown, roll, and the back")
            crown.normalize()
            face = {"back": UP, "front": -UP, "left": crown.cross(UP), "right": UP.cross(crown)}[self.lies]
            q = Quaternion(crown, math.radians(p.get("roll", 0)))
            up, face = crown, q @ face
            q = Quaternion(up, math.radians(p.get("turn", 0)))
        else:
            if abs(p.get("side", 0)) > 40:
                raise Refused("pelvis: a side of more than 40 degrees is somebody who lies: give lie and crown")
            face = Vector(p.get("facing", (0, 1, 0))); face.z = 0; face.normalize()
            up, q = UP, Quaternion(UP, math.radians(p.get("turn", 0))) @ Quaternion(face, math.radians(p.get("side", 0)))
        self.orient(self.root, frame(b._up(), b.front0()), q.to_matrix() @ frame(up, face))
        b = self.body
        across, ahead = b.across("hip").normalized(), q @ face
        n = len(self.loose)
        w = [1.0 if i < n * .55 else .45 for i in range(n)]      # why: sitting down changes the lower back most (people-and-poses.md)
        w = [x / sum(w) for x in w]
        for i, name in enumerate(self.loose):
            along = b.way("spine")
            self.spin(name, Quaternion(across, math.radians(-k.get("round", 0) * w[i])))
            self.spin(name, Quaternion(along, math.radians(k.get("turn", 0) / n)) @ Quaternion(ahead, math.radians(k.get("side", 0) / n)))
            b = self.body
        for s in "LR":
            if g.get(f"Shoulder.{s}"):
                self.shoulder(s, g[f"Shoulder.{s}"])
        for _ in range(0 if self.lies else 4):
            self.spin(self.root, Quaternion(self.body.across("hip").normalized(), math.radians(p.get("torso", 0) - lean(self.body))))
        self.place(p)

    def place(self, p):
        if p.get("at"):
            b = self.body
            hips = (b.joint("hip", "L") + b.joint("hip", "R")) / 2
            self.shift(Vector(p["at"]) - hips)

    def shift(self, d):
        top = self.rig.pose.bones[self.root]
        while top.parent:
            top = top.parent
        M = self.rig.matrix_world
        top.matrix = M.inverted() @ Matrix.Translation(d) @ M @ top.matrix
        self.fresh()

    def seat_skin(self):
        """What somebody sits on: the skin within a hand of the hip joints, not the thigh further on."""
        b, near = self.body, []
        for s in "LR":
            at = b.joint("hip", s)
            near += [p for p in self.skin(b.skin_of("thigh", s) | b.skin_of("pelvis", s) | b.skin_of("pelvis") | {self.root}) if (p - at).length < .105 * b.tall * b.scale]
        return near

    def press(self, what, way, pts, sink):
        """How far to go along `way` until this skin lies `sink` deep in what is there."""
        tree, need = self.tree(what), []
        for q in pts:
            hit = tree.ray_cast(q - way * .4, way)
            if hit[0] is not None:
                need.append((hit[0] - q).dot(way))
        if not need:
            raise Refused(f"nothing of this part of the body is above or before {what}")
        need.sort()
        return need[int(len(need) * .02)] + sink      # why: 2% of the points may lie deeper: folds of the skin

    def face(self, g):
        from check_pose import turned
        b, h = self.body, g.get("head", {})
        v = b.bones.get(("neck", "")) or []
        across = b.across("shoulder").normalized()
        for n in v:
            self.spin(n, Quaternion(across, math.radians(-g.get("neck", {}).get("forward", 0) / len(v))))
        head = self.body.first("head")
        if not head or not h:
            return
        if h.get("on"):
            self.lay_head(h["on"])
            v = []      # the neck lies where it lies; only the head may still turn
        b = self.body
        at = b.joint("eyes")
        eyes = [e for s in ("L", "R", "") for e in b.bones.get(("eye", s), [])]
        if eyes:
            at = sum((b.now[e][0] for e in eyes), Vector()) / len(eyes)
        was = frame(b.front0(), b._up())
        if h.get("look") is not None:
            goal = self.point(h["look"])
            for again in range(2):      # turning the head takes the eyes along
                to = (goal - at).normalized()
                now = b.front(head)
                short = min(h.get("eyes", 0), angle(now, to))
                to_ = (Quaternion(now.cross(to).normalized(), math.radians(angle(now, to) - short)) @ now) if angle(now, to) > .1 else to
                roll = Quaternion(to_, math.radians(h.get("tilt", 0)))
                whole = roll.to_matrix() @ frame(to_, b.way("spine") if self.lies else UP)
                if v and not again:      # the neck does its share
                    part_ = (whole @ was.transposed() @ b.turn[head].transposed()).to_quaternion()
                    for n in v:
                        self.spin(n, Quaternion().slerp(part_, .4 / len(v)))
                self.orient(head, was, whole)
                b = self.body
                at = sum((b.now[e][0] for e in eyes), Vector()) / len(eyes) if eyes else b.joint("eyes")
            far = turned(self.body)[0] or 0
            if far > 85:
                raise Refused(f"head: to look there it would turn {far:.0f} degrees on the chest; a neck does about 80. Turn the chest or the hips along")
            for e in eyes:
                self.spin(e, self.body.front(e).rotation_difference(goal - self.body.now[e][0]))
        elif h.get("tilt"):
            self.spin(head, Quaternion(b.front(head), math.radians(h["tilt"])))

    def lay_head(self, what):
        """Neck and head sink until the head is carried."""
        b, head = self.body, self.body.first("head")
        names, chain = b.skin_of("head"), (b.bones.get(("neck", "")) or []) + [head]
        for _ in range(12):
            b = self.body
            gap = self.press(what, -UP, self.skin(names), .012)
            if abs(gap) < .002:
                return
            lever = b.joint("eyes") - b.now[chain[0]][0]; lever.z = 0
            if lever.length < .02:
                raise Refused(f"head: it stands straight above the shoulders, so it cannot be laid on {what}")
            axis, turn = lever.normalized().cross(UP), math.degrees(math.atan2(-gap, lever.length))
            for n in chain[:-1] or chain:
                self.spin(n, Quaternion(axis, math.radians(max(-12, min(12, turn)) / len(chain[:-1] or chain))))
        raise Refused(f"head: does not come to rest on {what}: {gap * 1000:.0f} mm left. Higher or lower pillow, or raise the chest")

    def point(self, what):
        if isinstance(what, str):
            o = bpy.data.objects.get(what)
            if o is None:
                raise Refused(f"{what}: no such object")
            return sum((o.matrix_world @ Vector(c) for c in o.bound_box), Vector()) / 8 if o.type == "MESH" else o.matrix_world.translation.copy()
        return Vector(what)

    def tree(self, what):
        """BVH of an object with all below it, or of the skin of the figure itself."""
        dg, vs, fs = bpy.context.evaluated_depsgraph_get(), [], []
        if what.startswith("own "):
            from check_pose import Figure
            ids = [self.rig.name] + [o.name for o in self.meshes]
            t = Figure(self.rig.name, "person", ids, dg).skin(what[4:].strip())
            if t is None:
                raise Refused(f"{what}: the figure has no such part. There are: own Head, Neck, Back, Chest, Hips, and with .L or .R Shoulder, Upperarm, Elbow, Forearm, Hand, Thigh, Knee, Shin, Foot, and every bone by its name")
            return t
        o = bpy.data.objects.get(what)
        if o is None:
            raise Refused(f"{what}: no such object")
        for c in [o, *o.children_recursive]:
            if c.type == "MESH" and c not in self.meshes:
                e, k = c.evaluated_get(dg), len(vs)
                vs += [e.matrix_world @ v.co for v in e.data.vertices]
                fs += [[k + i for i in (p.vertices if e.matrix_world.determinant() > 0 else reversed(p.vertices))] for p in e.data.polygons]      # a mirror turns its skin inside out
        if not fs:
            raise Refused(f"{what} has no surface to hold")
        return BVHTree.FromPolygons(vs, fs)

    def along(self, tree, p, n):
        """The axis of what lies in the hand near p: the way its surface runs on furthest."""
        import numpy as np
        spots, u = [], (n.orthogonal()).normalized()
        w = n.cross(u)
        for i in range(48):      # feelers over the surface, 5 cm around
            a = i * math.pi / 24
            for r in (.015, .03, .05):
                q = p + (u * math.cos(a) + w * math.sin(a)) * r
                hit, m, _, d = tree.find_nearest(q)
                if hit is not None and d < .004 + r * .12:
                    spots.append(q - p)
        if len(spots) < 6:
            return None
        A = np.array(spots); val, vec = np.linalg.eigh(A.T @ A)
        return Vector(vec[:, 2]) if val[2] > 2.2 * max(val[1], 1e-12) else None      # flat: no axis

    def hand(self, s, h, wide=0.0):
        given = h
        b = self.body
        if s not in self.palm and not h.get("at") and h.get("free"):      # a hand without fingers hangs in line with its arm
            for k in ("upperarm", "forearm", "hand"):
                for n in b.bones.get((k, s), []):
                    self.rig.pose.bones[n].matrix_basis = Matrix()
            self.fresh(); b = self.body
            a, l1, l2 = b.joint("shoulder", s), (b.joint("elbow", s) - b.joint("shoulder", s)).length, (b.joint("wrist", s) - b.joint("elbow", s)).length
            w = b.across("shoulder"); w.z = 0; w.normalize()
            u = (w * (.16 if s == "R" else -.16) - UP).normalized()
            t_ = Quaternion(w, math.radians(max(8, h.get("bend", 18)))) @ u
            self.limb(s, "upperarm", "forearm", ("shoulder", "elbow", "wrist"), a + u * l1 + t_ * l2, a + u * l1 - UP.cross(w) * .3, "Hand")
            return
        if s not in self.palm:
            raise Refused(f"Hand.{s}: no thumb and fingers found, so nobody knows where its palm is. Five finger chains are needed")
        for k in ("upperarm", "forearm", "hand", "finger"):      # may be a second time: from the rest pose
            for n in b.bones.get((k, s), []):
                self.rig.pose.bones[n].matrix_basis = Matrix()
        self.fresh()
        b = self.body
        way = next((k for k in ("grip", "rest", "touch") if h.get(k)), "free")
        d0, n0 = b.way("hand", s, True), b.palm0(s)
        a = b.joint("shoulder", s)
        l1, l2 = (b.joint("elbow", s) - a).length, (b.joint("wrist", s) - b.joint("elbow", s)).length
        elbow = Vector(h["elbow"]) if h.get("elbow") else None
        if way == "free" and not h.get("at"):      # hangs from the shoulder by its own weight, the palm toward the thigh
            w = b.across("shoulder"); w.z = 0; w.normalize()
            out, ahead_ = w * (1 if s == "R" else -1), UP.cross(w)
            u = (out * (.16 + wide) - ahead_ * .03 - UP).normalized()
            turned_ = Quaternion(w, math.radians(max(8, h.get("bend", 18)))) @ u
            h = {"palm": list(-out - ahead_ * .45), "fingers": list(turned_ - out * .1), "swivel": 0, **h, "at": list(a + u * l1 + turned_ * l2)}
            elbow = a + u * l1 - ahead_ * .3 + out * .05
        if h.get("along") is not None:      # a place on the own body that moves with it
            k = re.match(r"own (upperarm|forearm|thigh|shin)(?:\.([LR]))?$", str(h.get("rest") or h.get("grip")), re.I)
            if not k or not h.get("from"):
                raise Refused(f"Hand.{s}: along goes with own Upperarm.R, Forearm, Thigh or Shin, and with from: the way the palm comes from")
            i, j = {"upperarm": ("shoulder", "elbow"), "forearm": ("elbow", "wrist"), "thigh": ("hip", "knee"), "shin": ("knee", "ankle")}[k[1].lower()]
            i, j = b.joint(i, k[2]), b.joint(j, k[2])
            h = {**h, "at": list(i + (j - i) * h["along"] + Vector(h["from"]).normalized() * .09)}
        if elbow is None or not h.get("at"):
            raise Refused(f"Hand.{s}: give at and elbow")
        at, tree, all_ = Vector(h["at"]), None, None
        x = (at - a).normalized(); far = min((at - a).length, (l1 + l2) * .99); c = (l1 * l1 + far * far - l2 * l2) / (2 * l1 * far)
        aside_ = elbow - a - x * (elbow - a).dot(x)
        line = (at - (a + x * l1 * c + aside_.normalized() * l1 * math.sqrt(max(0, 1 - c * c)))).normalized()      # of the forearm: a hand at ease goes on in it
        d = Vector(h["fingers"]).normalized() if h.get("fingers") else line
        ahead, above, aside = self.palm[s]
        if way in ("grip", "rest"):
            tree = self.tree(h[way])
            hit, m, _, far = tree.find_nearest(at)
            if far > (.06 if way == "grip" else .15):      # why: metres; a point further off says nothing about which side of a rim or thigh
                raise Refused(f"Hand.{s}: {h[way]} is {far * 1000:.0f} mm from at; its nearest place is {[round(v, 3) for v in hit]}. Put at beside the place the palm comes to")
            n = -(at - hit).normalized() if far > .002 else -m
            if h.get("palm"):
                n = Vector(h["palm"]).normalized()
            axis = self.along(tree, hit, -n) if way == "grip" else None
            if axis:      # fingers go across a rim or rod, askew by 30 degrees at most
                e = d - n * d.dot(n); over = e - axis * e.dot(axis)
                if over.length < .15 and h.get("fingers"):
                    raise Refused(f"Hand.{s}: fingers points " + ("the way the palm faces" if abs(d.dot(n)) > .85 else f"along {h[way]}") + f" there. They go across it: {[round(v, 2) for v in axis.cross(n)]} or the other way")
                if over.length < .15:
                    over = axis.cross(n) * (1 if axis.cross(n).dot(at - a) >= 0 else -1); e = over
                skew = max(-.5, min(.5, e.dot(axis) / max(e.length, 1e-6)))
                d = over.normalized() * math.sqrt(1 - skew * skew) + axis * skew
            palm = hit
            all_ = self.rest_of_me(s) if h[way].startswith("own ") else tree
        else:
            if not h.get("palm"):
                raise Refused(f"Hand.{s}: give palm, the way it faces")
            n, palm = Vector(h["palm"]).normalized(), None
        if way == "rest" and abs(d.dot(n)) < .9:      # flat on the surface before in line with the arm
            d = d - n * d.dot(n)
        now = frame(d, n)
        d, n = now.col[0].copy(), now.col[1].copy()
        turn0 = now @ frame(d0, n0).transposed() @ self.rig.matrix_world.to_3x3().normalized().transposed()
        wrist = at.copy() if palm is None else palm - n * (above + .0005) - d * ahead - turn0 @ aside
        if way == "touch":
            wrist = at - d * (b.joint("knuckles", s) - b.joint("wrist", s)).length * 1.8
        for again in range(4):
            for k in b.bones["forearm", s]:
                self.rig.pose.bones[k].matrix_basis = Matrix()
            self.fresh()
            to, swivel = elbow, h.get("swivel", 50)
            if h.get("elbow_on"):
                to, swivel = self.lean_on(s, h["elbow_on"], elbow, a, wrist, l1, l2), 0
            self.limb(s, "upperarm", "forearm", ("shoulder", "elbow", "wrist"), wrist, to, "Hand", (d, n, swivel))
            b = self.body
            x = b.way("forearm", s)      # the forearm takes part of the turn of the hand about its length, else the skin at the wrist is wrung
            q = (now @ frame(d0, n0).transposed() @ b.turn[b.first("hand", s)].transposed()).to_quaternion()
            twist = (2 * math.atan2(Vector((q.x, q.y, q.z)).dot(x), q.w) + math.pi) % (2 * math.pi) - math.pi
            fore = b.bones["forearm", s]
            for k in fore:
                self.spin(k, Quaternion(x, twist * (.6 if len(fore) == 1 else .75 / len(fore))))
            self.orient(self.body.first("hand", s), frame(d0, n0), now)
            if way == "touch" and again < 3:
                self.close(s, way, tree, h.get("curl"))
                tip = self.body.now[self.body.chains(s)[0][self.order(s)[0]][-1]][1]
                if (at - tip).length < .002:
                    break
                wrist += at - tip
                for k in b.bones.get(("finger", s), []):
                    self.rig.pose.bones[k].matrix_basis = Matrix()
                self.fresh()
            elif all_ is not None and way == "rest":      # the ball of the hand and its sides do not sink in either
                pts = [p for p in self.skin({*b.bones.get(("hand", s), []), *(b.chains(s)[0][i][0] for i in self.order(s))}) if (p - self.body.joint("wrist", s)).dot(d) > .02]
                deep = sorted((-(p - near).dot(m) for p in pts[::max(1, len(pts) // 300)] for near, m, _, r in [all_.find_nearest(p)] if r < .06 and (p - near).dot(m) < 0), reverse=True)
                if len(deep) < 4 or deep[3] < .004:
                    break
                wrist -= n * min(deep[3], .03)
            else:
                break
        bend, wrung = angle(self.body.way("forearm", s), self.body.way("hand", s)), self.body.forearm_turn(s) or 0
        if bend > FOLDED or abs(wrung) > WRUNG:
            raise Refused(f"Hand.{s}: " + (f"the wrist would fold {bend:.0f} degrees; {FOLDED} is about all it does" if bend > FOLDED else f"the forearm would turn {abs(wrung):.0f} degrees {'palm down' if wrung > 0 else 'palm up'}; {WRUNG} is about all it does")
                          + f". Put the elbow elsewhere, or let palm or fingers go another way. The forearm goes {[round(v, 2) for v in self.body.way('forearm', s)]}")
        if bend > 45:
            print(f"NOTE  Hand.{s}: its wrist is folded {bend:.0f} degrees. At ease it is nearly straight: move elbow, or let fingers point more the way the forearm goes")
        if way != "touch":
            self.close(s, "grip" if way == "rest" and re.match(r"own (upper_?arm|fore_?arm|wrist)", h["rest"], re.I) else way, all_, h.get("curl"))
        if way == "free" and not given.get("at") and wide < .5:      # not through the own hip
            t = self.rest_of_me(s)
            pts = self.skin({n for k in ("forearm", "hand", "finger") for n in self.body.bones.get((k, s), [])})
            if any(r < .1 and (q - near).dot(m) < -.004 for q in pts[::max(1, len(pts) // 400)] for near, m, _, r in [t.find_nearest(q)]):
                return self.hand(s, given, wide + .06)
        for who, goal in (h.get("tips") or {}).items():
            self.tip(s, who, self.point(goal))

    def lean_on(self, s, what, near, shoulder, wrist, l1, l2):
        """A place for the elbow on a surface that both shoulder and wrist can reach."""
        tree, thick = self.tree(what), self.thick[s]
        e, best = near.copy(), None
        for _ in range(300):
            for c, r in ((shoulder, l1), (wrist, l2)):
                e = c + (e - c).normalized() * r
            hit, m, _, far = tree.find_nearest(e)
            on = hit + m * thick
            off = max((on - e).length, abs((on - shoulder).length - l1), abs((on - wrist).length - l2))
            if best is None or off < best[0]:
                best = off, on.copy()
            e = on
        if best[0] > .008:
            on = best[1]
            raise Refused(f"Hand.{s}: with the elbow on {what} at {[round(v, 2) for v in on]} the shoulder is {((on - shoulder).length - l1) * 1000:+.0f} mm and the wrist {((on - wrist).length - l2) * 1000:+.0f} mm too far (+) or near (-). "
                          f"People bring the shoulder to it: torso, side, Shoulder.{s}; or put the hand (at) elsewhere")
        return best[1]

    def rest_of_me(self, s):
        """The skin of the whole figure without this arm."""
        from check_pose import Figure
        f = Figure(self.rig.name, "person", [self.rig.name] + [o.name for o in self.meshes], bpy.context.evaluated_depsgraph_get())
        arm = {n for k in ("upperarm", "forearm", "hand", "finger") for n in self.body.bones.get((k, s), [])}
        return BVHTree.FromPolygons([p for p, *_ in f.points], [t for t in f.faces if not any(f.points[i][1] in arm for i in t)])

    def tip(self, s, who, goal):
        """One finger tip to a point: each joint in turn, the outer ones only as a finger bends."""
        names = ["index", "middle", "ring", "little"]
        chains, t = self.body.chains(s)
        if who not in names + ["thumb"] or who == "thumb" and t is None:
            raise Refused(f"Hand.{s}: tips knows {', '.join(names)} and thumb")
        c = chains[t if who == "thumb" else self.order(s)[names.index(who)]][-3:]
        n = self.body.turn[self.body.first("hand", s)] @ self.body.palm0(s)
        way = lambda k: self.body.now[c[k]][1] - self.body.now[c[k]][0]

        def flex(k):
            axis = way(k).cross(n).normalized()
            return axis, math.degrees(math.atan2(way(k - 1).cross(way(k)).dot(axis), way(k - 1).dot(way(k))))
        for _ in range(40):
            if len(c) > 1:
                at, end = self.body.now[c[1]][0], self.body.now[c[-1]][1]
                axis, bent = flex(1)
                v, w = (x - axis * x.dot(axis) for x in (end - at, goal - at))
                # how far the tip must be from the first joint says how far the finger is curled
                near, now = (goal - self.body.now[c[0]][0]).length, (end - self.body.now[c[0]][0]).length
                step = max(-12, min(12, (now - near) / max(v.length, 1e-6) * 57))
                self.spin(c[1], Quaternion(axis, math.radians(max(0, min(105, bent + step)) - bent)))
                if len(c) > 2:      # the last joint goes along with the middle one, as its tendon makes it
                    axis, last = flex(2)
                    self.spin(c[2], Quaternion(axis, math.radians(flex(1)[1] * .62 - last)))
            at, end = self.body.now[c[0]][0], self.body.now[c[-1]][1]
            self.spin(c[0], (end - at).rotation_difference(goal - at))
            if (self.body.now[c[-1]][1] - goal).length < .0008:
                break
        off = (self.body.now[c[-1]][1] - goal).length
        if off > .003:
            raise Refused(f"Hand.{s}: the {who} ends {off * 1000:.0f} mm from its point. Move the hand (at, fingers, palm) nearer first")

    def order(self, s):
        return self.body.in_order(s)

    def close(self, s, way, tree, curl):
        """Fingers one by one: around what is held until the skin meets it, or a little curled."""
        b = self.body
        chains, t = b.chains(s)
        hand = b.first("hand", s)
        n = b.turn[hand] @ b.palm0(s)
        for j, i in enumerate(self.order(s)):
            c = [x for x in chains[i]][-3:]
            want = (curl[j] if curl else EASE[j % 4])
            if way == "touch":
                want = 8 if j == 0 else 62
            if way in ("grip", "rest") and tree is not None and not curl:
                self.wrap(c, n, tree, way == "grip", want)
                continue
            for k, bone in enumerate(c):
                part_ = (.55, 1, .55)[k + 3 - len(c)]
                most = (80, 100, 65)[k + 3 - len(c)] if way == "grip" else want * part_
                d = self.body.now[bone][1] - self.body.now[bone][0]
                axis = d.cross(n).normalized() if k == 0 else (self.body.turn[c[0]] @ first)
                if k == 0:
                    first = self.body.turn[c[0]].transposed() @ axis
                self.bend(bone, axis, most, tree, set(c[k:]) if k == len(c) - 1 else {bone}, way)
        if t is not None:
            c = chains[t]
            fingers_ = sum((self.body.now[chains[i][min(1, len(chains[i]) - 1)]][0] for i in self.order(s)[:2]), Vector()) / 2
            for k, bone in enumerate(c[-3:]):
                p, q = self.body.now[bone]
                goal = fingers_ + n * .03
                if tree is not None:
                    goal = tree.find_nearest(q)[0]
                axis = (q - p).cross(goal - p)
                if tree is not None and (at_ := tree.find_nearest(q)) and (q - at_[0]).dot(at_[1]) < 0:
                    axis = -axis      # it starts inside: opening is the other way
                if axis.length > 1e-9:
                    self.bend(bone, axis.normalized(), 0 if tree is not None and (q - at_[0]).dot(at_[1]) < 0 else min((28, 35, 45)[k] if way in ("grip", "rest") else (6, 10, 14)[k], angle(q - p, goal - p)), tree, set(c[-3:][k:]), "thumb")

    def wrap(self, c, n, tree, around_, ease):
        """One finger onto a surface: the knuckle, and the two outer joints together as their tendon makes them. Of all closings the one that lies on best."""
        body = self.body
        at = [body.now[x][0] for x in c]
        hinge = (body.now[c[0]][1] - at[0]).cross(n).normalized()
        long = body.now[c[0]][1] - at[0]
        parts = [self.skin({x}) for x in c]
        parts[0] = [p for p in parts[0] if (p - at[0]).dot(long) > .35 * long.length_squared]      # the web beside the knuckle already lies against the rim
        parts = [p[::max(1, len(p) // 45)] for p in parts]
        if not parts[-1]:
            return

        def cost(a, b):
            qa, qb, qc = (Quaternion(hinge, math.radians(x)) for x in (a, b, .6 * b))
            gaps = []
            for k, pts in enumerate(parts):
                near = 1.0
                for p in pts:
                    if k == 2:
                        p = at[2] + qc @ (p - at[2])
                    if k:
                        p = at[1] + qb @ (p - at[1])
                    p = at[0] + qa @ (p - at[0])
                    hit, m, _, d = tree.find_nearest(p)
                    near = min(near, d if (p - hit).dot(m) >= 0 else -d)
                gaps.append(near)
            deep = sum(max(0, -g - .001) for g in gaps)
            return 6 * deep + max(0, gaps[-1]) + (max(0, gaps[1]) if around_ and len(gaps) > 1 else 0) + (.00004 * abs(b - 60) if around_ else .0004 * abs(b - .5 * ease)) + .00003 * abs(a - 20)
        lo, hi, most = (-15, 85, 100) if around_ else (-25, 48, 55)
        best = min(((cost(a, b), a, b) for a in range(lo, hi + 1, 10) for b in range(4, most + 1, 12)))
        for step in (5, 2):
            _, a0, b0 = best
            best = min([best] + [(cost(a, b), a, b) for a in (a0 - step, a0, a0 + step) for b in (b0 - step, b0, b0 + step) if (a, b) != (a0, b0) and lo <= a <= hi and 2 <= b <= most])
            _, a0, b0 = best
            best = min([best] + [(cost(a, b), a, b) for a in (a0 - step, a0, a0 + step) for b in (b0 - step, b0, b0 + step) if (a, b) != (a0, b0) and lo <= a <= hi and 2 <= b <= most])
        _, a, b = best
        for x, t in zip(c, (a, b, .6 * b) if len(c) > 2 else (a, b)):
            self.spin(x, Quaternion(hinge, math.radians(t)))

    def bend(self, bone, axis, most, tree, skin, way):
        """Turn until the skin touches, or as far as asked."""
        at, a = self.body.now[bone][0], 0.0
        if tree is not None:
            x, long = self.body.now[bone][1] - at, .35 * (self.body.now[bone][1] - at).length
            pts = [p for p in self.skin(skin) if (p - at).dot(x.normalized()) > long]      # the web beside the joint already lies against the rim and says nothing
            pts = pts[::max(1, len(pts) // 150)]

            def deep(x):
                q, worst = Quaternion(axis, math.radians(x)), 1.0
                for p in pts:
                    r = at + q @ (p - at)
                    hit, m, _, d = tree.find_nearest(r)
                    worst = min(worst, d if (r - hit).dot(m) >= 0 else -d)
                return worst
            back = 0
            while pts and deep(back) < -.002 and back > {"rest": -30, "thumb": -48}.get(way, -18):      # it starts inside: open it first
                back -= 3
            a = back
            while a + 3 <= most and (not pts or deep(a + 3) > -.0015):
                a += 3
        else:
            a = most
        if abs(a) > .01:
            self.spin(bone, Quaternion(axis, math.radians(a)))

    def foot(self, s, f, again=0):
        for k in self.body.bones.get(("foot", s), []):
            self.rig.pose.bones[k].matrix_basis = Matrix()
        self.fresh()
        if not (f.get("at") and f.get("knee")):
            raise Refused(f"Foot.{s}: give at and knee")
        knee, joints, b = Vector(f["knee"]), ("hip", "knee", "ankle"), self.body
        if not f.get("toes"):      # hangs from the shin, the toes a little down
            self.limb(s, "thigh", "shin", joints, Vector(f["at"]), knee, "Foot")
            b = self.body
            self.spin(b.first("foot", s), Quaternion(b.way("shin", s).cross(b.way("foot", s)).normalized(), math.radians(-18)))
            if f.get("on") and again < 3:      # and lies on something
                gap = self.press(f["on"], -UP, self.skin(self.body.skin_of("foot", s)), .006)
                self.foot(s, {**f, "at": list(Vector(f["at"]) - UP * gap)}, again + 1)
            return
        d = Vector(f["toes"]).normalized()
        n = UP - d * UP.dot(d)
        if n.length < .05:
            n = -(b.turn[self.root] @ b.front0())
        n = n.normalized() * (-1 if f.get("instep") else 1)
        u, d0 = b._up(), b.way("foot", s, True)
        f0 = frame(d0 - u * d0.dot(u), u)
        self.limb(s, "thigh", "shin", joints, Vector(f["at"]) + n * self.sole[s], knee, "Foot")
        self.orient(self.body.first("foot", s), f0, frame(d, n))
        if pts := self.skin(self.body.skin_of("foot", s)):      # with the toes up the heel stands on the floor, with the heel up the ball
            move = -n * self.press(f["on"], -n, pts, .003) if f.get("on") else UP * (f["at"][2] - min(p.z for p in pts))
            self.limb(s, "thigh", "shin", joints, self.body.joint("ankle", s) + move, knee, "Foot")
            self.orient(self.body.first("foot", s), f0, frame(d, n))
        b = self.body
        shin = b.way("shin", s)
        v, w = (x - shin * x.dot(shin) for x in (b.turn[b.first("shin", s)] @ b.front0(), b.turn[b.first("foot", s)] @ b.front0()))
        if v.length > .3 and w.length > .3 and angle(v, w) > 55:
            raise Refused(f"Foot.{s}: toes point {angle(v, w):.0f} degrees aside of the way the knee goes; they follow it within about 30. Is knee behind the leg? Kneeling, with the top of the foot on the floor: instep: true")
        roll = 0 if f.get("instep") else self.body.ankle_roll(s)
        if roll > ROLLED:      # the sole comes up at one side, as far as the ankle needs
            for t in sorted(range(-90, 91, 3), key=abs):
                self.orient(self.body.first("foot", s), f0, frame(d, Quaternion(d, math.radians(t)) @ n))
                if self.body.ankle_roll(s) <= ROLLED:
                    break
            print(f"NOTE  Foot.{s}: flat on the floor its ankle would roll {roll:.0f} degrees aside; the sole is lifted {abs(t)} degrees at one side. Bring knee and foot nearer above each other, or let it hang (no toes)")

    def tell(self):
        """The angles that comfort studies give, to lay beside them at once."""
        from check_pose import lean, turned
        b, up = self.body, self.body.way("spine")
        inner = lambda v, w: f"{180 - angle(v, w):.0f}"
        pair = lambda k, m: "/".join(inner(b.way(k, s), b.way(m, s)) for s in "LR")
        from_ = lambda v, k: "/".join(f"{angle(v, b.way(k, s)):.0f}" for s in "LR")
        turn, tilt, chest, fore = turned(b)
        say = lambda v: "?" if v is None else f"{v:.0f}"
        print(f"POSED {self.rig.name}: torso {'lies' if self.lies else f'{lean(b):.0f} back'}, {b.bent() or 0:.0f} rounder than standing; left/right: trunk-thigh {from_(up, 'thigh')}, knee {pair('thigh', 'shin')}, "
              f"elbow {pair('upperarm', 'forearm')}, shoulder {from_(-up, 'upperarm')}, wrist {pair('forearm', 'hand')}, forearm turned {'/'.join(say(b.forearm_turn(s)) for s in 'LR')}; "
              f"on the shoulders the head is turned {say(turn)}, tilted {say(tilt)}; chest on hips {say(chest)}")
        at = lambda j: " ".join(str([round(v, 2) for v in b.joint(j, s)]) for s in "LR")
        print(f"  AT  shoulders {at('shoulder')}  elbows {at('elbow')}  wrists {at('wrist')}  knees {at('knee')}  ankles {at('ankle')}  crown {[round(v, 2) for v in b.joint('crown')] if b.joint('crown') else '?'}")

    def shoulder(self, s, h):
        c = self.body.first("clavicle", s)
        if not c:
            print(f"NOTE  Shoulder.{s}: no collar bone in this skeleton")
            return
        ahead = self.body.turn[self.body.segments()[-1]] @ self.body.front0()
        out = (1 if s == "R" else -1)
        self.spin(c, Quaternion(ahead, math.radians(-out * h.get("up", 0))) @ Quaternion(self.body.way("spine"), math.radians(out * h.get("forward", 0))))


def pose_bones(rig, given):
    """Any skeleton, animals above all, bone by bone, in the order given; from the trunk outward. Points in the world:
    {"spine": {"turn": [0, 8, 0]}, "neck": {"aim": [x, y, z]}, "front_foot.L": {"reach": [x, y, z], "bend": [x, y, z]}, "root": {"move": [0, 0, -.05]}}
    aim: the bone, or the chain from it down to  to: "head", points there    reach: this bone begins there; the two bones above it bend, the joint toward bend
    turn: degrees about the axes of the world    move: metres    level: true: keeps the direction it had at rest, as a hoof that stays flat on the ground"""
    view, M = bpy.context.view_layer, rig.matrix_world
    if rig.animation_data:
        rig.animation_data_clear()
    for b in rig.pose.bones:
        b.matrix_basis = Matrix()
    view.update()

    def at(n):
        return M @ rig.pose.bones[n].head

    def spin(n, q):
        w = M @ rig.pose.bones[n].matrix
        o = w.translation.copy()
        rig.pose.bones[n].matrix = M.inverted() @ Matrix.Translation(o) @ q.to_matrix().to_4x4() @ Matrix.Translation(-o) @ w
        view.update()
    for n, g in given.items():
        if n not in rig.pose.bones:
            raise Refused(f"{n}: no such bone. There are: {', '.join(b.name for b in rig.pose.bones)[:600]}")
        if not isinstance(g, dict) or set(g) - {"aim", "to", "reach", "bend", "turn", "move", "level"}:
            raise Refused(f"{n}: knows aim, to, reach, bend, turn, move and level; not {g!r}")
        for k in ("aim", "reach", "bend", "turn", "move"):
            if k in g and not (isinstance(g[k], (list, tuple)) and len(g[k]) == 3):
                raise Refused(f"{n}: {k} is three numbers; not {g[k]!r}")
        if "move" in g:
            w = M @ rig.pose.bones[n].matrix
            rig.pose.bones[n].matrix = M.inverted() @ Matrix.Translation(Vector(g["move"])) @ w
            view.update()
        if "turn" in g:
            for k, a in enumerate(g["turn"]):
                spin(n, Quaternion(Vector([i == k for i in range(3)]), math.radians(a)))
        if "aim" in g:
            if g.get("to") and g["to"] not in rig.pose.bones:
                raise Refused(f"{n}: to: {g['to']} is no bone")
            end = at(g["to"]) if g.get("to") else M @ rig.pose.bones[n].tail
            spin(n, (end - at(n)).rotation_difference(Vector(g["aim"]) - at(n)))
        if "reach" in g:
            low = rig.pose.bones[n].parent
            high = low.parent if low else None
            if not high or "bend" not in g:
                raise Refused(f"{n}: reach needs two bones above it, and bend: where the joint between them goes")
            was = (M @ rig.pose.bones[n].matrix).to_quaternion()
            a, j, goal = at(high.name), at(low.name), Vector(g["reach"])
            l1, l2, d = (j - a).length, (at(n) - j).length, (goal - a).length
            if not abs(l1 - l2) < d < l1 + l2:
                raise Refused(f"{n}: cannot get there: {d * 1000:.0f} mm from {high.name}, which with {low.name} reaches {abs(l1 - l2) * 1000:.0f} to {(l1 + l2) * 1000:.0f}. Lower the trunk, or step nearer")
            x = (goal - a).normalized(); c = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)
            out = Vector(g["bend"]) - a; out -= x * out.dot(x)
            if out.length < 1e-4:
                raise Refused(f"{n}: bend lies on the line to reach")
            knee = a + x * l1 * c + out.normalized() * l1 * math.sqrt(max(0, 1 - c * c))
            spin(high.name, (j - a).rotation_difference(knee - a))
            spin(low.name, (at(n) - at(low.name)).rotation_difference(goal - at(low.name)))
            if g.get("level"):
                spin(n, was @ (M @ rig.pose.bones[n].matrix).to_quaternion().inverted())
        elif g.get("level"):
            rest = (M @ rig.data.bones[n].matrix_local).to_quaternion()
            spin(n, rest @ (M @ rig.pose.bones[n].matrix).to_quaternion().inverted())


def pose(rig, given):
    """Pose an armature. given: a dict, or the path of a .json. Raises Refused with what to change."""
    if isinstance(given, str):
        given = read_json(given)
    for k, v in given.items():
        if not isinstance(v, dict):
            raise Refused(f"{k}: is {{...}} with its words; not {v!r}")
        base = k.partition(".")[0]
        if base not in KEYS or base in ("Shoulder", "Hand", "Foot") and k[-2:] not in (".L", ".R"):
            raise Refused(f"{k}: not a part. Known: pelvis, back, neck, head, Shoulder.L, Hand.L, Foot.L and the same with .R")
        if set(v) - KEYS[base]:
            raise Refused(f"{k}: does not know {', '.join(sorted(set(v) - KEYS[base]))}. It knows {', '.join(sorted(KEYS[base]))}")
        for w, x in v.items():
            proper(f"{k}: {w}", w, x)
        if sum(w in v for w in ("grip", "rest", "touch", "free")) > 1:
            raise Refused(f"{k}: one of grip, rest, touch and free")
    if "at" not in given.get("pelvis", {}):
        raise Refused("pelvis: at is missing, the place between both hip joints")
    off = [(m, m.show_viewport) for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers) for m in o.modifiers if m.type != "ARMATURE"]
    try:
        for m, _ in off:      # subdivision, thickness: back when the pose is there
            m.show_viewport = False
        return posed(rig, given)
    finally:
        for m, on in off:
            m.show_viewport = on
        bpy.context.view_layer.update()


POINTS, DEGREES = {"from", "at", "facing", "crown", "elbow", "knee", "toes", "fingers", "palm"}, {"torso": (-100, 95), "side": (-90, 90), "turn": (-120, 120), "roll": (-60, 60), "round": (-30, 85), "forward": (-40, 60), "up": (-20, 35), "tilt": (-50, 50), "eyes": (0, 30), "sink": (0, 150), "swivel": (0, 90), "bend": (0, 140), "along": (0, 1)}


def proper(where, w, x):
    """The right form, or a sentence that says which."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    point = lambda v: isinstance(v, (list, tuple)) and len(v) == 3 and all(map(number, v))
    if w in POINTS and not point(x):
        raise Refused(f"{where} is three numbers, [x, y, z]; not {x!r}")
    if w in DEGREES and not (number(x) and DEGREES[w][0] <= x <= DEGREES[w][1]):
        raise Refused(f"{where} is a number from {DEGREES[w][0]} to {DEGREES[w][1]}; not {x!r}")
    if w == "curl" and not (isinstance(x, (list, tuple)) and len(x) == 4 and all(number(v) and 0 <= v <= 105 for v in x)):
        raise Refused(f"{where} is four numbers from 0 to 105, forefinger to little finger; not {x!r}")
    if w == "look" and not (isinstance(x, str) or point(x)) or w == "tips" and not (isinstance(x, dict) and all(isinstance(v, str) or point(v) for v in x.values())):
        raise Refused(f"{where} is an object or [x, y, z]; not {x!r}")
    if w in ("on", "against", "elbow_on", "grip", "rest", "touch", "free", "stand", "lie") and not isinstance(x, str):
        raise Refused(f"{where} is a name; not {x!r}")


def posed(rig, given):
    seat, moved, lost = given.get("pelvis", {}), Vector(), []

    def attempt(what, *x):
        """All that is out of reach at once, not one per try."""
        try:
            what(*x)
        except Refused as e:
            lost.append(str(e))
    tipped = 0.0
    for again in range(6 if seat.get("on") or seat.get("against") else 1):
        p = Posing(rig)
        p.trunk(given)
        if tipped:
            p.spin(p.root, Quaternion(Vector(seat["crown"]).cross(UP).normalized(), math.radians(-tipped)))
            p.place(seat)
        p.shift(moved)
        b = p.body
        if s := seat.get("stand"):
            if s not in ("L", "R") or not given.get(f"Foot.{s}", {}).get("at"):
                raise Refused("pelvis: stand is L or R, the leg that carries, and that foot needs its place")
            hip, ankle = b.joint("hip", s), Vector(given[f"Foot.{s}"]["at"]) + UP * p.sole[s]
            long = sum((b.joint(i, s) - b.joint(j, s)).length for i, j in (("hip", "knee"), ("knee", "ankle"))) * .996      # why: a knee at rest is some 10 degrees from straight
            aside = (hip - ankle).to_2d().length
            if aside > long * .5:
                raise Refused(f"pelvis: the hip stands {aside * 1000:.0f} mm beside Foot.{s}, so that leg cannot carry it")
            p.shift(UP * (ankle.z + math.sqrt(long * long - aside * aside) - hip.z))
        lost.clear()
        for s in "LR":
            if given.get(f"Foot.{s}"):
                attempt(p.foot, s, given[f"Foot.{s}"])
        if lost:      # the seat would be judged by legs that hang anywhere
            raise Refused("; ".join(lost))
        step, tip = Vector(), 0
        if seat.get("against"):
            face = Vector(seat.get("facing", (0, 1, 0))); face.z = 0
            step -= face.normalized() * p.press(seat["against"], -face.normalized(), p.skin(b.skin_of("spine")), .01)
        if seat.get("on"):
            sink = seat.get("sink", 20) / 1000
            low = p.press(seat["on"], -UP, p.seat_skin(), sink)
            step -= UP * low
            if p.lies:      # and the shoulders come down too
                chest = p.skin(set(b.segments()[-2:]) | b.skin_of("clavicle", "L") | b.skin_of("clavicle", "R"))
                chest += [q for t in "LR" for q in p.skin(b.skin_of("upperarm", t)) if (q - b.joint("shoulder", t)).length < .045 * b.tall * b.scale]      # not the arm itself, which goes elsewhere later
                high = p.press(seat["on"], -UP, chest, sink * .7)
                tip = math.degrees(math.atan2(high - low, (b.joint("nape") - b.joint("waist")).length))
                tipped += tip
        if step.length < .002 and abs(tip) < .4:
            break
        moved += step
    if seat.get("on") and not p.lies:
        for s in "LR":
            tree, pts = p.tree(seat["on"]), p.skin(p.body.skin_of("thigh", s))
            deep = sorted((hit[0].z - q.z for q in pts for hit in [tree.ray_cast(q + UP * .3, -UP)] if hit[0] is not None), reverse=True)
            deep = deep[min(len(deep) - 1, len(deep) // 50)] if deep else 0
            if deep > seat.get("sink", 20) / 1000 + .045:
                lost.append(f"Foot.{s}: thigh {s} is pressed {deep * 1000:.0f} mm into {seat['on']}, because the knee comes so low: bring that foot forward or up, or sit nearer the edge")
    p.face(given)
    hands = [s for s in "LR" if given.get(f"Hand.{s}")]
    onarm = {s for s in hands if re.match(r"own (upper_?arm|fore_?arm|elbow|hand|wrist)", str(given[f"Hand.{s}"].get("rest", "")), re.I)}
    hands.sort(key=lambda s: s in onarm)      # first the arm that carries the other hand
    early = list(lost)
    for again in range(3 if len(onarm) == 2 else 1):      # folded arms: each lies on the other
        lost[:] = early
        for s in hands:
            attempt(p.hand, s, given[f"Hand.{s}"])
    if given.get("head", {}).get("on"):
        gap = p.press(given["head"]["on"], -UP, p.skin(p.body.skin_of("head")), .012)
        if abs(gap) > .02:
            attempt(p.lay_head, given["head"]["on"])
    p.tell()
    for s in "LR":
        for k in ("Hand", "Foot"):
            if not given.get(f"{k}.{s}"):
                print(f"NOTE  not a word about {k}.{s}: it hangs there as the skeleton came")
    if lost:
        raise Refused("; ".join(lost))
    return p


def main():
    argv = cli_args()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("pose"); ap.add_argument("--rig", required=True); ap.add_argument("--blend"); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.blend and not os.path.exists(a.blend):
        sys.exit(f"{a.blend} does not exist")
    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    rig = bpy.data.objects.get(a.rig)
    if rig is None or rig.type != "ARMATURE":
        sys.exit(f"{a.rig} is no armature. There are: {', '.join(o.name for o in bpy.data.objects if o.type == 'ARMATURE') or 'none'}")
    if not os.path.exists(a.pose):
        sys.exit(f"{a.pose} does not exist")
    try:
        pose(rig, a.pose)
    except Refused as e:
        print("refused:", e)
        return 1
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out), copy=True)
    print(f"RESULT {a.rig} is posed in {a.out}. Look at it beside the photos, from two sides")
    return 0


if __name__ == "__main__":
    told(main)
