# ARCHITECTURE_PLAN — `engine-architect` + `engine-builder`

Status: **normative** for the build of both skills (2026-12-11). Supersedes `game-engine-guru/` as a
*skill*; `game-engine-guru/` stays on disk untouched and is used only as a parts bin (§4).

The system splits the job the legacy skill tried to do in one router:

| Skill | Owns | Never does |
| --- | --- | --- |
| `engine-architect` | Host + provider discovery, genre inference, scope challenge, ADRs, the `.engine/` contract, the compiled **M0 walking skeleton**, brown-field **adoption**, Day-2 **extend**, **fallback escalation** | Implements M1+ subsystems |
| `engine-builder` | One milestone per sprint (M1..M_FINAL): load only the named blueprints, implement, test, run `scripts/verify.py`, commit evidence or roll back | Changes `profile.json`, rewrites ADRs, edits milestones beyond the fields `builder_ctl.py` owns |

Both work **green-field** (empty repo → `init`) and **brown-field** (existing engine/game repo →
`adopt`, characterization-first, ratchet gates, strangler seams). See §6.

---

## 1. 2026 research conclusions (sourced)

Research date 2026-12-11. "Confirmed" = found in a primary or release source during this build;
"unconfirmed" items are written into the skills as *probe-then-decide*, never as facts.

### 1.1 Chosen default per scale tier

| Area | tier1_indie | tier2_aa | tier3_aaa | Rejected alternatives (1 line each) |
| --- | --- | --- | --- | --- |
| Platform / window / input / gamepad haptics | **SDL3 3.4.x** | SDL3 3.4.x | SDL3 (desktop) + native PAL per console | GLFW: window+input only, no audio/haptics/GPU layer, so a second library is always needed; fine for tools |
| GPU abstraction | **SDL_GPU** (Vulkan/D3D12/Metal backends) | SDL_GPU, or own HAL when GPU-driven/bindless is a slice requirement | **Own capability-queried HAL** over D3D12 (Agility SDK) + Vulkan 1.3/1.4 + Metal 3 | bgfx: mature, but hides barriers/bindless/async queues that tier2/3 need to own; acceptable tier1 alternative only |
| Shader language / compiler | **Slang** → SPIR-V / DXIL / MSL (one compiler) | Slang | **HLSL 2021 + DXC** (SM 6.6 bindless baseline; SM 6.8 Work Graphs optional) → DXIL + SPIR-V; MSL via Metal Shader Converter or SPIRV-Cross; Slang permitted per ADR | GLSL as source of truth: no DXIL path, weakest module story |
| ECS / world storage | Flat SoA or **EnTT 3.16** sparse sets | EnTT (groups) or **Flecs 4.1** | **Custom 16 KB-chunk archetype ECS** (Flecs 4.1 as the buy option) | OOP GameObject hierarchy: fights cache, parallelism, change detection |
| Physics | **Box2D v3.2** (2D) / custom grid for bullets | Box2D v3.2 or **Jolt 5.x** | Jolt 5.x (`CROSS_PLATFORM_DETERMINISTIC` when lockstep) | PhysX 5: GPU features don't help determinism or CPU-only CI; Bullet: low maintenance velocity |
| Navigation | Grid A* / flow fields | Flow fields + ORCA (RTS) / **Recast/Detour** (3D) | Recast/Detour + tiled streaming | Hand-rolled 3D navmesh builder: years of edge cases Recast already solved |
| Meshes / glTF | **cgltf** + **meshoptimizer 1.0** | same | same + `clusterlod.h` cluster DAG | Assimp at runtime: heavy, non-deterministic import surface (allowed offline only) |
| Textures | PNG → **KTX2** (BC7 / ASTC via KTX-Software 4.4, Basis Universal) | same | same + DirectStorage 1.4 (GDeflate low latency, Zstd ratio) | DDS-only pipeline: no ASTC/mobile path, no supercompression |
| Materials interchange | **OpenPBR 1.1** parameters (JSON) | OpenPBR 1.1 / MaterialX 1.39 `.mtlx` | MaterialX 1.39 graph + OpenPBR 1.1 surface | Vendor-specific material formats as engine input: lock-in |
| Audio | **miniaudio 0.11.x** | miniaudio + own DSP DAG | Own DSP DAG or middleware seam (licensed) | Engine depending on middleware at M0: licence + CI friction |
| Dev UI | **Dear ImGui 1.92.x** (dev only) | same | same + ImGuizmo | Shipping HUD in ImGui: no focus navigation/DPI/HDR paper-white contract |
| XR | — | **OpenXR 1.1** | OpenXR 1.1 | Vendor SDKs as the primary API: OpenXR 1.1 covers the runtimes |
| Build / packages | **CMake ≥ 3.28** (current 4.2.x), `CMakePresets.json`, **vcpkg manifest mode** + `builtin-baseline` | same | same + distributed build cache | Conan 2: solid, but a second CMake integration model; choose only where an org binary remote is mandated |
| GPU-less CI | CPU reference rasterizer (M0) → **Mesa lavapipe** + `VK_LAYER_KHRONOS_validation` (+ sync validation) | same; **WARP** + `ID3D12Debug`/`ID3D12InfoQueue` on Windows | same + nightly hardware runners | "Skip GPU tests in CI": leaves barrier/sync bugs to QA |
| XR CI | `NullXRBackend` simulated stereo | NullXR + **Monado** (`XR_MND_headless`, simulated HMD) when present | same | Requiring a physical HMD for any gate |

### 1.2 Evidence notes (what was confirmed, what stays volatile)

- **SDL 3.4.0** shipped 2026-01-01; GPU-API/2D-renderer interop (`SDL_CreateGPURenderer`),
  `SDL_GetGPUDeviceProperties`; 3.4.x maintenance continues. Sources: [SDL 3.4.0 announcement](https://discourse.libsdl.org/t/announcing-sdl-3-4-0/65438), [gamefromscratch](https://gamefromscratch.com/sdl-3-4-released/).
- **Shader Model 6.9 retail** with Agility SDK 1.619 + DXC 1.9.2602 (2026-02-26): long vectors, 16-bit
  specials, required 16/64-bit wave ops, DXR 1.2 HLSL. **Mesh nodes in Work Graphs: not confirmed retail**
  → skills treat Work Graphs (SM 6.8) as optional and mesh nodes as preview-only. A later Agility SDK lists
  SM 6.10 as retail (landing page, Dec 2026) — volatile, probe. Sources: [DirectX blog SM 6.9](https://devblogs.microsoft.com/directx/shader-model-6-9-retail-and-more/), [mesh nodes preview](https://devblogs.microsoft.com/directx/d3d12-mesh-nodes-in-work-graphs/), [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility).
- **Slang** is Khronos-hosted (initiative launched 2024-11), monthly `v2026.x` releases; SPIR-V and
  HLSL/DXIL mature, Metal labelled experimental on the project page → tier3 keeps HLSL+DXC primary.
  Sources: [Khronos Slang initiative](https://www.khronos.org/news/permalink/khronos-group-launches-slang-initiative-hosting-open-source-compiler-contributed-by-nvidia), [Slang releases](https://github.com/shader-slang/slang/releases), [Standardizing HLSL](https://devblogs.microsoft.com/directx/standardizing-hlsl/).
- **Box2D** v3.1 (2025-04), v3.2 (2026-10: joint local frames, invalid input rejected in release, CMake presets). [Box2D 3.1](https://box2d.org/posts/2025/04/box2d-3.1), [docs 3.2](https://box2d.org/documentation).
- **Jolt** 5.x: deterministic simulation always on since 5.7 (same binary/platform); cross-platform
  determinism requires `CROSS_PLATFORM_DETERMINISTIC` (~8% cost) and Jolt's own trig/sort. [Release notes](https://jrouwe.github.io/JoltPhysics/md__docs_2_release_notes.html), [build docs](https://raw.githubusercontent.com/jrouwe/JoltPhysics/master/Build/README.md).
- **OpenPBR 1.1** current (Aug 2025 companion paper), examples on MaterialX 1.39. [arXiv 2512.23696](https://arxiv.org/abs/2512.23696v1), [MaterialX PBR spec](https://github.com/AcademySoftwareFoundation/MaterialX/blob/main/documents/Specification/MaterialX.PBRSpec.md).
- **meshoptimizer 1.0** (2025-12-09): stable API/ABI; `clusterlod.h` for Nanite-style cluster LOD. [zeux.io](https://zeux.io/2025/12/09/meshoptimizer-v1/).
- **EnTT 3.16.0** (2025-11), **Flecs 4.1.x**. [EnTT releases](https://www.github.com/skypjack/entt/releases), [Flecs releases](https://github.com/SanderMertens/flecs/releases).
- **KTX-Software 4.4** (KTX spec rev 4 alignment; legacy tools removed in 4.5); **Basis Universal 2.x** incl. UASTC HDR 4x4/6x6. [KTX 4.4](https://github.com/KhronosGroup/KTX-Software/discussions/1006), [basis_universal README](https://sources.debian.org/src/basis-universal/2.0.2-3/README.md).
- **Dear ImGui 1.92.x** dynamic fonts (needs `ImGuiBackendFlags_HasTextures`); 1.92.8 2026-05-12. [FONTS.md](https://sources.debian.org/src/imgui/1.92.2b%2Bds-1/docs/FONTS.md).
- **miniaudio** 0.11.25 (2026-03); 0.12 will split into `.c/.h`. [releasealert](https://releasealert.dev/github/mackron/miniaudio).
- **DirectStorage 1.4** GA 2026-12-01 with Zstd + GACL; GDeflate retained (lower latency). [DirectX blog](https://devblogs.microsoft.com/directx/directstorage-1-4-release-adds-support-for-zstandard/).
- **CMake 4.2** (2025-12, 4.2.x patches), `CMAKE_CXX_STDLIB_MODULES_JSON` for `import std`. Floor stays
  3.28 (first release with stable C++20 module scanning; this build host has 3.28.3). [CMake 4.2 notes](https://cmake.org/cmake/help/v4.2/release/4.2.html).
- **vcpkg**: `x-gha` binary cache provider obsolete since 2025-06 → NuGet/GitHub Packages or files cache. [What's new June 2025](https://devblogs.microsoft.com/cppblog/whats-new-in-vcpkg-june-2025/).
- **Mesa lavapipe**: Vulkan 1.3 conformant, exposes 1.4 core extensions; Mesa 26.x; headless WSI fixes; CI-without-GPU is a primary use case. [Mesa 26.0.0](https://docs.mesa3d.org/relnotes/26.0.0.html), [lavapipe talk](https://www.slideshare.net/slideshow/current-state-of-lavapipe-mesa-s-software-renderer-for-vulkan/276099337).
- **Sync validation**: enable via `VK_EXT_layer_settings` (`VK_EXT_validation_features` deprecated) or
  `vk_layer_settings.txt` → `khronos_validation.enables = VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT`. [syncval_usage.md](https://sources.debian.org/src/vulkan-validationlayers/1.4.341.0-1/docs/syncval_usage.md).
- **OpenXR**: 1.1 spec; `XR_MND_headless` (Monado) for sessions without compositor; Monado simulated
  driver passes CTS; `XR_EXT_conformance_automation` drives scripted input. [OpenXR 1.1 spec](https://registry.khronos.org/OpenXR/specs/1.1-khr/html/xrspec.html), [Monado](https://monado.freedesktop.org/), [CTS usage](https://registry.khronos.org/OpenXR/conformance/cts_usage.html).
- **Long-running agent harness**: initializer agent + JSON feature list whose only mutable field is
  pass/fail + progress log + git commit per unit of work; one feature at a time. Mapped onto
  `engine-architect` (initializer), `milestones.json` (feature list, mutable fields owned by
  `builder_ctl.py`), `.engine/progress.md`, one commit per milestone. [Anthropic engineering](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents).

### 1.3 Legacy claims flagged as outdated or volatile

| Legacy claim (`game-engine-guru`) | Verdict | New home |
| --- | --- | --- |
| "SM 6.9 preview Mesh Nodes" | SM 6.9 retail without confirmed mesh nodes | `frame-graph-and-gpu-driven.md` fallback chain marks mesh nodes *preview, probe* |
| "DirectStorage 1.4 adds a Zstandard path" | Now GA (2026-12-01) | `assets-providers-and-cooker.md` |
| "Jolt … deterministic" | Same-binary determinism always on; cross-platform needs CMake option | `math-physics-and-determinism.md` |
| "EASTL over std:: containers" (contradicts its own container-policy bullet) | Dropped as default; evidence-driven container policy | `core-memory-and-cpp23.md` |
| "Editor must feature agentic AI hooks" | Dogma, removed | — |
| Motion matching / VSM / virtual geometry / ReSTIR as defaults | Tier3-only, capability-gated | tier tables in blueprints |
| AAA-for-everything framing | Replaced by genre inference + scale tiers | `genre-inference-matrix.md` |
| Named sibling skills for material math / terrain | Replaced by capability roles `pbr_math`, `terrain_world` bound at runtime | `capability-and-skill-discovery.md` |
| GoogleTest as unconditional default | M0 uses an in-repo zero-dependency harness (hermetic first build); GoogleTest via vcpkg from M1 by ADR | `verification-profiling-and-ci.md` |

---

## 2. File trees

```
engine-architect/
├── SKILL.md                                  # router ≤120 lines: autonomous | co-architect | adopt (brown-field) | extend | escalate
├── references/                               # protocol guides, 80–170 lines each
│   ├── reference-architecture.md               # how to PRUNE the catalog instead of re-researching
│   ├── genre-inference-matrix.md
│   ├── decision-matrices-and-fallbacks.md
│   ├── evolutionary-seams-and-m0.md
│   ├── capability-and-skill-discovery.md
│   ├── co-architect-protocol.md
│   ├── brownfield-adoption.md
│   ├── host-framework-cooperation.md       # adapt to a host repo's own agent roles, path rules, config, process
│   └── extend-and-escalation.md
├── scripts/
│   ├── architect_ctl.py                      # stdlib CLI: probe-host, discover-providers, discover-host, infer, init, adopt, validate, new-adr, extend, escalate, gen-verify, record-m0
│   └── tests/test_architect_ctl.py           # unittest
└── assets/
    ├── schemas/*.schema.json                 # 5 schemas, byte-identical copy in engine-builder
    ├── catalog/engine-reference-architecture.json  # ~30 modules: layer, deps, seams, include rules, tier defaults, dated pins
    ├── catalog/catalog.schema.json
    ├── templates/adr-template.md
    ├── templates/progress-template.md
    └── m0_skeleton/                          # compiled walking skeleton, copied by `init`
        ├── CMakeLists.txt  CMakePresets.json  vcpkg.json  .clang-tidy  .gitignore
        ├── cmake/{EngineWarnings,EngineSanitizers,EngineLayering}.cmake
        ├── engine/platform/                  # target engine_pal   (rank 0) — the ONLY place for OS/compiler #if
        ├── engine/core/                      # target engine_core  (rank 1)
        ├── engine/{input,renderer,audio,xr}/ # target engine_systems (rank 2) — seams + Null backends + CPU reference renderer
        ├── engine/{ecs,sim}/                 # target engine_world (rank 3) — world storage, LWC, fixed step, extraction
        ├── game/src/                         # target engine_app   (rank 4) — headless host / vertical-slice executable
        ├── tests/{harness,unit,integration,golden,replays}/
        ├── tools/validators/{verify_image_diff/,asset_lint.py,layering_lint.py}
        ├── tools/asset-pipeline/procedural_assets.py
        └── scripts/verify.py                 # headless gate runner, reads .engine/milestones.json + host-conventions

engine-builder/
├── SKILL.md                                  # router ≤120 lines: entry guard, sprint loop, forbidden patterns
├── references/
│   ├── sprint-loop-protocol.md               # 80–170
│   ├── verification-gates.md                 # 80–170
│   ├── brownfield-execution.md               # 80–170
│   ├── host-cooperation.md                   # 80–170: delegate to host roles, obey host rules/DoD/commit policy
│   └── blueprints/                           # 16 single-domain blueprints, 200–450 lines each
│       ├── core-memory-and-cpp23.md          ├── jobs-and-threading.md
│       ├── world-ecs-and-lwc.md              ├── hal-rhi-and-shaders.md
│       ├── frame-graph-and-gpu-driven.md     ├── rendering-2d-and-3d.md
│       ├── math-physics-and-determinism.md   ├── input-haptics-and-xr.md
│       ├── networking-and-multiplayer.md     ├── navigation-ai-and-crowds.md
│       ├── animation-2d-and-3d.md            ├── audio-and-spatial-dsp.md
│       ├── ui-text-and-hud.md                ├── assets-providers-and-cooker.md
│       ├── gameplay-scripting-and-editor.md  └── verification-profiling-and-ci.md
├── scripts/
│   ├── builder_ctl.py                        # stdlib CLI: status, next, start, record-pass, record-fail, brief, preflight, log, validate
│   └── tests/test_builder_ctl.py
└── assets/
    ├── schemas/*.schema.json                 # identical copy
    ├── templates/asset-request-brief.example.json
    ├── cpp/      module_template.h/.cpp, alloc_error.h, export.h, linear_allocator.h, tlsf_allocator.h, handle_pool.h, job_system.h, shader_interop.h, c_abi_bridge.h
    ├── shaders/  bindless_template.hlsl, bindless_template.slang, hzb_reduce.hlsl
    ├── csharp/   EditorBridge.cs
    └── python/   asset_cooker.py

validate_skills.py          # stdlib; line budgets, paths, vendor neutrality, invariants, CLI --help, unittests
VERIFICATION_REPORT.md      # 6 dry-runs + validator output
```

---

## 3. The `.engine/` contract (in the TARGET engine repository)

| File | Writer | Reader | Mutability |
| --- | --- | --- | --- |
| `.engine/host-capabilities.json` | `architect_ctl.py probe-host` (re-run by builder `preflight`) | both | regenerated each session |
| `.engine/content-providers.json` | `architect_ctl.py discover-providers` | builder (`brief`) | regenerated; `verified` flips after a lint round-trip |
| `.engine/profile.json` | architect only (`init`/`adopt`/`extend`/`escalate`) | both | ADR required for any change |
| `.engine/milestones.json` | architect creates/extends; builder mutates only `status`, `attempts`, `base_commit`, `evidence` | both | via the two CLIs only |
| `.engine/adr/ADR-XXXX-<slug>.md` | architect | both | append-only; superseded, never edited |
| `.engine/progress.md` | both | both | append-only session log |
| `.engine/host-conventions.json` | `architect_ctl.py discover-host` (run by `init`/`adopt`, re-run by builder `preflight`) | both | regenerated each session |
| `.engine/brownfield-scan.json` | `architect_ctl.py adopt` | both | regenerated on re-adopt |
| `.engine/pruning.json` | `architect_ctl.py init`/`adopt`/`prune --write` (catalog evaluation) | builder (`next` → `catalog_scope`) | regenerated from the profile; never hand-edited |
| `.engine/evidence/<M>.json` | `scripts/verify.py` | builder_ctl `record-pass` | per run |
| `.engine/briefs/AB-XXXX.json` | builder_ctl `brief` | provider, asset_lint | per request |
| `.engine/escalations/<M>.json` | builder_ctl `record-fail` (strike 3) | architect `escalate` | consumed |

**Formal schemas** (JSON Schema 2020-12, restricted keyword subset the stdlib validators implement:
`type, enum, const, required, properties, additionalProperties, items, minItems, maxItems,
uniqueItems, minimum, maximum, minLength, pattern, $ref(#/$defs/…), $defs`). Normative copies:
`engine-architect/assets/schemas/` ≡ `engine-builder/assets/schemas/` (validator enforces byte
equality). Minified listing in Appendix A.

Semantic checks the CLIs run on top of the schema: milestone ids unique; `depends_on` resolves and is
acyclic; `M0` first, `M_FINAL` last and depends (transitively) on all others; every
`content-providers` role ends in a `procedural_fallback` binding; `xr_mode != none` ⇔ `xr_targets`
non-empty; `world_scale == large_world_64bit` ⇒ `world-ecs-and-lwc` is required by some milestone;
`determinism != none` ⇒ some milestone gates `replay`; `origin == brownfield` ⇔ `brownfield` block
present; `profile.engine_name == milestones.engine_name`; `attempts ≤ max_attempts == 3`.

Capability roles: `mesh_3d, skeletal_anim_3d, texture_paint_3d, material_pbr, sprite_2d, audio_sfx,
terrain_world, pbr_math`. Gates: `configure, build, unit, sanitizers, tsan, replay, asset_lint, visual,
gpu_validation, xr_stereo, perf, ratchet`.

---

## 4. Parts-Bin Harvest Map (`game-engine-guru` → new files)

Anti-degradation rule: the **must-survive invariants** column is checked mechanically by
`validate_skills.py` (token presence in the destination file).

| Legacy source (section) | Destination | Must-survive invariants (verbatim tokens) |
| --- | --- | --- |
| SKILL: Mindset, DOD vs SOLID | builder `SKILL.md` (stance), `core-memory-and-cpp23.md` | profiler is the dividing line; DOD hot / SOLID cold |
| SKILL: Eight principles, layering diagram | architect `evolutionary-seams-and-m0.md` | one-way layers; `#ifdef` only in `engine_pal` |
| SKILL: Three-tier memory; CPP23 Smart pointers; `linear_allocator_template.h` | `core-memory-and-cpp23.md`, `assets/cpp/linear_allocator.h`, `tlsf_allocator.h` | `Persistent`/`Frame`/`Scratch`, TLSF, `HOT_PATH_SCOPE`, `Handle<`, `StrongID<`, `ScopedMarker` |
| CPP23_26: expected, deducing this, mdspan, stacktrace, if consteval, C++26 gates, modules, concepts, coroutines | `core-memory-and-cpp23.md` | `std::expected`, `__cpp_lib_stacktrace`, `__cpp_impl_reflection`, `__cpp_contracts`, `__cpp_lib_senders`, "Pattern matching is not in C++26" |
| TESTING: assertion tiers, crash, degradation | `core-memory-and-cpp23.md`, M0 `engine/core/assert.h` | `DEV_ASSERT`, `SHIP_ASSERT`, `FATAL_ASSERT` |
| JOB_SYSTEM: deques, counters, fibers, Wait ban, I/O, false sharing, determinism, lock-free | `jobs-and-threading.md`, `assets/cpp/job_system.h` | Chase-Lev, `std::hardware_destructive_interference_size`, 64/128 padding, `Wait()` ban in render path, single-thread debug mode, Vyukov |
| ECS: archetypes, hybrid sparse, chunks, graph, handles, queries, ECB, versioning, scheduling, Gameplay vs Visual ECS | `world-ecs-and-lwc.md`, `assets/cpp/handle_pool.h` | 16 KB chunk, ECB deterministic merge, `Changed<T>`, generation+slot |
| CROSS_PLATFORM: HAL/GAL, Vulkan/DX12/Metal backends, shader cross-compile; `shader_interop_template.h`; `bindless_shader_template.hlsl` | `hal-rhi-and-shaders.md`, `assets/cpp/shader_interop.h`, `assets/shaders/bindless_template.{hlsl,slang}` | 16-byte row rule, no `bool`, float3 trap, `static_assert(offsetof`, `-Zpr`, `ResourceDescriptorHeap`, `NonUniformResourceIndex` |
| FRAME_GRAPH: setup/compile/execute, aliasing, barriers, async compute, GPU-driven, two-phase HZB, Work Graphs, multi-queue, validation | `frame-graph-and-gpu-driven.md`, `assets/shaders/hzb_reduce.hlsl` | aliasing barrier, per-subresource state, timeline fence monotonic, readers *and* writers, `ExecuteIndirect`, reverse-Z HZB `min` reduction, two-phase |
| RENDERING: deferred/forward+/adaptive, reverse-Z, CPU↔GPU layout, OpenPBR, GI, shadows, lighting, virtual geometry, post, volumetrics, special surfaces, particles, neural, tonemap; SKILL 2D section | `rendering-2d-and-3d.md` | reverse-Z 4 steps (`GREATER_EQUAL`, clear 0, near/far swap, float32 depth), froxels, sprite batching, chunked tilemaps, 1D shadow map, AgX |
| PHYSICS: math lib, spatial, culling, integration, collision, sim, curves, dual quats, determinism | `math-physics-and-determinism.md` | `-ffp-contract=off`, `/fp:strict`, no FMA cross-platform, Gaffer accumulator, xxhash3 state hash |
| NETWORKING: models, rollback, replication, prediction, lag comp, interest, transport, meshing, security | `networking-and-multiplayer.md` | 8 frames @60 Hz = 133.33 ms, snapshot+resim, hysteresis, server authority |
| ANIMATION: graph, motion matching, IK, procedural, cloth/hair, facial, skinning, ACL, crowds | `animation-2d-and-3d.md` | two-bone analytic, FABRIK, dual-quaternion, ACL smallest-three, 64-thread skinning |
| AUDIO: architecture, spatialization, propagation, materials, voices, mixing, streaming, multi-listener | `audio-and-spatial-dsp.md` | push-based DSP DAG, voice stealing, de-click fade, HRTF, ambisonics, sidechain ducking |
| ASSET_PIPELINE: DDC, textures, meshes, shader compile, GPU decompression, audio, hot-reload, farm, validation; `asset_cooker_template.py` | `assets-providers-and-cooker.md`, `assets/python/asset_cooker.py` | BLAKE3 key = input bytes + params + tool version, BC7/ASTC, meshoptimizer, GDeflate, fence-gated hot-reload |
| EDITOR: C ABI, UI frameworks, inspector, undo/redo, prefab, live editing, gizmos, Python tooling; `editor_bridge_template.cs` | `gameplay-scripting-and-editor.md`, `assets/cpp/c_abi_bridge.h`, `assets/csharp/EditorBridge.cs` | `extern "C"`, `noexcept`, `ENGINE_API`, `SafeHandle`, `CompoundCommand`, `ComponentTraits`, stable GUID |
| PERFORMANCE: budget, latency pipeline, CPU/GPU/memory/threading opt, `PROFILE_SCOPE`, Tracy, regression, draw calls | `verification-profiling-and-ci.md`, `input-haptics-and-xr.md` (latency) | `1000 / target_fps`, `PROFILE_SCOPE`, Tracy, Mann-Whitney U, `FRAMES_IN_FLIGHT` |
| TESTING: TDD, GoogleTest, coverage, degenerate, integration, visual, perf, deterministic, sanitizers, static analysis, build | `verification-profiling-and-ci.md`, builder `verification-gates.md`, M0 tests | degenerate inputs (zero, empty, NaN, INT_MAX), SSIM, FLIP, ASAN/UBSAN/TSAN, audited suppressions, `-Werror`/`/WX` |
| SOURCES_AND_VERSIONING | per-blueprint "Sources (verified 2026-12)" sections | — |
| `engine_module_template.h/.cpp` | `assets/cpp/module_template.{h,cpp}` | `static_assert(std::is_trivially_copyable_v`, `std::expected` |
| `architecture_decision_record.md` | `engine-architect/assets/templates/adr-template.md` | Status/Context/Decision/Consequences + **Fallback** + Performance Impact + Platform matrix |
| Forbidden Patterns table, Code Review Stance, Validation Checklist | builder `SKILL.md`, `verification-gates.md` | all 13 rows |
| SKILL "When NOT to use" / scope stance | architect `co-architect-protocol.md` | use-an-existing-engine criteria |

---

## 5. Genre inference (data table encoded in `architect_ctl.py`, prose in `genre-inference-matrix.md`)

| genre id | keywords (any) | dim | tier | tick Hz | fps | determinism | world_scale | xr | net | key blueprints beyond core |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `2d_platformer` | platformer, metroidvania, pixel | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, physics(Box2D), animation, audio, ui |
| `2d_bullet_hell_roguelike` | bullet hell, shmup, roguelike, roguelite, twin-stick | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering (sprite batch), math (grid broadphase), audio, ui |
| `2d_rollback_fighter` | fighting, fighter, rollback, ggpo | 2d | 1 | 60 | 60 | lockstep_cross_platform | fp32 | none | rollback P2P | input (buffering), networking, math (fixed-point/strict FP), animation |
| `2_5d_isometric_arpg` | isometric, arpg, action-rpg, diablo-like, 2.5d | 2_5d | 2 | 30 | 60 | replay_same_binary | fp32 | none | optional | rendering, navigation, animation, assets |
| `3d_rts_mass_units` | rts, real-time strategy, units, 10,000 | 3d | 2 | 30 | 60 | lockstep_cross_platform | fp32 | none | lockstep | jobs, ecs, navigation (flow+ORCA), frame-graph, networking |
| `3d_competitive_shooter` | shooter, fps, arena, tactical shooter | 3d | 2 | 64 | 144 | replay_same_binary | fp32 | none | server-auth + prediction + lag comp | networking, physics, input, frame-graph |
| `3d_open_world_rpg` | open world, open-world, aaa, rpg | 3d | 3 | 30 | 60 | none | **64-bit** | none | none (seam) | everything incl. frame-graph, LWC streaming, editor |
| `3d_action_adventure` | third-person, action-adventure, souls | 3d | 2 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, animation, physics |
| `vr_physics_action` | vr, openxr, quest, pcvr, 6dof | 3d | 2 | 90 | 90 | replay_same_binary | fp32 | standalone/pcvr/hybrid | none | input-haptics-and-xr, physics (Jolt), rendering (Forward+ MSAA multiview) |
| `racing_sim` | racing, driving, kart | 3d | 2 | 120 | 60 | replay_same_binary | fp32 (64 if > 10 km) | none | optional | physics, input (FFB), audio |
| `mmo_online_world` | mmo, mmorpg, server meshing, persistent world | 3d | 3 | 20 | 60 | none | 64-bit | none | server-auth + interest mgmt | → **co-architect pushback unless team ≥ 30** |
| `puzzle_casual` | puzzle, casual, match-3, card | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, ui, audio |
| `2d_arcade` | arcade, maze, pac-man, breakout, asteroids, space invaders (snake, retro weak) | 2d | 1 | 60 | 60 | replay_same_binary | fp32 | none | none | rendering, audio, ui |

Scope rules (`scope_assessment.verdict`): `use_existing_engine` when (tier3 or mmo) and team < 10, or
when requested features ⊇ {virtual geometry, ReSTIR, server meshing} and team-months < 120;
`reduce_scope` when tier3 and team < 30; else `proceed`.

## 6. Brown-field design (both skills)

- `architect_ctl.py adopt --root R` scans an existing repository **without modifying source**: build
  system (CMake/Premake/Meson/MSBuild/Bazel), C++ standard, existing deps (vcpkg/conan/submodules/
  `FetchContent`), third-party libs by include fingerprint, test dirs, platform `#ifdef` leaks outside
  platform dirs, upward includes (layering), warning flags. Writes `.engine/brownfield-scan.json`, a
  draft `profile.json` with `origin: brownfield` + `brownfield.baseline`, ADR-0001 *"Adopt existing
  architecture as baseline"* (inherited decisions recorded as `Accepted (inherited)`), and milestones
  starting with **M0 = "Adoption harness"**: characterization tests + `scripts/verify.py` wrapping the
  existing build + baseline ratchet; *no skeleton is copied over existing code*.
- `ratchet` gate: warnings, platform-`#ifdef` leaks, layering violations, failing tests and sanitizer
  suppressions may only go **down**; new/touched targets get full `-Werror`.
- Builder in brown-field: characterization test before modifying legacy behaviour; strangler seams
  (new interface beside old, route callers, delete old); never reformat untouched files; respect the
  repo's existing conventions unless an ADR changes them; `protected_paths` are read-only.

## 7. Host-framework cooperation (automatic, vendor-neutral)

Target repositories may already run their **own agent framework**: a roster of role agents
(`.claude/agents/*.md` with `name`/`description`/`tools` frontmatter), path-scoped rules
(`.claude/rules/*.md` with `paths:` globs), a config file (`project.yaml`) holding engine name, code/test
roots, build/test commands, ADR directory, automation mode and performance targets, an instruction file
(`AGENTS.md`/`CLAUDE.md`) with a *Definition of Done* and *Must not* lists, a change-proposal directory,
a session checkpoint file, and hooks. The skills never name such a framework; `architect_ctl.py
discover-host` detects these artifacts generically and writes `.engine/host-conventions.json`.

Precedence: **host process rules win** (who may write, when to commit, how changes are approved,
where ADRs live, which commands build/test); **engineering rules: stricter wins** (host rule ∪ skill
forbidden patterns ∪ host DoD ∪ milestone gates). The skills never edit the host's `.claude/`,
instruction files or hooks, and never bypass hooks (`--no-verify` is forbidden).

| Host artifact | Effect |
| --- | --- |
| `modes.automation` = collaborative / guided / autonomous | effective autonomy = min(requested, host): write gates `ask_all` / `ask_major` / `auto`; `commit_policy` `ask` unless host is autonomous; instruction-file phrases forbidding unrequested commits force `ask` |
| `docs.adr_dir` / existing `ADR-NNNN-*.md` | ADRs go to the host directory with the next free number; inherited ADRs referenced, never duplicated |
| `engine.code_root`, `engine.test_root`, `commands.build`, `commands.test` | brown-field `verify.py` wraps the host commands; module-local tests honoured |
| role roster | blueprint → role binding by description keywords (`role_bindings`), review roles (architecture, qa, security, performance); builder delegates implementation of a milestone's blueprint to the bound role as a subagent and keeps the gates itself |
| path rules | before writing a file, load every host rule whose glob matches it |
| change-proposal dir | new milestones/ADRs from `extend` are drafted as a host change proposal and wait for approval |
| session checkpoint | one status line appended per milestone transition |
| Definition of Done heading | appended to every milestone's acceptance |
| content-capable roles | may be bound as `agent_role` content providers (priority below skills/MCP/CLI, above `procedural_fallback`) |

The greenfield skeleton uses the widely used `engine/<module>/{include,src}` + `game/src` + `tests/` +
`tools/validators` layout, so path-scoped host rules and owner tables match it without remapping.

## 8. Fan-out plan used to build this

| Lane | Output | Verified by |
| --- | --- | --- |
| H | host-framework cooperation (both refs; `discover-host` in B; policy handling in C) | tests on a synthetic host framework + dry-runs on real host repos |
| A | `engine-architect/assets/m0_skeleton/**` (compiles g++13 + clang18; asan/ubsan/tsan presets; verify.py) | real build + ctest + verify.py |
| B | `architect_ctl.py` + tests + templates | unittest + 6 scenario dry-runs |
| C | `builder_ctl.py` + tests + brief example | unittest incl. real-git 3-strike rollback |
| G | reference-architecture catalog (data + schema + guide) — added after user review: prune, don't re-research | schema + coverage checks |
| D | architect references (8) | line budget + path + vendor checks |
| E1–E4 | 16 blueprints | line budget + invariant tokens |
| F | builder references (3) + `assets/{cpp,shaders,csharp,python}` | check 11: every C++ asset compiled as a TU inside the M0 include tree (g++ and clang++), ABI/interop/TSAN probes, `EditorBridge.cs` built when dotnet is present; `python -m py_compile` |
| lead | both `SKILL.md`, `validate_skills.py`, integration, `VERIFICATION_REPORT.md` | validator 100% |

---

## Appendix A — schemas (minified; normative files in `assets/schemas/`)

### `asset-request-brief.schema.json`

```json
{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"engine-contract/asset-request-brief.schema.json","title":"Asset Request Brief","description":"Tool-agnostic content request handed to whichever provider is bound to the role. The provider must write target_path and nothing else under assets/raw/.","type":"object","additionalProperties":false,"required":["schema_version","brief_id","milestone","role","provider_id","target_path","format","conventions","color_spaces","budgets","acceptance","lint_cmd"],"properties":{"schema_version":{"const":1},"brief_id":{"type":"string","pattern":"^AB-[0-9]{4}$"},"milestone":{"type":"string","pattern":"^M([0-9]+|_FINAL)$"},"role":{"enum":["mesh_3d","skeletal_anim_3d","texture_paint_3d","material_pbr","sprite_2d","audio_sfx","terrain_world","pbr_math"]},"provider_id":{"type":"string","minLength":1},"target_path":{"type":"string","pattern":"^assets/raw/[A-Za-z0-9_./-]+$"},"format":{"enum":["glb","gltf","mtlx","openpbr_json","png","exr","wav","ttf","otf","atlas_json","heightfield_exr","reference_formula"]},"source_project_dir":{"type":"string","pattern":"^art_source/"},"conventions":{"type":"object","additionalProperties":false,"required":["up_axis","forward_axis","handedness","unit_meters","normal_map_y","tangent_space"],"properties":{"up_axis":{"const":"+Y"},"forward_axis":{"enum":["-Z","+Z"]},"handedness":{"const":"right"},"unit_meters":{"const":1.0},"normal_map_y":{"enum":["+Y_opengl","-Y_directx"]},"tangent_space":{"const":"mikktspace"}}},"color_spaces":{"type":"object","additionalProperties":{"enum":["srgb","linear"]}},"budgets":{"type":"object","additionalProperties":false,"properties":{"max_triangles":{"type":"integer","minimum":1},"max_bones":{"type":"integer","minimum":1,"maximum":1024},"max_influences":{"enum":[4,8]},"texel_density_px_per_m":{"type":"number","minimum":1},"resolution":{"type":"array","items":{"type":"integer","minimum":1,"maximum":16384},"minItems":2,"maxItems":2},"sample_rate_hz":{"enum":[44100,48000]},"channels":{"enum":[1,2]},"duration_s":{"type":"number","minimum":0}}},"acceptance":{"type":"array","items":{"type":"string","minLength":1},"minItems":1},"lint_cmd":{"type":"string","minLength":1},"notes":{"type":"string"}}}
```

### `content-providers.schema.json`

```json
{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"engine-contract/content-providers.schema.json","title":".engine/content-providers.json","description":"Capability-role -> provider bindings. Providers are discovered, never hardcoded. Every role ends in procedural_fallback.","type":"object","additionalProperties":false,"required":["schema_version","discovered_utc","sources_scanned","roles"],"properties":{"schema_version":{"const":1},"discovered_utc":{"type":"string","minLength":1},"sources_scanned":{"type":"object","additionalProperties":false,"required":["skills_dirs","mcp_manifest","cli_candidates"],"properties":{"skills_dirs":{"type":"array","items":{"type":"string"},"minItems":0},"mcp_manifest":{"type":["string","null"]},"cli_candidates":{"type":["string","null"]}}},"roles":{"type":"object","additionalProperties":false,"required":["mesh_3d","skeletal_anim_3d","texture_paint_3d","material_pbr","sprite_2d","audio_sfx","terrain_world","pbr_math"],"properties":{"mesh_3d":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"skeletal_anim_3d":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"texture_paint_3d":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"material_pbr":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"sprite_2d":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"audio_sfx":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"terrain_world":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}},"pbr_math":{"type":"object","additionalProperties":false,"required":["bindings"],"properties":{"bindings":{"type":"array","items":{"$ref":"#/$defs/binding"},"minItems":1}}}}}},"$defs":{"binding":{"type":"object","additionalProperties":false,"required":["provider_id","kind","locator","priority","formats_out","verified","evidence"],"properties":{"provider_id":{"type":"string","pattern":"^[a-z0-9][a-z0-9_.:-]{0,80}$"},"kind":{"enum":["sibling_skill","mcp_tool","cli","agent_role","procedural_fallback"]},"locator":{"type":"string","minLength":1},"priority":{"type":"integer","minimum":0,"maximum":100},"formats_out":{"type":"array","items":{"enum":["glb","gltf","mtlx","openpbr_json","png","exr","wav","ttf","otf","atlas_json","heightfield_exr","reference_formula"]},"minItems":1},"verified":{"type":"boolean"},"evidence":{"type":"string"},"notes":{"type":"string"}}}}}
```

### `host-capabilities.schema.json`

```json
{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"engine-contract/host-capabilities.schema.json","title":".engine/host-capabilities.json","description":"What THIS machine can build and verify. Re-probed every session; never hand-edited.","type":"object","additionalProperties":false,"required":["schema_version","probed_utc","os","cpu","compilers","build_tools","shader_tools","package_managers","gpu","xr","sanitizers","tools","verification_backends"],"properties":{"schema_version":{"const":1},"probed_utc":{"type":"string","minLength":1},"os":{"type":"object","additionalProperties":false,"required":["name","version","arch"],"properties":{"name":{"enum":["linux","windows","macos","other"]},"version":{"type":"string"},"arch":{"enum":["x86_64","arm64","other"]}}},"cpu":{"type":"object","additionalProperties":false,"required":["logical_cores","cache_line_bytes","cache_line_source","simd"],"properties":{"logical_cores":{"type":"integer","minimum":1},"cache_line_bytes":{"enum":[32,64,128,256]},"cache_line_source":{"enum":["sysfs","sysctl","windows_api","arch_default"]},"simd":{"type":"array","items":{"type":"string"},"minItems":0}}},"compilers":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["id","path","version","cxx23","cxx23_probe"],"properties":{"id":{"enum":["gcc","clang","apple_clang","msvc","clang_cl"]},"path":{"type":"string","minLength":1},"version":{"type":"string"},"cxx23":{"type":"boolean"},"cxx23_probe":{"enum":["compiled","version_heuristic","not_checked"]}}},"minItems":0},"build_tools":{"type":"object","additionalProperties":false,"required":["cmake","ninja"],"properties":{"cmake":{"$ref":"#/$defs/tool"},"ninja":{"$ref":"#/$defs/tool"}}},"shader_tools":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["id","path","version"],"properties":{"id":{"enum":["slangc","dxc","glslangValidator","spirv-cross","spirv-val"]},"path":{"type":"string","minLength":1},"version":{"type":"string"}}},"minItems":0},"package_managers":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["id","path","version"],"properties":{"id":{"enum":["vcpkg","conan"]},"path":{"type":"string","minLength":1},"version":{"type":"string"}}},"minItems":0},"gpu":{"type":"object","additionalProperties":false,"required":["devices","software_rasterizers","vulkan_validation_layer","moltenvk"],"properties":{"devices":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","api","kind"],"properties":{"name":{"type":"string","minLength":1},"api":{"enum":["vulkan","d3d12","metal"]},"kind":{"enum":["discrete","integrated","software","unknown"]}}},"minItems":0},"software_rasterizers":{"type":"array","items":{"enum":["lavapipe","warp","swiftshader"]},"uniqueItems":true},"vulkan_validation_layer":{"type":"boolean"},"moltenvk":{"type":"boolean"}}},"xr":{"type":"object","additionalProperties":false,"required":["openxr_runtime","headless_capable"],"properties":{"openxr_runtime":{"type":["string","null"]},"headless_capable":{"type":"boolean"}}},"sanitizers":{"type":"object","additionalProperties":false,"required":["asan","ubsan","tsan","msan"],"properties":{"asan":{"type":"boolean"},"ubsan":{"type":"boolean"},"tsan":{"type":"boolean"},"msan":{"type":"boolean"}}},"tools":{"type":"object","additionalProperties":false,"required":["git","python","flip_cli"],"properties":{"git":{"type":"boolean"},"python":{"type":"string","minLength":1},"flip_cli":{"type":"boolean"}}},"verification_backends":{"type":"array","items":{"enum":["null","cpu_reference","lavapipe","warp","metal","native_vulkan","native_d3d12","null_xr","monado_headless"]},"minItems":1,"uniqueItems":true}},"$defs":{"tool":{"type":"object","additionalProperties":false,"required":["path","version","meets_min"],"properties":{"path":{"type":["string","null"]},"version":{"type":"string"},"meets_min":{"type":"boolean"}}}}}
```

### `host-conventions.schema.json`

```json
{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"engine-contract/host-conventions.schema.json","title":".engine/host-conventions.json","description":"What the HOST repository's own agent framework (roles, path rules, config, process, definition of done) requires. Discovered, never hardcoded; host rules win over skill defaults on process, stricter-wins on engineering.","type":"object","additionalProperties":false,"required":["schema_version","discovered_utc","framework_detected","instruction_files","config","policies","roles","role_bindings","review_roles","rules","process_skills","definition_of_done"],"properties":{"schema_version":{"const":1},"discovered_utc":{"type":"string","minLength":1},"framework_detected":{"type":"boolean"},"instruction_files":{"type":"array","items":{"type":"string"},"minItems":0},"config":{"type":"object","additionalProperties":false,"required":["file","engine_name","code_root","test_root","build_cmd","test_cmd","adr_dir","adr_glob","automation_mode","performance","platforms"],"properties":{"file":{"type":["string","null"]},"engine_name":{"type":["string","null"]},"code_root":{"type":["string","null"]},"test_root":{"type":["string","null"]},"build_cmd":{"type":["string","null"]},"test_cmd":{"type":["string","null"]},"adr_dir":{"type":"string","minLength":1},"adr_glob":{"type":"string","minLength":1},"automation_mode":{"enum":["collaborative","guided","autonomous","unknown"]},"performance":{"type":"object","additionalProperties":{"type":["number","string"]}},"platforms":{"type":"array","items":{"type":"string"},"minItems":0}}},"policies":{"type":"object","additionalProperties":false,"required":["write_policy","commit_policy","rollback_strategy","change_process","session_checkpoint","never_bypass_hooks"],"properties":{"write_policy":{"enum":["auto","ask_major","ask_all"]},"commit_policy":{"enum":["auto","ask"]},"rollback_strategy":{"enum":["stash_then_reset","reset_hard"]},"change_process":{"type":"object","additionalProperties":false,"required":["kind","path"],"properties":{"kind":{"enum":["none","proposal_dir"]},"path":{"type":["string","null"]}}},"session_checkpoint":{"type":["string","null"]},"never_bypass_hooks":{"const":true}}},"roles":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","file","description","domains"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$"},"file":{"type":"string","minLength":1},"description":{"type":"string"},"tools":{"type":"array","items":{"type":"string"},"minItems":0},"model":{"type":"string"},"domains":{"type":"array","items":{"enum":["core-memory-and-cpp23","jobs-and-threading","world-ecs-and-lwc","hal-rhi-and-shaders","frame-graph-and-gpu-driven","rendering-2d-and-3d","math-physics-and-determinism","input-haptics-and-xr","networking-and-multiplayer","navigation-ai-and-crowds","animation-2d-and-3d","audio-and-spatial-dsp","ui-text-and-hud","assets-providers-and-cooker","gameplay-scripting-and-editor","verification-profiling-and-ci","architecture","qa","security","performance","content"]},"uniqueItems":true}}},"minItems":0},"role_bindings":{"type":"object","additionalProperties":false,"required":["core-memory-and-cpp23","jobs-and-threading","world-ecs-and-lwc","hal-rhi-and-shaders","frame-graph-and-gpu-driven","rendering-2d-and-3d","math-physics-and-determinism","input-haptics-and-xr","networking-and-multiplayer","navigation-ai-and-crowds","animation-2d-and-3d","audio-and-spatial-dsp","ui-text-and-hud","assets-providers-and-cooker","gameplay-scripting-and-editor","verification-profiling-and-ci"],"properties":{"core-memory-and-cpp23":{"type":["string","null"]},"jobs-and-threading":{"type":["string","null"]},"world-ecs-and-lwc":{"type":["string","null"]},"hal-rhi-and-shaders":{"type":["string","null"]},"frame-graph-and-gpu-driven":{"type":["string","null"]},"rendering-2d-and-3d":{"type":["string","null"]},"math-physics-and-determinism":{"type":["string","null"]},"input-haptics-and-xr":{"type":["string","null"]},"networking-and-multiplayer":{"type":["string","null"]},"navigation-ai-and-crowds":{"type":["string","null"]},"animation-2d-and-3d":{"type":["string","null"]},"audio-and-spatial-dsp":{"type":["string","null"]},"ui-text-and-hud":{"type":["string","null"]},"assets-providers-and-cooker":{"type":["string","null"]},"gameplay-scripting-and-editor":{"type":["string","null"]},"verification-profiling-and-ci":{"type":["string","null"]}}},"review_roles":{"type":"object","additionalProperties":false,"required":["architecture","qa","security","performance"],"properties":{"architecture":{"type":["string","null"]},"qa":{"type":["string","null"]},"security":{"type":["string","null"]},"performance":{"type":["string","null"]}}},"rules":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["file","paths"],"properties":{"file":{"type":"string","minLength":1},"paths":{"type":"array","items":{"type":"string"},"minItems":0}}},"minItems":0},"process_skills":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","dir","purpose"],"properties":{"name":{"type":"string","minLength":1},"dir":{"type":"string","minLength":1},"purpose":{"enum":["adr","code_review","gate_check","story","test_setup","release","change_proposal","other"]}}},"minItems":0},"definition_of_done":{"type":"object","additionalProperties":false,"required":["file","heading"],"properties":{"file":{"type":["string","null"]},"heading":{"type":["string","null"]}}}}}
```

### `milestones.schema.json`

```json
{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"engine-contract/milestones.schema.json","title":".engine/milestones.json","description":"Ordered milestone DAG M0..M_FINAL. engine-builder may only change status, attempts, base_commit, evidence, fallback_history via builder_ctl.py.","type":"object","additionalProperties":false,"required":["schema_version","engine_name","milestones"],"properties":{"schema_version":{"const":1},"engine_name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{1,40}$"},"milestones":{"type":"array","items":{"$ref":"#/$defs/milestone"},"minItems":2}},"$defs":{"milestone":{"type":"object","additionalProperties":false,"required":["id","title","goal","status","depends_on","required_blueprints","required_capabilities","deliverables","gates","headless_check_cmd","attempts","max_attempts","base_commit","fallback_option","fallback_history","evidence"],"properties":{"id":{"type":"string","pattern":"^M([0-9]+|_FINAL)$"},"title":{"type":"string","minLength":1},"goal":{"type":"string","minLength":1},"status":{"enum":["pending","in_progress","done","failed","escalated","blocked","superseded"]},"owner_skill":{"enum":["engine-architect","engine-builder"]},"depends_on":{"type":"array","items":{"type":"string","pattern":"^M([0-9]+|_FINAL)$"},"uniqueItems":true},"required_blueprints":{"type":"array","items":{"enum":["core-memory-and-cpp23","jobs-and-threading","world-ecs-and-lwc","hal-rhi-and-shaders","frame-graph-and-gpu-driven","rendering-2d-and-3d","math-physics-and-determinism","input-haptics-and-xr","networking-and-multiplayer","navigation-ai-and-crowds","animation-2d-and-3d","audio-and-spatial-dsp","ui-text-and-hud","assets-providers-and-cooker","gameplay-scripting-and-editor","verification-profiling-and-ci"]},"uniqueItems":true},"required_capabilities":{"type":"array","items":{"enum":["mesh_3d","skeletal_anim_3d","texture_paint_3d","material_pbr","sprite_2d","audio_sfx","terrain_world","pbr_math"]},"uniqueItems":true},"deliverables":{"type":"array","items":{"type":"string","minLength":1},"minItems":1},"gates":{"type":"array","items":{"enum":["configure","build","unit","sanitizers","tsan","replay","asset_lint","visual","gpu_validation","xr_stereo","perf","ratchet"]},"minItems":1,"uniqueItems":true},"headless_check_cmd":{"type":"string","minLength":1},"attempts":{"type":"integer","minimum":0,"maximum":3},"max_attempts":{"const":3},"base_commit":{"type":["string","null"]},"fallback_option":{"type":"string","minLength":1},"fallback_history":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["adr","from","to","utc"],"properties":{"adr":{"type":"string","pattern":"^ADR-[0-9]{4}$"},"from":{"type":"string","minLength":1},"to":{"type":"string","minLength":1},"utc":{"type":"string","minLength":1}}},"minItems":0},"evidence":{"$ref":"#/$defs/evidence"}}},"evidence":{"type":["object","null"],"additionalProperties":false,"required":["commit","utc","tests_passed","tests_failed","gpu_validation_errors","sanitizer_errors","gates_passed"],"properties":{"commit":{"type":"string","pattern":"^[0-9a-f]{7,40}$"},"utc":{"type":"string","minLength":1},"tests_passed":{"type":"integer","minimum":0},"tests_failed":{"type":"integer","minimum":0},"gpu_validation_errors":{"type":"integer","minimum":0},"sanitizer_errors":{"type":"integer","minimum":0},"gates_passed":{"type":"array","items":{"enum":["configure","build","unit","sanitizers","tsan","replay","asset_lint","visual","gpu_validation","xr_stereo","perf","ratchet"]},"uniqueItems":true},"replay_hash":{"type":["string","null"]},"ssim_min":{"type":["number","null"]},"flip_mean":{"type":["number","null"]},"timings_ms":{"type":"object","additionalProperties":{"type":"number"}},"notes":{"type":"string"}}}}}
```

### `profile.schema.json`

```json
{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"engine-contract/profile.schema.json","title":".engine/profile.json","description":"What engine is being built, for whom, under which budgets. Written by engine-architect, read by engine-builder at every session start.","type":"object","additionalProperties":false,"required":["schema_version","engine_name","origin","mode","prompt","genre","scale_tier","dimensionality","world_scale","xr_mode","xr_targets","target_platforms","verification_backends","performance","determinism","subsystems","vertical_slice","scope_assessment","created_utc","updated_utc"],"properties":{"schema_version":{"const":1},"engine_name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{1,40}$"},"origin":{"enum":["greenfield","brownfield"]},"mode":{"enum":["autonomous","co_architect"]},"prompt":{"type":"string","minLength":1},"genre":{"enum":["2d_arcade","2d_platformer","2d_bullet_hell_roguelike","2d_rollback_fighter","2_5d_isometric_arpg","3d_rts_mass_units","3d_competitive_shooter","3d_open_world_rpg","3d_action_adventure","vr_physics_action","racing_sim","mmo_online_world","puzzle_casual"]},"reference_titles":{"type":"array","items":{"type":"string","minLength":1},"minItems":0},"scale_tier":{"enum":["tier1_indie","tier2_aa","tier3_aaa"]},"dimensionality":{"enum":["2d","2_5d","3d"]},"world_scale":{"enum":["bounded_fp32","large_world_64bit"]},"xr_mode":{"enum":["none","pcvr_openxr","standalone_mobile_openxr","hybrid_flat_and_vr"]},"xr_targets":{"type":"array","items":{"enum":["pcvr_openxr","standalone_mobile_openxr","hybrid_flat_and_vr"]},"uniqueItems":true},"target_platforms":{"type":"array","items":{"enum":["windows_x64","linux_x64","linux_arm64","macos_arm64","ios_arm64","android_arm64","standalone_xr_android","ps5","xbox_series","switch2","web_wasm"]},"minItems":1,"uniqueItems":true},"verification_backends":{"type":"array","items":{"enum":["null","cpu_reference","lavapipe","warp","metal","native_vulkan","native_d3d12","null_xr","monado_headless"]},"minItems":1,"uniqueItems":true},"performance":{"type":"object","additionalProperties":false,"required":["target_fps","frame_budget_ms","sim_tick_hz","max_input_latency_ms","memory_budget_mb"],"properties":{"target_fps":{"type":"integer","minimum":30,"maximum":240},"frame_budget_ms":{"type":"number","minimum":4,"maximum":34},"sim_tick_hz":{"type":"integer","minimum":10,"maximum":240},"max_input_latency_ms":{"type":"number","minimum":5,"maximum":200},"memory_budget_mb":{"type":"integer","minimum":64},"content_estimate_mb":{"type":"integer","minimum":0,"description":"Estimated total shipped content working set (all levels/areas). An assumption recorded in the pruning ADR; engine-builder re-checks it against cooked asset sizes."},"level_estimate_mb":{"type":"integer","minimum":0,"description":"Estimated content of the largest level, stage or area that must be resident at once."},"content_residency":{"enum":["resident","per_level","streamed"],"description":"resident: total content fits half the memory budget, load once at startup. per_level: the largest level fits, the whole game does not, load/unload per level. streamed: even one area does not fit (or the world is large_world_64bit), cell streaming with per-frame I/O budgets."}}},"determinism":{"enum":["none","replay_same_binary","lockstep_cross_platform"]},"subsystems":{"type":"object","additionalProperties":false,"required":["platform_layer","gpu_api","shader_pipeline","ecs","physics","navigation","animation","audio","ui","networking","scripting","asset_pipeline","package_manager","test_framework"],"properties":{"platform_layer":{"$ref":"#/$defs/choice"},"gpu_api":{"$ref":"#/$defs/choice"},"shader_pipeline":{"$ref":"#/$defs/choice"},"ecs":{"$ref":"#/$defs/choice"},"physics":{"$ref":"#/$defs/choice"},"navigation":{"$ref":"#/$defs/choice"},"animation":{"$ref":"#/$defs/choice"},"audio":{"$ref":"#/$defs/choice"},"ui":{"$ref":"#/$defs/choice"},"networking":{"$ref":"#/$defs/choice"},"scripting":{"$ref":"#/$defs/choice"},"asset_pipeline":{"$ref":"#/$defs/choice"},"package_manager":{"$ref":"#/$defs/choice"},"test_framework":{"$ref":"#/$defs/choice"}}},"vertical_slice":{"type":"object","additionalProperties":false,"required":["name","description","scenario_steps","acceptance","assets_required"],"properties":{"name":{"type":"string","minLength":1},"description":{"type":"string","minLength":1},"scenario_steps":{"type":"array","items":{"type":"string","minLength":1},"minItems":1},"acceptance":{"type":"array","items":{"$ref":"#/$defs/criterion"},"minItems":1},"assets_required":{"type":"array","items":{"enum":["mesh_3d","skeletal_anim_3d","texture_paint_3d","material_pbr","sprite_2d","audio_sfx","terrain_world","pbr_math"]},"uniqueItems":true}}},"scope_assessment":{"type":"object","additionalProperties":false,"required":["verdict","rationale"],"properties":{"verdict":{"enum":["proceed","reduce_scope","use_existing_engine"]},"team_size":{"type":"integer","minimum":1},"timeline_months":{"type":"number","minimum":0},"rationale":{"type":"array","items":{"type":"string","minLength":1},"minItems":1}}},"brownfield":{"type":"object","additionalProperties":false,"required":["scan_file","baseline","ratchet","protected_paths"],"properties":{"scan_file":{"type":"string","minLength":1},"baseline":{"type":"object","additionalProperties":false,"required":["warnings","platform_ifdef_leaks","layering_violations","failing_tests","sanitizer_suppressions"],"properties":{"warnings":{"type":"integer","minimum":0},"platform_ifdef_leaks":{"type":"integer","minimum":0},"layering_violations":{"type":"integer","minimum":0},"failing_tests":{"type":"integer","minimum":0},"sanitizer_suppressions":{"type":"integer","minimum":0}}},"ratchet":{"type":"boolean"},"protected_paths":{"type":"array","items":{"type":"string","minLength":1},"minItems":0}}},"created_utc":{"type":"string","minLength":1},"updated_utc":{"type":"string","minLength":1}},"$defs":{"choice":{"type":"object","additionalProperties":false,"required":["choice","adr","fallback"],"properties":{"choice":{"type":"string","minLength":1},"adr":{"type":"string","pattern":"^ADR-[0-9]{4}$"},"fallback":{"type":"string","minLength":1}}},"criterion":{"type":"object","additionalProperties":false,"required":["metric","comparator","value","unit"],"properties":{"metric":{"type":"string","minLength":1},"comparator":{"enum":["<=",">=","=="]},"value":{"type":"number"},"unit":{"type":"string","minLength":1}}}}}
```
