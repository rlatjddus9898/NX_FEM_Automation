"""Module bridge, staged file publication, split optical tables, and failure paths."""
import tempfile,unittest,os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import test_panel52 as p
from test_panel52 import direct,nx,Table,optic,specs

class Bridge(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/'열 물성'
        self.folder.mkdir()
        self.spec={'BOX':specs()['BOX']}
        self.labels={12:('BOX','TOP')}
        self.path=self.root/'box.fem'
        self.path.write_bytes(b'base')
        self.rep=Mock(optical_folder=str(self.folder),warnings=[],thermal_dump=None)
        self.rep.warn=self.rep.warnings.append
        self.plan=dict(grid=NS(blocks=[1]),sf=None,bodies=[],property_labels=self.labels)
    def reports(self,d,alpha=.2,face='TOP'):
        d=Path(d)
        (d/'shell-optics-links.tsv').write_text('BOX\t12\tTOP\t0\t6\t6\n')
        (d/'shell-optics-readback.tsv').write_text('header\nBOX\t6\t4\t%s\t%s\t0.05\t0\tsolar=Collector/Solar | IR=Builder/IR\n'%(face,alpha))
        (d/'material-readback.tsv').write_text('header\nBOX\t6\t4\tMOD_BOX_AL6061-T6\t1\t2700\t896\t167\t167\t167\t0\tCollector/Mat\n')
    def test_wrong_alpha_rejected(self):
        self.reports(self.folder,alpha=.19)
        with self.assertRaisesRegex(RuntimeError,'α'):
            nx._panel_readback(self.folder,self.labels,self.spec)
    def test_wrong_face_rejected(self):
        self.reports(self.folder,face='BOTTOM')
        with self.assertRaisesRegex(RuntimeError,'방향'):
            nx._panel_readback(self.folder,self.labels,self.spec)
    def test_panel_candidate_is_disposable(self):
        phases=[]
        def operation(runner,folder,phase,target,*a,**kw):
            phases.append(phase)
            self.assertNotEqual(target,str(self.path))
            if phase=='Catalog':
                Path(folder,'optical-types.tsv').write_text('D\tL\tS\t3\n')
            elif phase=='Apply':
                self.assertTrue(Path(folder,'optical-types.tsv').exists())
                Path(target).write_bytes(b'new')
            elif phase=='Check':
                self.assertEqual(Path(target).read_bytes(),b'new')
                self.reports(folder)
        with patch.object(nx,'_panel_operation',operation),patch.object(nx,'_opt_files',return_value=(['a.xml'],[])):
            target,work,rows,digest=nx._panel_candidate('runner',str(self.folder),str(self.root),'part',str(self.path),self.labels,self.spec,self.rep)
        self.assertEqual(phases,['Catalog','Native','Apply','Check'])
        self.assertEqual(self.path.read_bytes(),b'base')
        self.assertIn('TOP\t0.2\t0.05',rows)
        self.assertEqual(nx.sha(target),digest)
        self.assertEqual(list(self.root.glob('modcoat*')),[Path(target)])
    def test_isolated_retry_uses_original(self):
        def operation(runner,folder,phase,target,*a,**kw):
            if phase=='Apply':
                self.assertEqual(Path(target).read_bytes(),b'base')
                Path(target).write_bytes(b'new')
                if not kw.get('profile'):
                    Path(folder,'coat-om.txt').write_text('om')
                    raise RuntimeError('bad')
            if phase=='Check':self.reports(folder)
        with patch.object(nx,'_panel_operation',operation),patch.object(nx,'_opt_files',return_value=([],[])):
            target,work,rows,digest=nx._panel_candidate('runner',str(self.folder),str(self.root),'part',str(self.path),self.labels,self.spec,self.rep)
        self.assertTrue(work.endswith('panel-isolated'))
        self.assertEqual(list(self.root.glob('modcoat*')),[Path(target)])
    def test_false_success_marker(self):
        with patch('subprocess.run',return_value=NS(returncode=0)):
            (self.folder/'Apply.ok').write_text('wrong')
            with self.assertRaisesRegex(RuntimeError,'완료'):
                nx._panel_operation('runner',str(self.folder),'Apply','a.fem','p.prt',self.labels,self.spec,self.rep)
        self.assertIn('Layer1=1.0,2700.0,896.0,167.0,167.0,167.0,0.2,0.05',(self.folder/'job.ini').read_text(encoding='utf-8-sig'))
        self.assertIn('12\tBOX\tTOP',(self.folder/'module-labels.tsv').read_text())
        self.assertIn('void Graph(',(self.folder/'module_Apply.cs').read_text())
    def publish(self,fail):
        t=self.root/'tmp.fem'
        def stage(*args):
            self.assertEqual(self.plan['scope'],'Full')
            t.write_bytes(b'candidate')
            return str(t),str(self.folder),rows,nx.sha(t)
        self.reports(self.folder)
        rows=nx._panel_readback(self.folder,self.labels,self.spec)
        slot=NS(path=str(self.path),written=nx._result_version(self.path),close=Mock(),reopen=Mock())
        with patch.object(nx,'_panel_stage',side_effect=stage),patch.object(nx,'_by_path',return_value=None),patch.object(nx,'verify_mesh',side_effect=fail),patch.object(nx,'activate_fem'),patch.object(nx,'check_solids'),patch.object(nx,'_groups',return_value=[]),patch.object(nx,'_assign_shells',side_effect=AssertionError('rewritten by fallback')):
            nx._publish_properties(NS(Parts=NS(OpenBaseDisplay=None)),slot,None,None,self.plan,self.rep,self.spec)
    def test_verified_promotion(self):
        self.publish(None)
        self.assertEqual(self.path.read_bytes(),b'candidate')
        self.assertEqual(self.plan['pending_optics'],set())
        self.assertEqual(self.plan['property_engine'],'PanelLab 0.54 C#')
        self.assertFalse(list(self.root.glob('*.bak')))
    def test_top_for_both(self):
        self.plan['property_labels']={12:('BOX','MIXED'),14:('FOOT','BOTTOM')}
        with patch.object(nx,'_panel_runner',return_value='runner'),patch.object(nx,'_panel_candidate') as op:
            nx._panel_stage(NS(path=str(self.path)),NS(FullPath='a'),self.plan,specs(),self.rep,'bak')
            self.assertEqual(op.call_args.args[5],{12:('BOX','TOP'),14:('FOOT','TOP')})
    def test_thermal_only_does_not_require_optics(self):
        self.reports(self.folder)
        (self.folder/'shell-optics-readback.tsv').unlink()
        rows=nx._panel_readback(self.folder,self.labels,self.spec,True)
        self.assertIn('2700',rows)
        self.assertNotIn('0.05',rows)
    def test_bad_mesh_restored(self):
        with self.assertRaisesRegex(RuntimeError,'bad topology'):
            self.publish(RuntimeError('bad topology'))
        self.assertEqual(self.path.read_bytes(),b'base')
    def test_csharp_check_failure_does_not_publish(self):
        def op(run,folder,phase,target,*a,**kw):
            if phase=='Apply':Path(target).write_bytes(b'bad')
            if phase=='Check':raise RuntimeError('bad check')
        with patch.object(nx,'_panel_operation',op),patch.object(nx,'_opt_files',return_value=([],[])):
            with self.assertRaisesRegex(RuntimeError,'bad check'):
                nx._panel_candidate('runner',str(self.folder),str(self.root),'part',str(self.path),self.labels,self.spec,self.rep)
        self.assertFalse(list(self.root.glob('modcoat*')))
        self.assertEqual(self.path.read_bytes(),b'base')

class Fallback(unittest.TestCase):
    setUp=p.Panel52.setUp
    assign=p.Panel52.assign
    apply=p.Panel52.apply
    def test_split_builder_collector(self):
        solar,ir='Solar Optical Property','IR Optical Property'
        b=Table(777,[ir])
        c=direct(778,[solar])
        for i,(t,key,field) in enumerate(((b,ir,'IR Emissivity'),(c,solar,'Solar Absorbance'))):
            t.kind[key]='NamedPropertyTable'
            t.desc[key]='Thermo-Optical Property'
            t.data[key]=optic(500+i)
            t.data[key].PropertyTable.keys=[field]
        self.fem.ModelingObjectPropertyTables.CopyModelingObjectPropertyTable=lambda card:NS(
            Tag=card.Tag+100,PropertyTable=Table(card.Tag+300,list(card.PropertyTable.keys)))
        self.manager.CreateCollectorBuilder=lambda *a:NS(PropertyTable=b,Validate=lambda:True,Commit=Mock(),Destroy=Mock())
        self.assign(c);self.apply()
        self.assertEqual(self.plan['pending_optics'],set())
        self.assertEqual(c.data[solar].PropertyTable.data,{'Solar Absorbance':.2})
        self.assertEqual(b.data[ir].PropertyTable.data,{'IR Emissivity':.05})
    def test_integer_radiation_type(self):
        t=p.Controls(42,'Integer',())
        t.keys[2]='Thermo-Optical Properties Radiation Type'
        t.kind[t.keys[2]]='Integer'
        self.assign(t);self.apply()
        self.assertEqual(t.rad,1)
        self.assertEqual(self.plan['pending_optics'],set())
