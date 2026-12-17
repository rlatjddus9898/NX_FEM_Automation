"""Independent drilled pads on opposing walls, with local root ledges."""
import unittest
from test_dummy_sections import source_blocks
from test_silhouette import BASE, pad_holes, nx
from test_rough import rebuild, check_quad_connectivity


class Ladder(unittest.TestCase):
    def check_shape(self, pads, ledges, holes=None, axes=nx.IDENTITY):
        origin=(68.,-4.,91.)
        grid,_=rebuild(BASE+pads+ledges, holes=pad_holes(pads,5.) if holes is None else holes,
                       axes=axes,origin=origin)
        self.assertCountEqual(source_blocks(grid,'FOOT',axes,origin),pads)
        shell=source_blocks(grid,'SHELL',axes,origin)
        self.assertEqual(len(shell),5)
        self.assertEqual(shell[0],BASE[0])
        plan=nx.plan_mesh(grid,8.,None)
        check_quad_connectivity(self,plan)
        self.assertTrue(plan['foot_edges'])
        pts=[nx.project(nx.delta(v,origin),axes) for v in plan['points']]
        for lo,hi in pads:
            a=0 if lo[0]<0 or hi[0]>100 else 1
            b=1-a
            middle=((1.5,97.5),(2.,57.))[a][int(lo[a]>=0)]
            shared=[(u,v) for u,v in plan['foot_edges'] if all(
                abs(pts[j][a]-middle)<.001 and lo[b]-.001<=pts[j][b]<=hi[b]+.001
                for j in (u,v))]
            self.assertAlmostEqual(sum(abs(pts[u][b]-pts[v][b]) for u,v in shared),
                                   hi[b]-lo[b],delta=.001)
        self.assertTrue(all(len(e)==4 for e in plan['elements']))

    def test_h_opposed_pairs_with_root_ledge(self):
        pads=[((x,y,0),(x+12,y+10,5)) for x in (-12,100) for y in (3,46)]
        self.check_shape(pads,[((-2,3,0),(0,56,2)),((100,3,0),(102,56,2))])

    def test_unequal_ladder_on_rotated_body(self):
        pads=[((-12,3,0),(0,13,5)),((-11,22,0),(0,33,6)),((-9,44,0),(0,55,4)),
              ((100,3,0),(115,13,5)),((100,22,0),(112,33,6)),((100,44,0),(110,55,4))]
        self.check_shape(pads,[((-2,3,0),(0,55,2)),((100,3,0),(103,55,2))],
                         axes=((.8,.6,0.),(-.48,.64,.6),(.36,-.48,.8)))

    def test_shallow_notch_between_pads(self):
        pads=[((-12,4,0),(0,24,5)),((-12,24.4,0),(0,51,5))]
        self.check_shape(pads,[((-3,24,0),(0,24.4,5))])

    def test_projected_ladder_includes_teeth_with_small_bores(self):
        pads=[((-12,y,0),(0,y+10,5)) for y in (3,42)]
        # All three protrusions exist in the projected perimeter.
        self.check_shape(pads+[((-12,22,0),(0,32,5))],[((-2,3,0),(0,52,2))],
                         pad_holes(pads,5.)+[(-6,27,0,5,4.99)])

    def test_three_pads_along_y_with_different_ledge_depths(self):
        pads=[((x,-12,0),(x+12,0,5)) for x in (4,39,81)]
        self.check_shape(pads,[((16,-2,0),(39,0,2)),((51,-4,0),(81,0,2))])

    def test_one_pad_with_two_bores_is_one_foot(self):
        self.check_shape([((-12,3,0),(0,53,5))],[],[(-6,8,0,5,5.),(-6,48,0,5,5.)])
