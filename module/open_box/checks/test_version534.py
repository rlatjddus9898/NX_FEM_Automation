"""Version advisory versus unrelated, simultaneous NX load errors."""
from test_panel_save510 import n
from types import SimpleNamespace as N
from pathlib import Path
from unittest.mock import Mock
import tempfile, unittest

MESSAGE="Part is not a valid version of component part"

class VersionNotice(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.source=str(Path(d.name)/'A_ASSY.prt')
        Path(self.source).write_bytes(b'original')
        self.report=n.ModuleLog('',self.source)
        self.parts=N(Work=None)
        self.session=N(Parts=self.parts)
        self.doc=N(Tag=3,FullPath=self.source,IsFullyLoaded=True)
    def status(self,*rows):
        return N(NumberUnloadedParts=len(rows),GetPartName=lambda i:rows[i][0],
                 GetStatus=lambda i:rows[i][1],GetStatusDescription=lambda i:rows[i][2],Dispose=Mock())
    def test_notice_disposed_and_logged_not_warned(self):
        s=self.status(('BOX.prt',111,MESSAGE))
        self.assertEqual(n.load_rows(s,self.report),[])
        s.Dispose.assert_called_once()
        self.assertTrue(any('BOX.prt' in r and MESSAGE in r for r in self.report.journal))
        self.assertEqual(self.report.warnings,[])
    def test_casing_spaces_and_reported_spelling(self):
        for msg in [MESSAGE.upper(), 'Part is not a valid version of the component part.',
                    'Part is  not a valid version of componenet part', 'PART is NOT a\nvalid version of component part, part left unloaded']:
            n.verify_rows([('BOX.prt',123,msg)],'ASSY',self.report)
    def test_real_missing_preserved(self):
        s=self.status(('BOX.prt',111,MESSAGE),('PCU.prt',641044,'File not found'))
        with self.assertRaisesRegex(n.MissingPart,'PCU.prt'):
            n.verify_rows(n.load_rows(s,self.report),'open',self.report)
    def test_other_failure_preserved(self):
        s=self.status(('BOX.prt',111,MESSAGE),('DECK.prt',906,'Invalid trailer'))
        with self.assertRaisesRegex(RuntimeError,'906'):
            n.verify_rows(n.load_rows(s,self.report),'open',self.report)
    def test_generic_version_not_suppressed(self):
        with self.assertRaisesRegex(RuntimeError,'newer'):
            n.verify_rows([('BOX.prt',222,'File written by newer NX version')],'open',self.report)
    def test_true_collision_is_fatal(self):
        with self.assertRaisesRegex(RuntimeError,'1020004'):
            n.verify_rows([('BOX.prt',1020004,MESSAGE)],'open',self.report)
    def test_registered_after_exception(self):
        def opening(path):
            self.parts.Work=self.doc
            raise RuntimeError(MESSAGE)
        part,rows,created=n._open_prt(self.session,self.source,self.report,opening,True)
        self.assertIs(part,self.doc)
        self.assertFalse(created)
        self.assertFalse(rows)
    def test_unrelated_directory_rejected(self):
        def opening(path):
            self.parts.Work=N(Tag=42,FullPath=str(Path(path).parent/'wrong'/'A_ASSY.prt'))
            raise RuntimeError(MESSAGE)
        with self.assertRaises(n._RegistrationConflict):
            n._open_prt(self.session,self.source,self.report,opening,True)
    def test_load_other_error(self):
        with self.assertRaisesRegex(RuntimeError,'fatal'):
            n._load_call(self.report,'full',Mock(side_effect=RuntimeError('fatal')))
    def test_cancel_not_filtered(self):
        with self.assertRaises(n.StopRequested):
            n._load_call(self.report,'full',Mock(side_effect=n.StopRequested(MESSAGE)))
    def test_result_reopen_with_notice(self):
        target=str(Path(self.source).parent/'BOX_i.fem')
        doc=N(Tag=9,FullPath=target)
        slot=n._ResultSlot(target,'.old')
        s=self.status(('BOX.prt',111,MESSAGE))
        self.assertIs(slot.reopen(self.session,self.report,lambda path:(doc,s)),doc)
        s.Dispose.assert_called_once()
    def test_no_document_not_assumed(self):
        slot=n._ResultSlot(str(Path(self.source).parent/'BOX_i.prt'),'.old')
        with self.assertRaises(RuntimeError):
            slot.reopen(self.session,self.report,Mock(side_effect=RuntimeError(MESSAGE)))
        self.assertIsNone(slot.doc)
