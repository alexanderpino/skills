#!/usr/bin/env python3
"""Deterministic procedural test content (stdlib only, Python >= 3.9).

Writes a small, byte-identical set of assets that exercise every content convention the engine
relies on, so the asset linter, the future cooker and the renderer have known-good inputs before any
external content exists:

  calibration_spheres.glb      5 x 5 UV spheres (roughness down the rows, metalness across the columns),
                               normals + analytic MikkTSpace-compatible tangents, laid out in the XY plane.
  normal_plane.glb             2 m x 2 m plane in XZ facing +Y, TANGENT (1,0,0,+1), uses normal_bumps.png.
  normal_bumps.png             64 x 64 tangent-space normal map, +Y_opengl, linear (+ .meta.json).
  skinned_cylinder.glb         2 m cylinder along +Y, 3-joint chain, inverse bind matrices, 1 s bend loop.
  checker_base_color.png       64 x 64 sRGB checker (sRGB chunk) (+ .meta.json).
  checker_orm.png              64 x 64 linear occlusion/roughness/metalness (+ .meta.json).
  font_atlas.png/.atlas.json   128 x 64 grayscale mask atlas of ASCII 32-126 from an embedded 5 x 7 font
                               (glyph rects in the asset_lint *.atlas.json format).
  tone_440hz.wav               0.5 s 440 Hz sine, 48 kHz 16-bit mono, 5 ms fades.
  noise_burst.wav              0.25 s white noise from PCG32 (seed 42, stream 54), linear decay.
  log_sweep.wav                1 s logarithmic sweep 20 Hz -> 20 kHz.
  manifest.json                file list with byte sizes and SHA-256.

Why byte-identical: goldens, cache keys and the asset_lint gate must not change between hosts.
So the script avoids every source of platform variance: trigonometry and exp are evaluated with
fixed polynomial code on IEEE doubles (CPython's + - * / and sqrt are correctly rounded, the libm
sin/cos/exp are not guaranteed to be), PNGs use stored (uncompressed) deflate blocks so the zlib
version cannot change the bytes, and JSON is emitted with fixed key order and separators.

Usage:
  procedural_assets.py --out DIR [--lint-with PATH/asset_lint.py] [--verify-deterministic]
Exit codes: 0 ok, 1 lint errors or non-determinism detected, 2 usage error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

PI = float.fromhex("0x1.921fb54442d18p+1")
TWO_PI = float.fromhex("0x1.921fb54442d18p+2")
LN_1000 = float.fromhex("0x1.ba18a998fffa0p+2")
LN_2 = float.fromhex("0x1.62e42fefa39efp-1")


# --------------------------------------------------------------------- deterministic math

def det_sin(x: float) -> float:
    """sin(x) from range reduction + Taylor series; identical bits on every IEEE host."""
    k = round(x / TWO_PI)
    r = x - k * TWO_PI
    if r > PI / 2:
        r = PI - r
    elif r < -PI / 2:
        r = -PI - r
    r2 = r * r
    term, acc = r, r
    for n in range(1, 12):
        term = -term * r2 / ((2 * n) * (2 * n + 1))
        acc += term
    return acc


def det_cos(x: float) -> float:
    return det_sin(x + PI / 2)


def det_exp(x: float) -> float:
    """exp(x) = 2^k * exp(r), |r| <= ln2/2, Taylor series for exp(r)."""
    k = round(x / LN_2)
    r = x - k * LN_2
    term, acc = 1.0, 1.0
    for n in range(1, 20):
        term = term * r / n
        acc += term
    return acc * (2.0 ** k)


def det_sqrt(x: float) -> float:
    # IEEE 754 requires sqrt to be correctly rounded, so math.sqrt is bit-identical on every host.
    return math.sqrt(x)


def normalize(v: tuple[float, ...]) -> tuple[float, ...]:
    length = det_sqrt(sum(c * c for c in v))
    return tuple(c / length for c in v)


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


class Pcg32:
    """PCG32 (XSH RR), same constants as engine/core/random.h, so test noise matches the engine."""
    MULT = 6364136223846793005
    MASK = (1 << 64) - 1

    def __init__(self, seed: int, stream: int) -> None:
        self.state = 0
        self.inc = ((stream << 1) | 1) & self.MASK
        self.next_u32()
        self.state = (self.state + seed) & self.MASK
        self.next_u32()

    def next_u32(self) -> int:
        old = self.state
        self.state = (old * self.MULT + self.inc) & self.MASK
        xorshifted = (((old >> 18) ^ old) >> 27) & 0xFFFFFFFF
        rot = old >> 59
        return ((xorshifted >> rot) | (xorshifted << ((-rot) & 31))) & 0xFFFFFFFF


# ----------------------------------------------------------------------------- writers

def png_bytes(width: int, height: int, color_type: int, rows: list[bytes], srgb: bool) -> bytes:
    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)
    # Stored deflate blocks: no compressor involved, so the bytes cannot depend on the zlib build.
    out = bytearray(b"\x78\x01")
    pos = 0
    while True:
        block = raw[pos:pos + 65535]
        pos += len(block)
        final = 1 if pos >= len(raw) else 0
        out += bytes([final]) + struct.pack("<HH", len(block), len(block) ^ 0xFFFF) + block
        if final:
            break
    out += struct.pack(">I", zlib.adler32(raw) & 0xFFFFFFFF)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0))
    if srgb:
        data += chunk(b"sRGB", b"\x00")
    return data + chunk(b"IDAT", bytes(out)) + chunk(b"IEND", b"")


def wav_bytes(samples: list[float], rate: int = 48000) -> bytes:
    pcm = bytearray()
    for s in samples:
        v = max(-1.0, min(1.0, s))
        pcm += struct.pack("<h", int(round(v * 32767.0)))
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(pcm)) + bytes(pcm)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def json_bytes(doc: object) -> bytes:
    return (json.dumps(doc, indent=2, sort_keys=False) + "\n").encode("utf-8")


class GltfBuilder:
    def __init__(self) -> None:
        self.blob = bytearray()
        self.doc: dict = {"asset": {"version": "2.0", "generator": "procedural_assets.py"},
                          "accessors": [], "bufferViews": []}

    def _view(self, data: bytes, target: int | None) -> int:
        while len(self.blob) % 4:
            self.blob.append(0)
        view = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        self.blob += data
        self.doc["bufferViews"].append(view)
        return len(self.doc["bufferViews"]) - 1

    def accessor(self, values: list[tuple], kind: str, component: int, target: int | None = 34962,
                 minmax: bool = False) -> int:
        fmt = {5126: "f", 5121: "B", 5123: "H", 5125: "I"}[component]
        flat = [c for v in values for c in v]
        view = self._view(struct.pack("<" + fmt * len(flat), *flat), target)
        acc = {"bufferView": view, "componentType": component, "count": len(values), "type": kind}
        if minmax:
            n = len(values[0])
            rounded = [[f32(c) if component == 5126 else c for c in v] for v in values]
            acc["min"] = [min(v[k] for v in rounded) for k in range(n)]
            acc["max"] = [max(v[k] for v in rounded) for k in range(n)]
        self.doc["accessors"].append(acc)
        return len(self.doc["accessors"]) - 1

    def indices(self, idx: list[int]) -> int:
        return self.accessor([(i,) for i in idx], "SCALAR", 5123 if max(idx) < 65536 else 5125, 34963)

    def glb(self) -> bytes:
        while len(self.blob) % 4:
            self.blob.append(0)
        self.doc["buffers"] = [{"byteLength": len(self.blob)}]
        js = json.dumps(self.doc, separators=(",", ":")).encode("utf-8")
        js += b" " * ((4 - len(js) % 4) % 4)
        total = 12 + 8 + len(js) + 8 + len(self.blob)
        return (struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js
                + struct.pack("<II", len(self.blob), 0x004E4942) + bytes(self.blob))


def oriented(tri: tuple[int, int, int], pos: list[tuple], nrm: list[tuple]) -> tuple[int, int, int]:
    """Return the triangle wound counter-clockwise seen from outside (glTF front face).

    Why computed instead of hand-ordered: the winding is derived from the vertex normals, so a change
    to a parameterisation cannot silently flip faces inside-out.
    """
    a, b, c = (pos[i] for i in tri)
    u = [b[k] - a[k] for k in range(3)]
    v = [c[k] - a[k] for k in range(3)]
    face = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    avg = [sum(nrm[i][k] for i in tri) for k in range(3)]
    if sum(face[k] * avg[k] for k in range(3)) < 0:
        return (tri[0], tri[2], tri[1])
    return tri


# ------------------------------------------------------------------------------ meshes

def uv_sphere(radius: float, rings: int, segments: int):
    """UV sphere. Parameterisation p = (r sin t cos f, r cos t, -r sin t sin f) puts u = f/2pi increasing
    to the right when seen from +Z, and tangent = dp/du normalised; w = +1 because cross(N, T) points
    towards decreasing v (image up), which is the glTF/MikkTSpace bitangent convention."""
    pos, nrm, tan, uv = [], [], [], []
    for i in range(rings + 1):
        t = PI * i / rings
        st = 0.0 if i in (0, rings) else det_sin(t)
        ct = 1.0 if i == 0 else (-1.0 if i == rings else det_cos(t))
        for j in range(segments + 1):
            f = TWO_PI * j / segments
            sf, cf = det_sin(f), det_cos(f)
            n = (st * cf, ct, -st * sf)
            nrm.append(n)
            pos.append(tuple(radius * c for c in n))
            tan.append((-sf, 0.0, -cf, 1.0))
            u = (j + 0.5) / segments if i in (0, rings) else j / segments
            uv.append((u, i / rings))
    idx: list[int] = []
    row = segments + 1
    for i in range(rings):
        for j in range(segments):
            a, b, c, d = i * row + j, (i + 1) * row + j, (i + 1) * row + j + 1, i * row + j + 1
            # Pole rows would produce zero-area triangles (two vertices at the pole); skip those halves.
            if i != 0:
                idx.extend(oriented((a, b, d), pos, nrm))
            if i != rings - 1:
                idx.extend(oriented((d, b, c), pos, nrm))
    return pos, nrm, tan, uv, idx


def calibration_spheres() -> bytes:
    g = GltfBuilder()
    pos, nrm, tan, uv, idx = uv_sphere(0.4, 16, 32)
    attrs = {"POSITION": g.accessor(pos, "VEC3", 5126, minmax=True), "NORMAL": g.accessor(nrm, "VEC3", 5126),
             "TANGENT": g.accessor(tan, "VEC4", 5126), "TEXCOORD_0": g.accessor(uv, "VEC2", 5126)}
    ind = g.indices(idx)
    materials, meshes, nodes = [], [], []
    for row in range(5):
        for col in range(5):
            roughness, metallic = row / 4, col / 4
            materials.append({"name": f"r{row}_m{col}", "pbrMetallicRoughness": {
                "baseColorFactor": [0.8, 0.8, 0.8, 1.0], "metallicFactor": metallic, "roughnessFactor": roughness}})
            meshes.append({"name": f"sphere_r{row}_m{col}",
                           "primitives": [{"attributes": attrs, "indices": ind, "material": len(materials) - 1}]})
            nodes.append({"name": f"sphere_r{row}_m{col}", "mesh": len(meshes) - 1,
                          "translation": [(col - 2) * 1.0, (2 - row) * 1.0 + 2.5, 0.0]})
    g.doc.update({"materials": materials, "meshes": meshes, "nodes": nodes,
                  "scenes": [{"nodes": list(range(len(nodes)))}], "scene": 0})
    return g.glb()


def normal_plane() -> bytes:
    g = GltfBuilder()
    n = 4
    pos, nrm, tan, uv = [], [], [], []
    for i in range(n + 1):
        for j in range(n + 1):
            x, z = -1.0 + 2.0 * j / n, -1.0 + 2.0 * i / n
            pos.append((x, 0.0, z))
            nrm.append((0.0, 1.0, 0.0))
            # u grows along +X, v grows along +Z (image top at -Z): bitangent = cross(N, T) * w = -Z = image up.
            tan.append((1.0, 0.0, 0.0, 1.0))
            uv.append((j / n, i / n))
    idx = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = i * (n + 1) + j, (i + 1) * (n + 1) + j, (i + 1) * (n + 1) + j + 1, i * (n + 1) + j + 1
            idx.extend(oriented((a, b, c), pos, nrm))
            idx.extend(oriented((a, c, d), pos, nrm))
    attrs = {"POSITION": g.accessor(pos, "VEC3", 5126, minmax=True), "NORMAL": g.accessor(nrm, "VEC3", 5126),
             "TANGENT": g.accessor(tan, "VEC4", 5126), "TEXCOORD_0": g.accessor(uv, "VEC2", 5126)}
    g.doc.update({
        "materials": [{"name": "bumps", "normalTexture": {"index": 0},
                       "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.8, 0.8, 1.0], "metallicFactor": 0.0,
                                                "roughnessFactor": 0.5}}],
        "images": [{"uri": "normal_bumps.png"}], "samplers": [{}], "textures": [{"source": 0, "sampler": 0}],
        "meshes": [{"name": "normal_plane", "primitives": [{"attributes": attrs, "indices": g.indices(idx),
                                                            "material": 0}]}],
        "nodes": [{"name": "normal_plane", "mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    return g.glb()


def skinned_cylinder() -> bytes:
    g = GltfBuilder()
    height, radius, rings, segments, joints = 2.0, 0.15, 12, 16, 3
    seg_len = height / joints
    pos, nrm, jnt, wgt = [], [], [], []
    for i in range(rings + 1):
        y = height * i / rings
        s = min(int(y / seg_len), joints - 1)
        t = (y - s * seg_len) / seg_len
        if s == joints - 1:
            j4, w4 = (s, 0, 0, 0), (1.0, 0.0, 0.0, 0.0)
        else:
            j4, w4 = (s, s + 1, 0, 0), (1.0 - t, t, 0.0, 0.0)
        for j in range(segments + 1):
            f = TWO_PI * j / segments
            n = (det_cos(f), 0.0, -det_sin(f))
            nrm.append(n)
            pos.append((radius * n[0], y, radius * n[2]))
            jnt.append(j4)
            wgt.append(w4)
    idx = []
    row = segments + 1
    for i in range(rings):
        for j in range(segments):
            a, b, c, d = i * row + j, (i + 1) * row + j, (i + 1) * row + j + 1, i * row + j + 1
            idx.extend(oriented((a, b, c), pos, nrm))
            idx.extend(oriented((a, c, d), pos, nrm))
    attrs = {"POSITION": g.accessor(pos, "VEC3", 5126, minmax=True), "NORMAL": g.accessor(nrm, "VEC3", 5126),
             "JOINTS_0": g.accessor(jnt, "VEC4", 5121), "WEIGHTS_0": g.accessor(wgt, "VEC4", 5126)}
    ind = g.indices(idx)
    # Joint k sits at y = k * seg_len in bind pose, so its inverse bind matrix is a pure -y translation
    # (column-major, translation in the last column).
    ibm = [(1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, -k * seg_len, 0.0, 1.0)
           for k in range(joints)]
    ibm_acc = g.accessor(ibm, "MAT4", 5126, target=None)
    times = [(k / 4,) for k in range(5)]
    time_acc = g.accessor(times, "SCALAR", 5126, target=None, minmax=True)
    rots = []
    for (t,) in times:
        angle = 0.5 * det_sin(TWO_PI * t)
        rots.append((0.0, 0.0, det_sin(angle / 2), det_cos(angle / 2)))
    rot_acc = g.accessor(rots, "VEC4", 5126, target=None)
    g.doc.update({
        "meshes": [{"name": "skinned_cylinder", "primitives": [{"attributes": attrs, "indices": ind}]}],
        "nodes": [{"name": "skinned_cylinder", "mesh": 0, "skin": 0},
                  {"name": "joint_root", "children": [2]},
                  {"name": "joint_mid", "translation": [0.0, seg_len, 0.0], "children": [3]},
                  {"name": "joint_tip", "translation": [0.0, seg_len, 0.0]}],
        "skins": [{"joints": [1, 2, 3], "inverseBindMatrices": ibm_acc, "skeleton": 1}],
        "animations": [{"name": "bend_loop",
                        "samplers": [{"input": time_acc, "output": rot_acc, "interpolation": "LINEAR"}],
                        "channels": [{"sampler": 0, "target": {"node": 2, "path": "rotation"}},
                                     {"sampler": 0, "target": {"node": 3, "path": "rotation"}}]}],
        "scenes": [{"nodes": [0, 1]}], "scene": 0})
    return g.glb()


# ---------------------------------------------------------------------------- textures

def to_u8(x: float) -> int:
    return max(0, min(255, int(x * 255.0 + 0.5)))


def normal_bumps_png() -> bytes:
    size, cell = 64, 16
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            # Hemispherical bump per cell; gradient in image space with y measured upwards so the
            # green channel encodes +Y_opengl (image up = +bitangent).
            cx = (px % cell) + 0.5 - cell / 2
            cy = -((py % cell) + 0.5 - cell / 2)
            r2 = (cx * cx + cy * cy) / ((cell / 2 - 1) ** 2)
            if r2 < 1.0:
                h = det_sqrt(1.0 - r2)
                dx, dy = -cx / ((cell / 2 - 1) ** 2 * h + 1e-3), -cy / ((cell / 2 - 1) ** 2 * h + 1e-3)
                n = normalize((-dx * 3.0, -dy * 3.0, 1.0))
            else:
                n = (0.0, 0.0, 1.0)
            row += bytes(to_u8(c * 0.5 + 0.5) for c in n)
        rows.append(bytes(row))
    return png_bytes(size, size, 2, rows, srgb=False)


def checker_pngs() -> tuple[bytes, bytes]:
    size, cell = 64, 8
    base, orm = [], []
    for y in range(size):
        b_row, o_row = bytearray(), bytearray()
        for x in range(size):
            on = ((x // cell) + (y // cell)) % 2 == 0
            b_row += bytes((230, 230, 230) if on else (40, 90, 200))
            o_row += bytes((255, 64 if on else 200, 0 if on else 255))
        base.append(bytes(b_row))
        orm.append(bytes(o_row))
    return png_bytes(size, size, 2, base, srgb=True), png_bytes(size, size, 2, orm, srgb=False)


# 5 x 7 font, ASCII 32..126, five column bytes per glyph, bit 0 = top row.
FONT_5X7 = bytes.fromhex(
    "0000000000" "00005f0000" "0007000700" "147f147f14" "242a7f2a12" "2313086462" "3649552250" "0005030000"
    "001c224100" "0041221c00" "082a1c2a08" "08083e0808" "0050300000" "0808080808" "0060600000" "2010080402"
    "3e5149453e" "00427f4000" "4261514946" "2141454b31" "1814127f10" "2745454539" "3c4a494930" "0171090503"
    "3649494936" "064949291e" "0036360000" "0056360000" "0008142241" "1414141414" "4122140800" "0201510906"
    "324979413e" "7e1111117e" "7f49494936" "3e41414122" "7f4141221c" "7f49494941" "7f09090101" "3e41415132"
    "7f0808087f" "00417f4100" "2040413f01" "7f08142241" "7f40404040" "7f0204027f" "7f0408107f" "3e4141413e"
    "7f09090906" "3e4151215e" "7f09192946" "4649494931" "01017f0101" "3f4040403f" "1f2040201f" "7f2018207f"
    "6314081463" "0304780403" "6151494543" "00007f4141" "0204081020" "41417f0000" "0402010204" "4040404040"
    "0001020400" "2054545478" "7f48444438" "3844444420" "384444487f" "3854545418" "087e090102" "081454543c"
    "7f08040478" "00447d4000" "2040443d00" "007f102844" "00417f4000" "7c04180478" "7c08040478" "3844444438"
    "7c14141408" "081414187c" "7c08040408" "4854545420" "043f444020" "3c4040207c" "1c2040201c" "3c4030403c"
    "4428102844" "0c5050503c" "4464544c44" "0008364100" "00007f0000" "0041360800" "0201020402")


def font_atlas() -> tuple[bytes, bytes]:
    width, height, cell_w, cell_h, cols = 128, 64, 8, 8, 16
    pixels = [[0] * width for _ in range(height)]
    glyphs = []
    for g in range(95):
        ox, oy = (g % cols) * cell_w, (g // cols) * cell_h
        for col in range(5):
            bits = FONT_5X7[g * 5 + col]
            for r in range(7):
                if bits >> r & 1:
                    pixels[oy + r][ox + col] = 255
        glyphs.append({"code": 32 + g, "x": ox, "y": oy, "w": 5, "h": 7, "advance": 6})
    png = png_bytes(width, height, 0, [bytes(r) for r in pixels], srgb=False)
    meta = {"image": "font_atlas.png", "width": width, "height": height, "line_height": 8, "baseline": 7,
            "first_code": 32, "last_code": 126, "glyphs": glyphs}
    return png, json_bytes(meta)


# ------------------------------------------------------------------------------- audio

RATE = 48000


def fade(samples: list[float], ms: float = 5.0) -> list[float]:
    n = int(RATE * ms / 1000)
    out = list(samples)
    for i in range(min(n, len(out))):
        g = i / n
        out[i] *= g
        out[-1 - i] *= g
    return out


def tone() -> bytes:
    n = RATE // 2
    return wav_bytes(fade([0.5 * det_sin(TWO_PI * 440.0 * i / RATE) for i in range(n)]))


def noise_burst() -> bytes:
    rng = Pcg32(42, 54)
    n = RATE // 4
    return wav_bytes(fade([0.5 * (rng.next_u32() / 2147483648.0 - 1.0) * (1.0 - i / n) for i in range(n)]))


def log_sweep() -> bytes:
    n, f = RATE, 20.0
    # f multiplies by a constant ratio each sample so it reaches 20 kHz (1000x) after one second;
    # the phase is accumulated and wrapped, which keeps det_sin's argument small.
    ratio = det_exp(LN_1000 / n)
    phase, out = 0.0, []
    for _ in range(n):
        out.append(0.5 * det_sin(phase))
        phase += TWO_PI * f / RATE
        if phase >= TWO_PI:
            phase -= TWO_PI
        f *= ratio
    return wav_bytes(fade(out))


# ------------------------------------------------------------------------------ driver

def generate() -> dict[str, bytes]:
    base_png, orm_png = checker_pngs()
    atlas_png, atlas_json = font_atlas()
    files = {
        "calibration_spheres.glb": calibration_spheres(),
        "normal_plane.glb": normal_plane(),
        "normal_bumps.png": normal_bumps_png(),
        "normal_bumps.png.meta.json": json_bytes({"color_space": "linear", "usage": "normal", "normal_y": "+Y_opengl"}),
        "skinned_cylinder.glb": skinned_cylinder(),
        "checker_base_color.png": base_png,
        "checker_base_color.png.meta.json": json_bytes({"color_space": "srgb", "usage": "base_color"}),
        "checker_orm.png": orm_png,
        "checker_orm.png.meta.json": json_bytes({"color_space": "linear", "usage": "orm"}),
        "font_atlas.png": atlas_png,
        "font_atlas.png.meta.json": json_bytes({"color_space": "linear", "usage": "mask"}),
        "font_atlas.atlas.json": atlas_json,
        "tone_440hz.wav": tone(),
        "noise_burst.wav": noise_burst(),
        "log_sweep.wav": log_sweep(),
    }
    manifest = {"generator": "procedural_assets.py", "files": [
        {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in sorted(files.items())]}
    files["manifest.json"] = json_bytes(manifest)
    return files


def write(files: dict[str, bytes], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Generate deterministic procedural test assets")
    ap.add_argument("--out", required=True, help="output directory (e.g. build/procedural)")
    ap.add_argument("--lint-with", help="path to asset_lint.py; lint the output and fail on errors")
    ap.add_argument("--verify-deterministic", action="store_true",
                    help="generate twice (second run in a fresh directory) and require identical bytes")
    args = ap.parse_args(argv)
    files = generate()
    out = Path(args.out)
    write(files, out)
    print(f"procedural_assets: wrote {len(files)} files to {out}")
    rc = 0
    if args.verify_deterministic:
        with tempfile.TemporaryDirectory() as tmp:
            write(generate(), Path(tmp))
            diff = [n for n in sorted(files) if (Path(tmp) / n).read_bytes() != (out / n).read_bytes()]
        if diff:
            print(f"procedural_assets: NON-DETERMINISTIC output: {', '.join(diff)}", file=sys.stderr)
            rc = 1
        else:
            print("procedural_assets: second generation byte-identical")
    if args.lint_with:
        lint = subprocess.run([sys.executable, args.lint_with, str(out)], check=False)
        if lint.returncode != 0:
            print(f"procedural_assets: asset_lint exited {lint.returncode}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
