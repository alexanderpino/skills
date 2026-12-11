# Networking and Multiplayer — Blueprint

> **Load when** a milestone lists `networking-and-multiplayer` (rollback, lockstep, prediction, replication, transport);
> always when `profile.subsystems.networking.choice` is not `none`.
> · **Module paths** `engine/net/`
> · **Tiers** tier1_indie (rollback P2P, co-op host), tier2_aa (lockstep RTS, authoritative shooter), tier3_aaa (fleets + interest; meshing tier3-only)
> · **Prerequisite blueprints** `references/blueprints/math-physics-and-determinism.md` (fixed tick, state hash, strict FP),
> `references/blueprints/world-ecs-and-lwc.md` (replicated components, `Changed<T>`), `references/blueprints/jobs-and-threading.md`

Net code touches the sim only at the fixed-tick boundary (`FixedTimestep`), via a lock-free SPSC queue from the socket thread.

## Decision summary

| Profile (genre table, plan §5) | Default model | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- |
| tier1 `2d_rollback_fighter` (2 players, P2P) | rollback, depth D = 8 @ 60 Hz = 133.33 ms, input delay 0–1 frame | delay-based lockstep when `(D+1)·(T_tick+T_save) > B − T_render` (§2) on the min-spec target | rollback 4 frames + 2 frames input delay |
| tier1/2 co-op ≤ 4 players, trusted | host-authoritative listen server + client prediction | rollback when ≤ 4 players and state snapshot ≤ 256 KB | prediction only |
| tier2 `3d_rts_mass_units` | deterministic lockstep (commands, not state), turn = 2–4 ticks @ 30 Hz | rollback when units ≤ ~500 and snapshot + resim fit §2 | larger input delay |
| tier2 `3d_competitive_shooter` | server-authoritative @ 64 Hz + prediction + lag compensation | — (cheat tolerance low ⇒ server authority is mandatory) | prediction only |
| tier3 `mmo_online_world` | server-authoritative @ 20 Hz + interest management, zoned servers | server meshing only with an ops team (§9) | authoritative without prediction |
| `networking = none` | `engine/net/` absent; keep `InputSnapshot` the only sim input so a model can be added later | — | — |

Legacy matrix (players · cheat tolerance · latency → model): 2–8 · high · any → P2P lockstep or rollback; 2–64 · low · < 100 ms → client-server authoritative; 64–256 · low · < 100 ms → dedicated instance;
500+ · low · < 150 ms → server mesh / sharded (tier3-only); 10 000+ · low · MMO-range → zoned client-server + cross-zone services. Without prediction own actions cost 1×RTT. P2P needs NAT traversal (STUN/TURN or a platform relay) and host migration when a host exists.

## 1. Shared rules for every model

- Fixed tick = `sim_tick_hz`; frame ids `uint32` (≈ 2.27 years at 60 Hz). Inputs: small, trivially copyable, `==`-comparable, one per player per tick.
- Rollback/lockstep require `determinism != none`; mixed OS/arch/compiler peers require `lockstep_cross_platform`.
  State hash = canonical xxhash3 (`-0.0 → +0.0`, NaN → `0x7FC00000`); mismatch = desync = bug, hunt every one.

## 2. Rollback (GGPO model)

Each peer simulates with predicted remote inputs (repeat last known). When a real input differs from the prediction,
restore the snapshot of that frame and re-simulate to the present. Rule of thumb: mispredictions under 4 frames are invisible.

- **History:** D frames retained. 8 frames @ 60 Hz = 8 × 16.667 ms = **133.33 ms** of history, NOT eight free steps.
- **Worst-case frame:** `T_render + (D + 1)·(T_tick + T_save) ≤ B` (`B = frame_budget_ms`): each re-simulated tick costs ≤
  `(B − T_render − T_tick − T_save) / D`. Example: B = 16.67 ms, T_render = 10 ms, D = 8 ⇒ T_tick + T_save ≤ 0.74 ms.
  Full-depth rollbacks must be rare; amortise recovery over frames only if delayed convergence is acceptable.
- **Snapshots:** every frame into a ring of D + 1 (memory = (D + 1) × S_state, inline in `RollbackSession`: heap or arena, never
  the stack); serialise only sim state (ECS sim components + physics `save_state`). Legacy alternative "full snapshot every
  N = 30 frames, resim from nearest" only when T_save ≫ T_tick, and then the resim bound uses the snapshot distance, not D.
- **Time sync:** a peer ahead by > 1 frame (local − remote estimate − RTT/2) skips one tick per 60 frames; hard stop at
  `frame ≥ min_confirmed + D` (`StalledTooFarAhead`).
- **Desync:** after an `advance()` that returned `Ticked` (pending rollback applied), `f = min(min_confirmed(), frame()) − 1`;
  piggyback `(f, h)` only `if (min_confirmed() > 0) if (auto h = hash_at(f))` — no hash before frame 0 is confirmed — and
  compare. Recovery: log the frame, dump both states, reconnect; resync from a host snapshot only if its format is portable.

```cpp
// engine/net/include/engine/net/rollback_session.h
#pragma once
#include <algorithm>
#include <array>
#include <concepts>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <type_traits>
namespace engine::net {
template <class S, class In>
concept RollbackSim = std::is_trivially_copyable_v<In> && std::equality_comparable<In> &&
    requires(S& s, const S& cs, std::span<std::byte> out, std::span<const std::byte> img, std::span<const In> in) {
        { cs.save(out) } -> std::same_as<std::size_t>;     // bytes written, 0 = does not fit
        { s.load(img) } -> std::same_as<bool>;
        { s.step(in) } -> std::same_as<void>;              // one fixed tick, one input per player
        { cs.hash() } -> std::same_as<std::uint64_t>;
    };
enum class Advance : std::uint8_t { Ticked, StalledTooFarAhead, SnapshotFailed };

template <class Sim, class In, std::size_t kPlayers, std::size_t kMaxRollback, std::size_t kMaxStateBytes>
    requires RollbackSim<Sim, In>
class RollbackSession {
    static constexpr std::size_t kRing = 64;                    // input/hash history > kMaxRollback + input delay
    static constexpr std::size_t kSnaps = kMaxRollback + 1;     // enough to restore any unconfirmed frame
    static constexpr std::uint32_t kNone = 0xFFFFFFFFu;
    static_assert(kPlayers >= 1 && kMaxRollback >= 1 && kMaxRollback < kRing);
    struct Snapshot { std::array<std::byte, kMaxStateBytes> bytes; std::size_t size; };
public:
    explicit RollbackSession(Sim& sim) noexcept : sim_(sim) { for (auto& row : known_) row.fill(kNone); newest_.fill(kNone); }
    // Local input: frame() + input_delay, before advance(). Remote: any order; duplicates/ancient/far-future ignored.
    // Accept [confirmed_[p], frame_ + kRing − kMaxRollback): ≤ kRing wide since the stall rule keeps confirmed_ ≥ frame_ −
    // kMaxRollback, so no slot aliases a rollback-window frame and a late confirmed frame never overwrites frame + kRing.
    void add_input(std::size_t player, std::uint32_t frame, const In& in) noexcept {
        if (player >= kPlayers || frame < confirmed_[player] || frame >= frame_ + (kRing - kMaxRollback)) return;
        const std::size_t i = frame % kRing;
        if (known_[i][player] == frame) return;
        if (frame < frame_ && !(inputs_[i][player] == in) && frame < rollback_to_) rollback_to_ = frame;  // mispredicted
        inputs_[i][player] = in;
        known_[i][player] = frame;
        if (newest_[player] == kNone || frame > newest_[player]) { newest_[player] = frame; predict_[player] = in; }
        while (known_[confirmed_[player] % kRing][player] == confirmed_[player]) ++confirmed_[player];
    }
    Advance advance() noexcept {
        if (frame_ >= min_confirmed() + kMaxRollback) return Advance::StalledTooFarAhead;
        if (rollback_to_ != kNone) {
            const Snapshot& s = snaps_[rollback_to_ % kSnaps];
            if (!sim_.load(std::span<const std::byte>(s.bytes.data(), s.size))) return Advance::SnapshotFailed;
            for (std::uint32_t f = rollback_to_; f < frame_; ++f) if (!tick(f)) return Advance::SnapshotFailed;
            rollback_to_ = kNone;
        }
        if (!tick(frame_)) return Advance::SnapshotFailed;
        ++frame_;
        return Advance::Ticked;
    }
    [[nodiscard]] std::uint32_t frame() const noexcept { return frame_; }
    [[nodiscard]] std::uint32_t min_confirmed() const noexcept { return *std::ranges::min_element(confirmed_); }
    // Hash of the state at the START of `frame` (written when `frame` is ticked); nullopt outside the live ring.
    [[nodiscard]] std::optional<std::uint64_t> hash_at(std::uint32_t frame) const noexcept {
        if (frame >= frame_ || frame + kRing <= frame_) return std::nullopt;
        return hashes_[frame % kRing];
    }
private:
    bool tick(std::uint32_t f) noexcept {
        Snapshot& s = snaps_[f % kSnaps];
        s.size = sim_.save(std::span<std::byte>(s.bytes));
        hashes_[f % kRing] = sim_.hash();
        const std::size_t i = f % kRing;
        for (std::size_t p = 0; p < kPlayers; ++p) if (known_[i][p] != f) inputs_[i][p] = predict_[p];
        sim_.step(std::span<const In>(inputs_[i]));
        return s.size != 0;
    }
    Sim& sim_;  std::uint32_t frame_ = 0, rollback_to_ = kNone;
    std::array<Snapshot, kSnaps> snaps_{};  std::array<std::uint64_t, kRing> hashes_{};
    std::array<std::array<In, kPlayers>, kRing> inputs_{};  std::array<std::array<std::uint32_t, kPlayers>, kRing> known_{};
    std::array<std::uint32_t, kPlayers> confirmed_{}, newest_{};  std::array<In, kPlayers> predict_{};
};
} // namespace engine::net
```

Physics inside rollback: Jolt `SaveState/RestoreState` (bodies added/removed inside the window must be re-created by the ECS restore), Box2D v3.2 snapshot API is experimental (pin + probe), or own fixed-point kinematics (fighters).

## 3. Deterministic lockstep (RTS)

Peers exchange commands, never state. Turn `t`'s command executes at `t + k`, `k = ⌈(RTT/2 + jitter) / T_turn⌉ + 1`; a turn
runs only when every peer's command (or explicit empty one) arrived. Hash every turn; late join = snapshot + command replay.
Bandwidth is O(commands), independent of unit count (why 10k-unit RTS uses it). Cross-arch peers ⇒ `lockstep_cross_platform`.

## 4. Server-authoritative: prediction, reconciliation, interpolation

Clients send inputs (each packet repeats the last 3–5); the server returns state tagged with the last processed input. Remote
entities render at `server_time − 2 × snapshot interval (+ jitter)` (20 Hz ⇒ 100 ms), lerping bracketing snapshots; never extrapolate.

```cpp
// engine/net/include/engine/net/prediction.h
#pragma once
#include <array>
#include <cmath>
#include <cstdint>
namespace engine::net {
struct PawnState { float px, py, pz, vx, vy, vz; };
// Step: PawnState(const PawnState&, const Input&, float dt) — the SAME function the server runs.
template <class Input, class Step> class PredictedPawn {
public:
    static constexpr std::uint32_t kHistory = 128;                       // 128 ticks @ 60 Hz = 2.13 s
    explicit PredictedPawn(Step step) noexcept : step_(step) {}
    void predict(std::uint32_t frame, const Input& in, float dt) noexcept {
        inputs_[frame % kHistory] = in;
        states_[frame % kHistory] = state_ = step_(state_, in, dt);      // state AFTER applying input `frame`
        next_ = frame + 1;
    }
    void reconcile(const PawnState& server, std::uint32_t acked, float dt) noexcept {  // server = result of input `acked`
        if (acked >= next_ || next_ - acked >= kHistory) { state_ = server; err_ = {}; return; }  // future / history lost
        const PawnState& p = states_[acked % kHistory];
        const float dx = p.px - server.px, dy = p.py - server.py, dz = p.pz - server.pz;
        if (dx * dx + dy * dy + dz * dz < 0.05f * 0.05f) return;           // within 5 cm tolerance
        const PawnState before = state_;
        states_[acked % kHistory] = state_ = server;
        for (std::uint32_t f = acked + 1; f < next_; ++f) states_[f % kHistory] = state_ = step_(state_, inputs_[f % kHistory], dt);
        err_ = {err_[0] + before.px - state_.px, err_[1] + before.py - state_.py, err_[2] + before.pz - state_.pz};
    }
    // Render-only offset decays with tau = T_smooth / 3 (95 % gone after T_smooth = 200-300 ms): drift, never teleport.
    void decay(float frame_s, float smooth_s = 0.25f) noexcept { for (float& e : err_) e *= std::exp(-3.0f * frame_s / smooth_s); }
    [[nodiscard]] const PawnState& sim() const noexcept { return state_; }
    [[nodiscard]] std::array<float, 3> render_pos() const noexcept { return {state_.px + err_[0], state_.py + err_[1], state_.pz + err_[2]}; }
private:
    Step step_;  PawnState state_{};  std::uint32_t next_ = 0;
    std::array<Input, kHistory> inputs_{};  std::array<PawnState, kHistory> states_{};  std::array<float, 3> err_{};
};
} // namespace engine::net
```

## 5. Lag compensation (server rewind)

Shots carry the client's render tick; the server tests the ray against hitboxes interpolated at that tick, applies damage
in the present. Window `max_rewind_s` (legacy 1 s; competitive ≤ 0.25 s limits "shot behind cover"). Memory = `tick_hz ×
window_s × entities × bytes`: 60 × 1 × 2 000 × 64 B = 7 680 000 B ≈ 7.32 MiB. Target ≤ 4–6 µs per rewound ray (measure).
Rewinding the live physics world instead: save → rewind → query → ALWAYS restore (RAII guard).

```cpp
// engine/net/include/engine/net/lag_compensation.h — rewind HITBOXES, never the live physics world.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <optional>
#include <span>
#include <vector>
namespace engine::net {
struct Hitbox { std::uint32_t entity; float x, y, z, radius; };  struct ShotHit { std::uint32_t entity; float t; };  // capsules: same pattern
class LagCompHistory {
public:
    // window = ceil(max_rewind_s * tick_hz) + 1 ticks; record() keeps the same entity order every tick.
    LagCompHistory(std::uint32_t window_ticks, std::size_t max_entities)
        : window_(std::max(window_ticks, 2u)), frames_(window_), ticks_(window_, kNone) { for (auto& f : frames_) f.reserve(max_entities); }
    void record(std::uint32_t tick, std::span<const Hitbox> boxes) {
        frames_[tick % window_].assign(boxes.begin(), boxes.end()); ticks_[tick % window_] = tick; newest_ = tick;
    }
    // The shooter saw server tick `tick` + `frac` (integer tick: float loses whole ticks past 2^24 ≈ 78 h at 60 Hz).
    // Clamped into the window; NaN or out-of-range frac -> 0 / 1.
    std::optional<ShotHit> raycast(std::uint32_t tick, float frac, const float o[3], const float d[3], float max_t) const {
        const std::uint32_t lo = newest_ >= window_ - 1 ? newest_ - (window_ - 1) : 0;
        const std::uint32_t a = tick < lo ? lo : std::min(tick, newest_), b = std::min(a + 1, newest_);
        const auto& fa = frames_[a % window_]; const auto& fb = frames_[b % window_];
        if (ticks_[a % window_] != a || ticks_[b % window_] != b || fa.size() != fb.size()) return std::nullopt;
        const float w = (tick < lo || a == b) ? 0.0f : (frac >= 0.0f ? std::min(frac, 1.0f) : 0.0f);
        std::optional<ShotHit> best;
        for (std::size_t i = 0; i < fa.size(); ++i) {                 // lerp between bracketing ticks; |d| = 1
            const float ox = o[0] - (fa[i].x + (fb[i].x - fa[i].x) * w), oy = o[1] - (fa[i].y + (fb[i].y - fa[i].y) * w),
                        oz = o[2] - (fa[i].z + (fb[i].z - fa[i].z) * w);
            const float bq = ox * d[0] + oy * d[1] + oz * d[2], disc = bq * bq - (ox * ox + oy * oy + oz * oz - fa[i].radius * fa[i].radius);
            if (disc < 0.0f) continue;
            const float hit = -bq - std::sqrt(disc);
            if (hit >= 0.0f && hit <= max_t && (!best || hit < best->t)) best = ShotHit{fa[i].entity, hit};
        }
        return best;
    }
private:
    static constexpr std::uint32_t kNone = 0xFFFFFFFFu;
    std::uint32_t window_, newest_ = 0;  std::vector<std::vector<Hitbox>> frames_;  std::vector<std::uint32_t> ticks_;
};
} // namespace engine::net
```

## 6. ECS-aware delta replication and quantization

- Replicate component deltas, never whole entities. Server keeps a per-client ring of the last 32 sent snapshots; deltas
  (changed-field bitmask + values) are against the newest snapshot the client ACKED, so loss never corrupts state ("dirty
  since last tick" is valid only on reliable channels). Receivers drop updates older than the last applied sequence.
- **Quantization:** `bits = ⌈log2((hi − lo)/precision + 1)⌉`. Position 0.1 mm step: 20 bits per axis covers 104.86 m (±52.43 m),
  24 bits ±838.86 m (float32 decode adds up to 0.06 mm there) (large worlds: quantise the offset inside the client's interest cell). Rotation smallest-three = 50 bits.
  Velocity 0.01 m/s → 16 bits (±327.67 m/s). Full transform 3×20 + 50 + 3×16 = 158 bits vs 320 raw float32 (2.0×); the
  legacy-cited 4–6× needs delta + field masks on top: measure.
- **Priority:** `score = base_importance + visibility_bonus − distance_penalty + staleness_weight × ticks_since_sent` (legacy
  subtracted staleness, starving far entities); send the top N that fit the byte budget; freshness ≤ 33 ms near, ≤ 500 ms far.

```cpp
// engine/net/include/engine/net/bit_stream.h — LSB-first bit packing, bounds-checked, allocation-free.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <span>
namespace engine::net {
class BitWriter {
public:
    explicit BitWriter(std::span<std::uint8_t> buf) noexcept : buf_(buf) { std::ranges::fill(buf_, std::uint8_t{0}); }
    bool write_bits(std::uint32_t v, unsigned bits) noexcept {               // bits in [1, 32]; failure is sticky
        if (!ok_ || bits == 0 || bits > 32 || pos_ + bits > buf_.size() * 8) return ok_ = false;
        for (unsigned i = 0; i < bits; ++i, ++pos_) buf_[pos_ >> 3] |= static_cast<std::uint8_t>(((v >> i) & 1u) << (pos_ & 7));
        return true;
    }
    [[nodiscard]] std::size_t bytes() const noexcept { return (pos_ + 7) / 8; }
    [[nodiscard]] bool ok() const noexcept { return ok_; }
private:
    std::span<std::uint8_t> buf_; std::size_t pos_ = 0; bool ok_ = true;
};
class BitReader {
public:
    explicit BitReader(std::span<const std::uint8_t> buf) noexcept : buf_(buf) {}
    bool read_bits(std::uint32_t& v, unsigned bits) noexcept {                // failure is sticky: check ok() once
        v = 0;
        if (!ok_ || bits == 0 || bits > 32 || pos_ + bits > buf_.size() * 8) return ok_ = false;
        for (unsigned i = 0; i < bits; ++i, ++pos_) v |= static_cast<std::uint32_t>((buf_[pos_ >> 3] >> (pos_ & 7)) & 1u) << i;
        return true;
    }
    [[nodiscard]] bool ok() const noexcept { return ok_; }
private:
    std::span<const std::uint8_t> buf_; std::size_t pos_ = 0; bool ok_ = true;
};
// Double arithmetic (float misses the half-step bound at 20+ bits); max_code ≤ 2^32 − 1, so the cast is never UB.
constexpr std::uint32_t quantize_code(float v, float lo, float hi, std::uint32_t max_code) noexcept {  // NaN -> 0, clamps
    const double m = static_cast<double>(max_code), t = (double{v} - lo) / (double{hi} - lo) * m;
    return static_cast<std::uint32_t>((t >= 0.0 ? (t <= m ? t : m) : 0.0) + 0.5);
}
constexpr float dequantize_code(std::uint32_t q, float lo, float hi, std::uint32_t max_code) noexcept {
    return static_cast<float>(lo + static_cast<double>(q) * (double{hi} - lo) / static_cast<double>(max_code));
}
constexpr std::uint32_t max_code(unsigned bits) noexcept { return static_cast<std::uint32_t>((1ull << bits) - 1); }  // 1..32
constexpr std::uint32_t quantize(float v, float lo, float hi, unsigned bits) noexcept { return quantize_code(v, lo, hi, max_code(bits)); }
constexpr float dequantize(std::uint32_t q, float lo, float hi, unsigned bits) noexcept { return dequantize_code(q, lo, hi, max_code(bits)); }
// Smallest-three: 2-bit index of the largest |component| + 3 x 16 bits = 50 bits. q == -q as a rotation, so the dropped
// component is sent positive and rebuilt as sqrt(1 - sum of squares); the other three lie within +-1/sqrt(2).
// An odd level count (max code 65534, centre 32767) gives 0 an exact code: the identity round-trips exactly.
constexpr std::uint32_t kQuatMaxCode = 65534;
inline void write_quat_smallest3(BitWriter& w, const float q[4]) noexcept {
    unsigned big = 0;
    for (unsigned i = 1; i < 4; ++i) if (std::fabs(q[i]) > std::fabs(q[big])) big = i;
    const float sign = q[big] < 0.0f ? -1.0f : 1.0f;
    w.write_bits(big, 2);
    for (unsigned i = 0; i < 4; ++i) if (i != big) w.write_bits(quantize_code(q[i] * sign, -0.70710678f, 0.70710678f, kQuatMaxCode), 16);
}
inline void read_quat_smallest3(BitReader& r, float q[4]) noexcept {
    std::uint32_t big = 0, v = 0;
    r.read_bits(big, 2);
    float sum = 0.0f;
    for (unsigned i = 0; i < 4; ++i) {
        if (i == big) continue;
        r.read_bits(v, 16);
        q[i] = dequantize_code(v, -0.70710678f, 0.70710678f, kQuatMaxCode);
        sum += q[i] * q[i];
    }
    q[big] = std::sqrt(sum < 1.0f ? 1.0f - sum : 0.0f);
}
} // namespace engine::net
```

## 7. Interest management

Never every entity to every client (O(N²), breaks past ~32 players). Grid (open world) or octree (verticality); circular AOI
biased toward velocity (frustum AOI rubber-bands on fast turns). ENTER ⇒ full snapshot then deltas; LEAVE ⇒ reliable despawn.

```cpp
// engine/net/include/engine/net/interest.h — enter/leave hysteresis + distance-LOD update rates.
#pragma once
#include <algorithm>
#include <cstdint>
#include <span>
#include <vector>
namespace engine::net {
struct Pos2 { float x, z; };  enum class Relevance : std::uint8_t { Enter, Update, Leave };
struct RelevanceEvent { std::uint32_t entity; Relevance kind; std::uint8_t rate_hz; };
constexpr std::uint8_t rate_for(float d2) noexcept {   // 0-20 m 60 Hz full; 20-60 m 30 Hz; 60-150 m 10 Hz pos; beyond 2 Hz
    return d2 <= 20.0f * 20.0f ? 60 : d2 <= 60.0f * 60.0f ? 30 : d2 <= 150.0f * 150.0f ? 10 : 2;
}
// candidates: SORTED ids from grid cells overlapping r_enter (duplicates allowed). relevant: last tick's sorted set.
// Requires r_enter < r_leave (default 150 m / 170 m) so a boundary entity cannot thrash.
inline void update_interest(Pos2 c, float r_enter, float r_leave, std::span<const std::uint32_t> candidates,
                            std::span<const Pos2> pos, std::vector<std::uint32_t>& relevant,
                            std::vector<std::uint32_t>& scratch, std::vector<RelevanceEvent>& out) {
    const auto d2 = [&](std::uint32_t e) { const float dx = pos[e].x - c.x, dz = pos[e].z - c.z; return dx * dx + dz * dz; };
    scratch.clear();
    for (std::uint32_t e : relevant) {                                  // UPDATE, or LEAVE past the outer radius
        if (d2(e) > r_leave * r_leave) { out.push_back({e, Relevance::Leave, 0}); continue; }
        out.push_back({e, Relevance::Update, rate_for(d2(e))});
        scratch.push_back(e);
    }
    for (std::size_t i = 0; i < candidates.size(); ++i) {               // ENTER inside the inner radius
        const std::uint32_t e = candidates[i];
        if ((i > 0 && candidates[i - 1] == e) || d2(e) > r_enter * r_enter) continue;
        if (std::binary_search(relevant.begin(), relevant.end(), e)) continue;
        out.push_back({e, Relevance::Enter, rate_for(d2(e))});
        scratch.push_back(e);
    }
    std::sort(scratch.begin(), scratch.end());
    relevant.swap(scratch);
}
} // namespace engine::net
```

## 8. Transport and security

- **UDP only** (TCP head-of-line blocking stalls every loss). Channels: unreliable (snapshots, inputs), reliable-ordered
  (chat, trades, match events, spawns/despawns). Header `{u16 sequence, u16 ack, u32 ack_bits (ack−1 … ack−32), u8 channel}`
  via `BitWriter`; wrap-safe `s1 > s2 ⇔ (s1 > s2 ∧ s1 − s2 ≤ 32768) ∨ (s1 < s2 ∧ s2 − s1 > 32768)`; resend reliable data
  unacked after RTT + slack. One datagram ≤ 1 200 B aggregates all messages per tick per direction; reliable messages
  > 1 024 B fragment (u16 message id, u8 index, u8 count, reassembly timeout); unreliable snapshots never fragment.
- **Congestion** (policy default): fixed 30–60 Hz send rate; loss > 5% over 1 s or RTT > 2× baseline ⇒ halve snapshot rate
  and byte budget, recover after 10 s good. **Budgets:** 64 KB/s down per client (tier3), 32 KB/s mobile/handheld; at 30 Hz
  ≈ 2 133 B/tick down (64 000 ÷ 30), ~200 B/tick up; player-facing bandwidth cap.
- **Encryption/auth:** DTLS 1.3 (RFC 9147) or QUIC (RFC 9000) + DATAGRAM frames (RFC 9221). DTLS 1.3 library support is uneven
  and moving: probe the chosen TLS stack at build time (handshake + Connection ID test) before the ADR names it.
  Without a TLS stack: netcode-style connect tokens — 2 048 B token from the HTTPS backend, 1 024 B private part
  AEAD-encrypted (XChaCha20-Poly1305) with a backend/server shared key, expiry, per-connection keys; a ChaCha20-Poly1305
  challenge token defeats spoofed addresses; requests larger than responses (no amplification). Consoles: platform
  secure transport (NDA, declared only). Replay protection: sequence inside the AEAD payload + sliding window.
- **Server validation:** never trust client position, velocity, damage, pickups, inventory. `|pos_new − pos_prev| ≤ max_speed·dt·1.15`,
  else snap back + flag; 3 flags/60 s ⇒ kick; 10/5 min ⇒ ban review. Token bucket: 200 capacity, 60/s refill (integer milli-tokens;
  time going backwards adds nothing). Statistical flags (headshots > 80% over 100) feed review, never auto-ban.
- Debug RPCs (teleport, give-all, god mode) compile out of release (`ENGINE_DEV`, not a platform `#if`); the release check greps symbols.

## 9. Server meshing (tier3-only)

Each entity's authority lives on one node; others keep read-only proxies. Handoff = two-phase commit over the datacenter backbone (TCP/QUIC): source serialises, destination deserialises + ACKs, source drops;
~100 ms co-simulation window; 50–100 m boundary overlap (both read, one writes). **Do not build without a dedicated ops team** (deploy, autoscale, observability, on-call); the architect's scope rule pushes back unless team ≥ 30. Everyone else: zoned servers + interest management.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| TCP for real-time state | head-of-line blocking on every loss | UDP + reliability classes |
| Trusting client position/damage/inventory | trivial cheating | server-authoritative validation (§8) |
| `memcpy` of structs onto the wire | padding/endianness/version breakage, info leaks | `BitWriter` field-by-field |
| Delta against "last tick" on unreliable channels | one lost packet corrupts state | delta vs client-ACKED baseline |
| Unbounded rewind / rollback | CPU spikes, "shot behind cover" | D = 8 frames, `max_rewind_s` window |
| Non-deterministic sim under rollback/lockstep (libm, `std::sort`, wall clock) | desync | math blueprint §6 rules, hash compare |
| Rolling own crypto/handshake | broken security | DTLS 1.3 / QUIC / AEAD connect tokens |
| Debug RPCs in release | economy-breaking exploits on day one | compiled out + symbol check |
| Socket calls from gameplay or the render thread | stalls, races | net thread + SPSC queue at tick boundary |

## Fallback ladder

| Rung | Peer model / server model | Trigger to step down (3 consecutive failures) | Lost |
| --- | --- | --- | --- |
| 0 | rollback 8 frames / prediction + lag compensation | — | — |
| 1 | rollback 4 frames + 2 frames input delay / prediction only | `perf` p99 > `frame_budget_ms` under forced full-depth rollback or rewind (a desync is a determinism bug, never a step-down reason) | 33.33 ms added input latency; no hit rewind (shooters lead targets by RTT) |
| 2 | delay-based lockstep / authoritative without prediction | rung 1 still fails `perf` or `replay` | input delay = RTT/2 + jitter; local actions feel RTT |

## Milestone acceptance

Unit tests (`tests/unit/net_*`, ctest label `unit`; degenerate cases also `degenerate`):
- `net_bitstream_roundtrip` (every width 1–32), `net_bitstream_overflow` (writing past 1 200 B ⇒ `ok() == false`, nothing
  written past the end), `net_bitstream_zero_bits` rejected, read past end ⇒ sticky failure.
- `net_quantize_bounds`: NaN ⇒ 0, ±inf clamp, bits 1…32 (no UB under UBSAN), |error| ≤ (hi − lo)/(2·(2^bits − 1)) + 1 float ulp of
  the decoded value; `net_smallest3_roundtrip`: 200 000 random
  unit quaternions, angle error ≤ 0.1° (authoring run: 0.0685° worst, float32 limited); q and −q decode equal; identity exact.
- `net_sequence_wrap` (0 > 65535; 32 768 boundary); `net_token_bucket` (300 at t = 0 ⇒ 200 pass; +1 000 ms ⇒ 60; time backwards ⇒ 0).
- `net_rollback_equivalence`: 2 players, per-frame varying inputs; at wall tick w remote inputs for frames ≤ w − d arrive,
  then `advance()`. d = 0…8 ⇒ no stall and, after every advance with `min_confirmed() > 0`, `*hash_at(c)` (c = min(min_confirmed(),
  frame()) − 1) equals the no-network reference hash at the start of c; at frame 600 deliver all remaining inputs, `advance()`
  once ⇒ `*hash_at(599)` equals the reference (before the drain frames 600 − d…599 may still hold predictions). d = 9 ⇒
  `StalledTooFarAhead` on some ticks, run until frame 600, same result. Frame 0 with no remote input ⇒ `min_confirmed() == 0`,
  `hash_at(UINT32_MAX)` nullopt, no hash sent. Ignored (hash unchanged): duplicate, out-of-order, a late copy of frame
  current − 58 whose slot already holds current + 6 (remote 6 ahead), ancient, far-future (≥ current + 64 − kMaxRollback,
  incl. a +63 frame that would alias frame − 1), `UINT32_MAX`; `save` returning 0 ⇒ `SnapshotFailed`.
- `net_desync_detected`: flip one bit of one peer's state ⇒ mismatch on the first confirmed frame after the flip.
- `net_prediction_reconcile`: misprediction at frame 10 ⇒ `sim()` equals server reference after reconcile; `acked ≥ next`
  or older than 128 ⇒ snap; 0.06 m error reconciles, 0.04 m does not.
- `net_lagcomp`: hit at a bracketed fractional tick; tick older than the window clamps; NaN tick ⇒ oldest; empty history ⇒ `nullopt`.
- `net_interest_hysteresis`: positions 149, 151, 160, 169, 171, 165, 149, 171 m with 150/170 m ⇒ 2 enters, 2 leaves;
  duplicate candidates produce one ENTER.
- `net_loopback_session` (label `unit`): in-process transport with seeded latency 100 ± 20 ms, 5% loss, duplication and
  reordering; 2 clients + server (or 2 rollback peers), 600 ticks ⇒ zero desyncs, zero ASAN/TSAN reports.

Gates (`python3 scripts/verify.py --milestone <ID>`): `configure, build, unit, sanitizers, tsan` (socket thread ↔ sim queue),
`replay` (the smoke input script drives a loopback peer; both runs and `--threads 1` give equal hashes), `perf`: the
`--bench 600` scenario forces a full-depth rollback (or max rewind) every 60th frame; p99 frame ≤ `frame_budget_ms`
(= 1000 / `target_fps`); per-client bytes/s in loopback ≤ the §8 budget (64 KB/s; 32 KB/s mobile/handheld) or the ADR value.

## Host cooperation

- `role_bindings["networking-and-multiplayer"]` → delegate to that host role (this blueprint is the brief); the builder keeps all gates.
- Load host path rules for `engine/net/**` (`game/src/**` for sessions); stricter wins. Review: `security` + `performance` roles.

## Sources (verified 2026-12)

- GGPO (MIT): https://github.com/pond3r/ggpo ; Gaffer On Games: https://gafferongames.com/categories/game-networking/ ; Valve lag compensation: https://developer.valvesoftware.com/wiki/Source_Multiplayer_Networking
- netcode tokens: https://github.com/mas-bandwidth/netcode/blob/main/STANDARD.md ; RFC 9147 (DTLS 1.3), 9000 (QUIC), 9221 (DATAGRAM): https://www.rfc-editor.org/rfc/rfc9147 , /rfc9000 , /rfc9221
- Jolt rollback: https://raw.githubusercontent.com/jrouwe/JoltPhysics/master/Docs/Architecture.md ; Box2D v3.2 snapshot: https://github.com/erincatto/box2d/blob/v3.2.0/include/box2d/box2d.h ; transport libraries (ADR; versions probe at build time): https://github.com/ValveSoftware/GameNetworkingSockets , https://github.com/lsalzman/enet
