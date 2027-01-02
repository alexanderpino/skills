# Drawn characters and concept art

What a picture proves depends on its kind. Write that in the column `proves` of `sources.md`.

| Source | `proves` | Watch out |
|---|---|---|
| Film still, screenshot | `shape; colour` | perspective, lens, grading and coloured light |
| Production drawing with sizes | `dimension; shape` | later changes are not in it |
| Model sheet, turnaround | `ratio; shape; colour` | proportions, no real size |
| Single frame of a drawn cartoon | `shape; colour` | pose and expression, no fixed shape: figures stretch and squash |
| Concept art, sketch, mood board | `intent` | what someone had in mind; the made version often differs |

Official size lists from the studio prove `dimension` at rank B.

## Concept art
- Is there a made version? Then that one is the subject, and concept art only helps with parts seen nowhere else (status `analogue` or `assumed`).
- Is the drawing itself the subject, because nothing was ever made? Then it is the best there is: put `shape` in `proves` too, say in `brief.md` that it is one artist's drawing, and expect views that contradict each other.

## Figures from drawn animation
A 3D animated film had a real model, so treat its stills like film stills. A figure drawn by hand never had one, and that changes the work:
- **Which design?** Series, films and decades differ. Fix the year and the title.
- **Proportions, not millimetres.** Measure in head heights from a model sheet: unit `ratio`, status `sourced`. The user chooses one real size (`assumed`); all lengths are calculated from it.
- **Views may contradict each other without one being wrong.** Artists cheat per view: ears, noses, hair and eyes sit where they look best. Overlay front, side and three-quarter view and list what does not fit. The user chooses per item: one view leads, or the shape changes with the camera (shape keys driven by the view, only where the engine supports it). Averaging gives a figure that is right nowhere.
- **Expressions are part of the shape.** Mouth shapes and eyes come from expression and mouth charts, as shape keys, swapped meshes or drawn textures; not from a realistic face rig. Stretching and squashing need their own controls.
- **Hands, eyes, teeth, fingers:** count them on the sheets. Many figures have four fingers.
- **Surface:** flat colours picked from an official sheet, lines, and hard shadow steps. Ask which look is wanted: flat like the drawing (toon shader with outlines) or realistic materials. The second is an interpretation: say so.
- Silhouette is the test: the black shape in the best known pose must be recognised, from the front, the side and three-quarter.

**Done when:** each source says what it proves, contradictions between views were decided by the user, the figure matches the model sheet in every view that leads, and its poses and expressions were laid beside the charts.
