# -*- coding: utf-8 -*-
"""The components of an assembly and where they are. Nothing is changed or saved.

cad.files has the file of every component. cad.places has one line per component in the format of the 3D view, which
puts every finished FEM at its place while the AFM does not exist yet.
"""
import io
import os
import sys

import NXOpen
import NXOpen.UF

WORK = __WORK__
HERE = os.path.join(WORK, 'cad')
sys.path.insert(0, HERE)
from SimCommon import Job, line, show  # noqa: E402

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
    return '%d개 부품의 배치를 읽지 못함. %s' % (len(errors), errors[0]) if errors else ''


job.run(main)
