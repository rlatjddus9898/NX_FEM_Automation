"""Run the actual Longeron EXE and ASSY controller under Mono with a simulated NX process.

The temporary PRT/FEM files are test data only. No licensed NX API is run here.
The optional --ui <PreviewUI.exe> <screenshots> smoke test needs Xvfb.
Independent CLI cases run up to three at once. Set LONGERON_TEST_WORKERS=1 for serial runs.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path as P
import csv
from html import unescape
import re
from urllib.parse import unquote
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

if os.name != 'posix' or not __debug__:
    sys.exit("Run in Linux with Python assertions enabled and Mono installed.")
root = P(__file__).resolve().parents[2]
default = (root/'dist' if (root/'dist').is_dir() else root)/'Longeron_2.9.exe'
exe = P(os.getenv('LONGERON_TEST_EXE',default)).resolve()
temp = tempfile.TemporaryDirectory(prefix='longeron-assembly-')
base = P(temp.name)
nx = base/'NXBIN'/'run_journal.exe'
nx.parent.mkdir()
nx.write_bytes(('#!' + sys.executable + '\n').encode() + P(__file__).with_name('mocknx.py').read_bytes().split(b'\n',1)[1])
nx.chmod(0o700)
for angle in (90,120):
    dest = base/str(angle)
    subprocess.run(['mono', str(exe), '--demo', str(angle), '--stage', '0', '--out', str(dest)],
                   check=True, stdout=subprocess.PIPE, timeout=90)
    shutil.copyfile(next(dest.glob('Longeron_*/source.poly')), base/(str(angle)+'.poly'))


def xyz(p):
    return ' '.join(str(v) for v in p)


def box(f,name,xs,ys,zs):
    vertices = [[x,y,z] for z in zs for y in ys for x in xs]
    f.write('B|'+name+'\n')
    for face in [[0,1,3,2],[4,5,7,6],[0,1,5,4],[2,3,7,6],[0,4,6,2],[1,5,7,3]]:
        f.write('F|test\n')
        for a,b in zip(face,face[1:]+face[:1]):
            f.write('E|'+xyz(vertices[a])+'|'+xyz(vertices[b])+'\n')


with (base/'strip.poly').open('w') as f:
    box(f,'strip',(0,360),(0,40),(0,3))
with (base/'boxes.poly').open('w') as f:
    # No recognized rail section. The upper body's four side planes cut the lower one.
    box(f,'bottom',(0,360),(0,40),(0,3))
    box(f,'top',(100,250),(10,30),(12,18))

files = ['lframe_ASSY.prt','중간.prt','품번,A.prt','middle.prt','washer.prt','strip.prt',
         'rib.prt','Longeron-B.prt','other/Longeron-B.prt','part.step',
         'Frame_assy.prt','top_rail_b.prt','baseframe.prt','st_longeron.prt','other/top_rail_b.prt']
selected = {'품번,A_i','Longeron-B_i','strip_i'}


def fixture(folder):
    d = folder/'입력 자료'
    (d/'other').mkdir(parents=True)
    for name in files:
        (d/name).write_text('original '+name)
    return d


def environment(case, reference, trace):
    return dict(os.environ, TEST_CASE=case, TEST_DATA=str(base), TEST_REFERENCE=str(reference),
                TEST_LOG=str(trace), PREVIEW_SAMPLE=str(root/'checks/preview'), LONG_REFERENCE_DIR=str(reference/'other'),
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
            for script in ('NX_Assy_37.py','Selection.py','BlendRecovery.py','StepPolicy.py'):
                assert (dest/script).read_bytes()==(root/'source'/script).read_bytes(),script
            job=json.loads(read(dest/'job.json'))
            assert job['reference_dir']==str(source.parent)
            # 0 means "no limit" in C# but "disabled" in the NX controller.
            disabled={'--catalog','--no-merge','--rectified-only','--preserve-lightening'}
            limit=float(options[options.index('--limit')+1]) if '--limit' in options else 0
            policy=options[options.index('--step-policy')+1] if '--step-policy' in options else 'relaxed'
            assert job['step_policy']==policy,job
            assert job['curved_outer']==('--curved-outer' in options)
            expected=0 if disabled.intersection(options) else limit or {'strict':5,'relaxed':10,'unlimited':1.e300}[policy]
            assert job['step_mm']==expected and job['step_unlimited']==(expected==1.e300),job
        else:
            assert not (dest/'job.json').exists() and not (dest/'idealizer').exists()
        for call in calls:
            work=P(call['work'])
            if call['mode'] not in ('cleanup','idealizer'):
                assert (work/'Longeron.vb').read_bytes()==(root/'source'/'Bridge.vb').read_bytes()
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


def check_sheets(path):
    obj=json.loads(read(path))
    assert obj['type']=='sheet-prt'
    lines=obj['map'].splitlines()
    assert len(lines)==obj['sheet_faces'] and len(lines)>0
    if path.name.startswith(('품번','Longeron-B')):
        assert len(lines)>3
        assert {'F1','F2','R1'} <= {s.split('|')[0] for s in lines}
    return obj


def check_solids(dest,output,expected):
    """Match each reported solid to its own simulated reopen, independent of downstream shell success."""
    reported=[r for r in rows(dest) if r['직각화 PRT']]
    assert len(reported)==len(expected),reported
    assert {P(r['원본 PRT']) for r in reported}==set(expected),reported
    paths=[]
    for r in reported:
        path=P(r['직각화 PRT'])
        assert path.parent==output and path.name.endswith('_rectified.prt') and path!=P(r['결과 PRT'])
        body=json.loads(read(path))
        work=dest/'work'/('%05d'%int(r['번호']))
        assert body['type']=='rectified-prt' and 'map' not in body
        assert body['poly']==read(work/'rectified.poly')==read(work/'rectified_expected.poly')
        assert body['poly']!=read(work/'source.poly') and (work/'rectify.ok').exists()
        with (work/'reopened_solid.csv').open(encoding='utf-8-sig') as stream:
            walls=list(csv.DictReader(stream))
        angle=90 if (work/'source.poly').read_bytes()==(base/'90.poly').read_bytes() else 120
        assert len(walls)==4 and sum(float(row['t_left_mm'])>float(row['t_right_mm']) for row in walls)==2
        for row in walls:
            assert abs(float(row['wall_angle_deg'])-90)<.001 and abs(float(row['flange_angle_deg'])-angle)<.001
            assert float(row['start_mm'])<float(row['wall_mm'])<float(row['end_mm'])
            assert abs(float(row['volume_error_mm3']))<=.001
        paths.append(path)
    assert len(set(paths))==len(paths)
    return paths


def check_planes(work,pieces):
    """Check the original faces and every reopened cell against the actual cutting planes."""
    # The length tolerance is 0.00001 mm, plus CSV rounding of unit normals.
    tolerance=1.01e-5
    original={}
    bodies=0
    for line in read(work/'source.poly').splitlines():
        if line.startswith('B|'):
            bodies+=1
            face=0
        elif line.startswith('F|'):
            face+=1
            points=original[f'original:{bodies}/{face}']=set()
        elif line.startswith('E|'):
            points.update(line.split('|')[1:])
    assert original
    planes=[]
    mapping={}
    cuts=0
    with (work/'split_planes.csv').open(encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream):
            nx,ny,nz=(float(row[k]) for k in ('nx','ny','nz'))
            px,py,pz=(float(row['plane_origin_'+axis+'_mm']) for axis in 'xyz')
            assert abs(nx*nx+ny*ny+nz*nz-1)<1e-8,row
            offset=nx*px+ny*py+nz*pz
            assert math.isfinite(offset)
            planes.append((nx,ny,nz,offset,row['reason']))
            cuts+=int(row['cuts'])
            for label in row['reason'].split('+'):
                if not label.startswith('original:'):continue
                vertices=original.pop(label)
                mapping[label]=(len(planes),int(row['cuts']))
                assert len(vertices)>=3
                for vertex in vertices:
                    x,y,z=map(float,vertex.split())
                    assert abs(nx*x+ny*y+nz*z-offset)<=tolerance,(label,vertex,row)
    assert not original,('missing original face planes',list(original))
    with (work/'original_faces.csv').open(encoding='utf-8-sig') as stream:
        records=list(csv.DictReader(stream))
    assert len(records)==len(mapping)
    for row in records:
        assert mapping.pop(row['source_face'])==(int(row['plane_id']),int(row['cuts']))
    assert len(pieces)==bodies+cuts
    # A vertex set spanning both open half-spaces means a cut was missed.
    for piece in pieces:
        ends={p for line in piece.splitlines() if line.startswith('E|') for p in line.split('|')[1:]}
        vertices=[tuple(map(float,p.split())) for p in ends]
        assert len(vertices)>=4 and all(math.isfinite(v) for xyz in vertices for v in xyz)
        for nx,ny,nz,offset,reason in planes:
            distances=[nx*x+ny*y+nz*z-offset for x,y,z in vertices]
            assert min(distances)>=-tolerance or max(distances)<=tolerance,(
                piece.split('\n',1)[0],reason,min(distances),max(distances))


def check_splits(dest,output,expected):
    """Verify the independent split solid for every selected component, including strips."""
    reported=[r for r in rows(dest) if r['분할 PRT']]
    assert len(reported)==len(expected) and {P(r['원본 PRT']) for r in reported}==set(expected),reported
    paths=[]
    for r in reported:
        path=P(r['분할 PRT'])
        source=P(r['원본 PRT'])
        assert path.parent==output and path.stem.startswith(source.stem+'_') and path.name.endswith('_split.prt')
        assert path not in (P(r['결과 PRT']),P(r['직각화 PRT']))
        body=json.loads(read(path))
        work=dest/'work'/('%05d'%int(r['번호']))
        assert body['type']=='split-prt' and 'map' not in body
        assert body['poly']==read(work/'split.poly') and (work/'split.ok').exists()
        pieces=body['poly'].split('B|')[1:]
        assert pieces and sorted(pieces)==sorted(read(work/'split_expected.poly').split('B|')[1:])
        with (work/'reopened_split.csv').open(encoding='utf-8-sig') as stream:
            proof,=csv.DictReader(stream)
        assert int(proof['planned_bodies'])==int(proof['reopened_bodies'])==int(r['분할 바디 수'])==len(pieces)
        assert abs(float(proof['planned_mm3'])-float(proof['reopened_mm3']))<.001
        check_planes(work,pieces)
        if r['직각화 PRT']:
            assert len(pieces)>read(work/'rectified.poly').count('B|')
        if r['결과 PRT']:
            assert check_sheets(P(r['결과 PRT']))['poly']==body['poly']
        paths.append(path)
    assert len(set(paths))==len(paths)
    return paths


# Legacy cases run the explicit two-stage batch. CAD that was published and
# passed verification must survive FEM failure so it can be retried independently.
batch = {
    # expected PRT count, expected FEM count, process exit
    'normal':(3,3,0),'same':(4,4,0),'missing':(3,3,2),'partial':(3,3,0),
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
    if out:assert outputs(d)==(set(),set()) and not list(d.glob('*_split.prt'))
    prts,fems=outputs(output)
    assert len(prts)==expected_prt and len(fems)==expected_fem and fems<=prts,(prts,fems)
    assert modes[0]=='idealizer' and modes.count('idealizer')==1
    if expected_prt:
        assert modes.index('scan')<modes.index('split')<modes.index('publish')
        assert modes.count('split')==modes.count('publish')
    assert modes.count('pair')>=expected_fem
    for name in prts:check_sheets(output/(name+'.prt'))
    data=rows(dest)
    if case=='partial':
        partial,=[r for r in data if r['3.7 처리']=='일부 처리']
        assert partial['판정']=='저장 · 검토' and partial['결과 FEM']
        assert P(partial['원본 PRT'])==d/'품번,A.prt'
        check_splits(dest,output,[d/'품번,A.prt',d/'Longeron-B.prt',d/'strip.prt'])
    if case=='same':
        check_splits(dest,output,[d/'품번,A.prt',d/'Longeron-B.prt',d/'other/Longeron-B.prt',d/'strip.prt'])
        assert any(line.split('|')[2:]==[str(d/'other'),str(d/'other'/'Longeron-B.prt')] for line in read(dest/'scan.txt').splitlines())
        settings=[json.loads(read(p)) for p in (dest/'work').glob('*/settings.json')]
        assert all(s['ReferenceDir']==str(d) for s in settings)
        assert any(s['ComponentDir']==str(d/'other') for s in settings)
    if case in ('normal','mid'):
        assert prts==selected,prts
        assert modes.count('rectify')==2
        check_solids(dest,output,[d/'품번,A.prt',d/'Longeron-B.prt'])
        check_splits(dest,output,[d/'품번,A.prt',d/'Longeron-B.prt',d/'strip.prt'])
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
        assert modes==['idealizer','scan','rectify','split','publish'],modes
        check_solids(dest,d,[d/'Longeron-B.prt'])
        check_splits(dest,d,[d/'Longeron-B.prt'])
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
        assert [action for action in modes if action!='rectify']==['idealizer','scan']+['split','publish']*3,modes
        assert modes.count('rectify')==2
        check_solids(dest,d,[d/'품번,A.prt',d/'Longeron-B.prt'])
        check_splits(dest,d,[d/'품번,A.prt',d/'Longeron-B.prt',d/'strip.prt'])
        assert outputs(d)==(selected,set())
        assert not list(dest.rglob('nx_mesh.txt')) and not list(dest.rglob('*.bdf'))
        assert not list(dest.rglob('mating.txt'))
        # No access to any old intermediate files after moving just the PRT.
        relocated=d.parent/'다른 경로'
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
        assert modes==['idealizer','scan','rectify','split','publish']
        fresh=d/'Longeron-B_2_i.prt'
        check_sheets(fresh)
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
        assert modes==['idealizer','scan','rectify','split','publish']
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



frame = 'Frame_assy.prt'
top,baseframe,st = 'top_rail_b.prt','baseframe.prt','st_longeron.prt'
catalog_cases = ['catalog_frame','catalog_nested','catalog_missing','catalog_no_mesh','catalog_excluded']
target_cases = {
    'targets_pair':[top,st],
    'targets_duplicate':[top,top],
    'targets_nested':[baseframe],  # owns a solid as well as two unchecked children
    'targets_same':[top,'other/'+top],
    'targets_subfolder':['other/'+top],
    'targets_partial':[top,st],
}
invalid_cases = ['targets_missing','targets_blank','targets_catalog','targets_idealized']
solid_faults = ['solid_runner','solid_missing','solid_empty','solid_no_ack','solid_no_boundary',
                'solid_corrupt','solid_original','solid_shift','solid_reused_file']
solid_cases = ['solid_only','solid_selected','solid_collision','solid_no_ramp']+solid_faults
optional_cases = ['optional_runner','optional_shift']
split_faults = [case.replace('solid_','split_') for case in solid_faults]+['split_count','split_retained']
split_invalid = {'split_conflict':'--no-split','split_batch':'--batch','split_both':'--rectified-only'}
split_profiles = {
    'split_only':([], [6,6,6]),
    'split_strict':(['--step-policy','strict'], [6,6,6]),
    'split_unlimited':(['--step-policy','unlimited','--curved-outer'], [6,6,6]),
    'split_unlimited_limit':(['--step-policy','unlimited','--limit','2.5'], [3,6,3]),
    'split_unlimited_disabled':(['--step-policy','unlimited','--no-merge'], [3,4,3]),
    'split_zero_limit':(['--limit','0'], [6,6,6]),
    'split_level_only':(['--hole','0','--blend','0','--engraving','0'], [6,6,6]),
    'split_preserve':(['--preserve-lightening'], [3,6,3]),
    'split_no_merge':(['--no-merge'], [3,4,3]),
    'split_limit':(['--limit','2.5'], [3,6,3]),
}
policy_invalid = {'split_bad_mode':['--step-policy','none'],
                  'split_bad_curve':['--step-policy','strict','--curved-outer'],
                  'split_bad_height':['--preview','--limit','-1']}
split_cases = list(policy_invalid)+['split_retained_curve','split_collision','split_strip','split_level_strip','split_disabled','split_reordered','split_boxes']+split_faults+list(split_invalid)+list(split_profiles)
partial_cases = ['partial_single','partial_checked','partial_mixed','partial_missing',
                 'partial_outside','partial_scan_error','partial_compile']


def node_trace(dest):
    return [json.loads(line) for line in read(dest/'mock_nodes.jsonl').splitlines()]


def partial_run(case,d):
    # Reproduce the user's st_longeron.prt: valid temporary PRT despite partial
    # cleanup. Invalid outputs stay out of scan; ordinary siblings still finish.
    chosen=[d/st] if case in ('partial_single','partial_checked') else [d/top,d/st]
    single=case=='partial_single'
    source=d/st if single else d/frame
    options=[] if single else [arg for part in chosen for arg in ('--target',str(part))]
    invalid=case in ('partial_missing','partial_outside')
    compile_failure=case=='partial_compile'
    failed=invalid or compile_failure or case=='partial_scan_error'
    dest,modes=invoke(case,source,options,2 if failed else 0)
    result=json.loads(read(dest/'job.json.result.json'))
    assert result['status']=='partial',result
    if not single:assert node_trace(dest)==[['idealize',str(p)] for p in chosen]
    report=rows(dest)
    assert [P(r['원본 PRT']) for r in report]==chosen
    row,=[r for r in report if r['3.7 처리']=='일부 처리']
    assert P(row['원본 PRT'])==d/st
    lines=[s.split('|') for s in read(dest/'scan.txt').splitlines()]
    planned=[d/top] if invalid else chosen
    assert [P(s[3]) for s in lines]==planned, lines
    for seq,cad,folder,master in lines:
        part=P(cad)
        assert (dest/'idealizer') in part.resolve().parents and part.is_file()
        assert P(folder)==d and P(master)==P(report[int(seq)-1]['원본 PRT'])
        assert read(part)==('mock:120' if P(master)==d/st else 'mock:90')
    saved=[] if compile_failure else [d/top] if failed else chosen
    assert modes==['idealizer','scan']+['rectify','split','publish']*len(saved),modes
    assert outputs(d)==({p.stem+'_i' for p in saved},set())
    assert set(d.glob('*_split.prt'))==set(check_splits(dest,d,saved))
    if compile_failure:
        assert 'Compilation failed.' in read(dest/'nx_runner.log')
        for log in ('run.log','assembly.csv'):
            assert any(s in read(dest/log) for s in ('BC30002','HashSet')),log
        assert not list(dest.rglob('extract.ok'))
    if case=='partial_scan_error':assert 'simulated load failure' in row['상세']
    if case=='partial_outside':assert read(d.parent/'outside_i.prt')=='mock:120'
    if failed:
        assert not row['분할 PRT'] and not row['결과 PRT']
    else:
        assert row['판정']=='저장 · 검토' and int(row['단차 통합 수'])>0
        assert str(d/'st_longeron_split.prt')==row['분할 PRT']
        work=dest/'work'/('%05d'%int(row['번호']))
        assert (work/'extract.ok').is_file()
        assert any(s in read(work/'run.log') for s in ('일부 처리','부분 처리'))


def solid_run(case,d):
    # The intermediate PRT is required when it is the requested final result.
    options=['--rectified-only']
    source=d/'Longeron-B.prt'
    if case in ('solid_selected','solid_no_ramp'):
        source=d/frame
        selected_part=d/(baseframe if case=='solid_no_ramp' else top)
        options+=['--target',str(selected_part)]
    stale=d/'Longeron-B_rectified.prt'
    if case=='solid_collision':stale.write_bytes(b'previous solid')
    failed=case in solid_faults or case=='solid_no_ramp'
    dest,modes=invoke(case,source,options,2 if failed else 0)
    assert modes==['idealizer','scan']+([] if case=='solid_no_ramp' else ['rectify']),modes
    assert outputs(d)==(set(),set()) and not list(dest.rglob('shell.map'))
    assert not any(list(dest.rglob(name)) for name in ('03_replaced.step','04_split.step','05_sheets.step','nx_mesh.txt'))
    report=rows(dest)
    assert not any(r['결과 PRT'] or r['결과 FEM'] or r['분할 PRT'] for r in report)
    assert not list(d.glob('*_split.prt'))
    if case in ('solid_selected','solid_no_ramp'):
        assert node_trace(dest)==[['idealize',str(selected_part)]]
    if failed:
        assert not any(r['직각화 PRT'] for r in report) and not list(d.glob('*_rectified.prt'))
        return
    target=d/top if case=='solid_selected' else source
    saved,=check_solids(dest,d,[target])
    if case=='solid_collision':
        assert stale.read_bytes()==b'previous solid' and saved!=stale
    else:
        assert saved==d/(target.stem+'_rectified.prt')
        assert list(d.glob('*_rectified.prt'))==[saved]


def optional_run(case,d):
    # Only publishing the intermediate NX PRT can fail here. Geometry checks
    # must still pass, and downstream work must use the in-memory solid.
    source=d/'Longeron-B.prt'
    dest,modes=invoke(case,source)
    assert modes==['idealizer','scan','rectify','split','publish'],modes
    row,=rows(dest)
    assert not row['직각화 PRT'] and not list(d.glob('*_rectified.prt'))
    work=dest/'work'/('%05d'%int(row['번호']))
    with (work/'rectification.csv').open(encoding='utf-8-sig') as stream:
        walls=list(csv.DictReader(stream))
    assert len(walls)==4 and all(abs(float(r['volume_error_mm3']))<=.001 for r in walls)
    assert '직각화 중간 파일 저장 실패' in read(work/'run.log')
    assert read(work/'rectified_export_error.log').strip()
    if case=='optional_runner':
        assert 'Simulated NX failure during rectify' in read(work/'nx_runner.log')
    split,=check_splits(dest,d,[source])
    assert split==d/'Longeron-B_split.prt' and outputs(d)==({'Longeron-B_i'},set())


def check_thickness(poly,expected):
    # On the 90-degree fixture F1 extends along +Y, F2 along +Z.
    # Intersect the actual split edges with each axial station, away from the miter.
    def thickness(x,transverse,normal):
        heights=[]
        for line in poly.splitlines():
            if not line.startswith('E|'):continue
            a,b=(list(map(float,p.split())) for p in line.split('|')[1:])
            if a[0]>b[0]:a,b=b,a
            if a[0]<=x<b[0]:
                fraction=(x-a[0])/(b[0]-a[0])
                v=[u+(w-u)*fraction for u,w in zip(a,b)]
                if v[transverse]>10:heights.append(-v[normal])
        return round(max(heights),5)
    assert [thickness(x,1,2) for x in (100,245,380)]==expected
    assert thickness(190,2,1)==5  # Protected thermal interface.


def split_run(case,d):
    if case in policy_invalid:
        invoke(case,d/top,policy_invalid[case],1)
        return
    if case=='split_retained_curve':
        dest,modes=invoke(case,d/'strip.prt',['--curved-outer'],2)
        assert modes==['idealizer','scan']
        row,=rows(dest)
        assert int(row['단차 통합 수'])==1 and '평면 분할 불가' in row['상세']
        assert not row['분할 PRT'] and not row['결과 PRT'] and not row['결과 FEM']
        report=unescape(read(dest/'report.html'))
        links=re.findall("<a href='([^']+)'>1차 정리 PRT</a>",report)
        assert len(links)==1 and (dest/unquote(links[0])).read_bytes()==b'mock:strip',report[-1300:]
        assert not list(d.glob('*_split.prt'))
        return
    if case in split_invalid:
        invoke(case,d/top,['--solid-only',split_invalid[case]],1)
        return
    plain=case in ('split_strip','split_level_strip','split_boxes')
    source=d/({'split_strip':'strip.prt','split_level_strip':'strip.prt','split_boxes':baseframe}.get(case,top))
    target=d/frame if case in split_profiles or case=='split_boxes' else source
    options=['--target',str(source)] if target!=source else []
    # A split failure must abort normal idealization before any sheet publication.
    if case=='split_disabled':options+=['--no-split']
    elif case not in split_faults and case!='split_reordered':options+=['--solid-only']
    if case in split_profiles:options+=split_profiles[case][0]
    stale=d/(source.stem+'_split.prt')
    if case=='split_collision':stale.write_bytes(b'older split')
    dest,modes=invoke(case,target,options,2 if case in split_faults else 0)
    expected=['idealizer','scan']
    if not plain:expected.append('rectify')
    if case!='split_disabled':expected.append('split')
    sheets=case in ('split_disabled','split_reordered')
    if sheets:expected.append('publish')
    assert modes==expected,modes
    check_solids(dest,d,[] if plain else [source])
    assert not list(dest.rglob('nx_mesh.txt')) and not list(dest.rglob('*.bdf'))
    if sheets:
        assert outputs(d)==({source.stem+'_i'},set())
        check_sheets(d/(source.stem+'_i.prt'))
    else:
        assert outputs(d)==(set(),set())
        assert not any(r['결과 PRT'] or r['결과 FEM'] for r in rows(dest))
        assert not list(dest.rglob('shell.map')) and not list(dest.rglob('05_sheets.step'))
    if case in split_faults or case=='split_disabled':
        assert not list(d.glob('*_split.prt')) and not any(r['분할 PRT'] for r in rows(dest))
        return
    path,=check_splits(dest,d,[source])
    if case=='split_collision':
        assert stale.read_bytes()==b'older split' and path==d/(source.stem+'_2_split.prt')
    else:assert path==stale
    if case=='split_level_strip':
        row,=rows(dest)
        assert int(row['단차 통합 수'])==1
        work=dest/'work'/('%05d'%int(row['번호']))
        with (work/'split_planes.csv').open(encoding='utf-8-sig') as stream:
            carry,=[p for p in csv.DictReader(stream) if 'nxlevel:1/92' in p['reason'].split('+')]
        assert int(carry['cuts'])>0 and float(carry['plane_origin_z_mm'])==1.5
        levels=set()
        for piece in json.loads(read(path))['poly'].split('B|')[1:]:
            zs={float(line.split('|')[1].split()[2]) for line in piece.splitlines() if line.startswith('E|')}
            levels.add((min(zs),max(zs)))
        assert levels=={(0.,1.5),(1.5,3.)},levels
    if case in split_profiles:
        assert node_trace(dest)==[['idealize',str(source)]]
        check_thickness(json.loads(read(path))['poly'],split_profiles[case][1])
        if case=='split_level_only':
            job=json.loads(read(dest/'job.json'))
            assert not any(job[name] for name in ('hole_mm','blend_mm','engraving_mm'))
    if case=='split_boxes':
        # Every projected cross-cut must be a physical boundary on the lower solid.
        cells=[]
        for piece in json.loads(read(path))['poly'].split('B|')[1:]:
            vertices=[tuple(map(float,line.split('|')[1].split())) for line in piece.splitlines() if line.startswith('E|')]
            cells.append(tuple((min(axis),max(axis)) for axis in zip(*vertices)))
        expected=[(x,y,(0,3)) for x in [(0,100),(100,250),(250,360)] for y in [(0,10),(10,30),(30,40)]]
        assert sorted(cells)==sorted(expected+[((100,250),(10,30),(12,18))])


def catalog_run(case,d):
    source=d/frame
    dest,modes=invoke(case,source,['--catalog'])
    assert modes==['idealizer'] and not (dest/'scan.txt').exists()
    assert not list(dest.rglob('*.prt')) and not list(d.rglob('*.fem'))
    assert not list(d.rglob('nxid_*.prt')) and outputs(d)==(set(),set())
    parts=[d/top,d/baseframe,d/st]
    if case=='catalog_nested':parts.append(d/'other'/top)
    if case=='catalog_excluded':parts.append(d/'washer.prt')
    assert node_trace(dest)==[['preview',str(p)] for p in [source]+parts]
    request=json.loads(read(dest/'job.json'))
    assert request['selection']=='catalog' and request['assembly']==str(source)
    reply=json.loads(read(dest/'job.json.result.json'))
    assert reply['status']==('partial' if case=='catalog_missing' else 'preview'),reply
    with P(reply['report']).open(encoding='utf-8-sig') as f:
        summary=list(csv.DictReader(f))
    assert {P(row['원본 경로']) for row in summary if row['상태']=='미리보기'}==set(parts)
    assert any(row['상태']=='중복' and row['원본 경로']==str(d/top) for row in summary)
    assert all(not row['출력 PRT'] for row in summary)
    if case=='catalog_missing':assert any(r['상태']=='참조 미해결' for r in summary)
    index=P(reply['review'])
    assert index==P(read(dest/'job.json.live'))
    lines=read(index).splitlines()
    assert lines[0]=='NXCM1\t1' and lines[-1]=='END\t'+reply['status']
    assets={}
    for line in lines[1:-1]:
        fields=line.split('\t')
        if not int(fields[5])&1:continue
        path=P(fields[8])
        assert path not in assets and fields[6]==path.name and fields[2:5]==['0']*3
        assets[path]=(index.parent/(fields[0].zfill(8)+'.a')).read_bytes()
    expected=set(parts)-({d/baseframe} if case=='catalog_no_mesh' else set())
    assert set(assets)==expected and all(data and len(data)%36==0 for data in assets.values())
    assert assets[d/top]==(root/'checks/preview/00000001.a').read_bytes()
    assert assets[d/top]!=assets[d/st]
    if case=='catalog_frame':
        # Reload a standalone PRT in the same directory. The old catalog stays immutable.
        before=index.read_bytes()
        fresh,calls=invoke('reopen-single',d/st,['--catalog'])
        assert calls==['idealizer'] and node_trace(fresh)==[['preview',str(d/st)]]
        assert index.read_bytes()==before and outputs(d)==(set(),set())


def target_run(case,d):
    source=d/frame
    if case in invalid_cases:
        old=d/'old_i.prt'
        old.write_bytes(b'original idealized PRT')
        bad={'targets_missing':['--target',str(d/top),'--target',str(d/'lost.prt')],
             'targets_blank':['--target',''],
             'targets_catalog':['--catalog','--target',str(d/top)],
             'targets_idealized':['--target',str(old)]}
        invoke(case,source,bad[case],1)
        assert outputs(d)==({'old_i'},set()) and old.read_bytes()==b'original idealized PRT'
        return
    paths=[d/name for name in target_cases[case]]
    options=[item for p in paths for item in ('--target',str(p))]
    chosen=list(dict.fromkeys(paths))
    successful=[p for p in chosen if not (case=='targets_partial' and p==d/top)]
    dest,modes=invoke(case,source,options,2 if case=='targets_partial' else 0)
    expected=['idealizer','scan']
    for path in successful:
        if path.name!=baseframe:expected.append('rectify')
        expected.extend(['split','publish'])
    assert modes==expected,modes
    rectified=check_solids(dest,d,[p for p in successful if p.name!=baseframe])
    assert set(d.glob('*_rectified.prt'))==set(rectified)
    split=check_splits(dest,d,successful)
    assert set(d.glob('*_split.prt'))==set(split)
    job=json.loads(read(dest/'job.json'))
    assert job['selection']=='checked' and job['assembly']==str(source)
    assert job['inputs']==list(map(str,chosen))
    assert node_trace(dest)==[['idealize',str(p)] for p in chosen]
    report=rows(dest)
    assert [P(r['원본 PRT']) for r in report]==chosen
    assert [P(r['원본 PRT']) for r in report if r['결과 PRT']]==successful
    published=[P(r['결과 PRT']) for r in report if r['결과 PRT']]
    assert len(set(published))==len(successful)
    assert outputs(d)==({p.stem for p in published},set()) and not list(d.rglob('*.fem'))
    assert not list(dest.rglob('nx_mesh.txt')) and not list(dest.rglob('*.bdf'))
    for original,cad in zip(successful,published):
        assert cad.parent==d and cad.stem.startswith(original.stem+'_') and cad.stem.endswith('_i')
    if case=='targets_same':
        assert published[0].read_bytes()!=published[1].read_bytes()
    if case=='targets_pair':
        assert outputs(d)==({'top_rail_b_i','st_longeron_i'},set())
        before=[p.read_bytes() for p in published]
        _,calls=invoke('fem-after-selection',d/'top_rail_b_i.prt',['--fem-only'])
        assert calls==['scan','pair'] and before==[p.read_bytes() for p in published]
        assert outputs(d)==({'top_rail_b_i','st_longeron_i'},{'top_rail_b_i'})


stages=['preview','only','cleaned','legacy','publish_error','no_prt','empty_prt','no_ack',
        'bad_input','wrong_stage','batch_on_ip','separate','prior_results','legacy_ip','fem_retry']
if sys.argv[1:2]==['--ui']:
    target=P(sys.argv[2]).resolve()
    dest=P(sys.argv[3]).resolve()
    dest.mkdir(parents=True,exist_ok=True)
    d=fixture(base)
    env=environment('ui',d,base/'ui-calls.log')
    command=([env['LR_MONO_WRAPPER']] if env.get('LR_MONO_WRAPPER') else
             ['xvfb-run','-a','-s','-screen 0 1450x960x24','mono'])
    subprocess.run(command+[str(target),str(exe),str(dest)],env=env,cwd=base,check=True,timeout=90)
    preserved(d)
    traces=[node_trace(p.parent) for p in d.glob('Longeron_*/mock_nodes.jsonl')]
    assert any([['preview',str(d/name)] for name in (frame,top,baseframe,st)]==rows for rows in traces)
    processed=[P(name) for trace in traces for phase,name in trace if phase=='idealize']
    assert sorted(processed)==sorted([d/top,d/st]),processed
    print('PASS UI checked parts only')
else:
    cases=list(batch)+stages+catalog_cases+list(target_cases)+invalid_cases+solid_cases+optional_cases+split_cases+partial_cases

    def run_case(case):
        if case not in cases:raise ValueError(case)
        # Discard large STEP files after each case, even on assertion failure.
        with tempfile.TemporaryDirectory(dir=base,prefix=case+'-') as scratch:
            d=fixture(P(scratch))
            if case in batch:batch_run(case,d)
            elif case in solid_cases:solid_run(case,d)
            elif case in optional_cases:optional_run(case,d)
            elif case in split_cases:split_run(case,d)
            elif case in partial_cases:partial_run(case,d)
            elif case in catalog_cases:catalog_run(case,d)
            elif case in target_cases or case in invalid_cases:target_run(case,d)
            else:stage_run(case,d)
            preserved(d)
        return case

    workers=min(3,os.cpu_count() or 1,int(os.getenv('LONGERON_TEST_WORKERS','3')))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for case in pool.map(run_case,sys.argv[1:] or cases):
            print('PASS',case,flush=True)
