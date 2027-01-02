# Structure of the build

A long build script cannot be corrected safely: nobody sees what belongs to what, and one change moves something else. So the model is **data**: YAML or JSON says what exists, where it stands and what it is made of. Python only calculates and makes shapes. `build_scene.py` joins the two in Blender and refuses what breaks the rules. The scene can then be searched, corrected and rebuilt in seconds, also by somebody who did not write it.

| Where | Holds | Never holds |
|---|---|---|
| `measurements.csv` | every size and count | |
| `formulas.py` | every calculation, with a name | sizes of its own |
| `scene/*.yaml` or `.json`, one file per component | what exists, what it hangs from, place, turn, material, what it does | loose numbers, calculations |
| `parts/*.py` | functions that return one shape around its own origin | places, names, materials, sizes |
| `rules.py` | what cannot be right in this subject | |
| `surfaces.py`, `nodegroups.py` | materials and node groups by name | |
| `systems/*.py`, `after/*.py` | passes over all nodes with a certain field (collision); then cameras, lights, clips | anything about one part |

## Example
```yaml
# scene/palas.yaml
format: 1                      # lengths are in m, angles in degrees; other units only in the book
target: {app: blender, version: "5.3"}
vars:
  detail: 0.005                # largest distance between a round shape and its facets, in m: closest view / 3000. Without it 0.5 mm
  show: {glass: true}          # false: open windows
types:
  arched_window:
    size: {bar: $w_bar, wall: $wall_t, glazed: $show.glass}
    build: {part: windows.arched}
    material: {frame: Oak, glass: Glass}
    opening: true
    tags: [window]
nodes:
  - {id: Palas}
  - id: Court
    parent: Palas
    build: {part: native.wall, modifiers: [{type: BOOLEAN, from: openings}, {type: BEVEL, width: $edge, limit_method: ANGLE}]}
    size: {width: $court_w, height: $court_h, depth: $wall_t}
    material: Limestone
  - id: Win
    type: arched_window
    host: Court
    at: {s: $window_pitch, z: $sill_h}
    size: {width: $w_w, height: $w_h}
    repeat: {count: $n_win, step: [$window_pitch, 0, 0]}
  - id: Balcony
    host: Court
    at: {s: $window_pitch, z: $sill_h}
    turn: [180, 0, 0]          # hangs down: its top is the floor
    build: {part: native.box}
    size: {width: $balcony_w, depth: $balcony_d, height: $wall_t}
    tags: [floor]
    relations: [{kind: serves, target: Win.001}, {kind: carried_by, target: Court}]
```
```python
# formulas.py
def window_pitch(b):      # b.court_w is a row of the book, b.window_pitch would be another formula
    """Equal spaces between the windows and at both ends."""
    return b.court_w / (b.n_win + 1)
```
```python
# parts/windows.py
import bmesh
from native_parts import frame, hole, pane

def arched(width, height, bar, wall, glazed, detail):
    wood = frame(width, height, bar, bar, "round", detail)
    glass = pane(width, height, bar, bar / 4, "round", detail) if glazed else None      # None: not made
    for b in (wood, glass) if glazed else (wood,):
        bmesh.ops.translate(b, verts=b.verts, vec=(0, wall / 2, 0))
    return {"meshes": {"frame": wood, "glass": glass},                        # objects Win.001.frame and Win.001.glass
            "anchors": {"sill": (0, 0, 0)},                                   # points others can use
            "opening": hole(width, height, wall * 2, "round", detail)}        # what is cut from the host
```
```python
# rules.py
from building_rules import floor_is_reached, opening_fits
```

## Values
| Write | Meaning |
|---|---|
| `$w_h`, `-$w_h` | row of the book, setting, formula, or size of the type; minus is the only sum allowed in the scene |
| `{rule: fret, n: $i}` | formula with arguments: `def fret(b, n)` |
| `0`, `90`, `180` | zero, and quarter turns, need no source. A whole number in `{rule: fret, n: 12}` says which one |
| `{value: 2, unit: mm, why: against flicker}` | a number of your own, with unit (m, cm, mm, in, ft, deg, count, ratio) and reason |
| `1.35` | only with `evidence: {photo: p4, box_px: [410, 220, 480, 365]}` on the node: read from an image. Counted as estimated and reported. Handy for profiles and small places; what others depend on belongs in the book. Size M and L: `box_px` is required, and such a part stands in `parts.csv` |
| `{random: [-40, 40], unit: deg, why: nobody sets them alike}` | variation, different per node and the same at every build |
| `{file: outlines/head.json, source: s4}` | file beside the scene. Everything a part reads is given this way; what it opens by itself is refused, since a change there would go unnoticed. A shape needs a source that proves `shape`, here or as `evidence` on the node, and the file must be that source, or traced from it with `trace_outline.py`. Anything else says who made it: `made_by: tools/roof.py` or `made_by: hand`, and must then be measured by the book or compared. A source for the place is no source for the shape |
| `{node: Stone}`, `{path: [Peg.tip, Nut.slot3, Bridge.saddle3]}` | another node (in modifiers); points of others, always `Node.anchor`, for strings, cables and gutters. Every shape has `origin`, `center`, `top`, `bottom`, `left`, `right`, `front`, `back`, a curve `start` and `end`; a part can add its own |

In a formula numbers remember where they come from: a loose `+ 0.2` is refused, as is a length plus an angle. Use `b.sqrt`, `b.hypot`, `b.sin`, `b.cos`, `b.tan`, `b.asin`, `b.acos`, `b.atan2` (degrees) instead of `math`, and `b[f"gauge{n}"]` for numbered rows. It returns one number; a list of points is written in the scene or made in a part.

## Variables (`vars`)
Settings at the top of the file, used as `$name` wherever they are needed, in groups as deep as you like: `$quality.tower.segments`. Everything works without them. Tell the user which settings you made and what each one is for; put a comment behind it.

**Use one for what the user may want to turn without the subject changing:**
- **Quality**: `detail`, `segments`, `levels`. One model then gives a quick preview, a game version and a close-up. a setting called exactly `detail` reaches every part with that argument, without standing in the scene; `size: {detail: $quality.tower.detail}` gives one group its own
- **Showing and hiding**: `when: $show.screws` on a node leaves it out with everything below it: small parts in a far LOD, furniture, scaffolding, a roof for a look inside. Also on a modifier. For one mesh of a part, pass the setting as a size, like `glazed` above
- **Variants the sources know**: `material: $colour.body`, a state (`$state.ruined`), a door opened for a render
- **Chance and density**: `seed`, number of loose stones, as `{value, unit, why}`

**Not for what the sources decide.** A width, a place or the number of windows belongs in the book, where it has a source and is checked. The builder refuses a bare setting there. A size you really want to try out is written `{value: 3, unit: m, why: try-out}`. A value used in one place does not need a variable.

`--set quality.tower.segments=8` gives another value for one build. LODs are the same scene built more than once:
`build_scene.py -- scene lod2.blend --set detail=0.05 --set show.screws=false`

## Nodes
1. Hierarchy first, before any shape: subject, components, parts. A node without `build` only carries place and turn. Look at it with `--tree`.
2. **`parent` = what it hangs from; `host` = the face it sits in.** On a flat host `at: {s, z, out}` is along the wall, up, and out of it; on a round one `{angle, r, z, out}` (0 = +x, counter-clockwise) and the part turns along. `native.wall` starts at s = 0 and looks to -y. Elsewhere `at: [x, y, z]` and `turn: [x, y, z]` from the parent, or `at: {anchor: Neck.end}`.
   On a wall, gable or tower x, y, z are **refused** for windows, consoles, ornaments, whatever sits on it: when the wall moves, they would not follow. Walls among each other, groups and roofs may use them.
   **On something uneven**: `at: {surface: Terrain, x: $x, y: $y}` lands on it, straight below that place: a tree on a slope, a knob on a carved top. `r` is its own radius, so that no edge sinks in, `lean: true` sets it square on the surface, `out` lifts it.
3. **Origin = where it turns or is fixed:** hinge, foot, axle. The part makes its shape around that point.
4. **Equal parts are exactly equal.** Only then do they share one mesh; a window of 90.3 cm beside one of 90 is a new shape. Where values read from a photo differ less than can be read there (one pixel, known from `box_px`), the builder refuses them and proposes the one value: put it in the book as one row, `$window_w`, and use that everywhere, for sizes as well as for sill heights and columns. So always give `box_px`. Two readings between one and two and a half pixels apart are a question. A difference a photo really shows stays, with `waive: [{rule: same_size, reason: ..., source: p7}]`.
   Seen twice: a `type`, with what differs in `size`. Even spacing: `repeat`, where `$i` counts from 1. Uneven: one node each. The other side: `mirror: x`, never a negative scale or size.
   **Askew belongs to the carrier.** Build everything straight and turn the node that carries it all: a leaning tower with its windows and buttresses, a guitar body in its neck angle. Whatever moves points afterwards leaves behind what sat on them. So these are refused: a part with an argument such as `lean` or `shear`, a bending modifier (SIMPLE_DEFORM, LATTICE, CURVE and the like) on a node that carries others, and a script in `systems/` or `after/` that moves or bends what was built. Bent for real, as a bulging wall? Then its part makes the bulge, and what sits on it uses `{surface: ...}`.
5. **One copy that differs** (broken, patched, leaning) stays in the row: `repeat: {count: $n, step: [..], except: {3: {build: {also: [{type: DISPLACE, strength: $dent}]}}, 7: {skip: true}}}`. It changes only what it names; `null` takes a size or material of the type away. `also` adds modifiers to those of the type; `nudge: {turn: [0, 2, 0], why: leans on p7}` moves one.
6. `opening: true` when the part returns its own cut-out, or `opening: {part: native.hole}`. Make it deeper than the wall, on a round one clearly. It may hold several holes, as a window with three lights does; each is checked. `material: {frame: Oak, opening: Plaster}` paints the inside. Cutters are kept in Blender, hidden, so the opening stays editable; round walls are shaded right again after the cut.
7. **Relations** say what belongs together: `carried_by`, `meets` (measured after building, a group by all its parts), `passes_through`, `serves` (door to balcony), `aligned`, `driven_by`, `in_front_of`. `in: $depth` with the first two is how deep it may go in: a beam end, a root.
   **Required**, or the scene is refused: a roof needs `carried_by`; a buttress `meets` or `host`; a balcony one of `host`, `meets`, `carried_by`; an ornament (corbel, cornice, frieze, pilaster ...), dormer or chimney one of these or a `surface`, and the last two also `passes_through`. What it is, it reads from the last word of `id`, `type` or part, in English, Dutch and German; elsewhere tag it: `tags: [roof]`. Planes of one roof need not repeat what the roof says.
   `rules.py` checks what this subject needs; write your own: a function of the scene that yields `(id, text)`. A real exception gets `waive: [{rule: floor_is_reached, reason: ..., source: p7}]`.
8. Movement: `motion: {joint: hinge, axis: z, range: [0, $door_max]}`, or `slide`, `spin`. The part turns about its own origin and axis, each copy by itself. `pose` is how it stands now: `pose: $door_open`, or a `random` for tuning pegs and valves that nobody left alike. Give an adjustable part its pose through `vars`, so that `--set seat_back=30` puts it as one photo shows it. `follows: {node: Steer, ratio: $steering}` for what is linked. A skeleton is a part that returns `{"meshes": {"": {"bones": {"femur": {"head": ..., "tail": ..., "parent": ...}}}}}`; the skin gets an `ARMATURE` modifier (automatic weights when it has none), rigid parts `bone: femur`.
9. `id` is the object name in the `check` column: `Win.001.frame`; one row `count:Win.*.frame` covers all.

## Does everything hang together?
After each build the builder measures it on the finished shapes. It refuses, and writes nothing:

| Rule | Found | Answer |
|---|---|---|
| `floats` | touches nothing that leads to the ground, with the distance | Correct the place. Stands on the ground by itself, lower or higher than the rest: `tags: [ground]`. A knob on its shaft may stand off by the `out` it was given; what has `motion`, such as a door in its frame, by 2 cm |
| `sinks` | more than three quarters inside another part, or deeper than its `in` | Correct it, or state `in` |
| `hidden` | wholly inside another part | Leave it out |
| `pierces` | wall or tower comes out through a roof | Too high, or relation `passes_through`: a chimney, a tower beside the nave |

A real exception, such as an exploded view, gets a `waive` with its source; on a group it counts for all of it. Many with one reason count as one in the report. What lies inside an open shell is not judged, but told. Touching is not yet a good joint: that remains for [plausibility.md](plausibility.md).

## Parts: the program's own tools first
Own algorithms bring own bugs. Take the first that can make it:
1. `native.*`: box (`pivot` chooses its origin), wall, gable, plate (rounded corners), cylinder and cone, prism, sphere, extrude (outline with holes), sweep (strings; with a profile mouldings with mitred corners), lathe, loft (from cross-section to cross-section: necks, hulls, limbs), hole, frame and pane (one arch for all three), text, points (with `turn` and `size` per point, `size` also as `[x, y, z]`), rows (slates that overlap with `lift`), join (several shapes in one mesh: the lights of one window). They are closed, shade round where round, and have UVs in metres (a loft: around and along it, in one piece). `screw` (slot, cross, hex). `extrude` takes `bevel` and `grow`: raised letters, a border of even width. See the top of `native_parts.py`. **Plants and stones: `grown.*`**, see [vegetation.md](vegetation.md)
2. The same with Blender's modifiers, under their own names and settings: BEVEL, SUBSURF, SOLIDIFY, SCREW, CURVE, REMESH, ARMATURE. Settings that are a size need a source as well
3. **Geometry Nodes** for repetition by the hundred: slates, stones, rivets, leaves. `{type: NODES, group: scatter, inputs: {Object: {node: Stone}, Spacing: $gap, Density: $per_m2, Scale Min: 1, Scale Max: 1, Seed: 3, Realize: false}}`, with `source: true` on Stone, which is then only shown where it is placed. Ready: `scatter` (also keeps the surface itself), `place` (Object, Realize; on points from `native.rows` or your own part), `along` (Object, Step, Realize). Your own groups in `nodegroups.py` with `nodekit.tree`, which reports a wrong socket where Blender is silent
4. A file: scan, sculpt or downloaded mesh, loaded and returned by a part
5. Own geometry with `bmesh` operators; vertices by hand last

`surfaces.py` has `def make(name, row)`, which returns a material or None; without it base colour, metal and roughness come from `materials.csv`, and a name that is not in there becomes `PLACEHOLDER_name`. `after/*.py` has `def run(objects, scene)`.

A part gets arguments and returns a Mesh, Curve, bmesh or `(vertices, faces)`, or a dict as above. No scene, no selection, no size inside, no ornament by default (`hood=True`). An argument `seed` gets a fixed number per node. Longer than 60 lines? Then it makes more than one part.

## Working with it
| Question | Command (after `build_scene.py -- scene`) |
|---|---|
| Is it right so far? | `--check`, takes a second and needs no Blender |
| Where is it, how large? | `--where Win.002` |
| Which ones? | `--find tag=window host=Court` |
| What will change? | `model.blend --plan` (reads and writes `DRAFT_model.blend`) |
| One component, own file | `tower.blend --only TowerN` |
| Compared with its photo | `--checked Tower sheet.png --photo p3`: covers all that hangs from it, expires when any of that changes |
| A piece of a mesh is gone on purpose | `--removed Tower`; else a file or script that lost a loose piece is refused |
| Finished? | `gate.py DRAFT_model.blend`. Every build is a `DRAFT_` until then |

- Correct a fault where it belongs: size in the book, calculation in the formula, place in the scene, shape in the part. Never in the .blend: the next build refuses a file changed by hand. Something shaped by hand on purpose is saved as a mesh and loaded by a part.
- Rebuilding makes only what changed, and equals a build with `--fresh`. Keep the folder in version control.
- Export with `export_model.py`: it keeps what node groups place, which Blender's exporter drops. An LOD with parts left out is checked against the same book with `--merged`.
- `vars` are settled when building. Switches that must work live in the .blend (a panel with finishes, a slider for wear) are made in `after/*.py`.
- An old project with one long script: hierarchy first, then one component at a time. `compare_models.py old.blend new.blend` lists every old part that is missing or stands elsewhere, down to the screws; `--expect "Tower*"` names what a repair may move. What you leave out on purpose, you name to the user.

## Another program
`target` names the program and version the scene was written for. Structure, book, formulas, types, places, relations and vars are the same everywhere; only `build` and node inputs use Blender's names. To make the same subject in 3ds Max, Maya or Houdini, copy the project, change `target`, and let an agent rewrite `build` and `parts/` with **that program's own** tools (BEVEL becomes Chamfer, SOLIDIFY Shell, a node group an MCG or Bifrost graph), and a builder that reads the scene through `scene_graph.py`, which needs no Blender. Then compare both exports with `compare_models.py` and `verify_model.py --blend export.fbx`. Only Blender has been tried; say so.

**Done when:** `--check` reports no errors, `--fresh` builds, and every component can be built by itself.
