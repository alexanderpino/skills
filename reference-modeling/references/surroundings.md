# Terrain and surroundings

Import measured data; sculpting real terrain from memory is guessing. Use a terrain or geodata skill if one is available.

- Best first: national or regional open data (AHN in the Netherlands, the Bavarian survey agency); global elevation such as Copernicus GLO-30 with OpenStreetMap; photogrammetry. State the level reached and its accuracy.
- A DTM is bare ground, a DSM includes trees and buildings; check which one it is, so objects are not placed twice. GLO-30 is a DSM.
- Heights refer to a vertical datum. Record it per dataset and convert before combining, or the subject floats or sinks.
- Download only the tiles within the agreed radius, crop them, and lower the resolution further out. Work in rings: finest data around the subject and wherever the camera comes close, each ring outward coarser, edges matched so no gaps show. Report the size first when it exceeds about 500 MB.
- One projected coordinate system in metres, local origin near the subject, offset recorded. Record capture date and licence, including required attribution.
- Heightmaps cannot hold overhangs or vertical rock: model nearby cliffs from photos or point clouds.
- A fine surface model (20 to 50 cm) also contains the subject: roofs, towers and ridges can be measured in it. Check whether it comes from laser scanning or from aerial photos; the latter rounds off edges and thin spires.
- Trees and shrubs: [vegetation.md](vegetation.md).
- An orthophoto places forest, rock, paths and water; at eye level use materials and vegetation.
- **An orthophoto as ground texture contains everything that stood there**: tree crowns, cars, roofs, and their shadows, lying flat. With your own light the shadows then point two ways. Under every tree, house and shadow, replace it by ground material (grass, soil, gravel) using land cover, tree crowns and building footprints as mask. A dark blotch without a tree is either removed or gets its tree.
- **Water** is its own surface, cut to the shore line from map data, at a sourced level. Lower the bed below it, so the terrain runs clearly under the surface and away from it at the shore. One large water plane under the terrain pokes through in every hollow as blue splinters. Look from above with water in a bright colour: it may show only where the map has water. Ponds, moats and streams each have their own level.
- **Transitions** between ground types follow a real edge (kerb, wall, path) or a soft mask with noise. Hard edges along terrain triangles look torn.
- **Other buildings**: position and height from building data. Give them at least roof and wall colours from the aerial photo and plain windows; white boxes are placeholders.
- Detail falls off with distance. Neighbouring buildings seen up close follow the full phases.

**Done when:** the subject's footprint and base height match the data, and renders from the allowed viewpoints are compared with photos.
