"""A skeleton read as a body: joints, directions and the way it faces, whatever its bones are called. Used by check_pose.py.

Known: Rigify (its DEF- bones), MakeHuman and MPFB, Mixamo, game engine mannequins, Character Creator, and plain names (UpperArm.L).
Limbs of several bones (twist, upperarm01 and 02) count as one: from joint to joint. What a rig adds for control does not count.
"""
import math, re

from mathutils import Vector

KINDS = (("skip", r"(^|_)(mch|org|vis|ik|fk|pole|ctrl|control|target|tweak|heel|ball|toe|toes|jaw|breast|pec|nub|end)(_|$)|facial|tongue|teeth|forehead|cheek|chin"),
         ("eye", r"^(?!.*(brow|lid|lash|orb|mask|master)).*(^|_)eyes?(_|$)"),
         ("hand", r"metacarpal|palm"),
         ("finger", r"finger|thumb|(^|_)f_|index|(^|_)(middle|mid|ring|pinky|little)(_|$)"),
         ("forearm", r"fore_?arm|lower_?arm|ulna|(^|_)radius|elbow"),
         ("upperarm", r"upper_?arm|humerus|^(l|r|left|right)_?arm$|^arm_?(l|r|left|right)$"),
         ("clavicle", r"clavicle|collar|shoulder|scapula"),
         ("hand", r"hand|wrist"),
         ("shin", r"shin|calf|lower_?leg|low_?leg|tibia|^(l|r|left|right)_?leg$|^leg_?(l|r|left|right)$|foreleg|knee"),
         ("thigh", r"thigh|upper_?leg|up_?leg|femur"),
         ("foot", r"foot|hoof|paw|ankle"),
         ("neck", r"neck|cervi"), ("head", r"^head$|(^|_)head(_|$)|skull"),
         ("spine", r"spine|lumbar|thora|chest|torso|abdomen|waist|(^|_)back(_|$)"),
         ("pelvis", r"pelvis|hips?(_|$)"))


def flat(name):
    n = re.sub(r"^.*:", "", name)
    n = re.sub(r"_+", "_", re.sub(r"[^a-z]", "_", re.sub(r"([a-z])([A-Z])|([A-Z])([A-Z][a-z])", lambda m: f"{m[1] or m[3]}_{m[2] or m[4]}", n).lower())).strip("_")
    return re.sub(r"^(def|cc_base|bip|bip_\w|b)_", "", n)


def part(name):
    n = flat(name)
    return next((k for k, p in KINDS if re.search(p, n)), None)


def side(name):
    w = flat(name).split("_")
    return "L" if {"l", "left"} & set(w) else "R" if {"r", "right"} & set(w) else ""


def angle(a, b):
    return math.degrees(a.angle(b, 0))


def pronation(upper, fore, palm, s, axis):
    """See Body.forearm_turn; from directions alone, so that a pose can be tried before it is made."""
    x = upper.cross(fore) if angle(upper, fore) > 12 else axis
    x = (x - fore * x.dot(fore)) * (1 if s == "L" else -1)
    n = palm - fore * palm.dot(fore)
    if x.length < 1e-4 or n.length < .05:
        return None
    a = math.degrees(math.atan2(x.normalized().cross(n.normalized()).dot(fore.normalized()), x.normalized().dot(n.normalized())))
    return a if s == "L" else -a


SKINNED = {}


def skinned(rig):
    """Names of bones that carry skin; empty when no mesh hangs on them."""
    import bpy
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)]
    key = (hash(tuple(b.name for b in rig.data.bones)), tuple((o.name, len(o.data.vertices), len(o.vertex_groups)) for o in meshes))
    if key not in SKINNED:
        SKINNED[key] = {o.vertex_groups[i].name for o in meshes for i in {g.group for v in o.data.vertices for g in v.groups if g.weight > .01} if i < len(o.vertex_groups)}
    return SKINNED[key]


class Body:
    """bones: {(kind, side): [names, from the trunk outward]}; now: {name: (head, tail)} in the world."""

    def __init__(self, rig, four=False, shift=None):
        """four: walks on four legs. shift: a matrix that brings a hidden source to the place of one of its copies."""
        self.rig, self.four = rig, four
        every = list(rig.data.bones)
        own = [b for b in every if b.name.startswith("DEF-")] or [b for b in every if b.use_deform] or every
        self.bones, self.kind = {}, {}
        for b in own:
            k = part(b.name)
            if k in (None, "skip"):
                continue
            self.kind[b.name] = k
            self.bones.setdefault((k, side(b.name) if k not in ("spine", "neck", "head") else ""), []).append(b.name)
        for s in "LR":      # rigs that name the joints: L_Hip, L_Knee, L_Shoulder, L_Elbow
            for want, have, word in (("thigh", "pelvis", "hip"), ("upperarm", "clavicle", "shoulder")):
                v = [n for n in self.bones.get((have, s), []) if word in n.lower()]
                if v and not self.bones.get((want, s)):
                    self.bones[want, s] = v
                    self.bones[have, s] = [n for n in self.bones[have, s] if n not in v]
        self.toe = {}
        for s in "LR":      # where the toes begin; tails of imported bones point anywhere
            v = self.bones.get(("foot", s), [])
            t = next((c.name for c in rig.data.bones[v[-1]].children if re.search(r"toe|ball", flat(c.name))), None) if v else None
            if t:
                self.toe[s] = t
        self.at0 = {b.name: b.head_local.copy() for b in every}
        up = self._up()
        self.tall = max((p.dot(up) for p in self.at0.values()), default=1) - min((p.dot(up) for p in self.at0.values()), default=0)
        spine = sorted(self.bones.get(("spine", ""), []), key=lambda n: self.at0[n].dot(up))
        arms = [self.at0[v[0]] for (k, s), v in self.bones.items() if k in ("clavicle", "upperarm")]
        if spine and arms and not self.bones.get(("neck", "")):      # Rigify calls its neck and head spine.004 and up
            high = max(a.dot(up) for a in arms)
            over = [n for n in spine if self.at0[n].dot(up) > high - .02 * self.size]
            if over and len(over) < len(spine):
                if not self.bones.get(("head", "")):
                    self.bones["head", ""] = [over.pop()]
                self.bones["neck", ""] = over
                spine = [n for n in spine if n not in over and n not in self.bones["head", ""]]
        self.bones["spine", ""] = spine
        for (k, s), v in self.bones.items():
            if k in ("upperarm", "forearm", "hand", "thigh", "shin", "foot"):
                v.sort(key=lambda n: len(rig.data.bones[n].parent_recursive))
        for (k, s), v in self.bones.items():
            for n in v:
                self.kind[n] = k
        M = shift @ rig.matrix_world if shift else rig.matrix_world
        self.mirrored = M.determinant() < 0
        self.now = {b.name: (M @ b.head, M @ b.tail) for b in rig.pose.bones}
        self.scale = sum(c.length for c in M.to_3x3().col) / 3
        turn = M.to_3x3().normalized()
        self.turn = {b.name: turn @ (b.matrix.to_3x3() @ rig.data.bones[b.name].matrix_local.to_3x3().inverted()).normalized() for b in rig.pose.bones}      # from rest to now
        self.rest = {b.name: (b.head_local.copy(), b.tail_local.copy()) for b in every}
        self.ends()

    def ends(self):
        """Finger tips. The tail of an imported end bone points anywhere, and some rigs add a last bone that carries no skin."""
        have = skinned(self.rig)
        for s in "LR":
            fingers = self.bones.get(("finger", s), [])
            drop = [n for n in fingers if have and n not in have and not any(c.name in have for c in self.rig.data.bones[n].children_recursive) and self.rig.data.bones[n].parent and self.rig.data.bones[n].parent.name in fingers]
            self.bones["finger", s] = [n for n in fingers if n not in drop]
            for n in self.bones["finger", s]:
                b = self.rig.data.bones[n]
                kids = [c.name for c in b.children]
                next_ = next((k for k in kids if k in fingers), None)
                h, t = self.rest[n]
                if next_:
                    end = self.rest[next_][0]
                else:
                    up = b.parent.name if b.parent and b.parent.name in fingers else None
                    before = (h - self.rest[up][0]) if up else None
                    good = before is None or .25 * before.length < (t - h).length < 1.7 * before.length and (t - h).angle(before, 0) < 1.2
                    end = t if good else h + before * .75
                self.rest[n] = (h, end.copy())
                self.now[n] = (self.now[n][0], self.now[n][0] + self.turn[n] @ (end - h) * self.scale)

    def _up(self):
        """Up in the rest pose: from hips (on four legs: feet) to shoulders, along the axis of the rig that lies nearest."""
        pick = lambda ks: [self.at0[v[0]] for (k, s), v in self.bones.items() if k in ks and v]
        hi, lo = pick(("upperarm", "clavicle", "head", "neck")), pick(("foot", "shin") if self.four else ("thigh",)) or pick(("shin", "foot"))
        self.size = max((p.length for p in self.at0.values()), default=1) or 1
        v = sum(hi, Vector()) / len(hi) - sum(lo, Vector()) / len(lo) if hi and lo else Vector((0, 0, 1))
        k = max(range(3), key=lambda k: abs(v[k]))
        return Vector([math.copysign(1, v[k]) if i == k else 0 for i in range(3)])

    def first(self, kind, s=""):
        v = self.bones.get((kind, s)) or []
        return v[0] if v else None

    def joint(self, name, s="", rest=False):
        """shoulder, elbow, wrist, knuckles, hip, knee, ankle, toes, neck, crown, waist, nape"""
        at = self.rest if rest else self.now
        kind = {"shoulder": "upperarm", "elbow": "forearm", "wrist": "hand", "hip": "thigh", "knee": "shin", "ankle": "foot", "neck": "neck"}.get(name)
        if kind:
            b = self.first(kind, s)
            if b:
                return at[b][0]
            above = self.bones.get(({"hand": "forearm", "foot": "shin"}.get(kind), s))      # no hand: the forearm ends at the wrist
            return at[above[-1]][1] if above else None
        if name == "knuckles":
            c, t = self.chains(s)
            f = [x[0] for i, x in enumerate(c) if i != t]
            h = self.bones.get(("hand", s))
            return sum((at[b][0] for b in f), Vector()) / len(f) if f else at[h[0]][1] if h else None
        if name == "toes":
            b = self.bones.get(("foot", s))
            return at[self.toe[s]][0] if s in self.toe else at[b[-1]][1] if b else None
        if name in ("crown", "eyes"):
            b = self.first("head")
            if not b:
                return None
            high = self.tall * (.115 if name == "crown" else .055)      # why: of the length of a person, above the joint of head and neck
            return at[b][0] + (self._up() if rest else self.turn[b] @ self._up() * self.scale) * high
        v = self.bones.get(("spine", ""))
        return None if not v else at[v[0]][0] if name == "waist" else at[v[-1]][1]

    PAIRS = {"upperarm": ("shoulder", "elbow"), "forearm": ("elbow", "wrist"), "hand": ("wrist", "knuckles"), "thigh": ("hip", "knee"), "shin": ("knee", "ankle"), "foot": ("ankle", "toes"),
             "spine": ("waist", "nape"), "head": ("skull", "crown")}

    def way(self, kind, s="", rest=False):
        if kind == "head":
            b = self.first("head")
            if not b:
                return None
            v = self.front0() if self.four else self._up()      # an animal looks along its muzzle
            return v if rest or v is None else self.turn[b] @ v
        a, b = (self.joint(j, s, rest) for j in self.PAIRS[kind])
        if kind == "spine":      # the torso as studies measure it, from hips to shoulders: the pieces of a back differ too much from rig to rig
            p = [self.joint(j, t, rest) for j in ("hip", "shoulder") for t in "LR"]
            if None not in p:
                a, b = (p[0] + p[1]) / 2, (p[2] + p[3]) / 2
        return (b - a).normalized() if a is not None and b is not None and (b - a).length > 1e-9 else None

    def across(self, joint, rest=False):
        """From left to right through both shoulders or hips."""
        a, b = (self.joint(joint, s, rest) for s in "LR")
        return None if a is None or b is None else a - b if self.mirrored and not rest else b - a

    def chains(self, s):
        """[bones of one finger, from the palm outward], and which of them is the thumb."""
        v = self.bones.get(("finger", s), [])
        roots = [n for n in v if not (p := self.rig.data.bones[n].parent) or p.name not in v]
        out = []
        for r in roots:
            c = [r]
            while (k := next((c_.name for c_ in self.rig.data.bones[c[-1]].children if c_.name in v), None)):
                c.append(k)
            out.append(c)
        if not out:
            return [], None
        named = [i for i, c in enumerate(out) if "thumb" in c[0].lower()]
        w = self.joint("wrist", s, True)
        thumb = named[0] if named else min(range(len(out)), key=lambda i: (self.at0[out[i][0]] - w).length) if len(out) == 5 and w is not None else None
        return out, thumb

    def in_order(self, s):
        """Finger chains from the forefinger to the little finger."""
        c, t = self.chains(s)
        ids = [i for i in range(len(c)) if i != t]
        rank = lambda i: next((k for k, w in enumerate(("index|finger_?2|point", "mid", "ring", "pink|little")) if re.search(w, re.sub(r"[^a-z0-9]", "_", c[i][0].lower().rpartition(":")[2]))), None)
        if None not in [rank(i) for i in ids]:
            return sorted(ids, key=rank)
        base = self.at0[c[t][0]] if t is not None else self.at0[c[0][0]]
        return sorted(ids, key=lambda i: (self.at0[c[i][0]] - base).length)

    def palm0(self, s):
        """Which way the palm looks in the rest pose: from the way of the hand and the side of the thumb."""
        c, t = self.chains(s)
        d = self.way("hand", s, True)
        if t is None or d is None or len(c) < 3:
            return None
        row = self.in_order(s)
        to = self.at0[c[row[0]][0]] - self.at0[c[row[-1]][0]]      # along the knuckles; the thumb itself already stands toward the palm
        n = d.cross(to - d * to.dot(d))
        return (n if s == "L" else -n).normalized()

    def hinge0(self, limb, s):
        """The axis an elbow or knee bends about in the rest pose, or None when it is quite straight there."""
        a, b = (self.way(k, s, True) for k in (("upperarm", "forearm") if limb == "elbow" else ("thigh", "shin")))
        return a.cross(b).normalized() if a and b and angle(a, b) > 3 else None

    def forearm_turn(self, s):
        """How far the hand is turned about the forearm, in degrees: 0 with the thumb up and the elbow bent, + palm down, - palm up. None when unknown."""
        n0, h = self.palm0(s), self.first("hand", s)
        a, u = self.way("forearm", s), self.way("upperarm", s)
        if n0 is None or not a or not u:
            return None
        return pronation(u, a, self.turn[h] @ n0, s, self.elbow_axis(s))

    def elbow_axis(self, s):
        """The hinge of the elbow as the upper arm carries it, for an arm too straight to show it."""
        u0, w0, f0 = self.way("upperarm", s, True), self.way("forearm", s, True), self.front0()
        x, plain = u0.cross(w0), u0.cross(f0 or Vector((0, -1, 0)))
        x = x if x.length > .05 and angle(x, plain) < 35 else plain      # an arm quite straight at rest says nothing about its hinge
        return (self.turn[self.first("upperarm", s)] @ x).normalized()

    def ankle_roll(self, s):
        """How far the foot is rolled sideways on the shin, in degrees."""
        b, shin = self.first("foot", s), self.way("shin", s)
        w = self.across("hip", True)
        return abs(90 - angle(self.turn[b] @ w.normalized(), shin)) if b and shin and w else None

    def front0(self):
        """The way it faces in the rest pose."""
        if self.four:      # on four legs: from its hips to its shoulders
            mid = [sum((self.joint(j, s, True) for s in "LR"), Vector()) / 2 if self.across(j, True) is not None else None for j in ("hip", "shoulder")]
            return Vector((mid[1] - mid[0]).to_2d().to_3d()).normalized() if None not in mid else None
        w = self.across("hip", True) or self.across("shoulder", True)
        if w is None:
            return None
        f = self._up().cross(w).normalized()
        toes = [t for t in (self.way("foot", s, True) for s in "LR") if t]
        return -f if toes and sum(toes, Vector()).dot(f) < -.2 else f

    def front(self, bone):
        f = self.front0()
        return self.turn[bone] @ f if f and bone in self.turn else None

    def segments(self):
        """The back from pelvis to chest."""
        return self.bones.get(("spine", ""), [])

    def pitch(self, rest=False):
        """How far each piece of the back leans forward, in degrees, seen from the side of the pelvis."""
        at, w, up = self.rest if rest else self.now, self.across("hip", rest), self.way("spine", "", rest)
        if w is None or up is None:
            return []
        ahead = up.cross(w).normalized()
        rise = w.cross(ahead).normalized()
        return [math.degrees(math.atan2((at[b][1] - at[b][0]).dot(ahead), (at[b][1] - at[b][0]).dot(rise))) for b in self.segments()]

    def sway(self):
        """The same to the side."""
        w, up = self.across("hip"), self.way("spine")
        if w is None or up is None:
            return []
        w = w.normalized(); rise = (up - w * up.dot(w)).normalized()
        return [math.degrees(math.atan2((self.now[b][1] - self.now[b][0]).dot(w), (self.now[b][1] - self.now[b][0]).dot(rise))) for b in self.segments()]

    def bent(self):
        """How much rounder the back is than in the rest pose, in degrees, from its lowest piece to its highest."""
        a, b = self.pitch(), self.pitch(True)
        return (a[-1] - a[0]) - (b[-1] - b[0]) if len(a) > 1 and len(b) > 1 else None

    def skin_of(self, kind, s=""):
        """Bones whose skin belongs to this part: hand, foot and head with all below them, others only themselves."""
        v = list(self.bones.get((kind, s), []))
        if kind in ("hand", "foot", "head"):
            for b in list(v):
                v += [c.name for c in self.rig.data.bones[b].children_recursive]
        return set(v)
