# -*- coding: utf-8 -*-
"""Thermal couplings on the finished AFM.

Creates <assembly>_i_sim1.sim for the AFM and runs Thermo-coupling's nx_create_couplings.py on it. That journal
and nx_boltscan.py lie next to SimCommon.py, without changes. Nothing but the new SIM is saved.

A contact without bolts gets its two element groups, but no coupling and no value: only the user knows whether it is a
lead, solder or a thermal pad. Contact.py makes the coupling once that is chosen.
"""
import collections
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
import SimCommon  # noqa: E402
from SimCommon import Job, line, load_journal, new_sim, open_afm, save, write, coupling_name, rename  # noqa: E402

job = Job(WORK, 'coupling')
at, stage = job.at, job.stage
# Same colours as in the 3D view of the program.
PRIMARY, SECONDARY = 0xe0402e, 0x1f6fd6


HEAD = re.compile(r'\[(TC\d+)\] .+ <-> ')
MERGED = re.compile(r'  \[(TC\d+)\] 는 \[(TC\d+)\]')
WHY = re.compile(r'    \[(?:실패|건너뜀)\] (.+)')


def tell(*cells):
    """One line for the live list of the program: plan, pick, make, made, open, merged or failed, then the pair."""
    with io.open(at('live'), 'a', encoding='utf-8') as file:
        # The dot marks a complete line.
        file.write('\t'.join([line(c) for c in cells] + ['.']) + '\n')


def part_name(elements):
    """The part whose FEM most of the elements belong to: 3_3V_DC-DC-Converter_i.fem is 3_3V_DC-DC-Converter."""
    files = collections.Counter(item['file'] for item in elements)
    name = files.most_common(1)[0][0] if files else ''
    # Teamcenter files are read as @DB/item/revision.
    return re.sub(r'_i$', '', name.split('/')[1] if name.startswith('@DB/') else name)


def joint_list():
    try:
        with io.open(os.path.join(HERE, 'nx_bolt_scan_joints.csv'), encoding='utf-8-sig', newline='') as file:
            return list(csv.DictReader(file))
    except (OSError, ValueError):
        return []


def watch(module):
    """Records what the journal creates. Its own functions do the work."""
    members, made, broken, bonds, renamed = {}, {}, {}, set(), {}
    names, seen, left = {}, [], set()
    SimCommon.scan_stage[0], SimCommon.scan_brief[0] = stage, job.brief

    def follow(log):
        """The journal logs every pair before it picks the elements."""
        plain = log.w

        def w(text=''):
            plain(text)
            head, into, why = HEAD.match('%s' % text), MERGED.match('%s' % text), WHY.match('%s' % text)
            if head and head.group(1) in names:
                seen.append(head.group(1))
                stage('요소 고르기 %d/%d · %s' % (len(seen), max(len(seen), len(names)), names[seen[-1]]))
                tell('pick', seen[-1])
            elif into:
                left.add(into.group(1))
                tell('merged', into.group(1), into.group(2) + '에 합침')
            elif why and seen and seen[-1] not in made:
                left.add(seen[-1])
                tell('failed', seen[-1], why.group(1))
        log.w = w
    scan, collect, group, coupling = module.run_bolt_scan, module.collect_elements, module.create_group, module.create_coupling

    def run_bolt_scan(config, log):
        stage('볼트와 접촉면 찾기')
        done = scan(config, log)
        for row in joint_list():
            if row['kind'] == 'bond':
                bonds.add(row['pair'])
                row['value'] = ''
            wanted = row['confidence'] != '낮음'
            if wanted:
                names[row['pair']] = '%s ↔ %s' % (line(row['primary']), line(row['secondary']))
            tell('plan', row['pair'], row['primary'], row['secondary'], row['value'], row['kind'], row['size'], row['bolt_count'],
                 '' if wanted else '신뢰도 낮음, ' + (row['why'] or '이유 없음'))
        follow(log)
        return done

    def collect_elements(occurrences, config, log, notes):
        """By far the longest step: the journal asks NX for every element of every placed FEM."""
        plain_fem, plain_points = module.occurrence_fem, module.element_points
        wanted = set(int(v) for v in config.get('element_dimensions') or [])
        fems, text, count = [0], ['2D 요소 읽기'], [0]
        stage(text[0])

        def occurrence_fem(occurrence):
            fems[0] += 1
            count[0] = 0
            text[0] = '2D 요소 읽기 %d/%d · %s' % (fems[0], max(fems[0], len(occurrences)), module.occurrence_file(occurrence))
            stage(text[0])
            return plain_fem(occurrence)

        def element_points(element, notes):
            count[0] += 1
            if count[0] % 50 == 0:
                job.brief('%s · 요소 %s개째' % (text[0], format(count[0], ',')))
            # The journal drops solid elements after it has read all their nodes. Their type alone is enough.
            dimension = module.element_dimension(element, [], notes) if wanted else None
            if dimension == 3 and 3 not in wanted:
                key = '3D 뺌'
                module.ELEMENT_STATS[key] = module.ELEMENT_STATS.get(key, 0) + 1
                return []
            return plain_points(element, notes)
        module.occurrence_fem, module.element_points = occurrence_fem, element_points
        try:
            return collect(occurrences, config, log, notes)
        finally:
            module.occurrence_fem, module.element_points = plain_fem, plain_points

    def create_group(part, name, label, elements, log, notes):
        members[name] = elements
        return group(part, name, label, elements, log, notes)

    def create_coupling(part, simulation, name, primary, secondary, *rest):
        pair = name[1:name.index(']')]
        # Merged pairs become one coupling, and a pair without elements gets none.
        number = len(made) + len(broken) + 1
        # Here the journal has settled which side is the primary one. The scan may have listed them the other way round.
        sides = [members.get(module.named(g)) or [] for g in (primary, secondary)]
        # Without a file name the short name in the group, [TC001]_FPGA, tells the part.
        ends = [part_name(side) or re.sub(r'^\[[^\]]*\]_', '', module.named(g)) for side, g in zip(sides, (primary, secondary))]
        name = coupling_name(pair, *ends)
        names[pair] = '%s ↔ %s' % tuple(ends)
        left.discard(pair)
        stage('커플링 만들기 %d/%d · %s' % (number, max(number, len(names) - len(left - set(broken))), names.get(pair, name)))
        tell('make', pair, '', *ends)
        if pair in bonds:
            made[pair] = (name, '', sides, ends, [module.named(g) for g in (primary, secondary)])
            patch(os.path.join(WORK, 'coupling.%s.live' % pair), sides)
            tell('open', pair, '', *ends)
            return primary
        try:
            result = coupling(part, simulation, name, primary, secondary, *rest)
        except Exception as ex:
            broken[pair] = line(ex)
            tell('failed', pair, broken[pair])
            raise
        if not rename(simulation, result, name):
            renamed[pair] = line(getattr(result, 'Name', '') or '이름 없음')
        made[pair] = (name, rest[0], sides, ends, [])
        patch(os.path.join(WORK, 'coupling.%s.live' % pair), made[pair][2])
        tell('made', pair, '', *ends)
        return result

    module.run_bolt_scan, module.collect_elements = run_bolt_scan, collect_elements
    module.create_group, module.create_coupling = create_group, create_coupling
    return made, broken, renamed


def read_log(path):
    """Why a pair has no coupling, and which pairs were merged."""
    reasons, merged, pair = {}, {}, ''
    with io.open(path, encoding='utf-8') as file:
        for text in file:
            head, into, why = HEAD.match(text), MERGED.match(text), WHY.match(text)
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


def results(module, made, broken, renamed, skipped):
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
    # The journal puts the elements of merged pairs into one group.
    areas = collections.Counter()
    for row in joint_rows:
        if row['kind'] == 'bond':
            areas[merged.get(row['pair'], row['pair'])] += float(row['contact_mm2'] or 0)
    rows = []
    for row in joint_rows:
        pair, name, state, note, value, groups = row['pair'], '', '제외', '', '' if row['kind'] == 'bond' else row['value'], []
        ends = [row['primary'], row['secondary']]
        if pair in made:
            name, value, sides, final, groups = made[pair]
            ends = final if all(final) else ends
            state = '미지정' if groups else '생성'
            note = '%s개 / %s개 요소' % tuple(len(side) for side in sides)
            if pair in renamed:
                note += ', NX에는 다른 이름으로 저장됨: ' + renamed[pair]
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
        rows.append([state, pair, name, ends[0], ends[1], value, row['kind'], row['size'], row['bolt_count'], note,
                     '%g' % areas.get(pair, 0)] + (groups or ['', '']))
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
    values.update(dry_run=False, run_scan=True, scan_path=os.path.join(HERE, 'ScanSteps.py'), joints_path='', element_label_limit=1000000000)
    write(config, json.dumps(values, ensure_ascii=False, indent=1))
    # Without a thickness the scan gives contacts without bolts no conductance.
    config = os.path.join(HERE, 'bolt_scan.json')
    with io.open(config, encoding='utf-8') as file:
        values = json.load(file)
    values['bond_thickness'] = 0
    write(config, json.dumps(values, ensure_ascii=False, indent=1))
    os.environ['NX_THERMAL_LOG_DIR'] = HERE
    os.environ.pop('NX_THERMAL_INFORMATION', None)  # The log file is only written in the summary mode.
    module = load_journal(HERE)
    made, broken, renamed = watch(module)
    module.main()
    stage('결과 정리')
    results(module, made, broken, renamed, set(name.casefold() for name in paths['skipped']))
    stage('SIM 저장')
    save(sim)
    return ', '.join(filter(None, (note, '커플링 %d개의 이름을 NX가 바꿈 (결과 목록 참고)' % len(renamed) if renamed else '')))


job.run(main)
