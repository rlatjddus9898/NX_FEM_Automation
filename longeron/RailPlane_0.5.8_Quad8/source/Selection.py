# -*- coding: utf-8 -*-
"""Run the pinned NX ASSY journal with Longeron-only cleanup and selection rules."""
import hashlib
import importlib.util
import json
import os


class CatalogRunner:
    """Reuse the native copy/child traversal and 3D capture, skip feature analysis."""
    def __init__(self, session, part, model, job, report):
        if not job['preview'] or job['promote']:
            raise ValueError('부품 목록 작성 중에는 편집할 수 없습니다.')
        self.count = {'HOLE': 0, 'BLEND': 0}

    def process(self, preview):
        if not preview:
            raise ValueError('부품 목록은 미리보기 전용입니다.')
        return 'preview', '입력 형상 미리보기'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalog_children(journal, original, uf, work, report):
    """Retain NX sibling order and include verified UF-only direct instances."""
    # Capture the exact GetChildren snapshot used by the pinned reader. A second
    # call could see different proxy objects after an automatic part load.
    direct = journal.direct_components
    children = []

    def remember(part):
        children.extend(direct(part))
        return children

    journal.direct_components = remember
    try:
        rows = original(uf, work, report)
    finally:
        journal.direct_components = direct
    if not children or len(children) != len(rows):
        # No component tree was returned. The journal already tried UF alone.
        return rows

    # GetChildren may omit unresolved occurrences altogether. The UF cycle
    # uses instance tags, not occurrence tags. Do not infer missing instances
    # by comparing names, filenames or positions in these two enumerations.
    for name in ('Assem', 'Assembly'):
        api = journal._read(uf, name)
        cycle = journal._read(api, 'CycleInstOfPart')
        instance = journal._read(api, 'AskInstOfPartOcc')
        if not callable(cycle) or not callable(instance):
            continue
        try:
            tags = {}
            tag = 0
            while True:
                journal.pulse(report, '직속 인스턴스 확인', len(tags))
                tag = cycle(work.Tag, tag)
                if not tag:
                    break
                if tag in tags:
                    raise RuntimeError('UF 인스턴스 태그가 반복됩니다.')
                tags[tag] = None
            if len(tags) <= len(rows):
                continue
            for child in children:
                # Discard the entire supplement if even one identity is
                # ambiguous. This also rejects repeated and invalid tags.
                del tags[instance(child.Tag)]
            extra = [journal._uf_instance_row(api, tag) for tag in tags]
        except journal.StopRequested:
            raise
        except Exception as exc:
            report.row('조립 구조 진단', 'UF 추가 참조 확인 보류 · ' + journal.one_line(exc))
            continue
        # NX supplied no GetChildren positions for these references. Keep the
        # original siblings intact, then add UF-only instances in cycle order.
        report.row('조립 구조', 'UF에서만 확인한 직속 인스턴스 %d개를 뒤에 추가' % len(extra))
        return rows + extra
    return rows


from collections import Counter, defaultdict
import math
import re


_FIXED = re.compile(
    r'(^|[^A-Z])(KEEP|CONTACT|THERM|BOLT|RIB|WEB|FASTENER|INTERFACE|STIFFENER|'
    r'COOLING|MOUNTING|VERTICAL[ _-]*FLANGE|REINFORCEMENT)|방열|열전달|접촉|체결|보강|수직[ ]*플랜지|유지', re.I)
_EDITABLE = re.compile(
    r'(^|[^A-Z])(LIGHT(ENING|[ _-]*WEIGHT(ING)?)?|WEIGHT[ _-]*(REDUCTION|RELIEF|DEPENDENT)|'
    r'POCKET|(ASM|ASSY|ASSEMBLY)[ _-]*STEP)([^A-Z]|$)|경량|조립(용)?[ ]*단차', re.I)


def locked(journal, nx_face, errors=None):
    """Match Bridge.vb face names and explicit face/body roles. Unknown roles stay."""
    try:
        if _FIXED.search(getattr(nx_face, 'Name', '') or ''):
            return True
        for obj in (nx_face, nx_face.GetBody()):
            try:
                if not obj.HasUserAttribute('LONGERON_ROLE', journal.NXOpen.NXObject.AttributeType.String, -1):
                    continue
                role = obj.GetStringUserAttribute('LONGERON_ROLE', -1)
            except journal.StopRequested:raise
            except Exception:
                # A few NX Python bindings expose just the untyped collection.
                roles = [a for a in obj.GetUserAttributes() if a.Title == 'LONGERON_ROLE']
                if not roles:
                    continue
                if len(roles) != 1:
                    return True
                role = roles[0].StringValue
            if _FIXED.search(role) or not _EDITABLE.search(role):
                return True
        return False
    except journal.StopRequested:
        raise
    except Exception as exc:
        if errors is not None:errors.append(journal.one_line(exc))
        # A role lookup error is not permission to edit the face.
        return True


def _replace_with_datum(journal, part, snapshot, tags, datum, create, use_uf):
    """One NX edit. The owner of the undo mark verifies the resulting solid."""
    if not tags or datum in tags or any(t not in snapshot.refs for t in (*tags, datum)):
        raise RuntimeError('교체 대상 또는 기준면이 유효하지 않습니다.')
    if use_uf:
        # UF_MODL_create_replace_face. The reference and floor point the same way.
        try:
            feature_tag = create(list(tags), len(tags), [], 0, datum, False)
        except TypeError:
            feature_tag = create(list(tags), [], datum, False)
        if not feature_tag:
            raise RuntimeError('UF Replace Face 피처 생성 실패')
        return ''
    builder = create(journal.NXOpen.Features.Feature.Null)
    try:
        # Both are ScCollectors. ReplaceFaces = targets, ReplacementFaces = tool.
        builder.ReverseDirection = False
        builder.OffsetDistance.RightHandSide = '0'
        for collector, faces in ((builder.ReplaceFaces, tags), (builder.ReplacementFaces, [datum])):
            rule = part.ScRuleFactory.CreateRuleFaceDumb([snapshot.refs[t] for t in faces])
            collector.ReplaceRules([rule], False)
        feature = builder.CommitFeature()
        if feature is None:
            raise RuntimeError('Replace Face 피처 생성 실패')
        errors = feature.GetFeatureErrorMessages()
        if errors:
            raise RuntimeError(' / '.join(str(x) for x in errors))
        warnings = getattr(feature, 'GetFeatureWarningMessages', None)
        return ' / '.join(map(str, warnings() or [])) if callable(warnings) else ''
    finally:
        builder.Destroy()





def _cross(a,b):
    return tuple(a[i-2]*b[i-1]-a[i-1]*b[i-2] for i in range(3))

def _range(j,points,n):
    v=[j.dot(p,n) for p in points]
    return min(v),max(v)

def _overlap(a,b):
    return min(a[1],b[1])-max(a[0],b[0])

def geometry(j,snap,factor):
    pts,edges={},{}
    for f in snap.rows:
        if f.kind!=j.PLANE:
            continue
        pts[f.tag]=[]
        for edge in snap.refs[f.tag].GetEdges():
            if edge.Tag not in edges:
                edges[edge.Tag]=[j.scaled((v.X,v.Y,v.Z),factor)
                                 for v in edge.GetVertices() if v is not None]
            pts[f.tag].extend(edges[edge.Tag])
        # Planes bounded by arcs can have fewer than three vertices.
        # Use projected bounds for the in-plane span only. Never invent
        # edges for adjacency, trimming or rib verification.
        if len(set(pts[f.tag]))<3:
            n=j.unit(f.direction)
            b=f.bounds
            for x in (b[0],b[3]):
                for y in (b[1],b[4]):
                    for z in (b[2],b[5]):
                        corner=(x,y,z)
                        h=j.dot(n,j.delta(f.point,corner))
                        pts[f.tag].append(tuple(u+h*v for u,v in zip(corner,n)))
    return pts,edges

def signature(f,pts):
    return (f.body,f.kind,tuple(round(v,4) for v in f.bounds),
            tuple(sorted(tuple(round(x,4) for x in p) for p in pts.get(f.tag,()))))

def _axis(j,table,pts,edges,normals):
    # Prefer repeated longitudinal edges over a lone diagonal or a bevel.
    unique={e for f in table.values() for e in f.edges if len(edges.get(e,()))==2}
    lines=[j.delta(*edges[e]) for e in unique]
    if not lines:return None
    candidates=[]
    for d in sorted(lines,key=lambda v:j.dot(v,v),reverse=True):
        a=j.unit(d)
        if j.dot(a,a)<.99 or any(j.parallel(a,b) for b in candidates):continue
        candidates.append(a)
        if len(candidates)>=20:break
    def score(a):
        spans=[_range(j,pts[t],a) for t in table if abs(j.dot(normals[t],a))<1e-4]
        # Long broad planes still identify the beam if every edge is split.
        run=max((b-u for u,b in spans),default=0.)
        return run*run+sum(j.dot(d,d) for d in lines if j.parallel(a,d))
    return max(candidates,key=score) if candidates else None


def _face_normal(j, f, model):
    """Prefer the outward solid normal, as in the stock NX 3.7 journal."""
    fallback=j.scaled(j.unit(f.direction),-1 if f.sign<0 else 1)
    try:
        u0,u1,v0,v1=model.AskFaceUvMinmax(f.tag)
        actual=j.unit(model.AskFaceProps(f.tag,[(u0+u1)*.5,(v0+v1)*.5])[5])
        if len(actual)==3 and j.parallel(actual,fallback):
            return actual
    except j.StopRequested:raise
    except Exception:pass
    return fallback


def _links(table):
    by_edge=defaultdict(set)
    for t,f in table.items():
        for e in f.edges:by_edge[e].add(t)
    return {t:set().union(*(by_edge[e] for e in f.edges))-{t} for t,f in table.items()}


def _skin_depth(j,skin,side,n,axis,table,pts,edges):
    # A change in outer width makes an L-shaped end face. Only count
    # material directly below the rim, not the bounding box of the L.
    zmin,zmax=_range(j,pts[skin],n)
    w=j.unit(_cross(axis,n))
    samples=[]
    for e in set(table[skin].edges).intersection(table[side].edges):
        if len(edges.get(e,()))!=2:continue
        lo,hi=_range(j,edges[e],w)
        if hi-lo<1.e-5:continue
        stations=sorted({lo,hi}|{j.dot(p,w) for p in pts[skin] if lo<j.dot(p,w)<hi})
        samples.extend((u+v)*.5 for u,v in zip(stations,stations[1:]) if v-u>1.e-5)
    depth=zmax-zmin
    for sample in samples:
        for e in table[skin].edges:
            if len(edges.get(e,()))!=2:continue
            a,b=edges[e]
            u,v=j.dot(a,w),j.dot(b,w)
            if not min(u,v)<sample<max(u,v):continue
            level=j.dot(a,n)+j.dot(j.delta(b,a),n)*(sample-u)/(v-u)
            if level<zmax-.0001:depth=min(depth,zmax-level)
    return depth


def _bridge_land(j,side,ends,table,links,pts,span,axis,normals,along,fixed):
    # A short *flush* bridge between two machined pockets is often
    # narrower than the recess depth. Confirm a full matching shoulder
    # beyond each pocket before allowing its side walls to disappear.
    if side in fixed or any(t in fixed for ends_here in ends for t in ends_here):
        return False
    n=normals[side]
    z=j.dot(n,table[side].point)
    w=j.unit(_cross(axis,n))
    a,b=_range(j,pts[side],w)
    s0,s1=span[side]
    for right,vertical in enumerate(ends):
        if len(vertical)!=1:return False
        face=vertical[0]
        lo,hi=_range(j,pts[face],n)
        if abs(z-hi)>.001 or not .00001<z-lo<=10.0000001:return False
        floors=[t for t in (links[face]&along)-fixed if j.dot(normals[t],n)>1-1.e-8
                and abs(j.dot(n,table[t].point)-lo)<.001]
        if len(floors)!=1:return False
        floor=floors[0]
        # An unrelated land on a different flange is not a shoulder.
        beyond=span[floor][right]
        if not any(j.dot(normals[u],n)>1-1.e-8
                   and abs(j.dot(n,table[u].point)-z)<.001
                   and span[u][1]-span[u][0]>s1-s0
                   and (span[u][0]>=beyond-.001 if right else span[u][1]<=beyond+.001)
                   and _overlap((a,b),_range(j,pts[u],w))>=b-a-.001
                   for u in along-fixed-{side}):
            return False
    return True


def _outer_land(j,side,ends,table,links,pts,span,axis,normals,along,fixed):
    # A shallow strip across an entire flange, including a short land
    # against an end cap, can be shorter than the recess depth.
    if side in fixed:return False
    n=normals[side];w=j.unit(_cross(axis,n));level=j.dot(n,table[side].point)
    width=_range(j,pts[side],w);run=span[side]
    lo=min(v[0] for v in span.values());hi=max(v[1] for v in span.values())
    if width[1]-width[0]<.001:return False
    floors=[]
    for k,group in enumerate(ends):
        if len(group)!=1 or group[0] in fixed:return False
        if abs(run[k]-(hi if k else lo))<.001:continue
        wall=group[0]
        lower,upper=_range(j,pts[wall],n)
        if abs(upper-level)>.001 or lower>=level-.00001:return False
        # A plate continuing through the corner of the section is never a land.
        wall_band=_range(j,pts[wall],w)
        flare=2*(level-lower)+.001
        if wall_band[0]<width[0]-flare or wall_band[1]>width[1]+flare:return False
        choices=[t for t in links[wall]&along-fixed if j.dot(n,normals[t])>1-1.e-8
                 and abs(j.dot(n,table[t].point)-lower)<.001
                 and _overlap(width,_range(j,pts[t],w))>=width[1]-width[0]-.001]
        if len(choices)!=1:return False
        floors.append((choices[0],lower))
    if not floors:return False
    # Require a continuous parallel flange back across the strip and
    # adjacent floor, with more remaining wall than protruding height.
    for t in along-fixed:
        if j.dot(n,normals[t])>-.99999999:continue
        behind=j.dot(n,table[t].point)
        if not all(lower-behind>level-lower-.001 for _,lower in floors):continue
        if span[t][0]>run[0]+.001 or span[t][1]<run[1]-.001:continue
        if not all(_overlap(span[t],span[face])>.001 for face,_ in floors):continue
        if _overlap(width,_range(j,pts[t],w))<.5*(width[1]-width[0]):continue
        if level-behind<.5*(width[1]-width[0]):return True
    return False


def _guard_plates(j,table,pts,edges,span,axis,normals,along,transverse,links,fixed):
    rims=set()
    skins=set()
    for side in along:
        neighbors=links[side]&transverse
        a0,a1=span[side]
        if a1-a0<=.001:continue
        left=[t for t in neighbors if abs(span[t][0]-a0)<.005 and j.dot(normals[t],axis)<0]
        right=[t for t in neighbors if abs(span[t][1]-a1)<.005 and j.dot(normals[t],axis)>0]
        if not left or not right:continue
        def depth(t):
            return _skin_depth(j,t,side,normals[side],axis,table,pts,edges)
        if min(max(map(depth,left)),max(map(depth,right)))+.005>=a1-a0:
            if _bridge_land(j,side,(left,right),table,links,pts,span,axis,normals,along,fixed):
                continue
            if _outer_land(j,side,(left,right),table,links,pts,span,axis,normals,along,fixed):
                continue
            # A bevel on the same short land touches both end walls too.
            # It must not reclassify an already recognised flange as a rib.
            if (len(left)==len(right)==1 and side not in fixed and
                any(t!=side and abs(span[t][0]-a0)<.005 and abs(span[t][1]-a1)<.005
                    and _outer_land(j,t,(left,right),table,links,pts,span,axis,normals,along,fixed)
                    for t in links[side]&links[left[0]]&links[right[0]]&along)):
                continue
            skins.update(left+right)
            rims.add(side)
            # A narrow overhang can be shorter than the plate thickness.
            # Its rim still joins the exact same two protected sides.
            for a in left:
                for b in right:
                    for t in (links[a]&links[b]&along):
                        if abs(span[t][0]-a0)>.005 or abs(span[t][1]-a1)>.005:continue
                        if all(span[k][0]>=a0-.005 and span[k][1]<=a1+.005
                               for k in links[t]&along):
                            rims.add(t)
    # An edge touching the sloping leg may still span the full plate.
    for side in along-rims:
        if not any(.00001<abs(j.dot(normals[side],normals[u]))<.99999 for u in links[side]&along):continue
        ends=links[side]&skins
        if any(j.dot(normals[a],normals[b])<-.99999 and
               abs(span[a][0]-span[side][0])<.001 and abs(span[b][1]-span[side][1])<.001
               and j.dot(normals[a],axis)<0 for a in ends for b in ends):
            rims.add(side)
    return skins,rims


def _find_references(j,table,pts,normals,scan,span,axis,links,excluded):
    """Start from an actual plane. A missing back, a narrow land, or a gap
    in either in-plane direction never disqualifies a parallel target."""
    def run(t):
        return span[t][1]-span[t][0]
    def extent(t):
        w=j.unit(_cross(axis,normals[t]))
        lo,hi=_range(j,pts[t],w)
        return (hi-lo)*run(t)
    size={t:extent(t) for t in scan}
    lo=min(s[0] for s in span.values())
    hi=max(s[1] for s in span.values())
    def full(t):
        return span[t][0]<=lo+.001 and span[t][1]>=hi-.001
    def is_tip(t,n,front,back,known=()):
        # A terminal plane spans the two opposing skins of the other
        # leg. The latter run well past the depth of a shallow recess.
        adjacent=links[t]&scan
        z=j.dot(table[t].point,n)
        for u in adjacent:
            for v in adjacent:
                if v<=u or j.dot(normals[u],normals[v])>-.95:continue
                # A broad back also touches opposite edge walls. Only a
                # narrow terminating strip between deeper skins is a tip.
                depth=min(z-_range(j,pts[k],n)[0] for k in (u,v))
                if depth>max(10.0000001,size[t]/max(.00001,run(t))):return True
                # Do not remove the only corner of a short L section.
                if len(front)==2 and len(back)==1 and all(full(k) for k in front|back):
                    if any(abs(z-j.dot(n,table[k].point))>.00001 for k in front):
                        return True
                # An end pad can make the same exposed edge wider in
                # another station. Follow its common outer wall only
                # over disjoint runs, never onto an adjacent skin.
                if known and any(_overlap(span[t],span[k])<=.00001 and
                                 (u in links[k] or v in links[k]) for k in known):
                    return True
        return False

    found=[]
    remaining=set(scan)
    while remaining:
        seed=max(remaining,key=lambda t:(size[t],-t))
        direction=normals[seed]
        front={t for t in remaining if j.dot(direction,normals[t])>=1-1.e-8}
        remaining.difference_update(front)
        if len(front)<2:continue
        back={t for t in scan if j.dot(direction,normals[t])<=-1+1.e-8}
        tips={t for t in front if is_tip(t,normals[t],front,back)}
        if tips:
            tips|={t for t in front-tips if is_tip(t,normals[t],front,back,tips)}
        for t in tips:excluded[t]='다른 플랜지 양면을 잇는 끝면'
        pending=front-tips
        # Select the OUTERMOST land before applying the depth limit.
        # A distinct return separated by air (C or Z profile) is dealt
        # with separately. There is no requirement to find a back face.
        while len(pending)>=2:
            level=max(j.dot(direction,table[t].point) for t in pending)
            ref=max((t for t in pending if level-j.dot(direction,table[t].point)<.000001),
                    key=lambda t:(size[t],-t))
            n=normals[ref]
            w=j.unit(_cross(axis,n))
            band=_range(j,pts[ref],w)
            def offset(t):
                return j.dot(n,j.delta(table[ref].point,table[t].point))
            # A back between two outward faces at the same station
            # is an air gap. This also handles interrupted backs on a
            # C or Z section. No common width or support is required.
            barriers=[(offset(t),span[t]) for t in back if offset(t)>.00001
                      and _overlap(band,_range(j,pts[t],w))>.00001
                      and _overlap(span[t],span[ref])>.00001]
            def separated(t):
                common=max(span[t][0],span[ref][0]),min(span[t][1],span[ref][1])
                gap=offset(t)
                return any(d<gap+.00001 and (_overlap(common,station)>.00001 or
                           (station[0]<=lo+.001 and station[1]>=hi-.001))
                           for d,station in barriers)
            # No transitive searches. Every target is compared with this
            # physical tool face; opposite normals cannot collapse the wall.
            group={t for t in pending if j.dot(n,normals[t])>=1-1.e-8 and not separated(t)}
            group.add(ref)
            pending-=group
            if len(group)>1:
                found.append((ref,group))
    # A free-edge cut may also look like a lateral step. Process the main
    # reference first, then rescan the solid instead of widening that edge.
    yield from sorted(found,key=lambda pair:(-size[pair[0]],pair[0]))


def _risers(j,cap,ref,context):
    # The optional repair scope uses only the actual local transition.
    # The reference face itself may be anywhere on the same flange.
    table,links,normals,protected,skins,pts=context
    n=normals[cap.tag]
    floor,level=(j.dot(n,x.point) for x in (cap,ref))
    walls=[]
    for t in sorted(links[cap.tag]-protected):
        if abs(j.dot(n,normals[t]))>.999999:continue
        lo,hi=_range(j,pts[t],n)
        if abs(lo-floor)>.001 or abs(hi-level)>.001:continue
        if any(j.dot(n,normals[u])>1-1.e-8 and abs(j.dot(n,table[u].point)-level)<.001
               for u in links[t]-protected):
            walls.append(table[t])
    return walls


def _linear_boundary(j,face,edges):
    # Compare the exact segment set, independently of new face/edge tags.
    segments=[]
    for tag in face.edges:
        if len(edges.get(tag,()))!=2:return []
        a,b=edges[tag]
        if a==b:return []
        segments.append((a,b))
    return segments


def _trimmed_foot(j,face,edges,n,level,caps):
    # Symmetric difference of old linear boundary with the rectangular
    # strips actually shared by the filled floor. Overhangs stay unchanged.
    if abs(j.dot(j.unit(face.direction),n))>1.e-6:return None
    original=_linear_boundary(j,face,edges)
    if not original:return None
    swept=[]
    for cap in caps:
        for edge in set(face.edges)&set(cap.edges):
            if len(edges.get(edge,()))!=2:return None
            a,b=edges[edge]
            h=level-j.dot(n,a)
            if h<=.00001 or abs(level-j.dot(n,b)-h)>.00001:return None
            c,d=[tuple(x+h*y for x,y in zip(p,n)) for p in (a,b)]
            swept.extend(((a,b),(a,c),(c,d),(b,d)))
    if not swept:return None
    def equal(new):
        if not new:return False
        parts=original+swept+new
        pts={p for seg in parts for p in seg}
        pending=set()
        for a,b in parts:
            vec=j.delta(b,a)
            size2=j.dot(vec,vec)
            if size2<1.e-14:return False
            cuts=[]
            for x in pts:
                t=j.dot(j.delta(x,a),vec)/size2
                if t<-.000001 or t>1.000001:continue
                r=tuple(u+t*d-v for u,d,v in zip(a,vec,x))
                if j.dot(r,r)<1.e-12:cuts.append((t,tuple(round(v,5) for v in x)))
            cuts.sort()
            for (_,p),(_,q) in zip(cuts,cuts[1:]):
                if p==q:continue
                k=tuple(sorted((p,q)))
                if k in pending:pending.remove(k)
                else:pending.add(k)
        return not pending
    return equal


class _UnsafePlate(ValueError):
    pass


def _check_protection(j,caps,ref,guard,edges,after,ae,inventory):
    table,links,normals,protected,skins,pts=guard
    n=normals[ref.tag]
    level=j.dot(n,ref.point)
    floors={c.tag for c in caps}
    for t in protected:
        face=table[t]
        if signature(face,pts) in inventory:continue
        if t in skins:
            # A plate extending beyond the foot may have a lower outer
            # edge than the floor it touches. Compare the actual shared run.
            _,high=_range(j,pts[t],n)
            if high>=level-.00001 and links[t]&floors:
                expected=_trimmed_foot(j,face,edges,n,level,caps)
                if expected and any(x.body==face.body and x.kind==j.PLANE
                        and j.parallel(x.direction,face.direction)
                        and abs(j.dot(j.delta(x.point,face.point),j.unit(face.direction)))<.00001
                        and expected(_linear_boundary(j,x,ae)) for x in after.rows):
                    continue
        raise _UnsafePlate('보강판 또는 보호면 변화 · 면 %s'%t)


def _flush_patches(j,group,ref,guard,span):
    # A reference can itself be split across several bounded faces.
    # Coalesce only connected pieces at the same height. A missing edge
    # between faces on either side of a rib is intentional.
    table,links,normals,protected,skins,pts=guard
    n=normals[ref]
    pending={t for t in group if j.dot(n,normals[t])>=1-1.e-8 and
             all(abs(j.dot(j.delta(p,table[ref].point),n))<.00001 for p in pts[t])}
    while pending:
        root=min(pending)
        pending.remove(root)
        component={root}
        todo=[root]
        while todo:
            more=links[todo.pop()]&pending
            pending-=more
            component.update(more)
            todo.extend(more)
        if len(component)<2:continue
        tool=ref if ref in component else max(component,key=lambda t:(span[t][1]-span[t][0],-t))
        yield table[tool],guard,[(table[t],0.,[]) for t in sorted(component-{tool})]


def _pocket_walls(j,table,pts,normals,links,scan):
    # Do not choose the wall of a pocket as a reference for the other
    # leg of the L. Two facing walls bound air between the same two lands.
    pairs=defaultdict(set)
    for a in scan:
        n=normals[a]
        h=j.dot(n,table[a].point)
        for w in links[a]:
            if abs(j.dot(normals[w],n))>.99999:continue
            for b in links[w]&scan:
                if j.dot(n,normals[b])<1-1.e-8:continue
                l=j.dot(n,table[b].point)
                if h-l<.00001:continue
                u,v=_range(j,pts[w],n)
                if abs(u-l)<.001 and abs(v-h)<.001:pairs[a,b].add(w)
    walls=set()
    for (a,b),group in pairs.items():
        walls.update(w for w in group for v in group if j.dot(normals[w],normals[v])<-.99 and
               j.dot(normals[w],j.delta(table[v].point,table[w].point))>.00001
               and all(_range(j,pts[b],normals[t])[0]>=j.dot(normals[t],table[t].point)-.001
                       for t in (w,v)))
    return walls


def _plate_groups(j,table,pts,normals,span,axis,links,transverse,skins,rims,fixed,edges):
    # A plate is a local solid, not all cross sections sharing an axis.
    # Partition by the two ends of each transition, then select one physical
    # outer datum per side. A floor need not touch that datum.
    side=transverse-fixed
    near=defaultdict(set)
    walls=defaultdict(set)
    for a in side:
        for w in links[a]-transverse-fixed:
            for b in (links[w]&side)-{a}:
                if j.dot(normals[a],normals[b])<1-1.e-8:continue
                l,h=sorted((span[a][0],span[b][0]))
                if h-l<.00001 or abs(span[w][0]-l)>.001 or abs(span[w][1]-h)>.001:continue
                near[a].add(b)
                walls[a].add(w)
    used=set()
    for seed in sorted(skins-fixed):
        if seed in used:continue
        n=normals[seed]
        level=j.dot(n,table[seed].point)
        border=links[seed]&rims
        back={u for w in border for u in links[w]&skins if j.dot(n,normals[u])< -1+1.e-8}
        if not back:continue
        lower=max(j.dot(n,table[u].point) for u in back)
        if lower>=level-.00001:continue
        group={seed}
        # Find disconnected lands directly through the opposite plate skin.
        # Their projected point must actually land on that finite face.
        for u in side-used-{seed}:
            if j.dot(n,normals[u])<1-1.e-8:continue
            depth=j.dot(n,table[u].point)
            if not lower+.00001<depth<level-.00001:continue
            center=_sample(j,table[u],edges,n)
            if any(_on_face(j,table[b],tuple(v+(j.dot(n,table[b].point)-depth)*d
                         for v,d in zip(center,n)),edges,n) for b in back):
                group.add(u)
        todo=list(group)
        while todo:
            more={u for u in near[todo.pop()]-group if
                  j.dot(n,normals[u])>=1-1.e-8 and
                  lower+.00001<j.dot(n,table[u].point)<=level+.00001}
            group.update(more)
            todo.extend(more)
        if len(group)<2:continue
        used.update(group)
        local={w for t in group for w in walls[t] if len(links[w]&group)>=2}
        yield seed,group,local,border


def proposals(j,snap,pts,edges,model=None,report=None,seams=None,history=None,audit=None,limit=10.,tools=None):
    marks=j.plan(snap.rows,0.,0.,10.,'recessed',vertices=lambda f:pts.get(f.tag,()))
    lettering={t for c in marks if c.kind=='TEXT' and c.eligible for t in c.tags}
    groups=defaultdict(dict)
    for f in snap.rows:
        if f.kind==j.PLANE and len(set(pts[f.tag]))>=3:
            groups[f.body][f.tag]=f
    for body,table in groups.items():
        normals={t:_face_normal(j,f,model) for t,f in table.items()}
        axis=_axis(j,table,pts,edges,normals)
        if axis is None:
            if report:report.row('단차 분류','바디 %s · 길이축 판별 불가'%body)
            if audit is not None:audit.append('바디 %s · 길이축 판별 불가'%body)
            continue
        span={t:_range(j,pts[t],axis) for t in table}
        # The section can be drafted relative to the inferred length
        # axis. Keep the *mutual* parallelism tolerance of the two faces.
        along={t for t,n in normals.items() if j.dot(n,n)>.99 and abs(j.dot(n,axis))<math.sin(math.radians(1.))}
        transverse={t for t,n in normals.items() if abs(j.dot(n,axis))>.9999}
        errors=[]
        fixed={t for t in table if t in lettering or locked(j,snap.refs[t],errors)}
        links=_links(table)
        skins,rims=_guard_plates(j,table,pts,edges,span,axis,normals,along,transverse,links,fixed)
        plates=list(_plate_groups(j,table,pts,normals,span,axis,links,transverse,skins,rims,fixed,edges))
        local=set()
        for ref,group,walls,border in plates:
            local.update(group|walls)
        protected=fixed|skins|rims|local
        main_guard=table,links,normals,protected,(skins|rims)-fixed,pts
        scan={t for t,n in normals.items() if j.dot(n,n)>.99}-protected-transverse
        scan-=_pocket_walls(j,table,pts,normals,links,scan)
        if history is not None:history.capture(j,axis,scan,main_guard)
        count=over=0
        assigned=set()
        excluded={}
        if report and errors:report.row('면 속성 확인 불가','%d면 보호 · %s'%(len(errors),errors[0]))
        jobs=[(r,g,main_guard,False) for r,g in _find_references(j,table,pts,normals,scan,span,axis,links,excluded)]
        for r,g,w,b in plates:
            locked_tags=(protected-g-w-b)|fixed
            plate_guard=table,links,normals,locked_tags,set(),pts
            jobs.append((r,g,plate_guard,True))
            if history is not None:history.capture(j,axis,g,plate_guard)
        for ref,group,guard,is_plate in jobs:
            if report and is_plate:report.row('수직 보강판 기준면','바디 %s · 기준면 %s · 같은 쪽 평행면 %d개'%(body,ref,len(group)-1))
            count+=1
            assigned.update(group)
            # Retain the original top even when all floors are too deep.
            if history is not None:history.register(j,table[ref],guard,[table[t] for t in group])
            if seams is not None:seams.extend(_flush_patches(j,group,ref,guard,span))
            n=normals[ref]
            if tools is not None:
                tools[body,ref]=[table[t] for t in group if t!=ref and
                                 _plane_key(j,table[t],guard)==_plane_key(j,table[ref],guard)]
            count_here=over_here=0
            for t in sorted(group,key=lambda k:(-j.dot(n,table[k].point),k)):
                gap=j.dot(n,j.delta(table[ref].point,table[t].point))
                if .00001<gap<=limit+1.e-7:
                    count_here+=1
                    if report:report.row('단차 후보','바디 %s · 대상 %s → 기준 %s · %.6g mm'%(body,t,ref,gap))
                    yield table[t],table[ref],gap,guard
                elif gap>limit+1.e-7:
                    over+=1
                    over_here+=1
                    excluded[t]='기준 %s까지 %.6g mm · 10 mm 초과'%(ref,gap)
            if report and (count_here or over_here):
                report.row('단차 기준면 선택',
                    '바디 %s · 기준면 %s · 법선 (%.5g, %.5g, %.5g) · 교체 대상 %d면 · 높이 초과 %d면'%(
                        body,ref,*n,count_here,over_here))
        if audit is not None:
            for t in sorted((scan|protected)-assigned-set(excluded)):
                if t in fixed:excluded[t]='각인 또는 속성 보호'
                elif t in skins or t in rims:excluded[t]='수직 보강판 보호'
                elif any(t!=u and j.dot(normals[t],normals[u])>=1-1.e-8 for u in scan):
                    excluded[t]='반대쪽 면 또는 별도 플랜지'
            for t,detail in sorted(excluded.items()):
                audit.append('바디 %s · 면 %s · 경계 중앙 (%.5g, %.5g, %.5g) mm · %s'%(
                    body,t,*j.midpoint(table[t].bounds),detail))
        if report:
            report.row('단차 분류','바디 %s · 길이축 (%.4f, %.4f, %.4f) · 평면 %d · 검색 %d · 보강판 보호 %d면 · 기타 보호 %d면 · 기준면 %d · 높이 초과 %d면'%(
                body,*axis,len(table),len(scan),len(skins|rims),len(fixed),count,over))


def _expected_fill(j,part,snap,f,guard,walls,gap,factor):
    # Exact prism plus triangular wedges for straight full-width ramps.
    # Outside this geometry, no assumption of a rectangular pocket.
    table,links,normals,protected,skins,pts=guard
    n=normals[f.tag]
    if not walls:return None
    others=links[f.tag]-{w.tag for w in walls}
    if any(abs(j.dot(normals[t],n))>1.e-6 for t in others):return None
    try:
        area=j._step_area(part,snap.refs[f.tag],factor)
        for wall in walls:
            c=j.dot(n,normals[wall.tag])
            if abs(c)<1.e-6:continue
            if len(wall.edges)!=4:return None
            # Integrate the projected wall width against remaining depth.
            # For a trapezoid, the lower parallel edge has twice the weight
            # of the upper edge. A rectangle reduces to the usual 1/2.
            sides=defaultdict(set)
            for p in pts[wall.tag]:
                sides[round(j.dot(n,p),5)].add(p)
            if len(sides)!=2 or any(len(v)!=2 for v in sides.values()):return None
            def length(pair):
                d=j.delta(*pair)
                return math.sqrt(j.dot(d,d))
            w0,w1=[length(sides[z]) for z in sorted(sides)]
            area+=(2*w0+w1)/(3*(w0+w1))*c*j._step_area(part,snap.refs[wall.tag],factor)
        return area*gap
    except j.StopRequested:raise
    except Exception:return None


def _plane_key(j,ref,guard):
    n=guard[2][ref.tag]
    return ref.body,tuple(round(x,7) for x in n),round(j.dot(n,ref.point),5)


def _grouped(j,choices):
    # Body and actual NX tool tag both matter. Parallel wings may even
    # have the same plane equation, but are independent transactions.
    groups={}
    for f,ref,gap,guard in choices:
        k=f.body,ref.tag
        if k not in groups:groups[k]=(ref,guard,[])
        groups[k][2].append((f,gap,_risers(j,f,ref,guard)))
    return list(groups.values())


def _next_batch(j,groups,seen,blocked,single_only,factories,heal,alternatives):
    for ref,guard,items in groups:
        pts=guard[-1]
        pkey=_plane_key(j,ref,guard)
        available=[x for x in items if signature(x[0],pts) not in blocked]
        if not available:continue
        remaining=[x for x in available if (pkey,signature(x[0],pts)) not in single_only]
        attempts=([remaining] if len(remaining)>1 else [])+[[x] for x in available]
        for batch in attempts:
            multi=len(batch)>1
            # Each retry uses live NX faces. Only numerical keys survive
            # a rolled-back feature. Never reuse an old face object.
            old=tuple(sorted(signature(x[0],pts) for x in batch))
            routes=[(name,make,False) for name,make in factories]
            if any(w for f,g,w in batch):
                routes.extend((name,make,True) for name,make in factories)
                if not multi or not any(callable(make) for name,make in factories):
                    if all(w for f,g,w in batch):
                        routes.append(('Delete Face + Heal',heal,True))
            for name,make,include in routes:
                if not callable(make):continue
                tools=[ref]
                if not include and any(g>0 for f,g,w in batch):
                    # Only alternate trimmed portions of the SAME datum.
                    # Use the nearest one to avoid retrying a distant patch.
                    other=alternatives.get((ref.body,ref.tag),())
                    if other:
                        def distance(d):
                            mid=j.midpoint(d.bounds)
                            return min(sum(u*u for u in j.delta(mid,j.midpoint(c.bounds))) for c,g,w in batch)
                        tools.append(min(other,key=lambda f:(distance(f),signature(f,pts))))
                for tool in tools:
                    key=(pkey,old,(name,signature(tool,pts)),include)
                    if key not in seen:
                        return tool,guard,batch,key,name,make,include
            if multi:
                single_only.update((pkey,sig) for sig in old)
    return None


def _on_face(j,face,point,edges,n):
    # Check a point on the projected trim, not just the broad 3D box
    # of an L-shaped face spanning several separate recesses.
    if not all(face.bounds[i]-.001<=point[i]<=face.bounds[i+3]+.001 for i in range(3)):
        return False
    segments=_linear_boundary(j,face,edges)
    if not segments:return True
    drop=max(range(3),key=lambda i:abs(n[i]))
    a,b=(i for i in range(3) if i!=drop)
    inside=False
    for v,w in segments:
        x,y=v[a]-point[a],v[b]-point[b]
        u,h=w[a]-point[a],w[b]-point[b]
        cross=x*h-y*u
        if (abs(cross)<=.0001*math.hypot(u-x,h-y) and min(x,u)<=.0001 and
                max(x,u)>=-.0001 and min(y,h)<=.0001 and max(y,h)>=-.0001):
            return True
        if (y>0)!=(h>0) and cross/(h-y)>0:inside=not inside
    return inside


def _sample(j,f,edges,n):
    center=j.midpoint(f.bounds)
    offset=j.dot(n,j.delta(f.point,center))
    center=tuple(v+offset*k for v,k in zip(center,n))
    if _on_face(j,f,center,edges,n):return center
    # A concave cap can have its center outside the material. Walk
    # slightly inside a long edge to get a representative trim point.
    for a,b in sorted(_linear_boundary(j,f,edges),key=lambda ab:sum(x*x for x in j.delta(*ab)),reverse=True):
        tangent=j.unit(_cross(j.delta(b,a),n))
        for sign in (1,-1):
            mid=tuple(.5*(u+v)+sign*.002*w for u,v,w in zip(a,b,tangent))
            if _on_face(j,f,mid,edges,n):return mid
    return center


def _verify_batch(j,batch,ref,guard,edges,before,after,expected,factor,model):
    ap,ae=geometry(j,after,factor)
    if before.bodies!=after.bodies or before.sheet_count!=after.sheet_count:
        raise _UnsafePlate('바디 구성 변경')
    flush=all(gap==0. for f,gap,walls in batch)
    if before.volume is None or after.volume is None:raise ValueError('체적 검사 불가')
    if flush:
        if len(after.rows)>=len(before.rows) or not math.isclose(before.volume,after.volume,rel_tol=1.e-8,abs_tol=.0001):
            raise ValueError('동일 평면의 분할선 병합 실패 또는 체적 변화')
    elif after.volume<=before.volume:raise ValueError('채움 체적 증가 확인 실패')
    inventory=Counter(signature(x,ap) for x in after.rows)
    if Counter((x.body,j.cylinder_id(x)) for x in before.rows if x.kind==j.CYL)-Counter(
            (x.body,j.cylinder_id(x)) for x in after.rows if x.kind==j.CYL):
        raise _UnsafePlate('다른 원통면 소실')
    caps=[f for f,gap,walls in batch]
    _check_protection(j,caps,ref,guard,edges,after,ae,inventory)
    pts=guard[-1]
    n=guard[2][ref.tag]
    result=[x for x in after.rows if x.body==ref.body and x.kind==j.PLANE
            and j.parallel(x.direction,n) and abs(j.dot(j.delta(x.point,ref.point),n))<.001
            and j.dot(_face_normal(j,x,model),n)>1-1.e-8]
    found=set()
    for f,gap,walls in batch+[(ref,0,[])]:
        if gap:
            if signature(f,pts) in inventory:raise ValueError('원래 단차면 잔존 · 면 %s'%f.tag)
            if any(signature(w,pts) in inventory for w in walls):
                raise ValueError('단차벽 잔존 · 바닥과 단차벽 재검토')
        center=_sample(j,f,edges,n)
        probe=tuple(u+gap*v for u,v in zip(center,n))
        hits=[x for x in result if _on_face(j,x,probe,ae,n)]
        if not hits:raise ValueError('기준면 도달 확인 실패 · 면 %s'%f.tag)
        found.update(x.tag for x in hits)
    actual=after.volume-before.volume
    if expected is not None and abs(actual-expected)>max(.01,.001*expected):
        raise ValueError('채움 체적 불일치 · 예상 %.8g / 실제 %.8g mm³'%(expected,actual))
    # A physical rib or a >10 mm recess can separate coplanar regions.
    # Only shared seams are redundant. Never bridge a gap to force one face.
    neighbours=_links({x.tag:x for x in result})
    split=any(neighbours[t] for t in found)
    if flush and (len(found)!=1 or split):
        raise ValueError('같은 평면에 맞닿은 분할선 잔존')
    return len(found),split


class _DatumHistory:
    """Only keep numbers between edits. A new tag does not imply a new plane."""
    def __init__(self):
        self.axis={}
        self.original=defaultdict(list)
        self.strips=defaultdict(list)
        self.revisions=Counter()
        self.added=set()

    def capture(self,j,axis,along,guard):
        table,_,normals,protected,_,pts=guard
        for t in along-protected:
            f=table[t]
            self.axis[f.body]=axis
            self.original[_plane_key(j,f,guard)].append(tuple(pts[t]))

    def register(self,j,ref,guard,targets):
        key=_plane_key(j,ref,guard)
        axis=self.axis[ref.body]
        n=guard[2][ref.tag]
        w=j.unit(_cross(axis,n))
        if abs(j.dot(axis,n))>.9999:
            w=j.unit(_cross(min(((1,0,0),(0,1,0),(0,0,1)),key=lambda d:abs(j.dot(d,n))),n))
        extent=_range(j,[p for f in targets for p in guard[-1][f.tag]],w)
        self.strips[ref.body].append((key,w,extent))

    def qualify(self,j,groups,initial,report):
        allowed=[]
        holds={}
        for ref,guard,items in groups:
            key=_plane_key(j,ref,guard)
            targets=[ref]+[f for f,gap,walls in items]
            if not initial and not any(key==old for old,w,band in self.strips[ref.body]):
                # Opposite-side stock removal may have hidden a whole flange
                # in the initial grouping. Require an actual pre-edit land,
                # and never move a previously assigned strip to a new level.
                detail=self._new_plane(j,key,ref,guard,targets)
                if detail:
                    holds[key,ref.tag]=detail
                    continue
                self.register(j,ref,guard,targets)
                self.added.add(key)
                report.row('단차 기준면 추가','바디 %s · 면 %s · 원래 형상에 있던 별도 기준면 확인'%(
                    ref.body,ref.tag))
            allowed.append((ref,guard,items))
        return allowed,holds

    def _new_plane(self,j,key,ref,guard,targets):
        if not self.revisions[ref.body] or key not in self.original:
            return '정리 전 형상에서 보호되지 않은 기준면 확인 불가'
        n=guard[2][ref.tag]
        pts=guard[-1]
        axis=self.axis[ref.body]
        across=j.unit(_cross(axis,n))
        if not any(all(_overlap(_range(j,old,d),_range(j,pts[ref.tag],d))>.00001
                       for d in (axis,across)) for old in self.original[key]):
            return '원래 기준면과 폭 또는 길이 구간 불일치'
        for old,w,band in self.strips[ref.body]:
            if j.dot(old[1],n)<1-1.e-7:continue
            if any(_overlap(band,_range(j,pts[f.tag],w))>=-.00001 for f in targets):
                return '같은 플랜지의 최초 기준 높이 유지'
        return ''


class _Attempts:
    """A rejection expires only after a verified edit of that same solid."""
    def __init__(self):
        self.seen=set()
        self.blocked=set()
        self.single_only=set()
        self.failure={}
        self.alternatives={}

    def pick(self,j,groups,factories,heal):
        return _next_batch(j,groups,self.seen,self.blocked,self.single_only,factories,heal,self.alternatives)

    def reject(self,key,revision,exc,detail):
        plane,signatures,_,_=key
        for sig in signatures:
            self.failure[plane,sig]=(revision,detail)
        if isinstance(exc,_UnsafePlate) and len(signatures)==1:self.blocked.add(signatures[0])

    def refresh(self,j,groups,revisions):
        # Finish the other targets first. Undo and face renumbering do
        # not advance revisions. No progress => no additional pass.
        changed=set()
        for ref,guard,items in groups:
            key=_plane_key(j,ref,guard)
            for f,gap,walls in items:
                failed=self.failure.get((key,signature(f,guard[-1])))
                if failed and failed[0]<revisions[ref.body]:
                    changed.add(ref.body)
        if changed:
            self.seen={k for k in self.seen if k[0][0] not in changed}
            self.blocked={s for s in self.blocked if s[0] not in changed}
            self.single_only={k for k in self.single_only if k[0][0] not in changed}
            self.failure={k:v for k,v in self.failure.items() if k[0][0] not in changed}
        return changed

    def unresolved(self,j,report,groups,holds,flush):
        reasons=Counter()
        for ref,guard,items in groups:
            plane=_plane_key(j,ref,guard)
            for f,gap,walls in items:
                failure=self.failure.get((plane,signature(f,guard[-1])))
                detail=holds.get((plane,ref.tag)) or (failure[1] if failure else '사용 가능한 교체 경로 없음')
                method='동일 평면 병합' if flush else '평행면 교체'
                c=j.Candidate('LEVEL',[f],gap,max(10.,gap),method)
                report.row('분할선 보류' if flush else '단차 잔여면',
                    '대상 %s → 기준 %s · %.6g mm · %s'%(f.tag,ref.tag,gap,detail),c)
                reasons[detail]+=1
        return reasons


# Chamfers are edited on the promoted part only. A promoted solid can lose
# all original feature history, so test the support geometry as well.
def _chamfer_label(model,tag):
    try:
        ids=model.AskFaceFeats(tag)
        if len(ids)==1 and isinstance(ids[0],(list,tuple)):ids=ids[0]
        for ident in ids:
            kind=str(model.AskFeatType(ident)).upper()
            if 'CHAMFER' in kind or '모따기' in kind:return True
    except Exception:pass
    return False


def _bevels(j,snap,pts,edges,model):
    from itertools import combinations
    table={f.tag:f for f in snap.rows}
    normal={t:_face_normal(j,f,model) for t,f in table.items() if f.kind==j.PLANE}
    links=_links(table)
    found=[]
    for tag,f in table.items():
        if f.kind not in (j.PLANE,j.CONE):continue
        nbr=[table[u] for u in sorted(links[tag]) if table[u].body==f.body]
        planes=[g for g in nbr if g.kind==j.PLANE]
        if f.kind==j.CONE:
            # A rim chamfer needs a matching cylinder AND a transverse seat.
            # An isolated tapered end is not a rim chamfer.
            axis=j.unit(f.direction)
            barrel=next((g for g in nbr if g.kind==j.CYL and j.parallel(axis,g.direction)
                         and j.dot(_cross(j.delta(g.point,f.point),axis),_cross(j.delta(g.point,f.point),axis))<1.e-8),None)
            seat=next((g for g in planes if j.parallel(normal[g.tag],axis)),None)
            if seat and barrel and not any(g.kind==j.CYL and not j.parallel(g.direction,axis) for g in nbr):
                found.append((0,0.,f,(seat,barrel),1,'원형 모따기'))
            continue
        if len(planes)<2 or len(set(pts[tag]))<3:continue
        n=normal[tag]
        best=None
        for x,y in combinations(planes,2):
            u,v=normal[x.tag],normal[y.tag]
            cosine=j.dot(u,v)
            if abs(cosine)>.999999:continue
            line=j.unit(_cross(u,v))
            # Two separate boundary lines on the supports must run along
            # their common intersection. A thickness ramp has parallel lands.
            if abs(j.dot(n,line))>1.e-5:continue
            if min(j.dot(n,u)-cosine*j.dot(n,v),j.dot(n,v)-cosine*j.dot(n,u))<=1.e-6:continue
            def side(face):
                for e in sorted(set(f.edges).intersection(face.edges)):
                    pair=edges.get(e,())
                    if len(pair)==2 and abs(j.dot(j.unit(j.delta(*pair)),line))>1.-1.e-7:return pair[0]
            a,b=side(x),side(y)
            if a is None or b is None:continue
            dx=j.dot(j.delta(a,b),u);dy=j.dot(j.delta(b,a),v)
            if dx*dy<=0 or min(abs(dx),abs(dy))<1.e-6:continue
            width=max(abs(dx),abs(dy))/math.sqrt(1-cosine*cosine)
            if best is None or width<best[0]:best=(width,(x,y),1 if dx>0 else -1)
        named=_chamfer_label(model,tag)
        if best is None:
            if len(planes)==3 and len(f.edges)==3:
                u,v,w=(normal[g.tag] for g in planes)
                orthogonal=max(abs(j.dot(a,b)) for a,b in combinations((u,v,w),2))<1.e-5
                if named or (orthogonal and min(j.dot(n,h) for h in (u,v,w))>1.e-5):
                    found.append((0 if named else 1,0.,f,tuple(planes),0,'꼭짓점 모따기'))
            continue
        width,supports,sign=best
        if not named:
            # Protect actual sheet-like webs. Opposite skins overlap in both
            # in-plane directions. Opposing corner cuts usually do not.
            along=j.unit(_cross(*(normal[p.tag] for p in supports)))
            across=_cross(n,along)
            if any(g.body==f.body and j.dot(normal[t],n)<-.999999 and
                   j.dot(n,j.delta(f.point,g.point))>1.e-5 and
                   all(_overlap(_range(j,pts[t],axis),_range(j,pts[tag],axis))>1.e-5 for axis in (along,across))
                   for t,g in table.items() if t in normal):
                continue
        rank=0 if named else (1 if abs(j.dot(*(normal[v.tag] for v in supports)))<1.e-5 else 2)
        found.append((rank,width,f,supports,sign,'NX Chamfer' if named else '평면 모따기'))
    # The remaining tip of a flange may itself look like a wider bevel.
    # Never consume a supporting face of an earlier candidate in the same pass.
    keep=[];selected=set();supports=set()
    for row in sorted(found,key=lambda item:(item[0],item[1],item[2].tag)):
        t=row[2].tag;near={f.tag for f in row[3]}
        if t in supports or near.intersection(selected):continue
        keep.append(row);selected.add(t);supports.update(near)
    return keep


def _supports_remain(j,face,after):
    for g in after.rows:
        if face.body!=g.body or face.kind!=g.kind:continue
        if face.kind==j.CYL:
            if j.cylinder_id(g)==j.cylinder_id(face):return True
        elif (j.parallel(g.direction,face.direction) and
              abs(j.dot(j.delta(g.point,face.point),j.unit(face.direction)))<1.e-5):return True
    return False


def _clear_chamfers(j,run):
    blocked=set()
    done=0
    while True:
        j.pulse(run.report,'모따기 제거 · %d면 완료'%done,force=True)
        before=run.now
        try:
            pts,edges=geometry(j,before,run.factor)
            choices=_bevels(j,before,pts,edges,run.model)
        except j.StopRequested:raise
        except Exception as exc:
            run.report.row('모따기 탐색 중단',j.one_line(exc))
            return done,-1
        pick=next((x for x in choices if signature(x[2],pts) not in blocked),None)
        if not pick:return done,len(choices)
        _,width,f,supports,sign,kind=pick
        key=signature(f,pts)
        mark=run.session.SetUndoMark(j.NXOpen.Session.MarkVisibility.Invisible,'Rail chamfer')
        try:
            candidate=j.Candidate('CHAMFER',[f],width,1.e300,kind)
            warning=j.delete_faces(run.part,before,[candidate],False,0.,run.factor)
            if warning:raise ValueError(warning)
            after=run.snapshot('모따기 제거 검증')
            ap,_=geometry(j,after,run.factor)
            if (after.bodies!=before.bodies or after.sheet_count!=before.sheet_count or
                len(after.rows)>=len(before.rows) or any(signature(g,ap)==key for g in after.rows)):
                raise ValueError('모따기 제거 또는 바디 구성 확인 실패')
            if not all(_supports_remain(j,face,after) for face in supports):
                raise ValueError('인접 기준면 소실')
            if after.volume is None or before.volume is None or not 0<after.volume<float('inf'):
                raise ValueError('솔리드 체적 확인 실패')
            dv=after.volume-before.volume
            if not math.isfinite(dv) or (sign and sign*dv<=0):
                raise ValueError('모따기 복원 체적 방향 불일치')
        except j.StopRequested:
            run.session.UndoToMark(mark,None);raise
        except Exception as exc:
            run.session.UndoToMark(mark,None)
            restored=run.snapshot('모따기 복구 확인')
            rp,_=geometry(j,restored,run.factor)
            if (restored.bodies!=before.bodies or restored.sheet_count!=before.sheet_count or
                Counter(signature(g,rp) for g in restored.rows)!=Counter(signature(g,pts) for g in before.rows) or
                (before.volume is not None and (restored.volume is None or not math.isclose(
                    restored.volume,before.volume,rel_tol=1.e-7,abs_tol=1.e-5)))):
                raise RuntimeError('모따기 복구 확인 실패 · 저장 중지') from exc
            run.now=restored
            blocked.add(key)
            run.report.row('모따기 복구','면 %s · %s'%(f.tag,j.one_line(exc)))
        else:
            done+=1
            run.now=after
            run.count['CHAMFER']+=1
            run.report.row('모따기 제거','%s · 면 %s · Delete Face + Heal · 체적 %+.9g mm³'%(kind,f.tag,dv))
            if hasattr(run.report,'item'):
                run.report.item['changes'].append(dict(kind='CHAMFER',profile='CHAMFER',size=width,
                    center=candidate.center,bounds=candidate.bounds,result='applied'))
        finally:run.session.DeleteUndoMark(mark,None)


def _chamfer_runner(j,base):
    class ChamferFinish(base):
        def process(self,preview):
            status,msg=super().process(preview)
            if preview or self.preview or (status=='error' and not self.count['fail']):return status,msg
            if status=='error':self.now=self.snapshot('모따기 재검사')
            done,left=_clear_chamfers(j,self)
            summary='모따기 %d면 제거 · '%done+('잔여 후보 %d면'%left if left>=0 else '잔여 확인 실패')
            self.report.row('모따기 결과',summary)
            if done and status=='unchanged':status,msg='ok',''
            if done and status=='error':status='partial'
            if left and status in ('ok','unchanged'):status='partial'
            msg=summary+(' · '+msg if msg else '')
            if done and hasattr(self,'_replace_pass'):
                self.report.row('단차 순서','2차 · 모따기 제거 후 현재 형상 재검사')
                self.now=self.snapshot('모따기 제거 후 현재 기준면 재검색')
                return self._replace_pass(status,msg)
            return status,msg
    return ChamferFinish


def _post_runner(j,all_parallel=False):
    limit=1.e300 if all_parallel else 10.
    class Finish(j.Runner):
        def process(self,preview):
            status,msg=super().process(preview)
            if preview:return status,msg
            self.report.row('단차 순서','1차 · 모따기 제거 전 원래 기준면으로 Replace Face')
            return self._replace_pass(status,msg)
        def _replace_pass(self,status,msg):
            if status=='error':
                if not self.count['fail']:return status,msg
                self.report.row('전처리 실패 후 단차 검사',msg)
                self.now=self.snapshot('전처리 복구 후 단차 재검사')
                msg='홀·블렌드·음각 처리 실패'
            if status=='unchanged' and '모따기' not in msg:msg='홀·블렌드·음각 변경 없음'
            self.report.row('플랜지 단차 검사','플랜지 외측·내측 및 수직 보강판 양쪽 · 평행면 일괄 교체 · '+('높이 제한 없음' if all_parallel else '10 mm 이내'))
            history=_DatumHistory()
            attempts=_Attempts()
            done=failed=restored_count=healed=commits=multi_count=merged=0
            initial=None
            seam_pending=rescans=rescued=discovered=0
            reason=''
            features=getattr(self.part,'Features',None)
            factories=[('Replace Face',getattr(features,'CreateReplaceFaceBuilder',None)),
                       ('UF Replace Face',getattr(self.model,'CreateReplaceFace',None))]
            heal=getattr(features,'CreateDeleteFaceBuilder',None)
            while True:
                j.pulse(self.report,'플랜지 단차 검사',force=True)
                before=self.now
                try:
                    pts,edges=geometry(j,before,self.factor)
                    seams=[]
                    audit=[]
                    first=initial is None
                    attempts.alternatives.clear()
                    choices=list(proposals(j,before,pts,edges,self.model,
                                           self.report if first else None,seams,history if first else None,audit,limit,attempts.alternatives))
                    groups=_grouped(j,choices)
                    eligible,holds=history.qualify(j,groups,first,self.report)
                    flush_groups,seam_holds=history.qualify(j,seams,first,self.report)
                    if first:
                        initial=len(choices)
                        self.report.row('플랜지 단차 후보','교체 대상 %d면 · 기준면 %d개'%(initial,len(groups)))
                        for r,gd,items in groups:
                            self.report.row('평행면 묶음','바디 %s · 기준면 %s · 대상 %d면 · 간격 %s mm'%(
                                r.body,r.tag,len(items),', '.join('%.6g'%g for f,g,w in items)))
                    pick=attempts.pick(j,eligible,factories,heal)
                    if not pick and flush_groups:
                        pick=attempts.pick(j,flush_groups,factories,None)
                    if not pick:
                        changed=attempts.refresh(j,eligible+flush_groups,history.revisions)
                        if changed:
                            rescans+=1
                            self.report.row('단차 재검사','%d차 재검사 · 누적 채움 %d면 · 현재 후보 %d면 · 형상이 바뀐 바디 %s'%(
                                rescans,done,len(choices),', '.join(map(str,sorted(changed)))))
                            self.now=self.snapshot('편집된 솔리드에서 평행면 재검사')
                            continue
                except j.StopRequested:raise
                except Exception as exc:
                    reason=j.one_line(exc)
                    self.report.row('단차 판정 보류',reason)
                    failed=None
                    break
                if not pick:
                    for detail in audit:self.report.row('최종 평행면 제외',detail)
                    failed=len(choices)
                    seam_pending=sum(len(v) for r,gd,v in seams)
                    reasons=attempts.unresolved(j,self.report,groups,holds,False)
                    reasons.update(attempts.unresolved(j,self.report,seams,seam_holds,True))
                    if reasons:
                        reason=reasons.most_common(1)[0][0]
                        for why,n in reasons.most_common():
                            self.report.row('단차 보류 사유','%d면 · %s'%(n,why))
                    break
                ref,guard,batch,key,name,create,include=pick
                attempts.seen.add(key)
                floors=[f for f,g,w in batch]
                extra={v.tag:v for f,g,w in batch for v in w} if include else {}
                scope=floors+list(extra.values())
                method=name+(' 일괄' if len(batch)>1 else '')+(' · 단차벽 %d면 포함'%len(extra) if include else '')
                flush=all(g==0. for f,g,w in batch)
                if flush:method+=' · 동일 평면 병합'
                desc='%s · 바디 %s · 기준면 %s · 평행면 %d개'%(method,ref.body,ref.tag,len(batch))
                amounts=[_expected_fill(j,self.part,before,f,guard,w,g,self.factor) for f,g,w in batch]
                expected=None if None in amounts else sum(amounts)
                mark=self.session.SetUndoMark(j.NXOpen.Session.MarkVisibility.Invisible,'Flange Replace Face')
                try:
                    if name=='Delete Face + Heal':
                        bundle=j.Candidate('LEVEL',scope,max(g for f,g,w in batch),limit,method)
                        notice=j.delete_faces(self.part,before,[bundle],False,10.,self.factor)
                    else:
                        notice=_replace_with_datum(j,self.part,before,[x.tag for x in scope],ref.tag,create,
                                                  name=='UF Replace Face')
                    if notice:
                        if name=='Delete Face + Heal':raise ValueError(notice)
                        self.report.row('단차 피처 경고',desc+' · '+j.one_line(notice))
                    after=self.snapshot('공통 평면 및 보강판 검사')
                    result_faces,split=_verify_batch(j,batch,ref,guard,edges,before,after,expected,self.factor,self.model)
                except j.StopRequested:
                    self.session.UndoToMark(mark,None);raise
                except Exception as exc:
                    self.session.UndoToMark(mark,None)
                    restored=self.snapshot('단차 복구 확인')
                    rp,_=geometry(j,restored,self.factor)
                    if (Counter(signature(x,rp) for x in restored.rows)!=Counter(signature(x,pts) for x in before.rows)
                            or restored.bodies!=before.bodies or restored.sheet_count!=before.sheet_count
                            or (before.volume is not None and (restored.volume is None or
                                not math.isclose(restored.volume,before.volume,rel_tol=1.e-7,abs_tol=1.e-5)))):
                        raise RuntimeError('단차 복구 확인 실패 · 저장 중지')
                    self.now=restored
                    restored_count+=1
                    detail=j.one_line(exc)
                    attempts.reject(key,history.revisions[ref.body],exc,detail)
                    self.report.row('단차 실행 취소',desc+' · 대상 '+', '.join(str(f.tag) for f in floors)+' · '+detail)
                else:
                    self.now=after
                    history.revisions[ref.body]+=1
                    if flush:merged+=len(batch)
                    else:
                        done+=len(batch)
                        if rescans:rescued+=len(batch)
                        if key[0] in history.added:discovered+=len(batch)
                    commits+=1
                    if name=='Delete Face + Heal':healed+=len(batch)
                    elif len(batch)>1:multi_count+=1
                    self.report.row('공통 평면 확인' if split else '기준면 통합',desc+' · 기준 평면 1개 · 확인한 면 %d개 · 체적 %+.8g mm³'%(
                        result_faces,after.volume-before.volume))
                    if split:self.report.row('분할선 확인','기준면 위에 맞닿은 면이 남아 다시 검사합니다.')
                    for f,gap,walls in batch:
                        c=j.Candidate('LEVEL',[f],gap,max(10.,gap),method)
                        c.profile='STEPDOWN'
                        self.record(c,'처리','대상 %s → 기준 %s · %.6g mm · 편집 %d'%(f.tag,ref.tag,gap,commits))
                finally:
                    self.session.DeleteUndoMark(mark,None)
            pending=failed is None or failed>0 or seam_pending>0
            rest='확인 불가' if failed is None else '%d면'%failed
            summary=('최초 단차 후보 %d면 · 채움 %d면 · 최종 잔여 후보 %s · 재검사 %d회 · 재검사 후 추가 채움 %d면 · 신규 기준면 채움 %d면'
                     ' · 일괄 교체 %d회 · 총 편집 %d회 · 분할선 병합 %d면 · 분할선 보류 %d면 · 복구 %d회 · Heal %d면')%(
                initial or 0,done,rest,rescans,rescued,discovered,multi_count,commits,merged,seam_pending,restored_count,healed)
            if pending and reason:summary+=' · '+reason[:140]
            self.report.row('단차 결과',summary)
            self.report.row('정리 후 최종 형상',self.now.brief())
            if status=='error' and not (done or merged):return 'error',summary+' · '+msg
            if done or merged or pending:
                return ('partial' if pending or status in ('error','partial') else 'ok'),summary+' · '+msg
            return status,summary+' · '+msg
    return Finish


def main(journal=None):
    path = os.environ['NX_IDEALIZE_JOB']
    with open(path, 'rb') as stream:
        raw = stream.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != os.environ.get('LONG_SELECTION_SHA256'):
        raise ValueError('부품 선택 정보가 변경되었습니다.')
    request = json.loads(raw.decode('utf-8-sig'))
    mode = request.get('selection')
    catalog = mode == 'catalog'
    sources = request.get('inputs', [request['input']])
    if (mode is None and ('inputs' in request or request.get('pool_role') or request['workers'] != 1)):
        raise ValueError('단일 작업 설정이 올바르지 않습니다.')
    if mode is not None and (mode not in ('catalog', 'checked') or not isinstance(sources, list) or not sources
            or request['input'] != sources[0] or request['workers'] != 1 or request['exclude_text']
            or request['preview'] is not catalog or request.get('pool_role')
            or (catalog and (request['promote'] or sources != [request['assembly']]))):
        raise ValueError('부품 목록 또는 이상화 설정이 올바르지 않습니다.')

    if journal is None:
        source = os.path.join(os.path.dirname(path), 'NX_Assy_37.py')
        journal = _load(source, 'longeron_assy37')

    allowed = {os.path.normcase(os.path.abspath(s)) for s in sources}
    original_node = journal.process_node
    original_queue = journal.queue_children
    original_runner = journal.Runner
    original_load = journal.load_job
    def load_for_flange(job):
        # The pinned validator expects a positive field. Clear the temporary
        # value immediately, before processing a chamfer-only selection.
        if (not job.get('preview')
                and all(job.get(k)==0 for k in ('hole_mm','blend_mm','engraving_mm','step_mm'))):
            checked=original_load(dict(job,step_mm=10.))
            checked['step_mm']=0.
            return checked
        return original_load(job)

    if catalog:
        original_children = journal.list_child_rows

    def scoped_node(job, report, state, *api):
        if job['preview'] is not catalog or job['inputs'] != sources:
            raise ValueError('작업 중 선택한 부품이 변경되었습니다.')
        if not catalog:
            if os.path.normcase(job['input']) not in allowed:
                raise ValueError('선택하지 않은 부품입니다. ' + job['input'])
            if state['batch'] is None:
                # A single explicit input also needs a summary row and a saved
                # unchanged part. Multi-input jobs already have a PartBatch.
                original_queue(job, report, state, [])
        return original_node(job, report, state, *api)

    try:
        if mode:
            journal.process_node = scoped_node
        if catalog:
            journal.Runner = CatalogRunner
            journal.list_child_rows = lambda uf, work, report: _catalog_children(
                journal, original_children, uf, work, report)
        if mode == 'checked':
            # NX can read references needed for a selected subassembly, but
            # only the explicit source list may schedule actual CAD edits.
            journal.queue_children = lambda job, report, state, children: None
        if request.get('step_mm') != 0 or request.get('engraving_mode') != 'recessed':
            raise ValueError('3.7 recessed engraving mode required')
        if not catalog and not request.get('preview'):
            journal.load_job=load_for_flange
            journal._CHANGE_KINDS['CHAMFER']=8
            if request.get('flange_replace_mm')==10:
                journal.Runner=_post_runner(journal,request.get('flange_all_parallel') is True)
            journal.Runner=_chamfer_runner(journal,journal.Runner)
        journal.main()
    finally:
        if catalog:
            journal.list_child_rows = original_children
        journal.Runner = original_runner
        journal.load_job = original_load
        journal.queue_children = original_queue
        journal.process_node = original_node
    with open(path + '.selection', 'x', encoding='ascii') as stream:
        stream.write(digest)


if __name__ == '__main__':
    main()
