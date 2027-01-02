#!/usr/bin/env python3
"""Get a logo from the web instead of drawing it: found, fetched, ready to build. Never draw a logo yourself.

usage: fetch_image.py URL refs/logo --mm 42           the logo: saved, and its curves in refs/logo.json, 42 mm wide, for native.extrude
                                    [--fill COLOUR]   when it has more than one colour: one file per colour
  Printed flat on the real thing? Then no curves are needed: use the png as picture on the surface.
Photos and drawings for reference go the same way, without --mm:
       fetch_image.py URL refs/name                  an image: saved. A web page: lists the images on it, vector drawings and logos first
       fetch_image.py URL refs/name --pick 2         ... and takes number 2 of that list (--match word: only those with this word)
       fetch_image.py saved_file refs/name           the same conversion for a file you already have, or that the user sent
       options: --to png  also when it is a drawing; --width 2000  of the png made from a drawing; --licence "text"
       --crop X Y W H   of a drawing: only the shapes in this box, in pixels of the png made before. For a logo on a page of a manual
What comes out:
  svg, svgz, pdf, ai, eps   ->  name.svg, the real curves, and name.png to look at. pdf: --page N, the whole page; then --crop
  jpg, webp, avif, gif, tiff, bmp, png  ->  name.png upright and in sRGB, and the untouched file as name.orig.* (its EXIF holds the lens)
  transparent png           ->  also name_flat.png on a plain ground that contrasts with it; trace that one
A photo or png never becomes an svg here. Wrapping pixels in an svg gives no curves: trace_mark.py makes those, and says how sure they are.
An svg that only holds a picture is recognised, and saved as the png that it is.
Every file goes into images.csv beside it: file, url, page, date, sha1, size, licence. The row for sources.md is printed; you fill in what
it shows and proves, after LOOKING at it: right version, right year, the subject itself? Rights are up to the user.
A page or pdf that states sizes is kept as proof, so that check_book.py can find each number in it:
       fetch_image.py URL sources/s1 --text          the words of the page as sources/s1.txt; a pdf as it is. s1 is its id in sources.md
Needs Pillow; for pdf to svg pdftocairo (poppler) or inkscape; for svg to png rsvg-convert, inkscape or cairosvg.
A site that says no (403, 429, a login) is left alone: take another source, or ask the user to save the file. No network from the shell?
Save it with the browser and give the file.
"""
import argparse, base64, csv, datetime, gzip, hashlib, html, io, os, pathlib, re, shutil, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from common import read_bytes, told

MOST = 80_000_000      # why: bytes; larger is a scan or a film, not a reference picture
KIND = (".svg", ".svgz", ".pdf", ".ai", ".eps", ".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".tif", ".tiff", ".bmp")


def get(url, local=False):
    """(bytes, address after redirects)"""
    if local and url.startswith("file:"):      # a picture beside a page that was saved by hand
        url = urllib.request.url2pathname(urllib.parse.urlsplit(url).path)
    if os.path.exists(url):
        with open(url, "rb") as f:
            return f.read(), ""
    if not url.lower().startswith(("http://", "https://")):
        sys.exit(f"{url}: no such file, and no http(s) address")
    p = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit((p.scheme, p.netloc, urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=~"), urllib.parse.quote(p.query, safe="=&%/:?@!$'()*+,;~"), ""))
    ask = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; reference-modeling/fetch_image)", "Accept": "image/svg+xml,image/*,application/pdf,text/html;q=0.8,*/*;q=0.5"})
    try:
        with urllib.request.urlopen(ask, timeout=40) as r:
            data = r.read(MOST + 1)
            at = r.geturl()
    except urllib.error.HTTPError as e:
        for u in smaller(url) if e.code == 429 else ():      # Wikimedia keeps the originals back when it is busy and names its thumbnails as the way
            time.sleep(8)      # it counts requests per minute
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=dict(ask.header_items())), timeout=40) as r:
                    print(f"NOTE the original is not given now; this is the copy of {u.rsplit('/', 1)[1].split('px-')[0]} px wide")
                    return r.read(MOST), r.geturl()
            except (urllib.error.URLError, OSError):
                pass
        sys.exit(f"refused by the site: {e.code} {e.reason}. Leave it: another source, or ask the user to save the file and give that")
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"not reachable from here ({getattr(e, 'reason', e)}). Save it with the browser, or ask the user, then: fetch_image.py saved_file name")
    if len(data) > MOST:
        sys.exit(f"larger than {MOST // 10**6} MB; is this the picture itself?")
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data, at


def what(b):
    """Told by the content; names and servers lie."""
    head = b[:4096].lstrip(b"\xef\xbb\xbf \r\n\t")
    low = head.lower()
    for sign, k in ((b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"), (b"BM", "bmp"), (b"II*\0", "tif"), (b"MM\0*", "tif"), (b"%PDF", "pdf"), (b"%!PS", "eps"), (b"\xc5\xd0\xd3\xc6", "eps")):
        if head.startswith(sign):
            return k
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        return "avif" if b"avi" in head[8:32] else "heic"
    page = re.search(rb"<!doctype html|<html[\s>]", low)
    if not page and re.search(rb"<svg[\s>]", b[:200000].lower()) and low.startswith(b"<"):
        return "svg"
    return "html" if page or re.search(rb"<(head|body|div|img|a|p)[\s>]", low) else ""


def smaller(url):
    """The thumbnails of a picture on Wikimedia, in the widths it allows, largest first."""
    m = re.match(r"(https://upload\.wikimedia\.org/wikipedia/\w+)/(\w/\w\w)/([^/?]+\.(?:jpe?g|png|gif|webp))(?:\?.*)?$", url, re.I)
    return [f"{m[1]}/thumb/{m[2]}/{m[3]}/{w}px-{m[3]}" for w in (1920, 1280, 960)] if m else []


def largest(url):
    """The original behind a thumbnail of Wikimedia."""
    m = re.match(r"(https?://upload\.wikimedia\.org/.+?)/thumb/(.+)/[^/]+$", url)
    return f"{m[1]}/{m[2]}" if m else url


class Page(HTMLParser):
    """Pictures in the text of a page: {address or name: (words around it or the svg itself, width)}"""
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.found, self.svg, self.open, self.css, self.style, self.drawn = base, {}, [], [], [], False, []

    def add(self, url, words="", wide=0):
        url = (url or "").strip()
        if url.startswith("data:image/svg+xml"):
            head, _, body = url.partition(",")
            try:
                body = base64.b64decode(body).decode() if head.endswith("base64") else urllib.parse.unquote(body)
                self.drawn.append(body)
            except ValueError:
                pass
            return
        if not url or url.startswith(("data:", "blob:", "javascript:", "#")):
            return
        try:
            url = largest(urllib.parse.urljoin(self.base, url))
        except ValueError:      # an address that is none; the rest of the page is fine
            return
        was = self.found.get(url, ("", 0))
        self.found[url] = ((was[0] + " " + words).strip(), max(was[1], int(wide)))

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "style" and not self.open:
            self.style = True
        if self.open or tag == "svg":
            raw = self.get_starttag_text()
            self.svg.append(raw)
            self.open.append(re.match(r"<\s*([\w:.-]+)", raw)[1])      # as written: linearGradient, not lineargradient
            return
        words = " ".join(a.get(k, "") for k in ("alt", "title", "class", "id", "aria-label"))
        size = lambda v: int(re.match(r"\d+", v)[0]) if re.match(r"\d+", v or "") else 0
        if tag == "base" and a.get("href"):
            self.base = urllib.parse.urljoin(self.base, a["href"])
        if tag in ("img", "source"):
            self.add(a.get("src"), words, size(a.get("width")))
        for k, v in a.items():
            if k in ("srcset", "data-srcset", "imagesrcset"):
                sets = re.findall(r"(\S+?)(?:\s+([\d.]+)([wx]))?\s*(?:,\s*(?=\S)|$)", v.strip())
                if sets:
                    u, n, kind = max(sets, key=lambda p: float(p[1] or 0))
                    self.add(u, words, float(n) if kind == "w" else 0)
            elif k.startswith("data-") and v[:300].partition("?")[0].lower().endswith(KIND) and not re.search(r"[\s{\[]", v):      # loaded later, or on zoom
                self.add(v, words + " " + k)
        if tag == "meta" and (a.get("property") or a.get("name", "")).lower() in ("og:image", "twitter:image", "og:logo"):
            self.add(a.get("content"), "og:image")
        elif tag == "link" and "icon" in a.get("rel", ""):
            self.add(a.get("href"), "icon", size(a.get("sizes")))
        elif tag == "a" and a.get("href", "").partition("?")[0].lower().endswith(KIND) and "/wiki/" not in a["href"]:
            self.add(a["href"], words + " link")
        elif tag in ("object", "embed"):
            self.add(a.get("data") or a.get("src"), words)
        for u in re.findall(r"url\(['\"]?([^'\")]+)", a.get("style", "")):
            self.add(u, words)

    def handle_startendtag(self, tag, attrs):
        if self.open:
            self.svg.append(self.get_starttag_text())
        elif tag != "svg":
            self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        if self.open:
            self.svg.append(html.escape(data, quote=False))
        elif self.style:
            self.css.append(data)

    def handle_endtag(self, tag):
        self.style = self.style and tag != "style"
        if not self.open or tag not in [o.lower() for o in self.open]:
            return
        while self.open:
            last = self.open.pop()
            self.svg.append(f"</{last}>")
            if last.lower() == tag:
                break
        if not self.open:
            self.drawn.append("".join(self.svg))
            self.svg = []

    def finish(self):
        """The drawings inside the page, whole: with their namespace and the css of the page; every symbol of a sprite by itself."""
        css = "\n".join(self.css)
        n = 0
        for t in self.drawn:
            for m in re.finditer(r"<symbol\b([^>]*)>(.*?)</symbol>", t, re.S):
                who, box = re.search(r"\bid=[\"']([^\"']+)", m[1]), re.search(r"viewBox=[\"']([^\"']+)", m[1])
                if who:
                    self.found["inline symbol " + who[1]] = (whole(f"<svg{f' viewBox={chr(34)}{box[1]}{chr(34)}' if box else ''}>{m[2]}</svg>", css), 0)
            if not re.search(r"<(path|polygon|rect|circle|ellipse|text|image|line|polyline)\b", re.sub(r"<symbol\b.*?</symbol>", "", t, flags=re.S)):
                continue      # only refers to a symbol
            n += 1
            self.found[f"inline svg {n}"] = (whole(t, css), 0)


def whole(t, css):
    head = t.split(">", 1)[0]
    if "xmlns=" not in head:
        t = t.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    if "xlink:" in t and "xmlns:xlink" not in t:
        t = t.replace("<svg", '<svg xmlns:xlink="http://www.w3.org/1999/xlink"', 1)
    used = set(" ".join(re.findall(r"class=[\"']([^\"']+)", t)).split())
    rules = [f"{w}{{{b}}}" for w, b in re.findall(r"([^{}@]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)) if any("." + c in w for c in used)] if used else []
    # .a .b path: only the last word counts for the readers of this skill
    rules = [re.sub(r"[^,{}]*\s(?=[.#\w-]+\s*(?:,|\{))", "", x) for x in rules]
    if rules:
        i = t.index(">") + 1
        t = t[:i] + "<style>" + html.escape("\n".join(rules), quote=False) + "</style>" + t[i:]
    lost = sorted(c for c in used if not re.search(r"\." + re.escape(c) + r"(?![\w-])", " ".join(rules) + t.partition("<style>")[2]))
    return t.replace("<svg", f'<svg data-lost="{html.escape(" ".join(lost))}"', 1) if lost else t


def choose(data, at, a):
    """The picture that was picked on a page, or the list."""
    p = Page(at or pathlib.Path(a.url).resolve().as_uri())
    p.feed(data.decode("utf-8", "replace"))
    p.close()
    p.finish()
    vector = lambda u: u.startswith("inline") or urllib.parse.urlsplit(u).path.lower().endswith((".svg", ".svgz", ".pdf", ".ai", ".eps"))
    logo = lambda u, w: bool(re.search(r"logo|brand|wordmark|emblem", (u + " " + w[:400]).lower()))
    rows = sorted(p.found.items(), key=lambda e: (-(logo(e[0], e[1][0]) and vector(e[0])), -vector(e[0]), -logo(e[0], e[1][0]), -e[1][1]))
    rows = [r for r in rows if not a.match or a.match.lower() in (r[0] + " " + r[1][0]).lower()]
    if not rows:
        sys.exit("no pictures in the text of this page" + (f" with '{a.match}'" if a.match else "") + ". Many pages fetch them later by script: open it in a browser and give the address of the picture itself")
    if not a.pick:
        for n, (u, (w, wide)) in enumerate(rows[:60], 1):
            note = f"{len(w)} characters" if u.startswith("inline") else " ".join(w.split())[:60]
            print(f"{n:3d}  {'lines ' if vector(u) else 'pixels'} {f'{wide} wide' if wide else '':10s} {u[:150]}  {note}")
        sys.exit(f"RESULT a web page with {len(rows)} pictures; nothing was saved. Take one with --pick N")
    if not 1 <= a.pick <= len(rows):
        sys.exit(f"--pick {a.pick}: the list has {len(rows)}")
    u, (w, _) = rows[a.pick - 1]
    if u.startswith("inline"):
        lost = re.search(r'data-lost="([^"]+)"', w)
        if lost:
            print(f"NOTE  its colours or visibility come from css that is not in the page itself ({lost[1][:80]}). LOOK whether it is right; a file of the logo is better")
        return w.encode(), f"{at or a.url}#{u.replace(' ', '-')}"
    return get(u, local=not at)


def tool(*names):
    return next((n for n in names if shutil.which(n)), None)


def run(cmd, out, must=True):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if not must:
        return not r.returncode and os.path.exists(out) and os.path.getsize(out) > 0
    if r.returncode or not os.path.exists(out) or not os.path.getsize(out):
        sys.exit(f"{cmd[0]} could not convert it: {(r.stderr or r.stdout).strip()[-300:]}")


def to_svg(data, kind, out, page):
    """The curves of a pdf, ai or eps."""
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "in." + kind)
        with open(src, "wb") as f:
            f.write(data)
        if kind == "eps":
            gs = tool("ps2pdf", "epstopdf")
            if gs:
                run([gs, *(["-dSAFER", "-dEPSCrop"] if gs == "ps2pdf" else []), src, *(["--outfile=" + src + ".pdf"] if gs == "epstopdf" else [src + ".pdf"])], src + ".pdf")
                src += ".pdf"
            elif not tool("inkscape"):
                sys.exit("eps needs ghostscript (ps2pdf) or inkscape")
        if src.endswith(".pdf") and tool("pdftocairo"):
            run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), src, out], out)
        elif tool("inkscape"):
            run(["inkscape", src, f"--pdf-page={page}", "--export-plain-svg", f"--export-filename={out}"], out)
        else:
            try:
                import fitz
            except ImportError:
                sys.exit("pdf to svg needs pdftocairo (poppler-utils), inkscape, or pip install pymupdf. Nothing was saved")
            with fitz.open(src) as doc, open(out, "w", encoding="utf-8") as f:
                f.write(doc[page - 1].get_svg_image())


def look(svg, png, width):
    """A picture of the drawing; False when nothing here can make one."""
    for t, cmd in (("rsvg-convert", ["-w", str(width), "-a", svg, "-o", png]), ("inkscape", [svg, f"--export-width={width}", f"--export-filename={png}"])):
        if tool(t) and run([t, *cmd], png, must=False):
            return True
    try:
        import cairosvg
        cairosvg.svg2png(url=svg, write_to=png, output_width=width)
        return True
    except Exception:      # not installed, or it raises any of a dozen kinds
        return False


def flat(im, name):
    """A transparent picture on a ground against which it shows; None when it is not transparent."""
    if im.mode != "RGBA" or im.getchannel("A").getextrema()[0] >= 250:
        return None
    import numpy as np
    from PIL import Image
    v = np.asarray(im).astype(float)
    on = v[..., 3] > 128
    ground = 255 if (float(v[on][:, :3].mean()) if on.any() else 0) < 140 else 30
    out = Image.new("RGB", im.size, (ground,) * 3)
    out.paste(im, mask=im.getchannel("A"))
    out.save(name + "_flat.png")
    print(f"NOTE  transparent: use {os.path.basename(name)}_flat.png to look at and to trace, on a {'white' if ground == 255 else 'dark'} ground (--mark {'dark' if ground == 255 else 'light'})")
    return name + "_flat.png"


def crop(svg, box, width):
    """Writes the shapes inside the box as plain paths, in the place of the old drawing."""
    import numpy as np
    from trace_mark import drawn, flat as line, numbers
    with open(svg, encoding="utf-8", errors="replace") as f:
        head = re.search(r"<(?:\w+:)?svg\b[^>]*>", f.read(), re.S)[0]
    at = lambda k: numbers((re.search(rf"\b{k}=[\"']([^\"']+)", head) or ["", ""])[1])
    v = at("viewBox") or [0, 0, *(at("width") or [0])[:1], *(at("height") or [0])[:1]]
    if len(v) != 4 or not v[2]:
        sys.exit("--crop: this drawing has no size of its own; choose the shapes in a drawing program")
    k = v[2] / width
    lo = np.array([v[0] + box[0] * k, v[1] + box[1] * k]); hi = lo + np.array(box[2:]) * k
    paths, no = drawn(svg)
    out, part, cuts = [], 0, 0
    for c, rings, cut in paths:
        p = np.concatenate([line(r, 8) for r in rings])
        a, b = p.min(0), p.max(0)
        if (a >= lo).all() and (b <= hi).all():
            cuts += cut
            d = " ".join("M%.4f %.4f " % tuple(r[0][0]) + " ".join("C" + " ".join("%.4f %.4f" % tuple(q) for q in x[1:]) for x in r) + "Z" for r in rings)
            out.append(f'<path fill="{html.escape(c)}" fill-rule="evenodd" d="{d}"/>')
        elif (b > lo).all() and (a < hi).all():
            part += 1
    if no:
        print(f"NOTE  left out: {', '.join(sorted(no))}")
    if not out:
        sys.exit(f"--crop: no whole shape in this box, {part} partly in it. The box is X Y W H in pixels of the png, {width} wide")
    if part:
        print(f"NOTE  {part} shapes lie only partly in the box and were left out: a frame or background, or is the box too small?")
    if cuts:
        sys.exit("refused: a clip path or mask cuts through shapes in this box. Use a drawing program")
    s = f'<svg xmlns="http://www.w3.org/2000/svg" width="{hi[0] - lo[0]:.3f}" height="{hi[1] - lo[1]:.3f}" viewBox="{lo[0]:.4f} {lo[1]:.4f} {hi[0] - lo[0]:.4f} {hi[1] - lo[1]:.4f}">' + "\n".join(out) + "</svg>"
    with open(svg, "w", encoding="utf-8") as f:
        f.write(s)


def pixels(data, name):
    """Upright, sRGB png. Returns (files, size)."""
    from PIL import Image, ImageCms, ImageOps
    Image.MAX_IMAGE_PIXELS = 400_000_000
    try:      # why: Pillow does not open heic by itself, not even with pillow-heif installed
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:      # Pillow raises many kinds
        sys.exit(f"cannot read this picture ({e}). Cut off while downloading, or damaged? heic and avif need a recent Pillow (pip install -U pillow pillow-heif)")
    if getattr(im, "n_frames", 1) > 1:
        print(f"NOTE  it has {im.n_frames} frames or pages; the first was taken")
        im.seek(0)
    lens = im.getexif().get_ifd(0x8769).get(41989)      # why: the numbers of EXIF for camera data, and its focal length at 35 mm
    if lens:
        print(f"lens: --focal-35 {lens} for solve_camera.py, if the photo is not cropped")
    icc, im = im.info.get("icc_profile"), ImageOps.exif_transpose(im)
    clear = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
    if im.mode in ("P", "PA", "LA") or im.mode == "L" and clear:
        im = im.convert("RGBA" if clear else "RGB")
    if icc:
        try:
            alpha = im.getchannel("A") if im.mode == "RGBA" else None
            base = im.convert("RGB") if alpha else im
            base = ImageCms.profileToProfile(base, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode="RGB")
            if alpha:
                base.putalpha(alpha)
            im = base
        except (ImageCms.PyCMSError, ValueError, OSError):
            print("NOTE  its colour profile could not be applied: do not take colours from it")
    if im.mode in ("I", "F") or im.mode.startswith("I;16"):
        import numpy as np
        v = np.asarray(im).astype(float)
        lo, hi = float(np.nanmin(v)), float(np.nanmax(v))
        lo, hi = (0, 65535) if im.mode != "F" and 255 < hi <= 65535 else (lo, hi)
        im = Image.fromarray((np.clip(np.nan_to_num((v - lo) / max(hi - lo, 1e-9)), 0, 1) * 255).astype(np.uint8))
        print(f"NOTE  more than 8 bits: values {lo:g} to {hi:g} became 0 to 255. For heights use the untouched file")
    if im.mode not in ("RGB", "RGBA", "L", "1"):
        im = im.convert("RGB")
    im.save(name + ".png")
    on = flat(im, name)
    return [name + ".png", *([on] if on else [])], im.size


def convert(data, kind, name, a):
    """(files, is it a drawing?, size in words)"""
    from PIL import Image
    if kind in ("svg", "pdf", "eps"):
        svg = name + ".svg"
        if kind == "svg":
            with open(svg, "wb") as f:
                f.write(data)
        else:
            to_svg(data, kind, svg, a.page)
        try:
            ET.parse(svg)
        except ET.ParseError as e:
            sys.exit(f"this svg is damaged or cut off ({e}). Nothing was saved")
        if a.crop:
            crop(svg, a.crop, a.width)
        with open(svg, encoding="utf-8", errors="replace") as f:
            t = f.read()
        bare = re.sub(r"<(?:\w+:)?(clipPath|mask|defs|symbol)\b.*?</(?:\w+:)?\1>", "", t, flags=re.S)
        shapes = re.findall(r"<(?:\w+:)?(path|polygon|polyline|rect|circle|ellipse|line|text|use)\b", bare)
        inside = re.findall(r"data:image/(?:png|jpe?g|webp|gif);base64,([A-Za-z0-9+/=\s]+)", t)
        if inside and all(k == "rect" or k == "use" for k in shapes) and len(shapes) < 3:
            print("NOTE  this svg is only a jacket around a picture: no curves in it. The picture itself was saved")
            os.remove(svg)
            data = base64.b64decode(max(inside, key=len))
            kind = what(data)
        elif not shapes:
            sys.exit("no shapes in this drawing" + (": it is a sprite. Pick its 'inline symbol' on the page" if "<symbol" in t else "") + ". Nothing was saved")
        else:
            gone = [u for u in re.findall(r"<(?:\w+:)?use\b[^>]*?href=[\"']#([^\"']+)", t) if not re.search(rf"\bid=[\"']{re.escape(u)}[\"']", t)]
            if gone:
                sys.exit(f"this drawing takes its shapes from {gone[0]}, which is not in it. On the page pick 'inline symbol {gone[0]}'. Nothing was saved")
            if inside or re.search(r"<(?:\w+:)?image\b", bare):
                print("NOTE  part of this drawing is a picture, not curves" + ("" if inside else ", and that picture is another file, so it is missing here"))
            if "text" in shapes:
                print("NOTE  it has text that needs its font: turn it into paths in a drawing program, else letters come out wrong")
            made = [svg]
            if look(svg, name + ".png", a.width):
                made.append(name + ".png")
                with Image.open(name + ".png") as im:
                    on = flat(im.convert("RGBA"), name)
                made += [on] if on else []
            elif a.to == "png":
                sys.exit("svg to png needs rsvg-convert, inkscape, or pip install cairosvg. Without --to png the svg is saved")
            else:
                print("NOTE  no picture could be made of it here (rsvg-convert, inkscape, cairosvg): open the svg itself to look at it")
            base = os.path.basename(name)
            if a.to == "png":
                made.remove(svg)
                print(f"ok   drawn at {a.width} px wide")
            elif kind != "svg" and not a.crop:
                print(f"ok   curves of the WHOLE page {a.page}. For a logo on it: look at the png, then the same command with another name and --crop X Y W H")
            else:
                print(f"ok   real curves, {len(shapes)} shapes. Next for a logo: trace_mark.py {base}.svg mark.json --width MM")
            return made, True, f"{len(shapes)} shapes"
    if a.to == "svg":
        sys.exit("refused: this is a picture of pixels, and an svg around it holds no curves. Look for the drawing (press kit, manual in pdf, Wikimedia Commons), or trace it: trace_mark.py")
    if a.crop:
        sys.exit("--crop is for drawings; scripts for photos take corners themselves")
    got, (w, h) = pixels(data, name)
    with open(f"{name}.orig.{kind}", "wb") as f:
        f.write(data)
    print(f"ok   {w} x {h} pixels" + (". Small: is there a larger one, or the drawing? Making it larger adds nothing" if max(w, h) < 600 else ""))
    return [*got, f"{name}.orig.{kind}"], False, f"{w} x {h}"


def words(a):
    """The page as text, a pdf as it is: what a number in the book is checked against."""
    from common import words_of
    data, at = get(a.url)
    kind = what(data)
    name = os.path.splitext(a.out)[0] if a.out.lower().endswith((".txt", ".pdf", ".html")) else a.out
    out = name + (".pdf" if kind == "pdf" else ".txt")
    if kind not in ("pdf", "html") and (b"\0" in data[:4096] or kind):
        sys.exit("this is a picture, not a page with words. Fetch it without --text; a number read from a drawing gets  read: x y w h  in the book")
    if os.path.exists(out):
        sys.exit(f"{out} exists already; choose another name")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    if kind == "pdf":
        with open(out, "wb") as f:
            f.write(data)
    else:
        with tempfile.TemporaryDirectory() as d:
            raw = os.path.join(d, "page.html" if kind == "html" else "page.txt")
            with open(raw, "wb") as f:
                f.write(data)
            t = "\n".join(l.strip() for l in words_of(raw).splitlines() if l.strip())
        if len(t) < 40:
            sys.exit("the page holds no words: a login, a consent page, or filled in by a script? Ask the user to save it, or write what it says to the file yourself. Nothing was saved")
        with open(out, "w", encoding="utf-8") as f:
            f.write(t + "\n")
    log = os.path.join(os.path.dirname(os.path.abspath(out)), "images.csv")
    new = not os.path.exists(log)
    with open(log, "a", newline="", encoding="utf-8") as f:
        w_ = csv.writer(f)
        if new:
            w_.writerow(["file", "url", "page", "date", "sha1", "size", "licence"])
        w_.writerow([os.path.basename(out), at or os.path.abspath(a.url), "", datetime.date.today().isoformat(), hashlib.sha1(read_bytes(out)).hexdigest(), len(data), a.licence])      # of the file as saved: check_book.py sees when it was changed
    print("saved", out)
    print("RESULT read it: do the sizes you need stand in it, for this version and year? A row of the book that cites this source is checked against this file")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("url"); ap.add_argument("out"); ap.add_argument("--pick", type=int); ap.add_argument("--match", default="")
    ap.add_argument("--to", choices=("auto", "png", "svg"), default="auto"); ap.add_argument("--width", type=int, default=2000)
    ap.add_argument("--page", type=int, default=1); ap.add_argument("--licence", default=""); ap.add_argument("--mm", type=float, help="real width of the logo"); ap.add_argument("--fill"); ap.add_argument("--crop", type=float, nargs=4, metavar=("X", "Y", "W", "H"))
    ap.add_argument("--text", action="store_true", help="keep the words of a page, or a pdf, as proof of the sizes it states")
    a = ap.parse_args()
    if a.text:
        return words(a)
    name = os.path.splitext(a.out)[0] if a.out.lower().endswith(KIND) else a.out
    if a.mm is not None and (a.mm <= 0 or a.to == "png"):
        sys.exit("--mm: the real width in mm, above 0, and not together with --to png")
    if not os.path.basename(name) or not 16 <= a.width <= 16000:
        sys.exit("give a name for the file, such as refs/logo, and a --width between 16 and 16000")
    page = a.url if not os.path.exists(a.url) else ""
    data, at = get(largest(a.url))
    kind = what(data)
    if kind == "html":
        data, at = choose(data, at, a)
        kind = what(data)
    if kind in ("", "html"):
        sys.exit("this is no picture, but " + ("a web page: a login, a consent page or an error?" if kind else "something else") + " Nothing was saved")
    taken = [name + e for e in (".svg", ".png", "_flat.png", *((".json",) if a.mm else ())) if os.path.exists(name + e)]
    if taken:
        sys.exit(f"{taken[0]} exists already; choose another name")
    os.makedirs(os.path.dirname(os.path.abspath(name)), exist_ok=True)
    sha = hashlib.sha1(data).hexdigest()
    with tempfile.TemporaryDirectory() as d:      # all or nothing: no half files in the way of a second try
        got, lines, size = convert(data, kind, os.path.join(d, os.path.basename(name)), a)
        made = [os.path.join(os.path.dirname(name), os.path.basename(g)) for g in got]
        for g, m in zip(got, made):
            shutil.move(g, m)
    log = os.path.join(os.path.dirname(os.path.abspath(name)), "images.csv")
    new = not os.path.exists(log)
    with open(log, "a", newline="", encoding="utf-8") as f:
        w_ = csv.writer(f)
        if new:
            w_.writerow(["file", "url", "page", "date", "sha1", "size", "licence"])
        for m in made:
            w_.writerow([os.path.basename(m), at or os.path.abspath(a.url), page if page != at else "", datetime.date.today().isoformat(), sha, size, a.licence])
    for m in made:
        print("saved", m)
    print(f"RESULT look at it, then its row in sources.md" + ("" if lines else " (kind: photo only when you opened its page and it is no render or scale model)") + f":\n| p? | C | open | {'drawing' if lines else 'unsure'} | {made[0].replace(os.sep, '/')} | | | | | | {a.licence or 'unknown'} |")
    if not a.mm:
        return 0
    if not lines:
        im = next((m for m in made if m.endswith("_flat.png")), name + ".png")
        print(f"FAIL no curves: this logo is a picture of pixels. Look for an svg or pdf of it first. None to be had? Then trace it: trace_mark.py {im} {name}.json --corners ... --size W H")
        return 1
    cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "trace_mark.py"), name + ".svg", name + ".json", "--width", str(a.mm), *(["--fill", a.fill] if a.fill else [])]
    sys.stdout.flush()
    done = subprocess.run(cmd).returncode
    if done:
        print(f"The logo itself was saved. After choosing or repairing: trace_mark.py {name}.svg {name}.json --width {a.mm:g}")
    return done


if __name__ == "__main__":
    told(main)
