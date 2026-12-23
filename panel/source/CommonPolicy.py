# -*- coding: utf-8 -*-
"""Geometry and intent helpers for NX ASSY-based journals (mm, no NX imports)."""
import hashlib
import math
import re
from collections import defaultdict, Counter


# Explicit contact/interface metadata always wins over a removal preference.
PROTECTED_FACE = re.compile(
    r'KEEP|PROTECT|THERM|MOUNT|CONTACT|INTERFACE|HEAT|COOLING|EQUIP|REINFORC|'
    r'ACCESS|SERVICE|CABLE|LIGHT[ _-]*(?:WEIGHT|EN)|WEIGHT[ _-]*(?:RELIEF|REDUCTION)|STRUCTURAL|'
    r'(?<![A-Z])(?:RIB|WEB|PORT|PIPE|PAD|STIFFENER)(?![A-Z])|'
    r'열전달|방열|접촉|장착|보강|경량|보호|보존|유지|장비|케이블|주요', re.I)
HARDWARE_BODY = re.compile(r'INSERT|WASHER|HARDWARE|HEAT[ _-]*PIPE|REINFORC|'
                           r'인서트|와셔|보강', re.I)
FASTENER_FACE = re.compile(r'BOLT|FASTENER|SCREW|TAPPED|(?<![A-Z])TAP(?![A-Z])|체결|볼트|나사', re.I)


def face_words(face):
    """Read names/attributes where available, including the creating feature."""
    objects = [face]
    try:
        objects.extend(face.GetFeatures())
    except Exception:
        # Imported or promoted faces may have no feature history.
        pass
    words = set()
    for obj in objects:
        try:
            if obj.Name:
                words.add(str(obj.Name).upper())
        except Exception:
            pass
        try:
            for attr in obj.GetUserAttributes():
                for field in ('Title', 'StringValue'):
                    value = getattr(attr, field, '')
                    if value:
                        words.add(str(value).upper())
        except Exception:
            pass
    return words


def face_signature(kind, box, radius):
    # Face tags do not persist across sessions, regeneration, or Promote.
    return (int(kind), tuple(round(v, 4) or 0. for v in box),
            round(radius, 5) if kind == 16 else 0.)


def policy_hash(item):
    return hashlib.sha256(str(item).encode('utf-8')).hexdigest()[:10].upper()


def face_selectors(value):
    if not isinstance(value, str):
        raise ValueError('면 선택은 쉼표나 공백으로 구분한 문자열이어야 합니다.')
    return set(re.findall(r'[^\s,;]+', value.upper()))


def face_neighbors(rows):
    edges, adjacency = defaultdict(set), {f.tag: set() for f in rows}
    for f in rows:
        for edge in f.edges:
            edges[f.body, edge].add(f.tag)
    for users in edges.values():
        for tag in users:
            adjacency[tag].update(users - {tag})
    return adjacency


def policy_dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def policy_cross(a, b):
    return tuple(a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3] for i in range(3))


def policy_unit(v):
    d = math.sqrt(policy_dot(v, v))
    if d < 1.e-12:
        raise ValueError('법선 또는 면내 축 길이 오류')
    return tuple(x/d for x in v)


def basis_for(n, directions):
    def flatten(v):
        height = policy_dot(v, n)
        return tuple(x-height*y for x, y in zip(v, n))
    u = max((flatten(v) for v in directions), key=lambda d: policy_dot(d, d), default=(0,0,0))
    if policy_dot(u, u) < 1.e-12:
        k = min(range(3), key=lambda i: abs(n[i]))
        u = flatten(tuple(int(i == k) for i in range(3)))
    u = policy_unit(u)
    return u, policy_unit(policy_cross(n, u))


def plane_groups(planar, normals, faces, adjacency, area, vertices, directions, origins=None):
    """Score opposite coplanar groups in a body-local orthonormal basis.

    Projected intervals are an overlap *estimate*. Boundary loops are recovered
    independently after selection. Flat area and incidence suppress thin walls.
    """
    buckets = defaultdict(lambda: defaultdict(set))
    for tag in planar:
        n = normals[tag]
        i = max(range(3), key=lambda k: abs(n[k]))
        sign = 1 if n[i] >= 0 else -1
        key = tuple(round(x*sign, 6) for x in n)
        origin = faces[tag].point if origins is None else origins[tag]
        buckets[key][sign, round(policy_dot(n, origin)*sign, 4)].add(tag)
    best, result = 0., None
    for key, groups in buckets.items():
        axis = policy_unit(key)
        sides = defaultdict(list)
        major = max(groups.values(), key=lambda tags: sum(area(t) for t in tags))
        u, v = basis_for(axis, (d for t in major for d in directions(t)))
        for (sign, z), tags in groups.items():
            points = [p for t in tags for p in vertices(t)]
            if len(points) < 3:
                continue
            bounds = []
            for w in (u, v):
                values = [policy_dot(p, w) for p in points]
                bounds.append((min(values), max(values)))
            sides[sign].append((z, tags, sum(area(t) for t in tags), bounds,
                                set().union(*(adjacency[t] for t in tags))))
        for z0, lower, a, r, left in sides[-1]:
            for z1, upper, b, s, right in sides[1]:
                h = z1-z0
                if h < 1.e-4 or min(a,b) <= 0.:
                    continue
                overlap = 1.
                for (x0,x1), (y0,y1) in zip(r,s):
                    overlap *= max(0., min(x1,y1)-max(x0,y0))/max(.0001, max(x1,y1)-min(x0,y0))
                score = (min(a,b)*overlap*(1.15 if left & right else 1.) *
                         math.sqrt(min(a,b)/max(a,b))/(1.+h/math.sqrt(min(a,b))))
                if score > best:
                    best = score
                    result = (policy_unit(tuple(x*(-1.) for x in normals[next(iter(lower))])),
                              u, v, lower, upper, h)
    return result


def step_projection(tag, axis, origin, points, vertices):
    """Signed gap at the local anchor and at the trimmed face's vertices."""
    def distance(point):
        return sum((x-y)*z for x,y,z in zip(origin,point,axis))
    center = distance(points[tag])
    samples = [distance(p) for p in vertices(tag)] if vertices else []
    return center,min(samples or [center]),max(samples or [center])


def outer_step_groups(tags, normals, points, limit, ids, stats, eps=1.e-4, vertices=None):
    """Map each lower face to its furthest reachable existing outer support.

    Compare face-local anchors to the actual tool plane. Parallel groups are
    sorted once. Near-parallel tools get their own projection when needed.
    Order by dependency so 0 -> 6 precedes 6 -> 12 at a 10 mm limit.
    """
    from bisect import bisect_right
    best = {}
    closest = float('inf')
    for axis,group in oriented_plane_families(tags,normals):
        origin = points[group[0]]
        local = {t:tuple(x-y for x,y in zip(points[t],origin)) for t in group}
        directions = defaultdict(list)
        for t in group:
            # Collapse numerical noise on analytic planes (e.g. a rotated part).
            directions[tuple(round(x,12) for x in normals[t])].append(t)
        for tools in directions.values():
            n = normals[tools[0]]
            ordered = sorted((policy_dot(n,local[t]),ids[t],t) for t in tools)
            heights = [row[0] for row in ordered]
            for t in group:
                z = policy_dot(n,local[t])
                first = bisect_right(heights,z+eps)
                if first>=len(heights):
                    continue
                closest = min(closest,heights[first]-z)
                i = bisect_right(heights,z+limit+1.e-7)-1
                while i>=first:
                    _,name,base = ordered[i]
                    gap,low,high = step_projection(t,normals[base],points[base],points,vertices)
                    # With a drafted wall the centre alone can hide a
                    # crossing plane, or a corner beyond the user's limit.
                    if low<=eps or high>limit+1.e-7:
                        stats['trim_rejected'] = stats.get('trim_rejected',0)+1
                    elif eps < gap <= limit+1.e-7:
                        choice = (round(gap,8),name,base,gap)
                        if t not in best or best[t][:2]<choice[:2]:
                            best[t] = choice
                        break
                    i-=1
    stats['closest'] = closest if math.isfinite(closest) else None
    grouped = defaultdict(dict)
    for t,(_,_,base,gap) in best.items():
        grouped[base][t] = gap
    # Schedule batches using the lower supports as tools first, and rebuild
    # the schedule after each commit. Keep independent targets on failure.
    pending = set(grouped)
    while pending:
        ready = [b for b in pending if pending.isdisjoint(grouped[b])]
        if not ready:
            # Slightly tilted supports may cross outside their trimmed faces.
            ready = [min(pending,key=lambda t:ids[t])]
        for base in sorted(ready,key=lambda t:ids[t]):
            pending.remove(base)
            yield base,grouped[base]


# Use chord lengths of unit normals to compare small angles without acos.
# The surface test is stricter than the comparison between two different faces.
STEP_ANGLE_DEG = 1.
_STEP_CHORD = 2.*math.sin(math.radians(STEP_ANGLE_DEG)*.5) + 1.e-14
_FLAT_CHORD = 2.*math.sin(math.radians(.001)*.5) + 1.e-14
_FLAT_MM = .001


def step_parallel(a, b):
    """Allow up to one degree of draft between same-facing lands."""
    return sum((x-y)**2 for x,y in zip(a,b)) <= _STEP_CHORD**2


def step_on_tool(normal, point, axis, origin):
    """A completed move must be on the tool, not just within draft range."""
    return (sum((x-y)**2 for x,y in zip(normal,axis))<=_FLAT_CHORD**2 and
            abs(sum((x-y)*z for x,y,z in zip(point,origin,axis)))<=_FLAT_MM)


def _sample_step_plane(model, tag, factor, trim):
    """Recover a planar support for an imported surface using interior samples."""
    u0,u1,v0,v1 = model.AskFaceUvMinmax(tag)
    if not (u0 < u1 and v0 < v1):
        return None
    # Edges of a bowed or twisted patch may all be in the same plane.
    # Start in the middle and stop on the first curved sample.
    origin = None
    grid = (.5, .04, .26, .74, .96)
    for a in grid:
        for b in grid:
            props = model.AskFaceProps(tag,[u0+a*(u1-u0), v0+b*(v1-v0)])
            p = tuple(x*factor for x in props[0])
            n = policy_unit(props[5])
            if len(p)!=3 or len(n)!=3 or not all(math.isfinite(x) for x in p+n):
                return None
            if origin is None:
                origin,normal = p,n
            elif (sum((x-y)**2 for x,y in zip(n,normal)) > _FLAT_CHORD**2 or
                  abs(sum((x-y)*z for x,y,z in zip(p,origin,normal))) > _FLAT_MM):
                return None
    if any(abs(sum((x-y)*z for x,y,z in zip(p,origin,normal))) > _FLAT_MM for p in trim):
        return None
    return normal,origin


def planar_step_faces(runner, snap, rows, known_normals, vertices):
    """Return independent tag -> outward normal and tag -> plane point (mm).

    Do not change NX face type or the analytical planes used by hole recognition.
    """
    normals,points = {},{}
    for f in rows:
        t = f.tag
        if f.kind in (16,17,18,19,23):  # cylinder, cone, sphere, torus, blend
            continue
        try:
            trim = list(vertices(t))
        except Exception:
            trim = []
        if f.kind == 22:
            n,p = known_normals[t],f.point
        else:
            try:
                plane = _sample_step_plane(runner.model,t,runner.factor,trim)
            except Exception:
                # Singular or unsupported parameters must not disable this solid.
                continue
            if plane is None:
                continue
            n,p = plane
        # AskFaceData can return a point far outside the trimmed face. Anchor
        # the comparison near the material, including for slight angular error.
        if trim:
            center = tuple(math.fsum(axis)/len(trim) for axis in zip(*trim))
        else:
            center = tuple((a+b)*.5 for a,b in zip(f.bounds[:3],f.bounds[3:]))
        gap = sum((x-y)*z for x,y,z in zip(p,center,n))
        normals[t] = n
        points[t] = tuple(x+z*gap for x,z in zip(center,n))
        snap.step_trim[t] = trim
    return normals,points


def oriented_plane_families(tags, normals):
    """Cover every compatible pair without joining incompatible chain ends."""
    # Index unique directions. Cell boundaries are never angular boundaries.
    cells,members = defaultdict(list),defaultdict(list)
    for t in sorted(tags):
        n = tuple(normals[t])
        if n not in members:
            if not all(math.isfinite(x) for x in n) or policy_dot(n,n)<.999999:
                continue
            cells[tuple(math.floor(x/_STEP_CHORD) for x in n)].append(n)
        members[n].append(t)
    # Identical neighbourhoods form a mutually compatible group. If A-B and
    # B-C pass but A-C fails, emit overlapping A-B and B-C families. A single
    # greedy bucket would either drop B-C or accept the forbidden A-C pair.
    groups = defaultdict(list)
    for (i,j,k),axes in cells.items():
        nearby = [n for a in (i-1,i,i+1) for b in (j-1,j,j+1) for c in (k-1,k,k+1)
                  for n in cells.get((a,b,c),())]
        # A large imported panel can have thousands of slightly different
        # normals all inside one tolerance. Avoid building its all-pairs graph.
        if sum((max(v)-min(v))**2 for v in zip(*nearby)) <= _STEP_CHORD**2:
            group = groups[frozenset(nearby)]
            for n in axes:
                group.extend(members[n])
        else:
            for n in axes:
                neighbors = frozenset(axis for axis in nearby if step_parallel(n,axis))
                groups[neighbors].extend(members[n])
    ordered = sorted(groups,key=lambda g:min(groups[g]))
    index = {tuple(normals[t]):i for i,g in enumerate(ordered) for t in groups[g]}
    for i,g in enumerate(ordered):
        own = groups[g]
        others = {index[axis] for axis in g} - {i}
        if not others and len(own)>1:
            yield normals[min(own)],sorted(own)
        for j in sorted(others):
            if j>i:
                yield normals[min(own)],sorted(own+groups[ordered[j]])


def opening_step_groups(walls, normals, points, trim, thickness_axis, limit, ids,
                        area, stats, eps=1.e-4):
    """Align supporting planes of distinct windows on ONE solid.

    Compare both orientations without changing the normal used for solid
    topology. A tilted wall's infinite extension can miss a distant window
    even when the reverse projection of the entire trim is in range.
    """
    from bisect import bisect_left, bisect_right
    if len(set(walls.values())) < 2:
        return
    axes = {(t,s):tuple(s*x for x in normals[t]) for t in walls for s in (-1,1)}
    proposals = {}
    for _,members in oriented_plane_families(axes,axes):
        # Each wall occurs once as a real tool and once as a reversed target.
        # Search narrow bands on the normals, never by 3D centre distance.
        tools = defaultdict(list)
        for t,s in members:
            if s==1:
                tools[tuple(round(x,12) for x in normals[t])].append(t)
        for family in tools.values():
            n = normals[family[0]]
            origin = points[family[0]]
            def height(t):
                return sum(x*(a-b) for x,a,b in zip(n,points[t],origin))
            levels = sorted((height(t),t,s) for t,s in members)
            heights = [row[0] for row in levels]
            along = policy_cross(thickness_axis,n)
            if policy_dot(along,along)<1.e-12:
                continue
            tangent = policy_unit(along)
            spans = {}
            def span(t):
                if t not in spans:
                    projected = [policy_dot(p,tangent) for p in trim(t)]
                    spans[t] = min(projected),max(projected)
                return spans[t]
            for base in family:
                z = height(base)
                lo,hi = bisect_left(heights,z-eps),bisect_right(heights,z+eps)
                bands = ((bisect_left(heights,z-limit-1.e-7),lo),
                         (hi,bisect_right(heights,z+limit+1.e-7)))
                for first,last in bands:
                    for i in range(first,last):
                        _,t,sign = levels[i]
                        pair = frozenset((base,t))
                        if walls[t]==walls[base]:
                            continue
                        # Displacement is the signed normal component of a
                        # local point difference. No lateral distance limit
                        # and no overlap or adjacency required.
                        axis = tuple(sign*v for v in normals[base])
                        gap,low,high = step_projection(t,axis,points[base],points,trim)
                        if (low<=eps and high>=-eps) or max(abs(low),abs(high),abs(gap))>limit+1.e-7:
                            stats['trim'] += 1
                            continue
                        if abs(gap)<=eps:
                            continue
                        # Opposed walls bounding the same material strip
                        # would meet and join the windows. Never cut that strip.
                        if sign<0 and gap<0:
                            a,b = span(base)
                            x,y = span(t)
                            if min(b,y)>=max(a,x)-eps:
                                stats['contact'] += 1
                                continue
                        # Prefer a plane already shared by several walls,
                        # then the larger wall, regardless of its orientation.
                        rank = (hi-lo,round(area(base),6),ids[base])
                        old = proposals.get(pair)
                        if old is None or rank>old[0]:
                            proposals[pair] = (rank,base,t,gap)
    # Re-plan after a successful edit. Merge equivalent targets together so
    # multiple coplanar walls do not pull each other back to their old height.
    chosen = set()
    groups = {}
    for rank,base,t,gap in sorted(proposals.values(),key=lambda r:(r[0],-abs(r[3]),ids[r[2]]),reverse=True):
        if t not in chosen:
            chosen.add(t)
            key = (base,policy_dot(normals[base],normals[t])<0,gap>0)
            groups.setdefault(key,{})[t] = gap
    for key,offsets in groups.items():
        yield key[0],offsets


def offset_landing(snap, tag, datum, factor, limit, managed=None):
    if tag == datum or tag not in snap.refs or datum not in snap.refs:
        raise ValueError('Offset 대상과 기준면을 다시 확인하세요.')
    if not any(f.kind==22 and f.tag==tag for f in snap.rows):
        raise ValueError('Offset은 평면만 처리합니다.')
    n,base = snap.step_normals[tag],snap.step_normals[datum]
    if policy_dot(n,base)<0:
        base = tuple(-x for x in base)
    if sum((x-y)**2 for x,y in zip(n,base)) > 1.e-16:
        raise ValueError('평면 각도 차이가 있어 단순 Offset을 적용할 수 없습니다.')
    gap,lo,hi = step_projection(tag,base,snap.step_points[datum],
                                snap.step_points,snap.step_trim.get)
    if (not all(math.isfinite(x) for x in (gap,lo,hi,factor)) or factor<=0 or
            abs(gap)<1.e-4 or max(abs(gap),abs(lo),abs(hi))>limit+1.e-7 or
            max(abs(lo-gap),abs(hi-gap))>1.e-4):
        raise ValueError('면 전체가 동일 거리로 이동할 수 없습니다.')
    if managed is not None:
        # A remote bounded face need not extend to the target. Offset only
        # that local wall by the computed distance to the infinite plane.
        nx,part = managed
        b = part.Features.CreateOffsetFaceBuilder(nx.Features.Feature.Null)
        try:
            rule = part.ScRuleFactory.CreateRuleFaceDumb([snap.refs[tag]])
            b.FaceCollector.ReplaceRules([rule],False)
            b.Distance.RightHandSide = '%.12g'%(abs(gap)/factor)
            b.Direction = gap<0
            feature = b.CommitFeature()
            if feature is None or feature.GetFeatureErrorMessages():
                raise RuntimeError('Offset Face 피처 생성 실패')
            return ''
        finally:
            b.Destroy()
    created = snap.panel_model.CreateFaceOffset('%.12g'%(gap/factor), [tag])
    if not created:
        raise RuntimeError('UF Offset Face 피처 생성 실패')
    return ''


def replace_on_plane(nx, part, snap, targets, datum, api, reverse=False):
    """Create an NX Replace Face feature. Each call owns one fresh undo mark in Runner."""
    if not targets or datum in targets or any(t not in snap.refs for t in list(targets)+[datum]):
        raise ValueError('교체할 면 또는 기준면을 다시 확인하세요.')
    if api == 'uf':
        create = snap.panel_model.CreateReplaceFace
        try:
            tag = create(list(targets), len(targets), [], 0, datum, reverse)
        except TypeError:
            # Some UF Python wrappers infer both list lengths.
            tag = create(list(targets), [], datum, reverse)
        if not tag:
            raise RuntimeError('UF Replace Face 피처 생성 실패')
        return ''
    b = part.Features.CreateReplaceFaceBuilder(nx.Features.Feature.Null)
    try:
        b.ReverseDirection = reverse
        b.OffsetDistance.RightHandSide = '0'
        for collector, faces in ((b.ReplaceFaces, targets), (b.ReplacementFaces, [datum])):
            rule = part.ScRuleFactory.CreateRuleFaceDumb([snap.refs[t] for t in faces])
            collector.ReplaceRules([rule], False)
        feature = b.CommitFeature()
        if feature is None:
            raise RuntimeError('Replace Face 피처가 없습니다.')
        errors = feature.GetFeatureErrorMessages()
        if errors:
            raise RuntimeError(' / '.join(map(str,errors)))
        warnings = getattr(feature,'GetFeatureWarningMessages',None)
        return ' / '.join(map(str,warnings() or [])) if callable(warnings) else ''
    finally:
        b.Destroy()


def bolt_pattern(points):
    """Identify only members of an equal-pitch row or rectangular pattern.

    Equal diameter alone is not evidence. Work in panel coordinates, using
    vector sums so a pattern may be rotated with respect to the outer edges.
    Keep unmatched holes, including same-size ports elsewhere in the part.
    """
    def key(x, y):
        return (round(x, 4), round(y, 4))
    indexed = {key(2*x,2*y):i for i,(x,y) in enumerate(points)}
    found = set()
    if len(indexed) != len(points) or len(points) < 3:
        return found
    # Bound work on large arrays. Nearby neighbors along either sorted
    # coordinate provide local evidence without forming every long diagonal.
    for axis in (0,1):
        order = sorted(range(len(points)), key=lambda i:(points[i][axis],points[i][1-axis]))
        diagonals = {}
        for j,i in enumerate(order):
            x,y = points[i]
            for k in order[j+1:j+33]:
                a,b = points[k]
                m = key(x+a,y+b)
                if m in indexed:
                    found.update((i,k,indexed[m]))
                d = m + (round(math.hypot(x-a,y-b),4),)
                if d in diagonals:
                    # Equal diagonals with a common midpoint form a rectangle.
                    found.update((i,k))
                    found.update(diagonals[d])
                else:
                    diagonals[d] = (i,k)
    return found
