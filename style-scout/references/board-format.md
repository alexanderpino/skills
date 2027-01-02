# board.json: the shared fields

Start from `--template <purpose>`: it is complete, valid in shape, and shows every part that purpose uses. This page explains what the example cannot. Unknown fields and wrong types are reported, so there is no need to memorise names.

**brief** `request`, `purpose`, `stage`, `audience` are required. `assumptions` (what you filled in), `open_questions` (what you would still ask), `people` (everyone whose clothing was asked for). Website: `action`, the one thing visitors should do. App: `platforms` (ios, android, web, desktop). App and website: `mode`, the colour mode the style was designed for. Home and clothing: `budget` as a number, `currency` (a sign or three letters). Clothing: `use`, `wear` or `draw`.

**lang** `nl` or `en` for the headings; write all your own text in the user's language. Aspect names may be in either language.

**prior** see SKILL.md step 2. `decisive: true` puts a guess at the top of the board.

**references** `read` is page, viewed (an image you really looked at, with its date in `year`), excerpt or supplied. `takeaway` says what to take from it, `ignore` what not to copy from it. `subject` groups the reference board (Light, Architecture, Material, People); use it when there are more than six. `image` only with `license`.

**basis** reference ids, or `inferred`. Use both (`["r1", "inferred"]`) when the source gives the idea and you picked the exact value, which is nearly always so for colour codes.

**signature** recognition signs, strongest first, at least five. `shown` says where the sign is visible in an image.

**palette** `share` is the percentage of the picture (not for apps and websites). 2% orange and 30% orange are different moods.

**materials** `roughness` and `metallic` 0-1, needed for games. Real materials are almost always fully metal or not at all. Starting values for an artist, not measurements. For a home give a `finish` in everyday words.

**studies** images, each with a `kind`: key, plan, section, callout, figure, back, room, detail, or a `right` and `wrong` pair. The first key, figure or room image is shown large.

**proof** working HTML for apps and websites. Copy `assets/proof.html`, keep the line `<!-- tokens -->`, and use only the variables from the board. The board shows each page live at the `widths` you list. Inline scripts work there, in a closed sandbox (no storage, no links to other proofs); nothing outside the file loads: inline images as `data:` or SVG. `step` numbers the screens of a flow, `mode` shows one in the other colour mode, `platform` says ios or android, `states: true` marks the proof that shows the components in their states and replaces the simple drawn ones. `learned`: only something you saw on a screenshot and then changed ("the longest name pushed the button off screen; now it wraps"). Nothing seen? Leave it out; a plausible lesson is an invented one. Variables: `--role-action`, `--space-m`, `--radius-m`, `--duration-fast`, `--font-headings`, and class `.type-title` or `font: var(--type-title)`. A variable that does not exist is an error. Variables don't work inside `@media (...)`: write the breakpoint's number there.

**type** `file` is a local font. Open fonts: `npm pack @fontsource/<name>`, or the variable version `@fontsource-variable/<name>` with `file_weight` such as `"100 900"`. Without a file the board says it shows a fallback. `rejected` says what you tried and why not.

**text_styles** the sizes people use: `font` names a role in `type`, `line` is a factor (1.5), `size` may be fluid (`clamp(2rem, 5vw, 4.5rem)`). `measure` is the longest line (`65ch`). `ios` names the system style it scales with (body, title, footnote). `sample` shows a style with its own text, such as a large number.

**roles** what a colour does. Needed: background, surface, text, text-muted, border, action, on-action, focus, danger. `light` and `dark` name palette colours; a role must have both if any role has both. Contrast of the standard pairs is always checked; add `on` for extra pairs, `min` 3 for large text and controls. An optional `action-pressed` is used in the drawn states; `action-soft` with `on-action-soft` colours selected tabs and chips on Android.

**voice** one row each needs `kind` headline, sentence, button and error; the board draws its states with those texts. Optional kinds for that drawing: `field`, `field-error`, `message`.

**models** objects to be made in 3D; see "Working with other skills" in SKILL.md.

**scale** `kind` is space, radius, border, duration or breakpoint.

**plan** (home) centimetres from the top left corner, top is the wall you draw at the top. Items: `h` height, `flat` for rugs, `tucked` for a chair or bench partly under a table, `seats`, `clear` free space needed per side, such as `{"right": 75}`. Openings: door, window (`sill` height) or radiator. Points: socket, ceiling, tv, and lamp with `n` in the order of `lights`. The checker tests fit, overlap, door swing, free space, walking routes (60 cm to every piece, 80 cm between doors), and high things at windows and radiators.

**walls** (home) drawings to scale; `x` from the left as you face the wall, `y` from the floor. `side` (top, right, bottom, left) links it to the plan; then the board also draws the room in perspective from plan and walls. `view_from` on the plan chooses the side you look from, `h` and `hex` on plan items make it truthful. Each item says `buy` (its name on the shopping list) or `have`, so that the picture can't promise what the list doesn't contain.

**other_plans** (home) the same room in another use (guests, work, Christmas): a `name` and the `items`, everything else is inherited. `changeover` says what moves where, in how many minutes.

**shopping** (home, clothing) prices per piece. `price` is found (then also `url`), estimate or second-hand. `if_missing` marks things many people already own; the board then gives a second total without them, and tests the budget against the essentials you really buy. `delivery`, and `search` with the words to find it second-hand.

**clothing** see `clothing.md`.
