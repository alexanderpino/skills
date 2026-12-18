# Profile-Aware Verification Gates & Legacy Rejections

Adapt every check to `.engine/profile.json`; skip shader gates (`not_applicable`) only when `shader_language == "none"` (e.g., `sdl_renderer`). Raw `sdl_gpu`, `2d_lit`, and lit `2.5d`/`3d` pipelines require compiled shaders (`shader_language != "none"`).

## 1. Profile-Aware Gate Matrix

| Dimension / Language | Compiler Warnings Gate | Shader Gate (`--check-shaders`) | Determinism / Hot-Path Gate |
| --- | --- | --- | --- |
| C++ (`T0`–`T3`) | `-Wall -Wextra -Werror` or `/W4 /WX` (+ ASan/UBSan/TSan in CI) | `not_applicable` when `shader_language == "none"`; otherwise HLSL `__spirv__` guard, `sdl_gpu` push-constant ban, & `dxc -WX` (`-fvk-use-scalar-layout`) / `slangc -warnings-as-errors all` | `hot_path: true` alloc/map/lock/`throw`/`thread_local` (`fiber_dag` L1..3) checks (`init`/`// cold-path` excluded); ImGui L0..3 (+ `runtime_app`) ban |
| Rust (`wgpu` / custom) | `#![deny(warnings)]` or `RUSTFLAGS="-D warnings"` (`cargo test`) | `slangc` (`spirv` `-fvk-use-scalar-layout`, `wgsl`, `dxil` `sm_6_0`/`6_6`, `metal`) or `naga` (`.wgsl`) | `use` / workspace FQN layer check (with Rust `core::*` allowlist) + `Arc`/`Box`/`Mutex`/`RwLock` traps |
| Zig | `zig build test` (zero unused/shadowing warnings) | Conditional matching `shader_language` | `@import` layer check + hot-path `GeneralPurposeAllocator`/`page_allocator`/`c_allocator` traps |
| C# (`c_abi_external` or runtime) | `dotnet build -warnaserror` + `dotnet test` | Host runtime shader pipeline tests if present | Layer-6 `using`/FQN check proving zero Layers `0..4` imports; hot-path `lock (`/`System.Linq` trap |

## 2. Running `verify_milestone.py`

Run from `<project_root>` before signing off any milestone (zero check flags exits non-zero intentionally):

```bash
python <skill_dir>/scripts/verify_milestone.py <project_root> --milestone <M_ID> \
  --check-layers <src_dir> --check-shaders <shader_dir> --check-hygiene <src_dir> \
  --run-gates --json
```

Optional flags:
- `--module-map <json>`: map custom directories or exact file paths/basenames to declared `profile.json` modules (`third_party`/`vendor`/`external`/`tests`/`test` skipped in layers/hygiene/shaders).
- `--compile-shaders`: run installed `dxc` (detecting `[shader(...)]`, `[numthreads]`, `VSMain`/`PSMain`/`CSMain`/`MSMain`/`ASMain`/`DispatchMesh(`, or `.vs`/`.ps`/`.fs`/`.cs`/`.ms`/`.as`/`.rt`/`.vert`/`.frag`/`.comp.hlsl` + `main`), `slangc` (`-I <shader_dir> -warnings-as-errors all` targeting `spirv`/`wgsl`/`dxil`/`metal`, skipping `.slangh`), or `naga` (`.wgsl`).
- `--shader-define KEY=VAL` (repeatable): forward `-D` permutation defines to `dxc`/`slangc`. Add `--require-shader-compilers` in CI when shader compilers must be present.

Require in the emitted receipt (`assets/verification-receipt.schema.json`):
`verdict == "pass"`, `layer_check.status == "pass"`, `legacy_trap_check.status == "pass"`, `headless_gates.status == "pass"`, and `shader_check.status in {"pass", "not_applicable"}`.

## 3. Anti-Training-Data-Gravity & ABI/Layer Enforcement

Reject legacy defaults unless `.engine/profile.json` declares the legacy `stack` slot AND `.engine/adrs/` holds an `accepted` ADR authorizing it:
- **Automated by `verify_milestone.py --check-shaders / --check-hygiene / --check-layers`:** raw `.glsl`/`.vert`/`.frag`/`.comp` files, `[[vk::push_constant]]` under `sdl_gpu`, `<GL/glew.h>`, `<GL/gl.h>`, `glad/glad.h`, `glad/gl.h`, `<d3d11.h>`, `<SDL2/SDL.h>`, `<btBulletDynamicsCommon.h>`, `<Box2D/Box2D.h>`, `<box2d/b2_world.h>`, `<PxPhysicsAPI.h>` (unless modern `physx`/`physx4`/`physx5`), hot-path C++ `shared_ptr`/`make_unique`/`map`/`set`/`unordered_*`/`function`/`mutex`/`shared_mutex`/`malloc`/`realloc`/`new`/`throw`/`thread_local` (`fiber_dag` L1..3), Rust `Arc`/`Box`/`Mutex`/`RwLock`, Zig heap allocators, C# `lock (`/LINQ, `<imgui.h>` outside Layer 4+ `editor_app`, and C++ std headers/STL/refs/`class`/`template`/`operator`/`noexcept` in Layer-5 C-ABI headers.
- **Verified during implementation & headless tests:** Reverse-Z `[1..0]` depth (perspective 2.5D/3D), flat/archetype DOD layouts (reject `GameObject` inheritance trees), and hot-path zero-alloc arena assertions in Rust/Zig/C#.
