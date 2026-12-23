from test_panel_save510 import n
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import Mock,patch
from contextlib import ExitStack
import unittest,tempfile,os

class NXError(Exception):
    def __init__(self,code):
        super().__init__('NX '+str(code));self.ErrorCode=code

class Thermal533(unittest.TestCase):
    def setUp(self):
        self.st=ExitStack();self.addCleanup(self.st.close)
        self.base=root=Path(self.st.enter_context(tempfile.TemporaryDirectory()))/'NX 2007'
        self.folder=root/'SIMULATION'/'templates';self.folder.mkdir(parents=True)
        self.template=self.folder/n._METRIC;self.template.write_bytes(b'test')
        self.ip=NS(FullPath=str(root/'BOX_i.prt'),Tag=1)
        Path(self.ip.FullPath).write_bytes(b'keep')
        self.target=str(root/'nxm_test.fem')
        self.slot=n._ResultSlot(self.target,'.backup')
        self.fem=NS(Tag=9,FullPath=self.target,PartUnits='mm')
        self.report=n.ModuleLog('',self.ip.FullPath)
        self.st.enter_context(patch.dict(os.environ,dict(NX_MODULE_INSTALL_ROOT=str(root),UGII_BASE_DIR='',UGII_ROOT_DIR='',UGII_TEMPLATE_DIR='')))
        self.st.enter_context(patch.object(n,'NXOpen',NS(BasePart=NS(Units=NS(Millimeters='mm',Inches='inch')),Part=NS(Units=NS(Millimeters='Part.mm'))),create=True))
        self.builders=[];self.session=NS(Parts=NS(Work=self.ip,FileNew=self.make,OpenBaseDisplay=lambda path:(self.fem,None)))
        self.success=4;self.code=3815003
    def make(self):
        builder=Mock();self.builders.append(builder)
        def commit():
            self.assertEqual(builder.Units,'Part.mm')
            self.assertFalse(builder.UseBlankTemplate)
            if self.success!=len(self.builders):raise NXError(self.code)
            return self.fem
        builder.Commit.side_effect=commit
        return builder
    def go(self):
        return n._space_new(self.session,self.target,'mm',self.report)
    def test_nx_code_only_retries_native_absolute(self):
        self.assertIs(self.go(),self.fem)
        self.assertEqual([b.TemplateFileName for b in self.builders],[n._METRIC,str(self.template)]*2)
        for b in self.builders:b.Destroy.assert_called_once()
    def test_palette_exact_metric(self):
        self.success=5
        (self.folder/'space.pax').write_text('<PaletteEntry><Filename>'+n._METRIC+'</Filename><Presentation name="Space Systems Thermal"/><Units>mm</Units></PaletteEntry>')
        self.assertIs(self.go(),self.fem)
        self.assertEqual(self.builders[-1].TemplatePresentationName,'Space Systems Thermal')
    def test_missing_template(self):
        self.template.write_bytes(b'')
        with self.assertRaises(n._TemplateUnavailable):self.go()
        self.assertFalse(self.builders)
    def test_non_template_failure_no_retry(self):
        self.code=906
        with self.assertRaises(NXError):self.go()
        self.assertEqual(len(self.builders),1)
    def test_error_after_output_no_retry(self):
        Path(self.target).write_bytes(b'keep')
        with self.assertRaises(NXError):self.go()
        self.assertEqual(len(self.builders),1)
        self.assertEqual(Path(self.target).read_bytes(),b'keep')
    def test_all_rejected(self):
        self.success=-1
        with self.assertRaises(n._TemplateUnavailable):self.go()
        self.assertEqual(len(self.builders),4)
    def child(self,cmd,cwd,env,**kw):
        d=Path(cwd)
        self.assertNotIn('NX_IDEALIZE_JOB',env)
        cfg=dict(line.split('=',1) for line in (d/'job.ini').read_text(encoding='utf-8-sig').splitlines())
        self.assertEqual(cfg['WorkPart'],self.ip.FullPath);self.assertEqual(cfg['Output'],self.target)
        self.assertEqual(cfg['NxInstallRoot'],str(self.base))
        self.assertIn('fem.FinalizeCreation(opt)',Path(cmd[1]).read_text(encoding='utf-8-sig'))
        if self.success:
            Path(self.target).write_bytes(b'FEM test only')
            (d/'complete.txt').write_text(cfg['Nonce'])
        else:
            (d/'failure.txt').write_text('NX 3815003')
        return NS(returncode=0)
    def fallback(self):
        with patch.object(n,'_panel_runner',return_value=str(self.base/'NXBIN'/'run_journal.exe')),patch('subprocess.run',side_effect=self.child):
            return n._panel_thermal_create(self.session,self.slot,self.ip,self.report)
    def test_panel_reopen(self):
        self.assertIs(self.fallback(),self.fem)
        self.assertIs(self.slot.doc,self.fem)
        self.assertEqual(Path(self.ip.FullPath).read_bytes(),b'keep')
    def test_panel_failure_not_accepted(self):
        self.success=0
        with self.assertRaisesRegex(n._TemplateUnavailable,'3815003'):self.fallback()
        self.assertIsNone(self.slot.doc)
    def test_panel_not_overwrite(self):
        Path(self.target).write_bytes(b'keep')
        with self.assertRaises(RuntimeError):self.fallback()
        self.assertEqual(Path(self.target).read_bytes(),b'keep')

class Tree533(unittest.TestCase):
    def test_filter_invalid_placement(self):
        a=NS(Tag=2,Parent=NS(Tag=3));b=NS(Tag=4,Parent=NS(Tag=3))
        root=NS(Tag=3)
        root.GetChildren=lambda:[root,a,a,b,NS(Tag=5,Parent=NS(Tag=9))]
        self.assertEqual(n._assembly_children(NS(),NS(ComponentAssembly=NS(RootComponent=root))),[a,b])
    def test_uf_fallback_names(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'A_ASSY.prt';src.write_bytes(b'x')
            report=n.ModuleLog(str(Path(d)/'job.json'),str(src))
            report.desktop_scan=True;report.scan_names={}
            api=NS(CycleInstOfPart=lambda part,tag:1 if tag==0 else 0,AskPartNameOfChild=lambda tag:'BOX.prt')
            report.uf=NS(Assem=api)
            master=NS(Tag=5,FullPath=str(src))
            n._snapshot_members(master,report)
            self.assertIn('BOX.prt',Path(report.path+'.parts.json').read_text())
