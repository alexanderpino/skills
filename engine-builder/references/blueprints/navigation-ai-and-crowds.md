# Navigation, AI and Crowds — Blueprint

> **Load when** a milestone lists `navigation-ai-and-crowds`: grid or navmesh pathfinding, RTS mass units, local
> avoidance, NPC decision-making, AI tick budgets. Gates: `unit`, `replay`, `perf`, `tsan` (parallel crowd step).
> **Module paths** `engine/ai/` · **Tiers** all (tier1 grid A*; tier2 flow fields + ORCA or Recast/Detour; tier3
> tiled navmesh streaming) · **Prerequisite blueprints** `core-memory-and-cpp23`, `jobs-and-threading`,
> `world-ecs-and-lwc`, `math-physics-and-determinism` (FP rules, spatial structures).

All nav/AI state is simulation state: it lives in the ECS, advances only inside `FixedTimestep` ticks, is hashed
into the M0 `StateHasher`, and reaches rendering only through `extract()`. Query scratch is reserved at init or
comes from `LinearAllocator`/`ScopedMarker`; no heap allocation inside `HOT_PATH_SCOPE`.

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| tier1_indie 2D grid | grid A* (octile, integer costs) | JPS when uniform-cost 8-connected and A* expansion p99 > per-query budget; flow field when `agents_per_goal × mean_A*_expansions > reachable_cells` | A* with partial path at budget |
| tier2_aa RTS (`3d_rts_mass_units`) | sector flow fields + ORCA, lockstep-safe | per-group A* when `agents_per_goal × mean_A*_expansions ≤ reachable_cells` | per-group A* + steering |
| tier2_aa 3D characters | Recast/Detour (single or tiled), path corridor, ORCA crowd | per-agent RVO only for < 50 visible agents; group ORCA / flow field above | Detour corridor + separation steering |
| tier3_aaa open world | tiled Recast/Detour streamed with world cells, hierarchical route over the tile graph | flow-field overlay on navmesh sectors when ≥ 1k agents share goals | fewer streamed tiles, longer re-plan period |

## 1. Grid A* (octile, tie-breaking, JPS, hierarchy)

- Octile heuristic (8-connected): `h = D·(dx + dy) + (D2 − 2·D)·min(dx, dy)` = `D·max + (D2 − D)·min`, `D = 1`,
  `D2 = √2`. Integer form for bit-identical results: `D = 1000`, `D2 = 1414` (round(1000·√2)); heuristic and step
  costs use the same constants, so `h` stays admissible and consistent.
- Step cost = base × destination cell cost (1..254; 0 and 255 blocked); costs ≥ 1 keep `h` admissible. No corner
  cutting: a diagonal needs both orthogonal neighbours open.
- Deterministic order: lowest `f`, then highest `g`, then lowest cell; fixed neighbour order; generation stamps,
  no per-query clears; expansion budget → `BudgetExceeded`, request re-queued next tick (time slicing).
- JPS (Harabor & Grastien 2011) only on uniform-cost 8-connected grids (optimal; JPS+ precomputes jumps for
  static maps). HPA* (Botea et al. 2004) when grid side > 512 cells or expansion p99 > budget: 16×16 clusters,
  border entrances, cached intra-cluster costs, local A* refinement; an edit rebuilds only its cluster's edges.

```cpp
// engine/ai/include/engine/ai/grid_astar.h
#pragma once
#include <algorithm>
#include <cstdint>
#include <span>
#include <tuple>
#include <vector>
#include "engine/platform/expected.h"   // engine::expected / engine::unexpected (M0 polyfill)

namespace engine::ai {
inline constexpr std::uint32_t kCostStraight = 1000, kCostDiagonal = 1414;
inline constexpr std::int32_t kDx[8] = {1, -1, 0, 0, 1, 1, -1, -1}, kDy[8] = {0, 0, 1, -1, 1, -1, 1, -1};
inline constexpr int kOpposite[8] = {1, 0, 3, 2, 7, 6, 5, 4};

struct Grid {
  std::int32_t width = 0, height = 0;
  std::span<const std::uint8_t> cost;   // 1..254 walkable, 0 and 255 blocked
  bool valid() const noexcept { return width > 0 && height > 0 && cost.size() == std::size_t(width) * std::size_t(height); }
  bool inside(std::int32_t x, std::int32_t y) const noexcept { return x >= 0 && y >= 0 && x < width && y < height; }
  std::uint32_t index(std::int32_t x, std::int32_t y) const noexcept { return std::uint32_t(y) * std::uint32_t(width) + std::uint32_t(x); }
  bool open(std::int32_t x, std::int32_t y) const noexcept { return inside(x, y) && cost[index(x, y)] != 0 && cost[index(x, y)] != 255; }
  std::uint64_t step(std::int32_t x, std::int32_t y, int d) const noexcept {   // 0 = move not allowed
    const std::int32_t nx = x + kDx[d], ny = y + kDy[d];
    const bool diagonal = kDx[d] != 0 && kDy[d] != 0;
    if (!open(nx, ny) || (diagonal && (!open(nx, y) || !open(x, ny)))) return 0;   // no corner cutting
    return std::uint64_t(diagonal ? kCostDiagonal : kCostStraight) * cost[index(nx, ny)];
  }
};
constexpr std::uint64_t octile(std::int64_t dx, std::int64_t dy) noexcept {
  const std::uint64_t ax = std::uint64_t(dx < 0 ? -dx : dx), ay = std::uint64_t(dy < 0 ? -dy : dy);
  return kCostStraight * std::max(ax, ay) + (kCostDiagonal - kCostStraight) * std::min(ax, ay);
}
enum class PathError : std::uint8_t { EmptyGrid, GridTooLarge, OutOfBounds, StartBlocked, GoalBlocked, Unreachable, BudgetExceeded };

class GridAStar {   // one instance per worker; all storage reserved at construction
 public:
  GridAStar(std::uint32_t max_cells, std::uint32_t max_expansions)
      : g_(max_cells), parent_(max_cells), stamp_(max_cells, 0u), max_expansions_(max_expansions) {
    open_.reserve(8ull * max_expansions + 1);   // pushes <= 1 + 8 * expansions
    path_.reserve(max_cells);
  }
  engine::expected<std::span<const std::uint32_t>, PathError> find(const Grid& g, std::int32_t sx, std::int32_t sy,
                                                                   std::int32_t gx, std::int32_t gy) {
    if (!g.valid()) return engine::unexpected(PathError::EmptyGrid);
    if (g.cost.size() > stamp_.size()) return engine::unexpected(PathError::GridTooLarge);
    if (!g.inside(sx, sy) || !g.inside(gx, gy)) return engine::unexpected(PathError::OutOfBounds);
    if (!g.open(sx, sy)) return engine::unexpected(PathError::StartBlocked);
    if (!g.open(gx, gy)) return engine::unexpected(PathError::GoalBlocked);
    if (++query_ == 0) { std::fill(stamp_.begin(), stamp_.end(), 0u); query_ = 1; }   // stamp wrap
    const std::uint32_t start = g.index(sx, sy), goal = g.index(gx, gy);
    open_.clear();
    relax(start, 0, start, octile(gx - sx, gy - sy));
    for (std::uint32_t expansions = 0; !open_.empty();) {
      std::pop_heap(open_.begin(), open_.end(), lower);
      const Node n = open_.back();
      open_.pop_back();
      if (n.g != g_[n.cell]) continue;                                  // stale duplicate (lazy deletion)
      if (n.cell == goal) return reconstruct(start, goal);
      if (++expansions > max_expansions_) return engine::unexpected(PathError::BudgetExceeded);
      const std::int32_t x = std::int32_t(n.cell % std::uint32_t(g.width)), y = std::int32_t(n.cell / std::uint32_t(g.width));
      for (int d = 0; d < 8; ++d) {                                     // fixed neighbour order
        const std::uint64_t s = g.step(x, y, d);
        const std::uint32_t c = g.index(x + kDx[d], y + kDy[d]);
        if (s == 0 || (stamp_[c] == query_ && n.g + s >= g_[c])) continue;
        relax(c, n.g + s, n.cell, n.g + s + octile(gx - x - kDx[d], gy - y - kDy[d]));
      }
    }
    return engine::unexpected(PathError::Unreachable);
  }
 private:
  struct Node { std::uint64_t f, g; std::uint32_t cell; };
  static bool lower(const Node& a, const Node& b) noexcept {   // heap top = min f, then max g, then min cell
    return std::tie(b.f, a.g, b.cell) < std::tie(a.f, b.g, a.cell);
  }
  void relax(std::uint32_t c, std::uint64_t g, std::uint32_t parent, std::uint64_t f) {
    stamp_[c] = query_, g_[c] = g, parent_[c] = parent;
    open_.push_back(Node{f, g, c});
    std::push_heap(open_.begin(), open_.end(), lower);
  }
  std::span<const std::uint32_t> reconstruct(std::uint32_t start, std::uint32_t goal) {
    path_.clear();
    for (std::uint32_t c = goal; c != start; c = parent_[c]) path_.push_back(c);
    path_.push_back(start);
    std::reverse(path_.begin(), path_.end());
    return path_;
  }
  std::vector<std::uint64_t> g_;
  std::vector<std::uint32_t> parent_, stamp_, path_;
  std::vector<Node> open_;
  std::uint32_t max_expansions_, query_ = 0;
};
}  // namespace engine::ai
```

## 2. Flow fields (10k+ units sharing goals)

Per goal: **cost field** (uint8, §1 convention) → **integration field** (uint32 cost-to-goal: Dijkstra from the goal
set with the §1 step costs, so `integration[c]` equals the optimal A* cost from `c`) → **direction field** (uint8
index of the neighbour minimising `step + integration[n]`, i.e. on an optimal path; 8 = none). Units sample their
cell's direction each tick as the preferred velocity fed to ORCA (§3).

- Sector tiles (Emerson, Game AI Pro ch. 23): fixed sectors (16×16 default) with portals on shared edges; A* over
  the portal graph picks the route's sectors; integration runs only there. Tiles are cached by `(sector, goal
  portal or cell, cost_field_version)`, LRU against a byte budget; a cost edit bumps only its sector's version.
- Integer Dijkstra on 8 directions shows 45° banding; the eikonal alternative (fast marching / fast iterative
  method, continuum crowds) is smoother but needs float `sqrt` per cell — lockstep only under the strict-FP
  rules. Default: integer Dijkstra, ORCA smooths the motion. One job per (goal, sector) tile.

```cpp
// engine/ai/include/engine/ai/flow_field.h
#pragma once
#include <algorithm>
#include <cstdint>
#include <functional>
#include <span>
#include <vector>
#include "engine/ai/grid_astar.h"

namespace engine::ai {
inline constexpr std::uint32_t kUnreached = 0xFFFFFFFFu;
inline constexpr std::uint8_t kNoDirection = 8;

// integration/direction sized to the cell count; heap capacity reserved by the caller (8 * cells + goals).
inline bool build_flow_field(const Grid& g, std::span<const std::uint32_t> goals, std::span<std::uint32_t> integration,
                             std::span<std::uint8_t> direction, std::vector<std::uint64_t>& heap) {
  if (!g.valid() || integration.size() != g.cost.size() || direction.size() != g.cost.size() || goals.empty()) return false;
  std::fill(integration.begin(), integration.end(), kUnreached);
  heap.clear();
  const auto push = [&](std::uint32_t dist, std::uint32_t cell) {   // key = dist << 32 | cell: ties -> lower cell
    heap.push_back((std::uint64_t{dist} << 32) | cell);
    std::push_heap(heap.begin(), heap.end(), std::greater<>{});
  };
  for (const std::uint32_t goal : goals) {
    if (goal >= g.cost.size() || !g.open(std::int32_t(goal % std::uint32_t(g.width)), std::int32_t(goal / std::uint32_t(g.width))))
      return false;
    integration[goal] = 0;
    push(0, goal);
  }
  while (!heap.empty()) {
    std::pop_heap(heap.begin(), heap.end(), std::greater<>{});
    const std::uint32_t dist = std::uint32_t(heap.back() >> 32), cell = std::uint32_t(heap.back());
    heap.pop_back();
    if (dist != integration[cell]) continue;
    const std::int32_t x = std::int32_t(cell % std::uint32_t(g.width)), y = std::int32_t(cell / std::uint32_t(g.width));
    for (int d = 0; d < 8; ++d) {                                     // relax n: cost of stepping n -> cell
      const std::int32_t nx = x + kDx[d], ny = y + kDy[d];
      if (!g.open(nx, ny)) continue;
      const std::uint64_t s = g.step(nx, ny, kOpposite[d]);
      const std::uint32_t n = g.index(nx, ny);
      if (s == 0 || dist + s >= integration[n]) continue;
      integration[n] = std::uint32_t(std::min<std::uint64_t>(dist + s, kUnreached - 1));
      push(integration[n], n);
    }
  }
  for (std::uint32_t cell = 0; cell < g.cost.size(); ++cell) {       // direction = argmin(step + integration)
    direction[cell] = kNoDirection;
    if (integration[cell] == kUnreached || integration[cell] == 0) continue;
    const std::int32_t x = std::int32_t(cell % std::uint32_t(g.width)), y = std::int32_t(cell / std::uint32_t(g.width));
    std::uint64_t best = ~std::uint64_t{0};
    for (std::uint8_t d = 0; d < 8; ++d) {
      const std::uint64_t s = g.step(x, y, d);
      if (s == 0 || integration[g.index(x + kDx[d], y + kDy[d])] == kUnreached) continue;
      const std::uint64_t v = s + integration[g.index(x + kDx[d], y + kDy[d])];
      if (v < best) { best = v; direction[cell] = d; }
    }
  }
  return true;
}
}  // namespace engine::ai
```

## 3. Local avoidance: ORCA

Agent A, neighbour B: `p = pB − pA`, `v = vA − vB`, `r = rA + rB`, horizon `τ`. The velocity obstacle is the cone
truncated by the disc of radius `r/τ` centred at `p/τ`. With `u` = vector from `v` to the closest point on the VO
boundary and `n` its outward normal: `ORCA_A|B = { v' | (v' − (vA + ½u)) · n ≥ 0 }` (each agent takes half).
Overlapping (`|p| ≤ r`): use the sim step `Δt` instead of `τ`. New velocity = point of `∩ ORCA ∩ disc(max_speed)`
closest to the preferred velocity (2D incremental LP); infeasible ⇒ minimise the maximum penetration (LP3).
Determinism: neighbours sorted by `(dist², id)`, capped at `max_neighbors`, processed in that order (no
randomisation); coincident agents split along ±X by id; symmetric head-on deadlocks are broken by rotating every
preferred velocity the same way, `v' = (x − ε·y, y + ε·x)`, `ε = 0.01` (shared passing side).

```cpp
// engine/ai/include/engine/ai/orca.h
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <span>

namespace engine::ai {
struct Vec2 { float x = 0.0f, y = 0.0f; };
constexpr Vec2 operator+(Vec2 a, Vec2 b) noexcept { return {a.x + b.x, a.y + b.y}; }
constexpr Vec2 operator-(Vec2 a, Vec2 b) noexcept { return {a.x - b.x, a.y - b.y}; }
constexpr Vec2 operator*(float s, Vec2 a) noexcept { return {s * a.x, s * a.y}; }
constexpr float dot(Vec2 a, Vec2 b) noexcept { return a.x * b.x + a.y * b.y; }
constexpr float det(Vec2 a, Vec2 b) noexcept { return a.x * b.y - a.y * b.x; }
inline Vec2 normalize(Vec2 a) noexcept { const float l = std::sqrt(dot(a, a)); return l > 0.0f ? (1.0f / l) * a : Vec2{}; }
struct Line { Vec2 point, direction; };              // permitted half-plane lies left of `direction`
struct Agent { Vec2 pos, vel; float radius; std::uint32_t id; };
inline constexpr float kOrcaEpsilon = 1e-5f;

inline Line orca_line(const Agent& a, const Agent& b, float tau, float dt) noexcept {
  const Vec2 p = b.pos - a.pos, v = a.vel - b.vel;
  const float dist_sq = dot(p, p), r = a.radius + b.radius, r_sq = r * r;
  const bool colliding = dist_sq <= r_sq;
  const float inv_t = colliding ? 1.0f / dt : 1.0f / tau;
  const Vec2 w = v - inv_t * p;                       // cut-off disc centre -> relative velocity
  const float w_sq = dot(w, w), dot1 = dot(w, p);
  Line line{};
  Vec2 u{};
  if (colliding || (dot1 < 0.0f && dot1 * dot1 > r_sq * w_sq)) {           // project on the cut-off disc
    const float w_len = std::sqrt(w_sq);
    const Vec2 unit_w = w_len > kOrcaEpsilon ? (1.0f / w_len) * w : Vec2{a.id < b.id ? -1.0f : 1.0f, 0.0f};
    line.direction = Vec2{unit_w.y, -unit_w.x};
    u = (r * inv_t - w_len) * unit_w;
  } else {                                                                  // project on a leg
    const float leg = std::sqrt(dist_sq - r_sq);
    line.direction = det(p, w) > 0.0f ? (1.0f / dist_sq) * Vec2{p.x * leg - p.y * r, p.x * r + p.y * leg}    // left
                                      : (-1.0f / dist_sq) * Vec2{p.x * leg + p.y * r, -p.x * r + p.y * leg}; // right
    u = dot(v, line.direction) * line.direction - v;
  }
  line.point = a.vel + 0.5f * u;
  return line;
}
inline bool lp1(std::span<const Line> lines, std::size_t no, float radius, Vec2 opt, bool dir_opt, Vec2& result) noexcept {
  const float dp = dot(lines[no].point, lines[no].direction);
  const float disc = dp * dp + radius * radius - dot(lines[no].point, lines[no].point);
  if (disc < 0.0f) return false;                       // max-speed disc fully invalidates line `no`
  float t_left = -dp - std::sqrt(disc), t_right = -dp + std::sqrt(disc);
  for (std::size_t i = 0; i < no; ++i) {
    const float denom = det(lines[no].direction, lines[i].direction);
    const float numer = det(lines[i].direction, lines[no].point - lines[i].point);
    if (std::fabs(denom) <= kOrcaEpsilon) { if (numer < 0.0f) return false; continue; }   // parallel
    const float t = numer / denom;
    if (denom >= 0.0f) t_right = std::min(t_right, t); else t_left = std::max(t_left, t);
    if (t_left > t_right) return false;
  }
  const float t = dir_opt ? (dot(opt, lines[no].direction) > 0.0f ? t_right : t_left)
                          : std::clamp(dot(lines[no].direction, opt - lines[no].point), t_left, t_right);
  result = lines[no].point + t * lines[no].direction;
  return true;
}
inline std::size_t lp2(std::span<const Line> lines, float radius, Vec2 opt, bool dir_opt, Vec2& result) noexcept {
  result = dir_opt ? radius * opt : (dot(opt, opt) > radius * radius ? radius * normalize(opt) : opt);
  for (std::size_t i = 0; i < lines.size(); ++i) {
    if (det(lines[i].direction, lines[i].point - result) <= 0.0f) continue;   // constraint i satisfied
    const Vec2 keep = result;
    if (!lp1(lines, i, radius, opt, dir_opt, result)) { result = keep; return i; }
  }
  return lines.size();
}
// scratch.size() >= lines.size(); the first `num_static` lines are obstacle lines (never relaxed).
inline void lp3(std::span<const Line> lines, std::size_t num_static, std::size_t begin, float radius, Vec2& result,
                std::span<Line> scratch) noexcept {
  float distance = 0.0f;
  for (std::size_t i = begin; i < lines.size(); ++i) {
    if (det(lines[i].direction, lines[i].point - result) <= distance) continue;
    std::size_t n = 0;
    for (std::size_t k = 0; k < num_static; ++k) scratch[n++] = lines[k];
    for (std::size_t j = num_static; j < i; ++j) {
      Line l;
      const float d = det(lines[i].direction, lines[j].direction);
      if (std::fabs(d) <= kOrcaEpsilon) {
        if (dot(lines[i].direction, lines[j].direction) > 0.0f) continue;   // same direction
        l.point = 0.5f * (lines[i].point + lines[j].point);                 // opposite direction
      } else {
        l.point = lines[i].point + (det(lines[j].direction, lines[i].point - lines[j].point) / d) * lines[i].direction;
      }
      l.direction = normalize(lines[j].direction - lines[i].direction);
      scratch[n++] = l;
    }
    const Vec2 keep = result;
    if (lp2(scratch.first(n), radius, Vec2{-lines[i].direction.y, lines[i].direction.x}, true, result) < n) result = keep;
    distance = det(lines[i].direction, lines[i].point - result);
  }
}

// neighbours sorted by (dist_sq, id) and capped; lines.size() and scratch.size() >= neighbours.size().
inline Vec2 orca_velocity(const Agent& self, std::span<const Agent> neighbours, Vec2 preferred, float max_speed,
                          float tau, float dt, std::span<Line> lines, std::span<Line> scratch) noexcept {
  if (!(tau > 0.0f) || !(dt > 0.0f) || !(max_speed >= 0.0f) || !std::isfinite(preferred.x) || !std::isfinite(preferred.y))
    return Vec2{};
  for (std::size_t i = 0; i < neighbours.size(); ++i) lines[i] = orca_line(self, neighbours[i], tau, dt);
  const std::span<const Line> active = lines.first(neighbours.size());
  Vec2 result;
  const std::size_t fail = lp2(active, max_speed, preferred, false, result);
  if (fail < active.size()) lp3(active, 0, fail, max_speed, result, scratch);
  return result;
}
}  // namespace engine::ai
```

## 4. Spatial hash for neighbour queries; job-parallel crowd step

- `SpatialHash` (`engine/ai/include/engine/ai/spatial_hash.h`): query radius `R = max_speed · τ + 2 · max_radius`,
  cell size = `R`, so a query touches 3×3 cells (reject `radius > cell` or NaN radius). Cell = `floor(v / cell)`
  clamped to ±1e9; non-finite → cell 0 (such agents never pass `d² ≤ r²`). Bounded maps index cells directly;
  unbounded worlds hash `((cx · 73856093) XOR (cy · 19349663)) & (2^k − 1)` (Teschner et al. 2003, uint32 wrap),
  `2^k = bit_ceil(2 · max_agents)`; a query skips slots already visited (≤ 9) so a collided slot is not scanned twice.
- Build = counting sort into `start[2^k + 1]` / `items[n]`: count per slot → exclusive prefix sum → scatter in
  ascending agent index. O(n), stable, storage sized at init. Parallel build: per-thread histograms, prefix over
  `(slot, thread)`, scatter per thread in index order — identical output for any thread count.
- RTS box selection: loose octree, 4-deep LOD hierarchy (legacy). Crowd tick, one job batch per phase: **build
  hash** → **ORCA** per agent (reads positions/velocities, writes `new_vel[i]`) → **integrate** (`pos += new_vel ·
  Δt`, swap). No phase reads its own writes, so `--threads 1` and parallel runs hash identically.

## 5. Lockstep determinism; 3D navmesh with Recast/Detour

`lockstep_cross_platform`: grid and flow costs are integers (§1–§2). ORCA uses only `+ − × ÷ √`, which IEEE 754
rounds correctly, so float ORCA is bit-identical **only** under the `math-physics-and-determinism` rules
(`-ffp-contract=off`, `/fp:strict`, no FMA, no `-ffast-math`, scalar SSE2/NEON, fixed evaluation order);
otherwise run it in Q16.16 fixed point (int32 storage, int64 intermediates, integer `sqrt`). Never iterate
unordered containers; hash positions, velocities and path cursors every tick in the replay gate.

Recast `rcConfig` derivation (RecastDemo convention; starting values: probe at build time, tune with the overlay):

| field | formula | starting value |
| --- | --- | --- |
| `cs`, `ch` | cell size / height (m) | `cs = agent_radius / 2` (outdoor) to `/ 3` (indoor); `ch = cs / 2` |
| `walkableHeight`, `walkableClimb` | `ceil(agent_height / ch)`, `floor(agent_max_climb / ch)` | 2.0 m, 0.9 m |
| `walkableRadius`, `walkableSlopeAngle` | `ceil(agent_radius / cs)`, degrees | 0.6 m, 45 |
| `maxEdgeLen`, `maxSimplificationError` | `edge_max_len / cs`, contour error (cells) | 12 m, 1.3 |
| `minRegionArea` / `mergeRegionArea`, `maxVertsPerPoly` | `region_min_size²` / `region_merge_size²` (cells), ≤ `DT_VERTS_PER_POLYGON` (6) | 8² / 20², 6 |
| `detailSampleDist`, `detailSampleMaxError` | `cs × sample_dist` (0 if `sample_dist < 0.9`), `ch × max_error` | 6, 1 |
| `tileSize`, `borderSize` (tiled) | cells per tile side, `walkableRadius + 3` | 32–64 |

- Tiled navmesh, 32-bit `dtPolyRef`: `tileBits = min(log2(bit_ceil(tiles_x · tiles_y)), 14)`, `polyBits = 22 −
  tileBits` (salt keeps ≥ 10 bits), `maxTiles = 2^tileBits`, `maxPolys = 2^polyBits`; bigger worlds use
  `DT_POLYREF64` or regions.
- Streaming: tiles keyed `(tx, ty)` aligned to world streaming cells, cooked from the mesh cook's nav-mesh input
  product (one cook pass emits render LODs, collision proxies, meshlet clusters and nav-mesh input); `addTile` /
  `removeTile` only at the sim structural barrier; dynamic obstacles via `dtTileCache` (tier2+). One
  `dtNavMeshQuery` per worker (not thread-safe); the `dtNavMesh` is read-only while queries run.
- Agent path: `findPath` (polygon corridor) → `findStraightPath` (string pulling) → `dtPathCorridor` with periodic
  `optimizePathVisibility` / `optimizePathTopology`; off-mesh links (jump, ladder, door) carry area + flags and
  are traversed by an animation-driven state, then `moveOverOffmeshConnection`.
- Large worlds: Detour stores float world coordinates; keep each navmesh region within ±8 km of its origin
  (ulp(8192) = 2^-10 m ≈ 0.98 mm) and convert at the `WorldPosition` boundary.

## 6. Decision-making and AI LOD

| technique | choose when | invariant |
| --- | --- | --- |
| behavior tree | authored readable sequences (action/shooter enemies, bosses) | flattened node array + per-agent blackboard and running-node index; event-driven re-evaluation |
| utility | many competing needs tuned by design (sims, colony, RTS commander) | `score = Π c'_i`, `c_i` clamped to [0, 1] (NaN ⇒ 0), compensation `c' = c + (1 − c)·(1 − 1/n)·c`; empty ⇒ 0; ties by action id |
| GOAP | emergent multi-step plans over boolean facts (tier2+ shooters) | A* over world-state bitsets bounded by `max_expansions` and plan depth; replan on fact change only |
| FSM | ≤ 5 states, no designer tooling (tier1, fallback) | table-driven transitions |

AI LOD (deterministic): period by band (legacy crowd bands: ≤ 10 m every tick, ≤ 40 m every 2, ≤ 100 m every 4–8),
phase-staggered by `(tick + entity_id) % period == 0`; path requests go through a FIFO with a per-tick expansion
budget; extras beyond the active radius only sample flow fields. Budget `ai_budget_ms = ai_share × 1000 /
sim_tick_hz`; legacy 60 Hz split gave 2.0 ms to gameplay + physics + AI together — a start point, not a fact.

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| float `f`/`g` or unordered tie-breaks in A* under lockstep | platform-dependent paths, desync | integer costs, `(f, −g, cell)` order |
| per-agent A* for thousands of units with a shared goal | `agents × expansions` blow-up | sector flow fields |
| per-agent RVO with all-pairs scans for ≥ 50 visible agents | O(n²) | spatial hash + group ORCA / flow field |
| neighbour lists in hash or insertion order | thread-count-dependent results | sort by `(dist², id)` |
| writing velocities in place during the ORCA phase | read-after-write races | double-buffered `new_vel` |
| shared `dtNavMeshQuery`; `addTile` during queries | data races | one query per worker; tile edits at barrier |
| heap allocation per path query; unbounded GOAP/path search | hot-path allocation, frame spikes | reserved storage, stamps, expansion budgets |
| AI decisions reading render or animation state | sim depends on presentation | ECS sim data + `InputSnapshot` only |

## Fallback ladder

flow fields + ORCA → per-group A* + steering → per-unit A* at reduced unit count (shared ladder row, in order).

| step | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| 0 → 1 | `perf` p99 over budget with flow fields + ORCA, or `replay` mismatch traced to ORCA/flow code | smooth mass movement: groups share one A* path + separation/cohesion steering; more chokepoint jams |
| 1 → 2 | per-group A* still over budget or non-deterministic | unit count: cap `max_units` at what the A* budget sustains (ADR records it); RTS scale shrinks |

## Milestone acceptance

Unit (`ctest -L unit`; random maps from M0 `PCG32`, seed 1234): `astar_start_equals_goal`, `astar_empty_grid_0x0`,
`astar_cost_size_mismatch`, `astar_grid_too_large`, `astar_start_negative_or_int_max_out_of_bounds`,
`astar_start_or_goal_blocked`, `astar_walled_goal_unreachable`, `astar_budget_exceeded_at_limit_plus_one`,
`astar_no_corner_cutting`, `astar_cost_equals_flow_integration_on_1000_random_maps`, `astar_query_stamp_wraparound`,
`flow_goal_zero_and_unreachable_max`, `flow_following_directions_reaches_goal_at_astar_cost`,
`flow_blocked_or_out_of_range_goal_rejected`, `flow_empty_goal_set_rejected`, `flow_multi_goal_takes_min`,
`orca_no_neighbours_returns_clamped_preferred`, `orca_head_on_min_separation_ge_radii_600_ticks`,
`orca_head_on_with_bias_passes`, `orca_coincident_agents_split_by_id`, `orca_nan_preferred_returns_zero`,
`orca_zero_or_negative_tau_dt`, `orca_dense_infeasible_speed_le_max`, `hash_empty_set`,
`hash_query_equals_brute_force`, `hash_agent_on_cell_boundary`, `hash_nan_and_1e30_positions_never_visited`,
`hash_radius_gt_cell_rejected`, `recast_params_match_formula_table`, `detour_tile_bits_sum_le_22`,
`utility_empty_and_nan_zero`, `utility_single_consideration_no_compensation`, `bt_running_node_resumes`,
`ai_lod_phase_stagger_deterministic`.

Gates (`python3 scripts/verify.py --milestone <ID>`): `replay` — 600 ticks, seed 1234, crowd scenario at the
vertical-slice unit count, identical hash twice and with `--threads 1`; with `lockstep_cross_platform` the
committed `tests/replays/smoke.hash` must match on every CI OS. `tsan` — parallel hash build + ORCA phase clean.
`perf` — `ai_tick_p99_ms ≤ ai_share × 1000 / sim_tick_hz` at the slice unit count (10,000 for `3d_rts_mass_units`).

## Host cooperation

- `role_bindings["navigation-ai-and-crowds"]` names the host role (AI/gameplay); the builder delegates the
  implementation to it as a subagent with this blueprint as the brief and keeps every gate. Load host path rules
  matching `engine/ai/**` before writing; reviews go to bound `performance` and `architecture` roles.
- Content: navmesh input comes from cooked level meshes; request a test level via an Asset Request Brief for
  `mesh_3d` or `terrain_world` (`scripts/builder_ctl.py brief`), else the procedural fallback grid.

## Sources (verified 2026-12)

- Recast/Detour: https://github.com/recastnavigation/recastnavigation , https://recastnav.com (tagged release, defaults: probe at build time)
- ORCA: van den Berg et al., "Reciprocal n-Body Collision Avoidance", https://gamma.cs.unc.edu/ORCA/ ; RVO2 https://github.com/snape/RVO2
- Flow field tiles: Emerson, Game AI Pro ch. 23, http://www.gameaipro.com/ ; Treuille et al., "Continuum Crowds", SIGGRAPH 2006
- Heuristics: http://theory.stanford.edu/~amitp/GameProgramming/Heuristics.html . Papers/talks (URLs: probe at build time):
  JPS (Harabor & Grastien, AAAI 2011), HPA* (Botea et al., JOGD 2004), spatial hashing (Teschner et al., VMV 2003),
  GOAP (Orkin, GDC 2006), utility compensation (Mark & Lewis, "Building a Better Centaur", GDC 2015)
