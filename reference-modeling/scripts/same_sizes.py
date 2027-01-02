"""Which measured values are really one value? Used by scene_graph.py and check_book.py; works on readings, not on the model.

A difference smaller than the error of reading is no measurement: 90 and 90.3 cm on a photo where a pixel is 2 cm are the same
window, read twice. One value for all of them is not only tidier but also better, since the errors average out. A difference
that is larger than the error stays: this never makes things equal because they usually are.
"""
import math


def rounded(v, err):
    """No more digits than the reading can hold: to the largest step of 1, 2 or 5 that stays below the error."""
    if not err > 0:
        return v
    ten = 10 ** math.floor(math.log10(err))
    step = next(k * ten for k in (5, 2, 1) if k * ten <= err * 1.0001)
    return round(round(v / step) * step, 6)


def groups(readings):
    """readings: (name, value, error, fixed). The fewest sizes that explain them, each as the group of its readings, in order.
    A group is one size when its spread is what chance gives (99 of 100 times) for readings with this error."""
    if not all(math.isfinite(r[1]) and 0 < r[2] < math.inf for r in readings):
        raise ValueError("a reading needs a number and an error above 0: " + str(next(r for r in readings if not (math.isfinite(r[1]) and 0 < r[2] < math.inf))))
    same = {}      # a thousand times the same value is one step
    for r in readings:
        same.setdefault((r[1], r[2]), []).append(r)
    rs = [(None, *k, len(same[k])) for k in sorted(same)]
    n, one = len(rs), [r[2] * SPREAD for r in rs]
    best = [(0, 0.0, 0)] + [None] * n      # up to reading k: number of groups, misfit, where the last one began
    for i in range(n):
        w = wx = wxx = m = 0.0
        count, k0 = best[i][0], rs[i][1]
        for k in range(i, n):
            x, u = rs[k][1] - k0, rs[k][3] / one[k] ** 2
            if x > 9 * max(one[i], one[k]):
                break
            w, wx, wxx = w + u, wx + u * x, wxx + u * x * x
            mean, m = wx / w, m + rs[k][3]
            misfit = max(0.0, wxx - wx * wx / w)
            far = max(3, .6 + math.sqrt(2 * math.log(m)))      # among many readings some fall wider
            if m > 1 and (misfit > limit(m - 1) or mean > far * one[i] or x - mean > far * one[k]):
                continue
            new = (count + 1, best[i][1] + misfit, i)
            if best[k + 1] is None or new[:2] < best[k + 1][:2]:
                best[k + 1] = new
    out, k = [], n
    while k:
        out.append([r for v in rs[best[k][2]:k] for r in same[v[1], v[2]]])
        k = best[k][2]
    return out[::-1]


SPREAD = .7      # the error is a whole pixel; both ends of a size read to half a pixel scatter by about this part of it


def limit(k):
    """Sum of squares that k free readings stay under 99 of 100 times (chi-square, Wilson and Hilferty),
    with room for an error that was itself estimated a little too small."""
    return max(1.4 * k, k * (1 - 2 / (9 * k) + 2.326 * math.sqrt(2 / (9 * k))) ** 3)


def sure(g):
    """Enough to refuse two values: closer than the error itself, or three and more readings. Else it is a question."""
    return g[-1][1] - g[0][1] <= max(r[2] for r in g) + 1e-9 or len({r[1] for r in g}) > 2


def differs(g):
    return g[-1][1] - g[0][1] > 1e-9


def together(g):
    """One value for a group: the published one if there is one, else the mean, the sharpest readings counting most."""
    fixed = [r[1] for r in g if r[3]]
    if fixed:
        return fixed[0]
    w = [1 / max(r[2], 1e-9) ** 2 for r in g]
    return rounded(sum(a * r[1] for a, r in zip(w, g)) / sum(w), min(r[2] for r in g))
