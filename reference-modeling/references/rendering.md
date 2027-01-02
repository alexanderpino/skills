# Rendered stills and demos

Settle resolution, shots and distances, lighting mood and render time budget in phase 0. A low-poly and bake are needed only for memory or render time.

- Cycles; subdivision and true displacement for close shots; detail set by the closest shot.
- Bevelled edges as seen in the sources; surfaces from the material book.
- HDRI or physical light values with a usable licence. Real location: sun from place, date and time.
- Comparison renders need enough samples or denoising: grain hides faults, and `compare_tiles.py` takes it for surface detail.
- Real focal lengths and sensor size.
- Product colours: compare under neutral grey light with view transform Standard or Khronos PBR Neutral. Blender's default (AgX) changes colours on purpose; it suits the final shot, not the comparison.

**Done when:** low-resolution test frames of each shot are approved, and the render time measured from a test frame has been reported before the final render.
