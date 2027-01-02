#!/usr/bin/env python3
"""A head that stands up to a close look: shape and movements from scans of real people, with skin, wet eyes, lashes, brows and hair.

usage: make_head.py head.json --out head.blend [--name Head]        then the expression: pose_face.py face.json --blend head.blend --body Head
Needs ICT-FaceKit, a face model made from scans (MIT licence, github.com/ICT-VGL/ICT-FaceKit). The user downloads it; it is not in this skill.

head.json  {"model": "ICT-FaceKit/FaceXModel", "person": 30, "seen_in": "p3; p7", "skin": [0.54, 0.32, 0.235], "iris": [0.16, 0.085, 0.035],
            "hair": {"style": "tied", "dark": 0.8, "red": 0.45}, "brows": {"strands": 340, "wide": 3.6}}
person     a number: another one, another face, nobody who exists. spread: .6, how far from the average; above 1 no human any more
seen_in    photos of people of this age and kind, from sources.md: colours, hairline and brows are read there
skin iris  as linear light, 0 to 1, from the photo. Skin: light about .54 .32 .24, brown .25 .12 .07, dark .09 .04 .025; or {"lab": [62.7, 6.5, 17.7]} from a colour meter
measures   {"nose wide": 41, "upper lip": 10}: mm read off the photo; the nearest face that has them. Or "-10%": against this person without it, so that brothers and sisters stay alike.
           Known: nose wide, nose high, nose out, bridge out, mouth wide, upper lip, lower lip, eyes apart, eye wide, eye tilt, face wide, face high, jaw wide
flush      .6: how red nose, cheeks and ears are. pores: .2 mm deep where they are coarse, nose and inner cheek; a man .25, a woman .15. stubble: 0 to 1, with shadow: .3 below it; or beard
freckles   0 to 1: none, a few on the nose, or all over where the sun comes. moles: [{"at": [-24, -38], "mm": 3, "high": .6}]: mm from between the eyes, to his left and up; high 0 is flat
beard      {"style": "shaven", "days": 1}: this morning 0, yesterday 1. Or full, moustache, goatee, sideburns with "mm": 12, "grey": .2; what is not beard is shaven, days ago
look       raw; "made up": colours evened out, pores and down stay; "retouched": smooth, spots gone, and only with "asked": the words of the user who wants it
hair       style short, loose, tied or none. mm: [sides, top, back] as it hangs. part: none, left, right, middle (his). comb: forward, back, up, side. dark: 0 white to 1 black. red: 0 to 1. strands: 100000
           curl: width of one curl in mm, 0 straight, 60 waves, 25 curls, 5 coils. bald: 0 to 1, temples first. tidy, locks: 0 to 1. fringe: mm above the eyes. tail: loose, bun, braid, with knot [up, back] mm
brows      strands, wide in mm. down: mm lower than the model has them. lashes: .8, of the longest there are
pupils     4.4: mm across; 2.5 in the sun, 5 to 6 in the evening, and wider for what one likes to see
teeth      {"uneven": .3, "worn": .1, "out": {"12": 0, "21": .5}}: mm out of line (0 with braces behind him, 1 or more without a dentist), worn flat (0 at 16, .2 at 40,
           .7 at 85, more on coarse bread before the 18th century), and which are missing or half grown (dentist's numbers: 11 upper front, his right)
lids       {"fold": .6, "crease": .2}: skin over the inner corner of the eye, 0 to 1; crease of the upper lid, 1 as the model has it, 0 none
ears skull neck  .9, .94, [.9, 1.08]: size of the ears, depth of the head, neck long and wide, against the model. iris_spots: 0 to 1, light knots in a ring
throat     0 to 1: how much jaw and neck are one slope, without an edge or a corner under the chin; with neck [short, wide]
soft       0 to 1: full cheeks, no sharp cheekbone or jaw: little tension in the muscles, or a young or round face
scars      [{"from": [30, 20], "to": [34, 6], "mm": 1.5, "high": .3}]: mm from between the eyes, to his left and up. No hair grows there
cleft      {"side": "left", "scar": .4, "uneven": .4}: a cleft lip after the operation: line from lip to nostril, lip a little short, wing of the nose lower
patches    {"where": ["eyes", "mouth"], "size": .5, "side": "both", "white_hair": .5}: skin without pigment (vitiligo). Also nose, forehead, chin, cheeks, ears; one side only is another kind, that stops at the middle
at         where the middle between the eyes is, in metres; it looks along -y
Makes Head Rig (neck and skull: "head" in face.json holds it), Head (skin, with 53 movements as shape keys), Head Eyes, Head Teeth, Head Gums, Head Mouth (inside of the cheeks), Head Tear and strands: Head Lashes, Head Brows, Head Hair, Head Down.
In face.json: "follow": ["Head Teeth", "Head Gums", "Head Mouth", "Head Tear", "Head Lashes", "Head Brows", "Head Hair", "Head Down"], "eyes": "Head Eyes".
A head and a bust, no body: the collar hides where it meets one. A likeness of somebody is another job, and needs his consent.
"""
import argparse, glob, os, re, sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import cli_args, read_json, text
from pose_face import Refused, parts

# why: 68 landmarks of the model by vertex number, from its own documentation: jaw 0-16, brows 17-26, nose 27-35, eyes 36-47, lips 48-67
MARK = [1225, 1888, 1052, 367, 1719, 1722, 2199, 1447, 966, 3661, 4390, 3927, 3924, 2608, 3272, 4088, 3443, 268, 493, 1914, 2044, 1401, 3615, 4240, 4114, 2734, 2509, 978, 4527, 4942, 4857, 1140, 2075, 1147,
        4269, 3360, 1507, 1542, 1537, 1528, 1518, 1511, 3742, 3751, 3756, 3721, 3725, 3732, 5708, 5695, 2081, 0, 4275, 6200, 6213, 6346, 6461, 5518, 5957, 5841, 5702, 5711, 5533, 6216, 6207, 6470, 5517, 5966]
KEYS = {"model", "person", "spread", "seen_in", "skin", "iris", "flush", "freckles", "stubble", "shadow", "pores", "hair", "brows", "lashes", "pupils", "teeth", "at", "beard", "moles", "look", "asked", "measures", "lids", "ears", "skull", "neck", "iris_spots", "scars", "cleft", "patches", "soft", "throat"}
# why: what makes one face differ from another is distance, not type. Two landmarks each and the axis (0 across, 1 depth, 2 height); al: the outside of the wings of the nose, looked up
SIZES = {"nose wide": ("alr", "all", 0), "nose high": (33, 27, 2), "nose out": (33, 30, 1), "bridge out": ("eye", 27, 1), "mouth wide": (48, 54, 0), "upper lip": (62, 51, 2), "lower lip": (57, 66, 2), "eyes apart": (39, 42, 0), "eye wide": (36, 39, 0),
         "eye tilt": (39, 36, 2), "face wide": (1, 15, 0), "face high": (8, 27, 2), "jaw wide": (4, 12, 0)}

# why: skin loses its pigment first around the openings of the face. Middle (landmarks) and half width and height in mm
AREAS = {"eyes": ((36, 39, 41, 38), 21, 15), "mouth": ((48, 54, 51, 57), 32, 17), "nose": ((30, 33), 13, 13), "forehead": ((19, 24), 30, 20), "chin": ((8, 57), 20, 12), "cheeks": ((2, 48), 20, 24), "ears": ((0, 1), 16, 26)}


def lab(v):
    """CIELAB (D65) to linear light."""
    y = (v[0] + 16) / 116; f = np.array((y + v[1] / 500, y, y - v[2] / 200)); X = np.where(f > 6 / 29, f ** 3, (f - 4 / 29) * 3 * (6 / 29) ** 2) * (.9505, 1, 1.089)
    return [float(max(c, .001)) for c in np.array(((3.2406, -1.5372, -.4986), (-.9689, 1.8758, .0415), (.0557, -.204, 1.057))) @ X]


def check(d):
    odd = set(d) - KEYS
    if odd:
        raise Refused(f"unknown: {', '.join(sorted(odd))}")
    if not os.path.isfile(os.path.join(str(d.get("model", "")), "generic_neutral_mesh.obj")):
        raise Refused(f"model: no generic_neutral_mesh.obj in {d.get('model')}. Let the user download ICT-FaceKit (github.com/ICT-VGL/ICT-FaceKit, MIT) and give its folder FaceXModel")
    if not isinstance(d.get("person"), int):
        raise Refused("person: a whole number, another one for every face in the scene")
    if not re.search(r"\b[a-z]+\d+\b", str(d.get("seen_in", ""))):
        raise Refused("seen_in: photos of people like this one, from sources.md. Colours, hairline and brows are read there, not thought up")
    if not 0 < d.get("spread", .6) <= 1:
        raise Refused("spread: above 0 to 1. Further from the average than that, scans of people say nothing")
    if isinstance(d.get("skin"), dict):
        v = d["skin"].get("lab", ())
        if len(v) != 3 or not (15 <= v[0] <= 85 and 0 < v[1] < 25 and 0 < v[2] < 35):
            raise Refused("skin: {\"lab\": [L, a, b]} as a colour meter gives it: L 15 to 85, a and b above 0")
        d["skin"] = lab(v)
    m = d.get("measures", {})
    if set(m) - set(SIZES) or not all(isinstance(v, (int, float)) or re.fullmatch(r"[+-]\d+(\.\d+)?%", str(v)) for v in m.values()):
        raise Refused(f"measures: mm on the face, read off the photo, or \"-10%\" against this person without it: {', '.join(SIZES)}")
    c = d.get("cleft", {"side": "left"})
    if set(c) - {"side", "scar", "uneven"} or c.get("side") not in ("left", "right", "both") or not all(0 <= c.get(k, 0) <= 1 for k in ("scar", "uneven")):
        raise Refused("cleft: a cleft lip after the operation: side left, right (his) or both, scar 0 to 1, uneven 0 to 1")
    for c in d.get("scars", []):
        if set(c) - {"from", "to", "mm", "high"} or any(len(c.get(k, ())) != 2 for k in ("from", "to")) or not .3 <= c.get("mm", 1) <= 8 or not -1 <= c.get("high", 0) <= 1:
            raise Refused("scars: from and to [mm to his left, mm up] from between the eyes, mm .3 to 8 wide, high -1 sunken to 1 raised")
    c = d.get("patches", {"where": ["eyes"]})
    if set(c) - {"where", "size", "side", "white_hair"} or not c.get("where") or set(c["where"]) - set(AREAS) or c.get("side", "both") not in ("both", "left", "right") or not 0 <= c.get("size", .5) <= 1 or not 0 <= c.get("white_hair", 0) <= 1:
        raise Refused(f"patches (skin that lost its pigment): where, some of {', '.join(AREAS)}; size 0 to 1; side both, left or right; white_hair 0 to 1")
    v = d.get("lids", {})
    if set(v) - {"fold", "crease"} or not all(0 <= x <= 1 for x in v.values()) or not 0 <= d.get("iris_spots", 0) <= 1 or not all(0 <= d.get(k, 0) <= 1 for k in ("soft", "throat")):
        raise Refused("soft and throat 0 to 1. lids: fold 0 to 1, the skin over the inner corner; crease 1 to 0, 0 is an upper lid without one. iris_spots 0 to 1")
    if not all(.75 <= d.get(k, 1) <= 1.2 for k in ("ears", "skull")) or len(d.get("neck", (1, 1))) != 2 or not all(.7 <= x <= 1.3 for x in d.get("neck", (1, 1))):
        raise Refused("ears (size) and skull (front to back): .75 to 1.2 of what the model has; neck [long, wide] .7 to 1.3")
    for k in ("skin", "iris"):
        v = d.get(k)
        if not (isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(x, (int, float)) and 0 < x < 1 for x in v)):
            raise Refused(f"{k}: three numbers between 0 and 1, linear light, measured on the photo")
    r, g, b = d["skin"]
    if not (r > g > b and r < .75):      # why: of all measured skin red is reflected most and blue least, and never more than about .7
        raise Refused(f"skin {d['skin']}: no skin reflects like that: red most, blue least, below .75. Are these screen values (sRGB)? Make them linear")
    t = d.get("teeth", {})
    if set(t) - {"uneven", "worn", "out"} or not 0 <= t.get("uneven", .3) <= 2 or not 0 <= t.get("worn", .1) <= 1:
        raise Refused("teeth: uneven 0 to 2 (mm out of line), worn 0 to 1, out {number of the tooth: how far it is out, 0 gone to 1}")
    if any(not re.fullmatch(r"[1-4][1-8]", str(k)) or not 0 <= v <= 1 for k, v in t.get("out", {}).items()):
        raise Refused("teeth: out: numbers as dentists have them: 11 and 21 the upper front ones, his right and left, 31 and 41 below them, then 12, 13 outward; 0 is gone, .5 half grown")
    b = d.get("beard", {})
    if set(b) - {"style", "days", "mm", "grey", "dark", "red"} or b and b.get("style") not in ("shaven", "full", "moustache", "goatee", "sideburns") or not 0 <= b.get("days", 1) <= 14 or not 1 <= b.get("mm", 12) <= 60 or not 0 <= b.get("grey", 0) <= 1:
        raise Refused("beard: style shaven, full, moustache, goatee or sideburns; days since shaving 0 to 14; mm 1 to 60; grey 0 to 1; dark and red as for hair")
    for m in d.get("moles", []):
        if set(m) - {"at", "mm", "high"} or len(m.get("at", ())) != 2 or not .5 <= m.get("mm", 0) <= 8 or not 0 <= m.get("high", 0) <= 3:
            raise Refused(f"moles: {m}: at [mm to his left, mm up] from between the eyes, mm .5 to 8 across, high 0 to 3")
    if len(d.get("moles", [])) > 20 or not 0 <= d.get("freckles", .1) <= 1:
        raise Refused("20 moles at most, freckles 0 to 1")
    if d.get("look", "raw") not in ("raw", "made up", "retouched"):
        raise Refused("look: raw, made up or retouched")
    if d.get("look") == "retouched" and len(str(d.get("asked", "")).split()) < 3:
        raise Refused("retouched without asked: smooth skin is a style that somebody asks for, in his words. Otherwise it is skin that is not finished")
    h = d.get("hair", {}); mm = h.get("mm", (20, 20))
    if set(h) - {"style", "mm", "dark", "red", "strands", "part", "comb", "curl", "tidy", "locks", "fringe", "bald", "tail", "knot"} or h.get("style", "none") not in ("short", "loose", "tied", "none") or h.get("part", "none") not in ("none", "left", "right", "middle") or h.get("comb", "side") not in ("forward", "back", "up", "side") or h.get("tail", "loose") not in ("loose", "bun", "braid"):
        raise Refused("hair: style short, loose, tied or none; part none, left, right or middle; comb forward, back, up or side; tail loose, bun or braid. Another hairstyle: strands or cards of your own on Head")
    if h.get("comb") == "side" and h.get("part", "none" if h.get("style") == "short" else "middle") == "none":
        raise Refused("hair: combed aside from where? Give part left, right or middle")
    if not (isinstance(mm, (list, tuple)) and 1 <= len(mm) <= 3 and all(1 <= v <= 700 for v in mm)) or h.get("curl", 0) and not 3 <= h["curl"] <= 120 or not all(0 <= h.get(k, 0) <= 1 for k in ("bald", "tidy", "locks", "dark", "red")):
        raise Refused("hair: mm [sides, top, back] as it hangs, 1 to 700; curl is the width of one curl, 3 to 120 mm, 0 straight; bald, tidy, locks, dark and red 0 to 1")


def load(folder, cache):
    """Points of every shape, and faces, uvs, material per face of the neutral one."""
    if not os.path.exists(cache):
        out = {}
        for f in sorted(glob.glob(os.path.join(folder, "*.obj"))):
            out[os.path.basename(f)[:-4]] = np.array([l.split()[1:4] for l in text(f).splitlines() if l.startswith("v ")], np.float32)
        np.savez(cache, **out)
    Z = dict(np.load(cache))
    faces, uvs, mats, vt, now = [], [], [], [], ""
    for l in text(os.path.join(folder, "generic_neutral_mesh.obj")).splitlines():
        w = l.split()
        if w[:1] == ["vt"]:
            vt.append([float(x) for x in w[1:3]])
        elif w[:1] == ["usemtl"]:
            now = w[1]
        elif w[:1] == ["f"]:
            q = [x.split("/") for x in w[1:]]
            faces.append([int(x[0]) - 1 for x in q]); uvs.append([int(x[1]) - 1 for x in q]); mats.append(now)
    return Z, faces, uvs, np.array(vt), mats


def within(poly, p):
    """Which points lie in a polygon."""
    x, y, c = p[:, 0], p[:, 1], np.zeros(len(p), bool)
    for (x1, y1), (x2, y2) in zip(poly, np.roll(poly, -1, 0)):
        c ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-15) + x1)
    return c


class Nodes:
    """Short words for making a material."""

    def __init__(self, name):
        self.m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        self.m.use_nodes = True
        self.N, self.L = self.m.node_tree.nodes, self.m.node_tree.links.new
        self.N.clear()
        self.out = self.N.new("ShaderNodeOutputMaterial")
        self.p = self.N.new("ShaderNodeBsdfPrincipled")
        self.L(self.p.outputs[0], self.out.inputs[0])

    def new(self, kind, **kw):
        n = self.N.new("ShaderNode" + kind)
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    def put(self, socket, v):
        if hasattr(v, "is_output"):
            self.L(v, socket)
        else:
            socket.default_value = v

    def set(self, **kw):
        for k, v in kw.items():
            self.put(self.p.inputs[k.replace("_", " ")], v)

    def math(self, op, a, b=0):
        n = self.new("Math", operation=op)
        self.put(n.inputs[0], a); self.put(n.inputs[1], b)
        return n.outputs[0]

    def mix(self, f, a, b):
        n = self.new("Mix", data_type="RGBA")
        for s, v in ((n.inputs[0], f), (n.inputs[6], a), (n.inputs[7], b)):
            self.put(s, v)
        return n.outputs[2]

    def ramp(self, v, a, b):
        n = self.new("MapRange", interpolation_type="SMOOTHSTEP")
        self.put(n.inputs[0], v); n.inputs[1].default_value = a; n.inputs[2].default_value = b
        return n.outputs[0]

    def attr(self, name, vector=False):
        return self.new("Attribute", attribute_name=name).outputs["Vector" if vector else "Fac"]

    def noise(self, at, scale, detail=4, rough=.55, twist=0):
        n = self.new("TexNoise")
        self.put(n.inputs["Vector"], at)
        for k, v in (("Scale", scale), ("Detail", detail), ("Roughness", rough), ("Distortion", twist)):
            n.inputs[k].default_value = v
        return n.outputs[0]

    def film(self, ior, rough):
        """A thin wet layer: a reflection, and else clear."""
        g, t, f, s = self.new("BsdfAnisotropic"), self.new("BsdfTransparent"), self.new("Fresnel"), self.new("MixShader")
        g.inputs["Roughness"].default_value = rough; f.inputs[0].default_value = ior
        self.L(f.outputs[0], s.inputs[0]); self.L(t.outputs[0], s.inputs[1]); self.L(g.outputs[0], s.inputs[2])
        return s.outputs[0]


def rgb(c, k=(1, 1, 1)):
    return tuple(min(1.0, a * b) for a, b in zip(c, k)) + (1,)


def skin(d, lips, moles=(), scars=(), patches=None):
    n, B = Nodes("skin"), d["skin"]; tan = 1 - min(1, max(0, (B[0] - .07) / .3))      # 1 very dark: blood shows less through it, light goes in less deep, and lips are lighter or browner beside it
    marks, ridge, lost = 0, 0, 0; look = d.get("look", "raw"); even, deep_ = {"raw": (0, 1), "made up": (.65, .9), "retouched": (.8, .35)}[look]
    at = n.attr("rest", True)
    # why: the red of a lip ends at a line, with a light, raised rim along the upper one. Painted per point of the mesh it fades out over 3 mm, like lipstick that was wiped
    img, c, size = lips; xyz, uv, tex, rg = n.new("SeparateXYZ"), n.new("CombineXYZ"), n.new("TexImage", image=img, extension="CLIP", interpolation="Cubic"), n.new("SeparateColor"); n.put(xyz.inputs[0], at)
    for i, o in ((0, 0), (1, 2)):
        n.put(uv.inputs[i], n.math("ADD", n.math("DIVIDE", n.math("SUBTRACT", xyz.outputs[o], c[i]), size[i]), .5))
    n.put(tex.inputs[0], uv.outputs[0]); n.put(rg.inputs[0], tex.outputs[0]); near = n.attr("muzzle")
    lip, rim, deep = (n.math("MULTIPLY", rg.outputs[i], near) for i in range(3))
    col = n.mix(n.ramp(n.noise(at, 28, 5), .3, .7), rgb(B, (.9, .84, .8)), rgb(B, (1.06, 1.08, 1.1)))      # why: skin is blotched, more in green and blue than in red: blood
    col = n.mix(n.math("MULTIPLY", n.ramp(n.noise(at, 160, 5, .7), .45, .7), .6), col, rgb(B, (1.02, .82, .78)))
    col = n.mix(n.math("MULTIPLY", n.attr("red"), d.get("flush", .8) * (1 - .7 * tan)), col, rgb(B, (1, .62, .58)))
    col = n.mix(n.math("MULTIPLY", n.attr("dark"), .55), col, rgb(B, (.74, .6, .62)))      # around the eyes the skin is thin
    col = n.mix(n.math("MULTIPLY", n.attr("pale"), .5), col, rgb(B, (1.02, 1.03, .88)))      # why: bone lies close under the forehead: less blood, yellower
    col = n.mix(n.math("MULTIPLY", n.attr("cool"), .5), col, rgb(B, (.88, .93, .97)))      # and jaw and chin are cooler, by the roots of hair below the skin
    f_ = d.get("freckles", .1); jog = n.new("VectorMath", operation="ADD"); n.put(jog.inputs[0], at); w_ = n.new("TexNoise"); n.put(w_.inputs["Vector"], at); w_.inputs["Scale"].default_value = 300
    k_ = n.new("VectorMath", operation="SCALE"); n.put(k_.inputs[0], w_.outputs["Color"]); k_.inputs["Scale"].default_value = .0022; n.put(jog.inputs[1], k_.outputs[0])      # no freckle is round
    for scale, big, tint in ((230, .27, (.74, .55, .43)), (400, .31, (.66, .46, .35)), (680, .36, (.78, .6, .48))):      # why: they come in all sizes and shades, and run together where there are many
        v = n.new("TexVoronoi"); n.put(v.inputs["Vector"], jog.outputs[0]); v.inputs["Scale"].default_value = scale; c_ = n.new("SeparateColor"); n.put(c_.inputs[0], v.outputs["Color"])
        there = n.math("LESS_THAN", c_.outputs[0], n.math("MULTIPLY", n.attr("sun"), .95 * f_ ** 1.2)); size = n.math("ADD", n.math("MULTIPLY", c_.outputs[1], big), .08)
        spot = n.math("MULTIPLY", there, n.math("SUBTRACT", 1, n.ramp(n.math("DIVIDE", v.outputs["Distance"], size), .45, 1.1)))
        col = n.mix(n.math("MULTIPLY", spot, .9 * (1 - .55 * even)), col, rgb(B, tint))
    col = n.mix(n.math("MULTIPLY", n.attr("beard"), d.get("shadow", 0)), col, rgb(B, (.55, .56, .6)))
    if d.get("beard"):      # why: shaven is not bare. The roots show through as grey-blue dots, one per hair, about one to a square millimetre
        v = n.new("TexVoronoi"); n.put(v.inputs["Vector"], at); v.inputs["Scale"].default_value = 1000; dark_ = d["beard"].get("dark", d.get("hair", {}).get("dark", .8))
        dots = n.math("MULTIPLY", n.attr("beard"), n.math("SUBTRACT", 1, n.ramp(v.outputs["Distance"], .12, .42)))
        col = n.mix(n.math("MULTIPLY", dots, .75 * dark_ * (1 - .7 * even)), col, rgb(B, (.42, .45, .52))); col = n.mix(n.math("MULTIPLY", n.attr("beard"), .22 * dark_), col, rgb(B, (.62, .66, .72)))
    for a, b, mm, high in scars:      # why: a scar has no pores, no hair and hardly any blood: paler, smoother, a little raised or sunken
        a, b = np.array(a), np.array(b); v, w = n.new("VectorMath", operation="SUBTRACT"), n.new("VectorMath", operation="DOT_PRODUCT"); n.put(v.inputs[0], at); v.inputs[1].default_value = a; n.put(w.inputs[0], v.outputs[0]); w.inputs[1].default_value = (b - a) / max((b - a) @ (b - a), 1e-12)
        s = n.new("VectorMath", operation="SCALE"); s.inputs[0].default_value = b - a; n.put(s.inputs["Scale"], n.math("MINIMUM", n.math("MAXIMUM", w.outputs["Value"], 0), 1)); far = n.new("VectorMath", operation="DISTANCE"); n.put(far.inputs[0], v.outputs[0]); n.put(far.inputs[1], s.outputs[0])
        r = n.math("ADD", n.math("DIVIDE", far.outputs["Value"], mm / 2000), n.math("MULTIPLY", n.math("SUBTRACT", n.noise(at, 700, 2), .5), .7)); on = n.math("SUBTRACT", 1, n.ramp(r, .55, 1.25)); marks = n.math("MAXIMUM", marks, on); ridge = n.math("ADD", ridge, n.math("MULTIPLY", on, high))
    if scars:
        col = n.mix(n.math("MULTIPLY", marks, .8 * (1 - .8 * even)), col, rgb(B, (1.2, 1.28, 1.28) if tan < .5 else (1.5, 1.45, 1.4)))
    if patches:
        img, c0, wide = patches; uv = n.new("CombineXYZ"); tex = n.new("TexImage", image=img, extension="CLIP", interpolation="Cubic")
        for i, o in ((0, 0), (1, 2)):
            n.put(uv.inputs[i], n.math("ADD", n.math("DIVIDE", n.math("SUBTRACT", xyz.outputs[o], c0[i]), wide), .5))
        n.put(tex.inputs[0], uv.outputs[0]); lost = n.math("MULTIPLY", n.math("MULTIPLY", tex.outputs[0], n.math("LESS_THAN", xyz.outputs[1], .1)), 1 - .85 * even)
        bare = n.mix(n.math("MULTIPLY", n.attr("red"), .5), n.mix(n.ramp(n.noise(at, 90, 4), .3, .7), (.56, .37, .31, 1), (.64, .45, .39, 1)), (.60, .32, .28, 1)); col = n.mix(n.math("MULTIPLY", lost, .96), col, bare)
    if even:      # why: foundation hides colour, not shape: pores, down and fine lines stay to be seen
        col = n.mix(even, col, rgb(B, (1, .97, .94)))
        col = n.mix(n.math("MULTIPLY", n.attr("red"), .3), col, rgb(B, (1, .72, .68)))
    bumps = 0
    for x, y, z, mm, high in moles if look != "retouched" else ():
        far = n.new("VectorMath", operation="DISTANCE"); n.put(far.inputs[0], at); far.inputs[1].default_value = (x, y, z)
        r = n.math("DIVIDE", far.outputs["Value"], mm / 2000); r = n.math("ADD", r, n.math("MULTIPLY", n.math("SUBTRACT", n.noise(at, 900, 2), .5), .5))
        dark = n.math("SUBTRACT", 1, n.ramp(r, .7, 1.15)); col = n.mix(n.math("MULTIPLY", dark, .8 if high < 1 else .5), col, n.mix(n.ramp(n.noise(at, 1400, 3), .3, .7), rgb(B, (.3, .19, .14)), rgb(B, (.46, .3, .23))))
        if high:
            dome = n.math("SQRT", n.math("MAXIMUM", n.math("SUBTRACT", 1, n.math("MULTIPLY", r, r)), 0)); bumps = n.math("ADD", bumps, n.math("MULTIPLY", dome, high / d.get("pores", .2)))
    col = n.mix(n.math("MULTIPLY", n.attr("scalp"), .85 if d.get("hair", {}).get("style", "none") != "none" else 0), col, rgb(B, (.3, .25, .22)))
    red = n.mix(n.ramp(n.noise(at, 420, 4, .6), .3, .7), rgb(B, (.72 + .4 * tan, .42 + .45 * tan, .5 + .6 * tan)), rgb(B, (.58 + .25 * tan, .31 + .3 * tan, .4 + .4 * tan)))
    if patches:
        red = n.mix(n.math("MULTIPLY", lost, .85), red, (.62, .30, .28, 1))
    red = n.mix(n.math("MULTIPLY", deep, .7), rgb(B, (.79 - .02 * tan, .52 + .15 * tan, .57 + .15 * tan)), red)      # paler at the edge, redder where the lips meet
    col = n.mix(n.math("MULTIPLY", rim, .35), col, rgb(B, (1.1, 1.08, 1.06)))
    col = n.mix(n.math("MULTIPLY", lip, .9), col, red)
    if scars:
        col = n.mix(n.math("MULTIPLY", n.math("MULTIPLY", marks, lip), .35), col, rgb(B, (1.05, .95, .95)))
    # why: light goes some millimetres into skin, red three times as far as green; without it a face is plaster
    n.set(Base_Color=col, Subsurface_Weight=1, Subsurface_Radius=(1, .32, .18), Subsurface_Scale=.0035 * (1 - .6 * tan), IOR=1.4, Specular_IOR_Level=.45)
    n.p.subsurface_method = "RANDOM_WALK_SKIN"
    rough = n.mix(n.ramp(n.noise(at, 130, 5, .7), .35, .65), (.3, .3, .3, 1), (.58, .58, .58, 1))
    rough = n.mix(n.math("MULTIPLY", n.attr("oil"), .6), rough, (.27, .27, .27, 1))      # forehead, nose and chin are oilier and shine more
    n.set(Roughness=n.mix(lip, rough, (.33, .33, .33, 1)))
    pore = n.new("TexVoronoi", feature="SMOOTH_F1"); n.put(pore.inputs["Vector"], at); pore.inputs["Scale"].default_value = 1500; pore.inputs["Smoothness"].default_value = .3      # why: pores stand about .7 mm apart
    lines = n.new("TexWave", wave_type="BANDS", bands_direction="X"); n.put(lines.inputs["Vector"], at)
    for k, x in (("Scale", 150), ("Distortion", 9), ("Detail", 3)):
        lines.inputs[k].default_value = x
    coarse = n.attr("coarse")
    h = n.math("MULTIPLY", n.ramp(pore.outputs["Distance"], 0, .45), n.math("ADD", n.math("MULTIPLY", n.ramp(n.noise(at, 45, 3), .35, .65), .6), .4))
    # why: the pores one sees are a quarter to half a millimetre wide, 10 to 90 to a square centimetre, most on nose and inner cheek (pubmed 25733918); without them a man is made of wax
    big = n.new("TexVoronoi"); n.put(big.inputs["Vector"], at); big.inputs["Scale"].default_value = 820; c_ = n.new("SeparateColor"); n.put(c_.inputs[0], big.outputs["Color"])
    pit = n.math("MULTIPLY", n.math("SUBTRACT", 1, n.ramp(big.outputs["Distance"], .06, .3)), n.math("MULTIPLY", n.ramp(c_.outputs[0], .2, .9), coarse))
    h = n.math("SUBTRACT", h, n.math("MULTIPLY", pit, 1.5))
    if scars:
        h = n.math("MULTIPLY", h, n.math("SUBTRACT", 1, n.math("MULTIPLY", marks, .8)))
    n.set(Base_Color=n.mix(n.math("MULTIPLY", pit, .45 * (1 - .6 * even)), col, rgb(B, (.62, .47, .42))))
    for scale, detail, rough_, k in ((2600, 3, .55, .5), (170, 4, .55, 2.4), (420, 4, .7, 1.4)):
        h = n.math("ADD", h, n.math("MULTIPLY", n.noise(at, scale, detail, rough_), k))
    h = n.math("ADD", h, n.math("MULTIPLY", n.math("MULTIPLY", n.math("MULTIPLY", lines.outputs["Fac"], n.ramp(n.noise(at, 260, 3), .35, .65)), lip), 1.5))
    h = n.math("ADD", h, n.math("MULTIPLY", rim, 1.8))
    if scars:
        h = n.math("ADD", h, n.math("MULTIPLY", ridge, .45 / d.get("pores", .2)))
    b = n.new("Bump"); b.inputs["Strength"].default_value = 1; b.inputs["Distance"].default_value = d.get("pores", .2) / 1000
    h = n.math("MULTIPLY", h, deep_) if deep_ != 1 else h
    h = n.math("ADD", h, bumps) if moles and look != "retouched" else h
    n.put(b.inputs["Height"], h); n.set(Normal=b.outputs[0])
    return n.m


def lip_picture(name, P):
    """Where the red of the lips ends, from the 12 points around the mouth (x, z in metres, the image 100 x 64 mm about their middle): red the lip, green the light rim just outside it."""
    W, H, S = 1000, 640, 10.0      # points to a mm
    def curve(q, n=24):
        q = np.concatenate((2 * q[:1] - q[1:2], q, 2 * q[-1:] - q[-2:-1])); t = np.linspace(0, 1, n, endpoint=False)[:, None]
        return np.concatenate([.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3) for a, b, c, d in zip(q, q[1:], q[2:], q[3:])])
    c = P.mean(0); q = (P - c) * 1000; line = np.concatenate((curve(q[:7]), curve(np.concatenate((q[6:], q[:1])))))
    x, z = np.meshgrid((np.arange(W) + .5) / S - W / S / 2, (np.arange(H) + .5) / S - H / S / 2); far, odd = np.full(x.shape, 1e9), np.zeros(x.shape, bool)
    for a, b in zip(line, np.roll(line, -1, 0)):
        v = b - a; t = np.clip(((x - a[0]) * v[0] + (z - a[1]) * v[1]) / max(v @ v, 1e-12), 0, 1)
        far = np.minimum(far, np.hypot(x - a[0] - t * v[0], z - a[1] - t * v[1]))
        if a[1] != b[1]:
            odd ^= ((a[1] > z) != (b[1] > z)) & (x < a[0] + (z - a[1]) * v[0] / v[1])
    sd = np.where(odd, far, -far) + .12 * np.sin(x * 2.3) * np.sin(z * 1.7 + x)
    px = np.ones((H, W, 4), np.float32); px[..., 0] = np.clip(sd / 1.3 + .5, 0, 1); px[..., 1] = np.exp(-((sd + 1.1) / .8) ** 2) * np.clip(z / 6, 0, .4)      # why: along the upper lip only; around the lower one it is a drawn line
    px[..., 2] = np.clip(sd / 4, 0, 1)
    img = bpy.data.images.new(f"{name} lips", W, H, float_buffer=True, is_data=True); img.pixels.foreach_set(px.ravel()); img.update(); img.pack()
    return img, c, (W / S / 1000, H / S / 1000)


def eye(iris, pupil=4.4, spots=0):
    """White with veins, clear in front; behind it the iris lies deeper, so that light and shadow fall into it."""
    out = []
    for kind in ("white", "iris"):
        n = Nodes(f"eye {kind}")
        s = n.new("SeparateXYZ"); at = n.attr("eye", True); n.put(s.inputs[0], at)
        x, y, z = s.outputs
        r = n.math("SQRT", n.math("ADD", n.math("MULTIPLY", x, x), n.math("MULTIPLY", z, z)))
        if kind == "white":
            col = n.mix(n.ramp(r, .0062, .0125), (.54, .5, .47, 1), (.48, .35, .31, 1))      # why: never pure white, pink toward the corners
            col = n.mix(n.math("MULTIPLY", n.ramp(n.noise(at, 300, 6, .55, 2), .56, .66), n.math("MULTIPLY", n.ramp(r, .007, .011), .45)), col, (.5, .14, .11, 1))
            n.set(Base_Color=col, Subsurface_Weight=.5, Subsurface_Radius=(1, .5, .4), Subsurface_Scale=.002, Roughness=.12, Coat_Weight=1, Coat_Roughness=.02)
            clear = n.math("MULTIPLY", n.math("SUBTRACT", 1, n.ramp(r, .0054, .0063)), n.math("LESS_THAN", y, 0))
            m = n.new("MixShader"); n.put(m.inputs[0], clear); n.L(n.p.outputs[0], m.inputs[1]); n.L(n.film(1.376, 0), m.inputs[2]); n.L(m.outputs[0], n.out.inputs[0])
        else:
            a, v = n.math("ARCTAN2", z, x), n.new("CombineXYZ")
            n.put(v.inputs[0], n.math("MULTIPLY", n.math("SINE", a), 9)); n.put(v.inputs[1], n.math("MULTIPLY", n.math("COSINE", a), 9)); n.put(v.inputs[2], n.math("MULTIPLY", r, 260))
            col = n.mix(n.ramp(n.noise(v.outputs[0], 2.2, 7, .7), .35, .68), rgb(iris, (.45,) * 3), rgb(iris, (1.7,) * 3))
            col = n.mix(n.math("MULTIPLY", n.math("SUBTRACT", 1, n.ramp(r, .0021, .0036)), .6), col, (min(1, iris[0] * 1.1 + .03), min(1, iris[1] * .7 + .012), iris[2] * .35, 1))
            if spots:      # small light knots in a ring, two thirds of the way out; pigment hides them, so in a dark eye there is nothing to see
                v2 = n.new("CombineXYZ"); n.put(v2.inputs[0], n.math("MULTIPLY", a, 2.6)); n.put(v2.inputs[1], n.math("MULTIPLY", r, 900)); vo = n.new("TexVoronoi"); n.put(vo.inputs["Vector"], v2.outputs[0]); vo.inputs["Scale"].default_value = 1; vo.inputs["Randomness"].default_value = .55
                ring = n.math("MULTIPLY", n.ramp(r, .0036, .0040), n.math("SUBTRACT", 1, n.ramp(r, .0044, .0049))); dot = n.math("MULTIPLY", ring, n.math("SUBTRACT", 1, n.ramp(vo.outputs["Distance"], .18, .42)))
                col = n.mix(n.math("MULTIPLY", dot, .7 * spots * min(1, max(iris) / .12)), col, (.55, .55, .5, 1))
            col = n.mix(n.ramp(r, .0043, .0058), col, rgb(iris, (.08,) * 3))      # the dark rim
            n.set(Base_Color=n.mix(n.math("SUBTRACT", 1, n.ramp(r, pupil / 2000 - .00015, pupil / 2000 + .00015)), col, (.0, .0, .0, 1)), Roughness=.6, Specular_IOR_Level=0)      # why: a pupil is a hole; only the wet front of the eye mirrors
        out.append(n.m)
    return out


def hair_material(name, dark, red, rough=.3):
    n = Nodes(name)
    h = n.new("BsdfHairPrincipled", parametrization="MELANIN")
    for k, v in {"Melanin": dark, "Melanin Redness": red, "Roughness": rough, "Radial Roughness": .4, "Random Color": .12, "Random Roughness": .2, "Coat": .05}.items():
        if k in h.inputs:
            h.inputs[k].default_value = v
    n.L(h.outputs[0], n.out.inputs[0])
    return n.m


class Head:
    def __init__(self, d, cache, name):
        self.d, self.name, self.rng = d, name, np.random.default_rng(d["person"])
        Z, self.F, self.UV, self.vt, self.M = load(d["model"], cache)
        base = Z["generic_neutral_mesh"].astype(float)
        who = sorted(k for k in Z if k.startswith("identity"))
        w = np.clip(np.random.default_rng(d["person"]).normal(0, d.get("spread", .6), len(who)), -1.6, 1.6)
        w[45:] *= .6      # why: the later ones hold bumps of single people rather than build
        w = self.fit(base, [Z[k] - base for k in who], w, d.get("measures", {}))
        axes = lambda a: np.stack((a[:, 0], -a[:, 2], a[:, 1]), 1) / 100      # cm, y up, looks along z -> m, z up, looks along -y
        P = axes(base + sum(v * (Z[k] - base) for v, k in zip(w, who)))
        self.by = {}
        for i, m in enumerate(self.M):
            self.by.setdefault(m, []).append(i)
        ball = [np.array(sorted({v for i in self.by[f"M_Sclera{s}"] for v in self.F[i]})) for s in ("Left", "Right")]
        mid = [(P[b].min(0) + P[b].max(0)) / 2 for b in ball]
        self.shift = np.array(d.get("at", (0, 0, 1.6)), float) - (mid[0] + mid[1]) / 2
        self.P, self.mid = P + self.shift, [m + self.shift for m in mid]
        self.E = (self.mid[0] + self.mid[1]) / 2
        self.build(d)
        self.moves = {k: axes(Z[k] - base) for k in Z if not k.startswith("identity") and k != "generic_neutral_mesh"}
        self.L = self.P[MARK]
        self.skinf = self.by["M_Face"] + self.by["M_BackHead"]
        self.tree = BVHTree.FromPolygons([Vector(p) for p in self.P], [self.F[i] for i in self.skinf])
        self.core = self.E + np.array((0, .1, 0))      # a point inside the skull
        self.lay = np.random.default_rng(3).random(997) ** 1.5 * .007      # why: strands lie over each other up to 7 mm thick

    def build(self, d):
        """What the scans hold too little of: lids, size of ears, depth of the skull, neck. The balls of the eyes stay where they are."""
        P, E, L = self.P, self.E, self.P[MARK]; fixed = {v for m, fs in self.by.items() if "Sclera" in m or "Iris" in m for i in fs for v in self.F[i]}; free = np.array([i not in fixed for i in range(len(P))])
        lids = d.get("lids", {}); fold, flat = lids.get("fold", 0), 1 - lids.get("crease", 1); new = P.copy()
        for corner, out, tops, brow, mid in ((42, 45, (43, 44), (23, 24), self.mid[0]), (39, 36, (38, 37), (20, 19), self.mid[1])):
            way = L[out] - L[corner]; long = np.linalg.norm(way); way = way / long; r = P - L[corner]; x, up = r @ way, r[:, 2] - (r @ way) * way[2]
            if fold:      # why: skin hangs from the upper lid over the inner corner and runs out below it; the corner lies hidden behind it and seems further out
                near = np.exp(-((x + .0003) / .0046) ** 2 - ((up - .0012) / .0058) ** 2) * free; new += near[:, None] * fold * (way * .0044 + np.array((0, -.0024, 0))); new[:, 2] -= near * fold * np.clip(up / .003, 0, 1) * .0022
            if flat:      # why: without a crease the lid is one full, smooth plane from brow to lashes
                edge = np.interp(x, (0, long * .3, long * .7, long), (0, L[tops[0]][2] - L[corner][2], L[tops[1]][2] - L[corner][2], L[out][2] - L[corner][2])) + L[corner][2]; h = P[:, 2] - edge
                band = np.clip((h - .0012) / .002, 0, 1) * np.clip((.0145 - h) / .004, 0, 1) * np.clip((x + .004) / .004, 0, 1) * np.clip((long + .007 - x) / .005, 0, 1) * free * (P[:, 1] < E[1] + .015); here = np.where(band > 0)[0]
                if len(here):
                    links = [(a, b) for i in self.by["M_Face"] for a, b in zip(self.F[i], (*self.F[i][1:], self.F[i][0]))]; a, b = np.array(links).T; a, b = np.concatenate((a, b)), np.concatenate((b, a)); m = band[a] > 0; a, b = a[m], b[m]; count = np.bincount(a, minlength=len(P))
                    for _ in range(60):      # pulled smooth from the lashes to the brow
                        mean = np.stack([np.bincount(a, new[b, c], len(P)) for c in range(3)], 1)[here] / np.maximum(count[here], 1)[:, None]; new[here] += (mean - new[here]) * (band[here] * flat * .8 * (count[here] > 0))[:, None]
                    new[here, 1] -= band[here] * flat * .0011
        soft = d.get("soft", 0)
        if soft:      # why: little tension in the muscles, or fat under a young skin: cheekbone, jaw and folds run into each other, and the cheeks are full. Eyes, lips, nose and ears keep their edges
            keep = np.zeros(len(P))
            for q, r in [(L[i], .011) for i in (*range(36, 48), *range(48, 60), 31, 33, 35, 30, 28)]:
                keep = np.maximum(keep, np.exp(-(np.linalg.norm(P - q, axis=1) / r) ** 4))
            area = np.clip((E[2] + .004 - P[:, 2]) / .02, 0, 1) * np.clip((P[:, 2] - L[8][2] + .035) / .02, 0, 1) * np.clip((L[1][1] + .004 - P[:, 1]) / .02, 0, 1) * (1 - keep) * free; here = np.where(area > .01)[0]
            links = np.array([(a, b) for i in self.by["M_Face"] for a, b in zip(self.F[i], (*self.F[i][1:], self.F[i][0]))]); a, b = np.concatenate((links, links[:, ::-1])).T; m = area[a] > .01; a, b = a[m], b[m]; count = np.bincount(a, minlength=len(P))
            for step in range(2 * int(90 * soft)):      # smoothing pulls in, every second step pushes out again: the face keeps its size and its chin
                mean = np.stack([np.bincount(a, new[b, c], len(P)) for c in range(3)], 1)[here] / np.maximum(count[here], 1)[:, None]; new[here] += (mean - new[here]) * (area[here] * (.62 if step % 2 == 0 else -.64) * (count[here] > 0))[:, None]
            for g, x, y in ((1, 45, 54), (-1, 36, 48)):
                c = L[x] * .42 + L[y] * .58 + (g * .013, 0, -.004); full = np.exp(-(np.linalg.norm(P - c, axis=1) / .024) ** 2) * area; new += full[:, None] * soft * np.array((g * .0032, -.0030, -.0008))
        c = d.get("cleft")
        for g in ({"left": (1,), "right": (-1,), "both": (-1, 1)}[c["side"]] if c else ()):      # why: after the operation the lip is still a little short there, the wing of the nose lies lower, wider and further back, and the tip leans away
            u = c.get("uneven", .5); peak, wing = (L[52], L[35]) if g > 0 else (L[50], L[31]); near = lambda q, r: np.exp(-(np.linalg.norm(P - q, axis=1) / r) ** 2)[:, None] * free[:, None]
            new += u * (near(peak, .0052) * np.array((0, .0008, .0036)) + near(np.array((peak[0], L[62][1], L[62][2])), .0034) * np.array((0, .0008, .0030)) + near(wing + (g * .004, 0, .002), .0075) * np.array((g * .0032, .0024, -.0024)))
            if c["side"] != "both":
                new += u * near(L[30], .010) * np.array((-g * .0026, 0, 0))
        s = d.get("ears", 1)
        if s != 1:
            x = np.abs(P[:, 0] - E[0]); ear = np.clip((x - .066) / .008, 0, 1) * (np.abs(P[:, 2] - L[33][2] - .008) < .05) * np.clip((P[:, 1] - L[1][1] - .002) / .008, 0, 1) * (P[:, 1] < L[1][1] + .06)
            for g in (-1, 1):
                m = ear * (np.sign(P[:, 0] - E[0]) == g)
                if m.max() > .5:
                    c = P[m > .5].mean(0); c[0] = E[0] + g * .068; new += m[:, None] * (P - c) * (s - 1)
        k = d.get("skull", 1); far = np.clip((P[:, 1] - E[1] - .075) / .05, 0, 1) * np.clip((P[:, 2] - L[8][2]) / .04, 0, 1); new[:, 1] += far * (P[:, 1] - E[1] - .075) * (k - 1) * 1.6      # the back of the head lies closer
        long, wide = d.get("neck", (1, 1)); line = np.interp(np.abs(P[:, 0] - E[0]), np.abs(L[8:15, 0] - E[0]), L[8:15, 2]); ease = lambda t: (lambda u: u * u * (3 - 2 * u))(np.clip(t, 0, 1)); under = ease((line - .002 - P[:, 2]) / .03); behind = ease((P[:, 1] - L[2][1] - .004) / .03) * ease((L[3][2] + .012 - P[:, 2]) / .045)
        low = np.maximum(under, behind) * np.interp(P[:, 2] - L[8][2], (-.12, -.07, -.03), (0, .55, 1))      # why: thickest right under the jaw; the shoulders stay where they are
        new[:, 0] += low * (P[:, 0] - E[0]) * (wide - 1); new[:, 2] += np.clip((L[8][2] - .006 - P[:, 2]) / .07, 0, 1) * .07 * (1 - long); self.P = new
        full = d.get("throat", 0)
        if full:      # why: with low tension or some fat the jaw is no edge: cheek, jaw and neck are one slope, and the corner under the chin is filled
            P, chin, back = new, L[8], L[1][1] + .012; z = P[:, 2] - chin[2]; edge = np.interp(np.abs(P[:, 0] - E[0]), np.abs(L[8:15, 0] - E[0]), L[8:15, 2] - chin[2]); h = z - edge      # above or below the jaw line, there
            area = np.clip((h + .075) / .03, 0, 1) * np.clip((.022 - h) / .014, 0, 1) * np.maximum(np.clip((back - P[:, 1]) / .015, 0, 1), np.clip((L[3][2] + .006 - P[:, 2]) / .015, 0, 1)) * free * np.clip((np.linalg.norm(P - L[57], axis=1) - .012) / .01, 0, 1) * np.clip((np.linalg.norm(P - L[8] - (0, 0, .006), axis=1) - .011) / .014, 0, 1); here = np.where(area > .01)[0]
            links = np.array([(a, b) for i in self.by["M_Face"] + self.by["M_BackHead"] for a, b in zip(self.F[i], (*self.F[i][1:], self.F[i][0]))]); a, b = np.concatenate((links, links[:, ::-1])).T; m = area[a] > .01; a, b = a[m], b[m]; count = np.bincount(a, minlength=len(P)); new = P.copy()
            for step in range(2 * int(60 * full)):
                mean = np.stack([np.bincount(a, new[b, c], len(P)) for c in range(3)], 1)[here] / np.maximum(count[here], 1)[:, None]; new[here] += (mean - new[here]) * (area[here] * np.where(h[here] > 0, .62 if step % 2 == 0 else -.6, .55) * (count[here] > 0))[:, None]
            front = np.clip((L[4][1] - P[:, 1]) / .03, 0, 1); under = np.exp(-((h + .014) / .016) ** 2) * area; g = np.clip((P[:, 0] - E[0]) / .04, -1, 1)
            new += full * under[:, None] * np.stack((g * .0085, -.0060 * front, -.0075 * front), 1); self.P = new

    def mesh(self, what, faces, material, keys=True, sub=1):
        v = np.array(sorted({x for i in faces for x in self.F[i]})); r = {x: i for i, x in enumerate(v)}
        me = bpy.data.meshes.new(what); me.from_pydata([tuple(p) for p in self.P[v]], [], [[r[x] for x in self.F[i]] for i in faces])
        me.polygons.foreach_set("use_smooth", [True] * len(faces))
        me.uv_layers.new(name="UV").data.foreach_set("uv", np.array([self.vt[t] for i in faces for t in self.UV[i]], np.float32).ravel())
        o = bpy.data.objects.new(what, me); bpy.context.scene.collection.objects.link(o)
        for m in material if isinstance(material, list) else [material]:
            me.materials.append(m)
        if keys:
            o.shape_key_add(name="Basis", from_mix=False)
            for k, d in self.moves.items():
                if np.abs(d[v]).max() < 2e-5:
                    continue
                key = o.shape_key_add(name=k, from_mix=False); key.data.foreach_set("co", (self.P[v] + d[v]).ravel()); key.value = 0
            o["own_keys"] = True      # pose_face.py: these move by themselves
        o["own_look"] = True
        if sub:
            s = o.modifiers.new("Subdivision", "SUBSURF"); s.levels = 0; s.render_levels = sub
        return o, v

    def strands(self, what, q, r0, r1, material):
        n, k, _ = q.shape
        h = bpy.data.hair_curves.new(what); h.add_curves([k] * n); h.points.foreach_set("position", q.astype(np.float32).ravel())
        a = h.attributes.get("radius") or h.attributes.new("radius", "FLOAT", "POINT")
        a.data.foreach_set("value", np.broadcast_to(r0 + (r1 - r0) * np.linspace(0, 1, k) ** 2, (n, k)).astype(np.float32).ravel())
        o = bpy.data.objects.new(what, h); h.materials.append(material); bpy.context.scene.collection.objects.link(o)
        return o

    def fit(self, base, ways, w, want):
        """The face nearest to this one that has the wanted distances. Every shape of the model is a straight line, so it can be solved."""
        nose = [i for i in range(len(base)) if abs(base[i, 1] - base[MARK[33], 1] - .45) < .35 and abs(base[i, 0]) < 2.4 and base[i, 2] > base[MARK[33], 2] - 1.6]; al = {}
        for k, s in (("alr", np.sign(base[MARK[31], 0])), ("all", np.sign(base[MARK[35], 0]))):
            side = [i for i in nose if base[i, 0] * s > .6]; al[k] = max(side, key=lambda i: s * base[i, 0] + 1.1 * base[i, 2])      # where the wing turns into the cheek
        at = lambda M, m: (M[MARK[39]] + M[MARK[42]]) / 2 if m == "eye" else M[al[m] if m in al else MARK[m]]
        dist = lambda M: np.array([(at(M, b) - at(M, a))[{0: 0, 1: 2, 2: 1}[c]] * (1 if c else np.sign((at(base, b) - at(base, a))[0])) for a, b, c in SIZES.values()]) * 10
        now, A = dist(base), np.stack([dist(m) for m in ways], 1); names = list(SIZES)
        if want:
            own = now + A @ w; want = {k: own[names.index(k)] * (1 + float(v[:-1]) / 100) if isinstance(v, str) else v for k, v in want.items()}
            i = [names.index(k) for k in want]; t = np.array([float(want[k]) for k in want])
            for _ in range(6):      # why: where a shape would go further than people do, the others take it over
                w = np.clip(w + A[i].T @ np.linalg.solve(A[i] @ A[i].T + .02 * np.eye(len(i)), t - now[i] - A[i] @ w), -2.4, 2.4)
            got = now[i] + A[i] @ w; bad = [f"{k} {want[k]:g} mm, comes to {g:.1f}" for k, g in zip(want, got) if abs(g - want[k]) > 1]
            if bad:
                raise Refused(f"measures: {'; '.join(bad)}. The people in the model do not go that far, or two of them do not go together. Measured on a photo from the front, from two metres or more?")
        print("measures in mm: " + ", ".join(f"{k} {v:.1f}" for k, v in zip(names, now + A @ w)))
        return w

    def scatter(self, faces, n):
        """n places on faces, evenly by area, with the way out of the head."""
        t = np.array([(f[0], f[i], f[i + 1]) for f in (self.F[j] for j in faces) for i in range(1, len(f) - 1)])
        a, b, c = self.P[t[:, 0]], self.P[t[:, 1]], self.P[t[:, 2]]
        no = np.cross(b - a, c - a); A = np.linalg.norm(no, axis=1)
        i = self.rng.choice(len(t), n, p=A / A.sum()); u, v = self.rng.random(n), self.rng.random(n); s = u + v > 1; u[s], v[s] = 1 - u[s], 1 - v[s]
        p, no = a[i] + (b[i] - a[i]) * u[:, None] + (c[i] - a[i]) * v[:, None], no[i] / A[i][:, None]
        return p, no * np.where(((p - self.core) * no).sum(1) < 0, -1, 1)[:, None]

    def scalp(self, p):
        """1 where hair grows, over 8 mm to 0: a hairline 66 mm above the eyes, down before the ears and low in the neck, the ears free."""
        x, y, z = np.abs(p[:, 0] - self.E[0]), p[:, 1] - self.E[1], p[:, 2] - self.E[2]
        front = .066 - .35 * np.clip(x - .035, 0, 1)
        edge = np.where(y < .055, front - np.clip((x - .045) / .02, 0, 1) * np.clip((y - .028) / .025, 0, 1) * .085, -.055 - .25 * np.clip(y - .09, 0, .05))
        ear = (x > .072) & (np.abs(z + .045) < .058) & (y > .052) & (y < .112)
        behind = (x > .05) & (y > .05) & (y < .102) & (z < -.012)      # why: what grows right behind the ear hangs out below the lobe as a tuft
        return np.clip((z - edge) / .008, 0, 1) * ~(ear | behind)

    def face(self):
        d, L, E = self.d, self.L, self.E
        self.head, v = self.mesh(self.name, self.skinf, skin(d, lip_picture(self.name, (L[48:60] - self.shift)[:, [0, 2]]), self.moles(), self.scars(), self.patches()))
        q, me = self.P[v], self.head.data
        blob = lambda c, r: np.exp(-(np.linalg.norm(q - c, axis=1) / r) ** 2)
        cheeks = [(L[41] + L[48]) / 2 + np.array((-.012, 0, 0)), (L[46] + L[54]) / 2 + np.array((.012, 0, 0))]
        red = .9 * blob(L[30], .013) + .55 * blob(L[31], .012) + .55 * blob(L[35], .012) + .5 * blob(cheeks[0], .022) + .5 * blob(cheeks[1], .022) + .35 * blob(L[8], .016)
        red += .7 * np.clip((np.abs(q[:, 0] - E[0]) - .074) / .012, 0, 1) * (np.abs(q[:, 2] - L[33][2] - .01) < .045)
        dark = sum(.7 * blob((L[a] + L[b]) / 2 + np.array((0, 0, z)), .009) for a, b, z in ((41, 40, -.006), (46, 47, -.006), (37, 38, .006), (43, 44, .006), (39, 39, 0), (42, 42, 0)))
        lips = L[48:60][:, [0, 2]]; c = lips.mean(0)
        lip = (within((lips - c) * 1.02 + c, q[:, [0, 2]]) & (q[:, 1] < L[48][1] + .012)).astype(float)
        z, off = q[:, 2], [np.clip(1 - 1.3 * blob(np.array(((L[a] + L[b]) / 2)), .02), 0, 1) for a, b in ((41, 48), (46, 54))]
        beard = np.clip((L[33][2] - .002 - z) / .01, 0, 1) * np.clip((z - (L[8][2] - .03)) / .015, 0, 1) * (1 - lip) * (q[:, 1] < E[1] + .075) * off[0] * off[1]
        pale = np.clip((z - E[2] - .028) / .015, 0, 1) * (q[:, 1] < E[1] + .06)
        cool = np.clip((L[33][2] - .012 - z) / .03, 0, 1) * np.clip((z - L[8][2] + .02) / .02, 0, 1) * (1 - lip)
        oil = np.clip(blob((L[21] + L[22]) / 2 + np.array((0, .005, .025)), .03) + blob(L[30], .014) + blob(L[28], .012) + .7 * blob(L[8] + np.array((0, 0, .006)), .013), 0, 1)
        front = np.clip((E[1] + .075 - q[:, 1]) / .03, 0, 1)
        sun = np.clip(1.1 * blob(L[29], .02) + .9 * blob(cheeks[0] + (0, 0, .012), .03) + .9 * blob(cheeks[1] + (0, 0, .012), .03) + .6 * np.clip((z - E[2] - .03) / .02, 0, 1) + .22, 0, 1) * front
        coarse = np.clip(blob(L[30], .018) + .8 * blob(L[31], .012) + .8 * blob(L[35], .012) + .75 * blob((L[31] + L[41]) / 2, .02) + .75 * blob((L[35] + L[46]) / 2, .02) + .5 * oil + .18, 0, 1) * front
        if d.get("beard"):
            full_ = (np.abs(q[:, 0] - L[33][0]) < abs(L[54][0] - L[48][0]) / 2 + .01) & (q[:, 1] < L[48][1] + .02) & (z > L[48][2])
            beard = np.clip(np.where(full_, np.clip((L[33][2] - .001 - z) / .003, 0, 1) * (1 - lip), beard) + self.side(q), 0, 1)      # why: a moustache starts right under the nose
        edges = np.array([e.vertices for e in me.edges])
        def soft(a, times):
            for _ in range(times):
                s, k = a.copy(), np.ones(len(a))
                for i, j in ((0, 1), (1, 0)):
                    np.add.at(s, edges[:, i], a[edges[:, j]]); np.add.at(k, edges[:, i], 1)
                a = s / k
            return a
        self.beard = soft(beard, 2)
        muzzle = np.clip(2 - np.linalg.norm(q - L[48:60].mean(0), axis=1) / .035, 0, 1) * (q[:, 1] < L[48][1] + .02)
        for n, a in dict(muzzle=muzzle, sun=soft(sun, 1), coarse=soft(coarse, 1), red=red, dark=dark, lip=soft(lip, 1), beard=self.beard, scalp=soft(self.scalp(q), 2), pale=pale, cool=cool, oil=oil).items():
            me.attributes.new(n, "FLOAT", "POINT").data.foreach_set("value", a.astype(np.float32))
        me.attributes.new("rest", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", (q - self.shift).astype(np.float32).ravel())      # why: the pattern stays on the skin when that moves
        self.at = v
        n = Nodes("teeth"); n.set(Base_Color=(.31, .235, .13, 1), Roughness=.3, Subsurface_Weight=.6, Subsurface_Radius=(1, .85, .65), Subsurface_Scale=.0015, Coat_Weight=.6, Coat_Roughness=.08)      # why: enamel is yellower than one thinks; pure white is a denture
        g = Nodes("gums"); g.set(Base_Color=(.42, .12, .11, 1), Roughness=.25, Subsurface_Weight=.5, Subsurface_Radius=(1, .3, .2), Subsurface_Scale=.002)
        t = Nodes("tear"); t.L(t.film(1.33, .03), t.out.inputs[0])
        # why: the teeth of the model taper and stand apart, and light gaps between teeth make a set of dentures. Real ones touch, and get darker toward the back
        n.set(Base_Color=n.mix(n.attr("back"), n.mix(n.attr("neck"), (.53, .425, .275, 1), (.45, .31, .15, 1)), (.2, .115, .06, 1)))      # toward the gum the enamel is thin: yellower
        o, tv = self.mesh(f"{self.name} Teeth", self.by["M_Teeth"], n.m)
        q, piece, mid = self.P[tv], parts(o.data), self.P[tv].mean(0)
        far, more = np.zeros(len(q)), np.zeros_like(q); sway = np.random.default_rng(self.d["person"])
        neck, order, t_ = np.zeros(len(q)), {}, self.d.get("teeth", {}); uneven, worn, out = t_.get("uneven", .3), t_.get("worn", .1), {str(k): v for k, v in t_.get("out", {}).items()}
        for i in sorted(set(piece)):      # which tooth of the row it is, counted from the middle: 0 1 2 are the two incisors and the canine
            c = q[piece == i].mean(0); order.setdefault((c[2] > mid[2], c[0] > mid[0]), []).append((np.linalg.norm((c - mid)[:2] * (1, .001)), c[1], i))
        place = {i: k for row in order.values() for k, (_, _, i) in enumerate(sorted(row, key=lambda r: r[1]))}
        for i in sorted(set(piece)):
            one = piece == i; c = q[one].mean(0); along = np.array((c[1] - mid[1] - .02, -(c[0] - mid[0]), 0)); along /= np.linalg.norm(along)
            u = (q[one] - c) @ along; upper, k = c[2] > mid[2], place[i]
            # why: 8.7, 6.8, 7.8 mm wide, measured on people (pubmed 25858215). As wide as each other they are a row of blocks
            end = (q[one][:, 2].min() if upper else q[one][:, 2].max()); h = np.abs(q[one][:, 2] - end); s = 1 if upper else -1; crown = (h > .001) & (h < .007)
            wide = 1.1 * ((8.7, 6.8, 7.8, 7.1, 6.8, 10.2, 9.8, 9) if upper else (5.4, 6, 6.9, 7, 7.1, 11, 10.5, 10))[min(k, 7)] / 1000 / np.ptp(u[crown] if crown.sum() > 5 else u)      # 1.1: rounding them off takes some, and they have to touch
            spin = np.radians(sway.normal(0, 9 * uneven)); more[one] = np.outer(u * (wide - 1), along) + sway.normal(0, .0007 * uneven, 3) * (1, 1, .6)      # nobody has them in one line
            more[one] += np.cross((0, 0, 1), q[one] - c) * np.sin(spin)
            corner = (1 - worn) * np.array((.6, .8, 1.8) if upper else (.5, .6, 1.2))[k] if k < 3 else 0      # why: the corners are rounded, a canine ends in a point, and the second incisor is shorter than its neighbours
            more[one, 2] += s * (corner * np.clip(np.abs(u) / (np.ptp(u) / 2), 0, 1) ** 2.5 * np.clip(1 - h / .004, 0, 1) + (.5 * (1 - worn) if upper and k == 1 else 0) + sway.normal(0, .15)) / 1000
            if worn > .15:      # ground down to one flat edge, and yellower: the dentine shows
                more[one, 2] += s * np.clip(worn * .0035 - h, 0, None)
            neck[one] = np.clip((h - .003) / .007 + worn * .8, 0, 1)
            number = (1 if upper else 4) * 10 + k + 1 if c[0] < mid[0] else (2 if upper else 3) * 10 + k + 1
            if str(number) in out:      # back into the gum
                more[one, 2] += s * (1 - out[str(number)]) * .0105
                if not out[str(number)]:
                    more[one] = (c - q[one]) * .98 + np.array((0, .004, s * .012))
            far[one] = np.clip((np.linalg.norm((c - q[q[:, 1].argmin()])[:2]) - .012) / .028, 0, 1) + sway.normal(0, .04)
        for k in o.data.shape_keys.key_blocks:
            a = np.empty(len(q) * 3, np.float32); k.data.foreach_get("co", a); k.data.foreach_set("co", (a.reshape(-1, 3) + more).astype(np.float32).ravel())
        o.data.attributes.new("neck", "FLOAT", "POINT").data.foreach_set("value", neck.astype(np.float32)); o.data.attributes.new("back", "FLOAT", "POINT").data.foreach_set("value", np.clip(far, 0, 1).astype(np.float32))
        self.mesh(f"{self.name} Gums", self.by["M_GumsTongue"], g.m)
        # why: the model has no cheeks on the inside; without them one looks past the teeth into a black hole. The skin around the mouth once more, 3 mm deeper, with the same movements
        n = Nodes("cheeks inside"); n.set(Base_Color=(.5, .17, .15, 1), Roughness=.4, Emission_Color=(.5, .12, .1, 1), Emission_Strength=.03)      # why: flesh lets some light through from outside
        no = np.zeros_like(self.P)
        for i in self.skinf:
            f = self.F[i]; k = np.cross(self.P[f[1]] - self.P[f[0]], self.P[f[-1]] - self.P[f[0]]); no[f] += k * np.sign(k @ (self.P[f[0]] - self.core))
        no /= np.linalg.norm(no, axis=1)[:, None] + 1e-12
        mouth, keep = self.L[48:60].mean(0), self.P; red = {self.at[i] for i in np.flatnonzero(lip > .5)}
        near = [i for i in self.by["M_Face"] if .012 < np.linalg.norm(self.P[self.F[i]].mean(0) - mouth) < .058 and self.P[self.F[i]][:, 2].mean() < self.L[33][2] - .004 and not red & set(self.F[i])]
        self.P = self.P - no * .003
        self.mesh(f"{self.name} Mouth", near, n.m)
        self.P = keep
        self.mesh(f"{self.name} Tear", self.by["M_LacrimalFluid"], t.m)[0].visible_shadow = False

    def eyes(self):
        """Both balls in one mesh, each turned so that its pupil looks straight ahead: the model has the pupil 8 degrees off the middle."""
        keep = self.P.copy()
        faces, coords, kind = [], {}, []
        for s, mid, lids in zip(("Left", "Right"), self.mid, ((43, 44, 46, 47), (37, 38, 40, 41))):
            up, low = self.L[list(lids[:2])][:, 2].mean(), self.L[list(lids[2:])][:, 2].mean()
            # why: awake and looking ahead, the upper lid covers the top of the iris by 1 to 2 mm and the lower one just touches it. In the model the balls stand higher: white below the iris and a lid on the pupil, somebody who gazes up and has not slept
            drop = np.array((0, 0, np.clip(low + .57 * (up - low) - mid[2], -.002, .002)))
            iris = np.array(sorted({v for i in self.by[f"M_Iris{s}"] for v in self.F[i]}))
            q = self.P[iris] - mid
            hub = q[q[:, 1] < q[:, 1].min() + .0004].mean(0)
            turn = np.array(Vector(hub).rotation_difference(Vector((0, -1, 0))).to_matrix())
            for m in ("Sclera", "Iris"):
                fs = self.by[f"M_{m}{s}"]; vs = np.array(sorted({v for i in fs for v in self.F[i]}))
                self.P[vs] = (self.P[vs] - mid) @ turn.T + mid + drop
                coords.update({v: self.P[v] - mid - drop for v in vs}); faces += fs; kind += [m == "Iris"] * len(fs)
        o, v = self.mesh(f"{self.name} Eyes", faces, eye(self.d["iris"], self.d.get("pupils", 4.4), self.d.get("iris_spots", 0)), keys=False)
        o.data.polygons.foreach_set("material_index", np.array(kind, np.int32))
        o.data.attributes.new("eye", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", np.array([coords[x] for x in v], np.float32).ravel())
        self.P = keep

    def lashes(self):
        fs, long = self.by["M_EyeLashes"], self.d.get("lashes", .8)
        o, v = self.mesh("tmp lashes", fs, [], keys=False, sub=0)
        piece = parts(o.data); bpy.data.meshes.remove(o.data)
        uv = {a: self.vt[t].round(3) for i in fs for a, t in zip(self.F[i], self.UV[i])}
        out = []
        for g in set(piece):      # each strip: 19 places along the lid, 6 from root to tip
            vs = v[piece == g]; us, ws = (sorted({uv[x][k] for x in vs}) for k in (0, 1)); G = np.zeros((len(us), len(ws), 3))
            for x in vs:
                G[us.index(uv[x][0]), ws.index(uv[x][1])] = self.P[x]
            mid = self.mid[0] if G[..., 0].mean() > self.E[0] else self.mid[1]
            far = np.linalg.norm(G - mid, axis=2).mean(0); G = G if far[0] < far[-1] else G[:, ::-1]
            upper = G[..., 2].mean() > mid[2] - .002
            for _ in range(70 if upper else 26):      # why: three strips per lid: some 200 lashes above and 80 below, as people have
                t = self.rng.random() * (len(G) - 1.001); i = int(t); c = G[i] * (1 - t + i) + G[i + 1] * (t - i)
                k = np.linspace(0, 1, 8) * (len(ws) - 1) * (long if upper else .75 * long) * self.rng.uniform(.7, 1.05); j = np.minimum(k.astype(int), len(ws) - 2)
                q = c[j] + (c[j + 1] - c[j]) * np.clip(k - j, 0, 1)[:, None]
                out.append(q + np.linspace(0, 1, 8)[:, None] ** 1.4 * self.rng.normal(0, 1, 3) * (.0009, .0003, .0005))
        self.strands(f"{self.name} Lashes", np.array(out), .00006, .00001, hair_material("lashes", min(.95, self.d.get("hair", {}).get("dark", .8) * 4), .3))

    def brows(self):
        b, h, out = self.d.get("brows", {}), self.d.get("hair", {}), []
        wide, n, down = b.get("wide", 4.5) / 1000, int(b.get("strands", 640)), b.get("down", 6) / 1000      # why: the model's landmarks run along the upper edge
        for ids, side in ((range(17, 22), -1), (range(22, 27), 1)):
            l = self.L[list(ids)][::side]      # from the nose outward
            t = np.linspace(0, 4, 200); i = np.minimum(t.astype(int), 3); line = l[i] + (l[i + 1] - l[i]) * (t - i)[:, None]
            line = np.stack([np.convolve(np.pad(line[:, k], 20, "edge"), np.ones(41) / 41, "valid") for k in range(3)], 1)
            for _ in range(n):
                a = self.rng.beta(1.1, 1.45); m = int(a * 199); tan = line[min(199, m + 6)] - line[max(0, m - 6)]; tan /= np.linalg.norm(tan)
                w = wide * (1 - .75 * a * a) * (.4 + .6 * min(1, a / .2)); off = self.rng.normal(0, .62) * w
                sink = down * (1 + .55 * (1 - a) ** 3)      # why: the inner end sits lower than the arch; as high as that, the face worries whatever the mouth does
                hit, no, _, _ = self.tree.find_nearest(Vector(line[m] + np.array((0, 0, off - sink)))); hit, no = np.array(hit), np.array(no); no = no if no[1] < 0 else -no
                up = np.array((0, 0, 1.0)); lean = np.clip(.8 - 2 * a, -.35, 1)      # why: near the nose the hairs stand up, further out they lie along the brow, upper and lower ones toward each other
                way = tan * (1 - .55 * max(0, lean)) + up * lean * .9 - up * .25 * np.sign(off) * (a > .2) * min(1, abs(off) / w)
                way -= no * (way @ no); way /= np.linalg.norm(way); way += self.rng.normal(0, .2, 3)
                ln = self.rng.uniform(.006, .0098) * (1 - .35 * a); k = np.linspace(0, 1, 6)[:, None]
                out.append(hit + way * ln * k + no * (.0009 * np.sin(k * 2.4) + .0001) + (tan - way) * ln * .35 * k ** 2)
        q = np.array(out); q = q[~self.scarred(q[:, 0])]; white = self.rng.random(len(q)) < self.lost(q[:, 0]) * self.d.get("patches", {}).get("white_hair", .5)
        if white.any():
            self.strands(f"{self.name} Brows white", q[white], .00004, .000008, hair_material("brows white", .02, .1))
        self.strands(f"{self.name} Brows", q[~white], .00004, .000008, hair_material("brows", b.get("dark", h.get("dark", .8)), h.get("red", .4)))

    def grow(self, roots, out, flow, n, lens, lift):
        """Strands that leave the skin, bend with the flow and stay on the head."""
        k = len(roots); q = np.zeros((k, n, 3)); q[:, 0] = roots - out * .001
        way = out * lift + flow(roots) * (1 - lift * .5); way /= np.linalg.norm(way, axis=1)[:, None]
        step, stray = lens[:, None] / (n - 1), self.rng.normal(0, .05, (k, 3))
        for j in range(1, n):
            p = q[:, j - 1] + way * step; f = flow(p); high = .0006 + .0045 * self.rng.random(k) * j / n + self.lay[np.arange(k) % len(self.lay)]
            for i in range(k):
                hit, no, _, _ = self.tree.find_nearest(Vector(p[i]))
                if hit is None:
                    continue
                no = np.array(no); no = no if no @ (p[i] - self.core) > 0 else -no; s = (p[i] - np.array(hit)) @ no
                if s < high[i]:
                    p[i] = p[i] + no * (high[i] - s)
                f[i] -= no * min(0, f[i] @ no)
            q[:, j] = p; way = .55 * way + .45 * f + stray * .5; way /= np.linalg.norm(way, axis=1)[:, None]
        return q

    def locks(self, p, no, lens, comb, gather, curl, stand, tidy, side, hug):
        """Hair in locks: some thousand guides grow over head and shoulders, the others follow the nearest one on their side of the parting."""
        rng, E = self.rng, self.E; most = float(lens.max()); n = int(np.clip(most / .006, 9, 44)); g = rng.choice(len(p), min(len(p), 3600), replace=False)
        P0, N0, ln, sd = p[g], no[g], lens[g], side[g]; q = np.zeros((len(g), n, 3)); q[:, 0] = P0 - N0 * .001
        rank = np.clip((P0[:, 2] - E[2] + .05) / .16, 0, 1); lay = .001 + np.minimum(ln * .16, .013) * rank * rng.uniform(.5, 1, len(g))      # why: what grows higher lies over what grows lower
        way = N0 * .6 + comb(P0, N0, sd) * .6; way /= np.linalg.norm(way, axis=1)[:, None]; stray = rng.normal(0, .07 * (1.2 - tidy), (len(g), 3)); step = ln / (n - 1)
        for j in range(1, n):
            x = q[:, j - 1] + way * step[:, None]; own = np.exp(-step * j / .05)[:, None]; r = x - E; out, by = np.zeros_like(x), np.zeros_like(x)
            for i in range(len(g)):
                hit, m, _, _ = self.tree.find_nearest(Vector(x[i])); m = np.array(m); d = x[i] - np.array(hit); m = m if m @ (d if x[i][2] < E[2] - .12 else x[i] - self.core) > 0 else -m; h = d @ m
                need = lay[i] * min(1, 4 * j / n) + .0006 + (.007 if x[i][2] < E[2] - .1 else 0)
                if h < need and np.linalg.norm(d) < .05:
                    x[i] += m * (need - h); out[i] = m
                if h < .03 and x[i][2] > E[2] - .05:
                    by[i] = m
            f = own * comb(x, N0, sd) + (1 - own) * (np.array((0, .06, -1.0)) * (1 - stand) + N0 * stand)
            before = (r[:, 1] < .035) & (np.abs(r[:, 0]) < .075) & (r[:, 2] < .045) & (r[:, 2] > -.13) & (sd != 0); f[:, 0] += before * sd * .8      # why: parted hair falls beside the face
            f -= out * np.minimum(0, (f * out).sum(1))[:, None] + by * np.maximum(0, (f * by).sum(1))[:, None] * hug; f /= np.linalg.norm(f, axis=1)[:, None] + 1e-9
            k = np.clip(step / .009, .2, .75)[:, None]; way = (1 - k) * way + k * f + stray * .4; way /= np.linalg.norm(way, axis=1)[:, None]; q[:, j] = x
        for _ in range(14 if n > 20 else 0):      # an ear below long hair is no more than a slope
            q[:, 1:-1] = .5 * q[:, 1:-1] + .25 * (q[:, :-2] + q[:, 2:])
        q = self.fringe(q)
        trees = {}
        for v in np.unique(sd):
            w = np.where(sd == v)[0]; trees[v] = KDTree(len(w)); [trees[v].insert(P0[i], int(i)) for i in w]; trees[v].balance()
        near = np.array([trees[v if v in trees else sd[0]].find(x)[1] for v, x in zip(side, p)])
        turns = most / (curl * 1.6) if curl else 0; k = int(np.clip(max(n, turns * 7), n, 110)); t = np.linspace(0, 1, k); u = t[None] * rng.uniform(.86, 1, len(p))[:, None] * (n - 1); i = np.minimum(u.astype(int), n - 2); w = (u - i)[..., None]
        way = np.gradient(q, axis=1); way /= np.linalg.norm(way, axis=2)[..., None] + 1e-9; T = way[near[:, None], i] * (1 - w) + way[near[:, None], i + 1] * w; T /= np.linalg.norm(T, axis=2)[..., None] + 1e-9
        path = q[near[:, None], i] * (1 - w) + q[near[:, None], i + 1] * w
        off = (p - no * .001 - q[near, 0])[:, None]; A = T[:, :1]; ax = np.cross(np.broadcast_to(A, T.shape), T); c = (A * T).sum(2)[..., None]      # turns the distance to the guide along with the bend
        off = off * c + np.cross(ax, np.broadcast_to(off, T.shape)) + ax * (ax * off).sum(2)[..., None] / (1 + np.maximum(c, -.9)); hold = gather * np.clip(t / .7, 0, 1)[None, :, None] ** 1.2
        path = path + off * (1 - hold) + rng.normal(0, .0011 * (1.3 - tidy), (len(p), 1, 3)) * t[None, :, None]
        if curl:      # one spring per lock, wider or narrower along the way; every hair a little out of step. Wide waves are flat: their bend has the width of the curl, not they themselves
            alone = np.interp(curl, (.02, .05), (1, .12)); own = alone * rng.random(len(q)) + .3 * np.sin(P0[:, 0] * 40 + P0[:, 1] * 25)
            ref = np.cross(T, np.array((.31, .2, .93))); ref /= np.linalg.norm(ref, axis=2)[..., None] + 1e-9; two = np.cross(T, ref); m = rng.uniform(.75, 1.3, len(q))[near]
            ph = 2 * np.pi * (own[near][:, None] + (ln[near] / (curl * 1.6 * m))[:, None] * t[None]) * np.where(rng.random(len(q)) < .5 * alone, -1, 1)[near][:, None] + rng.normal(0, .35, (len(p), 1))
            R = (curl * m * np.interp(curl, (.01, .05), (.42, .13)))[:, None] * np.clip(t[None] * ln[near][:, None] / (curl * 1.5), 0, 1) * rng.uniform(.8, 1.15, (len(p), 1)); path = path + (R * np.cos(ph))[..., None] * ref + (R * np.sin(ph))[..., None] * two
        return path

    def fringe(self, q):
        """Cut above the eyes, not quite straight: hair before the eyes would be cut or combed away."""
        cut = self.d["hair"].get("fringe", 28) / 1000; n = q.shape[1]
        for a in q:
            r = a - self.E; low = np.where((np.abs(r[:, 0]) < .048) & (r[:, 1] < .03) & (r[:, 2] < cut + .006 * np.sin(a[0, 0] * 420)))[0]
            if len(low) and low[0] > 1:
                u = np.linspace(0, low[0] - 1, n); a[:] = np.stack([np.interp(u, np.arange(n), a[:, c]) for c in range(3)], 1)
        return q

    def bald(self, p):
        """What age takes first: the temples, then the crown, then all between; sides and back stay."""
        t = self.d["hair"].get("bald", 0); r = p - self.E
        if not t:
            return np.ones(len(p))
        top = np.clip((r[:, 2] - .035) / .03, 0, 1); temple = .15 + 6 * np.clip(r[:, 1] - .0, 0, 1) + 5 * np.clip(.045 - np.abs(r[:, 0]), 0, 1); crown = .4 + 9 * np.linalg.norm(r - (0, .125, .09), axis=1)
        goes = np.minimum(temple, crown); return 1 - top * np.clip((t * 1.15 - goes) / .12, 0, 1)

    def hair(self):
        h, E, rng = self.d.get("hair", {}), self.E, self.rng
        if h.get("style", "none") == "none":
            return
        m = hair_material("hair", h.get("dark", .8), h.get("red", .4)); curl = h.get("curl", 0) / 1000
        p, no = self.scatter(self.skinf, 2 * int(h.get("strands", 100000))); keep = rng.random(len(p)) < self.scalp(p) ** 1.5 * self.bald(p); p, no = p[keep], no[keep]
        if h["style"] in ("short", "loose"):
            mm = [*h.get("mm", (9, 49) if h["style"] == "short" else (260, 300))]; low, top, back = np.array(mm if len(mm) == 3 else [*mm, mm[0]]) / 1000
            part = {"none": None, "middle": 0, "left": .03, "right": -.03}[h.get("part", "none" if h["style"] == "short" else "middle")]; to = h.get("comb", "forward" if part is None else "side"); crown = E + np.array((.01, .12, .105))
            side = np.zeros(len(p)) if part is None else np.where(p[:, 0] > E[0] + part, 1.0, -1.0)
            if part is not None:      # why: a parting shows the skin
                keep = (np.abs(p[:, 0] - E[0] - part - .0015 * np.sin(p[:, 1] * 190)) > .0011) | (p[:, 1] > crown[1]) | (p[:, 2] < E[2] + .03); p, no, side = p[keep], no[keep], side[keep]
            def comb(q, out, sd):
                o = q - crown; o[:, 2] *= .4; o /= np.linalg.norm(o, axis=1)[:, None] + 1e-9; t = np.clip((q[:, 2] - E[2] - .05) / .035, 0, 1)[:, None]; r = q - self.shift
                over = {"forward": np.array((.3, -.8, .1)) + .8 * o, "back": np.array((0, 1.0, .25)) + 0 * o, "up": out + (0, -.15, .5), "side": np.where((q[:, 1] < crown[1])[:, None], sd[:, None] * (1.0, 0, 0) + (0, .12, .1), o + (0, 0, -.2))}[to]
                f = over if to == "up" else t * over + (1 - t) * (np.array((0, .9, -.6)) if to == "back" else np.array((0, .3, -1.0)))
                return f + .2 * (1.2 - tidy) * np.stack((np.sin(r[:, 1] * 160), np.sin(r[:, 0] * 140), np.sin(r[:, 0] * 90 + r[:, 1] * 110)), 1)
            tidy = h.get("tidy", .6); up = np.clip((p[:, 2] - E[2] - .02 - .25 * np.clip(np.abs(p[:, 0] - E[0]) - .04, 0, 1)) / .085, 0, 1) ** 1.6; behind = np.clip((p[:, 1] - E[1] - .1) / .04, 0, 1); ln = (low + (back - low) * behind) * (1 - up) + top * up; ln = ln * rng.uniform(.93, 1.03, len(p)) * (1 + (.22 if top < .1 else .05) * (.5 - tidy + np.sin(p[:, 0] * 420 + 3 * np.sin(p[:, 1] * 160)) * np.sin(p[:, 1] * 310)))      # why: cut in locks, not with a ruler
            stand = 0 if not curl else float(np.clip((.016 - curl) / .009, 0, .85)); q = self.locks(p, no, ln, comb, h.get("locks", .85 if curl else .5), curl, stand, tidy, side, 0 if to == "up" else .9 * (1 - stand)); fine = .00004, .000028
        else:
            up, back = np.array(h.get("knot", (0, 0))) / 1000; knot = E + np.array((0, .185 + back, up)); hit, _, _, d = self.tree.ray_cast(Vector(self.core), Vector(knot - self.core).normalized())
            if hit is not None and np.linalg.norm(knot - self.core) < d + .017:      # why: a knot sits on the head, not in it
                knot = self.core + (knot - self.core) / np.linalg.norm(knot - self.core) * (d + .017)
            def flow(q):
                o = knot - q; o[:, 2] += .25 * np.clip(-o[:, 1] + .12, 0, 1); o /= np.linalg.norm(o, axis=1)[:, None]; r = q - self.shift
                return o + .05 * np.stack((np.sin(r[:, 2] * 150), 0 * r[:, 0], np.sin(r[:, 0] * 120)), 1)
            q = self.grow(p, no, flow, 14, np.linalg.norm(knot - p, axis=1) * rng.uniform(.95, 1.2, len(p)), .12); fine = .00004, .000025; self.tied(knot, h, m, curl)
            t = np.linspace(0, 1, 14)[None, :, None]; s = q[rng.choice(len(q), 260)].copy(); o = s - self.core; o /= np.linalg.norm(o, axis=2)[..., None]      # why: no head of hair without loose ones
            q = np.concatenate((q, s + o * t * rng.uniform(.001, .008, 260)[:, None, None]))
        self.strands(f"{self.name} Hair", q, *fine, m)

    def tied(self, knot, h, m, curl):
        """What hangs from the knot or is wound around it."""
        rng, n = self.rng, 7000; how, mm = h.get("tail", "loose"), h.get("mm", (170,)); long = max(mm) / 1000; k = 14 if how == "loose" and not curl else 90; t = np.linspace(0, 1, k)[None, :, None]; hang = lambda t: knot + t * np.array((0, .03, -long)) + np.array((0, .05, 0)) * np.sin(t * 2.2)
        if how == "bun":      # wound: every hair goes round the knot, over and under the others
            a = 2 * np.pi * (rng.random((n, 1)) + 1.3 * t[..., 0]); b = 2 * np.pi * rng.random((n, 1)) + 2.2 * t[..., 0]; r = .016 * np.sqrt(rng.uniform(.55, 1, (n, 1)))
            o = knot - self.core; o /= np.linalg.norm(o); u = np.cross(o, (1, 0, 0)); u /= np.linalg.norm(u); v = np.cross(o, u); w = (.021 + r * np.cos(b))[..., None]
            q = knot + o * (.024 + r * np.sin(b) * 1.1)[..., None] + u * w * np.cos(a)[..., None] + v * w * np.sin(a)[..., None]
        elif how == "braid":      # three locks, each a third of a turn behind the other
            ph = 2 * np.pi * (rng.integers(0, 3, (n, 1)) / 3 + t[..., 0] * long / .044); w = 1 - .45 * t[..., 0]; c = rng.normal(0, .0036, (n, 1, 2)); q = knot + t * np.array((0, 0, -long)) + np.array((0, .02, 0)) * np.sin(t * 3) + np.stack(((.009 * np.sin(ph) + c[..., 0]) * w, (.0048 * np.sin(2 * ph) + c[..., 1]) * w, 0 * ph), -1)
        else:
            q = hang(t) + rng.normal(0, .007, (n, 1, 3)) * (.6 + 1.6 * t) * (1 - .5 * t)
            if curl:
                ph = 2 * np.pi * (rng.integers(0, 40, (n, 1)) / 40 + t[..., 0] * long / (curl * 1.6)); q = q + curl / 2 * np.clip(t * 5, 0, 1) * np.stack((np.cos(ph), np.sin(ph), 0 * ph), -1)
        self.strands(f"{self.name} Tail", q + rng.normal(0, .0012 * 14 / k, (n, k, 3)).cumsum(1) * .5, .00004, .00001, m)

    def on_skin(self, x, z):
        hit = self.tree.ray_cast(Vector((x, self.E[1] - .3, z)), Vector((0, 1, 0)))[0]
        if hit is None:
            raise Refused(f"scars: {(x - self.E[0]) * 1000:.0f}, {(z - self.E[2]) * 1000:.0f}: there is no skin there")
        return np.array(hit)

    def scars(self):
        """Pieces of line on the skin. A cleft lip leaves one from the border of the lip up into the nostril, along the edge of the groove."""
        L, E, out = self.L, self.E, []; c = self.d.get("cleft"); lines = [(E[[0, 2]] + np.array(s["from"]) / 1000, E[[0, 2]] + np.array(s["to"]) / 1000, s.get("mm", 1.5), s.get("high", 0)) for s in self.d.get("scars", [])]
        for g in ({"left": (1,), "right": (-1,), "both": (-1, 1)}[c["side"]] if c else ()):
            low, high = (L[52], L[34]) if g > 0 else (L[50], L[32]); s = c.get("scar", .5); a, b = np.array((low[0] + g * .0004, low[2] - .0035)), np.array((high[0] + g * .0022, high[2] + .0002)); k = a + (b - a) * .45 + (g * .0009, 0)
            lines += [(a, k, .8 + 1.4 * s, .7 * s), (k, b, .7 + 1.2 * s, .5 * s)]
        self.lines = [(p, q, mm) for p, q, mm, _ in lines]
        for p, q, mm, high in lines:
            pts = [self.on_skin(*(p + (q - p) * t)) - self.shift for t in np.linspace(0, 1, 4)]; out += [(tuple(u), tuple(v), mm, high) for u, v in zip(pts, pts[1:])]
        return out

    def patches(self):
        """A picture seen from the front of where the pigment is gone: sharp, bulging edges, much alike left and right but never mirrored, with some islands left. Hair asks the same picture."""
        c = self.d.get("patches"); self.lost = lambda p: np.zeros(len(p))
        if not c:
            return None
        L, E, rng = self.L, self.E, np.random.default_rng(self.d["person"] + 5); N, wide = 1024, .22; g = (np.arange(N) + .5) / N * wide - wide / 2; x, z = np.meshgrid(g + E[0], g + E[2] - .03); f = np.full(x.shape, -9.0); size = c.get("size", .5)
        wave = lambda u, v, k, seed: sum(np.sin(u * k * a + v * k * b + e) for a, b, e in np.random.default_rng(seed).normal(0, 1, (7, 3)) * (1, 1, 9)) / 3.7
        for name in c["where"]:
            marks_, w, h = AREAS[name]; m = L[list(marks_)].mean(0)
            for s in (1, -1) if name in ("eyes", "cheeks", "ears") else (0,):
                if s and c.get("side", "both") != "both" and s != (1 if c["side"] == "left" else -1):
                    continue
                cx = E[0] + s * abs(m[0] - E[0]) if s else E[0]; k = (.45 + .9 * size) * rng.uniform(.88, 1.14); f = np.maximum(f, 1 - np.hypot((x - cx) / (w * k / 1000), (z - m[2]) / (h * k / 1000)))
        if c.get("side", "both") != "both":      # why: the kind on one side stops at the middle
            f = np.where((x - E[0]) * (1 if c["side"] == "left" else -1) > .001 * wave(x, z, 200, 4), f, -9)
        ax = np.abs(x - E[0]); f = f + .26 * wave(ax, z, 110, 1) + .13 * wave(x, z, 220, 2) + .025 * wave(x, z, 600, 3); isle = np.clip((wave(x, z, 1000, 6) - 1.5) / .12, 0, 1) * (f < .3); a = np.clip(f / .03 + .5, 0, 1) * (1 - isle)
        px = np.ones((N, N, 4), np.float32); px[..., :3] = a[..., None]; img = bpy.data.images.new(f"{self.name} patches", N, N, float_buffer=True, is_data=True); img.pixels.foreach_set(px.ravel()); img.update(); img.pack()
        def lost(p):
            i, j = (np.clip(((p[:, k] - E[k] + o) / wide + .5) * N, 0, N - 1).astype(int) for k, o in ((0, 0), (2, .03))); return a[j, i] * (p[:, 1] < E[1] + .1)
        self.lost = lost
        return img, ((E - self.shift)[0], (E - self.shift)[2] - .03), wide

    def scarred(self, p):
        """Where no hair grows."""
        out = np.zeros(len(p), bool)
        for a, b, mm in self.lines:
            q = p[:, [0, 2]] - a; t = np.clip(q @ (b - a) / max((b - a) @ (b - a), 1e-12), 0, 1); out |= (np.linalg.norm(q - t[:, None] * (b - a), axis=1) < mm / 1800) & (p[:, 1] < self.E[1] + .06)
        return out

    def moles(self):
        """Where they are on the skin, in the space of the pattern."""
        out = []
        for m in self.d.get("moles", []):
            x, z = m["at"]; hit = self.tree.ray_cast(Vector(self.E + np.array((x / 1000, -.3, z / 1000))), Vector((0, 1, 0)))[0]
            if hit is None:
                raise Refused(f"moles: {m['at']}: there is no skin there")
            out.append((*(np.array(hit) - self.shift), m["mm"], m.get("high", 0)))
        return out

    def side(self, q):
        """The strip before the ears, where beard and hair of the head meet."""
        L, E = self.L, self.E
        return np.clip(1 - np.abs(q[:, 1] - E[1] - .062) / .013, 0, 1) * np.clip((q[:, 2] - L[33][2] + .012) / .01, 0, 1) * np.clip((E[2] + .004 - q[:, 2]) / .01, 0, 1)

    def whiskers(self):
        """Beard as strands: as dense, as thick and in the direction as it grows, per part of the face. What is not beard was shaven, days ago."""
        b, L, rng = self.d["beard"], self.L, self.rng; style = b["style"]
        N = 60000; p, no = self.scatter(self.skinf, N); t = KDTree(len(self.at))
        for i, v in enumerate(self.at):
            t.insert(self.P[v], i)
        t.balance(); grows = self.beard[[t.find(x)[1] for x in p]]; near = grows > .02; p, no, grows = p[near], no[near], grows[near]
        area = sum(np.linalg.norm(np.cross(self.P[f[i]] - self.P[f[0]], self.P[f[i + 1]] - self.P[f[0]])) / 2 for f in (self.F[j] for j in self.skinf) for i in range(1, len(f) - 1)) * 1e4      # cm2
        x, y, z = (p - (L[33][0], 0, 0)).T; wide = abs(L[54][0] - L[48][0]) / 2; front = y < L[48][1] + .02
        lip = front & (z > L[48][2]) & (z < L[33][2] + .002) & (np.abs(x) < wide + .012); chin = front & ~lip & (np.abs(x) < wide + .004); neck = z < L[8][2] - .004; side = self.side(p) > .1
        # why: hairs to a square centimetre, see references/evidence.md: upper lip 80 to 110, chin 70 to 120, upper cheek 30 to 80, lower cheek 20 to 40
        dense = np.where(lip, 105, 0) + np.where(lip, 0, np.where(chin, 95, np.where(neck, 45, np.where(side, 65, 42))))
        keep = rng.random(len(p)) < np.where(lip, np.clip(grows * 1.6, 0, 1), grows ** .7) * dense * area / N; p, no, lip, chin, neck, side, grows = (a[keep & ~self.scarred(p)] for a in (p, no, lip, chin, neck, side, grows)); x = p[:, 0] - L[33][0]
        long = {"shaven": np.zeros(len(p), bool), "full": ~neck | (p[:, 2] > L[8][2] - .016), "moustache": lip, "goatee": lip | chin, "sideburns": side | (~lip & ~chin & ~neck & (p[:, 1] > L[48][1] + .035))}[style]
        s = np.sign(x)[:, None]; mid = np.clip(np.abs(x) / wide, 0, 1)[:, None]
        way = np.where(lip[:, None], s * mid * (.8, 0, 0) + (0, -.05, -.8), np.where(chin[:, None], s * mid * (.15, 0, 0) + (0, -.3, -1.0), np.where(neck[:, None], (0, -.15, -.6), (0, -.12, -1.0))))
        way = way + rng.normal(0, 1, (len(p), 3)) * np.where(neck, .45, .14)[:, None]      # why: in the neck it grows every which way
        h = self.d.get("hair", {}); dark, red = b.get("dark", (1 + h.get("dark", .8)) / 2), b.get("red", min(1, h.get("red", .4) + .15))      # why: a beard is mostly redder than the hair above it; its hairs are thick and stand alone, light that passes them makes them blond
        grey = rng.random(len(p)) < np.maximum(b.get("grey", 0) * np.where(chin, 1.4, .8), self.lost(p) * self.d.get("patches", {}).get("white_hair", .5))
        def put(what, q, m, r0, r1):
            for g, dk in ((~grey[m], dark), (grey[m], .04)):
                if g.any():
                    self.strands(f"{self.name} {what}{' grey' if dk == .04 else ''}", q[g], r0, r1, hair_material(f"{what} {dk}", dk, red if dk != .04 else .1, .35))
        short = ~long
        if short.any():      # why: it grows .27 to .47 mm a day
            k = np.linspace(0, 1, 3)[None, :, None]; ln = (.00012 + .0004 * b.get("days", 1)) * rng.uniform(.6, 1.2, short.sum())[:, None, None]; w = way[short] - no[short] * (way[short] * no[short]).sum(1)[:, None]; w /= np.linalg.norm(w, axis=1)[:, None]
            put("Stubble", p[short][:, None] - no[short][:, None] * .0002 + ln * (.75 * no[short][:, None] + .65 * w[:, None]) * k, short, .00005, .00004)
        if long.any():
            mm = b.get("mm", 12) / 1000; P_, no_, way_ = p[long], no[long], way[long]
            ln = mm * np.where(lip, .85, np.where(chin, 1, np.where(neck, .5, .65)))[long] * rng.uniform(.55, 1.1, long.sum()) * np.clip(.35 + grows[long], 0, 1)
            if mm <= .02:
                ln = np.where(lip[long], np.minimum(ln, np.clip(P_[:, 2] - L[51][2], .002, 1) + .004), ln)      # trimmed at the lip
            was, self.lay = self.lay, self.lay * min(1, mm / .025)
            curl = rng.normal(0, 1, (long.sum(), 3)); turn = iter(range(99)); flow = lambda r: (lambda f: f / np.linalg.norm(f, axis=1)[:, None])(way_ + .22 * curl * np.sin(next(turn) * 1.1 + curl[:, :1] * 3))
            q = self.grow(P_, no_, flow, 8, ln, .5); self.lay = was
            put("Beard", q, long, .00007, .00004)

    def down(self):
        """Down on the cheeks gives a soft rim against the light. Stubble where a beard grows."""
        rng = self.rng; p, no = self.scatter(self.by["M_Face"], 26000)
        keep = (p[:, 2] > self.L[8][2] - .02) & (np.linalg.norm(p - self.L[62], axis=1) > .028); p, no = p[keep], no[keep]
        hang = lambda no: (lambda w: w / (np.linalg.norm(w, axis=1)[:, None] + 1e-9))(np.array((0, .15, -1.0)) - no * (no @ np.array((0, .15, -1.0)))[:, None])
        k = np.linspace(0, 1, 4)[None, :, None]; ln = rng.uniform(.0007, .002, len(p))[:, None, None]
        self.strands(f"{self.name} Down", p[:, None] + ln * (no[:, None] * .55 * k + hang(no)[:, None] * k * .9 + rng.normal(0, .12, (len(p), 1, 3)) * k), .000007, .000002, hair_material("down", .12, .2, .35))
        if self.d.get("beard"):
            self.whiskers()
        elif self.d.get("stubble"):
            p, no = self.scatter(self.skinf, 60000); t = KDTree(len(self.at))
            for i, v in enumerate(self.at):
                t.insert(self.P[v], i)
            t.balance()
            keep = rng.random(len(p)) < self.beard[[t.find(x)[1] for x in p]] * self.d["stubble"]; p, no = p[keep], no[keep]
            if len(p):
                k = np.linspace(0, 1, 3)[None, :, None]; ln = rng.uniform(.0004, .0012, len(p))[:, None, None]; h = self.d.get("hair", {})
                self.strands(f"{self.name} Stubble", p[:, None] - no[:, None] * .0002 + ln * .7 * (no[:, None] + hang(no)[:, None]) * k, .00004, .00003, hair_material("stubble", h.get("dark", .8), h.get("red", .4)))


    def neck(self):
        """Two joints, low in the neck and between the ears: nobody holds his head straight. The skin bends between them, everything else sits on the skull."""
        E, (_, y, z) = self.E, self.P[self.at].T - self.E[:, None]
        rig = bpy.data.objects.new(f"{self.name} Rig", bpy.data.armatures.new(f"{self.name} Rig")); bpy.context.scene.collection.objects.link(rig)
        bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT")
        low, high = E + np.array((0, .105, -.19)), E + np.array((0, .085, -.035)); bones = {}
        for n, a, b in (("neck", low, high), ("head", high, high + np.array((0, 0, .15)))):
            bones[n] = rig.data.edit_bones.new(n); bones[n].head, bones[n].tail = a, b
        bones["head"].parent = bones["neck"]; bpy.ops.object.mode_set(mode="OBJECT"); rig.hide_render = True
        up = np.clip((z + .155 - .55 * np.clip(y, 0, .12)) / .04, 0, 1); up = up * up * (3 - 2 * up)      # why: the skull begins under the chin in front and higher at the nape
        some = np.clip((z + .215) / .09, 0, 1); some = some * some * (3 - 2 * some) * (1 - up)
        for n, w in (("head", up), ("neck", some)):
            g = self.head.vertex_groups.new(name=n)
            for i in np.flatnonzero(w > .001):
                g.add([int(i)], float(w[i]), "REPLACE")
        g = self.head.vertex_groups.new(name="chest")
        for i in np.flatnonzero(up + some < .999):
            g.add([int(i)], float(1 - up[i] - some[i]), "REPLACE")
        bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT"); c = rig.data.edit_bones.new("chest"); c.head, c.tail = low - np.array((0, 0, .1)), low; rig.data.edit_bones["neck"].parent = c; bpy.ops.object.mode_set(mode="OBJECT")
        m = self.head.modifiers.new("Rig", "ARMATURE"); m.object = rig; self.head.modifiers.move(len(self.head.modifiers) - 1, 0)
        bpy.context.view_layer.update()
        for o in list(bpy.data.objects):
            if o.name.startswith(self.name + " ") and o is not rig:
                at = o.matrix_world.copy(); o.parent, o.parent_type, o.parent_bone = rig, "BONE", "head"; bpy.context.view_layer.update(); o.matrix_world = at
        self.head["rig"] = rig.name


def head(d, cache, name="Head"):
    check(d)
    h = Head(d, cache, name)
    h.face(); h.eyes(); h.lashes(); h.brows(); h.hair(); h.down(); h.neck()
    return h


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("spec"); ap.add_argument("--out", required=True); ap.add_argument("--name", default="Head")
    a = ap.parse_args(cli_args())
    d = read_json(a.spec)
    if not os.path.isabs(str(d.get("model", ""))):
        d["model"] = os.path.join(os.path.dirname(os.path.abspath(a.spec)), str(d.get("model", "")))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        h = head(d, os.path.splitext(os.path.abspath(a.out))[0] + "_shapes.npz", a.name)
    except Refused as e:
        sys.exit(f"refused: {e}")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))
    made = [o.name for o in bpy.data.objects if o.name.startswith(a.name + " ")]
    print(f"RESULT {a.name}: {len(h.at)} points of skin, {len(h.head.data.shape_keys.key_blocks) - 1} movements; {', '.join(made)}. It is at rest now: pose_face.py gives it an expression")


if __name__ == "__main__":
    main()
