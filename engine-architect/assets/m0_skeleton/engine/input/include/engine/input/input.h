#pragma once
// Action-based input with just-in-time sampling and bit-exact snapshot serialization.
//
// Pipeline: device callback -> InputEvent{timestamp_ns from pal::now_ns()} -> push_event()
//   -> sample(tick_time_ns) consumes ONLY events stamped <= tick time, routes each through the
//   ContextStack (topmost context that binds the control consumes it), updates action state,
//   and snaps every value to its wire quantization grid -> InputSnapshot.
// Snapping at the sample boundary is what makes replay exact: the live simulation sees the
// same bits a replayed (deserialized) snapshot carries.

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <type_traits>
#include <vector>

#include <engine/core/result.h>

namespace engine::input {

using core::Result;

enum class Device : std::uint8_t { Keyboard, Mouse, Gamepad, XrHead, XrLeftHand, XrRightHand, Script, Count };

struct InputEvent {
  std::uint64_t timestamp_ns = 0;  // pal::now_ns() at OS delivery, or tick * step for scripts
  Device device = Device::Keyboard;
  std::uint16_t control = 0;
  std::array<float, 4> value{};  // Bool: [0] > 0.5; Axis1D: [0]; Axis2D: [0..1]; pose: xyz or xyzw
};
static_assert(std::is_trivially_copyable_v<InputEvent>, "events are queued and recorded by memcpy");

enum class ActionType : std::uint8_t { Bool, Axis1D, Axis2D, Pose6DoF };

inline constexpr std::size_t kMaxActions = 16;
inline constexpr std::size_t kMaxBindingsPerContext = 32;
inline constexpr std::size_t kMaxContextDepth = 8;
inline constexpr std::size_t kEventQueueCapacity = 256;
inline constexpr std::size_t kHapticQueueCapacity = 32;
using ActionId = std::uint8_t;

// Names are stored as string_view: pass literals (or storage that outlives the map).
class ActionMap {
 public:
  [[nodiscard]] Result<ActionId> add(std::string_view name, ActionType type) noexcept;
  [[nodiscard]] Result<ActionId> find(std::string_view name) const noexcept;
  [[nodiscard]] std::size_t size() const noexcept { return count_; }
  [[nodiscard]] ActionType type(ActionId id) const noexcept { return id < count_ ? types_[id] : ActionType::Bool; }
  [[nodiscard]] std::string_view name(ActionId id) const noexcept { return id < count_ ? names_[id] : std::string_view{}; }

 private:
  std::array<std::string_view, kMaxActions> names_{};
  std::array<ActionType, kMaxActions> types_{};
  std::size_t count_ = 0;
};

// slot 0 = scalar/axis/position part, slot 1 = orientation part of a Pose6DoF action.
struct Binding {
  Device device = Device::Keyboard;
  std::uint16_t control = 0;
  ActionId action = 0;
  std::uint8_t slot = 0;
};

struct RoutedControl {
  ActionId action = 0;
  std::uint8_t slot = 0;
};

class InputContext {
 public:
  explicit InputContext(std::string_view name) noexcept : name_(name) {}
  // Re-binding the same (device, control) in one context is an error: silent replacement hides
  // conflicting bindings.
  [[nodiscard]] Result<void> bind(Device device, std::uint16_t control, ActionId action, std::uint8_t slot = 0) noexcept;
  [[nodiscard]] std::optional<RoutedControl> lookup(Device device, std::uint16_t control) const noexcept;
  [[nodiscard]] std::string_view name() const noexcept { return name_; }

 private:
  std::string_view name_;
  std::array<Binding, kMaxBindingsPerContext> bindings_{};
  std::size_t count_ = 0;
};

// Non-owning stack of contexts. The topmost context that binds a control consumes it; lower
// contexts never see it (menu over gameplay, vehicle over on-foot).
class ContextStack {
 public:
  [[nodiscard]] Result<void> push(const InputContext& context) noexcept;
  [[nodiscard]] Result<void> pop() noexcept;
  [[nodiscard]] std::optional<RoutedControl> route(Device device, std::uint16_t control) const noexcept;
  [[nodiscard]] std::size_t depth() const noexcept { return count_; }

 private:
  std::array<const InputContext*, kMaxContextDepth> stack_{};
  std::size_t count_ = 0;
};

struct Pose {
  std::array<float, 3> position{};                    // metres
  std::array<float, 4> orientation{0.f, 0.f, 0.f, 1.f};  // quaternion x, y, z, w
};

// Fixed-size, trivially copyable: snapshots are recorded, diffed and sent over the network.
// Layout per action: Bool [0]; Axis1D [0]; Axis2D [0..1]; Pose6DoF position [0..2], quat [3..6].
struct InputSnapshot {
  std::uint64_t tick_time_ns = 0;
  std::array<std::array<float, 7>, kMaxActions> values{};

  [[nodiscard]] bool pressed(ActionId a) const noexcept { return a < kMaxActions && values[a][0] > 0.5f; }
  [[nodiscard]] float axis1d(ActionId a) const noexcept { return a < kMaxActions ? values[a][0] : 0.f; }
  [[nodiscard]] std::array<float, 2> axis2d(ActionId a) const noexcept {
    return a < kMaxActions ? std::array<float, 2>{values[a][0], values[a][1]} : std::array<float, 2>{};
  }
  [[nodiscard]] Pose pose(ActionId a) const noexcept;
};
static_assert(std::is_trivially_copyable_v<InputSnapshot>, "snapshots are copied by value into replays");

// ---- quantization (exposed for tests and the network layer) ------------------------------
// Axis: clamp to [-1, 1], 16-bit signed, step 1/32767. NaN -> 0.
[[nodiscard]] std::int16_t quantize_axis(float v) noexcept;
[[nodiscard]] float dequantize_axis(std::int16_t q) noexcept;
// Position: int32 in units of 1/1024 m (about 1 mm), saturating. NaN -> 0.
[[nodiscard]] std::int32_t quantize_position(float metres) noexcept;
[[nodiscard]] float dequantize_position(std::int32_t q) noexcept;
// Quaternion smallest-three: 2-bit index of the largest |component| (made positive, since q and
// -q are the same rotation) + three int16 for the others scaled from [-1/sqrt2, 1/sqrt2].
// Zero-length or non-finite input encodes identity.
struct PackedQuat {
  std::uint8_t largest = 3;
  std::array<std::int16_t, 3> rest{};
};
// quantize_quat returns a canonical encoding: quantize_quat(dequantize_quat(p)) == p for every p
// it produced, including near ties between the two largest components.
[[nodiscard]] PackedQuat quantize_quat(const std::array<float, 4>& q) noexcept;
[[nodiscard]] std::array<float, 4> dequantize_quat(const PackedQuat& p) noexcept;
// Snaps q onto the decode grid: returns s with dequantize_quat(quantize_quat(s)) == s bit-exactly,
// so snap_quat(snap_quat(q)) == snap_quat(q) and a held pose re-snapped every tick never moves.
[[nodiscard]] std::array<float, 4> snap_quat(const std::array<float, 4>& q) noexcept;

// ---- bit stream -------------------------------------------------------------------------
// Bits are written LSB-first into bytes; the encoding is identical on every host.
class BitWriter {
 public:
  explicit BitWriter(std::span<std::uint8_t> buffer) noexcept : buffer_(buffer) {}
  // bits in [1, 64]; value is masked to `bits`. Overflow leaves the writer unchanged.
  [[nodiscard]] Result<void> write(std::uint64_t value, unsigned bits) noexcept;
  [[nodiscard]] std::size_t bits_written() const noexcept { return bit_pos_; }
  [[nodiscard]] std::size_t bytes_written() const noexcept { return (bit_pos_ + 7u) / 8u; }

 private:
  std::span<std::uint8_t> buffer_;
  std::size_t bit_pos_ = 0;
};

class BitReader {
 public:
  explicit BitReader(std::span<const std::uint8_t> buffer) noexcept : buffer_(buffer) {}
  [[nodiscard]] Result<std::uint64_t> read(unsigned bits) noexcept;
  [[nodiscard]] std::size_t bits_read() const noexcept { return bit_pos_; }

 private:
  std::span<const std::uint8_t> buffer_;
  std::size_t bit_pos_ = 0;
};

// Worst case: 64-bit tick + 16 poses * (3*32 + 2 + 3*16) bits = 2400 bits = 300 bytes.
inline constexpr std::size_t kSnapshotMaxBytes = 320;

[[nodiscard]] Result<std::size_t> serialize(const InputSnapshot& snapshot, const ActionMap& map,
                                            std::span<std::uint8_t> out) noexcept;
[[nodiscard]] Result<InputSnapshot> deserialize(std::span<const std::uint8_t> bytes, const ActionMap& map) noexcept;

// ---- haptics ----------------------------------------------------------------------------
struct HapticCommand {
  Device device = Device::Gamepad;
  float amplitude = 0.f;     // clamped to [0, 1]; NaN -> 0
  float frequency_hz = 0.f;  // 0 = device default; negative/NaN -> 0
  std::uint32_t duration_ms = 0;
};

// ---- input system -----------------------------------------------------------------------
class InputSystem {
 public:
  explicit InputSystem(const ActionMap& map) noexcept;

  [[nodiscard]] ContextStack& contexts() noexcept { return contexts_; }
  [[nodiscard]] const ActionMap& actions() const noexcept { return map_; }

  // Queue full -> CapacityExceeded and the event is dropped (counted). NaN/Inf values are
  // replaced by 0 (counted): one bad device must not poison the simulation.
  [[nodiscard]] Result<void> push_event(const InputEvent& event) noexcept;

  // Consumes queued events with timestamp <= tick_time_ns in arrival order; later events stay
  // queued for a later tick. Action state is level-triggered (holds until changed).
  [[nodiscard]] InputSnapshot sample(std::uint64_t tick_time_ns) noexcept;

  [[nodiscard]] Result<void> queue_haptic(const HapticCommand& command) noexcept;
  // Moves up to out.size() queued commands into `out`, oldest first; returns how many.
  [[nodiscard]] std::size_t drain_haptics(std::span<HapticCommand> out) noexcept;

  [[nodiscard]] std::size_t pending_events() const noexcept { return queued_; }
  [[nodiscard]] std::uint64_t dropped_events() const noexcept { return dropped_; }
  [[nodiscard]] std::uint64_t sanitized_values() const noexcept { return sanitized_; }
  [[nodiscard]] std::uint64_t unrouted_events() const noexcept { return unrouted_; }

 private:
  void apply(const InputEvent& event) noexcept;

  ActionMap map_;
  ContextStack contexts_;
  std::array<InputEvent, kEventQueueCapacity> queue_{};
  std::size_t queued_ = 0;
  std::array<std::array<float, 7>, kMaxActions> state_{};
  std::array<HapticCommand, kHapticQueueCapacity> haptics_{};
  std::size_t haptic_count_ = 0;
  std::uint64_t dropped_ = 0;
  std::uint64_t sanitized_ = 0;
  std::uint64_t unrouted_ = 0;
};

// ---- device backends --------------------------------------------------------------------
class IInputBackend {
 public:
  virtual ~IInputBackend() = default;
  // Pushes every event the device produced since the last poll, stamped at delivery time.
  [[nodiscard]] virtual Result<void> poll(InputSystem& system) noexcept = 0;
  virtual void apply_haptics(std::span<const HapticCommand> commands) noexcept = 0;

 protected:
  IInputBackend() = default;
  IInputBackend(const IInputBackend&) = default;
  IInputBackend& operator=(const IInputBackend&) = default;
  IInputBackend(IInputBackend&&) = default;
  IInputBackend& operator=(IInputBackend&&) = default;
};

// Headless backend: produces no events, swallows haptics (counted for tests).
class NullInput final : public IInputBackend {
 public:
  [[nodiscard]] Result<void> poll(InputSystem& /*system*/) noexcept override { return {}; }
  void apply_haptics(std::span<const HapticCommand> commands) noexcept override { haptics_applied_ += commands.size(); }
  [[nodiscard]] std::uint64_t haptics_applied() const noexcept { return haptics_applied_; }

 private:
  std::uint64_t haptics_applied_ = 0;
};

// ---- replay input scripts ----------------------------------------------------------------
// Text format, one entry per line: "<tick> <action> <value>"; '#' starts a comment.
struct ScriptEntry {
  std::uint32_t tick = 0;
  ActionId action = 0;
  float value = 0.f;
};

// On ParseError/NotFound, *error_line (if given) receives the 1-based offending line.
// Entries are returned stably sorted by tick.
[[nodiscard]] Result<std::vector<ScriptEntry>> parse_input_script(std::string_view text, const ActionMap& map,
                                                                  std::uint32_t* error_line = nullptr);

}  // namespace engine::input
