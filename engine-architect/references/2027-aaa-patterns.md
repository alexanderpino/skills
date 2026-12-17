# Modern 3D AA & 2027 3D AAA Architecture Patterns

Load this file only when `capabilities.dimension` is `3d` (`T2_modern_3d_aa`, `T3_2027_3d_aaa`, or custom 3D renderers). Express every subsystem strictly as seams, ownership, invariants, and budgets.

## 1. Frame Graph, Bindless & Visibility Buffer (`rendering_pipeline: "gpu_driven_visbuffer"`)

- **Render Graph (Frame Graph):** Declare passes with explicit read/write resource usages in a single transient DAG per frame; compile barriers, layout transitions, queue syncs (graphics + async compute), and transient VRAM aliasing deterministically. Test DAG compilation and resource lifetime aliasing headlessly without a swapchain.
- **Bindless Resource Model:** Replace per-draw descriptor binding with descriptor indexing / bindless heap tables (`textures[]`, `samplers[]`, `buffers[]`) indexed by integer handles inside GPU-visible draw/instance buffers (`shader_interop` shared ABI).
- **Two-Phase GPU Occlusion Culling:**
  1. Test frustum-visible `prev_visible` candidates against the previous frame's HZB (using each instance's previous-frame transform for reprojection) -> draw passing geometry -> build current frame HZB from Phase 1 depth.
  2. Test all Phase-1-rejected AND newly spawned/entering frustum-visible candidates against current frame HZB -> draw newly disoccluded/entering geometry -> update current HZB if downstream passes consume it.
  3. **Reverse-Z HZB invariant:** Mip generation MUST take `min(2x2)` (conservative farthest depth in Reverse-Z `[1..0]`) and cover boundary odd-sized texels without dropping edges.
- **Visibility Buffer + Meshlets (`meshlets: true`):** Compact meshlet clusters (e.g., 64 verts / 64–124 tris) cull per-cluster on GPU and rasterize a packed `uint32/uint64` `(instance_or_draw_id, primitive_id)` + hardware depth; decode barycentrics, derivatives (`ddx/ddy` analytic or screen-space), and material ID in compute/fullscreen resolve passes. Choose `deferred_pbr` (Adaptive GBuffer) for `T2` where meshlet pipelines aren't warranted.

## 2. Virtual Shadow Maps (`virtual_shadow_maps: true`) & Lighting/RTGI

- **VSM Architecture:** Virtualized clipmap/spot page tables + physical page cache (`budgets.vram_mb` slice, typically 256–512 MB) -> GPU marks requested shadow pages -> allocate/evict LRU pages -> cull/rasterize only dirty pages. Enforce static vs dynamic page caching so static geometry isn't re-rendered every frame.
- **RTGI (`rtgi: "software"` | `"hardware"`):** Pair ray-traced / SDF irradiance probes + screen-space trace with temporal reservoir/denoising accumulation. Split `budgets.frame_time_ms` explicitly (e.g., on an 8.33 ms / 16.6 ms target, cap RTGI + denoise at <= 25–30% of GPU budget with half-res/checkerboard fallback).

## 3. Open-World Asset Streaming & Large-World Coordinates (`world_scale: "open_world"`)

Treat streaming as a first-class Layer-2 subsystem co-designed with `rhi_fg`, `world`, and `physics` — never bolt it on late:
- **Cell / Chunk Residency FSM:** Track every cell and HLOD tier through explicit states: `unloaded -> queued -> io_in_flight -> gpu_uploading -> resident -> evicting`. Transitions occur only at bounded commit points per frame (`streaming_io_mb_s` + upload ring cap).
- **Texture & Meshlet Mip/LOD Streaming:** Feedback pass writes requested texel/meshlet LOD IDs to a readback ring; CPU/streaming job prioritizes by screen coverage + distance and evicts cold tails under `budgets.vram_mb` high-water marks (hysteresis band prevents frame-to-frame thrashing).
- **Async I/O & Decompression:** Feed DirectStorage / `io_uring` / async file workers from priority queues; stage through pinned upload rings rather than blocking frame threads. Never permit synchronous disk reads on frame threads after boot.
- **Camera-Relative LWC (`large_world_coords: true`):** Author authoritative transforms in 64-bit double (or sector-index + local float32); rebase to camera-relative float32 before GPU constant upload and physics broadphase island checks to prevent shadow/vertex jitter past 8 km.
- **Offline Asset Cooking & DDC:** Cook authoring formats (`.gltf`, `.png`, `.wav`) offline into content-hashed, versioned binary blobs and `BC7`/`ASTC`/KTX2 GPU textures; keep raw format parsers out of runtime frame budgets.

## 4. Sibling-Skill Seams (Zero Duplication)

- **PBR Pipeline Integration (`pbr_materials: true` -> delegate theory/math to `physically-based-rendering`):**
  - `engine-architect` owns: material table layout, bindless texture/sampler routing, GBuffer/VisBuffer material slot packing, IBL/probe memory budgets, and linear-HDR -> display tone-map/ACES-AgX pass placement.
  - Delegate all BRDF/BSDF equations (GGX, Smith, F82, multi-scatter), OpenPBR/Disney parameterization, MaterialX graphs, and precomputed LUT generation to **`physically-based-rendering`**.
- **Water & Terrain Integration (`water_terrain_seam != "none"` -> delegate heightfield/wave/shallow-water to `gaia`):**
  - `engine-architect` owns: render-graph pass ordering (heightfield clipmap/CDLOD/CBT draw slot, async-compute water time slice, depth/refraction copy barriers, SSR/planar reflection buffer budget) and the fixed-step physics buoyancy / navmesh invalidation seam. Enforce the authority split: cosmetic GPU water (ripples, wakes) never feeds authoritative CPU/server gameplay flooding via GPU readback.
  - Delegate terrain generation, erosion, LOD meshing, Gerstner/FFT wave spectra, virtual-pipe shallow water, shore breakers, and water optics to **`gaia`**. *(Generic 3D particle/volume fluid solvers such as SPH/PBF fall outside `gaia` and belong in a dedicated physics/simulation ADR.)*
- **Temporal / Neural Upscaling Seam (`upscaling_seam: "temporal_neural"`):**
  - Reserve pre-tonemap linear HDR color, jittered Reverse-Z projection matrix, render-resolution (input-res) closest-depth-dilated motion vectors, reactive/alpha mask, and auto-exposure texture before post-processing; bind vendor SDKs (`DLSS`/`FSR`/`XeSS`) strictly through an RHI extension wrapper.

## 5. Fiber Job DAG & C-ABI Editor Seam

- **Threading (`threading: "fiber_dag"`):** Express frame phases (`sim_physics`, `cull_vis`, `streaming_commit`, `cmd_record`) as explicit counter-gated task graphs with thread-local frame arenas; forbid mutex locks inside hot paths.
- **Editor Separation (`editor: "c_abi_external"`):** Place a thin versioned C-ABI (`layer 5`) over `runtime_app` (`layer 4`) exposing handle-based scene queries and command queues. An out-of-process editor (`layer 6`) crashes/restarts independently and links zero runtime C++ headers or ECS internals.
- **Skeletal Animation & Skinning Seam:** Evaluate bone poses/IK in Layer-2 parallel jobs and run skinning palette uploads or GPU vertex skinning BEFORE VisBuffer/meshlet culling so bounds match deformed geometry; consume root motion strictly inside fixed `sim_hz`.
