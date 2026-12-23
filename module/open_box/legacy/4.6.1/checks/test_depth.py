"""An actual 30 mm section must not inherit a neighbouring 17 mm thickness."""
import math
import unittest

from test_rough import rebuild
from test_silhouette import BASE, FEET, in_grid, nx, volume


class MeasuredThickness(unittest.TestCase):
    def check_box(self, height, floor, front, back):
        # Exterior triangles of one hollow solid. Rays along Y cross two
        # distinct walls, rays through the middle from below cross only the floor.
        blocks = [((0, 0, 0), (150, 90, floor)),
                  ((0, 0, floor), (17, 90, height)),
                  ((133, 0, floor), (150, 90, height)),
                  ((17, 0, floor), (133, front, height)),
                  ((17, 90-back, floor), (133, 90, height))]
        grid, _ = rebuild(blocks)
        for offset in (-.1, .1):
            for point in ((75, front+offset, height-1),
                          (75, 90-back-offset, height-1),
                          (75, 45, floor+offset)):
                self.assertEqual(in_grid(grid, point), offset < 0, point)
        self.assertAlmostEqual(grid.volume(), volume(blocks))
        # Check thickness *and* placement at each individual midsurface.
        plan = nx.plan_mesh(grid, 8., None)
        planes = set()
        for element, tag, t in zip(plan['elements'], plan['regions'], plan['thickness']):
            coordinates = zip(*(plan['points'][i] for i in element))
            (axis, level), = [(k, v[0]) for k, v in enumerate(coordinates) if max(v) == min(v)]
            planes.add((tag, axis, level, t))
        self.assertEqual(planes, {('FLOOR', 2, floor/2, floor),
                                  ('WALL', 0, 8.5, 17.), ('WALL', 0, 141.5, 17.),
                                  ('WALL', 1, front/2, front), ('WALL', 1, 90-back/2, back)})

    def test_full_wall_thicker_than_32_percent_of_span(self):
        for pair in ((30, 17), (17, 30), (30, 30)):
            with self.subTest(pair=pair):
                self.check_box(80, 12, *pair)

    def test_full_floor_thicker_than_32_percent_of_height(self):
        self.check_box(85, 30, 17, 17)

    def test_two_thick_walls_leave_a_five_mm_opening(self):
        blocks = [((0, 0, 0), (160, 65, 30)), ((0, 0, 30), (17, 65, 85)),
                  ((143, 0, 30), (160, 65, 85)), ((17, 0, 30), (143, 30, 85)),
                  ((17, 35, 30), (143, 65, 85))]
        grid, _ = rebuild(blocks)
        self.assertEqual(nx._housing(grid).z, (0., 30., 85.))
        self.assertAlmostEqual(grid.volume(), volume(blocks))
        self.assertFalse(in_grid(grid, (65, 32.5, 80)))
        self.assertTrue(in_grid(grid, (65, 16.99, 80)))

    def test_thinner_seventeen_mm_sections_are_not_expanded(self):
        self.check_box(85, 17, 17, 17)


class FrameHeight(unittest.TestCase):
    LOW = [(lo, (x, y, min(z, 17))) for lo, (x, y, z) in BASE]
    CORNERS = [(0, 0), (100, 0), (0, 60), (100, 60)]

    def frame(self, size, count=4):
        posts = [((max(0, x-size), max(0, y-size), 17),
                  (min(x+size, 100), min(y+size, 60), 30))
                 for x, y in self.CORNERS[:count]]
        return self.LOW + posts + FEET

    def test_corner_posts_do_not_raise_cad_or_mesh(self):
        for size in (2, 4, 8):
            with self.subTest(size=size):
                grid, _ = rebuild(self.frame(size))
                self.assertAlmostEqual(grid.volume(), volume(self.LOW+FEET))
                self.assertTrue(in_grid(grid, (1, 30, 16.99)))
                self.assertFalse(in_grid(grid, (1, 30, 17.01)))
                self.assertFalse(in_grid(grid, (7, 7, 16.99)))
                self.assertEqual(len(grid.blocks), 9)
                plan = nx.plan_mesh(grid, 8., None)
                self.assertEqual(max(p[2] for p in plan['points']), 17.)
                self.assertTrue(plan['foot_edges'])

    def test_local_corners_do_not_set_height(self):
        for count in (1, 2, 3):
            grid, _ = rebuild(self.frame(8, count))
            self.assertEqual(nx._housing(grid).z, (0., 2.5, 17.))
            self.assertEqual(len(grid.blocks), 9)

    def test_rotated_upside_down_frame_keeps_height_but_removes_boss(self):
        c, s = math.cos(.44), math.sin(.44)
        axes = ((c, 0., -s), (0., -1., 0.), (-s, 0., -c))
        grid, world = rebuild(self.frame(8) + [((45, 22, 2.5), (53, 34, 52))],
                              axes=axes, origin=(140., -75., 23.))
        self.assertTrue(in_grid(grid, world((1, 26, 16.99))))
        self.assertFalse(in_grid(grid, world((1, 26, 17.01))))
        self.assertFalse(in_grid(grid, world((50, 25, 47))))
        self.assertEqual(len(grid.blocks), 9)

    def test_two_long_high_walls_outweigh_short_low_walls(self):
        raised=[((3,0,17),(95,4,30)),((3,54,17),(95,60,30))]
        for feet in ([],FEET):
            grid,_=rebuild(self.LOW+raised+feet)
            self.assertEqual(nx._housing(grid).z,(0.,2.5,30.))
            self.assertAlmostEqual(grid.volume(),volume(BASE+feet))

    def test_isolated_high_wall_does_not_raise_split_or_mesh(self):
        grid,_=rebuild(self.LOW+[((3,0,17),(95,4,30))]+FEET)
        self.assertEqual(nx._housing(grid).z,(0.,2.5,17.))
        self.assertEqual(max(q[2] for name,p,q in nx._split_paths(grid)),17.)
        self.assertEqual(max(p[2] for p in nx.plan_mesh(grid,8.,None)['points']),17.)

    def test_clear_height_and_total_height_labelled_separately(self):
        blocks = [((x, y, 13 if z else 0), (a, b, c if z else 13))
                  for (x, y, z), (a, b, c) in BASE]
        grid, _ = rebuild(blocks + FEET)
        self.assertEqual(nx._housing(grid).z, (0., 13., 30.))
        info = nx.dimension_info(grid)
        self.assertIn('전체 높이 30 mm', info)
        self.assertIn('바닥 두께 13 mm', info)
        self.assertIn('바닥 위 벽 높이 17 mm', info)


if __name__ == '__main__':
    unittest.main()
