# -*- coding: utf-8 -*-
"""Panel extension installed after CommonPolicy.py and the stock 3.7.7 journal.

The original planner continues to own bore, fillet and engraving detection.
Classify openings before removing their blends. Re-read the cleaned solid
for Replace Face before saving it. Both tools use the stock runner's undo,
reacquisition and post-save verification.
"""

_stock_load_job = load_job
_stock_promote = _promote_local
_stock_check = check_edit
_stock_delete = delete_faces
_stock_runner = Runner


_hole_modes = {
    'Closed': '닫힌 홀 전체 · B-Spline·주변 평면 포함',
    'Through': '원형 관통 홀 · 단독 및 불규칙 배치 포함',
    'AllDrills': '원형 관통 홀 및 막힌 홀·측면 홀',
    'Fasteners': '체결 표기 또는 배열이 있는 관통 홀',
}


def hole_mode(job):
    mode = job.get('hole_mode', 'Closed')
    if not isinstance(mode, str) or mode not in _hole_modes:
        raise ValueError('홀 메우기 범위를 확인하세요.')
    return mode


def load_job(job):
    # Legacy projects can contain any numerical cap, including 0 (off).
    # The panel application always enables fillets. Do not serialize a
    # numerical blend threshold to child jobs or to NX.
    parsed = _stock_load_job(dict(job, blend_mm=True, step_mm=job.get('step_mm', 10.)))
    parsed.pop('blend_mm',None)
    parsed['hole_mode'] = hole_mode(job)
    for key in ('keep_faces', 'remove_faces'):
        parsed[key] = job.get(key, '') or ''
        face_selectors(parsed[key])
    return parsed


def _promote_local(session, uf, model, ip, component, solids, report):
    # NX Promote may replace all face tags and drop feature names. Collect
    # metadata on the master in the same part coordinates before promotion.
    source = defaultdict(set)
    for body in solids:
        scale = unit_factor(body.OwningPart if getattr(body, 'OwningPart', None) else ip)
        body_name = getattr(body, 'Name', '') or ''
        for face in body.GetFaces():
            data = model.AskFaceData(face.Tag)
            key = face_signature(data[0], scaled(data[3], scale), data[4]*scale)
            words = face_words(face)
            if HARDWARE_BODY.search(body_name):
                words.add('PROTECT_HARDWARE')
            if words:
                source[key].update(words)
    report.panel_master_faces = source
    return _stock_promote(session, uf, model, ip, component, solids, report)


def delete_faces(part, snap, targets, special, lim, factor):
    if len(targets)==1 and targets[0].kind=='LEVEL' and isinstance(special,tuple):
        c = targets[0]
        api,include_walls = special
        if api=='heal':
            return _stock_delete(part,snap,targets,False,lim,factor)
        if api in ('offset','managed_offset'):
            return offset_landing(snap,c.floors[0],c.base,factor,lim,
                                  (NXOpen,part) if api=='managed_offset' else None)
        return replace_on_plane(NXOpen,part,snap,c.tags if include_walls else c.floors,c.base,api,c.reverse)
    # A native Hole recognizer cannot stand in for an explicitly selected
    # noncircular loop. Pass exactly its walls to the same Heal transaction.
    if any(getattr(c, 'panel_loop', False) for c in targets):
        special = False
    if targets and targets[0].kind == 'BLEND':
        # The native Blend retry needs a finite MaxBlendRadius expression.
        # All candidate faces have already been selected without a limit.
        # Pass the measured maximum of this selection, including tolerance.
        lim = max(c.size for c in targets) + EPS
    return _stock_delete(part, snap, targets, special, lim, factor)


def _check_replaced_planes(before, after, c):
    # NX extends and trims all adjoining faces, including named faces, ports,
    # cylindrical walls and notches. Their old bounds, count and prism volume
    # are not invariants. Require an intact solid and a move to the actual tool.
    if before.bodies != after.bodies or before.sheet_count != after.sheet_count:
        raise ValueError('교체 후 Solid 또는 Sheet 구성이 달라졌습니다.')
    def others(s):
        return Counter((f.body,face_signature(f.kind,f.bounds,f.radius)) for f in s.rows if f.body!=c.body)
    if others(before)!=others(after):
        raise ValueError('다른 바디의 형상이 변경되었습니다.')
    if before.explicit_locks - after.explicit_locks:
        raise ValueError('사용자가 보호한 면이 변경되었습니다.')
    if before.volume is not None and after.volume is not None:
        if not math.isfinite(after.volume) or after.volume <= 0:
            raise ValueError('교체 후 Solid 체적 오류')
        difference = after.volume-before.volume
        tol = max(1.e-5,before.volume*1.e-10)
        if c.remote and max(c.offsets.values())<0:
            if difference>tol:
                raise ValueError('개구부 내벽의 이동 방향과 체적 변화 방향이 다릅니다.')
        elif difference < -tol:
            raise ValueError('외측 기준면으로 교체 후 체적이 감소했습니다.')
    normals, points = after.step_normals,after.step_points
    if c.remote:
        # Tags and loop IDs can all change on commit. Locate the original
        # tool again, and require each moved wall on a different through loop.
        def count_windows(s):
            return len({s.opening_walls[f.tag] for f in s.rows
                        if f.body==c.body and f.tag in s.opening_walls})
        if count_windows(before)!=count_windows(after):
            raise ValueError('교체 후 관통 개구부 수가 달라졌습니다.')
        ref = before.step_points[c.base]
        normal = before.step_normals[c.base]
        refs = {after.opening_walls[f.tag] for f in after.rows
                if f.body==c.body and f.tag in after.opening_walls and f.tag in normals
                and step_on_tool(normals[f.tag],points[f.tag],normal,ref)
                and all(f.bounds[i]-.001<=ref[i]<=f.bounds[i+3]+.001 for i in range(3))}
        if len(refs)!=1:
            raise ValueError('교체 후 개구부 기준면을 다시 확인할 수 없습니다.')
    planes = [f for f in after.rows if f.body==c.body and f.tag in normals
              and step_parallel(normals[f.tag],c.axis)]
    previous = {face_signature(f.kind,f.bounds,f.radius) for f in before.rows if f.body==c.body}
    if c.connector_signatures.intersection(face_signature(f.kind,f.bounds,f.radius)
                                          for f in after.rows if f.body==c.body):
        raise ValueError('교체 후 단차 연결벽이 남아 있습니다.')
    for tag,(box,point) in zip(c.floors,c.landings):
        # Check locally at the moved landing, not at a remote parameter
        # origin (a small angular tolerance is allowed). Check the moved side
        # too: the original tool already existed before any edit.
        reached = False
        for f in planes:
            n = normals[f.tag]
            if all(abs(a-b)<EPS for a,b in zip(f.bounds,box)):
                raise ValueError('교체 대상 평면이 원위치에 남아 있습니다.')
            # A partially filled recess can be re-trimmed inside the old
            # footprint. Its top face may span the same box as the tool.
            # Reject a NEW intermediate floor inside the swept region.
            gap = dot(n,delta(point,points[f.tag]))
            if (min(0.,c.offsets[tag])+EPS<gap<max(0.,c.offsets[tag])-EPS and
                    face_signature(f.kind,f.bounds,f.radius) not in previous):
                if all(f.bounds[i]>=box[i]+c.axis[i]*(c.offsets[tag]-gap)-.001 and
                       f.bounds[i+3]<=box[i+3]+c.axis[i]*(c.offsets[tag]-gap)+.001
                       for i in range(3)):
                    raise ValueError('교체 영역 안에 중간 높이의 잔여 평면이 생겼습니다.')
            if not step_on_tool(n,points[f.tag],c.axis,point):
                continue
            if c.remote:
                if f.tag not in after.opening_walls or after.opening_walls[f.tag] in refs:
                    continue
                # Even a small angular residual accumulates over long spans.
                if any(abs(dot(c.axis,delta(p,ref)))>.001 for p in after.step_trim[f.tag]):
                    continue
            # A flat-looking move on only one side of a chamfer can leave
            # a triangular groove in the opening. Require the moved anchor
            # and its neighbouring datum to land on one continuous face.
            probes = (point,c.connected_anchors[tag]) if tag in c.connected_anchors else (point,)
            if all(f.bounds[i]-.001<=q[i]<=f.bounds[i+3]+.001 for q in probes for i in range(3)):
                if c.remote:
                    # Measure the committed walls again, including vertices,
                    # against the retained datum from the refreshed topology.
                    actual = [q.tag for q in after.rows if q.body==c.body and
                              after.opening_walls.get(q.tag) in refs and q.tag in normals and
                              step_on_tool(normals[q.tag],points[q.tag],normal,ref) and
                              all(q.bounds[i]-.001<=ref[i]<=q.bounds[i+3]+.001 for i in range(3))]
                    if not actual:
                        continue
                    residual = min(max(abs(dot(normals[d],delta(p,points[d])))
                                       for p in [points[f.tag]]+list(after.step_trim[f.tag]))
                                   for d in actual)
                    if residual>_FLAT_MM:
                        continue
                    c.residual[tag] = residual
                reached = True
        if not reached:
            raise ValueError('인접 단차가 기준면과 한 면으로 연결되지 않았습니다.' if tag in c.connected_anchors
                             else '교체 대상이 기준 평면에 도달하지 않았습니다.')


def check_edit(before, after, targets):
    joint = getattr(targets[0],'ring_moves',None) if len(targets)==1 else None
    replacing = len(targets)==1 and (joint is not None or hasattr(targets[0],'floors'))
    if replacing:
        for move in joint or targets:
            _check_replaced_planes(before,after,move)
    else:
        _stock_check(before, after, targets)
    # Stock validation catches identical faces and cylinders. Also reject a
    # re-trimmed wall/floor left inside a cavity with different tags/bounds.
    cavities = [c for c in targets if hasattr(c,'cavity_frame')]
    if cavities:
        removed = {t for c in targets for t in c.tags}
        def signature(f):
            return f.body, face_signature(f.kind,f.bounds,f.radius)
        unchanged = Counter(signature(f) for f in before.rows if f.tag not in removed)
        for f in after.rows:
            key = signature(f)
            if unchanged[key]:
                unchanged[key] -= 1
                continue
            for c in cavities:
                if f.body != c.body or not all(f.bounds[i]>=c.bounds[i]-.005 and
                        f.bounds[i+3]<=c.bounds[i+3]+.005 for i in range(3)):
                    continue
                n,levels = c.cavity_frame
                if (f.kind == PLANE and parallel(f.direction,n) and
                        any(abs(dot(n,f.point)-z)<EPS for z in levels)):
                    continue
                raise ValueError('홀 내부에 다시 잘린 벽면 또는 바닥이 남아 있습니다.')
    # A retained aperture is still required after its fillets are removed.
    # Keep the original automatic locks for hole and blend cleanup.
    # Replace Face already checked the user's explicit protections above.
    allowed = set()
    for c in targets:
        if c.kind == 'BLEND' and hasattr(c,'window_key'):
            key = c.window_key
            if before.panel_windows[key] != 1 or after.panel_windows[key] != 1:
                raise ValueError('내부 블렌드 제거 후 개구부 또는 기준 벽이 변경되었습니다.')
            allowed.update(c.window_trims)
    locked = getattr(before,'locked_faces',Counter())
    if allowed:
        locked = locked - Counter(before.panel_face_ids[t] for t in allowed)
    if not replacing and locked - getattr(after, 'locked_faces', Counter()):
        raise ValueError('보존 면 또는 보호 개구부가 변경되어 편집을 취소합니다.')
    consistency = getattr(getattr(after,'panel_model',None),'AskBodyConsistency',None)
    if callable(consistency):
        for body in {c.body for c in targets}:
            result = consistency(body)
            if isinstance(result,tuple) and len(result) in (2,3):
                if result[0]:
                    raise ValueError('NX Solid 일관성 검사 실패 · Body %s'%body)


def _preserve(c, why):
    c.preserved, c.eligible = True, False
    c.reason = why if not c.reason else why+' / '+c.reason


class PanelPolicy(object):
    def __init__(self, job, report):
        self.report = report
        self.mode = hole_mode(job)
        self.seat = None
        report.row('홀 메우기 범위', _hole_modes[self.mode])
        self.keep = face_selectors(job.get('keep_faces') or '')
        self.take = face_selectors(job.get('remove_faces') or '')
        source = job.get('input') or getattr(report, 'item', {}).get('source', '')
        # Each assembly worker receives the original child path in job.input.
        # Never match the parent's folder, occurrence label or promoted body.
        filename = os.path.basename(str(source).replace(chr(92), '/'))
        stem = os.path.splitext(filename)[0].upper()
        # A generic prototype name carries no geometric information.
        self.panel_rules = not re.search(r'BRACK(?:ET|TE)|(?<![A-Z])BKT|브래킷|브라켓',stem)
        report.row('부품별 처리 범위',filename+(' · 기본 정리 및 패널 형상 검사' if self.panel_rules else ' · 기본 정리만'))
        self.accessory = bool(HARDWARE_BODY.match(filename))
        self.prefix = 'F'+policy_hash(os.path.normcase(os.path.abspath(source)))
        self.source = getattr(report, 'panel_master_faces', {})
        report.panel_master_faces = {}
        self.first = True
        self.original = {}
        self.confirmed = set()
        # Removing a lip can reduce the measured aperture below the fill
        # threshold. Remember the original decision across subsequent passes.
        self.retain_windows = set()

    def apply(self, runner, snap):
        self.runner, self.snap = runner, snap
        self.table = {f.tag:f for f in snap.rows}
        self.links = face_neighbors(snap.rows)
        self.normals, self.id, self.words = {}, {}, {}
        self.locked, self.manual, self.protect = set(), set(), set()
        self.explicit = set()
        snap.step_normals,snap.step_points,snap.step_trim,snap.step_stats = {},{},{},{}
        snap.panel_windows = Counter()
        snap.opening_walls,snap.opening_stats = {},{}
        self.areas, self.edges = {}, {}
        self.hardware = {b.Tag for b in local_bodies(runner.part)
                         if self.accessory or HARDWARE_BODY.search(getattr(b,'Name','') or '')}
        counts, matched = Counter(), set()
        present = set()
        for f in snap.rows:
            t = f.tag
            sig = face_signature(f.kind, f.bounds, f.radius)
            present.add(sig)
            fid = self.prefix+policy_hash(sig)
            self.id[t] = fid
            counts[fid] += 1
            if self.first:
                words = face_words(snap.refs[t]) | self.source.get(sig, set())
                self.original.setdefault(sig, set()).update(words)
            else:
                words = self.original.get(sig, set())
            self.words[t] = words
            tokens = words | {fid}
            matched.update(tokens & (self.keep | self.take))
            if tokens & self.keep:
                self.explicit.add(t)
            if (tokens & self.keep or f.body in self.hardware or
                    any(PROTECTED_FACE.search(word) for word in words)):
                self.protect.add(t)
            if tokens & self.take:
                self.manual.add(t)
            if f.kind == PLANE:
                n = scaled(unit(f.direction), -1 if f.sign < 0 else 1)
                try:
                    u0,u1,v0,v1 = runner.model.AskFaceUvMinmax(t)
                    measured = unit(runner.model.AskFaceProps(t,[(u0+u1)*.5,(v0+v1)*.5])[5])
                    if parallel(n,measured):
                        n = measured
                except Exception:
                    pass
                self.normals[t] = n
        if self.first:
            lost = [k for k,v in self.source.items() if k not in present and
                    (v & (self.keep | self.take) or any(PROTECTED_FACE.search(w) for w in v))]
            missing = [k for k in (self.take | self.keep)-matched if k.startswith(self.prefix)]
            if lost or missing:
                raise RuntimeError('Promote 후 패널 보호면 또는 선택 ID 불일치 · '+', '.join(missing))
            if any(counts[self.id[t]] != 1 for t in self.manual):
                raise RuntimeError('동일 위치의 중복 면은 제거할 수 없습니다.')
            for item in sorted((self.keep | self.take)-matched):
                self.report.row('선택 미일치', item+' · 현재 부품에는 적용하지 않음')
        self.locked.update(self.protect)
        by_body = defaultdict(list)
        for f in snap.rows:
            by_body[f.body].append(f)
        output = []
        for body, faces in by_body.items():
            pulse(self.report, '패널 기준면·개구부·단차 분석')
            old = [c for c in snap.candidates if c.body == body]
            cleanup = self.analyse_body(body,faces,old)
            output.extend(cleanup)
            output.extend(self.steps(body,faces,cleanup))
        snap.explicit_locks = Counter((self.table[t].body,self.id[t]) for t in self.explicit)
        snap.panel_face_ids = {t:(self.table[t].body,self.id[t]) for t in self.locked}
        snap.locked_faces = Counter(snap.panel_face_ids.values())
        snap.panel_model = runner.model
        snap.candidates = output
        snap.by_key = defaultdict(list)
        for c in output:
            ids = sorted(set(self.id[t] for t in c.tags))
            c.face_ids = ids
            c.method += ' · '+','.join(ids)
            snap.by_key[c.key].append(c)
        self.first = False

    def area(self, t):
        if t not in self.areas:
            self.areas[t] = _step_area(self.runner.part, self.snap.refs[t], self.runner.factor)
        return self.areas[t]

    def segments(self, tag):
        if tag not in self.edges:
            result = []
            for edge in self.snap.refs[tag].GetEdges():
                pts = [scaled((p.X,p.Y,p.Z), self.runner.factor)
                       for p in (edge.GetVertices() or []) if p is not None]
                if len(pts) >= 2:
                    result.append((pts[0],pts[-1]))
            self.edges[tag] = result
        return self.edges[tag]

    def vertices(self, tag):
        return [p for e in self.segments(tag) for p in e]

    def directions(self, tag):
        return [delta(a,b) for a,b in self.segments(tag)]

    def outside(self, group):
        return set().union(*(self.links[t] for t in group))-group

    def note(self, title, message):
        if self.first:
            self.report.row(title, message)

    def extents(self, tags):
        vals = [[],[]]
        for t in tags:
            f = self.table[t]
            for i,w in enumerate((self.u,self.v)):
                vals[i].extend(dot(p,w) for p in self.vertices(t))
                if f.kind == CYL and parallel(self.n,f.direction):
                    p = dot(f.point,w)
                    vals[i].extend([p-f.radius,p+f.radius])
        return tuple(max(q)-min(q) if q else 0. for q in vals)

    def cavity_points(self, group):
        # A full periodic spline rim may have coincident vertices, or none.
        # Query the trimmed edges first. Sample freeform patches too so a
        # curved intermediate section cannot hide behind a narrow mouth.
        factor,model = self.runner.factor,self.runner.model
        points,seen = [],set()
        curve = getattr(model,'AskCurveProps',None)
        for t in group:
            f = self.table[t]
            vertices = self.vertices(t)
            points.extend(vertices)
            if f.kind == PLANE and vertices:
                continue
            sampled = False
            for edge in self.snap.refs[t].GetEdges():
                if not curve or edge.Tag in seen:
                    continue
                seen.add(edge.Tag)
                try:
                    if str(edge.SolidEdgeType).split('.')[-1].lower()=='linear':
                        continue
                    pts = [scaled(curve(edge.Tag,i/32.)[0],factor) for i in range(33)]
                    points.extend(pts)
                    sampled = True
                except Exception:
                    pass
            if f.kind != PLANE:
                try:
                    u0,u1,v0,v1 = model.AskFaceUvMinmax(t)
                    for i in range(17):
                        for j in range(5):
                            uv = [u0+(u1-u0)*i/16.,v0+(v1-v0)*j/4.]
                            p = scaled(model.AskFaceProps(t,uv)[0],factor)
                            if all(f.bounds[k]-EPS<=p[k]<=f.bounds[k+3]+EPS for k in range(3)):
                                points.append(p)
                                sampled = True
                except Exception:
                    pass
            if not sampled:
                # Conservative enclosure for kernels that cannot evaluate a
                # trimmed spline. Never use just the seam as the diameter.
                points.extend(tuple(f.bounds[i+(3 if mask&(1<<i) else 0)] for i in range(3))
                              for mask in range(8))
        return points

    def closed_loops(self, walls, outer, old):
        # A cylindrical seed alone misses freeform holes. Internal ledges,
        # including coplanar floor fragments, must connect the two sets of
        # walls before deciding whether this is a through or blind cavity.
        supports = self.primary | (self.outside(outer) & self.decks)
        remaining = (walls | self.decks) - supports - outer
        drills = {frozenset(c.tags) for c in old if c.kind == 'HOLE' and self.round_profile(c)}
        lettering = {t for c in old if c.kind == 'TEXT' and c.eligible for t in c.tags}
        internal,extra = set(),[]
        for group in components(remaining,self.links,lambda a,b: True):
            if frozenset(group) in drills or not group & walls or group & lettering:
                continue
            rim = self.outside(group)
            if not rim or not rim <= supports:
                continue
            levels = {side:[dot(self.n,self.table[t].point) for t in rim if self.sign[t]==side]
                      for side in (-1,1)}
            if any(z and max(z)-min(z)>EPS for z in levels.values()):
                continue
            through = self.through(rim)
            if through and min(levels[1])-max(levels[-1]) <= EPS:
                continue
            pulse(self.report,'닫힌 홀 벽·단차·바닥 검사')
            pts = self.cavity_points(group)
            if not pts:
                continue
            ranges = []
            for axis in (self.u,self.v,self.n):
                q = [dot(p,axis) for p in pts]
                ranges.append((min(q),max(q)))
            lo,hi = ranges[2]
            if hi-lo<=EPS or any(z and (side*(bound-z[0])>.005 or side*(z[0]-inside)<=EPS)
                    for side,bound,inside in ((1,hi,lo),(-1,lo,hi)) for z in [levels[side]]):
                # A boss or an open step must never be filled as a pocket.
                continue
            width = max(b-a for a,b in ranges[:2])
            if not math.isfinite(width) or width <= EPS:
                continue
            profile = self.classify(group & walls)
            if any(self.table[t].kind in (20,43) for t in group):
                profile = 'B-Spline·스윕'
            label = profile+(' 관통 홀' if through else ' 막힌 홀')
            flats = sum(self.table[t].kind==PLANE for t in group)
            c = Candidate('HOLE',[self.table[t] for t in group],width,self.runner.d,
                          label+' · 벽과 내부 평면 동시 메우기 · 전체 %d면 중 평면 %d개'%(len(group),flats))
            c.profile,c.label,c.through = 'HOLE',label,through
            c.panel_loop = c.complex_bore = True
            c.cavity_frame = (self.n,tuple(levels[1]+levels[-1]))
            c.center = midpoint(c.bounds)
            c.key = (c.body,'PANEL_CAVITY',tuple(sorted(self.id[t] for t in group)))
            dx,dy,dz = extent(c.bounds)
            c.max_fill = dx*dy*dz
            internal.update(group)
            extra.append(c)
        return outer,internal,extra

    def through(self, plates):
        return (any(self.sign[t] > 0 for t in plates) and
                any(self.sign[t] < 0 for t in plates))

    def classify(self, group):
        rows = [self.table[t] for t in group]
        if all(f.kind == CYL and f.sign < 0 and parallel(self.n,f.direction)
               and coaxial(f,rows[0]) and abs(f.radius-rows[0].radius)<EPS for f in rows):
            return '원형'
        if not all(f.kind == PLANE and abs(dot(self.n,self.normals[f.tag])) < 1.e-6 for f in rows):
            return '비정형'
        planes = []
        for f in rows:
            q = self.normals[f.tag]
            if not any(dot(q,a)>.999999 and abs(dot(q,delta(f.point,p)))<EPS for a,p in planes):
                planes.append((q,f.point))
        normals = [a for a,p in planes]
        if (len(normals) == 4 and all(sum(abs(dot(a,b)) < 1.e-6 for b in normals) == 2
                                      for a in normals)):
            return '사각형'
        return '다각형'

    def notch(self, exterior):
        # At a re-entrant corner a neighboring exterior wall protrudes
        # outside the half-space of this face. Use actual wall vertices.
        found = set()
        for t in exterior:
            f = self.table[t]
            if f.kind == CYL and f.sign < 0 and parallel(self.n,f.direction):
                found.add(t)
            if t not in self.normals:
                continue
            for q in self.links[t] & exterior:
                if q not in self.normals or parallel(self.normals[q],self.normals[t]):
                    continue
                if any(dot(self.normals[t],delta(p,f.point)) > EPS for p in self.vertices(q)):
                    found.update((t,q))
        if found:
            self.note('외곽 Cut-out / Notch 후보', '홀 메우기 제외 · '+','.join(sorted(self.id[t] for t in found)))

    def mark_through_walls(self, sets):
        exterior = [g for g in sets if self.through(self.outside(g))]
        if not exterior:
            return set()
        outer = max(exterior, key=lambda g:sum(x*x for x in self.extents(g)))
        # Label through walls by opening, independently of whether their
        # dimensions or attributes qualify for the hole-removal command.
        for group in exterior:
            if group!=outer:
                self.snap.opening_walls.update(dict.fromkeys(group,min(group)))
        return outer

    def loops(self, walls, old):
        sets = list(components(walls,self.links,lambda a,b: True))
        outer = self.mark_through_walls(sets)
        if not outer:
            return set(), set(), []
        self.notch(outer)
        if self.mode == 'Closed':
            return self.closed_loops(walls,outer,old)
        internal, extra = set(), []
        assigned = {t for c in old if c.kind == 'HOLE' and self.round_profile(c) for t in c.tags}
        lettering = {t for c in old if c.kind == 'TEXT' and c.eligible for t in c.tags}
        for group in sets:
            if group == outer or group & (assigned | lettering):
                continue
            caps = self.outside(group)
            if not caps:
                continue
            through = self.through(caps)
            profile = self.classify(group)
            removed = set(group)
            if not through:
                # A blind pocket has a floor wholly surrounded by the same
                # walls and inward of the support. Never flatten this as a step.
                floors = {t for t in caps if self.links[t] <= group}
                base = caps-floors
                if not floors or not base:
                    continue
                if max(self.height[t] for t in floors) >= min(self.height[t] for t in base)-EPS:
                    self.note('국부 두께 증가', '홀 메우기 제외 · '+','.join(self.id[t] for t in floors))
                    continue
                removed.update(floors)
            width = max(self.extents(group))
            if width <= EPS:
                continue
            candidate = Candidate('HOLE',[self.table[t] for t in removed],width,self.runner.d,
                                  profile+(' 관통 개구부' if through else ' Blind Pocket'))
            candidate.label = profile+(' 관통' if through else ' 막힌 포켓')
            candidate.center = midpoint(candidate.bounds)
            candidate.profile = 'HOLE'
            candidate.panel_loop = True
            candidate.through = through
            candidate.key = (candidate.body,'PANEL_OPEN',tuple(sorted(self.id[t] for t in removed)))
            a,b,c = extent(candidate.bounds)
            candidate.max_fill = a*b*c
            internal.update(removed)
            extra.append(candidate)
        return outer, internal, extra

    def round_profile(self, c):
        # Only accept a drill recognised by the stock planner. Test the
        # shoulder and floor against the drill axis, not a global/panel axis.
        # An oblique drill has elliptical openings on the two panel faces.
        rows = [self.table[t] for t in c.tags]
        if getattr(c,'label','') in ('비원형 홀','비원형 포함 자리'):
            return False
        cyls = [f for f in rows if f.kind == CYL]
        if not cyls:
            # A through countersink on thin stock can have no shank left.
            return bool(rows and getattr(c, 'profile', '') == 'CSINK' and
                        all(f.kind == CONE and coaxial(rows[0], f) for f in rows))
        axis = cyls[0]
        return (all(f.kind in (CYL, PLANE, CONE, 19) for f in rows) and
                all(f.sign < 0 and coaxial(axis, f) for f in cyls) and
                all(parallel(axis.direction, f.direction) for f in rows if f.kind == PLANE))

    def remaining_seat(self, c):
        # Only the intermediate recess of the specific, already approved
        # two-pass counterbore may bypass the blind-pocket guard. The stock
        # runner additionally rechecks the shoulder height before committing.
        if self.seat is None or c.body != self.seat.body or len(c.tags) != 2:
            return False
        fs = [self.table[t] for t in c.tags]
        return (any(f.kind == PLANE for f in fs) and
                any(f.kind == CYL and cylinder_id(f) == cylinder_id(self.seat) and
                    all(abs(a-b)<.005 for a,b in zip(f.bounds,self.seat.bounds)) for f in fs))

    def border_locked(self, tags):
        return bool((set(tags)|self.outside(set(tags))) & self.protect)

    def window_key(self, c):
        # A changed face tag or trimmed bounding box does not move a supporting
        # plane. Identify the opening by its walls and require unchanged
        # supporting planes after Heal. For blind pockets keep the floor too.
        through = getattr(c,'through',False)
        def plane_key(t):
            n = self.normals[t]
            return tuple(round(q,6) for q in n)+(round(dot(self.table[t].point,n),4),)
        floors = tuple(sorted({plane_key(t) for t in c.tags if t in self.decks}))
        # Replacing a land can split a bore into coaxial trimmed patches.
        # NX and imported solids can use opposite surface parameterizations
        # for the added patch. Compare the physical bore and its bottom.
        walls = [self.table[t] for t in c.tags if t not in self.decks]
        if walls and all(f.kind==CYL and f.span is not None and abs(f.span-TAU)<=ANGLE_EPS
                         for f in walls) and any(f.sign<0 for f in walls):
            axes = {cylinder_id(f)[1:] for f in walls}
            if len(axes)==1:
                # The dominant panel axis can change after levelling. A
                # perpendicular bore can pierce two opposite lands even if
                # one of those lands is not currently a primary panel face.
                if not through and not floors:
                    caps = self.outside(set(c.tags))
                    axis = unit(walls[0].direction)
                    sides = {1 if dot(self.normals[t],axis)>0 else -1 for t in caps
                             if t in self.normals and parallel(axis,self.normals[t])}
                    through = len(sides)==2
                if through or floors:
                    return c.body,'round',(-1,)+next(iter(axes)),through,floors
        if not through and not floors:
            return None
        if getattr(c,'round_bore',False) and all(self.table[t].kind in (CYL,19) or t in self.decks for t in c.tags):
            throats = {cylinder_id(self.table[t]) for t in c.tags if self.table[t].kind == CYL}
            if len(throats) == 1:
                return c.body, 'round', next(iter(throats)),through,floors
        if not getattr(c,'panel_loop',False):
            return None
        planes = set()
        for t in c.tags:
            if t not in self.normals or t in self.decks:
                continue
            n = self.normals[t]
            if abs(dot(n,self.n)) > 1.e-6:
                continue
            planes.add(plane_key(t))
        # A slot can have only two parallel walls. Its half-round ends are
        # permanent supports, distinct from short tangent fillet arcs.
        ends = tuple(sorted({cylinder_id(self.table[t]) for t in c.tags
                             if self.table[t].kind==CYL and self.table[t].span is not None
                             and self.table[t].span>=math.pi-ANGLE_EPS
                             and parallel(self.table[t].direction,self.n)}))
        if len(ends)<2 and (len(planes)<3 or all(parallel(next(iter(planes))[:3],p[:3]) for p in planes)):
            return None
        return c.body,'profile',tuple(sorted(planes)),through,floors,ends

    def rim_blends(self, c):
        # The stock planner reserves toroidal faces bordering a full bore
        # for a possible hole fill. On a retained bore, recognise only a
        # coaxial round between a cylindrical throat and a panel skin.
        lips = {t for t in c.tags if self.table[t].kind == 19}
        for group in components(lips,self.links,lambda a,b: True):
            border = self.outside(group)
            planes = border & self.decks
            bores = border - planes
            if (not planes or not bores or not bores <= set(c.tags) or
                    any(self.table[t].kind!=CYL for t in bores)):
                continue
            bore = self.table[next(iter(bores))]
            if not parallel(bore.direction,self.n):
                continue
            radii = []
            for t in group:
                lip = self.table[t]
                if not coaxial(lip,bore):
                    break
                radius = lip.blend_radius
                if radius is None:
                    # Unlabelled torus: confirm minor radius independently
                    # against both tangent supports in the UF data.
                    try:
                        radius = float(self.runner.model.AskFaceData(t)[5])*self.runner.factor
                    except Exception:
                        break
                if (not math.isfinite(radius) or radius <= EPS or
                        abs(lip.radius-bore.radius-radius)>EPS or
                        any(abs(abs(dot(self.n,delta(self.table[q].point,lip.point)))-radius)>EPS
                            for q in planes)):
                    break
                radii.append(radius)
            if len(radii)==len(group):
                yield Candidate('BLEND',[self.table[t] for t in group],max(radii),
                                self.runner.r,'원형 개구부 · 동축 입구 라운드')

    def join_rim_corners(self, clean, by_wall):
        # On imported parts an R at the mouth of a rounded rectangle can
        # have an unlabelled quarter torus between three known fillets. Check
        # both tangent axes and the skin and heal the entire chain at once.
        if not self.runner.r or not by_wall:
            return clean
        known = {t:c for c in clean if c.kind=='BLEND' for t in c.tags}
        bridges = {}
        for t,(key,walls) in by_wall.items():
            f = self.table[t]
            if f.kind!=19 or t in known or key[1]=='round' or not parallel(f.direction,self.n):
                continue
            neighbors = self.links[t]
            caps = neighbors & self.decks
            sides = neighbors-caps
            if (len(caps)!=1 or len(sides)!=3 or not sides<=walls or
                    any(s not in known or self.table[s].kind!=CYL for s in sides)):
                continue
            try:
                r = float(self.runner.model.AskFaceData(t)[5])*self.runner.factor
            except Exception:
                continue
            cap = self.table[next(iter(caps))]
            if (not math.isfinite(r) or r<=EPS or
                    abs(abs(dot(self.n,delta(cap.point,f.point)))-r)>EPS):
                continue
            corner = [self.table[s] for s in sides if coaxial(f,self.table[s])]
            if len(corner)!=1 or abs(f.radius-corner[0].radius-r)>EPS:
                continue
            rim = [self.table[s] for s in sides if s!=corner[0].tag]
            if parallel(rim[0].direction,rim[1].direction):
                continue
            def tangent(side):
                u = unit(side.direction)
                d = delta(side.point,f.point)
                return (abs(side.radius-r)<=EPS and abs(dot(u,self.n))<=1.e-6 and
                        abs(dot(d,self.n))<=EPS and
                        abs(math.sqrt(max(0.,dot(d,d)-dot(u,d)**2))-f.radius)<=EPS)
            if all(tangent(side) for side in rim):
                bridges[t] = r
        if not bridges:
            return clean
        # Only replace chains connected to a verified bridge. Retain the
        # stock group's largest radius even for currently ineligible fillets.
        output, replaced = [], set()
        for group in components(set(known)|set(bridges), self.links, lambda a,b: True):
            if not group.intersection(bridges):
                continue
            size = max(bridges[t] if t in bridges else known[t].size for t in group)
            output.append(Candidate('BLEND',[self.table[t] for t in group],size,self.runner.r,
                                    '개구부 모서리·입구 라운드 · 접선 전이면 포함'))
            replaced.update(group)
        return [c for c in clean if c.kind!='BLEND' or not replaced.intersection(c.tags)] + output

    def shallow_lands(self, c):
        # A wide blind rectangular recess is a step even if it failed the
        # hole-diameter rule. Never convert a through window, a drilled
        # seat, or the walls themselves into a step. Selectors which retain
        # small blind bores still take priority over automatic flattening.
        if (not self.runner.step_mm or c.through or not getattr(c,'panel_loop',False)
                or (self.mode!='Closed' and c.size<=self.runner.d+EPS)
                or any(self.table[t].kind!=PLANE for t in c.tags)):
            return set()
        tags = set(c.tags)
        floors = tags & self.decks
        caps = self.outside(tags)
        if not floors or not caps or not caps <= self.decks:
            return set()
        if self.through(floors | caps):
            return set()
        # Use the same per-operation threshold for nested recesses.
        heights = sorted(self.height[t] for t in floors | caps)
        if min(self.height[t] for t in caps) <= min(heights)+EPS:
            return set()
        if any(b-a>self.runner.step_mm+1.e-7 for a,b in zip(heights,heights[1:])):
            return set()
        return floors

    def analyse_body(self, body, rows, old):
        planes = {f.tag for f in rows if f.kind == PLANE}
        frame = plane_groups(planes,self.normals,self.table,self.links,self.area,self.vertices,self.directions)
        self.step_frame = frame
        if frame is None or body in self.hardware:
            self.note('홀·블렌드 분류 제한','단차 검사는 별도 · 부속품 또는 기준면 미확정 · Body '+str(body))
            for c in old:
                if (body not in self.hardware and self.mode in ('AllDrills','Closed') and
                        self.runner.d > 0 and c.kind == 'HOLE' and c.eligible and
                        (self.mode == 'Closed' or self.round_profile(c)) and not self.border_locked(c.tags)):
                    c.method += ' · 기준면 미확정 · 기존 NX ASSY 홀 판정'
                    if not self.round_profile(c):
                        c.panel_loop = c.complex_bore = True
                    continue
                if c.kind == 'HOLE' or body in self.hardware or self.border_locked(c.tags):
                    _preserve(c,'패널 기준면 미확정 또는 보호 부품')
                    self.locked.update(c.tags)
            return old
        self.n,self.u,self.v,low,high,h = frame
        self.primary = low | high
        self.note('패널 기준면','Body %s · 하부 %d면 / 상부 %d면 · 기준 간격 %.6g mm · 법선 %s · 면내축 %s' %
                  (body,len(low),len(high),h,self.n,self.u))
        self.decks = {t for t in planes if parallel(self.n,self.normals[t])}
        self.sign = {t:(1 if dot(self.n,self.normals[t])>0 else -1) for t in self.decks}
        self.height = {t:self.sign[t]*dot(self.n,self.table[t].point) for t in self.decks}
        for side, reference in ((-1,low),(1,high)):
            datum = self.height[next(iter(reference))]
            zones = defaultdict(list)
            for t in self.decks:
                if self.sign[t] == side and abs(self.height[t]-datum)>EPS:
                    zones[round(self.height[t]-datum,4)].append(self.id[t])
            for offset,ids in sorted(zones.items()):
                self.note('국부 두께 변화 후보','%s · 기준면 대비 %+.6g mm · %s' %
                          ('상부' if side > 0 else '하부',offset,','.join(sorted(ids))))
        walls = {f.tag for f in rows}-self.decks
        for c in old:
            if c.kind == 'TEXT' and c.eligible and ('추정' in c.method or getattr(c,'stroke',False)):
                if not any(re.search('ENGRAV|각인',w) for t in c.tags for w in self.words[t]):
                    _preserve(c,'단독 홈 또는 Blind Pocket 가능성')
        outer, internal, extra = self.loops(walls,old)
        # A shoulder can split one through passage into two sets of walls.
        # Use a single identity for its upper and lower segments.
        for opening in extra:
            if opening.through:
                tags = set(opening.tags) & walls
                if tags and not tags & outer:
                    self.snap.opening_walls.update(dict.fromkeys(tags,min(tags)))
        # The old axis-aligned cavity fallback can absorb a small rectangular
        # window into a generic HOLE. Replace that classification, not its heal.
        # Keep the stock R candidates until we know whether this particular
        # opening will actually be filled. A large retained window may have
        # a much smaller removable radius.
        clean = [c for c in old if c.kind == 'BLEND' or (c.kind != 'HOLE' and self.mode != 'Closed')
                 or not internal.intersection(c.tags)]
        holes = [c for c in clean if c.kind == 'HOLE']+extra
        evidence = defaultdict(list)
        for c in holes:
            if getattr(c,'panel_loop',False):
                continue
            caps = self.outside(set(c.tags))
            c.through = bool(caps and caps<=self.decks and self.through(caps))
            c.round_bore = self.round_profile(c)
            c.method += ' · '+('패널 관통' if c.through else '막힌 홀 또는 측면 홀')
            if (self.mode == 'Fasteners' and c.eligible and c.through and c.round_bore and
                    all(parallel(self.n,self.table[t].direction) for t in c.tags if self.table[t].kind == CYL)
                    and not self.border_locked(c.tags)
                    and not set(c.tags) & outer and outer):
                evidence[round(c.size,4)].append(c)
        for group in evidence.values():
            points = [(dot(self.u,c.center),dot(self.v,c.center)) for c in group]
            for i in bolt_pattern(points):
                self.confirmed.update(self.id[t] for t in group[i].tags)
        filling, by_wall = set(), {}
        for c in holes:
            tags = set(c.tags)
            words = ' '.join(w for t in tags for w in self.words[t])
            selected = bool(tags & self.manual)
            is_drill = getattr(c, 'round_bore', False)
            # Side bores join the external wall graph. Only a fully recognised
            # round drill can use the optional extended scope, never a notch.
            extended = self.mode in ('AllDrills','Closed') and is_drill and c.eligible
            legacy = self.mode == 'Closed' and not getattr(c,'panel_loop',False) and c.eligible
            key = self.window_key(c)
            protected = self.border_locked(tags)
            if protected:
                _preserve(c,'보호 면 또는 장착·열전달 인터페이스')
            elif key in self.retain_windows and c.eligible:
                _preserve(c,'블렌드 제거 전 유지한 개구부')
            elif (not outer or tags & outer) and not (extended or legacy):
                _preserve(c,'외곽 또는 경계 미확정')
            elif self.runner.d <= 0:
                _preserve(c,'홀 처리 해제')
            elif selected and (getattr(c,'panel_loop',False) or is_drill) and c.reason in ('','설정 상한 초과'):
                c.eligible, c.reason = True, ''
                c.method += ' · 사용자 제거 지정'
            elif self.mode == 'Closed' and not is_drill:
                # An internally connected cavity is already complete. Do not
                # ask NX's cylinder recognizer to pick only the round portion.
                c.panel_loop = c.complex_bore = True
                if legacy:
                    c.method += ' · 기존 NX ASSY 닫힌 홀 판정'
            elif not is_drill:
                _preserve(c,'비체결 개구부 · 직접 지정 필요')
            elif not c.eligible:
                # Retain the original size / topology rejection as reported.
                pass
            elif self.remaining_seat(c):
                c.method += ' · 승인한 카운터보어의 잔여 자리'
            elif not c.through and not extended:
                _preserve(c,'Blind Pocket 또는 막힌 홀')
            elif FASTENER_FACE.search(words):
                c.method += ' · 체결 표기'
            elif self.mode != 'Fasteners':
                c.method += ' · 기존 원형 홀 판정 · 표기와 배열 무관'
            elif any(self.id[t] in self.confirmed for t in tags):
                c.method += ' · 동일 지름 등간격·직사각 관통 홀 배열'
            else:
                _preserve(c,'체결 근거 미확정 · 직접 지정 필요')
            if not c.eligible:
                c.preserved = True
                lands = set() if protected or tags & outer else self.shallow_lands(c)
                # A complete cylindrical hole in a side landing belongs
                # to the exterior wall graph when the main frame is tilted
                # away from its axis. Preserve the hole and permit the land.
                side_bore = (key is not None and key[1]=='round' and key[3] and
                             all(self.table[t].kind==CYL for t in tags))
                if key is not None and (not tags & outer or side_bore):
                    self.snap.panel_windows[key] += 1
                    if self.first:
                        self.retain_windows.add(key)
                    if not protected and not lands:
                        # The existing support may be extended while its
                        # through walls, or the walls and bottom of a deep
                        # blind bore, must survive. Include new windows
                        # exposed by the hole/blend cleanup as well.
                        if key[3] or self.mode=='Closed' or c.size>self.runner.d+EPS:
                            for t in tags:
                                by_wall[t] = (key,tags)
                        if key[1]=='round' and self.runner.r>0:
                            clean.extend(self.rim_blends(c))
                if lands:
                    c.reason += ' · 평면 단차로 검사'
                    continue
                self.locked.update(tags if side_bore else tags-outer)
            else:
                filling.update(tags)
        clean = self.join_rim_corners(clean,by_wall)
        for c in clean:
            if c.kind != 'HOLE':
                tags = set(c.tags)
                if self.border_locked(tags):
                    _preserve(c,'보호 면 또는 장착·열전달 인터페이스')
                elif c.kind == 'BLEND' and tags & filling:
                    _preserve(c,'홀 메우기에 포함된 블렌드')
                elif tags & self.locked:
                    window = by_wall.get(c.tags[0]) if c.kind=='BLEND' else None
                    if window and tags <= window[1] and self.snap.panel_windows[window[0]] == 1:
                        c.window_key = window[0]
                        c.window_trims = (tags | self.outside(tags)) & window[1]
                        c.method += ' · 개구부 유지 · 내부 블렌드만 제거'
                    else:
                        _preserve(c,'보호 면 또는 유지 개구부')
        return clean+extra

    def steps(self, body, rows, cleanup):
        limit = self.runner.step_mm
        if limit<=0:
            return []
        # Scan same-facing supports throughout this solid. Relax orientation
        # only when both faces belong to separate through openings.
        normals,points = planar_step_faces(self.runner,self.snap,rows,self.normals,self.vertices)
        self.snap.step_normals.update(normals)
        self.snap.step_points.update(points)
        choices = set(normals)-self.explicit
        # Do not advertise a second operation on a face scheduled for removal
        # in the initial inspection. The final scan ALWAYS includes these faces.
        if not self.runner.in_level:
            choices.difference_update(t for c in cleanup if c.eligible for t in c.tags)
        openings = self.snap.opening_walls
        # Classify through walls independently from the bore-removal mode.
        # Removing only the two principal skin groups from the adjacency
        # graph keeps internal ledges in each aperture's connected component.
        # Thus a wall above a counterbore shelf is not lost to the hole filter.
        frame = self.step_frame
        if any(f.kind!=PLANE and f.tag in normals for f in rows):
            flat_frame = plane_groups(normals,normals,self.table,self.links,self.area,
                                      self.snap.step_trim.get,self.directions,points)
            if flat_frame is not None:
                frame = flat_frame
        if frame is not None:
            self.n,self.u,self.v,low,high,_ = frame
            caps = {t for t in normals if parallel(self.n,normals[t])}
            self.sign = {t:(1 if dot(self.n,normals[t])>0 else -1) for t in caps}
            tags = {f.tag for f in rows}
            if not any(t in openings for t in normals):
                self.mark_through_walls(components(tags-caps,self.links,lambda a,b: True))
            groups = []
            for group in components(tags-low-high,self.links,lambda a,b: True):
                rim = self.outside(group)
                if rim & low and rim & high:
                    groups.append(group)
            if len(groups)>1:
                outer = max(groups,key=lambda g:sum(x*x for x in self.extents(g)))
                for group in groups:
                    if group==outer:
                        continue
                    sides = group-caps
                    known = {openings[t] for t in sides if t in openings}
                    if sides and len(known)<=1:
                        identity = next(iter(known)) if known else min(sides)
                        openings.update(dict.fromkeys(sides,identity))
        levels = []
        stats = {}
        walls = {t:openings[t] for t in choices if t in openings and self.snap.step_trim[t]}
        audit = Counter()
        audit['windows'] = len({openings[f.tag] for f in rows if f.tag in openings})
        audit['usable'] = len(set(walls.values()))
        if audit['usable']>=2:
            for base,offsets in opening_step_groups(walls,normals,points,self.snap.step_trim.get,
                    self.n,limit,self.id,self.area,audit):
                pulse(self.report,'서로 다른 개구부 내벽의 연장 평면 수직거리 검사')
                levels.append(self.step_target(base,offsets))
            audit['pairs'] = sum(len(c.floors) for c in levels)
            audit['reverse'] = sum(len(c.floors) for c in levels if c.reverse)
        self.snap.opening_stats[body] = audit
        for base,offsets in outer_step_groups(choices,normals,points,limit,self.id,stats,
                                             vertices=self.snap.step_trim.get):
            pulse(self.report,'같은 바디 전체 평면 수직거리 검사')
            # The dedicated pass owns both normal orientations. Do not let
            # the generic highest-support rule undo an opening alignment.
            local = {t:d for t,d in offsets.items() if not
                     (base in walls and t in walls and walls[t]!=walls[base])}
            if local:
                levels.append(self.step_target(base,local))
        self.snap.step_stats[body] = (len(rows),sum(f.kind==PLANE for f in rows),
            len(normals)-sum(f.kind==PLANE for f in rows),len(normals)-len(choices),
            stats.get('closest'),sum(len(c.floors) for c in levels),stats.get('trim_rejected',0))
        return levels

    def single_land(self, group, face_id):
        matches = [t for t in group.offsets if self.id[t]==face_id]
        if len(matches)!=1:
            return None
        t = matches[0]
        return self.step_target(group.base,{t:group.offsets[t]})

    def alternate_plane(self,c):
        # Retry only after an unsuccessful edit and fresh tag acquisition.
        # The opposite projection must pass the same 10 mm test independently.
        if not c.remote or len(c.floors)!=1:
            return None
        base = c.floors[0]
        s = self.snap
        axis = scaled(s.step_normals[base],-1. if c.reverse else 1.)
        gap,lo,hi = step_projection(c.base,axis,s.step_points[base],s.step_points,s.step_trim.get)
        if ((lo<=EPS and hi>=-EPS) or abs(gap)<=EPS or
                max(abs(gap),abs(lo),abs(hi))>self.runner.step_mm+1.e-7):
            return None
        return self.step_target(base,{c.base:gap})

    def step_connections(self, base, offsets, ranges):
        """Find short transition paths to a local copy of the datum plane.

        A diagonal window can have a chamfer, several trimmed patches, or
        a square step between parallel walls. Follow only faces confined to
        the height band. A shared panel skin is not a transition surface.
        No path is required for ordinary disconnected Replace Face calls.
        """
        normals,points = self.snap.step_normals,self.snap.step_points
        axis,origin = normals[base],points[base]
        depth = max(high for _,low,high in ranges.values())
        floors = set(offsets)
        references = {base}
        seen = self.explicit | floors | references
        transition = set()
        queue = list(floors)
        while queue:
            t = queue.pop()
            for w in self.links[t]-seen:
                seen.add(w)
                face = self.table[w]
                if w in normals:
                    if step_on_tool(normals[w],points[w],axis,origin):
                        references.add(w)
                        continue
                    if step_parallel(normals[w],axis) or step_parallel(normals[w],scaled(axis,-1)):
                        continue
                    trim = self.snap.step_trim[w]
                elif face.kind==CYL and face.span and parallel(unit(face.direction),axis):
                    trim = self.vertices(w)
                else:
                    continue
                if not trim:
                    continue
                levels = [dot(axis,delta(origin,p)) for p in trim]
                lo,hi = min(levels),max(levels)
                if lo<-.001 or hi>depth+.001 or hi-lo<=EPS:
                    continue
                transition.add(w)
                queue.append(w)

        # Select the shortest links back to a real coplanar wall. Multiple
        # shortest paths cover a riser split into several side-by-side faces.
        distance = {t:0 for t in references}
        todo = collections.deque(sorted(references))
        allowed = transition | floors
        links = defaultdict(set)
        while todo:
            source = todo.popleft()
            for other in self.links[source] & allowed:
                if other not in distance:
                    distance[other] = distance[source]+1
                    todo.append(other)
                if distance[other]==distance[source]+1:
                    links[other].add(source)
        joining,anchors = set(),{}
        for floor in floors.intersection(distance):
            path = [floor]
            visited = set()
            while path:
                step = path.pop()
                if step in visited:
                    continue
                visited.add(step)
                path.extend(links[step])
            joining.update(transition & visited)
            nearest = min(references & visited,key=lambda t:(self.id[t],t))
            anchors[floor] = points[nearest]
        return joining,anchors

    def step_target(self, base, offsets):
        normals,points = self.snap.step_normals,self.snap.step_points
        floors = set(offsets)
        reverse = dot(normals[base],normals[min(floors)])<0
        axis = scaled(normals[base],-1.) if reverse else normals[base]
        outer = dot(axis,points[base])
        windows = self.snap.opening_walls
        remote = base in windows and all(t in windows and windows[base]!=windows[t] for t in floors)
        if (reverse or min(offsets.values())<0) and not remote:
            raise ValueError('서로 다른 개구부 내벽만 반대 방향으로 교체할 수 있습니다.')
        ranges = {t:step_projection(t,axis,points[base],points,self.snap.step_trim.get) for t in floors}
        joining,anchors = (set(),{}) if remote else self.step_connections(base,offsets,ranges)
        adjacent = floors <= set(anchors)
        chosen = floors | (joining if adjacent else set())
        depth = max(map(abs,offsets.values()))
        mode = '인접 단차' if adjacent else '바디 내 평행면'
        if remote:
            mode = '개구부 간 평면 · '+('반대 법선' if reverse else '같은 법선')
        c = Candidate('LEVEL',[self.table[t] for t in chosen],depth,self.runner.step_mm,
                      'Replace Face · %s · 기준 %s · 대상 %d면 · 수직거리 %.6g mm'%
                      (mode,self.id[base],len(floors),depth))
        c.profile = c.relief = 'STEPDOWN'
        c.axis,c.base_z,c.base = axis,outer,base
        c.reverse,c.remote = reverse,remote
        c.floors,c.offsets = tuple(sorted(floors)),offsets
        c.adjacent = adjacent
        c.residual = {}
        c.in_plane = {}
        if remote:
            for t in floors:
                d = delta(points[t],points[base])
                c.in_plane[t] = math.sqrt(sum((x+axis[i]*offsets[t])**2 for i,x in enumerate(d)))
        # Delete+Heal does not specify a destination plane. At a curved cut
        # boundary it may extend a spline instead of the datum. Keep both NX
        # Replace Face routes available, including the connector retry.
        c.healable = adjacent and not any(self.table[w].kind in (20,43) and w not in normals
                                          for w in self.outside(chosen))
        c.connected_anchors = anchors
        c.connector_signatures = {face_signature(f.kind,f.bounds,f.radius)
                                  for f in (self.table[t] for t in joining)}
        c.gap_ranges = ranges
        c.angles = {t:math.degrees(math.acos(max(-1.,min(1.,dot(axis,normals[t]))))) for t in floors}
        try:
            c.volume_delta = sum(self.area(t)*d for t,d in offsets.items())
        except Exception:
            c.volume_delta = None
        c.landings = [(self.table[t].bounds,delta(points[t],scaled(axis,-offsets[t]))) for t in c.floors]
        c.cap_box,c.center = c.landings[0]
        c.key = (c.body,'PANEL_STEP',tuple(sorted(self.id[t] for t in floors)),
                 self.id[base],round(outer,5))
        return c

    def window_ring(self, selected):
        """A stepped through-window may have one shared annular shoulder.

        Its full width exceeds the step height. Never treat it as an
        individual riser. Require two closed wall loops, paired one-to-one,
        before healing the entire shoulder and the recessed walls together.
        """
        if selected.remote:
            return None
        moves = {t:c for c in self.snap.candidates if c.kind=='LEVEL' and c.eligible and not c.remote
                 for t in c.floors}
        def closed(loop):
            seen,stack = set(),[min(loop)]
            while stack:
                t = stack.pop()
                if t in seen:
                    continue
                neighbors = self.links[t] & loop
                if len(neighbors)!=2:
                    return False
                seen.add(t)
                stack.extend(neighbors-seen)
            return seen==loop
        for t in selected.floors:
            for w in sorted((self.links[t]&self.links[selected.base])-self.explicit):
                rim = self.links[w]
                if w not in self.snap.step_normals or len(rim)<6 or rim & self.explicit:
                    continue
                lower = {q for q in rim if q in moves and moves[q].base in rim}
                upper = {moves[q].base for q in lower}
                if (t not in lower or len(lower)!=len(upper) or lower & upper or
                        lower|upper!=rim or not closed(lower) or not closed(upper)):
                    continue
                if any(abs(dot(self.snap.step_normals[w],self.snap.step_normals[q]))>.02 for q in rim):
                    continue
                # Keep the datum walls. Check each new wall against its own
                # plane and both anchors, including the thickness direction.
                members = []
                shelf = self.table[w]
                for q in sorted(lower):
                    group = moves[q]
                    child = self.step_target(group.base,{q:group.offsets[q]})
                    child.connected_anchors[q] = self.snap.step_points[group.base]
                    child.connector_signatures.add(face_signature(shelf.kind,shelf.bounds,shelf.radius))
                    members.append(child)
                result = Candidate('LEVEL',[self.table[q] for q in lower]+[shelf],
                    max(c.size for c in members),self.runner.step_mm,
                    '개구부 공통 턱 · 대상 %d면 · 기준 '%len(members)+
                    ','.join(self.id[c.base] for c in members))
                result.profile = result.relief = 'STEPDOWN'
                result.ring_moves = members
                return result
        return None


class Runner(_stock_runner):
    def __init__(self, session, part, model, job, report):
        self.panel = PanelPolicy(job,report)
        if not self.panel.panel_rules:
            # Disable both the initial step classification and the final pass.
            # Leave shared settings intact for the next assembly member.
            job = dict(job,step_mm=0.)
        self.level_revision = -1
        self.in_level = False
        # The reusable stock planner uses its radius argument both as an
        # enable flag and as an upper bound. Infinity is local to the in-memory
        # planner and never reaches job JSON, reports or the Delete Face API.
        _stock_runner.__init__(self,session,part,model,dict(job,blend_mm=math.inf),report)

    def replace_level(self, key, face_id=None, heal=False, swap=False):
        # Reacquire after each rollback, even when the failed feature did
        # nothing. NX can issue new tags to every face of the active solid.
        detail = 'NX Replace Face API를 사용할 수 없습니다.'
        for api,make in (('nx',getattr(self.part.Features,'CreateReplaceFaceBuilder',None)),
                         ('uf',getattr(self.model,'CreateReplaceFace',None)),
                         ('offset',getattr(self.model,'CreateFaceOffset',None)),
                         ('managed_offset',getattr(self.part.Features,'CreateOffsetFaceBuilder',None)),('heal',True)):
            if (api=='heal')!=heal or (not heal and not callable(make)):
                continue
            for include_walls in ([True] if api=='heal' else [False,True]):
                matches = self.now.by_key.get(key,[])
                if len(matches)!=1 or not matches[0].eligible:
                    return False,'교체할 면과 기준면을 다시 확인할 수 없습니다.'
                c = matches[0] if face_id is None else self.panel.single_land(matches[0],face_id)
                if swap and c is not None:
                    c = self.panel.alternate_plane(c)
                if c is None or not c.eligible:
                    return False,'개별 단차면을 다시 확인할 수 없습니다.'
                if api in ('offset','managed_offset') and (not c.remote or len(c.floors)!=1 or include_walls or
                                      c.angles[c.floors[0]]>1.e-5):
                    continue
                if include_walls and (not c.adjacent or len(c.floors)==len(c.tags)):
                    continue
                if api=='heal' and not c.healable:
                    return False,'인접 곡면 경계 · Replace Face 실패 후 임의 곡면 연장 방지'
                title = {'nx':'Replace Face','uf':'UF Replace Face','offset':'UF Offset Face','managed_offset':'Offset Face','heal':'Delete Face + Heal'}[api]
                if swap:
                    title += ' · 기준면과 대상면 교환'
                if face_id is not None:
                    title += ' · 개별 면'
                if include_walls:
                    title += ' · 연결 단차벽 포함'
                ok,detail = self.attempt([c],(api,include_walls))
                if ok:
                    self.revision += 1
                    if c.remote:
                        for t in c.floors:
                            self.report.row('개구부 평면 정렬 결과',
                                '%s · 기준 %s · 대상 %s · 연장 평면 수직거리 %.9g → %.6f mm · 두 창 분리 유지'%(
                                title,c.base,t,abs(c.offsets[t]),c.residual[t]),c)
                    self.record(c,'처리',title+(' · '+detail if detail else ''))
                    if detail:
                        self.count['warn']+=1
                    return True,detail
                self.report.row('단차 교체 복구',title+' · '+detail,c)
        return False,detail

    def level_pass(self):
        if not self.panel.panel_rules:
            return
        if self.step_mm<=0:
            self.report.row('단차 처리 결과','단차 최대 높이 0 mm · 교체 꺼짐')
            return
        if self.level_revision==self.revision:
            return
        # Only this fresh post-cleanup snapshot drives Replace Face. Do not
        # reuse candidates of the original part or a partially healed state.
        self.in_level = True
        self.now = self.snapshot('홀·블렌드 정리 후 단차면 재검사')
        for body,data in sorted(self.now.step_stats.items()):
            total,flat,sampled,ignored,closest,moving,rejected = data
            self.report.row('단차 평면 검사','Body %s · 전체 %d면 · 평면 %d · 평탄 곡면 %d · 직접 보호 %d · '
                            '같은 방향 %.4g° 이내 · 최소 간격 %s · 교체 대상 %d면 · 모서리 교차·한도 초과 %d건' %
                            (body,total,flat,sampled,ignored,STEP_ANGLE_DEG,
                             '없음' if closest is None else '%.7g mm'%closest,moving,rejected))
        for body,audit in sorted(self.now.opening_stats.items()):
            self.report.row('개구부 간 평면 검사','Body %s · 관통 개구부 %d개 · 내벽 비교 가능 %d개 · 면내 거리 제한 없음 · '
                            '대상 %d쌍 (반대 법선 %d쌍) · 창 합침 방지 %d방향 · 모서리 범위 제외 %d방향'%
                            (body,audit['windows'],audit['usable'],audit['pairs'],audit['reverse'],audit['contact'],audit['trim']))
        count = sum(c.kind=='LEVEL' and c.eligible for c in self.now.candidates)
        self.report.row('단차 재검사','Replace Face · 같은 바디 · 수직거리 ≤ %g mm · %d그룹'%
                        (self.step_mm,count))
        attempted = set()
        before = self.count['LEVEL']
        failed = self.count['fail']
        while True:
            candidate = next((c for c in self.now.candidates if c.kind=='LEVEL' and
                              c.eligible and c.key not in attempted),None)
            if candidate is None:
                break
            key = candidate.key
            attempted.add(key)
            singles = sorted(self.panel.id[t] for t in candidate.floors)
            mode = ('개구부 간 '+('반대 법선' if candidate.reverse else '같은 법선')+' · ') if candidate.remote else ''
            self.report.row('단차 교체 시도',mode+'기준 태그 %s · 대상 태그 및 수직거리 '%candidate.base+
                           ' / '.join('%s (%.7g mm · %.5g° · 모서리 %.7g~%.7g mm)'%
                                (t,candidate.offsets[t],candidate.angles[t],candidate.gap_ranges[t][1],
                                 candidate.gap_ranges[t][2]) for t in candidate.floors)+
                           ' · 연결벽 %d면'%len(candidate.connector_signatures),candidate)
            if candidate.remote:
                for t in candidate.floors:
                    self.report.row('개구부 연장 평면 검사',
                        '기준 %s · 대상 %s · 면내 대표점 간격 %.6g mm (제한 없음) · 연장 평면 수직거리 %.9g mm · 한도 %.9g mm'%(
                        candidate.base,t,candidate.in_plane[t],abs(candidate.offsets[t]),self.step_mm),candidate)
            ok,detail = self.replace_level(key)
            # A collector can reject mixed or disconnected terraces. Try
            # one floor at a time until an edit succeeds, then re-plan the
            # entire remaining solid, including the previously rejected set.
            if (not ok and len(singles)>1 and
                    (callable(getattr(self.part.Features,'CreateReplaceFaceBuilder',None))
                     or callable(getattr(self.model,'CreateReplaceFace',None)))):
                for fid in singles:
                    ok,detail = self.replace_level(key,fid)
                    if ok:
                        break
            if not ok and candidate.remote:
                for fid in (singles if len(singles)>1 else [None]):
                    current = self.now.by_key.get(key,[])
                    if len(current)!=1:
                        break
                    one = current[0] if fid is None else self.panel.single_land(current[0],fid)
                    if one is not None and self.panel.alternate_plane(one) is not None:
                        ok,detail = self.replace_level(key,fid,swap=True)
                        if ok:
                            break
            # Only a real continuous terrace is eligible for the legacy
            # Heal fallback, after both Replace APIs and individual attempts.
            if not ok and candidate.adjacent:
                ok,detail = self.replace_level(key,heal=True)
            # A disconnected member must not prevent a connected window
            # from being healed with its own transition faces.
            if not ok and len(singles)>1 and candidate.connected_anchors and not candidate.adjacent:
                for fid in singles:
                    ok,detail = self.replace_level(key,fid,heal=True)
                    if ok:
                        break
            if not ok:
                matches = self.now.by_key.get(key,[])
                ring = self.panel.window_ring(matches[0]) if len(matches)==1 else None
                if ring is not None:
                    self.report.row('개구부 공통 턱 재시도','Delete Face + Heal',ring)
                    ok,detail = self.attempt([ring],('heal',True))
                    if ok:
                        self.revision += 1
                        self.record(ring,'처리','개구부 공통 턱 · Delete Face + Heal · '+detail)
                        if detail:
                            self.count['warn']+=1
                    else:
                        self.report.row('단차 교체 복구',detail,ring)
            if not ok:
                self.record(candidate,'실패',detail)
        self.level_revision = self.revision
        remaining = sum(len(c.floors) for c in self.now.candidates if c.kind=='LEVEL' and c.eligible)
        self.report.row('단차 처리 결과','교체 완료 %d그룹 · 실패 %d그룹 · 남은 후보 %d면 · 이상화 PRT 저장 전 검사'%(
                        self.count['LEVEL']-before,self.count['fail']-failed,remaining))

    def apply_batch(self, proposed, final_hole=False):
        if proposed and proposed[0].kind=='LEVEL':
            # The original planner schedules LEVEL before TEXT/HOLE/BLEND.
            # Execute only at the final cleanup hook below, including when
            # no original landing was visible before a fillet was removed.
            return
        return _stock_runner.apply_batch(self,proposed,final_hole)

    def final_holes(self):
        if self.d>0:
            _stock_runner.final_holes(self)
        self.level_pass()

    def split_counterbore(self, c):
        if not c.eligible or getattr(c, 'profile', '') != 'CBORE':
            raise ValueError('카운터보어 메우기 대상이 아닙니다.')
        walls = [f for f in self.now.rows if f.tag in c.tags and f.kind == CYL]
        if len(walls) != 2:
            raise ValueError('카운터보어 내·외경 확인 불가')
        self.panel.seat = max(walls, key=lambda f: f.radius)
        try:
            return _stock_runner.split_counterbore(self,c)
        finally:
            self.panel.seat = None

    def snapshot(self, stage='후보 검사', allow_stop=True):
        # Disable the stock largest-face rule. It can shave the high landing.
        snap = Snapshot(self.part,self.model,self.factor,self.d,self.r,self.depth,self.mode,
                        report=self.report if allow_stop else None,preview=self.preview,
                        stage=stage,step_mm=0.)
        self.panel.apply(self,snap)
        return snap
