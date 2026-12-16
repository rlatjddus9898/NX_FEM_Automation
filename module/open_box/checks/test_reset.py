"""Drive both active review phases through the real journal's on-disk protocol."""
import contextlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from test_silhouette import nx


class TestReset(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.file=str(self.folder/'job.json')
        self.first=str(self.folder/'A'/'B.prt')
        self.next=str(self.folder/'C'/'D.prt')
        for src in (self.first,self.next):
            Path(src).parent.mkdir()
            Path(src).write_bytes(b'source')
        nx.put_json(self.file,dict(review=1,input=self.first))
        self.session=NS(Parts=[])
        self.log=nx.ModuleLog(self.file,self.first)
        self.log.viewer=nx.LiveReview(self.log,self.first)
        self.restore=Mock()
        self.log.viewer.controls=self.restore
        self.log.viewer.input_path(self.first)

    def view(self):
        return json.loads(Path(self.file+'.view.json').read_text(encoding='utf8'))

    def test_two_consecutive_resets_reject_stale_replies_and_targets(self):
        phases=[]
        tokens=set()
        sequences=[]
        sources=[]
        books=[]
        saved=Path(self.first).with_name('B_i.prt')
        saved.write_bytes(b'approved')
        def check_event():
            event=self.view()
            self.assertNotIn(event['token'],tokens)
            sequences.append(event['seq'])
            tokens.add(event['token'])
            return event
        @contextlib.contextmanager
        def button(viewer):
            def poll():
                event=check_event()
                phases.append(event['phase'])
                event.update(action='start',index=0,size=8,step_mm=0,pocket_mm=0)
                # A stale reply racing with reset must never auto-select a new Box.
                nx.put_json(self.file+'.reply.'+event['token'],event)
                if len(phases)<3:
                    raise nx.ResetRequested()
            yield poll
        def select():
            event=check_event()
            self.assertEqual(event['phase'],'reset')
            self.assertEqual(json.loads(Path(self.file).read_text(encoding='utf8'))['input'],'')
            self.assertFalse(event['wait'])
            for field in ('groups','candidates','solids','warnings'):
                self.assertEqual(event[field],[])
            self.assertNotIn('index',event)
            self.assertFalse(self.log.saved_ip)
            self.assertFalse(self.log.viewer.item['before'])
            self.assertFalse(self.log.monitor.source)
            return self.next
        def transaction(session,uf,model,src,report):
            sources.append(src)
            self.assertEqual(json.loads(Path(self.file).read_text(encoding='utf8')),dict(review=1,input=src,reference_dir=str(Path(src).parent)))
            v=report.viewer
            books.append(v.book.path)
            self.assertEqual(v.item['source'],src)
            self.assertEqual(report.monitor.source,Path(src).name)
            self.assertEqual(v.meta['candidates'],[])
            self.assertNotIn('index',v.meta)
            self.assertFalse(report.saved_ip)
            self.assertFalse(report.warnings)
            v.meta['groups']=[dict(name=src,count=10)]
            v.meta['candidates']=[dict(label=src,ids=[0])]
            v.item['before']=b'preview'
            if len(sources)==2:
                report.saved_ip=str(saved)
                report.warn('old')
                v.meta['index']=0
                v.event('review',True)
            job={}
            selected=v.choose([src],job,False)
            self.assertEqual(job,dict(size=8,wall_mm=0,floor_mm=0))
            return selected
        with patch.object(nx,'_reset_button',button), patch.object(nx,'choose_interactive',select), \
                patch.object(nx,'run_module',transaction):
            result=nx._run_inputs(self.session,None,None,self.first,self.log)
        self.assertEqual(self.next,result)
        self.assertEqual(phases,['select','review','select'])
        self.assertEqual(sequences,[1,2,3,4,5])
        self.assertEqual(len(set(books)),3)
        self.assertEqual(self.restore.call_count,2)
        self.assertEqual(saved.read_bytes(),b'approved')
        self.assertEqual(Path(self.first).read_bytes(),b'source')

    def test_cancel_after_reset_preserves_files_and_returns_no_old_result(self):
        self.log.saved_ip=self.first
        with patch.object(nx,'choose_interactive',return_value=None), \
                patch.object(nx,'run_module',side_effect=nx.ResetRequested):
            result=nx._run_inputs(self.session,None,None,self.first,self.log)
        self.assertEqual(result['state'],'cancel')
        self.assertNotIn('ip',result)
        self.assertEqual(self.log.saved_ip,'')
        self.assertEqual(Path(self.first).read_bytes(),b'source')

    def test_manual_journal_reset_does_not_create_live_viewer(self):
        log=nx.ModuleLog('',self.first)
        with patch.object(nx,'choose_interactive',return_value=self.next), \
                patch.object(nx,'run_module',side_effect=[nx.ResetRequested,'ok']) as run:
            self.assertEqual(nx._run_inputs(self.session,None,None,self.first,log),'ok')
        self.assertEqual(run.call_args.args[3],self.next)
        self.assertFalse(hasattr(log,'viewer'))

    def test_regular_stop_does_not_reopen_picker(self):
        with patch.object(nx,'choose_interactive') as picker, \
                patch.object(nx,'run_module',side_effect=nx.StopRequested):
            with self.assertRaises(nx.StopRequested):
                nx._run_inputs(self.session,None,None,self.first,self.log)
        picker.assert_not_called()

    def test_new_unmodified_documents_only(self):
        docs=[NS(Tag=i,FullPath=str(self.folder/('%d.prt'%i)),IsModified=(i==2)) for i in range(1,4)]
        self.session.Parts=docs[:]
        with patch.object(nx,'close_copy',side_effect=self.session.Parts.remove) as close:
            nx._reset_documents(self.session,{2,3},docs[2].FullPath)
        close.assert_called_once_with(docs[2])
        self.assertEqual(self.session.Parts,docs[:2])

    def test_button_template_and_context_cleanup(self):
        self.assertIn('입력 초기화'.encode('utf-16le'),nx._reset_template())
        control=Mock()
        control.poll.side_effect=nx.ResetRequested
        with patch.object(nx,'_InputButton',return_value=control),patch.object(nx.os,'name','nt'):
            with self.assertRaises(nx.ResetRequested):
                with nx._reset_button(self.log.viewer) as poll:
                    poll()
        control.close.assert_called_once()


if __name__=='__main__':
    unittest.main()
