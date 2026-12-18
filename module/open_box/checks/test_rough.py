"""Regression cases for whole-shape extraction from a single faceted Box."""
import itertools
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from test_silhouette import (BASE, FEET, bore_faces, contains, drilled, edge, fixture_holes,
                             in_grid, mesh_from_polygons, model, nx, pad_holes, surfaces)


def exterior(blocks):
    """Only exterior quads of a solid union, with coplanar surfaces left split."""
    levels = [sorted({p[i] for block in blocks for p in block}) for i in range(3)]
    skin = {}
    for intervals in itertools.product(*(zip(v, v[1:]) for v in levels)):
        if not contains(blocks, tuple((a+b)*.5 for a, b in intervals)):
            continue
        for normal, corners in surfaces(*zip(*intervals)):
            key = tuple(sorted(corners))
            if key in skin:
                del skin[key]
            else:
                skin[key] = normal, corners
    return skin.values()


def interrupted_box():
    # The front wall is broken by three deep slots, with small ribs inside.
    pieces = BASE[:3] + BASE[4:] + FEET + [((3, 0, 2.5), (95, 4, 8))]
    pieces += [((a, 0, 8), (b, 4, 30))
               for a, b in ((3, 22), (28, 46), (52, 70), (76, 95))]
    pieces += [((x, 4, 2.5), (x+2, 14, 16)) for x in (13, 37, 62)]
    return pieces


def rebuild(blocks, planes=False, axes=nx.IDENTITY, origin=(0, 0, 0),
            report=None, wall_mm=0., floor_mm=0., holes=None, solid=False):
    holes = fixture_holes(blocks, holes)
    def rotate(p):
        return tuple(sum(p[i]*axes[i][j] for i in range(3)) for j in range(3))

    def world(p):
        return tuple(a+b for a, b in zip(rotate(p), origin))

    def inside(p, tag):
        local = nx.project(nx.delta(p, origin), axes)
        return 1 if contains(blocks, local) and not drilled(local, holes) else 2

    uf_model = model()
    uf_model.AskPointContainment = inside
    polygons, faces = [], []
    for i, (normal, corners) in enumerate(exterior(blocks)):
        points = [world(v) for v in corners]
        polygons.append(points)
        if planes:
            uf_model.data[i] = (nx.PLANE, points[0], rotate(normal), (), 0., 0., 1)
            edges = [edge(a, b) for a, b in zip(points, points[1:]+points[:1])]
            faces.append(NS(Tag=i, GetEdges=lambda current=edges: current))
    faces.extend(bore_faces(uf_model, holes, world))
    part = NS(PartUnits=1)
    body = NS(Tag=501, OwningPart=part, IsSolidBody=True, GetFaces=lambda: faces)
    report = report or nx.ModuleLog('', 'faceted_box.prt')
    with patch.object(nx, 'capture_mesh', return_value=mesh_from_polygons(polygons)):
        grid, _ = nx.Runner(part, NS(), uf_model, [body], report,
                            wall_mm, floor_mm).rebuild(solid=solid)
    return grid, world


def check_quad_connectivity(test, plan):
    """Build a second adjacency graph from shared *pairs* of node IDs."""
    nodes, elements = plan['points'], plan['elements']
    test.assertTrue(elements)
    test.assertEqual(len(nodes), len({tuple(round(x, 6) for x in p) for p in nodes}))
    test.assertEqual(len(plan['thickness']), len(elements))
    test.assertEqual(len(plan['regions']), len(elements))
    test.assertTrue(all(math.isfinite(t) and t > 0 for t in plan['thickness']))
    test.assertEqual({j for e in elements for j in e}, set(range(len(nodes))))
    test.assertEqual(len(elements), len({tuple(sorted(e)) for e in elements}))
    owners = {}
    adjacent = [set() for _ in elements]
    area = 0.
    for i, quad in enumerate(elements):
        test.assertEqual(len(quad), 4)
        test.assertEqual(len(set(quad)), 4)
        for a, b in zip(quad, quad[1:]+quad[:1]):
            key = tuple(sorted((a, b)))
            # A Foot attached at a wall can have a third incident element.
            incident = owners.setdefault(key, set())
            for j in incident:
                adjacent[i].add(j)
                adjacent[j].add(i)
            incident.add(i)
        # Independent area and winding checks on both triangles of a quad.
        p, q, r, s = [nodes[k] for k in quad]
        u, v, w = (nx.delta(t, p) for t in (q, r, s))
        n1, n2 = nx.cross(u, v), nx.cross(v, w)
        test.assertGreater(nx.dot(n1, n2), 0.)
        area += (math.sqrt(nx.dot(n1, n1))+math.sqrt(nx.dot(n2, n2)))/2
    test.assertAlmostEqual(plan['area'], area, delta=1.e-5)
    reached, stack = set(), [0]
    while stack:
        index = stack.pop()
        if index not in reached:
            reached.add(index)
            stack.extend(adjacent[index] - reached)
    test.assertEqual(len(reached), len(elements))
    return owners


class TestRoughEnvelope(unittest.TestCase):
    def assert_envelope(self, grid, world):
        self.assertEqual([tag for tag, _, _ in grid.blocks],
                         ['SHELL']*5 + ['FOOT']*4)
        # Probe well inside/outside each asymmetric pad. A bounding prism of
        # the whole assembly would wrongly occupy both 29 mm and 27 mm gaps.
        for lo, hi in FEET:
            y = (lo[1]+hi[1])/2
            tip, sign = (lo[0], -1) if lo[0] < 0 else (hi[0], 1)
            self.assertTrue(in_grid(grid, world((tip-sign, y, 1.5))))
            self.assertFalse(in_grid(grid, world((tip+sign, y, 1.5))))
            self.assertTrue(in_grid(grid, world((tip-sign*2, y, hi[2]-1))))
            self.assertFalse(in_grid(grid, world((tip-sign*2, y, hi[2]+1))))
        for p in [(-5, 31, 2), (108, 32, 2), (50, 30, 4), (50, 30, 29)]:
            self.assertFalse(in_grid(grid, world(p)), p)
        for p in [(50, 30, 1.5), (1, 30, 28), (99, 30, 28),
                  (50, 59, 28), (10, 1, 28)]:
            self.assertTrue(in_grid(grid, world(p)), p)

    def test_interrupted_front_and_fragmented_floor(self):
        grid, world = rebuild(interrupted_box(), planes=True)
        self.assert_envelope(grid, world)
        # A representative wall spans the slots and omits the internal ribs.
        self.assertTrue(in_grid(grid, world((25, 2, 20))))
        self.assertFalse(in_grid(grid, world((14, 9, 11))))

    def test_facets_without_analytic_plane_data(self):
        grid, world = rebuild(BASE + FEET)
        self.assert_envelope(grid, world)

    def assert_floor_and_opening(self, grid, height):
        # The nominal floor spans z=0 to 2.5 mm, regardless of total height.
        for z, material in ((-.25, False), (.25, True), (2.25, True),
                            (2.75, False), (height-.25, False)):
            self.assertEqual(in_grid(grid, (25, 30, z)), material, z)

    def test_tall_wide_feet_on_short_housing(self):
        # Two 8 mm pads cover most of a 12 mm side, leaving an 8 mm gap.
        body = [(lo, (hi[0], hi[1], 12 if hi[2] == 30 else hi[2]))
                for lo, hi in BASE]
        pads = [((-15, y, 0), (0, y+25, 8)) for y in (1, 34)]
        grid, _ = rebuild(body + pads + FEET[2:], holes=pad_holes(pads + FEET[2:]))
        self.assert_floor_and_opening(grid, 12)
        for y in (12, 46):
            self.assertTrue(in_grid(grid, (-14, y, 7)))
            self.assertFalse(in_grid(grid, (-10, y, 9)))
        self.assertFalse(in_grid(grid, (-3, 30, 1)))
        self.assertTrue(in_grid(grid, (1, 30, 11)))

    def test_long_supports_below_floor_do_not_invert_box(self):
        for depth in (25, 40, 60):
            with self.subTest(depth=depth):
                legs = [((x, y, -depth), (x+15, y+15, 0))
                        for x in (2, 83) for y in (2, 43)]
                holes = [(x, y, -depth, 2.5, 5.5)
                         for x, y in itertools.product((10, 90), (10, 50))]
                grid, _ = rebuild(BASE + legs, holes=holes)
                self.assert_floor_and_opening(grid, 30)
                for x, y in itertools.product((10, 90), (10, 50)):
                    self.assertTrue(in_grid(grid, (x, y, 1-depth)))
                self.assertFalse(in_grid(grid, (10, 30, -depth/2)))
                self.assertTrue(in_grid(grid, (1, 30, 29)))

    def test_tall_divider_does_not_set_height(self):
        grid, world = rebuild(BASE + FEET + [((50, 0, 2.5), (53, 60, 58))])
        self.assert_envelope(grid, world)
        self.assert_floor_and_opening(grid, 30)
        self.assertFalse(in_grid(grid, (51, 30, 40)))
        for x, y in ((1, 30), (99, 30), (25, 1), (25, 59)):
            self.assertTrue(in_grid(grid, (x, y, 29.99)))
            self.assertFalse(in_grid(grid, (x, y, 30.01)))

    def test_upper_boss_and_side_fins_are_not_feet(self):
        details = [((-7, 19, 16), (0, 26, 25)), ((100, 23, 12), (108, 26, 30)),
                   ((35, -7, 21), (38, 0, 26)), ((42, 60, 18), (47, 65, 23))]
        grid, world = rebuild(BASE + FEET + details)
        self.assertEqual(len(grid.blocks), 9)
        for point in ((.01, 35, 29), (99.99, 35, 29), (50, -6.99, 29), (50, 64.99, 29)):
            self.assertTrue(in_grid(grid, world(point)))
        for point in ((-.01, 35, 2), (100.01, 35, 2), (50, -7.01, 2), (50, 65.01, 2)):
            self.assertFalse(in_grid(grid, world(point)))
        self.assertFalse(in_grid(grid, world((50, 30, 20))))
        plan = nx.plan_mesh(grid, 8., None)
        self.assertTrue(plan['foot_edges'])
        check_quad_connectivity(self, plan)

    def test_stepped_pad_has_only_one_constant_thickness(self):
        # The narrower upper shoulder must not introduce a second CAD plate
        # or a thickness boundary inside this Foot's QUAD4 mesh.
        pad = [((-14, 4, 0), (0, 18, 4)), ((-9, 8, 4), (0, 15, 6))]
        grid, _ = rebuild(BASE + pad, holes=[(-5, 11.5, 0, 6, 5.5)])
        self.assertEqual(sum(tag == 'FOOT' for tag, _, _ in grid.blocks), 1)
        self.assertTrue(in_grid(grid, (-13., 5., 1.)))
        self.assertFalse(in_grid(grid, (-3., 10., 5.)))
        self.assertFalse(in_grid(grid, (-2., 19., 1.)))
        plan = nx.plan_mesh(grid, 8., None)
        values = {t for r, t in zip(plan['regions'], plan['thickness']) if r == 'FOOT'}
        self.assertEqual(values, {4.})
        self.assertTrue(plan['foot_edges'])
        check_quad_connectivity(self, plan)

    def test_close_opposing_foot_edges_keep_a_real_air_gap(self):
        # A 0.1 mm gap between pads must survive the simplification of
        # nearly coincident detail planes, in either order of occurrence.
        for end in (32., 36.):
            with self.subTest(end=end):
                pads = [((-10, 4, 0), (0, 18, 5)), ((-10, 18.1, 0), (0, end, 5))]
                grid, _ = rebuild(BASE + pads, holes=pad_holes(pads))
                self.assertEqual(sum(tag == 'FOOT' for tag, _, _ in grid.blocks), 2)
                for x in (-9., -5., -.1):
                    self.assertTrue(in_grid(grid, (x, 17.99, 3.)))
                    self.assertFalse(in_grid(grid, (x, 18.05, 3.)))
                    self.assertTrue(in_grid(grid, (x, 18.11, 3.)))

    def test_tilted_rows_of_posts_replace_all_four_walls(self):
        # Four rows of separate posts on a common floor, no continuous wall.
        posts = [((x, y, 2.5), (x+4, y+4, 30))
                 for x in range(0, 97, 16) for y in (0, 56)]
        posts.extend(((x, y, 2.5), (x+4, y+4, 30))
                     for x in (0, 96) for y in (12, 24, 36, 48))
        c, s = math.cos(.27), math.sin(.27)
        axes = ((c, 0., -s), (0., 1., 0.), (s, 0., c))
        grid, world = rebuild(BASE[:1] + posts + FEET, axes=axes)
        self.assert_envelope(grid, world)
        for p in ((2, 20, 27), (98, 20, 27), (10, 2, 24), (10, 58, 24)):
            self.assertTrue(in_grid(grid, world(p)))
        self.assertFalse(in_grid(grid, world((10, 5, 24))))
        self.assertAlmostEqual(grid.volume(), nx.plan_mesh(grid, 8., None)['volume'], places=4)

    def test_missing_front_uses_estimate_and_warns(self):
        report = nx.ModuleLog('', 'missing.prt')
        grid, world = rebuild(BASE[:3] + BASE[4:] + FEET, report=report)
        self.assert_envelope(grid, world)
        self.assertTrue(any('두께 추정' in w for w in report.warnings))
        self.assert_floor_and_opening(grid, 30)

    def test_manual_and_automatic_thickness_are_independent(self):
        for wall, floor in ((0., 3.25), (2.25, 0.), (2.25, 3.25)):
            grid, _ = rebuild(interrupted_box(), wall_mm=wall, floor_mm=floor)
            for x, y, dx, dy, auto in ((0, 30, 1, 0, 3), (100, 30, -1, 0, 5),
                                       (50, 0, 0, 1, 4), (50, 60, 0, -1, 6)):
                for offset in (-.1, .1):
                    t = (wall or auto) + offset
                    self.assertEqual(in_grid(grid, (x+t*dx, y+t*dy, 25)), offset < 0)
                    self.assertEqual(in_grid(grid, (50, 30, (floor or 2.5)+offset)), offset < 0)
            self.assertTrue(in_grid(grid, (-10, 6, 4)))
            self.assertFalse(in_grid(grid, (-10, 30, 4)))
            plan = nx.plan_mesh(grid, 8., None)
            by_region = list(zip(plan['regions'], plan['thickness']))
            self.assertEqual({t for r, t in by_region if r == 'FLOOR'}, {floor or 2.5})
            self.assertEqual({t for r, t in by_region if r == 'WALL'},
                             {wall} if wall else {3., 4., 5., 6.})

    def test_small_pad_height_variations_do_not_explode_mesh(self):
        report = nx.ModuleLog('', 'pad_heights.prt')
        pads = FEET[:-1] + [((100, 45, 0), (115, 59, 6.02))]
        grid, world = rebuild(BASE + pads, report=report, holes=pad_holes(pads))
        self.assert_envelope(grid, world)
        plan = nx.plan_mesh(grid, 8., None)
        self.assertLess(len(plan['elements']), 5000)
        self.assertTrue(any('미세 단차' in w for w in report.warnings))
        # Both right-hand roots must use the same cut in the vertical wall.
        levels = {plan['points'][k][2] for edge in plan['foot_edges'] for k in edge
                  if plan['points'][k][0] > 95}
        self.assertEqual(len(levels), 1)

    def test_desktop_controls_and_invalid_settings(self):
        ui = nx.LiveReview.__new__(nx.LiveReview)
        ui.report = nx.ModuleLog('', 'test.prt')
        ui.meta = {'candidates': [{'ids': [0]}]}
        reply = dict(action='start', index=0, size=8, step_mm=1., pocket_mm=3.25)
        ui.event = lambda name, wait: reply
        job = {}
        self.assertEqual(ui.choose(['test'], job, False), 'test')
        self.assertEqual(job,dict(size=8.))
        reply.update(step_mm=0.,pocket_mm=1.)
        self.assertEqual(ui.choose(['test'],job,False),'test')
        self.assertEqual(job,dict(size=0.))
        reply.update(step_mm=2.)
        with self.assertRaises(ValueError):
            ui.choose(['test'],job,False)
        reply.update(step_mm=1.,size=11.)
        self.assertEqual(ui.choose(['test'],job,False),'test')
        self.assertEqual(job,dict(size=11.))
        for invalid in (-1., math.nan, math.inf):
            reply['size'] = invalid
            with self.assertRaises(ValueError):
                ui.choose(['test'], {}, False)
        for wall, floor in ((35., 1.), (1., 30.)):
            with self.assertRaisesRegex(RuntimeError, '두께'):
                rebuild(BASE + FEET, wall_mm=wall, floor_mm=floor)

    def test_tilted_facets_preserve_assembly_position(self):
        # Rotate around two axes and translate. All directions differ from WCS.
        a, b = map(math.radians, (31, -26))
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        axes = ((ca, sa, 0.), (-sa*cb, ca*cb, sb), (sa*sb, -ca*sb, cb))
        grid, world = rebuild(BASE + FEET, axes=axes, origin=(138., -45., 76.))
        self.assert_envelope(grid, world)
        self.assertFalse(in_grid(grid, (50, 30, 1)))

    def test_one_conforming_mesh_including_feet(self):
        grid, world = rebuild(interrupted_box())
        self.assert_envelope(grid, world)
        plan = nx.plan_mesh(grid, 8., None)
        self.assertAlmostEqual(grid.volume(), plan['volume'], delta=1.e-4)
        self.assertGreater(plan['jac'], 0.)
        self.assertEqual(set(plan['regions']), {'FLOOR', 'WALL', 'FOOT'})
        owners = check_quad_connectivity(self, plan)
        contacts = {edge for edge, elements in owners.items()
                    if {plan['regions'][i] for i in elements} == {'FOOT', 'WALL'}}
        self.assertTrue(contacts)
        self.assertEqual(set(plan['foot_edges']), contacts)


if __name__ == '__main__':
    unittest.main()
