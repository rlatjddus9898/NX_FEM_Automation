# -*- coding: utf-8 -*-
"""Runs the unmodified nx_boltscan.py and tells the program which step it is in.

nx_create_couplings.py loads this file through its setting scan_path. The scan takes long on a large assembly.
"""
import os

from SimCommon import load_journal, scan_stage

module = load_journal(os.path.dirname(os.path.abspath(__file__)), 'nx_boltscan')


def announce(name, text):
    """Shows text whenever the function of the scan starts."""
    plain = getattr(module, name, None)
    if plain is None:
        return

    def told(*args, **values):
        scan_stage[0](text)
        return plain(*args, **values)
    setattr(module, name, told)


def count_faces():
    """The scan reads the faces part by part. Bolts are not read here."""
    plain = getattr(module, 'planar_faces_of', None)
    if plain is None:
        return
    seen = [0]

    def told(*args, **values):
        seen[0] += 1
        parts = [item for item in module.LAST_RUN['items'] if item['category'] != 'bolt']
        scan_stage[0]('부품 면 읽기 %d/%d' % (seen[0], max(seen[0], len(parts))))
        return plain(*args, **values)
    module.planar_faces_of = told


announce('walk_components', '부품과 볼트 찾기')
count_faces()
announce('probe_axes', '볼트 축 맞추기')
announce('detect_joints', '체결된 부품 찾기')
announce('design_contacts', '맞닿은 면 찾기')


def main():
    module.main()
