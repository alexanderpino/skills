# Modern 2D & 2.5D Indie Engine Patterns (`T0`–`T1` + Hybrids)

Load this file only when `capabilities.dimension` is `2d` or `2.5d`. Keep the engine lean: a great 2D engine wins by iteration speed, deterministic feel, and crisp batching — never by copying 3D AAA abstractions.

## 1. Module Topology (Keep It to 4–6 Modules)

For `T0_minimal_2d` and `T1_modern_2d`, avoid premature `rhi_abstraction` layers, dynamic plugin systems, or multi-level virtual editors:
- **Layer 0 `core`:** fixed arenas, logging, RNG, deterministic fixed-step timer (`sim_hz`), file watch.
- **Layer 1 `render2d`:** batched sprite/quad/SDF draw stream, atlas manager, camera & optional 2D lighting target.
- **Layer 2 `audio` / `physics` / `netcode`:** omit modules that remain `"none"`; never build an engine wrapper over `aabb_grid` if inline spatial hashing inside `sim` suffices.
- **Layer 3 `sim`:** dense slot-map / flat entity arrays (`ecs_or_world`: `flat_arrays` or `slot_map`, rarely full archetype ECS).
- **Layer 4 `game_app`:** SDL3 window pump + hot-reload trigger + headless test entrypoint (`--headless --frames N`).

## 2. 2D / 2.5D Rendering Seams

- **Pixel-art vs subpixel smooth camera:** Decide before M1. Pixel-perfect games render to a fixed virtual low-res target or snap world-to-texel offsets at presentation; smooth HD/vector/SDF games render in native resolution with MSAA or analytical anti-aliasing. Mixing snapped sprites with un-snapped camera scrolling produces shimmer artifacts.
- **Sort key discipline:** Pack draw sorting keys into a single integer (`render_pass | layer_band | y_sort | material_or_texture_id | z_order`) so draw submission becomes one radix/comparison sort with minimal state switches.
- **2D Lighting (`rendering_pipeline: "2d_lit"`):** Store albedo, normal, and emissive channels in matched atlases; accumulate 2D directional/point lights or distance-field shadows in a half-res or full-res light buffer before tone/palette composite. Keep `meshlets: false`, `virtual_shadow_maps: false`, `rtgi: "none"`.
- **2.5D (`dimension: "2.5d"`):** Use orthographic/oblique depth sorting or a simple float depth buffer for 2D billboards in 3D space (HD-2D style). Only enable `forward_plus` / `pbr_materials` if lit 3D environment geometry actually exists.

## 3. Physics & Game-Feel Seams

- **Platformers / top-down action (`physics: "aabb_grid"`):** Tilemap swept-AABB + spatial hash grid outperforms rigid-body engines for crisp celeste/zelda-style movement, deterministic slopes, and zero tunneling.
- **Destructibles / chains / vehicles (`physics: "2d_rigid"`):** Use Box2D behind a layer-2 boundary with fixed `sim_hz` (60 or 120 Hz) and interpolated render transforms. *(If combined with `bit_exact_rollback`, replace or constrain stock Box2D float paths—banning `libm` trig drift and `-ffp-contract` FMA across peers—or restrict rollback gameplay authority to deterministic fixed-point state.)*

## 4. Hybrid Case: 2D + Deterministic Rollback (`networking: "deterministic_rollback"`)

Rollback netcode requires AAA simulation rigor inside a 2D footprint:
- **Contiguous snapshot arena:** Allocate all authoritative gameplay state inside a single relocatable/memcpy-able POD region (separate from audio voices, particle cosmetic state, and render interpolation caches).
- **Determinism invariants (`determinism: "bit_exact_rollback"`):** Zero dynamic heap pointers inside sim structs (indices/handles only), explicit frame RNG seed per tick, fixed-point math or strict IEEE-754 single-precision discipline banning platform-divergent `sin`/`cos`/`pow` (`libm`).
- **Roll-forward budget:** Budget worst-case simulation tick cost at `<= frame_time_ms / (max_rollback_frames + 2)` (e.g., 7-frame rollback on 60 Hz leaves ~1.5 ms per simulated tick). Verify via automated N-frame save/load/checksum equivalence tests in `headless_gates`.

## 5. Data Hot-Reload (`editor: "hot_reload_data"`)

Replace heavyweight external editors with fast asset/table reload loops: watch JSON/CSV/atlas/shader timestamps outside the simulation tick, validate before swap, and reload atomically between frames.
