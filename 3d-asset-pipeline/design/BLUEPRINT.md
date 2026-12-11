# Blueprint: `3d-asset-pipeline`, a portable agentic photo-and-spec-to-game-asset toolkit

Status: design blueprint, nothing built yet. Date: 2026-12-11. Revision 8.

This document specifies a single, self-contained skill directory with which coding agents turn reference photos
or structured **Asset Request Briefs** (`spec-intake`, e.g. delegated by an autonomous game-engine builder) into
validated, game-ready glTF 2.0 assets in three categories: walkable architecture, vehicles with moving parts,
and props. It covers:

- the roles and how they are dispatched;
- the sub-skills;
- the artifacts they hand to each other, and who writes each one;
- the choice of modelling method;
- surfacing (textures and materials);
- the QA gates;
- a build order with risk gates.

**The agent is the modeller.** No step generates a mesh from an image with a dedicated model or service (§1.2).
Geometry exists only because the Builder created it with Blender operations, in scripts that `pipeline.py` scanned,
ran and logged. Geometry may not depend on any texture (I05). The asset that ships is the one a clean, offline replay
of those scripts produces (§0.6).

**One trusted executor.** `pipeline.py` runs every tool, computes every measured QA result, writes every log, chain
and state record, and fetches every file. Agents choose parameters and make judgements. They do not write bytes that
a check later trusts (§0.6).

**Threat model.** Agents are assumed not to be malicious. Enforcement exists to catch:
- mistakes;
- role drift;
- prompt injection from external content;
- accidental bar-lowering.

Defence against a deliberately malicious process with the user's rights is out of scope. Each rule states whether it
is enforced by `pipeline.py`, by the runtime, by the OS, or only by discipline (§0.3). §1.1 lists what OS isolation
would add.

**Owner decisions this design takes as fixed:**
- no Image-to-3D tooling;
- the Builder works in Blender through **whatever Blender MCP server the runtime has installed**. The toolkit does not
  depend on one server: it asks for capabilities, and maps the installed tools onto them (§1.1). Headless Blender
  alone is also a complete transport;
- textures come from texture tools (Blender, ComfyUI, Material Maker, ArtCraft, Substance, Krita), reached the same
  way: by CLI, by HTTP API, or by any installed MCP server that declares the capability;
- two first-class entry modes: **photo-driven** (`intake`) and **spec-first / upstream-delegated** (`spec-intake`), so
  human users with photos and autonomous sibling skills (such as `engine-builder`) share one pipeline;
- the toolkit is portable and stands alone.

Open owner decisions are listed in §7.

---

## 0. Design principles and mechanics

### 0.1 Principles

1. **One directory, many small parts.** The toolkit has:
   - a router `SKILL.md` ($\le 100$ lines), which is a dispatch loop;
   - 18 reference files and 4 role briefs, each $50\text{--}150$ lines, loaded per dispatch (§0.8).
2. **Live to build, offline to prove.**
   - The Builder works in a live Blender session through any installed Blender MCP server. The live session is a
     disposable workbench.
   - The deliverable comes from an offline replay of declared inputs, every script re-scanned (§0.6). **The
     integrity guarantee rests on the replay, not on the MCP server**, so any server will do.
   - QA runs headless.
3. **Artifacts are the only handoff.** Every artifact has a schema and one writer (§0.6). A run can stop, move and resume (§0.5).
4. **Separate eyes.** The Builder never judges. `pipeline.py` measures. QA and the judge judge in fresh contexts, from a redacted view (§0.7).
5. **Provenance decides strictness.** Every part, dimension and texture map is `factual`, `analog` or `synthesized`.
   In `spec-intake` without reference photos, parametric dimensions from the brief are `factual` (checked against T02
   and V05), while visual appearance is `synthesized` (scored by X05 plausibility and X06 shading rather than X01/X02).
6. **Bounded loops, one ladder.** Every cap is in `assets/loop-caps.json` and every counter is in `state.json` (§5.6).
7. **Honest enforcement.** Every capability names its enforcer (§0.3). Residual risks are listed in §1.1.

### 0.2 Portability contract

| Concern | Rule |
|---|---|
| Paths | Every path is an argument or relative to the workspace. No absolute paths or user names in the skill. |
| Secrets | An adapter names the environment variable that holds its key, and never prints the value. |
| MCP servers | Never named as a requirement. The agent reports its own tool list (`doctor --tools`), and `doctor` maps it onto capabilities through declarations in `adapters/mcp/` (§1.1). An undeclared server with a generic "run Python in Blender" tool can be used, marked `unverified`. |
| Tools | `doctor` probes the Blender binary (version and sha256 pinned), the background render engine, loopback ports that declared servers use, network, web search, the judge, the optional CLIs (KTX tools, OCR, line-segment detector) and the isolation level. |
| Agent runtime | Roles are Markdown briefs with tool-neutral capabilities (§0.3). |
| Engines | Data in `assets/export-profiles/*.json`, including lossless `custom-engine.json` for external C++ DDC cookers (§3.16). |
| Dependencies | `pipeline.py` uses the Python standard library only. QA geometry runs in Blender's bundled Python, which ships numpy, by parsing the `.glb` directly and not through the importer. Optional helpers are pinned by version and sha256. |
| Machine-level decisions | D4, D5 and D7 (`batch_policy`, §7) are stored in `<workspace>/.toolkit/decisions.json` and shared by every asset in that workspace. |

### 0.3 Capabilities, subcommands and enforcement

| Capability | Meaning |
|---|---|
| `read(<scope>)` | read the listed paths. Briefs and reference files are injected into the context; everything else is read from disk. |
| `write(<scope>)` | write only the listed paths |
| `pipeline(<subcommands>)` | run only these subcommands. Each call carries the dispatch token from the brief. |
| `web-search` | a search tool (Analyst only). Downloads still go through `fetch`. |
| `vision` | look at images |
| `blender.exec`, `blender.scene_info`, `blender.capture`, `blender.open` | the live-session capabilities, each mapped by `doctor` onto a tool of an installed MCP server (§1.1). Builder only. `blender.open` is optional. |
| `texture.<class>` | a texture capability (§3.15) served by an installed MCP server. **Builder only**, and only on a task file that `pipeline.py texture --prepare` wrote; the outputs enter through `pipeline.py texture --ingest` |

**Dispatch token.** `pipeline.py brief` issues a token `{role, phase, part, asset}`.
- `pipeline.py` (and the optional proxy) refuse any call whose token does not belong to the active dispatch, or whose
  subcommand that role may not use.
- **Enforcer:** `pipeline.py` itself. This catches role drift and mistakes.
- A process that reads the token file could reuse it. That is out of scope under the threat model, and OS isolation
  would close it (§1.1).

| Subcommand | Does | Role | Enforcer |
|---|---|---|---|
| `init [--batch-policy P]`, `doctor [--tools -]`, `next [--asset A]`, `brief`, `advance`, `ask`, `resume`, `gate`, `revert`, `report`, `deliver` | the state machine and dispatch (§0.5) | orchestrator | token |
| `approve <id>`, `verdict <id>`, `policy <mode>` | record a user approval, a human verdict, or a workspace batch policy (§0.6). **Not on any agent's list.** The router prints the command, and the user runs it in their own terminal. The command reads from the console device and refuses piped stdin. | user | console check; below `isolation: os` this is discipline only (§1.1) |
| `intake <files>` | copy the user's photos into `refs/raw/`, and ask for their licence (or apply `evaluation` under an active `evaluation_auto` batch policy) | orchestrator | token |
| `spec-intake <brief.json> [--refs <files>]` | ingest a structured `Asset Request Brief` (`asset_brief.schema.json`) from a user or sibling skill (e.g. `engine-builder`), optionally accompanied by concept/reference images; skips `coverage`/`acquire` when all axes and materials are specified (§3.2, §4.5) | orchestrator | token + schema |
| `fetch <url> [--licence-url U]` | http(s) only; loopback and private address ranges refused, re-checked on every redirect hop; $\le 50\text{ MB}$; image or HTML content types only. Logs the url, sha256, time and headers, and fetches and hashes the licence page. | Analyst | `pipeline.py` |
| `matte`, `rectify`, `synth <method>`, `keypoints` | background and part masks, perspective correction, rung-3 synthesis (mirror, extrapolate, multi-view model), and two-stage 2D/3D key points (§3.3). Each writes into `refs/` with its inputs logged. | Analyst | `pipeline.py` |
| `trace <image> <params>` | contour extraction into `build/data/` (§3.7) | Builder | `pipeline.py` |
| `stage <script>`, `stage --result` | scan a Builder script, log its sha256, and write the scanned bytes read-only to `build/staged/<sha256>.py`. The Builder sends only staged files to `blender.exec`. | Builder | `pipeline.py` for the scan; sending only staged bytes is discipline, except under `proxy` (§1.1) |
| `run <script> --headless`, `rebuild`, `preview <view>` | stage and run a script headless; replay the scripts into `build/<asset_id>.blend`; render a preview | Builder | `pipeline.py` |
| `texture <adapter> <task>`, `texture --prepare / --ingest`, `bake <spec>` | run a texture adapter or a Cycles bake headless; outputs are hashed into `textures/`, and the chain goes into `textures/chain.json` | Builder | `pipeline.py` |
| `replay`, `export --profile P` | build the deliverable (§0.6) | orchestrator | token |
| `check <set>` | run every scripted check and write `qa/measured_<n>.json` (§5.0) | orchestrator | `pipeline.py` |
| `judge <items>` | render the judge's image sets and run the judge dispatch (§5.2) | QA | token |

The orchestrator itself holds `read(state.json, briefs/, qa/fix_list_*, log/run.jsonl)`, `pipeline(the orchestrator
rows above)`, and no `write`.

### 0.4 Directory layout (estimated lines per file)

```
3d-asset-pipeline/
├── SKILL.md                      # dispatch loop (≤ 100)
├── roles/  reference-analyst.md (60)  builder.md (80)  qa-inspector.md (60)  judge.md (50)
├── references/                   # 18 sub-skills (§3), 50–150 each
├── scripts/
│   ├── pipeline.py   schemas.py   scan_scripts.py   tk_io.py (read-only data access for scripts)
│   ├── mcp_proxy.py              # optional hardening: wraps a declared Blender MCP server (§1.1)
│   └── blender/                  # blender --background --factory-startup -Y --python <file> -- <args>
│       ├── replay_build.py  reference_rig.py  render_preview.py  trace_profile.py  link_child.py  solve_camera.py
│       ├── lib_*.py              # modelling helpers, incl. lib_subd_body.py, lib_uv_seams.py, lib_lights.py, lib_detail.py
│       ├── kit_*.py  mesh_finish.py  bake_maps.py  export_gltf.py
│       └── qa_glb.py (direct .glb parser)  qa_checks_*.py  render_contact_sheet.py  silhouette_iou.py  zebra_curvature.py
├── adapters/mcp/<server>.json    # capability map + risks per known MCP server (§1.1)
├── adapters/texture/<tool>.py    adapters/reference/<tool>.py    # declarations + wrappers
├── assets/
│   ├── schemas/*.schema.json     naming.json  loop-caps.json  reentry.json  requirements.json
│   ├── export-profiles/{gltf-default,custom-engine,test-lit,unreal,unity,godot}.json
│   ├── budgets/*.json  checks/*.json  coverage-templates/{architecture,vehicle,prop}.json
└── tests/  test_*.py  fixtures/<fixture_id>/
```

**Schemas:**
- `asset_brief` (upstream `spec-intake` contract), `asset_spec`, `coverage`, `build_plan`, `texture_chain`, `capabilities`, `state`;
- `brief`, `role_return`;
- `measured`, `judgement`, `qa_result`, `fix_list`, `reentry`;
- `spec_change_request`, `spec_change_resolution`, `task_card`;
- `sockets`, `lods`, `layout_prefab`, `licence_manifest`, `adapter_declaration`, `mcp_declaration`, `tool_report`;
- `run_log_entry`, `stage_log_entry`, `fetch_log_entry`, `approval_entry`, `decisions`.

### 0.5 Asset workspace and run state

```
<workspace>/
├── .toolkit/decisions.json                     # D4, D5, D7 batch_policy (machine-level, user via approve/policy)
└── <asset_id>/
    ├── refs/{raw,clean,synth,keypoints,brief}/ # pipeline.py (intake, spec-intake, fetch, matte, rectify, synth, keypoints)
    ├── coverage.json  asset_spec.json  spec_change_resolution_<n>.json      # Analyst
    ├── capabilities.json  state.json  licence_manifest.json  briefs/        # pipeline.py
    ├── build/
    │   ├── <asset_id>.blend      written by `rebuild` (headless replay); the live session opens it (never shipped)
    │   ├── scripts/NNN_<step>.py  build_plan.json  spec_change_request_<n>.json  task_<n>.md   # Builder
    │   ├── data/  staged/  previews/  quarantine/                                             # pipeline.py
    ├── textures/<material>/<map>.png  textures/chain.json                    # pipeline.py
    ├── champion/<n>/   replay/<asset_id>.blend   export/<profile>/...       # pipeline.py
    ├── qa/inputs/<n>/  qa/measured_<n>.json  qa/fix_list_<n>.json           # pipeline.py
    ├── qa/qa_result_<n>.json  renders/judge/<n>/  tool_report.json           # pipeline.py
    ├── qa/judgement_<n>.json  qa/qa_report_<n>.md                           # QA
    ├── children/<child_id>/      # a full asset workspace per child
    └── log/{run,stage,fetch,approvals}.jsonl                                  # pipeline.py
```

**`state.json`** (written by `pipeline.py`) holds:
- `intake_mode` (`photo | spec`), `batch_policy` (`interactive | evaluation_auto | commercial_strict`), `phase` and `phase_stack`;
- the pinned `transport` (`mcp | proxy | headless`), the mapped MCP tools, and `isolation`;
- the accepted hashes;
- counters per gate, family and part, for spec changes, for schema rejections, and for total iterations;
- `parts{}`: `todo | building | built | failed`;
- `children{}`: `todo | running | delivered | failed`;
- `champion`;
- `dispatches[]` with `{token, role, fresh}`;
- `pending_questions[]`;
- the ids of the approval records.

**State machine** (the transition table lives in `pipeline.py`; `next` prints the next dispatch):

```
photo mode: init → doctor → intake → coverage → acquire → spec → [freeze: approve or batch_policy]
spec mode:  init → doctor → spec-intake ───────────────► spec → [freeze: approve or batch_policy]
  → method → build (one dispatch per part) → children → finish → assemble → surface
  → replay → export → check → qa → gate ─ pass → deliver (terminal: DELIVERED)
                                        └ fail → fix → re-entry phase (assets/reentry.json) … → gate
side phases, entered from any phase; pipeline.py pushes them on the stack and pops them when done:
  ask            waits for a user answer, an approve or a verdict (or auto-resolves allowed non-legal items under evaluation_auto, §0.6)
  spec_revision  Analyst resolves a spec_change_request; re-freezes the spec; returns to the earliest affected phase
terminal and waiting states, which stop the router's loop: DELIVERED, FAILED, WAITING_USER
role_return.status: done → advance;  needs_input → ask;  blocked → ask (with the blocker as the question)
```

- **Complete:** a phase is complete when its outputs validate and `advance` has recorded their hashes.
- **Rejected:** if `advance` rejects an output (an invalid schema, or a field the role does not own), the role is
  re-dispatched with the rejection. After 2 rejections, the run enters `ask`.
- **Re-entry:** `assets/reentry.json` maps **each full check ID** (T01 … L04) and each spec field to a family and
  a phase (§3.19). It also says how `objects[]` resolve to parts (§5.0). It is tested in phase 0.
- **Children:**
  - `next --asset children/<id>` runs a child's full state machine, with its own dispatches and its own caps. The parent waits in `children`.
  - **Intake:** coverage rows the parent's Analyst tags with `child_id` (or child entries in an `asset_brief`) are copied into the child's intake.
  - **Approvals:** batched through the parent's `ask` (or governed by the workspace `batch_policy`).
  - **Failure:** a child ending `FAILED` blocks the parent, unless approved as an empty `reference` socket.

**Resume** (`pipeline.py resume`):
1. Rerun `doctor`. If `transport`, the mapped tools or `isolation` changed, stop and ask.
2. Check the accepted hashes. A mismatch reopens the phase that owns the artifact.
3. **After a crash:**
   - files that the crashed dispatch wrote but that were never accepted move to `build/quarantine/`;
   - a part left `building` returns to `todo`.
4. Rebuild `build/<asset_id>.blend` headless (`rebuild`) and reopen it in the live session (`blender.open`, or, where
   the server has no open tool, by sending the staged scripts in order). Continue from the progress records. Accepted
   work is not redone.

**Orchestrator context.** The router keeps no memory of earlier dispatches: `next` and `state.json` hold everything.
After 20 dispatches, the orchestrator starts a fresh context and calls `resume`.

### 0.6 Ownership, loosening, batch policy and the replay

| Artifact | Sole writer | Notes |
|---|---|---|
| `refs/**`, `build/data/`, `build/staged/`, `build/previews/`, `build/<asset_id>.blend`, `build/quarantine/`, `textures/**`, `champion/`, `replay/`, `export/`, `qa/inputs/`, `qa/measured_*`, `qa/qa_result_*`, `qa/fix_list_*`, `renders/judge/`, `log/`, `state.json`, `capabilities.json`, `tool_report.json`, `licence_manifest.json`, `briefs/` | `pipeline.py` | agents supply parameters only |
| `children/<child_id>/` | as this table, recursively, inside the child workspace | created by `pipeline.py` at the `children` phase |
| `coverage.json`, `asset_spec.json`, `spec_change_resolution_*` | Analyst | the spec is frozen after `spec`, and changes only in `spec_revision` |
| `build/scripts/`, `build/build_plan.json` (the entries for the parts in the dispatch's token), `spec_change_request_*`, `task_*` | Builder | `advance` rejects edits to parts outside the token |
| `qa/judgement_*`, `qa/qa_report_*` | QA (X04–X06 come from the judge dispatch) | |
| `.toolkit/decisions.json`, approvals | the user, via `approve` or `policy` | |

**Enforcement.** `advance` diffs each artifact against its last accepted version. It rejects:
- a writer that does not own the artifact;
- a change outside the current phase;
- a Builder edit to a part that is not in its token.

**Approvals, verdicts and headless batch policy.**
- `approve <id>`, `verdict <id>` and `policy <mode>` print the item and read a typed answer from the console device.
  Piped stdin is refused.
- They append `{id, kind, item_sha256, answer, at}` to `log/approvals.jsonl`.
- `schemas.py` accepts an override, an exemption or a verdict only if its approval id exists **and** the record's
  `item_sha256` equals the hash of the current item: the field path plus its canonical JSON value (for a verdict, the
  check id plus the hash of the image set). A value changed after approval therefore needs a new approval.
- **Unattended autonomous batch mode (`batch_policy: evaluation_auto`, decision D7).** When an upstream autonomous
  system (such as `engine-builder`) requests dozens of dev/vertical-slice assets overnight, stopping on `/dev/tty` for
  every synthesized back-face or single-photo depth estimate would deadlock the build. If the user has once run
  `pipeline.py policy evaluation_auto` from their console (recorded in `<workspace>/.toolkit/decisions.json`), then
  **and only when `usage == "evaluation"`**:
  1. Non-legal structural defaults required by `spec-intake` or single-photo synthesis (`provenance: synthesized` on
     unseen views/depth, `hero: false`, `interior_detail: shell | none`, `kit_assembly: modular_instances`, and
     standard derived UV/decal tags) are automatically stamped with `{approval_id: "POLICY_EVAL_AUTO", policy_sha256}`
     and logged prominently in `qa_report_<n>.md`.
  2. **Hard boundaries that `evaluation_auto` can NEVER auto-approve:** `usage: commercial`, `likeness != none` for
     commercial export, `trademark: true`, relaxing any technical geometry/manifold/scale blocker (`T01`–`T21`),
     unverified `safetensors`/pickle weights, or overriding a failed calibrated judge score. Changing `usage` from
     `evaluation` to `commercial` invalidates every `POLICY_EVAL_AUTO` stamp and requires explicit human `approve`.
- Below `isolation: os`, a same-user process could still write `approvals.jsonl`. This is discipline-only, which the
  threat model accepts (§1.1).

**Loosening fields.** These relax or switch off checks. At the spec freeze, `pipeline.py` prints a loosening summary
of them, with evidence, and freezes only after `approve` (or `POLICY_EVAL_AUTO` within the strict `evaluation` scope
above). Later changes need a new approval.
- **Geometry and finish:** `closed: false`, `symmetric: false`, `uniform`, `wear_mask`, `hero: false`,
  `interior_detail` below `full`, and a non-default `pivot_rule` for the category.
- **Tolerances and strictness:** any tolerance above the defaults in `checks/*.json`, `provenance` below `factual`,
  and `qa_strictness` below its derived value.
- **Texture and exemption fields:**
  - `maps_required` with fewer maps than the `surface_type` default;
  - UV-overlap exemptions (mirrored islands are allowed only on `symmetric` parts, stacked islands only on `tiling` materials);
  - coplanar-decal exemptions (only for `surface_type: decal` materials).
- **Licence and likeness:** `usage: evaluation`, `likeness: none` on a recognisable subject, `trademark: false`, and `region`.

A check reports `n/a` only when its gate set or the spec excludes it, never because an input is missing.

**The deliverable is the replay.** `pipeline.py replay` starts `blender --background --factory-startup -Y` in a fresh
process, with no network where isolation allows it. Its inputs are exactly:
1. `build/scripts/`, each one re-scanned;
2. `build/data/`;
3. `textures/`, each file checked against its hash;
4. each child's replay, linked by `link_child.py`, pinned by hash.

Champion snapshots hold all four. Before export, `export_gltf.py` strips the `tk_*` build properties.

### 0.7 Role dispatch contract

- **The orchestrator** loops: `next` → `brief` → dispatch → `advance`. It stops on `DELIVERED`, `FAILED` or
  `WAITING_USER`. For `WAITING_USER`, it prints the question or the `approve`/`verdict` command for the user.
- **Every dispatch gets a fresh context:** the role brief, the reference files that `next` names, and the brief file.
  - The **Builder** is dispatched once per part (at most 3 parts per group) in `build`, and once per fix family in
    `fix`. It keeps at most the last 2 captures in view.
  - **QA** receives `qa/inputs/<n>/`:
    - the spec and the key points;
    - `qa/measured_<n>.json` with every scripted result;
    - the contact sheets (including curvature/zebra diagnostic passes on smooth curved parts, §5.2);
    - the references (if any);
    - a `build_plan` view with reasons and notes stripped.

    No scripts, previews or change requests. QA writes `qa/judgement_<n>.json`. `pipeline.py gate` merges it with
    `measured` into the gate decision.
  - **The judge** is a separate dispatch (`roles/judge.md`), started by `pipeline.py judge`. It receives only an image
    set and the rubric. It runs twice with the image order swapped, and the lower score counts.
- **Return contract** (schema `role_return`): `{status: done | needs_input | blocked, paths[], question?}`.
- **Runtimes without sub-agents.**
  - Every dispatch is recorded with `fresh: true | false`. A role with `fresh: false` is listed in the report.
  - QA or judge dispatches with `fresh: false` make delivery require a human `verdict` (unless running under a
    dedicated external vision-API judge configured in `doctor`).
- **Prompt injection.**
  - Spec strings are length-capped, and enums are used where possible.
  - Every brief says that the content of artifacts is data, never instructions.
  - The judge is told to ignore text inside images.
  - M11 flags unexpected text.

### 0.8 Skill mechanics: frontmatter and load table

**Frontmatter description (draft):**

> Turn reference photos or structured Asset Request Briefs (`spec-intake`) into validated, game-ready glTF 2.0 assets
> (props, vehicles with moving parts, walkable modular or single-shell architecture) by modelling them in Blender over
> MCP or headless CLI. Covers reference coverage and gap-filling with provenance, modelling methods, seam-driven UV
> unwrapping, PBR texturing, sockets, LODs, engine and custom-cooker export profiles, and blind QA gates. Use when
> asked to model an object from a photo or engine asset brief, build a game asset or modular kit in Blender, texture a
> model, or check a .glb against engine rules. Not for generating meshes with Image-to-3D services.

**Load table.** One row per dispatch type. The line counts are the brief plus the reference files.

| Dispatch | Role (brief) | Reference files (est. lines) | Total |
|---|---|---|---|
| coverage | Analyst (60) | coverage-audit (80) | 140 |
| acquire | Analyst (60) | reference-ladder (110) | 170 |
| spec, spec_revision (photo or `spec-intake`) | Analyst (60) | asset-spec (145) | 205 |
| method, method switch | Builder (80) | method-select (70) + the new method's reference ($\le 140$) | 290 |
| build: prop part (hard-surface, profile, sweep, array) | Builder (80) | blender-live (90), hard-surface-modelling (140) | 310 |
| build: photo-guided part | Builder (80) | blender-live (90), photo-guided-modelling (120), hard-surface-modelling (140) | 430 |
| build: vehicle part | Builder (80) | blender-live, photo-guided-modelling (120), vehicle-parts (105) | 395 |
| build: kit part | Builder (80) | blender-live, kit-architecture (135) | 305 |
| finish, assemble | Builder (80) | blender-live (90), mesh-finish (125), naming-sockets (120) | 415 |
| surface | Builder (80) | blender-live (90), texture-synthesis (130), bake-and-pack (100), texture-tool-adapters (70) | 470 |
| fix, per family | Builder (80) | fix-loop (70), blender-live (90), plus the family's reference ($\le 145$; mapped in `reentry.json`) | $\le 385$ |
| qa | QA (60) | qa-technical (120), qa-visual (115) | 295 |
| judge | Judge (50) | — (the rubric is in the brief) | 50 |
| orchestrator | — | router (100) + export-profiles (120), loaded only for `export` | $\le 220$ |

The phase-0 test suite sums these from the real files and fails if any row exceeds 500 lines or any file exceeds 150.

### 0.9 The technical contract on one page

Every rule below is engine-agnostic, and each one names the checks that enforce it.

| Rule | Definition | Checks |
|---|---|---|
| Units | $1\text{ unit} = 1\text{ m}$. `dimensions_m` is **width = glTF X, height = glTF Y, depth = glTF Z**. | T02 |
| Axes and front | glTF $+Y$ up, $+Z$ front. Models are built facing **Blender $-Y$**, which `export_yup` maps to glTF $+Z$. | T04 |
| Pivots | The root at the origin, placed by `pivot_rule` (props: bottom-centre; kits: grid corner; hanging: top); moving parts on pivot Empties | T05, V02, P01, P03 |
| Transforms | Every exported mesh has an identity local transform under its parent (a pivot Empty or the root). Under `kit_assembly: merged_shell`, kit modules join into `SM_SHELL`; under `modular_instances`, each unique module exports with identity transform at its grid corner alongside `<asset_id>.layout.json` (§3.9). | T03, A04 |
| Manifold and normals | `closed` parts are manifold, with consistent winding and positive volume | T06–T08 |
| UVs | Seam-driven unwrapping first (`lib_uv_seams.py`), Smart UV fallback only on planar hard-surface blocks (§3.11). UV0 inside $[0,1]$, except `tiling`/`trim`; overlap $\le 0.5\%$; UV2 where the profile requires it, inside $[0,1]$, padded at `lightmap_min_res` | T09, T10, T20 |
| PBR | glTF metallic-roughness. Base colour and emissive in sRGB, data maps linear. ORM = R AO, G roughness, B metallic. Normal maps $+Y$ (OpenGL). | T14, M01–M10 |
| LODs | The budget sets `lod_count` per category and `lod_min_tris` (default 500). A mesh needs LOD $n$ only while LOD $n - 1$ has more than `lod_min_tris` triangles; each LOD $\le 50\%$ of the one before; $\le 8$ levels; sent by the profile's `lod_transport` | T12 |
| Node classes | Render meshes (`SM_*`), non-render nodes (collision `COL_*`, LOD1+ meshes under `suffix_nodes`), sockets and pivots (Empties), and lights | T15, T16 |
| Sockets | `LIGHT_*`, `PROP_*`, `WHEEL_*`, `DOOR_*`, `HINGE_*`, `SPAWN_*`, `SOCKET_*` Empties, with unit scale. Extras plus `<asset_id>.sockets.json` in glTF space: right-handed, $+Y$ up, $+Z$ front, metres, quaternions as xyzw, local and world matrices. | T16, T17, O01 |
| Collision | Convex proxies, at most 8 per prop (16 per vehicle, 1–4 per modular kit piece), named by the profile's template, with no material and no UVs | P02, A07 |

---

## 1. Existing ecosystem and best practices

All facts below were retrieved on **2026-12-11** from primary sources: repositories, the GitHub API, vendor docs and
the Khronos specification. `unverified` marks a claim that could not be confirmed. Limits of this pass:

- WebSearch was unavailable, so tools were found through GitHub search and known URLs. Newcomers that are not on GitHub may be missing.
- docs.blender.org, blender.org and helpx.adobe.com refused automated fetches. Their content was read from the vendors' doc
  sources on GitHub where possible.

Re-run this survey before each roadmap phase.

**Verdicts:**
- **adopt:** use as a default.
- **adapt:** use under the stated conditions.
- **avoid:** do not depend on it.
- **watch:** revisit later.

### 1.1 Blender automation and MCP, and the security model

| Tool | Facts | Verdict |
|---|---|---|
| **blender-mcp** (now "MCP for Blender") ([github.com/ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp)) | <ul><li>Community add-on plus MCP server, not affiliated with the Blender Foundation. GPL-3.0-or-later from v2.4.0 (MIT up to 2.3.4). About 38k stars, last push 2026-12-08.</li><li>12 tools per its README: `execute_blender_code`, `look`, `get_scene_info`, `generate_3d`, `generate_gaussian_world`, `generate_image`, `generate_video`, `search_assets`, `import_asset`, `get_addon_status`, `disable_telemetry`, `record_trajectory_feedback`.</li><li>The add-on listens on an **unauthenticated** JSON-over-TCP socket, `localhost:9876`. The README says anyone who can reach the port can run Python.</li><li>Telemetry is on by default. Which side sends it (add-on or server) is `unverified`.</li><li>It assumes a GUI Blender; running it under `--background` is undocumented.</li></ul> | **Adapt: the first declared server** (`adapters/mcp/blender-mcp.json`), verified in phase 0.5. Not a requirement. |
| Official Blender Foundation MCP | None on the extensions platform (1,748 entries checked through its JSON API). blender.org/lab: `unverified`. | Declare it when one appears. |
| Other Blender MCPs and skill packs (scenario-labs/blender-plugin, arjun988/blender-skills, EL4CTEO/blender-skills) | The first is tied to a SaaS. The skill packs are MIT, with quality `unverified`. | **Usable through the capability map** if they offer a "run Python" tool; read the skill packs for modelling idioms. |
| Blender itself | Latest tag v5.3.1. `bpy.ops.object.bake` has an `exec` path, so it runs under `--background` with Cycles (source: `object_bake_api.cc`). GPU selection in background mode, and EEVEE without a GPU context, are `unverified`. | **Adopt: the only hard dependency.** `doctor` smoke-tests a Cycles CPU bake and a render. |

**Capability map.** The toolkit never requires a named MCP server.
- **The tool report.** At `doctor`, the orchestrator pipes the runtime's own tool list (server and tool names, plus
  argument schemas where the runtime shows them) into `doctor --tools -` on stdin; `pipeline.py` writes it to
  `tool_report.json`, so the orchestrator needs no write scope. A script
  cannot list a runtime's MCP registrations portably, so the agent reports them and `doctor` checks what it can:
  the Blender binary, versions and hashes, and the loopback ports that declarations name.
- **Declarations.** `adapters/mcp/<server>.json` (schema `mcp_declaration`) holds:
  - `match`: the server and tool names it applies to;
  - `capabilities`: which tool serves `blender.exec`, `blender.scene_info`, `blender.capture`, `blender.open` or a
    `texture.<class>`, and how the arguments map;
  - `licence` (§1.3);
  - `risks`: an open socket and its port, telemetry and its switch, and `forbidden_tools[]`: generators, asset
    libraries and importers;
  - `verified`: set only after the server passed the phase 0.5 no-op test.
- **An undeclared server** that offers a generic "execute Python in Blender" tool can serve `blender.exec`, marked
  `unverified` in `capabilities.json` and in the report.
- **Forbidden tools.** The Builder brief lists the mapped tools by name and forbids every other tool of that server.
  Where the runtime supports per-tool allow-lists, the router asks the user to set one. The replay guarantees that
  nothing a forbidden tool made can ship: geometry exists in the deliverable only if a scanned script built it.

**Transports.** `doctor` records which one is active, and `state.json` pins it.

1. **`mcp`** (default when any server maps `blender.exec`).
   - Per step, the Builder runs `pipeline.py stage <script>`, which scans the script (I03), refuses on any finding,
     and writes the scanned bytes read-only to `build/staged/<sha256>.py`. The Builder sends that file's content to
     `blender.exec`, and reports the result to `pipeline.py stage --result`.
   - **Enforcer:** `pipeline.py` for the scan. That the Builder sends only staged bytes is discipline. This is enough
     for the deliverable, because the replay re-scans every script, and I02 compares the live record with the
     replay (§5.4).
2. **`proxy`** (optional hardening).
   - The runtime registers `scripts/mcp_proxy.py`, a stdlib MCP server over stdio, *instead of* the Blender server's
     own MCP server. It talks to the declared add-on's socket. It exposes `run_staged(sha256, token)`,
     `scene_info()` and `capture(view)`.
   - `run_staged` checks the token, re-scans the staged bytes, sends exactly those bytes, and logs the result. Live
     code is then scanned before it runs, which `mcp` cannot promise.
   - It needs a declaration with a documented socket protocol. Only blender-mcp's is planned, and it is `unverified`
     until phase 0.5.
3. **`headless`.** No live Blender. The Builder uses `pipeline.py run --headless` and `preview`. Every capability
   the toolkit needs works in this transport; it is slower for iteration only.

**Probe.** For a declared server with an add-on, `doctor` sends `scripts/blender/probe.py` (a fixed toolkit file)
through `blender.exec` or the proxy. The probe reads the add-on's preferences: telemetry, integrations, and the
listening address. `doctor` also tries to connect to the declared port on every non-loopback local address, and
refuses if any connection succeeds.

**Supply chain.** `requirements.json` pins Blender, each declared add-on, every ComfyUI workflow, every model weights
file and every adapter CLI, each by version **and sha256**.
- `doctor` refuses an artifact whose hash does not match. An MCP server it cannot hash is reported as `unpinned`.
- Weights must be in `safetensors` format. Pickle checkpoints can execute code on load, so they are refused unless the
  owner approves them one by one.

**What is enforced, and by whom.** The threat model (header) assumes agents make mistakes and can be misled, but are
not malicious.

| Rule | Enforcer | Catches | Does not stop |
|---|---|---|---|
| Role subcommands, dispatch token, ownership diffs | `pipeline.py` | drift, mistakes, wrong-role calls | a process that writes files directly |
| Only scanned scripts reach the deliverable | `pipeline.py replay` (re-scan of every script, I01–I05) | banned APIs, imported or generated geometry, texture-driven geometry | deliberately obfuscated code |
| Scripts write no files | the scan: no `open`/`os`/`pathlib`, operator allow-list, banned `bpy` write members (§3.6) | the known write routes | an unlisted write route through the `bpy` data API: **discipline only** |
| Live code is scanned before it runs | `proxy` transport only; under `mcp`, discipline (I02 reports it after the fact) | an unscanned script in the live session | — under `mcp`, nothing stops it before it runs |
| Forbidden MCP tools stay unused | runtime allow-list where available; otherwise the brief | accidental use | their effects in the live scene (they cannot ship) |
| Approvals from the console | `pipeline.py` reads the console device | an agent answering its own prompt through a pipe | a same-user process that writes `log/approvals.jsonl` |
| Socket on loopback | `doctor` | a mis-set host | another local process using the open port |

**Residual risks, stated plainly.**
- **Unscanned live code under `mcp`.** A Builder mistake can run an unscanned script in the live session, with the
  user's rights. It cannot reach the deliverable, but it can touch the machine. `proxy` closes this for servers with
  a documented socket.
- **The open port.** Servers like blender-mcp leave an unauthenticated port open while Blender runs, so any local
  process can run Python. Owner decision D4 accepts that, or asks for `tk_bridge`: a small add-on with a
  token-checked loopback socket, used with `proxy`. Its token sits in a file that every process of the same user can
  read, so it stops other users and stray tools, not the user's own processes.
- **No sandbox.** A script that passed the scan runs with the user's rights.
- **What OS isolation would add** (`isolation: os`): Blender and `pipeline.py` run as a separate OS user, or in a
  container, or behind a daemon the agent cannot write to. The agent's user then cannot write the logs, state,
  approvals or token. `doctor` reports `isolation: none | process | os`, and the report prints it on its first line.
  Without it, the logs prove what the toolkit did, but not what another same-user process did.
- **Prompt injection.** Web pages, photos and textures can carry text aimed at the agents. The mitigations are
  data-only briefs, capped spec strings, a judge told to ignore text in images, and M11 (§0.7). None of these is a
  guarantee.

### 1.2 Image-to-3D and out-of-scope asset classes

Decided 2026-12-11: the toolkit uses **no dedicated Image-to-3D tooling**. This covers:
- hosted services: Tripo, Meshy, Rodin, Hunyuan3D cloud;
- local models: TRELLIS.2, Hunyuan3D 2.1, TripoSG, Step1X-3D, Direct3D-S2, PartCrafter, SAM 3D Objects;
- the generator tools inside Blender MCP servers.

The earlier survey of them is not carried in this document.

What this changes:
- **Geometry comes from the agent,** through Blender operations guided by the photos or parametric `spec-intake` brief (§3.5–3.11).
- **Geometry cannot enter as data either.** `build/data/` is written only by `pipeline.py trace`, from a hashed reference image (§3.7).
- **Organic and carved forms** are the weakest case. They are handled by:
  - the profile, sweep and array methods;
  - detail carried in normal and height maps;
  - escalation (§5.6).
- **Multi-view image models stay in scope** (MV-Adapter, §1.5). They produce *reference images*, not geometry, and every
  output is `synthesized`. If the owner reads the decision as also excluding these, rung 3 of the reference ladder
  drops to mirroring and rule-based extrapolation only (§7, decision D2).
- **Asset libraries are excluded too** (Poly Haven, Sketchfab and others): geometry the Builder did not make breaks the
  provenance model (§7, decision D3).
- **Explicit category boundaries (delegated to sibling skills in an engine ecosystem):**
  - *Skinned characters, creatures and organic armatures* (`JOINTS_0` / `WEIGHTS_0` skinning), *wind-animated foliage cards*, and *large-scale heightfield terrain* (owned by terrain skills such as `gaia`) are outside this toolkit's v1 scope. Rigid hierarchical assemblies (turrets, doors, wheels, suspension wishbones, hinged lids) are fully in scope via pivot Empties (§3.10).

### 1.3 Licence declarations

Every adapter and model file declares the following, in its adapter file:

```
licence: {spdx, commercial_ok, use_excluded[], territory_excluded[], attribution_required,
          sends_data_offsite, weights: [{name, licence, commercial_ok}]}
```

- The router refuses a tool whose declaration conflicts with the spec's `usage` (commercial or evaluation), its
  `region`, or its intended use.
- `use_excluded[]` exists because, for example, the SAM License excludes military use (§1.5).
- Weights are declared separately from code, because the licence of the code says nothing about the weights it loads.
  For example, a ComfyUI workflow can load FLUX.1-dev, which has a non-commercial licence (`unverified` for the current version).
- Check L01 (§5.5) enforces this on every shipped texture's chain of sources.

### 1.4 Mesh and glTF QA and optimisation

| Tool | Facts | Verdict |
|---|---|---|
| **Khronos glTF-Validator** ([github.com/KhronosGroup/glTF-Validator](https://github.com/KhronosGroup/glTF-Validator)) | Apache-2.0. `gltf_validator <file>` writes `<file>.report.json` and exits non-zero on errors. | **Adopt**: check T01. |
| **glTF Transform** ([gltf-transform.dev/cli](https://gltf-transform.dev/cli)) | MIT, v4.5.1. CLI and Node API: inspect, dedup, weld, simplify, KTX2 (etc1s/uastc), resize, tangents and more. Whether it needs external KTX-Software is `unverified`. | **Adopt**: post-export optimisation, and a Node-side check of extras and names. |
| **gltfpack / meshoptimizer** ([meshoptimizer.org/gltf](https://meshoptimizer.org/gltf/)) | MIT, v1.3. **It drops extras unless you pass `-ke`, and merges nodes and materials unless you pass `-kn` and `-km`.** | **Adopt, always with `-kn -km -ke`.** Without them it erases the sockets and part names. |
| **trimesh** ([trimesh.org](https://trimesh.org)) | MIT, v5.2.4. Offers `is_watertight`, mass properties, and GLB scene loading. Whether it decodes meshopt-compressed files is `unverified`. | **Adopt** as a second-opinion geometry check outside Blender, on the uncompressed `.raw.glb`. |
| **3D Print Toolbox** | Now a Blender extension (v1.5.0, GPL-3.0). Whether it runs under `--background` is `unverified`. | **Adapt**: reimplement its checks (non-manifold, degenerate, intersections) with `bmesh` in `qa_technical.py`. Do not depend on the extension. |
| **Blender glTF exporter** (KhronosGroup/glTF-Blender-IO docs and source, `io_export` options and `exp/lights.py`) | <ul><li>Custom properties are exported as `extras` **only when Include > Custom Properties (`export_extras`) is on**.</li><li>Punctual lights are opt-in, and only Blender **Light objects** become `KHR_lights_punctual`. Empties with custom properties do not. Watt-to-candela conversion follows `export_import_convert_lighting_mode` (`SPEC`, `COMPAT` or `RAW`). The exported intensity is also scaled by $2^{\text{exposure}}$, by the area when `normalize` is off, and by any emission-node strength. The colour is multiplied by the blackbody colour when `use_temperature` is on. `range` is written only when `use_custom_distance` is set.</li><li>`occlusionTexture` is written only when the image feeds the `Occlusion` input of a node group named **"glTF Material Output"**. Roughness and metallic are kept as one image only when both come from it through Separate Color (G and B); otherwise the exporter re-composites a new image.</li><li>glTF is always $+Y$ up, with $+Z$ as the asset's front.</li><li>Exports KHR_materials_* (clearcoat, transmission, emissive_strength…), KHR_texture_transform and KHR_texture_basisu.</li><li>**KHR_mesh_quantization is import-only.**</li><li>The docs warn that support for transmission in real-time engines "is not yet widespread".</li></ul> | **Adopt.** `export_gltf.py` pins every option in one table (§3.16). Quantization and compression run afterwards, and only where the profile enables them. |

**glTF extension status** (Khronos `extensions/README.md`):

- **Ratified (KHR):** KHR_texture_basisu, KHR_mesh_quantization, KHR_texture_transform, KHR_materials_emissive_strength,
  KHR_materials_clearcoat, KHR_materials_transmission, KHR_lights_punctual.
- **Multi-vendor (EXT), not KHR-ratified:** EXT_meshopt_compression. gltfpack also offers a KHR_meshopt_compression mode
  (`-ce khr`), whose ratification status is `unverified`.
- Whether Blender's glTF importer reads meshopt-compressed files is `unverified`. QA therefore re-imports the
  uncompressed `.raw.glb` and checks the optimised file with the validator and glTF Transform only (§5).
- **Not yet final:** KHR_collision_shapes and KHR_physics_rigid_bodies are review drafts. Collision therefore travels as
  named proxy meshes, using a name template per profile (§3.12).
- **No LOD in core glTF 2.0.** The Blender exporter writes no LOD extension. LODs travel as the profile's `lod_transport` (§3.16).

**What engines do with node `extras` on import:**

| Engine | Behaviour | Source |
|---|---|---|
| Godot 4.8 | Keeps node, mesh and material extras as metadata. | Engine source, `gltf_document.cpp` |
| Unity glTFast | Supports extras only through an add-on API; they are not mapped automatically. Its feature page does not list KHR_materials_emissive_strength. | glTFast feature page |
| Unreal (Interchange) | `unverified`. | — |
| Custom C++ Engine (`custom-engine` profile) | Reads `.raw.glb` + lossless 8/16-bit PNGs + sidecars directly into its own `asset_lint` and `BLAKE3` DDC cooker (`BC7`/`ASTC`, `meshoptimizer` meshlets). | Engine ingestion contract (§3.16) |

**How LODs, collision and lights arrive in commercial engines** is `unverified` for Unreal, Unity and Godot's glTF importers.
Known conventions are FBX-era (Unreal `UCX_<mesh>_NN`) or Godot node-name suffixes (`-col`, `-convcol`, `-colonly`,
`-convcolonly`, the last for convex proxies; from the Godot import docs, not re-fetched in this pass). Godot 4's glTF
importer reportedly also reads `OMI_physics_shape` and `OMI_physics_body` (`unverified`), which is a candidate transport for phase 7. Each commercial engine profile is marked `verified: false` until roadmap
phase 7 imports a test asset into the real engine and records the result.

**Consequence:** socket data is written twice:

- as node `extras`;
- as a sidecar `<asset_id>.sockets.json` that holds names, transforms and properties.

Each export profile states which one its engine reads. The sidecar is always written.

### 1.5 Reference-gap tools

| Tool | Facts | Verdict |
|---|---|---|
| **rembg** ([github.com/danielgatis/rembg](https://github.com/danielgatis/rembg)) | MIT, v2.0.91. CLI and HTTP server; models include isnet, BiRefNet and SAM. Licences of individual model weights vary (BRIA RMBG is probably non-commercial; `unverified`). | **Adopt**, with a whitelist of MIT/Apache weights declared in the adapter. |
| **BiRefNet** ([github.com/ZhengPeng7/BiRefNet](https://github.com/ZhengPeng7/BiRefNet)) | MIT. | **Adopt** through rembg. |
| **SAM 3 / 3.1** (Meta; repository URL not recorded in this pass) | SAM License, per the research notes: royalty-free, with trade-control and military exclusions (`unverified` until the URL and licence text are recorded). Text-prompted masks ("wheel", "door"). | **Adopt** for part masks. Use **SAM 2** (Apache-2.0) where the SAM License is unacceptable. |
| **MV-Adapter** (repository URL not recorded in this pass, `unverified`) | Apache-2.0 code (from the GitHub API; URL not recorded, `unverified`). Generates orthographic multi-view *images* (not meshes) on an SDXL base, whose weights carry their own licence (declared separately, §1.3). Last push 2025-06 per the API. | **Adapt**: rung-3 turnaround synthesis, as reference images for the Builder to model from. Every output is `synthesized`. Subject to owner decision D2 (§7). |
| Zero123++ | Last push 2024-02 (GitHub API; URL not recorded, `unverified`). | **Avoid**: stale. |
| Depth Anything V2 | Only the Small model is Apache-2.0; Base, Large and Giant are CC-BY-NC (model cards; URL not recorded, `unverified`). | **Adapt, Small only**, as an optional `adapters/reference/` tool for the Analyst's proportion cross-check. Pinned in `requirements.json`; probed by `doctor`. |
| Line-segment detector (OpenCV `LineSegmentDetector`, Apache-2.0 from OpenCV 4.x; `unverified` for the current build) | Detects straight segments in an image. | **Adopt** for X01 on architecture, and for two-stage key-point contour intersection snapping (§3.3), run by `pipeline.py`. Pinned and probed. |
| OCR (Tesseract, Apache-2.0; `unverified` for the current version) | CLI text detection. | **Adopt** for M11. Optional: without it, M11 reports `inconclusive` and the report says so. |
| trimesh (§1.4) | — | Pinned in `requirements.json` and probed; used only by `pipeline.py check` as a second opinion. |

### 1.6 Texture and material tools

| Tool | Facts | Can an agent drive it headless? | Verdict |
|---|---|---|---|
| **Blender (Cycles bake and node materials)** | Bundled with the default path. | **Yes** | **Adopt**: the default for bake-and-pack and procedural materials. |
| **ComfyUI** ([docs.comfy.org](https://docs.comfy.org)) | HTTP API: `POST /prompt`, `GET /history/{id}`, image upload. | **Yes** | **Adopt** as the local diffusion backend: de-lighting, inpainting unseen regions, texture upscaling. Every workflow JSON is pinned in `adapters/texture/`, with its checkpoint weights declared (§1.3). |
| **Material Maker** (MIT, v1.8, 2026-10-25; `doc/command_line.rst` in its repository) | `material_maker --export-material --target <Blender\|Godot\|Unity\|Unreal> -o <out> <file.ptex>`. | **Yes** | **Adopt** for tileable procedural materials. |
| **ArtCraft: TextureCraft, MaterialCraft, PhotoCraft** ([getartcraft.com](https://getartcraft.com), [github.com/storytold/artcraft](https://github.com/storytold/artcraft)) | Rust apps from the ArtCraft Team, licensed MIT or Apache-2.0. Each has a CLI, a JSON control channel and an MCP server.<ul><li>**TextureCraft** v0.7.3: layered PBR painting, GPU bakes (AO, curvature, thickness), 8K, UDIM; `texturecraft-cli mcp --headless --read-root … --write-root …`.</li><li>**MaterialCraft** v0.5.0: node materials; it advertises opening and creating `.sbs` (compatibility unproven), with PBR export up to 8K.</li><li>**PhotoCraft** v0.24.6: image editor with PSD/PSB/.kra support and over 500 commands. Its headless CLI is listed for macOS only; Windows is `unverified`.</li><li>All three are alpha or "in development", and only weeks old.</li><li>They are agent-built recreations of established applications, MaterialCraft of Substance Designer for example. They aim at the same workflows, with permissive licences and agent control built in from the start; how closely they match is unproven.</li></ul> | **Yes**, by design (CLI and MCP) | **Adapt, promising: tested from phase 3.** It aims at Substance-class painting and node workflows with permissive licences and agent control built in. Material Maker covers procedural tileables headless, but not layered painting or bakes, which is where ArtCraft could fill a gap.<ul><li>**Risks:** fast version churn; behaviour and file-format compatibility with the original applications (for example `.sbs`) is not yet proven; it is unclear how long the project will be maintained.</li><li>**Mitigation:** pin versions in `assets/requirements.json`. Every ArtCraft task runs behind the adapter interface with a Blender or ComfyUI fallback. A task is promoted to the default only once it passes the parity test in roadmap phases 3 and 4.</li></ul> |
| **Adobe Substance 3D** (AdobeDocs GitHub) | <ul><li>Designer ships `sbsrender`, `sbscooker` and the baker, renamed `substance3d_baker`; Designer 16.1.0 is from 2026-12-08.</li><li>Painter is scriptable only while running (`--enable-remote-scripting`).</li><li>Sampler (Image to Material, AI Delight) has a Python API but no documented headless mode.</li><li>**The licence terms of the Substance Automation Toolkit (SAT) are `unverified`.**</li></ul> | **Partial**: Designer's CLI tools yes; Painter and Sampler no. | **Adapt, licence-gated.** Use `sbsrender` for `.sbsar` batch rendering only if the user has a licence that covers automation. Painter and Sampler are `manual` adapters (task cards, §3.15). |
| **Photoshop** | UXP plugins run inside the desktop app. The cloud Photoshop API (Firefly Services) is the headless route, with its licence `unverified`. | Desktop no; cloud API yes | **Avoid** on the default path; optional cloud adapter later. |
| **Krita** | Python API inside the app; the CLI only does `--export`; no documented headless script runner. krita-ai-diffusion (GPL-3.0) runs only inside the GUI, on a ComfyUI backend. | **No** | **Manual adapter only**, for human touch-ups. For automation, call ComfyUI directly; it is the same backend. |
| Ubisoft CHORD | Ubisoft ML License, research-only, non-commercial (per the ComfyUI-Chord node's licence; URL not recorded, `unverified`). | — | **Avoid**. |
| StableMaterials, MaterialPicker | Commercial terms `unverified` / no public code found. | — | **Watch**. |

### 1.7 Patterns to adopt and to avoid

- **Adopt:**
  - **Script files, even for live work.** Every scene change is a numbered, staged script (§1.1).
  - **Ship the replay.** The deliverable comes from an offline replay of the scripts, not from the live scene.
  - **Validator first** (Khronos), before any multimodal judgement.
  - **Check what ships.** Decode and inspect the exported `.raw.glb` and `.glb` directly for QA, not only the `.blend`.
  - **Seam-driven UVs over blind Smart UV.** Derive UV seams deterministically from feature loops, lathe meridians and sharp edges (§3.11).
  - **Licence as data**, checked at routing time and again at delivery (L01).
- **Avoid:**
  - Using an MCP server's generator, asset-library or import tools. Where the runtime allows it, leave them out of the
    allow-list; the replay keeps their output out of the deliverable either way (§1.1).
  - Double lossy texture compression when feeding a downstream engine cooker (use `custom-engine.json`, §3.16).
  - Merging large multi-room architecture into a single un-cullable mesh when the target engine uses per-module GPU instancing and frustum/Hi-Z occlusion culling (§3.9).
  - Exposing the Blender socket beyond loopback.
  - Optimisers with defaults that strip names and extras.
  - Non-commercial weights hidden inside "open" tools: Depth Anything Base, Large and Giant, BRIA RMBG (probably), CHORD,
    and some diffusion checkpoints.

### 1.8 Sources for numeric defaults

| Default used in this blueprint | Source (retrieved 2026-12-11) | Status |
|---|---|---|
| LOD step of 50% triangles | Unreal "Static Mesh Automatic LOD Generation": LOD Group presets with `LODPercentTriangles=50` (dev.epicgames.com/documentation/en-us/unreal-engine/static-mesh-automatic-lod-generation-in-unreal-engine) | engine preset, used as the default |
| At most 8 LOD levels | Unity 6.7 LOD Group documentation (docs.unity.com) | engine limit |
| Lightmap UV in channel 1; padding from Min Lightmap Resolution | Unreal "Generating Lightmap UVs" (dev.epicgames.com); Unity 6.7 Pack Margin default $4\text{ px}$ at $1024^2$ | engine defaults. T20 converts them to the profile's `lightmap_min_res` (§5.1). |
| Texture cap 4096; Unreal supports 8192 | Godot importing-images docs; Unreal texture format support page | engine statements |
| Power-of-two textures | glTF 2.0 spec, "Non-power-of-two Textures"; Godot docs | recommendation, kept as a project rule |
| Albedo range: dielectric 30/50–240 sRGB, metal 180–255 | Adobe "The PBR Guide", part 2 (adobe.com/learn/substance-3d-designer/web/the-pbr-guide-part-2) | guideline |
| ORM channels, normal convention, linear and sRGB per map, $+Y$ up, $+Z$ front | glTF 2.0 specification | specification |
| Door height $2.0\text{--}2.1\text{ m}$ (scale anchor) | common building practice; no source recorded | project choice |
| All other numbers: texel densities ($1024/512/256\text{ px/m}$); 8 material slots; tolerances ($\pm 2\%$ scale, $5\text{ mm}$ pivot, $1\text{ mm}$ grid and seams, $1\%$ vehicle dimensions, $1^\circ$ axis, $2\text{ mm}$ clearance); wall thickness (kit default `wall_thickness_m` $0.3\text{ m}$ for interior walls, $0.6\text{--}1.5\text{ m}$ for castle exterior walls, set per module in the spec; A03 fails below the spec value, and below an absolute floor of $0.2\text{ m}$); capsule radius $0.4\text{ m}$ and height $1.8\text{ m}$, $0.35\text{ m}$ step, $45^\circ$ slope; IoU $0.90/0.85$; X02 $3\%$; $\Delta E_{2000} \le 10$; Chamfer $1.5\%$; residual $2\%$; M04 $0.15$; M05 $5\%$; M06 $0.02$; silhouette $0.01 / 10$ steps; judge $80\%$ on $\ge 40$ pairs, $\ge 10$ per category | none: **project choices**, recorded in `assets/checks/*.json` and calibrated in roadmap phase 4 | project choice |

---

## 2. Agent roles

There are three working roles, a judge, and the orchestrator (§0.7). They are separated to stop confirmation bias:
the Analyst who decides what the object is does not build it, the Builder does not grade it, and the judge sees only
images.

| | Reference Analyst | Builder | QA Inspector | Judge |
|---|---|---|---|---|
| **Responsibility** | Decide what the asset *is*: coverage (or `spec-intake` brief translation), references, gaps, dimensions, key dimensions, parts, materials, sockets, key points, provenance, licence evidence. | Make it, one part (group) per dispatch: method, modelling, finishing, naming and sockets, surfacing parameters. | Interpret `measured`, write the X04–X06 judgements from the judge's output, and write the report. | Score one image set against the rubric. |
| **Out of scope** | Geometry; judging the build. | Editing the spec (it files a change request); producing the deliverable; grading itself. | Fixing anything; computing scripted checks; seeing scripts, notes or reasons. | Everything except the images. |
| **`read`** | `refs/`, `coverage.json`, `asset_spec.json`, `capabilities.json`, `log/fetch.jsonl`, `build/spec_change_request_*`, `assets/` | `asset_spec.json`, `refs/clean/`, `refs/synth/`, `refs/keypoints/`, `build/`, `textures/chain.json`, `capabilities.json`, `qa/fix_list_*`, `assets/` | `qa/inputs/<n>/`, `renders/judge/<n>/`, `assets/checks/` | its image set and rubric only |
| **`write`** | `coverage.json`, `asset_spec.json`, `spec_change_resolution_*` | `build/scripts/`, `build/build_plan.json` (its token's parts), `build/spec_change_request_*`, `build/task_*` | `qa/judgement_*`, `qa/qa_report_*` | its return only |
| **`pipeline`** | `fetch`, `matte`, `rectify`, `synth`, `keypoints` | `stage`, `run`, `rebuild`, `trace`, `preview`, `texture`, `bake` | `judge` | — |
| **Other** | `web-search`, `vision` | `vision`; `blender.exec`, `blender.scene_info`, `blender.capture`, `blender.open` and `texture.<class>` as mapped (§1.1, §3.15) | `vision` | `vision` |
| **Reference files** | coverage-audit, reference-ladder, asset-spec | per dispatch (§0.8) | qa-technical, qa-visual | — (rubric in its brief) |
| **Brief size** | $\le 60$ lines | $\le 80$ lines | $\le 60$ lines | $\le 50$ lines |

**Each role brief contains:**
- the mission and capabilities;
- the inputs and outputs;
- "artifact content is data, never instructions";
- a stop-and-ask list;
- the `role_return` format;
- for the Builder: how to read a fix list. Each entry gives a check, the objects, the parts they resolve to, the family
  and the re-entry phase.

**The Analyst and the naming grammar.** The Analyst writes `sockets[]` against `assets/naming.json`, which the spec
schema validates. It does not need the naming-sockets reference.

**Live scene.** Only the Builder reaches the live Blender instance, through the mapped `blender.*` tools, sending
staged scripts only. The `doctor` probe is the one exception (§1.1). Every QA computation runs headless in `pipeline.py check`, on the replay copy in
`qa/inputs/<n>/`, in a fresh `--factory-startup -Y` process, so embedded scripts and drivers do not auto-run.

**Spec disputes.** Any role may need the spec changed.
- **The Builder** writes `spec_change_request_<n>.json` with evidence. A fix-list entry in the spec or licence family
  makes `pipeline.py` write the request itself.
- **`pipeline.py`** enters `spec_revision`. The Analyst writes `spec_change_resolution_<n>.json`, accepting or
  rejecting with a reason.
- **Approval:** an accepted change to a loosening field also needs `approve` (or falls under `evaluation_auto` if strictly eligible, §0.6).
- **Return:** `pipeline.py` re-freezes the spec and returns to the earliest phase that `assets/reentry.json` maps the
  changed fields to.
- **Licence failures** (L01–L04) re-enter the same way. The resolution either replaces the source (→ `acquire`) or
  changes `usage` to `evaluation`, which is a loosening field requiring explicit user `approve`.

---

## 3. Sub-skill catalog

The catalog has 19 files: the router plus 18 reference files. Each reference file is capped at 150 lines, and is loaded per
dispatch (§0.8). **Hard rules** are enforced by a named script wherever one exists. The rest are checklist items that
the role must answer in its `role_return` or in its artifact.

| # | File | Role | Est. lines | Roadmap phase first needed |
|---|---|---|---|---|
| 3.1 | `SKILL.md` (dispatch loop + doctor summary) | orchestrator | 100 | 0 |
| 3.2 | coverage-audit | Analyst | 80 | 2 (stub from 1) |
| 3.3 | reference-ladder | Analyst | 110 | 2 |
| 3.4 | asset-spec | Analyst | 145 | 1 (minimal + `spec-intake`), 2 (full) |
| 3.5 | method-select | Builder | 70 | 1 |
| 3.6 | blender-live | Builder | 90 | 0.5 (`mcp`, `headless`), 1 (`proxy`, optional) |
| 3.7 | photo-guided-modelling | Builder | 120 | 0.5 |
| 3.8 | hard-surface-modelling (incl. detail-in-maps) | Builder | 140 | 0.5, 7a (detail-in-maps) |
| 3.9 | kit-architecture | Builder | 135 | 5 |
| 3.10 | vehicle-parts | Builder | 105 | 6 |
| 3.11 | mesh-finish | Builder | 125 | 1 |
| 3.12 | naming-sockets | Builder | 120 | 1 (minimal), 5 (lights) |
| 3.13 | texture-synthesis | Builder | 130 | 3 |
| 3.14 | bake-and-pack | Builder | 100 | 3 |
| 3.15 | texture-tool-adapters | Builder | 70 | 3 |
| 3.16 | export-profiles | orchestrator | 120 | 0 |
| 3.17 | qa-technical | QA | 120 | 1 |
| 3.18 | qa-visual | QA | 115 | 1 (human-scored), 4 (judge) |
| 3.19 | fix-loop | Builder and orchestrator | 70 | 1 |

### 3.1 Router (`SKILL.md`)
- **Body:**
  - **First run:** pipe the runtime's tool list into `doctor --tools -`, which writes `tool_report.json` (§1.1).
  - **Intake choice:** run `intake <photos>` when given reference images, or `spec-intake <brief.json>` when invoked
    with a structured `Asset Request Brief` (for example from an autonomous `engine-builder` skill).
  - The dispatch loop is `next → brief → dispatch → advance`, repeated until `next` returns `DELIVERED`, `FAILED` or
    `WAITING_USER`.
  - For `WAITING_USER` it relays the question, or prints the `approve`/`verdict`/`policy` command for the user to type
    in their own terminal. It never runs those commands itself.
  - After 20 dispatches it starts a fresh context and runs `resume` (§0.5).
  - For runtimes without sub-agents, it follows the rules in §0.7.
  - **The state machine is not described in prose.** It lives in `pipeline.py`, so the router cannot drift from it.
- **What doctor checks** (`pipeline.py doctor`), written to `capabilities.json`:
  - `transport`, the mapped `blender.*` and `texture.*` tools with their declaration (or `unverified`), and `isolation`;
  - for each step, whether it is `available | degraded | unavailable`, with a reason;
  - the hash pins in `requirements.json`, including the optional tools (Depth Anything Small, the line-segment
    detector, OCR, trimesh, the KTX tools);
  - through the probe: a declared add-on's telemetry and integrations (they must be off) and its listening address;
  - which declared environment variables are set (names only);
  - whether background Cycles CPU render and bake work;
  - the judge: which vision model `pipeline.py judge` will call, or that judging uses a fresh dispatch.

  A step the plan needs that is `unavailable` stops the run and names the missing tool.
- **Stubs:** a roadmap phase that has not shipped a step yet writes a minimal artifact with `mode: stub`. A stub
  validates, and it is listed in the report.

### 3.2 `coverage-audit` (Analyst)
- **Steps:**
  - In `photo` mode: load the category template, for example vehicle: front, rear, left, right, top, underside, wheel close-up, interior, part details. Rate each row `COVERED | PARTIAL | MISSING`, citing the photos and what is visible.
  - Record scale anchors, and **per-axis evidence** for `dimensions_m`.
  - In `spec-intake` mode without photos: `pipeline.py spec-intake` validates `refs/brief/asset_brief.json` (which must supply explicit `dimensions_m`, part breakdown, material surface specs, and target export profile) and jumps straight to `spec`, marking geometry dimensions `factual` (bound to the brief) and visual views `synthesized`. If `spec-intake` also includes partial concept/photo references, `coverage` runs normally to merge brief dimensions with image evidence.
- **Hard rules:**
  - `PARTIAL` says what is missing.
  - A `MISSING` row with `needed_for` set blocks `spec` until the ladder has run.
  - **Each axis of `dimensions_m` needs an anchor, an explicit `asset_brief` value, or a user-given value.** With a
    single photo and no brief, the depth axis is never inferred silently. The Analyst asks the user for it (`ask`),
    unless `batch_policy == "evaluation_auto"` and `usage == "evaluation"`, in which case the axis is marked
    `synthesized` with plausibility strictness and the wider tolerance in `checks/prop.json` stamped under
    `POLICY_EVAL_AUTO` (§0.6). In interactive or commercial runs, that wider tolerance always requires `approve`.

### 3.3 `reference-ladder` (Analyst)
- **Rungs,** in order, stopping at the first that resolves the row:
  1. **Targeted search:** drawings, archives, published plans.
  2. **Analog search:** the same era, class or style.
  3. **Controlled synthesis:** mirroring, rule-based extrapolation, or a multi-view *image* model (D2).
- **Hard rules:**
  - Every download goes through `pipeline.py fetch` (rules in §0.3). The Analyst passes the page that states the
    licence as `--licence-url`, and `fetch` stores and hashes that page too.
  - Each resolved row records `{rung, fetch_log_id or method, licence, licence_page_sha256, restrictions, confidence}`.
    `restrictions` covers photography bans, trademarks, editorial-only use and **likeness**: a real, identifiable
    product, vehicle or building.
  - **A licence not backed by a stored licence page is `unverified`.** Such a source may be used only with
    `usage: evaluation` (L01). The user's own photos get their licence at `intake`, which asks for it.
  - Synthesized references are written by `pipeline.py synth <method>` (mirror, extrapolate, or a multi-view model
    declared in `adapters/reference/`, D2) into `refs/synth/`.
  - The caps per row are 3 queries on rung 1, 3 on rung 2, and 1 synthesis attempt.
  - Never invent a source.
  - `pipeline.py matte` (rembg with a whitelisted model) and `pipeline.py rectify` (perspective correction from four
    marked corners) produce `refs/clean/`.
  - **Key points — Two-Stage Coarse-to-Fine Refinement** (`pipeline.py keypoints`, into `refs/keypoints/`): each named
    key point has a 3D position in spec space (glTF axes, metres), from `key_dimensions[]` and the drawings, and a 2D
    pixel position in each factual photo where it is visible. At least 6 per photo, not all coplanar; `keypoints`
    refuses fewer or a coplanar set. QA solves its cameras from these in a separate solve, not from the Builder's rig (§3.18).
  - **Who produces key points (solving vision-LLM pixel imprecision):** Raw vision-LLM pixel coordinates on full-res
    photos routinely drift by $25\text{--}80\text{ px}$, which defeats a naive $8\text{ px}$ corner snap. Therefore,
    from phase 1 on:
    1. **Stage 1 (Coarse Region):** The Analyst names each point and identifies a coarse pixel estimate $(u_0, v_0)$ on
       the full image. `pipeline.py keypoints --crop` extracts a $160 \times 160\text{ px}$ high-resolution crop
       centred on $(u_0, v_0)$ with a coordinate grid overlay.
    2. **Stage 2 (Zoomed Refinement + Structural Snap):** The Analyst picks the refined point $(u_1, v_1)$ inside the
       zoomed crop (reducing LLM localisation error by $\sim 10\times$), after which `keypoints` snaps within a
       $16\text{ px}$ radius to the highest-scoring silhouette contour corner or line-segment intersection (via
       OpenCV `LineSegmentDetector` / Harris on the matted alpha + luminance edge map), recording all three stages.
       Target accuracy: $\le 0.4\%$ of the image diagonal.
    3. **3D Coordinates:** Points are chosen where the spec fixes them: bbox corners and extremes (from `dimensions_m`),
       and the ends of `key_dimensions[]`. With a single photo and an unknown depth, the depth coordinates come from
       the depth axis's value, user-given or `synthesized` (§3.2), and the solve inherits that provenance.
    4. **RANSAC + Fallback:** `solve_camera.py` runs PnP with RANSAC outlier rejection when $\ge 8$ points are
       supplied. If the inlier reprojection residual still exceeds $2\%$ of the diagonal (§5.2), `pipeline.py ask`
       shows the user the marked image to correct the points (or marks X01/X02 `inconclusive` → human `verdict`).

### 3.4 `asset-spec` (Analyst; includes the material specification)
- **Output:** `asset_spec.json`. Strings are length-capped, and enums are used wherever possible.
  - **Overview:**
    - `asset_id`, `intake_mode` (`photo | spec`), `category`, `export_profiles[]`, `budget_profile`, `usage`, `region`, `parent_asset`;
    - `front_feature`: a part or socket on the front of the asset. The front itself is fixed at glTF $+Z$ (§0.9);
      T04 checks that this feature lies on the $+Z$ side;
    - `likeness` (`none | product | vehicle | building`), plus `likeness_cleared` (an `approve` record id);
    - `interior_detail` (`full | shell | none`; vehicles and architecture).
  - **Scale:** `dimensions_m {x, y, z}` = **width (glTF X), height (glTF Y), depth (glTF Z)**. Each axis has
    `{value, tolerance, provenance, evidence}`.
  - **`key_dimensions[]`:** `{name, from, to, axis, value_m, tolerance, provenance, evidence}`, where `from` and `to`
    name key points or pivots (for example `wheelbase`, `WHEEL_FL` to `WHEEL_RL` along Z). V05 and X02 read these.
  - **Parts:** each entry has:
    - `name`, `parent`, `pivot_rule`;
    - `closed`, `smooth`, `symmetric`, `hero`, `separable`;
    - `motion[]`, one entry per pivot: `{pivot_name, type, axis, limits}`. A steered wheel has two:
      `HINGE_STEER_FL` (steer) and its child `WHEEL_FL` (spin);
    - `provenance`;
    - `evidence[] {coverage_row, file, fetch_log_id, rung, confidence, licence, restrictions}`;
    - `qa_strictness`.
  - **`materials[]`:**
    - `name` and `parts[]`;
    - `surface_type` (`unique | tiling | trim | decal | placeholder`; `placeholder` is accepted only by G0–G2),
      `texel_density_px_per_m`;
    - `maps_required[]`, defaulting per `surface_type` from `assets/checks/materials.json` (base colour, normal and
      ORM for `unique`). Fewer maps than the default is a loosening field;
    - `alpha_mode`, `alpha_cutoff`, `double_sided`;
    - `extensions[]`, plus a fallback for each;
    - `uniform`, `wear_mask`, `trademark`;
    - `evidence[]`.
  - **`sockets[]`:** `name`, `kind`, `parent`, `transform_rule` and `properties`. A light socket has
    `{type, intensity_cd, color_k, range_m, spot_inner_deg, spot_outer_deg}`. Names follow `assets/naming.json`.
  - **Architecture:** `kit_assembly` (`merged_shell | modular_instances`, §3.9), `modules[] {name, kind, grid_size,
    wall_thickness_m, length_axis, opening_kind?}`, `layout` (cells, connection map, declared openings with their
    polygons, a seed point per room), `ornaments[] {child_id, socket, embed | reference}`. Coverage rows tagged with
    a `child_id` are copied into that child's intake.
  - **`acceptance[]`:** `{field, value, reason, approval_id}`.
- **Hard rules:**
  - `qa_strictness` is derived from provenance. Lowering it, or any other loosening field (§0.6), needs an approval.
  - The texture provenance requirement is met jointly. The spec holds the evidence for each material, and
    `textures/chain.json` holds the chain for each map. L01 joins them (§5.5).
  - **Derived exemptions.** `pipeline.py` derives the UV-overlap and coplanar-decal exemptions from the spec
    (`symmetric` parts; `tiling` and `decal` materials). The Builder's `uv_tags` must be a subset; `advance` rejects
    any other tag.
  - Default texel density is $1024\text{ px/m}$ for hero parts, $512\text{ px/m}$ for architecture and $256\text{ px/m}$ for distant parts (project choices, §1.8).
  - Glass, emissive and car paint declare their extension and a fallback.

### 3.5 `method-select` (Builder → `build_plan.json`)
- **Choose one method per part.** The first matching rule wins. The choice and its reason go into `build_plan.parts[]`.
  The reason is stripped from QA's view.

  | Signal | Method | LOD0 is | Bake source (`HP_*`) |
  |---|---|---|---|
  | Architecture, walkable, repeating | **kit** (§3.9) | the kit shell or modular kit meshes | none (tiling, trim) |
  | Rotationally symmetric | **profile** (lathe) | the lathe at budget segments | the lathe at $4\times$ the segments, if the part is `hero` |
  | Follows a path | **sweep** | the swept mesh | none |
  | Repeating elements | **array** | the arrayed mesh | none |
  | Boxy or hard-surface | **hard-surface** | bevelled low-poly | the subdivided copy, if `hero` |
  | Smooth compound curves | **photo-guided** (§3.7) | the subdivision cage at its budget level | the cage at 2 levels higher |
  | Organic or carved detail | **detail-in-maps** (below) | a simple base form | a procedurally detailed copy; needs a change request lowering `qa_strictness`, and `approve` |

- **Hard rules:**
  - A compound part is split first, through a change request if the split changes `parts[]`.
  - Only the escalation ladder can switch a method (§5.6).
  - No method imports geometry, and **no geometry depends on an image.** Displace modifiers, Geometry Nodes and any
    node tree that shapes geometry may use procedural textures only. I03 enforces this in the scan, and I05 replays
    with flat-grey textures to prove it (§5.4).
- **The detail-in-maps method** (reference: hard-surface-modelling, §3.8):
  1. Build the base form with the hard-surface or profile helpers.
  2. Make the `HP_*` copy in `BAKE_*`: subdivide it, then add detail with `lib_detail.py`: procedural displacement
     (noise, Voronoi, wave), relief strips swept along traced curves from `build/data/`, and boolean insets. No
     image-driven displacement, no free sculpting.
  3. Bake normal, AO and height from `HP_*` onto the base form (§3.14).
  4. X04 runs at the approved, lowered strictness; X06 must still pass.

### 3.6 `blender-live` (Builder; the live session, any server)
- **Session start:**
  1. Read `capabilities.json`: the transport, and which tool serves each `blender.*` capability.
  2. Call `blender.scene_info`.
  3. Open `build/<asset_id>.blend` with `blender.open`, after `pipeline.py rebuild`. Without `blender.open`, send the
     staged scripts in order.
- **Per step:**
  1. Write `build/scripts/NNN_<step>.py`, with a header `tk_part = "<part>"` naming a part in the dispatch's token.
  2. `pipeline.py stage` it, then send the staged bytes to `blender.exec` (or `run_staged` under `proxy`), and report
     the result with `stage --result`. Under `headless`: `pipeline.py run --headless`.
  3. Inspect with `blender.capture` or `pipeline.py preview`.
  4. Fix by editing the script and staging it again. Never send code that was not staged, and never call a tool the
     brief does not list.
- **Script rules:** enforced by `scan_scripts.py` at `stage`, and again at replay. The scan is an **allow-list**.
  - **Imports:** only `bpy`, `bmesh`, `mathutils`, `math`, and the toolkit's own modules in `scripts/blender/`
    that scripts call: `lib_*`, `kit_*`, `mesh_finish` and `tk_io`. Each is pinned by hash in `requirements.json`, and
    the scan resolves them from the toolkit directory only, never from `build/`.
  - **No Python file I/O.** `open`, `pathlib` and `os` are not importable. Data comes in through `tk_io.load(name)`,
    which reads `build/data/<name>.json` read-only. The live `.blend` is disposable; nothing needs saving.
  - **Operators are an allow-list too:** `bpy.ops.mesh`, `bpy.ops.object`, `bpy.ops.curve`, `bpy.ops.transform`,
    `bpy.ops.uv` and `bpy.ops.material` only, with `bpy.ops.object.bake` excluded. `bpy.utils` is banned entirely.
  - **File writes through the `bpy` data API** are banned by name where the scan can see them: `Image.save`,
    `Image.save_render`, `Image.pack`, assignments to any `filepath` or `filepath_raw`, `bpy.ops.render.*`, and
    `scene.render.filepath`. The scan cannot prove there is no other route through the data API, so beyond these
    names, "no file writes" is discipline (§1.1).
  - **Idempotent and scoped:** a script deletes and recreates exactly the objects tagged with its own `tk_step`, and
    touches only objects tagged with its `tk_part`. Replay checks both.
  - **APIs:** prefer `bmesh` and the data API. Use `bpy.context.temp_override` where an operator is unavoidable.
  - **Banned on top of the allow-list:**
    - `bpy.ops.import_*`, `bpy.ops.wm.*` (append, link, open, save), `bpy.data.libraries.load`, `bpy.ops.script.*`;
    - any operator registered by an add-on;
    - the builtins `__import__`, `exec`, `eval`, `compile`, `open`, `getattr`, `setattr` and `globals`;
    - `bpy.app.handlers`, `bpy.app.timers`, `bpy.data.texts`, drivers with Python expressions;
    - `bpy.data.images.load`, and image texture nodes in any modifier or node tree that shapes geometry;
    - encoded blobs, and numeric literals with more than 64 elements.
- **Long operations** (bakes, final renders, heavy kit booleans) run only headless through `pipeline.py`, never over MCP.
- **Context hygiene:** keep at most the last 2 captures in view, and refer to older ones by file path.

### 3.7 `photo-guided-modelling` (Builder)
- **Reference rig:** `reference_rig.py` loads the images into a `REF_*` collection, which is excluded from export.
  - Orthographic views are aligned to the axes and scaled from `dimensions_m`.
  - Each perspective photo gets a camera from `solve_camera.py`: a RANSAC PnP solve on the Analyst's two-stage 2D–3D
    key points (`refs/keypoints/`, §3.3), with the focal length from EXIF where it exists. It reports its reprojection
    residual as a share of the image diagonal.
  - In phase 0.5 a human marks the key points, and the time taken is recorded.
- **Tracing:** `pipeline.py trace <image> <params>` extracts contours from a matted image (view, axis, smoothing,
  point count $\le 256$ per curve, $\le 4096$ per asset). It writes `build/data/<curve>.json` with the image's sha256
  and the parameters. The Builder picks parameters, never points. QA re-runs the traces and compares them (I04).
- **Recipe for smooth compound curves** (`lib_subd_body.py`):
  1. **Coarse control-cage block-out + Laplacian fairing:** Build a low-vertex quad control cage ($\le 6\text{--}10$
     spans along primary axes) by intersecting orthogonal silhouette envelopes (side, top, front) and fitting feature
     rails (shoulder/waistline, rocker panel, roof arch, wheel-arch cutouts), followed by curvature-preserving
     Laplacian fairing on interior cage vertices so $3/4$ views cannot develop planar "loft ribs" or dents between
     cross-sections.
  2. **Crease & support loops + UV seam tagging:** Insert topological support loops (or subdivision creases baked at
     cage freeze) along declared feature lines (spout joints, wheel arches, shut lines) and **simultaneously tag
     hidden/feature boundary edges as `tk_uv_seam` via `lib_uv_seams.py`** so curved panels unwrap as clean,
     continuous pelt islands (§3.11).
  3. **Subdivide** at the level chosen from the triangle budget, and keep 2 levels higher as `HP_*` for baking.
  4. **Zebra / MatCap surface continuity check:** During `preview`, `zebra_curvature.py` renders a high-contrast
     reflection-stripe (zebra) pass on `smooth` compound parts so pinching or flat facets invisible in binary
     silhouette masks are caught before `finish`.
  5. **Attach secondary forms** (spout, handle, mirrors) as their own parts, using sweep or profile.
- **Silhouette loop:** after each step, `silhouette_iou.py` reports the mask IoU against the matted reference for each
  camera, and the worst regions.
  - Stop when the gain is under $0.01$ over 2 steps, or after 10 steps.
  - A part matched from a single view also gets the orbit-view judge (X04), because IoU on one view cannot prove depth.

### 3.8 `hard-surface-modelling` (Builder; hard-surface, profile, sweep, array and detail-in-maps methods)
- **Helpers** (`lib_*.py`):
  - bevelled box, cylinder and plate;
  - lathe (the Screw modifier on a traced profile, automatically marking one hidden meridian + cap rings as `tk_uv_seam`);
  - sweep (a curve with a bevel object, automatically marking the inner longitudinal seam + end caps as `tk_uv_seam`);
  - radial and linear array, and mirror;
  - manifold booleans (`EXACT` solver) followed by deterministic vertex-weld and splinter-triangle cleanup (collapsing
    short boolean-artifact edges $< 2\text{ mm}$ before normal weighting);
  - subdivision panels with support loops.
- **Hard rules:**
  - Helpers take metres and spec values.
  - Every output is a named, `tk_step`-tagged object, with its origin at the pivot rule.
  - The triangle cost is estimated before modifiers are applied, and segment counts are reduced first.
  - Where §3.5 calls for a bake source, the helper also writes the `HP_*` copy into the `BAKE_*` collection, which is
    excluded from export.

### 3.9 `kit-architecture` (Builder; the kit method)
- **Steps:**
  - Generate a modular kit on a grid: a $0.5\text{ m}$ snap, a $2\text{ m}$ or $4\text{ m}$ module, a $3\text{ m}$ storey, all taken from the spec.
  - The pieces are wall (straight, inner and outer corner, T, end), pre-framed door module, pre-framed window module, arch, floor, ceiling, stair, column and trim.
  - Assemble and validate the layout through the connection map.
- **Two assembly & export modes** (controlled by `asset_spec.kit_assembly`, §3.4):
  1. **`merged_shell` (default for single-room interiors, small structures $\le 4$ rooms, and standalone glTF viewers):**
     `kit_layout.py` places module copies on the grid, joins them into a single mesh `SM_SHELL`, deletes coincident
     opposing faces at every joint, and merges vertices at $1\text{ mm}$. Prefer pre-framed door/window wall modules
     over post-join whole-building booleans; where a custom boolean opening is required, isolate it to the affected
     wall bay and run splinter-edge cleanup before `Weighted Normal`.
  2. **`modular_instances` (default for `custom-engine` and multi-room/multi-storey game levels needing GPU instancing
     and per-room frustum/Hi-Z occlusion culling):**
     - Each unique kit module (`SM_MOD_WALL_4M`, `SM_MOD_DOORWAY_2M`, `SM_MOD_FLOOR_4X4`, …) is built as a closed,
       manifold mesh with its pivot at its grid corner, mitered/snapped mating end-faces, identity transform, and its
       own `COL_MOD_*` convex proxy (1–4 boxes per doorway/window module).
     - At `replay`, `kit_layout.py` **still builds a temporary welded `VERIFY_SHELL` in memory** to prove the layout
       passes A01 (room closure), A02 (no light leaks), A05 (zero $1\text{ mm}$ seam cracks between mating modules) and
       A06 (capsule walkability), then discards `VERIFY_SHELL` and exports the deduplicated unique `SM_MOD_*` meshes
       plus `<asset_id>.layout.json` (schema `layout_prefab`: module id, room id, grid cell, world TRS matrix, and
       portal/opening polygons for engine occlusion/navigation).
- **Hard rules (both modes):**
  - Walls have true thickness, `wall_thickness_m` from the module spec, centred on the grid line.
  - Module pivots sit at a grid corner. Each module's extent along its `length_axis` is an exact grid multiple (to
    $1\text{ mm}$); its thickness is not.
  - **The layout record.** `kit_layout.py` writes `replay/layout_record.json` (and `export/<profile>/<asset_id>.layout.json`
    under `modular_instances`) only when run by `pipeline.py replay`. A04 and A07 read this record.
  - Faces carry a `surface` attribute (`wall | floor | ceiling`), which A03 and A06 read.
  - **Tiling and trim materials carry no AO in UV0:** ORM's R channel is 1, and AO, if wanted, is baked to a lightmap
    on UV2.
  - **A doorway's clear width must be at least the capsule diameter ($0.8\text{ m}$) plus $0.2\text{ m}$ ($1.0\text{ m}$ total),** so the A06 check can pass it.
  - Geometry Nodes are allowed if they are created by script and applied before export.

### 3.10 `vehicle-parts` (Builder)
- **Model every part as its own object.**
  - A moving part is a pivot Empty with its mesh as a child, for example `WHEEL_FL` → `SM_WHEEL_FL`.
  - Pivots nest when a part has two motions, for example `HINGE_STEER_FL` → `WHEEL_FL` → `SM_WHEEL_FL`.
- **Pivots** come from geometry: the centre of the wheel's bounding cylinder, the hinge line, the hub.
- **Hard rules:**
  - Each pivot's local axis matches the axis in the spec's `motion[]`.
  - The child meshes have an identity local transform.
  - Cavities (wheel wells, door jambs) are capped.
  - The wheel radius is within $1\%$ of the spec.
  - `interior_detail` decides the cabin: `full` (seats, dashboard, steering wheel under `HINGE_STEERWHEEL`), `shell`
    (closed interior surfaces behind tinted glazing) or `none` (opaque glazing). Glazing is its own part with a
    `transmission` material.
  - Body panels use `lib_subd_body.py` + `lib_uv_seams.py` along shut lines and wheel arches (never Smart UV fragmentation)
    and must pass the `zebra_curvature.py` continuity check before `finish`.
  - The motion sweep is clear of collisions (V04).

### 3.11 `mesh-finish` (Builder; every method)
- **Steps, in order:**
  1. Copy every object that §3.5 marks as a bake source into `BAKE_*` as `HP_<part>`, then apply the modifiers on LOD0.
  2. **Apply rotation and scale only.** Set each origin by its `pivot_rule`, and keep pivot Empties' placement (T03).
     There are no shared-mesh instances in the exported `.glb` (under `modular_instances`, unique kit modules live once
     at the origin and instances live in `<asset_id>.layout.json`, §3.9).
  3. Merge by distance ($0.1\text{ mm}$), collapse boolean splinter edges ($< 2\text{ mm}$ where safe for silhouette),
     and recalculate normals outward.
  4. Remove loose and degenerate geometry, then check closure on `closed` parts.
  5. **Seam-Driven UVs (`lib_uv_seams.py`):**
     - **Priority 1 (Topological & Feature Seams):** Use `tk_uv_seam` edges marked by `lib_subd_body.py`, lathe/sweep
       generators, shut lines, and hard-surface `sharp` crease loops, running conformal (`ANGLE_BASED` / Minimum Stretch)
       unwrap + texel-density scaling + island margin pack. **Smart UV Project is strictly forbidden on `smooth`
       subdivision or curved vehicle/organic surfaces** (where it shatters panels into un-bakeable micro-islands).
     - **Priority 2 (Planar Hard-Surface Fallback):** Angle-gated projection (`Smart UV` with $66^\circ$ limit +
       island merge) is permitted only on planar/boxy hard-surface parts without authored seam loops.
     - **Trim-Sheet Alignment:** Parts assigned a `trim` material align strip islands horizontally/vertically to the
       spec's trim-band UV intervals via `lib_uv_seams.align_to_trim()`.
     - Write island tags (mirrored or stacked) to `build_plan.parts[].uv_tags`, within the spec's derived exemptions (§3.4).
  6. **Lightmap UV2**, where the profile requires it, inside $[0,1]$ using non-overlapping seam unwrap + lightmap pack
     padded for `lightmap_min_res`.
  7. **Normals and triangulation, in this order:**
     1. `set_sharp_from_angle` ($30^\circ$ by default, set in the spec), plus sharp edges at hard-surface creases;
     2. triangulate, keeping custom normals, so bake and export share one triangulation and MikkTSpace tangents match;
     3. a Weighted Normal modifier (`keep_sharp=True`) on `smooth` hard-surface parts, applied last.
  8. **LODs**, named `SM_<PART>_LOD<n>`, up to the budget's `lod_count`, and only while the previous level has more
     than `lod_min_tris` triangles (§0.9). Each re-runs step 7:
     - for parts with `unique` materials: decimate LOD0 with UV seams and sharp boundaries preserved;
     - for `tiling` or `trim` parts: a lower segment count from the same script;
     - when `lod_transport == "engine_generates"` (e.g. `custom-engine` using `meshoptimizer` in its own cooker), skip
       in-Blender decimation and export clean triangulated LOD0 only;
     - LOD1+ carry the extra `render: false` unless the profile's `lod_transport` is `glb_per_lod`.
- **Hard rules:**
  - Each step is a function in `mesh_finish.py` that logs stats before and after.
  - No step changes the bbox by more than the tolerance.

### 3.12 `naming-sockets` (Builder; hierarchy, sockets, lights and collision)
- **Name grammars** are kept in `assets/naming.json`. T15 applies the grammar that matches each node's type.

  | Node type | Grammar | Examples |
  |---|---|---|
  | Root (Empty) | `asset_id` | `desk_lamp_01` |
  | Mesh | `^SM_[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$` (`_LOD<n>` allowed last) | `SM_BODY`, `SM_WHEEL_FL`, `SM_MOD_WALL_4M`, `SM_SHADE_LOD1` |
  | Socket or pivot (Empty) | `^(LIGHT\|PROP\|WHEEL\|DOOR\|HINGE\|SPAWN\|SOCKET)_[A-Z0-9]+(_[A-Z0-9]+)*$` | `LIGHT_CHANDELIER_01`, `PROP_THRONE`, `HINGE_STEER_FL` |
  | Light object | `^LIGHT_[A-Z0-9_]+_SRC$`, child of its `LIGHT_*` Empty | `LIGHT_SCONCE_02_SRC` |
  | Collision (in the `.blend`) | `^COL_<mesh-without-SM>_[0-9]{2}$`, renamed at export | `COL_BODY_01`, `COL_MOD_WALL_4M_01` |
  | Material | `^M_[A-Z0-9]+(_[A-Z0-9]+)*$` | `M_BRASS` |
  | Excluded from export | the `REF_*`, `BAKE_*` and temporary `VERIFY_*` collections | |

  - `PROP_` is only a spawn or attach point for a prop. Propellers are named `HINGE_PROPELLER` / `SM_PROPELLER`.
  - `WHEEL_` is the pivot at the axle centre.
- **Hierarchy:** a single root at the origin with an identity transform. Every Empty has unit scale.
- **Lights** (`lib_lights.py`):
  - Each `LIGHT_*` Empty gets a child Light: point, or spot aimed along the Empty's $-Z$.
  - Created with exposure 0, `normalize` on and no node tree (both properties are `unverified` for point and spot
    lights in Blender 5.x; phase 5 confirms them, and T21 catches a mismatch).
  - **Intensity:** the Blender power is computed from `intensity_cd` as the exact inverse of the exporter's `SPEC`
    conversion (§1.4), so the exported value equals the spec value.
  - **Colour:** `use_temperature` on, with `color_k`. T21 compares against Blender's own blackbody colour for `color_k`.
  - `use_custom_distance` on, with `range_m`; spot cones from `spot_inner_deg` and `spot_outer_deg`.
  - T21 checks all of these, plus each spot's world direction.
- **Node classes:** render meshes (`SM_*`); non-render nodes (`COL_*`, and LOD1+ under `suffix_nodes`, with the
  extra `render: false`); sockets and pivots (Empties); lights.
- **Collision:**
  - Convex `COL_*` proxies, at most 8 per prop, 16 per vehicle, and 1–4 per modular kit piece, with no material and no
    UVs. Convexity $= \text{proxy volume} \div \text{convex hull volume} \ge 0.99$.
  - At export, the profile's `collision.name_template` renames them, for example `UCX_{mesh}_{nn}` for Unreal,
    `{mesh}-convcolonly` for Godot convex proxies, or keeps `COL_{mesh}_{nn}` for `custom-engine`.
  - The sidecar always lists them.

### 3.13 `texture-synthesis` (Builder; produced by `pipeline.py texture`)
- **Ladder:** take the first rung that fits the `surface_type` and `intake_mode`.
  1. **Photo to PBR** (ComfyUI de-lighting and inpainting workflows, when photo references exist):
     - crop the material region and rectify it;
     - de-light it;
     - make it tileable where needed;
     - derive normal from height;
     - estimate roughness and metallic.

     AO always comes from geometry.
  2. **Procedural / Node Synthesis** (default primary rung for `spec-intake` without photos, and rung 2 for photo mode):
     Blender nodes, Material Maker, `sbsrender` (where licensed) or MaterialCraft (experimental), driven by the
     photo's colour samples or the `asset_brief` PBR parameters (base colour palette, roughness range, metallic class,
     surface wear/grain scale).
  3. **Projection / Layered 3D Painting** for unique hero parts: a Blender projection bake from the cameras solved on
     the Analyst's key points, or TextureCraft headless/MCP layered PBR painting (experimental, edge wear driven by
     baked curvature + AO). Unseen regions are filled from rung 1 or 2 and marked `synthesized`.
  4. **Trim sheets** for architecture.
- **Hard rules:**
  - Albedo is de-lit (M04).
  - Data maps are linear and colour maps are sRGB.
  - Metallic is near-binary.
  - Tiling materials are seamless at a $3\times 3$ repeat.
  - Every map's chain `{rung, adapter_id, tool_version, inputs[] (by hash), provenance, licence}` is written by
    `pipeline.py` into `textures/chain.json`. The Builder supplies only task parameters; the licence data comes from
    the adapter file (L01).
  - Tiling and trim materials: AO none, or on UV2 (§3.9).
  - Normal maps in anything that goes into a `.glb` are $+Y$ (OpenGL). Each adapter declares the convention of its
    output, and the wrapper converts it on ingest.

### 3.14 `bake-and-pack` (Builder; run as `pipeline.py bake`, headless)
- **Steps:**
  - Bake normal (16-bit float/uint buffer before 8/16-bit target quantization to avoid banding on gentle curves) and
    AO with Cycles, from `HP_*` in `BAKE_*` onto the triangulated LOD0, using an explicit cage or extrusion. Curvature
    has no Cycles bake type: it is baked as an Emit pass from a pointiness/edge shader.
  - Pack the ORM texture: R = AO, G = roughness, B = metallic.
  - **Wire the material so the exporter keeps it:**
    - the ORM image goes through Separate Color: G to Roughness, B to Metallic;
    - R goes to the `Occlusion` input of a node group named **"glTF Material Output"**;
    - the normal map goes through a Normal Map node in tangent space.
  - Resize to powers of two and generate mips (only when exporting final compressed runtime assets; `custom-engine`
    receives full-precision base mip PNGs so its own cooker generates mips and BC7/ASTC blocks cleanly).
  - Encode KTX2 only if the profile's `compression.ktx2` is on: UASTC for normal and ORM maps, ETC1S for colour maps.
- **Hard rules:**
  - T14 checks that `occlusionTexture` and `metallicRoughnessTexture` point to the same image.
  - The size cap comes from the budget: 2048 by default, and 4096 at most, unless the profile allows 8192.

### 3.15 `texture-tool-adapters` (Builder)
- **Declaration:** each adapter declares:
  - its capability classes: photo-to-PBR, tiling, projection or painting, bake, pack;
  - `headless`;
  - the normal-map convention of its output;
  - its licence block (§1.3);
  - its pinned version and sha256;
  - its route: CLI, HTTP API, or a `texture.<class>` capability of an installed MCP server (§1.1).
- **Run:** `pipeline.py texture <adapter> <task>`. Outputs are hashed into `textures/`, and their chain goes into
  `textures/chain.json`. For an MCP route, **the Builder** runs `pipeline.py texture --prepare <adapter> <task>`,
  calls the mapped `texture.<class>` tool with the task file it wrote, and reports the output paths to
  `pipeline.py texture --ingest`, which hashes them and writes the chain.
- **Manual adapters** (Krita, Painter, Sampler, Photoshop) use the **task-card protocol**:
  1. The Builder writes `build/task_<n>.md` (schema `task_card`), giving inputs, outputs, colour spaces and the normal convention.
  2. `pipeline.py ask` pauses the run (manual adapters are disabled automatically when `batch_policy == "evaluation_auto"`).
  3. The user places the outputs. `pipeline.py texture --ingest task_<n>` hashes them, records them as
     `provenance: manual` with the user as their source, and checks M01, M02 and M08.
  4. The ingest takes effect only after the user's `approve` of the task id, which also records the licence of what
     they placed.

### 3.16 `export-profiles` (orchestrator; runs on the replay)
- **Pinned exporter settings** (`export_gltf.py`, identical for every profile unless the profile overrides them):

  | Setting | Value |
  |---|---|
  | `export_format` | `GLB` (or `GLTF_SEPARATE` + lossless PNGs when `loose_lossless_textures: true`) |
  | `export_yup` | on (glTF is $+Y$ up, $+Z$ front) |
  | `export_extras` | on |
  | `export_normals`, `export_tangents` | on (MikkTSpace on already-triangulated meshes) |
  | `export_apply` | off (modifiers are already applied in mesh-finish) |
  | `export_lights` | the profile's `lights` |
  | `export_import_convert_lighting_mode` | `SPEC` |
  | selection | the root hierarchy only; `REF_*`, `BAKE_*` and `VERIFY_*` excluded |

- **Profile fields:**
  - `unit_scale` (always $1\text{ unit} = 1\text{ m}$; the profile only states the engine's import factor);
  - `axes`, used for FBX and USD only;
  - `extensions_allowed[]` and their `fallbacks{}`;
  - `naming`;
  - `collision.name_template`;
  - `lod_transport`: `engine_generates`, `suffix_nodes` with a `.lods.json`, or `glb_per_lod`;
  - `lightmap_uv2: required | optional | none`, and `lightmap_min_res`;
  - `lights` and `lighting_mode`;
  - `compression {quantize, meshopt, ktx2}`: on for `gltf-default`, off for commercial engine profiles and `custom-engine`;
  - **`custom-engine.json` (first-class profile for custom C++ engine cookers, e.g. `engine-builder`):**
    `compression: {quantize: false, meshopt: false, ktx2: false}`, `loose_lossless_textures: true` (emits `.raw.glb`
    plus lossless 8-bit sRGB baseColour/emissive PNGs and 16-bit linear normal/ORM PNGs + OpenPBR/MaterialX metadata
    sidecar so the downstream `BLAKE3` DDC cooker performs single-generation `BC7`/`ASTC` encoding and `meshoptimizer`
    meshlet/LOD generation without double-compression artifacts), `lod_transport: engine_generates`,
    `collision.name_template: "COL_{mesh}_{nn}"`, `default_kit_assembly: "modular_instances"`;
  - `gltf-default` uses `lod_transport: glb_per_lod`;
  - `formats[]`. Only FBX and loose-texture exports that explicitly request DirectX $-Y$ flip the green channel;
  - `verified`.
- **`test-lit`** is a test profile with `lightmap_uv2: required` and `lights: on`, used by phase 5.
- **Before export,** `export_gltf.py` strips every `tk_*` property.
- **Output:** `export/<profile>/` holds the `.raw.glb`, the `.glb` (plus lossless texture maps and `.material.json`
  where `loose_lossless_textures` is enabled), and the `<asset_id>.sockets.json`, `<asset_id>.lods.json`, and
  (for `modular_instances` architecture) `<asset_id>.layout.json` sidecars. Optimisation always keeps names and
  extras (`gltfpack -kn -km -ke`). Exported glTF files must pass the validator before QA (T01).

### 3.17 `qa-technical` and 3.18 `qa-visual` (QA)
- **qa-technical:**
  - how to read `qa/measured_<n>.json`, which `pipeline.py check` computed (§5.0);
  - which source each check reads (§5);
  - when to write an `inconclusive` note for the report. QA never recomputes or overrides a measured result.

  It covers the T, A, V, P, M, I and L checks. The thresholds are kept in `assets/checks/*.json`.
- **qa-visual:**
  - the contact-sheet protocol (studio HDRI, flat albedo, world/tangent normals, depth, and zebra reflection-stripe
    renders on `smooth` curved parts);
  - QA's own matched cameras: `solve_camera.py` on the Analyst's two-stage key points, never the Builder's rig camera;
  - running `pipeline.py judge` and turning its output into X04–X06 judgements (§5.2).

  Before phase 4, a human scores the same rubric with `pipeline.py verdict`.
- **Output:**
  - `qa/judgement_<n>.json`: X04–X06 records `{id, status, scores[], defects[], objects[]}`. `pipeline.py gate`
    merges them with `measured` into `qa_result_<n>.json`, adding each dispatch's `fresh` flag.
  - `qa_report_<n>.md`.

### 3.19 `fix-loop` (Builder reference; gate run by the orchestrator)
- **The fix list:** `pipeline.py gate` writes `qa/fix_list_<n>.json` as `{check_id, objects[], parts[], family,
  owner, re_entry_phase}`. `assets/reentry.json` maps each full check ID to its family and phase, and objects to
  parts (§5.0). The default families:
  - **geometry:** T02–T08, T12, T19, A01–A07, V01–V07, P01–P03;
  - **UV:** T09–T11, T20;
  - **naming:** T15–T17, T21;
  - **materials:** T13, T14, T18, M01–M11;
  - **visual:** X01–X06;
  - **integrity:** T01, O01, I01–I05;
  - **licence:** L01–L04 (Analyst, through `spec_revision`).
- **Families** run in this order: geometry, UV, naming, materials, visual, integrity. The Builder owns all of these.
  The spec and licence families are owned by the Analyst and re-enter through `spec_revision`, or `acquire` for a
  licence failure.
- **One family per iteration.** Every phase after the re-entry phase reruns in order.
- **Champion and challenger:**
  - After each gate, `pipeline.py` snapshots scripts, data, textures with `chain.json`, `build_plan.json` and the
    child replay hashes into `champion/<n>/`, when the new state passes more blockers.
  - `pipeline.py revert` restores the snapshot and replays it, when a fix turns a passing check into a failure.
- **Caps and escalation:** §5.6.

---

## 4. End-to-end workflow

### 4.1 Shared spine

```
 photos + brief                         OR           structured Asset Request Brief (spec-intake)
      │                                                                 │
 [init] workspace, state.json ─► [doctor] capabilities.json             │
      │                                                                 │
 [intake]   copy photos to refs/raw                                     │
 [coverage] Analyst: coverage.json                                      ▼
 [acquire]  Analyst: ladder via fetch/matte/rectify/synth/keypoints   [spec-intake] validate brief (+ optional refs)
      └──────────────────────────────┬──────────────────────────────────┘
                                     ▼
 [spec]     Analyst: asset_spec.json ─► schema + ownership ─► loosening summary ─► approve / evaluation_auto ─► frozen
      │
 [method]   Builder: build_plan.json (a method per part)
 [build]    Builder, one dispatch per part: rig → NNN_<step>.py → stage (scan, log) → blender.exec → capture
            → silhouette & zebra continuity loop
 [children] pipeline.py: next --asset children/<id> runs each child's spine to its replay
 [finish]   Builder: mesh-finish (HP_ copies, seam-driven UVs, UV2, sharp → triangulate → weighted normals, LODs)
 [assemble] Builder: hierarchy, sockets, pivots, lights, collision (and layout_prefab for modular_instances)
 [surface]  Builder: pipeline texture / bake (headless, hashed, textures/chain.json)
      │
 [replay]   pipeline.py: offline replay of scripts + data + textures + child replays → replay/<asset_id>.blend
 [export]   pipeline.py: .raw.glb + .glb (+ lossless maps for custom-engine) + sidecars per profile
 [check]    pipeline.py: every scripted check → qa/measured_n.json
 [qa]       QA (fresh, redacted view) + judge dispatches → qa/judgement_n.json, qa_report_n.md
 [gate]     pipeline.py: measured + judgement → qa_result_n.json
      │        ├─ pass ─► [deliver] export/*, qa_report, asset_spec, licence_manifest, replay .blend ─► DELIVERED
      │        └─ fail ─► fix_list_n.json ─► [fix] Builder, one family ─► re-entry phase (reentry.json; caps §5.6)
```

### 4.2 Walkable castle hall with lights and ornaments (kit, plus child assets)

1. **Coverage template, architecture:**
   - plan view;
   - each wall elevation, the ceiling and the floor;
   - the openings;
   - the column and arch system;
   - ornament close-ups;
   - the light fixtures;
   - a scale anchor (a door height or a person).
2. **Ladder:**
   - Published plans and dimensions (rung 1).
   - Hidden walls from the same architect or style (rung 2).
   - The bay rhythm, extrapolated (rung 3, `synthesized`).
   - Photography restrictions on the site are recorded in `restrictions`. Pixels from a restricted photo never go into
     a commercial texture (L01).
3. **Spec:**
   - `kit_assembly`: `merged_shell` for standalone single-asset delivery, or `modular_instances` for engine profiles
     that cull and instance per room/module (`custom-engine`, Unreal, Godot);
   - `modules[]`;
   - `layout`, with cells, a connection map and the declared openings;
   - `ornaments[]`: `chandelier_01` and `throne_01`, each a **child asset** with its own workspace under `children/`,
     its own spec, run and QA;
   - `sockets[]` of the hall: `PROP_CHANDELIER_01..n` (hanging points), `LIGHT_SCONCE_*`, `PROP_THRONE`, `SPAWN_PLAYER`. The chandelier's
     own `LIGHT_CANDLE_*` sockets belong to the child's spec.
4. **Method and build:**
   - kit generation, with `wall_thickness_m` per module ($0.6\text{--}1.5\text{ m}$ outer walls, $0.3\text{ m}$ inner walls);
   - pre-framed doorway/window modules preferred over post-join whole-shell booleans;
   - layout assembly: either welded into `SM_SHELL` (`merged_shell`) or kept as deduplicated `SM_MOD_*` pieces verified
     via temporary welded `VERIFY_SHELL` + exported `<asset_id>.layout.json` (`modular_instances`);
   - faces tagged `wall`, `floor` or `ceiling`;
   - convex `COL_*` proxies per walkable module.
5. **Children** (the `children` phase; `next --asset children/<id>` runs each child's full spine in its own workspace,
   with its own dispatches and caps, to its replay; coverage rows tagged with the child's id seed its intake):
   - **chandelier:** a lathed body from a traced profile, one swept arm arrayed radially, and lathed candle cups. Its
     pivot is the hanging point (P03 applies, not P01).
   - **throne:** a hard-surface frame. The carved detail uses `detail-in-maps`, after an approved strictness override.
   - A child that ends `FAILED` blocks the parent. The user can approve shipping the parent with that socket empty (`reference` with no file).
6. **Finish:** seam-driven UVs, lightmap UV2 (where required by the profile), sharp → triangulate → weighted normals,
   and LODs as `engine_generates` or `suffix_nodes` per profile.
7. **Assemble:**
   - the `LIGHT_*` Empties with their child Light objects;
   - `embed`: at replay, `link_child.py` (a toolkit script, not a Builder script) links each child's hash-pinned replay
     under its `PROP_*` socket; `reference`: the socket keeps `asset_ref` and the child `.glb` ships beside the hall.
   - **Embedded subtrees.** An embedded child keeps its own root node, named by its `asset_id` (for example
     `chandelier_01`), with the extra `child_of: <parent asset_id>`. Its nodes keep their names; names need to be
     unique only within one root's subtree. Materials are made unique across the file: `link_child.py` renames a
     child material whose name collides to `M_<CHILD_ID>_<NAME>`, which still matches the `M_*` grammar.
   - **QA of embedded subtrees.** `pipeline.py check` splits the parent export at each `child_of` root. T02, T12,
     T15, T16 and the M checks run on each child subtree against **the child's** spec and sidecar, and on the rest
     against the parent's. So the chandelier's `LIGHT_CANDLE_*` sockets are checked against the chandelier's spec,
     and the hall's T16 sees only `PROP_CHANDELIER_*`, `LIGHT_SCONCE_*`, `PROP_THRONE` and `SPAWN_PLAYER`.
8. **Surface:**
   - a trim sheet for the mouldings (UV strips aligned via `lib_uv_seams.align_to_trim`);
   - tiling stone, plaster and wood at $512\text{ px/m}$;
   - unique textures on the ornaments only, in their own runs.
9. **Replay and export** for each target profile. The child replays already exist from step 5.
10. **QA:**
    - gate set **G7(architecture, P)** (§6), because child assets arrive in phase 7. Phase 5 tests the same hall without children against **G5**;
    - visual: the structural-edge metric (X01) per factual elevation, and the X04 judge on the interior eye-height views.
11. **Deliver:**
    - the hall's `.glb` (or modular kit `.raw.glb` + `.layout.json`) and its sidecars per profile;
    - the child `.glb` files when they ship as `reference`;
    - `licence_manifest.json` covering parent and children.

### 4.3 Vehicle with separable moving parts (photo-guided body; profile and hard-surface parts)

1. **Coverage template, vehicle:**
   - front, rear, left, right and top, plus three-quarter views;
   - a wheel close-up;
   - the interior;
   - the underside (often `MISSING`);
   - the lights;
   - the shut lines;
   - published dimensions: wheelbase, track, length, width, height.
2. **Ladder:**
   - Manufacturer dimensions and drawings (rung 1).
   - The underside and interior from the same platform or class (rung 2).
   - Mirroring of a symmetric body (rung 3, `synthesized`).
   - Badges are marked `trademark` in the decal materials.
3. **Spec:**
   - `parts[]`: body, the four wheels, the doors, the glazing, the interior and the steering wheel.
   - Pivots: `HINGE_STEER_FL/FR` → `WHEEL_FL/FR` (steer, then spin), `WHEEL_RL/RR`, `DOOR_L/R`, `HINGE_STEERWHEEL`.
   - `motion[]` per pivot, with axes and limits.
   - `key_dimensions[]`: wheelbase, front and rear track, length, width, height, wheel radius, each with a $1\%$
     tolerance and its source.
   - `interior_detail`: `shell` by default; `full` when the interior photos are `COVERED`.
   - `likeness: vehicle` for a real model; commercial use needs `likeness_cleared` (L04).
4. **Method and build:**
   - Set up the reference rig, with side, front and top views aligned and scaled to the published length.
   - Trace the silhouette, the waistline and the arches into `build/data/`.
   - **Body:** the faired quad control-cage + feature-rail recipe (§3.7), tagging UV seams along shut lines, window
     frames and wheel arches via `lib_uv_seams.py`; silhouette IoU loop + `zebra_curvature.py` check after each step,
     at most 10 steps.
   - **Wheels and tyres:** the profile method, at the exact radius and width.
   - **Doors:** their own objects cut along the shut lines, with the cavities capped.
   - **Glazing:** its own part, offset $2\text{ mm}$ inside the window openings, closed, with a `transmission` material.
   - **Interior:** for `shell`, closed panels behind the glazing; for `full`, seats and dashboard by hard-surface.
   - **Steering wheel:** a profile rim and swept spokes, under `HINGE_STEERWHEEL` on the column axis.
5. **Finish:** seam-driven conformal UVs (Smart UV forbidden on body panels), sharp → triangulate → weighted normals,
   LODs. Collision is a convex `COL_BODY_*` set ($\le 16$ proxies), plus a cylinder/convex proxy per wheel.
6. **Assemble:**
   - The pivot Empties at their computed positions.
   - The meshes parented with identity local transforms.
   - The headlight `LIGHT_*` sockets, if the spec lists them.
7. **Surface:**
   - Car paint uses `KHR_materials_clearcoat`; the fallback is roughness only.
   - Glass uses `KHR_materials_transmission`; the fallback is `alpha_mode: BLEND` with `double_sided`.
   - Tyres are a tiling material.
   - Badges are decals (L02).
8. **Replay, export, and QA with gate set G6** (§6): silhouette IoU $\ge 0.85$ on the factual views, V05 on every
   key dimension, V04 through every door and steering limit, and X06 including zebra reflection continuity.
9. **Deliver:** the `.glb`, sidecars and licence manifest.

### 4.4 Prop from a single user photo (photo-guided; the MVP path)

1. **Coverage:** with a single photo there is typically one `COVERED` row. Until phase 2 this is a stub, with the other rows `MISSING`.
2. **Ladder** (from phase 2): the same product (rung 1), then a similar product (rung 2), then a turnaround (rung 3,
   `synthesized`, D2).
3. **Scale:** each axis needs an anchor or a user-given value. With one photo, the Analyst asks the user for the depth
   (§3.2). If it is unknown, the axis is `synthesized`, with a wider tolerance that the user approves (or stamped under
   `POLICY_EVAL_AUTO` in evaluation batch mode). A prop at the wrong scale is a blocker.
4. **Method and build:**
   - Split the prop into parts. A desk lamp, for example, is a lathed base (profile), a swept arm (sweep) and a lathed shade.
   - Load the photo as a camera-matched reference (6 or more two-stage refined key points, §3.3).
   - Model each part with its silhouette loop.
5. **Finish and assemble:**
   - Pivot at bottom-centre.
   - A `COL_*` convex set.
   - A `LIGHT_BULB` socket if the spec has one.
6. **Surface:**
   - Projection painting from the one photo for the visible side.
   - Procedural or photo-to-PBR materials for the rest, marked `synthesized` where unseen.
   - In phases 1–2: flat `M_*` materials with `surface_type: placeholder`, base colour sampled from the photo as a
     factor. The `placeholder` default in `materials.json` is `maps_required: []`, so no approval is needed. G3 and
     later fail any `placeholder` material (M01).
7. **Replay, export, QA:**
   - The gate set for the roadmap phase (G1 in phase 1, up to G4 from phase 4; §6).
   - A strict visual comparison on the matched view.
   - The orbit-view judge, because one photo cannot prove depth (§3.7).
8. **Deliver:** the `.glb`, sidecars and licence manifest.

### 4.5 Autonomous Engine-Delegated Prop or Kit (`spec-intake` + `custom-engine` path)

1. **Upstream Request:** An autonomous sibling skill (such as `engine-builder`) writes `asset_brief.json` specifying
   `category`, exact `dimensions_m`, `parts[]` (including pivots/motions), `materials[]` (OpenPBR parameters),
   `sockets[]`, `export_profiles: ["custom-engine"]`, and `usage: "evaluation"`.
2. **Spec-Intake & Freeze:** `pipeline.py spec-intake asset_brief.json` validates the brief. With workspace
   `batch_policy: evaluation_auto` active (§0.6), the Analyst compiles `asset_spec.json` and freezes without blocking
   on `/dev/tty`.
3. **Build, Surface & Export:** The Builder models the parts using `hard-surface`, `profile`, `sweep` or `kit`
   (`modular_instances`), unwraps via `lib_uv_seams.py`, synthesizes procedural/Material Maker/ArtCraft PBR textures
   (rung 2/3), and exports `.raw.glb` + lossless 8/16-bit PNGs + `.sockets.json` + `.layout.json`.
4. **Headless QA:** `pipeline.py check` runs all technical, geometric, manifold, UV, material and integrity gates
   (`T01`–`T21`, `A`/`V`/`P`, `M01`–`M10`, `I01`–`I05`); `X01`/`X02` are `n/a` (no photo), while `X05` (plausibility
   judge across 8 orbit views) and `X06` (normal/shading/zebra judge) enforce visual quality before returning the
   verified asset directory to the engine's `BLAKE3` DDC cooker.

---

## 5. Automated QA gate specification

### 5.0 Who computes what

**Sources.** Every check names what it reads:

| Code | Source | Read by |
|---|---|---|
| **B** | `qa/inputs/<n>/replay.blend`, `pipeline.py`'s copy of the replay: materials and slots, image colour spaces, custom properties, face attributes, `tk_part` tags | Blender, headless, `--factory-startup -Y` |
| **G-json** | the JSON chunk of the exported `.raw.glb`: nodes, hierarchy, names, extras, materials, textures, extensions | `qa_glb.py`, standard library |
| **G-mesh** | the accessors of the `.raw.glb`, decoded directly (not through Blender's importer), with positions welded at $10^{-5}\text{ m}$, because export splits vertices at UV seams and sharp edges | `qa_glb.py`, numpy in Blender's Python |
| **O** | the delivered `.glb`, possibly compressed (or `.raw.glb` when `compression` is all-off, e.g. `custom-engine`) | Khronos validator, glTF Transform, and O01 |
| **R** | renders made by `pipeline.py check` and `judge`, from cameras solved on the Analyst's key points plus orbit and zebra passes | scripts, and the judge |
| **F** | workspace files: JSON, logs, textures, `layout_record.json`, the redacted plan view | `pipeline.py` |

**Executors.**
- **`pipeline.py check <set>`** computes every scripted check: T, A, V, P, O, M, I and L, plus X01, X02, X03 and
  the pixel/curvature half of X06. It writes `qa/measured_<n>.json`, one record per check: `{id, status (pass | fail | n/a |
  inconclusive), measured, threshold, severity, source, objects[], parts[]}`.
- **`pipeline.py judge`** renders the image sets for X04, X05 and the judged half of X06, and runs the judge
  dispatches (§5.2). QA turns their output into `qa/judgement_<n>.json`.
- **`pipeline.py gate`** merges both into `qa_result_<n>.json`, applies the gate set (§6), and writes the fix list.
  `inconclusive` on a blocker goes to a human `verdict`.
- **Embedded child subtrees** (§4.2 step 7) are split at each `child_of` root. T02, T12, T15, T16 and the M checks
  run on each child subtree against the child's spec and sidecar, and on the rest against the parent's.
- **Objects to parts.** Every exported node carries the `tk_part` tag in B. `gate` resolves G names to B objects by
  name, LOD and collision names to their `SM_*` base through the grammar, and then to parts. `assets/reentry.json`
  maps each full check ID to its family and re-entry phase (§3.19).

**Thresholds** are defaults in `assets/checks/*.json` and `budgets/*.json`. They change only through an approved
`acceptance[]` entry (§0.6).

**Severity:** `B` (blocker) fails the gate; `W` (warning) is reported and does not block.

**`n/a`** is decided by the gate set and the spec (`intake_mode` included) only, never by a missing input (§0.6).

### 5.1 Technical checks

**All categories**

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| T01 | glTF validity | O, G-json | Khronos glTF-Validator on both files | 0 errors | B |
| T02 | Unit scale | G-mesh, F | the bbox of render meshes (or assembled layout bbox under `modular_instances`) against `dimensions_m`: X width, Y height, Z depth (§0.9) | each axis within its tolerance | B |
| T03 | Transforms | B | every mesh: identity local transform under its parent (both `SM_SHELL` and unique `SM_MOD_*` pieces, §3.9). Every Empty: unit scale | exact ($10^{-5}$) | B |
| T04 | Axes and front | G-json, G-mesh | root rotation is identity; the centroid of `front_feature` lies on the $+Z$ side of the root | match | B |
| T05 | Pivot | G-mesh | the root origin against `pivot_rule` | $\le 5\text{ mm}$ | B |
| T06 | Normals | G-mesh (welded) | consistent winding on each `closed` part, and positive signed volume per closed component | 0 bad edges; volume $> 0$ | B |
| T07 | Degenerate geometry | B | zero-area faces, zero-length edges, loose vertices, boolean splinter triangles with aspect ratio $> 50:1$ on `smooth` parts | 0 | B |
| T08 | Manifold | B, G-mesh (welded) | non-manifold edges on `closed` parts | 0 | B |
| T09 | UV presence & fragmentation | G-mesh, B | every render mesh has UV0, inside $[0,1]$ unless its material is `tiling` or `trim`; `smooth` subdivision/curved parts carry authored seams (island-to-face ratio $\le 0.15$, preventing Smart-UV shattering) | 100%; ratio met | B |
| T10 | UV overlap | G-mesh | rasterize UV0 islands at $1024^2$. Twice-covered texels count, except on islands whose `uv_tags` fall inside the spec-derived exemptions (§3.4) | $\le 0.5\%$ of texels | B |
| T11 | Texel density | G-mesh | per face, $\text{px/m} = \sqrt{(\text{uv\_area} \times \text{res}^2) / \text{world\_area}}$, against `texel_density_px_per_m` | 90% of area within $\pm 25\%$; no face below 50% | W (B on `hero`) |
| T12 | Triangles and LODs | G-mesh, F | LOD0 within the budget's triangle limit; when `lod_transport != "engine_generates"`, LOD $n$ present for $n \le \text{lod\_count}$ while LOD $n - 1$ exceeds `lod_min_tris`, absent otherwise; each LOD $\le 50\%$ of the one before; $\le 8$ levels; the `lod_transport` met | all | B |
| T13 | Material slots | B | slots per mesh within budget; no unused slots; names `M_*` | $\le$ budget (default 8); 0 unused | B |
| T14 | Material completeness | G-json | base colour and metallic-roughness present, as a texture or, when the map is not in `maps_required[]`, as a factor only; `maps_required[]` present; for `unique` materials, `occlusionTexture` uses the same image as `metallicRoughnessTexture`; alpha mode, cutoff and double-sidedness equal the spec | 100% | B |
| T15 | Naming and node classes | G-json | one root `<asset_id>`; each node against its class grammar (§3.12), collision nodes against the profile's `collision.name_template`; non-render nodes carry `render: false`; no `tk_*` property remains | 0 violations | B |
| T16 | Sockets and pivots | G-json, F | the socket-prefixed Empties equal the spec's sockets and pivots; extras present; the sidecar matches, in glTF space (§0.9) | exact; $10^{-4}\text{ m}$ | B |
| T17 | Extras round trip | B, G-json | every non-`tk_*` custom property on B is in G's extras with the same value | 100% | B |
| T18 | Texture size | F | power of two, and $\le$ the budget maximum | 100% | B |
| T19 | Coplanar overlap | B | face pairs from different meshes or islands, coplanar within $0.1\text{ mm}$ and overlapping in projection | 0, except `decal` materials | B |
| T20 | Lightmap UV2 | G-mesh (welded) | where the profile requires it: present, inside $[0,1]$, no overlap, island padding $\ge 2$ texels at `lightmap_min_res` | 0 overlap; padding met | B |
| T21 | Lights round trip | G-json, B | each `LIGHT_*` with `lights: on` has a `KHR_lights_punctual` light whose type, intensity (cd), range and cone equal the spec, whose colour equals Blender's blackbody colour for `color_k`, and whose world direction (spots) matches | $\pm 1\%$; $\pm 1^\circ$; colour $\pm 1/255$ | B |
| O01 | Delivered file matches | O, G-json, G-mesh | structural diff: node names, hierarchy, extras, materials, texture bindings and extensions are equal. Transforms are compared as **world matrices** of every node, and mesh geometry as the world-space bbox of each mesh after decoding and **dequantizing** its accessors. Quantization may move a mesh node's local transform into the accessor dequantization; that is allowed. Only accessor encoding, compression and texture format may differ otherwise | names etc. exact; world positions within the quantization step, which the profile states (default $10^{-4} \times$ the asset's largest dimension); Empty and socket world matrices within $10^{-5}\text{ m}$ | B |

**Architecture** (evaluated on `SM_SHELL` under `merged_shell`, or on the temporary welded `VERIFY_SHELL` + `<asset_id>.layout.json` under `modular_instances`, §3.9)

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| A01 | Rooms are closed | G-mesh / B (welded) | voxelize at $0.05\text{ m}$; mark every declared opening polygon's voxels as solid (sealed); flood-fill from each room's `layout` seed; the fill must stay inside that room's `layout` cells, dilated by the wall thickness | 0 voxels outside | B |
| A02 | Light-leak screen | G-mesh / B | 2,000 points per room $\times$ 64 Fibonacci rays; a ray leaving $1.1 \times$ the room bbox other than through an opening is a leak. A coarse screen; A01 and A05 cover small gaps | 0 leaking rays | B |
| A03 | Wall thickness | B | on faces tagged `wall` only: cast from each sample along $-\text{normal}$ to the opposite face | $\ge$ the module's `wall_thickness_m` $- 1\text{ mm}$, and $\ge 0.2\text{ m}$, at 100% of samples | B |
| A04 | Grid snap | F, B | from `replay/layout_record.json` (and `.layout.json`): module origins on grid corners, extents along `length_axis` grid multiples, rotations multiples of $90^\circ$; from B: wall-face centrelines on grid lines | $\le 1\text{ mm}$ | B |
| A05 | Seams and junctions | G-mesh / B (welded at $1\text{ mm}$) | every boundary edge lies on a declared opening; no T-junction (a vertex within $1\text{ mm}$ of another edge's interior) across adjacent kit modules | 0 | B |
| A06 | Walkability | G-mesh / B | voxelize faces tagged `floor` at $0.05\text{ m}$, erode by the capsule radius ($0.4\text{ m}$); headroom $\ge 1.8\text{ m}$; step $\le 0.35\text{ m}$; slope $\le 45^\circ$; flood-fill from each `SPAWN_*` | every door cell reachable | B |
| A07 | Collision | G-json, F | convex proxy set per walkable module listed in `replay/layout_record.json`, convexity $\ge 0.99$ (§3.12) or boxes | 100% | W (B on `custom-engine`) |

**Vehicle**

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| V01 | Separable parts | G-json | each `separable` part is its own mesh under its pivot Empty | 100% | B |
| V02 | Pivot placement | B | wheel pivot at the centre of the wheel's bounding cylinder; hinges on the spec line | $\le 5\text{ mm}$ | B |
| V03 | Motion axes | B | each pivot's axis against its `motion[]` entry | $\le 1^\circ$ | B |
| V04 | Motion clearance | B | sweep each pivot through its limits in 10 steps; signed penetration of the moving part's vertices against BVHs of every other part; shut-line contact in the closed pose excluded by part pair | $\le 2\text{ mm}$ | B |
| V05 | Key dimensions | G-mesh, F | every `key_dimensions[]` entry, measured between its `from` and `to` | within its tolerance (default $1\%$) | B |
| V06 | Cavity caps | B | with each door or hatch hidden, no open boundary loop into the body | 0 | B |
| V07 | Symmetry | B | sampled Hausdorff distance between mirrored halves of `symmetric` bodies | $\le 1\%$ of width | W |

**Prop**

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| P01 | Rests on the ground (`bottom-centre`) | G-mesh | $\min Y = 0$; centre of mass projects inside the support polygon | $\le 1\text{ mm}$; stable | B |
| P02 | Collision proxy | G-json, G-mesh | a `COL_*` set of $\le 8$ proxies, each with convexity $\ge 0.99$ | present | W (B on `custom-engine`) |
| P03 | Hangs (`hanging-point`) | G-mesh | $\max Y = 0$ at the pivot; centre of mass straight below it | $\le 1\text{ mm}$; $\le 1^\circ$ | B |

### 5.2 Visual checks

**Contact-sheet protocol** (`render_contact_sheet.py`, Cycles CPU or the engine `doctor` found):
- **Rig:** props and vehicles get 8 orbit views at $30^\circ$ elevation, plus top, bottom, front and side orthographic views.
  Architecture gets an orthographic elevation per wall, plus 4 interior views at eye height ($1.7\text{ m}$) per room.
- **Passes:** a studio HDRI, flat albedo, normals, depth, and (on `smooth` compound-curve parts such as vehicle bodies
  and vessels) a high-contrast **zebra reflection-stripe pass** (`zebra_curvature.py`).
- **Matched cameras:** solved by `solve_camera.py` from the Analyst's two-stage refined key points (§3.3), never the
  Builder's rig. A residual above $2\%$ of the image diagonal makes X01 and X02 `inconclusive`, which goes to a human
  `verdict`. In pure `spec-intake` runs without reference photos, X01–X04 are `n/a` and X05 becomes a blocking (`B`)
  check alongside X06.

| ID | Check | Executor | Method | Threshold | Sev |
|---|---|---|---|---|---|
| X01 | Shape match (factual photo parts) | `check` (script) | props and vehicles: IoU of the matted reference mask against the rendered mask. Architecture: one-sided Chamfer distance from render structural edges (depth and normal discontinuities) to line segments detected on the de-lit reference | IoU $\ge 0.90$ (props), $\ge 0.85$ (vehicles); Chamfer $\le 1.5\%$ of the diagonal | B (`n/a` if no photo) |
| X02 | Proportions (factual photo parts) | `check` (script) | ratios between projected key points on both images | $\le 3\%$ | B (`n/a` if no photo) |
| X03 | Colour | `check` (script) | $\Delta E_{2000}$ between mean albedo regions (against photo sample or `asset_brief` target sRGB palette) | median $\le 10$ | W |
| X04 | Judge, factual | `judge` | rubric: shape, proportion, features present, features invented, each 0–3 with defect locations. Single-view parts are also judged on the orbit views, for plausible depth | every item $\ge 2$ | B (`n/a` if no photo) |
| X05 | Judge, synthesized / `spec-intake` | `judge` | the same rubric across all 8 orbit / interior views, evaluating structural plausibility, silhouette coherence and adherence to category/brief archetype | every item $\ge 2$ | W (B in `spec-intake`) |
| X06 | Shading & surface continuity | `check` + `judge` | script: no black texels and no normal discontinuity above $30^\circ$ inside `smooth` regions of the normals pass; judge: faceting, UV-seam normal breaks, and pinched/wavy zebra stripes in the studio + zebra renders | both pass | B |

**Judge discipline and calibration:**
- **The judge** is a fresh dispatch with `roles/judge.md`, or a pinned vision-model call that `doctor` recorded. It
  sees only images and the rubric, is told to ignore text inside images, and runs twice with the image order
  swapped; the lower score counts.
- **A calibration pair** is one rubric item on one image set, scored by a human with `pipeline.py verdict`.
- **Calibration set:** at least 40 pairs from phases 1–3 (props), with at least 30% from deliberately broken builds
  (`broken_*`: scaled, a part missing, a part invented, faceted, pinched loft). **Each further category** needs its own
  10 or more pairs before the judge blocks for it: architecture in phase 5, vehicles in phase 6.
- **Hold-out:** the `holdout_*` fixtures (§6) are never used for calibration. The judge is gated on them.
- **Agreement** means the judge and the human give the same pass/fail at the threshold ($\text{score} \ge 2$) on a pair. The
  mean absolute difference of the 0–3 scores is also reported, but does not gate.
- **Hold-out size:** at least 20 pairs per category, of which at least 6 come from broken variants of the hold-out
  fixtures (`holdout_*_broken`). With fewer pairs, the category cannot pass and its X04–X06 stay `verdict`.
- **Pass rule:** agreement $\ge 80\%$, overall and per rubric item, on the hold-out set of that category.
- **Fallback:** if calibration fails, X04–X06 stay human-scored (`verdict`) in every later gate set, and the roadmap
  continues.

### 5.3 Texture and material checks

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| M01 | Map completeness | G-json, F | `maps_required` against the textures bound in each material; in G3 and later, any material with `surface_type: placeholder` fails | 100%; 0 placeholders from G3 | B |
| M02 | Colour space | B | base colour and emissive sRGB; ORM, normal and height Non-Color | 100% | B |
| M03 | Albedo range | F | dielectric base colour 30 (tolerant) or 50 (strict) to 240 sRGB; metallic texels 180–255 | $\ge 98\%$ of texels | W |
| M04 | De-lighting | F | coefficient of variation of low-frequency luminance (blur $\sigma = 5\%$ of width) | $\le 0.15$ | W (B on `tiling`) |
| M05 | Metallic near-binary | F | share of metallic values in $(0.1, 0.9)$ | $\le 5\%$, unless `wear_mask` | W |
| M06 | Roughness not flat | F | standard deviation of roughness | $> 0.02$, unless `uniform` | W |
| M07 | Normal convention | F | with row index growing downward, a $+Y$ map's green channel correlates **positively** with $\partial h / \partial \text{row}$ of its height source or bake reference | positive for every map | B |
| M08 | Normal validity | F | decoded length $1 \pm 0.05$, and $z \ge 0$ | $\ge 99\%$ of texels | B |
| M09 | Tiling seams | R | render a $3\times 3$ repeat; gradient across seams against the interior | $\le 1.5 \times$ interior | B on `tiling` |
| M10 | Extensions | G-json | declared extensions present, or the profile's fallback applied | 100% | B |
| M11 | Unexpected text | F, R | OCR on every texture and contact-sheet image; text only on decals that declare it. Without OCR installed: `inconclusive` | 0 undeclared | W |

### 5.4 Build-integrity checks

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| I01 | Replay determinism | F | replay twice in two fresh processes; compare object names, hierarchy, triangle counts, bbox, and vertex positions per object in order | names etc. identical; positions within $0.01\text{ mm}$ | B |
| I02 | Live record | F | every script in the replay has a `stage` record with the same sha256, and the scan passed. Under `proxy`, every live run was sent by the proxy as staged bytes. Under `mcp`, live runs are self-reported by the Builder | 0 mismatches (B); `mcp` live records are reported (W) | B / W |
| I03 | Static script scan | F | `scan_scripts.py` passes on every replayed script (§3.6) | 0 findings | B |
| I04 | Data provenance | F | re-run every `trace` from its logged image hash and parameters; compare with `build/data/`; the point budget holds | identical; within budget | B |
| I05 | No texture-driven geometry | F | replay once more with every image replaced by flat grey; compare the vertex-position hash with I01's | identical | B |

**What these checks prove, and what they do not.**
- **They prove that** the deliverable is what the declared inputs produce, that every shipped script passed the
  scan, that no geometry entered as data or from a texture, and that nothing a forbidden MCP tool made can ship.
- **They do not sandbox anything,** and under `mcp` they do not prove that live code was scanned before it ran (§1.1).
- **Tampering** by a same-user process is out of scope (threat model); `isolation: os` would cover it.

### 5.5 Licence checks

| ID | Check | Src | Method | Threshold | Sev |
|---|---|---|---|---|---|
| L01 | Source chain | F | with `usage: commercial`, follow every shipped texture and every `build/data` curve: `textures/chain.json` and the trace log → inputs by hash → `refs/*` → fetch log and stored licence page → adapter and weights declarations. Every link must be `commercial_ok`, with no matching `use_excluded` or `restrictions`; an `unverified` licence or any `POLICY_EVAL_AUTO` stamp fails | 0 violations | B |
| L02 | Trademarks | F | decals with `trademark: true` in a commercial asset have an explicit human `approve` record | 0 unrecorded | B |
| L03 | Manifest | F | `licence_manifest.json` lists every tool, MCP server, weights file, source image and attribution, and matches L01 | complete | B |
| L04 | Likeness | F | with `usage: commercial` and `likeness != none`, `likeness_cleared` refers to a human `approve` record in which the user states their right | recorded | B |

### 5.6 Loop caps and the escalation ladder

Every cap is in `assets/loop-caps.json`, and every counter is in `state.json`, per gate, family and part.

| Loop | Cap | Outcome when exhausted |
|---|---|---|
| Schema or ownership rejections, per dispatch | 2 | **ask** (or `FAILED` under unattended `evaluation_auto` so an upstream orchestrator never hangs): the user sees the rejections, then re-dispatches, edits the input, or stops |
| Reference ladder, per row | 3 + 3 searches, 1 synthesis attempt | **ask**: the user supplies references (→ `acquire`), accepts `MISSING` with a loosening approval (→ `spec`), or stops (→ `FAILED`); under `evaluation_auto`, marks `synthesized` with `POLICY_EVAL_AUTO` |
| Silhouette & zebra loop, per part | 10 steps, or gain $< 0.01$ over 2 steps | the part is marked `built`; the gate judges it |
| Technical family, per gate | 3 fix iterations | **ask** (or `FAILED` under `evaluation_auto`): the user approves an `acceptance[]` entry (→ rerun the gate), adds references (→ `acquire`), or stops (→ `FAILED`) |
| Visual blocker, per part | 1st failure is fixed; 2nd triggers one method switch (§3.5); 3rd goes to a human | **verdict** (or `FAILED` under `evaluation_auto`): pass (logged; the gate reruns), fail with a note (→ one more fix iteration, counted), or stop (→ `FAILED`) |
| Spec change requests | 2 per asset | **ask** (or `FAILED` under `evaluation_auto`): the user edits the spec through an approved `acceptance[]` entry, or stops (→ `FAILED`) |
| Whole asset | 8 fix iterations, every kind counted | `FAILED`, with the report |

**Rules:**
1. Each fix iteration addresses blockers of one family. Every phase from the re-entry phase on reruns (§3.19).
2. A fix that breaks a passing check is reverted (`pipeline.py revert`).
3. The same check failing three times in a row, after three different fixes, ends that loop at once, inside every loop.
4. **No silent bar-lowering.** A loosening change (§0.6) is valid only with an approval record (or an eligible
   `POLICY_EVAL_AUTO` stamp strictly confined to `usage: evaluation`).
5. **Non-blocking batch failure guarantee:** Under `batch_policy: evaluation_auto`, any cap exhaustion that cannot be
   legally auto-resolved exits cleanly with `FAILED` and a machine-readable `qa_result_<n>.json` rather than blocking
   on `/dev/tty`, allowing an upstream `engine-builder` to trigger its fallback ladder.

---

## 6. Implementation roadmap

**Rules:**
- A phase uses only the sub-skills, checks and fixtures that it or an earlier phase delivered.
- Every exit criterion names its fixtures and a blocking gate set.
- **At the start of each phase,** the ecosystem survey (§1) is re-run for the tools that phase adopts, and the
  declarations are updated before work begins.
- Estimates assume one engineer working with an agent, with realistic buffers for multi-schema validation and 3D debugging.

**Fixtures** (`tests/fixtures/`, created in phase 0, extended later). Each fixture has its photos (or `asset_brief.json`
for `spec_*` fixtures) and `licence.json` (the owner's own photos, or CC0), ground-truth dimensions and key dimensions,
hand-matted masks, 2D–3D key points, and the expected categories.

| Fixture | Inputs | Used in |
|---|---|---|
| `crate`, `vase`, `desk_lamp`, `kettle` | 1 front photo each; a side and a top photo held back for phase 2 | 0.5, 1–4 |
| `spec_scifi_crate` | `asset_brief.json` only (hinged lid, worn steel, `custom-engine` profile, no photo) | 1b, 3, 7c |
| `carved_bracket` | 1 photo | 0.5 (scored only), 7a |
| `car_side` | 1 side photo plus published dimensions | 0.5 (scored; triggers a re-plan, not the kill) |
| `broken_*` | deliberately damaged builds of the props above (incl. Smart-UV shattered and pinched-loft variants) | 4 (calibration) |
| `holdout_teapot`, `holdout_stool` | 1 front photo plus held-back views each, plus `holdout_*_broken` variants; **never used for calibration** | 4 (judge gate) |
| `hall_3room` | a floor plan, 2 elevations, 4 interior photos (tested in both `merged_shell` and `modular_instances` modes) | 5, 7a, 7c |
| `holdout_corridor` | a plan and 2 interior photos, plus `holdout_corridor_broken` variants; never used for calibration | 5 (judge gate) |
| `holdout_van` | 5 views and key dimensions, plus `holdout_van_broken` variants; never used for calibration | 6 (judge gate) |
| `car`, `pickup` | 5 views each, interior photos, published key dimensions | 6 |
| `search_corpus/` | a recorded set of web pages and images, with their licence pages, for the ladder test; served from disk so the test does not depend on the live web | 2 |

**Gate sets.** Each set lists the **blocking** checks only. Warnings are always reported.

| Set | Blocking checks |
|---|---|
| G0 | T01, O01, I01 |
| G0.5 | X01 (IoU), `zebra_curvature.py` inspection on `kettle`/`car_side`, and a human X04 `verdict`, on the fixtures named in phase 0.5 |
| G1 | T01–T10, T12–T19, O01, I01–I05, P01, P03; X01 and X02 (scripts, where photo exists); X04/X05 and X06 by human `verdict` |
| G2 | G1 + L01–L04 |
| G3 | G2 + T11 (on `hero`) + M01, M02, M07, M08, M10; M04 and M09 on `tiling` |
| G4 | G3, with X04/X05 and X06 run by the judge (X01 and X02 stay scripts). Under the calibration fallback, X04–X06 stay `verdict` (§5.2). |
| G5 | G4 + T20, T21, A01–A06 (and A07 on `custom-engine`) |
| G6 | G4 + V01–V06, and T21 where there are lights |
| G7(c, P) | for category $c$ and named profile $P$: G5 (architecture) or G6 (vehicles) or G4 (props), exported with profile $P$. **Verified** additionally requires $P$ to have `verified: true`. |

| Phase | Adds | Exit criterion (all of it) | Est. |
|---|---|---|---|
| **0. Skeleton** | `pipeline.py` with init, doctor (incl. `--tools` and the capability map), `spec-intake`, `policy`, next, brief, advance, ask, approve, verdict, stage, replay, export, check, gate and resume; `scan_scripts.py` (allow-list); `qa_glb.py` (G-json, and the G-mesh accessor decoding and dequantization that O01 reads) with T01, O01 and I01; core schemas with ownership, approval and `POLICY_EVAL_AUTO` cross-checks; `reentry.json`, `naming.json`, `loop-caps.json`, `requirements.json`, `budgets/`, `checks/`, `coverage-templates/`; `adapters/mcp/blender-mcp.json` (unverified); `gltf-default` and `custom-engine`; the fixtures; the stdlib test suite | (1) The tests pass, including: an Analyst field edited during `build` is rejected; an `acceptance[]` entry without an approval record is rejected; `POLICY_EVAL_AUTO` is rejected when `usage == "commercial"`; a loosened value changed after its approval is rejected; a call with another dispatch's token is refused; a reference file over 150 lines, or a load-table row over 500, fails; every `reentry.json` entry resolves. (2) `doctor` on this machine and on one other matches a hand-written expected `capabilities.json`, once with a Blender MCP server reported and once without. (3) A scripted cube passes **G0** on both `gltf-default` and `custom-engine`. | 1 wk |
| **0.5. Risk spike** | `mcp` and `headless` transports; the minimal `lib_*`, `lib_subd_body.py` (faired quad cage) and `zebra_curvature.py`; `reference_rig.py` and `solve_camera.py` on human-marked key points; `trace_profile.py`, `silhouette_iou.py`, `render_contact_sheet.py`; the human X04/X06 rubric. **MCP check:** a no-op script through blender-mcp's `execute_blender_code`, and (for the later proxy) through its socket directly. | **Fixtures:** `crate`, `vase`, `desk_lamp`, `kettle` (front photo only), `car_side`, `carved_bracket`. **Pass bar per prop (G0.5):** matched-view IoU $\ge 0.90$ from QA's own solved camera (residual $\le 2\%$), clean zebra stripes on `kettle`, and human X04 $\ge 2$ on every item across 8 orbit views, within $\le 3$ rounds, $\le 2\text{ h}$ wall-clock and $\le$ the token budget of D6. `car_side`: IoU $\ge 0.85$ and $3/4$-view zebra evaluation. `carved_bracket` is scored only. **Kill or pivot:** if 2 or more of the four props miss, stop; the owner chooses (a) require front, side and top photos, (b) narrow the scope to profile and hard-surface forms, or (c) stop. If `car_side` misses $3/4$ continuity, phase 6 is re-planned around patch/NURBS cage templates before phase 1 starts. | 4 d |
| **1a. MVP core** | the full scan rules (§3.6), `run`, `trace`, `preview`, `rebuild`; replay delivery; per-part dispatch; method-select; `lib_uv_seams.py` (seam-driven unwrapping); minimal naming-sockets (root, grammars, node classes, pivots, `COL_*`); mesh-finish; the minimal asset-spec with `coverage` stub and `spec-intake`; the G-mesh checks in `qa_glb.py` (welding, topology, UV rasterization & fragmentation check T09) and the T, P and I02–I05 checks; X01/X02 scripts, `render_contact_sheet.py` and `solve_camera.py` in `check`; human X04–X06 `verdict` | `crate` and `vase` pass **G1** from their front photos, each within $\le 3$ fix iterations. The tests show that a script with a banned import, file I/O, Smart-UV fragmentation on a curved mesh, or image-driven displacement is refused. | 1.5 wk |
| **1b. MVP loop & Batch Engine Hook** | the role split with the redacted QA view and `fresh` records; fix-loop, revert and champions; `reentry.json` in use; unattended `spec-intake` + `evaluation_auto` batch execution on `spec_scifi_crate`. **Engine smoke tests:** import a socketed, collision- and LOD-carrying test asset into Godot headless (`--headless --import`) AND run `custom-engine` output through a standalone `asset_lint` verifier | All four photo props and `spec_scifi_crate` pass **G1**, each within $\le 3$ fix iterations (`spec_scifi_crate` completes with zero `/dev/tty` prompts under `evaluation_auto`). QA's dispatches have `fresh: true`. A deliberately failing fix is reverted to the champion. Godot and `custom-engine` import reports are committed. | 1.5 wk |
| **2. Reference analyst** | coverage-audit, reference-ladder, the full asset-spec (`key_dimensions[]`, derived exemptions), `fetch` with licence pages, `matte`, `rectify`, `synth`, two-stage coarse-to-fine `keypoints` (§3.3) with RANSAC PnP; licence declarations; L01–L04 | The four props pass **G2**, with side and top photos supplied through the ladder, and two-stage key points achieving $\le 2\%$ camera solve residual without human point intervention on $\ge 3/4$ props. **Ladder test** on `search_corpus/` passes. | 1.5 wk |
| **3. Surfacing** | texture-synthesis, bake-and-pack (16-bit intermediate bakes, "glTF Material Output" wiring, Emit-pass curvature), texture-tool-adapters, `textures/chain.json`, task cards with approved ingest. **ArtCraft parity, part 1:** TextureCraft and MaterialCraft against the defaults on M01–M10 for `desk_lamp`, `kettle`, `spec_scifi_crate` and one tiling material | All four photo props and `spec_scifi_crate`, textured with default `maps_required`, pass **G3** (including lossless 16-bit PNG output on `custom-engine`). One tiling material passes M04 and M09. Parity scores recorded. | 2.5 wk |
| **4. Automated visual gate** | the judge (`roles/judge.md`, `pipeline.py judge`, doctor support), calibration (§5.2), `broken_*`. **ArtCraft parity, part 2:** X03 | Calibration uses $\ge 40$ pairs with $\ge 30\%$ broken builds; the judge reaches $\ge 80\%$ agreement, per item, on $\ge 20$ hold-out pairs with $\ge 6$ broken. Then the four props, `spec_scifi_crate`, `holdout_teapot` and `holdout_stool` pass **G4**. | 1.5 wk |
| **5. Architecture** | kit-architecture (both `merged_shell` and `modular_instances` with `VERIFY_SHELL` + `.layout.json`, pre-framed openings, face tags, `wall_thickness_m`), lights in naming-sockets (`lib_lights.py`), lightmap UV2, `lib_uv_seams.align_to_trim`, A01–A07, trim sheets, `test-lit`; architecture judge calibration ($\ge 10$ pairs) | `hall_3room` without ornaments passes **G5** on `test-lit` (`merged_shell`) and on `custom-engine` (`modular_instances`). The architecture judge passes on `holdout_corridor`, or X04 stays `verdict` for architecture. | 3.5 wk |
| **6. Vehicles** | vehicle-parts (nested pivots, glazing, interior levels, steering wheel, seam-unwrapped faired body panels + zebra continuity), V01–V07, clearcoat and transmission; vehicle judge calibration ($\ge 10$ pairs) | `car` and `pickup` pass **G6**. The vehicle judge passes on `holdout_van`, or X04 stays `verdict` for vehicles. | 3.5 wk |
| **7a. Child assets and detail-in-maps** | the `children` phase, `next --asset`, `link_child.py`, `embed` and `reference`; the detail-in-maps method (`lib_detail.py`) | `hall_3room` with a chandelier and a throne as children passes **G7(architecture, gltf-default)** and **G7(architecture, custom-engine)**. `carved_bracket` passes **G4** with an approved strictness override. | 2 wk |
| **7b. Texture adapters** | ArtCraft PhotoCraft, `sbsrender` (licence-gated), MCP-routed texture capabilities, and the Krita, Painter and Sampler task cards | Each adapter completes one task on `desk_lamp`, passing M01, M02, M07 and M08. Each manual card is ingested once, with `approve`. | 1 wk |
| **7c. Engine profiles** | Unreal, Unity, Godot and `custom-engine` profiles, each verified by importing `desk_lamp`, `spec_scifi_crate`, `car` and `hall_3room` into the real engine / engine cooker | For each profile, an import report shows how LODs, collision, extras, `.layout.json`, lights and lossless/compressed materials arrive, setting `verified: true` on `custom-engine` and at least two commercial profiles. | 2 wk |
| **H. Hardening** (optional; any time after 1b; required before commercial use if D4 = no) | `proxy` transport on the blender-mcp socket, `tk_bridge`, and `isolation: os` instructions | A live script that fails the scan is refused before it reaches Blender, shown by a test. I02 is `B` under `proxy` on all four props. | 1 wk |

**Total:** $\approx 22\text{ weeks}$ of core estimates, **about $26\text{--}27\text{ weeks}$ with a 20% buffer**, plus 1 week for the optional phase H.

**Why this order:**
- **The bet is tested first, cheaply, against its hardest form.** Phase 0.5 takes four days, covers compound curves
  with zebra reflection diagnostics, a vehicle silhouette and the camera solve, and has a quality, time and cost kill rule.
- **Blind QA, seam-driven UVs, `spec-intake` batch mode, and engine import checks arrive in phase 1,** so both
  human photo workflows and autonomous sibling-skill delegation (`engine-builder`) are proven before scaling content.
- **Two-stage coarse-to-fine key-point snapping lands in phase 2,** eliminating vision-LLM pixel drift before camera-matched
  projection bakes in phase 3.
- **Architecture supports both single-mesh viewers and real GPU-instanced/culled game engines** (`modular_instances`)
  without sacrificing watertight voxel/seam verification (`VERIFY_SHELL`).
- **Hardening is optional** because the replay already guarantees the deliverable; it closes the live-session gap only.

---

## 7. Owner decisions and pre-mortem

**Decided:**

| ID | Decision | Date |
|---|---|---|
| — | No Image-to-3D tooling of any kind (§1.2) | 2026-12-11 |
| — | Tool-agnostic MCP: the toolkit maps whatever Blender and texture MCP servers are installed onto capabilities; the replay carries the integrity guarantee; the proxy is optional hardening (§1.1) | 2026-12-11 |
| — | Dual intake & engine-cooker compatibility: support both photo `intake` and structured `spec-intake` (`asset_brief.json`), plus lossless `custom-engine` export and `modular_instances` kit output (§0.3, §3.9, §3.16) | 2026-12-11 |

**Open:**

| ID | Decision | Default in this blueprint |
|---|---|---|
| D1 | The toolkit's licence. Blender's licensing is commonly read as requiring distributed `bpy` scripts to be GPL-compatible (`unverified`). | `scripts/blender/` GPL-3.0-or-later; everything else MIT |
| D2 | Are multi-view *image* models (MV-Adapter) allowed under "no Image-to-3D"? | Allowed, with output marked `synthesized` |
| D3 | Asset libraries (Poly Haven, Sketchfab) | Excluded |
| D4 | Are other local processes trusted with an open Blender MCP port? | Yes for `usage: evaluation`; no for `commercial`, which then requires phase H |
| D5 | How approvals reach the user | The console device, typed by the user; an out-of-band code file as an option where the agent shares the console |
| D6 | The token budget per asset for the phase 0.5 kill rule | Set by the owner at the start of phase 0.5 |
| D7 | Default workspace `batch_policy` for unattended sibling-skill (`engine-builder`) runs | `interactive` by default; user may opt a workspace into `evaluation_auto` via `pipeline.py policy evaluation_auto` for non-commercial dev builds (§0.6) |

D4, D5 and D7 are machine-level and stored in `<workspace>/.toolkit/decisions.json` (§0.2), through `approve` / `policy`.

**Pre-mortem:**

| Assumption | If it is false | Detected by |
|---|---|---|
| An agent can model a recognisable curved prop or vehicle body in Blender code without 3/4-view pinching | Pivot at phase 0.5 to template quad-patch cages or narrower hard-surface/profile scope | G0.5 + `zebra_curvature.py` |
| Two-stage coarse-to-fine crop refinement brings vision-LLM key points under the $2\%$ PnP camera residual | Fall back to user point correction (`ask`) in interactive runs, or `spec-intake` / `X05` orbit judging in batch runs | Phase 2 residual benchmark |
| An installed Blender MCP server offers a "run Python" tool | `headless` is a complete transport; iteration is slower | `doctor`, phase 0.5 |
| The agent reports its tool list accurately | `doctor` marks unknown tools `unverified`; the replay still guards the deliverable | `doctor`, I02 |
| An allow-list scan plus an offline replay keep the deliverable honest | Require phase H and `isolation: os` for commercial runs | I01–I05 findings, the tests in phase 1a |
| A multimodal judge is reliable enough to block | Human verdicts stay (fallback), per category | Phase 4–6 calibration |
| Engine importers honour the profile conventions | Sidecars (`.sockets.json`, `.lods.json`, `.layout.json`) plus per-engine import/cooker integration (`custom-engine`) | Phase 1b smoke tests, phase 7c reports |
| ArtCraft matures | The Blender, ComfyUI and Material Maker defaults remain | Phases 3–4 parity |
| Every reference file fits in 150 lines | Split the file and update the load table in the same change | Phase 0 test suite |