# Input, Haptics and XR — Blueprint

> **Load when** a milestone lists `input-haptics-and-xr`: rebinding, buffered fighting/action input,
> gamepad haptics, input-latency budgets, or `xr_mode != none`. Gates: `unit`, `replay`, `xr_stereo`, `perf`.
> **Module paths** `engine/input/`, `engine/xr/` · **Tiers** tier1_indie (flat input + SDL3 haptics);
> tier2_aa / tier3_aaa (adds OpenXR 1.1) · **Prerequisite blueprints** `core-memory-and-cpp23`,
> `math-physics-and-determinism` (fixed tick, FP rules), `rendering-2d-and-3d` (Forward+),
> `hal-rhi-and-shaders` (multiview / VRS capability bits).

Builds on M0 (`engine/input/input.h`, `engine/xr/xr.h`): `InputEvent`, `InputSystem::push_event`/`sample`,
`ActionMap`, `InputContext`, `ContextStack::route`, `ActionType::Pose6DoF`, `InputSnapshot`, `HapticCommand`,
`IInputBackend`, `IXRBackend`, `NullXRBackend`, `FixedTimestep`, `pal::now_ns()`. Extend them; never re-define.

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| tier1_indie flat | SDL3 3.4.x backend (`IInputBackend::poll`) → `InputSystem::sample` per tick; SDL3 gamepad rumble | raw OS input API only when measured `device_event → tick` p99 > 1000 / `sim_tick_hz` with SDL3 | same pipeline, pumped once per frame |
| tier2_aa / tier3_aaa flat | same + input thread feeding an SPSC `EventQueue` for ≥ 1 kHz mice | input thread when `report_hz × frame_budget_ms / 1000` > queue capacity / 4 | main-thread pump, capacity doubled |
| `2d_rollback_fighter` | per-tick `InputHistory` (64 ticks) + priority command table + SOCD cleaning, inside rollback state | — (always for motion inputs) | button-only commands |
| `pcvr_openxr` | OpenXR 1.1, Forward+ MSAA 4×, multiview, D3D12 or Vulkan swapchain | `PRIMARY_STEREO_WITH_FOVEATED_INSET` when enumerated AND GPU time > 0.8 × 1000 / display_hz | OpenXR 1.0 core subset |
| `standalone_mobile_openxr` | OpenXR 1.1 on Vulkan, Forward+ MSAA 4× in ONE render pass (TBDR), multiview, fixed foveation | eye-tracked foveation when exposed AND GPU time > 0.8 × 1000 / display_hz | OpenXR 1.0 core, foveation off |
| `hybrid_flat_and_vr` | one sim; backend picked at start (`--xr none`, `null` or `openxr`); flat paces on the swapchain, XR on `xrWaitFrame` | — | flat only |

## 1. Input pipeline and latency

Measure latency from the device event timestamp, not from `BeginFrame`: device/OS timestamp → input event queue →
just-in-time tick snapshot → authoritative simulation tick → render extraction and command recording → GPU
execution → present queue → display scanout.

- Poll or receive device events continuously into a timestamped queue. **Sample just in time:** wait for the reusable
  frame slot and perform pacing first (fence wait, swapchain throttle, `xrWaitFrame`), then build the `InputSnapshot`
  immediately before each simulation tick begins. Sampling at the top of the frame — before a fence wait, swapchain
  throttle, or job join — ages input while the CPU is blocked and adds latency without improving determinism.
- Catch-up ticks consume events through their own historical cutoff; never apply one newly sampled state retroactively
  to every missed tick. A snapshot is immutable and belongs to exactly one tick. Keep camera/view late-latching separate
  from authoritative gameplay input: VR head pose or a local camera transform may be refreshed near command submission;
  gameplay state changes still enter through a tick boundary.
- `FRAMES_IN_FLIGHT` controls resource reuse; the **maximum queued frame latency** controls responsiveness. Latency mode:
  at most one completed frame waiting for presentation where the platform permits; throughput mode: two only when captures
  show the extra depth prevents starvation. Never queue a third completed frame because three resource sets exist: each
  extra queued frame costs ≈ one refresh interval = 1000 / refresh_hz ms (16.67 ms at 60 Hz, 8.33 ms at 120 Hz).
- Instrument separately `device_event -> tick`, `tick -> submit`, `submit -> GPU start`, `GPU end -> present`,
  `present -> scanout`. Frame-time spikes with flat `gpu_busy_time` ⇒ CPU or present stall; stable frame time but delayed
  feel ⇒ inspect event age at tick start and real present-queue depth before cutting buffering.
- **One clock:** every `InputEvent` is stamped with `pal::now_ns()` at OS delivery (scripts: `tick × step_ns`) and every
  cutoff is a `pal::now_ns()`-domain tick time; tests use `MockClock`. A backend that receives device timestamps (SDL3
  `SDL_Event::common.timestamp`, `SDL_GetTicksNS()` timeline) converts them with one offset measured at start-up and
  clamps a timestamp that goes backwards. XR times convert via `XR_KHR_convert_timespec_time` (Linux/Android) or
  `XR_KHR_win32_convert_performance_counter_time` (Windows).

M0 `InputSystem` keeps a 256-entry single-threaded queue. With an input thread, the thread pushes into this SPSC
ring and the sim thread drains it into `push_event` right before `sample(cutoff)`:

```cpp
// engine/input/include/engine/input/event_queue.h — M1: input thread -> sim thread
#pragma once
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <engine/input/input.h>
#include <engine/platform/platform.h>   // pal::kCacheLineBytes (128 on Apple arm64, else 64)

namespace engine::input {
template <std::size_t N>  // single producer (input thread) -> single consumer (sim thread)
class EventQueue {
  static_assert(N >= 2 && (N & (N - 1)) == 0, "capacity must be a power of two");
 public:
  bool push(const InputEvent& e) noexcept {
    const std::uint64_t h = head_.load(std::memory_order_relaxed);
    if (h - tail_.load(std::memory_order_acquire) == N) {   // full: drop newest, count it (perf json)
      dropped_.fetch_add(1, std::memory_order_relaxed);
      return false;
    }
    buf_[h & (N - 1)] = e;
    head_.store(h + 1, std::memory_order_release);
    return true;
  }
  std::size_t drain_into(InputSystem& sys) noexcept {        // consumer; stops when InputSystem is full
    std::uint64_t t = tail_.load(std::memory_order_relaxed);
    const std::uint64_t h = head_.load(std::memory_order_acquire);
    std::size_t n = 0;
    for (; t != h && sys.pending_events() < kEventQueueCapacity; ++t, ++n)   // full: rest waits a tick
      (void)sys.push_event(buf_[t & (N - 1)]);  // cannot hit CapacityExceeded (which would drop + count)
    tail_.store(t, std::memory_order_release);
    return n;
  }
  std::uint64_t dropped() const noexcept { return dropped_.load(std::memory_order_relaxed); }
 private:
  alignas(pal::kCacheLineBytes) std::atomic<std::uint64_t> head_{0};
  alignas(pal::kCacheLineBytes) std::atomic<std::uint64_t> tail_{0};
  alignas(pal::kCacheLineBytes) std::atomic<std::uint64_t> dropped_{0};
  std::array<InputEvent, N> buf_{};
};
}  // namespace engine::input
```

SDL3 backend (`engine/input/src/sdl_input_backend.cpp`, an `IInputBackend`): key (`scancode`, skip `repeat`),
gamepad button, gamepad axis (`clamp(value / 32767.0f, -1, 1)`), mouse delta → `InputEvent`; `which` → stable slot.

## 2. Actions, context stack, rebinding, sub-tick taps

M0 semantics stay: `ContextStack::route` gives a control to the topmost context that binds it (lower contexts
never see it); `InputContext::bind` rejects a second binding of the same `(device, control)`; `sample(cutoff)`
consumes only events stamped ≤ cutoff, is level-triggered, sanitises NaN/Inf to 0 and quantises (axis 1/32767,
position 1/1024 m, smallest-three quaternions) so live and replayed snapshots are bit-identical.

- Rebinding is data (`game/data/input_bindings.json`; user overrides in the PAL user-data dir). Contexts are
  rebuilt between ticks only; pause/system-menu actions are not rebindable; replay headers carry the
  binding-table hash.
- XR: one OpenXR action set per `InputContext`; suggest bindings for `/interaction_profiles/khr/simple_controller`
  plus each vendor profile the slice targets. `xrSyncActions` once per frame after `xrWaitFrame`. Head/grip poses
  are located at each tick cutoff (`xrLocateSpaces`, core in 1.1) and pushed as `InputEvent`s on
  `Device::XrHead/XrLeftHand/XrRightHand` bound to `ActionType::Pose6DoF` actions (slot 0 position, slot 1
  orientation). Actions read neutral unless the session is `FOCUSED`.
- M1 addition — **press latch**: level-triggered sampling loses a tap that starts and ends before one cutoff
  (< 1000 / `sim_tick_hz` ms). `InputSystem::apply` calls `on_bool`, `sample` calls `resolve` per Bool action.

```cpp
// engine/input/include/engine/input/press_latch.h — M1, used inside InputSystem
#pragma once
#include <array>
#include <cstdint>
#include <engine/input/input.h>

namespace engine::input {
class PressLatch {   // a press inside a tick reads as pressed for exactly that tick
 public:
  void on_bool(ActionId a, bool down) noexcept {
    if (a < kMaxActions && down) latched_[a] = 1;
  }
  [[nodiscard]] float resolve(ActionId a, float level) noexcept {   // level = state after this tick's events
    if (a >= kMaxActions) return level;
    const float v = latched_[a] != 0 ? 1.0f : level;
    latched_[a] = 0;
    return v;
  }
 private:
  std::array<std::uint8_t, kMaxActions> latched_{};
};

struct ActionEdges { std::uint16_t pressed = 0, released = 0; };   // bit a = action a
[[nodiscard]] inline ActionEdges edges(const InputSnapshot& prev, const InputSnapshot& cur) noexcept {
  static_assert(kMaxActions <= 16, "widen the ActionEdges masks");
  ActionEdges e;
  for (ActionId a = 0; a < kMaxActions; ++a) {
    const bool p = prev.pressed(a), c = cur.pressed(a);
    e.pressed = static_cast<std::uint16_t>(e.pressed | ((c && !p) ? 1u << a : 0u));
    e.released = static_cast<std::uint16_t>(e.released | ((!c && p) ? 1u << a : 0u));
  }
  return e;
}
}  // namespace engine::input
```

## 3. Fighting / action input buffering

Numpad notation (5 = neutral, 6 = forward, 2 = down); history is canonical facing-right and part of the
rollback-saved state. SOCD cleaning before history: left+right → neutral, up+down → up (data-configurable).
`window_ticks` spans first motion direction → button press; `buffer_ticks` is how old a press may be and still
fire; `window_ms = window_ticks × 1000 / sim_tick_hz`. Priority: higher `priority` first (236236 super above
236 special above normals); ties by lower `id`. A press fires at most once. Feed one `push` per tick from the
tick's `InputSnapshot`: direction from the move `Axis2D` action (component > 0.5 ⇒ ±1, after SOCD on digital
pads), `pressed` from `edges(prev, cur).pressed`, `held` from `pressed(a)`.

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
struct Command {
  std::array<std::uint8_t, 8> seq{};  // numpad directions, facing-right canonical
  std::uint8_t len = 0, button_mask = 0, window_ticks = 0, buffer_ticks = 0, priority = 0, reserved = 0;
  std::uint16_t id = 0;               // len 0 = button-only command
};
constexpr std::uint8_t numpad(int x, int y) noexcept { return static_cast<std::uint8_t>(5 + x + 3 * y); }
constexpr int socd_x(bool left, bool right) noexcept { return (right && !left) - (left && !right); }
constexpr int socd_y(bool down, bool up) noexcept { return up ? 1 : (down ? -1 : 0); }

class InputHistory {
 public:
  static constexpr std::uint32_t kTicks = 64;   // >= max(window_ticks + buffer_ticks) + 1

  void push(int x, int y, bool facing_right, std::uint8_t pressed, std::uint8_t held) noexcept {
    x = std::clamp(x, -1, 1), y = std::clamp(y, -1, 1);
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
        const unsigned button = static_cast<unsigned>(std::countr_zero(press));
        if (now_ - ago <= consumed_at_[button] || !motion_ok(c, ago)) continue;   // watermark: older presses stay consumed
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

- Haptics are presentation output, never sim input: the sim emits `HapticRequest{tick, source_id, HapticCommand}`
  into the extracted frame. M1 `HapticGate::admit` rejects `duration_ms == 0`, drops a request whose
  `(tick, source_id, device)` is in its ring of fired keys (capacity ≥ rollback window × max requests per tick) —
  rollback resimulation never re-fires — then calls M0 `InputSystem::queue_haptic` (clamps amplitude to [0, 1],
  NaN → 0; capacity `kHapticQueueCapacity` = 32). The frame loop `drain_haptics` → `IInputBackend::apply_haptics`.

```cpp
// engine/input/include/engine/input/haptic_gate.h — M1
#pragma once
#include <array>
#include <cstdint>
#include <engine/input/input.h>

namespace engine::input {
struct HapticRequest { std::uint64_t tick; std::uint32_t source_id; HapticCommand command; };

class HapticGate {   // ring capacity >= rollback window x max requests per tick
 public:
  [[nodiscard]] Result<void> admit(const HapticRequest& r, InputSystem& sys) noexcept {
    if (r.command.duration_ms == 0) return core::make_error(core::ErrorCode::InvalidArgument, "haptic duration 0");
    for (const Key& k : fired_)
      if (k.valid && k.tick == r.tick && k.source == r.source_id && k.device == r.command.device) return {};   // resim
    fired_[next_++ % fired_.size()] = Key{r.tick, r.source_id, r.command.device, true};
    return sys.queue_haptic(r.command);
  }
 private:
  struct Key { std::uint64_t tick; std::uint32_t source; Device device; bool valid; };
  std::array<Key, 256> fired_{};
  std::uint32_t next_ = 0;
};
}  // namespace engine::input
```
- Gamepad (SDL3): `SDL_RumbleGamepad(pad, low, high, duration_ms)` / `SDL_RumbleGamepadTriggers` take `Uint16`
  motor intensities: `intensity = round(clamp(a, 0, 1) × 65535)`. Mix per motor by `max`, never by sum.
- OpenXR: `xrApplyHapticFeedback` with `XrHapticVibration{duration (ns), frequency (Hz or
  XR_FREQUENCY_UNSPECIFIED), amplitude [0, 1]}`, `duration_ns = duration_ms × 1'000'000`;
  `XR_MIN_HAPTIC_DURATION` for the shortest pulse; `xrStopHapticFeedback` on pause or focus loss.

## 5. OpenXR 1.1 frame loop and session

With a running session the XR backend owns the frame loop: `xrWaitFrame` replaces the swapchain throttle and
is the pacing step of §1; input is sampled after it returns.

- Every `xrWaitFrame` is matched by exactly one `xrBeginFrame`, every `xrBeginFrame` by one `xrEndFrame`;
  `xrBeginFrame` without a prior successful `xrWaitFrame` returns `XR_ERROR_CALL_ORDER_INVALID`.
  `shouldRender == XR_FALSE` ⇒ still `xrBeginFrame` + `xrEndFrame` with zero layers.
- `xrWaitFrame` may run on another thread than `xrBeginFrame`/`xrEndFrame`; calls to it must be externally
  synchronized, and so must begin/end access to the session. Engine model: the sim/main thread waits, the
  render thread begins/ends; one handoff per frame through the frame slot.
- Session: `IDLE → READY` (`xrBeginSession`) `→ SYNCHRONIZED → VISIBLE → FOCUSED`; `STOPPING` (`xrEndSession`), `LOSS_PENDING` (destroy + recreate), `EXITING`. Drain `xrPollEvent` once per frame.
- Swapchains are runtime-owned; never create your own present chain. `xrAcquireSwapchainImage →
  xrWaitSwapchainImage → render → xrReleaseSwapchainImage`; multiview uses one array swapchain, `arraySize = 2`.
  The projection layer carries the exact pose and FOV used to render each eye.
- Promoted to core in 1.1: `XR_KHR_locate_spaces`, `XR_KHR_maintenance1`, `XR_EXT_local_floor` (`LOCAL_FLOOR` space), `XR_EXT_palm_pose`,
  `XR_EXT_uuid`, `XR_EXT_hp_mixed_reality_controller`, `XR_EXT_samsung_odyssey_controller`, `XR_VARJO_quad_views` (as `PRIMARY_STEREO_WITH_FOVEATED_INSET`).

M0 `IXRBackend` already mirrors `xrBeginSession`/`xrWaitFrame`/`xrLocateViews`/`xrEndFrame` (`Result<XrFrameTiming>`,
`Result<std::array<XrView, 2>>`, `InvalidState` on call-order violations). M1 adds the frame-control facet that
`OpenXRBackend` and `NullXRBackend` implement next to it; XR haptics go through `IInputBackend::apply_haptics`.

```cpp
// engine/xr/include/engine/xr/xr_frame_control.h — M1
#pragma once
#include <array>
#include <cstdint>
#include <engine/core/result.h>
#include <engine/xr/xr.h>

namespace engine::xr {
enum class SessionState : std::uint8_t { Idle, Ready, Synchronized, Visible, Focused, Stopping, LossPending, Exiting };

class IXRFrameControl {
 public:
  virtual ~IXRFrameControl() = default;
  [[nodiscard]] virtual SessionState poll_events() noexcept = 0;           // drain xrPollEvent once per frame
  [[nodiscard]] virtual core::Result<void> begin_frame() noexcept = 0;     // xrBeginFrame; InvalidState unless after wait_frame
  // Pose + FOV actually used to render each eye (late-latched). No call before end_frame, or
  // should_render == false, submits zero layers; end_frame is still called.
  [[nodiscard]] virtual core::Result<void> submit_projection(const std::array<XrView, 2>& rendered) noexcept = 0;
 protected:
  IXRFrameControl() = default;
  IXRFrameControl(const IXRFrameControl&) = default;
  IXRFrameControl& operator=(const IXRFrameControl&) = default;
  IXRFrameControl(IXRFrameControl&&) = default;
  IXRFrameControl& operator=(IXRFrameControl&&) = default;
};
}  // namespace engine::xr
```

Frame order (both backends; `NullXRBackend` returns `InvalidState` on violation): `poll_events` → `wait_frame` →
backend `poll` + `xrSyncActions` → `FixedTimestep::advance` → per due step: pose events at the step's cutoff,
`sample(cutoff)`, `sim.tick` → `extract(alpha)` → `begin_frame` → record → `locate_views(predicted_display_time)`
→ write view constants → submit → `submit_projection(views)` → `end_frame`.

## 6. Poses: fixed-tick sim vs late-latched render; hands

- **Motion-to-photon < 20 ms.** Frame budget = 1000 / display_hz: 72 Hz → 13.89 ms, 90 Hz → 11.11 ms,
  120 Hz → 8.33 ms.
- Sim poses: `ActionType::Pose6DoF` actions in `InputSnapshot`, located at the tick cutoff and quantised —
  deterministic and replayable.
- Render poses: **late-latch** — `locate_views(predicted_display_time)` after command recording, written into the
  frame slot's persistently mapped view-constant block right before queue submit. Late-latched poses drive
  camera, hand visuals and UI only; they never feed back into sim state.
- Physics hands (gravity ON; tick `dt`, mass `m`, inertia `I`, gravity vector `g`, `e = p_track − p_body`):
  `v* = ê·min(|e|/dt, v_max, √(a_max·|e|))`, `F = m·(clamp_len((v* − v)/dt, a_max) − g)` (|F| ≤ m·(a_max + 9.81); `−g`
  cancels gravity, else the body sags g·dt² = 1.21 mm at 90 Hz). The root term brakes at a_max/2, so `v*` drops ≤ a_max·dt
  per tick, `v` lands on `v*` exactly and `v*·dt ≤ |e|`: no overshoot. Measured (float32, 90 Hz, semi-implicit Euler,
  gravity on, 6 directions × steps of 1–500 mm from rest): overshoot 0, |e| < 1 mm from tick 20 on (0.5 m: 3.05 mm at
  tick 19, 0 at 20; continuous a_max bang-bang minimum 0.2 s = 18 ticks). Rotation: `dq = q_track · conj(q_body)`,
  negated when `dq.w < 0` (shortest arc); `s = |dq.xyz|`, `r = dq.xyz · (s > 1e-6 ? 2·atan2(s, dq.w)/s : 2)` (identity ⇒
  `r = 0`, never the 0/0 of `xyz/|xyz|`); `ω* = clamp_len(r/dt, ω_max)`, `τ = clamp_len(I·(ω* − ω)/dt, τ_max)`; applied
  via the physics seam, so hands stop at walls. Start values (tune by ADR): `v_max` 6 m/s, `ω_max` 4π rad/s, `a_max` 50 m/s².
  Visual hand follows the body; the tracked hand is ghosted at > 0.10 m or > 45° separation for 3 ticks; at > 0.5 m the
  body snaps to the tracked pose when that pose is free of overlap. A NaN/invalid tracked pose holds the last valid target.
- Two-handed weapons: primary hand fixes the grip, secondary steers. `f = normalize(p_secondary − p_primary)`;
  `up = normalize(u − f·(u·f))` (Gram-Schmidt with `u` = primary-hand up; if `|u − f·(u·f)| ≤ 1e-4` retry with world +Y, then +Z);
  `right = cross(f, up)` (right-handed, −Z forward). Release the secondary hand when
  `| |p_secondary − p_primary| − grip_distance | > tolerance` or the distance is NaN / ≤ 1e-4 m.

## 7. XR rendering

| rule | detail |
| --- | --- |
| Forward+ with MSAA 4× | deferred G-buffers multiply MSAA bandwidth; TAA ghosts under head motion. Resolve in the pass (resolve attachment), never a separate full-screen pass |
| multiview | `VK_KHR_multiview` (core Vulkan 1.1, `viewMask = 0b11`, `gl_ViewIndex` / `SV_ViewID`) or D3D12 view instancing (2 views); prefer over instanced stereo (`SV_RenderTargetArrayIndex`); never naive double-draw |
| VRS / foveation | fixed: shading-rate image, centre 1×1, periphery 2×2 / 4×4; eye-tracked: rate image updated per frame from gaze. `VK_KHR_fragment_shading_rate` or `VK_EXT_fragment_density_map`; vendor OpenXR foveation extensions behind a capability bit — probe at build time |
| TBDR (standalone) | one render pass per eye buffer: `loadOp = CLEAR` or `DONT_CARE`, never `LOAD` at frame start; MSAA colour + depth `storeOp = DONT_CARE` on transient attachments (lazily allocated memory); store only the resolved colour; no mid-pass resolves, no depth reads in the same pass, never copy a G-buffer to compute (read earlier attachments as input attachments inside the same render pass/subpass); tonemap in the forward shader |
| precision (mobile) | half for lighting/post/particles; full for depth linearisation and shadow compares |
| depth submission | `XR_KHR_composition_layer_depth` helps reprojection but forces a depth store on TBDR — decide by measurement |

Legacy estimates (re-measure with `perf` before quoting): instanced stereo ≈ 1.4× mono (naive 2×); fixed foveation ≈ 20–30 % GPU saving, eye-tracked ≈ 40–50 %; standalone SoC ≈ 3–5 W sustained — profile after a 10-minute soak.

## 8. Headless XR verification

- `NullXRBackend` (M0, always): `create(refresh_hz = 90, ipd_m = kDefaultIpdM = 0.064)`, head at 1.7 m with a
  0.05 m triangle-wave sway (2 s period) computed without libm, eyes at `head_pos ± (ipd / 2) · head_right`,
  symmetric ±0.785398 rad FOV — bit-reproducible on every host; no gate needs a physical HMD. Gate `xr_stereo`:
  `engine_app --headless --xr null --frames 60 --capture-stereo build/capture/left.ppm build/capture/right.ppm`;
  both eyes SSIM vs goldens; eyes differ (disparity > 0).
- Monado (host probe lists `monado_headless`): `XR_MND_headless` gives an `XrSession` without graphics binding or
  compositor — use it for session lifecycle, action sets, pose location, haptic calls. Whether frame functions
  apply in a headless session: probe at build time.
- `XR_EXT_conformance_automation` (`xrSetInputDeviceActiveEXT`, `xrSetInputDeviceStateBoolEXT`,
  `xrSetInputDeviceStateFloatEXT`, `xrSetInputDeviceStateVector2fEXT`, `xrSetInputDeviceLocationEXT`) scripts XR
  input; runtimes may require developer mode and Monado support is unconfirmed — probe with
  `xrEnumerateInstanceExtensionProperties`, else feed the same script as `InputEvent`s on `Device::Script`.

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| sampling input at frame start, before the fence/pacing wait | ages input by the blocked time | sample after pacing, per tick cutoff |
| one sampled state applied to all catch-up ticks | breaks determinism and replays | per-step `sample(cutoff)` |
| polling device state inside gameplay systems | non-replayable, order-dependent | read the tick's `InputSnapshot` |
| late-latched pose written into sim state | sim diverges from replay | late-latch for view/visuals only |
| queueing a third completed frame | +1 refresh interval of latency | max queued frames 1 (2 if measured) |
| haptics fired inside the sim tick | double-fires on rollback resim | `HapticGate` on extracted requests |
| own XR present chain / skipping `xrEndFrame` when not rendering | runtime loses pacing | runtime swapchains; end with 0 layers |
| `LOAD`/`STORE` of MSAA or depth on standalone | full tile flush per pass on TBDR | `CLEAR`/`DONT_CARE`, transient attachments |
| post-process passes on standalone XR | each costs a store + load of the eye buffer | fold tonemap into the forward shader |

## Fallback ladder

OpenXR 1.1 runtime → OpenXR 1.0 core subset → `NullXRBackend` flat preview (dev only, ships nothing). Flat input
has no ladder: SDL3 is the floor.

| step | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| 0 → 1 | `xrCreateInstance` with `XR_API_VERSION_1_1` returns `XR_ERROR_API_VERSION_UNSUPPORTED` on a target runtime, or `xr_stereo` / hardware smoke fails 3× on 1.1-only paths | core `LOCAL_FLOOR` (enable `XR_EXT_local_floor` if exposed, else `STAGE`/`LOCAL` + floor estimate), core `xrLocateSpaces` (loop `xrLocateSpace`), core foveated-inset view configuration |
| 1 → 2 | no conformant runtime reachable for the target, or rung-1 gates fail 3× | all shipping XR: the milestone ships flat only and `M_FINAL` stays blocked for every `xr_targets` entry until rung ≤ 1 returns |

## Milestone acceptance

Unit (`ctest -L unit`, all on `MockClock`; M0 input/XR tests stay green): `event_queue_drain_preserves_order`,
`event_queue_empty_drains_nothing`, `event_queue_full_drops_newest_and_counts` (capacity N, push N+1),
`event_queue_drain_stops_when_input_system_full` (257th event retried next tick), `catchup_steps_each_sample_own_cutoff`,
`sample_cutoff_zero_and_uint64_max`, `latch_tap_inside_one_tick_reads_pressed_once`, `latch_held_button_stays_level`,
`latch_action_id_ge_kMaxActions_ignored`, `edges_pressed_released_masks`, `edges_action_15_boundary`,
`rebind_reserved_action_rejected`, `rebind_between_ticks_only`, `history_236_within_window_fires`,
`history_236_one_tick_outside_window_fails`, `history_mirrored_facing_left`, `history_socd_left_right_neutral_up_down_up`,
`history_priority_236236_beats_236`, `history_press_fires_once`, `history_two_presses_fire_twice`,
`phys_hand_0_5m_step_settles_1mm_in_20_ticks` (gravity on, no overshoot), `phys_hand_gravity_hold_no_sag`,
`phys_hand_wall_force_clamped`, `phys_hand_double_cover_shortest_arc`, `phys_hand_identity_rotation_zero_torque`,
`phys_hand_snap_after_0_5m`, `phys_hand_nan_pose_holds_last`, `history_empty_resolves_none`,
`history_window_255_clamped_to_ring`, `haptic_gate_zero_duration_rejected`, `haptic_gate_resim_duplicate_dropped`,
`haptic_gate_ring_wraparound`, `two_hand_coincident_hands_release`, `two_hand_up_parallel_to_aim_uses_fallback`,
`two_hand_nan_position_release`, `xr_begin_frame_before_wait_frame_invalid_state`,
`xr_should_render_false_ends_with_zero_layers`, `xr_not_focused_actions_neutral`,
`xr_late_latch_after_last_step_before_submit` (call-order log), `xr_pose_events_quantised_like_replay`.

Gates (`python3 scripts/verify.py --milestone <ID>`):
- `replay`: `tests/replays/smoke.input` (M0 `<tick> <action> <value>` format) runs through `push_event` → `sample`
  → sim; equal hashes twice, also with `--xr null` scripted head/hand poses.
- `xr_stereo` (when `xr_mode != none`): per-eye SSIM ≥ `tests/golden/thresholds.json`, disparity > 0.
- `perf`: `build/perf.json` reports `input_event_age_at_tick_p99_ms` ≤ 1000 / `sim_tick_hz` and
  `input_to_submit_p99_ms` ≤ `max_input_latency_ms − (1 + max_queued_frames) × 1000 / target_fps`
  (a negative bound means the profile is infeasible: escalate, do not tune); `dropped_events() == 0` and `EventQueue::dropped() == 0`; XR p99 frame
  ≤ 1000 / display_hz.
- `sanitizers` + `tsan`: SPSC queue stress, producer at 8 kHz synthetic events. Hardware nightly (evidence only): p99 of `predictedDisplayTime − late-latch locate time` < 20 ms.

## Host cooperation

- The builder delegates to `role_bindings["input-haptics-and-xr"]` (this blueprint as brief), runs every gate itself, and
  loads host path rules matching `engine/input/**` and `engine/xr/**` before writing; the stricter rule wins.
- Reviews: bound `performance` (latency) and `qa` (replay, XR gates) roles. Content: controller glyphs, if
  needed, via an Asset Request Brief for `sprite_2d` (`scripts/builder_ctl.py brief`).

## Sources (verified 2026-12)

- OpenXR 1.1 spec, promotions, frame-loop threading, foveated inset: https://registry.khronos.org/OpenXR/specs/1.1-khr/html/xrspec.html ,
  https://registry.khronos.org/OpenXR/specs/1.1/man/html/XR_VERSION_1_1.html , https://github.com/KhronosGroup/OpenXR-Docs/releases/tag/release-1.1.36 ,
  https://registry.khronos.org/OpenXR/specs/1.1/man/html/xrWaitFrame.html , https://registry.khronos.org/OpenXR/specs/1.1/man/html/XrViewConfigurationType.html
- Monado / `XR_MND_headless` / CTS: https://monado.freedesktop.org/ , https://registry.khronos.org/OpenXR/conformance/cts_usage.html ;
  conformance automation: https://registry.khronos.org/OpenXR/specs/1.1/man/html/xrSetInputDeviceStateBoolEXT.html
  (headless frame-loop semantics and Monado automation support: probe at build time)
- SDL 3.4.0: https://discourse.libsdl.org/t/announcing-sdl-3-4-0/65438 ; https://wiki.libsdl.org/SDL3/SDL_RumbleGamepad (signatures: probe
  against the pinned 3.4.x headers); Vulkan multiview / shading rate: https://registry.khronos.org/vulkan/specs/latest/man/html/ (probe)
