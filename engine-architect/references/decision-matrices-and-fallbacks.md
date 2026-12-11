# Decision matrices and fallbacks

Every entry in `profile.subsystems` is `{choice, adr, fallback}`. This file gives the rule that picks
`choice`, and the ladder that fills `fallback`. Defaults per tier come from the module catalog
(`assets/catalog/engine-reference-architecture.json`, pruned per `references/reference-architecture.md`);
use the matrices below when the profile sits on a boundary or the user challenges a default. Thresholds
marked *heuristic* are decision boundaries, not benchmark claims: confirm them with a capture once the
system runs. Library versions follow the catalog; anything it marks volatile is "probe/verify at build
time".

## 1. Choose A when X, B when Y

| subsystem | choose | when |
| --- | --- | --- |
| platform layer | SDL3 3.4.x | default, all tiers on desktop/mobile: window, input, gamepad haptics, audio device, GPU device in one library |
| | native PAL per platform behind `engine/platform/` | console targets (NDA SDKs), or a probed SDL3 gap the slice needs, recorded in an ADR |
| | GLFW | tools only (no audio/haptics/GPU layer, so runtime would need a second library) |
| GPU API / HAL | SDL_GPU | tier1, and tier2 when the slice needs neither bindless nor GPU-driven culling nor async compute |
| | own capability-queried HAL (D3D12 Agility SDK + Vulkan 1.3/1.4 + Metal 3) | tier3; tier2 genres whose slice needs the frame graph (`infer` picks it for RTS and competitive shooter); or tier2 when the slice requires SM 6.6 bindless (`ResourceDescriptorHeap`), explicit aliasing barriers, async compute or mesh shaders; or measured CPU submit > 25% of `frame_budget_ms` with instancing already applied |
| | bgfx | tier1 alternative only, when the team already ships on it |
| shaders | Slang → SPIR-V / DXIL / MSL | tier1/tier2: one compiler, one module system |
| | HLSL 2021 + DXC (SM 6.6 baseline) | tier3, or any tier needing Metal in production while Slang's Metal target is labelled experimental (probe the release notes) |
| ECS / world | flat SoA arrays | ≤ 3 homogeneous entity kinds (bullets, particles, tiles) with fixed component sets |
| | EnTT 3.16 sparse sets | tier1/tier2 with heterogeneous entities and frequent add/remove; groups for hot pairs |
| | Flecs 4.1 | tier2/tier3 needing relationships, hierarchies or a query DSL without writing them |
| | custom 16 KB-chunk archetype ECS | tier3, and the 10000-unit lockstep RTS at tier2 (parallel scheduling plus deterministic ECB merge); generally > 100k entities with parallel systems (heuristic) |
| physics 2D | Box2D v3.2 | rigid bodies, joints, character contacts |
| | custom uniform-grid broadphase, no solver | projectiles with circle/AABB tests and no response (bullet hell: thousands of bullets; Box2D keeps the bodies) |
| | custom fixed-point hitbox/hurtbox collision | rollback fighter: bit-exact across platforms, no solver needed |
| physics 3D | Jolt 5.x | default 3D; `CROSS_PLATFORM_DETERMINISTIC` when determinism is `lockstep_cross_platform` (cost ~8%, accept it) |
| | kinematic-only | no dynamic bodies in the slice (puzzle/casual) |
| navigation | grid A* / flow field | 2D tile worlds |
| | flow fields + ORCA | many units sharing few goals (RTS: ≥ 100 units per goal, heuristic) |
| | Recast/Detour (tiled when streaming) | 3D arbitrary geometry |
| audio | miniaudio 0.11.x high-level engine | tier1 |
| | miniaudio node graph + own DSP nodes | tier2 (HRTF nodes when XR) |
| | own DSP DAG (push-based) | tier3, or any tier needing occlusion/propagation or multi-listener |
| | licensed middleware seam | tier3 with a sound-design team already on that middleware; never at M0 (licence + CI friction) |
| UI | Dear ImGui 1.92.x | dev tools and debug overlays only, never the shipping HUD |
| | SDF text + small immediate-mode HUD of your own | tier1 shipping HUD |
| | own retained UI + MSDF text | tier2/tier3 shipping HUD (focus navigation, DPI, HDR paper-white) |
| package manager | none | M0 (hermetic first build, zero third-party deps) |
| | vcpkg manifest + `builtin-baseline` | M1 onward, default |
| | Conan 2 | only when the organisation mandates its binary remote |
| | CMake `FetchContent` pinned to exact commits | fallback when vcpkg is unusable on the host (no binary cache) |
| test framework | in-repo zero-dependency harness | M0 |
| | GoogleTest via vcpkg | from M1, by ADR; keep the in-repo harness when the host probe finds no vcpkg |

## 2. Build vs buy per tier

| area | tier1_indie | tier2_aa | tier3_aaa |
| --- | --- | --- | --- |
| platform | buy (SDL3) | buy | buy desktop, build console PAL |
| GPU | buy (SDL_GPU) | buy, build HAL on slice need | build HAL |
| ECS | buy (EnTT) or flat arrays | buy (EnTT); build for the lockstep RTS | build (buy Flecs as the buy option) |
| physics | buy | buy | buy (Jolt), build scoped collision only on ladder |
| navigation | build grid | buy Recast/Detour or build flow fields | buy + build streaming tiles |
| animation | build clip state machine | build blend trees | build motion matching (capability-gated) |
| audio | buy | buy + build DSP nodes | build DAG or licensed seam |
| UI | build small immediate-mode HUD + SDF text | build retained UI + MSDF | build |
| assets/cooker | build, buy codecs (cgltf, meshoptimizer, KTX-Software) | same | same + build distributed cache |
| editor | none (data files + hot reload) | in-engine Dear ImGui | out-of-process editor over the C ABI |

Rule: buy where the library's determinism, licence and CI story are probed green; build where the genre's
hot path is the product (the RTS tick, the rollback save/load, the VR frame).

## 3. Shared fallback ladders

Rung 0 is the default. `escalate` steps one rung down and writes a superseding ADR. Exhausted ⇒ milestone
`blocked`, handed to the human in `co_architect` mode.

| blueprint | rung 0 → rung 1 → rung 2 |
| --- | --- |
| core-memory-and-cpp23 | TLSF + linear frame + per-thread scratch → linear + scratch + `std::pmr` pools → system allocator behind the tagged `IAllocator` seam |
| jobs-and-threading | work-stealing + continuations → work-stealing + blocking `Wait()` (never in the render path) → single-thread deterministic scheduler |
| world-ecs-and-lwc | 16 KB-chunk archetype ECS → EnTT sparse sets → flat SoA arrays |
| hal-rhi-and-shaders | own capability-queried HAL (D3D12 + Vulkan + Metal) → SDL_GPU → SDL_GPU with compute-free feature subset |
| frame-graph-and-gpu-driven | Work Graphs (SM 6.8) → ExecuteIndirect / multi-draw-indirect GPU culling → CPU culling + instanced draws |
| rendering-2d-and-3d | visibility buffer → deferred → Forward+ → single-pass forward (2D: GPU sprite batching → CPU-batched quads) |
| math-physics-and-determinism | Jolt / Box2D v3 → custom spatial-hash collision scoped to the slice → kinematic-only |
| input-haptics-and-xr | OpenXR 1.1 runtime → OpenXR 1.0 core subset → `NullXRBackend` flat preview (dev only, ships nothing) |
| networking-and-multiplayer | rollback 8 frames → rollback 4 frames + 2 frames input delay → delay-based lockstep (server model: prediction + lag compensation → prediction only → authoritative without prediction) |
| navigation-ai-and-crowds | flow fields + ORCA → per-group A* + steering → per-unit A* at reduced unit count |
| animation-2d-and-3d | motion matching → blend trees → clip state machine (2D: skeletal 2D → flipbook) |
| audio-and-spatial-dsp | own DSP DAG → miniaudio node graph → miniaudio high-level engine |
| ui-text-and-hud | MSDF text → SDF text → bitmap atlas |
| assets-providers-and-cooker | KTX2 BC7/ASTC via KTX-Software → uncompressed RGBA8 KTX2 → raw PNG load (dev builds only) |
| gameplay-scripting-and-editor | out-of-process managed editor over the C ABI → in-engine Dear ImGui editor → data files + hot-reload only |
| verification-profiling-and-ci | lavapipe + sync validation → lavapipe core validation (sync gap recorded as a debt ADR) → CPU reference renderer only (GPU gate must be restored before M_FINAL) |

Starting rung: a profile that already chose a lower rung (tier1 SDL_GPU, EnTT, Forward+) starts its
ladder at that rung; the remaining rungs below it are its fallbacks. `profile.subsystems.<x>.fallback`
names the next rung of that ladder, with three exceptions `infer` really writes: a subsystem the slice
does not use (no physics in a puzzle game, no navigation in a 2D fighter) has `fallback: "none needed"`;
a design already on the last rung names a rung below the shared table (tier1 audio on the miniaudio
high-level engine falls back to the dev-only `NullAudio` backend, which `escalate` appends as an extra
rung); and a last rung with nothing below reads "none below this rung; escalate to co_architect mode".

## 4. Escalation rule

1. engine-builder gets 3 attempts per milestone (`max_attempts == 3`). Each `record-fail` stashes the
   attempt (`git stash push --include-untracked`) and resets to `base_commit`.
2. Strike 3 ⇒ status `escalated`, `.engine/escalations/<ID>.json`, exit 3. The builder stops.
3. `architect_ctl.py escalate --root R --milestone ID` reads the escalation, takes the ladder of the
   milestone's first required blueprint, moves **exactly one rung**, writes the superseding ADR itself,
   updates `profile.subsystems`, appends `{adr, from, to, utc}` to `fallback_history`, resets `attempts`
   to 0 and status to `pending`.
4. Never skip rungs, never change two blueprints in one escalation, never loosen a gate threshold instead
   of stepping the ladder.
5. Ladder exhausted (already on the last rung) ⇒ status `blocked`, exit 3; switch to `co_architect` and put the
   evidence, the three failure reasons and the options (cut the feature, change the slice, accept a
   debt ADR) to the human. Procedure: `references/extend-and-escalation.md`.
6. Stepping onto a rung marked "dev only" or "must be restored before M_FINAL" also needs a debt ADR
   (`new-adr`). Review rule, not a CLI check: do not accept `M_FINAL` evidence while one is open.

## 5. ADR content for a choice

Use `assets/templates/adr-template.md`: Status, Context (genre axis + budget that forced it), Decision,
Consequences, **Fallback** (the next rung, verbatim from §3), Performance Impact (budget share in ms, as a
target), Platform matrix (per `target_platforms`, with "verify at build time" where unprobed).
