"""Does everything stand, hang or lie on something? Used by build_scene.py after building; not a program of its own.

floats   touches nothing that is connected to the ground
sinks    lies for more than three quarters inside another part, or deeper than the relation allows (in: $depth)
hidden   lies wholly inside another part, so nobody will ever see it
pierces  comes out on the other side of a roof without a relation that says so
Measured on the shapes as built, with openings cut and modifiers applied. A real exception is waived on the node, with a source;
what has motion may keep up to 2 cm of room. A waive of floats also counts for everything below that node.
"""
import re

# what a part is, from its tags or from the words in its id, type and part. Other languages: use a tag
WORDS = {
    "roof": ("roof", "spire", "dak", "dach", "turmhelm"),
    "buttress": ("buttress", "steunbeer", "strebepfeiler"),
    "ornament": ("ornament", "corbel", "console", "cornice", "frieze", "gargoyle", "pilaster", "kraagsteen", "konsole", "kroonlijst", "gesims", "fries"),
    "dormer": ("dormer", "dakkapel", "gaube"),
    "chimney": ("chimney", "schoorsteen", "schornstein"),
    "balcony": ("balcony", "balkon"),
    "mark": ("logo", "lettering", "emblem", "badge", "decal", "inscription", "signature", "wordmark", "embleem", "opschrift", "schriftzug"),
    "wall": ("wall", "facade", "tower", "gevel", "muur", "toren", "mauer", "turm"),
}
PLAY = .02      # why: room around what moves, a door over its threshold; more is a floating part
SIDES = {"north", "south", "east", "west", "left", "right", "front", "back", "upper", "lower", "ne", "nw", "se", "sw", "noord", "zuid", "oost", "nord", "ost", "links", "rechts"}
NEEDS = {      # kind: what it has to say about where it belongs
    "roof": ("carried_by",),
    "buttress": ("meets", "host"),
    "ornament": ("host", "surface", "meets", "carried_by"),
    "dormer": ("host", "surface", "meets", "carried_by", "passes_through"),
    "chimney": ("host", "surface", "meets", "carried_by", "passes_through"),
    "balcony": ("host", "meets", "carried_by"),
}


def kinds(n):
    """The kinds of a node. A tag decides; without one of these tags the last word of its own name does."""
    told = set(n.tags) & set(WORDS)
    if told:
        return told
    own = n.id.rpartition(".")[2] if not n.id.rpartition(".")[2].isdigit() else n.id.split(".")[-2]
    for name in (n.type or "", own, (n.part or "").rpartition(".")[2]):
        words = [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+", name)]
        words = [w for w in words if len(w) > 1 and w not in SIDES]      # RoofN, ButtressEast
        for kind, known in WORDS.items():
            if any(w == k or w == k + "s" or len(k) > 2 and w.endswith(k) for w in words[-1:] for k in known):
                return {kind}
    return set()


class Contact:
    def __init__(self, nodes, shapes, inside, rounding, closed=lambda n: True):
        """nodes: those that show. shapes(n) -> (BVH tree, points) in the world, or None. rounding(n): facets lie this far inside."""
        import numpy as np
        self.np, self.inside, self.rounding, self.closed, self.unsure = np, inside, rounding, closed, set()
        self.of = {}
        for n in nodes:
            got = shapes(n)
            if got:
                p = np.array([tuple(v) for v in got[1]])
                self.of[n.id] = n, got[0], got[1], p.min(0), p.max(0)

    def size(self, i):
        return float((self.of[i][4] - self.of[i][3]).max())

    def slack(self, a, b):
        return max(1e-4, min(.005, .01 * min(self.size(a), self.size(b)))) + max(self.rounding(self.of[a][0]), self.rounding(self.of[b][0]))      # why: 5 mm, less for small parts

    def pairs(self):
        """Parts whose boxes come together."""
        np, ids = self.np, sorted(self.of, key=lambda i: self.of[i][3][0])
        lo, hi = (np.array([self.of[i][k] for i in ids]).reshape(-1, 3) for k in (3, 4))
        last = np.searchsorted(lo[:, 0], hi[:, 0] + .01, side="right")
        for k in range(len(ids)):
            s = slice(k + 1, int(last[k]))
            for j in np.flatnonzero((lo[s, 1:] <= hi[k, 1:] + .01).all(1) & (hi[s, 1:] >= lo[k, 1:] - .01).all(1)):
                yield ids[k], ids[k + 1 + int(j)]

    def gap(self, a, b):
        """0 when they touch or cross, else the distance."""
        ta, tb = self.of[a][1], self.of[b][1]
        if ta.overlap(tb):
            return 0.0
        far = self.slack(a, b)
        best = 1e9
        for t, other in ((tb, a), (ta, b)):
            for p in self.of[other][2]:
                q = t.find_nearest(p, far * 4)
                if q[0] is not None:
                    best = min(best, q[3])
                    if best <= far:
                        return best
        return best

    def near(self, a, b):
        return min(min(self.of[b][1].find_nearest(p)[3] for p in self.of[a][2]), min(self.of[a][1].find_nearest(p)[3] for p in self.of[b][2]))

    def depth(self, t, p, far):
        """How far a point lies below the surface; 0 when it does not. The nearest face mostly tells, counting walls is slow."""
        q, n, _, d = t.find_nearest(p)
        if q is None or d <= far:
            return 0
        side = (p - q).dot(n) / d
        if side > .999:
            return 0
        return d if side < -.999 or self.inside(t, p) else 0

    def few(self, i, n=48):
        p = self.of[i][2]
        return p[::max(1, len(p) // n)]

    def run(self):
        """Yields (rule, node id, text)."""
        np, top = self.np, {i: i for i in self.of}

        def root(i):
            while top[i] != i:
                top[i] = top[top[i]]
                i = top[i]
            return i
        says = {}      # what two parts say about each other
        for n, *_ in self.of.values():
            for c in n.relations:
                says.setdefault((n.id, c["target"]), {})[c["kind"]] = c

        def said(a, b):
            out = {}
            for x, y in ((a, b), (b, a)):
                for u in self.up(x):
                    for v in self.up(y):
                        out.update(says.get((u, v), {}))
            return out
        out = []
        for a, b in self.pairs():
            small, big = (a, b) if np.prod(self.of[a][4] - self.of[a][3] + 1e-6) <= np.prod(self.of[b][4] - self.of[b][3] + 1e-6) else (b, a)
            within = (self.of[small][3] >= self.of[big][3] - 1e-6).all() and (self.of[small][4] <= self.of[big][4] + 1e-6).all()
            apart = self.gap(a, b)
            held = None
            if apart == 0 or within:      # how far in?
                pts, t = self.few(small), self.of[big][1]
                far = self.slack(a, b)
                deep = [d for d in (self.depth(t, p, far) for p in pts) if d > far]
                held = len(deep) / len(pts)
                if held == 1:
                    apart = 0
            if apart <= self.slack(a, b):
                top[root(a)] = root(b)
            if held is None:
                continue
            told = said(a, b)
            limit = next((c["in"] for c in told.values() if c.get("in") is not None), None)
            if limit is not None and deep and max(deep) > limit + self.slack(a, b):
                out.append(("sinks", small, f"lies {max(deep):.3f} m deep in {big}, its relation allows {limit:g}"))
            elif limit is None and "passes_through" not in told:
                if held > .75 and not self.closed(self.of[big][0]):      # a shell with holes has no inside
                    self.unsure.add(big)
                elif held == 1:
                    out.append(("hidden", small, f"lies wholly inside {big}, so nobody sees it"))
                elif held > .75:
                    out.append(("sinks", small, f"lies for {100 * held:.0f}% inside {big}. Meant to? Say how deep: relation {{kind: meets, target: {big}, in: ...}}"))
            for roof, other in ((a, b), (b, a)):
                if "roof" in self.kind(roof) and "roof" not in self.kind(other) and not {"passes_through", "meets"} & set(told) and self.of[roof][0].host != other and roof not in self.up(other):
                    through = self.through(roof, other)
                    if through:
                        out.append(("pierces", other, f"comes {through:.3f} m out through {roof}. Too high, or meant to? Then relation {{kind: passes_through, target: {roof}}}"))
        under = {}
        for i in self.of:
            for u in self.up(i):
                under.setdefault(u, []).append(i)
        for n in self.all.values():      # a knob on its shaft: stands off by what the scene says
            who, off = n.anchor.rpartition(".")[0] if n.on else n.host, abs(n.at[2] if n.on else n.at[1])
            for i in under.get(n.id, []) if who in self.of and off else []:
                if root(i) != root(who) and off <= .1 * self.size(i) and self.near(i, who) <= off + self.slack(i, who):
                    top[root(i)] = root(who)
            if n.motion:      # a door hangs in its frame with room to move
                for i in under.get(n.id, []):
                    for u in self.up(n.id)[1:]:
                        if u in self.of and root(i) != root(u) and self.near(i, u) <= PLAY + self.slack(i, u):
                            top[root(i)] = root(u)
        out += self.loose(root)
        return out

    def up(self, i):
        """The node with all it hangs from."""
        out, n = [i], self.of[i][0] if i in self.of else None
        while n is not None and (n.host or n.parent):
            out.append(n.host or n.parent)
            n = self.all.get(n.host or n.parent)
        return out

    def kind(self, i):
        for u in self.up(i):      # a roof may be a group of planes
            k = kinds(self.all[u])
            if k:
                return k
        return set()

    def through(self, roof, other):
        """How far a part comes out above a roof that it also stands under."""
        t, above, below = self.of[roof][1], 0.0, 0.0
        lo, hi = self.of[roof][3], self.of[roof][4]
        for p in self.of[other][2]:
            if not (lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1]):
                continue
            q, n, _, d = t.find_nearest(p)
            if q is None or d <= 1e-6 or (p - q).dot(n) < 0:
                continue
            if n[2] > .1:
                above = max(above, d)
            elif n[2] < -.1:
                below = max(below, d)
        return above if above > max(.01, 2 * self.slack(roof, other)) and below > 0 else 0

    def loose(self, root):
        """Groups of parts that hang together but not with the rest."""
        np, groups = self.np, {}
        for i in self.of:
            groups.setdefault(root(i), []).append(i)
        if len(groups) < 2:
            return
        box = {g: (min((self.of[i][3] for i in m), key=lambda v: v[2])[2], np.prod(np.max([self.of[i][4] for i in m], 0) - np.min([self.of[i][3] for i in m], 0) + 1e-6)) for g, m in groups.items()}
        main = max(box, key=lambda g: box[g][1])
        ground = [g for g, m in groups.items() if any("ground" in self.of[i][0].tags for i in m)]
        for g, m in groups.items():
            if g == main or g in ground or not ground and abs(box[g][0] - box[main][0]) <= .005 + .001 * self.size(max(groups[main], key=self.size)):
                continue
            who = max(m, key=self.size)
            near = min((float(np.linalg.norm(np.maximum(0, np.maximum(self.of[j][3] - self.of[who][4], self.of[who][3] - self.of[j][4])))), j) for j in self.of if j not in set(m))
            exact, name = 1e9, near[1]
            for j in [near[1]] + [k for k in self.up(who)[1:] if k in self.of and k not in m]:
                d = min(self.of[j][1].find_nearest(p)[3] or 0 for p in self.of[who][2])
                if d < exact:
                    exact, name = d, j
            yield "floats", who, f"touches nothing{'' if len(m) == 1 else f', nor do the {len(m) - 1} parts it carries'}; {f'{exact:.3f} m' if exact >= .01 else f'{exact * 1000:.2f} mm'} from {name}. Does it stand by itself? Then tag it ground"
