# -*- coding: utf-8 -*-
"""Panel Lab | NX 2007 Python journal.

Core planner, topology checks, edit/undo runner and native promotion helpers
adapted from the supplied NX ASSY Idealizer 3.7.7. This journal handles a
single panel only. The host owns the build, review, split and FEM stages.
"""
from __future__ import print_function
import base64
import collections
import csv
import io
import math
import os
import re
import shutil
import time
import traceback
import uuid

DEFAULT_HOLE_MM = 25.0
DEFAULT_BLEND_MM = 25.0
DEFAULT_ENGRAVING_MM = 0.6
TAU = 2.0 * math.pi
EPS = 0.0001                 # geometric comparisons, mm
ANGLE_EPS = 0.0001           # radians
CYL, CONE, PLANE = 16, 17, 22

Surface = collections.namedtuple(
    'Surface', 'tag body kind point direction bounds radius sign span edges blend_radius')


class StopRequested(Exception):
    """Cooperative cancellation. Never interrupt a native NX call or final copy."""


def pulse(report, stage, done=None, total=0, unit='개', force=False):
    mon = getattr(report,'monitor',None)
    if mon is not None:
        mon.update(stage,done,total,unit,force)


def delta(a, b):
    return tuple(x-y for x, y in zip(a, b))


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def unit(v):
    n = math.sqrt(dot(v, v))
    return tuple(x/n for x in v) if n > 1.e-14 else (0., 0., 0.)


def parallel(a, b):
    return abs(dot(unit(a), unit(b))) >= 1.0 - 1.e-8


def coaxial(a, b):
    if not parallel(a.direction, b.direction):
        return False
    axis = unit(a.direction)
    d = delta(b.point, a.point)
    s = dot(axis, d)
    return sum((x - s*y)**2 for x, y in zip(d, axis)) <= EPS**2


def components(tags, links, compatible, report=None, stage='연결 면 검사'):
    seen = 0
    waiting = set(tags)
    for initial in sorted(waiting):
        if initial not in waiting:
            continue
        waiting.remove(initial)
        group, todo = {initial}, [initial]
        while todo:
            if not seen % 128:
                pulse(report,stage,seen,len(tags),'면')
            t = todo.pop()
            seen += 1
            for k in links[t].intersection(waiting):
                if compatible(t, k):
                    group.add(k)
                    waiting.remove(k)
                    todo.append(k)
        yield group


def midpoint(bounds):
    return tuple((a+b)*0.5 for a, b in zip(bounds[:3], bounds[3:]))


def anchor(face):
    p = midpoint(face.bounds)
    if face.kind == CYL:
        d = unit(face.direction)
        along = dot(delta(p, face.point), d)
        return tuple(x + along*y for x, y in zip(face.point, d))
    return p


def cylinder_id(f):
    # Axis line and radius, independent of a particular NX face tag or trim.
    d = unit(f.direction)
    i = max(range(3), key=lambda j: abs(d[j]))
    if d[i] < 0:
        d = tuple(-x for x in d)
    p = tuple(x-dot(f.point, d)*y for x, y in zip(f.point, d))
    return (f.sign, round(f.radius, 5), tuple(round(x, 6) for x in d),
            tuple(round(x, 4) for x in p))


class Candidate(object):
    def __init__(self, kind, faces, size, limit, method, block=''):
        fs = sorted(faces, key=lambda x: x.tag)
        self.kind, self.tags = kind, tuple(f.tag for f in fs)
        self.body, self.size = fs[0].body, size
        self.method = method
        self.bounds = combined_box(fs)
        self.reason = block or ('처리 해제' if limit == 0 else
                                ('설정 상한 초과' if size > limit + 1.e-7 else ''))
        self.eligible = not self.reason
        seeds = [f for f in fs if f.kind == CYL] or fs
        self.center = tuple(sum(p)/len(seeds) for p in zip(*(anchor(f) for f in seeds)))
        if kind == 'HOLE':
            length = sum(abs(a)*(max(f.bounds[i+3] for f in fs)-min(f.bounds[i] for f in fs))
                         for i, a in enumerate(unit(seeds[0].direction)))
            self.max_fill = math.pi*(size/2.)**2*length
        # Used to locate the same feature when a failed operation has retagged NX faces.
        self.key = (self.body, self.kind, round(size, 5),
                    tuple(round(x, 3) for x in self.center),
                    tuple(sorted(set(cylinder_id(f) for f in fs if f.kind == CYL))))


def tangent_fillet(f, neighbors):
    # A short cylindrical arc between two nonparallel tangent planes.
    # Specifically excludes a half-round slot end and a circular boss.
    if f.kind != CYL or f.radius <= EPS or f.span is None:
        return False
    if not ANGLE_EPS < f.span < math.pi - ANGLE_EPS:
        return False
    normals = []
    for p in neighbors:
        if p.kind != PLANE:
            continue
        normal = unit(p.direction)
        if abs(dot(normal, unit(f.direction))) > 1.e-5:
            continue
        if abs(abs(dot(normal, delta(p.point, f.point))) - f.radius) > EPS:
            continue
        if any(abs(dot(normal, n)) < 1.0-1.e-6 for n in normals):
            return True
        normals.append(normal)
    return False


def combined_box(faces):
    return (tuple(min(f.bounds[j] for f in faces) for j in range(3)) +
            tuple(max(f.bounds[j] for f in faces) for j in range(3, 6)))


def extent(box):
    return tuple(max(0., b-a) for a, b in zip(box[:3], box[3:]))


def marking_candidates(rows, table, links, incidence, depth, mode, normal_at=None, report=None):
    """Conservative topology filter. No use of feature names, font data or OCR.

    A glyph cap is a shallow parallel offset inside a larger supporting plane.
    Every wall must connect the two levels directly. Internal counter islands
    ('D', 'O', '8') must be isolated and exactly coplanar with the support.
    Reject simple machining profiles, open chains and isolated marks.
    """
    if depth <= 0:
        return []
    groups = collections.defaultdict(list)
    normals = {}
    for i, f in enumerate(rows):
        if not i % 128:
            pulse(report,'음각 깊이 검사',i,len(rows),'면')
        walls = links[f.tag]
        if f.kind != PLANE or not 1 <= len(walls) <= 220:
            continue
        dims = sorted(extent(f.bounds), reverse=True)
        if not .10 <= dims[0] <= 20.0 or dims[1] < .05:
            continue
        # Four-sided pockets, racetrack slots, drilled floors and straight
        # ribs are not a reliable indication of text even when repeated.
        if any(table[t].kind in (CONE, 18, 19) for t in walls):
            continue
        if any(table[t].kind == PLANE and
               abs(dot(unit(f.direction),unit(table[t].direction))) > 1.e-5
               for t in walls):
            continue
        if any(table[t].kind == CYL and not parallel(f.direction,table[t].direction)
               for t in walls):
            continue
        cap_walls = walls | {f.tag}
        outer = set()
        for t in walls:
            # A large support plane may border thousands of cuts. The
            # difference cannot contain just one face if this bound fails.
            if len(links[t]) > len(cap_walls)+1:
                break
            adjoining = links[t] - cap_walls
            if len(adjoining) != 1:
                break
            outer.update(adjoining)
        else:
            if not 1 <= len(outer) <= 6:
                continue
            supports = [table[t] for t in outer if not links[t].issubset(walls)]
            if len(supports) != 1:
                continue
            base = supports[0]
            if any(table[t].kind != PLANE or not parallel(table[t].direction,f.direction)
                   for t in outer):
                continue
            if any(abs(dot(unit(base.direction),delta(table[t].point,base.point))) > EPS
                   for t in outer):
                continue
            # Reject large features, walls crossing boundaries, and partial openings.
            if max(extent(base.bounds)) < 2.0*dims[0]:
                continue
            islands = outer - {base.tag}
            text_tags = cap_walls | islands
            fs = [table[t] for t in text_tags]
            # A full analytic cylinder can expose its parameter seam as a
            # single-owner edge. Keep real open boundaries excluded.
            def seam(p,e):
                return (p.kind==CYL and p.span is not None and abs(p.span-TAU)<=ANGLE_EPS
                        and len(incidence[(p.body,e)])==1 and len(links[p.tag])==2)
            if any(len(incidence[(p.body, e)]) != 2 and not seam(p,e)
                   for p in fs for e in p.edges):
                continue
            direction = unit(base.direction)
            h = dot(delta(f.point,base.point),direction)
            if not 1.e-5 < abs(h) <= depth + 1.e-6:
                continue
            if base.tag not in normals:
                fallback = tuple(x*(-1. if base.sign < 0 else 1.) for x in direction)
                normals[base.tag] = normal_at(base, fallback) if normal_at else fallback
            n = unit(normals[base.tag])
            if not parallel(n,direction):
                continue
            offset = dot(delta(f.point,base.point),n)
            box = combined_box(fs)
            if any(box[j] < base.bounds[j]-abs(offset*n[j])-.005 or
                   box[j+3] > base.bounds[j+3]+abs(offset*n[j])+.005
                   for j in range(3)):
                continue
            # Project bounding boxes along the normal for axis-aligned supports.
            if max(map(abs,n)) > .9999999:
                axis = max(range(3),key=lambda i:abs(n[i]))
                if extent(box)[axis] > abs(offset)+.005:
                    continue
                if any(box[j] <= base.bounds[j]+EPS or box[j+3] >= base.bounds[j+3]-EPS
                       for j in range(3) if j != axis):
                    continue
            # Require nontrivial strokes or a counter. Cylindrical/rectangular
            # pockets in a line are never enough to enable the filter.
            count = len(walls)
            analytic_ring = all(table[t].kind == CYL for t in walls)
            free_walls = sum(table[t].kind not in (PLANE, CYL) for t in walls)
            strong = (count >= 6 and not analytic_ring) or (free_walls >= 2 and
                      (count >= 5 or bool(islands)))
            planes = sum(table[t].kind == PLANE for t in walls)
            if planes == 4 and all(table[t].kind in (PLANE,CYL) for t in walls):
                strong = False
            strong = strong and dims[0]>=.3 and abs(h)<=.34*dims[0]
            # Recover short separators and punctuation only within a label.
            # A bar can be oblique, so also measure opposite parallel planes.
            narrow=False
            form = ''
            if not strong:
                if analytic_ring and count<=8 and len(islands)<=1:
                    form='원형'
                elif planes==2 and count==4 and not islands and all(table[t].kind in (PLANE,CYL) for t in walls):
                    x,y=[table[t] for t in walls if table[t].kind==PLANE]
                    w=abs(dot(unit(x.direction),delta(x.point,y.point)))
                    narrow=parallel(x.direction,y.direction) and .08<=w<=1.25 and 1.2<=dims[0]<=20 and w<=.24*dims[0]
                    if narrow:form='획'
                elif count==3 and planes==3:
                    form='삼각형'
                elif planes==4 and count<=8 and not islands and all(table[t].kind in (PLANE,CYL) for t in walls):
                    pairs=[]
                    sides=[table[t] for t in walls if table[t].kind==PLANE]
                    for k,x in enumerate(sides):
                        for y in sides[k+1:]:
                            if parallel(x.direction,y.direction):
                                pairs.append(abs(dot(unit(x.direction),delta(x.point,y.point))))
                    if len(pairs)==2 and min(pairs)>EPS:
                        narrow=(.08<=min(pairs)<=1.25 and 1.2<=max(pairs)<=20 and min(pairs)<=.24*max(pairs))
                        if count>4 and not narrow:
                            continue
                        form='획' if min(pairs)<=.38*max(pairs) else '점'
                elif count<=4 and planes==0 and not islands:
                    form='곡선'
                if not form:
                    continue
            relief = 'raised' if offset > 0 else 'recessed'
            desc = '양각' if offset > 0 else '음각'
            c = Candidate('TEXT',fs,abs(offset),depth,'평면 %s · 동일 높이의 인접 문자 형상' % desc)
            c.center = midpoint(box)
            c.key = (c.body,c.kind,relief,tuple(round(q,4) for q in box),round(abs(offset),5))
            c.relief = relief
            c.cap_box = f.bounds
            c.normal = n
            bx,by,bz = extent(box)
            c.max_fill = bx*by*bz
            c.narrow=narrow
            c.form = form
            c.strong = strong
            c.scale = dims[0]
            c.signature = (count,len(islands),tuple(round(e,3) for e in dims))
            groups[(f.body,base.tag,relief,round(abs(offset),4))].append(c)

    found = []
    for (body, base, relief, height), line in groups.items():
        # A cell index avoids quadratic all-to-all comparisons on large panels.
        index = collections.defaultdict(list)
        cell = 3.6*max(c.scale for c in line) + 1.e-7
        def key(c):
            return tuple(int(math.floor(p / cell)) for p in c.center)
        for c in line:
            if c.strong:
                index[key(c)].append(c)
        for pos,c in enumerate(line):
            if not pos % 64:
                pulse(report,'인접 문자 형상 확인',pos,len(line))
            close = []
            a,b,d = key(c)
            for i in (a-1,a,a+1):
                for j in (b-1,b,b+1):
                    for k in (d-1,d,d+1):
                        if c.strong and close:
                            continue
                        for peer in index.get((i,j,k),()):
                            if peer is c or not peer.strong or peer.signature == c.signature:
                                continue
                            diff = delta(c.center,peer.center)
                            span = max(c.scale,peer.scale)
                            if c.strong:
                                if (min(c.scale,peer.scale) >= .52*span and
                                        .24*span <= math.sqrt(dot(diff,diff)) <= 1.95*span):
                                    close.append(peer)
                                    break
                            elif (.02*peer.scale <= c.scale <= 1.25*peer.scale and
                                  dot(diff,diff) <= (3.6*peer.scale)**2):
                                close.append(peer)
            if not c.strong:
                # At least two distinct, complex letter shapes must bracket
                # the small mark on this same face and at this same offset.
                near=sorted(close,key=lambda p:dot(delta(p.center,c.center),
                                                  delta(p.center,c.center)))[:12]
                close=[]
                for q,x in enumerate(near):
                    if close:
                        break
                    for y in near[q+1:]:
                        if x.signature==y.signature or min(x.scale,y.scale)<.65*max(x.scale,y.scale):
                            continue
                        height_ref=.5*(x.scale+y.scale)
                        gap=delta(y.center,x.center)
                        length=math.sqrt(dot(gap,gap))
                        if not .62*height_ref<=length<=3.65*height_ref:
                            continue
                        v=delta(c.center,x.center)
                        along=dot(v,unit(gap))
                        end_bar=(c.narrow and .7<=c.scale/height_ref<=1.18 and
                                 .32<=-min(along,length-along)/height_ref<=1.35 and
                                 length<=1.95*height_ref and
                                 dot(v,v)-along**2<=(.15*height_ref)**2)
                        if not end_bar and min(along,length-along)<.14*height_ref:
                            continue
                        ratio=c.scale/height_ref
                        if c.form=='점' and ratio>.30:
                            continue
                        if c.form=='곡선' and ratio>.30:
                            continue
                        if ratio>1.2 or abs(c.size)>.30*height_ref:
                            continue
                        off_sq=max(0.,dot(v,v)-along**2)
                        if off_sq>((.56 if ratio<=.32 else .22)*height_ref)**2:
                            continue
                        close=[x,y]
                        c.method='평면 음각 · 끝 획' if end_bar else '평면 음각 · 문자열 안의 '+c.form+' · 양쪽 문자와 동일 면·깊이'
                        break
            if not close and c.narrow:
                close=[c]
                c.method='단독 I 추정 · 좁은 가공 홈도 포함 가능'
            if not close:
                c.eligible, c.reason = False, '문자열 근거 부족 · 보존'
            if relief != 'recessed' or mode != 'recessed':
                c.eligible, c.reason = False, '음각 처리 대상 아님'
            found.append(c)
    return found


def stroke_pass(rows,table,links,incidence,marks,depth,mode,normal_at,vertices,report):
    """Find a closed slender recess from the rim, including split or missing floors."""
    if depth<=0 or mode!='recessed':
        return marks
    taken={t for c in marks if c.eligible for t in c.tags}
    additions=[]
    dims={f.tag:sorted(extent(f.bounds),reverse=True) for f in rows}
    # A small feature may sit on a small part. Use nested size thresholds so
    # the underlying plate is kept out of the connected component.
    checked=set()
    for limit in (1.5,3.,6.,12.,20.1):
        pool={t for t in table if t not in taken and dims[t][0]<=limit}
        for tags in components(pool,links,lambda i,j:True,report,'I 획 및 분할 음각 검사'):
            if not 2<=len(tags)<=64:
                continue
            token=frozenset(tags)
            if token in checked:
                continue
            checked.add(token)
            rim=set().union(*(links[t] for t in tags))-tags
            if len(rim)!=1:
                continue
            base=table[next(iter(rim))]
            if base.kind!=PLANE or base.tag in taken:
                continue
            fs=[table[t] for t in sorted(tags)]
            box=combined_box(fs)
            dims3=extent(box)
            if max(dims3)<.68 or max(dims3)>20.01 or min(dims3)<1.e-5:
                continue
            if any(len(incidence[(f.body,e)])!=2 for f in fs for e in f.edges):
                continue
            axis=unit(base.direction)
            k=max(range(3),key=lambda i:abs(axis[i]))
            axial=abs(axis[k])>1.-1.e-10
            if axial and (dims3[k]>depth+1.e-6 or any(
                    box[j]<=base.bounds[j]+EPS or box[j+3]>=base.bounds[j+3]-EPS
                    for j in range(3) if j!=k)):
                continue
            n=scaled(axis,-1 if base.sign<0 else 1)
            n=unit(normal_at(base,n)) if normal_at else n
            if not parallel(n,axis):
                continue
            # For a polyhedral engraving, vertices also give exact extrema on
            # rotated stock. For curved walls use conservative axis-aligned bounds.
            points=[]
            if vertices and all(f.kind==PLANE for f in fs):
                try:
                    points=list(set(tuple(p) for f in fs for p in vertices(f)))
                except StopRequested:
                    raise
                except Exception:
                    points=[]
            if not points:
                if not axial:
                    continue
                points=[(x,y,z) for x in (box[0],box[3]) for y in (box[1],box[4])
                        for z in (box[2],box[5])]
            dist=[dot(delta(base.point,p),n) for p in points]
            h=max(dist)
            if abs(min(dist))>EPS or not EPS<h<=depth+1.e-6:
                continue
            # Reject partial closures and exterior ribs. The whole loop must
            # terminate on a single plane with material outside the opening.
            if sum(base.tag in links[f.tag] for f in fs)<2:
                continue
            directions=[unit(f.direction) for f in fs if f.kind==PLANE and
                        not parallel(f.direction,n)]
            if axial:
                directions.extend(tuple(float(i==j) for i in range(3)) for j in range(3) if j!=k)
            def span(d):
                v=[dot(p,d) for p in points]
                return max(v)-min(v)
            def cross(a,b):
                return unit((a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]))
            sizes=[]
            for d in directions:
                u=cross(n,d)
                if dot(u,u)<.9:
                    continue
                a,b=sorted((span(u),span(cross(n,u))))
                sizes.append((a*b,a,b))
            if not sizes:
                continue
            _,width,length=min(sizes)
            if not (.08-EPS<=width<=1.25+EPS and 1.2-EPS<=length<=20+EPS
                    and width<=.24*length+EPS and dims[base.tag][0]>=1.5*length):
                continue
            c=Candidate('TEXT',fs,h,depth,'I 추정 · 폐쇄된 가는 음각 %.4g × %.4g mm · 연결 %d면'%
                        (width,length,len(tags)))
            c.center=midpoint(box)
            c.relief='recessed'
            c.cap_box=box
            c.stroke=True
            c.key=(c.body,c.kind,'stroke',tuple(round(x,4) for x in box),round(h,5))
            c.max_fill=dims3[0]*dims3[1]*dims3[2]
            additions.append(c)
            taken.update(tags)
    if not additions:
        return marks
    return [c for c in marks if c.eligible or not taken.intersection(c.tags)]+additions


def _rim_lengths(face, factor):
    # The length of a trimmed circular edge is an arc length, not a
    # circumference. Its siblings are summed on the same interface below.
    result = {}
    kinds = getattr(getattr(NXOpen, 'Edge', None), 'EdgeType', None)
    flat = getattr(NXOpen, 'EdgeEdgeType', None)
    circular = [k.Circular for k in (kinds,flat) if hasattr(k,'Circular')]
    for edge in face.GetEdges():
        try:
            code = edge.SolidEdgeType
            if code not in circular and str(code).split('.')[-1].lower() != 'circular':
                continue
            length = float(edge.GetLength())*factor
            if math.isfinite(length) and length > 0.:
                result[edge.Tag] = length
        except Exception:
            continue
    return result


def _plane_groups(rows, links, table, report):
    def coplanar(i,j):
        a,b = table[i],table[j]
        return (parallel(a.direction,b.direction) and
                abs(dot(unit(a.direction),delta(a.point,b.point))) < EPS)
    result = {}
    for group in components({f.tag for f in rows if f.kind==PLANE},links,coplanar,
                            report,'홀 단차 평면 연결'):
        key=min(group)
        for t in group:
            result[t] = key
    return result


def _hole_sets(rows,table,links,incidence,rings,hole_mm,report,edge_lengths,inside_cone):
    # Group *faces* before checking the neighbours. A split conical mouth
    # and a split annular seat each have seams which are not hole rims.
    flat = _plane_groups(rows,links,table,report)
    hole_tags = set(rings)
    axial = {t:min(group) for t,group in rings.items()}
    bridges = {}
    lips = {f.tag for f in rows if f.kind in (CONE,19)}
    reasons, guarded, standalone = {}, set(), []
    plane_members = collections.defaultdict(set)
    for t,g in flat.items():
        plane_members[g].add(t)

    def outside(group):
        return set().union(*(links[t] for t in group))-group

    plane_edges={k:outside(group) for k,group in plane_members.items()}

    def same_turn(i,j):
        a,b=table[i],table[j]
        return a.kind==b.kind and coaxial(a,b)

    for cluster in components(lips,links,same_turn,report,'카운터싱크·입구 검사'):
        border=outside(cluster)
        adjacent=border & hole_tags
        conical=table[min(cluster)].kind==CONE
        if not adjacent:
            # In thin panels the cutter sometimes consumes the cylindrical
            # shank completely. A conical exterior must never be filled.
            if (not conical or not border or not all(t in flat for t in border)
                    or len({flat[t] for t in border}) not in (1,2) or not inside_cone
                    or any(not inside_cone(table[t]) for t in cluster)):
                continue
        ref=table[min(adjacent)] if adjacent else table[min(cluster)]
        if not all(coaxial(ref,table[t]) for t in cluster):
            continue
        guarded.update(cluster)
        def reject(msg):
            for t in adjacent:
                reasons[t]=msg
        if not all((t in hole_tags and coaxial(ref,table[t])) or
                   (t in flat and parallel(ref.direction,table[t].direction)) for t in border):
            reject('입구가 교차면 또는 경사면과 연결됨')
            continue
        faces_by_rim=collections.defaultdict(set)
        for t in border:
            faces_by_rim[flat[t] if t in flat else axial[t]].add(t)
        # A cone ending in an apex can close the far end of a blind hole.
        # A two-rim cone is a frustum. Accept only a full circumference at
        # the cylindrical throat and a full coaxial rim on the other side.
        if len(faces_by_rim) not in ((1,2) if conical else (2,)):
            reject('입구의 원형 경계 개수 불일치')
            continue
        lengths={}
        invalid=False
        for t in cluster:
            try:
                lengths.update(edge_lengths(table[t]))
            except StopRequested:
                raise
            except Exception:
                invalid=True
        radii={}
        for k,neighbors in faces_by_rim.items():
            ids={e for t in cluster for e in table[t].edges
                 if incidence[(ref.body,e)] & neighbors}
            if (not ids or any(len(incidence[(ref.body,e)])!=2 or e not in lengths for e in ids)):
                invalid=True
                break
            r=math.fsum(lengths[e] for e in ids)/TAU
            if not math.isfinite(r) or r<=EPS or (k in axial and abs(r-table[k].radius)>EPS):
                invalid=True
                break
            radii[k]=r
        # A partial sector bounded by non-circular cut edges cannot be a seat.
        if invalid:
            reject('입구 원주 또는 하부 원통의 360° 연결 확인 불가')
            continue
        if len(radii)==2 and max(radii.values())-min(radii.values())<=EPS:
            reject('입구 지름 변화 확인 불가')
            continue
        if not adjacent and len(radii)==1:
            # The drill point can project just below a flat blind floor.
            # It is a cap only when the entire surrounding annular face
            # adjoins the larger, complete bore on the identical axis.
            k=next(iter(radii))
            rest=plane_edges[k]-cluster
            if not rest or not rest.issubset(hole_tags) or not all(
                    coaxial(ref,table[t]) and table[t].radius>radii[k]+EPS for t in rest):
                continue
        if not adjacent and len(radii)==2:
            # Both openings must border real support faces. Blind recesses
            # without any cylindrical shank are deliberately out of scope.
            if any(plane_edges[k].issubset(cluster) for k in radii):
                continue
            c=Candidate('HOLE',[table[t] for t in cluster],max(radii.values())*2,hole_mm,
                        '관통 카운터싱크 · 내측 원뿔 · 소경 Ø%.6g / 최대 Ø%.6g mm' %
                        (min(radii.values())*2,max(radii.values())*2))
            c.profile,c.label='CSINK','카운터싱크'
            c.through = True
            c.drill_axis = ref.direction
            standalone.append(c)
            continue
        key=min(cluster)
        bridges[key]=(cluster,radii,conical)
        for t in cluster:
            axial[t]=key

    active_walls=set(axial)
    caps=set()
    shoulder=set()
    # Internal planes end exclusively on coaxial inner walls. Parallel end
    # faces spanning other features are openings and stay on the workpiece.
    for i,(key,group) in enumerate(plane_members.items()):
        if not i%128:
            pulse(report,'카운터보어·막힌 홀 바닥 검사',i,len(plane_members),'개')
        border=plane_edges[key]
        if not border:
            continue
        if not border.issubset(active_walls):
            # Do not let an unverified seat above a valid small bore turn
            # the annulus into a spurious exterior opening (partial plug).
            # Check only candidate steps with rotational boundaries.
            if border & active_walls and all(table[t].kind in (CYL,CONE,19) for t in border):
                unused=border-active_walls
                for t in border & active_walls:
                    if any(coaxial(table[t],table[v]) and not (
                            table[v].kind==CYL and table[v].sign>0 and
                            table[v].radius>table[t].radius+EPS) for v in unused):
                        reasons[t]='단차의 다른 쪽 원주 확인 불가 · 홀 전체 보존'
            continue
        ref=table[min(border)]
        if not all(parallel(ref.direction,table[t].direction) for t in group):
            continue
        if not all(coaxial(ref,table[t]) for t in border):
            # A pocket containing a smaller off-centre bore must not be
            # treated as two independent holes open on an exterior plane.
            for t in border:
                reasons[t]='단차의 중심축 불일치'
            continue
        ids={axial[t] for t in border}
        if len(ids)>2:
            for t in border:
                reasons[t]='복수의 내부 고리 확인 필요'
            continue
        caps.update(group)
        if len(ids)==2:
            shoulder.update(group)
    tags=active_walls|caps
    graph={t:links[t]&tags for t in tags}
    def compatible(i,j):
        return i in caps or j in caps or coaxial(table[i],table[j])
    result=standalone
    for group in components(tags,graph,compatible,report,'연결된 홀 검사'):
        cyls=[table[t] for t in sorted(group & hole_tags)]
        if not cyls:
            continue
        ref=cyls[0]
        stages={axial[t] for t in group if t in axial}
        size=max(2*f.radius for f in cyls)
        opening=outside(group)
        block=next((reasons[t] for t in sorted(group) if t in reasons),'')
        if not block and (not all(coaxial(ref,f) for f in cyls) or opening & hole_tags):
            block='교차 홀 확인 필요'
        oblique=False
        if not block:
            rims={flat.get(t,t) for t in opening}
            if not opening or len(rims)>2 or not opening.issubset(flat):
                block='측면 홈, 경사면 또는 비평면 개구부 확인 필요'
            elif not all(parallel(table[t].direction,ref.direction) for t in opening):
                # A full inner cylinder between two parallel planes has an
                # elliptical footprint. Its diameter is still 2R, irrespective
                # of the projected length or the stock's orientation.
                if len(rims)==2 and group.issubset(hole_tags) and len(stages)==1:
                    a,b=[table[t] for t in rims]
                    n=unit(a.direction)
                    tilt=abs(dot(n,unit(ref.direction)))
                    oblique=(parallel(n,b.direction) and tilt>1.e-4 and
                             abs(dot(n,delta(a.point,b.point)))>EPS and
                             all(plane_edges[k]-group for k in rims) and
                             all({flat[t] for t in links[v]-group}==rims for v in group))
                if len(rims)==1 and len(stages)==1 and group & caps and group.issubset(hole_tags|caps):
                    # A complete oblique blind drill has one inclined stock
                    # plane and a separate flat end normal to the drill.
                    k=next(iter(rims))
                    oblique=(abs(dot(unit(table[k].direction),unit(ref.direction)))>1.e-4
                             and bool(plane_edges[k]-group)
                             and len({flat[t] for t in group & caps})==1
                             and all(links[f.tag] & opening for f in cyls))
                if not oblique:
                    block='측면 홈, 경사면 또는 비평면 개구부 확인 필요'
        cs,rounded=False,False
        for key in stages:
            if key not in bridges:
                continue
            members,radii,conical=bridges[key]
            size=max(size,2*max(radii.values()))
            if len(radii)==2:
                cs |= conical
                rounded |= not conical
                # A narrowing cone at the upper bore's bottom is allowed
                # only when its small end is a confirmed seat or floor.
                for k,r in radii.items():
                    if k in flat and k not in caps and r<max(radii.values())-EPS:
                        block='외측 축소 형상 또는 단차 확인 필요'
        cb=bool(group & shoulder) and max(f.radius for f in cyls)-min(f.radius for f in cyls)>EPS
        label='카운터보어' if cb else '카운터싱크' if cs else '홀'
        method='360° 내측 원통' + (' · 경사 관통 홀 · 축 직각 지름' if oblique else '')
        if oblique and len(rims)==1:
            method='360° 내측 원통 · 경사 막힌 홀 · 축 직각 지름'
        if cb:
            method+=' + 카운터보어'
        elif group & caps:
            method+=' + 바닥/단차'
        if cs:
            method+=' + 입구 모따기/카운터싱크' if cb else ' + 카운터싱크'
        if rounded:
            method+=' + 동축 라운드'
        if cs or cb or rounded:
            method+=' · 소경 Ø%.6g / 최대 Ø%.6g mm'%(min(f.radius for f in cyls)*2,size)
        c=Candidate('HOLE',[table[t] for t in group],size,hole_mm,method,block)
        c.profile='CBORE' if cb else 'CSINK' if cs else 'HOLE'
        c.label=label
        c.through = len({flat[t] for t in opening if t in flat}) == 2
        c.drill_axis = ref.direction
        result.append(c)
    return result,caps|guarded


def _step_area(part, face, factor):
    # Transient measurement, no measurement feature is committed.
    u=part.UnitCollection
    try:
        area,length=u.FindObject('SquareMilliMeter'),u.FindObject('MilliMeter')
        scale=1.
    except Exception:
        area,length=u.GetBase('Area'),u.GetBase('Length')
        scale=factor**2
    measurement=part.MeasureManager.NewFaceProperties(area,length,.9999,[face])
    try:
        value=float(measurement.Area)*scale
        if not math.isfinite(value) or value<=0:
            raise ValueError('잘못된 평면 면적')
        return value
    finally:
        measurement.Dispose()


def _step_wall(w,axis,z0,z1,vertices):
    # A long exterior face shared by both terraces is never a riser.
    if w.kind==PLANE:
        if abs(dot(unit(w.direction),axis))>1.e-6:
            return False
    elif w.kind==CYL:
        if not parallel(axis,w.direction) or not w.span:
            return False
    else:
        return False
    j=max(range(3),key=lambda i:abs(axis[i]))
    if abs(axis[j])>1.-1.e-14:
        vals=[axis[j]*w.bounds[j],axis[j]*w.bounds[j+3]]
    else:
        vals=[dot(axis,p) for p in vertices(w)]
    return (bool(vals) and abs(min(vals)-min(z0,z1))<=EPS and
            abs(max(vals)-max(z0,z1))<=EPS)


def step_candidates(rows,table,links,limit,area,vertices,normal_at,marked,report):
    if limit<=0 or area is None:
        return []
    areas,normals={},{}
    pairs=collections.defaultdict(set)
    failures=[]
    def size(f):
        if f.tag not in areas:
            areas[f.tag]=area(f)
        return areas[f.tag]
    def normal(f):
        if f.tag not in normals:
            n=scaled(unit(f.direction),-1 if f.sign<0 else 1)
            normals[f.tag]=normal_at(f,n) if normal_at else n
        return normals[f.tag]
    # Find two like-facing planes one short perpendicular wall apart.
    for i,w in enumerate(rows):
        if not i%64:
            pulse(report,'인접 평면 단차 측정',i,len(rows),'면')
        if w.kind not in (PLANE,CYL) or not 2<=len(links[w.tag])<=12 or w.tag in marked:
            continue
        ps=[table[t] for t in links[w.tag] if table[t].kind==PLANE and t not in marked]
        for k,a in enumerate(ps):
            for b in ps[k+1:]:
                if not parallel(a.direction,b.direction):
                    continue
                axis=unit(a.direction)
                z0,z1=dot(axis,a.point),dot(axis,b.point)
                if not EPS<abs(z1-z0)<=limit+1.e-6:
                    continue
                try:
                    if (_step_wall(w,axis,z0,z1,vertices) and dot(normal(a),normal(b))>.999999):
                        pairs[tuple(sorted((a.tag,b.tag)))].add(w.tag)
                except StopRequested:
                    raise
                except Exception as exc:
                    if not failures:failures.append(one_line(exc))
    attached=collections.defaultdict(set)
    for a,b in pairs:
        attached[a].add(b)
        attached[b].add(a)
    out=[]
    for i,((a,b),walls) in enumerate(sorted(pairs.items())):
        pulse(report,'단차 기준면·면적 확인',i,len(pairs),'쌍')
        try:
            first,second=table[a],table[b]
            sa,sb=size(first),size(second)
        except StopRequested:
            raise
        except Exception as exc:
            if not failures:failures.append(one_line(exc))
            continue
        if sa>sb:
            first,second,sa,sb=second,first,sb,sa
        cap,base=first,second
        h=dot(normal(base),delta(cap.point,base.point))
        if not EPS<abs(h)<=limit+1.e-6:
            continue
        if len(attached[cap.tag])!=1 or sb<=sa*1.001:
            continue
        if h>0 and not any(table[t].kind==PLANE for t in walls):
            continue
        axis=normal(base)
        outer=links[cap.tag]-walls
        # Open steps can end on a pre-existing vertical outer face.
        # Keep those exterior faces and let Heal extend or trim them.
        if any(not ((table[t].kind==PLANE and abs(dot(axis,unit(table[t].direction)))<=1.e-6) or (h<0 and table[t].kind==CYL and table[t].sign==-1 and parallel(axis,table[t].direction))) for t in outer):
            continue
        if any(links[t]-walls-outer-{cap.tag,base.tag} for t in walls):
            continue
        if len(links[cap.tag])>36 or len(walls)>32:
            continue
        profile='STEPUP' if h>0 else 'STEPDOWN'
        what='돌출 깎기' if h>0 else '함몰 메우기'
        c=Candidate('LEVEL',[cap]+[table[t] for t in walls],abs(h),limit,
                    '단차 %s · 높이 %+.6g mm · 대상 %.5g / 기준 %.5g mm²'%(what,h,sa,sb))
        c.profile,c.relief=profile,profile
        c.center=delta(midpoint(cap.bounds),scaled(axis,h))
        c.cap_box=cap.bounds
        c.base=base.tag
        c.volume_delta=-h*sa
        c.axis=axis
        c.base_z=dot(axis,base.point)
        c.key=(cap.body,'LEVEL',profile,tuple(round(v,4) for v in cap.bounds),round(h,5))
        out.append(c)
    if failures and report:
        report.row('단차 측정 제한','일부 형상 확인 불가 · '+failures[0])
    return out



def _two_round_rims(group,table,links,incidence,edge_lengths):
    """Prove two complete circular end rims even if the UV patches overlap axially."""
    ref=table[min(group)]
    border=set().union(*(links[t] for t in group))-group
    if len(border)!=2 or not all(table[t].kind==PLANE and
                                parallel(table[t].direction,ref.direction) for t in border):
        return False
    a,b=[table[t] for t in border]
    if abs(dot(unit(ref.direction),delta(a.point,b.point)))<EPS:
        return False
    lengths=collections.defaultdict(dict)
    for t in group:
        f=table[t]
        arcs=edge_lengths(f)
        for e in f.edges:
            outside=incidence[(f.body,e)]-group
            if not outside:
                continue
            if len(outside)!=1 or e not in arcs:
                return False
            lengths[next(iter(outside))][e]=arcs[e]
    return all(abs(math.fsum(lengths[t].values())-TAU*ref.radius)<=EPS for t in border)


def _two_loops(edges,radius):
    # Interface endpoints only. Ignore parametric seam edges and all shared
    # edges inside the hole. Each true opening has a closed, unbranched rim.
    nodes=[]
    def node(p):
        for i,q in enumerate(nodes):
            if all(abs(x-y)<EPS for x,y in zip(p,q)):
                return i
        nodes.append(p)
        return len(nodes)-1
    graph=collections.defaultdict(list)
    for length,pts in edges:
        if not 1<=len(pts)<=2 or not math.isfinite(length) or length<=0:
            return False
        a,b=node(pts[0]),node(pts[-1])
        graph[a].append((b,length))
        graph[b].append((a,length))
    if any(len(v)!=2 for v in graph.values()):
        return False
    remaining=set(graph)
    count=0
    while remaining:
        todo=[remaining.pop()]
        total=0.
        while todo:
            for n,length in graph[todo.pop()]:
                total+=length
                if n in remaining:
                    remaining.remove(n)
                    todo.append(n)
        if total*.5<TAU*radius-max(.001,radius*.0001):
            return False
        count+=1
    return count==2


def _complex_bores(rows,table,links,incidence,rings,result,limit,edge_lengths,edge_info,report):
    """Recover complete bores at stock transitions or intersections. No open slots."""
    if not limit or not edge_info:
        return result
    by_tag={t:c for c in result for t in c.tags}
    blocked={t for t in rings if t in by_tag and not by_tag[t].eligible
             and by_tag[t].size<=limit+1.e-7 and by_tag[t].reason.startswith(('측면 홈','교차 홀'))}
    if not blocked:
        return result
    additions=[]
    claimed=set()
    for group in components(blocked,links,lambda i,j:True,report,'복합 홀 경계 추적'):
        if len(group)>128:
            continue
        parts={by_tag[t] for t in group}
        if any(not set(c.tags).issubset(group) for c in parts):
            continue
        border=set().union(*(links[t] for t in group))-group
        if not border or any(table[t].kind!=PLANE and not (
                table[t].kind==CYL and table[t].sign>0) for t in border):
            continue
        fs=[table[t] for t in sorted(group)]
        axes=[]
        for f in fs:
            for bunch in axes:
                if coaxial(f,bunch[0]) and abs(bunch[0].radius-f.radius)<EPS:
                    bunch.append(f)
                    break
            else:
                axes.append([f])
        if len(axes)>6:
            continue
        size=max(2*f.radius for f in fs)
        try:
            if len(axes)==1:
                ref=fs[0]
                if any(table[t].kind==CYL and parallel(table[t].direction,ref.direction)
                       for t in border):
                    continue
                rim={}
                for f in fs:
                    info=edge_info(f)
                    for e in f.edges:
                        if incidence[(f.body,e)]-group:
                            rim[e]=info[e]
                if not 2<=len(rim)<=128 or not _two_loops(rim.values(),ref.radius):
                    continue
                label='복합 경계 관통 홀'
                detail='내측 원통 · 단차/곡면 경계의 닫힌 입구와 출구'
            else:
                # Require two complete circular stock openings per axis.
                # A branch with a partial rim, shoulder or blind end cannot
                # authorize deleting everything connected to that branch.
                if any(table[t].kind!=PLANE for t in border):
                    continue
                good=True
                for bunch in axes:
                    ref=bunch[0]
                    per_plane=collections.defaultdict(dict)
                    for f in bunch:
                        arcs=edge_lengths(f)
                        for e in f.edges:
                            for t in incidence[(f.body,e)]-group:
                                if e not in arcs or not parallel(table[t].direction,ref.direction):
                                    good=False
                                    break
                                per_plane[t][e]=arcs[e]
                    if len(per_plane)!=2 or any(abs(math.fsum(v.values())-TAU*ref.radius)>EPS
                                                for v in per_plane.values()):
                        good=False
                        break
                    a,b=[table[t] for t in per_plane]
                    if (abs(dot(unit(ref.direction),delta(a.point,b.point)))<=EPS or
                            any(not links[t]-group for t in per_plane)):
                        good=False
                        break
                if not good:
                    continue
                label='교차 관통 홀'
                detail='교차 관통 홀 %d축 일괄 처리 · 각 축 양단 원주 확인'%len(axes)
        except StopRequested:
            raise
        except Exception:
            continue
        c=Candidate('HOLE',fs,size,limit,detail)
        c.label,c.profile=label,'HOLE'
        c.complex_bore=True
        c.center=midpoint(c.bounds)
        c.key=(c.body,'HOLE','multi',tuple(round(v,4) for v in c.bounds),c.key[-1])
        c.max_fill=0.
        for bunch in axes:
            f=bunch[0]
            dx=extent(combined_box(bunch))
            c.max_fill+=math.pi*f.radius**2*sum(abs(x)*y for x,y in zip(unit(f.direction),dx))
        additions.append(c)
        claimed.update(group)
    return [c for c in result if not claimed.intersection(c.tags)]+additions


def cavity_pass(rows,table,links,result,limit,report):
    # Axis-aligned drill axes. Grow inward from an internal cylindrical patch
    # up to the surrounding stock planes, including trimmed and threaded faces.
    used={t for c in result if c.size>limit+EPS or (c.eligible and (c.profile!='HOLE' or getattr(c,'complex_bore',False))) for t in c.tags}
    extra=[]
    plain={t for c in result if c.eligible for t in c.tags}
    seen=set()
    for i,f in enumerate(rows):
        if i%128==0:pulse(report,'막힌 홀 및 비원형 자리 검사',i,len(rows),'면')
        if f.kind!=CYL or f.sign!=-1 or f.tag in used or f.tag in seen or not EPS<2*f.radius<=limit:
            continue
        k=max(range(3),key=lambda j:abs(f.direction[j]))
        if abs(unit(f.direction)[k])<.99999999:continue
        xy=[j for j in range(3) if j!=k]
        group=set()
        rims=set()
        todo={f.tag}
        bad=False
        while todo:
            t=todo.pop()
            if t in group or t in rims:continue
            a=table[t]
            if any(a.bounds[j]<f.point[j]-limit or a.bounds[j+3]>f.point[j]+limit for j in xy) or any(extent(a.bounds)[j]>limit+EPS for j in xy):
                if a.kind==PLANE and parallel(a.direction,f.direction):
                    rims.add(t)
                    continue
                bad=True
                break
            if t in used or len(group)>=512:
                bad=True
                break
            group.add(t)
            todo.update(links[t]-group-rims)
        if bad or len(rims) not in (1,2):continue
        seen.update(group)
        fs=[table[t] for t in group]
        box=combined_box(fs)
        z=[table[t].point[k] for t in rims]
        if any(min(abs(p-box[k]),abs(p-box[k+3]))>EPS for p in z):continue
        if len(z)==2 and abs(z[0]-z[1])<EPS:continue
        if any((table[t].direction[k]*table[t].sign)*(table[t].point[k]-(box[k]+box[k+3])*.5)<=0 for t in rims):continue
        if any(a.kind==CYL and a.sign<0 and parallel(a.direction,f.direction) and
               math.hypot(*(a.point[j]-f.point[j] for j in xy))>limit for a in fs):continue
        width=max(extent(box)[j] for j in xy)
        if width>limit+EPS:continue
        seat=any(a.kind==PLANE and parallel(a.direction,f.direction) and
                 box[k]+EPS<a.point[k]<box[k+3]-EPS for a in fs)
        if len(rims)==2 and not seat and f.tag in plain:continue
        if not seat and f.tag in plain:continue
        if any(box[j]<=table[t].bounds[j]+EPS or box[j+3]>=table[t].bounds[j+3]-EPS for t in rims for j in xy):continue
        c=Candidate('HOLE',fs,width,limit,'연결된 홈 전체 · 최대 축 방향 폭 %.5g mm'%width)
        c.max_fill=extent(box)[0]*extent(box)[1]*extent(box)[2]
        c.profile='CBORE' if seat else 'HOLE'
        c.label='비원형 포함 자리' if seat else ('막힌 홀' if len(rims)==1 else '관통 홀')
        c.center=midpoint(box)
        extra.append(c)
        used.update(group)
    claimed={t for c in extra for t in c.tags}
    return [c for c in result if not claimed.intersection(c.tags)]+extra

def plan(rows, hole_mm, blend_mm, engraving_mm=0., engraving_mode="recessed", normal_at=None, report=None, edge_lengths=None, inside_cone=None, step_mm=0., area=None, vertices=None, edge_info=None):
    """Select face sets. Never equate an arbitrary cylindrical surface with a bore."""
    table = {f.tag: f for f in rows}
    incidence = collections.defaultdict(set)
    links = {t: set() for t in table}
    for i,f in enumerate(rows):
        if not i % 256:
            pulse(report,'면 연결 관계 검사',i,len(rows),'면')
        for e in f.edges:
            incidence[(f.body, e)].add(f.tag)
    for i,sharing in enumerate(incidence.values()):
        if not i % 512:
            pulse(report,'모서리 연결 검사',i,len(incidence),'개')
        for t in sharing:
            links[t].update(sharing - {t})
    markings = marking_candidates(rows, table, links, incidence, engraving_mm, engraving_mode, normal_at, report)
    markings = stroke_pass(rows,table,links,incidence,markings,engraving_mm,engraving_mode,
                            normal_at,vertices,report)
    # Unconfirmed punctuation must not suppress normal bore recognition.
    protected = {tag for c in markings if c.eligible for tag in c.tags}
    walls = {f.tag for f in rows if f.kind == CYL and f.radius > EPS}
    def same_wall(i, j):
        a, b = table[i], table[j]
        return (a.sign == b.sign and abs(a.radius-b.radius) < EPS and coaxial(a, b))

    rings, circular = {}, set()
    for bunch in components(walls, links, same_wall, report, '원통면 분류'):
        pieces = [table[t] for t in bunch]
        if (hole_mm and edge_lengths and pieces[0].sign<0 and
                (any(f.span is None for f in pieces) or
                 (len(pieces)>1 and abs(sum(f.span for f in pieces)-TAU)>ANGLE_EPS))):
            try:
                if _two_round_rims(bunch,table,links,incidence,edge_lengths):
                    circular.update(bunch)
                    for k in bunch:
                        rings[k]=bunch
                    continue
            except StopRequested:
                raise
            except Exception:
                pass
        if any(f.span is None for f in pieces):
            continue
        # A cylindrical wall divided axially into successive complete
        # rings has more than 2*pi total U span, yet each ring is closed.
        if len(pieces)>1 and all(abs(f.span-TAU)<=ANGLE_EPS for f in pieces):
            circular.update(bunch)
            if pieces[0].sign == -1:
                for k in bunch:
                    rings[k]=bunch
            continue
        if len(pieces) > 1:
            # Two semicircles stacked at different depths can be a slot.
            # Each sector of an actual split ring must join its peers on both sides.
            if any(sum(bool((incidence[(f.body, e)] & bunch) - {f.tag}) for e in set(f.edges)) < 2
                   for f in pieces):
                continue
        if abs(sum(f.span for f in pieces) - TAU) <= ANGLE_EPS:
            circular.update(bunch)
            if pieces[0].sign == -1:
                for k in bunch:
                    rings[k] = bunch

    result,caps=_hole_sets(rows,table,links,incidence,rings,hole_mm,report,edge_lengths,inside_cone)

    if hole_mm and area is not None:
        result=_complex_bores(rows,table,links,incidence,rings,result,hole_mm,edge_lengths,edge_info,report)
        result=cavity_pass(rows,table,links,result,hole_mm,report)
    if hole_mm and area is not None:
        # Closed polygonal and freeform through openings between stock planes.
        taken={t for c in result if c.eligible or c.size>hole_mm+EPS for t in c.tags}|protected
        # Exclude external stock planes even if the whole part is smaller
        # than the user's hole limit. Otherwise the search joins both rims.
        ends_by_body={}
        for f in rows:
            if f.body not in ends_by_body:
                ends_by_body[f.body]=list(f.bounds)
            bounds=ends_by_body[f.body]
            for j in range(3):
                bounds[j]=min(bounds[j],f.bounds[j])
                bounds[j+3]=max(bounds[j+3],f.bounds[j+3])
        for k in range(3):
            xy=[j for j in range(3) if j!=k]
            def outer_plane(a):
                return (a.kind==PLANE and abs(unit(a.direction)[k])>.99999999 and
                        min(abs(a.point[k]-ends_by_body[a.body][i]) for i in (k,k+3))<=EPS)
            small={a.tag for a in rows if a.tag not in taken and not outer_plane(a) and
                   all(extent(a.bounds)[j]<=hole_mm+EPS for j in xy)}
            while small:
                group={small.pop()}
                todo=list(group)
                rim=set()
                while todo:
                    t=todo.pop()
                    for n in links[t]:
                        if n in small:
                            small.remove(n)
                            group.add(n)
                            todo.append(n)
                        elif n not in group:rim.add(n)
                if not 1<=len(rim)<=2 or len(group)>512:continue
                if any(t in taken or table[t].kind!=PLANE or abs(unit(table[t].direction)[k])<.99999999 for t in rim):continue
                fs=[table[t] for t in group]
                box=combined_box(fs)
                width=max(extent(box)[j] for j in xy)
                if width>hole_mm+EPS or width<=EPS or extent(box)[k]<=EPS:continue
                if any(box[j]<=table[t].bounds[j]+EPS or box[j+3]>=table[t].bounds[j+3]-EPS for t in rim for j in xy):continue
                ends=[table[t].point[k] for t in rim]
                if len(ends)==2 and abs(ends[0]-ends[1])<EPS:continue
                if any(min(abs(p-box[k]),abs(p-box[k+3]))>EPS for p in ends):continue
                if any((table[t].direction[k]*table[t].sign)*(table[t].point[k]-midpoint(box)[k])<=0 for t in rim):continue
                if len(rim)==1 and not any(a.kind==CYL and a.sign<0 for a in fs):continue
                c=Candidate('HOLE',fs,width,hole_mm,'폐쇄된 개구부 · 최대 폭')
                c.max_fill=extent(box)[0]*extent(box)[1]*extent(box)[2]
                c.center=midpoint(box)
                c.key=(c.body,c.kind,'opening',tuple(round(x,4) for x in box))
                c.label,c.profile='비원형 홀','HOLE'
                result=[a for a in result if not group.intersection(a.tags)]
                result.append(c)
                taken.update(group)
    levels=step_candidates(rows,table,links,step_mm,area,vertices,normal_at,protected,report)
    booked={t for c in result if c.eligible and c.kind=="HOLE" for t in c.tags}
    levels=[c for c in levels if not booked.intersection(c.tags)]
    protected.update(t for c in levels for t in c.tags)
    # Prefer native NX blend labels. Geometric fallback supports unlabelled STEP fillets.
    blends = {}
    for i,f in enumerate(rows):
        if not i % 256:
            pulse(report,'블렌드 검사',i,len(rows),'면')
        if f.tag in circular or f.tag in caps or f.kind in (PLANE, CONE):
            continue
        if f.kind == CYL and (f.span is None or f.span >= math.pi-ANGLE_EPS):
            continue
        if f.blend_radius is not None and math.isfinite(f.blend_radius) and f.blend_radius > EPS:
            blends[f.tag] = (max(f.radius, f.blend_radius) if f.kind == CYL
                             else f.blend_radius, 'NX GetBlendData')
        elif tangent_fillet(f, [table[t] for t in links[f.tag]]):
            blends[f.tag] = (f.radius, '접평면 2개 + 원통호')
    # A connected blend chain that crosses the limit is left intact.
    for group in components(blends, links, lambda i, j: True,report,'블렌드 그룹 검사'):
        size = max(blends[t][0] for t in group)
        method = ', '.join(sorted(set(blends[t][1] for t in group)))
        result.append(Candidate('BLEND', [table[t] for t in group], size, blend_mm, method))
    return markings + levels + [c for c in result if not protected.intersection(c.tags)]


def scaled(numbers, factor):
    return tuple(float(x)*factor for x in numbers)


def angular_span(model, face, edges, radius):
    # Analytic cylindrical U is angular. Prefer the actual circular rim arcs
    # when there are two simple rims and the UV extent disagrees.
    u = None
    try:
        uv = model.AskFaceUvMinmax(face.Tag)
        u = abs(uv[1]-uv[0])
        if abs(u-TAU) < ANGLE_EPS:
            return TAU
    except Exception:
        pass
    arcs = []
    try:
        for length in _rim_lengths(face,1.).values():
            arcs.append(length/radius)
        if len(arcs) == 2 and abs(arcs[0]-arcs[1]) < ANGLE_EPS and arcs[0] <= TAU+ANGLE_EPS:
            return arcs[0]
        if len(arcs) > 2 and abs(sum(arcs)-2*TAU) < ANGLE_EPS:
            return TAU
    except Exception:
        pass
    if u is not None and 0.0 < u <= TAU + ANGLE_EPS:
        return u
    return None


def unit_factor(part):
    units = part.PartUnits
    if units == NXOpen.BasePart.Units.Millimeters:
        return 1.0
    if units == NXOpen.BasePart.Units.Inches:
        return 25.4
    raise RuntimeError('부품의 길이 단위가 mm 또는 inch인지 확인하세요.')


def query_mass_volume(model, solids):
    # UF_MODL_ask_mass_props_3d, unit system 4 = kg, m. [1] is volume.
    tags = [b.Tag for b in solids]
    accuracy = [0.99999] + [0.0]*10
    for args in ((tags, len(tags), 1, 4, 1., 1, accuracy),
                 (tags, 1, 4, 1., 1, accuracy)):
        try:
            props, _ = model.AskMassProps3d(*args)
            vol = float(props[1])*1.e9
            if vol > 0 and math.isfinite(vol):
                return vol
        except Exception:
            pass
    return None


class Snapshot(object):
    def __init__(self, part, model, factor, d, r, depth=0., mode='recessed',
                 report=None, preview=False, stage='후보 검사', step_mm=0., selected=None):
        self.part = part
        self.rows, self.refs, self.sheet_count = [], {}, 0
        solids = []
        self.no_angle = 0
        self.no_label = 0
        pulse(report,stage+' · 면 목록 읽기',force=True)
        faces_by_body = []
        total = 0
        for body in (local_bodies(part) if selected is None else selected):
            if not body.IsSolidBody:
                self.sheet_count += 1
                continue
            solids.append(body)
            pulse(report,stage+' · 솔리드 목록',len(solids),unit='개')
            faces = list(body.GetFaces())
            faces_by_body.append((body.Tag,faces))
            total += len(faces)
        pulse(report,stage,0,total,'면',True)
        query_edges = getattr(model,'AskFaceEdges',None)
        for body_tag,faces in faces_by_body:
            for face in faces:
                pulse(report,stage,len(self.rows),total,'면')
                tag = face.Tag
                ftype, p, axis, box, rad, extra, sign = model.AskFaceData(tag)
                edge_ids = None
                edges = None
                if query_edges is not None:
                    try:
                        ids = query_edges(tag)
                        if isinstance(ids,(tuple,list)) and ids and all(isinstance(e,int) and e>0 for e in ids):
                            edge_ids = tuple(set(ids))
                        elif not isinstance(ids,(tuple,list)):
                            query_edges = None
                    except Exception:
                        query_edges = None
                if edge_ids is None:
                    edges = list(face.GetEdges())
                    edge_ids = tuple(set(e.Tag for e in edges))
                span, blend = None, None
                if ftype == CYL and rad > 0.:
                    span = angular_span(model, face, edges, rad)
                    if span is None:
                        self.no_angle += 1
                # The planner never treats a full bore, long cylindrical
                # arc or unresolved span as a blend. Avoid those NX calls.
                if (ftype not in (PLANE,CONE) and r>0 and
                        (ftype != CYL or (span is not None and span < math.pi-ANGLE_EPS))):
                    try:
                        radius, is_blend = face.GetBlendData()
                        if is_blend and radius > 0:
                            blend = float(radius)*factor
                    except Exception:
                        self.no_label += 1
                self.refs[tag] = face
                self.rows.append(Surface(tag, body_tag, ftype, scaled(p, factor), tuple(axis),
                                         scaled(box, factor), rad*factor, sign, span,
                                         edge_ids, blend))
        if not solids or not self.rows:
            raise RuntimeError('편집 가능한 솔리드가 없습니다. STEP 변환 결과와 바디 종류를 확인하세요.')
        self.bodies = {b.Tag for b in solids}
        pulse(report,stage,total,total,'면')
        if not preview:
            pulse(report,'솔리드 체적 계산',force=True)
        self.skip_volume = preview
        self.volume = None if preview else query_mass_volume(model, solids)
        def normal_at(plane, fallback):
            try:
                u0,u1,v0,v1 = model.AskFaceUvMinmax(plane.tag)
                props = model.AskFaceProps(plane.tag,[(u0+u1)*.5,(v0+v1)*.5])
                normal = unit(props[5])
                if len(normal) == 3 and parallel(normal,plane.direction):
                    return normal
            except Exception:
                pass
            return fallback
        def inside_cone(f):
            try:
                u0,u1,v0,v1=model.AskFaceUvMinmax(f.tag)
                data=model.AskFaceProps(f.tag,[(u0+u1)*.5,(v0+v1)*.5])
                axis=unit(f.direction)
                p=delta(scaled(data[0],factor),f.point)
                radial=delta(p,scaled(axis,dot(p,axis)))
                return dot(unit(radial),unit(data[5])) < -1.e-4
            except Exception:
                return False
        pulse(report,'형상 후보 분류',force=True)
        def points(f):
            for e in self.refs[f.tag].GetEdges():
                for pt in e.GetVertices():
                    yield scaled((pt.X,pt.Y,pt.Z),factor)
        def edge_info(f):
            return {e.Tag:(float(e.GetLength())*factor,
                           [scaled((p.X,p.Y,p.Z),factor) for p in e.GetVertices()])
                    for e in self.refs[f.tag].GetEdges()}
        self.candidates = plan(self.rows, d, r, depth, mode, normal_at, report,
                               lambda f:_rim_lengths(self.refs[f.tag],factor),inside_cone,step_mm,
                               lambda f:_step_area(part,self.refs[f.tag],factor),points,edge_info)
        pulse(report,'후보 분류 완료',len(self.candidates),unit='개')
        self.by_key = collections.defaultdict(list)
        for c in self.candidates:
            self.by_key[c.key].append(c)

    def brief(self):
        v = ('%.5f mm³' % self.volume) if self.volume is not None else ('미리보기에서 생략' if self.skip_volume else '측정 불가')
        return '솔리드 %d개, 솔리드 면 %d개, 체적 %s' % (len(self.bodies), len(self.rows), v)


def check_edit(before, after, targets):
    if before.bodies != after.bodies or before.sheet_count != after.sheet_count:
        raise ValueError('솔리드 또는 시트 바디 구성이 달라졌습니다.')
    if len(after.rows) >= len(before.rows):
        raise ValueError('면 개수가 감소하지 않았습니다.')
    if any(c.key in after.by_key for c in targets):
        raise ValueError('선택한 형상이 남아 있습니다.')
    remove = set(t for c in targets for t in c.tags)
    # Verify that cylinders on other axes and unselected coaxial cylinders
    # have not been silently removed by the automatic heal operation.
    def cylinders(rows, omit):
        return collections.Counter((f.body, cylinder_id(f)) for f in rows
                                   if f.kind == CYL and f.tag not in omit)
    wanted = cylinders(before.rows, remove)
    observed = cylinders(after.rows, set())
    if wanted - observed:
        raise ValueError('선택하지 않은 원통면이 변경되었습니다.')
    removed = cylinders(before.rows, set()) - wanted
    if any(observed[k] > wanted[k] for k in removed):
        raise ValueError('삭제 대상으로 지정한 원통면이 남아 있습니다.')
    if targets[0].kind == 'HOLE' or any(getattr(c,'stroke',False) for c in targets):
        # Retagging is common after Heal. Check geometric signatures, including
        # a residual conical seat, shoulder or round left by a partial edit.
        def seat(f):
            return (f.body,f.kind,tuple(round(x,4) for x in f.bounds))
        selected=collections.Counter(seat(f) for f in before.rows if f.tag in remove and f.kind!=CYL)
        if selected:
            rest=collections.Counter(seat(f) for f in before.rows if f.tag not in remove and f.kind!=CYL)
            now=collections.Counter(seat(f) for f in after.rows if f.kind!=CYL)
            if any(now[k]>rest[k] for k in selected):
                raise ValueError('홀 입구 또는 단차면이 남아 있습니다.' if targets[0].kind=='HOLE' else '음각 측벽 또는 바닥이 남아 있습니다.')
    if targets[0].kind=='LEVEL':
        if after.volume is None or before.volume is None:
            raise ValueError('단차 편집 후 체적 확인 불가')
        expected=sum(c.volume_delta for c in targets)
        actual=after.volume-before.volume
        if actual*expected<=0 or abs(expected-actual)>abs(expected)*.01+1.e-5:
            raise ValueError('단차 체적 불일치 · 예상 %.6g / 실제 %.6g mm³'%(expected,actual))
        planes=[f for f in after.rows if f.body==targets[0].body and f.kind==PLANE]
        boxes={tuple(round(x,4) for x in f.bounds) for f in planes}
        for c in targets:
            if tuple(round(x,4) for x in c.cap_box) in boxes:
                raise ValueError('단차 대상면이 남아 있습니다.')
            if not any(parallel(c.axis,f.direction) and abs(dot(c.axis,f.point)-c.base_z)<EPS
                       and all(f.bounds[i]-EPS<=c.center[i]<=f.bounds[i+3]+EPS
                               for i in range(3)) for f in planes):
                raise ValueError('단차 기준면 연장 확인 실패')
    if targets[0].kind == 'TEXT':
        # Verify that every offset cap disappeared, even if the remaining
        # glyphs no longer form a recognizable group.
        caps = {tuple(round(q,4) for q in c.cap_box) for c in targets}
        if any(f.body == targets[0].body and f.kind == PLANE and
               tuple(round(q,4) for q in f.bounds) in caps for f in after.rows):
            raise ValueError('각인 바닥면이 남아 있습니다.')
        if before.volume is None or after.volume is None:
            raise ValueError('음각을 메운 뒤 체적 증가를 확인할 수 없어 이 변경을 취소합니다.')
        else:
            dv = after.volume - before.volume
            if dv <= 0 or dv > sum(c.max_fill for c in targets)*1.005 + .0001:
                raise ValueError('각인 제거 전후 체적 변화가 예상 범위를 벗어났습니다.')
    if targets[0].kind == 'HOLE' and (
            before.volume is None or after.volume is None):
        raise ValueError('홀 체적 검증 불가')
    if before.volume is not None and after.volume is not None and targets[0].kind == 'HOLE':
        if after.volume <= before.volume:
            raise ValueError('홀 처리 후 솔리드 체적이 증가하지 않았습니다.')
        limit = sum(c.max_fill for c in targets)
        if after.volume - before.volume > limit*1.001 + 1.e-5:
            raise ValueError('체적 증가량이 선택한 홀의 최대 체적을 초과했습니다.')


def delete_faces(part, snap, targets, special, lim, factor):
    if any(c.kind == 'TEXT' and getattr(c,'relief','') != 'recessed' for c in targets):
        raise RuntimeError('음각 외의 문자 형상은 편집하지 않습니다.')
    faces = [snap.refs[t] for c in targets for t in c.tags]
    if special and targets[0].kind=='HOLE':
        # Native Hole selection takes the cylindrical wall as the seed.
        # check_edit still verifies removal of the entire seat and floor.
        selected={t for c in targets for t in c.tags}
        seeds=[snap.refs[f.tag] for f in snap.rows if f.tag in selected and
               f.kind==CYL and f.sign<0 and f.span is not None and abs(f.span-TAU)<=ANGLE_EPS]
        if seeds:
            faces=seeds
    builder = part.Features.CreateDeleteFaceBuilder(NXOpen.Features.Feature.Null)
    try:
        kinds = NXOpen.Features.DeleteFaceBuilder.SelectTypes
        if special and targets[0].kind == 'BLEND':
            builder.Type = kinds.Blend
            builder.MaxBlendRadius.RightHandSide = '%.12g' % (lim/factor)
            collector = builder.BlendCollector
        elif special:
            builder.Type = kinds.Hole
            builder.UseHoleDiameter = True
            builder.MaxHoleDiameter.RightHandSide = '%.12g' % (lim/factor)
            collector = builder.FaceCollector
        else:
            builder.Type = kinds.Face
            collector = builder.FaceCollector
        builder.Heal = True
        rule = part.ScRuleFactory.CreateRuleFaceDumb(faces)
        collector.ReplaceRules([rule], False)
        feat = builder.CommitFeature()
        if feat is None:
            raise RuntimeError('NX Delete Face에서 피처를 반환하지 않았습니다.')
        errors = feat.GetFeatureErrorMessages()
        if errors:
            raise RuntimeError(' / '.join(str(x) for x in errors))
        try:
            return ' / '.join(str(x) for x in (feat.GetFeatureWarningMessages() or []))
        except Exception:
            return ''
    finally:
        builder.Destroy()


def one_line(e):
    try:
        detail = ' '.join(str(e).split()) or type(e).__name__
    except Exception:
        detail = type(e).__name__
    if isinstance(e, BaseException):
        code = _read(e, 'ErrorCode')
        if code is not None and ('NX %s' % code) not in detail:
            detail = 'NX %s · %s' % (code, detail)
        if _read(e, 'nx_option_restore_error'):
            detail += ' · ' + e.nx_option_restore_error
        if _read(e, 'nx_close_error'):
            detail += ' · ' + e.nx_close_error
    return detail[:700]


def failure_message(exc):
    detail = one_line(exc)
    # Prefer a journal line over an internal Python library or mock line.
    tb = exc.__traceback__
    location = ''
    while tb:
        code = tb.tb_frame.f_code
        if tb.tb_frame.f_globals is globals():
            location = '%s L%d' % (code.co_name, tb.tb_lineno)
        tb = tb.tb_next
    return ('[%s] ' % location if location else '') + detail


class Runner(object):
    def __init__(self, session, part, model, job, report):
        self.session, self.part, self.model = session, part, model
        self.report = report
        self.policy = job.get('policy')
        self.factor = unit_factor(part)
        self.d, self.r = job['hole_mm'], job['blend_mm']
        self.depth, self.mode = job.get('engraving_mm',0.), job.get('engraving_mode','recessed')
        self.step_mm=job.get('step_mm',0.)
        self.limits = {'LEVEL':self.step_mm,'HOLE': self.d, 'BLEND': self.r, 'TEXT': self.depth}
        self.count = collections.Counter()
        self.preview = job.get('preview',False)
        self.steps = self.steps_done = 0
        self.now = self.snapshot()
        self.start = self.now
        self.notes = []
        self.first_edit_error = ''
        self.deferred={}
        self.revision=0
        self.attempted={}

    def snapshot(self, stage='후보 검사', allow_stop=True):
        bodies = self.policy.bodies(self.part) if self.policy else None
        snap = Snapshot(self.part, self.model, self.factor, self.d, self.r, self.depth, self.mode,
                        report=self.report if allow_stop else None,preview=self.preview,stage=stage,
                        step_mm=self.step_mm, selected=bodies)
        if self.policy:
            self.policy.filter(snap)
        return snap

    def record(self, c, status, message=''):
        self.report.row(status, message, c)
        if status in ('처리','후보','실패') and hasattr(self.report,'item'):
            self.report.item['changes'].append(dict(kind=c.kind, profile=getattr(c,'profile',c.kind), size=round(c.size,6),
                center=[round(v,6) for v in c.center],bounds=[round(v,6) for v in c.bounds],
                result={'처리':'applied','후보':'preview','실패':'failed'}[status]))
        if status == '처리':
            self.count[c.kind] += 1
        elif status == '실패':
            self.count['fail'] += 1
            if not self.first_edit_error:
                self.first_edit_error = message

    def split_counterbore(self,c):
        # Only a simple two-diameter through bore with one annular seat.
        # Both commits belong to the same undo mark in attempt().
        fs=[f for f in self.now.rows if f.tag in c.tags]
        walls=sorted((f for f in fs if f.kind==CYL),key=lambda f:f.radius)
        planes=[f for f in fs if f.kind==PLANE]
        if (len(fs)!=3 or len(walls)!=2 or len(planes)!=1 or self.now.volume is None or
                not coaxial(walls[0],walls[1]) or walls[0].radius+EPS>=walls[1].radius or
                not parallel(planes[0].direction,walls[0].direction) or
                any(f.sign!=-1 or f.span is None or abs(f.span-TAU)>ANGLE_EPS or
                    not set(planes[0].edges).intersection(f.edges) for f in walls)):
            raise ValueError('단계별 메우기 조건 불충족')
        inner,outer=walls
        first=Candidate('HOLE',[inner],2*inner.radius,self.d,'소경 먼저 메우기')
        first.profile='HOLE'
        info=delete_faces(self.part,self.now,[first],False,self.d,self.factor)
        mid=self.snapshot('카운터보어 소경 메우기 검사')
        check_edit(self.now,mid,[first])
        if mid.volume is None:
            raise ValueError('소경 메우기 체적 검사 불가')
        # Reacquire the remaining recess; never reuse pre-commit NX faces.
        hits=[f for f in mid.rows if f.body==outer.body and f.kind==CYL and
              cylinder_id(f)==cylinder_id(outer) and
              all(abs(x-y)<.005 for x,y in zip(f.bounds,outer.bounds))]
        if len(hits)!=1:
            raise ValueError('남은 카운터보어 외경 위치 불일치')
        choices=[a for a in mid.candidates if a.kind=='HOLE' and (a.eligible or getattr(a,'gate',None)=='blind') and
                 hits[0].tag in a.tags and abs(a.size-c.size)<EPS and len(a.tags)==2]
        if len(choices)!=1:
            raise ValueError('남은 카운터보어 바닥 확인 불가')
        second=choices[0]
        floor=[f for f in mid.rows if f.tag in second.tags and f.kind==PLANE]
        if (len(floor)!=1 or not parallel(floor[0].direction,planes[0].direction) or
                abs(dot(unit(outer.direction),delta(floor[0].point,planes[0].point)))>EPS):
            raise ValueError('잔여 바닥의 위치 불일치')
        info2=delete_faces(self.part,mid,[second],False,self.d,self.factor)
        after=self.snapshot('카운터보어 대경 메우기 검사')
        if after.volume is None:
            raise ValueError('대경 메우기 체적 검사 불가')
        check_edit(mid,after,[second])
        return after,' / '.join(v for v in (info,info2) if v)

    def attempt(self, batch, special):
        task = {'LEVEL':'평면 단차 제거','TEXT':'음각 메우기','HOLE':'홀 메우기','BLEND':'블렌드 제거'}[batch[0].kind]
        pulse(self.report,task+' · 이번 묶음 %d개' % len(batch),self.steps_done,self.steps,'개',True)
        label = 'NX Idealizer ' + batch[0].kind
        mark = self.session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, label)
        try:
            if special=='split':
                after,info=self.split_counterbore(batch[0])
            else:
                info = delete_faces(self.part, self.now, batch, special,
                                    self.limits[batch[0].kind], self.factor)
                after = self.snapshot('편집 후 검사')
            check_edit(self.now, after, batch)
            if self.policy:
                self.policy.check_protected(self.now, after)
        except StopRequested:
            self.session.UndoToMark(mark,None)
            raise
        except Exception as failure:
            # Never continue if undo itself or restoration checks fail.
            self.session.UndoToMark(mark, None)
            # Undo must never be interrupted. Once complete, honour stop
            # before spending time rebuilding data for a retry.
            pulse(self.report,'실행 취소 후 검사',force=True)
            restored = self.snapshot('복구 결과 검사')
            if (restored.bodies != self.now.bodies or len(restored.rows) != len(self.now.rows)
                    or restored.sheet_count != self.now.sheet_count or
                    set(restored.by_key) != set(self.now.by_key) or
                    (self.now.volume is not None and (restored.volume is None or
                     not math.isclose(restored.volume,self.now.volume,rel_tol=1.e-8,abs_tol=1.e-5)))):
                raise RuntimeError('NX 실행 취소 후 형상이 일치하지 않아 저장을 중단했습니다.')
            self.now = restored
            return False, failure_message(failure)
        finally:
            self.session.DeleteUndoMark(mark, None)
        self.now = after
        return True, info

    def defer_or_fail(self,c,detail):
        if c.kind in ('HOLE','TEXT'):
            self.deferred[c.key]=(c,detail)
            self.attempted[c.key]=self.revision
        else:
            self.record(c,'실패',detail)

    def apply_batch(self, proposed, final_hole=False):
        active = []
        for c in proposed:
            matches = self.now.by_key.get(c.key, [])
            if len(matches) == 1 and (matches[0].eligible or
                    (c.kind == 'TEXT' and c.eligible and matches[0].reason == '문자열 근거 부족 · 보존')):
                # If a previous chunk was removed, an originally confirmed
                # last glyph may now have no neighbors. Keep its original evidence.
                if c.kind == 'TEXT' and c.eligible:
                    matches[0].eligible, matches[0].reason = True, ''
                active.append(matches[0])
            else:
                self.defer_or_fail(c,'앞 단계 후 대상이 불명확하여 건너뜀')
        if not active:
            return
        # The last sweep always handles exactly one hole. Let NX recognize
        # its wall first, then try the explicit connected face set.
        ok, result = self.attempt(active, final_hole)
        pulse(self.report,'편집 결과 정리',self.steps_done,self.steps)
        if not ok and len(active) > 1:
            k = len(active)//2
            self.apply_batch(active[:k])
            self.apply_batch(active[k:])
            return
        method = 'Delete Face / HOLE' if final_hole else 'Delete Face + Heal'
        if not ok and active[0].kind not in ('TEXT','LEVEL'):
            current = self.now.by_key.get(active[0].key, [])
            if len(current) == 1 and current[0].eligible:
                ok, result2 = self.attempt(current, not final_hole)
                if ok:
                    method = 'Delete Face + Heal' if final_hole else 'Delete Face / ' + active[0].kind
                    result = result2
                else:
                    result += ' | ' + result2
        if (not ok and len(active)==1 and getattr(active[0],'profile','')=='CBORE'
                and len(active[0].tags)==3):
            current=self.now.by_key.get(active[0].key,[])
            if len(current)==1 and current[0].eligible:
                ok,detail=self.attempt(current,'split')
                if ok:
                    method='카운터보어 소경 → 대경 단계별 메우기'
                    result=detail
                else:
                    result+=' | '+detail
        if final_hole:
            method='마지막 홀 처리 · '+method
        if ok:
            self.revision+=1
        for c in active:
            if ok:
                self.deferred.pop(c.key,None)
                self.attempted[c.key]=self.revision
                self.record(c, '처리', method + (' | ' + result if result else ''))
                if result:
                    self.count['warn'] += 1
            else:
                self.defer_or_fail(c,result)

    def final_holes(self):
        # Independent from the incremental retries. Rebuild after the last
        # blend, even when no earlier attempt succeeded or found a candidate.
        pulse(self.report,'마지막 홀 검사 · 전체 솔리드 다시 읽기',force=True)
        self.now=self.snapshot('마지막 홀 검사')
        pending=[c for c in self.now.candidates if c.kind=='HOLE' and c.eligible]
        self.report.row('마지막 홀 검사','전체 재검출 · 개별 처리 대상 %d개'%len(pending))
        self.steps+=len(pending)
        before=self.count['HOLE']
        for i,c in enumerate(pending):
            pulse(self.report,'마지막 홀 개별 처리',i,len(pending),'개',True)
            previous=self.deferred.get(c.key)
            if previous:
                self.report.row('마지막 홀 재시도',previous[1],c)
            self.apply_batch([c],final_hole=True)
            self.steps_done+=1
        done=self.count['HOLE']-before
        self.report.row('마지막 홀 처리 결과','대상 %d개 · 추가 성공 %d개 · 미처리 %d개'%
                        (len(pending),done,len(pending)-done))

    def process(self, preview):
        self.report.row('시작', 'v3.7.7 · '+self.start.brief())
        self.report.row('상한', '홀 Ø%g mm / 블렌드 R%g mm / 음각 깊이 %g mm (%s)' %
                        (self.d, self.r, self.depth, self.mode))
        if self.step_mm:
            self.report.row('단차 기준','넓은 평면 유지 · 높이 차이 ≤ %g mm · 면적·폭 제한 없음'%self.step_mm)
        if self.start.sheet_count:
            self.report.row('참고', '솔리드 외 바디 %d개는 편집하지 않음' % self.start.sheet_count)
        if self.start.no_angle:
            self.notes.append('각도 미확인 원통면 %d개' % self.start.no_angle)
        if self.start.no_label:
            self.notes.append('NX 블렌드 정보 조회 불가 %d개, 기하 판정 병행' % self.start.no_label)
        for note in self.notes:
            self.report.row('참고', note)
        batches = collections.defaultdict(list)
        for i,c in enumerate(self.start.candidates):
            if not i % 32:
                pulse(self.report,'후보 기록',i,len(self.start.candidates))
            if not c.eligible:
                self.record(c, '제외', c.reason)
            elif preview:
                self.record(c, '후보')
                self.count[c.kind] += 1
            else:
                batches[(c.kind, c.body, getattr(c,'relief',''))].append(c)
        self.steps = sum(len(g) for g in batches.values())
        if not preview:
            blend_keys=set()
            for kind in ('LEVEL','TEXT', 'HOLE', 'BLEND'):
                if kind=='BLEND' and self.r:
                    old=0
                    for k in list(batches):
                        if k[0]=='BLEND':
                            old+=len(batches.pop(k))
                    for b in self.now.candidates:
                        if b.kind=='BLEND' and b.eligible:
                            batches[('BLEND',b.body,'')].append(b)
                            blend_keys.add(b.key)
                    new=sum(len(v) for k,v in batches.items() if k[0]=='BLEND')
                    self.steps+=new-old
                    self.report.row('블렌드 재검사','초기 %d그룹 / 선행 편집 후 %d그룹'%(old,new))
                if kind=='HOLE' and self.revision and self.d:
                    for k in list(batches):
                        if k[0]=='HOLE':
                            self.steps-=len(batches.pop(k))
                    for hole in self.now.candidates:
                        if hole.kind=='HOLE' and hole.eligible:
                            batches[('HOLE',hole.body,'')].append(hole)
                            self.steps+=1
                for key, group in batches.items():
                    if key[0] == kind:
                        for i in range(0, len(group), 32):
                            chunk = group[i:i+32]
                            self.apply_batch(chunk)
                            self.steps_done += len(chunk)
                            pulse(self.report,'편집 결과 확인',self.steps_done,self.steps)
            if self.steps_done:
                initial={c.key for c in self.start.candidates if c.eligible}
                fresh=[c for c in self.now.candidates if c.eligible and c.key not in initial and c.kind=='LEVEL']
                if fresh:
                    self.report.row('추가 검사','새 후보 %d개'%len(fresh))
                    self.steps+=len(fresh)
                    for c in fresh:
                        self.apply_batch([c])
                        self.steps_done+=1
            # Retry failed holes and strokes only on changed geometry. Refresh
            # every kind independently and limit retries to avoid endless Heal.
            if self.steps_done:
                retried=set()
                for turn in range(3):
                    start_rev=self.revision
                    for kind in ('BLEND','TEXT','HOLE'):
                        if not self.limits[kind] or (kind=='BLEND' and turn>=2):
                            continue
                        more=collections.defaultdict(list)
                        for b in self.now.candidates:
                            if b.kind!=kind or not b.eligible:
                                continue
                            if kind=='BLEND':
                                if b.key in blend_keys:
                                    continue
                                blend_keys.add(b.key)
                            elif b.key in self.attempted:
                                if (b.key not in self.deferred or b.key in retried or
                                        self.attempted[b.key]>=self.revision):
                                    continue
                                retried.add(b.key)
                                self.report.row('재시도',self.deferred[b.key][1],b)
                            more[b.body].append(b)
                        if not more:
                            continue
                        n=sum(len(v) for v in more.values())
                        self.report.row({'BLEND':'블렌드 추가 검사','TEXT':'음각 재검사',
                                         'HOLE':'홀 재검사'}[kind],'후보 %d개'%n)
                        self.steps+=n
                        for group in more.values():
                            for i in range(0,len(group),32):
                                self.apply_batch(group[i:i+32])
                                self.steps_done+=len(group[i:i+32])
                    if self.revision==start_rev:
                        break
            if self.d>0:
                self.final_holes()
            for c,detail in self.deferred.values():
                self.record(c,'실패',detail)
            tracked=set()
            residual=0
            for c in self.now.candidates:
                tracked.update(c.tags)
                if c.kind=='HOLE' and self.d and c.size<=self.d+1.e-7 and not getattr(c,'preserved',False):
                    residual+=1
                    why=self.deferred.get(c.key,(None,''))[1] or c.reason or '최종 형상에서 재검출'
                    self.report.row('잔여 홀 후보',why,c)
                if c.kind=='TEXT' and c.eligible:
                    self.report.row('잔여 음각 후보','최종 형상에서 재검출',c)
            if self.d:
                other=0
                for f in self.now.rows:
                    if (f.kind!=CYL or f.sign!=-1 or f.tag in tracked or
                            not EPS<2*f.radius<=self.d+1.e-7 or
                            (f.span is not None and f.span<math.pi-ANGLE_EPS)):
                        continue
                    other+=1
                    suspect=Candidate('HOLE',[f],2*f.radius,self.d,'홀로 확정하지 않은 내측 원통면')
                    self.report.row('미분류 원통면','각도 미확인' if f.span is None else
                                    '원통각 %.2f° · 장공 또는 열린 홈 포함 가능'%math.degrees(f.span),suspect)
                self.report.row('홀 최종 검사','상한 이내 잔여 후보 %d개 · 미분류 내측 원통면 %d개'%(residual,other))
                if residual:
                    self.notes.append('잔여 홀 후보 %d개'%residual)
            self.report.row('최종', self.now.brief())
        count = self.count
        msg = '홀 %d개, 블렌드 %d그룹, 음각 %d개' % (count['HOLE'], count['BLEND'], count['TEXT'])
        if self.step_mm:
            msg+=' · 단차 %d개'%count['LEVEL']
        if preview:
            return 'preview', '미리보기 후보 ' + msg + ' · PRT 저장 안 함'
        if not count['HOLE'] and not count['BLEND'] and not count['TEXT'] and not count['LEVEL']:
            if count['fail']:
                return 'error', '모든 대상 처리 실패 · ' + self.first_edit_error[:300]
            return 'unchanged', '조건에 맞는 형상을 찾지 못했습니다.'
        if count['fail'] or count['warn'] or self.notes:
            return 'partial', msg + ' 처리 · 실패 %d개 · CSV 확인 필요' % count['fail']
        return 'ok', msg + ' 처리 완료'


def safe_cell(s):
    # Keep arbitrary NX error messages as text when opening CSV in Excel.
    s = str(s).replace('\r', ' ').replace('\n', ' ')
    return "'" + s if s.lstrip().startswith(('=', '+', '-', '@')) else s


def close_copy(part):
    part.Close(NXOpen.BasePart.CloseWholeTree.FalseValue,
               NXOpen.BasePart.CloseModified.CloseModified, None)


def ensure_copy(session, path):
    work = session.Parts.Work
    if work is None or os.path.normcase(os.path.realpath(work.FullPath)) != os.path.normcase(os.path.realpath(path)):
        raise RuntimeError('NX 작업 파트가 지정한 파일과 일치하지 않습니다. 편집을 중단합니다.')
    return work


class MissingPart(RuntimeError):
    """Only a proven file-search failure is eligible for search retries."""


def load_rows(status, report=None):
    if status is None:
        return []
    try:
        def field(method, i, fallback):
            try:
                return getattr(status, method)(i)
            except Exception:
                return fallback
        rows = []
        for i in range(status.NumberUnloadedParts):
            name = str(field('GetPartName', i, '') or '(파일명 미제공)')
            code = field('GetStatus', i, None)
            desc = str(field('GetStatusDescription', i, '') or '(설명 미제공)')
            rows.append((name, code, desc))
        return rows
    finally:
        try:
            status.Dispose()
        except Exception as err:
            if report is not None:
                report.row('정리 진단', 'PartLoadStatus.Dispose · ' + one_line(err))


def is_missing(code, desc):
    s = ' '.join(str(desc).lower().split())
    return (str(code) == '641044' or
            ('find file using current search options' in s and 'unloaded' in s))


def describe_load(row):
    name, code, desc = row
    return 'NX %s · %s · %s' % (code if code is not None else '?', name, desc)


def verify_rows(rows, phase, report):
    failures = []
    for row in rows:
        if str(row[1]) in ('0', '641058') and not is_missing(row[1], row[2]):
            report.row('로드 안내', phase + ' · ' + describe_load(row))
        else:
            report.row('로드 진단', phase + ' · ' + describe_load(row))
            failures.append(row)
    if failures:
        fatal = [r for r in failures if not is_missing(r[1], r[2])]
        if fatal:
            raise RuntimeError(phase + ' · ' + describe_load(fatal[0]) + ' · 전체 내역은 CSV 확인')
        raise MissingPart(phase + ' · ' + describe_load(failures[0]) +
                          (' 외 %d건' % (len(failures)-1) if len(failures) > 1 else ''))


def _read(obj, attr, default=None):
    try:
        return getattr(obj, attr)
    except Exception:
        return default


def direct_components(part):
    root = part.ComponentAssembly.RootComponent
    return list(root.GetChildren()) if root is not None else []


def local_bodies(part):
    # Part.Bodies is the prototype collection. Also reject any occurrence
    # returned by an assembly context, even if its layer is visible.
    for body in part.Bodies:
        if getattr(body, 'IsOccurrence', False):
            continue
        owner = getattr(body, 'OwningPart', None)
        if owner is not None and owner.Tag != part.Tag:
            continue
        yield body


def _native_path(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _tag_value(value):
    if isinstance(value,(tuple,list)):
        if len(value)!=1:
            raise RuntimeError('NX 단일 태그 응답 형식을 확인할 수 없습니다.')
        value = value[0]
    return getattr(value,'Tag',value)


def _open_documents(session):
    docs = {}
    for attr in ('BaseWork','BaseDisplay','Work','Display'):
        doc = _read(session.Parts,attr)
        if doc is not None and _read(doc,'Tag'):
            docs[doc.Tag] = doc
    try:
        for doc in session.Parts:
            if _read(doc,'Tag'):
                docs[doc.Tag] = doc
    except Exception:
        pass
    return list(docs.values())


def _by_path(session, path):
    key = _native_path(path)
    return next((p for p in _open_documents(session)
                 if _read(p,'FullPath') and _native_path(p.FullPath)==key),None)


def _native_tag_object(session,tag):
    val = _tag_value(tag)
    for obj in _open_documents(session):
        if obj.Tag==val:
            return obj
    for cls,method in ((_read(NXOpen,'TaggedObjectManager'),'GetTaggedObject'),
                       (_read(_read(NXOpen,'Utilities'),'NXObjectManager'),'Get')):
        getter = _read(cls,method)
        if getter:
            try:
                obj = getter(val)
                if obj is not None:
                    return obj
            except Exception:
                pass
    return None


def _native_api(uf,model,name):
    for group in (model,_read(uf,'Modl'),_read(uf,'Modeling')):
        fn = _read(group,name)
        if callable(fn):
            return fn
    return None


def _native_enum(group,names):
    for name in names:
        v = _read(group,name)
        if v is not None:
            return v
    raise RuntimeError('NX 열거형을 확인할 수 없습니다. '+str(group)+' / '+', '.join(names))


def _show_part(session, part, report):
    if _read(_read(session.Parts,'Work'),'Tag')!=part.Tag:
        value = session.Parts.SetDisplay(part,False,False)
        if isinstance(value,(tuple,list)) and len(value)>1 and value[-1] is not None:
            rows = load_rows(value[-1],report)
            verify_rows(rows,'Idealized Part 표시',report)
    active = ensure_copy(session,part.FullPath)
    if active.Tag!=part.Tag:
        raise RuntimeError('NX 작업 파트 태그가 다릅니다. 원본 편집을 중단합니다.')
    return active


def _idealized_document(session,sf,master,solids,fem_path,ip_path,report):
    # A temporary FEM asks NX itself to instantiate its CAE master relationship.
    # No solve, no user FEM output. Select only this prototype's own solids.
    fem = None
    create = _read(sf,'CreateFem')
    tags = [s.Tag for s in solids]
    if callable(create):
        report.row('생성 API','UF.Sf.CreateFem · 원본 자체 솔리드 %d개 · 임시 FEM' % len(tags))
        try:
            handle = create(fem_path,master.Tag,ip_path,False,len(tags),tags,
                            'NX NASTRAN','Structural',0,[])
        except TypeError:
            # Some Python UF wrappers derive the counts from the two arrays.
            if os.path.exists(ip_path) or os.path.exists(fem_path) or _by_path(session,ip_path) or _by_path(session,fem_path):
                raise
            handle = create(fem_path,master.Tag,ip_path,False,tags,'NX NASTRAN','Structural',[])
        fem = _native_tag_object(session,handle) if handle else None
        if fem is None:
            fem = _by_path(session,fem_path)
    else:
        cae = _read(NXOpen,'CAE')
        if cae is None:
            raise RuntimeError('NXOpen.CAE 및 UF.Sf.CreateFem을 찾지 못했습니다.')
        report.row('생성 API','CAE.FemCreationOptions.SetCadData · 임시 FEM')
        fem = session.Parts.NewBaseDisplay(fem_path,master.PartUnits)
        opts = fem.NewFemCreationOptions()
        sync = fem.NewFemSynchronizeOptions()
        try:
            opts.SetAutoGenIdeal(False)
            opts.SetCadData(master,ip_path)
            opts.SetGeometryOptions(cae.FemCreationOptions.UseBodiesOption.SelectedBodies,solids,sync)
            ax = _native_enum(cae.BaseFemPart.AxisymAbstractionType,
                              ('None','NoneValue','None_','_None','NotSet'))
            opts.SetSolverOptions('NX NASTRAN','Structural',ax)
            opts.SetDescription([])
            fem.FinalizeCreation(opts)
        finally:
            for item in (opts,sync):
                release = _read(item,'Dispose')
                if release:
                    release()
    if fem is None or fem.Tag==master.Tag or _native_path(fem.FullPath)!=_native_path(fem_path):
        raise RuntimeError('임시 FEM 문서를 식별하지 못했습니다.')
    ip = _read(fem,'IdealizedPart')
    if ip is None:
        ip = _by_path(session,ip_path)
    if ip is None and callable(_read(sf,'FemAskCadPart')):
        tag = sf.FemAskCadPart(fem.Tag)
        ip = _native_tag_object(session,tag[0] if isinstance(tag,(tuple,list)) else tag)
    if ip is None or ip.Tag in (master.Tag,fem.Tag) or _native_path(ip.FullPath)!=_native_path(ip_path):
        raise RuntimeError('NX가 생성한 Idealized Part 경로가 요청한 임시 경로와 다릅니다.')
    return fem,ip


def _verify_master(session, sf, ip, master, source, staged, report):
    doc = ensure_copy(session,staged)
    if (ip.Tag!=doc.Tag or doc.Tag==master.Tag or _native_path(master.FullPath)!=_native_path(source)
            or _native_path(source)==_native_path(staged)):
        raise RuntimeError('원본과 Idealized Part의 경로 또는 작업 파트가 다릅니다.')
    if not sf.IsIdealizedPart(doc.Tag):
        raise RuntimeError('NX에서 생성한 파일이 Idealized Part로 인식되지 않습니다.')
    actual = _tag_value(sf.IdealizedPartAskMasterPart(doc.Tag))
    if actual!=master.Tag:
        raise RuntimeError('Idealized Part와 연결된 원본 Master Part가 다릅니다.')
    direct = direct_components(doc)
    if len(direct)!=1:
        raise RuntimeError('Idealized Part 안의 Master 컴포넌트가 1개가 아닙니다. 확인 수 %d개' % len(direct))
    ref = direct[0]
    proto = _read(ref,'Prototype')
    if proto is None or _read(proto,'Tag')!=master.Tag:
        raise RuntimeError('Master 컴포넌트가 로드되지 않았거나 원본과 일치하지 않습니다.')
    report.row('원본 연결 확인','IsIdealizedPart=True · Master='+source)
    return ref


def _check_promotions(uf, model, ip, solids, report):
    bodies = [b for b in local_bodies(ip) if b.IsSolidBody]
    if not bodies or len(bodies)!=len(solids):
        raise RuntimeError('Promote 결과 솔리드 수 불일치 · 원본 %d / 결과 %d' % (len(solids),len(bodies)))
    ask = _native_api(uf,model,'AskPromFeatOfSolid')
    base = _native_api(uf,model,'PromMapObjectDown')
    bases = set()
    for i,body in enumerate(bodies):
        pulse(report,'Promote 연결 검사',i,len(bodies),'개')
        if ask:
            if not _tag_value(ask(body.Tag)):
                raise RuntimeError('Promote 피처가 없는 솔리드입니다. '+str(body.Tag))
        else:
            def is_promotion(feature):
                return ('PROMOTION' in (type(feature).__name__+' '+str(_read(feature,'FeatureType',''))).upper()
                        or str(_read(feature,'FeatureType','')).upper()=='PROMOTE')
            if not any(is_promotion(f) for f in body.GetFeatures()):
                raise RuntimeError('Promote 피처 이력을 확인할 수 없습니다.')
        if base:
            bases.add(_tag_value(base(body.Tag)))
    if base and bases!={b.Tag for b in solids}:
        raise RuntimeError('Promote한 바디의 원본이 지정한 자체 솔리드 집합과 다릅니다.')
    report.row('Promote 확인','자체 솔리드 %d개 · 피처 확인%s' % (
        len(bodies),' · 원본 바디 일치' if base else ' · 바디 태그 역조회 API 없음'))
    return bodies


def _promote_local(session,uf,model,ip,component,solids,report):
    # Resolve all occurrences prior to promotion. Afterwards a promoted
    # occurrence's Prototype may already be the new promoted body.
    current = [b for b in local_bodies(ip) if b.IsSolidBody]
    if current:
        _check_promotions(uf,model,ip,solids,report)
        report.row('Promote','NX가 자동으로 승격한 모든 바디의 연결 확인')
        return
    create = _native_api(uf,model,'CreatePromotion')
    occurrences = []
    for i,b in enumerate(solids):
        pulse(report,'승격할 원본 바디 확인',i,len(solids),'개')
        occ = component.FindOccurrence(b)
        if occ is None or not occ.IsOccurrence or occ.Tag==b.Tag:
            raise RuntimeError('원본 바디의 occurrence를 찾지 못했습니다. Master의 Reference Set을 확인하세요.')
        proto = _read(occ,'Prototype')
        if proto is not None and proto.Tag!=b.Tag:
            raise RuntimeError('원본 occurrence와 바디가 일치하지 않습니다.')
        occurrences.append(occ)
    if len(set(o.Tag for o in occurrences))!=len(solids):
        raise RuntimeError('동일한 occurrence가 여러 바디에서 조회되었습니다.')
    for i,occ in enumerate(occurrences):
        pulse(report,'Promote · 바디 승격',i,len(occurrences),'개',True)
        if session.Parts.Work.Tag!=ip.Tag:
            raise RuntimeError('Promote 작업 대상이 변경되었습니다.')
        if create:
            feature = _tag_value(create(occ.Tag))
            if not feature:
                raise RuntimeError('UF CreatePromotion 피처 생성 실패')
        else:
            factory = ip.Features.CreatePromotionBuilder
            builder = factory(_read(NXOpen.Features.Promotion,'Null'))
            try:
                if not builder.Associative:
                    builder.Associative=True
                if builder.ConvertToLinkedBody:
                    builder.ConvertToLinkedBody=False
                if builder.Body.Add(occ) is False:
                    raise RuntimeError('승격 바디를 추가하지 못했습니다.')
                feat=builder.CommitFeature()
                if feat is None or feat.GetFeatureErrorMessages():
                    raise RuntimeError('연관 Promote 피처 커밋 실패')
            finally:
                builder.Destroy()
    _check_promotions(uf,model,ip,solids,report)


def _save_native(ip,path):
    status = ip.Save(_native_enum(NXOpen.BasePart.SaveComponents,('FalseValue','False','False_')),
                     _native_enum(NXOpen.BasePart.CloseAfterSave,('FalseValue','False','False_')))
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('Idealized Part 저장 실패 · 저장되지 않은 파트나 객체가 있습니다.')
        finally:
            status.Dispose()
    if not os.path.isfile(path) or os.stat(path).st_size<=0:
        raise RuntimeError('저장된 Idealized Part 파일을 찾지 못했습니다.')


# Panel-specific selection and safeguards. Face numbers refer to the source
# before Promote. NX can reorder faces and replace their tags on each Heal.
PROTECT = ('PROTECT','KEEP','THERM','MOUNT','HEAT','PIPE','EQUIP','RIBBON',
           'REINF','COUPL','장착','열전달','보강','유지','보호')
HARDWARE = ('INSERT','BOLT','WASHER','BRACKET','HARDWARE','HEAT PIPE',
            'HEATPIPE','REINFORC','인서트','볼트','와셔','브래킷','보강')


def identifiers(cfg, key):
    ids = set(re.findall(r'[^\s,;]+', cfg.get(key, '').upper()))
    pattern = r'B[1-9]\d*' if key == 'Bodies' else r'B[1-9]\d*F[1-9]\d*'
    if any(not re.fullmatch(pattern, i) for i in ids):
        raise ValueError(key + ' ID 형식 오류')
    return ids


def options(cfg):
    def limit(flag, key):
        value = float(cfg[key])
        if not math.isfinite(value) or value < 0:
            raise ValueError('유효하지 않은 설정 ' + key)
        return value if cfg[flag] == 'True' else 0.
    return dict(hole_mm=limit('Holes','MaxHole'), blend_mm=limit('Blends','MaxBlend'),
                engraving_mm=limit('Engrave','MaxEngrave'), engraving_mode='recessed',
                step_mm=limit('Steps','MaxStep'), preview=cfg['Action']=='assyscan')


def signature(kind, bounds, radius):
    return (int(kind), tuple(round(x,4) for x in bounds),
            round(radius,5) if kind == CYL else 0.)


def row_signature(f):
    return signature(f.kind, f.bounds, f.radius)


def source_face(model, face):
    kind, point, axis, box, radius, extra, sign = model.AskFaceData(face.Tag)
    return signature(kind, box, radius)


def source_name(session, uf, model, face):
    names = [_read(face, 'Name', '') or '']
    # Some Python UF wrappers omit AskFaceFeats. Try the direct method first.
    try:
        for feat in face.GetFeatures():
            names.append(_read(feat, 'Name', '') or '')
    except Exception:
        try:
            for tag in _native_api(uf, model, 'AskFaceFeats')(face.Tag):
                obj = _native_tag_object(session, tag)
                names.append(_read(obj, 'Name', '') or '')
        except Exception:
            pass
    return ' '.join(names).strip()


def face_map(session, uf, model, numbered, report):
    result = {}
    for bid, body in numbered:
        entries = collections.defaultdict(list)
        for i, face in enumerate(body.GetFaces(), 1):
            fid = bid+'F'+str(i)
            key = source_face(model, face)
            name = source_name(session, uf, model, face)
            entries[key].append((fid, name))
            report.log('%s  Tag %s  UF %s  %s  bounds=%s' %
                       (fid, face.Tag, key[0], name, key[1]))
        result[bid] = entries
    return result


def match_promoted(uf, model, numbered, promoted, maps):
    # No assumed body or face iteration order after creating a native I_PRT.
    bases = _native_api(uf, model, 'PromMapObjectDown')
    pool = {b.Tag:b for b in promoted}
    result = []
    for bid, original in numbered:
        if bases:
            found = [b for b in pool.values() if _tag_value(bases(b.Tag)) == original.Tag]
        else:
            expected = collections.Counter({k:len(v) for k,v in maps[bid].items()})
            found = [b for b in pool.values() if
                     collections.Counter(source_face(model, f) for f in b.GetFaces()) == expected]
        if len(found) != 1:
            raise RuntimeError(bid + ' Promote 대응이 불명확합니다.')
        body = pool.pop(found[0].Tag)
        body.SetName('PANEL_'+bid)
        result.append((bid, body))
    if pool:
        raise RuntimeError('추가 승격 바디 발견')
    return result


class PanelPolicy(object):
    def __init__(self, cfg, numbered, maps, preview=False):
        self.ids = {b.Tag:bid for bid,b in numbered}
        self.preview = preview
        self.selected = [b for bid,b in numbered]
        self.maps = maps
        self.keep = identifiers(cfg,'Keep')
        self.take = identifiers(cfg,'Remove')
        self.marks = identifiers(cfg,'Marks')
        self.auto = cfg.get('AutoRoundHoles') == 'True'
        self.depth = options(cfg)['engraving_mm']
        self.first = True
        known = {fid for group in maps.values() for hits in group.values() for fid,name in hits}
        missing = (self.keep | self.take | self.marks) - known
        if missing:
            raise ValueError('선택한 Body에서 면 ID를 찾지 못했습니다. ' + ', '.join(sorted(missing)))
        self.locked = set()
        self.locked_tags = set()
        self.axes = {}
        self.user_ids = self.keep | self.take | self.marks

    def bodies(self, part):
        if self.preview:
            return self.selected
        result = [b for b in local_bodies(part) if b.Tag in self.ids]
        if len(result) != len(self.ids) or any(not b.IsSolidBody for b in result):
            raise RuntimeError('선택 솔리드가 변경되었습니다.')
        return result

    def filter(self, snap):
        by_tag, blocked, matched = {}, set(), set()
        protected = collections.Counter()
        if self.first and self.auto:
            # Through-holes drilled into a sidewall must not be confused
            # with fasteners through the broad faces of the panel.
            for body in self.ids:
                planes = [f for f in snap.rows if f.body==body and f.kind==PLANE]
                if planes:
                    major = max(planes, key=lambda f: _step_area(snap.part, snap.refs[f.tag], 1.))
                    self.axes[body] = major.direction
        for f in snap.rows:
            bid = self.ids[f.body]
            key = (bid, row_signature(f))
            hits = self.maps[bid].get(key[1], [])
            if len(hits) > 1 and any(i in self.user_ids or n for i,n in hits):
                if any(i in self.user_ids for i,n in hits):
                    raise RuntimeError('같은 위치의 면을 구분할 수 없습니다. ' + bid)
                blocked.add(f.tag)
            fid, name = hits[0] if len(hits)==1 else ('','')
            name = name.upper()
            if fid:
                matched.add(fid)
            by_tag[f.tag] = (fid, name)
            if (fid in self.keep or any(k in name for k in PROTECT)
                    or key in self.locked or (bid,f.tag) in self.locked_tags):
                blocked.add(f.tag)
            if f.tag in blocked:
                self.locked.add(key)
                self.locked_tags.add((bid,f.tag))
                protected[key] += 1
        if self.first:
            # A lost name could be a protected feature. Do not edit an
            # unverified promotion or silently apply a different face ID.
            important = self.user_ids | {i for m in self.maps.values() for hits in m.values()
                                        for i,n in hits if any(k in n.upper() for k in PROTECT)}
            if important - matched:
                raise RuntimeError('원본과 면 대응 확인 실패 ' + ', '.join(sorted(important-matched)))
            self.first = False
        snap.protected = protected
        for c in snap.candidates:
            labels = [by_tag[t] for t in c.tags]
            ids = {i for i,name in labels if i}
            c.face_ids = ','.join(sorted(ids)) or '재검출'
            name = ' '.join(n for i,n in labels)
            manual = bool(ids & self.take)
            why = ''
            if blocked.intersection(c.tags) or getattr(c,'base',None) in blocked:
                why = '보호 면 또는 장착·열전달·보강 형상'
            elif c.kind == 'HOLE':
                through = getattr(c,'through',False)
                bolt = any(k in name for k in ('BOLT','FASTENER','체결'))
                if not hasattr(c,'through'):
                    why = '비원형·교차·복합 개구부 보존'
                elif not through and not manual:
                    why = '막힌 홀 보존 · 직접 지정 필요'
                    if c.eligible:
                        c.gate = 'blind'
                elif not (manual or bolt or (self.auto and c.body in self.axes and
                           parallel(c.drill_axis,self.axes[c.body]))):
                    why = '미지정 관통 홀 보존'
            elif c.kind == 'LEVEL':
                if not (manual or 'ASSEMBLY_STEP' in name or '조립단차' in name):
                    why = '미지정 단차·두께 변화 보존'
            elif c.kind == 'TEXT':
                named = bool(ids & self.marks) or 'ENGRAV' in name or '각인' in name
                if (c.relief != 'recessed' or not 0 < c.size <= self.depth + 1.e-7):
                    why = '음각 깊이 또는 방향 제외'
                elif named and c.reason == '문자열 근거 부족 · 보존':
                    c.eligible, c.reason = True, ''
                elif not named and ('추정' in c.method or getattr(c,'stroke',False)):
                    why = '가는 가공 홈 가능 · 각인 면 지정 필요'
            if why:
                c.preserved = True
                c.eligible = False
                c.reason = why if not c.reason else why + ' / ' + c.reason

    def check_protected(self, before, after):
        if before.protected - after.protected:
            raise ValueError('Heal이 보호 대상 면의 형상을 변경했습니다.')


class PanelReport(object):
    def __init__(self, folder, action):
        self.monitor = self
        self.stop = os.path.join(folder, action+'.stop')
        self.text = io.open(os.path.join(folder,'nx.log'),'a',encoding='utf-8-sig')
        self.file = io.open(os.path.join(folder,'idealization.csv'),'x',encoding='utf-8-sig',newline='')
        self.writer = csv.writer(self.file)
        self.writer.writerow(['상태','분류','유형','원본 면 ID','크기 mm','중심 mm','근거','상세'])
        self.poll = -1.

    def update(self, stage, done=None, total=0, unit='', force=False):
        now = time.monotonic()
        if force or now-self.poll > .15:
            self.poll = now
            if os.path.isfile(self.stop):
                raise StopRequested('사용자 중지 · ' + stage)

    def log(self, text):
        self.text.write(time.strftime('%H:%M:%S  ')+str(text)+'\n')

    def row(self, state, msg='', c=None):
        fields = [state,'','','','','','',msg]
        if c:
            fields[1:7] = [c.kind,getattr(c,'profile',c.kind),getattr(c,'face_ids',''),
                           '%.6g'%c.size, ','.join('%.6g'%x for x in c.center),c.method]
        self.writer.writerow([safe_cell(x) for x in fields])
        self.log('  '.join(x for x in fields if x))
        self.text.flush()
        self.file.flush()

    def close(self):
        self.file.close()
        self.text.close()


def open_panel(session, path, report):
    part, status = session.Parts.OpenBaseDisplay(path)
    rows = load_rows(status, report)
    if part is None:
        raise RuntimeError('PRT 열기 실패 ' + path)
    if not part.IsFullyLoaded:
        rows.extend(load_rows(part.LoadFully(),report))
    verify_rows(rows, 'PRT 열기', report)
    if not part.IsFullyLoaded or unit_factor(part)!=1.:
        raise RuntimeError('완전히 로드된 mm 단위 PRT가 필요합니다.')
    return ensure_copy(session, path)


def select_bodies(part, model, cfg, report):
    wanted = identifiers(cfg,'Bodies')
    direct = cfg['Direct']=='True'
    source = [(b,_read(b,'Name','') or '') for b in local_bodies(part) if b.IsSolidBody]
    def visit(component):
        if component.IsSuppressed:
            return
        proto = component.Prototype
        if not proto.IsFullyLoaded:
            verify_rows(load_rows(proto.LoadThisPartFully(),report),'하위 부품 열기',report)
        for body in local_bodies(proto):
            if body.IsSolidBody:
                occ = component.FindOccurrence(body)
                if occ is not None:
                    source.append((occ, (component.DisplayName or '')+' '+(body.Name or '')))
        for child in component.GetChildren():
            visit(child)
    if not direct:
        for component in direct_components(part):
            visit(component)
    numbered = []
    for i,(body,name) in enumerate(source,1):
        bid = 'B'+str(i)
        report.row('Body',bid+' '+name+' / Tag '+str(body.Tag))
        if (bid not in wanted if wanted else any(k in name.upper() for k in HARDWARE)):
            continue
        areas = [_step_area(part,face,1.) for face in body.GetFaces()
                 if model.AskFaceData(face.Tag)[0] == PLANE]
        if areas:
            numbered.append((bid,body,max(areas)))
    if numbered and not wanted and not direct:
        threshold = .5*max(item[2] for item in numbered)
        numbered = [item for item in numbered if item[2] > threshold]
    if not numbered or wanted - {bid for bid,b,area in numbered}:
        raise RuntimeError('대상 Body ID 또는 패널의 평면을 확인하세요.')
    return [(bid,b) for bid,b,area in numbered]


def master_key(sf, part):
    if not sf.IsIdealizedPart(part.Tag):
        return None
    tag = _tag_value(sf.IdealizedPartAskMasterPart(part.Tag))
    children = direct_components(part)
    if len(children)!=1 or children[0].Prototype.Tag != tag:
        raise RuntimeError('기존 I_PRT의 Master 연결을 확인할 수 없습니다.')
    return _native_path(children[0].Prototype.FullPath)


def execute_panel(session, uf, model, cfg, folder, report):
    job = options(cfg)
    preview, direct = job['preview'], cfg['Direct']=='True'
    source, target = cfg['Source'], cfg['Output']
    if not os.path.isabs(source) or not source.lower().endswith('.prt') or not os.path.isfile(source):
        raise RuntimeError('입력 PRT 경로 오류')
    if not preview and (not target.lower().endswith('.prt') or
                        _native_path(os.path.dirname(target))!=_native_path(folder)
                        or os.path.lexists(target) or _native_path(source)==_native_path(target)):
        raise RuntimeError('출력은 작업 폴더 안의 새 PRT만 가능합니다.')
    if preview and target:
        raise RuntimeError('분석에서는 출력을 지정하지 마세요.')
    first = os.stat(source)
    sf = _read(uf,'Sf')
    tmp = os.path.join(folder,'assylink_'+uuid.uuid4().hex+'.fem')
    if os.path.lexists(tmp) or _by_path(session,source) or (target and _by_path(session,target)):
        raise RuntimeError('새 NX 배치 세션과 빈 작업 경로가 필요합니다.')
    try:
        pulse(report, '부품 확인', force=True)
        report.row('NX ASSY 3.7.7', '분석 전용' if preview else 'I_PRT 수정본' if direct else 'New Idealized Part → Promote')
        # Direct input is edited only on an exclusive copy, never by opening
        # the supplied file for editing or by saving any master component.
        if direct and not preview:
            with io.open(source,'rb') as src, io.open(target,'xb') as dst:
                shutil.copyfileobj(src,dst)
        original = open_panel(session, target if direct and not preview else source, report)
        numbered = select_bodies(original, model, cfg, report)
        solids = [b for bid,b in numbered]
        maps = face_map(session, uf, model, numbered, report)
        chosen = numbered
        part = original
        if not preview:
            if direct:
                previous_master = master_key(sf, part)
            else:
                if sf is None or not callable(_read(sf,'IsIdealizedPart')) or not callable(_read(sf,'IdealizedPartAskMasterPart')):
                    raise RuntimeError('NX UF.Sf Idealized Part 검증 API 없음')
                if sf.IsIdealizedPart(original.Tag):
                    raise RuntimeError('이미 Idealized Part입니다. [I_PRT 추가]에서 등록하세요.')
                fem,part = _idealized_document(session,sf,original,solids,tmp,target,report)
                part = _show_part(session,part,report)
                close_copy(fem)
                ref = _verify_master(session,sf,part,original,source,target,report)
                _promote_local(session,uf,model,part,ref,solids,report)
                bodies = _check_promotions(uf,model,part,solids,report)
                chosen = match_promoted(uf,model,numbered,bodies,maps)
            ensure_copy(session,target)
        job['policy'] = PanelPolicy(cfg,chosen,maps,preview)
        runner = Runner(session,part,model,job,report)
        status, message = runner.process(preview)
        report.row('판정 '+status,message)
        if status == 'error' or runner.count['fail']:
            raise RuntimeError('실패한 편집이 있어 결과 등록 중단 · ' + runner.first_edit_error[:350])
        pulse(report, '저장 전 검사', force=True)
        ids = [bid for bid,b in numbered]
        body_count = len(ids)
        face_count = len(runner.now.rows)
        volume = runner.now.volume
        if not preview:
            if volume is None:
                raise RuntimeError('저장 전 체적을 확인할 수 없습니다.')
            ensure_copy(session,target)
            if not direct:
                _verify_master(session,sf,part,original,source,target,report)
                _check_promotions(uf,model,part,solids,report)
            _save_native(part,target)
            close_copy(part)
            part = open_panel(session,target,report)
            if direct:
                if master_key(sf, part)!=previous_master:
                    raise RuntimeError('기존 I_PRT의 Master 연결 변경')
                all_bodies = [b for b in local_bodies(part) if b.IsSolidBody]
                bodies = [b for i,b in enumerate(all_bodies,1) if 'B'+str(i) in ids]
            else:
                _verify_master(session,sf,part,original,source,target,report)
                bodies = _check_promotions(uf,model,part,solids,report)
                ids = ['B'+str(i+1) for i in range(len(bodies))]
            new_volume = query_mass_volume(model,bodies)
            if (len(bodies)!=body_count or sum(len(b.GetFaces()) for b in bodies)!=face_count
                    or new_volume is None or not math.isclose(volume,new_volume,rel_tol=1.e-6,abs_tol=1.e-5)):
                raise RuntimeError('저장 후 재열기 시 Body, 면 수 또는 체적 불일치')
            report.row('재열기 확인', '%d Body / %d면 / %.9g mm³'%(len(bodies),face_count,new_volume))
            close_copy(part)
        now = os.stat(source)
        if (first.st_size,first.st_mtime_ns)!=(now.st_size,now.st_mtime_ns):
            raise RuntimeError('실행 중 원본 PRT 변경')
        return ','.join(ids), face_count, volume, message
    finally:
        # A unique temporary structural FEM is used solely for the native
        # master link. It is not a meshed analysis or a user FEM deliverable.
        for path in (tmp,target,source):
            doc = _by_path(session,path) if path else None
            if doc is not None:
                try:
                    close_copy(doc)
                except Exception as exc:
                    report.row('정리 진단', one_line(exc))
        if os.path.isfile(tmp) and _by_path(session,tmp) is None:
            os.remove(tmp)


def main():
    global NXOpen
    folder = base64.b64decode('__PANEL_DIRECTORY_B64__').decode('utf-8')
    action = '__PANEL_ASSY_ACTION__'
    def path(suffix):
        return os.path.join(folder,action+suffix)
    report = None
    try:
        if action not in ('assyscan','assy'):
            raise ValueError('Panel Lab에서 실행해야 합니다.')
        report = PanelReport(folder,action)
        with io.open(path('.ini'),'r',encoding='utf-8-sig') as stream:
            cfg = dict(line.rstrip('\r\n').split('=',1) for line in stream if '=' in line)
        if cfg['Action'] != action:
            raise ValueError('실행 설정 불일치')
        import NXOpen
        import NXOpen.UF
        import NXOpen.Features
        import NXOpen.Assemblies
        try:
            import NXOpen.CAE
        except ImportError:
            pass
        try:
            import NXOpen.Utilities
        except ImportError:
            pass
        session = NXOpen.Session.GetSession()
        uf = NXOpen.UF.UFSession.GetUFSession()
        model = getattr(uf,'Modeling',None)
        ids, count, volume, message = execute_panel(session,uf,model if model is not None else uf.Modl,
                                                   cfg,folder,report)
        pulse(report, '완료', force=True)
        with io.open(path('.ok'),'x',encoding='utf-8') as stream:
            stream.write('%s\n%d\n%.17g\n%s\n'%(ids,count,volume or 0.,one_line(message)))
    except Exception as exc:
        msg = failure_message(exc)
        if report:
            report.row('중단', msg)
            report.log(traceback.format_exc())
        with io.open(path('.error'),'x',encoding='utf-8') as stream:
            stream.write(msg)
        raise
    finally:
        if report:
            report.close()


if __name__ == '__main__':
    main()
