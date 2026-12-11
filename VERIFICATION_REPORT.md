# Verification report: engine-architect + engine-builder

Date: 2026-12-11 · Branch: `claude/friendly-cerf-kmhcqf` · Host: Linux x86_64, g++ 13.3, clang 18.1, Python 3.13.

This report covers what was checked mechanically and what was checked by review. It also lists what was **not**
verified. Read the last two sections before relying on the skills for production work.

## 1. Validator (`python3 validate_skills.py`)

All checks pass on the final tree. `--full` also scaffolds an engine repository, builds M0 and runs `scripts/verify.py`.

| # | Check | What it protects | Result |
| --- | --- | --- | --- |
| 1 | line budgets | SKILL.md ≤ 120, guides 80–170, blueprints 200–450 | PASS, 0 over budget |
| 2 | required files | every file the plan names exists | PASS, 80 files |
| 3 | skill-relative paths | each path in a skill resolves inside that skill | PASS, 0 broken |
| 4 | no placeholders | no TODO / TBD / lorem / "fill in" | PASS, 0 hits |
| 5 | vendor + skill neutrality | no vendor lock-in wording; no references to other skills in this repository | PASS, 0 hits |
| 6 | schemas | the two `.engine` schema copies are byte-identical; restricted keyword set; example brief valid | PASS |
| 7 | blueprint structure | 16 blueprints carry Decision summary, Forbidden, Fallback ladder, Milestone acceptance, Host cooperation, Sources and the required tokens | PASS |
| 8 | harvested invariants | must-survive invariants from the legacy skill are present in the scaffolds | PASS |
| 9 | CLI `--help` | every subcommand of both CLIs runs; stdlib only | PASS, 24 invocations |
| 10 | unit tests | `architect_ctl` 86 tests, `builder_ctl` 81 tests | PASS |
| 11 | scaffold compiles | 12 C++ translation units compiled inside the M0 include tree (templates at their COPY TO paths) under g++ and clang++ with the M0 warning set; C ABI checked against the blueprint; ABI, interop and TSAN probes; `EditorBridge.cs` built (net8.0, warnings as errors); cooker and lint self-tests | PASS. `slangc`/`dxc` are not installed, so the shaders were **not** compiled |
| 12 | catalog | 36 modules, 6 axes; every module dated with sources; rules reference known fields | PASS |
| 13 | `--full` M0 end-to-end | init → configure → build → unit → ASAN/UBSAN → replay → asset_lint → visual | PASS (§1.1) |

### 1.1 M0 end-to-end (`--full`)

`init` (bullet-hell prompt) copies the 84-file skeleton. CMake presets `dev`/`asan` configure and build. ctest passes, ASAN+UBSAN run clean,
the replay hash is identical twice (`6024980ae94b431e`, re-blessed after the camera-interpolation fix in §4.1), and the visual golden gives SSIM 1.0. The `flip` CLI is not on PATH, so
`flip_mean` is recorded as not measured. Earlier lane work also ran the skeleton's 21 tests under gcc, clang, ASAN and TSAN.
The `gpu_validation`, `xr_stereo` and `perf` gates are not part of M0 and were not exercised on real hardware.

## 2. Scenario dry-runs

Each prompt was run through `architect_ctl.py infer`. That runs the same inference, pruning and milestone generation as `init` but
writes nothing. Pac-Man is added as the opposite end of the pruning range. "kept / seam / crossed" counts the 36 catalog modules.

| Scenario | Genre · tier | Determinism · world · XR | Net model | Content residency | Kept / seam / crossed | Milestones | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Bullet-hell roguelike, solo, 12 mo | `2d_bullet_hell_roguelike` · tier1 | replay_same_binary · fp32 · none | none | resident (~200 MB vs 1 GB) | 22 / 1 / 13 | 12 | proceed |
| 2D rollback fighter, 4 devs, 18 mo | `2d_rollback_fighter` · tier1 | lockstep_cross_platform · fp32 · none | rollback_p2p (8 frames → 4+2 delay) | per_level (12 stages × ~150 MB) | 25 / 1 / 10 | 13 | proceed |
| 3D RTS, 10k units, 8 devs, 24 mo | `3d_rts_mass_units` · tier2 | lockstep_cross_platform · fp32 · none | lockstep | per_level | 30 / 1 / 5 | 14 | proceed |
| Open-world AAA ARPG, PC + consoles, 120 devs | `3d_open_world_rpg` · tier3 | none · large_world_64bit · none | none (single player) | streamed | 32 / 1 / 3 | 14 | proceed |
| Physics VR shooter, Quest standalone + PCVR | `vr_physics_action` · tier2 | replay_same_binary · fp32 · standalone (+ pcvr target) | none | per_level | 27 / 0 / 9 | 12 | proceed |
| Solo-dev MMO + virtual geometry + ReSTIR + server meshing | `mmo_online_world` · tier3 | none · large_world_64bit · none | server_authoritative | streamed | 34 / 1 / 1 | 15 | **use_existing_engine** |
| Pac-Man style maze game, solo, 3 mo | `2d_arcade` · tier1 | replay_same_binary · fp32 · none | none | resident (~4 MB) | 21 / 1 / 14 | 12 | proceed |

What the dry-runs show:

- **Pushback on the MMO is mechanical.** The verdict rationale reads "MMO scope with a team of 1 (< 10): a custom engine will not reach a
  shippable vertical slice". It also names the red-flag triple (virtual geometry, ReSTIR, server meshing). Autonomous `init` exits 3 and writes
  nothing; co-architect `init` stops at the gate questions. Before this pass, autonomous `init` wrote the full 15-milestone plan with
  only a warning. That gap is now closed and tested.
- **Pruning removes what a genre does not need.** Pac-Man crosses off jobs, GPU-driven culling, work graphs, virtual geometry, VFX,
  media, physics, motion matching, online, streaming, scripting, net, server meshing and editor. It keeps a sprite batcher, flat SoA
  arrays instead of an ECS library, and synchronous loading. It still keeps 21 modules, not the "about 8" I estimated earlier in the
  conversation: platform, core, math, input, audio, UI, renderer, assets and the rest still exist, at their simplest tier.
- **Streaming follows a measured trigger, not the genre.** The trigger is content estimate vs half the memory budget, and residency
  is forced to streamed when world_scale is large-world or the prompt says open world/seamless. Pac-Man is resident, the fighter and
  RTS load per level, and the open world streams. `builder_ctl preflight` re-checks the estimate against the real size of
  `assets/cooked` and reports `outgrown` with a pointer to `extend`.
- **VR picks the stricter target.** Standalone + PCVR designs for `standalone_mobile_openxr` (TBDR discipline, no GPU-driven culling)
  and keeps `pcvr_openxr` in `xr_targets`. Standalone + open-world streaming is a recorded catalog conflict (`prune` exits 1).
- **Two things to watch.** The MMO pruning crosses off `server_meshing` although the prompt asked for it, because the catalog gates
  it on team scale. That is defensible, but only the verdict rationale says so. The open-world content estimate (~480 GB) is
  arithmetic from keyword multipliers, not a measurement; it only decides residency, which would be `streamed` anyway.

Builder hand-off was checked on the Pac-Man repo (M0 marked done in a scratch copy). `builder_ctl next` returns M1 with its blueprints,
module paths, gates, `headless_check_cmd`, fallback rung and `catalog_scope` from `.engine/pruning.json`. `preflight` correctly refuses
a tree with an uncommitted skeleton.

## 3. Brown-field dry-runs (copies only; the originals were not touched)

| Host copy | `discover-host` | `adopt` |
| --- | --- | --- |
| The user's C++ engine repository (77 agent roles, `project.yaml`, OpenSpec, host ADR dir) | Framework detected; commit_policy `ask`. After the scoring fix, every blueprint binds to an implementer role: e.g. rendering → graphics-features-engineer, input/XR → platform-engineer, scripting/editor → scripting-runtime-engineer, verification → qa-lead. Review roles: architecture → chief-engine-architect, performance → performance-analyst. | Writes only new files: `.engine/*`, `scripts/verify.py`, and `ADR-0242` in the host's own ADR directory (next free number). Baseline: 0 failing tests, 0 layering violations, 162 platform-`#ifdef` leaks (mostly in the frozen `archive/` tree). Engine name `Nebula` from `project()`. |
| The agent-framework template repository | Same role roster and bindings; `session_checkpoint` found; commit_policy `ask` | Writes only new files under `.engine/` and `scripts/verify.py`; ADRs go to `.engine/adr/` because no host ADR dir exists |

Bugs these runs exposed and this pass fixed:

1. Role binding broke ties alphabetically. It bound rendering to a Godot shader role, input/XR to an Unreal role, scripting to a
   technical writer and CI to the prototyper. Roles are now ranked by keyword hits in the name (×3) and description. Vendor roles
   lose 6 points on a non-vendor host, non-implementer roles lose 4, and review roles get a seniority bonus.
2. The framework's `engine.name: Custom` became the engine name. Kind words (Custom/Godot/Unity/Unreal) now fall through to
   the CMake `project()` name.
3. A general-purpose engine prompt has no matching genre: inference guessed `2_5d_isometric_arpg`. **This is not fixed.** For
   engine-only (no game) adoption, pass `--genre` explicitly. The genre table is game-centric by design.

## 4. Review process and findings

All 16 blueprints, both CLIs, the architect guides and the catalog went through an adversarial reviewer agent and then a verifier agent
that tried to refute each finding. The fix/re-verify agents hit the weekly subagent limit, so I fixed the verified findings inline.
Each code-bearing fix was compiled under g++ and clang with `-Wall -Wextra -Werror` and UBSAN/ASAN, with a small harness for the behaviour
the finding named.

Majors fixed in this pass:

| Area | Finding | Fix and evidence |
| --- | --- | --- |
| core-memory | forked allocator seam, second global `new` replacement, Handle invariant, PalError include | aligned to the M0 API; file trimmed 546 → 450 lines |
| math | `det::sincos` UB on NaN/inf/huge; reverse-Z frustum; FixedTimestep replaced M0; narrowed determinism flags | NaN/inf → NaN, fmod folding; max error 3.15e-8; M0 API extended, flags on all targets |
| networking | float quantization missed its bound; identity quaternion not exact; ring overrun; stale `hash_at`; float ticks | double maths, `kQuatMaxCode = 65534`, accept window `[confirmed_, frame_+64−D)`, guarded hash piggyback, drain-before-compare equivalence test, integer ticks; fuzz harness clean under sanitizers (§4.1) |
| jobs | lost wake-up (acquire/release Dekker pair); `static_assert` breaks arm64 GCC (256) | all four ops `seq_cst`; assert limited to x86-64, logged elsewhere |
| rendering | post chain ran TAA before GTAO/SSR and an upscaler after TAA; `in_shadow1d` UB | GTAO/SSR → one temporal resolve (upscaler replaces TAA); degenerate inputs return lit |
| world | `floor_log2` infinite loop on 0/inf; ECB playback invisible to `Changed<T>`; 3 legacy invariants dropped | subnormal/NaN/inf-safe ulp (static_asserts compiled); playback stamps versions, `ecb.destroyed` for despawns |
| gameplay | `layout_hash` ignored offsets (reorder accepted); Lua "double-only" wrong; unverified release facts; dt contract | offsets folded (reorder test compiled); integer subtypes; "probe at build time"; dt rules + tests |
| input/XR | a buffered press fired repeatedly; physics hands had no drive law | watermark (two presses → two fires, verified); gravity-compensated linear drive law, no 0/0, settles by tick 20 (replaced my first law, which overshot; see §4.1) |
| animation | three conflicting budget formulas; no motion-matching tests; DQS UB on empty palette | one `anim_share × frame_budget_ms` formula; zero std-dev / empty DB rules; guards compiled with `_GLIBCXX_ASSERTIONS` |
| audio | no-click test fails on any real signal; new voice had no fade-in | assert on gain envelopes, DC variant for output; 2 ms fade-in or cooked zero crossing |
| architect_ctl | wrong fallback ladder for netcode; "quest"/"Hz" false positives; role bindings; co_architect commits without approval | fixed (ladder, keyword fixes landed in lane work); scoring; `record-m0` requires approval for co_architect profiles |
| builder_ctl | `record-fail` lost committed attempts; procedural fallback printed an unrunnable command | attempt refs + stash fold; runnable per-kind commands (lane work, re-checked) |
| catalog | undated modules; net-model derivation; tier2 GPU-driven culling everywhere; seam names | dated sources; keyword derivation; culling gated to tier3 or named genres; names match the skeleton |

**Still open: verified minors that were not fixed** (about 60). Each is a precision or polish issue, not a wrong algorithm:

- architect guides: fp32 spacing worked example off by one exponent; "current rung = length of fallback_history" wording; ADR edit rule
  stated twice differently; include spelling `"engine/..."` vs `<engine/...>` in one guide.
- architect_ctl: `gen-verify` can overwrite a host `scripts/verify.py` when milestones are absent; escalation records collide within
  one second; host `performance.*` is discovered but not used by `infer`; `--team-size 0` exits 1 instead of 2.
- builder_ctl: `record-pass` does not prove evidence freshness beyond the staleness check; `stash_refs` does not index-align with
  `reasons[]`; a failed state commit leaves files staged.
- blueprints: nav query radius ignores closing speed; flow-field `uint32` saturation; HapticGate ring size not enforced; OpenXR 1.1
  promotion list possibly incomplete; csm/froxel degenerate guards; sprite Y-sort comment vs +Y up; DDGI memory figures assume a texel
  format; BT.2087 exact-equality test; MSDF/sRGB array format; ECB key bit-masking; undo stack never evicts; TLSF small-request rounding;
  a C++26 feature-macro value; jobs rung 0 vs rung 1 overlap; `engine/jobs` not added to the layering lint.

### 4.1 Second review (ultracode workflow, after the PR opened)

Five reviewer lanes covered what the first pass never read: the four GPU/pipeline blueprints, the builder references and
`assets/`, the M0 skeleton, and my own recent fixes. A verifier agent tried to refute every finding. Result: 63 findings,
**60 confirmed (32 major, 28 minor), 3 refuted**. Four of the 32 majors were regressions I had introduced in the first pass
(rollback accept window, unguarded hash piggyback, an equivalence test a correct session could not pass, an overshooting
hand law). A fix workflow then ran one lane per file set, each followed by a verifier with its own harnesses.

All 32 majors are fixed. Highlights, each checked by a harness or a gate:

| Area | Major | Fix and evidence |
| --- | --- | --- |
| frame graph | no barrier for write-after-write in the same layout; split aliasing barrier raced | barrier when the previous use wrote; one aliasing barrier folded into first use; regression harness fails 8 checks on the old text, 0 on the new (g++/clang++, ASAN/UBSAN) |
| shaders | HZB template non-conservative; bindless HLSL used a different descriptor model; Slang/DXC layouts mismatched | mip 0 = depth copy, conservative lookup; one bindless model with the DXC heap flags and `-fvk-use-dx-layout`/`-fvk-use-scalar-layout`; not compiled here (no `dxc`/`slangc`) |
| verify.py | perf.json keys, sync-validation canary, golden paths and bless disagreed with the blueprint | `PERF_KEYS` incl. `hot_path_violations`; canary + `--validation-canary` deliverable; `golden_path()`; selftest rejects the old keys |
| asset_lint / cooker | rules table described checks the linter did not have; colour-space and DDC/GUID contracts split three ways | AL000–AL017 + AL019 implemented with ids (81 selftest cases); one colour-space source; GUID registry + content-addressed blobs |
| C++ templates | allocator/handle scaffolds forked M0 types; job system had a fence variant TSAN cannot model; C ABI ≠ blueprint | templates now extend `engine::core` types; one seq_cst variant (0 TSAN reports, 5 runs × 2 compilers); bridge = blueprint ABI, checked by check 11 |
| M0 skeleton | `snap_quat` not idempotent at near ties; follow camera jittered | canonical encoding (0 failures in 6 M fuzz inputs vs 1.1 M before); camera is a render-time argument, `interpolated_position`; replay re-blessed |

Follow-ups the verifiers raised, fixed after the workflow: old `hot_path_allocs` key in four blueprints; AL001 judged each
primitive (a 2 cm eye failed a 1.8 m character), now the file's union box with a selftest; cooker crash on non-object JSON;
`engine_last_error` could return OK without a NUL; `engine_entity_destroy` mapped out-of-range ids to InvalidArgument;
stale scaffold listings; `tests/sanitizers/*.supp` now ship and are wired (asan and tsan presets 21/21, and a malformed file
is rejected, so the path is really read).

**Still open (minors, not fixed):** about 24 of the 28 confirmed minors (a few were fixed incidentally: read-write culling,
CLI path wording, the `NullInput` sentence). Examples: SDL_GPU names the wrong draw parameter; a per-frame ring-partitioned heap
wording conflicts with persistent bindless indices; DDC key described three ways in prose; `HotReloadTable::apply` drops an
unknown GUID without retiring the upload; ASWG-R001 loudness figure unverified; frame-budget split worded inconsistently;
`state_hash` comment overclaims; layering lint misses ISA macros and transitive upward links; M0 XR frame order differs from
the blueprint; `-mno-fma` dropped from one flags paragraph. The earlier minors listed above are also still open.

## 5. Known limitations and uncertainty

- Version facts in the blueprints were checked against primary sources where reachable (2026-12). Several hosts (lua.org, gcc.gnu.org)
  were unreachable from this session, so those facts are marked "probe at build time" instead of being asserted.
- Console guidance is limited to what public documentation says; NDA SDK details are explicitly deferred to devkit verification.
- Performance numbers in blueprints are rules of thumb or legacy targets and are labelled as such; none was measured on real GPUs here.
- Genre inference is keyword scoring. It is right on the seven prompts above and on the test suite, but unusual phrasing can land on the
  wrong genre; `--genre` overrides it, and co-architect mode shows the choice to the human.
- XR, GPU validation and perf gates have harness code and acceptance criteria but were not run against real devices or GPUs.

## 6. How to finish the verification

Nothing here was built past M0 by the builder skill itself. The evidence that would change that, in order of value:
run `engine-builder` for real through M1–M3 on one tier-1 prompt; extract and compile every code block in the blueprints
mechanically (today only the scaffolds and the harnesses the agents wrote are compiled); build one engine per tier in `--full`;
compile the shaders with `dxc` and `slangc`; run a review round over the open minors that ends with zero confirmed majors;
and run the `gpu_validation`, `xr_stereo` and `perf` gates on real GPUs and headsets.
