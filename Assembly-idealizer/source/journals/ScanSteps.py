# -*- coding: utf-8 -*-
"""Runs the unmodified nx_boltscan.py and tells the program which step it is in, and at which parts.

nx_create_couplings.py loads this file through its setting scan_path. The scan takes long on a large assembly.
"""
import collections
import os

from SimCommon import load_journal, scan_boards, scan_brief, scan_fems, scan_stage

module = load_journal(os.path.dirname(os.path.abspath(__file__)), 'nx_boltscan')


def wrap(name, before):
    """Calls before with the same arguments whenever the function of the scan starts. Unknown functions are left out."""
    plain = getattr(module, name, None)
    if plain is None:
        return

    def told(*args, **values):
        before(*args)
        return plain(*args, **values)
    setattr(module, name, told)


def announce(name, text):
    wrap(name, lambda *args: scan_stage[0](text))


def called(part):
    return '%s' % (part.get('name') or part.get('design_name') or '이름 없음')


faces, bolts, methods, pairs = [0], {}, [0], [0]
contacts = ['맞닿은 면 찾기']


def face(part, *rest):
    """The scan reads the faces part by part."""
    faces[0] += 1
    parts = [item for item in (getattr(module, 'LAST_RUN', None) or {}).get('items', ()) if item['category'] != 'bolt']
    scan_stage[0]('부품 면 읽기 %d/%d · %s' % (faces[0], max(faces[0], len(parts)), called(part)))


def judge(found, *rest):
    """detect_joints also runs once for every method that run_methods compares."""
    bolts.clear()
    bolts.update((id(bolt), number + 1) for number, bolt in enumerate(found))
    if methods[0]:
        scan_stage[0]('체결 방식 비교 %d/%d' % (min(methods[0], len(module.METHODS)), len(module.METHODS)))
        methods[0] += 1
    else:
        scan_stage[0]('체결된 부품 찾기')


def hole(part, bolt, *rest):
    if id(bolt) not in bolts:
        return
    at = '%d/%d' % (bolts[id(bolt)], len(bolts))
    if methods[0]:
        # judge has already counted the next method.
        scan_brief[0]('체결 방식 비교 %d/%d · 볼트 %s · %s' % (min(methods[0] - 1, len(module.METHODS)), len(module.METHODS), at, called(part)))
    else:
        scan_brief[0]('체결된 부품 찾기 %s · %s ↔ %s' % (at, called(bolt), called(part)))


def compare(first, second, *rest):
    pairs[0] += 1
    scan_brief[0]('%s · %s ↔ %s · %s번째' % (contacts[0], called(first), called(second), format(pairs[0], ',')))


def start_contacts(text):
    def begin(parts, *rest):
        meshed = sum(part.get('category') == 'structure' for part in parts)
        contacts[0] = text + (' (FEM 있는 부품 %d개)' % meshed if meshed else '')
        scan_stage[0](contacts[0])
    return begin


def count_methods():
    """After run_methods the scan judges once more with the chosen method."""
    plain = getattr(module, 'run_methods', None)
    if plain is None:
        return

    def told(*args, **values):
        methods[0] = 1
        try:
            return plain(*args, **values)
        finally:
            methods[0] = 0
    module.run_methods = told


ENTERS = .5  # mm. A bolt that ends closer to a contact than this does not reach into the part behind it.


def reach_past(bolt, level, side):
    """How far the bolt goes on behind this place on its axis, to the side +1 or -1. None when its shape is unknown."""
    reach = module.segment_from_box(bolt['box'], bolt['point'], bolt['direction'], 0.0) if bolt.get('box') else None
    return None if not reach else reach[1] - level if side > 0 else level - reach[0]


def only_bolts_through_the_contact():
    """A screw of the board that ends below a component does not hold the component."""
    plain = getattr(module, 'bolt_crosses', None)
    if plain is None:
        return

    def told(bolt, patch, *rest):
        if not plain(bolt, patch, *rest):
            return False
        along = sum(a * b for a, b in zip(bolt['direction'], patch['normal']))
        if patch.get('shape') == 'cylinder' or not along:
            return True
        level = sum((o - p) * n for o, p, n in zip(patch['origin'], bolt['point'], patch['normal'])) / along
        past = [reach_past(bolt, level, side) for side in (-1, 1)]
        return None in past or min(past) >= ENTERS
    module.bolt_crosses = told


def wrong_joint(joint, bonded_elsewhere, repeated):
    """The bolts of this joint belong to something else.

    The scan also asks for material around the bolt and 2 mm past its end, so a component on top of a board screw looks
    clamped. It is not when the bolts end at its face, or when it has no hole for them and its equals are only bonded.
    """
    for name in (joint['primary'], joint['secondary']):
        outside = holeless = True
        for bolt in joint.get('bolts') or [{}]:
            level = (joint.get('levels') or {}).get(id(bolt), {}).get(name)
            past = reach_past(bolt, *level[:2]) if level else None
            solid = name in (bolt.get('solid_axis') or [])
            hole = (bolt.get('hole_of') or {}).get(name)
            outside = outside and past is not None and past < ENTERS
            holeless = holeless and (solid or hole is not None and hole[0] == '')
        if outside or holeless and bonded_elsewhere and name in repeated:
            return True
    return False


GAP_AREA = 10.  # mm2. Two faces with a gap between them that overlap less are no place for a thermal pad.


class Corner(object):
    """A vertex of NX with its coordinates read once."""
    __slots__ = 'X', 'Y', 'Z'

    def __init__(self, point):
        self.X, self.Y, self.Z = point


def read_once():
    """The scan asks NX for the same edges and vertices in every step. Nothing changes while it runs, so once is enough."""
    known, plain, get = {}, module.call, module.get_attr

    def call(fn, *args):
        name = '' if args else getattr(fn, '__name__', '')
        tag = get(getattr(fn, '__self__', None), 'Tag') if name in ('GetEdges', 'GetVertices') else None
        if tag is None:
            return plain(fn, *args)
        if (name, tag) not in known:
            ok, found = plain(fn)
            if not ok or not found:
                return ok, found
            found = list(found)
            if name == 'GetVertices':
                points = [(get(v, 'X'), get(v, 'Y'), get(v, 'Z')) for v in found]
                found = found if any(None in p for p in points) else [Corner(p) for p in points]
            known[name, tag] = found
        return True, list(known[name, tag])

    def once(name):
        plain, answers = getattr(module, name), {}

        def told(edge, *rest):
            tag = get(edge, 'Tag')
            if tag is None:
                return plain(edge, *rest)
            if (tag, rest) not in answers:
                answers[tag, rest] = plain(edge, *rest)
            return answers[tag, rest]
        setattr(module, name, told)
    module.call = call
    once('arc_center')
    once('sample_edge')


def patch_rows(faces, left, bottom, cell, columns, count):
    """Gives what the function of the scan gives. That one tries every edge at every line, this one only where the edge is."""
    right, rows = left + columns * cell, [[] for _ in range(count)]
    for segments in faces:
        crossed = {}
        for (x0, y0), (x1, y1) in segments:
            low, high = min(y0, y1), max(y0, y1)
            for index in range(max(0, int((low - bottom) / cell - .5) - 1), min(count, int((high - bottom) / cell - .5) + 3)):
                y = bottom + (index + 0.5) * cell
                if (y0 > y) != (y1 > y):
                    crossed.setdefault(index, []).append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        for index, xs in crossed.items():
            xs.sort()
            for low, high in zip(xs[0::2], xs[1::2]):
                low, high = max(low, left), min(high, right)
                if high > low:
                    rows[index].append((low - left, high - left))
    return [module.merge_intervals(row, 1e-9) for row in rows]


def flat_segments(lines, point, u, v):
    """The same as in the scan, written out for speed. A board has thousands of points."""
    (px, py, pz), (ux, uy, uz), (vx, vy, vz) = point, u, v
    segments = []
    for line in lines:
        flat = [((x - px) * ux + (y - py) * uy + (z - pz) * uz, (x - px) * vx + (y - py) * vy + (z - pz) * vz) for x, y, z in line]
        segments.extend(zip(flat, flat[1:]))
    return segments


def board_names(parts):
    """The scan's names of the circuit boards. 성연's rule: two boards never get a coupling with each other."""
    return set(part['name'] for part in parts if part.get('component') is not None
               and module.part_key(module.get_attr(part['component'], 'Prototype')) in scan_boards)


def parts_with_fem():
    """The program knows for which parts it made a FEM. The scan can only guess it from the SIM. There a connector inside the PRT
    of its board counts as a piece of the FEM of the board, and when most FEMs do not match a part, every part counts."""
    mapped, assign = module.map_fem_to_design, module.assign_units

    def map_fem_to_design(session, part, assembly_part, config, log):
        found = mapped(session, part, assembly_part, config, log)
        keys, ancestry = module.design_keys_of(assembly_part)
        meshed = dict((key, [scan_fems[key]]) for key in keys if key in scan_fems)
        if meshed:
            found.update(status='적용', keys=set(meshed), fem_of=meshed, ancestry=ancestry)
        return found

    def assign_units(entries, fem_map):
        count = assign(entries, fem_map)
        for item in entries if scan_fems.keys() & fem_map['keys'] else ():
            if module.part_key(module.get_attr(item['component'], 'Prototype')) not in fem_map['keys']:
                item.update(unit_key=None, unit_tag=None, unit_via='')
        return count
    module.map_fem_to_design, module.assign_units = map_fem_to_design, assign_units


def contacts_between_fems():
    """A contact only becomes a coupling between two parts with a FEM, so the scan gets no other parts here. Those only matter for
    the bolts. Faces that lie a little apart are kept for the list, if their parts do not touch."""
    near, touching, boards = [False], {}, set()
    contacts, close, patch, side = module.design_contacts, module.near_contacts, module.contact_patch, module.part_side

    def design_contacts(parts, config):
        parts = [part for part in parts if part['category'] == 'structure']
        near[0] = False
        touching.clear()
        boards.clear()
        boards.update(board_names(parts))
        found = contacts(parts, config)
        config['_near_contacts'] = [p for p in config.get('_near_contacts') or [] if not filled(p, parts) and not side_by_side(p)]
        return found

    def side_by_side(gap):
        """Two components next to each other on one board. No pad goes between their walls."""
        def standing_on(name):
            return set(other for pair, normals in touching.items() if name in pair for other in pair - {name}
                       if all(abs(sum(a * b for a, b in zip(normal, gap['normal']))) < .1 for normal in normals))
        return standing_on(gap['first']) & standing_on(gap['second'])

    def near_contacts(*args):
        near[0] = True
        try:
            return close(*args)
        finally:
            near[0] = False

    def part_side(part, point, normal):
        found = side(part, point, normal)
        if found or not near[0]:
            return found
        below, above = [module.ray_inside(part, tuple(p + s * n for p, n in zip(point, normal)), normal, 12, ()) for s in (-.05, .05)]
        return 0 if None in (below, above) or below == above else -1 if below else 1

    def contact_patch(first, second, mine, theirs, *rest):
        pair = frozenset((first['name'], second['name']))
        if near[0] and (pair in touching or pair <= boards):
            return None
        compare(first, second)
        found = patch(first, second, mine, theirs, *rest)
        if found is None:
            return None
        if not near[0]:
            touching.setdefault(pair, []).append(found['normal'])
            return None if pair <= boards else found
        # first is now the part below the gap. Parts that run into each other have no gap.
        heights = [sum(sum(o * d for o, d in zip(entry[2]['origin'], entry[3])) for entry in side) / len(side) for side in (mine, theirs)]
        gap = (heights[1] - heights[0]) * (1 if found['first'] == first['name'] else -1)
        if gap <= 0 or found['area'] < GAP_AREA:
            return None
        # The elements are looked for from the middle of the gap on.
        found['thickness'] = [depth and depth + gap / 2 for depth in found['thickness']]
        return found
    module.design_contacts, module.near_contacts, module.contact_patch = design_contacts, near_contacts, contact_patch
    module.part_side, module.patch_rows, module.flat_segments = part_side, patch_rows, flat_segments


def filled(patch, parts):
    """Whether a part with a FEM lies between the two faces, such as a modelled pad."""
    point, n = module.patch_center(patch), patch['normal']
    for part in parts:
        box = part.get('box')
        if part['name'] in (patch['first'], patch['second']) or not box:
            continue
        if all(box[k] <= point[k] <= box[k + 3] for k in range(3)):
            inside = module.inside_part(part, point)
            if module.ray_inside(part, point, n, 12, ()) if inside is None else inside:
                return True
    return False


def gaps_as_contacts(plain, joints, contacts, bonds, entries, config):
    """The pairs that face each other with a gap and have no contact. Only 성연 knows whether a pad belongs there."""
    done = set(frozenset((bond['first'], bond['second'])) for bond in bonds)
    areas = collections.Counter()
    for patch in config.get('_near_contacts') or []:
        areas[frozenset((patch['first'], patch['second'])), round(patch['gap'], 1)] += patch['area']
    # A pad has one thickness: that of the gap with the largest faces.
    best = {}
    for (pair, gap), area in sorted(areas.items(), key=lambda item: (item[1], -item[0][1])):
        best[pair] = gap
    near = config['_near_contacts'] = [p for p in config.get('_near_contacts') or []
                                       if best[frozenset((p['first'], p['second']))] == round(p['gap'], 1)]
    found = [bond for bond in plain(joints, near, entries, config) if frozenset((bond['first'], bond['second'])) not in done]
    for bond in found:
        # The scan writes the near ones behind the contacts, in one list.
        bond['patches'] = [number + len(contacts) for number in bond['patches']]
        bond['note'] = '%.2f mm 떨어져 마주 보는 면' % bond['gap']
    return found


def same_for_same_parts():
    """Two placements of one part get the same bonded contact, whichever screws of the board end near one of them."""
    plain = getattr(module, 'bond_joints', None)
    if plain is None:
        return

    def ends(item, first='first', second='second'):
        return frozenset((item[first], item[second]))

    def told(joints, contacts, entries, config):
        parts = dict((item['name'], (item.get('base_name') or item['name']).split('#')[0]) for item in entries)
        count = collections.Counter(parts.values())
        repeated = set(name for name, part in parts.items() if count[part] > 1)
        # A bolt through two boards holds both, but the heat goes through the spacer between them.
        boards = board_names(entries)
        for key, joint in list(joints.items()):
            if ends(joint, 'primary', 'secondary') <= boards:
                del joints[key]
        others = [item for item in entries if item.get('category') != 'bolt']

        def kind(pair):
            return frozenset(parts.get(name, name) for name in pair)

        areas = dict((ends(bond), bond['area']) for bond in plain(joints, contacts, entries, config))
        whole = set(kind(ends(bond)) for bond in plain(joints, contacts, others, config) if areas.get(ends(bond)) == bond['area'])
        # A joint only goes when its two parts really touch, or the pair would lose its coupling.
        touching = set(ends(bond) for bond in plain({}, contacts, others, config))
        moved = set()
        for key, joint in list(joints.items()):
            pair = ends(joint, 'primary', 'secondary')
            if pair in touching and wrong_joint(joint, kind(pair) in whole, repeated):
                moved.add(pair)
                del joints[key]
        kept = dict((ends(bond), bond) for bond in plain(joints, contacts, entries, config))
        result = []
        for bond in plain(joints, contacts, others, config):
            pair = ends(bond)
            if pair not in moved and kind(pair) not in whole:
                bond = kept.get(pair)
            elif pair in moved or areas.get(pair) != bond['area']:
                bond['note'] += ' (근처 볼트는 이 부품을 조이지 않는 것으로 보고 맞닿은 면으로 처리)'
            if bond:
                result.append(bond)
        return result + gaps_as_contacts(plain, joints, contacts, result, entries, config)
    module.bond_joints = told


announce('walk_components', '부품과 볼트 찾기')
announce('map_fem_to_design', '부품과 볼트 찾기 · FEM과 연결')
wrap('planar_faces_of', face)
announce('probe_axes', '볼트 축 맞추기')
count_methods()
wrap('detect_joints', judge)
wrap('cached_hole_walls', hole)
if all(hasattr(module, name) for name in ('call', 'sample_edge', 'ray_inside', 'near_contacts', 'assign_units')):
    parts_with_fem()
    contacts_between_fems()
    read_once()
else:
    wrap('contact_patch', compare)
wrap('design_contacts', start_contacts('맞닿은 면 찾기'))
wrap('near_contacts', start_contacts('떨어져 마주 본 면 찾기'))
wrap('tec_contacts', start_contacts('TEC 양면 찾기'))
only_bolts_through_the_contact()
same_for_same_parts()
announce('export', '스캔 결과 저장')


def main():
    module.main()
