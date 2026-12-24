# -*- coding: utf-8 -*-
"""Runs the unmodified nx_boltscan.py and tells the program which step it is in, and at which parts.

nx_create_couplings.py loads this file through its setting scan_path. The scan takes long on a large assembly.
"""
import collections
import os

from SimCommon import load_journal, scan_brief, scan_stage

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
    def begin(*args):
        contacts[0] = text
        scan_stage[0](text)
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
        return result
    module.bond_joints = told


announce('walk_components', '부품과 볼트 찾기')
announce('map_fem_to_design', '부품과 볼트 찾기 · FEM과 연결')
wrap('planar_faces_of', face)
announce('probe_axes', '볼트 축 맞추기')
count_methods()
wrap('detect_joints', judge)
wrap('cached_hole_walls', hole)
wrap('design_contacts', start_contacts('맞닿은 면 찾기'))
wrap('near_contacts', start_contacts('떨어져 마주 본 면 찾기'))
wrap('tec_contacts', start_contacts('TEC 양면 찾기'))
wrap('contact_patch', compare)
only_bolts_through_the_contact()
same_for_same_parts()
announce('export', '스캔 결과 저장')


def main():
    module.main()
