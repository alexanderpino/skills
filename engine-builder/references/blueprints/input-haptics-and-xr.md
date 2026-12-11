# Input, Haptics and XR — Blueprint

> **Load when** a milestone lists `input-haptics-and-xr`: rebinding, buffered fighting/action input,
> gamepad haptics, input-latency budgets, or `xr_mode != none`. Gates: `unit`, `replay`, `xr_stereo`, `perf`.
> **Module paths** `engine/input/`, `engine/xr/` · **Tiers** tier1_indie (flat input + SDL3 haptics);
> tier2_aa / tier3_aaa (adds OpenXR 1.1) · **Prerequisite blueprints** `core-memory-and-cpp23`,
> `math-physics-and-determinism` (fixed tick, FP rules), `rendering-2d-and-3d` (Forward+),
> `hal-rhi-and-shaders` (multiview / VRS capability bits).

Builds on M0: `InputSnapshot`, `ContextStack`, `Pose6DoF` (`engine/input`), `IXRBackend`, `NullXRBackend`
(`engine/xr`), `FixedTimestep`, `extract()` (`engine/sim`), `MockClock`, `PROFILE_SCOPE`. Keep M0 member names;
extend, never re-define. The semantics below are normative.

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| tier1_indie flat | SDL3 3.4.x events → `EventQueue` → action map → one `InputSnapshot` per tick; `SDL_RumbleGamepad` | raw OS input API only when measured `device_event → tick` p99 > 1000 / `sim_tick_hz` with SDL3 | same pipeline, events pumped once per frame |
| tier2_aa / tier3_aaa flat | same + dedicated input thread for ≥ 1 kHz mice | input thread when `report_hz × frame_budget_ms / 1000` > queue capacity / 4 | main-thread pump, capacity doubled |
| `2d_rollback_fighter` | per-tick `InputHistory` (64 ticks) + priority command table + SOCD cleaning, inside rollback state | — (always for motion inputs) | button-only commands (no motion parsing) |
| `pcvr_openxr` | OpenXR 1.1, Forward+ MSAA 4×, multiview, D3D12 or Vulkan swapchain | `PRIMARY_STEREO_WITH_FOVEATED_INSET` when enumerated AND GPU time > 0.8 × 1000 / display_hz | OpenXR 1.0 core subset |
| `standalone_mobile_openxr` | OpenXR 1.1 on Vulkan, Forward+ MSAA 4× in ONE render pass (TBDR), multiview, fixed foveation | eye-tracked foveation when the runtime exposes it AND GPU time > 0.8 × 1000 / display_hz | OpenXR 1.0 core, foveation off |
| `hybrid_flat_and_vr` | one sim; backend chosen at start (`--xr none`, `null` or `openxr`); flat paces on the swapchain, XR on `xrWaitFrame` | — | flat only |

## 1. Input pipeline and latency

Measure latency from the device event timestamp, not from `BeginFrame`:

```text
device/OS timestamp -> input event queue -> just-in-time tick snapshot -> authoritative simulation tick
  -> render extraction and command recording -> GPU execution -> present queue -> display scanout
```

- Poll or receive device events continuously into a timestamped queue. **Sample just in time:** wait for the
  reusable frame slot and perform pacing first (fence wait, swapchain throttle, `xrWaitFrame`), then build the
  `InputSnapshot` immediately before each simulation tick begins. Sampling at the top of the frame — before a
  fence wait, swapchain throttle, or job join — ages input while the CPU is blocked and adds latency without
  improving determinism.
- Catch-up ticks consume events through their own historical cutoff; never apply one newly sampled state
  retroactively to every missed tick. Each snapshot is immutable and belongs to exactly one tick.
- Keep camera/view late-latching separate from authoritative gameplay input: VR head pose or a local camera
  transform may be refreshed near command submission; gameplay state changes still enter through a tick boundary.
- `FRAMES_IN_FLIGHT` controls resource reuse; the **maximum queued frame latency** controls responsiveness.
  Latency mode: at most one completed frame waiting for presentation where the platform permits. Throughput
  mode: two only when captures show the extra depth prevents starvation. Never queue a third completed frame
  because three resource sets exist: each extra queued frame costs ≈ one refresh interval = 1000 / refresh_hz ms
  (16.67 ms at 60 Hz, 8.33 ms at 120 Hz).
- Instrument separately: `device_event -> tick`, `tick -> submit`, `submit -> GPU start`, `GPU end -> present`,
  `present -> scanout`. Frame-time spikes with flat `gpu_busy_time` ⇒ CPU or present stall. Stable frame time
  but delayed feel ⇒ inspect event age at tick start and real present-queue depth before cutting buffering.
- **One clock:** event timestamps and tick cutoffs share the PAL clock (SDL3 stamps `SDL_Event::common.timestamp`
  in ns on the `SDL_GetTicksNS()` timeline); tests use `MockClock`. The producer clamps a timestamp that goes
  backwards to the previous one. XR times convert via `XR_KHR_convert_timespec_time` (Linux/Android) or
  `XR_KHR_win32_convert_performance_counter_time` (Windows); `NullXRBackend` uses identity.

```cpp
// engine/input/include/engine/input/event_queue.h
#pragma once
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <type_traits>
#include "engine/platform/platform.h"   // engine::pal::kCacheLineBytes

namespace engine::input {
enum class DeviceKind : std::uint8_t { Keyboard, Mouse, Gamepad, XRController, Touch, Script };

struct RawEvent {                  // one physical control change, stamped by the producer
  std::uint64_t timestamp_ns;      // PAL clock domain, monotonic per queue
  std::uint32_t control;           // (DeviceKind << 24) | device-local code
  float value;                     // digital 0/1, analog [-1, 1]
  std::uint8_t device;             // device slot 0..15
  DeviceKind kind;
  std::uint8_t player;
  std::uint8_t flags;              // bit0 = synthetic (input script / conformance automation)
  std::uint32_t reserved;          // explicit padding, always 0
};
static_assert(sizeof(RawEvent) == 24 && alignof(RawEvent) == 8);
static_assert(std::is_trivially_copyable_v<RawEvent>);

template <std::size_t N>  // single producer (pump / input thread) -> single consumer (sim thread)
class EventQueue {
  static_assert(N >= 2 && (N & (N - 1)) == 0, "capacity must be a power of two");
 public:
  bool push(const RawEvent& e) noexcept {
    const std::uint64_t h = head_.load(std::memory_order_relaxed);
    if (h - tail_.load(std::memory_order_acquire) == N) {   // full: drop newest, count it (perf json)
      dropped_.fetch_add(1, std::memory_order_relaxed);
      return false;
    }
    buf_[h & (N - 1)] = e;
    head_.store(h + 1, std::memory_order_release);
    return true;
  }
  const RawEvent* peek() const noexcept {
    const std::uint64_t t = tail_.load(std::memory_order_relaxed);
    return t == head_.load(std::memory_order_acquire) ? nullptr : &buf_[t & (N - 1)];
  }
  void pop() noexcept { tail_.store(tail_.load(std::memory_order_relaxed) + 1, std::memory_order_release); }
  std::uint64_t dropped() const noexcept { return dropped_.load(std::memory_order_relaxed); }

 private:
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint64_t> head_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint64_t> tail_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::uint64_t> dropped_{0};
  std::array<RawEvent, N> buf_{};
};
}  // namespace engine::input
```

SDL3 source (`engine/input/src/sdl_input_source.cpp`): `SDL_EVENT_KEY_DOWN/UP` → `scancode`, value `down`,
skip `repeat`; `SDL_EVENT_GAMEPAD_BUTTON_DOWN/UP` → `button`; `SDL_EVENT_GAMEPAD_AXIS_MOTION` → value
`clamp(value / 32767.0f, -1, 1)`; `SDL_EVENT_MOUSE_MOTION` → relative deltas accumulate into a per-tick axis.
Device slot from `which` via a stable instance-id → slot table; hot-plug events become `RawEvent`s too.

## 2. Actions, context stack, rebinding

```cpp
// engine/input/include/engine/input/input_mapper.h — extends the M0 InputSnapshot to this shape
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <span>
#include "engine/input/event_queue.h"
#include "engine/input/pose.h"         // M0 header declaring Pose6DoF

namespace engine::input {
inline constexpr std::size_t kMaxActions = 64;
inline constexpr std::size_t kMaxPlayers = 4;

struct ActionState {
  float x = 0.0f, y = 0.0f;         // scalar value in x, 2D axis in (x, y)
  std::uint8_t down = 0, pressed = 0, released = 0, reserved = 0;   // edges counted inside one tick
};
static_assert(sizeof(ActionState) == 12);

struct InputSnapshot {               // immutable after build; field order is part of the replay hash
  std::uint64_t tick = 0;
  std::uint64_t cutoff_ns = 0;
  std::array<std::array<ActionState, kMaxActions>, kMaxPlayers> actions{};
  std::array<Pose6DoF, 3> poses{};   // head, left grip, right grip located at cutoff (XR); identity when flat
  std::uint32_t pose_valid_mask = 0;
  std::uint32_t reserved = 0;
};
static_assert(std::is_trivially_copyable_v<InputSnapshot>);

struct Binding {
  std::uint32_t control;
  std::uint16_t action;
  std::uint8_t component;            // 0 = x, 1 = y
  std::uint8_t context;              // ContextStack id
  float scale;                       // sign = inversion, magnitude = sensitivity
  float deadzone;                    // |v| < deadzone -> 0; |v| == deadzone is live
  bool consume;                      // stop lower contexts from seeing this control
};

class InputMapper {
 public:
  explicit InputMapper(std::span<const Binding> bindings) noexcept : bindings_(bindings) {}

  template <std::size_t N>
  InputSnapshot consume_through(EventQueue<N>& q, std::uint64_t tick, std::uint64_t cutoff_ns,
                                std::span<const std::uint8_t> contexts_top_first,
                                const InputSnapshot& prev) const noexcept {
    InputSnapshot s = prev;          // held state carries over; edges reset
    s.tick = tick;
    s.cutoff_ns = cutoff_ns;
    for (auto& player : s.actions)
      for (ActionState& a : player) a.pressed = a.released = 0;
    while (const RawEvent* e = q.peek()) {
      if (e->timestamp_ns > cutoff_ns) break;            // belongs to a later tick
      apply(*e, contexts_top_first, s);
      q.pop();
    }
    return s;
  }

 private:
  void apply(const RawEvent& e, std::span<const std::uint8_t> ctx, InputSnapshot& s) const noexcept {
    if (e.player >= kMaxPlayers) return;
    const float v = std::isfinite(e.value) ? std::clamp(e.value, -1.0f, 1.0f) : 0.0f;   // NaN -> released
    for (const std::uint8_t c : ctx) {
      bool matched = false, consume = false;
      for (const Binding& b : bindings_) {
        if (b.context != c || b.control != e.control || b.action >= kMaxActions) continue;
        matched = true;
        consume = consume || b.consume;
        ActionState& a = s.actions[e.player][b.action];
        const float scaled = std::fabs(v) < b.deadzone ? 0.0f : v * b.scale;
        (b.component == 0 ? a.x : a.y) = scaled;
        const std::uint8_t now_down = (a.x != 0.0f || a.y != 0.0f) ? 1 : 0;
        if (now_down && !a.down && a.pressed < 255) ++a.pressed;
        if (!now_down && a.down && a.released < 255) ++a.released;
        a.down = now_down;
      }
      if (matched && consume) return;
    }
  }
  std::span<const Binding> bindings_;
};
}  // namespace engine::input
```

- Resolution walks `ContextStack` top-first; the first context with a consuming binding stops propagation
  (modal menu over gameplay). An empty stack routes nothing.
- Rebinding is data (`game/data/input_bindings.json`; user overrides in the PAL user-data dir), applied
  between ticks only. Reject a binding whose control is already bound in the same context; reserved actions
  (pause/system menu) are not rebindable. Replays store raw events plus the binding-table hash in the header.
- XR: each OpenXR action set maps to one context; suggest bindings for `/interaction_profiles/khr/simple_controller`
  plus each vendor profile the slice targets. `xrSyncActions` runs once per frame after `xrWaitFrame`; its
  results become `RawEvent`s stamped with the sync time; grip/aim poses are located at each tick cutoff
  (`xrLocateSpaces` is core in 1.1). Input only when the session is `FOCUSED`; otherwise actions read neutral.

## 3. Fighting / action input buffering

Numpad notation (5 = neutral, 6 = forward, 2 = down); history is canonical facing-right and part of the
rollback-saved state. SOCD cleaning before history: left+right → neutral, up+down → up (data-configurable).
Window semantics: `window_ticks` spans first motion direction → button press; `buffer_ticks` is how old a press
may be and still fire; `window_ms = window_ticks × 1000 / sim_tick_hz`. Priority: higher `priority` first
(236236 super above 236 special above normals), ties by lower `id`.

```cpp
// engine/input/include/engine/input/input_history.h
#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <span>
#include <type_traits>

namespace engine::input {
struct TickInput { std::uint8_t dir = 5, pressed = 0, held = 0, reserved = 0; };
static_assert(sizeof(TickInput) == 4);

struct Command {
  std::array<std::uint8_t, 8> seq{};  // numpad directions, facing-right canonical
  std::uint8_t len = 0;               // 0 = button-only
  std::uint8_t button_mask = 0;
  std::uint8_t window_ticks = 0;
  std::uint8_t buffer_ticks = 0;
  std::uint8_t priority = 0;
  std::uint8_t reserved = 0;
  std::uint16_t id = 0;
};

constexpr std::uint8_t numpad(int x, int y) noexcept { return static_cast<std::uint8_t>(5 + x + 3 * y); }
constexpr int socd_x(bool left, bool right) noexcept { return (right && !left) - (left && !right); }
constexpr int socd_y(bool down, bool up) noexcept { return up ? 1 : (down ? -1 : 0); }

class InputHistory {
 public:
  static constexpr std::uint32_t kTicks = 64;   // >= max(window_ticks + buffer_ticks) + 1

  void push(int x, int y, bool facing_right, std::uint8_t pressed, std::uint8_t held) noexcept {
    x = std::clamp(x, -1, 1);
    y = std::clamp(y, -1, 1);
    head_ = (head_ + 1) & (kTicks - 1);
    ++now_;
    count_ = std::min(count_ + 1, kTicks);
    ring_[head_] = TickInput{numpad(facing_right ? x : -x, y), pressed, held, 0};
  }

  // `sorted`: priority desc, id asc (sorted once at load). Returns the firing command id or -1.
  int resolve(std::span<const Command> sorted) noexcept {
    if (count_ == 0) return -1;
    for (const Command& c : sorted) {
      const std::uint32_t buffer = std::min<std::uint32_t>(c.buffer_ticks, count_ - 1);
      for (std::uint32_t ago = 0; ago <= buffer; ++ago) {          // newest press first
        const std::uint8_t press = at(ago).pressed & c.button_mask;
        if (press == 0) continue;
        const int button = std::countr_zero(press);
        if (consumed_at_[button] == now_ - ago) continue;          // this press already fired
        if (!motion_ok(c, ago)) continue;
        consumed_at_[button] = now_ - ago;
        return c.id;
      }
    }
    return -1;
  }

 private:
  const TickInput& at(std::uint32_t ago) const noexcept { return ring_[(head_ - ago) & (kTicks - 1)]; }
  bool motion_ok(const Command& c, std::uint32_t press_ago) const noexcept {
    std::uint32_t need = std::min<std::uint32_t>(c.len, 8);
    const std::uint32_t limit = std::min<std::uint32_t>(press_ago + c.window_ticks, count_ - 1);
    for (std::uint32_t ago = press_ago; ago <= limit && need > 0; ++ago)   // greedy reverse subsequence
      if (at(ago).dir == c.seq[need - 1]) --need;
    return need == 0;
  }
  std::array<TickInput, kTicks> ring_{};
  std::array<std::uint32_t, 8> consumed_at_{};
  std::uint32_t head_ = 0, count_ = 0, now_ = 0;
};
static_assert(std::is_trivially_copyable_v<InputHistory>);   // memcpy into the rollback snapshot ring
}  // namespace engine::input
```

## 4. Haptics

- Haptics are presentation output, never sim input. The sim emits `HapticRequest`s into the extracted
  frame; the gate below drops requests re-emitted by rollback resimulation (key = tick, source, target).
- Gamepad (SDL3): `SDL_RumbleGamepad(pad, low, high, duration_ms)` and `SDL_RumbleGamepadTriggers` take
  `Uint16` motor intensities: `intensity = round(clamp(a, 0, 1) × 65535)`. Mix per motor by `max`, not sum.
- OpenXR: `xrApplyHapticFeedback` with `XrHapticVibration{duration (ns), frequency (Hz or
  XR_FREQUENCY_UNSPECIFIED), amplitude [0, 1]}`; `XR_MIN_HAPTIC_DURATION` for the shortest runtime pulse;
  `xrStopHapticFeedback` on pause/focus loss. Durations: `duration_ns = duration_ms × 1'000'000`.

```cpp
// engine/input/include/engine/input/haptic_gate.h
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace engine::input {
struct HapticRequest {
  std::uint64_t tick;
  std::uint32_t source_id;   // stable sim entity/event id
  std::uint8_t target;       // 0 pad-low, 1 pad-high, 2 xr-left, 3 xr-right
  float amplitude;           // [0, 1]
  std::uint32_t duration_ms; // 0 rejected
};

class HapticGate {           // capacity >= rollback window x max requests per tick
 public:
  bool admit(HapticRequest& r) noexcept {
    if (r.duration_ms == 0 || r.target > 3) return false;
    r.amplitude = std::isfinite(r.amplitude) ? std::clamp(r.amplitude, 0.0f, 1.0f) : 0.0f;
    const Key k{r.tick, r.source_id, r.target, 1};
    for (const Key& f : fired_)
      if (f.valid && f.tick == k.tick && f.source == k.source && f.target == k.target) return false;  // resim duplicate
    fired_[next_++ % fired_.size()] = k;
    return true;
  }
 private:
  struct Key { std::uint64_t tick; std::uint32_t source; std::uint8_t target, valid; };
  std::array<Key, 256> fired_{};
  std::uint32_t next_ = 0;
};
}  // namespace engine::input
```

## 5. OpenXR 1.1 frame loop and session

Who owns the frame loop: with a running session the XR backend owns pacing. `xrWaitFrame` replaces the
swapchain throttle and is the "pacing" step of §1; input is sampled after it returns.

- Every `xrWaitFrame` is matched by exactly one `xrBeginFrame`, every `xrBeginFrame` by one `xrEndFrame`.
  `xrBeginFrame` without a prior successful `xrWaitFrame` returns `XR_ERROR_CALL_ORDER_INVALID`.
- `xrWaitFrame` may run on a different thread than `xrBeginFrame`/`xrEndFrame`; calls to it must be externally
  synchronized, and `xrBeginFrame`/`xrEndFrame` access to the session must be externally synchronized.
  Engine model: sim/main thread calls `xrWaitFrame`; the render thread calls begin/end; one mutex-free handoff
  per frame through the frame slot.
- `shouldRender == XR_FALSE` ⇒ still call `xrBeginFrame` + `xrEndFrame` with zero layers.
- Session states: `IDLE → READY` (`xrBeginSession`) `→ SYNCHRONIZED → VISIBLE → FOCUSED`; `STOPPING`
  (`xrEndSession`), `LOSS_PENDING` (destroy + recreate), `EXITING`. Poll `xrPollEvent` once per frame.
- Swapchains are runtime-owned: never create your own present chain. Per eye image: `xrAcquireSwapchainImage →
  xrWaitSwapchainImage → render → xrReleaseSwapchainImage`; multiview uses one array swapchain with
  `arraySize = 2`. The projection layer must carry the exact pose and FOV used to render each eye.
- Core in 1.1 (promoted): `XR_KHR_locate_spaces`, `XR_KHR_maintenance1`, `XR_EXT_local_floor` (`LOCAL_FLOOR`
  space), `XR_EXT_palm_pose`, `XR_EXT_uuid`, `XR_EXT_hp_mixed_reality_controller`,
  `XR_EXT_samsung_odyssey_controller`, and `XR_VARJO_quad_views` as `PRIMARY_STEREO_WITH_FOVEATED_INSET`.

```cpp
// engine/xr/include/engine/xr/xr_backend.h — M1 shape of the M0 IXRBackend
#pragma once
#include <array>
#include <cstdint>
#include "engine/input/pose.h"            // M0 header declaring Pose6DoF
#include "engine/platform/expected.h"     // engine::expected polyfill (M0)

namespace engine::xr {
enum class SessionState : std::uint8_t { Idle, Ready, Synchronized, Visible, Focused, Stopping, LossPending, Exiting };
enum class XRError : std::uint8_t { CallOrderInvalid, SessionLost, RuntimeFailure, Unsupported };
struct FrameTiming { std::int64_t predicted_display_time_ns; std::int64_t predicted_display_period_ns; bool should_render; };
struct EyeView { Pose6DoF pose; float tan_left, tan_right, tan_up, tan_down; };
struct StereoViews { std::array<EyeView, 2> eye{}; bool valid = false; };
struct HapticPulse { std::uint8_t hand; float amplitude; std::int64_t duration_ns; float frequency_hz; };

class IXRBackend {
 public:
  virtual ~IXRBackend() = default;
  virtual SessionState poll_events() noexcept = 0;                                         // xrPollEvent
  virtual engine::expected<FrameTiming, XRError> wait_frame() noexcept = 0;                // xrWaitFrame
  virtual engine::expected<void, XRError> begin_frame() noexcept = 0;                      // xrBeginFrame
  virtual engine::expected<StereoViews, XRError> locate_views(std::int64_t t_ns) noexcept = 0;  // late-latch
  virtual engine::expected<void, XRError> end_frame(std::int64_t t_ns, std::uint32_t layers) noexcept = 0;
  virtual engine::expected<void, XRError> apply_haptic(const HapticPulse& p) noexcept = 0;
};
}  // namespace engine::xr
```

Frame order (both backends; `NullXRBackend` asserts it and returns `CallOrderInvalid` on violation):
`wait_frame` → pump + `xrSyncActions` → for each due tick: `consume_through(cutoff)` + locate poses at cutoff →
`sim.tick` → `extract(alpha)` → `begin_frame` → record → `locate_views(predicted_display_time)` → write view
constants → submit → `end_frame(predicted_display_time, should_render ? 1 : 0)`.

## 6. Poses: fixed-tick sim vs late-latched render; hands

- **Motion-to-photon < 20 ms.** Frame budget = 1000 / display_hz: 72 Hz → 13.89 ms, 90 Hz → 11.11 ms,
  120 Hz → 8.33 ms.
- Sim poses: `Pose6DoF` in `InputSnapshot`, located at the tick cutoff — deterministic and replayable.
- Render poses: **late-latch** — `locate_views(predicted_display_time)` after command recording, written into
  the frame slot's persistently mapped view-constant block right before queue submit. Late-latched poses drive
  camera, hand visuals and UI only; they never feed back into sim state.
- Physics hands: hand body is driven toward the tick's tracked pose by a velocity/PD drive with clamped max
  force/torque (via the physics seam), so hands stop at walls; the visual hand follows the physics hand when
  separation > threshold (ghost the tracked hand). Two-handed weapons: primary hand fixes the grip, secondary
  steers the barrel; release the secondary when hand distance leaves `grip_distance ± tolerance`.

```cpp
// engine/xr/include/engine/xr/two_hand_aim.h — right-handed, +Y up, -Z forward: right = cross(forward, up)
#pragma once
#include <cmath>
#include <optional>

namespace engine::xr {
struct V3 { float x, y, z; };
constexpr V3 sub(V3 a, V3 b) noexcept { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
constexpr V3 mul(V3 a, float s) noexcept { return {a.x * s, a.y * s, a.z * s}; }
constexpr float dot(V3 a, V3 b) noexcept { return a.x * b.x + a.y * b.y + a.z * b.z; }
constexpr V3 cross(V3 a, V3 b) noexcept { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
struct Basis { V3 right, up, forward; };

inline std::optional<Basis> two_hand_aim(V3 primary_pos, V3 primary_up, V3 secondary_pos,
                                         float grip_distance, float tolerance) noexcept {
  V3 f = sub(secondary_pos, primary_pos);
  const float d = std::sqrt(dot(f, f));
  if (!(d > 1e-4f) || std::fabs(d - grip_distance) > tolerance) return std::nullopt;   // NaN-safe: release
  f = mul(f, 1.0f / d);
  const V3 candidates[3] = {primary_up, V3{0.0f, 1.0f, 0.0f}, V3{0.0f, 0.0f, 1.0f}};
  for (const V3& c : candidates) {                       // Gram-Schmidt; keep the primary hand's roll
    const V3 u = sub(c, mul(f, dot(c, f)));
    const float ul = std::sqrt(dot(u, u));
    if (ul > 1e-4f) {
      const V3 up = mul(u, 1.0f / ul);
      return Basis{cross(f, up), up, f};
    }
  }
  return std::nullopt;
}
}  // namespace engine::xr
```

## 7. XR rendering

| rule | detail |
| --- | --- |
| Forward+ with MSAA 4× | deferred G-buffers multiply MSAA bandwidth; TAA ghosts under head motion. Resolve inside the pass (resolve attachment), never a separate full-screen pass |
| multiview | `VK_KHR_multiview` (core Vulkan 1.1, `viewMask = 0b11`, `gl_ViewIndex` / `SV_ViewID`) or D3D12 view instancing (2 views); prefer it over instanced stereo (`SV_RenderTargetArrayIndex`); never naive double-draw |
| VRS / foveation | fixed foveation: shading-rate image, centre 1×1, periphery 2×2 / 4×4; eye-tracked: rate image updated per frame from the gaze pose. Vulkan `VK_KHR_fragment_shading_rate` or `VK_EXT_fragment_density_map`; vendor OpenXR foveation extensions behind a capability bit — probe at build time |
| TBDR (standalone) | one render pass per eye buffer: colour/depth `loadOp = CLEAR` or `DONT_CARE`, never `LOAD` at frame start; MSAA colour and depth `storeOp = DONT_CARE` on `TRANSIENT_ATTACHMENT` + lazily allocated memory; only the resolved colour is stored; no mid-pass resolves, no depth reads in the same pass, no G-buffer copy to compute; tonemap in the forward shader instead of a post pass |
| precision (mobile) | half for lighting/post/particles; full for depth linearisation and shadow compares |
| depth submission | `XR_KHR_composition_layer_depth` improves reprojection but forces a depth store on TBDR — decide per platform by measurement |

Legacy estimates, to be re-measured by the `perf` gate before quoting: instanced stereo ≈ 1.4× mono cost
(naive 2×); fixed foveation ≈ 20–30 % GPU saving; eye-tracked ≈ 40–50 %; standalone SoC sustained power
≈ 3–5 W, profile after a 10-minute soak, not cold boot.

## 8. Headless XR verification

- `NullXRBackend` (always): deterministic stereo from a scripted head `Pose6DoF`; eye positions
  `head_pos ± (ipd / 2) · head_right` with `ipd` from config (default 0.063 m); symmetric FOV; display time
  from `MockClock`. Gate `xr_stereo`: `engine_app --headless --xr null --frames 60 --capture-stereo
  build/capture/left.ppm build/capture/right.ppm`, both eyes SSIM vs goldens, eyes differ (disparity > 0).
- Monado (when `.engine/host-capabilities.json` reports `monado_headless`): `XR_MND_headless` creates an
  `XrSession` without graphics binding or compositor — use it for session lifecycle, action sets, pose
  location and haptic calls. Whether the frame functions apply in a headless session: probe at build time.
- `XR_EXT_conformance_automation` (`xrSetInputDeviceActiveEXT`, `xrSetInputDeviceStateBoolEXT`,
  `xrSetInputDeviceStateFloatEXT`, `xrSetInputDeviceStateVector2fEXT`, `xrSetInputDeviceLocationEXT`) drives scripted XR input; a runtime may require
  developer mode and Monado support is unconfirmed — probe via `xrEnumerateInstanceExtensionProperties`; else
  feed the same script as `RawEvent`s with `flags bit0` set.
- Physical HMDs are never required for a gate; hardware runs are nightly evidence only.

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| sampling input at frame start, before the fence/pacing wait | ages input by the blocked time | sample after pacing, per tick cutoff |
| one sampled state applied to all catch-up ticks | breaks determinism and replays | per-tick `consume_through(cutoff)` |
| polling device state inside gameplay systems | non-replayable, order-dependent | read the tick's `InputSnapshot` only |
| late-latched pose written into sim state | sim diverges from replay | late-latch for view/visuals only |
| queueing a third completed frame | +1 refresh interval of latency | max queued frames 1 (2 if measured) |
| haptics fired from inside the sim tick | double-fires on rollback resim | `HapticGate` on extracted requests |
| own XR present swapchain / skipping `xrEndFrame` when not rendering | runtime loses pacing | runtime swapchains; end with 0 layers |
| `LOAD`/`STORE` of MSAA or depth on standalone | full tile flush per pass on TBDR | `CLEAR`/`DONT_CARE`, transient attachments |
| post-process passes on standalone XR | each costs a store + load of the eye buffer | fold tonemap into the forward shader |
| vendor XR SDK as the primary API | per-runtime lock-in | OpenXR 1.1; vendor extensions behind caps |

## Fallback ladder

OpenXR 1.1 runtime → OpenXR 1.0 core subset → `NullXRBackend` flat preview (dev only, ships nothing).

| rung | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| 0 → 1 | `xrCreateInstance` with `XR_API_VERSION_1_1` returns `XR_ERROR_API_VERSION_UNSUPPORTED` on a target runtime, or `xr_stereo` / hardware smoke fails 3× on 1.1-only paths | core `LOCAL_FLOOR` (enable `XR_EXT_local_floor` if exposed, else `STAGE` / `LOCAL` + floor estimate), core `xrLocateSpaces` (loop `xrLocateSpace`), core foveated-inset view config |
| 1 → 2 | no conformant runtime reachable for the target, or rung-1 gates fail 3× | all shipping XR; the milestone ships flat only and `M_FINAL` stays blocked for every `xr_targets` entry until rung ≤ 1 is restored |

Flat input has no ladder: SDL3 is the floor.

## Milestone acceptance

Unit (`ctest -L unit`), all with `MockClock`:
`queue_consume_through_orders_by_timestamp`, `queue_empty_keeps_held_state_clears_edges`,
`queue_full_drops_newest_and_counts` (capacity N, push N+1), `queue_backwards_timestamp_clamped`,
`queue_timestamp_zero_and_uint64_max`, `mapper_nan_value_releases`, `mapper_value_beyond_range_clamped`
(±INT_MAX-scaled floats, −1.0e30f), `mapper_axis_exactly_at_deadzone_is_live`, `mapper_player_out_of_range_ignored`,
`context_empty_stack_routes_nothing`, `context_consume_blocks_lower`, `rebind_conflict_rejected`,
`rebind_reserved_action_rejected`, `catchup_ticks_each_consume_own_cutoff` (3 ticks, events spread across them),
`history_236_within_window_fires`, `history_236_one_tick_outside_window_fails`, `history_mirrored_when_facing_left`,
`history_socd_left_right_neutral_up_down_up`, `history_priority_236236_beats_236`, `history_press_fires_once`,
`history_empty_resolves_none`, `history_window_larger_than_ring_clamped` (window 255),
`haptic_amplitude_nan_negative_above_one_clamped`, `haptic_zero_duration_rejected`, `haptic_resim_duplicate_dropped`,
`two_hand_coincident_hands_release`, `two_hand_up_parallel_to_aim_uses_fallback`, `two_hand_nan_position_release`,
`xr_begin_without_wait_call_order_invalid`, `xr_should_render_false_ends_with_zero_layers`,
`xr_not_focused_actions_neutral`, `xr_late_latch_after_last_tick_before_submit` (call-order log),
`null_xr_eye_separation_equals_ipd`, `null_xr_ipd_zero_rejected`.

Integration and gates (`python3 scripts/verify.py --milestone <ID>`):
- `replay`: input script through the full pipeline (raw events → mapper → sim) gives equal hashes twice, and
  with `--xr null` scripted head/hand poses.
- `xr_stereo` (when `xr_mode != none`): SSIM ≥ `tests/golden/thresholds.json` per eye, disparity > 0.
- `perf`: `perf.json` reports `input_event_age_at_tick_p99_ms` ≤ 1000 / `sim_tick_hz` (MockClock-driven
  bench) and `input_to_submit_p99_ms` ≤ `max_input_latency_ms − (1 + max_queued_frames) × 1000 / target_fps`.
  A negative right-hand side means the profile is infeasible: escalate, do not tune. XR: p99 frame ≤
  1000 / display_hz; `queue_dropped` = 0.
- `sanitizers` + `tsan` cover the SPSC queue with a producer thread at 8 kHz synthetic events.
- Hardware nightly (evidence only): `predictedDisplayTime − late-latch locate time` p99 < 20 ms.

## Host cooperation

- `role_bindings["input-haptics-and-xr"]` names the host role for input/XR work; the builder delegates the
  implementation to that role as a subagent with this blueprint as the brief and runs every gate itself.
- Before writing, load host path rules matching `engine/input/**` and `engine/xr/**`; stricter rule wins.
- Review goes to the bound `performance` role (latency numbers) and `qa` role (replay/XR gates).
- Content: none required; controller glyph sprites, if needed, go through an Asset Request Brief for the
  `sprite_2d` role (`scripts/builder_ctl.py brief`).

## Sources (verified 2026-12)

- OpenXR 1.1 spec and promoted extensions: https://registry.khronos.org/OpenXR/specs/1.1-khr/html/xrspec.html ,
  https://registry.khronos.org/OpenXR/specs/1.1/man/html/XR_VERSION_1_1.html ,
  https://github.com/KhronosGroup/OpenXR-Docs/releases/tag/release-1.1.36
- Frame-loop threading: https://registry.khronos.org/OpenXR/specs/1.1/man/html/xrWaitFrame.html ,
  https://registry.khronos.org/OpenXR/specs/1.1/man/html/xrEndFrame.html
- Foveated inset view configuration: https://registry.khronos.org/OpenXR/specs/1.1/man/html/XrViewConfigurationType.html
- Monado / `XR_MND_headless` / CTS: https://monado.freedesktop.org/ , https://registry.khronos.org/OpenXR/conformance/cts_usage.html
  (headless frame-loop semantics: probe at build time)
- Conformance automation: https://registry.khronos.org/OpenXR/specs/1.1/man/html/xrSetInputDeviceStateBoolEXT.html
  (Monado support: probe at build time)
- SDL 3.4.0: https://discourse.libsdl.org/t/announcing-sdl-3-4-0/65438 ; gamepad rumble API:
  https://wiki.libsdl.org/SDL3/SDL_RumbleGamepad (signature: probe at build time against the pinned 3.4.x headers)
- Vulkan multiview / shading rate: https://registry.khronos.org/vulkan/specs/latest/man/html/VK_KHR_multiview.html ,
  https://registry.khronos.org/vulkan/specs/latest/man/html/VK_KHR_fragment_shading_rate.html
