"""Exercise Main from the release FEM and verify journals using a synthetic NX API.
Omit only the unrelated CAD methods which would need a geometry kernel.
"""
from pathlib import Path
import os, tempfile, re, subprocess
from test_vb_journals import extract, read
from nx_fem_test import sweep_grid
HERE=Path(__file__).resolve().parent
def replace_class(src,name,add):
    start='public class '+name+'\n    {'
    assert src.count(start)==1,name
    return src.replace(start,start+'\n'+add)
def main(root):
    job=root/'입력 위치 [1.2]'
    job.mkdir()
    extract(Path(os.environ['PANEL_VB_EXE']).resolve(),root,job)
    mock=read(HERE/'NxFemShim.cs')
    # Simulate the former UI's restrictive read handle, held from a
    # successful CommitMesh until journal exit. Only the mock API is changed.
    mock=replace_class(mock,'Mesh3dHexBuilder','''
        static System.IO.FileStream heldStage;
        public static void HoldProgress(string action) {
            string file=System.Environment.GetEnvironmentVariable("SIM_LOCK_PANEL_STAGE");
            if(heldStage==null && file!=null && file.EndsWith(action+".stage")) {
                heldStage=System.IO.File.OpenRead(file);
                System.IO.File.WriteAllText(file+".held",action);
            }
        }''')
    assert mock.count('return meshes.ToArray();')==1
    mock=mock.replace('return meshes.ToArray();','HoldProgress("fem"); return meshes.ToArray();')
    mock=replace_class(mock,'Session','''
        public static Session GetSession(){
            NXOpen.CAE.Mesh3dHexBuilder.HoldProgress("verify");
            TestFem.Fault=Environment.GetEnvironmentVariable("NX_TEST_ENTRY")??"";
            if(TestFem.Fault=="signature")throw new NXException("Invalid signature found");
            return new Session();
        }''')
    mock=replace_class(mock,'UFSession','public static UFSession GetUFSession(){return new UFSession();}')
    mock=replace_class(mock,'PartCollection','public LoadOptions LoadOptions=new LoadOptions();')
    mock+="""
namespace NXOpen {
    public class LoadOptions {
        public bool AllowSubstitution, AbortOnFailure;
        public enum LoadOption {FullyLoad}
        public enum LoadMethod {AsSaved, SearchDirectories}
        public LoadOption PartLoadOption;
        public LoadMethod ComponentLoadMethod;
        public void GetSearchDirectories(out string[] p,out bool[] d){p=null;d=null;}
        public void SetSearchDirectories(string[] p,bool[] d){}
    }
}
"""
    (root/'Api.cs').write_text(mock)
    refs=Path(os.environ['PANEL_NET48_REF'])
    src=job/'선택한 패널_i.prt'
    src.write_text('I_PRT')
    home=job/'Program Files/Siemens/NX2007'
    template=home/'SIMULATION/templates/femspacesysthermalmetric.fem'
    template.parent.mkdir(parents=True)
    template.write_text('template')
    dst=job/'stage.fem'
    for action in ['fem','verify']:
        s=read(job/('panel_'+action+'.cs'))
        def section(a,b):return s[s.index(a):s.index(b,s.index(a))]
        journal=(s[:s.index('    static Body BodyOf(')]+
            section('    static void Save(', '    static double Area(')+
            section('    static void StopIfRequested()', '    static bool Crosses(')+
            s[s.index('    static int[] Integers('):])
        journal=re.sub(r'(?m)^using NXOpen\.(?:Assemblies|Features);', '', journal)
        temp=root/(action+'.cs')
        exe=root/(action+'.exe')
        temp.write_text(journal)
        subprocess.run(['mcs','-langversion:5','-noconfig','-nostdlib',
              '-r:'+str(refs/'mscorlib.dll'),'-r:'+str(refs/'System.dll'),
              '-out:'+str(exe),str(temp),str(root/'Api.cs')],check=True)
        cfg=dict(Action=action,WorkPart=src,MasterPath=job/'SIDE_CLOSURE PANEL.PRT',
                 Source=src if action=='fem' else dst,Output=dst if action=='fem' else '',
                 LoadStrategy='Direct',NativeSweep=True,Mating=True,MeshOnly=True,
                 NxInstallRoot=home,Analysis='Thermal',Solver='NX SPACE SYSTEMS THERMAL',
                 SweepAuto=True,SweepMin=0,SweepSize=0)
        (job/(action+'.ini')).write_text(''.join(f'{k}={v}\r\n' for k,v in cfg.items()),encoding='utf-8-sig')
        error=job/(action+'.error')
        ok=job/(action+'.ok')
        if action=='fem':
            subprocess.run(['mono',str(exe)],env=dict(os.environ,NX_TEST_ENTRY='signature'),cwd=job,check=True)
            assert 'Session.GetSession' in read(error) and 'Invalid signature found' in read(error)
            assert not ok.exists() and not dst.exists() and not (job/'sweep-attempts.csv').exists()
            print('PASS simulated signature error at Session.GetSession before template and mesh')
            error.unlink()
        else:
            before=dst.read_bytes()
        progress=job/(action+'.stage')
        subprocess.run(['mono',str(exe)],env=dict(os.environ,NX_TEST_ENTRY='refine',SIM_LOCK_PANEL_STAGE=str(progress)),cwd=job,check=True)
        assert read(job/(action+'.stage.held'))==action
        assert not error.exists(), read(error)
        assert read(ok)=='OK' and dst.is_file() and read(src)=='I_PRT'
        print('PASS locked '+action+'.stage during '+('HEXA8 quality' if action=='fem' else 'FEM reopen'))
        if action=='verify':
            assert dst.read_bytes()==before and 'CommitMesh' in read(job/'sweep-verified.txt')
            print('PASS separate verify.Main with unchanged mock FEM')
        else:
            result=read(job/'sweep-result.txt').split('|')
            assert int(result[1])==3 and float(result[0])==12
            sweep_grid(job,3,float(result[0]))
            print('PASS extracted fem.Main, all 3 bodies, size',result[0], 'mm')
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='release-entry-') as work:main(Path(work).resolve())
