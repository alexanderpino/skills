#!/usr/bin/env python3
"""Asset linter for assets/raw/ and generated content (stdlib only, Python >= 3.9).

Implements the AL001-AL019 table of the assets-providers-and-cooker blueprint (AL018, the git
boundary check, is the builder's) against the engine's content conventions (+Y up, right-handed,
1 unit = 1 m, MikkTSpace tangents, normal maps +Y_opengl, <= 4 bone influences unless a brief says 8,
explicit sRGB vs linear colour space):

  .glb/.gltf   AL000 container/accessor validity, POSITION min/max, animation times, images exist;
               AL001 extent outside [0.01, 1000] m warns (--expected-size S: error outside [S/10, 10 S]);
               AL002 Z-up heuristic (warn); AL003 unit NORMAL, TANGENT w = +/-1, unit xyz, |n.t| <= 1e-3,
               TANGENT required with a normalTexture; AL006 weights >= 0, finite, |sum - 1| <= 1e-3 (float)
               or k/(2 qmax) (normalised u8/u16, k components); AL007 influences (w > 0 over WEIGHTS_0/1)
               <= max_influences; AL008 joint indices < skin joints, joints <= max_bones; AL009 every
               position-welded edge in <= 2 triangles, every directed edge once (consistent winding),
               --watertight: every edge exactly 2; AL010 no zero-area or index-degenerate triangle, no
               empty triangle primitive; AL013 triangles <= max_triangles, <= 8 materials per mesh;
               AL015 placeholder names (warn); AL016 every float attribute finite.
  .png         AL000 chunk CRCs/IHDR; AL011 sidecar <file>.png.meta.json {color_space, usage, normal_y}:
               colour space = the brief's color_spaces[usage] (else base_color/emissive/ui srgb, data
               maps linear); sRGB/iCCP/gAMA chunks must not contradict it; AL004 normal maps decode to
               unit vectors (>= 99% of texels | |2c-1| - 1 | <= 0.1, mean z > 0); AL005 normal_y declared
               (and equal to the brief's); AL012 non-zero size, multiple of 4, side <= 4096, equal to the
               brief's resolution, non-power-of-two warns.
  .wav         AL014 RIFF/WAVE, PCM 16/24-bit or float32, 44100/48000 Hz, 1-2 channels, consistent sizes.
  .ttf/.otf    AL000 font magic.
  *.openpbr.json  AL016/AL017 OpenPBR parameter names (unknown warns), finite values and ranges.
  *.atlas.json    AL019 {image, width, height, frames|glyphs}: rects inside the image, no overlap,
               every frame has a pivot in [0, 1]^2.
  .mtlx        AL000 well-formed XML, <materialx version="1.39">.
  .exr         AL000 OpenEXR 2 header (required attributes, channels, data window; heightfield briefs: one
               HALF/FLOAT channel); AL012 side and resolution as for PNG.
  .md/.txt/*.formula.json  AL000 pbr_math reference formulas: non-empty UTF-8 (JSON parses).

Briefs: with --briefs DIR (default: .engine/briefs when it exists), a file whose repository path is a
brief's target_path is linted with that brief's budgets (max_triangles, max_bones, max_influences,
resolution), color_spaces and conventions.normal_map_y. A file named explicitly that no linter
handles is an error (a brief target must use a linted suffix).

Every diagnostic is {file, rule, al, severity, message, fix_hint}; fix_hint tells a content provider
exactly how to re-export. Usage:
  asset_lint.py PATH... [--json] [--briefs DIR] [--max-bones N] [--max-influences 4|8]
                [--max-triangles N] [--max-texture-side N] [--resolution W H] [--expected-size M]
                [--watertight]
  asset_lint.py --selftest
Exit codes: 0 no errors (warnings allowed), 1 at least one error, 2 usage error.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import re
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


# Diagnostic rule -> row of the blueprint's asset_lint table; anything unlisted is AL000 (file validity).
RULE_AL = {
    "gltf.unit_scale": "AL001", "gltf.up_axis": "AL002", "gltf.normal_length": "AL003",
    "gltf.tangent_missing": "AL003", "gltf.tangent_w": "AL003", "gltf.tangent_length": "AL003",
    "gltf.tangent_orthogonal": "AL003", "png.normal_decode": "AL004", "png.normal_y": "AL005",
    "gltf.skin_weights": "AL006", "gltf.skin_influences": "AL007", "gltf.skin_joints": "AL008",
    "gltf.bone_count": "AL008", "gltf.non_manifold": "AL009", "gltf.winding": "AL009",
    "gltf.not_watertight": "AL009", "gltf.degenerate_triangles": "AL010", "gltf.empty": "AL010",
    "png.sidecar": "AL011", "png.color_space": "AL011", "png.dimensions": "AL012",
    "png.block_compression": "AL012", "png.pot": "AL012", "png.max_side": "AL012", "png.resolution": "AL012",
    "gltf.triangle_budget": "AL013", "gltf.material_slots": "AL013", "wav.format": "AL014",
    "wav.sample_rate": "AL014", "wav.channels": "AL014", "wav.chunk_size": "AL014", "names.placeholder": "AL015",
    "gltf.non_finite": "AL016", "openpbr.non_finite": "AL016", "openpbr.range": "AL017", "openpbr.param": "AL017",
    "exr.format": "AL000", "atlas.json": "AL019", "atlas.bounds": "AL019", "atlas.overlap": "AL019", "atlas.pivot": "AL019",
}
PLACEHOLDER_NAME = re.compile(r"^(untitled|test|new_material)([ ._-]?\d+)?$", re.IGNORECASE)
DEFAULT_OPTS = {"max_bones": 256, "max_influences": 4, "max_triangles": None, "max_side": 4096,
                "resolution": None, "expected_size": None, "watertight": False, "color_spaces": None,
                "normal_map_y": None, "brief_id": None, "format": None}


class Report:
    def __init__(self) -> None:
        self.diags: list[dict] = []
        self.files_checked = 0
        self.files_skipped = 0

    def add(self, file: Path | str, rule: str, severity: str, message: str, fix_hint: str) -> None:
        self.diags.append({"file": str(file), "rule": rule, "al": RULE_AL.get(rule, "AL000"), "severity": severity,
                           "message": message, "fix_hint": fix_hint})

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


def lint_gltf(path: Path, rep: Report, opts: dict) -> None:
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
    for kind in ("nodes", "meshes", "materials", "images"):
        for i, item in enumerate(doc.get(kind, [])):
            name = item.get("name", "") if isinstance(item, dict) else ""
            if isinstance(name, str) and PLACEHOLDER_NAME.match(name.strip()):
                rep.warn(path, "names.placeholder", f"{kind[:-1]} {i} has the placeholder name '{name}'",
                         "Give nodes, meshes, materials and images descriptive names before export.")
    try:
        triangles = lint_gltf_meshes(path, doc, buffers, rep, opts)
        lint_gltf_skins_and_animations(path, doc, buffers, rep, opts)
    except GltfError as exc:
        rep.error(path, exc.rule, str(exc), GLTF_HINT)
        return
    budget = opts.get("max_triangles")
    if budget is not None and triangles > budget:
        rep.error(path, "gltf.triangle_budget", f"{triangles} triangles exceed the budget of {budget}",
                  f"Decimate to at most {budget} triangles (keep UV seams and hard edges) before export.")


def non_finite(values: list[tuple]) -> int:
    return sum(1 for v in values if not all(math.isfinite(c) for c in v))


def lint_gltf_meshes(path: Path, doc: dict, buffers: list[bytes], rep: Report, opts: dict) -> int:
    """Lint every primitive; return the file's triangle count (each mesh counted once)."""
    materials = doc.get("materials", [])
    skins = doc.get("skins", [])
    mesh_skin: dict[int, int] = {}
    for node in doc.get("nodes", []):
        if "mesh" in node and "skin" in node:
            mesh_skin[node["mesh"]] = node["skin"]
    checked_positions: set[int] = set()
    bounds: list[list[float]] = []   # union of every primitive's POSITION box: AL001/AL002 judge the whole asset
    triangles = 0
    for mi, mesh in enumerate(doc.get("meshes", [])):
        used = {prim["material"] for prim in mesh.get("primitives", []) if "material" in prim}
        if len(used) > 8:
            rep.error(path, "gltf.material_slots", f"mesh {mi} uses {len(used)} materials (budget 8)",
                      "Merge materials (texture atlas / material layers) to at most 8 per mesh.")
        for pi, prim in enumerate(mesh.get("primitives", [])):
            where = f"mesh {mi} ('{mesh.get('name', '')}') primitive {pi}"
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs:
                rep.error(path, "gltf.position_missing", f"{where}: no POSITION attribute", GLTF_HINT)
                continue
            for name, idx in attrs.items():
                if doc["accessors"][idx].get("componentType") == 5126:
                    bad = non_finite(read_accessor(doc, buffers, idx))
                    if bad:
                        rep.error(path, "gltf.non_finite", f"{where}: {bad} {name} value(s) are NaN or infinite",
                                  "Fix NaN/Inf vertex data (usually a zero-length normal or a collapsed UV) "
                                  "before export.")
            pos_index = attrs["POSITION"]
            positions = read_accessor(doc, buffers, pos_index)
            if non_finite(positions):
                continue
            if pos_index not in checked_positions:
                checked_positions.add(pos_index)
                check_positions(path, doc, pos_index, positions, where, rep, opts, bounds)
            nverts = len(positions)
            for name, idx in attrs.items():
                if doc["accessors"][idx].get("count") != nverts:
                    rep.error(path, "gltf.accessor_bounds",
                              f"{where}: attribute {name} count differs from POSITION count", GLTF_HINT)
            normals = read_accessor(doc, buffers, attrs["NORMAL"]) if "NORMAL" in attrs else None
            if normals is not None:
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
                check_tangents(path, read_accessor(doc, buffers, attrs["TANGENT"]), normals, where, rep)
            check_skinning(path, doc, buffers, attrs, mesh_skin.get(mi), skins, where, rep, opts)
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
            if not indices:
                rep.error(path, "gltf.empty", f"{where}: triangle primitive with zero triangles",
                          "Remove empty primitives/meshes before export.")
                continue
            triangles += len(indices) // 3
            check_topology(path, positions, indices, where, rep, opts["watertight"])
    check_asset_extent(path, bounds, rep, opts)
    return triangles


def check_tangents(path: Path, tangents: list[tuple], normals: list[tuple] | None, where: str, rep: Report) -> None:
    bad_w = sum(1 for t in tangents if len(t) != 4 or abs(abs(t[3]) - 1.0) > 1e-6)
    bad_len = sum(1 for t in tangents if abs(math.sqrt(sum(c * c for c in t[:3])) - 1.0) > 1e-3)
    if bad_w:
        rep.error(path, "gltf.tangent_w", f"{where}: {bad_w} TANGENT w component(s) not +/-1",
                  "TANGENT is VEC4: xyz unit tangent, w = +1 or -1 (bitangent sign); regenerate with MikkTSpace.")
    if bad_len:
        rep.error(path, "gltf.tangent_length", f"{where}: {bad_len} TANGENT xyz not unit length",
                  "Regenerate tangents with MikkTSpace and normalise.")
    if normals is not None:
        bad_dot = sum(1 for t, n in zip(tangents, normals) if abs(sum(t[k] * n[k] for k in range(3))) > 1e-3)
        if bad_dot:
            rep.error(path, "gltf.tangent_orthogonal", f"{where}: {bad_dot} TANGENT(s) not orthogonal to NORMAL "
                      "(|n.t| > 1e-3)", "Regenerate tangents with MikkTSpace after the final normals are set.")


def check_positions(path: Path, doc: dict, index: int, positions: list[tuple], where: str, rep: Report,
                    opts: dict, bounds: list[list[float]]) -> None:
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
    if bounds:
        bounds[0] = [min(a, b) for a, b in zip(bounds[0], lo)]
        bounds[1] = [max(a, b) for a, b in zip(bounds[1], hi)]
    else:
        bounds.extend([list(lo), list(hi)])


def check_asset_extent(path: Path, bounds: list[list[float]], rep: Report, opts: dict) -> None:
    """AL001/AL002 once per file on the union box (node transforms ignored), so a 2 cm eye inside a
    1.8 m character does not fail --expected-size."""
    if not bounds:
        return
    where = "asset"
    ext = [bounds[1][k] - bounds[0][k] for k in range(3)]
    largest = max(ext)
    size = opts.get("expected_size")
    scale_hint = "Apply object scale and export with 1 unit = 1 metre (centimetre exports are 100x too large)."
    if size:
        if largest > 10.0 * size or largest < size / 10.0:
            rep.error(path, "gltf.unit_scale", f"{where}: extent {largest:.4g} m vs expected size {size:.4g} m "
                      "(outside [s/10, 10 s])", scale_hint)
    elif largest > 1000.0 or largest < 0.01:
        rep.warn(path, "gltf.unit_scale", f"{where}: extent {largest:.4g} m is outside [0.01, 1000] m (1 unit = 1 m)",
                 scale_hint)
    if ext[2] > 2.0 * ext[1] and ext[2] > 2.0 * ext[0] and ext[2] > 1e-3:
        rep.warn(path, "gltf.up_axis",
                 f"{where}: tallest along Z ({ext[2]:.3g} m vs Y {ext[1]:.3g} m); content may be Z-up (heuristic)",
                 "Export with +Y up (glTF convention); convert Z-up scenes on export, not in the engine.")


def check_skinning(path, doc, buffers, attrs, skin_index, skins, where, rep, opts) -> None:
    sets = [k for k in (0, 1) if f"JOINTS_{k}" in attrs or f"WEIGHTS_{k}" in attrs]
    for k in sets:
        if (f"JOINTS_{k}" in attrs) != (f"WEIGHTS_{k}" in attrs):
            rep.error(path, "gltf.skin_weights", f"{where}: JOINTS_{k} and WEIGHTS_{k} must appear together", GLTF_HINT)
            return
    if not sets:
        return
    if sets == [1]:
        rep.error(path, "gltf.skin_weights", f"{where}: JOINTS_1/WEIGHTS_1 without JOINTS_0/WEIGHTS_0", GLTF_HINT)
        return
    accessors = doc["accessors"]
    weights = [read_accessor(doc, buffers, attrs[f"WEIGHTS_{k}"]) for k in sets]
    joints = [read_accessor(doc, buffers, attrs[f"JOINTS_{k}"]) for k in sets]
    # Normalised unsigned ints quantise each weight to 1/qmax: allow half an LSB per component (k/(2 qmax));
    # float weights get 1e-3.
    qmax = [NORM_DIV.get(accessors[attrs[f"WEIGHTS_{k}"]]["componentType"]) for k in sets]
    tol = sum(len(w[0]) / (2.0 * q) for w, q in zip(weights, qmax) if w and q) + (0.0 if all(qmax) else 1e-3)
    per_vertex = [tuple(c for w in ws for c in w) for ws in zip(*weights)]
    negative = sum(1 for w in per_vertex if any(c < 0 or not math.isfinite(c) for c in w))
    bad_sum = sum(1 for w in per_vertex if abs(sum(w) - 1.0) > tol)
    if negative:
        rep.error(path, "gltf.skin_weights", f"{where}: {negative} vertex weight set(s) contain a negative or "
                  "non-finite weight", "Clamp skin weights to >= 0 and renormalise on export.")
    if bad_sum:
        rep.error(path, "gltf.skin_weights", f"{where}: {bad_sum} vertex weight set(s) do not sum to 1 "
                  f"+/- {tol:.4g}", "Normalise skin weights on export (sum of all influences = 1).")
    limit = opts["max_influences"]
    over = sum(1 for w in per_vertex if sum(1 for c in w if c > 0) > limit)
    if over:
        rep.error(path, "gltf.skin_influences", f"{where}: {over} vertex(es) with more than {limit} bone influences",
                  f"Limit influences to {limit} per vertex on export and renormalise weights "
                  "(8 only when the brief's budgets.max_influences is 8).")
    if skin_index is None or skin_index >= len(skins):
        rep.error(path, "gltf.skin_joints", f"{where}: skinned attributes but no node binds this mesh to a skin",
                  "Export the armature/skin together with the mesh.")
        return
    njoints = len(skins[skin_index].get("joints", []))
    per_joint = [tuple(c for j in js for c in j) for js in zip(*joints)]
    bad_j = sum(1 for j, w in zip(per_joint, per_vertex) if any(ji >= njoints and wi > 0 for ji, wi in zip(j, w)))
    if bad_j:
        rep.error(path, "gltf.skin_joints", f"{where}: {bad_j} vertex joint index(es) >= skin joint count {njoints}",
                  GLTF_HINT)


def check_topology(path: Path, positions: list[tuple], indices: list[int], where: str, rep: Report,
                   watertight: bool) -> None:
    # Edges are counted on position-welded vertices so UV/normal seams (split vertices) are not boundaries.
    weld: dict[tuple, int] = {}
    vid = [weld.setdefault(tuple(p[:3]), len(weld)) for p in positions]
    degenerate = 0
    undirected: dict[tuple[int, int], int] = {}
    directed: dict[tuple[int, int], int] = {}
    for t in range(0, len(indices), 3):
        a, b, c = indices[t], indices[t + 1], indices[t + 2]
        pa, pb, pc = positions[a], positions[b], positions[c]
        u = [pb[k] - pa[k] for k in range(3)]
        v = [pc[k] - pa[k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        # AL010: half the cross-product length is the area; <= 1e-12 m^2 is degenerate.
        if a == b or b == c or a == c or 0.5 * math.sqrt(sum(x * x for x in cross)) <= 1e-12:
            degenerate += 1
            continue
        wa, wb, wc = vid[a], vid[b], vid[c]
        for e in ((wa, wb), (wb, wc), (wc, wa)):
            directed[e] = directed.get(e, 0) + 1
            key = (min(e), max(e))
            undirected[key] = undirected.get(key, 0) + 1
    if degenerate:
        rep.error(path, "gltf.degenerate_triangles", f"{where}: {degenerate} degenerate (zero-area) triangle(s)",
                  "Remove zero-area faces (merge-by-distance / cleanup) before export.")
    nonmanifold = sum(1 for n in undirected.values() if n > 2)
    if nonmanifold:
        rep.error(path, "gltf.non_manifold", f"{where}: {nonmanifold} edge(s) shared by more than 2 triangles",
                  "Fix non-manifold geometry (an edge may border at most two faces) before export.")
    flipped = sum(1 for n in directed.values() if n > 1)
    if flipped:
        rep.error(path, "gltf.winding", f"{where}: {flipped} directed edge(s) used twice: neighbouring triangles "
                  "have opposite winding", "Recalculate normals outside / unify face orientation, then re-export.")
    if watertight:
        open_edges = sum(1 for n in undirected.values() if n != 2)
        if open_edges:
            rep.error(path, "gltf.not_watertight", f"{where}: {open_edges} edge(s) not shared by exactly 2 triangles",
                      "Close holes so the mesh is watertight (the brief asks for it).")


def lint_gltf_skins_and_animations(path: Path, doc: dict, buffers: list[bytes], rep: Report, opts: dict) -> None:
    max_bones = opts["max_bones"]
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
    pos, chunks, ihdr, idat = 8, [], None, []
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
            w, h, depth, color, _c, _f, interlace = struct.unpack(">IIBBBBB", body)
            ihdr = {"width": w, "height": h, "bit_depth": depth, "color_type": color, "interlace": interlace}
        elif name == "gAMA":
            ihdr["gamma"] = struct.unpack(">I", body)[0] / 100000.0
        elif name == "IDAT":
            idat.append(body)
        chunks.append(name)
        pos += 12 + length
        if name == "IEND":
            break
    if ihdr is None or "IEND" not in chunks:
        raise ValueError("missing IHDR or IEND")
    ihdr["idat"] = b"".join(idat)
    return ihdr, chunks


def png_rows(ihdr: dict) -> tuple[list[bytes], int]:
    """Unfiltered scanlines and channel count of a non-interlaced 8/16-bit RGB or RGBA PNG."""
    channels = {2: 3, 6: 4}.get(ihdr["color_type"])
    if channels is None or ihdr["bit_depth"] not in (8, 16) or ihdr["interlace"] != 0:
        raise ValueError("only non-interlaced 8/16-bit RGB or RGBA images are decoded")
    bpp = channels * ihdr["bit_depth"] // 8
    stride = ihdr["width"] * bpp
    raw = zlib.decompress(ihdr["idat"])
    if len(raw) != (stride + 1) * ihdr["height"]:
        raise ValueError("IDAT size does not match IHDR")
    rows, prev = [], bytes(stride)
    for y in range(ihdr["height"]):
        ftype = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:
            line = bytearray((a + b) & 0xFF for a, b in zip(line, prev))
        elif ftype == 3:
            for i in range(stride):
                line[i] = (line[i] + ((line[i - bpp] if i >= bpp else 0) + prev[i]) // 2) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b, c = prev[i], (prev[i - bpp] if i >= bpp else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        elif ftype != 0:
            raise ValueError(f"invalid PNG filter type {ftype}")
        rows.append(bytes(line))
        prev = line
    return rows, channels


def check_normal_texels(ihdr: dict) -> str | None:
    """AL004: >= 99% of (sampled) texels decode n = 2c - 1 to | |n| - 1 | <= 0.1 and mean n.z > 0."""
    rows, channels = png_rows(ihdr)
    wide = ihdr["bit_depth"] == 16
    maxv = 65535.0 if wide else 255.0
    w, h = ihdr["width"], ihdr["height"]
    step = max(1, int(math.sqrt(w * h / 65536.0)))  # sample <= ~65k texels on a regular grid
    good = total = 0
    zsum = 0.0
    for y in range(0, h, step):
        row = rows[y]
        for x in range(0, w, step):
            o = x * channels * (2 if wide else 1)
            if wide:
                c = struct.unpack_from(">HHH", row, o)
            else:
                c = row[o], row[o + 1], row[o + 2]
            n = [2.0 * v / maxv - 1.0 for v in c]
            total += 1
            zsum += n[2]
            if abs(math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) - 1.0) <= 0.1:
                good += 1
    if good < 0.99 * total or zsum <= 0.0:
        return (f"{100.0 * good / total:.1f}% of sampled texels decode to unit normals (need >= 99%), "
                f"mean z {zsum / total:+.3f} (need > 0)")
    return None


def lint_png(path: Path, rep: Report, opts: dict) -> None:
    try:
        ihdr, chunks = parse_png(path.read_bytes())
    except (ValueError, struct.error) as exc:
        rep.error(path, "png.format", f"invalid PNG: {exc}", PNG_HINT)
        return
    w, h, depth, color = ihdr["width"], ihdr["height"], ihdr["bit_depth"], ihdr["color_type"]
    if w == 0 or h == 0:
        rep.error(path, "png.dimensions", f"image is {w}x{h}", "Export a non-empty image.")
        return
    valid_depths = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}
    if color not in valid_depths or depth not in valid_depths[color]:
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
    # The brief's color_spaces is the only source of the decision; without a brief, the usage default.
    expected, source = ("srgb" if usage in SRGB_USAGES else "linear"), "usage default"
    spaces = opts.get("color_spaces")
    if spaces is not None:
        if usage in spaces:
            expected, source = spaces[usage], f"brief {opts['brief_id']} color_spaces"
        else:
            rep.warn(path, "png.color_space", f"usage '{usage}' is not a slot of brief {opts['brief_id']} "
                     f"color_spaces {sorted(spaces)}; using the usage default {expected}",
                     "Use a usage named in the brief's color_spaces, or re-brief with --color-space.")
    if cs != expected:
        rep.error(path, "png.color_space", f"usage '{usage}' must be {expected} ({source}), sidecar says {cs}",
                  f"Write color_space {expected} in the sidecar and encode the pixels accordingly.")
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
        elif opts.get("normal_map_y") and ny != opts["normal_map_y"]:
            rep.error(path, "png.normal_y", f"sidecar normal_y {ny} != brief {opts['brief_id']} "
                      f"conventions.normal_map_y {opts['normal_map_y']}",
                      "Export the green channel in the convention the brief declares and record it in the sidecar.")
        elif ny == "-Y_directx":
            rep.warn(path, "png.normal_y", "normal map is -Y_directx; the cooker flips green to +Y_opengl",
                     "Prefer exporting +Y_opengl normal maps to avoid the conversion.")
        try:
            problem = check_normal_texels(ihdr)
        except (ValueError, zlib.error, struct.error) as exc:
            problem = f"cannot decode texels: {exc}"
        if problem:
            rep.error(path, "png.normal_decode", f"not a tangent-space normal map: {problem}",
                      "Export the normal map linear (no sRGB), RGB(A) 8/16-bit, non-interlaced, n = 2c - 1 unit length.")
    if w % 4 or h % 4:
        sev = rep.warn if usage == "ui" else rep.error
        sev(path, "png.block_compression", f"{w}x{h} is not a multiple of 4 (BC7/ASTC need 4x4 blocks)",
            "Resize or pad the texture to a multiple of 4 in both dimensions.")
    if w & (w - 1) or h & (h - 1):
        rep.warn(path, "png.pot", f"{w}x{h} is not a power of two (full mip chains need power-of-two sizes)",
                 "Prefer power-of-two dimensions (e.g. 512, 1024, 2048).")
    if max(w, h) > opts["max_side"]:
        rep.error(path, "png.max_side", f"{w}x{h} exceeds the {opts['max_side']} px side limit",
                  "Downsize, or split into virtual-texture tiles (LargeVT) by ADR.")
    if opts.get("resolution") and [w, h] != list(opts["resolution"]):
        rep.error(path, "png.resolution", f"{w}x{h} != budgeted {opts['resolution'][0]}x{opts['resolution'][1]}",
                  "Export at exactly the brief's budgets.resolution.")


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
            rep.warn(path, "openpbr.param", f"unknown OpenPBR parameter '{name}' (misspelt, or newer than the "
                     "names this linter pins: extend OPENPBR when the pinned spec moves)", hint)
            continue
        kind, lo, hi = OPENPBR[name]
        numbers = value if isinstance(value, list) else [value]
        if any(isinstance(v, float) and not math.isfinite(v) for v in numbers):
            rep.error(path, "openpbr.non_finite", f"{name} is NaN or infinite", hint)
            continue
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


def parse_exr_header(data: bytes) -> dict:
    """First-part header attributes of an OpenEXR file: {name: (type, raw value bytes)}."""
    if len(data) < 8 or data[:4] != b"\x76\x2f\x31\x01":
        raise ValueError("missing OpenEXR magic 76 2f 31 01")
    version = struct.unpack_from("<I", data, 4)[0]
    if version & 0xFF != 2:
        raise ValueError(f"OpenEXR version {version & 0xFF}, expected 2")
    pos, attrs = 8, {}
    while True:
        end = data.index(b"\x00", pos)
        if end == pos:
            break
        name = data[pos:end].decode("latin-1")
        tend = data.index(b"\x00", end + 1)
        atype = data[end + 1:tend].decode("latin-1")
        size = struct.unpack_from("<i", data, tend + 1)[0]
        value = data[tend + 5:tend + 5 + size]
        if size < 0 or len(value) != size:
            raise ValueError(f"attribute {name} truncated")
        attrs[name] = (atype, value)
        pos = tend + 5 + size
    return attrs


def lint_exr(path: Path, rep: Report, opts: dict) -> None:
    hint = ("Export OpenEXR 2 (scanline or tiled) with linear data; heightfields: one HALF or FLOAT channel, "
            "heights in metres.")
    try:
        attrs = parse_exr_header(path.read_bytes())
        for req in ("channels", "compression", "dataWindow", "displayWindow", "lineOrder", "pixelAspectRatio",
                    "screenWindowCenter", "screenWindowWidth"):
            if req not in attrs:
                raise ValueError(f"required attribute '{req}' missing")
        chlist, channels, pos = attrs["channels"][1], [], 0
        while pos < len(chlist) and chlist[pos] != 0:
            end = chlist.index(b"\x00", pos)
            channels.append((chlist[pos:end].decode("latin-1"), struct.unpack_from("<i", chlist, end + 1)[0]))
            pos = end + 17
        x0, y0, x1, y1 = struct.unpack("<iiii", attrs["dataWindow"][1])
    except (ValueError, struct.error) as exc:
        rep.error(path, "exr.format", f"invalid OpenEXR header: {exc}", hint)
        return
    w, h = x1 - x0 + 1, y1 - y0 + 1
    if not channels or w <= 0 or h <= 0:
        rep.error(path, "exr.format", f"{len(channels)} channel(s), data window {w}x{h}", hint)
        return
    if opts.get("format") == "heightfield_exr" and (len(channels) != 1 or channels[0][1] not in (1, 2)):
        rep.error(path, "exr.format", f"heightfield needs exactly one HALF/FLOAT channel, has {channels}", hint)
    if max(w, h) > opts["max_side"]:
        rep.error(path, "png.max_side", f"{w}x{h} exceeds the {opts['max_side']} px side limit",
                  "Downsize, or split into virtual-texture tiles (LargeVT) by ADR.")
    if opts.get("resolution") and [w, h] != list(opts["resolution"]):
        rep.error(path, "png.resolution", f"{w}x{h} != budgeted {opts['resolution'][0]}x{opts['resolution'][1]}",
                  "Export at exactly the brief's budgets.resolution.")


def lint_formula(path: Path, rep: Report) -> None:
    """pbr_math reference formulas (.md, .txt, *.formula.json): non-empty UTF-8 text, JSON that parses.
    Their content (symbols, units, energy conservation) is reviewed against the brief, not linted."""
    hint = "Write the reference formula as UTF-8 Markdown/text, or a *.formula.json object."
    try:
        text = path.read_text(encoding="utf-8")
        if path.name.lower().endswith(".json") and not isinstance(json.loads(text), dict):
            raise ValueError("top level is not an object")
    except (UnicodeDecodeError, ValueError, OSError) as exc:
        rep.error(path, "formula.format", f"unreadable reference formula: {exc}", hint)
        return
    if not text.strip():
        rep.error(path, "formula.format", "empty reference formula", hint)


def lint_atlas(path: Path, rep: Report) -> None:
    hint = ("Write {\"image\": \"<sibling>.png\", \"width\": W, \"height\": H, \"frames\": [{\"name\", \"x\", \"y\", "
            "\"w\", \"h\", \"pivot\": [px, py]}]} (or \"glyphs\" for fonts): integer rects inside the image, no "
            "overlaps, pivots in [0, 1].")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        rep.error(path, "atlas.json", f"invalid JSON: {exc}", hint)
        return
    rects = doc.get("frames", doc.get("glyphs")) if isinstance(doc, dict) else None
    if not isinstance(rects, list) or not isinstance(doc.get("image"), str):
        rep.error(path, "atlas.json", "expected an object with 'image' and a 'frames' (or 'glyphs') list", hint)
        return
    image = path.parent / doc["image"]
    try:
        ihdr, _ = parse_png(image.read_bytes())
    except (OSError, ValueError, struct.error) as exc:
        rep.error(path, "atlas.json", f"atlas image {doc['image']} unreadable: {exc}", hint)
        return
    w, h = ihdr["width"], ihdr["height"]
    if (doc.get("width"), doc.get("height")) != (w, h):
        rep.error(path, "atlas.bounds", f"declared {doc.get('width')}x{doc.get('height')} != image {w}x{h}", hint)
    boxes = []
    for i, r in enumerate(rects):
        xywh = [r.get(k) for k in ("x", "y", "w", "h")] if isinstance(r, dict) else []
        if len(xywh) != 4 or any(isinstance(v, bool) or not isinstance(v, int) for v in xywh) \
                or xywh[2] <= 0 or xywh[3] <= 0:
            rep.error(path, "atlas.json", f"rect {i}: x, y, w, h must be integers with w, h > 0", hint)
            continue
        x, y, rw, rh = xywh
        if x < 0 or y < 0 or x + rw > w or y + rh > h:
            rep.error(path, "atlas.bounds", f"rect {i} ({x},{y},{rw},{rh}) leaves the {w}x{h} image", hint)
        if "frames" in doc:
            pv = r.get("pivot")
            if not (isinstance(pv, list) and len(pv) == 2 and all(isinstance(v, (int, float)) and
                                                                    not isinstance(v, bool) and 0 <= v <= 1 for v in pv)):
                rep.error(path, "atlas.pivot", f"frame {i} needs pivot [px, py] in [0, 1]", hint)
        boxes.append((x, y, x + rw, y + rh, i))
    boxes.sort()
    overlaps = 0
    for a in range(len(boxes)):
        for b in range(a + 1, len(boxes)):
            if boxes[b][0] >= boxes[a][2]:
                break
            if boxes[b][1] < boxes[a][3] and boxes[a][1] < boxes[b][3]:
                overlaps += 1
    if overlaps:
        rep.error(path, "atlas.overlap", f"{overlaps} overlapping rect pair(s)", hint)


# ------------------------------------------------------------------------------------ driver

def lint_file(path: Path, rep: Report, opts: dict) -> bool:
    """Lint one file; False when no linter handles its suffix."""
    name = path.name.lower()
    if name.endswith((".glb", ".gltf")):
        lint_gltf(path, rep, opts)
    elif name.endswith(".png"):
        lint_png(path, rep, opts)
    elif name.endswith(".wav"):
        lint_wav(path, rep)
    elif name.endswith((".ttf", ".otf")):
        lint_font(path, rep)
    elif name.endswith(".openpbr.json"):
        lint_openpbr(path, rep)
    elif name.endswith(".atlas.json"):
        lint_atlas(path, rep)
    elif name.endswith(".exr"):
        lint_exr(path, rep, opts)
    elif name.endswith((".md", ".txt", ".formula.json")):
        lint_formula(path, rep)
    elif name.endswith(".mtlx"):
        lint_mtlx(path, rep)
    else:
        rep.files_skipped += 1
        return False
    rep.files_checked += 1
    return True


def load_briefs(briefs_dir: Path | None) -> tuple[Path | None, dict[str, dict]]:
    """(repository root, target_path -> newest brief) from .engine/briefs/AB-NNNN.json."""
    if briefs_dir is None or not briefs_dir.is_dir():
        return None, {}
    briefs: dict[str, dict] = {}
    for f in sorted(briefs_dir.glob("AB-[0-9][0-9][0-9][0-9].json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if isinstance(doc, dict) and isinstance(doc.get("target_path"), str):
            briefs[doc["target_path"]] = doc
    return briefs_dir.resolve().parent.parent, briefs


def options_for(path: Path, base: dict, root: Path | None, briefs: dict[str, dict]) -> dict:
    """CLI limits, overridden by the budgets/colour spaces of the brief whose target_path is this file."""
    opts = dict(base)
    if root is None:
        return opts
    try:
        rel = path.resolve().relative_to(root).as_posix()
    except ValueError:
        return opts
    brief = briefs.get(rel)
    if brief is None:
        return opts
    budgets = brief.get("budgets") or {}
    for key in ("max_triangles", "max_bones", "max_influences", "resolution"):
        if key in budgets:
            opts[key] = budgets[key]
    opts["color_spaces"] = brief.get("color_spaces") or {}
    opts["normal_map_y"] = (brief.get("conventions") or {}).get("normal_map_y")
    opts["brief_id"] = brief.get("brief_id")
    opts["format"] = brief.get("format")
    return opts


def lint_paths(paths: list[str], base: dict | None = None, briefs_dir: Path | None = None) -> Report:
    base = dict(DEFAULT_OPTS, **(base or {}))
    root, briefs = load_briefs(briefs_dir)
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
            handled = lint_file(f, rep, options_for(f, base, root, briefs))
            if not handled and not path.is_dir() and not f.name.lower().endswith(".meta.json"):
                rep.error(f, "lint.unsupported", "no linter handles this file type, so it cannot pass lint",
                          "Use a linted format: .glb/.gltf, .png (+ .png.meta.json), .exr, .wav, .ttf/.otf, "
                          "*.openpbr.json, *.atlas.json, .mtlx, reference formulas .md/.txt/*.formula.json.")
    if paths and missing == len(paths):
        rep.error("", "lint.path_missing", "none of the given paths exist", "Pass assets/raw and/or build/procedural.")
    return rep


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Lint engine content (glTF, PNG, WAV, fonts, OpenPBR, atlases, MaterialX)")
    ap.add_argument("paths", nargs="*", help="files or directories")
    ap.add_argument("--json", action="store_true", help="print a JSON report")
    ap.add_argument("--briefs", help="brief directory (default: .engine/briefs when it exists)")
    ap.add_argument("--max-bones", type=int, default=256, help="joint budget per skin (default 256)")
    ap.add_argument("--max-influences", type=int, choices=[4, 8], default=4, help="bone influences per vertex")
    ap.add_argument("--max-triangles", type=int, help="triangle budget per file")
    ap.add_argument("--max-texture-side", type=int, default=4096, help="largest texture side (default 4096)")
    ap.add_argument("--resolution", type=int, nargs=2, metavar=("W", "H"), help="exact texture size")
    ap.add_argument("--expected-size", type=float, help="expected largest extent in metres (AL001)")
    ap.add_argument("--watertight", action="store_true", help="every mesh edge must border exactly 2 triangles")
    ap.add_argument("--selftest", action="store_true", help="run the built-in self test")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.paths:
        ap.print_usage(sys.stderr)
        return 2
    briefs_dir = Path(args.briefs) if args.briefs else Path(".engine") / "briefs"
    if args.briefs and not briefs_dir.is_dir():
        print(f"asset_lint: --briefs {args.briefs} is not a directory", file=sys.stderr)
        return 2
    base = {"max_bones": args.max_bones, "max_influences": args.max_influences, "max_triangles": args.max_triangles,
            "max_side": args.max_texture_side, "resolution": args.resolution, "expected_size": args.expected_size,
            "watertight": args.watertight}
    rep = lint_paths(args.paths, base, briefs_dir)
    if args.json:
        print(json.dumps({"files_checked": rep.files_checked, "files_skipped": rep.files_skipped,
                          "errors": rep.errors, "warnings": rep.warnings, "diagnostics": rep.diags}, indent=2))
    else:
        for d in rep.diags:
            print(f"{d['severity']}: {d['file']}: [{d['rule']} {d['al']}] {d['message']}\n    fix: {d['fix_hint']}")
        print(f"asset_lint: {rep.files_checked} file(s) checked, {rep.errors} error(s), {rep.warnings} warning(s)")
    return 1 if rep.errors else 0


# ----------------------------------------------------------------------------------- selftest

def _png(width: int, height: int, color_type: int = 2, extra: list[tuple[bytes, bytes]] | None = None,
         fill: bytes = b"") -> bytes:
    channels = {0: 1, 2: 3, 6: 4}[color_type]
    texel = fill or bytes(channels)
    raw = b"".join(b"\x00" + texel * width for _ in range(height))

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
          version="2.0", skin_joints=0, weights1=None, joints1=None, u8_weights=False, name=None) -> dict:
    blob = b""
    accessors, views = [], []

    def add(values, comp, typ, fmt, with_minmax=False, normalized=False):
        nonlocal blob
        off = len(blob)
        flat = [c for v in values for c in (v if isinstance(v, (list, tuple)) else [v])]
        blob += struct.pack("<" + fmt * len(flat), *flat)
        while len(blob) % 4:
            blob += b"\x00"
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(blob) - off})
        acc = {"bufferView": len(views) - 1, "componentType": comp, "count": len(values), "type": typ}
        if normalized:
            acc["normalized"] = True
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
    for k, (w, j) in enumerate(((weights, joints), (weights1, joints1))):
        if w:
            attrs[f"WEIGHTS_{k}"] = (add(w, 5121, "VEC4", "B", normalized=True) if u8_weights
                                     else add(w, 5126, "VEC4", "f"))
            attrs[f"JOINTS_{k}"] = add(j, 5121, "VEC4", "B")
    prim = {"attributes": attrs}
    if indices is not None:
        prim["indices"] = add(indices, 5125, "SCALAR", "I")
    doc = {"asset": {"version": version}, "meshes": [{"primitives": [prim]}], "accessors": accessors,
           "bufferViews": views, "buffers": [{"byteLength": len(blob),
                                              "uri": "data:application/octet-stream;base64,"
                                                     + base64.b64encode(blob).decode()}],
           "nodes": [{"mesh": 0} if name is None else {"mesh": 0, "name": name}]}
    if material is not None:
        doc["materials"] = [material]
        prim["material"] = 0
    if skin_joints:
        doc["nodes"] = [{"mesh": 0, "skin": 0}] + [{"name": f"j{i}"} for i in range(skin_joints)]
        doc["skins"] = [{"joints": list(range(1, skin_joints + 1))}]
    return doc


def _png_raw(width: int, height: int, depth: int, raw: bytes) -> bytes:
    """RGB PNG from pre-filtered scanlines (filter byte + row), to exercise every PNG filter type."""
    data = b"\x89PNG\r\n\x1a\n"
    for t, body in ((b"IHDR", struct.pack(">IIBBBBB", width, height, depth, 2, 0, 0, 0)),
                    (b"IDAT", zlib.compress(raw)), (b"IEND", b"")):
        data += struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)
    return data


# Flat +Z normal maps whose rows use filters Sub, Up, Paeth, Avg, None (8-bit) and Up (16-bit).
_N8, _N16 = bytes([128, 128, 255]), struct.pack(">HHH", 32768, 32768, 65535)
RAW_PNGS = {
    "filters_normal.png": (8, b"\x01" + _N8 + bytes(21) + b"\x02" + bytes(24) + b"\x04" + bytes(24)
                           + b"\x03" + bytes(c - c // 2 for c in _N8) + bytes(21) + b"".join(b"\x00" + _N8 * 8
                                                                                           for _ in range(4))),
    "normal16.png": (16, b"\x00" + _N16 * 8 + b"".join(b"\x02" + bytes(48) for _ in range(7))),
}


def _exr(channels: tuple[tuple[str, int], ...] = (("Y", 2),), width: int = 8, height: int = 8) -> bytes:
    """Scanline OpenEXR 2 header (no pixel data needed by the header lint)."""
    def attr(name: str, atype: str, value: bytes) -> bytes:
        return name.encode() + b"\0" + atype.encode() + b"\0" + struct.pack("<i", len(value)) + value

    chlist = b"".join(n.encode() + b"\0" + struct.pack("<iB3xii", t, 0, 1, 1) for n, t in channels) + b"\0"
    box = struct.pack("<iiii", 0, 0, width - 1, height - 1)
    return (b"\x76\x2f\x31\x01" + struct.pack("<I", 2) + attr("channels", "chlist", chlist)
            + attr("compression", "compression", b"\0") + attr("dataWindow", "box2i", box)
            + attr("displayWindow", "box2i", box) + attr("lineOrder", "lineOrder", b"\0")
            + attr("pixelAspectRatio", "float", struct.pack("<f", 1.0))
            + attr("screenWindowCenter", "v2f", struct.pack("<ff", 0.0, 0.0))
            + attr("screenWindowWidth", "float", struct.pack("<f", 1.0)) + b"\0")


def _nine_materials() -> dict:
    tri = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    doc = _gltf(tri, [(0.0, 0.0, 1.0)] * 3, [0, 1, 2])
    prim = doc["meshes"][0]["primitives"][0]
    doc["materials"] = [{"name": f"m{i}"} for i in range(9)]
    doc["meshes"][0]["primitives"] = [dict(prim, material=i) for i in range(9)]
    return doc


def _two_primitives(a: dict, b: dict) -> dict:
    """One mesh whose primitives come from two single-primitive _gltf docs (b's buffer appended to a's)."""
    blob_a = base64.b64decode(a["buffers"][0]["uri"].split(",", 1)[1])
    blob_b = base64.b64decode(b["buffers"][0]["uri"].split(",", 1)[1])
    nv, na = len(a["bufferViews"]), len(a["accessors"])
    for v in b["bufferViews"]:
        a["bufferViews"].append(dict(v, byteOffset=v["byteOffset"] + len(blob_a)))
    for acc in b["accessors"]:
        a["accessors"].append(dict(acc, bufferView=acc["bufferView"] + nv))
    prim = b["meshes"][0]["primitives"][0]
    prim = dict(prim, attributes={k: i + na for k, i in prim["attributes"].items()})
    if "indices" in prim:
        prim["indices"] += na
    a["meshes"][0]["primitives"].append(prim)
    blob = blob_a + blob_b
    a["buffers"] = [{"byteLength": len(blob), "uri": "data:application/octet-stream;base64,"
                     + base64.b64encode(blob).decode()}]
    return a


def _character_with_eye() -> dict:
    """A 1.8 m body triangle plus a 2 cm eye triangle: AL001 judges the union (1.8 m), not the eye."""
    body = [(0.0, 0.0, 0.0), (0.5, 0.0, 0.0), (0.0, 1.8, 0.0)]
    eye = [(0.0, 1.6, 0.0), (0.02, 1.6, 0.0), (0.0, 1.62, 0.0)]
    n = [(0.0, 0.0, 1.0)] * 3
    return _two_primitives(_gltf(body, n, [0, 1, 2]), _gltf(eye, n, [0, 1, 2]))


def _atlas(rects, key="frames", width=8, height=8) -> dict:
    return {"image": "sheet.png", "width": width, "height": height, key: rects}


def selftest() -> int:
    tri = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    up = [(0.0, 0.0, 1.0)] * 3
    quad = tri + [(1.0, 1.0, 0.0)]
    nan = float("nan")
    w1 = [(1.0, 0.0, 0.0, 0.0)] * 3
    j0 = [(0, 1, 2, 3)] * 3
    flat_normal = bytes([128, 128, 255])
    sheet = ("sheet.png", _png(8, 8, fill=bytes([255, 255, 255])))
    # (file, content, expected rules, lint options, extra files written next to it)
    cases: list[tuple] = [
        ("good.gltf", _gltf(tri, up, [0, 1, 2]), set(), {}, []),
        ("old.gltf", _gltf(tri, version="1.0"), {"gltf.version"}, {}, []),
        ("normals.gltf", _gltf(tri, [(0.0, 0.0, 2.0)] * 3), {"gltf.normal_length"}, {}, []),
        ("tangent_missing.gltf", _gltf(tri, up, material={"normalTexture": {"index": 0}}), {"gltf.tangent_missing"},
         {}, []),
        ("tangent_w.gltf", _gltf(tri, up, material={"normalTexture": {"index": 0}},
                                 tangents=[(1.0, 0.0, 0.0, 0.5)] * 3), {"gltf.tangent_w"}, {}, []),
        ("tangent_ortho.gltf", _gltf(tri, up, tangents=[(0.0, 0.0, 1.0, 1.0)] * 3), {"gltf.tangent_orthogonal"}, {}, []),
        ("indices.gltf", _gltf(tri, up, [0, 1, 7]), {"gltf.index_bounds"}, {}, []),
        # degenerate/assets/lint_mesh cases.
        ("degenerate.gltf", _gltf(tri, up, [0, 1, 2, 0, 0, 1]), {"gltf.degenerate_triangles"}, {}, []),
        ("zero_area.gltf", _gltf(tri + [(2.0, 0.0, 0.0)], [(0.0, 0.0, 1.0)] * 4, [0, 1, 3]),
         {"gltf.degenerate_triangles"}, {}, []),
        ("zero_triangles.gltf", _gltf(tri, up, []), {"gltf.empty"}, {}, []),
        ("nan_position.gltf", _gltf([(0.0, 0.0, 0.0), (nan, 0.0, 0.0), (0.0, 1.0, 0.0)]), {"gltf.non_finite"}, {}, []),
        ("nonmanifold.gltf", _gltf(tri + [(0.0, -1.0, 0.0), (1.0, 1.0, 1.0)], [(0.0, 0.0, 1.0)] * 5,
                                   [0, 1, 2, 0, 1, 3, 1, 0, 4]), {"gltf.non_manifold"}, {}, []),
        ("flipped.gltf", _gltf(quad, [(0.0, 0.0, 1.0)] * 4, [0, 1, 2, 1, 2, 3]), {"gltf.winding"}, {}, []),
        ("consistent.gltf", _gltf(quad, [(0.0, 0.0, 1.0)] * 4, [0, 1, 2, 2, 1, 3]), set(), {}, []),
        ("open.gltf", _gltf(tri, up, [0, 1, 2]), {"gltf.not_watertight"}, {"watertight": True}, []),
        ("huge.gltf", _gltf([(0.0, 0.0, 0.0), (2000.0, 0.0, 0.0), (0.0, 1.0, 0.0)]), {"gltf.unit_scale"}, {}, []),
        ("cm_export.gltf", _gltf(tri, up, [0, 1, 2]), {"gltf.unit_scale"}, {"expected_size": 0.01}, []),
        ("eye_in_body.gltf", _character_with_eye(), set(), {"expected_size": 1.8}, []),
        ("eye_in_body_cm.gltf", _character_with_eye(), {"gltf.unit_scale"}, {"expected_size": 180.0}, []),
        ("zup.gltf", _gltf([(0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 1.8)]), {"gltf.up_axis"}, {}, []),
        ("budget.gltf", _gltf(quad, [(0.0, 0.0, 1.0)] * 4, [0, 1, 2, 2, 1, 3]), {"gltf.triangle_budget"},
         {"max_triangles": 1}, []),
        ("slots.gltf", _nine_materials(), {"gltf.material_slots"}, {}, []),
        ("names.gltf", _gltf(tri, up, [0, 1, 2], name="Untitled.001"), {"names.placeholder"}, {}, []),
        ("weights.gltf", _gltf(tri, weights=[(0.5, 0.4, 0.0, 0.0)] * 3, joints=j0, skin_joints=4),
         {"gltf.skin_weights"}, {}, []),
        ("weight_zero.gltf", _gltf(tri, weights=[(0.0, 0.0, 0.0, 0.0)] * 3, joints=j0, skin_joints=4),
         {"gltf.skin_weights"}, {}, []),
        ("weight_negative.gltf", _gltf(tri, weights=[(1.001, -0.001, 0.0, 0.0)] * 3, joints=j0, skin_joints=4),
         {"gltf.skin_weights"}, {}, []),
        ("u8_weights_254.gltf", _gltf(tri, weights=[(200, 54, 0, 0)] * 3, joints=j0, skin_joints=4, u8_weights=True),
         set(), {}, []),
        ("u8_weights_250.gltf", _gltf(tri, weights=[(200, 50, 0, 0)] * 3, joints=j0, skin_joints=4, u8_weights=True),
         {"gltf.skin_weights"}, {}, []),
        ("influences8.gltf", _gltf(tri, weights=[(0.2, 0.2, 0.2, 0.2)] * 3, joints=j0, skin_joints=8,
                                   weights1=[(0.1, 0.1, 0.0, 0.0)] * 3, joints1=[(4, 5, 0, 0)] * 3),
         {"gltf.skin_influences"}, {}, []),
        ("influences8_ok.gltf", _gltf(tri, weights=[(0.2, 0.2, 0.2, 0.2)] * 3, joints=j0, skin_joints=8,
                                      weights1=[(0.1, 0.1, 0.0, 0.0)] * 3, joints1=[(4, 5, 0, 0)] * 3),
         set(), {"max_influences": 8}, []),
        ("joints.gltf", _gltf(tri, weights=w1, joints=[(5, 0, 0, 0)] * 3, skin_joints=2), {"gltf.skin_joints"}, {}, []),
        ("bones.gltf", _gltf(tri, weights=w1, joints=[(0, 0, 0, 0)] * 3, skin_joints=300), {"gltf.bone_count"}, {}, []),
        ("good_normal.png", _png(8, 8, fill=flat_normal), set(), {}, []),
        ("filters_normal.png", b"", set(), {}, []),
        ("normal16.png", b"", set(), {}, []),
        ("black_normal.png", _png(8, 8), {"png.normal_decode"}, {}, []),
        ("srgb_normal.png", _png(8, 8, extra=[(b"sRGB", b"\x00")], fill=flat_normal), {"png.color_space"}, {}, []),
        ("odd.png", _png(6, 6), {"png.block_compression"}, {}, []),
        ("empty.png", _png(0, 0), {"png.dimensions"}, {}, []),
        ("npot.png", _png(12, 8), set(), {}, []),
        ("big.png", _png(8, 8), {"png.max_side"}, {"max_side": 4}, []),
        ("res.png", _png(8, 8), {"png.resolution"}, {"resolution": [16, 16]}, []),
        ("nometa.png", _png(8, 8), {"png.sidecar"}, {}, []),
        ("albedo_linear.png", _png(8, 8), {"png.color_space"}, {}, []),
        ("normal_noy.png", _png(8, 8, fill=flat_normal), {"png.normal_y"}, {}, []),
        ("good.wav", _wav(), set(), {}, []),
        ("rate.wav", _wav(rate=22050), {"wav.sample_rate"}, {}, []),
        ("bits.wav", _wav(bits=8), {"wav.format"}, {}, []),
        ("channels.wav", _wav(channels=6), {"wav.channels"}, {}, []),
        ("truncated.wav", _wav()[:-4], {"wav.chunk_size"}, {}, []),
        ("font.ttf", b"\x00\x01\x00\x00" + bytes(16), set(), {}, []),
        ("font.otf", b"PK\x03\x04", {"font.magic"}, {}, []),
        ("good.openpbr.json", {"parameters": {"base_color": [0.8, 0.1, 0.1], "specular_ior": 1.5}}, set(), {}, []),
        ("bad.openpbr.json", {"parameters": {"base_metalness": 1.5}}, {"openpbr.range"}, {}, []),
        ("inf.openpbr.json", {"parameters": {"specular_ior": float("inf")}}, {"openpbr.non_finite"}, {}, []),
        ("unknown.openpbr.json", {"parameters": {"base_colour": [1, 1, 1]}}, {"openpbr.param"}, {}, []),
        ("good.atlas.json", _atlas([{"x": 0, "y": 0, "w": 4, "h": 4, "pivot": [0.5, 1.0]},
                                    {"x": 4, "y": 0, "w": 4, "h": 4, "pivot": [0, 0]}]), set(), {}, [sheet]),
        ("glyphs.atlas.json", _atlas([{"x": 0, "y": 0, "w": 5, "h": 7}], key="glyphs"), set(), {}, [sheet]),
        ("overlap.atlas.json", _atlas([{"x": 0, "y": 0, "w": 4, "h": 4, "pivot": [0, 0]},
                                       {"x": 3, "y": 3, "w": 4, "h": 4, "pivot": [0, 0]}]), {"atlas.overlap"}, {},
         [sheet]),
        ("outside.atlas.json", _atlas([{"x": 6, "y": 0, "w": 4, "h": 4, "pivot": [0, 0]}]), {"atlas.bounds"}, {},
         [sheet]),
        ("nopivot.atlas.json", _atlas([{"x": 0, "y": 0, "w": 4, "h": 4}]), {"atlas.pivot"}, {}, [sheet]),
        ("height.exr", _exr(), set(), {}, []),
        ("rgb.exr", _exr((("B", 1), ("G", 1), ("R", 1))), set(), {}, []),
        ("big.exr", _exr(width=8, height=16), {"png.max_side"}, {"max_side": 8}, []),
        ("magic.exr", b"\x76\x2f\x31\x02" + bytes(8), {"exr.format"}, {}, []),
        ("noattr.exr", _exr()[:40], {"exr.format"}, {}, []),
        ("ggx.md", "# GGX\nD(h) = a^2 / (pi ((n.h)^2 (a^2 - 1) + 1)^2)\n", set(), {}, []),
        ("empty.md", "  \n", {"formula.format"}, {}, []),
        ("bad.formula.json", "[1, 2]", {"formula.format"}, {}, []),
        ("good.mtlx", '<?xml version="1.0"?><materialx version="1.39"></materialx>', set(), {}, []),
        ("old.mtlx", '<?xml version="1.0"?><materialx version="1.38"></materialx>', {"mtlx.version"}, {}, []),
        ("broken.mtlx", "<materialx", {"mtlx.xml"}, {}, []),
    ]
    normal_meta = {"color_space": "linear", "usage": "normal", "normal_y": "+Y_opengl"}
    sidecars = {
        "good_normal.png": normal_meta, "filters_normal.png": normal_meta, "normal16.png": normal_meta, "black_normal.png": normal_meta,
        "srgb_normal.png": normal_meta, "odd.png": {"color_space": "srgb", "usage": "base_color"},
        "empty.png": {"color_space": "srgb", "usage": "base_color"},
        "npot.png": {"color_space": "srgb", "usage": "base_color"},
        "big.png": {"color_space": "srgb", "usage": "base_color"},
        "res.png": {"color_space": "srgb", "usage": "base_color"},
        "albedo_linear.png": {"color_space": "linear", "usage": "base_color"},
        "normal_noy.png": {"color_space": "linear", "usage": "normal"},
        "sheet.png": {"color_space": "srgb", "usage": "ui"},
    }
    failures = []

    def run(name: str, rep: Report, expected: set) -> None:
        errors = {d["rule"] for d in rep.diags if d["severity"] == "error"}
        got = errors | {d["rule"] for d in rep.diags if d["severity"] == "warning"}
        if not expected and errors:
            failures.append(f"{name}: expected no errors, got {sorted(errors)}")
        if not expected <= got:
            failures.append(f"{name}: expected {sorted(expected)}, got {sorted(got)}")
        if any(not d["fix_hint"] or not re.fullmatch(r"AL0[01][0-9]", d["al"]) for d in rep.diags):
            failures.append(f"{name}: diagnostic without fix_hint or AL id")

    def write(path: Path, content) -> None:
        if isinstance(content, dict):
            path.write_text(json.dumps(content), encoding="utf-8")
        elif isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_bytes(content)

    with tempfile.TemporaryDirectory() as tmp:
        for name, content, expected, opts, extra in cases:
            case_dir = Path(tmp) / name.replace(".", "_")
            case_dir.mkdir()
            write(case_dir / name, content)
            for extra_name, extra_content in extra:
                write(case_dir / extra_name, extra_content)
            for f in [name] + [e[0] for e in extra]:
                if f in sidecars:
                    write(case_dir / (f + ".meta.json"), sidecars[f])
            if name in RAW_PNGS:
                (case_dir / name).write_bytes(_png_raw(8, 8, *RAW_PNGS[name]))
            run(name, lint_paths([str(case_dir)], opts), expected)
        if lint_paths([str(Path(tmp) / "nope")]).errors != 1:
            failures.append("all-missing paths must be an error")
        # A file named explicitly that no linter handles fails (a plain .json brief target cannot pass vacuously);
        # inside a directory it is only skipped.
        plain = Path(tmp) / "plain"
        plain.mkdir()
        write(plain / "mat.json", {"parameters": {"base_metalness": 7}})
        run("explicit mat.json", lint_paths([str(plain / "mat.json")]), {"lint.unsupported"})
        if lint_paths([str(plain)]).errors:
            failures.append("unlinted file inside a directory must be skipped, not an error")
        # Brief-aware linting: the brief's color_spaces, normal_map_y and budgets apply to its target_path.
        root = Path(tmp) / "repo"
        (root / ".engine" / "briefs").mkdir(parents=True)
        raw_dir = root / "assets" / "raw"
        raw_dir.mkdir(parents=True)
        write(raw_dir / "albedo.png", _png(8, 8))
        write(raw_dir / "albedo.png.meta.json", {"color_space": "srgb", "usage": "base_color"})
        write(raw_dir / "nrm.png", _png(8, 8, fill=flat_normal))
        write(raw_dir / "nrm.png.meta.json", normal_meta)
        write(raw_dir / "terrain.exr", _exr((("B", 1), ("G", 1), ("R", 1))))
        write(raw_dir / "rig.gltf", _gltf(tri, weights=[(0.2, 0.2, 0.2, 0.2)] * 3, joints=j0, skin_joints=8,
                                          weights1=[(0.1, 0.1, 0.0, 0.0)] * 3, joints1=[(4, 5, 0, 0)] * 3))
        briefs = [("assets/raw/albedo.png", {"base_color": "linear"}, "+Y_opengl", {}),
                  ("assets/raw/nrm.png", {"normal": "linear"}, "-Y_directx", {}),
                  ("assets/raw/rig.gltf", {}, "+Y_opengl", {"max_influences": 8}),
                  ("assets/raw/terrain.exr", {"height": "linear"}, "+Y_opengl", {})]
        for i, (target, spaces, ny, budgets) in enumerate(briefs, 1):
            write(root / ".engine" / "briefs" / f"AB-{i:04d}.json",
                  {"brief_id": f"AB-{i:04d}", "target_path": target, "color_spaces": spaces, "budgets": budgets,
                   "conventions": {"normal_map_y": ny},
                   "format": "heightfield_exr" if target.endswith(".exr") else "png"})
        write(root / ".engine" / "briefs" / "AB-0001.round1.json", {"errors": 1})
        bdir = root / ".engine" / "briefs"
        run("brief color space", lint_paths([str(raw_dir / "albedo.png")], None, bdir), {"png.color_space"})
        run("brief normal_y", lint_paths([str(raw_dir / "nrm.png")], None, bdir), {"png.normal_y"})
        run("brief max_influences 8", lint_paths([str(raw_dir / "rig.gltf")], None, bdir), set())
        run("no brief: 4 influences", lint_paths([str(raw_dir / "rig.gltf")]), {"gltf.skin_influences"})
        run("brief heightfield channels", lint_paths([str(raw_dir / "terrain.exr")], None, bdir), {"exr.format"})
    if failures:
        for f in failures:
            print(f"SELFTEST FAIL: {f}", file=sys.stderr)
        return 1
    print(f"asset_lint selftest: ok ({len(cases) + 9} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
