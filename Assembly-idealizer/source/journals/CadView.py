# -*- coding: utf-8 -*-
"""The components of an assembly and where they are. Nothing is changed or saved.

cad.files has the file of every component. cad.places has one line per component in the format of the 3D view, which
puts every finished FEM at its place while the AFM does not exist yet. cad.holes tells which parts reach
into others, see PassingHoles.py.
"""
import importlib.util
import io
import json
import os
import sys
import traceback

import NXOpen
import NXOpen.UF

WORK = __WORK__
HERE = os.path.join(WORK, 'cad')
sys.path.insert(0, HERE)
import PassingHoles  # noqa: E402
from SimCommon import Job, line, show, write  # noqa: E402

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


def passing_holes(uf, top, limit, excluded):
    """Every placed part with its neighbours. Excluded ones only explain why a hole is filled, except spacers."""
    places, shapes, unread = [], {}, []
    # NX Python calls it Modeling, as NX_Assy_37.py has it. Its Modl has no AskFaceData.
    model = getattr(uf, 'Modeling', None) or uf.Modl

    def add(part, m, counts):
        name = os.path.basename(part.FullPath)
        if name not in shapes:
            job.brief('홀을 지나가는 부품 찾기 · 형상 읽기 %d개' % len(shapes))
            shapes[name] = [PassingHoles.Shape(body, model, factor(part), limit) for body in part.Bodies
                            if body.IsSolidBody and not getattr(body, 'IsOccurrence', False)]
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
            if request['hole_mm'] > 0:
                spec = importlib.util.spec_from_file_location('Idealize', os.path.join(WORK, 'Idealize.py'))
                rules = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(rules)
                words = rules.journal.exclusion_list(request['exclude_text'])
                holes, unread, shapes = passing_holes(uf, top, request['hole_mm'], lambda name: rules.excluded_name(name, words))
                write(job.at('holes'), json.dumps({name.casefold(): rows for name, rows in holes.items()}, ensure_ascii=False))
                write(job.at('unread'), '\n'.join(unread))
                spacers = {name for name in shapes if PassingHoles.SPACER.search(name)}
                reached = {row[2] for rows in holes.values() for row in rows}
                write(job.at('spacers'), '%d/%d' % (len(spacers & reached), len(spacers)))
        except Exception as ex:
            traceback.print_exc()
            write(job.at('noholes'), '부품이 지나가는 홀을 찾지 못해 모두 메웁니다. ' + line(ex))
    return '%d개 부품의 배치를 읽지 못함. %s' % (len(errors), errors[0]) if errors else ''


job.run(main)
