# Open-World Streaming & C-ABI Editor Traps

Load this file when `profile.json` enables `streaming`, `large_world_coords`, `editor: "c_abi_external"`, or `3d` / 3D-lit `2.5d` offline asset cooking.

## 1. Open-World Streaming & LWC (`streaming: true` / `large_world_coords: true`)

| Subsystem | Common LLM Bug | Required Invariant | Headless Test Assertion |
| --- | --- | --- | --- |
| **Residency FSM & Cancellation** | Unloading a chunk while DMA copy/I/O is in-flight, overwriting unfenced ring slots, freeing `3d`/`open_world` parent HLOD before child collision finishes (fall-through), missing `minLod` clamp, or unbounded commit stutters. | Transition `unloaded -> queued -> io_in_flight -> gpu_uploading -> resident -> evicting` (`2d` chunked: async decode + atomic tick swap; `3d`/`open_world`: fence-tracked DMA rings + copy-to-graphics QFOTs + HLOD held until children & collision commit + pinned mip tails/`minLod` + commit cap). | Camera teleport + mid-load cancel passes ASan cleanly with zero DMA overwrites, zero collision fall-through holes, and commit time within cap. |
| **VRAM Hysteresis** | Setting single eviction watermark (`load_dist == evict_dist`), causing continuous load/evict thrashing at cell boundaries or tight `vram_mb`. | Keep an explicit hysteresis band (`evict_watermark < load_watermark`, distance hysteresis >= 15%) and pin active camera neighborhood chunks before evicting cold tails. | Oscillate camera 100 times across chunk border -> `0` ping-pong load/unload churn events. |
| **Camera-Relative LWC** | Subtracting large world coordinates AFTER narrowing to `float32` (vertex/MV swimming beyond ~8 km), OR rebasing Jolt physics per frame (`core-sim-traps.md`). | Compute GPU transforms and motion vectors in `double`/`(sector_i64, local_f32)` BEFORE narrowing to GPU `float32` (keeping persistent physics per `core-sim-traps.md`). | Camera + skinned mesh at `(500000.0, 0.0, 500000.0)` yield `< 1e-4` GPU transform/MV delta error. |
| **Cooked Assets & Serialization** | Parsing `.gltf`/`.png`/`.wav` on runtime threads, missing headers/versioning, saving transient `EntityId`s instead of persistent GUIDs, or skipping server animation pose evals (`BC5`/`_SRGB` in `rendering-2d-3d-traps.md`). | Load offline-cooked binary blobs with explicit magic/version/endian headers, atomic between-frame hot-reload swaps, persistent chunk entity GUIDs, and server pose eval for hitboxes. | Reload cooked chunk + mismatched version fails cleanly with zero transient-ID collisions; server raycast hits animated crouch pose. |

## 2. Layer-5 C-ABI Editor Seam (`editor: "c_abi_external"`)

| Boundary Rule | Common LLM Bug | Required Invariant | Verification Check |
| --- | --- | --- | --- |
| **ABI Surface & Crash Isolation** | Passing STL/templates/exceptions across ABI, omitting `struct_size`/`abi_version`, OR assuming an in-process DLL segfault won't kill the editor host. | Expose strict C11 `extern "C"` POD structs (`uint32_t struct_size`, `abi_version`) + integer status codes + opaque handles; keep in-process DLL fault expectations explicit OR use child-process IPC + shared `DXGI`/`VK_KHR_external_memory` surfaces for true crash isolation. | Layer-5 headers compile as strict C11 (`sizeof`/`_Alignof` `<stdalign.h>` assert); zero STL/exceptions pass `verify_milestone.py`. |
| **Layer Isolation & Ownership** | Layer-6 editor UI importing `world/` or `rhi/` directly (`#include`, `use`, `using`), calling `new`/LINQ on hot frames, or freeing engine pointers on the editor heap. | Layer-6 (`editor_shell`, modular L6 libs allowed) imports strictly Layer 5/6; engine owns all alloc/free pairs via explicit ABI create/destroy calls. | `verify_milestone.py --check-layers --check-hygiene` confirms `0` L6->L0..4 imports and clean Layer-5 ABI headers. |
