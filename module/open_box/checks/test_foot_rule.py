"""Foot classification from native bores through to the connected shell mesh."""
import math
import unittest

from test_rough import check_quad_connectivity, exterior, rebuild
from test_silhouette import BASE, in_grid, mesh_from_polygons, nx, pad_holes, run_fixture, volume


SIDE = ((-14, 6, 0), (0, 18, 5))


class TestFootRule(unittest.TestCase):
    def assert_feet(self, grid, count):
        self.assertEqual([tag for tag, _, _ in grid.blocks],
                         ['SHELL']*5 + ['FOOT']*count)
        plan = nx.plan_mesh(grid, 8., None)
        owners = check_quad_connectivity(self, plan)
        self.assertEqual('FOOT' in plan['regions'], bool(count))
        self.assertEqual(bool(plan['foot_edges']), bool(count))
        for edge in plan['foot_edges']:
            regions = {plan['regions'][i] for i in owners[tuple(sorted(edge))]}
            self.assertIn('FOOT', regions)
            self.assertTrue(regions & {'WALL', 'FLOOR'})

    def test_diameter_in_millimetres_is_inclusive_for_both_part_units(self):
        for units in (1, 2):
            for diameter, count in ((4.99, 0), (5., 1), (5.01, 1)):
                with self.subTest(units=units, diameter=diameter):
                    grid, _ = run_fixture(BASE + [SIDE], units=units,
                                          holes=pad_holes([SIDE], diameter))
                    self.assert_feet(grid, count)
                    # An ineligible protrusion sets the outermost body line.
                    self.assertEqual(in_grid(grid, (-7, 35, 1)), not count)
                    # A qualifying bolt hole is filled in the rough rectangle.
                    self.assertTrue(in_grid(grid, (-7, 12, 2)))

    def test_open_circular_rims_do_not_cut_the_foot_or_shift_the_box(self):
        # A real cylindrical void in the triangulation, not just UF data.
        # A ring of 32 quadrilaterals joins each circular rim to the pad.
        pad=((-12,12,0),(0,24,5))
        blocks=BASE+[pad]
        facets=[vs for n,vs in exterior(blocks)
                if not (n[2] and min(p[0] for p in vs)<0)]
        def ring(z,r):
            out=[]
            for i in range(32):
                v=i*math.pi/16
                x,y=math.cos(v),math.sin(v)
                d=r or 6./max(abs(x),abs(y))
                out.append((round(-6+x*d,8),round(18+y*d,8),z))
            return out
        def bridge(u,v):
            for i in range(32):
                facets.append([u[i-1],u[i],v[i],v[i-1]])
        lower,upper=ring(0,2.5),ring(5,2.5)
        bridge(lower,ring(0,0))
        bridge(ring(5,0),upper)
        bridge(upper,lower)
        grid,_=run_fixture(blocks,holes=pad_holes([pad],5.),mesh=mesh_from_polygons(facets))
        self.assert_feet(grid,1)
        self.assertTrue(in_grid(grid,(-6,18,3)))
        self.assertFalse(in_grid(grid,(-6,39,1)))
        self.assertAlmostEqual(grid.volume(),volume(blocks))

    def test_no_hole_or_unrelated_floor_hole_leaves_pad_in_body(self):
        for holes in ([], [(50, 12, 0, 2.5, 8.)]):
            with self.subTest(holes=holes):
                grid, _ = rebuild(BASE + [SIDE], holes=holes)
                self.assert_feet(grid, 0)
                self.assertTrue(in_grid(grid, (-7, 35, 1)))

    def test_a_bore_only_qualifies_its_own_side_pad(self):
        other = ((100, 30, 0), (111, 45, 5))
        grid, _ = rebuild(BASE + [SIDE, other], holes=pad_holes([SIDE]))
        self.assert_feet(grid, 1)
        self.assertFalse(in_grid(grid, (-7, 35, 1)))
        self.assertTrue(in_grid(grid, (105, 12, 1)))

    def test_two_bores_share_one_rectangular_foot(self):
        pad = ((-14, 6, 0), (0, 34, 5))
        grid, _ = rebuild(BASE + [pad], holes=[(-7, 12, 0, 5, 5.), (-7, 28, 0, 5, 7.)])
        self.assert_feet(grid, 1)
        self.assertAlmostEqual(grid.volume(), volume(BASE + [pad]))

    def test_height_and_width_do_not_disqualify_a_drilled_edge(self):
        for pad in (((-14, 6, 20), (0, 18, 29)),     # above the floor
                    ((-14, 2, 0), (0, 58, 5)),       # over 85% of wall width
                    ((-14, 1, 0), (0, 59, 29))):     # over 93% of wall area
            with self.subTest(pad=pad):
                grid, _ = rebuild(BASE + [pad], holes=pad_holes([pad], 5.))
                self.assert_feet(grid, 1)
                self.assertAlmostEqual(grid.volume(), volume(BASE + [pad]))

    def test_underside_needs_contact_with_an_original_wall_band(self):
        # The original left wall occupies x=0..3. Changing the target shell
        # thickness must neither remove an edge pad nor promote an inner one.
        for x, wall, count in ((2, 0, 1), (40, 0, 0), (2, 1, 1), (7, 10, 0)):
            with self.subTest(x=x, wall=wall):
                pad = ((x, 10, -6), (x+12, 25, 0))
                grid, _ = rebuild(BASE + [pad], wall_mm=wall,
                                  holes=[(x+6, 17, -6, 2.5, 5.)])
                self.assert_feet(grid, count)
                self.assertAlmostEqual(nx._housing(grid).z[0], 0 if count else -6)

    def test_rotated_translated_body_uses_local_bore_and_pad_coordinates(self):
        c, s = math.cos(.63), math.sin(.63)
        axes = ((c, 0., -s), (0., 1., 0.), (s, 0., c))
        grid, world = rebuild(BASE + [SIDE], axes=axes, origin=(135., -31., 84.),
                              holes=pad_holes([SIDE], 5.), wall_mm=4., floor_mm=3.)
        self.assert_feet(grid, 1)
        self.assertTrue(in_grid(grid, world((-7, 12, 2))))
        self.assertFalse(in_grid(grid, world((-7, 35, 1))))


if __name__ == '__main__':
    unittest.main()
