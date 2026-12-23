"""Check the real installed journals and run VB Main using an NXOpen test double.

This uses a .NET compiler and mock objects only. There is no NX runtime or solver.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PANEL = HERE.parents[1]
ACTIONS = ('fem', 'verify', 'coat', 'coatcheck', 'nullcoat')
# Two HEXA8s use consecutive labels 1..8 and 5..12. Omit both sides of 5,6,7,8.
PLAN = ('1,2,3,4', '9,10,11,12', '1,2,5,6', '2,3,6,7', '3,4,7,8', '1,4,5,8',
        '5,6,9,10', '6,7,10,11', '7,8,11,12', '5,8,9,12')
PROOF = 'type\tfaces\tmeshes\tcollectors\n2D Null Shell\t10\t1\t1'


def read(path):
    return path.read_text(encoding='utf-8-sig')


def run(command):
    p = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, timeout=90)
    if p.returncode:
        raise RuntimeError(str(command[:2])+'\n'+p.stdout[:3800])
    return p.stdout


def extract(exe, work, job):
    # Reflection is confined to the test harness. Deployed NX journals must not
    # need an extra helper assembly or dynamic compilation inside run_journal.
    source = work/'Extract.cs'
    source.write_text('''using System;
using System.IO;
using System.Reflection;
class Extract {
    public static void Main(string[] args) {
        var host=Assembly.Load(File.ReadAllBytes(args[0]));
        var install=host.GetType("PanelCore.Flow",true).GetMethod("InstallJournal");
        for(int i=2;i<args.Length;i++)
            Console.WriteLine(install.Invoke(null,new object[]{args[1],args[i],true}));
    }
}''', encoding='utf-8')
    run(['mcs', str(source)])
    reports = run(['mono',str(source.with_suffix('.exe')),str(exe),str(job),*ACTIONS])
    paths = [job/('panel_'+act+('.vb' if act=='nullcoat' else '.cs')) for act in ACTIONS]
    assert reports.splitlines() == list(map(str,paths)), reports
    assert set(job.iterdir()) == set(paths), list(job.iterdir())
    for action, path in zip(ACTIONS,paths):
        journal = read(path)
        for marker in ('_nx.cs','__PANEL_RUN_DIRECTORY__','__ACTION__',
                       'CodeDomProvider','CSharpCodeProvider','CompileAssemblyFrom',
                       'BuildAdapter(', 'RunVB(', 'RunWorkflow(', 'Assembly.Load'):
            assert marker.casefold() not in journal.casefold(), (action, marker)
        assert str(job) in journal
        if action=='nullcoat':
            raw = read(PANEL/'source'/'PanelNullShell.vb')
            assert journal == raw.replace('__PANEL_RUN_DIRECTORY__', str(job))
            assert journal.count('Public Sub Main(')==1 and 'Option Strict On' in journal
        else:
            assert 'public static void Main(' in journal and '#define PANEL_FEM' in journal
            assert ('#define PANEL_LAYERS' in journal) == action.startswith('coat')
            if action.startswith('coat'):
                assert '#define PANEL_NATIVE' in journal and 'null-plan.tsv' in journal
            assert re.search(r'\b'+action+r'\.ini\b', journal)
        print('PASS installed', path.name, flush=True)


def exercise(work, job):
    refs = Path(os.environ['PANEL_NET48_REF']).resolve()
    compiler = os.environ.get('PANEL_VBC', str(PANEL.parent/'compiler'/'compilevb'))
    mock, dll = work/'NullFixture.exe', work/'NullJob.dll'
    run(['mcs','-langversion:5','-noconfig','-nostdlib',
         *['-r:'+str(refs/(name+'.dll')) for name in ('mscorlib','System','System.Core')],
         '-out:'+str(mock),str(HERE/'NullJournalShim.cs')])
    run([compiler,'-r:'+str(mock),'-out:'+str(dll),str(job/'panel_nullcoat.vb')])
    error, ok, proof = job/'nullcoat.error',job/'nullcoat.ok',job/'null-shell-updated.tsv'
    for mode in ('priorconvert','auto','opaque','legacy','badface','wrongname','prior','priorok','readback','priorpartial','priorthin','prioroff','priorshared','absent','ok','shared','dup','owner','missing','exists','reuse','spare',
                 'ignored','detached','lost','update','nxerror','unsaved',
                 'path','badplan','empty','outside','wrongpart','nosource'):
        # Stale receipts and errors must not determine the new result.
        for stale in (ok,error,proof):
            stale.write_text('STALE',encoding='utf-8')
        fem = (work if mode=='outside' else job)/'선택 패널_I.prt.fem'
        fem.write_bytes(b'fixture')
        (job/'nullcoat.input').write_text(str(fem)+'\r\n', encoding='utf-8-sig')
        plan = PLAN + (PLAN[0],) if mode=='badplan' else () if mode=='empty' else PLAN
        (job/'null-plan.tsv').write_text(''.join(key+'\r\n' for key in plan), encoding='utf-8')
        model=work/'패널 [1.2]=test_i.prt'
        model.write_text("CAD")
        cfg=dict(WorkPart=model,ReferenceDir=model.parent,OriginalDir=job,Source='bad.fem' if mode=='nosource' else fem)
        if mode.startswith('prior') or mode in ('readback','absent','ok'): cfg['NullOnly']='True'
        if mode in ('readback','absent'): cfg['NullReadback']='True'
        (job/'nullcoat.ini').write_text(''.join(f'{key}={val}\r\n' for key,val in cfg.items()),encoding='utf-8-sig')
        transcript = run(['mono',str(mock),str(dll),str(job),mode,str(fem),str(model)])
        assert 'PASS native VB '+mode in transcript, transcript
        detail=read(error) if error.exists() else ''
        if mode=='readback':
            assert not error.exists() and read(ok)=='OK' and read(job/'null-shell-readback.tsv')==PROOF,detail
            rows=read(job/'null-quads.csv').splitlines()
            assert len(rows)==10 and {','.join(map(str,sorted(map(int,x.split(',')[1:])))) for x in rows}==set(PLAN)
        elif mode in ('ok','shared','prior','priorok','priorconvert','auto','opaque','legacy'):
            assert not error.exists() and read(ok)=='OK' and read(proof)==PROOF, (mode,detail)
        else:
            assert not ok.exists() and not proof.exists() and detail and detail!='STALE', (mode,detail)
            if mode=='badface':assert 'QUAD4' in detail,detail
            if mode=='wrongname':assert 'NX 목록' in detail,detail
            if mode=='nxerror':
                assert 'NX 3520035' in detail, detail
        if mode=='ok': print('PASS locked nullcoat.stage during VB Surface Coat')
        print('PASS native VB',mode,flush=True)


if __name__=='__main__':
    exe=Path(os.environ.get('PANEL_VB_EXE',str(PANEL/'dist'/'Panel_0.99.4.exe'))).resolve()
    with tempfile.TemporaryDirectory(prefix='native-vb-') as folder:
        root=Path(folder).resolve()
        job=root/'작업 폴더'
        job.mkdir()
        extract(exe,root,job)
        exercise(root,job)
