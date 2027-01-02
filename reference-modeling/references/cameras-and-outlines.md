# Cameras and outlines

## Which tool
| You have | Use | Not for |
|---|---|---|
| A published size | the number | |
| Drawing, or a square-on photo with one known size in the plane of the outline | `trace_outline.py`, then `fit_outline.py`, `fit_curve.py` | more than 10 degrees of tilt |
| Six or more points with a known place | `solve_camera.py`: first, for all below that needs a camera | |
| No known places, but three or more photos of the same specimen, by whoever and whenever | `solve_together.py`: finds the cameras and the places at once; see below | another specimen, photos from one side |
| The same corner on two or more trusted cameras | `measure_points.py`: its place, and sizes between places | round outlines, shadows |
| A flat face, slanted | `straighten.py`; only its corners: `crosslines.py` | round walls |
| Something round or regular, two or more trusted cameras | `fit_shape.py` | free forms |
| Only parallel lines, one known height | `horizon.py` | sizes without that height |
| One edge or width you recognise | `edges.py snap`, with a `ref` at the same depth | finding shapes |

The middle three are in [perspective-checks.md](perspective-checks.md). A round tower without a camera: `edges.py` near its middle, status `estimated`.
A guitar on one product photo: scale from the published body length, trace, fit to the published widths and keep one back. Was the scale read from something nearer, like the fretboard, then `--ref-nearer 15 --distance 1500`: at 1.5 m that is 1%, 4 mm on a body.

## Pick the image
1. Orthographic drawing: scale it from two known dimensions, trace directly.
2. The user's own photos: from as far away as practical with zoom, square to the subject, whole subject in frame, uncropped original, ruler in the plane of the outline. Overlapping photos allow photogrammetry (COLMAP): every part on at least 3 photos and preferably many more, taken from different places, in the same light. Plain or shiny surfaces such as lacquer, chrome and glass often fail.
3. Web photo: check that it is not mirrored. Cropped, with the original size known: give `principal` when solving.

## No usable camera
Common with old or web photos, and the rule for a flat subject seen head-on: a guitar, a door, a dial. Such a photo fits a camera at any distance, so `solve_camera.py` refuses it. **Measure it in its plane instead**: `straighten.py` with five or more places of known position (fret ends, bridge posts, corners), a mask of the straightened picture, then `render_view.py -- straight.json out.png --flat --corner X Y Z --right X Y Z --mask --blend DRAFT.blend` and `compare_silhouette.py mask.png out.png --mm-per-px ...`. Only what lies in that face is compared rightly: a carved top or a headstock that tilts back shifts, by the amount `straighten.py --at` prints. For the rest compare by eye, side by side, with the nearest matching view, and write differences as ratios within the picture (tower width to height, window to wall). Say in the report that this view was not measured.

## Straighten a flat face before measuring on it
`straighten.py photo.jpg east.png face.json --camera camera.json`
A facade seen from the side has its near windows too large and all of them too narrow. Do not read proportions from it as it is. Straightened, one pixel is the same size everywhere, and places and sizes on the face can be read directly: `--at X Y` for single places, or trace and probe the new picture (`trace_outline.py --mm-per-px`, with 1000 / px_per_m).
- What to give it, best first: a solved camera with a corner and the size of the face; 5+ known places on the face; or 2+ level and 2+ upright edges, far apart, for a photo without a camera. The last gives proportions only, unless one distance is known.
- **Only the face itself becomes right.** Balconies, sills, eaves, columns and glass in its reveal are shifted, by the amount the script prints. Measure a window at the edge of its reveal, not at the glass, and do not count the side of the reveal, which you see from this angle and not from the front, as part of the frame. A set-back or protruding part of the building is a face of its own, with its own corner. Not for round or curved walls.
- **That side is useful too: it gives the depth.** Give `--at` its front edge and its back edge; at the back edge the script prints how far something 1 m deeper shifts. Visible width of the side on the face, divided by that shift, is the depth of the reveal; the same goes for how far a balcony or cornice sticks out, with its outer edge. The side must be seen up to its back edge.
- **Light stays that of the photo.** Shadows and highlights keep the direction of the sun and the viewpoint then: never take them over as colour, texture or relief, and do not compare a render with them. A shadow edge is no edge of the building.
- It adds no detail: the far side stays coarse. Look at the millimetres per pixel it prints: smaller differences between two windows are not real. Prefer the photo that is more square to the face when there is one.
- Edges must be level and upright in reality: storey lines, eaves, corners. Not a sloping plinth, a tapering tower or a crooked old wall. Undistort wide-angle photos first; a straight edge that looks bent shows it.
- Keep the original. `solve_camera.py`, `box_px` in the scene and the compare scripts belong to that. A photo that a phone or an editor already corrected is no longer the view of a plain camera: use it as if it had none.
- Status as for any photo: `derived` when the scale rests on A or B dimensions in the same face, else `estimated`; `method` names the photo and says `straightened: east.json`.

## Trace a silhouette
`trace_outline.py photo.png prefix --mask mask.png --plane plane.json`
- Mask: a segmentation model (SAM type) if available, else a polygon placed on zoomed crops, else `--box` on a calm background.
- Scale: `--mm-per-px` for drawings, `--plane` for photos, with 5+ known points in the same plane as the outline. On a guitar body that is the top, not the raised fretboard.
- If the plane, a border or a loose piece is refused, find the wrong point or repair the mask; the options that accept it are for when you have looked and it is right.
- Beyond about 10 degrees of tilt the sides become visible and shift the outline. Take a straighter photo or mask the front face only.
- Openings (sound hole, pickup cavity, window) are traced too, if the mask leaves them black.
- Scaffolding, netting, people and leaves in front of the subject do not belong in the mask. Where they cover the edge, leave that stretch out and take it from another photo. When comparing, pass that area as `--ignore`.
- Reflections, shadows and same-coloured backgrounds pull the edge: look at `_check.png` at full size and fix the mask, not the curve.

## Measure an edge
`edges.py snap photo.png probes.json probes`
You decide what something is, the script only says exactly where its edges are. So first recognise the thing on an enlarged crop, then lay a probe across it, starting and ending just outside, before the next thing begins. Check on the picture that the lines lie on the edges you meant; a background edge a few pixels further looks convincing too.
- **It never supplies shape.** Do not run edge detection over a photo to see what is there: joints, branches, scaffolding and shadows give lines too.
- **Shadow.** A shadow border can be sharper than a real edge. It changes only brightness, runs on across different surfaces, and does not follow the form. Where an edge can be a shadow, the script withholds the size. Say in `not_shadow` why it is an edge only if you have seen that: same place in a photo with other light, visible relief, or the thing ends there against something else behind it (stone against roof). Otherwise measure somewhere else.
- Give a `ref`, something of known size at the same depth and in the same direction, and use the ratio. On a round tower measure near the middle, since things towards the side look narrower. Status is `estimated`, or `derived` when the reference is A or B and in the same plane.

`blender -b DRAFT_model.blend --python-exit-code 3 -P model_lines.py -- camera.json lines`, then `edges.py compare photo.png lines.npz`
Only with a trusted camera. The first list gives the largest fault per object: fix that, then run again. Under LOOK YOURSELF the script does not know; that says nothing about right or wrong. Objects it does not mention are not approved. Change the model only after seeing the place on the photo.

## Fit the trace to known dimensions
`fit_outline.py traced.json fitted.json --length 400 --span 90=320 --span 210=230 --span 330=285`
- Give every published size as `--length` or `--span`, with its position along the axis. An unknown position is itself read from the trace: use the widest or narrowest point.
- A correction above 3% is refused. That means a wrong variant, scale or viewing angle, so look for the cause instead of raising the limit.
- Keep one published size back: `--check 210=230`. If the result predicts it, positions and photo are right.
- Record the corrections in `report.md`; they show how good the trace was.

## Smooth curves: Bezier
`fit_curve.py fitted.json body.json --tol 0.3 --symmetric`, after `fit_outline.py`
A trace is a row of points with the jitter of the pixels in it. A guitar body, volute, dome profile or car side is a few flowing pieces. This script finds them and keeps a corner only where there is one. `native.extrude`, `lathe` and the profile of `sweep` read the file; their `detail` decides the number of points, so all LODs share one curve.
- `--tol` is the error of the trace. Answer what it prints: is there a corner in reality, and does the outline change that often between hollow and round? A bump of half a millimetre passes every size check and still shows in the reflection.
- **Symmetry is always tested**, about any axis, and you must say which it is: `--symmetric`, or `--lopsided "why, on which photo"`. A hole goes with the axis of the whole; a round one becomes an exact circle with its diameter. `--symmetric` makes both halves exactly alike, the mean of the two, and records it; `--allow` is how far they may differ first, by default what the trace explains. More than that is no noise: tilt, mask, a shadow, or a part that really is lopsided. When to use it: [key-parts.md](key-parts.md). Then keep it with a row `symmetry:Part:x`, value 0.
- **Logos and letters do not go this way**: they need straight strokes and sharp corners. Use `trace_mark.py`, see [artwork.md](artwork.md).
- Vault ribs, arches and pickguards are usually compass work: try arcs first, a radius can be checked. Straight and dimensioned parts are built from their numbers.
- **Surfaces (NURBS and the like).** One outline never determines a curved surface. Measure sections and use `native.loft` with `flow: true`, a smooth surface through them, or a mesh with SUBSURF. Blender's own NURBS surfaces have no trimming and become triangles at export, so they bring nothing here.

## Photos by different people, and no known places
`solve_together.py photos.json out` finds where the photographers stood from the places their photos share. Of a castle, a car or an instrument on the web there are usually such photos.

- **Same specimen**, checked: serial number, damage, a repair, the pattern in stone or wood. Photographer, year, camera and light do not matter.
- **Ten to fifteen places** that are truly one place on every photo, near and far, high and low. Zoom in; a pixel or three off is normal. Two known sizes, each with its source: one gives the scale, the other must come out by itself.
- **It may have changed.** Only what stayed the same finds the cameras. A place that does not fit is named `OUT`: moved, or pointed at wrongly. Look at it on every photo before you decide; never leave a place out just to get a pass. A new door, a turned knob: measured from the photos of one time (`when`), and the book says of which state the size is.
- Four photos from round about found the cameras of a made-up building of 10 m within 3 cm, with three unknown lenses and pointing 1.5 pixels off. Real photos bend a little and are cropped: expect some times that. Cropped, and the EXIF gone? The middle of the picture is no longer the middle of the lens: leave that photo out if it does not fit.
- The camera files go to `measure_points.py` and `compare.py`, and sizes to the book as `derived`, method `together: points.csv a-b`; seen on two photos: `estimated`.

## Solve a camera
`solve_camera.py points.json camera.json --tol 0.1 [--focal-px F]`
- Points: 6 or more with a known position, spread over the image and in depth. Computed positions count (fret ends from scale length and neck width at that fret).
- Do not use thin tips (weathervane, finial, antenna) as points: a scan misses them, so photo and scan mean different points. Use the top of the roof cone, corners of eaves, or corners of walls.
- Reading pixel positions from a whole image is imprecise. For each point crop and enlarge the area, draw a coordinate grid on the crop, read the position, convert back, and mark it on the original to check. The user can also click the points.
- Focal length: read it from the photo's EXIF whenever possible (`--focal-px` = focal_mm / sensor_width_mm * image_width_px, in portrait with the short side of the sensor; or pass the 35 mm equivalent as `--focal-35`). It makes the result far more certain. A head-on photo of a flat subject cannot reveal it.
- Check first whether the photo fits the model of a plain camera. Vertical lines that stay parallel although the camera looks up mean a shift lens or a corrected photo: use it for looks only. Undistort wide-angle and phone wide photos first.
- All points in one plane: add `"seen_from"`, because a mirrored photo fits perfectly from the wrong side.
- **Keep 3 or more points out of the fit** with `"check": true`: one at each end of the subject, one low. The camera must predict them. `--tol` says how many metres off is still good enough at the subject; half a percent of the picture can be a metre on a castle.
- **`trusted: false` is for looking only**; the scripts refuse to measure with it. An offset on some parts does not repair it: the error grows along the wall. A row measured through a camera names it in `method`: `camera: north.json`.
- The script rejects cameras it cannot pin down. A low reprojection error alone proves nothing: focal length and distance shift along with a wrong point and hide it. The script leaves out each point in turn. It names a point when all others suddenly fit without it, and says when the camera leans on one point. The point that moves the camera most is often not the wrong one.
- Two solved photos check each other: `solve_camera.py points1.json camera1.json --cross points2.json camera2.json` computes where shared points really are, and finds a position that is metres off although both cameras look fine. Agreement proves no height: both can share an error. Do this for every subject of size L.
- Solve the cameras before detailing. The first overlay from the same camera (`overlay.py photo.png render.png out.png`) belongs with the blockout in phase 4.
- No focal length? Two level directions at right angles give one: `horizon.py`, `square`.
- `camera.json` holds `lens_mm`, `sensor_width_mm`, `sensor_fit` and `matrix_world` for a Blender camera. `trusted` tells whether it may be used for measuring, `rms_px` how exact it is. Do not set up that camera by hand: a cropped photo has its middle elsewhere (`principal`), and a hand-made render then lies beside the photo. `render_view.py -- camera.json out.png --blend DRAFT.blend` renders exactly what the photo sees; with `--mask` on a transparent ground for `compare_silhouette.py`, with `--only Part` one part alone. Note the comparison with `build_scene.py -- scene --checked ID sheet.png --photo p3 --measured photo_mask.png out.png`: the report then tells measured from looked at. The photo must be a source on disk; a render is refused as photo.
