# -*- coding: utf-8 -*-
"""Local Delete Face retries for Longeron. The pinned 3.7 journal stays intact."""
from collections import Counter, defaultdict
import math
import re


_FIXED = re.compile(
    r'(^|[^A-Z])(KEEP|CONTACT|THERM|BOLT|RIB|WEB|FASTENER|INTERFACE|STIFFENER|'
    r'COOLING|MOUNTING|VERTICAL[ _-]*FLANGE|REINFORCEMENT)|방열|열전달|접촉|체결|보강|수직[ ]*플랜지|유지', re.I)
_EDITABLE = re.compile(
    r'(^|[^A-Z])(LIGHT(ENING|[ _-]*WEIGHT(ING)?)?|WEIGHT[ _-]*(REDUCTION|RELIEF|DEPENDENT)|'
    r'POCKET|(ASM|ASSY|ASSEMBLY)[ _-]*STEP)([^A-Z]|$)|경량|조립(용)?[ ]*단차', re.I)


def locked(journal, nx_face):
    """Match Bridge.vb face names and explicit face/body roles. Unknown roles stay."""
    try:
        if _FIXED.search(getattr(nx_face, 'Name', '') or ''):
            return True
        for obj in (nx_face, nx_face.GetBody()):
            try:
                if not obj.HasUserAttribute('LONGERON_ROLE', journal.NXOpen.NXObject.AttributeType.String, -1):
                    continue
                role = obj.GetStringUserAttribute('LONGERON_ROLE', -1)
            except (AttributeError, TypeError):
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
    except Exception:
        # A role lookup error is not permission to edit the face.
        return True


def _signature(j, f):
    """Ignore NX tag churn after Heal and Undo."""
    return (f.body, f.kind, tuple(round(x, 5) for x in f.bounds),
            j.cylinder_id(f) if f.kind == j.CYL else None)


def _same_copy(j, start, now):
    if (not start.bodies or start.bodies != now.bodies or start.sheet_count != now.sheet_count
            or start.volume is None or now.volume is None or start.volume <= 0
            or not math.isclose(start.volume, now.volume, rel_tol=1.e-7, abs_tol=1.e-5)):
        return False
    return Counter(_signature(j, f) for f in start.rows) == Counter(_signature(j, f) for f in now.rows)


def _round_join(j, runner, face, supports, table, near):
    """Accept only a tangential cylinder continuation or a measured round corner.

    The base planner already groups *every* edge-adjacent identified fillet.
    Simply submitting those same candidates as a batch would miss the small
    unlabelled patches joining them on imported or promoted geometry.
    """
    if face.kind in (j.PLANE, j.CONE) or face.blend_radius is not None:
        return None
    limit = runner.r
    if face.kind == j.CYL:
        # Reject bores, slot ends and surfaces with no reliable angular trim.
        if not (face.span and j.ANGLE_EPS < face.span < math.pi - j.ANGLE_EPS
                and j.EPS < face.radius <= limit + 1.e-7):
            return None
        def axial_end(f):
            # Bounds projected onto the cylinder axis enclose its complete
            # axial interval. Trimmed arcs stacked end to end can have 90°
            # each without forming the half-round wall of a slot.
            center = j.dot(j.midpoint(f.bounds), axis)
            span = .5*j.dot(j.extent(f.bounds), tuple(map(abs, axis)))
            return center-span, center+span
        axis = j.unit(face.direction)
        low, high = axial_end(face)
        for other in supports:
            a, b = axial_end(other)
            if (other.kind == j.CYL and j.cylinder_id(other) == j.cylinder_id(face)
                    and other.span and (other.span + face.span < math.pi - j.ANGLE_EPS
                    or abs(high-a) <= j.EPS or abs(b-low) <= j.EPS)
                    and len(set(other.edges).intersection(face.edges)) == 1
                    and j.tangent_fillet(face, [table[t] for t in near[face.tag] | near[other.tag]])):
                return face.radius
        return None

    # Do not infer an arbitrary adjacent spline from its size. A patch must
    # actually bridge two detected fillets with matching bend radii and
    # exhibit that radius at three UV locations. All measurements are in mm.
    if len(supports) < 2:
        return None
    try:
        u0, u1, v0, v1 = runner.model.AskFaceUvMinmax(face.tag)
        radii = []
        for a, b in ((.5, .5), (.35, .6), (.65, .4)):
            props = runner.model.AskFaceProps(face.tag, [u0+a*(u1-u0), v0+b*(v1-v0)])
            radii.append(min(abs(v)*runner.factor for v in props[6] if math.isfinite(v) and abs(v) > 1.e-9))
    except j.StopRequested:
        raise
    except Exception:
        return None
    r = max(radii)
    if (not j.EPS < r <= limit + 1.e-7 or min(radii) < .98*r
            or max(j.extent(face.bounds)) > 4*r + j.EPS):
        return None
    if sum(math.isclose(f.blend_radius or f.radius, r, rel_tol=.02, abs_tol=j.EPS)
           for f in supports) >= 2:
        return r
    return None


def _groups(j, runner, seed):
    """Construct local retries from the current topology, never from saved NX tags."""
    snap = runner.now
    table = {f.tag: f for f in snap.rows if f.body == seed.body}
    edges = defaultdict(set)
    for tag, f in table.items():
        for edge in f.edges:
            edges[edge].add(tag)
    near = defaultdict(set)
    for pair in edges.values():
        if len(pair) == 2:
            a, b = pair
            near[a].add(b)
            near[b].add(a)
    blends, blocked = {}, set()
    for c in snap.candidates:
        if c.body != seed.body:
            continue
        if c.kind == 'BLEND' and c.eligible:
            blends.update((t, c) for t in c.tags)
        else:
            blocked.update(c.tags)
    if blocked.intersection(seed.tags):
        return
    selected = set(seed.tags)
    size = seed.size
    checked = set()
    # At most three neighbouring junctions deep. Stop at a non-manifold
    # edge, a different body, a protected region or an over-limit chain.
    for _ in range(3):
        region = set(selected)
        border = set().union(*(near[t] for t in selected)) - checked - selected - blocked
        for tag in sorted(border):
            checked.add(tag)
            f = table[tag]
            if tag in blends or f.kind in (j.PLANE, j.CONE) or locked(j, snap.refs[tag]):
                continue
            adjacent = [blends[t] for t in near[tag] if t in blends]
            extras = {t for c in adjacent for t in c.tags}
            if not extras.intersection(selected) or extras.intersection(blocked):
                continue
            radius = _round_join(j, runner, f, [table[t] for t in near[tag] if t in blends], table, near)
            if radius is None or len(region | extras) + 1 > len(seed.tags) + 96:
                continue
            region.add(tag)
            region.update(extras)
            size = max([size, radius] + [c.size for c in adjacent])
        if region == selected:
            break
        selected = region
        yield j.Candidate('BLEND', [table[t] for t in selected], size, runner.r, '인접 블렌드와 연결면 동시 제거')

    # A long chain can fail as a whole (e.g. its ends meet different
    # shoulders). Try a connected pair first, then rescan the remainder.
    if len(seed.tags) >= 3:
        members = set(seed.tags)
        pairs = set()
        for tag in sorted(members, key=lambda t: (len(near[t] & members), t)):
            for neighbor in sorted(near[tag] & members):
                key = tuple(sorted((tag, neighbor)))
                if key not in pairs:
                    pairs.add(key)
                    yield j.Candidate('BLEND', [table[t] for t in key], seed.size, runner.r, '인접 블렌드 2면 국부 제거')
                    if len(pairs) == 4:
                        return


def install(journal):
    """Return a scoped Runner class, leaving the journal's module globals alone."""
    j = journal

    class Recovery(j.Runner):
        def __init__(self, *args, **kwargs):
            self._absorbed = set()
            self._remaining = set()
            self._retrying = None
            super().__init__(*args, **kwargs)

        def snapshot(self, stage='후보 검사', allow_stop=True):
            snap = super().snapshot(stage, allow_stop)
            for c in snap.candidates:
                if c.kind == 'BLEND' and c.eligible and any(locked(j, snap.refs[t]) for t in c.tags):
                    c.eligible = False
                    c.reason = '보호면을 포함하는 블렌드'
            if self._retrying is not None and stage == '편집 후 검사':
                # check_edit in the base journal checks cylinders and the
                # candidate key. Also detect an undeleted noncylindrical patch
                # even when Heal has assigned different tags to its faces.
                to_delete = set(self._retrying.tags)
                kept = Counter(_signature(j, f) for f in self.now.rows if f.tag not in to_delete)
                found = Counter(_signature(j, f) for f in snap.rows)
                for f in self.now.rows:
                    if f.tag in to_delete and found[_signature(j, f)] > kept[_signature(j, f)]:
                        raise ValueError('연결 블렌드 일부가 남아 있어 실행 취소')
            return snap

        def defer_or_fail(self, c, detail):
            if c.kind != 'BLEND' or self.preview or not self.r:
                return super().defer_or_fail(c, detail)
            if c.key in self._absorbed and c.key not in self.now.by_key:
                return
            # Both 3.7 Face + Heal and Blend modes failed and were undone.
            # Rebuild each trial, because even Undo can change NX tags.
            attempted = set()
            for _ in range(14):
                matches = self.now.by_key.get(c.key, ())
                if len(matches) != 1 or not matches[0].eligible:
                    break
                seed = matches[0]
                table = {f.tag: f for f in self.now.rows}
                attempt = None
                for group in _groups(j, self, seed):
                    key = frozenset(_signature(j, table[t]) for t in group.tags)
                    for special in (False, True):
                        if (key, special) not in attempted:
                            attempt = (group, special)
                            attempted.add((key, special))
                            break
                    if attempt:
                        break
                if not attempt:
                    break
                group, special = attempt
                affected = [b.key for b in self.now.candidates if b.kind == 'BLEND'
                            and set(b.tags).issubset(group.tags)]
                self.report.row('블렌드 국부 재시도', '공유 모서리 연결 · %d면' % len(group.tags), group)
                self._retrying = group
                try:
                    ok, info = self.attempt([group], special)
                finally:
                    self._retrying = None
                if not ok:
                    detail = detail.split(' | 인접면 재시도')[0] + ' | 인접면 재시도 ' + info
                    continue
                self._absorbed.update(affected)
                self._remaining.update(_signature(j, table[t]) for t in seed.tags if t not in group.tags)
                self.revision += 1
                self.record(group, '처리', group.method + (' / Blend' if special else ' / Face + Heal'))
                if info:
                    self.report.row('경고', info, group)
                    self.count['warn'] += 1
                return
            return super().defer_or_fail(c, detail)

        def process(self, preview):
            status, message = super().process(preview)
            # 3.7 already makes two fresh blend passes. On long chains of
            # local edits, continue only while we can positively identify
            # pending members and every pass reduces the current face count.
            if not preview and self._remaining:
                extra = self.count['BLEND']
                for _ in range(16):
                    todo = {f.tag for f in self.now.rows if _signature(j, f) in self._remaining}
                    candidate = next((c for c in self.now.candidates if c.kind == 'BLEND'
                                      and c.eligible and todo.intersection(c.tags)), None)
                    if candidate is None:
                        break
                    old = len(self.now.rows)
                    self.apply_batch([candidate])
                    if len(self.now.rows) >= old:
                        break
                extra = self.count['BLEND'] - extra
                if extra:
                    self.report.row('인접 블렌드 후속 처리', '%d그룹 · ' % extra + self.now.brief())
                    self.report.row('최종', self.now.brief())
                    message += ' · 잔여 블렌드 추가 %d그룹' % extra
                if any(_signature(j, f) in self._remaining for f in self.now.rows):
                    self.report.row('잔여 블렌드', '일부 국부 블렌드가 남아 있어 형상 확인 필요')
                    message += ' · 잔여 블렌드 확인 필요'
                    status = 'partial'
                if self.count['warn'] or self.count['fail']:
                    status = 'partial'
            # Only a normal return after *all* edits failed and Undo fully
            # restored the staged part may become partial. Never intercept
            # exceptions from NX, rollback, cancellation or saving.
            if (not preview and status == 'error' and self.count['fail'] and not self.revision
                    and _same_copy(j, self.start, self.now)):
                self.report.row('부분 처리', '정리 실패 · 복구된 솔리드 검사 통과 · 후속 분할 검사 계속')
                return 'partial', '정리 실패 · 원형 복구 확인 · ' + message
            return status, message

    return Recovery
