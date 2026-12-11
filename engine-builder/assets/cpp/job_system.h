// =============================================================================
// job_system.h — the implementation behind the jobs blueprint's JobSystem interface
// (blueprint: jobs-and-threading §2–§9)
//
// COPY TO: engine/jobs/src/job_system.cpp
//   This asset is a translation unit (it defines create_job_system); it keeps a .h name only so the
//   skill's asset list stays stable. It IMPLEMENTS the blueprint headers and never redeclares them:
//   write engine/jobs/include/engine/jobs/{job.h, ws_deque.h, mpmc_queue.h, job_system.h,
//   render_path.h} verbatim from jobs-and-threading.md first (Job, Counter, kClosed, JobHandle,
//   arm/add_waiter/signal, batch_count, WorkStealingDeque, MpmcQueue, JobSystem, JobSystemConfig,
//   JobError, SchedMode, RangeFn, RenderHotPathScope, wait_allowed_here live there, nowhere else).
//   engine/jobs/ compiles into engine_core (rank 1): register it with {"module_ranks": {"jobs": 1}}
//   in .engine/layering.json (never edit layering_lint.py) and add the .cpp to engine_core's source
//   list in the same commit. No include guard on purpose: nothing may #include this file.
// TESTS GO TO: tests/unit/jobs/ (labels unit, degenerate; threading for anything multi-threaded).
//   The tsan preset builds exactly this code: there is one memory-order variant and it has no
//   standalone fence (the blueprint bans them: TSAN does not model fences and GCC -Wtsan breaks
//   -Werror); store->load ordering comes from seq_cst operations in ws_deque.h. Padding uses
//   engine::pal::kCacheLineBytes (M0 platform.h), never the standard library's interference-size
//   constant (GCC -Winterference-size under -Werror).
//
// Design: one Chase-Lev deque per worker (owner LIFO, thieves FIFO), a Vyukov MPMC injection queue
// for every non-worker thread (main, I/O, GPU progress), one-shot Counters as dependency tokens,
// continuations parked on the counter's intrusive waiter list (no allocation). Jobs and counters
// come from per-frame pools that begin_frame() re-arms: no heap after create_job_system().
// In-repo the pools are carved from the FrameArena (core-memory §4); here they are allocated once
// at creation (cold path) so the TU has no dependency beyond M0 and the jobs headers.
// =============================================================================

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <new>
#include <thread>

#include <engine/core/assert.h>
#include <engine/core/profile.h>
#include <engine/platform/platform.h>

#include "engine/jobs/job.h"
#include "engine/jobs/job_system.h"
#include "engine/jobs/mpmc_queue.h"
#include "engine/jobs/render_path.h"
#include "engine/jobs/ws_deque.h"

namespace engine::jobs {
namespace {

// Per-frame pool sizes. Exhausting either pool returns JobError::CounterPoolExhausted (the
// blueprint's one pool-exhaustion code); raise the constant, never grow at runtime.
constexpr std::uint32_t kJobsPerFrame = 1u << 16;
constexpr std::uint32_t kCountersPerFrame = 1u << 12;
constexpr std::size_t kInjectionCapacity = std::size_t{1} << 12;
constexpr std::uint32_t kMaxWorkers = 63;
constexpr std::uint32_t kMaxIoThreads = 4;
constexpr std::uint32_t kMinDequeLog2 = 8;
constexpr std::uint32_t kMaxDequeLog2 = 16;

struct RangePayload {
  RangeFn fn;
  void* ctx;
  std::uint32_t begin;
  std::uint32_t end;
};
static_assert(JobPayload<RangePayload>);

void run_range(Job& self) noexcept {
  const auto p = load_payload<RangePayload>(self);
  p.fn(p.ctx, p.begin, p.end);
}

// W = clamp(physical_cores - 1 - rt, 1, 63) (§1). Until engine_pal grows cpu_topology(), the
// logical count is the only portable input; replace it there, never on consoles.
[[nodiscard]] std::uint32_t default_worker_count() noexcept {
  const unsigned hc = std::thread::hardware_concurrency();
  return std::clamp<std::uint32_t>(hc > 1u ? hc - 1u : 1u, 1u, kMaxWorkers);
}

[[nodiscard]] std::uint64_t xorshift64(std::uint64_t& s) noexcept {
  s ^= s << 13;
  s ^= s >> 7;
  s ^= s << 17;
  return s;
}

template <std::size_t DequeCapacity>
class WorkStealingJobSystem final : public JobSystem {
 public:
  explicit WorkStealingJobSystem(const JobSystemConfig& cfg) noexcept : cfg_(cfg) {}
  ~WorkStealingJobSystem() override { shutdown(); }
  WorkStealingJobSystem(const WorkStealingJobSystem&) = delete;
  WorkStealingJobSystem& operator=(const WorkStealingJobSystem&) = delete;
  WorkStealingJobSystem(WorkStealingJobSystem&&) = delete;
  WorkStealingJobSystem& operator=(WorkStealingJobSystem&&) = delete;

  // Cold path, once. false = out of memory. std::thread has no non-throwing constructor, so a
  // failed spawn terminates; in-repo spawn through engine_pal and map PalError instead.
  [[nodiscard]] bool start() noexcept {
    jobs_.reset(new (std::nothrow) Job[kJobsPerFrame]);
    counters_.reset(new (std::nothrow) Counter[kCountersPerFrame]);
    if (!jobs_ || !counters_) {
      return false;
    }
    if (cfg_.mode == SchedMode::SingleThread) {
      fifo_.reset(new (std::nothrow) Job*[kJobsPerFrame]);
      return fifo_ != nullptr;
    }
    const std::uint32_t w = cfg_.workers == 0 ? default_worker_count() : cfg_.workers;
    workers_.reset(new (std::nothrow) Worker[w]);
    if (!workers_) {
      return false;
    }
    worker_count_ = w;
    for (std::uint32_t i = 0; i < w; ++i) {
      workers_[i].rng = (cfg_.stress_seed ^ (0x9E3779B97F4A7C15ull * (i + 1u))) | 1u;  // never 0
      workers_[i].thread = std::thread([this, i] { worker_main(i); });
    }
    return true;
  }

  // Frame boundary (main thread): helps until every job of the previous frame finished, then
  // re-arms both pools. Handles of the previous frame become StaleHandle.
  void begin_frame(std::uint32_t frame) noexcept override {
    help_until_idle();
    frame_.store(frame, std::memory_order_relaxed);
    job_cursor_.store(0, std::memory_order_relaxed);
    counter_cursor_.store(0, std::memory_order_relaxed);
    fifo_head_ = 0;
    fifo_tail_ = 0;
  }

  [[nodiscard]] engine::expected<JobHandle, JobError> schedule(const Job& job) noexcept override {
    return schedule_impl(job, nullptr);
  }

  [[nodiscard]] engine::expected<JobHandle, JobError> schedule_after(JobHandle dep, const Job& job) noexcept override {
    if (const auto ok = validate(dep); !ok) {
      return engine::unexpected(ok.error());
    }
    return schedule_impl(job, dep.counter);
  }

  [[nodiscard]] engine::expected<JobHandle, JobError> parallel_for(std::int64_t count, std::uint32_t grain, RangeFn fn,
                                                                   void* ctx) noexcept override {
    if (fn == nullptr || grain == 0 || count < 0 || count > std::int64_t{std::numeric_limits<std::uint32_t>::max()}) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    const auto n = static_cast<std::uint32_t>(count);
    const std::uint32_t batches = batch_count(n, grain);
    if (batches > static_cast<std::uint32_t>(std::numeric_limits<std::int32_t>::max())) {
      return engine::unexpected(JobError::InvalidArgument);  // Counter::pending is int32
    }
    Counter* c = acquire_counter(static_cast<std::int32_t>(batches));  // 0 batches: closed at once
    if (c == nullptr) {
      return engine::unexpected(JobError::CounterPoolExhausted);
    }
    Job* slots = acquire_jobs(batches);
    if (batches != 0 && slots == nullptr) {
      for (std::uint32_t k = 0; k < batches; ++k) {
        static_cast<void>(signal(*c));  // close the counter; nobody holds it yet
      }
      return engine::unexpected(JobError::CounterPoolExhausted);
    }
    // Every slot is reserved before any batch runs: on error, ctx is never touched.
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

  [[nodiscard]] engine::expected<void, JobError> wait(JobHandle h) noexcept override {
    if (!wait_allowed_here()) {
      return engine::unexpected(JobError::WaitInRenderPath);  // counted by render_path.h
    }
    if (const auto ok = validate(h); !ok) {
      return engine::unexpected(ok.error());
    }
    while (h.counter->pending.load(std::memory_order_acquire) > 0) {
      if (!run_one()) {
        // SingleThread: an empty FIFO with an open counter cannot happen (every dependency is an
        // earlier handle of this frame), so reaching it means pool corruption.
        FATAL_ASSERT(cfg_.mode != SchedMode::SingleThread, "jobs: single-thread wait cannot progress");
        std::this_thread::yield();
      }
    }
    return {};
  }

  [[nodiscard]] bool is_done(JobHandle h) const noexcept override {
    return h.counter != nullptr && h.generation == frame_.load(std::memory_order_relaxed) &&
           h.counter->generation == h.generation && h.counter->pending.load(std::memory_order_acquire) <= 0;
  }

 private:
  struct alignas(engine::pal::kCacheLineBytes) Worker {  // padded: no two workers share a line
    WorkStealingDeque<DequeCapacity> deque;
    std::thread thread;
    std::uint64_t rng = 1;
  };

  struct Binding {
    const WorkStealingJobSystem* owner = nullptr;
    Worker* worker = nullptr;
  };
  [[nodiscard]] static Binding& tls() noexcept {
    thread_local Binding binding;
    return binding;
  }
  [[nodiscard]] Worker* current_worker() const noexcept {
    const Binding& b = tls();
    return b.owner == this ? b.worker : nullptr;
  }

  [[nodiscard]] engine::expected<void, JobError> validate(JobHandle h) const noexcept {
    if (h.counter == nullptr) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    if (h.generation != frame_.load(std::memory_order_relaxed) || h.counter->generation != h.generation) {
      return engine::unexpected(JobError::StaleHandle);  // a JobHandle never crosses a frame
    }
    return {};
  }

  [[nodiscard]] Counter* acquire_counter(std::int32_t pending) noexcept {
    const std::uint32_t i = counter_cursor_.fetch_add(1, std::memory_order_relaxed);
    if (i >= kCountersPerFrame) {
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
    if (i >= kJobsPerFrame || count > kJobsPerFrame - i) {
      job_cursor_.store(kJobsPerFrame, std::memory_order_relaxed);  // stays exhausted until begin_frame
      return nullptr;
    }
    in_flight_.fetch_add(count, std::memory_order_relaxed);
    return &jobs_[i];
  }

  [[nodiscard]] engine::expected<JobHandle, JobError> schedule_impl(const Job& job, Counter* dep) noexcept {
    if (job.fn == nullptr) {
      return engine::unexpected(JobError::InvalidArgument);
    }
    Counter* c = acquire_counter(1);
    if (c == nullptr) {
      return engine::unexpected(JobError::CounterPoolExhausted);
    }
    Job* slot = acquire_jobs(1);
    if (slot == nullptr) {
      static_cast<void>(signal(*c));  // close it: no waiter can exist yet
      return engine::unexpected(JobError::CounterPoolExhausted);
    }
    *slot = job;
    slot->signal = c;
    slot->next_waiter = nullptr;
    if (dep == nullptr || !add_waiter(*dep, slot)) {
      submit(slot);  // no dependency, or it already closed
    }
    return JobHandle{c, c->generation};
  }

  void submit(Job* j) noexcept {
    if (cfg_.mode == SchedMode::SingleThread) {
      fifo_[fifo_tail_++] = j;  // fifo_tail_ < kJobsPerFrame: every queued job owns a pool slot
      return;
    }
    Worker* self = current_worker();
    maybe_yield(self);
    const bool queued = self != nullptr ? self->deque.push(j) : injection_.try_push(j);
    if (!queued) {
      execute(j);  // full: run inline rather than block
      return;
    }
    // Producer half of the sleep Dekker pair (§5): all four operations are seq_cst.
    work_epoch_.fetch_add(1, std::memory_order_seq_cst);
    if (sleepers_.load(std::memory_order_seq_cst) > 0) {
      work_epoch_.notify_one();
    }
  }

  void release(Job* list) noexcept {
    if (cfg_.mode == SchedMode::Stress) {  // waiter lists reversed: order must not matter
      Job* reversed = nullptr;
      while (list != nullptr) {
        Job* next = list->next_waiter;
        list->next_waiter = reversed;
        reversed = list;
        list = next;
      }
      list = reversed;
    }
    while (list != nullptr) {
      Job* next = list->next_waiter;
      submit(list);
      list = next;
    }
  }

  void execute(Job* j) noexcept {
    {
      PROFILE_SCOPE("job");
      j->fn(*j);
    }
    if (j->signal != nullptr) {
      release(signal(*j->signal));  // resumed continuations are queued before fresh work is found
    }
    in_flight_.fetch_sub(1, std::memory_order_acq_rel);
  }

  void maybe_yield(Worker* self) noexcept {
    if (cfg_.mode == SchedMode::Stress && self != nullptr && (xorshift64(self->rng) & 7u) == 0u) {
      std::this_thread::yield();  // seeded perturbation, probability 1/8 around push/pop
    }
  }

  [[nodiscard]] Job* find_work(Worker* self) noexcept {
    if (cfg_.mode == SchedMode::SingleThread) {
      return fifo_head_ != fifo_tail_ ? fifo_[fifo_head_++] : nullptr;
    }
    maybe_yield(self);
    if (self != nullptr) {
      if (Job* j = self->deque.pop()) {
        return j;
      }
    }
    Job* injected = nullptr;
    if (injection_.try_pop(injected)) {
      return injected;
    }
    const std::uint32_t n = worker_count_;
    const std::uint32_t start = self != nullptr ? static_cast<std::uint32_t>(xorshift64(self->rng) % n) : 0u;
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
    Job* j = find_work(current_worker());
    if (j == nullptr) {
      return false;
    }
    execute(j);
    return true;
  }

  void help_until_idle() noexcept {
    while (in_flight_.load(std::memory_order_acquire) != 0) {
      if (!run_one()) {
        std::this_thread::yield();
      }
    }
  }

  void worker_main(std::uint32_t index) noexcept {
    Worker* self = &workers_[index];
    tls() = Binding{this, self};
    while (!stop_.load(std::memory_order_acquire)) {
      if (run_one()) {
        continue;
      }
      // Sleeper half of the Dekker pair: announce, read the epoch, re-check every source, wait.
      sleepers_.fetch_add(1, std::memory_order_seq_cst);
      const std::uint32_t observed = work_epoch_.load(std::memory_order_seq_cst);
      if (Job* j = find_work(self)) {
        sleepers_.fetch_sub(1, std::memory_order_seq_cst);
        execute(j);
        continue;
      }
      if (!stop_.load(std::memory_order_acquire)) {
        work_epoch_.wait(observed, std::memory_order_seq_cst);
      }
      sleepers_.fetch_sub(1, std::memory_order_seq_cst);
    }
    tls() = Binding{};
  }

  void shutdown() noexcept {
    if (workers_ == nullptr || stop_.exchange(true, std::memory_order_acq_rel)) {
      return;
    }
    help_until_idle();
    work_epoch_.fetch_add(1, std::memory_order_seq_cst);
    work_epoch_.notify_all();
    for (std::uint32_t i = 0; i < worker_count_; ++i) {
      if (workers_[i].thread.joinable()) {
        workers_[i].thread.join();
      }
    }
  }

  JobSystemConfig cfg_;
  std::unique_ptr<Job[]> jobs_;
  std::unique_ptr<Counter[]> counters_;
  std::unique_ptr<Worker[]> workers_;
  std::unique_ptr<Job*[]> fifo_;  // SingleThread only: registration-order FIFO on the caller
  std::uint32_t fifo_head_ = 0;
  std::uint32_t fifo_tail_ = 0;
  std::uint32_t worker_count_ = 0;
  MpmcQueue<Job*, kInjectionCapacity> injection_;
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint32_t> job_cursor_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint32_t> counter_cursor_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::int64_t> in_flight_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint32_t> work_epoch_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint32_t> sleepers_{0};
  std::atomic<std::uint32_t> frame_{0};
  std::atomic<bool> stop_{false};
};

template <std::size_t DequeCapacity>
[[nodiscard]] engine::expected<std::unique_ptr<JobSystem>, JobError> make_system(const JobSystemConfig& cfg) noexcept {
  std::unique_ptr<WorkStealingJobSystem<DequeCapacity>> js(new (std::nothrow) WorkStealingJobSystem<DequeCapacity>(cfg));
  if (!js || !js->start()) {
    return engine::unexpected(JobError::CounterPoolExhausted);  // pool allocation failed
  }
  return std::unique_ptr<JobSystem>(std::move(js));
}

template <std::uint32_t Log2>
[[nodiscard]] engine::expected<std::unique_ptr<JobSystem>, JobError> make_for_log2(const JobSystemConfig& cfg) noexcept {
  if constexpr (Log2 > kMaxDequeLog2) {
    static_cast<void>(cfg);
    return engine::unexpected(JobError::InvalidArgument);
  } else {
    if (cfg.deque_capacity_log2 == Log2) {
      return make_system<std::size_t{1} << Log2>(cfg);
    }
    return make_for_log2<Log2 + 1>(cfg);
  }
}

}  // namespace

// Cold seam, called once at boot; the result is injected, never a global (§5).
engine::expected<std::unique_ptr<JobSystem>, JobError> create_job_system(const JobSystemConfig& cfg) noexcept {
  if (cfg.workers > kMaxWorkers || cfg.io_threads > kMaxIoThreads || cfg.deque_capacity_log2 < kMinDequeLog2 ||
      cfg.deque_capacity_log2 > kMaxDequeLog2) {
    return engine::unexpected(JobError::InvalidArgument);
  }
  // io_threads sizes the blocking-I/O pool of §8 (engine/jobs/src/io_pool.cpp); it is validated
  // here and owned there, because workers never run blocking I/O.
  return make_for_log2<kMinDequeLog2>(cfg);
}

}  // namespace engine::jobs
