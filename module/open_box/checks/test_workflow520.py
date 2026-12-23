"""No native NX required. Verify batch dispatch, transient previews and sizing."""
import os, json, tempfile, struct, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from contextlib import nullcontext, ExitStack
from unittest.mock import patch,Mock
from test_panel_save510 import n

class Batch(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name);self.src=str(self.root/'모듈_FIX.prt')
        Path(self.src).write_bytes(b'assy')
        self.path=str(self.root/'job.json')
        self.report=n.ModuleLog(self.path,self.src)
        self.rows=[dict(file=str(self.root/('BOX%d.prt'%j)),ordinal=1,label='BOX%d'%j) for j in range(3)]
        self.jobs=[dict(key=n._component_key(r),label=r['label'],record={'i':i}) for i,r in enumerate(self.rows)]
        self.viewer=self.report.viewer=Mock()
        self.viewer.event.return_value=dict(action='start',jobs=self.jobs)
        self.session=NS(Parts=NS());self.master=NS(Tag=11)
        self.uf=NS(Sf=NS(IsIdealizedPart=lambda x:False))
    def run_batch(self,action='scan',fail=-1,cancel=-1):
        s=ExitStack()
        self.addCleanup(s.close)
        self.calls=[]
        def handle(session,uf,model,src,ip,final,report):
            i=report.monitor.done
            self.assertIs(report.batch_master,self.master)
            self.assertEqual(report.preview,self.path+'.%d.quads'%i)
            self.calls.append(report.resume['record']['i'] if report.resume else report.batch_selected['label'])
            if cancel==i:raise n.StopRequested('stop')
            if fail==i:raise RuntimeError('fail on purpose')
            return dict(state='ok',message='ok',record=dict(i=i))
        self.open=s.enter_context(patch.object(n,'open_design',return_value=self.master))
        self.candidates=s.enter_context(patch.object(n,'box_candidates',return_value=self.rows))
        s.enter_context(patch.object(n,'_input_references',return_value=nullcontext()))
        s.enter_context(patch.object(n,'_show_part'))
        s.enter_context(patch.object(n,'_by_path',return_value=self.master))
        s.enter_context(patch.object(n,'_run_design',handle))
        return n._desktop_batch(self.session,self.uf,None,self.src,self.report,dict(action=action,jobs=self.jobs))
    def test_one_original_for_three(self):
        self.assertEqual(self.run_batch()['count'],3)
        self.open.assert_called_once()
        self.viewer.before.assert_called_once()
        self.candidates.assert_called_once()
        self.assertEqual(self.calls,['BOX0','BOX1','BOX2'])
        for i,job in enumerate(self.jobs):
            self.assertEqual(json.loads(Path(self.path+'.item.'+str(i)).read_text())['key'],job['key'])
    def test_second_idealization_no_rescan(self):
        self.run_batch('cad');self.viewer.before.assert_not_called()
        self.open.assert_called_once();self.candidates.assert_called_once()
    def test_mesh_no_cad_scan(self):
        self.run_batch('mesh');self.candidates.assert_not_called()
        self.open.assert_called_once();self.assertEqual(self.calls,[0,1,2])
    def test_properties_loop(self):
        self.run_batch('apply');self.candidates.assert_not_called()
        self.open.assert_called_once();self.assertEqual(self.calls,[0,1,2])
    def test_failure_then_continue(self):
        self.run_batch(fail=1)
        self.assertEqual([json.loads(Path(self.path+'.item.'+str(i)).read_text())['state'] for i in range(3)],['ok','error','ok'])
    def test_stopped(self):
        self.assertEqual(self.run_batch(cancel=1)['count'],1)
        self.assertFalse(Path(self.path+'.item.2').exists())
    def test_wrong_occurrence(self):
        self.jobs[0]['label']='Replaced'
        self.run_batch('cad')
        self.assertEqual(self.calls,['BOX1','BOX2'])

class Cache(unittest.TestCase):
    def test_immutable_cache(self):
        grid=NS(axes=[(1,0,0),(0,1,0),(0,0,1)],blocks=[('BOX',(0,0,0),(1,2,3))],gauges=(1.,0.))
        with patch.dict(os.environ,{'NX_MODULE_ENGINE':'test'}),patch.object(n,'_vb_compute',return_value=[1,2]) as vb:
            for _ in range(8):
                t=n._skin(grid);self.assertEqual(t,[1,2]);t.clear()
                n._split_paths(grid)
            self.assertEqual(vb.call_count,2)
            grid.gauges=(2.,0.);n._skin(grid);self.assertEqual(vb.call_count,3)
            grid.blocks[0]=('BOX',(0,0,0),(2,2,3));n._split_paths(grid);self.assertEqual(vb.call_count,4)
    def run_auto(self,fail):
        fem=Mock();fem.BaseFEModel.FeelementLabelMap.NumElements=0
        plan=dict(last_auto=10.,grid=NS(),session=Mock(),mates=1)
        def mesh(f,p,r,size):
            if fail and size==10.:raise RuntimeError('try next')
            p['size']=size
        nx=NS(Session=NS(MarkVisibility=NS(Invisible=0)))
        with patch.object(n,'_trial_mesh',side_effect=mesh),patch.object(n,'_upper_size',return_value=50.),patch.object(n,'_mate_count',return_value=1),patch.object(n,'NXOpen',nx,create=True):
            n._largest_mesh(fem,plan,Mock())
        return plan['size'],plan['attempts']
    def test_reuse(self):self.assertEqual(self.run_auto(False),(10.,1))
    def test_fallback(self):self.assertEqual(self.run_auto(True),(50.,2))

class SavedPreview(unittest.TestCase):
    def test_real_connectivity_and_coordinates(self):
        axes=((0,1,0),(-1,0,0),(0,0,1))
        grid=n.grid_from_blocks(axes,[('BOX',(0,0,0),(100,60,30)),('FOOT',(-12,2,0),(0,14,5))])
        grid.gauges=(1.,0.)
        plan=n.plan_mesh(grid,200,None)
        nodes=[NS(Label=i+1,Coordinates=NS(X=x,Y=y,Z=z)) for i,(x,y,z) in enumerate(plan['points'])]
        elems=[]
        for q in plan['elements']:
            ns=[nodes[k] for k in q]
            elems.append(NS(Shape=4,GetNodes=lambda ns=ns:ns))
        labels=NS(NumElements=len(elems),AskNextElementLabel=lambda t:t+1,GetElement=lambda i:elems[i-1],Dispose=lambda:None)
        fem=NS(BaseFEModel=NS(FeelementLabelMap=labels))
        with tempfile.TemporaryDirectory() as d,patch.object(n,'_check_space'),patch.object(n,'_mate_count',return_value=1),patch.object(n,'NXOpen',NS(CAE=NS()),create=True),patch.object(n,'_enum_group',return_value=NS(Quad=4)):
            path=Path(d)/'preview.quads'
            plan.update(grid=grid,mates=1,preview=str(path))
            n.verify_mesh(fem,None,plan,Mock(),False)
            self.assertFalse(path.exists())
            n.verify_mesh(fem,None,plan,Mock(),True)
            self.assertEqual(path.stat().st_size,48*len(elems))
            expected=[x for q in plan['elements'] for i in q for x in plan['points'][i]]
            actual=struct.unpack('<%df'%len(expected),path.read_bytes())
            self.assertLess(max(abs(a-b) for a,b in zip(expected,actual)),.0001)
