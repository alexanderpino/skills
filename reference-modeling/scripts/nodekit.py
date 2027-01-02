"""Node trees as checked data, for geometry and shader nodes. Loud where Blender is silent.

tree("scatter", inputs={"Spacing": "Float"}, nodes={"pts": ("GeometryNodeDistributePointsOnFaces",
     {"distribute_method": "POISSON", "Mesh": "in.Geometry", "Distance Min": "in.Spacing"})}, outputs={"Geometry": "pts.Points"})
A key is a property of the node or the name of an input; "node.Output" is a link, a list links all of it (Join Geometry).
Two active sockets with one name: "Value[1]". Properties go first, since they decide which sockets are active.
"""
import re, sys

import bpy


class NodeError(Exception):
    pass


def socket(sockets, name, where):
    m = re.fullmatch(r"(.+?)(?:\[(\d+)\])?", name)
    live = [s for s in sockets if s.enabled and s.type != "CUSTOM"]
    found = [s for s in live if s.name == m[1]]
    if not found or m[2] is None and len(found) > 1 or m[2] and int(m[2]) >= len(found):
        raise NodeError(f"{where}: {'several sockets are' if len(found) > 1 else 'no active socket'} called '{name}'. Active: {[s.name for s in live]}")
    return found[int(m[2] or 0)]


def fill(tree, nodes, made):
    """Make the nodes, then set and link their inputs. made: name -> existing node."""
    todo = []
    for name, (kind, given) in nodes.items():
        try:
            n = made[name] = tree.nodes.new(kind)
        except RuntimeError:
            raise NodeError(f"{name}: this Blender has no node {kind}")
        n.name = n.label = name
        props = {p.identifier for p in n.bl_rna.properties if not p.is_readonly}
        for k in [k for k in given if k in props]:
            try:
                setattr(n, k, given[k])
            except TypeError as e:
                raise NodeError(f"{name}.{k}: {e}")
        todo += [(n, k, v) for k, v in given.items() if k not in props]
    for n, k, v in todo:
        to = socket(n.inputs, k, n.name)
        for one in v if isinstance(v, list) and any(isinstance(x, str) for x in v) else [v]:
            if isinstance(one, str) and one.partition(".")[0] in made and "." in one:
                src, _, out = one.partition(".")
                link = tree.links.new(socket(made[src].outputs, out, src), to)
                if not link.is_valid:
                    raise NodeError(f"{one} ({link.from_socket.type}) does not fit {n.name}.{k} ({to.type})")
            else:
                try:
                    to.default_value = one
                except (TypeError, ValueError, AttributeError) as e:
                    raise NodeError(f"{n.name}.{k}: {e}")
    return made


def tree(name, inputs, nodes, outputs):
    """Geometry node group. 'in' is the group input; it always has Geometry."""
    old = bpy.data.node_groups.get(name)
    if old:
        bpy.data.node_groups.remove(old)
    t = bpy.data.node_groups.new(name, "GeometryNodeTree")
    for k, kind in {"Geometry": "Geometry", **inputs}.items():
        t.interface.new_socket(k, in_out="INPUT", socket_type="NodeSocket" + kind)
    for k in outputs:
        t.interface.new_socket(k, in_out="OUTPUT", socket_type="NodeSocketGeometry")
    made = fill(t, nodes, {"in": t.nodes.new("NodeGroupInput")})
    fill(t, {"out": ("NodeGroupOutput", outputs)}, made)
    return t


def apply(mod, group, given):
    """Use a group in a NODES modifier. Inputs by the name people read; the identifier is looked up."""
    mod.node_group = group
    want = {s.name: s for s in group.interface.items_tree
            if s.item_type == "SOCKET" and s.in_out == "INPUT" and s.socket_type != "NodeSocketGeometry"}
    if set(given) != set(want):
        raise NodeError(f"{group.name}: unknown inputs {sorted(set(given) - set(want))}, missing {sorted(set(want) - set(given))}")
    for k, v in given.items():
        kind = want[k].socket_type
        v = int(v) if kind == "NodeSocketInt" else bool(v) if kind == "NodeSocketBool" else float(v) if kind == "NodeSocketFloat" else v
        if hasattr(mod, "properties"):      # Blender 5.2 and later
            getattr(mod.properties.inputs, want[k].identifier).value = v
        else:                               # up to 5.1: silent about a wrong type
            mod[want[k].identifier] = v


def warnings(obj):
    """What the node editor would show in yellow or red; a script never sees it otherwise."""
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return [f"{obj.name}: {m.node_group.name}: {w.message}" for m in ev.modifiers if m.type == "NODES" and m.node_group for w in m.node_warnings]
