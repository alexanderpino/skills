# Animation (2D and 3D) — Blueprint

> **Load when** a milestone lists `animation-2d-and-3d`: flipbooks, 2D/3D skeletal characters, blend trees/state machines,
> IK, GPU skinning, clip compression, root motion, crowds, cloth/hair, faces. Gates: `unit`, `visual` (skinned golden),
> `replay` (when root motion or anim events drive the sim), `perf`, `tsan` (pose jobs), `asset_lint` (skeleton/weights).
> **Module paths** `engine/animation/` · **Tiers** all (tier1 flipbook or clip state machine; tier2 blend trees + IK + GPU
> LBS; tier3 motion matching, full-body IK, DQS hero, XPBD cloth, facial rigs) · **Prerequisite blueprints**
> `core-memory-and-cpp23`, `jobs-and-threading`, `world-ecs-and-lwc`, `math-physics-and-determinism`.

Animation state is ECS data. What gameplay reads (root motion, anim events, hit volumes) is evaluated in `FixedTimestep`
ticks and hashed into `StateHasher`; visual refinement (IK polish, cloth, face, crowd LOD) runs after `extract()` and
never feeds back. Pose scratch: Frame tier (`LinearAllocator` + `ScopedMarker`) under `HOT_PATH_SCOPE()`: zero heap.

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| tier1 2D (`2d_platformer`, `puzzle_casual`, `2d_rollback_fighter`: frames = sim state, never interpolated) | flipbook from PNG+JSON atlas, integer frame clock | 2D skeletal when `frames × directions × characters × frame_bytes` exceeds the atlas budget, or runtime aiming/blending is needed | flipbook (2D skeletal → flipbook) |
| tier1 3D | clip state machine + 1D speed blend + two-bone foot IK, GPU LBS | blend trees when > 1 simultaneous parameter (speed and strafe) | clip state machine |
| tier2_aa (action, shooter, ARPG, VR) | hierarchical state machine + blend trees + layers/masks + sync groups, two-bone/FABRIK IK, ACL clips, compute LBS | DQS on rigs flagged `candy_wrap` (twist joints without helper bones) | clip state machine with crossfades |
| tier3_aaa | motion matching for locomotion, blend trees for upper body/combat, full-body IK, DQS hero, XPBD cloth, facial blend shapes | keep blend trees when the locomotion database is < ~20 min of unstructured mocap or no mocap pipeline exists (rule of thumb; ADR) | blend trees |
| XR (`vr_physics_action`) | IK-driven upper body from `Pose6DoF` (head + 2 hands), two-bone arms, procedural legs | full-body IK only at tier3 | two-bone arms, no legs |

## 1. Pipeline, layout and budgets

```
 sim tick (FixedTimestep)                                 render frame (after extract)
 clip sample (ACL → SoA local pose) → state machine /     IK post-pass (foot, hand, look-at) → cloth/hair
 blend tree / motion matching → layers + masks →          → local→model (parent order) → palette
 root motion + anim events → StateHasher                  (model × inverse bind) → GPU skinning (64-thread CS)
```

- Joints topologically sorted: `parent[i] < i`, root `parent = 0xFFFF`; local→model is one forward loop. Max 1024
  joints (brief `max_bones`); masks `std::bitset<256>` (rigs > 256 joints: bit vector sized at load). Poses are SoA
  (`rot[]`, `pos[]`, `scale[]` separate) so IK/skinning SIMD-load 4 joints at a time.
- Asset rules (enforced by `asset_lint`): ≤ 4 influences, weights sum to 1 within 1e-3 (cook renormalises), +Y up,
  1 unit = 1 m, glTF 2.0 skins, joint matrix = `inverse(mesh_node_global) · joint_global · inverse_bind`.
- Budget `anim_ms = anim_share × frame_budget_ms` per rendered frame (`anim_share`, default 0.10, and `mm_share` ≤ it are
  recorded in the animation milestone ADR; the perf gate and the fallback trigger use this one formula); legacy tier3 targets (not measurements): 1.5 ms / 100 full-rig
  characters, 0.3 ms hero, L2 crowd character < 5 μs CPU and < 2 μs GPU.

```cpp
// engine/animation/include/engine/animation/anim_math.h
#pragma once
#include <cmath>
namespace engine::anim {
struct Vec3 { float x = 0.0f, y = 0.0f, z = 0.0f; };
struct Quat { float x = 0.0f, y = 0.0f, z = 0.0f, w = 1.0f; };
static_assert(sizeof(Vec3) == 12 && sizeof(Quat) == 16 && alignof(Quat) == 4);
constexpr Vec3 operator+(Vec3 a, Vec3 b) noexcept { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
constexpr Vec3 operator-(Vec3 a, Vec3 b) noexcept { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
constexpr Vec3 operator*(float s, Vec3 a) noexcept { return {s * a.x, s * a.y, s * a.z}; }
constexpr float dot(Vec3 a, Vec3 b) noexcept { return a.x * b.x + a.y * b.y + a.z * b.z; }
constexpr Vec3 cross(Vec3 a, Vec3 b) noexcept { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline float length(Vec3 a) noexcept { return std::sqrt(dot(a, a)); }
inline Vec3 safe_normalize(Vec3 a, Vec3 fallback) noexcept { const float l = length(a); return l > 1e-12f ? (1.0f / l) * a : fallback; }
inline Vec3 any_perp(Vec3 v) noexcept { return safe_normalize(std::fabs(v.x) < 0.9f ? cross(v, {1, 0, 0}) : cross(v, {0, 1, 0}), {0, 0, 1}); }
constexpr Quat operator*(Quat a, Quat b) noexcept {
  return {a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y, a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x,
          a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w, a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z};
}
constexpr Quat conj(Quat q) noexcept { return {-q.x, -q.y, -q.z, q.w}; }
constexpr float qdot(Quat a, Quat b) noexcept { return a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w; }
inline Quat scale(Quat q, float s) noexcept { return {s * q.x, s * q.y, s * q.z, s * q.w}; }
inline Quat normalize(Quat q) noexcept { const float l = std::sqrt(qdot(q, q)); return l > 0.0f ? scale(q, 1.0f / l) : Quat{}; }
inline Vec3 rotate(Quat q, Vec3 v) noexcept {   // v' = v + w·t + u×t, t = 2·(u×v)
  const Vec3 u{q.x, q.y, q.z}, t = 2.0f * cross(u, v);
  return v + q.w * t + cross(u, t);
}
inline Quat nlerp(Quat a, Quat b, float t) noexcept {   // shortest arc: flip b into a's hemisphere
  const float s = qdot(a, b) < 0.0f ? -1.0f : 1.0f;
  return normalize({a.x + t * (s * b.x - a.x), a.y + t * (s * b.y - a.y), a.z + t * (s * b.z - a.z), a.w + t * (s * b.w - a.w)});
}
inline Quat from_to(Vec3 from, Vec3 to) noexcept {      // minimal-arc rotation; antiparallel → 180° about a perpendicular
  const Vec3 f = safe_normalize(from, {0, 1, 0}), t = safe_normalize(to, {0, 1, 0});
  const float d = dot(f, t);
  if (d < -0.999999f) { const Vec3 a = any_perp(f); return {a.x, a.y, a.z, 0.0f}; }
  const Vec3 c = cross(f, t);  return normalize(Quat{c.x, c.y, c.z, 1.0f + d});
}
}  // namespace engine::anim
```

## 2. 2D: flipbook and 2D skeletal

- Flipbook frame = pure function of integer sim ticks (never accumulated float time): `(ticks · fps) / tick_hz`
  (integer floor), then the mode map; count 0 rejected at load. Per-frame events (footstep, hitbox on) live in the
  atlas JSON and fire when the index crosses them. Pixel-art: snap to the texel grid after interpolation.
- 2D skeletal: bones are ECS components (`Bone2D{parent, translation, rotation, scale}`) solved in the sim tick; the
  atlas-region mesh (≤ 4 weights) deforms on GPU with the same 64-thread compute skinning as 3D (z = layer).

```cpp
// engine/animation/include/engine/animation/flipbook.h
#pragma once
#include <algorithm>
#include <cstdint>
namespace engine::anim {
enum class FlipMode : std::uint8_t { Loop, Once, PingPong };
// ticks since clip start; tick_hz = sim_tick_hz; fps = authored frames per second. count 0/tick_hz 0 => 0.
constexpr std::uint32_t flipbook_frame(std::uint64_t ticks, std::uint32_t tick_hz, std::uint32_t fps, std::uint32_t count,
                                       FlipMode mode) noexcept {
  if (count <= 1 || tick_hz == 0) return 0;
  const std::uint64_t f = ticks * fps / tick_hz;            // ticks < 2^64 / 240 by construction
  if (mode == FlipMode::Loop) return std::uint32_t(f % count);
  if (mode == FlipMode::Once) return std::uint32_t(std::min<std::uint64_t>(f, count - 1));
  const std::uint64_t period = 2ull * (count - 1), k = f % period;     // PingPong: 0 → n−1 → 1
  return std::uint32_t(k < count ? k : period - k);
}
static_assert(flipbook_frame(5, 60, 12, 4, FlipMode::Loop) == 1 && flipbook_frame(50, 60, 12, 4, FlipMode::PingPong) == 2);
}  // namespace engine::anim
```

## 3. Clips, state machines, blend trees, sync groups, inertialization

- **Hierarchical state machines**: parent state holds a child FSM (Locomotion → idle/walk/run/sprint; Reload →
  magazine-out/magazine-in/slide-release); named data-driven transitions; each state owns local variables and a
  sync-group affiliation; flattened to arrays at load (per-character state = node indices + timers).
- **Layers**: lower body = locomotion, upper body = aim/reload, face = facial rig; additive or override; per-layer
  weight is a gameplay output; per-joint mask `std::bitset<256>`. SoA pose blend: `nlerp` rotations, lerp the rest.
- **Blend trees**: 1D speed (idle/walk/jog/run/sprint); 2D Cartesian strafe (x = lateral, y = forward); 2D freeform
  directional; additive branches (breathing, weapon sway, hit reactions). Barycentric weights cached, recomputed
  only when an input changes by > 1e-3. **Sync groups**: members share phase ∈ [0, 1); sample member `i` at
  `phase × duration_i` (never walk at 0.23 against run at 0.81); group phase rate = Σ wᵢ / durationᵢ.
- **Inertialization**: store offset `x0 = source − target` and velocity `v0` per channel at the switch, decay
  `x(t) = (x0 + (v0 + y·x0)·t)·e^(−y·t)`, `y = 2·ln2 / halflife`, halflife 0.15 s (legacy default); rotations use
  the rotation vector `log(q_src · conj(q_dst))`. Legacy used `y = ln2 / halflife` (slower): pin one convention by
  ADR and test. Velocity matching gives C1 continuity, not continuous acceleration.

```cpp
// engine/animation/include/engine/animation/blend.h
#pragma once
#include <cmath>
#include <cstdint>
#include <span>
#include "engine/animation/anim_math.h"
namespace engine::anim {
struct Span1D { std::uint32_t lo = 0, hi = 0; float t = 0.0f; bool valid = false; };
// thresholds sorted ascending. Empty => invalid; one sample, NaN or out-of-range param => clamp to an end sample.
inline Span1D find_span(std::span<const float> thresholds, float param) noexcept {
  const std::uint32_t n = std::uint32_t(thresholds.size());
  if (n == 0) return {};
  if (n == 1 || !(param > thresholds[0])) return {0, 0, 0.0f, true};   // NaN lands here
  if (param >= thresholds[n - 1]) return {n - 1, n - 1, 0.0f, true};
  std::uint32_t hi = 1;
  while (thresholds[hi] < param) ++hi;
  const float span = thresholds[hi] - thresholds[hi - 1];
  return {hi - 1, hi, span > 0.0f ? (param - thresholds[hi - 1]) / span : 0.0f, true};
}
inline float inertialize(float x0, float v0, float halflife, float t) noexcept {   // offset remaining at time t
  if (!(halflife > 0.0f) || !(t >= 0.0f)) return 0.0f;
  const float y = 2.0f * 0.69314718056f / halflife;
  return (x0 + (v0 + y * x0) * t) * std::exp(-y * t);
}
}  // namespace engine::anim
```

## 4. Motion matching (tier3 only)

- Feature vector 27 floats/frame (legacy 27–32): future trajectory positions at t + 0.33 / 0.66 / 1.0 s (3 × 2), facing at the same times
  (3 × 2), foot positions L+R in character space (2 × 3), foot velocities (2 × 3), hip velocity (3); each dimension divided by its
  database std-dev (< 1e-6 ⇒ weight 0), then weighted (trajectory ≈ 3× foot position). Empty DB/no candidate ⇒ keep the blend tree.
- Query every 10–15 sim ticks and on large input change; weighted-L2 nearest neighbour via KD-tree or AABB-pruned
  brute force (`frames × 27` multiply-adds per query; `queries_per_frame × cost ≤ mm_share × frame_budget_ms`);
  switch with inertialization (§3). Replaces locomotion blend trees only; combat stays in the state machine.
- Database = `frames × joints × 7 floats × 4 B` (200,000 × 36 × 28 B = 201.6 MB raw); PCA on joint quaternions
  (top 32 components) or k-means (1024 centroids) + residual: 8–12× (legacy figure, re-measure).

## 5. Inverse kinematics (post-pass after pose evaluation; two-bone analytic ships before full-body IK)

- **Two-bone analytic** (law of cosines; legs, arms, finger grips; ~40 cycles x64): clamp `d ∈ [|l1 − l2| + ε,
  l1 + l2 − ε]`; root `cos α = (l1² + d² − l2²) / (2·l1·d)`, knee `cos β = (l1² + l2² − d²) / (2·l1·l2)`, clamped to
  [−1, 1] before `acos`. Bend = pole projected ⟂ root→target; degenerate pole ⇒ cached bend; target on root ⇒ keep.
- **CCD**: O(joints × iterations), ~10 cycles/iteration, 4–8 iterations, short chains (tail, tentacle). **FABRIK**
  (Aristidou & Lasenby): position-based, exact lengths, rotation limits after; 2–4 iterations; spine, long chains.
- **Foot IK**: ray down from the anim-predicted foot, adjust ankle height, conform to the ground normal (slerp capped
  at 30°), weight → 0 in air via a clip curve; emits foot-plant events (footstep audio). **Hand IK** to the grip
  socket: two-bone + CCD wrist, only when the hand is near. **Look-at**: head 60 % / neck 30 % / spine 10 %, clamped.
- **Full-body IK** (tier3): balanced pelvis, foot-plant preservation, reach without dragging the torso; 80 μs/char.

```cpp
// engine/animation/include/engine/animation/ik.h
#pragma once
#include <algorithm>
#include <cmath>
#include <span>
#include "engine/animation/anim_math.h"
namespace engine::anim {
struct TwoBoneResult { Quat root_delta{}, mid_delta{}; Vec3 bend_dir{}; bool reached = false; };
// Model space a (root) b (mid) c (end). root_global' = root_delta·root_global; mid_global' = mid_delta·root_delta·mid_global
inline TwoBoneResult solve_two_bone(Vec3 a, Vec3 b, Vec3 c, Vec3 target, Vec3 pole, Vec3 cached_bend, float eps = 1e-4f) noexcept {
  TwoBoneResult r{{}, {}, cached_bend, false};
  const float l1 = length(b - a), l2 = length(c - b);
  if (!(l1 > eps) || !(l2 > eps) || !std::isfinite(target.x + target.y + target.z)) return r;   // identity
  const float raw = length(target - a);
  const Vec3 dir = raw < eps ? safe_normalize(b - a, {0, 0, -1}) : (1.0f / raw) * (target - a);
  const float d = std::clamp(raw, std::fabs(l1 - l2) + eps, l1 + l2 - eps);
  r.reached = std::fabs(raw - d) <= eps;
  const float cos_a = std::clamp((l1 * l1 + d * d - l2 * l2) / (2.0f * l1 * d), -1.0f, 1.0f);
  const float sin_a = std::sqrt(std::max(0.0f, 1.0f - cos_a * cos_a));
  Vec3 pv = (pole - a) - dot(pole - a, dir) * dir;
  if (dot(pv, pv) < eps * eps) pv = cached_bend - dot(cached_bend, dir) * dir;
  r.bend_dir = safe_normalize(pv, any_perp(dir));
  const Vec3 b_new = a + (l1 * cos_a) * dir + (l1 * sin_a) * r.bend_dir, c_new = a + d * dir;
  r.root_delta = from_to(b - a, b_new - a);
  const Vec3 c_rot = a + rotate(r.root_delta, c - a);             // end effector after the root rotation
  r.mid_delta = from_to(c_rot - b_new, c_new - b_new);
  return r;
}
// p[0] is the pinned root; len[i] = |p[i+1] − p[i]|. Returns iterations used, −1 on invalid input.
inline int solve_fabrik(std::span<Vec3> p, std::span<const float> len, Vec3 target, int max_iter = 4, float tol = 1e-3f) noexcept {
  if (p.size() < 2 || len.size() != p.size() - 1 || !std::isfinite(target.x + target.y + target.z)) return -1;
  float total = 0.0f;
  for (const float l : len) { if (!(l > 0.0f) || !std::isfinite(l)) return -1; total += l; }
  const Vec3 root = p[0];
  if (const Vec3 dir = safe_normalize(target - root, {0, 1, 0}); length(target - root) >= total) {   // unreachable
    for (std::size_t i = 1; i < p.size(); ++i) p[i] = p[i - 1] + len[i - 1] * dir;                   // straighten
    return 0;
  }
  for (int it = 0; it < max_iter; ++it) {
    if (length(p.back() - target) <= tol) return it;
    p.back() = target;                                              // backward pass
    for (std::size_t i = p.size() - 1; i-- > 0;) p[i] = p[i + 1] + len[i] * safe_normalize(p[i] - p[i + 1], {0, 1, 0});
    p[0] = root;                                                    // forward pass
    for (std::size_t i = 1; i < p.size(); ++i) p[i] = p[i - 1] + len[i - 1] * safe_normalize(p[i] - p[i - 1], {0, 1, 0});
  }
  return max_iter;
}
}  // namespace engine::anim
```

## 6. Skinning: LBS, dual-quaternion, GPU compute

- **LBS**: ≤ 4 influences, Σw = 1; fast, GPU-native; candy-wrapper artefact at twisting joints. **Dual-quaternion
  skinning** (Kavan et al.): no candy-wrapper, more ALU; 8-float palette vs 12 for 3×4 affine — benchmark the whole
  pass (legacy estimate ~1.3× LBS); no scale (scaled rigs stay LBS); flip each DQ into the first influence's
  hemisphere (antipodality), normalise by the real part's norm.
- **Compute skinning**: 64-thread groups, one thread per vertex, output buffer consumed by shadow + main passes;
  required for ray tracing (BLAS refit needs skinned positions in memory). The CPU code below is the `visual` oracle.
  `(float3x3)M` normals are exact only without non-uniform scale (else inverse-transpose). Majorness/`-Zpr`: see
  `hal-rhi-and-shaders`.

```cpp
// engine/animation/include/engine/animation/skinning.h
#pragma once
#include <cstddef>
#include <cstdint>
#include <span>
#include "engine/animation/anim_math.h"
namespace engine::anim {
struct Mat34 { float m[3][4]; };                                   // rows; p' = M · [p, 1]
struct SkinVertex { Vec3 pos, nrm; std::uint16_t joint[4]; float weight[4]; };
struct DualQuat { Quat real{}, dual{0.0f, 0.0f, 0.0f, 0.0f}; };
static_assert(sizeof(Mat34) == 48 && sizeof(SkinVertex) == 48 && sizeof(DualQuat) == 32);
static_assert(offsetof(SkinVertex, joint) == 24 && offsetof(SkinVertex, weight) == 32);
inline Vec3 xform(const Mat34& a, Vec3 p, float w) noexcept {     // w = 1 point, 0 direction
  return {a.m[0][0] * p.x + a.m[0][1] * p.y + a.m[0][2] * p.z + a.m[0][3] * w,
          a.m[1][0] * p.x + a.m[1][1] * p.y + a.m[1][2] * p.z + a.m[1][3] * w,
          a.m[2][0] * p.x + a.m[2][1] * p.y + a.m[2][2] * p.z + a.m[2][3] * w};
}
// palette[j] = model_from_joint[j] · inverse_bind[j]. Out-of-range joint indices contribute nothing.
inline void skin_lbs(std::span<const SkinVertex> in, std::span<const Mat34> palette, std::span<Vec3> pos, std::span<Vec3> nrm) noexcept {
  if (pos.size() < in.size() || nrm.size() < in.size()) return;      // undersized output: write nothing (tested)
  for (std::size_t v = 0; v < in.size(); ++v) {
    Vec3 p{}, n{};
    for (int i = 0; i < 4; ++i) {
      const float w = in[v].weight[i];
      if (w == 0.0f || in[v].joint[i] >= palette.size()) continue;
      p = p + w * xform(palette[in[v].joint[i]], in[v].pos, 1.0f);
      n = n + w * xform(palette[in[v].joint[i]], in[v].nrm, 0.0f);
    }
    pos[v] = p, nrm[v] = safe_normalize(n, in[v].nrm);
  }
}
inline DualQuat make_dq(Quat r, Vec3 t) noexcept { return {r, scale(Quat{t.x, t.y, t.z, 0.0f} * r, 0.5f)}; }   // dual = ½(t,0)·real
inline Vec3 dq_skin_point(std::span<const DualQuat> dq, const SkinVertex& v) noexcept {
  DualQuat b{{0.0f, 0.0f, 0.0f, 0.0f}, {0.0f, 0.0f, 0.0f, 0.0f}};
  if (dq.empty()) return v.pos;                                      // empty palette: bind pose, never dq[0]
  const Quat pivot = dq[v.joint[0] < dq.size() ? v.joint[0] : 0].real;
  for (int i = 0; i < 4; ++i) {
    if (v.weight[i] == 0.0f || v.joint[i] >= dq.size()) continue;
    const DualQuat& q = dq[v.joint[i]];
    const float w = qdot(pivot, q.real) < 0.0f ? -v.weight[i] : v.weight[i];   // antipodality
    b.real = {b.real.x + w * q.real.x, b.real.y + w * q.real.y, b.real.z + w * q.real.z, b.real.w + w * q.real.w};
    b.dual = {b.dual.x + w * q.dual.x, b.dual.y + w * q.dual.y, b.dual.z + w * q.dual.z, b.dual.w + w * q.dual.w};
  }
  const float l = std::sqrt(qdot(b.real, b.real));
  if (!(l > 0.0f)) return v.pos;
  const Quat r = scale(b.real, 1.0f / l), d = scale(b.dual, 1.0f / l);
  const Quat t = d * conj(r);                                        // translation = 2 · (dual · conj(real)).xyz
  return rotate(r, v.pos) + Vec3{2.0f * t.x, 2.0f * t.y, 2.0f * t.z};
}
}  // namespace engine::anim
```

```hlsl
// engine/animation/shaders/skin_lbs.hlsl — one thread per vertex, 64-thread groups; dispatch ceil(count / 64)
struct SkinVertex { float3 pos; float3 nrm; uint2 joints16; float4 weights; };   // 48 B, matches the C++ static_asserts
StructuredBuffer<SkinVertex> gInput : register(t0);  StructuredBuffer<float3x4> gPalette : register(t1);
RWStructuredBuffer<float3> gOutPos : register(u0);   RWStructuredBuffer<float3> gOutNrm : register(u1);
cbuffer SkinConstants : register(b0) { uint gVertexCount; uint gJointCount; uint2 gPad; };
[numthreads(64, 1, 1)]
void SkinCS(uint3 tid : SV_DispatchThreadID) {
  const uint vid = tid.x;  if (vid >= gVertexCount) return;
  const SkinVertex v = gInput[vid];
  const uint j[4] = { v.joints16.x & 0xFFFF, v.joints16.x >> 16, v.joints16.y & 0xFFFF, v.joints16.y >> 16 };
  float3x4 M = (float3x4)0;
  [unroll] for (int i = 0; i < 4; ++i) { if (j[i] < gJointCount) M += gPalette[j[i]] * v.weights[i]; }
  gOutPos[vid] = mul(M, float4(v.pos, 1.0f));  gOutNrm[vid] = normalize(mul(M, float4(v.nrm, 0.0f)));
}
```

## 7. Clip compression: ACL and smallest-three

Raw: 200 joints × (4 + 3) floats × 4 B × 30 Hz = 168 KB/s; a 2-hour cutscene = 1.21 GB. Use **ACL** (Animation
Compression Library, Frechette, MIT) — never a home-grown clip codec. ACL picks the lowest per-track bit rate meeting
a per-joint precision target and stores rotations W-dropped; release and default precision: probe at build time.
Legacy text credited smallest-three to ACL; it is the engine's own packing (network pose replication, motion-matching
databases, clips when ACL is unavailable):

- 2-bit index of the largest component + three 16-bit components = **2 + 3×16 = 50 bits** per quaternion vs 128.
  The stored three lie in [−1/√2, +1/√2] (the largest has magnitude ≥ 1/2); sign canonicalised so the dropped
  component is ≥ 0 and rebuilt as `+sqrt(1 − a² − b² − c²)` (one sqrt). Quantisation step = √2 / 65535 ≈ 2.16e-5.
- Variable bit rate per track (finger curl 8 bits, spine 16) vs an error threshold (legacy 0.01 rad): ~2× smaller
  than uniform quantisation. Decompress into SoA pose buffers (rotation, translation, scale separate).

```cpp
// engine/animation/include/engine/animation/quat_pack.h
#pragma once
#include <array>
#include <cmath>
#include <cstdint>
#include "engine/animation/anim_math.h"
namespace engine::anim {
// Bit layout in the low 50 bits: [1:0] idx | [17:2] a | [33:18] b | [49:34] c
inline constexpr float kInvSqrt2 = 0.70710678118654752f;
inline constexpr float kQuatMax = float((1u << 16) - 1);   // 65535, the 16-bit span
struct QuantQuat { std::uint64_t packed; };                  // only the low 50 bits are used
inline std::uint16_t quant_component(float v) noexcept {   // [-1/√2, +1/√2] -> [0, 65535]
  const float n = (v + kInvSqrt2) / (2.0f * kInvSqrt2), c = n < 0.f ? 0.f : (n > 1.f ? 1.f : n);
  return static_cast<std::uint16_t>(c * kQuatMax + 0.5f);
}
inline float dequant_component(std::uint16_t u) noexcept { return (static_cast<float>(u) / kQuatMax) * (2.0f * kInvSqrt2) - kInvSqrt2; }
inline QuantQuat pack(Quat q) noexcept {
  const float c[4] = {q.x, q.y, q.z, q.w};
  std::uint32_t idx = 0;                                      // largest-magnitude component
  for (std::uint32_t i = 1; i < 4; ++i)
    if (std::fabs(c[i]) > std::fabs(c[idx])) idx = i;
  const float s = c[idx] < 0.f ? -1.f : 1.f;                  // make dropped component >= 0
  const std::uint16_t a = quant_component(s * c[(idx + 1) & 3]), b = quant_component(s * c[(idx + 2) & 3]),
                      d = quant_component(s * c[(idx + 3) & 3]);
  return {std::uint64_t(idx) | (std::uint64_t(a) << 2) | (std::uint64_t(b) << 18) | (std::uint64_t(d) << 34)};
}
inline Quat unpack(QuantQuat q) noexcept {
  const std::uint32_t idx = std::uint32_t(q.packed & 0x3);
  const float a = dequant_component(std::uint16_t((q.packed >> 2) & 0xFFFF));
  const float b = dequant_component(std::uint16_t((q.packed >> 18) & 0xFFFF));
  const float c = dequant_component(std::uint16_t((q.packed >> 34) & 0xFFFF));
  const float d2 = 1.f - (a * a + b * b + c * c);
  const float d = d2 > 0.f ? std::sqrt(d2) : 0.f;             // reconstructed largest, >= 0
  std::array<float, 4> xyzw{};
  xyzw[(idx + 1) & 3] = a, xyzw[(idx + 2) & 3] = b, xyzw[(idx + 3) & 3] = c, xyzw[idx] = d;
  return Quat{xyzw[0], xyzw[1], xyzw[2], xyzw[3]};
}
}  // namespace engine::anim
```

## 8. Root motion, procedural animation, crowds, cloth/hair, faces

- **Root motion**: per tick sample the root's model-space delta (translation + yaw) over `[t, t + Δt]` on sim time;
  the controller applies it (physics decides); loops add `cycles × clip delta`; hashed sim state. **Motion warping**:
  scale the remaining root translation so it ends exactly on the world target at clip end; slerp the rotation.
- **Active ragdoll**: PD per joint `τ = kp·(θ_target − θ) − kd·ω`, target pose from the graph, stiffness per joint
  (spine stiffer than fingers), anim↔ragdoll weight from impact/damage/state. Behaviour-driven ragdolls (stagger,
  catch-fall, shield head) cost 2–4 ms per actor (legacy) ⇒ tier3 hero NPCs and cinematic deaths only.
- **Crowd LOD** (legacy target: 10,000 visible at 60 Hz in 5 ms): tick every frame ≤ 10 m, every 2 ≤ 40 m, every
  4–8 ≤ 100 m, VAT imposter beyond; phase-staggered `(frame + entity_id) % period == 0`. Levels: L0 full rig + DQS +
  face + cloth (hero radius) → L1 full rig LBS, no cloth → L2 half rig (30 joints) LBS → L3 VAT imposter with 4
  cycles → L4 billboard. **VAT**: bone palettes baked into a texture array (Y = joint, X = frame), per-instance time
  offset, zero CPU skinning (40–100k extras, legacy).
- **Cloth (XPBD)**: distance (edges), bending (dihedral/hinge), collision (body capsules); 10–20 iterations for a
  shirt, 40+ for a cape with self-collision; GPU compute, 64-thread groups; target 0.4 ms per character GPU
  (legacy). Per constraint: `Δλ = (−C − α̃·λ) / (Σ wᵢ|∇ᵢC|² + α̃)`, `α̃ = α / Δt²`, `Δxᵢ = wᵢ·∇ᵢC·Δλ`, `λ` reset
  per substep; distance constraint `C = |x1 − x2| − rest`, `∇C = ±n`; skip when `|x1 − x2| ≤ 1e-9` or `w1 + w2 = 0`.
- **Hair** (tier3): follow-the-leader strand chains within 8 m in the frustum, cards beyond; Marschner R/TT/TRT ≈
  1.2× skin shader cost. **Faces**: FACS 46 action units → blend shapes (50–200 per hero face; compute, one thread
  per vertex, Σ delta × weight) or 60–120 face joints for crowds; viseme lip sync (JALI jaw/lip axes, tier3);
  wrinkle maps blended by AU weight before lighting. ML corrective deformers (tier3): GPU compute; NPU only if measured.

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| float time accumulation for gameplay frames / root motion | drift, replay mismatch | integer ticks → `flipbook_frame`, sim-time sampling |
| visual pose (IK, cloth, crowd LOD) feeding sim decisions | sim depends on presentation and frame rate | sim reads root motion/events only |
| heap allocation or virtual dispatch per joint per frame | hot-path cost, fragmentation | Frame-tier scratch, flattened node arrays, `switch` |
| `acos` of an unclamped cosine; IK without degenerate guards | NaN poses propagate into skinning | clamp to [−1, 1], ε-guarded lengths, cached bend |
| own clip codec instead of ACL | years of error-metric work already solved | ACL; smallest-three only for replication/MM |
| blending quaternions without hemisphere flip | long-way interpolation, DQS collapse | `nlerp` sign flip, DQS antipodality |
| CPU skinning of > 1 hero on tier2+; > 4 influences | CPU budget; asset contract | 64-thread compute LBS; cook limits to 4 |

## Fallback ladder

Motion matching → blend trees → clip state machine (2D: skeletal 2D → flipbook).

| step | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| 0 → 1 | `perf`: `anim_p99_ms > anim_share × frame_budget_ms` with motion matching, or no locomotion database passes `asset_lint` | data-driven locomotion variety; hand-authored 1D/2D blend spaces instead |
| 1 → 2 | blend trees over budget or `replay` mismatch traced to blend evaluation | blending smoothness: clip-to-clip crossfades only (fixed 0.2 s default, ADR) |
| 2D 0 → 1 | 2D skeletal `visual`/`perf` failing | runtime aiming and bone blending; memory per atlas grows |

## Milestone acceptance

Unit (`ctest -L unit`, seeds from M0 `Pcg32`, seed 1234): `flipbook_count_zero_and_one`, `flipbook_tick_hz_zero`,
`flipbook_pingpong_sequence`, `flipbook_ticks_large_no_overflow`, `find_span_empty_invalid`, `find_span_single`,
`find_span_nan_param_clamps_low`, `find_span_duplicate_thresholds_t_zero`, `nlerp_opposite_hemisphere_short_arc`,
`from_to_antiparallel_is_180`, `inertialize_t0_equals_x0`, `inertialize_zero_or_negative_halflife`, `inertialize_halflife_convention`,
`two_bone_reachable_end_hits_target_1e-4`, `two_bone_unreachable_straightens`, `two_bone_target_on_root`,
`two_bone_zero_length_bone_identity`, `two_bone_nan_target_identity`, `two_bone_pole_collinear_uses_cached`,
`two_bone_bone_lengths_preserved`, `fabrik_single_joint_rejected`, `fabrik_zero_or_negative_length_rejected`,
`fabrik_unreachable_straight_line`, `fabrik_converges_le_4_iterations`, `lbs_weights_zero_vertex_at_origin`,
`lbs_joint_index_out_of_range_ignored`, `lbs_identity_palette_identity`, `dqs_equals_lbs_for_single_influence_1e-5`,
`dqs_antipodal_influences_no_collapse`, `dqs_empty_palette_bind_pose`, `skin_output_span_too_small_writes_nothing`,
`mm_zero_stddev_dimension_weight_zero`, `mm_empty_database_keeps_stream`, `mm_bruteforce_equals_kdtree_seed1234`,
`sync_group_phase_weights_sum_1`, `blend2d_degenerate_triangle_nearest_vertex`, `fsm_same_tick_transitions_priority_order`,
`motion_warp_zero_duration_snaps`, `smallest_three_roundtrip_error_le_1e-4_on_10000_random`,
`smallest_three_negative_largest_canonicalised`, `smallest_three_axis_aligned_identity`, `xpbd_coincident_points_noop`,
`xpbd_both_pinned_noop`, `xpbd_zero_compliance_restores_rest_length`, `root_motion_loop_wrap_accumulates_cycles`,
`crowd_lod_phase_stagger_deterministic`.

Gates (`python3 scripts/verify.py --milestone <ID>`): `asset_lint` — skins ≤ 4 influences, Σw within 1e-3, `parent[i] < i`. `visual` —
skinned character golden (CPU reference skinning) SSIM ≥ `tests/golden/thresholds.json`; GPU vs CPU skinned positions max error ≤ 1e-4 ×
model bounding radius. `replay` — when root motion/events drive the sim: 600 ticks, seed 1234, identical hash twice and with `--threads
1`. `tsan` — parallel pose jobs clean. `perf` — `anim_p99_ms ≤ anim_share × frame_budget_ms` at the vertical-slice character count (crowd
genres: the profile's unit count), Mann-Whitney U vs baseline per the gate table.

## Host cooperation

- The builder delegates to `role_bindings["animation-2d-and-3d"]` (this blueprint as brief), keeps every gate, loads host
  path rules matching `engine/animation/**` first; reviews go to bound `performance`/`architecture` roles.
- Content via Asset Request Briefs (`scripts/builder_ctl.py brief`): `skeletal_anim_3d` (glb skins + clips, `max_bones`, `max_influences: 4`),
  `mesh_3d`, `sprite_2d` (PNG+JSON flipbooks / 2D rigs); each ends in `procedural_fallback` (capsule rig + sine clips, coloured-quad flipbook).

## Sources (verified 2026-12)

- ACL https://github.com/nfrechette/acl (MIT; release, default precision: probe at build time), https://nfrechette.github.io
- glTF 2.0 skins https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html ; FABRIK http://www.andreasaristidou.com/FABRIK.html
- https://theorangeduck.com/page/simple-two-joint , https://theorangeduck.com/page/spring-roll-call ,
  https://theorangeduck.com/page/learned-motion-matching ; XPBD https://matthias-research.github.io/pages/publications/XPBD.pdf
- Papers/talks (URLs: probe at build time): Kavan et al. 2008 (DQ blending); Clavet, GDC 2016 (motion matching); Bollo, GDC 2018
  (inertialization); Edwards et al., SIGGRAPH 2016 (JALI); Ekman & Friesen (FACS).
