"""Run the actual Longeron EXE and ASSY controller under Mono with a simulated NX process.

The temporary PRT/FEM files are test data only. No licensed NX API is run here.
The optional --ui <PreviewUI.exe> <screenshots> smoke test needs Xvfb.
"""
from pathlib import Path as P
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile

if os.name != 'posix' or not __debug__:
    sys.exit("Run in Linux with Python assertions enabled and Mono installed.")
root = P(__file__).resolve().parents[2]
default = (root/'dist' if (root/'dist').is_dir() else root)/'Longeron_2.3.exe'
exe = P(os.getenv('LONGERON_TEST_EXE',default)).resolve()
temp = tempfile.TemporaryDirectory(prefix='longeron-assembly-')
base = P(temp.name)
nx = base/'NXBIN'/'run_journal.exe'
nx.parent.mkdir()
nx.write_bytes(('#!' + sys.executable + '\n').encode() + P(__file__).with_name('mocknx.py').read_bytes().split(b'\n',1)[1])
nx.chmod(0o700)
for angle in (90,120):
    dest = base/str(angle)
    subprocess.run(['mono', str(exe), '--demo', str(angle), '--out', str(dest)],
                   check=True, stdout=subprocess.PIPE, timeout=90)
    shutil.copyfile(next(dest.glob('Longeron_*/source.poly')), base/(str(angle)+'.poly'))


def xyz(p):
    return ' '.join(str(v) for v in p)


vertices = [[x,y,z] for z in (0,3) for y in (0,40) for x in (0,360)]
with (base/'strip.poly').open('w') as f:
    f.write('B|strip\n')
    for face in [[0,1,3,2],[4,5,7,6],[0,1,5,4],[2,3,7,6],[0,4,6,2],[1,5,7,3]]:
        f.write('F|test\n')
        for a,b in zip(face,face[1:]+face[:1]):
            f.write('E|'+xyz(vertices[a])+'|'+xyz(vertices[b])+'\n')

files = ['lframe_ASSY.prt','중간.prt','품번,A.prt','middle.prt','washer.prt','strip.prt',
         'rib.prt','Longeron-B.prt','other/Longeron-B.prt','part.step']
selected = {'품번,A_i','Longeron-B_i','strip_i'}


def fixture(folder):
    d = folder/'입력 자료'
    (d/'other').mkdir(parents=True)
    for name in files:
        (d/name).write_text('original '+name)
    return d


def environment(case, reference, trace):
    return dict(os.environ, TEST_CASE=case, TEST_DATA=str(base), TEST_REFERENCE=str(reference),
                TEST_LOG=str(trace), LONG_REFERENCE_DIR=str(reference/'other'),
                UGII_BASE_DIR=str(base), NX_IDEALIZE_JOB='stale-value')


def read(path):
    return path.read_text(encoding='utf-8-sig')


def invoke(case, source, options=(), rc=0, out=None):
    folder = out or source.parent
    trace = source.parent.parent/(case+'-calls.log')
    assert not trace.exists(),trace
    args = ['mono',str(exe),'--input',str(source),'--nx',str(nx)]+list(options)
    if out is not None:
        args.extend(['--out',str(out)])
    old = set(folder.glob('Longeron_*'))
    env = environment(case,source.parent,trace)
    proc = subprocess.run(args,env=env,cwd=base,text=True,capture_output=True,timeout=90)
    new = set(folder.glob('Longeron_*'))-old
    dest = next(iter(new),None)
    calls = [json.loads(line) for line in read(trace).splitlines()] if trace.exists() else []
    modes = [call['mode'] for call in calls]
    try:
        assert proc.returncode==rc,(case,proc.returncode,rc)
        if rc==1:
            assert not calls and not new, (calls,new)
            return None,[]
        assert len(new)==1,new
        settings=json.loads(read(dest/'settings.json'))
        assert P(settings['ReferenceDir'])==source.parent, settings
        assert P(settings['Output']).resolve()==folder
        assert not (dest/'pairs').exists()
        if 'idealizer' in modes:
            assert (dest/'NX_Assy_37.py').read_bytes()==(root/'source'/'NX_Assy_37.py').read_bytes()
            assert json.loads(read(dest/'job.json'))['reference_dir']==str(source.parent)
        else:
            assert not (dest/'job.json').exists() and not (dest/'idealizer').exists()
        for call in calls:
            work=P(call['work'])
            if call['mode']=='pair':
                assert P(call['source']).parent in (source.parent,folder)
                assert P(call['tmp']).parent==work
        # An assertion failure in the mock must not masquerade as a requested NX error.
        for logfile in dest.rglob('nx_runner.log'):
            assert 'Traceback (most recent call last)' not in read(logfile), read(logfile)[-2000:]
        return dest,modes
    except Exception:
        print('FAILED',case,source,modes,proc.stdout[-1800:],proc.stderr[:700],flush=True)
        if dest:
            for name in ('assembly.csv','failure.log','nx_runner.log'):
                if (dest/name).exists():print(read(dest/name)[:1800])
            for p in (dest/'work').glob('*/failure.log'):print(read(p)[:850])
        raise


def rows(dest):
    assert (dest/'report.html').is_file()
    with (dest/'assembly.csv').open(encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def outputs(folder):
    cad={p.stem for p in folder.glob('*_i.prt')}
    fem={p.stem for p in folder.glob('*.fem')}
    return cad,fem


def preserved(d):
    for name in files:
        assert (d/name).read_text()=='original '+name, name


def check_split(path):
    obj=json.loads(read(path))
    assert obj['type']=='split-prt'
    lines=obj['map'].splitlines()
    assert len(lines)==obj['sheet_faces'] and len(lines)>0
    if path.name.startswith(('품번','Longeron-B')):
        assert len(lines)>3
        assert {'F1','F2','R1'} <= {s.split('|')[0] for s in lines}
    return obj


# Legacy cases run the explicit two-stage batch. CAD that was published and
# passed verification must survive FEM failure so it can be retried independently.
batch = {
    # expected PRT count, expected FEM count, process exit
    'normal':(3,3,0),'same':(4,4,0),'missing':(3,3,2),'partial':(2,2,2),
    'error':(2,2,2),'scan_error':(2,2,2),'badvol':(2,2,2),'modified':(2,2,2),
    'nofem':(3,2,2),'novalidation':(3,2,2),'failure':(3,2,2),'mismatch':(3,2,2),
    'stopped':(0,0,2),'none':(0,0,2),'strict':(3,1,2),'single':(1,1,0),
    'mid':(3,3,0),'oldref':(3,3,0),'step':(1,1,0),
}


def batch_run(case,d):
    expected_prt,expected_fem,rc=batch[case]
    source=d/('Longeron-B.prt' if case=='single' else 'part.step' if case=='step' else 'lframe_ASSY.prt')
    opts=['--batch']
    if case=='strict':opts+=['--no-mating']
    if case=='mid':opts+=['--mid']
    if case=='oldref':opts+=['--ref-dir',str(d/'other')]
    if case=='step':opts=['--prt','--fem']
    # Keep explicit --out coverage as well as the default next to the input.
    out=d.parent/'별도 결과' if case in ('oldref','same') else None
    dest,modes=invoke(case,source,opts,rc,out)
    output=out or d
    if out:assert outputs(d)==(set(),set())
    prts,fems=outputs(output)
    assert len(prts)==expected_prt and len(fems)==expected_fem and fems<=prts,(prts,fems)
    assert modes[0]=='idealizer' and modes.count('idealizer')==1
    if expected_prt:
        assert 'scan' in modes and 'publish' in modes
        assert modes.index('scan')<modes.index('publish')
    assert modes.count('pair')>=expected_fem
    for name in prts:check_split(output/(name+'.prt'))
    data=rows(dest)
    if case=='same':
        assert any(line.endswith('|'+str(d/'other')) for line in read(dest/'scan.txt').splitlines())
        settings=[json.loads(read(p)) for p in (dest/'work').glob('*/settings.json')]
        assert all(s['ReferenceDir']==str(d) for s in settings)
        assert any(s['ComponentDir']==str(d/'other') for s in settings)
    if case in ('normal','mid'):
        assert prts==selected,prts
        assert any('품번' in a['원본 PRT'] and '형상 우선' in a['선정 이유'] for a in data)
        assert any('strip' in a['원본 PRT'] and '이름 보완' in a['선정 이유'] for a in data)
        assert sum(a['판정']=='중복' for a in data)==2
        assert any(a['판정']=='순환 참조' for a in data)
        assert any('rib' in a['원본 PRT'] and '비대상' in a['판정'] for a in data)
        assert all((d/(n+'.fem')).stat().st_size for n in prts)
    if case=='failure':
        saved=d/'품번,A_i.prt'
        before=saved.read_bytes()
        _,calls=invoke('retry-published',saved,['--fem-only'])
        assert calls==['scan','pair'] and saved.read_bytes()==before
        assert outputs(d)==(selected,selected)


def stage_run(case,d):
    source=d/'lframe_ASSY.prt'
    if case in ('cleaned','legacy'):
        opts=['--prt','--fem']
        if case=='cleaned':opts+=['--cleaned']
        else:
            script=d.parent/'legacy.vb'
            script.write_text("' simulated")
            opts+=['--cleanup',str(script)]
        dest,modes=invoke(case,d/'Longeron-B.prt',opts)
        assert modes==([] if case=='cleaned' else ['cleanup'])+['extract','steps','fem'],modes
        assert (dest/'fem.ok').is_file()
    elif case in ('preview','only'):
        dest,modes=invoke(case,source,['--preview' if case=='preview' else '--cleanup-only'])
        assert modes==['idealizer'] and not (dest/'scan.txt').exists()
        assert outputs(d)==(set(),set())
    elif case in ('publish_error','no_prt','empty_prt','no_ack'):
        dest,modes=invoke(case,d/'Longeron-B.prt',['--idealize'],2)
        assert modes==['idealizer','scan','publish'],modes
        assert outputs(d)==(set(),set())
    elif case in ('bad_input','wrong_stage','batch_on_ip'):
        source=d/'Longeron-B.prt'
        args=['--fem-only']
        if case!='bad_input':
            source=d/'Longeron-B_i.prt'
            source.write_text('mock:120')
            args=[] if case=='wrong_stage' else ['--batch']
        before=source.read_bytes()
        invoke(case,source,args,1)
        assert source.read_bytes()==before and not list(d.glob('*.fem'))
    elif case=='separate':
        dest,modes=invoke(case,source)
        assert modes==['idealizer','scan']+['publish']*3,modes
        assert outputs(d)==(selected,set())
        assert not list(dest.rglob('nx_mesh.txt')) and not list(dest.rglob('*.bdf'))
        assert not list(dest.rglob('mating.txt'))
        for name in selected:check_split(d/(name+'.prt'))
        # No access to any old intermediate files after moving just the PRT.
        relocated=base/case/'다른 경로'
        relocated.mkdir()
        part=relocated/'품번,A_i.prt'
        shutil.copyfile(d/part.name,part)
        before=part.read_bytes()
        steps,calls=invoke('reopened',part,['--fem-only','--size','8'])
        assert calls==['scan','pair'],calls
        assert not list(steps.rglob('*.step'))
        assert part.read_bytes()==before
        assert (relocated/'품번,A_i.fem').stat().st_size>0
        assert outputs(d)==(selected,set())
        assert len(rows(steps))==1
    elif case=='prior_results':
        part=d/'Longeron-B_i.prt'
        fem=d/'Longeron-B_i.fem'
        part.write_bytes(b'previous PRT')
        fem.write_bytes(b'previous FEM')
        _,modes=invoke(case,d/'Longeron-B.prt',['--idealize-only'])
        assert modes==['idealizer','scan','publish']
        fresh=d/'Longeron-B_2_i.prt'
        check_split(fresh)
        first=fresh.with_suffix('.fem')
        first.write_bytes(b'other FEM')
        _,modes=invoke('fem-collision',fresh,['--fem'])
        assert modes==['scan','pair']
        assert part.read_bytes()==b'previous PRT' and fem.read_bytes()==b'previous FEM'
        assert first.read_bytes()==b'other FEM' and (d/'Longeron-B_2_i_2.fem').stat().st_size>0
    elif case=='legacy_ip':
        part=d/'Longeron-B_i.prt'
        part.write_text('mock:120')
        _,modes=invoke(case,part,['--fem-only'])
        assert modes==['scan','pair'] and read(part)=='mock:120' and part.with_suffix('.fem').stat().st_size>0
    elif case=='fem_retry':
        _,modes=invoke('prepare-retry',d/'Longeron-B.prt',['--idealize-only'])
        assert modes==['idealizer','scan','publish']
        part=d/'Longeron-B_i.prt'
        original=part.read_bytes()
        for issue in ('bad_map','bad_corner','missing_map','empty_map','wrong_link','empty_fem','unmated'):
            opts=['--fem-only']+(['--no-mating'] if issue=='unmated' else [])
            _,modes=invoke(issue,part,opts,2)
            assert modes==(['scan','pair'] if issue in ('wrong_link','empty_fem') else ['scan']), (issue,modes)
            assert part.read_bytes()==original and not list(d.glob('*.fem')),issue
        _,modes=invoke('retry-after-validation',part,['--fem-only'])
        assert modes==['scan','pair'] and part.read_bytes()==original
        assert outputs(d)==({'Longeron-B_i'},{'Longeron-B_i'})
    else:raise ValueError(case)


stages=['preview','only','cleaned','legacy','publish_error','no_prt','empty_prt','no_ack',
        'bad_input','wrong_stage','batch_on_ip','separate','prior_results','legacy_ip','fem_retry']
if sys.argv[1:2]==['--ui']:
    target=P(sys.argv[2]).resolve()
    dest=P(sys.argv[3]).resolve()
    dest.mkdir(parents=True,exist_ok=True)
    d=fixture(base)
    env=environment('ui',d,base/'ui-calls.log')
    env['PREVIEW_SAMPLE']=str(root/'checks/preview')
    subprocess.run(['xvfb-run','-a','-s','-screen 0 1450x960x24','mono',str(target),str(exe),str(dest)],
                   env=env,cwd=base,check=True,timeout=90)
else:
    for case in (sys.argv[1:] or list(batch)+stages):
        if case not in batch and case not in stages:raise ValueError(case)
        d=fixture(base/case)
        if case in batch:batch_run(case,d)
        else:stage_run(case,d)
        preserved(d)
        print('PASS',case,flush=True)
