"""Local ribs between drilled Feet must not move the Box wall into a Foot."""
import itertools
import unittest

from test_rough import check_quad_connectivity, exterior, rebuild
from test_silhouette import BASE, FEET, in_grid, mesh_from_polygons, nx, pad_holes, run_fixture


RIBS = [((-4, 24, 0), (0, 25, 1)), ((100, 24, 0), (105, 25, 1))]


def source_point(point, axes, origin):
    # The faceted preview stores world coordinates as single-precision floats.
    return tuple(round(value, 4) for value in nx.project(nx.delta(point, origin), axes))


def source_blocks(grid, region, axes=nx.IDENTITY, origin=(0, 0, 0)):
    """Measure in the fixture frame even if extraction swaps the two side axes."""
    return [nx.bounds_of(source_point(grid.world(p), axes, origin)
                         for p in itertools.product(*zip(lo, hi)))
            for name, lo, hi in grid.blocks if name == region]


class TestDummySections(unittest.TestCase):
    def check_dummy(self, ribs, pads=FEET, top=30, axes=nx.IDENTITY, origin=(0, 0, 0)):
        grid, world = rebuild(BASE + pads + ribs, axes=axes, origin=origin,
                              holes=pad_holes(pads))
        # Check both ends of each pad. Testing just the extreme tip misses
        # the case where the body expands and shortens it at the root.
        self.assertCountEqual(source_blocks(grid, 'FOOT', axes, origin), pads)
        floor, *walls = source_blocks(grid, 'SHELL', axes, origin)
        self.assertEqual(floor, BASE[0])
        self.assertEqual(len(walls), 4)
        sides = []
        for lo, hi in walls:
            self.assertEqual((lo[2], hi[2]), (2.5, top))
            axis = 0 if hi[0]-lo[0] < hi[1]-lo[1] else 1
            sides.append((axis, lo[axis], hi[axis]))
        self.assertCountEqual(sides, [(0, 0, 3), (0, 95, 100), (1, 0, 4), (1, 54, 60)])
        self.assertFalse(in_grid(grid, world((50, 30, 3))))
        grid.validate()

        plan = nx.plan_mesh(grid, 8., None)
        owners = check_quad_connectivity(self, plan)
        contacts = {edge for edge, indices in owners.items()
                    if {plan['regions'][i] for i in indices} == {'FOOT', 'WALL'}}
        self.assertEqual(contacts, set(plan['foot_edges']))
        # Every Foot shares a whole edge with its own wall at the midsurface.
        points = [source_point(p, axes, origin) for p in plan['points']]
        for lo, hi in pads:
            x = 1.5 if lo[0] < 0 else 97.5
            z = (lo[2]+hi[2])/2
            root = {k for k, (a, b, c) in enumerate(points)
                    if a == x and lo[1] <= b <= hi[1] and c == z}
            self.assertTrue(any(root.issuperset(edge) for edge in contacts), (lo, hi))

    def test_three_previously_buried_feet(self):
        # A global envelope of the ribs gave x=-12..109 and left one 6 mm stub.
        ribs = [((100, 20, 0), (109, 21, 1)), ((-12, 20, 0), (0, 21, 1))]
        pads = FEET[:3] + [((100, 45, 0), (108, 59, 6))]
        self.check_dummy(ribs, pads)

    def test_short_ribs_preserve_lengths_of_all_four_feet(self):
        self.check_dummy(RIBS)

    def test_distinct_tips_do_not_snap_to_shorter_neighbour(self):
        # Even without ribs, 3.9.9 shortened the 15 mm pad to 14.9 mm.
        pads = FEET[:3] + [((100, 45, 0), (114.9, 59, 6))]
        self.check_dummy([], pads)

    def test_small_high_point_does_not_raise_walls(self):
        self.check_dummy(RIBS + [((0, 27, 30), (3, 40, 36))], top=30)

    def test_rotated_and_translated_assembly(self):
        axes = ((.8, .6, 0.), (-.48, .64, .6), (.36, -.48, .8))
        self.check_dummy(RIBS, axes=axes, origin=(138., -45., 76.))

    def test_flange_crossing_bore_is_measured_back_to_the_wall(self):
        pad = ((-11, 6, 0), (0, 18, 6))
        blocks = BASE + [((-7, 0, 0), (0, 60, 3)), pad]
        report = nx.ModuleLog('', 'flange.prt')
        grid, _ = rebuild(blocks, holes=[(-5, 12, 0, 6, 5.)], report=report)
        self.assertEqual(source_blocks(grid, 'FOOT'), [pad])
        self.assertEqual(source_blocks(grid, 'SHELL')[0], BASE[0])
        self.assertTrue(any('돌출 길이' in row and '11 mm' in row for row in report.journal))
        check_quad_connectivity(self, nx.plan_mesh(grid, 8., None))

    def test_sloped_tip_keeps_furthest_edge_and_reports_the_length(self):
        pad = ((-13, 6, 0), (0, 18, 5))
        blocks = BASE + [pad]
        def slope(x, y, z):
            return (x + .5*z if x == -13 else x, y, z)
        mesh = mesh_from_polygons([[slope(*v) for v in face] for _,face in exterior(blocks)])
        grid, note = run_fixture(blocks, holes=pad_holes([pad]), mesh=mesh)
        self.assertEqual(source_blocks(grid, 'FOOT'), [pad])
        self.assertIn('Foot 돌출 길이', note)
        self.assertIn('13 mm', note)
        check_quad_connectivity(self, nx.plan_mesh(grid, 8., None))

    def test_low_opposing_pad_survives_undersize_hole_and_ribs(self):
        left, right = FEET[0], FEET[2]
        holes = pad_holes([left], 5.) + pad_holes([right], 4.99)
        grid, _ = rebuild(BASE + [left, right] + RIBS, holes=holes)
        self.assertCountEqual(source_blocks(grid, 'FOOT'), [left, right])


if __name__ == '__main__':
    unittest.main()
