"""Read-only occurrence inventory with excluded nested assemblies and cycles."""
import csv
from pathlib import Path
import os
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

p = ModuleType("standalone_panel")
src = Path(__file__).resolve().parents[2] / 'source'
if os.environ.get("PANEL_INSTALLED_JOURNAL"):
    text = Path(os.environ["PANEL_INSTALLED_JOURNAL"]).read_text(encoding='utf-8-sig')
else:
    text = '\n'.join((src/f).read_text(encoding='utf-8-sig')
                     for f in ('NX_Assy_37.py','CommonPolicy.py','PanelPolicy.py','PanelInventory.py'))
exec(compile(text,'PanelJournal.py','exec'),p.__dict__)


class Inventory(unittest.TestCase):
    def make_batch(self, top, output):
        job = p.load_job(dict(input=str(top), reference_dir=str(top.parent),
                              output_dir=str(output), preview=True))
        report = p.Report(job)
        self.addCleanup(report.file.close)
        return p.PartBatch(job, report)

    def test_generated_runs_are_never_searched_as_missing_components(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        top = base / 'B.PRT'
        top.touch()
        results = base / 'B_idealization'
        old = results / 'old'
        current = results / 'new'
        archived = base / 'other' / 'renamed-results'
        source = base / 'Engineering_idealization'
        for folder in (old, current, archived, source):
            folder.mkdir(parents=True)
        for folder in (results, archived):
            (folder / '.panellab-output').touch()
        for folder in (old, current, archived):
            (folder / 'stale.PRT').touch()
            (folder / 'actual.PRT').touch()
        (source / 'actual.PRT').touch()
        batch = self.make_batch(top, current)
        visited = []
        walk = os.walk
        def observe(*args, **kwargs):
            for row in walk(*args, **kwargs):
                visited.append(Path(row[0]))
                yield row
        with patch.object(p.os, 'walk', observe):
            batch.add_children(str(top), [dict(file='stale.PRT'), dict(file='actual.PRT'),
                                           dict(file=str(old / 'stale.PRT'))])
        self.assertIn(source, visited)
        self.assertNotIn(results, visited)
        self.assertNotIn(archived, visited)
        self.assertEqual(list(batch.pending), [str(source / 'actual.PRT')])
        # Searching for an absent basename is optional. An explicit link to a
        # previous output still violates the original-input boundary.
        self.assertEqual(batch._counts['absent'], 1)
        self.assertEqual(batch._counts['missing'], 1)
        batch.finish_part(str(top),'container','')
        batch.finish_part(batch.pending.popleft(),'preview','ok')
        self.assertEqual(batch.result()['status'], 'partial')

    def test_explicit_result_input_keeps_only_real_links(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        results = base / 'B_idealization'
        old = results / 'previous'
        nested = old / 'parts'
        current = results / 'new'
        for folder in (nested, current):
            folder.mkdir(parents=True)
        (results / '.panellab-output').touch()
        top = old / 'B_i.PRT'
        sibling = old / 'side_i.prt'
        linked = nested / 'linked.PRT'
        external = base / 'master.PRT'
        for path in (top, sibling, linked, external, nested / 'oldcopy.PRT'):
            path.touch()
        batch = self.make_batch(top, current)
        with patch.object(p.os, 'walk', side_effect=AssertionError('must not scan old runs')):
            batch.add_children(str(top), [dict(file='side_i'), dict(file=str(linked)),
                                           dict(file=str(external)), dict(file='oldcopy.PRT'),
                                           dict(file='unknown/side_i.prt'), dict(display='side_i.prt')])
        self.assertEqual(list(batch.pending), list(map(str, (sibling, linked, external))))
        self.assertEqual(batch._counts['absent'], 1)
        self.assertEqual(batch._counts['missing'], 2)

    def reconcile(self, managed, native, by_tag=True, error=False):
        children = [SimpleNamespace(Tag=tag+1000, Prototype=SimpleNamespace(FullPath=name),
                                    Name=inst, DisplayName=name, IsSuppressed=False)
                    for tag, name, inst in managed]
        root = SimpleNamespace(GetChildren=lambda: children)
        work = SimpleNamespace(Tag=53, ComponentAssembly=SimpleNamespace(RootComponent=root))
        def cycle(owner, prev):
            self.assertEqual(owner, work.Tag)
            if error and prev:
                raise ValueError('UF interrupted')
            return prev+1 if prev < len(native) else 0
        api = SimpleNamespace(CycleInstOfPart=cycle,
                              AskPartNameOfChild=lambda tag: native[tag-1][0],
                              AskComponentData=lambda tag: (native[tag-1][0], '', native[tag-1][1]),
                              AskSuppressState=lambda tag: False)
        if by_tag:
            api.AskInstOfPartOcc = lambda tag: tag-1000
        self.log = []
        report = SimpleNamespace(row=lambda a,b: self.log.append((a,b)))
        return p.list_child_rows(SimpleNamespace(Assem=api), work, report)

    def test_scp_partial_managed_list(self):
        names = ['SP2_CON_BRACKTE_B', 'SCP1_CON BRACKET', 'SP2_CON_BKTA',
                 'SIDE_CLOSED PANEL_2', 'SIDE_CLOSUREPANEL']
        with tempfile.TemporaryDirectory() as folder:
            files = [str(Path(folder)/(name+'.PRT')) for name in names]
            top = str(Path(folder)/'SCP_ASSY.PRT')
            for f in files+[top]:
                Path(f).write_bytes(b'stub')
            native = [(f,str(idx)) for idx,f in enumerate(files,1)]
            rows = self.reconcile([(5,files[-1],'5')], native)
            self.assertEqual([row['file'] for row in rows], files)
            self.assertTrue(any('GetChildren 1개 / UF 5개' in msg for key,msg in self.log))
            job = p.load_job(dict(input=top, output_dir=folder, preview=True))
            report = p.Report(job)
            try:
                batch = p.PartBatch(job,report)
                batch.add_children(top,rows)
                batch.finish_part(top,'container','')
                self.assertEqual(list(batch.pending), files)
                while batch.pending:
                    batch.finish_part(batch.pending.popleft(),'preview','ok')
                with open(batch.result()['report'],encoding='utf-8-sig',newline='') as f:
                    inventory = list(csv.DictReader(f))
                self.assertCountEqual([r['원본 경로'] for r in inventory if r['상위 번호']=='1'], files)
            finally:
                report.file.close()

    def test_repeated_and_reordered_with_extra(self):
        native = [('a.prt','one'),('b.prt','two'),('a.prt','three'),('a.prt','four')]
        for by_tag in (True,False):
            rows = self.reconcile([(3,'a.prt','three'), (1,'a.prt','one')], native, by_tag)
            self.assertEqual([(r['file'],r['instance']) for r in rows], native)
        native = [('a.prt',''),('b.prt',''),('a.prt','')]
        rows = self.reconcile([(3,'a.prt','')],native,False)
        self.assertCountEqual([(r['file'],r['instance']) for r in rows], native)

    def test_only_direct_occurrences_and_real_repeated_placements(self):
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)/'a.prt'
            child = Path(folder)/'panel.prt'
            nested = Path(folder)/'bracket.prt'
            for path in (top, child, nested):
                path.touch()
            root = SimpleNamespace(Tag=100)
            def occurrence(tag, path, parent):
                return SimpleNamespace(Tag=tag, Name=str(tag), Parent=parent,
                                       Prototype=SimpleNamespace(FullPath=str(path)))
            one = occurrence(101, child, root)
            two = occurrence(102, child, root)
            matrix = SimpleNamespace(Xx=0,Xy=1,Xz=0,Yx=-1,Yy=0,Yz=0,Zx=0,Zy=0,Zz=1)
            one.GetPosition=lambda: (SimpleNamespace(X=-1.25,Y=0,Z=4.5),matrix)
            two.GetPosition=lambda: (SimpleNamespace(X=10,Y=3,Z=2),matrix)
            sub = occurrence(103, nested, one)
            root.GetChildren = lambda: [root, one, one, sub, two, occurrence(root.Tag, top, root)]
            work = SimpleNamespace(Tag=1, FullPath=str(top), ComponentAssembly=SimpleNamespace(RootComponent=root))
            batch = self.make_batch(top, folder)
            rows = p.list_child_rows(object(), work, batch.log)
            self.assertEqual([(r['file'], r['instance']) for r in rows],
                             [(str(child),'101'), (str(child),'102')])
            batch.add_children(str(top), rows)
            self.assertEqual(list(batch.pending), [str(child)])
            self.assertEqual(batch._counts['duplicate'], 1)
            batch.finish_part(str(top), 'container', '')
            one.GetChildren = lambda: [sub]
            work = SimpleNamespace(Tag=2, FullPath=str(child), ComponentAssembly=SimpleNamespace(RootComponent=one))
            batch.add_children(str(child), p.list_child_rows(object(), work, batch.log))
            while batch.pending:
                batch.finish_part(batch.pending.popleft(), 'preview', 'ok')
            with open(batch.result()['report'], encoding='utf-8-sig', newline='') as f:
                ledger = sorted(csv.DictReader(f), key=lambda row:int(row['번호']))
            poses=(Path(batch.directory)/'assembly-display.tsv').read_text().splitlines()
            self.assertEqual(poses,['2\t-1.25\t0\t4.5\t0\t1\t0\t-1\t0\t0\t0\t0\t1',
                '3\t10\t3\t2\t0\t1\t0\t-1\t0\t0\t0\t0\t1'])
            self.assertEqual([(r['상위 번호'],r['원본 경로']) for r in ledger],
                             [('',str(top)),('1',str(child)),('1',str(child)),('2',str(nested))])

    def test_self_reference_on_temporary_copy_preserves_distinct_same_leaf(self):
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)/'a.prt'
            copy = Path(folder)/'nxid_08a38a6f322b440f.prt'
            other = Path(folder)/'different'/'a.prt'
            similar = Path(folder)/'a_.prt'
            other.parent.mkdir()
            files = [top, copy, other, similar]
            for path in files:
                path.touch()
            self_row = SimpleNamespace(Tag=10, Prototype=SimpleNamespace(FullPath=str(top)), Name='a_')
            work = SimpleNamespace(Tag=5,FullPath=str(copy),
                ComponentAssembly=SimpleNamespace(RootComponent=SimpleNamespace(GetChildren=lambda:[self_row])))
            api = SimpleNamespace(CycleInstOfPart=lambda owner,prev:prev+1 if prev<len(files) else 0,
                                  AskPartNameOfChild=lambda tag:str(files[tag-1]))
            batch = self.make_batch(top, folder)
            rows = p.list_child_rows(SimpleNamespace(Assem=api), work, batch.log)
            self.assertEqual([r['file'] for r in rows], [str(other), str(similar)])
            batch.add_children(str(top), rows)
            self.assertEqual(list(batch.pending), [str(other), str(similar)])

    def test_unrelated_or_incomplete_uf_cannot_duplicate(self):
        managed = [(1,'folder1/a.prt','inst')]
        native = [('folder2/a.prt','inst'),('folder3/a.prt','inst')]
        rows = self.reconcile(managed,native,False)
        self.assertEqual([r['file'] for r in rows], ['folder1/a.prt'])
        self.assertTrue(any('대응 불명확' in msg for key,msg in self.log))
        rows = self.reconcile(managed,native,True,True)
        self.assertEqual([r['file'] for r in rows], ['folder1/a.prt'])

    def test_inventory(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            paths = [folder/name for name in ('상위.prt','insertA.prt','중간.prt','leaf.prt','work.prt')]
            top,ex,sub,leaf,part=map(str,paths)
            for f in paths:
                f.write_bytes(b'no edits')
            job = p.load_job(dict(input=top,output_dir=root,exclude_text='insert',preview=True))
            report = p.Report(job)
            try:
                batch = p.PartBatch(job,report)
                def child(x, n='', suppressed=False):
                    return dict(file=x,instance=n,display=Path(x).name,suppressed=suppressed)
                batch.add_children(top,[child(ex,'1'),child(ex,'2'),child(part),child(part),
                                        child(str(folder/'missing.prt'))])
                batch.finish_part(top,'container','')
                self.assertEqual(list(batch.pending),[part])
                batch.finish_part(batch.pending.popleft(),'preview','ok')
                seen=[]
                def sample(path,log):
                    seen.append(path)
                    return {ex:[child(sub,'a, "b"')], sub:[child(leaf,'leaf',True),child(ex)],leaf:[]}[path]
                with patch.object(p, 'inventory_children', sample):
                    data=batch.result()
                with open(data['report'],encoding='utf-8-sig',newline='') as f:
                    rows=list(csv.DictReader(f))
                self.assertEqual(seen,[ex,sub,leaf])
                self.assertFalse(batch.pending)
                self.assertTrue(all(f.read_bytes()==b'no edits' for f in paths))
                self.assertEqual(len(rows),9)
                self.assertEqual([r['깊이'] for r in rows if r['원본 경로']==leaf],['3'])
                self.assertEqual([r['인스턴스'] for r in rows if r['원본 경로']==sub],['a, "b"'])
                self.assertEqual([r['억제 상태'] for r in rows if r['원본 경로']==leaf],['억제'])
                self.assertTrue({'순환 참조','제외','중복','하위 파일 없음 · 건너뜀'} <= {r['상태'] for r in rows})
                self.assertEqual(data['status'], 'preview')
                self.assertNotIn('첫 오류', data['message'])
                self.assertEqual(len([r for r in rows if r['최초 번호']]),3)
            finally:
                report.file.close()


class Scope(unittest.TestCase):
    """Use the actual execute, queue, ledger and comparison writers. Only
    NX document access, tessellation and the native edit are test doubles."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        def part(name):
            path = self.folder / (name + '.PRT')
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'original')
            return str(path)
        self.top = part('SCP_ASSY')
        self.sub = part('SCP1_CON BRACKET')
        self.first = part('first/SIDE_CLOSED PANEL_2')
        self.second = part('second/SIDE_CLOSED PANEL_2')
        self.hardware = [part(s) for s in ('BOLT_02', 'WASHER', 'M2x10', 'INSERT')]
        self.orphan = part('unrelated')
        self.tree = {self.top: [self.first, self.sub, self.first] + self.hardware,
                     self.sub: [self.second]}

    def dispatch(self, **options):
        job = p.load_job(dict(input=self.top, output_dir=str(self.folder), **options))
        edited, observed = [], []
        def children(source):
            return [dict(file=path, instance=str(i), display=Path(path).name)
                    for i, path in enumerate(self.tree.get(source, []))]
        def open_part(source):
            observed.append(source)
            return SimpleNamespace(Tag=len(observed), FullPath=source,
                                   Bodies=[SimpleNamespace(IsSolidBody=True)]), None
        def edit(current, detail, state, *args):
            source = current['input']
            if source==self.top and getattr(self, 'empty_root', False):
                # Native assembly has three displayed solids, but all of
                # them belong to occurrences. Use the real Promote guard.
                def fake_open(session, source, job, report, phase, scan, usecopy):
                    scan['children']=children(source)
                    return SimpleNamespace(Tag=100, Bodies=[SimpleNamespace(IsSolidBody=True, IsOccurrence=True) for row in scan['children']])
                with patch.object(p,'_open_copy',side_effect=fake_open),patch.object(p,'_by_path',return_value=None),patch.object(p,'_open_documents',return_value=[]):
                    return p.process_promoted_node(current, detail, state, *args)
            edited.append(source)
            if children(source):
                p.queue_children(current, detail, state, children(source))
            Path(detail.target).write_bytes(b'idealized')
            return 'ok', 'saved', detail.target, 0, 0
        session = SimpleNamespace(Parts=SimpleNamespace(OpenBaseDisplay=open_part))
        nx = SimpleNamespace(Session=SimpleNamespace(GetSession=lambda: session),
            UF=SimpleNamespace(UFSession=SimpleNamespace(GetUFSession=lambda: SimpleNamespace(Modl=object()))))
        report = p.Report(job)
        try:
            with patch.object(p, 'NXOpen', nx, create=True), patch.object(p, 'close_copy'), \
                 patch.object(p, 'list_child_rows', side_effect=lambda uf,w,r: children(w.FullPath)), \
                 patch.object(p, 'capture_mesh', return_value=dict(triangles=1, data=bytes(36))), \
                 patch.object(p, '_panel_process_node', side_effect=edit):
                result = p.execute(job, report)
            with open(result['report'],encoding='utf-8-sig',newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertCountEqual([r['원본 경로'] for r in rows if r['출력 PRT']], edited)
            self.assertTrue(all(Path(path).read_bytes() == b'original' for path in edited+observed))
            self.assertEqual(len(rows), 1 + sum(map(len, self.tree.values())))
            self.observed = observed
            return result, rows, edited
        finally:
            report.file.close()

    def test_panel_desktop_selection_does_not_open_siblings(self):
        scan, _, _=self.dispatch()
        ledger=scan['report']
        poses=b'2\t100\t3\t2\t0\t1\t0\t-1\t0\t0\t0\t0\t1\n'
        Path(ledger).with_name('assembly-display.tsv').write_bytes(poses)
        result,rows,edited=self.dispatch(panel_scope='selection',inventory_file=ledger,selected_parts=[self.second,self.second])
        self.assertEqual(result['status'],'ok')
        self.assertEqual(edited,[self.second])
        self.assertEqual(self.observed,[])
        self.assertEqual(Path(result['report']).with_name('assembly-display.tsv').read_bytes(),poses)
        second=next(r for r in rows if r['출력 PRT'])
        parent=next(r for r in rows if r['번호']==second['상위 번호'])
        self.assertEqual(parent['원본 경로'],self.sub)
        self.assertTrue(all(not r['출력 PRT'] for r in rows if r['원본 경로']!=self.second))
        self.assertEqual(sum(r['상태']=='중복' for r in rows),1)
        result,rows,edited=self.dispatch(panel_scope='selection',inventory_file=result['report'],selected_parts=[self.sub])
        self.assertEqual(edited,[self.sub])
        self.assertEqual(self.observed,[])
        with self.assertRaisesRegex(ValueError, '트리'):
            self.dispatch(panel_scope='selection',inventory_file=ledger,selected_parts=[self.orphan])

    def test_tcp_ob_assembly_empty_root(self):
        paths=[self.folder/name for name in ['1_panel_assy.prt','tcp_new.prt','tcp_6.prt','ob_new.prt']]
        for path in paths:
            path.write_bytes(b'original')
        self.top,*kids=map(str,paths)
        self.empty_root=True
        self.tree={self.top:kids}
        scan,rows,edited=self.dispatch(panel_scope='panels')
        self.assertCountEqual(edited,kids)
        self.assertEqual(scan['status'],'ok')
        print('PASS no cached tree',scan['message'],[Path(f).name for f in edited])
        for mode,names in [('panels',None),('selection',[kids[1]]),('selection',None),('selection',kids)]:
            scan,rows,edited=self.dispatch(inventory_file=scan['report'],panel_scope=mode,selected_parts=names)
            self.assertCountEqual(edited,names or kids)
            self.assertEqual(scan['status'],'ok')
            self.assertTrue(any(row['원본 경로']==self.top and row['상태']=='하위 부품만 처리' and not row['출력 PRT'] for row in rows))
            print('PASS',mode,scan['message'],[Path(f).name for f in edited])
        self.tree={self.top:kids+[kids[0],*self.hardware]}
        scan,rows,edited=self.dispatch(panel_scope='panels',exclude_text='ob_new')
        self.assertCountEqual(edited,kids[:2])
        scan,rows,edited=self.dispatch(inventory_file=scan['report'],panel_scope='panels',exclude_text='ob_new')
        self.assertCountEqual(edited,kids[:2])
        print('PASS duplicate, custom exclusion and hardware',scan['message'])

    def test_panel_desktop_all_resolved_nonhardware(self):
        deck=str(self.folder/'deck-a.PRT')
        Path(deck).write_bytes(b'original')
        self.tree[self.top].append(deck)
        self.tree[self.first]=self.hardware
        scan,_,_=self.dispatch()
        result,rows,edited=self.dispatch(panel_scope='panels',inventory_file=scan['report'])
        self.assertEqual(result['status'],'ok')
        self.assertEqual(self.observed,[])
        self.assertCountEqual(edited,[self.top,self.sub,self.first,self.second,deck])
        self.assertEqual(len([r for r in rows if r['출력 PRT']]),5)
        self.assertTrue(all(h not in edited for h in self.hardware))

    def test_selected_nested_prototype_only(self):
        result, rows, edited = self.dispatch(selected_parts=[self.second])
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(edited, [self.second])
        omitted = [r['원본 경로'] for r in rows if r['상태'] == '미선택']
        self.assertCountEqual(omitted, [self.top, self.sub, self.first])
        self.assertEqual(sum(r['상태'] == '중복' for r in rows), 1)
        # The display source survives without a fictitious after-mesh.
        review = Path(result['review'])
        for row in review.read_text(encoding='utf-8').splitlines():
            columns = row.split('\t')
            if columns[-1] in omitted:
                self.assertEqual(columns[5], '1')
        self.assertEqual(len(list(review.parent.glob('*.a'))), 3)
        self.assertFalse(list(review.parent.glob('*.b')))

    def test_checked_prototypes_then_unrestricted_full(self):
        result, _, edited = self.dispatch(selected_parts=[self.first, self.first, self.sub])
        self.assertEqual(result['status'], 'ok')
        self.assertCountEqual(edited, [self.first, self.sub])
        for settings in ({'selected_parts': None}, {'exclude_text': ''}):
            result, rows, edited = self.dispatch(**settings)
            self.assertEqual(result['status'], 'ok')
            self.assertCountEqual(edited, [self.top, self.sub, self.first, self.second])
            self.assertCountEqual([r['원본 경로'] for r in rows if r['상태'] == '제외'], self.hardware)

    def test_existing_parent_with_missing_hardware_and_another_child(self):
        absent = [str(self.folder/(x+'.prt')) for x in ('INSERT', 'M3x8', 'SPARE_BKT')]
        self.tree[self.first] = absent
        for options, expected in [({}, [self.top, self.first, self.sub, self.second]),
                                   ({'selected_parts': [self.first]}, [self.first])]:
            result, rows, edited = self.dispatch(**options)
            self.assertEqual(result['status'], 'ok')
            self.assertIn('하위 파일 없음 1개 건너뜀',result['message'])
            self.assertNotIn('첫 오류',result['message'])
            self.assertCountEqual(edited, expected)
            parent = next(row for row in rows if row['원본 경로']==self.first and row['출력 PRT'])
            skipped = [r for r in rows if r['상위 번호']==parent['번호']]
            self.assertEqual([r['상태'] for r in skipped], ['제외','제외','하위 파일 없음 · 건너뜀'])
            self.assertFalse(any(r['출력 PRT'] or r['원본 경로'] for r in skipped))
            self.assertFalse(any(Path(path).exists() for path in absent))

    def test_missing_root_still_rejected(self):
        Path(self.top).unlink()
        with self.assertRaisesRegex(ValueError, '입력 파일'):
            p.load_job(dict(input=self.top, output_dir=str(self.folder)))

    def test_stale_or_foreign_selection_does_not_expand_scope(self):
        result, _, edited = self.dispatch(selected_parts=[self.orphan])
        self.assertFalse(edited)
        self.assertEqual(result['status'], 'error')
        result, _, edited = self.dispatch(selected_parts=[self.second, self.orphan])
        self.assertEqual(edited, [self.second])
        self.assertEqual(result['status'], 'partial')
        self.assertIn(self.orphan, result['message'])
        result, _, edited = self.dispatch(selected_parts=[self.second], exclude_text='CON BRACKET')
        self.assertFalse(edited)
        self.assertEqual(result['status'], 'error')

    def test_invalid_scope_fails_closed(self):
        base = dict(input=self.top, selected_parts=[self.first])
        for names in ([], self.first, [None], ['file.prt'], [self.top], [self.orphan+'X.prt'], self.hardware):
            with self.assertRaises(ValueError):
                p.load_job(dict(base, selected_parts=names))
        for options in ({'preview': True}, {'workers': 2}, {'inputs': [self.top, self.sub]},
                        {'exclude_text': 'CLOSED'}, {'exclude_text': 'SCP_ASSY'}):
            with self.assertRaises(ValueError):
                p.load_job(dict(base, **options))

    def test_hardware_and_structural_terms(self):
        default = p.exclusion_list(p.DEFAULT_EXCLUDE)
        for path in ('BOLT_HOLE_PANEL.PRT','M3_BRACKET.PRT','SCP_INSERT_PLATE.PRT',
                     'FRAME_M2.PRT','SP2_CON_BKTA.PRT','WASHER/CUSTOM3.PRT'):
            self.assertFalse(p.excluded_name(path, default), path)
        for path in ('M2.PRT','M2.5X10.PRT','SHCS_4.PRT','볼트_03.PRT','와셔.PRT'):
            self.assertTrue(p.excluded_name(path, default), path)
        self.assertTrue(p.excluded_name('SCP_BRACKET.PRT', p.exclusion_list('brack')))
        extended = p.exclusion_list(p.DEFAULT_EXCLUDE + ', SAMPLE')
        self.assertTrue(p.excluded_name('SAMPLE_PANEL.PRT', extended))
        self.assertFalse(p.excluded_name('M3_BRACKET.PRT', extended))


class MissingLoad(unittest.TestCase):
    """NX-like load statuses, including a repeated hardware diagnostic at
    display and re-open. Actual document associations are checked by stock code."""
    def setUp(self):
        self.log = []
        self.report = SimpleNamespace(row=lambda a,b: self.log.append((a,b)),
            item=p.review_item('SIDE_CLOSURE PANEL.PRT'), target='SIDE_CLOSURE PANEL_i.PRT')
        self.master = SimpleNamespace(Tag=1, FullPath=self.report.item['source'],
            IsFullyLoaded=True, ComponentAssembly=SimpleNamespace(RootComponent=None))
        self.ip = SimpleNamespace(Tag=2, FullPath=self.report.target, IsFullyLoaded=True)
        self.parts = SimpleNamespace(Work=self.master)
        self.session = SimpleNamespace(Parts=self.parts)
        nx = SimpleNamespace(Session=SimpleNamespace(GetSession=lambda: self.session))
        patcher = patch.object(p, 'NXOpen', nx, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.disposed = 0
        self.missing = [('INSERT.prt',641044,'missing'), ('M3.PRT',641044,'missing'),
                        (r'C:\old\SPARE_BKT.prt',641044,'missing')]

    def status(self, rows):
        def dispose():
            self.disposed += 1
        return SimpleNamespace(NumberUnloadedParts=len(rows),
            GetPartName=lambda i: rows[i][0], GetStatus=lambda i: rows[i][1],
            GetStatusDescription=lambda i: rows[i][2], Dispose=dispose)

    def test_master_display_and_recheck_survive_missing_references(self):
        children = [dict(file='', display='M3'), dict(file='', display='SPARE_BKT')]
        self.parts.OpenBaseDisplay = lambda path: (self.master, self.status(self.missing))
        scan = dict(children=[], uf=object())
        with patch.object(p, 'list_child_rows', return_value=children):
            self.assertIs(p.open_once(self.session, self.master.FullPath, 'open', self.report,
                                      scan, False), self.master)
        self.assertEqual(scan['blocked'], '')
        self.assertEqual(scan['children'], children)
        def display(part, *unused):
            self.parts.Work = part
            return 0, self.status(self.missing)
        self.parts.SetDisplay = display
        self.assertIs(p._show_part(self.session,self.ip,self.report),self.ip)
        self.parts.OpenBaseDisplay = lambda path: (self.ip, self.status(self.missing))
        snap = SimpleNamespace(bodies=[object()], rows=[object()], volume=None)
        body = SimpleNamespace(GetFaces=lambda: [object()])
        source = self.master.FullPath
        with patch.object(p,'_verify_master') as linkage, \
                patch.object(p,'_check_promotions',return_value=[body]) as promote, \
                patch.object(p,'capture_review'), patch.object(p,'close_copy'):
            p._promote_recheck(self.session,SimpleNamespace(Sf=object()),object(),
                 self.master,[body],dict(input=source),self.ip.FullPath,self.report,snap,children)
            linkage.assert_called_once()
            promote.assert_called_once()
        self.assertEqual(self.disposed, 3)
        self.assertEqual(sum(a=='하위 참조 생략' for a,b in self.log),9)

    def test_hardware_without_loaded_occurrence_and_nested_placement(self):
        scan = dict(children=[])
        p.inspect_tree(scan, self.missing[:2], 'open', self.report)
        self.assertEqual(scan['blocked'], '')
        leaf = SimpleNamespace(Tag=4, DisplayName='SPARE_BKT', Prototype=None)
        mid = SimpleNamespace(Tag=3, DisplayName='PANEL', GetChildren=lambda:[leaf])
        self.master.ComponentAssembly.RootComponent = SimpleNamespace(GetChildren=lambda:[mid])
        scan['children'] = [dict(file='PANEL.PRT',display='PANEL')]
        p.inspect_tree(scan, self.missing, 'open', self.report)
        self.assertEqual(scan['blocked'], '')

    def test_full_load_drops_only_unavailable_child_occurrences(self):
        self.master.IsFullyLoaded = False
        self.parts.OpenBaseDisplay = lambda path: (self.master, self.status([]))
        def load():
            self.master.IsFullyLoaded = True
            return self.status(self.missing)
        self.master.LoadThisPartFully = load
        early = [dict(file='',display=name,instance=str(i))
                 for i,name in enumerate(('M3','M3','SPARE_BKT','available'))]
        scan = dict(children=[], uf=object())
        with patch.object(p,'_query_panel_children',side_effect=[early,[early[-1]]]):
            p.open_once(self.session, self.master.FullPath, 'open', self.report,scan,False)
        self.assertEqual(scan['children'], early)
        self.assertEqual(scan['blocked'], '')
        self.assertEqual(self.disposed, 2)
        self.master.IsFullyLoaded = False
        with patch.object(p,'_query_panel_children',side_effect=[early,[dict(file='changed.prt')]]), \
                patch.object(p,'close_copy'), self.assertRaisesRegex(RuntimeError,'자식 수'):
            p.open_once(self.session, self.master.FullPath, 'open', self.report,
                        dict(children=[], uf=object()), False)

    def test_missing_master_unrelated_dependency_and_damaged_children_still_fail(self):
        cases = [(self.master.FullPath,641044,'missing'), (self.ip.FullPath,641044,'missing'),
                 ('unknown_wave.prt',641044,'missing'), ('WAVE_M3.prt',641044,'missing'), ('',641044,'missing'),
                 ('INSERT.prt',906,'invalid trailer'), ('SPARE_BKT.prt',906,'damaged')]
        for row in cases:
            scan = dict(children=[dict(file='SPARE_BKT.PRT', display='SPARE_BKT')])
            p.inspect_tree(scan,self.missing + [row], 'open', self.report)
            self.assertIn('NX ' + str(row[1]),scan['blocked'],row)
        with self.assertRaises(p.MissingPart):
            p.verify_rows(self.missing, 'standalone', self.report)
        self.parts.SetDisplay = lambda *args: (0,self.status(self.missing + [cases[0]]))
        with self.assertRaises(p.MissingPart):
            p._show_part(self.session,self.ip,self.report)
        self.assertEqual(self.disposed,1)


if __name__=='__main__':
    unittest.main(verbosity=2)
