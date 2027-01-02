# Trees and vegetation, for any place on Earth

**Alike, not copied.** A tree or plant has to be a believable one of its species, age and place. Nobody checks its branches, and hardly any tree has been photographed from all sides. So sources give the species, its sizes and its habit, with some photos of *any* such tree as example; the rest is natural variation. Only a tree that the user names, or without which the place is not recognised, follows its own photo.

A wrong tree gives a scene away as fast as a wrong building. Which species grow there, how tall and where comes from sources about **this** place, never from "castle, so firs" or "temple, so palms".

## 1. What grows here (`species.csv`: `species,type,max_height,source`)
Coordinates and altitude first, then search: vegetation study or management plan of the site or park, national forest inventory, municipal tree register, regional flora, occurrence records (GBIF), ecoregion descriptions. Take the height species reach *there*, not the world record. Include planted and introduced species if they really stand there. Note how the mix changes with slope, altitude and wetness.

Ask for the season, or make it switchable: one forest with a season parameter per species, not several forests.

## Defining vegetation comes first (`landmarks.csv`: `name,x,y,height,species,source,object`)
Before the mass, list what makes the place recognisable: the old lime on the square, an avenue, the lone ceiba in front of the temple, a dark forest edge behind the towers, ivy on a wall, a formal garden, a mown plaza. Collect it from photos, prints and descriptions, and check which things return in most of them. These are always in the model, individually and with the right shape, whatever the budget. Ivy, hedges, lawns and avenues go in `parts.csv` like any other feature.

**A defining tree is an object, not vegetation.** Treat it as a component with its own phases, as [large-subjects.md](large-subjects.md) describes for a tower:
- Rows in the measurement book as `tree_<name>/...`: height, crown width in two directions, trunk girth, height of the first main branches, lean.
- One photo is enough: from it come height, silhouette, lean, stems and the limbs that are seen. A second direction is welcome, not needed; what no photo shows grows as the species does, and that needs no question to the user. In the season shown. Features in `parts.csv`: forked trunk, missing limb, buttress roots, hollow, epiphytes.
- Start from a good asset or generator of the right species, then shape trunk, main branches and crown outline to the photos. The main branches are modelled; twigs and leaves may be scattered on them.
- Compare the silhouette from the side of the photo with `--crop`, tolerance about 5% because foliage has no sharp edge.
- One named object of its own in `landmarks.csv`, never a copy that also stands elsewhere in the scene.

## An earlier moment: reason back from evidence
Today's trees are the starting point only for a model of today. For another date:
1. Dated evidence first: photos, prints, paintings, maps, garden plans, travel accounts, pollen or DNA studies.
2. Then reason back per defining tree: its age from a register, or estimated from trunk girth and species. Younger than the moment shown: leave it out. Older: make it as large as it was then.
3. Ask what people did there: open field of fire around a castle, working yards, orchards, grazing, felling for building. Active places are usually barer than ruins; a jungle covering a temple belongs to the time after it was abandoned.
4. The rest from the vegetation of that region and period.

Such trees get `origin` = `reconstructed` and the reasoning in a `note` column. Present them to the user as plausible, not proven.

## 2. Where they stand and how big (`trees.csv`)
Use the best level available and tell the user which one it is:
1. **Ready-made tree data**: municipal registers, or national sets with position and height (Bavaria offers "Einzelbäume").
2. **Surface minus ground model**, cells of 1 m or finer: `trees.py detect surface.tif ground.tif trees.csv --source s4 --buildings b.geojson` gives position, height and crown width per tree. Sort the rows marked `suspect` with the aerial photo, and the separate list of hits above buildings: roofs, but also trees that grow on them.
3. **Global canopy height map** (Meta/WRI, about 1 m, estimated by AI from satellite images): fine for where forest is and roughly how tall, uncertain for a single tree.
4. **Photos or OpenStreetMap only**: outline of forest and single trees, `origin` = `photo`; heights from ground photos or the species list.

Limits to pass on: standing free, trees are found reliably; in closed forest crowns merge, so the canopy is right while single trees are partly guessed. Small trees under others are invisible from above. Masts and rocks can pass for trees.

## 3. Which species is which tree
- Near-infrared aerial photos or winter images separate conifers from broadleaves. Exact species from above is unreliable.
- Trees close to the subject or the camera: identify them one by one from ground photos.
- The rest: distribute the species of step 1 by conifer/broadleaf, height, altitude and wetness, in the documented proportions. That is plausible, not measured, so say so.

## 4. Fill only what is missing (`origin` = `filled`)
Where the photo shows an open spot, it stays open. People clear trees that threaten walls, block paths or views, and archaeological sites and gardens are usually kept mown. Put buildings, paths, lawns and water in `keepout.geojson`. A filled tree keeps its crown clear of them and is no taller than its measured neighbours. A tree against or on a wall is placed only if it is measured or seen there, with `confirmed: <photo>` in its note; see [ruins.md](ruins.md).

## 5. How they look
Two ways: a good existing asset of the right species with a licence that fits the use, or the generators below. Neither? Take a close relative with the same habit and record the substitution. Several variants and ages per species, scaled to the measured height by at most about 25% (else choose another age), random rotation, slight colour variation. Instances with LODs near, simple meshes or cards far. Shrubs, undergrowth and ground cover by scatter along the same rules.

## 6. The growth plan: for any plant
This skill holds no species and never will. It holds the questions; the answers come from a flora and photos, each time anew. **Find the plan before the shape**, because millions of plants share a few:
1. **Where does it grow from?** One point above the ground (palm, tree fern), a rosette at the ground (fern, agave), a stem that goes on with side branches (conifers), a stem that dissolves into branches (most broadleaves), many stems (shrubs, bamboo), clumps (grasses), creeping or climbing on something.
2. **Do limbs and twigs go the same way?** Both up, both level, or rising limbs with hanging ends. And how are leaves placed on a shoot? Spiral, two rows, opposite, whorls, tufts at the end. Which angle, how close?
3. **What is one leaf?** Simple, lobed, feathered once or twice, fan, needle, scale, blade. Which size, fold, stiffness?
4. **What do young, full grown and old look like**, and in which season?
5. **What does its surface do?** Smooth, ringed, scaly, furrowed, peeling, spiny.
6. **What does it do in its place?** Light, wind, slope, water, grazing, people.
7. **What varies between two neighbours, and how much?** Count or measure five of them on photos: that is `vary`, `fate` and the spread in `random`.

Then the nearest means: a function of `grown.*`; those combined (a shrub is `tree` with many `stems` and no `fork`; an agave a `rosette` with `leaflets: 0`; bamboo several `trunk` with `ring`, each a node, with small `tree` or `rosette` nodes at the rings; a cactus `trunk` with `ribs`, its arms nodes of their own); `scatter` of one blade or flower; or an own part in `parts/` for a cactus, a mushroom, a sunflower, built from the same seven answers, with `seed` as an argument; `_Heap`, `_tube` (with `form` for a cross-section that is no circle) and `_blades` of `grown_parts.py` may be imported there. Do not bend a species to fit the function: when question 1 or 3 has another answer, it needs another part.

## 7. Growing one: `grown.*`
`grown.tree`, `grown.rosette` with `grown.trunk` (palms, ferns, cycads), `grown.leaf`, `grown.stone`; read the top of `grown_parts.py` and of the function. They know how things grow, not what your species looks like. **A species name starts a search; the numbers go in the book, with their source:**

| Look up or measure | For |
|---|---|
| Height, crown width, stem diameter at 1.3 m, first branch, at which age | `height`, `crown_width`, `trunk_width`, `crown_base` |
| Silhouette of a real one, leafless if possible | `profile` (trace it), `leader` |
| Leaf: length, width, shape, lobes (trace one); flat, folded, in tufts | `leaf_length`, `shape`, `fold`, `needles` |
| Leaf area index of the species | `leaves` = index x ground under the crown / area of one leaf. Not found? Most woods have 3 to 6; say it was estimated |
| Palms and ferns: how many leaves, leaflets per side, their size, groups, planes, angles, stalk, spines; feathered or a **fan** | `count`, `leaflets`, `lift`, `group`, `stalk`, `spines`, `fan` |
| Stem: rings, old leaf feet, how many columns; grooves, twist, roots above the ground | `ring`, `boots`, `flutes`, `twist`, `roots` |
| Do thin ends hang? | `upward`, `droop` |
| Ribs, joints, knots, flower heads, number of arms by age | `ribs`, `ring`, or an own part |
| Fruit, flowers, season | `fruit`; winter: the same with `leaves: 0` |

Floras and botanical gardens give most of it, agricultural handbooks more for crops. Two species of one genus can differ completely: check photo and name against each other, garden labels and picture captions are often wrong.

**Perfect trees stand only at the nursery.** What a tree looks like is what happened to it, so give it what fits its place:

| Cause | Evidence | Setting |
|---|---|---|
| Light from one side: edge of a wood, gap, wall behind | neighbours in `trees.csv`, photo | `light: [direction, strength]` |
| Wind | exposed coast or ridge, prevailing wind, other trees there | `wind`: a flag, low and streaming |
| Slope, creeping ground, rock | the terrain | `slope`: starts leaning, rights itself; also `lean` |
| Forked, several stems | photo | `fork`, `stems`, `fork_angle` |
| Storm, snow, lightning, age | photo, age, exposure | `broken`, `dead`, `topped` |
| Limbs it lost long ago | how high the first branch is now; storeys on conifers | `scars`, `stubs`, `whorl`, `sawn` |
| Damp or dry air, shade, rain from one side | climate, photos of trees there | `moss`; `lichen` in bark.py |
| People: pruned, pollarded, lifted for traffic, or never touched | who looks after it | higher `crown_base`; palms: fewer leaves when pruned, `skirt` of dead ones when not |

- **Every stem without low branches has had them.** So there are places where they were. Closing goes [mostly from the sides](https://extension.msstate.edu/publications/understanding-pruning-and-injury-wounds-fruit-trees), so an old wound is a slit or a lens in a swollen ring, wider with every year, with a wrinkle like an eyebrow above it; a young or large one is open, grey, sometimes hollow. Sawn: round and flat, along roads and in parks; torn: ragged, a stump. Clear on smooth bark (beech), nearly lost in rough bark. Dead lower limbs stay longest on conifers in a dense wood.
- **Moss is a matter of water, not of the compass.** First: does it grow on trees there? In a damp wood, a gorge, near the sea in the west of Europe: yes. In a dry climate, on a street with dry air, on bark that peels or on young trees: little or none; then leave it out.
  - Then the side: away from the sun is a tendency, no law. In one wood near Vancouver [54% of the trees had most on the north, conifers 67%, one maple no side at all](https://circle.ubc.ca/handle/2429/54786). South of the equator the south side. Rain from one side, a slope or a stream can count for more: use `moss: [direction, strength]` for what the photos of that place show, and let neighbours differ some 30 degrees.
  - Then the place on the tree: foot and roots all round, the top of leaning limbs, forks, furrows, below a wound that leaks. [Lichen sits higher, drier and lighter](https://ueaeprints.uea.ac.uk/id/eprint/63218/1/Published_manuscript.pdf), often on the other side.
- **Bark** is a material: `bark.make(...)` of `scripts/bark.py` in `surfaces.py`, on the wood. Width and depth of the furrows with something beside them for scale, how long the ridges are, whether they are cut into plates, lines across, patches that fall off; the same species is smooth when young and on thin limbs (`young`).
- **A tree that must be that one tree**: give it its own past, `fate` 0. A defining tree with grooves and roots (old olive, fig): the wood by itself (`leaves: 0`) with a REMESH modifier, and a second node with the same `seed` and sizes whose material hides nothing but shows only the leaves; then sculpt from photos.
- **A wood**: `fate: 0.5` to `1` gives each tree a past of its own, and its own seed by itself. Mix **ages**, not only sizes: seedlings, saplings, full grown, dying, dead standing, fallen, stumps; a young palm has leaves but no stem yet, a young oak is slim with a leader. Give each age its own numbers. Clearings and clumps, not even spacing.
- 5 to 8 different ones per species and age with `source: true`, spread with their own turn and slight tilt: nobody recognises one. Next to the camera all are unique.
- The builder refuses a tree without a past (`fate: {value: 0, unit: ratio, why: ...}` when it really is that perfect), `vary: 0`, and two plants with one `seed`.
- Never the same shape twice in one view, never a sphere of leaves, never a stem straight as a pole unless the photo shows it.
- Leaves need `tags: [two_sided]`, a material that lets light through, and the attribute `vary` for their colour. Cost: a full oak is over a million faces; far ones with a tenth of the leaves three times as large, further away cards.

**Stones** (`grown.stone`): kind of rock first, then photos: broken or rolled, flat faces or lumps, beds (`layers`), size of the largest and the smallest, and lichen side. Every stone its own seed; a scree or river has few large and very many small ones. Hewn blocks: `square: 0.9`. Real cliffs still come from photos or scans: see [surroundings.md](surroundings.md).

**Judging them**: beside photos of other trees of that species, not of the same one: is it one of them? Habit, density of the crown, how twigs end, stem, colour, and does it differ from its neighbours. Trees are no `## Key parts` and need no blind test, unless the scene is about that tree.

**Done when:** `trees.py check trees.csv species.csv sources.md --keep-out keepout.geojson --landmarks landmarks.csv` passes, `verify_model.py ... --landmarks landmarks.csv` finds each defining tree, a top view matches the aerial photo, and a view from the ground is compared with a photo from the same spot. Extra packages: `pip install rasterio shapely`.
