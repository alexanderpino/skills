# In-engine cinematics

A cutscene or trailer drawn by the game engine: heavier than the game asset, still bound to a frame budget and to what the engine can show. Read [game-assets.md](game-assets.md) as well; it holds unless this page differs.

## 1. Ask first
- Played live, or recorded to video? Recorded has no hard frame time, so detail and samples may go up, within memory.
- Shot list: per shot the distance, focal length, what moves, what is in focus.
- Does the player take over from the cutscene without a cut? Then the change from cinematic to game model must not be visible.
- Does the engine draw virtual geometry (such as Nanite in Unreal)? Look up what your version leaves out, because this changes quickly. In the documentation of Unreal 5.9 masked materials work, while translucent materials and morph targets (faces) do not.

## 2. One source, several versions
The high-poly model from the measurement book is the source. Derive from it, by script and with the same part names, pivots and dimensions:

| Version | For |
|---|---|
| `high` | bakes, and offline renders |
| `cine` | the shots |
| `low` and its LODs | the game |

Each version is its own .blend with the same names; run `verify_model.py` on each file and on each export.

Never build `cine` by adding detail to `low`: detail that was dropped would have to be invented.
Same skeleton for `cine` and `low`. `cine` may add bones or shapes, but the shared joints stay in the same place, so animation fits both.

## 3. What to spend on
- Size of an asset on screen decides, per shot. Highest in close-up: silhouette edges, faces and hands, the part being touched.
- Texel density: at least one texel per output pixel in the closest shot. Texels per metre = image width in pixels / width in metres that the frame covers at that distance.
- What only one shot shows may be made for that shot. Sides that no shot sees stay as in the game version; list them, because a changed camera exposes them.
- With virtual geometry: small relief may be real geometry, so fewer normal maps. UVs, clean normals and a collision mesh are still needed, and so is a fallback for platforms without it.

## 4. Check in the engine
- Fix LOD and texture streaming for the shot, and preload it: a model or texture that sharpens in view is the commonest fault.
- Compare in the engine, not only in Blender: exposure, tone mapping, reflections and shadows differ.
- Play each shot through: flicker in thin parts, popping, parts cutting through each other, cloth and hair at the cut.
- Swap `cine` and `low` at the hand-over frame, same camera, and compare the two images.

**Done when:** `verify_model.py` passes for `cine` and `low` against the same book, every shot was played in the target engine within the agreed frame time or render time, and the hand-over shows no jump. Without access to the engine: say it is untested there.
