#!/usr/bin/env python3
"""Real trees from height data, and a plausibility check for every tree placed.

trees.py detect SURFACE GROUND trees.csv --source ID [--buildings b.geojson] [--min-height 3] [--cell 0.5] [--bounds X0 Y0 X1 Y1]
    SURFACE (DSM, with trees) and GROUND (DTM) as GeoTIFF in one projection in metres; ID = their id in sources.md.
    Writes position, ground level, height and crown radius per tree. Hits that look like a roof get note "suspect: ...".
    With --buildings, hits above buildings go to trees_on_buildings.csv: roofs, but also trees growing on masonry.
trees.py check trees.csv species.csv sources.md [--keep-out k.geojson] [--margin 2] [--landmarks l.csv]
    trees.csv    id,x,y,ground,height,crown,species,origin,source,note
      origin     measured (height data), photo (placed from photos), filled (plausible addition),
                 reconstructed (stood there at the moment shown). photo and reconstructed need a note with the reasoning
    species.csv  species,type,max_height,source                 what grows at this place, with a source each
    landmarks    name,x,y,species,source,object                 vegetation that defines the view and may not be missing
    keep-out     buildings, paths, lawns, water. No filled tree may reach into these; any other trunk inside one
                 needs "confirmed: <photo>" in its note
Exit 1 when check finds errors. detect needs rasterio; polygons need shapely. All coordinates in metres.
"""
import argparse, csv, os, sys

import numpy as np

from common import blocked, has, num, read_csv, read_json, read_sources, refs, remade

HEAD = "id,x,y,ground,height,crown,species,origin,source,note".split(",")


def shapes(path, bounds, crs=None):
    """Polygons and lines from GeoJSON, in the system of the scene. Stops when they lie somewhere else."""
    from shapely.geometry import box, shape
    d = read_json(path)
    geo = [f["geometry"] for f in d.get("features", []) if f.get("geometry")]
    if not geo:
        sys.exit(f"{path}: no shapes in it")
    out = [shape(g) for g in geo]
    here = box(*bounds)
    if not any(g.intersects(here) for g in out):
        lonlat = all(-180 <= g.bounds[0] and g.bounds[2] <= 180 and -90 <= g.bounds[1] and g.bounds[3] <= 90 for g in out)
        if lonlat and crs:
            from rasterio.warp import transform_geom
            out = [shape(transform_geom("EPSG:4326", crs, g)) for g in geo]
        if not any(g.intersects(here) for g in out):
            sys.exit(f"{path}: lies outside the scene. " + ("It is in longitude/latitude: convert it to the projection of the scene" if lonlat else "Other coordinate system?"))
    return out


def find(high, a, cv2):
    """Tree tops and crowns in a height grid: column, row, height, crown radius, how flat the top is."""
    h, w = high.shape
    smooth = cv2.GaussianBlur(high, (0, 0), 0.6 / a.cell)
    # taller trees have wider crowns, so the search window grows with height
    peak = np.zeros((h, w), bool)
    edges = [a.min_height] + [e for e in (8, 14, 20, 28, 38, 200) if e > a.min_height]
    for lo, hi in zip(edges, edges[1:]):
        n = 2 * max(1, round((0.75 + 0.06 * lo) / a.cell)) + 1
        near = cv2.dilate(smooth, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n)))
        peak |= (smooth >= near - 1e-4) & (smooth >= lo) & (smooth < hi)
    n, mark, _, mid = cv2.connectedComponentsWithStats(peak.astype(np.uint8), connectivity=8)
    canopy = smooth >= a.min_height * 0.6
    seeds = mark.astype(np.int32)
    seeds[~canopy] = n
    img = (255 - smooth / max(smooth.max(), 1) * 255).astype(np.uint8)
    crowns = cv2.watershed(cv2.merge([img] * 3), seeds)
    raw = cv2.dilate(high, np.ones((3, 3), np.uint8))
    inside = crowns > 0
    area = np.bincount(crowns[inside], minlength=n + 1) * a.cell ** 2
    total = np.bincount(crowns[inside], weights=high[inside], minlength=n + 1) * a.cell ** 2
    out = []
    for i in range(1, n):
        c, r = (int(round(v)) for v in mid[i])
        top, size = float(raw[r, c]), max(float(area[i]), a.cell ** 2)
        out.append((mid[i][0], mid[i][1], top, float(np.sqrt(size / np.pi)), total[i] / size / max(top, .1)))
    return out


def detect(a):
    import cv2
    import rasterio
    from rasterio.features import rasterize
    from rasterio.fill import fillnodata
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject
    with rasterio.open(a.surface) as s, rasterio.open(a.ground) as g:
        if s.crs != g.crs or (s.crs and not s.crs.is_projected):
            sys.exit("both rasters must share one projected coordinate system in metres")
        if s.crs and abs(s.crs.linear_units_factor[1] - 1) > 1e-6:
            sys.exit(f"the projection uses {s.crs.linear_units_factor[0]}, not metres: reproject first")
        x0, y0, x1, y1 = a.bounds or (max(s.bounds.left, g.bounds.left), max(s.bounds.bottom, g.bounds.bottom),
                                      min(s.bounds.right, g.bounds.right), min(s.bounds.top, g.bounds.top))
        w, h = int((x1 - x0) / a.cell), int((y1 - y0) / a.cell)
        if w < 5 or h < 5:
            sys.exit("the rasters do not overlap")
        if w * h > 60_000_000:
            sys.exit("area too large: work in tiles with --bounds, or use a larger --cell")
        if max(s.res) > 2:
            sys.exit(f"surface cells of {max(s.res):g} m are too coarse for single trees; use it for forest height only")
        T, crs = from_origin(x0, y1, a.cell, a.cell), s.crs

        def grid(r, how):
            out = np.full((h, w), np.nan, np.float32)
            same = r.crs or "EPSG:3857"      # no system given: treated as plain metres
            reproject(rasterio.band(r, 1), out, src_transform=r.transform, src_crs=same, src_nodata=r.nodata,
                      dst_transform=T, dst_crs=same, dst_nodata=np.nan, resampling=how)
            return out
        top = grid(s, Resampling.max if s.res[0] < a.cell else Resampling.bilinear)
        base = grid(g, Resampling.bilinear)
    hole = ~np.isfinite(base)
    if hole.mean() > 0.6:
        sys.exit(f"the ground model is empty for {100 * hole.mean():.0f}% of the area")
    if hole.any():      # ground models often have holes under trees and buildings
        base = fillnodata(np.nan_to_num(base, nan=0), mask=(~hole).astype(np.uint8), max_search_distance=float(max(w, h)))
        print(f"NOTE  {100 * hole.mean():.1f}% of the ground had no data and was filled from its surroundings")
    diff = np.where(np.isfinite(top), top - base, 0)
    odd = ((diff < -5) | (diff > 130)).mean()
    if odd > 0.001:
        sys.exit(f"{100 * odd:.1f}% of the heights are impossible (below -5 or above 130 m): nodata value not declared, or different height systems?")
    high = diff.clip(0, 130).astype(np.float32)
    sets = [(a.out, high)]
    if a.buildings:
        polys = [p.buffer(1.0) for p in shapes(a.buildings, (x0, y0, x1, y1), crs)]
        built = rasterize(polys, (h, w), transform=T).astype(bool)
        sets = [(a.out, np.where(built, 0, high)), (os.path.splitext(a.out)[0] + "_on_buildings.csv", np.where(built, high, 0))]
    for path, layer in sets:
        above = path != a.out
        hits, suspects = find(layer.astype(np.float32), a, cv2), 0
        with open(path, "w", newline="", encoding="utf-8") as f:
            out = csv.writer(f)
            out.writerow(HEAD)
            for i, (c, r, ht, cr, flat) in enumerate(hits, 1):
                note = ""
                if above:
                    note = "suspect: above a building, roof or a tree growing on it? Keep only trees, height counts from the ground"
                elif cr > 3 and (flat > 0.88 or cr > 0.7 * ht):
                    note = "suspect: flat or very wide, building or rock? Check the aerial photo"
                suspects += bool(note)
                out.writerow([f"{'b' if above else 't'}{i}", round(x0 + (c + .5) * a.cell, 2), round(y1 - (r + .5) * a.cell, 2),
                              round(float(base[int(round(r)), int(round(c))]), 2), round(ht, 1), round(cr, 1), "", "measured", a.source, note])
        print(f"RESULT {len(hits)} {'hits above buildings' if above else 'trees'}, {suspects} suspect, in {path}")
    print("Compare a sample with the aerial photo: masts, cranes and rocks look like trees too")
    return 0


def check(a):
    src, errors = read_sources(a.sources)
    kinds = {}
    for r in read_csv(a.species, ["species", "max_height", "source"]):
        cited = refs(r["source"])
        if not cited or any(s not in src for s in cited):
            errors.append(f"species {r['species']}: no listed source that it grows here")
        if not (num(r["max_height"]) or 0) > 0:
            errors.append(f"species {r['species']}: max_height is not a number")
        else:
            kinds[r["species"]] = num(r["max_height"])
    trees = []
    for t in read_csv(a.trees, HEAD[:8]):
        if any(num(t[k]) is None for k in ("x", "y", "height", "crown")) or min(num(t["height"]), num(t["crown"])) <= 0:
            errors.append(f"{t['id']}: x, y, height and crown must be numbers, height and crown above zero")
        else:
            trees.append(t)
    if not trees:
        errors.append("no usable trees")
    zones, index = [], None
    if a.keep_out and trees:
        from shapely import STRtree
        from shapely.geometry import Point
        xs, ys = [num(t["x"]) for t in trees], [num(t["y"]) for t in trees]
        zones = shapes(a.keep_out, (min(xs) - 100, min(ys) - 100, max(xs) + 100, max(ys) + 100))
        index = STRtree(zones)
    seen = [num(t["height"]) for t in trees if t["origin"] == "measured"]
    usual = float(np.percentile(seen, 95)) if len(seen) >= 10 else None
    for t in trees:
        i, ht, cr, how, note = t["id"], num(t["height"]), num(t["crown"]), t["origin"], t.get("note", "")
        if how not in ("measured", "photo", "filled", "reconstructed"):
            errors.append(f"{i}: origin must be measured, photo, filled or reconstructed")
        if how in ("measured", "photo"):
            cited = refs(t.get("source", ""))
            if not cited or any(s not in src for s in cited):
                errors.append(f"{i}: {how} needs the source it was measured in or seen on")
            for s, why in remade(src, cited):
                errors.append(f"{i}: {s} {why}")
            for s in blocked(src, cited, "trees"):
                errors.append(f"{i}: {s} does not show the normal state (hidden), find another photo")
        if how in ("photo", "reconstructed") and not note:
            errors.append(f"{i}: {how} needs a note: " + ("how were position and height read?" if how == "photo" else "why did it stand there then?"))
        if note.startswith("suspect"):
            errors.append(f"{i}: still marked suspect. Check it, then remove the row or replace the note with 'confirmed: <photo>'")
        if t["species"] not in kinds:
            errors.append(f"{i}: species '{t['species']}' is not in the list for this place")
        elif ht > kinds[t["species"]]:
            errors.append(f"{i}: {ht:g} m is taller than {t['species']} grows here ({kinds[t['species']]:g} m)")
        if cr > max(ht, 3):
            errors.append(f"{i}: crown radius {cr:g} m is wider than a tree of {ht:g} m carries")
        if how == "filled" and usual and ht > usual * 1.05:
            errors.append(f"{i}: filled tree of {ht:g} m, taller than 95% of the measured trees ({usual:.0f} m)")
        if zones:
            p = Point(num(t["x"]), num(t["y"]))
            gap = min(p.distance(zones[k]) for k in index.query_nearest(p))
            if how == "filled" and gap < cr + a.margin:
                errors.append(f"{i}: filled tree stands {gap:.1f} m from a kept-open area, its crown needs {cr + a.margin:.1f} m")
            elif how != "filled" and gap == 0 and not has("confirmed", note):
                errors.append(f"{i}: trunk stands inside a building or kept-open area; if that is real, note 'confirmed: <photo>'")
    for m in read_csv(a.landmarks, ["name", "x", "y", "species", "source", "object"]) if a.landmarks else []:
        if not any(s in src for s in refs(m["source"])):
            errors.append(f"landmark {m['name']}: no listed source")
        if not m["object"]:
            errors.append(f"landmark {m['name']}: needs its own object in the model, not a scattered copy")
        x, y = num(m["x"]), num(m["y"])
        if x is None or y is None or not any(t["species"] == m["species"] and np.hypot(num(t["x"]) - x, num(t["y"]) - y) <= 5 for t in trees):
            errors.append(f"landmark {m['name']}: no {m['species']} within 5 m of its position")
    for e in errors[:40]:
        print("ERROR", e)
    if len(errors) > 40:
        print(f"... and {len(errors) - 40} more")
    n = lambda k: sum(t["origin"] == k for t in trees)
    print(f"RESULT {len(trees)} trees, {n('measured')} measured, {n('photo')} from photos, {n('filled')} filled, "
          f"{n('reconstructed')} reconstructed, {len(errors)} errors")
    return 1 if errors else 0


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = ap.add_subparsers(dest="cmd", required=True)
d = sub.add_parser("detect", allow_abbrev=False)
for n in ("surface", "ground", "out"):
    d.add_argument(n)
d.add_argument("--source", required=True); d.add_argument("--buildings"); d.add_argument("--min-height", type=float, default=3)
d.add_argument("--cell", type=float, default=0.5); d.add_argument("--bounds", type=float, nargs=4)
c = sub.add_parser("check", allow_abbrev=False)
for n in ("trees", "species", "sources"):
    c.add_argument(n)
c.add_argument("--keep-out"); c.add_argument("--landmarks"); c.add_argument("--margin", type=float, default=2)
a = ap.parse_args()
sys.exit(detect(a) if a.cmd == "detect" else check(a))
