"""Run both installed AFM VB journals in independent processes against an NXOpen test double."""
import os,subprocess as sp, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
SRC=HERE.parents[1]/'source'
def command(args):
    r=sp.run([str(x) for x in args],stdout=sp.PIPE,stderr=sp.STDOUT,timeout=120,text=True)
    if r.returncode:raise RuntimeError(r.stdout[-3300:])
    return r.stdout
def run():
    with tempfile.TemporaryDirectory(prefix='panelafm-') as tmp:
        work=Path(tmp).resolve()
        job=work/'NX'
        job.mkdir()
        output=work/'SCP_ASSY_i'
        output.mkdir()
        master=output/'SCP_ASSY.prt'
        afm=output/(master.stem+'_i.afm')
        stage=job/afm.name
        for name in (master.name,'A.prt','A_i.prt','A_i.fem','배열 deck.prt','배열 deck_i.prt','배열 deck_i_thermal.fem','sub.prt'):
            (output/name).write_text('input')
        rows='A.prt\tA_i.fem\t2\n배열 deck.prt\t배열 deck_i_thermal.fem\t1\n'
        (job/'assembly.tsv').write_text(rows,encoding='utf-8-sig')
        (job/'missing.txt').write_text('INSERT.prt\n')
        mock=work/'AssemblyShim.exe'
        compiler=os.environ['PANEL_VBC']
        refs=Path(os.environ['PANEL_NET48_REF'])
        command(['mcs','-langversion:5','-noconfig','-nostdlib',
             *['-r:'+str(refs/(n+'.dll')) for n in ('mscorlib','System','System.Core')],
             '-out:'+str(mock),HERE/'AssemblyShim.cs'])
        exe=os.environ.get("PANEL_VB_EXE")
        if exe:
            extract=work/'Install.cs'
            extract.write_text('''using System.IO;using System.Reflection;
class Extract {static void Main(string[] args){
var a=Assembly.Load(File.ReadAllBytes(args[0]));
var install=a.GetType("PanelCore.Flow").GetMethod("InstallJournal");
foreach(var action in new[]{"afm","afmcheck"}) install.Invoke(null,new object[]{args[1],action,true});}}''')
            command(['mcs',extract])
            command(['mono',extract.with_suffix('.exe'),exe,job])
        for act in ('afm','afmcheck'):
            file=job/('panel_'+act+'.vb')
            path=work/(act+'.dll')
            raw=(SRC/'PanelAssembly.vb').read_text(encoding='utf-8-sig').replace('__ACTION__',act).replace('__PANEL_RUN_DIRECTORY__',str(job))
            if exe:assert raw==file.read_text(encoding='utf-8-sig')
            else:file.write_text(raw,encoding='utf-8-sig')
            command([compiler,'-r:'+str(mock),'-out:'+str(path),file])
            print('PASS VB compile',act,flush=True)
            verify=act=='afmcheck'
            src=afm if verify else master
            dst='' if verify else stage
            (job/(act+'.ini')).write_text(f'Source={src}\nOutput={dst}\nAssemblyMaster={master}\nReferenceDir={output}\n',encoding='utf-8-sig')
            error,ok,mapped=[job/(act+'.'+key) for key in ('error','ok','mapped')]
            modes=['verify','lost','reverse','master','swapped','analysis','corrupt'] if verify else ['badcad','inch','solver','analysis','map','update','unsaved','count','ok']
            for mode in modes:
                if not verify:stage.unlink(missing_ok=True)
                for p in (error,ok,mapped):p.unlink(missing_ok=True)
                (job/'assembly.tsv').write_text(rows.replace('fem\t2','fem\t3') if mode=='count' else rows,encoding='utf-8-sig')
                try:counts=command(['mono',mock,path,master,mode])
                except Exception as ex:
                    if error.exists():print(error.read_text(encoding='utf-8-sig'))
                    raise
                if mode in ('ok','verify'):
                    assert ok.exists() and not error.exists() and mapped.read_text(encoding='utf-8-sig')==rows
                    if not verify:stage.rename(afm);saved=afm.read_bytes()
                else:
                    assert error.exists() and not ok.exists() and not mapped.exists(),mode
                    if mode=='map':assert 'NX 906' in error.read_text(encoding='utf-8-sig')
                if verify:assert saved==afm.read_bytes()
                print('PASS',act,mode,counts.strip(),flush=True)
        assert all(p.read_text()=='input' for p in output.iterdir() if p!=afm)
        print("PASS preserved CAD and FEM, Unicode paths, 2 FEMs and 3 mapped placements, missing INSERT")
if __name__=='__main__':run()
