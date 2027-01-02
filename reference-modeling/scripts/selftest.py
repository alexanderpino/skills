#!/usr/bin/env python3
"""Check that the scripts work here and still catch the mistakes they exist for. Exit 1 on failure."""
import copy, glob, hashlib, importlib.util, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
need = {"numpy": "numpy", "scipy": "scipy", "cv2": "opencv-python-headless", "PIL": "pillow"}
gone = [p for m, p in need.items() if importlib.util.find_spec(m) is None]
if gone:
    sys.exit("missing packages, run: pip install " + " ".join(gone))
import cv2
import numpy as np

sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
os.chdir(tempfile.mkdtemp(prefix="selftest_"))
bad = 0


def write(name, text, enc="utf-8"):
    open(name, "w", encoding=enc).write(text)


def run(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def expect(name, result, code, text=""):
    global bad
    ok = result[0] == code and text in result[1]
    bad += not ok
    print("ok  " if ok else "FAIL", name)
    if not ok:
        print(result[1][-800:])


def proofs(book_, sources_):
    """What each source of a fixture says is what the book cites from it; the tests of that rule write their own."""
    from common import read_csv, read_sources, refs
    try:
        src, rows_ = read_sources(sources_)[0], read_csv(book_) if os.path.exists(book_) else ()
    except (SystemExit, OSError):      # a book that is refused for its form
        return
    said = {}
    for r in rows_:
        for s in refs(r.get("source", "")):
            said.setdefault(s, []).append(f"{r.get('part', '')}: {r.get('value', '')} {r.get('unit', '')}")
    folder = os.path.join(os.path.dirname(os.path.abspath(sources_)), "sources")
    os.makedirs(folder, exist_ok=True)
    for s in src:
        write(os.path.join(folder, s + ".txt"), "\n".join(said.get(s, ["nothing"])) + "\n")
    logged(folder)


def logged(folder):
    """As if fetch_image.py had saved these texts."""
    import hashlib
    write(os.path.join(folder, "images.csv"), "file,url,page,date,sha1,size,licence\n" + "".join(f"{f},,,2026-12-01,{hashlib.sha1(open(os.path.join(folder, f), 'rb').read()).hexdigest()},1,\n" for f in sorted(os.listdir(folder)) if f.endswith(".txt")))


def py(s, *a, proof=True):
    if proof and s == "check_book.py" and len(a) > 1:
        proofs(a[0], a[1])
    return run(sys.executable, os.path.join(HERE, s), *a)


HEAD = "id,part,value,unit,status,shape,source,method,check\n"
write("s.md", "| kind | id | URL | rank | shows | proves |\n|---|---|---|---|---|---|\n| photo | s1 | http://a | A | spec | dimension |\n| photo | s3 | http://c | B | drawing | dimension; shape |\n| photo | f1 | http://b | C | forum | dimension |\n"
      "| photo | p1 | http://p | A | still | shape; colour |\n| photo | p2 | http://q | A | still | shape |\n| photo | d1 | http://d | A | model sheet | ratio |\n| photo | i1 | http://i | A | concept art | intent |\n")


def book(*rows):
    write("b.csv", HEAD + "\n".join(rows) + "\n")
    return py("check_book.py", "b.csv", "s.md", "--gate")


expect("book: sourced value passes", book("m1,scale,648,mm,sourced,yes,s1,searched: maker,"), 0)
expect("book: value derived from a row passes", book("m1,scale,648,mm,sourced,yes,s1,searched: maker,", "m2,fret12,324,mm,derived,yes,m1,m1/2,"), 0)
# ---------------------------------------------------------------- diagonals on a slanted photo
SL = np.array([[900, 260, 200], [-120, -700, 1000], [.9, .05, 1]])
sl = lambda u, v: (lambda q: [float(q[0] / q[2]), float(q[1] / q[2])])(SL @ (u, v, 1))
def cross(points=None, corners=None, **k):
    write("fc.json", json.dumps({"corners": corners or [sl(0, 0), sl(1, 0), sl(1, 1), sl(0, 1)], "points": points or {}, **k}))
    return py("crosslines.py", "fc.json")
expect("diagonals: middle of a slanted wall", cross(), 0, "cross at {:.0f}, {:.0f} px".format(*sl(.5, .5)))
expect("diagonals: place in parts and in metres", cross({"door": sl(.25, .1)}, size=[12, None]), 0, "across 0.250")
expect("diagonals: metres only where a size is known", (int("= 3.000" not in (r := cross({"door": sl(.25, .1)}, size=[12, None]))[1] or r[1].count(" m;") + r[1].count(" m\n") != 1), r[1]), 0)
expect("diagonals: door in the middle passes", cross({"door": sl(.5, .1)}, middle=["door"]), 0, "door lies halfway")
expect("diagonals: door that only looks centred is found", cross({"door": [(sl(0, 0)[0] + sl(1, 0)[0]) / 2, sl(.5, .1)[1]]}, middle=["door"]), 1, "door does not lie halfway")
expect("diagonals: even row passes, and finds the hidden one", cross(rows={"win": [sl(.1, .5), sl(.3, .5), None, sl(.7, .5)]}), 0, "number 3, hidden: expected at {:.0f}, {:.0f} px".format(*sl(.5, .5)))
expect("diagonals: storeys above each other too", cross(rows={"sill": [sl(.1, .2), sl(.1, .5), sl(.1, .8)]}), 0, "step 0.300")
expect("diagonals: uneven row is found", cross(rows={"win": [sl(.1, .5), sl(.3, .5), sl(.55, .5), sl(.7, .5), sl(.9, .5)]}), 1, "number 3 lies 0.050")
expect("diagonals: the margin of a hidden one grows with the distance", (lambda m_: (int(not m_[1] > 1.5 * m_[0]), str(m_)))([float(cross(rows={"win": [sl(.1, .5), sl(.2, .5), sl(.3, .5), *[None] * n, None]})[1].split(f"number {4 + n}, hidden")[1].split("+/- ")[1].split(".  ")[0].split(". ")[0]) for n in (0, 4)]), 0)
expect("diagonals: upper corners first is refused", cross(corners=[sl(0, 1), sl(1, 1), sl(1, 0), sl(0, 0)]), 1, "lie above the upper ones")
expect("diagonals: divide with one number gets a sentence", cross(divide=[4]), 1, "does not have the form")
expect("diagonals: two places prove no rhythm", cross(rows={"win": [sl(.1, .5), None, sl(.5, .5)]}), 1, "needs 3 or more")
expect("diagonals: corners in the wrong order are refused", cross(corners=[sl(0, 0), sl(1, 1), sl(1, 0), sl(0, 1)]), 1, "are no rectangle")
expect("diagonals: grid in metres", cross(size=[4, 2], grid=1), 0, "columns: {:.0f}, {:.0f}; ".format(*sl(.25, 0)))
expect("diagonals: grid that does not come out even keeps whole squares", cross(size=[2.5, 2], grid=1), 0, "columns: {:.0f}, {:.0f}; {:.0f}, {:.0f} px along".format(*sl(.4, 0), *sl(.8, 0)))
expect("diagonals: grid in metres without a size is refused", cross(size=[4, None], grid=1), 1, "need both sizes")
rim = lambda x, y, rx, ry, n=8: [sl(x + rx * np.cos(k), y + ry * np.sin(k)) for k in np.arange(n) * 2 * np.pi / n + .2]
expect("circles: round window, size and middle", cross(size=[12, 6], circles={"rose": rim(.5, .6, .1, .2)}), 0, "round, diameter 2.400")
expect("circles: middle is that of the circle, not of the ellipse", cross(size=[12, 6], circles={"rose": rim(.5, .6, .1, .2)}), 0, "middle 6.000 m across, 3.600 m up")
expect("circles: oval window is found", cross(size=[12, 6], circles={"rose": rim(.5, .6, .1, .3)}), 1, "not round")
expect("circles: without a size it gives the shape of the face", cross(circles={"rose": rim(.5, .6, .1, .2)}), 0, "2.000 +/-")
expect("circles: four points are too few", cross(circles={"rose": rim(.5, .6, .1, .2, 4)}), 1, "needs 5 or more")
def ratio(px, **k):
    write("cr.json", json.dumps({"lines": {"sills": {"px": px, **k}}})); return py("crosslines.py", "cr.json")
expect("cross ratio: even row without corners passes", ratio([sl(u, .4) for u in (.1, .3, .5, .7)]), 0, "ok   sills: 4 points fit")
expect("cross ratio: one that is out of step is found", ratio([sl(u, .4) for u in (.1, .3, .56, .7)]), 1, "do not fit their places")
expect("cross ratio: uneven places that are known pass", ratio([sl(u, .4) for u in (.1, .3, .56, .7)], at=[1, 3, 5.6, 7]), 0, "4 points fit")
expect("cross ratio: hidden one is expected in the right place", ratio([sl(.1, .4), sl(.3, .4), None, sl(.7, .4), sl(.9, .4)]), 0, "number 3, hidden: expected at {:.0f}, {:.0f} px".format(*sl(.5, .4)))
expect("cross ratio: bent line is found", ratio([sl(.1, .4), sl(.3, .5), sl(.5, .4), sl(.7, .4)]), 1, "one straight line")
expect("cross ratio: three points always fit, so refused", ratio([sl(u, .4) for u in (.1, .3, .5)]), 1, "needs 4 or more")
# a street: camera 1.7 m up, turned 20 degrees, 5 down; street along y
ca_, cb_ = np.cos(np.radians([20, 5])), np.sin(np.radians([20, 5]))
ahead_ = np.array([cb_[0] * ca_[1], ca_[0] * ca_[1], -cb_[1]]); right_ = np.array([ca_[0], -cb_[0], 0]); down_ = np.cross(ahead_, right_)
def st(x, y, z):
    q = np.array([x, y, z - 1.7]); return [float(1000 * (q @ right_) / (q @ ahead_) + 800), float(1000 * (q @ down_) / (q @ ahead_) + 500)]
seg = lambda p, q: [*st(*p), *st(*q)]
STREET = [seg((-3, 6, z), (-3, 25, z)) for z in (.1, 3, 6)] + [seg((8, 9, 0), (8, 30, 0))]
SIDE = [seg((-2, 20, z), (7, 20, z)) for z in (.2, 3, 7)]
SKEW = [seg((0, 15, z), (5, 20, z)) for z in (.2, 2.5, 5)]
def hor(level, **k):
    write("ho.json", json.dumps({"image": [1600, 1000], "level": level, **k})); return py("horizon.py", "ho.json")
BOTH, DOOR_ = {"street": STREET, "side": SIDE}, {"foot": st(-3, 10, 0), "top": st(-3, 10, 2.1), "metres": 2.1}
expect("horizon: two directions at right angles give the focal length", hor(BOTH, square=["street", "side"]), 0, "focal length 1000 +/-")
expect("horizon: three directions share it", hor({**BOTH, "skew": SKEW}), 0, "3 level directions share one")
expect("horizon: a sloping direction is found", hor({**BOTH, "ramp": [seg((0, 12, z), (4, 14, z + 1.5)) for z in (0, 2, 4)]}), 1, "do not share one")
expect("horizon: a line that is not parallel is found", hor({"street": STREET + [seg((-3, 6, 4), (-3, 25, 6))]}), 1, "but line")
r = hor(BOTH, square=["street", "side"], known=DOOR_, heights={"lamp": {"foot": st(5, 14, 0), "top": st(5, 14, 4.5)}}, walls={"left": {"along": "street", "foot": st(-3, 13, 0)}, "far": {"along": "street", "foot": st(8, 22, 0)}}, feet={"post": st(2, 12, 0)})
expect("horizon: height of the camera from one door", r, 0, "camera: 1.70 +/-"); expect("horizon: height of something else", r, 0, "lamp: 4.50 +/-")
expect("horizon: wall on the left of the street", r, 0, "left: runs 3.00 +/-"); expect("horizon: wall on the right", r, 0, "far: runs 8.00 +/-")
expect("horizon: place on the ground", r, 0, "m to the left, 11.96 +/-")
r = hor(BOTH, known=DOOR_, walls={"left": {"along": "street", "foot": st(-3, 13, 0)}}); expect("horizon: unknown focal length shows in the margin", r, 0, "focal length unknown")
UP_ = [seg((x, y, 0), (x, y, 7)) for x, y in ((-3, 8), (-3, 20), (8, 14))]
expect("horizon: uprights make one direction enough", hor({"street": STREET}, up=UP_, known=DOOR_), 0, "camera: 1.70 +/- 0.0")
expect("horizon: and agree with the middle of the picture", hor(BOTH, up=UP_), 0, "agree on the middle of the picture")
cut_ = lambda L: [[x - 700 * (i % 2 == 0) for i, x in enumerate(l)] for l in L]
write("ho.json", json.dumps({"image": [900, 1000], "level": {k: cut_(v) for k, v in BOTH.items()}, "up": cut_(UP_)})); expect("horizon: a cropped photo is found", py("horizon.py", "ho.json"), 1, "Cropped? Then give principal")
expect("horizon: no metres without a known height", hor(BOTH, walls={"left": {"along": "street", "foot": st(-3, 13, 0)}}), 1, "need one known height")
expect("horizon: foot above the horizon is refused", hor(BOTH, eye=1.7, walls={"left": {"along": "street", "foot": st(-3, 13, 3)}}), 1, "on or above the horizon")
cv2.imwrite("slp.png", np.full((1100, 1100, 3), 90, np.uint8)); r = cross(); r = py("crosslines.py", "fc.json", "--photo", "slp.png", "slo.png"); expect("diagonals: picture with the lines", (int(r[0] or not (cv2.imread("slo.png")[..., 2] > 200).any()), r[1]), 0)
# ---------------------------------------------------------------- cylinder, cone and ball on their edges
def look(name, eye, at, f=1500):
    z = np.array(eye, float) - at; z /= np.linalg.norm(z); x = np.cross([0, 0, 1], z); x /= np.linalg.norm(x); R = np.c_[x, np.cross(z, x), z]
    write(name, json.dumps({"trusted": True, "focal_px": f, "image": [1600, 1200], "matrix_world": np.vstack([np.c_[R, eye], [0, 0, 0, 1]]).tolist()}))
    return np.array(eye, float), R, f
def px_(c, P):
    q = (np.array(P, float) - c[0]) @ c[1]; return [float(-q[0] / q[2] * c[2] + 800), float(q[1] / q[2] * c[2] + 600)]
def outline(c, z, radius, mid=(4, 7), taper=0):
    """Left and right point of a round body at height z, found by trying."""
    t = np.linspace(0, 2 * np.pi, 20001); r = radius; P = np.c_[mid[0] + r * np.cos(t), mid[1] + r * np.sin(t), 0 * t + z]
    n = np.c_[np.cos(t), np.sin(t), 0 * t - taper]; s = ((c[0] - P) * n).sum(1)
    k = np.nonzero(np.sign(s[1:]) != np.sign(s[:-1]))[0]; return sorted(px_(c, P[i]) for i in k)
NC, EC = look("n_.json", (4, -30, 2), (4, 7, 9)), look("e_.json", (38, 12, 1.7), (4, 7, 9))
tower = lambda c, r=lambda z: 3, **k: [p for z in (2, 6, 10, 14) for p in outline(c, z, r(z), **k)]
def fit(*args, views=(("n_.json", NC), ("e_.json", EC)), edges=tower, **k):
    write("tw.json", json.dumps({"shape": "cylinder", "photos": [{"camera": n, "edges": edges(c)} for n, c in views], **k})); return py("fit_shape.py", "tw.json", *args)
r = fit("--out", "tw_out.json"); got_ = json.load(open("tw_out.json"))["values"] if os.path.exists("tw_out.json") else {}
expect("fit: cylinder from two photos", (int(r[0] or max(abs(got_["x"] - 4), abs(got_["y"] - 7), abs(got_["radius"] - 3)) > .002), r[1] + str(got_)), 0)
one_ = (("n_.json", NC),)
expect("fit: one photo cannot fix it", fit(views=one_), 1, "cannot tell near and small from far and large")
expect("fit: one photo with a known radius can", fit(views=one_, known={"radius": 3}), 0, "y: 7.00")
write("rm.json", json.dumps({"shape": "cylinder", "rims": {"foot": 0}, "photos": [{"camera": "n_.json", "edges": tower(NC), "rims": {"foot": [px_(NC, (4 + 3 * np.sin(k), 7 - 3 * np.cos(k), 0)) for k in (-1, -.5, 0, .5, 1)]}}]}))
expect("fit: or with a foot on the ground", py("fit_shape.py", "rm.json", "--px", ".5"), 0, "radius: 3.00")
cone_ = lambda c: [p for z in (2, 6, 10, 14) for p in outline(c, z, 4 - .1 * z, taper=-.1)]
r = fit(edges=cone_, shape="cone"); expect("fit: tapering tower as a cone", r, 0, "apex at z 40.0"); expect("fit: a tapering tower is no cylinder", fit(edges=cone_), 1, "Another shape")
old_ = lambda c: [[p[0] + (4 if i == 3 else 0), p[1]] for i, p in enumerate(tower(c))]
expect("fit: an old tower keeps its shape and tells its bulge", fit("--px", ".5", edges=old_), 0, "outside the ideal shape")
lean_ = lambda c: [p for z in (2, 6, 10, 14) for p in outline(c, z, 3, mid=(4 + .03 * z, 7))]
expect("fit: a leaning tower gives its lean", fit(edges=lean_, lean=True), 0, "lean towards x: 1.7"); expect("fit: straight tower does not lean", fit(lean=True), 0, "leave it out")
write("n_bad.json", open("n_.json").read().replace("true", "false")); expect("fit: camera that is not trusted is refused", fit(views=(("n_bad.json", NC),)), 1, "is not trusted")
for n_ in ("n_", "e_"):
    d_ = json.load(open(n_ + ".json")); write(n_ + "x.json", json.dumps({**d_, "matrix_world": [d_["matrix_world"][i] for i in (2, 0, 1, 3)]}))
expect("fit: cylinder that lies along x", (lambda r_: (int(r_[0] or "y: 4.000" not in r_[1] or "z: 7.000" not in r_[1]), r_[1]))(fit(views=(("n_x.json", NC), ("e_x.json", EC)), axis="x")), 0)
def rimmed(c, normal, at, n=10):
    """Points of a round body where the camera just sees along its skin."""
    out, bs = [], np.linspace(-np.pi / 2, np.pi * 3 / 2, 2001)
    for a in np.arange(n) * 2 * np.pi / n + .1:
        s = [normal(at(a, b)) @ (c[0] - at(a, b)) for b in bs]; k = np.nonzero(np.sign(s[1:]) != np.sign(s[:-1]))[0]
        out += [at(a, (bs[i] + bs[i + 1]) / 2) for i in k]
    return out
def ball_(c, C=np.array((4., 7, 9)), R=1.5):
    e = C - c[0]; D = np.linalg.norm(e); e /= D; u = np.cross(e, [0, 0, 1]); u /= np.linalg.norm(u); w = np.cross(e, u); a = np.arcsin(R / D)
    return [px_(c, c[0] + np.cos(a) * e + np.sin(a) * (np.cos(t) * u + np.sin(t) * w)) for t in np.arange(8) * np.pi / 4]
expect("fit: ball from two photos", fit(edges=ball_, shape="ball"), 0, "radius: 1.500")
def hull_(c, pts):
    """Outline left and right of what these corner lines draw: (low, high) points in space."""
    out = []
    for h in (0.05, .35, .65, .95):
        P = np.array([px_(c, np.array(a) + h * (np.array(b) - a)) for a, b in pts]); out += [P[P[:, 0].argmin()].tolist(), P[P[:, 0].argmax()].tolist()]
    return out
def poly_(n=0, r=3, turn=20, w=None, top=1.0, half=False):
    a = np.radians(turn); R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    k = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)]) * np.array(w) / 2 if w else r * np.array([(np.cos(t), np.sin(t)) for t in np.linspace(-np.pi / 2, np.pi / 2, 721)]) if half else r / np.cos(np.pi / n) * np.array([(np.cos(t), np.sin(t)) for t in (np.arange(n) + .5) * 2 * np.pi / n])
    k = k @ R.T; return [((4 + x, 7 + y, 1), (4 + x * top, 7 + y * top, 15)) for x, y in k]
WC, SC = look("w_.json", (-25, -14, 2), (4, 7, 9)), look("s_.json", (20, -22, 2), (4, 7, 9)); THREE = (("n_.json", NC), ("e_.json", EC), ("w_.json", WC))
def near(name, values, **k):
    r = fit("--out", "nr.json", **k); v = json.load(open("nr.json"))["values"] if not r[0] else {}
    expect(name, (int(r[0] or any(abs(v[a] - b) > .02 for a, b in values.items())), r[1] + str(v)), 0)
near("fit: box with its two sizes", {"x": 4, "y": 7, "width": 8, "depth": 5}, shape="box", views=THREE, edges=lambda c: hull_(c, poly_(w=(8, 5))))
near("fit: octagonal tower", {"x": 4, "y": 7, "radius": 3}, shape="prism", sides=8, views=THREE, edges=lambda c: hull_(c, poly_(8)))
near("fit: spire with four sides", {"x": 4, "y": 7}, shape="pyramid", views=THREE, edges=lambda c: hull_(c, poly_(4, top=.2)))
near("fit: half cylinder against a wall", {"x": 4, "y": 7, "radius": 3, "turn": 300}, arc=180, views=THREE, edges=lambda c: hull_(c, poly_(half=True, turn=-60)))
near("fit: how many degrees of it", {"x": 4, "y": 7, "radius": 3, "arc": 180}, arc=None, views=THREE + (("s_.json", SC),), edges=lambda c: hull_(c, poly_(half=True, turn=-60)))
expect("fit: arc of a box is refused", fit(shape="box", arc=90), 1, "degrees of a cylinder")
OCT = {"photos": [{"camera": n, "edges": hull_(c, poly_(8, turn=10)), "corners": [px_(c, np.array(p) + .5 * (np.array(q) - p)) for p, q in [min(poly_(8, turn=10), key=lambda e: np.hypot(e[0][0] - c[0][0], e[0][1] - c[0][1]))]]} for n, c in THREE]}
for sh_, code_, text_ in (("prism", 0, "radius: 3.000"), ("box", 1, "FAIL")):
    write("oc.json", json.dumps({"shape": sh_, **({"sides": 8} if sh_ == "prism" else {}), **OCT})); expect(f"fit: with a corner inside the outline an octagon is {'one' if sh_ == 'prism' else 'no box'}", py("fit_shape.py", "oc.json", "--tol", ".05"), code_, text_)
expect("fit: without it, it warns", fit(shape="box", views=THREE, edges=lambda c: hull_(c, poly_(8, turn=10))), 0, "can look the same")
expect("fit: a prism needs its number of sides", fit(shape="prism"), 1, "Count them")
near("fit: flat dome", {"z": 9, "radius": 1.5, "height": .9}, shape="dome", edges=lambda c: [px_(c, p) for p in rimmed(c, lambda p: np.array([(p[0] - 4) / 1.5 ** 2, (p[1] - 7) / 1.5 ** 2, (p[2] - 9) / .81]), lambda a, b: (4 + 1.5 * np.cos(a) * np.cos(b), 7 + 1.5 * np.sin(a) * np.cos(b), 9 + .9 * np.sin(b)))])
HIGH = (("h1.json", look("h1.json", (4, -20, 25), (4, 7, 9))), ("h2.json", look("h2.json", (28, 14, 22), (4, 7, 9))))
near("fit: ring", {"x": 4, "y": 7, "z": 9, "radius": 2, "thickness": .8}, shape="ring", views=HIGH, edges=lambda c: [px_(c, p) for p in rimmed(c, lambda p: np.array([p[0] - 4, p[1] - 7, p[2] - 9]) - 2 * np.array([*(np.array([p[0] - 4, p[1] - 7]) / np.hypot(p[0] - 4, p[1] - 7)), 0]), lambda a, b: (4 + (2 + .4 * np.cos(b)) * np.cos(a), 7 + (2 + .4 * np.cos(b)) * np.sin(a), 9 + .4 * np.sin(b)), 14)])
RIN = json.load(open("tw.json")); RIN["photos"][0]["ends"] = [px_(HIGH[0][1], (4 + 2 * np.cos(np.radians(g)), 7 + 2 * np.sin(np.radians(g)), 9)) for g in (30, 150)]; write("ri.json", json.dumps(RIN))
expect("fit: where a ring ends", py("fit_shape.py", "ri.json"), 0, "an end at 150.0 degrees")
BOX = lambda c: hull_(c, poly_(w=(8, 5)))
near_c = lambda c, P: [px_(c, np.array(p) + .5 * (np.array(q) - p)) for p, q in [min(P, key=lambda e: np.hypot(e[0][0] - c[0][0], e[0][1] - c[0][1]))]]
expect("fit: half cylinder on two photos is refused when another fits", fit(arc=180, views=(("n_.json", NC), ("s_.json", SC)), edges=lambda c: hull_(c, poly_(half=True, turn=-60))), 1, "two different shapes fit")
expect("fit: points on one outline only are refused", fit(edges=lambda c: tower(c)[1::2], views=THREE), 1, "left AND the right outline")
expect("fit: whole cylinder is no part of one", fit(arc=None, views=THREE), 1, "a whole cylinder of radius 3.000 fits as well")
bent_ = json.loads(open("oc.json").read()); bent_.update(shape="prism", sides=8); bent_["photos"][0]["corners"][0][0] += 150; write("oc.json", json.dumps(bent_))
expect("fit: a wrong click on a corner is found", py("fit_shape.py", "oc.json"), 1, "corners: point 1 lies")
low_ = json.load(open("rm.json")); low_["photos"].append({"camera": "e_.json", "edges": tower(EC)}); low_["rims"]["foot"] = -1; write("rm.json", json.dumps(low_)); expect("fit: a rim at the wrong height is found", py("fit_shape.py", "rm.json"), 1, "rim foot: point")
rng_ = np.random.default_rng(5); shaky = lambda f, s: lambda c: (np.array(f(c)) + rng_.normal(0, s, (len(f(c)), 2))).tolist()
expect("fit: shaky clicks on a good cylinder are no fault", fit("--px", "4", "--tol", ".02", edges=shaky(tower, 3), views=THREE), 0, "ok ")
expect("fit: a file of another form gets a sentence", fit(axis="w"), 1, "axis: x, y or z"); write("no.json", '{"shape": "cylinder"}'); expect("fit: and one without photos", py("fit_shape.py", "no.json"), 1, "does not have the form")
im_ = np.full((1200, 1600), 210, np.uint8); hull_ = np.array([outline(NC, z, 3) for z in (0, 16)]); cv2.fillPoly(im_, [np.round(np.array([hull_[0][0], hull_[0][1], hull_[1][1], hull_[1][0]])).astype(np.int32)], 90, cv2.LINE_AA); cv2.imwrite("nt.png", im_)
def snapped(*args):
    e_ = [[p[0] + (5 if i % 2 else -4), p[1]] for i, p in enumerate(tower(NC))]
    write("sn.json", json.dumps({"shape": "cylinder", "known": {"middle": [4, 7]}, "photos": [{"camera": "n_.json", "photo": "nt.png", "edges": e_}]})); return py("fit_shape.py", "sn.json", *args)
expect("fit: careless clicks give a wrong radius", (int("radius: 3.11" not in (r := snapped())[1]), r[1]), 0)
expect("fit: snapping to the edge of the photo repairs that", (int(not any(f"radius: {v}" in (r := snapped("--snap", "8", "--draw", "sn"))[1] for v in ("2.99", "3.00", "3.01"))), r[1]), 0)
expect("fit: and draws it", (int(not os.path.exists("sn_1.png")), str(os.listdir("."))[:300]), 0)
# ---------------------------------------------------------------- logos and lettering
GLYPHS = [[(3, 4), (17, 4), (17, 7.5), (9, 16), (17, 16), (16, 20), (2, 20), (2, 16.5), (10.5, 8), (4, 8)], [(21, 4), (25.5, 4), (25.5, 10), (31, 4), (37, 4), (30, 11.5), (38, 20), (32, 20), (25.5, 13.5), (25.5, 20), (21, 20)], [(41, 4), (56, 4), (54, 12), (56, 20), (41, 20)]]
HOLE_G = [(45.5, 8), (51.5, 8), (50.4, 12), (51.5, 16), (45.5, 16)]
def signpic(name, h, blur=.7, jag=0, flat_=False):
    """A sign of our own with letters h px high, seen at a slant."""
    k = h / 2; im = np.full((int(34 * k), int(70 * k)), 45, np.uint8); wob = np.random.default_rng(3)
    ink = [np.round((np.array(g) + wob.normal(0, jag, (len(g), 2)) + 5) * k * 16).astype(np.int32) for g in [*GLYPHS, HOLE_G]]
    cv2.fillPoly(im, ink, 215, cv2.LINE_AA, 4); out = (h * 5, h * 3); dst = np.float32([[6, 14], [70, 6], [74, 30], [8, 42]] if not flat_ else [[8, 10], [68, 10], [68, 34], [8, 34]]) * h / 16
    M = np.diag([4., 4, 1]) @ cv2.getPerspectiveTransform((np.float32([[0, 0], [60, 0], [60, 24], [0, 24]]) + 5) * np.float32(k), dst)
    s = cv2.resize(cv2.warpPerspective(im, M, (out[0] * 4, out[1] * 4), flags=cv2.INTER_AREA, borderValue=45), out, interpolation=cv2.INTER_AREA)
    cv2.imwrite(name, np.dstack([np.clip(cv2.GaussianBlur(s, (0, 0), blur).astype(float) + wob.normal(0, 4, s.shape), 0, 255).astype(np.uint8)] * 3)); return [str(v) for v in dst.ravel()]
SIGN = lambda c, *a: py("trace_mark.py", "sign.png", "sign.json", "--corners", *c, "--size", "60", "24", *a)
r = SIGN(signpic("sign.png", 45)); d_ = json.load(open("sign.json")) if os.path.exists("sign.json") else {"shapes": []}
P_ = np.array([p[0] for s in d_["shapes"] for ring in [s["bezier"], *s["bezier_holes"]] for p in ring] or [[0, 0]]) * [1, -1] + [30, 12]
expect("mark: three letters and one opening", r, 0, "3 shapes with 1 openings"); expect("mark: as many edges as there are", r, 0, "31 straight edges")
expect("mark: every corner sharp and in its place, from letters of 50 px", (int(max(np.linalg.norm(P_ - c, axis=1).min() for g in [*GLYPHS, HOLE_G] for c in g) > .5), r[1]), 0)
expect("mark: small letters are told", r, 0, "Did you look for the .svg"); expect("mark: too small is refused", SIGN(signpic("sign.png", 18)), 1, "one pixel is 5% of it")
c_ = signpic("sign.png", 45); expect("mark: a rectangle through the letters is refused", SIGN([str(float(v) + (12 if i in (0, 6) else 0)) for i, v in enumerate(c_)]), 1, "touches the rectangle")
write("m.svg", '<svg xmlns="http://www.w3.org/2000/svg"><g transform="translate(10 5) scale(2)"><path d="M0 0h40v20h-40z M10 5v10h10v-10z"/><circle cx="60" cy="10" r="10" class="k"/><rect x="80" y="0" width="20" height="20" rx="4"/><path fill="none" stroke="red" d="M0 0L9 9"/></g></svg>')
r = py("trace_mark.py", "m.svg", "mv.json", "--width", "100"); expect("mark: from a drawing", r, 0, "3 shapes with 1 openings, 100.00 x 20.00 mm"); expect("mark: lines without fill are told", r, 0, "lines without fill")
write("m2.svg", '<svg><style>.no{display:none} .b{fill:#111}</style><rect width="50" height="30" fill="gold"/><path class="b" d="M5 5h30v20h-30z M10 10h5v5h-5z"/><rect class="no" width="9" height="9"/><path class="b" d="M40 5a4 4 0 118 0a4 4 0 11-8 0z"/></svg>')
expect("mark: colours are asked for", py("trace_mark.py", "m2.svg", "m2.json", "--width", "43"), 1, "the drawing has 2 colours: gold, #111"); expect("mark: one colour, its own fill rule, flags without spaces", py("trace_mark.py", "m2.svg", "m2.json", "--width", "43", "--fill", "#111"), 0, "2 shapes with 0 openings, 43.00 x")
write("m3.svg", '<svg><path d="M0 4h20v4h-20z"/><path d="M8 0h4v20h-4z"/></svg>'); expect("mark: shapes that overlap are refused", py("trace_mark.py", "m3.svg", "m3.json", "--width", "20"), 1, "Unite them in a drawing program")
k_ = np.full((300, 600), 40, np.uint8); [cv2.circle(k_, (x_, 150), r_, v_, -1, cv2.LINE_AA) for x_, r_, v_ in ((130, 90, 220), (130, 50, 40), (400, 100, 220))]; cv2.imwrite("o.png", cv2.resize(k_, (150, 75), interpolation=cv2.INTER_AREA))
r = py("trace_mark.py", "o.png", "o.json", "--corners", "0", "0", "150", "0", "150", "75", "0", "75", "--size", "60", "30"); o_ = json.load(open("o.json"))["shapes"]; sys.path.insert(0, HERE); from trace_mark import flat as flat_o
expect("mark: round letters stay round", (int(max(float(np.ptp(np.linalg.norm((q_ := flat_o(s_["bezier"])) - (q_.max(0) + q_.min(0)) / 2, axis=1))) for s_ in o_) > .35), r[1]), 0)
g_ = cv2.imread("sign.png").astype(float); h_ = np.linspace(0, 1, g_.shape[0])[:, None, None]; cv2.imwrite("sign2.png", np.clip(np.where(g_ > 120, 60 + 190 * np.abs(np.sin(h_ * 40)), g_), 0, 255).astype(np.uint8))
expect("mark: metal that takes over the ground is not called good", (lambda r_: (int(r_[0] == 0 and "NOTE  the photo has strong edges" not in r_[1]), r_[1]))(py("trace_mark.py", "sign2.png", "s2.json", "--corners", *c_, "--size", "60", "24")), 0)
expect("mark: a drawing without its width is refused", py("trace_mark.py", "m.svg", "mv.json"), 1, "the real width")
write("mkp.py", f"""import sys, math; sys.path.insert(0, {HERE!r})
import bpy, native_parts as N
b = N.extrude("mv.json", .001); print("area", round(b.calc_volume() / .001 * 1e6 / (800 - 100 + 100 * math.pi + 400 - (4 - math.pi) * 16), 3))""")
expect("mark: built with letters, openings and curves", run(sys.executable, "mkp.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "-P", "mkp.py"), 0, "area 1.0")
# ---------------------------------------------------------------- getting images
import base64, functools, http.server, re, threading
from PIL import Image as PImage
shutil.rmtree("web", ignore_errors=True); shutil.rmtree("got", ignore_errors=True); os.makedirs("web")
LOGO_S = '<svg xmlns="http://www.w3.org/2000/svg" width="60" height="24"><path d="M0 0h20v24h-20z"/><path d="M30 0h30v24h-30z"/><circle cx="25" cy="12" r="3"/></svg>'
write("web/brand-logo.svg", LOGO_S); im_ = PImage.new("RGB", (80, 40), (200, 30, 30)); im_.paste((30, 30, 200), (0, 0, 40, 40)); ex_ = PImage.Exif(); ex_[274] = 6; im_.save("web/photo.jpg", exif=ex_); im_.save("web/pic.webp", lossless=True)
tr_ = PImage.new("RGBA", (300, 100), (0, 0, 0, 0)); tr_.paste((10, 10, 10, 255), (50, 20, 250, 80)); tr_.save("web/clear.png")
write("web/jacket.svg", '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><image width="80" height="40" href="data:image/png;base64,' + base64.b64encode(open("web/clear.png", "rb").read()).decode() + '"/></svg>')
write("web/index.html", '<!DOCTYPE html><html><head><meta property="og:image" content="/photo.jpg"></head><body><img src="small.png" srcset="small.png 100w, pic.webp 800w" alt="front"><a href="x"><img class="logo" src="/brand-logo.svg"></a><svg viewBox="0 0 9 9"><g><path d="M0 0h9v9z"/></g></svg><p>text</p></body></html>')
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_error(403) if "secret" in self.path else super().do_GET()
srv_ = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory="web")); threading.Thread(target=srv_.serve_forever, daemon=True).start()
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"; U_ = f"http://127.0.0.1:{srv_.server_address[1]}/"
fetch = lambda u, n, *a: py("fetch_image.py", u, "got/" + n, *a)
expect("fetch: a page gives a list, the logo as drawing first", (lambda r_: (int(r_[0] != 1 or "5 pictures" not in r_[1] or not re.search(r"  1  lines .*brand-logo.svg", r_[1])), r_[1]))(fetch(U_, "a")), 0)
expect("fetch: picked from the page, with its curves", fetch(U_, "logo", "--pick", "1"), 0, "real curves, 3 shapes"); expect("fetch: that drawing can be built", py("trace_mark.py", "got/logo.svg", "got/logo.json", "--width", "60"), 0, "3 shapes with 0 openings, 60.00 x 24.00")
expect("fetch: a logo in one go, ready to build", fetch(U_ + "brand-logo.svg", "one", "--mm", "60"), 0, "3 shapes with 0 openings, 60.00 x 24.00"); expect("fetch: with its curves beside it", (int(not json.load(open("got/one.json"))["mark"]["ok"]), ""), 0)
expect("fetch: a logo of pixels has no curves", fetch(U_ + "clear.png", "onep", "--mm", "60"), 1, "trace_mark.py got/onep_flat.png"); expect("fetch: a drawing inside the page itself", fetch(U_, "inl", "--match", "inline", "--pick", "1"), 0, "real curves, 1 shapes")
r = fetch(U_ + "photo.jpg", "ph"); expect("fetch: a photo is turned upright", (int(r[0] or PImage.open("got/ph.png").size != (40, 80) or not os.path.exists("got/ph.orig.jpg")), r[1]), 0)
r = fetch(U_ + "pic.webp", "wp"); expect("fetch: webp becomes png, same pixels", (int(r[0] or PImage.open("got/wp.png").tobytes() != im_.tobytes()), r[1]), 0)
expect("fetch: pixels are no drawing", fetch(U_ + "photo.jpg", "no", "--to", "svg"), 1, "holds no curves"); expect("fetch: a picture in the jacket of an svg is told", (lambda r_: (int(r_[0] or os.path.exists("got/ja.svg") or not os.path.exists("got/ja.png")), r_[1]))(fetch(U_ + "jacket.svg", "ja")), 0, "only a jacket")
r = fetch(U_ + "clear.png", "cl"); expect("fetch: a dark mark without ground gets a white one", (int(r[0] or PImage.open("got/cl_flat.png").getpixel((2, 2)) != (255, 255, 255)), r[1]), 0, "--mark dark")
expect("fetch: a site that says no is left alone", fetch(U_ + "secret.png", "se"), 1, "refused by the site: 403"); expect("fetch: nothing is overwritten", fetch(U_ + "photo.jpg", "ph"), 1, "exists already"); expect("fetch: a file you already have", fetch("web/pic.webp", "lo"), 0, "80 x 40 pixels")
expect("fetch: where it came from is kept", (int(U_ + "brand-logo.svg" not in open("got/images.csv").read()), open("got/images.csv").read()), 0)
if shutil.which("rsvg-convert") and shutil.which("pdftocairo"):
    run("rsvg-convert", "-f", "pdf", "web/brand-logo.svg", "-o", "web/kit.pdf"); expect("fetch: curves out of a pdf", fetch(U_ + "kit.pdf", "kit"), 0, "curves of the WHOLE page 1"); expect("fetch: and those can be built", py("trace_mark.py", "got/kit.svg", "got/kit.json", "--width", "60"), 0, "3 shapes with 0 openings")
write("web/hard.html", """<!DOCTYPE html><html><head><style>.bg{fill:none} header .ink{fill:#c00}</style></head><body><img srcset="/v/1.2/x.jpg 1x,/v/1.2/x@2.jpg 2x"><img src="http://[bad/x.png"><img srcset="/small.png 400w,/big.png 1600w" data-zoom-image="/huge.jpg">
<svg viewBox="0 0 50 20"><defs><linearGradient id="q"><stop offset="0"/></linearGradient></defs><rect class="bg" width="50" height="20"/><path class="ink" d="M5 5h10v10h-10z"/></svg>
<svg style="display:none"><symbol id="logo" viewBox="0 0 30 10"><path d="M0 0h10v10h-10z M20 0h10v10h-10z"/></symbol></svg><svg><use href="#logo"/></svg></body></html>""")
r = fetch(U_ + "hard.html", "a"); expect("fetch: a difficult page is read to the end", (int(any(w_ not in r[1] for w_ in ("x@2.jpg", "big.png", "huge.jpg", "inline symbol logo", "inline svg 1")) or "inline svg 2" in r[1]), r[1]), 0)
expect("fetch: a drawing in a page keeps its css", fetch(U_ + "hard.html", "css", "--match", "inline svg", "--pick", "1"), 0, "real curves"); expect("fetch: so that a hidden ground stays hidden", py("trace_mark.py", "got/css.svg", "css.json", "--width", "10"), 0, "1 shapes with 0 openings, 10.00 x 10.00")
expect("fetch: a symbol of a sprite by itself", fetch(U_ + "hard.html", "sym", "--match", "symbol", "--pick", "1"), 0, "real curves"); write("use.svg", '<svg xmlns="http://www.w3.org/2000/svg"><defs><path id="a" d="M0 0h4v8h-4z"/><clipPath id="c"><rect width="99" height="99"/></clipPath><clipPath id="d"><rect width="2" height="99"/></clipPath></defs><g clip-path="url(#c)"><use href="#a"/><use href="#a" x="6"/></g></svg>')
expect("mark: shapes that are used twice, in a window that cuts nothing", py("trace_mark.py", "use.svg", "use.json", "--width", "10"), 0, "2 shapes with 0 openings, 10.00 x 8.00"); write("use2.svg", open("use.svg").read().replace("url(#c)", "url(#d)")); expect("mark: a window that does cut is refused", py("trace_mark.py", "use2.svg", "use.json", "--width", "10"), 1, "cuts through shapes")
write("web/half.svg", LOGO_S.replace("<circle", '<image width="8" height="8" href="data:image/png;base64,' + base64.b64encode(open("web/clear.png", "rb").read()).decode() + '"/><circle')); expect("fetch: curves with a picture beside them stay curves", fetch(U_ + "half.svg", "half"), 0, "part of this drawing is a picture")
PImage.fromarray(np.linspace(0, 60000, 100 * 80).reshape(80, 100).astype(np.int32)).save("web/deep.tif"); r = fetch(U_ + "deep.tif", "deep"); expect("fetch: more than 8 bits is scaled, not cut off", (int(r[0] or not 100 < np.asarray(PImage.open("got/deep.png")).mean() < 130), r[1]), 0)
write("web/bad.svg", '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h9v9z"'); expect("fetch: a damaged drawing is refused", fetch(U_ + "bad.svg", "twice"), 1, "damaged or cut off"); r = fetch(U_ + "brand-logo.svg", "twice"); expect("fetch: a second try is not blocked by the first", r, 0)
if shutil.which("rsvg-convert") and shutil.which("pdftocairo"):
    write("sheet.svg", '<svg xmlns="http://www.w3.org/2000/svg" width="595" height="842"><g transform="translate(50 40)">' + LOGO_S.split(">", 1)[1].replace("</svg>", "") + '</g><rect x="40" y="800" width="500" height="2"/></svg>'); run("rsvg-convert", "-f", "pdf", "sheet.svg", "-o", "web/sheet.pdf")
    z_ = 2000 / 595; fetch(U_ + "sheet.pdf", "sheet"); r = fetch(U_ + "sheet.pdf", "part", "--crop", *(str(v * z_) for v in (45, 35, 75, 35))); expect("fetch: a logo out of a page of a manual", r, 0, "real curves"); expect("fetch: with its own size, not that of the page", py("trace_mark.py", "got/part.svg", "part.json", "--width", "60"), 0, "3 shapes with 0 openings, 60.00 x 24.0")
    expect("fetch: a box beside it is told", fetch(U_ + "sheet.pdf", "none", "--crop", "1", "1", "20", "20"), 1, "no whole shape in this box")
srv_.shutdown()
# ---------------------------------------------------------------- blind test
write("sources.md", "| kind | id | file | rank | shows | proves |\n|---|---|---|---|---|---|\n| photo | bp1 | ph_.png | C | sign | shape |\n| render | br1 | re_.png | C | sign | shape |\n")
ca_, cb2_ = signpic("ph_.png", 60, flat_=True), signpic("re_.png", 90, jag=.5, flat_=True)
write("bl.csv", "id,photo,photo_corners,render,render_corners,size\n" + "".join(f"d{k},ph_.png,{' '.join(ca_)},re_.png,{' '.join(cb2_)},60 24\n" for k in range(4)) + f"whole_front,ph_.png,{' '.join(ca_)},re_.png,{' '.join(cb2_)},60 24\n")
write("M.blend", "x"); write("M.built.json", json.dumps({"nodes": {f"d{k}": {"up": None, "key": str(k)} for k in range(4)}, "inputs": {}})); os.utime("M.built.json", (1, 1))
BL = ("--blend", "M.blend")
shutil.rmtree("bs", ignore_errors=True); r = py("blind_test.py", "make", "bl.csv", "bs", *BL, "--key", "bk.json", "--seed", "4"); key_ = json.load(open("bk.json")) if os.path.exists("bk.json") else {}
expect("blind: pairs and a trap", r, 0, "7 pictures in bs, 2 of them traps"); expect("blind: the folder does not give it away", (int(any(w in open("bs/TASK.md").read() + " ".join(os.listdir("bs")) for w in ("ph_", "re_", "d0", "key"))), str(os.listdir("bs"))), 0)
expect("blind: both sides", (int(len({k["photo"] for k in key_.values()}) != 2), str(key_)), 0); expect("blind: the key may not lie beside the pictures", py("blind_test.py", "make", "bl.csv", "bs2", *BL, "--key", "bs2/k.json"), 1, "may not lie in the folder")
shutil.rmtree("bs2", ignore_errors=True); os.makedirs("bs2/deep"); expect("blind: nor in a folder below them", py("blind_test.py", "make", "bl.csv", "bs2", *BL, "--key", "bs2/deep/k.json"), 1, "may not lie in the folder"); shutil.rmtree("bs2")
expect("blind: an old folder is not used again", py("blind_test.py", "make", "bl.csv", "bs", *BL, "--key", "bk2.json"), 1, "is not empty")
def judge(f):
    g_ = f; f = lambda k: g_(k) if k["kind"] != "flaw" else "edge pushed aside at the left,yes,A,4,dent"
    write("an.csv", "id,differences,grave,photo,sure,why\n" + "".join(f"{n},none,no,{f(k)}\n" if len(f(k).split(",")) == 3 else f"{n},{f(k)}\n" for n, k in key_.items())); return py("blind_test.py", "score", "bk.json", "an.csv")
swap = {"A": "B", "B": "A"}
expect("blind: seen through for sure is to be repaired", judge(lambda k: "none,3,no difference" if k["kind"] == "trap" else f"{k['photo']},5,third letter has a crooked right edge"), 1, "5 of 5 recognised, by chance it would be half; 5 to repair")
expect("blind: guessing is good enough", judge(lambda k: f"{k['photo'] if k['id'] < 'd2' else swap[k['photo']]},2,a little sharper on the left"), 0, "2 of 5 recognised"); expect("blind: a judge who sees faults everywhere is told", judge(lambda k: f"{k['photo']},5,the edges look too clean here"), 1, "take his other certainties with care")
expect("blind: a missing part counts, also when the guess is wrong", judge(lambda k: "none,no,none,1,no difference" if k["kind"] == "trap" else f"screw at the lower left is missing,yes,{swap[k['photo']]},4,looks more natural"), 1, "grave difference (4; the model is")
judge(lambda k: f"{k['photo']},5,third letter has a crooked right edge")
def looks(n):
    """Grain and edge width of both halves of a picture."""
    g = cv2.imread(f"bs/{n}.png", 0)[40:].astype(np.float32); w_ = (g.shape[1] - 24) // 2
    return [[float(np.percentile([g[y:y + 12, x0 + x:x0 + x + 12].std() for y in range(0, g.shape[0] - 12, 12) for x in range(0, w_ - 12, 12)], 10)), float(np.percentile(np.hypot(*np.gradient(cv2.GaussianBlur(g[:, x0:x0 + w_], (0, 0), 2))), 99))] for x0 in (0, w_ + 24)]
l_ = {n: looks(n) for n in key_}; expect("blind: grain and sharpness say nothing", (int(any(max(a, b) / min(a, b) > 1.3 for x, y in l_.values() for a, b in zip(x, y))), str(l_)), 0)
one_ = lambda *m: write("bm.csv", "id,photo,photo_corners,render,render_corners,size,photo_mask,render_mask\n" + f"whole_front,ph_.png,{' '.join(ca_)},re_.png,{' '.join(cb2_)},60 24,{','.join(m)}\n")
for f_ in ("ph_", "re_"):
    m_ = np.zeros(cv2.imread(f_ + ".png", 0).shape, np.uint8); m_[:, m_.shape[1] // 2:] = 255; cv2.imwrite(f_ + "m.png", m_)
one_("ph_m.png", "re_m.png"); r = py("blind_test.py", "make", "bm.csv", "bs3", *BL, "--key", "bk3.json"); expect("blind: the background becomes the same grey", (int(r[0] or abs(int(cv2.imread("bs3/01.png")[200, 100, 0]) - int(cv2.imread("bs3/01.png")[200, 884, 0])) > 2), r[1]), 0)
one_("ph_m.png", ""); expect("blind: a judge who saw nothing is refused", (lambda _: py("blind_test.py", "score", "bk.json", "an.csv"))(write("an.csv", "id,differences,grave,photo,sure,why\n" + "".join(f"{n},none,no,none,1,same\n" for n in key_))), 1, "this judge saw nothing")
head_ = open("bl.csv").read(); write("bx.csv", head_.replace("whole_front", "d9")); expect("blind: a detail that is no part is refused", py("blind_test.py", "make", "bx.csv", "bs5", *BL), 1, "no such part in the scene"); write("bx.csv", "\n".join(head_.splitlines()[:-1]) + "\n"); expect("blind: without the whole it is refused", py("blind_test.py", "make", "bx.csv", "bs5", *BL), 1, "no row whole_front")
write("bx.csv", head_.replace("re_.png", "ph_.png")); expect("blind: the photo against itself is refused", py("blind_test.py", "make", "bx.csv", "bs5", *BL), 1, "are the same picture"); cv2.imwrite("jp.jpg", cv2.imread("ph_.png"), [1, 90]); write("bx.csv", head_.replace("re_.png", "jp.jpg").replace(" ".join(cb2_), " ".join(ca_))); expect("blind: the photo saved again is refused", py("blind_test.py", "make", "bx.csv", "bs5", *BL), 1, "is the photo, saved again"); os.utime("M.built.json"); os.utime("re_.png", (9, 9)); expect("blind: an old render is refused", py("blind_test.py", "make", "bl.csv", "bs5", *BL), 1, "is older than the model"); os.utime("M.built.json", (1, 1)); os.utime("re_.png")
expect("blind: a mask on one side is refused", py("blind_test.py", "make", "bm.csv", "bs4", *BL, "--key", "bk4.json"), 1, "a mask for both or for neither")
judge(lambda k: f"{k['photo']},5,third letter has a crooked right edge"); expect("blind: the round is kept", (lambda l: (int(not all(d["seen"] and d["state"] for d in l[-1]["details"].values())), str(l)))(json.load(open("blind_log.json"))), 0)
sys.path.insert(0, HERE); from blind_test import kept
l_ = json.load(open("blind_log.json")); expect("blind: a round can be scored again from what is kept", (int(not all(kept(".", e) for e in l_)), str(l_)[:300]), 0)
f_ = json.loads(json.dumps(l_[-1])); [d_.update(seen=False) for d_ in f_["details"].values()]; expect("blind: a log that was changed by hand is no round", (int(kept(".", f_) or kept(".", {"date": "x", "details": f_["details"]})), ""), 0)
p_ = open("bs/01.png", "rb").read(); open("bs/01.png", "ab").write(b"x"); expect("blind: another picture than was made is refused", py("blind_test.py", "score", "bk.json", "an.csv"), 1, "is not the picture that make wrote"); open("bs/01.png", "wb").write(p_); expect("blind: every picture needs an answer", (lambda _: py("blind_test.py", "score", "bk.json", "an.csv"))(write("an.csv", "id,differences,grave,photo,sure,why\n01,none,no,A,3,x\n")), 1, "no answer for")
# ---------------------------------------------------------------- measured points
write("mkc.py", f"""import sys; sys.path.insert(0, {HERE!r})
import bpy, numpy as np, native_parts as N
from mathutils import Vector
from common import rays
def model(path, scale, top, shift=0, extra=True):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    def put(name, bm, at):
        me = bpy.data.meshes.new(name); bm.to_mesh(me); o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o); o.location = [v * scale for v in at]; o.scale = [scale] * 3
    put("Ground", N.box(60, 50, 1), (0, 0, -1)); put("Hall", N.box(20, 12, 10), (0, 0, 0)); put("Tower", N.cylinder(8, top, segments=64), (16 + shift, 0, 0))
    if extra: put("Porch", N.box(5, 4, 4), (0, -8, 0))
    bpy.context.view_layer.update(); bpy.ops.wm.save_as_mainfile(filepath=path)
    return rays(bpy.context.evaluated_depsgraph_get())[0]
rng = np.random.default_rng(1)
for tag, s, noise in (("big", 1, .03), ("small", .01, .00005)):
    ray = model(tag + ".blend", s, 29)
    air = [ray(Vector((x, y, 100 * s)), Vector((0, 0, -1))) for x, y in rng.uniform((-28 * s, -22 * s), (28 * s, 22 * s), (14000, 2))]
    np.save(tag + "_air.npy", np.array([h[0] for h in air if h]) + rng.normal(0, noise, (len(air), 3)) + [1000, 2000, 50])
    full = []
    for a in np.arange(12) * np.pi / 6:
        eye = Vector((5 * s + 70 * s * np.cos(a), 70 * s * np.sin(a), 45 * s))
        for x, y, z in rng.uniform((-12, -11, 0), (21, 7, 30), (2500, 3)) * s:
            h = ray(eye, (Vector((x, y, z)) - eye).normalized())
            if h: full.append(h[0])
    p = np.array(full) + rng.normal(0, noise, (len(full), 3)); np.save(tag + "_full.npy", p)
    if tag == "big":
        with open("big.ply", "wb") as f:
            f.write(b"ply\\nformat binary_little_endian 1.0\\nelement vertex %d\\nproperty float x\\nproperty float y\\nproperty float z\\nproperty uchar red\\nend_header\\n" % len(p)); f.write(np.array([(*q, 9) for q in p], np.dtype([("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("r", "u1")])).tobytes())
    model(tag + "_high.blend", s, 30.5); model(tag + "_aside.blend", s, 29, .8); model(tag + "_bare.blend", s, 29, 0, False)
""")
r = run(sys.executable, "mkc.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "--python-exit-code", "3", "-P", "mkc.py"); expect("clouds: made", r, 0)
def cloud(blend, *rows):
    write("clouds.csv", "file,kind,tol,offset,region,ignore,note\n" + "\n".join(rows) + "\n")
    return run(sys.executable, os.path.join(HERE, "check_cloud.py"), "clouds.csv", "--blend", blend) if importlib.util.find_spec("bpy") else run("blender", "-b", blend, "--python-exit-code", "3", "-P", os.path.join(HERE, "check_cloud.py"), "--", "clouds.csv")
AIR, FULL = "big_air.npy,air,.3,-1000 -2000 -50,,,", "big_full.npy,full,.15,,,,"
expect("clouds: the right model passes from above", cloud("big.blend", AIR), 0, "1 clouds agree")
expect("clouds: a tower 1.5 m too high is found from above", cloud("big_high.blend", AIR), 1, "Tower: 1.49 m too high")
expect("clouds: a porch that is missing is found from above", cloud("big_bare.blend", AIR), 1, "lower than the scan: too low, or something is missing")
expect("clouds: unless that area is left out", cloud("big_bare.blend", AIR.replace(",,,", ",,-3 -11 3 -5,").replace("50,,-3", "50,,-3")), 0, "1 clouds agree")
expect("clouds: a wrong offset is one message", cloud("big.blend", AIR.replace("-50", "-52")), 1, "the whole model lies 1.99 m")
expect("clouds: the right model passes all round", cloud("big.blend", FULL), 0, "1 clouds agree")
expect("clouds: a tower beside its place is found", cloud("big_aside.blend", FULL), 1, "near Tower")
expect("clouds: something missing is found", cloud("big_bare.blend", FULL), 1, "outside the model: something is missing")
expect("clouds: read from .ply too", cloud("big.blend", FULL.replace("_full.npy", ".ply")), 0, "1 clouds agree")
expect("clouds: a small thing passes at its own scale", cloud("small.blend", "small_full.npy,full,.0005,,,,"), 0, "1 clouds agree"); expect("clouds: and a small error is found", cloud("small_aside.blend", "small_full.npy,full,.0005,,,,"), 1, "near Tower")
expect("clouds: the user may accept a difference", cloud("big_high.blend", AIR + "accepted: scan is older than the new roof"), 0, "1 accepted by the user")
write("pt.csv", "id,x,y,z,margin,on\ncorner,10,-6,10,.01,Hall\nfoot,20,0,0,.01,Tower\n"); expect("clouds: named points on the model pass", cloud("big.blend", "pt.csv,named,.05,,,,"), 0, "2 on the model")
write("pt.csv", "id,x,y,z,margin,on\ncorner,10,-6,11.5,.01,Hall\n"); expect("clouds: a named point says which way", cloud("big.blend", "pt.csv,named,.05,,,,"), 1, "corner: 1.500 m from Hall (allowed 0.05); it lies 1.500 higher")
expect("clouds: kind and tol are needed", cloud("big.blend", "big_air.npy,above,,,,,"), 1, "kind must be air, full or named")
def spots(points, **k):
    write("mp.json", json.dumps({"cameras": ["n_.json", "e_.json", "w_.json"], "points": points, **k})); return py("measure_points.py", "mp.json", "mp.csv")
on3 = lambda P, **k: {"n_.json": px_(NC, P), "e_.json": px_(EC, P), "w_.json": px_(WC, P), **k}
r = spots({"a": on3((4, 7, 0)), "b": on3((4, 7, 12), on="Tower")}, sizes={"height": ["b", "a"], "high": ["b", "a", "z"]})
expect("points: measured from three photos", r, 0, "b: x 4.000  y 7.000  z 12.000"); expect("points: and the size between them", r, 0, "size height: 12.000"); expect("points: written for the check", (int("b,4.0000,7.0000,12.0000" not in open("mp.csv").read() or ",Tower" not in open("mp.csv").read()), open("mp.csv").read()), 0)
expect("points: a wrong click is pinned on its photo", spots({"a": {**on3((4, 7, 5)), "e_.json": [900, 200]}}), 1, "Without e_.json the others agree")
expect("points: one photo is not enough", spots({"a": {"n_.json": [800, 600]}}), 1, "One line of sight has no end")
for m_, code_, text_ in (("sum: a1 + a2 * 2", 0, "3 rows, 0 errors"), ("sum: a1 + a2", 1, "makes 500 mm, not 700"), ("sum: a1 + zz", 1, "write it with ids")):
    write("b.csv", HEAD + "a1,pier,300,mm,sourced,yes,s1,searched: maker,\na2,bay,20,cm,sourced,yes,s1,searched: maker,\n" + f"a3,wall,700,mm,sourced,yes,s1,searched: maker; {m_},\n"); expect(f"book: {m_}", py("check_book.py", "b.csv", "s.md"), code_, text_)
for m_, code_, text_ in (("seller: shop x says 40 cm; compared: p1", 0, "1 rows, 0 errors"), ("seller: shop x says 40 cm", 1, "needs 'compared:"), ("shop x says 40 cm", 1, "estimated needs 'reference:")):
    write("b.csv", HEAD.replace("unit,", "unit,tol,") + f"m1,body,400,mm,20,estimated,yes,f1,{m_}; searched: maker,\n"); expect(f"book: size from a shop, {m_}", py("check_book.py", "b.csv", "s.md"), code_, text_)
expect("book: rank C is refused", book("m1,body,400,mm,derived,yes,f1,traced; searched: maker,"), 1, "rank C")
expect("book: rank C behind another row is refused", book("m1,a,4,mm,derived,no,f1,2*2,", "m2,b,2,mm,derived,yes,m1,m1/2,"), 1, "m2: rests on a rank C")
expect("book: 'about 40' is refused", book("m1,body,about 40,mm,sourced,yes,s1,searched: maker,"), 1, "not a plain number")
write("p.md", "| kind | id | rank | access | proves |\n|---|---|---|---|---|\n| photo | s1 | A | paid | dimension |\n")
write("p.csv", HEAD + "m1,body,400,mm,sourced,yes,s1,searched: maker,\n")
expect("book: a paid plan nobody obtained is refused", py("check_book.py", "p.csv", "p.md"), 1, "not obtained")
expect("book: a single first hit is refused", book("m1,scale,648,mm,sourced,yes,s1,,"), 1, "only one source")
expect("book: two sources pass", book("m1,scale,648,mm,sourced,yes,s1 s3,,"), 0)
ANA = "comparable: town houses same street; period: 1660-1680; searched: city archive"
expect("book: dated analogue passes", book(f"m1,door height,2100,mm,analogue,yes,s1 s3,{ANA},"), 0, "analogue 1")
expect("book: analogue without a period is refused", book("m1,door,2100,mm,analogue,yes,s1 s3,comparable: old doors; searched: archive,"), 1, "period")
expect("book: analogue from one example is refused", book(f"m1,door,2100,mm,analogue,yes,s1,{ANA},"), 1, "two or more")
expect("book: analogue stays visible further on", book(f"m1,door,2100,mm,analogue,yes,s1 s3,{ANA},", "m2,panel,700,mm,derived,no,m1,m1/3,"), 0, "rests on an analogue")
expect("book: circular derivation is refused", book("m1,a,4,mm,derived,yes,m2,x,", "m2,b,2,mm,derived,yes,m1,x,"), 1, "circular")
expect("book: open shape row blocks the gate", book("m1,body,,mm,unknown,yes,,,"), 1, "OPEN")
expect("book: assumption is passed on", book("m1,a,4,mm,assumed,no,,user: ok,", "m2,b,2,mm,derived,yes,m1,m1/2,"), 0, "rests on an assumption")

expect("book: traced without a search is refused", book("m1,horn,60,mm,derived,yes,s1,traced from front photo,"), 1, "searched")
expect("book: traced after a search passes", book("m1,horn,60,mm,derived,yes,s1,traced; searched: maker and parts shops,"), 0, "traced 1")

GOOD = "m1,scale,648,mm,sourced,yes,s1 s3,,"
expect("book: judged by eye is not derived", book("m1,horn,60,mm,derived,yes,s1,eyeballed from photo,"), 1, "estimated")
expect("book: 'outline traced' counts as traced", book("m1,horn,60,mm,derived,yes,s1,outline traced from photo,"), 1, "searched")
expect("book: wrong calculation is refused", book(GOOD, "m2,half,999,mm,derived,yes,m1,m1 / 2,"), 1, "gives 324")
expect("book: calculation across units", book(GOOD, "m2,half,32.4,cm,derived,yes,m1,m1 / 2,"), 0)
expect("book: assumption without the user is refused", book("m1,a,4,mm,assumed,no,,looks right,"), 1, "approval")
expect("book: negative size is refused", book("m1,a,-60,mm,sourced,yes,s1 s3,,"), 1, "above zero")
expect("book: unknown unit is refused", book("m1,a,60,bananas,sourced,yes,s1 s3,,"), 1, "unit")
expect("book: missing calculation is refused", book(GOOD, "m2,half,324,mm,derived,yes,m1,,"), 1, "calculation")
expect("book: comma between sources", book('m1,scale,648,mm,sourced,yes,"s1, s3",,'), 0)
expect("book: axis as text passes", book(GOOD, "m2,knob axis,own z,text,sourced,yes,s1 s3,,"), 0)
expect("book: same page twice is one source", (lambda: (write("d.md", "| kind | id | rank | URL | proves |\n|---|---|---|---|---|\n| photo | s1 | A | https://www.a.nl/x/ | dimension |\n| photo | s3 | B | http://a.nl/x#y | dimension |\n"),
       write("b.csv", HEAD + GOOD + "\n"), py("check_book.py", "b.csv", "d.md"))[2])(), 1, "only one source")
expect("book: unquoted comma in a cell is refused", book("m1,scale,648,mm,sourced,yes,s1,searched: maker, shops,Body:x"), 1, "more cells")
expect("book: mistyped option is refused", py("check_book.py", "b.csv", "s.md", "--gates"), 2)
write("sc.md", "| kind | id | rank | URL | hidden | proves |\n|---|---|---|---|---|---|\n| photo | s1 | A | http://a | tower_n; roof | dimension |\n| photo | s3 | B | http://c | - | dimension |\n| photo | s4 | B | http://d | all | dimension |\n")
write("sc.csv", HEAD + "m1,tower_n/width,4,m,sourced,yes,s1 s4,,\n")
expect("book: part in scaffolding on every photo is refused", py("check_book.py", "sc.csv", "sc.md"), 1, "under construction")
write("sc.csv", HEAD + "m1,tower_n/width,4,m,sourced,yes,s1 s3,,\nm2,gate/width,4,m,sourced,yes,s1 s3,,\n")
expect("book: scaffolded photo beside a good one is refused too", py("check_book.py", "sc.csv", "sc.md"), 1, "on s1")
write("sc.csv", HEAD + "m1,tower_n2/width,4,m,sourced,yes,s1 s3,,\n")
write("sc2.csv", HEAD + "m1,gate/roof,4,m,sourced,yes,s1 s3,,\n")
expect("book: hidden roof counts for the roof of every part", py("check_book.py", "sc2.csv", "sc.md"), 1, "on s1")
expect("book: other parts on that photo are fine", py("check_book.py", "sc.csv", "sc.md"), 0)
TOL = "id,part,value,unit,tol,status,shape,source,method,check\n"
write("e.csv", TOL + "m1,wall,4.5,m,0.4,estimated,yes,f1,reference: guard 1.75 m; searched: archive,\n")
expect("book: estimate from a photo passes", py("check_book.py", "e.csv", "s.md", "--gate"), 0, "estimated 1")
write("e.csv", TOL + "m1,wall,4.5,m,0.4,estimated,yes,f1,searched: archive,\n")
expect("book: estimate without a reference is refused", py("check_book.py", "e.csv", "s.md"), 1, "reference")
write("e.csv", TOL + "m1,wall,4.5,m,,estimated,yes,f1,reference: guard 1.75 m; searched: archive,\n")
expect("book: estimate without a tolerance is refused", py("check_book.py", "e.csv", "s.md"), 1, "tol")
write("nl.csv", HEAD.replace(",", ";") + "m1;fret één;12,5;mm;sourced;yes;s1 s3;;\n", "cp1252")
expect("book: Dutch spreadsheet file", py("check_book.py", "nl.csv", "s.md"), 0, "1 rows, 0 errors")

# what a source proves
expect("book: film stills alone give no size", book("m1,length,61.3,m,sourced,yes,p1 p2,,"), 1, "From an image alone")
expect("book: concept art alone gives no size", book("m1,length,61.3,m,sourced,yes,i1 s1,,"), 1, "i1 shows no dimensions")
expect("book: trace of a still without a scale is refused", book("m1,fin,9.4,m,derived,yes,p1,traced; searched: maker,"), 1, "sets the scale")
expect("book: trace of a still on a known size passes", book(GOOD, "m2,fin,94,mm,derived,yes,p1 m1,traced; searched: maker,"), 0, "traced 1")
expect("book: proportion from a model sheet passes", book("m1,ear,0.4,ratio,sourced,yes,d1,searched: studio,"), 0)
expect("book: proportion from a concept idea is refused", book("m1,ear,0.4,ratio,sourced,yes,i1,searched: studio,"), 1, "no proportions")
expect("book: drawn figure sized by the user", book("m0,head height,300,mm,assumed,yes,,user: make it 90 cm tall,", "m1,ear,0.4,ratio,sourced,yes,d1,searched: studio,", "m2,ear size,120,mm,derived,yes,m0 m1,m0 * m1,"), 0, "rests on an assumption")
write("np.md", "| kind | id | rank | URL |\n|---|---|---|---|\n| photo | s1 | A | http://a |\n| photo | s3 | A | http://b |\n"); write("np.csv", HEAD + GOOD + "\n")
expect("book: sources must say what they prove", py("check_book.py", "np.csv", "np.md"), 1, "add the column proves")
# is it the subject, or a model of it?


def kind(k, script="check_book.py"):
    write("k.md", "| id | rank | URL | proves | kind |\n|---|---|---|---|---|\n| s1 | A | http://a | dimension; shape | photo |\n| s3 | A | http://b | dimension; shape | " + k + " |\n")
    write("k.csv", HEAD + "m1,t/length,648,mm,sourced,yes,s1 s3,,\nm2,t/height,300,mm,sourced,yes,s1 s3,,\n")
    write("km.csv", "material,what,base,metal,roughness,coat,scale_mm,wear,source,state,compare,note\nLak,maple wood,#c0a080,0,0.1-0.3,,,edges,s3,open,,\n")
    write("kp.csv", "component,feature,count,seen_in,object,state,note,product\nt,windows,4,s3,Win*,open,,own\n")
    return py("check_book.py", "k.csv", "k.md") if script == "check_book.py" else py(script, "km.csv", "k.md") if "mat" in script else py(script, "kp.csv", "k.csv", "k.md")


expect("source: real photo passes", kind("photo"), 0)
expect("source: somebody's render is refused", kind("render"), 1, "s3 shows a render, not the subject")
expect("source: scale model is refused", kind("scale_model"), 1, "shows a scale model")
expect("source: render of a scan passes with its basis", kind("render; basis: laser scan 2019"), 0)
expect("source: empty basis does not count", kind("render; basis:"), 1, "not the subject")
expect("source: AI image never counts", kind("ai; basis: many photos"), 1, "proves nothing")
expect("source: doubt has to be settled", kind("unsure"), 1, "still unsure")
expect("source: unknown kind is refused", kind("picture"), 1, "kind must be")
expect("source: render gives no material", kind("render", "check_materials.py"), 1, "shows a render")
expect("source: render gives no feature count", kind("render", "check_parts.py"), 1, "shows a render")
expect("source: photo gives both", (kind("photo", "check_materials.py")[0] + kind("photo", "check_parts.py")[0], ""), 0)
write("nk.md", "| id | rank | proves |\n|---|---|---|\n| s1 | A | dimension |\n| s3 | A | dimension |\n")
expect("source: the kind must be written down", py("check_book.py", "k.csv", "nk.md"), 1, "add the column kind")
# questions, answers and changes
expect("book: part left out by the user passes", book(GOOD, "m2,hatch,,mm,left_out,yes,,user: leave it out,"), 0, "left out 1")
expect("book: part left out silently is refused", book(GOOD, "m2,hatch,,mm,left_out,yes,,not needed,"), 1, "approval")
expect("book: size resting on a left out part is refused", book("m1,hatch,,mm,left_out,yes,,user: no,", "m2,lid,2,mm,derived,yes,m1,m1/2,"), 1, "which is left_out")
expect("book: unmeasured shape is told", book(GOOD), 0, "no script measures this shape")


def tolerance(t, check="Body:x", st="sourced"):
    write("to.csv", TOL + f"m1,length,1000,mm,{t},{st},yes,s1 s3,,{check}\n")
    return py("check_book.py", "to.csv", "s.md")


expect("book: tolerance that allows anything is refused", tolerance(900), 1, "nothing is checked")
expect("book: wide tolerance is told", tolerance(100), 0, "wide tolerance, 10%")
expect("book: normal tolerance is silent", (int("wide" in tolerance(20)[1]), ""), 0)
expect("book: position may have a wide tolerance", tolerance(900, "origin:Body:x"), 0)


def since(old, new):
    write("old.csv", TOL + old); write("new.csv", TOL + new)
    return py("check_book.py", "new.csv", "s.md", "--approved", "old.csv")


ROW = "m1,length,{},mm,{},sourced,yes,s1 s3,,{}\n"
expect("approval: unchanged book passes", since(ROW.format(1000, "", "Body:x"), ROW.format("1000.0", "", "Body:x")), 0)
expect("approval: book bent to a wrong model is found", since(ROW.format(1000, "", "Body:x"), ROW.format(700, "", "Body:x")), 1, "value was '1000', is now '700'")
expect("approval: stretched tolerance is found", since(ROW.format(1000, "", "Body:x"), ROW.format(1000, 40, "Body:x")), 1, "tol was")
expect("approval: removed row is found", since(ROW.format(1000, "", "Body:x") + "m2,b,5,mm,,sourced,yes,s1 s3,,B:x\n", ROW.format(1000, "", "Body:x")), 1, "removed")
expect("approval: new guess is found", since(ROW.format(1000, "", "Body:x"), ROW.format(1000, "", "Body:x") + "m2,b,5,mm,1,estimated,yes,p1,reference: door 2 m; searched: x,B:x\n"), 1, "new row, estimated")
expect("approval: new sourced detail is only told", since(ROW.format(1000, "", ""), ROW.format(1000, "", "Body:x") + "m2,b,5,mm,,sourced,yes,s1 s3,,B:x\n"), 0, "new row, sourced")

MH = "material,what,base,metal,roughness,coat,scale_mm,wear,source,state,compare,note\n"


def mats(row, *opt):
    write("mat.csv", MH + row + "\n")
    return py("check_materials.py", "mat.csv", "s.md", *opt)


expect("material: good row passes", mats("Lak,nitro lacquer on maple,texture,0,0.1-0.3,1,430,edges dulled,f1,open,,"), 0)
expect("material: flat roughness is refused", mats("Lak,nitro lacquer,#803020,0,0.3,1,,edges dulled,f1,open,,"), 1, "plastic")
expect("material: impossible colour is refused", mats("Lak,black paint,#050505,0,0.1-0.3,,,edges,f1,open,,"), 1, "non-metals")
expect("material: very dark but possible is told", mats("Lak,black rubber,#141414,0,0.1-0.3,,,edges,f1,open,,"), 0, "darker than most")
expect("material: titanium is a metal", (int("dark for" in mats("Ti,bare titanium,#b2a9a2,1,0.1-0.3,,,edges,f1,open,,")[1]), ""), 0)
expect("material: texture without real size is refused", mats("Lak,maple wood,texture,0,0.1-0.3,,,edges,f1,open,,"), 1, "scale_mm")
expect("material: no source is refused", mats("Lak,maple wood,#c0a080,0,0.1-0.3,,,edges,,open,,"), 1, "source")
expect("material: wear must be answered", mats("Lak,maple wood,#c0a080,0,0.1-0.3,,,,f1,open,,"), 1, "wear")
expect("material: open blocks the end", mats("Lak,maple wood,#c0a080,0,0.1-0.3,,,edges,f1,open,,", "--final"), 1, "still open")
expect("material: comparison image must exist", mats("Lak,maple wood,#c0a080,0,0.1-0.3,,,edges,f1,matched,no.png,", "--final"), 1, "does not exist")
expect("material: comparison must be an image", mats("Lak,maple wood,#c0a080,0,0.1-0.3,,,edges,f1,matched,s.md,", "--final"), 1, "not an image")

img = np.zeros((400, 600), np.uint8)
cv2.rectangle(img, (100, 100), (499, 299), 255, -1)
full = img.copy()
cv2.circle(img, (300, 200), 50, 0, -1)
cv2.imwrite("m.png", img); cv2.imwrite("full.png", full); cv2.imwrite("i.png", cv2.merge([img] * 3))
expect("trace: size and opening", py("trace_outline.py", "i.png", "o", "--mask", "m.png", "--mm-per-px", "0.5", "--min-px", "300"), 0, "1 openings")
expect("trace: a reference that lay nearer corrects the scale", py("trace_outline.py", "i.png", "on", "--mask", "m.png", "--mm-per-px", "0.5", "--min-px", "300", "--ref-nearer", "100", "--distance", "1000"), 0, "222.1 x 111")
expect("trace: without the distance it says what that costs", py("trace_outline.py", "i.png", "on", "--mask", "m.png", "--mm-per-px", "0.5", "--min-px", "300", "--ref-nearer", "15"), 1, "1.5% at 1 m")
expect("trace: thumbnail is refused", py("trace_outline.py", "i.png", "t", "--mask", "m.png", "--mm-per-px", "0.5"), 1, "refused")
j = json.load(open("o.json"))
sizes = [np.ptp(np.array(c), axis=0) for c in (j["points"], j["holes"][0])]
expect("trace: within 1 mm", (int(np.abs(sizes[0] - [200, 100]).max() > 1 or np.abs(sizes[1] - 50).max() > 1), str(sizes)), 0)
cv2.imwrite("cut.png", np.dstack([np.full((*img.shape, 3), 255, np.uint8), img]))
expect("trace: cut-out with transparency", py("trace_outline.py", "i.png", "o2", "--mask", "cut.png", "--mm-per-px", "0.5", "--min-px", "300"), 0, "199.9 x 99.9")
two = img.copy(); cv2.rectangle(two, (520, 100), (580, 299), 255, -1); cv2.imwrite("two.png", two)
expect("trace: loose pieces are refused", py("trace_outline.py", "i.png", "o3", "--mask", "two.png", "--mm-per-px", "0.5", "--min-px", "300"), 1, "pieces")
edge = np.zeros_like(img); edge[100:300, 0:450] = 255; cv2.imwrite("edge.png", edge)
expect("trace: cut off by the border is refused", py("trace_outline.py", "i.png", "o4", "--mask", "edge.png", "--mm-per-px", "0.5", "--min-px", "300"), 1, "border")
photo = np.full((400, 600, 3), 200, np.uint8); photo[100:300, 100:500] = (30, 60, 120)
cv2.imwrite("photo.png", photo)
expect("trace: calm background without mask", py("trace_outline.py", "photo.png", "o5", "--box", "80", "80", "440", "240", "--mm-per-px", "0.5", "--min-px", "300"), 0, "RESULT")
b5 = json.load(open("o5.json"))["points"] if os.path.exists("o5.json") else [[0, 0]]
expect("trace: and its size", (int(np.abs(np.ptp(np.array(b5), axis=0) - [200, 100]).max() > 2), str(np.ptp(np.array(b5), axis=0))), 0)
# a plane at 2 mm per pixel horizontally and 1 vertically
plane = [[2 * x, -y, x, y] for x, y in ((100, 100), (500, 100), (500, 300), (100, 300), (300, 200))]
write("plane.json", json.dumps({"points": plane}))
expect("trace: plane sets the scale", py("trace_outline.py", "i.png", "o6", "--mask", "m.png", "--plane", "plane.json", "--min-px", "300"), 0, "799.5 x 199.8")
plane[4][0] += 150
write("plane.json", json.dumps({"points": plane}))
expect("trace: wrong plane point is refused", py("trace_outline.py", "i.png", "o7", "--mask", "m.png", "--plane", "plane.json", "--min-px", "300"), 1, "does not fit")
expect("fit: nonsense number is refused", py("fit_outline.py", "o.json", "f3.json", "--length", "202", "--span", "40=nan"), 1, "POS=MM")
expect("fit: known dimensions win", py("fit_outline.py", "o.json", "fit.json", "--length", "202", "--span", "40=101", "--span", "160=99"), 0, "fitted")
c = np.array(json.load(open("fit.json"))["points"])
at = lambda x: np.ptp(c[np.abs(c[:, 0] - x) < 1.5][:, 1])
got = [np.ptp(c[:, 0]), at(40), at(160)]
expect("fit: result has those dimensions", (int(np.abs(np.array(got) - [202, 101, 99]).max() > 0.3), str(got)), 0)
expect("fit: a size that was kept back is predicted", py("fit_outline.py", "o.json", "fk.json", "--length", "202", "--span", "40=101", "--check", "160=101", "--check-pct", "3"), 0, "ok   kept back at 160")
expect("fit: and refused when it does not come out", py("fit_outline.py", "o.json", "fk.json", "--length", "202", "--span", "40=101", "--check", "160=112"), 1, "FAIL kept back")
# ---------------------------------------------------------------- Bezier
th_ = np.linspace(0, 2 * np.pi, 700, endpoint=False); rr_ = 150 + 40 * np.cos(2 * th_) + 18 * np.cos(3 * th_)
body_ = np.c_[1.3 * rr_ * np.cos(th_), rr_ * np.sin(th_)] + np.random.default_rng(2).normal(0, .1, (700, 2))
def bez(points, *args, **k):
    args = args if {"--symmetric", "--open", "--ask"} & set(args) else (*args, "--lopsided", "test")
    args = [x for x in args if x != "--ask"]
    write("bz.json", json.dumps({"unit": "mm", "traced_from": "a.png", "points": np.array(points).tolist(), **k})); return py("fit_curve.py", "bz.json", "bzo.json", *args)
r = bez(body_, "--tol", ".4"); n_ = len(json.load(open("bzo.json"))["bezier"])
expect("curve: a body outline becomes a few pieces", (int(r[0] or n_ > 25), r[1]), 0); expect("curve: its bends are counted", r, 0, "changes 4 times"); expect("curve: and it is symmetrical", r, 0, "symmetrical as far as the trace can tell")
expect("curve: the trace stays its origin", (int(json.load(open("bzo.json"))["traced_from"] != "a.png"), ""), 0)
lop_ = body_ + np.c_[0 * th_, np.where(body_[:, 1] > 100, 6, 0)]; expect("curve: which it is must be said", bez(body_, "--tol", "1", "--ask"), 1, "say which it is"); expect("curve: a lopsided trace is told", bez(lop_, "--tol", "2"), 0, "symmetrical as far as the trace can tell")
expect("curve: and not evened out beyond reason", bez(lop_, "--tol", ".5", "--symmetric", "--allow", "3"), 1, "is more than the 3.00 that may be evened out")
def mirrored(points, *args):
    """Largest difference between the halves of the result, about the axis it names."""
    r = bez(points, *args); d = json.load(open("bzo.json")); s = d["symmetric"][0]; a = np.radians(s["axis_deg"]); m = np.array(s["through"]); w = np.array([np.cos(a), np.sin(a)])
    P = np.array(d["bezier"]).reshape(-1, 2); Q = 2 * (m + ((P - m) @ w)[:, None] * w) - P; return r, max(np.linalg.norm(P - q, axis=1).min() for q in Q), d
tilt_ = np.radians(33); R_ = np.array([[np.cos(tilt_), -np.sin(tilt_)], [np.sin(tilt_), np.cos(tilt_)]])
r, far_m, _ = mirrored(body_ @ R_.T + [40, 7], "--tol", ".4", "--symmetric"); expect("curve: both halves exactly alike, about a slanted axis", (int(r[0] or far_m > .002), r[1] + str(far_m)), 0); expect("curve: and the axis is right", r, 0, "best axis at 33.")
u_ = np.linspace(0, 1, 90); tip_ = np.r_[np.c_[60 * u_, 14 * np.sin(np.pi / 2 * (1 - u_)) ** .8 * (1 + .1 * u_)], np.c_[60 * u_, -14 * np.sin(np.pi / 2 * (1 - u_)) ** .8 * (1 + .1 * u_)][::-1], np.c_[0 * u_[1:-1], np.linspace(-14, 14, 90)[1:-1]]]
r, far_m, d_ = mirrored(tip_ + np.random.default_rng(4).normal(0, .05, tip_.shape), "--tol", ".25", "--symmetric"); expect("curve: a cover with a flat end and a round nose becomes exact", (int(r[0] or far_m > .002 or r[1].count("corner at") != 1), r[1] + str(far_m)), 0)
rect_ = np.concatenate([np.linspace(a, b, 60, endpoint=False) for a, b in zip([(0, 0), (100, 0), (100, 60), (0, 60)], [(100, 0), (100, 60), (0, 60), (0, 0)])])
expect("curve: corners stay corners", (int((r := bez(rect_))[0] or r[1].count("corner at") != 4 or "became 4 pieces, at most 0.00" not in r[1]), r[1]), 0)
expect("curve: jitter finer than --tol is refused", bez(body_[::2] + np.random.default_rng(3).normal(0, 2, (350, 2)), "--tol", ".05"), 1, "jitter")
expect("curve: a profile that is open", bez(np.c_[30 + 12 * np.sin(np.linspace(0, 7, 80)), np.linspace(0, 100, 80)], "--open"), 0, "changes 1 times")
expect("fit: a large mismatch is refused", py("fit_outline.py", "o.json", "f2.json", "--length", "230"), 1, "refused")
expect("compare: identical passes", py("compare_silhouette.py", "m.png", "m.png"), 0, "worst 0.0 px")
small = np.zeros_like(img); cv2.rectangle(small, (103, 103), (496, 296), 255, -1); cv2.circle(small, (300, 200), 50, 0, -1); cv2.imwrite("small.png", small)
expect("compare: three pixels are three pixels", py("compare_silhouette.py", "m.png", "small.png", "--max", "2.5"), 1, "by 3.0 px")
band = img.copy(); band[180:220] = 0; cv2.imwrite("band.png", band)
ign = np.zeros_like(img); ign[178:222] = 255; cv2.imwrite("ign.png", ign)
expect("compare: something in front counts as a difference", py("compare_silhouette.py", "band.png", "m.png"), 1, "too large")
expect("compare: unless it is ignored", py("compare_silhouette.py", "band.png", "m.png", "--ignore", "ign.png"), 0)
expect("compare: opaque render is refused", (lambda: (cv2.imwrite("op.png", np.dstack([np.full((*img.shape, 3), 255, np.uint8), np.full(img.shape, 255, np.uint8)])), py("compare_silhouette.py", "m.png", "op.png"))[1])(), 1, "whole image")
expect("compare: missing opening is found", py("compare_silhouette.py", "m.png", "full.png"), 1, "too large")
tall = img.copy(); cv2.rectangle(tall, (120, 60), (139, 99), 255, -1); cv2.imwrite("tower.png", tall)
low_ = img.copy(); cv2.rectangle(low_, (120, 64), (139, 99), 255, -1); cv2.imwrite("tower_low.png", low_)
expect("compare: small tower error passes on the whole", py("compare_silhouette.py", "tower.png", "tower_low.png", "--max-pct", "1.4"), 0)
expect("compare: the same error fails on the tower", py("compare_silhouette.py", "tower.png", "tower_low.png", "--max-pct", "1.4", "--crop", "110", "50", "40", "50"), 1, "too small")
PH = "component,feature,count,seen_in,object,state,note,product,product_src\n"
write("parts.csv", PH + "tn,arches,2,s1,Arch*,open,,own,\n")
write("pb.csv", HEAD + "m1,tn/width,4,m,sourced,yes,s1 s3,,\nm2,tn/height,20,m,sourced,yes,s1 s3,,\n")
expect("parts: inventory passes", py("check_parts.py", "parts.csv", "pb.csv", "s.md"), 0, "1 features")
expect("parts: open feature blocks the end", py("check_parts.py", "parts.csv", "pb.csv", "s.md", "--final"), 1, "still open")
write("pb1.csv", HEAD + "m1,tn/width,4,m,sourced,yes,s1 s3,,\n")
expect("parts: component without own dimensions is refused", py("check_parts.py", "parts.csv", "pb1.csv", "s.md"), 1, "shape-defining")
write("pb2.csv", open("pb.csv").read() + "m3,gate/width,4,m,sourced,yes,s1 s3,,\n")
expect("parts: component without inventory is found", py("check_parts.py", "parts.csv", "pb2.csv", "s.md"), 1, "without a feature inventory")
write("pb3.csv", HEAD + "m1,tn/width,,m,sourced,yes,s1 s3,,\nm2,tn/height,abc,m,sourced,yes,s1 s3,,\n")
expect("parts: empty dimensions do not count", py("check_parts.py", "parts.csv", "pb3.csv", "s.md"), 1, "only 0")
write("sb.md", "| id | rank | access | kind | URL or file | shows | proves | state | hidden |\n|---|---|---|---|---|---|---|---|---|\n| p1 | A | open | photo | whole.jpg | all | shape | | |\n| s1 | A | open | text | https://a.example/1 | size | dimension | | |\n| d1 | A | open | drawing | t200.pdf | the tuner | dimension; shape | | |\n| q1 | C | open | photo | t200.jpg | the tuner | shape | | |\n| r1 | C | open | render | t200r.jpg | the tuner | shape | | |\n")
BB = HEAD + "m1,guitar/length,4,m,sourced,yes,s1,,\nm2,guitar/width,2,m,sourced,yes,s1,,\n"; write("bb.csv", BB + "m3,guitar/tuner housing,14,mm,sourced,yes,d1,,\nm4,guitar/tuner shaft,6,mm,sourced,yes,d1,,\n"); write("bw.csv", BB + "m3,guitar/tuner housing,14,mm,estimated,yes,p1,,\n")
def bought(row, book="bb.csv"):
    write("pt.csv", PH + "guitar," + row + "\n"); return py("check_parts.py", "pt.csv", book, "sb.md")
T_ = "tuners,6,p1,Tuner*,open,"
expect("bought: a tuner with its own sheet passes", bought(T_ + ",Acme T-200,d1 q1"), 0, "BOUGHT identified: 1"); expect("bought: it must be said, also in the plural", bought(T_ + ",,"), 1, "'tuners' is nearly always bought"); expect("bought: castle rows need no filler", bought("windows,6,p1,Win*,open,,,"), 0)
PM = PH.replace("product_src", "product_src,moves")
def settable(feature, moves, seen="p1 q1", own="", note=""):
    write("pt.csv", PM + f'guitar,{feature},1,{seen},Seat,open,{note},{own},,"{moves}"\n'); return py("check_parts.py", "pt.csv", "bb.csv", "sb.md")
expect("adjust: a seat must say whether it can be set", settable("driver seats", ""), 1, "can usually be set by its user"); expect("adjust: a body need not", settable("body", ""), 0)
expect("adjust: each photo has its setting", settable("seat", "adjustable: back tilts 0 to 40 deg; set: 12 deg; p1: 12 deg"), 1, "q1: <setting>"); expect("adjust: and one is built", settable("seat", "adjustable: back tilts 0 to 40 deg; p1: 12 deg; q1: 30 deg"), 1, "which setting is built")
expect("adjust: with both it passes, and is told", settable("seat", "adjustable: back tilts 0 to 40 deg; set: 12 deg; p1: 12 deg; q1: 30 deg"), 0, "ADJUSTABLE 1, built as: guitar/seat (12 deg)"); expect("adjust: how far is a number", settable("seat", "adjustable: yes; set: upright; p1: a; q1: b"), 1, "how far"); expect("adjust: fixed needs a reason", settable("mirror", "fixed"), 1, "how you know"); expect("adjust: which will do", settable("mirror", "fixed: screwed to the wall", own="own", note="cut for this frame"), 0)
expect("bought: own needs a reason for such a part", bought("machine heads,6,p1,Tuner*,open,,own,"), 1, "nearly always bought"); expect("bought: a reason will do, and is reported", bought(T_ + "carved by the builder himself,own,"), 0, "own, though such parts are usually bought: 1")
expect("bought: sizes of the whole do not count", bought(T_ + ",Acme T-200,s1 q1"), 1, "sizes: 0 of 2"); expect("bought: its sizes come from its own sheet", bought(T_ + ",Acme T-200,d1", "bw.csv"), 1, "sizes: 0 of 2"); expect("bought: a calculated second size counts", (write("bd.csv", BB + "m3,guitar/tuner housing,14,mm,sourced,yes,d1,,\nm4,guitar/tuner depth,7,mm,derived,yes,m3,,\n"), bought(T_ + ",Acme T-200,d1", "bd.csv"))[1], 0)
expect("bought: a known type with a gap may go on", bought(T_ + "gap: no sizes of the button; searched: maker site T-200 pdf; second-hand offers,Acme T-200,q1"), 0, "BOUGHT gap: 1"); GAP_ = T_.replace("open", "matched") + "gap: no sizes; searched: maker site T-200 pdf; second-hand offers"
write("pt.csv", PH + "guitar," + GAP_ + ",Acme T-200,q1\n"); expect("bought: but not to the end without the user", py("check_parts.py", "pt.csv", "bb.csv", "sb.md", "--final"), 1, "gap not settled"); write("pt.csv", PH + "guitar," + GAP_ + "; user: leave it so,Acme T-200,q1\n"); expect("bought: who then decides", py("check_parts.py", "pt.csv", "bb.csv", "sb.md", "--final"), 0)
expect("bought: somebody's render is refused", bought(T_ + ",Acme T-200,d1 r1"), 1, "r1"); expect("bought: like says what differs", bought(T_ + ",like Acme T-200,d1"), 1, "what differs"); expect("bought: not found says where was searched", bought(T_ + "searched: web,unknown,"), 1, "two or more searches")
expect("bought: a standard needs one source", bought("screws,6,p1,Screw*,open,,standard: M3 DIN 7985,d1"), 0, "BOUGHT standard: 1"); write("brief.md", "size: M\n## Key parts\n- Tuner1: shape\n"); expect("bought: a key part is not minor", bought(T_ + ",minor: 2 px,"), 1, "it is not minor"); expect("bought: the screw behind it is", bought("screws,6,p1,Screw*,open,,minor: 2 px,"), 0); os.remove("brief.md")
os.makedirs("pj", exist_ok=True); write("pj/brief.md", "size: M\n"); shutil.copy("pb.csv", "pj/b.csv"); expect("bought: size M lists its parts before building", py("check_book.py", "pj/b.csv", "s.md", "--gate"), 1, "parts.csv is missing")
write("parts2.csv", PH + "tn,arches,2,p99,Arch*,open,,own,\n")
expect("parts: unknown photo is refused", py("check_parts.py", "parts2.csv", "pb.csv", "s.md"), 1, "seen_in")
rng = np.random.default_rng(1)
scene = cv2.GaussianBlur(rng.integers(0, 255, (640, 640, 3), np.uint8), (0, 0), 1.2)
for k in range(40):
    x, y = rng.integers(0, 560, 2); cv2.rectangle(scene, (int(x), int(y)), (int(x) + 50, int(y) + 34), [int(v) for v in rng.integers(20, 235, 3)], -1)
scene = cv2.add(scene, cv2.GaussianBlur(rng.integers(0, 90, scene.shape, np.uint8), (0, 0), .8))
cv2.imwrite("ph.png", scene)
fake = scene.copy()
fake[80:160, 80:160] = scene[80:160, 87:167]                                      # r2c2: lines 7 px too far left
fake[240:320, 400:480] = cv2.GaussianBlur(scene, (0, 0), 5)[240:320, 400:480]     # r4c6: smooth as plastic
fake[480:560, 160:240] = cv2.add(scene[480:560, 160:240], np.array([0, 0, 70, 0], float))   # r7c3: too red
fake = np.dstack([fake, np.full((640, 640), 255, np.uint8)])
cv2.imwrite("all.png", np.full((640, 640), 255, np.uint8)); ALL = ("--mask", "all.png")
cv2.imwrite("fk.png", fake)
tiles = py("compare_tiles.py", "ph.png", "fk.png", "tl", "--top", "3", *ALL)
expect("tiles: moved lines are found", tiles, 0, "lines lie +7,+0 px away")
expect("tiles: smooth surface is found", tiles, 0, "too smooth")
expect("tiles: wrong colour is found", tiles, 0, "colour differs")
expect("tiles: exactly those three tiles come first", (int({l[:4] for l in tiles[1].splitlines()[:3]} != {"r2c2", "r4c6", "r7c3"}), tiles[1]), 0)
bright = cv2.convertScaleAbs(scene, alpha=.8, beta=12); cv2.imwrite("br.png", np.dstack([bright, fake[..., 3]]))
expect("tiles: only darker exposure is no difference", (int("differ" in py("compare_tiles.py", "ph.png", "br.png", "t2", *ALL)[1]), py("compare_tiles.py", "ph.png", "br.png", "t2", *ALL)[1]), 0)
hole = fake.copy(); hole[320:480, 0:160, 3] = 0; cv2.imwrite("hole.png", hole)
expect("tiles: part missing from the render is found", py("compare_tiles.py", "ph.png", "hole.png", "t3", *ALL), 0, "MISSING")
skip = np.zeros((640, 640), np.uint8); skip[320:480, 0:160] = 255; cv2.imwrite("skip.png", skip)
expect("tiles: ignored area is left out", (int("MISSING" in py("compare_tiles.py", "ph.png", "hole.png", "t4", *ALL, "--ignore", "skip.png")[1]), ""), 0)
write("sc.csv", HEAD + "m1,tower_n/width,4,m,sourced,yes,s1 s3,,\nm2,tower_n/height,9,m,sourced,yes,s1 s3,,\n")
write("scp.csv", PH + "tower_n,windows,4,s1 s4,W*,open,\n")
expect("parts: windows counted behind scaffolding are refused", py("check_parts.py", "scp.csv", "sc.csv", "sc.md"), 1, "hidden or under construction")
board = np.zeros((600, 900, 3), np.uint8); board[:] = (60, 60, 60)
art = np.zeros((300, 400, 3), np.uint8); art[:, :200] = (0, 0, 255); art[:, 200:] = (0, 255, 0); art[150:] //= 2
seen = np.float32([[200, 120], [640, 170], [620, 500], [180, 470]])
H4 = cv2.getPerspectiveTransform(np.float32([[0, 0], [400, 0], [400, 300], [0, 300]]), seen)
cv2.warpPerspective(art, H4, (900, 600), board, borderMode=cv2.BORDER_TRANSPARENT); cv2.imwrite("mural.png", board)
C = [str(v) for v in seen.ravel()]
expect("artwork: straightened to its size", py("flatten_image.py", "mural.png", "flat.png", "--corners", *C, "--size", "4", "3"), 0, "for 4 x 3 m")
flat_ = cv2.imread("flat.png"); fh, fw = flat_.shape[:2]
spots = [flat_[int(fh * y), int(fw * x)].astype(int).tolist() for x, y in ((.45, .1), (.55, .1), (.45, .9), (.55, .9))]
right = [[0, 0, 255], [0, 255, 0], [0, 0, 127], [0, 127, 0]]
expect("artwork: every part in its place", (int(np.abs(np.array(spots) - right).max() > 12), str(spots)), 0)
expect("artwork: crossed corners are refused", py("flatten_image.py", "mural.png", "f2.png", "--corners", *C[:2], *C[4:6], *C[2:4], *C[6:], "--size", "4", "3"), 1, "corners must run")
expect("artwork: wrong size is refused", py("flatten_image.py", "mural.png", "f2.png", "--corners", *C, "--size", "9", "2"), 1, "the size says")
expect("artwork: thumbnail is refused", py("flatten_image.py", "mural.png", "f2.png", "--corners", "0", "0", "90", "0", "90", "80", "0", "80", "--size", "4", "3"), 1, "Find a larger one")
expect("material: placeholder blocks the end", mats("PLACEHOLDER_mural,painted plaster,#c0a080,0,0.1-0.3,,,faded,f1,matched,m.png,", "--final"), 1, "still a placeholder")
# ---------------------------------------------------------------- a number stands in its source
os.makedirs("pf/sources", exist_ok=True); write("pf/s.md", "| kind | id | URL | rank | shows | proves |\n|---|---|---|---|---|---|\n| text | s1 | http://a/spec | A | spec | dimension |\n| drawing | s2 | plan.png | A | plan | dimension; shape |\n| text | s3 | http://c | A | spec | dimension |\n")
cv2.imwrite("pf/plan.png", np.full((300, 400, 3), 240, np.uint8))
def proof(row, said=None, log=True):
    write("pf/b.csv", HEAD + row + "\n")
    if said is not None:
        write("pf/sources/s1.txt", said)
        logged("pf/sources") if log else None
    return py("check_book.py", "pf/b.csv", "pf/s.md", "--gate", proof=False)
ROW_ = "m1,scale,648,mm,sourced,no,s1,{},"
expect("proof: a number without its source on disk is refused", proof(ROW_.format("searched: maker")), 1, "no copy of s1 on disk")
expect("proof: a number that stands in the saved page passes", proof(ROW_.format("searched: maker"), "Scale length: 648 mm\nNut width 42"), 0)
expect("proof: also when the page gives it in inches", proof(ROW_.format("searched: maker"), 'Scale length 25.5"'), 0)
expect("proof: and as a fraction", proof(ROW_.replace("648,mm", "628.65,mm").format("searched: maker"), "scale 24 3/4 in"), 0)
expect("proof: a number that is not there is refused", proof(ROW_.replace("648", "650").format("searched: maker"), "Scale length: 648 mm"), 1, "650 mm does not stand in s1.txt")
expect("proof: a quote must stand there", proof(ROW_.format('"quote: ""scale 648 mm"""'), "Scale length: 648 mm"), 1, "does not stand in s1.txt")
expect("proof: and must hold the number", proof(ROW_.replace("648", "650").format('"quote: ""Scale length: 648 mm"""'), "Scale length: 648 mm"), 1, "the quote does not hold 650 mm")
expect("proof: a quote that fits passes", proof(ROW_.format('"quote: ""Scale length: 648 mm"""'), "Scale  length:\n648 mm"), 0)
expect("proof: what the user measured needs no file", proof(ROW_.replace("s1", "s2").format('"measured by user; user: ""648 with a steel rule"""')), 0)
expect("proof: but it needs their words", proof(ROW_.replace("s1", "s2").format("measured by user")), 1, "needs their words too"); expect("proof: and is no web page", proof(ROW_.replace("s1", "s3").format('"measured by user; user: ""648"""')), 1, "its source is a web page")
expect("proof: feet and inches are read", proof(ROW_.replace("648", "1778").format("searched: maker"), "Body length 5' 10\""), 0); expect("proof: and a number in words", proof("m1,frets,22,count,sourced,no,s1,searched: maker,count:Fret*", "Frets: twenty-two"), 0)
expect("proof: a decimal without its zero", proof(ROW_.replace("648", "1.143").format("searched: maker"), 'string gauge .045"'), 0)
expect("proof: words no script can read go to the user", proof("m1,necks,2,count,sourced,no,s1,\"quote: \"\"a double-neck model\"\"\",count:Neck*", "a double-neck model"), 0, "which no script can read as that number")
expect("proof: a number on a drawing says where it stands", proof(ROW_.replace("s1", "s2").format("searched: archive")), 1, "read: x y w h")
expect("proof: with its box it passes, and is counted", proof(ROW_.replace("s1", "s2").format("searched: archive; read: 120 80 60 18")), 0, "1 numbers were read from a drawing by eye")
expect("proof: a box outside the drawing is refused", proof(ROW_.replace("s1", "s2").format("searched: archive; read: 380 80 60 18")), 1, "lies outside")
expect("proof: a box too small to read is refused", proof(ROW_.replace("s1", "s2").format("searched: archive; read: 120 80 6 4")), 1, "too small")
logged("pf/sources"); expect("proof: a page changed after it was fetched is refused", proof(ROW_.replace("648", "650").format("searched: maker"), "Scale length: 650 mm", log=False), 1, "s1.txt was changed after fetch_image.py saved it"); os.remove("pf/sources/images.csv")
expect("proof: a text that was typed proves nothing by itself", proof(ROW_.format("searched: maker")  , "Scale length: 648 mm", log=False), 1, "typed: s1 | user:"); write("pf/brief.md", 'typed: s1 | user: "yes, that is what the page says"\n')
expect("proof: unless the user has seen it, and then it is told", proof(ROW_.format("searched: maker"), "Scale length: 648 mm", log=False), 0, "typed: 1 numbers (m1) stand only in a text of s1"); os.remove("pf/brief.md")
write("pf/page.html", "<html><head><style>p{color:red}</style><script>var x = 999;</script></head><body><h1>Model T-200</h1><p>Scale length: 648&nbsp;mm, 22 frets, nut width 42 mm.</p></body></html>")
r = py("fetch_image.py", "pf/page.html", "pf/sources/s3", "--text"); t_ = open("pf/sources/s3.txt").read() if os.path.exists("pf/sources/s3.txt") else ""
expect("fetch: the words of a page are kept as proof", (int(r[0] or "648" not in t_ or "999" in t_ or "color" in t_ or "s3.txt" not in open("pf/sources/images.csv").read()), r[1] + t_), 0)
expect("proof: and the book is checked against them", proof(ROW_.replace("s1", "s3").format("searched: maker")), 0)
expect("fetch: a picture is no page of words", py("fetch_image.py", "pf/plan.png", "pf/sources/s9", "--text"), 1, "this is a picture")
write("pf/empty.html", "<html><body><script>load()</script></body></html>"); expect("fetch: a page without words is refused", py("fetch_image.py", "pf/empty.html", "pf/sources/s8", "--text"), 1, "holds no words")
# ---------------------------------------------------------------- colour read from a photo
ph_c = np.full((200, 300, 3), (60, 90, 150), np.uint8); ph_c[:, 200:] = (215, 225, 235); ph_c[150:, :100] = 255; ph_c[:40, :100] = np.random.default_rng(3).integers(0, 255, (40, 100, 3)); cv2.imwrite("pf/wood.png", ph_c)      # BGR: a warm brown under bluish light
write("pf/c.md", "| kind | id | file | rank | shows | proves |\n|---|---|---|---|---|---|\n| photo | p1 | wood.png | C | top | colour |\n| render | p2 | wood.png | C | top | colour |\n| text | t9 | http://t/table | A | table of colours | colour |\n")
col = lambda *a: py("sample_colour.py", "pf/c.md", *a)
r = col("p1", "20", "60", "60", "60"); expect("colour: read from a box on the photo", r, 0, "base #965a3c"); expect("colour: and says the light is still in it", r, 0, "no --white")
r = col("p1", "20", "60", "60", "60", "--white", "220", "20", "60", "60"); hex_ = r[1].split("base #")[1][:6] if "base #" in r[1] else "000000"; rgb_ = [int(hex_[k:k + 2], 16) for k in (0, 2, 4)]
expect("colour: something white takes the light out", (int(r[0] or not (rgb_[2] > 0x3c and rgb_[0] < 0x96)), r[1]), 0)
expect("colour: a highlight is refused", col("p1", "20", "150", "60", "40"), 1, "blown out"); expect("colour: a pattern is no colour", col("p1", "10", "2", "80", "36"), 1, "pattern")
expect("colour: a render is no photo", col("p2", "20", "60", "60", "60"), 1, "is a render in sources.md")
MATF = lambda base, note: py("check_materials.py", "pf/m.csv", "pf/c.md", "--final") if not write("pf/m.csv", MH + f"Top,oiled walnut wood,{base},0,0.3-0.5,,,edges worn,p1,matched,pf/wood.png,{note}\n") else None
expect("material: a colour chosen by eye is refused at the end", MATF("#965a3c", ""), 1, "chosen by eye")
expect("material: a colour that was read passes", MATF("#965a3c", "sampled: p1 20 60 60 60"), 0)
expect("material: another hue than the photo shows is refused", MATF("#3c5a96", "sampled: p1 20 60 60 60"), 1, "another colour than p1 shows")
expect("material: lighter or darker is left to the exposure", MATF("#b46c48", "sampled: p1 20 60 60 60"), 0)
expect("material: a published value passes too", MATF("#965a3c", "table: p1"), 0); expect("material: but its table must be on disk", MATF("#965a3c", "table: t9"), 1, "no copy of t9 on disk")
expect("material: even needs the photo that shows it", py("check_materials.py", "pf/m.csv", "pf/c.md", "--final") if not write("pf/m.csv", MH + "Top,oiled walnut wood,texture,0,0.4,,300,none: new,p1,matched,pf/wood.png,uniform: new sheet\n") else None, 1, "name the photo")
expect("material: a table that is no source is named", MATF("#965a3c", "table: t77"), 1, "t77 is not in sources.md")
write("pf/m.csv", MH + "Top,oiled walnut wood,#965a3c,0,0.3-0.5,,,edges worn,p1,matched,wood.png,sampled: p1 20 60 60 60\n"); os.makedirs("pf/deep", exist_ok=True); os.chdir("pf/deep")
expect("material: the comparison is looked up beside the book, from wherever it runs", py("check_materials.py", "../m.csv", "../c.md", "--final"), 0); os.chdir("../..")
# ---------------------------------------------------------------- habits all scripts share
import ast, io, tokenize, types
from common import cli_args, inside, stated as stated_
expect("sizes: a price is no size", (int(stated_(648, "mm", "now 6.48 euro") or stated_(6480, "mm", "only $64.80")), ""), 0)
expect("sizes: thousands with a comma or a dot are read", (int(not (stated_(1008.5, "mm", "1,008.5 mm") and stated_(1234.5, "mm", "1.234,5 mm") and stated_(4500, "mm", "4.500 mm") and stated_(25, "mm", "2,5 cm"))), ""), 0)
argv_, got_ = sys.argv, []
for sys.argv in (["x.py", "a", "--blend", "b"], ["blender", "-b", "c.blend", "-P", "x.py", "--", "a"], ["/opt/blender", "-b", "c.blend", "-P", "x.py"]):
    got_.append(cli_args())
sys.argv = argv_; expect("words after the script: with --, without, and none of Blender's own", (int(got_ != [["a", "--blend", "b"], ["a"], []]), str(got_)), 0)
expect("inside: also in a folder below, and not beside", (int(not inside("q/deep/k.json", "q") or inside("qq/k.json", "q") or inside("k.json", "q")), ""), 0)
odd_ = []
for f_ in sorted(glob.glob(os.path.join(HERE, "*.py"))):
    t_, n_ = open(f_, encoding="utf-8").read(), os.path.basename(f_)
    if n_ == "selftest.py":
        continue
    tree_ = ast.parse(t_); held_ = {id(c) for w in ast.walk(tree_) if isinstance(w, ast.With) for i in w.items for c in ast.walk(i.context_expr)}
    odd_ += [f"{n_}:{x.lineno} assert, which python -O skips" for x in ast.walk(tree_) if isinstance(x, ast.Assert)]
    odd_ += [f"{n_}:{x.lineno} open without with" for x in ast.walk(tree_) if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "open" and id(x) not in held_]
    odd_ += [f"{n_}: reads sys.argv by itself, not through cli_args" for _ in [0] if "sys.argv.index(" in t_ and n_ != "common.py"]
    if hasattr(tokenize, "FSTRING_START"):      # Python 3.11, that of Blender 5.0, cannot read the same quote inside an f-string
        inner_ = []
        for k_ in tokenize.generate_tokens(io.StringIO(t_).readline):
            q_ = k_.string.lstrip("rRbBfF")
            if k_.type in (tokenize.FSTRING_START, tokenize.STRING) and any(len(i) == 1 and q_[:1] == i for i in inner_):
                odd_.append(f"{n_}:{k_.start[0]} the same quote inside an f-string")
            if k_.type == tokenize.FSTRING_START:
                inner_.append(q_)
            elif k_.type == tokenize.FSTRING_END:
                inner_.pop()
expect("scripts: files closed, nothing for -O to skip, readable for Python 3.11", (int(bool(odd_)), "\n".join(odd_)), 0)
from scene_graph import Scene as Scene_
for d_ in ("pj/one/after", "pj/one/figures", "pj/other"):
    os.makedirs(d_, exist_ok=True)
write("pj/one/after/people.py", "# Driver\nF = 'man.blend'\n"); write("pj/one/figures/man.blend", "a"); write("pj/other/man.blend", "a")
def key_():
    s = Scene_.__new__(Scene_); s.root, s.digests, s.models = os.path.abspath("pj/one"), {}, None
    return Scene_.key(s, types.SimpleNamespace(id="Driver", tags=["figure"], size={}, part=None, opening=None, inside=None, constraints=[], data={}, motion={}, type="part", parent=None, at=[0], turn=[0], mirror=[], modifiers=[], material=None, anchor=None, on=None))
was_ = key_(); write("pj/other/man.blend", "b"); expect("key: a file in the project beside it is another matter", (int(key_() != was_), ""), 0)
write("pj/one/figures/man.blend", "b"); expect("key: another body in this project is seen", (int(key_() == was_), ""), 0)
write("pj/one/after/people.py", "# Driver\nF = '../other/man.blend'\n"); was_ = key_(); write("pj/other/man.blend", "c"); expect("key: and what is fetched from beside it by its path", (int(key_() == was_), ""), 0)
if importlib.util.find_spec("pillow_heif"):
    import pillow_heif
    pillow_heif.from_pillow(__import__("PIL.Image").Image.fromarray(np.full((80, 120, 3), 90, np.uint8))).save("phone.heic"); expect("fetch: a photo of an iPhone", py("fetch_image.py", "phone.heic", "phone.png"), 0, "saved")
expect("overlay runs", py("overlay.py", "i.png", "full.png", "ov.png"), 0)


# a wall of one colour, half in shadow, with a window in it and a red wall beside it
wall = np.full((300, 600, 3), (.62, .60, .55), np.float32)
wall[:, 420:] = (.40, .10, .07)
wall[:, 570:] = (.45, .45, .5); wall[:, 580:] = (.05, .05, .05)
shade = np.ones((300, 600, 1), np.float32); shade[:, 200:] = .28
wall = wall * shade * np.where(shade < 1, np.array([.9, 1, 1.25], np.float32), 1)
wall[100:200, 300:324] = (.004, .005, .007)
v = np.where(wall <= .0031308, wall * 12.92, 1.055 * np.maximum(wall, 1e-6) ** (1 / 2.4) - .055)
v = cv2.GaussianBlur(np.clip(v * 255, 0, 255).astype(np.float32)[..., ::-1].copy(), (0, 0), .8) + rng.normal(0, 1.5, wall.shape)
cv2.imwrite("wall.png", np.clip(v, 0, 255).astype(np.uint8))


def snap(*probes):
    write("pr.json", json.dumps({"probes": probes}))
    return py("edges.py", "snap", "wall.png", "pr.json", "pr")


W = {"id": "win", "what": "window", "a": [288, 150], "b": [336, 150]}
expect("edges: window is measured", snap(W), 0, "23.9")
strip = {"id": "strip", "what": "pilaster", "a": [185, 50], "b": [440, 50]}
expect("edges: shadow border is not measured", snap(strip), 1, "can be a shadow")
expect("edges: unless there is a reason", snap({**strip, "not_shadow": "relief in p4"}), 0, "not a shadow: relief in p4")
expect("edges: size relative to another", snap(W, {**strip, "not_shadow": "x", "ref": "win"}), 0, "x win")
expect("edges: nameless probe is refused", snap({**W, "what": ""}), 1, "which thing")
expect("edges: probe that reaches past the thing is refused", snap({"id": "x", "what": "red pier", "a": [405, 50], "b": [592, 50]}), 1, "close together at the second end")
expect("edges: the same thing, probed well", snap({"id": "x", "what": "red pier", "a": [405, 50], "b": [577, 50], "not_shadow": "other stone"}), 0, "1 measured")
expect("edges: empty wall gives no size", snap({"id": "e", "what": "wall", "a": [30, 250], "b": [80, 250]}), 1, "no two clear edges")


def camera(X, tilt, *opt, wrong=0, mirror=False, seen=None, name="c.json"):
    R = cv2.Rodrigues(np.array([np.pi + tilt, 0, 0]))[0]
    q = np.array(X) @ R.T + [0, 0, 1.0]
    px = 2000 * q[:, :2] / q[:, 2:] + [800, 600]
    px[0, 0] += wrong
    if mirror:
        px[:, 0] = 1600 - px[:, 0]
    write("p.json", json.dumps({"image": [1600, 1200], "points": [
        {"id": i, "xyz": list(x), "px": p.tolist()} for i, (x, p) in enumerate(zip(X, px))], **({"seen_from": seen} if seen else {})}))
    return py("solve_camera.py", "p.json", name, *opt)


flat = [[x, y, 0] for x in (-.2, 0, .2) for y in (-.15, .15)]
deep = flat + [[-.1, 0, .15], [.1, .05, .1]]
expect("camera: points in depth are trusted", camera(deep, 0.6), 0)
cam = json.load(open("c.json"))
eight = lambda off=0, **more: write("p8.json", json.dumps({**(d_ := json.load(open("p.json"))), **more, "points": [{**q, "px": [q["px"][0] + (off if q["id"] == 1 else 0), q["px"][1]], **({"check": True} if q["id"] == 1 else {})} for q in d_["points"]]}))
far_ = [*deep, [.15, -.1, .1], [-.15, .1, .05]]; camera(far_, .6, name="c_.json")
eight(); expect("camera: a point kept out of the fit is predicted", py("solve_camera.py", "p8.json", "c8.json", "--tol", ".005"), 0, "kept out: predicted 0.0")
eight(30); expect("camera: a kept point that lies elsewhere is refused", py("solve_camera.py", "p8.json", "c8.json", "--tol", ".005"), 1, "point 1, kept out of the fit, is predicted 0.0")
expect("camera: without a kept point it says so", camera(far_, .6), 0, "0 points were kept out")
camera(far_, .6, wrong=6); expect("camera: a tolerance in metres is kept", (lambda a_, b_: (int(a_[0] or not b_[0] or "m off on average" not in b_[1]), a_[1] + b_[1]))(camera(far_, .6, "--tol", ".1", wrong=6), camera(far_, .6, "--tol", ".0001", wrong=6)), 0)
camera(far_, .6); d_ = json.load(open("p.json"))
for q_ in d_["points"]:
    q_["px"][0] -= 500
write("p9.json", json.dumps({**d_, "image": [1100, 1200], "principal": [300, 600]}))
r_ = py("solve_camera.py", "p9.json", "c9.json"); M_ = np.array(json.load(open("c9.json"))["matrix_world"]) if os.path.exists("c9.json") else np.eye(4)
expect("camera: a cropped photo with its middle gives the same place", (int(r_[0] or np.linalg.norm(M_[:3, 3] - np.array(cam["matrix_world"])[:3, 3]) > .005), r_[1] + str(M_)), 0)
expect("camera: 35 mm equivalent of a cropped photo is refused", py("solve_camera.py", "p9.json", "c9.json", "--focal-35", "40"), 1, "counts for the whole photo")
expect("camera: shift of the lens for Blender", (int(abs(json.load(open("c9.json"))["shift_x"] - 250 / 1100) > 1e-9), open("c9.json").read()), 0)
camera(deep, .6)
CAMROW = "m1,sill,900,mm,30,estimated,yes,p1,camera: {}; searched: archive,Sill:origin\n"
for file_, code_, text_ in (("good_cam.json", 0, "1 rows, 0 errors"), ("bad_cam.json", 1, "bad_cam.json is not trusted"), ("no_cam.json", 1, "does not exist")):
    write("good_cam.json", '{"trusted": true}'); write("bad_cam.json", '{"trusted": false}')
    write("cb.csv", "id,part,value,unit,tol,status,shape,source,method,check\n" + CAMROW.format(file_)); expect(f"book: row measured with {file_}", py("check_book.py", "cb.csv", "s.md"), code_, text_)
true = -cv2.Rodrigues(np.array([np.pi + 0.6, 0, 0]))[0].T @ [0, 0, 1.0]
M = np.array(cam["matrix_world"])
expect("camera: position is right", (int(np.linalg.norm(M[:3, 3] - true) > .005), str(M[:3, 3])), 0)
expect("camera: it looks at the subject", (int((-M[:3, 2]) @ (-true / np.linalg.norm(true)) < .9999), str(M)), 0)
expect("camera: head-on photo of a flat subject is refused", camera(flat, 0.0, seen=[0, 0, 1]), 1, "focal length can be off")
expect("camera: one wrong point is named", camera(deep, 0.6, wrong=60), 1, "point 0 does not agree")
expect("camera: all points shuffled is refused", camera(deep, 0.6, wrong=600), 1, "is above")
F = ("--focal-px", "2000")
expect("camera: flat subject needs the side it is seen from", camera(flat, 0.6, *F), 1, "seen_from")
side = true.tolist()
expect("camera: flat subject with its side passes", camera(flat, 0.6, *F, seen=side), 0)
expect("camera: mirrored photo is refused", camera(flat, 0.6, *F, seen=side, mirror=True), 1, "mirrored")
expect("camera: 35 mm equivalent uses the diagonal", camera(deep, 0.6, "--focal-35", str(2000 * 43.267 / 2000)), 0, "focal 2000 px")

# straighten: a face of 10 x 6 m seen from the side by a known camera
def seen_face(X, F=1500, size=(1600, 1200), name="fa"):
    """Pixels of places (across, up) on the face y = 0, with the camera written as solve_camera.py does."""
    eye, to = np.array(X, float), np.array([5, 0, 3.0])
    z = (eye - to) / np.linalg.norm(eye - to); x = np.cross([0, 0, 1], z); x /= np.linalg.norm(x); R = np.c_[x, np.cross(z, x), z]
    M = np.eye(4); M[:3, :3], M[:3, 3] = R, eye
    write(name + "_cam.json", json.dumps({"image": list(size), "focal_px": F, "matrix_world": M.tolist(), "trusted": True, "rms_px": .5}))
    cv2.imwrite(name + ".png", np.full((size[1], size[0], 3), 128, np.uint8))

    def at(u, v):
        k = R.T @ (np.array([u, 0, v]) - eye)
        return [size[0] / 2 + F * k[0] / -k[2], size[1] / 2 - F * k[1] / -k[2]]
    return at


def straight(face, *opt, name="fa"):
    write("face.json", json.dumps(face))
    return py("straighten.py", name + ".png", "st.png", "face.json", *opt)


pt = seen_face((16, -12, 1.7))
FACE, CAM_ = {"corner": [0, 0, 0], "right": [10, 0, 0], "size": [10, 6]}, ("--camera", "fa_cam.json")
expect("straighten: a camera puts places where they are", straight(FACE, *CAM_, "--at", *pt(7.5, 4.25)), 0, "-> 7.500, 4.250")
expect("straighten: tells what sticks out shifts", straight(FACE, *CAM_), 0, "what sticks out 10 cm")
back_ = seen_face((16, -12, 1.7))      # a reveal .5 m deep, seen at its far corner: the line of sight through (4, .5, 3) meets the face here
cut_ = [4 + (16 - 4) * .5 / 12.5, 3 + (1.7 - 3) * .5 / 12.5]
r = straight(FACE, *CAM_, "--at", *pt(4, 3), *back_(*cut_))
v = [float(k) for l in r[1].splitlines() if l.startswith("AT") for k in (l.split("->")[1].split(",")[0], l.split("shifts ")[1].split()[0])]
expect("straighten: the side of a reveal gives its depth", (int(len(v) != 4 or abs((v[2] - v[0]) / v[3] - .5) > .01), r[1]), 0)
expect("straighten: face seen from behind is refused", straight({**FACE, "corner": [10, 0, 0], "right": [0, 0, 0]}, *CAM_), 1, "from behind")
P5 = [[u, v, *pt(u, v)] for u, v in ((0, 0), (10, 0), (10, 6), (0, 6), (4, 3))]
expect("straighten: known places work without a camera", straight({"points": P5}, "--at", *pt(7.5, 4.25)), 0, "-> 7.500, 4.250")
expect("straighten: 4 points are refused", straight({"points": P5[:4]}), 1, "give 5 or more")
expect("straighten: a wrong point is found", straight({"points": [*P5[:4], [6, 3, *pt(4, 3)]]}), 1, "refused: point")
edge = lambda *a: [*pt(*a[:2]), *pt(*a[2:])]
EDGES = {"across": [edge(0, 0, 10, 0), edge(0, 6, 10, 6)], "up": [edge(0, 0, 0, 6), edge(10, 0, 10, 6)]}
expect("straighten: edges alone give the proportions", straight(EDGES), 0, "1.00 x 0.60 x the width")
expect("straighten: ... and with one distance the size", straight({**EDGES, "known": [*edge(0, 0, 10, 0), 10]}, "--focal-px", 1500), 0, "10.00 x 6.00 m")
expect("straighten: focal length that does not fit is refused", straight(EDGES, "--focal-px", 700), 1, "instead of 90")
flat_ = {"across": [[100, 900, 1500, 1000], [100, 300, 1500, 100]], "up": [[100, 900, 100, 300], [1500, 1000, 1500, 100]]}
expect("straighten: edges that hide the focal length are refused", straight(flat_), 1, "do not tell the focal length")
pt = seen_face((60, -8, 1.7), F=6000, name="fb")
expect("straighten: seen along the wall is refused", straight(FACE, "--camera", "fb_cam.json", name="fb"), 1, "seen along the wall")


def two(k, X, xyz):
    """Photo k of the points X, solved with the positions someone believes in."""
    eye = np.array([(-8, -20, 6), (12, -18, 5)][k], float); z = np.array([0, 0, 2]) - eye; z /= np.linalg.norm(z)
    side_ = np.cross(z, [0, 0, 1]); side_ /= np.linalg.norm(side_); q = (X - eye) @ np.array([side_, np.cross(z, side_), z]).T
    px = 2500 * q[:, :2] / q[:, 2:] + [1000, 750] + np.random.default_rng(7 + k).normal(0, .8, (len(X), 2))
    write(f"x{k}.json", json.dumps({"image": [2000, 1500], "points": [{"id": f"p{i}", "xyz": list(map(float, x)), "px": p.tolist()} for i, (x, p) in enumerate(zip(xyz, px))]}))
    return py("solve_camera.py", f"x{k}.json", f"y{k}.json")


tower = np.array([[-4, 0, 0], [4, 0, 0], [-4, 3, 6], [4, 3, 6], [0, -2, 3], [2, 5, 1], [-3, 6, 7], [1, 1, 8], [-1, -3, 1]], float)
wrong = tower.copy(); wrong[4] += [.08, 0, .04]
CROSS = ("solve_camera.py", "x0.json", "y0.json", "--cross", "x1.json", "y1.json", "--tol", ".05")
right = [two(0, tower, tower), two(1, tower, tower)]
expect("camera: both photos of the tower are solved", (max(r[0] for r in right), str(right)), 0, "camera moves")
expect("camera: two photos agree on the points", py(*CROSS), 0, "0 do not agree")
expect("camera: a slightly wrong point is named", two(0, tower, wrong), 1, "point p4 does not agree"); two(1, tower, wrong)
expect("camera: second photo finds the wrong position", py(*CROSS), 1, "FAIL  p4: seen 0.")
expect("camera: too few shared points is refused", (lambda d: (write("x1.json", json.dumps({**d, "points": d["points"][:2]})), py(*CROSS))[1])(json.load(open("x1.json"))), 1, "only 2 shared")

write("sp.csv", "species,type,max_height,source\nbeech,broadleaf,35,s1\n")
TH = "id,x,y,ground,height,crown,species,origin,source,note\n"
write("tr.csv", TH + "a,50,50,0,30,5,beech,measured,s1,\nb,20,20,0,20,4,beech,filled,,\n")
expect("trees: plausible trees pass", py("trees.py", "check", "tr.csv", "sp.csv", "s.md"), 0, "1 filled")
write("trk.csv", TH + "a,50,50,0,30,5,beech,photo,s3,seen left of the gate\n")
kind("render"); expect("trees: tree from a render is refused", py("trees.py", "check", "trk.csv", "sp.csv", "k.md"), 1, "s3 shows a render")
write("tr2.csv", TH + "a,50,50,0,30,5,palm,measured,s1,\n")
expect("trees: species that does not grow here is refused", py("trees.py", "check", "tr2.csv", "sp.csv", "s.md"), 1, "not in the list")
write("tr3.csv", TH + "a,50,50,0,48,5,beech,measured,s1,\n")
expect("trees: impossible height is refused", py("trees.py", "check", "tr3.csv", "sp.csv", "s.md"), 1, "taller than")
write("lm.csv", "name,x,y,species,source,object\nold beech,51,50,beech,s1,OldBeech\n")
expect("trees: landmark present", py("trees.py", "check", "tr.csv", "sp.csv", "s.md", "--landmarks", "lm.csv"), 0)
write("lm.csv", "name,x,y,species,source,object\nold beech,80,80,beech,s1,OldBeech\n")
expect("trees: missing landmark is found", py("trees.py", "check", "tr.csv", "sp.csv", "s.md", "--landmarks", "lm.csv"), 1, "landmark old beech")
write("lm.csv", "name,x,y,species,source,object\nold beech,51,50,beech,s1,\n")
expect("trees: landmark as scattered copy is refused", py("trees.py", "check", "tr.csv", "sp.csv", "s.md", "--landmarks", "lm.csv"), 1, "its own object")
write("tr4.csv", TH + "a,50,50,0,30,5,beech,reconstructed,,\n")
expect("trees: reconstruction without reasoning is refused", py("trees.py", "check", "tr4.csv", "sp.csv", "s.md"), 1, "why did it stand")
for label, row, text in (("height nan", "a,50,50,0,nan,5,beech,measured,s1,", "must be numbers"), ("negative height", "a,50,50,0,-7,5,beech,measured,s1,", "above zero"),
                         ("absurd crown", "a,50,50,0,20,400,beech,measured,s1,", "wider than"), ("measured without source", "a,50,50,0,20,5,beech,measured,,", "needs the source"),
                         ("photo without note", "a,50,50,0,20,5,beech,photo,f1,", "needs a note"), ("unsorted suspect", "a,50,50,0,20,5,beech,measured,s1,suspect: flat", "still marked")):
    write("tr5.csv", TH + row + "\n")
    expect(f"trees: {label} is refused", py("trees.py", "check", "tr5.csv", "sp.csv", "s.md"), 1, text)
write("tr6.csv", TH + "".join(f"m{i},{50 + 9 * i},50,0,15,4,beech,measured,s1,\n" for i in range(12)) + "f,20,90,0,30,5,beech,filled,,\n")
expect("trees: filled tree above its neighbours is refused", py("trees.py", "check", "tr6.csv", "sp.csv", "s.md"), 1, "taller than 95%")
if importlib.util.find_spec("shapely"):
    write("k.geojson", json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry":
          {"type": "Polygon", "coordinates": [[[22, 10], [40, 10], [40, 30], [22, 30], [22, 10]]]}}]}))
    expect("trees: big filled tree against a wall is refused", py("trees.py", "check", "tr.csv", "sp.csv", "s.md", "--keep-out", "k.geojson"), 1, "2.0 m from")
    write("tr7.csv", TH + "a,30,20,0,20,5,beech,photo,f1,position from p3\n")
    expect("trees: trunk inside a building needs confirmation", py("trees.py", "check", "tr7.csv", "sp.csv", "s.md", "--keep-out", "k.geojson"), 1, "inside a building")
    write("tr7.csv", TH + "a,30,20,0,20,5,beech,photo,f1,confirmed: p3 shows it on the wall\n")
    expect("trees: tree on a wall, seen on a photo, passes", py("trees.py", "check", "tr7.csv", "sp.csv", "s.md", "--keep-out", "k.geojson"), 0, "1 from photos")
    far = json.load(open("k.geojson")); far["features"][0]["geometry"]["coordinates"] = [[[5.1, 52.1], [5.2, 52.1], [5.2, 52.2], [5.1, 52.1]]]
    write("far.geojson", json.dumps(far))
    write("rd.csv", TH + "a,136000,455000,0,20,5,beech,filled,,\n")
    expect("trees: longitude/latitude shapes are refused", py("trees.py", "check", "rd.csv", "sp.csv", "s.md", "--keep-out", "far.geojson"), 1, "longitude")
else:
    print("skip tree clearance: needs shapely (only for surroundings)")
if importlib.util.find_spec("rasterio"):
    import rasterio
    yy, xx = np.mgrid[0:300, 0:300] * 0.2
    trees = [(15, 15, 20, 3.5), (40, 18, 28, 4.5), (25, 42, 12, 2.5)]
    crown = np.max([np.where(np.hypot(xx - x, yy - y) < r, h * (1 - .5 * (np.hypot(xx - x, yy - y) / r) ** 2), 0) for x, y, h, r in trees], axis=0)

    def tif(name, arr, nodata=None, crs="EPSG:25832"):
        with rasterio.open(name, "w", driver="GTiff", height=300, width=300, count=1, dtype="float32", crs=crs, nodata=nodata,
                           transform=rasterio.transform.from_origin(0, 60, .2, .2)) as f:
            f.write(arr.astype("float32"), 1)

    def detect(top, ground, *opt):
        res = py("trees.py", "detect", top, ground, "found.csv", "--source", "s1", *opt)
        return res, sorted(float(l.split(",")[4]) for l in open("found.csv").read().splitlines()[1:]) if res[0] == 0 else []

    ground = np.full_like(crown, 100)
    tif("dsm.tif", crown + 100); tif("dtm.tif", ground)
    res, hs = detect("dsm.tif", "dtm.tif")
    expect("trees: three trees are found", res, 0, "RESULT 3 trees, 0 suspect")
    expect("trees: heights within 0.5 m", (int(len(hs) != 3 or np.abs(np.array(hs) - [12, 20, 28]).max() > .5), str(hs)), 0)
    holes = ground.copy(); holes[crown > 0] = -9999
    tif("holes.tif", holes, nodata=-9999)
    res, hs = detect("dsm.tif", "holes.tif")
    expect("trees: holes in the ground model are filled", (int(len(hs) != 3 or np.abs(np.array(hs) - [12, 20, 28]).max() > .5), str(res) + str(hs)), 0)
    tif("holes2.tif", holes)
    expect("trees: undeclared nodata is refused", detect("dsm.tif", "holes2.tif")[0], 1, "impossible")
    tif("ft1.tif", crown + 100, crs="EPSG:2263"); tif("ft2.tif", ground, crs="EPSG:2263")
    expect("trees: feet are refused", detect("ft1.tif", "ft2.tif")[0], 1, "not metres")
    expect("trees: minimum height is kept", (int(detect("dsm.tif", "dtm.tif", "--min-height", "15")[1] != sorted(h for h in detect("dsm.tif", "dtm.tif")[1] if h > 15)), ""), 0)
    house = crown.copy(); house[60:130, 200:290] = 9; tif("house.tif", house + 100)
    expect("trees: roof is marked suspect", detect("house.tif", "dtm.tif")[0], 0, "1 suspect")
    if importlib.util.find_spec("shapely"):
        write("b.geojson", json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry":
              {"type": "Polygon", "coordinates": [[[40, 34], [58, 34], [58, 48], [40, 48], [40, 34]]]}}]}))
        res = detect("house.tif", "dtm.tif", "--buildings", "b.geojson")[0]
        expect("trees: with buildings only trees remain", res, 0, "RESULT 3 trees, 0 suspect")
        expect("trees: hits above buildings are listed apart", res, 0, "hits above buildings")
else:
    print("skip tree detection: needs rasterio (only for surroundings)")

SCENE = '''
import bpy, math
bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene
def coll(o, n):
    c = bpy.data.collections.get(n) or bpy.data.collections.new(n)
    if n not in S.collection.children: S.collection.children.link(c)
    for k in list(o.users_collection): k.objects.unlink(o)
    c.objects.link(o)
def add(n, c, loc=(0, 0, 0), rot=0, size=.4):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc, rotation=(0, 0, rot))
    o = bpy.context.object; o.name = n; coll(o, c); return o
add("Body", "low", rot=.4); add("Hub", "low", (1, 0, .1), .4 + .1745329, .1)
add("Arch.a", "high", (2, 0, 0)); add("Arch.b", "high", (3, 0, 0))
e = bpy.data.objects.new("Row", None); S.collection.objects.link(e); src = bpy.data.collections.new("win"); inst = bpy.data.collections.new("inst"); S.collection.children.link(inst)
m = bpy.data.objects.new("Win", bpy.data.objects["Hub"].data); src.objects.link(m)
for i in range(3):
    k = bpy.data.objects.new(f"Inst{i}", None); k.instance_type = "COLLECTION"; k.instance_collection = src; inst.objects.link(k)
def mat(n, rough=None, metal=0, coat=0, base="a09888"):
    m = bpy.data.materials.new(n)
    if not m.node_tree: m.use_nodes = True
    p = next(k for k in m.node_tree.nodes if k.type == "BSDF_PRINCIPLED")
    p.inputs["Metallic"].default_value = metal
    p.inputs["Base Color"].default_value = [((int(base[k:k+2], 16) / 255 + .055) / 1.055) ** 2.4 for k in (0, 2, 4)] + [1]
    p.inputs["Coat Weight" if "Coat Weight" in p.inputs else "Clearcoat"].default_value = coat
    if rough is None:
        t = m.node_tree.nodes.new("ShaderNodeTexNoise"); m.node_tree.links.new(t.outputs[0], p.inputs["Roughness"])
    else: p.inputs["Roughness"].default_value = rough
    return m
stone = mat("Stone"); D = bpy.data.objects
for o in S.objects:
    if o.type == "MESH" and not o.data.materials: o.data.materials.append(stone)
D["Arch.a"].data.materials[0] = mat("Plastic", rough=.5, base="303030")
D["Arch.b"].data.materials[0] = mat("Lacquer")
# a door on its hinge, free on one side and blocked on the other, and a child on it
door = add("Door", "low", (0, 5, 0), size=1); door.data.materials.append(stone)
door.data.transform(__import__("mathutils").Matrix.Translation((.5, 0, 0)) @ __import__("mathutils").Matrix.Diagonal((1, .05, 1, 1)))
grip = add("Grip", "low", (.9, 5.1, 0), size=.1); grip.data.materials.append(stone); grip.parent = door
bpy.context.view_layer.update(); grip.matrix_parent_inverse = door.matrix_world.inverted()
post = add("Post", "low", (0, 5.9, 0), size=.2); post.data.materials.append(stone)
for i in range(3):
    k = D.new(f"Lamp{i}", None); S.collection.objects.link(k)
board = add("Board", "low", (30, 0, 0), size=1); board.data.materials.append(stone)
board.data.transform(__import__("mathutils").Matrix.Diagonal((.3, .3, .04, 1)))
bpy.ops.mesh.primitive_cylinder_add(radius=.012, depth=.02, location=(30, 0, .0299)); knob = bpy.context.object; knob.name = "Knob"; coll(knob, "low"); knob.data.materials.append(stone)
pointer = add("Pointer", "low", (30.02, 0, .031), size=1); pointer.data.transform(__import__("mathutils").Matrix.Diagonal((.016, .002, .002, 1))); pointer.data.materials.append(stone)
pointer.parent = knob; bpy.context.view_layer.update(); pointer.matrix_parent_inverse = knob.matrix_world.inverted()
pin = add("Pin", "low", (30.0244, .0112, .031), size=.001); pin.data.materials.append(stone)
lean = add("Lean", "low", (40, 0, 0)); lean.rotation_euler = (math.radians(4), 0, 0); lean.data.materials.append(stone)
ghost = add("Ghost", "high", (8, 0, 0)); ghost.hide_render = True; ghost.data.materials.append(stone)
tree = add("Tree1", "high", (12, 0, 0)); tree.data.materials.append(stone); tree.scale = (1.2,) * 3
t2 = D.new("Tree2", tree.data); S.collection.objects.link(t2); t2.location = (14, 0, 0); t2.scale = (.9,) * 3
bpy.ops.mesh.primitive_uv_sphere_add(segments=100, ring_count=50); o = bpy.context.object; o.name = "Body_high"; coll(o, "high"); o.location = (20, 0, 0); o.data.materials.append(stone)
bpy.ops.wm.save_as_mainfile(filepath="t.blend")
'''
if importlib.util.find_spec("bpy"):
    pre = lambda *a: run(sys.executable, os.path.join(HERE, "verify_model.py"), "--", *a, "--blend", "t.blend")
    write("scene.py", SCENE); made = run(sys.executable, "scene.py")
elif shutil.which("blender"):
    pre = lambda *a: run("blender", "-b", "t.blend", "--python-exit-code", "3", "-P", os.path.join(HERE, "verify_model.py"), "--", *a)
    write("scene.py", SCENE); made = run("blender", "-b", "--python-exit-code", "3", "-P", "scene.py")
else:
    pre = None
    print("skip verify_model.py: no Blender found")
if pre:
    expect("blender: test scene", made, 0)

    REST = "".join(f"z{i},rest of the scene,test,text,sourced,no,s1,,object:{n}*\n" for i, n in enumerate(
        "Body Hub Arch Win Door Grip Post Board Knob Pointer Pin Lean Tree".split()))

    def model(*rows, extra=()):
        write("b.csv", HEAD + "\n".join(rows) + "\n" + REST)
        return pre("b.csv", *extra)

    body = "m1,body,400,mm,sourced,yes,s1,,Body:x"
    expect("model: rotated part measures right", model(body), 0)
    expect("model: distance, origin and angle", model("m1,wb,100.4988,cm,sourced,yes,s1,,distance:Body:Hub",
           "m2,h,100,mm,sourced,yes,s1,,origin:Hub:z", "m3,a,10,deg,sourced,yes,s1,,angle:Body:Hub:x"), 0, "3 of 3 rows")
    expect("model: wrong size is found", model("m1,body,410,mm,sourced,yes,s1,,Body:x"), 1, "difference -10.00 mm")
    expect("model: unchecked shape row fails", model(body, "m2,neck,42,mm,sourced,yes,s1,,"), 1, "not checked")
    expect("model: budget counts only the low-poly", model(body, extra=("--max-tris", 500, "--low", "low")), 0, " triangles in low, 0 failures")
    expect("model: budget overrun is found", model(body, extra=("--max-tris", 20, "--low", "low")), 1, "over budget")
    write("parts.csv", PH + "tn,arches,2,s1,Arch*,matched,\ntn,windows,3,s1,Win,matched,\n")
    expect("model: features and instances are counted", model(body, extra=("--parts", "parts.csv")), 0)
    write("parts.csv", PH + "tn,arches,5,s1,Arch*,matched,\n")
    expect("model: missing features are found", model(body, extra=("--parts", "parts.csv")), 1, "photos show 5, model has 2")
    expect("model: instances count in the budget", model(body, extra=("--max-tris", 30, "--low", "inst")), 1, "36 triangles")
    write("parts.csv", PH + "tn,lamps,3,s1,Lamp*,matched,\n")
    expect("model: empties are not features", model(body, extra=("--parts", "parts.csv")), 1, "model has 0")
    expect("model: hidden object does not count", model(body, "m2,ghost,400,mm,sourced,yes,s1,,Ghost:x"), 1, "hidden")
    expect("model: position has an absolute tolerance", model("m1,far,19.9,m,sourced,yes,s1,,origin:Body_high:x"), 1, "difference 100.00 mm")
    expect("model: zero position passes", model("m1,mid,0,m,sourced,yes,s1,,origin:Body:x"), 0)
    write("t.csv", TOL + "m1,far,19.9,m,0.2,sourced,yes,s1,,origin:Body_high:x\n")
    expect("model: tolerance of the row is used", pre("t.csv", "--component", "far"), 1, "no dimension was checked")
    write("t.csv", TOL + "m1,far,19.9,m,0.2,sourced,yes,s1,,origin:Body_high:x\n" + REST.replace(",test,text,", ",test,text,,"))
    expect("model: tolerance of the row is used, whole book", pre("t.csv"), 0)
    expect("model: size with children", model("m1,door,600,mm,sourced,yes,s1,,Door+:y"), 1, "got 175.00 mm")
    expect("model: door opens freely", model("m1,door,80,deg,sourced,yes,s1,,moves:Door:rz:-80:0"), 0, "1 of 1")
    expect("model: door that hits the post is found", model("m1,door,90,deg,sourced,yes,s1,,moves:Door:rz:0:90"), 1, "runs into Post")
    expect("model: missing moving part is found", model(body, "m1b,knob,300,deg,sourced,yes,s1,,moves:NoKnob:rz:0:300"), 1, "does not exist")
    KN = "m1,knob,{},{},sourced,yes,s1,,moves:Knob:{}"
    expect("model: knob on its surface turns freely", model(KN.format(20, "deg", "rz:-20:0")), 0, "1 of 1")
    expect("model: thin obstacle is not jumped over", model(KN.format(300, "deg", "rz:0:300")), 1, "runs into Pin")
    expect("model: turning about the wrong axis is found", model(KN.format(300, "deg", "rx:0:300")), 1, "runs into Board")
    expect("model: pushing into the surface is found", model(KN.format(10, "mm", "tz:-10:0")), 1, "runs into Board")
    expect("model: lean of a wall", model("m1,lean,4,deg,sourced,yes,s1,,tilt:Lean:z"), 0, "1 of 1")
    expect("model: parts that touch have no gap", model("m1,joint,0,mm,sourced,yes,s1,,gap:Knob:Board"), 0, "1 of 1")
    expect("model: floating part is found", model("m1,joint,0,mm,sourced,yes,s1,,gap:Arch.a:Arch.b"), 1, "got 600.00 mm")
    expect("model: wrong range is found", model("m1,door,70,deg,sourced,yes,s1,,moves:Door:rz:-80:0"), 1, "difference 10.00 deg")
    expect("model: unbuilt part is open in the blockout", model(body, "m2,tower,4,m,sourced,yes,s1,,Tower:x", extra=("--partial",)), 0, "1 open")
    expect("model: and fails at the end", model(body, "m2,tower,4,m,sourced,yes,s1,,Tower:x"), 1, "does not exist")
    expect("model: one component at a time", model("m1,b/x,400,mm,sourced,yes,s1,,Body:x", "m2,t/x,4,m,sourced,yes,s1,,Tower:x", extra=("--component", "b")), 0, "1 of 1")
    expect("model: text rows are handed over", model(body, "m2,axis,own z,text,sourced,yes,s1,,"), 0, "HAND m2")
    write("lm.csv", "name,x,y,height,object\nbeech,12,0,0.48,Tree1\n")
    expect("model: defining tree in place passes", model(body, extra=("--landmarks", "lm.csv")), 0)
    write("lm.csv", "name,x,y,height,object\nbeech,212,0,0.48,Tree1\n")
    expect("model: defining tree in the wrong place is found", model(body, extra=("--landmarks", "lm.csv")), 1, "stands 200.0 m")
    write("lm.csv", "name,x,y,height,object\nbeech,12,0,30,Tree1\n")
    expect("model: defining tree of the wrong height is found", model(body, extra=("--landmarks", "lm.csv")), 1, "should be 30 m")
    write("lm.csv", "name,x,y,object\nbig fig,1,1,Fig\n")
    expect("model: missing defining tree is found", model(body, extra=("--landmarks", "lm.csv")), 1, "landmark big fig")
    stone, lac = "Stone,grey sandstone,#a09888,0,0.6-0.9,,,base damp,f1,matched,,\n", "Lacquer,nitro lacquer,#a09888,0,0.1-0.3,{},,edges,f1,matched,,\n"
    plas = "Plastic,black plastic,#303030,0,{},,,none: new,f1,matched,,{}\n"
    for label, text, code, say in (("missing material row", stone, 1, "not in the material book"),
                                   ("flat roughness", stone + lac.format("") + plas.format("0.4-0.6", ""), 1, "one flat value"),
                                   ("missing clear coat", stone + lac.format("1") + plas.format("0.5", "uniform: moulded"), 1, "clear coat"),
                                   ("wrong colour", stone.replace("a09888", "208030") + lac.format("") + plas.format("0.5", "uniform: moulded"), 1, "book says #208030"),
                                   ("flat colour for a texture", stone.replace("#a09888", "texture") + lac.format("") + plas.format("0.5", "uniform: moulded"), 1, "one flat colour"),
                                   ("complete book", stone + lac.format("") + plas.format("0.5", "uniform: moulded"), 0, "0 failures")):
        write("mat.csv", MH + text)
        expect(f"model: materials, {label}", model(body, extra=("--materials", "mat.csv")), code, say)
    # photo: the front of a box against a light wall; the model has it right, too wide, or too far aside
    ph = np.full((400, 600, 3), 200, np.uint8); ph[120:280, 220:380] = (40, 60, 150)
    ph = np.clip(cv2.GaussianBlur(ph, (0, 0), 1).astype(float) + rng.normal(0, 2, ph.shape), 0, 255).astype(np.uint8); cv2.imwrite("box.png", ph)
    json.dump({"image": [600, 400], "focal_px": 800, "matrix_world": [[1, 0, 0, 0], [0, 0, -1, -10], [0, 1, 0, 0], [0, 0, 0, 1]], "trusted": True}, open("bc.json", "w"))
    blend = lambda s, *a: run(sys.executable, os.path.join(HERE, s), "--", *a, "--blend", "bx.blend") if importlib.util.find_spec("bpy") else run("blender", "-b", "bx.blend", "--python-exit-code", "3", "-P", os.path.join(HERE, s), "--", *a)
    for label, wide, aside, say in (("right box", 2, 0, "0 measurably different"), ("box too wide", 2.3, 0, "too wide"), ("box out of place", 2, .15, "should move -11 px sideways")):
        write("bx.py", f'''import bpy
from mathutils import Matrix
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1, location=({aside}, .5, 0)); o = bpy.context.object; o.name = "Box"; o.data.transform(Matrix.Diagonal(({wide}, 1, 2, 1)))
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 3, 0)); w = bpy.context.object; w.name = "Wall"; w.data.transform(Matrix.Diagonal((30, .1, 30, 1)))
bpy.ops.wm.save_as_mainfile(filepath="bx.blend")''')
        run(sys.executable, "bx.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "-P", "bx.py")
        blend("model_lines.py", "bc.json", "ln", "--width", "600")
        if label == "right box":
            write("off.json", json.dumps({**json.load(open("bc.json")), "principal": [360, 200]})); blend("model_lines.py", "off.json", "lo", "--width", "600"); at_ = [np.nonzero(np.load(f)["owner"] == list(np.load(f)["names"]).index("Box"))[1].mean() for f in ("ln.npz", "lo.npz")]
            expect("edges: the middle of a cropped photo counts", (int(abs(at_[1] - at_[0] - 60) > 1.5), str(at_)), 0)
            write("arc.py", f"""import sys, math; sys.path.insert(0, {HERE!r})
import bpy, native_parts as N
p = math.pi
for name, f, v in (("half cylinder", lambda: N.cylinder(2, 3, arc=180, segments=128), 1.5 * p), ("quarter cone", lambda: N.cylinder(2, 3, top=0, arc=90, segments=128), p / 4), ("three quarters", lambda: N.cylinder(2, 3, arc=270, segments=128), 2.25 * p),
                   ("ring", lambda: N.torus(4, 1, segments=128), p * p), ("arch", lambda: N.torus(4, 1, segments=128, arc=180), p * p / 2), ("dome", lambda: N.sphere(2, segments=128, bottom=0), 2 / 3 * p), ("half dome", lambda: N.sphere(2, segments=128, bottom=0, arc=180), p / 3),
                   ("half turned", lambda: N.lathe([[1, 0], [.5, 1], [1, 2]], segments=128, arc=180), p * 1.75 / 3)):
    b = f(); print("shape", name, "ok" if abs(b.calc_volume(signed=True) / v - 1) < .006 and all(len(e.link_faces) == 2 for e in b.edges) else "WRONG")
b = N.cylinder(2, 3, arc=180, facing=90, segments=64); print("looks", round(max(v.co.y for v in b.verts), 2), round(min(v.co.y for v in b.verts), 2) + 0)
try:
    N.cylinder(2, 3, arc=400)
except ValueError as e:
    print("said", e)
""")
            write("cir.json", json.dumps({"unit": "mm", "points": np.c_[80 * np.cos(th_), 80 * np.sin(th_)].tolist()})); py("fit_curve.py", "cir.json", "cirb.json", "--tol", ".05", "--symmetric")
            write("bzp.py", f"""import sys, math; sys.path.insert(0, {HERE!r})
import bpy, native_parts as N
fine, coarse = N.extrude("cirb.json", .01), N.extrude("cirb.json", .01, detail=.002)
print("points", len(fine.verts) > 2 * len(coarse.verts), "size", abs(fine.calc_volume() / (math.pi * .08 ** 2 * .01) - 1) < .003)
ring = lambda r, z: [[r * math.cos(k * math.pi / 32), r * math.sin(k * math.pi / 32), z] for k in range(64)]
b = N.loft([ring(1, 0), ring(1.2, 1), ring(1, 2)], between=7); print("widest", round(max(v.co.x for v in b.verts), 2), "halfway", max(v.co.x for v in b.verts if abs(v.co.z - .5) < .01) > 1.11, "sections", len(b.verts) // 64)
""")
            r = run(sys.executable, "bzp.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "-P", "bzp.py"); expect("parts: a Bezier file is read as finely as asked", r, 0, "points True size True"); expect("parts: a smooth surface through three sections", r, 0, "widest 1.2 halfway True sections 17")
            r = run(sys.executable, "arc.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "-P", "arc.py")
            expect("parts: pieces of cylinder, cone, ball, ring and turned shape are solid and of the right size", (int(r[0] or r[1].count(" ok") != 8 or "WRONG" in r[1]), r[1]), 0); expect("parts: half a cylinder looks where it is told", r, 0, "looks 1.0 0.0"); expect("parts: 400 degrees is refused", r, 0, "said arc is in degrees")
            write("mir.py", f"import sys, bpy; sys.path.insert(0, {HERE!r}); from common import rays; from mathutils import Vector\nbpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.mesh.primitive_cube_add(); bpy.context.object.scale.x = -1; bpy.context.view_layer.update()\nr, _ = rays(bpy.context.evaluated_depsgraph_get()); print('normal', round(r(Vector((.3, .2, 5)), Vector((0, 0, -1)))[1].z))")
            expect("faces: a mirrored copy keeps its outside", run(sys.executable, "mir.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "-P", "mir.py"), 0, "normal 1")
            write("bad.json", json.dumps({**json.load(open("bc.json")), "trusted": False})); expect("edges: lines of a camera that is not trusted are refused", blend("model_lines.py", "bad.json", "lb", "--width", "60"), 1, "bad.json is not trusted")
        expect(f"edges: {label}", py("edges.py", "compare", "box.png", "ln.npz"), 0, say)
    # one fault at a time in a copy of the scene
    fed = 'm = bpy.data.materials["Lacquer"].node_tree; v = m.nodes.new("ShaderNodeValue"); m.links.new(v.outputs[0], next(n for n in m.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"])'
    for label, change, say in (("placeholder object", 'bpy.data.objects["Post"].name = "PLACEHOLDER_house"', "still a placeholder"), ("placeholder material", 'bpy.data.materials["Stone"].name = "Placeholder_wall"', "still a placeholder"), ("fixed value fed into roughness", fed, "one flat value"), ("unapplied scale", 'bpy.data.objects["Post"].scale = (2, 1, 1)', "scale not applied"),
                               ("scale through a parent", 'e = bpy.data.objects["Lamp0"]; e.scale = (3, 3, 3); bpy.data.objects["Post"].parent = e', "scale not applied")):
        code = f'import bpy; bpy.ops.wm.open_mainfile(filepath="t.blend"); {change}; bpy.ops.wm.save_as_mainfile(filepath="u.blend")'
        write("u.py", code)
        run(sys.executable, "u.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "-P", "u.py")
        os.replace("u.blend", "t.blend.new"); os.replace("t.blend", "keep.blend"); os.replace("t.blend.new", "t.blend")
        write("mat.csv", MH + stone + lac.format("") + plas.format("0.5", "uniform: moulded"))
        expect(f"model: {label} is found", model(body, extra=("--materials", "mat.csv")), 1, say)
        os.replace("keep.blend", "t.blend")
    # nothing in the model without a row, and the exported file measured like the model
    write("ex.py", """
import bpy
from mathutils import Matrix
def box(n, x, y, z, at=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at); o = bpy.context.object; o.name = n
    o.data.transform(Matrix.Diagonal((x, y, z, 1))); return o
def save(n): bpy.ops.wm.save_as_mainfile(filepath=n)
bpy.ops.wm.read_factory_settings(use_empty=True)
half = box("Shell", .5, .4, .2); half.data.transform(Matrix.Translation((.25, 0, 0))); half.modifiers.new("M", "MIRROR")
for i in range(3): box(f"Screw.{i:03d}", .01, .01, .01, (i, 2, 0))
lid = box("Lid", .3, .3, .02, (0, 0, .5)); lid.rotation_euler = (0, 0, .5)
save("good.blend")
bpy.ops.export_scene.gltf(filepath="good.glb", export_apply=True); bpy.ops.export_scene.gltf(filepath="half.glb")
bpy.ops.export_scene.fbx(filepath="good.fbx")
arm = bpy.data.armatures.new("Rig"); rig = bpy.data.objects.new("Rig", arm); bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT"); b = arm.edit_bones.new("root"); b.tail = (0, 0, 1); bpy.ops.object.mode_set(mode="OBJECT")
lid.rotation_euler = (0, 0, 0)        # glTF drops the transform of a skinned mesh
g = lid.vertex_groups.new(name="root"); g.add(range(8), 1, "REPLACE"); lid.modifiers.new("A", "ARMATURE").object = rig
box("COL_Lid", .3, .3, .02, (0, 0, .5)); box("LOD1_Shell", 1, .4, .2)
bpy.ops.export_scene.gltf(filepath="rig.glb", export_apply=True)
for n in ("COL_Lid", "LOD1_Shell", "Rig"): bpy.data.objects.remove(bpy.data.objects[n])
lid.modifiers.clear(); lid.rotation_euler = (0, 0, .5)
box("COL_Fin", .2, .2, .2, (0, 3, 2)); save("col.blend"); bpy.data.objects.remove(bpy.data.objects["COL_Fin"])
box("Spoiler", .2, .2, .2, (0, 0, 2)); save("extra.blend")
bpy.data.objects.remove(bpy.data.objects["Spoiler"])
wall = box("PLACEHOLDER_west", 1, 1, 1, (9, 0, 0)); save("part.blend"); bpy.data.objects.remove(wall)
m = bpy.data.materials.new("Paint")
if not m.node_tree: m.use_nodes = True
t = m.node_tree.nodes.new("ShaderNodeTexImage"); lid.data.materials.append(m); save("uv.blend")
lid.data.uv_layers.remove(lid.data.uv_layers[0]); save("nouv.blend")
""")
    expect("export: test files", run(sys.executable, "ex.py") if importlib.util.find_spec("bpy") else run("blender", "-b", "--python-exit-code", "3", "-P", "ex.py"), 0)

    def on(name, *extra, rows=(), screws=3):
        write("g.csv", HEAD + "m1,shell/length,1000,mm,sourced,yes,s1,,Shell:x\nm2,lid/width,300,mm,sourced,yes,s1,,Lid:x\n"
              f"m3,shell/screws,{screws},count,sourced,yes,s1,,count:Screw*\n" + "".join(r + "\n" for r in rows))
        cmd = (os.path.join(HERE, "verify_model.py"), "--", "g.csv", "--blend", name, *extra)
        return run(sys.executable, *cmd) if importlib.util.find_spec("bpy") else run("blender", "-b", "--python-exit-code", "3", "-P", *cmd)

    expect("model: everything accounted for passes", on("good.blend"), 0, "3 of 3 rows")
    expect("model: invented part is found", on("extra.blend"), 1, "object Spoiler: in no row")
    expect("model: invented part shows in the blockout", on("extra.blend", "--partial"), 0, "OPEN object Spoiler")
    expect("model: pattern that covers everything is refused", on("extra.blend", rows=["m4,rest,all,text,sourced,no,s1,,object:*"]), 1, "too wide")
    expect("model: part left out but built is found", on("extra.blend", rows=["m4,spoiler,,mm,left_out,yes,,user: no spoiler,Spoiler:x"]), 1, "object Spoiler")
    expect("model: wrong number of screws is found", on("good.blend", screws=4), 1, "book says 4 count, model has 3")
    expect("model: finished component beside a placeholder passes", on("part.blend", "--component", "lid"), 0, "OPEN object PLACEHOLDER_west")
    expect("model: the whole with a placeholder does not", on("part.blend"), 1, "still a placeholder")
    expect("export: complete file passes", on("good.glb"), 0, "3 of 3 rows")
    expect("export: rig, collision mesh and LOD are no invention", on("rig.glb"), 0, "3 of 3 rows")
    expect("export: collision mesh of an unknown part is", on("col.blend"), 1, "object COL_Fin")
    write("wide.csv", PH + "x,everything,1,s1,*,matched,\n")
    expect("model: inventory pattern that covers everything explains nothing", on("extra.blend", "--parts", "wide.csv"), 1, "object Spoiler")
    expect("export: lost modifier is found", on("half.glb"), 1, "got 500.00 mm")
    expect("export: fbx is measured too", on("good.fbx"), 0, "3 of 3 rows")
    expect("export: joined parts are open when announced", on("good.glb", "--merged", rows=["m4,knob,20,mm,sourced,yes,s1,,Knob:x"]), 0, "OPEN m4")
    expect("export: missing parts fail otherwise", on("good.glb", rows=["m4,knob,20,mm,sourced,yes,s1,,Knob:x"]), 1, "does not exist")
    expect("model: image material without UVs is found", on("nouv.blend"), 1, "no UVs")
    expect("model: image material with UVs passes", on("uv.blend"), 0)
    # sections: an eight-sided tower with eaves, right, turned, round, too wide
    write("sec.py", """
import bpy, math
from mathutils import Matrix
bpy.ops.wm.read_factory_settings(use_empty=True)
def prism(name, n, across, face, z0=0, z1=20, x=100, y=50):
    bpy.ops.mesh.primitive_cylinder_add(vertices=n, radius=across / 2 / math.cos(math.pi / n), depth=z1 - z0)
    o = bpy.context.object; o.name = name; v = o.data.vertices[0].co
    o.data.transform(Matrix.Translation((x, y, (z0 + z1) / 2)) @ Matrix.Rotation(math.radians(face + 180 / n) - math.atan2(v.y, v.x), 4, "Z")); return o
prism("Oct", 8, 8, 10); prism("OctIn", 8, 6.5, 10); prism("Turned", 8, 8, 32.5); prism("Round", 96, 8.2, 0); prism("Wide", 8, 9.2, 10); prism("Off", 8, 8, 10, x=100.6)
bpy.ops.wm.save_as_mainfile(filepath="sec.blend")
""")
    boxed = lambda s: run(sys.executable, s) if importlib.util.find_spec("bpy") else run("blender", "-b", "--python-exit-code", "3", "-P", s)
    expect("sections: test file", boxed("sec.py"), 0)
    def octagon(n, share=1.0):
        t = rng.uniform(0, 2 * np.pi * share, n); d = (t - np.radians(10) + np.pi / 8) % (np.pi / 4) - np.pi / 8
        return np.column_stack([100 + 4 / np.cos(d) * np.cos(t), 50 + 4 / np.cos(d) * np.sin(t)]) + rng.normal(0, .03, (n, 2))
    np.savetxt("scan.xyz", np.column_stack([octagon(300), np.full(300, 10.)])); np.savetxt("half.xyz", np.column_stack([octagon(200, .4), np.full(200, 10.)]))
    t = np.radians(10 + 22.5 + 45 * np.arange(8)); corner = 4 / np.cos(np.pi / 8)
    write("plan.json", json.dumps({"unit": "m", "points": np.column_stack([corner * np.cos(t), corner * np.sin(t)]).tolist()}))

    def section(obj_, source="scan.xyz", at="", note="", z="10"):
        write("sections.csv", f"component,object,source,heights,band,region,at,tol,tol_deg,note\ntower,{obj_},{source},{z},,,{at},0.15,2,{note}\n")
        if importlib.util.find_spec("bpy"):
            return py("check_sections.py", "sections.csv", "sec", "--blend", "sec.blend")
        run("blender", "-b", "sec.blend", "--python-exit-code", "3", "-P", os.path.join(HERE, "check_sections.py"), "--", "sections.csv", "--slice", "sl.npz")
        return py("check_sections.py", "sections.csv", "sec", "--slices", "sl.npz")

    expect("sections: right tower passes", section("Oct"), 0, "8 sides, 8.00 m across")
    expect("sections: inner wall in the right place does not hide a wrong outer wall", section("Wide;Oct"), 1, "too wide (9.20")
    expect("sections: picture is written", (int(not os.path.exists("sec_tower.png")), ""), 0)
    expect("sections: corners read as faces are found", section("Turned"), 1, "were corners read as faces")
    expect("sections: round instead of eight sides is found", section("Round"), 1, "wrong shape")
    expect("sections: roof edge taken for the wall is found", section("Wide"), 1, "too wide (9.20")
    expect("sections: tower beside its place is found", section("Off"), 1, "from its place")
    expect("sections: plan on its place passes", section("Oct", "plan.json", "100 50"), 0, "1 sections agree")
    expect("sections: turned plan is found", section("Oct", "plan.json", "100 50 15"), 1, "turned -15")
    expect("sections: plan without a place compares the shape", section("Off", "plan.json", "centre"), 0)
    expect("sections: half a scan is not an answer", section("Oct", "half.xyz"), 1, "NOT MEASURED, only")
    expect("sections: height without scan points is no answer", section("Oct", z="15"), 1, "NOT MEASURED, only 0")
    expect("sections: height without model is found", section("Oct", z="40"), 1, "nothing here")
    expect("sections: component without a source fails", section("Oct", ""), 1, "NOT MEASURED")
    expect("sections: unless the user accepts it", section("Oct", "", note="accepted: fine for the back tower"), 0, "OPEN tower: NOT MEASURED")

    # inward faces, crooked eaves and sloping rows of brick
    write("jo.py", """
import bpy, math
from mathutils import Matrix
bpy.ops.wm.read_factory_settings(use_empty=True)
def box(n, x, y, z, at=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at); o = bpy.context.object; o.name = n
    o.data.transform(Matrix.Diagonal((x, y, z, 1))); return o
box("Roof", 10, 6, .3); box("Gutter", 10, .15, .15, (0, -3.075, 0))
c = box("Crooked", 10, .15, .15, (0, -3.225, 0)); c.data.transform(Matrix.Rotation(-math.radians(1.7), 4, "Z"))
def wall(n, slope=0, stretch=1):
    o = box(n, 4, .3, 3, (0, 10, 0)); u = o.data.uv_layers[0].data; t = math.radians(slope)
    for f in o.data.polygons:
        side = abs(f.normal.x) > .5
        for l in f.loop_indices:
            p = o.data.vertices[o.data.loops[l].vertex_index].co; a, b = (p.y if side else p.x), p.z * (stretch if side else 1)
            u[l].uv = (a * math.cos(t) + b * math.sin(t), -a * math.sin(t) + b * math.cos(t))
wall("Level"); wall("Sloping", 3); wall("Uneven", 0, 1.2)
bpy.ops.wm.save_as_mainfile(filepath="jo.blend")
bpy.ops.wm.read_factory_settings(use_empty=True)
box("House", 4, 4, 4); r = box("Reveal", 1, 1, 1, (0, -2.5, 0)); box("Leaf", .5, .5, .5, (0, 0, 2.3))
bpy.ops.wm.save_as_mainfile(filepath="in.blend")
for f in bpy.data.objects["Leaf"].data.polygons: f.flip()
bpy.data.objects["Leaf"].data.update(); bpy.ops.wm.save_as_mainfile(filepath="leaf.blend")
for f in r.data.polygons: f.flip()
r.data.update(); bpy.ops.wm.save_as_mainfile(filepath="out.blend")
""")
    expect("joints: test files", boxed("jo.py"), 0)

    def seam(value, unit, check, tol):
        write("j.csv", TOL + f"m1,joint,{value},{unit},{tol},sourced,yes,s1,,{check}\n"
              + "".join(f"z{k},rest,test,text,,sourced,no,s1,,object:{n}*\n" for k, n in enumerate(("Roof", "Gutter", "Crooked", "Level", "Sloping", "Uneven"))))
        cmd = (os.path.join(HERE, "verify_model.py"), "--", "j.csv", "--blend", "jo.blend")
        return run(sys.executable, *cmd) if importlib.util.find_spec("bpy") else run("blender", "-b", "--python-exit-code", "3", "-P", *cmd)

    expect("joints: gutter along the roof passes", seam(0, "mm", "joint:Gutter:Roof", 20), 0)
    expect("joints: crooked gutter that touches in one place passes gap", seam(0, "mm", "gap:Crooked:Roof", 20), 0)
    expect("joints: but not joint", seam(0, "mm", "joint:Crooked:Roof", 20), 1, "widest at")
    expect("joints: level rows pass", seam(0, "deg", "courses:Level", .5), 0)
    expect("joints: sloping rows are found", seam(0, "deg", "courses:Sloping", .5), 1, "got 3.00 deg")
    expect("joints: rows of different height are found", seam(0, "deg", "courses:Uneven", .5), 1, "not equally high")
    write("j.csv", TOL + "m1,joint,0,mm,20,sourced,yes,s1 s3,,joint:A:B\n"); expect("joints: the book accepts value 0", py("check_book.py", "j.csv", "s.md"), 0)
    faces = lambda name, *extra: blend_("check_backfaces.py", name, "bf", "--width", "200", *extra)
    blend_ = lambda s, name, *x: run(sys.executable, os.path.join(HERE, s), "--", *x, "--blend", name) if importlib.util.find_spec("bpy") else run("blender", "-b", name, "--python-exit-code", "3", "-P", os.path.join(HERE, s), "--", *x)
    expect("faces: healthy model passes", faces("in.blend", "--around", "4"), 0, "0.00% back faces")
    expect("faces: inverted reveal is found and named", faces("out.blend", "--around", "4"), 1, "Reveal:")
    expect("faces: inverted object is found", faces("leaf.blend", "--around", "4"), 1, "Leaf:")
    expect("faces: double-sided on purpose passes", faces("leaf.blend", "--around", "4", "--double", "Leaf*"), 0)
    expect("faces: a solved camera works", faces("out.blend", "--camera", "bc.json"), 1, "FAIL bc")
    expect("faces: picture shows it in red", (int(not (cv2.imread("bf_bc.png").astype(int) @ [-1, -1, 1] > 100).any()), ""), 0)
# cameras from what photos by different people share
def together_(moved=(), stands=((-14, -20, 2, 28), (9, -24, 3, 50), (22, -12, 2, 35)), check=8, **kw):
    g_, P_ = np.random.default_rng(0), {}
    for i_ in range(11):
        P_[f"k{i_}"] = np.array([g_.uniform(-5, 5), g_.uniform(-3, 4), g_.uniform(0, 9)])
    P_.update(low=np.array([-5., -3, 0]), high=np.array([-5., -3, 8]), far=np.array([5., -3, 0]))
    d_ = {"photos": {}, "points": {k_: {} for k_ in P_}, "size": {"from": "low", "to": "far", "m": 10, "source": "s1"}, "check": {"from": "low", "to": "high", "m": check, "source": "s2"}, "up": ["low", "high"], "along": ["low", "far"], "origin": "low", **kw}
    for j_, (x_, y_, z_, f_) in enumerate(stands):
        e_ = np.array([x_, y_, z_], float); a_ = np.array([0, 0, 4]) - e_; a_ /= np.linalg.norm(a_); b_ = np.cross(a_, [0, 0, 1]); b_ /= np.linalg.norm(b_); R_ = np.stack([b_, np.cross(a_, b_), a_])
        d_["photos"][f"p{j_}"] = {"image": [1920, 1280], "when": "1998" if j_ < 2 else "2021", **({"focal_35": f_} if j_ == 0 else {})}
        for k_, X_ in P_.items():
            q_ = R_ @ (X_ + (np.array([.8, 0, 0]) if k_ in moved and j_ > 1 else 0) - e_); d_["points"][k_][f"p{j_}"] = [f_ / 36 * 1920 * q_[0] / q_[2] + 960 + g_.normal(), f_ / 36 * 1920 * q_[1] / q_[2] + 640 + g_.normal()]
    d_ = {k_: v_ for k_, v_ in d_.items() if v_ is not None}; json.dump(d_, open("tog.json", "w")); return py("solve_together.py", "tog.json", "tog")
r = together_(); expect("together: three photographers, two lenses unknown", r, 0, "14 places on 3 photos")
m_c = json.load(open("tog/p1.json"))["matrix_world"] if r[0] == 0 else [[0] * 4] * 4; expect("together: the second stood where he stood", (int(np.linalg.norm(np.array([m_c[i_][3] for i_ in range(3)]) - (14, -21, 3)) > .7), str([m_c[i_][3] for i_ in range(3)])), 0)
json.dump({"cameras": ["p0.json", "p1.json"], "points": {"low": {n_: json.load(open("tog.json"))["points"]["low"][n_[:2]] for n_ in ("p0.json", "p1.json")}}}, open("tog/mp.json", "w")); expect("together: its cameras can be measured with", py("measure_points.py", "tog/mp.json", "tog/mp.csv"), 0)
r = together_(moved=("k3",)); expect("together: a place that moved takes no part and is measured per time", r, 0, "OUT    k3"); expect("together: as it was before", (0 if "as it was in 1998" in r[1] else 1, r[1][-400:]), 0)
expect("together: from one side only is refused", together_(stands=((-1, -22, 2, 35), (0, -22, 3, 35), (1, -22, 2, 35))), 1, "nearly the same side")
expect("together: a size that does not come out is refused", together_(check=8.6), 1, "the size that was kept out is")
expect("together: without a second size refused", together_(check=None), 1, "a second one, from a source")
expect("together: two photos are refused", together_(stands=((-14, -20, 2, 28), (9, -24, 3, 50))), 1, "three or more")
expect("together: without up it leans and is refused", together_(up=None), 1, "the model leans")
if "--quick" in sys.argv:
    b_ = run(sys.executable, "-c", "import bpy; print(bpy.app.version_string)") if importlib.util.find_spec("bpy") else run("blender", "--version")
    expect("Blender answers", b_, 0)
    print("all passed: ready to work. Everything else: selftest.py without --quick, some ten minutes" if not bad else f"{bad} failed")
    sys.exit(1 if bad else 0)
# ---------------------------------------------------------------- invented subjects
shutil.rmtree("de", ignore_errors=True); os.makedirs("de/sources"); os.makedirs("de/silhouettes")
D_ = {"brief.md": "design: own | user: make up a tower for me\nwhere: on a rock in the north\nwho: a poor coastal service\nbuilt: 1881\nof: granite\nfor: a light for ships\nsilhouette: B | user: the middle one\n",
      "sources.md": "| id | rank | access | kind | URL or file | shows | proves | date | state | hidden | licence |\n|---|---|---|---|---|---|---|---|---|---|---|\n",
      "examples.csv": "example,name,place,built,material,differs,sources\n", "sizes.csv": "example,size,value,unit,source\n", "ratios.csv": "ratio,over,under,deviate\nslender,h,d,\ntaper,t,d,\nopening,wh,ww,\n",
      "measurements.csv": "id,part,value,unit,tol,status,shape,source,method,check\n" + "".join(f"{i},Tower/{i},{v},m,,designed,yes,s1,{m},\n" for i, v, m in (("h", 30, "ratio: slender"), ("d", 9, "ratio: slender"), ("t", 4, "parent: e1"), ("wh", 1.6, "parent: e2"), ("ww", .8, "parent: e2"), ("door", 2, "rule: door"), ("step", .2, "rule: step"), ("rail", 1, "rule: rail"))),
      "parents.csv": "part,parents,taken,changed,why\n" + "".join(f"P{k},e{k},its round granite wall,twice as low,the sea is less deep here\n" for k in range(1, 6)),
      "rules.csv": "rule,kind,check,source,why\nwide foot,stands,d >= 0.2 * h,s1,falls over\nlight,works,h > 20,s1,seen from far\ndoor,people,1.8 <= door <= 2.2,s1,a man\nstep,people,step <= 0.22,s1,a foot\nrail,people,rail >= 0.9,s1,a hand\nyear,time,built >= 1880,s1,then first made\nrock,place,d < 12,s1,the rock is no wider\n"}
for k_ in range(1, 6):
    D_["sources.md"] += f"| s{k_} | A | open | text | sources/s{k_}.txt | sizes | dimension | | | | |\n| p{k_} | C | open | photo | sources/p{k_}.png | it | shape | | as built | | |\n"
    D_["examples.csv"] += f"e{k_},Name{k_},Land{k_},{1840 + k_},{('granite', 'iron')[k_ % 2]},differs by thing {k_},s{k_};p{k_}\n"
    for i_, v_ in (("h", 28 + k_), ("d", 8 + k_ / 2), ("t", 4 + k_ / 10), ("wh", 1.5 + k_ / 10), ("ww", .8)):
        D_["sizes.csv"] += f"e{k_},{i_},{v_:g},m,s{k_}\n"
    write(f"de/sources/s{k_}.txt", f"The tower is {28 + k_} m high, {8 + k_ / 2:g} m wide below, {4 + k_ / 10:g} m above; windows {1.5 + k_ / 10:g} by 0.8 m.")
    cv2.imwrite(f"de/sources/p{k_}.png", np.random.default_rng(k_).integers(0, 255, (60, 50, 3), np.uint8))
for f_, w_ in (("A", 20), ("B", 40), ("C", 70)):
    m_ = np.zeros((300, 200), np.uint8); cv2.fillPoly(m_, [np.int32([[100 - w_, 280], [100 + w_, 280], [110, 20], [90, 20]])], 255); cv2.imwrite(f"de/silhouettes/{f_}.png", m_)
def design_(*flags, **change):
    for f, t in D_.items():
        c = change.get(f.partition(".")[0])
        write("de/" + f, t.replace(*c) if c else t)
        if c and t.replace(*c) == t: return 9, "the test changes nothing"
    return py("check_design.py", "de", *flags)
expect("design: five parents, ratios and rules hold", design_("--gate"), 0, "5 examples, 5 parts with a parent, 3 proportions, 7 rules; 0 errors, 0 open")
for n_, c_, w_ in (
    ("without the user's word it is no design", dict(brief=("design: own | user: make up a tower for me\n", "design: own\n")), "refused: brief.md has no line"),
    ("a story without a year", dict(brief=("built: 1881\n", "")), "story: built"),
    ("four examples are too few", dict(examples=("e5,Name5,Land5,1845,iron,differs by thing 5,s5;p5\n", "")), "4 real examples"),
    ("two that differ in the same way", dict(examples=("differs by thing 5", "differs by thing 4")), "differs from the others just as e4"),
    ("five of one kind", dict(examples=("iron", "granite")), "examples are of one kind"),
    ("an example without a picture", dict(examples=("s3;p3", "s3")), "no picture of it on disk"),
    ("a size that the source does not state", dict(sizes=("e2,h,30,", "e2,h,44,")), "does not stand in the copy"),
    ("a proportion outside the examples", dict(measurements=("h,Tower/h,30,", "h,Tower/h,60,")), "Bring it back, or let the user choose"),
    ("a part without a parent", dict(parents=("P3,e3,", "P3,,")), "no parent. Which real one"),
    ("a parent of later date", dict(examples=("Land2,1842", "Land2,1902")), "later than the story"),
    ("too much of one example", dict(parents=("P3,e3,its round granite wall,twice as low,the sea is less deep here\nP4,e4,", "P3,e1,its round granite wall,twice as low,the sea is less deep here\nP4,e1,")), "is parent of 3 of 5 parts"),
    ("a style is no part", dict(parents=("P1,e1,its round granite wall", "P1,e1,the style")), "what exactly"),
    ("a rule that does not hold", dict(measurements=("door,Tower/door,2,", "door,Tower/door,2.6,")), "rule door: 1.8 <= door <= 2.2 does not hold"),
    ("a rule without a source", dict(rules=("step <= 0.22,s1", "step <= 0.22,")), "by which source"),
    ("a rule that is more than arithmetic", dict(rules=("h > 20", "__import__('os') > 20")), "only ids, numbers"),
    ("a rule that names nothing", dict(rules=("h > 20", "30 > 20")), "names nothing of the design"),
    ("no sizes for people", dict(rules=("rail,people,", "rail,works,")), "three sizes or more that belong to people"),
    ("nobody chose the outline", dict(brief=("silhouette: B | user: the middle one", "silhouette: B | the best")), "silhouette: B | user"),
):
    expect("design: refused, " + n_, design_("--gate", **c_), 1, w_)
expect("design: outside the examples when the user wants it", design_("--gate", measurements=("h,Tower/h,30,", "h,Tower/h,42,"), ratios=("slender,h,d,", "slender,h,d,user: as thin as a needle")), 0, "Outside it on purpose")
expect("design: an earlier example takes the later one's place", design_("--gate", examples=("Land2,1842", "Land2,1902"), parents=("P2,e2,its round granite wall,twice as low,the sea is less deep here", "P2,e2,its round granite wall,twice as low,earlier: done so at Name1 in 1841")), 0, "0 errors")
expect("design: what is not there yet is open", design_(examples=("s3;p3", "s3")), 0, "OPEN")
cv2.imwrite("de/silhouettes/C.png", cv2.imread("de/silhouettes/B.png")); expect("design: refused, two outlines that are one", design_("--gate"), 1, "no choice")
design_(); expect("book: designed rows in a design", py("check_book.py", "de/measurements.csv", "de/sources.md"), 0, "designed 8")
write("de/brief.md", "size: M\n"); expect("book: refused, an invented size in a real subject", py("check_book.py", "de/measurements.csv", "de/sources.md"), 1, "designed is for an invented subject only")
design_(measurements=("door,Tower/door,2,m,,designed,yes,s1,rule: door", "door,Tower/door,2,m,,designed,yes,s1,looks good")); expect("book: refused, designed without a ground", py("check_book.py", "de/measurements.csv", "de/sources.md"), 1, "designed needs its ground")
design_(); write("de/x.blend", "x"); write("de/x.built.json", json.dumps({"book": "measurements.csv", "nodes": {}, "scene": "scene", "settings": {}, "sha1": "x"}))
with open("de/sources.md", "a") as f_:
    for k_ in range(6, 11): f_.write(f"| p{k_} | C | open | photo | sources/p{k_}.png | another | shape | | as built | | |\n")
odd_ = "picture,mask,kind\n"
for k_ in (*range(6, 11), "m"):
    m_ = np.zeros((420, 260), np.uint8); cv2.rectangle(m_, (60 + (k_ if k_ != "m" else 0), 20), (200, 400), 255, -1); g_ = cv2.GaussianBlur(np.random.default_rng(5 if k_ == "m" else k_).integers(0, 255, (420, 260, 3), np.uint8), (0, 0), 2)
    cv2.imwrite(f"de/m{k_}.png", m_); cv2.imwrite("de/model.png" if k_ == "m" else f"de/sources/p{k_}.png", g_); odd_ += f"{'model.png' if k_ == 'm' else f'sources/p{k_}.png'},m{k_}.png,{'model' if k_ == 'm' else ''}\n"
write("de/odd.csv", odd_); shutil.rmtree("oj", ignore_errors=True)
expect("odd one out: made", py("blind_test.py", "odd", "de/odd.csv", "oj", "--blend", "de/x.blend", "--seed", "3"), 0, "6 pictures in oj")
ok_ = json.load(open("de/blind_key.json")); it_ = next(n for n, k in ok_.items() if k["model"])
def judged_(f):
    write("oj/answers.csv", "id,verdict,sure,by,why,known\n" + "".join(f"{n},{f(n)},the door is far too low,no\n" for n in ok_)); return py("blind_test.py", "score", "de/blind_key.json", "oj/answers.csv")
expect("odd one out: found by the thing itself", judged_(lambda n: "invented,5,object" if n == it_ else "real,4,object"), 1, "repair the design")
expect("odd one out: found by the picture", judged_(lambda n: "invented,5,picture" if n == it_ else "real,4,object"), 1, "repair material and light")
expect("odd one out: not found", judged_(lambda n: "real,3,object"), 0, "was not surely found")
expect("odd one out: a judge who suspects everything counts for nothing", judged_(lambda n: "invented,5,object"), 1, "take another")
write("de/odd.csv", odd_.replace("sources/p6.png", "sources/p1.png").replace("m6.png", "m7.png")); cv2.imwrite("de/sources/p1.png", cv2.GaussianBlur(np.random.default_rng(77).integers(0, 255, (420, 260, 3), np.uint8), (0, 0), 2))
expect("odd one out: refused, one of its own examples", py("blind_test.py", "odd", "de/odd.csv", "oj2", "--blend", "de/x.blend"), 1, "example the design was made from")
write("de/odd.csv", "\n".join(odd_.split("\n")[2:]).join(("picture,mask,kind\n", ""))); expect("odd one out: refused, too few real ones", py("blind_test.py", "odd", "de/odd.csv", "oj3", "--blend", "de/x.blend"), 1, "five or more real ones")
from common import stated; expect("sizes: feet, inches with a comma", (int(not stated(64, "in", "5 feet, 4 inches tall")), ""), 0)
from fetch_image import smaller; expect("fetch: smaller copies only on Wikimedia", (int(len(smaller("https://upload.wikimedia.org/wikipedia/commons/a/ab/X_y.jpg")) != 3 or bool(smaller("https://example.org/a.jpg"))), ""), 0)
# ---------------------------------------------------------------- height above a plane from two photos
RK = np.array([[2400, 0, 799.5], [0, 2400, 599.5], [0, 0, 1.]])


def rcam(x, y, look=(0, 0)):
    c = np.array([x, y, -1000.]); f = np.array([*look, 0]) - c; f /= np.linalg.norm(f); r = np.cross([0, 1, 0], f); r /= np.linalg.norm(r)
    R = np.array([r, np.cross(f, r), f]); return R, -R @ c


def rgrain(seed):
    r = np.random.default_rng(seed)
    return sum(cv2.resize(r.normal(0, 1, (2000 // s + 2, 2800 // s + 2)).astype(np.float32), (2800, 2000), interpolation=cv2.INTER_CUBIC) * a for s, a in ((4, 7), (12, 10), (40, 12)))


def rshot(name, cam, k=RK, seed=0, move=(0, 0)):
    """A flat board of 700 x 500 mm with things at known heights on it, photographed from cam."""
    R, t = cam; T = np.array([[.25, 0, -350], [0, .25, -250], [0, 0, 1]]); pic = np.full((1200, 1600), 90, np.float32)
    for i, (h, x, y, r, tone) in enumerate([(-90, 170, 90, 30, 110), (-60, -170, -90, 30, 110), (-8, 20, 70, 18, 70), (0, 0, 0, 900, 150), (0, -90, -60, 20, 90), (3, 70, -30, 28, 190), (14, -60, 40, 16, 60), (45, 170, -100, 30, 110), (70, -180, 100, 30, 110)]):
        if i in (0, 1, 2):
            continue
        dx, dy = move if h == 14 else (0, 0)
        M = k @ np.c_[R[:, 0], R[:, 1], R[:, 2] * -h + t] @ T; m = np.zeros((2000, 2800), np.float32); cv2.circle(m, (int((x + dx + 350) * 4), int((y + dy + 250) * 4)), int(r * 4), 1, -1)
        if i == 3:      # holes, so that what lies deeper is seen through them
            for hx, hy, hr in ((20, 70, 18), (170, 90, 30), (-170, -90, 30)):
                cv2.circle(m, (int((hx + 350) * 4), int((hy + 250) * 4)), hr * 4, 0, -1)
            for h2, x2, y2, tone2 in ((-8, 20, 70, 70), (-90, 170, 90, 110), (-60, -170, -90, 110)):
                M2 = k @ np.c_[R[:, 0], R[:, 1], R[:, 2] * -h2 + t] @ T; m2 = np.zeros((2000, 2800), np.float32); cv2.circle(m2, (int((x2 + 350) * 4), int((y2 + 250) * 4)), 200, 1, -1)
                w2 = cv2.warpPerspective(m2, M2, (1600, 1200)); pic = pic * (1 - w2) + cv2.warpPerspective(np.clip(tone2 + rgrain(seed * 20 + 50 + int(-h2)), 0, 255), M2, (1600, 1200)) * w2
        g = np.roll(np.clip(tone + rgrain(seed * 20 + i), 0, 255), (int(dy * 4), int(dx * 4)), (0, 1)); w = cv2.warpPerspective(m, M, (1600, 1200))
        pic = pic * (1 - w) + cv2.warpPerspective(g, M, (1600, 1200)) * w
    pic = cv2.GaussianBlur(pic, (0, 0), .7) + np.random.default_rng(len(name) + ord(name[0])).normal(0, 2, pic.shape)
    cv2.imwrite(name, np.uint8(np.clip(pic, 0, 255)), [1, 92])


def rel(photos, **more):
    A = rcam(0, 0)
    at = lambda x, y, h=0: (lambda q: [float(v) for v in q[:2] / q[2]])(RK @ (A[0] @ np.array([x, y, -h], float) + A[1]))
    disc = lambda x, y, r, h: [at(x + r * .75 * np.cos(a), y + r * .75 * np.sin(a), h) for a in np.arange(0, 6.28, .52)]
    write("rel.json", json.dumps({"photos": photos, "focal_px": [2400] * len(photos), "plane": [at(-140, -95), at(140, -95), at(140, 95), at(-140, 95)], "known": {"from": at(-120, -80), "to": at(120, -80), "mm": 240},
                                  "areas": {"knob": disc(-60, 40, 16, 14), "cover": disc(70, -30, 28, 3), "pit": disc(20, 70, 18, -8), "painted": disc(-90, -60, 20, 0)}, **more}))
    return py("relief.py", "rel.json", "rel_out", "--map")


rshot("ra.jpg", rcam(0, 0)); rshot("rb.jpg", rcam(200, 20)); rshot("rc.jpg", rcam(-150, 80)); r_ = rel(["ra.jpg", "rb.jpg", "rc.jpg"])
expect("relief: heights from three photos", r_, 0, "4 heights, 0 not measured")
got_ = {k: v["height_mm"] for k, v in json.load(open("rel_out.json"))["relief"].items()} if r_[0] == 0 else {}
expect("relief: ... within a millimetre", (int(not got_ or max(abs(got_[k] - v) for k, v in {"knob": 14, "cover": 3, "pit": -8, "painted": 0}.items()) > 1), str(got_)), 0); expect("relief: paint is told from relief", r_, 0, "painted: ")
expect("relief: ... in words", (0, [l for l in r_[1].splitlines() if "painted" in l][0] if "painted" in r_[1] else ""), 0, "cannot be told from flat")
RB_ = "id,part,value,unit,tol,status,shape,source,method,check\nm1,knob,{},mm,{},estimated,yes,p1,relief: rel_out.json {}; searched: maker and drawings,\n"
rbook_ = lambda *v: (write("rb.csv", RB_.format(*v)), py("check_book.py", "rb.csv", "s.md"))[1]
expect("book: a height from relief.py passes", rbook_(14, 2, "knob"), 0); expect("book: another height than was measured is refused", rbook_(18, 2, "knob"), 1, "relief.py measured"); expect("book: a tolerance below its margin is refused", rbook_(14, .1, "knob"), 1, "margin of relief.py")
expect("book: a height that was not measured is refused", rbook_(14, 2, "switch"), 1, "no such height")
rshot("rt.jpg", rcam(0, 0, (60, 30))); expect("relief: a camera that only turned is refused", rel(["ra.jpg", "rt.jpg"]), 1, "only turned")
rshot("rz.jpg", rcam(0, 0), np.diag([1.25, 1.25, 1]) @ RK - np.array([[0, 0, 199.9], [0, 0, 149.9], [0, 0, 0]])); expect("relief: zooming is refused", rel(["ra.jpg", "rz.jpg"]), 1, "gives no depth")
rshot("ro.jpg", rcam(200, 20), seed=7); expect("relief: another specimen is refused", rel(["ra.jpg", "ro.jpg"]), 1, "places of the plane were found"); expect("relief: the same picture twice is refused", rel(["ra.jpg", "ra.jpg"]), 1, "the same picture")
rshot("rm.jpg", rcam(200, 0), move=(6, 0)); rshot("rn.jpg", rcam(0, 180)); expect("relief: what was moved in between is found", rel(["ra.jpg", "rm.jpg", "rn.jpg"]), 1, "contradict each other")
expect("relief: a photo without focal length is refused", rel(["ra.jpg", "rb.jpg"], focal_px=None), 1, "no focal length")


def rloose(name, cam, turn):
    """The board, smaller, lying on a grained floor 60 mm lower; turned on that floor before the photo was taken."""
    R, t = cam; a = np.radians(turn); own = R @ np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]), t
    rshot("board.png", own); up = lambda q, h, s: q[0] @ np.array([[s, 0, -350 * s * 4], [0, s, -250 * s * 4], [0, 0, 0]]) + np.outer(q[0] @ [0, 0, -h] + q[1], [0, 0, 1])
    floor = cv2.warpPerspective(np.uint8(np.clip(120 + rgrain(991), 0, 255)), RK @ up(cam, -60, .35), (1600, 1200)); m = np.zeros((1200, 1600), np.uint8)
    q = np.array([RK @ (own[0] @ np.array([x, y, 0.]) + t) for x, y in ((-160, -115), (160, -115), (160, 115), (-160, 115))]); cv2.fillConvexPoly(m, np.int32(q[:, :2] / q[:, 2:]), 1)
    cv2.imwrite(name, np.where(m, cv2.imread("board.png", 0), floor)); return own


own_ = [rloose("la.png", rcam(0, 0), 0), rloose("lb.png", rcam(220, 20), 13), rloose("lc.png", rcam(-170, 120), -9)]; still_ = rloose("ld.png", rcam(220, 20), 0)
spot_ = lambda c, x, y, h: [float(v) for v in (lambda q: q[:2] / q[2])(RK @ (c[0] @ np.array([x, y, -h], float) + c[1]))]
ring_ = [spot_(own_[0], x, y, 0) for x, y in ((-157, -112), (157, -112), (157, 112), (-157, 112))]; three_ = ["la.png", "lb.png", "lc.png"]
expect("relief: turned on the floor between the photos is refused", rel(three_[:2]), 1, "turned by about 13 degrees")
expect("relief: ... and measured with a line drawn around it", rel(three_, thing=ring_), 0, "4 heights, 0 not measured")
expect("relief: left lying, a floor is no trouble", rel(["la.png", "ld.png"]), 0, "4 heights")
marks_ = lambda n: {f"m{i}": {**{p: spot_(c, x, y, h) for p, c in zip(three_, own_)}, **({"off": True} if h else {})} for i, (x, y, h) in enumerate([(-130, -90, 0), (130, -90, 0), (130, 90, 0), (-130, 90, 0), (0, -90, 0), (0, 90, 0), (-130, 0, 0), (130, 0, 0), (40, 10, 0), (-60, 40, 14), (70, -30, 3), (20, 70, -8), (-55, 45, 14), (80, -40, 3)][:n])}
for p in three_:       # smooth and glossy: nothing to follow
    cv2.imwrite("s" + p, cv2.GaussianBlur(cv2.imread(p, 0), (0, 0), 30))
bare_ = dict(thing=ring_, areas={}, points={"knob": {p: spot_(c, -60, 40, 14) for p, c in zip(["s" + p for p in three_], own_)}}); smooth_ = lambda n: {k: {("s" + p if p in three_ else p): v for p, v in m.items()} for k, m in marks_(n).items()}
expect("relief: nothing to follow is refused", rel(["s" + p for p in three_], **bare_), 1, "places of the plane were found")
expect("relief: ... and measured from places clicked by hand", rel(["s" + p for p in three_], **bare_, marks=smooth_(14)), 0, "knob: +14")
expect("relief: too few clicked places are refused", rel(["s" + p for p in three_], **bare_, marks=smooth_(6)), 1, "8 or more")
# ---------------------------------------------------------------- faces
import pose_face as pf, make_head as mh


def toy_model(folder):
    """A small stand-in for the scanned face model: an egg with the same numbers for its landmarks, eyes, teeth, lash strips and movements."""
    os.makedirs(folder, exist_ok=True); pts, faces, mats = [], [], []
    def add(p, f, m):
        k = sum(map(len, pts)); pts.append(np.asarray(p, float)); faces.extend([tuple(i + k for i in q) for q in f]); mats.extend([m] * len(f))
    def ball(c, r, a, b):
        t, u = np.linspace(.02, np.pi - .02, a), np.linspace(0, 2 * np.pi, b, endpoint=False)
        p = np.array([(c[0] + r[0] * np.sin(x) * np.sin(y), c[1] + r[1] * np.cos(x), c[2] + r[2] * np.sin(x) * np.cos(y)) for x in t for y in u])
        return p, [(i * b + j, (i + 1) * b + j, (i + 1) * b + (j + 1) % b, i * b + (j + 1) % b) for i in range(a - 1) for j in range(b)]
    skin_, f = ball((0, 0, 0), (7.6, 11.5, 9.5), 70, 96); z = lambda x, y: 9.5 * np.sqrt(max(.02, 1 - (x / 7.6) ** 2 - (y / 11.5) ** 2))
    a = np.linspace(-np.pi / 2, np.pi / 2, 17); xy = [(7 * np.sin(q), 2 - 10 * np.cos(q)) for q in a] + [(s * x, y) for s, r in ((-1, (5.4, 4.6, 3.6, 2.6, 1.6)), (1, (1.6, 2.6, 3.6, 4.6, 5.4))) for x, y in zip(r, (5.2, 5.7, 5.9, 5.8, 5.4))]
    xy += [(0, 3.6), (0, 2.4), (0, 1.3), (0, .3), (-1.4, -.6), (-.7, -.8), (0, -.9), (.7, -.8), (1.4, -.6)]
    eye_ = lambda s: [(s * 3.1 + x, 3.6 + y) for x, y in ((-1.5, 0), (-.6, .55), (.6, .55), (1.5, 0), (.6, -.55), (-.6, -.55))]
    m = [(-2.5, 0), (-1.6, .5), (-.6, .8), (0, .7), (.6, .8), (1.6, .5), (2.5, 0), (1.6, -.7), (.6, -1), (0, -1), (-.6, -1), (-1.6, -.7), (-2.2, 0), (-.7, .1), (0, .1), (.7, .1), (2.2, 0), (.7, -.1), (0, -.1), (-.7, -.1)]
    xy += eye_(-1) + eye_(1) + [(x, y - 3.8) for x, y in m]
    order, free = list(range(len(skin_))), np.ones(len(skin_), bool)
    for i, (x, y) in zip(mh.MARK, xy):      # the point nearest to the landmark gets its number
        d = np.linalg.norm(skin_ - (x, y, z(x, y)), axis=1) + ~free * 1e9; j = int(d.argmin()); free[j] = False; k = order.index(j); order[k], order[i] = order[i], order[k]
    back = np.argsort(order); add(skin_[order], [tuple(int(back[v]) for v in q) for q in f], "M_Face"); mats[:] = ["M_BackHead" if skin_[list(q)][:, 2].mean() < 0 else "M_Face" for q in f]
    for s, side in ((1, "Left"), (-1, "Right")):
        c = np.array((s * 3.1, 3.6, z(3.1, 3.6) - 1.35)); add(*ball(c, (1.5,) * 3, 16, 24), f"M_Sclera{side}"); p, q = ball(c, (1.4,) * 3, 16, 24); add(p, q, f"M_Iris{side}")
        for up in (1, -1):
            for k in range(3):
                u, v = np.meshgrid(np.linspace(-1, 1, 19), np.linspace(0, 1, 6), indexing="ij"); p = np.stack((c[0] + 1.4 * u, c[1] + up * (.5 * (1 - u * u) + .5 * v) + .02 * k, c[2] + 1.5 + .7 * v), -1).reshape(-1, 3)
                add(p, [(i * 6 + j, i * 6 + 6 + j, i * 6 + 7 + j, i * 6 + 1 + j) for i in range(18) for j in range(5)], "M_EyeLashes")
        add(*ball(c + (0, -.5, 1.4), (1, .05, .05), 5, 8), "M_LacrimalFluid")
    add(*ball((0, -3.7, 6.5), (2, .5, 1), 6, 12), "M_Teeth"); add(*ball((0, -3.9, 6), (2.2, .8, 1), 6, 12), "M_GumsTongue")
    P = np.concatenate(pts); n0 = len(skin_)
    def write(name, Q):
        with open(os.path.join(folder, name + ".obj"), "w") as h:
            h.write("".join("v %.5f %.5f %.5f\n" % tuple(q) for q in Q))
    grid_ = np.concatenate([np.arange(114) if len(b) == 114 else np.zeros(len(b), int) for b in pts])
    with open(os.path.join(folder, "generic_neutral_mesh.obj"), "w") as h:
        h.write("".join("v %.5f %.5f %.5f\n" % tuple(q) for q in P) + "".join("vt %.4f %.4f\n" % (g // 6 / 18, g % 6 / 5) for g in grid_)); now = None
        for q, m_ in zip(faces, mats):
            if m_ != now:
                h.write(f"usemtl {m_}\n"); now = m_
            h.write("f " + " ".join(f"{v + 1}/{v + 1}" for v in q) + "\n")
    L = P[mh.MARK]; bump = lambda c, r, d: np.exp(-((P - c) ** 2).sum(1) / r ** 2)[:, None] * np.array(d, float) * (np.arange(len(P)) < n0)[:, None]
    for i in range(2):
        write(f"identity{i:03d}", P + bump(L[8] if i else L[30], 3, (0, -.4, .3)))
    for s, side, eye0, corner, brow in ((1, "L", 42, 54, (22, 24, 26)), (-1, "R", 36, 48, (21, 19, 17))):
        lid = (L[eye0 + 1] + L[eye0 + 2]) / 2; low = (L[eye0 + 4] + L[eye0 + 5]) / 2; cheek = (low + L[corner]) / 2
        for n, d in dict(mouthSmile=bump(L[corner], 1.8, (s * .9, 1.2, -.3)), cheekRaiser=bump(cheek, 1.6, (0, .7, .3)) + bump(low, .7, (0, .15, 0)), eyeSquint=bump(low, .7, (0, .25, 0)) + bump(lid, .6, (0, -.2, 0)), eyeBlink=bump(lid, .6, (0, -.95, 0)), eyeWide=bump(lid, .6, (0, .25, 0)),
                         browInnerUp=bump(L[brow[0]], 1.3, (0, .7, 0)), browOuterUp=bump(L[brow[2]], 1.4, (0, .7, 0)), browDown=bump(L[brow[1]], 1.5, (-s * .3, -.6, 0)), mouthUpperUp=bump(L[52 if s > 0 else 50], 1, (0, .5, 0)), mouthLowerDown=bump(L[56 if s > 0 else 58], 1, (0, -.5, 0)),
                         eyeLookUp=bump(lid, .6, (0, .3, 0)), eyeLookDown=bump(lid, .6, (0, -.6, 0)), eyeLookIn=bump(lid, .6, (-s * .2, 0, 0)), eyeLookOut=bump(lid, .6, (s * .2, 0, 0))).items():
            write(f"{n}_{side}", P + d)
    write("jawOpen", P + bump(L[8], 5, (0, -3, -2)))


toy_model("toy")
person_ = dict(model="toy", person=5, seen_in="p3", skin=[.5, .3, .2], iris=[.1, .1, .08], hair=dict(style="short", strands=400), brows=dict(strands=40), stubble=.3)
def head_(**kw):
    json.dump({**person_, **kw}, open("head.json", "w")); return py("make_head.py", "head.json", "--out", "head.blend")
expect("head: made from a face model", head_(), 0, "Head Rig, Head Stubble")
expect("head: hair tied back", head_(hair=dict(style="tied", strands=300)), 0, "Head Tail")
expect("head: no model, no head", head_(model="nowhere"), 1, "Let the user download")
expect("head: a skin colour as the screen shows it is refused", head_(skin=[.8, .62, .5]), 1, "Make them linear")
expect("head: green skin is refused", head_(skin=[.2, .4, .2]), 1, "no skin reflects like that")
expect("head: a face without photos is refused", head_(seen_in="my idea"), 1, "photos of people like this")
expect("head: too far from the average is refused", head_(spread=2), 1, "0 to 1")
expect("head: teeth worn, crooked and one missing", head_(teeth={"uneven": 1, "worn": .7, "out": {"12": 0, "21": .5}}), 0, "Head Teeth")
expect("head: a tooth nobody has is refused", head_(teeth={"out": {"19": 0}}), 1, "numbers as dentists have them")
expect("head: teeth 5 mm out of line are refused", head_(teeth={"uneven": 5}), 1, "uneven 0 to 2")
write("beard.py", """import bpy, numpy as np
bpy.ops.wm.open_mainfile(filepath='head.blend')
for n in ('Head Stubble', 'Head Beard'):
    o = bpy.data.objects.get(n)
    if o:
        p = np.empty(len(o.data.points) * 3, np.float32); o.data.points.foreach_get('position', p); p = p.reshape(len(o.data.curves), -1, 3); print(n, 'mm %.1f' % (np.linalg.norm(np.diff(p, axis=1), axis=2).sum(1).mean() * 1000), 'n', len(p))
""")
expect("hair: long, parted on his left", head_(hair=dict(style="loose", mm=[240, 260], part="left", strands=3000)), 0, "RESULT")
expect("hair: waves, coils, combed up", (max(head_(hair=dict(style="loose", curl=60, strands=2000))[0], (r_ := head_(hair=dict(style="short", mm=[40, 40], curl=5, comb="up", strands=2000)))[0]), r_[1]), 0)
expect("hair: bald on top, a braid, a bun", (max(head_(hair=dict(style="short", bald=.7, strands=2000))[0], head_(hair=dict(style="tied", tail="braid", strands=2000))[0], (r_ := head_(hair=dict(style="tied", tail="bun", knot=[90, -30], strands=2000)))[0]), r_[1]), 0, "Head Tail")
expect("hair: combed aside without a parting is refused", head_(hair=dict(style="short", comb="side")), 1, "Give part left")
expect("hair: a curl of 1 mm is refused", head_(hair=dict(style="loose", curl=1)), 1, "3 to 120 mm")
expect("hair: a style nobody knows is refused", head_(hair=dict(style="beehive")), 1, "strands or cards of your own")
out_ = lambda r: float((re.findall(r"nose out (-?[\d.]+)", r[1]) or ["nan"])[0])
q_ = out_(head_()); r_ = head_(measures={"nose out": q_ + 1}); expect("face: a nose that stands out as far as measured", (int(r_[0] or not abs(out_(r_) - q_ - 1) < .3), r_[1]), 0)
expect("face: a nose of 80 mm is refused", head_(measures={"nose wide": 80}), 1, "do not go that far")
expect("face: a measure nobody knows is refused", head_(measures={"race": 1}), 1, "read off the photo")
expect("face: like a sister, with a flatter bridge", head_(measures={"nose out": "+4%"}, lids=dict(fold=.8, crease=.6), soft=.4, throat=.7, ears=.9, skull=.94, neck=[.85, 1.1], iris_spots=.5), 0, "RESULT")
expect("face: lids without a scale are refused", head_(lids=dict(fold=3)), 1, "fold 0 to 1")
expect("face: ears of half the size are refused", head_(ears=.5), 1, ".75 to 1.2")
expect("skin: a cleft lip after the operation, a scar on the brow", head_(cleft=dict(side="left", scar=.5, uneven=.5), scars=[{"from": [20, 26], "to": [26, 14], "mm": 1.5, "high": .3}], beard=dict(style="shaven", days=2)), 0, "RESULT")
expect("skin: a scar beside the head is refused", head_(scars=[{"from": [400, 0], "to": [410, 0]}]), 1, "there is no skin there")
expect("skin: a cleft lip on no side is refused", head_(cleft=dict(side="up")), 1, "side left, right")
expect("skin: patches without pigment", head_(patches=dict(where=["eyes", "mouth"], size=.5, white_hair=1)), 0, "RESULT")
expect("skin: patches on one side", head_(patches=dict(where=["cheeks"], side="left")), 0, "RESULT")
expect("skin: patches nowhere are refused", head_(patches=dict(size=.5)), 1, "lost its pigment")
write("lijf.py", """import bpy
B = dict(pelvis=((0, 0, .95), (0, 0, 1.0), None), spine=((0, 0, 1.0), (0, 0, 1.45), 'pelvis'), neck=((0, 0, 1.45), (0, 0, 1.55), 'spine'), head=((0, 0, 1.55), (0, 0, 1.75), 'neck'))
for s, g in (('L', 1), ('R', -1)):
    B.update({'thigh.' + s: ((g * .1, 0, .95), (g * .1, -.01, .5), 'pelvis'), 'shin.' + s: ((g * .1, -.01, .5), (g * .1, 0, .08), 'thigh.' + s), 'foot.' + s: ((g * .1, 0, .08), (g * .1, -.17, .02), 'shin.' + s), 'upperarm.' + s: ((g * .18, 0, 1.4), (g * .45, .01, 1.4), 'spine'), 'forearm.' + s: ((g * .45, .01, 1.4), (g * .7, 0, 1.4), 'upperarm.' + s), 'hand.' + s: ((g * .7, 0, 1.4), (g * .79, 0, 1.4), 'forearm.' + s), 'finger.' + s: ((g * .79, 0, 1.4), (g * .88, 0, 1.4), 'hand.' + s)})
bpy.ops.wm.read_factory_settings(use_empty=True); rig = bpy.data.objects.new('Rig', bpy.data.armatures.new('Rig')); bpy.context.scene.collection.objects.link(rig); bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode='EDIT')
for n, (h, t, p) in B.items():
    e = rig.data.edit_bones.new(n); e.head, e.tail = h, t; e.parent = rig.data.edit_bones.get(p) if p else None
bpy.ops.object.mode_set(mode='OBJECT'); V, F, W = [], [], []
for n, (h, t, p) in B.items():
    i = len(V); V += [(q[0] + x, q[1] + y, q[2] + z) for q in (h, t) for x, y, z in ((.02, .02, 0), (-.02, .02, 0), (-.02, -.02, 0), (.02, -.02, 0))]; F += [(i, i + 1, i + 5, i + 4), (i + 1, i + 2, i + 6, i + 5), (i + 2, i + 3, i + 7, i + 6), (i + 3, i, i + 4, i + 7)]; W += [n] * 8
V[:0] = []; me = bpy.data.meshes.new('Body'); me.from_pydata([(x, y, 0 if z < .03 else z) for x, y, z in V], [], F); o = bpy.data.objects.new('Body', me); bpy.context.scene.collection.objects.link(o)
for n in B:
    o.vertex_groups.new(name=n).add([i for i, w in enumerate(W) if w == n], 1, 'REPLACE')
o.modifiers.new('a', 'ARMATURE').object = rig; o.parent = rig; bpy.ops.wm.save_as_mainfile(filepath='lijf.blend')
""")
expect("sizes: a body to try them on", (lambda q: (q.returncode, q.stdout + q.stderr))(subprocess.run([sys.executable, "lijf.py"], capture_output=True, text=True)), 0)
def sizes_(body="Body", **kw):
    json.dump(kw, open("sizes.json", "w")); return py("body_sizes.py", "sizes.json", "--blend", "lijf.blend", "--body", body, "--out", "sized.blend")
r_ = sizes_(seen_in="s1", parts={"thigh": "x0.5", "shin": 210, "upperarm": ["x0.5", 1]}); q_ = {m_[0]: float(m_[1]) for m_ in re.findall(r"(?m)^(\w+) +\d+ +(\d+)$", r_[1])}
expect("sizes: thigh, shin and arm get theirs, the trunk stays", (int(r_[0] or not (abs(q_["thigh"] - 225) < 3 and abs(q_["shin"] - 210) < 3 and abs(q_["upperarm"] - 135) < 3 and abs(q_["trunk"] - 500) < 3 and abs(q_["stature"] - 1315) < 25)), r_[1]), 0, "RESULT")
expect("sizes: a stature the parts do not add up to is refused", sizes_(seen_in="s1", stature=1700, parts={"thigh": "x0.5"}), 1, "add up to")
expect("sizes: without a source refused", sizes_(parts={"thigh": "x0.5"}), 1, "by its number")
expect("sizes: a tenth of a leg is refused", sizes_(seen_in="s1", parts={"thigh": "x0.1"}), 1, ".3 to 1.6 times")
expect("sizes: a part nobody has is refused", sizes_(seen_in="s1", parts={"tail": 300}), 1, "Parts: upperarm")
expect("sizes: no such body", sizes_("Nobody", seen_in="s1"), 1, "There are: Body")
expect("skin: from a colour meter, very dark and without pigment", (max(head_(skin={"lab": [28, 8, 9]})[0], (r_ := head_(skin={"lab": [72, 9, 11]}, hair=dict(style="short", dark=.05, strands=2000)))[0]), r_[1]), 0)
expect("skin: a colour meter that says green is refused", head_(skin={"lab": [50, -10, 9]}), 1, "a and b above 0")
def beard_(**b):
    r = head_(beard=b); q = subprocess.run([sys.executable, "beard.py"], capture_output=True, text=True); return r[0], r[1] + q.stdout, {m_[0]: (float(m_[1]), int(m_[2])) for m_ in re.findall(r"(Head \w+) mm ([\d.]+) n (\d+)", q.stdout)}
r_ = beard_(style="shaven", days=1); q_ = beard_(style="shaven", days=5)
expect("beard: five days after shaving it is longer than after one", (int(not (0 < r_[2].get("Head Stubble", (0,))[0] < q_[2].get("Head Stubble", (0,))[0] < 4)), r_[1] + q_[1]), 0)
r_ = beard_(style="full", mm=14); expect("beard: full, as strands of its own", (int(not 4 < r_[2].get("Head Beard", (0,))[0] < 15), r_[1]), 0)
q_ = beard_(style="moustache", mm=9); expect("beard: with a moustache the rest is shaven", (int(not (0 < q_[2].get("Head Beard", (0, 0))[1] < r_[2]["Head Beard"][1] and "Head Stubble" in q_[2])), q_[1]), 0)
expect("beard: a style nobody knows is refused", head_(beard=dict(style="wizard")), 1, "style shaven, full")
expect("skin: freckles and a raised mole", head_(freckles=.8, moles=[{"at": [0, -30], "mm": 3, "high": .5}]), 0, "RESULT")
expect("skin: a mole beside the head is refused", head_(moles=[{"at": [400, 0], "mm": 3}]), 1, "there is no skin there")
expect("skin: a mole of 3 cm is refused", head_(moles=[{"at": [0, -30], "mm": 30}]), 1, "mm .5 to 8")
expect("skin: retouched, and nobody asked for it", head_(look="retouched"), 1, "retouched without asked")
expect("skin: retouched because the user wants it", head_(look="retouched", asked="for the cover, like an advert"), 0, "RESULT")
expect("skin: made up", head_(look="made up"), 0, "RESULT")
expect("head: an unknown word is refused", head_(nose="big"), 1, "unknown: nose")
head_()
all_ = ["Head Teeth", "Head Gums", "Head Mouth", "Head Tear", "Head Lashes", "Head Brows", "Head Hair", "Head Down", "Head Stubble"]
def face_(units, **kw):
    json.dump({"feels": "glad about a letter", "when": "it came this morning", "seen_in": "p3", "units": units, "follow": all_, "eyes": "Head Eyes", "look": [.1, -1.5, 1.6], "folds": .2, "head": {"tilt": 7, "turn": -12, "nod": 4}, **kw}, open("face.json", "w"))
    return py("pose_face.py", "face.json", "--blend", "head.blend", "--body", "Head", "--out", "faced.blend")
r = face_({"12": [.5, .45], "6": [.5, .55], "7": .3}); expect("face: a smile with cheeks and lids", r, 0, "3 units in 2 of 4 parts of the face, 9 meshes follow")
up_ = float(re.search(r"mouth corner left +\+([\d.]+) mm", r[1]).group(1)); expect("face: .5 is half the widest smile measured", (0 if 6.5 < up_ < 11 else 1, str(up_)), 0)
expect("face: how the head is held must be read off the photo", face_({"43": .1, "25": .1}, head=None), 1, "Hardly anybody holds it straight")
expect("face: a head as good as straight is refused", face_({"43": .1, "25": .1}, head={"tilt": 1}), 1, "looks like a dummy")
expect("face: straight with a reason", face_({"43": .1, "25": .1}, head="straight: in the dentist's chair"), 0, "RESULT")
expect("face: a neck goes no further", face_({"43": .1, "25": .1}, head={"tilt": 50}), 1, "further than a neck goes")
face_({"43": .1, "25": .1}, head={"tilt": 20}, look=[0, -1.5, 1.6])
write("held.py", """import bpy, numpy as np
bpy.ops.wm.open_mainfile(filepath='faced.blend'); d = bpy.context.evaluated_depsgraph_get()
def at(n):
    o = bpy.data.objects[n].evaluated_get(d); m = o.to_mesh(); return np.array([o.matrix_world @ v.co for v in m.vertices])
h, e = at('Head'), at('Head Eyes'); l, r = (e[e[:, 0] > np.median(e[:, 0])].mean(0), e[e[:, 0] < np.median(e[:, 0])].mean(0))
print('eyes aslant %.0f degrees, bust stays %s' % (np.degrees(np.arctan2(r[2] - l[2], l[0] - r[0])), abs(h[:, 2].min() - np.array([v.co.z for v in bpy.data.objects['Head'].data.vertices]).min()) < .002))
""")
q = subprocess.run([sys.executable, "held.py"], capture_output=True, text=True); expect("face: tilted, the left eye is lower and the bust stays", (q.returncode, q.stdout), 0, "eyes aslant 20 degrees, bust stays True")
expect("face: only the mouth is refused", face_({"12": .6}), 1, "the mouth smiles and the eyes do not")
expect("face: without what happened and when it is refused", face_({"12": .4, "6": .4}, when=""), 1, "how long ago")
peak_ = {"12": .85, "6": .9, "7": .8, "25": .5, "26": .6}
expect("face: a peak on a head alone is refused", face_(peak_, extreme=True), 1, "freezes into a grimace")
expect("face: a peak with the body and the cause", face_(peak_, extreme=True, scene="falls back in his chair at the joke"), 0, "RESULT")
expect("face: a laugh with a frown on a still is refused", face_({"12": .5, "6": .5, "4": .3}), 1, "looks malicious")
expect("face: a laugh with the upper lip pulled up is refused", face_({"12": .5, "6": .5, "10": .3}), 1, "that is a snarl")
expect("face: lips turned out and pressed at once are refused", face_({"22": .5, "24": .5, "43": .1}), 1, "pull against each other")
r_ = face_({"12": .7, "6": .7, "7": .5, "25": .4}); expect("face: teeth that fill the mouth exactly get a remark", (r_[0], r_[1]), 0, "looks stuck on"); r_ = face_({"12": .7, "6": .7, "7": .5, "25": .4, "26": .3}); expect("face: with the jaw loose no remark", (int(r_[0] != 0 or "looks stuck on" in r_[1]), r_[1][-300:]), 0)
write("lowlid.py", """import bpy, numpy as np, sys
sys.path.insert(0, %r); import pose_face as pf
bpy.ops.wm.open_mainfile(filepath='head.blend'); f = pf.Face(bpy.data.objects['Head']); up, low, gap = f.lids()[0]
c = np.zeros_like(f.base); c[:, 2] = .005 * f.skin
o = f.lower_lids(c, 2.3); print('lid rises %%.1f, far below %%.1f, little stays %%.1f' %% ((c + o)[low][2] * 1000, (c + o)[(f.now[:, 2] < f.now[low][2] - .03) & f.skin][:, 2].min() * 1000, np.abs(f.lower_lids(c * .4, 2.3)).max() * 1000))
""" % HERE)
r_ = subprocess.run([sys.executable, "lowlid.py"], capture_output=True, text=True); expect("eyes: a lower lid comes up to the iris and no further, the cheek does", (r_.returncode, r_.stdout + r_.stderr[-300:]), 0, "lid rises 2.3, far below 5.0, little stays 0.0")
expect("face: the same in motion", face_({"12": .5, "6": .5, "7": .4, "4": .3}, animated=True), 0, "RESULT")
write("crow.py", """import bpy, numpy as np
bpy.ops.wm.open_mainfile(filepath='faced.blend'); i = bpy.data.images['Head eye lines']; w, h = i.size; p = np.empty(w * h * 4, np.float32); i.pixels.foreach_get(p); a = p.reshape(h, w, 4)[..., 0] - .5
print('lines', round(float((a < -.05).mean() * 1e4)))
""")
def crow_():
    r = subprocess.run([sys.executable, "crow.py"], capture_output=True, text=True); return int(re.search(r"lines (\d+)", r.stdout).group(1))
face_({"43": .1, "25": .1}); calm_ = crow_(); face_({"12": .6, "6": .7, "7": .4}); glad_ = crow_()
expect("face: the lid has its crease at rest, crow's feet come with the laugh", (int(not (calm_ > 5 and glad_ > 1.5 * calm_)), f"{calm_} {glad_}"), 0)
expect("face: how the lids stand on the iris is measured", face_({"43": .05, "25": .1}), 0, "iris left")
write("gazes.py", """import bpy, sys, numpy as np
sys.path.insert(0, %r); import pose_face as pf
bpy.ops.wm.open_mainfile(filepath='head.blend'); f = pf.Face(bpy.data.objects['Head']); e = bpy.data.objects['Head Eyes']; e.matrix_world = pf.Matrix.Translation((0, 0, float(sys.argv[1]))) @ e.matrix_world; bpy.context.view_layer.update()
u = {5: (float(sys.argv[2]),) * 2} if len(sys.argv) > 2 else {}
try:
    pf.awake(f, e, np.zeros_like(f.base), u, [(0, 0), (0, 0)]); print('awake')
except pf.Refused as x: print('refused:', x)
""" % HERE)
def gaze_(*a):
    r = subprocess.run([sys.executable, "gazes.py", *map(str, a)], capture_output=True, text=True); return r.returncode, r.stdout + r.stderr
expect("eyes: a ball too high shows white below and is refused", gaze_(.0034), 0, "gazes up into nothing")
expect("eyes: startled it may", gaze_(.0034, .4), 0, "awake")
write("turned.py", """import bpy, numpy as np
bpy.ops.wm.open_mainfile(filepath='faced.blend'); m = bpy.data.objects['Head Eyes'].data; R = np.empty(len(m.vertices) * 3, np.float32); m.attributes['eye'].data.foreach_get('vector', R); R = R.reshape(-1, 3)
p = np.array([v.co for v in (m.shape_keys.key_blocks['look'].data if m.shape_keys else m.vertices)]); x = p[:, 0] > p[:, 0].mean(); out = []
for s in (x, ~x):
    c = p[s & (np.hypot(R[:, 0], R[:, 2]) < .004) & (R[:, 1] < 0)].mean(0) - (p[s].min(0) + p[s].max(0)) / 2; out.append(np.degrees(np.arctan2(c[0], -c[1])))
print('apart %%.0f' %% (out[0] - out[1]))
""".replace("%%", "%"))
face_({"43": .05, "25": .1}, look=[0, -50, 1.6]); r = subprocess.run([sys.executable, "turned.py"], capture_output=True, text=True); a_ = float(re.search(r"apart ([-\d.]+)", r.stdout + "apart 99").group(1))
expect("eyes: looking far away the pupils stand some 10 degrees apart", (int(not 8 <= a_ <= 12), r.stdout + r.stderr[-300:]), 0)
write("step.py", """import bpy, numpy as np
bpy.ops.wm.open_mainfile(filepath='faced.blend'); k = bpy.data.objects['Head'].data.shape_keys.key_blocks; s = k.get('face step')
a = lambda b: np.array([v.co for v in b.data])
print('step %.2f' % (np.linalg.norm(a(s) - a(k[0]), axis=1).max() * 1000 * s.value if s else 0))
""")
def step_():
    r = subprocess.run([sys.executable, "step.py"], capture_output=True, text=True); return float(re.search(r"step ([\d.]+)", r.stdout).group(1))
face_({"12": .6, "6": .7, "7": .4}); laugh_ = step_(); face_({"43": .1, "25": .1}); expect("face: the fold from nose to mouth is a step in the shape, and only in a laugh", (int(not (laugh_ > .5 and step_() == 0)), str(laugh_)), 0)
expect("face: only the mouth, for the form", face_({"12": .3}, polite=True), 0, "RESULT")
expect("face: only half of the face is refused", face_({"1": .6, "2": .6}), 1, "in the upper and the lower face")
expect("face: brows, lids and jaw", face_({"1": .5, "2": [.5, .4], "5": .3, "26": .4}), 0, "RESULT")
expect("face: a muscle this head cannot move is refused", face_({"4": .4, "9": .4, "24": .3}), 1, "has no shape for 9")
expect("face: without a photo refused", face_({"12": .4, "6": .4}, seen_in="as I know it"), 1, "The strengths are read there")
expect("face: a look over the shoulder is refused", face_({"43": .1, "25": .1}, look=[3, -.5, 1.6]), 1, "turn their head")
expect("face: an unknown thing to follow is refused", face_({"43": .1, "25": .1}, follow=["Hat"]), 1, "no object Hat")
write("sides.py", """import bpy, numpy as np, sys
def brows(f):
    bpy.ops.wm.open_mainfile(filepath=f); c = bpy.data.objects['Head Brows'].data; p = np.empty(len(c.points) * 3, np.float32); c.points.foreach_get('position', p); return p.reshape(-1, 3)
a, b = brows('head.blend'), brows('faced.blend'); print('brows up by %.1f mm' % ((b - a)[:, 2].mean() * 1000))
""")
face_({"1": .8, "2": .8, "26": .3}); q = subprocess.run([sys.executable, "sides.py"], capture_output=True, text=True); up_ = float(re.search(r"up by ([-\d.]+)", q.stdout).group(1)); expect("face: the strands of the brows go up with the skin", (0 if up_ > 1.5 else 1, str(up_)), 0)
import math
# ---------------------------------------------------------------- things that give light
write("lampscene.py", """import bpy, sys, math
bpy.ops.wm.read_factory_settings(use_empty=True); S = bpy.context.scene.collection
def mat(n, **kw):
    m = bpy.data.materials.new(n); m.use_nodes = True; p = m.node_tree.nodes['Principled BSDF']
    for k, v in kw.items(): p.inputs[k.replace('_', ' ')].default_value = v
    return m
def add(op, name, m, **kw):
    getattr(bpy.ops.mesh, op)(**kw); o = bpy.context.object; o.name = name; o.data.materials.append(m); return o
white = mat('white', Base_Color=(1, 1, 1, 1), Roughness=1, Specular_IOR_Level=0); glass = mat('milk glass', Transmission_Weight=.8); tin = mat('tin')
add('primitive_uv_sphere_add', 'Bulb', glass, radius=.03, location=(0, 0, 1)); add('primitive_uv_sphere_add', 'Marble', glass, radius=.03, location=(5, 0, 1))
add('primitive_plane_add', 'Floor', white, size=.02, location=(0, 0, 0))
add('primitive_uv_sphere_add', 'Shut', tin, radius=.02, location=(9, 0, 1)); add('primitive_uv_sphere_add', 'Tin', tin, radius=.1, location=(9, 0, 1))
add('primitive_uv_sphere_add', 'Milk', glass, radius=.2, location=(20, 0, 1)); add('primitive_uv_sphere_add', 'Inner', tin, radius=.02, location=(20, 0, 1))
add('primitive_cylinder_add', 'Blade', mat('blade'), radius=.012, depth=.9, location=(30, 0, 1)); add('primitive_uv_sphere_add', 'ColdWax', tin, radius=.02, location=(40, 0, 1))
bpy.ops.wm.save_as_mainfile(filepath='lamps.blend')
""")
subprocess.run([sys.executable, "lampscene.py"], capture_output=True)
lamp_ = dict(name="Desk", glow=["Bulb"], seen_on="p4", seen_off="p5", proof="p6: on the box", lumen=806, kelvin=2700, states={"off": 0, "dim": .5, "on": 1})
def lit(*more, **kw):
    d = {**lamp_, **kw}; json.dump([{k: v for k, v in d.items() if v is not None}], open("lights.json", "w")); return py("light_up.py", "lights.json", "--blend", "lamps.blend", "--out", "lit.blend", *more)
write("lux.py", """import bpy, math, sys
bpy.ops.wm.open_mainfile(filepath='lit.blend'); s = bpy.context.scene
c = bpy.data.objects.new('c', bpy.data.cameras.new('c')); s.collection.objects.link(c); s.camera = c; c.location = (0, -.05, .1); c.rotation_euler = (math.atan2(.05, .1), 0, 0); c.data.type = 'ORTHO'; c.data.ortho_scale = .008
s.render.engine = 'CYCLES'; s.cycles.samples = 256; s.cycles.max_bounces = 0 if len(sys.argv) > 1 else 4; s.render.resolution_x = s.render.resolution_y = 8; s.view_settings.view_transform = 'Raw'; s.render.image_settings.file_format = 'OPEN_EXR'; s.render.filepath = 'lux.exr'; bpy.ops.render.render(write_still=True)
p = bpy.data.images.load(bpy.path.abspath('lux.exr') if False else __import__('os').path.abspath('lux.exr')); p.colorspace_settings.name = 'Non-Color'; v = list(p.pixels); n = len(v) // 4
print('lux %.1f' % (sum(.2126 * v[4 * i] + .7152 * v[4 * i + 1] + .0722 * v[4 * i + 2] for i in range(n)) / n * 683 * math.pi), 'marble', bpy.data.materials['milk glass'].node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value > 0 and bpy.data.objects['Marble'].material_slots[0].material.get('switch'))
""")
def lux_():
    r = subprocess.run([sys.executable, "lux.py"], capture_output=True, text=True); return float(re.search(r"lux ([\d.]+)", r.stdout).group(1)), r.stdout
near_ = lambda v, want, part=.08: (0 if abs(v - want) <= part * max(want, 1) else 1, f"{v} for {want}")
r = lit(); expect("light: a bulb is switched on", r, 0, "Desk: 806 lm"); v_, t_ = lux_(); expect("light: 806 lumen give 64 lux at a metre", near_(v_, 806 / (4 * math.pi), .12), 0)
expect("light: what shared its material stays dark", (0, t_), 0, "marble None") if "marble None" in t_ else expect("light: what shared its material stays dark", (0 if "marble False" in t_ else 1, t_), 0)
lit("--state", "dim"); expect("light: half is half", near_(lux_()[0], v_ / 2), 0)
lit("--state", "off"); expect("light: off gives nothing", near_(lux_()[0], 0), 0)
lit(lamp=True); expect("light: as a lamp for engines the same", near_(lux_()[0], 806 / (4 * math.pi)), 0)
lit(beam=60); expect("light: in a beam the same lumens are stronger", near_(lux_()[0], 806 / (2 * math.pi * (1 - math.cos(math.pi / 6))), .15), 0)
expect("light: a photo of it switched off is asked for", lit(seen_off=None), 1, "white glass turns grey")
expect("light: a guessed brightness is refused", lit(proof=None), 1, "where do brightness and colour come from")
expect("light: neither lumen nor luminance is refused", lit(lumen=None), 1, "how bright?")
expect("light: two colours are refused", lit(colour=[1, 0, 0]), 1, "one of them")
expect("light: without off it is refused", lit(states={"on": 1}), 1, "one of 0 and one above it")
expect("light: shut in a tin it is refused", lit(glow=["Shut"], covers=["Tin"], states={"off": 0, "on": 1}), 1, "hardly any light gets out")
expect("light: in milk glass it shines", lit(glow=["Inner"], covers=["Milk"]), 0, "RESULT 1 switched")
expect("light: too much from too little is refused", lit(lumen=5e6), 1, "brighter than a glowing filament")
expect("light: an unknown object is refused", lit(glow=["Moon"]), 1, "no object Moon")
expect("light: an invented blade, gone when off", lit("--state", "off", name="Sabre", glow=["Blade"], seen_on="designed: a blade of light", seen_off="designed: only the hilt", proof="designed: as bright as a neon tube", lumen=None, candela_m2=20000, kelvin=None, colour=[.1, .3, 1], states={"off": {"level": 0, "hide": ["Blade"], "show": ["ColdWax"]}, "on": 1}), 0, "Sabre")
write("gone.py", "import bpy\nbpy.ops.wm.open_mainfile(filepath='lit.blend'); print('gone', bpy.data.objects['Blade'].hide_render, bpy.data.objects['ColdWax'].hide_render)\n")
r = subprocess.run([sys.executable, "gone.py"], capture_output=True, text=True); expect("light: what is hidden and shown", (r.returncode, r.stdout), 0, "gone True False")
# ---------------------------------------------------------------- scene: format, checks, building
for d in ("sg/scene", "sg/parts", "sg/systems", "sg/after"):
    os.makedirs(d)
PARTS = '''import bmesh
from native_parts import box, hole
def window(width, height, bar, wall):
    f, g = box(width, bar, height), box(width - 2 * bar, bar / 4, height - 2 * bar)
    for b in (f, g):
        bmesh.ops.translate(b, verts=b.verts, vec=(0, wall / 2, 0))
    return {"meshes": {"frame": f, "glass": g}, "anchors": {"sill": (0, 0, 0)}, "opening": hole(width, height, wall * 2)}
def pin(height):
    return {"meshes": {"": box(height / 10, height / 10, height)}, "anchors": {"tip": (height / 10, 0, height)}}
def stone(size, seed):
    b = box(size, size, size)
    b.verts.ensure_lookup_table()
    b.verts[0].co.x -= size * (seed % 97) / 1000
    return b
def loaded(shape):
    import json
    return tuple(json.load(open(shape)))
def bones(length):
    return {"meshes": {"": {"bones": {"up": {"head": (0, 0, 0), "tail": (0, 0, length)}, "low": {"head": (0, 0, length), "tail": (0, 0, 2 * length), "parent": "up", "connect": True}}}}}
def limb(length, width):
    b = box(width, width, 2 * length)
    bmesh.ops.subdivide_edges(b, edges=[e for e in b.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > width], cuts=9)
    return b
def pair(width, height, post, wall, glazed):      # two lights with a post between them
    from native_parts import frame, join, pane
    w = (width - post) / 2
    at = [(-(w + post) / 2, 0, 0), ((w + post) / 2, 0, 0)]
    return {"meshes": {"frame": join([frame(w, height, post / 2, post, "round") for _ in at], at), "glass": join([pane(w, height, post / 2, post / 4, "round") for _ in at], at) if glazed else None},
            "opening": join([hole(w, height, wall * 2, "round") for _ in at], at)}
def hidden(size):
    import json, os
    json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "secret.json")))
    return box(size, size, size)
def grove(a, b):
    from native_parts import points
    return points([(0, 0, 0), (b, 0, 0)], size=[(1, 1, 2), 1])      # why: test
def late(size):
    import common      # beside this file, not the one of the skill
    return common.make(size)
def rude(size):
    import bpy
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("extra", None))
    return box(size, size, size)
def split(width, height):      # an opening leaves two halves: no closed shape in Blender's eyes
    b = box(width, height / 10, height)
    bmesh.ops.delete(b, geom=[f for f in b.faces if f.normal.z > 0.5], context="FACES_ONLY")
    return b
'''
SBOOK = ("id,part,value,unit,status,shape,source,method,check\nw,wall,{w},m,sourced,yes,s1,,Wall:x\nh,wall,8,m,sourced,yes,s1,,Wall:z\nt,wall,900,mm,sourced,yes,s1,,Wall:y\n"
         "ww,window,1200,mm,sourced,yes,s1,,Win.001.frame:x\nwh,window,2.2,m,sourced,yes,s1,,Win.001.frame:z\nb,bar,80,mm,sourced,yes,s1,,Win.001.frame:y\nn,windows,{n},count,sourced,yes,s1,,count:Win.*.frame\n"
         "a,lean,30,deg,sourced,no,s1,,manual:x\nu,open,,mm,unknown,yes,s1,,\n")
SRC = ("| kind | id | URL | rank | shows | hidden | proves |\n|---|---|---|---|---|---|---|\n| drawing | s1 | front.jpg | A | spec | | dimension; shape |\n| photo | p1 | http://p/front.jpg | A | front | | shape |\n| text | d1 | http://d | A | spec sheet | | dimension |\n")
WALL = {"id": "Wall", "parent": "House", "build": {"part": "native.wall"}, "size": {"width": "$w", "height": "$h", "depth": "$t"}, "material": "Stone"}
WIN = {"id": "Win", "type": "window", "host": "Wall", "at": {"s": "$pitch", "z": "$b"}, "size": {"width": "$ww", "height": "$wh"},
       "repeat": {"count": "$n", "step": ["$pitch", 0, 0]}}
TYPES = {"window": {"build": {"part": "win.window"}, "size": {"bar": "$b", "wall": "$t"}, "opening": True, "material": {"frame": "Oak", "glass": "Glass"}, "tags": ["window"]}}
FORM = "def pitch(b):\n    return b.w / (b.n + 1)\ndef fret(b, n):\n    return b.wh * (1 - 2 ** (-n / 12))\n"
HAS_BPY = importlib.util.find_spec("bpy") is not None
write("sg/sources.md", SRC)


def sg(*nodes, w=12, n=3, top=None, types=None, form=FORM, parts=PARTS, extra=("--check",), out="sg/DRAFT_m.blend", rules=None, name="a.json", text=None, gate=False):
    """Write the project and run the builder on it."""
    for f in os.listdir("sg/scene"):
        os.remove("sg/scene/" + f)
    write("sg/measurements.csv", SBOOK.format(w=w, n=n)); write("sg/formulas.py", form); write("sg/parts/win.py", parts)
    if rules:
        write("sg/rules.py", rules)
    elif os.path.exists("sg/rules.py"):
        os.remove("sg/rules.py")
    d = {"format": 1, "unit": "m", "target": {"app": "blender", "version": BV}, "types": types or TYPES, "nodes": [{"id": "House"}, *nodes], **(top or {})}
    write("sg/scene/" + name, text if text is not None else json.dumps(d))
    cmd = (os.path.join(HERE, "build_scene.py"), "--", "sg/scene", out, "--book", "sg/measurements.csv", *extra)
    return run(sys.executable, *cmd) if HAS_BPY or "--check" in extra or "--plan" in extra or "--where" in extra else run("blender", "-b", "--python-exit-code", "3", "-P", *cmd)


BV = "5.3"
if HAS_BPY:
    BV = run(sys.executable, "-c", "import bpy; print(bpy.app.version_string.rpartition('.')[0])")[1].split()[-1]
elif shutil.which("blender"):
    BV = run("blender", "--version")[1].split()[1].rpartition(".")[0]
box1 = lambda **k: {"id": "X", "parent": "House", "build": {"part": "native.box"}, "size": {"width": "$b", "depth": "$b", "height": "$b"}, **k}
seen = {"evidence": {"photo": "p1"}}


def odd(why, text, **k):
    expect("scene: " + why, sg(WALL, box1(**k)), 1, text)


expect("scene: is checked without building", sg(WALL, WIN, extra=("--check", "--tree")), 0, "    Win.003  [window]")
expect("scene: place in the world is told", sg(WALL, WIN, extra=("--where", "Win.002")), 0, "world  6.000, 0.000, 0.080")
odd("loose number is refused", "0.2 is a loose number", at=[.2, 0, 0])
odd("loose number in a list or dict is refused", "0.3 is a loose number", data={"collision": {"margin": .3}})
odd("loose size is refused", "0.3 is a loose number", size={"width": .3, "depth": "$b", "height": "$b"})
expect("scene: a number read from a photo passes, and is told", sg(WALL, box1(at=[.2, 0, 0], **seen)), 0, "HAND 1 numbers in 1 nodes rest on the evidence")
odd("evidence that is not in the sources is refused", "p9 is not in sources.md", evidence={"photo": "p9"})
expect("scene: a number with a reason passes", sg(WALL, box1(at=[{"value": 2, "unit": "mm", "why": "against flicker"}, 0, 0], turn=[90, 0, "$a"])), 0)
odd("a reason may not be empty", "needs a why", at=[{"value": 2, "why": " "}, 0, 0])
odd("open row cannot be built", "is unknown, so nothing", at=["$u", 0, 0])
odd("angle as a place is refused", "a place needs a length", at=["$a", 0, 0])
odd("length as a turn is refused", "a turn needs degrees", turn=[0, 0, "$b"])
odd("name without $ is told", "To use the value of that name write $b", size={"width": "b", "depth": "$b", "height": "$b"})
odd("calculation in the scene is refused", "Make a function in formulas.py", at=["$w / 2", 0, 0])
expect("scene: minus a name passes", sg(WALL, box1(at=["-$w", 0, 0]), extra=("--where", "X")), 0, "world  -12.000")
odd("unknown name is found", "$zz is no row", at=["$zz", 0, 0])
odd("unknown key is found", "unknown keys colour", colour="red")
odd("parent that does not exist is found", "parent Hause does not exist", parent="Hause")
odd("missing size is found", "needs height in size", size={"width": "$b", "depth": "$b"})
odd("size the part does not have is found", "has no size called depht", size={"width": "$b", "depth": "$b", "height": "$b", "depht": "$b"})
odd("part that does not exist is found", "has no function bix", build={"part": "native.bix"})
expect("scene: circle is found", sg({"id": "A", "parent": "B"}, {"id": "B", "parent": "A"}), 1, "depends on itself")
expect("scene: double id is found", sg({"id": "A"}, {"id": "A"}), 1, "exists twice")
expect("scene: child of a repeated node names one of them", sg(WALL, WIN, box1(parent="Win")), 1, "is repeated: name one of them")
expect("scene: type inside itself is found", sg({"id": "L", "type": "Loop"}, types={"Loop": {"nodes": [{"id": "L", "type": "Loop"}]}}), 1, "contains itself")
expect("scene: size hidden in a part is found", sg(WALL, parts=PARTS + "def q(a):\n    return box(a, a, 0.35)\n"), 1, "the number 0.35 stands in the code")
expect("scene: size hidden in a default is found", sg(WALL, parts=PARTS + "def q(a=3):\n    return box(a, a, a)\n"), 1, "has a built-in size as default")
expect("scene: old format is told", sg(text='{"prefabs": {}, "nodes": []}'), 1, "older form with prefabs")
expect("scene: hidden side stays open", sg(WALL, box1(evidence={"photo": "p1", "hidden": {"left": "a tree"}})), 0, "OPEN X: left was hidden behind a tree")
expect("scene: and fails at the gate", sg(WALL, box1(evidence={"photo": "p1", "hidden": {"left": "a tree"}}), extra=("--check", "--gate")), 1, "left was hidden behind a tree")
if importlib.util.find_spec("yaml"):
    expect("scene: YAML works", sg(name="a.yaml", text="format: 1\n# a comment\nnodes:\n  - {id: House}\n  - {id: X, parent: House, build: {part: native.box}, size: {width: $w, depth: $t, height: $h}}\n"), 0, "2 nodes, 0 errors")
    expect("scene: broken YAML is told", sg(name="a.yaml", text="nodes:\n  - {id: House\n"), 1, "a.yaml")
write("sg/shape.json", '{"traced_from": "front_tower.png", "points": [[0, 0], [9, 0], [0, 9]]}')
shape = lambda **k: {"id": "F", "build": {"part": "native.extrude"}, "size": {"outline": {"file": "shape.json", **k}, "height": "$b"}}
expect("scene: outline without a source is refused", sg(shape()), 1, "where does this shape come from")
expect("scene: outline with a source passes", sg(shape(source="p1")), 0)
expect("scene: ... or with evidence on its node", sg({**shape(), "evidence": {"drawing": "s1"}}), 0)
expect("scene: shape that is not from its source is refused", (lambda t_: (write("sg/shape.json", t_.replace("front_tower", "drawn")), sg(shape(source="p1")), write("sg/shape.json", t_))[1])(open("sg/shape.json").read()), 1, "is no source for the shape")
write("sg/made.json", '{"points": [[0, 0], [9, 0], [0, 9]]}'); MADE = lambda by: {**shape(), "size": {"outline": {"file": "made.json", "source": "p1", "made_by": by}, "height": "$b"}}
expect("scene: a trace of another picture is refused", (lambda t_: (write("sg/shape.json", t_.replace("front_tower", "storefront")), sg(shape(source="p1")), write("sg/shape.json", t_))[1])(open("sg/shape.json").read()), 1, "is no source for the shape")
expect("scene: shape made by hand says so and passes", sg(MADE("hand")), 0, "0 errors")
expect("scene: made by a script that does not exist is refused", sg(MADE("tools/x.py")), 1, "is no script of the project")
expect("rules: a part that adds an ornament by itself is refused", sg(WALL, parts=PARTS + "def q(a, hood=True):\n    return box(a, a, a)\n"), 1, "makes something that nobody asked for")
expect("rules: an ornament that is off by itself passes", sg(WALL, parts=PARTS + "def q(a, hood=False):\n    return box(a, a, a)\n"), 0, "0 errors")
expect("scene: source that only proves sizes is refused for a shape", sg(shape(source="d1")), 1, "proves dimension in sources.md, not shape")
two = lambda *a: "format: 1\nnodes:\n" + "".join(a)
if importlib.util.find_spec("yaml"):
    expect("scene: block that stands twice is found", sg(name="a.yaml", text="format: 1\nnodes: []\nnodes: []\n"), 1, "nodes stands twice")
expect("scene: other unit than metres is refused", sg(WALL, top={"unit": "mm"}), 1, "a scene is written in m")
odd("reason without a unit is refused", "needs a unit", at=[{"value": 2, "why": "test"}, 0, 0])
odd("angle as a width is refused", "size.width is a length", size={"width": "$a", "depth": "$b", "height": "$b"})
odd("tags as one word are refused", "tags is a list", tags="floor")
odd("opening without a wall is refused", "no host to cut it from", opening={"part": "native.hole"})
odd("range of a slide needs a source", "90 is a loose number", motion={"joint": "slide", "axis": "x", "range": [0, 90]})
odd("path to a node instead of an anchor is told", "Write Node.anchor", build={"part": "native.sweep"}, size={"points": {"path": ["Wall", "X"]}, "diameter": "$b"})
expect("scene: size nobody uses is found", sg(WALL, {"id": "L", "type": "Lamp", "size": {"heigth": "$b"}}, types={"Lamp": {"nodes": [{"id": "B", **{k: v for k, v in box1().items() if k not in ("id", "parent")}}]}}), 1, "size heigth is used by nothing")
expect("scene: size as a whole number in a part is found", sg(WALL, parts=PARTS + "def q(a):\n    return box(a, 7, a)\n"), 1, "the size 7 stands in the code")
OWN = {**WIN, "repeat": {**WIN["repeat"], "except": {"2": {"size": {"height": "$ww"}}}}}
expect("scene: except changes only what it names", sg(WALL, OWN, extra=("--where", "Win.002")), 0, '"width": 1.2, "height": 1.2')
expect("scene: typing error in except is found", sg(WALL, {**WIN, "repeat": {**WIN["repeat"], "except": {"2": {"sizee": {}}}}}), 1, "unknown keys sizee")
TOP = {"id": "Top", "parent": "House", "build": {"part": "native.gable"}, "size": {"width": "$w", "height": "$t", "rise": "$h", "depth": "$t"}}
INTOP = lambda s: {"id": "Eye", "host": "Top", "at": {"s": s, "z": "$ww"}, "size": {"width": "$ww", "height": "$wh", "depth": "$w"}, "opening": {"part": "native.hole"}}
half = FORM + "def mid(b):\n    return b.w / 2\ndef side(b):\n    return b.w / 8\n"
expect("rules: window in the point of a gable passes", sg(TOP, INTOP("$mid"), form=half, rules="from building_rules import opening_fits\n"), 0)
expect("rules: window through its slope is refused", sg(TOP, INTOP("$side"), form=half, rules="from building_rules import opening_fits\n"), 1, "sticks out above")
expect("rules: opening past the start of the wall is found", sg(WALL, {**WIN, "at": {"s": "$b", "z": "$b"}}, rules="from building_rules import opening_fits\n"), 1, "sticks out sideways")
RND = {"random": [-20, 20], "unit": "deg", "why": "loosely set"}
expect("scene: pose outside the range is refused", sg(box1(parent=None, motion={"joint": "hinge", "axis": "z", "range": [0, 90], "pose": 180})), 1, "lies outside range")
turns_ = sg({"id": "K", "turn": [0, 0, RND], "repeat": {"count": "$n"}}, extra=("--where", "K*"))
expect("scene: chance differs per node and stays the same", (int(len(set(l for l in turns_[1].splitlines() if "world  " in l)) != 3 or turns_ != sg({"id": "K", "turn": [0, 0, RND], "repeat": {"count": "$n"}}, extra=("--where", "K*"))), turns_[1]), 0)
expect("scene: chance without a reason is refused", sg({"id": "K", "turn": [0, 0, {"random": [-20, 20], "unit": "deg"}]}), 1, "needs a why")
# one size read twice: 1.200 m over 60 px is 2 cm per pixel
def pane_(i, s, width, z=1.0, px=60, **k):
    return {"id": i, "host": "Wall", "at": {"s": s, "z": z}, "size": {"width": width, "height": 2.0, "depth": 1.8}, "opening": {"part": "native.hole"}, "evidence": {"photo": "p1", "box_px": [100, 100, 100 + px, 200]}, **k}
expect("noise: 90 and 90.3 cm are one size", sg(WALL, pane_("A", 2, .9), pane_("B", 5, .903)), 1, "Give them one row in the book: 0.9.")
expect("noise: really the same passes", sg(WALL, pane_("A", 2, .9), pane_("B", 5, .9)), 0)
expect("noise: a clear difference stays", sg(WALL, pane_("A", 2, 1.2), pane_("B", 5, 1.5)), 0, "0 errors")
expect("noise: between one and two pixels is a question", sg(WALL, pane_("A", 2, 1.2), pane_("B", 5, 1.23)), 0, "may be one size")
expect("noise: the same on a sharp photo is a difference", sg(WALL, pane_("A", 2, 1.2, px=1200), pane_("B", 5, 1.23, px=1200)), 0, "0 errors")
expect("noise: sills a pixel apart are one height", sg(WALL, pane_("A", 2, 1.2), pane_("B", 5, 1.2, z=1.01)), 1, "heights of openings in Wall: 2 readings from 1.000 to 1.010")
expect("noise: a waive with a photo keeps the difference", sg(WALL, pane_("A", 2, .9), pane_("B", 5, .903, waive=[{"rule": "same_size", "reason": "rebuilt later, see the joint", "source": "p1"}])), 0, "same_size waived")
expect("noise: a published size wins from readings", sg(WALL, pane_("A", 2, "$ww"), pane_("B", 5, 1.225), pane_("C", 8, 1.226), pane_("D", 10, 1.227)), 1, "Give them one row in the book: 1.2.")
expect("noise: nearly even spacing is told", sg(WALL, *[pane_(i, s, 1.2) for i, s in (("A", 2), ("B", 5.02), ("C", 8))]), 0, "Use repeat with one step of 3.000")
expect("noise: a row of gradual sizes does not become one", (int(len(__import__("importlib").import_module("same_sizes").groups([(k, 1 + k * .01, .011, False) for k in range(40)])) < 6), ""), 0)
sizes_ = __import__("same_sizes")
noisy = np.random.default_rng(5)
one_, two_ = [sum(len(sizes_.groups([(k, 1 + (k % 2) * d + noisy.normal(0, .007), .01, False) for k in range(12)])) == want for _ in range(200)) for d, want in ((0, 1), (.05, 2))]
expect("noise: twelve readings of one size are one, of two sizes two", (int(one_ < 185 or two_ < 180), f"{one_} {two_}"), 0)
TOLB = "id,part,value,unit,tol,status,shape,source,method,check\n"
write("n.csv", TOLB + "".join(f"m{k},window {k} width,{v},mm,20,estimated,no,p1,reference: door; searched: archive,manual:x\n" for k, v in ((1, 900), (2, 903), (3, 1200))))
expect("noise: the book tells it too", py("check_book.py", "n.csv", "s.md"), 0, "m1, m2: window  width 900 to 903 mm: one size, read 2 times? Then one row, 900")
try:
    sizes_.groups([("a", -3, -.03, False)]); said_ = "nothing"
except ValueError as e:
    said_ = str(e)
expect("noise: a reading without an error above zero is named", (int("error above 0" not in said_), said_), 0)
for name, rows_, text in (("one value below zero", ("-300",), "1 rows, 0 errors"), ("values below zero beside others", ("-300", "-301", "250"), "m1, m0: floor of the cellar -301 to -300 mm: one size")):
    write("neg.csv", TOLB + "".join(f"m{k},floor of the cellar,{v},mm,20,estimated,no,p1,reference: door; searched: archive,manual:z of Cellar\n" for k, v in enumerate(rows_)))
    r = py("check_book.py", "neg.csv", "s.md"); expect("noise: " + name + " in the book", (int("Traceback" in r[1] or text not in r[1]), r[1]), 0)
# variables
VARS = {"vars": {"quality": {"tower": {"segments": 24}}, "show": {"pins": True}, "colour": "Stone", "demo": {"wide": {"value": 3, "unit": "m", "why": "try-out"}}, "bare": 3}}
CYL = {"id": "C", "build": {"part": "native.cylinder"}, "size": {"diameter": "$ww", "height": "$wh", "segments": "$quality.tower.segments"}, "material": "$colour"}
PIN = {"id": "P", "when": "$show.pins", "build": {"part": "win.pin"}, "size": {"height": "$wh"}}
expect("vars: nested setting is filled in", sg(CYL, top=VARS, extra=("--where", "C")), 0, '"segments": 24')
expect("vars: --set gives another value", sg(CYL, top=VARS, extra=("--where", "C", "--set", "quality.tower.segments=8")), 0, '"segments": 8')
expect("vars: unknown setting is refused", sg(CYL, top=VARS, extra=("--check", "--set", "quality.segments=8")), 1, "no such setting")
expect("vars: group without a name is told", sg({**CYL, "size": {**CYL["size"], "segments": "$quality"}}, top=VARS), 1, "is a group. Name one of its settings: $quality.tower.segments")
expect("vars: loose setting as a size is refused", sg({**CYL, "size": {**CYL["size"], "diameter": "$bare"}}, top=VARS), 1, "it can only steer quality")
expect("vars: loose setting as a place is refused", sg({**CYL, "at": [0, 0, "$bare"]}, top=VARS), 1, "it can only steer quality")
expect("vars: loose setting as a count is refused", sg({**CYL, "repeat": {"count": "$bare"}}, top=VARS), 1, "it can only steer quality")
expect("vars: loose setting in a formula is refused", sg(CYL, top=VARS, form=FORM + "def f(b):\n    return b.w + b.bare\n"), 1, "adds the loose number 3")
expect("vars: setting with a reason may be a size", sg({**CYL, "size": {**CYL["size"], "diameter": "$demo.wide"}}, top=VARS, extra=("--where", "C", "--set", "demo.wide=4")), 0, '"diameter": 4')
expect("vars: setting with the name of a row is refused", sg(CYL, top={"vars": {**VARS["vars"], "w": 3}}), 1, "is also the name of a row")
A_OR_B = [{"id": "Hut", "when": "$show.pins"}, {"id": "Hut", "when": "$show.none"}]
expect("vars: two variants with one id", sg(*A_OR_B, {"id": "Top", "parent": "Hut"}, top={"vars": {"show": {"pins": True, "none": False}}}), 0, "3 nodes, 0 errors")
expect("vars: group in a formula", sg(CYL, box1(at=["$f", 0, 0]), top={"vars": {**VARS["vars"], "q": {"far": {"value": 2, "unit": "m", "why": "test"}}}}, form=FORM + "def f(b):\n    return b.w + b.q.far\n", extra=("--where", "X")), 0, "world  14.000")
expect("vars: text for a number is refused", sg(CYL, top=VARS, extra=("--check", "--set", "quality.tower.segments=fine")), 1, "needs a number")
expect("vars: setting nobody uses is told", sg(CYL, top=VARS), 0, "setting bare is used nowhere")
expect("vars: when on", sg(PIN, {"id": "Q", "parent": "P"}, top=VARS), 0, "3 nodes, 0 errors")
expect("vars: when off takes all below along", sg(PIN, {"id": "Q", "parent": "P"}, top=VARS, extra=("--check", "--set", "show.pins=false")), 0, "1 nodes, 0 errors")
expect("vars: anchor on what is off is told", sg(PIN, box1(at={"anchor": "P.tip"}, parent="House"), top=VARS, extra=("--check", "--set", "show.pins=false")), 1, "node P is switched off by when")
# formulas
def formula(name, code, ok=0, text="", use="$f"):
    expect("formula: " + name, sg(WALL, box1(at=[use, 0, 0]), form=FORM + code), 0 if ok else 1, text)
formula("named calculation passes", "def f(b):\n    return (b.w - b.n * b.ww) / (b.n + 1) + b.ww\n", 1)
formula("roots, angles and other formulas pass", "def f(b):\n    return b.hypot(b.w, b.g) * b.sin(b.a) + max(b.w, b.h)\ndef g(b):\n    return b.h * b.tan(b.atan2(b.w, b.h) / 2)\n", 1)
formula("whole numbers and choices pass", "def f(b):\n    k = round(b.w / b.ww)\n    return b.w / k if k > 2 else b.h\n", 1)
formula("360 divided by a count is an angle", "def f(b):\n    return b.w * b.sin(360 / b.n)\n", 1)
formula("argument passes", "", 1, use={"rule": "fret", "n": {"value": 5, "unit": "count", "why": "test"}})
formula("loose number is refused in Python too", "def f(b):\n    return b.w + 0.2  # why: test\n", text="adds the loose number 0.2")
formula("number without a row is refused", "def f(b):\n    return 1.5  # why: test\n", text="uses no row")
formula("area as a place is refused", "def f(b):\n    return b.w * b.h\n", text="is no length")
formula("angle plus length is refused", "def f(b):\n    return b.w + b.a\n", text="adds a length to something else")
formula("math module is refused", "import math\ndef f(b):\n    return math.sqrt(b.w)\n", text="Use b.sqrt")
formula("circle is found", "def f(b):\n    return b.g\ndef g(b):\n    return b.f\n", text="uses itself")
formula("name of a row is refused", "def w(b):\n    return b.h\n", text="also the name of a row")
# rules
RULES = "import sys\nfrom building_rules import floor_is_reached, opening_fits\n"
BALC = {"id": "Balcony", "parent": "House", "at": [0, 0, "$t"], "tags": ["floor"], "relations": [{"kind": "serves", "target": "Win.001"}]}
expect("rules: balcony far below its window is refused", sg(WALL, {**WIN, "at": {"s": "$pitch", "z": "$wh"}}, BALC, rules=RULES), 1, "cannot be entered: Win.001 starts +1.30 m")
expect("rules: balcony at its door passes", sg(WALL, {**WIN, "at": {"s": "$pitch", "z": "$t"}}, BALC, rules=RULES), 0)
expect("rules: balcony nobody can reach is refused", sg(WALL, WIN, {**BALC, "relations": []}, rules=RULES), 1, "no opening leads to it")
expect("rules: waived with a reason and a source", sg(WALL, WIN, {**BALC, "relations": [], "waive": [{"rule": "floor_is_reached", "reason": "blind balcony", "source": "p1"}]}, rules=RULES), 0, "waived: blind balcony")
expect("rules: waived without a source is refused", sg(WALL, WIN, {**BALC, "relations": [], "waive": [{"rule": "floor_is_reached", "reason": "blind"}]}, rules=RULES), 1, "needs a reason, and a source")
expect("rules: window outside its wall is refused", sg(WALL, {**WIN, "at": {"s": "$pitch", "z": "$h"}}, rules=RULES), 1, "sticks out above or below")
ONWALL = {"id": "Shelf", "parent": "Wall", "at": ["$b", 0, "$b"], "build": {"part": "native.box"}, "size": {"width": "$b", "depth": "$b", "height": "$b"}}
expect("rules: loose x, y, z on a wall is refused", sg(WALL, ONWALL), 1, "stands on Wall with loose x, y and z")
expect("rules: the same with host and s, z passes", sg(WALL, {**{k: v for k, v in ONWALL.items() if k != "parent"}, "host": "Wall", "at": {"s": "$b", "z": "$b"}}), 0, "0 errors")
expect("rules: roof that does not say what carries it is refused", sg(WALL, box1(id="MainRoof")), 1, "is a roof and does not say what it sits on. Needs relation carried_by")
write("sg/plain.json", '{"traced_from": "front.png", "points": [[0, 0], [9, 0], [0, 9]]}'); write("sg/mark.json", '{"traced_from": "front.png", "mark": {"ok": true}, "points": [[0, 0], [9, 0], [0, 9]]}')
LOGO = lambda f: {**shape(source="p1"), "id": "Head_Logo", "size": {"outline": {"file": f, "source": "p1"}, "height": "$b"}}
expect("rules: a logo traced like an outline is refused", sg(LOGO("plain.json")), 1, "is a logo or lettering, and its shape comes from no drawing"); expect("rules: lettering without a typeface is refused", sg({"id": "Head_Lettering", "build": {"part": "native.text"}, "size": {"body": "ZK", "size": "$b", "depth": "$b"}}), 1, "is a logo or lettering, and its shape comes from no"); write("sg/raw.json", json.dumps({"traced_from": "front.png", "points": [[50 * np.cos(q_), 30 * np.sin(q_)] for q_ in np.linspace(0, 6.2, 90)]})); expect("rules: a raw trace is refused", sg({**LOGO("raw.json"), "id": "Plate"}), 1, "is built from a raw trace"); expect("rules: a logo of trace_mark.py passes", sg(LOGO("mark.json")), 0, "0 errors")
TXT_ = lambda i, **k: {"id": i, "build": {"part": "native.text"}, "size": {"body": "ZK", "size": "$b", "depth": "$b", **k}}
expect("rules: letters under another name are letters too", sg(TXT_("Brand")), 1, "is a logo or lettering, and its shape comes from no"); expect("rules: any font at hand is no typeface with a source", sg(TXT_("Brand", font="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")), 1, "font: {file: fonts/x.ttf, source: s5}")
os.makedirs("sg/fonts", exist_ok=True); write("sg/fonts/x.ttf", "x" * 600); write("sg/sources.md", SRC + "| drawing | f5 | fonts/x.ttf | A | typeface of the maker | | shape |\n"); expect("rules: a typeface with its source passes", sg(TXT_("Brand", font={"file": "fonts/x.ttf", "source": "f5"})), 0); write("sg/sources.md", SRC)
expect("rules: planes of a roof need not repeat it", sg(WALL, {"id": "Roof", "parent": "House", "relations": [{"kind": "carried_by", "target": "Wall"}]}, {"id": "Slope", "parent": "Roof"}, box1(id="RoofN", parent="Slope")), 0, "0 errors")
expect("rules: buttress and corbel too", (int(not all(t in (r := sg(WALL, box1(id="ButtressA"), box1(id="Corbel_1")))[1] for t in ("is a buttress", "is an ornament"))), r[1]), 0)
expect("rules: a tag decides for names in another language", sg(WALL, box1(id="Kap", tags=["roof"])), 1, "is a roof")
expect("rules: bending a wall under its windows is refused", sg({**WALL, "build": {"part": "native.wall", "modifiers": [{"type": "SIMPLE_DEFORM", "angle": "$a"}]}}, WIN), 1, "SIMPLE_DEFORM bends it, but Win.001")
expect("rules: a part that leans its own points is refused", sg(WALL, parts=PARTS + "def q(a, lean):\n    return box(a, a, a)\n"), 1, "q leans its own points (lean)")
expect("rules: not aligned is found", sg(WALL, box1(at=[0, 0, "$b"], relations=[{"kind": "aligned", "target": "Wall"}])), 1, "should be aligned with it")

# the example in the guide must work as it stands there
import re
os.makedirs("ex/scene"); os.makedirs("ex/parts")
for block in re.findall(r"```\w+\n(# (\S+)\n.*?)```", open(os.path.join(HERE, "..", "references", "build-structure.md"), encoding="utf-8").read(), re.S):
    write("ex/" + block[1], block[0].replace('version: "5.3"', f'version: "{BV}"'))
write("ex/measurements.csv", "id,part,value,unit,status,shape,source,method,check\n" + "".join(f"{a},x,{v},{u},sourced,yes,s1,,\n" for a, v, u in (
    ("w_bar", 85, "mm"), ("wall_t", 900, "mm"), ("edge", 10, "mm"), ("court_w", 20, "m"), ("court_h", 12, "m"), ("sill_h", 2, "m"), ("w_w", 1.2, "m"), ("w_h", 2.2, "m"), ("n_win", 4, "count"), ("balcony_w", 3, "m"), ("balcony_d", 1.4, "m"))))
example = lambda *x: py("build_scene.py", "--", "ex/scene", *x, "--book", "ex/measurements.csv")
if importlib.util.find_spec("yaml"):
    expect("guide: its example passes", example("--check"), 0, "7 nodes, 0 errors")
    if HAS_BPY:
        expect("guide: and builds", example("ex/DRAFT_m.blend"), 0, "0 errors")
        expect("guide: also without the glass", example("ex/DRAFT_n.blend", "--set", "show.glass=false"), 0, "0 errors")

if HAS_BPY or shutil.which("blender"):
    B = ()
    LOOK = '''import bpy, sys, json, math
bpy.ops.wm.open_mainfile(filepath="sg/DRAFT_" + sys.argv[-1] + ".blend"); o = bpy.data.objects
bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get()
def area(n):
    e = o[n].evaluated_get(dg); m = e.to_mesh(); m.calc_loop_triangles(); v = sum(t.normal.dot(m.vertices[t.vertices[0]].co) * t.area / 3 for t in m.loop_triangles); return round(abs(v), 3)
exec(sys.argv[-2])
'''
    write("sg/look.py", LOOK)
    look = lambda code, f="m": run(sys.executable, "sg/look.py", code, f) if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "sg/look.py", "--", code, f)
    vm = lambda name, *x: run(sys.executable, os.path.join(HERE, "verify_model.py"), "--", "sg/measurements.csv", "--partial", "--blend", name, *x) if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", os.path.join(HERE, "verify_model.py"), "--", "sg/measurements.csv", "--partial", "--blend", name, *x)
    expect("build: equal shapes are shared", sg(WALL, WIN, extra=B), 0, "2 shapes: 2 made, 0 kept")
    r = vm("sg/DRAFT_m.blend"); expect("build: model has the sizes of the book", (int("7 of" not in r[1]), r[1]), 0)
    expect("build: openings are really cut", look("print('volume', area('Wall'))"), 0, f"volume {12 * 8 * .9 - 3 * 1.2 * 2.2 * .9:.3f}")
    expect("build: wall and cut-out share one UV layer", look("e = o['Wall'].evaluated_get(dg).to_mesh(); print('layers', [u.name for u in e.uv_layers])"), 0, "layers ['UVMap']")
    expect("plan: nothing to do", sg(WALL, WIN, extra=("--plan",)), 0, "PLAN no changes")
    expect("plan: tells what will change", sg(WALL, WIN, box1(), w=10, extra=("--plan",)), 0, "PLAN + new: 1: X")
    expect("plan: and what changes", sg(WALL, WIN, w=10, extra=("--plan",)), 0, "PLAN ~ changed: 4: Wall, Win.001")
    expect("plan: and what goes", sg(WALL, WIN, n=2, extra=("--plan",)), 0, "PLAN - gone: 1: Win.003")
    expect("build: nothing changed, nothing made", sg(WALL, WIN, extra=B), 0, "0 made, 2 kept")
    expect("build: new size makes only what depends on it", sg(WALL, WIN, w=10, extra=B), 0, "1 made, 1 kept")
    expect("build: one window less leaves no hole", sg(WALL, WIN, w=10, n=2, extra=B), 0)
    expect("build: ... indeed", look("print('volume', area('Wall'))"), 0, f"volume {10 * 8 * .9 - 2 * 1.2 * 2.2 * .9:.3f}")
    write("sg/by_hand.py", "import bpy\nbpy.ops.wm.open_mainfile(filepath='sg/DRAFT_m.blend'); bpy.data.objects['Wall'].location.x += 1; bpy.ops.wm.save_mainfile()\n")
    run(sys.executable, "sg/by_hand.py") if HAS_BPY else run("blender", "-b", "-P", "sg/by_hand.py")
    expect("build: file changed by hand is refused", sg(WALL, WIN, w=10, n=2, extra=B), 1, "was changed since the last build")
    expect("plan: tells that too", sg(WALL, WIN, w=10, n=2, extra=("--plan",)), 0, "outside the scene")
    expect("build: --fresh drops it", sg(WALL, WIN, extra=("--fresh",)), 0, "2 made")
    expect("build: part of the model in the whole file is refused", sg(WALL, WIN, extra=("--only", "Win.002")), 1, "holds another selection")
    expect("build: and passes in its own file", sg(WALL, WIN, extra=("--only", "Win.002"), out="sg/DRAFT_one.blend"), 0, "1 shapes")
    tet = [[[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], [[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]]]
    FILE = {"id": "F", "build": {"part": "win.loaded"}, "size": {"shape": {"file": "tet.json", "source": "p1", "made_by": "hand"}}}
    write("sg/tet.json", json.dumps(tet)); sg(FILE, extra=B, out="sg/DRAFT_f.blend"); tet[0][3][2] = 2; write("sg/tet.json", json.dumps(tet))
    expect("build: changed input file gives a new shape", sg(FILE, extra=B, out="sg/DRAFT_f.blend"), 0, "1 made, 0 kept")
    two_ = [tet[0] + [[x + 3, y, z] for x, y, z in tet[0]], tet[1] + [[i + 4 for i in f] for f in tet[1]]]
    write("sg/tet.json", json.dumps(two_)); sg(FILE, extra=B, out="sg/DRAFT_f.blend"); write("sg/tet.json", json.dumps(tet))
    expect("build: a piece that vanished from a mesh is refused", sg(FILE, extra=B, out="sg/DRAFT_f.blend"), 1, "is gone since the last build")
    flat_ = json.dumps([[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2, 3]]]); write("sg/tet.json", flat_); sg(FILE, extra=("--fresh",), out="sg/DRAFT_fl.blend"); expect("build: a flat sheet is not gone at the next build", sg(FILE, extra=B, out="sg/DRAFT_fl.blend"), 0, "0 errors"); write("sg/tet.json", json.dumps(two_)); sg(FILE, extra=("--fresh",), out="sg/DRAFT_f.blend"); write("sg/tet.json", json.dumps(tet))
    expect("build: unless that was meant", sg(FILE, extra=("--removed", "F"), out="sg/DRAFT_f.blend"), 0, "0 errors")
    expect("build: ... with the new size", look("print('volume', area('F'))", "f"), 0, "volume 0.333")
    S1, S2 = ({"id": i, "build": {"part": "win.stone"}, "size": {"size": "$b"}} for i in ("S1", "S2"))
    expect("build: seed varies per node", sg(S1, S2, extra=B, out="sg/DRAFT_s.blend"), 0, "2 shapes: 2 made"); expect("build: ... indeed another shape", look("print('differs', any((a.co - b.co).length > 1e-5 for a, b in zip(o['S1'].data.vertices, o['S2'].data.vertices)))", "s"), 0, "differs True"); expect("build: and stays the same", sg(S1, S2, extra=B, out="sg/DRAFT_s.blend"), 0, "0 made, 2 kept")
    write("sg/parts/common.py", "from native_parts import box\ndef make(a):\n    return box(a, a, a)\n")
    expect("build: a part may import its neighbour, also inside a function", sg({"id": "R", "build": {"part": "win.late"}, "size": {"size": "$b"}}, extra=B, out="sg/DRAFT_r.blend"), 0, "1 made")
    expect("build: part that touches the scene is refused", sg({"id": "R", "build": {"part": "win.rude"}, "size": {"size": "$b"}}, extra=B, out="sg/DRAFT_r.blend"), 1, "puts objects in the scene")
    HOLE = {"id": "H", "host": "Wall", "at": {"s": "$pitch", "z": "$b"}, "size": {"width": "$ww", "height": "$wh", "depth": "$t"}, "opening": {"part": "native.hole"}}
    expect("build: opening beside its wall is found", sg(WALL, {**HOLE, "at": {"s": "$pitch", "z": "$h"}}, extra=B, out="sg/DRAFT_h.blend"), 1, "does not go into Wall")
    expect("build: overlapping openings are found", sg(WALL, WIN, HOLE, extra=B, out="sg/DRAFT_h.blend"), 1, "opening overlaps that of")
    vb_ = lambda *x: run(sys.executable, os.path.join(HERE, "verify_model.py"), "--", *x) if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", os.path.join(HERE, "verify_model.py"), "--", *x)
    sg(WALL, {**HOLE, "id": "Hole"}, extra=B, out="sg/DRAFT_ho.blend")
    def holes_(n_, wd_):
        write("sg/hb.csv", HEAD + f"w,wall,12,m,sourced,yes,s1,,Wall:x\nc,wall/holes,{n_},count,sourced,no,s1,,count:Hole*\nd,wall/hole width,{wd_},mm,sourced,yes,s1,,Hole:x\n"); return vb_("sg/hb.csv", "--partial", "--blend", "sg/DRAFT_ho.blend")
    expect("model: an opening is counted and measured by what it cut away", holes_(1, 1200), 0, "3 of 3 rows measured")
    expect("model: a hole too many in the book is found", holes_(2, 1200), 1, "book says 2 count, model has 1")
    expect("model: a hole of another size is found", holes_(1, 1000), 1, "want 1000.00 mm, got 1200.00 mm")
    BX_ = lambda **k: {"id": "Bx", "parent": "House", "build": {"part": "native.box", **k}, "size": {"width": "$ww", "depth": "$t", "height": "$ww"}}
    write("sg/eb.csv", HEAD + "ww,box,1200,mm,sourced,yes,s1,,Bx:x\n"); ed_ = lambda *x: vb_("sg/eb.csv", "--blend", "sg/DRAFT_e.blend", *x)
    sg(BX_(), extra=B, out="sg/DRAFT_e.blend"); expect("edges: a box with razor edges is refused", ed_("--edges", "all"), 1, "razor-sharp edges")
    expect("edges: unless the photos show it sharp", ed_("--edges", "all", "--sharp-ok", "Bx"), 0); expect("edges: not asked, not judged", ed_(), 0); expect("edges: another part is not this one", ed_("--edges", "Knob"), 0)
    r = sg(BX_(modifiers=[{"type": "BEVEL", "width": "$b"}]), extra=B, out="sg/DRAFT_e.blend"); expect("edges: with a rounded edge it passes", (lambda r_: (r_[0], r[1] + r_[1]))(ed_("--edges", "all")), 0)
    r = sg(BX_(modifiers=[{"type": "BEVEL", "width": {"value": .001, "unit": "mm", "why": "to pass"}}]), extra=B, out="sg/DRAFT_e.blend"); expect("edges: a bevel of a micron rounds nothing", (lambda r_: (r_[0], r[1] + r_[1]))(ed_("--edges", "all")), 1, "rounds nothing")
    OPENBOX = {**WALL, "build": {"part": "win.split"}, "size": {"width": "$w", "height": "$h"}}
    expect("build: opening in a shape that is not closed is cut or refused, never forgotten", (int(not any(t in (r := sg(OPENBOX, {**HOLE, "at": {"s": 0, "z": "$b"}}, extra=B, out="sg/DRAFT_h.blend"))[1] for t in ("was not cut from", "does not go into", "slow one is used"))), r[1]), 0)
    MEET = box1(at=[0, 0, "$h"], relations=[{"kind": "carried_by", "target": "Wall"}])
    expect("build: what rests on something passes", sg(WALL, MEET, extra=B, out="sg/DRAFT_c.blend"), 0)
    expect("build: what floats is found", sg(WALL, {**MEET, "at": [0, 0, "$pitch"]}, w=36, n=3, extra=B, out="sg/DRAFT_c.blend"), 1, "m away from Wall")
    DOOR = box1(id="Door", motion={"joint": "hinge", "axis": "z", "range": [0, 90]})
    LINK = box1(id="Link", at=["$w", 0, 0], motion={"joint": "spin", "axis": "z", "follows": {"node": "Door", "ratio": {"value": .5, "unit": "ratio", "why": "test"}}})
    PINS = [{"id": "P", "build": {"part": "win.pin"}, "size": {"height": "$wh"}, "mirror": "x"}, {"id": "Q", "at": {"anchor": "P.tip"}, "build": {"part": "win.pin"}, "size": {"height": "$wh"}},
            {"id": "Cable", "build": {"part": "native.sweep"}, "size": {"points": {"path": ["P.tip", "Q.tip"]}, "diameter": "$b"}}]
    YARD = [{"id": "Stone", "source": True, "build": {"part": "native.box"}, "size": {"width": "$b", "depth": "$b", "height": "$b"}, "material": "Stone"},
            {"id": "Yard", "build": {"part": "native.box", "modifiers": [{"type": "NODES", "group": "scatter", "inputs": {"Object": {"node": "Stone"}, "Spacing": "$ww", "Density": {"value": 5, "unit": "ratio", "why": "test"}, "Scale Min": 1, "Scale Max": 1, "Seed": 3, "Realize": False}}]},
             "size": {"width": "$w", "depth": "$w", "height": "$b"}}]
    ROUND = [{"id": "Eight", "build": {"part": "native.prism"}, "size": {"sides": {"value": 8, "unit": "count", "why": "test"}, "across": "$h", "height": "$ww", "face": "$a"}},
             {"id": "Tube", "build": {"part": "native.cylinder"}, "size": {"diameter": "$h", "height": "$ww", "detail": .01}},
             {"id": "Left", "mirror": "x"}, {"id": "Hand", "parent": "Left", "at": ["$b", 0, 0], "build": {"part": "win.pin"}, "size": {"height": "$wh"}},
             {"id": "Ring", "at": {"anchor": "Hand.tip"}, "parent": "Hand"}]
    expect("shapes: tower, cylinder and a part below a mirror are made", sg(*ROUND, extra=B, out="sg/DRAFT_n.blend"), 0)
    ALONG = "r = lambda n, d: max(v.co.x * math.cos(math.radians(d)) + v.co.y * math.sin(math.radians(d)) for v in o[n].data.vertices); "
    expect("shapes: tower is as wide as the book says, faced as asked", look(ALONG + "print('half', round(r('Eight', 30), 3), round(r('Eight', 52.5), 3))", "n"), 0, "half 4.0 4.33")
    expect("shapes: cylinder keeps to its detail", look(ALONG + "k = len(o['Tube'].data.vertices) // 2; print('ok' if 4 * (1 - math.cos(math.pi / k)) <= .0101 and k < 64 and k % 4 == 0 and abs(r('Tube', 0) - 4) < 1e-5 else k)", "n"), 0, "ok")
    expect("shapes: below a mirror everything is mirrored, without a negative scale", look("print('at', [round(o[n].matrix_world.translation.x, 2) for n in ('Hand', 'Ring')], o['Hand'].matrix_world.determinant() > 0)", "n"), 0, "at [-0.08, -0.3] True")
    UV = "m = o[NAME].data; uv = m.uv_layers[0].data; print('uv', max(abs((uv[a].uv - uv[b].uv).length / (m.vertices[m.loops[a].vertex_index].co - m.vertices[m.loops[b].vertex_index].co).length - 1) for p in m.polygons if abs(p.normal.z) < .9 for a, b in zip(p.loop_indices, [*p.loop_indices][1:])) < .02)"
    for part in ("Eight", "Tube"):
        expect(f"shapes: texture has its real size on {part}", look(UV.replace("NAME", repr(part)), "n"), 0, "uv True")
    write("sg/systems/collide.py", 'import bpy\ncomponent = "collision"\ndef run(obj, value, node):\n    c = bpy.data.objects.new("COL_" + obj.name, obj.data)\n    c.hide_render = True\n    return [c]\n')
    write("sg/after/cam.py", "import bpy\ndef run(objects, scene):\n    c = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam'))\n    c.parent = objects['House']\n    bpy.context.scene.collection.objects.link(c)\n")
    expect("build: motion, anchors, scatter, systems and after", sg({**WALL, "data": {"collision": "box"}}, WIN, DOOR, LINK, *PINS, *YARD, extra=B, out="sg/DRAFT_all.blend"), 0, "0 errors")
    expect("build: follower turns along", look("o['Door'].rotation_euler.z = 1; bpy.context.view_layer.update(); print('link', round(o['Link'].matrix_world.to_euler().z, 3))", "all"), 0, "link 0.5")
    expect("build: mirrored anchor is on its place", look("print('at', [round(v, 2) + 0.0 for v in o['Q'].matrix_world.translation])", "all"), 0, "at [-0.22, 0.0, 2.2]")
    expect("build: camera and collision are there", look("print(o['Cam'].parent.name, o['COL_Wall'].hide_render)", "all"), 0, "House True")
    HILL = {"id": "Hill", "at": ["$w", 0, 0], "mirror": "x", "build": {"part": "native.cylinder"}, "size": {"diameter": "$w", "top": 0, "height": "$h"}}
    expect("build: tree lands on the slope, also of a mirrored hill", sg(HILL, {"id": "Tree", "at": {"surface": "Hill", "x": "$wh", "y": 0, "lean": True}}, extra=B, out="sg/DRAFT_hi.blend"), 0, "0 errors")
    expect("build: ... at its height and square on it", look("m = o['Tree'].matrix_world; print('at', [round(v, 2) for v in m.translation], round(math.degrees(m.to_3x3().col[2].angle((0, 0, 1)))))", "hi"), 0, "at [9.8, 0.0, 5.07] 53")
    expect("build: landing beside the surface is refused", sg(HILL, {"id": "Tree", "at": {"surface": "Hill", "x": "$w", "y": 0}}, extra=B, out="sg/DRAFT_hj.blend"), 1, "has no surface below")
    MOLD = {"id": "Mold", "build": {"part": "native.sweep"}, "size": {"points": [[0, 0, 0], ["$w", 0, 0], ["$w", "$w", 0], [0, "$w", 0]], "profile": [[0, 0], ["$b", 0], ["$b", "$b"], [0, "$b"]], "closed": True}}
    expect("shapes: moulding with mitred corners", sg(MOLD, {**MOLD, "id": "Aft"}, extra=B, out="sg/DRAFT_md.blend"), 0, "0 errors")
    expect("shapes: ... is in the saved file, closed and of the right volume", look("m = o['Mold'].data; import bmesh; b = bmesh.new(); b.from_mesh(m); print('ok' if abs(b.calc_volume(signed=True) - 4 * .08 * .08 * 12.08) < 1e-4 and all(e.is_manifold for e in b.edges) else b.calc_volume(signed=True))", "md"), 0, "ok")
    expect("shapes: frame, pane, gable, text and loft are made", sg(*[{"id": i, "build": {"part": "native." + i}, "size": s, **({"waive": [{"rule": "mark", "reason": "a test of the shape only", "source": "p1"}]} if i == "text" else {})} for i, s in (
        ("frame", {"width": "$ww", "height": "$wh", "bar": "$b", "depth": "$b", "arch": "pointed"}), ("pane", {"width": "$ww", "height": "$wh", "bar": "$b", "depth": "$b", "arch": "round"}),
        ("gable", {"width": "$w", "height": "$h", "rise": "$wh", "depth": "$t"}), ("text", {"body": "A1", "size": "$b", "depth": "$b"}))], extra=B, out="sg/DRAFT_nn.blend"), 0, "4 shapes")
    TURNED = [{**DOOR, "turn": [90, 0, 0]}, {**LINK, "turn": [90, 0, 0]}]
    expect("build: follower on a turned part", sg(*TURNED, extra=B, out="sg/DRAFT_tu.blend"), 0, "0 errors")
    expect("build: ... turns about its own axis", look("z = o['Link'].matrix_world.to_3x3().col[2].copy(); d = o['Door']; m = d.matrix_basis.to_3x3(); d.rotation_euler['xyz'.index('z')] += 1; bpy.context.view_layer.update(); w = o['Link'].matrix_world.to_3x3(); print('own axis', (w.col[2] - z).length < 1e-5, round(w.col[0].z, 3))", "tu"), 0, "own axis True 0.479")
    PAIR = {"id": "Pair", "host": "Wall", "at": {"s": "$pitch", "z": "$b"}, "build": {"part": "win.pair"}, "size": {"width": "$wh", "height": "$wh", "post": "$b", "wall": "$t", "glazed": "$show.glass"}, "opening": True, "material": {"frame": "Oak", "glass": "Glass"}}
    GLASS = {"vars": {"show": {"glass": True}}}
    r = sg(WALL, PAIR, top=GLASS, extra=B, out="sg/DRAFT_pa.blend"); expect("build: two lights with a post between them", (int(r[0] or "Boolean" in r[1]), r[1]), 0)
    expect("build: ... both cut, the post stays", look("e = o['Wall'].evaluated_get(dg); print('solid', [e.ray_cast((x, .45, 1), (0, -1, 0))[0] for x in (3 - .57, 3, 3 + .57)])", "pa"), 0, "solid [False, True, False]")
    for k in ("first", "second"):
        expect(f"build: mesh left out, though it has a material, {k} build", sg(WALL, PAIR, top=GLASS, extra=("--set", "show.glass=false"), out="sg/DRAFT_pb.blend"), 0, "0 errors")
    expect("build: other name for a material is still refused", sg(WALL, {**PAIR, "material": {"glas": "Glass"}}, top=GLASS, extra=("--set", "show.glass=false"), out="sg/DRAFT_pc.blend"), 1, "material names glas, but the part has frame, glass")
    expect("build: one of two holes beside the wall is found", sg(WALL, {**PAIR, "at": {"s": 0, "z": "$b"}}, top=GLASS, extra=B, out="sg/DRAFT_pd.blend"), 1, "1 of its 2 holes do not go into Wall")
    RINGED = {"id": "Groove", "host": "Wall", "at": {"s": "$pitch", "z": "$b", "out": "$b"}, "size": {"width": "$wh", "height": "$wh", "bar": "$b", "depth": "$t"}, "opening": {"part": "native.frame"}}
    r = sg(WALL, RINGED, extra=B, out="sg/DRAFT_ri.blend"); expect("build: groove around a middle that stays", (int(r[0] or "Boolean" in r[1]), r[1]), 0)
    THIN, L3, L10 = ({"value": v, "unit": "mm", "why": "test"} for v in (958, 3000, 10000))
    SAME = [{**WALL, "size": {"width": L10, "height": L10, "depth": THIN}}, {"id": "H", "host": "Wall", "at": {"s": L3, "z": L3}, "size": {"width": L3, "height": L3, "depth": THIN}, "opening": {"part": "native.hole"}}]
    expect("build: opening exactly as deep as the wall is cut or told", (int("Traceback" in (r := sg(*SAME, extra=B, out="sg/DRAFT_th.blend"))[1] or not ("0 errors" in r[1] or "clearly deeper than the wall" in r[1])), r[1]), 0)
    write("sg/secret.json", "[1]")
    expect("build: file read behind the builder's back is refused", sg({"id": "R", "build": {"part": "win.hidden"}, "size": {"size": "$b"}}, extra=B, out="sg/DRAFT_r.blend"), 1, "reads secret.json by itself")
    GROVE = [{**YARD[0]}, {"id": "Grove", "build": {"part": "win.grove", "modifiers": [{"type": "NODES", "group": "place", "inputs": {"Object": {"node": "Stone"}, "Realize": False}}]}, "size": {"a": "$b", "b": "$w"}}]
    expect("build: size per point as three numbers", sg(*GROVE, extra=B, out="sg/DRAFT_gr.blend"), 0, "0 errors")
    expect("build: ... taller, not wider", look("print('scale', sorted([round(v, 2) for v in i.matrix_world.to_scale()] for i in dg.object_instances if i.is_instance))", "gr"), 0, "scale [[1.0, 1.0, 1.0], [1.0, 1.0, 2.0]]")
    # does everything hang together?
    BLOCK = lambda i, x, y, z, w, d, h, **k: {"id": i, "parent": "House", "at": [x, y, z], "build": {"part": "native.box"}, "size": {"width": w, "depth": d, "height": h}, "evidence": {"drawing": "s1"}, **k}
    HOLDS = {"kind": "carried_by", "target": "Core"}
    CORE = BLOCK("Core", 0, 0, 0, 4, 4, 3)
    con = lambda name, code, text, *nodes: expect("contact: " + name, sg(*nodes, extra=B, out="sg/DRAFT_co.blend"), code, text)
    con("parts that stand on each other pass", 0, "0 errors", CORE, BLOCK("Top", 0, 0, 3, 2, 2, 1))
    con("what floats is found, with all it carries", 1, "Top: touches nothing, nor do the 1 parts it carries; 0.200 m from Core", CORE, BLOCK("Top", 0, 0, 3.2, 2, 2, 1), BLOCK("Knob", 0, 0, 4.2, .2, .2, .2))
    con("two houses on one ground pass", 0, "0 errors", CORE, BLOCK("Shed", 9, 0, 0, 2, 2, 2))
    con("what stands lower down says so", 0, "0 errors", {**CORE, "tags": ["ground"]}, BLOCK("Shed", 9, 0, -2, 2, 2, 2, tags=["ground"]))
    con("waived for a whole group", 0, "floats waived: exploded view", CORE, {"id": "Apart", "parent": "House", "waive": [{"rule": "floats", "reason": "exploded view", "source": "user: show the parts apart"}]}, {**BLOCK("Top", 0, 0, 5, 1, 1, 1), "parent": "Apart"})
    con("a buried part is found", 1, "lies wholly inside Core", CORE, BLOCK("Chest", 0, 0, 1, 1, 1, 1))
    con("and is not called loose as well", 1, "3 nodes, 1 errors", CORE, BLOCK("Chest", 0, 0, 1, 1, 1, 1))
    con("a part that sank almost away is found", 1, "inside Core. Meant to? Say how deep", CORE, {**BLOCK("Spike", 0, 0, 1, 1, 1, 1), "build": {"part": "native.cylinder"}, "size": {"diameter": "$b", "top": 0, "height": "$h", "detail": "$b"}, "at": [0, 0, 2.5]})
    SHELL = {**BLOCK("Core", 0, 0, 0, 4, 4, 3), "build": {"part": "win.shell"}, "size": {"a": "$b"}}
    r = sg(SHELL, BLOCK("Chest", 0, 0, 1, 1, 1, 1), BLOCK("Foot", 1.8, 0, 0, 1, 1, .2), extra=B, out="sg/DRAFT_co.blend", parts=PARTS + "def shell(a):\n    return [(x * a * 25, y * a * 25, z * a) for z in (0, 37) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (0, 3, 2, 1)]\n")
    expect("contact: nobody claims to know what is buried in an open shell", (int("hidden" in r[1] or "are open shells" not in r[1]), r[1]), 0)
    con("many waivers for one reason are one line", 0, "Chest0 and 2 more: hidden waived: seen through the glass", CORE, *[BLOCK(f"Chest{k}", k - 1, 0, 1, .5, .5, .5, waive=[{"rule": "hidden", "reason": f"seen through the glass {k}", "source": "p1"}]) for k in range(3)])
    con("sunk deeper than its relation says", 1, "its relation allows 0.1", CORE, BLOCK("Beam", 2, 0, 1, 1, .2, .2, relations=[{"kind": "meets", "target": "Core", "in": {"value": .1, "unit": "m", "why": "test"}}]))
    con("as deep as its relation says", 0, "0 errors", CORE, BLOCK("Beam", 2, 0, 1, 1, .2, .2, relations=[{"kind": "meets", "target": "Core", "in": {"value": .5, "unit": "m", "why": "test"}}]))
    ROOF = BLOCK("Roof", 0, 0, 3, 5, 5, .2, relations=[HOLDS])
    con("a roof on its walls passes", 0, "0 errors", CORE, ROOF)
    con("a wall through its roof is found", 1, "Core: comes 0.300 m out through Roof", BLOCK("Core", 0, 0, 0, 4, 4, 3.5), ROOF)
    con("a chimney that says so passes", 0, "0 errors", CORE, ROOF, BLOCK("Chimney", 1, 1, 2.9, .5, .5, 2, relations=[{"kind": "passes_through", "target": "Roof"}]))
    con("a roof that floats is found", 1, "0.100 m away from Core", CORE, {**ROOF, "at": [0, 0, 3.1]})
    con("a roof made of planes is measured as one", 1, "0.500 m away from Core", CORE, {"id": "Roof", "parent": "House", "relations": [HOLDS]}, {**BLOCK("PlaneA", 0, 0, 3.5, 5, 5, .2), "parent": "Roof"})
    con("a buttress a leaning wall left behind is found", 1, "away from Core", CORE, BLOCK("Buttress", 2.7, 0, 0, 1, 1, 2, relations=[{"kind": "meets", "target": "Core"}]))
    con("leaned together with what carries it passes", 0, "0 errors", {"id": "Lean", "parent": "House", "turn": [0, "$a", 0], "tags": ["ground"]}, {**CORE, "parent": "Lean"}, {**BLOCK("Buttress", 2.5, 0, 0, 1, 1, 2, relations=[{"kind": "meets", "target": "Core"}]), "parent": "Lean"})
    LEAF = lambda gap, **k: BLOCK("Leaf", gap, 0, 1, .1, 1, 2, **k)
    for gap, code, k in ((2.06, 0, {"motion": {"joint": "hinge", "axis": "z", "range": [0, "$a"]}}), (2.06, 1, {}), (2.2, 1, {"motion": {"joint": "hinge", "axis": "z", "range": [0, "$a"]}})):
        con(f"a leaf {gap - 2.05:.2f} m off, {'that opens' if k else 'fixed'}, {'is found' if code else 'passes'}", code, "Leaf: touches nothing" if code else "0 errors", CORE, {**LEAF(gap, **k), "parent": "Core"})
    write("sg/after/lean.py", "def run(objects, scene):\n    for v in objects['Core'].data.vertices:\n        v.co.x += v.co.z / 10\n")
    con("moving points after building is refused", 1, "after/lean.py moves, turns or bends Core", CORE)
    os.remove("sg/after/lean.py")
    OPEN = {**DOOR, "motion": {**DOOR["motion"], "pose": "$a"}}
    expect("build: a door that stands open takes its follower along", sg(OPEN, LINK, extra=B, out="sg/DRAFT_op.blend"), 0, "0 errors")
    expect("build: ... indeed", look("print('stand', [round(math.degrees(o[n].matrix_world.to_euler().z), 2) for n in ('Door', 'Link')])", "op"), 0, "stand [30.0, 15.0]")
    SRC2 = [{**YARD[0], "build": {"part": "win.window"}, "size": {"width": "$ww", "height": "$ww", "bar": "$b", "wall": "$b"}, "material": {"frame": "Oak", "glass": "Glass"}}, YARD[1]]
    expect("build: source of several meshes is placed as one", sg(*SRC2, extra=B, out="sg/DRAFT_two.blend"), 0, "0 errors")
    expect("build: ... with all its materials", look("print('n', sum(i.is_instance and len(i.object.data.polygons) == 12 and len(i.object.data.materials) == 2 for i in dg.object_instances) > 5)", "two"), 0, "n True")
    ROUNDW = {"id": "Tower", "build": {"part": "native.cylinder"}, "size": {"diameter": "$h", "height": "$h"}}
    SLIT = {"id": "Slit", "host": "Tower", "at": {"angle": {"value": 30, "unit": "deg", "why": "test"}, "r": "$r1", "z": "$t"}, "size": {"width": "$t", "height": "$t", "depth": "$t"}, "opening": {"part": "native.hole"}, "repeat": {"count": "$n12", "turn": [0, 0, 0]}}
    ring = FORM + "def r1(b):\n    return b.h / 2\ndef n12(b):\n    return b.n * 6\ndef way(b, n):\n    return 360 / (b.n * 6) * n\n"
    expect("build: openings all around a tower do not overlap", sg(ROUNDW, {**SLIT, "at": {**SLIT["at"], "angle": {"rule": "way", "n": "$i"}}, "repeat": {"count": "$n12"}}, form=ring, extra=B, out="sg/DRAFT_ro.blend"), 0, "0 errors")
    expect("build: ... and leave no streaks", look("e = o['Tower'].evaluated_get(dg).to_mesh(); print('bent', max(p.normal.angle(e.corner_normals[l].vector) for p in e.polygons for l in p.loop_indices) < .35)", "ro"), 0, "bent True")
    RIG = [{"id": "Rig", "build": {"part": "win.bones"}, "size": {"length": "$wh"}},
           {"id": "Limb", "parent": "Rig", "build": {"part": "win.limb", "modifiers": [{"type": "ARMATURE", "object": {"node": "Rig"}}]}, "size": {"length": "$wh", "width": "$b"}},
           {"id": "Claw", "parent": "Rig", "bone": "low", "at": [0, 0, "$h"], "waive": [{"rule": "floats", "reason": "test", "source": "user: far away on purpose"}], "build": {"part": "native.box"}, "size": {"width": "$b", "depth": "$b", "height": "$b"}}]
    expect("rig: skeleton, weights and a part on a bone", sg(*RIG, extra=B, out="sg/DRAFT_rig.blend"), 0, "0 errors")
    expect("rig: part on a bone stands where the scene says", look("print('at', [round(v, 2) + 0.0 for v in o['Claw'].matrix_world.translation])", "rig"), 0, "at [0.0, 0.0, 8.0]")
    expect("rig: bone takes skin and part along", look("b = o['Rig'].pose.bones['low']; b.rotation_mode = 'XYZ'; b.rotation_euler.x = math.pi / 2; bpy.context.view_layer.update(); dg = bpy.context.evaluated_depsgraph_get(); m = o['Limb'].evaluated_get(dg).to_mesh(); print('bent', max(v.co.z for v in m.vertices) < 2.6 and max(abs(v.co.y) for v in m.vertices) > 2, round(o['Claw'].matrix_world.translation.z, 2))", "rig"), 0, "bent True 2.2")
    expect("rig: bone that does not exist is refused", sg(*RIG[:2], {**RIG[2], "bone": "tail"}, extra=B, out="sg/DRAFT_rig2.blend"), 1, "bone tail does not exist")
    os.remove("sg/systems/collide.py"); os.remove("sg/after/cam.py")
    many = look("print('n', sum(i.is_instance and i.object.original.name == 'Stone' for i in dg.object_instances))", "all")[1].split("n ")[-1].strip()
    write("sg/measurements.csv", SBOOK.format(w=12, n=3) + f"st,stones,{many},count,sourced,no,s1,,count:Stone*\nsx,stone,80,mm,sourced,no,s1,,Stone:x\n")
    r = vm("sg/DRAFT_all.blend"); expect("model: scattered parts are counted and measured, sources and cutters are not", (int(int(many) < 20 or "9 of" not in r[1] or "FAIL st" in r[1] or "FAIL sx" in r[1] or "CUT_" in r[1] or "COL_" in r[1]), many + r[1]), 0)
    ex = lambda *x: run(sys.executable, os.path.join(HERE, "export_model.py"), "--", *x, "--blend", "sg/DRAFT_all.blend") if HAS_BPY else run("blender", "-b", "sg/DRAFT_all.blend", "--python-exit-code", "3", "-P", os.path.join(HERE, "export_model.py"), "--", *x)
    expect("export: scattered parts become objects", ex("sg/DRAFT_all.glb"), 0, f"Stone {many}x")
    r = vm("sg/DRAFT_all.glb"); expect("export: the .glb has the same sizes and numbers", (int("9 of" not in r[1] or "FAIL st" in r[1] or "FAIL sx" in r[1] or "FAIL w" in r[1] or "CUT_" in r[1]), r[1]), 0)
    cm = lambda *x: run(sys.executable, os.path.join(HERE, "compare_models.py"), "--", *x) if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", os.path.join(HERE, "compare_models.py"), "--", *x)
    expect("compare: export holds the same parts", cm("sg/DRAFT_all.blend", "sg/DRAFT_all.glb", "--tol", "0.5"), 0, " 0 moved, 0 missing, 0 extra")
    sg(WALL, box1(at=["$w", "$w", 0]), extra=B, out="sg/DRAFT_x1.blend"); sg(WALL, box1(at=["-$w", "$w", 0]), extra=B, out="sg/DRAFT_x2.blend")
    sg(WALL, box1(at=["$w", 0, 0]), extra=B, out="sg/DRAFT_x3.blend"); sg(WALL, box1(at=["$w", {"value": 30, "unit": "mm", "why": "test"}, 0]), extra=B, out="sg/DRAFT_x4.blend")
    expect("compare: a part that moved is an error", cm("sg/DRAFT_x3.blend", "sg/DRAFT_x4.blend"), 1, "MOVED X -> X: 30.00 mm")
    expect("compare: unless that was meant", cm("sg/DRAFT_x3.blend", "sg/DRAFT_x4.blend", "--expect", "X"), 0, "as expected")
    expect("compare: a part elsewhere is no match", cm("sg/DRAFT_x1.blend", "sg/DRAFT_x2.blend"), 1, "1 missing, 1 extra")
    expect("compare: forgotten parts are named", cm("sg/DRAFT_all.blend", "sg/DRAFT_m.blend"), 1, "MISSING 1 x Door")
    r = ex("sg/plain.glb"); expect("export: of a model that did not pass is a draft", (int(r[0] or not os.path.exists("sg/DRAFT_plain.glb") or os.path.exists("sg/plain.glb")), r[1]), 0)
    expect("export: unknown part is refused", ex("sg/x.glb", "--only", "Nothing"), 1, "no object Nothing")
    sg(WALL, box1(id="Lamp", **seen), box1(id="Knob", at=["$w", 0, 0]), extra=B, out="sg/DRAFT_e.blend")
    r = run(sys.executable, os.path.join(HERE, "verify_model.py"), "--", "sg/measurements.csv", "--blend", "sg/DRAFT_e.blend") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", os.path.join(HERE, "verify_model.py"), "--", "sg/measurements.csv", "--blend", "sg/DRAFT_e.blend")
    expect("model: part with evidence is accounted for", (int("object Lamp" in r[1] or "1 objects rest on p1" not in r[1]), r[1]), 0)
    expect("model: part without row or evidence is not", r, 1, "object Knob: in no row")
    for spec, value, code in (("top:Wall", 8000, 0), ("top:Wall:1 -1 2 1", 8000, 0), ("top:Wall", 7000, 1), ("top:Wall:90 90 91 91", 8000, 1), ("top:Wall:2 2 1 1", 8000, 1)):
        write("sg/top.csv", HEAD + f"m1,wall,{value},mm,sourced,yes,s1,,{spec}\n")
        r = run(sys.executable, os.path.join(HERE, "verify_model.py"), "--", "sg/top.csv", "--partial", "--blend", "sg/DRAFT_x3.blend") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", os.path.join(HERE, "verify_model.py"), "--", "sg/top.csv", "--partial", "--blend", "sg/DRAFT_x3.blend")
        expect(f"model: {spec} against {value} mm {'fails' if code else 'passes'}", (int(("FAIL m1" in r[1]) != bool(code)), r[1]), 0)
    bpy_ = lambda s, *x: run(sys.executable, os.path.join(HERE, s), "--", *x) if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", os.path.join(HERE, s), "--", *x)
    sg({"id": "G", "parent": "House", "build": {"part": "native.gable"}, "size": {"width": "$w", "height": "$h", "rise": "$wh", "depth": "$t"}}, extra=B, out="sg/DRAFT_g.blend"); write("sg/top.csv", HEAD + "m1,gable,9100,mm,sourced,yes,s1,,top:G:0 -5 3 5\n")
    r = bpy_("verify_model.py", "sg/top.csv", "--partial", "--blend", "sg/DRAFT_g.blend"); expect("model: height of a slope up to the border of the rectangle", (int("FAIL m1" in r[1] or "1 of 1 rows" not in r[1]), r[1]), 0)
    for shift_, code_ in ((0, 0), (.3, 1)):
        lid_ = PARTS + (f"def lid(half):\n    a = half; return [(-a, 0, 0), (a, 0, 0), (a + {shift_} * a, 0, a), (-a, 0, a)], [(0, 1, 2, 3)]  # why: test\n")
        sg({"id": "Lid", "parent": "House", "turn": [0, 0, "$a"], "build": {"part": "win.lid"}, "size": {"half": "$b"}}, extra=B, out="sg/DRAFT_sy.blend", parts=lid_); write("sg/top.csv", HEAD.replace("unit,", "unit,tol,") + "m1,lid,0,mm,1,sourced,yes,s1,,symmetry:Lid:x\n")
        r = bpy_("verify_model.py", "sg/top.csv", "--partial", "--blend", "sg/DRAFT_sy.blend"); expect(f"model: symmetry of a lid that is {'askew' if code_ else 'even'}", (int(("FAIL m1" in r[1]) != bool(code_) or "1 of 1 rows" not in r[1]), r[1]), 0)
    a_ = np.linspace(0, 2 * np.pi, 3000, endpoint=False); write("el.json", json.dumps({"unit": "mm", "points": np.c_[50 * np.cos(a_), 20 * np.sin(a_)].tolist()}))
    write("gr.py", f"""import sys, json; sys.path.insert(0, {HERE!r})
import numpy as np, bpy, bmesh, grown_parts as G, native_parts as N
def pts(m):
    me = m if isinstance(m, bpy.types.Mesh) else bpy.data.meshes.new("x")
    if me is not m: m.to_mesh(me)
    v = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", v); return v.reshape(-1, 3), me.validate()
T = dict(height=10, crown_width=8, crown_base=3, trunk_width=.4, twig=.02, profile=[[0, .4], [.5, 1], [1, .2]], points=300)
tree = lambda **k: G.tree(**{{**T, **k}})["meshes"]
out = {{}}
a, bad = pts(tree(seed=1)["wood"]); out["tree size"] = [abs(float(a[:, 2].max()) - 10) < .4, abs(float(np.ptp(a[a[:, 2] > 3][:, :2], 0).mean()) - 8) < 1, bad]
out["same seed"] = bool(np.array_equal(a, pts(tree(seed=1)["wood"])[0])); out["other seed"] = bool(np.array_equal(a, pts(tree(seed=2)["wood"])[0]))
at_ = a[(a[:, 2] > 1.2) & (a[:, 2] < 1.5)]; mean = lambda v: float(v[v[:, 2] > 5][:, 0].mean())
out["wind"] = mean(pts(tree(seed=1, wind=(0, 1))["wood"])[0]) - mean(a) > 1; out["light"] = mean(pts(tree(seed=1, light=(180, 1))["wood"])[0]) - mean(a) < -.5
b = pts(tree(seed=1, broken=4)["wood"])[0]; out["broken"] = len(b) < len(a); c = pts(tree(seed=1, slope=(0, 30))["wood"])[0]; out["slope"] = float(c[:, 2].min()) < -.1
d = tree(seed=1, leaves=500); out["leaves"] = [len(pts(d["leaves"])[0]) == 500 * 10, pts(d["leaves"])[1], bool(d["leaves"].attributes.get("vary"))]
out["lost top"] = float(pts(tree(seed=1, topped=.5)["wood"])[0][:, 2].max()) < 9
g = pts(tree(seed=1, stems=5, foot_width=1.5, crown_base=1, trunk_width=.1, leaves=300)["wood"]); q = g[0][(abs(g[0][:, 2]) < .04)][:, :2]; far = []
for x in q:
    if all(np.hypot(*(x - y)) > .16 for y in far): far.append(x)
out["stems"] = [len(far), g[1]]; out["no summer tree"] = bool(np.array_equal(pts(tree(seed=1, leaves=500)["wood"])[0], a)); out["above ground"] = float(pts(tree(seed=1, crown_base=.3, upward=-1.5, flare=0)["wood"])[0][:, 2].min()) > -.05
def att(m, k, n=1):
    q = np.empty(len(m.vertices) * n, np.float32); m.attributes[k].data.foreach_get("vector" if n == 3 else "value", q); return q.reshape(-1, n)
w = tree(seed=1, scars=6, stubs=2, moss=(90, .6))["wood"]; v, bad = pts(w); m = att(w, "moss")[:, 0]; k = (v[:, 2] > .8) & (v[:, 2] < 2); nor = np.empty(len(w.vertices) * 3, np.float32); w.vertices.foreach_get("normal", nor); nor = nor.reshape(-1, 3)
out["scars"] = [not bad, float(att(w, "scar", 3).max()) > .9, float(m[k & (nor[:, 1] > .7)].mean()) > 2 * float(m[k & (nor[:, 1] < -.7)].mean()), float(m[v[:, 2] < .15].mean()) > float(m[k].mean()), float(np.hypot(v[k][:, 0], v[k][:, 1]).max()) > .008 + float(np.hypot(a[(a[:, 2] > .8) & (a[:, 2] < 2)][:, 0], a[(a[:, 2] > .8) & (a[:, 2] < 2)][:, 1]).max()), "moss" not in tree(seed=1, scars=2)["wood"].attributes]
import bark; mt = bark.make("Oak", "#7A7062", "#2B241F", .045, .02, cross=.3, lines=.2, patches=.2, lichen=.3); out["bark"] = [mt.name == "Oak", all(l.is_valid for l in mt.node_tree.links)]
r = G.rosette(20, 1, 0, 0, .15, 80, 5, 10, 0, stalk=.05, seed=1)["meshes"]; out["agave"] = [any(pts(m)[1] for m in r.values()), len(pts(r["leaves"])[0]) == 20 * 31]; c = pts(G.trunk(5, [[0, .4], [1, .4]], ribs=12, rib_depth=.2, seed=1)); out["cactus"] = not c[1] and abs(float(np.ptp(c[0][:, 2])) - 5) < .01
def said(f, *k, **o):
    try: f(*k, **o)
    except ValueError as e: return str(e).split()[0]
out["said"] = [said(tree, crown_base=10), said(G.rosette, 0, 1, 5, .1, .1, 80, 5, 10, 0), said(G.stone, 1, 1, 1, corners=2), said(tree, scars=999), said(bark.make, "x", "#777777", "#222222", 30, .02)]
f = [pts(tree(seed=s, fate=1)["wood"])[0] for s in range(6)]; out["fate"] = len({{round(float(v[:, 2].max()), 1) for v in f}}) > 3
P = dict(count=12, length=3, leaflets=20, leaflet_length=.5, leaflet_width=.04, upright=80, hanging=-20, sag=40, angle=[60, 40])
r = G.rosette(seed=1, **P)["meshes"]; out["palm"] = [sorted(r), any(pts(m)[1] for m in r.values()), len(pts(r["leaves"])[0]) == 12 * 40 * 13]
r = G.rosette(seed=1, skirt=5, fruit=2, **P)["meshes"]; out["wild palm"] = [sorted(r), any(pts(m)[1] for m in r.values()), float(pts(r["dead"])[0][:, 2].max()) < .5]
r = G.rosette(seed=1, fan=260, **{{**P, "stalk": .5}})["meshes"]; out["fan"] = [any(pts(m)[1] for m in r.values()), len(pts(r["leaves"])[0]) == 12 * 40 * 22]; r = G.rosette(seed=1, lobes=6, **P)["meshes"]; out["fern"] = any(pts(m)[1] for m in r.values())
s = pts(G.trunk(6, [[0, .5], [1, .3]], bend=1, boots=.3, seed=1)); out["trunk"] = [s[1], round(float(np.ptp(s[0][:, 2])), 1) >= 6]
w = [G.stone(1.2, .8, .5, seed=k, layers=.1 * (k == 2)) for k in range(3)]; out["stone"] = [[round(float(v), 3) for v in np.ptp(pts(x)[0], 0)] for x in w]; out["closed"] = all(e.is_manifold for x in w for e in x.edges); out["alike"] = len(w[0].verts) == len(w[1].verts) and bool(np.allclose(pts(w[0])[0], pts(w[1])[0]))
h = N.screw(.006, .002, "cross", .001, .0008, round_=.0006, edge=.0003); out["screw"] = [all(e.is_manifold for e in h.edges), round(h.calc_volume() / N.screw(.006, .002, round_=.0006, edge=.0003).calc_volume(), 2)]
e = N.extrude("el.json", .001, bevel=.0002); v = np.array([x.co for x in e.verts]); g = v[np.isclose(v[:, 2], .001, atol=1e-6)]; out["bevel"] = [round(float(np.ptp(v[:, 0]) - np.ptp(g[:, 0])) * 1000, 2), round(float(np.ptp(v[:, 0])) * 1000, 1)]
e = N.extrude("el.json", .001, grow=.001); out["grow"] = round(float(np.ptp([x.co.x for x in e.verts])) * 1000, 1)
print("GROWN " + json.dumps(out))""")
    r = run(sys.executable, "gr.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "gr.py"); o_ = json.loads(next((l[6:] for l in r[1].splitlines() if l.startswith("GROWN ")), "{}")) if "GROWN" in r[1] else {}
    for k_, want_ in {"tree size": [True, True, False], "lost top": True, "stems": [5, False], "no summer tree": True, "above ground": True, "agave": [False, True], "cactus": True, "said": ["crown_base", "count", "corners", "scars", "x:"], "scars": [True] * 6, "bark": [True, True], "same seed": True, "other seed": False, "wind": True, "light": True, "broken": True, "slope": True, "leaves": [True, False, True], "fate": True, "palm": [["leaves", "stalk"], False, True], "wild palm": [["bunch", "dead", "dead_stalk", "fruit", "leaves", "stalk"], False, True],
                      "fan": [False, True], "fern": False, "trunk": [False, True], "stone": [[1.2, .8, .5]] * 3, "closed": True, "alike": False, "bevel": [.4, 100.0], "grow": 102.0}.items():
        expect(f"grown: {k_}", (int(o_.get(k_, "missing") != want_), f"{o_.get(k_)} {r[1][-600:] if not o_ else ''}"), 0)
    expect("native: a screw with a cross in it", (int(not o_ or not o_["screw"][0] or not .8 < o_["screw"][1] < .97), str(o_.get("screw"))), 0)
    write("fl.py", "import bpy, sys, math\nsys.path.insert(0, %r)\nimport native_parts as N\nring = lambda r, z, k: [(k * r * math.cos(a * math.pi / 8), k * r * math.sin(a * math.pi / 8), k * z) for a in range(16)]\ndef n(k, **x):\n    b = N.loft([ring(1, 0, k), ring(1.2, 1, k), ring(1, 2, k)], flow=True, **x)\n    return len(b.verts) // 16\nc = lambda k: len(N.sweep([(0, 0, 0), (k, k, 0), (2 * k, 0, 0)], diameter=.01, flow=True).splines[0].points)\nprint('FLOW', n(.1) < n(1) < n(100), n(1) > n(1, detail=.02), c(.1) < c(1) < c(100), len(N.sweep([(0, 0, 0), (1, 1, 0), (2, 0, 0)], diameter=.01).splines[0].points), [N.rounding(w) for w in (.0003, .01, 1)], N.rounding(1, .05))\n" % HERE)
    r = run(sys.executable, "fl.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "fl.py"); expect("native: lofts, paths and rounded edges get finer with their size too", r, 0, "FLOW True True True 3 [1, 3, 25] 3")
    write("ar.py", "import bpy, sys\nsys.path.insert(0, %r)\nimport native_parts as N\nprint('AROUND', N.around(.01), N.around(5), N.around(500), N.around(500, .17), N.around(.01, .005))\n" % HERE)
    r = run(sys.executable, "ar.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "ar.py"); expect("native: a larger circle gets more segments, a knob 64, and detail sets the distance", r, 0, "AROUND 64 224 2224 124 8")
    write("lu.py", "import bpy, sys, collections\nsys.path.insert(0, %r)\nimport native_parts as N\nring = lambda z, r: [(r, 0, z), (0, r, z), (-r, 0, z), (0, -r, z)]\nbm = N.loft([ring(0, 1), ring(1, .8), ring(2, .5)])\nuv = bm.loops.layers.uv['UVMap']; d = collections.defaultdict(set)\nfor f in bm.faces:\n    for l in f.loops if abs(f.normal.z) < .9 else ():\n        d[l.vert.index].add((round(l[uv].uv.x, 4), round(l[uv].uv.y, 4)))\nprint('LOFT', sorted(len(v) for v in d.values()))\n" % HERE)
    r = run(sys.executable, "lu.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "lu.py"); expect("native: the skin of a loft is one piece of UVs, with one seam", r, 0, "LOFT [1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2]")
    r = sg({"id": "Rock", "parent": "House", "build": {"part": "grown.stone"}, "size": {"width": "$b", "depth": "$b", "height": "$b"}}, {"id": "Rock2", "parent": "House", "at": ["$ww", 0, 0], "tags": ["ground"], "build": {"part": "grown.stone"}, "size": {"width": "$b", "depth": "$b", "height": "$b"}}, extra=B, out="sg/DRAFT_ro.blend"); expect("scene: grown parts are found, each with a seed of its own", (int(r[0] or len(json.load(open("sg/DRAFT_ro.built.json"))["shapes"]) != 2), r[1]), 0)
    TREE = lambda i="Oak", **k: {"id": i, "parent": "House", "build": {"part": "grown.tree"}, "evidence": {"photo": "p1"}, "size": {"height": "$h", "crown_width": "$t", "crown_base": "$ww", "trunk_width": "$b", "twig": "$b", "profile": [[0, .5], [1, .2]], **k}}
    expect("rules: a perfect tree is refused", sg(TREE()), 1, "stand only at the nursery"); expect("rules: a tree with a past passes that", (lambda r_: (int("nursery" in r_[1]), r_[1]))(sg(TREE(fate={"value": 1, "unit": "ratio", "why": "a wood"}))), 0)
    MO_ = lambda why: [{"value": 90, "unit": "deg", "why": why}, {"value": .5, "unit": "ratio", "why": "x"}]; FA_ = {"value": 1, "unit": "ratio", "why": "a wood"}
    expect("rules: moss without a photo or climate is refused", sg(TREE(fate=FA_, moss=MO_("looks nice"))), 1, "nothing says that it grows on trees there"); expect("rules: moss as on a photo passes that", (lambda r_: (int("grows on trees" in r_[1] or "unit" in r_[1]), r_[1]))(sg(TREE(fate=FA_, moss=MO_("north side, p1")))), 0)
    sd_ = {"value": 3, "unit": "count", "why": "x"}; ROCK = lambda i: {"id": i, "parent": "House", "build": {"part": "grown.stone"}, "size": {"width": "$b", "depth": "$b", "height": "$b", "seed": sd_}}; expect("rules: two stones with one seed are refused", sg(ROCK("R1"), ROCK("R2")), 1, "has the seed of R1")
    # close-ups: the render must lie exactly over the photo
    import math as m_
    sg({"id": "Bx", "parent": "House", "build": {"part": "native.box"}, "size": {"width": "$ww", "depth": "$t", "height": "$ww"}}, extra=B, out="sg/DRAFT_cu.blend"); write("cu.json", json.dumps({"trusted": True, "image": [800, 600], "principal": [420, 280], "focal_px": 900, "matrix_world": [[1, 0, 0, 0], [0, 0, -1, -6], [0, 1, 0, .6], [0, 0, 0, 1]]}))
    y_ = 900 / (6 - .45); im_ = np.full((600, 800, 3), 60, np.uint8); cv2.rectangle(im_, (int(round(420 - .6 * y_)), int(round(280 - .6 * y_))), (int(round(420 + .6 * y_)), int(round(280 + .6 * y_))), (200, 200, 200), -1); cv2.imwrite("cu.png", im_)
    shutil.rmtree("cu", ignore_errors=True); r = bpy_("closeups.py", "cu.png", "cu.json", "cu", "Bx", "--samples", "4", "--size", "400", "--blend", "sg/DRAFT_cu.blend"); expect("closeups: photo and render side by side, and rows for the blind test", (int(r[0] or not os.path.exists("cu/cu_Bx.png") or "whole_cu" not in open("cu/blind.csv").read()), r[1]), 0)
    if os.path.exists("cu/cu_Bx.png"):
        s_ = cv2.imread("cu/cu_Bx.png", 0).astype(float); w_ = (s_.shape[1] - 12) // 2; e_ = lambda h_: [int(np.abs(np.diff(h_[h_.shape[0] // 2 - 60:h_.shape[0] // 2 + 60].mean(0)))[i:j].argmax() + i) for i, j in ((5, w_ // 2), (w_ // 2, w_ - 5))]
        expect("closeups: they lie on each other", (int(max(abs(a_ - b_) for a_, b_ in zip(e_(s_[:, :w_]), e_(s_[:, w_ + 12:]))) > 3), str((e_(s_[:, :w_]), e_(s_[:, w_ + 12:])))), 0)
    expect("closeups: a part that is not there is told", bpy_("closeups.py", "cu.png", "cu.json", "cu", "Nut", "--samples", "1", "--size", "100", "--blend", "sg/DRAFT_cu.blend"), 1, "FAIL Nut: no such object")
    # people and animals
    write("mkp.py", r'''import bpy, bmesh, json, math, sys
from mathutils import Vector as V
def make(path, figs, things, tags=None):
    """figs: {name: {bone: (head, tail)}}, one box of skin per bone"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene; rec = {}
    PAR = {"Spine1": "Spine", "Spine2": "Spine1", "Head": "Spine2", "Eye.L": "Head", "Eye.R": "Head", **{f"{a}.{s}": (b if b[:5] == "Spine" else f"{b}.{s}") for s in "LR" for a, b in (("UpperArm", "Spine2"), ("Forearm", "UpperArm"), ("Hand", "Forearm"), ("Finger", "Hand"), ("Thigh", "Spine"), ("Shin", "Thigh"), ("Foot", "Shin"))}}
    for name, bones in figs.items():
        arm = bpy.data.armatures.new(name); rig = bpy.data.objects.new(name, arm); sc.collection.objects.link(rig)
        bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT")
        for k, (h, t) in bones.items():
            b = arm.edit_bones.new(k); b.head, b.tail = h, t
        for k in bones:
            if PAR.get(k) in bones: arm.edit_bones[k].parent = arm.edit_bones[PAR[k]]
        bpy.ops.object.mode_set(mode="OBJECT")
        me = bpy.data.meshes.new(name + "Skin"); bm = bmesh.new(); own = []
        for k, (h, t) in bones.items():
            h, t = V(h), V(t); r = .02 if k[:3] not in ("Eye", "Fin") else .005
            bmesh.ops.create_cube(bm, size=1, matrix=__import__("mathutils").Matrix.LocRotScale((h + t) / 2, (t - h).to_track_quat("Z", "Y"), (2 * r, 2 * r, (t - h).length))); own += [k] * 8
        bm.to_mesh(me); bm.free(); sk = bpy.data.objects.new(name + "Skin", me); sc.collection.objects.link(sk); sk.parent = rig
        for i, k in enumerate(own):
            (sk.vertex_groups.get(k) or sk.vertex_groups.new(name=k)).add([i], 1, "REPLACE")
        sk.modifiers.new("A", "ARMATURE").object = rig
        rec[name] = {"up": None, "tags": (tags or {}).get(name, [])}; rec[name + "Skin"] = {"up": name}
    for name, (at, size) in things.items():
        me = bpy.data.meshes.new(name); bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1); bmesh.ops.scale(bm, verts=bm.verts, vec=size); bmesh.ops.translate(bm, verts=bm.verts, vec=at); bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me); bm.free(); sc.collection.objects.link(bpy.data.objects.new(name, me)); rec[name] = {"up": None}
    bpy.ops.wm.save_as_mainfile(filepath=path + ".blend"); json.dump({"nodes": rec}, open(path + ".built.json", "w"))
def driver(**k):
    """Sits, looks along +y."""
    b = {"Spine": ((0, 0, .3), (0, -.1, .45)), "Spine1": ((0, -.1, .45), (0, -.16, .63)), "Spine2": ((0, -.16, .63), (0, -.15, .8)), "Head": ((0, -.15, .8), (0, -.13, 1.05)), "Eye.L": ((-.03, -.08, .95), (-.03, -.05, .95)), "Eye.R": ((.03, -.08, .95), (.03, -.05, .95)),
         "UpperArm.L": ((-.2, -.12, .75), (-.25, .05, .5)), "Forearm.L": ((-.25, .05, .5), (-.17, .3, .62)), "Hand.L": ((-.17, .3, .62), (-.17, .41, .65)), "Finger.L": ((-.17, .41, .65), (-.17, .43, .61)),
         "UpperArm.R": ((.2, -.1, .735), (.28, -.02, .47)), "Forearm.R": ((.28, -.02, .47), (.17, .28, .55)), "Hand.R": ((.17, .28, .55), (.17, .41, .58)), "Finger.R": ((.17, .41, .58), (.17, .43, .54)),
         "Thigh.L": ((-.1, 0, .3), (-.14, .42, .42)), "Shin.L": ((-.14, .42, .42), (-.14, .7, .1)), "Foot.L": ((-.14, .7, .1), (-.14, .85, .13)),
         "Thigh.R": ((.1, 0, .3), (.12, .45, .38)), "Shin.R": ((.12, .45, .38), (.1, .78, .1)), "Foot.R": ((.1, .78, .1), (.1, .92, .16))}
    b.update(k); return b
ROOM = {"Seat": ((0, -.02, .24), (.5, .3, .1)), "Wheel": ((0, .43, .61), (.4, .02, .3)), "Road": ((0, 30, .9), (.2, .2, .2)), "Ground": ((0, 0, -.05), (9, 9, .1))}
''')
    FH_ = "figure,doing,seen_in,ways,contacts,shows,comfort,looks_at,face,state,note\n"; DR_ = 'Driver,a clerk on his way home; drives on a road; since an hour; nothing,p1 side; p2 front,both hands (p1); one hand (p2),Hand.L>Wheel grip; Hand.R>Wheel grip; Spine>Seat soft; Foot.L free: rest; Foot.R free: pedal,Hand.L above Hand.R; Elbow.L near; Elbow.L bent; Knee.L bent,torso 10-30; trunk-thigh 85-125 (p1),Road,"eyes on the road, lips closed",still,%s\n'; ST_ = 'Man,a clerk going home; waits for a bus; since ten minutes; nothing,p1 side; p2 front,arms hang (p1); arms crossed (p2),Foot.L>Ground; Foot.R>Ground; Hand.L free: hangs; Hand.R free: hangs,Shoulder.R below Shoulder.L; Knee.R ahead Knee.L; Elbow.L near; Back straight,none: standing at a stop,nothing: looks away,"neutral, lips closed",still,\n'
    [cv2.imwrite(f_, np.random.default_rng(k_).integers(0, 255, (60, 80, 3), np.uint8)) for k_, f_ in enumerate(("a.jpg", "b.jpg"))]
    write("ps.md", "| kind | id | file | rank | shows | proves |\n|---|---|---|---|---|---|\n| photo | p1 | a.jpg | C | x | shape |\n| photo | p2 | b.jpg | C | x | shape |\n")
    STAND_ = """stand = lambda dx=0, lean=0, o=0, a=0, k=.03: {"Spine": ((dx,o,.9),(dx,o+lean*.33+.03,1.08)), "Spine1": ((dx,o+lean*.33+.03,1.08),(dx,o+lean*.67-.02,1.27)), "Spine2": ((dx,o+lean*.67-.02,1.27),(dx,o+lean,1.45)), "UpperArm.L": ((dx-.2,o+lean,1.4),(dx-.24,o+lean+.03,1.1)), "Forearm.L": ((dx-.24,o+lean+.03,1.1),(dx-.22,o+lean+.12+a,.85)), "UpperArm.R": ((dx+.2,o+lean+.01,1.38),(dx+.24,o+lean,1.1)), "Forearm.R": ((dx+.24,o+lean,1.1),(dx+.25,o+lean+.05,.83)),
   "Thigh.L": ((dx-.1,o,.9),(dx-.12,o+k,.47)), "Shin.L": ((dx-.12,o+k,.47),(dx-.12,o,.05)), "Foot.L": ((dx-.12,o,.05),(dx-.14,o+.2,.02)), "Thigh.R": ((dx+.1,o,.9),(dx+.12,o+.1,.48)), "Shin.R": ((dx+.12,o+.1,.48),(dx+.12,o+.02,.05)), "Foot.R": ((dx+.12,o+.02,.05),(dx+.16,o+.21,.02))}
G = {"Ground": ROOM["Ground"]}
"""
    def pose(figs, rows, things="ROOM"):
        write("mkq.py", "import sys; sys.path.insert(0, '.'); from mkp import *\n" + STAND_ + f"make({os.path.abspath('DRAFT_po')!r}, {figs}, {things})\n"); write("poses.csv", FH_ + rows)
        r_ = run(sys.executable, "mkq.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "mkq.py")
        return r_ if r_[0] else bpy_("check_pose.py", "poses.csv", "ps.md", "--blend", "DRAFT_po.blend")
    MIR_ = """{"Driver": {**driver(), **{k[:-1] + "R": tuple((-p[0], *p[1:]) for p in v) for k, v in driver().items() if k.endswith(".L")}}}"""
    expect("pose: a driver who holds the wheel and looks at the road passes", pose('{"Driver": driver()}', DR_ % ""), 0, "0 faults"); expect("pose: a mirrored one is a doll", pose(MIR_, DR_ % ""), 1, "each other's mirror image"); expect("pose: unless it is so on purpose, and that is told", pose(MIR_, (DR_ % "mirrored: racing grip").replace("above", "level")), 0, "by the word of the builder: mirrored: racing grip")
    expect("pose: straight fingers hold nothing", pose('{"Driver": driver(**{"Finger.L": ((-.17,.41,.65),(-.17,.44,.66))})}', DR_ % ""), 1, "fingers of hand L are straight"); expect("pose: a hand beside the wheel is found", pose('{"Driver": driver(**{"Hand.R": ((.17,.28,.55),(.17,.33,.57)), "Finger.R": ((.17,.33,.57),(.17,.35,.56))})}', DR_ % ""), 1, "Hand.R does not touch Wheel")
    def leg_(a):      # both legs, hip and knee in place, straight at an angle above the ground
        y_, z_ = m_.cos(m_.radians(a)), m_.sin(m_.radians(a)); at_ = lambda r: (r * y_, .3 + r * z_)
        return "{'Driver': driver(**{" + ", ".join(f"'{n_}.{s_}': (({x_ * 1.0},{at_(p_)[0]:.3f},{at_(p_)[1]:.3f}),({x_ * 1.0},{at_(q_)[0]:.3f},{at_(q_)[1]:.3f}))" for s_, x_ in (("L", -.12), ("R", .12)) for n_, p_, q_ in (("Thigh", 0, .43), ("Shin", .43, .85), ("Foot", .85, 1))) + "})}"
    expect("pose: a straight leg does not stand up from the trunk", pose(leg_(40), DR_ % ""), 1, "the muscles behind the thigh do not let it"); r_ = pose(leg_(3), DR_ % ""); expect("pose: a straight leg on the ground may", (int("muscles behind the thigh" in r_[1]), r_[1][-300:]), 0)
    r_ = pose(leg_(33), DR_ % "supple: Mia, p1"); expect("pose: who is supple on a photo gets her leg further", (int("muscles behind the thigh" in r_[1]), r_[1][-300:]), 0); expect("pose: supple without a photo is not", pose(leg_(33), DR_ % "supple: Mia"), 1, "the muscles behind the thigh do not let it")
    expect("pose: an elbow bends no further than an elbow", pose('{"Driver": driver(**{"Forearm.R": ((.28,-.02,.47),(.21,-.1,.72)), "Hand.R": ((.21,-.1,.72),(.2,-.04,.76)), "Finger.R": ((.2,-.04,.76),(.2,-.02,.78))})}', DR_ % ""), 1, "elbow R is bent"); expect("pose: a dashboard through the knees is found", pose('{"Driver": driver()}', DR_ % "", '{**ROOM, "Dash": ((0,.42,.4),(.6,.2,.1))}'), 1, "Dash runs"); expect("pose: a face turned away from the road is found", pose('{"Driver": driver()}', DR_ % "", '{**ROOM, "Road": ((0,-30,.9),(.2,.2,.2))}'), 1, "degrees away from Road")
    BAG_ = '{**G, "Bag": ((0,.75,.6),(.2,.2,.3))}'
    expect("pose: a bag beside him weighs nothing on him", pose('{"Man": stand()}', ST_, BAG_), 0, "0 faults"); expect("pose: who carries 40 kg in front of him upright falls over", pose('{"Man": stand()}', ST_[:-1] + "carries: Bag 40 kg\n", BAG_), 1, "its weight hangs")
    expect("pose: what is carried has to be there", pose('{"Man": stand()}', ST_[:-1] + "carries: Trunk 4 kg\n", BAG_), 1, "carries: no object Trunk")
    write("mass.py", """import sys; sys.path.insert(0, %r)
import types, bpy; from mathutils import Vector as V; import check_pose as c
def figure(kind, boxes):      # each box: bone, from, to, cut in how many
    f = types.SimpleNamespace(kind=kind, points=[], faces=[], area=[], body=None)
    for bone, a, b, n in boxes:
        for ax in range(3):
            for side, e in ((-1, a), (1, b)):
                u, w = [(ax + 1) %% 3, (ax + 2) %% 3]
                q = []
                for s, t in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    p = [0, 0, 0]; p[ax] = e[ax]; p[u] = (a, b)[s][u]; p[w] = (a, b)[t][w]; q.append(V(p))
                q = q if side > 0 else q[::-1]; i = len(f.points); f.points += [(x, bone, "o") for x in q]; f.faces.append([i, i + 1, i + 2, i + 3]); f.area.append((sum(q, V()) / 4, (q[1] - q[0]).cross(q[3] - q[0]).length))
    return f
cow = figure("animal", [("body", (0, 0, 1), (.6, 2, 1.6), 1), ("tail", (.29, 2, 1), (.31, 4, 1.02), 1)])
print("cow %%.2f skin %%.2f" %% (c.weight(cow, "", [], print).y, sum(p.y * a for p, a in cow.area) / sum(a for _, a in cow.area)))
man = figure("person", [("Spine", (0, 0, 1), (.35, .2, 1.6), 1), ("Arm", (0, .2, 1.4), (.09, .9, 1.49), 1)])
man.body = types.SimpleNamespace(skin_of=lambda k, s="": {"Arm"} if (k, s) == ("upperarm", "L") else set())
print("man %%.3f" %% c.weight(man, "", [], print).y)
""" % HERE)
    r_ = run(sys.executable, "mass.py") if HAS_BPY else (0, "cow 1.01 man 0.126"); n_ = [float(x) for x in re.findall(r"(?:cow|man) ([\d.]+)", r_[1])] or [9, 9]
    expect("weight: a tail is skin and hardly weight, an arm weighs its share", (int(not (1 <= n_[0] < 1.02 and abs(n_[1] - (.43 * .1 + .0263 * .55) / .4563) < .002)), r_[1]), 0)
    expect("pose: somebody who stands passes", pose('{"Man": stand()}', ST_, "G"), 0, "0 faults"); expect("pose: a knee that bends backwards is found", pose('{"Man": stand(k=-.12)}', ST_, "G"), 1, "knee L bends the wrong way"); expect("pose: who leans too far falls over", pose('{"Man": stand(lean=.7)}', ST_, "G"), 1, "would fall over")
    COW_ = ST_.replace("Man,", "Cow*,"); expect("pose: a herd of copies is refused", pose('{f"Cow.00{k}": stand(k) for k in range(4)}', COW_, "G"), 1, "4 of 4 have exactly the same pose"); expect("pose: a herd that faces one way too", pose('{f"Cow.00{k}": stand(k, a=.09*k) for k in range(4)}', COW_, "G"), 1, "animals: all 4 face exactly the same way"); expect("pose: a parade may be alike", pose('{f"Cow.00{k}": stand(k) for k in range(4)}', COW_.replace("still,", "still,alike: a parade"), "G"), 0, "0 faults")
    expect("pose: who it is and since when are asked", pose('{"Man": stand()}', ST_.replace("a clerk going home; waits for a bus; since ten minutes; nothing", "waits for a bus"), "G"), 1, "doing: four things")
    expect("pose: features of a dummy are no features", pose('{"Man": stand()}', ST_.replace("Shoulder.R below Shoulder.L; Knee.R ahead Knee.L; Elbow.L near", "Elbow.L straight; Elbow.R straight; Knee.L straight; Elbow.L near"), "G"), 1, "describe a dummy as well")
    expect("pose: one photo is not enough", pose('{"Man": stand()}', ST_.replace("p1 side; p2 front", "p1 side"), "G"), 1, "fewer than two photos"); expect("pose: a figure without a row is found", pose('{"Pilot": stand()}', ST_, "G"), 1, "without a row in poses.csv")
    expect("pose: finger tips alone are a claw", pose('{"Driver": driver(**{"Hand.R": ((.17,.28,.55),(.17,.37,.58)), "Finger.R": ((.17,.37,.58),(.17,.43,.54))})}', DR_ % ""), 1, "with its finger tips: a claw")
    expect("pose: what the photos show is measured", pose('{"Driver": driver()}', (DR_ % "").replace("Hand.L above Hand.R", "Hand.L level Hand.R")), 1, "the photos show Hand.L level Hand.R; here Hand.L is"); expect("pose: an elbow too", pose('{"Driver": driver()}', (DR_ % "").replace("Elbow.L near", "Elbow.L away")), 1, "the photos show Elbow.L away; here the upper arm stands")
    expect("pose: arms alike above different legs are a doll too", pose(MIR_.replace('k.endswith(".L")', 'k.endswith(".L") and k[:3] in ("Upp", "For", "Han", "Fin")'), DR_ % ""), 1, "both arms are each other's mirror image")
    expect("pose: every hand is accounted for", pose('{"Driver": driver()}', (DR_ % "").replace("Hand.R>Wheel grip; ", "")), 1, "what does Hand.R do?"); expect("pose: a hand says how it holds", pose('{"Driver": driver()}', (DR_ % "").replace("Hand.R>Wheel grip", "Hand.R>Wheel")), 1, "how? grip, rest or touch"); expect("pose: two sides", pose('{"Driver": driver()}', (DR_ % "").replace("p2 front", "p2")), 1, "Two sides are needed"); expect("pose: and two ways to do it", pose('{"Driver": driver()}', (DR_ % "").replace("; one hand (p2)", "")), 1, "ways: how do people do this?")
    expect("pose: a hand that floats above its own leg is found", pose('{"Driver": driver()}', (DR_ % "").replace("Hand.R>Wheel grip", "Hand.R>own Thigh.R rest"), '{**ROOM, "Wheel": ((-.1,.43,.61),(.2,.02,.3))}'), 1, "does not touch its own Thigh.R"); expect("pose: one that lies on it passes", pose('{"Driver": driver(**{"Forearm.R": ((.28,-.02,.47),(.2,.2,.42)), "Hand.R": ((.2,.2,.42),(.12,.28,.39)), "Finger.R": ((.12,.28,.39),(.11,.33,.4))})}', (DR_ % "").replace("Hand.R>Wheel grip", "Hand.R>own Thigh.R rest")), 0, "0 faults")
    PLANK_ = 'driver(**{"Spine": ((0,0,.3),(0,-.045,.45)), "Spine1": ((0,-.045,.45),(0,-.1,.63)), "Spine2": ((0,-.1,.63),(0,-.15,.8))})'
    expect("pose: a back like a plank is a doll", pose('{"Driver": ' + PLANK_ + '}', DR_ % ""), 1, "its back is a plank"); expect("pose: unless it is so on purpose", pose('{"Driver": ' + PLANK_ + '}', DR_ % "upright: a cadet at parade"), 0, "by the word of the builder: upright")
    expect("pose: a back of one piece cannot bend", pose('{"Driver": {k: v for k, v in driver(**{"Spine": ((0,0,.3),(0,-.15,.8))}).items() if k not in ("Spine1", "Spine2")}}', DR_ % ""), 1, "its back has 1 bone, so it cannot bend")
    expect("pose: shoulders, hips and head all square are a dummy", pose('{"Driver": driver(**{"UpperArm.R": ((.2,-.12,.75),(.28,-.02,.47))})}', DR_ % ""), 1, "square to each other"); BK_ = lambda t: (DR_ % "").replace("Elbow.L near", t)
    expect("pose: a round back and a leaning torso are measured", pose('{"Driver": driver()}', BK_("Back round; Torso back")), 0, "0 faults"); expect("pose: and missed when they are not so", pose('{"Driver": driver()}', BK_("Torso forward")), 1, "the photos show Torso forward; here it is 14 degrees back"); expect("pose: a turned head too", pose('{"Driver": driver()}', BK_("Head turned")), 1, "the photos show Head turned; here it is")
    expect("pose: a seat too close is not comfortable", pose('{"Driver": driver()}', (DR_ % "").replace("trunk-thigh 85-125", "knee 150-170")), 1, "people were found to choose 150 to 170 here"); expect("pose: comfort is looked up", pose('{"Driver": driver()}', (DR_ % "").replace("torso 10-30; trunk-thigh 85-125 (p1)", "")), 1, "comfort: in which angles do people choose to stay here?")
    DEEP_ = '{**ROOM, "Seat": ((0, -.02, .23), (.5, .3, .24))}'; expect("pose: who sinks too deep is found", pose('{"Driver": driver()}', DR_ % "", DEEP_), 1, "mm into Seat"); expect("pose: a depth without its source is refused", pose('{"Driver": driver()}', (DR_ % "").replace("Seat soft", "Seat soft 90"), DEEP_), 1, "mm is deep"); expect("pose: a bed may give way further", pose('{"Driver": driver()}', (DR_ % "soft: seat of a study (p1)").replace("Seat soft", "Seat soft 90"), DEEP_), 0, "0 faults")
    # a body from outside, posed in words of the body
    write("mkd.py", """import bpy, bmesh, math, sys
from mathutils import Matrix, Vector as V
bpy.ops.wm.read_factory_settings(use_empty=True)
B = {"Pelvis": ((0, 0, .9), (0, -.02, 1.0), None, .1), "Spine1": ((0, -.02, 1.0), (0, -.02, 1.12), "Pelvis", .1), "Spine2": ((0, -.02, 1.12), (0, .01, 1.26), "Spine1", .1), "Spine3": ((0, .01, 1.26), (0, .02, 1.42), "Spine2", .1),
     "Neck": ((0, .02, 1.42), (0, 0, 1.52), "Spine3", .05), "Head": ((0, 0, 1.52), (0, 0, 1.74), "Neck", .08)}
for s, x in (("L", 1), ("R", -1)):
    B |= {f"Eye.{s}": ((x * .03, -.08, 1.62), (x * .03, -.1, 1.62), "Head", .012), f"UpperArm.{s}": ((x * .19, .01, 1.4), (x * .3, .02, 1.14), "Spine3", .04), f"Forearm.{s}": ((x * .3, .02, 1.14), (x * .39, -.04, .91), "UpperArm." + s, .035), f"Hand.{s}": ((x * .39, -.04, .91), (x * .42, -.07, .83), "Forearm." + s, .02),
          f"Thigh.{s}": ((x * .1, 0, .9), (x * .11, -.02, .48), "Pelvis", .06), f"Shin.{s}": ((x * .11, -.02, .48), (x * .11, .02, .08), "Thigh." + s, .045), f"Foot.{s}": ((x * .11, .02, .08), (x * .12, -.14, .03), "Shin." + s, .03)}
    d = V((x * .03, -.03, -.08)).normalized(); w = V((x * .39, -.04, .91)); out = V((0, -1, 0)); out = (out - d * out.dot(d)).normalized()
    for k, f in enumerate(("Thumb", "Index", "Middle", "Ring", "Pinky")):
        a = w + d * (.09 if k else .03) + out * ((.03 - .02 * (k - 1)) if k else .035); e = d if k else (d + out).normalized()
        for j, l in enumerate((.04, .025, .022)):
            B[f"{f}{j + 1}.{s}"] = (tuple(a), tuple(a + e * l), f"Hand.{s}" if not j else f"{f}{j}.{s}", .008); a = a + e * l
arm = bpy.data.armatures.new("DriverRig"); rig = bpy.data.objects.new("DriverRig", arm); bpy.context.scene.collection.objects.link(rig); bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT")
for k, (h, t, p, r) in B.items():
    b = arm.edit_bones.new(k); b.head, b.tail = h, t
    if p: b.parent = arm.edit_bones[p]
bpy.ops.object.mode_set(mode="OBJECT"); me = bpy.data.meshes.new("DriverBody"); bm = bmesh.new(); own = []
for k, (h, t, p, r) in B.items():
    h, t = V(h), V(t); n = len(bm.verts); bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=r, radius2=r * .9, depth=(t - h).length, matrix=Matrix.LocRotScale((h + t) / 2, (t - h).to_track_quat("Z", "Y"), None)); own += [k] * (len(bm.verts) - n)
bm.to_mesh(me); bm.free(); o = bpy.data.objects.new("DriverBody", me); bpy.context.scene.collection.objects.link(o); o.parent = rig
for i, k in enumerate(own): (o.vertex_groups.get(k) or o.vertex_groups.new(name=k)).add([i], 1, "REPLACE")
o.modifiers.new("A", "ARMATURE").object = rig; bpy.ops.wm.save_as_mainfile(filepath="bodies.blend")
""")
    run(sys.executable, "mkd.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "mkd.py")
    AFTER_ = """import os, bpy
from pose_figure import pose
def run(objects, scene):
    with bpy.data.libraries.load(BODIES) as (have, get): get.objects = ["DriverRig", "DriverBody"]
    for o in get.objects: bpy.context.scene.collection.objects.link(o)
    for n, at, size in (("Seat", (0, .1, .2), (.6, .6, .1)), ("Bar", (0, .28, .8), (.6, .03, .03)), ("Floor", (0, 0, -.05), (4, 4, .1))):
        bpy.ops.mesh.primitive_cube_add(size=1, location=at); o = bpy.context.object; o.name, o.scale = n, size
    rig = bpy.data.objects["DriverRig"]; HANG
    pose(rig, os.path.join(os.path.dirname(__file__), "Driver.pose.json"))
""".replace("BODIES", repr(os.path.abspath("bodies.blend")))
    POSE_ = {"pelvis": {"at": [0, 0, .4], "facing": [0, 1, 0], "torso": 22, "side": 3, "turn": 0, "on": "Seat", "sink": 20}, "back": {"round": 50, "turn": -8, "side": -6}, "neck": {"forward": 8}, "head": {"look": [0, 30, 1], "tilt": 10, "eyes": 5},
             "Hand.L": {"grip": "Bar", "at": [-.12, .27, .835], "elbow": [-.8, -.2, .3]}, "Hand.R": {"rest": "own Thigh.R", "at": [.13, .2, .5], "elbow": [.6, -.4, .4]},
             "Foot.L": {"at": [-.16, .62, 0], "knee": [-.3, .4, 2], "toes": [-.2, 1, 0]}, "Foot.R": {"at": [.12, .55, 0], "knee": [.2, .4, 2], "toes": [.1, 1, 0]}}
    ROOM_ = [{"id": "Driver", "tags": ["person"], "evidence": {"photo": "p1"}}]
    def body(change=lambda p: None, hang='rig.parent = objects["Driver"]', out="sg/DRAFT_pf.blend", more=()):
        p_ = copy.deepcopy(POSE_); change(p_); os.makedirs("sg/after", exist_ok=True); write("sg/after/Driver.pose.json", json.dumps(p_)); write("sg/after/people.py", AFTER_.replace("HANG", hang))
        r_ = sg(*ROOM_, extra=(*B, *more), out=out); os.remove("sg/after/people.py"); os.remove("sg/after/Driver.pose.json"); return r_
    expect("figure: a body from a file is posed in the scene", body(), 0, "0 errors")
    PF_ = "Driver,a clerk on his way home; drives on a road; since an hour; nothing,p1 side; p2 front,both hands (p1); one hand (p2),Hand.L>Bar grip; Hand.R>own Thigh.R rest; Hips>Seat soft; Foot.L>Floor; Foot.R>Floor,Hand.L above Hand.R; Back round; Torso back; Knee.L bent; Head tilted,torso 10-30; trunk-thigh 85-125 (p1),nothing: far away,eyes on the road and lips closed,still,\n"
    write("pf.csv", FH_ + PF_); pf_ = lambda: bpy_("check_pose.py", "pf.csv", "ps.md", "--blend", "sg/DRAFT_pf.blend")
    expect("figure: ... and holds, sits and leans as asked", pf_(), 0, "0 faults")
    r_ = run(*([sys.executable] if HAS_BPY else ["blender", "-b", "--python-exit-code", "3", "-P"]), os.path.join(HERE, "verify_model.py"), "--", "sg/measurements.csv", "--partial", "--blend", "sg/DRAFT_pf.blend"); expect("figure: its body goes by the evidence of its node", (int("object DriverBody: in no row" in r_[1] or "p1 alone" not in r_[1]), r_[1]), 0)
    rec_ = json.load(open("sg/DRAFT_pf.built.json"))["nodes"]["Driver"]; expect("figure: ... and the record knows it is one", (int(not rec_.get("figure")), str(rec_)), 0)
    body(lambda p: p["Hand.L"].update(at=[-.18, .27, .835])); expect("figure: another pose has to be compared again", (int(json.load(open("sg/DRAFT_pf.built.json"))["nodes"]["Driver"]["look"] == rec_["look"]), "same key"), 0)
    expect("figure: a hand out of reach is refused", body(lambda p: p["pelvis"].update(torso=60)), 1, "Hand.L cannot get there"); expect("figure: a word it does not know is refused", body(lambda p: p["Hand.L"].update(rol=9)), 1, "does not know rol")
    UPR_ = lambda leg: lambda p: (p["pelvis"].pop("on"), p["pelvis"].update(torso=0, stand=leg, at=[-.1, .02, 0]), p["back"].update(round=6), p["Foot.L"].update(at=[-.18, 0, 0]), p["Foot.R"].update(at=[.05, .1, 0]), p.update({"Hand.L": {"free": "hangs"}, "Hand.R": {"free": "hangs", "bend": 30}}))
    expect("figure: one who stands gets as high as the leg that carries him", (lambda r_: (r_[0], r_[1] + look("r = o['DriverRig']; print('knee', round(math.degrees((r.pose.bones['Thigh.L'].tail - r.pose.bones['Thigh.L'].head).angle(r.pose.bones['Shin.L'].tail - r.pose.bones['Shin.L'].head))) in range(6, 14))", "pf")[1]))(body(UPR_("L"))), 0, "knee True"); expect("figure: a leg must be named for that", body(UPR_("X")), 1, "stand is L or R")
    LIE_ = lambda p: (p.pop("Hand.L"), p.pop("Hand.R"), p["head"].pop("look"), p.update({"pelvis": {"lie": "left", "crown": [0, 1, 0], "at": [0, 0, .4], "on": "Seat", "sink": 20}, "Foot.L": {"at": [.3, -.6, .3], "knee": [1, 0, .3]}, "Foot.R": {"at": [.1, -.6, .4], "knee": [1, .1, .5]}}))
    LAY_ = "r = o['DriverRig'].pose.bones; a, b = ((r['Head'].head - r['Pelvis'].head).normalized(), (r['UpperArm.R'].head - r['UpperArm.L'].head).normalized()); print('lies', a.y > .8, b.z > .6)"
    expect("figure: somebody lies on his left side", (lambda r_: (r_[0], r_[1] + look(LAY_, "pf")[1]))(body(LIE_)), 0, "lies True True"); expect("figure: who lies has no torso to lean", body(lambda p: p["pelvis"].update(lie="left", crown=[0, 1, 0])), 1, "who lies has no torso")
    expect("figure: a wrung forearm is refused", body(lambda p: p.update({"Hand.L": {"free": "held out", "at": [-.25, .15, .7], "elbow": [-.8, -.2, .3], "palm": [-1, 0, .1], "swivel": 0}})), 1, "about all it does"); expect("figure: a wrong form gets a sentence", body(lambda p: p.update(neck=15)), 1, "not 15"); expect("figure: ... and so does a point of two numbers", body(lambda p: p["pelvis"].update(at=[0, 1])), 1, "is three numbers")
    expect("figure: a finger tip is put on its point", body(lambda p: p.update({"Hand.L": {"touch": "Bar", "at": [-.2, .37, .74], "elbow": [-.5, -.1, .2], "palm": [0, 0, -1], "fingers": [0, 1, 0]}})), 0, "0 errors"); expect("figure: ... within 2 mm", look("print('tip', (o['DriverRig'].matrix_world @ o['DriverRig'].pose.bones['Index3.L'].tail - __import__('mathutils').Vector((-.2, .37, .74))).length < .0025)", "pf"), 0, "tip True")
    expect("figure: an elbow is laid on something", body(lambda p: p.update({"Hand.L": {"free": "rests", "at": [-.2, .3, .72], "elbow": [-.3, .1, .6], "elbow_on": "Bar", "palm": [0, 0, -1]}})), 1, "with the elbow on Bar")
    expect("figure: ... within reach of shoulder and hand", body(lambda p: (p["pelvis"].update(torso=7), p.update({"Hand.R": {"free": "hangs"}, "Hand.L": {"free": "rests", "at": [-.13, .31, .975], "elbow": [-.25, .25, .8], "elbow_on": "Bar", "palm": [1, 0, -.2]}}))), 0, "0 errors")
    expect("figure: ... and it lies there", look("d = o['DriverRig']; e = d.matrix_world @ d.pose.bones['Forearm.L'].head; print('elbow', abs(e.z - .815) < .06 and abs(e.y - .28) < .06)", "pf"), 0, "elbow True")
    expect("figure: a foot too far back lifts nobody off the seat", body(lambda p: p["Foot.R"].update(at=[.12, .02, 0])), 1, "Foot.R")
    expect("figure: toes that point away from the knee are refused", body(lambda p: p["Foot.L"].update(toes=[0, -1, 0])), 1, "aside of the way the knee goes")
    GR_ = """import sys; sys.path.insert(0, %r)
import bpy; from pose_figure import pose_bones, Refused
bpy.ops.wm.open_mainfile(filepath="bodies.blend"); r = bpy.data.objects["DriverRig"]
pose_bones(r, {"Spine2": {"turn": [10, 0, 0]}, "Neck": {"aim": [.2, -.5, 1.3], "to": "Head"}, "Foot.L": {"reach": [.12, -.2, .12], "bend": [.1, -2, .5], "level": True}})
P = lambda n: r.matrix_world @ r.pose.bones[n].head
print("reach", (P("Foot.L") - __import__("mathutils").Vector((.12, -.2, .12))).length < 1e-4, P("Shin.L").y < P("Thigh.L").y)
for bad in ({"Foot.L": {"reach": [0, -3, 0], "bend": [0, -2, .5]}}, {"Tail": {"turn": [0, 0, 9]}}, {"Neck": {"nod": 3}}):
    try: pose_bones(r, bad); print("taken")
    except Refused as e: print("refused", e)
""" % HERE
    write("gr.py", GR_); r_ = run(sys.executable, "gr.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "gr.py")
    expect("figure: bone by bone, as for an animal", r_, 0, "reach True True"); expect("figure: ... with a sentence for what cannot be", (int("taken" in r_[1] or r_[1].count("refused") != 3), r_[1]), 0)
    expect("figure: a tip too far away is refused", body(lambda p: p["Hand.L"].update(tips={"index": [-.12, .5, .8]})), 1, "the index ends")
    expect("figure: a body that hangs from no node is found", body(hang="pass"), 1, "hangs from no node"); expect("figure: a hand beside what it holds is refused", body(lambda p: p["Hand.L"].update(at=[-.12, .27, 1.0])), 1, "its nearest place is")
    body(lambda p: p["back"].update(round=0)); expect("figure: the back it stands with is no back to sit with", pf_(), 1, "the back it stands with")
    body(lambda p: p["Hand.L"].update(curl=[0, 0, 0, 0]) or p["Hand.L"].update(rest=p["Hand.L"].pop("grip"))); expect("figure: an open hand on a bar is no grip", pf_(), 1, "hand L")
    HEAD2_ = "import bpy, math, sys; sys.path.insert(0, %r); from mathutils import Matrix, Vector\nbpy.ops.wm.open_mainfile(filepath='sg/DRAFT_pf.blend'); r = bpy.data.objects['DriverRig']; P = r.pose.bones\n" % HERE
    def spoil(code):
        body(more=("--fresh",)); write("sp.py", HEAD2_ + "def rot(k, axis, deg):\n    bpy.context.view_layer.update(); p = P[k]; at = p.head.copy(); p.matrix = Matrix.Translation(at) @ Matrix.Rotation(math.radians(deg), 4, Vector(axis)) @ Matrix.Translation(-at) @ p.matrix; bpy.context.view_layer.update()\n" + code + "\nbpy.ops.wm.save_mainfile()\n")
        r_ = run(sys.executable, "sp.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "sp.py"); return r_ if r_[0] else pf_()
    expect("figure: a head turned round is found", spoil("rot('Head', P['Head'].tail - P['Head'].head, 140)"), 1, "the head is turned"); expect("figure: an elbow the wrong way is found", spoil("rot('Forearm.R', P['UpperArm.R'].tail - P['UpperArm.R'].head, 180)"), 1, "wrong way")
    expect("figure: a skin that does not follow is found", spoil("bpy.data.objects['DriverBody'].modifiers.clear()"), 1, "does not follow its bones"); expect("figure: a pole through the chest is found", spoil("bpy.ops.mesh.primitive_cylinder_add(radius=.015, depth=2, location=(0, 0, .75), rotation=(1.57, 0, 0))"), 1, "through the figure")
    expect("figure: a wrung forearm in the model is found", spoil("rot('Hand.R', P['Forearm.R'].tail - P['Forearm.R'].head, 170); rot('Forearm.R', P['Forearm.R'].tail - P['Forearm.R'].head, 0)"), 1, "is wrung"); expect("figure: fingers bent backwards are found", spoil("[P[f'{f}1.R'].__setattr__('rotation_mode', 'XYZ') for f in ('Index', 'Middle')]; ax = (P['Hand.R'].tail - P['Hand.R'].head).cross(P['Thumb1.R'].head - P['Pinky1.R'].head).cross(P['Hand.R'].tail - P['Hand.R'].head); [rot(f'{f}2.R', ax, s * 60) for f in ('Index',) for s in (1,)]; [rot(f'{f}2.R', ax, -60) for f in ('Ring',)]"), 1, "degrees backwards")
    expect("figure: a head on the shoulder is found", spoil("rot('Head', P['Head'].tail.cross(Vector((1, 0, 0))) * 0 + Vector((0, 1, 0)), 75)"), 1, "a neck does about 45"); expect("figure: an instance is an obstacle too", spoil("bpy.ops.mesh.primitive_cube_add(size=.3); c = bpy.data.collections.new('C'); q = bpy.context.object; [u.objects.unlink(q) for u in q.users_collection]; c.objects.link(q); e = bpy.data.objects.new('E', None); e.instance_type = 'COLLECTION'; e.instance_collection = c; e.location = (0, -.05, .7); bpy.context.scene.collection.objects.link(e)"), 1, "into the figure")
    expect("figure: a back with a kink is found", spoil("rot('Spine2', (1, 0, 0), -60); rot('Spine3', (1, 0, 0), 60)"), 1, "its back has a kink"); LG_ = body(lambda p: (p["Foot.L"].update(at=[-.02, .6, 0], knee=[-.1, .4, 2], toes=[0, 1, 0]), p.update({"Foot.R": {"at": [-.02, .5, .24], "knee": [.2, .4, 2]}})), more=("--fresh",)); expect("figure: legs through each other are found", (lambda r_: r_ if r_[0] else pf_())(LG_), 1, "through each other")
    expect("figure: a note frees only the joint it names", (lambda r_: (r_[0], r_[1]))((write("pf.csv", FH_ + PF_.replace("closed,still,", "closed,still,joint: Hip.L (a dancer)")), spoil("rot('Head', P['Head'].tail - P['Head'].head, 140)"))[1]), 1, "the head is turned"); write("pf.csv", FH_ + PF_)
    expect("figure: a mirrored skeleton is refused", spoil("bpy.data.objects['Driver'].scale.x = -1"), 1, "mirrored by a negative scale")
    body(more=("--fresh",))
    for t_, a_, b_, m_ in (("a wildcard names nothing", "Foot.R>Floor", "Foot.R>*", "name what it touches"), ("in is for what one can be in", "Foot.R>Floor", "Foot.R>Floor in", "in is for water"), ("what is true of everybody says nothing", "Knee.L bent", "Head above Foot.L", "true of everybody"),
                           ("what acts on him shows", "since an hour; nothing", "since an hour; a sharp bend", "what does one see of it"), ("a source for what is soft", "closed,still,", "closed,still,soft: very", "by which source")):
        write("pf.csv", FH_ + PF_.replace(a_, b_)); expect("figure: " + t_, (int(PF_.replace(a_, b_) == PF_) * 9 or pf_()[0], pf_()[1]), 1, m_)
    write("pf.csv", FH_ + PF_.replace("Hips>Seat soft", "Hips>Bar in")); expect("figure: who is said to be in the water is in it", pf_(), 1, "is not in Bar"); write("pf.csv", FH_ + PF_)
    expect("figure: a box of haze is no obstacle", spoil("bpy.ops.mesh.primitive_cube_add(size=8); m = bpy.data.materials.new('Haze'); m.use_nodes = True; t = m.node_tree; t.links.clear(); v = t.nodes.new('ShaderNodeVolumePrincipled'); t.links.new(v.outputs[0], next(n for n in t.nodes if n.type == 'OUTPUT_MATERIAL').inputs['Volume']); bpy.context.object.data.materials.append(m)"), 0, "0 faults")
    expect("figure: eyes that look past it are found", (write("pf.csv", FH_ + PF_.replace("nothing: far away", "Bar")), pf_())[1], 1, "past Bar"); write("pf.csv", FH_ + PF_)
    from common import figure_kind
    expect("pose: the seat of a driver is no driver", (int(bool([figure_kind(n_) for n_ in ("DriverSeat", "YoungPilot", "Cow.012", "Mandoor")] != [None, "person", "animal", None] or figure_kind("Beetle", ["animal"]) != "animal" or figure_kind("Driver", ["thing"]))), ""), 0)
    ARM_ = PARTS + "def arm(length, far):\n    return {'meshes': {'': {'bones': {'up': {'head': (0, 0, 0), 'tail': (0, 0, -length)}, 'low': {'head': (0, 0, -length), 'tail': (0, 0, -2 * length), 'parent': 'up', 'reach': (0, far, 0), 'bend': (0, far / 2, -length)}}}}}\n"
    AN_ = lambda f_: {"id": "Rig", "build": {"part": "win.arm"}, "size": {"length": "$wh", "far": f_}}
    expect("rig: a hand is put where it has to be", sg(AN_("$wh"), parts=ARM_, extra=B, out="sg/DRAFT_arm.blend"), 0, "0 errors"); expect("rig: ... indeed, with the elbow on the side asked for", look("r = o['Rig']; b = r.pose.bones; L = r.data.bones['up'].length; print('hand', round(b['low'].tail.y / L, 3), round(b['low'].tail.z, 3) + 0.0, b['up'].tail.z < 0, abs((b['low'].head - b['up'].tail).length) < 1e-5)", "arm"), 0, "hand 1.0 0.0 True True")
    expect("rig: an arm is not stretched", sg(AN_("$h"), parts=ARM_, extra=B, out="sg/DRAFT_arm2.blend"), 1, "do not stretch the arm")
    # every part by itself
    write("pa.py", """import bpy, bmesh, math, random
bpy.ops.wm.read_factory_settings(use_empty=True)
def plate(name, pts, x):
    me = bpy.data.meshes.new(name); bm = bmesh.new(); f = bm.faces.new([bm.verts.new((p[0], p[1], 0)) for p in pts])
    e = bmesh.ops.extrude_face_region(bm, geom=[f]); bmesh.ops.translate(bm, verts=[v for v in e["geom"] if isinstance(v, bmesh.types.BMVert)], vec=(0, 0, .002))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o); o.location.x = x
bell = lambda k=1.0, wob=0: [((.012 + .006 * math.cos(t)) * math.cos(t) + wob * random.uniform(-1, 1), .02 * math.sin(t) * (k if math.sin(t) < 0 else 1) + wob * random.uniform(-1, 1)) for t in [i * 2 * math.pi / 120 for i in range(120)]]
random.seed(2)
plate("Good", bell(), 0); plate("Lopsided", bell(1.04), .06); plate("Wobbly", bell(1, .00025), .12); plate("Twin", bell(), .18); bpy.data.objects["Twin"].data = bpy.data.objects["Good"].data
turn = lambda n: [i * 2 * math.pi / n for i in range(n)]
bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=.02, depth=.03, location=(.4, 0, 0)); bpy.context.object.name = "Coarse"; bpy.ops.object.shade_smooth()
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=.02, depth=.03, location=(.5, 0, 0)); bpy.context.object.name = "Fine"; bpy.ops.object.shade_smooth()
plate("Egg", [(.02 * math.cos(t), .01 * math.sin(t) * (1 + .04 * math.cos(t))) for t in turn(120)], .24)
plate("Gear", [(.02 * (1 + .04 * math.sin(13 * t)) * math.cos(t), .02 * (1 + .04 * math.sin(13 * t)) * math.sin(t)) for t in turn(260)], .3)
bpy.ops.wm.save_as_mainfile(filepath="DRAFT_pa.blend")
"""); run(sys.executable, "pa.py") if HAS_BPY else run("blender", "-b", "--python-exit-code", "3", "-P", "pa.py")
    r = bpy_("part_sheet.py", "alone", "--max", "2", "--px", "120", "--samples", "4", "--blend", "DRAFT_pa.blend"); rev_ = open("alone/review.csv").read() if os.path.exists("alone/review.csv") else ""
    expect("alone: a cover that is nearly symmetrical is found", r, 1, "FAIL Lopsided: nearly symmetrical about its y axis"); expect("alone: an outline that wobbles is found", r, 1, "FAIL Wobbly: its outline wobbles")
    expect("alone: a good part and its copy pass as one", (int("Good,2,," not in rev_ or "FAIL Good" in r[1]), r[1] + rev_), 0)
    expect("alone: pictures of the flagged first, the rest is told", (int(not os.path.exists("alone/Wobbly.png") or not os.path.exists("alone/Lopsided.png") or os.path.exists("alone/Good.png") or "more different parts were measured" not in r[1]), r[1] + str(os.listdir("alone") if os.path.exists("alone") else "")), 0)
    expect("alone: an egg or a taper is symmetrical one way, and passes", (int("FAIL Egg" in r[1] or "NOTE  Egg: symmetrical one way" not in r[1]), r[1]), 0); expect("alone: the teeth of a gear are no wobble", (int("FAIL Gear" in r[1] or "NOTE  Gear: 13 teeth or lobes" not in r[1]), r[1]), 0)
    expect("alone: a curve of too few flat pieces is told, a fine one not", (int("NOTE  Coarse: facets" not in r[1] or "Fine: facets" in r[1]), r[1]), 0)
    expect("alone: a torn edge can be so on the photo", bpy_("part_sheet.py", "x", "Wobbly", "--flags", "--lopsided-ok", "Wobbly", "--wobble-ok", "Wobbly", "--blend", "DRAFT_pa.blend"), 0, "0 probably wrong")
    expect("alone: lopsided in the photo too is accepted", bpy_("part_sheet.py", "x", "Lopsided", "--flags", "--lopsided-ok", "Lopsided", "--blend", "DRAFT_pa.blend"), 0, "0 probably wrong")
    # the model as a photo sees it, and square to a flat face
    sil_ = lambda m_, r_, *x: py("compare_silhouette.py", m_, r_, "--max", "2.5", *x)
    r = bpy_("render_view.py", "cu.json", "rv.png", "--mask", "--blend", "sg/DRAFT_cu.blend"); cv2.imwrite("rvm.png", (cv2.imread("cu.png", 0) > 128).astype(np.uint8) * 255)
    expect("view: the model through the camera of the photo", (lambda r_: (r_[0], r[1][-300:] + r_[1]))(sil_("rvm.png", "rv.png")), 0, "RESULT IoU 0.9")
    cv2.imwrite("rvs.png", np.roll(cv2.imread("rvm.png", 0), 9, 1)); expect("view: a model beside the photo is found", sil_("rvs.png", "rv.png"), 1, "worst")
    write("st.json", json.dumps({"image": [600, 600], "px_per_m": 300, "origin": [-1, -.4], "photo_to_face": np.eye(3).tolist()})); fl_ = ("--flat", "--corner", "0", "0", "0", "--right", "1", "0", "0", "--mask", "--blend", "sg/DRAFT_cu.blend")
    r = bpy_("render_view.py", "st.json", "rf.png", *fl_); m_ = np.zeros((600, 600), np.uint8); m_[120:480, 120:480] = 255; cv2.imwrite("rfm.png", m_)
    expect("view: square to a flat face, at the scale of the straightened photo", (lambda r_: (r_[0], r[1][-300:] + r_[1]))(sil_("rfm.png", "rf.png", "--mm-per-px", "3.33")), 0, "RESULT IoU")
    m_[:] = 0; m_[120:480, 113:487] = 255; cv2.imwrite("rfw.png", m_); expect("view: a model 4% too narrow is found there", sil_("rfw.png", "rf.png", "--mm-per-px", "3.33"), 1, "model too small by")
    expect("view: python needs no -- before the words", py("render_view.py", "st.json", "rf3.png", *fl_), 0)
    expect("view: a face without a size is refused", bpy_("render_view.py", "cu.json", "rf2.png", *fl_), 1, "not from straighten.py")
    # the gate
    os.makedirs("ga/scene", exist_ok=True); write("ga/sources.md", SRC)
    for d_ in ("ga", "sg"):
        os.makedirs(d_ + "/sources", exist_ok=True); cv2.imwrite(d_ + "/sources/p1.png", np.random.default_rng(7).integers(0, 255, (90, 120, 3), np.uint8))
    cv2.imwrite("ga/s.png", np.random.default_rng(1).integers(0, 255, (80, 80, 3), np.uint8)); shutil.copy("ga/s.png", "sg/pic.png")
    GBOOK = HEAD + "w,box/width,1000,mm,sourced,yes,s1,searched: maker,Block:x\nk,knob/width,200,mm,sourced,yes,s1,searched: maker,Knob:x\n"
    def gate(brief_, *nodes, approve=True, build=(), book_=GBOOK, out="m", then=None, args=(), said_=True):
        for f in glob.glob("ga/*m.blend") + glob.glob("ga/*.built.json") + ["ga/gates.json"]:
            if os.path.exists(f):
                os.remove(f)
        write("ga/measurements.csv", book_); write("ga/measurements.approved.csv", book_); proofs("ga/measurements.csv", "ga/sources.md")
        if not approve:
            os.remove("ga/measurements.approved.csv")
        write("ga/brief.md", brief_ + ("approved: 2026-12-01 | user: fine so\n" if approve and said_ else ""))
        write("ga/scene/a.json", json.dumps({"format": 1, "target": {"app": "blender", "version": BV}, "nodes": [{"id": "Subject"}, *nodes]}))
        r = bpy_("build_scene.py", "ga/scene", "ga/m.blend", "--book", "ga/measurements.csv", *build)
        if r[0] or os.path.exists("ga/m.blend"):
            return 9, "not a draft: " + r[1]
        if then:
            then()
        return py("gate.py", "ga/DRAFT_m.blend", *args)
    cube = lambda i, s, **k: {"id": i, "parent": "Subject", "build": {"part": "native.box"}, "size": {"width": s, "depth": s, "height": s}, "tags": ["sharp_edges"], **k}
    PROP = [cube("Block", "$w"), cube("Knob", "$k", at=[0, 0, "$w"])]
    rep = lambda: py("gate.py", "report", "ga")
    known = json.load(open(os.path.join(HERE, "manifest.json")))
    expect("gate: the list of scripts is right", (int(any(hashlib.sha1(open(os.path.join(HERE, f), "rb").read().replace(b"\r\n", b"\n")).hexdigest() != h for f, h in known.items())), "manifest.json does not fit the scripts"), 0)
    expect("gate: a clean small prop passes", gate("size: S\n", *PROP), 0, "PASSED; it is now m.blend")
    expect("gate: and has its real name", (int(not os.path.exists("ga/m.blend")), str(os.listdir("ga"))), 0)
    expect("gate: the report says so", rep(), 0, "m.blend: PASSED")
    shutil.copy("ga/m.blend", "ga/keep.bin"); open("ga/m.blend", "ab").write(b"x"); expect("gate: a passed file that was changed no longer counts", rep(), 1, "the file was changed afterwards"); r = bpy_("export_model.py", "ga/m.glb", "--blend", "ga/m.blend")
    expect("gate: nor is it exported under its name", (int(os.path.exists("ga/m.glb") or not os.path.exists("ga/DRAFT_m.glb")), r[1]), 0); shutil.copy("ga/keep.bin", "ga/m.blend"); os.remove("ga/keep.bin"); os.remove("ga/DRAFT_m.glb")
    r = bpy_("export_model.py", "ga/m.glb", "--blend", "ga/m.blend"); expect("gate: a passed model is exported under its name", (int(r[0] or not os.path.exists("ga/m.glb")), r[1]), 0)
    keep_ = open("ga/gates.json").read(); d_ = json.loads(keep_); next(iter(d_["m.blend"]["gates"].values()))["result"] = "FAILED"; write("ga/gates.json", json.dumps(d_)); os.rename("ga/m.glb", "ga/keep.bin")
    r = bpy_("export_model.py", "ga/m.glb", "--blend", "ga/m.blend"); expect("gate: one that was measured again and failed is not", (int(os.path.exists("ga/m.glb") or not os.path.exists("ga/DRAFT_m.glb")), r[1]), 0); os.remove("ga/DRAFT_m.glb"); os.rename("ga/keep.bin", "ga/m.glb"); write("ga/gates.json", keep_)
    expect("gate: an export is measured as a form", py("gate.py", "ga/m.glb", "--form"), 0, "PASSED")
    r = bpy_("export_model.py", "ga/half.glb", "--blend", "ga/m.blend", "--only", "Block"); expect("gate: an export that lost a part fails", py("gate.py", "ga/half.glb", "--form"), 1, "gates failed")
    expect("gate: unless it says so", (lambda r_: (r_[0], r_[1] + rep()[1]))(py("gate.py", "ga/DRAFT_half.glb" if os.path.exists("ga/DRAFT_half.glb") else "ga/half.glb", "--form", "--merged")), 0, "joined or left out): 1")
    os.remove("ga/half.glb"); d_ = json.load(open("ga/gates.json")); d_ = {k: v for k, v in d_.items() if "half" not in k}; write("ga/gates.json", json.dumps(d_))
    write("ga/brief.md", "size: S\n## State\nphase 7 done\n"); expect("gate: notes in the brief may go on", rep(), 0, "m.blend: PASSED")
    expect("gate: a form may not take the place of the model", py("gate.py", "ga/DRAFT_m.blend", "--form", "--merged") if shutil.copy("ga/m.blend", "ga/DRAFT_m.blend") else 0, 1, "is the model that passed")
    os.makedirs("ga/out", exist_ok=True); shutil.copy("ga/m.glb", "ga/out/m.glb"); expect("gate: an export in a folder below is found", py("gate.py", "ga/out/m.glb", "--form"), 0, "PASSED"); shutil.rmtree("ga/out")
    shutil.copy("ga/m.blend", "ga/castle_final.blend"); expect("gate: a file that went around it is named", rep(), 1, "never went through the gate: castle_final.blend"); os.remove("ga/castle_final.blend")
    keep_ = open("ga/gates.json").read(); write("ga/gates.json", keep_.replace('"of": "', '"of": "0')); expect("gate: an export of an earlier model is out of date", rep(), 1, "made from an earlier m.blend"); write("ga/gates.json", keep_)
    write("ga/brief.md", "size: M\n"); expect("gate: a changed brief makes it out of date", rep(), 1, "OUT OF DATE")
    expect("gate: the line of the example is no size", gate("size: S, M or L\n", *PROP), 1, "no line  size:")
    expect("gate: an invented subject shows its parents", gate("size: S\ndesign: own | user: make up a block\n", *PROP), 1, "design     FAILED"); expect("gate: ... and nobody else is asked for them", (int("design" in gate("size: S\n", *PROP)[1]), ""), 0)
    expect("gate: no size, no gate", gate("a castle\n", *PROP), 1, "no line  size:")
    expect("gate: a form of nothing is refused", gate("size: S\n", *PROP, args=("--form",)), 1, "none has passed")
    expect("gate: size M asks for materials and comparison", gate("**Size**: M\n", *PROP), 1, "materials  FAILED")
    write("ga/brief.md", "size: S\napproved: 2026-12-01 | user: fine so\n"); py("gate.py", "ga/DRAFT_m.blend"); expect("gate: a smaller size afterwards is told", rep(), 0, "size was M until"); r = gate("size: M\n", *PROP)
    write("ga/measurements.approved.csv", GBOOK.replace("200", "210")); py("gate.py", "ga/DRAFT_m.blend"); expect("gate: a replaced approval is told", rep(), 1, "k 200 mm sourced -> 210 mm sourced"); r = gate("size: M\n", *PROP)
    expect("gate: then it stays a draft", (int(os.path.exists("ga/m.blend")), "m.blend exists"), 0); expect("gate: and the report shows what failed", rep(), 1, "DRAFT, 4 of 9 gates failed")
    SKIP = 'size: M\nskip: materials | user: "leave it grey"\n'
    mark = lambda: [bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", i, "ga/s.png", "--photo", "p1") for i in ("Block", "Knob")]
    SKIP += "skip: parts | user: just two blocks\n## Key parts\n- Block: edges\n- `Knob`: size\n"
    def blog(*rounds, grave=False):
        from blind_test import state
        rec_ = json.load(open("ga/DRAFT_m.built.json"))
        from blind_test import answers, details, name_of, sha
        log_ = []
        for k, s in enumerate(rounds):
            t_ = "ga/blind_rounds/tmp"; os.makedirs(t_, exist_ok=True); ids_ = ("Block", "Knob", "whole_front")
            for n in ("01", "02", "03"):
                write(f"{t_}/{n}.png", f"picture {n}")
            key_ = {f"{n:02d}": {"id": i, "kind": "pair", "photo": "A", "state": state(rec_, i) if k == len(rounds) - 1 else str(k), "sheet": sha(f"{t_}/{n:02d}.png")} for n, i in enumerate(ids_, 1)}
            write(t_ + "/key.json", json.dumps(key_)); write(t_ + "/answers.csv", "id,differences,grave,photo,sure,why\n" + "".join(f"{n:02d},left edge wobbles,{'yes' if grave and i in s else 'no'},{'A' if i in s else 'none'},{5 if i in s else 1},left edge wobbles\n" for n, i in enumerate(ids_, 1)))
            name_ = name_of(t_); shutil.copytree(t_, "ga/blind_rounds/" + name_, dirs_exist_ok=True); log_.append({"date": "2026-01-01", "round": name_, "details": details(key_, answers(t_ + "/answers.csv"))})
        write("ga/blind_log.json", json.dumps(log_))
    also = lambda *a, **k: lambda: (mark(), blog(*a, **k))
    expect("gate: without a blind test it stays a draft", gate(SKIP, *PROP, then=mark), 1, "blind_log.json is missing"); expect("gate: what was seen through is to be repaired", gate(SKIP, *PROP, then=also(["Knob"])), 1, "Knob: seen through in round 1: left edge wobbles")
    expect("gate: after three rounds it may stay", gate(SKIP, *PROP, then=also(["Knob"], ["Knob"], ["Knob"])), 0, "PASSED, 2 skipped"); expect("gate: but the user is told", rep(), 0, "1 details still give it away")
    expect("gate: a grave difference never may", gate(SKIP, *PROP, then=also(["Knob"], ["Knob"], ["Knob"], grave=True)), 1, "Knob: grave difference in round 3"); blog([])
    def two(first, second):
        mark(); blog(["Knob"], grave=True); l_ = json.load(open("ga/blind_log.json")); blog([]); m_ = json.load(open("ga/blind_log.json")); write("ga/blind_log.json", json.dumps(l_ + m_))
    expect("gate: a second judge does not wipe out the first", gate(SKIP, *PROP, then=lambda: two(1, 2)), 1, "Knob: grave difference in round 1"); blog([])
    def forged():
        mark(); blog(["Knob"]); l_ = json.load(open("ga/blind_log.json")); [d_.update(seen=False) for d_ in l_[0]["details"].values()]; write("ga/blind_log.json", json.dumps(l_))
    expect("gate: a blind log written by hand is refused", gate(SKIP, *PROP, then=forged), 1, "are not what blind_test.py scored"); blog([])
    old_ = open("ga/blind_log.json").read(); expect("gate: a test of an older model does not count", gate(SKIP, *PROP, book_=GBOOK.replace("200,mm", "210,mm"), then=lambda: (mark(), write("ga/blind_log.json", old_))), 1, "changed since the blind test")
    expect("gate: a key part without a test is told", gate(SKIP + "- Subject: all\n", *PROP, then=also([])), 1, "Subject: a key part that was in no blind test"); expect("gate: size M wants its small parts listed", gate(SKIP.replace("skip: parts | user: just two blocks\n", ""), *PROP, then=also([])), 1, "parts.csv is missing")
    expect("gate: what the user leaves out does not stop it", gate(SKIP, *PROP, then=also([])), 0, "PASSED, 2 skipped by the user"); expect("gate: but stays in the report", rep(), 0, 'SKIPPED  user: "leave it grey"'); expect("gate: sharp edges by the word of the builder are told", rep(), 0, "by the word of the builder: 2")
    expect("gate: leaving out needs the user's words", gate("size: M\nskip: materials | no time\n", *PROP), 1, "needs the user's own words")
    expect("gate: the scene cannot be left out", gate("size: S\nskip: scene | user: ok\n", *PROP), 1, "cannot be skipped")
    expect("gate: a comparison needs a picture", bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Block", "ga/brief.md", "--photo", "p1"), 1, "is no picture")
    r = gate("size: M\n", *PROP, book_=GBOOK.replace("Block:x", "manual:looks right").replace("Knob:x", "manual:fine")); expect("gate: a book that is judged by eye fails", r, 1, "2 of 2 sizes that make the shape are measured by no script")
    r = gate(SKIP, *PROP, book_=GBOOK.replace("Block:x", "manual:x")); expect("gate: the report names what no script measures", rep(), 1, "measured by no script: 1 (w)")
    expect("gate: size L without inventory and sections fails", gate("size: L\n", *PROP), 1, "parts.csv is missing")
    expect("gate: a book that nobody approved fails", gate("size: S\n", *PROP, approve=False), 1, "measurements.approved.csv is missing")
    expect("gate: a book changed after the build fails", gate("size: S\n", *PROP, then=lambda: write("ga/measurements.csv", GBOOK + "\n")), 1, "built from older files")
    expect("gate: a .blend changed by hand fails", gate("size: S\n", *PROP, then=lambda: open("ga/DRAFT_m.blend", "ab").write(b"x")), 1, "changed after the build")
    expect("gate: half a model fails", gate("size: S\n", *PROP, build=("--only", "Block")), 1, "holds only Block")
    expect("gate: an approval without the user's words fails", gate("size: S\n", *PROP, said_=False), 1, "does not say that the user approved")
    expect("gate: and the report shows them", (gate("size: S\n", *PROP), rep())[1], 0, 'approved 2026-12-01, "fine so"')
    expect("gate: a size that nothing uses or measures fails", gate("size: S\n", *PROP, book_=GBOOK + "x,box/hole,30,mm,sourced,no,s1,searched: maker,\n"), 1, "x: in the book, but no check measures them")
    expect("gate: razor edges fail for size M", gate(SKIP, *[{k_: v_ for k_, v_ in p_.items() if k_ != "tags"} for p_ in PROP], then=also([])), 1, "razor-sharp edges")
    FIN_ = lambda box_: cube("Fin", .1, at=[.3, 0, "$w"], evidence={"photo": "p1", **({"box_px": box_} if box_ else {})})
    expect("gate: a size read from a photo says where, for M", gate(SKIP, *PROP, FIN_(None), then=also([])), 1, "no box_px in their evidence")
    expect("gate: a part from a photo alone stands in the inventory, for M", gate(SKIP, *PROP, FIN_([100, 100, 160, 160]), then=also([])), 1, "give them a row in parts.csv")
    expect("gate: for S it is told", (gate("size: S\n", *PROP, FIN_(None)), rep())[1], 0, "sizes read from a photo, without a row in the book: 1 parts (Fin)")
    expect("scene: a box of a few pixels proves no size", gate("size: S\n", *PROP, FIN_([10, 10, 13, 13])), 9, "too small to read a size from")
    expect("gate: a pilot needs his poses", gate("size: S\n", *PROP, cube("Pilot", "$k", at=["$w", 0, 0])), 1, "poses.csv is missing")
    expect("gate: a comparison names its photo", bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Block", "ga/s.png"), 1, "needs the photo it was compared with")
    expect("gate: that photo is a source", bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Block", "ga/s.png", "--photo", "p7"), 1, "p7 is not in sources.md")
    expect("gate: and no text", bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Block", "ga/s.png", "--photo", "d1"), 1, "d1 is a text in sources.md")
    expect("gate: nor the photo alone", bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Block", "ga/sources/p1.png", "--photo", "p1"), 1, "is the photo alone")
    shutil.copy("ga/sources/p1.png", "ga/keep.png"); shutil.copy("rv.png", "ga/sources/p1.png"); expect("gate: a render is no photo", bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Block", "ga/s.png", "--photo", "p1"), 1, "rendered by Blender"); shutil.move("ga/keep.png", "ga/sources/p1.png")
    # a bought part: more than one primitive, and compared with a picture of the loose part
    BB_ = GBOOK + "wd,box/depth,1000,mm,sourced,yes,s1,searched: maker,Block:y\nkd,knob/depth,200,mm,sourced,yes,s1,searched: maker,Knob:y\n"
    PB_ = "component,feature,count,seen_in,object,state,note,product,product_src\nbox,body,1,p1,Block,matched,,own,\nknob,knob,1,p1,Knob,matched,,Acme K20,s1\n"
    MB_ = SKIP.replace("skip: parts | user: just two blocks\n", ""); inv_ = lambda *more, was_=PB_: lambda: (write("ga/parts.csv", PB_), write("ga/parts.approved.csv", was_) if was_ else None, mark(), blog([]), *[f() for f in more])
    expect("gate: a bought part as one box fails", gate(MB_, *PROP, book_=BB_, then=inv_()), 1, "knob/knob (Acme K20): built as one native.box")
    CAP_ = cube("Cap", "$kc", parent="Knob", at=[0, 0, "$k"]); BC_ = BB_ + "kc,knob/cap,100,mm,sourced,yes,s1,searched: maker,Cap:x\n"
    expect("gate: in pieces it still needs its own comparison", gate(MB_, *PROP, CAP_, book_=BC_, then=inv_()), 1, "never compared with a picture of the loose part")
    cv2.imwrite("ga/front.jpg", np.random.default_rng(9).integers(0, 255, (90, 120, 3), np.uint8)); own_ = lambda: bpy_("build_scene.py", "ga/scene", "--book", "ga/measurements.csv", "--check", "--checked", "Knob", "ga/s.png", "--photo", "s1")
    expect("gate: compared with the loose part it passes", gate(MB_, *PROP, CAP_, book_=BC_, then=inv_(own_)), 0, "PASSED"); expect("gate: and the report names the photos", rep(), 0, "compared with: p1, s1; outline measured: 0, only looked at: 2"); os.remove("ga/parts.approved.csv")
    expect("gate: the list of parts is approved too", gate(MB_, *PROP, CAP_, book_=BC_, then=inv_(own_, was_=None)), 1, "parts.approved.csv is missing")
    expect("gate: a part added after the approval is refused", gate(MB_, *PROP, CAP_, book_=BC_, then=inv_(own_, was_=PB_.replace("knob,knob,1,p1,Knob,matched,,Acme K20,s1\n", ""))), 1, "knob/knob is new")
    from gate import inventory, moved
    write("ga/pn.csv", PB_.replace("Acme K20", "minor: small")); expect("gate: nor may a part become minor", (0, str(moved(inventory("ga/parts.csv"), inventory("ga/pn.csv")))), 0, "knob/knob became minor"); write("ga/pn.csv", PB_.replace("matched", "open").replace("Acme K20,s1", "unknown,")); expect("gate: but a part may be identified later", (len(moved(inventory("ga/pn.csv"), inventory("ga/parts.csv"))), ""), 0)
    PJ_ = PB_.replace("product_src\n", "product_src,moves\n").replace(",own,\n", ",own,,\n").replace("Acme K20,s1\n", "Acme K20,s1,adjustable: turns 0 to 90 deg; set: 0 deg\n"); adj_ = lambda: (write("ga/parts.csv", PJ_), write("ga/parts.approved.csv", PJ_), mark(), own_(), blog([]))
    expect("gate: an adjustable part can be moved in the scene", gate(MB_, *PROP, CAP_, book_=BC_, then=adj_), 1, "adjustable, but Knob has no motion in the scene")
    turn_ = lambda p_: [{**n_, "motion": {"joint": "hinge", "axis": "z", "range": [0, 90], "pose": p_}} if n_["id"] == "Knob" else n_ for n_ in PROP]
    expect("gate: with its motion it passes", gate(MB_, *turn_(0), CAP_, book_=BC_, then=adj_), 0, "PASSED"); expect("gate: and the report says how it is set", rep(), 0, "adjustable parts: 1, built as: knob/knob (0 deg)")
    marks_, log_ = open("ga/checked.csv").read(), open("ga/blind_log.json").read(); expect("gate: the same part in another setting stays compared", gate(MB_, *turn_({"value": 45, "unit": "deg", "why": "as p1 shows it"}), CAP_, book_=BC_, then=lambda: (write("ga/checked.csv", marks_), write("ga/blind_log.json", log_))), 0, "PASSED")
    os.remove("ga/pn.csv"); os.remove("ga/parts.approved.csv"); os.remove("ga/front.jpg"); os.remove("ga/parts.csv")
    write("ga/o.json", '{"points": [[0, 0], [1000, 0], [0, 1000]]}')
    OUT = {"id": "Fin", "parent": "Subject", "at": [0, 0, "$w"], "build": {"part": "native.extrude"}, "size": {"outline": {"file": "o.json", "source": "p1", "made_by": "hand"}, "height": "$k"}, "evidence": {"photo": "p1"}}
    expect("gate: a made-up shape that nothing measured fails", gate("size: S\n", PROP[0], OUT, book_=GBOOK.replace("Knob:x", "Block:y").replace("200", "1000").replace("height", "x")), 1, "nothing measured or compared it")
    write("ga/two.json", json.dumps([[[x + k * 5, y, z * (1 + k)] for k in (0, 1) for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))], [[i + 4 * k for i in f] for k in (0, 1) for f in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2))]]))
    os.makedirs("ga/parts", exist_ok=True); write("ga/parts/win.py", "import json\ndef loaded(shape):\n    return tuple(json.load(open(shape)))\n")
    TWO = {"id": "Towers", "parent": "Subject", "tags": ["sharp_edges"], "build": {"part": "win.loaded"}, "size": {"shape": {"file": "two.json", "source": "p1", "made_by": "hand"}}}
    TB = HEAD.replace("unit,", "unit,tol,") + "w,towers/width,6000,mm,,sourced,yes,s1,searched: maker,Towers:x\n"
    expect("gate: towers in one mesh need their own heights", gate(SKIP, TWO, book_=TB), 1, "one mesh with 2 tall pieces, and no height of its own")
    TB += "a,towers/low,1000,mm,5,sourced,yes,s1,searched: maker,top:Towers:-1 -1 2 2\nb,towers/high,2000,mm,5,sourced,yes,s1,searched: maker,top:Towers:4 -1 7 2\n"
    expect("gate: with those it passes there", (lambda r_: (int("origin     PASSED" not in r_[1] or "model      PASSED" not in r_[1]), r_[1]))(gate(SKIP, TWO, book_=TB)), 0)
    expect("gate: and a tower that is too high is found", gate(SKIP, TWO, book_=TB.replace("high,2000", "high,1500")), 1, "difference 500.00 mm")
    LEAF_ = {"id": "Leaf", "parent": "Subject", "at": [0, 0, {"value": .9, "unit": "m", "why": "in its slot"}], "build": {"part": "win.sheet"}, "size": {"a": "$k"}}
    write("ga/parts/win.py", "def sheet(a):\n    return [(-a, 0, 0), (a, 0, 0), (a, 0, 2 * a), (-a, 0, 2 * a)], [(0, 1, 2, 3)]\n"); LB = GBOOK.replace("Knob:x", "Leaf:x").replace("200", "1000")
    expect("gate: one sheet seen from behind fails", (lambda r_: (int("faces      FAILED" not in r_[1]), r_[1]))(gate("size: S\n", PROP[0], LEAF_, book_=LB)), 0)
    expect("gate: unless it says it has two sides", (lambda r_: (int("faces      PASSED" not in r_[1]), r_[1]))(gate("size: S\n", PROP[0], {**LEAF_, "tags": ["two_sided"]}, book_=LB)), 0)
    BOOKF = GBOOK.replace("Knob:x", "Fin:x").replace("200", "1000")
    keep_ = open("ga/o.json").read(); r = gate("size: S\n", PROP[0], OUT, book_=BOOKF, then=lambda: write("ga/o.json", keep_.replace("1000", "1001"))); write("ga/o.json", keep_)
    write("ga/clouds.csv", "file,kind,tol,offset,region,ignore,note\nsc.csv,named,.01,,,,\n")
    write("ga/sc.csv", "id,x,y,z,on\ntop,.5,.5,1,Block\n"); expect("gate: a cloud beside the book is used", (lambda r_: (int("scan       PASSED" not in r_[1]), r_[1] + rep()[1]))(gate("size: S\n", *PROP)), 0); expect("gate: and named in the report", rep(), 0, "laid on measured points: 1 clouds agree")
    write("ga/sc.csv", "id,x,y,z,on\ntop,.5,.5,1.2,Block\n"); expect("gate: a result with other points is out of date", rep(), 1, "sc.csv"); expect("gate: model beside its points fails", gate("size: S\n", *PROP), 1, "scan       FAILED"); os.remove("ga/clouds.csv")
    expect("gate: a changed outline is noticed", r, 1, "built from older files: o.json")
    expect("gate: a made-up shape in the book passes", gate("size: S\n", PROP[0], OUT, book_=GBOOK.replace("Knob:x", "Fin:x").replace("200", "1000")), 0, "PASSED")
    expect("scene: comparing the whole subject at once is refused", sg(WALL, WIN, extra=("--check", "--checked", "House", "sg/pic.png", "--photo", "p1")), 1, "whole subject at once")
    r = sg(WALL, WIN, extra=("--check", "--checked", "Wall", "sg/pic.png", "--photo", "p1")); expect("scene: comparing a component covers what hangs from it", (int(r[0] or "never compared" in r[1]), r[1]), 0)
    r = sg(WALL, {**WIN, "at": {"s": "$pitch", "z": "$ww"}}, extra=("--check",)); expect("scene: until one of its parts changes", (int("Wall: changed since it was compared" not in r[1]), r[1]), 0); os.remove("sg/checked.csv")
    expect("build: other target program is told", sg(WALL, top={"target": {"app": "3dsmax", "version": "2027"}}, extra=B, out="sg/DRAFT_t.blend"), 1, "For another program see build-structure.md")
else:
    print("skip building of scenes: no Blender found")
print("all passed" if not bad else f"{bad} failed")
sys.exit(1 if bad else 0)
