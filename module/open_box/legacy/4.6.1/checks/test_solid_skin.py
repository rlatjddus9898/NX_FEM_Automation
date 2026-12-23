"""Check production geometry, split readback and 2D skin against independent dimensions."""
import unittest
from test_plan_outline import FLAT, PADS
import test_depth
from test_rough import rebuild,check_quad_connectivity
from test_silhouette import nx, fake_body, model, in_grid, volume


class SolidSkin(unittest.TestCase):
    def check(self,pads,axes=nx.IDENTITY,origin=(0,0,0),wall=0.,foot=0.):
        g,world=rebuild(FLAT+pads,holes=[],axes=axes,origin=origin,solid=True,
                        wall_mm=wall,floor_mm=foot)
        self.assertTrue(in_grid(g,world((50,30,8))))
        self.assertEqual(len(g.blocks),len(pads)+1)
        self.assertAlmostEqual(g.volume(),72000+volume(pads),delta=.25)
        paths=nx._split_paths(g)
        self.assertEqual(sum(name.startswith('MODULE_FOOT_') for name,p,q in paths),len(pads))
        m=model()
        m.AskMassProps3d=lambda *args:([0,g.volume()*1.e-9],[])
        bodies=[]
        for name,p,q in paths:
            b=fake_body(m,[(p,q)],units=2,convert=g.world)
            b.Name=name
            bodies.append(b)
        saved=nx.read_box(bodies[0].OwningPart,bodies[::-1],m,None,g)
        mesh=nx.plan_mesh(saved,8.,None)
        owners=check_quad_connectivity(self,mesh)
        def local(pt):
            return tuple(round(t,4) for t in nx.project(nx.delta(pt,origin),axes))
        pts=[local(pt) for pt in mesh['points']]
        faces=set()
        seen=set()
        for tag,t,quad in zip(mesh['regions'],mesh['thickness'],mesh['elements']):
            points=[pts[j] for j in quad]
            if tag=='BOX':
                self.assertEqual(t,wall or 1.)
                matches=[(k,v) for k,L in enumerate((100,60,12)) for v in (0,L)
                         if all(pt[k]==v for pt in points)]
                self.assertEqual(len(matches),1)
                faces.update(matches)
            else:
                self.assertEqual(tag,'FOOT')
                match=[(p,q) for p,q in pads if all(pt[2]==p[2] and
                       all(p[k]<=pt[k]<=q[k] for k in (0,1)) for pt in points)]
                self.assertEqual(len(match),1)
                p,q=match[0]
                self.assertAlmostEqual(t,foot or q[2]-p[2],delta=.001)
                seen.add((p,q))
                a,b,c,d=points
                self.assertLess(nx.cross(nx.delta(b,a),nx.delta(d,a))[2],0)
        self.assertCountEqual(seen,pads)
        self.assertEqual(len(faces),6)
        self.assertAlmostEqual(mesh['area'],15840+sum((q[0]-p[0])*(q[1]-p[1]) for p,q in pads),delta=.1)
        for edge,ids in owners.items():
            tags=[mesh['regions'][i] for i in ids]
            if 'BOX' in tags:
                self.assertEqual(tags.count('BOX'),2)
        self.assertAlmostEqual(sum(abs(pts[u][1]-pts[v][1]) for u,v in mesh['foot_edges']),
                               sum(q[1]-p[1] for p,q in pads),delta=.002)
        if pads:
            with self.assertRaises(RuntimeError):
                nx.read_box(bodies[0].OwningPart,bodies[1:],m,None,g)

    def test_solid_box_six_faces(self):
        self.check([])

    def test_h_actual_bottom_only(self):
        self.check(PADS)

    def test_manual_pshell_does_not_hollow_or_move_faces(self):
        self.check(PADS,wall=16.,foot=1.7)

    def test_rotated_ladder_elevated_foot_joins_side(self):
        self.check(PADS+[((-13,22,1),(0,34,6))],
                   ((.8,.6,0.),(-.48,.64,.6),(.36,-.48,.8)),(101.,45.,-65.))

    def test_highest_point_fills_entire_box(self):
        g,_=rebuild(test_depth.FrameHeight().frame(4),solid=True)
        self.assertTrue(in_grid(g,(50,30,29.9)))
        self.assertEqual(max(v[2] for v in nx.plan_mesh(g,8.,None)['points']),30.)
