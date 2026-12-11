# HAL, RHI and Shaders — Blueprint

> **Load when:** the first milestone that replaces `CpuReferenceRenderer` with a GPU backend (gates `gpu_validation`,
> `visual`), any milestone adding a backend, bindless, a shader permutation dimension or shader hot-reload, and any
> milestone whose `gpu_validation` gate fails 3× · **Module paths:** `engine/platform/`, `engine/rhi/`, `engine/shaders/` ·
> **Tiers:** `tier1_indie` (SDL_GPU), `tier2_aa` (SDL_GPU or own HAL), `tier3_aaa` (own HAL; mesh/RT/Work Graphs
> capability-gated) · **Prerequisite blueprints:** `core-memory-and-cpp23` (`Handle<`, `Result<T>`, Frame arena).

`engine/rhi/` and `engine/shaders/` compile into `engine_systems` (rank 2). Window/surface handles and the only OS
`#if` stay in `engine/platform/` (`pal::native_window_handles()`). Backends are selected by CMake, never by `#if`:
`ENGINE_RHI_VULKAN|D3D12|METAL|SDLGPU=ON` adds `engine/rhi/src/<backend>/*.cpp` (`*.mm` for Metal); `OFF` adds
`engine/rhi/src/<backend>/absent.cpp` whose factory returns `Unsupported`. `engine_app --backend vulkan|d3d12|metal|sdl_gpu|cpu|null`.

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| GPU API layer | SDL_GPU (SDL3 3.4.x) | SDL_GPU | own capability-queried HAL: D3D12 (Agility SDK) + Vulkan 1.3/1.4 + Metal 3 | own HAL when the slice needs ≥ 1 of: GPU-written draw count, bindless materials, mesh shaders, RT, async-compute overlap; or CPU cull+submit p99 > `0.25 × frame_budget_ms` in `perf` | SDL_GPU |
| Shader source | Slang | Slang | HLSL 2021 + DXC (Slang per ADR) | HLSL+DXC whenever Metal ships at tier3 (Slang's Metal target is labelled experimental) or SM 6.8+ features are used | Slang → SPIR-V/DXIL only |
| Bindless | none (SDL_GPU slots) | SM 6.6 heap when own HAL | SM 6.6 `ResourceDescriptorHeap` / descriptor indexing / argument buffers tier 2 | slot binding when distinct textures per pass ≤ SDL_GPU per-stage slot limit (probe at build time) | slot binding |
| Metal shaders | Slang `-target metal` | Slang | DXIL → Metal Shader Converter, or SPIR-V → SPIRV-Cross | SPIRV-Cross when the converter is unavailable on the CI host | SPIRV-Cross MSL |

The fallback ladder's rung 0 (own HAL) is where tier3 starts; tier1 and tier2 milestones start at rung 1 (SDL_GPU), and
that starting rung is recorded in the gpu_api ADR. Escalation only ever moves down from the starting rung.

## 1. The device interface (capability-queried, one shape for every backend)

Expose the most restrictive modern shape (explicit sync, bindless, explicit resource state, timeline fences) and
emulate it on weaker backends; never abstract down to a DX11/GL shape. Capabilities are queried once at device
creation into `GpuCaps`; the renderer holds 2–3 implementations per key feature and picks one at PSO creation.

```cpp
// engine/rhi/include/engine/rhi/rhi.h
#pragma once
#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>
#include <engine/core/handle.h>
#include <engine/core/result.h>
namespace engine::rhi {
using core::Result;
struct BufferTag; struct TextureTag; struct PipelineTag;
using BufferHandle = core::Handle<BufferTag>; using TextureHandle = core::Handle<TextureTag>; using PipelineHandle = core::Handle<PipelineTag>;
enum class Backend : std::uint8_t { Null, SdlGpu, Vulkan, D3D12, Metal };
enum class QueueKind : std::uint8_t { Graphics, AsyncCompute, Copy, Count };
enum class Format : std::uint16_t { Unknown, RGBA8_UNORM, RGBA8_SRGB, RGBA16_FLOAT, R32_FLOAT, D32_FLOAT, BC5_UNORM, BC7_SRGB, ASTC_4x4_SRGB };
enum class MemoryKind : std::uint8_t { GpuOnly, Upload, Readback };
enum class CompareOp : std::uint8_t { Never, Less, LessEqual, Greater, GreaterEqual, Always };
enum class ShaderStage : std::uint8_t { Vertex, Pixel, Compute, Amplification, Mesh };
enum class BarrierKind : std::uint8_t { Transition, Uav, Aliasing };
enum class Layout : std::uint8_t { Undefined, General, ShaderRead, ColorTarget, DepthWrite, DepthRead, CopySrc, CopyDst, Present };
inline constexpr std::uint32_t kUsageVertex = 1u << 0, kUsageIndex = 1u << 1, kUsageConstant = 1u << 2,
    kUsageShaderRead = 1u << 3, kUsageShaderWrite = 1u << 4, kUsageIndirect = 1u << 5, kUsageColorTarget = 1u << 6,
    kUsageDepthTarget = 1u << 7, kUsageCopySrc = 1u << 8, kUsageCopyDst = 1u << 9;
inline constexpr std::uint32_t kSyncNone = 0, kSyncIndexInput = 1u << 0, kSyncVertexShading = 1u << 1,
    kSyncPixelShading = 1u << 2, kSyncDepth = 1u << 3, kSyncColorTarget = 1u << 4, kSyncCompute = 1u << 5,
    kSyncCopy = 1u << 6, kSyncIndirect = 1u << 7;
inline constexpr std::uint32_t kAccessNone = 0, kAccessVertexIndex = 1u << 0, kAccessConstant = 1u << 1,
    kAccessShaderRead = 1u << 2, kAccessShaderWrite = 1u << 3, kAccessColorWrite = 1u << 4, kAccessDepthRead = 1u << 5,
    kAccessDepthWrite = 1u << 6, kAccessCopySrc = 1u << 7, kAccessCopyDst = 1u << 8, kAccessIndirect = 1u << 9,
    kAccessPresent = 1u << 10;
inline constexpr std::uint32_t kInvalidBindless = 0xFFFF'FFFFu;

struct GpuCaps {                          // filled once by the backend probe (§2); immutable afterwards
  Backend backend = Backend::Null; std::uint16_t shader_model = 0;   // D3D12 encoding (0x66 == SM 6.6); 0 elsewhere
  bool bindless = false, explicit_barriers = false, async_compute_queue = false, timeline_fences = false;
  bool indirect_count = false, mesh_shaders = false, ray_tracing = false, work_graphs = false;
  bool wave_ops = false, atomic64 = false, vrs_image = false, multiview = false;
  std::uint32_t wave_lane_min = 0, wave_lane_max = 0, max_bindless_resources = 0, max_bindless_samplers = 0;
  std::uint32_t max_push_constant_bytes = 0;   // engine budget 32 on every backend (D3D12 b0 = 8 root constants)
  std::uint64_t vram_budget_bytes = 0;
};
struct SubresourceRange { std::uint16_t first_mip = 0, mip_count = 1, first_layer = 0, layer_count = 1; };
struct Barrier {                          // produced by the frame graph, lowered per backend (§4 table)
  BarrierKind kind = BarrierKind::Transition; SubresourceRange range{};
  BufferHandle buffer{}; TextureHandle texture{};   // exactly one of buffer / texture is non-null
  std::uint32_t sync_before = kSyncNone, sync_after = kSyncNone, access_before = kAccessNone, access_after = kAccessNone;
  Layout layout_before = Layout::Undefined, layout_after = Layout::Undefined;
};
struct BufferDesc { std::uint64_t size_bytes = 0; std::uint32_t usage = 0, stride = 0; MemoryKind memory = MemoryKind::GpuOnly; const char* debug_name = ""; };
struct TextureDesc { std::uint32_t width = 0, height = 0; std::uint16_t layers = 1, mips = 1; Format format = Format::Unknown; std::uint32_t usage = 0; const char* debug_name = ""; };
struct ShaderBlob { ShaderStage stage = ShaderStage::Vertex; std::span<const std::byte> bytes; const char* entry = "main"; };
struct GraphicsPipelineDesc {   // host-only struct: the shared-struct bool ban (§8) does not apply
  ShaderBlob vs{}, ps{}; std::span<const Format> color_formats{}; Format depth_format = Format::Unknown;
  CompareOp depth_compare = CompareOp::GreaterEqual; bool depth_write = true; };   // GREATER_EQUAL: Reverse-Z default
struct TimelinePoint { QueueKind queue = QueueKind::Graphics; std::uint64_t value = 0; };

class ICommandList {
 public:
  virtual ~ICommandList() = default;
  virtual void barriers(std::span<const Barrier> b) noexcept = 0;   // SDL_GPU backend: no-op, driver-tracked
  virtual void begin_render(std::span<const TextureHandle> color, TextureHandle depth, float depth_clear) noexcept = 0;
  virtual void end_render() noexcept = 0; virtual void set_pipeline(PipelineHandle p) noexcept = 0;
  [[nodiscard]] virtual Result<void> push_constants(std::span<const std::byte> bytes) noexcept = 0;   // > max ⇒ InvalidArgument
  virtual void draw_indexed(std::uint32_t index_count, std::uint32_t instance_count, std::uint32_t first_index,
                            std::int32_t vertex_offset, std::uint32_t first_instance) noexcept = 0;
  // count null => max_draws draws; non-null count without caps().indirect_count => Unsupported
  [[nodiscard]] virtual Result<void> draw_indexed_indirect(BufferHandle args, std::uint64_t args_offset,
      std::uint32_t max_draws, std::uint32_t stride, BufferHandle count, std::uint64_t count_offset) noexcept = 0;
  virtual void dispatch(std::uint32_t x, std::uint32_t y, std::uint32_t z) noexcept = 0;
  virtual void copy_buffer(BufferHandle dst, std::uint64_t dst_off, BufferHandle src, std::uint64_t src_off, std::uint64_t bytes) noexcept = 0;
  virtual void begin_marker(const char* name) noexcept = 0; virtual void end_marker() noexcept = 0;   // stripped in ship
};
class IDevice {
 public:
  virtual ~IDevice() = default;
  [[nodiscard]] virtual const GpuCaps& caps() const noexcept = 0;
  [[nodiscard]] virtual Result<BufferHandle> create_buffer(const BufferDesc& d) noexcept = 0;
  [[nodiscard]] virtual Result<TextureHandle> create_texture(const TextureDesc& d) noexcept = 0;
  [[nodiscard]] virtual Result<PipelineHandle> create_graphics_pipeline(const GraphicsPipelineDesc& d) noexcept = 0;
  [[nodiscard]] virtual Result<PipelineHandle> create_compute_pipeline(const ShaderBlob& cs) noexcept = 0;
  // Hot reload (dev): new PSO takes effect at the next frame boundary; the old one retires after its fence.
  [[nodiscard]] virtual Result<void> replace_pipeline(PipelineHandle p, const GraphicsPipelineDesc& d) noexcept = 0;
  // destroy is deferred until every queue passed the current frame's value (stale ⇒ StaleHandle, twice ⇒ DoubleRelease);
  [[nodiscard]] virtual Result<void> destroy(BufferHandle h) noexcept = 0;   // bindless_index: kInvalidBindless if !bindless
  [[nodiscard]] virtual Result<void> destroy(TextureHandle h) noexcept = 0;
  [[nodiscard]] virtual std::uint32_t bindless_index(TextureHandle h) const noexcept = 0;
  [[nodiscard]] virtual std::uint32_t bindless_index(BufferHandle h) const noexcept = 0;
  [[nodiscard]] virtual Result<ICommandList*> begin_commands(QueueKind q) noexcept = 0;   // per-frame pool, no heap
  [[nodiscard]] virtual Result<TimelinePoint> submit(ICommandList* cmd, std::span<const TimelinePoint> waits) noexcept = 0;
  [[nodiscard]] virtual std::uint64_t completed_value(QueueKind q) const noexcept = 0;
  [[nodiscard]] virtual Result<void> wait_cpu(TimelinePoint p) noexcept = 0;   // frame pacing only, never inside a pass
  [[nodiscard]] virtual Result<void> present(TextureHandle backbuffer) noexcept = 0;
  [[nodiscard]] virtual Result<void> read_back_rgba8(TextureHandle t, std::span<std::byte> out) noexcept = 0;
};
struct DeviceConfig { Backend backend = Backend::Null; bool validation = false, software_adapter = false;
                      void* native_window = nullptr; std::uint32_t frames_in_flight = 2; };
[[nodiscard]] Result<std::unique_ptr<IDevice>> create_device(const DeviceConfig& cfg);
}  // namespace engine::rhi
```

Invariants: no exception crosses `rhi`; every fallible call returns `Result<T>`; handles are `Handle<Tag>` (generation +
index), never API pointers; `destroy` never frees memory a queue may still read; only `create_device` may heap-allocate
outside `Persistent` tagged memory (`AllocTag::Render`).

## 2. Capability probe per backend

| `GpuCaps` field | D3D12 (`CheckFeatureSupport`) | Vulkan | Metal | SDL_GPU |
| --- | --- | --- | --- | --- |
| `shader_model` / `bindless` | `D3D12_FEATURE_SHADER_MODEL` ≥ 6_6 **and** `OPTIONS.ResourceBindingTier == TIER_3` (both required for heap indexing) | descriptor indexing features + `VK_EXT_mutable_descriptor_type` | `argumentBuffersSupport == MTLArgumentBuffersTier2` | false |
| `explicit_barriers` | `OPTIONS12.EnhancedBarriersSupported` | `synchronization2` (1.3 core) | Metal 4 barriers: probe at build time | false |
| `timeline_fences` | `ID3D12Fence` (always) | `timelineSemaphore` (1.2 core) | `MTLSharedEvent` | false |
| `async_compute_queue` | `D3D12_COMMAND_LIST_TYPE_COMPUTE` | a family with COMPUTE and without GRAPHICS | second `MTLCommandQueue` (no overlap guarantee) | false |
| `indirect_count` | `ExecuteIndirect` count buffer (always) | `drawIndirectCount` (1.2 core) | ICB `executeCommandsInBuffer:indirectBuffer:` | false (`draw_count` is CPU-side) |
| `mesh_shaders` | `OPTIONS7.MeshShaderTier` | `VK_EXT_mesh_shader` | `supportsFamily` per Metal feature-set tables (probe) | false |
| `ray_tracing` | `OPTIONS5.RaytracingTier ≥ 1_1` | `VK_KHR_ray_query` / `_ray_tracing_pipeline` | `supportsRaytracing` | false |
| `work_graphs` | `OPTIONS21.WorkGraphsTier` (SM 6.8) | probe (`VK_AMDX_shader_enqueue` is provisional) | false | false |
| `wave_lane_*` | `OPTIONS1.WaveLaneCountMin/Max` | `minSubgroupSize/maxSubgroupSize` | `threadExecutionWidth` per pipeline | 0 |
| `vrs_image` | `OPTIONS6.VariableShadingRateTier == TIER_2` | `VK_KHR_fragment_shading_rate` attachment | rasterization rate maps | false |

Wave width differs per vendor (fixed 32; 32 or 64; 8/16/32): never hardcode it. Never branch on a capability in a hot
shader: pick the permutation at PSO creation. No compute or indirect draw ⇒ `Unsupported`; `create_device` tries the next backend.

## 3. SDL_GPU path (tier1/tier2) and its limits

SDL_GPU (SDL3) drives Vulkan, D3D12, Metal; `SDL_GetGPUDeviceProperties` reports the device. Shader formats
`SDL_GPU_SHADERFORMAT_SPIRV`, `_DXIL` (SM 6.0), `_MSL`, `_METALLIB` (`SDL_GPUSupportsShaderFormats`). Barriers are tracked
internally; resources "cycle" to avoid CPU/GPU hazards. It has **no** bindless heap, mesh shaders, ray tracing, explicit
barriers, visible timeline values, async queue choice or GPU-written draw count (`SDL_DrawGPUIndexedPrimitivesIndirect(pass,
buffer, offset, draw_count)` takes a CPU count: GPU culling writes `num_instances = 0` for culled slots); `first_instance`/
`first_index` must be 0 if the shader reads built-in IDs. Bindings start at 0, no gaps, in SDL bind-slot order:

| Stage | SPIR-V resources / uniforms | HLSL (DXIL) resources / uniforms | MSL |
| --- | --- | --- | --- |
| vertex | `set 0` / `set 1` | `t,s space0` / `b space1` | uniform buffers first in `[[buffer]]`, then storage |
| fragment | `set 2` / `set 3` | `t,s space2` / `b space3` | same |
| compute | read-only `set 0`, read-write `set 1`, uniforms `set 2` | `t,s space0`, `u space1`, `b space2` | same |

Slang source targeting SDL_GPU declares these explicitly (`[[vk::binding(n, set)]]`, `register(tN, spaceM)`). `float3` in a
storage buffer needs `scalarBlockLayout` (§8 rule 3): probe that SDL_GPU's Vulkan device enables it, else use vertex input.

## 4. D3D12 backend (tier3 own HAL; tier2 opt-in)

- Agility SDK: export the SDK version from the executable (`engine/rhi/src/d3d12/agility.cpp`, compiled only on Windows):
  `extern "C" { __declspec(dllexport) extern const unsigned int D3D12SDKVersion = 619; __declspec(dllexport) extern
  const char* D3D12SDKPath = ".\\D3D12\\"; }` — 619 is the SM 6.9 retail SDK; a newer pin is an ADR plus probe.
- Queues: DIRECT, COMPUTE, COPY; one `ID3D12Fence` per queue whose value only increases (never reset while frames are in
  flight). ONE root signature for every graphics and compute PSO (an embedded `[RootSignature]` must equal it): flags
  `ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT | CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED | SAMPLER_HEAP_DIRECTLY_INDEXED`; `b0` = 8 root
  constants (32 B = `max_push_constant_bytes`: `PushConstants`, `BindlessDrawConstants`, `HzbReduceConstants`, cull
  indices); `b1` = per-frame root CBV; no tables (64 DWORD limit): everything else is heap-indexed (§9). One shader-visible
  CBV/SRV/UAV heap (1,000,000 descriptors on Tier 1/2; Tier 3 may exceed) ring-partitioned per frame in flight; the
  shader-visible sampler heap is capped at **2048**: a small static sampler table, never a bindless sampler array.
- Enhanced barriers when `explicit_barriers`: each `rhi::Barrier` lowers to one `D3D12_TEXTURE_BARRIER`/`_BUFFER_BARRIER`
  (`SyncBefore/After`, `AccessBefore/After`, `LayoutBefore/After`, `Subresources`) batched into `D3D12_BARRIER_GROUP`s for
  `ID3D12GraphicsCommandList7::Barrier`; legacy `ResourceBarrier` only on devices without enhanced barriers.
`rhi::Layout` → D3D12 `D3D12_BARRIER_LAYOUT_*` / Vulkan `VkImageLayout`: Undefined → `UNDEFINED`/`UNDEFINED`; General →
`UNORDERED_ACCESS`/`GENERAL`; ShaderRead → `SHADER_RESOURCE`/`SHADER_READ_ONLY_OPTIMAL`; ColorTarget →
`RENDER_TARGET`/`COLOR_ATTACHMENT_OPTIMAL`; DepthWrite → `DEPTH_STENCIL_WRITE`/`DEPTH_ATTACHMENT_OPTIMAL`; DepthRead →
`DEPTH_STENCIL_READ`/`DEPTH_READ_ONLY_OPTIMAL`; CopySrc/CopyDst → `COPY_SOURCE`/`COPY_DEST` and `TRANSFER_SRC/DST_OPTIMAL`;
Present → `PRESENT`/`PRESENT_SRC_KHR`. Buffers ignore layouts; a `Transition` with equal layouts is a memory barrier (legacy `ResourceBarrier`: none for RT/DSV,
which D3D12 orders implicitly, a UAV barrier for UAVs; never a TRANSITION with StateBefore == StateAfter);
`kAccessColorWrite`/`kAccessDepthWrite` lower to attachment READ|WRITE (`LOAD`, blend, depth test); `Aliasing`: frame-graph §2.

- Debugging: `--d3d12-debug` = `ID3D12Debug` + `ID3D12InfoQueue` (gate counts `D3D12 ERROR`, `CORRUPTION`); `--warp` = WARP
  adapter. DRED (debug + internal, never retail): `ID3D12DeviceRemovedExtendedDataSettings1` from `D3D12GetDebugInterface`,
  `SetAutoBreadcrumbsEnablement` + `SetPageFaultEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON)`. PIX markers compile out in ship.

## 5. Vulkan backend (Windows, Linux, Android; lavapipe in CI)

- Baseline: Vulkan 1.3 with `dynamicRendering`, `synchronization2`, `timelineSemaphore`, `bufferDeviceAddress`,
  `drawIndirectCount`, `shaderDrawParameters` (`DrawIndex`), `scalarBlockLayout` (DXC `-fvk-use-dx-layout`, Slang
  `-fvk-use-scalar-layout`), `runtimeDescriptorArray`, `descriptorBindingPartiallyBound`,
  `descriptorBindingVariableDescriptorCount`, `descriptorBindingSampledImageUpdateAfterBind`,
  `shaderSampledImageArrayNonUniformIndexing`, `shaderStorageBufferArrayNonUniformIndexing`, plus
  `VK_EXT_mutable_descriptor_type` for the heap emulation. Missing any ⇒ `Unsupported` (SDL_GPU rung takes over). Vulkan 1.4
  features (push descriptors, dynamic rendering local read, maintenance5/6) are used only when queried.
- Descriptors: one update-after-bind set 0 emulates the D3D12 heap for DXC (`ResourceDescriptorHeap`) and Slang
  (`DescriptorHandle`, same heap index): binding 0 = samplers, 2 = mutable resources (Slang's default, verified on 2026.12;
  probe), 3 = UAV counters. DXC is pinned to it (`-fvk-bind-sampler-heap 0 0 -fvk-bind-resource-heap 2 0` + counter heap `3 0`);
  engine bindings use sets ≥ 1 (`PerFrameCB` = set 1, binding 0); never a `VkDescriptorSet` per draw. Successor:
  `VK_EXT_descriptor_heap` (Vulkan 1.4.340) + DXC `-fspv-use-descriptor-heap`: probe driver and DXC at build time, ADR.
- Queues: graphics(+present), async compute (compute-only family), transfer (DMA-only). Memory via VMA; dedicated
  pools for render targets (lazily allocated on TBDR), streaming textures, upload rings.
- Timeline semaphores, one per queue; the value is persistent and globally monotonic: `signal = ++queue_value` into
  `VkSemaphoreSubmitInfo{.value = signal, .stageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT}` of `vkQueueSubmit2`; store
  it as the frame's completion value; `vkWaitSemaphores` on it (CPU pacing only) before reusing that frame's memory.
- Instance: `VK_EXT_debug_utils` in dev only; physical device picked by features + VRAM, never by vendor. Validation for
  the gate: `VK_LAYER_KHRONOS_validation` + sync validation (`references/blueprints/verification-profiling-and-ci.md`).

## 6. Metal backend (macOS, iOS, visionOS) and TBDR discipline

- One `MTLDevice`; queues for render, compute, blit. Bindless = argument buffers tier 2 + `useResource`/`useHeap` for every
  referenced resource; `MTLSharedEvent` = timeline. Metal 4 (argument tables, residency sets, barriers): probe, adopt by ADR.
- Shaders: DXIL → Metal Shader Converter → `.metallib`, or SPIR-V → `spirv-cross --msl --msl-version 30000
  --msl-argument-buffers`. No software Metal rasterizer exists for CI: Metal is verified on real Apple GPU runners.
- TBDR (Apple, Adreno, Mali, PowerVR): no mid-frame depth resolve; no G-buffer copy to compute when a tile read suffices
  (Vulkan 1.4 dynamic rendering local read / Metal tile shading); explicit load/store ops at every pass boundary; in-pass
  attachments memoryless (`MTLStorageModeMemoryless`, Vulkan `TRANSIENT_ATTACHMENT` + `LAZILY_ALLOCATED`) stored `DontCare`.
  Half precision for lighting, post, particles; full for depth linearization and shadow compares. ASTC, never BC (128-bit
  blocks, bpp = 128 / (block_w × block_h)): 4x4 = 8.00 (normals, UI), 6x6 = 3.56 (albedo), 8x8 = 2.00, 12x12 = 0.89 (far LOD).

Consoles (PS5, Xbox Series, Switch 2) are **NDA platforms: declared, verified only on devkits**. Public design facts only:
Xbox uses a DX12 variant (`D3D12XBOX_*`) with the same DXC; Switch 2 is an immediate-mode NVIDIA GPU (not TBDR) with ASTC;
PS5's API is proprietary. Each gets `engine/rhi/src/<console>/` + its own `engine/platform/` PAL; none appear in public CI.

## 7. Backend selection and the M0 renderer seam

`create_device` tries the `profile.subsystems.gpu_api` order (`[d3d12, vulkan]` Windows, `[vulkan]` Linux, `[metal]` Apple,
`[sdl_gpu]` tier1). `engine/rhi/src/rhi_test_renderer.cpp` implements `render::IRenderer` over `IDevice` (flat `DrawItem`s,
D32_FLOAT, `GREATER_EQUAL`) so `visual` compares a GPU capture with the CPU golden until the frame graph replaces it.

## 8. Shared CPU↔GPU interop header (one source of truth)

HARD RULES for anything placed in a SHARED cbuffer / uniform block (verbatim, numbered as in the legacy header):
1. 16-byte rule (HLSL cbuffer): a field never straddles a 16-byte boundary; cbuffers pack into 16-byte rows. Lay fields out so this holds, or pad.
2. NEVER use `bool` in a shared struct. HLSL cbuffer bool = 4 bytes, C++ bool = 1 byte. Use `uint` (0/1) and convert in-shader.
3. float3 / vec3 is the classic desync: HLSL packs vec3 as 12 bytes (the next scalar fills the slot), but **std140**/
   **std430** round it up to 16. They DISAGREE. Either avoid vec3 in shared blocks, OR use scalar layout so it matches
   HLSL/C++: SPIR-V from DXC needs `-fvk-use-dx-layout`, from Slang `-fvk-use-scalar-layout` (both need `scalarBlockLayout`;
   probe the pinned slangc). The defaults (DXC vector-relaxed std430, Slang std430) move `MeshVertex.Normal` 12→16 and
   `Tangent` 24→32 and round the stride 48→64; C++ `static_assert`s cannot see it, `shader_compile_smoke` does.
4. Matrices: this file declares every matrix row-major. Also compile DXC with `-Zpr` (including SPIR-V) and Slang with
   `-matrix-layout-row-major`, and upload row-major. A build without them is unsupported; mismatched majorness transposes.
5. Vertex layouts are shared too, but under DIFFERENT rules: tightly packed (4-byte scalar alignment, no 16-byte rows),
   `packed_*` types + `SI_VERTEX`, never the alignas(16) `SI_STRUCT`. For the input-assembler path derive
   `D3D12_INPUT_ELEMENT_DESC` / `VkVertexInputAttributeDescription` offsets from `offsetof`.
6. Pad explicitly. If a struct's last 16-byte row is only partially filled and no real field completes it, add a NAMED
   pad field (`float _padN;` / `float2 _padN;`), never rely on the compiler to insert it, and assert it.

GLSL is not a source language here (no GLSL branch); the shader branch serves HLSL (DXC) and Slang (probe `row_major`
handling on the pinned Slang). `__cplusplus` is a language macro, not a platform macro: allowed outside `engine/platform/`.

```cpp
// engine/shaders/include/engine/shaders/shader_interop.h  (full template: assets/cpp/shader_interop.h)
#ifndef ENGINE_SHADER_INTEROP_H
#define ENGINE_SHADER_INTEROP_H
#if defined(__cplusplus)
#include <bit>
#include <climits>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <type_traits>
namespace engine::gpu {
using uint = std::uint32_t;
struct float2 { float x, y; }; struct float3 { float x, y, z; }; struct float4 { float x, y, z, w; };   // scalar: align 4
struct float4x4 { float m[4][4]; };            // row-major m[row][col], 64 bytes
using packed_float2 = float2; using packed_float3 = float3; using packed_float4 = float4;   // no SIMD math types
#define SI_STRUCT(name) struct alignas(16) name
#define SI_VERTEX(name) struct name
#define SI_CONST inline constexpr uint
#define SI_ROW_MAJOR
#else
#define packed_float2 float2
#define packed_float3 float3
#define packed_float4 float4
#define SI_STRUCT(name) struct name
#define SI_VERTEX(name) struct name
#define SI_CONST static const uint
#define SI_ROW_MAJOR row_major
#endif
SI_STRUCT(PushConstants) { uint MaterialIndex; uint MeshIndex; uint InstanceIndex; uint FrameIndex; };   // 16 B
SI_STRUCT(PerFrameCB) {
  SI_ROW_MAJOR float4x4 ViewProj;      // @0
  SI_ROW_MAJOR float4x4 InvViewProj;   // @64
  float3 CameraPos;                    // @128 (12 B): Time completes this 16-byte row
  float Time;                          // @140
  float2 Jitter;                       // @144 TAA sub-pixel jitter
  float2 _pad0;                        // @152 explicit pad completing the row
};
SI_STRUCT(MaterialParams) { uint AlbedoTex; uint NormalTex; uint OrmTex; uint EmissiveTex;   // @0..12 heap indices
  float4 BaseColor;        // @16 linear; authored sRGB converted at cook
  float Metallic; float Roughness; float NormalScale; float EmissiveIntensity; float4 EmissiveColor; };   // @32..44, @48
SI_STRUCT(InstanceData) { SI_ROW_MAJOR float4x4 World; SI_ROW_MAJOR float4x4 WorldIT; };   // @0, @64
SI_VERTEX(MeshVertex) {   // tight: Position @0, Normal @12, Tangent @24 (.w = bitangent sign), UV0 @40, stride 48
  packed_float3 Position; packed_float3 Normal; packed_float4 Tangent; packed_float2 UV0; };
SI_CONST kMaterialBufferSlot = 1; SI_CONST kInstanceBufferSlot = 2; SI_CONST kMeshVertexSlotBase = 16;   // + MeshIndex
SI_CONST kLinearWrapSampler = 0; SI_CONST kPointClampSampler = 1;
#if defined(__cplusplus)
static_assert(CHAR_BIT == 8 && sizeof(uint) == 4 && sizeof(float) == 4 && std::numeric_limits<float>::is_iec559, "IEEE-754");
static_assert(std::endian::native == std::endian::little, "upload format is little-endian");
static_assert(sizeof(float3) == 12 && alignof(float3) == 4 && sizeof(float4x4) == 64 && alignof(float4x4) == 4);
static_assert(alignof(PushConstants) == 16 && alignof(PerFrameCB) == 16 && alignof(MaterialParams) == 16 && alignof(InstanceData) == 16);
static_assert(sizeof(PushConstants) == 16 && sizeof(PerFrameCB) == 160 && sizeof(MaterialParams) == 64 && sizeof(InstanceData) == 128);
static_assert(offsetof(PerFrameCB, Time) == 140 && offsetof(PerFrameCB, Jitter) == 144 && offsetof(MaterialParams, EmissiveColor) == 48);
static_assert(alignof(MeshVertex) == 4 && sizeof(MeshVertex) == 48, "a SIMD type leaked into the vertex");
static_assert(offsetof(MeshVertex, Normal) == 12 && offsetof(MeshVertex, Tangent) == 24 && offsetof(MeshVertex, UV0) == 40);
static_assert(std::is_trivially_copyable_v<PerFrameCB> && std::is_standard_layout_v<PerFrameCB> &&
              std::is_trivially_copyable_v<MaterialParams> && std::is_trivially_copyable_v<MeshVertex>);
}  // namespace engine::gpu
#endif
#undef SI_STRUCT
#undef SI_VERTEX
#undef SI_CONST
#undef SI_ROW_MAJOR
#endif
```

## 9. Bindless access (SM 6.6) and its Vulkan lowering

`ResourceDescriptorHeap` / `SamplerDescriptorHeap` need `D3D12_RESOURCE_BINDING_TIER_3` **and** SM 6.6. Indexing is uniform by
default; an index that can differ across a wave's lanes MUST be wrapped in `NonUniformResourceIndex` (else undefined).

```hlsl
#include "engine/shaders/shader_interop.h"
[[vk::push_constant]] ConstantBuffer<PushConstants> g_PC : register(b0);
[[vk::binding(0, 1)]] ConstantBuffer<PerFrameCB> g_Frame : register(b1);
struct PSInput { float4 Position : SV_Position; float2 UV0 : TEXCOORD0; nointerpolation uint MaterialIndex : TEXCOORD1; };
float4 PSMain(PSInput input) : SV_Target0 {
  StructuredBuffer<MaterialParams> materials = ResourceDescriptorHeap[kMaterialBufferSlot];   // uniform slot
  MaterialParams mat = materials[input.MaterialIndex];                     // element index, not a descriptor index
  Texture2D<float4> albedo = ResourceDescriptorHeap[NonUniformResourceIndex(mat.AlbedoTex)];   // divergent per lane
  SamplerState samp = SamplerDescriptorHeap[kLinearWrapSampler];
  return albedo.Sample(samp, input.UV0) * mat.BaseColor;   // sRGB SRV ⇒ Sample returns linear
}
```

Full vertex-pulling + normal-mapping template: `assets/shaders/bindless_template.hlsl` (Slang twin:
`assets/shaders/bindless_template.slang`). `[[vk::*]]` attributes are ignored by the DXIL compile, so one source serves both.

## 10. Shader pipeline per tier (cooked into `assets/cooked/` by the DDC)

```
tier1/2 (Slang):  slangc lit.slang -entry PSMain -stage fragment -target spirv -matrix-layout-row-major -fvk-use-scalar-layout
                      -warnings-as-errors all -o lit.ps.spv
                  slangc lit.slang -entry PSMain -stage fragment -target dxil -profile sm_6_6 -matrix-layout-row-major -o lit.ps.dxil
                  slangc lit.slang -entry PSMain -stage fragment -target metal -matrix-layout-row-major -o lit.ps.metal
tier3 (HLSL 2021 + DXC):
                  dxc -HV 2021 -T ps_6_6 -E PSMain -Zpr -WX -I engine/shaders/include -Fo lit.ps.dxil lit.hlsl
                  dxc -HV 2021 -T ps_6_6 -E PSMain -Zpr -WX -spirv -fspv-target-env=vulkan1.3 -fvk-use-dx-layout
                      -fvk-bind-sampler-heap 0 0 -fvk-bind-resource-heap 2 0 -fvk-bind-counter-heap 3 0
                      -I engine/shaders/include -Fo lit.ps.spv lit.hlsl
                  spirv-val --target-env vulkan1.3 --scalar-block-layout lit.ps.spv   (scalar offsets are invalid without it)
```

- Version facts: SM 6.9 is retail with Agility SDK 1.619 + DXC 1.9.2602 (2026-02-26): long vectors, 16-bit specials,
  required 16/64-bit wave ops, DXR 1.2 HLSL. Work Graphs are SM 6.8 and optional; mesh nodes are preview only. SM 6.10
  appears as retail on a later Agility SDK page: probe at build time, never baseline. Pin compiler versions in
  `vcpkg.json` / the tools manifest; the compiler version is part of the cooked shader's DDC key.
- Permutations: 20 independent booleans = `2^20 = 1,048,576` candidates — never compile the Cartesian product. Static
  permutations only for changes to resource declarations, render-target formats, stage topology, loop bounds,
  wave/workgroup behaviour or measured register/LDS pressure; minor per-draw toggles are uniform branches. Encode
  mutual exclusion/implication (`TRANSMISSION -> FORWARD_PASS`, `UNLIT -> !CLEARCOAT`) before enumeration and
  canonicalise equivalent define sets to one key = hash(sorted defines ‖ target ‖ compiler version).
  `shipSet = (candidates ∩ (cookedUsage ∪ runtimeWhitelist)) ∪ fallbackClosure − editorOnly − debugOnly`; every
  requested variant resolves to itself or its declared fallback (assert membership), never to a runtime compile or a
  null PSO. The cook report lists candidate/stripped/fallback/final counts per family and target; the build fails
  when a family exceeds its manifest cap (4,096 default; 16,384 ceiling by ADR) or the count doubles without an ADR.
- PSO caches: `ID3D12PipelineLibrary`, `VkPipelineCache` (validate the header's vendorID/deviceID/pipelineCacheUUID;
  never assume portability across driver/device), `MTLBinaryArchive`. Warm known PSOs under loading screens; build
  missing ones on a low-priority background job, never on the render thread.
- Hot reload (dev builds only): file watcher → recompile into the DDC → `IDevice::replace_pipeline` at the next frame
  boundary → old PSO destroyed after its frame's timeline value completes. Compile errors keep the old PSO and log the
  diagnostic; the engine never crashes on a bad shader edit.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| `#if _WIN32` / `__APPLE__` in `engine/rhi/` or `engine/shaders/` | breaks the one-way platform seam | CMake-selected backend sources + `engine/platform/` |
| `bool`, unpadded `float3` rows, implicit padding in shared structs | silent CPU/GPU layout desync on one API | `uint` 0/1, explicit `_padN`, `static_assert(offsetof` |
| SPIR-V without `-Zpr -fvk-use-dx-layout` (DXC) / `-fvk-use-scalar-layout` (Slang) | transposed matrices, vertex/cbuffer offset drift | the §10 command lines |
| Divergent heap index without `NonUniformResourceIndex` | undefined results on real hardware, passes on WARP | wrap every per-lane index |
| Runtime capability branch inside a hot shader | dead ALU and registers for every pixel | permutation chosen at PSO creation |
| Bindless sampler arrays on D3D12 | shader-visible sampler heap is 2048 entries | static sampler table |
| Per-draw `VkDescriptorSet` / root-table rebinds | bind cost dominates GPU-driven paths | one bindless set/heap per frame |
| Compiling shaders or PSOs on the render thread | driver-compile hitches mid-frame | offline cook + PSO cache + background warm-up |
| Raw `ID3D12*` / `Vk*` / `MTL*` types above `engine/rhi/` | backend lock-in, untestable | `rhi::*Handle` + `IDevice` |

## Fallback ladder

own capability-queried HAL (D3D12 + Vulkan + Metal) → SDL_GPU → SDL_GPU with compute-free feature subset

| Rung | Trigger (3 failed attempts on the same gate) | What is lost |
| --- | --- | --- |
| 0 → 1 | `gpu_validation` errors in the own backend's barrier/descriptor code, or `visual` SSIM below threshold on the own backend | bindless, explicit barriers, async compute, GPU draw count, mesh/RT/Work Graphs; frame graph drops to ordering + pass culling |
| 1 → 2 | `gpu_validation` or `visual` still failing on SDL_GPU compute passes (lavapipe/WARP compute defect or driver gap) | all compute: GPU culling, HZB, compute post; CPU culling + instanced draws only; exhausted ⇒ `blocked`, `co_architect` hands to the human |

## Milestone acceptance

Unit tests (`tests/unit/rhi/`, labels `unit`, `degenerate`):
- `interop_layout`: compiles the §8 header; a second TU includes it twice (guard) and checks every offset via `offsetof`.
- `caps_probe_null`: `Backend::Null` ⇒ all caps false, zero limits except `max_push_constant_bytes = 32` (engine budget); `create_device` with an absent backend ⇒ `Unsupported`.
- `handle_lifetime`: create → destroy → use ⇒ `StaleHandle`; second `destroy` returns `DoubleRelease`; destroyed buffer memory
  is not reused before `completed_value(q) ≥` the frame's value (fake device with a controllable timeline).
- `desc_degenerate`: `BufferDesc{size 0}`, texture `0×0`, `mips 0`, width `UINT32_MAX`, `layers 0`, `Format::Unknown`,
  empty `ShaderBlob` bytes, `push_constants` of 33 bytes ⇒ `InvalidArgument`, never a driver call.
- `indirect_count_unsupported`: SDL_GPU/null device + non-null count buffer ⇒ `Unsupported`; `max_draws` 0 ⇒ no-op.
- `permutation_manifest`: 20 independent booleans ⇒ 1,048,576 candidates counted, not compiled; constraint rules
  shrink the set; a stripped variant resolves to its fallback; an editor-only variant in a ship request fails the cook.
- `shader_compile_smoke` (`unit`, needs the pinned compilers): §10 commands produce SPIR-V that passes `spirv-val` and DXIL
  whose reflection reports `b0` with 16 bytes; on DXC and Slang SPIR-V of both bindless templates, `MeshVertex` has `ArrayStride
  48` (Normal 12, Tangent 24), samplers sit at set 0 binding 0, resources at binding 2, `PerFrameCB` at set 1 binding 0.

Integration and gates: `configure`, `build`, `unit`, `sanitizers`; `gpu_validation` (`engine_app --backend vulkan
--headless --frames 120` on lavapipe with sync validation; Windows `--backend d3d12 --warp --d3d12-debug`): 0 matching
lines, and this milestone ships `engine_app --validation-canary --validation-log <path>` (one deliberate unbarriered write-after-write,
must log `SYNC-HAZARD`, exit 0) that `verify.py` runs first to prove validation is live; `visual`: `rhi_test_renderer` capture vs `tests/golden/m0_reference.ppm`, SSIM ≥ `tests/golden/thresholds.json`
(0.99 default); `perf`: p99 frame ≤ `profile.performance.frame_budget_ms` (normally `1000 / target_fps`), CPU submit
time for the slice ≤ `0.10 × frame_budget_ms` (target), `hot_path_violations == 0` inside `HOT_PATH_SCOPE()` submit code.

## Host cooperation

- The builder delegates to `role_bindings["hal-rhi-and-shaders"]` (this file as brief) and runs `scripts/verify.py` itself.
  Before writing under `engine/platform/`, `engine/rhi/`, `engine/shaders/`, load matching host path rules (stricter wins);
  host Definition of Done joins this acceptance; architecture + performance roles review. No Asset Request Briefs: shaders
  are code; cooked blobs come from `assets-providers-and-cooker`.

## Sources (verified 2026-12)

- SDL 3.4.0 — https://discourse.libsdl.org/t/announcing-sdl-3-4-0/65438 ; SDL_GPU header (bindings, formats, indirect) — https://github.com/libsdl-org/SDL/blob/main/include/SDL3/SDL_gpu.h
- SM 6.9 retail — https://devblogs.microsoft.com/directx/shader-model-6-9-retail-and-more/ ; Agility SDK — https://devblogs.microsoft.com/directx/directx12agility ; mesh nodes preview — https://devblogs.microsoft.com/directx/d3d12-mesh-nodes-in-work-graphs/
- SM 6.6 dynamic resources — https://github.com/microsoft/DirectX-Specs/blob/master/d3d/HLSL_SM_6_6_DynamicResources.md ; enhanced barriers — https://microsoft.github.io/DirectX-Specs/d3d/D3D12EnhancedBarriers.html
- DXC SPIR-V codegen (`-Zpr`, `-fvk-use-dx-layout`, heap emulation, `-fvk-bind-*-heap`, `-fspv-use-descriptor-heap`: probe the DXC release) — https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/SPIR-V.rst
- `VK_EXT_descriptor_heap` — https://docs.vulkan.org/features/latest/features/proposals/VK_EXT_descriptor_heap.html ; Vulkan 1.4.340 — https://phoronix.com/news/vulkan-1.4.340-descriptor-heap
- Slang releases — https://github.com/shader-slang/slang/releases ; slangc options — https://github.com/shader-slang/slang/blob/master/docs/command-line-slangc-reference.md ; Khronos hosting — https://www.khronos.org/news/permalink/khronos-group-launches-slang-initiative-hosting-open-source-compiler-contributed-by-nvidia
- Metal 4 core API (probe) — https://developer.apple.com/documentation/metal/understanding-the-metal-4-core-api ; feature sets — https://developer.apple.com/metal/capabilities/ ; Metal Shader Converter — https://developer.apple.com/metal/shader-converter/
- SPIRV-Cross — https://github.com/KhronosGroup/SPIRV-Cross ; VMA — https://github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator ; lavapipe — https://docs.mesa3d.org/relnotes/26.0.0.html
