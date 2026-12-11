# Reference architecture catalog: prune, don't research

`assets/catalog/engine-reference-architecture.json` is the complete engine skeleton (6 axes, 36
modules); `assets/catalog/catalog.schema.json` fixes its shape and rule semantics. The architect
**evaluates and crosses off**; it does not research again what the catalog has verified. The skill's
copy is **read-only at runtime**. `architect_ctl.py` does not read the catalog: pruning and
reconciliation (§4) are the architect's own step after `init`.

## 1. Axes, modules, rules

- **Axes** (`determinism`, `world_scale`, `xr_mode`, `net_model`, `dimensionality`, `scale_tier`) reshape
  the architecture. Each value lists `forces_modules`, `excludes_modules`, `requires`, `adds_gates`,
  `constraints` (copied verbatim into ADR Context).
- **`net_model`** (`none | rollback_p2p | lockstep | server_authoritative | distributed`) is derived:
  the networking `choice` if it equals a value; else the first `choice_keywords` entry contained in the
  lower-cased choice (`architect_ctl.py` writes text such as "server-authoritative, client prediction +
  lag compensation" → `server_authoritative`); else `genre_defaults[genre]`. The pruning ADR records
  it; the profile keeps the CLI's text. Changing the model: superseding ADR first, then the profile.
- **Rules**: `when` matches if ANY group matches; a group matches if ALL its conditions hold. Ops
  `eq | ne | in | gte | lte`; on array fields `eq` = contains, `ne` = lacks, `in` = intersects;
  `gte`/`lte` use the axis `ordinal`. Rules read profile fields only; tier3-only modules
  (`work_graphs`, `virtual_geometry`, `motion_matching`, `server_meshing`) are gated by rules.
- **Effective default** of a kept module: the first `conditional_defaults` entry whose `tiers` hold the
  profile tier and whose `when` matches, else `tier_defaults[tier]`. That is how genre exceptions are
  data: own HAL, own-HAL frame graph and `gpu_driven_culling` for RTS / shooter / open world at tier2
  (every other tier2 profile stays inside SDL_GPU), the archetype ECS for the tier2 RTS, grid + Box2D
  for bullet hell, fixed-point hitboxes for the fighter, one netcode row per `net_model`.

## 2. Layer ranks

`layer_rank` = the CMake target rank; edges go lower, or equal within the **same** target (stricter than
`cmake/EngineLayering.cmake`; new targets use `engine_add_layer(<t> RANK <n>)`). 0 `engine_pal`:
platform. 1 `engine_core`: core, memory, math. 2 `engine_systems`: jobs, io, input, audio, rhi, shaders,
renderer and its sub-features, vfx, xr, assets, media, physics, animation, motion_matching, ui, online.
3 `engine_world`: ecs, sim, streaming, camera, scripting, ai, net, server_meshing; `engine_tools`
(offline): tools. 4 `engine_app`: game; `engine_editor` (dev only): editor. 5 `engine_tests`.

## 3. When to prune

Prune only the profile that will be built: autonomous after `init`; co-architect only after stage 2
(`references/co-architect-protocol.md` §6). Option B (existing engine): no pruning. Option A: prune the
reduced profile (solo-MMO option A, an online tier2 ARPG, keeps 28: no streaming, no tier3 extensions).
Option C: prune as asked (the solo MMO keeps 34) and list kept tier3 modules as accepted risks.

## 4. Pruning procedure (init, adopt, extend)

1. **Axes first.** A failed `requires` (`rollback_p2p` without `lockstep_cross_platform`) is a
   conflict. Constraints and `adds_gates` apply whatever the modules say.
2. **Module rules.** Excluded when listed in an axis `excludes_modules` or matching `exclude_when`;
   otherwise kept when axis-forced, `always`, or matching `include.when`. Exclusion beats inclusion; an
   axis force colliding with an exclusion is a conflict. Not kept ⇒ `seam_only` when `m0_seam` and the
   M0 skeleton was copied (green-field without `--no-skeleton`): the files in `seam.m0_files` already
   hold the seam and its Null backend; keep them, build nothing more. Otherwise `crossed_off`.
3. **Closure.** A kept module with a non-kept `depends_on` entry is a conflict. Conflicts stop: change
   an axis by ADR or switch to `co_architect`.
4. **Reconcile with the CLI output.** `init` wrote milestones and `profile.subsystems` from the genre
   table; the catalog decides what is built. Keep the CLI's milestone ids, order and `depends_on`.
   - A milestone builds the kept modules of its `required_blueprints`. A blueprint with no kept module
     there is **void** (bullet hell: `M2` keeps `core-memory-and-cpp23`, `jobs-and-threading` is void);
     its deliverables lapse and its gates still run on what the milestone builds.
   - A kept module whose blueprint no milestone requires is built in the earliest milestone holding a
     kept module that depends on it (bullet hell: `renderer` in `M5`); with no such milestone, run
     `extend --feature "<module purpose>" --blueprints <blueprint>` (it lands before `M_FINAL`).
   - A `profile.subsystems` entry whose module is crossed off: the ADR says where the choice lives or
     that it is void. A kept module's entry is `{choice, fallback}` from its effective default; edit
     `.engine/profile.json` only where the CLI text disagrees, then `validate`.
5. **Record.** One ADR via `scripts/architect_ctl.py new-adr --status Accepted`, *"Reference
   architecture pruning (catalog <catalog_version>)"*: status table with the rule that fired per row,
   derived `net_model`, axis constraints, void blueprints, extend calls, subsystem edits. ADRs bind
   the builder: this ADR narrows milestones; `milestone_hint.phase` orders `extend` additions.

Reference evaluator (the semantics a hand evaluation must reproduce):
```python
import functools

def prune(cat, profile, skeleton_copied=True):
    ords = {a["id"]: {v["value"]: v["ordinal"] for v in a["values"]} for a in cat["axes"]}
    nm = next(a for a in cat["axes"] if a["derived"])
    choice = (profile.get("subsystems", {}).get("networking", {}).get("choice") or "").lower()
    kw = next((k["value"] for k in nm["choice_keywords"] if k["contains"] in choice), None)
    net_model = choice if choice in ords["net_model"] else kw or nm["genre_defaults"].get(profile["genre"], "none")
    def value_of(f):
        return net_model if f == "net_model" else functools.reduce(lambda n, k: n[k], f.split("."), profile)
    def match(c):
        v, op, want = value_of(c["field"]), c["op"], c["value"]
        if isinstance(v, list):
            return {"eq": want in v, "ne": want not in v, "in": bool(set(v) & set(want))}[op]
        if op in ("gte", "lte"):
            o = ords[c["field"]]
            return o[v] >= o[want] if op == "gte" else o[v] <= o[want]
        return {"eq": v == want, "ne": v != want, "in": v in want}[op]
    any_group = lambda groups: any(all(match(c) for c in g) for g in groups)
    forced, axis_out, gates, conflicts, status, default = set(), set(), set(), [], {}, {}
    for a in cat["axes"]:
        val = net_model if a["derived"] else value_of(a["profile_field"])
        av = next(x for x in a["values"] if x["value"] == val)
        forced |= set(av["forces_modules"]); axis_out |= set(av["excludes_modules"]); gates |= set(av["adds_gates"])
        conflicts += [f"{a['id']}={val} requires {c}" for c in av["requires"] if not match(c)]
    seam_ok = skeleton_copied and profile["origin"] == "greenfield"
    for m in cat["modules"]:
        out = m["id"] in axis_out or any_group(m["exclude_when"])
        keep = m["id"] in forced or m["include"]["always"] or any_group(m["include"]["when"])
        conflicts += [f"{m['id']} is forced by an axis and excluded"] if out and m["id"] in forced else []
        status[m["id"]] = "kept" if keep and not out else (
            "seam_only" if m["milestone_hint"]["m0_seam"] and seam_ok else "crossed_off")
        tier = profile["scale_tier"]
        default[m["id"]] = next((d for d in m["conditional_defaults"] if tier in d["tiers"] and any_group(d["when"])),
                                m["tier_defaults"][tier])
    for m in [m for m in cat["modules"] if status[m["id"]] == "kept"]:
        gates |= set(m["gates"])
        conflicts += [f"{m['id']} needs {d} ({status[d]})" for d in m["depends_on"] if status[d] != "kept"]
    gates -= set() if profile["origin"] == "brownfield" else {"ratchet"}
    return {"net_model": net_model, "status": status, "gates": sorted(gates), "conflicts": conflicts,
            "defaults": {k: v for k, v in default.items() if status[k] == "kept"}}
```

## 5. Research policy: no web research for fresh entries

Check **kept** modules only. Stale = `research.verified_on` older than `max_age_days` (183), or
`volatile` and older than `volatile_max_age_days` (90). Fresh entries are used as written: no web search,
no source fetch. A stale entry gets exactly its `recheck` question, starting from `sources`; "probe at
build time" pins are resolved locally (vcpkg port version, `probe-host`). Findings go to the **target
repo** as an ADR (what, date, source) plus the `profile.subsystems` choice, never into the skill catalog:
a per-project edit would change every other project's defaults and lose the provenance. A catalog
refresh is skill maintenance (pins, `verified_on`, `catalog_version`, repository validator).

## 6. Why data, not generated stubs; host layouts

- Only **kept** modules get code; `crossed_off` gets no directory, target or empty test: thirty empty
  modules would slow every build, match host path rules for absent code and break the no-placeholder
  rule. `extend` brings one back by re-running §4.
- Paths follow `engine/<module>/{include,src}` plus `game/src/`, `tests/`, `tools/<name>/`.
  Sub-features nest under their parent (`engine/renderer/features/virtual_geometry/`,
  `engine/net/meshing/`), so a host rule on `engine/renderer/**` covers them. Path → blueprint is the
  longest prefix in the blueprint path table; `engine/camera/`, `engine/online/`, `engine/media/` are
  not in it, so the module's `blueprint` field decides. Load host rules whose globs match the `path`
  before writing (`references/host-framework-cooperation.md`).
- Brown-field: no skeleton is copied, so no `seam_only`; a kept module the host already implements is
  "kept (inherited at `<host path>`)"; never move code to fit (`references/brownfield-adoption.md`).

## 7. Adding a module (skill maintenance)

1. `id`, `path` under the blueprint's paths, `layer_rank` + `cmake_layer_target` obeying §2; seam
   triple, with `m0_files` only for files in `assets/m0_skeleton/` that declare the interface.
2. `blueprint` + its shared ladder (joined with ` → ` it equals the row); rules on profile fields;
   `tier_defaults` null exactly where rules never keep it; a `fallback` in every default when
   `profile_subsystem` is set; `research` with date and sources.
3. Validate: schema, unique module and axis ids, acyclic edges, and a sweep of the 12 genre rows
   (`references/genre-inference-matrix.md`) × tiers × XR modes × net models: only axis conflicts.

## 8. Worked pruning (real `infer` profiles)

A: "2d bullet hell roguelike, solo" (tier1, 2d, net `none`, `proceed`). B: "open world rpg, aaa"
`--team-size 30 --months 24` (tier3, `large_world_64bit`, `windows_x64, linux_x64`, `proceed`).

| module(s) | A | B |
| --- | --- | --- |
| platform, core, memory, math, io, input, audio, rhi, shaders, renderer, renderer_features, assets, ui, ecs, sim, camera, game, verification | kept (always) | kept |
| vfx, physics, animation, ai, tools | kept (genre rules; grid + Box2D, flipbook, flow field) | kept |
| jobs, scripting, editor | crossed off (tier1, 2d) | kept |
| gpu_driven_culling, work_graphs, virtual_geometry, motion_matching, media | crossed off (2d axis, tier) | kept (tier3, 3d, `windows_x64`) |
| streaming | crossed off | kept (forced by `large_world_64bit`) |
| net, online, server_meshing | crossed off (net `none`) | crossed off |
| xr | seam_only | seam_only |

Totals: A 23 kept / 1 seam_only / 12 crossed off; B 32 / 1 / 3 (B with a team of 1 is
`use_existing_engine`: not pruned). Gates both: all but `xr_stereo` and `ratchet`. Defaults: A SDL_GPU,
EnTT; B own HAL, 16 KB archetype ECS. Reconcile A: `M2`'s `jobs-and-threading` void, `renderer` built
in `M5`, `extend` for `animation-2d-and-3d` and `navigation-ai-and-crowds`. B: every kept blueprint has
a CLI milestone; tier3 extensions join their blueprint's milestone.
