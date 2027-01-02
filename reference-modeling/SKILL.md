---
name: reference-modeling
description: >-
  Model a subject in 3D from evidence: real, scientifically reconstructed, shown in a film, game or cartoon, or newly invented from elements of real examples. Starts from drawings, photos, spec sheets or just a name. Use when asked to build an accurate or believable model of an object, vehicle, instrument, building with surroundings, animal or dinosaur, for a game, app or render, including realistic PBR materials and working doors, wheels, knobs or a rig, even if the request only says "make me a 3D model of my guitar" or "a unique lighthouse". Not for abstract or stylised art, floor plans, or parts designed from scratch for 3D printing.
---

# Reference modeling

Training knowledge decides **what to look for**. Sources decide **what to build**: size, shape, material and place.

**Dimensions first, outlines second.** A published dimension beats anything measured from an image. The dimensions fix the size, a trace fills in the shape between them.

**Passing the scripts is not the goal.** Look at every render next to its photo. (Tested on: [references/evidence.md](references/evidence.md).)

## How much process
| Size | Example | What to do |
|---|---|---|
| **S** | one knob, a hinge, a simple prop | Phases 0 to 7 in short: a few sources, a book of some rows, no camera, no inventory, materials by eye, as rows in `materials.csv`, one approval question, you compare the renders yourself |
| **M** | guitar, car, chair, animal | All phases. Small parts too |
| **L** | castle, temple, ship, street, car with full interior | All phases per component: read [references/large-subjects.md](references/large-subjects.md) in phase 0 |

Smallest that fits; write `size: M` in `brief.md`.

## Working files and commands
Work in `model-work/<subject>/`. `$S` is the full path of this skill's `scripts` folder. `brief.md` ends in a `## State` block (phase, `approved: <date> | user: <their words>`, open questions, last good build, Blender version), updated after every phase.

| Command | When |
|---|---|
| `python $S/selftest.py --quick` | once, phase 0 |
| `python $S/check_book.py measurements.csv sources.md` | phase 2; with `--gate` at the gate; with `--approved measurements.approved.csv` from then on |
| `python $S/trace_outline.py`, `fit_outline.py`, `trace_mark.py`, `solve_camera.py`, `solve_together.py` | phase 3, see its reference |
| `python $S/check_materials.py materials.csv sources.md` | gate |
| `blender -b --python-exit-code 3 -P $S/build_scene.py -- scene model.blend` | phases 4 to 6; writes `DRAFT_model.blend`; `--check` without Blender |
| `python $S/gate.py DRAFT_model.blend` | phase 7: all checks; passed, it becomes `model.blend` |
| `blender -b DRAFT_model.blend --python-exit-code 3 -P $S/verify_model.py -- measurements.csv` | phases 4, 5 |
| `render_view.py`, then `python $S/compare_silhouette.py source_mask.png render.png` | phases 4, 5, 7 |
| `python $S/compare_tiles.py photo.png render.png tiles_front --mask photo_mask.png` | phases 5, 7 |
| `straighten.py`, `crosslines.py`, `horizon.py`, `fit_shape.py`, `relief.py` | phases 2, 3: measure on photos; choose with the table in its reference |
| `python $S/edges.py snap photo.png probes.json probes` | phases 2, 3: exact size of something you have recognised on a photo |
| `model_lines.py`, then `python $S/edges.py compare` | phases 4, 5: which object is too large or out of place |
| `python $S/check_sections.py sections.csv sections --blend DRAFT_model.blend` | phases 4, 5 for size L: plan per height; `check_cloud.py`: against a scan |
| `check_backfaces.py`, `closeups.py`, `part_sheet.py`: see their top | phase 5: faces that point inward; each key part beside its photo; every different part alone, with flags |

Read each script's top. With the `bpy` package: `python $S/verify_model.py -- measurements.csv --blend DRAFT_model.blend`.

**Only a passed gate makes it more than a draft.** Leaving a gate out takes `skip: <gate> | user: <their words>` in `brief.md`. Never patch the scripts or filter their output. Start your last message with the block from `gate.py report`, unchanged.

**Placeholders are named.** Anything temporary (a white box for a house) gets an object or material name starting with `PLACEHOLDER_`. So do defaults, such as an even window grid or standard trim: guesses. The final check refuses them. What stays simple on purpose needs the user's yes.

## Phases

### 0. Preflight and scope (`brief.md`)
Check Blender, image viewing, web search and texture tools, and run the self-test. Without Blender, try `pip install bpy`.
Ask what is not yet given, with choices:
- Exact variant (year, model, breed, age)? For old things: as built, in a given year, or today?
- Use: real-time (which engine, triangle budget, texture size), cutscene in the engine, offline render (which shots), or several of these?
- What moves, opens or adjusts? Which colours or parts must be changeable?
- Can the viewer go inside, only look in, or neither? Closest viewing distance? How much surroundings?
- Does the user own it or live nearby? Ask for measurements and photos now: straight-on with a ruler, close-ups, raking light.
- What is it for: private, published, or sold? In the last two cases say once that names, logos, designs and artworks may be protected; that is up to the user.

What is visible is built, what cannot be seen is left out: an interior behind clear glass is in scope even if nothing opens, as deep as the view reaches. Ask before dropping something visible.

Read now what applies; it changes what to look for:

| When | Read |
|---|---|
| Always: windows, wheels, feet, eyes and other key parts | [references/key-parts.md](references/key-parts.md) |
| Always for size M and L | [references/materials.md](references/materials.md), [references/plausibility.md](references/plausibility.md) |
| Something moves or is adjustable (seat, mirror), or needs a rig | [references/rigging.md](references/rigging.md) |
| Game or app | [references/game-assets.md](references/game-assets.md) |
| Something gives light, on and off | [references/lights.md](references/lights.md) |
| Rendered stills, film | [references/rendering.md](references/rendering.md) |
| Cutscene or trailer in the game engine | [references/cinematics.md](references/cinematics.md) |
| Logos, lettering, murals, stained glass, carved or painted images | [references/artwork.md](references/artwork.md) |
| Terrain or surroundings | [references/surroundings.md](references/surroundings.md) |
| Trees, palms, plants, stones | [references/vegetation.md](references/vegetation.md) |
| Ruined, weathered, crooked or overgrown | [references/ruins.md](references/ruins.md) |
| From a film, game or book | [references/fiction.md](references/fiction.md) |
| Invented, or a mix of real ones | [references/invented.md](references/invented.md): status `designed`, `check_design.py` |
| Cartoon character, model sheet or concept art | [references/drawn-subjects.md](references/drawn-subjects.md) |
| Living or extinct animal | [references/animals.md](references/animals.md) |
| Any person or animal in the scene (pose, herd) | [references/people-and-poses.md](references/people-and-poses.md), [faces.md](references/faces.md), [people-who-differ.md](references/people-who-differ.md) |

**Done when:** `brief.md` answers each question or records it as not applicable.

### 1. Sources (`sources.md`)
Look for dimensioned drawings, spec sheets, shops, plans, photos from all sides and inside, close-ups, and moving parts in several positions. Save images with `python $S/fetch_image.py`, pages that state sizes with `--text`.
Rank: **A** user's own measurement, manufacturer, architect, archive, museum, survey agency, scientific publication, all for this variant. **B** measured drawing, seller's own measurement, or specialist reconstruction with a stated basis. **C** anything else: shape, material and detail, but no dimensions. A reissue or sister model is a different variant: at most B, and say so.

| id | rank | access | kind | URL or file | shows | proves | date | state | hidden | licence |
|---|---|---|---|---|---|---|---|---|---|---|
| s1 | A | open | text | https://... | body dimensions | dimension | 2024 | | | ... |
| s2 | A | paid | drawing | https://... | full plan, 12 euro | dimension; shape | 1880 | | | ... |
| p3 | C | open | photo | front.jpg | west front | shape; colour | 2019 | restoration | tower_n; roof | ... |

**`kind`: is it the subject, or somebody's model of it?** `text`, `drawing`, `photo`, `scan`; or `render`, `scale model`, `replica`, `ai`, `unsure`. The second group is a lead, not evidence: the scripts refuse it unless it states what it was measured from. Open the page an image comes from.

`proves` says what a source is evidence for: `dimension` (states sizes), `ratio` (proportions, seen square-on), `shape` (an image), `colour`, `intent` (a design idea). A length that rests on images alone is `estimated`.

**Look at each photo before using it: does it show the subject in the state you are modelling?** Parts may be in scaffolding, unfinished, half restored, damaged or replaced. Put date and state in the table, and in `hidden` the parts that cannot be trusted on it, or `all`. See [references/finding-sources.md](references/finding-sources.md).

**List the parts now. Those sold separately and seen close are subjects of their own: [references/bought-parts.md](references/bought-parts.md).** A paid drawing or thumbnail is a lead: note `paid`, search on. The user settles disagreements.

**Done when:** every photo has a state, every visible side has an image that shows it uncovered or is listed as a gap, every key part has a close-up, and at least one A or B dimension fixes the scale. If none exists, the scale is `estimated` or chosen by the user, and that is the first thing you tell at the gate. Vain searches: `## Searched`.

### 2. Measurement book (`measurements.csv`)
Columns: `id,part,value,unit,tol,status,shape,source,method,check`. Example: `m2,guitar/12th fret,324,mm,,derived,yes,m1,m1 / 2,distance:Nut:Fret12`
- `id`: its name in the scene, `$m2`. `value`: a plain number; words use unit `text`. `tol`: how far the model may be off, in the same unit; empty means 1%, places 1 mm
- `shape`: `yes` if the silhouette or function depends on it
- `source`: ids of sources, or of other rows
- `check`: how the model is measured, see `verify_model.py`. `manual:` proves nothing: heights `top:`, places `origin:`

List every part first (`parts.csv`), then work down this list for each and stop at the first that gives an answer:

| status | Meaning | `method` must contain |
|---|---|---|
| `sourced` | published or measured: the number stands in the saved source. Shape-defining: two independent sources that agree | `searched: <where>` if there is only one; read from a drawing: `read: x y w h` |
| `derived` | calculated from other values | the calculation |
| `derived`, traced | taken from a drawing or trace in phase 3 that rests on A or B dimensions | `traced; searched: <where>` |
| `analogue` | the part is undocumented, so dated examples of the same period and place are followed ([references/analogues.md](references/analogues.md)) | `comparable: ...; period: ...; searched: ...` |
| `estimated` | scaled in a photo against an object of known size, such as a person or a door | `reference: ...; searched: ...` and a `tol` |
| `assumed` | nothing found; the user chose it | `user: <their words>` |
| `left_out` | not built, by decision of the user | `user: <their words>` |
| `unknown` | still open | |

A trace never replaces a published value. Over 2% apart: find the cause (variant, scale, perspective).

Every object in the model needs a row whose `check` names it, and every row a check or a use in the scene. Repeated small parts share one, `count:Screw*`, and **parts that are one size for all that can be read share one value**, the mean: 90 and 90.3 cm is noise, and spoils reuse; things without a single size, such as terrain, use `object:Terrain*`.

Fill `materials.csv` now too, colours read with `sample_colour.py`.

**Done when:** every part has a row, every material has one, and `check_book.py` reports no errors.

### 3. Outlines and cameras (`outlines/`)
Only for shapes the numbers leave open; a dimensioned part is built from its numbers. Read [references/cameras-and-outlines.md](references/cameras-and-outlines.md) first. Trace silhouettes and at least one cross-section per main part, pull each trace onto the known dimensions, and solve the camera of the photos you will compare with. Then complete the traced rows.

**Done when:** you have looked at each `_check.png` and the line follows the real edge, and each comparison photo has a trusted camera or is marked for comparison by eye.

### Gate: approval before modelling
1. `check_book.py` without `--gate`, `check_materials.py` `check_parts.py` (M, L) and any tree list report no errors. `OPEN` rows are allowed here: they are the questions.
2. Show the user in one message: main dimensions, outlines, and separately everything that is `analogue`, `estimated` or `assumed`, because that is not proven, and the `NOTE` lines about tolerances and unmeasured shapes. For each `unknown`: a source, an assumption, or leave it out.
3. Wait. Write the answers in the book in the user's own words. Never write `user:` for something the user did not say. When the user is away, stop here.
4. `check_book.py --gate` passes. Copy it to `measurements.approved.csv`, `parts.csv` to `parts.approved.csv`; note the approval in `## State`.

Before this: only plain volumes.

**After the approval** the book does not follow the model; the model follows the book. `--approved` reports each row that changed since. Show those to the user; after a yes, a new approved copy.

| What happens | Back to |
|---|---|
| The user rejects or doubts a value, or a better source turns up | phase 2 for those rows, then what is built from them |
| Partly approved | build the approved parts, the rest waits. `--gate` may then name only rows of the waiting parts; before the final check it must pass completely |
| Part added or removed, other variant | phase 1 for that part, or for everything with another variant |
| Other use (also a game version, closer shots) | phase 0, then phase 6; phase 5 if more detail is visible |
| Fault in the shape found after phase 5 | fix in phase 5 and redo UVs and bakes of that part. Report it as a remaining difference only if the user agrees |

### 4. Blockout
**No long build script.** The model is data: a scene in YAML or JSON (what exists, where, on what), sizes in the book, calculations in `formulas.py`, shapes from Blender's own functions. Read [references/build-structure.md](references/build-structure.md) first. What sits on a face gets it as `host`. The builder refuses loose places there and whatever floats, sinks away or pierces a roof. Settings for quality, variants and showing parts go under `vars`; tell the user what each is for. Hierarchy and pivots first, then volumes.

**Done when:** `verify_model.py ... --partial` reports no failures, the silhouettes match, and the user has seen it.

### 5. Geometry
Build surfaces from curves and profiles, separate objects per part. Include relief: reveals, projections, edge radii, carved depth. Compare a plain grey render with a photo in raking light.
Correct by numbers: write each difference as part, direction and amount, fix one group, measure again, undo what got worse. After three rounds without progress, report it. `compare_tiles.py` shows where to look first.

After each component: `part_sheet.py`, close-ups of its joints and key parts, and the questions in [references/plausibility.md](references/plausibility.md).

Size M and L: **review by an agent that did not build it** (other model if possible), one per side. It gets photo and render from the same camera, the close-ups and that question list, and names the 12 largest differences with pixel position and size. No score. Verify each on the photo.

**Done when:** `verify_model.py` passes without `--partial`, `check_backfaces.py` passes, relief has been compared with photos, no plausibility question is open, and for M and L reviewer and user have seen the grey model.

### 6. Surfaces and delivery form
In this order, skipping what the use does not need:
1. UVs per part.
2. Materials from the material book, each judged alone on a patch first ([references/materials.md](references/materials.md)). Then `verify_model.py --materials`; after baking those materials are gone. Size M and L: now the **blind test** of [key-parts.md](references/key-parts.md): can a new agent tell photo from model on small details, and by what? Then geometry is frozen.
3. Low-poly and bakes, beside the unbaked model under moving light.
4. LODs, collision, rig, animation clips, colour variants; or lights, cameras and test frames.
5. Export with `export_model.py`, called like `verify_model.py`.

**Done when:** no material is `open`, each delivery form agreed in `brief.md` exists, and the "Done when" of the reference for that use holds.

### 7. Final check (`report.md`)
1. `gate.py` on the unbaked model; `verify_model.py --landmarks` where used. Judge the `HAND` rows yourself and write down the result.
2. **Measure what you deliver, not only what you built.** Exporters silently drop modifiers, drivers and scattered parts. Run `gate.py export.glb --form` on each exported file. Then try every movement, colour variant and animation in it.
3. Photo and render (`render_view.py`) side by side for every main view, and close-ups at the nearest viewing distance; note each: `build_scene.py --checked ID sheet.png --photo p3`. With a trusted camera also:
   - `compare_silhouette.py` for the outline; differences below the camera's `rms_px` are noise.
   - `model_lines.py` with `edges.py compare` for the size and place of each object.
   - `compare_tiles.py` for everything inside it: the worst tiles side by side.
   - Stripes and flicker mean faces that coincide.
   - A flat subject has no trusted camera: `straighten.py`, then `render_view.py --flat`.
4. Size M and L: review again, on the delivered form, materials first.
5. A certainty view: parts coloured by status, so the user sees what is evidence.

**Done when:** checks pass or each remaining difference is in the report with its size. Deliver the .blend, exports, comparisons, certainty view, books and licences. Say where the result is weak.
