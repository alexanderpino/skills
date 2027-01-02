# Murals, stained glass and other existing images

Murals, stained glass, mosaics, painted ceilings, tapestries, coats of arms, clock faces, signs, inlays, decals, carved panels. These are not materials to imitate but **images that exist**. They are usually photographed well, because people come to see them. Never paint them from memory or fill them with a coloured blotch.

## 1. Find the image
- Search by its own name, place and subject, in the local language, with the maker if known: "<building> Fassadenmalerei", "<church> Glasfenster Chor". Wikimedia Commons, heritage photo archives, museum collections, stained-glass inventories (Corpus Vitrearum), the owner's own site, restoration reports.
- Count them first: each window or field is its own row in `parts.csv` (`stained glass, choir 3rd from left`), with its own photo. Ten windows are rarely ten copies.
- Want: straight on, evenly lit, whole, sharp. Glass: photographed from inside against daylight.
- Licence twice: the artwork (old ones are usually free) and the photo of it (has its own maker). Record both. For distribution use only photos whose licence allows it.
- State: before or after restoration, see [finding-sources.md](finding-sources.md).

## 2. Make the texture
`flatten_image.py photo.jpg mural.png --corners ... --size 2.4 3.1` straightens it to its real size, which comes from the measurement book. Then remove light, shadow, reflections and colour cast, and crop to the true outline (`--shape`), not to a rough polygon.
An artwork on a curved surface is flattened in strips.

## 3. Build it
- **Mural**: base colour on the wall itself, with the roughness and relief of the plaster. It is part of the wall: joints, cracks and fading run through it. No loose panel in front of it.
- **Stained glass**: the image colours the light that passes through, so use it as transmission colour, not as paint. Lead lines and iron bars are dark and raised, not transparent. From outside by day it looks dark and nearly colourless with the leads visible; from inside, or from outside at night with light on, it glows. Compare with a photo of the same side.
- **Relief and carving**: a photo gives colour, not depth. Model large forms, or use a scan. Do not turn the photo's brightness into height: shadows become holes.
- Seen only from far away: the real image at low resolution, still not an invented one.

## If there is no usable photo
Tell the user. Options: ask them for a photo, a description from literature with status `assumed`, a dated example from the same maker as `analogue`, or leave the field empty and named as a gap.

## Logos, lettering, numbers and inlays
These have hard edges, equal strokes and shapes that everybody knows, so a wobble of a tenth of a millimetre shows. Do not trace them like a silhouette. Stop at the first that works:
1. **The drawing itself.** Search `<maker> logo svg`, press or brand pages, Wikimedia Commons, vector PDF manuals and parts lists. **Never draw it yourself: fetch it. Lettering in a typeface: `native.text` with `font: {file: fonts/x.ttf, source: s5}`, the font file with a source that says the maker uses it; any font at hand is refused, under any name. Its `size` is the square of the font, not the height of a letter: give the capital height a row, `check: Logo:y`.** `fetch_image.py <address> refs/logo --mm 42` saves it and writes `refs/logo.json`, ready for `native.extrude`; it also takes a logo out of a page or a pdf. Printed flat on the real thing? Then the png as picture on the surface is enough, and truer. Check that it is the version of this year and model; makers change their logo. `trace_mark.py logo.svg logo.json --width MM`
2. **The typeface**, when it is ordinary lettering: identify it, get the font file, use `native.text` and compare every letter.
3. **The largest square-on photo**, or ask the user for a close-up with a ruler. `trace_mark.py photo.jpg logo.json --corners ... --size W H`: straight edges become straight, corners sharp, parallel strokes parallel. Letters under 24 px high are refused; from 120 px it gets good. LOOK at the check picture: a tip or a second colour that was missed is not always reported. More than one colour: one file per colour, each its own part; a border of even width is the same file with `grow`.

Then `native.extrude` with `logo.json`. Place, angle, height and width are rows in the book: a perfect logo at the wrong slant is still wrong. How it sits also has a source: printed (no thickness, slightly lower gloss), decal under lacquer (edge barely visible), inlay (flush, thin joint), raised or cut metal (`bevel` of `native.extrude`, which catches light). `build_scene.py` refuses a part named logo, lettering, emblem, badge, decal, inscription or signature whose shape comes from no drawing, font or `trace_mark.py`; other names: `tags: [mark]`. It is a row in the blind test of [key-parts.md](key-parts.md).

**Done when:** each image is identifiable next to its photo, sits in its true outline and size, and its licence is recorded.
