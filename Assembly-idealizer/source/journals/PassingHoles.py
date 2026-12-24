# -*- coding: utf-8 -*-
"""Holes that another part of the assembly goes through, such as a spacer in a PCB. Used by CadView.py and Idealize.py.

Filling such a hole would put two FEMs in the same place. Only the shape and the place count: a hole is kept if a part
that gets a FEM reaches into it. Bolts and other excluded parts have none, so their holes are still filled. A part has
one *_i.prt for all its places, so one place with a part in the hole is enough.

CadView.py describes every part by lines: its straight edges and the axes of its small round faces. It lists for
every part the lines of its neighbours that run through its box, in the coordinates of the part. Idealize.py then
looks which openings the journal is about to fill, whatever their shape, and keeps those with such a line inside.

Lengths in mm.
"""
import re

import NXOpen

PLANE, CYLINDER = 22, 16
SMALLEST = 2.0  # Width of a hole. The pins of through-hole components would keep hundreds of holes in a PCB.
DEPTH = .1      # A part that only touches the mouth of the hole is not in it.
WALL = .05      # Nor is one that only touches its wall.
# The name of the enumeration differs, as in NX_Assy_37.py.
LINEAR = [kinds.Linear for kinds in (getattr(getattr(NXOpen, 'Edge', None), 'EdgeType', None), getattr(NXOpen, 'EdgeEdgeType', None)) if hasattr(kinds, 'Linear')]
SPACER = re.compile(r'SPACER|STAND[ _-]?OFF|스페이서', re.I)  # Counts even if a rule such as M3 excludes it.


def moved(m, p):
    return tuple(m[r]*p[0] + m[r + 1]*p[1] + m[r + 2]*p[2] + m[r + 3] for r in (0, 4, 8))


def back(m, p):
    """The reverse of moved. m turns and shifts."""
    x, y, z = p[0] - m[3], p[1] - m[7], p[2] - m[11]
    return tuple(m[c]*x + m[c + 4]*y + m[c + 8]*z for c in range(3))


def around(points):
    return [min(p[k] for p in points) for k in range(3)] + [max(p[k] for p in points) for k in range(3)]


def corners_of(box):
    return [(box[i], box[j], box[k]) for i in (0, 3) for j in (1, 4) for k in (2, 5)]


def apart(a, b):
    return a[0] > b[3] or b[0] > a[3] or a[1] > b[4] or b[1] > a[4] or a[2] > b[5] or b[2] > a[5]


def runs_through(a, b, box):
    """Whether the line a-b has a piece inside the box."""
    low, high, size = 0., 1., sum((y - x)**2 for x, y in zip(a, b))**.5
    if size <= DEPTH:
        return False
    for k in range(3):
        wall = min(WALL, (box[k + 3] - box[k])/10)
        start, end, way = box[k] + wall, box[k + 3] - wall, b[k] - a[k]
        if abs(way) < 1e-9:
            if not start < a[k] < end:
                return False
            continue
        s, t = sorted(((start - a[k])/way, (end - a[k])/way))
        low, high = max(low, s), min(high, t)
        if (high - low)*size <= min(DEPTH, (box[k + 3] - box[k])/2):
            return False
    return True


class Shape(object):
    """One solid body as lines, and its box. Faces and edges that NX cannot describe are counted, the rest still helps."""

    def __init__(self, body, model, factor, largest):
        self.lines, self.bored, self.unread, corners, faces = [], False, 0, [], 0
        size = lambda v: tuple(float(x)*factor for x in v)
        for face in body.GetFaces():
            faces += 1
            try:
                kind, point, axis, box, radius, _, sign = model.AskFaceData(face.Tag)
            except Exception:
                self.unread += 1
                continue
            box = size(box)
            corners += [box[:3], box[3:]]
            if kind == PLANE:
                continue
            if kind != CYLINDER or sign < 0:
                self.bored = True
            if kind == CYLINDER and (sign < 0 or 2*radius*factor > largest + DEPTH):
                continue
            # Round faces come as cylinders, cones or free form, whole or in pieces. The middle of the box is near enough.
            wide = [box[k + 3] - box[k] for k in range(3)]
            middle = [(box[k + 3] + box[k])/2 for k in range(3)]
            straight = kind == CYLINDER and max(range(3), key=lambda k: abs(axis[k]))
            if kind == CYLINDER and abs(axis[straight]) > .999:
                point = size(point)
                middle = [middle[k] if k == straight else point[k] for k in range(3)]
            for k in range(3):
                if (kind != CYLINDER or k == straight) and max(wide[i] for i in range(3) if i != k) <= largest + DEPTH:
                    self.lines.append(tuple(tuple(box[k + end] if i == k else middle[i] for i in range(3)) for end in (0, 3)))
        self.bored = self.bored or faces > 6
        self.box = around(corners) if corners else None
        for edge in body.GetEdges():
            try:
                if edge.SolidEdgeType in LINEAR or str(edge.SolidEdgeType).split('.')[-1].lower() == 'linear':
                    a, b = edge.GetVertices()
                    self.lines.append((size((a.X, a.Y, a.Z)), size((b.X, b.Y, b.Z))))
            except Exception:
                self.unread += 1


def find(places, shapes, tell=lambda done, total: None):
    """
    places: (file name, 3x4 matrix, whether it gets a FEM) of every part. shapes: its bodies by file name.
    Returns by file name the lines of other bodies inside the box of the part: [start, end, name, whether it gets a FEM].
    """
    bodies = []
    for name, m, counts in places:
        for body in shapes[name]:
            if body.box:
                lines = [(moved(m, a), moved(m, b)) for a, b in body.lines]
                bodies.append((name, m, body, around([moved(m, p) for p in corners_of(body.box)]), [(a, b, around((a, b))) for a, b in lines], counts))
    found = {}
    for done, (name, m, body, outside, _, counts) in enumerate(bodies):
        tell(done, len(bodies))
        if not counts or not body.bored:
            continue
        inside = found.setdefault(name, {})
        for other, _, _, limits, lines, other_counts in bodies:
            if lines is bodies[done][4] or apart(limits, outside):
                continue
            for a, b, box in lines:
                if apart(box, outside):
                    continue
                a, b = back(m, a), back(m, b)
                if runs_through(a, b, body.box):
                    row = [[round(v, 3) for v in a], [round(v, 3) for v in b], other, other_counts]
                    inside[tuple(row[0] + row[1] + [other])] = row
    return {name: list(rows.values()) for name, rows in found.items() if rows}


def part_in(box, size, rows):
    """The name of the part with a FEM in this opening of the journal, and of an excluded one."""
    names = {}
    if size >= SMALLEST:
        for a, b, name, counts in rows:
            if counts not in names and runs_through(a, b, box):
                names[counts] = name
                if counts:
                    break
    return names.get(True), names.get(False)
