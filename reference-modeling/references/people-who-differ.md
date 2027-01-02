# People who differ from the average body

For somebody with Down syndrome, achondroplasia, vitiligo, a repaired cleft lip, a missing leg, a stroke behind him; and as well for a child, somebody very tall, very old or very heavy.

## 1. A person first
- **Who is it?** Name, age, family, what he does here. The condition is one line in that list. Does the scene not need it, then it is there as it is in the street: unremarked.
- **Start from the family.** Make the face he would share with a brother or sister, and change that (`measures` with "-10%" on the same `person`). Children with Down syndrome [look more like their brothers and sisters](https://pmc.ncbi.nlm.nih.gov/articles/PMC5679727) than like unrelated people, and most of their distances lie within the usual range; they were 7 to 19% smaller where they differed.
- **Not every trait, and none at full strength.** Look up how often each occurs, take some, by a dice that you write down. All of them together is the drawing in a medical book.
- **Photos: from daily life**, by the family or the people themselves, several persons of that age. Medical pictures show the clearest cases, lit and posed as cases; use them to see how something is built, never for how somebody looks. The user models his own child? His photos lead, stay on his computer, and what he says about them goes before any table.
- **No mood comes with it.** People with Down syndrome are [not "always happy"](https://www.cdss.ca/wp-content/uploads/2021/07/Preferred-Language-Position-Statement.pdf), nobody "suffers from" it and nobody is a hero for buying bread. The moment decides the face, as with everybody ([faces.md](faces.md)).
- **Words**, also in names of files and nodes: "a person with Down syndrome"; "a person with achondroplasia", in Dutch "kleine mensen"; ask how this person says it.
- **Let somebody look at it who lives with it.** The user, a family, an association. That counts for more than any score, and until then write "not seen by anybody who knows".

**Not finished: the face of somebody with Down syndrome.** Shape and body follow measurements, but nobody who lives with it has approved the face, and a father says that the smile is another one too; how, has not been studied here. The strengths in this skill for a smile come from other people. So: keep the face calm or further from the camera, take every expression from film of people with Down syndrome, and tell the user that this part is weak.

## 2. The body, with its measures
Do not scale an adult: `body_sizes.py` sets thigh, shin, arm, hand, trunk, neck and head each to its own length, and prints sitting height and arm span to compare. Then clothes that fit: shortened trousers, wide shoes, or a hem that is folded up.

| | Down syndrome | Achondroplasia |
|---|---|---|
| Stature, adult | [163 cm men, 152 women](https://pmc.ncbi.nlm.nih.gov/articles/PMC3281925), spread 6 to 7, in the Netherlands; charts per age there | [131 and 124 cm](https://medlineplus.gov/download/genetics/condition/achondroplasia.pdf) |
| Trunk and limbs | trunk [only a little shorter, legs more](https://link.springer.com/article/10.1007/BF02895195) | trunk nearly average; [legs almost 50%, arm span some 35% shorter](https://pubmed.ncbi.nlm.nih.gov/30152086/), upper arm and thigh most, feet less |
| Head | smaller, short from front to back | large, with a prominent forehead |
| Hands and feet | broad and short; little finger bent in about half; [a gap beside the big toe in three out of four, flat feet in most](https://pubmed.ncbi.nlm.nih.gov/27894834/) | short fingers, middle and ring finger apart |
| Joints and muscles | [loose, low tension](https://pmc.ncbi.nlm.nih.gov/articles/PMC6557226), nearly everybody | elbows do not stretch fully; knees may go past straight; bowed legs |
| Standing | more often the pelvis forward and the upper back behind it; feet flat, toes outward | hollow lower back, belly and buttocks out |
| Walking | [shorter, slower, wider steps, hips more bent](https://pmc.ncbi.nlm.nih.gov/articles/PMC7113426) | look at film |
| Along with it | glasses, sometimes a hearing aid; a fine scar down the breastbone of who was operated on his heart (about half are born with a heart defect) | a stool, pedals and handles within reach: the surroundings differ too |

How often in the face, with Down syndrome, in [100 people](https://pmc.ncbi.nlm.nih.gov/articles/PMC11457039): skin fold over the inner corner of the eye and eyes that slant upward 97%, short head 91, flat bridge of the nose 79, small nose 61, small ears 56, short broad neck 52, small mouth 45. Another count gave 94, 83, 91, 84, 75, 47, 73, 46, and it differs per people: photos of his own. The tongue shows in some, mostly small children, and hardly ever on a photo of an adult: leave it out unless the photo has it. Light spots in the iris: [seen in 21%](https://pmc.ncbi.nlm.nih.gov/articles/PMC6303377), in blue or hazel eyes only.

**Low tension shows everywhere.** In the face the contours are softer: full cheeks, no sharp cheekbone or jaw, lips at rest a trace apart (`soft` .2 to .5). The jaw line is less sharp and runs gradually into a neck that is thick for the head (`throat` .5 to .9, `neck`): a sharp jaw on a slim neck undoes all the rest, as a father of a child with Down syndrome saw at once. In the body the weight hangs in the joints: shoulders forward and down, a rounder back when sitting, legs folded in ways that others cannot. `check_pose.py` lets joints go further with `supple: <who, p7>` in the note, and only with a photo.

Achondroplasia is one of some hundreds of causes of a short stature, and the most common. In others the trunk is short, or everything is small alike. So: which one, and its own measures.

## 3. Children
A head is a quarter of the length at birth, a sixth at six, a seventh to an eighth in an adult; the middle of the body moves from the navel to the hips. Take sitting height, legs and arm span from a growth study of that age. `make_head.py` holds adults only: for the face of a child say so, and use a model that the user has. A real child is modelled only by its parents or with them.

## 4. Check
- Beside photos of three people with it, and three without: does he fit among the first, and is he somebody?
- Would his brother recognise him with the condition covered up?
- Put him in the group of the scene: does he do something, like the others, or is he on show?
