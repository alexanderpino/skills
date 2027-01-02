"""Rules for buildings. Use in rules.py of a project:  from building_rules import floor_is_reached, opening_fits
A rule is a function of the scene that yields (id, text) for everything that cannot be right."""

STEP = 0.25      # why: higher than an ordinary step; own choice


def floor_is_reached(scene):
    """What is tagged 'floor' (balcony, landing) serves at least one opening that comes down to it."""
    for n in scene.find("tag=floor"):
        doors = [scene.nodes[r["target"]] for r in n.relations if r["kind"] == "serves" and r["target"] in scene.nodes]
        if not doors:
            yield n.id, "no opening leads to it. Add a relation serves"
        elif n.world and all(d.world and abs(d.world[2] - n.world[2]) > STEP for d in doors):
            best = min(doors, key=lambda d: abs(d.world[2] - n.world[2]))
            yield n.id, f"cannot be entered: {best.id} starts {best.world[2] - n.world[2]:+.2f} m from its floor"


def opening_fits(scene):
    """An opening with a width and height lies inside a host that has them. Counts its box: an arch close under a slope may need a waive."""
    for n in scene.nodes.values():
        h = scene.nodes.get(n.host)
        if n.opening and h and all(isinstance(k.size.get(s), (int, float)) for k in (n, h) for s in ("width", "height")):
            x, z, half = n.at[0], n.at[2], n.size["width"] / 2
            left = {"native.wall": 0, "native.gable": 0, "native.box": -h.size["width"] / 2, "native.plate": -h.size["width"] / 2}.get(h.part)      # a part of your own starts nobody knows where
            if left is None:
                continue
            if x - half < left - 1e-6 or x + half > left + h.size["width"] + 1e-6:
                yield n.id, f"sticks out sideways of {h.id}"
            top = h.size["height"]
            if h.part == "native.gable":      # the slope above the upper corner that comes nearest to the side
                top += h.size["rise"] * (1 - (abs(x - h.size["width"] / 2) + half) / (h.size["width"] / 2))
            if z < -1e-6 or z + n.size["height"] > top + 1e-6:
                yield n.id, f"sticks out above or below {h.id}"
