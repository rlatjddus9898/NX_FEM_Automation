"""Analytic NX UF face doubles. Measurements are in the prototype frame."""
import math
from types import SimpleNamespace as NS
import unittest

from test_silhouette import nx, point


class TestBoltBores(unittest.TestCase):
    def setUp(self):
        self.faces = []
        self.data = {}
        self.uv = {}

    def cylinder(self, p, q, r, span=math.tau, sign=-1, seams=(), edge_only=False,
                 vertices=True, reverse=False):
        d = nx.unit(nx.delta(q, p))
        radial = [r*math.sqrt(max(0, 1-v*v)) for v in d]
        bounds = [min(a, b)-v for a, b, v in zip(p, q, radial)]
        bounds.extend(max(a, b)+v for a, b, v in zip(p, q, radial))
        if reverse:
            p, q, d = q, p, nx.scaled(d, -1.)
        tag = len(self.faces)+1
        self.data[tag] = (16, p, d, bounds, r, 0., sign)
        if not edge_only:
            self.uv[tag] = (0., span, 0., math.dist(p, q))
        edges = [NS(Tag=t, SolidEdgeType='Linear') for t in seams]
        if vertices:
            v = nx.unit(nx.cross(d, (0, 1, 0) if abs(d[0]) > .8 else (1, 0, 0)))
            for i, end in enumerate((p, q)):
                coord = point(tuple(a+r*b for a, b in zip(end, v)))
                edges.append(NS(Tag=tag*100+i, SolidEdgeType='Circular',
                                GetLength=lambda: r*span,
                                GetVertices=lambda c=coord: (c, c)))
        self.faces.append(NS(Tag=tag, GetEdges=lambda: edges))

    def bores(self, factor=1.):
        model = NS(AskFaceData=self.data.__getitem__, AskFaceUvMinmax=self.uv.__getitem__)
        return nx._bolt_bores(NS(GetFaces=lambda: self.faces), model, factor, None)

    def test_uf_radius_converted_to_diameter_without_early_rounding(self):
        for i, r in enumerate((2.495, 2.5, 2.505)):
            self.cylinder((10*i, 0, 3), (10*i, 0, 8), r)
        self.assertEqual(sorted(b.diameter for b in self.bores()), [4.99, 5., 5.01])

    def test_inward_split_ring_over_reverse_seams(self):
        self.cylinder((5, 7, 0), (5, 7, 5), 3, math.pi, seams=(3, 4))
        self.cylinder((5, 7, 0), (5, 7, 5), 3, math.pi, seams=(3, 4), reverse=True)
        self.assertEqual(self.bores(), [nx._Bore((5, 7, 0), (5, 7, 5), 6.)])

    def test_outer_boss_partial_slot_and_unrelated_arcs_are_excluded(self):
        self.cylinder((3, 0, 0), (3, 0, 9), 10., sign=1)
        self.cylinder((4, 0, 0), (4, 0, 5), 4., math.pi)
        self.cylinder((4, 0, 5), (4, 0, 9), 4., math.pi)
        self.cylinder((5, 0, 0), (5, 0, 6), 4., math.pi, seams=(1, 2))
        self.cylinder((5, 0, 0), (5, 0, 6), 4., math.pi, seams=(3, 4))
        self.cylinder((6, 0, 0), (6, 0, 9), 8., math.pi/2, edge_only=True)
        self.assertEqual(self.bores(), [])

    def test_head_recess_uses_shank_and_separate_axial_holes_stay_distinct(self):
        self.cylinder((1, 2, 10), (1, 2, 12), 4.)
        self.cylinder((1, 2, 6), (1, 2, 10), 2., reverse=True)
        self.cylinder((1, 2, 13), (1, 2, 19), 3.)
        self.assertEqual(self.bores(), [nx._Bore((1, 2, 6), (1, 2, 12), 4.),
                                        nx._Bore((1, 2, 13), (1, 2, 19), 6.)])

    def test_rotated_inch_bbox_without_seam_vertices(self):
        self.cylinder((1, -1, 2), (4, -1, 6), 2.5/25.4, vertices=False, reverse=True)
        bore, = self.bores(25.4)
        self.assertAlmostEqual(bore.diameter, 5.)
        for actual, expected in zip(bore.p+bore.q, (1, -1, 2, 4, -1, 6)):
            self.assertAlmostEqual(actual, expected*25.4)

    def test_blind_horizontal_cylinder_using_circular_rims(self):
        self.cylinder((-1, 3, 1), (8, 3, 1), 2.5, edge_only=True)
        self.faces.append(NS(Tag=2, GetEdges=lambda: []))
        self.data[2] = (22, (8, 3, 1), (1, 0, 0), (), 0., 0., -1)
        self.assertEqual(self.bores(), [nx._Bore((-1, 3, 1), (8, 3, 1), 5.)])


if __name__ == '__main__':
    unittest.main()
