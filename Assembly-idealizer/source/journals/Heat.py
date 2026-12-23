# -*- coding: utf-8 -*-
"""Heat loads of the components in the SIM of the AFM.

Every heat source is one FEM placement. The SIM lists its FEM occurrences in another order than the assembly, so a
placement is recognized by its FEM file and the position of its elements. The load is applied to the null shells on the
bottom of the component. NX applies the given value to every selected element, with "Per Element" and with "Per
Selection Entity". So each element gets the total power divided by the number of elements.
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
SUFFIX = ' Bottom'  # of the element group of a load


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
    """The 2D elements as (element, points), and the limits of the solids."""
    low, high, shells, notes = [1e30]*3, [-1e30]*3, [], set()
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
        size = cc.element_dimension(element, points, notes) if points else None
        if size == 2:
            shells.append((element, points))
        if size != 3:
            continue
        for p in points:
            for k in range(3):
                low[k] = min(low[k], p[k])
                high[k] = max(high[k], p[k])
    return shells, low + high


def bottom(cc, source, shells):
    """The elements in the outermost plane that faces down."""
    down, flat = source['down'], []
    for element, points in shells:
        normal = cc.plane_normal(points)
        if normal is not None and abs(sum(a*b for a, b in zip(normal, down))) > .98:
            flat.append((sum(p[k]*down[k] for p in points for k in range(3))/len(points), element, cc.element_area(points)))
    if not flat:
        raise RuntimeError('%s의 바닥면(%s)에 2D 요소가 없습니다. 열 커플링을 켜고 FEM을 다시 만들어 Null Shell을 넣으세요.'
                           % (source['location'], source['side']))
    box, last = source['box'], max(f[0] for f in flat)
    limit = .02 + 1e-3*max(box[k + 3] - box[k] for k in range(3))
    chosen = [f for f in flat if f[0] > last - limit]
    areas = [f[2] for f in chosen]
    log.w('%s : 바닥면 %s, 요소 %d개, 면적 %.4g mm2, 요소 면적 %.3g - %.3g mm2'
          % (source['name'], source['side'], len(chosen), sum(areas), min(areas), max(areas)))
    return [f[1] for f in chosen]


def match(cc, sim, sources):
    """The bottom elements of every source."""
    wanted = {os.path.splitext(s['fem'])[0].lower() for s in sources}
    found = {}
    for occurrence in cc.find_occurrences(sim, log, set()):
        name = cc.occurrence_file(occurrence).lower()
        if name in wanted:
            job.stage('요소 읽기 ' + name)
            shells, box = read_occurrence(cc, occurrence)
            found.setdefault(name, []).append((shells, box))
    result = []
    for source in sources:
        box = source['box']
        limit = .05 + 1e-4*max(box[k + 3] - box[k] for k in range(3))
        same_place = [o for o in found.get(os.path.splitext(source['fem'])[0].lower(), [])
                      if max(abs(a - b) for a, b in zip(o[1], box)) < limit]
        if len(same_place) != 1:
            raise RuntimeError('SIM에서 소자 위치를 하나로 정하지 못했습니다. %s (%d곳)' % (source['location'], len(same_place)))
        result.append(bottom(cc, source, same_place[0][0]))
    return result


# ---- Load ----
def ours(name, names):
    """names: the loads of the last run and of this one. 1.5.0 to 1.5.2 began theirs with [HEAT] or [HEAT001]."""
    name = (name or '').upper()
    return name in names or name.startswith(('[HEAT]', '[HEAT0', '[HEAT1'))


def remove_old(session, sim, names):
    names = names | {n + SUFFIX.upper() for n in names}
    old = [o for items in (sim.Simulation.Loads, sim.CaeGroups) for o in items if ours(o.Name, names)]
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


def fields_by_name(sim):
    return {(f.Name or '').upper(): f for f in sim.FieldManager.Fields}


def table_field(sim, name, points, watt, second):
    """The total power of the component over time. An existing field of this name gets the new values."""
    fields = sim.FieldManager
    none = null(NXOpen.Fields.Field)
    time = fields.CreateIndependentVariable(none, fields.GetNameVariable('time', second.Measure), second,
                                            False, False, 0.0, False, False, 0.0, False, 0, False, 0.0)
    power = fields.CreateDependentVariable(none, fields.GetNameVariable('heat load', watt.Measure), watt)
    values = [float(v) for point in points for v in point]
    table = fields_by_name(sim).get(name.upper())
    if table is None:
        table = fields.CreateFieldTable(name, [time], [power], values)
        log.w('Field 생성 ' + name)
    else:
        table.EditFieldTable([time], [power], values)
        log.w('Field 갱신 ' + name)
    for t, p in points:
        log.w('  %g s : %g W' % (t, p))
    return table


def remove_unused_fields(sim, names, used):
    for name, field in fields_by_name(sim).items():
        if ours(name, names) and name not in used:
            if sim.FieldManager.DeleteField(field):
                raise RuntimeError('쓰지 않는 발열 Field를 지우지 못했습니다. ' + name)
            log.w('Field 삭제 ' + name)


def add_load(cc, sim, source, elements, watt, second, notes):
    group = source['name'] + SUFFIX
    cc.create_group(sim, group, None, [{'element': e} for e in elements], log, notes)
    group = cc.find_group(sim, group)
    if group is None:
        raise RuntimeError('요소 그룹을 만들지 못했습니다. ' + source['location'])
    kinds = NXOpen.CAE.CaeSetGroupFilterType
    builder = sim.Simulation.CreateBcBuilderForLoadDescriptor('Heat Load', source['name'])
    try:
        builder.BcName = source['name']
        builder.TargetSetManager.SetTargetSetGroup(0, getattr(kinds, 'ShellElement', None) or kinds.Element, group)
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
        cc.set_description(table, text + ' / %d bottom elements' % len(elements), notes)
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
    current = {s['name'].upper() for s in sources}
    names = current | {n.upper() for n in paths['old']}
    remove_old(session, sim, names)
    watt, second = find_unit(sim, 'Watt', 'W'), find_unit(sim, 'Second', 'Sec', 's')
    for source, elements in zip(sources, found):
        job.stage('발열 입력 ' + source['location'])
        add_load(cc, sim, source, elements, watt, second, notes)
    used = {s['name'].upper() for s in sources if s['points']}
    remove_unused_fields(sim, names, used)
    missing = used - set(fields_by_name(sim))
    if missing:
        raise RuntimeError('SIM에서 발열 Field를 찾지 못했습니다. ' + ', '.join(sorted(missing)))
    made = sum(1 for load in sim.Simulation.Loads if (load.Name or '').upper() in current)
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
