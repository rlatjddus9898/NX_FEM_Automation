# -*- coding: utf-8 -*-
"""Heat loads of the components in the SIM of the AFM.

Every heat source is one FEM placement. The SIM lists its FEM occurrences in another order than the assembly, so a
placement is recognized by its FEM file and the position of its elements. The load is applied to the solid elements.
NX applies the given value to every selected element, with "Per Element" and with "Per Selection Entity". So each
element gets the total power divided by the number of elements.
"""
import os
import sys

import NXOpen
import NXOpen.CAE
import NXOpen.Fields

WORK = __WORK__
HERE = os.path.join(WORK, 'heat')
sys.path.insert(0, HERE)
from SimCommon import Job, line, load_journal, new_sim, open_afm, save, show  # noqa: E402

job = Job(WORK, 'heat')
MARK = '[HEAT'


class Log(list):
    def w(self, text=''):
        self.append('%s' % text)

    def keep(self):
        with open(job.at('log'), 'w', encoding='utf-8') as file:
            file.write('\n'.join(self) + '\n')


log = Log()


def null(kind):
    return getattr(kind, 'Null', None)


def norm(text):
    return ''.join(c for c in ('%s' % text).upper() if c.isalnum())


def find_unit(sim, *names):
    for name in names:
        for unit in sim.UnitCollection:
            if norm(name) in (norm(unit.TypeName), norm(unit.Abbreviation)):
                return unit
    raise RuntimeError('NX 단위를 찾지 못했습니다. ' + names[0])


# ---- Elements of one placement ----
def read_occurrence(cc, occurrence):
    """The solid elements and the limits of all their nodes."""
    low, high, solids, notes = [1e30]*3, [-1e30]*3, [], set()
    label = misses = 0
    while misses < 500:
        label += 1
        if label % 2000 == 0:
            job.stage('요소 읽기 %s · %d' % (cc.occurrence_file(occurrence), label))
        ok, element = cc.call(occurrence.Find, 'Element[%d]' % label)
        if not ok or element is None:
            misses += 1
            continue
        misses = 0
        points = cc.element_points(element, notes)
        if not points or cc.element_dimension(element, points, notes) != 3:
            continue
        solids.append(element)
        for p in points:
            for k in range(3):
                low[k] = min(low[k], p[k])
                high[k] = max(high[k], p[k])
    return solids, low + high


def match(cc, sim, sources):
    """The solid elements of every source."""
    wanted = {os.path.splitext(s['fem'])[0].lower() for s in sources}
    found = {}
    for occurrence in cc.find_occurrences(sim, log, set()):
        name = cc.occurrence_file(occurrence).lower()
        if name in wanted:
            job.stage('요소 읽기 ' + name)
            solids, box = read_occurrence(cc, occurrence)
            if solids:
                found.setdefault(name, []).append((solids, box))
    result = []
    for source in sources:
        box = source['box']
        limit = .05 + 1e-4*max(box[k + 3] - box[k] for k in range(3))
        same_place = [o for o in found.get(os.path.splitext(source['fem'])[0].lower(), [])
                      if max(abs(a - b) for a, b in zip(o[1], box)) < limit]
        if len(same_place) != 1:
            raise RuntimeError('SIM에서 소자 위치를 하나로 정하지 못했습니다. %s (%d곳)' % (source['location'], len(same_place)))
        result.append(same_place[0][0])
    return result


# ---- Load ----
def remove_old(session, sim):
    old = [o for items in (sim.Simulation.Loads, sim.CaeGroups) for o in items if (o.Name or '').upper().startswith(MARK)]
    if not old:
        return
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, 'Old heat loads')
    if session.UpdateManager.AddObjectsToDeleteList(old) or session.UpdateManager.DoUpdate(mark):
        raise RuntimeError('이전 발열 하중을 지우지 못했습니다.')
    session.DeleteUndoMark(mark, 'Old heat loads')
    log.w('이전 발열 하중과 그룹 %d개를 지움' % len(old))


def power_property(table):
    """The name of the magnitude. All names go to the report, in case this NX uses another one."""
    names = [table.GetPropertyNameByIndex(i) for i in range(table.GetPropertyCount())]
    kinds = {}
    for name in names:
        try:
            kinds[name] = '%s' % table.GetBasePropertyType(name)
        except Exception as ex:
            kinds[name] = '? ' + line(ex)
    if 'Heat Load 속성:' not in log:
        log.w('Heat Load 속성:')
        for name in names:
            log.w('  %s : %s' % (name, kinds[name]))
    for wanted in ('HEATLOAD', 'TOTALHEATLOAD', 'HEATLOADMAGNITUDE', 'MAGNITUDE', 'POWER'):
        for name in names:
            if norm(name) == wanted:
                return name
    raise RuntimeError('Heat Load의 크기 속성을 찾지 못했습니다. ' + ', '.join(names))


def old_fields(sim):
    """The fields this program made before, by name."""
    fields = sim.FieldManager.Fields
    return {f.Name.upper(): f for f in fields if (f.Name or '').upper().startswith(MARK)}


def table_field(sim, name, points, watt, second):
    """The total power of the component over time. An existing field of this name gets the new values."""
    fields = sim.FieldManager
    none = null(NXOpen.Fields.Field)
    time = fields.CreateIndependentVariable(none, fields.GetNameVariable('time', second.Measure), second,
                                            False, False, 0.0, False, False, 0.0, False, 0, False, 0.0)
    power = fields.CreateDependentVariable(none, fields.GetNameVariable('heat load', watt.Measure), watt)
    values = [float(v) for point in points for v in point]
    table = old_fields(sim).get(name.upper())
    if table is None:
        table = fields.CreateFieldTable(name, [time], [power], values)
        log.w('Field 생성 ' + name)
    else:
        table.EditFieldTable([time], [power], values)
        log.w('Field 갱신 ' + name)
    for t, p in points:
        log.w('  %g s : %g W' % (t, p))
    return table


def remove_unused_fields(sim, used):
    for name, field in old_fields(sim).items():
        if name not in used:
            if sim.FieldManager.DeleteField(field):
                raise RuntimeError('쓰지 않는 발열 Field를 지우지 못했습니다. ' + name)
            log.w('Field 삭제 ' + name)


def add_load(cc, sim, source, elements, watt, second, notes):
    group = '%s_%d elements' % (source['name'], len(elements))
    cc.create_group(sim, group, None, [{'element': e} for e in elements], log, notes)
    group = cc.find_group(sim, group)
    if group is None:
        raise RuntimeError('요소 그룹을 만들지 못했습니다. ' + source['location'])
    builder = sim.Simulation.CreateBcBuilderForLoadDescriptor('Heat Load', source['name'])
    try:
        builder.BcName = source['name']
        builder.TargetSetManager.SetTargetSetGroup(0, NXOpen.CAE.CaeSetGroupFilterType.Element, group)
        table = builder.PropertyTable
        name, share = power_property(table), 1.0/len(elements)
        if source['points']:
            field = table_field(sim, source['name'], source['points'], watt, second)
            wrapper = sim.FieldManager.CreateScalarFieldWrapperWithField(field, share)
            text = '%s, table %g - %g W' % (source['location'], min(p for _, p in source['points']), max(p for _, p in source['points']))
        else:
            wrapper = sim.FieldManager.CreateScalarFieldWrapperWithExpression(
                sim.Expressions.CreateSystemExpressionWithUnits(repr(source['power']*share), watt))
            text = '%s, %g W' % (source['location'], source['power'])
        table.SetScalarFieldWrapperPropertyValue(name, wrapper)
        cc.set_description(table, text + ' / %d elements' % len(elements), notes)
        if builder.CommitAddBc() is None:
            raise RuntimeError('열하중을 만들지 못했습니다. ' + source['location'])
    finally:
        builder.Destroy()
    log.w('%s : %s, 요소 %d개, 요소당 1/%d' % (source['name'], text, len(elements), len(elements)))


def main():
    paths = job.read()
    session = NXOpen.Session.GetSession()
    cc = load_journal(HERE)
    job.stage('조립품과 AFM 열기')
    afm = open_afm(session, paths['master'], paths['afm'])
    note = ''
    if os.path.exists(paths['sim']):
        job.stage('SIM 열기')
        sim = show(session, paths['sim'])
    else:
        job.stage('SIM 만들기')
        sim, note = new_sim(session, afm, paths['sim'])
    log.w('SIM : ' + paths['sim'])
    sources, notes = paths['sources'], set()
    found = match(cc, sim, sources)
    remove_old(session, sim)
    watt, second = find_unit(sim, 'Watt', 'W'), find_unit(sim, 'Second', 'Sec', 's')
    for source, elements in zip(sources, found):
        job.stage('발열 입력 ' + source['location'])
        add_load(cc, sim, source, elements, watt, second, notes)
    remove_unused_fields(sim, {s['name'].upper() for s in sources if s['points']})
    missing = {s['name'].upper() for s in sources if s['points']} - set(old_fields(sim))
    if missing:
        raise RuntimeError('SIM에서 발열 Field를 찾지 못했습니다. ' + ', '.join(sorted(missing)))
    made = sum(1 for load in sim.Simulation.Loads if (load.Name or '').upper().startswith(MARK))
    if made != len(sources):
        raise RuntimeError('SIM의 발열 하중 수가 다릅니다. %d / %d' % (made, len(sources)))
    job.stage('SIM 저장')
    save(sim)
    return note


def reported():
    try:
        return main()
    except Exception as ex:
        log.w('실패: ' + line(ex))
        raise
    finally:
        log.keep()


job.run(reported)
