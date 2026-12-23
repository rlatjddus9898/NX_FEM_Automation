"""Temporary files and NX doubles exercise the real module stage dispatcher."""
import importlib.util, json, os, tempfile, unittest
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
spec=importlib.util.spec_from_file_location('module510', Path(__file__).resolve().parents[1]/'source/NX_Module.py')
n=importlib.util.module_from_spec(spec)
spec.loader.exec_module(n)

class Workflow(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.a=Path(temp.name)
        self.src=self.a/'A_ASSY.prt'
        self.src.write_bytes(b'master')
        self.box=self.a/'하우징.prt'
        self.box.write_bytes(b'box')
        self.report=n.ModuleLog('',str(self.src))
        self.session=NS(Parts=NS(OpenDisplay='prt',OpenBaseDisplay='fem'))
        self.uf=NS(Sf=NS(IsIdealizedPart=lambda tag:False))
        self.row=dict(file=str(self.box),ordinal=1,multi=False,label='BOX',score=5,comp=None,bodies=[1])
        self.ip,self.final=map(Path,n._component_paths(self.session,str(self.src),[self.row],self.row,self.report))
        self.grid=n.grid_from_blocks(((1,0,0),(0,1,0),(0,0,1)),[('BOX',(0,0,0),(100,60,30)),('FOOT',(-12,2,0),(0,14,5))])
        self.grid.gauges=(1.,0.)
    def record(self):
        self.ip.write_bytes(b'cad')
        r=n._cad_record(self.grid,str(self.src),n.sha(self.src),str(self.ip),n.sha(self.ip),str(self.final))
        return json.loads(json.dumps(r))
    def test_layout(self):
        self.assertEqual(self.ip,self.a/'A_ASSY_i'/'하우징_i.prt')
        self.assertEqual(self.final,self.a/'A_ASSY_i'/'하우징_i.fem')
        self.assertEqual(n.filenames(str(self.box))[1],str(self.a/'하우징_i'/'하우징_i.prt'))
    def test_multiple_bodies(self):
        a=dict(self.row,multi=True); b=dict(a,ordinal=2)
        self.assertNotEqual(n._component_name(a),n._component_name(b))
        self.assertNotEqual(n._component_key(a),n._component_key(b))
        self.assertEqual(n._component_key(b),n._component_key(dict(b,label='second instance')))
    def test_collision(self):
        self.ip.with_suffix('.sim').touch()
        path,_=n._component_paths(self.session,str(self.src),[self.row],self.row,self.report)
        self.assertTrue(path.endswith('_002_i.prt'))
    def test_reference_search(self):
        self.record()
        (self.a/'sub').mkdir();(self.a/'sub'/'xyz.prt').touch()
        _,index=n._local_parts(str(self.a),self.report)
        self.assertEqual(set(index),{'a_assy.prt','하우징.prt','xyz.prt'})
    def test_redirect(self):
        l=self.a/'Other.prt';l.touch()
        try:(self.a/'Other_i').symlink_to(self.ip.parent,target_is_directory=True)
        except OSError:self.skipTest('cannot create symlinks')
        with self.assertRaises(RuntimeError):n._output_dir(str(l))
    def test_cross_folder(self):
        r=self.record();r['fem']=str(self.a/'하우징_i.fem')
        with self.assertRaises(ValueError):n._restore_record(str(self.src),n.sha(self.src),r)
    def test_changed(self):
        r=self.record();self.src.write_bytes(b'changed')
        with self.assertRaises(ValueError):n._restore_record(str(self.src),n.sha(self.src),r)
    def test_log(self):
        for reset,text in [(True,'old'),(True,'cad'),(False,'mesh')]:
            self.report.reset_log=reset
            n._save_run_log(self.report,dict(state='ok',message=text))
        log=(self.ip.parent/'Module.log').read_text(encoding='utf-8-sig')
        self.assertIn('cad',log);self.assertIn('mesh',log);self.assertNotIn('old',log)
    def test_cad_rollback(self):
        self.record();slot=n._ResultSlot(str(self.ip),'.bak')
        slot.prepare(self.session,self.report)
        self.ip.write_bytes(b'broken');slot.written=n._result_version(self.ip)
        slot.finish(self.session,self.report,False)
        self.assertEqual(self.ip.read_bytes(),b'cad')
        self.assertFalse(Path(slot.backup).exists())
    def test_mesh_changed_during_work(self):
        self.final.write_bytes(b'old')
        output=n._ResultSlot(str(self.final),'.bak')
        temp=self.final.with_name('test.fem');temp.write_bytes(b'new')
        slot=n._ResultSlot(str(temp),'.bak');slot.written=n._result_version(temp)
        self.final.write_bytes(b'other update')
        with self.assertRaises(RuntimeError):n._publish_mesh(self.session,slot,output,self.report)
        self.assertEqual(self.final.read_bytes(),b'other update')
    def dispatch(self,request,fail=False):
        self.report.resume=request
        def reopen(slot,session,report,opener):
            self.assertTrue(os.path.exists(slot.path))
            return NS(PartUnits=1,Tag=4)
        def create(slot,session,report,creator,units):
            self.assertNotEqual(slot.path,str(self.final))
            Path(slot.path).write_bytes(b'mesh');slot.written=n._result_version(slot.path)
            return NS(Tag=6)
        def write(fem,plan,rep):plan.update(size=plan['size'] or 77.,actual=(8,10,2),mates=3,mesh_hash=b'ok')
        def verify(fem,sf,plan,rep,full):
            self.assertEqual(plan['mesh_hash'],b'ok')
            self.assertEqual(plan['actual'],(8,10,2))
            if fail:raise RuntimeError('mesh failure')
        def apply(session,slot,ip,master,plan,rep,values):
            self.assertEqual(values['BOX']['alpha'],.2)
            self.assertNotEqual(Path(slot.path),self.final)
            self.assertEqual(self.final.read_bytes(),b'mesh')
            Path(slot.path).write_bytes(b'coated')
            slot.written=n._result_version(slot.path)
        with ExitStack() as stack:
            for name,value in dict(open_design=NS(Tag=1),_show_part=None,_verify_master=None,solids_of=[2],
                    read_box=self.grid,from_approved=None,activate_fem=None,sync_solids=None,check_solids=None).items():
                stack.enter_context(patch.object(n,name,return_value=value))
            for name,fn in [('write_mesh',write),('verify_mesh',verify),('_publish_properties',apply)]:
                stack.enter_context(patch.object(n,name,fn))
            for name,fn in [('reopen',reopen),('create',create),('save',lambda s,session:None)]:
                stack.enter_context(patch.object(n._ResultSlot,name,fn))
            return n._run_design(self.session,self.uf,None,*n.filenames(str(self.src)),self.report)
    def test_automatic_and_manual(self):
        r=self.record()
        for size in (0.,8.25):
            res=self.dispatch(dict(record=r,action='mesh',size=size))
            self.assertEqual(res['record']['size'],size or 77.)
            self.assertEqual(self.final.read_bytes(),b'mesh')
            self.assertEqual(len(list(self.ip.parent.iterdir())),2)
    def test_rollback_mesh(self):
        r=self.record();self.final.write_bytes(b'previous')
        with self.assertRaisesRegex(RuntimeError,'mesh failure'):self.dispatch(dict(record=r,action='mesh'),True)
        self.assertEqual(self.final.read_bytes(),b'previous')
        self.assertEqual(len(list(self.ip.parent.iterdir())),2)
    def test_property_session(self):
        res=self.dispatch(dict(record=self.record(),action='mesh'))
        r=json.loads(json.dumps(res['record']))
        result=self.dispatch(dict(record=r,action='apply',values={'BOX':{'alpha':.2}}))
        self.assertEqual(n.sha(self.final),result['record']['fem_hash'])
        self.assertEqual(self.final.read_bytes(),b'coated')
        self.assertEqual(self.src.read_bytes(),b'master')
        self.assertEqual(self.ip.read_bytes(),b'cad')
    def test_stale_fem_rejected(self):
        r=self.dispatch(dict(record=self.record(),action='mesh'))['record']
        self.final.write_bytes(b'external update')
        with self.assertRaisesRegex(RuntimeError,'FEM'):self.dispatch(dict(record=r,action='apply'))
        self.assertEqual(self.final.read_bytes(),b'external update')
