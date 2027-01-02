#!/usr/bin/env python3
"""Set the parts of a rigged body to measured lengths: a child, somebody of 1.31 m with short limbs, long legs, a short neck, broad hands.

usage: body_sizes.py sizes.json --blend figure.blend --body Body [--out sized.blend]        without --out it only measures
Before pose_figure.py. Scaling a whole adult down gives a doll: a child has a large head and short legs, and with achondroplasia the trunk is nearly that of anybody.

sizes.json {"seen_in": "s4 table 2; p3", "stature": 1310,
            "parts": {"thigh": 265, "shin": "x0.62", "upperarm": ["x0.5", 1.05], "head": "x1.06", "hand": ["x0.7", 1.0]}}
parts      upperarm, forearm, hand, thigh, shin, foot, trunk, neck, head. A number: mm from joint to joint (head: joint to crown). "x0.62": against what the body has.
           Two values: how long, and how thick against what it has (left out: thickness goes along by a third)
stature    mm, barefoot and upright. Off by more than 2% after the parts are done: refused, for then one of the sources is about somebody else
Prints sitting height, legs and arm span as well: compare those with the source.
"""
import argparse, os, re, sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from body import Body
from common import cli_args, read_json

PARTS = ("upperarm", "forearm", "hand", "thigh", "shin", "foot", "trunk", "neck", "head")


class Refused(Exception):
    pass


def belongs(rig, b):
    """{bone: (part, side)}: a bone nobody knows goes with its parent."""
    kind = {n: (k, s) for (k, s), v in b.bones.items() for n in v}; out = {}
    word = {"finger": "hand", "spine": "trunk", "pelvis": "trunk", "clavicle": "trunk", "eye": "head"}
    for x in sorted(rig.data.bones, key=lambda x: len(x.parent_recursive)):
        k, s = kind.get(x.name, (None, ""))
        k = word.get(k, k)
        out[x.name] = (k, s if k not in ("trunk", "neck", "head") else "") if k in PARTS else out.get(x.parent.name, ("trunk", "")) if x.parent else ("trunk", "")
    return out


def lines(rig, b, top):
    """{(part, side): (from, to)} in the rest pose."""
    j = lambda n, s="": b.joint(n, s, True); out = {}
    for s in "LR":
        for k, a, z in (("upperarm", "shoulder", "elbow"), ("forearm", "elbow", "wrist"), ("thigh", "hip", "knee"), ("shin", "knee", "ankle")):
            if j(a, s) is not None and j(z, s) is not None:
                out[k, s] = (j(a, s), j(z, s))
        w = j("wrist", s); tips = [b.rest[n][1] for n in b.bones.get(("finger", s), [])]
        if w is not None and tips:
            out["hand", s] = (w, max(tips, key=lambda p: (p - w).length))
        f = b.first("foot", s)
        if f:
            t = b.toe.get(s); out["foot", s] = (b.rest[f][0], b.rest[t][1] if t else b.rest[f][1])
    neck, head = b.first("neck"), b.first("head"); hips = [out["thigh", s][0] for s in "LR" if ("thigh", s) in out]
    if neck and head and hips:
        low = sum(hips, Vector()) / len(hips); up = b._up(); n, h = b.rest[neck][0], b.rest[head][0]
        out["trunk", ""] = (low, n); out["neck", ""] = (n, h); out["head", ""] = (h, h + up * (top - h.dot(up)))
    return out


def wanted(v, now, k):
    m = re.fullmatch(r"x(\d*\.?\d+)", str(v))
    f = float(m[1]) if m else float(v) / now if isinstance(v, (int, float)) and v > 0 else None
    if f is None or not .3 <= f <= 1.6:
        raise Refused(f"{k}: {v}: mm from joint to joint, or \"x0.6\" against what the body has ({now:.0f} mm); .3 to 1.6 times that. Further off, start from another body")
    return f


def table(L, unit, low, top):
    n = lambda k: np.mean([(b - a).length for (p, _), (a, b) in L.items() if p == k]) * unit
    hip = np.mean([a.z for (p, _), (a, b) in L.items() if p == "thigh"]); wide = abs((L["upperarm", "L"][0] - L["upperarm", "R"][0]).length)
    out = {k: n(k) for k in PARTS if any(p == k for p, _ in L)}
    return {**out, "stature": (top - low) * unit, "legs": (hip - low) * unit, "sitting": (top - hip) * unit + 85 * (top - low) * unit / 1750, "span": wide * unit + 2 * sum(out[k] for k in ("upperarm", "forearm", "hand"))}


def size(rig, meshes, spec):
    if not re.search(r"\b[a-z]+\d+\b", str(spec.get("seen_in", ""))):
        raise Refused("seen_in: the study or photo these lengths come from, by its number in sources.md. Of a group of people: its mean and its spread, and no two alike")
    if set(spec) - {"seen_in", "stature", "parts"} or set(spec.get("parts", {})) - set(PARTS):
        raise Refused(f"unknown: {', '.join(sorted(set(spec) - {'seen_in', 'stature', 'parts'} | set(spec.get('parts', {})) - set(PARTS)))}. Parts: {', '.join(PARTS)}")
    b = Body(rig); unit = b.scale * 1000; M = [rig.matrix_world.inverted() @ o.matrix_world for o in meshes]
    if b._up().z < .9:
        raise Refused("the skeleton does not stand along z in its rest pose. Apply its rotation first (Ctrl A)")
    every = [np.array([m @ v.co for v in o.data.vertices]) for o, m in zip(meshes, M)]; skin = every[int(np.argmax([len(p) for p in every]))]; low, top = skin[:, 2].min(), skin[:, 2].max()
    L = lines(rig, b, top)
    if len({k for k, _ in L}) < 6 or ("trunk", "") not in L:
        raise Refused(f"only {', '.join(sorted({k for k, _ in L}))} found in this skeleton. Name its bones so that the parts can be read")
    before = table(L, unit, low, top); want = {}
    for k, v in spec.get("parts", {}).items():
        long, thick = v if isinstance(v, (list, tuple)) and len(v) == 2 else (v, None); f = wanted(long, before[k], k)
        t = float(thick) if thick is not None else 1 + (f - 1) / 3
        if not .5 <= t <= 1.8:
            raise Refused(f"{k}: thickness {t:g}: .5 to 1.8 times what the body has")
        want[k] = (f, t)
    own = belongs(rig, b); T = {}
    for x in sorted(rig.data.bones, key=lambda x: len(x.parent_recursive)):
        k, s = own[x.name]; f, t = want.get(k, (1, 1)); a, z = L.get((k, s), (None, None)); u = np.array((z - a).normalized()) if a is not None else np.array((0, 0, 1.0))
        A = np.eye(3) * t + np.outer(u, u) * (f - t); h = np.array(x.head_local); up = T[x.parent.name] if x.parent else None
        T[x.name] = (A, (up[0] @ h + up[1] if up else h) - A @ h)
    root = next(iter(T))
    for o, m in zip(meshes, M):
        names = [g.name for g in o.vertex_groups]; n = len(o.data.vertices); A, c, w = np.zeros((n, 3, 3)), np.zeros((n, 3)), np.zeros(n)
        for v in o.data.vertices:
            for g in v.groups:
                if g.group < len(names) and names[g.group] in T and g.weight > 0:
                    a_, c_ = T[names[g.group]]; A[v.index] += a_ * g.weight; c[v.index] += c_ * g.weight; w[v.index] += g.weight
        lost = w < 1e-6; A[lost], c[lost], w[lost] = T[root][0], T[root][1], 1; A /= w[:, None, None]; c /= w[:, None]; R, d = np.array(m.to_3x3()), np.array(m.translation); I = np.linalg.inv(R)
        keys = o.data.shape_keys.key_blocks if o.data.shape_keys else [None]
        for key in keys:
            src = key.data if key else o.data.vertices; p = np.empty(n * 3, np.float32); src.foreach_get("co", p); q = np.einsum("nij,nj->ni", A, p.reshape(-1, 3) @ R.T + d) + c; src.foreach_set("co", ((q - d) @ I.T).astype(np.float32).ravel())
        if o.data.shape_keys:
            p = np.empty(n * 3, np.float32); keys[0].data.foreach_get("co", p); o.data.vertices.foreach_set("co", p)
        o.data.update()
    for x in bpy.context.selected_objects:
        x.select_set(False)
    bpy.context.view_layer.objects.active = rig; rig.select_set(True); bpy.ops.object.mode_set(mode="EDIT")
    ends = {e.name: (np.array(e.head), np.array(e.tail), e.roll) for e in rig.data.edit_bones}
    for e in rig.data.edit_bones:
        e.use_connect = False
    for e in rig.data.edit_bones:
        A, c = T[e.name]; h, t, r = ends[e.name]; e.head, e.tail = Vector(A @ h + c), Vector(A @ t + c); e.roll = r
    bpy.ops.object.mode_set(mode="OBJECT")
    skin = [np.array([m @ v.co for v in o.data.vertices]) for o, m in zip(meshes, M)][int(np.argmax([len(p) for p in every]))]; new_low, new_top = skin[:, 2].min(), skin[:, 2].max()
    rig.location = rig.location + rig.matrix_world.to_3x3() @ Vector((0, 0, low - new_low))      # back on the ground
    for o in meshes:
        if o.parent != rig:
            o.location = o.location + rig.matrix_world.to_3x3() @ Vector((0, 0, low - new_low))
    bpy.context.view_layer.update(); after = table(lines(rig, Body(rig), new_top), unit, new_low, new_top)
    print("mm            before   after"); print("\n".join(f"{k:12}{before[k]:8.0f}{after[k]:8.0f}" for k in before)); print(f"sitting / stature {after['sitting'] / after['stature']:.2f} (most adults .51 to .54); span / stature {after['span'] / after['stature']:.2f} (most about 1)")
    if spec.get("stature") and abs(after["stature"] / spec["stature"] - 1) > .02:
        raise Refused(f"stature: the parts add up to {after['stature']:.0f} mm, asked was {spec['stature']:g}. Legs count from the hip joint; which part is not measured yet?")
    return after


def main():
    a = argparse.ArgumentParser(usage=__doc__[__doc__.index("usage:") + 7:]); a.add_argument("spec"); a.add_argument("--blend", required=True); a.add_argument("--body", required=True); a.add_argument("--out"); a = a.parse_args(cli_args())
    try:
        spec = read_json(a.spec); bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend)); body = bpy.data.objects.get(a.body)
        rig = next((m.object for m in body.modifiers if m.type == "ARMATURE" and m.object), None) if body and body.type == "MESH" else None
        if not rig:
            raise Refused(f"--body {a.body}: a mesh with an armature. There are: {', '.join(o.name for o in bpy.data.objects if o.type == 'MESH')}")
        size(rig, [o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)], spec)
        if a.out:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out)); print(f"RESULT {a.body} has its sizes, in {a.out}. Now look: from the front and the side, beside {spec['seen_in']}")
    except Refused as e:
        print(f"refused: {e}"); sys.exit(1)


if __name__ == "__main__":
    main()
