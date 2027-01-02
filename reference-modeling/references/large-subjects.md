# Large and composite subjects

Castle, factory, ship, station, street, aircraft with interior: the overall size is right, yet towers, roofs and trim end up "about like the photo". One pass over the whole hides such errors. So treat each component as its own small project inside one fixed frame.

## 1. Fix the frame
One coordinate system, one origin. List the components (towers, wings, courtyards; hull, deck, bridge) with position, footprint, base height and top height. Place every component from the origin, not from its neighbour, so errors do not add up.

Measured height data (laser scan, point cloud, or a surface model DSM minus the bare ground DTM) gives footprints, eaves and ridges. Check that it is measured and contains the building: a terrain model (DTM) has buildings removed. Thin spires and finials fall between the points and come out too low; take those heights from another source.

**Plan shape before modelling.** Round, square or eight-sided is easily misread on a photo. Each tower and wing gets rows for plan shape (unit `text`), number of sides (`count`), width across the faces, rotation (`deg`) and the heights where the shape changes, such as eight sides below and round above.
- Rotation is the direction a **face** looks. Corners lie half a side further: 22.5 degrees with eight sides. Write down which of the two you read.
- Measure the rotation of every component by itself. Parts of one building are often a few degrees off the main axis, and that looks like bad tracing.
- **The eave line is not the wall line.** Roof outlines, height maps and building data give the edge of the roof. Measure the wall from points below the eave, and give the overhang its own row.
- **Walls in good condition lean or taper too.** Measure the wall at three or more heights; record a taper as a width per height, a lean with `tilt:`.

`check_sections.py` compares all this per height with the scan or plan. A scan from the air usually misses vertical walls: use a wider `band`, or a plan. A component without either is reported as not measured and needs the user's yes.

**Model against the scan: `check_cloud.py clouds.csv`, after every build, from the massing on.** A scan from the air judges roofs and tower tops, one from the ground or from photos all around judges walls too. It names what is too high, stands beside its place, is missing, or is not there in reality. No windows or trim on a component before its volume agrees. Write trees and neighbours under `ignore`. The tolerance is not smaller than the scan is exact.
- **No scan? Measure your own points**, see [perspective-checks.md](perspective-checks.md): 30 to 100 places with a name, at least four corners at the foot and at the top of each component. They give sizes before building, and check the model afterwards.
- Your own photos all around, 50 or more with overlap, can become a cloud in COLMAP or similar; it needs one known size for its scale and gets kind `full`. Mixed photos from the web rarely work: other light, seasons, scaffolding.

Agree on accuracy per component before building and write it in `brief.md`, as building surveyors do. Two numbers: how accurate the **source** is, and how far the **model** may deviate from it. A model cannot be more accurate than its source: with 1 m height data a tower position is not known to the centimetre. Give the most visible components the tightest limit. Write it in the `tol` column of their rows, always for positions, and use it for `--max-pct`.

This massing test of plain volumes is the only modelling allowed before the approval at the gate; it is not the blockout of phase 4.

**Done when:** the plain volumes match the overall dimensions and the skyline in photos from two or more directions, and `check_sections.py`, and `check_cloud.py` where there are measured points, pass on them.

Put a person of 1.75 m next to doors, stairs and battlements in test renders; a scale error shows at once.

## 2. Inventory the features before building (`parts.csv`)
Go through the photos per component and write down what is there: `component,feature,count,seen_in,object,state,note,product,product_src`

`tower_north,corbel arches,16,p4 p7,TN_Corbel*,open,,own,`

- `component`: matches the measurement book, where the `part` of its rows starts with `tower_north/`
- `count`: how many exist; `seen_in`: ids from `sources.md`, the photos showing them
- `object`: name pattern in Blender, so the script can count them. Instances count, and so do openings (`Hole*`)
- `product`, `product_src`: can it be bought separately, which one, and its own sources: [bought-parts.md](bought-parts.md)
- `moves`: can its user set it in more than one way? `fixed: <how you know>` or `adjustable: ...`: [rigging.md](rigging.md)
- `state`: `open`, `matched`, `differs` (note says how), `left_out` (note says who approved)

Inventory from the photos, not from what such a building usually has. [key-parts.md](key-parts.md) has the questions to ask about windows, roofs and towers. A side without a photo is a gap to report. Zoom in on each component; in a photo of the whole, details are too small to read.

**Done when:** `python $S/check_parts.py parts.csv measurements.csv sources.md` passes.

## 3. One component at a time, most visible first
Each runs phases 1 to 7 by itself: own sources, own dimensions, own photos from two directions, own camera or crop. Check one component with `verify_model.py ... --component tower_north`; placeholders and materials of other components do not count then, but do in the final check of the whole. One approval at the gate can cover several components.
- A tower needs at least: diameter or width, eaves height, top height, and the profile of the spire. Dimensions first, trace fitted to them.
- Compare on the component, not on the whole: `compare_silhouette.py ... --crop X Y W H --max-pct 1`. One percent of a tower is a stricter test than one percent of the castle, and larger components are what people notice first.
- Inside the outline: `compare_tiles.py photo.png render.png tiles_tower_n --mask photo_mask.png --crop X Y W H`, so a tower gets its own grid of tiles instead of two tiles of the castle.
- Then walk its rows in `parts.csv` with photo and render side by side, and set each `state`.
- Sort the inventory into repeated modules (windows, columns, battlements: a `type` in the scene) and unique pieces (each tower, gatehouse). Model a module once, after checking in the photos that the copies really are the same. Measure several copies, on the sharpest photo, and give them the one mean value: that is more exact than any single reading, and without it nothing can be reused. Spend the detail on the unique pieces.
- **A module belongs to the place where it was seen.** A framed window from the facade does not go into a tower that has bare slits. Give each type its own feature row per component (`slit window`, not `window`), and zoom in on every place before reusing one. What stands behind the glass is not invented either.
- Small things stuck onto big ones are lost first: corner turrets, copper caps, coats of arms, hatches in a roof, chimneys. Go through the photo once only for these.
- Battlements: count them around, and measure the width of stone against gap.
Damaged or crooked: see [ruins.md](ruins.md).

**Done when:** the crop passes, no row of this component is `open`, and `## State` in `brief.md` names the finished components.

## 4. Building in parallel
Works when components are separate. Give each subagent:
- the shared origin and axes, its rows of the measurement book, and the solved cameras
- its own scene file, parts and output file (`build_scene.py -- scene tower_n.blend --only TowerN`); types used by all stay in one shared file that nobody changes alone
- one command that builds, and one that renders the overlay with the photo
- a list of what it may not touch, and which neighbour owns each joint: that one writes the relation (`carried_by`, `meets`)
- [plausibility.md](plausibility.md), to apply before handing over

Merge in one place. Then check the joints between components first, and look for parts that two agents both built.

## 5. Assemble
Check the joints between components (roof meets tower, wall meets rock) with `joint:` and `gap:` rows and the close-ups of [plausibility.md](plausibility.md), and the whole skyline again. `gate.py` counts the features of `parts.csv` in the model.

If time or tokens run short, finish fewer components completely and say which remain blockout.
