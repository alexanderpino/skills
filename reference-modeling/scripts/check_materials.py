#!/usr/bin/env python3
"""Check the material book.

usage: check_materials.py materials.csv sources.md [--final]
Columns: material,what,base,metal,roughness,coat,scale_mm,wear,source,state,compare,note
  material   name in Blender            what     real material and finish ("nitro lacquer over flamed maple")
  base       sRGB hex, or texture       metal    0 or 1
  roughness  low-high, such as 0.2-0.45. One flat value needs note "uniform: <why>"
  coat       clear layer on top, 0-1, or empty
  scale_mm   real size of the pattern or one texture repeat; empty only for a plain colour
  wear       where it is worn, dirty or weathered and why, or "none: <why>"
  source     photos and tables from sources.md; rank C photos are allowed here
  state      open, matched, differs     compare  image file with photo and render side by side
--final: nothing open, every comparison image exists, and every hex colour was read, not chosen: note holds
  sampled: p3 X Y W H [; white: X Y W H]   the words sample_colour.py printed; the box is read again and its hue compared with base
  table: s4                                a published value for this substance, from a source
and  uniform: <why>  names the photo that shows it (uniform: p3, new anodised sheet). Exit 1 on errors.
"""
import argparse, os, re, sys

from common import blocked, copies, has, num, picture_of, read_csv, read_sources, refs, remade

COLS = "material,what,base,metal,roughness,coat,scale_mm,wear,source,state,compare,note".split(",")


def roughness(s):
    """(low, high) or None."""
    m = re.fullmatch(r"(\d*\.?\d+)(?:\s*-\s*(\d*\.?\d+))?", s)
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2) or m.group(1))
    return (lo, hi) if 0 <= lo <= hi <= 1 else None


def picture(path):
    if not path or not os.path.isfile(path):
        return False
    from PIL import Image
    try:
        with Image.open(path) as i:
            return min(i.size) >= 64
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("materials"); ap.add_argument("sources"); ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    src, errors = read_sources(a.sources)
    rows, warns, seen = read_csv(a.materials, COLS), [], set()
    if not rows:
        errors.append("material book is empty")
    for r in rows:
        bad = lambda t: errors.append(f"{r['material'] or '?'}: {t}")
        if not r["material"] or r["material"] in seen:
            bad("name missing or duplicate")
        seen.add(r["material"])
        if a.final and "placeholder" in (r["material"] + r["what"] + r["note"]).lower():
            bad("still a placeholder")
        if len(r["what"].split()) < 2:
            bad("'what' names the real material and its finish")
        cited = refs(r["source"])
        if not cited or any(s not in src for s in cited):
            bad("source must name photos or tables from sources.md")
        elif any(src[s]["locked"] for s in cited):
            bad("a source is paid or preview only: not obtained")
        for s, why in remade(src, cited):
            bad(f"{s} {why}")
        for s in blocked(src, cited, r["material"]):
            bad(f"{s} does not show the normal state (hidden: all), find another photo")
        if r["metal"] not in ("0", "1"):
            bad("metal is 0 or 1; mixed areas such as rust on steel are separate materials or a mask")
        rough = roughness(r["roughness"])
        if rough is None:
            bad("roughness must look like 0.2-0.45")
        elif rough[1] - rough[0] < 0.02 and not has("uniform", r["note"]):
            bad("one flat roughness looks like plastic; give a range from the photos, or note 'uniform: <why>'")
        if r["coat"] and not 0 <= (num(r["coat"]) if num(r["coat"]) is not None else -1) <= 1:
            bad("coat must be between 0 and 1")
        if not r["wear"]:
            bad("wear is empty: say where and why, or 'none: <why>'")
        hexa = re.fullmatch(r"#?([0-9a-fA-F]{6})", r["base"])
        if hexa:
            c = [int(hexa.group(1)[k:k + 2], 16) for k in (0, 2, 4)]
            if r["metal"] == "0" and (max(c) < 10 or min(c) > 240):
                bad(f"base {r['base']} is outside what non-metals reflect (10-240 sRGB at most)")
            elif r["metal"] == "0" and max(c) < 30:
                warns.append(f"{r['material']}: darker than most non-metals (30 sRGB). Measured value of this substance, or a shadow in the photo?")
            if r["metal"] == "1" and max(c) < 170:
                warns.append(f"{r['material']}: dark for bare metal (usually 170 or 180 to 255 sRGB); is it painted, oxidised or dirty? Then it is not metal")
        elif r["base"] != "texture":
            bad("base is an sRGB hex colour or 'texture'")
        if r["base"] == "texture" and not (num(r["scale_mm"]) or 0) > 0:
            bad("a texture needs scale_mm, its real size")
        if r["state"] not in ("open", "matched", "differs"):
            bad("state must be open, matched or differs")
        if r["state"] == "differs" and not r["note"]:
            bad("differs needs a note")
        if a.final and hexa:
            got = re.search(r"sampled:\s*(\S+)\s+([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)(?:\s*;\s*white:\s*([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+))?", r["note"], re.I)
            table = re.search(r"table:\s*(\w+)", r["note"], re.I)
            if table:
                if table[1] not in src:
                    bad(f"table: {table[1]} is not in sources.md")
                elif table[1] not in cited and src[table[1]]["locked"]:
                    bad(f"table: {table[1]} is paid or preview only: not obtained")
                elif not copies(table[1], src, os.path.dirname(os.path.abspath(a.sources))):
                    bad(f"table: no copy of {table[1]} on disk, so nobody can look the value up. Save it: fetch_image.py <address> sources/{table[1]} --text")
                for s, why in remade(src, [table[1]] if table[1] in src and table[1] not in cited else []):
                    bad(f"table: {s} {why}")
            elif not got:
                bad(f"base {r['base']} was chosen by eye. Read it from a photo: sample_colour.py sources.md <photo> X Y W H, and put its words in note (sampled: ...); or  table: <source>  for a published value")
            else:
                path, why = picture_of(got[1], src, os.path.dirname(os.path.abspath(a.sources)))
                if not path:
                    bad(f"sampled: {why}")
                else:
                    from sample_colour import lab, sample
                    try:
                        seen, why = sample(path, [float(v) for v in got.groups()[1:5]], [float(v) for v in got.groups()[5:]] if got[6] else None)
                    except SystemExit as e:
                        seen, why = None, str(e)
                    if why:
                        bad(f"sampled: {why}")
                    else:
                        d = lab(c) - lab(seen)
                        if (d[1] ** 2 + d[2] ** 2) ** .5 > 12:      # why: Lab units of hue and strength; lightness is left to exposure
                            bad(f"base {r['base']} is another colour than {got[1]} shows in that box (#{''.join(f'{int(round(v)):02x}' for v in seen)})")
        if a.final and has("uniform", r["note"]) and src and not any(re.search(rf"\b{re.escape(s)}\b", re.split("uniform:", r["note"], 1, flags=re.I)[1]) for s in src):
            bad("uniform: name the photo that shows this surface without variation, as  uniform: p3, new sheet")
        if a.final:
            if r["state"] == "open":
                bad("still open")
            elif not any(picture(r["compare"] and os.path.join(d, r["compare"])) for d in (os.path.dirname(os.path.abspath(a.materials)), "")):      # beside the material book; seen from here in older ones
                bad(f"comparison image '{r['compare']}' does not exist or is not an image")
    for w in warns:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print(f"RESULT {len(rows)} materials, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
