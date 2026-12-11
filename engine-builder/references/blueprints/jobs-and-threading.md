# Jobs and Threading — Blueprint

> **Load when:** the milestone that lists `jobs-and-threading` (first parallel ECS/physics/culling work; always before any
> milestone gating `tsan`), and any milestone whose `tsan`, `replay` or `perf` gate fails on scheduling evidence ·
> **Module paths:** `engine/jobs/` · **Tiers:** `tier1_indie`, `tier2_aa`, `tier3_aaa` (fibers are tier3-only) ·
> **Prerequisite blueprints:** `core-memory-and-cpp23` (FrameArena, per-thread scratch, `kCacheLineBytes` use).

`engine/jobs/` compiles into `engine_core` (rank 1) so ranks 2–3 can schedule; OS calls (affinity, names, topology,
pause, fiber switch) live in `engine_pal` only. Cross-thread submission always uses the Vyukov injection queue (§4).

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| Scheduler | work-stealing + continuations | same | same + priorities (latency vs throughput) | single-thread scheduler when the profile's frame CPU work < `0.25 × frame_budget_ms` on one core (parallelism buys nothing) | work-stealing + blocking `Wait()` off the render path |
| Suspension | continuations / C++20 coroutines | same | fibers only for legacy synchronous stacks | fibers when ≥ 3 subsystems must suspend mid-stack and cannot be restructured, and every CI toolchain has fiber sanitizer annotations | continuations |
| Workers | `W = clamp(phys − 1 − rt, 1, 63)` | same | console: per SDK docs (NDA, verify on devkit) | — | same |
| Blocking I/O | 1–2 I/O threads | 2 I/O threads | 2–4 I/O threads + DirectStorage queue | — | same |

## 1. Threads, roles, affinity

| Thread | Count | Placement | May block? |
| --- | --- | --- | --- |
| main (job index 0) | 1 | P-core | only at the frame-boundary wait, and it runs jobs while waiting |
| workers | `W` | soft affinity per core (desktop), hard pin (consoles) | never |
| I/O | 1–4 | any core, normal priority | yes: kernel I/O only happens here |
| audio real-time | 1 (owned by audio) | P-core, highest priority | never: no locks, no allocation |
| render submit + GPU progress (tier2/3) | 1 + 1 | P-core / any | present/acquire; fence waits that signal counters |

- `W = clamp(physical_cores − 1 − rt, 1, 63)`: `physical_cores` from `pal::cpu_topology()` (performance cores first),
  `1` = main thread, `rt` = dedicated real-time threads. Never derive console policy from `hardware_concurrency()`
  (logical, SMT-inflated). Tune with captures. Frame-critical jobs prefer P-cores, never pinned to an E-core.
- Pinning: Linux `pthread_setaffinity_np`; Windows `SetThreadAffinityMask` (`SetThreadSelectedCpuSets` above 64 cores);
  macOS on Apple silicon has no core-pinning API: QoS classes (`pthread_set_qos_class_self_np`) — probe at build time.

`engine/platform/include/engine/platform/threading.h` (`engine_pal`) declares `CpuTopology cpu_topology() noexcept`
(`physical_cores, logical_cores, performance_cores, cache_line_bytes`), `engine::expected<void, PalError>
set_thread_affinity(std::thread&, std::uint64_t core_mask) noexcept`, `set_thread_name(std::thread&, const char*)` and
`cpu_relax()` (x86 pause / arm64 yield).

## 2. Jobs, counters, `JobHandle` as a dependency token

Job = function pointer + small payload (copy data in, never chase pointers); dependencies are atomic counters, not
parent/child pointers; jobs and counters live in the Frame arena (reset per frame): no heap in the schedule path.

```cpp
// engine/jobs/include/engine/jobs/job.h
#pragma once
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <type_traits>
#include "engine/platform/platform.h"
namespace engine::jobs {
struct Counter;
struct alignas(64) Job {                       // fixed 64 B on every target (one x86 line; half an Apple line)
    void (*fn)(Job& self) = nullptr;           // 8 B: reads its payload from self.data
    Counter* signal = nullptr;                 // 8 B: decremented after fn returns (nullable)
    Job* next_waiter = nullptr;                // 8 B: intrusive link while parked on a Counter (parking never allocates)
    std::byte data[64 - 3 * sizeof(void*)];    // 40 B payload (legacy 48 B; 8 B went to the waiter link)
};
static_assert(sizeof(Job) == 64 && alignof(Job) == 64 && offsetof(Job, data) == 24);
template <class T>
concept JobPayload = std::is_trivially_copyable_v<T> && std::is_default_constructible_v<T> &&
                     sizeof(T) <= sizeof(Job::data) && alignof(T) <= alignof(void*);
template <JobPayload T> void store_payload(Job& j, const T& v) noexcept { std::memcpy(j.data, &v, sizeof(T)); }
template <JobPayload T> [[nodiscard]] T load_payload(const Job& j) noexcept { T v{}; std::memcpy(&v, j.data, sizeof(T)); return v; }

inline Job g_closed_sentinel{};
inline constexpr Job* kClosed = &g_closed_sentinel;   // waiter list closed: counter already reached zero

struct alignas(engine::pal::kCacheLineBytes) Counter {   // one-shot per frame: armed once, counts down to 0, closes
    std::atomic<std::int32_t> pending{0};
    std::atomic<Job*> waiters{nullptr};
    std::uint32_t generation = 0;                          // frame number; stale-handle detection
};
inline void arm(Counter& c, std::int32_t n, std::uint32_t frame) noexcept {   // n == 0 ⇒ closed: continuations run at once
    c.generation = frame; c.pending.store(n, std::memory_order_relaxed);
    c.waiters.store(n == 0 ? kClosed : nullptr, std::memory_order_release);
}
// true: parked (the final signal will schedule it). false: counter already closed — caller schedules `j` now.
[[nodiscard]] inline bool add_waiter(Counter& c, Job* j) noexcept {
    Job* head = c.waiters.load(std::memory_order_acquire);
    do {
        if (head == kClosed) return false;
        j->next_waiter = head;
    } while (!c.waiters.compare_exchange_weak(head, j, std::memory_order_acq_rel, std::memory_order_acquire));
    return true;
}
// Called once per finished job. Returns the parked continuation list (nullptr-terminated) on the final decrement.
[[nodiscard]] inline Job* signal(Counter& c) noexcept {
    if (c.pending.fetch_sub(1, std::memory_order_acq_rel) != 1) return nullptr;
    return c.waiters.exchange(kClosed, std::memory_order_acq_rel);
}
struct JobHandle { Counter* counter = nullptr; std::uint32_t generation = 0; };
[[nodiscard]] constexpr std::uint32_t batch_count(std::uint32_t count, std::uint32_t grain) noexcept {   // grain > 0
    return count / grain + (count % grain != 0 ? 1u : 0u);                                               // no overflow
}
static_assert(batch_count(0, 64) == 0 && batch_count(1, 64) == 1 && batch_count(64, 64) == 1 && batch_count(65, 64) == 2);
static_assert(batch_count(0xFFFFFFFFu, 1) == 0xFFFFFFFFu && batch_count(0xFFFFFFFFu, 0xFFFFFFFFu) == 1);
} // namespace engine::jobs
```

- **`JobHandle` is a dependency token.** `schedule_after(h, job)` parks `job` on `h.counter`; it becomes stealable only at
  0. Race-free: a waiter CAS'd in before the final `exchange` goes to the finisher; a later one sees `kClosed` and is
  scheduled by its submitter. Counters beat per-job futures (no allocation, no shared state: one atomic int).
- **Fork/join = `parallel_for`:** K = `batch_count(count, grain)` jobs share one counter armed with K; the continuation
  waits on it. `count < 0`, `count > UINT32_MAX`, `grain == 0` ⇒ `JobError::InvalidArgument`; `count == 0` ⇒ closed handle.
- A `JobHandle` never crosses a frame boundary (`generation` = frame number; mismatch ⇒ `JobError::StaleHandle`).
- Results: each batch writes an index-addressed slot; reduce in index order after the join, never in completion order (float sums in completion order break `replay`).

## 3. Chase-Lev work-stealing deque

Owner pushes/pops at the **bottom** (LIFO: newest job, hottest cache); thieves steal from the **top** (FIFO: oldest job,
most likely to spawn more work). Fixed power-of-two capacity, no resize (full ⇒ run the job inline): no reclamation
problem. Signed 64-bit monotonic indices: ABA-safe, and `bottom − 1` cannot wrap. No standalone `std::atomic_thread_fence`
(TSAN does not model fences; GCC `-Wtsan` breaks the `-Werror` `tsan` preset, observed with GCC 13): the store→load order
the published fences give comes from `memory_order_seq_cst` on the `bottom` store and the `top`/`bottom` loads.

```cpp
// engine/jobs/include/engine/jobs/ws_deque.h
#pragma once
#include <array>
#include <atomic>
#include <bit>
#include <cstddef>
#include <cstdint>
#include "engine/jobs/job.h"
namespace engine::jobs {
template <std::size_t Capacity>
class WorkStealingDeque {
    static_assert(std::has_single_bit(Capacity), "capacity must be a power of two");
    static constexpr std::int64_t kMask = static_cast<std::int64_t>(Capacity) - 1;
public:
    [[nodiscard]] bool push(Job* job) noexcept {                       // owner thread only
        const std::int64_t b = bottom_.load(std::memory_order_relaxed);
        const std::int64_t t = top_.load(std::memory_order_acquire);
        if (b - t >= static_cast<std::int64_t>(Capacity)) return false; // full: caller runs the job inline
        slots_[static_cast<std::size_t>(b & kMask)].store(job, std::memory_order_relaxed);
        bottom_.store(b + 1, std::memory_order_release);               // publishes the slot to thieves
        return true;
    }
    [[nodiscard]] Job* pop() noexcept {                                // owner thread only
        const std::int64_t b = bottom_.load(std::memory_order_relaxed) - 1;
        bottom_.store(b, std::memory_order_seq_cst);                   // reserve the bottom slot, then
        std::int64_t t = top_.load(std::memory_order_seq_cst);         // read top (Dekker store→load pair)
        if (t > b) { bottom_.store(b + 1, std::memory_order_relaxed); return nullptr; }   // empty: restore
        Job* job = slots_[static_cast<std::size_t>(b & kMask)].load(std::memory_order_relaxed);
        if (t == b) {                                                  // last element: race thieves on top
            if (!top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst, std::memory_order_relaxed))
                job = nullptr;                                         // a thief won
            bottom_.store(b + 1, std::memory_order_relaxed);
        }
        return job;
    }
    [[nodiscard]] Job* steal() noexcept {                              // any thread
        std::int64_t t = top_.load(std::memory_order_seq_cst);
        const std::int64_t b = bottom_.load(std::memory_order_seq_cst);
        if (t >= b) return nullptr;                                    // empty
        Job* job = slots_[static_cast<std::size_t>(t & kMask)].load(std::memory_order_relaxed);
        if (!top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst, std::memory_order_relaxed))
            return nullptr;                                            // lost the race: caller picks another victim
        return job;
    }
private:
    alignas(engine::pal::kCacheLineBytes) std::atomic<std::int64_t> top_{0};
    alignas(engine::pal::kCacheLineBytes) std::atomic<std::int64_t> bottom_{0};
    alignas(engine::pal::kCacheLineBytes) std::array<std::atomic<Job*>, Capacity> slots_{};
};
} // namespace engine::jobs
```

Random victims (PCG32 per worker) avoid convoying; prefer same-cluster/NUMA-local victims on big machines. All steals
failed ⇒ `pal::cpu_relax()` × 64 → `yield()` × 64 → `work_epoch.wait(observed)` (§5). A resizable deque, if ever needed,
ports the published algorithm and is proven under TSAN plus arm64 weak-memory stress.

## 4. Vyukov bounded MPMC queue (cross-thread injection)

Non-worker threads (I/O, GPU progress, helpers) never touch a deque (owner-only `push`/`pop`): they submit here; workers
drain it after their own deque and before stealing. SPSC rings serve strictly 1:1 hand-offs (I/O completion, GPU progress).

```cpp
// engine/jobs/include/engine/jobs/mpmc_queue.h
#pragma once
#include <atomic>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <type_traits>
#include <utility>
#include "engine/platform/platform.h"
namespace engine::jobs {
template <class T, std::size_t Capacity>
    requires std::is_nothrow_move_assignable_v<T> && std::is_nothrow_default_constructible_v<T>
class MpmcQueue {
    static_assert(Capacity >= 2 && std::has_single_bit(Capacity), "power of two, at least 2");
    static constexpr std::size_t kMask = Capacity - 1;
    struct Cell { std::atomic<std::size_t> seq; T value; };
public:
    MpmcQueue() noexcept { for (std::size_t i = 0; i < Capacity; ++i) cells_[i].seq.store(i, std::memory_order_relaxed); }
    [[nodiscard]] bool try_push(T v) noexcept {
        std::size_t pos = enqueue_.load(std::memory_order_relaxed);
        for (;;) {
            Cell& c = cells_[pos & kMask];
            const std::size_t seq = c.seq.load(std::memory_order_acquire);
            const auto diff = static_cast<std::intptr_t>(seq) - static_cast<std::intptr_t>(pos);
            if (diff == 0 && enqueue_.compare_exchange_weak(pos, pos + 1, std::memory_order_relaxed)) {
                c.value = std::move(v);
                c.seq.store(pos + 1, std::memory_order_release);       // cell now readable by a consumer
                return true;
            }                                                          // CAS failure reloaded pos: retry
            if (diff < 0) return false;                                // full
            if (diff > 0) pos = enqueue_.load(std::memory_order_relaxed);
        }
    }
    [[nodiscard]] bool try_pop(T& out) noexcept {
        std::size_t pos = dequeue_.load(std::memory_order_relaxed);
        for (;;) {
            Cell& c = cells_[pos & kMask];
            const std::size_t seq = c.seq.load(std::memory_order_acquire);
            const auto diff = static_cast<std::intptr_t>(seq) - static_cast<std::intptr_t>(pos + 1);
            if (diff == 0 && dequeue_.compare_exchange_weak(pos, pos + 1, std::memory_order_relaxed)) {
                out = std::move(c.value);
                c.seq.store(pos + kMask + 1, std::memory_order_release);   // cell free for the next lap
                return true;
            }
            if (diff < 0) return false;                                // empty
            if (diff > 0) pos = dequeue_.load(std::memory_order_relaxed);
        }
    }
private:
    alignas(engine::pal::kCacheLineBytes) Cell cells_[Capacity];
    alignas(engine::pal::kCacheLineBytes) std::atomic<std::size_t> enqueue_{0};
    alignas(engine::pal::kCacheLineBytes) std::atomic<std::size_t> dequeue_{0};
};
} // namespace engine::jobs
```

## 5. Worker loop, wake-up, scheduling modes

```
worker loop (Parallel):
  job = own_deque.pop() ?? inject.try_pop() ?? steal(random victim, up to W tries)
  if job:  job.fn(job); if job.signal: for w in signal(*job.signal): push to own deque (full ⇒ run inline)
  else:    sleepers.fetch_add(1, seq_cst); observed = work_epoch.load(seq_cst); re-check all sources;
           if none: work_epoch.wait(observed);  always: sleepers.fetch_sub(1, seq_cst)
producer: push/try_push, then work_epoch.fetch_add(1, seq_cst); if sleepers.load(seq_cst) > 0: work_epoch.notify_one()
```

- Sleeper (`sleepers++`, read epoch) and producer (`epoch++`, read `sleepers`) form a Dekker pair: all four are `seq_cst`, else
  both may read stale values and the wake-up is lost. Resumed continuations run before fresh work (they free resources).
- `SchedMode::SingleThread` (`--threads 1`, the single-thread deterministic debug mode): no workers; jobs run in
  registration order from a FIFO on the caller, continuations in signal order. Mandatory for physics/netcode repro:
  reproduces ⇒ logic bug; vanishes ⇒ race, diff the edges. `SchedMode::Stress`: seeded perturbation (random victims,
  `yield()` with probability 1/8 around push/pop, waiter lists reversed). Outputs are bit-identical across all modes.

```cpp
// engine/jobs/include/engine/jobs/job_system.h
#pragma once
#include <cstdint>
#include <memory>
#include "engine/jobs/job.h"
#include "engine/platform/expected.h"
namespace engine::jobs {
enum class SchedMode : std::uint8_t { Parallel, SingleThread, Stress };
enum class JobError : std::uint8_t { InvalidArgument, CounterPoolExhausted, WaitInRenderPath, StaleHandle };
struct JobSystemConfig {   // workers 0 ⇒ W formula (§1); deque 2^12 = 4096 jobs per worker
    std::uint32_t workers = 0; std::uint32_t io_threads = 2; SchedMode mode = SchedMode::Parallel;
    std::uint64_t stress_seed = 0; std::uint32_t deque_capacity_log2 = 12;
};
using RangeFn = void (*)(void* ctx, std::uint32_t begin, std::uint32_t end);
class JobSystem {
public:
    virtual ~JobSystem() = default;
    virtual void begin_frame(std::uint32_t frame) noexcept = 0;           // re-arms counter/job pools of this frame
    [[nodiscard]] virtual engine::expected<JobHandle, JobError> schedule(const Job& job) noexcept = 0;
    [[nodiscard]] virtual engine::expected<JobHandle, JobError> schedule_after(JobHandle dep, const Job& job) noexcept = 0;
    [[nodiscard]] virtual engine::expected<JobHandle, JobError>
        parallel_for(std::int64_t count, std::uint32_t grain, RangeFn fn, void* ctx) noexcept = 0;
    [[nodiscard]] virtual engine::expected<void, JobError> wait(JobHandle h) noexcept = 0;   // helps; banned in render path
    [[nodiscard]] virtual bool is_done(JobHandle h) const noexcept = 0;
};
[[nodiscard]] engine::expected<std::unique_ptr<JobSystem>, JobError> create_job_system(const JobSystemConfig& cfg) noexcept;
} // namespace engine::jobs
```

The interface is the cold seam (created once, injected; never a global or ECS singleton); per-job paths are non-virtual.
Coroutines are an alternative task form: `co_await after(handle)` parks a resume job via `schedule_after`; frames come
from a long-lived pool, never the Frame arena.

## 6. Continuations vs fibers

Default (all tiers): continuations + stackless coroutines. Fibers are tier3-only, by ADR, at the Decision-summary threshold:
- Context switch lives in `engine_pal` (`pal::fiber_create/switch/destroy`); benchmark it per target, quote no foreign numbers.
- Finite fiber pool, pre-sized stacks with guard pages; size for the deepest concurrent wait chain; `FATAL_ASSERT` on
  exhaustion (running out of fibers deadlocks; a stack overflow silently corrupts a neighbour).
- A parked fiber holds its stack until resumed and may resume on **any** worker: never assume thread identity or keep raw
  TLS across a wait (resolve per-thread scratch through the scheduler). Annotate switches: Tracy `TracyFiberEnter`/`TracyFiberLeave`; ASAN `__sanitizer_start_switch_fiber`/
  `__sanitizer_finish_switch_fiber`; TSAN `__tsan_create_fiber`/`__tsan_switch_to_fiber`. No annotations ⇒ no fibers.

## 7. The `Wait()` ban in the render path

The render-dispatch thread never calls a blocking `Wait()`: it builds the DAG, submits it, keeps recording command lists;
a result needed first becomes a continuation job. The only sanctioned blocking wait is the frame-boundary sync, where the
main thread runs jobs while it waits.

```cpp
// engine/jobs/include/engine/jobs/render_path.h
#pragma once
#include <atomic>
#include <cstdint>
namespace engine::jobs {
inline thread_local int t_render_hot_path_depth = 0;
inline std::atomic<std::uint64_t> g_wait_in_render_path{0};
struct RenderHotPathScope {   // opened by the render-dispatch thread around pass recording / submission
    RenderHotPathScope() noexcept { ++t_render_hot_path_depth; }
    ~RenderHotPathScope() noexcept { --t_render_hot_path_depth; }
};
[[nodiscard]] inline bool wait_allowed_here() noexcept {   // first statement of wait(): false ⇒ WaitInRenderPath, no block
    if (t_render_hot_path_depth == 0) return true;
    g_wait_in_render_path.fetch_add(1, std::memory_order_relaxed);   // dev frame end: DEV_ASSERT(counter == 0)
    return false;
}
} // namespace engine::jobs
```

## 8. Blocking I/O and GPU waits

- Blocking syscalls (file read, socket, kernel mutex) run on the dedicated I/O pool, never on a worker. A job enqueues
  `IoRequest{file, offset, dst span, Counter* done, result slot}` into `MpmcQueue<IoRequest*, 1024>` and parks its
  continuation with `schedule_after`; the I/O thread does the blocking `pal` read, stores `engine::expected<std::size_t,
  IoError>`, calls `signal(*done)` and pushes released waiters via the injection queue (it owns no deque).
- GPU waits: the GPU-progress thread waits on fences and signals counters; never spin a worker on a fence value.
  DirectStorage / async streaming submit to the I/O pool and signal counters.

## 9. Per-thread allocators and false sharing

- Per-thread allocators: each worker owns a Scratch `LinearAllocator` and a block of 256 `Job`s + 64 `Counter`s carved
  from the Frame arena at `begin_frame` (one CAS per block). Resolve "current worker" at allocation time (migration).
- Pad per-worker mutable state (deque `top`/`bottom`, contended counters, stats) to a full line: **64 B** on x86-64 and
  most arm64, **128 B** on Apple M-series, via `engine::pal::kCacheLineBytes` (M0 `platform.h`, per target arch). Never name
  `std::hardware_destructive_interference_size` in headers (GCC `-Winterference-size` under `-Werror`; GCC reports 256 on
  AArch64). The check below binds only on x86-64 via the pal constant `kArch` (a raw `__x86_64__`/`_M_X64` test outside
  `engine/platform/` fails the layering lint as `platform_ifdef_leak`). Elsewhere a unit test **logs** `cpu_topology().cache_line_bytes`
  against `kCacheLineBytes` and fails only on x86-64 (arm64 values vary by core; record them in `.engine/host-capabilities.json`):

```cpp
// engine/jobs/src/cache_line_check.cpp
#include <atomic>
#include <cstdint>
#include <new>
#include "engine/platform/platform.h"
namespace pal = engine::pal;
template <class T>
struct alignas(pal::kCacheLineBytes) Padded { T value; };
static_assert(sizeof(Padded<std::atomic<std::uint64_t>>) == pal::kCacheLineBytes);
#ifdef __cpp_lib_hardware_interference_size  // library feature macro, not an arch test
static_assert(pal::kArch != pal::Arch::X64 || pal::kCacheLineBytes >= std::hardware_destructive_interference_size,
              "kCacheLineBytes must cover x86-64's destructive interference size");
#endif
```

## 10. Debugging, lock order, TSAN

- Lock-free first; mutexes only on cold paths, ranked to catch lock-order inversions in dev:

```cpp
// engine/jobs/include/engine/jobs/ranked_mutex.h
#pragma once
#include <cstdint>
#include <mutex>
#include "engine/core/assert.h"
namespace engine::jobs {
inline thread_local std::uint32_t t_held_rank = 0;   // ranks: higher = acquired later (IO=10, Asset=20, Log=90)
template <std::uint32_t Rank> requires (Rank > 0)
class RankedMutex {
public:
    void lock() { DEV_ASSERT(t_held_rank < Rank, "lock-order inversion"); m_.lock(); prev_ = t_held_rank; t_held_rank = Rank; }
    void unlock() { t_held_rank = prev_; m_.unlock(); }
private:
    std::mutex m_; std::uint32_t prev_ = 0;   // prev_ is written only by the holder
};
} // namespace engine::jobs
```

- Atomics: default `acquire`/`release`; `memory_order_seq_cst` only where proven (the deque's `bottom`/`top` race);
  comment the happens-before edge beside every non-`seq_cst` pair.
- TSAN is mandatory: every deque/queue/counter test has ctest label `threading` and runs in the `tsan` preset; zero TSAN
  suppressions under `engine/jobs/`; TSAN and ASAN never share a binary (separate presets).
- Dev job-graph dump per frame (`build/jobgraph.json`: jobs, counters, edges) exposes missing edges and accidental
  serialization. `PROFILE_SCOPE` zone per job (Tracy lane per worker); fiber builds emit fiber enter/leave events.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| `Wait()` in the render path | stalls submission, bubbles the GPU | continuation job via `schedule_after` |
| `std::thread` / `std::async` per task | thousands of cycles per spawn, OS scheduling | workers started once + jobs |
| Blocking kernel I/O on a worker | parks a thread the pool counts on | I/O pool + completion counter |
| Non-worker thread pushing to a deque | breaks the owner-only invariant | Vyukov injection queue |
| Standalone `std::atomic_thread_fence` in engine code | TSAN blind spot; GCC `-Wtsan` + `-Werror` | `seq_cst` operations on the atomics |
| Reduction in completion order | non-deterministic float sums | index-addressed slots, ordered reduce |
| Unpadded hot atomics shared across cores | false sharing costs more than the work | `alignas(engine::pal::kCacheLineBytes)` |
| `std::shared_ptr` across jobs | atomic refcount ping-pong | `Handle<Tag>` / payload ownership transfer |

## Fallback ladder

work-stealing + continuations → work-stealing + blocking `Wait()` (never in the render path) → single-thread deterministic scheduler

| Rung | Trigger (3 failed attempts on the same gate) | What is lost |
| --- | --- | --- |
| 0 → 1 | `tsan` reports in counter/waiter logic, or `replay` hash differs between parallel and `--threads 1` | non-blocking joins off the render path; idle workers help-wait instead of running continuations |
| 1 → 2 | `tsan` or `replay` still failing at rung 1 | all parallelism: CPU frame time ≈ sum of job times; `perf` at tier2/3 will likely fail and forces a scope ADR; exhausted ⇒ `blocked`, `co_architect` hands to the human |

## Milestone acceptance

Unit tests (`tests/unit/jobs/`; labels `unit`, `degenerate`, and `threading` for anything with more than one thread):
- `deque_single_thread`: LIFO `pop`, FIFO `steal`, empty ⇒ `nullptr`, `push` at exactly `Capacity` ⇒ false, capacity 1.
  `deque_concurrent` (`threading`): 1 owner + `W` thieves, 1 000 000 jobs, each executed exactly once (per-job counters).
- `mpmc_queue`: capacity 2, pop on empty, push on full; (`threading`) 4 producers × 4 consumers × 250 000 items, each once.
- `counter_waiters`: `arm(c, 0)` ⇒ continuation runs at once; (`threading`) 100 000 races of `add_waiter` vs final `signal`: each once.
- `parallel_for_degenerate`: count 0 and 1; `batch_count` at `INT_MAX`/`UINT32_MAX`; count −1, `UINT32_MAX + 1`, grain 0,
  `nullptr` fn ⇒ `InvalidArgument`.
- `wait_ban`: `wait()` inside `RenderHotPathScope` returns `WaitInRenderPath`, counter +1; outside it helps and returns.
- `io_pool`: missing file ⇒ error delivered through the continuation; the read ran on an I/O thread id ∉ worker ids.
  `stale_handle`: a handle from frame N used in frame N+1 ⇒ `StaleHandle`.
- `ranked_mutex`: rank 10 while holding 20 trips the dev assert (`WILL_FAIL TRUE`). `cache_line`: §9 checks + topology.
- `schedule_modes` (`threading`): a 600-frame sim slice hashes identically (M0 `StateHasher`) in `Parallel`, `SingleThread` and `Stress` with seeds 1..8.

Gates: `configure`, `build`, `unit`, `sanitizers`, `tsan`, `replay` (`--threads 1` run included; hashes equal), `perf`:
p99 frame ≤ `profile.performance.frame_budget_ms` (normally `1000 / target_fps`); `job_overhead_ms` in `build/perf.json` (time to
schedule + complete 10 000 empty jobs) ≤ `0.05 × frame_budget_ms` as a target (0.83 ms at 60 fps); `hot_path_violations == 0`.

## Host cooperation

- `role_bindings["jobs-and-threading"]` names the host role for concurrency work; the builder delegates implementation to
  it as a subagent with this file as the brief and runs `scripts/verify.py` (incl. `tsan`, `replay`) itself.
- Before writing under `engine/jobs/` (and the `engine/platform/` threading seam), load every host path rule whose glob
  matches; stricter wins. Host Definition of Done joins this acceptance; bound performance + qa roles review. No content
  capability roles (no Asset Request Briefs) are requested.

## Sources (verified 2026-12)

- Chase, Lev, "Dynamic Circular Work-Stealing Deque", SPAA 2005 — https://doi.org/10.1145/1073970.1073974
- Lê, Pop, Cohen, Zappa Nardelli, "Correct and Efficient Work-Stealing for Weak Memory Models", PPoPP 2013 — https://doi.org/10.1145/2442516.2442524
- Dmitry Vyukov, bounded MPMC queue — https://www.1024cores.net/home/lock-free-algorithms/queues/bounded-mpmc-queue
- Christian Gyrling, "Parallelizing the Naughty Dog Engine Using Fibers", GDC 2015 — https://www.gdcvault.com/play/1022186/Parallelizing-the-Naughty-Dog-Engine
- Tracy profiler (fiber zones) — https://github.com/wolfpld/tracy ; sanitizer fiber APIs: compiler-rt headers `common_interface_defs.h`, `tsan_interface.h` (probe per toolchain)
- GCC `-Wtsan` / `-Winterference-size` — https://gcc.gnu.org/onlinedocs/gcc/Warning-Options.html (both observed on this host, GCC 13.3); Apple silicon 128 B line (`sysctl hw.cachelinesize`) and QoS-only placement: probe at build time.
