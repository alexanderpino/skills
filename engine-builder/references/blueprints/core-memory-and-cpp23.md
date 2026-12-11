# Core Memory and C++23 — Blueprint

> **Load when:** the first M1+ milestone that lists `core-memory-and-cpp23` (normally M1 "core runtime"), and any milestone whose
> `perf` or `sanitizers` gate fails on allocation, fragmentation or error-handling evidence ·
> **Module paths:** `engine/core/`, `engine/memory/` ·
> **Tiers:** `tier1_indie`, `tier2_aa`, `tier3_aaa` (tier3-only items are marked) ·
> **Prerequisite blueprints:** none (builds on the M0 skeleton: `assert.h`, `result.h`, `handle.h`, `strong_id.h`, `allocator.h`, `hot_path_guard.h`, `hash.h`, `profile.h`, `engine_pal`).

M0 names keep their M0 header, namespace and spelling (extend them; never fork them): `engine::core::{AllocTag, IAllocator,
LinearAllocator, ScopedMarker, HotPathScope, Handle<Tag>, HandlePool, StrongID<Tag>, Result<T>, Error, ErrorCode}`,
`HOT_PATH_SCOPE()`, `engine::expected`, `engine::pal::{PalError, aligned_malloc, aligned_free, kCacheLineBytes}`.
`engine/memory/` compiles into `engine_core` (rank 1). Add the folder to the rank-1 list in `tools/validators/layering_lint.py` in the same commit.

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| Persistent tier | TLSF over one VM reservation | TLSF per subsystem pool (Render, Asset, Physics) | TLSF per pool + VM reserve/commit growth, sparse residency on GPU heaps | `std::pmr` pools when ≥ 90% of persistent bytes fall in ≤ 8 size classes (tag histogram) | `std::pmr::unsynchronized_pool_resource` per tag over the VM range |
| Frame + Scratch tiers | `FrameArena` per frame in flight; M0 `LinearAllocator` per worker + `ScopedMarker` | same | same + per-queue arenas for async compute uploads | never (cheapest possible allocators) | unchanged |
| Containers | `std::` + `std::pmr` | `std::pmr` or project-owned flat containers | evidence-driven: EASTL / own / `std::pmr` per module | a second ecosystem only with a measured allocator, ABI, determinism or binary-size need (ADR) | `std::pmr` |
| Errors | `std::expected` (via `engine::expected`) | same | same | exceptions only in tools/editor binaries | `Result<T>` everywhere |
| Modules | headers | headers; `import std` probe | leaf libraries (math, containers) | every target toolchain passes the module probe in CI | headers |

## 1. DOD (hot) vs SOLID (cold): the profiler decides

- **Hot, data-heavy runtime → data-oriented; SOLID is a liability there.** Per-entity/frame/pixel code (ECS systems, culling,
  animation eval, particles, render submission): "program to an interface" becomes virtual dispatch in an inner loop;
  "single responsibility" fragments a hot transform into cache-missing object graphs; DI containers hide allocation.
- **Cold, logic-heavy, change-driven code → SOLID earns its keep.** Editor, tooling, import orchestration, cook graph,
  HAL backend selection, game-mode rules, sessions: interfaces + dependency inversion for testability.
- **The profiler draws the dividing line, not taste.** Hot path or bulk data ⇒ DOD, justify every abstraction against
  cache/bandwidth; orchestration or tooling ⇒ SOLID, justify every concretion against testability and churn. State the
  side in the system's header comment. (Data-oriented design ≠ data-driven config ≠ measurement-driven decisions.)

## 2. Three-tier allocators behind the M0 `IAllocator` seam

| Tier | Lifetime | Allocator | Reset cadence |
| --- | --- | --- | --- |
| **Persistent** | engine / level lifetime | TLSF (two-level segregated fit) behind `TlsfResource` | shutdown or level unload |
| **Frame** | one frame (until its GPU fence retires) | `FrameArena`: linear bump, atomic offset | after the fence of frame `N − frames_in_flight` |
| **Scratch** | one scope / one job | per-thread M0 `LinearAllocator` + `ScopedMarker` | end of scope (`rewind`) |

- No `new` / `malloc` in a per-frame path. Target: zero heap allocation inside `HOT_PATH_SCOPE()` (§5 measures it).
- Every allocation names an `engine::core::AllocTag` (M0: Core, Render, Physics, Audio, Asset, Sim, Editor, Debug). Each tag
  has a budget, and the engine reports current bytes, peak bytes and the per-frame delta (bytes allocated this frame) for each tag.
- Σ tag budgets ≤ `profile.performance.memory_budget_mb × 2^20`; boot returns an error otherwise.
- The seam is the M0 `engine::core::IAllocator` (`Result<void*> allocate(size, alignment, AllocTag) noexcept`,
  `deallocate(ptr, size, tag) noexcept`). Do not declare a second one. The seam is virtual (cold side): hot loops call the concrete type.
- Raw allocators in `engine/memory/` return `engine::memory::AllocError` (the enum in `assets/cpp/tlsf_allocator.h`:
  `InvalidArgument, OutOfMemory, BudgetExceeded, InvalidPointer, DoubleFree, InvalidMarker`); adapters translate it to
  `core::Error`. Engine code uses `core::AllocTag` only (the asset's `memory::AllocTag` mirror exists for standalone compiles).
- Allocators never fall back to the heap on exhaustion: `OutOfMemory`, plus tag telemetry.

```cpp
// engine/memory/include/engine/memory/tag_budgets.h
#pragma once
#include <array>
#include <atomic>
#include <cstddef>
#include <engine/core/allocator.h>      // M0: core::AllocTag, core::kAllocTagCount
#include <engine/platform/platform.h>   // engine::pal::kCacheLineBytes
namespace engine::memory {
class TagBudgets {
public:
    void set_budget(core::AllocTag t, std::size_t bytes) noexcept { budget_[idx(t)] = bytes; }
    [[nodiscard]] bool try_charge(core::AllocTag t, std::size_t bytes) noexcept {   // false ⇒ BudgetExceeded
        if (idx(t) >= core::kAllocTagCount) return false;
        Counter& c = used_[idx(t)];
        const std::size_t limit = budget_[idx(t)];
        std::size_t cur = c.used.load(std::memory_order_relaxed);
        do {
            if (cur > limit || bytes > limit - cur) return false;            // overflow-safe compare
        } while (!c.used.compare_exchange_weak(cur, cur + bytes, std::memory_order_relaxed));
        std::size_t pk = c.peak.load(std::memory_order_relaxed);
        while (cur + bytes > pk && !c.peak.compare_exchange_weak(pk, cur + bytes, std::memory_order_relaxed)) {}
        c.frame_delta.fetch_add(bytes, std::memory_order_relaxed);
        return true;
    }
    void release(core::AllocTag t, std::size_t bytes) noexcept { used_[idx(t)].used.fetch_sub(bytes, std::memory_order_relaxed); }
    [[nodiscard]] std::size_t current(core::AllocTag t) const noexcept { return used_[idx(t)].used.load(std::memory_order_relaxed); }
    [[nodiscard]] std::size_t peak(core::AllocTag t) const noexcept { return used_[idx(t)].peak.load(std::memory_order_relaxed); }
    // Frame boundary only: returns the bytes charged to `t` since the previous call.
    [[nodiscard]] std::size_t take_frame_delta(core::AllocTag t) noexcept {
        return used_[idx(t)].frame_delta.exchange(0, std::memory_order_relaxed);
    }
private:
    struct alignas(engine::pal::kCacheLineBytes) Counter {   // one line per tag: no false sharing
        std::atomic<std::size_t> used{0};
        std::atomic<std::size_t> peak{0};
        std::atomic<std::size_t> frame_delta{0};
    };
    static constexpr std::size_t idx(core::AllocTag t) noexcept { return static_cast<std::size_t>(t); }
    std::array<std::size_t, core::kAllocTagCount> budget_{};
    std::array<Counter, core::kAllocTagCount> used_{};
};
} // namespace engine::memory
```

```cpp
// engine/memory/include/engine/memory/tlsf_resource.h — Persistent tier behind the M0 seam
#pragma once
#include <engine/core/allocator.h>
#include <engine/core/assert.h>
#include <engine/memory/tag_budgets.h>
#include <engine/memory/tlsf_allocator.h>   // copied from assets/cpp: memory::TlsfAllocator, memory::AllocError
namespace engine::memory {
static_assert(kAllocTagCount == core::kAllocTagCount, "asset AllocTag mirror drifted from M0 core::AllocTag");
[[nodiscard]] constexpr core::Error to_core(AllocError e) noexcept {
    switch (e) {
        case AllocError::InvalidArgument: return {core::ErrorCode::InvalidArgument, "alloc: invalid argument"};
        case AllocError::OutOfMemory:     return {core::ErrorCode::OutOfMemory, "alloc: out of memory"};
        case AllocError::BudgetExceeded:  return {core::ErrorCode::CapacityExceeded, "alloc: tag budget exceeded"};
        case AllocError::InvalidPointer:  return {core::ErrorCode::InvalidArgument, "alloc: foreign pointer"};
        case AllocError::DoubleFree:      return {core::ErrorCode::DoubleRelease, "alloc: double free"};
        case AllocError::InvalidMarker:   return {core::ErrorCode::InvalidState, "alloc: invalid marker"};
    }
    return {core::ErrorCode::InvalidState, "alloc: unknown error"};
}
class TlsfResource final : public core::IAllocator {   // not thread-safe: one per owning thread/subsystem
public:
    TlsfResource(TlsfAllocator& tlsf, TagBudgets& budgets) noexcept : tlsf_(tlsf), budgets_(budgets) {}
    [[nodiscard]] core::Result<void*> allocate(std::size_t size, std::size_t align, core::AllocTag tag) noexcept override {
        if (static_cast<std::size_t>(tag) >= core::kAllocTagCount) return core::make_error(core::ErrorCode::InvalidArgument, "alloc: bad tag");
        if (!budgets_.try_charge(tag, size)) return engine::unexpected(to_core(AllocError::BudgetExceeded));
        auto p = tlsf_.allocate(size, align);
        if (!p) { budgets_.release(tag, size); return engine::unexpected(to_core(p.error())); }
        return *p;
    }
    void deallocate(void* ptr, std::size_t size, core::AllocTag tag) noexcept override {   // size, tag: as allocated
        if (ptr == nullptr) return;
        const auto r = tlsf_.deallocate(ptr);
        FATAL_ASSERT(r.has_value(), "TlsfResource: foreign pointer or double free");
        budgets_.release(tag, size);
    }
private:
    TlsfAllocator& tlsf_;
    TagBudgets& budgets_;
};
} // namespace engine::memory
```

## 3. Persistent tier: TLSF

O(1) alloc/free, bounded fragmentation, deterministic timing. Copy `assets/cpp/tlsf_allocator.h` to
`engine/memory/include/engine/memory/tlsf_allocator.h`; it must satisfy the index math and invariants below (normative).
Index math (Masmano et al.): `fl = floor(log2(size))`, `sl = (size >> (fl − SLI)) − 2^SLI`; sizes below
`kSmallBlock = 2^(SLI + kAlignLog2)` map linearly into row 0. The search first rounds the request up to the 16-byte granule
(minimum 16), then up to the next second-level class, so every block in the found list fits (no list walk). The asset applies
the granule step in `allocate()` before calling `mapping_search`; either placement satisfies `tlsf_search_fit`.

```cpp
// engine/memory/include/engine/memory/tlsf_index.h
#pragma once
#include <bit>
#include <cstddef>
#include <cstdint>
#include <optional>
namespace engine::memory::tlsf {
inline constexpr unsigned    kSLI        = 5;                          // log2(second-level lists)
inline constexpr unsigned    kSLCount    = 1u << kSLI;                 // 32
inline constexpr unsigned    kAlignLog2  = 4;                          // 16-byte granule
inline constexpr std::size_t kGranule    = std::size_t{1} << kAlignLog2;
inline constexpr unsigned    kFLShift    = kSLI + kAlignLog2;          // 9
inline constexpr std::size_t kSmallBlock = std::size_t{1} << kFLShift; // 512 B
inline constexpr unsigned    kFLMax      = 40;                         // largest block class 2^40 B
inline constexpr unsigned    kFLCount    = kFLMax - kFLShift + 2;      // rows 0..32 → 33
inline constexpr std::size_t kMaxRequest = (std::size_t{1} << kFLMax) - 1;
struct Index { unsigned fl; unsigned sl; };
constexpr Index mapping_insert(std::size_t size) noexcept {          // free: block size → list
    if (size < kSmallBlock) return {0u, static_cast<unsigned>(size >> kAlignLog2)};
    const unsigned fl = static_cast<unsigned>(std::bit_width(size)) - 1u;   // floor(log2(size))
    const unsigned sl = static_cast<unsigned>(size >> (fl - kSLI)) - kSLCount;
    return {fl - kFLShift + 1u, sl};
}
constexpr std::optional<Index> mapping_search(std::size_t size) noexcept { // allocate: round up, then map
    if (size == 0 || size > kMaxRequest) return std::nullopt;
    size = size < kGranule ? kGranule : (size + (kGranule - 1)) & ~(kGranule - 1);   // granule (row 0 is linear)
    if (size >= kSmallBlock) {
        const unsigned fl = static_cast<unsigned>(std::bit_width(size)) - 1u;
        size += (std::size_t{1} << (fl - kSLI)) - 1u;                  // next second-level class
    }
    return mapping_insert(size);
}
struct Bitmaps { std::uint64_t fl = 0; std::uint32_t sl[kFLCount] = {}; };
constexpr std::optional<Index> find_suitable(const Bitmaps& b, Index i) noexcept {
    std::uint32_t sl_map = b.sl[i.fl] & (~0u << i.sl);
    if (sl_map == 0) {
        const std::uint64_t fl_map = b.fl & (~std::uint64_t{0} << (i.fl + 1u));
        if (fl_map == 0) return std::nullopt;                         // out of memory
        i.fl = static_cast<unsigned>(std::countr_zero(fl_map));
        sl_map = b.sl[i.fl];
    }
    return Index{i.fl, static_cast<unsigned>(std::countr_zero(sl_map))};
}
static_assert(kSmallBlock / kSLCount == kGranule && kFLCount <= 64);
static_assert(mapping_insert(511).fl == 0 && mapping_insert(511).sl == 31 && mapping_insert(512).fl == 1);
static_assert(mapping_insert(512).sl == 0 && mapping_insert(1023).fl == 1 && mapping_insert(1023).sl == 31);
static_assert(mapping_insert(1024).fl == 2 && mapping_insert(1024).sl == 0 && mapping_search(513)->fl == 1);
static_assert(mapping_search(513)->sl == 1);                      // 513 → 528 (granule) → 528 class
static_assert(mapping_search(1)->sl == 1 && mapping_search(17)->sl == 2 && mapping_search(497)->sl == 31);
static_assert(mapping_search(497)->fl == 0 && mapping_search(511)->fl == 1 && mapping_search(511)->sl == 0);
static_assert(mapping_insert(kMaxRequest).fl == kFLCount - 2);    // pools are < 2^40 B
static_assert(mapping_search(kMaxRequest)->fl == kFLCount - 1);   // round-up row: always empty ⇒ OOM
static_assert(!mapping_search(0) && !mapping_search(kMaxRequest + 1));
} // namespace engine::memory::tlsf
```

Block layout and invariants:
- Header `{ Block* prev_phys; std::size_t size_and_flags; }` (16 B) precedes the payload (bit 0 = this block free, bit 1 =
  previous physical block free); free blocks add `{ next_free, prev_free }` in their payload. Sizes are multiples of 16;
  minimum block = 32 B so a free block can hold its links. A zero-size, always-used sentinel header ends the pool.
- No two physically adjacent free blocks ever exist: `deallocate` coalesces with both neighbours before insertion.
- `sl[fl]` bit `s` set ⇔ list `(fl, s)` non-empty; `fl` bit set ⇔ `sl[fl] != 0`. Assert both after every operation in dev.
- After freeing everything, the pool holds exactly one free block of the original usable size (coalescing test).
- Alignment > 16: search for `adjusted + align + 32` (`adjusted` = granule-rounded size, 32 = `kMinBlock`). The leading gap
  must be 0 or ≥ 32 B to become a free block; a 16-B gap is bumped one more `align` step, so the gap is ≤ `align + 16`.
- Not thread-safe: one TLSF per owning thread/subsystem, or a `std::mutex` on cold paths only (loads, streaming).

## 4. Frame and Scratch tiers

```cpp
// engine/memory/include/engine/memory/frame_arena.h — Frame tier, shared by all workers of one frame
#pragma once
#include <array>
#include <atomic>
#include <bit>
#include <cstddef>
#include <engine/core/allocator.h>
#include <engine/platform/platform.h>
namespace engine::memory {
class FrameArena final : public core::IAllocator {
public:
    static constexpr std::size_t kMaxAlign = 4096;   // base is page-aligned (VM reserve): offset alignment = address alignment
    FrameArena(std::byte* base, std::size_t capacity) noexcept : base_(base), capacity_(base == nullptr ? 0 : capacity) {}
    [[nodiscard]] core::Result<void*> allocate(std::size_t size, std::size_t align, core::AllocTag tag) noexcept override {
        const auto t = static_cast<std::size_t>(tag);
        if (capacity_ == 0) return core::make_error(core::ErrorCode::InvalidState, "FrameArena: no backing range");
        if (size == 0 || !std::has_single_bit(align) || align > kMaxAlign || t >= core::kAllocTagCount)
            return core::make_error(core::ErrorCode::InvalidArgument, "FrameArena: bad size, alignment or tag");
        std::size_t cur = offset_.load(std::memory_order_relaxed);
        for (;;) {
            if (align - 1 > capacity_ || cur > capacity_ - (align - 1)) return core::make_error(core::ErrorCode::OutOfMemory, "FrameArena: exhausted");
            const std::size_t aligned = (cur + (align - 1)) & ~(align - 1);
            if (size > capacity_ - aligned) return core::make_error(core::ErrorCode::OutOfMemory, "FrameArena: exhausted");
            if (offset_.compare_exchange_weak(cur, aligned + size, std::memory_order_relaxed)) {
                tag_bytes_[t].bytes.fetch_add(size, std::memory_order_relaxed);
                return static_cast<void*>(base_ + aligned);
            }
        }
    }
    void deallocate(void*, std::size_t, core::AllocTag) noexcept override {}   // bulk reclaim only (reset)
    // Only at the frame boundary: this arena's GPU fence retired and no job of its frame is alive.
    void reset() noexcept {
        const std::size_t u = offset_.exchange(0, std::memory_order_relaxed);
        if (u > high_water_) high_water_ = u;
        for (auto& c : tag_bytes_) c.bytes.store(0, std::memory_order_relaxed);
    }
    [[nodiscard]] std::size_t high_water() const noexcept { return high_water_; }
    [[nodiscard]] std::size_t tag_bytes(core::AllocTag t) const noexcept { return tag_bytes_[static_cast<std::size_t>(t)].bytes.load(std::memory_order_relaxed); }
private:
    struct alignas(engine::pal::kCacheLineBytes) TagCounter { std::atomic<std::size_t> bytes{0}; };
    std::byte* base_;
    std::size_t capacity_;
    alignas(engine::pal::kCacheLineBytes) std::atomic<std::size_t> offset_{0};
    std::size_t high_water_ = 0;
    std::array<TagCounter, core::kAllocTagCount> tag_bytes_{};
};
} // namespace engine::memory
```

- One `FrameArena` per frame in flight (`frames_in_flight` = 2 or 3); index = `frame_number % frames_in_flight`.
- `relaxed` suffices: the CAS only hands out disjoint ranges; contents are published through job counters (acq/rel).
- Capacity per arena = measured `high_water() × 1.25`, rounded up to the VM page; the budget lives under its tag.
- Scratch: one M0 `core::LinearAllocator` per worker, carved from a Persistent VM range at job-system start, used inside a
  `ScopedMarker`. Resolve the current worker's scratch **at allocation time**; never cache it across a wait or suspension
  (a fiber/coroutine may resume on another worker). `rewind(Marker)` returns `Result<void>` errors: marker from another
  allocator (`InvalidArgument`), from before `reset()` (`InvalidState`, `reset()` bumps the epoch), ahead of the offset (`InvalidArgument`).

## 5. Hot-path guard (M0 ships it; M1 wires it into evidence)

M0 already ships the complete guard in `engine_core`: `engine/core/src/hot_path_guard.cpp` replaces **every** global
`operator new`/`delete` overload (plain, array, nothrow, `align_val_t`, sized) when `ENGINE_HOT_PATH_GUARD=1`, and
`HOT_PATH_SCOPE()` expands to `const ::engine::core::HotPathScope`. Never add a second replacement TU or a second scope type
(duplicate `::operator new` definitions fail the link). Extend it:
- Keep the guard ON in presets `ci`/`dev`, OFF in `asan`/`tsan` (the sanitizers interpose `operator new` themselves).
- `--bench` writes `"hot_path_allocs": engine::core::hot_path_violations()` (cumulative since start) into `build/perf.json`;
  the `perf` gate fails unless it is 0. Dev builds `DEV_ASSERT(hot_path_violations() == 0, …)` at frame end;
  `set_hot_path_fatal(true)` under a debugger stops at the first offender.
- Open `HOT_PATH_SCOPE()` around sim tick, extraction and render submission; scopes nest (per-thread depth).

## 6. Virtual-memory seam (extends M0 `engine/platform/memory.h`, no `engine_core` include)

Add these declarations to the existing M0 header, next to its `aligned_malloc`/`aligned_free` (not a new file):

```cpp
// engine/platform/include/engine/platform/memory.h (M1 additions)
#pragma once
#include <cstddef>
#include <engine/platform/expected.h>
#include <engine/platform/pal_error.h>   // engine::pal::PalError
namespace engine::pal {
[[nodiscard]] void* aligned_malloc(std::size_t size, std::size_t alignment) noexcept;   // M0
void aligned_free(void* ptr) noexcept;                                                   // M0
struct VmRange { std::byte* base = nullptr; std::size_t size = 0; };
[[nodiscard]] std::size_t vm_page_size() noexcept;              // probe: 4 KiB x86_64, 16 KiB macOS arm64
[[nodiscard]] std::size_t vm_reserve_granularity() noexcept;    // probe: 64 KiB Windows, page size elsewhere
[[nodiscard]] engine::expected<VmRange, PalError> vm_reserve(std::size_t bytes) noexcept;          // address space only
[[nodiscard]] engine::expected<void, PalError> vm_commit(std::byte* p, std::size_t bytes) noexcept;  // page-aligned
[[nodiscard]] engine::expected<void, PalError> vm_decommit(std::byte* p, std::size_t bytes) noexcept;
void vm_release(VmRange range) noexcept;
void copy_to_write_combined(void* dst, const void* src, std::size_t bytes) noexcept;   // §7; never reads dst
} // namespace engine::pal
```

| Operation | Linux | macOS | Windows |
| --- | --- | --- | --- |
| reserve | `mmap(nullptr, n, PROT_NONE, MAP_PRIVATE\|MAP_ANONYMOUS\|MAP_NORESERVE, -1, 0)` | same flags without `MAP_NORESERVE` | `VirtualAlloc(nullptr, n, MEM_RESERVE, PAGE_NOACCESS)` |
| commit | `mprotect(p, n, PROT_READ\|PROT_WRITE)` | same | `VirtualAlloc(p, n, MEM_COMMIT, PAGE_READWRITE)` |
| decommit | `madvise(p, n, MADV_DONTNEED)` + `mprotect(p, n, PROT_NONE)` | `mmap(p, n, PROT_NONE, MAP_FIXED\|MAP_PRIVATE\|MAP_ANON, -1, 0)` (`MADV_DONTNEED` does not reliably drop pages there) | `VirtualFree(p, n, MEM_DECOMMIT)` |
| release | `munmap(base, size)` | same | `VirtualFree(base, 0, MEM_RELEASE)` |

Reserve = 2 × tag budget, commit on demand in 2 MiB steps; tier3 may back Persistent/Frame with 2 MiB large pages (probe privilege at build time).

## 7. Upload memory, cache behaviour, VRAM residency (harvested)

- **Write combining:** upload-heap / staging memory (D3D12 `UPLOAD` heap, Vulkan `HOST_VISIBLE` without `HOST_CACHED`) is
  write-combined. Write it sequentially in whole lines; **never read it back** (legacy: read-back from WC memory is ~10× slower
  than cached memory; treat that as order of magnitude and measure). No `+=`, no `memcpy` *from* it, no debug reads.
- Bulk writes use non-temporal stores (`_mm_stream_si128` / `_mm_stream_ps`, MOVNT) so the stream does not pollute L1/L2,
  then `_mm_sfence()` before the write is published (fence signal, ready flag). Intrinsics live only in `engine_pal`:
- **Prefetch:** `_mm_prefetch` (`_MM_HINT_T0`/`T1`/`NTA`) one iteration ahead in tight loops that chase indices; keep it only
  if a capture shows a win (hardware prefetchers already cover linear streams). Hot structs align to the cache line
  (`engine::pal::kCacheLineBytes`, 64 B; 128 B Apple arm64); hot atomics are padded to a full line (false sharing).
- **VRAM budget:** read `IDXGIAdapter3::QueryVideoMemoryInfo` (D3D12) / `VK_EXT_memory_budget`
  (`VkPhysicalDeviceMemoryBudgetPropertiesEXT::heapBudget/heapUsage`) every frame. A background residency manager evicts LRU
  streaming textures when `CurrentUsage > Budget × 0.9`. Exceeding the budget makes the OS page VRAM to system RAM over PCIe
  (legacy: ~30 ms hitches; measure). The rule is owned here; the residency manager lives in `engine/renderer/`
  (`references/blueprints/frame-graph-and-gpu-driven.md`).

```cpp
// engine/platform/src/wc_copy.cpp — the only TU with streaming-store intrinsics
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <engine/platform/memory.h>
#include <engine/platform/platform.h>
#if ENGINE_PAL_ARCH_X64
#include <immintrin.h>
#endif
namespace engine::pal {
void copy_to_write_combined(void* dst, const void* src, std::size_t bytes) noexcept {
#if ENGINE_PAL_ARCH_X64
    if ((reinterpret_cast<std::uintptr_t>(dst) & 15u) != 0) { std::memcpy(dst, src, bytes); return; }   // stores only
    auto* d = static_cast<std::byte*>(dst);
    const auto* s = static_cast<const std::byte*>(src);
    std::size_t i = 0;
    for (; i + 16 <= bytes; i += 16)
        _mm_stream_si128(reinterpret_cast<__m128i*>(d + i), _mm_loadu_si128(reinterpret_cast<const __m128i*>(s + i)));
    if (i < bytes) std::memcpy(d + i, s + i, bytes - i);   // tail < 16 B, still write-only
    _mm_sfence();                                          // order streaming stores before the caller publishes
#else
    std::memcpy(dst, src, bytes);                          // arm64: plain stores; no streaming hint needed
#endif
}
} // namespace engine::pal
```

## 8. Container policy, `std::pmr`, ownership, handles

- No default ecosystem. Choose EASTL, project-owned containers, `std::pmr` or `std::` per module from allocator, ABI,
  determinism, tooling and binary-size evidence; no parallel ecosystem without a measured need (ADR); never
  `reinterpret_cast` between container shells of different libraries (copy/move element-wise).
- Hot lookups: open-addressing flat hash maps keyed by `StrongID<Tag>` or pre-hashed ids; `std::unordered_map` is cold-only.
- Ownership: `std::unique_ptr` default; `std::shared_ptr` only where ownership is genuinely shared (editor-layer asset refs,
  third-party SDK hand-offs) and never per frame (atomic refcount = cache-line ping-pong); raw `T*` = non-owning observer
  with the owner named in a comment; `Handle<Tag>` for gameplay references; `StrongID<Tag>` for stable ids.
- `std::pmr` bridge `engine/memory/include/engine/memory/pmr_adapter.h`: `final class PmrAdapter : public std::pmr::memory_resource`
  holding `core::IAllocator*` + `core::AllocTag`; `do_allocate` forwards and `FATAL_ASSERT`s on failure (a `memory_resource`
  may not return null), `do_deallocate` forwards size + tag, `do_is_equal` compares object identity.

`Handle<Tag>` (M0 `engine/core/handle.h`, generation + slot) is an 8-byte POD `{ uint32_t index; uint32_t generation; }`.
- Generation 0 is the null generation: a default `Handle` never resolves. Slots start at generation 1.
- Index 0 is handed out first. The LIFO free list makes the index sequence a pure function of the acquire/release sequence (replay-stable).
- Release increments the generation. A slot whose generation would wrap past `UINT32_MAX` (`next_generation(UINT32_MAX) == 0`)
  is **retired** forever, never reused (no ABA resurrection of an ancient handle).
- `HandlePool::get` → `Result<T*>`: `ErrorCode::InvalidArgument` (null), `OutOfRange`, `StaleHandle`; `release` adds
  `DoubleRelease`; `acquire` on a full pool → `CapacityExceeded`.
- Dense variant: copy `assets/cpp/handle_pool.h` (`engine::memory::HandlePool`, `HandleError{Null, OutOfRange, Stale, Full}`)
  where live values must iterate packed; same null/generation/retire rules. Keep both pools; pick one per use.
- Resolved pointers never escape a sync interval in which destruction can occur. Handles do not survive save/load: persist
  `StrongID<Tag>` GUIDs and remap.

`StrongID<Tag>` is a phantom-typed `uint64_t` (0 = invalid): `f(AssetId, EntityGuid)` called as `f(entity, asset)` fails to compile.

## 9. Errors: `std::expected` backbone, exceptions, assertions, crashes

- Expected failures return `Result<T>` = `engine::expected<T, core::Error>`; subsystem enums (`LoadError`, `AllocError`) are
  typed, `[[nodiscard]]`, switched exhaustively. Never `.value_or()` on a real error path; propagate to a logging boundary.
- **Polyfill note:** `engine::expected` = `std::expected` when `__cpp_lib_expected >= 202211L` (monadic), else the M0 polyfill.
  Clang < 19 + libstdc++ ships `<expected>` without `__cpp_lib_expected` (libstdc++ requires `__cpp_concepts >= 202002L`,
  clang 18 reports `201907L`; observed on this build host, clang 18.1.3 + libstdc++ 13).
- Exceptions policy by boundary: engine runtime never throws and never lets a third-party exception escape (wrap, convert to
  `engine::expected`); tools/editor binaries may throw internally; the C ABI is `noexcept`; coroutine
  `unhandled_exception()` → `std::terminate()`. `-fno-exceptions` on runtime targets needs an ADR covering every dependency.
- Assertion tiers (M0 `assert.h`); assertion expressions have no side effects:
  - `DEV_ASSERT(cond, msg)`: dev-only, compiled out in ship (condition **not evaluated**). Use for impossible states, indexing, hot-path args.
  - `SHIP_ASSERT(cond, msg)`: always on, logs + telemetry, does **not** crash. Use for recoverable breaches ("material slot count exceeded, clamping"). It is telemetry, not control flow.
  - `FATAL_ASSERT(cond, msg)`: always on, writes a minidump, `std::abort()`. Use for corruption (descriptor heap overflow, allocator double free).
    Untrusted input is never asserted away: `if (i >= n) { SHIP_ASSERT(false, "index out of range"); return core::make_error(core::ErrorCode::OutOfRange, "lookup"); }`.
- Crash seam `engine/platform/crash.h`: `pal::install_crash_handler(const CrashConfig&)` (annotations: build id, commit,
  milestone); out-of-process minidumps (Crashpad/Breakpad) on desktop, SDK writers on NDA consoles. GPU hangs: D3D12 DRED
  (`ID3D12DeviceRemovedExtendedDataSettings1`, `GetAutoBreadcrumbsOutput1` after device removal), NVIDIA Aftermath
  (`.nv-gpudmp` dump files, dev builds), Vulkan `VK_NV_device_diagnostic_checkpoints` breadcrumbs. Dedupe by top-5 frame hash;
  symbols keyed by build id. `detail::capture_stack()` uses `<stacktrace>` only under `__cpp_lib_stacktrace` (GCC links
  `-lstdc++exp`; probe per toolchain), else the platform unwinder.
- Graceful degradation: features keyed on capability queries, never platform ids; adjacent fallback rungs differ in quality, not correctness.

## 10. C++23 feature gates, C++26 horizon, modules, concepts, coroutines

| Facility | Gate | Observed on this build host | Fallback |
| --- | --- | --- | --- |
| `std::expected` | `__cpp_lib_expected >= 202211L` | GCC 13 yes; clang 18 + libstdc++ no | M0 polyfill |
| deducing `this` | `__cpp_explicit_this_parameter` | neither GCC 13 nor clang 18 define it | CRTP |
| `std::mdspan` | `__cpp_lib_mdspan` | absent in libstdc++ 13 | own strided view |
| `<stacktrace>` | `__cpp_lib_stacktrace` | 202011L on both (libstdc++) | platform unwinder |
| multidim `operator[]` | `__cpp_multidimensional_subscript` | 202211L on both | `at(x, y, z)` |
| `std::move_only_function` | `__cpp_lib_move_only_function` | 202110L on both | function pointer + payload |
| reflection (P2996) | `__cpp_impl_reflection` / `__cpp_lib_reflection` | absent | generated `ComponentTraits<T>` |
| contracts (P2900) | `__cpp_contracts` | absent | `engine::expected` checks + asserts |
| senders (P2300) | `__cpp_lib_senders` | absent | job system continuations |

C++26 macro values are not fixed until toolchains ship them (the legacy text gated reflection on `__cpp_impl_reflection >= 202506L`):
probe at build time, gate on `defined()`, record the probed value in `.engine/host-capabilities.json`. Pattern matching is not
in C++26 (use `std::visit` + overload set); `__cpp_lib_execution` is the C++17 policies macro, not senders.
`engine/core/include/engine/core/feature_gates.h` includes `<version>` and maps every row to `ENGINE_HAS_<X>` = 1/0; code
branches on `ENGINE_HAS_*`, never on compiler versions. Modules: headers are the baseline; leaf libraries first, only when every
target toolchain passes a module probe in CI; ship header + module interface in transition; modules export no macros; BMIs are compiler-specific.

```cpp
// engine/memory/include/engine/memory/concepts.h
#pragma once
#include <concepts>
#include <cstddef>
#include <type_traits>
#include <engine/core/allocator.h>
#include <engine/memory/frame_arena.h>
#include <engine/memory/tlsf_allocator.h>
namespace engine {
template <class T>   // archetype chunk storage constraint
concept Component = std::is_trivially_copyable_v<T> && std::is_standard_layout_v<T> && sizeof(T) <= 256;
template <class A>   // the M0 seam signature (LinearAllocator, FrameArena, TlsfResource)
concept TaggedAllocator = requires(A& a, std::size_t n, std::size_t align, core::AllocTag tag, void* p) {
    { a.allocate(n, align, tag) } noexcept -> std::same_as<core::Result<void*>>;
    { a.deallocate(p, n, tag) } noexcept;
};
template <class A>   // bump tiers reclaim only in bulk; deallocate is a no-op
concept BumpAllocator = TaggedAllocator<A> && requires(A& a) {
    { a.reset() } noexcept;
    { a.high_water() } -> std::convertible_to<std::size_t>;
};
template <class A>   // raw free-list tiers: untagged, individual free (tags are added by the adapter)
concept FreeListAllocator = requires(A& a, std::size_t n, std::size_t align, void* p) {
    { a.allocate(n, align) } -> std::same_as<engine::expected<void*, memory::AllocError>>;
    { a.deallocate(p) } -> std::same_as<engine::expected<void, memory::AllocError>>;
    { a.usable_size(p) } -> std::convertible_to<std::size_t>;
};
static_assert(BumpAllocator<core::LinearAllocator> && BumpAllocator<memory::FrameArena>);
static_assert(FreeListAllocator<memory::TlsfAllocator>);
} // namespace engine
```

Coroutines (I/O, sequences, dialogue), frame-affine: promise `operator new` uses a long-lived coroutine pool, never a Frame
arena that resets while suspended; resume only through the scheduler at a named phase (`co_await next_phase(Phase::PreSim)`);
the scheduler owns the frame after `start()`; `final_suspend` publishes the result and queues destruction at a safe point;
cancellation also retires through the scheduler; no fire-and-forget without a supervisor consuming the error.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| `new` / `malloc` in a per-frame path | heap cost, fragmentation, contention | Frame / Scratch tier |
| A second `IAllocator`, `HotPathScope` or global `operator new` TU | forks M0; duplicate symbols fail the link | extend the M0 types |
| `std::shared_ptr` for gameplay refs or per frame | atomic refcount cache-line ping-pong | `Handle<Tag>` |
| Exceptions across engine or C ABI boundaries | uncontrolled ABI, size, failure behaviour | `engine::expected` |
| Strings as runtime identifiers | hash per frame, cache misses | `StrongID<Tag>` / pre-hashed id |
| Side effects inside `DEV_ASSERT` | vanish in ship builds | compute first, assert the value |
| Reading write-combined upload memory | uncached reads, order-of-magnitude stall | keep a CPU-side copy; write-only streams |
| Unguarded C++26 facility | breaks lagging SDKs | `feature_gates.h` + C++23 fallback |
| Heap fallback on arena exhaustion | hides budget bugs | `OutOfMemory` + tag telemetry |
| `std::hardware_destructive_interference_size` in a header | GCC `-Winterference-size` fails `-Werror`; value varies with `-mtune` | `engine::pal::kCacheLineBytes` |

## Fallback ladder

TLSF + linear frame + per-thread scratch → linear + scratch + `std::pmr` pools → system allocator behind the tagged `IAllocator` seam

| Rung | Trigger (3 failed attempts on the same gate) | What is lost |
| --- | --- | --- |
| 0 → 1 | `sanitizers` (TLSF corruption/coalescing reports) or `unit` TLSF invariant tests | O(1) worst-case free; fragmentation bound becomes the pool's |
| 1 → 2 | `sanitizers` or `perf` (pool overhead or `hot_path_allocs > 0` from pool refills) | deterministic timing and per-pool locality; budgets still enforced per tag |

Ladder exhausted ⇒ milestone `blocked`; in `co_architect` mode hand it to the human.

## Milestone acceptance

Unit tests (`tests/unit/memory/`, `tests/unit/core/`, label `unit`; degenerate cases label `degenerate`):
- `tlsf_mapping`: compile-time asserts above + runtime sweep of every size 1..65 536 (inserted class ≤ size < next class).
- `tlsf_search_fit`: every size 1..2^22 (aligned and unaligned): each block size `b` with `mapping_insert(b) == mapping_search(s)` has `b ≥ s`.
- `tlsf_degenerate`: size 0 → `InvalidArgument`; `SIZE_MAX`, `kMaxRequest + 1` → `OutOfMemory` (no wrap in round-up);
  align 0, 3, 48, 8192 → `InvalidArgument`; `deallocate(nullptr)` no-op; foreign pointer → `InvalidPointer`; second free → `DoubleFree`.
- `tlsf_soak`: 100 000 seeded (PCG32, seed 1234) alloc/free ops (align 16..4096) vs a shadow model; no overlap;
  `check_invariants()` after each op; free all ⇒ one block of `pool_payload()`.
- `frame_arena`: zero size, null base, exhaustion at exactly `capacity`, align 4096, `INT_MAX` and `SIZE_MAX` requests, bad tag,
  per-tag bytes, reset; label `threading`: W threads × 10 000 allocations, ranges pairwise disjoint.
- `scoped_marker`: foreign, stale (after `reset()`), nested markers; error codes as in §4.
- `hot_path_guard`: after `reset_hot_path_violations()`, `new` (plain, array, nothrow, aligned) inside `HOT_PATH_SCOPE()`
  raises `hot_path_violations()` by exactly 1 each; nested scopes; outside 0. `feature_gates`: logs probed values.
- `tag_budgets`: budget 0 rejects all; no overflow at `bytes = SIZE_MAX`; peak; frame delta resets; Σ budgets > `memory_budget_mb × 2^20` ⇒ boot error.
- `tlsf_resource`: budget rejection leaves TLSF untouched; error translation table; `FATAL_ASSERT` on double free (`WILL_FAIL TRUE`).
- `vm_seam`: reserve 0 → error; reserve 1 GiB, commit one page, write, decommit, release. `wc_copy`: sizes 0, 1, 15, 16, 17, 4097, unaligned dst; bytes equal.
- `handles_ids`: null handle, stale generation, double release, full pool, first acquire yields index 0, `next_generation(UINT32_MAX) == 0`
  (retire), `static_assert(sizeof(Handle<T>) == 8)`, `static_assert(!std::is_convertible_v<StrongID<A>, StrongID<B>>)`.
- `assert_tiers`: `DEV_ASSERT` condition with a side-effect counter is not evaluated when `ENGINE_CONFIG_DEV=0`;
  `SHIP_ASSERT` returns; a `FATAL_ASSERT` executable registered with ctest `WILL_FAIL TRUE`.

Gates: `configure`, `build` (GCC + clang presets, proves the polyfill path), `unit`, `sanitizers`, `tsan` (frame arena,
tag budgets), `perf`: `hot_path_allocs == 0` over `--bench 600`, allocator zones (`PROFILE_SCOPE("alloc")`) ≤
`0.02 × frame_budget_ms` per frame as a target, and `max(Σ tag peaks) ≤ memory_budget_mb × 2^20`.

## Host cooperation

- `role_bindings["core-memory-and-cpp23"]` names the host role for core/memory work; the builder delegates implementation
  to it as a subagent with this file as the brief and keeps running `scripts/verify.py` itself.
- Before writing under `engine/core/` or `engine/memory/`, load every host path rule whose glob matches; stricter wins.
- Host Definition of Done items join this acceptance; bound architecture + performance review roles review allocator and
  error-model changes. No content capability roles (no Asset Request Briefs) are requested.

## Sources (verified 2026-12)

- TLSF: Masmano et al., "TLSF: a new dynamic memory allocator for real-time systems", ECRTS 2004 — https://doi.org/10.1109/EMRTS.2004.1311009 ; implementation https://github.com/mattconte/tlsf
- Feature-test macros (C++26 values move; probe at build time): https://en.cppreference.com/w/cpp/feature_test.html ; libc++ status https://libcxx.llvm.org/FeatureTestMacroTable.html
- P2996 reflection https://wg21.link/p2996 ; P2900 contracts https://wg21.link/p2900 ; P2300 `std::execution` https://wg21.link/p2300
- GCC `-Winterference-size` (C++ dialect options) https://gcc.gnu.org/onlinedocs/gcc/C_002b_002b-Dialect-Options.html
- CMake 4.2 release notes (`import std` support) https://cmake.org/cmake/help/v4.2/release/4.2.html — module adoption: probe at build time
- `VK_EXT_memory_budget` https://registry.khronos.org/vulkan/specs/latest/man/html/VK_EXT_memory_budget.html ; `QueryVideoMemoryInfo` https://learn.microsoft.com/windows/win32/api/dxgi1_4/nf-dxgi1_4-idxgiadapter3-queryvideomemoryinfo ; DRED https://learn.microsoft.com/windows/win32/direct3d12/use-dred
- Mike Acton, "Data-Oriented Design and C++", CppCon 2014 — https://www.youtube.com/watch?v=rX0ItVEVjHc
- Clang/libstdc++ `std::expected` gap and `-lstdc++exp`: observed on this build host (GCC 13.3, clang 18.1.3); re-probe per toolchain.
