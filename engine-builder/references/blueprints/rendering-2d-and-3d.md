# Rendering 2D and 3D — Blueprint

> **Load when** a milestone lists `rendering-2d-and-3d`: sprites, tilemaps, 2D lights, cameras, opaque lighting
> path, materials, shadows, GI, post/tonemap/HDR output, particles. Gates: `unit`, `visual`, `gpu_validation`, `perf`
> (+ `xr_stereo` when `xr_mode != none`). **Module paths** `engine/renderer/features/`, `engine/vfx/` ·
> **Tiers** tier1_indie, tier2_aa, tier3_aaa (tier3-only items are marked **[tier3]**) · **Prerequisite blueprints**
> `core-memory-and-cpp23`, `hal-rhi-and-shaders` (capabilities, interop header), `frame-graph-and-gpu-driven`
> (passes, barriers, indirect), `world-ecs-and-lwc` (camera-relative extraction).

Builds on M0 `engine::render` (`RenderSnapshot`, `IRenderer`, `NullRenderer`, `CpuReferenceRenderer`, `Image`,
PPM capture) and `engine/sim` `extract()`. Keep those names; features are frame-graph passes registered beside them.
`CpuReferenceRenderer` stays the oracle (linear depth, smaller wins); GPU backends use reverse-Z (§6).

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| 2D tier1 (SDL_GPU) | GPU sprite batching: CPU key sort, instance buffer, `SDL_DrawGPUIndexedPrimitivesIndirect` per run, atlas pages in one 2D-array texture | compute cull+sort when CPU `sprite_extract+sort` p99 > 0.10 × `frame_budget_ms` | CPU-batched quads (one vertex buffer per frame) |
| 2D lighting | unlit / vertex-tinted sprites | normal-mapped additive lights while visible lights ≤ 8; 2D screen-space light grid when > 8 | unlit |
| 2D tier2 / 2.5D | same + compute cull/sort, bindless atlas pages | per-page `DrawIndexedIndirect` when pages differ in size/format (no 2D array possible) | CPU key sort |
| 3D tier1 | single-pass forward, ≤ 8 lights/object in the draw constants | Forward+ when p95 lights affecting one object > 8 | — (floor) |
| 3D tier2 | Forward+ (froxel light grid), CSM 4 + PCSS + contact shadows, baked lightmaps or DDGI | deferred when draws < 50k, many lights, simple materials, no MSAA; visibility buffer only via ADR | single-pass forward |
| 3D tier3 | visibility buffer + compute material resolve **[tier3]** when > 100k instances; Forward+ for translucents/hair/skin | deferred (compact or adaptive G-buffer) when mesh shaders/64-bit atomics absent | deferred |
| XR (any tier) | Forward+ with MSAA 4×, multiview; deferred forbidden | — | single-pass forward MSAA 4× |
| mobile / standalone tile-based GPU | Forward+ with on-chip depth prepass resolve | — (deferred is a trap: wide G-buffer reads thrash the tile cache) | single-pass forward |

Ladder rung 0 (visibility buffer) is the tier3 entry; tier1/tier2 profiles enter lower and the ADR records the rung.

## 1. One renderer; 2D is a camera + content configuration

3D world geometry, 2D sprite characters and screen-space HUD coexist in one frame and one frame graph. There is
no "2D mode": a pure 2D game is the same pipeline with an orthographic camera and no mesh content; switching
perspective ↔ orthographic mid-game is a camera config change, not a renderer switch. Dedicated 2D paths are
allowed only when captures show batching, blending, pixel-art or mobile constraints make them measurably better.

```
ECS (sim tick) --extract()--> RenderSnapshot + SpriteSpan + TileChunks + LightList + ViewParams (frame linear alloc)
   --> features: sprite_batch | tilemap | light2d | forward_plus | shadows | gi | particles | post | (UI last)
   --> frame graph (Setup/Compile/Execute) --> backend (SDL_GPU or own HAL) --> present / --capture PPM
```

- Features read immutable snapshots, never the ECS; positions are already camera-relative float32. Optional features
  are capability-gated and dormant (a 2D game never pays for the froxel grid); measure residual cost, never assume 0.

## 2. GPU sprite batching

Sprites are ECS components. Extraction writes `GpuSprite` records into the frame linear allocator; the GPU pass
culls, sorts by key, builds indirect args and draws one `DrawIndexedIndirect` per contiguous run (per atlas page
when pages cannot share a 2D-array texture). No CPU rebind per sprite. The pool is elastic — no `kMaxSprites`:
capacity doubles at a frame boundary (never mid-frame), the old buffer retires after `FRAMES_IN_FLIGHT` fences.
Interop rules (16-byte rows, no `bool`, no `float3`) come from `hal-rhi-and-shaders`; shared header scaffold:
`assets/cpp/shader_interop.h`. GPU side declares three `float4`/`uint4` rows so D3D tight packing and std430 agree.

```cpp
// engine/renderer/features/include/engine/renderer/features/sprite.h
#pragma once
#include <cstddef>
#include <cstdint>

namespace engine::render {
struct alignas(16) GpuSprite {          // StructuredBuffer element, 3 rows of 16 B
  float pos_x, pos_y, half_w, half_h;   // row 0: camera-relative metres
  float uv_min_u, uv_min_v, uv_max_u, uv_max_v;  // row 1: page-local UVs
  std::uint32_t color_rgba8;            // row 2: premultiplied RGBA8
  std::uint32_t page_and_flags;         //   bits 0..15 atlas page (2D-array layer), 16 flipX, 17 flipY, 18 lit
  float rotation_rad;
  float sort_value;                     //   [0,1], 0 = drawn first (farthest / lowest y)
};
static_assert(sizeof(GpuSprite) == 48 && alignof(GpuSprite) == 16);
static_assert(offsetof(GpuSprite, uv_min_u) == 16 && offsetof(GpuSprite, color_rgba8) == 32);

// Key ascending = draw order: layer (8) | sort_value quantised (24) | atlas page (16) | material (16). Painter's order
// holds (layer, sort_value dominate); stable radix sort over deterministic extraction order keeps equal keys in order.
[[nodiscard]] constexpr std::uint64_t sprite_sort_key(std::uint8_t layer, float sort_value, std::uint16_t page,
                                                      std::uint16_t material) noexcept {
  double v = static_cast<double>(sort_value);
  if (!(v >= 0.0)) v = 0.0;             // NaN and negatives clamp to 0 (extraction counts them as rejects)
  if (v > 1.0) v = 1.0;
  const auto q = static_cast<std::uint64_t>(v * 16777215.0 + 0.5);  // 2^24 - 1; double avoids float rounding to 2^24
  return (std::uint64_t{layer} << 56) | (q << 32) | (std::uint64_t{page} << 16) | material;
}
static_assert(sprite_sort_key(0, 1.0f, 0, 0) == (std::uint64_t{0xFFFFFF} << 32));
static_assert(sprite_sort_key(1, 0.0f, 0, 0) > sprite_sort_key(0, 1.0f, 0xFFFF, 0xFFFF));
}  // namespace engine::render
```

- Opaque/cutout sprites may use depth test (front-to-back) instead; translucent sprites always use the key order.
- 2D particles reuse the 3D GPU particle lists constrained to the XY plane; OIT by Y-sort or layer order.

## 3. Chunked tilemaps

- Chunks of 16×16 or 32×32 tiles; only visible chunks resident. Tile = 4 B: `u16 tile_index`, `u8 palette`,
  `u8 flags` (flipX, flipY, rot90, animated). Chunk = 1 KB (16²) or 4 KB (32²) in one GPU buffer.
- One instanced draw renders all visible chunks (instance = chunk origin + buffer offset; vertex shader expands
  tiles). Animated tiles: per-tile frame-index buffer updated once per **sim tick**, not per frame.
- Visible chunks per axis `n = ceil(view_tiles / c) + 1`. Choose `c = 32` when `n_x × n_y` at `c = 16` exceeds 64
  (fewer instances), else `c = 16` (finer streaming/culling). Collision tiles live in the physics seam, not here.

## 4. 2D lighting and 1D shadow maps

- Normal-mapped point lights as additive passes over affected sprites (≤ 8 lights). Many lights: 2D screen-space
  light grid of 32×32-px tiles with a 256-bit light mask per tile (not the 3D froxel volume). 2D content inside a
  3D world may use the 3D lights instead.
- Shadows: one **1D shadow** map per light — caster segments projected to a polar buffer storing nearest occluder
  distance per angle bin. GPU: rasterise segments into row `light_index` of an R32F texture with min-blend.
  The CPU reference below is the unit-test oracle.

```cpp
// engine/renderer/features/src/shadow1d_reference.cpp (oracle; the GPU pass must match within one bin)
#include <algorithm>
#include <cmath>
#include <numbers>
#include <span>

namespace engine::render {
struct Segment2D { float ax, ay, bx, by; };

// bins[i] = distance from light to nearest caster along theta_i = -pi + (i + 0.5) * 2pi / N, capped at radius.
inline bool build_shadow1d(float lx, float ly, float radius, std::span<const Segment2D> casters, std::span<float> bins) noexcept {
  if (bins.empty() || !(radius > 0.0f) || !std::isfinite(lx) || !std::isfinite(ly)) return false;
  const float n = static_cast<float>(bins.size());
  for (std::size_t i = 0; i < bins.size(); ++i) {
    const float theta = -std::numbers::pi_v<float> + (static_cast<float>(i) + 0.5f) * 2.0f * std::numbers::pi_v<float> / n;
    const float dx = std::cos(theta), dy = std::sin(theta);
    float best = radius;
    for (const Segment2D& s : casters) {
      const float ex = s.bx - s.ax, ey = s.by - s.ay;
      const float denom = dx * ey - dy * ex;                 // cross(d, e)
      if (std::fabs(denom) < 1e-12f) continue;               // parallel or degenerate segment
      const float wx = s.ax - lx, wy = s.ay - ly;
      const float t = (wx * ey - wy * ex) / denom;           // cross(a - o, e) / cross(d, e)
      const float u = (wx * dy - wy * dx) / denom;           // cross(a - o, d) / cross(d, e)
      if (t >= 0.0f && u >= 0.0f && u <= 1.0f) best = std::min(best, t);
    }
    bins[i] = best;
  }
  return true;
}

[[nodiscard]] inline bool in_shadow1d(float lx, float ly, float px, float py, std::span<const float> bins, float bias) noexcept {
  const float dx = px - lx, dy = py - ly;
  if (bins.empty() || !std::isfinite(dx) || !std::isfinite(dy)) return false;  // degenerate: lit, never UB
  const float a = std::atan2(dy, dx);                         // [-pi, pi]; atan2(0, 0) = 0 at the light itself
  const float f = (a + std::numbers::pi_v<float>) / (2.0f * std::numbers::pi_v<float>) * static_cast<float>(bins.size());
  const auto idx = std::min(static_cast<std::size_t>(std::max(f, 0.0f)), bins.size() - 1);
  return std::hypot(dx, dy) > bins[idx] + bias;
}
}  // namespace engine::render
```

Soft edges: PCF over ±k bins, k ∝ light size / distance. N = power of two (512 default); bias ≥ arc `2π·radius / N`.

## 5. Cameras: pixel-perfect, parallax, projection switch

- Pixel-perfect: render to a virtual-resolution target, integer upscale with nearest filtering, letterbox the rest.
  `scale = max(1, floor(min(win_w / virt_w, win_h / virt_h)))`, offset `= (win - virt × scale) / 2` (integer).
  Snap the camera to texels: `cam = round(cam × ppu) / ppu` (ppu = pixels per world unit) before building the view.
  Smooth sub-pixel scroll option: render virt + 1 px margin and apply the fractional offset in the upscale pass.
- Parallax: per-layer view-matrix offset `offset_layer = cam_xy × (1 − parallax_factor)`.
- The same camera component drives orthographic and perspective; 2.5D isometric = orthographic with a rotated view.

## 6. Reverse-Z 4-step setup (3D depth)

Reverse-Z is the default for every GPU backend: near → 1.0, far → 0.0. Perspective depth is hyperbolic (∝ 1/z,
values bunch near far); float32 precision bunches near 0; reversed, the two cancel into near-uniform relative
precision. All four steps or it silently breaks:

1. Depth format float32: `D32_FLOAT` (reverse-Z does nothing for `D24_UNORM`/integer depth).
2. Clear depth to `0.0` (not 1.0).
3. Depth test `GREATER_EQUAL` (or `GREATER`), was `LESS`/`LESS_EQUAL`.
4. Projection with near/far swapped, or the infinite-far form (open-world default; zero precision cost).

D3D12/Vulkan/Metal NDC z is already [0,1]; viewport minDepth 0, maxDepth 1. SDL_GPU: `SDL_GPU_COMPAREOP_GREATER_OR_EQUAL`.

```cpp
// engine/renderer/features/include/engine/renderer/features/projection.h — RH view space, camera looks down -Z,
// row-major storage, clip = M * v (column vector). Returns nullopt on invalid input (n <= 0, f <= n, NaN, fov outside (0, pi)).
#pragma once
#include <array>
#include <cmath>
#include <optional>

namespace engine::render {
struct Mat4 { std::array<float, 16> m{}; };

[[nodiscard]] inline std::optional<Mat4> perspective_reverse_z(float fov_y, float aspect, float n, float f) noexcept {
  if (!(fov_y > 0.0f && fov_y < 3.14159265f) || !(aspect > 0.0f) || !(n > 0.0f) || !(f > n) || !std::isfinite(f)) return std::nullopt;
  const float s = 1.0f / std::tan(0.5f * fov_y);
  return Mat4{{s / aspect, 0, 0, 0,   0, s, 0, 0,   0, 0, n / (f - n), n * f / (f - n),   0, 0, -1, 0}};
}
[[nodiscard]] inline std::optional<Mat4> perspective_reverse_z_infinite(float fov_y, float aspect, float n) noexcept {
  if (!(fov_y > 0.0f && fov_y < 3.14159265f) || !(aspect > 0.0f) || !(n > 0.0f) || !std::isfinite(n)) return std::nullopt;
  const float s = 1.0f / std::tan(0.5f * fov_y);
  return Mat4{{s / aspect, 0, 0, 0,   0, s, 0, 0,   0, 0, 0, n,   0, 0, -1, 0}};   // depth = n / view_distance
}
// View distance from stored depth. Finite: n*f / (n + d*(f - n)), d = 0 -> f. Infinite: n / d, d = 0 -> +inf.
[[nodiscard]] inline float linearize_reverse_z(float d, float n, float f) noexcept { return n * f / (n + d * (f - n)); }
[[nodiscard]] inline float linearize_reverse_z_infinite(float d, float n) noexcept { return n / d; }
}  // namespace engine::render
```

Engine-wide ripple — every depth consumer adopts the convention or "works near, wrong far" bugs appear:
- HZB occlusion: build with **min** reduction (farthest occluder = smallest depth); see `frame-graph-and-gpu-driven`.
- Depth bias / slope-scaled bias signs flip. The standard-Z form `n*f / (f + d*(n - f))` is wrong here.
- SSAO/GTAO, SSR, decals, froxel slicing, soft particles: one shared shader include for linearisation.

## 7. Opaque path: Forward+ froxels, deferred, visibility buffer

**Forward+ froxel grid:** 16×16-px tiles × 32 log-Z slices: `ceil(W/16) × ceil(H/16) × 32` (16 is tile *size*, not
count). 1920×1080 ⇒ 120 × 68 × 32 = 261,120 clusters. 256 lights/view = 8 × uint32 bitmask = 32 B/cluster ⇒
261,120 × 32 B = 8,355,840 B ≈ 8 MB. More than 256 visible lights ⇒ per-cluster offset/count index lists.
Light culling in compute: one threadgroup per cluster, sphere-vs-AABB.

```cpp
// engine/renderer/features/include/engine/renderer/features/froxel.h — CPU reference for the light-cull pass.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace engine::render {
struct FroxelGrid { std::uint32_t tiles_x, tiles_y, slices; float near_m, far_m; };

[[nodiscard]] constexpr FroxelGrid make_froxel_grid(std::uint32_t w, std::uint32_t h, float n, float f,
                                                    std::uint32_t tile_px = 16, std::uint32_t slices = 32) noexcept {
  return {(w + tile_px - 1) / tile_px, (h + tile_px - 1) / tile_px, slices, n, f};
}
// slice = log2(depth/near) / log2(far/near) * numSlices, clamped (depth <= near or NaN -> 0, >= far -> last).
[[nodiscard]] inline std::uint32_t froxel_slice(float view_depth, const FroxelGrid& g) noexcept {
  if (g.slices == 0 || !(view_depth > g.near_m)) return 0;
  if (!(view_depth < g.far_m)) return g.slices - 1;            // also +inf: never cast inf to int
  const float k = static_cast<float>(g.slices) / std::log2(g.far_m / g.near_m);
  const int s = static_cast<int>(std::log2(view_depth / g.near_m) * k);
  return static_cast<std::uint32_t>(std::clamp(s, 0, static_cast<int>(g.slices) - 1));
}
// Slice k spans [near * (far/near)^(k/S), near * (far/near)^((k+1)/S)].
[[nodiscard]] inline float froxel_slice_near(std::uint32_t k, const FroxelGrid& g) noexcept {
  return g.near_m * std::pow(g.far_m / g.near_m, static_cast<float>(k) / static_cast<float>(g.slices));
}
[[nodiscard]] constexpr std::uint32_t froxel_index(std::uint32_t x, std::uint32_t y, std::uint32_t z, const FroxelGrid& g) noexcept {
  return (z * g.tiles_y + y) * g.tiles_x + x;
}
// Sphere vs view-space AABB (cluster AABB = min/max of the 8 tile-corner rays at the slice's near/far depth).
[[nodiscard]] constexpr bool sphere_aabb(const float c[3], float r, const float lo[3], const float hi[3]) noexcept {
  float d2 = 0.0f;
  for (int i = 0; i < 3; ++i) {
    const float v = c[i] < lo[i] ? lo[i] - c[i] : (c[i] > hi[i] ? c[i] - hi[i] : 0.0f);
    d2 += v * v;
  }
  return d2 <= r * r;
}
}  // namespace engine::render
```

- **Deferred:** compact G-buffer (3 × RT8, ≈ 24 bpp) as the low-end fallback; decals box-projected into the G-buffer.
  **[tier3]** adaptive G-buffer: variable closure payload per pixel + compute tile classification.
- **Visibility buffer [tier3]:** R32 = cluster ID | triangle ID; compute material resolve, one dispatch per material
  ID, attributes by barycentric interpolation — every pixel shades exactly once. LOD-DAG clusters (~128 tris) and
  mesh-shader meshlets (64 verts / 124 tris) are different stages, cooked by `assets-providers-and-cooker`.

## 8. Materials: OpenPBR 1.1 interchange, math via `pbr_math`

- Interchange: **OpenPBR 1.1** parameters (`base_color`, `base_metalness`, `specular_roughness`, `specular_ior`,
  `transmission_weight`, `subsurface_weight`, `coat_weight`, `fuzz_weight`, `emission_luminance`, `geometry_opacity`;
  names per the pinned spec, probe at build time) or MaterialX 1.39 `.mtlx`; runtime layout is engine-owned; no specular-gloss.
- BRDF/BSDF math (GGX, Smith, Fresnel, multi-scatter, split-sum IBL, LTC area lights, SSS) is **not derived here**:
  brief the provider bound to `pbr_math` (`reference_formula`); unit tests assert the shader include against its values.
- Photometric units: lights in lumens or candela, converted to radiance at shading time; IES profiles as 128×64 R16
  LUTs (1D symmetric or 2D). Sanity references: sun ~120,000 lux, overcast ~10,000, office ~500, full moon ~0.25 lux.
  Exposure from log-average luminance, never a guessed middle grey.

## 9. GI ladder and shadows

| tier | GI default | notes |
| --- | --- | --- |
| tier1_indie | baked lightmaps, or ambient + SSAO | static only |
| tier2_aa | DDGI probes or lightmaps; SSGI as fallback everywhere | DDGI: 8×8 irradiance octahedrons + 16×16 visibility (depth-squared Chebyshev), probe relocation; 32×32×32 = 32,768 probes ⇒ 8 MB irradiance + 32 MB depth |
| tier3_aaa | **[tier3]** SDF GI (2 m / 40 cm / 5 cm cascades), HW RT GI, ReSTIR DI/GI | RT + ReSTIR only if ray budget > 1 spp and BVH build ≤ 2 ms/frame, else SDF + DDGI; never ship VXGI |

ReSTIR reservoir **[tier3]**: `{lightIdx, wSum, W, M}`; stream insert `wSum += w; ++M; if (rand() < w / wSum) lightIdx = cand;`
with `w = pHat(x)/p(x)`; finalize `W = wSum / (M * pHat(lightIdx))` (not simply 1/pdf). Legacy cost columns
(lightmaps 0.1 ms up to ReSTIR 4–8 ms) are estimates: re-measure with `perf` before quoting.

Shadows: tier1 CSM 2–4 cascades + hard/PCF; tier2 **CSM** 4 + PCSS + contact; tier3 adds **[tier3]** virtual shadow
maps (16k × 16k virtual, 128 × 128 physical pages on demand, page cache) and RT shadows for hero lights.

```cpp
// engine/renderer/features/include/engine/renderer/features/csm.h
#pragma once
#include <array>
#include <cmath>
#include <cstddef>

namespace engine::render {
// Practical split scheme: lambda blends logarithmic and uniform. splits[0] = near, splits[N] = far.
template <std::size_t N> requires(N > 0)
[[nodiscard]] std::array<float, N + 1> csm_splits(float n, float f, float lambda = 0.75f) noexcept {
  std::array<float, N + 1> s{};
  for (std::size_t i = 0; i <= N; ++i) {
    const float t = static_cast<float>(i) / static_cast<float>(N);   // float ratio; int i/N would truncate to 0
    const float uni = n + (f - n) * t;
    const float lg = n * std::pow(f / n, t);
    s[i] = lambda * lg + (1.0f - lambda) * uni;
  }
  s[0] = n; s[N] = f;
  return s;
}
// Stabilise: bound each cascade by a sphere (rotation invariant), snap the light-space origin to texels.
[[nodiscard]] inline float csm_snap(float origin, float sphere_radius, unsigned resolution) noexcept {
  const float texel = 2.0f * sphere_radius / static_cast<float>(resolution);
  return std::floor(origin / texel) * texel;
}
}  // namespace engine::render
```

- 2048² D32F = 16 MiB per cascade ⇒ 64 MiB for four. Mobile: 2 cascades. Reverse-Z flips bias signs.
- PCSS: 16-tap Poisson blocker search; `penumbra = (d_receiver − d_blocker) / d_blocker × light_size`; 32–64 filter
  taps. Contact shadows: 8–16 screen-space steps. RT shadows **[tier3]**: 1 spp + denoiser, validated vs a 1024-spp reference.

## 10. Post chain, tone mapping, HDR output

Order (render resolution until the temporal resolve, display resolution after): 1 motion vectors/reactive mask →
2 GTAO (half res, bilateral upsample) and SSR (HiZ march ≤ 32 steps, fallback probe), both feeding the lighting composite →
3 **one** temporal resolve: TAA (YCoCg neighbourhood **clip**, variance bounds; blend 0.05–0.1 static, ≥ 0.2 on
disocclusion) **or** a temporal upscaler at its vendor-required point, which replaces TAA, never follows it → 4 DoF →
5 motion blur (16×16 tile max) → 6 bloom (6–8 mips, tent upsample) → 7 exposure + grade LUT (33³ RGBA16F = 287,496 B)
in log space + tone map → 8 grain/CA/vignette (user-toggleable) → UI (`ui-text-and-hud`) → encode.
Upscalers (DLSS / FSR / XeSS / MetalFX) sit behind one `IUpscaler` contract (colour, depth, motion, exposure in)
with TAA/TSR as the mandatory vendor-neutral path; vendor versions and features: probe at build time. tier1: TAA or none.
Neural denoise/upscale **[tier3]**: vendor paths behind capability bits with classical denoisers (SVGF/ReLAX) kept as
fallback and diagnostic baseline; add an `INeuralBackend` seam only when a planned feature needs one.

Auto-exposure: 256-bin histogram over log2 luminance −10..+10 EV; `bin = uint(saturate((log2(L) − min)/(max − min)) × 254) + 1`,
bin 0 = black (L < 1e-4); adapt EV toward target over 1–2 s; never plain average luminance.

**AgX** is the default tone map (clean highlight desaturation, hue-stable); ACES is a stylistic option. Tone map once,
in scene-referred linear. CPU reference (port 1:1 to the shader include):

```cpp
// engine/renderer/features/src/agx_reference.cpp — minimal AgX (sigmoid polynomial fit), Rec.709 linear in.
#include <algorithm>
#include <cmath>

namespace engine::render {
struct Rgb { float r, g, b; };

[[nodiscard]] inline Rgb agx_tonemap(Rgb c) noexcept {
  static constexpr float kMinEv = -12.47393f, kMaxEv = 4.026069f;
  const Rgb in{0.842479062253094f * c.r + 0.0784335999999992f * c.g + 0.0792237451477643f * c.b,
               0.0423282422610123f * c.r + 0.878468636469772f * c.g + 0.0791661274605434f * c.b,
               0.0423756549057051f * c.r + 0.0784336f * c.g + 0.879142973793104f * c.b};
  const auto curve = [](float v) noexcept {
    if (!(v > 1e-10f)) v = 1e-10f;                                    // zero, negative and NaN -> black
    const float x = (std::clamp(std::log2(v), kMinEv, kMaxEv) - kMinEv) / (kMaxEv - kMinEv);
    const float x2 = x * x, x4 = x2 * x2;
    return 15.5f * x4 * x2 - 40.14f * x4 * x + 31.96f * x4 - 6.868f * x2 * x + 0.4298f * x2 + 0.1191f * x - 0.00232f;
  };
  const Rgb s{curve(in.r), curve(in.g), curve(in.b)};
  const Rgb out{1.19687900512017f * s.r - 0.0980208811401368f * s.g - 0.0990297440797205f * s.b,
                -0.0528968517574562f * s.r + 1.15190312990417f * s.g - 0.0989611768448433f * s.b,
                -0.0529716355144438f * s.r - 0.0980434501171241f * s.g + 1.15107367264116f * s.b};
  const auto lin = [](float v) noexcept { return std::pow(std::clamp(v, 0.0f, 1.0f), 2.2f); };  // for an sRGB target
  return {lin(out.r), lin(out.g), lin(out.b)};
}
}  // namespace engine::render
```

HDR output: HDR10 = BT.2020 primaries + PQ (ST 2084), 10-bit; or scRGB FP16 (1.0 = 80 nits). SDL_GPU exposes
`SDL_GPU_SWAPCHAINCOMPOSITION_HDR10_ST2084` and `SDL_GPU_SWAPCHAINCOMPOSITION_HDR_EXTENDED_LINEAR`. In HDR, replace the final display curve
with a display-referred mapping to the panel peak; UI paper-white and PQ encoding are defined in `ui-text-and-hud`.

## 11. Particles and VFX (`engine/vfx/`)

- Compute simulation per emitter; double-buffered alive lists A/B + dead list; atomic alive counter; survivors →
  B, deaths → dead list (prefix-sum compaction is deterministic; append/consume buffers are not — use the scan when
  `determinism != none`). Indirect dispatch groups `= ceil(alive / 64)`; indirect draw for rendering.
- Transparency sort: bitonic, `k(k+1)/2` stages for N = 2^k (2^20 ⇒ 210 stages; legacy "log²N = 400" is the bound),
  or skip sorting and use WBOIT (cheap; artifacts at high overlap — fine for smoke/sparks). **[tier3]** MBOIT
  (4 moments) for hero glass; hair cards: Forward+ with depth sort.
- Froxel fog **[tier3]** (tier2 by ADR): 160×90×128 RGBA16F = 14,745,600 B ≈ 14.7 MB; inject pass + front-to-back
  accumulate `scatt += s.rgb·T·(1 − e^(−σ·Δ)) / max(σ, 1e-4)`, `T *= e^(−σ·Δ)`. Sky: Hillaire 2020 LUTs.
- Ocean **[tier3]**: GPU FFT (Tessendorf), ≥ 4 cascades animated every frame; terrain data via the `terrain_world` role.

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| standard-Z or `D24_UNORM` with reverse-Z | precision loss / no gain | all four reverse-Z steps, `D32_FLOAT` |
| one depth pass left on standard-Z linearisation | wrong in the distance only | single shared linearisation include |
| HZB `max` reduction under reverse-Z | culls visible geometry | `min` reduction + unit test |
| per-sprite CPU texture bind / draw call | CPU-bound at thousands of sprites | key sort + indirect runs, 2D-array pages |
| fixed `kMaxSprites` sprite pool | arbitrary content cap | elastic pool, grow at frame boundary |
| separate 2D renderer by default | duplicated passes, divergent features | camera + content configuration |
| deferred on XR or mobile tile-based GPUs | MSAA bandwidth / tile-cache thrash | Forward+ (MSAA 4× on XR) |
| tone mapping twice, or UI before tone map | crushed UI, double curve | tone map once; UI after (`ui-text-and-hud`) |
| hand-mirrored CPU/GPU structs | silent layout desync | shared interop header + `static_assert` |
| BRDF math invented in a pass | unverifiable shading | `pbr_math` reference + golden values |
| VSM/ReSTIR/visibility buffer below tier3 | cost without content need | ADR + capability gate |

## Fallback ladder

visibility buffer → deferred → Forward+ → single-pass forward (2D: GPU sprite batching → CPU-batched quads)

| step | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| visibility buffer → deferred | `gpu_validation` fails on mesh-shader/64-bit-atomic paths, capability absent on a target, or `perf` GPU p99 > `frame_budget_ms` | dense-geometry scaling, single-shade-per-pixel |
| deferred → Forward+ | `perf` bandwidth-bound (MSAA/XR/tile-based mobile target added) or G-buffer misses budget | deferred decals into G-buffer, cheap many-light opaque |
| Forward+ → single-pass forward | froxel cull pass fails `gpu_validation` / `perf` 3× | many-light scaling (cap 8 lights/object) |
| GPU sprite batching → CPU-batched quads | indirect draws unsupported or sprite pass fails `gpu_validation` 3× | GPU cull/sort; CPU cost grows linearly with sprites |

## Milestone acceptance

Unit (`ctest -L unit`): `sprite_key_layer_dominates`, `sprite_key_nan_and_negative_sort_value_clamp_to_zero`,
`sprite_key_one_maps_to_2pow24_minus_1`, `sprite_sort_stable_equal_keys`, `sprite_pool_grows_at_frame_boundary_only`,
`sprite_zero_sprites_issues_no_draw`, `tilemap_empty_map_no_instances`, `tilemap_chunk_choice_threshold_64`,
`tilemap_view_larger_than_map_clamps`, `shadow1d_zero_bins_rejected`, `shadow1d_no_casters_equals_radius`,
`shadow1d_parallel_segment_ignored`, `shadow1d_occluded_point_in_shadow`, `in_shadow1d_empty_nan_inf_and_light_pos_lit`, `pixel_perfect_window_smaller_than_virtual_scale_1`,
`pixel_perfect_zero_virtual_size_rejected`, `reverse_z_near_maps_1_far_maps_0`, `reverse_z_infinite_far_maps_0`,
`reverse_z_invalid_near_zero_negative_nan_rejected`, `reverse_z_linearize_roundtrip`, `froxel_dims_1080p_120x68x32`,
`froxel_slice_below_near_and_nan_is_0`, `froxel_slice_beyond_far_clamped`, `froxel_sphere_aabb_touching_counts`,
`csm_splits_monotonic_and_endpoints`, `csm_snap_stable_under_subtexel_motion`, `agx_black_nan_negative_to_black`,
`agx_monotonic_on_grey_ramp`, `agx_huge_value_clamped`, `histogram_zero_luminance_bin0`, `particles_zero_alive_dispatch_0`,
`particles_dispatch_ceil_alive_over_64`, `bitonic_stage_count_2pow20_is_210`.

Gates (`python3 scripts/verify.py --milestone <ID>`):
- `visual`: features with a CPU-reference counterpart (flat sprites, tilemap geometry, reverse-Z ordering, 2D
  shadow mask) compare GPU capture vs `CpuReferenceRenderer` at SSIM ≥ `tests/golden/thresholds.json` (0.99 default);
  textured/lit/post scenes compare against blessed goldens (`--bless visual` only after human review).
- `gpu_validation`: lavapipe with sync validation (WARP on Windows): 0 matching lines for every enabled feature.
- `perf`: p99 frame ≤ `frame_budget_ms` (= 1000 / `target_fps`) on the vertical-slice scene; render share
  `render_cpu_p99_ms + render_gpu_p99_ms` reported separately in `build/perf.json`; Mann-Whitney U vs baseline.
- `xr_stereo` (when XR): both eyes from one multiview pass, SSIM vs goldens, disparity > 0.

## Host cooperation

- `role_bindings["rendering-2d-and-3d"]` names the host role; the builder delegates implementation to it as a
  subagent with this blueprint as the brief and runs every gate itself; bound `performance` role reviews.
- Load host path rules matching `engine/renderer/features/**` and `engine/vfx/**` before writing; stricter wins.
- Content via `scripts/builder_ctl.py` `brief`: `sprite_2d` (atlas PNG + JSON), `mesh_3d`, `material_pbr`
  (OpenPBR JSON / `.mtlx`), `texture_paint_3d`, `terrain_world`, and `pbr_math` (`reference_formula`).

## Sources (verified 2026-12)

- SDL 3.4.0 https://discourse.libsdl.org/t/announcing-sdl-3-4-0/65438 ; SDL_GPU header https://github.com/libsdl-org/SDL/blob/release-3.4.x/include/SDL3/SDL_gpu.h ;
  OpenPBR 1.1 https://arxiv.org/abs/2512.23696v1 ; MaterialX PBR spec https://github.com/AcademySoftwareFoundation/MaterialX/blob/main/documents/Specification/MaterialX.PBRSpec.md
- Reverse-Z: https://developer.nvidia.com/content/depth-precision-visualized ; clustered shading (Olsson et al. 2012):
  https://www.cse.chalmers.se/~uffe/clustered_shading_preprint.pdf ; PSSM practical splits: https://developer.nvidia.com/gpugems/gpugems3/part-ii-light-and-shadows/chapter-10-parallel-split-shadow-maps-programmable-gpus
- DDGI (Majercik 2019): https://jcgt.org/published/0008/02/01/ ; WBOIT (McGuire & Bavoil 2013): https://jcgt.org/published/0002/02/09/
- Minimal AgX constants (MIT, B. Wrensch, from T. Sobotka's AgX): https://gist.github.com/nxrighthere/eb208dae8b66dbe452af223f276e46cc
- Vendor upscaler versions, VSM/ReSTIR costs on target hardware: probe at build time.
