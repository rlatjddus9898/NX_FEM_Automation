"""Offline verification. No licensed NX objects or actual PRT edits are used."""
import hashlib, os, ast, importlib.util, math, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
sys.dont_write_bytecode=True
source=Path(__file__).resolve().parents[2]/'source'/'NX_Assy_37.py'
def journal(path):
    module=importlib.util.module_from_spec(importlib.util.spec_from_file_location("assy",path))
    module.__spec__.loader.exec_module(module)
    return module
j=journal(source)
class Offline(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d=Path(self.temp.name)
        self.model=self.d/'긴 부품.prt'
        self.model.write_bytes(b'source')
        self.base=dict(input=str(self.model))
    def test_syntax(self):
        ast.parse(source.read_text(encoding='utf8'),feature_version=(3,8))
    def test_exclusion(self):
        words=j.exclusion_list(j.DEFAULT_EXCLUDE)
        for name in ['m3x8.prt','abc washer.prt','인서트.prt']:
            self.assertTrue(j.excluded_name(name,words))
        for name in ['M30.prt','m3.5.prt','washer/wing.prt']:
            self.assertFalse(j.excluded_name(name,words))
    def test_cancel(self):
        p=str(self.d/'job')
        m=j.RunMonitor(p,[str(self.model)])
        m.update('원본 검사',force=True)
        self.assertTrue(Path(p+'.progress.json').exists())
        Path(p+'.stop').touch()
        with self.assertRaises(j.StopRequested):m.update('stop',force=True)
    def test_original_preserved(self):
        out=self.d/'wing_i.prt'
        stage=self.d/'stage.prt'
        stage.write_bytes(b'out')
        j.publish_pair(str(self.model),str(stage),str(out),NS(row=lambda *args:None))
        self.assertEqual(out.read_bytes(),b'out')
        with self.assertRaises(FileExistsError):j.publish_pair(str(self.model),str(stage),str(out),NS(row=lambda *args:None))
        self.assertEqual(self.model.read_bytes(),b'source')
    def test_only_owning_solid(self):
        p=NS(Tag=1)
        p.Bodies=[NS(Tag=1,OwningPart=p),NS(Tag=2,IsOccurrence=True),NS(Tag=3,OwningPart=NS(Tag=2))]
        self.assertEqual([b.Tag for b in j.local_bodies(p)],[1])
    def stock(self):
        def face(t,k,h,axis,r,sign,span,edges,b=None):
            return j.Surface(t,1,k,(0.,0.,h),axis,(-10,-10,0,10,10,6),r,sign,span,edges,b)
        z=(0,0,1)
        return [face(1,j.CYL,0,z,3,-1,j.TAU,[1,2]),face(2,j.PLANE,0,z,0,1,None,[1,3]),
                face(3,j.PLANE,6,z,0,1,None,[2,4]),face(4,j.PLANE,0,(1,0,0),0,1,None,[3,4]),
                face(5,j.CYL,0,z,2,1,math.pi/2,[5],2)]
    def kinds(self,rows,d=6,r=2):
        return [(c.kind,c.tags,c.eligible) for c in j.plan(rows,d,r,.6)]
    def test_hole_and_blend(self):
        self.assertEqual(self.kinds(self.stock()),[('HOLE',(1,),True),('BLEND',(5,),True)])
        self.assertEqual(self.kinds(self.stock(),5.9,1.9),[('HOLE',(1,),False),('BLEND',(5,),False)])
        self.assertFalse(any(e for k,t,e in self.kinds(self.stock(),0,0)))
    def test_external_cylinder(self):
        rows=self.stock()
        rows[0]=rows[0]._replace(sign=1)
        self.assertFalse(any(k=='HOLE' for k,t,e in self.kinds(rows)))
    def test_open_slot(self):
        rows=self.stock()
        rows[0]=rows[0]._replace(span=math.pi)
        self.assertFalse(any(k=='HOLE' for k,t,e in self.kinds(rows)))
    def test_job_37(self):
        job=j.load_job(self.base)
        self.assertEqual((job['hole_mm'],job['blend_mm'],job['engraving_mm'],job['step_mm']),(25,25,.6,0))
        self.assertTrue(job['promote'])
        with self.assertRaises(ValueError):j.load_job(dict(self.base,hole_mm=-1))
        with self.assertRaises(ValueError):j.load_job(dict(self.base,workers=0))
    def test_byte_identity(self):
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), '48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03')
        root = source.parents[1]
        default = root/'dist'/'Longeron.exe' if (root/'dist'/'Longeron.exe').is_file() else root/'Longeron.exe'
        self.assertIn(source.read_bytes(), Path(os.getenv('LONGERON_TEST_EXE', default)).read_bytes())
    def test_input_folder_first_and_restoration(self):
        class Options:
            ComponentLoadMethod='original'
            AllowSubstitution=True
            directories=(['library',str(self.d)], [False,True])
            def GetSearchDirectories(self):
                return self.directories
            def SetSearchDirectories(self,dirs,flags):
                self.directories=(dirs,flags)
        options=Options()
        session=NS(Parts=NS(LoadOptions=options))
        nx=NS(LoadOptions=NS(LoadMethod=NS(SearchDirectories='search',AsSaved='saved')))
        def check_load(*args):
            self.assertEqual(options.ComponentLoadMethod,'search')
            self.assertEqual(options.directories,([str(self.d),'library'],[True,False]))
            self.assertFalse(options.AllowSubstitution)
            return 'opened'
        job=j.load_job(dict(self.base,reference_dir=str(self.model.parent)))
        with patch.object(j,'NXOpen',nx,create=True), patch.object(j,'pulse'), patch.object(j,'open_once',check_load):
            self.assertEqual(j.open_saved_result(session,str(self.d/'result.prt'),job,NS(row=lambda *args:None)),'opened')
        self.assertEqual(options.ComponentLoadMethod,'original')
        self.assertEqual(options.directories,(['library',str(self.d)],[False,True]))
        self.assertTrue(options.AllowSubstitution)
if __name__=='__main__':unittest.main(verbosity=2)
