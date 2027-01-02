"""What grows or breaks, ready to use as part: grown.leaf, grown.rosette (palm crown, fern), grown.trunk, grown.tree, grown.stone.
No two are alike: every node gets a seed of its own from its id, and each leaf, branch and corner its own departure. vary is that
spread, 0 to 1: 0.15 means that lengths and angles mostly lie within 15% of the given one. Sizes, counts, angles and shapes are read
from photos of this species or this rock: rows in the book, never a default. Lengths in metres, angles in degrees, z up, foot at z = 0.
shape: [[t, w], ...] with t from foot (0) to tip (1) and w the half width, largest 1; or a file of trace_outline.py or fit_curve.py with
the foot at the bottom. Leaves are single sheets: tags: [two_sided]. The attribute "vary" holds a chance number per leaf for its colour.
A wood: make 4 to 8 of these, source: true, and scatter them with their own turn and size. Cost: see the RESULT of build_scene.py."""
import math

import bmesh, bpy
import numpy as np
from mathutils import Vector, noise

from native_parts import _points

GOLD = math.pi * (3 - math.sqrt(5))      # why: the angle between one leaf and the next on most plants with a rosette


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _half(shape, t):
    """Half widths at t, largest 1."""
    if isinstance(shape, str):
        p = np.array(_points(shape)[0], float)[:, :2]
        q = np.concatenate([a + (b - a) * np.linspace(0, 1, 20, endpoint=False)[:, None] for a, b in zip(p, np.roll(p, -1, 0))])
        y = (q[:, 1] - q[:, 1].min()) / np.ptp(q[:, 1])
        at = np.linspace(0, 1, 41)
        w = np.array([np.ptp(q[abs(y - k) < .02, 0]) if (abs(y - k) < .02).any() else 0 for k in at])
    else:
        at, w = np.array(sorted(shape), float).T
    if not w.max() > 0:
        raise ValueError("shape or profile has no width")
    return np.interp(t, at, w / w.max())


def _need(**k):
    """Says which size is wrong, instead of a crash or a strange shape further on."""
    for name, (v, low, high) in k.items():
        if v is None or not (low <= v <= high):
            raise ValueError(f"{name} is {v}, it must lie between {low} and {high}")


def _flow(pos, rad, parts=3):
    """More places on a smooth line through the given ones; the last piece runs thin."""
    n = len(pos)
    rad = rad.copy(); rad[-1] *= .35
    if n < 3:
        return pos, rad
    q = np.vstack([2 * pos[0] - pos[1], pos, 2 * pos[-1] - pos[-2]])
    t = np.arange(parts)[:, None] / parts
    out = [.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3) for a, b, c, d in zip(q, q[1:], q[2:], q[3:])]
    return np.vstack([*out, pos[-1:]]), np.interp(np.arange((n - 1) * parts + 1) / parts, np.arange(n), rad)


class _Heap:
    """Collects vertices, faces, UVs and a number per leaf; makes one mesh."""
    def __init__(self):
        self.v, self.f, self.uv, self.n, self.vary, self.more = [], [], [], 0, [], []

    def add(self, v, faces, uv, vary, **more):
        self.f += [f + self.n for f in faces]
        self.v.append(v); self.uv.append(uv); self.vary.append(vary)
        self.more.append((len(v), more)); self.n += len(v)

    def mesh(self, name):
        me = bpy.data.meshes.new(name)
        me.from_pydata(np.concatenate(self.v).tolist(), [], [t for f in self.f for t in f.tolist()])
        me.shade_smooth()
        ring = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", ring)
        me.uv_layers.new(name="UVMap").data.foreach_set("uv", np.concatenate(self.uv)[ring].astype(np.float32).ravel())
        me.attributes.new("vary", "FLOAT", "POINT").data.foreach_set("value", np.concatenate(self.vary).astype(np.float32))
        for k in sorted({k for _, m in self.more for k in m}):
            wide = next(m[k].ndim for _, m in self.more if k in m); one = np.concatenate([m.get(k, np.zeros((n, 3) if wide == 2 else n)) for n, m in self.more])
            me.attributes.new(k, "FLOAT_VECTOR" if wide == 2 else "FLOAT", "POINT").data.foreach_set("vector" if wide == 2 else "value", one.astype(np.float32).ravel())
        return me


def _axis(base, along, up, length, sag, t):
    """Places, directions, sides and normals at t on N axes that bend down by sag (radians)."""
    down = -np.array([0, 0, 1.]) + along * along[:, 2:3]
    k = np.linalg.norm(down, axis=1, keepdims=True)
    down, a = down / np.maximum(k, 1e-9), np.maximum(np.abs(sag) * np.minimum(1, k[:, 0] * 3), 1e-5)[:, None] * np.where(sag < 0, -1, 1)[:, None]
    s, c = np.sin(a * t), np.cos(a * t)
    pos = base[:, None] + (length[:, None] * s / a)[..., None] * along[:, None] + (length[:, None] * (1 - c) / a)[..., None] * down[:, None]
    way = c[..., None] * along[:, None] + s[..., None] * down[:, None]
    side = np.broadcast_to(_unit(np.cross(along, up))[:, None], way.shape)
    return pos, way, side, _unit(np.cross(side, way))


def _blades(heap, rng, base, along, up, length, width, shape, fold, sag, steps, vary):
    """N leaves: two halves that fold along the vein, bending under their weight."""
    t = np.linspace(0, 1, steps + 1)
    n, w = len(base), np.maximum(_half(shape, t), .03)[None, :-1] * width[:, None] / 2
    pos, _, side, up_ = _axis(base, along, up, length, sag, t)
    lean = np.radians(fold) * (1 + vary * rng.normal(0, 1, (n, 1))) if fold else np.zeros((n, 1))
    out, lift = (w * np.cos(lean))[..., None] * side[:, :-1], (w * np.sin(lean))[..., None] * up_[:, :-1]
    grid = np.stack([pos[:, :-1] - out + lift, pos[:, :-1], pos[:, :-1] + out + lift], 2).reshape(n, -1, 3)
    v = np.concatenate([grid, pos[:, -1:]], 1)
    one = np.arange(steps - 1)[:, None] * 3
    quad = np.concatenate([one + [0, 1, 4, 3], one + [1, 2, 5, 4]]) if steps > 1 else np.empty((0, 4), int)
    k, tip = 3 * (steps - 1), 3 * steps
    tri = np.array([[k, k + 1, tip], [k + 1, k + 2, tip]])
    move = np.arange(n)[:, None, None] * (3 * steps + 1)
    uv = np.concatenate([np.stack([np.tile([0, .5, 1], steps), np.repeat(t[:-1], 3)], 1), [[.5, 1]]])
    heap.add(v.reshape(-1, 3), [(quad + move).reshape(-1, 4), (tri + move).reshape(-1, 3)], np.tile(uv, (n, 1)), np.repeat(rng.random(n), 3 * steps + 1))


def _tube(heap, pos, radius, sides, shade=0.0, form=None, mark=None):
    """A closed tube along places, thickness per place. form(angle, length so far) makes it wider or narrower around; mark(angle, length) gives what is on the bark there.
    The attribute bark holds each place as [across, across, along] in metres, without a seam: for a texture that runs along the limb."""
    way = _unit(np.gradient(pos, axis=0))
    a = np.cross(way[0], [1, 0, 0] if abs(way[0][0]) < .8 else [0, 1, 0])
    rings, turn, run = [], np.arange(sides) * 2 * math.pi / sides, 0.0
    uv, bark, marks, off = [], [], [], 7.3 * (heap.n % 97)
    for k, (p, w, r) in enumerate(zip(pos, way, radius)):
        a = _unit(a - w * (a @ w))
        run += np.linalg.norm(p - pos[k - 1]) if k else 0
        own = r * (form(turn, run) if form else np.ones(sides))[:, None]
        rings.append(p + own * (np.cos(turn)[:, None] * a + np.sin(turn)[:, None] * np.cross(w, a)))
        uv.append(np.stack([turn * radius[0], np.full(sides, run)], 1)); bark.append(np.stack([own[:, 0] * np.cos(turn), own[:, 0] * np.sin(turn), np.full(sides, run + off)], 1)); marks.append(mark(turn, run) if mark else np.zeros((sides, 3)))
    n, i = len(pos), np.arange(sides)
    j = (i + 1) % sides
    body = (np.arange(n - 1)[:, None, None] * sides + np.stack([i, j, j + sides, i + sides], 1)[None]).reshape(-1, 4)
    heap.add(np.concatenate(rings), [body, i[None, ::-1], (i + (n - 1) * sides)[None]], np.concatenate(uv), np.full(n * sides, shade), bark=np.concatenate(bark), scar=np.concatenate(marks))


def _wide(rng, value, vary, n):
    return value * np.clip(1 + vary * rng.normal(0, 1, n), .4, 1.6)


OVAL = [[0, .1], [.15, .6], [.4, 1], [.7, .7], [1, 0]]


def leaf(length, width, shape=OVAL, fold=0, sag=0, steps=8, vary=0.1, seed=0):
    """One leaf, foot in the origin, along +y. fold: how far the halves rise. sag: how far it bends from foot to tip."""
    _need(length=(length, 1e-6, 1e3), width=(width, 1e-6, 1e3), steps=(steps, 1, 500))
    rng, h = np.random.default_rng(seed), _Heap()
    _blades(h, rng, np.zeros((1, 3)), np.array([[0, 1., 0]]), np.array([[0, 0, 1.]]), np.array([length]), np.array([width]), shape, fold, np.radians(_wide(rng, sag, vary, 1)), steps, vary)
    return h.mesh("leaf")


def rosette(count, length, leaflets, leaflet_length, leaflet_width, upright, hanging, sag, angle, stalk=0.2, thickness=0.02, profile=OVAL, shape=OVAL,
            leaflet_sag=20, lift=0, group=1, spines=0, spine_length=0.1, fold=0, lobes=0, missing=0, collar=0.05,
            skirt=0, skirt_height=0.5, fruit=0, fruit_length=1.0, strands=60, dates=12, date=(0.035, 0.022), fan=0, joined=0.5, drop=0, steps=4, vary=0.12, seed=0):
    """Feathered leaves from one point: a palm crown, a fern, a cycad. count 1 with upright = hanging: a single frond.
    length      of the longest leaves, along the vein
    leaflets    0: the leaf is undivided, leaflet_width wide, and shape is its outline (agave, hosta, grass). Else the number per side; leaflet_length of the longest; profile: how their length runs from the first to the tip
    upright     degrees above level at which the youngest starts; hanging: the oldest, below level is negative; sag: bend from foot to tip
    angle       between leaflet and vein: [at the foot, at the tip]; lift: how far leaflets rise from the plane of the leaf (a V), below 0: hang.
                A list, such as [50, 10, -25]: they stand in several planes, one after the other; group: how many sit close together
    stalk       bare part of the length, 0 to 1; thickness: diameter of the vein at its foot; collar: radius on which the leaves start
    spines      per side, on the upper two thirds of the stalk, spine_length long (date palm)
    lobes       more than 0: every leaflet is itself feathered, with this many per side (fern)
    fan         degrees over which the leaflets spread from the end of the stalk, 200 to 340: a fan palm. stalk is then the share of the
                stalk in the length, leaflet_length the radius of the fan, leaflet_width is not used, angle neither; joined: how far out the
                segments are one blade, 0 to 1
    skirt       dead leaves that hang along the stem over skirt_height, where nobody cuts them; a pruned palm has none, and fewer live ones
    fruit       bunches between the leaves: stalk fruit_length long with so many strands, dates per strand, date: [length, width] of one
    missing     part of the leaflets that is torn off, 0 to 1. Returns meshes stalk and leaves, and dead, bunch and fruit when
                asked, so that each gets its own material. drop: height over which the feet are spread."""
    _need(count=(count, 1, 5000), length=(length, 1e-6, 1e3), stalk=(stalk, .01 if fan or not leaflets else 0, .95), missing=(missing, 0, .95), dates=(dates, 1, 500), thickness=(thickness, 1e-6, 10))
    if fan and lobes:
        raise ValueError("fan and lobes do not go together")
    rng, wood, green, many = np.random.default_rng(seed), _Heap(), _Heap(), leaflets
    n = int(count)
    age = (np.arange(n) + .5) / n if n > 1 else np.zeros(1)
    turn = np.arange(n) * GOLD + rng.normal(0, .25 * vary * 4, n) if n > 1 else np.full(1, math.pi / 2)
    rise = np.radians(upright + (hanging - upright) * age + rng.normal(0, 60 * vary, n) * (n > 1))
    flat = np.stack([np.cos(turn), np.sin(turn), np.zeros(n)], 1)
    along = flat * np.cos(rise)[:, None] + np.sin(rise)[:, None] * [0, 0, 1.]
    up = _unit(np.cross(np.cross(along, [0, 0, 1.]) + 1e-9, along)) if n > 1 or abs(math.cos(rise[0])) > 1e-3 else np.array([[-1., 0, 0]])
    long_ = _wide(rng, length, vary * .6, n) * (1 if n == 1 else 1 - .35 * np.maximum(0, .25 - age) / .25)      # why: the youngest are not full grown
    long_ = long_ / long_.max() * length
    base = flat * collar + np.array([0, 0, collar]) * (1 - 2 * age)[:, None] * (n > 1) - np.array([0, 0, 1.]) * (age * drop)[:, None]
    bend, t = np.radians(_wide(rng, sag, vary, n)), np.linspace(0, 1, 14)
    side_way = rng.normal(0, .5 * vary, n)      # a leaf also bends sideways and turns about its vein
    up = _unit(up + np.cross(along, up) * rng.normal(0, 1.5 * vary, (n, 1)))
    pos, way, side, over = _axis(base, along, up, long_, bend, t)
    pos = pos + side * (side_way * long_)[:, None, None] * (t ** 2)[None, :, None]
    if fan:
        t = t * stalk      # the vein ends where the fan begins
        pos, way, side, over = _axis(base, along, up, long_, bend, t)
    for i in range(n):
        _tube(wood, pos[i], thickness / 2 * (1 - (.6 * t / stalk if fan else .9 * t)), 6)
    if not leaflets:      # undivided leaves: agave, hosta, tulip, grass
        t = t * stalk
        for i in range(n):
            _tube(wood, _axis(base[i:i + 1], along[i:i + 1], up[i:i + 1], long_[i:i + 1], bend[i:i + 1], t)[0][0], thickness / 2 * (1 - .4 * t / stalk), 6)
        foot, way, _, over = _axis(base, along, up, long_, bend * stalk, np.array([stalk]))
        _blades(green, rng, foot[:, 0], way[:, 0], over[:, 0], long_ * (1 - stalk), leaflet_width * _wide(rng, 1, vary * .5, n), shape, fold, bend * (1 - stalk), max(10, steps), vary)
        return {"meshes": {"stalk": wood.mesh("stalk"), "leaves": green.mesh("leaves")}}
    at = np.linspace(stalk, .985, int(leaflets))
    ways = _unit(np.gradient(pos, axis=1))
    grab = lambda a, i: np.stack([np.interp(at_[i], t, a[i, :, k]) for k in range(3)], 1)
    span = _half(profile, (np.arange(len(at)) + .5) / max(1, len(at)))
    lifts = np.array(lift if isinstance(lift, (list, tuple)) else [lift], float)
    if group > 1 and not fan:      # pairs and threes: they move towards the middle of their group
        g = np.arange(len(at)) // int(group)
        at = at + .6 * (np.array([at[g == k].mean() for k in g]) - at)
    if fan:
        m = 2 * int(leaflets)
        turn_ = np.radians(np.linspace(-fan / 2, fan / 2, m))
        got = []
        for i in range(n):
            w, o, s_ = (k[i, -1] for k in (way, over, side))
            q = turn_ + rng.normal(0, math.radians(fan) / m * .3, m)
            d = np.cos(q)[:, None] * w + np.sin(q)[:, None] * s_
            d = _unit(d + o * (.22 * np.abs(np.sin(q)) + rng.normal(0, .5 * vary, m))[:, None])      # the blade is a shallow bowl
            size = _wide(rng, 1, vary * .5, m) * (.72 + .28 * np.cos(q * 180 / fan) ** 2) * long_[i] / length
            keep = rng.random(m) >= missing
            got.append([k[keep] for k in (np.repeat(pos[i, -1:], m, 0), d, np.repeat(o[None], m, 0), size)])
        p, d, o, size = (np.concatenate(k) for k in zip(*got))
        _blades(green, rng, p, d, _unit(np.cross(np.cross(d, o), d)), leaflet_length * size, 2.2 * joined * leaflet_length * size * math.tan(math.radians(fan) / m / 2), [[0, .02], [joined, 1], [joined + (1 - joined) * .4, .55], [1, 0]], fold, np.radians(_wide(rng, leaflet_sag, vary * 3, len(p))), max(steps, 7), vary)
        at, leaflets = at[:0], 0
    first, last = angle if isinstance(angle, (list, tuple)) else (angle, angle)
    got = []
    for s in () if fan else (-1, 1):
        at_ = np.clip(at + rng.normal(0, .25 * vary * 4 / len(at) * .5, (n, len(at))), stalk, .99)      # no leaflet stands exactly opposite another
        for i in range(n):
            keep = rng.random(len(at)) >= missing
            f = np.radians(first + (last - first) * (at_[i] - stalk) / (1 - stalk) + rng.normal(0, 40 * vary, len(at)))[:, None]
            u = np.radians(lifts[(np.arange(len(at)) + (s > 0)) % len(lifts)] + rng.normal(0, 50 * vary, len(at)))[:, None]
            w, o, p = _unit(grab(ways, i)), _unit(grab(over, i)), grab(pos, i)
            q = _unit(np.cross(w, o)) * s
            d = _unit(np.cos(f) * w + np.sin(f) * (np.cos(u) * q + np.sin(u) * o))
            size = _wide(rng, 1, vary * .6, len(at)) * span * long_[i] / length
            got.append([k[keep] for k in (p, d, o, np.maximum(size, .08))])
    if spines:
        for i in range(n):
            for s in (-1, 1):
                for q in np.linspace(stalk / 3, stalk, int(spines)) + rng.normal(0, stalk / spines / 4, int(spines)):
                    a, w, o = (np.array([np.interp(q, t, k[i, :, j]) for j in range(3)]) for k in (pos, ways, over))
                    go = _unit(.8 * w + s * np.cross(w, o) + rng.normal(0, .25, 3)) * spine_length * rng.uniform(.5, 1)
                    _tube(wood, np.stack([a, a + go * .5, a + go]), np.array([.03, .02, .002]) * spine_length, 4)
    if not fan:
        p, d, o, size = (np.concatenate(k) for k in zip(*got))
    m = len(p)
    droop = np.radians(_wide(rng, leaflet_sag, vary, m)) if leaflet_sag else np.zeros(m)
    if fan:
        pass
    elif not lobes:
        _blades(green, rng, p, d, o, leaflet_length * size, leaflet_width * _wide(rng, 1, vary * .5, m) * np.sqrt(size), shape, fold, droop, steps, vary)
    else:
        k = int(lobes)
        tt = (np.arange(k) + .5) / k
        pos, way, side, over = _axis(p, d, o, leaflet_length * size, droop, tt)
        wide = np.maximum(_half(shape, tt), .1)[None] * leaflet_width / 2 * np.sqrt(size)[:, None]
        for s in (-1, 1):
            dd = _unit(.45 * way + s * side + rng.normal(0, .8 * vary, way.shape))
            _blades(green, rng, pos.reshape(-1, 3), dd.reshape(-1, 3), over.reshape(-1, 3), (wide * _wide(rng, 1, vary, wide.shape)).ravel(), np.repeat(leaflet_length * size / k * 1.15, k), OVAL, 0, np.radians(np.full(m * k, 12.)), 2, vary)
        _blades(green, rng, p, d, o, leaflet_length * size, leaflet_length * size / k * .5, [[0, 1], [.8, .7], [1, 0]], 0, droop, steps, vary)      # the vein with its narrow border
    out = {"stalk": wood.mesh("stalk"), "leaves": green.mesh("leaves")}
    if skirt:
        old = rosette(skirt, length * .92, many, leaflet_length, leaflet_width * .7, -58, -84, 14, angle, stalk, thickness, profile, shape, 70, lift, group, spines, spine_length, 55, lobes,
                      min(.9, missing + (.1 if fan else .3)), collar * 1.05, fan=fan * .55, joined=joined, drop=skirt_height, steps=steps, vary=vary * 1.3, seed=seed + 1)["meshes"]
        for k, m in (("dead_stalk", old["stalk"]), ("dead", old["leaves"])):
            m.name = k
            out[k] = m
    if fruit:
        stem, food = _Heap(), _Heap()
        t = np.linspace(0, 1, 12)
        spots = []
        for i in range(int(fruit)):
            a, l = i * GOLD + rng.normal(0, .3), fruit_length * rng.uniform(.75, 1.1)
            f_ = np.array([math.cos(a), math.sin(a), 0])
            go = f_ * math.cos(.75) + np.array([0, 0, math.sin(.75)])
            way_ = lambda b, d, l_, s: _axis(np.atleast_2d(b), np.atleast_2d(d), np.array([[0, 0, 1.]]), np.atleast_1d(l_), np.atleast_1d(s), t)[0]
            q = way_(f_ * collar, _unit(go), l, math.radians(rng.uniform(95, 135)))[0]
            _tube(stem, q, thickness * .45 * (1 - .4 * t), 6)
            m = int(strands * rng.uniform(.7, 1.2))
            s0 = np.stack([np.interp(rng.uniform(.62, 1, m), t, q[:, k]) for k in range(3)], 1)
            d = _unit(rng.normal(0, 1, (m, 3)) * [1, 1, .4] + _unit(q[-1] - q[-3]) * .6)
            ls = fruit_length * rng.uniform(.25, .5, m)
            lines = _axis(s0, d, _unit(np.cross(d, [.3, .2, .1])), ls, np.radians(rng.uniform(60, 100, m)), t)[0]
            for q_ in lines:
                _tube(stem, q_[::3], np.full(4, .002), 3)
            for k in range(int(dates)):
                u = np.clip(.25 + .75 * (k + rng.random(m)) / dates, 0, 1) * (len(t) - 1)
                j = np.minimum(u.astype(int), len(t) - 2)
                spots.append((lines[np.arange(m), j] + (lines[np.arange(m), j + 1] - lines[np.arange(m), j]) * (u - j)[:, None], _unit(_unit(rng.normal(0, 1, (m, 3)) * [1, 1, .3]) * .8 - [0, 0, .7])))
        c, d = (np.concatenate(k) for k in zip(*spots))
        x = _unit(np.cross(d, rng.normal(0, 1, d.shape)))
        y, turn_ = np.cross(d, x), np.arange(6) * math.pi / 3
        size_ = _wide(rng, 1, .1, len(c))[:, None, None]
        rings = [d[:, None] * date[0] * h + (np.cos(turn_)[None, :, None] * x[:, None] + np.sin(turn_)[None, :, None] * y[:, None]) * date[1] / 2 * w for h, w in ((.22, .9), (.72, .9))]
        v = c[:, None] + size_ * np.concatenate([d[:, None] * 0, *rings, d[:, None] * date[0]], 1)
        i, j = np.arange(6), (np.arange(6) + 1) % 6
        move = np.arange(len(c))[:, None, None] * 14
        food.add(v.reshape(-1, 3), [(np.stack([0 * i, 1 + j, 1 + i], 1) + move).reshape(-1, 3), (np.stack([1 + i, 1 + j, 7 + j, 7 + i], 1) + move).reshape(-1, 4), (np.stack([7 + i, 7 + j, 0 * i + 13], 1) + move).reshape(-1, 3)],
                 np.tile(np.concatenate([[[.5, 0]], np.stack([i / 6, 0 * i + .25], 1), np.stack([i / 6, 0 * i + .75], 1), [[.5, 1]]]), (len(c), 1)), np.repeat(rng.random(len(c)), 14))
        out["bunch"], out["fruit"] = stem.mesh("bunch"), food.mesh("fruit")
    return {"meshes": out}


def trunk(height, widths, bend=0, ring=0, ring_depth=0, boots=0, columns=13, boot_width=0.15, boot_length=0.2, boot_out=0.05, fresh=0, ribs=0, rib_depth=0, sides=0, vary=0.1, seed=0):
    """A single stem. widths: [[t, diameter], ...] from foot (0) to top (1). bend: how far the top stands from above the foot.
    ribs: so many run along it, rib_depth deep, part of the thickness (cactus). Canes such as bamboo: one trunk each, with ring; their
    side shoots are nodes of their own at those heights.
    ring: distance between leaf scars, ring_depth: how far they stand out (palm). The top ends in +x of the foot when it bends.
    boots: distance up between the old leaf bases in one column (date palm), in so many columns that wind around the stem; each
    boot_width wide, boot_length long and standing out by boot_out at its cut end. fresh: part of the height below the crown
    where they are young: twice as long and further out."""
    _need(height=(height, 1e-6, 1e3), rib_depth=(rib_depth, 0, .9))
    rng, h = np.random.default_rng(seed), _Heap()
    if ring:
        n = max(2, round(height / ring))
        at = np.cumsum(_wide(rng, 1, vary, n)); at = np.concatenate([[0], at / at[-1]])
        t = np.concatenate([[a, a + (b - a) * .75, a + (b - a) * .8] for a, b in zip(at, at[1:])] + [[1]])
        rise = np.concatenate([[1, .35, 0]] * n + [[0]])      # a scar is widest at its lower edge
    else:
        t = np.linspace(0, 1, max(24 if ribs else 12, int(height / .15)))
        rise = np.zeros(len(t))
    wt, w = np.array(sorted(widths), float).T
    slow = np.array([[noise.noise(Vector((k * height * .6, j * 7.3, seed % 9973 * .37))) for j in range(3)] for k in t])
    slow = slow - slow[0]
    pos = np.stack([bend * t ** 1.6 + slow[:, 0] * vary * w.max(), slow[:, 1] * vary * w.max(), t * height], 1)
    pos[:, 0] += (bend - pos[-1, 0]) * t
    pos[:, 1] -= pos[-1, 1] * t
    thick = np.interp(t, wt, w) / 2 * (1 + .25 * vary * slow[:, 2])
    top_ = np.sqrt(np.clip((1 - t) * height / (w[-1] / 2 * 1.2), .02, 1)) if ribs else 1      # a cactus ends round
    sides = int(sides) or max(16, 4 * math.ceil(math.pi / 4 / math.acos(1 - min(.002 / thick.max(), .5))))      # why: 2 mm, less than bark
    _tube(h, pos, (thick + rise * ring_depth) * top_, int(ribs) * 8 if ribs else sides, form=(lambda a, run: 1 - rib_depth * (1 - np.abs(np.cos(a * int(ribs) / 2)))) if ribs else None)
    for k in range(int(height / boots * columns) if boots else 0):
        q, a = (k + rng.normal(0, .2)) * boots / columns / height, k * GOLD + rng.normal(0, .08 * vary * 4)
        c, r = np.array([np.interp(q, t, pos[:, j]) for j in range(3)]), np.interp(q, t, thick)
        out, side = np.array([math.cos(a), math.sin(a), 0]), np.array([-math.sin(a), math.cos(a), 0])
        l, b, o = boot_length * rng.uniform(1 - 2 * vary, 1 + vary), boot_width / 2 * rng.uniform(1 - vary, 1 + vary), boot_out * rng.uniform(1 - 3 * vary, 1 + 3 * vary)
        if fresh and q > 1 - fresh:
            young = min(1, (q - 1 + fresh) / fresh * 2)
            l, o = l * (1 + young), o * (1 + 1.6 * young)
        ring_ = lambda z, w_, i, e: [c + side * w_ * s + out * (r + d) + np.array([0, 0, z]) for s, d in ((-1, i), (-.5, e * .8 + i * .2), (.5, e * .8 + i * .2), (1, i))] + [c + out * (r - .02) + side * w_ * s + np.array([0, 0, z]) for s in (.8, -.8)]
        v = np.array([p_ for z, w_, i, e in ((0, b, -.01, .005), (l * .55, b * .75, -.004, o * .7), (l, b * .5, o * .3, o)) for p_ in ring_(z, w_, i, e)])
        j = np.arange(6)
        body = np.concatenate([np.stack([j, (j + 1) % 6, (j + 1) % 6 + 6, j + 6], 1) + 6 * m for m in (0, 1)])
        h.add(v, [body, j[None, ::-1], j[None] + 12], np.stack([np.tile(j / 6, 3), np.repeat([0, .5, 1], 6)], 1) * boot_length, np.full(18, rng.random()))
    return h.mesh("trunk")


def tree(height, crown_width, crown_base, trunk_width, twig, profile, leader=0.3, upward=0.2, wander=0.25, points=1200, flare=0.4,
         light=(0, 0), wind=(0, 0), slope=(0, 0), lean=(0, 0), fork=0, stems=1, fork_angle=25, foot_width=0,
         broken=0, dead=0, topped=0, fate=0,
         flutes=0, twist=0, roots=0, root_length=0, needles=0, droop=0, shoots=3,
         scars=0, stubs=0, whorl=0, sawn=0, moss=(0, 0),
         leaves=0, leaf_length=0.1, leaf_width=0.05, shape=OVAL, fold=15, seed=0):
    """A branching tree that fills the crown seen on the photo: branches grow towards free room in it.
    crown_width   mean of two directions, before light and wind moved it. crown_base  height at which the crown starts; profile: half width of the crown from there to the top (trace its silhouette)
    trunk_width   diameter at 1.3 m; twig: diameter of the thinnest branch that is made
    leader        how far the trunk goes on through the crown: 0 an old oak, 1 a spruce
    upward        how strongly branches turn up, below 0: they hang; droop, 0 to 1: limbs rise and the thin ends
                  hang (birch, willow, old spruce); wander: how crooked
    What the place did to it, each [direction in degrees from +x, strength]:
    light         side the light comes from, 0 to 1: a gap, the edge of a wood, a wall behind it. The crown reaches there, the stem bends along
    wind          where the wind blows TO, 0 to 1: the crown streams that way and is short and thin on the other side
    slope         downhill direction and degrees of the ground: the stem starts square to the ground and rights itself, its foot goes deeper
    lean          direction and degrees at the foot, not caused by a slope; it rights itself too
    fork          height at which it splits in so many stems, fork_angle apart. fork 0 with stems: every stem has a foot of its own, within foot_width
                  (shrub, birch clump, hazel); trunk_width is then that of one stem
    And what happened to it: broken: so many limbs torn off, a stump is left; dead: so many limbs without leaves; topped: part of the
    crown that a storm took from the top, 0 to 1
    scars         places on the stem where a limb once was: the lowest are the oldest, closed to a lens with a seam and a wrinkle above it, higher ones
                  still open. stubs: so many dead ones without bark still stand out. whorl: metres between two storeys of limbs (spruce, fir, pine), 0 anywhere
    sawn          0 to 1, the share that people took off: flat and round; torn ones are ragged
    moss          [side it stays damp, 0 to 1]: degrees from +x to where moss grows: away from the sun or towards the rain, see references/vegetation.md. Only where moss
                  grows on trees at all. Foot, roots and the top of leaning limbs come first, on every side. Shown by the material of bark.py
    fate          0 to 1, for a wood: gives every tree a past of its own by chance (lean, light, forks, lost and dead limbs, a lost top,
                  size). Leave it 0 for a tree that is on a photo: there, look what happened to it
    An old stem: flutes: depth of the grooves between its strands, part of the thickness, 0 for a smooth stem; twist: degrees per metre that
    they wind; roots: so many above the ground, root_length long. Stem, limbs and roots grow into one with the modifier
    {type: REMESH, mode: VOXEL, voxel_size: ...} on a node that takes only the wood (leaves: 0)
    needles       angle between needle and shoot, 40 to 70: leaves then stand around the ends of the shoots in tufts (pine). 0: leaves
    shoots        fine twigs per twig end, also in winter
    points        room for this many twigs: more is denser. leaves: how many; not a guess but
                  leaf area index x ground under the crown / area of one leaf (index per species is published, often 3 to 6; one leaf is
                  about 0.65 x length x width). Fewer and larger ones for far away, with the same product; for a winter tree 0. Returns meshes wood and leaves."""
    _need(height=(height, .01, 200), crown_width=(crown_width, .01, 200), crown_base=(crown_base, 0, height * .97), trunk_width=(trunk_width, 1e-4, 50), twig=(twig, 1e-5, trunk_width), points=(points, 20, 50000), topped=(topped, 0, .9))
    stems = 2 if fork and stems < 2 else stems
    rng = np.random.default_rng(seed)
    if fate:
        far = lambda s: (float(rng.uniform(0, 360)), float(abs(rng.normal(0, s * fate))))
        light = light if light[1] else far(.6)
        lean = lean if lean[1] else far(9)
        broken, dead = broken or rng.poisson(2.5 * fate), dead or rng.poisson(3 * fate)
        scars, stubs = scars or rng.poisson(6 * fate), stubs or rng.poisson(1.5 * fate)
        topped = topped or (rng.uniform(.15, .4) if rng.random() < .15 * fate else 0)
        if not fork and rng.random() < .3 * fate:
            fork, stems, fork_angle = crown_base * rng.uniform(.2, 1.6), 3 if rng.random() < .2 else 2, rng.uniform(15, 45)
        small = 1 - .35 * fate * rng.random() ** 1.5
        height, crown_base, trunk_width = height * small, crown_base * small * (1 + .5 * fate * rng.uniform(-1, 1)), trunk_width * small ** 1.5
        crown_width *= small * (1 + .3 * fate * rng.uniform(-1, 1))
    deep, reach, room = height - crown_base, crown_width / 2, []
    to = lambda d: np.array([math.cos(math.radians(d[0])), math.sin(math.radians(d[0]))])
    sun, gale = to(light), to(wind)
    first_lean = [(to(slope), .5 * slope[1]), (to(lean), lean[1])]      # why: half; stems start between square to the ground and upright

    def axis(z):
        """How far the middle of the tree has moved at height z."""
        z = np.maximum(np.asarray(z, float), 0)[..., None]
        right = .3 * height      # why: over the lowest third a stem turns back upright
        out = sum(d * math.tan(math.radians(a)) * right * (1 - np.exp(-z / right)) for d, a in first_lean)
        return out + sun * light[1] * .16 * height * (z / height) ** 1.7 + gale * wind[1] * .28 * height * (z / height) ** 1.8

    lump = lambda q: np.array([noise.noise(Vector(k / crown_width * 5 + seed % 997 * 3.7)) for k in q])      # why: 5, some five masses of leaves across a crown
    for tries in range(400):
        if sum(map(len, room)) >= points:
            break
        q = rng.uniform([-reach, -reach, crown_base], [reach, reach, height], (points * 3, 3))
        r = np.hypot(q[:, 0], q[:, 1]) / np.maximum(reach * _half(profile, (q[:, 2] - crown_base) / deep), 1e-6)
        q = q[(r < 1) & (rng.random(len(q)) < .25 + .75 * r)]      # most leaves hang on the outside
        q = q[lump(q) > -.12] if len(q) else q
        for d, s, far, near in ((sun, light[1], .35, .35), (gale, wind[1], .6, .8)):      # why: a flag tree keeps little on the side of the wind
            u = q[:, :2] @ d
            q[:, :2] += (u * np.where(u > 0, far * s, -near * s))[:, None] * d
            q = q[rng.random(len(q)) > np.where(u < 0, .5 * s, 0)]
        q[:, :2] += axis(q[:, 2])
        room.append(q)
    room = np.concatenate(room)[:int(points)]
    if len(room) < 20:
        raise ValueError("there is hardly any room in this crown: look at profile, crown_width, wind and light")
    step = .45 * (deep * math.pi * reach ** 2 * .5 / points) ** (1 / 3)
    top = full = max(crown_base, crown_base + leader * deep * .95)
    if fork and stems > 1:
        top = max(min(fork, full), 3 * step * .5)
    n = max(3, int(top / step))
    line = np.stack([np.zeros(n + 1), np.zeros(n + 1), np.linspace(0, top, n + 1)], 1)
    line[:, :2] += np.cumsum(rng.normal(0, .12 * wander * step, (n + 1, 2)), 0) - 0
    line[:, :2] -= line[0, :2]
    line[:, :2] += axis(line[:, 2])
    line[0, 2] -= math.tan(math.radians(slope[1])) * trunk_width * (1 + flare)
    nodes, parent, own_feet = list(line), [-1, *range(n)], stems > 1 and not fork
    if own_feet:
        nodes, parent = [np.zeros(3)], [-1]      # a point that ties them together and is not made
        wide_ = foot_width or trunk_width * 1.5 * math.sqrt(stems)
        for k in range(int(stems)):
            a, last = 2 * math.pi * (k + rng.uniform(-.3, .3)) / stems, 0
            out_ = np.array([math.cos(a), math.sin(a)])
            foot, rise = out_ * wide_ / 2 * math.sqrt(rng.uniform(.1, 1)), max(top, crown_base + step) * rng.uniform(.75, 1.05)
            tilt, m = math.tan(math.radians(fork_angle / 2 * rng.uniform(.3, 1.5))), max(4, int(rise / step))
            for i in range(m + 1):
                z = rise * i / m
                nodes.append(np.array([*(foot + axis(z) + out_ * tilt * z * (1 - .3 * i / m) + (rng.normal(0, .1 * wander * step, 2) if i else 0)), z if i else -math.tan(math.radians(slope[1])) * (trunk_width + foot @ to(slope))]))
                parent.append(last)
                last = len(nodes) - 1
        line, n = np.array(nodes), len(nodes) - 1
    elif fork and stems > 1:
        spin = rng.uniform(0, 2 * math.pi)
        for k in range(int(stems)):
            a, last = spin + 2 * math.pi * k / stems + rng.normal(0, .25), n
            rise = max(full, crown_base) * rng.uniform(.85, 1.1)
            m = max(2, int((rise - top) / step))
            tilt = math.tan(math.radians(fork_angle / 2 * rng.uniform(.6, 1.4)))
            for i in range(1, m + 1):
                z = top + (rise - top) * i / m
                go = tilt * (z - top) * (1 - .35 * i / m)
                nodes.append(np.array([*(line[n, :2] - axis(top) + axis(z) + go * np.array([math.cos(a), math.sin(a)]) + rng.normal(0, .1 * wander * step, 2)), z]))
                parent.append(last)
                last = len(nodes) - 1
        line, n = np.array(nodes), len(nodes) - 1
    kids_ = set(parent)
    free = np.array([i for i in range(int(own_feet), n + 1) if line[i, 2] >= crown_base * .97 or i not in kids_])
    dist = np.linalg.norm(room[:, None] - line[free][None], axis=2)
    who, dist = free[dist.argmin(1)], dist.min(1)
    alive, dirs, gen = np.ones(len(room), bool), {}, [0] * (n + 1)
    for _ in range(600):
        if not alive.any():
            break
        new = []
        idx = np.flatnonzero(alive)
        pull = _unit(room[idx] - np.array(nodes)[who[idx]])
        order = np.argsort(who[idx], kind="stable")
        heads, start = np.unique(who[idx][order], return_index=True)
        for h, part in zip(heads, np.split(pull[order], start[1:])):
            d = part.mean(0)
            old = min(1, max(0, gen[h] - 2) / 5)      # the further from the stem, the thinner and softer
            d = _unit(d * (1 - .5 * droop * old) + [*(sun * light[1] * .25 + gale * wind[1] * .45), upward * .5 * (1 - droop * old) - .9 * droop * old] + rng.normal(0, wander * .6, 3))
            if any(d @ e > .97 for e in dirs.get(h, ())) or len(dirs.get(h, ())) > 3:      # already went there
                alive[idx[order][who[idx][order] == h][0]] = False
                continue
            dirs.setdefault(h, []).append(d)
            new.append((h, nodes[h] + d * step))
        if not new:
            continue
        first = len(nodes)
        nodes += [q for _, q in new]; parent += [int(h) for h, _ in new]; gen += [gen[h] + 1 for h, _ in new]
        far = np.linalg.norm(room[:, None] - np.array(nodes[first:])[None], axis=2)
        k = far.argmin(1); m = far[np.arange(len(room)), k]
        who, dist = np.where(m < dist, first + k, who), np.minimum(m, dist)
        alive &= dist > 1.6 * step
    p, parent = np.array(nodes), np.array(parent)
    kids = [[] for _ in p]
    for i, q in enumerate(parent):
        if q >= 0:
            kids[q].append(i)
    ends = np.array([0.0 if k else 1.0 for k in kids])
    many = ends.copy()
    for i in range(len(p) - 1, 0, -1):
        many[parent[i]] += many[i]
    here, bare = np.ones(len(p), bool), np.zeros(len(p), bool)

    def under(i):
        out, todo = [], [i]
        while todo:
            out.append(todo.pop()); todo += kids[out[-1]]
        return out

    def snap(i, left):
        """Gone beyond i; a stump of so many pieces stays."""
        for _ in range(left):
            if kids[i]:
                i = max(kids[i], key=lambda k: many[k])
        for k in under(i)[1:]:
            here[k] = False
        kids[i] = []
        bare[i] = True
        return i
    edge = step * 1.2 * bool(shoots)
    grow = np.clip((p[:, 2:] - crown_base * .5) / max(crown_base * .5, 1e-6), 0, 1)
    p[:, 2] *= 1 + grow[:, 0] * ((height - edge) / p[:, 2].max() - 1)
    mid = axis(p[:, 2])
    own = p[:, :2] - mid
    wide = (np.ptp(own[:, 0]) + np.ptp(own[:, 1])) / 2
    p[:, :2] = mid + own * (1 + grow * ((crown_width - 2 * edge) / wide - 1))
    if topped:
        level = height - topped * deep
        for i in [i for i in range(1, len(p)) if p[i, 2] > level and p[parent[i], 2] <= level and many[i] > .04 * many[0]]:
            if here[i]:
                snap(i, 0)
    limbs = [i for i in range(n + 1, len(p)) if here[i] and .015 * many[0] < many[i] < .14 * many[0] and many[parent[i]] > 1.6 * many[i]]
    for k, i in enumerate(rng.permutation(limbs)[:int(broken) + int(dead)] if limbs else ()):
        if not here[i]:
            continue
        if k < broken:
            j = snap(i, int(rng.integers(0, 3)))
            for q in under(i):
                bare[q] = True
        else:
            for q in under(i):
                bare[q] = True
                if not kids[q] and rng.random() < .6:      # its thin ends are gone
                    here[q] = False
            for q in under(i):
                kids[q] = [c for c in kids[q] if here[c]]
    for i in range(len(p)):
        kids[i] = [c for c in kids[i] if here[c]]
    for _ in range(2):      # branches flow
        mid = p.copy()
        for i in range(1, len(p)):
            if kids[i] and not (own_feet and parent[i] == 0):
                mid[i] = .5 * p[i] + .25 * p[parent[i]] + .25 * p[kids[i]].mean(0)
        p = mid
    most = max(many[k] for k in kids[0]) if own_feet and kids[0] else many[0]
    e = np.clip(math.log(max(most, 2)) / math.log(max(trunk_width / twig, 1.5)), 1.7, 3.2)      # why: thickness follows the number of twigs a branch carries, exponent 2 to 3 in most trees
    r = twig / 2 + (trunk_width - twig) / 2 * (np.minimum(many - 1, most - 1) / max(most - 1, 1)) ** (1 / e)
    ground = lambda q: -math.tan(math.radians(slope[1])) * (np.atleast_2d(q)[:, :2] @ to(slope))
    p[n + 1:, 2] = np.maximum(p[n + 1:, 2], ground(p[n + 1:]) + r[n + 1:] * 1.5)
    r[0:n + 1] *= 1 + flare * np.exp(-np.maximum(p[0:n + 1, 2], 0) / (trunk_width * .8))
    wood, green = _Heap(), _Heap()
    odd = rng.uniform(0, 99)

    def strands(off):
        def form(turn, run):
            q = turn + math.radians(twist) * run
            k = np.array([noise.noise(Vector((1.7 * math.cos(b) + off, 1.7 * math.sin(b), run * .35 + odd))) + .4 * noise.noise(Vector((4 * math.cos(b), 4 * math.sin(b) + off, run * .8))) for b in q])
            return 1 + flutes * (1.3 * k - 1.1 * np.exp(-(k / .09) ** 2) + .25)      # a groove where two strands meet
        return form

    def thick(pos, rad, off):
        """A stem or root with grooves needs more places and more sides."""
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pos, axis=0), axis=1))])
        t = np.linspace(0, s[-1], max(4, int(s[-1] / (rad.max() * .35))))
        _tube(wood, np.stack([np.interp(t, s, pos[:, k]) for k in range(3)], 1), np.interp(t, s, rad), max(40, 4 * math.ceil(math.pi / 4 / math.acos(1 - min(.004 / rad.max(), .5)))), form=strands(off))
    if roots:
        first = rng.uniform(0, 2 * math.pi)
        for k in range(int(roots)):
            a, long_, r0 = first + 2 * math.pi * (k + rng.uniform(-.3, .3)) / roots, root_length * rng.uniform(.5, 1), trunk_width * rng.uniform(.13, .24)
            for part in range(2):      # most divide once
                t = np.linspace(0, 1, 12)
                a_ = a + (np.cumsum(rng.normal(0, .09, 12)) + part * rng.choice([-1, 1]) * .55 * np.maximum(0, t - .35))
                d = np.stack([np.cos(a_), np.sin(a_)], 1)
                out_ = trunk_width * .22 + long_ * (.65 if part else 1) * t
                rad = r0 * (1 - .85 * t) * (.75 if part else 1)
                z = trunk_width * .75 * np.exp(-out_ / (trunk_width * .42)) + rad * (.35 - 1.3 * t ** 2)
                z = z + ground(d * out_[:, None]) + noise.noise(Vector((k, part, odd))) * r0 * np.sin(t * 9) * .5
                thick(np.column_stack([d * out_[:, None], z]), np.maximum(rad, .01), k * 3.1 + part)
    soft = lambda turn, run: 1 + np.array([.07 * noise.noise(Vector((math.cos(b) * 1.3, math.sin(b) * 1.3, run * .7 + odd))) for b in turn])      # why: no stem is a perfect circle
    if not (0 <= scars <= 200 and 0 <= stubs <= 60 and 0 <= sawn <= 1 and 0 <= moss[1] <= 1):
        raise ValueError("scars 0 to 200, stubs 0 to 60, sawn 0 to 1, moss [degrees, 0 to 1]")

    def past(pos, rad):
        """The stem with the places where limbs were."""
        s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pos, axis=0), axis=1))]); own_ = np.random.default_rng([seed, 2]); low, high = min(.6, .3 * crown_base), min(crown_base * 1.1 + .3, .8 * s[-1]); wounds = []
        for k in range(int(scars) + int(stubs)):
            for _ in range(30):      # why: a tree does not have two limbs in one place
                z = own_.uniform(low, high)
                if whorl:
                    z = np.clip(round(z / whorl) * whorl + own_.normal(0, .06 * whorl), low, high)
                a = own_.uniform(0, 2 * math.pi); R = float(np.interp(z, s, rad))
                if all(math.hypot(z - w[0], ((a - w[1] + math.pi) % (2 * math.pi) - math.pi) * R) > 2.6 * (w[2] + .1 * R) for w in wounds):
                    break
            else:
                continue
            size = max(.012, min(R * own_.uniform(.1, .34) * (.6 if whorl else 1), .16)); age = float(np.clip(1.15 - .75 * z / max(high, .1) + own_.normal(0, .2) - 2.2 * max(0, size - .05), 0, 1)); wounds.append((z, a, size, age, own_.random() < sawn, own_.uniform(0, 99), k >= scars))

        lobes = own_.integers(4, 8); at_l, wide_l, tall_l = 2 * math.pi * (np.arange(lobes) + own_.uniform(-.35, .35, lobes)) / lobes, own_.uniform(.22, .42, lobes), own_.uniform(.25, 1, lobes)
        feet = lambda turn: flare * 1.5 * (sum(t_ * np.exp(-(((turn - a_ + math.pi) % (2 * math.pi) - math.pi) / w_) ** 2) for a_, w_, t_ in zip(at_l, wide_l, tall_l)) - .42)

        def each(turn, run):
            for z, a, w, age, flat, odd_, stub in wounds:
                if abs(run - z) < 4 * w:
                    x = ((turn - a + math.pi) % (2 * math.pi) - math.pi) * float(np.interp(run, s, rad)); y = run - z; rough = 0 if flat else .12 * np.array([noise.noise(Vector((math.cos(q) * 1.6, math.sin(q) * 1.6, odd_))) for q in np.arctan2(y, x)])
                    wx = w * (1 + .5 * age); e = np.hypot(x / wx, y / w) * (1 + rough); hole = np.hypot(x / (wx * max(1 - 1.25 * age, .02)), y / (w * max(1 - .55 * age, .02))) * (1 + rough)      # why: it closes from the sides, so an old one is a slit
                    yield x / w, y / w, e, hole, w, age, stub

        def form(turn, run):
            out_, R = soft(turn, run), float(np.interp(run, s, rad)); out_ = out_ + feet(turn) * math.exp(-run / (trunk_width * .75))      # why: a stem stands on its roots, not on a cone
            for x, y, e, hole, w, age, stub in each(turn, run):
                lip = np.exp(-((e - .92 + .35 * age) / .30) ** 2) * (.16 + .22 * age) + .16 * age * np.exp(-(e / .9) ** 2); dent = np.where(stub, 0, np.clip((1.05 - hole) / .25, 0, 1)) * (.10 + .24 * age)
                brow = .10 * np.exp(-((y - 1.45 + .55 * np.abs(x)) / .13) ** 2) * (np.abs(x) < 2.2) * np.clip(2.2 - np.abs(x), 0, 1)
                out_ = out_ + (lip - dent + brow) * w / R
            return out_

        def mark(turn, run):
            m = np.zeros((len(turn), 3))
            for x, y, e, hole, w, age, stub in each(turn, run):
                m[:, 0] = np.maximum(m[:, 0], np.clip((1.1 - hole) / .2, 0, 1)); m[:, 1] = np.maximum(m[:, 1], np.exp(-((e - .85) / .45) ** 2)); m[:, 2] = np.maximum(m[:, 2], np.exp(-((y - 1.45 + .55 * np.abs(x)) / .16) ** 2) * np.clip(2.2 - np.abs(x), 0, 1))
            return m
        least = min([w[2] for w in wounds] + [.06]); fine = min(max(least / 4, .006), .03); far = max(w[0] for w in wounds) + .6 if wounds else 0
        t = np.unique(np.concatenate([np.arange(0, min(far, s[-1]), fine), np.linspace(min(far, s[-1]), s[-1], max(3, int((s[-1] - min(far, s[-1])) / .15)))]))
        line_ = np.stack([np.interp(t, s, pos[:, k]) for k in range(3)], 1); first_ = len(wood.v); _tube(wood, line_, np.interp(t, s, rad), int(np.clip(2 * math.pi * rad.max() / fine, 24, 320)), form=form, mark=mark); grid = wood.v[first_]
        around = len(grid) // len(t); up__ = np.repeat(t, around); off_ = np.linalg.norm(grid - np.repeat(line_, around, 0), axis=1)
        grid[:, 2] -= np.exp(-up__ / (trunk_width * .3)) * (.12 * trunk_width + .8 * np.maximum(0, off_ - rad[0]))      # roots go into the ground
        for z, a, w, age, flat, odd_, stub in wounds:
            if stub:
                k = int(np.abs(t - z).argmin()); at_s = grid[k * around + int(round(a / (2 * math.pi) * around)) % around]; out_ = _unit(at_s - line_[k]); go_ = _unit(out_ + [0, 0, own_.uniform(-.1, .7)] + own_.normal(0, .12, 3)); long_ = w * (own_.uniform(.6, 1.5) if flat else own_.uniform(2, 9)); q = np.linspace(0, 1, 7)[:, None]
                _tube(wood, at_s - out_ * w * .8 + go_ * q * (long_ + w * .8) + np.array([0, 0, -.12]) * long_ * q ** 2, w * .72 * (1 - .28 * q[:, 0]), 14, form=lambda turn, run, o=odd_: 1 + .12 * np.array([noise.noise(Vector((math.cos(b) * 2, math.sin(b) * 2, run * 3 + o))) for b in turn]), mark=lambda turn, run: np.tile([1.0, 0, 0], (len(turn), 1)))
                if not flat:      # torn, not cut
                    wood.v[-1][-14:] += go_ * (own_.uniform(-1.1, .7, 14) * w)[:, None]; wood.v[-1][-28:-14] += go_ * (own_.uniform(-.3, .2, 14) * w)[:, None]
    todo = [(None, k) for k in kids[0]] if own_feet else [(None, 0)]
    while todo:
        a, i = todo.pop()
        run = [i] if a is None else [a, i]
        while kids[run[-1]]:
            best = max(kids[run[-1]], key=lambda k: r[k])
            todo += [(run[-1], k) for k in kids[run[-1]] if k != best]
            run.append(best)
        rad = r[run].copy()
        if a is not None:
            rad[0] = min(r[a], rad[1] * 1.25)      # the collar of a branch
        if flutes and rad.max() > .12 * trunk_width and len(run) > 2:
            thick(p[run], rad, len(todo) * 1.7)
            continue
        if a is None and (scars or stubs):
            past(*_flow(p[run], rad, 4)); continue
        big = rad.max() > .15 * trunk_width
        _tube(wood, *(_flow(p[run], rad) if rad.max() > twig * .8 or len(run) > 3 else (p[run], rad)), int(np.clip(rad.max() / twig * 1.2 + 4, 4, 24 if big else 12)), form=soft if big else None)
    out, thin = {}, np.flatnonzero(here & (np.arange(len(p)) > n))
    thin = thin[r[thin] <= np.quantile(r[thin], .75) + 1e-9] if len(thin) else np.array([i for i in range(1, len(p)) if here[i] and not kids[i]])
    thin = thin[~bare[thin]] if (~bare[thin]).any() else thin
    if shoots and len(thin):      # the same in summer and winter
        twigs, few = np.random.default_rng([seed, 1]), max(1, int(shoots))
        root = np.repeat(p[thin], few, 0)
        reach_ = step * (twigs.uniform(.3, .9, (len(root), 1)) if needles else twigs.uniform(.8, 2.6, (len(root), 1)))
        go = _unit(_unit(root - p[parent[np.repeat(thin, few)]]) + twigs.normal(0, .75, root.shape) - [0, 0, 1.6 * droop]) * reach_
        bow = np.array([0, 0, -1.]) * reach_ * (.1 + .5 * droop)      # they hang through under their weight

        def at_(k, t):
            q = np.atleast_2d(root[k] + go[k] * t + bow[k] * t ** 2)
            q[:, 2] = np.maximum(q[:, 2], ground(q) + twig)
            return q if np.ndim(k) else q[0]
        jag = twigs.normal(0, .05 * step, (len(root), 3))
        for k in range(len(root)):
            _tube(wood, np.stack([root[k], at_(k, .5) + jag[k] * [1, 1, .2], at_(k, 1)]), np.array([.45, .33, .12]) * twig, 3)
    if leaves and shoots and len(thin):
        own = rng.integers(0, len(root), int(leaves))
        t = np.sqrt(rng.uniform(.04, 1, (len(own), 1)))
        foot, way = at_(own, t), _unit(go[own] + 2 * bow[own] * t)
        away = _unit(way * .6 + rng.normal(0, .7, way.shape) + [0, 0, .1 - .8 * droop])
        if needles:
            t = 1 - .45 * rng.random((len(own), 1)) ** 1.5
            foot = at_(own, t)
            round_ = _unit(np.cross(way, rng.normal(0, 1, way.shape)))
            open_ = np.radians(needles * rng.uniform(.5, 1.2, (len(own), 1)))
            away = way * np.cos(open_) + round_ * np.sin(open_)
        face = _unit(np.array([0, 0, 1.]) + _unit(foot - [0, 0, crown_base + deep * .4]) * .6 + rng.normal(0, .45, way.shape))      # leaves face the light
        _blades(green, rng, foot, away, face, _wide(rng, leaf_length, .18, len(own)), _wide(rng, leaf_width, .18, len(own)), shape, fold, np.radians(_wide(rng, 6 if needles else 35, .5, len(own))), 1 if needles else 6 if isinstance(shape, str) or len(shape) > 5 else 3, .3)
        out["leaves"] = green.mesh("leaves")
    done = wood.mesh("wood")
    if moss[1]:
        v, up_ = np.empty(len(done.vertices) * 3, np.float32), np.empty(len(done.vertices) * 3, np.float32); done.vertices.foreach_get("co", v); done.vertices.foreach_get("normal", up_); v, up_ = v.reshape(-1, 3), up_.reshape(-1, 3)
        z = np.maximum(v[:, 2] - ground(v), 0); side_ = .5 + .5 * up_[:, :2] @ to(moss); thick_ = np.clip(np.concatenate([np.hypot(*m["bark"][:, :2].T) for _, m in wood.more]) / max(.12 * trunk_width, .02), 0, 1)
        damp = moss[1] * (.95 * np.exp(-z / .45) + side_ ** 1.5 * (.62 * np.exp(-z / 5) + .2) + .75 * np.clip(up_[:, 2], 0, 1) ** .8 * np.exp(-z / 14)) * thick_ ** .5
        done.attributes.new("moss", "FLOAT", "POINT").data.foreach_set("value", damp.astype(np.float32))
    return {"meshes": {"wood": done, **out}}


def stone(width, depth, height, square=0.3, corners=16, rounded=0.2, rough=0.03, layers=0, fine=4, seed=0):
    """A stone, boulder or hewn block; exactly as wide, deep and high as given.
    square   0 a lump, 1 a block with flat sides; corners: few give large flat breaks, many a round pebble
    rounded  how far edges are worn off: 0 freshly broken, 1 from a river; rough: height of the roughness, part of the size
    layers   thickness of the beds in metres when it splits in layers (slate, sandstone); fine: how often faces are divided, 3 far, 6 close"""
    rng = np.random.default_rng(seed)
    _need(width=(width, 1e-6, 1e4), depth=(depth, 1e-6, 1e4), height=(height, 1e-6, 1e4), corners=(corners, 6, 5000), fine=(fine, 1, 8), square=(square, 0, 1))
    d = _unit(rng.normal(0, 1, (int(corners), 3)))
    d = np.sign(d) * np.abs(d) ** (1 - .8 * square)
    d = d / (np.abs(d) ** 6).sum(1, keepdims=True) ** (1 / 6) * (1 - .25 * (1 - square) * rng.random((len(d), 1)))
    if square > .5:      # the corners of the block, each a little off
        c = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
        d = np.concatenate([d * .97, c * (1 - (1.1 - square) * .5 * rng.random((8, 3)))])
    bm = bmesh.new()
    for q in d * [width, depth, height]:
        bm.verts.new(q / 2)
    got = bmesh.ops.convex_hull(bm, input=bm.verts[:])
    bmesh.ops.delete(bm, geom=list({g for g in got["geom_interior"] + got["geom_unused"] if isinstance(g, bmesh.types.BMVert)}), context="VERTS")
    size, near = min(width, depth, height), max(width, depth, height) / 2 ** fine
    for _ in range(12):
        long_ = [e for e in bm.edges if e.calc_length() > 1.5 * near]
        if not long_:
            break
        bmesh.ops.subdivide_edges(bm, edges=long_, cuts=1)
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3])
    for _ in range(int(round(rounded * 14)) + 1):
        bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bm.normal_update()
    off = Vector(rng.uniform(-99, 99, 3))
    move = []
    for v in bm.verts:
        q = v.co / size
        k = sum(noise.noise(q * f + off) / f ** .9 for f in (2, 4.3, 9.1, 19))
        flat = Vector()
        if layers:
            z = (v.co.z + .35 * layers * noise.noise(q * 1.5 + off)) / layers
            bed, part, soft = math.floor(z + .5), abs((z + .5) % 1 - .5), max(.1, 1.1 * near / layers)      # a joint is never finer than the faces
            b = 1.5 * noise.noise(Vector((z * 1.3, 0, 0)) + off) - (.8 + noise.noise(Vector((bed * 7.7, q.x, q.y)) + off)) * math.exp(-(part / soft) ** 2)      # beds stand in and out, with a joint between
            flat = Vector((v.normal.x, v.normal.y, 0)) * b
        move.append((v.normal * k + flat) * (rough * size * 1.5))
    for v, m in zip(bm.verts, move):
        v.co += m
    if layers:
        bmesh.ops.smooth_vert(bm, verts=bm.verts, factor=.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    c = np.array([v.co for v in bm.verts])
    low, wide = c.min(0), np.ptp(c, 0)
    for v, q in zip(bm.verts, (c - low) / wide * [width, depth, height] - [width / 2, depth / 2, 0]):
        v.co = q
    bm.normal_update()
    from native_parts import unwrap
    unwrap(bm)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        e.smooth = len(e.link_faces) == 2 and e.calc_face_angle(0) < math.radians(40)
    return bm
