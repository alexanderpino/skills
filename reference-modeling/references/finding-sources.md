# Finding more and better sources

Use this when there is only one source, when the first hits are paid or too small, and before calling a dimension `unknown`. Search in English and in the language of the subject's country.

**Keep what you found.** A number in the book must stand in a copy of its source on disk, or `check_book.py --gate` refuses it: that is what keeps a size you remember, or mistyped, out of the model. `fetch_image.py <address> sources/s1 --text` saves the words of a page (a pdf as it is), where `s1` is its id in `sources.md`. A site that cannot be fetched: write its sentences with the sizes to `sources/s1.txt`, word for word, and nothing you did not read there. Such a text proves only what was typed, so show it to the user with the address, and after a yes write in `brief.md`: `typed: s1 | user: <their words>`; the report names those numbers. The same line for a note the user gave you. A fetched text is never edited: the script sees it. Written otherwise than in the book (25 1/2 in)? Units are converted; else `quote: "the words"` in `method`. A number read from a drawing gets `read: x y w h`, the box in pixels where it stands. Feet and inches and numbers in words are read too; words no script can read as the number go to the user as a note. What the user measured: `measured by user; user: "their words"`, with the user's note or photo as its own source, never a web page.

**For dimensions**
- Manufacturer: spec sheet, service manual, brochure, support page, archived version of an old product page.
- Makers of replacement and matching parts: necks, bodies, pickguards, bridges, cases, covers, body panels. They publish exact sizes because their part must fit.
- Standards and common hardware: a named screw, bearing, tyre or connector has a published size and also gives a scale.
- Free plans: builder and restorer forums, CAD libraries, open hardware, museum and archive collections, patents, theses, government heritage records. Rank by the stated basis: a measured drawing by a named maker can be B, an unexplained one is C.
- Search per part and per number ("neck pocket width mm", "wheelbase"), not only "<subject> blueprint".

**For an object: where it is sold**
Search on make, type and year, new and second-hand: web shops, marketplaces, specialised dealers, auctions.
- Shops: sharp photos from several sides, and the exact type number, which leads to the manufacturer's own sheet, also in an archived version of the page.
- **Large specialist shops** (instruments, tools, cameras, bicycles) often list the full specification per type number: for a guitar scale length, neck profile, fretboard radius, nut width, woods, hardware. Compare two of its values with the manufacturer, another source or a scaled photo. Do they agree? Then the sizes that were compared count as rank B; the rest of the list stays a lead, for shops copy from the manufacturer, mistakes included. Note the comparison in `sources.md`.
- Second-hand: real examples from all sides, with wear, screws, back and underside. Use several examples: one may have replaced parts. Note year and serial number in `state`.
- **A size on any other shop page is a lead, not a source.** It is often copied, rounded, of the packing, or of another version. Find it at the manufacturer. Not found? Then `estimated`, with a wide `tol`, the shop (rank C) as source, and in `method`: `seller: <shop, what it says>; compared: <photo or other size that agrees>; searched: ...`. Two shops with the same text are one source.
- Did the seller measure this very example, and say so? Then rank B, for this example.
- Check each page: is it the right version and year? Product itself or box? Is the photo a render? Shops use many, and stock photos of a sister model. Then `kind` says `render` or `unsure`.

**For a building: oblique aerial photos first**
Look for photos from the air from two opposite corners before collecting ground photos. They show roofs, rear sides, courtyards and how the parts connect. Survey agencies, heritage services, tourist boards, press photos and drone videos have them. Then list which roofs and courtyards have no image: they are gaps.

**For a better image**
- Look for the same picture in a larger size: open the page behind the thumbnail, the image's own page, or the maker's press kit. Use a reverse image search if a tool for it is available.
- Auction houses, museums and dealers often show large, straight-on photos. Wikimedia Commons offers originals and states the licence.
- **Saving and converting**: `fetch_image.py <address> refs/logo`. Given a web page it lists the pictures on it, drawings and logos first; `--pick N` takes one. Curves (svg, pdf, eps) are kept as svg, photos become an upright png in sRGB with the untouched file beside it, and `images.csv` records address, date and size. For a logo try the maker's press page and a manual in pdf before any png: only a drawing holds its real curves.
- Upscaling adds invented detail, so it does not turn a thumbnail into a source.

**What does it prove?** Fill `proves` for each source: a photo proves shape, not size, however official it is.

**Is it the subject, or somebody's model of it?**
Renders, scale models, replicas and AI images turn up between the photos, and good ones look real. Using one means copying another maker's mistakes and calling them evidence. So settle it for each image, before looking at what it shows, and write it in `kind`.

Open the page it comes from, not only the image: who made it, with what, for what? Suspicious are:
- The site: 3D model shops, portfolios of 3D artists, game and render forums, model-kit and miniature shops, theme parks, stock sites that label images as illustration or AI.
- No photographer, date or place; only one viewpoint exists, or many with exactly the same light.
- Render: even noise-free surfaces, texture that repeats, razor-sharp edges, trees that are copies, no people, cars, cables, signs or dirt, a ground that ends or is empty.
- Scale model: very shallow depth of field, grain, grass or water that is too coarse, thick edges, a table edge or a hand.
- AI: windows and ornaments that change halfway along a row, lines that lead nowhere, unreadable text.
- Any image that differs from two sure photos of the same side.

One sign proves nothing: clean photos exist. Lay it beside a photo with a known photographer and date, and compare five details, such as number of windows, chimneys and joints. Not certain? Then `unsure`, and the scripts refuse it.

What to do with one:
- It is a lead: its page may name plans or a scan. Take those instead.
- It counts only with a stated basis, such as a museum model or a render of a laser scan: `render; basis: laser scan 2019 by ...`, rank B at most. An AI image never counts.
- Never compare your render with it, trace it or take colours from it.
- Is the model itself the subject, such as a film miniature? Then a photo of it is a `photo`.

Found out later? Change `kind` first and run `check_book.py`, `check_materials.py` and `check_parts.py`: they name every row that rests on it. Look for new sources for those rows, solve no camera on it, and redo the comparisons that used it. Tell the user which parts were built from it.

**What state does the photo show?**
Check every photo, also the good-looking ones, for:
- Scaffolding, netting, tarpaulin (sometimes printed with the facade itself), cranes, props, fences, site huts.
- Building in progress: missing roofs or spires, bare brick where plaster belongs. The date tells; compare with the building history.
- Before or after a restoration: different colour, new roof, added or removed parts. Two photos that disagree are often two moments.
- For objects: dismantled, modified, other parts fitted, prototype.
- Temporary things: flags, stage, market, snow, Christmas lights, coloured lighting at night.
- Mirrored or retouched images: check text, and compare with a second photo.

What to do with them:
- Never trace, count or measure through scaffolding, and never build scaffolding into the shape: its poles read as columns and its netting as a wall. Mask it out before tracing, and pass it as `--ignore` when comparing.
- Look for the same side from before or after the works. Restoration often lasts years, so many recent photos can share the same scaffolding: search by year.
- Such photos are still useful: works often come with measured drawings and reports, a photo from the building period shows the construction inside, and scaffolding shows storey heights.
- Colour after a restoration differs from before. Choose the moment in `brief.md` and take materials from photos of that moment.
- If a part is covered on every photo, it is a gap: tell the user, and use earlier photos or an `analogue`.
- Only when the user wants exactly that moment, scaffolding included, is it modelled, as separate objects.

**Limits**
- Paid means paid: use what is openly offered, and leave paywalls, watermarks and leaked copies alone. A number that is legible in the free part of a page may be used; cite that page as `open`.
- Sources that disagree often describe different years or models. Settle that first; averaging them gives a size that never existed.

**Stop** when every group above has been tried for the open parts. Write under `## Searched` in `sources.md` what was tried and what it gave, then ask the user in one batch: buy the plan (price, what it settles), measure it, approve an assumption, or leave it out.
