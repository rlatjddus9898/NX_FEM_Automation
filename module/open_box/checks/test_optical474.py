"""PanelLab 0.54 control groups, native side probe and persisted Collector links."""
import copy,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import test_panel52 as p
import test_panel472 as bridge
from test_panel52 import direct,nx,Table,optic

GROUP='Thermo-Optical Properties'

def nested(tag=111,control='Radiation Type',bare=False):
    parent=direct(tag,[GROUP])
    parent.kind[GROUP]='NamedPropertyTable'
    parent.desc[GROUP]=GROUP
    desc='' if bare else 'Thermo-Optical Properties - Advanced'
    child=Table(tag+1,[control,'Top','Bottom'],{'Top':desc,'Bottom':desc},
                {control:'Integer','Top':'NamedPropertyTable','Bottom':'NamedPropertyTable'})
    child.data.update({control:3,'Bottom':optic(tag+3)})
    child.GetIntegerPropertyValue=lambda k:child.data[k]
    child.SetIntegerPropertyValue=lambda k,v:child.data.update({k:v})
    group=NS(Tag=tag+2,PropertyTable=child)
    parent.data[GROUP]=group
    return parent,group,child

class Slots(unittest.TestCase):
    setUp=p.Panel52.setUp
    assign=p.Panel52.assign
    apply=p.Panel52.apply
    def test_group_is_never_replaced(self):
        t,group,child=nested()
        inward=child.data['Bottom']
        self.assign(t)
        self.assertIs(t.data[GROUP],group)
        self.assertIs(child.data['Bottom'],inward)
        self.assertEqual(child.data['Radiation Type'],1)
        self.assertEqual(child.data['Top'].PropertyTable.data,{'solar absorptance':.2,'IR emissivity':.05})
        self.apply()
        self.plan['properties_reopen']=True
        child.data['Top']=copy.deepcopy(child.data['Top'])
        child.data['Top'].Tag+=1000
        self.apply()
        self.assertFalse(self.plan['pending_optics'] or self.plan['unlinked_optics'])
        child.data['Top']=None
        with self.assertRaisesRegex(RuntimeError,'누락'):
            self.apply()
    def test_builder_group_activation_commit(self):
        editor,group,child=nested(bare=True)
        editor.keys=[GROUP]
        saved=[]
        self.manager.CreateCollectorBuilder=lambda *a:NS(PropertyTable=editor,Validate=lambda:True,
            Commit=lambda:saved.append(child.data.get('Top')),Destroy=Mock())
        self.assign(direct(201))
        self.apply()
        self.assertEqual(saved,[child.data['Top']])
        self.assertIs(group,editor.data[GROUP])
        self.assertFalse(self.plan['unlinked_optics'])
    def test_child_selector_by_descriptor(self):
        t,group,child=nested(control='type 123',bare=True)
        child.desc['type 123']='Radiation Type'
        self.assign(t)
        self.apply()
        self.assertEqual(child.data['type 123'],1)
        self.assertIn('Top',child.data)
        self.assertFalse(self.plan['pending_optics'])
    def test_reassert_after_builder_commit(self):
        t,group,child=nested()
        b=Table(801,['Radiation Type'],kind={'Radiation Type':'Integer'})
        b.data['Radiation Type']=3
        b.SetIntegerPropertyValue=lambda k,v:b.data.update({k:v})
        b.GetIntegerPropertyValue=lambda k:b.data[k]
        self.manager.CreateCollectorBuilder=lambda *a:NS(PropertyTable=b,Validate=lambda:True,
              Commit=lambda:child.data.update({'Radiation Type':3}),Destroy=Mock())
        self.assign(t)
        self.apply()
        self.assertEqual(child.data['Radiation Type'],1)
        self.assertIn('Top',child.data)
    def test_python_probes_target_slots_inside_group(self):
        t,group,child=nested()
        child.desc['Top']='custom optical level 3'
        mesh=NS(Tag=42,ElementPropertyTable=None,MeshCollector=NS(Tag=43,ElementPropertyTable=t))
        with patch.object(nx,'_current_mesh',return_value=mesh):
            result=nx._trial_info(self.fem,self.report,{'property_labels':{2:('BOX','TOP')}})
        self.assertIn('custom optical level 3',result[1])
        self.assertNotIn(GROUP,result[1])
    def test_numeric_probe_preserves_other_face(self):
        def make():
            t,group,ch=nested(control='Radiation')
            ch.DescriptorNeutralName='D'
            writes=[]
            def setnum(k,v):
                writes.append(v)
                ch.data[k]=v
                ch.keys=['Radiation']+(['Top'] if v==1 else ['Bottom'] if v==2 else ['Top','Bottom'])
            ch.SetIntegerPropertyValue=setnum
            return t,group,ch,writes
        trial,_,probe,calls=make()
        nx._shell_controls(probe,'TOP',True,self.report,'BOX','Probe/Collector/'+GROUP)
        self.assertEqual(probe.data['Radiation'],1)
        t,group,ch,writes=make()
        self.assign(t)
        self.apply()
        self.assertEqual(writes,[1])
        self.assertIn('Top',ch.data)
        _,_,other,ow=make()
        for zone,face in [('FOOT','TOP'),('BOX','BOTTOM')]:
            self.assertTrue(nx._shell_controls(other,face,True,self.report,zone,'Collector/'+GROUP)[0])
        self.assertEqual(ow,[])
    def test_simple_menu_without_explicit_options(self):
        for kind,initial in [('String','Top and Bottom'),('StringArray',['Top','Bottom']),('ExtMenu','Top and Bottom')]:
            t=p.Controls(78,kind,())
            t.rad=initial
            self.assign(t)
            self.apply()
            self.assertIn('Top Optical Property',t.data)
            self.assertFalse(self.plan['unlinked_optics'])
    def test_scalar_fields_do_not_prove_card_link(self):
        t=direct(11,['Solar Absorbance','IR Emissivity'])
        self.assign(t)
        self.apply()
        self.assertEqual(self.plan['unlinked_optics'],{('BOX','alpha'),('BOX','epsilon')})
    def test_linked_mesh_is_not_collector(self):
        m=Table(314,['Optical Property'],{'Optical Property':GROUP},{'Optical Property':'NamedPropertyTable'})
        self.assign(direct(312),extra=m)
        self.apply()
        self.assertEqual(self.plan['unlinked_optics'],{('BOX','alpha'),('BOX','epsilon')})
    def test_two_zones_distinct_optical_values_and_cards(self):
        t,g,c=nested()
        u,h,d=nested(211)
        boxes={10:NS(Tag=13,ElementPropertyTable=None,MeshCollector=NS(Tag=12,ElementPropertyTable=t)),
               63:NS(Tag=32,ElementPropertyTable=None,MeshCollector=NS(Tag=156678,ElementPropertyTable=u))}
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=lambda n:NS(Label=n,Mesh=boxes[n]),Dispose=Mock())
        self.plan={'property_labels':{10:('BOX','TOP'),63:('FOOT','TOP')},'scope':'Thermal'}
        self.values['FOOT'].update(alpha=.44,epsilon=.77)
        self.apply(True)
        self.apply()
        self.assertNotIn('Top',c.data)
        mats=[t.data['material'],u.data['material']]
        self.plan['scope']='Optics'
        self.apply(True)
        self.apply()
        self.plan['properties_reopen']=True
        self.apply()
        self.assertEqual(mats,[t.data['material'],u.data['material']])
        self.assertNotEqual(c.data['Top'].Tag,d.data['Top'].Tag)
        self.assertEqual(c.data['Top'].PropertyTable.data,{'solar absorptance':.2,'IR emissivity':.05})
        self.assertEqual(d.data['Top'].PropertyTable.data,{'solar absorptance':.44,'IR emissivity':.77})
        self.assertFalse(self.plan['unlinked_optics'] or self.plan['pending_optics'])

class Evidence(unittest.TestCase):
    setUp=bridge.Bridge.setUp
    reports=bridge.Bridge.reports
    def probe(self,fail=False):
        phases=[]
        def op(runner,folder,phase,target,*a,**kw):
            phases.append(phase)
            root=Path(folder)
            if phase=='Catalog':
                (root/'optical-types.tsv').write_text('catalog\tL\tS\t3\n')
            if phase=='Native':
                (root/'optical-types.tsv').write_text('native\tL\tS\t3\n')
                (root/'radiation-top.tsv').write_text('BOX\tTOP\tD\tRadiation\t3\t3\t1\n')
                (root/'Native.ok').write_text('nonce')
                if fail:raise RuntimeError('stale')
            if phase=='Apply':
                self.assertIn('catalog',(root/'optical-types.tsv').read_text())
                self.assertEqual((root/'optnative/Native.ok').exists(),not fail)
                self.assertEqual((root/'optnative/radiation-top.tsv').exists(),not fail)
                Path(target).write_bytes(b'applied')
            if phase=='Check':
                self.reports(root)
        with patch.object(nx,'_panel_operation',op),patch.object(nx,'_opt_files',return_value=(['a','b'],[])):
            target,*_=nx._panel_candidate('run',str(self.folder),str(self.root),'part',str(self.path),self.labels,self.spec,self.rep)
            Path(target).unlink()
        self.assertEqual(phases,['Catalog','Native','Apply','Check'])
    def test_keep_catalog_and_side_proof(self):
        self.probe()
    def test_failed_native_evidence_is_not_used(self):
        self.probe(True)
    def test_panel_paths_no_module_codes(self):
        self.reports(self.folder)
        (self.folder/'shell-optics-links.tsv').write_text('BOX\t0\tsolar=Collector/Top')
        self.assertIn('TOP',nx._panel_readback(self.folder,self.labels,self.spec))
    def test_partial_panel_status(self):
        self.reports(self.folder,alpha='-')
        s=nx._panel_readback(self.folder,self.labels,self.spec)
        self.assertIn('TOP\t-\t0.05',s)
