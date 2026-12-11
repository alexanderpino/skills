# Audio and Spatial DSP — Blueprint

> **Load when** a milestone lists `audio-and-spatial-dsp`: mixer/bus graph, voice management, 3D spatialization,
> HRTF/ambisonics, occlusion and reverb, ducking/snapshots/RTPC, streaming, split-screen listeners, XR audio. Gates:
> `unit`, `tsan` (game↔audio thread rings), `perf` (offline render cost per block), `asset_lint` (PCM `.wav` rules),
> `replay` (audio must not change the sim hash). **Module paths** `engine/audio/` · **Tiers** all (tier1 miniaudio
> device/decoder + small bus graph; tier2 own DSP DAG + HRTF option; tier3 own DAG or licensed middleware adapter,
> propagation, ambisonics) · **Prerequisite blueprints** `core-memory-and-cpp23`, `jobs-and-threading` (I/O pool),
> `world-ecs-and-lwc` (emitters/listeners as components, camera-relative positions).

Audio is presentation (reads extracted emitters/listeners/events, never writes sim state) and hard real-time (one
missed callback = an audible click). Build on the M0 seam (`IAudio::start/play/stop/mix`, `VoiceId =
Handle<VoiceTag>`, `NullAudio`): the mixer implements `mix()`, driven by a device callback or the offline renderer.

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| tier1_indie (`2d_*`, `puzzle_casual`) | miniaudio 0.11.x device + decoder, own DSP DAG limited to voices → buses → master, equal-power pan | `ma_engine` directly (rung 2, by ADR) when the game needs only play/stop/volume/pan and ≤ 32 voices | miniaudio node graph |
| tier2_aa (shooter, action, ARPG, racing) | own DSP DAG, distance curves + Doppler + occlusion LPF, FDN reverb, ducking/snapshots/RTPC, streaming | HRTF when headphone output is a product requirement or `xr_mode != none`; ambisonic beds when > 8 ambient emitters overlap | miniaudio node graph |
| tier3_aaa | own DAG + portal propagation + per-band materials + FOA/3OA beds, or a licensed middleware adapter behind `IAudio` | middleware when sound designers already author in it and a licence exists (ADR); never a hard dependency at M0 | own DAG without propagation |
| XR (any tier) | HRTF binaural for point sources + head-tracked FOA ambience, listener = late-latched head pose | — | stereo equal-power pan (loses elevation cues) |
| split-screen (`2_5d_isometric_arpg`, `racing_sim` couch modes) | multi-listener, nearest-listener attenuation, single shared mix | per-listener outputs only with separate physical outputs | single listener at the centroid |

## 1. Threads, real-time rules, lock-free rings

```
 game thread (after extract)                          I/O pool (jobs-and-threading)
   AudioWorld: emitters, listeners, RTPC, events        decode (miniaudio ma_decoder) → per-stream ring (2 s)
        │ SpscRing<AudioCmd>  (lock-free, single producer)        │ SPSC per stream
        ▼                                                         ▼
 audio thread = device callback (or offline renderer), fixed block B frames
   drain cmds → voices (virtualise / steal / de-click fade) → per-voice DSP (resample, occlusion LPF, gain, pan/HRTF)
   → DSP DAG (flat schedule) → master limiter → device buffer
        │ SpscRing<AudioEvent> back: voice ended / virtualised / underrun / retired graph pointer
```

- Period `= B / f_s`: 128 frames @ 48 kHz = 2.667 ms, 256 = 5.333 ms, 480 = 10 ms; `render_p99 ≤ 0.5 × period`
  (headroom rule, ADR-tunable). In the callback: no allocation, no locks (no mutex, no `std::shared_ptr` release), no
  syscalls/file I/O/logging/exceptions; `HOT_PATH_SCOPE()`; denormals off (miniaudio's default in its callback);
  all memory (voices, graph buffers, rings) reserved before `start()`.
- Game↔audio traffic only through single-producer/single-consumer lock-free rings of trivially-copyable commands;
  parameter changes are interpolated on the audio thread across one block (no zipper noise).
- Graph or bank changes: compile on the game thread, send the pointer through the ring, the audio thread swaps at a
  block boundary and sends the old pointer back; the game thread frees it. Nothing is ever freed on the audio thread.
- Fixed block: miniaudio fires fixed-size callbacks by default (`noFixedSizedCallback = false`); variable counts
  (other backends) render B-frame blocks into a carry buffer. Offline output = f(commands, B, f_s).

```cpp
// engine/audio/include/engine/audio/spsc_ring.h
#pragma once
#include <array>
#include <atomic>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <type_traits>
#include "engine/platform/platform.h"   // engine::pal::kCacheLineBytes (64, 128 on Apple silicon)

namespace engine::audio {
template <class T, std::size_t N>
class SpscRing {   // one producer thread, one consumer thread; wait-free push/pop
  static_assert(std::has_single_bit(N) && std::is_trivially_copyable_v<T>);
 public:
  bool push(const T& v) noexcept {                       // producer only; false = full (caller counts drops)
    const std::size_t h = head_.load(std::memory_order_relaxed);
    if (h - tail_.load(std::memory_order_acquire) == N) return false;
    buf_[h & (N - 1)] = v;
    head_.store(h + 1, std::memory_order_release);
    return true;
  }
  bool pop(T& out) noexcept {                            // consumer only; false = empty
    const std::size_t t = tail_.load(std::memory_order_relaxed);
    if (head_.load(std::memory_order_acquire) == t) return false;
    out = buf_[t & (N - 1)];
    tail_.store(t + 1, std::memory_order_release);
    return true;
  }
 private:
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::size_t> head_{0};
  alignas(engine::pal::kCacheLineBytes) std::atomic<std::size_t> tail_{0};
  alignas(engine::pal::kCacheLineBytes) std::array<T, N> buf_{};
};
enum class CmdType : std::uint8_t { Play, Stop, SetParam, SetBusGain, SetListener, SwapGraph };
struct AudioCmd {                                        // 32 B, trivially copyable
  CmdType type;
  std::uint8_t pad[3];
  std::uint32_t voice_index, voice_generation, param;    // generational VoiceId: stale commands are ignored
  float value;
  std::uint32_t reserved;
  std::uint64_t payload;                                 // clip id, fade samples, or graph pointer bits
};
static_assert(sizeof(AudioCmd) == 32 && std::is_trivially_copyable_v<AudioCmd>);
}  // namespace engine::audio
```

## 2. The DSP DAG (push-based, compiled to a flat schedule)

Nodes produce stereo float buffers; edges carry audio with a send gain. Leaves are voice-fed inputs (one-shot,
streamed, synth), interior nodes are effects, the sink is the master bus. The graph is compiled once per mix
configuration change into a topological order (Kahn, lowest ready index first ⇒ identical schedule for identical
input) — no virtual dispatch in the per-sample loop, a `switch` per node per block. Default bus tree, data-driven
from JSON at load: Master → Music, SFX, Voice/Dialogue, Ambience, UI; each bus has gain, optional compressor and a
reverb send. Mute/solo cost nothing in the mix loop: bus gain is multiplied into the voice post-pan gain.

```cpp
// engine/audio/include/engine/audio/dsp_graph.h
#pragma once
#include <algorithm>
#include <cstdint>
#include <functional>
#include <span>
#include <vector>
namespace engine::audio {
enum class DspKind : std::uint8_t { Input, Gain, Lowpass, Mix };   // Input: pre-filled by the voice mixer
struct DspNode { DspKind kind = DspKind::Mix; float param = 1.0f; float z[2] = {0.0f, 0.0f}; };   // gain or LPF coeff a
struct DspEdge { std::uint16_t from = 0, to = 0; float gain = 1.0f; };
struct CompiledGraph {                                  // built on the game thread, swapped in by pointer
  std::vector<DspNode> nodes;
  std::vector<DspEdge> edges;                           // sorted by `to`
  std::vector<std::uint32_t> first_edge;                // nodes.size() + 1 offsets into edges
  std::vector<std::uint16_t> order;                     // topological schedule
  std::vector<float> buffers;                           // nodes.size() × block_frames × 2 (interleaved stereo)
  std::uint32_t block_frames = 0;
  std::uint16_t output = 0;
};
// Game thread (allocates). False on empty graph, bad index, self-loop, cycle or zero block size.
inline bool compile_graph(std::span<const DspNode> nodes, std::span<const DspEdge> edges, std::uint16_t output,
                          std::uint32_t block_frames, CompiledGraph& g) {
  const std::size_t n = nodes.size();
  if (n == 0 || n > 0xFFFF || output >= n || block_frames == 0) return false;
  std::vector<std::uint32_t> indeg(n, 0);
  for (const DspEdge& e : edges) {
    if (e.from >= n || e.to >= n || e.from == e.to) return false;
    ++indeg[e.to];
  }
  g.nodes.assign(nodes.begin(), nodes.end());
  g.edges.assign(edges.begin(), edges.end());
  std::stable_sort(g.edges.begin(), g.edges.end(), [](const DspEdge& a, const DspEdge& b) { return a.to < b.to; });
  g.first_edge.assign(n + 1, 0);
  for (const DspEdge& e : g.edges) ++g.first_edge[e.to + 1u];
  for (std::size_t i = 0; i < n; ++i) g.first_edge[i + 1] += g.first_edge[i];
  std::vector<std::uint16_t> ready;                     // min-heap of ready node ids
  for (std::size_t i = 0; i < n; ++i) if (indeg[i] == 0) ready.push_back(std::uint16_t(i));
  std::make_heap(ready.begin(), ready.end(), std::greater<>{});
  g.order.clear();
  while (!ready.empty()) {
    std::pop_heap(ready.begin(), ready.end(), std::greater<>{});
    const std::uint16_t v = ready.back();
    ready.pop_back(), g.order.push_back(v);
    for (const DspEdge& e : edges)
      if (e.from == v && --indeg[e.to] == 0) { ready.push_back(e.to); std::push_heap(ready.begin(), ready.end(), std::greater<>{}); }
  }
  if (g.order.size() != n) return false;                // cycle
  g.buffers.assign(n * block_frames * 2u, 0.0f);
  g.block_frames = block_frames, g.output = output;
  return true;
}
// Audio thread: no allocation, no locks. Returns the master buffer for this block.
inline std::span<const float> render_graph(CompiledGraph& g) noexcept {
  const std::size_t len = std::size_t(g.block_frames) * 2u;
  for (const std::uint16_t v : g.order) {
    float* out = g.buffers.data() + std::size_t(v) * len;
    DspNode& node = g.nodes[v];
    if (node.kind != DspKind::Input) std::fill(out, out + len, 0.0f);
    for (std::uint32_t e = g.first_edge[v]; e < g.first_edge[v + 1u]; ++e) {
      const float* in = g.buffers.data() + std::size_t(g.edges[e].from) * len;
      for (std::size_t i = 0; i < len; ++i) out[i] += g.edges[e].gain * in[i];
    }
    if (node.kind == DspKind::Gain) {
      for (std::size_t i = 0; i < len; ++i) out[i] *= node.param;
    } else if (node.kind == DspKind::Lowpass) {         // one-pole: z += a·(x − z), per channel
      for (std::size_t i = 0; i < len; ++i) { float& z = node.z[i & 1u]; z += node.param * (out[i] - z); out[i] = z; }
    }
  }
  return {g.buffers.data() + std::size_t(g.output) * len, len};
}
}  // namespace engine::audio
```

One-pole LPF `a = 1 − e^(−2π·f_c / f_s)`; biquads (RBJ cookbook) for EQ. Compressor, FDN, convolution and HRTF nodes
follow the same contract: state in the node, buffers from the graph, no allocation in `render_graph`.

## 3. Device, decoder and middleware seams

- **miniaudio 0.11.x** (public domain or MIT-0) is the device + decoder layer (WASAPI/CoreAudio/ALSA/PulseAudio/
  AAudio; WAV/FLAC/MP3). Master header reads v0.11.26 (2026-10-31) at this build; plan §1 recorded 0.11.25. 0.12 will
  split the single header into `.c/.h` — pin the version in `vcpkg.json`, probe at build time before upgrading.
- Device: `ma_device_config_init(ma_device_type_playback)`, `playback.format = ma_format_f32`, `playback.channels =
  2`, `sampleRate = 48000`, `periodSizeInFrames = B`, `dataCallback`, `pUserData` → mixer; the callback
  `void(ma_device*, void* out, const void* in, ma_uint32 frames)` calls `Mixer::render(out, frames)`.
- `ma_node_graph` (rung 1) is lock-free only in `ma_node_graph_read_pcm_frames()`; attach/detach/uninit use
  spinlocks — graph edits stay off the audio thread there too. `ma_engine` (rung 2) adds sounds, groups,
  spatialization with `ma_attenuation_model_inverse` (≡ OpenAL `AL_INVERSE_DISTANCE_CLAMPED`) and Doppler.
- **Middleware seam**: FMOD/Wwise only as a licensed adapter implementing `IAudio` (C APIs wrapped, errors →
  `Result<T>`); engine, tests and CI never require it (legacy estimate for in-house AAA audio: ≥ 18 engineer-months).
  Headless: `NullAudio` (M0) for gameplay tests; an offline renderer pulls `mix()` in B-frame blocks (tests, perf).

## 4. Voice management: priority, virtualisation, voice stealing, de-click

- Pool sized from the audio budget (legacy start ~256, not a standard); separate budgets: decode, DSP, HRTF (16–64), ambience, music, UI, virtual.
- Score `score = importance − attenuation_dB − age_seconds × 0.5`; importance authored per asset (dialogue 10,
  weapon fire 8, footstep 3, ambient leaf 1). **Voice stealing**: pool full ⇒ if `score(new) > score(worst)`,
  fade the worst out and reuse its slot; else drop the request. Ties → lowest slot index (deterministic).
- **Virtualisation**: gain < −60 dB (`10^(−60/20) = 0.001`) ⇒ Virtual: decode/DSP suspended, playback position keeps advancing;
  back above −60 dB with a free or stealable slot ⇒ Active at the advanced position (long ambient loops, looping emitters).
- **De-click** fade on every steal and every stop: linear ramp to zero over `N = ceil(t_fade · f_s)` samples,
  `g[n] = 1 − (n + 1)/N`, n = 0..N−1. Default `t_fade` = 20 ms ⇒ N = 960 @ 48 kHz, 882 @ 44.1 kHz; configurable,
  never 0. The stolen tail plays in one of K reserved fade lanes (default K = 8) so the new voice starts in the same
  block (all lanes busy ⇒ the steal waits one block) with a fade-in `g[n] = (n + 1)/M`, M = `ceil(2 ms · f_s)`, unless its
  clip is cooked to start at a zero crossing. Non-negotiable: zero clicks, zero pops.
- Impacts: `{surfaceA, surfaceB} → SoundRef`, 20 surfaces ⇒ 20·21/2 = 210 entries (upper triangle + diagonal), 3–5
  variants each, pitch ±5 % and gain ±2 dB per trigger from a presentation-only `Pcg32` (never the sim stream).

```cpp
// engine/audio/include/engine/audio/voices.h
#pragma once
#include <cstdint>
#include <span>
namespace engine::audio {
struct VoicePriority { float importance = 0.0f, attenuation_db = 0.0f, age_s = 0.0f; };
constexpr float voice_score(VoicePriority v) noexcept { return v.importance - v.attenuation_db - v.age_s * 0.5f; }
// N = ceil(fade_us · f_s / 1e6) in integer math; a zero fade is promoted to 1 sample (never a hard cut).
constexpr std::uint32_t declick_samples(std::uint32_t fade_us, std::uint32_t sample_rate) noexcept {
  const std::uint64_t n = (std::uint64_t{fade_us} * sample_rate + 999'999u) / 1'000'000u;
  return n == 0 ? 1u : std::uint32_t(n);
}
static_assert(declick_samples(20'000, 48'000) == 960 && declick_samples(20'000, 44'100) == 882);
// Slot to steal, or -1 = drop the request. NaN scores never win (comparisons are false).
inline int pick_victim(std::span<const VoicePriority> active, VoicePriority requested) noexcept {
  int worst = -1;
  float worst_score = 0.0f;
  for (std::size_t i = 0; i < active.size(); ++i) {
    const float s = voice_score(active[i]);
    if (worst < 0 || s < worst_score) { worst = int(i); worst_score = s; }   // ties keep the lowest index
  }
  return worst >= 0 && voice_score(requested) > worst_score ? worst : -1;
}
// Applies g[n] = 1 − (n+1)/N in place; `remaining` counts down from N. Returns the new remaining count.
inline std::uint32_t apply_fade_out(std::span<float> interleaved, std::uint32_t channels, std::uint32_t remaining,
                                    std::uint32_t total) noexcept {
  if (channels == 0 || total == 0) return 0;
  for (std::size_t f = 0; f < interleaved.size() / channels; ++f) {
    const float g = remaining > 0 ? float(remaining - 1) / float(total) : 0.0f;
    for (std::uint32_t c = 0; c < channels; ++c) interleaved[f * channels + c] *= g;
    if (remaining > 0) --remaining;
  }
  return remaining;
}
}  // namespace engine::audio
```

## 5. Spatialization: attenuation, Doppler, panning, HRTF, ambisonics

- **Distance attenuation** (Web Audio / OpenAL "clamped" forms, `d` clamped to [ref, max], rolloff `f ≥ 0`):
  linear `1 − f·(d − ref)/(max − ref)` (clamped to [0, 1]; predictable, worst sounding); inverse
  `ref / (ref + f·(d − ref))` (legacy "log": `dmin / d` for f = 1; physical, long tail); exponential
  `(d / ref)^(−f)`; **authored curve** (sound designer's piecewise curve over d — ship this). Beyond `max` ⇒
  virtualise. Air absorption: per-emitter LPF cutoff falling with distance (authored curve).
- **Doppler**: `u = normalize(source_pos − listener_pos)` (listener→source axis); `vL = dot(listener_vel, u)`,
  `vS = dot(source_vel, u)`; `f' = f · (c + vL) / (c + vS)`, `c = 343 m/s`. Closing the gap raises pitch (listener
  toward source ⇒ vL > 0; source toward listener ⇒ vS < 0). Guard the denominator away from zero, then cap the ratio
  to [0.5, 2.0] (no "bee noise" on grazing passes). Disabled for UI, menu music and narrative VO. Velocities come
  from the extracted sim (camera-relative positions, sim velocities), never from frame-to-frame render deltas.
- **Panning**: equal power `θ = (p + 1)·π/4`, `gL = cos θ`, `gR = sin θ` (centre = 0.7071 each, −3 dB).
- **HRTF** (headphones, XR): convolve the mono source with left/right HRIRs selected by azimuth/elevation (SOFA/
  AES69 datasets). Uniformly partitioned overlap-save: block B, FFT size 2B, partitions `P = ceil(L_hrir / B)`;
  per block per voice one forward FFT shared by both ears, `2·P` complex multiply-accumulates of `B + 1` bins, two
  inverse FFTs. Non-uniform partitions (Gardner 1995: 128-sample first block, larger later) cut latency/cost for
  long filters. Crossfade HRIRs over one block on direction change. Budget HRTF voices separately (16–64).
- **Ambisonics** (scene-space beds, non-point sources): order N has `(N + 1)²` channels — first order (FOA) 4 for
  ambient beds, third order (3OA) 16 for precise non-point sources. AmbiX convention (ACN order, SN3D norm):
  `W = s`, `Y = s·sin φ·cos θ`, `Z = s·sin θ`, `X = s·cos φ·cos θ` (φ azimuth counter-clockwise from front, θ
  elevation). Head rotation is a cheap block-diagonal rotation; yaw ψ: `X' = X cos ψ − Y sin ψ`, `Y' = X sin ψ +
  Y cos ψ`, W/Z unchanged (rotate by −head_yaw). Decode to HRTF virtual speakers (headphones) or the speaker layout.

```cpp
// engine/audio/include/engine/audio/spatial.h
#pragma once
#include <algorithm>
#include <cmath>
namespace engine::audio {
struct V3 { float x = 0.0f, y = 0.0f, z = 0.0f; };
enum class Rolloff { Linear, Inverse, Exponential };
// NaN distance => 0 (silence); invalid params (ref <= 0, max <= ref, f < 0 or NaN) => 1 (rejected at load anyway).
inline float distance_gain(Rolloff m, float d, float ref, float max_d, float f) noexcept {
  if (std::isnan(d)) return 0.0f;
  if (!(ref > 0.0f) || !(max_d > ref) || !(f >= 0.0f)) return 1.0f;
  const float dc = std::clamp(d, ref, max_d);
  switch (m) {
    case Rolloff::Linear: return std::clamp(1.0f - f * (dc - ref) / (max_d - ref), 0.0f, 1.0f);
    case Rolloff::Inverse: return ref / (ref + f * (dc - ref));
    case Rolloff::Exponential: return std::pow(dc / ref, -f);
  }
  return 1.0f;
}
inline float doppler_ratio(V3 lp, V3 lv, V3 sp, V3 sv, float c = 343.0f) noexcept {
  const V3 r{sp.x - lp.x, sp.y - lp.y, sp.z - lp.z};
  const float len = std::sqrt(r.x * r.x + r.y * r.y + r.z * r.z);
  if (!(len > 1e-6f)) return 1.0f;                                   // coincident or NaN
  const V3 u{r.x / len, r.y / len, r.z / len};
  const float vl = lv.x * u.x + lv.y * u.y + lv.z * u.z, vs = sv.x * u.x + sv.y * u.y + sv.z * u.z;
  const float ratio = (c + vl) / std::max(c + vs, 0.01f * c);         // denominator guard
  return std::isnan(ratio) ? 1.0f : std::clamp(ratio, 0.5f, 2.0f);
}
struct Foa { float w, y, z, x; };                                     // ACN order, SN3D
inline Foa encode_foa(float s, float azimuth, float elevation) noexcept {
  const float ce = std::cos(elevation);
  return {s, s * std::sin(azimuth) * ce, s * std::sin(elevation), s * std::cos(azimuth) * ce};
}
inline Foa rotate_yaw(Foa a, float psi) noexcept {
  const float c = std::cos(psi), s = std::sin(psi);
  return {a.w, a.x * s + a.y * c, a.z, a.x * c - a.y * s};
}
}  // namespace engine::audio
```

## 6. Propagation and materials

- **Occlusion** (ray-based): 16–64 rays source→listener in a cone, every 100 ms per source (not per frame), cached
  and invalidated on movement > 0.5 m; batched as a job on the physics query API. Hit fraction `h` drives gain and
  LPF cutoff `f_c = f_open · (f_closed / f_open)^h` (log interpolation; `f_open` = 20 kHz, `f_closed` per material).
- **Diffraction** (portal-based): precomputed portal graph over rooms; A* from source room to listener room gives
  path length (delay, attenuation) and per-portal energy loss. Real-time UTD diffraction is research-grade; portals
  ship. **Transmission** through walls: per-material per-band gain + LPF, summed with the diffracted path.
- **Reverb**: FDN (8–16 delay lines, feedback matrix, per-line LPF; parametric, cheap, dynamic) by default, or
  convolution with recorded/baked IRs (realistic, static). Buy option for baked propagation/HRTF: Steam Audio.
- **Materials** share the rendering/physics material DB: absorption, transmission, scattering per octave band
  (fraction 0–1) and roughness (impact variant selection). 8 bands: 63, 125, 250, 500, 1000, 2000, 4000, 8000 Hz,
  stored as 8 × float16 = 16 bytes per property; transmitted energy = dot(material vector, path energy vector).

## 7. Dynamic mixing: sidechain ducking, snapshots, RTPC

- **Sidechain ducking**: the dialogue bus feeds the music-bus compressor's sidechain; music dips 6 dB while anyone
  speaks; attack 50 ms, release 300 ms; threshold per scene (data). Envelope follower coefficient
  `a = e^(−1/(τ·f_s))` (τ = attack or release time), `env = a·env + (1 − a)·|x|`; gain reduction
  `gr_dB = min(max_duck_dB, max(0, env_dB − threshold_dB)·(1 − 1/ratio))`, applied as `10^(−gr_dB/20)` and ramped
  linearly across the next block.
- **Snapshots**: named mix states (Explore, Combat, Stealth, Menu, Cinematic) storing per-bus gain, filter cutoff and
  send amounts; cross-fade 500–1500 ms on state change; owned by sound designers as data.
- **RTPC**: game parameters (`health`, `tension`, `speed`) map through authored curves to audio parameters; pushed
  through the command ring at sim/game rate, interpolated on the audio thread. Stem music: parallel stems (drums,
  bass, melody, tension) whose gains follow RTPCs — coherent transitions without pre-baked combinations.

```cpp
// engine/audio/include/engine/audio/ducker.h
#pragma once
#include <algorithm>
#include <cmath>
#include <span>
namespace engine::audio {
inline float time_coeff(float time_ms, float sample_rate) noexcept {     // a = e^(−1/(τ·f_s)); τ <= 0 => instant
  return time_ms > 0.0f && sample_rate > 0.0f ? std::exp(-1000.0f / (time_ms * sample_rate)) : 0.0f;
}
struct Ducker {
  float threshold_db = -30.0f, ratio = 4.0f, max_duck_db = 6.0f, a_attack = 0.0f, a_release = 0.0f, env = 0.0f;
  void init(float attack_ms, float release_ms, float fs) noexcept { a_attack = time_coeff(attack_ms, fs); a_release = time_coeff(release_ms, fs); }
  float block_gain(std::span<const float> sidechain) noexcept {         // linear gain for the ducked bus
    for (const float s : sidechain) {
      const float x = std::isfinite(s) ? std::fabs(s) : 0.0f;
      const float a = x > env ? a_attack : a_release;
      env = a * env + (1.0f - a) * x;
    }
    const float over = 20.0f * std::log10(std::max(env, 1e-9f)) - threshold_db;
    const float gr = std::min(max_duck_db, std::max(0.0f, over) * (1.0f - 1.0f / std::max(ratio, 1.0f)));
    return std::pow(10.0f, -gr / 20.0f);
  }
};
}  // namespace engine::audio
```

## 8. Streaming, codecs, multi-listener, determinism

- **Streaming**: 2 s ring per stream (48 kHz stereo float = 2 × 48,000 × 2 × 4 B = 768 KB), I/O pool decodes ahead
  (refill below 50 %); underrun = silence + click, counted as an `Underrun` event — never underrun. Loops:
  sample-accurate points, optional 20 ms crossfade for imperfect loops, zero-crossings found at cook. Music
  transitions decode two streams for ~2 s; budget one extra stream on memory-constrained targets.
- **Codecs**: raw = PCM `.wav` in `assets/raw/`; cooked: Opus (cross-platform, short-form, web), Vorbis (legacy),
  hardware decoders XMA (Xbox) / AT9 (PS5) for music and long VO (NDA platforms: declared, verified only on devkits).
- **Multi-listener** (split-screen, some XR setups): per-listener position, orientation, velocity. Shared mix:
  attenuation from the nearest listener (min distance), pan = vector sum of per-listener pans, never sum gains (doubles
  loud sounds). Per-listener outputs: full spatialization each, N× cost (64 voices × 4 listeners = 256 voices).
  Cutscenes collapse to one cinematic listener.
- **Determinism stance**: audio is presentation, never sim input — no sim system reads audio state, voice counts or
  playback positions; events flow one way into audio; audio randomness has its own `Pcg32`. Offline render of a
  scripted session is bit-identical across two runs of one binary at equal B and f_s (a test, not a cross-platform
  guarantee).

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| `new`/`malloc`, `std::vector` growth, mutex, logging, file I/O in the callback | priority inversion, missed deadline ⇒ click | reserved pools, `SpscRing`, events back to the game thread |
| freeing a graph/bank/stream on the audio thread | allocator lock on the RT thread | return the pointer through the event ring |
| hard voice stop or steal without a fade | audible click | de-click ramp `N = ceil(t_fade · f_s)` |
| virtual call per sample/node in the mix loop | dispatch cost × samples | compiled flat schedule, `switch` per node per block |
| sim logic reading audio state; audio RNG on the sim stream | presentation changes the replay hash | one-way events, separate `Pcg32` |
| raycasting occlusion every frame per source | CPU spikes | 100 ms cadence, 0.5 m invalidation, job batch |
| middleware as a hard engine dependency | licence + CI friction | adapter behind `IAudio`, `NullAudio` in CI |
| summing gains across split-screen listeners | doubled loudness | nearest-listener attenuation |

## Fallback ladder

Own DSP DAG → miniaudio node graph → miniaudio high-level engine.

| step | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| 0 → 1 | `perf`: `render_p99 > 0.5 × B / f_s`, or `tsan`/underrun failures traced to the own DAG | own scheduling, custom node contract; effects become `ma_node` implementations; graph edits use miniaudio spinlocks (off the audio thread) |
| 1 → 2 | node-graph integration still failing gates | custom DSP: HRTF, ambisonics, propagation, ducking compressor reduce to `ma_engine` groups, inverse attenuation, Doppler and volume automation |

## Milestone acceptance

Unit (`ctest -L unit`): `spsc_push_pop_fifo`, `spsc_full_returns_false_at_N`, `spsc_empty_pop_false`,
`spsc_index_wraparound_size_t_max`, `graph_empty_rejected`, `graph_self_loop_rejected`, `graph_cycle_rejected`,
`graph_bad_index_rejected`, `graph_zero_block_rejected`, `graph_schedule_deterministic_permuted_edges`,
`graph_gain_and_mix_sum_exact`, `graph_lowpass_dc_converges`, `declick_960_at_48k_882_at_44k`,
`declick_zero_fade_is_one_sample`, `fade_ramp_ends_at_zero_no_step_gt_1_over_N`, `fade_zero_channels_noop`,
`pick_victim_empty_pool_drops`, `pick_victim_ties_lowest_index`, `pick_victim_nan_score_never_steals`,
`virtualise_below_minus_60_db_keeps_position`, `distance_gain_d_below_ref_is_1`, `distance_gain_nan_is_0`,
`distance_gain_invalid_params_is_1`, `distance_gain_beyond_max_clamped`, `inverse_equals_ref_over_d_for_f1`,
`doppler_closing_raises_pitch`, `doppler_coincident_is_1`, `doppler_supersonic_clamped_0_5_2_0`,
`pan_centre_minus_3db`, `foa_front_source_x_eq_w`, `foa_yaw_90_moves_front_to_left`,
`ducker_silent_sidechain_unity_gain`, `ducker_max_duck_6db`, `ducker_nan_sidechain_ignored`,
`time_coeff_zero_time_instant`, `impact_pair_table_210_entries`, `stream_ring_underrun_reported`.

Integration/gates (`python3 scripts/verify.py --milestone <ID>`): `unit` — offline render of
`tests/replays/smoke.input` twice ⇒ identical output hash; 1,000 random play/stop/steal sequences (seed 1234) ⇒ the applied gain
envelopes (not the audio) satisfy `|g[n] − g[n−1]| ≤ 1/N` on fade-outs and `≤ 1/M` on fade-ins, every fade-out ends at
exactly 0 (no click); a DC-input variant checks the rendered output step ≤ `peak / min(N, M)`. `tsan` — game thread pushing 10,000 commands while
the offline renderer runs: 0 reports. `replay` — sim hash identical with `NullAudio` and with the real mixer (audio
cannot affect sim). `perf` — `--bench` offline render: `render_p99_us ≤ 0.5 × B / f_s × 10^6` at the slice's peak
voice count; game-thread audio update ≤ `audio_share × frame_budget_ms`. `asset_lint` — raw `.wav` is PCM,
`sample_rate_hz ∈ {44100, 48000}`, `channels ∈ {1, 2}`, no clipping (`|x| ≤ 1.0`).

## Host cooperation

- The builder delegates to `role_bindings["audio-and-spatial-dsp"]` (this blueprint as brief), keeps every gate, loads host path
  rules matching `engine/audio/**` first; reviews go to bound `performance` (RT rules) and `architecture` roles.
- Content via Asset Request Briefs (`scripts/builder_ctl.py brief --root . --milestone <ID> --role audio_sfx --target-path
  assets/raw/audio/<name>.wav --format wav`, budgets `sample_rate_hz`, `channels`, `duration_s`); `procedural_fallback`
  synthesises enveloped sine/noise bursts so gates never wait on content.

## Sources (verified 2026-12)

- miniaudio https://github.com/mackron/miniaudio (header v0.11.26, 2026-10-31), https://miniaud.io/docs , https://releasealert.dev/github/mackron/miniaudio
- Distance models: Web Audio API https://www.w3.org/TR/webaudio/ (PannerNode); biquads https://www.w3.org/TR/audio-eq-cookbook/
- HRTF data: SOFA / AES69 https://www.sofaconventions.org ; Steam Audio https://github.com/ValveSoftware/steam-audio
  (licence/version: probe at build time)
- Papers (URLs: probe at build time): Gardner, "Efficient Convolution without Input-Output Delay", JAES 1995;
  Jot & Chaigne, FDN reverberators, AES 1991; Nachbar et al., "AmbiX — A Suggested Ambisonics Format", 2011.
