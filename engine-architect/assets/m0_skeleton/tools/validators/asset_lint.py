#!/usr/bin/env python3
"""Asset linter for assets/raw/ and generated content (stdlib only, Python >= 3.9).

Checks every file under the given paths against the engine's content conventions
(+Y up, right-handed, 1 unit = 1 m, MikkTSpace tangents, normal maps +Y_opengl, <= 4 bone
influences, explicit sRGB vs linear colour space):

  .glb/.gltf   asset.version 2.0; accessor ranges inside their buffer views; POSITION min/max
               present and true; unit-scale sanity (extent > 1e4 m or < 1e-3 m warns); +Y-up
               heuristic; unit-length NORMAL; TANGENT present (w = +/-1) when a normalTexture is
               used; JOINTS_0/WEIGHTS_0 sums to 1 +/- 1e-3, <= 4 influences, joint indices in range,
               bone count <= --max-bones; index bounds; degenerate triangles; non-manifold edges
               (edge shared by > 2 triangles); animation sampler times; referenced images exist.
  .png         chunk CRCs, IHDR; sidecar <file>.meta.json {color_space, usage, normal_y}; usage ->
               colour space (base_color/emissive/ui = srgb, data maps = linear); sRGB/gAMA/iCCP
               chunks must agree with the sidecar; dimensions multiple of 4 (block compression),
               non-power-of-two warns.
  .wav         RIFF/WAVE, PCM 16/24-bit or float32, 44100/48000 Hz, 1-2 channels, consistent sizes.
  .ttf/.otf    font magic.
  *.openpbr.json  OpenPBR parameter names and ranges.
  .mtlx        well-formed XML, <materialx version="1.39">.

Every diagnostic is {file, rule, severity, message, fix_hint}; fix_hint tells a content provider
exactly how to re-export. Usage:
  asset_lint.py PATH... [--json] [--max-bones N]
  asset_lint.py --selftest
Exit codes: 0 no errors (warnings allowed), 1 at least one error, 2 usage error.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

GLTF_HINT = ("Re-export as glTF 2.0 binary (.glb): +Y up, right-handed, 1 unit = 1 metre (apply scale "
             "before export), normals exported, tangents generated with MikkTSpace, at most 4 bone "
             "influences per vertex with weights normalised to sum 1.")
PNG_HINT = ("Re-export as 8-bit PNG with a sidecar <file>.png.meta.json: {\"color_space\": \"srgb\"|\"linear\", "
            "\"usage\": \"<usage>\", \"normal_y\": \"+Y_opengl\"} ; colour textures (base_color, emissive, ui) in sRGB, "
            "data maps (normal, orm, roughness, metallic, occlusion, height, mask) linear with no sRGB/iCCP chunk; "
            "dimensions a multiple of 4, preferably a power of two.")
WAV_HINT = "Re-export as RIFF/WAVE PCM 16-bit (or 24-bit / float32), 48000 Hz (or 44100 Hz), mono or stereo."

USAGES = {"base_color", "emissive", "normal", "orm", "roughness", "metallic", "occlusion", "height", "mask", "ui"}
SRGB_USAGES = {"base_color", "emissive", "ui"}

COMPONENT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
NORM_DIV = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}

# OpenPBR Surface parameters known to this linter with their allowed ranges. Kinds: f = float,
# c = colour3 in [0,1], v = vector3 (no range), b = bool. Unknown names warn instead of erroring
# because the specification can add parameters; pin the version you author against.
INF = float("inf")
OPENPBR = {
    "base_weight": ("f", 0, 1), "base_color": ("c", 0, 1), "base_metalness": ("f", 0, 1),
    "base_diffuse_roughness": ("f", 0, 1),
    "specular_weight": ("f", 0, INF), "specular_color": ("c", 0, 1), "specular_roughness": ("f", 0, 1),
    "specular_roughness_anisotropy": ("f", 0, 1), "specular_ior": ("f", 1, INF),
    "transmission_weight": ("f", 0, 1), "transmission_color": ("c", 0, 1), "transmission_depth": ("f", 0, INF),
    "transmission_scatter": ("c", 0, 1), "transmission_scatter_anisotropy": ("f", -1, 1),
    "transmission_dispersion_scale": ("f", 0, 1), "transmission_dispersion_abbe_number": ("f", 0, INF),
    "subsurface_weight": ("f", 0, 1), "subsurface_color": ("c", 0, 1), "subsurface_radius": ("f", 0, INF),
    "subsurface_radius_scale": ("c", 0, 1), "subsurface_scatter_anisotropy": ("f", -1, 1),
    "fuzz_weight": ("f", 0, 1), "fuzz_color": ("c", 0, 1), "fuzz_roughness": ("f", 0, 1),
    "coat_weight": ("f", 0, 1), "coat_color": ("c", 0, 1), "coat_roughness": ("f", 0, 1),
    "coat_roughness_anisotropy": ("f", 0, 1), "coat_ior": ("f", 1, INF), "coat_darkening": ("f", 0, 1),
    "thin_film_weight": ("f", 0, 1), "thin_film_thickness": ("f", 0, INF), "thin_film_ior": ("f", 1, INF),
    "emission_luminance": ("f", 0, INF), "emission_color": ("c", 0, 1),
    "geometry_opacity": ("f", 0, 1), "geometry_thin_walled": ("b", 0, 1), "geometry_normal": ("v", 0, 0),
    "geometry_tangent": ("v", 0, 0), "geometry_coat_normal": ("v", 0, 0), "geometry_coat_tangent": ("v", 0, 0),
}


class Report:
    def __init__(self) -> None:
        self.diags: list[dict] = []
        self.files_checked = 0
        self.files_skipped = 0

    def add(self, file: Path | str, rule: str, severity: str, message: str, fix_hint: str) -> None:
        self.diags.append({"file": str(file), "rule": rule, "severity": severity, "message": message,
                           "fix_hint": fix_hint})

    def error(self, file, rule, message, fix_hint) -> None:
        self.add(file, rule, "error", message, fix_hint)

    def warn(self, file, rule, message, fix_hint) -> None:
        self.add(file, rule, "warning", message, fix_hint)

    @property
    def errors(self) -> int:
        return sum(1 for d in self.diags if d["severity"] == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for d in self.diags if d["severity"] == "warning")


class GltfError(Exception):
    def __init__(self, rule: str, message: str) -> None:
        super().__init__(message)
        self.rule = rule


# ---------------------------------------------------------------------------------------- glTF

def load_gltf(path: Path) -> tuple[dict, list[bytes]]:
    data = path.read_bytes()
    bin_chunk = None
    if path.suffix.lower() == ".glb":
        if len(data) < 20:
            raise GltfError("gltf.container", "file too small for a GLB header")
        magic, version, length = struct.unpack_from("<III", data, 0)
        if magic != 0x46546C67:
            raise GltfError("gltf.container", "missing 'glTF' magic")
        if version != 2:
            raise GltfError("gltf.version", f"GLB container version {version}, expected 2")
        if length != len(data):
            raise GltfError("gltf.container", f"GLB header length {length} != file size {len(data)}")
        offset = 12
        doc = None
        while offset + 8 <= len(data):
            clen, ctype = struct.unpack_from("<II", data, offset)
            body = data[offset + 8: offset + 8 + clen]
            if len(body) != clen:
                raise GltfError("gltf.container", "chunk extends past end of file")
            if ctype == 0x4E4F534A:
                doc = json.loads(body.decode("utf-8"))
            elif ctype == 0x004E4942:
                bin_chunk = body
            offset += 8 + clen
        if doc is None:
            raise GltfError("gltf.container", "GLB has no JSON chunk")
    else:
        doc = json.loads(data.decode("utf-8"))
    buffers = []
    for i, b in enumerate(doc.get("buffers", [])):
        uri = b.get("uri")
        if uri is None:
            if bin_chunk is None:
                raise GltfError("gltf.container", f"buffer {i} has no uri and there is no GLB BIN chunk")
            buf = bin_chunk
        elif uri.startswith("data:"):
            buf = base64.b64decode(uri.split(",", 1)[1])
        else:
            ext = path.parent / uri
            if not ext.is_file():
                raise GltfError("gltf.buffer_missing", f"buffer {i} references missing file {uri}")
            buf = ext.read_bytes()
        if len(buf) < b.get("byteLength", 0):
            raise GltfError("gltf.accessor_bounds", f"buffer {i} shorter than its byteLength")
        buffers.append(buf)
    return doc, buffers


def read_accessor(doc: dict, buffers: list[bytes], index: int) -> list[tuple]:
    accessors = doc.get("accessors", [])
    if not 0 <= index < len(accessors):
        raise GltfError("gltf.accessor_bounds", f"accessor index {index} out of range")
    acc = accessors[index]
    ctype = acc.get("componentType")
    if ctype not in COMPONENT or acc.get("type") not in NCOMP:
        raise GltfError("gltf.accessor_bounds", f"accessor {index} has invalid componentType/type")
    fmt, size = COMPONENT[ctype]
    n = NCOMP[acc["type"]]
    count = acc.get("count", 0)
    elem = size * n
    if "bufferView" not in acc:
        return [tuple([0] * n) for _ in range(count)]
    views = doc.get("bufferViews", [])
    if not 0 <= acc["bufferView"] < len(views):
        raise GltfError("gltf.accessor_bounds", f"accessor {index} bufferView out of range")
    view = views[acc["bufferView"]]
    buf_index = view.get("buffer", 0)
    if not 0 <= buf_index < len(buffers):
        raise GltfError("gltf.accessor_bounds", f"bufferView {acc['bufferView']} references missing buffer")
    buf = buffers[buf_index]
    view_off = view.get("byteOffset", 0)
    view_len = view["byteLength"]
    if view_off + view_len > len(buf):
        raise GltfError("gltf.accessor_bounds", f"bufferView {acc['bufferView']} exceeds its buffer")
    stride = view.get("byteStride", elem)
    start = view_off + acc.get("byteOffset", 0)
    if count > 0 and acc.get("byteOffset", 0) + stride * (count - 1) + elem > view_len:
        raise GltfError("gltf.accessor_bounds",
                        f"accessor {index} reads past the end of bufferView {acc['bufferView']}")
    unpack = struct.Struct("<" + fmt * n).unpack_from
    out = []
    norm = acc.get("normalized", False) and ctype in NORM_DIV
    for i in range(count):
        v = unpack(buf, start + i * stride)
        if norm:
            v = tuple(max(c / NORM_DIV[ctype], -1.0) for c in v)
        out.append(v)
    return out


def lint_gltf(path: Path, rep: Report, max_bones: int) -> None:
    try:
        doc, buffers = load_gltf(path)
    except GltfError as exc:
        rep.error(path, exc.rule, str(exc), GLTF_HINT)
        return
    except (ValueError, UnicodeDecodeError, struct.error) as exc:
        rep.error(path, "gltf.container", f"cannot parse: {exc}", GLTF_HINT)
        return
    version = doc.get("asset", {}).get("version")
    if version != "2.0":
        rep.error(path, "gltf.version", f"asset.version is {version!r}, expected '2.0'", GLTF_HINT)
        return
    for i, img in enumerate(doc.get("images", [])):
        uri = img.get("uri")
        if uri and not uri.startswith("data:") and not (path.parent / uri).is_file():
            rep.error(path, "gltf.image_missing", f"image {i} references missing file {uri}",
                      "Ship every referenced image next to the .gltf, or embed images in a .glb.")
    try:
        lint_gltf_meshes(path, doc, buffers, rep, max_bones)
        lint_gltf_skins_and_animations(path, doc, buffers, rep, max_bones)
    except GltfError as exc:
        rep.error(path, exc.rule, str(exc), GLTF_HINT)


def lint_gltf_meshes(path: Path, doc: dict, buffers: list[bytes], rep: Report, max_bones: int) -> None:
    materials = doc.get("materials", [])
    skins = doc.get("skins", [])
    mesh_skin: dict[int, int] = {}
    for node in doc.get("nodes", []):
        if "mesh" in node and "skin" in node:
            mesh_skin[node["mesh"]] = node["skin"]
    checked_positions: set[int] = set()
    for mi, mesh in enumerate(doc.get("meshes", [])):
        for pi, prim in enumerate(mesh.get("primitives", [])):
            where = f"mesh {mi} ('{mesh.get('name', '')}') primitive {pi}"
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs:
                rep.error(path, "gltf.position_missing", f"{where}: no POSITION attribute", GLTF_HINT)
                continue
            pos_index = attrs["POSITION"]
            positions = read_accessor(doc, buffers, pos_index)
            if pos_index not in checked_positions:
                checked_positions.add(pos_index)
                check_positions(path, doc, pos_index, positions, where, rep)
            nverts = len(positions)
            for name, idx in attrs.items():
                if doc["accessors"][idx].get("count") != nverts:
                    rep.error(path, "gltf.accessor_bounds",
                              f"{where}: attribute {name} count differs from POSITION count", GLTF_HINT)
            if "NORMAL" in attrs:
                normals = read_accessor(doc, buffers, attrs["NORMAL"])
                bad = sum(1 for n in normals if abs(math.sqrt(sum(c * c for c in n[:3])) - 1.0) > 1e-3)
                if bad:
                    rep.error(path, "gltf.normal_length", f"{where}: {bad} NORMAL(s) not unit length (tolerance 1e-3)",
                              "Recompute and normalise vertex normals before export.")
            material = materials[prim["material"]] if "material" in prim and prim["material"] < len(materials) else {}
            if "normalTexture" in material and "TANGENT" not in attrs:
                rep.error(path, "gltf.tangent_missing",
                          f"{where}: material uses a normalTexture but the primitive has no TANGENT",
                          "Export tangents generated with MikkTSpace (glTF exporters: enable 'tangents').")
            if "TANGENT" in attrs:
                tangents = read_accessor(doc, buffers, attrs["TANGENT"])
                bad_w = sum(1 for t in tangents if len(t) != 4 or abs(abs(t[3]) - 1.0) > 1e-6)
                bad_len = sum(1 for t in tangents if abs(math.sqrt(sum(c * c for c in t[:3])) - 1.0) > 1e-3)
                if bad_w:
                    rep.error(path, "gltf.tangent_w", f"{where}: {bad_w} TANGENT w component(s) not +/-1",
                              "TANGENT is VEC4: xyz unit tangent, w = +1 or -1 (bitangent sign); regenerate with MikkTSpace.")
                if bad_len:
                    rep.error(path, "gltf.tangent_length", f"{where}: {bad_len} TANGENT xyz not unit length",
                              "Regenerate tangents with MikkTSpace and normalise.")
            check_skinning(path, doc, buffers, attrs, mesh_skin.get(mi), skins, where, rep, max_bones)
            mode = prim.get("mode", 4)
            if mode != 4:
                continue
            if "indices" in prim:
                indices = [v[0] for v in read_accessor(doc, buffers, prim["indices"])]
            else:
                indices = list(range(nverts))
            out_of_range = sum(1 for i in indices if i >= nverts)
            if out_of_range:
                rep.error(path, "gltf.index_bounds", f"{where}: {out_of_range} index(es) >= vertex count {nverts}",
                          GLTF_HINT)
                continue
            if len(indices) % 3:
                rep.error(path, "gltf.index_bounds", f"{where}: index count {len(indices)} not a multiple of 3",
                          "Export triangulated meshes (triangle lists).")
                continue
            check_topology(path, positions, indices, where, rep)


def check_positions(path: Path, doc: dict, index: int, positions: list[tuple], where: str, rep: Report) -> None:
    acc = doc["accessors"][index]
    if "min" not in acc or "max" not in acc:
        rep.error(path, "gltf.accessor_minmax", f"{where}: POSITION accessor lacks min/max (required by glTF 2.0)",
                  GLTF_HINT)
        return
    if not positions:
        return
    lo = [min(p[k] for p in positions) for k in range(3)]
    hi = [max(p[k] for p in positions) for k in range(3)]
    for k in range(3):
        tol = 1e-4 * max(1.0, abs(lo[k]), abs(hi[k]))
        if lo[k] < acc["min"][k] - tol or hi[k] > acc["max"][k] + tol:
            rep.error(path, "gltf.accessor_minmax", f"{where}: POSITION data outside declared min/max on axis {'xyz'[k]}",
                      "Recompute accessor min/max on export (most exporters do this automatically).")
            break
    ext = [hi[k] - lo[k] for k in range(3)]
    largest = max(ext)
    if largest > 1e4:
        rep.warn(path, "gltf.unit_scale", f"{where}: extent {largest:.4g} units; 1 unit = 1 m, so this is > 10 km",
                 "Apply object scale and export with 1 unit = 1 metre (centimetre exports are 100x too large).")
    elif largest < 1e-3:
        rep.warn(path, "gltf.unit_scale", f"{where}: extent {largest:.4g} units (< 1 mm)",
                 "Apply object scale and export with 1 unit = 1 metre.")
    if ext[2] > 2.0 * ext[1] and ext[2] > 2.0 * ext[0] and ext[2] > 1e-3:
        rep.warn(path, "gltf.up_axis",
                 f"{where}: tallest along Z ({ext[2]:.3g} m vs Y {ext[1]:.3g} m); content may be Z-up (heuristic)",
                 "Export with +Y up (glTF convention); convert Z-up scenes on export, not in the engine.")


def check_skinning(path, doc, buffers, attrs, skin_index, skins, where, rep, max_bones) -> None:
    has_j, has_w = "JOINTS_0" in attrs, "WEIGHTS_0" in attrs
    if has_j != has_w:
        rep.error(path, "gltf.skin_weights", f"{where}: JOINTS_0 and WEIGHTS_0 must appear together", GLTF_HINT)
        return
    if not has_j:
        return
    if "JOINTS_1" in attrs or "WEIGHTS_1" in attrs:
        extra = read_accessor(doc, buffers, attrs["WEIGHTS_1"]) if "WEIGHTS_1" in attrs else []
        if not extra or any(any(abs(c) > 0 for c in w) for w in extra):
            rep.error(path, "gltf.skin_influences", f"{where}: more than 4 bone influences per vertex",
                      "Limit influences to 4 per vertex on export and renormalise weights.")
    weights = read_accessor(doc, buffers, attrs["WEIGHTS_0"])
    bad = sum(1 for w in weights if abs(sum(w) - 1.0) > 1e-3)
    if bad:
        rep.error(path, "gltf.skin_weights", f"{where}: {bad} vertex weight set(s) do not sum to 1 +/- 1e-3",
                  "Normalise skin weights on export (sum of the 4 weights = 1).")
    if skin_index is None or skin_index >= len(skins):
        rep.error(path, "gltf.skin_joints", f"{where}: skinned attributes but no node binds this mesh to a skin",
                  "Export the armature/skin together with the mesh.")
        return
    njoints = len(skins[skin_index].get("joints", []))
    joints = read_accessor(doc, buffers, attrs["JOINTS_0"])
    bad_j = sum(1 for j, w in zip(joints, weights) if any(ji >= njoints and wi > 0 for ji, wi in zip(j, w)))
    if bad_j:
        rep.error(path, "gltf.skin_joints", f"{where}: {bad_j} vertex joint index(es) >= skin joint count {njoints}",
                  GLTF_HINT)


def check_topology(path: Path, positions: list[tuple], indices: list[int], where: str, rep: Report) -> None:
    degenerate = 0
    edges: dict[tuple[int, int], int] = {}
    for t in range(0, len(indices), 3):
        a, b, c = indices[t], indices[t + 1], indices[t + 2]
        pa, pb, pc = positions[a], positions[b], positions[c]
        u = [pb[k] - pa[k] for k in range(3)]
        v = [pc[k] - pa[k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        if a == b or b == c or a == c or sum(x * x for x in cross) < 1e-24:
            degenerate += 1
            continue
        for e in ((a, b), (b, c), (c, a)):
            key = (min(e), max(e))
            edges[key] = edges.get(key, 0) + 1
    if degenerate:
        rep.warn(path, "gltf.degenerate_triangles", f"{where}: {degenerate} degenerate (zero-area) triangle(s)",
                 "Remove zero-area faces (merge-by-distance / cleanup) before export.")
    nonmanifold = sum(1 for n in edges.values() if n > 2)
    if nonmanifold:
        rep.warn(path, "gltf.non_manifold", f"{where}: {nonmanifold} edge(s) shared by more than 2 triangles",
                 "Fix non-manifold geometry (an edge may border at most two faces) before export.")


def lint_gltf_skins_and_animations(path: Path, doc: dict, buffers: list[bytes], rep: Report, max_bones: int) -> None:
    for si, skin in enumerate(doc.get("skins", [])):
        joints = skin.get("joints", [])
        if len(joints) > max_bones:
            rep.error(path, "gltf.bone_count", f"skin {si}: {len(joints)} joints exceeds the budget of {max_bones}",
                      f"Reduce the skeleton to at most {max_bones} joints (remove helper/twist bones not needed at runtime).")
        if "inverseBindMatrices" in skin:
            ibm = read_accessor(doc, buffers, skin["inverseBindMatrices"])
            if len(ibm) != len(joints):
                rep.error(path, "gltf.skin_joints", f"skin {si}: {len(ibm)} inverse bind matrices for {len(joints)} joints",
                          GLTF_HINT)
    for ai, anim in enumerate(doc.get("animations", [])):
        for si, sampler in enumerate(anim.get("samplers", [])):
            acc = doc["accessors"][sampler["input"]]
            if "min" not in acc or "max" not in acc:
                rep.error(path, "gltf.animation", f"animation {ai} sampler {si}: input accessor lacks min/max",
                          "Animation input (time) accessors require min/max in glTF 2.0; re-export.")
            times = [v[0] for v in read_accessor(doc, buffers, sampler["input"])]
            if any(t1 <= t0 for t0, t1 in zip(times, times[1:])) or any(t < 0 for t in times):
                rep.error(path, "gltf.animation", f"animation {ai} sampler {si}: keyframe times not strictly increasing",
                          "Bake animation with strictly increasing, non-negative key times.")


# ----------------------------------------------------------------------------------------- PNG

def parse_png(data: bytes) -> tuple[dict, list[str]]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("missing PNG signature")
    pos, chunks, ihdr = 8, [], None
    while pos + 8 <= len(data):
        length, ctype = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8: pos + 8 + length]
        if len(body) != length or pos + 12 + length > len(data):
            raise ValueError(f"chunk {ctype!r} truncated")
        crc = struct.unpack_from(">I", data, pos + 8 + length)[0]
        if zlib.crc32(ctype + body) & 0xFFFFFFFF != crc:
            raise ValueError(f"chunk {ctype.decode('latin-1')} CRC mismatch")
        name = ctype.decode("latin-1")
        if not chunks and name != "IHDR":
            raise ValueError("first chunk is not IHDR")
        if name == "IHDR":
            w, h, depth, color, _c, _f, _i = struct.unpack(">IIBBBBB", body)
            ihdr = {"width": w, "height": h, "bit_depth": depth, "color_type": color}
        elif name == "gAMA":
            ihdr["gamma"] = struct.unpack(">I", body)[0] / 100000.0
        chunks.append(name)
        pos += 12 + length
        if name == "IEND":
            break
    if ihdr is None or "IEND" not in chunks:
        raise ValueError("missing IHDR or IEND")
    return ihdr, chunks


def lint_png(path: Path, rep: Report) -> None:
    try:
        ihdr, chunks = parse_png(path.read_bytes())
    except (ValueError, struct.error) as exc:
        rep.error(path, "png.format", f"invalid PNG: {exc}", PNG_HINT)
        return
    w, h, depth, color = ihdr["width"], ihdr["height"], ihdr["bit_depth"], ihdr["color_type"]
    valid_depths = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}
    if w == 0 or h == 0 or color not in valid_depths or depth not in valid_depths[color]:
        rep.error(path, "png.format", f"invalid IHDR (w={w} h={h} depth={depth} colour type={color})", PNG_HINT)
        return
    sidecar = path.with_name(path.name + ".meta.json")
    if not sidecar.is_file():
        rep.error(path, "png.sidecar", f"missing sidecar {sidecar.name}", PNG_HINT)
        return
    try:
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        rep.error(path, "png.sidecar", f"sidecar is not valid JSON: {exc}", PNG_HINT)
        return
    cs, usage = meta.get("color_space"), meta.get("usage")
    if cs not in ("srgb", "linear") or usage not in USAGES:
        rep.error(path, "png.sidecar", f"sidecar needs color_space in srgb|linear and usage in {sorted(USAGES)}",
                  PNG_HINT)
        return
    expected = "srgb" if usage in SRGB_USAGES else "linear"
    if cs != expected:
        rep.error(path, "png.color_space", f"usage '{usage}' must be {expected}, sidecar says {cs}",
                  f"Set color_space to {expected}: colour textures are sRGB-encoded, data maps are linear values.")
    if cs == "linear" and ("sRGB" in chunks or "iCCP" in chunks):
        rep.error(path, "png.color_space", "linear texture carries an sRGB/iCCP chunk; loaders would decode it as sRGB",
                  "Export data maps without colour management (no sRGB chunk, no embedded ICC profile).")
    gamma = ihdr.get("gamma")
    if gamma is not None:
        if cs == "linear" and abs(gamma - 1.0) > 0.01:
            rep.error(path, "png.color_space", f"linear texture has gAMA {gamma:.5f} (sRGB-like)",
                      "Remove the gAMA chunk or write gamma 1.0 for linear data.")
        if cs == "srgb" and abs(gamma - 1.0) <= 0.01:
            rep.error(path, "png.color_space", "sRGB texture declares linear gamma (gAMA 1.0)",
                      "Remove the gAMA chunk or write an sRGB chunk for colour textures.")
    if usage == "normal":
        ny = meta.get("normal_y")
        if ny not in ("+Y_opengl", "-Y_directx"):
            rep.error(path, "png.normal_y", "normal map sidecar needs normal_y: +Y_opengl or -Y_directx",
                      "Declare the green-channel convention; +Y_opengl is canonical (-Y_directx is flipped at cook).")
        elif ny == "-Y_directx":
            rep.warn(path, "png.normal_y", "normal map is -Y_directx; the cooker flips green to +Y_opengl",
                     "Prefer exporting +Y_opengl normal maps to avoid the conversion.")
    if w % 4 or h % 4:
        sev = rep.warn if usage == "ui" else rep.error
        sev(path, "png.block_compression", f"{w}x{h} is not a multiple of 4 (BC7/ASTC need 4x4 blocks)",
            "Resize or pad the texture to a multiple of 4 in both dimensions.")
    if w & (w - 1) or h & (h - 1):
        rep.warn(path, "png.pot", f"{w}x{h} is not a power of two (full mip chains need power-of-two sizes)",
                 "Prefer power-of-two dimensions (e.g. 512, 1024, 2048).")


# ----------------------------------------------------------------------------------------- WAV

def lint_wav(path: Path, rep: Report) -> None:
    data = path.read_bytes()
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        rep.error(path, "wav.format", "not a RIFF/WAVE file", WAV_HINT)
        return
    riff_size = struct.unpack_from("<I", data, 4)[0]
    if riff_size + 8 != len(data):
        rep.error(path, "wav.chunk_size", f"RIFF size {riff_size} + 8 != file size {len(data)}", WAV_HINT)
    pos, fmt, data_size = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        if pos + 8 + size > len(data):
            rep.error(path, "wav.chunk_size", f"chunk {cid!r} extends past end of file", WAV_HINT)
            return
        body = data[pos + 8: pos + 8 + size]
        if cid == b"fmt ":
            if size < 16:
                rep.error(path, "wav.format", "fmt chunk shorter than 16 bytes", WAV_HINT)
                return
            fmt = struct.unpack_from("<HHIIHH", body, 0)
            if fmt[0] == 0xFFFE and size >= 40:
                fmt = (struct.unpack_from("<H", body, 24)[0],) + fmt[1:]
        elif cid == b"data":
            data_size = size
        pos += 8 + size + (size & 1)
    if fmt is None or data_size is None:
        rep.error(path, "wav.format", "missing fmt or data chunk", WAV_HINT)
        return
    tag, channels, rate, byte_rate, block_align, bits = fmt
    if not ((tag == 1 and bits in (16, 24)) or (tag == 3 and bits == 32)):
        rep.error(path, "wav.format", f"format tag {tag} with {bits} bits; need PCM 16/24 or float32", WAV_HINT)
    if rate not in (44100, 48000):
        rep.error(path, "wav.sample_rate", f"sample rate {rate} Hz; need 44100 or 48000", WAV_HINT)
    if channels not in (1, 2):
        rep.error(path, "wav.channels", f"{channels} channels; need 1 or 2", WAV_HINT)
    if block_align != channels * bits // 8 or byte_rate != rate * block_align:
        rep.error(path, "wav.chunk_size", "block_align/byte_rate inconsistent with channels, bits and rate", WAV_HINT)
    elif block_align and data_size % block_align:
        rep.error(path, "wav.chunk_size", f"data size {data_size} not a multiple of block_align {block_align}", WAV_HINT)


# --------------------------------------------------------------------------- fonts, materials

def lint_font(path: Path, rep: Report) -> None:
    head = path.read_bytes()[:4]
    if head not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"):
        rep.error(path, "font.magic", f"unrecognised font magic {head!r}",
                  "Provide a TrueType (.ttf) or OpenType (.otf) font file, not a renamed archive or webfont.")


def lint_openpbr(path: Path, rep: Report) -> None:
    hint = "Author OpenPBR Surface parameters by their spec names with in-range values (colours in [0,1])."
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        rep.error(path, "openpbr.json", f"invalid JSON: {exc}", hint)
        return
    params = doc.get("parameters") if isinstance(doc, dict) else None
    if not isinstance(params, dict):
        rep.error(path, "openpbr.json", "expected an object with a 'parameters' object", hint)
        return
    for name, value in params.items():
        if name not in OPENPBR:
            rep.warn(path, "openpbr.param", f"unknown OpenPBR parameter '{name}'", hint)
            continue
        kind, lo, hi = OPENPBR[name]
        if kind == "b":
            if not isinstance(value, bool):
                rep.error(path, "openpbr.range", f"{name} must be a boolean", hint)
        elif kind in ("c", "v"):
            if not (isinstance(value, list) and len(value) == 3 and all(isinstance(c, (int, float)) for c in value)):
                rep.error(path, "openpbr.range", f"{name} must be a list of 3 numbers", hint)
            elif kind == "c" and any(not lo <= c <= hi for c in value):
                rep.error(path, "openpbr.range", f"{name} components must be in [{lo}, {hi}]", hint)
        elif not isinstance(value, (int, float)) or isinstance(value, bool) or not lo <= value <= hi:
            rep.error(path, "openpbr.range", f"{name}={value!r} outside [{lo}, {hi}]", hint)


def lint_mtlx(path: Path, rep: Report) -> None:
    hint = "Export MaterialX 1.39 (<materialx version=\"1.39\">) as well-formed XML."
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        rep.error(path, "mtlx.xml", f"malformed XML: {exc}", hint)
        return
    if root.tag != "materialx":
        rep.error(path, "mtlx.xml", f"root element is <{root.tag}>, expected <materialx>", hint)
    elif root.get("version") != "1.39":
        rep.error(path, "mtlx.version", f"MaterialX version {root.get('version')!r}, expected '1.39'", hint)


# ------------------------------------------------------------------------------------ driver

def lint_file(path: Path, rep: Report, max_bones: int) -> None:
    name = path.name.lower()
    if name.endswith((".glb", ".gltf")):
        lint_gltf(path, rep, max_bones)
    elif name.endswith(".png"):
        lint_png(path, rep)
    elif name.endswith(".wav"):
        lint_wav(path, rep)
    elif name.endswith((".ttf", ".otf")):
        lint_font(path, rep)
    elif name.endswith(".openpbr.json"):
        lint_openpbr(path, rep)
    elif name.endswith(".mtlx"):
        lint_mtlx(path, rep)
    else:
        rep.files_skipped += 1
        return
    rep.files_checked += 1


def lint_paths(paths: list[str], max_bones: int) -> Report:
    rep = Report()
    missing = 0
    for p in paths:
        path = Path(p)
        if not path.exists():
            missing += 1
            rep.warn(path, "lint.path_missing", "path does not exist (nothing to lint there)",
                     "Create the directory or drop it from the command line.")
            continue
        files = sorted(f for f in path.rglob("*") if f.is_file()) if path.is_dir() else [path]
        for f in files:
            lint_file(f, rep, max_bones)
    if paths and missing == len(paths):
        rep.error("", "lint.path_missing", "none of the given paths exist", "Pass assets/raw and/or build/procedural.")
    return rep


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Lint engine content (glTF, PNG, WAV, fonts, OpenPBR, MaterialX)")
    ap.add_argument("paths", nargs="*", help="files or directories")
    ap.add_argument("--json", action="store_true", help="print a JSON report")
    ap.add_argument("--max-bones", type=int, default=256, help="joint budget per skin (default 256)")
    ap.add_argument("--selftest", action="store_true", help="run the built-in self test")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.paths:
        ap.print_usage(sys.stderr)
        return 2
    rep = lint_paths(args.paths, args.max_bones)
    if args.json:
        print(json.dumps({"files_checked": rep.files_checked, "files_skipped": rep.files_skipped,
                          "errors": rep.errors, "warnings": rep.warnings, "diagnostics": rep.diags}, indent=2))
    else:
        for d in rep.diags:
            print(f"{d['severity']}: {d['file']}: [{d['rule']}] {d['message']}\n    fix: {d['fix_hint']}")
        print(f"asset_lint: {rep.files_checked} file(s) checked, {rep.errors} error(s), {rep.warnings} warning(s)")
    return 1 if rep.errors else 0


# ----------------------------------------------------------------------------------- selftest

def _png(width: int, height: int, color_type: int = 2, extra: list[tuple[bytes, bytes]] | None = None) -> bytes:
    channels = {0: 1, 2: 3, 6: 4}[color_type]
    raw = b"".join(b"\x00" + bytes(width * channels) for _ in range(height))

    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0))
    for t, body in extra or []:
        out += chunk(t, body)
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _wav(rate: int = 48000, channels: int = 1, bits: int = 16, tag: int = 1, frames: int = 10) -> bytes:
    block = channels * bits // 8
    data = bytes(frames * block)
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * block, block, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _gltf(positions, normals=None, indices=None, material=None, tangents=None, weights=None, joints=None,
          version="2.0", skin_joints=0) -> dict:
    blob = b""
    accessors, views = [], []

    def add(values, comp, typ, fmt, with_minmax=False):
        nonlocal blob
        off = len(blob)
        flat = [c for v in values for c in (v if isinstance(v, (list, tuple)) else [v])]
        blob += struct.pack("<" + fmt * len(flat), *flat)
        while len(blob) % 4:
            blob += b"\x00"
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(blob) - off})
        acc = {"bufferView": len(views) - 1, "componentType": comp, "count": len(values), "type": typ}
        if with_minmax:
            acc["min"] = [min(v[k] for v in values) for k in range(3)]
            acc["max"] = [max(v[k] for v in values) for k in range(3)]
        accessors.append(acc)
        return len(accessors) - 1

    attrs = {"POSITION": add(positions, 5126, "VEC3", "f", True)}
    if normals:
        attrs["NORMAL"] = add(normals, 5126, "VEC3", "f")
    if tangents:
        attrs["TANGENT"] = add(tangents, 5126, "VEC4", "f")
    if weights:
        attrs["WEIGHTS_0"] = add(weights, 5126, "VEC4", "f")
        attrs["JOINTS_0"] = add(joints, 5121, "VEC4", "B")
    prim = {"attributes": attrs}
    if indices:
        prim["indices"] = add(indices, 5125, "SCALAR", "I")
    doc = {"asset": {"version": version}, "meshes": [{"primitives": [prim]}], "accessors": accessors,
           "bufferViews": views, "buffers": [{"byteLength": len(blob),
                                              "uri": "data:application/octet-stream;base64,"
                                                     + base64.b64encode(blob).decode()}],
           "nodes": [{"mesh": 0}]}
    if material is not None:
        doc["materials"] = [material]
        prim["material"] = 0
    if skin_joints:
        doc["nodes"] = [{"mesh": 0, "skin": 0}] + [{"name": f"j{i}"} for i in range(skin_joints)]
        doc["skins"] = [{"joints": list(range(1, skin_joints + 1))}]
    return doc


def selftest() -> int:
    tri = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    up = [(0.0, 0.0, 1.0)] * 3
    cases: list[tuple[str, object, set[str]]] = [
        ("good.gltf", _gltf(tri, up, [0, 1, 2]), set()),
        ("old.gltf", _gltf(tri, version="1.0"), {"gltf.version"}),
        ("normals.gltf", _gltf(tri, [(0.0, 0.0, 2.0)] * 3), {"gltf.normal_length"}),
        ("tangent_missing.gltf", _gltf(tri, up, material={"normalTexture": {"index": 0}}), {"gltf.tangent_missing"}),
        ("tangent_w.gltf", _gltf(tri, up, material={"normalTexture": {"index": 0}},
                                 tangents=[(1.0, 0.0, 0.0, 0.5)] * 3), {"gltf.tangent_w"}),
        ("indices.gltf", _gltf(tri, up, [0, 1, 7]), {"gltf.index_bounds"}),
        ("degenerate.gltf", _gltf(tri, up, [0, 1, 2, 0, 0, 1]), {"gltf.degenerate_triangles"}),
        ("nonmanifold.gltf", _gltf(tri + [(0.0, -1.0, 0.0), (1.0, 1.0, 1.0)], [(0.0, 0.0, 1.0)] * 5,
                                   [0, 1, 2, 0, 1, 3, 1, 0, 4]), {"gltf.non_manifold"}),
        ("huge.gltf", _gltf([(0.0, 0.0, 0.0), (20000.0, 0.0, 0.0), (0.0, 1.0, 0.0)]), {"gltf.unit_scale"}),
        ("zup.gltf", _gltf([(0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 1.8)]), {"gltf.up_axis"}),
        ("weights.gltf", _gltf(tri, weights=[(0.5, 0.4, 0.0, 0.0)] * 3, joints=[(0, 1, 0, 0)] * 3, skin_joints=2),
         {"gltf.skin_weights"}),
        ("joints.gltf", _gltf(tri, weights=[(1.0, 0.0, 0.0, 0.0)] * 3, joints=[(5, 0, 0, 0)] * 3, skin_joints=2),
         {"gltf.skin_joints"}),
        ("bones.gltf", _gltf(tri, weights=[(1.0, 0.0, 0.0, 0.0)] * 3, joints=[(0, 0, 0, 0)] * 3, skin_joints=300),
         {"gltf.bone_count"}),
        ("good_normal.png", _png(8, 8), set()),
        ("srgb_normal.png", _png(8, 8, extra=[(b"sRGB", b"\x00")]), {"png.color_space"}),
        ("odd.png", _png(6, 6), {"png.block_compression"}),
        ("npot.png", _png(12, 8), set()),
        ("nometa.png", _png(8, 8), {"png.sidecar"}),
        ("albedo_linear.png", _png(8, 8), {"png.color_space"}),
        ("normal_noy.png", _png(8, 8), {"png.normal_y"}),
        ("good.wav", _wav(), set()),
        ("rate.wav", _wav(rate=22050), {"wav.sample_rate"}),
        ("bits.wav", _wav(bits=8), {"wav.format"}),
        ("channels.wav", _wav(channels=6), {"wav.channels"}),
        ("truncated.wav", _wav()[:-4], {"wav.chunk_size"}),
        ("font.ttf", b"\x00\x01\x00\x00" + bytes(16), set()),
        ("font.otf", b"PK\x03\x04", {"font.magic"}),
        ("good.openpbr.json", {"parameters": {"base_color": [0.8, 0.1, 0.1], "specular_ior": 1.5}}, set()),
        ("bad.openpbr.json", {"parameters": {"base_metalness": 1.5}}, {"openpbr.range"}),
        ("good.mtlx", '<?xml version="1.0"?><materialx version="1.39"></materialx>', set()),
        ("old.mtlx", '<?xml version="1.0"?><materialx version="1.38"></materialx>', {"mtlx.version"}),
        ("broken.mtlx", "<materialx", {"mtlx.xml"}),
    ]
    sidecars = {
        "good_normal.png": {"color_space": "linear", "usage": "normal", "normal_y": "+Y_opengl"},
        "srgb_normal.png": {"color_space": "linear", "usage": "normal", "normal_y": "+Y_opengl"},
        "odd.png": {"color_space": "srgb", "usage": "base_color"},
        "npot.png": {"color_space": "srgb", "usage": "base_color"},
        "albedo_linear.png": {"color_space": "linear", "usage": "base_color"},
        "normal_noy.png": {"color_space": "linear", "usage": "normal"},
    }
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, content, expected in cases:
            case_dir = Path(tmp) / name.replace(".", "_")
            case_dir.mkdir()
            f = case_dir / name
            if isinstance(content, dict):
                f.write_text(json.dumps(content), encoding="utf-8")
            elif isinstance(content, str):
                f.write_text(content, encoding="utf-8")
            else:
                f.write_bytes(content)
            if name in sidecars:
                (case_dir / (name + ".meta.json")).write_text(json.dumps(sidecars[name]), encoding="utf-8")
            rep = lint_paths([str(case_dir)], 256)
            errors = {d["rule"] for d in rep.diags if d["severity"] == "error"}
            warnings = {d["rule"] for d in rep.diags if d["severity"] == "warning"}
            got = errors | warnings
            if not expected and errors:
                failures.append(f"{name}: expected no errors, got {sorted(errors)}")
            if not expected <= got:
                failures.append(f"{name}: expected {sorted(expected)}, got {sorted(got)}")
            if any(not d["fix_hint"] for d in rep.diags):
                failures.append(f"{name}: diagnostic without fix_hint")
        if lint_paths([str(Path(tmp) / "nope")], 256).errors != 1:
            failures.append("all-missing paths must be an error")
    if failures:
        for f in failures:
            print(f"SELFTEST FAIL: {f}", file=sys.stderr)
        return 1
    print(f"asset_lint selftest: ok ({len(cases)} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
