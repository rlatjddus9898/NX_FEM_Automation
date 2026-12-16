"""Closed Box sheets, projected Foot patches and common QUAD4 edges."""
import collections
import itertools
import json
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from test_rough import rebuild
from test_silhouette import BASE, BOX, FEET, edge, model, nx


def grid_for(pads):
    return nx.grid_from_blocks(nx.IDENTITY, [('BOX', *BOX[0])] + [('FOOT', *p) for p in pads])


def owners(plan):
    result = collections.defaultdict(list)
    for i, q in enumerate(plan['elements']):
        for a, b in zip(q, q[1:] + q[:1]):
            result[tuple(sorted((a, b)))].append(i)
    return result


class ShellSeams(unittest.TestCase):
    def test_point_and_diagonal_contact_cannot_mask_a_detached_foot(self):
        for last in ((3, 6, 7, 8), (0, 6, 2, 7), (6, 7, 8, 9)):
            with self.subTest(last=last), self.assertRaises(RuntimeError):
                quads = [(0, 1, 2, 3), (1, 4, 5, 2), last]
                nx._check_shell_edges(quads, ['BOX', 'FOOT', 'FOOT'], None)

    def check_seams(self, grid, local=lambda p: p):
        plan = nx.plan_mesh(grid, 8., None)
        points = [tuple(round(x, 6) for x in local(p)) for p in plan['points']]
        self.assertEqual(len(set(points)), len(points))
        self.assertEqual(plan['hex_count'], 0)
        self.assertEqual(plan['volume'], 0.)
        self.assertAlmostEqual(plan['area'], 21600 + 622.)
        self.assertAlmostEqual(plan['foot_area'], 622.)
        self.assertEqual(plan['box_count'] + plan['foot_count'], len(plan['elements']))
        self.assertEqual(plan['elements'], [q for qs in plan['quads'].values() for q in qs])
        # All six outer planes carry outward normals. No midsurface offset.
        plane_area = collections.Counter()
        for e, region, t in zip(plan['elements'], plan['regions'], plan['thickness']):
            a, b, c, d = pts = [points[k] for k in e]
            n = nx.cross(nx.delta(b, a), nx.delta(d, a))
            if region == 'BOX':
                axis, = [j for j in range(3) if len({p[j] for p in pts}) == 1]
                level = a[axis]
                self.assertIn(level, (0., BOX[0][1][axis]))
                self.assertGreater(n[axis] * (1 if level else -1), 0.)
                plane_area[axis, level] += abs(n[axis])
            else:
                self.assertEqual(region, 'FOOT')
                self.assertEqual({p[2] for p in pts}, {0.})
                self.assertLess(n[2], 0.)
                pad, = [hi[2] for lo, hi in FEET
                        if all(lo[j] <= p[j] <= hi[j] for p in pts for j in (0, 1))]
                self.assertAlmostEqual(t, pad)
        self.assertEqual(len(plane_area), 6)
        for axis, level in plane_area:
            self.assertAlmostEqual(plane_area[axis, level], (1800., 3000., 6000.)[axis], places=4)

        # The base, side wall and Foot must use the same two endpoint IDs
        # along every segment of the root, with exactly three incident faces.
        intervals = [[] for _ in FEET]
        for pair, incident in owners(plan).items():
            roles = [plan['regions'][i] for i in incident]
            if 'FOOT' not in roles:
                self.assertEqual(len(incident), 2)
            elif 'BOX' in roles:
                self.assertCountEqual(roles, ['BOX', 'BOX', 'FOOT'])
                p, r = [points[i] for i in pair]
                k, = [k for k, (lo, hi) in enumerate(FEET)
                      if p[0] == r[0] == (0 if lo[0] < 0 else 100)
                      and all(lo[1] <= q[1] <= hi[1] for q in (p, r))]
                intervals[k].append(sorted((p[1], r[1])))
        for (lo, hi), segments in zip(FEET, intervals):
            cursor = lo[1]
            for start, end in sorted(segments):
                self.assertEqual(start, cursor)
                self.assertGreater(end, start)
                cursor = end
            self.assertEqual(cursor, hi[1])

    def test_rebuilt_box_all_four_seams(self):
        grid, _ = rebuild(BASE + FEET)
        self.check_seams(grid)

    def test_manual_thickness_keeps_six_planes_and_contact_edges(self):
        grid = grid_for(FEET)
        grid.wall, grid.floor = 2.25, 3.25
        plan = nx.plan_mesh(grid, 8., None)
        for q, t, role in zip(plan['elements'], plan['thickness'], plan['regions']):
            if role == 'BOX':
                bottom = all(plan['points'][i][2] == 0. for i in q)
                self.assertEqual(t, 3.25 if bottom else 2.25)
        self.check_seams(grid)

    def test_rotated_inch_prt_unordered_sheets_on_resume(self):
        c, s = math.cos(.51), math.sin(.51)
        axes = ((c, 0., -s), (0., -1., 0.), (-s, 0., -c))
        origin = (100., 70., 45.)

        def local(p):
            return nx.project(nx.delta(p, origin), axes)

        shift = nx.project(origin, axes)
        blocks = [('BOX' if i == 0 else 'FOOT',
                   tuple(x + y for x, y in zip(lo, shift)), tuple(x + y for x, y in zip(hi, shift)))
                  for i, (lo, hi) in enumerate(BOX + FEET)]
        grid = nx.grid_from_blocks(axes, blocks)
        m, ip, bodies = model(), NS(PartUnits=2), []
        for i, tile in enumerate(nx.shell_tiles(grid), 1):
            points = [nx.scaled(grid.world(p), 1./25.4) for p in nx._sheet_corners(tile)]
            edges = [edge(a, b) for a, b in zip(points, points[1:] + points[:1])]
            for e in edges:
                e.SolidEdgeType = 1
            m.data[i] = (nx.PLANE, points[0], nx.scaled(axes[tile[1]], tile[2]), (), 0., 0., 1)
            attrs = {'MODULE_SHEET': json.dumps(tile)}
            if i == 1:
                attrs['MODULE_AXES'] = json.dumps(axes)
            bodies.append(NS(Tag=i, Name='MODULE_%s_%04d' % (tile[0], i), OwningPart=ip,
                             IsSheetBody=True, IsSolidBody=False, IsBlanked=False,
                             GetStringUserAttribute=lambda key, n, a=attrs: a[key],
                             GetFaces=lambda tag=i: [NS(Tag=tag)],
                             GetEdges=lambda es=edges: es[::-1]))
        with patch.object(nx.NXOpen, 'Edge', NS(EdgeType=NS(Linear=1)), create=True):
            recovered = nx.read_box(ip, bodies[::-1], m, None)
        self.check_seams(recovered, local)

    def test_four_underside_pads_replace_floor_once_with_local_thickness(self):
        pads = [((x, y, -depth), (x+12, y+12, 0))
                for (x, y), depth in zip(itertools.product((8, 79), (8, 40)), (3, 4, 5, 6))]
        grid, _ = rebuild(BASE + pads)
        grid.floor = 2.5
        plan = nx.plan_mesh(grid, 6., None)
        self.assertAlmostEqual(plan['area'], 21600.)
        self.assertAlmostEqual(plan['foot_area'], 4*144.)
        lengths = collections.Counter()
        for (a, b), incident in owners(plan).items():
            self.assertEqual(len(incident), 2)
            if {'BOX', 'FOOT'} != {plan['regions'][i] for i in incident}:
                continue
            p, q = [plan['points'][k] for k in (a, b)]
            pad, = [k for k, (lo, hi) in enumerate(pads)
                    if all(lo[j] <= u[j] <= hi[j] for u in (p, q) for j in (0, 1))]
            self.assertEqual(p[2], 0.)
            self.assertEqual(q[2], 0.)
            lengths[pad] += math.dist(p, q)
            self.assertCountEqual([plan['thickness'][i] for i in incident], [2.5, -pads[pad][0][2]])
        for k in range(4):
            self.assertAlmostEqual(lengths[k], 48.)

    def test_corner_and_stacked_pads_never_double_count_material(self):
        corner = [((-10, -10, 0), (0, 1, 5)), ((0, -10, 0), (1, 0, 5))]
        stepped = [((-8, 8, -3), (4, 15, 0)), ((-8, 8, 0), (0, 15, 5)),
                   ((70, 12, -3), (85, 26, 0))]
        for pads, expected in ((corner, {5.: 120.}), (stepped, {8.: 56., 3.: 238.})):
            with self.subTest(pads=pads):
                plan = nx.plan_mesh(grid_for(pads), 8., None)
                actual = collections.Counter()
                for q, t, role in zip(plan['elements'], plan['thickness'], plan['regions']):
                    if role == 'FOOT':
                        a, b, c, d = (plan['points'][i] for i in q)
                        actual[t] -= nx.cross(nx.delta(b, a), nx.delta(d, a))[2]
                self.assertEqual(set(actual), set(expected))
                for t in expected:
                    self.assertAlmostEqual(actual[t], expected[t])

    def test_reopened_sheet_overlap_missing_lid_and_inverted_normals_rejected(self):
        grid = grid_for([])
        tiles = nx.shell_tiles(grid)
        role, axis, sign, lo, hi, t = tiles[0]
        wrong = (role, axis, -sign, lo, hi, t)
        for invalid in (tiles + tiles[:1], [x for x in tiles if not (x[1] == 2 and x[2] == 1)],
                        [wrong] + tiles[1:]):
            grid.tiles = invalid
            with self.subTest(count=len(invalid)), self.assertRaises(RuntimeError):
                nx.plan_mesh(grid, 8., None)


if __name__ == '__main__':
    unittest.main()
