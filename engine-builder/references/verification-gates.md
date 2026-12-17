# Profile-Aware Verification Gates & Legacy Rejections

Adapt every check to `.engine/profile.json`; skip Vulkan/shader compiler gates automatically when a project targets 2D or sets `shader_language: "none"`.

## 1. Profile-Aware Gate Matrix

| Dimension / Language | Compiler Warnings Gate | Shader Gate (`--check-shaders`) | Determinism / Hot-Path Gate |
| --- | --- | --- | --- |
| C++ (`T0`–`T3`) | `-Wall -Wextra -Werror` or `/W4 /WX` (+ ASan/UBSan/TSan in CI) | `not_applicable` when `shader_language == "none"`; otherwise HLSL `__spirv__` guard + `dxc -WX` / `slangc` matching `graphics_api` | `hot_path: true` alloc counter `== 0`; fixed `sim_hz` replay hash match |
| Rust (`wgpu` / custom) | `#![deny(warnings)]` or `RUSTFLAGS="-D warnings"` (`cargo test`) | `slangc` (target per `graphics_api`) or `naga` (`.wgsl`) when shaders exist | `crate::` / `use` layer check + zero-alloc arena assert in hot tick |
| Zig | `zig build test` (zero unused/shadowing warnings) | Conditional matching `shader_language` | `@import` layer check + fixed-buffer allocator in hot tick |
| C# (`c_abi_external` or runtime) | `dotnet build -warnaserror` + `dotnet test` | Host runtime shader pipeline tests if present | Layer-6 `using` check proving zero direct imports of Layers `0..4` |

## 2. Running `verify_milestone.py`

Run from `<project_root>` before signing off any milestone (zero check flags exits non-zero intentionally):

```bash
python <skill_dir>/scripts/verify_milestone.py <project_root> --milestone <M_ID> \
  --check-layers <src_dir> --check-shaders <shader_dir> --check-hygiene <src_dir> \
  --run-gates --json
```

Optional flags:
- `--module-map <json>`: map custom directory prefixes (e.g. `{"libs/gfx": "rhi"}`) to declared `profile.json` modules.
- `--compile-shaders`: run installed `dxc` (VS/PS/CS/MS/lib `-WX`), `slangc` (`-I <shader_dir>` targeting `spirv`/`wgsl`/`dxil`/`metal`), or `naga` (`.wgsl`). Add `--require-shader-compilers` in CI when shader compilers must be present.

Require in the emitted receipt (`assets/verification-receipt.schema.json`):
`verdict == "pass"`, `layer_check.status == "pass"`, `legacy_trap_check.status == "pass"`, `headless_gates.status == "pass"`, and `shader_check.status in {"pass", "not_applicable"}`.

## 3. Anti-Training-Data-Gravity Enforcement

Reject legacy training-data defaults unless `.engine/profile.json` declares the legacy `stack` slot AND `.engine/adrs/` holds an `accepted` ADR authorizing it:
- **Automated by `verify_milestone.py --check-shaders / --check-hygiene`:** raw `.glsl`/`.vert`/`.frag`/`.comp` files, `<GL/glew.h>`, `<GL/gl.h>`, `glad/glad.h`, `glad/gl.h`, `<d3d11.h>`, `<btBulletDynamicsCommon.h>`, `<Box2D/Box2D.h>` (v2), `<PxPhysicsAPI.h>` (when modern `physx`/`physx4`/`physx5` is not declared in `profile.json`), and C++ `std::shared_ptr`/`std::mutex`/`malloc`/`realloc`/`throw` inside `hot_path: true` modules.
- **Verified during implementation & headless tests:** reverse-Z `[1..0]` depth (reject `[0..1]` linear 3D depth), flat/archetype DOD layouts (reject `GameObject` inheritance trees), and hot-path zero-alloc arena assertions in Rust/Zig/C#.
