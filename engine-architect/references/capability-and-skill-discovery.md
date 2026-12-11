# Capability and skill discovery

Content (meshes, rigs, textures, materials, sprites, sounds, terrain, BRDF reference math) is requested
by **capability role**, never by tool. Discovery binds each role to whatever this machine and session
offer and writes `.engine/content-providers.json` (`assets/schemas/content-providers.schema.json`). No
provider is hardcoded in this skill, in the profile or in a milestone; only roles are.

Roles: `mesh_3d, skeletal_anim_3d, texture_paint_3d, material_pbr, sprite_2d, audio_sfx, terrain_world,
pbr_math`.

## 1. Protocol

```
python3 scripts/architect_ctl.py discover-providers --root . \
    [--skills-dir <dir-with-skills>] [--skills-dir <another>] \
    --mcp-manifest .engine/mcp-tools.json \
    --cli-candidates .engine/cli-candidates.json
```

1. **Sibling skills.** Every `*/SKILL.md` under each `--skills-dir`; without the flag the CLI scans the
   directory holding this skill, `~/.claude/skills`, `<root>/.claude/skills` and `<root>/.agents/skills`.
   The frontmatter `name` + `description` are classified by §2. engine-architect and engine-builder
   themselves are skipped. `kind: sibling_skill`, `locator` = the skill directory.
2. **MCP tools.** The CLI cannot see your session's tools, so you write the manifest first: take the
   MCP tools live in this session right now and write `.engine/mcp-tools.json` as a JSON list of
   `{server, tool, description, input_schema}`, copied from the live tool list, never from memory. Tool
   name + description are classified. `kind: mcp_tool`, `locator` = `mcp:<server>/<tool>`.
3. **CLIs.** Write candidate executables you have reason to suspect (seen on `PATH`, named by the user)
   as a JSON list of names or paths. The CLI resolves each, runs `<exe> --help` (5 s timeout) and
   classifies name + help text; unresolvable candidates are dropped. `kind: cli`, `locator` = resolved
   path.
4. **Host agent roles.** Host roles (from `.engine/host-conventions.json`) whose `tools` include
   `Write` are classified by description. `kind: agent_role`, `locator` = the role file; engine-builder
   delegates to it as a subagent of that name.
5. **Procedural fallback.** Appended last to every role, always: `kind: procedural_fallback`,
   `locator` = `tools/asset-pipeline/procedural_assets.py` (`pbr_math`: `builtin:reference-formulas`).
6. `validate --root .` checks the schema and that every role ends in `procedural_fallback`.

Re-run discovery at the start of every architect session; providers come and go with the session.

Example manifest entry (generic names; yours come from the live list):

```json
[
  {
    "server": "content-server",
    "tool": "export_mesh",
    "description": "Export the active 3D model as glTF binary (.glb) with MikkTSpace tangents",
    "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
  }
]
```

## 2. Capability keywords

A text qualifies for a role with **one strong** keyword or **two distinct weak** ones.

| role | strong | weak | `formats_out` |
| --- | --- | --- | --- |
| `mesh_3d` | mesh, 3d model, low-poly, polygon model | gltf, glb, modeling, prop | `glb`, `gltf` |
| `skeletal_anim_3d` | rig, rigging, skeletal, skinning, keyframe animation | animation, pose | `glb`, `gltf` |
| `texture_paint_3d` | texture painting, hand-painted, uv unwrap | texture, paint, uv | `png`, `exr` |
| `material_pbr` | openpbr, materialx, mtlx, pbr material, material graph | material, shader | `openpbr_json`, `mtlx` |
| `sprite_2d` | sprite, pixel art, tileset, tilemap, 2d art | tile, 2d | `png`, `atlas_json` |
| `audio_sfx` | sfx, foley, sound effect, sound design | audio, sound, wav | `wav` |
| `terrain_world` | terrain, heightfield, heightmap, erosion | water, landscape | `heightfield_exr`, `exr` |
| `pbr_math` | brdf, microfacet, bsdf | physically based, fresnel | `reference_formula` |

A provider may bind to several roles. A keyword inside a negation ("does not export meshes") still
matches: read each binding's `evidence` (strong and weak words listed) before trusting it.

## 3. Priorities

| kind | priority | why |
| --- | --- | --- |
| `sibling_skill` | 80 | carries its own procedure and conventions |
| `mcp_tool` | 70 | structured input schema, callable now |
| `cli` | 60 | callable, but contract inferred from help text |
| `agent_role` | 50 | host-provided; below tools, above fallback |
| `procedural_fallback` | 0 | always present, always last |

Ties within a kind: more strong hits, then more total hits, then `provider_id` ascending. `verified` starts `false`
and becomes `true` once that provider's output passed the lint round-trip (§5); `evidence` then names the
brief id.

## 4. Asset Request Brief

engine-builder's `brief` command writes `.engine/briefs/AB-NNNN.json`
(`assets/schemas/asset-request-brief.schema.json`), handed to the bound provider:

| field | content |
| --- | --- |
| `schema_version`, `brief_id` | `1`, `AB-` + 4 digits |
| `milestone`, `role`, `provider_id` | which milestone needs it, which role, which binding answered |
| `target_path` | `assets/raw/<path>`: the only file the provider may write under `assets/raw/` (a PNG also writes its `<file>.png.meta.json` sidecar); the suffix matches `format`: `*.openpbr.json`, `*.atlas.json`, reference formulas `.md`/`.txt`/`*.formula.json` |
| `format` | `glb`, `gltf`, `mtlx`, `openpbr_json`, `png`, `exr`, `wav`, `ttf`, `otf`, `atlas_json`, `heightfield_exr` or `reference_formula` |
| `source_project_dir` | optional `art_source/<dir>` for tool-native files the runtime never reads |
| `conventions` | `up_axis +Y`, `forward_axis` (the engine's runtime forward; providers always export glTF +Z front and the cook bakes `R_y(π)` when it is `-Z`), `handedness right`, `unit_meters 1.0`, `normal_map_y` (`+Y_opengl` canonical), `tangent_space mikktspace` |
| `color_spaces` | per texture slot `srgb` or `linear` (albedo sRGB; normal, roughness, metallic, AO linear) |
| `budgets` | `max_triangles`, `max_bones`, `max_influences` (4 default), `texel_density_px_per_m`, `resolution`, `sample_rate_hz`, `channels`, `duration_s` |
| `acceptance` | human-readable checks the lint and the milestone test assert |
| `lint_cmd` | the exact command that judges the output |
| `notes` | free text |

## 5. Lint round-trip

1. Provider writes `target_path` (and optionally `art_source/<dir>`), nothing else.
2. Run `lint_cmd` (normally `python3 tools/validators/asset_lint.py assets/raw build/procedural --json`).
3. 0 errors ⇒ accept, mark the binding `verified`, cook from `assets/raw/`.
4. Errors ⇒ send the JSON error list back to the same provider as a re-export request. At most **3
   re-export rounds**.
5. Still failing ⇒ discard the file, regenerate through `procedural_fallback`, log the provider failure
   in `.engine/progress.md`. The milestone continues; content quality never blocks engine correctness.

## 6. Rules

- Never name a content tool in an ADR, milestone, brief or test. Roles only.
- Never let a provider write outside `target_path` / `art_source/`; the runtime reads `assets/cooked/` only.
- Missing provider is not an error: `procedural_fallback` exists so every gate can run headless.
