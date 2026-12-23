# -*- coding: utf-8 -*-
# NX Module 5.2.0 NX builder path, restricted to RailPlane skin targets.
import contextlib
import os,struct,math,re,collections,hashlib,sys,traceback,importlib.util
class Report:
    def __init__(self):self.log=[];self.last="NX 초기화"
    def row(self,k,v):self.log.append(str(k)+' · '+str(v))
    def stage(self,s):
        self.last=s;self.log.append(str(s))
        target=os.environ.get('RP_RESULT')
        if target:
            with open(target+'.stage','w',encoding='utf-8') as f:f.write(str(s))

class StopRequested(Exception):pass
def _read(x,name,default=None):return getattr(x,name,default)
def one_line(x):return str(x).replace('\n',' ')
def _enum_group(module,owner,name):
    # Python NXOpen wrappers expose both nested and flat enum names.
    nested=_read(_read(module,owner),name)
    return nested if nested is not None else getattr(module,owner+name)

def _key(name):
    return re.sub('[^A-Z0-9]','',str(name).upper())

def _items(collection):
    method=_read(collection,'ToArray')
    return list(method() if callable(method) else collection)


def _mate_count(fe):
    return sum(1 for m in _items(fe.MeshControls) if isinstance(m,NXOpen.CAE.MeshMate))


class _SkinError(RuntimeError):
    pass


def _sf_arrays(method,tag,lengths):
    # The Python wrapper can return arrays or require writable buffers.
    try:
        result=method(tag)
    except TypeError:
        buffers=[[float('nan')]*n for n in lengths]
        result=method(tag,*buffers)
        if result is None:
            result=buffers
    if len(lengths)==1 and len(result)==lengths[0]:
        result=[result]
    return result

class _QuadConfigError(RuntimeError):
    pass


def _quad_size(fem,table,size,report):
    def properties():
        return {_key(k):k for k in (table.GetPropertyNameByIndex(i)
                for i in range(table.GetPropertyCount())) if k}
    keys=properties()
    report.row('2D PropertyTable',', '.join(keys.values()))
    kind=_read(table,'GetBasePropertyType')
    for k in ('AUTOMATICELEMENTSIZEBOOL','AUTOMATICSIZEOPTIONBOOL','AUTOMATICSIZINGBOOL',
              'AUTOMATICSIZEBOOL','USEAUTOMATICELEMENTSIZE','AUTOMATICELEMENTSIZEOPTIONBOOL',
              'MESHINDIVIDUALFACESOPTIONBOOL','ALLOWTRIANGLESBOOL','SPLITPOORQUADSBOOL',
              'MOVENODESOFFGEOMETRYBOOL','MIDNODES'):
        if k not in keys:
            continue
        key=keys[k]
        typ=''
        if callable(kind):
            try:
                typ=_key(kind(key))
            except Exception as exc:
                if str(_read(exc,'ErrorCode'))!='3520035':
                    raise
        integer=typ.endswith('INTEGER') or (k=='MIDNODES' and not typ.endswith('BOOLEAN'))
        setter=table.SetIntegerPropertyValue if integer else table.SetBooleanPropertyValue
        setter(key,0 if integer else False)
    # Options may change dependent properties. Never use a result, local
    # cylinder length, variation, curvature limit or scale factor as size.
    keys=properties()
    names=('QUADMESHOVERALLEDGESIZE','OVERALLEDGESIZE','QUADMESHELEMENTSIZE',
           'QUADMESHSIZE','2DMESHOVERALLEDGESIZE','ELEMENTSIZE','MESHSIZE',
           'GLOBALELEMENTSIZE','GLOBALMESHSIZE','ELEMENTEDGELENGTH',
           'SOURCEFACEELEMENTSIZE','SOURCEELEMENTSIZE','SOURCEFACEMESHSIZE',
           'SOURCEMESHSIZE','SOURCEELEMENTEDGELENGTH','SOURCEMESHOVERALLEDGESIZE',
           'SOURCEFACEOVERALLEDGESIZE')
    key=next((keys[k] for k in names if k in keys),None)
    if not key:
        raise _QuadConfigError('2D 메시 크기 속성 없음 · '+str(list(keys.values())))
    mm=fem.UnitCollection.GetBase('Length')
    report.row('QUAD4 크기 설정','%s · %.12g mm'%(key,size))
    for stem in ('BaseScalarWithData','ScalarWithData'):
        put=_read(table,'Set'+stem+'PropertyValue')
        get=_read(table,'Get'+stem+'PropertyValue')
        if not callable(put) or not callable(get):
            continue
        try:
            try:
                put(key,float(size),mm)
            except TypeError:
                put(key,format(size,'.16g'),mm)
            actual,units=get(key)
            break
        except Exception as exc:
            if stem!='BaseScalarWithData' or not (isinstance(exc,TypeError) or str(_read(exc,'ErrorCode'))=='3520035'):
                raise
    else:
        raise _QuadConfigError('NX 단위 포함 크기 설정 API 없음 · '+key)
    if units is None or mm is None or (units!=mm and
            not (_read(mm,'Tag') and _read(mm,'Tag')==_read(units,'Tag')) and
            not (_read(mm,'TypeName') and _read(mm,'TypeName')==_read(units,'TypeName'))):
        raise _QuadConfigError('2D 크기 단위 불일치 · '+key)
    actual=float(actual)
    if not math.isfinite(actual) or not math.isclose(actual,size,rel_tol=1.e-7,abs_tol=1.e-8):
        raise _QuadConfigError('2D 크기 불일치 · %s 요청 %.12g / NX %.12g'%(key,size,actual))
    report.row('QUAD4 크기 재확인','%.12g mm'%actual)


def _quad_settings(fem,b,size,report):
    el=b.ElementType
    dims=_enum_group(NXOpen.CAE,'ElementTypeBuilder','ElementType')
    thin=('QUADTHINSHELL','QUAD4THINSHELL')
    accepted=thin+('QUAD4','QUAD','CQUAD4','SHELL4','QD4','QUADRILATERAL')
    errors=[]
    for group in ('Shell','QuadShell'):
        try:
            el.ElementDimension=getattr(dims,group)
            el.ElementOrder=_enum_group(NXOpen.CAE,'ElementTypeBuilder','ElementOrderType').Linear
            try:names=list(el.GetElementTypeNames() or [])
            except Exception as err:
                if str(_read(err,'ErrorCode'))!='3520035':raise
                names=[]
            if not names:names=[el.ElementTypeName]
            choice=next((v for k in (thin if group=='Shell' else accepted) for v in names if v and _key(v)==k),None)
            if not choice:
                errors.append(str(names));continue
            el.ElementTypeName=choice
            if _key(el.ElementTypeName) not in accepted:raise ValueError('QUAD4 type mismatch')
            report.row('Thermal Shell',choice)
            break
        except Exception as exc:
            if str(_read(exc,'ErrorCode'))=='906':raise
            errors.append(str(exc))
    else:raise _QuadConfigError('Thermal 선형 QUAD4 없음 · '+str(errors))
    el.DestinationCollector.AutomaticMode=True
    _quad_size(fem,b.PropertyTable,size,report)

def _commit_skin(fem,faces,size,report,zone):
    fe=fem.BaseFEModel
    report.stage('%s · 2D QUAD4 · 면 선택 및 크기 설정 · %.10g mm'%(zone,size))
    b=fe.MeshManager.CreateMesh2dBuilder(None)
    try:
        for face in faces:
            b.SelectionList.Add(face)
        if b.SelectionList.Size!=len(faces):
            raise _SkinError('Thermal 2D 대상 면 누락')
        try:
            _quad_settings(fem,b,size,report)
        except (StopRequested,MemoryError,_QuadConfigError):
            raise
        except Exception as exc:
            raise _QuadConfigError('2D 설정 · '+one_line(exc)) from exc
        report.stage('%s · 2D QUAD4 · Validate 및 CommitMesh · %.10g mm'%(zone,size))
        try:
            valid=b.Validate()
        except Exception as exc:
            if str(_read(exc,'ErrorCode'))!='3520035':
                raise
            report.row('NX 3520035','Validate 미지원 · CommitMesh 후 전체 요소 검사')
            valid=True
        if not valid:
            raise RuntimeError('Thermal 2D 대상 면 또는 Builder 검증 실패')
        meshes=b.CommitMesh()
        if not meshes:
            raise RuntimeError('Thermal 2D 메시 생성 결과 없음')
        for mesh in meshes:
            if mesh is None:
                raise RuntimeError('CommitMesh 결과 일부 누락')
    finally:j._release(b,'Destroy',report)

EPS=.001
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def xyz(v):
    p=(v.X,v.Y,v.Z) if hasattr(v,'X') else tuple(float(x) for x in v)
    if len(p)!=3 or not all(math.isfinite(x) for x in p):raise ValueError('좌표 오류')
    return p
class Stations(list):
    def __init__(self):
        super().__init__()
        self.planes=[]
def read_plan(root):
    t={};cuts=Stations()
    with open(os.path.join(root,'plan.txt'),encoding='utf-8-sig') as f:
        for line in f:
            key,*v=line.split()
            if key=='MODEL':count,volume=int(v[0]),float(v[1])
            elif key=='AXIS':axis=xyz(v)
            elif key=='PLANE':cuts.planes.append((xyz(v[:3]),float(v[3])))
            elif key=='CUT':cuts.append(float(v[0]))
            else:t[key]=(xyz(v[:3]),float(v[3]),float(v[4]))
    if list(t)[:2]!=['FLANGE0','FLANGE1'] or not volume>0 or count<1:raise ValueError('단면 계획 오류')
    return t,cuts,axis,count,volume

def match(t,pts):
    return [k for k,(n,d,area) in t.items() if all(abs(dot(p,n)-d)<=EPS for p in pts)]

def selection(fem,sf,plan,session,report,zone=None):
    t,cuts,axis,count,volume=plan
    chosen={};cache={};counts=collections.Counter()
    for body in _items(fem.Bodies):
        n,tags=sf.BodyAskFaces(body.Tag)
        if n!=len(tags) or not n:raise _SkinError('Body 면 누락 · '+str(body.Tag))
        faces={}
        for tag in tags:
            num,es=sf.FaceAskEdges(tag)
            if num!=len(es) or not num:raise _SkinError('CAE Edge 누락 · '+str(tag))
            pts=set()
            for e in es:
                if e not in cache:cache[e]=[xyz(p) for p in _sf_arrays(sf.EdgeAskEndPoints,e,(3,3,3,3))[:2]]
                pts.update(cache[e])
            faces[tag]=list(pts)
        allpts=[p for pts in faces.values() for p in pts]
        for tag,pts in faces.items():
            if len(pts)<3:continue
            keys=match(t,pts)
            if not keys:continue
            if len(keys)!=1:raise _SkinError('퇴화된 면 · '+str(tag))
            k=keys[0];normal,d,_=t[k]
            if zone and not k.startswith(zone):continue
            # Glue can expose the same cut twice. Take only the rib-side owner.
            if k.startswith('RIB') and max(dot(p,normal)-d for p in allpts)>EPS:continue
            if tag in chosen:continue
            obj=j._native_tag_object(None,tag)
            if obj is None or obj.Tag!=tag:raise _SkinError('CAE 면 매핑 실패 · '+str(tag))
            chosen[tag]=obj
            counts[k]+=1
    for key in t:
        if zone and not key.startswith(zone):continue
        if not counts[key]:raise _SkinError('CAE 면 선택 누락 · '+key)
    report.row('최외곽·보강면',dict(counts))
    return list(chosen.values())

def verify(fem,plan,report):
    t,cuts,z,count,volume=plan
    fe=fem.BaseFEModel
    if len(_items(fem.Bodies))!=count:raise RuntimeError('FEM Body 수 불일치')
    mates=_mate_count(fe)
    if count>1 and mates==0:raise RuntimeError('Mesh Mating 누락')
    cells=fe.FeelementLabelMap
    anchors={}
    used={};bycoord={};areas=collections.Counter();nums=collections.Counter()
    edges=collections.defaultdict(list);adj=collections.defaultdict(set)
    sig=hashlib.sha256();quads=set();worst=1.;minjac=1.
    try:
        label=0;total=cells.NumElements
        if not total:raise RuntimeError('빈 FEM')
        kind=_enum_group(NXOpen.CAE,'ElementTypes','Shape').Quad
        for i in range(total):
            old=label;label=cells.AskNextElementLabel(label)
            if label<=old:raise RuntimeError('요소 순회 실패')
            e=cells.GetElement(label);nodes=e.GetNodes()
            if e.Shape!=kind or len(nodes)!=4:raise RuntimeError('QUAD4 이외 요소 · '+str(label))
            ids=[n.Label for n in nodes];points=[xyz(n.Coordinates) for n in nodes]
            key=tuple(sorted(ids))
            if len(set(ids))!=4 or key in quads:raise RuntimeError('퇴화·중복 요소 · '+str(label))
            quads.add(key)
            for idx,p in zip(ids,points):
                loc=tuple(round(x,6) for x in p)
                if used.setdefault(idx,loc)!=loc or bycoord.setdefault(loc,idx)!=idx:
                    raise RuntimeError('중복 또는 불일치 절점 · '+str(idx)+' '+str(loc))
            keys=match(t,points)
            if len(keys)!=1:raise RuntimeError('허용 영역 밖 요소 · '+str(label))
            name=keys[0];n=t[name][0]
            if os.environ.get('RP_COAT')=='1':
                zone='RIB' if name.startswith('RIB') else 'FLANGE'
                ident=e.Mesh.Tag
                if anchors.setdefault(ident,(label,zone))[1]!=zone:raise RuntimeError('보강판과 플랜지 Mesh가 동일합니다.')
            for plane,station in getattr(cuts,'planes',()):
                span=[dot(plane,p)-station for p in points]
                if min(span)<-EPS and max(span)>EPS:raise RuntimeError('분할 평면을 가로지르는 요소 · '+str(label))
            if name.startswith('FLANGE'):
                stations=[dot(z,p) for p in points]
                if any(min(stations)+EPS<c<max(stations)-EPS for c in cuts):
                    raise RuntimeError('Split 경계를 넘는 요소 · '+str(label))
            vec=[sub(points[(i+1)%4],points[i]) for i in range(4)]
            lens=[math.sqrt(dot(v,v)) for v in vec]
            if not min(lens)>1e-7:raise RuntimeError('길이 0 · '+str(label))
            turns=[dot(n,cross(vec[i-1],vec[i])) for i in range(4)]
            if min(turns)<=0<=max(turns):raise RuntimeError('뒤틀리거나 오목한 QUAD · '+str(label))
            minjac=min(minjac,min(abs(turns[i])/(lens[i]*lens[i-1]) for i in range(4)))
            worst=max(worst,max(lens)/min(lens))
            areas[name]+=abs(sum(turns))*.25
            nums[name]+=1
            for i in range(4):
                edge=tuple(sorted((ids[i-1],ids[i])))
                edges[edge].append((name,label))
            sig.update(repr((label,ids,[used[x] for x in ids],name)).encode('ascii'))
    finally:j._release(cells,'Dispose',report) if globals().get('j') else cells.Dispose()
    links=collections.Counter()
    for k,(_,__,expected) in t.items():
        if not nums[k] or abs(areas[k]-expected)>max(.01,expected*.001):
            raise RuntimeError('%s 면적 불일치 · %.6g / %.6g mm²'%(k,areas[k],expected))
    for pair,items in edges.items():
        if len(items)>3:raise RuntimeError('과잉 연결 · '+str(pair))
        for a,i in items:
            for b,h in items:
                if h==i:continue
                adj[i].add(h)
                if a!=b:links[a,b]+=1
    if not links['FLANGE0','FLANGE1']:raise RuntimeError('양쪽 플랜지 공통 Edge 누락')
    for k in t:
        if k.startswith('RIB') and not (links[k,'FLANGE0'] or links[k,'FLANGE1']):
            raise RuntimeError('보강면 공통 Edge 누락 · '+k)
    # At a split the two strips of a flange and any rib must share edge IDs
    # throughout their overlap. Non-overlapping extensions may remain free.
    for k in ('FLANGE0','FLANGE1'):
        n,d,_=t[k];width=cross(z,n)
        buckets=collections.defaultdict(list)
        for pair,items in edges.items():
            a,b=[used[v] for v in pair]
            if max(abs(dot(p,n)-d) for p in (a,b))>EPS:continue
            if abs(dot(sub(a,b),z))>EPS:continue
            if not any(k==x or x.startswith('RIB') for x,_ in items):continue
            station=round(dot(a,z),4)
            lo,hi=sorted(dot(p,width) for p in (a,b))
            if hi-lo>EPS:buckets[station].append((lo,hi,pair))
        for station,segments in buckets.items():
            stop=-math.inf
            for lo,hi,pair in sorted(segments):
                if lo<stop-EPS:raise RuntimeError('불일치 경계 절점 · %s · %.4f mm · %s'%(k,station,pair))
                stop=max(stop,hi)
    seen=set();stack=[label]
    while stack:
        el=stack.pop()
        if el not in seen:seen.add(el);stack.extend(adj[el]-seen)
    if len(seen)!=total:raise RuntimeError('분리된 요소 · %d/%d'%(total-len(seen),total))
    report.row('2D QUAD4',dict(nums))
    report.row('공유 Edge',dict(links))
    report.row('품질','최대 변 길이비 %.4g · 최소 scaled Jacobian %.4g'%(worst,minjac))
    if anchors:
        with open(os.path.join(os.environ['RP_FEM_WORK'],'shell-labels.tsv'),'w',encoding='utf-8') as f:
            for anchor,zone in sorted(anchors.values()):f.write('%d\t%s\tTOP\n'%(anchor,zone))
    return '%d QUAD4 / %d nodes / %d mates / ' %(total,len(used),mates)+sig.hexdigest()

def current(session,path):
    return j._fresh(session,path)

def work(session,sf,path,report):
    fem=current(session,path)
    if j._read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        result=session.Parts.SetDisplay(fem,False,False)
        if isinstance(result,(tuple,list)) and len(result)>1 and j.load_rows(result[-1],report):
            raise RuntimeError('FEM 표시에서 미해결 참조 발견')
    fem=current(session,path)
    if j._read(session.Parts.BaseWork,'Tag')!=fem.Tag:fem.SetFemAsWork()
    fem=current(session,path)
    if j._read(session.Parts.BaseWork,'Tag')!=fem.Tag or not sf.IsFem(fem.Tag):
        raise RuntimeError('작업 FEM 전환 실패')
    return fem

def mesh(session,uf,target,plan,size,report):
    def fem():return current(session,target)
    def bodies():
        items=_items(fem().Bodies)
        if len(items)!=plan[3] or any(b.IsSheetBody for b in items):
            raise RuntimeError('Split Solid와 CAE Body가 다릅니다.')
        return items
    report.stage('저장된 Mesh Mating 확인')
    mates=_mate_count(fem().BaseFEModel)
    if len(bodies())>1 and not mates:raise RuntimeError('Glue Coincident 누락')
    report.row('Glue Coincident',mates)
    for scale in (1.,.75,.5):
        mark=session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible,'Rail QUAD4')
        try:
            report.stage('Mating 후 Polygon 면 재조회 · 최외곽과 보강면')
            zones=['FLANGE','RIB'] if os.environ.get('RP_COAT')=='1' and any(k.startswith('RIB') for k in plan[0]) else [None]
            for zone in zones:
                targets=selection(fem(),uf.Sf,plan,session,report,zone)
                _commit_skin(fem(),targets,size*scale,report,zone or 'FLANGE + RIB')
                fem().BaseFEModel.UpdateFemodel()
            report.stage('QUAD4 면적 및 연결 확인')
            proof=verify(fem(),plan,report)
            report.row('채택 크기 mm',size*scale)
            return proof
        except (_SkinError,_QuadConfigError,MemoryError):raise
        except Exception as exc:
            report.row('QUAD 재검토',str(exc))
            if scale==.5 or _read(exc,'ErrorCode')==906 or j._gone(exc):raise
            session.UndoToMark(mark,None)
            fem().BaseFEModel.UpdateFemodel()
            cells=fem().BaseFEModel.FeelementLabelMap
            try:
                if cells.NumElements or _mate_count(fem().BaseFEModel)!=mates:raise RuntimeError('메시 재시도 전 원복 실패')
            finally:j._release(cells,'Dispose',report)
        finally:session.DeleteUndoMark(mark,None)

def preview(fem,plan,root):
    # Reopened NX elements only. No display geometry is inferred from CAD.
    fe=fem.BaseFEModel
    mates=_mate_count(fe)
    cells=fe.FeelementLabelMap
    nodes=set()
    try:
        count=cells.NumElements
        if count<1:raise RuntimeError('표시할 메시가 없습니다.')
        kind=_enum_group(NXOpen.CAE,'ElementTypes','Shape').Quad
        axis=plan[2] if plan else (0.,0.,0.)
        label=0
        with open(os.path.join(root,'mesh.bin'),'wb') as f:
            f.write(bytes(40))
            for _ in range(count):
                prev=label;label=cells.AskNextElementLabel(prev)
                if label<=prev:raise RuntimeError('요소 번호 재조회 실패')
                el=cells.GetElement(label);ns=el.GetNodes()
                if el.Shape!=kind or len(ns)!=4:raise RuntimeError('QUAD4 외 요소 · '+str(label))
                pts=[xyz(n.Coordinates) for n in ns]
                ids=[int(n.Label) for n in ns];nodes.update(ids)
                if len(set(ids))!=4:raise RuntimeError('잘못된 요소 · '+str(label))
                group=3
                if plan:
                    hit=match(plan[0],pts)
                    if len(hit)!=1:raise RuntimeError('저장된 요소 영역 재조회 실패')
                    group={'FLANGE0':0,'FLANGE1':1}.get(hit[0],2)
                f.write(struct.pack('<IB4I12d',label,group,*ids,*[x for p in pts for x in p]))
            f.seek(0);f.write(struct.pack('<4siii3d',b'RPQ3',count,len(nodes),mates,*axis))
    finally:cells.Dispose()
    return '%d QUAD4 / %d nodes / %d mates'%(count,len(nodes),mates)

@contextlib.contextmanager
def references(session,cad,target,report):
    folder=os.path.dirname(cad or target)
    options=j._read(session.Parts,'LoadOptions')
    with contextlib.ExitStack() as stack:
        if options is not None:
            read,change=stack.enter_context(j._temporary_load_options(options,report))
            for name,value in [('PartLoadOption',j._read(j._read(j._read(NXOpen,'LoadOptions'),'LoadOption'),'FullyLoad')),('AbortOnFailure',False)]:
                if value is not None and j._read(options,name) is not None:
                    try:change(name,value)
                    except Exception as ex:report.row('로드 옵션',one_line(ex))
            try:
                stack.enter_context(j.load_method(session,'검색 폴더',os.path.dirname(target),folder,report))
            except j.OptionUnavailable as exc:
                report.row('NX 검색 폴더 설정 제한',one_line(exc))
        yield

def open_document(session,path,fem,report):
    report.stage('FEM 열기' if fem else '분할 I_PRT 먼저 열기')
    doc,status=(session.Parts.OpenBaseDisplay(path) if fem else session.Parts.OpenDisplay(path))
    missing=j.load_rows(status,report)
    if doc is None or missing or j._native_path(doc.FullPath)!=j._native_path(path):
        raise RuntimeError('문서 또는 참조 로드 실패 · '+str(missing)+' · '+path)
    if not doc.IsFullyLoaded:
        missing=j.load_rows(doc.LoadFully() if fem else doc.LoadThisPartFully(),report)
        doc=j._fresh(session,path,doc)
        if missing or not doc.IsFullyLoaded:raise RuntimeError('부분 로드 · '+path+' · '+str(missing))
    return doc

def solid_check(master,uf,plan,report):
    bodies=[b for b in j.local_bodies(master) if b.IsSolidBody]
    volume=None
    for attr in ('Modeling','Modl'):
        handle=j._read(uf,attr)
        if handle is not None:
            volume=j.query_mass_volume(handle,bodies)
            if volume:break
    if len(bodies)!=plan[3]:
        raise RuntimeError('분할 Solid 수 불일치 · 예상 %d, 실제 %d'%(plan[3],len(bodies)))
    if not volume:raise RuntimeError('분할 Solid 체적 조회 실패')
    if abs(volume-plan[4])>max(.001,plan[4]*1e-5):raise RuntimeError('분할 체적 불일치 · %.8g / %.8g'%(volume,plan[4]))
    report.row('분할 I_PRT','%d Solid · %.10g mm³'%(len(bodies),volume))

def run(report):
    global j,NXOpen
    import NXOpen
    import NXOpen.CAE
    import NXOpen.UF
    try:import NXOpen.Utilities
    except ImportError:pass
    root=os.environ['RP_FEM_WORK']
    spec=importlib.util.spec_from_file_location('rail058',os.path.join(root,'NX_Assy_37.py'))
    j=importlib.util.module_from_spec(spec);spec.loader.exec_module(j);j.NXOpen=NXOpen
    session=NXOpen.Session.GetSession()
    uf=NXOpen.UF.UFSession.GetUFSession()
    cad=os.environ['RP_CAD'];target=os.environ['RP_FEM']
    phase=int(os.environ['RP_PHASE'])
    if phase not in (1,2,3,4):raise RuntimeError('잘못된 FEM 단계')
    plan=read_plan(root) if phase in (1,2) else None
    report.stage('FEM 참조 경로 설정')
    with references(session,cad,target,report):
        return process(session,uf,phase,root,target,cad,plan,report)

def process(session,uf,phase,root,target,cad,plan,report):
    if phase==4:
        master=open_document(session,cad,False,report)
        report.stage('이상화 PRT 표시 형상 읽기')
        shape=j.capture_mesh(master,uf,report)
        data=shape['data']
        if not (1<=shape['triangles']<=150000 and len(data)==36*shape['triangles']):
            raise RuntimeError('표시용 삼각형 데이터 오류')
        with open(os.path.join(root,'solid.bin'),'wb') as f:f.write(data)
        return 'I_PRT · '+str(shape['triangles'])
    proofpath=os.path.join(root,'mesh.check')
    if phase==1:
        master=open_document(session,cad,False,report)
        report.stage('분할 Solid 수 및 체적 확인')
        solid_check(master,uf,plan,report)
    doc=open_document(session,target,True,report)
    if phase==3:
        check=j._thermal_check(doc,target)
        result=preview(doc,None,root)
        # Only an actual NX association can identify the design of a loose FEM.
        try:
            paths=[j._read(j._read(doc,k),'FullPath') for k in ('AssociatedCadPart','IdealizedPart')]
            paths.append(j._read(doc,'FullPathForAssociatedCadPart'))
            for value in paths:
                if not value:continue
                path=os.path.abspath(os.path.join(os.path.dirname(target),value))
                if path.lower().endswith('.prt') and os.path.isfile(path):
                    with open(os.path.join(root,'cad-link.txt'),'w',encoding='utf-8') as fp:fp.write(path)
                    break
        except Exception as exc:report.row('PRT 연결 확인',one_line(exc))
        return check+' · '+result
    if phase==2:
        report.stage('저장된 FEM · 솔버 및 연결 확인')
        check=j._thermal_check(doc,target,cad)
        actual=verify(doc,plan,report)
        with open(proofpath) as f:
            if f.read()!=actual:raise RuntimeError('저장 후 요소 번호·좌표·연결 불일치')
        report.stage('저장된 QUAD4 화면 데이터')
        preview(current(session,target),plan,root)
    else:
        report.stage('작업 FEM 전환')
        fem=work(session,uf.Sf,target,report)
        check=j._thermal_check(fem,target,cad)
        actual=mesh(session,uf,target,plan,float(os.environ['RP_SIZE']),report)
        report.stage('FEM 저장')
        fem=work(session,uf.Sf,target,report)
        j._thermal_check(fem,target,cad)
        j._save_native(fem,target)
        with open(proofpath,'w') as f:f.write(actual)
    if not os.path.isfile(target) or not os.stat(target).st_size:raise RuntimeError('저장된 FEM 없음')
    return check+' · '+actual

if __name__=='__main__':
    r=Report()
    try:text='OK '+run(r)
    except Exception as exc:
        code=getattr(exc,'ErrorCode',None)
        text='실패 단계 · '+r.last+' · '+('NX '+str(code)+' · ' if code is not None else '')+str(exc)+'\n'+traceback.format_exc()
    with open(os.environ['RP_RESULT'],'w',encoding='utf-8') as f:f.write(text+'\n'+'\n'.join(r.log))
    if not text.startswith('OK '):raise RuntimeError(text)
