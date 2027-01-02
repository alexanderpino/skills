# Materials (PBR)

Correct dimensions with guessed surfaces still look like plastic. The rule is the same as for shape: sources decide. "Wood, red" is a guess; "nitro lacquer over flamed maple, burst faded at the edge" is an observation.

Existing images, such as murals, stained glass and signs: see [artwork.md](artwork.md).

## 1. Material book (`materials.csv`)
One row per material, columns at the top of `check_materials.py`. Example:
`Top,nitro lacquer over flamed maple,texture,0,0.05-0.3,1,430,"edges and arm contact dulled, fine swirl scratches",p3 p7,open,,`

**The colour is read, not chosen.** `sample_colour.py sources.md p3 X Y W H --white X Y W H` reads an evenly lit, clean box on the photo and takes the colour of the light out with something white or grey beside it. It prints the hex and the words for `note` (`sampled: p3 ...`); `check_materials.py --final` reads the box again and refuses a hex that has another hue, and one that has no such note. A published value for the substance goes in as `table: s4`. A photo is no measurement of lightness: judge that against a material you know. `uniform:` names the photo that shows the surface without variation.

For each material find:
- **What it really is**: substance, finish, age. Spec sheets, restoration reports, conservation studies.
- **Close-up, and a photo in raking or reflected light.** Roughness only shows in how highlights spread; a photo in flat light hides it.
- **Finish, per part**: is the surface closed and smooth, or do pores, grain or brush lines come through? High gloss, satin or matt? Grain that shows through a smooth lacquer gives a model away, and so does the reverse.
- **Dark on dark, or white on white**: a black body, plate, knob and chrome differ in gloss, not in colour. Find a photo with a reflection across them and give each its own roughness. Do the borders show on the photo, then they show here; do they vanish there, then do not add them.
- **Real scale**: grain, weave, stone or brick size in mm. Wrong scale is the quickest way to a toy look; for gravel and grass check the size of one stone or blade against a door.
- **Relief depth**: what is geometry, what is displacement, what is only a normal map.
- **Where it changes and why**: hands, edges, water runs, sun, soot, repairs.

## 2. Values
- Base colour is the colour without light. A photo contains light, shadow and white balance: correct it with a grey card or a known colour in the picture, remove shading, and do not use it directly as a texture.
- Measured tables such as physicallybased.info give base colour and index of refraction for common substances. They give clean material, not yours: compare with the photo.
- Non-metals about 30-240 sRGB, bare metals about 180-255; other guides say 10-240 and 170-255. Titanium and very dark coal or rubber lie at the edge, so let the measured value of the substance decide. Metal is 0 or 1. Paint, rust, patina and thick dirt are not metal, also when metal is underneath; use a mask.
- Roughness varies over the surface. One flat value is the plastic look. Read the range from photos: polished where it is touched, dull where it weathers.
- Colour maps are sRGB; roughness, metal, normal and height are Non-Color.

## 3. Layers
Many real surfaces are two layers: lacquer over wood, varnish over paint, wax, water film. Use the clear coat for the top layer with its own roughness and its own scratches, over a rougher base with its own relief. Wood with figure (flame, quilt) shifts with the light: anisotropy or a second normal map, not painted stripes. Also: thin leaves and marble let light through, velvet and moss have sheen, brushed metal is anisotropic.

Colour choice by the user: keep grain, wear and coat fixed and change only the colour layer. For glTF, use material variants or a tint mask.

## 4. Wear and dirt
Each kind has a cause and therefore a place: edges and handles wear, recesses collect dirt, water leaves streaks below ledges, moss grows where it stays damp, the sun bleaches. Copy positions from the photos. Even wear everywhere looks generated.

Large surfaces also need slow variation over metres, or tiling shows.

## 5. Judge each material alone first
Render it on a simple patch of the model: under neutral light, under light like the photo, and in raking light, at the closest viewing distance. Put it beside the photo, save the image in `compare`, and write the largest difference before setting `state`. Fix scale first, then roughness, then colour.

Textures from libraries need a usable licence, and are a starting point: adjust scale, colour and wear to the photos. If a material tool is connected (for example MaterialCraft, TextureCraft or Substance), use it for the maps.

**Done when:** `check_materials.py --final` passes, `verify_model.py --materials` finds no difference between book and model, and every material has been judged next to its photo.
