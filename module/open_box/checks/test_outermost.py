"""The Box follows every non-Foot extreme in the original part's frame."""
import itertools
import math
import unittest

from test_rough import check_quad_connectivity, rebuild
from test_silhouette import BASE, FEET, in_grid, nx, run_fixture, facet_mesh


FINS = [((-4, 21, 16), (0, 24, 25)), ((100, 29, 16), (106, 32, 25)),
        ((35, -3, 18), (38, 0, 25)), ((42, 60, 18), (47, 64, 25))]
LEDGE = [((3, 0, 30), (17, 4, 31.25))]


class OutermostBox(unittest.TestCase):
    def check_bounds(self, grid, local, lo, hi):
        # The CAD wall names may exchange X and Y after a rotation. Compare
        # corners in the known source frame, independent of the inferred axes.
        def bounds(blocks):
            pts = [local(grid.world(p)) for _, a, b in blocks
                   for p in itertools.product(*zip(a, b))]
            return tuple(min(v) for v in zip(*pts)), tuple(max(v) for v in zip(*pts))

        def compare(actual, expected):
            for p, q in zip(actual, expected):
                for x, y in zip(p, q):
                    self.assertAlmostEqual(x, y, delta=.001)

        self.assertEqual([tag for tag, _, _ in grid.blocks], ['SHELL']*5 + ['FOOT']*4)
        compare(bounds(grid.blocks[:5]), (lo, hi))
        for wall in grid.blocks[1:5]:
            self.assertAlmostEqual(bounds([wall])[1][2], hi[2], delta=.001)

        # Growing the four walls only trims the covered part of each pad.
        # Its tip, width, thickness and location must remain unchanged.
        pads = sorted((bounds([b]) for b in grid.blocks[5:]), key=lambda box: box[0][1])
        for actual, (a, b) in zip(pads, sorted(FEET, key=lambda box: box[0][1])):
            if a[0] < 0:
                compare(actual, (a, (lo[0], b[1], b[2])))
            else:
                compare(actual, ((hi[0], a[1], a[2]), b))

        plan = nx.plan_mesh(grid, 8., None)
        owners = check_quad_connectivity(self, plan)
        points = [local(p) for p in plan['points']]
        self.assertAlmostEqual(max(p[2] for p in points), hi[2], delta=.001)
        joints = {edge for edge, cells in owners.items()
                  if {'FOOT', 'WALL'} <= {plan['regions'][i] for i in cells}}
        self.assertEqual(set(plan['foot_edges']), joints)
        for a, b in FEET:
            # Each pad must share an actual edge with its own side of the Box.
            self.assertTrue(any(all((points[k][0] < 50) == (a[0] < 0)
                                    and a[1]-.001 <= points[k][1] <= b[1]+.001
                                    for k in edge) for edge in joints), (a, b))

    def test_single_narrow_raised_edge_on_17_mm_frame_sets_30_mm_height(self):
        low = [(a, (x, y, min(z, 17))) for a, (x, y, z) in BASE]
        edge = [((.25, 22.1, 17), (1.25, 22.35, 30))]
        grid, _ = rebuild(low + FEET + edge)
        self.check_bounds(grid, tuple, (0, 0, 0), (100, 60, 30))
        self.assertTrue(in_grid(grid, (99, 32, 29.99)))
        self.assertFalse(in_grid(grid, (50, 30, 29.99)))

    def test_upper_fins_and_ledge_extend_all_walls_but_feet_do_not(self):
        grid, _ = rebuild(BASE + FINS + LEDGE + FEET)
        self.check_bounds(grid, tuple, (-4, -3, 0), (106, 64, 31.25))
        for p in ((-3.99, 17, 31), (105.99, 17, 31), (70, -2.99, 31), (70, 63.99, 31)):
            self.assertTrue(in_grid(grid, p))
        for p in ((-4.01, 30, 1), (106.01, 30, 1), (50, 30, 15)):
            self.assertFalse(in_grid(grid, p))

    def test_overhang_above_a_foot_still_sets_the_outer_wall(self):
        # In plan view this entire fin is hidden inside the first pad.
        # The 15 mm vertical gap distinguishes it from a shoulder on that pad.
        overhang = [((-5, 5, 20), (0, 11, 24))]
        grid, _ = rebuild(BASE + FEET + overhang)
        self.check_bounds(grid, tuple, (-5, 0, 0), (100, 60, 30))
        self.assertTrue(in_grid(grid, (-4.99, 30, 28)))
        self.assertFalse(in_grid(grid, (-5.01, 30, 3)))

    def test_rotated_housing_keeps_boss_height_and_foot_tips_with_manual_gauges(self):
        a, b = math.radians(31), math.radians(-26)
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        axes = ((ca, sa, 0.), (-sa*cb, ca*cb, sb), (sa*sb, -ca*sb, cb))
        origin = (138., -45., 76.)
        boss = [((45, 22, 2.5), (49, 25, 38))]
        grid, world = rebuild(BASE + FEET + FINS + LEDGE + boss, axes=axes,
                              origin=origin, wall_mm=2.25, floor_mm=1.75)

        def local(p):
            return tuple(sum((p[i]-origin[i])*v[i] for i in range(3)) for v in axes)

        self.check_bounds(grid, local, (-4, -3, 0), (106, 64, 38))
        self.assertTrue(in_grid(grid, world((-1.76, 25, 37.99))))
        self.assertFalse(in_grid(grid, world((-1.74, 25, 37.99))))
        self.assertFalse(in_grid(grid, world((47, 23, 3))))
        self.assertTrue(in_grid(grid, world((47, 23, 1.74))))
        self.assertFalse(in_grid(grid, world((47, 23, 1.76))))

    def test_native_edges_restore_a_narrow_ledge_omitted_from_display(self):
        blocks = BASE + FEET
        tab = ((0, 21, 30), (1, 21.05, 33.75))
        grid, _ = run_fixture(blocks + [tab], mesh=facet_mesh(blocks))
        self.check_bounds(grid, tuple, (0, 0, 0), (100, 60, 33.75))

    def test_tall_boss_bonded_only_to_foot_does_not_count_toward_box(self):
        boss = ((-9, 5, 5), (-3, 10, 36))
        for method in (rebuild, run_fixture):
            grid, _ = method(BASE + FEET + [boss])
            self.check_bounds(grid, tuple, (0, 0, 0), (100, 60, 30))

    def test_extreme_foot_lengths_do_not_enlarge_or_turn_the_housing(self):
        for d in (80, 125, 400):
            grid, _ = rebuild(BASE + [((-d, 2, 0), (0, 14, 5))],
                              holes=[(-d+6, 8, 0, 5, 5.5)])
            self.assertEqual(len(grid.blocks), 6)
            self.assertAlmostEqual(max(v[2] for v in nx.plan_mesh(grid, 8., None)['points']), 30.)
            self.assertTrue(in_grid(grid, (-d+.1, 4, 4)))
            self.assertTrue(in_grid(grid, (.1, 40, 29.99)))
            self.assertFalse(in_grid(grid, (-.1, 40, 1)))

    def test_foot_wrap_around_corner_does_not_extend_transverse_wall(self):
        grid, _ = rebuild(BASE + [((-10, 0, 0), (0, 18, 4)), ((-8, -10, 0), (0, 0, 4))],
                          holes=[(-5, 9, 0, 4, 5.5)])
        self.assertTrue(in_grid(grid, (-7, -9, 3)))
        self.assertFalse(in_grid(grid, (40, -1, 2)))
        self.assertTrue(in_grid(grid, (40, 1, 29)))
        self.assertEqual(len(grid.blocks), 6)
        self.assertTrue(nx.plan_mesh(grid, 8., None)['foot_edges'])

    def test_pad_completely_inside_new_outline_is_not_shifted_outwards(self):
        report = nx.ModuleLog('', 'short-pad.prt')
        grid, _ = rebuild(BASE + FEET + [((-9, 24, 20), (0, 31, 23))], report=report)
        self.assertTrue(in_grid(grid, (-8.99, 30, 29)))
        self.assertFalse(in_grid(grid, (-9.01, 47, 1)))
        self.assertEqual(len(grid.blocks), 8)
        self.assertTrue(any('장착부 후보 1개' in w for w in report.warnings))
        self.assertTrue(nx.plan_mesh(grid, 8., None)['foot_edges'])


if __name__ == '__main__':
    unittest.main()
