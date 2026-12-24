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
import math
import os
import re
import shutil
import struct
import sys
import time

import NXOpen

WORK = __WORK__
HERE = os.path.join(WORK, 'coupling')
sys.path[:0] = [HERE, WORK]
from EarlyStart import abandoned, wait  # noqa: E402
from SimCommon import JOINTS, Job, line, load_journal, new_sim, open_afm, prepare_scan, save, settings, write, coupling_name, rename  # noqa: E402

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
    """The part whose FEM most of the elements belong to: 3_3V_DC-DC-Converter_i_fem1.fem is 3_3V_DC-DC-Converter."""
    files = collections.Counter(item['file'] for item in elements)
    name = files.most_common(1)[0][0] if files else ''
    # Teamcenter files are read as @DB/item/revision.
    return re.sub(r'_i(_fem\d+)?$', '', name.split('/')[1] if name.startswith('@DB/') else name)


def kind_of(row):
    """bolt, bond or near: two faces with a gap, as ScanSteps.py notes them."""
    return 'near' if row['kind'] == 'bond' and '떨어져 마주' in (row.get('note') or '') else row['kind']


def joint_list():
    try:
        with io.open(os.path.join(HERE, JOINTS), encoding='utf-8-sig', newline='') as file:
            return list(csv.DictReader(file))
    except (OSError, ValueError):
        return []


class Planned:
    """An element group that is made as soon as both parts of its coupling are known."""

    def __init__(self, name, label):
        self.Name, self.label = name, label


class Coated:
    """A placed FEM that offers the journal only its 2D elements, numbered from 1."""

    def __init__(self, occurrence, elements):
        self.occurrence, self.elements = occurrence, elements

    def __getattr__(self, name):
        return getattr(self.occurrence, name)

    def Find(self, name):
        return self.elements[int(name[8:-1]) - 1]


def coat_labels(path):
    """PartFem.cs lists the labels of the surface coat when it makes the FEM. Empty without that list."""
    try:
        with io.open(os.path.join(os.path.dirname(path), 'afm_view', os.path.basename(path) + '.shells'), encoding='utf-8-sig') as file:
            ranges = [text.split('-') for text in file.read().split()]
        return [label for first, last in ranges for label in range(int(first), int(last) + 1)]
    except (OSError, ValueError):
        return []


def coated(module, occurrence, labels, told):
    """(Coated, '') or, when the placed FEM does not have exactly these elements, (None, the reason)."""
    if not labels:
        return None, '2D 요소 번호 없음'
    elements = []
    for label in labels:
        ok, element = module.call(occurrence.Find, 'Element[%d]' % label)
        if not ok or element is None:
            return None, '요소 %d 없음' % label
        elements.append(element)
        told(len(elements), len(labels))
    if len(set(module.get_attr(e, 'Tag') or id(e) for e in elements)) < len(elements):
        return None, '같은 요소가 두 번 나옴'
    # Other labels in the assembly would lead to solid elements.
    for element in elements[::max(1, len(elements)//20)]:
        if module.element_dimension(element, module.element_points(element, set()), set()) != 2:
            return None, '2D가 아닌 요소'
    return Coated(occurrence, elements), ''


def early_scan(number):
    """Whether CadView.py has done the scan. Its files then are those of this run."""
    if not number:
        return False
    other = Job(WORK, 'scan.%d' % number)
    text = ''
    while not os.path.exists(other.at('ok')):
        if os.path.exists(other.at('error')) or abandoned(WORK):
            return False
        try:
            with io.open(other.at('stage'), encoding='utf-8') as file:
                text = file.read() or text
        except OSError:
            pass
        stage(text or '볼트와 접촉면 찾기')
        time.sleep(.1)
    stage('스캔 결과 읽기')
    folder = os.path.join(WORK, 'scan.%d' % number)
    for name in os.listdir(folder):
        if name.startswith('nx_bolt_scan'):
            # Without its old time. The journal takes no list that was there before.
            shutil.copyfile(os.path.join(folder, name), os.path.join(HERE, name))
    return True


class Mesh:
    """What the journal asks of the mesh of an element."""

    def __init__(self, module, real):
        self.Tag, self.Name = module.get_attr(real, 'Tag'), module.named(real)


class Quick:
    """A triangle whose corners are known without asking NX. NX only gives those that go into a group."""
    __slots__ = 'Tag', 'Mesh', 'points', 'label', 'find'
    Shape = 'Tri'

    def __init__(self, tag, mesh, points, label, find):
        self.Tag, self.Mesh, self.points, self.label, self.find = tag, mesh, points, label, find


def frame(points):
    """An origin and three axes at right angles, from three points of a body that are far from each other."""
    def less(a, b): return [x - y for x, y in zip(a, b)]
    def dot(a, b): return sum(x*y for x, y in zip(a, b))
    def unit(a): return [x/dot(a, a)**.5 for x in a]
    def cross(a, b): return [a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]]
    first, second, third = points
    u = unit(less(second, first))
    w = unit(cross(u, less(third, first)))
    return first, (u, cross(w, u), w)


def far_apart(points):
    """The numbers of three points that span the body."""
    def off(a, b): return sum((x - y)**2 for x, y in zip(a, b))
    first = 0
    second = max(range(len(points)), key=lambda i: off(points[i], points[first]))
    a, b = points[first], points[second]
    way = [y - x for x, y in zip(a, b)]

    def aside(i):
        d = [x - y for x, y in zip(points[i], a)]
        along = sum(x*y for x, y in zip(d, way))/(sum(x*x for x in way) or 1)
        return sum((x - along*y)**2 for x, y in zip(d, way))
    return first, second, max(range(len(points)), key=aside)


CLOSE = 1e-5  # mm. The corners of an element in NX and those computed here.
COAT = struct.Struct('<ii9d')


def quick(module, occurrence, path, coats):
    """
    (Coated, '') with the coat of a placed FEM, or (None, the reason). PartFem.cs has written the corners of every element
    as they are in the FEM. NX tells where some of them are in the assembly, and all of those must fit one and the same movement.
    """
    if path not in coats:
        try:
            with open(os.path.join(WORK, os.path.basename(path) + '.coat'), 'rb') as file:
                coats[path] = [(row[0], row[1], (row[2:5], row[5:8], row[8:11])) for row in COAT.iter_unpack(file.read())]
        except (OSError, struct.error):
            coats[path] = []
    rows = coats[path]
    if not rows:
        return None, '요소 좌표 없음'

    def ask(label):
        ok, element = module.call(occurrence.Find, 'Element[%d]' % label)
        points = module.element_points(element, set()) if ok and element is not None else []
        if len(points) != 3 or module.element_dimension(element, points, set()) != 2:
            raise ValueError('요소 %d이 다름' % label)
        return element, points
    # The first of every mesh, and others from everywhere.
    firsts = {}
    for number, row in enumerate(rows):
        firsts.setdefault(row[1], number)
    numbers = sorted(set(firsts.values()) | set(range(0, len(rows), max(1, len(rows)//20))) | {len(rows) - 1})
    try:
        real = dict((number, ask(rows[number][0])) for number in numbers)
        here = [p for number in numbers for p in rows[number][2]]
        there = [p for number in numbers for p in real[number][1]]
        three = far_apart(here)
        (o, axes), (origin, moved) = frame([here[i] for i in three]), frame([there[i] for i in three])
    except (ValueError, ZeroDivisionError) as ex:
        return None, line(ex)
    turn = [[sum(moved[k][r]*axes[k][c] for k in range(3)) for c in range(3)] for r in range(3)]
    (a, b, c), (d, e, f), (g, h, i) = turn
    x0, y0, z0 = [origin[r] - sum(turn[r][c]*o[c] for c in range(3)) for r in range(3)]

    def move(p):
        x, y, z = p
        return (a*x + b*y + c*z + x0, d*x + e*y + f*z + y0, g*x + h*y + i*z + z0)
    if any(abs(p - q) > CLOSE for mine, theirs in zip(here, there) for p, q in zip(move(mine), theirs)):
        return None, '요소 위치가 다름'
    meshes = dict((mesh, Mesh(module, module.get_attr(real[number][0], 'Mesh') or module.get_attr(real[number][0], 'OwningMesh'))) for mesh, number in firsts.items())
    corners = {}
    for _, _, points in rows:
        for p in points:
            if p not in corners:
                corners[p] = move(p)
    place = id(occurrence)
    return Coated(occurrence, [Quick((place, label), meshes[mesh], [corners[p] for p in points], label, occurrence.Find) for label, mesh, points in rows]), ''


def faster(module):
    """The journal calls these for every element at every contact and bolt. The same sums without its loops."""
    plain_place, plain_normal = module.patch_place, module.plane_normal

    def patch_place(patch, point):
        if patch.get('shape') == 'cylinder':
            return plain_place(patch, point)
        (x, y, z), (px, py, pz), normal = point, patch['point'], patch['normal']
        (a, b, c), (d, e, f), (g, h, i) = normal, patch['u'], patch['v']
        x, y, z = x - px, y - py, z - pz
        return x*a + y*b + z*c, x*d + y*e + z*f, x*g + y*h + z*i, normal

    def place(item, point, axis):
        (x, y, z), (px, py, pz), (a, b, c) = item['centroid'], point, axis
        x, y, z = x - px, y - py, z - pz
        along = x*a + y*b + z*c
        return along, math.sqrt(max(0., x*x + y*y + z*z - along*along))

    def plane_normal(points):
        if len(points) != 3:
            return plain_normal(points)
        (x, y, z), (a, b, c), (d, e, f) = points
        a, b, c, d, e, f = a - x, b - y, c - z, d - x, e - y, f - z
        p, q, r = b*f - c*e, c*d - a*f, a*e - b*d
        length = math.sqrt(p*p + q*q + r*r)
        # A sliver, or two corners in one place.
        return plain_normal(points) if length < 1e-6 else (p/length, q/length, r/length)
    module.patch_place, module.place, module.plane_normal = patch_place, place, plane_normal


def watch(module, scanned):
    """Records what the journal creates. Its own functions do the work. scanned: the number of the early scan, or 0."""
    members, made, broken, bonds, renamed = {}, {}, {}, set(), {}
    names, seen, left = {}, [], set()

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
    scan, collect, group, find, coupling = module.run_bolt_scan, module.collect_elements, module.create_group, module.find_group, module.create_coupling
    planned = {}

    def run_bolt_scan(config, log):
        stage('볼트와 접촉면 찾기')
        done = early_scan(scanned) or scan(config, log)
        for row in joint_list():
            if row['kind'] == 'bond':
                bonds.add(row['pair'])
                row['value'] = ''
            wanted = row['confidence'] != '낮음'
            if wanted:
                names[row['pair']] = '%s ↔ %s' % (line(row['primary']), line(row['secondary']))
            tell('plan', row['pair'], row['primary'], row['secondary'], row['value'], kind_of(row), row['size'], row['bolt_count'],
                 '' if wanted else '신뢰도 낮음, ' + (row['why'] or '이유 없음'))
        follow(log)
        return done

    def collect_elements(occurrences, config, log, notes):
        """The journal asks NX for every element of every placed FEM, one by one. Where the labels of the coat are known,
        it only gets those. Everything else about the elements is still read by the journal."""
        plain_fem, plain_points = module.occurrence_fem, module.element_points
        wanted = set(int(v) for v in config.get('element_dimensions') or [])
        fems, text, count = [0], ['2D 요소 읽기'], [0]
        stage(text[0])
        labels, sources, real, slow, coats, quickly = {}, [], {}, [], {}, 0
        for number, occurrence in enumerate(occurrences):
            source = occurrence
            if wanted == {2} and not plain_fem(occurrence)[1]:
                path = '%s' % (module.get_attr(module.get_attr(module.get_attr(occurrence, 'Prototype'), 'OwningPart'), 'FullPath') or '')
                if path not in labels:
                    labels[path] = coat_labels(path)
                where = '2D 요소 찾기 %d/%d · %s' % (number + 1, len(occurrences), module.occurrence_file(occurrence))
                stage(where)
                source, why = quick(module, occurrence, path, coats)
                if source is None:
                    source, slower = coated(module, occurrence, labels[path], lambda n, all_: n % 50 or job.brief('%s · %s/%s' % (where, format(n, ','), format(all_, ','))))
                    why = slower and why + ', ' + slower
                else:
                    quickly += 1
                if source is None:
                    source = occurrence
                    slow.append('%s (%s)' % (module.occurrence_file(occurrence), why))
                else:
                    real.update((id(e), label) for e, label in zip(source.elements, labels[path]))
            sources.append(source)
        write(at('slow'), '\n'.join(slow))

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
            if type(element) is Quick:
                return element.points
            # The journal drops solid elements after it has read all their nodes. Their type alone is enough.
            dimension = module.element_dimension(element, [], notes) if wanted else None
            if dimension == 3 and 3 not in wanted:
                key = '3D 뺌'
                module.ELEMENT_STATS[key] = module.ELEMENT_STATS.get(key, 0) + 1
                return []
            return plain_points(element, notes)
        module.occurrence_fem, module.element_points = occurrence_fem, element_points
        try:
            found = collect(sources, config, log, notes)
            for item in found:
                item['label'] = real.get(id(item['element']), item['label'])
            log.w('  2D 요소만 읽은 FEM %d 개 (좌표를 계산한 FEM %d 개), 모든 요소를 읽은 FEM %d 개%s' % (len(sources) - sum(s is o for s, o in zip(sources, occurrences)), quickly, len(slow),
                                                                    ''.join('\n    ' + text for text in slow)))
            return found
        finally:
            module.occurrence_fem, module.element_points = plain_fem, plain_points

    # 성연's rule: the groups of [TC][001][A_2_B] are [TC][001][A_2_B] with the elements of A and [TC][001][B_2_A] with those of B.
    # The journal asks for the first group before it tells the second, so both are made when it comes to the coupling.
    def create_group(part, name, label, elements, log, notes):
        members[name] = elements
        planned[name] = Planned(name, label)

    def find_group(part, name):
        return planned.get(name) or find(part, name)

    def make_group(part, name, plan, elements, *rest):
        def tag(item):
            return module.get_attr(item, 'Tag') or id(item)
        for item in elements:
            if type(item['element']) is Quick:
                ok, found = module.call(item['element'].find, 'Element[%d]' % item['element'].label)
                if not ok or found is None:
                    raise RuntimeError('요소 %d을 찾지 못했습니다.' % item['element'].label)
                item['element'] = found
        before = set(tag(g) for g in part.CaeGroups)
        group(part, name, plan.label, elements, *rest)
        fresh = [g for g in part.CaeGroups if tag(g) not in before]
        if not fresh:
            raise RuntimeError('만든 그룹을 찾지 못했습니다: ' + name)
        return fresh[-1]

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
        try:
            titles = [name, coupling_name(pair, *ends[::-1])]
            if titles[0].casefold() == titles[1].casefold():
                titles[1] += ' (2)'  # Two equal parts.
            primary, secondary = [make_group(part, title, g, side, rest[2], rest[3]) if isinstance(g, Planned) else g
                                  for title, g, side in zip(titles, (primary, secondary), sides)]
        except Exception as ex:
            broken[pair] = line(ex)
            tell('failed', pair, broken[pair])
            raise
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
    module.create_group, module.find_group, module.create_coupling = create_group, find_group, create_coupling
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
    joints = os.path.join(HERE, JOINTS)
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
            if kind_of(row) == 'near':
                note = row['note'] + ', ' + note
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
        rows.append([state, pair, name, ends[0], ends[1], value, kind_of(row), row['size'], row['bolt_count'], note,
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
    settings(os.path.join(HERE, 'create_couplings.json'), dry_run=False, run_scan=True, scan_path=os.path.join(HERE, 'ScanSteps.py'), joints_path='',
             element_label_limit=1000000000)
    prepare_scan(HERE, job, paths)
    module = load_journal(HERE)
    faster(module)
    made, broken, renamed = watch(module, paths['scan'])
    module.main()
    stage('결과 정리')
    results(module, made, broken, renamed, set(name.casefold() for name in paths['skipped']))
    stage('SIM 저장')
    save(sim)
    return ', '.join(filter(None, (note, '커플링 %d개의 이름을 NX가 바꿈 (결과 목록 참고)' % len(renamed) if renamed else '')))


if wait(WORK, 'coupling') is not None:
    job.run(main)
