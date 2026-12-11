# Blueprint: `3d-asset-pipeline`, a portable agentic photo-to-game-asset toolkit

Status: design blueprint, nothing built yet. Date: 2026-12-11.

This document specifies a single, self-contained skill directory that turns reference photos
into validated, game-ready glTF 2.0 assets in three categories: walkable architecture,
vehicles with moving parts, and props. It covers:

- the roles;
- the sub-skills;
- the artifacts they hand to each other;
- the routing between procedural and generative modelling;
- surfacing (textures and materials);
- the QA gates;
- a build order.

It is written to be copied to any machine. Every machine-specific fact (paths, keys,
installed tools, engine conventions) is read from arguments, environment variables or data
files at run time, never written into the skill.

---

## 0. Design principles

1. **One directory, many small parts.** The toolkit ships as one tree with a thin router `SKILL.md` and
   one reference file per sub-skill (50–150 lines each), loaded only when its phase starts.
   Copying the directory installs the whole toolkit. Nothing outside it is required except
   the tools probed by `doctor`.
2. **Headless first.** Every step on the default path runs as
   `blender --background --python <script> -- <args>` or as a stdlib-only Python script.
   Blender MCP, GUI applications and paid services are optional *adapters* behind the same
   script interface. If one is missing, the route that needs it is degraded, and the run still works.
3. **Artifacts are the only handoff.** Roles never pass state through chat. Each phase reads
   named files and writes named files in the asset workspace. A run can be stopped, moved
   to another machine and resumed from its files.
4. **Separate eyes.** The role that builds never judges its own work. QA sees artifacts only,
   not the Builder's reasoning.
5. **Provenance decides strictness.** Every part and every texture map carries a provenance:
   `factual`, `analog` or `synthesized`. Factual parts are checked against photos. Synthesized
   parts are checked for plausibility and style consistency only, and are never presented as fact.
6. **Bounded loops.** Every loop has a hard cap. Exhausting it escalates; it never quietly lowers
   the bar.

### Portability contract

| Concern | Rule |
|---|---|
| Paths | Every path is an argument or relative to the asset workspace. No absolute paths or user names in the skill. |
| Secrets | Providers read keys from named environment variables (`MESHY_API_KEY`, `TRIPO_API_KEY`, …). Docs name the variable, never a value; scripts never print one. |
| Tools | `doctor` probes for Blender (version ≥ the minimum stated in `assets/requirements.json`), Python, GPU, network, web search, provider keys and optional GUI tools. It writes `capabilities.json`. |
| Agent runtime | Roles are plain Markdown briefs in `roles/`. Their permissions are stated as capabilities (`read-files`, `write-workspace`, `write-scene`, `network`, `web-search`), so any agent runtime can map them onto its own tool sets. |
| Engines | Unreal, Unity, Godot and custom engines are data files in `assets/export-profiles/*.json` (axes, scale, normal-map convention, naming, LOD suffix, collision prefix). No engine-specific code. |
| Dependencies | Orchestration and validation use only the Python standard library. Mesh work uses Blender's bundled Python. Optional helpers (gltf-validator, gltf-transform, KTX tools) are probed, never assumed. |

### Proposed directory layout

```
3d-asset-pipeline/
├── SKILL.md                      # router: phases, gates, which reference to load when (≤ 100 lines)
├── roles/
│   ├── reference-analyst.md
│   ├── builder.md
│   └── qa-inspector.md
├── references/                   # one sub-skill each, 50–150 lines
│   └── <sub-skill>.md            # see §3
├── scripts/
│   ├── pipeline.py               # stdlib CLI: init, doctor, status, advance, gate, report
│   ├── spec_schema.py            # validate asset_spec.json / coverage.json
│   └── blender/                  # run with: blender --background --python <file> -- <args>
│       ├── qa_technical.py
│       ├── render_contact_sheet.py
│       ├── cleanup_import.py
│       ├── bake_maps.py
│       ├── export_gltf.py
│       └── kit_*.py              # modular-architecture generators
├── adapters/                     # one file per external tool; uniform interface
│   ├── image_to_3d/<provider>.py
│   ├── texture/<tool>.py
│   └── blender_mcp.py            # optional live-scene transport
└── assets/
    ├── schemas/asset_spec.schema.json, coverage.schema.json, qa_report.schema.json
    ├── export-profiles/{gltf-default,unreal,unity,godot}.json
    ├── budgets/{architecture,vehicle,prop}.json   # tri, texture, material-slot, LOD budgets
    ├── coverage-templates/{architecture,vehicle,prop}.json
    └── requirements.json         # minimum tool versions
```

### Asset workspace (per asset, relative paths only)

```
<workspace>/<asset_id>/
├── refs/raw/            refs/clean/          refs/synth/        # input, matted, synthesized
├── capabilities.json    coverage.json        asset_spec.json
├── build/<asset_id>.blend  build/scripts/*.py  build/import/     # Builder only
├── textures/<material>/{base_color,orm,normal,emissive}.png      # + .ktx2 after packing
├── renders/contact_<iteration>.png  renders/ref_pairs/
├── export/<asset_id>.<profile>.glb
├── qa/qa_report_<iteration>.md  qa/qa_result_<iteration>.json
└── log/run.jsonl                                               # one line per phase transition
```

---

## 1. Existing ecosystem and best practices

All facts below were retrieved on **2026-12-11** from primary sources: repositories, the GitHub API, vendor API docs and
the Khronos specification. `unverified` marks a claim that could not be confirmed. Limits of this pass:

- WebSearch was not available, so tools were found through GitHub search and known vendor URLs. Newcomers
  that are not on GitHub may be missing.
- docs.blender.org, blender.org and helpx.adobe.com refused automated fetches. Their content was read from the
  vendors' own doc sources on GitHub where possible.

Re-run this survey before each roadmap phase; the field moves monthly.

**Verdicts:**
- **adopt:** use as a default adapter or dependency.
- **adapt:** borrow the pattern, or use as an optional adapter under conditions.
- **avoid:** do not depend on it.
- **watch:** revisit later.

### 1.1 Blender automation and MCP

| Tool | Facts | Verdict |
|---|---|---|
| **blender-mcp** (now "MCP for Blender") ([github.com/ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp)) | <ul><li>Community add-on and MCP server, not affiliated with the Blender Foundation. GPL-3.0-or-later from v2.4.0 (MIT up to 2.3.4). About 38k stars, last push 2026-12-08.</li><li>12 tools, including `execute_blender_code` (arbitrary Python), `get_scene_info`, `look`, `import_asset`, and generators backed by Rodin, Meshy, Tripo and Hunyuan3D.</li><li>Uses an **unauthenticated** JSON-over-TCP socket on `localhost:9876`; the README says anyone who can reach the port can run Python.</li><li>Telemetry is on, with a `disable_telemetry` tool. Optional `BLENDER_MCP_SAFE_MODE=1`.</li><li>Assumes a GUI Blender; running it under `--background` is undocumented.</li></ul> | **Adapt.** Copy its tool split (scene info, screenshot, asset import) into the optional `blender_mcp.py` transport. Default to off: localhost only, telemetry disabled, raw code execution disabled. The default path stays `blender --background --python` with versioned scripts. |
| Official Blender Foundation MCP | None on the extensions platform (1,748 entries checked through its JSON API). blender.org/lab: `unverified`. | Nothing to adopt. |
| Other Blender MCPs and skill packs (scenario-labs/blender-plugin, arjun988/blender-skills, EL4CTEO/blender-skills) | The first is tied to a SaaS. The skill packs are MIT, with quality `unverified`. | **Avoid** as dependencies; read for ideas only. |
| Blender itself | Latest tag v5.3.1. The bake operator has an `exec` path, so `bpy.ops.object.bake` runs under `--background` with Cycles (source: `object_bake_api.cc`). GPU selection in background mode is `unverified`. | **Adopt.** `doctor` smoke-tests a bake. |

### 1.2 Image-to-3D (Route B providers)

| Provider | Licence / output ownership | Agent fit | PBR / topology / parts | Verdict |
|---|---|---|---|---|
| **Tripo** ([developers.tripo3d.ai](https://developers.tripo3d.ai)) | Paid plans: the user "generally" owns outputs. **Free plan: Tripo retains all rights.** Tripo says it does not train on inputs or outputs. | Official CLI (`tripo-cli`, `--json`, batch manifests) and an MCP server. Keys come from `TRIPO_API_KEY` and `TRIPO_REGION`. | <ul><li>PBR on by default, with a `delight` option.</li><li>Quad output on P2, up to 25k quads.</li><li>Smart Segmentation returns named parts.</li><li>Separate Retopology and Smart UV endpoints.</li></ul> | **Adopt**: the first adapter for the MVP. |
| **Meshy** ([docs.meshy.ai](https://docs.meshy.ai/en/api/image-to-3d), ToS 2026-12-04) | Paid plans: the customer owns outputs. **Free plan: Meshy owns outputs and licenses them CC BY 4.0.** It trains on content unless you opt out. | REST API with asynchronous tasks. | <ul><li>`enable_pbr` (default off).</li><li>`topology` quad or tri, with `target_polycount` 100–300k.</li><li>Natively separated parts on `meshy-t2`; no segmentation endpoint.</li></ul> | **Adopt, paid plan only.** |
| **Hyper3D Rodin** ([docs.hyper3d.ai](https://docs.hyper3d.ai)) | Terms `unverified` (the terms page returned 404). | REST API v2. | Textures 2K–12K; Gen-2.5 tiers. Quad mode `unverified`. | **Adapt**: check the terms before commercial use. |
| **Hunyuan3D 2.1 open model** ([github.com/Tencent-Hunyuan/Hunyuan3D-2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1)) and **Hunyuan3D-Part** | The licence **does not apply in the EU, UK or South Korea**. Services above 1M MAU need a separate licence. | Local, needs about 29 GB VRAM for shape and texture together. | PBR paint model; part segmentation in a separate repo. | **Avoid** for users in those territories; adapt elsewhere. |
| **Hunyuan3D 3.x cloud** ([tencentcloud.com/document/product/1284/75540](https://www.tencentcloud.com/document/product/1284/75540)) | Cloud terms `unverified`. | Asynchronous submit and query API. | `EnablePBR`; `FaceCount` 3k–1.5M. | **Adapt**: confirm the terms and region first. |
| **TRELLIS.2** ([github.com/microsoft/TRELLIS.2](https://github.com/microsoft/TRELLIS.2)) | The model and code are MIT, **but its dependency nvdiffrast is licensed for non-commercial research or evaluation only**. | Local Python; at least 24 GB VRAM. | PBR GLB; dense output that needs retopology. | **Adapt, evaluation only.** It is the no-key local route, but it is not for commercial assets unless the dependency is replaced or licensed. |
| SAM 3D Objects | Outputs Gaussian splats, not game meshes. | — | — | **Avoid** for meshes. |
| PartCrafter (MIT), Direct3D-S2, Step1X-3D, TripoSG | Repo metadata only; not evaluated. | Local. | PartCrafter generates part-structured meshes. | **Watch.** PartCrafter is a candidate for vehicle parts. |

**Consequence for the design.** Licence is a routing input, not a footnote:

- Every provider adapter declares
  `licence: {commercial_ok, territory_excluded[], output_owner_by_plan, trains_on_inputs}`.
- `route-select` refuses a provider whose declaration conflicts with the spec's `usage` (commercial or
  evaluation) and the user's region.

### 1.3 Mesh and glTF QA and optimisation

| Tool | Facts | Verdict |
|---|---|---|
| **Khronos glTF-Validator** ([github.com/KhronosGroup/glTF-Validator](https://github.com/KhronosGroup/glTF-Validator)) | Apache-2.0. `gltf_validator <file>` writes `<file>.report.json` and exits non-zero on errors. | **Adopt**: gate T01. |
| **glTF Transform** ([gltf-transform.dev/cli](https://gltf-transform.dev/cli)) | MIT, v4.5.1. CLI and Node API: inspect, dedup, weld, simplify, KTX2 (etc1s/uastc), resize, tangents and more. Whether it needs external KTX-Software is `unverified`. | **Adopt**: post-export optimisation, and a Node-side check of extras and names. |
| **gltfpack / meshoptimizer** ([meshoptimizer.org/gltf](https://meshoptimizer.org/gltf/)) | MIT, v1.3. **It drops extras unless you pass `-ke`, and merges nodes and materials unless you pass `-kn` and `-km`.** | **Adopt, always with `-kn -km -ke`.** Without them it erases the sockets and part names. |
| **trimesh** ([trimesh.org](https://trimesh.org)) | MIT, v5.2.4. Offers `is_watertight`, mass properties, and GLB scene loading. | **Adopt** as a second-opinion geometry check on the exported `.glb` outside Blender. |
| **3D Print Toolbox** | Now a Blender extension (v1.5.0, GPL-3.0). Whether it runs under `--background` is `unverified`. | **Adapt**: reimplement its checks (non-manifold, degenerate, intersections) with `bmesh` in `qa_technical.py`. Do not depend on the extension. |
| **Blender glTF exporter** (KhronosGroup/glTF-Blender-IO docs) | <ul><li>Custom properties are exported as `extras` **only when Include > Custom Properties (`export_extras`) is on**.</li><li>Punctual lights are opt-in.</li><li>Exports KHR_materials_* (clearcoat, transmission, emissive_strength…), KHR_texture_transform and KHR_texture_basisu.</li><li>**KHR_mesh_quantization is import-only.**</li><li>The docs warn that support for transmission in real-time engines "is not yet widespread".</li></ul> | **Adopt.** `export_gltf.py` sets `export_extras=True` and the profile's light option explicitly. Quantization runs afterwards in gltfpack or glTF Transform. |

**glTF extension status** (Khronos `extensions/README.md`):

- **Ratified:** KHR_texture_basisu, KHR_mesh_quantization, KHR_texture_transform, KHR_materials_emissive_strength,
  KHR_materials_clearcoat, KHR_materials_transmission, KHR_lights_punctual, EXT_meshopt_compression.
- **Not yet final:** KHR_collision_shapes and KHR_physics_rigid_bodies are review drafts, so collision travels as
  named `COL_*` proxies.

**What engines do with node `extras` on import:**

| Engine | Behaviour | Source |
|---|---|---|
| Godot 4.8 | Keeps node, mesh and material extras as metadata. | Engine source, `gltf_document.cpp` |
| Unity glTFast | Supports extras only through an add-on API; they are not mapped automatically. Its feature page does not list KHR_materials_emissive_strength. | glTFast feature page |
| Unreal (Interchange) | `unverified`. | — |

**Consequence:** socket data is written twice:

- as node `extras`;
- as a sidecar `<asset_id>.sockets.json` that holds names, transforms and properties.

Each export profile states which one its engine reads.

### 1.4 Reference-gap tools

| Tool | Facts | Verdict |
|---|---|---|
| **rembg** ([github.com/danielgatis/rembg](https://github.com/danielgatis/rembg)) | MIT, v2.0.91. CLI and HTTP server; models include isnet, BiRefNet and SAM. Licences of individual model weights vary (BRIA RMBG is probably non-commercial). | **Adopt**, with a whitelist of MIT/Apache weights. |
| **BiRefNet** ([github.com/ZhengPeng7/BiRefNet](https://github.com/ZhengPeng7/BiRefNet)) | MIT. | **Adopt** through rembg. |
| **SAM 3 / 3.1** | SAM License: royalty-free, with trade-control and military exclusions. Text-prompted masks ("wheel", "door"). | **Adopt** for part masks. Use **SAM 2** (Apache-2.0) where the SAM License is unacceptable. |
| **MV-Adapter** | Apache-2.0. Generates orthographic multi-view images. Last push 2025-06. | **Adapt**: rung-3 turnaround synthesis, alongside the providers' own multi-view features (Tripo image-to-multiview, Meshy multi-image). |
| Zero123++ | Last push 2024-02. | **Avoid**: stale. |
| Depth Anything V2 | Only the Small model is Apache-2.0; Base, Large and Giant are CC-BY-NC. | **Adapt, Small only**, for proportion and scale checks. |

### 1.5 Texture and material tools

| Tool | Facts | Can an agent drive it headless? | Verdict |
|---|---|---|---|
| **Blender (Cycles bake and node materials)** | Bundled with the default path. | **Yes** | **Adopt**: the default for bake-and-pack and procedural materials. |
| **ComfyUI** (docs.comfy.org) | HTTP API: `POST /prompt`, `GET /history/{id}`, image upload. | **Yes** | **Adopt** as the local diffusion backend: de-lighting, inpainting unseen regions, texture upscaling. Every workflow JSON is pinned in `adapters/texture/`. |
| **Material Maker** (MIT, v1.8) | `material_maker --export-material --target <Blender\|Godot\|Unity\|Unreal> -o <out> <file.ptex>`. | **Yes** | **Adopt** for tileable procedural materials. |
| **Tripo / Meshy retexture** | Tripo texture endpoint with `delight`, up to 8K; Meshy `enable_pbr`. | **Yes** (cloud) | **Adopt** as cloud retexturing. Same licence gate as §1.2. |
| **ArtCraft: TextureCraft, MaterialCraft, PhotoCraft** ([getartcraft.com](https://getartcraft.com), [github.com/storytold/artcraft](https://github.com/storytold/artcraft)) | Rust apps from the ArtCraft Team, licensed MIT or Apache-2.0. Each has a CLI, a JSON control channel and an MCP server.<ul><li>**TextureCraft** v0.7.3: layered PBR painting, GPU bakes (AO, curvature, thickness), 8K, UDIM; `texturecraft-cli mcp --headless --read-root … --write-root …`.</li><li>**MaterialCraft** v0.5.0: node materials that open and create `.sbs`, with PBR export up to 8K.</li><li>**PhotoCraft** v0.24.6: image editor with PSD/PSB/.kra support and over 500 commands. Its headless CLI is listed for macOS only; Windows is `unverified`.</li><li>All three are alpha or "in development", and only weeks old.</li><li>They are agent-built recreations of established applications, MaterialCraft of Substance Designer for example. They cover the same workflows, with permissive licences and agent control built in from the start.</li></ul> | **Yes**, by design (CLI and MCP) | **Adapt, promising: tested from phase 3.** It is the only option that offers Substance-class texturing workflows with a permissive licence and headless agent control, which is the gap this pipeline has.<ul><li>**Risks:** fast version churn; behaviour and file-format compatibility with the original applications (for example `.sbs`) is not yet proven; it is unclear how long the project will be maintained.</li><li>**Mitigation:** pin versions in `assets/requirements.json`. Every ArtCraft task runs behind the adapter interface with a Blender or ComfyUI fallback. A task is promoted to the default only once it passes the parity test in roadmap phase 3.</li></ul> |
| **Adobe Substance 3D** (AdobeDocs GitHub) | <ul><li>Designer ships `sbsrender`, `sbscooker` and the baker, renamed `substance3d_baker`; Designer 16.1.0 is from 2026-12-08.</li><li>Painter is scriptable only while running (`--enable-remote-scripting`).</li><li>Sampler (Image to Material, AI Delight) has a Python API but no documented headless mode.</li><li>**The licence terms of the Substance Automation Toolkit (SAT) are `unverified`.**</li></ul> | **Partial**: Designer's CLI tools yes; Painter and Sampler no. | **Adapt, licence-gated.** Use `sbsrender` for `.sbsar` batch rendering only if the user has a licence that covers automation. Painter and Sampler are `manual` adapters (task cards). |
| **Photoshop** | UXP plugins run inside the desktop app. The cloud Photoshop API (Firefly Services) is the headless route, with its licence `unverified`. | Desktop no; cloud API yes | **Avoid** on the default path; optional cloud adapter later. |
| **Krita** | Python API inside the app; the CLI only does `--export`; no documented headless script runner. krita-ai-diffusion (GPL-3.0) runs only inside the GUI, on a ComfyUI backend. | **No** | **Manual adapter only**, for human touch-ups. For automation, call ComfyUI directly; it is the same backend. |
| Ubisoft CHORD | Research-only, non-commercial licence. | — | **Avoid**. |
| StableMaterials, MaterialPicker | Commercial terms `unverified` / no public code found. | — | **Watch**. |

### 1.6 Patterns to adopt and to avoid

- **Adopt:**
  - **Script files over live code execution.** Every scene change is a versioned script in `build/scripts/`,
    run headless. Live MCP execution is a debugging convenience, not the pipeline.
  - **Validator as a hard first gate** (Khronos), before any multimodal judgement.
  - **Re-import the exported `.glb` for QA.** Check what ships, not the `.blend`.
  - **Licence as data,** checked at routing time.
- **Avoid:**
  - Exposing an MCP socket beyond localhost.
  - Optimisers run with defaults that strip names and extras.
  - Free-plan provider output in commercial assets.
  - Non-commercial model weights hidden inside "open" tools: nvdiffrast, Depth Anything Base, Large and Giant, BRIA RMBG, CHORD.

---

## 2. Agent roles

There are three roles, plus the orchestrator, which is the router `SKILL.md` running in the main agent
and is not a role. Separating the roles exists to stop confirmation bias. The analyst who decides
what the object is does not build it, and the builder does not grade it.

| | Reference Analyst | Builder | QA Inspector |
|---|---|---|---|
| **Responsibility** | Decide what the asset *is*: coverage audit, reference acquisition, gap resolution, dimensions, part list, material list, provenance. | Make the asset: route selection, modelling, cleanup, surfacing, sockets, export. | Decide whether it *passes*: technical checks, visual checks, the report. |
| **Out of scope** | Touching geometry; judging the build. | Changing the spec (it files a `spec_change_request` instead); grading itself. | Fixing anything; reading the Builder's reasoning or chat. |
| **Capabilities** | `read-files`, `write-workspace` (refs/, coverage.json, asset_spec.json), `network`, `web-search` | `read-files`, `write-workspace` (build/, textures/, export/), **`write-scene`** (the only role), `network` (provider adapters only) | `read-files`, `write-workspace` (qa/, renders/ only), run headless Blender **on a copy** of the `.blend` |
| **Inputs** | raw photos, user brief, `capabilities.json` | `asset_spec.json`, `refs/clean/`, previous `qa_result_*.json` | `asset_spec.json`, `export/*.glb`, `build/*.blend` (copied), `refs/clean/`, budgets, export profile |
| **Outputs** | `coverage.json`, `asset_spec.json`, `refs/clean/`, `refs/synth/` | `.blend`, `build/scripts/*.py`, `textures/`, `export/*.glb`, `spec_change_request.json` (when needed) | `renders/contact_*.png`, `qa/qa_report_*.md`, `qa/qa_result_*.json` |
| **Sub-skills** | coverage-audit, reference-ladder, asset-spec | route-select, kit-architecture, vehicle-parts, image-to-3d, blender-cleanup, material-spec*, texture-synthesis, bake-and-pack, texture-tool-adapters, sockets-hierarchy, export-profiles | qa-technical, qa-visual |

\* `material-spec` is written by the Analyst (which materials exist, and from which evidence) and
filled in by the Builder (maps, resolution). The schema gives each field one owner.

**Write discipline for the live scene.** Only the Builder holds `write-scene`. With Blender
MCP, that means only the Builder's session connects to the live Blender instance. QA always
works on a copied `.blend` in a fresh `--background` process, so it cannot alter the build,
even by accident.

**Blind QA.** The QA brief contains file paths and the spec, and nothing else. It never gets the Builder's
notes, iteration summaries or "what I changed". On a re-check, QA gets the new artifacts and
the previous `qa_result` (to confirm its own findings closed). It never gets the Builder's
argument that they closed.

**Spec disputes.** If the Builder believes the spec is wrong (for example, the dimensions are physically
impossible), it writes `spec_change_request.json` with evidence. The orchestrator routes it back to the
Analyst, and the Builder does not edit the spec itself.

---

## 3. Sub-skill catalog

Each entry becomes one file in `references/`, capped at 150 lines. The router loads only the files
for the current phase. **Hard rules** are the ones a script enforces where possible. The rest
are checklist items the role must answer in its output artifact.

### 3.1 `pipeline` (router, `SKILL.md`)
- **Purpose:** run the phase machine. It loads the right role brief and sub-skill per phase, enforces
  gates and caps, and talks to the user.
- **Phases:** `init → doctor → intake → coverage → acquire → spec → route → build → surface →
  assemble → export → qa → (fix loop) → deliver`.
- **Hard rules:**
  - A phase starts only when its input artifacts validate against their schema (`pipeline.py advance`
    refuses otherwise).
  - Each phase transition is appended to `log/run.jsonl`.
  - Caps are per asset, read from `assets/budgets/*.json` (see §5.4).
  - It never edits `asset_spec.json`, the build or QA output itself.
- **Scripts:** `pipeline.py init|doctor|status|advance|gate|report`.

### 3.2 `doctor` (capability probe)
- **Trigger:** first phase, and again on resume on another machine.
- **Capabilities:** it detects
  - the Blender binary and version;
  - GPU availability (Cycles bake speed);
  - network and web-search access;
  - which provider environment variables are *set* (names only);
  - the optional CLIs: gltf-validator, gltf-transform, `toktx`/KTX tools, Substance `sbsrender`, Krita.
- **Hard rules:**
  - It outputs `capabilities.json` with `routes: {A, B, C}` marked `available | degraded | unavailable`,
    each with a reason.
  - A local Image-to-3D model counts as available only for `usage: evaluation` unless its licence declaration allows commercial use (TRELLIS.2's nvdiffrast dependency does not; §1.2).
  - A route the plan depends on that is `unavailable` stops the run with a message naming the
    missing tool. It never silently switches route.
- **Scripts:** `pipeline.py doctor`.

### 3.3 `coverage-audit`
- **Trigger:** after intake (photos and brief received).
- **Capabilities:**
  - Load the category template from `assets/coverage-templates/`. For example, the vehicle template lists
    front, rear, left, right, top, underside, wheel close-up, interior/cockpit, and the detail shots per part.
  - Rate each template row `COVERED | PARTIAL | MISSING`, citing the photo file(s) and what is visible.
  - Estimate the scale anchors: known-size objects, doors (≈ 2.0–2.1 m), people, the vehicle's published dimensions.
- **Hard rules:**
  - Every row is rated. `PARTIAL` must say what is missing (occluded, low-res, perspective-distorted).
  - Any `MISSING` that the export needs (for example a silhouette view for a vehicle) blocks `spec` until the ladder has
    run on it.
  - At least one metric scale anchor is required. If there is none, the Analyst asks the user for one real dimension.
- **Output:** `coverage.json`.

### 3.4 `reference-ladder` (gap resolution)
- **Trigger:** each `PARTIAL`/`MISSING` row in `coverage.json`.
- **Escalation ladder:** each rung is tried in order and stops at the first that resolves the row.
  1. **Targeted search:** the exact object plus the exact view, for example "Neuschwanstein Thronsaal west wall",
     "<car model> side elevation blueprint", museum or archive photos, manufacturer drawings.
  2. **Analog search:** the same era, class or style, for example a Romanesque Revival hall of the 1880s, or another
     1960s sports coupe.
  3. **Controlled synthesis:** mirror a symmetric counterpart; generate an orthographic turnaround with a
     multi-view model; or extrapolate from rules (repeat the bay rhythm, apply the order of the
     style).
- **Hard rules:**
  - Each resolved row records its rung, source URL or method, licence/usage note, and a
    confidence of `high | medium | low`.
  - Synthesized references go to `refs/synth/`, never to `refs/clean/`.
  - Search budget: a maximum of 3 queries on rung 1 and 3 on rung 2 per row, then descend a rung.
  - Never invent a source. If rung 3 is not possible, the row stays `MISSING` with a reason and the user decides.
  - Background removal and perspective correction produce `refs/clean/` from usable photos.
- **Integrations:** web search, background removal and segmentation, a multi-view synthesis model (adapter).

### 3.5 `asset-spec`
- **Trigger:** coverage resolved.
- **Capabilities:** it writes `asset_spec.json`, the single source of truth:
  - **Overview:** `asset_id`, `category`, `route`, `export_profile`, `budget_profile`, `usage` (`commercial` or `evaluation`), `region` (the user's country, used only for licence gates).
  - **Scale:** `dimensions_m` with tolerance and `scale_anchor`.
  - **Parts:** each `parts[]` entry has `name`, `parent`, `pivot_rule`, `separable`, `motion` (axis, limits),
    `provenance`, `evidence[]` and `qa_strictness`.
  - **`materials[]`:** see `material-spec`.
  - **`sockets[]`:** `name`, `type`, `parent`, `transform_rule`.
  - **`modules[]`:** architecture only; see `kit-architecture`.
  - **`acceptance`:** per-category gate overrides, with a reason.
- **Hard rules:**
  - The spec validates against `asset_spec.schema.json`.
  - `qa_strictness` is derived, never chosen: `factual → photo-match`, `analog → style-match`,
    `synthesized → plausibility`.
  - Dimensions are in metres with an explicit tolerance.

### 3.6 `route-select`
- **Trigger:** spec complete.
- **Routing rules:** the first match wins, and the Builder writes the decision into the spec with a reason.

  | Signal | Route |
  |---|---|
  | Category `architecture`, walkable, or a modular kit | **A** (procedural/modular) |
  | Category `vehicle` | **B** for the body shell and hero parts, then rebuild separable parts with **A**-style primitives where generated part separation fails (wheels are nearly always rebuilt procedurally: cylinder plus tread, exact radius from the spec) |
  | Prop with compound curves, ornament or organic form | **B** |
  | Prop that is boxy or hard-surface with simple primitives (table, crate, shelf) | **A** |
  | Architecture with hero ornaments (chandelier, throne, statues) | **C**: A for the space, B for the ornaments, assembled through sockets |
- **Hard rules:**
  - The route must be `available` in `capabilities.json`.
  - If B is unavailable, a B-only prop becomes A, the change is logged as a quality risk, and the user is told.

### 3.7 `kit-architecture` (Route A)
- **Capabilities:**
  - Generate a modular kit on a grid. The defaults are a 0.5 m snap, a 2 m or 4 m module and a 3 m storey; the spec can override them.
  - Kit pieces: wall straight, corner (inner and outer), T, end, door, window, arch, floor, ceiling, stair,
    column, trim.
  - Then assemble the kit into a layout from the spec, using a connection map (which edge of each module joins which).
- **Hard rules:**
  - Walls have true thickness. The default is 0.3 m interior and 0.6–1.5 m historic exterior, from the spec, never a single plane.
  - Module pivots sit at a grid corner and module dimensions are exact grid multiples (checked to 1 mm).
  - Floors, walls and ceilings meet with overlapping or sealed joints, so there are no light-leak gaps (QA ray test).
  - Openings are boolean-cut, then cleaned (no n-gons with more than 4 sides on curved arches after triangulation, and no zero-area faces).
  - Generators are parameterized Python files in `build/scripts/`, so a rebuild is deterministic.
    Geometry Nodes are allowed when every node group is created by script and the result is applied before export.
- **Scripts:** `scripts/blender/kit_*.py`.

### 3.8 `vehicle-parts`
- **Capabilities:**
  - Split the generated or modelled vehicle into the spec's `parts[]`. Separable parts include
    `WHEEL_FL/FR/RL/RR`, `DOOR_L/R`, `PROP_*` for propellers, `HATCH_*`, `COCKPIT_*`, control surfaces and `STEER_*`.
  - Set each pivot, from geometry: the wheel centre on the axle line, the door hinge line, the propeller hub, and the
    control-surface hinge.
- **Hard rules:**
  - Each separable part is its own mesh object, parented under the root, with its origin at its pivot and no
    transform other than its placement.
  - The rotation axis of each moving part is aligned to a local axis named in the spec.
  - Closing the part must not leave a hole. The body behind a door or hatch is capped (the cavity has interior faces).
  - The wheel radius matches the spec within 1%.
  - A test rotation (wheels 360°, doors to their limit) shows no intersection beyond the tolerance (QA check).

### 3.9 `image-to-3d` (Route B adapter contract)
- **Capabilities:**
  - Submit clean reference image(s) to the configured provider and poll for the result.
  - Download the mesh and textures to `build/import/`, and record the provider, model version, parameters and job id in the
    spec.
- **Adapter interface:** `submit(images, options) → job_id`, `status(job_id)`,
  `fetch(job_id, dest) → files`, `capabilities() → {multi_view, pbr, quad, part_seg, max_faces}`.
- **Hard rules:**
  - Keys come from the environment only.
  - The adapter's `licence` declaration (§1.2) must allow the spec's `usage` (`commercial` or `evaluation`) and the user's region; otherwise the adapter refuses to submit.
  - Free-plan output is never used for `usage: commercial` with providers whose free plan keeps output ownership (Tripo, Meshy).
  - Input images are the matted `refs/clean/` (or `refs/synth/` turnarounds, marked as such).
  - The provider's licence and output-ownership note is copied into the spec.
  - A maximum of 2 regenerations per asset. Then fall back to Route A, or ask the user.
- **Providers:** see §1.

### 3.10 `blender-cleanup` (after Route B import)
- **Steps, in order:**
  1. Import.
  2. Set axes to the profile.
  3. Scale to `dimensions_m`, from the bounding box against the spec.
  4. Apply the transforms.
  5. Merge by distance.
  6. Recalculate normals outward.
  7. Remove loose and degenerate geometry.
  8. Fill non-manifold holes where the spec says the part is closed.
  9. Decimate or retopologize to budget (quadric decimate with UV seams preserved, or remesh then bake).
  10. Separate parts (hand off to `vehicle-parts`).
  11. Make the UVs (keep the provider's UVs if they pass; otherwise Smart UV, then the packing check).
  12. Make the lightmap UV2 where the profile asks for it.
- **Hard rules:**
  - Each step is a function in `cleanup_import.py`, which records before and after stats (tris, non-manifold edge
    count, bbox) to the log.
  - No step may change the bbox by more than the spec tolerance, except step 3.
- **Script:** `scripts/blender/cleanup_import.py`.

### 3.11 `material-spec`
- **Capabilities:** each `materials[]` entry has:
  - `name` (prefixed `M_`);
  - `parts[]`;
  - `surface_type` (`unique` (UV-unique hero), `tiling` (repeating, world-scale), `trim` (trim-sheet strip) or `decal`);
  - `texel_density_px_per_m`;
  - `maps_required` (`base_color`, `orm`, `normal`, plus optional `emissive`, `height`, `alpha`);
  - `extensions` (for example clearcoat for car paint, transmission for glass, emissive strength for lamps);
  - `resolution`;
  - `provenance` per map;
  - `evidence[]` (which photo region shows the material).
- **Hard rules:**
  - Default texel density per profile: hero props 1024 px/m, architecture 512 px/m, distant parts 256 px/m. These are *project choices*; no engine documentation states a default. Override per project.
  - Material slot count per mesh is at most the budget. The default of 8 is a project heuristic for draw-call cost; no engine states a slot limit.
  - Glass, emissive and car paint must declare their glTF extension, or a documented fallback for profiles
    without it.

### 3.12 `texture-synthesis`
- **Capability ladder:** the Builder picks the first that fits the `surface_type`.
  1. **Use the provider texture** (Route B), then check that it passes the map checks (§5.3) and repair it if not.
  2. **Photo to PBR** (default tools: ComfyUI de-lighting and inpainting workflows, or a provider's `delight` retexture; Blender for rectifying and baking):
     - crop the material region from `refs/clean/`;
     - rectify perspective;
     - **de-light** it (remove the baked-in shadows and highlights);
     - make it tileable when the type is `tiling`;
     - derive the normal map from height or a learned estimate;
     - estimate roughness and metallic;
     - build AO from geometry, not from the photo.
  3. **Procedural material:** a Blender node material or a Material Maker graph (both headless), or an `.sbsar` through `sbsrender` where licensed, or MaterialCraft (experimental), parameterized from the
     photo's colour samples, then baked to maps.
  4. **Projection painting** for unique hero props (Blender projection bake by default; TextureCraft through its headless MCP as the experimental adapter): project the cleaned photos onto the UV layout from the matching
     camera, then fill the unseen regions from rung 2 or 3 and mark them `synthesized`.
  5. **Trim sheets** for architecture: one texture holds horizontal strips (mouldings, cornices, skirting), and the
     kit UVs map onto the strips.
- **Hard rules:**
  - Albedo is de-lit (QA checks the shading variance).
  - Data maps are linear and colour maps sRGB.
  - Metallic is near-binary.
  - Tiling materials are seamless at a 3×3 repeat.
  - Every map records the rung and tool that produced it.

### 3.13 `bake-and-pack`
- **Capabilities:**
  - Bake from high to low poly with Cycles in background mode: normal, AO, curvature, and base colour from the high-poly
    vertex colour or projection.
  - Pack ORM (R = AO, G = roughness, B = metallic, as glTF reads G and B).
  - Convert the normal-map convention to the export profile.
  - Resize to powers of two, generate mips, and optionally encode KTX2/BasisU (UASTC for normal and ORM, ETC1S for
    colour where size matters).
- **Hard rules:**
  - The bake cage or extrusion is set explicitly, never the default 0.
  - Normal-map green-channel convention is OpenGL (Y+) for glTF. The profile flips it only for engines that import
    without converting.
  - Maximum texture size is per budget. The default is 2048 for props, a project choice. The hard cap is 4096, because Godot notes that mobile and web usually cannot display larger textures; raising it needs a profile that allows it (Unreal supports 8192).
  - Sizes are powers of two. glTF and Godot recommend but do not require this; it is kept because mips and block compression depend on it in practice.
- **Script:** `scripts/blender/bake_maps.py`. KTX encoding runs through the optional `toktx`/`gltf-transform` adapter.

### 3.14 `texture-tool-adapters`
- **Purpose:** a uniform interface (`capabilities()`, `run(task, inputs, outputs)`) over external texturing tools.
  Each tool declares which of the five capability classes it covers (photo-to-PBR, tiling, projection or painting,
  bake, pack) and whether it can run headless.
- **Hard rules:**
  - The default path uses only headless adapters.
  - A GUI-only tool is a `manual` adapter. The pipeline writes a task card (inputs, required outputs, file names),
    pauses, and resumes once the outputs exist and validate.
  - Licence notes per tool are recorded in the spec.
- **Tools:** see §1.5.

### 3.15 `sockets-hierarchy`
- **Capabilities:** create Empty nodes for the spec's `sockets[]` with strict names, and build the object hierarchy.
- **Naming grammar:** `^(LIGHT|PROP|WHEEL|SOCKET|DOOR|SPAWN|COL|LOD)_[A-Z0-9]+(_[A-Z0-9]+)*$`.
  - `LIGHT_*`: light attachment points. The Empty's −Z axis is the aim direction; custom properties `light_type`,
    `intensity_cd`, `color_k`, `range_m` are exported as glTF node `extras`, plus `KHR_lights_punctual` where the
    profile allows.
  - `PROP_*`: spawn point for a prop or ornament, with the custom property `asset_ref`.
  - `SOCKET_*`: a generic attachment point.
  - `COL_*`: collision proxies (convex, at most 8 per prop). A profile may rename the prefix
    (`UCX_` for Unreal).
- **Hard rules:**
  - Every socket in the spec exists, and none exists outside it.
  - Sockets are Empties with unit scale.
  - Names are unique.
  - Root object is `<asset_id>`, at the origin, with an identity transform.

### 3.16 `export-profiles`
- **Capabilities:** export glTF 2.0 `.glb` per profile JSON:
  - forward and up axes;
  - unit scale (always 1 unit = 1 m, the profile only states the engine's import factor);
  - pivot rule (props and vehicles at bottom-centre, modules at the grid corner);
  - the allowed extensions;
  - normal-map convention;
  - naming prefixes (`SM_`, `UCX_`, LOD suffix);
  - whether lightmap UV2 is required;
  - optional FBX/USD export.
- **Hard rules:**
  - Export from a script (`export_gltf.py --profile <name>`), never through the GUI.
  - Custom properties are exported as extras: the exporter writes them only with `export_extras=True`, so the script sets it explicitly. `KHR_lights_punctual` is likewise opt-in.
  - The sidecar `<asset_id>.sockets.json` is always written next to the `.glb`, because Unreal's handling of extras is `unverified` and glTFast needs an add-on to read them (§1.3).
  - Post-export optimisation (gltfpack, glTF Transform) always runs with names and extras kept (`gltfpack -kn -km -ke`); QA checks T15–T17 run on the optimised file.
  - Extensions the target engine does not support get the profile's fallback, for example `KHR_materials_emissive_strength` for glTFast, and transmission, whose real-time support the exporter docs call "not yet widespread".
  - The `.glb` passes the Khronos validator with 0 errors before QA is even invoked.

### 3.17 `qa-technical` and 3.18 `qa-visual`
Specified fully in §5. QA writes `qa_result_<n>.json`, which is machine-readable (one record per check:
`id`, `status`, `measured`, `threshold`, `severity`, `objects[]`), and `qa_report_<n>.md`, a readable
version with the contact sheet embedded.

### 3.19 `fix-loop` (loaded by the router on a failed gate)
- **Capabilities:**
  - Turn failed checks into a fix list for the Builder, in order: blockers first, then a single geometry family per iteration.
  - Track iterations per gate.
- **Hard rules:** see §5.4.

**Count:** 19 sub-skill files including the router, of which the MVP (phases 0–1) needs 8: pipeline, doctor, asset-spec, export-profiles, image-to-3d, blender-cleanup, qa-technical and fix-loop (§6).

---

## 4. End-to-end workflow and routing

### 4.1 Shared spine

```
 photos + brief
      │
 [init] workspace ─► [doctor] capabilities.json
      │
 [intake]  Analyst: copy to refs/raw, background-remove → refs/clean
      │
 [coverage] Analyst: coverage.json (COVERED / PARTIAL / MISSING per template row)
      │
 [acquire] Analyst: reference ladder per gap → refs/clean, refs/synth, provenance
      │        └─ unresolved blocking gap ─► ask user
 [spec]   Analyst: asset_spec.json (parts, dims, materials, sockets, provenance) ─► schema gate
      │
 [route]  Builder: A | B | C  (checked against capabilities.json)
      │
 [build]  A: kit scripts      B: image-to-3d → blender-cleanup      C: A + B per part
      │
 [surface] Builder: material-spec → texture-synthesis → bake-and-pack
      │
 [assemble] Builder: hierarchy, sockets, LODs, collision
      │
 [export] Builder: export_gltf --profile X ─► Khronos validator gate (0 errors)
      │
 [qa]     QA (blind): qa_technical.py + contact sheet + visual compare → qa_result_n.json
      │        ├─ pass ─► [deliver] .glb + qa_report + asset_spec (+ .blend)
      │        └─ fail ─► [fix-loop] ─► back to build/surface/assemble (capped, §5.4)
```

### 4.2 Branch 1: walkable castle hall with lighting and ornaments (Route C)

1. **Coverage template, architecture:**
   - plan view or floor plan;
   - each wall elevation;
   - ceiling;
   - floor;
   - openings (doors, windows);
   - the column/arch system;
   - ornament close-ups;
   - light fixtures;
   - one scale anchor (a door height or a person).
2. **Ladder:** a public interior like a castle hall usually has floor plans and published dimensions online (rung 1). The
   hidden walls take analog references from the same architect or style (rung 2). The rhythm of bays is
   extrapolated (rung 3, `synthesized`).
3. **Spec:**
   - `modules[]` (grid, wall thickness, storey height, arch profile);
   - a `layout` (cells and connection map);
   - `ornaments[]`, each with its own sub-spec and route B;
   - `sockets[]`: `LIGHT_CHANDELIER_01..n`, `LIGHT_SCONCE_*`, `PROP_THRONE`, `SPAWN_PLAYER`.
4. **Build A:**
   - generate the kit;
   - assemble the layout;
   - seal the joints;
   - cut the openings;
   - add a collision proxy per module;
   - make the lightmap UV2.
5. **Build B (each ornament):**
   - generate the chandelier from a cleaned photo;
   - clean it up;
   - decimate it to the ornament budget;
   - put its pivot at the hanging point (top-centre), not bottom-centre (the spec overrides per part);
   - export it as a separate `.glb`.
6. **Assemble C:**
   - instance the ornaments at their `PROP_*` sockets, or keep sockets only and ship the ornaments separately (profile option
     `ornaments: embed | reference`);
   - put `LIGHT_*` sockets on the fixtures.
7. **Surface:** trim sheet for mouldings; tiling stone, plaster and wood at 512 px/m; unique textures only on ornaments.
8. **QA:**
   - light-leak ray test;
   - watertight shell;
   - wall thickness at least the spec minimum;
   - grid snap;
   - walkable floor continuity (a capsule of 0.4 m radius and 1.8 m height can reach every `SPAWN`/door cell);
   - socket list equals the spec;
   - visual comparison per factual elevation.

### 4.3 Branch 2: vehicle with separable moving parts (Route B, plus A for parts)

1. **Coverage template, vehicle:**
   - front, rear, left, right, top, three-quarter views;
   - wheel/rim close-up;
   - interior/cockpit;
   - underside (often `MISSING`);
   - lights;
   - door shut lines;
   - published dimensions (wheelbase, length, width, height, track).
2. **Ladder:**
   - manufacturer dimensions or blueprints (rung 1);
   - the underside and interior from the same platform or class (rung 2);
   - mirror the opposite side (rung 3, `synthesized`, only for a symmetric body).
3. **Spec:**
   - `parts[]`: body, `WHEEL_FL/FR/RL/RR`, `DOOR_L/R`, `STEER_WHEEL`, or for an aircraft `PROP_HUB`,
     `AILERON_L/R`, `ELEVATOR`, `RUDDER`, `GEAR_*`, `CANOPY`;
   - each with a pivot rule and motion axis and limits;
   - dimensions with a 1% tolerance on wheelbase and track.
4. **Build:**
   - generate the body shell (B);
   - clean it up and scale it to the published length;
   - rebuild the wheels procedurally at the exact radius and width (A);
   - cut the doors along the shut lines, cap the cavities and set the hinge pivots;
   - for an aircraft, rebuild the propeller as a procedural blade array and split the control surfaces at the hinge lines.
5. **Surface:**
   - car paint uses `KHR_materials_clearcoat`, with a fallback of roughness only;
   - glass uses `KHR_materials_transmission`, with a fallback of alpha blend and the `glass` tag;
   - tyre and rubber are tiling;
   - badges are decals.
6. **QA:**
   - pivots at the computed hinge or axle within 5 mm;
   - test rotations free of intersection;
   - wheel radius within 1%;
   - wheelbase within 1%;
   - every separable part a separate node with a clean transform;
   - visual comparison per factual view;
   - the silhouette IoU threshold (§5.2).

### 4.4 Branch 3: standalone prop from a single user photo (Route B, MVP path)

1. **Coverage template, prop:**
   - front, back, sides, top, bottom, material close-up and scale anchor;
   - one photo typically gives one `COVERED` row and the rest `MISSING`.
2. **Ladder:**
   - a reverse or targeted search for the same product (rung 1);
   - otherwise a similar product (rung 2);
   - otherwise a multi-view synthesis turnaround (rung 3), marking all unseen sides `synthesized` and therefore
     plausibility-checked only.
3. **Scale:** ask the user for one dimension if no anchor exists. A prop at the wrong scale is a blocker.
4. **Build:** generate the mesh with B, clean it up, set the pivot at bottom-centre and decimate it to the prop budget.
5. **Surface:** keep the provider texture if it passes the map checks, otherwise use projection painting from the one photo,
   with the unseen regions filled and marked `synthesized`.
6. **QA:**
   - a strict comparison against the user's photo from the matched camera only;
   - plausibility and consistency on the other views;
   - the full technical gate.

---

## 5. Automated QA gate specification

All technical checks run in `scripts/blender/qa_technical.py` (headless, on a copied `.blend`, plus the
re-imported `.glb`). The re-import matters, because it tests what the engine will see, not what Blender holds.
Thresholds are defaults in `assets/budgets/*.json`, and the spec's `acceptance` block can override them with a reason.
**Severity:** a `B` (blocker) fails the gate; a `W` (warning) is reported and does not block.

### 5.1 Technical checks (scriptable in `bpy`)

**All categories**

| ID | Check | Method | Threshold | Sev |
|---|---|---|---|---|
| T01 | glTF validity | Khronos glTF-Validator on the `.glb` | 0 errors; warnings listed | B |
| T02 | Unit scale | bbox of the re-imported asset against `dimensions_m` | within spec tolerance (default ±2%) | B |
| T03 | Applied transforms | each mesh object: rotation 0, scale 1 (unless a moving part placement) | exact (1e-5) | B |
| T04 | Axes | profile's up and forward against the root orientation; "up" is the bbox axis that matches the spec height | match | B |
| T05 | Pivot | root origin against the pivot rule (bottom-centre, grid corner or hanging point) | ≤ 5 mm | B |
| T06 | Normals | consistent winding (`bmesh` edge-face check); outward fraction from ray casts out of the bbox centre for closed parts | 0 flipped faces on closed parts | B |
| T07 | Degenerate geometry | zero-area faces, zero-length edges, loose vertices | 0 | B |
| T08 | Manifold | non-manifold edge count on parts the spec marks `closed` | 0 | B |
| T09 | UV presence and bounds | every rendered mesh has UV0, and its islands lie inside [0,1] unless the material is `tiling` | 100% | B |
| T10 | UV overlap | rasterize UV0 islands at 1024² and count overlapping texels (mirrored or stacked islands allowed only where tagged) | ≤ 0.5% of texels | B |
| T11 | Texel density | px/m² per face against `texel_density_px_per_m` | 90% of area within ±25%, no face below 50% | W (B on hero) |
| T12 | Triangle budget and LODs | tri count per LOD against the budget; LOD count | ≤ budget (LOD0); each LOD ≤ 50% of the one before (Unreal's preset `LODPercentTriangles=50`); ≤ 8 LODs (Unity's limit). Switch distances are left to the engine's screen-size logic, never written as fixed distances | B |
| T13 | Material slots | slots per mesh, unused slots | ≤ budget (default 8, a project heuristic), 0 unused, names `M_*` | B |
| T14 | PBR completeness | each material has base colour plus metallic-roughness; maps the spec requires are present | 100% | B |
| T15 | Hierarchy and naming | single root `<asset_id>`; every name matches the grammar; no `Cube.001`, `Material.002` | 0 violations | B |
| T16 | Sockets | set of socket names in `.glb` equals the spec's `sockets[]`; Empties have unit scale; `extras` present | exact | B |
| T17 | Extras round-trip | custom properties survive export then re-import | 100% | B |
| T18 | Texture size | power of two, ≤ budget max | 100% | B |

**Architecture (in addition)**

| ID | Check | Method | Threshold | Sev |
|---|---|---|---|---|
| A01 | Watertight shell | per room volume: union of wall, floor and ceiling is closed; non-manifold edges after merge-by-distance(1 mm) | 0 | B |
| A02 | Light-leak ray test | from N = 2,000 sample points inside each room, cast rays on a uniform sphere; a ray must hit geometry within the room's bbox × 1.1 unless it passes through a declared opening | 0 leaking rays outside openings | B |
| A03 | Wall thickness | ray from each wall face along −normal to the opposite face | ≥ spec minimum (default 0.2 m) at 100% of samples | B |
| A04 | Grid snap | module bbox extents and origins against grid multiples | ≤ 1 mm | B |
| A05 | Module seam | adjacent modules: boundary vertices coincide | ≤ 1 mm, no T-junction gaps > 1 mm | B |
| A06 | Walkability | voxelize floor (0.1 m), flood-fill a 0.4 m radius, 1.8 m tall capsule from `SPAWN_*`; every door cell reachable, step ≤ 0.35 m, slope ≤ 45° | 100% reachable | B |
| A07 | Lightmap UV2 | present where the profile requires it; no overlap; island padding ≥ 4 px at a 1024² lightmap (Unity's Pack Margin default); for Unreal, UVs generated with Min Lightmap Resolution equal to the target resolution, in UV channel 1 | 0 overlap | B |
| A08 | Collision | a `COL_*` proxy per walkable module; proxies convex or box | 100% | W |

**Vehicle (in addition)**

| ID | Check | Method | Threshold | Sev |
|---|---|---|---|---|
| V01 | Separable parts | each spec part with `separable: true` is its own object under the root | 100% | B |
| V02 | Pivot placement | wheel pivot on the computed axle (centre of the wheel's bounding cylinder); hinge pivot on the spec hinge line | ≤ 5 mm | B |
| V03 | Motion axis | part's rotation axis against the local axis named in the spec | ≤ 1° | B |
| V04 | Motion clearance | sweep each moving part through its limits in 10 steps; BVH-overlap against the body | penetration ≤ 2 mm | B |
| V05 | Key dimensions | wheelbase, track, length, height, wheel radius against the spec | ≤ 1% | B |
| V06 | Cavity caps | after removing each door or hatch, the body has no open boundary loop into the void | 0 open loops | B |
| V07 | Symmetry | for a symmetric body, mirror-distance between halves (Hausdorff, sampled) | ≤ 1% of width | W |

**Prop (in addition)**

| ID | Check | Method | Threshold | Sev |
|---|---|---|---|---|
| P01 | Rests on ground | min Z = 0 at the pivot; the object is stable (centre of mass projection inside the convex hull of its contact points) | ≤ 1 mm; stable | B |
| P02 | Collision proxy | `COL_*` present, convex hulls ≤ 8 | present | W |

### 5.2 Visual checks (multimodal, render against reference)

**Contact sheet protocol** (`render_contact_sheet.py`):
- Fixed rig per category:
  - props and vehicles: 8 orbit views at 30° elevation, plus top, bottom, front, side orthographic;
  - architecture: an orthographic elevation per wall, plus 4 interior eye-height (1.7 m) views per room.
- Neutral studio HDRI, plus one flat-albedo pass and one normals pass.
- **Matched-camera pass:** for each factual reference photo, solve or approximate its camera (focal length from
  EXIF or the vanishing points; the pose fitted from the silhouette), then render the same view at the same aspect.

| ID | Check | Method | Threshold | Sev |
|---|---|---|---|---|
| X01 | Silhouette match (factual parts) | IoU of the matted reference mask against the rendered mask in the matched camera | ≥ 0.90 (props), ≥ 0.85 (vehicles); architecture uses an edge-map comparison instead | B |
| X02 | Proportion match | key-point ratios (width/height, wheel-to-body, bay rhythm) measured on both images | ≤ 3% | B |
| X03 | Colour and material match | ΔE2000 between mean albedo of corresponding regions (flat-albedo render against the de-lit reference crop) | median ΔE ≤ 10 | W |
| X04 | Multimodal judge, factual | vision model gets the pair images and a rubric (shape, proportion, features present, features invented), scoring each 0–3 and listing each defect with its location | every item ≥ 2; no "feature missing" on a factual part | B |
| X05 | Multimodal judge, synthesized | same model, style consistency and plausibility only, no photo match | every item ≥ 2 | W |
| X06 | Shading sanity | normals pass and studio render: no black faces, no faceting on parts marked smooth, no z-fighting flicker (two renders with jittered camera give an identical diff) | judge plus pixel diff | B |

**Judge discipline:**
- The visual judge gets images and the rubric only, not the spec reasoning or the Builder's notes.
- The judge runs twice with the image order swapped. Disagreeing scores mean the item counts as the lower score.
- A visual blocker that fails 2 iterations in a row with the technical checks green goes to a human, because the
  judge is the most likely failure point (§5.4).

### 5.3 Texture and material checks

| ID | Check | Method | Threshold | Sev |
|---|---|---|---|---|
| M01 | Map completeness | `maps_required` against the files bound in the material | 100% | B |
| M02 | Colour space | base colour and emissive in sRGB; ORM, normal and height linear (Blender colour-space tag plus the glTF usage) | 100% | B |
| M03 | Albedo range | dielectric base colour in sRGB 30 (tolerant) or 50 (strict) to 240; where metallic = 1, base colour 180–255 sRGB (Adobe PBR Guide) | ≥ 98% of texels | W |
| M04 | De-lighting | low-frequency luminance variance of the albedo (blur σ = 5% of width) against its mean | coefficient of variation ≤ 0.15 on tiling materials | W (B on tiling) |
| M05 | Metallic near-binary | fraction of metallic texels in (0.1, 0.9) | ≤ 5% (except tagged wear masks) | W |
| M06 | Roughness not flat | roughness channel std-dev | > 0.02, unless the spec declares a uniform material | W |
| M07 | Normal convention | sample a known bump on a test sphere bake: the green channel's sign against the profile | match | B |
| M08 | Normal validity | decoded vector length 1 ± 0.05; z ≥ 0 | ≥ 99% of texels | B |
| M09 | Tiling seams | render a 3×3 repeat; edge-difference along the seams against the interior | seam gradient ≤ 1.5 × interior | B on `tiling` |
| M10 | Extensions | clearcoat, transmission and emissive-strength present where the spec declares them, or the profile fallback applied | 100% | B |

### 5.4 Bounded loops and escalation

| Loop | Cap | On exhaustion |
|---|---|---|
| Reference ladder, per gap | 3 + 3 searches, 1 synthesis attempt | row stays `MISSING`; ask the user |
| Image-to-3D regeneration | 2 per asset | switch to Route A for that part, or ask the user |
| Fix loop, per gate (technical) | 3 iterations | stop; hand failing `qa_result` and logs to the user (or an advisor role, if the runtime has one) |
| Same check failing 3 iterations in a row with different fixes | stop immediately | escalate as above; do not try a 4th approach |
| Visual blocker, technical green | 2 iterations | human review of the contact sheet; the human's verdict is logged |
| Whole asset | 8 total build iterations | deliver as `FAILED` with the report; never as passed |

**Fix-loop rules:**
- Each iteration fixes blockers only, one family at a time (geometry, then UV, then materials, then visual), and reruns the full
  technical gate.
- A fix that turns a previously passing check into a failure is reverted automatically: the champion and
  challenger `.blend` are kept, and the best passing state wins.
- A threshold changes only through the spec's `acceptance` block, written by the Analyst with a reason and approved by the user.
  Neither the Builder nor QA may relax one.

---

## 6. Implementation roadmap

Each phase ends with a demo asset that passes its gate. Phase 1 is the core loop. Everything after it adds a capability
that the loop already has a place for.

| Phase | Adds | Sub-skills | Exit criterion |
|---|---|---|---|
| **0. Skeleton** (≈ 1–2 days) | Directory, router, `pipeline.py init/doctor/status/advance`, schemas, one export profile (`gltf-default`), workspace layout | pipeline, doctor, asset-spec (minimal), export-profiles | `doctor` reports correctly on two machines; an empty cube asset runs init → export → validator |
| **1. MVP: prop, Route B, technical gate** | One image-to-3D adapter (Tripo: it has a CLI, quad output, segmentation and PBR; a paid plan is needed for commercial output), blender-cleanup, provider textures kept as is, `qa_technical.py` (T01–T18, P01–P02), contact sheet rendered for **manual** visual review | image-to-3d, blender-cleanup, qa-technical, fix-loop | 3 different single-photo props pass the technical gate with ≤ 3 fix iterations; contact sheets reviewed by a human |
| **2. Reference analyst** | Coverage templates, the ladder with web search, background removal, provenance in the spec, the role split (blind QA) | coverage-audit, reference-ladder, asset-spec (full) | same 3 props, now with coverage and provenance; a deliberately missing view is resolved or escalated correctly |
| **3. Surfacing** | material-spec, headless photo-to-PBR (ComfyUI), Material Maker tileables, Cycles bake, ORM packing, KTX2 (glTF Transform or gltfpack), checks M01–M10. **ArtCraft parity trial:** run TextureCraft (bake, projection painting) and MaterialCraft (tileables) on the same assets as the default tools, and score both against M01–M10 and X03. Each task is promoted to the default if ArtCraft passes all blockers and is no worse on every warning across 3 assets | material-spec, texture-synthesis, bake-and-pack | a prop with its texture rebuilt from photo passes M01–M10; a tiling material passes M09 |
| **4. Automated visual gate** | Matched-camera solve, X01–X06, judge discipline | qa-visual | judge verdicts agree with a human on ≥ 80% of 20 labelled pairs, before the judge may block |
| **5. Route A: architecture** | Kit generators, connection map, A01–A08, trim sheets, lightmap UV2, `LIGHT_*` and `PROP_*` sockets | kit-architecture, sockets-hierarchy | a 3-room hall passes the light-leak and walkability checks |
| **6. Vehicles** | Part separation, pivot solving, motion sweep, V01–V07, clearcoat and transmission | vehicle-parts | a car and a propeller aircraft pass with moving parts verified |
| **7. Route C and adapters** | Hybrid assembly, ornament sub-assets, more providers (Meshy, Rodin, a local model once its licence is cleared), ArtCraft PhotoCraft for the de-lighting and photo clean-up steps, and any ArtCraft task that failed its phase-3 parity trial, re-tested on the current version, Substance `sbsrender` (licence-gated), Krita/Painter/Sampler as manual task cards, Blender MCP transport, engine profiles (Unreal, Unity, Godot) | route-select (full), texture-tool-adapters | the castle hall with chandeliers is delivered for two engine profiles |

**Why this order:**
- The riskiest assumption is that a generated mesh can be cleaned to budget automatically, so it is tested first
  (phase 1), on the smallest asset type.
- The visual gate is automated only after it has been calibrated against human verdicts (phase 4).
- Architecture comes before vehicles, because Route A is deterministic and its checks are the strictest.
- Vehicles combine both routes and need the most mature cleanup.
