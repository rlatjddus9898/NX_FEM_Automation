#!/usr/bin/python3
"""Test double for the licensed NX process. Executes the embedded unaltered 3.7 controller."""
import os,sys,types,importlib.util,json,hashlib,shutil,time
from pathlib import Path as P
from types import SimpleNamespace as NS
sys.dont_write_bytecode=True
env=os.environ
mode=env['LONG_MODE']
case=env.get('TEST_CASE','normal')
root=P(env['TEST_DATA'])
reference=root/'입력 자료'
assert env['LONG_REFERENCE_DIR']==str(reference), (mode,env['LONG_REFERENCE_DIR'])
with (root/(case+'-calls.log')).open('a') as f:f.write(mode+' '+env.get('LONG_SOURCE_PRT','')+'\n')
if mode=='idealizer':
    journal=P(sys.argv[1])
    assert hashlib.sha256(journal.read_bytes()).hexdigest()=='48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03'
    req=json.loads(P(env['NX_IDEALIZE_JOB']).read_text(encoding='utf-8-sig'))
    assert 'longeron' not in req and req['workers']==1
    assert req['reference_dir']==str(P(req['input']).parent)==str(reference)
    spec=importlib.util.spec_from_file_location('assy',journal)
    j=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(j)
    nx=sys.modules['NXOpen']=types.ModuleType('NXOpen')
    for name in ('UF','Features','Assemblies','CAE','Utilities'):
        sys.modules['NXOpen.'+name]=types.ModuleType(name)
        setattr(nx,name,sys.modules['NXOpen.'+name])
    nx.Session=NS(GetSession=lambda:None)
    nx.UF.UFSession=NS(GetUFSession=lambda:NS(Modl=None))
    def process_node(job,report,state,*args):
        source=P(job['input'])
        name=source.name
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
        if case=='ui' and name=='품번,A.prt':
            def mesh(ext):
                data=(P(env['PREVIEW_SAMPLE'])/('00000001.'+ext)).read_bytes()
                return dict(data=data, triangles=len(data)//36)
            report.item.update(before=mesh('a'))
            changes=[]
            for x in (25,92,180,246,363,445,512):
                changes.append(dict(kind='HOLE',size=22,center=(x,36,0),bounds=(x-11,25,-6,x+11,47,0),
                    result='preview' if job['preview'] else 'applied'))
            if not job['preview']:
                state['book'].draft(report.item)
                time.sleep(.75)
                state['book'].draft(report.item,[NS(eligible=True,**v) for v in changes])
                time.sleep(1.2)
                report.item.update(after=mesh('b'))
            report.item.update(changes=changes)
            if job['preview']:return 'preview','synthetic sample','',7,0
        if job['preview']:return 'preview','test preview','',1,0
        if case=='ui':time.sleep(.22)
        key={'품번,A.prt':'90','strip.prt':'strip','Longeron-B.prt':'120','rib.prt':'strip'}.get(name,'90')
        if key in ('90','120'):
            vol='1.0' if case=='badvol' and key=='90' else '342558.71453' if key=='90' else '334937.24839'
            report.row('최종','솔리드 3개, 솔리드 면 88개, 체적 '+vol+' mm³')
        out=P(report.target)
        out.write_bytes(('mock:'+key).encode())
        report.row('PRT',str(out))
        state='partial' if case=='partial' and name=='품번,A.prt' else 'ok'
        return state,'cleaned',str(out),7 if case=='ui' and key=='90' else 1,0
    j.process_node=process_node
    j.main()
elif mode=='cleanup':
    assert P(sys.argv[1]).name=='legacy.vb' and P(sys.argv[-1]).name=='input_copy.prt'
elif mode in ('extract','steps','fem'):
    if mode=='extract':
        assert P('input_copy.prt').is_file() or P(env['LONG_SOURCE_PRT']).is_file()
        shutil.copyfile(root/'90.poly','source.poly')
    P(mode+'.ok').write_text('OK')
elif mode=='scan':
    assert 'NX_IDEALIZE_JOB' not in env
    for line in P('scan.txt').read_text(encoding='utf-8-sig').splitlines():
        seq,cad,component=line.split('|')
        assert P(component) in (reference,reference/'other')
        dest=P('work')/('%05d'%int(seq))
        key=P(cad).read_text().split(':')[1]
        if case=='scan_error' and key=='120':
            (dest/'extract.error').write_text('simulated load failure')
            continue
        shutil.copyfile(root/(key+'.poly'),dest/'source.poly')
        (dest/'extract.ok').write_text('OK')
    P('scan.ok').write_text('OK')
elif mode=='pair':
    assert 'NX_IDEALIZE_JOB' not in env and env['LONG_PROMOTE']=='0'
    cad=P(env['LONG_SOURCE_PRT'])
    assert P(env['LONG_COMPONENT_DIR']) in (reference,reference/'other')
    assert cad.parent.name=='pairs' and cad.name.endswith('_i.prt')
    fem=cad.with_suffix('.fem')
    assert not fem.exists()
    lines=P('nx_mesh.txt').read_text(encoding='utf-8-sig').splitlines()
    n=sum(l.startswith('N|') for l in lines)
    q=sum(l.startswith('Q|') for l in lines)
    assert n>0 and q>0
    primary=cad.name.startswith('품번')
    if not(primary and case=='nofem'):fem.write_text('mock')
    if primary and case=='failure':sys.exit(6)
    if primary and case=='mismatch':n+=3
    if primary and case=='modified':cad.write_text('modified')
    if not(primary and case=='novalidation'):P('verified.txt').write_text(f'{n}|{q}|{cad}',encoding='utf-8-sig')
    P('pair.ok').write_text('OK')
else:raise ValueError(mode)
