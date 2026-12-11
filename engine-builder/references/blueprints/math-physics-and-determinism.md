# Math, Physics and Determinism — Blueprint

> **Load when** a milestone lists `math-physics-and-determinism` (SIMD math, broadphase/culling, physics SDK
> seam, fixed step, replay hashing); always when `profile.determinism != none` and the milestone gates `replay`.
> · **Module paths** `engine/math/`, `engine/physics/`
> · **Tiers** tier1_indie (Box2D v3.2 / grid), tier2_aa (Box2D v3.2 or Jolt 5.x), tier3_aaa (Jolt 5.x; tier3-only items marked)
> · **Prerequisite blueprints** `references/blueprints/core-memory-and-cpp23.md`,
> `references/blueprints/jobs-and-threading.md` (physics step on the job system), `references/blueprints/world-ecs-and-lwc.md`

Builds on M0 `engine/sim` (`FixedTimestep`, `extract()`), `engine/core` (`random.h` PCG32, `hash.h` StateHasher,
`result.h`, `handle.h`). Gameplay sees only `IPhysicsWorld`; it never includes `Jolt/` or `box2d/` headers.

## Decision summary

| Profile | Default | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- |
| tier1_indie 2D (platformer, puzzle) | Box2D v3.2 (`subStepCount` 4) | `UniformGrid2D` only, no SDK, when every collider is a circle/AABB and there are 0 joints and 0 stacking | custom spatial-hash collision scoped to the slice |
| tier1_indie 2D bullet hell | `UniformGrid2D` for bullets (§3) + Box2D v3.2 only for actors that need contacts | Box2D for bullets never: > 1 000 short-lived bodies/s churns its broadphase | grid only |
| tier1_indie 2D rollback fighter (`lockstep_cross_platform`) | Own kinematic hit/hurt boxes in `Fixed16_16` (§2), no rigid-body SDK | Box2D v3.2 when rigid bodies are a design pillar (cross-platform determinism claimed since v3.1: prove it with the `replay` gate on every target) | float hit boxes + strict FP flags |
| tier2_aa 3D (XR: `sim_tick_hz` 90, physics hands tier2+) | Jolt 5.x | Box2D v3.2 when the game is 2D-in-3D (all motion in one plane) | custom grid collision |
| tier3_aaa 3D | Jolt 5.x; `DOUBLE_PRECISION=ON` when `world_scale == large_world_64bit` | PhysX 5 only by ADR for GPU particles/cloth (never deterministic state); Havok only for an already-licensed franchise pipeline | Jolt kinematic-only |
| any, `determinism == lockstep_cross_platform` | Jolt `CROSS_PLATFORM_DETERMINISTIC=ON` (~8% slower) / Box2D v3.2 / fixed-point; §6 flags | fixed-point when state fits Q16.16 (|x| < 32 768, step 1.52587890625e-5) | delay-based lockstep owns the inputs |

Thresholds are policy defaults (§3); change them only with `perf` evidence recorded in the milestone ADR.

## 1. SIMD math layer (`engine/platform` owns every intrinsic and `#if`)

`engine/math` builds `Vec4/Mat4/Quat` on `pal::Simd4f`; sim math is fixed at 4 lanes on every target (no AVX/SVE
dispatch for state that is hashed). Render/culling kernels may dispatch AVX2/AVX-512 by CPUID + measured benefit.

```cpp
// engine/platform/include/engine/platform/simd4f.h
#pragma once
#if defined(__SSE2__) || defined(_M_X64)
#include <emmintrin.h>
namespace pal {
using Simd4f = __m128;
inline Simd4f load4(const float* p) noexcept { return _mm_loadu_ps(p); }
inline void store4(float* p, Simd4f v) noexcept { _mm_storeu_ps(p, v); }
inline Simd4f add(Simd4f a, Simd4f b) noexcept { return _mm_add_ps(a, b); }
inline Simd4f mul(Simd4f a, Simd4f b) noexcept { return _mm_mul_ps(a, b); }
inline Simd4f sqrt(Simd4f a) noexcept { return _mm_sqrt_ps(a); }          // IEEE correctly rounded
inline Simd4f min(Simd4f a, Simd4f b) noexcept { return _mm_min_ps(a, b); }  // == (a < b ? a : b) per lane
inline Simd4f max(Simd4f a, Simd4f b) noexcept { return _mm_max_ps(a, b); }  // == (a > b ? a : b) per lane
} // namespace pal
#elif defined(__ARM_NEON) || defined(_M_ARM64)
#include <arm_neon.h>
namespace pal {
using Simd4f = float32x4_t;
inline Simd4f load4(const float* p) noexcept { return vld1q_f32(p); }
inline void store4(float* p, Simd4f v) noexcept { vst1q_f32(p, v); }
inline Simd4f add(Simd4f a, Simd4f b) noexcept { return vaddq_f32(a, b); }
inline Simd4f mul(Simd4f a, Simd4f b) noexcept { return vmulq_f32(a, b); }
inline Simd4f sqrt(Simd4f a) noexcept { return vsqrtq_f32(a); }
// NOT vminq/vmaxq: they propagate NaN and order -0 < +0, which differs from SSE and breaks bit identity.
inline Simd4f min(Simd4f a, Simd4f b) noexcept { return vbslq_f32(vcltq_f32(a, b), a, b); }
inline Simd4f max(Simd4f a, Simd4f b) noexcept { return vbslq_f32(vcgtq_f32(a, b), a, b); }
} // namespace pal
#else
#error "engine_pal: no SSE2/NEON ISA detected; add a backend here, never in engine/math"
#endif
```

- `Vec4::operator[]` uses deducing `this` (`template <class Self> auto&& operator[](this Self&& self, std::size_t i)`):
  one function for const/non-const. `normalized()` → `std::expected<Vec4, MathError>` (`DegenerateVector` if `len² < 1e-30f`).
- `rsqrt_nr` (`_mm_rsqrt_ss`/`vrsqrte_f32` + one Newton-Raphson step `y·(1.5 − 0.5·x·y²)`) is RENDER-ONLY: the seed
  table differs per vendor, so no NR count makes it bit-identical. fp16 (`_Float16`, F16C) only for GPU/vertex data.
- `std::mdspan` behind `__cpp_lib_mdspan`; C++26 `<simd>`/`<linalg>` behind `__cpp_lib_simd`/`__cpp_lib_linalg`; this layer stays the fallback.

## 2. Deterministic scalar math and fixed-point

IEEE-754 makes `+ − × ÷ sqrt` correctly rounded, hence bit-identical once contraction is off (§6). libm transcendentals
differ between glibc, the Windows CRT, Bionic and console SDKs: sim calls only `det::` (or `JPH::Sin/Cos`, `b2ComputeCosSin`/`b2Atan2`).

```cpp
// engine/math/include/engine/math/det_math.h
#pragma once
#include <cmath>
#include <cstdint>
#include <limits>
#include <numbers>
namespace engine::math::det {
struct SinCos { float s, c; };
// Cody-Waite reduction to r in [-pi/4, pi/4] (exact for |k| < 2^20, |x| < 1.6e6), Taylor to r^9 / r^10. NaN/inf → NaN;
// larger |x| is first folded by exact IEEE fmod (deterministic, less accurate). No float→int cast of k (UB for huge k).
[[nodiscard]] inline SinCos sincos(float xf) noexcept {
    if (!std::isfinite(xf)) return {std::numeric_limits<float>::quiet_NaN(), std::numeric_limits<float>::quiet_NaN()};
    constexpr double kTwoOverPi = 0.63661977236758134308, kPio2Hi = 1.5707963267341256e+00, kPio2Lo = 6.0771005065061922e-11;
    const double x = std::fabs(double{xf}) > 1.6e6 ? std::fmod(double{xf}, 6.283185307179586) : double{xf};
    const double k = std::floor(x * kTwoOverPi + 0.5), r = (x - k * kPio2Hi) - k * kPio2Lo, r2 = r * r;
    const double s = r * (1.0 + r2 * (-1.0 / 6 + r2 * (1.0 / 120 + r2 * (-1.0 / 5040 + r2 * (1.0 / 362880)))));
    const double c = 1.0 + r2 * (-0.5 + r2 * (1.0 / 24 + r2 * (-1.0 / 720 + r2 * (1.0 / 40320 + r2 * (-1.0 / 3628800)))));
    const auto S = static_cast<float>(s), C = static_cast<float>(c);
    switch (static_cast<int>(std::fmod(k, 4.0)) & 3) { case 0: return {S, C}; case 1: return {C, -S}; case 2: return {-S, -C}; default: return {-C, S}; }
}
// |t| <= 1: two half-angle steps atan t = 2 atan(t / (1 + sqrt(1 + t^2))) give |t| <= tan(pi/16), then Taylor to t^15.
[[nodiscard]] inline double atan_unit(double t) noexcept {
    t = t / (1.0 + std::sqrt(1.0 + t * t));
    t = t / (1.0 + std::sqrt(1.0 + t * t));
    const double t2 = t * t;
    return 4.0 * t * (1.0 + t2 * (-1.0 / 3 + t2 * (1.0 / 5 + t2 * (-1.0 / 7 + t2 * (1.0 / 9 + t2 * (-1.0 / 11
                     + t2 * (1.0 / 13 + t2 * (-1.0 / 15))))))));
}
[[nodiscard]] inline float atan2(float yf, float xf) noexcept {     // -0.0 is treated as +0.0
    const double y = yf, x = xf, ax = std::fabs(x), ay = std::fabs(y);
    if (ax == 0.0 && ay == 0.0) return 0.0f;
    double a = ay <= ax ? atan_unit(ay / ax) : std::numbers::pi / 2 - atan_unit(ax / ay);
    if (x < 0.0) a = std::numbers::pi - a;
    return static_cast<float>(y < 0.0 ? -a : a);
}
} // namespace engine::math::det
```

Q16.16 suits cross-architecture lockstep when range fits; it is optional for same-binary float rollback.

```cpp
// engine/math/include/engine/math/fixed.h
#pragma once
#include <cstdint>
#include <limits>
namespace engine::math {
struct Fixed16_16 {
    std::int32_t raw;
    static constexpr std::int32_t kShift = 16;
    static constexpr std::int64_t kLo = std::numeric_limits<std::int32_t>::min(), kHi = std::numeric_limits<std::int32_t>::max();
    static constexpr Fixed16_16 from_int(std::int32_t i) noexcept { return {static_cast<std::int32_t>(static_cast<std::uint32_t>(i) << kShift)}; }
    static constexpr std::int32_t clamp(std::int64_t v) noexcept { return static_cast<std::int32_t>(v < kLo ? kLo : (v > kHi ? kHi : v)); }
    // Wrapping multiply: fast; silently overflows when the true result exceeds int32 (provably-in-range inputs only).
    constexpr Fixed16_16 operator*(Fixed16_16 r) const noexcept { return {static_cast<std::int32_t>((static_cast<std::int64_t>(raw) * r.raw) >> kShift)}; }
    // Saturating: |product| <= 2^62 fits int64; >> on negatives is arithmetic (C++20). A silent wrap desyncs peers.
    constexpr Fixed16_16 mul_sat(Fixed16_16 r) const noexcept { return {clamp((static_cast<std::int64_t>(raw) * r.raw) >> kShift)}; }
    constexpr Fixed16_16 div_sat(Fixed16_16 r) const noexcept {      // x / 0 saturates toward the sign of x
        if (r.raw == 0) return {raw < 0 ? static_cast<std::int32_t>(kLo) : static_cast<std::int32_t>(kHi)};
        return {clamp(static_cast<std::int64_t>(raw) * 65536 / r.raw)};
    }
    constexpr float to_float() const noexcept { return static_cast<float>(raw) * (1.0f / 65536.0f); } // presentation only
};
static_assert(Fixed16_16::from_int(30000).mul_sat(Fixed16_16::from_int(30000)).raw == std::numeric_limits<std::int32_t>::max());
static_assert(Fixed16_16::from_int(7).div_sat(Fixed16_16::from_int(2)).raw == 229376);   // 3.5 * 65536
} // namespace engine::math
```

## 3. Spatial structures, culling, collision pipeline

| Structure | Build / query | Choose when | Avoid for |
| --- | --- | --- | --- |
| BVH (SAH) | O(n log n) / O(log n) | static meshes, raycasts | high-churn dynamics |
| Loose octree | O(n log n) / O(log n) | mixed static/dynamic queries, VFX | deep non-uniform scenes |
| Uniform grid / spatial hash | O(n) / O(1) avg | bounded world, radii within 4× (cell = 2·r_max): bullets, particles | sparse / large worlds |
| DBVT (SAP for low-churn, static-heavy scenes) | O(n) / O(log n) | dynamic broadphase, radii vary > 4× or unbounded world | static geometry |
| GPU compute culling | — | > ~500k instances (CPU wins below ~50k; between: measure) | CPU-only CI paths |

- **BVH-SAH:** binned (16 bins, Wald 2007), split cost `C = C_trav + (A_L/A_P)·N_L·C_isect + (A_R/A_P)·N_R·C_isect`,
  leaf target 4 primitives; refit per frame for small motion (O(n)); rebuild every ~60 frames or when SAH cost degrades 1.8×.
- **Loose octree:** node bounds 2× natural extent; depth cap 8 for a 16 km world ⇒ leaves 16 000 / 2⁸ = 62.5 m.
- **Frustum:** Gribb-Hartmann planes from `VP` rows (depth [0,1]): `r3+r0, r3−r0, r3+r1, r3−r1, r2, r3−r2`, normalised
  once per frame. Under reverse-Z `r2` is the **far** plane and `r3−r2` the near plane; with the infinite-far reverse-Z
  projection `r2`'s normal is zero, so skip any plane with `|n| < 1e-6` (no far plane) instead of dividing by 0. AABB (centre c, half-extent e) is outside iff `dot(n,c)+d < −(|n.x|e.x + |n.y|e.y + |n.z|e.z)` for any
  plane; SIMD 4 AABBs/iteration; BVH traversal skips tests under fully-inside nodes; per-thread output in frame-scratch.
  Legacy target 2 million AABBs/ms on one Zen2 core: aspirational, measured by `perf`, never a pass threshold.
- **Narrow phase:** sphere-X analytic (never GJK); SAT for box-box (5–10× faster than GJK/EPA on OBBs); GJK (distance) + EPA (penetration) DELEGATED to the SDK —
  never hand-roll them. Manifold: Sutherland-Hodgman face clip reduced to ≤ 4 points (deepest + 3 maximising area);
  warm-start cached λ per contact.
- **CCD:** per-body flag only (Jolt `EMotionQuality::LinearCast`, Box2D `isBullet` for dynamic-vs-dynamic;
  `b2WorldDef::enableContinuous` covers dynamic-vs-static). Enable when `|v|·Δt > r_min` (smallest radius/half-extent):
  80 km/h = 22.2 m/s moves 0.37 m per 60 Hz tick. TOI tolerance 1e-4 s; budget ≤ 5% of bodies with CCD. Speculative
  contacts are the cheaper default (Jolt `PhysicsSettings::mSpeculativeContactDistance` = 0.02 m; Box2D v3 built in).

```cpp
// engine/physics/include/engine/physics/uniform_grid_2d.h — counting sort, deterministic pair order.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <engine/core/assert.h>
#include <span>
#include <vector>
namespace engine::physics {
struct Circle { float x, y, r; };  struct Pair { std::uint32_t a, b; };
class UniformGrid2D {                      // cell_size >= 2 * r_max, so neighbours are the 3x3 block
public:
    UniformGrid2D(float min_x, float min_y, float cell_size, std::uint32_t cols, std::uint32_t rows)   // FATAL on 0 / bad cell
        : min_x_(min_x), min_y_(min_y), inv_cell_(1.0f / cell_size), cols_(cols), rows_(rows), start_(std::size_t{cols} * rows + 1) {
        FATAL_ASSERT(cols > 0 && rows > 0 && cell_size > 0.0f && std::isfinite(cell_size), "UniformGrid2D: empty grid or bad cell"); }
    void build(std::span<const Circle> items) {        // O(n); allocation-free once vectors reached capacity
        cell_of_.resize(items.size()); sorted_.resize(items.size());
        std::fill(start_.begin(), start_.end(), 0u);
        for (std::size_t i = 0; i < items.size(); ++i) { cell_of_[i] = cell(items[i]); ++start_[cell_of_[i] + 1]; }
        for (std::size_t c = 1; c < start_.size(); ++c) start_[c] += start_[c - 1];
        cursor_.assign(start_.begin(), start_.end() - 1);
        for (std::size_t i = 0; i < items.size(); ++i) sorted_[cursor_[cell_of_[i]]++] = static_cast<std::uint32_t>(i);
    }
    void pairs(std::span<const Circle> it, std::vector<Pair>& out) const {   // each pair once, a < b
        static constexpr int kFwd[4][2] = {{1, 0}, {-1, 1}, {0, 1}, {1, 1}};
        for (std::uint32_t cy = 0; cy < rows_; ++cy) for (std::uint32_t cx = 0; cx < cols_; ++cx) {
            const std::uint32_t c = cy * cols_ + cx;
            for (std::uint32_t i = start_[c]; i < start_[c + 1]; ++i) {
                for (std::uint32_t j = i + 1; j < start_[c + 1]; ++j) test(it, sorted_[i], sorted_[j], out);
                for (const auto& d : kFwd) {
                    const std::int64_t nx = std::int64_t{cx} + d[0], ny = std::int64_t{cy} + d[1];
                    if (nx < 0 || ny < 0 || nx >= cols_ || ny >= rows_) continue;
                    const auto n = static_cast<std::uint32_t>(ny * cols_ + nx);
                    for (std::uint32_t j = start_[n]; j < start_[n + 1]; ++j) test(it, sorted_[i], sorted_[j], out);
                }
            }
        }
    }
private:
    std::uint32_t cell(const Circle& c) const noexcept {      // out-of-bounds and NaN clamp to edge cells
        const float fx = (c.x - min_x_) * inv_cell_, fy = (c.y - min_y_) * inv_cell_;
        const auto ix = static_cast<std::uint32_t>(fx >= 0.0f ? std::fmin(fx, static_cast<float>(cols_ - 1)) : 0.0f);
        const auto iy = static_cast<std::uint32_t>(fy >= 0.0f ? std::fmin(fy, static_cast<float>(rows_ - 1)) : 0.0f);
        return iy * cols_ + ix;
    }
    static void test(std::span<const Circle> it, std::uint32_t a, std::uint32_t b, std::vector<Pair>& out) {
        const float dx = it[a].x - it[b].x, dy = it[a].y - it[b].y, rr = it[a].r + it[b].r;
        if (dx * dx + dy * dy <= rr * rr) out.push_back(a < b ? Pair{a, b} : Pair{b, a});
    }
    float min_x_, min_y_, inv_cell_;  std::uint32_t cols_, rows_;
    std::vector<std::uint32_t> start_, cell_of_, sorted_, cursor_;
};
} // namespace engine::physics
```

## 4. Physics SDK seam (`IPhysicsWorld`) on the job system

```cpp
// engine/physics/include/engine/physics/physics_world.h
#pragma once
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include "engine/core/handle.h"
#include "engine/core/result.h"
namespace engine::physics {
struct BodyTag;  using BodyHandle = Handle<BodyTag>;
struct Vec3f { float x, y, z; };
enum class Motion : std::uint8_t { Static, Kinematic, Dynamic };
enum class Quality : std::uint8_t { Discrete, Continuous };  enum class ShapeKind : std::uint8_t { Sphere, Box, Capsule, Circle2D, Rect2D };
struct ShapeDesc { ShapeKind kind; float a, b, c; };                 // radius | half-extents | radius + half-height
struct BodyDesc { Motion motion; Quality quality; ShapeDesc shape; Vec3f position; float rotation[4];
                  float mass, friction, restitution; std::uint16_t layer; };  // 2D: z = 0, rotation about +Z
struct RayHit { BodyHandle body; float fraction; Vec3f normal; };  struct BodyPose { BodyHandle body; Vec3f position; float rotation[4]; Vec3f linear_velocity; };
class IPhysicsWorld {
public:
    virtual ~IPhysicsWorld() = default;
    virtual Result<BodyHandle> create_body(const BodyDesc& desc) = 0;   // NaN/<=0 sizes/<=0 dynamic mass -> Error
    virtual void destroy_body(BodyHandle body) = 0;
    virtual void step(float dt) = 0;                                    // exactly one fixed tick
    [[nodiscard]] virtual std::optional<RayHit> raycast(Vec3f origin, Vec3f dir, float max_dist, std::uint32_t layer_mask) const = 0;
    virtual std::size_t overlap_sphere(Vec3f centre, float radius, std::uint32_t layer_mask, std::span<BodyHandle> out) const = 0;
    virtual std::size_t read_poses(std::span<BodyPose> out) const = 0;  // sorted by BodyHandle
    virtual std::size_t save_state(std::span<std::byte> out) const = 0; // bytes required; 0 = mid-step
    virtual bool restore_state(std::span<const std::byte> image) = 0;   // false -> world unchanged
    [[nodiscard]] virtual std::uint64_t state_hash() const = 0;
};
} // namespace engine::physics
```

- **Jolt 5.x backend:** `PhysicsSystem::Init(maxBodies, numBodyMutexes, maxBodyPairs, maxContactConstraints, bpLayers,
  objVsBpFilter, objLayerPairFilter)`; `step` = `Update(dt, 1, tempAllocator, jobSystem)`. tier1: `JPH::JobSystemThreadPool`;
  tier2+: subclass `JPH::JobSystemWithBarrier` over engine jobs (`GetMaxConcurrency/CreateJob/QueueJob/QueueJobs/FreeJob`,
  plus `CreateJobs` if the pinned header declares it). `Update` blocks in `WaitForJobs`: sim worker only, never the render
  thread. `TempAllocatorImpl` sized from the Physics tag budget. `save/restore_state` = `SaveState(StateRecorderImpl&,
  EStateRecorderState::All, filter)`/`RestoreState`; a `StateRecorderFilter` skipping static/inactive bodies shrinks snapshots.
- **Jolt determinism rules (docs):** identical order of every body/constraint add/remove/modify; same binary (same
  platform) or identical source + defines everywhere (cross-platform; never mix `JPH_DOUBLE_PRECISION`). Broadphase
  queries are NOT deterministic (re-test hits against `Body::GetWorldSpaceBounds`, then sort); listener callbacks and
  `GetActiveBodies` are unordered (buffer, sort by `BodyID`). No `std::sort`/`push_heap`/`pop_heap`/`std::hash` in sim
  (implementation-defined): stable id-keyed engine sorts or `JPH::QuickSort`/`BinaryHeapPush`/`Hash`.
- **Box2D v3.2 backend:** `b2WorldDef.workerCount/enqueueTask/finishTask/userTaskContext` → engine jobs; `step` =
  `b2World_Step(worldId, dt, 4)`; `state_hash` may forward `b2World_GetStateHash`; `b2World_GetSnapshot`/`b2World_RestoreFromSnapshot`
  are **experimental** in v3.2 (format changes; user data nulled): pin the version, probe at build time, keep an ECS fallback.
- **tier3-only unless a slice needs it:** cloth XPBD (α = 1/k, α̃ = α/Δt²; 10–20 iterations shirts, 40+ capes), SPH < 50k
  particles / PIC-FLIP water, Voronoi pre-fracture, shape matching / FEM (500–5 000 tets). Presentation-only: never hashed.

## 5. Fixed timestep, interpolation, late input, state hashing, PRNG

The M0 `engine::sim::FixedTimestep` is the contract; extend it, never replace it. It already has `create()`
validation returning `Result`, an integer-nanosecond accumulator, the `max_frame_dt` clamp (0.25 s), the
`max_steps_per_frame` cap (8) with `dropped_ns()`/`clamped_dt_count()` (no spiral of death) and a double `alpha()`.
The sim loop runs `for (auto n = ts.advance(frame_dt); n > 0; --n) step(tick++, dt)` with `dt` a `float` computed
once from `step_ns()` (same bits every tick); `tick` is a `uint64_t` owned by the sim, hashed with the state.

- **Interpolation + late input:** `extract()` copies prev+curr tick state; render `lerp(prev, curr, alpha())` (quats: nlerp),
  never extrapolate. Build each tick's `InputSnapshot` just before the tick from timestamped events ≤ tick time; camera
  and XR head pose are late-latched at render time and never written back into sim state.
- **State hash:** M0 `StateHasher` gets an xxhash3 backend (`XXH3_64bits_update` over contiguous component arrays in
  entity-id order; vcpkg port `xxhash`). Floats canonicalised first: `-0.0 → +0.0`, every NaN → `0x7FC00000`; integers
  little-endian (`std::byteswap` on big-endian). NaN is never stored (DEV_ASSERT on write). Hash every tick for
  rollback, every 60 ticks for replay traces; mismatch = determinism bug.
- **PRNG:** PCG32 (M0) or xoshiro256**; one stream per system, seeded from the session seed. Never `std::*_distribution`
  in sim (mapping is implementation-defined); own the distributions:

```cpp
// engine/math/include/engine/math/det_random.h
#pragma once
#include <concepts>
#include <cstdint>
namespace engine::math {
template <class R> concept Rng32 = requires(R& r) { { r.next_u32() } -> std::same_as<std::uint32_t>; };
template <Rng32 R> constexpr std::uint32_t uniform_below(R& rng, std::uint32_t n) noexcept {  // Lemire, unbiased
    if (n == 0) return 0;
    std::uint64_t m = std::uint64_t{rng.next_u32()} * n;
    if (static_cast<std::uint32_t>(m) < n) {
        const std::uint32_t threshold = (0u - n) % n;
        while (static_cast<std::uint32_t>(m) < threshold) m = std::uint64_t{rng.next_u32()} * n;
    }
    return static_cast<std::uint32_t>(m >> 32);
}
template <Rng32 R> constexpr float uniform01(R& rng) noexcept { return static_cast<float>(rng.next_u32() >> 8) * 0x1p-24f; }
} // namespace engine::math
```

- **Curves:** cubic Bézier by De Casteljau (3+2+1 = 6 lerps; tangent 3·(q₁ − q₀) from level 2, free); Catmull-Rom
  interpolates points (`m_i = 0.5·(p_{i+1} − p_{i−1})`; centripetal knots α = 0.5 for camera rails); uniform cubic B-spline
  is C², non-interpolating, no overshoot. SH L2 = 9 coeffs/channel (27 floats RGB). Perlin/Simplex (> 3D)/Worley noise.
- **Dual quaternions:** `q_d = 0.5 · t · q_r` (t pure quaternion), translation `t = 2 · q_d · conj(q_r)`; blend by
  weights with sign flip when `dot(q_r,i, q_r,0) < 0`, renormalise both parts by `|Σq_r|`. Removes LBS candy-wrapper
  collapse at ~1.3× cost (skinning lives in the animation blueprint). Interpolating two DQs: slerp real, lerp dual.

## 6. Cross-platform floating-point determinism

| `profile.determinism` | Required |
| --- | --- |
| `none` | fixed step still default; no flag constraints |
| `replay_same_binary` | same binary + same inputs + same seed ⇒ same hash; thread count must not change results (`--threads 1` replay) |
| `lockstep_cross_platform` | all of the below on every sim TU and every sim library (Jolt `CROSS_PLATFORM_DETERMINISTIC=ON`) |

- `-ffp-contract=off` (GCC/Clang) / `/fp:strict` (MSVC; `/fp:precise` is what Jolt documents — accept only if the replay
  gate proves it). Checked while authoring (GCC 13.3, Clang 18.1, `-std=c++23 -O2 -march=x86-64-v3`): `a*b+c` compiles
  to `vfmadd` by DEFAULT on both; `-ffp-contract=off` removes it. FMA rounds once, mul+add rounds twice.
- No FMA in sim: no `std::fma`, no FMA intrinsics, `-mno-fma` on x86 sim TUs (ARM64 always has FMA, so contraction-off
  is the real guard). No `-ffast-math`/`-Ofast`/`-funsafe-math-optimizations`/`/fp:fast`. No x87 (`-mfpmath=sse -msse2`
  on 32-bit x86), no `long double` in sim. Fixed SIMD width 4. No `rcp`/`rsqrt` estimates in sim.
- FP environment identical on every sim thread: round-to-nearest, FTZ/DAZ off (IEEE default; audio/driver code
  sometimes sets FTZ — re-assert per tick):

```cpp
// engine/platform/src/fp_env.cpp — declared in engine/platform/include/engine/platform/fp_env.h
#include "engine/platform/fp_env.h"
#if defined(__SSE2__) || defined(_M_X64)
#include <xmmintrin.h>
namespace pal {
static constexpr unsigned kMxcsrMask = 0x6000u /*RC*/ | 0x8000u /*FTZ*/ | 0x0040u /*DAZ*/;
void set_sim_fp_env() noexcept { _mm_setcsr(_mm_getcsr() & ~kMxcsrMask); }
bool sim_fp_env_ok() noexcept { return (_mm_getcsr() & kMxcsrMask) == 0u; }
}
#elif defined(__aarch64__)
#include <cstdint>
namespace pal {
static constexpr std::uint64_t kFpcrMask = (3ull << 22) /*RMode*/ | (1ull << 24) /*FZ*/;
static std::uint64_t read_fpcr() noexcept { std::uint64_t v; __asm__ volatile("mrs %0, fpcr" : "=r"(v)); return v; }
void set_sim_fp_env() noexcept { const std::uint64_t v = read_fpcr() & ~kFpcrMask; __asm__ volatile("msr fpcr, %0" : : "r"(v)); }
bool sim_fp_env_ok() noexcept { return (read_fpcr() & kFpcrMask) == 0u; }
}
#else  // MSVC ARM64, wasm: rounding via <cfenv>; FZ control (MSVC _ReadStatusReg) is probe-at-build-time
#include <cfenv>
namespace pal { void set_sim_fp_env() noexcept { std::fesetround(FE_TONEAREST); }
                bool sim_fp_env_ok() noexcept { return std::fegetround() == FE_TONEAREST; } }
#endif
```

Flags: M0 `engine_set_determinism` (`cmake/EngineWarnings.cmake`) already applies `/fp:strict` or
`-ffp-contract=off -fno-fast-math` to **every** owned target (layers, app, tests, tools). Never narrow it to sim targets:
header-inline `det::` code compiled elsewhere with contraction would emit an FMA'd COMDAT copy and the linker may keep it.
Extend it on x86 with `-msse2 -mfpmath=sse` (32-bit only). Third-party sim libraries: a vcpkg overlay triplet sets
`VCPKG_C_FLAGS`/`VCPKG_CXX_FLAGS` to the same flags; Jolt gets `CROSS_PLATFORM_DETERMINISTIC` through an overlay port
(`-DCROSS_PLATFORM_DETERMINISTIC=ON`) when `determinism = lockstep_cross_platform`; the replay gate proves it.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| `std::sin/cos/atan2/exp/pow` in sim | libm differs per platform | `det::` functions, `JPH::Sin`, `b2ComputeCosSin` |
| `-ffast-math`, `/fp:fast`, default FP contraction | reorders/fuses ⇒ cross-platform divergence | §6 flags |
| `_mm_rsqrt_ps`/`vrsqrteq_f32` in sim | vendor-specific seed bits | `sqrt` + divide |
| `std::sort`/`std::hash`/`std::*_distribution`/`unordered_map` iteration feeding sim | implementation-defined order | stable id-keyed sort, xxhash3, own distributions |
| Wall-clock, `rand()`, variable `dt` in sim | non-reproducible, unstable | `FixedTimestep` tick + seeded PCG32 + render interpolation |
| SDK types (`JPH::`, `b2`) in gameplay/ECS headers | locks the fallback ladder | `IPhysicsWorld`, `BodyHandle` |
| Hand-rolled GJK/EPA | years of degenerate-simplex bugs | SDK narrow phase |
| Physics callbacks mutating ECS directly | multi-threaded, unordered | buffer events, sort by id, apply at the ECS barrier |
| Platform `#if` in `engine/math`/`engine/physics` | layering leak | `engine/platform` (`simd4f.h`, `fp_env`) |

## Fallback ladder

| Rung | Choice | Trigger to step down (3 consecutive failures of `perf`, `replay`, `tsan` or `unit` attributable to the SDK) | Lost |
| --- | --- | --- | --- |
| 0 | Jolt / Box2D v3 | — | — |
| 1 | custom spatial-hash collision scoped to the slice (`UniformGrid2D` + analytic shapes) | SDK integration fails `replay`/`tsan`, or SDK step p99 > its share of `frame_budget_ms` | joints, stacking, general convex contacts, SDK CCD |
| 2 | kinematic-only (overlap tests, no dynamics response) | rung 1 still fails `perf`/`replay` | all dynamic response; gameplay scripts resolve overlaps |

## Milestone acceptance

Unit tests (`tests/unit/`, ctest label `unit`; degenerate cases also `degenerate`):
- `det_sincos_accuracy`: max |err| vs double `std::sin/cos`, x ∈ [−1000, 1000] step 5e-4, ≤ 4e-8 (authoring run: 3.15e-8);
  `det_atan2_accuracy` ≤ 2.4e-7 (≈ 1 float ulp at π = 2⁻²²; authoring run 1.19e-7); `det_atan2_degenerate`: (0,0) → 0, (±0,−1) → π, NaN → NaN, (1,+inf) → 0; `det_sincos_degenerate`: NaN, ±inf → NaN;
  ±1e30, ±FLT_MAX finite and in [−1, 1] under UBSAN; `grid_degenerate`: cols or rows 0 → construction rejected.
- `fixed_mul_sat_bounds` (INT32_MAX², INT32_MIN × −1 ⇒ INT32_MAX), `fixed_div_by_zero`, `fixed_negative_shift`.
- `fixed_timestep_exact` (M0 API): 600 frames of 1/60 s ⇒ 600 steps; one 5 s frame ⇒ 8 steps, `clamped_dt_count() == 1`,
  `dropped_ns() > 0`; NaN or negative dt ⇒ 0 steps, counted; `alpha()` ∈ [0,1); `create()` rejects step 0.
- `frustum_reverse_z_infinite`: planes from the infinite reverse-Z VP are finite (no NaN); a box behind the camera is out.
- `state_hash_canonical`: `-0.0`/`+0.0` and distinct NaN payloads hash equal; empty span hashes the seed state.
- `pcg32_reference_vector`: seed 42, seq 54 ⇒ `0xa15c02b7 0x7b47f409 0xba1d3330 0x83d2f293 0xbfa4784b 0xcbed606e`;
  `uniform_below` with n = 0, 1, UINT32_MAX.
- `simd_minmax_semantics` (NaN, ±0 lanes == scalar `a<b?a:b`); `grid_pairs_equal_bruteforce` (3 000 random circles +
  1 NaN + 1 out-of-bounds ⇒ same pairs as O(n²); empty ⇒ 0).
- `physics_create_body_rejects` (NaN position, radius ≤ 0, dynamic mass ≤ 0 ⇒ `Error`; zero-direction `raycast` ⇒ `nullopt`;
  empty `out` span returns the count; garbage `restore_state` ⇒ `false`, hash unchanged); `physics_save_restore_resim`
  (step 120 ticks saving at 60; restore, re-step 60 ⇒ identical `state_hash`).

Gates (`python3 scripts/verify.py --milestone <ID>`): `configure, build, unit, sanitizers, tsan` (physics on jobs);
`replay` (600 frames twice + `--threads 1` ⇒ equal hashes; for `lockstep_cross_platform` CI replays on every compiler ×
arch against the blessed `tests/replays/smoke.hash`, `--bless replay` only after review); `perf`: p99 frame ≤
`frame_budget_ms` (= 1000 / `target_fps`) at the slice's body count, physics step p99 ≤ 0.25 × `frame_budget_ms` unless
the milestone ADR sets another share (legacy 2.5 ms / 2 000 active bodies on Zen2 is a comparison target, not a threshold).

## Host cooperation

- `role_bindings["math-physics-and-determinism"]` names the host role (physics/simulation domain); the builder delegates
  implementation to it as a subagent with this blueprint as the brief and keeps all gates itself.
- Load host path rules matching `engine/math/**`, `engine/physics/**`, `engine/platform/**` (`simd4f.h`, `fp_env`) before
  writing; stricter wins. Review: bound `performance` and `architecture` roles. No content capability roles requested.

## Sources (verified 2026-12)

- Jolt determinism + rollback (SaveState/RestoreState, CROSS_PLATFORM_DETERMINISTIC ~8%, FP rules): https://raw.githubusercontent.com/jrouwe/JoltPhysics/master/Docs/Architecture.md
- Jolt build options (`CROSS_PLATFORM_DETERMINISTIC` ignores `USE_FMADD`; `DOUBLE_PRECISION`): https://raw.githubusercontent.com/jrouwe/JoltPhysics/master/Build/README.md ; release notes (5.7.0: always-deterministic) https://jrouwe.github.io/JoltPhysics/md__docs_2_release_notes.html
- Box2D v3.2 API (`b2World_GetStateHash`, experimental snapshot): https://github.com/erincatto/box2d/blob/v3.2.0/include/box2d/box2d.h ; determinism post https://box2d.org/posts/2024/08/determinism/ ; docs https://box2d.org/documentation
- xxHash (XXH3 streaming API): https://github.com/Cyan4973/xxHash ; PCG: https://www.pcg-random.org/ ; Lemire bounded ints: https://arxiv.org/abs/1805.10941
- Gaffer "Fix Your Timestep!": https://gafferongames.com/post/fix_your_timestep/ ; GCC `-ffp-contract`: https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html ; MSVC `/fp`: https://learn.microsoft.com/cpp/build/reference/fp-specify-floating-point-behavior
- SAH binning (Wald 2007), XPBD (Macklin, Müller, Chentanez 2016); PhysX 5 GPU/licensing per SDK: probe at build time.
