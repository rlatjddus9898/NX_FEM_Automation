import unittest, tempfile, json, os
from pathlib import Path as P
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from test_panel_save510 import n

class Save530(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.path=P(t.name)
        self.src=self.put('PPU_PCU_ASSY.prt')
        self.folder=self.path/'PPU_PCU_ASSY_i'
        self.box=self.put('BOX.prt')
        self.sub=self.put('sub/지지대.prt')
        self.bolt=self.put('sub/M5_BOLT.prt')
        self.unrelated=self.put('unrelated.prt')
        self.part=self.occ(self.box,1)
        self.children=[self.part,self.occ(self.box,2),self.occ(self.sub,3,[self.occ(self.bolt,4,suppressed=True)])]
        self.master=NS(Tag=22,FullPath=str(self.src),ComponentAssembly=NS(RootComponent=NS(GetChildren=lambda:self.children)))
        self.report=n.ModuleLog('',str(self.src));self.report.catalog=n._local_parts(str(self.path),self.report)
        self.session=NS(Parts=NS())
    def put(self,relative,content=None):
        f=self.path/relative;f.parent.mkdir(exist_ok=True,parents=True)
        f.write_bytes(content or relative.encode());return f
    def occ(self,file,tag,children=(),suppressed=False):
        return NS(Tag=tag,Prototype=NS(FullPath=str(file),Tag=100+tag),GetChildren=lambda:children,
                  DisplayName='내부 부품 '+str(tag),IsSuppressed=suppressed)
    def bundle(self):
        self.report.reset_log=True
        d=n._save_bundle(self.master,self.report)
        n._save_run_log(self.report,dict(state='input',message=d['notice']))
        self.report.journal.clear()
        return d
    def test_members_only(self):
        plan=self.bundle()
        self.assertEqual(plan['changed'],4)
        self.assertEqual({x.name for x in self.folder.iterdir()},{'PPU_PCU_ASSY.prt','BOX.prt','지지대.prt','M5_BOLT.prt','Module.log'})
        counts={P(m['path']).name:m['count'] for m in plan['members']}
        self.assertEqual(counts,{'BOX.prt':2,'지지대.prt':1,'M5_BOLT.prt':0})
        for file in [self.src,self.box,self.sub,self.bolt]:
            self.assertEqual(file.read_bytes(),(self.folder/file.name).read_bytes())
    def test_no_recopied_outputs(self):
        self.bundle()
        self.put('OTHER_i/Module.log');self.put('OTHER_i/bogus.prt')
        paths,index=n._local_parts(str(self.path),self.report)
        self.assertNotIn('bogus.prt',index)
        self.assertEqual(index['box.prt'],[str(self.box)])
        self.assertEqual(index['지지대.prt'],[str(self.sub)])
    def test_no_self_copy_on_single(self):
        self.children.clear()
        self.assertFalse(n._save_bundle(self.master,self.report)['assembly'])
        self.assertFalse(self.folder.exists())
    def test_no_second_copy(self):
        self.bundle()
        with patch.object(n,'_transfer_verified',side_effect=AssertionError('recopy')):
            self.assertEqual(self.bundle()['changed'],0)
    def test_refresh_known(self):
        self.bundle()
        self.box.write_bytes(b'rev2')
        self.assertEqual(self.bundle()['changed'],1)
        self.assertEqual((self.folder/self.box.name).read_bytes(),b'rev2')
        self.box.write_bytes(b'rev3')
        self.assertEqual(self.bundle()['changed'],1)
    def test_local_changes_protected(self):
        self.bundle()
        dest=self.folder/self.bolt.name;dest.write_bytes(b'edited')
        self.box.write_bytes(b'updated')
        with self.assertRaisesRegex(RuntimeError,'기존 PRT'):self.bundle()
        self.assertEqual(dest.read_bytes(),b'edited')
        self.assertEqual((self.folder/self.box.name).read_bytes(),b'BOX.prt')
    def test_duplicate_names(self):
        other=self.put('another/BOX.prt')
        self.children.append(self.occ(other,20))
        with self.assertRaisesRegex(RuntimeError,'충돌'):self.bundle()
        self.assertFalse(self.folder.exists())
    def test_missing(self):
        self.children.append(self.occ(self.path/'absent.prt',8))
        self.assertIn('absent.prt',self.bundle()['missing'])
        self.assertIn('absent.prt',(self.folder/'Module.log').read_text(encoding='utf-8-sig'))
    def test_failed_commit_restores_first_member(self):
        self.bundle()
        self.box.write_bytes(b'new')
        self.sub.write_bytes(b'new2')
        move=os.replace
        def replace(src,dst):
            if P(dst).name==self.sub.name:raise PermissionError('sharing violation')
            move(src,dst)
        with patch.object(n.os,'replace',side_effect=replace):
            with self.assertRaises(PermissionError):self.bundle()
        self.assertEqual((self.folder/self.box.name).read_bytes(),b'BOX.prt')
        self.assertEqual((self.folder/self.sub.name).read_bytes(),'sub/지지대.prt'.encode())
    def test_published_name_reused(self):
        self.bundle()
        row=dict(file=str(self.box),ordinal=1)
        legacy=self.put('PPU_PCU_ASSY_i/BOX_i_thermal.fem')
        self.put('PPU_PCU_ASSY_i/BOX_i.prt')
        self.put('PPU_PCU_ASSY_i/BOX_i.fem')
        ip,fem=n._component_paths(self.session,str(self.src),[row],row,self.report)
        self.assertEqual(P(ip).name,'BOX_i.prt')
        self.assertEqual(P(fem).name,'BOX_i.fem')
        self.assertTrue(legacy.exists())
    def test_copy_name_reserved(self):
        self.report.reserved_prts={'box_i.prt'}
        row=dict(file=str(self.box),ordinal=1)
        ip,fem=n._component_paths(self.session,str(self.src),[row],row,self.report)
        self.assertEqual(P(ip).name,'BOX_002_i.prt')
        self.assertEqual(P(fem).name,'BOX_002_i.fem')
    def test_import_with_no_idealization(self):
        self.report=n.ModuleLog(str(self.path/'job.json'),str(self.src))
        self.report.catalog=n._local_parts(str(self.path),self.report)
        self.report.viewer=Mock()
        self.report.viewer.event.return_value=dict(action='stop')
        from contextlib import nullcontext
        with patch.object(n,'_input_references',return_value=nullcontext()),patch.object(n,'open_design',return_value=self.master),patch.object(n,'box_candidates',return_value=[dict(file=str(self.box),ordinal=1,label='BOX')]):
            with self.assertRaises(n.StopRequested):n._desktop_batch(self.session,NS(Sf=NS(IsIdealizedPart=lambda tag:False)),None,str(self.src),self.report,dict(action='scan'))
        self.assertTrue((self.folder/'Module.log').is_file())
        self.assertTrue((self.folder/'PPU_PCU_ASSY.prt').is_file())
        self.assertTrue((self.folder/'BOX.prt').is_file())
        self.assertFalse((self.folder/'BOX_i.prt').exists())
    def run_ideal(self,broken):
        from contextlib import ExitStack
        self.bundle()
        self.report.batch_master=self.master
        self.report.batch_selected=dict(file=str(self.box),ordinal=1,label='BOX',comp=self.part,bodies=[1])
        self.report.batch_rows=[self.report.batch_selected]
        self.session.Parts.OpenDisplay='display'
        existing=self.put('PPU_PCU_ASSY_i/BOX_i.prt',b'previous')
        fem=self.put('PPU_PCU_ASSY_i/BOX_i.fem',b'keep')
        grid=n.grid_from_blocks(((1,0,0),(0,1,0),(0,0,1)),[('BOX',(0,0,0),(80,60,30))])
        grid.gauges=(1.,0.)
        def make(session,sf,master,solids,cad,report):
            self.assertNotEqual(P(cad.path),existing)
            self.assertEqual(P(cad.path).name,existing.name)
            self.assertFalse(P(cad.path).with_suffix('.fem').exists())
            self.assertIs(master,self.master)
            P(cad.path).write_bytes(b'updated')
            cad.written=n._result_version(cad.path)
            return NS(FullPath=cad.path)
        def reopen(slot,session,report,opener):
            self.assertEqual(existing.read_bytes(),b'previous')
            if broken:raise RuntimeError('CAD failure')
            return NS(FullPath=slot.path)
        with ExitStack() as stack:
            for method in ['_show_part','replace_box','blank_master','_verify_master','solids_of','find_occurrence']:
                stack.enter_context(patch.object(n,method))
            stack.enter_context(patch.object(n,'read_box',return_value=grid))
            stack.enter_context(patch.object(n,'_new_linked_dummy',make))
            stack.enter_context(patch.object(n,'Runner')).return_value.rebuild.return_value=grid,'Box'
            stack.enter_context(patch.object(n._ResultSlot,'save',lambda s,session:None))
            stack.enter_context(patch.object(n._ResultSlot,'reopen',reopen))
            def go():return n._run_design(self.session,NS(Sf=NS(IsIdealizedPart=lambda t:False)),None,*n.filenames(str(self.src)),self.report)
            if broken:
                with self.assertRaisesRegex(RuntimeError,'CAD failure'):go()
                self.assertEqual(existing.read_bytes(),b'previous')
            else:
                result=go()
                self.assertEqual(result['record']['ip'],str(existing))
                self.assertEqual(result['record']['fem'],str(fem))
                self.assertEqual(existing.read_bytes(),b'updated')
            self.assertEqual(fem.read_bytes(),b'keep')
            self.assertFalse(list(self.folder.glob('.nxm-*')))
    def test_existing_prt_fem_pair(self):
        self.run_ideal(False)
    def test_failed_cad_keeps_pair(self):
        self.run_ideal(True)
