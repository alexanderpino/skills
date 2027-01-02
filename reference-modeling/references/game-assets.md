# Game and app assets

1. Two models from the same outlines and measurements: high-poly with the detail, low-poly for the engine. Save each as its own .blend with the **same object names**: Blender allows a name once per file, and the book finds parts by name. So `verify_model.py` measures both against one book. LODs and collision meshes go in the low file, named `LOD1_<part>` and `COL_<part>` and hidden in renders; the script then knows which part they belong to.
   - Only for baking are both brought into one file; do not judge dimensions there.
   - Parts joined in the low version show up as `OPEN` with `--merged`. The row for the overall size must still be measured.
   - `--materials` runs on the unbaked high model. One baked atlas replaces the materials of the book, so judge the baked result beside the unbaked render.
2. Low-poly: build the same scene again with other settings (`--set detail=0.02 --set show.screws=false`, see [build-structure.md](build-structure.md)), instead of reducing the high-poly. Organic static parts can use QuadriFlow, Blender's automatic remesher. Parts that deform need edge loops at the joints, which no automatic tool supplies: correct by hand or tell the user.
3. UVs, after the geometry is frozen: the build script knows the parts, so mark seams there and unwrap per part. Automatic unwrapping breaks surfaces into many small islands; keep it for background props. Split UVs at every hard edge, even texel density, padding for mipmaps. Overlap only mirrored or repeated parts, moved aside during the bake.
4. Bake with Cycles, from script:
   - Triangulate the low-poly first and export that same triangulation.
   - Cage or ray distance per part, high and low matched by name (`Door_high`, `Door_low`, renamed by the bake script), so neighbours do not bleed into each other.
   - Normal, ambient occlusion and roughness have their own bake type. Base colour, metallic and height do not: route each through an Emission shader and bake `EMIT`. A colour-only diffuse bake turns metals black.
   - Tangent space of the engine (glTF: +Y, MikkTSpace). Data maps are Non-Color.
5. What changes the silhouette is geometry, flat detail is texture.
6. Buildings and other large things: unique bakes give blurry walls or huge memory. Use tiling materials, trim sheets, blending by mask or vertex colour, and decals; unique maps only for the pieces people walk up to. Break up repeats with variation over metres.
7. Check which material features the engine really shows: clear coat, sheen, transmission and anisotropy are glTF extensions that viewers may ignore. Decide the fallback before baking.
8. Faces that point inward are invisible in Cycles and holes in an engine that skips back faces. `check_backfaces.py` finds them; reveals, buttresses, ribs and mirrored parts are the usual places. Run it before baking.
9. Export with `export_model.py`. It applies modifiers, keeps out cutters and sources, and turns what node groups place into named objects that share a mesh; Blender's exporter alone drops those without an error. `--instancing` gives a small file for engines that support it. Shape keys do not survive applied modifiers: apply the others yourself first.

**Done when:** `gate.py` passes on the high file, and with `--form` on the low file (`--merged --max-tris N --low <collection>`) and on the exported file; the export passes the Khronos glTF Validator, and low and high poly match at the closest viewing distance under moving light. Load it in the target engine if possible, else say it is untested there.
