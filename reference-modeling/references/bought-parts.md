# Parts that are sold separately

Most made things are put together from parts of other makers: tuners, bridges and pickups on a guitar; tyres, rims, lamps and a steering wheel on a car; hinges, locks and taps in a house; screws, bearings, switches and plugs everywhere. On a photo of the whole such a part is a few dozen pixels. Sold by itself it has sharp photos from all sides, a type number, and often a dimensioned drawing. **So never read a bought part off the photo of the whole: it is a small subject of its own, with its own sources.**

## When: judge each type once, at the closest view that will be delivered
- **Own search**: a key part; or touched, moved or opened; or larger than about 1/20 of the picture height; or it fixes a fit or the scale.
- **Standard only**: smaller, but its size shows: screw, plug, bearing. One source, no photos.
- **No search**: a few pixels, hidden, background. Never for a key part.
- Number of copies decides the order, not whether: 200 roof tiles are one type and one search, and worth it because their pattern covers the roof.
- **Budget**: about 6 searches or pages per type. Size S: often the subject itself is the bought part. M: the 3 to 5 most visible ones in full. L: only in components seen close, one search for the whole subject.
- Budget spent and still not complete? Usual: sizes are found more easily than drawings or photos of all sides. **Keep the type you know**, name the gap, go on, and ask the user once for all gaps together.

Do it in phase 1, before the book. Write it in `parts.csv`, one row per feature: `component,feature,count,seen_in,object,state,note,product,product_src,moves` (what each column holds: [large-subjects.md](large-subjects.md) section 2). Holes and other openings are features too: `object` is their name in the scene, and they are counted by what they cut away.

| `product` | `product_src` | `note` |
|---|---|---|
| `Acme T-200` | its own sources: something that proves its shape, and what two shape-defining rows in the book about this part rest on (`guitar/tuner housing`) | |
| `like Acme T-200` | the same, for the nearest one found | what differs on the photo |
| either of these, not complete | what there is | `gap: no photo of the back; searched: maker's site; second-hand offers` |
| `standard: M3 DIN 7985` | one source | |
| `minor: 2 px in the closest shot` | | |
| `own`, or empty | | why, when such a part is usually bought |
| `unknown` | | `searched: <where: which words>; <where: which words>`. In a csv use ; between them, or quotes |

`check_parts.py` checks it at the gate and at the end; what is `like`, `unknown` or a gap is shown to the user.

## Finding out which one it is
1. The specification of the whole names its parts: "hardware", "tyres 195/65 R15", "tuners by". Order pages, service manuals, exploded views and spare part lists give type numbers.
2. What stands on the part itself: name, number, size code, on an enlarged photo or a second-hand example.
3. Count and compare features with the maker's range: number of screws and where, shape of the button, ratio, number of spokes, tread pattern. Three features **that differ within that range** agree, and none contradicts? Then it is that one; else `like`. A size that every part of its kind shares proves nothing: dozens of rims have the same diameter and bolt circle.
4. Owners' and restorers' forums, for older things: which part was fitted in which year. Second-hand examples often have replaced parts.
5. Is there a standard? A thread, tyre size, bearing number, plug, tile or timber size fixes most dimensions, without the maker. It fixes the envelope, not the look: the size of a tyre says nothing about tread and lettering. Tyre and rim are two products, two rows.
6. **Not for sale?** Handmade, old: `own` is not the end, go to [analogues.md](analogues.md). Military and industrial: stock numbers and parts manuals first, then museum examples.

## Its own sources
- **The maker's drawing or sheet** (often a pdf with hole distances): rank A, also when a shop hosts it, as long as maker and type stand on it. LOOK at the drawing: read as text it is a row of loose numbers, and you would guess which is which. Not visible? Use only sizes that a text names.
- **Read what a number is**: nominal, largest allowed, with packing, the hole or the part itself. Official and wrong is possible: a tyre maker's table gives the largest diameter in use, not that of the tyre.
- The maker's own CAD file (STEP, DXF) is a drawing too: take sizes from it, or load it as a part if the licence allows. A model by a hobbyist or from a 3D shop is somebody's model, not evidence.
- Photos of the loose part: front, side, back, underside, and mounted. Get them with `fetch_image.py`. Refused, or no network from the shell? Collect the addresses of all parts and ask the user once to save them; go on with the sizes meanwhile.
- Shops as in [finding-sources.md](finding-sources.md): their sizes are a lead until the maker or a scaled photo agrees.
- The right version: left or right, colour, with or without locking, current or of that year.

## Building it
- One `type` in the scene per product, in real size, in its own group; all copies are instances. Finish and compare it **by itself** beside the photos of the loose part, at full size, before it goes on the subject.
- Split it the way it is made: housing, shaft, button, washer, nut, screws. An exploded view shows the pieces a photo hides.
- **Where it meets the subject both must agree**: hole distance, shaft and hole, seat, thickness of what it is clamped on. Those get rows with a `check`. It does not fit? Then it is another type, or the subject is measured wrong. Settle that first; do not scale the part to make it fit.
- A part with a published size is also the best ruler: use it to scale the photos of the whole.
- What moves on it (button, string saddle, wheel, lever) has its range in the same sheet.
- Settings and wear come from the photo of the whole: how the saddles stand, which way the buttons point, how the tyre has worn.

**The gate asks both** of every part with a make and type, also `like`: it is built from more than one piece or from an outline of its own, never one cylinder or box (`own` and `unknown` are not asked, and stand in the report); and it was compared with a picture of the loose part: `build_scene.py -- scene --checked Tuner sheet.png --photo s7`, where `s7` stands in its `product_src`. One copy is enough for all.

**The list is approved with the book:** copy `parts.csv` to `parts.approved.csv`. After that `gate.py` refuses a part that is new or gone, another count or object, and a row that became `minor`, `own`, `standard` or `left_out`, until the user has seen it. Identifying a part later, `state` and `note` are free.

**Done when:** `check_parts.py` passes, and each bought part was compared with photos of the loose part itself.
