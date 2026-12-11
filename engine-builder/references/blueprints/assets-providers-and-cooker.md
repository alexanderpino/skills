# Assets, Providers and Cooker — Blueprint

> **Load when:** the first milestone that needs content beyond M0's procedural placeholders (it lists
> `assets-providers-and-cooker` and gates `asset_lint`), any milestone with non-empty `required_capabilities`, and any
> milestone whose `asset_lint`, `visual` or load-time `perf` gate fails on content ·
> **Module paths:** `engine/assets/`, `engine/io/`, `engine/tools/`, `tools/asset-pipeline/` ·
> **Tiers:** `tier1_indie`, `tier2_aa`, `tier3_aaa` (DirectStorage, cluster LOD, virtual texturing are tier3-only) ·
> **Prerequisite blueprints:** `core-memory-and-cpp23` (`Handle<Tag>`, `Result<T>`), `jobs-and-threading` (I/O pool).

Iteration speed first, throughput second, size third; the pipeline is a deterministic, content-addressed compiler that
never trusts its inputs. `engine/assets/` + `engine/io/` → `engine_systems` (rank 2); `engine/tools/` → host-only
`engine_cook` linking `engine_core`; watchers/file mapping → `engine_pal`; `tools/asset-pipeline/` = stdlib Python.

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| Texture container | KTX2 + UASTC (transcode on load) | KTX2 BC7 / ASTC cooked per platform | same + virtual-texture tiles 128×128 (+4 px border) | per-platform BC7/ASTC when `target_platforms` span ≤ 2 block-format families (BC, ASTC): one cook per family, zero load-time transcode | uncompressed RGBA8 KTX2 |
| Mesh pipeline | cgltf → meshoptimizer (cache/overdraw/fetch, 4 LODs) | + meshlets 64/124 | + `clusterlod.h` cluster DAG | meshlets when the HAL reports mesh shaders and the slice needs GPU-driven culling | LODs only, no meshlets |
| Materials | OpenPBR 1.1 JSON params | OpenPBR 1.1 JSON or MaterialX 1.39 `.mtlx` | MaterialX 1.39 graphs + OpenPBR surface | `.mtlx` when ≥ 1 material needs a node graph | flattened OpenPBR JSON (graph baked to textures) |
| DDC | local, BLAKE3-keyed | local + shared read-through (NAS/object store) | shared + build-farm workers | shared DDC when ≥ 3 people cook the same content | local only |
| Streaming I/O | I/O pool + `pread` / `ReadFile` | + mmap'd paks (desktop/mobile only) | + DirectStorage 1.4 (Windows) | DirectStorage when load traces show CPU decompression > 30% of load wall time | CPU zstd on I/O threads |
| 2D content | PNG+JSON atlases → KTX2 RGBA8/BC7 | same | same | — | raw PNG (dev only) |
| Standalone XR / mobile | ASTC 4×4 / 6×6, no BCn | same | same | — | uncompressed RGBA8 KTX2 |

## 1. Content boundary and directory contract

```
art_source/<dir>/   tool-native project files, kept by providers; NEVER read by runtime or cooker
      │  provider export (one file per brief: brief.target_path, + <target>.meta.json sidecar for PNG)
assets/raw/         interchange only: .glb/.gltf, *.openpbr.json, MaterialX 1.39 .mtlx, PNG/EXR, PNG + *.atlas.json, PCM .wav, .ttf/.otf
      │  asset_lint (blocking) → asset_cooker.py + engine_cook (deterministic, DDC-keyed); GUIDs: assets/asset_guids.json
assets/cooked/<platform>/<ab>/<cd>/<64-hex key>.bin + manifest.json (GUID → key, output hash, type, dep GUIDs) + reload.json
      │  engine/io (async reads, hash-verified)
runtime: AssetTable (stable GUID → Handle<Tag>)
```

Conventions every provider and every check uses (glTF 2.0 already mandates the first four):

| Convention | Value | Enforced by |
| --- | --- | --- |
| Up / handedness / unit | +Y up, right-handed, 1 unit = 1 m | AL001, AL002 |
| Front of a glTF asset | providers always export glTF-conformant +Z front (never pre-rotated); brief `forward_axis` is the engine's runtime forward (builder_ctl: `-Z`) — the cook bakes `R_y(π)` once when it is `-Z` and records it in cook params (DDC key) | cook params |
| Tangents | MikkTSpace; `TANGENT.w ∈ {−1,+1}`; bitangent `B = w · (N × T)` | AL003 |
| Normal maps | `+Y_opengl` canonical (glTF: +X right, +Y up, +Z out); `-Y_directx` converted at cook: `G' = 1 − G` (8-bit `255 − g`, 16-bit `65535 − g`, float `−g` on decoded `[−1,1]`) | AL005 |
| Skinning | ≤ 4 influences (`max_influences` 8 only by brief), weights normalised | AL006, AL007 |
| Colour space | brief `color_spaces` (defaults: `base_color`, emissive, UI sRGB; normal, ORM, metal, rough, height, masks Linear), recorded by the provider in `<file>.png.meta.json` | AL011 |
| Audio | PCM `.wav`, 44 100 or 48 000 Hz, 1–2 channels | AL014 |

Invariants: shipping runtime never opens `art_source/` or `assets/raw/` (dev builds read `assets/raw/` only on rung 2);
a provider writes exactly `brief.target_path` (+ its `.meta.json` sidecar for PNG) under `assets/raw/` (AL018); no
DCC-native format enters `assets/raw/`.

## 2. Asset Request Brief lifecycle (tool-agnostic)

```
builder_ctl.py brief --role R --target-path assets/raw/<path> --format F [--max-triangles N] [--resolution W H]
   │ writes .engine/briefs/AB-NNNN.json (schema asset-request-brief); provider_id = highest-priority binding of R in
   │ .engine/content-providers.json whose formats_out ∋ F
   ▼
provider by kind: sibling_skill(80) | mcp_tool(70) | cli(60) | agent_role(50) | procedural_fallback(0)
   │ writes brief.target_path (PNG: + sidecar; + optional art_source/<dir>/ project), nothing else
   ▼
brief.lint_cmd = asset_lint.py <target_path> --briefs .engine/briefs --json  ── 0 errors ──► cook ► commit
   │ errors
   ▼
.engine/briefs/AB-NNNN.round<r>.json (diagnostics) ─► same provider, re-export   (r = 1..3)
   │ round 3 still failing
   ▼
procedural_fallback: python3 tools/asset-pipeline/procedural_assets.py → lint → cook; builder_ctl log records the downgrade
```

- The builder hands the provider the brief path, nothing tool-specific; provider choice is data (`content-providers.json`),
  never a product name in code or prompts. `agent_role` = a content-capable host role invoked as a subagent with the brief.
- Max 3 rounds per brief; round 4 is always `procedural_fallback`, which is lint-clean by construction and deterministic
  (`procedural_assets.py --out DIR --lint-with tools/validators/asset_lint.py --verify-deterministic`).
- A binding's `verified` turns true only after one of its exports passed lint. The round file is the `lint_cmd` JSON
  plus the brief fields; `errors`/`warnings` are counts (what `verify.py` reads), each diagnostic names its table row:

```json
{"brief_id": "AB-0007", "round": 2, "provider_id": "cli:mesh-tool", "files_checked": 1, "files_skipped": 0,
 "errors": 1, "warnings": 0, "diagnostics": [{"file": "assets/raw/chars/hero.glb", "rule": "gltf.skin_weights",
 "al": "AL006", "severity": "error", "message": "mesh 0 ('hero') primitive 0: 113 vertex weight set(s) do not sum to 1 +/- 0.001",
 "fix_hint": "Normalise skin weights on export (sum of all influences = 1)."}]}
```

## 3. `asset_lint` rules (`tools/validators/asset_lint.py`, shipped by M0; stdlib only, `--json`, exit 1 on any error)

M0 implements every row below except AL018 (the builder's git check); a milestone extends the linter (with a
`--selftest` case per rule) instead of weakening a row. `--briefs .engine/briefs` (default when present) applies the
brief of the linted `target_path`: its budgets, `color_spaces` and `normal_map_y`; without a brief the CLI defaults hold.

| Rule | Check (exact) | Severity | Diagnostic `rule` |
| --- | --- | --- | --- |
| AL000 validity | container, version, accessor/index bounds, POSITION min/max, animation times, referenced files, PNG CRC/IHDR, EXR header, font magic, XML; a file named explicitly that no checker handles | error | `gltf.container` … `lint.unsupported` |
| AL001 unit scale | asset extent `e = max(extent)` of the union of all POSITION boxes (once per file, so a 2 cm eye in a 1.8 m body passes); `--expected-size s`: error if `e > 10·s` or `e < s/10` (cm/mm exports land at 100×/1000×); else warn if `e ∉ [0.01, 1000]` m | error / warn | `gltf.unit_scale` |
| AL002 up axis | Z-extent > 2× both X and Y extents ⇒ warn "Z-up export" (heuristic) | warn | `gltf.up_axis` |
| AL003 tangents | unit `NORMAL` (1e-3); `w ∈ {−1, +1}`; `abs(‖t.xyz‖ − 1) ≤ 1e-3`; `abs(n·t) ≤ 1e-3`; missing `TANGENT` with a normal texture ⇒ error (export MikkTSpace) | error | `gltf.normal_length`, `gltf.tangent_*` |
| AL004 normal map | decode `n = 2c − 1` (≤ 65 k texels sampled); ≥ 99% satisfy `abs(‖n‖ − 1) ≤ 0.1` and mean `n.z > 0` (fails for sRGB-encoded or non-normal images) | error | `png.normal_decode` |
| AL005 Y convention | sidecar `normal_y` declared and equal to brief `normal_map_y`; `-Y_directx` ⇒ cook flips G (warn); never guessed from file names | error / warn | `png.normal_y` |
| AL006 weights | every `w ≥ 0` and finite; `abs(Σw − 1) ≤ 1e-3` (float); normalised ints: `w = q/qmax` (255 or 65535), tolerance `k/(2·qmax)` for `k` components (½ LSB each) | error | `gltf.skin_weights` |
| AL007 influences | count of `w > 0` over `WEIGHTS_0/1` ≤ `max_influences` (default 4; 8 only by brief) | error | `gltf.skin_influences` |
| AL008 joints | joint index < `skin.joints` length; joint count ≤ `max_bones` | error | `gltf.skin_joints`, `gltf.bone_count` |
| AL009 manifold | on position-welded vertices: each undirected edge in ≤ 2 triangles; each directed edge ≤ 1 (consistent winding); `--watertight` ⇒ every edge exactly 2 | error | `gltf.non_manifold`, `gltf.winding`, `gltf.not_watertight` |
| AL010 degenerate | `i0 ≠ i1 ≠ i2 ≠ i0` and `½‖(b−a)×(c−a)‖ > 1e-12` m²; a triangle primitive with zero triangles | error | `gltf.degenerate_triangles`, `gltf.empty` |
| AL011 colour space | sidecar `color_space` = brief `color_spaces[usage]` (else the usage default); sRGB/iCCP chunk on Linear or a contradicting `gAMA` | error | `png.sidecar`, `png.color_space` |
| AL012 dimensions | non-zero; `w % 4 == 0 && h % 4 == 0` (UI: warn); non-power-of-two warns; max side ≤ 4096 (`--max-texture-side`, LargeVT by ADR); equals `budgets.resolution` when set | error | `png.dimensions` … `png.resolution` |
| AL013 budgets | triangles ≤ `max_triangles` (brief it per category: character 80 000, prop 15 000, FX 5 000); ≤ 8 materials per mesh | error | `gltf.triangle_budget`, `gltf.material_slots` |
| AL014 audio | RIFF/WAVE PCM 16/24 or float32; rate ∈ {44 100, 48 000}; 1–2 channels; consistent chunk sizes (durations: brief acceptance) | error | `wav.*` |
| AL015 names | no `untitled`, `test`, `new_material[_N]` (optionally numbered) node, mesh, material or image names | warn | `names.placeholder` |
| AL016 finite | every float vertex attribute and material parameter finite (no NaN, ±Inf) | error | `gltf.non_finite`, `openpbr.non_finite` |
| AL017 material ranges | OpenPBR weights/colours/metalness/roughness ∈ [0, 1]; `specular_ior ≥ 1`; unknown names warn | error | `openpbr.range`, `openpbr.param` |
| AL018 boundary | `git status --porcelain assets/raw` lists only `target_path` (+ its PNG sidecar / sibling textures named in the brief) | error | builder, not linted |
| AL019 atlas | `*.atlas.json` rects integer, inside the image `image` names (declared size = IHDR), pairwise non-overlapping; every `frames` entry has `pivot ∈ [0,1]²` | error | `atlas.*` |

Reference implementations agents get wrong most often: `check_skinning` (AL006/AL007) and `check_topology`
(AL009/AL010) in `asset_lint.py`; read them before extending the linter. Cook-time checks the importer adds under the
same IDs: one image bound to an sRGB slot and a Linear slot ⇒ error (AL011); BCn / ASTC 4×4 targets need `w, h % 4 == 0`
(AL012); `skeletal_anim_3d` rest-pose Y-extent ≥ max(X, Z)-extent else warn (AL002); audio duration within the brief
budget and animation clips ≤ 60 s, longer ones stream (AL014).

## 4. Ingestion: glTF 2.0 (cgltf) and materials

```cpp
// engine/tools/src/gltf_import.cpp — host tool only (engine_cook); never linked into engine_app.
#include <cgltf.h>
#include <memory>
#include <engine/core/result.h>

namespace engine::tools {
using core::ErrorCode;
using GltfPtr = std::unique_ptr<cgltf_data, decltype(&cgltf_free)>;

[[nodiscard]] core::Result<GltfPtr> load_gltf(const char* path) noexcept {
  cgltf_options options{};
  cgltf_data* raw = nullptr;
  if (cgltf_parse_file(&options, path, &raw) != cgltf_result_success)
    return core::make_error(ErrorCode::ParseError, "gltf: parse failed");
  GltfPtr data(raw, &cgltf_free);
  if (cgltf_load_buffers(&options, data.get(), path) != cgltf_result_success)
    return core::make_error(ErrorCode::IoError, "gltf: buffer load failed");
  if (cgltf_validate(data.get()) != cgltf_result_success)
    return core::make_error(ErrorCode::ParseError, "gltf: validation failed");
  return data;
}
}  // namespace engine::tools
```

- Accept `.glb` and `.gltf` with external buffers only inside `assets/raw/`; reject `uri` that escapes the directory,
  data URIs > 16 MiB, and any extension in `extensionsRequired` the importer does not implement (error, not ignore).
- Material interchange is OpenPBR 1.1 parameters (JSON) or MaterialX 1.39 `.mtlx` (parsed with the MaterialX library in
  `engine_cook`, tier2+). glTF core PBR maps: `base_color ← baseColorFactor·texture.rgb`, `geometry_opacity ← alpha`,
  `base_metalness ← metallicFactor·B`, `specular_roughness ← roughnessFactor·G`, `emission_color ← emissiveFactor`.
  The BRDF evaluation, energy compensation and emission-unit conversion belong to the `pbr_math` capability role
  (brief format `reference_formula`); this domain only moves parameters and validates ranges (AL017).
- Unknown OpenPBR parameter names warn (misspelt or newer than the pinned list): the warning goes back to the provider
  as a round; extend `OPENPBR` in `asset_lint.py` when the pinned spec moves (re-probe the 1.1 names then).

## 5. DDC key and the incremental DAG cooker

`key = BLAKE3(input bytes ‖ cook params ‖ tool versions ‖ platform)`, where *input bytes* = source file bytes followed
by the sorted `(dep_guid, dep_output_hash)` list, *cook params* = canonical JSON (sorted keys, no whitespace), *tool
versions* = cooker identity + backend identity + every external tool version string (meshoptimizer, KTX-Software, shader
compiler). Each field is framed `u64 little-endian length ‖ bytes` so concatenations cannot collide.

```cpp
// engine/tools/src/ddc_key.cpp — BLAKE3 official C API (vcpkg port "blake3").
#include <blake3.h>
#include <array>
#include <cstdint>
#include <span>
#include <string_view>

namespace engine::tools {
using DdcKey = std::array<std::uint8_t, BLAKE3_OUT_LEN>;  // 32 bytes, printed as "blake3:<64 hex>"

inline void absorb(blake3_hasher& h, std::span<const std::uint8_t> bytes) noexcept {
  std::array<std::uint8_t, 8> len{};
  const std::uint64_t n = bytes.size();
  for (int i = 0; i < 8; ++i) len[i] = static_cast<std::uint8_t>(n >> (8 * i));
  blake3_hasher_update(&h, len.data(), len.size());
  blake3_hasher_update(&h, bytes.data(), bytes.size());
}
inline void absorb(blake3_hasher& h, std::string_view s) noexcept {
  absorb(h, std::span(reinterpret_cast<const std::uint8_t*>(s.data()), s.size()));
}

[[nodiscard]] inline DdcKey ddc_key(std::span<const std::uint8_t> input_bytes, std::string_view canonical_params,
                                    std::string_view tool_versions, std::string_view platform) noexcept {
  blake3_hasher h;
  blake3_hasher_init(&h);
  absorb(h, std::string_view{"engine-ddc/v1"});
  absorb(h, input_bytes);
  absorb(h, canonical_params);
  absorb(h, tool_versions);
  absorb(h, platform);
  DdcKey key{};
  blake3_hasher_finalize(&h, key.data(), key.size());
  return key;
}
}  // namespace engine::tools
```

Cooker invariants (orchestration: copy `assets/python/asset_cooker.py` to `tools/asset-pipeline/`, replace passthroughs;
it already implements every bullet and the §1 layout — blobs named by key, `manifest.json`, `reload.json`, prune):

- Identity: a GUID is a random 128-bit id assigned once, on first cook, into the committed `<repo>/assets/asset_guids.json`;
  moving a source moves its registry key (`--rename-guid OLD NEW`); CI cooks with `--frozen-guids`. The manifest and
  `reload.json` are published only after a cook without failures (the last good manifest stays live otherwise).
- Dependency graph is a DAG built at import; a cycle is a content bug ⇒ error naming the cycle. Topologically sort
  (Kahn), cook in parallel within a ready level; a failed dependency blocks its dependents with a named error.
- Backends receive immutable snapshots of the source and dependency artifacts, re-hashed after copy (a source changing
  mid-cook must not publish version-B output under version-A's key).
- Publish = write to a same-directory unique temp file, hash, `os.replace` (atomic on one filesystem). DDC `get`
  re-verifies the stored output hash; a mismatch discards the entry and re-cooks.
- Output is a pure function of the key: no timestamps, absolute paths, hostnames, thread-order or hash-map iteration
  order in blobs. Two cooks of one tree are byte-identical — otherwise the DDC thrashes.
- Keys are algorithm-prefixed (`blake3:`); tier1 stdlib-only tooling may use `sha256:`; one DDC root never mixes prefixes.
- Local DDC eviction (tier2+): `effectiveBudget = min(configuredMaxBytes, max(0, volumeCapacity − reservedFreeBytes))`;
  start LRU collection when usage > 0.90·effectiveBudget or free space < reserve; evict down to 0.75·effectiveBudget;
  access times live in the DDC index (never filesystem `atime`); pinned (active cook/editor/package) and temporary blobs
  are never evicted; blobs younger than the minimum residency age survive unless free space < reserve; export hit
  rate, bytes evicted, evicted-then-refetched.

## 6. Textures → KTX2

| Usage | Space | Desktop | Mobile / Switch 2 / standalone XR | tier1 universal |
| --- | --- | --- | --- | --- |
| base colour (+alpha) | sRGB | BC7 sRGB | ASTC 4×4 sRGB (6×6 large-coverage) | UASTC |
| normal | Linear | BC5 (RG; `z = √max(0, 1 − x² − y²)`) | ASTC 4×4 Linear | UASTC (normal mode) |
| ORM / masks | Linear | BC7 (BC4 single channel) | ASTC 4×4 / 6×6 | UASTC |
| HDR sky / lightmap | Linear float | BC6H | ASTC HDR where the device reports it, else RGBA16F | UASTC HDR 4×4 |
| UI atlas | sRGB | RGBA8 or BC7 | RGBA8 or ASTC 4×4 | RGBA8 |

Bits per pixel: BC1 4, BC4 4, BC5 8, BC6H 8, BC7 8; ASTC `128 / (bw·bh)` ⇒ 4×4 8, 6×6 3.56, 8×8 2, 12×12 0.89; ETC2
4/8 is a GLES 3.0 legacy fallback only. Level size = `⌈w/bw⌉·⌈h/bh⌉·B` (B = 16 bytes for BC5/6H/7 and ASTC, 8 for
BC1/BC4); a full mip chain costs ≈ 4/3 of the base level.

- Mips at cook: albedo linearised → downsampled → re-encoded sRGB; normals renormalised per mip; alpha-tested masks use
  a coverage-preserving downsample (Castaño) so cut-outs do not shrink with distance.
- The KTX2 `vkFormat` and DFD transfer function carry sRGB vs Linear (`*_SRGB` vs `*_UNORM`); the brief's
  `color_spaces` is the only source of that decision: the provider copies it into the PNG sidecar, lint checks the
  sidecar against the brief, the cook reads the sidecar. PNG `sRGB`/`iCCP`/`gAMA` chunks never decide it (AL011
  errors only when one contradicts the sidecar).
- Commands (KTX-Software 4.4; confirm flag spellings with `ktx create --help` against the pinned version):
  `ktx create --format R8G8B8A8_SRGB --assign-tf srgb --generate-mipmap --encode uastc --zstd 18 in.png out.ktx2`;
  ASTC: `ktx create --format ASTC_4x4_SRGB_BLOCK --generate-mipmap in.png out.ktx2`; BC7: cook UASTC, then transcode with
  `ktx transcode --target bc7` (target list: probe at build time) or `ktxTexture2_TranscodeBasis(tex, KTX_TTF_BC7_RGBA, 0)`
  in `engine_cook`, then write the KTX2. `--assign-oetf` is deprecated in 4.4 (`--assign-tf` replaces it).

## 7. Meshes → meshoptimizer 1.0

Order matters: index (`meshopt_generateVertexRemap` + `meshopt_remapIndexBuffer/VertexBuffer`) → `meshopt_optimizeVertexCache`
→ `meshopt_optimizeOverdraw` with threshold `1.05f` (≤ 5% worse cache hit ratio) → `meshopt_optimizeVertexFetch` → quantise.
LODs: 4–6 levels via `meshopt_simplify(dst, idx, n, pos, vcount, stride, target_index_count, target_error,
meshopt_SimplifyLockBorder, &result_error)` at ≈ 50% triangles per step, UV seams and hard edges preserved; reject a LOD
whose screen-space error exceeds 4 px at 32×32 px coverage. One pass emits four products: render LODs, collision
proxy, meshlets, navmesh input.

Meshlets: `meshopt_buildMeshlets` with `max_vertices = 64`, `max_triangles = 124`, `cone_weight = 0.25f` (cone weight 0 when
cone culling is unused) + `meshopt_computeMeshletBounds`; trim the over-allocated arrays to the last meshlet's
`vertex_offset + vertex_count` and `triangle_offset + triangle_count·3`. 124 keeps triangle data 4-aligned; since
meshoptimizer v0.26 the divisible-by-4 rule is gone and the README recommends 64/126 on NVIDIA (HW cap 64 verts /
126 prims) — keep 124 unless captures say otherwise. Meshlets are the rasterisation unit; tier3 software-raster clusters
(`clusterlod.h` DAG, parent = simplification of children with locked shared boundaries — cracks are the #1 port bug)
group ≈ 128 triangles.

```cpp
#include <cstddef>
#include <cstdint>
#include <type_traits>

struct GpuMeshlet {                 // mirrored in the shared interop header (hal-rhi-and-shaders blueprint)
  std::uint32_t vertex_offset;
  std::uint32_t triangle_offset;
  std::uint8_t  vertex_count;       // <= 64
  std::uint8_t  triangle_count;     // <= 124
  std::uint8_t  pad[2];
  float         bounds_center[3];
  float         bounds_radius;
  std::int8_t   cone_axis[3];       // quantised
  std::int8_t   cone_cutoff;
};
static_assert(sizeof(GpuMeshlet) == 32 && alignof(GpuMeshlet) == 4);
static_assert(offsetof(GpuMeshlet, bounds_center) == 12 && offsetof(GpuMeshlet, cone_axis) == 28);
static_assert(std::is_trivially_copyable_v<GpuMeshlet>);

struct CookedVertex {               // 2–3× smaller than float32 attributes
  std::uint16_t pos[3];             // unorm16 with per-mesh scale/bias: p = bias + scale * q / 65535
  std::uint16_t pad;
  std::int16_t  normal_oct[2];      // octahedral, snorm16
  std::uint16_t uv[2];              // IEEE half (tiling UVs exceed unorm range)
  std::int8_t   tangent_quat[4];    // tangent frame as snorm8 quaternion; sign of w carries handedness
};
static_assert(sizeof(CookedVertex) == 20 && alignof(CookedVertex) == 2);
```

## 8. Shaders, audio, GPU decompression

- Shaders: same DDC (key includes compiler version + full flag list); toolchain, permutations, interop: `references/blueprints/hal-rhi-and-shaders.md`.
- Audio: PCM WAV in `assets/raw/`; cook measures integrated loudness (ITU-R BS.1770) into metadata so runtime applies
  gain without re-analysis; one target per platform (ASWG-R001: −23 LUFS ±2 LU; action titles often −16 to −18 LUFS).
  Opus for VO/ambience, PCM for stings < 1 s. Streamed format: 4 KB header (rate, channel map, loops, cues) + 64–128 KB
  independently decodable chunks; music > 10 MB always streams.
- DirectStorage 1.4 (Windows, tier3): GDeflate for lowest latency (GPU decompression), Zstd for ratio (GPU or CPU
  decompression), GACL 1.2 conditions BC textures at cook to compress better (preview listed BC1/BC3/BC4/BC5 — probe the
  final list at build time). Cooked layout must match the GPU layout (no CPU swizzle). Elsewhere: zstd on I/O threads;
  mmap paks only where VA space is plentiful (desktop/mobile, never consoles).

## 9. Fence-gated live hot-reload

```
pal watcher (inotify IN_CLOSE_WRITE|IN_MOVED_TO / ReadDirectoryChangesW / FSEvents)
  → debounce 100 ms (temp-file + rename saves collapse to one event) → asset_lint → cook-of-one (DDC)
  → I/O pool load + GPU upload → stage(guid, fresh) → frame boundary: apply() → retire(old, fence of last frame using it)
```

```cpp
#include <cstdint>
#include <deque>
#include <functional>
#include <unordered_map>
#include <vector>

struct AssetGuid {
  std::uint64_t hi = 0, lo = 0;
  friend bool operator==(const AssetGuid&, const AssetGuid&) = default;
};
struct AssetGuidHash { std::size_t operator()(const AssetGuid& g) const noexcept { return static_cast<std::size_t>(g.hi ^ (g.lo * 0x9E3779B97F4A7C15ull)); } };
struct GpuResourceId { std::uint32_t value = 0; };

// Handles stay valid across reloads: the slot keeps its generation; content_version bumps so descriptor caches refresh.
class HotReloadTable {
 public:
  struct Slot { GpuResourceId resource; std::uint32_t content_version = 0; };

  std::uint32_t register_asset(AssetGuid guid, GpuResourceId res) {            // load time (cold path)
    slots_.push_back(Slot{res, 0});
    const auto index = static_cast<std::uint32_t>(slots_.size() - 1);
    index_.emplace(guid, index);
    return index;
  }
  void stage(AssetGuid guid, GpuResourceId fresh) { staged_.push_back({guid, fresh}); }  // any time, never live
  // Frame boundary only (after extraction of frame F, before recording F+1). last_submitted_fence = fence of frame F.
  void apply(std::uint64_t last_submitted_fence) {
    for (const auto& s : staged_) {
      const auto it = index_.find(s.guid);
      if (it == index_.end()) continue;                                        // unknown GUID: ignored, logged by caller
      Slot& slot = slots_[it->second];
      retire_.push_back({slot.resource, last_submitted_fence});
      slot.resource = s.fresh;
      ++slot.content_version;
    }
    staged_.clear();
  }
  // Every frame: free only what the GPU can no longer read. Fence values are monotonic, so the queue is ordered.
  void collect(std::uint64_t completed_fence, const std::function<void(GpuResourceId)>& free_fn) {
    while (!retire_.empty() && retire_.front().fence <= completed_fence) {
      free_fn(retire_.front().resource);
      retire_.pop_front();
    }
  }
  [[nodiscard]] const Slot& slot(std::uint32_t index) const { return slots_[index]; }
 private:
  struct Staged { AssetGuid guid; GpuResourceId fresh; };
  struct Retired { GpuResourceId resource; std::uint64_t fence; };
  std::vector<Slot> slots_;
  std::unordered_map<AssetGuid, std::uint32_t, AssetGuidHash> index_;
  std::vector<Staged> staged_;
  std::deque<Retired> retire_;
};
```

Invariants: GUIDs come from `<repo>/assets/asset_guids.json` (assigned once, never derived from paths); every cook without failures publishes
`<platform>/reload.json` `{asset_guid, old_hash, new_hash, type, payload}` for outputs changed since the last manifest; mutation happens only at the frame-boundary safe point;
the old GPU resource is freed only after `completed_fence ≥` the fence of the last frame that used it; target ≤ 2 s from
save to visible.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| Runtime or cooker reading `art_source/` | tool-native files are unversioned inputs with no schema | provider exports to `assets/raw/` |
| A DCC product name in code, briefs, prompts or provider selection | lock-in; breaks discovery | capability roles + `content-providers.json` |
| Guessing sRGB/Linear or normal Y from file names | silent wrong lighting | brief `color_spaces` / `normal_map_y` + AL004/AL011 |
| DDC key without tool versions or cook params | stale blobs survive tool upgrades | §5 key with framed fields |
| Timestamps, absolute paths or map-iteration order in cooked output | non-deterministic cook, DDC thrash | canonical ordering; byte-identical double-cook test |
| Freeing the old GPU resource at swap time | GPU reads freed memory (validation error or corruption) | fence-gated retire queue |
| Synchronous load on the main thread | frame hitch | I/O pool + handle placeholder |
| Heavy importer libraries in the runtime binary | large, non-deterministic import surface | offline only, inside `engine_cook` |
| Lint warnings promoted to "fix later" without a brief round | content debt never returns to the provider | diagnostics round-trip (≤ 3) |
| Ignoring `extensionsRequired` | renders wrong silently | reject with a named error |

## Fallback ladder

| Rung | Pipeline | Trigger (3 consecutive failing attempts) | Lost |
| --- | --- | --- | --- |
| 0 | KTX2 BC7/ASTC via KTX-Software | — | — |
| 1 | uncompressed RGBA8 KTX2 | encoder/transcoder unavailable on the host (`asset_lint` or cook fails on tool probe), or `visual` fails on compression artefacts | 4× texture memory and bandwidth vs BC7; `memory_budget_mb` headroom must be re-checked |
| 2 | raw PNG load (dev builds only) | KTX2 writing/reading itself fails (`unit` texture tests) | shipping builds blocked: rung 2 must be lifted before `M_FINAL`; no mips beyond runtime box filter |

## Milestone acceptance

Unit tests (`tests/unit/assets/`, prefixes `unit/`, `degenerate/`):
- `unit/assets/ddc_key_stable`: same inputs ⇒ same key across runs; changing any one field (1 source byte, 1 param,
  tool version, platform, dependency hash) changes the key; field-boundary shift (`"ab"+"c"` vs `"a"+"bc"`) differs.
- `degenerate/assets/ddc_key_empty`: empty input, empty params ⇒ valid key; 4 GiB size request ⇒ `OutOfRange`.
- `unit/assets/cook_graph`: diamond DAG cooks D once; cycle ⇒ `InvalidArgument` naming it; missing dep ⇒ `NotFound`;
  failed dep blocks dependents.
- `unit/assets/normal_y_flip`: `G' = 255 − g` for g ∈ {0, 1, 127, 128, 254, 255}; float path `−g`; flip twice = identity.
- `degenerate/assets/lint_mesh` (`asset_lint.py --selftest`; joint `INT_MAX` in the C++ importer test): zero triangles
  ⇒ AL010, NaN position ⇒ AL016, weight sum 0 and `w = −0.001` ⇒ AL006, joint index ≥ joints ⇒ AL008, `tangent.w = 0`
  ⇒ AL003, 3-triangle edge and flipped neighbour ⇒ AL009; a 0×0 and a 6×6 texture ⇒ AL012.
- `unit/assets/meshlet_limits`: every meshlet ≤ 64 vertices / ≤ 124 triangles; triangle coverage = input triangles.
- `unit/assets/hot_reload_fence`: retire at fence F, `collect(F−1)` frees nothing, `collect(F)` frees exactly once;
  unknown GUID ignored; `content_version` increments; handle stays valid.
- `unit/assets/gltf_import`: valid `.glb` loads; truncated file ⇒ `ParseError`; escaping `uri` ⇒ error.

Integration: procedural-provider brief round-trip (brief → export → lint clean → cook) per `required_capabilities` role;
double cook ⇒ byte-identical outputs, 100% DDC hits, 0 backend calls on run 2; texture hot-reload under `NullRenderer`
with a simulated fence lag of `FRAMES_IN_FLIGHT` frames. Nightly full cook (tier2+): fail on cook-time regression > 10%,
output-size regression > 5%, or any asset failing to cook.

Gates: `configure`, `build`, `unit`, `sanitizers`, `asset_lint` (0 errors on `assets/raw build/procedural`), `visual`
(SSIM ≥ `tests/golden/thresholds.json` value with cooked textures), `replay`, and `perf`: p99 frame ≤
`profile.performance.frame_budget_ms` (= `1000 / target_fps`) while one asset streams in; perf.json
`hot_path_violations == 0` across the swap; cooked texture residency ≤ the texture share of `memory_budget_mb` declared in the milestone deliverables.

## Host cooperation

- `role_bindings["assets-providers-and-cooker"]` names the host role for pipeline/tools work; the builder delegates the
  implementation to it as a subagent with this file as the brief and keeps `scripts/verify.py` (`asset_lint`, `visual`)
  itself.
- Before writing under `engine/assets/`, `engine/io/`, `engine/tools/`, `tools/asset-pipeline/`, load every host path rule
  whose glob matches; stricter wins; host Definition of Done joins the acceptance.
- Content: every role in `required_capabilities` is requested through an Asset Request Brief; content-capable host roles
  are `agent_role` providers (priority 50: below skills, MCP and CLI, above `procedural_fallback`).

## Sources (verified 2026-12)

- glTF 2.0 specification — https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html ; cgltf — https://github.com/jkuhlmann/cgltf
- meshoptimizer 1.0 — https://zeux.io/2025/12/09/meshoptimizer-v1/ , README (64/126 NVIDIA, v0.26 divisibility change, 1.05 overdraw) — https://github.com/zeux/meshoptimizer
- KTX-Software 4.4 — https://github.com/KhronosGroup/KTX-Software/discussions/1006 , tools reference https://github.khronos.org/KTX-Software/ktxtools/ktx_create.html (`ktx transcode` targets: probe at build time)
- Basis Universal 2.x (UASTC, UASTC HDR) — https://github.com/BinomialLLC/basis_universal
- OpenPBR 1.1 — https://arxiv.org/abs/2512.23696v1 ; MaterialX 1.39 PBR spec — https://github.com/AcademySoftwareFoundation/MaterialX/blob/main/documents/Specification/MaterialX.PBRSpec.md
- BLAKE3 — https://github.com/BLAKE3-team/BLAKE3 ; MikkTSpace — http://www.mikktspace.com/ ; ITU-R BS.1770 — https://www.itu.int/rec/R-REC-BS.1770
- DirectStorage 1.4 + GACL 1.2 (GA 2026-12-01) — https://devblogs.microsoft.com/directx/directstorage-1-4-release-adds-support-for-zstandard/
