# -*- coding: utf-8 -*-
"""The CAD shapes of an assembly for the live comparison. Nothing is changed or saved.

The triangles come from capture_mesh of NX_Assy_37.py, which also makes panel's CAD preview.
cad.files has the file of every component. cad.places has one line per component in the format of the 3D view. Then every part gets cad_<n>.view and a line
in cad.tsv as soon as it is ready.
"""
import collections
import io
import os
import struct
import sys

import NXOpen
import NXOpen.UF

WORK = __WORK__
HERE = os.path.join(WORK, 'cad')
sys.path.insert(0, HERE)
from SimCommon import Job, line, load_journal, show  # noqa: E402

job = Job(WORK, 'cad')


class Report:
    """What capture_mesh expects of a report and its monitor."""
    mesh_label = 'CAD 형상'

    def __init__(self):
        self.monitor = self

    def row(self, *cells):
        with io.open(job.at('log'), 'a', encoding='utf-8') as file:
            file.write(' '.join('%s' % c for c in cells) + '\n')

    def update(self, stage, done=None, total=0, unit='', force=False):
        job.stage(self.mesh_label)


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


def solids(assy, part):
    return [body for body in assy.local_bodies(part) if body.IsSolidBody]


def walk(assy, uf, parent, number, lines, files, parts, depth=0):
    if depth > 100:
        raise RuntimeError('조립 계층이 너무 깊습니다.')
    for child in parent.GetChildren():
        job.stage('조립 배치 읽기')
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
            if solids(assy, part):
                cells += matrix(uf, child)
                parts.setdefault(part.FullPath, part)
            else:
                cells[5] = '하위 조립품'
        lines.append(cells)
        files.append([place, number, line(child.DisplayName), part.FullPath if name else ''])
        if state == '':
            walk(assy, uf, child, place, lines, files, parts, depth + 1)


def color(part, bodies):
    """The most frequent face colour as 0xRRGGBB, or -1."""
    try:
        faces = collections.Counter(face.Color for body in bodies for face in body.GetFaces())
        rgb = part.Colors.Find(faces.most_common(1)[0][0]).GetRgb()
        values = [float(getattr(rgb, name)) for name in 'RGB']
        if max(values) <= 1:
            values = [255*v for v in values]
        red, green, blue = (int(round(min(255, max(0, v)))) for v in values)
        return red << 16 | green << 8 | blue
    except Exception:
        return -1


def main():
    request = job.read()
    path = request['input']
    session, uf = NXOpen.Session.GetSession(), NXOpen.UF.UFSession.GetUFSession()
    assy = load_journal(HERE, 'NX_Assy_37')
    assy.NXOpen = NXOpen  # Its own main would import it.
    # A view needs fewer triangles than the review of one part.
    assy._MESH_SETTINGS = ((.2, 20.), (1., 32.), (4., 48.))
    assy._MESH_LIMIT = 40000
    options = session.Parts.LoadOptions
    options.AbortOnFailure = False
    options.AllowSubstitution = False
    options.SetSearchDirectories([os.path.dirname(path)], [True])
    options.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.SearchDirectories
    options.ComponentsToLoad = NXOpen.LoadOptions.LoadComponents.All
    options.PartLoadOption = NXOpen.LoadOptions.LoadOption.FullyLoad
    job.stage('조립품 열기')
    top = show(session, path)
    lines, files, parts = [], [], collections.OrderedDict()
    if solids(assy, top):
        lines.append([1, 0, line(top.Leaf), os.path.basename(top.FullPath), '', '', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0])
        parts[top.FullPath] = top
    root = top.ComponentAssembly.RootComponent
    if root is not None:
        walk(assy, uf, root, 0, lines, files, parts)
    for name, rows in (('files', files), ('places', lines)):
        # Renamed, so that the program never reads half a list.
        with io.open(job.at(name + '.tmp'), 'w', encoding='utf-8') as file:
            file.write(''.join('\t'.join('%s' % c for c in cells) + '\n' for cells in rows))
        os.rename(job.at(name + '.tmp'), job.at(name))
    if not request['shapes']:
        return ''
    report = Report()
    for number, (source, part) in enumerate(parts.items()):
        name, error = os.path.basename(source), ''
        report.mesh_label = 'CAD 읽기 %d/%d · %s' % (number + 1, len(parts), name)
        try:
            # The STL writers work on the displayed part.
            shown = show(session, source)
            mesh = assy.capture_mesh(shown, uf, report)
            with io.open(os.path.join(WORK, 'cad_%d.view' % number), 'wb') as file:
                file.write(struct.pack('<4i', 0x31575641, 1, color(shown, solids(assy, shown)), mesh['triangles']))
                file.write(mesh['data'])
        except Exception as ex:
            error = line(ex)
            report.row(name, error)
        with io.open(job.at('tsv'), 'a', encoding='utf-8') as file:
            file.write('%d\t%s\t%s\n' % (number, name, error or 'OK'))
    return ''


job.run(main)
