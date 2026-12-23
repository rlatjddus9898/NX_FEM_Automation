"""PanelLab 0.52 behavior adapted to a verified 2D BOX and FOOT."""
import tempfile, unittest, copy
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import Mock,patch
import test_card_choice469 as support
from test_card_choice469 import Table, named, shell, optic, specs, nx

def direct(tag,extra=()):
    return Table(tag,['material','shell thickness']+list(extra))
class Controls(Table):
    def __init__(self,tag,kind='String',values=('Both','Top','Bottom')):
        super().__init__(tag,['material','shell thickness','Radiation'],kind={'Radiation':kind})
        self.mode=kind
        self.values=values
        self.rad={'Integer':0,'String':'Both','StringArray':['Both'],'ExtMenu':'Both','Boolean':False}[kind]
        setattr(self,'Get'+kind+'PropertyValue',lambda k:self.rad)
        setattr(self,'Set'+kind+'PropertyValue',self.set)
    def GetStringArrayPropertyValueChoices(self,k): return self.values
    def set(self,k,v):
        self.rad=v
        self.keys[:]=self.keys[:3]
        if v in (1,True,'Top',['Top']):
            side='Top'
        elif v in (2,'Bottom',['Bottom']):
            side='Bottom'
        else:
            return
        k=side+' Optical Property'
        self.keys.append(k)
        self.kind[k]='NamedPropertyTable'
        self.desc[k]='Thermo-Optical Properties - Advanced'

class Panel52(unittest.TestCase):
    def setUp(self):
        support.CardChoice.setUp(self)
        self.values=specs()
    def assign(self,t,face='TOP',extra=None):
        self.values={'BOX':self.values['BOX']}
        self.m=NS(Tag=42,ElementPropertyTable=extra,MeshCollector=NS(Tag=43,ElementPropertyTable=t))
        self.plan={'property_labels':{51:('BOX',face)}}
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=lambda n:NS(Label=n,Mesh=self.m),Dispose=Mock())
        self.apply(True)
    def apply(self,write=False):
        nx._assign_shells(self.fem,self.plan,self.values,write,self.report)
    def test_top_menu_dynamic_and_readback(self):
        for kind in ('String','StringArray','ExtMenu','Integer','Boolean'):
            with self.subTest(kind=kind):
                t=Controls(83,kind)
                self.assign(t)
                self.apply()
                self.plan['properties_reopen']=True
                self.apply()
                self.assertFalse(self.plan['pending_optics'])
                data=t.data['Top Optical Property'].PropertyTable.data
                self.assertEqual(data,{'IR emissivity':.05,'solar absorptance':.2})
                folder=Path(self.report.thermal_dump).parent
                for f in ('material-updated.tsv','material-readback.tsv','shell-fields.txt'):
                    self.assertTrue((folder/f).is_file())
    def test_reversed_outward_face(self):
        t=Controls(83)
        self.assign(t,'BOTTOM')
        self.apply()
        self.assertEqual(t.rad,'Bottom')
        self.assertIn('Bottom Optical Property',t.data)
    def test_hidden_integer_radiation(self):
        t=Controls(84,'Integer',())
        self.assign(t)
        self.apply()
        self.assertEqual(t.rad,1)
        self.assertFalse(self.plan['pending_optics'])
    def test_lost_control_or_optics_not_success(self):
        t=Controls(83)
        self.assign(t)
        t.set('Radiation','Both')
        with self.assertRaises(RuntimeError):
            self.apply()
    def test_top_bottom_direct_scalars(self):
        keys=['Top Solar Absorptivity','Top IR Emissivity','Bottom Solar Absorptivity','Bottom IR Emissivity']
        t=direct(87,keys)
        t.data.update({k:.76 for k in keys})
        self.assign(t)
        self.apply()
        self.assertEqual([t.data[k] for k in keys],[.2,.05,.76,.76])
    def test_mixed_normals_preserve_optics(self):
        t=direct(87,['Solar Absorptivity','IR Emissivity'])
        t.data['Solar Absorptivity']=.73
        self.assign(t,'MIXED')
        self.apply()
        self.assertEqual(t.data['Solar Absorptivity'],.73)
        self.assertEqual(len(self.plan['pending_optics']),2)
        self.assertEqual(t.data['shell thickness'],(1.,'mm'))
    def test_material_only_is_not_a_surface(self):
        old=self.fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder
        def build(k):
            b=old(k)
            b.ItemPropertyTable.keys+=['Solar Absorptivity','IR Emissivity']
            return b
        self.fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder=build
        t=direct(83)
        self.assign(t)
        self.apply()
        self.assertEqual(len(self.plan['pending_optics']),2)
        self.assertNotIn('Solar Absorptivity',t.data['material'].Material.GetPropTable().data)
    def test_preserve_inward_slot_and_direct_defaults(self):
        front='Top Optical Property'
        back='Bottom Optical Property'
        t=direct(87,[front,back,'Solar Absorptivity','IR Emissivity'])
        old=optic(64)
        for k in (front,back):
            t.data[k]=old
            t.kind[k]='NamedPropertyTable'
            t.desc[k]='Thermo Optical Property'
        self.assign(t)
        self.apply()
        self.assertIs(t.data[back],old)
        self.assertIsNot(t.data[front],old)
        self.assertEqual(old.PropertyTable.data,{})
        self.assertNotIn('Solar Absorptivity',t.data)
        t.data[front].PropertyTable.data['IR emissivity']=.001
        with self.assertRaisesRegex(RuntimeError,'불일치'):
            self.apply()
    def test_ambiguous_array_never_overwritten(self):
        k='Optical Property'
        t=direct(87,[k])
        t.kind[k]='NamedPropertyTableArray'
        t.GetNamedPropertyTableArrayPropertyValue=lambda k:[optic(76),optic(77)]
        t.SetNamedPropertyTableArrayPropertyValue=Mock()
        self.assign(t)
        self.apply()
        self.assertTrue(self.plan['pending_optics'])
        t.SetNamedPropertyTableArrayPropertyValue.assert_not_called()
    def test_reference_links(self):
        for kind,api in [('Reference','ReferencePropertyValue'),('ReferenceArray','ReferencePropertyValueArray'),('NamedPropertyTableArray','NamedPropertyTableArrayPropertyValue')]:
            with self.subTest(kind=kind):
                k='Thermo Optical Property'
                t=direct(87,[k])
                t.kind[k]=kind
                t.desc[k]='Thermo Optical Property'
                setattr(t,'Get'+api,lambda k:t.data.get(k))
                setattr(t,'Set'+api,lambda k,x:t.data.update({k:x}))
                self.assign(t)
                self.apply()
                self.assertFalse(self.plan['pending_optics'])
    def test_field_wrapper_and_expression(self):
        t=direct(87,['Solar Abs','IR Epsilon'])
        t.kind.update({'Solar Abs':'FieldWrapper','IR Epsilon':'FieldExpression'})
        self.fem.FieldManager=NS(CreateFieldExpression=lambda x,u:NS(GetFieldExpressionString=lambda:x),
                                  CreateFieldWrapper=lambda e:NS(GetField=lambda:e))
        for api in ('FieldWrapper','ScalarField'):
            setattr(t,'Set'+api+'PropertyValue',lambda k,v:t.data.update({k:v}))
            setattr(t,'Get'+api+'PropertyValue',lambda k:t.data[k])
        self.assign(t)
        self.apply()
        self.assertFalse(self.plan['pending_optics'])
        self.assertEqual(float(t.data['IR Epsilon'].GetFieldExpressionString()),.05)
    def test_same_name_different_si_disambiguated(self):
        v=specs()
        for z in v:v[z]['name']='AL6061-T6'
        normal=nx._material_specs(v,True)
        self.assertEqual(normal['BOX']['name'],normal['FOOT']['name'])
        v['FOOT']['k']=181.
        other=nx._material_specs(v,True)
        self.assertNotEqual(other['BOX']['name'],other['FOOT']['name'])
    def test_no_stale_wrappers_or_overlapping_editor(self):
        current={}
        epoch=[0]
        events=[]
        class Mesh:
            def __init__(self,label):
                self.epoch=epoch[0]
                self.Tag=label
            @property
            def MeshCollector(self):
                if self.epoch!=epoch[0]:
                    raise AssertionError('stale mesh')
                return NS(Tag=self.Tag+100,ElementPropertyTable=None)
            @property
            def ElementPropertyTable(self):
                if self.epoch!=epoch[0]:
                    raise AssertionError('stale mesh')
                return None
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=lambda n:NS(Label=n,Mesh=Mesh(n)),Dispose=Mock())
        self.plan={'property_labels':{12:('BOX','TOP'),22:('FOOT','TOP')}}
        v=specs()
        for z in v:v[z]['name']='AL6061-T6'
        self.values=nx._material_specs(v,True)
        old=self.fem.MaterialManager.PhysicalMaterials.CreatePhysicalMaterialBuilder
        items=[]
        def build(k):
            b=old(k)
            def commit():
                epoch[0]+=1
                item=NS(Name=b.ItemName,Tag=4000,GetPropTable=lambda:b.ItemPropertyTable)
                items.append(item)
                return item
            b.Commit=commit
            return b
        self.fem.MaterialManager.PhysicalMaterials=NS(ToArray=lambda:items,CreatePhysicalMaterialBuilder=build)
        def editor(c,k):
            if events and events[-1]!='destroy':
                raise AssertionError('overlapping editors')
            events.append('open')
            t=current.setdefault(c.Tag,direct(c.Tag+1000))
            def commit():
                events.append('commit')
                self.assertIs(t.data['material'].Material,items[0])
                epoch[0]+=1
                items[0]=copy.copy(items[0])
            return NS(PropertyTable=t,Validate=lambda:True,Commit=commit,Destroy=lambda:events.append('destroy'))
        self.manager.CreateCollectorBuilder=editor
        self.apply(True)
        self.assertEqual(len(items),1)
        self.assertEqual(events,['open','commit','destroy']*2)
        self.apply()
        self.assertEqual(current[112].data['shell thickness'][0],1.)
        self.assertEqual(current[122].data['shell thickness'][0],2.)
    def test_shared_collector_split_and_move_all(self):
        c=NS(Tag=50,ElementPropertyTable=direct(310))
        meshes={k:NS(Tag=k,MeshCollector=c,ElementPropertyTable=None) for k in (20,30,40)}
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=lambda n:NS(Label=n,Mesh=meshes[n]),Dispose=Mock())
        self.plan={'property_labels':{20:('BOX','TOP'),30:('FOOT','TOP'),40:('FOOT','TOP')}}
        self.manager.MeshCollectorClone=lambda old:NS(Tag=51,ElementPropertyTable=direct(311))
        self.manager.MoveMeshToNewCollector=lambda m,b,a,c:setattr(m,'MeshCollector',c)
        self.apply(True)
        self.apply()
        self.assertEqual([m.MeshCollector.Tag for m in meshes.values()],[50,51,51])
    def test_preserve_mesh_inheritance(self):
        t=direct(87)
        local=Table(88,['material'])
        inherited=NS(MaterialInherited=True,Material=None,Dispose=Mock())
        local.data['material']=inherited
        self.assign(t,extra=local)
        self.apply()
        self.assertIs(local.data['material'],inherited)
    def test_om_abort_during_optional_probe(self):
        t=direct(83)
        t.GetPropertyDescriptorName=Mock(side_effect=RuntimeError('A pointer to an invalid OM data structure was found'))
        with self.assertRaisesRegex(RuntimeError,'invalid OM'):
            self.assign(t)
        self.assertFalse(t.data)
    def test_switch_thermal_activation(self):
        t=direct(83,['Enable Thermal Properties'])
        t.kind[t.keys[-1]]='Boolean'
        t.GetBooleanPropertyValue=lambda k:t.data.get(k,False)
        t.SetBooleanPropertyValue=lambda k,v:t.data.update({k:v})
        self.assign(t)
        self.apply()
        self.assertTrue(t.data['Enable Thermal Properties'])
    def test_rollback_on_changed_post_save_material(self):
        t=direct(83)
        self.assign(t)
        root=Path(self.report.reference_dir)
        p=root/'Module.fem'
        p.write_bytes(b'verified mesh')
        slot=NS(path=str(p),written=nx._result_version(p),doc=self.fem,close=Mock())
        candidate=root/'changed.fem'
        candidate.write_bytes(b'bad saved file')
        slot.reopen=Mock(return_value=self.fem)
        self.plan.update(grid=NS(blocks=[1]),sf=None,bodies=[])
        self.report.warnings=[]
        self.report.warn=self.report.warnings.append
        session=NS(Parts=NS(OpenBaseDisplay=None))
        def verify(*args):
            self.assertEqual(p.read_bytes(),b'bad saved file')
            t.data['shell thickness']=(999.,'mm')
            self.apply()
        stage=(str(candidate),str(root),'',nx.sha(candidate))
        with patch.object(nx,'_panel_stage',return_value=stage),patch.object(nx,'_by_path',return_value=None),patch.object(nx,'verify_mesh',side_effect=verify),patch.object(nx,'activate_fem'),patch.object(nx,'check_solids'):
            with self.assertRaisesRegex(RuntimeError,'불일치'):
                nx._publish_properties(session,slot,None,None,self.plan,self.report,self.values)
        self.assertEqual(p.read_bytes(),b'verified mesh')
    def test_real_quad_membership_and_reopen(self):
        axes=((0,1,0),(-1,0,0),(0,0,1))
        grid=nx.grid_from_blocks(axes,[('BOX',(0,0,0),(100,60,30)),
            ('FOOT',(-15,5,0),(0,20,4)),('FOOT',(-15,40,0),(0,55,4)),
            ('FOOT',(100,5,0),(115,20,4)),('FOOT',(100,40,0),(115,55,4))])
        grid.gauges=(1.,2.)
        p=self.plan=nx.plan_mesh(grid,12,None)
        p.update(tabs=True,grid=grid,mates=0)
        nodes=[NS(Label=i+1,Coordinates=NS(X=x,Y=y,Z=z)) for i,(x,y,z) in enumerate(p['points'])]
        meshes={z:NS(Tag=i+1,MeshCollector=NS(Tag=100+i,ElementPropertyTable=Controls(501+i)),ElementPropertyTable=None)
                for i,z in enumerate(('BOX','FOOT'))}
        cells={}
        for i,(quad,z) in enumerate(zip(p['elements'],p['regions'])):
            ids=quad[::-1] if z=='FOOT' else quad
            cells[2*i+2]=NS(Label=2*i+2,Shape='Quad',Mesh=meshes[z],GetNodes=lambda q=ids:[nodes[j] for j in q])
        self.fem.BaseFEModel.FeelementLabelMap=NS(GetElement=cells.get,AskNextElementLabel=lambda i:i+2,NumElements=len(cells),Dispose=Mock())
        self.fem.BaseFEModel.MeshControls=[]
        self.fem.PartUnits=1
        nx.NXOpen.BasePart=NS(Units=NS(Millimeters=1,Inches=2))
        nx.NXOpen.CAE=NS(ElementTypes=NS(Shape=NS(Quad='Quad')))
        nx.verify_mesh(self.fem,None,p,self.report,False)
        self.assertEqual(set(p['property_labels'].values()),{('BOX','TOP'),('FOOT','BOTTOM')})
        counts=p['actual']
        before=p['mesh_hash']
        self.apply(True)
        for reopen in (False,True):
            if reopen:
                for m in meshes.values():
                    m.Tag+=100
                    m.MeshCollector.Tag+=100
                    m.MeshCollector.ElementPropertyTable.Tag+=100
            p['properties_reopen']=reopen
            nx.verify_mesh(self.fem,None,p,self.report,True)
            self.apply()
            self.assertEqual(p['actual'],counts)
            self.assertGreater(counts[2],0)
            self.assertEqual(before,p['mesh_hash'])
            self.assertFalse(p['pending_optics'])
        self.assertEqual(meshes['BOX'].MeshCollector.ElementPropertyTable.rad,'Top')
        self.assertEqual(meshes['FOOT'].MeshCollector.ElementPropertyTable.rad,'Bottom')

    def test_material_fields_selected_by_actual_descriptor(self):
        t=Table(890,['opaque 1','opaque 2','opaque 3','mass density factor','thermal conductivity z','opaque 1'],
                desc={'opaque 1':'Mass Density','opaque 2':'Specific Heat','opaque 3':'Thermal Conductivity'})
        nx._material_values(self.fem,t,self.values['BOX'],self.report,'BOX',True)
        measured=nx._material_values(self.fem,t,self.values['BOX'],self.report,'BOX',False)
        self.assertEqual(measured,{'rho':2700.,'cp':896.,'k':167.})
        self.assertEqual(set(t.data),{'opaque 1','opaque 2','opaque 3'})

    def test_panel52_split_band_targets(self):
        a='Solar Optical Property'
        e='IR Optical Property'
        t=direct(800,[a,e])
        for i,k in enumerate((a,e)):
            t.kind[k]='NamedPropertyTable'
            t.desc[k]='Thermo-Optical Property'
            t.data[k]=optic(90+i)
            t.data[k].PropertyTable.keys=[('Solar Absorptance','IR Emissivity')[i]]
        self.fem.ModelingObjectPropertyTables.CopyModelingObjectPropertyTable=lambda card:NS(
            Tag=card.Tag+100,PropertyTable=Table(card.Tag+300,list(card.PropertyTable.keys)))
        self.assign(t)
        self.apply()
        self.assertEqual(t.data[a].PropertyTable.data,{'Solar Absorptance':.2})
        self.assertEqual(t.data[e].PropertyTable.data,{'IR Emissivity':.05})
    def test_optical_fallback_when_not_exposed(self):
        t=direct(87,['Top Optical Property'])
        k=t.keys[-1]
        t.kind[k]='NamedPropertyTable'
        t.desc[k]='Thermo Optical'
        self.fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable=lambda *args:None
        self.assign(t)
        self.apply()
        self.assertEqual(len(self.plan['pending_optics']),2)
        self.assertIn('material',t.data)

    def test_uncloneable_original_is_not_mutated_or_counted(self):
        t=direct(87,['Top Optical Property'])
        k=t.keys[-1]
        t.kind[k]='NamedPropertyTable'
        t.desc[k]='Thermo Optical'
        orig=optic(99)
        t.data[k]=orig
        orig.PropertyTable.data['IR emissivity']=.123
        api=self.fem.ModelingObjectPropertyTables
        api.CreateModelingObjectPropertyTable=lambda *args:None
        api.CopyModelingObjectPropertyTable=lambda *args:None
        self.assign(t)
        self.apply()
        self.assertEqual(len(self.plan['pending_optics']),2)
        self.assertEqual(orig.PropertyTable.data,{'IR emissivity':.123})
    def test_reopen_traces_persistent_section_identity(self):
        t=named(1,['Shell Property'],'Thermal 2D')
        self.assign(t)
        t.data['Shell Property'].Label+=1
        with self.assertRaisesRegex(RuntimeError,'경로'):
            self.apply()
