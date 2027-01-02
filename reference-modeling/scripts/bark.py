"""Bark, bare wood and moss as a material, for grown.tree and every mesh with the attribute bark. In surfaces.py of the project:

    import bark
    def make(name, row):
        if name == "Oak_bark":
            return bark.make(name, base="#6E6459", groove="#2E2722", width=.035, depth=.018, long=7, cross=.35, lichen=.2)

No species in here: every number is read from a photo of the bark of a tree of that age with a ruler, coin or hand beside it, or from a flora.
base, groove   colour of the ridges and of the bottom of the furrows, sampled (sample_colour.py)
width, depth   metres from ridge to ridge, and how deep a furrow is; depth 0: smooth (beech)
long           how many times longer than wide the ridges are: 1 plates as wide as high, 4 to 10 long ridges
share          0 to 1: how much of the surface is furrow; .1 fine cracks, .25 most, .5 wide open
cross          0 to 1: how much the ridges are cut across into plates (old pine 1, ash .2)
lines          0 to 1: dark lines lying across (birch, cherry)
patches        0 to 1: thin pieces that fall off and show younger, paler bark (plane, eucalyptus); patch: their colour
lichen         0 to 1: grey green and yellow spots on the dry and light side; lichen_colour
young          metres: limbs thinner than this are still smooth
moss_colour    where grown.tree(moss=...) says that it is damp. Furrows first, then cushions
"""
import bpy


def _rgb(c):
    if isinstance(c, str):
        c = [int(c.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in c]
    return (*c[:3], 1.0)


class _Net:
    def __init__(self, m):
        self.t = m.node_tree

    def new(self, kind, **k):
        n = self.t.nodes.new("ShaderNode" + kind)
        for a, v in k.items():
            setattr(n, a, v)
        return n

    def put(self, socket, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.t.links.new(v, socket)
        else:
            socket.default_value = v

    def math(self, op, a, b=0.0):
        n = self.new("Math", operation=op); self.put(n.inputs[0], a); self.put(n.inputs[1], b)
        return n.outputs[0]

    def ramp(self, v, low, high):
        n = self.new("MapRange", interpolation_type="SMOOTHSTEP"); self.put(n.inputs["Value"], v); self.put(n.inputs["From Min"], low); self.put(n.inputs["From Max"], high)
        return n.outputs["Result"]

    def mix(self, f, a, b):
        n = self.new("Mix", data_type="RGBA"); self.put(n.inputs["Factor"], f)
        self.put(n.inputs[6], a); self.put(n.inputs[7], b)
        return n.outputs[2]

    def noise(self, at, size, fine=4.0):
        n = self.new("TexNoise"); self.put(n.inputs["Vector"], at); n.inputs["Scale"].default_value = 1 / size; n.inputs["Detail"].default_value = fine
        return n.outputs[0]


def make(name, base, groove, width, depth, long=5, share=.25, cross=0, lines=0, patches=0, patch="#B9AE93", lichen=0, lichen_colour="#A9B08F", young=.03, moss_colour="#4C5A1E", wood="#8E8372"):
    if not (0 < width <= .5 and 0 <= depth <= .2 and .3 <= long <= 40) or not all(0 <= v <= 1 for v in (share, cross, lines, patches, lichen)):
        raise ValueError(f"{name}: width and depth in metres (.03, not 30), long .3 to 40; share, cross, lines, patches and lichen 0 to 1")
    m = bpy.data.materials.new(name); m.use_nodes = True; n = _Net(m); shader = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
    at = n.new("Attribute", attribute_name="bark").outputs["Vector"]; sep = n.new("SeparateXYZ"); n.put(sep.inputs[0], at); scar = n.new("SeparateXYZ"); n.put(scar.inputs[0], n.new("Attribute", attribute_name="scar").outputs["Vector"]); damp = n.new("Attribute", attribute_name="moss").outputs["Fac"]
    thick = n.math("SQRT", n.math("ADD", n.math("MULTIPLY", sep.outputs[0], sep.outputs[0]), n.math("MULTIPLY", sep.outputs[1], sep.outputs[1]))); old = n.ramp(thick, young * .6, young * 3)

    def along(k):
        v = n.new("VectorMath", operation="MULTIPLY"); n.put(v.inputs[0], at); v.inputs[1].default_value = (1, 1, 1 / k)
        return v.outputs[0]
    bend = n.new("TexNoise"); n.put(bend.inputs["Vector"], along(2)); bend.inputs["Scale"].default_value = .5 / width; push = n.new("VectorMath", operation="SCALE"); n.put(push.inputs[0], bend.outputs[1]); push.inputs["Scale"].default_value = width * 1.1; place = n.new("VectorMath", operation="ADD"); n.put(place.inputs[0], along(long)); n.put(place.inputs[1], push.outputs[0])
    cell = n.new("TexVoronoi", feature="DISTANCE_TO_EDGE"); n.put(cell.inputs["Vector"], place.outputs[0]); cell.inputs["Scale"].default_value = 1 / width; ridge = n.ramp(cell.outputs["Distance"], .22 * share, .04 + .75 * share)
    if cross:
        plate = n.new("TexVoronoi", feature="DISTANCE_TO_EDGE"); two = n.new("VectorMath", operation="ADD"); n.put(two.inputs[0], along(max(1, long * .3))); n.put(two.inputs[1], push.outputs[0]); n.put(plate.inputs["Vector"], two.outputs[0]); plate.inputs["Scale"].default_value = .8 / width
        ridge = n.math("MULTIPLY", ridge, n.math("SUBTRACT", 1, n.math("MULTIPLY", cross, n.math("SUBTRACT", 1, n.ramp(plate.outputs["Distance"], .12 * share, .03 + .45 * share)))))
    small, slow = n.noise(at, width * .22, 6), n.noise(at, .5, 3); rough = n.math("MULTIPLY", n.math("SUBTRACT", small, .5), .35)
    calm = n.math("SUBTRACT", 1, n.math("MULTIPLY", scar.outputs[1], .75)); height = n.math("ADD", n.math("MULTIPLY", n.math("MULTIPLY", ridge, old), calm), rough)      # why: over a closed wound the bark is young and smooth
    sure = 1.0 if depth else 0.0; col = n.mix(n.math("SUBTRACT", 1, n.math("MULTIPLY", n.math("MULTIPLY", n.math("SUBTRACT", 1, ridge), old), n.math("MULTIPLY", calm, sure))), _rgb(groove), _rgb(base))
    col = n.mix(n.math("MULTIPLY", n.ramp(small, .35, .75), .3), col, _rgb(groove)); col = n.mix(n.math("MULTIPLY", n.ramp(slow, .4, .75), .3), col, (.5, .47, .42, 1))
    if patches:
        f = n.new("TexVoronoi"); far = n.new("VectorMath", operation="ADD"); n.put(far.inputs[0], along(1.6)); n.put(far.inputs[1], push.outputs[0]); n.put(f.inputs["Vector"], far.outputs[0]); f.inputs["Scale"].default_value = 8; one = n.new("SeparateColor"); n.put(one.inputs[0], f.outputs["Color"])
        off = n.math("LESS_THAN", one.outputs[0], patches * .75); col = n.mix(off, col, n.mix(one.outputs[1], _rgb(patch), _rgb(base))); height = n.math("SUBTRACT", height, n.math("MULTIPLY", off, .4))
    if lines:
        flat = n.new("VectorMath", operation="MULTIPLY"); n.put(flat.inputs[0], at); flat.inputs[1].default_value = (9, 9, 110); s = n.new("TexNoise"); n.put(s.inputs["Vector"], flat.outputs[0]); s.inputs["Scale"].default_value = 1; s.inputs["Detail"].default_value = 1
        dark = n.math("MULTIPLY", n.ramp(s.outputs[0], .72 - .14 * lines, .76 - .14 * lines), old); col = n.mix(dark, col, _rgb(groove)); height = n.math("ADD", height, n.math("MULTIPLY", dark, .3))
    col = n.mix(n.math("MULTIPLY", scar.outputs[2], .75), col, _rgb(groove))      # the wrinkle above a limb that was
    if lichen:
        spot = n.new("TexVoronoi"); n.put(spot.inputs["Vector"], at); spot.inputs["Scale"].default_value = 16; ragged = n.math("ADD", spot.outputs["Distance"], n.math("MULTIPLY", n.noise(at, .012, 4), .5)); here = n.ramp(n.noise(at, .3, 2), .62 - .3 * lichen, .7 - .3 * lichen)
        grey = n.math("MULTIPLY", n.math("MULTIPLY", n.math("SUBTRACT", 1, n.ramp(ragged, .5, .58)), here), n.math("SUBTRACT", 1, n.ramp(damp, .2, .5))); col = n.mix(n.math("MULTIPLY", grey, .85), col, _rgb(lichen_colour))
    grain = n.new("VectorMath", operation="MULTIPLY"); n.put(grain.inputs[0], at); grain.inputs[1].default_value = (160, 160, 9); lines_ = n.new("TexNoise"); n.put(lines_.inputs["Vector"], grain.outputs[0]); lines_.inputs["Scale"].default_value = 1; bare = scar.outputs[0]
    col = n.mix(bare, col, n.mix(n.ramp(lines_.outputs[0], .35, .7), _rgb(wood), tuple(v * .3 for v in _rgb(wood)[:3]) + (1,))); height = n.math("ADD", n.math("MULTIPLY", height, n.math("SUBTRACT", 1, bare)), n.math("MULTIPLY", bare, n.math("MULTIPLY", lines_.outputs[0], .25)))
    wet = n.math("ADD", damp, n.math("ADD", n.math("MULTIPLY", n.math("SUBTRACT", n.noise(at, .11, 5), .5), 1.1), n.math("MULTIPLY", n.math("SUBTRACT", .5, ridge), .16 * sure))); green = n.math("MULTIPLY", n.ramp(wet, .44, .56), n.math("GREATER_THAN", damp, .02)); tuft = n.noise(at, .006, 5)
    col = n.mix(green, col, n.mix(n.ramp(n.noise(at, .05, 3), .35, .7), _rgb(moss_colour), tuple(min(1, v * 2.1) for v in _rgb(moss_colour)[:3]) + (1,))); col = n.mix(n.math("MULTIPLY", green, n.math("MULTIPLY", n.ramp(tuft, .6, .35), .7)), col, tuple(v * .25 for v in _rgb(moss_colour)[:3]) + (1,))
    bump = n.new("Bump"); bump.inputs["Strength"].default_value = 1; bump.inputs["Distance"].default_value = max(depth, .0015); n.put(bump.inputs["Height"], height)
    soft = n.new("Bump"); soft.inputs["Distance"].default_value = .012; n.put(soft.inputs["Height"], n.math("MULTIPLY", green, n.math("ADD", n.math("MULTIPLY", tuft, .8), n.noise(at, .03, 2)))); n.put(soft.inputs["Normal"], bump.outputs[0])
    n.put(shader.inputs["Base Color"], col); n.put(shader.inputs["Roughness"], n.math("SUBTRACT", .92, n.math("MULTIPLY", n.math("SUBTRACT", 1, old), .2))); n.put(shader.inputs["Normal"], soft.outputs[0]); n.put(shader.inputs["Sheen Weight"], n.math("MULTIPLY", green, .25)); n.put(shader.inputs["Sheen Tint"], _rgb(moss_colour))
    shader.inputs["Specular IOR Level"].default_value = .25
    return m
