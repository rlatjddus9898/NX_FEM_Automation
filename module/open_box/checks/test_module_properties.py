"""Exercise thermal card ownership, native-unit readback and the tab protocol."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from pathlib import Path
import tempfile
from test_silhouette import nx
import test_quad_api as api
import test_workflow as workflow

def values():
    return {'BOX':dict(name='Body alloy',t=.8,rho=2700.,cp=900.,k=167.,alpha=.2,epsilon=.75),
            'FOOT':dict(name='Foot alloy',t=3.,rho=2800.,cp=840.,k=122.,alpha=.35,epsilon=.9)}

class Table:
    def __init__(self,tag,names):
        self.Tag=tag
        self.keys=names.split(',')
        self.data={}
    def GetPropertyCount(self):return len(self.keys)
    def GetPropertyNameByIndex(self,i):return self.keys[i]
    def GetPropertyType(self,k):return 'PhysicalMaterial' if k=='material' else 'Double'
    GetBasePropertyType=GetPropertyType
    def SetPhysicalMaterialPropertyValue(self,k,opt):self.data[k]=opt
    def GetPhysicalMaterialPropertyValue(self,k):return self.data[k]
    def SetDoublePropertyValue(self,k,x):self.data[k]=x
    def GetDoublePropertyValue(self,k):return self.data[k]
    def SetBaseScalarWithDataPropertyValue(self,k,x,u):self.data[k]=(x,u)
    def GetBaseScalarWithDataPropertyValue(self,k):return self.data[k]

class TestCards(unittest.TestCase):
    def setUp(self):
        self.case=api.Thermal()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        c=self.case
        self.fem=c.fem
        self.plan=c.plan
        self.log=c.report
        self.spec=nx._material_specs(values(),True)
        def collector(i):
            return NS(Tag=i,ElementPropertyTable=Table(100+i,'material,shell thickness,solar absorptance,IR emissivity'))
        common=collector(1)
        self.box=NS(Tag=11,MeshCollector=common,ElementPropertyTable=None)
        self.foot=NS(Tag=12,MeshCollector=common,ElementPropertyTable=None)
        self.plan['tabs']=True
        for i,cell in enumerate(c.cells.values()):
            cell.Mesh=self.box if self.plan['regions'][i]=='BOX' else self.foot
        manager=self.fem.BaseFEModel.MeshManager
        self.selections=[]
        def builder(_):
            c.builder.SelectionList=api.Selection()
            self.selections.append(c.builder.SelectionList)
            return c.builder
        manager.CreateMesh2dBuilder=builder
        manager.MeshCollectorClone=lambda c:collector(c.Tag+1)
        manager.MoveMeshToNewCollector=lambda m,b,old,new:setattr(m,'MeshCollector',new)
        self.fem.UnitCollection=NS(GetBase=lambda key:'mm',FindObject=lambda key:key,Convert=lambda a,b,x:x)
        self.fem.NewMaterialOptions=lambda:NS(Dispose=Mock())
        nx.NXOpen.PhysicalMaterial=NS(Type=NS(Isotropic='iso'))
        def build(kind):
            self.assertEqual(kind,'iso')
            b=NS(ItemPropertyTable=Table(80,'mass density,specific heat,thermal conductivity'),Destroy=Mock())
            b.Commit=lambda:NS(Name=b.ItemName,GetPropTable=lambda:b.ItemPropertyTable)
            return b
        self.fem.MaterialManager=NS(PhysicalMaterials=NS(CreatePhysicalMaterialBuilder=build))

    def test_contact_preserved_separate_properties(self):
        self.case.run_mesh()
        self.assertEqual([len(s) for s in self.selections],[46,4])
        self.assertEqual(self.plan['actual'],(342,354,8))
        nx._assign_shells(self.fem,self.plan,self.spec,True,self.log)
        nx.verify_mesh(self.fem,None,self.plan,self.log,True)
        nx._assign_shells(self.fem,self.plan,self.spec,False,self.log)
        for key,m in [('BOX',self.box),('FOOT',self.foot)]:
            data=m.MeshCollector.ElementPropertyTable.data
            self.assertEqual(data['material'].Material.Name,self.spec[key]['name'])
            self.assertEqual(data['shell thickness'],(self.spec[key]['t'],'mm'))
            self.assertEqual(data['IR emissivity'],self.spec[key]['epsilon'])
            self.assertEqual(data['solar absorptance'],self.spec[key]['alpha'])
        self.foot.MeshCollector.ElementPropertyTable.data['IR emissivity']=.01
        with self.assertRaisesRegex(RuntimeError,'불일치'):
            nx._assign_shells(self.fem,self.plan,self.spec,False,self.log)

    def test_forbid_shared_card(self):
        self.case.run_mesh()
        self.foot.MeshCollector=NS(Tag=2,ElementPropertyTable=self.box.MeshCollector.ElementPropertyTable)
        with self.assertRaisesRegex(RuntimeError,'물성 카드 중복'):
            nx._assign_shells(self.fem,self.plan,self.spec,True,self.log)
        self.assertFalse(self.box.MeshCollector.ElementPropertyTable.data)

    def test_values(self):
        for k,v in [('t',0),('k',-1),('alpha',1.2),('epsilon',-.01),('cp',float('inf')),('rho',float('nan')),('name',' ')]:
            d=values()
            d['FOOT'][k]=v
            with self.assertRaises(ValueError):
                nx._material_specs(d,True)
            self.assertEqual(set(nx._material_specs(d,False)),{'BOX'})

    def test_restore_after_bad_readback(self):
        self.case.run_mesh()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'thermal.fem'
            p.write_bytes(b'approved')
            slot=nx._ResultSlot(str(p),'.bak')
            slot.doc=self.fem
            slot.written=nx._result_version(str(p))
            def save(session):
                p.write_bytes(b'edited file')
                slot.written=nx._result_version(str(p))
            slot.save=save
            slot.close=Mock()
            slot.reopen=Mock(side_effect=RuntimeError('readback'))
            with self.assertRaisesRegex(RuntimeError,'readback'):
                nx._publish_properties(NS(Parts=NS(OpenBaseDisplay=Mock())),slot,None,None,self.plan,self.log,values())
            self.assertEqual(p.read_bytes(),b'approved')

class TestTabFlow(unittest.TestCase):
    def test_fem_exists_before_properties(self):
        t=workflow.Workflow()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.report.tabs=True
        stages=[]
        def event(phase,wait):
            stages.append(phase)
            if phase=='review':
                t.viewer.approve()
                self.assertTrue(t.ipath.exists())
                self.assertFalse(t.final.exists())
                return dict(action='approve',size=6)
            self.assertTrue(t.final.exists())
            self.assertEqual(t.viewer.meta['size'],6)
            return dict(action='skip')
        t.viewer.event.side_effect=event
        self.assertEqual(t.execute(),'ok')
        self.assertEqual(stages,['review','properties'])
        self.assertEqual(t.source.read_bytes(),b'master')
