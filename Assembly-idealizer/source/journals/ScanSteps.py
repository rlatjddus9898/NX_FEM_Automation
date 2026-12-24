# -*- coding: utf-8 -*-
"""Runs the unmodified nx_boltscan.py and tells the program which step it is in, and at which parts.

nx_create_couplings.py loads this file through its setting scan_path. The scan takes long on a large assembly.
"""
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
announce('export', '스캔 결과 저장')


def main():
    module.main()
