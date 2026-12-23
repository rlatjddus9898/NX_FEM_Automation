"""Run the scan handshake with NX doubles and the genuine desktop reader."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import os, json, tempfile, struct, subprocess, unittest
from test_panel_save510 import n

REAL_OPEN=n.open_design
REAL_SEARCH=n._input_references
REAL_SHOW=n._show_part
class Import531(unittest.TestCase):
    def setUp(self):
        st=self.st=ExitStack()
        self.addCleanup(st.close)
        self.root=Path(st.enter_context(tempfile.TemporaryDirectory()))/'원본 A'
        self.root.mkdir()
        self.src=self.root/'PPU ASSY.PRT'
        self.src.write_bytes(b'assembly')
        self.box=self.root/'BOX.prt'
        self.box.write_bytes(b'box')
        self.out=self.root/'PPU ASSY_i'
        self.job=str(self.root/'job.json')
        self.req=dict(input=str(self.src),action='scan',desktop=530,tabs=1,review=1)
        n.put_json(self.job,self.req)
        self.r=r=n.ModuleLog(self.job,str(self.src));r.tabs=True;r.desktop_scan=True
        self.viewer=r.viewer=n.LiveReview(r,str(self.src));self.viewer.input_path(str(self.src))
        self.viewer._wait=self.reply
        self.session=NS(Parts=NS())
        self.uf=r.uf=NS(Sf=NS(IsIdealizedPart=lambda t:False))
        self.parts=[NS(Tag=1,Name='Housing',IsSolidBody=True)]
        self.proto=NS(FullPath=str(self.box),Tag=15,Bodies=self.parts,IsFullyLoaded=True)
        self.children=[self.child(2,self.proto)]
        self.master=NS(FullPath=str(self.src),Tag=3,Bodies=[],IsFullyLoaded=True,
                       ComponentAssembly=NS(RootComponent=NS(GetChildren=lambda:self.children)))
        r.catalog=n._local_parts(str(self.root),r)
        for key,value in [('_input_references',nullcontext()),('open_design',self.master),('find_occurrence',1),
                          ('_show_part',None),('_by_path',self.master)]:
            st.enter_context(patch.object(n,key,return_value=value))
        self.mesh=st.enter_context(patch.object(n,'_occurrence_mesh',return_value=self.triangle()))
        self.cad=st.enter_context(patch.object(n,'_run_design',return_value=dict(state='ok',message='ok')))
        self.engine=os.getenv('NX_MODULE_ENGINE')
    def child(self,tag,proto):
        return NS(Tag=tag,DisplayName='Part %d'%tag,IsSuppressed=False,Prototype=proto,GetChildren=lambda:[])
    def triangle(self):
        return dict(triangles=1,data=struct.pack('<9f',0,0,0,1,0,0,0,1,0),bounds=[0,0,0,1,1,0])
    def desktop(self):
        engine=self.engine
        if not engine:self.skipTest('Set NX_MODULE_ENGINE to run the compiled desktop reader')
        out=subprocess.run([engine,'--scan-test',self.job],check=True,stdout=subprocess.PIPE,timeout=30)
        return json.loads(out.stdout.decode('utf-8').strip().splitlines()[-1])
    def reply(self,filename,poll):
        d=self.view=json.loads(Path(self.job+'.view.json').read_text(encoding='utf8'))
        self.assertEqual((d['phase'],d['seq']),('select',2))
        self.assertEqual(d['source_hash'],n.sha(str(self.src)))
        self.parsed=self.desktop() if self.engine else d['candidates']
        n.put_json(filename,dict(token=d['token'],phase='select',action='start',jobs=self.parsed))
    def run_scan(self):
        result=n._desktop_batch(self.session,self.uf,None,str(self.src),self.r,self.req)
        self.assertEqual(result['count'],len(self.parsed))
        self.assertEqual(self.cad.call_count,len(self.parsed))
        for i,item in enumerate(self.parsed):
            reply=json.loads(Path(self.job+'.item.'+str(i)).read_text(encoding='utf8'))
            self.assertEqual((reply['key'],reply['state']),(item['key'],'ok'))
    def test_same_directory_and_live_mesh(self):
        self.run_scan()
        self.assertEqual((self.out/self.box.name).read_bytes(),b'box')
        self.assertEqual(self.desktop()[0]['coords'],9)
    def test_hardware_filtered_before_preview_cad_but_not_master_copy(self):
        hardware=['CHCS.prt','HSCS.prt','M12x25.prt','인서트.prt','M2_WASHER.prt']
        for i,name in enumerate(hardware):
            path=self.root/name
            path.write_bytes(b'hardware')
            # A misleading body label would previously have ranked this as BOX.
            proto=NS(FullPath=str(path),Tag=50+i,IsFullyLoaded=True,
                     Bodies=[NS(Tag=80+i,Name='BOX',IsSolidBody=True)])
            self.children.append(self.child(20+i,proto))
        self.r.catalog=n._local_parts(str(self.root),self.r)
        self.run_scan()
        self.assertEqual([i['name'] for i in self.parsed],['BOX'])
        self.assertEqual([p['name'] for p in self.view['parts']],['BOX.prt'])
        self.assertEqual(self.mesh.call_count,1)
        self.assertEqual(self.cad.call_count,1)
        for name in hardware:
            self.assertEqual((self.out/name).read_bytes(),b'hardware')
    def test_inventory_precedes_copy_and_preview(self):
        real=n._save_bundle
        def before(master,report):
            current=json.loads(Path(self.job+'.view.json').read_text())
            self.assertEqual(current['phase'],'inventory')
            self.assertEqual(self.desktop()[0]['coords'],0)
            self.assertFalse(self.out.exists())
            self.mesh.assert_not_called()
            return real(master,report)
        with patch.object(n,'_save_bundle',side_effect=before):
            self.run_scan()
    def test_plain_prt_no_preview(self):
        self.children.clear()
        self.master.Bodies=self.parts
        self.mesh.side_effect=ValueError('facets')
        self.run_scan()
        self.assertEqual(self.parsed[0]['name'],self.src.stem)
        self.assertEqual(self.view['groups'],[])
        self.assertIn('미리보기',str(self.view['warnings']))
    def test_copy_conflict_preserves_local_edit(self):
        self.out.mkdir();target=self.out/self.box.name
        target.write_bytes(b'keep')
        self.run_scan()
        self.assertEqual(target.read_bytes(),b'keep')
        self.assertIn('사본 저장 생략',str(self.view['warnings']))
    def test_copy_denied_and_facets_failed(self):
        self.mesh.side_effect=ValueError('no facets')
        with patch.object(n,'_save_bundle',side_effect=PermissionError('locked')):
            self.run_scan()
        self.assertEqual(self.parsed[0]['name'],'BOX')
        self.assertEqual(self.desktop()[0]['coords'],0)
    def test_lost_live_link(self):
        self.run_scan()
        Path(self.job+'.live').unlink()
        item=self.desktop()[0]
        self.assertEqual((item['name'],item['coords']),('BOX',0))
    def test_broken_reference_does_not_hide_box(self):
        self.children.extend([self.child(5,NS(Tag=25)),self.child(8,NS(Tag=28,IsFullyLoaded=False,FullPath=str(self.root/'missing.prt')))])
        self.run_scan()
        self.assertEqual([item['name'] for item in self.parsed],['BOX'])
    def test_repeated_occurrences_grouped(self):
        if not self.engine:self.skipTest('Set NX_MODULE_ENGINE for occurrence grouping')
        self.children.append(self.child(4,self.proto))
        self.run_scan()
        self.assertEqual(self.desktop()[0]['name'],'BOX  × 2')
    def test_mixed_mesh_visibility(self):
        self.parts.append(NS(Tag=12,Name='Housing2',IsSolidBody=True))
        self.mesh.side_effect=[ValueError('no facets'),self.triangle()]
        self.run_scan()
        self.assertEqual([t['coords'] for t in self.desktop()],[0,9])
    def test_triangle_limit_keeps_both(self):
        self.parts.append(NS(Tag=12,Name='Housing2',IsSolidBody=True))
        with patch.object(n,'_MESH_LIMIT',1):
            self.run_scan()
        self.assertEqual([t['coords'] for t in self.desktop()],[9,0])
    def test_cancel_is_not_a_warning(self):
        with patch.object(n,'_save_bundle',side_effect=n.StopRequested('stop')):
            with self.assertRaises(n.StopRequested):
                self.run_scan()
        self.cad.assert_not_called()
    def test_unavailable_body_collection(self):
        self.children.insert(0,self.child(7,NS(Tag=77,IsFullyLoaded=True,FullPath=str(self.box),Bodies=[object()])))
        self.run_scan()
        self.assertEqual(len(self.parsed),1)
        self.assertIn('솔리드 확인 생략',str(self.view['warnings']))
    def test_search_open_and_restore_nx_options(self):
        dirs=[['old'],[True]]
        def setdirs(paths,flags):dirs[:]=[paths,flags]
        options=NS(ComponentsToLoad=0,ComponentLoadMethod=0,UsePartialLoading=True,
                   GetSearchDirectories=lambda:dirs,SetSearchDirectories=setdirs)
        nx=NS(LoadOptions=NS(LoadComponents=NS(All=1),LoadMethod=NS(FromDirectory=1,SearchDirectories=2)))
        opened=[]
        parts=self.session.Parts
        def display(path):
            self.assertEqual(dirs[0][0],str(self.root))
            self.assertEqual(Path.cwd(),self.root)
            self.assertFalse(options.UsePartialLoading)
            opened.append(path);parts.Work=self.master
            return self.master,None
        def member(path):
            opened.append(path);return self.proto,None
        parts.LoadOptions=options;parts.Work=None
        parts.OpenDisplay=display;parts.OpenBase=member
        with patch.object(n,'NXOpen',nx,create=True),patch.object(n,'_input_references',REAL_SEARCH),patch.object(n,'open_design',REAL_OPEN),patch.object(n,'_show_part',REAL_SHOW):
            self.run_scan()
        self.assertEqual(opened,[str(self.src),str(self.box)])
        self.assertEqual(dirs,[['old'],[True]])
        self.assertEqual(options.ComponentLoadMethod,0)
        self.assertTrue(options.UsePartialLoading)
    def test_partial_tree_without_status_rows(self):
        missing=NS(Tag=72,FullPath=str(self.root/'MISSING.prt'),IsFullyLoaded=False)
        self.children.append(self.child(7,missing))
        self.assertTrue(n._usable_subset(self.session,self.master,str(self.root),self.r.catalog[1],self.r,{}))
        self.assertEqual(self.r.unresolved,{'missing.prt'})
        self.run_scan()
        self.assertEqual([t['name'] for t in self.parsed],['BOX'])
