# Things that give light

A desk lamp, a lamp post, a candle, headlights, a dashboard, a neon sign, a lava lamp, a sword of light. Two things go wrong: the lamp is a white blob that lights nothing, or it lights like the sun. And: **off is a second model state, with its own photo.**

## 1. Look it up
| Question | Where |
|---|---|
| How much light? | lumen on the box or data sheet. Screens, signs and lit knobs: cd/m2 |
| Which white? | kelvin, also on the box; coloured light: from a photo that is not burnt out |
| What gives the light, what only lets it through? | photo with the shade off, or a cutaway: filament, tube, LED strip, flame against glass, cloth, frosted plastic |
| Which way? | all around, or a beam: degrees in the data sheet |
| How does it look off? | a photo of it switched off, by day |
| Between off and on? | dimmer, flicker, warming up, colours, blinking |

To know the order of size, not to copy:

| | |
|---|---|
| [Candle](https://pmc.ncbi.nlm.nih.gov/articles/PMC8261006/table/tbl0002) | 1850 K, some 12 lm |
| Household bulb, [60 W of old](https://www.nap.edu/read/24619/chapter/11) | about 850 lm, 2700 K |
| [Sodium street lamp](https://www.energy.gov/eere/ssl/articles/selected-blue-light-characteristics-various-outdoor-lighting-sources-equivalent) | about 2000 K, some thousands to tens of thousands of lm |
| Screen | 250 to 500 cd/m2 |
| Lava lamp | [25 to 40 W](https://en.wikipedia.org/wiki/Lava_lamp) of old bulb in the foot |

## 2. Build it
- **The source is a part of its own** (`glow`): bulb, tube, flame, chip. Shade, globe and lens are other parts, of a material that lets light through. A lampshade that glows by itself has no bright spot where the bulb is, and no light on the table below its rim.
- `light_up.py lights.json` gives each lamp one switch: an empty with the property `level`. Material, light and export follow it. It works from lumens, refuses a light that is shut in, brighter than a filament, without a photo of it off or without a source for its brightness, and copies a shared material, so that the spare bulb on the shelf stays dark.
- **States can differ in shape**: `hide` and `show`. Several lamps on one switch: one entry, all in `glow`. A car: an entry each for dipped, main, brake, indicator.
- **Exposure belongs to it.** Real lamps next to a render set for daylight look dead. The line `LOOK` gives the exposure for the light level of the scene: some 100 lux in a living room at night, 10 below a lamp post, 100 000 in the sun, where a lamp that is on is hardly seen.

| | Off | On |
|---|---|---|
| Bulb, tube | glass white, grey or yellowish; clear glass: filament and wires | nearly even; at the ends of a tube darker |
| Lampshade | colour of the cloth, dull | brightest near the bulb, light above and below on wall and table, seams and frame dark |
| Lamp post | head and lens seen, often dirty | pool of light on the ground, darkness between two posts, light in mist and rain |
| Candle, fire | wick black, wax rim | flame blue at the root, bright yellow above; the wax below it glows; it moves |
| Lava lamp | wax in one lump at the bottom, liquid clear | bulb in the foot: wax brightest below, darker to the top; the first hour only pillars |
| Neon | pale tube on its holders | saturated tube, much light on the wall behind it |
| Screen, dashboard | dark mirror with fingerprints | even, seldom black; lights face and knobs near it |
| Blade of light (fiction) | only the hilt | core nearly white, colour in the glow around it and on everything near; it grows out of the hilt, not at once |

- **The glow around a lamp is made by lens and mist**, not by the lamp: bloom in the compositor or engine, small, only from what is burnt out. No second shell around the lamp. In smoke or fog: a volume.
- **A light looks bright by what it does**: reflections, coloured shadows, light on hands and faces. Put something near it.
- **Engines**: `lamp: true` adds a real light; glTF carries emissive strength and point lights, and `level`, `lumen` and `states` as extras. Hidden parts and changing materials are the engine's work: write in the report which.

## 3. Check
Two renders from the same place, off by day and on in the dark, each beside its photo. Then: does light come out where it does on the photo, and nowhere else? Is the shade brighter near the bulb? Does the off state look like a thing, not like a hole? Halfway, too, when it dims.
