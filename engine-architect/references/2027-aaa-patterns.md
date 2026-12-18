# Modern 3D AA & 2027 3D AAA Architecture Patterns

Load this file for `T3_2027_3d_aaa` engines or `3d`/`2.5d` pipelines enabling GPU-driven VisBuffer, meshlets, Virtual Shadow Maps, RTGI, open-world streaming + LWC, fiber DAGs, or C-ABI external editors (load `references/3d-aa-patterns.md` for `T2` AA Clustered/CSM baselines). Express every subsystem strictly as seams, ownership, invariants, and budgets.

## 1. Frame Graph, Bindless & Visibility Buffer (`rendering_pipeline: "gpu_driven_visbuffer"`)

- **Render Graph & PSO Pre-Warming:** Declare passes with explicit read/write usages in a transient DAG; compile graphics + async-compute queue-family ownership transfers (QFOT), transient VRAM aliasing discard barriers + full-resource clears (preventing DCC/HTILE metadata corruption), and pre-warm PSOs (`VK_EXT_graphics_pipeline_library` / DX12 PSO pre-collection) deterministically without runtime first-draw hitches.
- **Bindless Resource Model:** Index heap tables (`textures[]`, `samplers[]`, `buffers[]`) by integer handles inside GPU-visible draw buffers (`shader_interop`), and wrap non-uniform per-pixel/per-page bindless indices in `NonUniformResourceIndex` / `nonuniformEXT` to prevent lane-0 wave broadcast corruption.
- **Two-Phase GPU Occlusion Culling:**
  1. Filter persistent-ID `prev_visible` candidates by the current frustum (or reproject `PrevLocalToClip` against `PrevHZB`, invalidating history cleanly on camera cuts/teleports) -> draw passing geometry -> build `CurrentHZB` from Phase-1 depth.
  2. Test ALL Phase-1-rejected AND newly spawned/entering frustum-visible candidates against `CurrentHZB` (bypassing occlusion reject when AABBs straddle the near plane) -> draw disoccluded/new geometry -> rebuild `CurrentHZB` if downstream passes consume it.
  3. **Reverse-Z HZB invariant:** Mip generation MUST take `min(2x2)` in Reverse-Z `[1..0]`, preserve odd-sized NPOT border texels, and sample at `ceil(log2(max(rect_w, rect_h)))` mip level so interior gaps cannot trigger false occlusion.
- **Visibility Buffer + Meshlets (`meshlets: true`):** Cull compact meshlet clusters (64 verts / 64–124 tris) on GPU and rasterize packed `(instance_id, primitive_id)` + hardware depth; isolate masked alpha (`discard`) foliage from opaque depth writes, use compute tile material binning / indirect resolve, and compute **analytic barycentric/ray-differential partial derivatives** (never screen-space `ddx`/`ddy`, which blow up mips along triangle silhouettes). Choose `deferred_pbr` (Adaptive GBuffer) per `references/3d-aa-patterns.md` for `T2` where meshlet pipelines aren't warranted.

## 2. Virtual Shadow Maps (`virtual_shadow_maps: true`) & Lighting/RTGI

- **VSM Architecture:** Virtualized clipmap/spot page tables (`budgets.vram_mb` slice, typically 256–512 MB) snap clipmap origins to shadow-texel grids (preventing 100% camera-motion page invalidation), cache static backing geometry separately from dynamic overlays, evict cold LRU pages cleanly, and fall back to coarser mip levels upon page-pool exhaustion.
- **RTGI (`rtgi: "software"` | `"hardware"`):** Compact BLAS allocations on build, gate streaming chunk/BLAS eviction behind in-flight TLAS GPU fences (preventing TDR page faults), snap world irradiance caches to texel/toroidal grids, apply disocclusion + firefly clamping in temporal denoisers, and cap RTGI + denoise at <= 25–30% of `budgets.frame_time_ms` with half-res/checkerboard fallback.

## 3. Open-World Asset Streaming & Large-World Coordinates (`world_scale: "open_world"`)

Treat streaming as a first-class Layer-2 subsystem co-designed with `rhi_fg`, `world`, and `physics` — never bolt it on late:
- **Cell / Chunk Residency FSM:** Track every cell and HLOD tier through `unloaded -> queued -> io_in_flight -> gpu_uploading -> resident -> evicting`. Keep parent HLOD resident until ALL child cells + static collision commit before an atomic swap; cap per-frame upload/BLAS/physics commit time (`streaming_io_mb_s`) cleanly.
- **Texture & Meshlet Mip/LOD Streaming:** Pin mip tails permanently, clamp shader `minLod` until higher mips commit, and evict cold LRU tails under `budgets.vram_mb` hysteresis bands.
- **Async I/O & Decompression:** Feed DirectStorage / `io_uring` priority workers through fence-tracked pinned DMA upload rings (never overwrite un-fenced ring regions; insert copy-to-graphics QFOTs), and ban synchronous disk reads on frame threads.
- **Camera-Relative LWC (`large_world_coords: true`):** Author world coordinates in 64-bit double (or `sector_i64 + local_f32`); compute camera-relative transforms and velocity deltas in `double` BEFORE narrowing to `float32` for GPU constants/motion vectors, while keeping persistent physics in `JPH_DOUBLE_PRECISION` (`RVec3`) or discrete sector shifts.
- **Offline Asset Cooking & DDC:** Cook authoring formats (`.gltf`, `.png`, `.wav`) offline into content-hashed, versioned binary blobs with persistent entity GUIDs and `BC5`/`BC7`/`ASTC`/KTX2 linear vs `_SRGB` GPU textures; keep raw format parsers out of runtime frame budgets.

## 4. Sibling-Skill Seams (Zero Duplication)

- **PBR Pipeline Integration (`pbr_materials: true` -> delegate theory/math to `physically-based-rendering`):**
  - `engine-architect` owns: material table layout, bindless texture/sampler routing, GBuffer/VisBuffer material slot packing, IBL/probe memory budgets, and linear-HDR -> display tone-map/ACES-AgX pass placement.
  - Delegate all BRDF/BSDF equations (GGX, Smith, F82, multi-scatter), OpenPBR/Disney parameterization, MaterialX graphs, and precomputed LUT generation to **`physically-based-rendering`**.
- **Water & Terrain Integration (`water_terrain_seam != "none"` -> delegate heightfield/wave/shallow-water to `gaia`):**
  - `engine-architect` owns: render-graph pass ordering (heightfield clipmap/CDLOD/CBT draw slot, async-compute water time slice, depth/refraction copy barriers, SSR/planar reflection buffer budget) and the fixed-step physics buoyancy / navmesh invalidation seam. Enforce the authority split: cosmetic GPU water (ripples, wakes) never feeds authoritative CPU/server gameplay flooding via GPU readback.
  - Delegate terrain generation, erosion, LOD meshing, Gerstner/FFT wave spectra, virtual-pipe shallow water, shore breakers, and water optics to **`gaia`**. *(Generic 3D particle/volume fluid solvers such as SPH/PBF fall outside `gaia` and belong in a dedicated physics/simulation ADR.)*
- **Temporal / Neural Upscaling Seam (`upscaling_seam: "temporal_neural"`):**
  - Reserve pre-tonemap linear HDR color, jittered Reverse-Z projection, render-resolution closest-depth-dilated jitter-free LWC-safe motion vectors, reactive/alpha mask, auto-exposure, and `-log2(upscale_ratio)` mip bias; wrap vendor SDKs (`DLSS`/`FSR`/`XeSS`) strictly through RHI extensions.

## 5. Fiber Job DAG & C-ABI Editor Seam

- **Threading (`threading: "fiber_dag"`):** Express frame phases (`sim_physics`, `cull_vis`, `streaming_commit`, `cmd_record`) as counter-gated fiber graphs using **fiber-local scratch arenas** or lock-free chunked linear blocks; strictly ban C++ `thread_local` and OS-thread-affine locks across fiber yield boundaries, and forbid mutex locks in hot paths.
- **Editor Separation (`editor: "c_abi_external"`):** Place a thin strict-C11 POD C-ABI (`layer 5`) over `runtime_app` (`layer 4`) exposing opaque handles and command queues (zero STL/exceptions/RTTI across ABI). Separate **in-process C-ABI DLL** (shared library loaded by Layer 6, sharing process fault domain) from **true out-of-process crash isolation** (child engine process communicating over IPC/shared memory + cross-process `DXGI`/`VK_KHR_external_memory` viewport surface).
- **Skeletal Animation & Skinning Seam:** Evaluate bone poses/IK in Layer-2 parallel jobs and run skinning palette uploads or GPU vertex skinning BEFORE VisBuffer/meshlet culling so bounds match deformed geometry; consume root motion strictly inside fixed `sim_hz`.
