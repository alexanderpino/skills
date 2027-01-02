# Parts that need extra attention

Faults are noticed first in parts that people look at first, that are repeated, that touch something else, or that are thin, round or transparent. This page asks questions. It gives no answers on purpose: the answer comes from a source of this subject, never from what is usual.

## How to use it
1. **Phase 0 or 1:** choose the 3 to 8 parts of this subject that decide whether it is recognised, and write them in `brief.md` under `## Key parts`, one line each, starting with its name in the scene: `- TrussCover: outline, three screws`. The groups below help; the subject may have others.
2. **Phase 1:** find a close-up of each, and for round or deep parts a second one from the side. No close-up is a gap to report.
3. **Phase 2:** each question that applies becomes a row with a source and a `check`. If you cannot say on which photo you see the answer, the row is `unknown`.
4. **Phase 5:** make a close-up of each key part beside its photo, before copying it. A fault in one window is in all of them.

5. **Then the small ones.** A good outline of the whole is not enough: it is the badge, cover plate, screw, knob or engraving that shows it is a render. **In phase 2**, go over every photo (front, back, sides, details) and list what is smaller than a tenth of the subject and in sight: screws, nuts, washers, strap buttons, cover plates, switches, badges, hinges, caps. Enlarge the photo four times and raise its contrast first: a nut between washer and post is invisible otherwise. Each kind is a row in `parts.csv` ([large-subjects.md](large-subjects.md), section 2; the subject itself is the component of a guitar or lamp). **Can it be bought separately? Then it is a subject of its own: [bought-parts.md](bought-parts.md).** In phases 5 and 6 `closeups.py -- photo.png camera.json closeups/ --blend DRAFT_x.blend` cuts photo and render of every key part to the same rectangle, enlarged, side by side. Count the pieces in both halves, then look at edges, letters, gloss.

**Repeated part?** First list the types and where each occurs. Finish one of each type, compare it, then make copies.

## Symmetry and flow: ask it of every part
Things that are designed and made mostly have an axis, flowing curves and equal edges. Training may ask the question, the photo answers it: **is this part symmetrical, about which axis, and what breaks it?** Write the answer with its source in the book.

| Answer | What to do |
|---|---|
| Yes: both halves agree within what the photo can show | exactly alike: build one half and mirror it, or `fit_curve.py --symmetric`; a row `symmetry:Cover:x`, value 0. A cover that is half a millimetre lopsided is a trace, not a design |
| Yes, apart from some parts | the body symmetrical, the exceptions as parts of their own: steering wheel, fuel cap and exhaust of a car; controls and cutaway of a guitar |
| Nearly: living things, faces, handwork, wear | not mirrored. Measure what differs, and keep it: a mirrored face looks wrong at once |
| No | leave it, and name the photo that shows it |

- A photo at a slant makes a symmetrical part lopsided. Square it up first.
- An edge that flows in reality has no flat spots, dents or sudden bends. Look along the reflection on the render: it breaks where the curve does.
- The width of a border, bevel or gap that is even in reality is even here: use an offset of the outline, not a second trace.

**The opposite fault: copies that are too equal.** Size and shape of factory-made parts are equal, how they were put in is not. Slots of screws point any way, tuner buttons and knobs stand as somebody left them, plates and tiles sit a trace askew. Where the photo shows it, copy that position; where it does not, use `{random: [...], unit: deg, why: ...}` with the spread seen on parts that do show. No spread where the photo shows none: a row of rivets may really be straight. Inlays, wood and stone get another piece of the texture per copy.

## Buildings
**Windows**
- How many types, and which one is where? What is the shape of the head: flat, round, pointed, segment?
- Width and height of the opening, and separately of the frame. How wide are frame and glazing bars? How many panes?
- How deep does the glass lie behind the wall face? Is there a sill, moulding or lintel, and how far does it stick out?
- What does the glass show at this time of day: sky, dark, curtain, coloured glass? Are the panes slightly uneven?
- Do shutters or bars belong to it, and are some open?

**Doors and gates:** size against a person; depth of the reveal; panels, hinges, handle; step or threshold; does it reach the ground?

**Roofs:** pitch; thickness of the edge; overhang at eave and gable; how ridge, hip and valley are covered; real size and direction of the tiles or slates; gutters, downpipes, dormers, chimneys, hatches, snow guards.

**Towers:** number of sides and rotation; profile of the spire; how tower and roof meet; what is on the tip.

**Stairs, railings, battlements, columns:** count; height and depth of one; thickness; are they evenly spaced? Does a column taper or swell?

## Vehicles
**Wheels**
- Tyre diameter and width, rim diameter: the size on the sidewall gives all three. 235/55 R19 is 235 mm wide, a sidewall of 55% of that, on a 19 inch rim: diameter 19 x 25.4 + 2 x 0.55 x 235 = 741 mm, nominal and unloaded. Do front and rear differ?
- How far does the wheel lie inside or outside the body, and how large is the gap to the arch, all around? Height of the body above the ground?
- Number and shape of spokes, and depth of the rim. On the other side of the car: mirrored or the same? Look at a photo of each side.
- Bolts, valve, brake disc and caliper behind the spokes. Is the tyre flattened where it stands?
- Checks: `origin:` for the axles, `distance:` for the wheelbase, `gap:Tyre:Ground` with value 0, `moves:` for turning and steering.

**Lights:** what lies behind the glass, at what depth? Reflector, lens, bulb, ribs in the glass.

**Seams and edges:** width of the gap per seam; is it even along its length? Radius of the folded edge. Do lines run on from door to wing?

**Windows and interior:** tint, thickness of the edge, rubber; what is visible inside, and on which side is the steering wheel?

**Mirrors, wipers, handles, number plate, exhaust, badges:** present on this version and year?

## Animals and people
How they sit, stand, hold and look: [people-and-poses.md](people-and-poses.md).

**Legs and feet:** how many toes, and which touch the ground? Which joint is which: on many animals the "backward knee" is the ankle. Height of each joint, angle when standing, distance between the feet. Do the feet carry weight: spread toes, tense tendons, dent in soft ground?

**Eyes:** distance, size, direction, how deep they lie; shape and thickness of the lids; shape of the pupil; wet edge and highlight. Which part of the white is visible, if any?

**Mouth, teeth, nose, ears:** number and shape of the teeth, what shows with the mouth closed; thickness of the lips; ears from the front and from the side.

**Hands, claws, hooves, horns:** count; length of each against the others; which way do they bend; how do they grow out of the skin?

**Fur, feathers, scales:** length and direction per area; where does it change; where is it bare or worn? Size of the largest and smallest scale.

**Left and right** are not exact copies in a living animal. Which differences does the photo show?

## Instruments, devices, furniture
**What the hand touches:** knobs, keys, frets, switches, handles: number, spacing, height, edge radius, printed marks, position when at rest.

**Strings, cables, belts:** thickness of each one, where it starts, what it passes over, where it ends; height above the surface at both ends.

**Edges and joints:** radius of each edge; width of the joint between two materials; which one lies higher?

**Screws and fittings:** type of head, size, count, sunk or raised. Slots do not all point the same way.

**Legs of furniture:** angle in two directions, taper, foot, how it joins the seat; do all of them reach the floor (`gap:` 0)?

**Displays, dials, labels:** exact text and typeface from a straight photo; order and spacing of the scale.

## On every subject
- **Text, logos, numbers, coats of arms:** read them on the photo, letter by letter. Not legible is `unknown`, not invented. How to get them sharp: [artwork.md](artwork.md).
- **Thin things** (railings, antennae, whiskers, spokes, glazing bars): measure the thickness. They are easily made too thick to stay visible.
- **Transparent things:** real thickness, colour at the edge, what is behind.
- **Where it touches the ground:** no gap, no sinking in; dirt, wear or a dent as the photo shows it.
- **Everything curved,** not only circles: enough pieces that no corners show at the closest distance. Arches, Bezier outlines, lathes, lofts and paths with `flow: true`, and rounded edges all follow one rule. The number follows the size, not a fixed count: `detail` is how far a facet may lie from the true circle, so a knob gets 64 sides and a square of a kilometre across over two thousand. Without `detail` that distance is 0.5 mm, right for what is seen from a metre. Set it from the closest view: about that distance divided by 3000, one pixel. A castle seen from 50 m: `detail: 0.015`. A loft or sweep without `flow` goes straight from point to point. A BEVEL gets its segments the same way; `segments: 1` asks for a flat chamfer. Your own part takes an argument `detail` and uses `native.around(radius, detail)`. `part_sheet.py` notes every curve that is still too coarse.
- **Edges:** nothing made has a razor edge. Machined metal has a chamfer of a few tenths of a millimetre, moulded plastic and lacquered wood a radius, cut stone a worn arris; that edge is what catches the light, and its absence is the plastic look. Read the radius from a close-up, give it a row, and put `modifiers: [{type: BEVEL, width: $edge}]` on the part. `gate.py` refuses outward edges sharper than 60 degrees, for size M on every part, for L on key and bought parts. Sharp in the photos too (a blade, cut sheet)? `tags: [sharp_edges]`, and the report counts them.

## Every part by itself
In a view of the whole a part is a few pixels, and its faults hide: a cover that is not quite symmetrical, an outline that wobbles, a knob that is a plain cylinder. `part_sheet.py -- parts_alone/ --blend DRAFT_model.blend` shows each different part alone, in plain grey and raking light, from four sides, and measures each one:

| Flag | What it means | What to do |
|---|---|---|
| `FAIL nearly symmetrical` | symmetrical about no axis, and about one nearly: the mirror image lies 0.3 to 6% of its size beside it. This is a hand that traced. A part that is symmetrical one way (a taper, an egg, a gear) only gets a note | `fit_curve.py --symmetric`; so in the photo, hand-made, worn or scanned? `--lopsided "why"`, or on the node `waive: [{rule: symmetry, reason: ..., source: p3}]`; the report tells it |
| `FAIL wobbles` | the outline turns left and right again and again, unevenly: a trace as it was read. Even teeth or lobes get a note to count them | `fit_curve.py`; a torn or serrated edge: `waive: [{rule: flow, ...}]` |
| `NOTE hollow and round` | the outline changes more than four times between the two | does the photo show each? |
| `NOTE corners` | sharp corners in a flowing outline | look at the photo: are they there? |
| `NOTE facets` | any curved surface built of too few flat pieces: they lie further than a thousandth of the part beside the curve | a smaller `detail`, `flow: true`, more segments |

- After each component: look at every picture beside the photo of that part. Size M and L: also give the pictures and the photos to an agent that did not build it, with one question: which of these parts looks wrong, and why? No score.
- **Thousands of parts are no reason to skip it, only to choose.** Copies share one picture, so a thousand slates are one part. Every different shape is measured; pictures come of the flagged ones first, then the key parts, then the shapes with the most copies, because a fault in those is repeated everywhere. `--max` sets how many; what got no picture is named.
- `gate.py` measures the same flags for size M and L, on every shape that is not a plain primitive: from an outline, a loft, a lathe or your own code.
- The flags find a hand that drew. They do not find a part that is the wrong part: that is what the photo beside it is for.

## The blind test
`blind_test.py make closeups/blind.csv sheets/ --blend DRAFT_x.blend`, a new agent, then `blind_test.py score blind_key.json sheets/answers.csv`
A builder no longer sees his own faults. Give an agent that knows nothing of the model pairs of the same detail, photo and render, in unknown order: which one is the photo, how sure, and **what gives it away, and where**?
- After the materials are on, before geometry is frozen: against a grey model only the grey is seen. `closeups.py` has written the rows of `blind.csv` already; add close-up photos without a camera by hand.
- In it: the whole subject once per main view (`whole_front`), with masks so that the background says nothing; the key parts, every logo or lettering, and the small parts of point 5. `id` is the name of the part in the scene, `Part@side` for a second view.
- For these pictures no fine studio light: a neutral light like that of the photo. The beautiful render is another picture.
- Take the render in the pose of the photo, at least as large, with similar light. Clean both in the same way: a hand or string over one of them gives it away without saying anything about the shape.
- The judge gets only the folder with pictures and `TASK.md`: not the project folder, the key, or your doubts. Is there no way to start another agent, ask the user to judge.
- It need not be perfect. Repair every grave difference (a part missing, extra or of another shape), also when the judge took the model for the photo, and what was seen with sure 4 or 5. Each remark is a lead, so look at the photo before you change anything. Then a new round with what changed and the whole views: new renders, new judge, new folder. `gate.py` sees when a part was changed after its test, and scores each round again from `blind_rounds/` (key, answers, pictures): keep that folder, and never write `blind_log.json` by hand. After three rounds what is left goes to the user, in words.

**Done when:** each key part has a close-up source, a row per question that applies, and a comparison beside its photo.
