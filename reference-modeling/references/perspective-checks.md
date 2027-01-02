# Perspective checks and simple shapes

Each rests on another rule, so together they catch what one misses. Which one when: the table in [cameras-and-outlines.md](cameras-and-outlines.md). Input and options are in the top of each script.

## Diagonals: middle, division and rhythm without a camera
`crosslines.py face.json --photo photo.jpg lines.png`
The diagonals of a rectangle cross in its real middle, however slanted the photo. So the four corners of a flat face are enough to see whether a door stands in the middle, whether windows follow a division, and where the one behind the tree must be.
- Use it when there is too little for `straighten.py`, and as an independent check on a straightened photo or a camera.
- It gives parts of the width and height. With one size known along the face they become metres in that direction only: status and `method` as for a straightened photo, `reference: <the size>`.
- Look at the picture it makes: do the lines follow sills and storeys? If not, a corner is wrong or the face is not flat or rectangular.
- **A grid in perspective**: `"grid": 0.5` lays squares of half a metre over the face, `"divide": [6, 4]` equal parts when the size is unknown. Draw it over the photo and, with the same `face.json`, over the render from the same camera; then go square by square: what is in C3 on the photo, what in the model? It finds what a glance at the whole misses. Only for what lies in that face: draw another grid for a wall further back. For a round or stepped shape put a few thin grid planes in the scene and render them through the solved camera.
- **A circle in the face** (`circles`): start with the cross, then draw the circle through it. It tests a round window, wheel, clock or knob, and gives its diameter and real middle, which is not the middle of the ellipse. When no size is known but the thing is surely round, it gives width against height of the face. Not for a tower: its outline is no circle in a flat face.
- **Cross ratio** (`lines`): four or more points on one straight line keep one relation on every photo. Needs no corners, so it works for a row of windows, balusters or frets of which the wall runs out of the picture; `at` holds real places when they are not even.
- What it expects at a hidden place is an expectation: status `assumed`, or `analogue` with the visible ones, never `sourced`. An uneven row is a finding, not a fault: build what the photo shows.
- Two or more solved photos? Lines of sight that cross give the place in space, also off the wall: `solve_camera.py --cross`.

## Vanishing points and horizon
`horizon.py lines.json --photo photo.jpg check.png`
For a photo without known points, and as an independent check on a solved camera. Lines that are parallel in reality meet in one point; all level directions share the horizon.
- It finds lines that are wrong or not parallel, a slope that was taken for level, and with two directions at right angles the focal length (use it as `--focal-px`).
- The horizon lies at the height of the camera. With **one** upright thing of known height on the same ground (door, person, published storey) it gives the camera height, the height of other things, places on the ground, and how far beside the camera a wall runs along the street.
- That distance beside the camera is reliable even when the focal length is unknown; a distance ahead is not: the script shows it in the margin. In the book: `estimated`, that margin as `tol`, `reference: <the known height>`.
- Ground must be level between the known thing and the other. Take long lines, far apart, and look at the picture.
- **Do the checks agree?** Diagonals, cross ratio, circle, horizon and solved camera rest on the same clicks but on different rules. If one disagrees, find out which line is wrong before measuring anything.

## Fit a simple shape on the edges
`fit_shape.py tower.json --out fit.json --draw check`
Tower, wing, spire, apse, dome, column, ring? Think of the shape it nearly is: cylinder, cone, ball, dome, box, prism (6 or 8 sides), pyramid, ring, and let the script lay it over the outlines through the solved cameras. Three or four numbers follow from many points, so radius and place come out steadier than from one clicked width.
- It needs a camera for each photo that `solve_camera.py` trusts. Two or more photos from different sides; **three for a box, prism, pyramid or arc**, since on two photos a quite different one can fit as well, and the script then refuses. One photo needs a known radius, a known middle or a rim of known height; else it is refused.
- Points on the left and the right outline, on masonry, not on ivy or a drainpipe. `--snap 6` moves them to the sharp edge nearby. Then look at the drawing.
- **Nothing old is a perfect cylinder.** The shape is the base. The script tells per height how far the real thing lies outside or inside it, and with `"lean": true` how far it leans. Build a departure when it is larger than the margin and seen on the photo, not as random wobble. Does it not fit at all? Then it is a cone, or a stack of storeys: fit each apart.
- **Part of a round shape**: `"arc": 180` for an apse, a half-round tower or (lying down, `"axis": "x"`) a barrel vault; `null` finds the degrees itself, preferably on three or more photos. An arch or handle is a ring with `ends`. Build it with the same numbers: `arc` and `facing` of `native.cylinder`, `sphere`, `torus` and `lathe`.
- **Corners decide.** From three outlines a box can pass for an octagon, and an octagon for a cylinder. Give points on a corner inside the outline, and count the sides on the photo.
- Of a ring seen edge-on the inner outline is hidden: look from above, or leave it out.
- In the book: `estimated`, or `derived` when the camera rests on A or B dimensions; `method`: `camera: north.json; fit.json`. As `tol` the largest of: the margin, the largest departure, and the error in the known sizes behind the cameras (1% there is 1% here, and the margin does not show it).

## Measure places in space
`measure_points.py points.json points.csv`
The same corner on two photos with solved cameras: the lines of sight cross in its real place. So a list of corners with a name becomes a small point cloud in which every point has a margin. This works for a castle and for a guitar on photos from the user.
- Only what you see and can point at exactly, on every photo. **Never add a place from memory or by estimate**: it would look like a measurement, and the check of the model would then confirm a guess.
- Choose what fixes the shape: corners at the foot, eaves, ridge ends, corners of windows, screws, ends of frets. Three photos check each other; with two nothing does.
- `sizes` gives distances between places for the book: `estimated`, or `derived` when the cameras rest on A or B dimensions, `method`: `camera: north.json, east.json`, the margin as `tol`.
- Afterwards the list goes into `clouds.csv` with kind `named`; give `on` the object it must lie on.
- Raising the contrast of a photo helps to see an edge in a dark place. It adds nothing that was not there, and edge detection over a whole photo finds shadows and joints as well: recognise first, then measure.

## Relief: how far does it stick out? Two photos and a sideways step
A single photo hardly shows depth. Two photos of the same specimen do, if the camera moved aside in between: lay the flat part of one on that of the other, and what then still shifts lies higher or lower. The shift is the height. `relief.py` does this for a knob above a guitar top, a frame before a wall, carving, a door set back; and it shows whether a profile is real or painted.

- **Ask the user for it**, it takes a minute: thing untouched, same light, no zoom. One photo, then the camera a tenth to a third of its distance to the side, aimed at the same place, then a third one from yet another place. Turning on the spot gives nothing. One size in the flat part is needed: two screws, a plate.
- It needs one flat part with texture or marks. Nothing flat, or gloss and glass only? Then `solve_camera.py --cross`, or a ruler.
- **Turned or shoved in between?** A person who photographs a guitar often shifts it too. The script sees that against the floor and refuses; draw `thing` around it, so that the floor does not count.
- **Gloss, white plastic, lacquer** leave nothing to follow. Click the same places by hand on each photo: `marks`, eight or more in the plane (screws, corners) and some known to stick out.
- **A photo from a chat has lost its focal length.** Ask for the original as a file. Otherwise `solve_camera.py` on places whose distances are sourced (frets, tiles, bricks): one value per phone and zoom, the mean of the photos. Single photos came out 20% apart, their mean within 2%.
- The margin comes with the answer. At a metre with a 20 cm step it is some millimetre and a half, with 5 cm more than four. A size smaller than its margin is not measured: only the sign may be used, or not even that.
- Two photos check nothing: the result then carries a note. The third must confirm it, else the height is refused.
- Looked up photos are seldom of one specimen in one state. Two of the same model are two things, and are refused as far as it shows.
- `--map` colours every place by height. It tells where to look and what the model should show, and is no surface to build from: thin parts vanish and gloss makes hills.

In the book: `estimated`, method `relief: relief_out.json knob_top; searched: ...`, `tol` at least the margin.
