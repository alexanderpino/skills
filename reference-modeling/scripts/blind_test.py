#!/usr/bin/env python3
"""Can a fresh agent tell the photo from the model, and by what? Pairs of the same detail, side by side, without saying which is which.

usage: blind_test.py make blind.csv sheets/ --blend DRAFT_x.blend [--key key.json] [--seed N]      (needs numpy, opencv)
       blind_test.py score key.json answers.csv
       blind_test.py odd odd.csv sheets/ --blend DRAFT_x.blend --subject "lighthouse"       an invented subject among photos of real ones
blind.csv: id,photo,photo_corners,render,render_corners,size,photo_mask,render_mask
  id       the name of the part in the scene, Part@side for a second view, whole_front for the whole; at least one whole
  corners  x y x y x y x y in pixels: the same rectangle around the detail on both: top left, top right, bottom right, bottom left
  masks    empty, or white where the subject is: the background then becomes the same grey on both
  size     real width and height, any unit, for its proportions
Every key part, mark and small detail gets a row; the outline of the whole is judged elsewhere. make squares both up, brings them to
the sharpness of the poorer one, evens out light and grain as far as a camera explains them, and shuffles them. So shape, edges, wear
and material are left to give it away. Traps: one pair in four holds twice the photo, one the photo and the same with a fault put in;
a judge who misses that fault is refused. sheets/ holds the pictures and TASK.md; the key lies elsewhere.
Give a NEW agent that did not build the model only the folder sheets/ and the text of TASK.md. Say nothing about the model or the key.
answers.csv: id,differences,grave,photo,sure,why
  differences  on the object itself; grave: yes when a part is missing, extra, or has another shape or material
  photo        A, B or none; sure 1 to 5; why = what gives it away and where
score adds the round to blind_log.json beside the key, keeps key, answers and pictures in blind_rounds/, from which gate.py scores it again, and prints per detail whether it was seen through, by what, and how much that counts. The whys are the list of repairs.
odd.csv: picture,mask: photos of five or more real ones that few people know (sources of kind photo, not the examples it was made of), and
  one render, alone on its row with  model  in the column kind. The judge says of each: real or invented, and by what.
Perfect is not asked. Repair every grave difference, also when the judge guessed wrong, and what was seen with sure 4 or 5; test what changed and the whole views again, with a new agent. Stop after three repairs, or when
only sure 1 to 3 is left. Then tell the user what is still seen. Exit 1 while a grave difference or something seen with sure 4 or 5 is open.
"""
import argparse, datetime, hashlib, json, math, os, random, shutil, sys

import numpy as np

from common import copies, inside, is_picture, is_render, num, picture_of, read_bytes, read_csv, read_json, read_sources, told

TASK = """# Which one is the photo?

Every picture `<id>.png` in this folder shows the same detail twice, A on the left and B on the right. One may be a photo of the real
thing and one a render of a 3D model; some pairs hold two photos, some a photo that was tampered with. Background,
cut, light, sharpness, grain and a slight colour cast were changed on purpose and may mislead: they never count. Only the object
itself does.

Look at every picture at full size, by itself. Write `answers.csv` with the columns `id,differences,grave,photo,sure,why`
(text with commas between double quotes). First fill in the differences, only then judge which one is the photo:
- `differences`: everything that differs on the object between A and B: missing or extra parts, screws and fittings, outline,
  proportions, letters, symmetry, material, gloss; or `none`
- `grave`: `yes` when a part is missing, extra or clearly of another shape, size or material, seen without searching for it; otherwise `no`
- `photo`: A or B, or `none` when you see no difference that matters
- `sure`: 1 (a guess) to 5 (certain)
- `why`: what gives it away and where, so that somebody can repair it: "right edge of the third letter wobbles", "nose of the cover
  is not in the middle", "edges have no rounding, no light runs along them", "too clean: no dust in the corner". Not: "looks fake".

Judge shape, edges, corners, evenness of strokes, symmetry, how it lies on or in its ground, wear and material.
"""


ODD = """# Which of these does not exist?

Every picture in this folder shows a {subject}, cut out, on grey. Most of them exist and were photographed. One or more may have been
invented and made as a 3D model, or none. Size, light, sharpness and grain were changed on purpose and never count.

Look at every picture at full size, by itself. Write `answers.csv` with the columns `id,verdict,sure,by,why,known`
(text with commas between double quotes), one row per picture, 01, 02 and so on:
- `why`: first describe: how does it stand, who can go in and up, what is each part for, what looks wrong or right for its place and time
- `verdict`: real or invented
- `sure`: 1 (a guess) to 5 (certain)
- `by`: object when the thing itself gives it away (sizes, parts that do not belong together, something that could not work or stand),
  picture when only the image does (material, light, edges)
- `known`: yes when you recognise this one, otherwise no
"""


def state(rec, who):
    """Changes when this part, or something that hangs from it, is built differently; not when it is only set differently. rec: the .built.json."""
    nodes, who = rec["nodes"], who.partition("@")[0]
    if who.startswith("whole_"):
        look = [f"{k}{v}" for k, v in sorted(rec.get("inputs", {}).items()) if k.endswith(("materials.csv", "surfaces.py"))]
        return hashlib.sha1("".join([i + str(n.get("look", n.get("key"))) for i, n in sorted(nodes.items())] + look).encode()).hexdigest()[:12]
    paint = {r["material"]: str(r) for r in rec.get("paint", [])}
    kids = {}
    for i, n in nodes.items():
        kids.setdefault(n.get("up"), []).append(i)
    todo, all_ = [who], []
    while todo:
        all_.append(todo.pop()); todo += kids.get(all_[-1], [])
    return hashlib.sha1(("".join(i + str(nodes[i].get("look", nodes[i].get("key"))) + "".join(paint.get(m, "") for m in nodes[i].get("materials", ())) for i in sorted(all_)) + str(rec.get("inputs", {}).get("surfaces.py"))).encode()).hexdigest()[:12] if who in nodes else ""


def spoil(pic, luck):
    """A photo with one fault that a good eye must find: a piece of an edge pushed aside."""
    import cv2
    h, w = pic.shape[:2]
    g = cv2.GaussianBlur(cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 6)
    e = np.hypot(*np.gradient(g))
    r = .16 * min(h, w)
    e[:int(r)] = e[-int(r):] = 0; e[:, :int(r)] = e[:, -int(r):] = 0
    y, x = divmod(int(np.argmax(e * np.random.default_rng(luck.randrange(9999)).uniform(.6, 1, e.shape))), w)
    d = np.array([np.gradient(g)[1][y, x], np.gradient(g)[0][y, x]]); d = d / max(np.linalg.norm(d), 1e-9) * r * .55
    X, Y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    k = np.exp(-((X - x) ** 2 + (Y - y) ** 2) / (2 * (r * .5) ** 2)).astype(np.float32)
    return cv2.remap(pic, X + k * np.float32(d[0]), Y + k * np.float32(d[1]), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def cut(name, corners, size, folder, mask=""):
    import cv2
    from trace_mark import squared
    img = cv2.imread(os.path.join(folder, name))
    if img is None:
        sys.exit(f"cannot read {name}")
    c = [num(v) for v in corners.split()]
    if len(c) != 8 or None in c:
        sys.exit(f"{name}: corners must be 8 numbers")
    c = np.array(c, float).reshape(4, 2)
    e = np.roll(c, -1, 0) - c
    if not (e[:, 0] * np.roll(e, -1, 0)[:, 1] - e[:, 1] * np.roll(e, -1, 0)[:, 0] > 0).all():
        sys.exit(f"{name}: corners must run top left, top right, bottom right, bottom left")
    pic, px, _ = squared(img, c, *size, big=760)
    if not mask:
        return (pic, None), px
    m = cv2.imread(os.path.join(folder, mask), 0)
    if m is None or m.shape != img.shape[:2]:
        sys.exit(f"{mask}: the mask must be a picture as large as {name}, white where the subject is")
    return (pic, squared(m, c, *size, big=760)[0]), px


def grain(g, m):
    """Noise in the quietest corners of the subject, so that wood or fabric does not count as noise."""
    h, w = (v // 6 * 6 for v in g.shape)
    cells = lambda a: a[:h, :w].reshape(h // 6, 6, w // 6, 6).transpose(0, 2, 1, 3).reshape(-1, 36)
    b = cells(g)[cells(m).min(1) > .95]
    return float(np.percentile(b.std(1), 10)) if len(b) else 0.0


def steep(g, m):
    import cv2
    g = cv2.GaussianBlur(g, (0, 0), .8)
    y, x = np.gradient(g)
    q = cv2.erode(m, np.ones((5, 5))) > .95
    q = q if q.any() else m > -1
    return float(np.percentile(np.hypot(x, y)[q], 99)) / max(1.0, float(np.percentile(g[q], 98) - np.percentile(g[q], 2)))


def alike(pair, coarse, rng):
    """Same background, light, sharpness and grain for both. pair: (picture, mask or None)"""
    import cv2
    h, w = pair[0][0].shape[:2]
    size, masked, small = (max(24, int(w / coarse)), max(24, int(h / coarse))), all(m is not None for _, m in pair), []
    for p, m in pair:
        o = cv2.cvtColor(cv2.resize(p, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB).astype(np.float32)
        small.append([o, cv2.resize(m, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255 if masked else np.ones(size[::-1], np.float32)])
    stat = [[(o[..., k][m > .9].mean(), o[..., k][m > .9].std()) for k in range(3)] if (m > .9).any() else [(o[..., k].mean(), o[..., k].std()) for k in range(3)] for o, m in small]
    room = ((25, 1.25), (6, 1), (6, 1))      # why: what light and camera explain; a larger difference in colour or gloss belongs to the model and stays
    for (o, _), st in zip(small, stat):
        for k, (far, gain) in enumerate(room):
            mid, wide = (stat[0][k][0] + stat[1][k][0]) / 2, (stat[0][k][1] + stat[1][k][1]) / 2
            o[..., k] = (o[..., k] - st[k][0]) * np.clip(wide / max(st[k][1], 1e-3), 1 / gain, gain) + st[k][0] + np.clip(mid - st[k][0], -far, far)
    if masked:      # what lies behind the subject may not count, nor shine through its rim
        for e in small:
            m = cv2.erode(e[1], np.ones((3, 3)))
            soft = lambda v: cv2.GaussianBlur(v, (0, 0), 6)
            fill = soft(e[0] * (m > .95)[..., None].astype(np.float32)) / np.maximum(soft((m > .95).astype(np.float32)), 1e-3)[..., None]
            e[0], e[1] = np.where((m > .95)[..., None], e[0], fill).astype(np.float32), m
    a, b = small if steep(small[0][0][..., 0], small[0][1]) >= steep(small[1][0][..., 0], small[1][1]) else small[::-1]      # a is the sharper one
    want, lo, hi = steep(b[0][..., 0], b[1]), 0.0, 6.0
    for _ in range(9):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if steep(cv2.GaussianBlur(a[0][..., 0], (0, 0), mid + 1e-3), a[1]) > want else (lo, mid)
    if hi > .1:
        a[0] = cv2.GaussianBlur(a[0], (0, 0), hi)
    done = []
    for k, (wide, back, least) in enumerate(((.5, 1.6, 4), (1, 3.5, 1), (1, 3.5, 1))):      # why: grain of a photo is a little soft, in colour more; the second number restores its strength
        rough = [grain(o[..., k], m) for o, m in small]
        for (o, _), n in zip(small, rough):
            o[..., k] += cv2.GaussianBlur(rng.normal(0, np.sqrt(max(0, max(rough) ** 2 - n ** 2) + least), o.shape[:2]).astype(np.float32), (0, 0), wide) * back
    for o, m in small:
        if masked:
            o[:] = o * m[..., None] + np.float32([150, 128, 128]) * (1 - m[..., None])
        bgr = cv2.cvtColor(np.rint(np.clip(o, 0, 255)).astype(np.uint8), cv2.COLOR_LAB2BGR)
        bgr = cv2.imdecode(cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 1)      # the photo has been through this already
        done.append(cv2.resize(bgr, (w, h), interpolation=cv2.INTER_CUBIC))
    return done


def made(blend):
    """(the record of build_scene.py, the folder of the book)"""
    built = os.path.splitext(blend)[0] + ".built.json"
    if not os.path.exists(blend) or not os.path.exists(built):
        sys.exit(f"--blend {blend}: give the .blend that was rendered, as build_scene.py made it")
    rec = read_json(built)
    home = os.path.dirname(os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(blend)), rec.get("book", "x"))))
    if not os.path.exists(os.path.join(home, "sources.md")):
        sys.exit(f"no sources.md in {home}: the photos of a blind test are sources, with a row there")
    return rec, home


def known_photos(home):
    """{sha1: id} of every photo on disk that is a source."""
    src, real = read_sources(os.path.join(home, "sources.md"))[0], {}
    for i in src:
        f, _ = picture_of(i, src, home)
        for c in [c for c in copies(i, src, home) if is_picture(c)] if f else ():
            real[sha(c)] = i
    return real


def new_folder(out):
    os.makedirs(out, exist_ok=True)
    if any(f.endswith((".png", ".csv")) for f in os.listdir(out)):
        sys.exit(f"{out} is not empty: every round and every judge gets a new folder")


def key_place(a, home):
    path = os.path.abspath(a.key or os.path.join(home, "blind_key.json"))
    if inside(path, a.out):
        sys.exit("the key may not lie in the folder that the judge gets")
    return path


def save_key(a, key, home, more=""):
    path = key_place(a, home)
    for k in key.values():
        k["folder"] = os.path.relpath(os.path.abspath(a.out), os.path.dirname(path)).replace(os.sep, "/")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(key, f, indent=1)
    print(f"RESULT {len(key)} pictures in {a.out}{more}; the key is {path}. Give a new agent only the folder; then blind_test.py score {os.path.relpath(path)} {a.out}/answers.csv")


def make(a):
    import cv2
    rows, folder = read_csv(a.table, ["id", "photo", "photo_corners", "render", "render_corners", "size"]), os.path.dirname(os.path.abspath(a.table))
    rec, home = made(a.blend)
    built, real = os.path.splitext(a.blend)[0] + ".built.json", known_photos(home)
    for r in rows:
        p = os.path.join(folder, r["photo"])
        if os.path.exists(p) and is_picture(p):
            if is_render(p):
                sys.exit(f"{r['id']}: {r['photo']} was rendered by Blender. The photo of a pair is a photo of the real thing")
            if sha(p) not in real:
                sys.exit(f"{r['id']}: {r['photo']} is no source: give it a row in sources.md (kind photo, the file in its url or file column), after fetching it with fetch_image.py")
        who = r["id"].partition("@")[0]
        if not who.startswith("whole_") and who not in rec["nodes"]:
            sys.exit(f"{r['id']}: no such part in the scene. id is a part, Part@side for a second view, or whole_front")
        if sum(q["id"] == r["id"] for q in rows) > 1:
            sys.exit(f"{r['id']} is there twice. A second view is {r['id']}@side")
        p, q = (os.path.join(folder, r[k]) for k in ("photo", "render"))
        if os.path.exists(p) and os.path.exists(q) and read_bytes(p) == read_bytes(q):
            sys.exit(f"{r['id']}: photo and render are the same picture")
        if os.path.exists(q) and os.path.getmtime(q) < os.path.getmtime(built) - 1:
            sys.exit(f"{r['id']}: {r['render']} is older than the model. Render again")
    if not rows:
        sys.exit("no pairs")
    new_folder(a.out)
    key_place(a, home)
    luck, rng, key, jobs = random.Random(a.seed), np.random.default_rng(a.seed), {}, []
    for r in rows:
        size = [num(v) for v in r["size"].split()]
        if len(size) != 2 or None in size or min(size) <= 0:
            sys.exit(f"{r['id']}: size must be width and height")
        photo, render = cut(r["photo"], r["photo_corners"], size, folder, r.get("photo_mask") or ""), cut(r["render"], r["render_corners"], size, folder, r.get("render_mask") or "")
        if bool(r.get("photo_mask")) != bool(r.get("render_mask")):
            sys.exit(f"{r['id']}: a mask for both or for neither, else the background gives it away")
        x, y = (cv2.resize(cv2.cvtColor(p[0][0], cv2.COLOR_BGR2GRAY), (96, 96), interpolation=cv2.INTER_AREA).astype(float).ravel() for p in (photo, render))
        if x.std() > 2 and y.std() > 2 and np.corrcoef(x, y)[0, 1] > .9995:
            sys.exit(f"{r['id']}: the render is the photo, saved again")
        jobs.append((r["id"], photo, render))
        if 760 / photo[1] < 80 and not r["id"].startswith("whole_"):
            sys.exit(f"{r['id']}: only {760 / photo[1]:.0f} px wide on the photo, so any model passes. Find a close-up, or ask the user for one")
    if not any(r["id"].lower().startswith("whole") for r in rows):
        sys.exit("no row whole_front or the like: the whole subject belongs in it, once per main view, so that a missing part is noticed")
    traps = luck.sample(jobs, max(1, len(jobs) // 4)) if len(jobs) > 1 else jobs
    jobs = [(i, p, q, "pair") for i, p, q in jobs] + [(i, p, p, "trap") for i, p, _ in traps] + [(i, p, ((spoil(p[0][0], luck), p[0][1]), p[1]), "flaw") for i, p, _ in luck.sample(jobs, 1)]
    luck.shuffle(jobs)
    for n, (i, p, q, kind) in enumerate(jobs, 1):
        x, y = alike([p[0], q[0]], max(p[1], q[1], 1), rng)
        first = luck.random() < .5
        h, w = p[0][0].shape[:2]
        bar = np.full((h, 24, 3), 255, np.uint8)
        sheet = np.hstack([x, bar, y] if first else [y, bar, x])
        top = np.full((40, sheet.shape[1], 3), 255, np.uint8)
        for k, t in ((10, "A"), (w + 34, "B")):
            cv2.putText(top, t, (k, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2, cv2.LINE_AA)
        cv2.imwrite(os.path.join(a.out, f"{n:02d}.png"), np.vstack([top, sheet]))
        key[f"{n:02d}"] = {"id": i, "kind": kind, "state": state(rec, i), "photo": "A" if first else "B", "sheet": sha(os.path.join(a.out, f"{n:02d}.png"))}
    with open(os.path.join(a.out, "TASK.md"), "w", encoding="utf-8") as f:
        f.write(TASK)
    save_key(a, key, home, f", {len(traps) + 1} of them traps")
    return 0


def odd(a):
    """The invented one among real ones, all cut out, of one height, equally sharp."""
    import cv2
    rows, folder = read_csv(a.table, ["picture", "mask", "kind"]), os.path.dirname(os.path.abspath(a.table))
    rec, home = made(a.blend)
    real = known_photos(home)
    parents = set()
    if os.path.exists(os.path.join(home, "examples.csv")):
        parents = {s for r in read_csv(os.path.join(home, "examples.csv"), ["sources"]) for s in r["sources"].replace(",", ";").replace(" ", ";").split(";")}
    pics, seen = [], set()
    for r in rows:
        p, m = (os.path.join(folder, r[k]) for k in ("picture", "mask"))
        img, mask = cv2.imread(p), cv2.imread(m, 0)
        if img is None or mask is None or mask.shape != img.shape[:2]:
            sys.exit(f"{r['picture']}: picture and mask must exist and be of one size, the mask white where the subject is")
        model, h = r["kind"].strip().lower() == "model", sha(p)
        if model and os.path.getmtime(p) < os.path.getmtime(os.path.splitext(a.blend)[0] + ".built.json") - 1:
            sys.exit(f"{r['picture']} is older than the model. Render again")
        if not model and is_render(p):
            sys.exit(f"{r['picture']} was rendered by Blender. Is it the model? Then kind: model")
        if not model and h not in real:
            sys.exit(f"{r['picture']} is no source: a row in sources.md, kind photo, after fetching it with fetch_image.py")
        if not model and real[h] in parents:
            sys.exit(f"{r['picture']} is of an example the design was made from. Take others, else the judge finds the likeness and not the fault")
        if h in seen:
            sys.exit(f"{r['picture']} is there twice")
        seen.add(h)
        y, x = np.nonzero(mask > 127)
        if len(y) < 2000:
            sys.exit(f"{r['mask']}: hardly anything in it is white")
        s = slice(y.min(), y.max() + 1), slice(x.min(), x.max() + 1)
        pics.append((img[s], mask[s], model))
    if sum(m for *_, m in pics) != 1 or len(pics) < 6:
        sys.exit("one render of the model (kind: model) and photos of five or more real ones")
    tall = min(700, *(p.shape[0] for p, *_ in pics))
    if tall < 260:
        sys.exit(f"the smallest is only {tall} px high, so all would be: nothing could be judged. Find larger photos")
    luck, rng = random.Random(a.seed), np.random.default_rng(a.seed)
    luck.shuffle(pics)
    new_folder(a.out)
    key = {}
    crisp = []
    small = []
    for img, mask, model in pics:
        k = tall / img.shape[0]
        size = max(8, round(img.shape[1] * k)), tall
        lab = cv2.cvtColor(cv2.resize(img, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB).astype(np.float32)
        m = cv2.erode(cv2.resize(mask, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255, np.ones((3, 3)))
        small.append((lab, m, model)); crisp.append(steep(lab[..., 0], m))
    if min(float(np.hypot(l[..., 1] - 128, l[..., 2] - 128)[m > .5].mean()) for l, m, _ in small) < 3:      # why: one of them is black and white, so all are
        for l, *_ in small:
            l[..., 1:] = 128
    least = sorted(crisp)[1]      # as sharp as the softest but one
    for n, (lab, m, model) in enumerate(small, 1):
        for sig in np.arange(0, 3, .15):
            soft = cv2.GaussianBlur(lab, (0, 0), sig) if sig > .1 else lab
            if steep(soft[..., 0], m) <= least * 1.05:
                break
        lab = cv2.GaussianBlur(soft, (0, 0), .9)      # all a little soft and with the same grain: the subject is judged, not the print
        lab += cv2.GaussianBlur(rng.normal(0, 1, lab.shape).astype(np.float32), (0, 0), .7) * np.float32([12, 0, 0])
        mid = float(lab[..., 0][m > .5].mean())
        lab[..., 0] += np.clip(140 - mid, -45, 45)
        lab = lab * m[..., None] + np.float32([150, 128, 128]) * (1 - m[..., None])
        bgr = cv2.cvtColor(np.rint(np.clip(lab, 0, 255)).astype(np.uint8), cv2.COLOR_LAB2BGR)
        bgr = cv2.copyMakeBorder(bgr, 30, 30, 60, 60, cv2.BORDER_CONSTANT, value=[int(v) for v in cv2.cvtColor(np.uint8([[[150, 128, 128]]]), cv2.COLOR_LAB2BGR)[0, 0]])
        path = os.path.join(a.out, f"{n:02d}.png")
        cv2.imwrite(path, cv2.imdecode(cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 82])[1], 1))
        key[f"{n:02d}"] = {"id": "whole_invented", "kind": "odd", "model": model, "state": state(rec, "whole_invented"), "sheet": sha(path)}
    with open(os.path.join(a.out, "TASK.md"), "w", encoding="utf-8") as f:
        f.write(ODD.format(subject=a.subject or "building"))
    save_key(a, key, home)
    return 0


def details(key, said):
    """What a round says per detail. ValueError when the judge missed the fault put in on purpose."""
    out = {}
    if any(k["kind"] == "odd" for k in key.values()):
        say = {n: (said[n]["verdict"].strip().lower() == "invented", num(said[n]["sure"]) or 0, said[n]) for n in key}
        loud = [n for n, k in key.items() if not k["model"] and say[n][0] and say[n][1] >= 4]
        if len(loud) > .34 * (len(key) - 1) or not any(s[0] for s in say.values()) and all(s[1] <= 1 for s in say.values()):
            raise ValueError(", ".join(loud))      # he calls real ones invented, or did not judge at all
        n = next(n for n, k in key.items() if k["model"])
        return {"whole_invented": {"seen": bool(say[n][0] and say[n][1] >= 4), "grave": bool(say[n][0] and say[n][1] >= 4 and say[n][2]["by"].strip().lower() == "object"), "why": say[n][2]["why"].strip(), "state": key[n]["state"]}}
    for n, k in key.items():
        r = said[n]
        guess, sure, grave = r["photo"].strip().upper(), num(r["sure"]), r["grave"].strip().lower() == "yes"
        if k["kind"] == "flaw" and not grave and guess != k["photo"]:
            raise ValueError(n)
        if k["kind"] == "pair":
            out[k["id"]] = {"seen": bool(grave or guess == k["photo"] and sure >= 4), "grave": grave, "why": (r["differences"] if grave else r["why"]).strip(), "state": k["state"]}
    return out


def answers(path, key=None):
    odd_ = key and any(k["kind"] == "odd" for k in key.values())
    return {r["id"].strip().zfill(2): r for r in read_csv(path, ["id", "verdict", "sure", "by", "why", "known"] if odd_ else ["id", "differences", "grave", "photo", "sure", "why"])}


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


def kept(base, e):
    """Is this round of blind_log.json what a judge answered about pictures of blind_test.py make? They lie in blind_rounds/."""
    home = os.path.join(base, "blind_rounds", str(e.get("round") or "none"))
    try:
        key = read_json(os.path.join(home, "key.json"))
        return e["round"] == name_of(home) and all(sha(os.path.join(home, n + ".png")) == k["sheet"] for n, k in key.items()) and details(key, answers(os.path.join(home, "answers.csv"), key)) == e["details"]
    except (OSError, ValueError, KeyError, SystemExit):
        return False


def name_of(home, key="key.json", said="answers.csv"):
    return sha(os.path.join(home, key))[:10] + "-" + sha(os.path.join(home, said))[:10]


def keep_round(a, key, said, near):
    """Key, answers and pictures beside the log, so that gate.py can score it again."""
    path = os.path.join(near, "blind_log.json")
    mark = sha(a.table)[:10] + "-" + sha(a.out)[:10]
    home = os.path.join(near, "blind_rounds", mark)      # gate.py scores it again from these
    os.makedirs(home, exist_ok=True)
    shutil.copyfile(a.table, os.path.join(home, "key.json")); shutil.copyfile(a.out, os.path.join(home, "answers.csv"))
    for n, k in key.items():
        shutil.copyfile(os.path.join(near, k["folder"], n + ".png"), os.path.join(home, n + ".png"))
    log = read_json(path) if os.path.exists(path) else []
    log = [e for e in log if e.get("round") != mark] + [{"date": datetime.date.today().isoformat(), "round": mark, "details": details(key, said)}]      # another judge on the same pictures is kept beside the first
    with open(path, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=1, ensure_ascii=False)


def score(a):
    key = read_json(a.table)
    said = answers(a.out, key)
    miss = sorted(set(key) - set(said))
    if miss:
        sys.exit(f"no answer for {', '.join(miss)}")
    near = os.path.dirname(os.path.abspath(a.table))
    for n, k in key.items():
        p = os.path.join(near, k.get("folder", ""), n + ".png")
        if "sheet" not in k or not os.path.exists(p) or sha(p) != k["sheet"]:
            sys.exit(f"refused: {p} is gone, or is not the picture that make wrote. Make a new round")
    if any(k["kind"] == "odd" for k in key.values()):
        for n, r in said.items():
            if n in key and (r["verdict"].strip().lower() not in ("real", "invented") or num(r["sure"]) not in (1, 2, 3, 4, 5) or len(r["why"].split()) < 4):
                sys.exit(f"{n}: verdict real or invented, sure 1 to 5, and why in some words")
        try:
            r = details(key, said)["whole_invented"]
        except ValueError as e:
            sys.exit(f"refused: this judge calls real ones invented, and is sure of it ({e}). His answers count for nothing: take another, or other photos")
        for n, k in sorted(key.items()):
            print(f"{'the model' if k['model'] else 'real     '} {n}: he says {said[n]['verdict']} ({said[n]['sure']}), by the {said[n]['by']}. {said[n]['why']}")
        keep_round(a, key, said, near)
        by = "the thing itself: repair the design" if r["grave"] else "the picture: repair material and light"
        print(f"RESULT {'FAIL the invented one was found, by ' + by if r['seen'] else 'ok   the invented one was not surely found'}. What he says of it: {r['why']}")
        return int(r["seen"])
    open_, seen, fooled, traps, loud = [], 0, 0, [0, 0], []
    for n, k in sorted(key.items(), key=lambda e: (e[1]["kind"] != "flaw", e[1]["id"])):
        r = said[n]
        guess, sure, grave = r["photo"].strip().upper(), num(r["sure"]), r["grave"].strip().lower()
        if guess not in ("A", "B", "NONE") or sure not in (1, 2, 3, 4, 5) or grave not in ("yes", "no"):
            sys.exit(f"{n}: grave must be yes or no, photo A, B or none, and sure 1 to 5")
        if k["kind"] == "trap":
            traps[0] += guess != "NONE" and sure >= 4 or grave == "yes"
            traps[1] += 1
            continue
        if k["kind"] == "flaw":
            if grave != "yes" and guess != k["photo"]:
                sys.exit(f"refused: {n} held a photo with a fault put in on purpose, and this judge saw nothing. His answers count for nothing: take another judge, who looks at every picture at full size")
            continue
        right = guess == k["photo"]
        seen += right
        fooled += not right
        bad, told_ = grave == "yes" or right and sure >= 4, (r["differences"] if grave == "yes" else r["why"]).strip()
        if bad:
            open_.append(k["id"])
        if not right and guess != "NONE" and sure >= 4:
            loud.append(k["id"])
        verdict = "grave difference" if grave == "yes" else "seen through" if right and sure >= 4 else "seen, but not surely" if right else "took the model for the photo" if guess != "NONE" else "no difference seen"
        print(f"{'FAIL' if bad else 'ok  '} {k['id']}: {verdict} ({sure:.0f}; the model is {'B' if k['photo'] == 'A' else 'A'}). {told_}")
        if bad and len(told_.split()) < 3:
            print("     no reason that can be repaired: ask this judge what exactly, and where")
    keep_round(a, key, said, near)
    many = seen + fooled
    if many > 4 and not open_ and sum(math.comb(many, k) for k in range(seen, many + 1)) / 2 ** many < .05:
        print(f"NOTE  never sure, and yet {seen} of {many} right: something gives it away that he cannot name. Look for what these pictures share: gloss, edges without light, too clean")
    if loud:
        print(f"NOTE  he took the model for the photo and was sure: {', '.join(loud)}. He does see a difference there; look at it")
    if traps[0]:
        print(f"NOTE  this judge was sure about {traps[0]} of {traps[1]} pairs that held the same photo twice: take his other certainties with care, and ask a second one")
    print(f"RESULT {seen} of {seen + fooled} recognised, by chance it would be half; {len(open_)} to repair" + (f": {', '.join(open_)}" if open_ else ""))
    return int(bool(open_))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("what", choices=("make", "score", "odd")); ap.add_argument("table"); ap.add_argument("out"); ap.add_argument("--key"); ap.add_argument("--blend", default=""); ap.add_argument("--seed", type=int); ap.add_argument("--subject", default="")
    a = ap.parse_args()
    return {"make": make, "odd": odd, "score": score}[a.what](a)


if __name__ == "__main__":
    told(main)
