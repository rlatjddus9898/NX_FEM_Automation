"""2D shell regressions against known dimensions, independent of NX CAE."""
import itertools
import math
import unittest

from test_rough import check_quad_connectivity, rebuild
from test_silhouette import BASE, FEET, fake_body, model, nx, volume


class ShellSeams(unittest.TestCase):
    def test_all_walls_topped_by_bosses_and_common_lower_flange(self):
        details = [((0,18,30),(3,24,38)), ((95,32,30),(100,36,38)),
                   ((13,0,30),(22,4,38)), ((44,54,30),(52,60,38)),
                   ((-2,0,0),(0,60,2))]
        grid, _ = rebuild(BASE + FEET + details)
        self.assertEqual(len(grid.blocks), 9)
        # Entire left wall shifts from x=0 to x=-2 at the continuous
        # flange, but the two left pads end at their original coordinates.
        body = 102*60*38 - 94*50*(38-2.5)
        pads = volume(FEET) - 2*(12*5 + 11*4)
        self.assertAlmostEqual(grid.volume(), body + pads)
        self.assertEqual(nx._housing(grid).z[2], 38.)
        self.check_seams(grid, left=-.5)

    def test_saved_stepped_foot_and_stacked_lip_are_refused(self):
        for extra in ([((-9,5,5),(0,12,8))], [((0,0,30),(3,60,36))]):
            blocks = [('SHELL', p, q) for p, q in BASE]
            blocks += [('FOOT', p, q) for p, q in FEET + extra]
            grid = nx.grid_from_blocks(nx.IDENTITY, blocks)
            with self.assertRaisesRegex(RuntimeError, '기존 Foot.*접합부'):
                nx.plan_mesh(grid, 8., None)

    def test_point_and_diagonal_contact_cannot_mask_a_detached_foot(self):
        # The first Foot shares a full edge with the wall, so an aggregate
        # count of shared edges alone would miss the disconnected second one.
        for last in ((3, 6, 7, 8), (0, 6, 2, 7), (6, 7, 8, 9)):
            with self.subTest(last=last):
                quads = [(0, 1, 2, 3), (1, 4, 5, 2), last]
                with self.assertRaises(RuntimeError):
                    nx._check_shell_edges(quads, ['WALL', 'FOOT', 'FOOT'], None)

    def check_seams(self, grid, local=lambda p: p, left=1.5):
        plan = nx.plan_mesh(grid, 8., None)
        owners = check_quad_connectivity(self, plan)
        points = [tuple(round(x, 4) for x in local(p)) for p in plan['points']]
        # At the five midsurfaces, these are the only valid wall planes.
        walls = {(0, left): 3., (0, 97.5): 5., (1, 2.): 4., (1, 57.): 6.}
        for e, region, t in zip(plan['elements'], plan['regions'], plan['thickness']):
            pts = [points[k] for k in e]
            if region == 'WALL':
                key, = [key for key in walls if all(p[key[0]] == key[1] for p in pts)]
                self.assertAlmostEqual(t, walls[key], places=4)
            elif region == 'FLOOR':
                self.assertEqual({p[2] for p in pts}, {1.25})
                self.assertAlmostEqual(t, 2.5, places=4)
            else:
                self.assertEqual(region, 'FOOT')
                # A full bounding plate across the gap between two pads fails.
                x, y, z = (sum(v)/4 for v in zip(*pts))
                pad, = [hi[2] for lo, hi in FEET if lo[1] < y < hi[1]
                        and (lo[0] < 0) == (x < 50)]
                self.assertAlmostEqual(t, pad, places=4)
                self.assertAlmostEqual(z, pad/2, places=4)

        def seam(region, axis, fixed, z, low, high):
            # Exact edge pairs must tile the full contact width with no holes,
            # doubled segments, point-only ties or coincident detached nodes.
            intervals = []
            for (a, b), incident in owners.items():
                if not {region, 'WALL'} <= {plan['regions'][i] for i in incident}:
                    continue
                p, q = points[a], points[b]
                if p[axis] == q[axis] == fixed and p[2] == q[2] == z:
                    start, end = sorted((p[1-axis], q[1-axis]))
                    if low <= start < end <= high:
                        intervals.append((start, end))
            cursor = low
            for start, end in sorted(intervals):
                self.assertEqual(start, cursor)
                cursor = end
            self.assertEqual(cursor, high, (region, axis, fixed, z, low, high, intervals))

        for axis, fixed in walls:
            bounds = (2., 57.) if axis == 0 else (left, 97.5)
            seam('FLOOR', axis, fixed, 1.25, *bounds)
        for lo, hi in FEET:
            wall = left if lo[0] < 0 else 97.5
            seam('FOOT', 0, wall, hi[2]/2, max(lo[1], 2.), min(hi[1], 57.))
        self.assertEqual(min(p[0] for p in points), -12.)
        self.assertEqual(max(p[0] for p in points), 115.)

    def test_rebuilt_box_all_eight_seams(self):
        grid, _ = rebuild(BASE + FEET)
        self.check_seams(grid)

    def test_manual_thickness_repositions_the_common_edges(self):
        grid, _ = rebuild(BASE + FEET, wall_mm=4., floor_mm=3.)
        plan = nx.plan_mesh(grid, 8., None)
        owners = check_quad_connectivity(self, plan)
        regions = plan['regions']
        self.assertEqual({t for t, r in zip(plan['thickness'], regions) if r == 'WALL'}, {4.})
        self.assertEqual({t for t, r in zip(plan['thickness'], regions) if r == 'FLOOR'}, {3.})
        contacts = set()
        for edge, incident in owners.items():
            pair = {regions[i] for i in incident}
            if {'WALL', 'FOOT'} <= pair:
                contacts.update((plan['points'][i][0], plan['points'][i][2]) for i in edge)
            if {'FLOOR', 'WALL'} <= pair:
                for i in edge:
                    self.assertAlmostEqual(plan['points'][i][2], 1.5)
        self.assertEqual(contacts, {(2., 2.5), (2., 2.), (98., 3.)})

    def test_rotated_inch_prt_unordered_bodies_on_resume(self):
        c, s = math.cos(.51), math.sin(.51)
        # Turn the open end downwards, then tilt and translate the part.
        def world(p):
            x, y, z = p
            return (100+x*c-z*s, 70-y, 45-x*s-z*c)

        def local(p):
            x, y, z = nx.delta(p, (100, 70, 45))
            return (x*c-z*s, -y, -x*s-z*c)

        m = model()
        m.AskMassProps3d = lambda *args: ([0, volume(BASE + FEET)*1.e-9], [])
        bodies = [fake_body(m, [b], units=2, convert=world) for b in BASE + FEET]
        for i, b in enumerate(bodies):
            b.Name = 'MODULE_%s_%04d' % ('SHELL' if i < 5 else 'FOOT', i+1)
        order = [bodies[i] for i in (8, 4, 2, 1, 6, 3, 7, 0, 5)]
        grid = nx.read_box(bodies[0].OwningPart, order, m, None)
        self.check_seams(grid, local)

    def test_four_underside_pads_are_bonded_patches_with_local_thickness(self):
        # Each footprint overlaps its wall's band while remaining within
        # the floor midsurface. All four edges must mate to the floor.
        pads = [((x, y, -depth), (x+12, y+12, 0))
                for (x, y), depth in zip(itertools.product((2, 84), (8, 40)), (3, 4, 5, 6))]
        holes = [(x+6, y+6, z, 2.5, 5.5) for (x,y,z), _ in pads]
        grid, _ = rebuild(BASE + pads, holes=holes)
        plan = nx.plan_mesh(grid, 6., None)
        owners = check_quad_connectivity(self, plan)
        lengths = [0.] * len(pads)
        for (a, b), elements in owners.items():
            if {'FLOOR', 'FOOT'} != {plan['regions'][i] for i in elements}:
                continue
            p, q = [plan['points'][k] for k in (a, b)]
            self.assertAlmostEqual(p[2], 1.25)
            self.assertAlmostEqual(q[2], 1.25)
            pad, = [k for k, (lo, hi) in enumerate(pads)
                    if all(lo[j] <= u[j] <= hi[j] for u in (p, q) for j in (0, 1))]
            lengths[pad] += math.dist(p, q)
            foot, = [i for i in elements if plan['regions'][i] == 'FOOT']
            self.assertAlmostEqual(plan['thickness'][foot], 2.5-pads[pad][0][2])
        for perimeter in lengths:
            self.assertAlmostEqual(perimeter, 48.)

    def test_midsurface_extensions_do_not_double_count_pad_material(self):
        # At a corner the two projected root extensions cover the same 5 mm.
        corner = [((-10, -10, 0), (0, 1, 5)), ((0, -10, 0), (1, 0, 5))]
        # Along the side the 3 mm underside and 5 mm top layers add to 8 mm.
        # Under the floor only 3 mm is added to the original 2.5 mm floor.
        stepped = [((-8, 8, -3), (4, 15, 0)), ((-8, 8, 0), (0, 15, 5)),
                   ((81, 12, -3), (96, 26, 0))]
        corner_holes = [(-5, -5, 0, 5, 5.5)]
        step_holes = [(-4, 11.5, -3, 5, 5.5), (88, 19, -3, 2.5, 5.5)]
        for pads, holes, expected in ((corner, corner_holes, {5.}),
                                      (stepped, step_holes, {8., 5.5})):
            with self.subTest(pads=pads):
                grid, _ = rebuild(BASE + pads, holes=holes)
                plan = nx.plan_mesh(grid, 8., None)
                check_quad_connectivity(self, plan)
                actual = {t for t, region in zip(plan['thickness'], plan['regions'])
                          if region == 'FOOT'}
                self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
