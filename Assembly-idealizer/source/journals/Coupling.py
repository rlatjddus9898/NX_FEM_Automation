# -*- coding: utf-8 -*-
"""Thermal couplings on the finished AFM.

Creates <assembly>_i_sim1.sim for the AFM and runs Thermo-coupling's nx_create_couplings.py on it. That journal
and nx_boltscan.py lie next to SimCommon.py, without changes. Nothing but the new SIM is saved.
"""
import csv
import io
import json
import os
import re
import struct
import sys

import NXOpen

WORK = __WORK__
HERE = os.path.join(WORK, 'coupling')
sys.path.insert(0, HERE)
from SimCommon import Job, line, load_journal, new_sim, open_afm, save, write  # noqa: E402

job = Job(WORK, 'coupling')
at, stage = job.at, job.stage
# Same colours as in the 3D view of the program.
PRIMARY, SECONDARY = 0xe0402e, 0x1f6fd6


def watch(module):
    """Records what the journal creates. Its own functions do the work."""
    members, made, broken = {}, {}, {}
    scan, collect, group, coupling = module.run_bolt_scan, module.collect_elements, module.create_group, module.create_coupling

    def run_bolt_scan(config, log):
        stage('볼트와 접촉면 찾기')
        return scan(config, log)

    def collect_elements(*args):
        stage('2D 요소 읽기')
        return collect(*args)

    def create_group(part, name, label, elements, log, notes):
        members[name] = elements
        return group(part, name, label, elements, log, notes)

    def create_coupling(part, simulation, name, primary, secondary, *rest):
        stage('커플링 만들기 %d/%d %s' % (len(made) + len(broken) + 1, wanted(), name))
        pair = name[1:name.index(']')]
        try:
            result = coupling(part, simulation, name, primary, secondary, *rest)
        except Exception as ex:
            broken[pair] = line(ex)
            raise
        made[pair] = (name, rest[0], [members.get(module.named(g)) or [] for g in (primary, secondary)])
        return result

    module.run_bolt_scan, module.collect_elements = run_bolt_scan, collect_elements
    module.create_group, module.create_coupling = create_group, create_coupling
    return made, broken


def wanted():
    """How many joints the scan found with enough confidence. For the progress bar."""
    try:
        with io.open(os.path.join(HERE, 'nx_bolt_scan_joints.csv'), encoding='utf-8-sig', newline='') as file:
            return sum(row.get('confidence') != '낮음' for row in csv.DictReader(file))
    except (OSError, ValueError):
        return 0


def read_log(path):
    """Why a pair has no coupling, and which pairs were merged."""
    reasons, merged, pair = {}, {}, ''
    with io.open(path, encoding='utf-8') as file:
        for text in file:
            head = re.match(r'\[(TC\d+)\] .+ <-> ', text)
            into = re.match(r'  \[(TC\d+)\] 는 \[(TC\d+)\]', text)
            why = re.match(r'    \[(?:실패|건너뜀)\] (.+)', text)
            if head:
                pair = head.group(1)
            elif into:
                merged[into.group(1)] = into.group(2)
            elif why and pair:
                reasons.setdefault(pair, line(why.group(1)))
            elif text.startswith('===='):
                pair = ''
    return reasons, merged


def patch(path, sides):
    """The elements of both groups in the format of the 3D view."""
    with open(path, 'wb') as file:
        file.write(b'AVW1' + struct.pack('<i', len(sides)))
        for color, elements in zip((PRIMARY, SECONDARY), sides):
            points = []
            for item in elements:
                c = item['corners']
                for i in range(1, len(c) - 1):
                    for p in (c[0], c[i], c[i + 1]):
                        points.extend(p)
            file.write(struct.pack('<ii', color, len(points)//9) + struct.pack('<%df' % len(points), *points))


def results(module, made, broken, skipped):
    joints = os.path.join(HERE, 'nx_bolt_scan_joints.csv')
    log = os.path.join(HERE, module.LOG_FILENAME)
    if not os.path.isfile(joints):
        lines = []
        if os.path.isfile(log):
            with io.open(log, encoding='utf-8') as file:
                lines = [line(t) for t in file if '[오류]' in t or '[멈춤]' in t]
        raise RuntimeError(lines[0] if lines else '볼트 스캔이 조인트 목록을 만들지 못했습니다. ' + log)
    reasons, merged = read_log(log)
    with io.open(joints, encoding='utf-8-sig', newline='') as file:
        joint_rows = list(csv.DictReader(file))
    rows = []
    for row in joint_rows:
        pair, name, state, note, value = row['pair'], '', '제외', '', row['value']
        if pair in made:
            name, value, sides = made[pair]
            state = '생성'
            note = '%s개 / %s개 요소' % tuple(len(side) for side in sides)
            patch(os.path.join(WORK, 'coupling.%d.view' % len(rows)), sides)
        elif merged.get(pair) in made:
            state, note = '합침', merged[pair] + '에 합침'
        elif pair in broken or pair in reasons:
            state, note = '실패', broken.get(pair) or reasons[pair]
        elif row['confidence'] == '낮음':
            note = '신뢰도 낮음, ' + (row['why'] or '이유 없음')
        else:
            state, note = '실패', '만들지 못함. 로그를 확인하세요.'
        if state == '실패' and skipped.intersection((row['primary'].casefold(), row['secondary'].casefold())):
            state, note = '제외', 'FEM을 만들지 않기로 한 부품'
        rows.append([state, pair, name, row['primary'], row['secondary'], value, row['kind'], row['size'], row['bolt_count'], note])
    write(at('tsv'), ''.join('\t'.join(line(v) for v in row) + '\n' for row in rows))


def main():
    paths = job.read()
    session = NXOpen.Session.GetSession()
    stage('조립품과 AFM 열기')
    afm = open_afm(session, paths['master'], paths['afm'])
    stage('SIM 만들기')
    sim, note = new_sim(session, afm, paths['sim'])

    # All joints of one run. The labels of the coat follow those of the solid elements, so the journal's limit is lifted.
    config = os.path.join(HERE, 'create_couplings.json')
    with io.open(config, encoding='utf-8') as file:
        values = json.load(file)
    values.update(dry_run=False, run_scan=True, scan_path='', joints_path='', element_label_limit=1000000000)
    write(config, json.dumps(values, ensure_ascii=False, indent=1))
    os.environ['NX_THERMAL_LOG_DIR'] = HERE
    os.environ.pop('NX_THERMAL_INFORMATION', None)  # The log file is only written in the summary mode.
    module = load_journal(HERE)
    made, broken = watch(module)
    module.main()
    stage('결과 정리')
    results(module, made, broken, set(name.casefold() for name in paths['skipped']))
    stage('SIM 저장')
    save(sim)
    return note


job.run(main)
