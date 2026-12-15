# -*- coding: utf-8 -*-
# NX_ASSY_37_ENTRYPOINT
"""NX ASSY Idealizer 3.7 | NX Open Python journal | Windows / NX 2007
Run NX_Assy_37.exe or play this file in native NX. No third-party imports.
Geometry decisions are pure Python in millimetres. Only the NX adapter edits CAD.
"""
from __future__ import print_function
import collections
import contextlib
import csv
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
        self.batch = None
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
        if self.batch is not None:
            b = self.batch
            count = len(b._parts)
            completed = len(b._finished) - b._counts['stopped'] - b._counts['pending']
        pct = min(100, int(100 * completed / max(count,1)))
        overall = '처리 %d / 확인 %d개 · %d%%' % (completed,count,pct)
        if self.batch is not None:
            if b._counts['error']:
                overall += ' · 실패 %d' % b._counts['error']
            if b._counts['excluded']:
                overall += ' · 제외 %d' % b._counts['excluded']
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
            return 'partial', msg + ' 처리 · 실패 %d개 · CSV 확인 필요' % count['fail']
        return 'ok', msg + ' 처리 완료'


def load_job(job):
    raw = job.get('inputs') or [job['input']]
    if not isinstance(raw,list) or not all(isinstance(x,str) and x for x in raw):
        raise ValueError('입력 파일 목록이 잘못되었습니다.')
    inputs = [os.path.abspath(path) for path in raw]
    source = inputs[0]
    if any(os.path.splitext(path)[1].lower() not in ('.prt','.stp','.step') for path in inputs):
        raise ValueError('PRT, STEP 또는 STP 파일을 지정하세요.')
    if len(inputs)==1 and not os.path.isfile(source):
        raise ValueError('입력 파일이 없습니다. ' + source)
    dest = os.path.abspath(job.get('output_dir') or os.path.dirname(source))
    if not os.path.isdir(dest):
        raise ValueError('지정한 저장 폴더가 없습니다.')
    d = float(job.get('hole_mm', DEFAULT_HOLE_MM))
    r = float(job.get('blend_mm', DEFAULT_BLEND_MM))
    depth = float(job.get('engraving_mm', DEFAULT_ENGRAVING_MM))
    step_mm=float(job.get('step_mm',0.))
    mode = job.get('engraving_mode', 'recessed')
    if mode != 'recessed':
        raise ValueError('각인 모드를 확인하세요.')
    if not all(math.isfinite(x) and x >= 0 for x in (d, r, depth,step_mm)) or not max(d, r, depth,step_mm):
        raise ValueError('상한은 0 이상이어야 하며 한 항목 이상을 켜야 합니다.')
    preview = job.get('preview', False)
    if not isinstance(preview, bool):
        raise ValueError('preview 항목은 true 또는 false로 지정하세요.')
    ref_dir = job.get('reference_dir', '') or ''
    if ref_dir:
        ref_dir = os.path.abspath(ref_dir)
        if not os.path.isdir(ref_dir):
            raise ValueError('지정한 참조 폴더가 없습니다.')
    exclude_text = job.get('exclude_text', DEFAULT_EXCLUDE)
    if not isinstance(exclude_text, str):
        raise ValueError('제외할 이름은 쉼표로 구분한 문자열로 입력하세요.')
    promote = job.get('promote',True)
    workers = job.get('workers',1)
    if not isinstance(promote,bool):
        raise ValueError('promote 값은 true 또는 false여야 합니다.')
    if type(workers) is not int or not 1<=workers<=8:
        raise ValueError('NX 동시 실행 수를 1~8 사이의 정수로 입력하세요.')
    return dict(input=source, inputs=inputs, promote=promote, workers=workers,
                runner=job.get('runner',''), journal=job.get('journal',''), output_dir=dest, hole_mm=d, blend_mm=r, preview=preview,
                reference_dir=ref_dir, exclude_text=exclude_text, engraving_mm=depth, engraving_mode=mode,step_mm=step_mm)


def safe_cell(s):
    # Keep arbitrary NX error messages as text when opening CSV in Excel.
    s = str(s).replace('\r', ' ').replace('\n', ' ')
    return "'" + s if s.lstrip().startswith(('=', '+', '-', '@')) else s


class Report(object):
    def __init__(self, job):
        self.monitor = job.get('_monitor')
        self.last_flush = time.monotonic()
        stem = os.path.splitext(os.path.basename(job['input']))[0]
        for i in range(1, 10001):
            # Reserve the CSV exclusively as before, keeping _i last even on collisions.
            suffix='' if i==1 else '_%02d'%i
            logfile=stem+('_preview' if job['preview'] else '_idealized')+suffix
            part=logfile if job['preview'] else stem+suffix+'_i'
            self.path=os.path.join(job['output_dir'],logfile+'.csv')
            self.target=os.path.join(job['output_dir'],part+'.prt')
            if os.path.lexists(self.target):
                continue
            try:
                self.file = io.open(self.path, 'x', encoding='utf-8-sig', newline='')
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError('비어 있는 출력 파일명을 찾지 못했습니다.')
        self.item = review_item(job['input'])
        self.writer = csv.writer(self.file)
        self.writer.writerow(['상태', '종류', '지름·반경·각인 높이차(mm)', 'X(mm)', 'Y(mm)', 'Z(mm)',
                              '바디 태그', '작업 당시 면 태그', '판정 근거', '상세'])
        self.row('입력', job['input'])

    def row(self, state, msg='', c=None):
        data = [state] + ['']*8
        if c is not None:
            label = {'LEVEL':'단차 깎기' if getattr(c,'profile','')=='STEPUP' else '단차 메우기','HOLE':getattr(c,"label","홀")+" Ø",'BLEND':'블렌드 R','TEXT':('음각 깊이' if
                     getattr(c,'relief','') == 'recessed' else '양각 높이')}[c.kind]
            data = [state, label, round(c.size, 6)]
            data += [round(v, 5) for v in c.center] + [c.body, ' '.join(map(str, c.tags)), c.method]
        self.writer.writerow(data + [safe_cell(msg)])
        now = time.monotonic()
        if (c is None and state not in ('제외','중복','순환 참조','미실행','참조 미해결')) or now-self.last_flush >= .5:
            self.file.flush()
            self.last_flush = now


def schema_of(path):
    with open(path, 'rb') as stream:
        data = stream.read(131072).upper().split(b'ENDSEC;')[0]
    if b'ISO-10303-21' not in data:
        raise ValueError('STEP Part 21 형식의 텍스트 파일을 지정하세요.')
    # A file name, preprocessor name, or author comment can mention another AP.
    schema = re.search(rb'\bFILE_SCHEMA\s*\((.*?)\)\s*;', re.sub(rb'/\*.*?\*/', b'', data, flags=re.S), re.S)
    data = schema.group(1) if schema else b''
    if b'AP242' in data or b'10303 442' in data:
        return '242'
    if b'CONFIG_CONTROL_DESIGN' in data or b'AP203' in data or b'10303 203' in data:
        return '203'
    if b'AUTOMOTIVE_DESIGN' in data or b'AP214' in data or b'10303 214' in data:
        return '214'
    raise ValueError('STEP 스키마가 AP203/214/242인지 확인하세요. NX에서 PRT로 저장해도 됩니다.')


def import_settings(session, protocol):
    key = 'STEP' + protocol + 'UG_DIR'
    def value(name):
        try:
            return session.GetEnvironmentVariableValue(name) or os.environ.get(name)
        except Exception:
            return os.environ.get(name)
    roots = [value(key)]
    root = value('UGII_BASE_DIR')
    fmt = 'step' + protocol
    if root:
        for folder in ('', 'TRANSLATORS'):
            for tail in (fmt + 'ug', fmt):
                roots.append(os.path.join(root, folder, tail))
    for base in roots:
        if base:
            filename = os.path.join(base, fmt + 'ug.def')
            if os.path.isfile(filename):
                return filename
    return ''


def load_step(session, step, protocol):
    importer_type = 'Step' + protocol + 'Importer'
    builder = getattr(session.DexManager, 'Create' + importer_type)()
    try:
        settings = import_settings(session, protocol)
        if settings:
            builder.SettingsFile = settings
        builder.InputFile = step
        builder.OutputFile = session.Parts.Work.FullPath
        builder.FileOpenFlag = False
        builder.ImportTo = getattr(NXOpen, importer_type).ImportToOption.WorkPart
        builder.FlattenAssembly = True
        builder.ObjectTypes.Solids = True
        builder.ProcessHoldFlag = True
        builder.Commit()  # Importers may return None on success.
    finally:
        builder.Destroy()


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
            raise RuntimeError(phase + ' · ' + describe_load(fatal[0]) + ' · 전체 내역은 CSV 확인')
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


def describe_child(uf, component):
    label = _text(_read(component, 'DisplayName'))
    instance = _text(_read(component, 'Name'))
    suppressed = bool(_read(component, 'IsSuppressed', False))
    proto = _read(component, 'Prototype')
    filename = _text(_read(proto, 'FullPath'))
    if not filename and proto is not None and not _read(proto, 'IsOccurrence', False):
        # Reject component prototypes belonging to an assembly context.
        owner = _read(proto, 'OwningPart')
        if owner is not None and _read(owner, 'Tag') != _read(_read(component, 'OwningPart'), 'Tag'):
            filename = _text(_read(owner, 'FullPath'))
    reasons = []
    choices = [filename] if filename else []
    # For an unloaded occurrence, Prototype can be None. Ask the instance or
    # component for the referenced file, not the parent PRT's OwningPart.
    if not filename or not os.path.isabs(filename) or not os.path.isfile(filename):
        for attr in ('Assem', 'Assembly'):
            api = _read(uf, attr)
            if api is None:
                continue
            try:
                reference = _text(api.AskPartNameOfChild(api.AskInstOfPartOcc(component.Tag)))
                if reference:
                    choices.append(reference)
            except Exception as exc:
                reasons.append(one_line(exc))
            try:
                data = api.AskComponentData(component.Tag)
                reference = _text(data)
                if reference:
                    choices.append(reference)
                if not instance and isinstance(data, (tuple, list)) and len(data) > 2:
                    instance = _text(data[2])
            except Exception as exc:
                reasons.append(one_line(exc))
    for name in choices:
        if os.path.isabs(name) and os.path.isfile(name):
            filename = name
            break
    else:
        filename = next((s for s in choices if os.path.isabs(s)), choices[0] if choices else '')
    return dict(file=filename, display=label, instance=instance, suppressed=suppressed,
                error=' | '.join(reasons)[:320] if not (filename or label) else '')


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
def parent_only(session, report):
    options = _read(session.Parts, 'LoadOptions')
    if options is None:
        report.row('참고', 'NX 로드 옵션 조회 불가 · 기존 설정 사용')
        yield
        return
    enums = _read(NXOpen, 'LoadOptions')
    values = _read(enums, 'LoadComponents')
    none_mode = None
    for name in ('NotSet', 'NoneValue', 'None', 'NoneOption', 'None_'):
        none_mode = _read(values, name)
        if none_mode is not None:  # zero is a valid enum
            report.row('로드 설정', 'LoadComponents.' + name)
            break
    with _temporary_load_options(options, report) as pair:
        read, change = pair
        for key in ('AbortOnFailure', 'AllowSubstitution'):
            try:
                change(key, False)
            except Exception as exc:
                report.row('참고', key + ' 설정 불가 · ' + one_line(exc))
        if none_mode is None:
            report.row('참고', '하위 부품 자동 로드는 NX의 현재 설정을 사용합니다.')
        else:
            try:
                change('ComponentsToLoad', none_mode)
                # Request exact geometry only after confirming children are disabled.
                full = _read(_read(enums, 'LoadOption'), 'FullyLoad')
                if full is not None and _read(options, 'PartLoadOption') is not None:
                    change('PartLoadOption', full)
            except Exception as exc:
                report.row('참고', '상위 부품 로드 옵션 적용 제한 · ' + one_line(exc))
        report.row('로드 확인', 'ComponentsToLoad=%s · PartLoadOption=%s' %
                   (_read(options, 'ComponentsToLoad', '?'), _read(options, 'PartLoadOption', '?')))
        yield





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


def _bare_file(value):
    leaf = str(value or '').strip().replace('\\', '/').split('/')[-1].casefold()
    return leaf[:-4] if leaf.endswith('.prt') else leaf


def _uf_instance_row(api, tag):
    # CycleInstOfPart yields instance tags, not the occurrence tags used by GetChildren.
    names, notes = [], []
    instance, suppressed = '', False
    for method in ('AskPartNameOfChild', 'AskComponentData', 'AskSuppressState'):
        read = _read(api, method)
        if not callable(read):
            continue
        try:
            value = read(tag)
            if method == 'AskSuppressState':
                suppressed = bool(value[0] if isinstance(value, (tuple, list)) else value)
                continue
            name = _text(value)
            if name:
                names.append(name)
            if method == 'AskComponentData' and isinstance(value, (tuple, list)) and len(value) > 2:
                instance = _text(value[2])
        except Exception as exc:
            notes.append(method + ' · ' + one_line(exc))
    path = next((p for p in names if os.path.isabs(p) and os.path.isfile(p)),
                next((p for p in names if os.path.isabs(p)), names[0] if names else ''))
    return dict(file=path, display='', instance=instance, suppressed=suppressed,
                error='' if path else (' | '.join(notes) or 'UF에서 참조 파일명 미제공')[:320])


def list_child_rows(uf, work, report):
    """Read child names without loading their prototypes or retaining NX objects."""
    failed = ''
    try:
        children = direct_components(work)
    except Exception as exc:
        failed = 'GetChildren · ' + one_line(exc)
        report.row('조립 구조 진단', failed)
        children = []
    rows = []
    for i,child in enumerate(children):
        pulse(report,'조립품 구성 읽기',i,len(children))
        try:
            rows.append(describe_child(uf, child))
        except Exception as exc:
            rows.append(dict(file='', display=_text(_read(child, 'DisplayName')),
                             instance=_text(_read(child, 'Name')),
                             suppressed=bool(_read(child, 'IsSuppressed', False)), error=one_line(exc)))
            report.row('부품 조회 진단', one_line(exc))
    if rows and all(r['file'] for r in rows):
        return rows
    if not failed and not rows and _read(_read(work, 'ComponentAssembly'), 'RootComponent') is None:
        return []

    for attr in ('Assem', 'Assembly'):
        api = _read(uf, attr)
        cycle = _read(api, 'CycleInstOfPart')
        if not callable(cycle):
            continue
        found, tag = {}, 0
        try:
            while True:
                pulse(report,'하위 부품 참조 조회',len(found))
                tag = cycle(work.Tag, tag)
                if not tag:
                    break
                if tag in found:
                    raise RuntimeError('동일한 인스턴스 태그가 반복됩니다.')
                found[tag] = _uf_instance_row(api, tag)
        except StopRequested:
            raise
        except Exception as exc:
            report.row('조립 구조 진단', attr + '.CycleInstOfPart · ' + one_line(exc))
            continue
        if not found:
            continue
        report.row('UF 부품 조회', '직속 인스턴스 %d개' % len(found))
        if not rows:
            return list(found.values())

        # Never zip two orderings or append a second record per occurrence.
        # Prefer exact instance tags. A unique instance name is the fallback.
        unmatched = []
        by_name, by_file = collections.defaultdict(list), collections.defaultdict(list)
        for k, item in found.items():
            by_name[item['instance']].append(k)
            by_file[_bare_file(item['file'])].append(k)
        for child, row in zip(children, rows):
            try:
                key = api.AskInstOfPartOcc(child.Tag)
            except Exception:
                key = None
            for index, name in ((by_name, row['instance']),
                                (by_file, _bare_file(row['file'] or row['display']))):
                if key not in found and name and len(index[name]) == 1:
                    key = index[name][0]
            if key not in found:
                unmatched.append(row)
                continue
            item = found.pop(key)
            if not row['file'] and item['file']:
                row['file'] = item['file']
                row['instance'] = row['instance'] or item['instance']
        if found and len(unmatched) == len(found) and all(
                not (r['file'] or r['display'] or r['instance']) for r in unmatched):
            # No identities to correlate. Replace the unnamed set as a whole.
            remaining = iter(found.values())
            rows = [r if r['file'] or r['display'] or r['instance'] else next(remaining)
                    for r in rows]
        if all(row['file'] or row['display'] for row in rows):
            return rows
    if failed:
        raise RuntimeError(failed + ' · UF에서도 직속 부품을 확인할 수 없습니다.')
    if not rows:
        report.row('조립 구조 진단', '루트는 있으나 하위 인스턴스가 확인되지 않았습니다.')
    for row in rows:
        if not row['file'] and not row['display']:
            row['error'] = row['error'] or 'NX와 UF에서 참조 이름을 확인하지 못했습니다.'
            report.row('부품 조회 진단', row['error'])
    return rows


def inspect_tree(scan, rows, phase, report):
    children = scan['children']
    scan['blocked'] = ''
    if not children:
        verify_rows(rows, phase, report)
        return
    aliases = {_bare_file(x) for row in children for x in (row['file'], row['display']) if x}
    # A missing direct child is handled by the queue. Do not ignore missing
    # WAVE dependencies or a different NX error in the parent's own solid.
    other = []
    for entry in rows:
        if is_missing(entry[1], entry[2]) and _bare_file(entry[0]) in aliases:
            report.row('자식별 확인', phase + ' · ' + describe_load(entry))
        else:
            other.append(entry)
    try:
        verify_rows(other, phase, report)
    except RuntimeError as exc:
        scan['blocked'] = one_line(exc)
    report.row('조립 구조', '직속 부품 %d개 · 개별 PRT로 확인' % len(children))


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


def owning_signature(part, model, report=None, stage='분리 전 솔리드'):
    factor = unit_factor(part)
    solids = [b for b in local_bodies(part) if b.IsSolidBody]
    keys = []
    tables = []
    for i,body in enumerate(solids):
        pulse(report,stage+' · 면 목록 읽기',i,len(solids))
        tables.append(list(body.GetFaces()))
    count = sum(map(len,tables))
    scanned = 0
    pulse(report,stage+' · 면 확인',0,count,'면',True)
    for table in tables:
        faces = []
        for f in table:
            pulse(report,stage+' · 면 확인',scanned,count,'면')
            scanned += 1
            kind, point, axis, bounds, radius, extra, sign = model.AskFaceData(f.Tag)
            bb = tuple(round(v*factor, 4) for v in bounds)
            faces.append((kind, bb, round(radius*factor, 5) if kind == CYL else 0., sign if kind == CYL else 0))
        if not faces:
            raise RuntimeError('자체 솔리드에 검사할 면이 없습니다.')
        keys.append(tuple(sorted(faces)))
    pulse(report,stage+' · 체적 확인',force=True)
    return sorted(keys), query_mass_volume(model, solids) if solids else None


def check_own(before, part, model, report=None):
    if direct_components(part):
        raise RuntimeError('개별 출력 PRT에 하위 컴포넌트가 남아 있습니다.')
    after = owning_signature(part, model, report, '분리 후 솔리드')
    if before[0] != after[0] or not after[0]:
        raise RuntimeError('하위 부품 분리 전후 자체 솔리드의 면 또는 절대좌표가 달라졌습니다.')
    if before[1] is not None and after[1] is not None:
        if not math.isclose(before[1], after[1], rel_tol=1.e-6, abs_tol=1.e-5):
            raise RuntimeError('하위 부품 분리 과정에서 자체 솔리드의 체적이 달라졌습니다.')


def detach_on_copy(session, part, path, model, before, report):
    # Caller already recorded every direct child. Remove placements ONLY from
    # this disposable file, never from an input PRT or a component prototype.
    ensure_copy(session, path)
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, 'NX Idealizer local solid')
    try:
        owner = part.ComponentAssembly
        # Read children only once even for panels with thousands of inserts.
        original = [(c.Tag, c) for c in direct_components(part)]
        for i,(tag, child) in enumerate(reversed(original)):
            pulse(report,'복사본의 자식 배치 분리',i,len(original))
            try:
                owner.RemoveComponent(child)
            except Exception:
                # Removing a pattern can also remove later items in our list.
                if any(c.Tag == tag for c in direct_components(part)):
                    raise
        pulse(report,'자식 분리 후 NX 형상 갱신',force=True)
        if session.UpdateManager.DoUpdate(mark):
            raise RuntimeError('하위 부품 분리 후 NX 형상 갱신 오류')
        ensure_copy(session, path)
        check_own(before, part, model, report)
        report.row('분리', '작업 복사본에서 자식 배치를 분리하고 자체 면과 위치를 확인했습니다.')
    except Exception:
        session.UndoToMark(mark, None)
        raise
    finally:
        session.DeleteUndoMark(mark, None)


def transfer_local_solids(session, uf, model, source, folder, before, report):
    # Last resort for patterned or constrained assembly occurrences which NX
    # refuses to remove. Only local solid tags cross this transfer boundary.
    export = os.path.join(folder, 'local.x_t')
    target = os.path.join(folder, 'solid_' + uuid.uuid4().hex[:16] + '.prt')
    tags = [b.Tag for b in local_bodies(source) if b.IsSolidBody]
    if not tags or owning_signature(source, model, report, '복원한 솔리드')[0] != before[0]:
        raise RuntimeError('분리 전 자체 솔리드 상태로 복원되지 않았습니다.')
    pulse(report,'자체 솔리드 내보내기',force=True)
    uf.Ps.ExportData(tags, export)
    if not os.path.isfile(export) or not os.path.getsize(export):
        raise RuntimeError('자체 솔리드 Parasolid 내보내기 실패')
    units = NXOpen.Part.Units.Millimeters if unit_factor(source) == 1.0 else NXOpen.Part.Units.Inches
    newpart = session.Parts.NewDisplay(target, units)
    try:
        ensure_copy(session, target)
        imp = session.DexManager.CreateParasolidImporter()
        try:
            imp.InputFile = export
            imp.OutputFile = newpart.FullPath
            imp.ObjectTypes.Solids = True
            pulse(report,'자체 솔리드 가져오기',force=True)
            imp.FlattenAssembly = True
            imp.ProcessHoldFlag = True
            imp.Commit()
        finally:
            imp.Destroy()
        ensure_copy(session, target)
        check_own(before, newpart, model, report)
        report.row('분리', '자체 솔리드만 Parasolid로 옮겼습니다. 원본 피처 이력과 속성은 보장되지 않습니다.')
        return newpart, target
    except Exception:
        if newpart is not None:
            close_copy(newpart)
        raise


def _close_failed_open(part, path, phase, report, primary):
    """A stale Part proxy must not turn a load diagnostic into 'invalid object'."""
    if part is None:
        return
    try:
        if PartBatch._key(part.FullPath) != PartBatch._key(path):
            raise RuntimeError('NX에서 반환한 파트가 임시 복사본과 다릅니다.')
        close_copy(part)
    except Exception as err:
        detail = phase + ' · 임시 PRT 정리 보류 · ' + one_line(err)
        report.row('정리 진단', detail)
        try:
            primary.nx_close_error = detail
        except Exception:
            pass


def open_once(session, path, phase, report, scan, checking_output):
    # There is intentionally no default role. Only verification of staged
    # results can reject a PRT because of remaining component placements.
    if (scan is None) != checking_output:
        raise ValueError('PRT 열기 모드와 조립 구조 조회 설정 불일치')
    part = None
    api = 'Parts.OpenBaseDisplay'
    rows = []
    try:
        part, status = session.Parts.OpenBaseDisplay(path)
        api = 'PartLoadStatus'
        try:
            rows = load_rows(status, report)
        except Exception:
            if not checking_output and part is not None:
                try:
                    first = ensure_copy(session, path)
                    scan['children'] = list_child_rows(scan['uf'], first, report)
                except Exception as err:
                    report.row('조립 구조 진단', one_line(err))
            raise
        if checking_output or part is None:
            verify_rows(rows, phase, report)
        if part is None:
            raise RuntimeError('PRT 열기 실패 · 파일 버전과 읽기 권한을 확인하세요.')
        api = 'Parts.Work.FullPath'
        work = ensure_copy(session, path)
        if not checking_output:
            # Discover unloaded direct child instances before any operation
            # that can fail, invalidate proxies or trigger deferred loading.
            api = 'ComponentAssembly / GetChildren'
            early_error = None
            try:
                early = list_child_rows(scan['uf'], work, report)
                if early:
                    scan['children'] = early
            except StopRequested:
                raise
            except Exception as err:
                early_error = err
                report.row('조립 구조 진단', '초기 조회 · ' + one_line(err))
        api = 'Part.IsFullyLoaded'
        if not work.IsFullyLoaded:
            report.row('로드', phase + ' · 이 PRT의 자체 형상을 완전히 로드합니다.')
            api = 'Part.LoadThisPartFully'
            pulse(report,'NX 정밀 형상 로드',force=True)
            more = work.LoadThisPartFully()
            loaded = load_rows(more, report)
            if checking_output:
                verify_rows(loaded, phase + ' 전체 로드', report)
            else:
                rows.extend(loaded)
            work = ensure_copy(session, path)
            if not work.IsFullyLoaded:
                raise RuntimeError('파트가 부분 로드 상태여서 자체 형상 편집을 중단했습니다.')
            if not checking_output:
                api = 'ComponentAssembly / 전체 로드 후 GetChildren'
                late = list_child_rows(scan['uf'], work, report)
                if len(late) < len(scan['children']):
                    raise RuntimeError('전체 로드 후 자식 수가 줄어 초기 목록만 처리합니다.')
                scan['children'] = late
                early_error = None
        if checking_output:
            api = '결과 검증 / GetChildren'
            if direct_components(work):
                raise RuntimeError('개별 결과 PRT 안에 어셈블리 부품이 남아 있습니다.')
        else:
            api = '입력 조립 구조 확인'
            if early_error is not None:
                raise early_error
            inspect_tree(scan, rows, phase, report)
        return work
    except Exception as exc:
        if isinstance(exc, (MissingPart,StopRequested)):
            err = exc
        elif rows and api == 'Parts.Work.FullPath':
            # An invalid returned part cannot be used to inspect children.
            # Retain NX's primary file diagnostic even when its proxy is stale.
            try:
                verify_rows(rows, phase, report)
            except RuntimeError as original:
                err = original
                report.row('추가 진단', api + ' · ' + one_line(exc))
            else:
                err = RuntimeError('%s · %s · %s' % (phase, api, one_line(exc)))
        else:
            code = _read(exc, 'ErrorCode')
            msg = '%s · %s · %s · %s' % (phase, api, os.path.basename(path), one_line(exc))
            err = MissingPart(msg) if is_missing(code, str(exc)) else RuntimeError(msg)
            report.row('로드 진단', msg)
        _close_failed_open(part, path, phase, report, err)
        if err is exc:
            raise
        raise err from exc


def _open_copy(session, path, job, report, phase, scan, checking_output):
    source_dir = os.path.dirname(job['input'])
    ref_dir = job.get('reference_dir', '')
    modes = (['검색 폴더', '기존 NX 설정', '저장 당시 경로'] if ref_dir else
             ['기존 NX 설정', '저장 당시 경로', '검색 폴더'])
    last_error = None
    for mode in modes:
        work = None
        pulse(report,phase + ' · ' + mode,force=True)
        report.row('로드 시도', phase + ' · ' + mode + ' · ' + path)
        try:
            with load_method(session, mode, source_dir, ref_dir, report):
                if checking_output:
                    work = open_once(session, path, phase, report, None, True)
                else:
                    with parent_only(session, report):
                        work = open_once(session, path, phase, report, scan, False)
        except Exception as exc:
            _close_failed_open(work, path, phase, report, exc)
            if _read(exc, 'nx_option_restore_error') or _read(exc, 'nx_close_error'):
                raise
            if isinstance(exc, OptionUnavailable):
                report.row('검색 옵션', mode + ' 설정 불가 · ' + one_line(exc))
                continue
            if isinstance(exc, MissingPart):
                last_error = exc
                report.row('검색 실패', str(exc))
                continue
            raise
        report.row('로드 완료', phase + ' · ' + mode)
        return work
    raise MissingPart(str(last_error or phase) +
                      ' · 위 파일이 들어 있는 폴더를 [참조 폴더]에 지정하세요. 전체 목록은 CSV의 로드 진단 행을 확인하세요.')


def open_input_copy(session, path, job, report, scan):
    return _open_copy(session, path, job, report, '입력 PRT 열기', scan, False)


def open_saved_result(session, path, job, report):
    return _open_copy(session, path, job, report, '결과 PRT 재열기', None, True)


def make_work_copy(source, token, temp_dir, report):
    # A sibling copy keeps NX From Directory searches relative to the original.
    # Only the private copy is ever edited or saved.
    path = os.path.join(os.path.dirname(source), token + '.prt')
    try:
        copy_exclusive(source, path)
    except FileExistsError:
        raise
    except OSError as e:
        report.row('복사 위치', '원본 폴더에 임시 복사 불가 · 임시 폴더 사용 · ' + one_line(e))
        path = os.path.join(temp_dir, token + '.prt')
        copy_exclusive(source, path)
    return path


def publish_pair(source, staged, target, report):
    if not source.lower().endswith('.prt'):
        return copy_exclusive(staged,target)
    folder=os.path.dirname(target)
    stem,ext=os.path.splitext(os.path.basename(source))
    # Publish a verified sibling. Only this transaction's new copy can be
    # removed on failure. Never replace another worker's or the user's PRT.
    owned=False
    for index in range(1,10001):
        name=stem+('' if index==1 else '_original_%02d'%index)+ext
        backup=os.path.join(folder,name)
        if os.path.normcase(os.path.abspath(backup))==os.path.normcase(os.path.abspath(target)):
            continue
        try:
            copy_exclusive(source,backup)
            owned=True
        except FileExistsError:
            if os.path.isfile(backup) and os.path.samefile(source,backup):
                break
            continue
        break
    else:
        raise FileExistsError('원본 PRT 사본을 저장할 빈 파일명 없음')
    try:
        if owned:
            with open(source,'rb') as src,open(backup,'rb') as dst:
                while True:
                    data=src.read(1024*1024)
                    if dst.read(1024*1024)!=data:
                        raise IOError('원본 PRT 사본 내용 검증 실패')
                    if not data:
                        break
        copy_exclusive(staged,target)
    except Exception:
        if owned:
            os.remove(backup)
        raise
    report.row('원본 사본' if owned else '같은 폴더의 원본',backup)


def copy_exclusive(source, target):
    # Create-new semantics: an existing PRT cannot be overwritten, even by a concurrent run.
    with open(source, 'rb') as inp:
        out = open(target, 'xb')
        try:
            with out:
                shutil.copyfileobj(inp, out)
            if os.stat(source).st_size != os.stat(target).st_size:
                raise IOError('저장된 파일 크기가 일치하지 않습니다.')
        except Exception:
            try:
                os.unlink(target)
            except OSError:
                pass
            raise


def save_staged(part, path):
    status = part.SaveAs(path)
    if status is not None:
        try:
            if status.NumberUnsavedParts or status.NumberUnsavedObjects:
                raise RuntimeError('NX가 일부 파트 또는 객체를 저장하지 못했습니다.')
        finally:
            status.Dispose()
    if not os.path.isfile(path) or os.path.getsize(path) <= 0:
        raise RuntimeError('NX 저장 파일을 확인하지 못했습니다.')


class PartBatch(object):
    """Breadth-first queue of native PRT files. No NX object survives a file change."""
    _names = {'ok': '완료', 'unchanged': '변경 없이 복사', 'partial': '일부 처리',
              'preview': '미리보기', 'empty': '솔리드 없음', 'container': '하위 부품만 처리',
              'error': '실패', 'excluded': '제외', 'duplicate': '중복', 'cycle': '순환 참조',
              'missing': '참조 미해결', 'stopped':'중지', 'pending':'미실행'}
    _skip_dir = re.compile(r'(?:.*_(?:idealized|preview)_parts(?:_[0-9]+)?|NX_[0-9]{6}_[0-9]{6}(?:_[0-9]+)?_compare|NX_Idealizer_logs|NXID_[a-z0-9_-]{6,})$', re.I)
    _scratch = re.compile(r'nxid_[0-9a-f]{12,}(?:_out)?\.prt$', re.I)

    @staticmethod
    def _key(path):
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))

    def __init__(self, job, top_report):
        self.log = top_report
        root = os.path.abspath(job['input'])
        self.home = os.path.dirname(root)
        self.multi = len(job.get('inputs',[])) > 1
        self.missing_items = []
        self.reference = job.get('reference_dir') or ''
        self.preview = job['preview']
        self.exclude = exclusion_list(job.get('exclude_text',DEFAULT_EXCLUDE))
        self.monitor = job.get('_monitor')
        self.buffer = []
        self.batch_flush = time.monotonic()
        if self.monitor is not None:
            self.monitor.batch = self
        out = os.path.abspath(job['output_dir'])
        stem = 'NX_Batch' if self.multi else os.path.splitext(os.path.basename(root))[0]
        stem += '_preview_parts' if self.preview else '_idealized_parts'
        for i in range(1, 10001):
            self.directory = os.path.join(out, stem + ('' if i == 1 else '_%02d' % i))
            try:
                os.mkdir(self.directory)
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError('새 어셈블리 결과 폴더를 만들 수 없습니다.')
        self.summary = os.path.join(self.directory, 'summary.csv')
        self.pending = collections.deque()
        self._index = None
        self._scan_problem = ''
        self._skip = {self._key(self.directory)}
        if self.reference and self._key(out) not in (self._key(self.home), self._key(self.reference)):
            self._skip.add(self._key(out))
        self._serial = 1
        self._parts = {self._key(root): dict(num=1, parent='', depth=0, source=root,
                                            child={}, path=root, notes=[])}
        self._links = collections.defaultdict(set)
        self._counts = collections.Counter()
        self._finished = set()
        self._first_problem = ''
        self._outputs = self._holes = self._blends = self._texts = 0
        with io.open(self.summary, 'x', encoding='utf-8-sig', newline='') as stream:
            csv.writer(stream).writerow(['번호', '상위 번호', '깊이', '상위 원본', '표시 이름',
                '인스턴스', '참조 파일', '억제 상태', '원본 경로', '상태', '최초 번호',
                '홀 수', '블렌드 수', '음각 수', '출력 PRT', '상세 CSV', '상세'])
        self.log.row('부품 목록', self.summary)

    def add_roots(self, sources):
        # Explicit inputs are processed once each, even if also referenced
        # by a different input assembly. Apply exclusions before opening.
        for src in sources:
            self._serial += 1
            key = self._key(src)
            item = dict(num=self._serial,parent='',depth=0,source=src,child={},path=src,notes=[])
            if key in self._parts:
                self._write(item,'duplicate','입력 목록 중복',first=self._parts[key]['num'])
            else:
                self._parts[key] = item
                self.pending.append(src)

    def flush(self):
        if self.buffer:
            with io.open(self.summary,'a',encoding='utf-8',newline='') as stream:
                csv.writer(stream).writerows(self.buffer)
            self.buffer = []
        self.batch_flush = time.monotonic()

    def _write(self, item, state, msg, output='', report='', holes='', blends='', first='', texts=''):
        c = item['child']
        if not item['parent'] and not report:
            report = self.log.path
        notes = item['notes'] + ([str(msg)] if msg else [])
        row = [item['num'], item['parent'], item['depth'], item['source'] if item['parent'] else '',
               c.get('display') or '', c.get('instance') or '', c.get('file') or '',
               ('억제' if c.get('suppressed') else '일반') if item['parent'] else '',
               item['path'], self._names[state], first, holes, blends, texts,
               output, report, ' · '.join(notes)]
        # Append a terminal row per occurrence. An interrupted run retains completed work.
        self.buffer.append([safe_cell(value) for value in row])
        if (not self.monitor or len(self.buffer)>=128 or time.monotonic()-self.batch_flush>.5
                or state not in ('excluded','duplicate','cycle','pending','missing')):
            self.flush()
        self._counts[state] += 1
        if state == 'missing':
            problem = review_item(c.get('file') or c.get('display') or '?')
            problem.update(status='missing', message=row[-1], source='', report=self.summary)
            self.missing_items.append(problem)
        if state in ('error','missing') and not self._first_problem:
            label = os.path.basename(item['path'] or c.get('file') or c.get('display') or '?')
            self._first_problem = '%s · %s' % (label, one_line(msg)[:300])
        self.log.row(self._names[state], '#%d %s · %s' % (item['num'],
                     item['path'] or c.get('file') or c.get('display') or c.get('instance') or '?',
                     row[-1]))

    def _find_index(self):
        # Only the explicitly supplied reference folder is eligible for tree search.
        self._index = collections.defaultdict(dict)
        def problem(exc):
            self._scan_problem = one_line(exc)
        def direct(path):
            # Do not descend through Windows junctions or linked directories.
            try:
                if os.name == 'nt':
                    return not (os.lstat(path).st_file_attributes & 0x0400)
                return not os.path.islink(path)
            except OSError as exc:
                problem(exc)
                return False
        folders = 0
        for base, dirs, files in os.walk(self.reference, topdown=True, onerror=problem,
                                         followlinks=False):
            folders += 1
            pulse(self.log,'참조 폴더 검색',folders,unit='개')
            dirs[:] = sorted(d for d in dirs if not self._skip_dir.match(d)
                             and direct(os.path.join(base, d))
                             and self._key(os.path.join(base, d)) not in self._skip)
            for j,name in enumerate(files):
                if not j%128:
                    pulse(self.log,'참조 폴더 검색',folders,unit='개')
                if name.lower().endswith('.prt') and not self._scratch.match(name):
                    path = os.path.join(base, name)
                    if direct(path) and os.path.isfile(path):
                        self._index[name.casefold()][self._key(path)] = path

    def _resolve(self, source, value, trusted):
        name = os.path.basename(value)
        if name in ('', '.', '..') or '\x00' in value:
            return '', '유효한 부품 파일명 없음'
        if not name.lower().endswith('.prt'):
            name += '.prt'
            value += '.prt'
        if self._scratch.match(name):
            return '', '작업 중 만든 임시 PRT는 참조할 수 없습니다.'
        parent = os.path.dirname(source)
        paths = []
        if trusted:
            paths.append(os.path.join(parent, value))
        for folder in (parent, self.reference, '' if self.multi else self.home):
            if folder:
                paths.append(os.path.join(folder, name))
        checked = set()
        for path in paths:
            path = os.path.abspath(path)
            if path in checked:
                continue
            checked.add(path)
            if not os.path.isfile(path):
                continue
            key = self._key(path)
            if key.startswith(self._key(self.directory) + os.sep):
                return '', '이번 실행에서 만든 출력 PRT는 입력할 수 없습니다.'
            return path, ''
        if trusted and self.reference:
            if self._index is None:
                self._find_index()
            found = list(self._index.get(name.casefold(), {}).values())
            if len(found) > 1:
                return '', '동명 파일 %d개로 선택 보류 · %s' % (len(found), ' / '.join(found[:3]))
            if self._scan_problem:
                return '', '참조 폴더 검색 불완전 · ' + self._scan_problem
            if found and os.path.isfile(found[0]):
                return found[0], '참조 폴더 하위에서 파일명 일치'
        return '', '정확히 일치하는 PRT를 찾지 못함 · ' + name

    def _cycle(self, parent, key):
        todo, visited = [key], set()
        while todo:
            node = todo.pop()
            if node == parent:
                return True
            if node not in visited:
                visited.add(node)
                todo.extend(self._links.get(node, ()))
        return False

    def add_children(self, source, children):
        parent = self._key(source)
        owner = self._parts[parent]
        for n,child in enumerate(children):
            pulse(self.log,'하위 경로 확인',n,len(children))
            self._serial += 1
            info = dict(num=self._serial, parent=owner['num'], depth=owner['depth'] + 1,
                        source=source, child=child, path='', notes=[])
            if child.get('suppressed'):
                info['notes'].append('억제된 부품도 처리 대상에 포함')
            if child.get('error'):
                info['notes'].append(one_line(child['error']))
            raw = str(child.get('file') or '').strip()
            value = (raw or str(child.get('display') or '').strip()).replace('\\', os.sep)
            name = os.path.basename(value).casefold()
            token = excluded_name(name,self.exclude)
            if token:
                self._write(info, 'excluded', '파일명 제외어 일치 · ' + token)
                continue
            try:
                resolved, detail = self._resolve(source, value, bool(raw))
                key = self._key(resolved) if resolved else ''
            except (OSError, ValueError, RuntimeError) as exc:
                resolved, detail, key = '', one_line(exc), ''
            if not key:
                self._write(info, 'missing', detail)
                continue
            info['path'] = resolved
            if not raw:
                info['notes'].append('표시 이름과 파일명 일치')
            if detail:
                info['notes'].append(detail)
            if key in self._parts:
                state = 'cycle' if self._cycle(parent, key) else 'duplicate'
                self._links[parent].add(key)
                self._write(info, state, '동일한 원본은 한 번만 처리', first=self._parts[key]['num'])
                continue
            self._links[parent].add(key)
            self._parts[key] = info
            self.pending.append(resolved)

    def finish_part(self, source, status, message, output='', report='', holes=0, blends=0, texts=0):
        key = self._key(source)
        if key in self._finished:
            raise RuntimeError('이미 기록된 부품 · ' + source)
        if status not in ('ok', 'unchanged', 'partial', 'preview', 'error', 'container', 'empty','stopped','pending','excluded'):
            status, message = 'error', '알 수 없는 처리 결과 · ' + str(status)
        self._write(self._parts[key], status, message, output, report, holes, blends, texts=texts)
        self._finished.add(key)
        self._holes += holes
        self._blends += blends
        self._texts += texts
        if output and not self.preview:
            self._outputs += 1

    def result(self):
        self.flush()
        c = self._counts
        errors = c['error'] + c['missing'] + len(self._parts) - len(self._finished)
        done = c['preview'] if self.preview else self._outputs
        if c['stopped'] or c['pending']:
            status = 'stopped'
        elif errors:
            status = 'partial' if done else 'error'
        elif c['partial']:
            status = 'partial'
        elif self.preview:
            status = 'preview'
        elif c['ok']:
            status = 'ok'
        else:
            status = 'unchanged'
        lead = ('미리보기 %d개' if self.preview else 'PRT 저장 %d개') % done
        msg = '%s · 홀 %d개 · 블렌드 %d개 · 음각 %d개' % (lead, self._holes, self._blends, self._texts)
        if status=='stopped':
            msg = '중지 · ' + msg + ' · 미실행 %d개' % c['pending']
            if c['stopped']:
                msg += ' · 진행 중이던 부품은 저장하지 않았습니다.'
        elif not done and not errors and not c['partial']:
            msg = '처리할 솔리드 부품 없음 · ' + lead
        for text, n in (('변경 없이 복사', c['unchanged']), ('제외', c['excluded']),
                        ('중복', c['duplicate']), ('순환', c['cycle']),
                        ('일부 처리', c['partial']), ('오류·미해결', errors)):
            if n:
                msg += ' · %s %d개' % (text, n)
        if self._first_problem:
            msg += '\n첫 오류 · ' + self._first_problem
        return dict(status=status, message=msg, output='' if self.preview else self.directory,
                    report=self.summary)




def save_node(session, part, path, report, temp_path, owned):
    ensure_copy(session, path)
    if direct_components(part):
        raise RuntimeError('결과 PRT에 하위 부품이 남아서 저장을 중단했습니다.')
    if os.path.lexists(temp_path):
        raise FileExistsError('임시 출력 파일명 충돌 · 다시 실행하세요.')
    report.row('저장 시도', '결과 PRT 임시 저장')
    owned.append(temp_path)
    save_staged(part, temp_path)


def check_saved(session, job, report, model, reference, temp_path, uf):
    part = open_saved_result(session, temp_path, job, report)
    try:
        # Verification needs counts and volume, not a full second candidate scan.
        pulse(report,'저장된 PRT 검사',force=True)
        bodies, sheets, faces = [], 0, 0
        for body in local_bodies(part):
            pulse(report,'저장된 PRT 검사',len(bodies),len(reference.bodies),'개')
            if body.IsSolidBody:
                bodies.append(body)
                faces += len(body.GetFaces())
            else:
                sheets += 1
        if len(reference.rows)!=faces or len(reference.bodies)!=len(bodies) or reference.sheet_count!=sheets:
            raise RuntimeError('저장 후 다시 연 PRT의 바디 또는 면 개수가 달라졌습니다.')
        volume = query_mass_volume(model,bodies) if reference.volume is not None else None
        if reference.volume is not None and (volume is None or not math.isclose(
                volume, reference.volume,rel_tol=1.e-6,abs_tol=1.e-5)):
            raise RuntimeError('저장 후 솔리드 체적을 검증하지 못했습니다.')
        report.row('재열기 확인','솔리드 %d개, 면 %d개, 체적 %s' %
                   (len(bodies),faces,'%.5f mm³'%volume if volume is not None else '미측정'))
        capture_review(part, uf, report, 'after')
    finally:
        close_copy(part)
    # Commit boundary. Once this copy starts, finish publishing and record
    # this part before stopping the queue. Never leave a half-written PRT.
    pulse(report,'검증 완료 · 결과 PRT 저장',force=True)
    publish_pair(job['input'],temp_path,report.target,report)
    report.row('PRT', report.target)


def queue_children(job, report, state, children):
    if state['batch'] is None:
        batch = state['batch'] = PartBatch(job, report)
        report.target = os.path.join(batch.directory, os.path.basename(report.target))
        report.row('제외할 이름', job['exclude_text'] or '(없음)')
    try:
        state['batch'].add_children(job['input'], children)
    finally:
        state['batch'].flush()


# Native CAE path. Open the exact source as the master, never the temporary
# copy used by the standalone export mode. Only the staged Idealized Part is
# editable. All master operations are inquiries, never Save/SaveAs/Remove.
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


def _promote_recheck(session, uf, model, master, solids, job, staged, report, snap, children):
    ip = None
    try:
        pulse(report,'Idealized Part 재열기 · 원본 연결 검사',force=True)
        # The original master remains open at its exact path. Keep its first
        # level component; checking it as a standalone part would reject it.
        with parent_only(session,report):
            ip,load_status=session.Parts.OpenBaseDisplay(staged)
        rows=load_rows(load_status,report)
        if ip is None:
            raise RuntimeError('저장된 Idealized Part를 다시 열 수 없습니다.')
        if not ip.IsFullyLoaded:
            rows.extend(load_rows(ip.LoadThisPartFully(),report))
        if rows:
            scan=dict(children=children,blocked='')
            inspect_tree(scan,rows,'Idealized Part 재열기',report)
            if scan['blocked']:
                raise RuntimeError(scan['blocked'])
        if not ip.IsFullyLoaded:
            raise RuntimeError('저장된 Idealized Part가 부분 로드 상태입니다.')
        _verify_master(session,uf.Sf,ip,master,job['input'],staged,report)
        bodies=_check_promotions(uf,model,ip,solids,report)
        pulse(report,'저장된 PRT 검사',force=True)
        face_count=sum(len(b.GetFaces()) for b in bodies)
        if len(bodies)!=len(snap.bodies) or face_count!=len(snap.rows):
            raise RuntimeError('재열기 후 승격된 바디 수 또는 면 수 불일치')
        if snap.volume is not None:
            v=query_mass_volume(model,bodies)
            if v is None or not math.isclose(v,snap.volume,rel_tol=1.e-6,abs_tol=1.e-5):
                raise RuntimeError('재열기 후 승격된 솔리드 체적 불일치')
        report.row('재열기 확인','Master / Promote · 솔리드 %d개 · %d면' % (len(bodies),face_count))
        capture_review(ip,uf,report,'after')
    finally:
        if ip is not None and _read(ip,'FullPath') and _native_path(ip.FullPath)==_native_path(staged):
            close_copy(ip)


def process_promoted_node(job,report,state,session,uf,model):
    source = job['input']
    scan = dict(uf=uf, children=[], blocked='')
    master = ip = fem = None
    phase='원본 PRT 열기'
    token='nxid_'+uuid.uuid4().hex
    fem_path=os.path.join(os.path.dirname(report.target),token+'.fem')
    staged=os.path.join(os.path.dirname(report.target),token+'_out.prt')
    if any(os.path.lexists(p) for p in (staged,fem_path)):
        raise FileExistsError('이미 있는 임시 경로입니다.')
    existing=_by_path(session,source)
    protected={doc.Tag for doc in _open_documents(session)}
    predisplay=_read(session.Parts,'BaseDisplay')
    initial=os.stat(source)
    report.row('처리 방식','원본 PRT → New Idealized Part → Promote → 단순화')
    try:
        try:
            pulse(report,phase,force=True)
            if existing is not None:
                if _read(existing,'IsModified',False):
                    raise RuntimeError('이미 열려 있고 저장되지 않은 원본입니다. 저장된 파일로 다시 실행하세요.')
                master=_show_part(session,existing,report)
                scan['children']=list_child_rows(uf,master,report)
                if not master.IsFullyLoaded:
                    raise RuntimeError('기존에 열어 둔 Master가 부분 로드 상태입니다.')
            else:
                master=_open_copy(session,source,job,report,phase,scan,False)
        finally:
            if scan['children'] and not stopped(report):
                queue_children(job,report,state,scan['children'])
        if scan['blocked']:
            raise RuntimeError(scan['blocked'])
        solids=[b for b in local_bodies(master) if b.IsSolidBody]
        if not solids:
            kind='container' if scan['children'] else 'empty'
            msg='자체 솔리드 없음 · 직속 자식 %d개'%len(scan['children'])
            report.row('결과',msg)
            return kind,msg,'',0,0
        phase='New Idealized Part 준비'
        sf=_read(uf,'Sf')
        if not all(callable(_read(sf,k)) for k in ('IsIdealizedPart','IdealizedPartAskMasterPart')):
            raise RuntimeError('NX Open UF.Sf에서 Idealized Part 원본 검증 API를 찾지 못했습니다.')
        if sf.IsIdealizedPart(master.Tag):
            raise RuntimeError('이미 Idealized Part입니다. 원본 설계 PRT를 입력하세요.')
        capture_review(master,uf,report,'before')
        book=state.get('book')
        if book is not None:
            book.draft(report.item)
        phase='New Idealized Part · 임시 FEM 생성'
        pulse(report,phase,force=True)
        report.row('Master Part',source)
        fem,ip=_idealized_document(session,sf,master,solids,fem_path,staged,report)
        phase='New Idealized Part · Master 확인'
        pulse(report,phase,force=True)
        ip=_show_part(session,ip,report)
        close_copy(fem)
        fem=None
        component=_verify_master(session,sf,ip,master,source,staged,report)
        phase='Promote'
        pulse(report,phase,force=True)
        _promote_local(session,uf,model,ip,component,solids,report)
        pulse(report,'Promote 완료 · 편집 준비',force=True)
        ensure_copy(session,staged)
        phase='Promote 바디 단순화'
        runner=Runner(session,ip,model,job,report)
        if book is not None:
            book.draft(report.item,runner.start.candidates)
        status,msg=runner.process(False)
        if status=='error':
            return status,msg,'',0,0
        if status=='unchanged':
            status,msg='ok','제거 대상 없음 · 승격한 Idealized Part 저장'
        phase='Idealized Part 저장'
        pulse(report,phase,force=True)
        _verify_master(session,sf,ip,master,source,staged,report)
        _check_promotions(uf,model,ip,solids,report)
        _save_native(ip,staged)
        close_copy(ip)
        ip=None
        phase='Idealized Part 재열기 및 Promote 검증'
        _promote_recheck(session,uf,model,master,solids,job,staged,report,runner.now,scan['children'])
        phase='검증 완료 · 결과 PRT 저장'
        pulse(report,phase,force=True)
        now=os.stat(source)
        if (now.st_size,now.st_mtime_ns)!=(initial.st_size,initial.st_mtime_ns):
            raise RuntimeError('처리 중 Master PRT의 크기 또는 수정 시간이 변경되어 저장하지 않았습니다.')
        publish_pair(source,staged,report.target,report)
        report.row('PRT',report.target)
        report.row('결과',msg)
        return status,msg,report.target,runner.count['HOLE'],runner.count['BLEND']
    except StopRequested:
        raise
    except Exception as exc:
        raise RuntimeError(phase+' · '+one_line(exc)) from exc
    finally:
        # If creation failed after allocating a part, locate it only by our
        # private file name. Never close a document that predated this job.
        for filename in (fem_path,staged,source):
            doc=_by_path(session,filename)
            if doc is not None and doc.Tag not in protected:
                try:
                    close_copy(doc)
                except Exception as exc:
                    report.row('정리 진단','문서 닫기 실패 · '+one_line(exc))
        if predisplay is not None and _read(predisplay,'Tag') in protected:
            try:
                _show_part(session,predisplay,report)
            except Exception as exc:
                report.row('정리 진단','이전 표시 파트 복구 실패 · '+one_line(exc))
        for filename in (fem_path,staged):
            try:
                if _by_path(session,filename) is None:
                    os.remove(filename)
            except FileNotFoundError:
                pass
            except OSError as exc:
                report.row('정리 진단','임시 파일 정리 실패 · '+one_line(exc))



def process_node(job, report, state, session, uf, model):
    if job.get('promote',True) and not job['preview'] and job['input'].lower().endswith('.prt'):
        return process_promoted_node(job,report,state,session,uf,model)
    if job.get('promote',True) and not job['preview']:
        report.row('처리 방식','STEP 직접 가져오기 · 연결할 원본 PRT 없음')

    # Only the runner process is shared. Each unique source gets an independent
    # work copy. No original path ever goes to Save, SaveAs or RemoveComponent.
    folder = tempfile.mkdtemp(prefix='NXID_')
    token = 'nxid_' + uuid.uuid4().hex[:16]
    path = os.path.join(folder, token + '.prt')
    owned = []
    part = parent_copy = None
    try:
        pulse(report,'입력 파일 복사',force=True)
        report.row('버전', 'NX ASSY Idealizer v3.7 · NX_Assy_37.py · Python ' + sys.version.split()[0])
        src = job['input']
        scan = dict(uf=uf, children=[], blocked='')
        if src.lower().endswith('.prt'):
            path = make_work_copy(src, token, folder, report)
            owned.append(path)
            try:
                part = open_input_copy(session, path, job, report, scan)
            finally:
                # The parent may still fail full loading. Preserve any trustworthy
                # direct references already read from its occurrence list.
                if scan['children'] and not stopped(report):
                    queue_children(job, report, state, scan['children'])
        else:
            protocol = schema_of(src)
            step = os.path.join(folder, token + '_source.stp')
            shutil.copyfile(src, step)
            pulse(report,'STEP 솔리드 가져오기',force=True)
            report.row('STEP', 'AP' + protocol + ' · 솔리드를 한 파트로 가져옴')
            part = session.Parts.NewDisplay(path, NXOpen.Part.Units.Millimeters)
            ensure_copy(session, path)
            try:
                load_step(session, step, protocol)
            except Exception as err:
                raise RuntimeError('STEP 가져오기 실패 · NX에서 먼저 PRT로 저장해 실행하세요. ' + one_line(err))
            if direct_components(part):
                raise RuntimeError('STEP은 단일 파트로 가져와야 합니다. 조립품 탐색에는 원본 PRT를 사용하세요.')
        part = ensure_copy(session, path)
        pulse(report,'자체 솔리드 확인',force=True)
        children = scan['children']
        batch = state['batch']
        if scan['blocked']:
            raise RuntimeError('자체 PRT의 참조를 확인할 수 없어 해당 부품을 건너뜁니다. ' + scan['blocked'])
        if batch is not None and not any(b.IsSolidBody for b in local_bodies(part)):
            kind = 'container' if children else 'empty'
            msg = '자체 솔리드 없음 · 직속 자식 %d개' % len(children)
            report.row('결과', msg)
            return kind, msg, '', 0, 0
        fallback = False
        if children and not job['preview']:
            pulse(report,'분리 전 솔리드 확인',force=True)
            before = owning_signature(part, model, report)
            try:
                detach_on_copy(session, part, path, model, before, report)
            except StopRequested:
                raise
            except Exception as exc:
                pulse(report,'자체 솔리드 분리 재시도',force=True)
                report.row('분리 재시도', one_line(exc))
                parent_copy = part
                part = None
                ensure_copy(session, path)
                part, path = transfer_local_solids(session, uf, model, parent_copy,
                                                   folder, before, report)
                fallback = True
            ensure_copy(session, path)
        # In edit mode the user can orbit the original during the expensive
        # initial face scan. Preview still computes the list before taking a mesh.
        live = state.get('book') if not job['preview'] else None
        if not job['preview']:
            capture_review(part, uf, report, 'before')
            if live is not None:
                pulse(report,'원본 표시 준비',force=True)
                live.draft(report.item)
        runner = Runner(session, part, model, job, report)
        if live is not None:
            pulse(report,'원본 및 후보 표시',force=True)
            live.draft(report.item,runner.start.candidates)
        status, msg = runner.process(job['preview'])
        if job['preview']:
            report.file.flush()
            capture_review(part, uf, report, 'before')
        pulse(report,'부품 결과 정리',force=True)
        output = ''
        if not job['preview'] and batch is not None and status == 'unchanged':
            if children:
                status, msg = 'ok', '하위 배치 분리 · 자체 솔리드에 제거할 홀·블렌드·음각 없음'
            else:
                msg = '제거할 홀·블렌드·음각 없음 · 원래 형상을 별도 PRT로 저장'
        if not job['preview'] and (status in ('ok', 'partial') or
                                   (batch is not None and status == 'unchanged')):
            if fallback:
                status, msg = 'partial', msg + ' · Parasolid 경유, 속성과 이력 확인 필요'
            staged = os.path.join(os.path.dirname(report.target), token + '_out.prt')
            pulse(report,'임시 PRT 저장',force=True)
            save_node(session, part, path, report, staged, owned)
            close_copy(part)
            part = None
            pulse(report,'결과 검증 준비',force=True)
            check_saved(session, job, report, model, runner.now, staged, uf)
            output = report.target
        report.row('결과', msg)
        return status, msg, output, runner.count['HOLE'], runner.count['BLEND']
    finally:
        for doc in (part, parent_copy):
            if doc is not None:
                try:
                    close_copy(doc)
                except Exception as exc:
                    report.row('참고', '임시 파트 닫기 실패 · ' + one_line(exc))
        for filename in owned:
            try:
                os.remove(filename)
            except FileNotFoundError:
                pass
            except OSError as e:
                report.row('참고', '임시 PRT 정리 실패 · ' + filename + ' · ' + one_line(e))
        shutil.rmtree(folder, ignore_errors=True)


# NX review meshes. Only the selected local solids are sent to the STL writer.
import struct

_MESH_LIMIT = 150000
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




def capture_mesh(part, uf, report):
    """Read solid triangles in mm. Log any uncertainty about absolute coordinates."""
    try:
        bodies = [b for b in local_bodies(part) if b.IsSolidBody]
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


# Independent NX sessions, one main-thread NX API caller per process.
# Only the coordinator's Python I/O thread owns the batch graph and live index.
# No NX objects, Python pickles, queues or inherited pipe handles cross processes.
_POOL_START_SECONDS = 90.
_POOL_IDLE_SECONDS = 900.


def _pool_write(path, payload):
    _review_publish(path, json.dumps(payload, ensure_ascii=False, allow_nan=False,
                                    separators=(',', ':')).encode('utf-8'))


def _pool_read(path):
    for attempt in range(4):
        try:
            with open(path, 'rb') as stream:
                return json.loads(stream.read().decode('utf-8'))
        except FileNotFoundError:
            return None
        except PermissionError:
            # A newly published Windows file can briefly be locked for scanning.
            if attempt==3:
                raise
            time.sleep(.03)


def _pool_api():
    session = NXOpen.Session.GetSession()
    uf = NXOpen.UF.UFSession.GetUFSession()
    model = getattr(uf, 'Modeling', None)
    return session, uf, model if model is not None else uf.Modl


class _PoolMonitor(RunMonitor):
    """Forward the step, preserving its numeric counters for the common UI."""
    def __init__(self, task):
        RunMonitor.__init__(self,task['wire'],[task['source']])
        self.stop_path = task['stop']
        self.alive = os.path.join(os.path.dirname(self.path),'heartbeat')

    def requested(self,force=False):
        poll = force or time.monotonic()-self.last_poll >= .15
        if not RunMonitor.requested(self,force) and poll:
            self.stopping = not os.path.isfile(self.alive)
        return self.stopping

    def update(self, stage, done=None, total=0, unit='개', force=False, check=True):
        if check and self.requested(force):
            raise StopRequested('사용자 중지 요청 · '+stage)
        now = time.monotonic()
        if not force and now-self.last_write < .35:
            return
        self.seq += 1
        self.last_write = now
        self.last_stage = stage
        try:
            _pool_write(self.path,[self.seq,stage,done,total,unit])
        except OSError:
            pass  # Progress is advisory. Do not cancel a valid CAD edit.


class _PoolChildren(object):
    """Only the dispatcher resolves paths and enqueues newly discovered parts."""
    def __init__(self,wire):
        self.wire = wire

    def add_children(self,source,children):
        _pool_write(self.wire+'.children',children)

    def flush(self):
        pass


class _PoolBook(ReviewBook):
    """Each part owns just one preallocated set of immutable mesh file names."""
    def __init__(self,task,detail):
        self.folder = task['folder']
        self.number = task['number']
        self.log = detail
        self.original_ready = False
        self.mesh_problems = self.drafts = 0
        self.wire = task['wire']
        self.final = self.notice = ''
        self.problem = '' if self.folder else '비교 자료 저장 불가'

    def _append(self,raw):
        if raw.split(b'\t',2)[1]==b'working':
            self.drafts += 1
            _review_publish(self.wire+'.draft%d'%self.drafts,raw)
        else:
            self.final = raw.decode('utf-8')


def _pool_work(task,api):
    """Called by the first process or an NX child, always on its journal thread."""
    source = task['source']
    detail = writer = None
    current = dict(task['settings'],input=source,inputs=[source],workers=1,
                   output_dir=task['out'],_monitor=_PoolMonitor(task))
    status,msg,output,holes,blends = 'error','','',0,0
    try:
        detail = Report(current)
        detail.row('병렬 작업','NX #%d · PID %d' % (task['slot'],os.getpid()))
        writer = _PoolBook(task,detail)
        state = dict(batch=_PoolChildren(task['wire']),book=writer)
        pulse(detail,'부품 처리 시작',force=True)
        status,msg,output,holes,blends = process_node(current,detail,state,*api)
    except StopRequested as exc:
        status,msg = 'stopped',one_line(exc)+' · 이 부품은 저장하지 않음'
        if detail:
            detail.row('중지',msg)
    except Exception as exc:
        status,msg = 'error',failure_message(exc)
        if detail:
            detail.row('오류',msg)
            detail.row('오류 위치',traceback.format_exc())
    finally:
        if detail:
            detail.file.close()
    item = detail.item if detail else review_item(source)
    if status in ('stopped','error'):
        item['after'] = None
        for c in item['changes']:
            c['result'] = 'failed' if status=='error' else 'cancelled'
    if (output and item['before'] and isinstance(item['after'],dict)
            and any(c['result']=='applied' for c in item['changes'])
            and item['before']['data']==item['after']['data']):
        item['mesh_error'] = '변경 기록과 달리 두 표시용 형상이 같습니다. NX에서 결과를 확인하세요.'
    if status=='unchanged' and not output and item['before']:
        item['after'] = 'same'
    texts = sum(1 for c in item['changes'] if c['kind']=='TEXT' and c['result'] in ('applied','preview'))
    result = dict(status=status,message=msg,output=output,report=detail.path if detail else '',
                  holes=holes,blends=blends,engravings=texts)
    item.update(result)
    if writer:
        writer.add(item)
        result.update(row=writer.final,warning=writer.problem,mesh=writer.mesh_problems)
    return result


def _pool_loop(request,api,finished=None):
    root,slot = request['pool_dir'], request['pool_slot']
    prefix = os.path.join(root,str(slot))
    stamp = os.path.join(root,'heartbeat')
    if not os.path.isfile(stamp):
        return
    _pool_write(prefix+'.ready',os.getpid())
    seq = 1
    last = time.monotonic()
    while not (finished and finished.is_set()) and os.path.isfile(stamp):
        wire = prefix+'_'+str(seq)
        task = _pool_read(wire+'.job')
        if task is None:
            if slot!=1 and time.monotonic()-last>30.:
                # Do not keep an idle NX license forever if the parent vanished.
                try:
                    age = time.time()-os.path.getmtime(stamp)
                except FileNotFoundError:
                    return
                if age>_POOL_IDLE_SECONDS:
                    return
                last = time.monotonic()
            time.sleep(.045)
            continue
        if task['wire']!=wire or task['slot']!=slot:
            raise RuntimeError('병렬 작업 식별자 불일치')
        try:
            result = _pool_work(task,api)
        except Exception as exc:
            result = dict(status='error',message=failure_message(exc))
            traceback.print_exc()
        _pool_write(wire+'.done',result)
        seq += 1
        last = time.monotonic()


def pool_remote(request):
    # Called before load_job/Report creation. No recursive NX launch.
    _pool_loop(request,_pool_api())


class _PoolSlot(object):
    def __init__(self,root,number):
        self.slot = number
        self.prefix = os.path.join(root,str(number))
        self.proc = None
        self.seq = 0
        self.ready = self.dead = False
        self.birth = time.monotonic()
        self.task = None
        self.log = ''


class _PoolDispatch(object):
    def __init__(self,job,report,batch,book,root):
        import threading
        self.job,self.log,self.batch,self.book = job,report,batch,book
        self.mon = job['_monitor']
        self.mon.batch = batch
        self.root = root
        self.maximum = max(1,min(8,int(job['workers'])))
        self.slots = [_PoolSlot(root,1)]
        self.settings = {k:v for k,v in job.items()
                         if not k.startswith('_') and k not in ('input','inputs','runner','journal','workers')}
        self.local_exited = threading.Event()
        self.finished = threading.Event()
        self.result = None
        self.error = None
        self.delay = -1.e8
        self.last = None
        self.peak = 0
        self.heartbeat = os.path.join(root,'heartbeat')
        with open(self.heartbeat,'xb'):
            pass

    def _start(self,slot):
        import subprocess
        path = slot.prefix+'.json'
        _pool_write(path,dict(pool_role='worker',pool_dir=self.root,pool_slot=slot.slot))
        env = os.environ.copy()
        env['NX_IDEALIZE_JOB'] = path
        runner,journal = self.job['runner'],self.job['journal']
        slot.log = os.path.join(os.path.dirname(self.mon.path),
                                'pool_'+os.path.basename(self.root)+'_%02d.log'%slot.slot)
        with open(slot.log,'xb') as stream:
            slot.proc = subprocess.Popen([runner,journal],cwd=os.path.dirname(runner) or None,
                            stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
                            env=env,creationflags=(0x08000000 if os.name=='nt' else 0))
        self.log.row('병렬 실행','NX #%d · PID %d · %s' % (slot.slot,slot.proc.pid,slot.log))

    def _publish(self,raw):
        if not self.book.problem:
            try:
                self.book._append(raw)
            except Exception as exc:
                self.book._fail(exc)

    def _assign(self,slot,src):
        slot.seq += 1
        wire = slot.prefix+'_'+str(slot.seq)
        number = self.book.number
        # Reserve IDs in dispatch order. Later rows can finish in any order.
        item = review_item(src)
        item.update(status='working',message='NX #%d · 부품 처리 준비 중'%slot.slot)
        self.book.add(item)
        self.book.number = number+1
        slot.task = dict(source=src,wire=wire,slot=slot.slot,settings=self.settings,
                         number=number,stop=self.mon.stop_path,out=self.batch.directory,
                         folder='' if self.book.problem else self.book.folder)
        slot.children = False
        slot.draft = 1
        slot.update_id = 0
        _pool_write(wire+'.job',slot.task)
        self.last = (slot,'부품 처리 시작',None,0,'개')

    def _record(self,slot,result):
        task = slot.task
        status = result['status']
        self.batch.finish_part(task['source'],status,result['message'],result.get('output',''),
                               result.get('report',''),result.get('holes',0),result.get('blends',0),
                               result.get('engravings',0))
        if result.get('row'):
            self._publish(result['row'].encode('utf-8'))
            self.book.mesh_problems += result.get('mesh',0)
        elif not self.book.problem:
            # A dead process cannot supply a terminal row. Close its own slot.
            row = review_item(task['source'])
            row.update(status=status,message=result['message'],mesh_error=result.get('warning',''))
            n = self.book.number
            self.book.number = task['number']
            self.book.add(row)
            self.book.number = n
        slot.task = None
        self.last = (slot,'부품 처리 완료 · '+self.batch._names.get(status,status),None,0,'개')
        # All terminal events have been consumed. Bound the scratch footprint
        # even on jobs with many thousand files and deeply nested references.
        for ext in ('.children','.draft1','.draft2','.done','.job','.progress.json'):
            try:
                os.unlink(task['wire']+ext)
            except OSError:
                pass

    def _receive(self,slot,dead):
        task = slot.task
        wire = task['wire']
        # The terminal message is published after all children and drafts.
        done = _pool_read(wire+'.done')
        if not slot.children:
            rows = _pool_read(wire+'.children')
            if rows is not None:
                slot.children = True
                if not self.mon.requested(True):
                    try:
                        self.batch.add_children(task['source'],rows)
                    except StopRequested:
                        self.mon.stopping = True
                    self.batch.flush()
        while True:
            try:
                with open(wire+'.draft%d'%slot.draft,'rb') as f:
                    raw = f.read()
            except FileNotFoundError:
                break
            self._publish(raw)
            slot.draft += 1
        if done is not None:
            self._record(slot,done)
        elif dead:
            status = 'stopped' if self.mon.requested(True) else 'error'
            self._record(slot,dict(status=status,message='NX #%d 종료 · 재실행 전 출력 파일과 로그 확인 · %s' %
                                   (slot.slot,slot.log)))
        else:
            try:
                p = _pool_read(wire+'.progress.json')
            except OSError:
                p = None
            if p and p[0]!=slot.update_id:
                slot.update_id = p[0]
                self.last = (slot,p[1],p[2],p[3],p[4])

    def _check(self,slot):
        if slot.dead:
            return
        dead = (self.local_exited.is_set() if slot.slot==1 else
                slot.proc is None or slot.proc.poll() is not None)
        if not dead and not slot.ready:
            if os.path.isfile(slot.prefix+'.ready'):
                slot.ready = True
                self.log.row('병렬 준비','NX #%d 준비 완료'%slot.slot)
            elif slot.slot!=1 and time.monotonic()-slot.birth>_POOL_START_SECONDS:
                dead = True
        if slot.task:
            self._receive(slot,dead)
        if dead:
            slot.dead = True
            self.log.row('병렬 경고','NX #%d %s · 남은 세션에서 계속 · %s' %
                         (slot.slot,'종료' if slot.ready else '시작 실패 또는 준비 지연',slot.log))

    def _pending(self):
        while self.batch.pending:
            src = self.batch.pending[0]
            skip = excluded_name(src,self.batch.exclude)
            if not skip and not self.mon.stopping:
                break
            self.batch.pending.popleft()
            state = 'excluded' if skip else 'pending'
            why = '파일명 제외어 일치 · '+skip if skip else '중지 시점에 대기 중이던 부품'
            self.batch.finish_part(src,state,why)
            item = review_item(src)
            item.update(status=state,message=why,report=self.batch.summary)
            self.book.add(item)

    def _step(self):
        if time.monotonic()-self.delay>=2:
            self.delay = time.monotonic()
            os.utime(self.heartbeat,None)
        for s in self.slots:
            self._check(s)
        self.mon.requested(True)
        self._pending()
        active = sum(bool(s.task) for s in self.slots)
        if not (active or self.batch.pending):
            return False
        # Only useful roots count toward demand. Child filenames are already
        # filtered by PartBatch before they join this queue.
        demand = active
        for src in self.batch.pending:
            if demand>=self.maximum:
                break
            if not excluded_name(src,self.batch.exclude):
                demand += 1
        while len(self.slots)<demand and not self.mon.stopping:
            slot = _PoolSlot(self.root,len(self.slots)+1)
            self.slots.append(slot)
            try:
                self._start(slot)
            except Exception as exc:
                slot.dead = True
                self.log.row('병렬 경고','NX #%d 시작 실패 · 남은 세션에서 계속 · %s' %
                             (slot.slot,one_line(exc)))
        for slot in self.slots:
            if slot.dead or not slot.ready or slot.task:
                continue
            self._pending()
            if not self.batch.pending or self.mon.requested(True):
                break
            self._assign(slot,self.batch.pending.popleft())
        if all(s.dead for s in self.slots):
            raise RuntimeError('사용 가능한 NX 세션이 없습니다. 병렬 로그와 라이선스를 확인하세요.')
        count = sum(bool(s.task) for s in self.slots)
        self.peak = max(count,self.peak)
        if self.last:
            slot,stage,done,total,unit = self.last
            if slot.task:
                self.mon.source = os.path.basename(slot.task['source'])
            elif count:
                slot = next(s for s in self.slots if s.task)
                self.mon.source = os.path.basename(slot.task['source'])
                stage,done,total,unit = '진행 중',None,0,'개'
            prefix = 'NX #%d · 동시 %d개 · '%(slot.slot,count)
            self.mon.update(prefix+stage,done,total,unit,True,False)
            self.last = None
        return True

    def run(self):
        try:
            self.log.row('병렬 처리','최대 %d개 NX 세션 · 작업별 독립 실행'%self.maximum)
            self.mon.update('병렬 NX 세션 준비',force=True,check=False)
            while self._step():
                time.sleep(.065)
            self.batch.flush()
            result = self.batch.result()
            self.log.row('병렬 처리 종료','최대 동시 처리 %d개 · %s'%(self.peak,result['message']))
            result['message'] += '\n최대 동시 처리 %d개 / 설정 %d개'%(self.peak,self.maximum)
            self.result = result
        except BaseException:
            self.error = traceback.format_exc()
        finally:
            self.finished.set()
            try:
                os.unlink(self.heartbeat)
            except OSError:
                pass


def execute_pool(job,report):
    batch = PartBatch(job,report)
    batch.add_roots(job['inputs'][1:])
    batch.pending.appendleft(job['input'])
    book = ReviewBook(job,report)
    return execute_pending_pool(job,report,batch,book)


def execute_pending_pool(job,report,batch,book):
    import threading
    report.book = book
    api = _pool_api()
    root = tempfile.mkdtemp(prefix='NXID_')
    pool = _PoolDispatch(job,report,batch,book,root)
    thread = threading.Thread(target=pool.run,name='NX batch I/O')
    thread.start()
    try:
        _pool_loop(dict(pool_dir=root,pool_slot=1),api,pool.finished)
    finally:
        pool.local_exited.set()
        thread.join()
        # No new task is handed out once the heartbeat is removed. Never kill
        # a running NX command. Idle workers have no pending CAD to save.
        deadline = time.monotonic()+2.
        leftovers = False
        for slot in pool.slots[1:]:
            if slot.proc is None:
                continue
            while slot.proc.poll() is None:
                if not slot.task and time.monotonic()>deadline:
                    report.row('병렬 정리','NX #%d 종료 대기 중 · 새 파일을 배정하지 않습니다.'%slot.slot)
                    leftovers = True
                    break
                time.sleep(.07)
        if not leftovers:
            shutil.rmtree(root,ignore_errors=True)
    if pool.error:
        report.row('병렬 오류 위치',pool.error)
        raise RuntimeError('병렬 작업 관리 오류 · '+pool.error.strip().splitlines()[-1])
    result = book.finish(batch,pool.result)
    label = {'stopped':'중지 완료','error':'오류 종료','partial':'일부 처리 완료'}.get(result['status'],'처리 완료')
    job['_monitor'].update(label,force=True,check=False)
    return result


def execute(job, report):
    parallel = bool(job.get('_monitor') and job.get('workers',1)>1)
    if parallel and len(job['inputs'])>1:
        return execute_pool(job,report)
    session = NXOpen.Session.GetSession()
    uf = NXOpen.UF.UFSession.GetUFSession()
    model = getattr(uf, 'Modeling', None)
    if model is None:
        model = uf.Modl
    state = {'batch': None}
    mon = job.get('_monitor')
    words = exclusion_list(job['exclude_text'])
    state['book'] = book = ReviewBook(job,report)
    report.book = book
    current = job
    if len(job['inputs']) > 1:
        batch = state['batch'] = PartBatch(job, report)
        report.target = os.path.join(batch.directory,os.path.basename(report.target))
        batch.add_roots(job['inputs'][1:])
    while True:
        detail = None
        src = current['input']
        token = excluded_name(src,words)
        if mon:
            mon.source = os.path.basename(src)
        try:
            detail = report if current is job else Report(current)
            if token:
                status,msg,output,holes,blends = 'excluded','파일명 제외어 일치 · '+token,'',0,0
                detail.row('제외',msg)
            else:
                status, msg, output, holes, blends = process_node(current, detail, state, session, uf, model)
        except StopRequested as exc:
            status,msg,output,holes,blends = 'stopped',one_line(exc)+' · 이 부품은 저장하지 않음','',0,0
            if detail is not None:
                detail.row('중지',msg+' · 위 처리 내역은 임시 편집이며 결과에서 제외했습니다.')
        except Exception as exc:
            status, msg, output, holes, blends = 'error', failure_message(exc), '', 0, 0
            if detail is not None:
                detail.row('오류', msg)
                detail.row('오류 위치', traceback.format_exc())
        finally:
            if detail is not None and detail is not report:
                detail.file.close()
        batch = state['batch']
        item = detail.item if detail is not None else review_item(src)
        if status == 'stopped':
            item['after'] = None
            for c in item['changes']:
                c['result'] = 'cancelled'
        if status == 'error':
            # Nothing was published: never report a discarded edit as successful.
            item['after'] = None
            for c in item['changes']:
                c['result'] = 'failed'
        if (output and item['before'] and item['after'] and
                any(change['result']=='applied' for change in item['changes']) and
                item['before']['data'] == item['after']['data']):
            item['mesh_error'] = '변경 기록과 달리 두 표시용 형상이 같습니다. NX에서 결과를 확인하세요.'
        if status == 'unchanged' and not output and item['before']:
            item['after'] = 'same'
        texts = sum(1 for c in item['changes'] if c['kind']=='TEXT' and c['result'] in ('applied','preview'))
        item.update(status=status,message=msg,output=output,report=detail.path if detail else '',
                    holes=holes,blends=blends,engravings=texts)
        if mon:
            mon.update('처리 기록 정리',force=False,check=False)
        book.add(item)
        # Free this part's buffers before loading the next one. The top CSV
        # object can remain open for the duration of the whole assembly.
        if batch is not None:
            item.update(before=None,after=None,changes=[])
        if batch is None:
            result = dict(status='unchanged' if status=='excluded' else status,
                          message=msg,output=output,report=report.path)
            if mon:
                mon.done = int(status!='stopped')
            break
        batch.finish_part(src, status, msg, output, item['report'], holes, blends, texts)
        if status=='stopped' or (batch.pending and stopped(report)):
            if mon:
                mon.update('중지 요청 확인 · 완료된 결과 정리',force=True,check=False)
            while batch.pending:
                waiting = batch.pending.popleft()
                skip = excluded_name(waiting,words)
                why = '파일명 제외어 일치 · '+skip if skip else '중지 시점에 대기 중이던 부품'
                flag = 'excluded' if skip else 'pending'
                batch.finish_part(waiting,flag,why)
                row = review_item(waiting)
                row.update(status=flag,message=why,report=batch.summary)
                book.add(row)
        if not batch.pending:
            result = batch.result()
            report.row('일괄 처리 종료',result['message'])
            break
        if parallel and len(batch.pending)>1:
            return execute_pending_pool(job,report,batch,book)
        current = dict(job, input=batch.pending.popleft(), output_dir=batch.directory)
    if mon:
        mon.update('비교 목록 마무리',force=True,check=False)
    result = book.finish(batch,result)
    if mon:
        label = {'stopped':'중지 완료','error':'오류 종료','partial':'일부 처리 완료'}.get(result['status'],'처리 완료')
        mon.update(label,force=True,check=False)
        if mon.problem:
            report.row('진행 표시 오류',mon.problem)
    return result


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
    f.filters = 'NX Part / STEP\0*.prt;*.step;*.stp\0\0'
    f.index = 1
    f.file, f.max_file = ct.cast(buf, wt.LPWSTR), len(buf)
    f.title = 'NX Idealizer  |  CAD 파일 선택'
    f.flags = 0x80000 | 0x1000 | 0x800 | 0x08 | 0x04
    if not ct.windll.comdlg32.GetOpenFileNameW(ct.byref(f)):
        error = ct.windll.comdlg32.CommDlgExtendedError()
        if error:
            raise RuntimeError('파일 선택 창 오류 %d' % error)
        return None
    d, r = DEFAULT_HOLE_MM, DEFAULT_BLEND_MM
    step_mm = 2.0
    depth = DEFAULT_ENGRAVING_MM
    ref_dir = ""
    exclude_text = DEFAULT_EXCLUDE
    promote = True
    settings = os.path.join(os.path.dirname(os.path.abspath(globals().get('__file__') or 'NX_Assy_37.py')),
                            'NX_Assy_37.settings.json')
    if os.path.isfile(settings):
        with io.open(settings, 'r', encoding='utf-8-sig') as stream:
            obj = json.load(stream)
        d, r = float(obj['hole_mm']), float(obj['blend_mm'])
        depth = float(obj.get('engraving_mm',depth))
        step_mm=float(obj.get('step_mm',step_mm))
        ref_dir = obj.get('reference_dir', '')
        promote = obj.get('promote',True)
        exclude_text = obj.get('exclude_text', DEFAULT_EXCLUDE)
    confirm = ('%s\n\n홀 최대 지름  %g mm\n블렌드 최대 반경  %g mm\n음각 최대 깊이  %g mm\n\n'
               '예   ·  원본 옆에 새 PRT와 CSV 생성\n아니요   ·  원본 3D와 후보 CSV만 생성\n취소   ·  종료') % (os.path.basename(buf.value), d, r, depth)
    confirm += '\n단차 최대 높이  %g mm'%step_mm
    if buf.value.lower().endswith('.prt'):
        confirm += '\n\nPRT  ' + ('New Idealized Part → Promote' if promote else '복사본 편집')
    confirm += '\n\n제외할 이름  ' + (exclude_text or '없음')
    result = ct.windll.user32.MessageBoxW(ct.c_void_p(f.owner), confirm, 'NX ASSY Idealizer v3.7', 0x23)
    if result not in (6, 7):
        return None
    return dict(input=buf.value, promote=promote, workers=1, hole_mm=d, blend_mm=r, engraving_mm=depth, step_mm=step_mm, preview=(result == 7), reference_dir=ref_dir, exclude_text=exclude_text)


def show_message(result):
    import ctypes as ct
    text = 'NX ASSY Idealizer v3.7\n' + result['message']
    for key in ('output', 'report', 'review'):
        if result.get(key):
            text += '\n\n' + result[key]
    icon = {'error': 16, 'partial': 48}.get(result['status'], 64)
    ct.windll.user32.MessageBoxW(None, text, 'NX ASSY Idealizer v3.7', icon)


def main():
    global NXOpen
    jobfile = os.environ.get('NX_IDEALIZE_JOB', '')
    report = None
    try:
        if jobfile:
            with io.open(jobfile, 'r', encoding='utf-8-sig') as stream:
                request = json.load(stream)
        else:
            request = choose_interactive()
            if not request:
                return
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
        if jobfile and request.get('pool_role')=='worker':
            pool_remote(request)
            return
        job = load_job(request)
        if jobfile and job['workers']>1:
            if (not os.path.isabs(job['runner']) or os.path.basename(job['runner']).casefold()!='run_journal.exe'
                    or not os.path.isabs(job['journal']) or os.path.basename(job['journal']).casefold()!='nx_assy_37.py'
                    or not all(os.path.isfile(job[k]) for k in ('runner','journal'))):
                raise RuntimeError('병렬 실행에 필요한 NX 실행 경로 또는 전용 저널을 확인하세요.')
        if jobfile:
            job['_monitor'] = RunMonitor(jobfile,job['inputs'])
            job['_monitor'].update('NX 저널 시작 · 실행 환경 확인',force=True,check=False)
        report = Report(job)
        report.row('실행 설정','PRT · %s · 동시 실행 상한 %d' %
                   ('New Idealized Part → Promote' if job['promote'] else '복사본 편집',job['workers']))
        result = execute(job, report)
    except Exception as exc:
        msg = failure_message(exc)
        if isinstance(exc, ImportError):
            msg = 'NX Open Python 환경에서 실행하세요. ' + msg
        result = dict(status='error', message=msg, output='', report=report.path if report else '')
        trace = traceback.format_exc()
        if report:
            if hasattr(report,'book'):
                result = report.book.finish(None,result)
            report.row('오류', msg)
            report.row('오류 위치', trace)
        try:
            sys.stderr.write(trace)
        except Exception:
            pass
    finally:
        if report:
            report.file.close()
    if jobfile:
        with io.open(jobfile + '.result.json', 'x', encoding='utf-8') as stream:
            json.dump(result, stream, ensure_ascii=False)
    else:
        if result.get('review'):
            result['message'] += '\n비교하려면 NX_Assy_37.exe의 [비교 불러오기]에서 아래 review.nxcmp를 여세요.'
        show_message(result)


if __name__ == '__main__':
    main()
