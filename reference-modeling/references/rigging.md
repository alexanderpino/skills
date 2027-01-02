# Moving parts and rigging

A moving part needs its own geometry, a finished inside (door jamb, trunk interior) and clearance, so look for photos of it open and closed in phase 1.

- Mechanical parts: separate objects in a clear hierarchy. Rows for pivot (`origin:`), axis (unit `text`), range, and what moves along. Put the object origin on the pivot and turn the object so that its own axis is the axis of movement.
- In the scene this is `motion` on the node, and `follows` for what is linked ([build-structure.md](build-structure.md)). It reaches the engine as a custom property.
- The range gets a `moves:` check, e.g. `k3,volume knob travel,300,deg,,sourced,yes,s4 s6,,moves:KnobVolume:rz:0:300`. It fails when the part is missing, or runs into something it does not touch at rest. Do not use `manual:` for a moving part.
- Linked motion (steering and front wheels, lever and bridge) moves together. A hinge that travels (multi-link hood) needs its path, not one pivot.
- Animals and characters: armature at the skeletal landmarks, sourced joint limits, edge loops at joints, skin weights.
- `verify_model.py` also runs the `moves:` checks on the exported file (`--blend export.glb`).
- A mesh bound to a skeleton loses its own rotation in glTF, so `Obj:x` then measures along the world axes. Apply the rotation of skinned meshes before binding; rigid parts (doors, knobs) stay unskinned and keep their axes.
- glTF carries transforms, skinning and animation clips, not Blender constraints or drivers. Bake motion to clips, or document pivot, axis and range for the application.
- Full animations (walk cycles, camera flights) are a separate task; say so when asked.

## Adjustable parts: also when nothing has to move
Many parts are set by their user, and every photo shows somebody's setting: seat, backrest, headrest, steering wheel (height, reach, turned), rear-view and door mirrors, sun visor; handlebar and saddle of a bicycle; bridge saddles, pickup height and tremolo arm of a guitar; lamp arms, blinds, shutters, taps, windows and doors. Ask of each part: **could someone have moved this between two photos?**

- **Another setting is no other shape.** Do two photos disagree about a part, or does the model differ from one? First ask how it was set there; only then change a size.
- **Never mix settings.** An angle, height or gap of an adjustable part holds for that one photo. Do not average it with another, and do not use points on such a part to solve a camera or to measure between photos: only points on what is fixed (rails, column, door, bracket).
- **Two kinds of sizes.** Of the part itself (the cushion is 520 mm wide): always valid. Of its place (backrest at 25 degrees): a setting. The maker's sheet gives the range ("reach 60 mm, rake 40 mm"), and often says in which setting the size of the whole was measured, such as mirrors folded in or the seat in a design position.
- **Write it down** in `parts.csv`, column `moves`: `adjustable: back tilts 0 to 60 deg, slides 240 mm; set: 25 deg, middle; p1: 25 deg; p4: folded forward`. Each photo by name. `check_parts.py` asks it of the usual ones by name; the others are yours to notice.
- **How does a person use it?** Of everything that is operated, ask next to its positions how a hand, foot or body does that: [people-and-poses.md](people-and-poses.md). It tells where handles, wear and free space belong, also without a figure.
- **Choose one setting to deliver**, and ask the user when it matters. Normal use, not the extreme of one photo: seats that match left and right, wheel straight, mirrors aimed at the driver's eyes. A row of parts nobody left alike (tuning pegs, taps, shutters) differs a little: `random`.
- **Build it so that it can be set**: a node with its origin on the real pivot and `motion` with its range, and `pose: $seat_back` from `vars`. What moves with it hangs from it: headrest from backrest, backrest from cushion, cushion from rail. `gate.py` refuses an adjustable part without motion.
- **Compare per photo in its setting**: `build_scene.py -- scene DRAFT_p4.blend --set seat_back=60`, render, compare, note it. A comparison stays valid when only the setting changes. Deliver without `--set`.

**Done when:** all `moves:` checks pass, the extreme poses are compared with photos, and the movement has been tried once more on the exported file.
