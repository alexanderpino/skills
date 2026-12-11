#ifndef ENGINE_TEMPLATE_JOB_SYSTEM_H
#define ENGINE_TEMPLATE_JOB_SYSTEM_H
// =============================================================================
// job_system.h — work-stealing job system with counter dependencies (blueprint: jobs-and-threading)
//
// COPY TO: engine/jobs/include/engine/jobs/job_system.h (split job.h / ws_deque.h / mpmc_queue.h
//   out when the module grows; keep the memory orders below byte-for-byte).
// INCLUDE AS: #include <engine/jobs/job_system.h>
// TESTS GO TO: tests/unit/jobs/ (labels: unit, threading). The tsan preset must build them with
//   ENGINE_JOBS_FENCE_FREE=1 (see "Two memory-order variants" below).
//
// Design (all tiers): Job = fn pointer + 40 B inline payload (copy data in, never chase pointers);
// dependencies are one-shot atomic Counters, and a JobHandle {counter, frame} IS the dependency
// token; continuations park on a counter's intrusive waiter list (no allocation) and become
// stealable when it reaches zero. Each worker owns a Chase-Lev deque (owner LIFO at the bottom,
// thieves FIFO at the top); other threads submit through a bounded Vyukov MPMC injection queue.
// Jobs and counters live in per-frame pools reset by begin_frame(): no heap after create().
//
// Rules: wait() helps (runs other jobs) and is BANNED in the render path (RenderPathScope makes it
// return JobError::WaitInRenderPath). Blocking file I/O never runs on these workers: use the
// dedicated I/O threads of the jobs blueprint. Reduce parallel results in index order, never in
// completion order (floating-point sums in completion order break the replay gate).
// SchedMode::SingleThread (--threads 1) runs every job on the calling thread in FIFO order,
// continuations in signal order: bit-identical output to Parallel, mandatory for replay repro.
// SchedMode::Stress perturbs scheduling (seeded yields, random victims) to shake out races.
//
// Two memory-order variants of the deque (both correct under the C++ memory model):
//   ENGINE_JOBS_FENCE_FREE=0 (default): Le, Pop, Cohen, Zappa Nardelli, "Correct and Efficient
//     Work-Stealing for Weak Memory Models" (PPoPP 2013): release fence in push, seq_cst fences in
//     pop and steal, relaxed/acquire loads, seq_cst CAS on top.
//   ENGINE_JOBS_FENCE_FREE=1: the same algorithm with the two seq_cst fences replaced by seq_cst
//     operations on top/bottom and release stores of bottom. Use it in the tsan preset: TSAN does
//     not model std::atomic_thread_fence (false reports), and GCC rejects fences under
//     -fsanitize=thread with -Wtsan, which -Werror turns into a build failure.
//
// Padding: per-worker state and counters are padded to kCacheLine to stop false sharing. Order of
// preference: ENGINE_CACHE_LINE_BYTES (set it from engine_pal: 128 on Apple arm64, 64 elsewhere),
// else std::hardware_destructive_interference_size when the library defines it (GCC: pass
// --param destructive-interference-size=64, otherwise -Winterference-size fires under -Werror),
// else 64.
// =============================================================================

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <memory>
#include <new>
#include <thread>
#include <type_traits>
#include <version>

#ifndef ENGINE_TEMPLATE_EXPECTED_SHIM
#define ENGINE_TEMPLATE_EXPECTED_SHIM
#if __has_include(<engine/platform/expected.h>)
#include <engine/platform/expected.h>  // engine repo: always this one
#elif defined(__cpp_lib_expected) && __cpp_lib_expected >= 202211L
#include <expected>
namespace engine {
using std::expected;
using std::unexpected;
}  // namespace engine
#elif __has_include("expected_shim.h")
#include "expected_shim.h"  // stand-alone compile of the skill's template folder only
#else
#error "std::expected unavailable (clang < 19 with libstdc++ 13): build inside the engine repo, which provides <engine/platform/expected.h>"
#endif
#endif  // ENGINE_TEMPLATE_EXPECTED_SHIM

#ifndef ENGINE_JOBS_FENCE_FREE
#define ENGINE_JOBS_FENCE_FREE 0
#endif

namespace engine::jobs {

#if defined(ENGINE_CACHE_LINE_BYTES)
inline constexpr std::size_t kCacheLine = ENGINE_CACHE_LINE_BYTES;
#elif defined(__cpp_lib_hardware_interference_size)
inline constexpr std::size_t kCacheLine = std::hardware_destructive_interference_size;
#else
inline constexpr std::size_t kCacheLine = 64;
#endif
static_assert(std::has_single_bit(kCacheLine) && kCacheLine >= 32, "cache line must be a power of two");

enum class SchedMode : std::uint8_t { Parallel, SingleThread, Stress };
enum class JobError : std::uint8_t {
  InvalidArgument,       // null fn, grain 0, negative or > UINT32_MAX count, null handle
  JobPoolExhausted,      // more jobs this frame than JobSystemConfig::jobs_per_frame
  CounterPoolExhausted,  // more handles this frame than JobSystemConfig::counters_per_frame
  WaitInRenderPath,      // wait() inside a RenderPathScope
  StaleHandle,           // handle from an earlier frame
  InvalidState,          // begin_frame() with jobs in flight; single-thread wait that cannot progress
};

struct Counter;

struct alignas(64) Job {                     // 64 B on every target (one x86 line, half an Apple line)
  void (*fn)(Job& self) = nullptr;           // reads its payload from self.data
  Counter* signal = nullptr;                 // owned by the system: decremented after fn returns
  Job* next_waiter = nullptr;                // owned by the system: intrusive link while parked
  std::byte data[64 - 3 * sizeof(void*)]{};  // 40 B payload on 64-bit targets
};
static_assert(sizeof(Job) == 64 && alignof(Job) == 64 && std::is_trivially_copyable_v<Job>);

template <class T>
concept JobPayload = std::is_trivially_copyable_v<T> && std::is_default_constructible_v<T> &&
                     sizeof(T) <= sizeof(Job::data) && alignof(T) <= alignof(void*);
template <JobPayload T>
void store_payload(Job& j, const T& v) noexcept {
  std::memcpy(j.data, &v, sizeof(T));
}
template <JobPayload T>
[[nodiscard]] T load_payload(const Job& j) noexcept {
  T v{};
  std::memcpy(&v, j.data, sizeof(T));
  return v;
}

inline Job g_closed_sentinel{};
inline Job* const kClosed = &g_closed_sentinel;  // waiter list closed: the counter reached zero

struct alignas(kCacheLine) Counter {  // one-shot per frame: armed once, counts down to 0, closes
  std::atomic<std::int32_t> pending{0};
  std::atomic<Job*> waiters{nullptr};
  std::uint32_t generation = 0;  // frame number: stale-handle detection
};

inline void arm(Counter& c, std::int32_t n, std::uint32_t frame) noexcept {
  c.generation = frame;
  c.pending.store(n, std::memory_order_relaxed);
  c.waiters.store(n == 0 ? kClosed : nullptr, std::memory_order_release);  // n == 0: closed at once
}
// true: parked (the final signal schedules it). false: already closed, the caller schedules `j` now.
[[nodiscard]] inline bool add_waiter(Counter& c, Job* j) noexcept {
  Job* head = c.waiters.load(std::memory_order_acquire);
  do {
    if (head == kClosed) {
      return false;
    }
    j->next_waiter = head;
  } while (!c.waiters.compare_exchange_weak(head, j, std::memory_order_acq_rel, std::memory_order_acquire));
  return true;
}
// Once per finished job. Returns the parked continuations (nullptr-terminated) on the final decrement.
[[nodiscard]] inline Job* signal(Counter& c) noexcept {
  if (c.pending.fetch_sub(1, std::memory_order_acq_rel) != 1) {
    return nullptr;
  }
  return c.waiters.exchange(kClosed, std::memory_order_acq_rel);
}

struct JobHandle {
  Counter* counter = nullptr;
  std::uint32_t generation = 0;
};

[[nodiscard]] constexpr std::uint32_t batch_count(std::uint32_t count, std::uint32_t grain) noexcept {
  return count / grain + (count % grain != 0 ? 1u : 0u);  // grain > 0; no overflow
}
static_assert(batch_count(0, 64) == 0 && batch_count(1, 64) == 1 && batch_count(64, 64) == 1 && batch_count(65, 64) == 2);
static_assert(batch_count(0xFFFFFFFFu, 1) == 0xFFFFFFFFu && batch_count(0xFFFFFFFFu, 0xFFFFFFFFu) == 1);

// ---------------------------------------------------------------------------------------------
// Chase-Lev work-stealing deque. Fixed power-of-two capacity, no resize (full: the caller runs the
// job inline), so there is no buffer-reclamation problem. Signed 64-bit monotonic indices: ABA-safe,
// and bottom - 1 cannot wrap.
// ---------------------------------------------------------------------------------------------
template <std::size_t CapacityLog2>
class WsDeque {
  static_assert(CapacityLog2 >= 1 && CapacityLog2 <= 20);

 public:
  static constexpr std::int64_t kCapacity = std::int64_t{1} << CapacityLog2;
  static constexpr std::int64_t kMask = kCapacity - 1;

  // Owner only. false = full.
  [[nodiscard]] bool push(Job* j) noexcept {
    const std::int64_t b = bottom_.load(std::memory_order_relaxed);
    const std::int64_t t = top_.load(std::memory_order_acquire);
    if (b - t >= kCapacity) {
      return false;
    }
    buffer_[static_cast<std::size_t>(b & kMask)].store(j, std::memory_order_relaxed);
#if ENGINE_JOBS_FENCE_FREE
    bottom_.store(b + 1, std::memory_order_release);
#else
    std::atomic_thread_fence(std::memory_order_release);
    bottom_.store(b + 1, std::memory_order_relaxed);
#endif
    return true;
  }

  // Owner only. LIFO. nullptr = empty or lost the race for the last job.
  [[nodiscard]] Job* pop() noexcept {
    const std::int64_t b = bottom_.load(std::memory_order_relaxed) - 1;
#if ENGINE_JOBS_FENCE_FREE
    bottom_.store(b, std::memory_order_seq_cst);
    std::int64_t t = top_.load(std::memory_order_seq_cst);
#else
    bottom_.store(b, std::memory_order_relaxed);
    std::atomic_thread_fence(std::memory_order_seq_cst);  // store(bottom) -> load(top) must not reorder
    std::int64_t t = top_.load(std::memory_order_relaxed);
#endif
    if (t > b) {  // empty: restore
      bottom_.store(b + 1, kRestoreOrder);
      return nullptr;
    }
    Job* j = buffer_[static_cast<std::size_t>(b & kMask)].load(std::memory_order_relaxed);
    if (t == b) {  // last job: race the thieves for it
      if (!top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst, std::memory_order_relaxed)) {
        j = nullptr;
      }
      bottom_.store(b + 1, kRestoreOrder);
    }
    return j;
  }

  // Any thread. FIFO. nullptr = empty or lost a race (caller retries elsewhere).
  [[nodiscard]] Job* steal() noexcept {
#if ENGINE_JOBS_FENCE_FREE
    std::int64_t t = top_.load(std::memory_order_seq_cst);
    const std::int64_t b = bottom_.load(std::memory_order_seq_cst);
#else
    std::int64_t t = top_.load(std::memory_order_acquire);
    std::atomic_thread_fence(std::memory_order_seq_cst);  // load(top) -> load(bottom) must not reorder
    const std::int64_t b = bottom_.load(std::memory_order_acquire);
#endif
    if (t >= b) {
      return nullptr;
    }
    Job* j = buffer_[static_cast<std::size_t>(t & kMask)].load(std::memory_order_relaxed);
    if (!top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst, std::memory_order_relaxed)) {
      return nullptr;
    }
    return j;
  }

  [[nodiscard]] std::int64_t size_approx() const noexcept {
    return bottom_.load(std::memory_order_relaxed) - top_.load(std::memory_order_relaxed);
  }

 private:
  // Fence variant: relaxed is enough (a later release fence covers it, per [atomics.fences]).
  // Fence-free variant: a thief that reads the restored bottom must still synchronise with the
  // owner, so the restore is a release store.
  static constexpr std::memory_order kRestoreOrder =
      ENGINE_JOBS_FENCE_FREE ? std::memory_order_release : std::memory_order_relaxed;

  alignas(kCacheLine) std::atomic<std::int64_t> top_{0};
  alignas(kCacheLine) std::atomic<std::int64_t> bottom_{0};
  alignas(kCacheLine) std::array<std::atomic<Job*>, static_cast<std::size_t>(kCapacity)> buffer_{};
};

// ---------------------------------------------------------------------------------------------
// Vyukov bounded MPMC queue: cross-thread submission (main thread, I/O completions).
// One CAS per operation, per-cell sequence numbers, no ABA (sequences are monotonic).
// ---------------------------------------------------------------------------------------------
class MpmcQueue {
 public:
  [[nodiscard]] bool init(std::size_t capacity_pow2) noexcept {
    if (!std::has_single_bit(capacity_pow2) || capacity_pow2 < 2) {
      return false;
    }
    cells_.reset(new (std::nothrow) Cell[capacity_pow2]);
    if (!cells_) {
      return false;
    }
    mask_ = capacity_pow2 - 1;
    for (std::size_t i = 0; i < capacity_pow2; ++i) {
      cells_[i].sequence.store(i, std::memory_order_relaxed);
    }
    enqueue_pos_.store(0, std::memory_order_relaxed);
    dequeue_pos_.store(0, std::memory_order_relaxed);
    return true;
  }

  [[nodiscard]] bool try_push(Job* j) noexcept {
    std::size_t pos = enqueue_pos_.load(std::memory_order_relaxed);
    for (;;) {
      Cell& c = cells_[pos & mask_];
      const std::size_t seq = c.sequence.load(std::memory_order_acquire);
      const auto diff = static_cast<std::intptr_t>(seq) - static_cast<std::intptr_t>(pos);
      if (diff == 0) {
        if (enqueue_pos_.compare_exchange_weak(pos, pos + 1, std::memory_order_relaxed)) {
          c.job = j;
          c.sequence.store(pos + 1, std::memory_order_release);
          return true;
        }
      } else if (diff < 0) {
        return false;  // full
      } else {
        pos = enqueue_pos_.load(std::memory_order_relaxed);
      }
    }
  }

  [[nodiscard]] Job* try_pop() noexcept {
    std::size_t pos = dequeue_pos_.load(std::memory_order_relaxed);
    for (;;) {
      Cell& c = cells_[pos & mask_];
      const std::size_t seq = c.sequence.load(std::memory_order_acquire);
      const auto diff = static_cast<std::intptr_t>(seq) - static_cast<std::intptr_t>(pos + 1);
      if (diff == 0) {
        if (dequeue_pos_.compare_exchange_weak(pos, pos + 1, std::memory_order_relaxed)) {
          Job* j = c.job;
          c.sequence.store(pos + mask_ + 1, std::memory_order_release);
          return j;
        }
      } else if (diff < 0) {
        return nullptr;  // empty
      } else {
        pos = dequeue_pos_.load(std::memory_order_relaxed);
      }
    }
  }

 private:
  struct alignas(kCacheLine) Cell {
    std::atomic<std::size_t> sequence{0};
    Job* job = nullptr;
  };
  std::unique_ptr<Cell[]> cells_;
  std::size_t mask_ = 0;
  alignas(kCacheLine) std::atomic<std::size_t> enqueue_pos_{0};
  alignas(kCacheLine) std::atomic<std::size_t> dequeue_pos_{0};
};

// wait() inside this scope fails with WaitInRenderPath (render/submit code must never block).
class RenderPathScope {
 public:
  RenderPathScope() noexcept : previous_(active()) { active() = true; }
  ~RenderPathScope() { active() = previous_; }
  RenderPathScope(const RenderPathScope&) = delete;
  RenderPathScope& operator=(const RenderPathScope&) = delete;
  [[nodiscard]] static bool& active() noexcept {
    thread_local bool in_render_path = false;
    return in_render_path;
  }

 private:
  bool previous_;
};

struct JobSystemConfig {
  std::uint32_t workers = 0;  // 0: hardware_concurrency() - 1 clamped to [1, 63] (in-repo: pal::cpu_topology())
  SchedMode mode = SchedMode::Parallel;
  std::uint64_t stress_seed = 0x9E3779B97F4A7C15ull;
  std::uint32_t jobs_per_frame = 1u << 16;     // pool size; also the single-thread FIFO size
  std::uint32_t counters_per_frame = 1u << 12;
  std::uint32_t injection_capacity = 1u << 12;  // power of two
};

using RangeFn = void (*)(void* ctx, std::uint32_t begin, std::uint32_t end);

class JobSystem {
 public:
  static constexpr std::size_t kDequeLog2 = 12;  // 4096 jobs per worker deque

  // Cold path: allocates every pool once. Thread creation failure terminates (std::thread has no
  // non-throwing constructor); in-repo, spawn through engine_pal and map PalError instead.
  [[nodiscard]] static engine::expected<std::unique_ptr<JobSystem>, JobError> create(const JobSystemConfig& cfg) noexcept {
    if (cfg.jobs_per_frame == 0 || cfg.counters_per_frame == 0 || !std::has_single_bit(cfg.injection_capacity)) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    std::unique_ptr<JobSystem> js(new (std::nothrow) JobSystem(cfg));
    if (!js || !js->allocate_pools()) {
      return engine::unexpected(JobError::JobPoolExhausted);
    }
    js->start_workers();
    return js;
  }

  ~JobSystem() { shutdown(); }
  JobSystem(const JobSystem&) = delete;
  JobSystem& operator=(const JobSystem&) = delete;

  // Main thread, at the frame boundary, with no job in flight and no handle of the old frame held.
  [[nodiscard]] engine::expected<void, JobError> begin_frame(std::uint32_t frame) noexcept {
    if (in_flight_.load(std::memory_order_acquire) != 0) {
      return engine::unexpected(JobError::InvalidState);
    }
    frame_.store(frame, std::memory_order_relaxed);
    job_cursor_.store(0, std::memory_order_relaxed);
    counter_cursor_.store(0, std::memory_order_relaxed);
    fifo_head_ = 0;
    fifo_tail_ = 0;
    return {};
  }

  [[nodiscard]] engine::expected<JobHandle, JobError> schedule(const Job& job) noexcept {
    return schedule_impl(job, JobHandle{});
  }

  // `job` runs after `dep` completed. A closed (finished) dep schedules immediately.
  [[nodiscard]] engine::expected<JobHandle, JobError> schedule_after(JobHandle dep, const Job& job) noexcept {
    if (auto ok = validate(dep); !ok) {
      return engine::unexpected(ok.error());
    }
    return schedule_impl(job, dep);
  }

  // Fork/join: batch_count(count, grain) jobs share one counter. count 0 returns a closed handle.
  [[nodiscard]] engine::expected<JobHandle, JobError> parallel_for(std::int64_t count, std::uint32_t grain, RangeFn fn,
                                                                   void* ctx) noexcept {
    if (fn == nullptr || grain == 0 || count < 0 || count > std::int64_t{std::numeric_limits<std::uint32_t>::max()}) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    const auto n = static_cast<std::uint32_t>(count);
    const std::uint32_t batches = batch_count(n, grain);
    if (batches > static_cast<std::uint32_t>(std::numeric_limits<std::int32_t>::max())) {
      return engine::unexpected(JobError::InvalidArgument);  // Counter::pending is 32-bit signed
    }
    Counter* c = acquire_counter(static_cast<std::int32_t>(batches));
    if (c == nullptr) {
      return engine::unexpected(JobError::CounterPoolExhausted);
    }
    // Reserve every slot before submitting anything: on exhaustion no batch is running, so the
    // caller's ctx is never touched after an error return.
    Job* slots = acquire_jobs(batches);
    if (slots == nullptr && batches != 0) {
      release_continuations(close(*c, batches));
      return engine::unexpected(JobError::JobPoolExhausted);
    }
    for (std::uint32_t i = 0; i < batches; ++i) {
      const std::uint32_t begin = i * grain;
      const std::uint32_t end = n - begin < grain ? n : begin + grain;
      Job& slot = slots[i];
      slot = Job{};
      slot.fn = &run_range;
      slot.signal = c;
      store_payload(slot, RangePayload{fn, ctx, begin, end});
    }
    for (std::uint32_t i = 0; i < batches; ++i) {
      submit(&slots[i]);
    }
    return JobHandle{c, c->generation};
  }

  [[nodiscard]] bool is_done(JobHandle h) const noexcept {
    return h.counter != nullptr && h.counter->pending.load(std::memory_order_acquire) <= 0;
  }

  // Helps until `h` completes. Never in the render path; never across frames.
  [[nodiscard]] engine::expected<void, JobError> wait(JobHandle h) noexcept {
    if (RenderPathScope::active()) {
      return engine::unexpected(JobError::WaitInRenderPath);
    }
    if (auto ok = validate(h); !ok) {
      return engine::unexpected(ok.error());
    }
    while (!is_done(h)) {
      if (!run_one()) {
        if (cfg_.mode == SchedMode::SingleThread) {
          return engine::unexpected(JobError::InvalidState);  // nothing runnable: dependency cycle
        }
        std::this_thread::yield();
      }
    }
    return {};
  }

  // Helps until every job of this frame finished (frame end, shutdown).
  void wait_idle() noexcept {
    while (in_flight_.load(std::memory_order_acquire) != 0) {
      if (!run_one()) {
        std::this_thread::yield();
      }
    }
  }

  void shutdown() noexcept {
    if (stop_.exchange(true, std::memory_order_acq_rel)) {
      return;
    }
    wake_all();
    for (std::uint32_t i = 0; i < worker_count_; ++i) {
      if (workers_[i].thread.joinable()) {
        workers_[i].thread.join();
      }
    }
  }

  [[nodiscard]] std::uint32_t worker_count() const noexcept { return worker_count_; }
  [[nodiscard]] SchedMode mode() const noexcept { return cfg_.mode; }

 private:
  struct RangePayload {
    RangeFn fn;
    void* ctx;
    std::uint32_t begin;
    std::uint32_t end;
  };
  static_assert(JobPayload<RangePayload>);

  struct alignas(kCacheLine) Worker {  // padded: no two workers share a line
    WsDeque<kDequeLog2> deque;
    std::thread thread;
    std::uint64_t rng = 0;
    std::uint32_t index = 0;
  };

  struct ThreadBinding {
    const JobSystem* owner = nullptr;
    Worker* worker = nullptr;
  };
  [[nodiscard]] static ThreadBinding& tls() noexcept {
    thread_local ThreadBinding binding;
    return binding;
  }

  explicit JobSystem(const JobSystemConfig& cfg) noexcept : cfg_(cfg) {}

  [[nodiscard]] bool allocate_pools() noexcept {
    jobs_.reset(new (std::nothrow) Job[cfg_.jobs_per_frame]);
    counters_.reset(new (std::nothrow) Counter[cfg_.counters_per_frame]);
    if (!jobs_ || !counters_ || !injection_.init(cfg_.injection_capacity)) {
      return false;
    }
    if (cfg_.mode == SchedMode::SingleThread) {
      fifo_.reset(new (std::nothrow) Job*[cfg_.jobs_per_frame]);
      return fifo_ != nullptr;
    }
    std::uint32_t w = cfg_.workers;
    if (w == 0) {
      const unsigned hc = std::thread::hardware_concurrency();
      w = std::clamp<std::uint32_t>(hc > 1 ? hc - 1 : 1, 1, 63);
    }
    workers_.reset(new (std::nothrow) Worker[w]);
    if (!workers_) {
      return false;
    }
    worker_count_ = w;
    return true;
  }

  void start_workers() noexcept {
    for (std::uint32_t i = 0; i < worker_count_; ++i) {
      workers_[i].index = i;
      workers_[i].rng = cfg_.stress_seed ^ (0x9E3779B97F4A7C15ull * (i + 1));
      workers_[i].thread = std::thread([this, i] { worker_main(i); });
    }
  }

  [[nodiscard]] engine::expected<void, JobError> validate(JobHandle h) const noexcept {
    if (h.counter == nullptr) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    if (h.generation != frame_.load(std::memory_order_relaxed) || h.counter->generation != h.generation) {
      return engine::unexpected(JobError::StaleHandle);
    }
    return {};
  }

  [[nodiscard]] Counter* acquire_counter(std::int32_t pending) noexcept {
    const std::uint32_t i = counter_cursor_.fetch_add(1, std::memory_order_relaxed);
    if (i >= cfg_.counters_per_frame) {
      return nullptr;
    }
    Counter* c = &counters_[i];
    arm(*c, pending, frame_.load(std::memory_order_relaxed));
    return c;
  }

  // Reserves `count` consecutive slots of this frame's pool and counts them as in flight.
  [[nodiscard]] Job* acquire_jobs(std::uint32_t count) noexcept {
    if (count == 0) {
      return nullptr;
    }
    const std::uint32_t i = job_cursor_.fetch_add(count, std::memory_order_relaxed);
    if (i >= cfg_.jobs_per_frame || count > cfg_.jobs_per_frame - i) {
      job_cursor_.store(cfg_.jobs_per_frame, std::memory_order_relaxed);  // stays exhausted until begin_frame
      return nullptr;
    }
    in_flight_.fetch_add(count, std::memory_order_relaxed);
    return &jobs_[i];
  }

  [[nodiscard]] Job* acquire_job(const Job& j, Counter* c) noexcept {
    Job* slot = acquire_jobs(1);
    if (slot == nullptr) {
      return nullptr;
    }
    *slot = j;
    slot->signal = c;
    slot->next_waiter = nullptr;
    return slot;
  }

  // Signals `c` n times (jobs that will never run) and returns the continuations to release.
  [[nodiscard]] static Job* close(Counter& c, std::uint32_t n) noexcept {
    Job* list = nullptr;
    for (std::uint32_t k = 0; k < n; ++k) {
      if (Job* l = signal(c)) {
        list = l;
      }
    }
    return list;
  }

  [[nodiscard]] engine::expected<JobHandle, JobError> schedule_impl(const Job& job, JobHandle dep) noexcept {
    if (job.fn == nullptr) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    Counter* c = acquire_counter(1);
    if (c == nullptr) {
      return engine::unexpected(JobError::CounterPoolExhausted);
    }
    Job* slot = acquire_job(job, c);
    if (slot == nullptr) {
      release_continuations(close(*c, 1));  // close the counter so its waiters still run
      return engine::unexpected(JobError::JobPoolExhausted);
    }
    if (dep.counter == nullptr || !add_waiter(*dep.counter, slot)) {
      submit(slot);
    }
    return JobHandle{c, c->generation};
  }

  void submit(Job* j) noexcept {
    if (cfg_.mode == SchedMode::SingleThread) {
      fifo_[fifo_tail_++ % cfg_.jobs_per_frame] = j;  // cannot overflow: jobs_per_frame bounds it
      return;
    }
    ThreadBinding& b = tls();
    const bool pushed = (b.owner == this && b.worker != nullptr) ? b.worker->deque.push(j) : injection_.try_push(j);
    if (!pushed) {
      execute(j);  // full: run inline rather than block
      return;
    }
    wake_one();
  }

  static void run_range(Job& self) noexcept {
    const auto p = load_payload<RangePayload>(self);
    p.fn(p.ctx, p.begin, p.end);
  }

  void release_continuations(Job* list) noexcept {
    while (list != nullptr) {
      Job* next = list->next_waiter;
      submit(list);
      list = next;
    }
  }

  void execute(Job* j) noexcept {
    j->fn(*j);
    if (j->signal != nullptr) {
      release_continuations(signal(*j->signal));
    }
    in_flight_.fetch_sub(1, std::memory_order_acq_rel);
  }

  [[nodiscard]] Job* find_work(Worker* self) noexcept {
    if (cfg_.mode == SchedMode::SingleThread) {
      return fifo_head_ != fifo_tail_ ? fifo_[fifo_head_++ % cfg_.jobs_per_frame] : nullptr;
    }
    if (cfg_.mode == SchedMode::Stress && self != nullptr && (next_random(*self) & 7u) == 0) {
      std::this_thread::yield();
    }
    if (self != nullptr) {
      if (Job* j = self->deque.pop()) {
        return j;
      }
    }
    if (Job* j = injection_.try_pop()) {
      return j;
    }
    const std::uint32_t n = worker_count_;
    const std::uint32_t start = self != nullptr ? static_cast<std::uint32_t>(next_random(*self) % n) : 0u;
    for (std::uint32_t k = 0; k < n; ++k) {
      Worker& victim = workers_[(start + k) % n];
      if (&victim == self) {
        continue;
      }
      if (Job* j = victim.deque.steal()) {
        return j;
      }
    }
    return nullptr;
  }

  [[nodiscard]] bool run_one() noexcept {
    ThreadBinding& b = tls();
    Job* j = find_work(b.owner == this ? b.worker : nullptr);
    if (j == nullptr) {
      return false;
    }
    execute(j);
    return true;
  }

  [[nodiscard]] static std::uint64_t next_random(Worker& w) noexcept {  // xorshift64
    w.rng ^= w.rng << 13;
    w.rng ^= w.rng >> 7;
    w.rng ^= w.rng << 17;
    return w.rng;
  }

  void worker_main(std::uint32_t index) noexcept {
    tls() = ThreadBinding{this, &workers_[index]};
    while (!stop_.load(std::memory_order_acquire)) {
      if (run_one()) {
        continue;
      }
      // Sleep protocol (no lost wake-up): announce, read the epoch, re-check, then wait on it.
      sleepers_.fetch_add(1, std::memory_order_seq_cst);
      const std::uint32_t epoch = epoch_.load(std::memory_order_seq_cst);
      Job* j = find_work(&workers_[index]);
      if (j != nullptr) {
        sleepers_.fetch_sub(1, std::memory_order_seq_cst);
        execute(j);
        continue;
      }
      if (!stop_.load(std::memory_order_acquire)) {
        epoch_.wait(epoch, std::memory_order_seq_cst);
      }
      sleepers_.fetch_sub(1, std::memory_order_seq_cst);
    }
    tls() = ThreadBinding{};
  }

  void wake_one() noexcept {
    epoch_.fetch_add(1, std::memory_order_seq_cst);
    if (sleepers_.load(std::memory_order_seq_cst) > 0) {
      epoch_.notify_one();
    }
  }
  void wake_all() noexcept {
    epoch_.fetch_add(1, std::memory_order_seq_cst);
    epoch_.notify_all();
  }

  JobSystemConfig cfg_;
  std::unique_ptr<Job[]> jobs_;
  std::unique_ptr<Counter[]> counters_;
  std::unique_ptr<Worker[]> workers_;
  std::unique_ptr<Job*[]> fifo_;  // single-thread mode only
  std::uint32_t fifo_head_ = 0;
  std::uint32_t fifo_tail_ = 0;
  std::uint32_t worker_count_ = 0;
  MpmcQueue injection_;
  alignas(kCacheLine) std::atomic<std::uint32_t> job_cursor_{0};
  alignas(kCacheLine) std::atomic<std::uint32_t> counter_cursor_{0};
  alignas(kCacheLine) std::atomic<std::int64_t> in_flight_{0};
  alignas(kCacheLine) std::atomic<std::uint32_t> epoch_{0};
  alignas(kCacheLine) std::atomic<std::uint32_t> sleepers_{0};
  std::atomic<std::uint32_t> frame_{0};
  std::atomic<bool> stop_{false};
};

}  // namespace engine::jobs

#endif  // ENGINE_TEMPLATE_JOB_SYSTEM_H
