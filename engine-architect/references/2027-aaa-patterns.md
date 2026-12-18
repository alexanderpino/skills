# 2027 3D AAA & Open-World Engine Patterns

Load this file **in addition** to `references/3d-aa-patterns.md` (which owns shared PBR/`gaia`/upscaling/DDC/skeletal/netcode baselines) when enabling `T3_2027_3d_aaa` pillars (`gpu_driven_visbuffer`, `meshlets`, `virtual_shadow_maps`, `rtgi`, `open_world`, `large_world_coords`, `fiber_dag`, or `c_abi_external`). Express `T3` deltas strictly as seams, ownership, invariants, and budgets.

## 1. GPU-Driven Frame Graph, Bindless & Visibility Buffer (`rendering_pipeline: "gpu_driven_visbuffer"`)

- **Async Compute & Aliasing Barriers:** On top of `references/3d-aa-patterns.md` Render Graph + PSO pre-warming, compile graphics <-> async-compute queue-family ownership transfers (QFOT) and transient VRAM aliasing discard barriers + full-resource clears (preventing DCC/HTILE metadata corruption).
- **Bindless Resource Model:** Index heap tables (`textures[]`, `samplers[]`, `buffers[]`) by integer handles inside GPU-visible draw buffers (`shader_interop`), and wrap non-uniform per-pixel/per-page bindless indices in `NonUniformResourceIndex` / `nonuniformEXT` to prevent lane-0 wave broadcast corruption.
- **Two-Phase GPU Occlusion Culling:**
  1. Filter persistent-ID `prev_visible` candidates by the current frustum (or reproject `PrevLocalToClip` against `PrevHZB`, invalidating history cleanly on camera cuts/teleports) -> draw passing geometry -> build `CurrentHZB` from Phase-1 depth.
  2. Test ALL Phase-1-rejected AND newly spawned/entering frustum-visible candidates against `CurrentHZB` (bypassing occlusion reject when AABBs straddle the near plane) -> draw disoccluded/new geometry -> rebuild `CurrentHZB` if downstream passes consume it.
  3. **Reverse-Z HZB invariant:** Mip generation MUST take `min(2x2)` in Reverse-Z `[1..0]`, preserve odd-sized NPOT border texels, and sample at `ceil(log2(max(rect_w, rect_h)))` mip level so interior gaps cannot trigger false occlusion.
- **Visibility Buffer, Work Graphs & Meshlets (`meshlets: true`):** Cull compact meshlet clusters (64 verts / 64–124 tris) along monotonic **cluster-group DAG** cuts (`parent_error > thresh && self_error <= thresh` per group so adjacent LODs never crack), using bounded SM 6.8 Work Graph `[Shader("node")]` dispatch grids (avoiding multi-pass `ExecuteIndirect` buffer bloat) or compute indirect args; route sub-pixel triangles through 64-bit `InterlockedMax` SW VisBuffer rasterization to avoid 2x2 quad-overdraw collapse while rasterizing hardware VisBuffer `(instance_id, primitive_id)` + depth elsewhere. Isolate masked-alpha (`discard`) foliage into a separate depth-writing PSO/pass from opaque no-discard VisBuffer, bin tiles/materials before shading, and compute **analytic barycentric/ray-differential partial derivatives** (never screen-space `ddx`/`ddy`).

## 2. Virtual Shadow Maps (`virtual_shadow_maps: true`) & RTGI

- **VSM Architecture:** Virtualized clipmap/spot page tables (`budgets.vram_mb` slice, typically 256–512 MB) snap clipmap world origins to **VSM page-world-size multiples** (`page_texels * texel_size` or toroidal page offsets, preventing shifting/invalidating static cached virtual pages on camera movement), run a screen-space **page-request marking pass** so only screen-requested + dirty pages render, cache static backing geometry separately from dynamic overlays, evict cold LRU pages cleanly, and fall back to coarser mip levels upon page-pool exhaustion.
- **RTGI (`rtgi: "software"` | `"hardware"`):** Compact BLAS allocations on build, gate streaming chunk/BLAS eviction behind in-flight TLAS GPU fences (preventing TDR page faults), supply camera-relative LWC TLAS instance transforms, enforce temporal/spatial **ReSTIR DI/GI** visibility re-validation + clamped spatial Jacobian/MIS weights + bounded `M`-cap (preventing light leaking and firefly blotches), use Opacity Micromaps / SER (`HitObject`) to eliminate `AnyHit` divergence on alpha-tested foliage, snap world irradiance caches to texel/toroidal grids, and cap RTGI + denoise at <= 25–30% of `budgets.frame_time_ms` with half-res/checkerboard fallback.

## 3. Open-World Streaming & Large-World Coordinates (`world_scale: "open_world"`)

Extend `references/3d-aa-patterns.md` chunk streaming + DDC baselines when `open_world` / `large_world_coords` is active:
- **Cell / HLOD Residency FSM:** Track cells and HLODs through `unloaded -> queued -> io_in_flight -> gpu_uploading -> resident -> evicting`; keep parent HLOD resident until ALL child cells + static collision commit before an atomic swap, and cap per-frame upload/BLAS/physics commit time (`streaming_io_mb_s`).
- **Mip/LOD Streaming & Async DMA:** Pin mip tails, clamp shader `minLod` until higher mips commit, evict cold tails under `vram_mb` hysteresis bands, and feed DirectStorage/`io_uring` via fence-tracked DMA rings + copy-to-graphics QFOTs (zero synchronous frame disk I/O).
- **LWC GPU Deltas (`large_world_coords: true`):** Apply Law 4 (`references/invariants.md`) before packing GPU transforms AND LWC-safe motion vectors, keeping persistent physics in `JPH_DOUBLE_PRECISION` (`RVec3`) / discrete sector shifts.

## 4. `T3` Fiber DAG, C-ABI Editor & VisBuffer/Upscaling Deltas

Apply `references/3d-aa-patterns.md` for shared `physically-based-rendering`, `gaia`, `runtime_server`, skeletal, and upscaling baselines, adding these `T3`-specific deltas:
- **Threading (`threading: "fiber_dag"`):** Express frame phases (`sim_physics`, `cull_vis`, `streaming_commit`, `cmd_record`) as counter-gated fiber graphs using **fiber-local scratch arenas** or lock-free chunked linear blocks; strictly ban C++ `thread_local` and OS-thread-affine locks across fiber yield boundaries, and forbid mutex locks in hot paths.
- **Editor Separation (`editor: "c_abi_external"`):** Expose a strict-C11 POD Layer-5 C-ABI (`zero` STL/exceptions/RTTI) over `runtime_app` (`layer 4`); distinguish an **in-process C-ABI DLL** (shared host fault domain) from **true out-of-process crash isolation** (child engine process + IPC/shared memory + cross-process `DXGI`/`VK_KHR_external_memory` viewport surface).
- **VisBuffer / LWC-MV Deltas:** Bind vendor upscalers (`DLSS`/`FSR`/`XeSS`) cleanly through RHI extensions with LWC-double-subtracted jitter-free MVs, and dispatch GPU meshlet skinning/updated bounds BEFORE two-phase HZB occlusion culling.
