# 3D AA & Shared Hybrid Patterns (`T2_modern_3d_aa` + `2.5d` HD-2D)

Load this file for `3d` (`T2_modern_3d_aa` and shared `T3` baselines) or `2.5d` hybrids enabling `forward_plus`/`deferred_pbr`/`custom_renderer`/`pbr_materials`/`upscaling_seam`/`streaming`/`water_terrain_seam`/`physics: "3d_rigid"`/`editor: "embedded_debug_ui"`.

## 1. Module Topology & Tooling Split (`T2` / HD-2D)

Keep Layer `0..4` clean (~6–8 modules): `core` (L0), `rhi_fg` (L1), `render_features` / `physics` / `audio` / `net` / `streaming` (L2), `world` (L3), and `runtime_app` vs `editor_app` (L4).
- **`embedded_debug_ui` / In-Engine AA Tooling (Layer 4):** Isolate scene/prefab gizmos and ImGui panels in a separate Layer-4 `editor_app` target over the shared simulation/render libraries so the shippable `runtime_app` compiles zero editor UI code; strictly ban `imgui` headers from Layers `0..3`.

## 2. Clustered Forward+ / Deferred PBR & Shadows

- **Clustered / Tiled Forward+ (`forward_plus`):** Slice perspective view depth logarithmically in Reverse-Z (use linear Z slices + axis-aligned view-space cluster tile AABBs rather than perspective rays on orthographic `2.5d` cameras so `near <= 0` never fails), cap per-cluster light indices atomically against buffer overflow, and preserve hardware MSAA + native translucency. Choose `deferred_pbr` (Adaptive GBuffer) when opaque light-heavy scenes outweigh MSAA/alpha needs, keeping a dedicated forward pass for glass/foliage/decals.
- **Cascaded Shadow Maps (CSM) & Local Shadows (`virtual_shadow_maps: false`):** Use CSM with frustum-sphere bounding radii, texel-grid ortho snapping in light space (eliminates edge shimmer), normal-offset bias, and packed local spot/point shadow atlases. Pair indirect lighting with baked/runtime irradiance probes (SH) + screen-space GTAO.
- **Frame Graph & PSO Pre-Warming:** Validate pass read/write barriers and aliasing discard transitions headlessly, and pre-compile graphics/compute PSOs via pipeline caches (`VK_EXT_graphics_pipeline_library` / DX12 PSO libraries) at load rather than hitching on first draw.

## 3. Physics (`Jolt`), Animation & Offline Asset Cooking

- **Jolt Integration (`physics: "3d_rigid"`):** Bridge Jolt's `JobSystem` interface to engine Layer-0 `worker_pool`, defer `BodyInterface` mutations out of simulation step callbacks, use `MoveKinematic` (never teleporting `SetPosition`) on kinematics, and enable triangle internal-edge filtering cleanly behind Layer 2.
- **Skeletal Animation Seam:** Evaluate bone hierarchies, blend trees, and IK in Layer-2 parallel jobs before render culling; upload skinning palettes or run GPU vertex skinning BEFORE culling with updated bounds. Dedicated servers evaluate skeletal poses for hitbox raycasts rather than leaving characters in bind pose.
- **Offline Asset Cooking & DDC:** Cook `.gltf`/`.png`/`.wav` offline into content-hashed, versioned binary blobs with persistent entity GUIDs; pack linear data textures (normals/roughness/metalness) into `BC5`/`BC7` UNORM and color textures into `_SRGB` formats so raw authoring parsers never run on frame threads.

## 4. Multiplayer (`coop_relay` / `client_server`) & Shared `T2` Seams

- **3D Netcode Seam:** Build a headless dedicated-server target (`runtime_server` linking Layers `0,2,3` with null audio and zero `rhi_fg`), enforce chunk relevancy/interest sets, ring-buffer predicted client inputs by tick sequence for client-side rewind/replay reconciliation with smooth visual error decay (paired with a separate server pose-history ring buffer for lag-compensated hitbox raycasts), and separate predicted ticks from interpolated render poses.
- **Discrete Chunk Streaming (`world_scale: "chunked"`):** Load bounded sectors asynchronously off frame threads on discrete level/door/zone transitions with residency FSM states; upgrade to `2027-aaa-patterns.md` if open-world continuous cell eviction + `large_world_coords` is required.
- **Shared Rendering Seams (`2.5d` HD-2D & `3d`):**
  - **PBR (`pbr_materials: true`):** Define bindless/table material slots, probe memory budgets, and linear-HDR -> ACES/AgX tone-map pass placement; delegate BRDF/OpenPBR/MaterialX/LUT math to `physically-based-rendering`.
  - **Terrain & Water (`water_terrain_seam != "none"`):** Own pass ordering, depth-copy barriers, and CPU/server authority split (cosmetic GPU water never drives gameplay flooding); delegate heightfield/wave/shallow-water algorithms to `gaia`.
  - **Upscaling (`taa` / `temporal_neural`):** Supply pre-tonemap linear HDR color, jittered projection (Reverse-Z perspective or `[0..1]` ortho with matching `max`/`min` closest-depth MV dilation), render-resolution closest-depth-dilated jitter-free motion vectors, reactive mask, auto-exposure (or fixed/compensated exposure for locked pixel-art palettes), and `-log2(upscale_ratio)` texture LOD mip bias (disabled on point-sampled pixel art) behind an RHI wrapper.
