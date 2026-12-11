#include <engine/input/input.h>

#include <algorithm>
#include <charconv>
#include <cmath>
#include <limits>

namespace engine::input {
namespace {

using core::ErrorCode;
using core::make_error;

constexpr double kAxisScale = 32767.0;
constexpr double kPositionScale = 1024.0;
constexpr double kInvSqrt2 = 0.70710678118654752440;
constexpr double kQuatScale = 32767.0 / kInvSqrt2;

bool finite(float v) noexcept { return std::isfinite(v); }

// llround on a pre-clamped double: exact and independent of the FP rounding mode.
std::int64_t round_clamped(double v, double lo, double hi) noexcept {
  if (v != v) {
    return 0;
  }
  return std::llround(std::clamp(v, lo, hi));
}

std::size_t bits_for(ActionType t) noexcept {
  switch (t) {
    case ActionType::Bool: return 1;
    case ActionType::Axis1D: return 16;
    case ActionType::Axis2D: return 32;
    case ActionType::Pose6DoF: return 3 * 32 + 2 + 3 * 16;
  }
  return 0;
}

std::array<float, 7> default_state(ActionType t) noexcept {
  std::array<float, 7> v{};
  if (t == ActionType::Pose6DoF) {
    v[6] = 1.f;  // identity orientation
  }
  return v;
}

// Re-applies the wire grid to one action's values (see header: snap at the sample boundary).
void snap(ActionType t, std::array<float, 7>& v) noexcept {
  switch (t) {
    case ActionType::Bool: v[0] = v[0] > 0.5f ? 1.f : 0.f; break;
    case ActionType::Axis1D: v[0] = dequantize_axis(quantize_axis(v[0])); break;
    case ActionType::Axis2D:
      v[0] = dequantize_axis(quantize_axis(v[0]));
      v[1] = dequantize_axis(quantize_axis(v[1]));
      break;
    case ActionType::Pose6DoF: {
      for (std::size_t i = 0; i < 3; ++i) {
        v[i] = dequantize_position(quantize_position(v[i]));
      }
      const auto q = snap_quat({v[3], v[4], v[5], v[6]});
      std::copy(q.begin(), q.end(), v.begin() + 3);
      break;
    }
  }
}

}  // namespace

// ---- ActionMap / contexts ----------------------------------------------------------------

Result<ActionId> ActionMap::add(std::string_view name, ActionType type) noexcept {
  if (name.empty()) {
    return make_error(ErrorCode::InvalidArgument, "ActionMap: empty action name");
  }
  if (find(name)) {
    return make_error(ErrorCode::InvalidArgument, "ActionMap: duplicate action name");
  }
  if (count_ >= kMaxActions) {
    return make_error(ErrorCode::CapacityExceeded, "ActionMap: too many actions");
  }
  names_[count_] = name;
  types_[count_] = type;
  return static_cast<ActionId>(count_++);
}

Result<ActionId> ActionMap::find(std::string_view name) const noexcept {
  for (std::size_t i = 0; i < count_; ++i) {
    if (names_[i] == name) {
      return static_cast<ActionId>(i);
    }
  }
  return make_error(ErrorCode::NotFound, "ActionMap: unknown action");
}

Result<void> InputContext::bind(Device device, std::uint16_t control, ActionId action, std::uint8_t slot) noexcept {
  if (device >= Device::Count || action >= kMaxActions || slot > 1) {
    return make_error(ErrorCode::InvalidArgument, "InputContext: invalid binding");
  }
  if (lookup(device, control)) {
    return make_error(ErrorCode::InvalidArgument, "InputContext: control already bound in this context");
  }
  if (count_ >= kMaxBindingsPerContext) {
    return make_error(ErrorCode::CapacityExceeded, "InputContext: too many bindings");
  }
  bindings_[count_++] = Binding{device, control, action, slot};
  return {};
}

std::optional<RoutedControl> InputContext::lookup(Device device, std::uint16_t control) const noexcept {
  for (std::size_t i = 0; i < count_; ++i) {
    if (bindings_[i].device == device && bindings_[i].control == control) {
      return RoutedControl{bindings_[i].action, bindings_[i].slot};
    }
  }
  return std::nullopt;
}

Result<void> ContextStack::push(const InputContext& context) noexcept {
  if (count_ >= kMaxContextDepth) {
    return make_error(ErrorCode::CapacityExceeded, "ContextStack: too deep");
  }
  stack_[count_++] = &context;
  return {};
}

Result<void> ContextStack::pop() noexcept {
  if (count_ == 0) {
    return make_error(ErrorCode::InvalidState, "ContextStack: pop on empty stack");
  }
  stack_[--count_] = nullptr;
  return {};
}

std::optional<RoutedControl> ContextStack::route(Device device, std::uint16_t control) const noexcept {
  for (std::size_t i = count_; i > 0; --i) {
    if (auto r = stack_[i - 1]->lookup(device, control)) {
      return r;
    }
  }
  return std::nullopt;
}

Pose InputSnapshot::pose(ActionId a) const noexcept {
  Pose p;
  if (a < kMaxActions) {
    p.position = {values[a][0], values[a][1], values[a][2]};
    p.orientation = {values[a][3], values[a][4], values[a][5], values[a][6]};
  }
  return p;
}

// ---- quantization ---------------------------------------------------------------------------

std::int16_t quantize_axis(float v) noexcept {
  return static_cast<std::int16_t>(round_clamped(static_cast<double>(v) * kAxisScale, -kAxisScale, kAxisScale));
}

float dequantize_axis(std::int16_t q) noexcept {
  const double d = std::max(static_cast<double>(q), -kAxisScale) / kAxisScale;
  return static_cast<float>(d);
}

std::int32_t quantize_position(float metres) noexcept {
  constexpr double lo = static_cast<double>(std::numeric_limits<std::int32_t>::min());
  constexpr double hi = static_cast<double>(std::numeric_limits<std::int32_t>::max());
  return static_cast<std::int32_t>(round_clamped(static_cast<double>(metres) * kPositionScale, lo, hi));
}

float dequantize_position(std::int32_t q) noexcept {
  return static_cast<float>(static_cast<double>(q) / kPositionScale);
}

namespace {

// Smallest-three encode without the canonical repair: normalise (unless already unit), pick the
// first index with the strictly greatest |component|, flip the sign so it is positive, round the
// other three.
PackedQuat encode_quat_raw(const std::array<float, 4>& q) noexcept {
  std::array<double, 4> d{};
  double norm2 = 0.0;
  for (std::size_t i = 0; i < 4; ++i) {
    d[i] = static_cast<double>(q[i]);
    norm2 += d[i] * d[i];
  }
  if (!(norm2 > 1e-12) || !std::isfinite(norm2)) {
    return PackedQuat{};  // identity
  }
  // Already-unit input (e.g. a decoded quaternion) is not renormalised, so decode->encode is stable.
  if (std::fabs(norm2 - 1.0) > 1e-5) {
    const double inv = 1.0 / std::sqrt(norm2);
    for (auto& c : d) {
      c *= inv;
    }
  }
  std::uint8_t largest = 0;
  for (std::uint8_t i = 1; i < 4; ++i) {
    if (std::fabs(d[i]) > std::fabs(d[largest])) {
      largest = i;
    }
  }
  const double sign = d[largest] < 0.0 ? -1.0 : 1.0;
  PackedQuat p;
  p.largest = largest;
  std::size_t out = 0;
  for (std::uint8_t i = 0; i < 4; ++i) {
    if (i != largest) {
      p.rest[out++] = static_cast<std::int16_t>(round_clamped(sign * d[i] * kQuatScale, -32767.0, 32767.0));
    }
  }
  return p;
}

}  // namespace

PackedQuat quantize_quat(const std::array<float, 4>& q) noexcept {
  // Canonical form: every returned p satisfies encode_quat_raw(dequantize_quat(p)) == p, hence
  // quantize_quat(dequantize_quat(p)) == p and snap_quat is idempotent. The raw encode breaks this
  // only at a near tie for "largest": rounding the others can leave the rebuilt component
  // sqrt(1 - sum) a few 1/kQuatScale below a rival, so the decoded value re-encodes with the
  // rival's index (the 2-cycle a held XR pose showed). Repair: shrink the rival's stored |value| by
  // one step; that lowers the rival by 1/kQuatScale and raises the rebuilt component. Each pass
  // strictly lowers sum|rest|, so the loop ends (all-zero rest decodes to a unit axis, which
  // re-encodes to itself); a near tie needs 1-3 passes, and the error added stays below
  // 3/kQuatScale (about 6.5e-5 per component).
  PackedQuat p = encode_quat_raw(q);
  for (;;) {
    const PackedQuat again = encode_quat_raw(dequantize_quat(p));
    if (again.largest == p.largest) {
      // The three stored values always survive the float round trip (16 significant bits in a
      // 24-bit mantissa, no renormalisation for unit input), so this is the fixed point.
      return p;
    }
    const std::size_t slot = again.largest < p.largest ? again.largest : again.largest - 1u;
    std::int16_t& r = p.rest[slot];
    if (r == 0) {
      return p;  // unreachable for unit input (rebuilt component >= 1/2 > 0); guards the loop
    }
    r = static_cast<std::int16_t>(r > 0 ? r - 1 : r + 1);
  }
}

std::array<float, 4> dequantize_quat(const PackedQuat& p) noexcept {
  const std::uint8_t largest = p.largest & 3u;
  std::array<double, 4> d{};
  double sum = 0.0;
  std::size_t in = 0;
  for (std::uint8_t i = 0; i < 4; ++i) {
    if (i != largest) {
      d[i] = static_cast<double>(p.rest[in++]) / kQuatScale;
      sum += d[i] * d[i];
    }
  }
  d[largest] = std::sqrt(std::max(0.0, 1.0 - sum));
  return {static_cast<float>(d[0]), static_cast<float>(d[1]), static_cast<float>(d[2]), static_cast<float>(d[3])};
}

std::array<float, 4> snap_quat(const std::array<float, 4>& q) noexcept {
  // quantize_quat returns canonical encodings, so one round trip is already a fixed point.
  return dequantize_quat(quantize_quat(q));
}

// ---- bit stream -------------------------------------------------------------------------------

Result<void> BitWriter::write(std::uint64_t value, unsigned bits) noexcept {
  if (bits == 0 || bits > 64) {
    return make_error(ErrorCode::InvalidArgument, "BitWriter: bit count must be 1..64");
  }
  if (bit_pos_ + bits > buffer_.size() * 8u) {
    return make_error(ErrorCode::CapacityExceeded, "BitWriter: buffer full");
  }
  if (bits < 64) {
    value &= (std::uint64_t{1} << bits) - 1u;
  }
  for (unsigned i = 0; i < bits; ++i) {
    const std::size_t pos = bit_pos_ + i;
    const auto bit = static_cast<std::uint8_t>((value >> i) & 1u);
    auto& byte = buffer_[pos / 8u];
    const auto mask = static_cast<std::uint8_t>(1u << (pos % 8u));
    byte = static_cast<std::uint8_t>(bit != 0 ? (byte | mask) : (byte & ~mask));
  }
  bit_pos_ += bits;
  return {};
}

Result<std::uint64_t> BitReader::read(unsigned bits) noexcept {
  if (bits == 0 || bits > 64) {
    return make_error(ErrorCode::InvalidArgument, "BitReader: bit count must be 1..64");
  }
  if (bit_pos_ + bits > buffer_.size() * 8u) {
    return make_error(ErrorCode::OutOfRange, "BitReader: read past end");
  }
  std::uint64_t v = 0;
  for (unsigned i = 0; i < bits; ++i) {
    const std::size_t pos = bit_pos_ + i;
    const auto bit = static_cast<std::uint64_t>((static_cast<unsigned>(buffer_[pos / 8u]) >> (pos % 8u)) & 1u);
    v |= bit << i;
  }
  bit_pos_ += bits;
  return v;
}

namespace {

std::uint64_t u16_bits(std::int16_t v) noexcept { return static_cast<std::uint16_t>(v); }
std::uint64_t u32_bits(std::int32_t v) noexcept { return static_cast<std::uint32_t>(v); }
std::int16_t from_u16(std::uint64_t v) noexcept { return static_cast<std::int16_t>(static_cast<std::uint16_t>(v)); }
std::int32_t from_u32(std::uint64_t v) noexcept { return static_cast<std::int32_t>(static_cast<std::uint32_t>(v)); }

}  // namespace

Result<std::size_t> serialize(const InputSnapshot& snapshot, const ActionMap& map, std::span<std::uint8_t> out) noexcept {
  std::size_t needed_bits = 64;
  for (std::size_t a = 0; a < map.size(); ++a) {
    needed_bits += bits_for(map.type(static_cast<ActionId>(a)));
  }
  if (out.size() * 8u < needed_bits) {
    return make_error(ErrorCode::CapacityExceeded, "serialize: output buffer too small");
  }
  std::fill(out.begin(), out.end(), std::uint8_t{0});
  BitWriter w(out);
  // Every write below is pre-sized by needed_bits, so failures are impossible; checked anyway.
  bool ok = w.write(snapshot.tick_time_ns, 64).has_value();
  for (std::size_t a = 0; a < map.size(); ++a) {
    const auto& v = snapshot.values[a];
    switch (map.type(static_cast<ActionId>(a))) {
      case ActionType::Bool: ok = ok && w.write(v[0] > 0.5f ? 1u : 0u, 1).has_value(); break;
      case ActionType::Axis1D: ok = ok && w.write(u16_bits(quantize_axis(v[0])), 16).has_value(); break;
      case ActionType::Axis2D:
        ok = ok && w.write(u16_bits(quantize_axis(v[0])), 16).has_value();
        ok = ok && w.write(u16_bits(quantize_axis(v[1])), 16).has_value();
        break;
      case ActionType::Pose6DoF: {
        for (std::size_t i = 0; i < 3; ++i) {
          ok = ok && w.write(u32_bits(quantize_position(v[i])), 32).has_value();
        }
        const PackedQuat p = quantize_quat({v[3], v[4], v[5], v[6]});
        ok = ok && w.write(p.largest, 2).has_value();
        for (const auto r : p.rest) {
          ok = ok && w.write(u16_bits(r), 16).has_value();
        }
        break;
      }
    }
  }
  if (!ok) {
    return make_error(ErrorCode::InvalidState, "serialize: bit writer failed");
  }
  return w.bytes_written();
}

Result<InputSnapshot> deserialize(std::span<const std::uint8_t> bytes, const ActionMap& map) noexcept {
  BitReader r(bytes);
  InputSnapshot s;
  auto tick = r.read(64);
  if (!tick) {
    return engine::unexpected(tick.error());
  }
  s.tick_time_ns = *tick;
  for (std::size_t a = 0; a < map.size(); ++a) {
    auto& v = s.values[a];
    v = default_state(map.type(static_cast<ActionId>(a)));
    switch (map.type(static_cast<ActionId>(a))) {
      case ActionType::Bool: {
        auto b = r.read(1);
        if (!b) {
          return engine::unexpected(b.error());
        }
        v[0] = *b != 0 ? 1.f : 0.f;
        break;
      }
      case ActionType::Axis1D:
      case ActionType::Axis2D: {
        const std::size_t n = map.type(static_cast<ActionId>(a)) == ActionType::Axis1D ? 1 : 2;
        for (std::size_t i = 0; i < n; ++i) {
          auto q = r.read(16);
          if (!q) {
            return engine::unexpected(q.error());
          }
          v[i] = dequantize_axis(from_u16(*q));
        }
        break;
      }
      case ActionType::Pose6DoF: {
        for (std::size_t i = 0; i < 3; ++i) {
          auto q = r.read(32);
          if (!q) {
            return engine::unexpected(q.error());
          }
          v[i] = dequantize_position(from_u32(*q));
        }
        PackedQuat p;
        auto largest = r.read(2);
        if (!largest) {
          return engine::unexpected(largest.error());
        }
        p.largest = static_cast<std::uint8_t>(*largest);
        for (auto& c : p.rest) {
          auto q = r.read(16);
          if (!q) {
            return engine::unexpected(q.error());
          }
          c = from_u16(*q);
        }
        const auto quat = dequantize_quat(p);
        std::copy(quat.begin(), quat.end(), v.begin() + 3);
        break;
      }
    }
  }
  return s;
}

// ---- InputSystem ----------------------------------------------------------------------------

InputSystem::InputSystem(const ActionMap& map) noexcept : map_(map) {
  for (std::size_t a = 0; a < map_.size(); ++a) {
    state_[a] = default_state(map_.type(static_cast<ActionId>(a)));
  }
}

Result<void> InputSystem::push_event(const InputEvent& event) noexcept {
  if (queued_ >= kEventQueueCapacity) {
    ++dropped_;
    return make_error(ErrorCode::CapacityExceeded, "InputSystem: event queue full");
  }
  InputEvent e = event;
  for (auto& v : e.value) {
    if (!finite(v)) {
      v = 0.f;
      ++sanitized_;
    }
  }
  queue_[queued_++] = e;
  return {};
}

void InputSystem::apply(const InputEvent& e) noexcept {
  const auto routed = contexts_.route(e.device, e.control);
  if (!routed || routed->action >= map_.size()) {
    ++unrouted_;
    return;
  }
  auto& v = state_[routed->action];
  switch (map_.type(routed->action)) {
    case ActionType::Bool: v[0] = e.value[0] > 0.5f ? 1.f : 0.f; break;
    case ActionType::Axis1D: v[0] = e.value[0]; break;
    case ActionType::Axis2D:
      v[0] = e.value[0];
      v[1] = e.value[1];
      break;
    case ActionType::Pose6DoF:
      if (routed->slot == 0) {
        std::copy_n(e.value.begin(), 3, v.begin());
      } else {
        std::copy_n(e.value.begin(), 4, v.begin() + 3);
      }
      break;
  }
}

InputSnapshot InputSystem::sample(std::uint64_t tick_time_ns) noexcept {
  std::size_t kept = 0;
  for (std::size_t i = 0; i < queued_; ++i) {
    if (queue_[i].timestamp_ns <= tick_time_ns) {
      apply(queue_[i]);
    } else {
      queue_[kept++] = queue_[i];  // stable: later events keep their arrival order
    }
  }
  queued_ = kept;
  InputSnapshot s;
  s.tick_time_ns = tick_time_ns;
  for (std::size_t a = 0; a < map_.size(); ++a) {
    snap(map_.type(static_cast<ActionId>(a)), state_[a]);
    s.values[a] = state_[a];
  }
  return s;
}

Result<void> InputSystem::queue_haptic(const HapticCommand& command) noexcept {
  if (command.device >= Device::Count) {
    return make_error(ErrorCode::InvalidArgument, "InputSystem: invalid haptic device");
  }
  if (haptic_count_ >= kHapticQueueCapacity) {
    return make_error(ErrorCode::CapacityExceeded, "InputSystem: haptic queue full");
  }
  HapticCommand c = command;
  c.amplitude = finite(c.amplitude) ? std::clamp(c.amplitude, 0.f, 1.f) : 0.f;
  c.frequency_hz = (finite(c.frequency_hz) && c.frequency_hz > 0.f) ? c.frequency_hz : 0.f;
  haptics_[haptic_count_++] = c;
  return {};
}

std::size_t InputSystem::drain_haptics(std::span<HapticCommand> out) noexcept {
  const std::size_t n = std::min(out.size(), haptic_count_);
  std::copy_n(haptics_.begin(), n, out.begin());
  std::copy(haptics_.begin() + static_cast<std::ptrdiff_t>(n),
            haptics_.begin() + static_cast<std::ptrdiff_t>(haptic_count_), haptics_.begin());
  haptic_count_ -= n;
  return n;
}

// ---- script parsing ---------------------------------------------------------------------------

Result<std::vector<ScriptEntry>> parse_input_script(std::string_view text, const ActionMap& map,
                                                    std::uint32_t* error_line) {
  std::vector<ScriptEntry> entries;
  std::uint32_t line_no = 0;
  auto fail = [&](core::ErrorCode code, const char* what) -> Result<std::vector<ScriptEntry>> {
    if (error_line != nullptr) {
      *error_line = line_no;
    }
    return make_error(code, what);
  };
  while (!text.empty()) {
    ++line_no;
    const std::size_t eol = text.find('\n');
    std::string_view line = text.substr(0, eol);
    text = eol == std::string_view::npos ? std::string_view{} : text.substr(eol + 1);
    if (const auto hash = line.find('#'); hash != std::string_view::npos) {
      line = line.substr(0, hash);
    }
    // Split on spaces/tabs/CR into at most three fields.
    std::array<std::string_view, 3> fields{};
    std::size_t nfields = 0;
    std::size_t pos = 0;
    while (pos < line.size()) {
      while (pos < line.size() && (line[pos] == ' ' || line[pos] == '\t' || line[pos] == '\r')) {
        ++pos;
      }
      if (pos >= line.size()) {
        break;
      }
      std::size_t end = pos;
      while (end < line.size() && line[end] != ' ' && line[end] != '\t' && line[end] != '\r') {
        ++end;
      }
      if (nfields == fields.size()) {
        return fail(ErrorCode::ParseError, "input script: more than three fields");
      }
      fields[nfields++] = line.substr(pos, end - pos);
      pos = end;
    }
    if (nfields == 0) {
      continue;
    }
    if (nfields != 3) {
      return fail(ErrorCode::ParseError, "input script: expected '<tick> <action> <value>'");
    }
    ScriptEntry entry;
    const auto t = std::from_chars(fields[0].data(), fields[0].data() + fields[0].size(), entry.tick);
    if (t.ec != std::errc{} || t.ptr != fields[0].data() + fields[0].size()) {
      return fail(ErrorCode::ParseError, "input script: tick must be an unsigned 32-bit integer");
    }
    auto action = map.find(fields[1]);
    if (!action) {
      return fail(ErrorCode::NotFound, "input script: unknown action name");
    }
    entry.action = *action;
    const auto v = std::from_chars(fields[2].data(), fields[2].data() + fields[2].size(), entry.value);
    if (v.ec != std::errc{} || v.ptr != fields[2].data() + fields[2].size() || !finite(entry.value)) {
      return fail(ErrorCode::ParseError, "input script: value must be a finite number");
    }
    entries.push_back(entry);
  }
  std::stable_sort(entries.begin(), entries.end(),
                   [](const ScriptEntry& a, const ScriptEntry& b) { return a.tick < b.tick; });
  return entries;
}

}  // namespace engine::input
