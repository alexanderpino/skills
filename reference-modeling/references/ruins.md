# Ruined, weathered, crooked and overgrown

Sizes and counts pass a straight wall of perfect copied blocks. What makes a ruin is what deviates, so deviation gets its own rows.

## 1. Best basis first
1. **Scan or photogrammetry mesh** with a usable licence (heritage archives, open scan collections), or photogrammetry of many overlapping photos. Scale it with a measured dimension and check it with a second one.
2. **Measured elevations or plans** of the present state, then photos per elevation for the broken outline.
3. **Photos only**: status `estimated`, with a person, door or known block as reference. Say so.

A plan of the building as designed is not the present state. Use it as the starting shape, and take away what is gone.

## 2. Record the deviation per component
Rows such as `gallery_w/lean`, unit deg, mm, or `text` with a photo id:
- lean of walls and towers (measured as in [large-subjects.md](large-subjects.md)): turn the node that carries wall, windows and buttresses together by that angle, never their points, and check it with `tilt:Wall:z`
- bulge of walls, sag of roofs and lintels, sunk corners
- outline of the wall head, per elevation, traced
- missing blocks, open joints, exposed core, cracks
- rubble: where, how much, block size
- erosion: rounding of edges in mm, depth lost on carving
- later repairs, permanent props and walkways: they are part of today. Temporary scaffolding is not, unless the user wants it

Give each component its state. At one site a cleared temple can stand next to an overgrown one.

## 3. Build
- Build the intact shape, then deform and break it to the traced outline. In the scene the intact row stays one `repeat`; what is gone is `skip`, what differs gets `also` or `nudge` under `except`, each with its photo.
- Block courses follow the photo; joints do not run on through a crack.
- Copy only blocks and ornaments that are really the same and intact. Make several worn versions; the broken pieces that catch the eye are made individually.
- Rubble comes from what is missing: same stone, same block size, lying where it would fall.
- Carving: real relief close by, a scan or height map if available, otherwise normal maps at a distance. Repeating one carved panel along a gallery shows at once.
- Never a perfectly straight edge or evenly spread damage.

## 4. Trees and roots on masonry
A tree that grips a wall is a component of the building and of the vegetation at once: own rows for trunk, crown and root spread, photos from several sides, own object, listed in `landmarks.csv`. Record where the roots touch, what they follow (joints, ledges, door frames), and which stones they pushed aside. Shape the roots along the built wall, so they lie on it and neither float nor cut through; a `gap:Roots:Wall` row with value 0 checks the contact. For height data, look in the `_on_buildings.csv` list of `trees.py`.
Moss, lichen and stains go in the material book, with their place: north side, base, below ledges.

**Done when:** lean, wall head and missing parts have been compared per elevation, no two neighbouring blocks or panels are recognisable copies, and roots rest on the stone in close-up.
