"""Values in a scene: $names, formulas, and numbers that remember where they come from. Used by scene_graph.py."""
import hashlib, importlib.util, inspect, json, math, os, sys

from common import LENGTH, num, read_bytes, read_csv


# what decides how fine something is made, not how large it is: needs no source
QUALITY = ("detail", "segments", "levels", "render_levels", "samples", "seed", "iterations", "subdivisions")
FREE = QUALITY + ("pivot",)      # pivot: a corner of the shape itself, no size


LONG = ("width", "height", "depth", "length", "diameter", "radius", "thickness", "across", "along", "bar", "rise", "size")      # surely a length
ANGLE = ("face", "angle", "turn")                                                                                        # surely degrees


class Wrong(Exception):
    pass


class Q:
    """A number with its kind: size 1 is a length, 2 an area, 0 plain, None not checked; deg is an angle; known says whether it
    rests on the book. Formulas calculate with it, so a loose number added to a size is found."""
    __slots__ = ("x", "size", "deg", "known")

    def __init__(self, x, size=0, deg=False, known=True):
        self.x, self.size, self.deg, self.known = x, size, deg, known

    @staticmethod
    def of(v):
        if isinstance(v, Q):
            if isinstance(v.x, (int, float)):
                return v
            raise Wrong(f"calculates with '{v.x}', which is no number")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return Q(v, known=False)
        raise Wrong("forgot to return something" if v is None else "returns or uses a list. A formula gives one number; write a list of points in the scene, or make them in a part" if isinstance(v, (list, tuple)) else f"cannot calculate with {v!r}")

    def _fit(self, o, what):
        o = Q.of(o)
        for a, b in ((self, o), (o, self)):
            if not a.known and a.x and (b.size or b.deg and a.x % 90):
                raise Wrong(f"{what} the loose number {a.x:g} {'to' if what == 'adds' else 'with'} {'an angle' if b.deg else 'a size'}")
        if None not in (self.size, o.size) and self.x and o.x and self.known and o.known and (self.size, self.deg) != (o.size, o.deg):
            raise Wrong(f"{what} a length {'to' if what == 'adds' else 'with'} something else")
        return o

    def _sum(self, o, sign):
        o = self._fit(o, "adds")
        return Q(self.x + sign * o.x, self.size or o.size, self.deg or o.deg, self.known or o.known)

    def _times(self, o, sign):
        o = Q.of(o)
        if sign < 0 and not o.x:
            raise Wrong("divides by zero")
        size = None if None in (self.size, o.size) else self.size + sign * o.size
        deg = self.deg or o.deg
        if self.deg and o.deg or size:      # a ratio of angles, or the length of an arc
            deg = False
        if sign < 0 and not self.known and self.x and self.x % 90 == 0 and not o.size and not o.deg:
            deg = True                      # 360 / number of sides
        return Q(self.x * o.x if sign > 0 else self.x / o.x, size, deg, self.known or o.known)

    __add__ = __radd__ = lambda a, b: a._sum(b, 1)
    __sub__ = lambda a, b: a._sum(b, -1)
    __rsub__ = lambda a, b: Q.of(b)._sum(a, -1)
    __mul__ = __rmul__ = lambda a, b: a._times(b, 1)
    __truediv__ = lambda a, b: a._times(b, -1)
    __rtruediv__ = lambda a, b: Q.of(b)._times(a, -1)
    __floordiv__ = lambda a, b: math.floor(a._times(b, -1))
    __neg__ = lambda a: Q(-a.x, a.size, a.deg, a.known)
    __pos__ = lambda a: a
    __abs__ = lambda a: Q(abs(a.x), a.size, a.deg, a.known)
    __round__ = lambda a, n=0: Q(round(a.x, n), a.size, a.deg, a.known)
    __floor__ = lambda a: Q(math.floor(a.x + 1e-9), a.size, a.deg, a.known)
    __ceil__ = lambda a: Q(math.ceil(a.x - 1e-9), a.size, a.deg, a.known)

    def __pow__(self, n):
        n = Q.of(n)
        if n.size or n.deg:
            raise Wrong("an exponent is a plain number")
        if self.x < 0 and n.x != int(n.x):
            raise Wrong("takes the root of a negative number")
        return Q(self.x ** n.x, None if self.size is None else self.size * n.x, self.deg, self.known or n.known)

    __rpow__ = lambda a, b: Q.of(b) ** a

    def _order(test):
        return lambda a, b: test(a.x, a._fit(b, "compares").x)

    __lt__, __gt__ = _order(lambda a, b: a < b), _order(lambda a, b: a > b)
    __le__, __ge__ = _order(lambda a, b: a <= b), _order(lambda a, b: a >= b)
    __eq__ = lambda a, b: abs(a.x - a._fit(b, "compares").x) < 1e-9 if isinstance(b, (Q, int, float)) else False
    __ne__ = lambda a, b: not a == b
    __hash__ = lambda a: hash(a.x)
    __bool__ = lambda a: bool(a.x)

    def __index__(self):
        if self.size or self.deg or abs(self.x - round(self.x)) > 1e-9:
            raise Wrong(f"needs a whole number, not {self.x:g}")
        return round(self.x)

    def __str__(self):      # b[f"gauge{n}"]
        return f"{self.x:g}"

    def __float__(self):
        raise Wrong("math.* loses where a number comes from. Use b.sqrt, b.hypot, b.sin, b.cos, b.tan, b.asin, b.acos, b.atan2")


def _trig(f):
    def run(q):
        q = Q.of(q)
        if q.known and not q.deg:
            raise Wrong("sin, cos and tan take an angle in degrees")
        return Q(f(math.radians(q.x)), known=q.known)
    return staticmethod(run)


def _arc(f):
    def run(q):
        q = Q.of(q)
        if q.size:
            raise Wrong("asin and acos take a ratio of two lengths")
        if abs(q.x) > 1 + 1e-9:
            raise Wrong(f"asin and acos go from -1 to 1, not {q.x:g}")
        return Q(math.degrees(f(max(-1, min(1, q.x)))), deg=True, known=q.known)
    return staticmethod(run)


def _atan2(y, x):
    y, x = Q.of(y), Q.of(x)
    x = y._fit(x, "compares")
    return Q(math.degrees(math.atan2(y.x, x.x)), deg=True, known=y.known or x.known)


class Book:
    """What a formula gets as b: b.m1 is a row, b.name another formula."""
    def __init__(self, names, path=""):
        self._names, self._path = names, path

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        path = self._path + name
        if path not in self._names.vars and any(k.startswith(path + ".") for k in self._names.vars):
            return Book(self._names, path + ".")      # b.quality.tower.segments
        got = self._names.get(path)
        return got.x if isinstance(got, Q) and isinstance(got.x, str) else got

    def __getitem__(self, name):
        """b[f"gauge{n}"] for rows that are numbered."""
        return getattr(self, name)

    sqrt, hypot, atan2 = staticmethod(lambda q: Q.of(q) ** .5), staticmethod(lambda a, c: (a * a + c * c) ** .5), staticmethod(_atan2)
    sin, cos, tan, asin, acos = _trig(math.sin), _trig(math.cos), _trig(math.tan), _arc(math.asin), _arc(math.acos)


class Names:
    """Everything a $name can mean: a row of the book, a formula, or a setting under vars. One name, one meaning."""
    def __init__(self):
        self.sure = {}
        self.rows, self.formulas, self.vars, self.done, self.given, self.busy, self.used = {}, {}, {}, {}, {}, [], set()

    def read_book(self, path):
        if not os.path.exists(path):
            sys.exit(f"{path} does not exist. Name the measurement book with --book")
        for r in read_csv(path, ["id", "part", "value", "unit", "status"]):
            by = LENGTH.get(r["unit"])
            if by and num(r["value"]) is not None:      # how far off, and whether published
                self.sure[r["id"]] = (num(r.get("tol")) or abs(num(r["value"])) / 100) * by, r["status"] in ("sourced", "assumed")
            if r["status"] in ("unknown", "left_out"):
                self.rows[r["id"]] = f"row {r['id']} ({r['part']}) is {r['status']}, so nothing can be built from it"
            elif r["unit"] == "text":
                self.rows[r["id"]] = Q(r["value"])
            elif r["unit"] not in LENGTH and r["unit"] not in ("deg", "count", "ratio"):
                self.rows[r["id"]] = f"row {r['id']} has the unknown unit '{r['unit']}'. Use {', '.join(LENGTH)}, deg, count, ratio or text"
            elif num(r["value"]) is None:
                self.rows[r["id"]] = f"row {r['id']} has no number"
            else:
                v = num(r["value"])
                self.rows[r["id"]] = Q(int(v) if r["unit"] == "count" and v == int(v) else v * LENGTH.get(r["unit"], 1), int(r["unit"] in LENGTH), r["unit"] == "deg")

    def read_formulas(self, path):
        """Returns errors. A formula without further arguments is tried at once."""
        if not os.path.exists(path):
            return []
        mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location("formulas", path))
        try:
            exec(compile(read_bytes(path), path, "exec"), mod.__dict__)
        except Exception as e:
            sys.exit(f"formulas.py: {type(e).__name__}: {e}")
        self.formulas = {k: f for k, f in vars(mod).items() if inspect.isfunction(f) and f.__code__.co_filename == path and not k.startswith("_")}
        bad = [f"formulas.py: {n} is also the name of a row" for n in self.formulas if n in self.rows]
        bad += [f"formulas.py: {n} is also the name of a setting under vars" for n in self.formulas if n in self.vars]
        for n, f in self.formulas.items():
            if len(inspect.signature(f).parameters) == 1 and n not in self.rows:
                try:
                    self.get(n)
                except Wrong as e:
                    if "so nothing can be built" not in str(e):
                        bad.append(f"formulas.py: {e}")
        return bad

    def read_vars(self, given, where):
        """Settings such as detail or segments, in groups if wanted: $quality.window.segments. Sizes belong in the book; a number
        without a reason can only be used for quality (see QUALITY), {value, unit, why} everywhere."""
        bad, flat = [], {}

        if not isinstance(given, dict):
            return [f"{where}: vars holds names with values, not {given!r}"]

        def walk(d, path):
            for k, v in d.items():
                if isinstance(v, dict) and v and "value" not in v:
                    walk(v, path + [str(k)])
                else:
                    flat[".".join(path + [str(k)])] = v
        walk(given, [])
        for k, v in flat.items():
            if k in self.rows:
                bad.append(f"{where}: vars.{k} is also the name of a row")
            elif k in self.given and self.given[k] != v:
                bad.append(f"{where}: vars.{k} is set twice, to {self.given[k]} and {v}")
            else:
                self.given[k] = v
                try:
                    self.vars[k] = self.setting(v)
                except Wrong as e:
                    bad.append(f"{where}: vars.{k}: {e}")
        return bad

    def setting(self, v):
        if isinstance(v, dict) and "value" in v:
            return evaluate(v, self)
        if isinstance(v, (dict, list)) or v is None:
            raise Wrong("must be a number, text, true/false, or {value, unit, why}")
        return Q(v) if isinstance(v, (bool, str)) else Q(v, None, known=False)

    def change(self, k, v):
        """--set: another value, with the unit and reason that stand in the scene."""
        was = self.given.get(k)
        plain_ = was.get("value") if isinstance(was, dict) else was
        if k in self.given and isinstance(plain_, (int, float, bool, str)) and (type(v) if not isinstance(v, (int, float)) or isinstance(v, bool) else float) is not (type(plain_) if not isinstance(plain_, (int, float)) or isinstance(plain_, bool) else float):
            raise Wrong(f"was {plain_!r}, so it needs {'true or false' if isinstance(plain_, bool) else 'a number' if not isinstance(plain_, str) else 'text'}, not {v!r}")
        self.vars[k] = self.setting({**was, "value": v} if isinstance(was, dict) else v)

    def call(self, name, args):
        """The value of a formula with arguments, such as fret(b, n)."""
        if name not in self.formulas:
            raise Wrong(f"formulas.py has no function {name}")
        if name in self.busy:
            raise Wrong(f"formula {name} uses itself")
        self.busy.append(name)
        try:
            got = Q.of(self.formulas[name](Book(self), **args))
        except Wrong as e:
            raise Wrong(str(e) if str(e).startswith("formula ") else f"formula {name} {e}")
        except Exception as e:
            raise Wrong(f"formula {name}: {type(e).__name__}: {e}")
        finally:
            self.busy.pop()
        if not got.known:
            raise Wrong(f"formula {name} uses no row of the book")
        return got

    def get(self, name, local=None):
        if local and name in local:
            return local[name]
        if name in self.vars:
            self.used.add(name)
            return self.vars[name]
        if name in self.rows:
            if isinstance(self.rows[name], str):
                raise Wrong(self.rows[name])
            self.used.add(name)
            return self.rows[name]
        if name in self.formulas:
            if name not in self.done:
                self.done[name] = self.call(name, {})
            return self.done[name]
        group = sorted(k for k in self.vars if k.startswith(name + "."))
        if group:
            raise Wrong(f"${name} is a group. Name one of its settings: {', '.join('$' + k for k in group[:6])}")
        raise Wrong(f"${name} is no row of the book, formula, setting under vars, or argument of this type")


def evaluate(v, names, local=None, loose=None):
    """Value of what stands in the scene. loose(number): called for a number without a source; raises, or accepts it."""
    if isinstance(v, str):
        if v.startswith("-$"):      # the one sum that needs no name: the other side
            q = evaluate(v[1:], names, local, loose)
            return -Q.of(q)
        if "$" in v and not (v[0] == "$" and all(c.isalnum() or c in "_." for c in v[1:])):
            raise Wrong(f"'{v}': no calculations in the scene. Make a function in formulas.py and use its $name")
        if v.startswith("$"):
            q = names.get(v[1:], local)
            if v[1:] in names.vars and not (local and v[1:] in local) and not q.known and q.x and loose:
                try:
                    loose(q.x)
                except Wrong:
                    raise Wrong(f"{v} is a setting without a source, so it can only steer quality ({', '.join(QUALITY)}), switch parts with when, or choose a material. A size or number of things goes in the book, or write {{value, unit, why}} under vars")
            return q
        if v in names.rows or v in names.formulas or v in names.vars:
            raise Wrong(f"'{v}' is text here. To use the value of that name write ${v}")
        return Q(v)
    if isinstance(v, bool):
        return Q(v)
    if isinstance(v, (int, float)):
        if v and loose:
            loose(v)
        return Q(v, None, known=not loose)
    if isinstance(v, list):
        return Q([evaluate(k, names, local, loose) for k in v])
    if isinstance(v, dict):
        if "rule" in v:
            # a whole number says which one (fret 12); in the formula it stays loose, so it cannot be added to a size
            return names.call(v["rule"], {k: Q(x, known=False) if isinstance(x, int) and not isinstance(x, bool) else evaluate(x, names, local, loose) for k, x in v.items() if k != "rule"})
        if "random" in v:      # variation nobody measured: fixed per node, so that a rebuild gives the same
            if set(v) - {"random", "unit", "why", "seed"} or not isinstance(v["random"], list) or len(v["random"]) != 2:
                raise Wrong(f"random is {{random: [from, to], unit, why}}, not {v}")
            lo, hi = (evaluate({"value": x, "unit": v.get("unit"), "why": v.get("why", "")} if "unit" in v else {"value": x, "why": v.get("why", "")}, names) if not isinstance(x, str) else evaluate(x, names, local, loose) for x in v["random"])
            part = int(hashlib.sha1(json.dumps([(local or {}).get("_id", Q("")).x, v], sort_keys=True).encode()).hexdigest()[:12], 16) / 16 ** 12
            return Q(lo.x + (hi.x - lo.x) * part, lo.size, lo.deg)
        if "value" in v:
            if set(v) - {"value", "unit", "why"}:
                raise Wrong(f"unknown key in {v}; allowed are value, unit, why")
            if not str(v.get("why", "")).strip():
                raise Wrong(f"{v['value']} needs a why")
            if "unit" not in v:
                raise Wrong(f"{v['value']} needs a unit: {', '.join(LENGTH)}, deg, count or ratio")
            unit = v["unit"]
            if unit not in LENGTH and unit not in ("deg", "count", "ratio"):
                raise Wrong(f"unknown unit {unit}")
            if not isinstance(v["value"], (int, float)) or isinstance(v["value"], bool):
                raise Wrong(f"value must be a number, not {v['value']!r}")
            return Q(v["value"] * LENGTH.get(unit, 1), int(unit in LENGTH), unit == "deg")
        if len(v) == 1 and next(iter(v)) in ("file", "node", "path") or "file" in v and set(v) <= {"file", "source", "made_by"}:
            return Q(dict(v))
    raise Wrong(f"unknown value {v}")


def plain(q):
    """What Python code receives: numbers in metres and degrees, whole counts as int."""
    if isinstance(q, Q):
        return plain(q.x)
    return [plain(k) for k in q] if isinstance(q, list) else q


def number(q, what):
    """Check the kind of a number. what: place, turn, count"""
    x = q.x
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise Wrong(f"{what} needs a number, not {x!r}")
    if not math.isfinite(x):
        raise Wrong(f"{what} is {x}")
    if x and q.size is not None:
        if what == "place" and (q.size != 1 or q.deg):
            raise Wrong(f"a place needs a length; {x:g} is {'an angle' if q.deg else 'no length'}")
        if what == "turn" and not q.deg:
            raise Wrong(f"a turn needs degrees; {x:g} is {'a length' if q.size else 'no angle'}")
        if what == "count" and (q.size or q.deg):
            raise Wrong(f"a count is a plain number; {x:g} is not")
    if what == "count":
        if abs(x - round(x)) > 1e-6 or not 0 < x < 100000:
            raise Wrong(f"count is {x:g}")
        return round(x)
    return x
