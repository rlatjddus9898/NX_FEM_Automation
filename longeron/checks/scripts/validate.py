"""Reopen the two test kit fixtures with Open CASCADE and pyNastran."""
import csv
import io
import sys
import tempfile
import zipfile
from pathlib import Path

import cadquery as cq
from pyNastran.bdf.bdf import BDF

root = Path(__file__).resolve().parents[2]


def check(directory):
    cad = io.StringIO()
    table = csv.writer(cad, lineterminator='\n')
    table.writerow(['case_deg', 'file', 'valid', 'solids', 'shells', 'faces', 'volume_mm3'])
    mesh = []
    for angle in ('90', '120'):
        folder = directory / angle
        shapes = sorted(folder.glob('*.step'))
        if len(shapes) != 5:
            raise ValueError(f'{angle}: expected five STEP files')
        volumes = {}
        for step in shapes:
            shape = cq.importers.importStep(str(step)).val()
            solids = shape.Solids()
            if not shape.isValid() or not shape.Faces():
                raise ValueError(step.name)
            vols = sum(s.Volume() for s in solids)
            volumes[step.name] = vols
            table.writerow([angle, step.name, 'PASS', len(solids), len(shape.Shells()), len(shape.Faces()), f'{vols:.5f}'])
        for a, b in [('00_source', '02_rectified'), ('03_replaced', '04_split')]:
            if abs(volumes[a+'.step'] - volumes[b+'.step']) > 0.001:
                raise ValueError(f'{angle}: volume mismatch at {b}')
        model = BDF(debug=False)
        model.read_bdf(str(folder/'06_longeron.bdf'), validate=True, xref=True)
        elements = list(model.elements.values())
        if not elements or any(e.type != 'CQUAD4' or len(set(e.node_ids)) != 4 or e.Area() <= 0 for e in elements):
            raise ValueError(f'{angle}: bad QUAD')
        if set(model.nodes) != {n for e in elements for n in e.node_ids}:
            raise ValueError(f'{angle}: unreferenced node')
        if model.materials[1].rho != 2700 or model.thermal_materials[1].k != 167:
            raise ValueError('Unexpected example material')
        with (folder/'quality.csv').open(encoding='utf-8-sig') as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != len(elements) or any(r['result'] != 'PASS' for r in rows):
            raise ValueError('Element count or quality report mismatch')
        mesh.append(f'PASS {angle} deg | GRID {len(model.nodes)} | CQUAD4 {len(elements)} | PSHELL {len(model.properties)} | mass {sum(e.Mass() for e in elements):.8f} kg')
    return cad.getvalue(), '\n'.join(mesh) + '\n'


def examples(target):
    if (root/'examples').is_dir():
        return root/'examples'
    with zipfile.ZipFile(root/'dist/Longeron_TestKit.zip') as kit:
        for angle in ('90', '120'):
            folder = target/angle
            folder.mkdir()
            for filename in ('00_source.step','02_rectified.step','03_replaced.step','04_split.step','05_sheets.step','06_longeron.bdf','quality.csv'):
                (folder/filename).write_bytes(kit.read('examples/'+angle+'/'+filename))
    return target


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        cad, mesh = check(examples(Path(tmp)))
    print(cad + mesh, end='')
    if '--compare' in sys.argv:
        for filename, output in [('cad_check.csv', cad), ('independent_check.txt', mesh)]:
            if output != (root/'checks'/filename).read_text(encoding='utf-8'):
                sys.exit('Result differs from the recorded 2.0 examples: '+filename)
