#!/usr/bin/python3
"""Test double for the licensed NX process. Executes the embedded unaltered 3.7 controller."""
import os,sys,types,importlib.util,json,hashlib,shutil,time,math,struct
from collections import Counter, defaultdict
from pathlib import Path as P
from types import SimpleNamespace as NS
sys.dont_write_bytecode=True
env=os.environ
mode=env['LONG_MODE']
case=env.get('TEST_CASE','normal')
root=P(env['TEST_DATA'])
reference=P(env["TEST_REFERENCE"])
assert P.cwd()==P(env["LONG_DIR"])
assert P(sys.argv[1]).is_file()
if mode not in ("idealizer", "cleanup"):
    assert "NX_IDEALIZE_JOB" not in env
    assert P(sys.argv[1]).name == "Longeron.vb"
    assert 'hashset' not in P(sys.argv[1]).read_text(encoding='utf-8-sig').casefold()
assert env['LONG_REFERENCE_DIR']==str(reference), (mode,env['LONG_REFERENCE_DIR'])
with P(env["TEST_LOG"]).open("a",encoding="utf-8") as f:
    f.write(json.dumps(dict(mode=mode, source=env.get("LONG_SOURCE_PRT",""),
                            tmp=env.get("LONG_OUTPUT_FEM",""),work=str(P.cwd())))+"\n")

if mode=='idealizer':
    entry=P(sys.argv[1])
    journal=entry.with_name('NX_Assy_37.py')
    assert hashlib.sha256(journal.read_bytes()).hexdigest()=='48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03'
    req=json.loads(P(env['NX_IDEALIZE_JOB']).read_text(encoding='utf-8-sig'))
    assert 'longeron' not in req and req['workers']==1
    selection=req.get('selection')
    assert req['reference_dir']==str(reference)
    assert entry.name=='Selection.py' and entry.with_name('BlendRecovery.py').is_file() and entry.with_name('StepPolicy.py').is_file()
    if selection:
        assert req['exclude_text']==''
        assert P(req['assembly']).parent==reference
        assert req['input']==req['inputs'][0]
        assert selection in ('catalog','checked') and req['preview']==(selection=='catalog')
        if selection=='catalog':assert req['inputs']==[req['assembly']]
        else:assert req['promote']
    else:
        assert P(req['input']).parent==reference
    spec=importlib.util.spec_from_file_location('assy',journal)
    j=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(j)
    nx=sys.modules['NXOpen']=types.ModuleType('NXOpen')
    for name in ('UF','Features','Assemblies','CAE','Utilities'):
        sys.modules['NXOpen.'+name]=types.ModuleType(name)
        setattr(nx,name,sys.modules['NXOpen.'+name])
    nx.Session=NS(GetSession=lambda:None)
    nx.UF.UFSession=NS(GetUFSession=lambda:NS(Modl=None))
    def frame_children(source):
        names=[]
        if source.name=='Frame_assy.prt':
            names=['top_rail_b.prt','baseframe.prt','st_longeron.prt','top_rail_b.prt']
            if case in ('catalog_missing','ui'):names.append('lost.prt')
            if case=='catalog_excluded':names.append('washer.prt')
        elif source.name=='baseframe.prt' and case in ('catalog_nested','targets_nested'):
            names=['other/top_rail_b.prt','st_longeron.prt']
        return [dict(file=str(reference/name),display=name,instance=name,suppressed=False,error='')
                for name in names]

    def record(source,phase):
        # Inspect the actual journal calls, not just the final publication list.
        with P('mock_nodes.jsonl').open('a',encoding='utf-8') as out:
            out.write(json.dumps([phase,str(source)])+'\n')

    def key_for(source):
        if case=='split_boxes' and source.name=='baseframe.prt':return 'boxes'
        return {'품번,A.prt':'90','strip.prt':'strip','Longeron-B.prt':'120','rib.prt':'strip',
                'baseframe.prt':'strip','st_longeron.prt':'120'}.get(source.name,
                     '120' if source.parent==reference/'other' else '90')

    def sample(ext):
        data=(P(env['PREVIEW_SAMPLE'])/('00000001.'+ext)).read_bytes()
        return dict(data=data,triangles=len(data)//36)

    def wait_for_view(stage):
        # Hold each intermediate state until PreviewUI has actually observed it.
        # The production viewer polls less frequently than a fast mock can write.
        marker=root/('ui-'+stage+'.seen')
        deadline=time.monotonic()+10
        while not marker.exists():
            if time.monotonic()>=deadline:
                raise RuntimeError('Timed out waiting for UI stage '+stage)
            time.sleep(.025)

    def capture_mesh(part,uf,report):
        source=part.source
        if case=='catalog_no_mesh' and source.name=='baseframe.prt':
            raise RuntimeError('simulated lost preview')
        if source==reference/'top_rail_b.prt':
            return sample('a')
        # Fan-triangulate synthetic planar fixture faces for the UI only.
        data=bytearray()
        polygon=[]
        for line in (root/(key_for(source)+'.poly')).read_text(encoding='utf-8-sig').splitlines():
            if not line.startswith('E|'):
                polygon=[]
                continue
            polygon.append(tuple(map(float,line.split('|')[1].split())))
            if len(polygon)>=3:
                data.extend(struct.pack('<9f',*(polygon[0]+polygon[-2]+polygon[-1])))
        assert data
        return dict(data=data,triangles=len(data)//36)

    # Leave the controller, copy lifecycle, catalog adapter and review writer intact.
    opened={}
    def open_copy(session,path,job,report,scan):
        source=P(job['input'])
        record(source,'preview')
        assert job['preview'] and P(path)!=source and P(path).read_bytes()==source.read_bytes()
        scan['children']=frame_children(source)
        bodies=[] if source.name=='Frame_assy.prt' else [NS(IsSolidBody=True)]
        opened[path]=NS(source=source,Bodies=bodies)
        return opened[path]

    def process_node(job,report,state,*args):
        assert job['step_mm']==req['step_mm']
        source=P(job['input'])
        name=source.name
        if selection:
            record(source,'idealize')
            children=frame_children(source)
            if children:j.queue_children(job,report,state,children)
        if name in ('lframe_ASSY.prt','middle.prt'):
            def row(p,display='',inst=''):
                return dict(file=str(source.parent/p),display=display,instance=inst,suppressed=False,error='')
            if name=='lframe_ASSY.prt':
                children=[row('품번,A.prt','A, "number"'),row('middle.prt'),row('washer.prt'),row('rib.prt'),row('strip.prt')]
                if case=='missing':children.append(row('lost.prt'))
                if case=='none':children=[row('rib.prt')]
            else:
                children=[row('Longeron-B.prt'),row('품번,A.prt'),row('strip.prt','flat RAIL'),row('lframe_ASSY.prt')]
                if case=='same':children+=[row('other/Longeron-B.prt')]
            j.queue_children(job,report,state,children)
            return 'container','subassembly','',0,0
        if case=='stopped':raise j.StopRequested('test')
        if case=='error' and name=='품번,A.prt':raise RuntimeError('simulated NX error')
        if case=='targets_partial' and name=='top_rail_b.prt':raise RuntimeError('simulated failed selected part')
        if selection:report.item['before']=capture_mesh(NS(source=source),None,report)
        if case=='ui' and name in ('품번,A.prt','top_rail_b.prt'):
            report.item.update(before=sample('a'))
            changes=[]
            for x in (25,92,180,246,363,445,512):
                changes.append(dict(kind='HOLE',size=22,center=(x,36,0),bounds=(x-11,25,-6,x+11,47,0),
                    result='preview' if job['preview'] else 'applied'))
            if not job['preview']:
                state['book'].draft(report.item)
                wait_for_view('input')
                state['book'].draft(report.item,[NS(eligible=True,**v) for v in changes])
                wait_for_view('markers')
                report.item.update(after=sample('b'))
            report.item.update(changes=changes)
            if job['preview']:return 'preview','synthetic sample','',7,0
        if job['preview']:return 'preview','test preview','',1,0
        if case=='ui' and name=='st_longeron.prt':
            wait_for_view('comparison')
        key=key_for(source)
        if case in ('split_level_strip','split_retained_curve'):
            assert key=='strip' and job['step_mm']==10
            # 3.7 already filled the local recess, so its floor is no longer
            # an exterior face of this 3 mm thick strip in scan.txt.
            runner=j.Runner.__new__(j.Runner)
            runner.report=report
            runner.count=Counter()
            floor=NS(kind='LEVEL',profile='STEPDOWN',size=1.5,center=(81,20,3),
                     body=1,tags=(92,),method='mock level',bounds=(70,10,1.5,92,30,1.5),
                     rail_planes=[(92,(0,0,1.5),(0,0,1))])
            # Invoke the real adapter to record a simulated successful edit.
            runner.record(floor,'처리','단차 메우기')
        if key in ('90','120'):
            vol='1.0' if case=='badvol' and key=='90' else '342558.71453' if key=='90' else '334937.24839'
            report.row('최종','솔리드 3개, 솔리드 면 88개, 체적 '+vol+' mm³')
        # The raw 3.7 controller must carry a real partial result through
        # its summary, just as it does after a recoverable blend failure.
        partial=(case=='partial' and name=='품번,A.prt' or
                 case.startswith('partial_') and name=='st_longeron.prt')
        out=P(report.target)
        if partial and case=='partial_outside':
            out=reference.parent/'outside_i.prt'
        if not (partial and case=='partial_missing'):
            out.write_bytes(('mock:'+key).encode())
        report.row('PRT',str(out))
        if partial:return 'partial','블렌드 일부 처리 · CSV 확인 필요',str(out),1,0
        holes=7 if case=='ui' and key=='90' else int(job['hole_mm']>0 and case!='split_level_strip')
        return 'ok','cleaned',str(out),holes,0
    if selection:
        j.open_input_copy=open_copy
        j.ensure_copy=lambda session,path:opened[path]
        j.capture_mesh=capture_mesh
        j.close_copy=lambda part:None
        j.process_promoted_node=process_node
    else:
        j.process_node=process_node
    spec=importlib.util.spec_from_file_location('selection',entry)
    adapter=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    raw_detector=j.step_candidates
    raw_runner=j.Runner
    raw_main=j.main
    def check_main():
        # Even a single or unscoped assembly must run through the retry adapter.
        if not req['preview'] and req['blend_mm']:
            assert j.Runner is not raw_runner
        installed=req['step_mm']>0 and req['step_policy']!='strict'
        assert (j.step_candidates is not raw_detector)==installed
        return raw_main()
    j.main=check_main
    adapter.main(j)
    assert j.Runner is raw_runner and j.step_candidates is raw_detector
elif mode=='cleanup':
    assert P(sys.argv[1]).name=='legacy.vb' and P(sys.argv[-1]).name=='input_copy.prt'
elif mode in ('extract','steps','fem'):
    # Legacy independent STEP and external-cleaner routes.
    if mode=='extract':
        assert P('input_copy.prt').is_file() or P(env['LONG_SOURCE_PRT']).is_file()
        shutil.copyfile(root/'90.poly','source.poly')
    P(mode+'.ok').write_text('OK')
elif mode=='scan':
    if case=='partial_compile':
        print("Longeron.vb(794): error BC30002: Type 'HashSet' is not defined.",file=sys.stderr)
        print('Compilation failed.',file=sys.stderr)
        sys.exit(7)
    for line in P('scan.txt').read_text(encoding='utf-8-sig').splitlines():
        seq,cad,component,*master=line.split('|')
        if master:
            assert len(master)==1 and P(master[0]).is_file() and P(master[0]).parent==P(component) and P(master[0]).suffix.lower()=='.prt'
        assert P(component) in (reference,reference/'other')
        dest=P('work')/('%05d'%int(seq))
        content=P(cad).read_text(encoding='utf-8-sig')
        if content.startswith('mock:'):
            key=content.split(':')[1]
            if case=='split_retained_curve':
                (dest/'extract.error').write_text('Non-planar face 445. Run cleanup first.')
                continue
            if case in ('scan_error','partial_scan_error') and key=='120':
                (dest/'extract.error').write_text('simulated load failure')
                continue
            shutil.copyfile(root/(key+'.poly'),dest/'source.poly')
        else:
            # Reopen the actual saved mock PRT, independent of the earlier job directory.
            obj=json.loads(content)
            assert obj['type']=='sheet-prt'
            if case=='missing_map':
                (dest/'extract.error').write_text('no shell metadata')
                continue
            text=obj['map']
            if case=='bad_map':text='nonsense|truncated\n'
            if case=='empty_map':text=''
            if case=='bad_corner':
                lines=text.splitlines()
                row=lines[0].split('|')
                row[6]=row[7]
                lines[0]='|'.join(row)
                text='\n'.join(lines)+'\n'
            (dest/'shell.map').write_text(text,encoding='utf-8-sig')
        (dest/'extract.ok').write_text('OK')
    P('scan.ok').write_text('OK')
elif mode in ('rectify','split'):
    # Simulate a save and reopen. The independent STEP checks use a CAD kernel.
    splitting=mode=='split'
    stem='split' if splitting else 'rectified'
    prefix='split_' if splitting else 'solid_'
    if not splitting and case.startswith('optional_'):prefix='optional_'
    fault=case[len(prefix):] if case.startswith(prefix) else ''
    assert not any(P(name).exists() for name in (
        '05_sheets.step','shell.map','nx_mesh.txt','06_longeron.bdf',stem+'.poly',mode+'.ok'))
    if not splitting:
        assert not P('03_replaced.step').exists() and not P('04_split.step').exists()
    step=P('04_split.step' if splitting else '02_rectified.step').read_text(encoding='ascii')
    expected=P(stem+'_expected.poly').read_text(encoding='utf-8-sig')
    bodies=sum(line.startswith('B|') for line in expected.splitlines())
    assert bodies>0 and step.count('MANIFOLD_SOLID_BREP(')==bodies and 'OPEN_SHELL(' not in step
    original=P('source.poly').read_text(encoding='utf-8-sig')
    if not splitting:assert expected!=original
    if fault=='runner':
        print('Simulated NX failure during '+mode, file=sys.stderr)
        sys.exit(7)
    if fault=='original':
        expected=original
    elif fault=='retained':
        expected+=original
    elif fault in ('count','reordered'):
        # Omit a complete valid body, or just change the NX enumeration order.
        parts=expected.split('B|')[1:]
        assert len(parts)==bodies>1
        expected=''.join('B|'+p for p in (parts[:-1] if fault=='count' else reversed(parts)))
    elif fault=='shift':
        # Translation preserves topology and volume, but moves every wall.
        def offset(edge):
            if not edge.startswith('E|'):return edge
            ends=[]
            for p in edge.split('|')[1:]:
                x,y,z=p.split()
                ends.append(' '.join((str(float(x)+1),y,z)))
            return 'E|'+'|'.join(ends)
        expected='\n'.join(map(offset,expected.splitlines()))+'\n'
    elif fault=='corrupt':
        expected='B|missing-faces\n'
    saved=P(stem+'.prt')
    assert not saved.exists()
    if fault!='missing':
        saved.write_text(json.dumps(dict(type=stem+'-prt',poly=expected)),encoding='utf-8')
        expected=json.loads(saved.read_text(encoding='utf-8'))['poly']
        if fault=='empty':saved.write_bytes(b'')
        if fault=='reused_file':
            # Even a valid-looking readback cannot authorize publishing the original cleanup copy.
            entries=(P.cwd().parents[1]/'scan.txt').read_text(encoding='utf-8-sig').splitlines()
            original,=[P(row.split('|')[1]) for row in entries if int(row.split('|')[0])==int(P.cwd().name)]
            shutil.copyfile(original,saved)
    if fault!='no_boundary':P(stem+'.poly').write_text(expected,encoding='utf-8-sig')
    if fault!='no_ack':P(mode+'.ok').write_text('OK')
elif mode=='publish':
    # Only the final split sheets are passed to the CAD writer. No mesh is needed.
    sheet=P('05_sheets.step').read_text(encoding='ascii')
    text=P('shell.map').read_text(encoding='utf-8-sig')
    faces=text.splitlines()
    assert faces and all(len(line.split('|'))==10 for line in faces)
    assert sheet.count('ADVANCED_FACE(')==len(faces)
    assert not P('nx_mesh.txt').exists() and not P('06_longeron.bdf').exists()
    if len(faces)>1:
        assert P('04_split.step').stat().st_size>0
    if case=='publish_error':sys.exit(6)
    cad=P('idealized.prt')
    assert not cad.exists()
    if case!='no_prt':
        body=dict(type='sheet-prt',map=text,sheet_faces=len(faces))
        if P('split.poly').exists():body['poly']=P('split.poly').read_text(encoding='utf-8-sig')
        cad.write_text('' if case=='empty_prt' else json.dumps(body),encoding='utf-8')
    if case!='no_ack':P('publish.ok').write_text('OK')
elif mode=='pair':
    assert env['LONG_PROMOTE']=='0'
    cad=P(env['LONG_SOURCE_PRT'])
    assert P(env['LONG_COMPONENT_DIR']) in (reference,reference/'other')
    assert cad.is_file() and cad.name.lower().endswith('_i.prt')
    fem=P(env['LONG_OUTPUT_FEM'])
    assert fem.is_absolute() and fem.parent==P.cwd() and not fem.exists()
    assert fem.suffix.lower()=='.fem'
    content=cad.read_text(encoding='utf-8-sig')
    faces=P('shell.map').read_text(encoding='utf-8-sig').splitlines()
    if not content.startswith('mock:'):
        saved=json.loads(content)
        assert saved['map'].splitlines()==faces and len(faces)==saved['sheet_faces']
    # Independently inspect the actual C# mesh and its edge-to-edge mating table.
    def vector(value):
        xyz=tuple(map(float,value.split()))
        assert len(xyz)==3 and all(map(math.isfinite,xyz))
        return xyz
    patches={}
    owners=defaultdict(list)
    for index,line in enumerate(faces,1):
        cols=line.split('|')
        assert len(cols)==10 and min(float(cols[2]),float(cols[3]))>0
        points=list(map(vector,cols[6:]))
        assert len(set(points))==4
        patches[index]=points
        for edge in range(4):
            owners[tuple(sorted((points[edge],points[(edge+1)%4])))].append((index,edge))
    nodes={}
    quads={}
    segments=defaultdict(Counter)
    for line in P('nx_mesh.txt').read_text(encoding='utf-8-sig').splitlines():
        fields=line.split('|')
        if fields[0]=='N':
            nid=int(fields[1])
            assert nid not in nodes
            nodes[nid]=vector(' '.join(fields[2:]))
        elif fields[0]=='Q':
            assert len(fields)==10 and int(fields[1]) not in quads
            ids=list(map(int,fields[5:9]))
            quads[int(fields[1])]=ids
            patch=int(fields[9])
            assert patch in patches and len(set(ids))==4 and set(ids)<=nodes.keys()
            for a,b in zip(ids,ids[1:]+ids[:1]):
                segments[patch][tuple(sorted((a,b)))]+=1
    n,q=len(nodes),len(quads)
    assert n and q and set(segments)==set(patches)
    assert len({tuple(round(v,6) for v in xyz) for xyz in nodes.values()})==n
    assert set(nodes)=={i for seen in segments.values() for pair in seen for i in pair}
    # Match every exported large-field GRID and CQUAD4 against the NX handoff.
    deck=P('06_longeron.bdf').read_text(encoding='ascii').splitlines()
    deck_nodes={}
    deck_quads={}
    for pos,line in enumerate(deck):
        if not line.startswith(('GRID*','CQUAD4*')):continue
        tail=deck[pos+1]
        assert tail.startswith('*')
        data=[row[i:i+16].strip() for row in (line,tail) for i in (8,24,40,56)]
        label=int(data[0])
        if line.startswith('GRID*'):
            assert label not in deck_nodes
            deck_nodes[label]=tuple(1000*float(value) for value in data[2:5])
        else:
            assert label not in deck_quads
            deck_quads[label]=list(map(int,data[2:6]))
    assert deck_nodes.keys()==nodes.keys() and deck_quads==quads
    assert all(math.dist(deck_nodes[i],nodes[i])<1e-5 for i in nodes)
    linked=defaultdict(set)
    counts=Counter()
    for line in P('mating.txt').read_text(encoding='utf-8-sig').splitlines():
        left,e,right,f,labels=line.split('|')
        left,e,right,f=map(int,(left,e,right,f))
        ids=list(map(int,labels.split()))
        assert left!=right and e in range(4) and f in range(4)
        assert len(ids)>=2 and len(ids)==len(set(ids))
        a,b=patches[left][e],patches[left][(e+1)%4]
        key=tuple(sorted((a,b)))
        assert (right,f) in owners[key]
        linked[key].update([(left,e),(right,f)])
        counts[key]+=1
        for j,label in enumerate(ids):
            expected=tuple(x+(y-x)*j/(len(ids)-1) for x,y in zip(a,b))
            assert math.dist(nodes[label],expected)<1e-5
        for i,j in zip(ids,ids[1:]):
            shared=tuple(sorted((i,j)))
            assert segments[left][shared]==segments[right][shared]==1
    for key,expected in owners.items():
        if len(expected)>1:
            assert linked[key]==set(expected) and counts[key]==len(expected)-1,(expected,linked[key])
    primary=cad.name.startswith('품번')
    if not(primary and case=='nofem'):
        fem.write_text('' if case=='empty_fem' else 'mock FEM',encoding='utf-8')
    if primary and case=='failure':sys.exit(6)
    if primary and case=='mismatch':n+=3
    if primary and case=='modified':cad.write_text('modified')
    if case=='wrong_link':cad=cad.with_name('wrong_i.prt')
    if not(primary and case=='novalidation'):
        P('verified.txt').write_text(f'{n}|{q}|{cad}',encoding='utf-8-sig')
    P('pair.ok').write_text('OK')
else:raise ValueError(mode)
