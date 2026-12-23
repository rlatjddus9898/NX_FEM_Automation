"""Red before 4.7.3. The last group need not be where the mismatch occurred."""
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import test_panel52 as p
from test_panel52 import nx,direct,Table,specs,optic
class Recheck(unittest.TestCase):
    setUp=p.Panel52.setUp
    assign=p.Panel52.assign
    apply=p.Panel52.apply
    def transfer(self):
        t=direct(333,['Solar Absorptivity','IR Emissivity'])
        editor=NS(PropertyTable=t,Commit=Mock(),Destroy=Mock(),Validate=lambda:True)
        self.manager.CreateCollectorBuilder=lambda *a:editor
        self.assign(t)
        self.manager.CreateCollectorBuilder=lambda *a:None
        return t
    def test_builder_becomes_collector(self):
        self.transfer()
        self.apply()
        self.plan['properties_reopen']=True
        self.apply()
        self.assertFalse(self.plan['pending_optics'])
    def test_real_loss_still_fails(self):
        t=self.transfer()
        t.data['IR Emissivity']=.85
        with self.assertRaisesRegex(RuntimeError,'불일치'):
            self.apply()
    def test_actual_lost_card_cannot_use_defaults(self):
        k='Top Optical Property'
        t=direct(88,[k,'Solar Absorbance','IR Emissivity'])
        t.kind[k]='NamedPropertyTable';t.desc[k]='Thermo Optical'
        t.data.update({k:optic(66),'Solar Absorbance':.2,'IR Emissivity':.05})
        self.assign(t)
        t.keys.remove(k)
        with self.assertRaisesRegex(RuntimeError,'광학|경로'):
            self.apply()
    def test_foot_last_but_box_missing(self):
        c=direct(112,['Solar Absorptivity','IR Emissivity'])
        d=direct(122,['Solar Absorptivity','IR Emissivity'])
        boxes={10:NS(Tag=31,ElementPropertyTable=None,MeshCollector=NS(Tag=2,ElementPropertyTable=c)),
               63:NS(Tag=32,ElementPropertyTable=None,MeshCollector=NS(Tag=156678,ElementPropertyTable=d))}
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=lambda n:NS(Label=n,Mesh=boxes[n]),Dispose=Mock())
        self.plan={'property_labels':{10:('BOX','TOP'),63:('FOOT','TOP')}}
        self.apply(True)
        c.keys.remove('Solar Absorptivity')
        with self.assertRaisesRegex(RuntimeError,'BOX.*10.*alpha'):
            self.apply()

    def test_late_reset_python(self):
        t=direct(90,['Radiation Type','Solar Absorbance','IR Emissivity'])
        t.kind['Radiation Type']='Integer'
        t.data['Radiation Type']=3
        t.GetIntegerPropertyValue=lambda k:t.data[k]
        t.SetIntegerPropertyValue=lambda k,v:t.data.update({k:v})
        editor=NS(PropertyTable=t,Validate=lambda:True,Destroy=Mock(),Commit=lambda:t.data.update({'Radiation Type':3}))
        self.manager.CreateCollectorBuilder=lambda *a:editor
        self.assign(t)
        self.apply()
        self.assertEqual(t.data['Radiation Type'],1)
    def test_two_directions_in_one_region(self):
        a=NS(Tag=50)
        meshes={i:NS(Tag=i,MeshCollector=a) for i in (9,10,63)}
        self.manager.MeshCollectorClone=lambda old:NS(Tag=51)
        self.manager.MoveMeshToNewCollector=lambda m,b,old,new:setattr(m,'MeshCollector',new)
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=lambda n:NS(Label=n,Mesh=meshes[n]),Dispose=Mock())
        plan={'property_labels':{9:('BOX','TOP'),10:('BOX','BOTTOM'),63:('BOX','BOTTOM')},'scope':'Optics'}
        groups=list(nx._groups(self.fem,plan,{'BOX':{}},True,self.report))
        self.assertEqual([(g[1],g[2],g[3]) for g in groups],[(50,[9],'TOP'),(51,[10,63],'BOTTOM')])
        self.assertEqual(groups,list(nx._groups(self.fem,plan,{'BOX':{}},False,self.report)))
