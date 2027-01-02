"""Shared reading and checking for the scripts in this folder."""
import csv, io, json, math, os, re, sys

for _s in (sys.stdout, sys.stderr):      # a name with an arrow in it may not stop a check on Windows
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(errors="backslashreplace")

LENGTH = {"km": 1000.0, "m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}
NUMERIC = {"value", "tol", "x", "y", "ground", "height", "crown", "max_height", "count", "scale_mm"}


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_json(path, **kw):
    with open(path, encoding="utf-8") as f:
        return json.load(f, **kw)


def write_json(path, d, **kw):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, **kw)


def cli_args():
    """What was typed for this script: behind --, or all of it when python started it. Blender started without -- keeps its own arguments to itself."""
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1:]
    return [] if os.path.basename(sys.argv[0]).lower().startswith("blender") else sys.argv[1:]


def inside(path, folder):
    """Does it lie in this folder, however deep?"""
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:      # two drives of Windows
        return False


def text(path):
    raw = read_bytes(path)
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def read_csv(path, need=()):
    """Rows as dicts of stripped strings. Accepts comma, semicolon or tab, UTF-8 or Windows encoding."""
    t = text(path)
    head = t.split("\n", 1)[0]
    sep = max(",;\t", key=head.count)
    reader = csv.DictReader(io.StringIO(t, newline=""), delimiter=sep, restkey="_extra")
    names = [(n or "").strip() for n in reader.fieldnames or []]
    reader.fieldnames = names
    missing = [c for c in need if c not in names]
    if missing:
        sys.exit(f"{path}: missing columns: {', '.join(missing)}")
    rows = []
    for r in reader:
        if r.get("_extra"):
            sys.exit(f"{path} line {reader.line_num}: more cells than columns. Put text containing '{sep}' between quotes")
        r = {k: (v or "").strip() for k, v in r.items()}
        if not any(r.values()):
            continue
        if sep == ";":      # spreadsheets with semicolons write decimals with a comma
            for k in NUMERIC & r.keys():
                if re.fullmatch(r"-?\d+,\d+", r[k]):
                    r[k] = r[k].replace(",", ".")
        rows.append(r)
    return rows


def num(s):
    """A finite number or None."""
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


DRAFT = "DRAFT_"      # what has not passed gate.py


def final_name(name):
    return name[len(DRAFT):] if name.startswith(DRAFT) else name


def told(main):
    """Run a script that reads a JSON file typed by hand: a wrong form gets a sentence, no traceback."""
    try:
        sys.exit(main())
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, ZeroDivisionError, OverflowError) as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        sys.exit(f"refused: the input does not have the form that stands at the top of this script ({type(e).__name__}: {e}; line {at.lineno} of {os.path.basename(at.filename)})")


def seen_from(path, base):
    """Path as written from folder base; whole when that is on another drive."""
    try:
        return os.path.relpath(os.path.abspath(path), base).replace(os.sep, "/")
    except ValueError:
        return os.path.abspath(path).replace(os.sep, "/")


def is_picture(path):
    """By its first bytes, since Blender's Python has no image package."""
    with open(path, "rb") as f:
        head = f.read(16)
    return os.path.getsize(path) > 500 and (head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"BM", b"II*\0", b"MM\0*", b"\x76\x2f\x31\x01")) or head[8:12] == b"WEBP")


def camera(path):
    """A solved camera to measure with. One that solve_camera.py does not trust stops here: it is for looking only."""
    c = read_json(path)
    if not c.get("trusted"):
        sys.exit(f"refused: {path} is not trusted ({'; '.join(c.get('warnings', [])) or 'not from solve_camera.py'}). Only for looking, not for measuring")
    c.setdefault("principal", [c["image"][0] / 2, c["image"][1] / 2])      # a cropped photo has it elsewhere
    return c


def design(path):
    """What brief.md says of an invented subject: {"where", "who", "built", "of", "for", "silhouette", "words"}; None for one that exists.
    Only  design: own | user: <their words>  opens it, so that nothing invented ends up in the model of something real."""
    if not os.path.exists(path):
        return None
    t = text(path)
    m = re.search(r"^[\s>*_-]*design:\s*own\s*\|\s*user:\s*(\S.*)$", t, re.I | re.M)
    if not m:
        return None
    out = {"words": m[1].strip()}
    for k in ("where", "who", "built", "of", "for"):
        v = re.search(rf"^[\s>*_-]*{k}[\s*_]*:[\s*_]*(\S.*)$", t, re.I | re.M)
        out[k] = v[1].strip() if v else ""
    v = re.search(r"^[\s>*_-]*silhouette:\s*([A-E])\s*\|\s*user:\s*\S.*$", t, re.I | re.M)
    out["silhouette"] = v[1].upper() if v else ""
    return out


def refs(s):
    return [p for p in re.split(r"[;,\s]+", s or "") if p]


def has(label, s):
    """True when 'label: something' occurs in a note."""
    return re.search(rf"\b(?:{label}):\s*\S", s or "", re.I) is not None


def blocked(sources, ids, part=""):
    """The cited sources on which this part is covered or not in its normal state; without a part only 'all' counts."""
    part = part.lower()
    steps = [p.strip() for p in part.split("/")]
    hit = lambda h: h == "all" or h in steps or part.startswith((h + "/", h + " "))
    return [i for i in ids if i in sources and any(hit(h) for h in sources[i]["hidden"])]


KINDS = ("text", "drawing", "photo", "scan")                              # the subject itself, or its record
MADE = ("render", "scale model", "replica", "ai", "unsure")               # somebody's version of the subject
PROVES = ("dimension", "ratio", "shape", "colour", "intent")


def remade(sources, ids):
    """[(id, why)] of cited images that show a model of the subject instead of the subject."""
    out = []
    for i in ids:
        kind, basis = sources.get(i, {}).get("kind") or ("", "")
        if kind == "unsure":
            out.append((i, "is still unsure: a real photo, or a model? Settle that first"))
        elif kind == "ai":
            out.append((i, "is an AI image, which proves nothing"))
        elif kind in MADE and not basis:
            out.append((i, f"shows a {kind}, not the subject. Use it as a lead only, or name what it was measured from (kind: {kind}; basis: ...)"))
    return out


def read_sources(path):
    """{id: {rank, url, locked, hidden, proves, kind}} from the markdown table with columns id and rank; plus a list of errors."""
    out, head, errors = {}, None, []
    for line in text(path).splitlines():
        if not line.strip().startswith("|"):
            head = None
            continue
        cells = [c.strip().strip("`*") for c in line.strip().strip("|").split("|")]
        if head is None:
            head = [c.lower() for c in cells]
        elif "id" in head and "rank" in head and not all(re.fullmatch(r":?-+:?", c) for c in cells):
            row = dict(zip(head, cells))
            i, rank = row.get("id", ""), row.get("rank", "").upper()
            if rank not in ("A", "B", "C"):
                errors.append(f"source {i or '?'}: rank must be A, B or C")
            elif i in out:
                errors.append(f"source {i}: duplicate id")
            else:
                proves = None
                if "proves" in row:
                    proves = {"colour" if w == "color" else w for w in refs(row["proves"].lower())}
                    if not proves or proves - set(PROVES):
                        errors.append(f"source {i}: proves must hold one or more of {', '.join(PROVES)}")
                kind = None
                if "kind" in row:
                    word, _, more = row["kind"].partition(";")
                    word, basis = word.strip().lower().replace("_", " "), re.search(r"basis:\s*(\S.*)", more, re.I)
                    kind = (word, basis.group(1) if basis else "")
                    if word not in KINDS + MADE:
                        errors.append(f"source {i}: kind must be one of {', '.join(KINDS + MADE)}")
                url = next((v for k, v in row.items() if "url" in k or "file" in k), "")
                url = re.sub(r"^https?://(www\.)?|#.*$|/+$", "", url.lower())
                out[i] = {"rank": rank, "url": url or i, "files": [v for k, v in row.items() if v and ("url" in k or "file" in k)], "saved": [v.strip() for v in row.get("saved", "").split(";") if v.strip(" -")], "locked": row.get("access", "").lower().startswith(("paid", "preview")),
                          "hidden": [h.strip().lower() for h in re.split(r"[;,]", row.get("hidden", "")) if h.strip(" -")], "proves": proves, "kind": kind}
    if not out:
        errors.append("sources.md: no table with the columns id and rank")
    return out, errors


def faces(dg):
    """Everything visible in the world: corners, faces, the copy each face belongs to, and [(name, matrix) of each copy]."""
    import numpy as np
    made, copies, vs, fs, owner, n = {}, [], [], [], [], 0
    for i in dg.object_instances:
        o = i.object
        if not i.show_self or o.type not in ("MESH", "CURVE", "SURFACE", "FONT", "META"):
            continue
        key = o.data.as_pointer() if o.type == "MESH" else (o.name, i.is_instance)
        if key not in made:
            me = o.data if o.type == "MESH" else o.to_mesh()
            v = np.empty(len(me.vertices) * 3) if me else np.empty(0)
            if me:
                me.vertices.foreach_get("co", v)
            made[key] = v.reshape(-1, 3), [tuple(p.vertices) for p in me.polygons] if me else []
            if o.type != "MESH":
                o.to_mesh_clear()
        v, f = made[key]
        if not f:
            continue
        M = np.array(i.matrix_world)
        if np.linalg.det(M[:3, :3]) < 0:      # mirrored: keep the outside outside
            f = [k[::-1] for k in f]
        vs += (v @ M[:3, :3].T + M[:3, 3]).tolist()
        fs += [tuple(n + j for j in k) for k in f]
        owner += [len(copies)] * len(f)
        copies.append((o.name, i.matrix_world.copy()))
        n += len(v)
    return vs, fs, owner, copies


def rays(dg):
    """ray(eye, way) -> (place, normal, distance, copy) or None, and [(name, matrix) of each copy].
    One tree for all copies: Blender's own scene.ray_cast walks through every object, which takes hours with ten thousand slates."""
    from mathutils.bvhtree import BVHTree
    vs, fs, owner, copies = faces(dg)
    tree = BVHTree.FromPolygons(vs, fs) if fs else None

    def ray(eye, way):
        at, normal, k, d = tree.ray_cast(eye, way) if tree else (None,) * 4
        return None if at is None else (at, normal, d, owner[k])
    return ray, copies


def save_png(path, rgb):
    """Write an 8-bit RGB array without any image package, since Blender's own Python has none."""
    import struct, zlib
    h, w = rgb.shape[:2]
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\0" + rgb[y].astype("uint8").tobytes() for y in range(h))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


WORDS = (".txt", ".md", ".html", ".htm", ".csv", ".json", ".xml", ".tsv")


def copies(i, sources, folder):
    """Files on disk that hold source i: the file it names, its column saved, what fetch_image.py logged for its address, or sources/<id>.*"""
    import glob
    s, out = sources[i], []
    for v in [w.strip() for v in [*s.get("files", []), *s.get("saved", [])] for w in v.split(";") if w.strip()]:
        p = os.path.join(folder, v)
        if not re.match(r"https?://", v, re.I) and os.path.isfile(p):
            out.append(p)
    web = {re.sub(r"^https?://(www\.)?|#.*$|/+$", "", v.lower()) for v in s.get("files", []) if re.match(r"https?://", v, re.I)}
    for log in glob.glob(os.path.join(glob.escape(folder), "images.csv")) + glob.glob(os.path.join(glob.escape(folder), "*", "images.csv")):
        for r in read_csv(log):
            if web & {re.sub(r"^https?://(www\.)?|#.*$|/+$", "", r.get(k, "").lower()) for k in ("url", "page")} - {""}:
                out.append(os.path.join(os.path.dirname(log), r.get("file", "")))
    out += glob.glob(os.path.join(glob.escape(folder), "sources", glob.escape(i) + ".*"))
    return list(dict.fromkeys(os.path.normpath(p) for p in out if os.path.isfile(p)))


def fetched(path):
    """True: saved by fetch_image.py and the same since. False: changed since. None: it came here another way."""
    log = os.path.join(os.path.dirname(path), "images.csv")
    was = [r.get("sha1") for r in read_csv(log) if r.get("file") == os.path.basename(path)] if os.path.exists(log) else []
    if not was:
        return None
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest() == was[-1]


def words_of(path):
    """The text of a saved page, pdf or table; None for a picture or what cannot be read here."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        import shutil, subprocess
        if not shutil.which("pdftotext"):
            return None
        r = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 and r.stdout.strip() else None
    if ext not in WORDS:
        return None
    import html
    t = text(path)
    if ext in (".html", ".htm", ".xml"):
        t = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", t)))
    return t


def plain(t):
    return re.sub(r"\s+", " ", t.replace("\u00a0", " ").replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")).strip().lower()


def stated(value, unit, words):
    """Does this text hold the number, as it stands or in another unit of length? 25 1/2 and 1,008.5 are read too."""
    found = set()
    for a_, b_, c_ in re.findall(r"(?<![\d/.,])(?:(\d+)[\s-]+)?(\d+)/(\d+)(?![\d/])", words):
        if int(c_):
            found.add(int(a_ or 0) + int(b_) / int(c_))
    for f_, i_ in re.findall(r"(\d+)\s*(?:'|ft\.?|feet|foot),?\s*(\d+(?:\.\d+)?)\s*(?:\"|in\b|inch)", words, re.I):      # 5' 10"
        found.add(float(f_) * 12 + float(i_))
        found.add(float(f_) + float(i_) / 12)
    low = words.lower()
    ones = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    tens = "twenty thirty forty fifty sixty seventy eighty ninety".split()
    for k, w in enumerate(ones):
        if re.search(rf"\b{w}\b", low):
            found.add(float(k))
    for k, w in enumerate(tens):
        for m in re.finditer(rf"\b{w}(?:[\s-]+({'|'.join(ones[1:10])}))?\b", low):
            found.add(20 + 10 * k + (ones.index(m[1]) if m[1] else 0))
    for t in re.findall(r"(?<![\d.,])\.\d+", words):      # .045
        found.add(float(t))
    for t in re.findall(r"\d+(?:[.,]\d+)*", words):
        ways = [t.replace(",", ".")]      # why: a dot or comma goes only where it parts thousands; a price of 6.48 is no proof of 648 mm
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t):
            ways.append(t.replace(",", ""))
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", t):
            ways.append(t.replace(".", "").replace(",", "."))
        for v in ways:
            n = num(v)
            if n is not None:
                found.add(n)
    want = [value * LENGTH[unit] / k for k in LENGTH.values()] if unit in LENGTH else [value]
    return any(abs(n - w) <= .002 * abs(w) + 1e-12 for n in found for w in want)      # why: an inch written in mm is rounded


def is_render(path):
    """Blender writes its render time into every picture it renders."""
    with open(path, "rb") as f:
        return b"RenderTime" in f.read()


def picture_of(i, sources, folder):
    """(file, "") of the picture on disk that is source i, a photo, drawing or scan of the subject itself; or (None, why not)."""
    if i not in sources:
        return None, f"{i} is not in sources.md"
    kind = (sources[i].get("kind") or ("", ""))[0]
    if kind not in ("photo", "drawing", "scan"):
        return None, f"{i} is a {kind or 'source without kind'} in sources.md, no photo, drawing or scan of the subject"
    files = [f for f in copies(i, sources, folder) if is_picture(f)]
    if not files:
        return None, f"no picture of {i} on disk. Fetch it with fetch_image.py, or name the file in sources.md"
    made = [f for f in files if is_render(f)]
    if made:
        return None, f"{os.path.basename(made[0])} was rendered by Blender: a model, no photo. A render of the maker is kind render in sources.md and proves nothing"
    return files[0], ""


PERSON = set("person people human man woman child boy girl driver pilot copilot passenger rider cyclist captain soldier guard worker farmer visitor tourist guest customer walker runner dancer musician guitarist drummer singer player waiter cook nurse doctor teacher student monk king queen knight lady gentleman baby toddler teenager mother father skier surfer sailor mechanic pedestrian spectator bezoeker mens bestuurder piloot passagier vrouw kind fahrer mensch".split())
ANIMAL = set("animal cow cattle bull calf horse sheep goat pig dog cat deer elephant lion bird goose duck chicken swan gull pigeon crow eagle owl donkey camel zebra giraffe monkey ape bear wolf fox rabbit hare lamb foal kitten puppy mouse rat snake frog fish shark whale dolphin dinosaur bee ant spider koe paard schaap geit varken hond kat hert vogel kuh pferd schaf hund katze".split())


def figure_kind(name, tags=()):
    """person, animal or None. A tag decides, tag thing too; else the last word of the name: DriverSeat is a seat."""
    for k in ("thing", "person", "animal"):
        if k in tags:
            return None if k == "thing" else k
    w = [w.lower() for w in re.findall(r"[A-Z]?[a-z]{2,}", name.partition(".")[0])]
    return None if not w else "person" if w[-1] in PERSON else "animal" if w[-1] in ANIMAL else None
