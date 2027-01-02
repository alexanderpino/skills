"""Node groups that only PLACE things. Shapes come from builders, sizes from the book, so no number stands here."""
from nodekit import tree

RANDOM = {"turn": ("FunctionNodeRandomValue", {"data_type": "FLOAT", "Min": 0.0, "Max": 6.283185, "Seed": "in.Seed"}),
          "euler": ("ShaderNodeCombineXYZ", {"Z": "turn.Value"}),
          "size": ("FunctionNodeRandomValue", {"data_type": "FLOAT", "Min": "in.Scale Min", "Max": "in.Scale Max", "Seed": "in.Seed"})}


def finish(shown):
    """Instances for renders, real mesh when the input Realize is on."""
    return {"real": ("GeometryNodeRealizeInstances", {"Geometry": shown}),
            "pick": ("GeometryNodeSwitch", {"input_type": "GEOMETRY", "Switch": "in.Realize", "False": shown, "True": "real.Geometry"})}


def scatter():
    """Objects at random on the surface, never closer together than Spacing."""
    return tree("scatter", {"Object": "Object", "Spacing": "Float", "Density": "Float", "Scale Min": "Float", "Scale Max": "Float",
                            "Seed": "Int", "Realize": "Bool"},
                {"pts": ("GeometryNodeDistributePointsOnFaces", {"distribute_method": "POISSON", "Mesh": "in.Geometry",
                                                                 "Distance Min": "in.Spacing", "Density Max": "in.Density", "Seed": "in.Seed"}),
                 "obj": ("GeometryNodeObjectInfo", {"Object": "in.Object", "As Instance": True}), **RANDOM,
                 "inst": ("GeometryNodeInstanceOnPoints", {"Points": "pts.Points", "Instance": "obj.Geometry",
                                                           "Rotation": "euler.Vector", "Scale": "size.Value"}),
                 "join": ("GeometryNodeJoinGeometry", {"Geometry": ["in.Geometry", "inst.Instances"]}),
                 **finish("join.Geometry")}, {"Geometry": "pick.Output"})


def place():
    """Object on every vertex of the mesh, turned by its point attribute 'turn' and scaled by 'size'. Python decides where."""
    return tree("place", {"Object": "Object", "Realize": "Bool"},
                {"obj": ("GeometryNodeObjectInfo", {"Object": "in.Object", "As Instance": True}),
                 "turn": ("GeometryNodeInputNamedAttribute", {"data_type": "FLOAT_VECTOR", "Name": "turn"}),
                 "size": ("GeometryNodeInputNamedAttribute", {"data_type": "FLOAT_VECTOR", "Name": "size"}),
                 "inst": ("GeometryNodeInstanceOnPoints", {"Points": "in.Geometry", "Instance": "obj.Geometry",
                                                           "Rotation": "turn.Attribute", "Scale": "size.Attribute"}),
                 **finish("inst.Instances")}, {"Geometry": "pick.Output"})


def along():
    """Object at equal steps along a line of edges, facing along it."""
    return tree("along", {"Object": "Object", "Step": "Float", "Realize": "Bool"},
                {"obj": ("GeometryNodeObjectInfo", {"Object": "in.Object", "As Instance": True}),
                 "curve": ("GeometryNodeMeshToCurve", {"Mesh": "in.Geometry"}),
                 "pts": ("GeometryNodeCurveToPoints", {"mode": "LENGTH", "Curve": "curve.Curve", "Length": "in.Step"}),
                 "face": ("FunctionNodeAlignRotationToVector", {"axis": "X", "pivot_axis": "Z", "Vector": "pts.Tangent"}),
                 "inst": ("GeometryNodeInstanceOnPoints", {"Points": "pts.Points", "Instance": "obj.Geometry", "Rotation": "face.Rotation"}),
                 **finish("inst.Instances")}, {"Geometry": "pick.Output"})


def smooth_by_angle():
    """Edges sharper than 30 degrees stay sharp, also those that a modifier made. Put last."""
    return tree("smooth_by_angle", {"Angle": "Float"},
                {"edge": ("GeometryNodeInputMeshEdgeAngle", {}),
                 "flat": ("FunctionNodeCompare", {"data_type": "FLOAT", "operation": "LESS_EQUAL", "A": "edge.Unsigned Angle", "B": "in.Angle"}),
                 "set": ("GeometryNodeSetShadeSmooth", {"domain": "EDGE", "Mesh": "in.Geometry", "Shade Smooth": "flat.Result"})}, {"Geometry": "set.Mesh"})
