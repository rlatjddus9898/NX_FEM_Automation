# -*- coding: utf-8 -*-
"""Thermal couplings on the finished AFM.

Creates <assembly>_i_sim1.sim for the AFM and runs Thermo-coupling's nx_create_couplings.py on it. That journal
and nx_boltscan.py lie next to this file, without changes. Nothing but the new SIM is saved.
"""
import csv
import importlib.util
import io
import json
import os
import re
import struct
import sys
import traceback

import NXOpen
import NXOpen.CAE

WORK = __WORK__
HERE = os.path.join(WORK, 'coupling')
# Same colours as in the 3D view of the program.
PRIMARY, SECONDARY = 0xe0402e, 0x1f6fd6


class Stopped(BaseException):
    """Not an Exception, so the coupling journal does not take it for a failed coupling."""


def at(name):
    return os.path.join(WORK, 'coupling.' + name)


def write(path, text):
    with io.open(path, 'w', encoding='utf-8') as file:
        file.write(text)


def stage(text):
    if os.path.exists(at('stop')):
        raise Stopped()
    try:
        write(at('stage'), text)
    except OSError:
        pass  # The program is reading it.


def line(text):
    return ' '.join(('%s' % text).split())


def native(owner, *names):
    """NX names the enum values True and False differently per version."""
    for name in names:
        if hasattr(owner, name):
            return getattr(owner, name)
    raise RuntimeError('NXOpen 값이 없습니다. ' + names[0])


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def show(session, path):
    part, status = session.Parts.OpenBaseDisplay(path)
    if status is not None:
        status.Dispose()
    if part is None or not same(part.FullPath, path):
        raise RuntimeError('파일을 열지 못했습니다. ' + path)
    return part


def add_solution(sim, afm):
    """Couplings also exist without a solution, so a problem here is only a note."""
    solver, analysis = 'NX SPACE SYSTEMS THERMAL', 'Thermal'
    try:
        solver, analysis = afm.GetSolverAndAnalysisType()
    except Exception:
        traceback.print_exc()
    kinds = getattr(NXOpen.CAE.SimSimulation, 'AxisymAbstractionType', None)
    flat = getattr(kinds, 'NotSet', getattr(kinds, 'None_', None))
    errors = []
    for rest in ([flat], []):
        if rest == [None]:
            continue
        try:
            made = sim.Simulation.CreateSolution(solver, analysis, 'Space Systems Thermal', 'Solution 1', *rest)
            if made is not None:
                sim.Simulation.ActiveSolution = made
                return ''
        except Exception as ex:
            errors.append(line(ex))
    return '솔루션은 만들지 못함 (%s)' % ' / '.join(errors)


def new_sim(session, afm, path):
    if os.path.exists(path):
        raise RuntimeError('SIM 파일이 이미 있습니다. ' + path)
    sim = session.Parts.NewBaseDisplay(path, NXOpen.BasePart.Units.Millimeters)
    if sim is None or not same(sim.FullPath, path):
        raise RuntimeError('NX가 .sim 파트를 만들지 못했습니다.')
    sim.FinalizeCreation(afm, -1, [])
    if sim.Simulation is None:
        raise RuntimeError('SIM에 Simulation이 없습니다.')
    return sim


def load_journal():
    path = os.path.join(HERE, 'nx_create_couplings.py')
    spec = importlib.util.spec_from_file_location('nx_create_couplings', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
        stage('커플링 만들기 ' + name)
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


def results(module, made, broken):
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
        rows.append([state, pair, name, row['primary'], row['secondary'], value, row['kind'], row['size'], row['bolt_count'], note])
    write(at('tsv'), ''.join('\t'.join(line(v) for v in row) + '\n' for row in rows))


def main():
    with io.open(at('json'), encoding='utf-8') as file:
        job = json.load(file)
    session = NXOpen.Session.GetSession()
    options = session.Parts.LoadOptions
    options.AbortOnFailure = False
    options.AllowSubstitution = False
    options.SetSearchDirectories([os.path.dirname(job['master'])], [False])
    options.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories
    options.ComponentsToLoad = NXOpen.LoadOptions.LoadComponents.All
    options.PartLoadOption = NXOpen.LoadOptions.LoadOption.FullyLoad

    stage('조립품과 AFM 열기')
    show(session, job['master'])  # as in PanelAssembly.vb, before its AFM
    afm = show(session, job['afm'])
    stage('SIM 만들기')
    sim = new_sim(session, afm, job['sim'])
    note = add_solution(sim, afm)

    # All joints of one run. The labels of the coat follow those of the solid elements, so the journal's limit is lifted.
    config = os.path.join(HERE, 'create_couplings.json')
    with io.open(config, encoding='utf-8') as file:
        values = json.load(file)
    values.update(dry_run=False, run_scan=True, scan_path='', joints_path='', element_label_limit=1000000000)
    write(config, json.dumps(values, ensure_ascii=False, indent=1))
    os.environ['NX_THERMAL_LOG_DIR'] = HERE
    os.environ.pop('NX_THERMAL_INFORMATION', None)  # The log file is only written in the summary mode.
    module = load_journal()
    made, broken = watch(module)
    module.main()
    stage('결과 정리')
    results(module, made, broken)

    stage('SIM 저장')
    status = sim.Save(native(NXOpen.BasePart.SaveComponents, 'FalseValue', 'False', 'False_'),
                      native(NXOpen.BasePart.CloseAfterSave, 'FalseValue', 'False', 'False_'))
    if status is not None:
        left = status.NumberUnsavedParts
        status.Dispose()
        if left:
            raise RuntimeError('저장하지 못한 SIM 파트가 있습니다.')
    if not os.path.isfile(job['sim']):
        raise RuntimeError('SIM 파일이 없습니다.')
    write(at('ok'), note)


try:
    main()
except Stopped:
    print('중지')
except Exception as error:
    traceback.print_exc()
    write(at('error'), line(error))
sys.stdout.flush()
