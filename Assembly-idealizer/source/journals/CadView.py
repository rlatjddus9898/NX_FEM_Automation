# -*- coding: utf-8 -*-
"""The components of an assembly and where they are. Nothing is changed or saved.

cad.files has the file of every component. cad.places has one line per component in the format of the 3D view, which
puts every finished FEM at its place while the AFM does not exist yet. cad.holes tells which parts reach
into others, see PassingHoles.py. cad.sizes lists the parts that should get a FEM.

The assembly is open here with all its bolts, and the scan for bolts and contacts of the couplings needs nothing else. So
this NX does it while others idealize and mesh, if the program asks for it with scan.1.json. When some FEM was not made
after all, the program asks again with scan.2.json. Coupling.py takes the result.
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import time
import traceback

import NXOpen
import NXOpen.UF

WORK = __WORK__
HERE = os.path.join(WORK, 'cad')
sys.path[:0] = [HERE, WORK]
import PassingHoles  # noqa: E402
import SimCommon  # noqa: E402
from EarlyStart import abandoned  # noqa: E402
from SimCommon import Job, line, load_journal, show, write  # noqa: E402

job = Job(WORK, 'cad')


def matrix(uf, component):
    """Rows of the 3x4 transform from the part to the assembly."""
    try:
        m = uf.Assem.AskTransformOfOcc(component.Tag)
    except TypeError:
        m = [[float('nan')]*4 for _ in range(4)]
        uf.Assem.AskTransformOfOcc(component.Tag, m)
    flat = [float(v) for row in m for v in (row if hasattr(row, '__len__') else [row])]
    if len(flat) != 16 or any(v != v for v in flat):
        raise RuntimeError('부품 배치를 읽지 못했습니다. ' + component.DisplayName)
    return flat[:12]


def has_solid(part):
    return any(body.IsSolidBody and not getattr(body, 'IsOccurrence', False) for body in part.Bodies)


def walk(uf, parent, number, lines, files, errors, depth=0):
    if depth > 100:
        raise RuntimeError('조립 계층이 너무 깊습니다.')
    for child in parent.GetChildren():
        job.brief('배치 읽기 · 부품 %d개' % len(lines))
        place = len(lines) + 1
        part = None
        try:
            part = child.Prototype
        except NXOpen.NXException:
            pass
        name = os.path.basename(part.FullPath) if hasattr(part, 'FullPath') else ''
        state = '억제' if child.IsSuppressed else '' if name else '로드 안 됨'
        cells = [place, number, line(child.DisplayName), name, '', state]
        if state == '':
            # The couplings need cad.files, so one unreadable part must not end the walk.
            try:
                if has_solid(part):
                    cells += matrix(uf, child)
                else:
                    cells[5] = '하위 조립품'
            except Exception as ex:
                cells[5] = '배치 모름'
                errors.append('%s: %s' % (name, line(ex)))
        lines.append(cells)
        files.append([place, number, line(child.DisplayName), part.FullPath if name else ''])
        if state == '':
            walk(uf, child, place, lines, files, errors, depth + 1)


def factor(part):
    return 25.4 if part.PartUnits == NXOpen.BasePart.Units.Inches else 1.


def modeling(uf):
    """NX Python calls it Modeling, as NX_Assy_37.py has it. Its Modl has no AskFaceData."""
    return getattr(uf, 'Modeling', None) or uf.Modl


def solids(part):
    return [body for body in part.Bodies if body.IsSolidBody and not getattr(body, 'IsOccurrence', False)]


def size_of(uf, part):
    """The box around the solids of a part in mm, or nothing."""
    try:
        boxes = [[float(v)*factor(part) for v in modeling(uf).AskBoundingBox(body.Tag)] for body in solids(part)]
        return [max(b[k + 3] for b in boxes) - min(b[k] for b in boxes) for k in range(3)]
    except Exception:
        return []


def wanted_parts(uf, top, excluded):
    """By file name the size of every part that gets a FEM: it has a solid, and neither it nor what it is in is excluded."""
    found, seen = {}, set()

    def look(component, depth=0):
        for child in component.GetChildren():
            if child.IsSuppressed or depth > 100:
                continue
            try:
                part = child.Prototype
                name = os.path.basename(part.FullPath)
            except (NXOpen.NXException, AttributeError):
                continue
            if name in seen or excluded(name):
                continue
            seen.add(name)
            if has_solid(part):
                found[name] = size_of(uf, part)
            look(child, depth + 1)
    if has_solid(top):
        found[os.path.basename(top.FullPath)] = size_of(uf, top)
    look(top.ComponentAssembly.RootComponent)
    return found


def passing_holes(uf, top, limit, excluded):
    """Every placed part with its neighbours. Excluded ones only explain why a hole is filled, except spacers."""
    places, shapes, unread = [], {}, []
    model = modeling(uf)

    def add(part, m, counts):
        name = os.path.basename(part.FullPath)
        if name not in shapes:
            job.brief('홀을 지나가는 부품 찾기 · 형상 읽기 %d개' % len(shapes))
            shapes[name] = [PassingHoles.Shape(body, model, factor(part), limit) for body in solids(part)]
            lost = sum(shape.unread for shape in shapes[name])
            if lost:
                unread.append('%s의 면과 모서리 %d개를 읽지 못함' % (name, lost))
        places.append((name, m, counts or bool(PassingHoles.SPACER.search(name))))

    def look(component, counts, depth=0):
        for child in component.GetChildren():
            if child.IsSuppressed or depth > 100:
                continue
            try:
                part = child.Prototype
                name = os.path.basename(part.FullPath)
            except (NXOpen.NXException, AttributeError):
                continue
            # Nothing below an excluded assembly gets a FEM.
            kept = counts and not excluded(name)
            try:
                if has_solid(part):
                    add(part, tuple(v*factor(top) if i % 4 == 3 else v for i, v in enumerate(matrix(uf, child))), kept)
            except Exception as ex:
                unread.append('%s: %s' % (name, line(ex)))
            look(child, kept, depth + 1)
    if has_solid(top):
        add(top, (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0), True)
    look(top.ComponentAssembly.RootComponent, True)
    return PassingHoles.find(places, shapes, lambda done, total: job.brief('홀을 지나가는 부품 찾기 %d/%d' % (done, total))), unread, shapes


def main():
    path = job.read()['input']
    session, uf = NXOpen.Session.GetSession(), NXOpen.UF.UFSession.GetUFSession()
    options = session.Parts.LoadOptions
    options.AbortOnFailure = False
    options.AllowSubstitution = False
    options.SetSearchDirectories([os.path.dirname(path)], [True])
    options.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories
    options.ComponentsToLoad = NXOpen.LoadOptions.LoadComponents.All
    options.PartLoadOption = NXOpen.LoadOptions.LoadOption.FullyLoad
    job.stage('조립품 열기')
    top = show(session, path)
    lines, files, errors = [], [], []
    if has_solid(top):
        lines.append([1, 0, line(top.Leaf), os.path.basename(top.FullPath), '', '', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0])
    root = top.ComponentAssembly.RootComponent
    if root is not None:
        walk(uf, root, 0, lines, files, errors)
    for name, rows in (('files', files), ('places', lines)):
        # Renamed, so that the program never reads half a list.
        with io.open(job.at(name + '.tmp'), 'w', encoding='utf-8') as file:
            file.write(''.join('\t'.join('%s' % c for c in cells) + '\n' for cells in rows))
        os.rename(job.at(name + '.tmp'), job.at(name))
    if root is not None:
        try:
            with io.open(os.path.join(WORK, 'job.json'), encoding='utf-8-sig') as file:
                request = json.load(file)
            spec = importlib.util.spec_from_file_location('Idealize', os.path.join(WORK, 'Idealize.py'))
            rules = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(rules)
            words = rules.journal.exclusion_list(request['exclude_text'])

            def excluded(name):
                return rules.excluded_name(name, words)
            write(job.at('sizes.tmp'), ''.join('\t'.join([name] + ['%r' % v for v in size]) + '\n' for name, size in wanted_parts(uf, top, excluded).items()))
            os.replace(job.at('sizes.tmp'), job.at('sizes'))
            if request['hole_mm'] > 0:
                holes, unread, shapes = passing_holes(uf, top, request['hole_mm'], excluded)
                write(job.at('holes'), json.dumps({name.casefold(): rows for name, rows in holes.items()}, ensure_ascii=False))
                write(job.at('unread'), '\n'.join(unread))
                spacers = {name for name in shapes if PassingHoles.SPACER.search(name)}
                reached = {row[2] for rows in holes.values() for row in rows}
                write(job.at('spacers'), '%d/%d' % (len(spacers & reached), len(spacers)))
        except Exception as ex:
            traceback.print_exc()
            write(job.at('noholes'), '부품이 지나가는 홀을 찾지 못해 모두 메웁니다. ' + line(ex))
    return '%d개 부품의 배치를 읽지 못함. %s' % (len(errors), errors[0]) if errors else ''


def scan(ask, folder):
    """The scan of Coupling.py. Its result is the same without the AFM, because it only reads the CAD assembly."""
    paths = ask.read()
    if not os.path.isdir(folder):
        os.mkdir(folder)
        for name in ('nx_boltscan.py', 'ScanSteps.py', 'bolt_scan.json'):
            shutil.copyfile(os.path.join(WORK, 'scan.1', name), os.path.join(folder, name))
    SimCommon.prepare_scan(folder, ask, paths)
    # Settings beside the user's assembly are not for this program. Coupling.py works in the result folder, which has none.
    steps = load_journal(folder, 'ScanSteps')
    for name in ('load_config', 'load_thermal_parts'):
        setattr(steps.module, name, lambda part, log, plain=getattr(steps.module, name): plain(None, log))
    steps.main()
    if not os.path.isfile(os.path.join(folder, SimCommon.JOINTS)):
        raise RuntimeError('조인트 목록이 없습니다.')


def scans():
    number = 1
    while not abandoned(WORK) and not os.path.exists(os.path.join(WORK, 'scan.end')):
        ask = Job(WORK, 'scan.%d' % number)
        if os.path.exists(ask.at('json')):
            ask.run(lambda: scan(ask, os.path.join(WORK, 'scan.%d' % number)))
            number += 1
        else:
            time.sleep(.05)


job.run(main)
if job.read().get('scan'):
    scans()
