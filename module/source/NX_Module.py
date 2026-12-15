# -*- coding: utf-8 -*-
# NX_ASSY_37_ENTRYPOINT
"""NX Module 3.7.8 | NX ASSY Idealizer 3.7.7 derivative | Windows / NX 2007.
One saved assembly -> one native Idealized Part -> one native structural FEM.
Run NX_Module_3.7.8.exe or use Tools > Journal > Play on this file in NX.
The original assembly is never saved. No external Python packages required.
"""
from __future__ import print_function
import collections
import contextlib
import hashlib
import itertools
import struct
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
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


class RunMonitor(object):
    """A per-run, nonblocking UI bridge. Never call NX on a background thread."""
    def __init__(self, jobfile, inputs):
        self.stop_path = jobfile + '.stop'
        self.live_path = jobfile + '.live'
        self.path = jobfile + '.progress.json'
        self.total = max(1,len(set(os.path.normcase(x) for x in inputs)))
        self.source = os.path.basename(inputs[0])
        self.done = 0
        self.seq = 0
        self.stopping = False
        self.last_write = self.last_poll = -10.
        self.last_stage = ''
        self.problem = ''

    def requested(self, force=False):
        now = time.monotonic()
        if not self.stopping and (force or now-self.last_poll >= .15):
            self.last_poll = now
            self.stopping = os.path.isfile(self.stop_path)
        return self.stopping

    def update(self, stage, done=None, total=0, unit='개', force=False, check=True):
        if check and self.requested(force):
            raise StopRequested('사용자 중지 요청 · ' + stage)
        now = time.monotonic()
        if not force and now-self.last_write < .35:
            return
        self.last_write, self.last_stage = now, stage
        completed, count = self.done, self.total
        pct = min(100, int(100 * completed / max(count,1)))
        overall = '처리 %d / 확인 %d개 · %d%%' % (completed,count,pct)
        detail = ''
        if done is not None:
            if total:
                detail = str(max(0,min(100, int(100*done/total))))
                stage += ' · %s / %s%s' % (format(done,','), format(total,','),unit)
            else:
                stage += ' · %s%s' % (format(done,','),unit)
        self.seq += 1
        obj = dict(file=self.source,stage=stage,overall=overall,percentage=str(pct),
                   detail_percent=detail,seq=str(self.seq))
        # Never truncate a status file that the launcher might be reading.
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='wb',dir=os.path.dirname(self.path),
                                             prefix='nx_progress_',suffix='.tmp',delete=False) as out:
                tmp = out.name
                out.write(json.dumps(obj,ensure_ascii=False).encode('utf-8'))
            os.replace(tmp,self.path)
            tmp = None
            self.problem = ''
        except OSError as exc:
            self.problem = str(exc)
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def pulse(report, stage, done=None, total=0, unit='개', force=False):
    mon = getattr(report,'monitor',None)
    if mon is not None:
        mon.update(stage,done,total,unit,force)


def stopped(report):
    mon = getattr(report,'monitor',None)
    return mon is not None and mon.requested(True)


def excluded_name(value, words):
    # Substring matches are case-insensitive and apply to leaf file names only.
    # An M3 hardware token includes M3x10, but never M30, M31 or M3.5.
    leaf = str(value or '').replace('\\','/').rsplit('/',1)[-1].casefold()
    for word in words:
        if re.fullmatch(r'm[0-9]+',word):
            if re.search(re.escape(word)+r'(?![0-9]|[.,][0-9])',leaf):
                return word
        elif word and word in leaf:
            return word
    return ''


def exclusion_list(text):
    return tuple(v.strip().casefold() for v in (text or '').split(',') if v.strip())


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
            if not close and c.form=='삼각형' and c.scale<=12 and os.environ.get('NX37_TRIANGLE')=='1':
                close=[c]
                c.method='단독 삼각 음각 · 가공 홈도 포함 가능'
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
                 report=None, preview=False, stage='후보 검사', step_mm=0.):
        self.rows, self.refs, self.sheet_count = [], {}, 0
        solids = []
        self.no_angle = 0
        self.no_label = 0
        pulse(report,stage+' · 면 목록 읽기',force=True)
        faces_by_body = []
        total = 0
        for body in local_bodies(part):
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
            raise RuntimeError('편집 가능한 솔리드가 없습니다. Box 승격 결과와 바디 종류를 확인하세요.')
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
    if any(getattr(c,'complex_bore',False) for c in targets) and (
            before.volume is None or after.volume is None):
        raise ValueError('복합 홀 체적 검증 불가')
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
        return Snapshot(self.part, self.model, self.factor, self.d, self.r, self.depth, self.mode,
                        report=self.report if allow_stop else None,preview=self.preview,stage=stage,step_mm=self.step_mm)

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
        choices=[a for a in mid.candidates if a.kind=='HOLE' and a.eligible and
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
                    set(restored.by_key) != set(self.now.by_key)):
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
                if c.kind=='HOLE' and self.d and c.size<=self.d+1.e-7:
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
            return 'partial', msg + ' 처리 · 실패 %d개' % count['fail']
        return 'ok', msg + ' 처리 완료'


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


class OptionUnavailable(RuntimeError):
    pass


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
            raise RuntimeError(phase + ' · ' + describe_load(fatal[0]) + '')
        raise MissingPart(phase + ' · ' + describe_load(failures[0]) +
                          (' 외 %d건' % (len(failures)-1) if len(failures) > 1 else ''))


# Collect string metadata before closing the NX document. Promote mode opens
# the true master as a reference. Only fresh outputs may be saved.
DEFAULT_EXCLUDE = 'insert, 인서트, hscs, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, washer'


def _read(obj, attr, default=None):
    try:
        return getattr(obj, attr)
    except Exception:
        return default


def _text(value):
    if isinstance(value, (tuple, list)):
        value = value[0] if value else ''
    return value.strip() if isinstance(value, str) else ''


def direct_components(part):
    root = part.ComponentAssembly.RootComponent
    return list(root.GetChildren()) if root is not None else []


@contextlib.contextmanager
def _temporary_load_options(options, report):
    """Remember original values before setters (even a rejected setter may mutate NX)."""
    saved = []
    def read(key):
        if key != 'SearchDirectories':
            return getattr(options, key)
        dirs, flags = options.GetSearchDirectories()
        pair = (list(dirs or []), list(flags or []))
        if len(pair[0]) != len(pair[1]):
            raise ValueError('검색 폴더와 하위 검색 설정의 개수가 다릅니다.')
        return pair

    def write(key, value):
        if key == 'SearchDirectories':
            options.SetSearchDirectories(*value)
        else:
            setattr(options, key, value)

    def change(key, value):
        prior = read(key)
        if prior != value:
            saved.append((key, prior))
            write(key, value)
        actual = read(key)
        shown = '%d개' % len(actual[0]) if key == 'SearchDirectories' else str(actual)
        report.row('로드 설정', '%s = %s' % (key, shown))
        if actual != value:
            raise RuntimeError(key + ' 설정이 적용되지 않았습니다.')

    primary = None
    try:
        yield read, change
    except BaseException as exc:
        primary = exc
        raise
    finally:
        failures = []
        # Attempt every restoration even if another setter or the logger fails.
        for key, old in reversed(saved):
            try:
                try:
                    same = read(key) == old
                except Exception:
                    same = False
                if not same:
                    write(key, old)
            except Exception as exc:
                failures.append(key + ' · ' + one_line(exc))
        for key, old in saved:
            try:
                if read(key) != old:
                    failures.append(key + ' 값 불일치')
            except Exception as exc:
                failures.append(key + ' 확인 불가 · ' + one_line(exc))
        if failures:
            msg = 'NX 로드 설정 복원 실패 · ' + ', '.join(failures)
            if primary is None:
                raise RuntimeError(msg)
            try:
                report.row('복원 오류', msg)
            except Exception:
                pass
            try:
                primary.nx_option_restore_error = msg
            except Exception:
                pass


@contextlib.contextmanager
def load_method(session, mode, source_dir, requested_dir, report):
    if mode == '기존 NX 설정':
        yield
        return
    try:
        opts = session.Parts.LoadOptions
    except Exception as exc:
        raise OptionUnavailable('LoadOptions · ' + one_line(exc))
    with _temporary_load_options(opts, report) as pair:
        read, change = pair
        try:
            change('AllowSubstitution', False)
            if mode == '검색 폴더':
                dirs, flags = read('SearchDirectories')
                paths, recurse, positions = [], [], {}
                for folder, deep in [(requested_dir, False), (source_dir, False)] + list(zip(dirs, flags)):
                    if not folder:
                        continue
                    key = os.path.normcase(os.path.normpath(folder))
                    if key in positions:
                        index = positions[key]
                        recurse[index] = recurse[index] or deep
                    else:
                        positions[key] = len(paths)
                        paths.append(folder)
                        recurse.append(deep)
                if not paths:
                    raise ValueError('검색 폴더를 지정할 수 없습니다.')
                report.row('검색 위치', ' / '.join(x for x in (requested_dir, source_dir) if x)
                           + ' · 기존 NX 검색 폴더 %d개' % len(dirs))
                change('SearchDirectories', (paths, recurse))
                method = NXOpen.LoadOptions.LoadMethod.SearchDirectories
            else:
                method = NXOpen.LoadOptions.LoadMethod.AsSaved
            change('ComponentLoadMethod', method)
        except Exception as exc:
            raise OptionUnavailable(mode + ' · ' + one_line(exc))
        yield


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


def _fem_cad_tags(sf, fem, report):
    # Python wrappers may expose the return tag together with the output flag.
    ask = _read(sf, 'FemAskCadPart')
    if not callable(ask):
        return []
    try:
        result = ask(fem.Tag)
        values = result if isinstance(result, (list, tuple)) else (result,)
        tags = [_read(v, 'Tag', v) for v in values]
        return [tag for tag in tags if tag and not isinstance(tag, bool)]
    except Exception as exc:
        report.row('FemAskCadPart', one_line(exc))
        return []


def _resolve_ideal(session, sf, fem, master, requested, previous, names, report):
    # All candidate lookups are read-only. Validate the NX relationship before
    # displaying, modifying or saving anything, even when a pathname matches.
    folder = os.path.dirname(requested)
    nonce = os.path.splitext(os.path.basename(fem.FullPath))[0]
    found, details = {}, []
    def consider(doc, origin):
        tag = _read(doc, 'Tag')
        if not tag or tag in found:
            return
        path = _read(doc, 'FullPath', '') or ''
        info = '%s [%s] %s' % (origin, tag, path or '(미저장)')
        try:
            if tag in (master.Tag, fem.Tag) or tag in previous:
                reason = '기존 문서 또는 원본'
            elif not sf.IsIdealizedPart(tag):
                reason = '이상화 파트 아님'
            elif _tag_value(sf.IdealizedPartAskMasterPart(tag)) != master.Tag:
                reason = 'Master Part가 다릅니다'
            elif path and (os.path.basename(path) != path or os.path.isabs(path)):
                parent, name = os.path.split(path)
                if not os.path.isabs(path) or not os.path.samefile(parent, folder):
                    reason = '입력 폴더 외부'
                elif (os.path.normcase(name) in names or os.path.islink(path)
                      or not name.lower().endswith('.prt') or
                      (os.path.lexists(path) and (not os.path.isfile(path) or os.stat(path).st_nlink > 1))):
                    reason = '기존 파일 또는 잘못된 경로'
                else:
                    reason = ''
            elif path and (os.path.normcase(path) in names or os.path.lexists(path)):
                reason = '기존 파일'
            else:
                reason = ''
        except Exception as exc:
            reason = one_line(exc)
        if not reason:
            found[tag] = doc
        details.append(info + ' · ' + (reason or 'Master 일치'))
        report.row('이상화 파트 확인', details[-1])

    report.row('이상화 요청 경로', requested)
    for attr in ('IdealizedPart', 'AssociatedCadPart'):
        consider(_read(fem, attr), attr)
    for tag in _fem_cad_tags(sf, fem, report):
        consider(_native_tag_object(session, tag), 'FemAskCadPart')
    # Some releases expose the new PRT in Parts before resolving FEM properties.
    # Limit the session fallback to names carrying this run's unique identifier.
    for doc in _open_documents(session):
        path = _read(doc, 'FullPath', '') or ''
        name = os.path.basename(path).lower()
        if name.startswith(nonce.lower()) and name.endswith('.prt'):
            consider(doc, 'Parts')
    if len(found) != 1:
        raise RuntimeError('Master에 연결된 새 Idealized Part %d개 · 요청 %s · NX %s' %
                           (len(found), requested, ' / '.join(details) or '반환된 파트 없음'))
    ip = next(iter(found.values()))
    path = _read(ip, 'FullPath', '') or ''
    if not os.path.isabs(path):
        # For an unnamed NX document, bind a fresh staging path before editing.
        save_as(session, ip, requested)
    report.row('이상화 실제 경로', ip.FullPath)
    return ip


def _idealized_document(session,sf,master,solids,fem_path,ip_path,report):
    # A temporary FEM asks NX itself to instantiate its CAE master relationship.
    # Supply the selected occurrence tags in the master assembly coordinate system.
    previous = {doc.Tag for doc in _open_documents(session)}
    names = {os.path.normcase(n) for n in os.listdir(os.path.dirname(ip_path))}
    fem = None
    create = _read(sf,'CreateFem')
    tags = [s.Tag for s in solids]
    if callable(create):
        report.row('생성 API','UF.Sf.CreateFem · Box 솔리드 %d개 · 임시 FEM' % len(tags))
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
    ip = _resolve_ideal(session,sf,fem,master,ip_path,previous,names,report)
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


def _check_promotions(uf, model, ip, solids, report, allowed=()):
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
    if base and (len(bases)!=len(solids) or not bases.issubset(set(allowed)|{b.Tag for b in solids})):
        raise RuntimeError('Promote한 바디의 원본이 지정한 자체 솔리드 집합과 다릅니다.')
    report.row('Promote 확인','자체 솔리드 %d개 · 피처 확인%s' % (
        len(bodies),' · 원본 바디 일치' if base else ' · 바디 태그 역조회 API 없음'))
    return bodies


def _promote_local(session,uf,model,ip,component,solids,report,master_tags=()):
    # Resolve all occurrences prior to promotion. Afterwards a promoted
    # occurrence's Prototype may already be the new promoted body.
    current = [b for b in local_bodies(ip) if b.IsSolidBody]
    if current:
        _check_promotions(uf,model,ip,solids,report,master_tags)
        report.row('Promote','NX가 자동으로 승격한 모든 바디의 연결 확인')
        return
    create = _native_api(uf,model,'CreatePromotion')
    occurrences = []
    for i,b in enumerate(solids):
        pulse(report,'승격할 원본 바디 확인',i,len(solids),'개')
        occ = find_occurrence(session,uf,component,b)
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
    _check_promotions(uf,model,ip,solids,report,list(master_tags)+[o.Tag for o in occurrences])


def _save_native(ip,path):
    status = ip.Save(_native_enum(NXOpen.BasePart.SaveComponents,('FalseValue','False','False_')),
                     _native_enum(NXOpen.BasePart.CloseAfterSave,('FalseValue','False','False_')))
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('NX 문서 저장 실패 · 저장되지 않은 파트나 객체가 있습니다.')
        finally:
            status.Dispose()
    if not os.path.isfile(path) or os.stat(path).st_size<=0:
        raise RuntimeError('저장된 NX 문서 파일을 찾지 못했습니다.')


def choose_interactive():
    # NX Journal > Play fallback. Native Windows dialogs; no dependency on Tk.
    import ctypes as ct
    from ctypes import wintypes as wt
    class OPENFILENAME(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('owner', wt.HWND), ('instance', wt.HINSTANCE),
                    ('filters', wt.LPCWSTR), ('custom', wt.LPWSTR), ('max_custom', wt.DWORD),
                    ('index', wt.DWORD), ('file', wt.LPWSTR), ('max_file', wt.DWORD),
                    ('title_file', wt.LPWSTR), ('max_title', wt.DWORD), ('dir', wt.LPCWSTR),
                    ('title', wt.LPCWSTR), ('flags', wt.DWORD), ('offset', wt.WORD),
                    ('ext_offset', wt.WORD), ('ext', wt.LPCWSTR), ('data', wt.LPARAM),
                    ('hook', ct.c_void_p), ('template', wt.LPCWSTR), ('reserved', ct.c_void_p),
                    ('reserved_size', wt.DWORD), ('extra_flags', wt.DWORD)]
    buf = ct.create_unicode_buffer(32768)
    f = OPENFILENAME()
    f.size = ct.sizeof(f)
    get_window = ct.windll.user32.GetActiveWindow
    get_window.restype = wt.HWND
    f.owner = get_window()
    f.filters = 'NX Module Assembly\0*.prt\0\0'
    f.index = 1
    f.file, f.max_file = ct.cast(buf, wt.LPWSTR), len(buf)
    f.title = 'NX Module 3.7.8  |  MODULE_ASSY.prt 선택'
    f.flags = 0x80000 | 0x1000 | 0x800 | 0x08 | 0x04
    if not ct.windll.comdlg32.GetOpenFileNameW(ct.byref(f)):
        error = ct.windll.comdlg32.CommDlgExtendedError()
        if error:
            raise RuntimeError('파일 선택 창 오류 %d' % error)
        return None
    return buf.value

# NX review meshes. Only the selected local solids are sent to the STL writer.
import struct

_MESH_LIMIT = 1500000
_MESH_SETTINGS = ((0.04, 12.), (0.16, 20.), (0.64, 32.), (2.56, 48.))


class _MeshTooLarge(RuntimeError):
    pass


def _mesh_checked_frame(frame):
    if len(frame) != 12 or not all(math.isfinite(v) for v in frame):
        raise RuntimeError('NX 작업 좌표계에 유효하지 않은 값이 있습니다.')
    axes = [frame[i:i+3] for i in (3, 6, 9)]
    for i, u in enumerate(axes):
        for j, v in enumerate(axes):
            if abs(sum(a*b for a,b in zip(u,v)) - int(i == j)) > 1.e-6:
                raise RuntimeError('NX 작업 좌표계의 방향을 확인할 수 없습니다.')
    return None if frame == (0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1) else frame


def _mesh_wcs(part, uf, report):
    # Read only. Batch NX can lack the display-dependent WCS object.
    try:
        cs = part.WCS.CoordinateSystem
        o, m = cs.Origin, cs.Orientation
        m = getattr(m, 'Element', m)
        return _mesh_checked_frame((o.X, o.Y, o.Z, m.Xx, m.Xy, m.Xz,
                                    m.Yx, m.Yy, m.Yz, m.Zx, m.Zy, m.Zz))
    except StopRequested:
        raise
    except Exception as exc:
        issue = one_line(exc)
    try:
        # UF_CSYS_ROOT_WCS_COORDS (3) -> UF_CSYS_WORK_COORDS (2).
        # Map the origin and the three unit endpoints into work-part ABS.
        mapper = uf.Csys.MapPoint
        def mapped(point):
            try:
                out = mapper(3, point, 2)
            except TypeError:
                out = [float('nan')]*3
                mapper(3, point, 2, out)
            return tuple(out)
        origin = mapped([0., 0., 0.])
        frame = origin
        for i in range(3):
            p = [0., 0., 0.]
            p[i] = 1.
            frame += tuple(a-b for a,b in zip(mapped(p),origin))
        return _mesh_checked_frame(frame)
    except StopRequested:
        raise
    except Exception as exc:
        report.row('미리보기 좌표', 'WCS 확인 불가 · STL 좌표로 표시합니다. 변경 위치가 다를 수 있습니다. '
                   + issue + ' / ' + one_line(exc))
        return None


def _mesh_xyz(x, y, z, frame):
    ox, oy, oz, xx, xy, xz, yx, yy, yz, zx, zy, zz = frame
    return (ox + x*xx + y*yx + z*zx, oy + x*xy + y*yy + z*zy, oz + x*xz + y*yz + z*zz)


def _read_mesh_stl(path, factor, frame=None, bounds_only=False):
    # Standard binary STL has an arbitrary 80-byte header, a little-endian
    # triangle count and fixed 50-byte records. Ignore normals and attributes.
    record = struct.Struct('<12x9f2x')
    xyz = struct.Struct('<9f')
    data = bytearray()
    lo, hi = [float('inf')]*3, [float('-inf')]*3
    with open(path, 'rb') as stream:
        header = stream.read(84)
        if len(header) != 84:
            raise RuntimeError('STL 헤더가 불완전합니다.')
        n = struct.unpack_from('<I', header, 80)[0]
        if os.fstat(stream.fileno()).st_size != 84 + n * record.size:
            raise RuntimeError('이진 STL의 삼각형 개수와 실제 파일 크기가 일치하지 않습니다.')
        if n > _MESH_LIMIT:
            raise _MeshTooLarge('삼각형 %d개가 미리보기 상한 %d개를 초과했습니다.' % (n, _MESH_LIMIT))
        while n:
            count = min(n, 2048)
            block = stream.read(count * record.size)
            if len(block) != count * record.size:
                raise RuntimeError('STL 삼각형 데이터를 끝까지 읽지 못했습니다.')
            n -= count
            for v in record.iter_unpack(block):
                if frame is not None:
                    v = (_mesh_xyz(v[0], v[1], v[2], frame) +
                         _mesh_xyz(v[3], v[4], v[5], frame) +
                         _mesh_xyz(v[6], v[7], v[8], frame))
                if factor != 1.:
                    v = tuple(t*factor for t in v)
                if not all(math.isfinite(t) and abs(t) <= 3.4028234663852886e38 for t in v):
                    raise RuntimeError('STL에 유효하지 않은 좌표가 있습니다.')
                packed = xyz.pack(*v)
                if frame is not None or factor != 1.:
                    v = xyz.unpack(packed)  # Test and bound the actual float32 vertices.
                ax, ay, az = v[3]-v[0], v[4]-v[1], v[5]-v[2]
                bx, by, bz = v[6]-v[0], v[7]-v[1], v[8]-v[2]
                if ay*bz == az*by and az*bx == ax*bz and ax*by == ay*bx:
                    continue
                if not bounds_only:
                    data.extend(packed)
                for i in range(3):
                    lo[i] = min(lo[i], v[i], v[i+3], v[i+6])
                    hi[i] = max(hi[i], v[i], v[i+3], v[i+6])
    if not math.isfinite(lo[0]):
        raise RuntimeError('STL에 면적이 있는 삼각형이 없습니다.')
    if bounds_only:
        return lo+hi
    return dict(data=data,
                triangles=len(data)//xyz.size, bounds=lo+hi)


def _mesh_write_uf(uf, bodies, path, chord, angle, report=None):
    std = uf.Std
    handle = std.OpenBinaryStlFile(path, False, 'NX ASSY review')
    if isinstance(handle, (tuple, list)) and len(handle) == 1:
        handle = handle[0]
    if handle is None or handle == 0:
        raise RuntimeError('NX에서 이진 STL 파일을 열지 못했습니다.')
    try:
        for i,body in enumerate(bodies):
            pulse(report,getattr(report,'mesh_label','3D 생성')+' · STL 변환',i,len(bodies))
            result = std.PutSolidInStlFile(handle, 0, body.Tag, 0., 0., chord)
            errors = result[0] if isinstance(result, (list, tuple)) and result else result
            if errors:
                raise RuntimeError('솔리드 %s STL 변환 오류 %s건' % (body.Tag, errors))
    finally:
        std.CloseStlFile(handle)


def _mesh_write_dex(uf, bodies, path, chord, angle, report=None):
    builder = NXOpen.Session.GetSession().DexManager.CreateStlCreator()
    try:
        # NX Python journals use either the flat or nested enumeration.
        enum = (_read(NXOpen, 'STLCreatorOutputTypeEnum') or
                _read(_read(NXOpen, 'STLCreator'), 'OutputTypeEnum') or
                _read(builder, 'OutputTypeEnum'))
        if enum is not None:
            builder.OutputType = enum.Binary
        # With no exposed enum, the STL reader still requires valid binary data.
        builder.OutputFile = path
        builder.ChordalTol = chord
        for key, value in (('AngularTol', angle), ('ErrorMessageDisplay', False),
                           ('TriangleDisplay', False), ('NormalDisplay', False),
                           ('ProcessHoldFlag', True)):
            try:
                setattr(builder, key, value)
            except StopRequested:
                raise
            except Exception:
                pass  # Optional settings differ between NX Python releases.
        selected = builder.ExportSelectionBlock
        for i,body in enumerate(bodies):
            pulse(report,getattr(report,'mesh_label','3D 생성')+' · 솔리드 수집',i,len(bodies))
            try:
                added = selected.Add(body)
            except TypeError:
                added = selected.Add([body])
            if added is False:
                raise RuntimeError('솔리드 %s를 STL 변환 목록에 추가할 수 없습니다.' % body.Tag)
        count = _read(selected, 'Size')
        if callable(count):
            count = count()
        if count is None and callable(_read(selected, 'GetArray')):
            count = len(selected.GetArray())
        if count is not None and count != len(bodies):
            raise RuntimeError('STL 선택 개수와 자체 솔리드 개수가 일치하지 않습니다.')
        pulse(report,getattr(report,'mesh_label','3D 생성')+' · STL 내보내기',force=True)
        builder.Commit()
    finally:
        builder.Destroy()


def _mesh_stl_frame(uf, bodies, path, frame, is_uf, report):
    # Check both writers. Avoid applying a non-default WCS twice if the STL
    # already contains work-part ABS coordinates.
    if frame is None:
        return None
    # UF_STD uses the WCS with a null CSYS tag. DEX has no CSYS selector.
    fallback = frame if is_uf else None
    label = 'WCS 변환' if is_uf else 'STL 좌표'
    try:
        model = _read(uf, 'Modeling') or _read(uf, 'Modl')
        boxes = [model.AskBoundingBox(body.Tag) for body in bodies]
        if any(len(b) != 6 or not all(math.isfinite(v) for v in b) for b in boxes):
            raise ValueError('올바르지 않은 경계 상자')
        target = [min(b[i] for b in boxes) for i in range(3)] + [max(b[i] for b in boxes) for i in range(3, 6)]
    except StopRequested:
        raise
    except Exception as exc:
        report.row('미리보기 좌표', '절대 좌표 확인 불가 · %s 사용 · %s' % (label, one_line(exc)))
        return fallback
    raw = _read_mesh_stl(path, 1., bounds_only=True)
    try:
        moved = _read_mesh_stl(path, 1., frame, bounds_only=True)
    except (StopRequested, _MeshTooLarge):
        raise
    except Exception as exc:
        report.row('미리보기 좌표', 'WCS 변환 불가 · STL 좌표 사용 · ' + one_line(exc))
        return None
    def distance(bb):
        return sum(abs(a-b) for a, b in zip(bb, target))
    abs_error, wcs_error = distance(raw), distance(moved)
    if math.isclose(abs_error, wcs_error, rel_tol=1.e-6, abs_tol=1.e-6):
        report.row('미리보기 좌표', '절대 좌표와 WCS의 경계 비교가 모호합니다. %s 사용' % label)
        return fallback
    return frame if wcs_error < abs_error else None


def _mesh_direct(part,uf,bodies,factor,report):
    """Read ABS-space triangles from NX only, without creating a part object.

    The transient face API and Python handling of UF output arrays vary by
    release. Fail closed whenever we cannot inspect every triangle. Never
    call FacetSolid, UpdateModel, Convert, or create JT data in the PRT.
    """
    facet = getattr(uf,'Facet',None)
    if facet is None:
        raise RuntimeError('UF.Facet API가 없습니다.')
    bodies = list(bodies)
    if not bodies or not math.isfinite(factor) or factor<=0:
        raise RuntimeError('자체 솔리드 또는 좌표 변환 단위가 올바르지 않습니다.')
    tags=set()
    for body in bodies:
        if (not body.IsSolidBody or getattr(body,'IsOccurrence',False)
                or getattr(getattr(body,'OwningPart',None),'Tag',part.Tag)!=part.Tag
                or not body.Tag or body.Tag in tags):
            raise RuntimeError('다른 부품, 중복 또는 비솔리드 바디를 미리보기에 사용할 수 없습니다.')
        tags.add(body.Tag)
    label=getattr(report,'mesh_label','3D 생성')+' · UF.Facet'
    record=struct.Struct('<9f')
    data=bytearray()
    lo,hi=[float('inf')]*3,[float('-inf')]*3

    def scalar(value):
        if isinstance(value,(tuple,list)) and len(value)==1:
            return value[0]
        return value

    def budget(n):
        if type(n) is not int or n<=0:
            raise RuntimeError('NX 삼각형 수를 확인할 수 없습니다.')
        total=len(data)//record.size+n
        if total>_MESH_LIMIT:
            raise _MeshTooLarge('삼각형 %d개가 미리보기 상한 %d개를 초과했습니다.' % (total,_MESH_LIMIT))

    def append(vertices):
        vertices=scalar(vertices)
        if len(vertices)==3:
            if any(len(row)!=3 for row in vertices):
                raise RuntimeError('NX 꼭짓점 좌표 배열 형식 오류')
            vertices=[x for row in vertices for x in row]
        if len(vertices)!=9:
            raise RuntimeError('삼각형의 꼭짓점 3개를 읽을 수 없습니다.')
        v=tuple(float(x)*factor for x in vertices)
        if not all(math.isfinite(x) and abs(x)<=3.4028234663852886e38 for x in v):
            raise RuntimeError('NX 삼각형의 좌표가 유효하지 않습니다.')
        packed=record.pack(*v)
        v=record.unpack(packed)
        ax,ay,az=v[3]-v[0],v[4]-v[1],v[5]-v[2]
        bx,by,bz=v[6]-v[0],v[7]-v[1],v[8]-v[2]
        if ay*bz==az*by and az*bx==ax*bz and ax*by==ay*bx:
            raise RuntimeError('면적이 없는 NX 삼각형이 있습니다.')
        data.extend(packed)
        for i in range(3):
            lo[i]=min(lo[i],v[i],v[i+3],v[i+6])
            hi[i]=max(hi[i],v[i],v[i+3],v[i+6])

    def parameter_type():
        mod=getattr(NXOpen,'UF',None)
        for module in (facet,getattr(mod,'Facet',None),getattr(mod,'UFFacet',None)):
            cls=getattr(module,'TessellationParameters',None)
            if callable(cls):
                return cls
        raise RuntimeError('UF.Facet.TessellationParameters를 지원하지 않는 NX Python입니다.')

    def read_faces():
        # UF_FACET_tessellate_face returns a temporary tessellation handle,
        # not a model tag. Free it on every exit, including stop and overflow.
        methods=('TessellateFace','AskNumFacetsInTessellation','AskFaceOfTessellation',
                 'AskErrorsDuringTessellation','AskFacetDataOfTessellation','DeleteTessellation')
        if not all(callable(getattr(facet,k,None)) for k in methods):
            raise RuntimeError('NX Python의 임시 면 분할 API가 불완전합니다.')
        make=parameter_type()
        chord=_MESH_SETTINGS[0][0]/factor
        use_buffers=False
        for number,body in enumerate(bodies,1):
            pulse(report,label+' · 면 목록',number-1,len(bodies))
            faces=list(body.GetFaces())
            if not faces or len({f.Tag for f in faces})!=len(faces):
                raise RuntimeError('분할할 원본 면을 확인할 수 없습니다.')
            budget(len(faces))
            stage=label+' · 솔리드 %d/%d' % (number,len(bodies))
            for i,face in enumerate(faces):
                pulse(report,stage,i,len(faces),'면')
                params=make()
                params.specify_surface_dist_tolerance=True
                params.surface_dist_tolerance=chord
                params.specify_curve_dist_tolerance=True
                params.curve_dist_tolerance=chord
                raw=facet.TessellateFace(face.Tag,params)
                if isinstance(raw,(tuple,list)) and len(raw)==2 and isinstance(raw[0],type(params)):
                    raw=raw[1]
                handle=scalar(raw)
                if not handle:
                    raise RuntimeError('임시 면 분할 핸들이 없습니다.')
                try:
                    if scalar(facet.AskFaceOfTessellation(handle))!=face.Tag:
                        raise RuntimeError('면 분할 결과가 원본 면과 일치하지 않습니다.')
                    errors,count=facet.AskErrorsDuringTessellation(handle)
                    if errors or count!=0:
                        raise RuntimeError('NX 면 분할 오류 · 면 %s' % face.Tag)
                    n=scalar(facet.AskNumFacetsInTessellation(handle))
                    budget(n)
                    for index in range(n):
                        if index%128==0:
                            pulse(report,stage,i,len(faces),'면')
                        if not use_buffers:
                            try:
                                result=facet.AskFacetDataOfTessellation(handle,index)
                            except TypeError:
                                # Some bindings require two writable 3x3
                                # output arrays. Unfilled rows must fail.
                                use_buffers=True
                        if use_buffers:
                            vertices=[[float('nan')]*3 for _ in range(3)]
                            normals=[[float('nan')]*3 for _ in range(3)]
                            result=facet.AskFacetDataOfTessellation(handle,index,vertices,normals)
                            if result is None:
                                result=vertices
                        # UF supplies the vertices first and normals second.
                        append(result[0] if len(result)==2 else result)
                finally:
                    facet.DeleteTessellation(handle)
        return '임시 면 분할 · 공차 %g mm' % _MESH_SETTINGS[0][0]

    def read_current():
        # GetFacetedBody returns the associated JT cache and upToDate.
        # Some releases do not expose JT vertices via UF.Facet. In that case
        # reject the mesh rather than converting JT or inventing triangles.
        for number,body in enumerate(bodies,1):
            pulse(report,label+' · 기존 분할 확인',number-1,len(bodies))
            model,current=body.GetFacetedBody()
            if model is None or not current or not model.Tag or getattr(model,'IsOccurrence',False):
                raise RuntimeError('최신 상태의 자체 솔리드 분할 데이터가 없습니다.')
            if getattr(getattr(model,'OwningPart',None),'Tag',part.Tag)!=part.Tag:
                raise RuntimeError('다른 부품의 분할 데이터입니다.')
            n=scalar(facet.AskNFacetsInModel(model.Tag))
            budget(n)
            # UF_FACET_NULL_FACET_ID is -1. Zero is a valid first facet.
            seen=set()
            fid=-1
            use_buffer=False
            stage=label+' · 솔리드 %d/%d' % (number,len(bodies))
            for i in range(n):
                if i%128==0:
                    pulse(report,stage,i,n,'삼각형')
                fid=scalar(facet.CycleFacets(model.Tag,fid))
                if type(fid) is not int or fid<0 or fid in seen:
                    raise RuntimeError('NX 분할 데이터가 중복되거나 누락되었습니다.')
                seen.add(fid)
                if not use_buffer:
                    try:
                        count,vertices=facet.AskVerticesOfFacet(model.Tag,fid)
                    except TypeError:
                        if scalar(facet.AskMaxFacetVerts(model.Tag))!=3:
                            raise RuntimeError('NX 꼭짓점 배열의 삼각형 크기를 확인할 수 없습니다.')
                        use_buffer=True
                if use_buffer:
                    vertices=[[float('nan')]*3 for _ in range(3)]
                    count=scalar(facet.AskVerticesOfFacet(model.Tag,fid,vertices))
                    if isinstance(count,(list,tuple)) and len(count)==2:
                        count,vertices=count
                if count!=3:
                    raise RuntimeError('삼각형 이외의 NX 분할 면이 있습니다.')
                append(vertices)
            if scalar(facet.CycleFacets(model.Tag,fid))!=-1:
                raise RuntimeError('NX 분할 면 수와 순회 결과가 다릅니다.')
        return '기존 최신 분할 데이터'

    errors=[]
    for reader in (read_faces,read_current):
        pulse(report,label,force=True)
        try:
            method=reader()
        except (StopRequested,_MeshTooLarge):
            raise
        except Exception as exc:
            errors.append(one_line(exc))
            # A later body may have failed. Never combine an incomplete
            # attempt with triangles acquired through the other API.
            data.clear()
            lo[:],hi[:]=[float('inf')]*3,[float('-inf')]*3
            continue
        n=len(data)//record.size
        pulse(report,label,n,n,'삼각형',True)
        if report is not None:
            report.row('미리보기','UF.Facet · %s · 솔리드 %d개 · 삼각형 %d개' % (method,len(bodies),n))
        return dict(data=data,triangles=n,bounds=lo+hi)
    raise RuntimeError('UF.Facet · '+' / '.join(errors))




def capture_mesh(part, uf, report, selected=None):
    """Read solid triangles in mm. Log any uncertainty about absolute coordinates."""
    try:
        bodies = list(selected) if selected is not None else [b for b in local_bodies(part) if b.IsSolidBody]
        if not bodies:
            raise RuntimeError('미리보기를 만들 자체 솔리드가 없습니다.')
        factor, frame = unit_factor(part), _mesh_wcs(part, uf, report)
        diagnostics = []
        for name, writer in (('UF.Std', _mesh_write_uf), ('STLCreator', _mesh_write_dex)):
            for chord, angle in _MESH_SETTINGS:
                pulse(report,getattr(report,'mesh_label','3D 생성')+' · %s · 공차 %g mm' % (name,chord),force=True)
                try:
                    with tempfile.TemporaryDirectory(prefix='NXmesh_') as folder:
                        path = os.path.join(folder, 'preview.stl')
                        writer(uf, bodies, path, chord/factor, angle, report)
                        pulse(report,getattr(report,'mesh_label','3D 생성')+' · 삼각형 확인',force=True)
                        use = _mesh_stl_frame(uf, bodies, path, frame, writer is _mesh_write_uf, report)
                        mesh = _read_mesh_stl(path, factor, use)
                    report.row('미리보기', '%s · 솔리드 %d개 · 공차 %g mm · 삼각형 %d개' %
                               (name, len(bodies), chord, mesh['triangles']))
                    return mesh
                except StopRequested:
                    raise
                except _MeshTooLarge as exc:
                    report.row('미리보기 공차', '%s · %g mm · %s' % (name, chord, exc))
                    if chord == _MESH_SETTINGS[-1][0]:
                        diagnostics.append(name + ' · ' + one_line(exc))
                        break
                except Exception as exc:
                    diagnostics.append(name + ' · ' + one_line(exc))
                    report.row('미리보기 진단', diagnostics[-1])
                    break
        if _read(uf,'Facet') is not None:
            try:
                return _mesh_direct(part,uf,bodies,factor,report)
            except StopRequested:
                raise
            except Exception as exc:
                diagnostics.append('UF.Facet · ' + one_line(exc))
                report.row('미리보기 진단',diagnostics[-1])
        raise RuntimeError(' / '.join(diagnostics))
    except StopRequested:
        raise
    except Exception as exc:
        raise RuntimeError('3D 미리보기 생성 실패 · ' + one_line(exc)) from exc




def review_item(src):
    return dict(name=os.path.basename(src),source=src,output='',report='',status='',message='',
                holes=0,blends=0,engravings=0,before=None,after=None,changes=[],mesh_error='')


def capture_review(part, uf, report, slot):
    item = report.item
    report.mesh_label = ('원본' if slot=='before' else '결과')+' 3D 생성'
    pulse(report,report.mesh_label,force=True)
    try:
        item[slot] = capture_mesh(part, uf, report)
    except StopRequested:
        raise
    except Exception as exc:
        info = ('원본' if slot == 'before' else '결과') + ' 3D · ' + one_line(exc)
        report.row('비교 형상 없음', info)
        item['mesh_error'] = (item['mesh_error']+' '+info).strip()


# NXCM1 is an append-only UTF-8 index. A record becomes visible only after LF.
# Every buffer is immutable. Consumers can safely read earlier parts while
# another model is being edited, without owning any NX objects or file handles.
_CHANGE_RECORD = struct.Struct('<II10f')
_CHANGE_KINDS = {'HOLE':1, 'BLEND':2, 'TEXT':3, 'CSINK':4, 'CBORE':5,'STEPUP':6,'STEPDOWN':7}
_CHANGE_STATES = {'applied':1, 'preview':2, 'failed':3, 'cancelled':4}


def _review_publish(path, data):
    """Write the entire payload beside its target, then publish by rename."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb',dir=os.path.dirname(path),
                                         prefix='nxcmp_',suffix='.tmp',delete=False) as stream:
            tmp = stream.name
            if stream.write(data) != len(data):
                raise IOError('비교 데이터 저장 중 쓰기 오류')
        os.replace(tmp,path)
        tmp = None
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def _review_field(value, limit):
    text = re.sub(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]', ' ', str(value))
    raw = text.encode('utf-8','replace')
    if len(raw) > limit:
        return (raw[:limit-3].decode('utf-8','ignore')+'…').encode('utf-8')
    return raw


def _review_changes(changes):
    if len(changes)>1000000:
        raise ValueError('변경 위치가 100만 개를 넘어 목록을 표시할 수 없습니다.')
    data = bytearray()
    for c in changes:
        values = [c['size']] + list(c['center']) + list(c['bounds'])
        if (len(values)!=10 or not all(math.isfinite(x) and abs(x)<=1.e8 for x in values)
                or values[0]<0 or any(values[i]>values[i+3] for i in range(4,7))):
            raise ValueError('비교 위치 정보가 올바르지 않습니다.')
        data.extend(_CHANGE_RECORD.pack(_CHANGE_KINDS[c.get('profile',c['kind'])], _CHANGE_STATES[c['result']], *values))
    return data


class ReviewBook(object):
    """Publish live native 3D comparison data independently of CAD success."""
    def __init__(self, job, log):
        self.log = log
        self.number = 1
        self.original_ready = False
        self.mesh_problems = 0
        self.path = self.problem = self.notice = ''
        try:
            stem = time.strftime('NX_%y%m%d_%H%M%S')
            for n in range(1,10001):
                leaf = stem + ('' if n==1 else '_%02d'%n) + '_compare'
                self.folder = os.path.abspath(os.path.join(job['output_dir'],leaf))
                try:
                    os.mkdir(self.folder)
                    break
                except FileExistsError:
                    continue
            else:
                raise IOError('비교 폴더를 만들 수 없습니다.')
            index = os.path.join(self.folder,'review.nxcmp')
            with open(index,'xb') as out:
                out.write(b'NXCM1\t1\n' if job['preview'] else b'NXCM1\t0\n')
            self.path = index
        except Exception as exc:
            self._fail(exc)
            return
        self._note('비교 자료',self.path)
        mon = job.get('_monitor')
        if mon is not None:
            try:
                _review_publish(mon.live_path, self.path.encode('utf-8'))
            except Exception as exc:
                # The final job reply will still reference the index.
                self.notice = '실시간 비교 연결 실패 · 작업 후 비교 창을 열어주세요. ' + one_line(exc)
                self._note('실시간 비교 경고',self.notice)

    def _note(self, state, message):
        try:
            self.log.row(state,message)
        except Exception:
            pass  # A viewer diagnostic must never invalidate a saved PRT.

    def _fail(self, exc):
        self.problem = one_line(exc)
        self._note('비교 자료 오류',self.problem)

    def _append(self, raw):
        if len(raw)>6000:
            raise ValueError('비교 목록 행이 너무 깁니다.')
        # One writer per unique directory. The Win32 reader shares writes.
        with open(self.path,'ab') as out:
            if out.write(raw)!=len(raw):
                raise IOError('비교 목록 쓰기 오류')
            out.flush()

    def _asset(self, suffix, data):
        path = os.path.join(self.folder,'%08d.%s'%(self.number,suffix))
        _review_publish(path,data)

    def _save_mesh(self, suffix, mesh):
        n = mesh['triangles']
        if not (1<=n<=_MESH_LIMIT and len(mesh['data'])==36*n):
            raise ValueError('표시용 솔리드의 삼각형 개수가 올바르지 않습니다.')
        if any(abs(x)>1.e8 for x in mesh.get('bounds',())):
            raise ValueError('표시용 솔리드 좌표가 비교 창 범위를 초과합니다.')
        self._asset(suffix,mesh['data'])

    def _row(self, item, draft=False):
        flags = 0
        issues = [item['mesh_error']] if item.get('mesh_error') else []
        if item['before']:
            try:
                if not self.original_ready:
                    self._save_mesh('a',item['before'])
                    self.original_ready = True
                flags |= 1
            except Exception as exc:
                issues.append('원본 저장 실패 · '+one_line(exc))
        if not draft and item['after']:
            if item['after']=='same':
                if flags & 1:
                    flags |= 4
            else:
                try:
                    self._save_mesh('b',item['after'])
                    flags |= 2
                except Exception as exc:
                    issues.append('처리 후 형상 저장 실패 · '+one_line(exc))
        if item['changes']:
            try:
                self._asset('d' if draft else 'c',_review_changes(item['changes']))
                flags |= 8
            except Exception as exc:
                issues.append('변경 위치 저장 실패 · '+one_line(exc))
        if issues:
            flags |= 16
            if not draft:
                self.mesh_problems += 1
                self._note('비교 자료 경고',item['name']+' · '+' · '.join(issues))
        message = ' · '.join(issues+[item['message']]) if issues else item['message']
        values = (self.number,item['status'],item['holes'],item['blends'],item['engravings'],
                  flags,item['name'],message,item['source'])
        limits = (8,20,12,12,12,3,768,2000,3072)
        self._append(b'\t'.join(_review_field(v,n)
                                for v,n in zip(values,limits))+b'\n')

    def draft(self, item, candidates=None):
        if self.problem:
            return
        # Keep candidate states out of the actual edit/rollback log.
        try:
            changes = [] if candidates is None else [
                       dict(kind=c.kind,profile=getattr(c,'profile',c.kind),size=c.size,center=c.center,bounds=c.bounds,result='preview')
                       for c in candidates if c.eligible]
            count = collections.Counter(c['kind'] for c in changes)
            pending = dict(item,status='working',changes=changes,after=None,
                           holes=count['HOLE'],blends=count['BLEND'],engravings=count['TEXT'],
                           message=('원본 표시 중 · 후보 검사가 끝나면 위치와 개수가 표시됩니다.'
                                    if candidates is None else
                                    '후보 검사 완료 · 결과 검증 후 오른쪽에 표시됩니다.'))
        except Exception as exc:
            self._note('후보 위치 표시 실패',one_line(exc))
            return
        try:
            self._row(pending,True)
        except Exception as exc:
            self._fail(exc)

    def add(self, item):
        if self.problem:
            return
        try:
            self._row(item)
            self.original_ready = False
            self.number += 1
        except Exception as exc:
            self._fail(exc)

    def finish(self,batch,result):
        if batch and not self.problem:
            for child in batch.missing_items:
                self.add(child)
        if not self.problem:
            try:
                self._append(('END\t%s\n'%result['status']).encode('ascii'))
            except Exception as exc:
                self._fail(exc)
        result['review'] = self.path
        if self.mesh_problems:
            result['message'] += '\n3D 표시 제한 %d개 · 비교 창에서 사유 확인' % self.mesh_problems
        if self.problem:
            result['message'] += '\n비교 자료 저장 실패 · '+self.problem
        elif self.notice:
            result['message'] += '\n'+self.notice
        return result


# ---------- Module-specific journal UI and reporting ----------
TITLE = 'NX Module 3.7.8'
def message(text, flags=0, title=TITLE):
    import ctypes as ct
    return ct.windll.user32.MessageBoxW(None, str(text), title, flags | 0x40000 | 0x10000)

def put_json(path, data):
    t = path+'.new'
    with io.open(t,'w',encoding='utf-8') as fp:
        json.dump(data,fp,ensure_ascii=False,allow_nan=False)
    os.replace(t,path)


class ModuleLog(object):
    def __init__(self, path, src):
        self.item = dict(changes=[])
        self.path = path
        self.monitor = RunMonitor(path,[src]) if path else None
        self.phase = 'NX 시작'
        self.saved_ip = ''
        self.warnings = []
        self.journal = []
    def row(self, state, msg='', c=None):
        if c is None or state=='실패':
            self.journal.append(str(state)+'  '+str(msg))
    def stage(self, text):
        self.phase = text
        self.row('진행',text)
        pulse(self,text,force=True)
    def warn(self,text):
        self.warnings.append(text)
        self.row('주의',text)


def settings_dialog(candidates,job,resume=False):
    """Native dialog in the NX process. Same form for Journal Play and run_journal."""
    import ctypes as c
    from ctypes import wintypes as w
    u=c.WinDLL('user32',use_last_error=True)
    L=c.c_ssize_t
    H=w.HWND
    handler=c.WINFUNCTYPE(L,H,w.UINT,w.WPARAM,w.LPARAM)
    def bind(name,ret,*args):
        fn=getattr(u,name)
        fn.argtypes=args
        fn.restype=ret
        return fn
    send=bind('SendDlgItemMessageW',L,H,c.c_int,w.UINT,w.WPARAM,w.LPARAM)
    end=bind('EndDialog',w.BOOL,H,L)
    read=bind('GetDlgItemTextW',w.UINT,H,c.c_int,w.LPWSTR,c.c_int)
    dialog=bind('DialogBoxIndirectParamW',L,w.HINSTANCE,c.c_void_p,H,handler,w.LPARAM)
    getowner=bind('GetActiveWindow',H)
    def wide(text):
        return (text+'\0').encode('utf-16le')
    controls=[]
    def add(cls,ident,x,y,cx,cy,text='',style=0,ex=0):
        controls.append((cls,ident,x,y,cx,cy,text,0x50000000|style,ex))
    def label(x,y,cx,txt):
        add(0x82,65535,x,y,cx,12,txt,0x80)
    label(10,9,376,os.path.basename(job['input'])+'    →    '+os.path.basename(job['ip'])+'    +    '+os.path.basename(job['fem']))
    label(10,27,365,'저장된 이상화 파트에서 FEM만 생성합니다.' if resume else 'Box를 선택하세요. 같은 부품도 조립 위치별로 구분됩니다.')
    add(0x83,100,10,42,370,85,'',0x00b10101,0x200)
    fields=[('size',101,10,135,105,'목표 요소 크기 (mm)',8.0)]
    if not resume:
        fields.extend([('hole_mm',102,110,135,86,'홀 최대 Ø (mm)',25.0),
                       ('blend_mm',103,200,135,86,'블렌드 R (mm)',25.0),
                       ('engraving_mm',104,290,135,86,'음각 깊이 (mm)',0.6),
                       ('step_mm',105,10,172,99,'단차 제거 (mm)',0.0),
                       ('pocket_mm',106,110,172,104,'포켓 깊이 (mm)',0.0)])
    for key,no,x,y,width,txt,default in fields:
        label(x,y,width,txt)
        add(0x81,no,x,y+13,77,15,'%g'%job.get(key,default),0x10080,0x200)
    if not resume:
        label(200,173,180,'0이면 해당 제거 작업을 건너뜁니다.')
        label(200,187,180,'단차·포켓은 플랜지 보존을 위해 기본 0입니다.')
    label(10,210,371,'최상위 조립품을 Master로 유지합니다. CAD 저장 후 FEM 생성 여부를 확인합니다.')
    label(10,224,371,'공유 절점 HEXA8  ·  재질과 물성은 NX에서 설정하세요.')
    add(0x80,1,223,244,78,18,'형상 확인' if resume else '이상화 시작',0x10001)
    add(0x80,2,308,244,72,18,'취소',0x10000)
    data=bytearray(struct.pack('<IIHhhhh',0x80c808c0,0,len(controls),0,0,390,272))
    data.extend(b'\x00'*4+wide(TITLE)+struct.pack('<H',9)+wide('Malgun Gothic'))
    for cls,no,x,y,cx,cy,t,style,ex in controls:
        data.extend(b'\x00'*(-len(data)%4))
        data.extend(struct.pack('<IIhhhhHHH',style,ex,x,y,cx,cy,no,65535,cls)+wide(t)+b'\x00\x00')
    result={}
    @handler
    def proc(hwnd,msg,wp,lp):
        try:
            if msg==0x110:
                for item in candidates:
                    s=c.create_unicode_buffer(item['label'])
                    if send(hwnd,100,0x180,0,c.addressof(s))<0:
                        raise RuntimeError('Box 목록 표시 실패')
                send(hwnd,100,0x186,0,0)
                send(hwnd,100,0x194,1800,0)
                return 1
            if msg==0x10 or (msg==0x111 and wp & 65535==2):
                end(hwnd,0)
                return 1
            if msg==0x111 and wp & 65535==1:
                idx=send(hwnd,100,0x188,0,0)
                if not 0<=idx<len(candidates):
                    return 1
                for key,no,x,y,width,txt,default in fields:
                    b=c.create_unicode_buffer(200)
                    read(hwnd,no,b,len(b))
                    try:
                        val=float(b.value.replace(',','.'))
                        if not math.isfinite(val) or val<0 or (key=='size' and val<=0):
                            raise ValueError
                    except ValueError:
                        message(txt+' 값을 확인하세요.',48)
                        return 1
                    result[key]=val
                result['index']=idx
                end(hwnd,1)
                return 1
        except Exception as e:
            result['error']=one_line(e)
            end(hwnd,0)
            return 1
        return 0
    raw=c.create_string_buffer(bytes(data))
    code=dialog(None,raw,getowner(),proc,0)
    if code<0 or 'error' in result:
        raise RuntimeError(result.get('error') or '설정 창을 열 수 없습니다. Win32 %d'%c.get_last_error())
    if not code:
        raise StopRequested('사용자가 취소했습니다.')
    selected=candidates[result.pop('index')]
    job.update(result)
    return selected



# ---------- One master, no per-part queue ----------
def solids_of(part):
    return [b for b in local_bodies(part) if b.IsSolidBody]


def open_design(session,path,report):
    parts=session.Parts
    folder=os.path.dirname(os.path.abspath(path))
    prior=_by_path(session,path)
    if _read(prior,'IsModified',False):
        raise RuntimeError('저장하지 않은 변경이 있는 파트입니다. '+path)
    problem=None
    for mode in ('검색 폴더','기존 NX 설정','저장 당시 경로'):
        part=None
        try:
            with load_method(session,mode,folder,'',report):
                if prior is not None:
                    part=_show_part(session,prior,report)
                    verify_rows(load_rows(parts.EnsurePartsLoadedFully([part],True),report),mode,report)
                    return part
                with _temporary_load_options(parts.LoadOptions,report) as (_,change):
                    change('ComponentsToLoad',NXOpen.LoadOptions.LoadComponents.All)
                    change('PartLoadOption',NXOpen.LoadOptions.LoadOption.FullyLoad)
                    part,status=parts.OpenDisplay(path)
                    verify_rows(load_rows(status,report),mode,report)
                    part=ensure_copy(session,path)
                    verify_rows(load_rows(parts.EnsurePartsLoadedFully([part],True),report),mode,report)
                    if not part.IsFullyLoaded:
                        raise RuntimeError('어셈블리가 부분 로드 상태입니다.')
                    return part
        except (MissingPart,OptionUnavailable) as exc:
            if _read(exc,'nx_option_restore_error'):
                raise
            if prior is None and part is not None:
                close_copy(part)
            problem=problem if isinstance(problem,MissingPart) else exc
    raise RuntimeError('어셈블리 참조 로드 실패 · '+str(problem))





def instance(uf,comp):
    try:
        return _tag_value(uf.Assem.AskInstOfPartOcc(comp.Tag))
    except Exception:
        return None


def find_occurrence(session,uf,comp,body):
    if comp is None:
        return body
    try:
        occ=comp.FindOccurrence(body)
    except Exception:
        occ=None
    if occ is None:
        occ=_native_tag_object(session,uf.Assem.FindOccurrence(comp.Tag,body.Tag))
    if occ is None or not _read(occ,'IsOccurrence',False) or _tag_value(occ.Prototype)!=body.Tag:
        raise RuntimeError('선택한 Box의 배치 바디를 찾지 못했습니다. NX Reference Set을 확인하세요.')
    owner=_read(occ,'OwningComponent')
    if owner is not None and owner.Tag!=comp.Tag:
        raise RuntimeError('Box의 배치 위치가 일치하지 않습니다.')
    return occ


def ip_component(uf,ref,path):
    # Occurrence tags change in the idealized assembly, instance tags do not.
    current=ref
    for inst,proto,name in path:
        children=[c for c in current.GetChildren() if not c.IsSuppressed and
                  _read(_read(c,'Prototype'),'Tag')==proto]
        matches=[c for c in children if instance(uf,c)==inst] if inst else [
            c for c in children if c.DisplayName==name]
        if len(matches)!=1:
            raise RuntimeError('Master 안에서 Box의 배치 위치를 한 개로 확정할 수 없습니다. '+name)
        current=matches[0]
    return current


def rank_name(text):
    tokens=re.findall(r'[A-Z]+|[가-힣]+',text.upper())
    if any(t in tokens for t in ('COVER','PCB','PWB','PCBA','SPACER','BLOCK','WALL','SCREW',
            'INSERT','NUT','BOLT','WASHER','CONNECTOR','FASTENER','LID','기판','커버','스페이서','볼트','블록')):
        return -5
    if any(t in text.upper() for t in ('BOX','HOUSING','박스','하우징')):
        return 5
    if any(t in tokens for t in ('CHASSIS','ENCLOSURE','CASE','BASE','바닥','케이스')):
        return 3
    return 0


def box_candidates(uf,master,model,report):
    rows=[]
    def visit(part,comp,path,labels):
        pulse(report,'조립 위치별 Box 후보 확인',len(rows),unit='개')
        if not part.IsFullyLoaded or _read(part,'IsModified',False):
            raise RuntimeError('완전 로드 및 저장이 필요한 구성품입니다. '+labels[-1])
        bodylist=solids_of(part)
        if bodylist:
            names=[_text(_read(b,'Name')) for b in bodylist]
            groups=[(bodylist,'전체 %d개'%len(bodylist))] if len(bodylist)>1 else []
            groups.extend(([b],names[i] or 'Solid %d'%(i+1)) for i,b in enumerate(bodylist))
            for group,bname in groups:
                score=rank_name(' '.join([labels[-1],os.path.basename(part.FullPath),bname]))
                if score<0 or (len(group)>1 and any(rank_name(n)<0 for n in names)):
                    continue
                volume=0.
                for b in group:
                    try:
                        box=model.AskBoundingBox(b.Tag)
                        volume+=abs((box[3]-box[0])*(box[4]-box[1])*(box[5]-box[2]))*unit_factor(part)**3
                    except Exception:
                        pass
                title=('Box 후보' if score>0 else '직접 확인')+'   |   '+'  /  '.join(labels)+'   ·   '+bname
                rows.append(dict(label=title,score=score,volume=volume,path=path,comp=comp,bodies=group))
        children=direct_components(part) if comp is None else comp.GetChildren()
        for i,child in enumerate(children):
            if child.IsSuppressed:
                continue
            proto=child.Prototype
            name=child.DisplayName
            if proto is None:
                raise RuntimeError('참조 파트가 로드되지 않았습니다. '+name)
            key=(instance(uf,child),proto.Tag,name)
            visit(proto,child,path+[key],labels+['%s [%d]'%(name,i+1)])
    visit(master,None,[],[os.path.basename(master.FullPath)])
    if not rows and not getattr(report,'viewer',None):
        raise RuntimeError('선택 가능한 Box 솔리드를 찾지 못했습니다. 참조 경로와 부품 이름을 확인하세요.')
    return sorted(rows,key=lambda r:(-r['score'],-r['volume'],r['label']))


def blank_master(ref,report):
    try:
        ref.Blank()
    except Exception as exc:
        report.warn('Master 표시 숨김 실패 · FEM에는 재생성한 바디만 사용합니다. '+one_line(exc))



# ---------- Live before / after display for the 3.7 desktop ----------
# All NX objects stay on the journal thread. The launcher sees only immutable
# NXCM1 review buffers and a session-specific request. No CAD is read from the viewer.
def _mesh_join(items):
    count=sum(x['triangles'] for x in items)
    if count>_MESH_LIMIT or not count:
        raise RuntimeError('표시할 삼각형 수가 허용 범위를 벗어났습니다. %d'%count)
    return dict(data=b''.join(x['data'] for x in items),triangles=count,
                bounds=[(min if i<3 else max)(x['bounds'][i] for x in items) for i in range(6)])


def _solid_position(uf,body,mesh,factor):
    model=_read(uf,'Modeling') or _read(uf,'Modl')
    query=_read(model,'AskBoundingBox')
    if not callable(query):
        return
    try:
        bb=scaled(query(body.Tag),factor)
    except Exception:
        return
    if len(bb)==6:
        # UF boxes can be loose, but cannot exclude vertices of the occurrence.
        margin=max(.2, max(bb[k+3]-bb[k] for k in XYZ)*.002)
        if any(mesh['bounds'][k]<bb[k]-margin or mesh['bounds'][k+3]>bb[k+3]+margin for k in XYZ):
            raise RuntimeError('미리보기와 원본의 조립 위치가 일치하지 않습니다.')


def _occurrence_mesh(master,uf,body,report):
    try:
        mesh=capture_mesh(master,uf,report,[body])
        _solid_position(uf,body,mesh,unit_factor(master))
        return mesh
    except StopRequested:
        raise
    except Exception as exc:
        if not _read(body,'IsOccurrence',False):
            raise
        report.row('배치 바디 표시 재시도',one_line(exc))
        comp=body.OwningComponent
        # Some NX versions export occurrences in prototype space. Read the
        # prototype and use the assembly's absolute occurrence transformation.
        transform=uf.Assem.AskTransformOfOcc(comp.Tag)
        if len(transform)==16:
            transform=[transform[i:i+4] for i in range(0,16,4)]
        if len(transform)!=4 or any(len(row)!=4 for row in transform):
            raise RuntimeError('NX 조립 배치 행렬 확인 실패')
        part=body.Prototype.OwningPart
        factor=unit_factor(master)
        if factor!=unit_factor(part):
            raise RuntimeError('단위가 다른 부품의 미리보기 좌표를 확인할 수 없습니다.')
        frame=tuple(transform[r][3]*factor for r in XYZ)+tuple(transform[r][k] for k in XYZ for r in XYZ)
        _mesh_checked_frame(frame)
        mesh=capture_mesh(part,uf,report,[body.Prototype])
        data=bytearray()
        low=[float('inf')]*3
        high=[-float('inf')]*3
        for v in struct.iter_unpack('<3f',mesh['data']):
            q=_mesh_xyz(v[0],v[1],v[2],frame)
            data.extend(struct.pack('<3f',*q))
            for i in XYZ:
                low[i]=min(low[i],q[i])
                high[i]=max(high[i],q[i])
        mesh.update(data=data,bounds=low+high)
        _solid_position(uf,body,mesh,factor)
        return mesh


class LiveReview(object):
    def __init__(self,report,src):
        self.report=report
        self.jobfile=report.path
        self.item=review_item(src)
        report.item=self.item
        self.book=ReviewBook(dict(output_dir=os.path.dirname(report.path),preview=False,
                                  _monitor=report.monitor),report)
        if self.book.problem:
            raise RuntimeError(self.book.problem)
        self.meta=dict(groups=[],candidates=[],solids=[],omitted=[],info='',summary='',notice='')
        self.sequence=0
    def event(self,stage,wait=False):
        self.sequence+=1
        data=dict(self.meta,phase=stage,seq=self.sequence,token=uuid.uuid4().hex,
                  warnings=self.report.warnings,wait=wait)
        put_json(self.jobfile+'.view.json',data)
        if not wait:
            return
        filename=self.jobfile+'.reply.'+data['token']
        while not os.path.isfile(filename):
            if stopped(self.report):
                raise StopRequested('사용자가 중지했습니다.')
            try:
                if time.time()-os.path.getmtime(self.jobfile+'.alive')>120:
                    raise StopRequested('비교 창과 연결이 끊겼습니다.')
            except OSError:
                pass
            time.sleep(.12)
        with io.open(filename,encoding='utf-8') as fp:
            command=json.load(fp)
        if command.get('token')!=data['token'] or command.get('phase')!=stage:
            raise RuntimeError('잘못된 3D 검토 요청입니다.')
        return command
    def before(self,session,master,uf,rows):
        self.report.stage('입력 조립품 3D 읽기')
        self.report.mesh_label='원본 조립품'
        todo=[]
        def collect(part,comp):
            for b in solids_of(part):
                todo.append((comp,b))
            for c in (direct_components(part) if comp is None else comp.GetChildren()):
                if not c.IsSuppressed and c.Prototype is not None:
                    collect(c.Prototype,c)
        collect(master,None)
        group_ids={}
        meshes=[]
        n=0
        for i,(comp,b) in enumerate(todo):
            name=(comp.DisplayName if comp else os.path.basename(master.FullPath))
            pulse(self.report,'원본 조립품 3D · '+name,i,len(todo),'개')
            try:
                occ=find_occurrence(session,uf,comp,b)
                data=_occurrence_mesh(master,uf,occ,self.report)
            except StopRequested:
                raise
            except Exception as exc:
                self.meta['omitted'].append(name)
                self.report.row('표시 제외',name+' · '+one_line(exc))
                continue
            n+=data['triangles']
            if n>_MESH_LIMIT:
                raise RuntimeError('조립품 3D 표시 한도를 초과했습니다. 최대 %s개 삼각형'%format(_MESH_LIMIT,','))
            group_ids[(_read(comp,'Tag'),b.Tag)]=len(meshes)
            meshes.append(data)
            self.meta['groups'].append(dict(name=name,count=data['triangles']))
        if not meshes:
            raise RuntimeError('원본 조립품의 3D를 읽지 못했습니다. NX 진단 로그를 확인하세요.')
        for row in rows:
            ids=[group_ids.get((_read(row['comp'],'Tag'),b.Tag)) for b in row['bodies']]
            self.meta['candidates'].append(dict(label=row['label'],ids=ids if None not in ids else []))
        if self.meta['omitted']:
            self.report.warn('원본 3D에서 솔리드 %d개 표시 누락 · %s'%(len(self.meta['omitted']),', '.join(self.meta['omitted'][:4])))
        self.item['before']=_mesh_join(meshes)
        self.book.draft(self.item)
        if not self.book.original_ready or self.book.problem:
            raise RuntimeError('원본 3D 비교 데이터 기록 실패 · '+self.book.problem)
        self.event('original')
    def choose(self,rows,job,resume):
        self.meta['resume']=resume
        self.report.stage('원본 3D 검토 및 설정 대기')
        if not resume and not any(c['ids'] for c in self.meta['candidates']):
            raise RuntimeError('화면에서 확인할 수 있는 Box 후보가 없습니다.')
        reply=self.event('select',True)
        if reply.get('action')!='start':
            raise StopRequested('사용자가 취소했습니다.')
        for key in ('size','hole_mm','blend_mm','engraving_mm','step_mm','pocket_mm'):
            val=float(reply[key])
            if not math.isfinite(val) or val<0 or (key=='size' and val<=0):
                raise ValueError('입력값 확인 필요 · '+key)
            job[key]=val
        if not resume:
            index=int(reply['index'])
            if not 0<=index<len(rows) or not self.meta['candidates'][index]['ids']:
                raise RuntimeError('선택된 Box의 미리보기와 원본이 일치하지 않습니다.')
            self.meta['index']=index
            return rows[index]
    def candidates(self,runner):
        self.book.draft(self.item,runner.start.candidates)
        self.event('candidates')
    def after(self,ip,uf,bodies,info):
        self.report.stage('저장된 이상화 PRT에서 실제 솔리드 3D 읽기')
        self.report.mesh_label='이상화 결과'
        # Only owned IP solids, never the hidden Master reference component.
        data=[]
        for i,b in enumerate(bodies):
            pulse(self.report,'이상화 형상 3D',i,len(bodies),'개')
            mesh=capture_mesh(ip,uf,self.report,[b])
            data.append(mesh)
            self.meta['solids'].append(dict(name=_read(b,'Name','') or 'Solid %d'%(i+1),count=mesh['triangles']))
        counts=collections.Counter(c['kind'] for c in self.item['changes'] if c['result']=='applied')
        self.item.update(after=_mesh_join(data),status='ok',message=info,output=ip.FullPath,
                         holes=counts['HOLE'],blends=counts['BLEND'],engravings=counts['TEXT'])
        self.book.add(self.item)
        self.book.finish(None,dict(status='ok',message=''))
        if self.book.problem or self.book.mesh_problems:
            raise RuntimeError('이상화 결과 3D 기록 오류 · '+self.book.problem)
        self.meta.update(info=info,changes=dict(counts))
        self.event('pair')
    def approve(self,grid,plan):
        self.meta.update(volume=grid.volume(),elements=len(plan['elements']),nodes=len(plan['points']),
                         aspect=plan['aspect'],summary='공유 절점 HEXA8 · 재질 및 물성 별도 지정')
        reply=self.event('review',True)
        if reply.get('action') not in ('approve','cad'):
            raise StopRequested('승인 요청을 취소했습니다.')
        return reply['action']=='approve'



# ---------- Analytic NX geometry. Distances in mm, coordinates in assembly space. ----------
XYZ=range(3)
def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def as_xyz(p):
    return (float(p.X),float(p.Y),float(p.Z))


def axis_sign(v):
    v=unit(v)
    return tuple(-x for x in v) if v[max(XYZ,key=lambda i:abs(v[i]))]<0 else v


def infer_frame(planes):
    weights=collections.Counter()
    vectors={}
    for p,n,weight in planes:
        v=axis_sign(n)
        key=tuple(round(x,6) for x in v)
        if dot(v,v)>.99:
            weights[key]+=weight
            vectors[key]=v
    for key,_ in weights.most_common():
        z=vectors[key]
        for other,_ in weights.most_common():
            v=vectors[other]
            if abs(dot(v,z))<1.e-6:
                y=unit(cross(z,v))
                x=unit(cross(y,z))
                return (x,y,z)
    raise RuntimeError('서로 직교하는 Box 기준면을 찾지 못했습니다.')


def product3(t):
    return t[0]*t[1]*t[2]


def at(cell,a,value):
    return cell[:a]+(value,)+cell[a+1:]


def merged_levels(values):
    levels=[]
    for x in sorted(values):
        if not levels or x-levels[-1]>EPS:
            levels.append(x)
    if len(levels)<2:
        raise RuntimeError('Box의 외곽 치수를 결정하지 못했습니다.')
    return levels


class Grid(object):
    def __init__(self,axes,levels,cells=()):
        self.axes=axes
        self.levels=levels
        self.cells=set(cells)
        if abs(dot(axes[0],cross(axes[1],axes[2]))-1)>1.e-7:
            raise RuntimeError('오른손 좌표계 확인 실패')
    def shape(self):
        return tuple(len(v)-1 for v in self.levels)
    def world(self,p):
        return tuple(sum(self.axes[j][i]*p[j] for j in XYZ) for i in XYZ)
    def lower(self,c):
        return tuple(self.levels[i][c[i]] for i in XYZ)
    def lengths(self,c):
        return tuple(self.levels[i][c[i]+1]-self.levels[i][c[i]] for i in XYZ)
    def volume(self):
        return math.fsum(product3(self.lengths(c)) for c in self.cells)
    def validate(self):
        if not self.cells:
            raise RuntimeError('Box의 내부 재료 영역이 비어 있습니다.')
        if any(b-a<=EPS for v in self.levels for a,b in zip(v,v[1:])):
            raise RuntimeError('0 두께 또는 지나치게 얇은 구간이 있습니다.')
        visited=set()
        todo=[next(iter(self.cells))]
        while todo:
            c=todo.pop()
            if c in visited:
                continue
            visited.add(c)
            for a in XYZ:
                for d in (-1,1):
                    n=at(c,a,c[a]+d)
                    if n in self.cells and n not in visited:
                        todo.append(n)
        if len(visited)!=len(self.cells):
            raise RuntimeError('면으로 이어지지 않는 솔리드가 있습니다. Box 선택과 접합면을 확인하세요.')
    def simplify(self):
        # Remove a cut only if the complete adjacent cross sections agree.
        for a in XYZ:
            rows=[set() for _ in range(self.shape()[a])]
            for c in self.cells:
                rows[c[a]].add(at(c,a,0))
            indices=[0]
            remap=[0]
            for i in range(1,len(rows)):
                if rows[i]!=rows[i-1]:
                    indices.append(i)
                remap.append(len(indices)-1)
            indices.append(len(rows))
            self.levels[a]=[self.levels[a][i] for i in indices]
            self.cells={at(c,a,remap[c[a]]) for c in self.cells}
    def fill_pockets(self,depth):
        """Only fill a blind, bounded, constant-depth recess open on an outer face."""
        if depth<=0:
            return
        shape=self.shape()
        for a in XYZ:
            others=[i for i in XYZ if i!=a]
            for side in (1,-1):
                ids=list(range(shape[a]))[::side]
                top=ids[0]
                holes={}
                for q in itertools.product(*(range(shape[i]) if i!=a else [top] for i in XYZ)):
                    if q in self.cells:
                        continue
                    length=0.
                    missing=[]
                    for index in ids:
                        c=at(q,a,index)
                        if c in self.cells:
                            if length<=depth+EPS:
                                holes[q]=missing
                            break
                        length+=self.lengths(c)[a]
                        missing.append(c)
                while holes:
                    q,miss=holes.popitem()
                    seen={q}
                    stack=[q]
                    valid=True
                    fill=list(miss)
                    while stack:
                        p=stack.pop()
                        for b in others:
                            for k in (-1,1):
                                n=at(p,b,p[b]+k)
                                if n in seen:
                                    continue
                                if n in holes:
                                    m=holes.pop(n)
                                    if len(m)!=len(miss):
                                        valid=False
                                    seen.add(n)
                                    fill.extend(m)
                                    stack.append(n)
                                elif not all(at(n,a,s[a]) in self.cells for s in miss):
                                    valid=False
                    if valid:
                        self.cells.update(fill)


def body_planes(bodies,model,factor,report):
    planes=[]
    points=[]
    curved=0
    for i,body in enumerate(bodies):
        pulse(report,'외곽 에지 및 기준면 확인',i,len(bodies),'개')
        for edge in body.GetEdges():
            for pt in edge.GetVertices():
                points.append(scaled(as_xyz(pt),factor))
        for f in body.GetFaces():
            kind,p,n,box,rad,extra,sign=model.AskFaceData(f.Tag)
            if kind!=PLANE:
                curved+=1
                continue
            lengths=sorted((abs(box[i+3]-box[i]) for i in XYZ))
            planes.append((scaled(p,factor),unit(n),max(1.e-12,lengths[1]*lengths[2])))
    if not points:
        raise RuntimeError('Box 외곽 에지의 끝점을 찾지 못했습니다.')
    return planes,points,curved


def extract_grid(part,bodies,model,report,pocket=0.,strict=False):
    factor=unit_factor(part)
    planes,points,curved=body_planes(bodies,model,factor,report)
    basis=infer_frame(planes)
    levels=[]
    for i,v in enumerate(basis):
        values=[dot(p,v) for p in points]
        low,high=min(values),max(values)
        cuts=[dot(p,v) for p,n,w in planes if abs(dot(n,v))>1.-1.e-10]
        levels.append(merged_levels([low,high]+[q for q in cuts if low+EPS<q<high-EPS]))
        if not cuts or min(cuts)>low+EPS or max(cuts)<high-EPS:
            raise RuntimeError('외곽을 지지하는 평면이 부족합니다. 경사면 또는 원형 돌출부를 확인하세요.')
    inclined=sum(1 for p,n,w in planes if max(abs(dot(n,v)) for v in basis)<1.-1.e-10)
    if strict and (curved or inclined):
        raise RuntimeError('승인할 PRT에 곡면 또는 경사면이 남아 있습니다. 직교 분할 형상이 필요합니다.')
    grid=Grid(basis,levels)
    total=product3(grid.shape())
    if total>120000 or total*len(bodies)>3500000:
        raise RuntimeError('기준면 조합이 너무 많습니다. Box 세부 형상을 먼저 정리하세요.')
    bounds=[]
    for body in bodies:
        verts=[scaled(as_xyz(pt),factor) for e in body.GetEdges() for pt in e.GetVertices()]
        if not verts:
            raise RuntimeError('에지 정점이 없는 솔리드입니다.')
        proj=[[dot(p,d) for p in verts] for d in basis]
        bounds.append([(min(x)-EPS,max(x)+EPS) for x in proj])
    def occupied(pt,poss):
        point=list(scaled(grid.world(pt),1./factor))
        inside=0
        for b in poss:
            code=_tag_value(model.AskPointContainment(point,b.Tag))
            if code==1:
                inside+=1
            elif code not in (2,3):
                raise RuntimeError('NX 내부점 판정 코드 확인 불가 · '+str(code))
            elif code==3:
                return None
        if inside>1:
            raise RuntimeError('중복 솔리드 영역을 발견했습니다.')
        return inside==1
    for i,c in enumerate(itertools.product(*(range(x) for x in grid.shape()))):
        if i%32==0:
            pulse(report,'Box 단면과 내부 공간 확인',i,total,'구간')
        low=grid.lower(c)
        widths=grid.lengths(c)
        mid=tuple(low[k]+.5*widths[k] for k in XYZ)
        poss=[b for b,limits in zip(bodies,bounds)
              if all(limits[k][0]<=mid[k]<=limits[k][1] for k in XYZ)]
        if not poss:
            continue
        value=occupied(mid,poss)
        if curved or inclined or value is None:
            samples=[occupied(tuple(low[j]+widths[j]*x[j] for j in XYZ),poss)
                     for x in itertools.product((.18,.82),repeat=3)]
            yes=samples.count(True)
            no=samples.count(False)
            if max(yes,no)<6:
                raise RuntimeError('잔여 곡면 또는 경사면이 단면을 가로지릅니다. 직교 박스 형상을 확정할 수 없습니다.')
            value=yes>no
        if value:
            grid.cells.add(c)
    grid.validate()
    native=query_mass_volume(model,bodies)
    if not native:
        raise RuntimeError('NX 솔리드 체적을 읽을 수 없어 구조 검증을 중단했습니다.')
    diff=abs(grid.volume()-native)/native
    if diff>(.025 if (curved or inclined) and not strict else .00002):
        raise RuntimeError('분할 모델 체적 차이 %.4f%% · 외곽 형상을 확정할 수 없습니다.'%(100*diff))
    if curved or inclined:
        warning='곡면 %d개, 경사면 %d개를 직교 면으로 근사합니다. 체적 차이 %.4f%%.'%(curved,inclined,100*diff)
        if message(warning+'\n홀·모따기 등 세부 형상이 바뀔 수 있습니다. 계속하시겠습니까?',0x134)!=6:
            raise StopRequested('직교 근사 작업을 취소했습니다.')
        report.warn(warning)
    grid.fill_pockets(pocket)
    if not strict:
        grid.simplify()
    grid.validate()
    return grid


def replace_box(session,part,old,grid,model,report):
    """Keep the 3.7 promotion history but consume the promoted bodies with Delete Body."""
    factor=unit_factor(part)
    paths=sorted(grid.cells)
    if len(paths)>3000:
        raise RuntimeError('분할 바디가 3,000개를 넘습니다. 형상을 먼저 단순화하세요.')
    ensure_copy(session,part.FullPath)
    mark=session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible,'Module Box')
    try:
        created=[]
        for i,c in enumerate(paths):
            pulse(report,'벽·바닥·플랜지 솔리드 재생성',i,len(paths),'개')
            builder=part.Features.CreateBlockFeatureBuilder(NXOpen.Features.Feature.Null)
            try:
                builder.Type=NXOpen.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
                builder.SetBooleanOperationAndTarget(NXOpen.Features.Feature.BooleanType.Create,NXOpen.Body.Null)
                builder.SetOrientation(NXOpen.Vector3d(*grid.axes[0]),NXOpen.Vector3d(*grid.axes[1]))
                corner=scaled(grid.world(grid.lower(c)),1./factor)
                dims=['%.12f'%(d/factor) for d in grid.lengths(c)]
                builder.SetOriginAndLengths(NXOpen.Point3d(*corner),*dims)
                feature=builder.CommitFeature()
                bodies=feature.GetBodies()
                if len(bodies)!=1 or not bodies[0].IsSolidBody:
                    raise RuntimeError('NX 블록 생성 결과가 솔리드 한 개가 아닙니다.')
                body=bodies[0]
                body.SetName('MODULE_BOX_%04d'%(i+1))
                created.append(body.Tag)
                # Check orientation as well as volume. A default-WCS block can have equal volume.
                verts=[scaled(as_xyz(pt),factor) for e in body.GetEdges() for pt in e.GetVertices()]
                for a,v in enumerate(grid.axes):
                    coords=[dot(p,v) for p in verts]
                    if (abs(min(coords)-grid.levels[a][c[a]])>EPS or
                        abs(max(coords)-grid.levels[a][c[a]+1])>EPS):
                        raise RuntimeError('Box 좌표 또는 방향이 원래 조립 위치와 일치하지 않습니다.')
            finally:
                builder.Destroy()
        delete=part.Features.CreateDeleteBodyBuilder(_read(_read(NXOpen.Features,'DeleteBody'),'Null'))
        try:
            rule=part.ScRuleFactory.CreateRuleBodyDumb(old)
            if delete.BodyToDelete is None:
                delete.BodyToDelete=part.ScCollectors.CreateCollector()
            delete.BodyToDelete.ReplaceRules([rule],False)
            if delete.CommitFeature() is None:
                raise RuntimeError('기존 Promote 바디를 소비하는 Delete Body 피처 생성 실패')
        finally:
            delete.Destroy()
        if session.UpdateManager.DoUpdate(mark):
            raise RuntimeError('Box 재생성 후 NX 업데이트 실패')
        bodies=solids_of(part)
        if set(created)!={b.Tag for b in bodies}:
            raise RuntimeError('재생성한 바디 집합이 일치하지 않습니다. 중복 형상을 확인하세요.')
        actual=query_mass_volume(model,bodies)
        if not actual or abs(actual/grid.volume()-1.)>2.e-5:
            raise RuntimeError('재생성한 형상의 총체적이 일치하지 않습니다.')
        return bodies
    except Exception:
        session.UndoToMark(mark,None)
        raise
    finally:
        session.DeleteUndoMark(mark,None)



# ---------- Mapped quads swept into one shared-node, linear HEXA8 mesh ----------
def plan_mesh(grid,target,report):
    grid.validate()
    if not math.isfinite(target) or target<=0:
        raise ValueError('요소 크기는 양수여야 합니다.')
    widths=[[y-x for x,y in zip(v,v[1:])] for v in grid.levels]
    # Propagate sizing over shared planes. No duplicate nodes at a split.
    if min(map(min,widths))<.001:
        raise RuntimeError('0.001 mm 미만의 미세 구간이 있습니다.')
    steps=[[max(1,int(math.ceil(x/target-1.e-9))) for x in v] for v in widths]
    for iteration in range(16):
        changed=False
        for c in sorted(grid.cells):
            thin=min(widths[a][c[a]]/steps[a][c[a]] for a in XYZ)
            for a in XYZ:
                i=c[a]
                count=int(math.ceil(widths[a][i]/(5.*thin)-1.e-8))
                if count>steps[a][i]:
                    steps[a][i]=count
                    changed=True
        if not changed:
            break
    expected=sum(product3([steps[a][c[a]] for a in XYZ]) for c in grid.cells)
    if expected>500000:
        raise RuntimeError('예상 HEXA8 %s개 · 한 번에 50만 개까지 처리합니다. 요소 크기와 미세 단차를 확인하세요.'%format(expected,','))
    coords=[]
    offsets=[]
    for axis,levels in enumerate(grid.levels):
        values=[]
        offsets.append([])
        for i,n in enumerate(steps[axis]):
            offsets[-1].append(len(values))
            values.extend(levels[i]+widths[axis][i]*k/n for k in range(n))
        values.append(levels[-1])
        coords.append(values)
    ids={}
    points=[]
    elements=[]
    def node(x,y,z):
        key=x,y,z
        index=ids.get(key)
        if index is None:
            index=len(points)
            ids[key]=index
            points.append(grid.world(tuple(coords[a][key[a]] for a in XYZ)))
        return index
    def quad(x,y,z):
        return (node(x,y,z),node(x+1,y,z),node(x+1,y+1,z),node(x,y+1,z))
    aspect=1.
    volume=0.
    min_jac=float('inf')
    for c in sorted(grid.cells):
        dims=[widths[a][c[a]]/steps[a][c[a]] for a in XYZ]
        aspect=max(aspect,max(dims)/min(dims))
        jac=product3(dims)/8.
        min_jac=min(jac,min_jac)
        limits=[range(offsets[a][c[a]],offsets[a][c[a]]+steps[a][c[a]]) for a in XYZ]
        volume+=product3(dims)*product3(list(map(len,limits)))
        for x,y in itertools.product(*limits[:2]):
            lower=quad(x,y,limits[2].start)
            for z in limits[2]:
                if len(elements)%2000==0:
                    pulse(report,'QUAD 단면 스윕 준비',len(elements),expected,'요소')
                upper=quad(x,y,z+1)
                elements.append(lower+upper)
                lower=upper
    if (min_jac<=0 or aspect>5.00001 or len(elements)!=expected or
            abs(volume/grid.volume()-1)>1.e-7):
        raise RuntimeError('HEXA8 체적, Jacobian 또는 종횡비 검사 실패')
    return dict(points=points,elements=elements,aspect=aspect,jac=min_jac,volume=volume)


def activate_fem(session,sf,fem,ip,report):
    if _read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        result=session.Parts.SetDisplay(fem,False,False)
        if isinstance(result,(tuple,list)) and len(result)>1:
            verify_rows(load_rows(result[-1],report),'FEM 전환',report)
    if _read(session.Parts.BaseWork,'Tag')!=fem.Tag:
        fem.SetFemAsWork()
    if session.Parts.BaseWork.Tag!=fem.Tag or not sf.IsFem(fem.Tag):
        raise RuntimeError('NX 작업 파트가 대상 FEM과 일치하지 않습니다.')
    related=[_read(fem,'IdealizedPart'),_read(fem,'AssociatedCadPart')]
    if not any(_read(p,'Tag')==ip.Tag for p in related):
        if ip.Tag not in _fem_cad_tags(sf, fem, report):
            raise RuntimeError('FEM과 승인된 이상화 파트의 연결이 일치하지 않습니다.')
    if abs(unit_factor(fem)-unit_factor(ip))>1.e-9:
        raise RuntimeError('PRT와 FEM 길이 단위가 다릅니다.')


def sync_solids(fem,bodies):
    opt=NXOpen.CAE.FemPart.UseBodiesOption.SelectedBodies
    sync=fem.NewFemSynchronizeOptions()
    try:
        fem.SetGeometryData(opt,bodies,sync)
    finally:
        sync.Dispose()
    fem.BaseFEModel.UpdateFemodel()
    check_solids(fem,bodies)


def check_solids(fem,bodies):
    mode,actual,opts=fem.GetGeometryData()
    try:
        if (mode!=NXOpen.CAE.FemPart.UseBodiesOption.SelectedBodies or
            {b.Tag for b in actual}!={b.Tag for b in bodies}):
            raise RuntimeError('FEM의 동기화 대상이 승인한 Box 바디와 다릅니다.')
    finally:
        if opts is not None:
            opts.Dispose()


def configure_hexa(builder):
    cae=NXOpen.CAE
    builder.MeshName='MODULE_HEXA8'
    builder.NewMeshOption=cae.MultipleElementCreateBuilder.NewMeshType.Create
    el=builder.ElementType
    el.DestinationCollector.ElementContainer=_read(cae.MeshCollector,'Null')
    errors=[]
    for dimension in ('AnySolid','SweepSolid'):
        try:
            el.ElementDimension=getattr(cae.ElementTypeBuilder.ElementType,dimension)
            el.ElementOrder=cae.ElementTypeBuilder.ElementOrderType.Linear
            names=list(el.GetElementTypeNames() or [])
            options=[x for x in names if re.sub('[^0-9A-Z]','',x.upper()) in ('CHEXA8','HEXA8','HEX8','CHEXA')]
            if not options and names:
                raise RuntimeError(' / '.join(names[:12]))
            el.ElementTypeName=options[0] if options else 'CHEXA(8)'
            el.DestinationCollector.AutomaticMode=True
            return
        except Exception as exc:
            errors.append(one_line(exc))
    raise RuntimeError('선형 CHEXA(8) 형식을 사용할 수 없습니다. '+' · '.join(errors))


def write_mesh(fem,plan,report):
    fe=fem.BaseFEModel
    mgr=fe.NodeElementMgr
    factor=unit_factor(fem)
    points,elements=plan['points'],plan['elements']
    report.stage('NX CAE 절점 생성')
    builder=mgr.CreateMultipleNodeCreateBuilder(len(points))
    try:
        builder.StartLabel=1
        builder.LabelIncrement=1
        for i in range(0,len(points),8192):
            pulse(report,'NX CAE 절점 생성',i,len(points),'개')
            builder.AddNodes([NXOpen.Point3d(*scaled(p,1./factor)) for p in points[i:i+8192]])
        nodes=sorted(builder.CommitNodes(),key=lambda n:n.Label)
    finally:
        builder.Destroy()
    if len(nodes)!=len(points) or any(n.Label!=i+1 for i,n in enumerate(nodes)):
        raise RuntimeError('NX 절점 수 또는 번호가 일치하지 않습니다.')
    report.stage('NX CAE 공유 절점 HEXA8 생성')
    builder=mgr.CreateMultipleElementCreateBuilder(len(elements))
    try:
        builder.StartLabel=1
        builder.LabelIncrement=1
        configure_hexa(builder)
        for i,conn in enumerate(elements):
            if i%250==0:
                pulse(report,'NX CAE HEXA8 생성',i,len(elements),'개')
            builder.AddElement([nodes[j] for j in conn])
        created=builder.CommitElements()
        if len(created)!=len(elements):
            raise RuntimeError('NX CAE HEXA8 생성 개수 불일치')
    finally:
        builder.Destroy()
    fe.UpdateFemodel()


def verify_mesh(fem,sf,plan,report,full):
    counts=(int(_tag_value(sf.CountAllNodesOfValidElements())),int(_tag_value(sf.CountAllValidElements())))
    expected=len(plan['points']),len(plan['elements'])
    if counts!=expected:
        raise RuntimeError('유효 절점·요소 수 불일치 · NX %s / 계획 %s'%(counts,expected))
    if not full:
        return
    fe=fem.BaseFEModel
    factor=unit_factor(fem)
    nodes=fe.FenodeLabelMap
    try:
        if nodes.NumNodes!=expected[0]:
            raise RuntimeError('미사용 또는 중복 절점이 있습니다.')
        for i,pt in enumerate(plan['points']):
            if i%500==0:
                pulse(report,'저장된 절점 위치 검증',i,expected[0],'개')
            xyz=scaled(as_xyz(nodes.GetNode(i+1).Coordinates),factor)
            if max(map(abs,delta(xyz,pt)))>EPS:
                raise RuntimeError('조립 좌표와 절점 위치가 다릅니다. 절점 %d'%(i+1))
    finally:
        nodes.Dispose()
    elements=fe.FeelementLabelMap
    try:
        if elements.NumElements!=expected[1]:
            raise RuntimeError('전체 요소 수 불일치')
        for i,conn in enumerate(plan['elements']):
            if i%250==0:
                pulse(report,'저장된 HEXA8 연결 검증',i,expected[1],'개')
            e=elements.GetElement(i+1)
            if e.Shape!=NXOpen.CAE.ElementTypes.Shape.Hex or e.NumberOfCornerNodes!=8:
                raise RuntimeError('8절점 육면체가 아닌 요소가 있습니다. 요소 %d'%(i+1))
            if tuple(n.Label-1 for n in e.GetNodes())!=conn:
                raise RuntimeError('공유 절점 또는 요소 방향 불일치 · 요소 %d'%(i+1))
    finally:
        elements.Dispose()



# ---------- Transaction boundaries ----------
def filenames(src):
    source=os.path.abspath(src)
    base,ext=os.path.splitext(source)
    if ext.lower()!='.prt' or not os.path.isfile(source):
        raise ValueError('저장된 원본 NX 어셈블리(.prt) 한 개를 선택하세요.')
    if base.lower().endswith('_i'):
        raise ValueError('원본 MODULE_ASSY.prt를 선택하세요. 기존 _i.prt는 자동으로 확인합니다.')
    return source,base+'_i.prt',base+'_i.fem'


def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        while True:
            buf=f.read(1048576)
            if not buf:
                return h.hexdigest()
            h.update(buf)


def file_unchanged(path,expected):
    if sha(path)!=expected:
        raise RuntimeError('처리 중 파일이 변경되었습니다. '+path)


def absent(session,path):
    if os.path.lexists(path) or _by_path(session,path) is not None:
        raise FileExistsError('기존 결과를 덮어쓸 수 없습니다. '+path)


def _failed_fem(path):
    # Preserve the user's file, but never present a failed SaveAs as a result.
    return path+'.failed-'+str(os.stat(path).st_mtime_ns)+'.txt'


def save_as(session,part,path):
    absent(session,path)
    status=part.SaveAs(path)
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('NX Save As 미저장 파트 또는 객체가 있습니다.')
        finally:
            status.Dispose()
    if _native_path(part.FullPath)!=_native_path(path) or not os.path.isfile(path) or os.path.getsize(path)<=0:
        raise RuntimeError('NX Save As 파일 검증 실패 · '+path)


def from_approved(session,sf,ip,bodies,temp,report):
    # Resume path: never create a second idealized part from the approved part.
    create=_read(sf,'CreateFem')
    if callable(create):
        tags=[b.Tag for b in bodies]
        try:
            handle=create(temp,ip.Tag,'',False,len(tags),tags,'NX NASTRAN','Structural',0,[])
        except TypeError:
            absent(session,temp)
            handle=create(temp,ip.Tag,'',False,tags,'NX NASTRAN','Structural',[])
        fem=_native_tag_object(session,handle) if handle else None
        if fem is None:
            fem=_by_path(session,temp)
    else:
        cae=NXOpen.CAE
        fem=session.Parts.NewBaseDisplay(temp,ip.PartUnits)
        opts=fem.NewFemCreationOptions()
        sync=fem.NewFemSynchronizeOptions()
        try:
            opts.SetAutoGenIdeal(False)
            opts.SetCadData(ip,'')
            opts.SetGeometryOptions(cae.FemCreationOptions.UseBodiesOption.SelectedBodies,bodies,sync)
            ax=_native_enum(cae.BaseFemPart.AxisymAbstractionType,('None','NoneValue','None_','_None','NotSet'))
            opts.SetSolverOptions('NX NASTRAN','Structural',ax)
            opts.SetDescription([])
            fem.FinalizeCreation(opts)
        finally:
            opts.Dispose()
            sync.Dispose()
    if fem is None or _native_path(fem.FullPath)!=_native_path(temp):
        raise RuntimeError('승인된 PRT의 FEM 생성 경로를 확인할 수 없습니다.')
    return fem


def confirm_cad(job,report,grid,plan,bodies,info):
    dims=sorted((v[-1]-v[0] for v in grid.levels),reverse=True)
    lines=['CAD 저장 및 형상 확인 완료',job['ip'],'',info,
           '외곽 치수   %.4g × %.4g × %.4g mm'%tuple(dims),
           '솔리드 %d개   ·   체적 %s mm³'%(len(bodies),format(grid.volume(),',.2f')),
           'HEXA8 %s개   ·   절점 %s개   ·   최대 종횡비 %.2f'%(
               format(len(plan['elements']),','),format(len(plan['points']),','),plan['aspect'])]
    lines.extend(report.warnings)
    lines+=['','승인하고 '+os.path.basename(job['fem'])+'을 생성하시겠습니까?',
            '아니요를 누르면 PRT만 유지합니다. NX에서 검토한 뒤 같은 원본을 다시 선택하면 됩니다.',
            '공유 절점 방식입니다. 재질과 해석 물성은 별도로 지정하세요.']
    return message('\n'.join(lines),0x124,TITLE+'  |  CAD 승인')==6


def run_module(session,uf,model,src,report):
    source,ipath,final=filenames(src)
    job=dict(input=source,ip=ipath,fem=final,hole_mm=25.,blend_mm=25.,engraving_mm=.6,
             engraving_mode='recessed',step_mm=0.,pocket_mm=0.,preview=False,size=8.)
    folder=os.path.dirname(source)
    token='nxmod_'+uuid.uuid4().hex
    temp=os.path.join(folder,token+'.fem')
    retry=os.path.join(folder,token+'_cad.fem')
    draft=os.path.join(folder,token+'_i.prt')
    staged=draft
    sf=uf.Sf
    viewer=getattr(report,'viewer',None)
    readonly=bool(viewer and os.path.isfile(final) and os.path.isfile(ipath))
    if readonly and (not os.path.getsize(final) or os.path.isfile(_failed_fem(final))):
        raise RuntimeError('이전 FEM 저장 또는 검증이 실패했습니다. 해당 FEM을 다른 이름으로 보관하고 원본 PRT를 다시 선택하세요. '+final)
    if not readonly:
        absent(session,final)
    absent(session,temp)
    absent(session,draft)
    absent(session,retry)
    resume=os.path.lexists(ipath)
    if resume and (not os.path.isfile(ipath) or os.path.islink(ipath) or os.path.samefile(ipath,source)):
        raise RuntimeError('기존 이상화 파트 경로를 확인하세요. '+ipath)
    if not resume:
        absent(session,ipath)
    initial=sha(source)
    old_ip=sha(ipath) if resume else None
    existing={p.Tag for p in _open_documents(session)}
    original_display=_read(session.Parts,'BaseDisplay')
    original_work=_read(session.Parts,'BaseWork')
    master=ip=fem=None
    try:
        report.stage('원본 조립품과 하위 파트 로드')
        master=open_design(session,source,report)
        if sf.IsIdealizedPart(master.Tag):
            raise ValueError('이미 이상화된 입력입니다. 원본 어셈블리를 선택하세요.')
        if viewer:
            rows=[] if resume else box_candidates(uf,master,model,report)
            viewer.meta['resume']=resume
            viewer.before(session,master,uf,rows)
        if resume:
            report.stage('저장된 이상화 파트와 Master 연결 확인')
            ip=open_design(session,ipath,report)
            _verify_master(session,sf,ip,master,source,ipath,report)
            bodies=solids_of(ip)
            if not bodies:
                raise RuntimeError('기존 이상화 파트에 해석용 솔리드가 없습니다.')
            report.saved_ip=ipath
            info='저장된 이상화 파트 재사용 · CAD 편집 없음'
            if viewer:
                viewer.after(ip,uf,bodies,info)
                if readonly:
                    return dict(state='view',ip=ipath,fem=final,message='기존 결과 비교 중 · 파일을 수정하지 않았습니다.')
                viewer.choose([],job,True)
            else:
                settings_dialog([dict(label=os.path.basename(ipath)+'   ·   솔리드 %d개'%len(bodies))],job,True)
            file_unchanged(ipath,old_ip)
        else:
            if viewer:
                selected=viewer.choose(rows,job,False)
            else:
                rows=box_candidates(uf,master,model,report)
                report.stage('Box 선택 및 이상화 조건 입력 대기')
                selected=settings_dialog(rows,job)
            file_unchanged(source,initial)
            report.row('선택',selected['label'])
            root_solids=[find_occurrence(session,uf,selected['comp'],b) for b in selected['bodies']]
            report.stage('3.7 New Idealized Part · 조립품 Master 연결')
            fem,ip=_idealized_document(session,sf,master,root_solids,temp,draft,report)
            staged=ip.FullPath
            at_target=_native_path(staged)==_native_path(ipath)
            target_version=sha(ipath) if at_target and os.path.isfile(ipath) else None
            ip=_show_part(session,ip,report)
            ref=_verify_master(session,sf,ip,master,source,staged,report)
            report.stage('선택한 조립 위치에서 Box Promote')
            component=ip_component(uf,ref,selected['path'])
            _promote_local(session,uf,model,ip,component,selected['bodies'],report,
                           [b.Tag for b in root_solids])
            ensure_copy(session,staged)
            report.stage('3.7 형상 정리 및 편집 전후 검사')
            runner=Runner(session,ip,model,job,report)
            if viewer:
                viewer.candidates(runner)
            state,note=runner.process(False)
            if state=='error':
                raise RuntimeError(note)
            if state=='partial':
                report.warn('일부 형상 정리 미완료 · '+note)
            report.row('3.7',note)
            info=selected['label']+'\n'+note
            report.stage('외곽 및 벽·바닥·플랜지 분할면 추출')
            old=solids_of(ip)
            grid=extract_grid(ip,old,model,report,job['pocket_mm'])
            original_volume=runner.start.volume
            if original_volume:
                info+='\n원본 Box 대비 체적 변화 %+.3f%%'%(100.*(grid.volume()/original_volume-1.))
            report.stage('해석용 Box 재생성')
            bodies=replace_box(session,ip,old,grid,model,report)
            blank_master(ref,report)
            _verify_master(session,sf,ip,master,source,staged,report)
            # Plan before publishing CAD. An unmeshable model is not a finished result.
            report.stage('CAD 저장 전 스윕 가능 여부 확인')
            plan_mesh(grid,job['size'],report)
            file_unchanged(source,initial)
            report.stage('이상화 파트 저장')
            if at_target:
                if target_version:
                    file_unchanged(ipath,target_version)
                elif os.path.lexists(ipath):
                    raise FileExistsError('기존 결과를 덮어쓸 수 없습니다. '+ipath)
                _save_native(ip,ipath)
            else:
                save_as(session,ip,ipath)
            _verify_master(session,sf,ip,master,source,ipath,report)
            report.saved_ip=ipath
            old_ip=sha(ipath)
            if viewer:
                viewer.after(ip,uf,solids_of(ip),info)
        report.stage('저장된 Box 솔리드에서 최종 메시 계획 수립')
        bodies=solids_of(ip)
        grid=extract_grid(ip,bodies,model,report,strict=True)
        plan=plan_mesh(grid,job['size'],report)
        report.stage('CAD 사용자 승인 대기')
        approved=viewer.approve(grid,plan) if viewer else confirm_cad(job,report,grid,plan,bodies,info)
        if not approved:
            return dict(state='cad',ip=ipath,message='이상화 PRT를 유지했습니다. 같은 원본을 다시 선택하면 FEM 단계부터 이어집니다.')
        file_unchanged(source,initial)
        file_unchanged(ipath,old_ip)
        absent(session,final)
        report.stage('승인된 Box를 NX Nastran Structural FEM에 연결')
        if fem is None:
            fem=from_approved(session,sf,ip,bodies,temp,report)
        try:
            activate_fem(session,sf,fem,ip,report)
            sync_solids(fem,bodies)
        except StopRequested:
            raise
        except Exception as exc:
            if resume:
                raise
            # An NX version may keep old promoted-body references after Delete Body.
            # Retry once with the saved, approved idealized part as the CAE input.
            report.row('초기 FEM 동기화 오류',one_line(exc))
            report.stage('승인된 PRT에서 FEM 연결 다시 생성')
            close_copy(fem)
            fem=None
            _show_part(session,ip,report)
            _verify_master(session,sf,ip,master,source,ipath,report)
            file_unchanged(ipath,old_ip)
            fem=from_approved(session,sf,ip,bodies,retry,report)
            activate_fem(session,sf,fem,ip,report)
            sync_solids(fem,bodies)
        working_fem=fem.FullPath
        write_mesh(fem,plan,report)
        verify_mesh(fem,sf,plan,report,False)
        report.stage('임시 FEM 저장 후 다시 열기')
        _save_native(fem,working_fem)
        close_copy(fem)
        fem=None
        fem,status=session.Parts.OpenBaseDisplay(working_fem)
        verify_rows(load_rows(status,report),'FEM 재열기',report)
        if _native_path(fem.FullPath)!=_native_path(working_fem):
            raise RuntimeError('다시 연 FEM 경로가 다릅니다.')
        activate_fem(session,sf,fem,ip,report)
        check_solids(fem,bodies)
        report.stage('재열기 후 연결·절점·요소 검사')
        verify_mesh(fem,sf,plan,report,True)
        file_unchanged(ipath,old_ip)
        file_unchanged(source,initial)
        report.stage('최종 FEM 저장')
        try:
            save_as(session,fem,final)
            activate_fem(session,sf,fem,ip,report)
            verify_mesh(fem,sf,plan,report,False)
            file_unchanged(source,initial)
            file_unchanged(ipath,old_ip)
        except Exception as exc:
            if os.path.isfile(final) and _native_path(_read(fem,'FullPath') or working_fem)==_native_path(final):
                try:
                    with io.open(_failed_fem(final),'x',encoding='utf-8-sig') as note:
                        note.write('NX Module 3.7.8 · FEM 검증 실패\n'+one_line(exc))
                except OSError as problem:
                    report.row('실패 기록',one_line(problem))
            raise
        return dict(state='ok',ip=ipath,fem=final,
            message='HEXA8 %s개  ·  절점 %s개\n재질과 물성은 NX에서 지정하세요.'%(
                format(len(plan['elements']),','),format(len(plan['points']),',')))
    finally:
        # Never close unsaved documents belonging to the user's interactive session.
        visited=set()
        for doc in (fem,_by_path(session,temp),_by_path(session,retry),ip,_by_path(session,draft)):
            if doc is None or id(doc) in visited:
                continue
            visited.add(id(doc))
            tag=_read(doc,'Tag')
            if not tag or tag in existing or tag not in {p.Tag for p in _open_documents(session)}:
                continue
            try:
                close_copy(doc)
            except Exception as exc:
                report.warn('문서 닫기 실패 · '+one_line(exc))
        cleanup = [draft,temp,retry]
        if (staged != draft and os.path.basename(staged).lower().startswith(token.lower())
                and _native_path(os.path.dirname(staged)) == _native_path(folder)):
            cleanup.append(staged)
        for p in cleanup:
            if not os.path.islink(p) and os.path.isfile(p) and _by_path(session,p) is None:
                try:
                    os.unlink(p)
                except OSError as exc:
                    report.warn('임시 문서 정리 실패 · '+one_line(exc))
        if original_display is not None:
            try:
                st=session.Parts.SetDisplay(original_display,False,False)
                if isinstance(st,(tuple,list)) and len(st)>1:
                    load_rows(st[-1],report)
                if original_work is not None and session.Parts.BaseWork.Tag!=original_work.Tag:
                    session.Parts.SetWork(original_work)
            except Exception as exc:
                report.warn('기존 표시 파트 복원 실패 · '+one_line(exc))


def main():
    global NXOpen
    path=os.environ.get('NX_IDEALIZE_JOB','')
    report=None
    try:
        if path:
            with io.open(path,'r',encoding='utf-8-sig') as fp:
                request=json.load(fp)
                src=request['input']
        else:
            src=choose_interactive()
            if not src:
                return
        report=ModuleLog(path,src)
        if path and request.get("review")==1:
            report.viewer=LiveReview(report,src)
        import NXOpen
        import NXOpen.UF
        import NXOpen.Features
        import NXOpen.Assemblies
        import NXOpen.CAE
        try:
            import NXOpen.Utilities
        except ImportError:
            pass
        session=NXOpen.Session.GetSession()
        uf=NXOpen.UF.UFSession.GetUFSession()
        model=getattr(uf,'Modeling',None)
        result=run_module(session,uf,model if model is not None else uf.Modl,src,report)
    except StopRequested as exc:
        result=dict(state='cancel',message=one_line(exc))
    except Exception as exc:
        result=dict(state='error',message=(report.phase+'\n' if report else '')+failure_message(exc))
        if report:
            report.row('오류',traceback.format_exc())
    if report:
        if report.saved_ip:
            result['ip']=report.saved_ip
        result['warnings']=report.warnings
        if path and (result['state']=='error' or report.warnings):
            try:
                with io.open(path+'.log','w',encoding='utf-8-sig') as fp:
                    fp.write('\n'.join(report.journal))
            except OSError:
                pass
    if path:
        put_json(path+'.result.json',result)
    else:
        lines=[result['message'],result.get('ip',''),result.get('fem','')]+result.get('warnings',[])
        message('\n'.join(filter(None,lines)),16 if result['state']=='error' else 64)


if __name__=='__main__':
    main()

