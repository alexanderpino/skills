# UI, Text and HUD — Blueprint

> **Load when** a milestone lists `ui-text-and-hud`: shipping HUD/menus, text rendering, localisation, DPI, HDR UI,
> gamepad navigation, accessibility, XR panels, or the dev-only debug UI. Gates: `unit`, `visual`, `replay` (UI
> intents), `perf`, `xr_stereo` (XR panels). **Module paths** `engine/ui/` · **Tiers** tier1_indie (MSDF + simple
> shaping), tier2_aa / tier3_aaa (adds complex-script shaping, bidi, XR panels) · **Prerequisite blueprints**
> `core-memory-and-cpp23`, `rendering-2d-and-3d` (post chain, sprite pipeline), `input-haptics-and-xr` (`ContextStack`,
> actions, XR aim poses), `assets-providers-and-cooker` (font/atlas cook).

Builds on M0 `engine/input` (`ContextStack`, `InputSnapshot`, `Pose6DoF`), `engine/renderer` (`RenderSnapshot`,
`CpuReferenceRenderer`) and `engine/sim` `extract()`. The UI is a renderer feature that runs **after tone mapping**
and a consumer of read-only snapshots; it never writes the ECS.

## Decision summary

| context | default | choose the alternative when | rung-1 fallback |
| --- | --- | --- | --- |
| dev/debug UI (all tiers) | Dear ImGui 1.92.x, dev builds only (`ENGINE_DEV_UI=ON`), compiled out of Ship | — | console + log only |
| shipping HUD/menus tier1 | own retained-mode UI, MSDF text, simple shaping (cmap + kerning pairs) | HarfBuzz as soon as one shipped locale needs complex scripts (Arabic, Hebrew, Devanagari, Thai) or OpenType ligatures | SDF text |
| shipping UI tier2/tier3 | same + HarfBuzz + UAX #9 bidi + UAX #14 line breaking + data binding | licensed UI middleware only behind an `IUiBackend` adapter, by ADR | SDF text |
| text raster | MSDF atlas (atlas em 32–48 px, `pxRange` 4) | SDF when corners may round (body text, large atlases); bitmap when text uses ≤ 2 fixed pixel-art sizes | SDF → bitmap atlas |
| HUD scaling | fullscreen: viewport scale `h_px / 1080` × user scale; windowed/dev UI: OS display scale | — | fixed 1080p layout, letterboxed |
| HDR output | UI composed after tonemap, in linear, at paper-white nits, encoded once | — | SDR swapchain |
| XR | world-space panels (render-to-texture, Forward+ MSAA) + ray/poke focus | `XrCompositionLayerQuad` for text-heavy panels when occlusion by scene is not needed | head-locked panel with lazy follow |

## 1. Two UI stacks: dev Dear ImGui vs shipping HUD

- **Dear ImGui** is for profiler, console, debug HUDs, programmer tools: immediate mode, no persistent state,
  ~1 ms for complex layouts (legacy estimate — re-measure). Never ship player-facing UI in it (no authored focus
  graph, localisation pipeline, safe-area or HDR paper-white contract) and never build a retained scene graph on it.
- 1.92 dynamic fonts: the renderer backend sets `ImGuiBackendFlags_RendererHasTextures` (`IMGUI_HAS_TEXTURES`,
  `IMGUI_VERSION_NUM >= 19198`) and services `ImDrawData::Textures`: `ImTextureStatus_WantCreate` →
  create + upload, `ImTextureStatus_WantUpdates` → upload the listed rects, `ImTextureStatus_WantDestroy` → destroy after
  the frame's fence retires; then set the status. Scale with `style.FontScaleDpi = display_scale`; size via
  `ImGui::PushFont(nullptr, px)` (never pass `GetFontSize()` back). Check every name against the pinned headers
  (master already shows 1.93 WIP).
- Editor UI tiers (in-engine overlay vs out-of-process editor over the C ABI) belong to `gameplay-scripting-and-editor`.
  Never cross streams: no ImGui inside a native editor window, no editor toolkit rendering into the engine swapchain.
- ImGui and its fonts live under `engine/ui/dev/`, compiled only in Dev/Debug; `layering_lint.py` fails a Ship build
  that links it.

## 2. Retained-mode game UI architecture

```
sim tick --extract()--> UiModel (POD, read-only: health, ammo, quest text ids, inventory slots)
  --> bindings: changed fields only -> node props (dirty bits) --> layout (measure bottom-up, arrange top-down, dirty subtrees)
  --> text: shape changed strings (cache) --> emit UiQuad[] (frame linear alloc) --> UI pass after tonemap
input ContextStack "ui" --> focus/pointer --> UiIntent queue --> consumed by sim at the NEXT tick (recorded in replays)
```

- Nodes are a flat pool (`HandlePool<UiNodeTag, UiNode, kMaxUiNodes>`, `Handle<UiNodeTag>` refs) with parent / first-child /
  next-sibling indices; screens are data (JSON in `assets/raw/ui/`), hot-reloadable at a frame boundary.
- **Data binding** maps a `UiModel` field to a node property with a formatter. The model is extracted after the sim
  tick like `RenderSnapshot`; the UI reads it and nothing else. Text formatting uses `std::format_to_n` into fixed
  per-node buffers; re-shape only when the bytes changed (compare, then hash for the shape cache).
- **UI → sim** only through `UiIntent{kind, a, b}` records; they enter the next tick as input commands, so menus
  are replayable and rollback-safe. The UI never mutates components, never calls gameplay code.
- **Batching:** one pipeline, one 2D-array texture holding MSDF pages and UI sprite pages (all RGBA8), per-quad clip
  rect tested in the pixel shader (no scissor splits), painter's order = tree order. Draws split only at blend-mode
  changes or render-to-texture boundaries; a HUD frame target is ≤ 4 draws.

```cpp
// engine/ui/include/engine/ui/layout.h
#pragma once
#include <cmath>
#include <cstddef>
#include <cstdint>

namespace engine::ui {
struct Rect { float x, y, w, h; };                      // UI points, origin top-left, +y down
struct Anchors { float min_x, min_y, max_x, max_y; };   // fractions of the parent, [0,1]
struct Offsets { float left, top, right, bottom; };     // points added to the anchored edges

// min edge = parent.min + anchor_min * parent.size + offset_min; max edge likewise. Inverted -> size 0.
[[nodiscard]] constexpr Rect anchor_rect(Rect p, Anchors a, Offsets o) noexcept {
  const float x0 = p.x + a.min_x * p.w + o.left, y0 = p.y + a.min_y * p.h + o.top;
  const float x1 = p.x + a.max_x * p.w + o.right, y1 = p.y + a.max_y * p.h + o.bottom;
  return {x0, y0, x1 > x0 ? x1 - x0 : 0.0f, y1 > y0 ? y1 - y0 : 0.0f};
}
// Snap each edge independently at the final scale: crisp 1-pt lines, no accumulated size drift.
[[nodiscard]] inline Rect to_pixels(Rect r, float scale) noexcept {
  const float x0 = std::round(r.x * scale), y0 = std::round(r.y * scale);
  return {x0, y0, std::round((r.x + r.w) * scale) - x0, std::round((r.y + r.h) * scale) - y0};
}

struct alignas(16) UiQuad {                     // StructuredBuffer element, 4 rows of 16 B; VS expands 4 corners
  float x0, y0, x1, y1;                         // pixels, snapped
  float u0, v0, u1, v1;                         // page-local UVs
  float clip_x0, clip_y0, clip_x1, clip_y1;     // pixels; PS discards outside
  std::uint32_t color_rgba8;                    // sRGB-authored; PS decodes, then premultiplies in linear
  std::uint32_t page_and_mode;                  // bits 0..15 2D-array page; 16..17 mode 0 solid 1 sprite 2 MSDF 3 SDF
  float screen_px_range;                        // text: precomputed (2D); 0 => derive from derivatives (3D/XR)
  std::uint32_t pad0;                           // explicit padding, keeps the row whole
};
static_assert(sizeof(UiQuad) == 64 && alignof(UiQuad) == 16);
static_assert(offsetof(UiQuad, clip_x0) == 32 && offsetof(UiQuad, color_rgba8) == 48);
}  // namespace engine::ui
```

Layout: anchors + offsets for HUD; flex row/column containers (measure, distribute `grow` weights, wrap) for menus.
Only dirty subtrees re-layout; DPI, safe-area, text-scale or locale changes re-layout everything.

## 3. UTF-8 everywhere

- Every string in the engine, in files and over the C ABI is UTF-8 (no BOM). Convert to UTF-16 only inside
  `engine/platform/` where an OS API demands it. Decode code points only in shaping/layout.
- Player-visible text is referenced by `StrongID<TextTag>` into per-locale string tables (`assets/raw/loc/<locale>.json`);
  never key by English text. Plurals by CLDR plural category; placeholders are named (`{count}`), never positional.
- Ill-formed input decodes to U+FFFD with maximal-subpart advance; never assert on player or network text.

```cpp
// engine/ui/include/engine/ui/utf8.h
#pragma once
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace engine::ui {
inline constexpr char32_t kReplacement = 0xFFFD;

// Decodes the scalar value at s[i] and advances i (requires i < s.size()). Well-formed ranges per Unicode
// Core Spec ch. 3, Table 3-7: rejects overlongs (C0, C1, E0 80..9F, F0 80..8F), surrogates (ED A0..BF),
// > U+10FFFF (F4 90.., F5..FF), stray continuations, truncation. A bad trailing byte is NOT consumed.
[[nodiscard]] constexpr char32_t utf8_next(std::string_view s, std::size_t& i) noexcept {
  if (i >= s.size()) return kReplacement;
  const auto b0 = static_cast<std::uint8_t>(s[i]);
  ++i;
  if (b0 < 0x80) return b0;
  std::size_t len = 0;
  char32_t cp = 0;
  std::uint8_t lo = 0x80, hi = 0xBF;
  if (b0 >= 0xC2 && b0 <= 0xDF) { len = 2; cp = b0 & 0x1Fu; }
  else if (b0 >= 0xE0 && b0 <= 0xEF) { len = 3; cp = b0 & 0x0Fu; if (b0 == 0xE0) lo = 0xA0; if (b0 == 0xED) hi = 0x9F; }
  else if (b0 >= 0xF0 && b0 <= 0xF4) { len = 4; cp = b0 & 0x07u; if (b0 == 0xF0) lo = 0x90; if (b0 == 0xF4) hi = 0x8F; }
  else return kReplacement;                               // 80..C1, F5..FF
  for (std::size_t k = 1; k < len; ++k) {
    if (i >= s.size()) return kReplacement;               // truncated sequence
    const auto b = static_cast<std::uint8_t>(s[i]);
    if (b < lo || b > hi) return kReplacement;            // leave b for the next call
    cp = (cp << 6) | (b & 0x3Fu);
    lo = 0x80; hi = 0xBF; ++i;
  }
  return cp;
}
[[nodiscard]] constexpr char32_t utf8_first(std::string_view s) noexcept { std::size_t i = 0; return utf8_next(s, i); }
static_assert(utf8_first("\xE2\x82\xAC") == 0x20AC && utf8_first("\xF0\x9F\x98\x80") == 0x1F600);
static_assert(utf8_first("\xC0\xAF") == kReplacement && utf8_first("\xED\xA0\x80") == kReplacement);
static_assert(utf8_first("\xF4\x90\x80\x80") == kReplacement && utf8_first("\xE2\x82") == kReplacement);
}  // namespace engine::ui
```

## 4. Shaping, line breaking, localisation, fallback fonts

Pipeline per string: UTF-8 → itemise into runs by script and bidi level (UAX #9) → pick a font per run from the
locale's fallback chain (first font whose cmap covers the run; else `.notdef` counted as a lint error) → shape
(HarfBuzz `hb_buffer_add_utf8` + `hb_shape` → glyph ids, advances, offsets) → line break (UAX #14 opportunities,
greedy fill to the box width) → reorder lines visually → glyph quads.
- Simple path (tier1 Latin/Cyrillic/Greek/CJK without vertical text): cmap lookup + kerning pairs from the cooked
  atlas JSON; it must produce identical results to HarfBuzz on the Latin golden strings, so switching is invisible.
- Shape results are cached by `(string bytes hash, font id, size bucket, locale)`; steady-state HUD frames shape
  nothing. Shaping allocations come from a UI arena reset per screen, never the per-frame hot path.
- Pseudo-localisation build: every string expanded by 40 % and bracketed (`[Ŝéţţîñĝš ___]`) — no clipping, no
  overlap, no truncation without ellipsis glyph U+2026.
- Number/date formatting per locale; never concatenate translated fragments.

## 5. SDF / MSDF glyph atlases

Fonts are `.ttf/.otf` under `assets/raw/fonts/` (licence recorded in an ADR). The cooker builds an MSDF atlas
(msdfgen / msdf-atlas-gen, MIT) per font: em size `S_atlas` px, distance range `pxRange` atlas px, glyph padding
≥ `pxRange / 2`, pages 2048² RGBA8 KTX2 **uncompressed** (block compression corrupts the per-channel distances that
the median reconstructs), metrics + kerning JSON beside it.

Formulas (msdfgen): `sd = median(r, g, b)`; `screenPxDistance = screenPxRange × (sd − 0.5)`;
`opacity = clamp(screenPxDistance + 0.5, 0, 1)`. 2D unrotated: `screenPxRange = pxRange × S_screen / S_atlas`
(pxRange 2, 32-px atlas glyph drawn at 72 px ⇒ 72/32 × 2 = 4.5). 3D/XR: `unitRange = pxRange / atlasSize`,
`screenTexSize = 1 / sqrt(ddx(uv)² + ddy(uv)²)` per component, `screenPxRange = max(0.5 × dot(unitRange, screenTexSize), 1)`.
Invariants: `screenPxRange ≥ 1` always; < 2 anti-aliasing likely fails ⇒ smallest on-screen em
`S_screen,min = 2 × S_atlas / pxRange` (S_atlas 32, pxRange 4 ⇒ 16 px); outlines/glows/shadows extend at most
`screenPxRange / 2` screen px beyond the edge. Smaller text needs a smaller-em atlas or the bitmap path.

```cpp
// engine/ui/include/engine/ui/msdf.h — CPU reference; the pixel shader is a 1:1 port.
#pragma once
#include <algorithm>

namespace engine::ui {
[[nodiscard]] constexpr float median3(float r, float g, float b) noexcept {
  return std::max(std::min(r, g), std::min(std::max(r, g), b));
}
[[nodiscard]] constexpr float screen_px_range(float px_range, float screen_em_px, float atlas_em_px) noexcept {
  if (!(px_range > 0.0f) || !(screen_em_px > 0.0f) || !(atlas_em_px > 0.0f)) return 1.0f;  // zero/negative/NaN
  return std::max(px_range * screen_em_px / atlas_em_px, 1.0f);                              // never below 1
}
[[nodiscard]] constexpr float min_screen_em_px(float px_range, float atlas_em_px) noexcept {
  return px_range > 0.0f ? 2.0f * atlas_em_px / px_range : atlas_em_px;                    // screenPxRange >= 2
}
// MSDF: pass the three channels; SDF: pass r three times. Returns coverage in [0,1]; NaN -> 0.
[[nodiscard]] constexpr float msdf_coverage(float r, float g, float b, float spr) noexcept {
  const float o = spr * (median3(r, g, b) - 0.5f) + 0.5f;
  return o >= 0.0f ? std::min(o, 1.0f) : 0.0f;
}
static_assert(screen_px_range(2.0f, 72.0f, 32.0f) == 4.5f && min_screen_em_px(4.0f, 32.0f) == 16.0f);
static_assert(msdf_coverage(0.5f, 0.5f, 0.5f, 4.0f) == 0.5f && msdf_coverage(1.0f, 1.0f, 1.0f, 4.0f) == 1.0f);
}  // namespace engine::ui
```

- **SDF** (single channel, rung 1): same shader with `sd = r`; rounds sharp corners under magnification.
- **Bitmap atlas** (rung 2, and the `procedural_fallback`): glyphs rasterised per size bucket at cook time; rebuilt
  on DPI change. With no font at all, `tools/asset-pipeline/procedural_assets.py` must emit a built-in ASCII bitmap
  atlas (PNG + JSON) so M1 text renders without any content provider — add the generator if it is absent.

## 6. DPI scaling and safe areas

- Units are UI points. `px = round(pt × scale)`; windowed/dev UI: `scale = SDL_GetWindowDisplayScale(window) ×
  user_ui_scale` (pixel density × OS content scale, SDL ≥ 3.2.0); fullscreen HUD: `scale = viewport_h_px / 1080 ×
  user_ui_scale`. Relayout on `SDL_EVENT_WINDOW_DISPLAY_SCALE_CHANGED`, `SDL_EVENT_WINDOW_SAFE_AREA_CHANGED` and resize;
  MSDF needs no atlas rebuild.
- Safe area: `SDL_GetWindowSafeArea(window, &rect)` (notches, rounded corners, TV overscan; SDL ≥ 3.2.0) intersected
  with a user inset slider (0–10 % per edge). The layout root is the safe rect; backgrounds may bleed to the full
  window, interactive and critical information may not. Console title-safe requirements are NDA platform rules:
  declared in the profile, verified only on devkits.

## 7. HDR UI compositing and paper-white

Order: scene tone map (display-referred) → UI composited **in linear** → single encode (sRGB, PQ or scRGB). UI is
authored in sRGB, decoded to linear Rec.709, blended premultiplied. SDR: UI 1.0 = display white. HDR: UI 1.0 =
**paper-white** nits, configurable, typical 200–300 nits; default 203 nits (ITU-R BT.2408 HDR Reference White =
Graphics White, ≈ 58 % PQ). On Windows seed the default from `SDL_PROP_WINDOW_SDR_WHITE_LEVEL_FLOAT` × 80 nits
(scRGB 1.0 = 80 nits). The scene tone map places diffuse white at the same paper-white so HUD and world match.

```cpp
// engine/ui/src/hdr_compose_reference.cpp — CPU reference for the UI composite pass (HDR10 swapchain).
#include <algorithm>
#include <cmath>

namespace engine::ui {
struct Rgb { float r, g, b; };
struct PremulRgba { float r, g, b, a; };   // linear Rec.709, premultiplied; 1.0 = paper white

// SMPTE ST 2084 inverse EOTF: absolute luminance (nits) -> PQ signal [0,1].
[[nodiscard]] inline float pq_encode(float nits) noexcept {
  constexpr float m1 = 2610.0f / 16384.0f, m2 = 2523.0f / 4096.0f * 128.0f;
  constexpr float c1 = 3424.0f / 4096.0f, c2 = 2413.0f / 4096.0f * 32.0f, c3 = 2392.0f / 4096.0f * 32.0f;
  const float y = nits > 0.0f ? std::min(nits / 10000.0f, 1.0f) : 0.0f;   // negative / NaN -> 0
  const float p = std::pow(y, m1);
  return std::pow((c1 + c2 * p) / (1.0f + c3 * p), m2);
}
[[nodiscard]] constexpr Rgb rec709_to_rec2020(Rgb c) noexcept {   // ITU-R BT.2087
  return {0.627404f * c.r + 0.329283f * c.g + 0.043313f * c.b,
          0.069097f * c.r + 0.919540f * c.g + 0.011362f * c.b,
          0.016391f * c.r + 0.088013f * c.g + 0.895595f * c.b};
}
// scene: tone-mapped, linear Rec.2020, absolute nits. Returns PQ signal per channel.
[[nodiscard]] inline Rgb compose_ui_hdr10(Rgb scene, PremulRgba ui, float paper_white_nits) noexcept {
  const Rgb u = rec709_to_rec2020({ui.r, ui.g, ui.b});
  const float a = std::clamp(ui.a, 0.0f, 1.0f);
  const auto over = [&](float s, float v) noexcept { return v * paper_white_nits + s * (1.0f - a); };
  return {pq_encode(over(scene.r, u.r)), pq_encode(over(scene.g, u.g)), pq_encode(over(scene.b, u.b))};
}
}  // namespace engine::ui
```

- scRGB (FP16, `SDL_GPU_SWAPCHAINCOMPOSITION_HDR_EXTENDED_LINEAR`): output = linear709 × paper_white / 80, no PQ.
- Slider range [80, min(500, panel peak)] nits; re-read on `SDL_EVENT_WINDOW_HDR_STATE_CHANGED`. Composite order at
  display resolution: game UI → subtitles/accessibility overlays → dev debug UI → encode → `--capture`; OS overlays come after present.
- Legibility over HDR highlights: optional scene dimming under panels (`scene ≤ k × paper_white` beneath panels with
  alpha > 0.5, `k` configurable). Never tone map the UI; never put the UI pass before the scene tone map.

## 8. Gamepad focus navigation

- Each screen builds a focus graph at layout time: per focusable node and direction, the target index. Data
  overrides win; otherwise the spatial rule below. Ties go to the lower node id — deterministic across platforms.
- Navigation actions (`ui_up/down/left/right/accept/back`) come from a `ui` `InputContext` pushed on the
  `ContextStack` while a menu is open (it consumes them, gameplay never sees them). Repeat: initial delay 0.4 s,
  then every 0.1 s (tunable), counted in sim ticks so replays match.
- Focus memory per screen (restore on return); the focus ring is visible only while the last input device is a
  gamepad or keyboard; pointer hover never steals gamepad focus.

```cpp
// engine/ui/src/focus_nav.cpp
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <span>

namespace engine::ui {
enum class NavDir : std::uint8_t { Up, Down, Left, Right };
inline constexpr std::uint32_t kNoNode = 0xFFFFFFFFu;

struct FocusNode {
  float cx, cy;                               // centre in pixels, +y down
  std::uint32_t id;                           // stable authoring id (tie-break)
  std::array<std::uint32_t, 4> override_to;   // node index per NavDir, kNoNode = spatial rule
};

// Candidates must lie strictly in the half-plane of the direction; score = along + 2 * |across|.
[[nodiscard]] inline std::uint32_t nav_target(std::span<const FocusNode> nodes, std::size_t from, NavDir d) noexcept {
  if (from >= nodes.size()) return kNoNode;
  const FocusNode& f = nodes[from];
  const auto di = static_cast<std::size_t>(d);
  if (f.override_to[di] != kNoNode) return f.override_to[di] < nodes.size() ? f.override_to[di] : kNoNode;
  const float dx = d == NavDir::Left ? -1.0f : (d == NavDir::Right ? 1.0f : 0.0f);
  const float dy = d == NavDir::Up ? -1.0f : (d == NavDir::Down ? 1.0f : 0.0f);
  std::uint32_t best = kNoNode;
  float best_score = 0.0f;
  for (std::size_t i = 0; i < nodes.size(); ++i) {
    if (i == from) continue;
    const float vx = nodes[i].cx - f.cx, vy = nodes[i].cy - f.cy;
    const float along = vx * dx + vy * dy;
    if (!(along > 0.0f)) continue;                                    // behind, beside, or NaN
    const float score = along + 2.0f * std::fabs(vx * dy - vy * dx);
    if (best == kNoNode || score < best_score || (score == best_score && nodes[i].id < nodes[best].id)) {
      best = static_cast<std::uint32_t>(i);
      best_score = score;
    }
  }
  return best;
}
}  // namespace engine::ui
```

O(n²) per screen build is fine up to ~512 focusables; above that bucket centres in a uniform grid first.

## 9. Accessibility

- Text scale 100–200 % with reflow (layout tests run at 200 %); subtitle size, background-box opacity and speaker
  names configurable. Minimum text sizes per platform accessibility guidelines: probe at build time.
- Never encode information by colour alone (add shape/icon/pattern); colour-vision-deficiency palette options;
  visual goldens include a CVD-simulated capture of the HUD.
- Contrast (WCAG 2.x): linearise sRGB `c ≤ 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055)^2.4`,
  `L = 0.2126 R + 0.7152 G + 0.0722 B`, ratio `(L_hi + 0.05) / (L_lo + 0.05)` ≥ 4.5 : 1 for text, ≥ 3 : 1 for large text
  and UI glyphs; `asset_lint` checks authored HUD colour pairs.
- Hold-to-confirm alternatives and rebinding come from the input blueprint; screen-reader/TTS hooks use platform
  APIs behind the PAL (availability: probe at build time).

## 10. Diegetic and world-space XR UI

- Kinds: diegetic (UI on in-world objects), spatial panels (world-space quads), head-locked (brief alerts only,
  lazy-follow), screen-space (flat only — invalid in XR).
- Render a panel with the same UI pipeline into an offscreen texture, then draw it as a world quad in the Forward+
  MSAA pass (depth-tested), or submit `XrCompositionLayerQuad` (compositor-sampled, crisper text, but not occluded
  by the scene unless depth layers are used). Panels are separate frame-graph passes per eye-independent texture.
- Size by angle: em height `h` at distance `d` subtends `θ = 2·atan(h / 2d)`; on-display em ≈ `θ_deg × PPD`. Require
  `θ_deg × PPD ≥ min_screen_em_px` (§5) and the flat minimum text size.
- Pointer: aim-pose ray → panel hit → UV → pointer events; poke: fingertip signed distance `s = dot(tip − c, n)`,
  hover when `s ≤ hover_m`, press when `s ≤ 0`, release when `s ≥ release_m` (> 0, hysteresis). Late-latched poses
  drive the pointer visuals only; UI intents still enter at the next tick.

```cpp
// engine/ui/src/xr_panel_hit.cpp
#include <array>
#include <cmath>
#include <optional>

namespace engine::ui {
struct V3 { float x, y, z; };
constexpr V3 sub(V3 a, V3 b) noexcept { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
constexpr float dot(V3 a, V3 b) noexcept { return a.x * b.x + a.y * b.y + a.z * b.z; }
constexpr V3 cross(V3 a, V3 b) noexcept { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }

struct Panel { V3 center, right, up; float half_w, half_h; };   // right/up unit and orthogonal, metres

// Ray (origin o, direction d) vs panel -> UV in [0,1]^2 (v down), or nullopt when parallel/behind/outside/NaN.
[[nodiscard]] inline std::optional<std::array<float, 2>> panel_hit(V3 o, V3 d, const Panel& p) noexcept {
  const V3 n = cross(p.right, p.up);
  const float denom = dot(d, n);
  if (!(std::fabs(denom) > 1e-6f) || !(p.half_w > 0.0f) || !(p.half_h > 0.0f)) return std::nullopt;
  const float t = dot(sub(p.center, o), n) / denom;
  if (!(t >= 0.0f)) return std::nullopt;
  const V3 hit{o.x + t * d.x, o.y + t * d.y, o.z + t * d.z};
  const V3 local = sub(hit, p.center);
  const float x = dot(local, p.right), y = dot(local, p.up);
  if (!(std::fabs(x) <= p.half_w && std::fabs(y) <= p.half_h)) return std::nullopt;
  return std::array<float, 2>{0.5f + x / (2.0f * p.half_w), 0.5f - y / (2.0f * p.half_h)};
}
}  // namespace engine::ui
```

## Forbidden in this domain

| pattern | why | use instead |
| --- | --- | --- |
| shipping HUD/menus in Dear ImGui | no focus graph, localisation, safe-area, paper-white contract | retained-mode UI; ImGui dev-only |
| UI drawn before tone mapping or tone-mapped | crushed/shifted UI colours, double curve | compose after tonemap in linear, encode once |
| UI writing components / calling gameplay | non-replayable, races the sim | `UiIntent` queue consumed next tick |
| keying strings by English text | breaks on every copy edit | `StrongID<TextTag>` string tables |
| byte-indexing / `char` arithmetic on text | splits code points and clusters | UTF-8 decode + shaping clusters |
| concatenating translated fragments | wrong word order in other locales | named placeholders in one string |
| BC-compressing MSDF atlases | corrupts channel distances | uncompressed RGBA8 pages |
| `screenPxRange` < 1 | anti-aliasing collapses | clamp ≥ 1; smaller-em atlas or bitmap for tiny text |
| scissor per widget | one draw split per clip | per-quad clip rect in the pixel shader |
| hard-coded pixel layout | breaks on DPI, safe area, text scale | points + anchors + relayout on change |
| screen-space HUD in XR | uncomfortable, unreadable | world-space panels / diegetic UI |
| re-shaping static text every frame | CPU per frame | shape cache keyed by bytes + font + size + locale |

## Fallback ladder

MSDF text → SDF text → bitmap atlas

| step | trigger (3 strikes) | what is lost |
| --- | --- | --- |
| MSDF → SDF | `visual` SSIM on text goldens below threshold 3× from MSDF artefacts (channel bleed, corner spikes) or the atlas cook fails 3× | sharp corners at magnification; atlas per font shrinks to one channel |
| SDF → bitmap atlas | SDF pass fails `gpu_validation`/`visual` 3×, or derivative-based range unavailable on the target | free scaling: one atlas per size bucket, rebuild on DPI change, no outline/glow from distance |

## Milestone acceptance

Unit (`ctest -L unit`): `utf8_ascii_and_4byte_emoji`, `utf8_overlong_c0_af_replaced`, `utf8_surrogate_ed_a0_replaced`,
`utf8_above_10ffff_replaced`, `utf8_truncated_tail_replaced`, `utf8_bad_trailing_byte_not_consumed`, `utf8_empty_string_no_glyphs`,
`msdf_range_example_72_over_32_times_2`, `msdf_range_zero_negative_nan_inputs_return_1`, `msdf_coverage_edge_half`,
`msdf_coverage_nan_zero`, `msdf_min_em_16_for_32_atlas_range_4`, `anchor_inverted_edges_size_zero`, `to_pixels_no_drift`,
`uiquad_layout_static_asserts`, `pq_203_nits_is_0_58`, `pq_10000_nits_is_1`, `pq_negative_nan_is_floor`,
`rec709_white_maps_to_rec2020_white`, `compose_alpha_zero_keeps_scene`, `compose_opaque_white_equals_paper_white`,
`nav_empty_and_single_node_returns_none`, `nav_override_out_of_range_rejected`, `nav_tie_break_lower_id`,
`nav_nan_centre_ignored`, `panel_hit_parallel_ray_none`, `panel_hit_behind_none`, `panel_hit_edge_inclusive`,
`panel_zero_size_rejected`, `contrast_black_white_is_21`, `shape_cache_hit_on_unchanged_text`,
`pseudo_loc_40_percent_no_clip`, `missing_glyph_counts_notdef`, `layout_text_scale_200_no_overlap`.

Gates (`python3 scripts/verify.py --milestone <ID>`):
- `visual`: HUD goldens at 1×, 1.5× and 2× scale and 200 % text scale, plus the CPU-reference composite of solid
  quads (exact vs `CpuReferenceRenderer`); SSIM ≥ `tests/golden/thresholds.json` (0.99 default).
- `replay`: the input script drives menus through the `ui` context; `UiIntent`s land at identical ticks; equal hashes.
- `perf`: UI CPU (bind + layout + emit) p99 ≤ 0.05 × `frame_budget_ms` and UI GPU pass p99 ≤ 0.05 × `frame_budget_ms`
  in steady state (0 shapes per frame); allocation counter in `HOT_PATH_SCOPE` = 0.
- `xr_stereo` (XR panels): both eyes show the panel, disparity > 0, SSIM vs goldens.
- `asset_lint`: fonts load, every locale string has glyph coverage in its fallback chain, HUD colour pairs meet contrast.

## Host cooperation

- `role_bindings["ui-text-and-hud"]` names the host role; the builder delegates implementation to it as a subagent
  with this blueprint as the brief and keeps verification; bound `qa` (accessibility, replay) and `performance` review.
- Load host path rules matching `engine/ui/**` before writing; stricter wins.
- Content: HUD icons, 9-slice frames and controller glyphs via an Asset Request Brief for `sprite_2d`
  (`scripts/builder_ctl.py` `brief`, format `png` / `atlas_json`). Fonts need no role: `.ttf/.otf` are committed under a
  licence ADR, and the procedural bitmap atlas is the `procedural_fallback`.

## Sources (verified 2026-12)

- Dear ImGui fonts / dynamic textures / `PushFont` / `FontScaleDpi`: https://github.com/ocornut/imgui/blob/master/docs/FONTS.md ,
  https://github.com/ocornut/imgui/blob/master/imgui.h (plan §1: 1.92.x, 1.92.8 2026-05-12)
- MSDF shader and `screenPxRange` rules: https://github.com/Chlumsky/msdfgen ; atlas tool: https://github.com/Chlumsky/msdf-atlas-gen
- SDL3 display scale, safe area, SDR white level, swapchain compositions: https://github.com/libsdl-org/SDL/blob/release-3.4.x/include/SDL3/SDL_video.h ,
  https://github.com/libsdl-org/SDL/blob/release-3.4.x/include/SDL3/SDL_gpu.h
- HDR Reference White 203 cd/m²: ITU-R BT.2408 https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-BT.2408-9-2026-PDF-E.pdf ;
  PQ: SMPTE ST 2084 / ITU-R BT.2100 https://www.itu.int/rec/R-REC-BT.2100 ; BT.709→BT.2020: ITU-R BT.2087
- Unicode Core Spec ch. 3 Table 3-7 https://www.unicode.org/versions/latest/core-spec/chapter-3/ ; UAX #9
  https://www.unicode.org/reports/tr9/ ; UAX #14 https://www.unicode.org/reports/tr14/ ; HarfBuzz https://harfbuzz.github.io/
- WCAG 2.2 contrast: https://www.w3.org/TR/WCAG22/#dfn-contrast-ratio ; OpenXR quad layers: https://registry.khronos.org/OpenXR/specs/1.1-khr/html/xrspec.html
- HarfBuzz/msdfgen versions, platform minimum text sizes, TTS APIs: probe at build time.
