# Faces

A face is judged in a glance, and by everybody. This page is for a face that is seen well: on the picture an eye is more than about ten pixels wide. Further off, the four questions in [people-and-poses.md](people-and-poses.md) are enough.

## 1. Where does the head come from?
**Shape first.** What makes a face look real is [mostly its shape](https://ls7-gv.cs.tu-dortmund.de/publications/2015-stylize.pdf); fine skin on a wrong shape is what makes it eerie. In this order:

1. **A model made from scans of people.** Their movements are measured too: jaw, cheeks and wings of the nose go along by themselves. `make_head.py` builds one with skin, wet eyes, lashes, brows and hair, from [ICT-FaceKit](https://github.com/ICT-VGL/ICT-FaceKit) (MIT licence). The user downloads that; ask him.
2. **A head that the user has or buys**, with movements as shape keys.
3. **A parametric body** (MakeHuman, MPFB). Good for figures at some distance. Close up its cheeks, lids and mouth stay a doll's, whatever is done to them; tell the user.

`make_head.py` gives a head and a bust. The collar hides where it meets a body. `person` is a number: another one for everybody in the scene, and nobody who exists.

## 2. The muscles move together
Not "corners of the mouth up". Pixar's Lasseter, after the Disney animators, [describes](https://www.evl.uic.edu/aej/527/papers/lasseter.pdf) a chain:

- **Smile**: corners up and out → cheeks pushed up and forward → they press against the lower lids → the eyes narrow. The brows stay where they are: a trace down at most.
- **Surprise**: brows up → forehead folds, upper lids up; the jaw drops → the cheeks get longer.

A still upper face above a moving mouth is what [people find uncanny](https://vbn.aau.dk/da/publications/facial-expression-of-emotion-and-perception-of-the-uncanny-valley), and so is a [mouth that does too much](https://core.ac.uk/download/301021725.pdf).

**Look at the photo per muscle**, in the numbers of the Facial Action Coding System, and write strengths from 0 to 1, his left and his right:

| | |
|---|---|
| Brow | 1 inside up, 2 outside up, 4 down and together |
| Eye | 5 upper lid up, 6 cheek up, 7 lids tight, 43 lids down |
| Nose, cheek | 9 nose wrinkled, 10 upper lip up, 13 cheeks blown up |
| Mouth, jaw | 12 corners up, 14 corners in, 15 corners down, 16 lower lip down, 17 chin up, 18 pursed, 22 turned outward, 20 stretched, 23 tight, 24 pressed, 25 lips apart, 26 jaw down |

To know where to look, not to copy:

| | Usually together |
|---|---|
| Glad | 12, 6, a little 7; more of it: 25, 26 |
| Roaring with laughter | 12 and 6 full, 7, 26 nearly full, 25, lids almost shut; head back and aside; upper teeth in view, the lower ones behind the lip, tongue low |
| Polite | 12 alone, small |
| Sad | 1, 4, 15, 17; lids a little down |
| Surprised | 1, 2, 5, 25, 26 |
| Afraid | 1, 2, 4, 5, 20, 25 |
| Angry | 4, 5, 7, 23 or 24 |
| Disgusted | 9 or 10, 17, a little 7 |
| Tired | 43, everything else slack |

**What happened, and how long ago?** (`when`) A feeling runs its course, and each moment is another face. Anger is fierce at first, then tight and fixed on something, then tired or disappointed, or hidden: nearly blank but for the mouth. People [scowl in only some 25 to 30%](https://www.apa.org/monitor/2020/10/behind-smile) of their angry moments. So the tables say where to look, the photo decides. In a group not everybody is at the same moment.

**The peak belongs in motion.** The same laugh with a frown was judged [more malicious on a still than on film](https://pmc.ncbi.nlm.nih.gov/articles/PMC4235269). On a head alone take the moment before or after it. On a still in a scene it can work, if the whole body goes along and the cause is in the picture (`scene`).

Most of the time a face does nothing big: 43 at .1, lips just closed or a trace apart, eyes on something.

**Joy sits in the eyes.** A roll below the lower lashes, the lid pushed up, wrinkles outward from the corner, a small bright spot high in the iris. A smile whose eyes only narrow looks sleepy or sly.

**The head is never straight**, but in the dentist's chair. Somebody who laughs throws it back or aside, who listens tilts it, who is sad lets it hang, who is startled draws it back; the chest goes one way and the face another, and the eyes stay on their point. `head`: tilt, turn and nod, read off the photo; the script refuses a head as good as straight without a reason.

**`pose_face.py face.json`** sets it. It refuses a smile without cheeks, an expression in one half of the face, muscles that pull against each other and a stare; keeps the lids off the eyeball; draws the folds where the skin is pushed together; brings teeth, brows, lashes and hair along; and reports in millimetres.

| Measured | |
|---|---|
| Corner of the mouth, four smiles from small to widest, [100 people scanned](https://katalog.lib.cas.cz/KNAV/EdsRecord/cmedm,36171175) | 9.2, 11.4, 13.5, 16 mm |
| Left and right | small differences; posed smiles were [not more uneven](https://pmc.ncbi.nlm.nih.gov/articles/PMC2668537) than real ones. Some hundredths, never a crooked mouth for the sake of it |
| Upper lid when the eye looks up or down | goes along [about as far](https://pmc.ncbi.nlm.nih.gov/articles/PMC10525066) as the eye |

## 3. What gives it away
**Not beside a photo? Then not finished.** Cut the same expression out of a real picture at the same size and lay the render next to it. That showed in one look what no rule had: in a laugh the lips get thin and taut and the corners stand high; full lips made it a grimace. Snapshots at a table showed three more: in a real laugh the eyes are dark slits with hardly any white; the teeth are one yellowish band and not separate white blocks; the head leans. `seen_in` names a photo that was really looked at.

**Which photo? Nobody posing.** Studio portraits, school photos and stock pictures show a smile on command, held too long: often as creepy as the model. Look for a moment that nobody asked for: a frame of film, a family photo at the table, sport, somebody listening to a story. Take two or three frames, just before and after the peak. Smiles on command came out [wider and faster](https://pmc.ncbi.nlm.nih.gov/articles/PMC2668537) than spontaneous ones in the same people: so smaller, unless the photo shows otherwise. A posing person asked for (a portrait, an advertisement)? Then a posed photo is right.

Look at it large, from the front, three quarters and the side, beside the photo:

- **Eyes** come first: two dots and a dash are already a face, and whoever looks at a person looks there. Render them apart, large, before anything else, and ask: does he look at something, and is he awake?
  - The upper lid covers the top of the iris by 1 to 2 mm, the lower one just touches it. White below the iris is somebody who gazes up into nothing; a lid on the pupil is somebody who has not slept. `pose_face.py` measures both and refuses them.
  - **Eyes and mouth tell one story.** Laughing eyes are narrowed from below, by the cheek; from above alone (43) they are sleepy. The lower lid comes up to the iris, 2 to 3 mm, and leaves the pupil free, but in a roar. Cover the mouth on the render and ask what the eyes say; then cover the eyes.
  - A bowed head does not look up into the camera: down and aside, or lift the head. Look and head tell one story.
  - The pupils stand [about 5 degrees](https://pmc.ncbi.nlm.nih.gov/articles/PMC4341357) further out than the look. Aimed straight at the point, they squint and he stares through you. `pose_face.py` does this; do it yourself in an engine or with eye bones.
  - A dark line of lashes on the upper lid, a dark rim around the iris, and one bright small spot high in it: a window or soft lamp from above and beside the camera, a third as wide as it is far. A broad dull reflection over the pupil makes the look empty.
- **The look.** Both on one point at a real distance (`look`). Is it a person he looks at, then the head goes most of the way; eyes further than some 15 degrees from the middle look sly. The pupil is black, wide indoors (`pupils`). White that is not white. The iris lies behind a clear, wet front; without a reflection of a window or lamp in it the eye is dead. A small one, high in the iris: over the pupil it makes the look empty. In a real-time engine also a soft shadow below the upper lid and a wet edge on the lower one: a path tracer makes these itself.
- **Brows** sit low and close to the eye, on men nearly flat. High brows, or an inner end that stands up, make any smile worried.
- **Teeth.** Warm and yellowish, more so toward the gum, darker toward the back. They touch; light gaps make a set of dentures, and so do blocks of one width: the upper front ones are [8.7, 6.8 and 7.8 mm](https://pubmed.ncbi.nlm.nih.gov/25858215/) wide, counted from the middle, the second a little shorter, the third with a point, corners rounded. Hardly any gum in view, and hardly any black between the teeth and the lower lip.
  - The upper ones sit on the skull and never move, whatever the face does; the lower ones move with the jaw and with nothing else. Lips hang on muscles that lie over both.
  - Straight only after braces. Without them [two out of three adults](https://pubmed.ncbi.nlm.nih.gov/31152488/) have something out of line: `teeth`, `uneven`. Age wears them down to a flat, yellower edge (`worn`), and coarse bread did so early: medieval teeth were [worn but less crooked](https://www.pubmed.gov/28576560/) than ours, and some were gone. A child that changes teeth has gaps and half-grown ones (`out`). Which, is on a photo of that age, or in a study of that time.
- **Lips** end at a line, the upper one with a light, raised rim: a red that fades out into the skin is lipstick wiped off. Redder than the skin, paler at the edge; in a laugh the corners draw the upper one aside: a smooth band, a tenth to a sixth of the mouth high, slack over the teeth. Lifted in the middle it is a snarl. **Lips never roll inward**, unless somebody pulls a silly face; in a kiss or an "oo" they come forward and turn outward (18, 22). Ask whether a person can copy it in the mirror: what nobody can do, he cannot.
- **The open smile is a half moon**: top nearly straight, corners up, below a bow. The lower lip goes with the jaw and its own muscles, not with the upper teeth, which sit on the skull: that the two often run alike on a photo is chance, so read the gap between them there. An opening just as high as the row of teeth looks like a picture in a slot; let the jaw hang a little (26), and there is dark, tongue or lower teeth below them. Often ten teeth or more, dark in the corners. On eight photos the mouth was 1.5 to 2 times as wide as the wings of the nose, and open for a sixth of its width.
- **Skin.** Blotched, redder at nose, cheeks and ears, yellower on the forehead, cooler along the jaw; shinier on forehead and nose than on the cheeks. Light goes some millimetres in. Evenly coloured skin is wax.
  - **First the render, then the skin.** The same head was wax under soft light, small and denoised at 56 samples, and skin under a small lamp from the side at 1500 pixels. Judge skin on a crop of cheek and nose, 1500 pixels to the head, `use_denoising` off; for the final picture render at double size with denoising and scale down.
  - Pores one can see are a quarter to half a millimetre wide, most on nose, inner cheek and forehead, [larger on men](https://pubmed.ncbi.nlm.nih.gov/17034515/) and oily skin. `pores` per person.
  - Freckles, from none to all over, where the sun comes: nose, cheeks, forehead (`freckles`). Moles go from none to a dozen or more, mostly small, each in its own place (`moles`), flat or raised; no two faces alike, and of a real person only those on the photo.
  - **Raw, made up or retouched** (`look`): ask in the brief. Foundation evens out colour and leaves pores and down. Retouched only when the user asks for it, in his words, and then the whole scene alike; it is no excuse for skin that is not finished.
- **Colour of the skin**, from no pigment to very dark: `skin` from the photo, next to something white in the same light, or from a colour meter (`{"lab": [L, a, b]}`). [Three groups measured](https://pmc.ncbi.nlm.nih.gov/articles/PMC11614129) had a lightness of about 35, 52 and 63 on the cheek, and people go further both ways.
  - Dark skin is not light skin turned down: blushes and freckles hardly show, light goes in less deep, and the shine stays as bright, so highlights draw the face. Light it larger and from the side; do not brighten the skin. Lips go from brown to pink, often the lower one lighter.
  - Without pigment (albinism): skin, brows, lashes and hair pale together, from [white to yellow, ginger or light brown](https://medlineplus.gov/genetics/condition/oculocutaneous-albinism) by type; the iris grey, blue or hazel, not red. The shape of the face and the curl are those of the family.
- **Where somebody's family comes from** shows in distances, not in a type: take photos of several people of that region, age and sex, and measure (`measures`): width of the nose, height of the lips, between the eyes. Nose, eyes and forehead [differ most](https://pmc.ncbi.nlm.nih.gov/articles/PMC3074358) between peoples, but within one too. Not every trait at full strength in one face: that is a caricature. `make_head.py` finds the nearest face with those distances and refuses what the model does not hold. An upper lid with a low crease or none, and skin over the inner corner of the eye: `lids`. Eyes that are narrow of their own are not sleepy; `pose_face.py` compares with the same face at rest.
- **A condition, a scar, a repaired lip** belongs to a person who also has a family, an age, a haircut and a mood: [people-who-differ.md](people-who-differ.md).
  - `patches`: skin without pigment (vitiligo): milky, sharp and bulging edges, around eyes and mouth first, much alike left and right. Hair in it may be white. The kind on one side stops at the middle.
  - `cleft`: a line from lip to nostril; the lip a little short there, the wing of the nose lower and wider, the tip leaning away. After a good operation one sees it only close by: `scar` and `uneven` small.
  - `scars`: no pores, no hair, paler and smoother than the skin; young ones redder. Where from? It lies where that happens.
- **Beard.** When did he last shave? (`beard`) Shaven is not bare: the roots show as grey-blue dots, and it grows [.27 to .47 mm a day](https://keratin.com/hair-biology/beard-hair-biology-structure-density-growth-rate), white hairs faster. Densest on upper lip and chin, thin low on the cheek, patchy, every which way in the neck; mostly redder than the hair, grey first at the chin. A moustache starts right under the nose and parts in the middle. Hair colour is darker in the mass than in one strand, and light through it turns it ginger: judge `dark` and `red` on a render next to the photo. Put every strand object in `follow`: it has to laugh along.
- **Brows and hair** as strands that lie in a direction and thin out toward the edge. A hard edge looks glued on.
  - **A haircut is read, not named.** On the photo: how long at the sides, on top and behind, as it hangs (`mm`); where the parting is; which way it is combed; how wide a curl is; tied how and where. `make_head.py` takes those. Then the hairline and what is gone: temples first, then the crown (`bald`).
  - Curl is the width of one bend in millimetres, [measured, and not tied to a people](https://pubmed.ncbi.nlm.nih.gov/17919196). Wide waves run along with their neighbours, small coils each go their own way and stand off the head, and the hair looks far shorter than it is.
  - Hair lies in locks. Without them it is a dark block or fur; under a cap of even length it is a lid. Sides shorter than the top, a few hairs loose, and skin in the parting.
- **Folds** come and go with the expression: crow's feet, forehead, between the brows, from nose to mouth. The one from nose to mouth is no line but a step: the cheek bulges out over the skin of the lip (`pose_face.py` builds it into the shape). Without it a laugh is a mouth stuck on a mask. Beside the nose and under the eye the skin bulges too, and lines drawn there look like scratches. Strength by age (`folds`, in mm: start at .5; at .9 a judge saw threads glued on the forehead, at .25 nothing).
- **Light.** One large soft lamp from the side and above and the surroundings around it, as in a portrait; a lens of 85 mm or so, from a metre or more. Hard or cold light from the front undoes everything above.
- **In motion** not everything at once: the eyes first, then the brows, then the mouth. A real smile takes half a second or more to come. Blinks.

**What works best is small**: a closed or nearly closed mouth and a slight expression. Wide open mouths and broad laughs are the hardest; choose them only when the scene needs them, and then further from the camera.

Then let somebody who does not know how it was made look at it, between other pictures, with two questions: how natural, how creepy? The builder has looked at it too long.
