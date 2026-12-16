"""Box and mounting Foot sheets derived from independent exterior facets."""
import itertools
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from test_silhouette import (BASE, FEET, contains, edge,
                             mesh_from_polygons, model, nx, surfaces)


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
            report=None, wall_mm=None, floor_mm=None):
    def rotate(p):
        return tuple(sum(p[i]*axes[i][j] for i in range(3)) for j in range(3))

    def world(p):
        return tuple(a+b for a, b in zip(rotate(p), origin))

    def solid(p, tag):
        local = nx.project(nx.delta(p, origin), axes)
        return 1 if contains(blocks, local) else 2

    uf_model = model()
    uf_model.AskPointContainment = solid
    polygons, faces = [], []
    for i, (normal, corners) in enumerate(exterior(blocks)):
        points = [world(v) for v in corners]
        polygons.append(points)
        if planes:
            uf_model.data[i] = (nx.PLANE, points[0], rotate(normal), (), 0., 0., 1)
            edges = [edge(a, b) for a, b in zip(points, points[1:]+points[:1])]
            faces.append(NS(Tag=i, GetEdges=lambda current=edges: current))
    part = NS(PartUnits=1)
    body = NS(Tag=501, OwningPart=part, IsSolidBody=True, GetFaces=lambda: faces)
    report = report or nx.ModuleLog('', 'faceted_box.prt')
    options = {k: v for k, v in (('wall_mm', wall_mm), ('floor_mm', floor_mm)) if v is not None}
    with patch.object(nx, 'capture_mesh', return_value=mesh_from_polygons(polygons)):
        grid, _ = nx.Runner(part, NS(), uf_model, [body], report, **options).rebuild()
    return grid, world


def tiles(grid):
    return grid.tiles if getattr(grid, 'tiles', None) is not None else nx.shell_tiles(grid)


def on_sheet(grid, point):
    local = nx.project(point, grid.axes)
    return any(all(a-.001 <= x <= b+.001 for a, x, b in zip(lo, local, hi))
               for _, _, _, lo, hi, _ in tiles(grid))


def check_quad_connectivity(test, plan):
    """Build a second adjacency graph from shared *pairs* of node IDs."""
    nodes, elements = plan['points'], plan['elements']
    test.assertTrue(elements)
    test.assertEqual(plan['hex_count'], 0)
    test.assertLessEqual(set(plan['regions']), {'BOX', 'FOOT'})
    test.assertEqual(len(nodes), len({tuple(round(x, 6) for x in p) for p in nodes}))
    test.assertEqual(len(plan['thickness']), len(elements))
    test.assertEqual(len(plan['regions']), len(elements))
    test.assertTrue(all(math.isfinite(t) and t > 0 for t in plan['thickness']))
    test.assertEqual({j for e in elements for j in e}, set(range(len(nodes))))
    test.assertEqual(len(elements), len({tuple(sorted(e)) for e in elements}))
    owners = {}
    adjacent = [set() for _ in elements]
    area = foot_area = 0.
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
        patch = (math.sqrt(nx.dot(n1, n1))+math.sqrt(nx.dot(n2, n2)))/2
        area += patch
        if plan['regions'][i] == 'FOOT':
            foot_area += patch
    test.assertAlmostEqual(plan['foot_area'], foot_area, delta=1.e-5)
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
    def assert_envelope(self, grid, world, height=30., feet=FEET):
        # Blocks are recognition bounds only. The CAD output consists of
        # rectangular sheets with a zero dimension on their normal axis.
        self.assertEqual((grid.up, grid.sign), (2, 1))
        labels = ['BOX'] + ['FOOT']*len(feet)
        self.assertEqual([label for label, _, _ in grid.blocks], labels)
        up = nx.delta(world((0, 0, 1)), world((0, 0, 0)))
        self.assertAlmostEqual(nx.dot(up, grid.axes[grid.up]), 1., places=6)
        expected = [((0., 0., 0.), (100., 60., height))] + feet
        for (lo, hi), label in zip(expected, labels):
            points = [nx.project(world(p), grid.axes) for p in itertools.product(*zip(lo, hi))]
            a, b = nx.bounds_of(points)
            self.assertTrue(any(k == label and max(abs(x-y) for x, y in zip(a+b, p+q)) < .001
                                for k, p, q in grid.blocks), (label, lo, hi, grid.blocks))
        for role, axis, sign, lo, hi, thickness in tiles(grid):
            self.assertIn(role, ('BOX', 'FOOT'))
            self.assertGreater(thickness, 0.)
            self.assertEqual(lo[axis], hi[axis])
            self.assertTrue(all(lo[i] < hi[i] for i in range(3) if i != axis))
            if role == 'FOOT':
                self.assertEqual((axis, sign), (grid.up, -grid.sign))
        for z in (-.25, 0., .25, 2.75, height-.25, height, height+.25):
            self.assertEqual(on_sheet(grid, world((25, 30, z))), z in (0., height), z)

    def test_interrupted_front_and_fragmented_floor(self):
        grid, world = rebuild(interrupted_box(), planes=True)
        self.assert_envelope(grid, world)
        self.assertTrue(on_sheet(grid, world((25, 0, 20))))
        for p in ((14, 9, 11), (18, 9, 11), (-5, 31, 0), (108, 32, 0)):
            self.assertFalse(on_sheet(grid, world(p)))

    def test_facets_without_analytic_plane_data(self):
        grid, world = rebuild(BASE + FEET)
        self.assert_envelope(grid, world)
        self.assertEqual((grid.wall, grid.floor), (1., 1.))

    def test_tall_wide_feet_on_short_housing(self):
        # Two 8 mm pads cover most of a 12 mm side, leaving an 8 mm gap.
        body = [(lo, (hi[0], hi[1], 12 if hi[2] == 30 else hi[2]))
                for lo, hi in BASE]
        pads = [((-15, y, 0), (0, y+25, 8)) for y in (1, 34)] + FEET[2:]
        grid, world = rebuild(body + pads)
        self.assert_envelope(grid, world, height=12, feet=pads)
        self.assertFalse(on_sheet(grid, (-3, 30, 0)))

    def test_long_supports_below_floor_do_not_invert_box(self):
        for depth in (25, 40, 60):
            with self.subTest(depth=depth):
                legs = [((x, y, -depth), (x+15, y+15, 0))
                        for x in (2, 83) for y in (2, 43)]
                grid, world = rebuild(BASE + legs)
                self.assert_envelope(grid, world, feet=legs)
                self.assertFalse(on_sheet(grid, (10, 30, -depth/2)))
                plan = nx.plan_mesh(grid, 8., None)
                check_quad_connectivity(self, plan)
                # The pad replaces its patch of floor; no coincident second layer.
                self.assertAlmostEqual(plan['area'], 2*(100*60 + 100*30 + 60*30))
                self.assertAlmostEqual(plan['foot_area'], 4*15*15)
                for quad, role, t in zip(plan['elements'], plan['regions'], plan['thickness']):
                    if role == 'FOOT':
                        self.assertEqual(t, depth)
                        self.assertTrue(all(abs(plan['points'][i][2]) < .001 for i in quad))

    def test_tall_divider_does_not_raise_entire_housing(self):
        grid, world = rebuild(BASE + FEET + [((50, 0, 2.5), (53, 60, 58))])
        self.assert_envelope(grid, world)
        self.assertFalse(on_sheet(grid, (51, 30, 40)))

    def test_raised_side_bosses_do_not_become_feet(self):
        # Even a boss spanning nearly the whole side above the mounting
        # plane must not shift the wall outwards and swallow the true pads.
        right = [((100, 10, 12), (120, 45, 20)), ((100, 3, 16), (120, 60, 29))]
        for feet, boss in itertools.product((FEET, []), right):
            with self.subTest(pads=len(feet), boss=boss):
                bosses = [((-10, 18, 13), (0, 40, 18)), boss]
                grid, world = rebuild(BASE + feet + bosses)
                self.assert_envelope(grid, world, feet=feet)
                self.assertFalse(on_sheet(grid, (-5, 23, 14)))
                self.assertFalse(on_sheet(grid, (110, 23, 18)))

    def test_small_bosses_on_feet_do_not_change_shell_thickness(self):
        bosses = [((-10, 4, 5), (-8, 6, 22)), ((103, 49, 6), (105, 51, 14))]
        grid, world = rebuild(BASE + FEET + bosses)
        self.assert_envelope(grid, world)
        plan = nx.plan_mesh(grid, 8., None)
        self.assertEqual({t for t, role in zip(plan['thickness'], plan['regions'])
                          if role == 'FOOT'}, {4., 5., 6.})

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
        self.assertTrue(on_sheet(grid, world((10, 0, 24))))
        self.assertFalse(on_sheet(grid, world((10, 5, 24))))
        self.assertAlmostEqual(nx.plan_mesh(grid, 8., None)['area'], 21600+622, delta=.1)

    def test_missing_front_uses_remaining_outer_bounds(self):
        grid, world = rebuild(BASE[:3] + BASE[4:] + FEET)
        self.assert_envelope(grid, world)
        self.assertTrue(on_sheet(grid, (50, 0, 25)))

    def test_small_pad_height_variations_do_not_explode_mesh(self):
        pads = FEET[:-1] + [((100, 45, 0), (115, 59, 6.02))]
        grid, _ = rebuild(BASE + pads)
        plan = nx.plan_mesh(grid, 8., None)
        self.assertLess(len(plan['elements']), 5000)
        self.assertAlmostEqual(plan['foot_area'], 622.)
        self.assertEqual(len(grid.blocks), 5)

    def test_invalid_mesh_sizes_rejected(self):
        grid, _ = rebuild(BASE + FEET)
        for invalid in (0., -1., math.nan, math.inf):
            with self.assertRaises(ValueError):
                nx.plan_mesh(grid, invalid, None)

    def test_desktop_sheet_thickness_defaults_and_resume(self):
        ui = nx.LiveReview.__new__(nx.LiveReview)
        ui.report = nx.ModuleLog('', 'test.prt')
        ui.meta = {'candidates': [{'ids': [0]}]}
        reply = dict(action='start', index=0, size=8)
        ui.event = lambda name, wait: reply
        for wall, floor in itertools.product((0., 2.25), (0., 3.25)):
            with self.subTest(wall=wall, floor=floor):
                reply.update(step_mm=wall, pocket_mm=floor)
                job = {}
                self.assertEqual(ui.choose(['test'], job, False), 'test')
                self.assertEqual(job, dict(size=8., wall_mm=wall or 1., floor_mm=floor or 1.))
        for field, invalid in itertools.product(('step_mm', 'pocket_mm'), (-1., math.nan, math.inf)):
            with self.subTest(field=field, invalid=invalid):
                reply.update(step_mm=2., pocket_mm=3.)
                reply[field] = invalid
                with self.assertRaises(ValueError):
                    ui.choose(['test'], {}, False)
        # A resumed job uses the thicknesses stored with its sheets.
        reply.update(step_mm=7., pocket_mm=8.)
        job = {'wall_mm': 1.5, 'floor_mm': 2.5}
        self.assertIsNone(ui.choose(['test'], job, True))
        self.assertEqual(job, dict(size=8., wall_mm=1.5, floor_mm=2.5))

    def test_tilted_facets_preserve_assembly_position(self):
        a, b = map(math.radians, (31, -26))
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        axes = ((ca, sa, 0.), (-sa*cb, ca*cb, sb), (sa*sb, -ca*sb, cb))
        origin = (138., -45., 76.)
        grid, world = rebuild(BASE + FEET, axes=axes, origin=origin)
        self.assert_envelope(grid, world)
        self.assertFalse(on_sheet(grid, (50, 30, 1)))
        plan = nx.plan_mesh(grid, 8., None)
        check_quad_connectivity(self, plan)
        for quad, role in zip(plan['elements'], plan['regions']):
            pts = [nx.project(nx.delta(plan['points'][i], origin), axes) for i in quad]
            if role == 'FOOT':
                self.assertTrue(all(abs(p[2]) < .001 for p in pts))
            else:
                self.assertTrue(any(all(abs(p[k]-bound) < .001 for p in pts)
                                    for k, high in enumerate((100., 60., 30.))
                                    for bound in (0., high)))

    def test_six_box_sheets_and_conforming_foot_quads(self):
        for wall, floor in ((1., 1.), (2.25, 3.25)):
            with self.subTest(wall=wall, floor=floor):
                grid, world = rebuild(interrupted_box(), wall_mm=wall, floor_mm=floor)
                self.assert_envelope(grid, world)
                self.assertEqual((grid.wall, grid.floor), (wall, floor))
                plan = nx.plan_mesh(grid, 8., None)
                owners = check_quad_connectivity(self, plan)
                self.assertGreater(plan['jac'], 0.)
                nodes = plan['points']
                faces = {}
                pads = {}
                for q, role, t in zip(plan['elements'], plan['regions'], plan['thickness']):
                    pts = [nodes[i] for i in q]
                    a, b, c, d = pts
                    normal = nx.cross(nx.delta(b, a), nx.delta(d, a))
                    if role == 'FOOT':
                        self.assertTrue(all(p[2] == 0. for p in pts))
                        self.assertLess(normal[2], 0.)
                        pads[t] = pads.get(t, 0.) - normal[2]
                    else:
                        key, = [(k, bound) for k, high in enumerate((100., 60., 30.))
                                for bound in (0., high) if all(p[k] == bound for p in pts)]
                        k, bound = key
                        self.assertEqual(t, floor if key == (2, 0.) else wall)
                        self.assertGreater(normal[k] * (1 if bound else -1), 0.)
                        faces[key] = faces.get(key, 0.) + abs(normal[k])
                self.assertEqual(set(faces), {(i, b) for i, high in enumerate((100, 60, 30))
                                              for b in (0, high)})
                for (axis, _), area in faces.items():
                    self.assertAlmostEqual(area, (60*30, 100*30, 100*60)[axis])
                self.assertEqual(pads, {4.: 8*11, 5.: 12*12, 6.: 15*(12+14)})
                # Each side Foot meets a wall and the floor on the same edge.
                roots = 0.
                for (a, b), incident in owners.items():
                    labels = [plan['regions'][i] for i in incident]
                    if 'BOX' in labels and 'FOOT' in labels:
                        self.assertCountEqual(labels, ['BOX', 'BOX', 'FOOT'])
                        roots += math.dist(nodes[a], nodes[b])
                self.assertAlmostEqual(roots, 12+11+12+14)


if __name__ == '__main__':
    unittest.main()
