"""Default projection path. Hole-free flat H and ladder with original pad Z."""
import unittest
from unittest.mock import patch

from test_dummy_sections import source_blocks
from test_rough import rebuild, check_quad_connectivity
from test_silhouette import nx, in_grid, volume

FLAT=[((0,0,0),(100,60,2)), ((0,0,2),(3,60,12)), ((97,0,2),(100,60,12)),
      ((3,0,2),(97,3,12)), ((3,57,2),(97,60,12))]
PADS=[((-16,0,0),(0,12,4)),((-12,48,0),(0,60,5)),
      ((100,0,0),(114,12,3)),((100,48,0),(116,60,6))]


class PlanOutline(unittest.TestCase):
    def check(self,pads,extra=(),axes=nx.IDENTITY,origin=(0,0,0),base=FLAT):
        log=nx.ModuleLog('','H.prt')
        with patch.object(nx,'_bolt_bores',side_effect=AssertionError('projection must not depend on holes')):
            g,world=rebuild(base+pads+list(extra),holes=[],axes=axes,origin=origin,report=log)
        self.assertTrue(log.plan_outline)
        self.assertCountEqual(source_blocks(g,'FOOT',axes,origin),pads)
        self.assertEqual(source_blocks(g,'SHELL',axes,origin)[0],base[0])
        self.assertFalse(in_grid(g,world((50,30,7))))
        self.assertAlmostEqual(g.volume(),volume(base+pads),delta=.2)
        plan=nx.plan_mesh(g,8.,None)
        owners=check_quad_connectivity(self,plan)
        self.assertEqual(set(plan['foot_edges']),{e for e,ids in owners.items()
                         if {plan['regions'][i] for i in ids}=={'FOOT','WALL'}})
        points=[nx.project(nx.delta(pt,origin),axes) for pt in plan['points']]
        for p,q in pads:
            a=0 if p[0]<0 or q[0]>100 else 1
            b=1-a
            mid=(p[2]+q[2])*.5
            joints=[(u,v) for u,v in plan['foot_edges'] if all(
                    p[b]-.001<=points[j][b]<=q[b]+.001 and abs(points[j][2]-mid)<.001
                    and (points[j][a]<25)==(p[a]<0) for j in (u,v))]
            # The adjacent wall ends at the corner midsurface, half a wall
            # thickness inside the CAD perimeter at each flush end.
            span=min(q[b],(100,60)[b]-1.5)-max(p[b],1.5)
            self.assertAlmostEqual(sum(abs(points[u][b]-points[v][b]) for u,v in joints),span,delta=.002)

    def test_h_no_bores_unequal_heights(self):
        self.check(PADS)

    def test_rotated_ladder_and_elevated_low_pad(self):
        pads=PADS+[((-13,22,1),(0,34,6)),((100,25,0),(111,37,4))]
        self.check(pads,axes=((.8,.6,0.),(-.48,.64,.6),(.36,-.48,.8)),origin=(101.,45.,-65.))

    def test_plan_sideways_h(self):
        pads=[((x,y,0),(x+13,y+10,4)) for x in (0,87) for y in (-10,60)]
        self.check(pads)

    def test_shallow_bridge_and_small_step_are_absorbed(self):
        self.check(PADS,[((-2,12,0),(0,48,2)),((100,12,0),(103,48,2)),((-8,4,4),(0,8,5))])

    def test_one_sided_ladder_without_cylinders(self):
        self.check(PADS[:2]+[((-10,25,0),(0,35,5))])

    def test_short_tooth_is_not_scaled_to_longest(self):
        self.check(PADS+[((-3,24,0),(0,32,4))])

    def test_two_broad_feet_with_two_mm_gap(self):
        self.check([((-12,0,0),(0,29,4)),((-12,31,0),(0,60,4))])

    def test_single_opposing_and_full_width_pads(self):
        for pads in (PADS[:1],PADS[::2],[((-12,0,0),(0,60,7))]):
            with self.subTest(pads=pads):
                g,_=rebuild(FLAT+pads,holes=[])
                self.assertCountEqual(source_blocks(g,'FOOT'),pads)
                self.assertEqual(source_blocks(g,'SHELL')[0],FLAT[0])
                plan=nx.plan_mesh(g,8.,None)
                check_quad_connectivity(self,plan)
                self.assertTrue(plan['foot_edges'])
