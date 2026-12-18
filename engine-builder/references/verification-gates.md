# Profile-Aware Verification Gates & Legacy Rejections

Adapt every check to `.engine/profile.json`; skip shader gates (`not_applicable`) only when `shader_language == "none"` (e.g., `sdl_renderer`). Raw `sdl_gpu`, `2d_lit`, and lit `2.5d`/`3d` pipelines require compiled shaders (`shader_language != "none"`).

## 1. Profile-Aware Gate Matrix

| Dimension / Language | Compiler Warnings Gate | Shader Gate (`--check-shaders`) | Determinism / Hot-Path Gate |
| --- | --- | --- | --- |
| C++ (`T0`–`T3`) | `-Wall -Wextra -Werror` or `/W4 /WX` (+ ASan/UBSan/TSan in CI) | `not_applicable` when `shader_language == "none"` (stray shaders fail); otherwise HLSL `__spirv__` guard, Slang no-`__spirv__`, `sdl_gpu` `space0..3`/no-VS-FS-UAV/DXIL-register/push-constant checks, & `dxc -WX` (`lib_6_8` DX12 nodes, `-fvk-use-scalar-layout`) / `slangc -warnings-as-errors all` | `hot_path: true` alloc/map/lock/`throw`/`thread_local` (`_Thread_local`/`__thread`/`__declspec(thread)` in `fiber_dag` L1..3) checks (`init`/`boot`/`setup`/`loader`/`cook`/`test` & `// cold-path` excluded); ImGui L0..3 + `runtime_server` + non-`editor_app` L4 (`T2`/`T3` or when `editor_app` exists) ban |
| Rust (`wgpu` / custom) | `#![deny(warnings)]` or `RUSTFLAGS="-D warnings"` (`cargo test`) | `slangc` (`spirv` `-fvk-use-scalar-layout`, `wgsl`, `dxil` `sm_6_0`/`6_6`, `metal`) or `naga` (`.wgsl`) | `use` (std/core/alloc allowlist, nested braces) / inline FQN layer check + `Arc`/`Box`/`Mutex`/`RwLock`/`.lock()` + `fiber_dag` `thread_local!` traps |
| Zig | `zig build test` (zero unused/shadowing warnings) | Conditional matching `shader_language` | `@import` layer check + hot-path `GeneralPurposeAllocator`/`DebugAllocator`/`page_allocator`/`c_allocator`/`smp_allocator` traps |
| C# (`c_abi_external` or runtime) | `dotnet build -warnaserror` + `dotnet test` | Host runtime shader pipeline tests if present | Layer-6 `using`/FQN check proving zero Layers `0..4` imports; hot-path `lock (`/`System.Linq` trap |

## 2. Running `verify_milestone.py`

Run from `<project_root>` before signing off any milestone (zero check flags exits non-zero intentionally):

```bash
python <skill_dir>/scripts/verify_milestone.py <project_root> --milestone <M_ID> \
  --check-layers <src_dir> --check-shaders <shader_dir> --check-hygiene <src_dir> \
  --run-gates --json
```

Optional flags:
- `--module-map <json>`: map custom directories or exact file paths/basenames to declared `profile.json` modules (`third_party`/`vendor`/`external`/`tests`/`test`/`obj`/`bin`/`target`/`build`/`zig-out`/`.zig-cache`/`.git` skipped in layers/hygiene/shaders).
- `--compile-shaders`: run installed `dxc` (detecting `[shader(...)]`, `[Shader("node")]`/`[NodeLaunch(]` `lib_6_8` DX12-only DXIL, `[numthreads]`, `VSMain`/`PSMain`/`FSMain`/`CSMain`/`MSMain`/`ASMain`/`DispatchMesh(`, or `.vs`/`.ps`/`.fs`/`.cs`/`.ms`/`.as`/`.rt`/`.vert`/`.frag`/`.comp.hlsl` + `main`; `sdl_gpu` targets `sm_6_0` DXIL + `vulkan1.0` SPIR-V across `T0..T2`), `slangc` (`-I <shader_dir> -warnings-as-errors all` targeting `spirv`/`wgsl`/`dxil`/`metal`, skipping `.slangh`, failing on unsupported node attributes), or `naga` (`.wgsl`). Multi-entry `.slang` emits `target:func`; `--require-shader-compilers` fails on header-only dirs.
- `--shader-define KEY=VAL` (repeatable): forward `-D` permutation defines to `dxc`/`slangc`. Add `--require-shader-compilers` in CI when shader compilers must be present.

Require in the emitted receipt (`assets/verification-receipt.schema.json`):
`verdict == "pass"`, `layer_check.status == "pass"`, `legacy_trap_check.status == "pass"`, `headless_gates.status == "pass"`, and `shader_check.status in {"pass", "not_applicable"}` (or `"not_run"` on non-rendering milestones before any `shaders/` directory exists).

## 3. Anti-Training-Data-Gravity & ABI/Layer Enforcement

Reject legacy defaults unless `.engine/profile.json` declares the legacy `stack` slot AND `.engine/adrs/` holds an `accepted` ADR whose body (outside comments/`## Alternatives Considered`) justifies the legacy choice:
- **Automated by `verify_milestone.py --check-shaders / --check-hygiene / --check-layers`:** raw `.glsl`/`.vert`/`.frag`/`.comp` files, stray shaders under `shader_language == "none"`, `.slang` `#if* __spirv__` guards, `[[vk::push_constant]]` / VS-FS UAVs / mismatched `space0..3` or Slang DXIL without `: register(..., spaceN)` under `sdl_gpu`, `<GL/glew.h>`, `<GL/gl.h>`, `glad/glad.h`, `glad/gl.h`, `<d3d11.h>`, `<SDL2/SDL.h>`, `<btBulletDynamicsCommon.h>`, `<Box2D/Box2D.h>`, `<box2d/b2_world.h>`, `<PxPhysicsAPI.h>` (unless modern `physx`/`physx4`/`physx5`), hot-path C++ `shared_ptr`/`make_unique`/`map`/`set`/`unordered_*`/`function`/`mutex`/`shared_mutex`/`unique_lock`/`lock_guard`/`scoped_lock`/`condition_variable`/`malloc`/`realloc`/`new`/`throw`/TLS (`fiber_dag` L1..3), Rust `Arc`/`Box`/`Mutex`/`RwLock`/`.lock()`/`thread_local!`, Zig heap allocators (`smp_allocator`), C# `lock (`/LINQ, `<imgui.h>` in L0..3 or `runtime_server` or non-`editor_app` L4 targets, and C++ std headers/STL/refs (`&`/`&&`)/`using =`/`nullptr`/`class`/`template`/`operator`/`noexcept` in Layer-5 C-ABI headers.
- **Verified during implementation & headless tests:** Reverse-Z `[1..0]` depth (perspective 2.5D/3D), flat/archetype DOD layouts (reject `GameObject` inheritance trees), and hot-path zero-alloc arena assertions in Rust/Zig/C#.
