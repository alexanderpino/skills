# Proposals

`check`: no findings. Not a first check.

## P1

`needs build-test-room --remove add-scale-handle`. Case: none, convenience.
Evidence: `loadScene` reads sizes set by number (`docs/engine.md:7`). Frees 3 items.

## P2

`needs add-object-menu --remove add-multi-selection`. Case: none.
Evidence: the proof right-clicks one object, and `commands` already works on one (`docs/engine.md:17`), so the outcome can be reached first. Frees 1 item.

## P3

`needs add-ambient-occlusion --remove add-sun-shadows`. Case: none; the proof has the sun off. The item can start at once.

## P4

New `idea` item `store-surface-directions`: a pass writes the direction of every surface to a texture. Needed by add-ambient-occlusion.
Evidence: no pass writes normals (`docs/engine.md:13`).
