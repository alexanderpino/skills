# Modern 2D & 2.5D Indie Engine Patterns (`T0`–`T1` + Hybrids)

Load this file only when `capabilities.dimension` is `2d` or `2.5d`. Keep the engine lean: a great 2D engine wins by iteration speed, deterministic feel, and crisp batching — never by copying 3D AAA abstractions.

## 1. Module Topology (Keep It to 4–6 Modules)

For `T0_minimal_2d` and `T1_modern_2d`, avoid premature `rhi_abstraction` layers, dynamic plugin systems, or multi-level virtual editors:
- **Layer 0 `core`:** fixed arenas, logging, RNG, deterministic fixed-step timer (`sim_hz`), file watch.
- **Layer 1 `render2d`:** batched sprite/quad/SDF draw stream, atlas manager, HiDPI pixel scaling (`SDL_GetWindowSizeInPixels`), camera & optional 2D lighting target. Choose `sdl_renderer` (`shader_language: "none"`) when fixed sprite batching suffices, or `sdl_gpu` with compiled shaders via `SDL_shadercross` / `dxc` / `slangc` (`capability-matrix.md` and `engine-builder` `rendering-2d-3d-traps.md` own exact stage bindings) for custom passes/`2d_lit`.
- **Layer 2 `audio` / `physics` / `netcode`:** omit modules that remain `"none"`; never build an engine wrapper over `aabb_grid` if inline spatial hashing inside `sim` suffices.
- **Layer 3 `sim`:** dense slot-map / flat entity arrays (`ecs_or_world`: `flat_arrays` or `slot_map`, rarely full archetype ECS).
- **Layer 4 `game_app`:** SDL3 window pump + hot-reload trigger + headless test entrypoint (`--headless --frames N`).

## 2. 2D / 2.5D Rendering Seams

- **Pixel-art vs subpixel smooth camera:** Decide before M1. Pixel-perfect games render to a fixed virtual low-res target or snap world-to-texel offsets at presentation (in SDL3, call `SDL_SetTextureScaleMode(..., SDL_SCALEMODE_NEAREST)` because `SDL_CreateTexture` defaults to linear filtering, and use `SDL_LOGICAL_PRESENTATION_INTEGER_SCALE` with `SDL_SetRenderLogicalPresentation`); smooth HD/vector/SDF games render in native resolution with MSAA or analytical anti-aliasing. Mixing snapped sprites with un-snapped camera scrolling produces shimmer artifacts.
- **Sort key discipline:** Pack draw sorting keys into a single unsigned `uint64` (`render_pass | layer_band | biased_y_or_material | z_order`); sort opaque sprites by material/atlas to minimize binds, and alpha-blended/AA sprites strictly back-to-front (`bias` signed coordinates before packing so negative `y` never wraps).
- **2D Lighting (`rendering_pipeline: "2d_lit"`):** Store albedo, normal, and emissive channels in matched atlases; rotate and/or flip normal-map tangents cleanly (matching OpenGL `+Y` vs DX `-Y` green-channel polarity) before accumulating lights at matched resolution or clean upsample to avoid blurry pixel-art halos. Keep `meshlets: false`, `virtual_shadow_maps: false`, `rtgi: "none"`.
- **2D Chunk Streaming (`world_scale: "chunked"` + `streaming: true`):** Drive continuous scrolling tile/atlas chunks through `unloaded -> queued -> io_in_flight -> resident -> evicting` on a Layer-2 worker pool with mid-load cancellation, `>= 15%` load/evict distance hysteresis, and atomic between-frame grid swaps (no 3D HLODs or async-compute QFOTs needed).
- **Web / Emscripten Exports (`"web"` in `target_platforms`):** Drive frames via `emscripten_set_main_loop`/RAF callback (never a blocking `while (!quit)` loop), configure `SDL_SetRenderLogicalPresentation` cleanly on canvas resizes, and require COOP/COEP `SharedArrayBuffer` headers when enabling `worker_pool` pthreads.

## 2b. 2.5D & HD-2D Hybrid Seams (`dimension: "2.5d"`)

Also load `references/3d-aa-patterns.md` whenever a `2.5d` engine enables `forward_plus`, `deferred_pbr`, `custom_renderer`, `pbr_materials`, `upscaling_seam != "none"`, `water_terrain_seam != "none"`, `streaming`, `physics: "3d_rigid"`, or `editor: "embedded_debug_ui"`.
- **Render graph & depth passes:** Keep `4–6` lean modules for simple oblique/parallax `sprite_batch` (using 3D iso-box topological painter sort with multi-tile wall splitting, deterministic cycle-breaking, and stable tie-breaking when shaderless/no Z-buffer), but introduce `rhi_fg` + `render_features` when lit 3D geometry is enabled. Split billboard passes into opaque/alpha-cutout prepass (`clip/discard` writing Z) + camera-space view-depth-sorted translucent edges (at bottom-center ground anchor, never 1D `y_sort`; avoid `deferred_pbr` unless GBuffer/MS-alpha tradeoffs are solved explicitly).
- **Billboards, shadows & pixel-art post:** Anchor billboards at local quad pivot `(0.5, 1.0)` with slope depth-offset and upright cylindrical billboard `1 / cos(pitch)` compensation (clamped near zenith; for oblique shear `y' = y + k * z`, scale height by `1 / k` to preserve 1:1 sprite aspect); build orthonormal TBN (`T = billboard_right * flip_x`, `B = billboard_up` matched to normal-map `Y` polarity without double-flipping `X`, camera-facing `N = normalize(cross(billboard_right, billboard_up))` in RH or `cross(billboard_up, billboard_right)` in LH); use shadow-pass-only light-oriented/tilted caster planes (with high-elevation pitch-tilt or capsule fallback) and card self-shadow bias exclusion; keep reactive pixel art un-jittered (or composited post-upscale) with zero `-log2(ratio)` mip-bias and fixed/compensated exposure under HDR `AgX`/LUT + `taa`/`temporal_neural`.
- **2.5D Elevation Physics:** Separate visual oblique foreshortening from gameplay physics—either 2D AABB + vertical `z` height interval (`aabb_grid`) or locked-rotation 3D capsules on sloped 3D terrain (`3d_rigid`).

## 3. Physics & Game-Feel Seams

- **Platformers / top-down action (`physics: "aabb_grid"`):** Tilemap swept-AABB + spatial hash grid outperforms rigid-body engines for crisp celeste/zelda-style movement, deterministic slopes, and zero tunneling.
- **Destructibles / chains / vehicles (`physics: "2d_rigid"`):** Use Box2D v3 behind a layer-2 boundary with fixed `sim_hz` (60 or 120 Hz) and interpolated render transforms. *(Box2D v3 uses opaque `b2WorldId` internal pools and SIMD paths that cannot be snapshotted via a relocatable `memcpy` POD region; rollback fighting games MUST default to deterministic integer/fixed-point `aabb_grid`, requiring an explicit determinism ADR before combining `2d_rigid` + `bit_exact_rollback`.)*

## 4. Hybrid Case: 2D + Deterministic Rollback (`networking: "deterministic_rollback"`)

Rollback netcode requires AAA simulation rigor inside a 2D footprint:
- **Contiguous snapshot arena:** Allocate all authoritative gameplay state inside a single relocatable/memcpy-able POD region (separate from audio voices, particle cosmetic state, and render interpolation caches).
- **Determinism invariants (`determinism: "bit_exact_rollback"`):** Zero dynamic heap pointers inside sim structs (indices/handles only), explicit frame RNG seed per tick, fixed-point math or strict IEEE-754 discipline banning platform-divergent `libm`/`FMA`, and **tick-indexed cosmetic SFX/VFX deduplication** so multi-frame re-simulation never retriggers hitsparks or sounds N times.
- **Roll-forward budget:** Budget worst-case simulation tick cost at `<= frame_time_ms / (max_rollback_frames + 2)` (e.g., 7-frame rollback on 60 Hz leaves ~1.5 ms per simulated tick). Verify via automated N-frame save/load/checksum equivalence tests in `headless_gates`.

## 5. Data Hot-Reload (`editor: "hot_reload_data"`)

Replace heavyweight external editors with fast asset/table reload loops: watch JSON/CSV/atlas/shader timestamps outside the simulation tick, validate before swap, and reload atomically between frames.
