# Frame Graph and GPU-Driven Rendering — Blueprint

> **Load when:** the milestone replacing the HAL test renderer with a pass graph; any milestone adding a pass, async
> compute, GPU/occlusion culling or Work Graphs; any whose `gpu_validation` (`SYNC-HAZARD`), `visual` or `perf` gate fails 3×
> on scheduling evidence · **Module paths:** `engine/renderer/` · **Tiers:** `tier1_indie` (ordering + pass culling),
> `tier2_aa` (full graph on the own HAL), `tier3_aaa` (+ async compute, two-phase HZB, optional Work Graphs) ·
> **Prerequisite blueprints:** `hal-rhi-and-shaders` (barriers, timelines), `core-memory-and-cpp23` (Frame arena), `jobs-and-threading`.

This layer owns *where and when* the GPU works; `rendering-2d-and-3d` owns *what* each pass computes (BRDF math: the
`pbr_math` role). A frame graph is a per-frame DAG of passes and their uses; if barriers are not derived from it, it is not one.

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| Graph scope | ordering + dead-pass culling (SDL_GPU tracks barriers, owns memory) | full graph on own HAL; else as tier1 | full: aliasing, per-subresource barriers, async queues | transient aliasing when Σ transient bytes > `0.10 × vram_budget_bytes` | graph without async queues |
| Culling | CPU frustum + instanced draws | GPU culling + indirect draws | GPU culling + two-phase HZB (cluster level by ADR) | GPU culling when instances ≥ 10,000 or CPU cull+submit p99 > `0.25 × frame_budget_ms` (targets) | GPU culling, frustum only |
| Occlusion | none (2D: never) | two-phase HZB when ≥ 30 % of frustum-visible instances are occluded in captures | two-phase HZB | — | frustum only |
| Async compute | no | only if the measured GPU frame drops ≥ 5 % | yes, per pass flag | keep a pass async only while the overlap is measured | graphics queue only |
| Work Graphs | no | no | optional when `caps.work_graphs` (D3D12, SM 6.8); never the only path | — | indirect draws |
| `FRAMES_IN_FLIGHT` | 2 | 2 | 2 (3 only for throughput-bound, non-competitive titles) | competitive/VR: 2 + just-in-time sim start | 2 |

2D titles still use the graph: unused 3D passes are culled, so a 2D game pays nothing for them. Rung 0 of the ladder
(Work Graphs) applies only to tier3 with `caps.work_graphs`; other milestones start at rung 1 or 2, recorded in the ADR.

## 1. Setup → Compile → Execute

Three strict phases per frame; no GPU work before Execute. **Setup** declares passes and uses (no GPU memory, no GPU calls);
callbacks capture resource indices/handles by value (they run later, maybe on a worker). **Compile** culls dead passes,
computes lifetimes, aliases memory, derives per-subresource barriers, places cross-queue waits/signals. **Execute** walks
passes in scheduled order. Graph storage lives in the Frame arena (`std::pmr` over M0 `LinearAllocator`): zero churn.

```cpp
// engine/renderer/include/engine/renderer/frame_graph.h — rebuilt every frame; all storage in the Frame arena
#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <memory_resource>
#include <span>
#include <utility>
#include <vector>
#include <engine/rhi/rhi.h>
namespace engine::fg {
inline constexpr std::uint32_t kNone = 0xFFFF'FFFFu;
inline constexpr std::size_t kQueues = static_cast<std::size_t>(rhi::QueueKind::Count);  static_assert(kQueues == 3);
inline constexpr std::uint32_t kWriteMask = rhi::kAccessShaderWrite | rhi::kAccessColorWrite | rhi::kAccessDepthWrite | rhi::kAccessCopyDst;
using ExecuteFn = void (*)(const void* data, rhi::ICommandList& cmd);
struct ResourceDesc {   // size/alignment from the backend's allocation-info query; heap_kind = D3D12 heap category / VK memory type
  std::uint16_t mips = 1, layers = 1; std::uint64_t size_bytes = 0, alignment = 1; std::uint32_t heap_kind = 0;
  bool imported = false;   // swapchain, TAA history, HZB: never aliased, state persists across frames
  rhi::Layout initial_layout = rhi::Layout::Undefined; std::uint32_t initial_access = rhi::kAccessNone; };
struct Use { std::uint32_t resource = kNone; std::uint16_t first_mip = 0, mip_count = 1, first_layer = 0, layer_count = 1;
             std::uint32_t access = rhi::kAccessNone, sync = rhi::kSyncNone; rhi::Layout layout = rhi::Layout::Undefined; };
struct Pass {   // side_effect: present, readback, writes to imported resources; data: Frame-arena payload of handles
  const char* name = ""; rhi::QueueKind queue = rhi::QueueKind::Graphics; bool side_effect = false;
  std::uint32_t first_use = 0, use_count = 0; ExecuteFn execute = nullptr; const void* data = nullptr;
  bool culled = true; std::array<std::uint64_t, kQueues> wait{}; std::uint64_t signal = 0; };   // Compile outputs (0 = none)
struct CompiledBarrier { std::uint32_t pass, resource, alias_prev, begin_after_pass; bool cross_queue; rhi::Barrier desc; };

class FrameGraph {
 public:
  explicit FrameGraph(std::pmr::memory_resource* arena)
      : arena_(arena), res_(arena), passes_(arena), uses_(arena), states_(arena), buckets_(arena), barriers_(arena), edges_(arena) {}
  // ---- Setup: declarations only. No GPU memory, no GPU calls.
  [[nodiscard]] std::uint32_t create(const ResourceDesc& d) { res_.push_back({.d = d}); return std::uint32_t(res_.size() - 1); }
  std::uint32_t add_pass(const char* name, rhi::QueueKind q, bool side_effect, std::span<const Use> uses, ExecuteFn fn, const void* data) {
    passes_.push_back(Pass{.name = name, .queue = q, .side_effect = side_effect, .first_use = static_cast<std::uint32_t>(uses_.size()),
                           .use_count = static_cast<std::uint32_t>(uses.size()), .execute = fn, .data = data});
    uses_.insert(uses_.end(), uses.begin(), uses.end());
    return static_cast<std::uint32_t>(passes_.size() - 1);
  }
  // ---- Compile. next_signal = the device's per-queue timeline counters: persistent, monotonic, never reset.
  [[nodiscard]] core::Result<void> compile(std::array<std::uint64_t, kQueues>& next_signal) {
    for (const Use& u : uses_)
      if (u.resource >= res_.size() || u.mip_count == 0 || u.layer_count == 0 ||
          u.first_mip + u.mip_count > res_[u.resource].d.mips || u.first_layer + u.layer_count > res_[u.resource].d.layers)
        return core::make_error(core::ErrorCode::InvalidArgument, "frame graph: use outside resource");
    cull(); lifetimes_and_aliasing();
    if (auto r = barriers_and_edges(); !r) return r;
    assign_timeline(next_signal);   // Execute: see below
    return {};
  }
  [[nodiscard]] std::span<const Pass> passes() const noexcept { return passes_; }
  [[nodiscard]] std::span<const CompiledBarrier> barriers() const noexcept { return barriers_; }   // sorted by pass
  [[nodiscard]] std::uint32_t bucket_of(std::uint32_t r) const noexcept { return res_[r].bucket; }
  [[nodiscard]] std::uint32_t queue_mask(std::uint32_t r) const noexcept { return res_[r].queue_mask; }  // >1 bit: concurrent
 private:
  struct Res { ResourceDesc d{}; std::uint32_t first = kNone, last = 0, bucket = kNone, alias_prev = kNone, state_offset = 0,
               queue_mask = 0, alias_sync = 0, alias_access = 0; bool activated = false; };   // alias_*: old tenant's final
  struct State {   // per subresource (mip x layer), never per whole resource; reader = latest reader per queue since last write
    std::uint32_t access = rhi::kAccessNone, sync = rhi::kSyncNone; rhi::Layout layout = rhi::Layout::Undefined;
    std::uint32_t last_pass = kNone, writer = kNone; bool last_was_write = false;
    std::array<std::uint32_t, kQueues> reader{kNone, kNone, kNone}; };
  struct Bucket { std::uint32_t heap_kind, queue_mask; std::uint64_t size, alignment; std::uint32_t free_after, last_resource; };
  struct Edge { std::uint32_t producer, consumer; };
  [[nodiscard]] std::span<const Use> uses_of(const Pass& p) const noexcept { return {uses_.data() + p.first_use, p.use_count}; }

  void cull() {   // reverse walk: live = side effect, or writes something a live pass reads (or an imported resource)
    std::pmr::vector<bool> needed(res_.size(), false, arena_);
    for (std::size_t i = passes_.size(); i-- > 0;) {
      Pass& p = passes_[i];  bool live = p.side_effect;
      for (const Use& u : uses_of(p)) live = live || ((u.access & kWriteMask) && (needed[u.resource] || res_[u.resource].d.imported));
      p.culled = !live;
      for (const Use& u : uses_of(p)) if (live && (u.access & ~kWriteMask)) needed[u.resource] = true;   // reads, RW too
    }
  }
  void lifetimes_and_aliasing() {
    std::uint32_t offset = 0;
    for (Res& r : res_) { r.state_offset = offset; offset += std::uint32_t{r.d.mips} * r.d.layers; }
    states_.assign(offset, State{});
    for (const Res& r : res_)   // imported resources start in their carried-over state; transients in Undefined
      std::fill_n(states_.begin() + r.state_offset, std::uint32_t{r.d.mips} * r.d.layers,
                  State{.access = r.d.initial_access, .layout = r.d.initial_layout});
    for (std::uint32_t i = 0; i < passes_.size(); ++i)
      for (const Use& u : uses_of(passes_[i])) {
        if (passes_[i].culled) break;
        Res& r = res_[u.resource];
        r.first = std::min(r.first, i); r.last = std::max(r.last, i);
        r.queue_mask |= 1u << static_cast<unsigned>(passes_[i].queue);
      }
    std::pmr::vector<std::uint32_t> order(arena_);
    for (std::uint32_t i = 0; i < res_.size(); ++i)
      if (!res_[i].d.imported && res_[i].first != kNone) order.push_back(i);
    std::ranges::sort(order, {}, [&](std::uint32_t i) { return std::pair{res_[i].first, i}; });   // deterministic
    for (const std::uint32_t i : order) {   // greedy intervals: disjoint lifetimes, same heap kind, same single queue
      Res& r = res_[i];
      std::uint32_t best = kNone;
      for (std::uint32_t k = 0; std::has_single_bit(r.queue_mask) && k < buckets_.size(); ++k) {
        const Bucket& b = buckets_[k];
        if (b.heap_kind != r.d.heap_kind || b.queue_mask != r.queue_mask || b.free_after >= r.first) continue;
        if (best == kNone) { best = k; continue; }
        const bool grows = b.size < r.d.size_bytes, best_grows = buckets_[best].size < r.d.size_bytes;
        if (grows != best_grows ? !grows : (grows ? b.size > buckets_[best].size : b.size < buckets_[best].size))
          best = k;   // prefer no growth, then the tightest fit (or the least growth)
      }
      if (best == kNone) {   // multi-queue resources always land here and never share (their mask never matches)
        buckets_.push_back(Bucket{r.d.heap_kind, r.queue_mask, 0, 1, 0, kNone});  best = static_cast<std::uint32_t>(buckets_.size() - 1);
      }
      Bucket& b = buckets_[best];
      r.bucket = best; r.alias_prev = b.last_resource;
      b.size = std::max(b.size, r.d.size_bytes); b.alignment = std::max(b.alignment, r.d.alignment);
      b.free_after = r.last; b.last_resource = i;
    }
  }
  [[nodiscard]] core::Result<void> barriers_and_edges() {
    for (std::uint32_t i = 0; i < passes_.size(); ++i) {
      const Pass& p = passes_[i];  const auto q = static_cast<std::size_t>(p.queue);
      for (const Use& u : uses_of(p)) {
        if (p.culled) break;
        Res& r = res_[u.resource];  const bool write = (u.access & kWriteMask) != 0;
        if (!r.activated && r.alias_prev != kNone)   // the old tenant ended earlier: union of its final stages/accesses
          for (std::uint32_t k = 0; k < std::uint32_t{res_[r.alias_prev].d.mips} * res_[r.alias_prev].d.layers; ++k) {
            const State& o = states_[res_[r.alias_prev].state_offset + k]; r.alias_sync |= o.sync; r.alias_access |= o.access; }
        r.activated = true;
        for (std::uint32_t layer = u.first_layer; layer < u.first_layer + u.layer_count; ++layer)
          for (std::uint32_t mip = u.first_mip; mip < u.first_mip + u.mip_count; ++mip) {
            State& s = states_[r.state_offset + layer * r.d.mips + mip];
            if (!write && s.last_pass == kNone && !r.d.imported)
              return core::make_error(core::ErrorCode::InvalidState, "frame graph: transient read before first write");
            if (s.writer != kNone && passes_[s.writer].queue != p.queue) edges_.push_back({s.writer, i});   // RAW, WAW
            for (std::size_t k = 0; write && k < kQueues; ++k)
              if (k != q && s.reader[k] != kNone) edges_.push_back({s.reader[k], i});                     // WAR
            const bool cross = s.last_pass != kNone && passes_[s.last_pass].queue != p.queue;
            const bool alias = s.last_pass == kNone && r.alias_prev != kNone;   // first touch of an aliased tenant
            if (alias) { s.sync = r.alias_sync; s.access = r.alias_access; s.layout = rhi::Layout::Undefined; }
            if (!write && !s.last_was_write && s.last_pass != kNone && !cross && s.layout == u.layout) {
              s.access |= u.access; s.sync |= u.sync;   // compatible read-combine: no barrier, retain ALL reader stages
            } else {
              const bool changed = alias || cross || s.access != u.access || s.layout != u.layout;
              if (changed || s.last_was_write)   // same-state write->write (RT, depth, UAV, copy) still needs a memory barrier
                barriers_.push_back({i, u.resource, alias ? r.alias_prev : kNone, alias ? res_[r.alias_prev].last : s.last_pass, cross,
                    rhi::Barrier{.kind = alias ? rhi::BarrierKind::Aliasing : changed || !(u.access & rhi::kAccessShaderWrite)
                                     ? rhi::BarrierKind::Transition : rhi::BarrierKind::Uav,
                                 .range = {static_cast<std::uint16_t>(mip), 1, static_cast<std::uint16_t>(layer), 1},
                                 .sync_before = s.sync, .sync_after = u.sync, .access_before = s.access,
                                 .access_after = u.access, .layout_before = s.layout, .layout_after = u.layout}});
              s.access = u.access; s.sync = u.sync; s.layout = u.layout;
            }
            if (write) { s.writer = i; s.reader.fill(kNone); } else { s.reader[q] = i; }
            s.last_pass = i; s.last_was_write = write;
          }
      }
    }
    return {};
  }
  void assign_timeline(std::array<std::uint64_t, kQueues>& next_signal) {
    std::pmr::vector<bool> sig(passes_.size(), false, arena_);
    std::pmr::vector<std::uint32_t> prev_on_queue(passes_.size(), kNone, arena_);
    std::array<std::uint32_t, kQueues> last{kNone, kNone, kNone};
    for (std::uint32_t i = 0; i < passes_.size(); ++i)
      if (!passes_[i].culled) prev_on_queue[i] = std::exchange(last[static_cast<std::size_t>(passes_[i].queue)], i);
    for (const std::uint32_t l : last) if (l != kNone) sig[l] = true;   // frame completion on every used queue
    for (const Edge& e : edges_) {
      sig[e.producer] = true;                                           // signal only at real hazard edges
      if (prev_on_queue[e.consumer] != kNone) sig[prev_on_queue[e.consumer]] = true;   // a waiting pass opens a submission
    }
    for (std::uint32_t i = 0; i < passes_.size(); ++i)
      if (sig[i]) passes_[i].signal = ++next_signal[static_cast<std::size_t>(passes_[i].queue)];
    for (const Edge& e : edges_) {
      std::uint64_t& w = passes_[e.consumer].wait[static_cast<std::size_t>(passes_[e.producer].queue)];
      w = std::max(w, passes_[e.producer].signal);
    }
  }
  std::pmr::memory_resource* arena_;
  std::pmr::vector<Res> res_; std::pmr::vector<Pass> passes_; std::pmr::vector<Use> uses_; std::pmr::vector<State> states_;
  std::pmr::vector<Bucket> buckets_; std::pmr::vector<CompiledBarrier> barriers_; std::pmr::vector<Edge> edges_;
};
}  // namespace engine::fg
```

Execute (`engine/renderer/src/frame_graph_execute.cpp`): per live pass, open/continue its queue's list, merge `p.wait` into the
batch's waits, lower its `CompiledBarrier`s (index → handle; merge adjacent subresources with identical before/after states), wrap `execute` in markers; if `p.signal
!= 0`, `IDevice::submit` and assert the returned value == `p.signal`. Passes may record in parallel; submit order stays scheduled.

## 2. Lifetimes and transient aliasing

Each transient has a lifetime `[first, last]` in scheduled pass order. Two transients may share memory iff lifetimes are
disjoint **and** heap kind, size and alignment are compatible **and** both are used on the same single queue (cross-queue
aliasing needs a fence proof: tier3 only, by ADR). Greedy interval bucketing, deterministic by `(first, index)`:

```
Pass:     0    1    2    3    4    5    6
A (HDR)   [=========]                        <- free after pass 2
B (bloom)           [=========]              <- overlaps A at 2: own bucket
C (SSAO)                      [====]         <- disjoint from A: aliases A's bucket, aliasing barrier at pass 4
```

An aliased resource is **uninitialized**; its first use must be a write. Each subresource's first touch is ONE `Aliasing`
barrier on the new tenant: `sync_before`/`access_before` = the old tenant's final stages/accesses, `Undefined → first
layout`; never a deactivate barrier plus a `kSyncNone` transition (D3D12 orders no barriers across resources, Vulkan does
not chain stage NONE: the discard races the old tenant). Lowering: enhanced D3D12 = one barrier, `SyncBefore` = those
stages, `AccessBefore = NO_ACCESS`, `LayoutBefore = UNDEFINED` + `DISCARD`; legacy = `ALIASING` + transition in one call;
Vulkan = the old tenant's src stage/access, `oldLayout = UNDEFINED`. Imported resources (swapchain, TAA, HZB) never alias.

## 3. Automatic barriers and state tracking

`barriers_and_edges()` is the contract: state per **subresource** (mip × layer; HZB build reads mip n, writes n+1);
same-layout reads read-combine (all reader stages feed the next writer's `sync_before`); a write after a write in one state
still gets a barrier: `Uav` for shader writes, else a same-layout memory barrier (depth prepass → opaque, RT → RT: Vulkan
orders nothing between render-pass instances); queue crossings get a consumer-side transition after the wait. Buffers declare
`Layout::Undefined`; an RW use is a read for culling. Split barriers come after `gpu_validation` is green.

## 4. Async compute and cross-queue timeline sync

Overlap passes stressing **different** units (shadow raster ‖ GTAO, light culling, particles); two ALU-bound passes only
contend. Each queue has one **monotonic** timeline, never reset. Track **both writers and readers** per subresource:

| Earlier access (other queue) | New access | Hazard | Consumer waits on |
| --- | --- | --- | --- |
| write | read | RAW | last writer's signal |
| write | write | WAW | last writer's signal |
| read(s) | write | WAR | every outstanding reader since the last write (max value per queue) |
| read | read | none | nothing |

Writer-only tracking misses cross-queue WAR. Signals sit only at hazard edges plus each queue's last pass; a waiting pass
opens a submission. Fences order execution, barriers make memory visible: cross-queue needs both. Multi-queue resources (> 1
bit in `queue_mask`) use `VK_SHARING_MODE_CONCURRENT`/queue-compatible D3D12 layouts (ownership transfer: tier3 ADR);
verify overlap in PIX/Nsight/RGP queue timelines (no overlap = silent regression).

## 5. Frames in flight and pacing

```cpp
// engine/renderer/include/engine/renderer/frame_ring.h — per slot: Frame arena, upload ring, descriptor range, transient heaps
#pragma once
#include <cstddef>
#include <type_traits>
#include <engine/renderer/frame_graph.h>
namespace engine::fg {
template <std::uint32_t FRAMES_IN_FLIGHT>
class FrameRing {
  static_assert(FRAMES_IN_FLIGHT >= 1 && FRAMES_IN_FLIGHT <= 3, "1 = no CPU/GPU overlap; 3 = the latency ceiling");
 public:
  // Reuse a slot only after EVERY queue it used reached its final value (graphics alone is unsafe); then reset its arena.
  [[nodiscard]] core::Result<std::uint32_t> begin_frame(rhi::IDevice& dev) noexcept {
    const auto slot = static_cast<std::uint32_t>(frame_ % FRAMES_IN_FLIGHT);
    for (std::size_t q = 0; q < kQueues; ++q)
      if (const rhi::TimelinePoint p{static_cast<rhi::QueueKind>(q), final_[slot][q]}; p.value != 0 && dev.completed_value(p.queue) < p.value)
        if (auto r = dev.wait_cpu(p); !r) return engine::unexpected(r.error());
    return slot;
  }
  void end_frame(std::uint32_t slot, std::span<const Pass> passes) noexcept {   // last signal per queue = frame completion
    final_[slot] = {};
    for (const Pass& p : passes) if (!p.culled && p.signal != 0) final_[slot][static_cast<std::size_t>(p.queue)] = p.signal;
    ++frame_;
  }
 private:
  std::array<std::array<std::uint64_t, kQueues>, FRAMES_IN_FLIGHT> final_{};
  std::uint64_t frame_ = 0;
};
struct IndirectDraw {   // stride 24; this milestone adds SI_VERTEX(IndirectDraw) to shader_interop.h; draw_id: §6 table
  std::uint32_t draw_id, index_count, instance_count, first_index;   // the next 20 bytes == D3D12_DRAW_INDEXED_ARGUMENTS
  std::int32_t vertex_offset;                                         // == VkDrawIndexedIndirectCommand
  std::uint32_t first_instance;                                       // == MTLDrawIndexedPrimitivesIndirectArguments
};
static_assert(sizeof(IndirectDraw) == 24 && alignof(IndirectDraw) == 4 && offsetof(IndirectDraw, index_count) == 4 &&
              offsetof(IndirectDraw, vertex_offset) == 16 && std::is_trivially_copyable_v<IndirectDraw>);
}  // namespace engine::fg
```

The CPU leads the GPU by ≤ `FRAMES_IN_FLIGHT − 1` frames (each adds up to one `frame_budget_ms` of latency).
Competitive/VR: 2 + just-in-time sim start; present pacing is display/VRR-driven.

## 6. GPU-driven submission

Flow: persistent instance buffer (delta-updated, camera-relative bounds) → cull compute (frustum + HZB) writes visibility
bits and a compacted `IndirectDraw` list + count (`InterlockedAdd`) → indirect draw reads the count on the GPU.

| Backend | Call (stride 24, max = instance capacity) | Draw id |
| --- | --- | --- |
| D3D12 | `ExecuteIndirect(sig{CONSTANT, DRAW_INDEXED}, max, args, 0, count, 0)` | root constant from `draw_id` |
| Vulkan | `vkCmdDrawIndexedIndirectCount(cmd, args, 4, count, 0, max, 24)` | `args[DrawIndex].DrawId`: `[[vk::builtin("DrawIndex")]]` is the compacted slot (`shaderDrawParameters`), so the VS reads the id through a bindless SRV of `args` |
| Metal | compute-encoded indirect command buffer, `executeCommandsInBuffer:indirectBuffer:` | per-command buffer binding |
| SDL_GPU | `SDL_DrawGPUIndexedPrimitivesIndirect(pass, args20, 0, max)`: one 20-byte slot per instance, culled ⇒ `num_instances = 0` (count is CPU-side) | instance-rate attribute via `first_instance` |

Bindless is mandatory; batch by pipeline state, fetch instance data by `draw_id` (= instance index on every backend; Vulkan's
args use is `kAccessIndirect | kAccessShaderRead`). `InterlockedAdd` order is not deterministic: coplanar content or a GPU
`visual` golden needs the prefix-sum compaction variant (wave prefix + group offsets).

## 7. Two-phase occlusion culling with a Reverse-Z HZB

Reverse-Z (near = 1.0, far = 0.0, `D32_FLOAT`, clear 0.0, `GREATER_EQUAL`): closest = **largest** depth, so a conservative
texel (the farthest occluder) is **min-reduced** (near = 0 HZBs use `max`). Occluded iff the object's nearest depth (max over
its bounds) `< occ`; clear pixels (0.0) never occlude. Mip n+1 = `max(1, dim_n >> 1)`, an odd source's last row/column folding
into the last texel; `mip = ceil(log2(max(w_px, h_px, 1)))` gives ≤ 2×2 texels. **Phase 1** draws last frame's visible set
(frustum-tested) and builds the HZB from that depth; **Phase 2** tests every instance against it, draws the newly visible and
writes next frame's visibility bits: no readback, no popping.

```hlsl
// engine/shaders/cull_instances.hlsl — per view: Phase = 1 then 2; the count buffer is cleared before each phase
#include "engine/shaders/shader_interop.h"   // SI_VERTEX(IndirectDraw), same field order as fg::IndirectDraw
struct CullInstance { float3 AabbMin; uint MeshIndex; float3 AabbMax; uint MaterialIndex; };   // camera-relative metres
struct MeshLod { uint IndexCount; uint FirstIndex; int VertexOffset; uint Pad; };
struct CullView {   // 96 B CBV, no field straddles a 16-byte row
  row_major float4x4 ViewProj; uint2 HzbSize; uint HzbMips; uint Phase; uint InstanceCount; float Near; uint2 Pad; };
struct CullPush { uint View, Instances, Meshes, Hzb, VisiblePrev, VisibleNow, Draws, DrawCount; };   // heap indices, 32 B
[[vk::push_constant]] ConstantBuffer<CullPush> g_Push : register(b0);   // the only binding: hal §4 root signature, §9 heap
bool IsOccluded(Texture2D<float> hzb, uint2 size, uint mips, float4 rect, float nearest) {   // size = HZB mip 0 = depth
  const float2 px = (rect.zw - rect.xy) * float2(size);   // rect = uv min.xy / max.zw; nearest = MAX Reverse-Z depth
  const uint mip = min((uint)ceil(log2(max(max(px.x, px.y), 1.0))), mips - 1u);
  const uint2 lim = max(size >> mip, 1u) - 1u;   // floor-halving chain: odd edges were folded into the last texel
  const uint2 lo = min(uint2(rect.xy * float2(size)) >> mip, lim), hi = min(uint2(rect.zw * float2(size)) >> mip, lim);
  const float occ = min(min(hzb.Load(int3(lo, mip)), hzb.Load(int3(hi.x, lo.y, mip))),
                        min(hzb.Load(int3(lo.x, hi.y, mip)), hzb.Load(int3(hi, mip))));   // min-reduced = farthest occluder
  return nearest < occ;                                // strictly behind everything in the footprint -> cull
}
[numthreads(64, 1, 1)] void CSCull(uint3 id : SV_DispatchThreadID) {   // draw-uniform indices: no NonUniformResourceIndex
  ConstantBuffer<CullView> v = ResourceDescriptorHeap[g_Push.View];  StructuredBuffer<uint> prev = ResourceDescriptorHeap[g_Push.VisiblePrev];
  StructuredBuffer<CullInstance> insts = ResourceDescriptorHeap[g_Push.Instances];  Texture2D<float> hzb = ResourceDescriptorHeap[g_Push.Hzb];
  StructuredBuffer<MeshLod> meshes = ResourceDescriptorHeap[g_Push.Meshes];  RWStructuredBuffer<uint> now = ResourceDescriptorHeap[g_Push.VisibleNow];
  RWStructuredBuffer<IndirectDraw> draws = ResourceDescriptorHeap[g_Push.Draws];  RWStructuredBuffer<uint> count = ResourceDescriptorHeap[g_Push.DrawCount];
  if (id.x >= v.InstanceCount) return;  const CullInstance inst = insts[id.x];
  float4 rect = float4(1.0, 1.0, 0.0, 0.0); float nearest = 0.0; bool crosses_near = false;
  [unroll] for (uint c = 0; c < 8; ++c) {
    const float4 h = mul(v.ViewProj, float4((c & 1u) ? inst.AabbMax.x : inst.AabbMin.x, (c & 2u) ? inst.AabbMax.y : inst.AabbMin.y,
                                            (c & 4u) ? inst.AabbMax.z : inst.AabbMin.z, 1.0));
    crosses_near = crosses_near || h.w <= v.Near;      // bounds cross the near plane: visible, never HZB-tested
    const float3 ndc = h.xyz / max(h.w, v.Near);  const float2 uv = ndc.xy * float2(0.5, -0.5) + 0.5;
    rect = float4(min(rect.xy, uv), max(rect.zw, uv)); nearest = max(nearest, ndc.z);   // Reverse-Z: nearest = LARGEST
  }
  const bool in_frustum = crosses_near || (rect.x <= 1.0 && rect.y <= 1.0 && rect.z >= 0.0 && rect.w >= 0.0);
  const bool was_visible = prev[id.x] != 0u;
  bool draw = in_frustum && was_visible;               // phase 1: last frame's visible set is the occluder guess
  if (v.Phase == 2u) {
    const bool visible = in_frustum && (crosses_near || !IsOccluded(hzb, v.HzbSize, v.HzbMips, saturate(rect), nearest));
    now[id.x] = visible ? 1u : 0u; draw = visible && !was_visible;   // newly disoccluded; seeds next frame
  }
  if (!draw) return;  const MeshLod m = meshes[inst.MeshIndex];  uint slot; InterlockedAdd(count[0], 1u, slot);
  IndirectDraw d; d.DrawId = id.x; d.IndexCount = m.IndexCount; d.InstanceCount = 1u; d.FirstIndex = m.FirstIndex;
  d.VertexOffset = m.VertexOffset; d.FirstInstance = 0u; draws[slot] = d;
}
```

HZB build (`assets/shaders/hzb_reduce.hlsl`): mip 0 = depth at full size (`CSCopyDepth`; MSAA resolved with `min`), then one
8×8-group `CSMain` dispatch per mip ≥ 1; texel = `min` of its 2×2 sources, 3 wide/high on an odd source's last column/row
(3×3 when both). `HzbSize` is the depth size (a half-size mip 0 makes `>> mip` read the wrong texel). Tests fail on `min`↔`max`, `<`↔`>`.

## 8. Work Graphs (optional) and the capability fallback chain

Compute Work Graphs are SM 6.8 (`OPTIONS21.WorkGraphsTier`): variable GPU workloads, explicit backing memory. Mesh nodes are
**preview only**; Vulkan has a provisional AMDX extension: probe at build time, never default. Chain from `GpuCaps`, never `#if`:
Work Graphs (+ mesh nodes, opt-in) → SM 6.5 mesh/amplification + `ExecuteIndirect` → GPU-culled indirect VS/PS → CPU culling.

## 9. Validation and debugging

`engine_app --fg-dump build/fg.json` emits passes, buckets, barriers, waits (+ GraphViz) for diffing. `--fg-serialize` runs all
passes on graphics: a persisting bug is logic, a vanishing one a missing edge. Per-pass GPU timestamps feed `perf`.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| Hand-placed barriers beside the graph | a naming convention, not a frame graph; races | declare uses; Compile derives barriers |
| Whole-resource state tracking | over-transitions mips/slices, serializes HZB builds | per-subresource `State` |
| Assuming aliased memory is cleared | garbage on first use, vendor-dependent | aliasing barrier + first use is a write |
| Writer-only cross-queue tracking | misses WAR: async write races a graphics read | readers *and* writers per subresource |
| Resetting timeline values / waiting on graphics only | stalls or reuses memory a queue still reads | monotonic per-queue values, `FrameRing` waits all queues |
| `max`-reduced HZB with Reverse-Z | culls visible geometry | min-reduced HZB, `nearest < occ` |
| CPU readback of occlusion results | stall or a frame of popping | two-phase GPU culling |
| Capability branches inside hot shaders / hardwired Work Graphs | dead paths, crashes on other GPUs | `GpuCaps`-selected chain |
| GPU heap allocation inside Execute | hitches, fragmentation | buckets sized at Compile, Frame arena |

## Fallback ladder

Work Graphs (SM 6.8) → ExecuteIndirect / multi-draw-indirect GPU culling → CPU culling + instanced draws

| Rung | Trigger (3 failed attempts on the same gate) | What is lost |
| --- | --- | --- |
| 0 → 1 | `gpu_validation` errors in work-graph dispatch, or `perf` p99 above budget with Work Graphs on | GPU-side variable-workload expansion; fixed-size indirect buffers sized for the worst case |
| 1 → 2 | `gpu_validation` (`SYNC-HAZARD`) in culling/HZB passes, `visual` SSIM below threshold from culling errors, or `perf` failing | GPU culling and occlusion: CPU frustum culling cost grows with instance count; large scenes need scope reduction by ADR; exhausted ⇒ `blocked`, `co_architect` hands to the human |

## Milestone acceptance

Unit tests (`tests/unit/renderer/`, labels `unit`, `degenerate`; CPU-only, a fake `IDevice` records calls):
- `fg_empty` / `fg_cull`: 0 passes ⇒ ok, 0 barriers, no signals; a pass with no side effect or only unread writes is culled.
- `fg_alias_diagram`: §2 ⇒ `bucket_of(C) == bucket_of(A) != bucket_of(B)`; C's only pass-4 barrier is one `Aliasing`,
  `alias_prev == A`, `sync_before` = A's last stages ≠ `kSyncNone`, `Undefined → ColorTarget`; heap-kind mismatch or
  multi-queue never share; imported get no bucket.
- `fg_barriers`: mip 0 / mip 1 uses touch only those subresources; 2 same-layout reads ⇒ 0; UAV write→write (General
  texture, `Undefined` buffer) ⇒ 1 `Uav`; DepthWrite→DepthWrite, ColorTarget→ColorTarget ⇒ 1 each; RW keeps its producer.
- `fg_degenerate`: resource `UINT32_MAX`, `mip_count 0`, `layer_count 0`, `first_mip + mip_count > mips`, `first_layer`
  `UINT16_MAX` ⇒ `InvalidArgument`; transient read before first write ⇒ `InvalidState`.
- `fg_cross_queue`: the §4 RAW/WAW/WAR rows give those waits; 3 frames ⇒ strictly increasing signals, never reset.
  `frame_ring`: 1 slot waits every frame; 2 slots wait on reuse on every queue used.
- `hzb_operator` (CPU reference): wall/quad cases, 5×3 depth keeps odd texels, `min`↔`max` caught; a 1080-row chain (pixel
  96 at mip 4 is texel 6, not 5) and a 5-wide row with one near pixel never cull a visible object. `two_phase`: a
  disoccluded object is drawn in phase 2 of the same frame; zero instances ⇒ count 0; slot k's `DrawId` = its instance.

Gates: `configure`, `build`, `unit`, `sanitizers`, `tsan` (parallel recording), `gpu_validation` (lavapipe + sync validation:
0 `SYNC-HAZARD`/`Validation Error` lines; WARP + debug layer on Windows), `visual` (SSIM ≥ `tests/golden/thresholds.json`),
`perf`: p99 frame ≤ `profile.performance.frame_budget_ms` (= `1000 / target_fps`), Setup + Compile ≤ `0.02 ×` and GPU
culling ≤ `0.05 × frame_budget_ms` (targets, in `build/perf.json`), `hot_path_violations == 0` inside `HOT_PATH_SCOPE()`.

## Host cooperation

- `role_bindings["frame-graph-and-gpu-driven"]` names the host rendering role; the builder delegates implementation to it
  as a subagent with this file as the brief and runs `scripts/verify.py` (`gpu_validation`, `visual`, `perf`) itself.
- Before writing under `engine/renderer/`, load every host path rule whose glob matches; stricter wins; host Definition of
  Done joins this acceptance; bound performance + architecture roles review. No content capability roles are requested.

## Sources (verified 2026-12)

- O'Donnell, "FrameGraph: Extensible Rendering Architecture in Frostbite", GDC 2017 — https://www.gdcvault.com/play/1024612/FrameGraph-Extensible-Rendering-Architecture-in
- D3D12 enhanced barriers — https://microsoft.github.io/DirectX-Specs/d3d/D3D12EnhancedBarriers.html ; ExecuteIndirect — https://learn.microsoft.com/windows/win32/direct3d12/indirect-drawing
- Work Graphs — https://microsoft.github.io/DirectX-Specs/d3d/WorkGraphs.html ; mesh nodes — https://devblogs.microsoft.com/directx/d3d12-mesh-nodes-in-work-graphs/ ; SM 6.9 — https://devblogs.microsoft.com/directx/shader-model-6-9-retail-and-more/
- Vulkan spec — https://registry.khronos.org/vulkan/specs/latest/html/vkspec.html ; syncval — https://sources.debian.org/src/vulkan-validationlayers/1.4.341.0-1/docs/syncval_usage.md
- SDL_gpu.h — https://github.com/libsdl-org/SDL/blob/main/include/SDL3/SDL_gpu.h ; Metal ICB — https://developer.apple.com/documentation/metal/indirect-command-encoding
- Haar & Aaltonen, "GPU-Driven Rendering Pipelines", SIGGRAPH 2015 — https://advances.realtimerendering.com/s2015/ ; Reverse-Z — https://developer.nvidia.com/content/depth-precision-visualized
