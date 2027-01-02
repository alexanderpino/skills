# Clothing: costumes, outfits, uniforms

As its own purpose (`clothing`), or as the people in a game, image, event or any other purpose. Works for any style: a period, a writer's world, a genre, a brand, a party, a team.

## Ask or find out
Who (men, women, girls, boys, which professions), for what (to wear, to draw, a character in a game, a film), which year and place or which invented world, which class and occasion, season. To wear: sizes, budget, hire, buy or make, how long and doing what, outdoors or in, skin or movement needs. Set `brief.use` to `wear` or `draw`.

Research the professions first: that is where memory is most often wrong. Then children, then the rest.

If the user names a few people, deliver those. If they say "the people of this world", cover the range: men, women, girls, boys; poor, middle, rich; and the 3-5 professions that make this place recognisable. Put them all in `brief.people`; the checker makes sure none is forgotten.

## How professionals proceed
Costume designers start from the story: who is this, what do they do all day, what can they afford. Then a **breakdown** (who needs what, when), a research file from paintings, photographs, museum pieces and written descriptions of the time, **silhouette first**, then fabric and colour, then details, a fitting, and finally **ageing**: new clothes look like a costume.

**Look at dated images.** One per person if possible: a photograph, print or painting with a year and place, or a museum piece. Record it as `viewed`. If the session can't show images, the card says that none was seen; put the 5-8 pictures the user should open first in `open_questions`, with links. A source from another year or town makes something `plausible`, not `documented`: say which distance you are bridging.

1. **Date it exactly.** "Victorian" spans 64 years; skirts, hats and uniforms changed every decade. Write the year on the board.
2. **Silhouette carries the period, details carry the person.** Shoulder, waist, hem and hat in outline must already say when and who.
3. **Dress from the inside out.** Undergarments make the shape.
4. **Show rank and work.** Same garment, different cloth, fit, age and cleanliness. Ask what the job does to clothes: soot, chalk, blood, flour, rain.
5. **Children by age.** They are seldom small adults: hem length, hand-me-downs and room to grow tell the age. Dress them for what children do; nothing that sexualises.
6. **Group by colour.** One family of colours per class, trade or side; the main person gets what nobody else has.

## Professions
For each one asked (police, fire service, doctor, teacher, nurse, baker, judge, whatever it is) find out, *for that year and place*:
- Did it exist, and was there a uniform at all? Often the answer surprises: many trades were known by an apron or a tool, not by a uniform.
- What is the one sign by which people recognised them?
- What did rank change?
- Who did this work: men, women, both? Historical fact and the user's wish may differ; for an invented or modern world choose freely, for a period say what you changed.
- What do we wrongly expect, from films or from a later period? Put it under `avoid`.

Good sources: museums and archives of the service itself, costume societies, period prints and photographs with a date, regulations, dress historians. Film stills, costume shops and fan pages show the cliché; use them only to know what people expect.

In an invented genre, ask how the work would be done there and let the clothes follow: what does a firefighter fear in this city, what does a teacher carry?

## Parts
`clothing` rows: `who` (as the user called them), `role` (what they do, class, age), `when` (year, season, occasion), `silhouette` (readable as a black shape), `garments` (outside to inside), `fabric`, `colour`, `head`, `shoes`, `carries`, `wear`, `difference` (the one thing you know them by), `avoid` (the usual mistake), `outer` (what goes over it in cold or rain), `practical`, and `image` (a cut-out of that one figure).

`breakdown`, the maker's list, one row per garment: `who`, `garment`, `certainty` (documented, plausible, invented), `from` (borrow, hire, buy, make, own), for borrowed things `lender` and `alter`, `number`, `fabric` with metres, `fastening` (real, or hidden velcro for quick changes), `washing`, price. `shopping` holds the totals and a cheap version. Someone in a public-facing role (usher, guide, steward) must be recognisable as staff and able to move, see and be heard.

Image of kind `figure`: everyone side by side on one ground line, children to scale, silhouettes different enough to name them in black. Then the same line-up in black (`silhouette`) and from behind (`back`).

To draw them, build each figure from the same skeleton, in head heights: an adult is 7.5 heads, a child of eight about 6.5, of four about 5. `assets/figures.py` in this skill is a working starter: front, back and black from one description per person; copy it and replace its people. Draw the body first, then each garment as its own closed shape from inside to outside, with hem and shoulder width from the sources. Same code, other numbers per person. Then turn everything black as a test. Principles must include Silhouette, Rank, Material and Comfort. For a game also write in `practical` what moves (cloth simulation), what is shared between characters (base layer, role layer, accent), and how it reads at camera distance. To wear: where to buy, hire or make it, a cheap version, and washing.

## To be worn on a stage or at an event
Plan it, don't just draw it: number of performances and spare shirts; fitting dates, children last because they grow; rehearsing in the real shoes; heat, rain and mud; a pocket for the microphone pack; quick changes; a repair kit and who irons. Put this in `steps` with weeks counted back from the first day. Look up prices for the most expensive lines: keep 3-4 web calls for it. Borrowing from a society, family or another group is often the best costume: ask early, photograph, return clean.

## Care
- **Weapons as part of a costume** (sabre, truncheon, rifle): a fixed prop without blade or mechanism; look up the local rules for carrying it in public and tell the organiser.
- **Official uniforms of today.** Design the look freely for fiction, games and costume, but invent the badges, names and insignia. Don't help make a working copy of a real police, military or medical identity that could fool someone; in many countries wearing one is an offence.
- **Dress with a meaning** (religious, traditional, mourning, military honours): find out what it means and who wears it, from that community's own sources. Not as decoration.
- **Safety:** children's costumes without cords at the neck, flammable capes near candles, or masks that block sight. Real protective clothing is a matter for the employer and the standards, not for a style guide: give look and colour, not protection claims.

## Writing style
For makers: garment names with a plain explanation the first time. For wearers: what to put on, in order. For game artists: silhouette and layers first.

## Check
- Turn all figures black: can you still say who is who, and when it is?
- At ten metres, or in the dark with only their own lamp: still recognisable?
- Is anything there that did not exist yet?
- Would a stranger pick out each profession in two seconds?
- Do rich and poor differ in more than dirt?
- Could they do their work, sit down and get through a door in it?
