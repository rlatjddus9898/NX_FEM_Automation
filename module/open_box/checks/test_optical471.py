"""Regression cases for solar-only loss and PanelLab 0.52 optical discovery."""
import os,unittest,tempfile
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import Mock,patch
import test_panel52 as p
from test_panel52 import direct,nx,Table,optic

class Solar(unittest.TestCase):
    setUp=p.Panel52.setUp
    apply=p.Panel52.apply
    assign=p.Panel52.assign

    def slot(self,old=None):
        self.key='Top Optical Property'
        t=direct(220,[self.key])
        t.kind[self.key]='NamedPropertyTable'
        t.desc[self.key]='Thermo-Optical Property'
        t.data[self.key]=old
        return t

    def check_bands(self,t):
        self.apply()
        self.plan['properties_reopen']=True
        self.apply()
        self.assertEqual(self.plan['pending_optics'],set())
        self.assertEqual(t.data[self.key].PropertyTable.data,{'solar absorptance':.2,'IR emissivity':.05})
        log=Path(self.report.thermal_dump).with_name('material-readback.tsv').read_text(encoding='utf-8-sig')
        self.assertIn('\t0.2\t0.05\t',log)

    def test_absorbance_spelling(self):
        t=direct(81,['Solar Absorbance','IR Emissivity','Visible Solar Absorbance','Bottom Solar Absorbance'])
        self.assign(t)
        self.apply()
        self.assertEqual(t.data['Solar Absorbance'],.2)
        self.assertEqual(t.data['IR Emissivity'],.05)
        self.assertNotIn('Visible Solar Absorbance',t.data)
        self.assertNotIn('Bottom Solar Absorbance',t.data)
        self.assertFalse(self.plan['pending_optics'])

    def test_basic_is_not_blindly_cloned(self):
        old=optic(66)
        old.PropertyTable.keys=['IR Emissivity']
        old.PropertyTable.data['IR Emissivity']=.91
        old.DescriptorType='Thermo-Optical Properties - Basic'
        t=self.slot(old)
        self.fem.ModelingObjectPropertyTables.CopyModelingObjectPropertyTable=Mock(side_effect=AssertionError('cloned incomplete card'))
        self.assign(t)
        self.check_bands(t)
        self.assertIsNot(t.data[self.key],old)
        self.assertEqual(old.PropertyTable.data,{'IR Emissivity':.91})
        self.fem.ModelingObjectPropertyTables.CopyModelingObjectPropertyTable.assert_not_called()

    def test_ir_only_preserves_epsilon_and_warns(self):
        t=self.slot()
        def create(*args):
            card=optic(78)
            card.PropertyTable.keys=['IR Emissivity']
            return card
        self.fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable=create
        self.assign(t)
        self.apply()
        self.assertEqual(self.plan['pending_optics'],{('BOX','alpha')})
        self.assertEqual(t.data[self.key].PropertyTable.data,{'IR Emissivity':.05})
        self.assertIn('BAND_MISSING',self.plan['optical_reasons']['BOX','alpha'])

    def test_dynamic_gray_to_advanced(self):
        t=self.slot()
        card=optic(77)
        prop=card.PropertyTable
        prop.keys=['Optical Type','IR emissivity']
        prop.kind['Optical Type']='String'
        prop.data['Optical Type']='Gray'
        prop.GetStringArrayPropertyValueChoices=lambda k:['Gray','Advanced']
        prop.GetStringPropertyValue=lambda k:prop.data[k]
        def set_mode(k,v):
            prop.data[k]=v
            if v=='Advanced':
                prop.keys.append('Solar Absorbance')
        prop.SetStringPropertyValue=set_mode
        self.fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable=lambda *args:card
        self.assign(t)
        self.apply()
        self.assertEqual(prop.data['Optical Type'],'Advanced')
        self.assertEqual(prop.data['Solar Absorbance'],.2)
        self.assertFalse(self.plan['pending_optics'])

    def trial(self,factory):
        self.report.monitor=None
        self.report.optical_folder=self.report.reference_dir
        registry=[]
        def make(*args):
            card=factory(*args)
            if card:
                registry.append(card)
            return card
        trial=NS(GetSolverAndAnalysisType=self.fem.GetSolverAndAnalysisType,
                ModelingObjectPropertyTables=NS(CreateModelingObjectPropertyTable=make,ToArray=lambda:registry),
                PhysicalPropertyTables=NS(ToArray=lambda:[NS(Tag=21,Label=1,LanguageName='native_lang',
                DescriptorType='Thin Shell',SolverName=nx._SPACE)]))
        return trial,registry

    def test_probe_excludes_incomplete_and_retains_creator_alias(self):
        compact,advanced=nx._ADVANCED
        def factory(d,l,s,n,label):
            if l!='native_lang' or label<=1 or len(n)>16:
                raise ValueError('creation arguments')
            a=optic(100+label)
            a.LanguageName=l
            a.SolverName=s
            a.DescriptorType='native2'
            if d==compact:
                a.PropertyTable.keys=['IR emissivity']
                a.DescriptorType='ir_only'
            elif d!=advanced:
                raise ValueError('no such model')
            return a
        trial,registry=self.trial(factory)
        with patch.object(nx,'_opt_files',return_value=([],[])):
            meta=nx._trial_optics(trial,self.report,{})
        self.assertIn(('native2','native_lang',nx._SPACE),meta)
        self.assertNotIn(('ir_only','native_lang',nx._SPACE),meta)
        self.assertEqual(meta[0],(advanced,'native_lang',nx._SPACE))
        self.assertEqual(len(registry),2)
        self.report.optical_recipes=meta
        t=self.slot()
        self.fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable=lambda d,l,s,n,i:optic(80) if (d,l,s)==meta[0] else None
        self.assign(t)
        self.check_bands(t)
        self.assertEqual(registry[-1].PropertyTable.data['solar absorptance'],.217)
        self.assertTrue(Path(self.report.reference_dir,'optical-diagnostics.tsv').exists())

    def test_catalog_import_only_into_trial(self):
        trial,cards=self.trial(lambda *args:None)
        good=optic(310)
        good.DescriptorType='g52'
        good.LanguageName='catalog language'
        good.SolverName=nx._SPACE
        bad=optic(311)
        bad.PropertyTable.keys=['IR emissivity']
        bad.DescriptorType='ir_only'
        mgr=NS(ImportFromXml=lambda f:cards.extend([bad,good]),Destroy=Mock())
        trial.NewThermoOpticalPropMgr=lambda:mgr
        with patch.object(nx,'_opt_files',return_value=(['optical_prop.xml'],[])):
            recipes=nx._trial_optics(trial,self.report,{})
        self.assertEqual(recipes,[('g52','catalog language',nx._SPACE)])
        mgr.Destroy.assert_called_once()
        self.assertFalse(self.optics)
        self.assertEqual(good.PropertyTable.data['solar absorptance'],.217)

    def test_probe_rejects_nonwritable_solar(self):
        def factory(d,l,s,n,label):
            a=optic(500+label)
            a.PropertyTable.SetDoublePropertyValue=lambda k,v:a.PropertyTable.data.update({k:0})
            return a
        trial,_=self.trial(factory)
        with patch.object(nx,'_opt_files',return_value=([],[])):
            self.assertEqual(nx._trial_optics(trial,self.report,{}),[])

    def test_unrelated_and_external_xml_not_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            d=root/'NXCAE_extras'/'tmg'/'if'/'catalogs'
            d.mkdir(parents=True)
            (d/'optical_prop.xml').write_text('<prop descriptor="legal" name="Thermo-Optical"/>')
            (d/'therm.xml').write_text('<!DOCTYPE x [<!ENTITY x SYSTEM "file:///tmp/missing">]><object name="ThermoOptical" typeName="bad"/>')
            (root/'project').mkdir()
            (root/'project'/'optical_prop.xml').write_text('<prop descriptor="user" name="ThermoOptical"/>')
            with patch.dict(os.environ,{'UGII_BASE_DIR':tmp,'UGII_ROOT_DIR':''}):
                paths,hints=nx._opt_files()
            self.assertEqual(paths,[str(d/'optical_prop.xml')])
            self.assertIn('legal',hints)
            self.assertNotIn('bad',hints)
            self.assertNotIn('user',hints)

    def test_prototype_copy_keeps_existing_values(self):
        source=optic(424)
        source.DescriptorType='m_other'
        source.PropertyTable.DescriptorNeutralName='Thermo Optical Properties'
        source.PropertyTable.data['solar absorptance']=.99
        self.optics.append(source)
        api=self.fem.ModelingObjectPropertyTables
        api.CreateModelingObjectPropertyTable=lambda *args:None
        t=self.slot()
        self.assign(t)
        self.check_bands(t)
        self.assertEqual(source.PropertyTable.data,{'solar absorptance':.99})
        self.assertIsNot(t.data[self.key],source)

    def test_lost_solar_after_reopen(self):
        t=self.slot()
        self.assign(t)
        self.apply()
        self.plan['properties_reopen']=True
        t.data[self.key].PropertyTable.data['solar absorptance']=.007
        with self.assertRaisesRegex(RuntimeError,'불일치'):
            self.apply()

    def test_disposable_copy_cleanup_and_restoration(self):
        root=Path(self.report.reference_dir)
        original=root/'verified.fem'
        original.write_bytes(b'mesh')
        backup=root/'verified.bak'
        backup.write_bytes(b'mesh')
        main=NS(Tag=15,FullPath=str(original))
        slot=NS(doc=main,written=nx._result_version(original),path=str(original))
        trial=NS(Tag=16)
        parts=NS(BaseWork=main)
        session=NS(Parts=parts)
        def open_trial(path):
            self.assertNotEqual(str(original),path)
            self.assertEqual(Path(path).read_bytes(),b'mesh')
            parts.BaseWork=trial
            trial.FullPath=path
            return trial,None
        parts.OpenBaseDisplay=open_trial
        def restore(s,sf,fem,ip,master,r): parts.BaseWork=fem
        with patch.object(nx,'_open_documents',return_value=[main]),patch.object(nx,'_check_space'),patch.object(nx,'activate_fem',side_effect=restore),patch.object(nx,'check_solids'),patch.object(nx,'verify_mesh') as verify,patch.object(nx,'close_copy') as close,patch.object(nx,'_trial_optics',return_value=[('Advanced','lang','solver')]) as probe:
            actual=nx._probe_copy(session,slot,None,None,dict(bodies=[],sf=None),self.report,str(backup))
            self.assertIs(probe.call_args.args[0],trial)
            close.assert_called_once_with(trial)
            verify.assert_called_once()
        self.assertEqual(actual,[('Advanced','lang','solver')])
        self.assertIs(parts.BaseWork,main)
        self.assertEqual(original.read_bytes(),b'mesh')
        self.assertFalse(Path(trial.FullPath).exists())

    def test_verified_seed_when_factory_differs_on_result(self):
        trial,items=self.trial(lambda *args:optic(998))
        exported=[]
        def export(path,cards):
            self.assertEqual(len(cards),1)
            self.assertIn(cards[0],items)
            exported.append(path)
            Path(path).write_text('ONE')
        trial.NewThermoOpticalPropMgr=lambda:NS(Export=export,Destroy=Mock())
        with patch.object(nx,'_opt_files',return_value=([],[])):
            self.report.optical_recipes=nx._trial_optics(trial,self.report,{})
        self.assertEqual(len(exported),1)
        def load(path):
            self.assertEqual(exported[0],path)
            self.assertEqual(Path(path).read_text(),'ONE')
            self.optics.append( optic(333) )
        self.fem.NewThermoOpticalPropMgr=lambda:NS(ImportFromXml=load,Destroy=Mock())
        self.fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable=lambda *args:None
        t=self.slot()
        self.assign(t)
        self.check_bands(t)
        self.assertNotIn('optical_seed',vars(self.report))
        self.assertEqual(len(self.optics),1)
        self.assertIsNot(t.data[self.key],items[0])

    def test_live_ir_only_alias_rejected_for_second_pair(self):
        t=self.slot()
        def make(d,l,s,n,label):
            card=optic(347 if d==nx._ADVANCED[0] else 349)
            if d==nx._ADVANCED[0]:
                card.PropertyTable.keys=['IR emissivity']
            return card
        self.fem.ModelingObjectPropertyTables.CreateModelingObjectPropertyTable=make
        self.assign(t)
        self.check_bands(t)
        self.assertEqual(t.data[self.key].Tag,349)

    def test_disabled_solar_control(self):
        t=direct(81,['Enable Solar Absorbance','IR Emissivity'])
        t.kind['Enable Solar Absorbance']='Boolean'
        t.GetBooleanPropertyValue=lambda k:t.data.get(k,False)
        def set_bool(k,v):
            t.data[k]=v
            if v:
                t.keys.append('Solar Absorbance')
        t.SetBooleanPropertyValue=set_bool
        self.assign(t)
        self.apply()
        self.assertEqual(t.data['Solar Absorbance'],.2)
        self.assertFalse(self.plan['pending_optics'])

    def test_top_and_bottom_have_separate_absorbance(self):
        top='Top Optical Property'
        bottom='Bottom Optical Property'
        t=self.slot()
        t.keys.append(bottom)
        t.kind[bottom]='NamedPropertyTable'
        t.desc[bottom]='Thermo-Optical Property'
        back=optic(931)
        back.PropertyTable.data['solar absorptance']=.91
        t.data[bottom]=back
        self.assign(t)
        self.check_bands(t)
        self.assertIs(t.data[bottom],back)
        self.assertIsNot(t.data[top],back)
        self.assertEqual(back.PropertyTable.data,{'solar absorptance':.91})

    def test_dimensionless_double_with_base_scalar_getter(self):
        t=direct(81,['Solar Absorbance','IR Emissivity'])
        def pair(k):
            if k in ('Solar Absorbance','IR Emissivity'):
                return (t.data.get(k,0),None)
            return t.data[k]
        t.GetBaseScalarWithDataPropertyValue=pair
        self.assign(t)
        self.apply()
        self.assertEqual(t.data['Solar Absorbance'],.2)
        self.assertEqual(t.data['IR Emissivity'],.05)
