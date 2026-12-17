"""Local 3D partition, physical readback and logical QUAD4 ownership."""
import unittest
from test_plan_outline import FLAT, PADS
from test_rough import rebuild, check_quad_connectivity
from test_silhouette import nx, model, fake_body, volume


class Split(unittest.TestCase):
    def setUp(self):
        self.grid,_=rebuild(FLAT+PADS,holes=[])
        self.paths=nx._split_paths(self.grid)

    def test_native_partition_matches_contact_and_floor(self):
        self.assertEqual(len(self.paths),55)
        self.assertAlmostEqual(volume([(p,q) for _,p,q in self.paths]),self.grid.volume())
        for i,(region,l,h) in enumerate(self.grid.blocks,1):
            pieces=[(p,q) for name,p,q in self.paths if int(name.split('_')[2])==i]
            self.assertAlmostEqual(volume(pieces),nx.product3(nx.delta(h,l)))
            if region=='FOOT':
                self.assertEqual(pieces,[(l,h)])
            else:
                for p,q in pieces:
                    for k in (0,1):
                        self.assertFalse(any(p[k]<x<q[k] for x in self.grid.levels[k]))
                    for _,a,b in self.grid.blocks[5:]:
                        if i>1 and nx._contact(p,q,a,b,nx.EPS):
                            self.assertFalse(any(p[2]<z<q[2] for z in (a[2],b[2])))

    def stock(self):
        m=model()
        m.AskMassProps3d=lambda *args:([0,self.grid.volume()*1.e-9],[])
        axes=((.8,.6,0.),(-.48,.64,.6),(.36,-.48,.8))
        def world(p):
            return tuple(t+sum(p[j]*axes[j][i] for j in range(3))
                         for i,t in enumerate((77.,81.,-45.)))
        bodies=[]
        for name,p,q in self.paths:
            b=fake_body(m,[(p,q)],units=2,convert=world)
            b.Name=name
            bodies.append(b)
        return bodies[0].OwningPart,bodies,m

    def test_rotated_inches_shuffled_after_save(self):
        ip,bodies,m=self.stock()
        read=nx.read_box(ip,bodies[::-1],m,None)
        self.assertAlmostEqual(read.volume(),self.grid.volume(),places=5)
        plan=nx.plan_mesh(read,8.,None)
        check_quad_connectivity(self,plan)
        self.assertTrue(plan['foot_edges'])
        self.assertEqual(len(plan['elements']),len(nx.plan_mesh(self.grid,8.,None)['elements']))

    def test_missing_interior_piece_and_swapped_names(self):
        ip,bodies,m=self.stock()
        with self.assertRaisesRegex(RuntimeError,'Split'):
            nx.read_box(ip,bodies[:7]+bodies[8:],m,None)
        bodies[0].Name,bodies[2].Name=bodies[2].Name,bodies[0].Name
        with self.assertRaisesRegex(RuntimeError,'Split'):
            nx.read_box(ip,bodies,m,None)
