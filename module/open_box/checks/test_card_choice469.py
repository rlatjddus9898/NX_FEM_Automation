"""4.6.9 focused regression tests for real NX-style equal-ranked named card slots."""
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from pathlib import Path
import tempfile
import unittest
from test_silhouette import nx

class Table:
    def __init__(self,tag,keys,desc=None,kind=None):
        self.Tag=tag
        self.keys=keys
        self.desc=desc or {}
        self.kind=kind or {}
        self.data={}
    def GetPropertyCount(self): return len(self.keys)
    def GetPropertyNameByIndex(self,i): return self.keys[i]
    def GetPropertyType(self,k):
        if k not in self.keys: raise KeyError(k)
        return self.kind.get(k,'PhysicalMaterial' if k=='material' else 'Double')
    GetBasePropertyType=GetPropertyType
    def GetPropertyDescriptorName(self,k): return self.desc.get(k,'')
    def GetNamedPropertyTablePropertyValue(self,k): return self.data.get(k)
    def SetNamedPropertyTablePropertyValue(self,k,v): self.data[k]=v
    def GetPhysicalMaterialPropertyValue(self,k): return self.data[k]
    def SetPhysicalMaterialPropertyValue(self,k,v): self.data[k]=v
    def GetBaseScalarWithDataPropertyValue(self,k): return self.data[k]
    def SetBaseScalarWithDataPropertyValue(self,k,v,u): self.data[k]=(v,u)
    def GetDoublePropertyValue(self,k): return self.data[k]
    def SetDoublePropertyValue(self,k,v): self.data[k]=v

def named(tag,keys,desc):
    return Table(tag,keys,{k:desc for k in keys},{k:'NamedPropertyTable' for k in keys})
def shell(tag):
    return NS(Tag=tag,Label=tag,Name='section'+str(tag),DescriptorType='Thermal 2D',
              PropertyTable=Table(tag+1000,['material','shell thickness']))
def optic(tag):
    return NS(Tag=tag,Label=tag,Name='optics'+str(tag),DescriptorType='Thermo Optical Property',
              PropertyTable=Table(tag+1000,['solar absorptance','IR emissivity']))
def specs():
    return {z:dict(name='MOD_'+z+'_AL6061-T6',t=t,rho=2700.,cp=896.,k=167.,alpha=.2,epsilon=.05)
            for z,t in [('BOX',1.),('FOOT',2.)]}

class CardChoice(unittest.TestCase):
    def setUp(self):
        self.report=Mock(thermal_dump=None)
        self.report.saved_ip=None
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.report.reference_dir=temp.name
        self.unit={'rho':NS(Measure='Mass Density'),'cp':NS(Measure='Specific Heat'),'k':NS(Measure='Thermal Conductivity')}
        self.tag=300
        self.cards=[]
        self.optics=[]
        def new_section(*_):
            self.tag+=1
            card=shell(self.tag)
            self.cards.append(card)
            return card
        def new_optic(*_):
            self.tag+=1
            card=optic(self.tag)
            self.optics.append(card)
            return card
        self.manager=NS()
        self.fem=NS(BaseFEModel=NS(MeshManager=self.manager,UpdateFemodel=Mock()),
                    PhysicalPropertyTables=NS(ToArray=lambda:self.cards,CopyPhysicalPropertyTable=new_section,
                                              CreatePhysicalPropertyTable=new_section),
                    ModelingObjectPropertyTables=NS(ToArray=lambda:self.optics,CopyModelingObjectPropertyTable=new_optic,
                                                     CreateModelingObjectPropertyTable=new_optic),
                    GetSolverAndAnalysisType=lambda:(nx._SPACE,'Thermal'),
                    UnitCollection=NS(GetBase=lambda k:'mm',FindObject=lambda k:self.unit[next(f for f in nx._SI if k in nx._SI[f].split())],
                                      Convert=lambda a,b,v:v),
                    NewMaterialOptions=lambda:NS(Dispose=Mock()))
        def builder(kind):
            self.tag+=1
            t=Table(self.tag+2000,['mass density','specific heat','thermal conductivity'])
            b=NS(ItemPropertyTable=t,Destroy=Mock())
            b.Commit=lambda:NS(Name=b.ItemName,GetPropTable=lambda:t)
            return b
        self.fem.MaterialManager=NS(PhysicalMaterials=NS(CreatePhysicalMaterialBuilder=builder))
        patcher=patch.object(nx,'NXOpen',NS(PhysicalMaterial=NS(Type=NS(Isotropic='iso'))))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.report.field_choices={}

    def test_equal_descriptors_primary_name(self):
        t=named(1,['Physical Property','Shell Property'],'Thermal 2D')
        self.assertEqual(nx._card_slot(t,False,self.report),'Shell Property')
        self.report.row.assert_called()
        t.data['Physical Property']=shell(111)
        self.assertEqual(nx._card_slot(t,False,self.report),'Physical Property')

    def test_equal_opaque_candidates_deterministic(self):
        t=named(1,['z19','a19'],'Thermal 2D')
        self.assertEqual(nx._card_slot(t),'a19')
        t.keys.reverse()
        self.assertEqual(nx._card_slot(t),'a19')

    def test_alternative_does_not_override_primary(self):
        t=named(1,['Alternate Shell Property','Shell Property'],'Thermal 2D')
        t.data['Alternate Shell Property']=shell(1)
        self.assertEqual(nx._card_slot(t),'Shell Property')

    def test_optical_tie_no_failure(self):
        t=named(1,['Optical Property B','Optical Property A'],'Thermo Optical Property')
        self.assertEqual(nx._card_slot(t,True,self.report),'Optical Property A')
        self.assertIsNone(nx._card_slot(t))

    def _plan(self,roots):
        return {'owners':{i:(z,NS(Tag=100+i,MeshCollector=NS(Tag=200+i,ElementPropertyTable=t),ElementPropertyTable=None))
                          for i,(z,t) in enumerate(zip(('BOX','FOOT'),roots))}}

    def test_end_to_end_two_regions_tied_and_shared_unselected(self):
        old=shell(42)
        old.PropertyTable.data['shell thickness']=(99.,'mm')
        roots=[named(i,['Physical Property','Shell Property'],'Thermal 2D') for i in (1,2)]
        for t in roots:
            t.data.update({'Shell Property':old,'Physical Property':old})
        plan=self._plan(roots)
        for write in (True,False,False):
            nx._assign_shells(self.fem,plan,specs(),write,self.report)
        self.assertEqual(len(self.cards),2)
        self.assertIs(roots[0].data['Physical Property'],old)
        self.assertIs(roots[1].data['Physical Property'],old)
        self.assertEqual(old.PropertyTable.data,{'shell thickness':(99.,'mm')})
        for i,z in enumerate(('BOX','FOOT')):
            data=roots[i].data['Shell Property'].PropertyTable.data
            self.assertEqual(data['material'].Material.Name,specs()[z]['name'])
            self.assertEqual(data['shell thickness'],(specs()[z]['t'],'mm'))

    def test_optical_ties_isolated_per_region(self):
        roots=[]
        old=optic(50)
        for i in (1,2):
            root=named(i,['Shell Property','Optical Property A','Optical Property B'],'Thermo Optical Property')
            root.desc['Shell Property']='Thermal 2D'
            root.data['Optical Property A']=root.data['Optical Property B']=old
            roots.append(root)
        plan=self._plan(roots)
        for write in (True,False,False):
            nx._assign_shells(self.fem,plan,specs(),write,self.report)
        self.assertEqual(len(self.optics),2)
        self.assertFalse(plan['pending_optics'])
        self.assertEqual(old.PropertyTable.data,{})
        for t in roots:
            self.assertIs(t.data['Optical Property B'],old)
            self.assertEqual(t.data['Optical Property A'].PropertyTable.data,{'solar absorptance':.2,'IR emissivity':.05})

    def test_builder_stale_direct_table_does_not_change_shared_old_card(self):
        old=shell(42)
        old.PropertyTable.data['shell thickness']=(99.,'mm')
        roots=[named(i,['Physical Property','Shell Property'],'Thermal 2D') for i in (1,2)]
        for t in roots:
            t.data.update({'Physical Property':old,'Shell Property':old})
        plan=self._plan(roots)
        persistent={}
        def editor(c,k):
            t=named(5000+c.Tag,['Physical Property','Shell Property'],'Thermal 2D')
            t.data.update(persistent.get(c.Tag,c.ElementPropertyTable.data))
            def commit():
                persistent[c.Tag]=dict(t.data)
            return NS(PropertyTable=t,Validate=lambda:True,Commit=commit,Destroy=Mock())
        self.manager.CreateCollectorBuilder=editor
        for write in (True,False):
            nx._assign_shells(self.fem,plan,specs(),write,self.report)
        self.assertEqual(old.PropertyTable.data,{'shell thickness':(99.,'mm')})
        for c in (200,201):
            self.assertIsNot(persistent[c]['Shell Property'],old)
            self.assertIs(persistent[c]['Physical Property'],old)

    def test_readback_still_checks_required_thickness(self):
        roots=[named(i,['Physical Property','Shell Property'],'Thermal 2D') for i in (1,2)]
        plan=self._plan(roots)
        nx._assign_shells(self.fem,plan,specs(),True,self.report)
        roots[0].data['Shell Property'].PropertyTable.data['shell thickness']=(99.,'mm')
        with self.assertRaisesRegex(RuntimeError,'불일치'):
            nx._assign_shells(self.fem,plan,specs(),False,self.report)

if __name__=='__main__':
    unittest.main()
