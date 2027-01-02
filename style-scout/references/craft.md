# How professionals work, and how to show it

Techniques shared by art directors, interface, costume and interior designers. Each prevents a known, costly mistake.

1. **Brief before style.** Who is it for, where is it used, what may not change.
2. **Attributes, then pillars.** Collect the adjectives, ask what each one means and does not mean, reduce them to 3-4 *pillars* every decision can be tested against. "Quiet" is an adjective. "Nothing moves unless the player caused it" is a pillar.
3. **Look outside your own field.** Designers who only look at other websites, games or living rooms make average ones. A third of the references from elsewhere.
4. **Annotate every reference.** What to take from it (the light, not the furniture) and what to ignore. Sort them by subject: one image is rarely good for everything.
5. **Edit hard.** Remove what doesn't support a pillar.
6. **Put opposites on the table** (warm and clinical) and decide how they are resolved.
7. **Concept first, detail after the choice.** Detailing three directions is waste; detailing an unapproved one is a gamble.
8. **Value before colour.** When the important thing stands out in grey, colour can add mood instead of repairing the structure.
9. **Proportion.** Roughly 60 dominant, 30 supporting, 10 accent is a good start, not a law.
10. **Prove it in one small finished piece.** Games call it a beauty corner, web design a style tile, costume a fitting, interiors a sample board. It brings up what no document shows.
11. **Show right and wrong** side by side. A rule alone is interpreted.
12. **Test the feeling** on people who don't know the brief: show it for a few seconds and ask which words fit, with wrong words mixed in. An agent can't be that audience: suggest the test, don't claim it.

## Making the images

**A lit blockout** beats flat drawing for places and rooms, and is often possible: `pip install bpy` gives Blender inside Python, or use a connected Blender. For rooms, `assets/room_scene.py` in this skill reads plan, walls and lamps from `board.json` and lights them for day or evening; add real shapes for the furniture. For other places, work the same way:
- One list with positions and sizes, used by the 3D view, plan and section alike, so that they can't disagree.
- Simple shapes, right proportions, a figure at scale; then light; then the twenty things that make the style.
- Test at 560 px with 16 samples (seconds) until composition and light are right. Only then one large render: 5-10 minutes on a small machine. Don't start a second one while it runs.
- Reuse meshes and materials for repeated objects; building thousands of unique ones is what takes the time.

Words and swatches don't show a style. Every direction has at least one image that carries its strongest signs, and it must be *about this project*: a generic tile in the right colours could belong to anyone.

Use what the session has, best first: an image tool, a 3D program, real screenshots, otherwise draw in code (HTML/CSS, SVG, canvas in a headless browser, or Python with Pillow and numpy).

- **Choose a technique that suits the style.** Ruled ink lines for an engraving, light added onto darkness for neon, shaded metal for machines, real HTML for an interface. One drawing method for everything makes all styles look related.
- **3D and places:** if a modelling skill is listed, hand the objects over (`models`). For the scene image itself draw in perspective from the real camera height with a figure for scale; build in layers of depth with haze, then light, then detail. For a realistic game a simple lit blockout with the right proportions beats a pretty drawing with wrong ones.
- **Interfaces:** always working HTML with real text, never a picture of one.
- **Rooms:** the board draws plan, walls and a plain perspective from the same numbers. That shows sizes, not atmosphere: add a `room` image with light, fabric and things when the session can make one.
- **Clothing:** figures side by side on one ground line, as flat silhouettes first, then with colour and the two or three telling details.
- **Plans, sections, callouts:** sizes written in, same numbers as in the text.

Then look at it as a critic. Point to each signature sign. For a dense style, count: a viewer should find at least twenty separate things. Check that things in front cover what is behind, and that image, plan and list show the same objects and sizes. If you can't draw it richly enough, say so in the caption and describe what must be added, so that nobody takes the simplification for the style.
