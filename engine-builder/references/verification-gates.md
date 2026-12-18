# Profile-Aware Verification Gates & Legacy Rejections

Adapt every check to `.engine/profile.json`; skip shader gates (`not_applicable`) only when `shader_language == "none"` (e.g., `sdl_renderer`). Raw `sdl_gpu`, `2d_lit`, and lit `2.5d`/`3d` pipelines require compiled shaders (`shader_language != "none"`).

## 1. Profile-Aware Gate Matrix

| Dimension / Language | Compiler Warnings Gate | Shader Gate (`--check-shaders`) | Determinism / Hot-Path Gate |
| --- | --- | --- | --- |
| C++ (`T0`–`T3`) | `-Wall -Wextra -Werror` or `/W4 /WX` (+ ASan/UBSan/TSan in CI) | `not_applicable` when `shader_language == "none"` (stray shaders fail); otherwise HLSL `__spirv__` guard, Slang no-`__spirv__`, `sdl_gpu` `space0..3`/no-VS-FS-UAV/Slang dual `t`+`s`+`vk::binding`/category order/SM 6.0-only/push-constant checks, & `dxc -WX` (`lib_6_8` DX12-only, `-fvk-use-scalar-layout`) / `slangc -warnings-as-errors all` | `hot_path: true` alloc/map/lock/`move_only_function`/`any`/`throw` (`init`/`boot`/`setup`/`loader`/`cook`/`test` & `// cold-path` excluded), `fiber_dag` L1..3 TLS (`thread_local`/`_Thread_local`/`__thread`/`__declspec(thread)` across all L1..3 files); ImGui L0..3, `runtime_server`, `T2`/`T3` non-`editor_app` L4, & `c_abi_external` L5 ban |
| Rust (`wgpu` / custom) | `#![deny(warnings)]` or `RUSTFLAGS="-D warnings"` (`cargo test`) | `slangc` (`spirv` `-fvk-use-scalar-layout`, `wgsl`, `dxil` `sm_6_0`/`6_6`, `metal`) or `naga` (`.wgsl`) | `use` (std/core/alloc allowlist, nested braces) / `crate`/`super`/`self` inline FQN check + `Arc`/`Box`/`Mutex`/`RwLock`/`.lock()` + `fiber_dag` `thread_local!` |
| Zig | `zig build test` (zero unused/shadowing warnings) | Conditional matching `shader_language` | `@import` layer check + hot-path `GeneralPurposeAllocator`/`DebugAllocator`/`page_allocator`/`c_allocator`/`smp_allocator`/`raw_c_allocator`/`wasm_allocator`/`std.Thread.Mutex`/`std.Thread.RwLock`/`.lock()`/`.tryLock()`/`.lockShared()`/`.tryLockShared()` + `fiber_dag` `threadlocal` |
| C# (`c_abi_external` or runtime) | `dotnet build -warnaserror` + `dotnet test` | Host runtime shader pipeline tests if present | Layer-6 `using`/FQN check proving zero Layers `0..4` imports; hot-path `lock (`/`System.Linq` trap |

## 2. Running `verify_milestone.py`

Run from `<project_root>` before signing off any milestone (zero check flags exits non-zero intentionally):

```bash
python <skill_dir>/scripts/verify_milestone.py <project_root> --milestone <M_ID> \
  --check-layers <src_dir> --check-shaders <shader_dir> --check-hygiene <src_dir> \
  --run-gates --json
```

Optional flags:
- `--module-map <file_or_json>`: path to a JSON file OR inline `'{"src/main.cpp": "game_app", "src/MyGame.Core": "core"}'` object mapping custom directories or exact file paths/basenames to declared `profile.json` modules (`third_party`/`vendor`/`external`/`tests`/`test`/`obj`/`bin`/`target`/`build`/`zig-out`/`.zig-cache`/`.git` skipped in layers/hygiene/shaders).
- `--compile-shaders`: run installed `dxc` (detecting `[shader(...)]`, `[Shader("node")]`/`[NodeLaunch(]` `lib_6_8` DX12-only DXIL, `[numthreads]`, `VSMain`/`PSMain`/`FSMain`/`CSMain`/`MSMain`/`ASMain`/`DispatchMesh(`, or `.vs`/`.ps`/`.fs`/`.cs`/`.ms`/`.as`/`.rt`/`.vert`/`.frag`/`.comp.hlsl` + `main`; `sdl_gpu` enforces SM 6.0 DXIL + `vulkan1.0` SPIR-V across `T0..T2` and rejects `lib_*`/`ms_*`/`as_*`), `slangc` (`-I <shader_dir> -warnings-as-errors all` targeting `spirv`/`wgsl`/`dxil`/`metal`, skipping `.slangh`, failing on unsupported node attributes), or `naga` (`.wgsl`). Multi-entry `.slang` emits `target:func`; `--require-shader-compilers` fails when zero compilable shader entries exist.
- `--shader-define KEY=VAL` (repeatable): forward `-D` permutation defines to `dxc`/`slangc`. Add `--require-shader-compilers` in CI when shader compilers must be present.
- `--engine-dir <dir>` / `--timeout <sec>`: override `.engine/` path or per-gate timeout (default `60`s).

Require in the emitted receipt (`assets/verification-receipt.schema.json`):
`verdict == "pass"`, `layer_check.status == "pass"`, `legacy_trap_check.status == "pass"`, `headless_gates.status == "pass"`, and `shader_check.status in {"pass", "not_applicable"}` (or `"not_run"` on non-rendering milestones before any `shaders/` directory exists).

## 3. Anti-Training-Data-Gravity & ABI/Layer Enforcement

Reject legacy defaults unless `.engine/profile.json` declares the legacy `stack` slot AND `.engine/adrs/` holds an `accepted` ADR with a valid `## Exit Ramp` whose cleaned body (outside comments/`## Alternatives Considered`) justifies that specific legacy family:
- **Automated by `verify_milestone.py --check-shaders / --check-hygiene / --check-layers`:** raw `.glsl`/`.vert`/`.frag`/`.comp` files, stray shaders under `shader_language == "none"`, `.slang` `#if* __spirv__` guards, `[[vk::push_constant]]` / VS-FS UAVs / mismatched or out-of-order `space0..3` / Slang dual `t`+`s` DXIL or `vk::binding` SPIR-V drops / `lib_*`/`ms_*`/`as_*` under `sdl_gpu`, non-DX12 HLSL `lib_6_8`, `<GL/glew.h>`, `<GL/gl.h>`, `glad/glad.h`, `glad/gl.h`, `<d3d11.h>`, `<SDL2/SDL.h>`, `<btBulletDynamicsCommon.h>`, `<Box2D/Box2D.h>`, `<box2d/b2_world.h>`, `<PxPhysicsAPI.h>` (unless modern `physx`/`physx4`/`physx5`), hot-path C++ `shared_ptr`/`make_unique`/`map`/`set`/`unordered_*`/`function`/`move_only_function`/`any`/`mutex`/`shared_mutex`/`unique_lock`/`lock_guard`/`scoped_lock`/`condition_variable`/`malloc`/`realloc`/`new`/`throw`/TLS (`fiber_dag` L1..3), Rust `Arc`/`Box`/`Mutex`/`RwLock`/`.lock()`/`thread_local!`, Zig heap/mutex/locks/`threadlocal`, C# `lock (`/LINQ, `<imgui.h>` in L0..3, `runtime_server`, non-`editor_app` L4 (`T2`/`T3` or `editor_app` present), or L5 (`c_abi_external`), and C++ std headers/STL/refs (`&`/`&&`)/`using =`/`nullptr`/`constexpr`/inheritance/typed enums/`class`/`template`/`operator`/`noexcept` in Layer-5 C-ABI headers.
- **Verified during implementation & headless tests:** Reverse-Z `[1..0]` depth (perspective 2.5D/3D), flat/archetype DOD layouts (reject `GameObject` inheritance trees), and hot-path zero-alloc arena assertions in Rust/Zig/C#.
