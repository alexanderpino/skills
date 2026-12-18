# Profile-Aware Verification Gates & Legacy Rejections

Adapt every check to `.engine/profile.json`; skip shader gates (`not_applicable`) only when `shader_language == "none"` (e.g., `sdl_renderer`). Raw `sdl_gpu` and `2d_lit` require compiled shaders (`shader_language != "none"`).

## 1. Profile-Aware Gate Matrix

| Dimension / Language | Compiler Warnings Gate | Shader Gate (`--check-shaders`) | Determinism / Hot-Path Gate |
| --- | --- | --- | --- |
| C++ (`T0`–`T3`) | `-Wall -Wextra -Werror` or `/W4 /WX` (+ ASan/UBSan/TSan in CI) | `not_applicable` when `shader_language == "none"`; otherwise HLSL `__spirv__` guard + `dxc -WX` (`-fvk-use-scalar-layout` for SPIR-V) / `slangc -warnings-as-errors all` | `hot_path: true` alloc/exception check (`*_init.*` & `// cold-path` excluded); Layer-4 ImGui L0..3 isolation; fixed `sim_hz` replay hash |
| Rust (`wgpu` / custom) | `#![deny(warnings)]` or `RUSTFLAGS="-D warnings"` (`cargo test`) | `slangc` (`spirv`/`wgsl`/`dxil`/`metal`) or `naga` (`.wgsl`) when shaders exist | `crate::` / inline FQN layer check + hot-path `Arc`/`Box`/`Mutex`/`RwLock` traps |
| Zig | `zig build test` (zero unused/shadowing warnings) | Conditional matching `shader_language` | `@import` layer check + fixed-buffer allocator in hot tick |
| C# (`c_abi_external` or runtime) | `dotnet build -warnaserror` + `dotnet test` | Host runtime shader pipeline tests if present | Layer-6 `using`/FQN check proving zero Layers `0..4` imports; hot-path `lock (`/`System.Linq` trap |

## 2. Running `verify_milestone.py`

Run from `<project_root>` before signing off any milestone (zero check flags exits non-zero intentionally):

```bash
python <skill_dir>/scripts/verify_milestone.py <project_root> --milestone <M_ID> \
  --check-layers <src_dir> --check-shaders <shader_dir> --check-hygiene <src_dir> \
  --run-gates --json
```

Optional flags:
- `--module-map <json>`: map custom directories or flat files (e.g. `{"libs/gfx": "rhi"}`) to declared `profile.json` modules (`third_party`/`vendor`/`tests` skipped automatically).
- `--compile-shaders`: run installed `dxc` (detecting `[shader(...)]`, `[numthreads]`, `VSMain`/`PSMain`/`CSMain`/`MSMain`/`ASMain`, or stage-suffixed `*.vs.hlsl`/`*.ps.hlsl`/`*.cs.hlsl`/`*.ms.hlsl` + `main`/`vs_main`/`ps_main`/`cs_main`; supports `lib_6_6` RT on DXIL & SPIR-V), `slangc` (`-I <shader_dir> -warnings-as-errors all` targeting `spirv`/`wgsl`/`dxil`/`metal`, skipping `.slangh`), or `naga` (`.wgsl`).
- `--shader-define KEY=VAL` (repeatable): forward `-D` permutation defines to `dxc`/`slangc`. Add `--require-shader-compilers` in CI when shader compilers must be present.

Require in the emitted receipt (`assets/verification-receipt.schema.json`):
`verdict == "pass"`, `layer_check.status == "pass"`, `legacy_trap_check.status == "pass"`, `headless_gates.status == "pass"`, and `shader_check.status in {"pass", "not_applicable"}`.

## 3. Anti-Training-Data-Gravity & ABI/Layer Enforcement

Reject legacy defaults unless `.engine/profile.json` declares the legacy `stack` slot AND `.engine/adrs/` holds an `accepted` ADR authorizing it:
- **Automated by `verify_milestone.py --check-shaders / --check-hygiene / --check-layers`:** raw `.glsl`/`.vert`/`.frag`/`.comp` files, `<GL/glew.h>`, `<GL/gl.h>`, `glad/glad.h`, `glad/gl.h`, `<d3d11.h>`, `<SDL2/SDL.h>`, `<btBulletDynamicsCommon.h>`, `<Box2D/Box2D.h>`, `<box2d/b2_world.h>`, `<PxPhysicsAPI.h>` (unless modern `physx`/`physx4`/`physx5` is declared), hot-path C++ `std::shared_ptr`/`std::make_unique`/`std::unordered_map`/`std::function`/`std::mutex`/`malloc`/`realloc`/`new`/`throw`, Rust `Arc::new`/`Box::new`/`Mutex::new`, C# `lock (`/LINQ, `<imgui.h>` outside Layer 4+, and C++ STL/class/template/exception leaks in Layer-5 C-ABI headers (`editor: "c_abi_external"`).
- **Verified during implementation & headless tests:** Reverse-Z `[1..0]` depth (perspective 2.5D/3D), flat/archetype DOD layouts (reject `GameObject` inheritance trees), and hot-path zero-alloc arena assertions in Rust/Zig/C#.
