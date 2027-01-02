# Things that cannot be right

For the builder after each component, and for the reviewer. An open question such as "does this look good?" rarely brings up a crooked joint, and small faults disappear in a view of the whole. So ask specific questions about close-ups.

**An oddity is a question, not a verdict.** Look at the photo of that spot. If the photo shows it crooked, it stays crooked: real buildings and worn objects are. If the photo shows it straight, it is a fault. If no photo shows the spot, it becomes a question for the user. Never straighten something because it usually is straight. The reverse holds too: a difference smaller than one pixel of the photo is an error of reading, not a feature. Then equal is the simplest answer.

## 1. Measure what can be measured
| Suspicion | Row in the book |
|---|---|
| Gutter, eave, coping, trim or binding does not follow its neighbour | `joint:Gutter:Roof`, value 0, `tol` = visible gap allowed. Measures along the whole length and tells where it is widest |
| Part floats, sinks away or pierces a roof | none: `build_scene.py` reports it for every part. In a model from elsewhere `gap:Chimney:Roof`, value 0 |
| Rows of brick or stone run at a slope, or differ in height from wall to wall | `courses:Wall`, value 0, unit deg, `tol` 0.5 |
| Wall or post is not upright | `tilt:Wall:z` |
| Moving part passes through something | `moves:...` |

Add these rows for every joint that is visible at the closest viewing distance. Patterns made by nodes without UVs cannot be measured; look at those.

## 2. Look at the places where faults sit
Make a close-up of each kind of joint, at least 800 pixels wide, once grey in raking light and once with materials. Views of the whole are scaled down, so a gap of 5 cm in a castle is invisible there. Places: ends and corners of every edge, where three parts meet, around openings, the foot and the head of every wall, the spot a script reported, and the first and last copy of every row.

Answer per close-up with **yes, no or cannot see**, and for each "no" the place in pixels:

**Joints and edges**
1. Does each edge touch what it borders over its full length, without a slit, step or overlap?
2. Do edges that meet at a corner end in the same point and at the same height?
3. Do ridges, hips and valleys run to where the roof faces really meet?
4. Is anything floating, sunk in, or passing through something else?

**Patterns**
5. Are rows level, and do they go on around the corner at the same height?
6. Do joints avoid running on in one vertical line where bricks should overlap? Is one brick the right size next to a door?
7. Does a pattern stop at a real edge, instead of running on across two parts or being cut mid-stone at an opening?
8. Do wood grain, tiles and planks run in the direction in which they would be made and laid?

**Does it work?** (what can be calculated goes in `rules.py`: a balcony far below its door is then refused before anything is drawn)
9. What carries this? Follow every balcony, arch, turret and beam to the ground.
10. Where does the water go? Roofs slope outward, gutters lie lowest, sills stick out.
11. Can it be used? Doors reach a floor, stairs arrive somewhere, steps are equal, handles are within reach, a hinge is on the side where the door turns.
12. Can it be made? Thickness of glass, walls and sheet; no razor edge or paper-thin wall in view.
13. Do windows fit the storeys behind them, and chimneys the walls below?

**Copies and light**
14. Are things that should be equal really equal, evenly spaced and in one line? And are things that differ on the photo not equal here?
15. Does something flicker, show through or stay black? Is a shadow missing where something stands on the ground?

Questions per kind of part (windows, wheels, feet, eyes) are in [key-parts.md](key-parts.md). For an object or animal, take the questions that apply and add its own: strings run over the nut and the saddle, wheels touch the ground, left and right match unless the photo says otherwise, joints bend one way.

## 3. What to do with a "no"
Write it in `report.md` as: place, what is wrong, what the photo shows, action. Correct it where it belongs ([build-structure.md](build-structure.md)): in the book, the scene or the part. In a `type` it then changes in every copy. After the fix, make the same close-up again.

**Done when:** every visible kind of joint has a close-up, no question is left on "no" without an explanation from a source, and "cannot see" is listed as unchecked.
