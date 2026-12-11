#pragma once
// Audio seam. The mixer pulls interleaved float frames; voices are generational handles so a
// stopped voice id can never silence a newer voice that reused its slot.
// NullAudio mixes deterministic silence and tracks voice lifetimes exactly like a real mixer
// would, so gameplay code that starts/stops sounds is testable headless.

#include <cstddef>
#include <cstdint>
#include <span>

#include <engine/core/handle.h>
#include <engine/core/result.h>

namespace engine::audio {

using core::Result;

struct VoiceTag;
using VoiceId = core::Handle<VoiceTag>;

inline constexpr std::size_t kMaxVoices = 32;

struct AudioFormat {
  std::uint32_t sample_rate = 48000;  // accepted: 8000..192000
  std::uint32_t channels = 2;         // accepted: 1..8
};

struct VoiceDesc {
  std::uint32_t clip_id = 0;
  float gain = 1.f;                 // clamped to [0, 4]; NaN -> 0
  std::uint64_t length_frames = 0;  // 0 is rejected: a voice must have a length
  bool loop = false;
};

class IAudio {
 public:
  virtual ~IAudio() = default;
  [[nodiscard]] virtual Result<void> start(const AudioFormat& format) noexcept = 0;
  [[nodiscard]] virtual Result<VoiceId> play(const VoiceDesc& voice) noexcept = 0;
  [[nodiscard]] virtual Result<void> stop(VoiceId voice) noexcept = 0;
  // Writes frames * channels interleaved samples into out[0 .. frames*channels).
  [[nodiscard]] virtual Result<void> mix(std::span<float> out, std::uint32_t frames) noexcept = 0;
  [[nodiscard]] virtual std::uint32_t voice_count() const noexcept = 0;

 protected:
  IAudio() = default;
  IAudio(const IAudio&) = default;
  IAudio& operator=(const IAudio&) = default;
  IAudio(IAudio&&) = default;
  IAudio& operator=(IAudio&&) = default;
};

// Per-voice mixer state. Namespace scope (not nested in NullAudio) so it is a complete type with
// its default member initialisers when HandlePool checks default-constructibility.
struct VoiceState {
  VoiceDesc desc{};
  std::uint64_t cursor = 0;
};

class NullAudio final : public IAudio {
 public:
  [[nodiscard]] Result<void> start(const AudioFormat& format) noexcept override;
  [[nodiscard]] Result<VoiceId> play(const VoiceDesc& voice) noexcept override;
  [[nodiscard]] Result<void> stop(VoiceId voice) noexcept override;
  [[nodiscard]] Result<void> mix(std::span<float> out, std::uint32_t frames) noexcept override;
  [[nodiscard]] std::uint32_t voice_count() const noexcept override;
  [[nodiscard]] std::uint64_t frames_mixed() const noexcept { return frames_mixed_; }

 private:
  core::HandlePool<VoiceTag, VoiceState, kMaxVoices> voices_;
  AudioFormat format_{};
  bool started_ = false;
  std::uint64_t frames_mixed_ = 0;
};

}  // namespace engine::audio
