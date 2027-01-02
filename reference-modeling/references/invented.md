# Invented subjects made of real ones

A lighthouse, engine or animal that nobody ever built still has to look as if somebody did. Asked for "a unique one", an agent draws the average of what it remembers: every example at once, belonging nowhere. So here too sources decide. **The whole is new, every part has a parent, and the parts obey one story.**

Only for what does not exist and what the user wants invented: `design: own | user: <their words>` in `brief.md`. The scripts then allow the status `designed`; without that line they refuse it. For everything that exists, or is shown in a film, parts of different examples are never mixed ([analogues.md](analogues.md), [fiction.md](fiction.md)), and an invented size never gets into such a model.

Tables and columns: top of `check_design.py`. Run it after every step; what is not there yet is `OPEN`.

## 1. The story first
Five lines in `brief.md`: `where:`, `who:`, `built:` (a year), `of:`, `for:`. Ask the user; what they leave open you propose, marked as yours. The story decides later questions that taste cannot: why stone below and iron above, why no door at the foot. For something from the future or a world with magic, the story also says what is different there. All else is as here.

## 2. Five real ones that differ
Five or more in `examples.csv`, chosen for their differences: another material, another way of standing, another climate, another way in. Five of one kind give a sixth of that kind. Look past the famous ones: a register of monuments, a trade catalogue or a survey archive has the odd ones, with sizes.
Of each a photo on disk and a text or drawing with sizes, saved (`fetch_image.py`, pages with `--text`). `sizes.csv` holds them under the names of your own book, so that they can be compared; the script looks each number up in the saved source.

A measured drawing with a scale bar is worth most: it gives door, window, railing and profile in one go.

## 3. Three outlines, the user chooses
Before any detail: `silhouettes/A.png`, `B.png`, `C.png`, white on black, one height. Different in what carries, where the mass sits, how it ends above; not three widths of one idea. Each follows the story and stays in the proportions of the examples. Show them side by side, with one sentence each on what it takes from whom. Write the choice in `brief.md`: `silhouette: B | user: <their words>`. Nobody there to choose? Then build what you think best as a draft and say so; the gate stays closed.

## 4. Proportions within the family
`ratios.csv`: the three to six ratios that make the outline (height to width, top to foot, opening to wall). The design stays between the smallest and the largest example. What goes outside is refused, until the user wants just that: `deviate: user: ...`. One proportion outside is character, four are a toy.

## 5. A parent for every part
`parents.csv`, one row per component:
- **taken**: what exactly, so that it can be laid beside the photo. "Sixteen-sided skin of bolted plates", not "industrial style"
- **changed**: what is different here, in numbers
- **why**: what in the story asks for it. No reason in place, use or money? Then it is ornament that belongs nowhere: leave it out

At most 40% of the parts from one example, three examples or more, few parts unchanged. A parent built after the story's year needs an older one, or `earlier: ...`. In the book the rows are `designed`, with `parent:`, `ratio:`, `rule:` or `user:` in `method`. Build and compare each part beside the photo of its parent (`build_scene.py --checked`), as if it were real.

**Where two parents meet is where it goes wrong.** Stone meets iron, round meets eight-sided, an old kind of window in a new kind of wall. No photo shows that joint. Look for a real one that solved it, and draw it at full size before building.

## 6. What makes it stand and work
`rules.csv`: comparisons of rows in the book, each with a source, of five kinds: `stands`, `works`, `people`, `time`, `place`. The script calculates them. Ask of the whole:
- Who built it, and how did the parts get there? How is the largest part lifted?
- How does somebody get in, up, out, and to every part that needs cleaning, painting or oil?
- Where do water, smoke, rubbish and heat go? Something in which people live has a flue, a drain and stores
- What fails first in a storm, and was anything done about it?
- Do two parts tell different stories? A foot for heavy seas under a house for calm water: one of them is wrong

**What belongs to people keeps its size**: door, step, railing, handle, seat, window pane. They tell the eye how large the rest is; one door 20% too large makes a small building of a tower.

## 7. Is it one thing?
Correct parts can still be a collage: whole types stacked on each other. In the trial of this method (a rock lighthouse with a house in it) every part had its parent and every rule held, and two fresh judges still saw "three building types stacked": a sea tower, a cottage, a second tower. What helps is making the neighbours alike, not adding: the same number of sides, the same plates or courses, one window size, few materials, one family of profiles, joints made the same way, wear by one climate. Take away what the outline does not miss.

Then the **test among real ones**: `blind_test.py odd` puts a render among photos of five real ones that few people know and that were no examples. A new agent says which one was invented, how sure, and by what. Found by the picture (light, material)? Then only the render gives it away. Found by the object? What the judge names is the repair list. Render in the light and with the lens of those photos, and cut it out as roughly as them, else he sees the scissors. Ask him also what is implausible in each, whatever his verdict: real ones get remarks too, so weigh yours against theirs.

**Done when:** `check_design.py --gate` passes, the user chose the outline, every part lies beside its parent, and the judge does not point it out by the object, or the report says by what he did.
