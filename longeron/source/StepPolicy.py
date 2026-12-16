# -*- coding: utf-8 -*-
"""Longeron-only recessed step recognition. All distances here are in mm."""
from collections import Counter, deque
from contextlib import contextmanager
from functools import partial
import math


@contextmanager
def installed(j, request):
    """Keep the authenticated options alive across load_job and child parts."""
    mode = request.get('step_policy', 'strict')
    curved = request.get('curved_outer', False)
    free = request.get('step_unlimited', False)
    limit = request.get('step_mm', 0.)
    if (mode not in ('strict', 'relaxed', 'unlimited') or type(curved) is not bool
            or type(free) is not bool or (mode == 'strict' and curved)
            or (free and (mode != 'unlimited' or limit != 1.e300))):
        raise ValueError('단차 감지 설정을 확인하세요.')
    if mode == 'strict' or limit <= 0:
        yield
        return
    original, reporter, verify = j.step_candidates, j.Report, j.check_edit

    class RailReport(reporter):
        def row(self, state, msg='', c=None):
            if state == '단차 기준':
                msg = '연결 라이저 병합 · %s · %s · 바깥면 곡면 %s' % (
                    '면 수 제한 없음' if mode == 'unlimited' else '벽면·바닥 인접면 각각 최대 128개',
                    '높이 제한 없음' if free else '높이 ≤ %g mm' % limit,
                    '허용' if curved else '제외')
            return super().row(state, msg, c)

    def check(before, after, targets):
        verify(before, after, targets)
        # The original verifier already checks cylinder geometry, volume,
        # floor removal and extension of the datum. Do not lose other curved
        # exterior faces during Heal, even if NX reassigns their tags.
        kinds = {k for c in targets for k in getattr(c, 'rail_curves', ())}
        if kinds:
            def inventory(rows):
                return Counter((f.body, f.kind) for f in rows if (f.body, f.kind) in kinds)
            if inventory(before.rows) - inventory(after.rows):
                raise ValueError('단차 주변 바깥 곡면이 소실되어 실행 취소')

    try:
        j.step_candidates = partial(candidates, j, mode, curved)
        j.Report, j.check_edit = RailReport, check
        yield
    finally:
        j.step_candidates, j.Report, j.check_edit = original, reporter, verify


class _Skip(Exception):
    pass


def candidates(j, policy, curved, rows, table, links, limit, area, vertices, normal_at, marked, report):
    """Grow upward from each possible floor, never from a larger-area assumption.

    Each connected wall must join both levels. A side extending below the floor
    is an exterior boundary, never part of the Delete Face selection.
    """
    if limit <= 0 or area is None:
        return []
    if policy == 'strict':
        return j.step_candidates(rows, table, links, limit, area, vertices, normal_at, marked, report)
    cap_count = 128 if policy == 'relaxed' else None
    tol = .01  # NX trimming/vertex tolerance only; not added to a user height limit.
    eps = j.EPS
    normals, points, areas, rejected = {}, {}, {}, Counter()
    notes = []
    out = []
    # Do not bridge a missing fragment by walking around an adjacent wall.
    # Edges are body-local; an occurrence or another solid is never a mate.
    incidence = Counter((f.body, edge) for f in rows for edge in set(f.edges))

    def normal(f):
        if f.tag not in normals:
            n = j.scaled(j.unit(f.direction), -1 if f.sign < 0 else 1)
            n = j.unit(normal_at(f, n) if normal_at else n)
            if j.dot(n, n) < .99:
                raise _Skip('법선 미확인')
            normals[f.tag] = n
        return normals[f.tag]

    def measure(f):
        if f.tag not in areas:
            a = area(f)
            if not math.isfinite(a) or a <= 0:
                raise _Skip('면적 미확인')
            areas[f.tag] = a
        return areas[f.tag]

    def project(f, axis, origin):
        k = max(range(3), key=lambda a: abs(axis[a]))
        if abs(axis[k]) > 1.-1.e-14:
            v = [axis[k]*f.bounds[k], axis[k]*f.bounds[k+3]]
        else:
            if f.tag not in points:
                points[f.tag] = tuple(vertices(f)) if vertices else ()
            v = [j.dot(axis, p) for p in points[f.tag]]
        if not v or not all(math.isfinite(x) for x in v):
            raise _Skip('벽면 높이 미확인')
        return min(v)-origin, max(v)-origin

    def detect(floor):
        if cap_count and len(links[floor.tag]) > cap_count:
            raise _Skip('바닥 인접면 수 초과')
        axis = normal(floor)
        z = j.dot(axis, floor.point)
        seen, walls, bases, outer = {floor.tag}, {}, {}, set()
        todo = deque([floor.tag])
        while todo:
            tag = todo.popleft()
            if len(walls) and len(walls) % 128 == 0:
                j.pulse(report, '분할 라이저 연결 확인', len(walls), len(rows), '면')
            for t in sorted(links[tag]):
                if t in seen:
                    continue
                seen.add(t)
                f = table[t]
                if f.body != floor.body or t in marked:
                    raise _Skip('다른 바디 또는 예약 면')
                if f.kind == j.PLANE:
                    if j.parallel(f.direction, axis):
                        h = j.dot(axis, j.delta(f.point, floor.point))
                        if tag == floor.tag or h <= eps or j.dot(normal(f), axis) < .999999:
                            raise _Skip('기준면 방향 또는 위치 불일치')
                        if h > limit+1.e-7:
                            raise _Skip('높이 상한 초과')
                        bases[t] = h
                        continue
                    if abs(j.dot(j.unit(f.direction), axis)) > 1.e-4:
                        raise _Skip('경사 또는 별도 플랜지')
                lo, hi = project(f, axis, z)
                coaxial = f.kind == j.CYL and j.parallel(f.direction, axis)
                # A full revolution is a hole/outer wall, not a riser. A
                # partial cylindrical riser can be the corner of a pocket.
                arc = (coaxial and f.span and j.ANGLE_EPS < f.span < j.TAU-j.ANGLE_EPS
                       and f.radius > eps and not f.blend_radius)
                if lo < -tol or hi <= eps or (f.kind != j.PLANE and not arc):
                    if f.kind != j.PLANE and not (coaxial and f.sign < 0):
                        if not curved or lo >= -eps or hi < -tol:
                            raise _Skip('바깥 곡면')
                    outer.add(t)
                    continue
                if hi > limit+tol:
                    raise _Skip('높이 상한 초과')
                if hi-lo <= eps:
                    raise _Skip('벽면 높이 미확인')
                if f.kind == j.PLANE and any(incidence[f.body, e] != 2 for e in f.edges):
                    raise _Skip('라이저 열린 모서리')
                walls[t] = (lo, hi)
                if cap_count and len(walls) > cap_count:
                    raise _Skip('라이저 면 수 초과')
                todo.append(t)
        if not walls or not bases:
            return None
        h = max(bases.values())
        if h-min(bases.values()) > eps:
            raise _Skip('기준 높이 여러 개')
        if any(lo < -tol or hi > h+tol for lo, hi in walls.values()):
            raise _Skip('라이저 범위 초과')

        # Check every branch independently. A height range from unrelated,
        # disconnected faces must never qualify as a continuous wall.
        def reach(start, upward):
            reached = set()
            stack = list(start)
            while stack:
                cur = stack.pop()
                edge = (walls[cur] if cur in walls else ((0., 0.) if upward else (h, h)))
                for t in links[cur]:
                    if t in reached or t not in walls:
                        continue
                    interval = walls[t]
                    if interval[0] > edge[1]+tol or edge[0] > interval[1]+tol:
                        continue
                    reached.add(t)
                    stack.append(t)
            return reached
        if reach([floor.tag], True) != walls.keys() or reach(bases, False) != walls.keys():
            raise _Skip('라이저 연결 불연속')
        # An enclosed island inside a larger floor may be a boss or a rib.
        # Open end recesses may legitimately be larger than their datum.
        sa = measure(floor)
        sb = math.fsum(measure(table[t]) for t in bases)
        def surrounded(b):
            return all(floor.bounds[i]-tol <= b[i]-h*axis[i] and
                       b[i+3]-h*axis[i] <= floor.bounds[i+3]+tol for i in range(3))
        if sa > sb and all(surrounded(table[t].bounds) for t in bases):
            raise _Skip('바닥 안쪽 돌출부')
        if not any(table[t].kind == j.PLANE for t in walls) and sa >= sb:
            raise _Skip('원통 돌출부')
        # All terraces are coplanar, including those at opposite ends of a
        # full-width recess. Never pass any terrace or exterior to Delete Face.
        c = j.Candidate('LEVEL', [floor]+[table[t] for t in sorted(walls)], h, limit,
                        '함몰 메우기 · 라이저 %d면 · 기준 %d면 · 높이 %.6g mm · 바닥 %.6g mm²' %
                        (len(walls), len(bases), h, sa))
        c.profile = c.relief = 'STEPDOWN'
        c.base = min(bases)
        c.rail_support = tuple(sorted(set(bases) | outer))
        c.rail_curves = {(floor.body, table[t].kind) for t in outer
                         if table[t].kind not in (j.PLANE, j.CYL)}
        c.cap_box = floor.bounds
        c.center = tuple(p+h*n for p,n in zip(j.midpoint(floor.bounds),axis))
        c.axis, c.base_z, c.volume_delta = axis, z+h, h*sa
        c.key = (floor.body, 'LEVEL', c.profile, tuple(round(v,4) for v in floor.bounds), round(-h,5))
        return c

    for i,f in enumerate(rows):
        if i % 64 == 0:
            j.pulse(report, '다중 라이저 단차 검사', i, len(rows), '면')
        if f.kind != j.PLANE or f.tag in marked or not links[f.tag]:
            continue
        try:
            candidate = detect(f)
            if candidate is not None and candidate.eligible:
                out.append(candidate)
        except j.StopRequested:
            raise
        except _Skip as exc:
            rejected[str(exc)] += 1
        except Exception as exc:
            if not notes:
                notes.append(j.one_line(exc))
    # Do not use the same face in competing edits or consume a shared datum.
    # A rectangular end recess can be reached along two perpendicular axes.
    # A single edit of the same faces and same volume is not a conflict.
    # Keep the shorter normal distance and every protection dependency.
    grouped = {}
    for c in out:
        grouped.setdefault(c.tags, []).append(c)
    out = []
    for group in grouped.values():
        winner = min(group, key=lambda c: (c.size, c.key))
        if not all(math.isclose(c.volume_delta, winner.volume_delta, rel_tol=1.e-6, abs_tol=1.e-5)
                   for c in group):
            rejected['동일 면의 예상 체적 불일치'] += 1
            continue
        winner.rail_support = tuple(sorted({t for c in group for t in c.rail_support}))
        winner.rail_curves = {k for c in group for k in c.rail_curves}
        out.append(winner)
    used = Counter(t for c in out for t in c.tags)
    support = {t for c in out for t in c.rail_support}
    valid = [c for c in out if all(used[t] == 1 and t not in support for t in c.tags)]
    if report:
        if notes:
            report.row('단차 측정 제한', notes[0])
        why = ', '.join('%s %d' % (k, v) for k, v in sorted(rejected.items()))
        report.row('단차 감지', '후보 %d곳 · 중복/충돌 %d곳 · 평면 검사 제외 사유(면 수) %s' %
                   (len(valid), len(out)-len(valid), why or '없음'))
    return valid
