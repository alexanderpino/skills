#include <engine/audio/audio.h>

#include <algorithm>
#include <array>
#include <cmath>

namespace engine::audio {

using core::ErrorCode;
using core::make_error;

Result<void> NullAudio::start(const AudioFormat& format) noexcept {
  if (format.sample_rate < 8000 || format.sample_rate > 192000 || format.channels == 0 || format.channels > 8) {
    return make_error(ErrorCode::InvalidArgument, "NullAudio: unsupported format");
  }
  format_ = format;
  started_ = true;
  return {};
}

Result<VoiceId> NullAudio::play(const VoiceDesc& voice) noexcept {
  if (!started_) {
    return make_error(ErrorCode::InvalidState, "NullAudio: play before start");
  }
  if (voice.length_frames == 0) {
    return make_error(ErrorCode::InvalidArgument, "NullAudio: voice length 0");
  }
  VoiceState s{voice, 0};
  s.desc.gain = std::isfinite(voice.gain) ? std::clamp(voice.gain, 0.f, 4.f) : 0.f;
  return voices_.acquire(s);
}

Result<void> NullAudio::stop(VoiceId voice) noexcept { return voices_.release(voice); }

Result<void> NullAudio::mix(std::span<float> out, std::uint32_t frames) noexcept {
  if (!started_) {
    return make_error(ErrorCode::InvalidState, "NullAudio: mix before start");
  }
  const std::uint64_t samples = static_cast<std::uint64_t>(frames) * format_.channels;
  if (samples > out.size()) {
    return make_error(ErrorCode::InvalidArgument, "NullAudio: output span too small");
  }
  std::fill_n(out.begin(), static_cast<std::size_t>(samples), 0.f);
  // Advance voices exactly as a real mixer would, then retire finished one-shots.
  std::array<VoiceId, kMaxVoices> finished{};
  std::size_t nfinished = 0;
  voices_.for_each_alive([&](VoiceId id, VoiceState& v) {
    v.cursor += frames;
    if (v.cursor >= v.desc.length_frames) {
      if (v.desc.loop) {
        v.cursor %= v.desc.length_frames;
      } else {
        finished[nfinished++] = id;
      }
    }
  });
  for (std::size_t i = 0; i < nfinished; ++i) {
    (void)voices_.release(finished[i]);
  }
  frames_mixed_ += frames;
  return {};
}

std::uint32_t NullAudio::voice_count() const noexcept { return static_cast<std::uint32_t>(voices_.size()); }

}  // namespace engine::audio
