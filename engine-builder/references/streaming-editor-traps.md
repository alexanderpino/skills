# Open-World Streaming & C-ABI Editor Traps

Load this file only when `.engine/profile.json` enables `streaming`, `large_world_coords`, or `editor: "c_abi_external"`.

## 1. Open-World Streaming & LWC (`streaming: true` / `large_world_coords: true`)

| Subsystem | Common LLM Bug | Required Invariant | Headless Test Assertion |
| --- | --- | --- | --- |
| **Residency FSM & Cancellation** | Unloading a chunk while async I/O read or GPU staging copy is still in-flight (dangling buffer/handle), or calling synchronous disk reads on frame threads. | Transition strictly `unloaded -> queued -> io_in_flight -> gpu_uploading -> resident -> evicting`; cancel safely via fence/refcount before freeing memory; cap commits by `budgets.streaming_io_mb_s`. | Rapid camera teleport + instant cancel midway through chunk load completes with zero leaks, zero use-after-free under ASan, and frame commit within IO cap. |
| **VRAM Hysteresis** | Setting single eviction watermark (`load_dist == evict_dist`), causing continuous load/evict thrashing at cell boundaries or tight `vram_mb`. | Keep an explicit hysteresis band (`evict_watermark < load_watermark`, distance hysteresis >= 15%) and pin active camera neighborhood chunks before evicting cold tails. | Oscillate camera 100 times across chunk border -> `0` ping-pong load/unload churn events. |
| **Camera-Relative LWC** | Subtracting large world coordinates AFTER packing float32 transforms (`(float)world_pos - (float)cam_pos`), losing precision beyond ~8 km and causing vertex/shadow swimming. | Perform subtraction in `double` / `(sector_i64, local_f32)` on CPU BEFORE narrowing to `float32` for GPU constant buffers and physics broadphase island transforms. | Place moving camera + mesh at `(500000.0, 0.0, 500000.0)` and check GPU local transform delta error `< 1e-4` units. |
| **Cooked Assets & Serialization** | Parsing `.gltf`/`.png`/`.wav` on runtime threads stalls frames and inflates VRAM; raw unversioned struct `memcpy` breaks on asset schema changes. | Load offline-cooked binary blobs + `BC7`/`ASTC` textures with explicit magic/version/endian headers and atomic between-frame hot-reload pointer swaps. | Load mismatched asset format version cleanly with explicit error and swap reloaded asset atomically with zero partial-frame reads. |

## 2. Layer-5 C-ABI Editor Seam (`editor: "c_abi_external"`)

| Boundary Rule | Common LLM Bug | Required Invariant | Verification Check |
| --- | --- | --- | --- |
| **ABI Surface & Layout** | Passing `std::string`, `std::vector`, templates, overloaded functions, or throwing C++ exceptions across the DLL/shared-lib boundary; omitting struct size/version fields. | Expose pure `extern "C"` functions taking fixed-width POD structs (`uint32_t struct_size`, `uint32_t abi_version`) and opaque uint64 generational handles; map all errors to integer status codes. | Cross-compiler/ABI static asserts on `sizeof`/`alignof` match; Layer-5 header compiles cleanly as strict C11. |
| **Layer Isolation & Ownership** | Layer-6 editor UI importing `world/` or `rhi/` internals directly (`#include`, `use`, `using`) or freeing engine-allocated pointers on the editor heap. | Layer-6 shell (`editor_shell`) depends strictly on Layer-5 ABI (`editor_abi`); engine allocates and frees its own objects via explicit ABI create/destroy calls. | `verify_milestone.py --check-layers` reports `0` L6->L0..4 imports; C-ABI alloc/free round-trip passes ASan clean. |
