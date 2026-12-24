# -*- coding: utf-8 -*-
"""Holes that another part of the assembly goes through, such as a spacer in a PCB. Used by CadView.py and Idealize.py.

Filling such a hole would put two FEMs in the same place. Only the shape and the place count, not the name: a hole is
kept if a part that gets a FEM reaches into it. Bolts and other excluded parts have none, so their holes are still
filled. A part has one *_i.prt for all its places, so one place with a part in the hole is enough.

Lengths in mm.
"""
import math

import NXOpen

CYLINDER = 16
SMALLEST = 2.0  # Diameter. The pins of through-hole components would keep hundreds of holes in a PCB.
DEPTH = .1      # A part that only touches the mouth of the hole is not in it.
GAP = .1        # A press fit may be drawn a little larger than its hole.


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def minus(a, b):
    return tuple(x - y for x, y in zip(a, b))


def along(p, d, s):
    return tuple(x + s*y for x, y in zip(p, d))


def unit(v):
    size = math.sqrt(dot(v, v))
    return tuple(x/size for x in v)


def cylinder(point, axis, box, radius):
    """Middle of the axis, its direction and half the length, from the box around the face."""
    d = unit(axis)
    k = max(range(3), key=lambda i: abs(d[i]))
    half = ((box[k + 3] - box[k])/2 - radius*math.sqrt(max(0, 1 - d[k]**2)))/abs(d[k])
    middle = (box[k + 3] + box[k])/2
    return along(point, d, (middle - point[k])/d[k]), d, max(0, half)


def moved(m, p):
    return tuple(dot(m[r:r + 3], p) + m[r + 3] for r in (0, 4, 8))


def turned(m, d):
    return unit(tuple(dot(m[r:r + 3], d) for r in (0, 4, 8)))


def around(points):
    return [min(p[k] for p in points) for k in range(3)] + [max(p[k] for p in points) for k in range(3)]


def apart(a, b):
    return any(a[k] > b[k + 3] or b[k] > a[k + 3] for k in range(3))


def shaft_in(hole, shaft):
    """hole and shaft: (middle, direction, half length, radius)."""
    (p, d, half, radius), (q, e, other, r) = hole, shaft
    if abs(dot(d, e)) < .999:
        return False
    away = minus(q, p)
    s = dot(away, d)
    side = math.sqrt(max(0, dot(away, away) - s*s))
    return side + r <= radius + GAP and min(half, s + other) - max(-half, s - other) > DEPTH


def edge_in(hole, a, b):
    """Whether the straight edge a-b has a piece inside the hole."""
    p, d, half, radius = hole
    way = minus(b, a)
    size = math.sqrt(dot(way, way))
    if size <= DEPTH:
        return False
    way, start = tuple(x/size for x in way), minus(a, p)
    low, high = 0., size
    # Between the two ends of the hole.
    s, t = dot(start, d), dot(way, d)
    if abs(t) < 1e-9:
        if abs(s) >= half - 1e-3:
            return False
    else:
        cuts = sorted(((-half - s)/t, (half - s)/t))
        low, high = max(low, cuts[0]), min(high, cuts[1])
    # Within its radius. An edge on the wall itself does not count.
    u, v = minus(start, tuple(s*x for x in d)), minus(way, tuple(t*x for x in d))
    qa, qb, qc = dot(v, v), dot(u, v), dot(u, u) - (radius - .05)**2
    if qa < 1e-12:
        if qc >= 0:
            return False
    else:
        root = qb*qb - qa*qc
        if root <= 0:
            return False
        root = math.sqrt(root)
        low, high = max(low, (-qb - root)/qa), min(high, (-qb + root)/qa)
    return high - low > DEPTH


class Shape(object):
    """What is needed of one solid body: its box, its holes, its outer cylinders and its straight edges."""

    def __init__(self, body, model, factor, largest):
        self.holes, self.shafts, self.edges, corners = [], [], [], []
        size = lambda v: tuple(float(x)*factor for x in v)
        for face in body.GetFaces():
            kind, point, axis, box, radius, _, sign = model.AskFaceData(face.Tag)
            box = size(box)
            corners += [box[:3], box[3:]]
            radius *= factor
            if kind != CYLINDER or not 0 < 2*radius <= largest + GAP:
                continue
            middle, direction, half = cylinder(size(point), axis, box, radius)
            if half*2 > DEPTH:
                if sign > 0:
                    self.shafts.append((middle, direction, half, radius))
                elif SMALLEST <= 2*radius <= largest:
                    self.holes.append((middle, direction, half, radius))
        self.box = around(corners or [(0., 0., 0.)])
        for edge in body.GetEdges():
            if str(edge.SolidEdgeType).split('.')[-1].lower() == 'linear' or edge.SolidEdgeType == NXOpen.Edge.EdgeType.Linear:
                self.edges.append(tuple(size((p.X, p.Y, p.Z)) for p in edge.GetVertices()))


def corners_of(box):
    return [(box[i], box[j], box[k]) for i in (0, 3) for j in (1, 4) for k in (2, 5)]


def find(places, shapes, tell=lambda done, total: None):
    """
    places: (file name, 3x4 matrix) of every part that gets a FEM. shapes: its bodies by file name.
    Returns the holes to keep, by file name: [middle, direction, half length, radius, name of the part in it].
    """
    bodies = []
    for number, (name, m) in enumerate(places):
        for body in shapes[name]:
            bodies.append((number, name, m, body, around([moved(m, p) for p in corners_of(body.box)])))
    kept = {}
    for done, (number, name, m, body, outside) in enumerate(bodies):
        tell(done, len(bodies))
        near = [b for b in bodies if (b[0] != number or b[3] is not body) and not apart(b[4], outside)]
        if not near:
            continue
        for index, hole in enumerate(body.holes):
            found = kept.setdefault(name, {})
            if (id(body), index) in found:
                continue
            p, d, half, radius = moved(m, hole[0]), turned(m, hole[1]), hole[2], hole[3]
            box = around([along(p, d, -half), along(p, d, half)])
            box = [v - radius for v in box[:3]] + [v + radius for v in box[3:]]
            for other in near:
                n, shape = other[2], other[3]
                if not apart(other[4], box) and reaches((p, d, half, radius), n, shape, box):
                    found[id(body), index] = list(hole) + [other[1]]
                    break
    return {name: list(found.values()) for name, found in kept.items() if found}


def reaches(hole, m, shape, box):
    for q, e, half, r in shape.shafts:
        if shaft_in(hole, (moved(m, q), turned(m, e), half, r)):
            return True
    for a, b in shape.edges:
        a, b = moved(m, a), moved(m, b)
        if not apart(around([a, b]), box) and edge_in(hole, a, b):
            return True
    return False


def same_hole(hole, face):
    """Whether a face of the journal (Surface) is the wall of this hole, or of a piece of it."""
    p, d, half, radius = hole[:4]
    if face.kind != CYLINDER or face.sign > 0 or abs(face.radius - radius) > .01:
        return False
    middle, direction, other = cylinder(face.point, face.direction, face.bounds, face.radius)
    away = minus(middle, p)
    s = dot(away, d)
    return abs(dot(d, direction)) > .99999 and dot(away, away) - s*s < 1e-4 and abs(s) < half + other
