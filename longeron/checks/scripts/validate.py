"""Reopen both demonstration fixtures in Open CASCADE.

Pass --cad-only to skip the optional pyNastran BDF check. --compare uses local
recorded values, so only compare when the records are from the same release.
"""
import csv
import math
import io
import sys
import tempfile
import zipfile
from pathlib import Path

import cadquery as cq

root = Path(__file__).resolve().parents[2]


def check_faces(folder, shape):
    """Match each planned four-corner region to a separate face in the re-opened STEP."""
    with (folder/'shell_regions.csv').open(encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    faces = [[v.toTuple() for v in face.Vertices()] for face in shape.Faces()]
    if len(rows) != len(faces) or any(len(face) != 4 for face in faces):
        raise ValueError(f'{folder.name}: split face count or topology mismatch')
    for row in rows:
        points = [tuple(map(float, row[f'point{i}_mm'].split())) for i in range(1,5)]
        matches = [i for i,face in enumerate(faces)
                   if all(any(math.dist(corner,p)<1e-5 for p in face) for corner in points)]
        if len(matches) != 1:
            raise ValueError(f'{folder.name}: split face {row["id"]} missing or duplicated in STEP')
        del faces[matches[0]]


def check_sections(folder):
    """Check common cut planes, local CAD coverage and shell offsets in the examples."""
    from collections import defaultdict
    def read(name):
        with (folder/name).open(encoding='utf-8-sig') as stream:
            return list(csv.DictReader(stream))
    cuts = read('shell_planes.csv')
    stations = [float(r['station_mm']) for r in cuts]
    if len(stations) < 2 or stations != sorted(set(stations)):
        raise ValueError('Missing or unordered split stations')
    axis = tuple(float(cuts[0]['n'+k]) for k in 'xyz')
    origin = tuple(float(cuts[0]['origin_'+k+'_mm']) for k in 'xyz')
    if abs(math.hypot(*axis)-1) > 1e-8:
        raise ValueError('Invalid plane normal')
    for s, row in zip(stations, cuts):
        xyz = tuple(float(row['origin_'+k+'_mm']) for k in 'xyz')
        if not row['reason'] or math.dist(axis, [float(row['n'+k]) for k in 'xyz']) > 1e-8 or \
                math.dist(xyz, [p+(s-stations[0])*v for p,v in zip(origin,axis)]) > 1e-5:
            raise ValueError('Split plane location or direction mismatch')
    cuts_by_flange = {'F1': set(), 'F2': set()}
    spans = defaultdict(list)
    for row in read('thickness.csv'):
        spans[int(row['patch_id'])].append(row)
    patches = {}
    for row in read('shell_regions.csv'):
        key, region = int(row['id']), row['region']
        corners = [list(map(float, row[f'point{i}_mm'].split())) for i in range(1, 5)]
        x = [stations[0]+sum((p-o)*n for p,o,n in zip(point,origin,axis)) for point in corners]
        if region in cuts_by_flange:
            for a in x:
                index = min(range(len(stations)), key=lambda i: abs(stations[i]-a))
                if abs(stations[index]-a) > 1e-5:
                    raise ValueError(f'Face {key} ends off the common planes')
                cuts_by_flange[region].add(index)
        if row['reference'] not in ('Inner','Mid') or key not in spans:
            raise ValueError(f'Missing reference or local CAD record at {key}')
        offset = .5 if row['reference']=='Inner' else 0.
        t, u = (float(row['thickness_'+k+'_mm']) for k in ('start','end'))
        boundary = min(x)
        for segment in spans.pop(key):
            if segment['region'] != region or abs(float(segment['start_mm'])-boundary)>1e-5:
                raise ValueError(f'Gap or overlap in local CAD records at {key}')
            boundary = float(segment['end_mm'])
            for side in ('start','end'):
                a = float(segment[side+'_mm'])
                local = t if max(x)-min(x)<1e-6 else t+(u-t)*(a-min(x))/(max(x)-min(x))
                if float(segment['cad_'+side+'_mm'])<=0 or abs(float(segment['shell_'+side+'_mm'])-local)>1e-5 or \
                        abs(float(segment['offset_'+side+'_mm'])-offset*local)>1e-5:
                    raise ValueError(f'Inconsistent thickness or offset at {key}')
        if abs(boundary-max(x))>1e-5:
            raise ValueError(f'Incomplete local CAD coverage at {key}')
        patches[key] = min(t,u), max(t,u), offset
    if spans or any(indices!=set(range(len(cuts))) for indices in cuts_by_flange.values()):
        raise ValueError('Unmatched thickness records or cuts across flanges')
    return patches, len(cuts)


def check_mating(folder, model, patches):
    """Cross-check the CAD boundaries, NX patch IDs and BDF connectivity."""
    from collections import Counter, defaultdict
    edges = defaultdict(list)
    with (folder/'shell_regions.csv').open(encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream):
            corners = [tuple(round(float(v), 6) for v in row[f'point{i}_mm'].split()) for i in range(1, 5)]
            for i, point in enumerate(corners):
                edges[tuple(sorted((point, corners[(i+1) % 4])))].append((int(row['id']), i))

    owners = defaultdict(Counter)
    seen = set()
    for line in (folder/'nx_mesh.txt').read_text(encoding='utf-8-sig').splitlines():
        if not line.startswith('Q|'):
            continue
        fields = line.split('|')
        eid, patch = int(fields[1]), int(fields[9])
        t, z = map(float, fields[3:5])
        lo, hi, fraction = patches[patch]
        element = model.elements[eid]
        if not (lo-1e-6<=t<=hi+1e-6) or abs(z-t*fraction)>1e-6 or \
                abs(model.properties[element.pid].t*1000-t)>1e-6 or abs(element.zoffset*1000-z)>1e-6:
            raise ValueError(f'NX/BDF section or offset mismatch at {eid}')
        nodes = list(map(int, fields[5:9]))
        if eid in seen or nodes != list(model.elements[eid].node_ids):
            raise ValueError(f'NX/BDF element mismatch at {eid}')
        seen.add(eid)
        for a, b in zip(nodes, nodes[1:]+nodes[:1]):
            owners[tuple(sorted((a, b)))][patch] += 1
    if seen != set(model.elements):
        raise ValueError('Incomplete NX element list')

    expected = {}
    for ends, sides in edges.items():
        for peer in sides[1:]:
            expected[sides[0]+peer] = (ends, Counter(p for p, _ in sides))
    count = len(expected)
    for line in (folder/'mating.txt').read_text(encoding='utf-8-sig').splitlines():
        *key, chain = line.split('|')
        ends, patches = expected.pop(tuple(map(int, key)))
        ids = list(map(int, chain.split()))
        points = [tuple(1000*v for v in model.nodes[n].get_position()) for n in ids]
        if len(ids) < 2 or len(set(ids)) != len(ids):
            raise ValueError('Empty or repeated node on a split boundary')
        if math.dist(points[0], ends[0]) > 1e-5:
            ends = ends[::-1]
        for i, xyz in enumerate(points):
            t = i/(len(ids)-1)
            if math.dist(xyz, [(1-t)*a+t*b for a, b in zip(*ends)]) > 1e-5:
                raise ValueError('GRID position does not match the CAD boundary')
        for a, b in zip(ids, ids[1:]):
            if owners[tuple(sorted((a, b)))] != patches:
                raise ValueError(f'GRID edge {a}, {b} is not shared by the expected faces')
    if not count or expected:
        raise ValueError('Missing mating links')
    return count


def check(directory, cad_only=False):
    if not cad_only:
        from pyNastran.bdf.bdf import BDF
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
            if step.name=='05_sheets.step':
                check_faces(folder,shape)
            vols = sum(s.Volume() for s in solids)
            volumes[step.name] = vols
            table.writerow([angle, step.name, 'PASS', len(solids), len(shape.Shells()), len(shape.Faces()), f'{vols:.5f}'])
        for a, b in [('00_source', '02_rectified'), ('03_replaced', '04_split')]:
            if abs(volumes[a+'.step'] - volumes[b+'.step']) > 0.001:
                raise ValueError(f'{angle}: volume mismatch at {b}')
        patches, plane_count = check_sections(folder)
        if cad_only:
            continue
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
        pairs = check_mating(folder, model, patches)
        mesh.append(f'PASS {angle} deg | planes {plane_count} | patches {len(patches)} | GRID {len(model.nodes)} | CQUAD4 {len(elements)} | PSHELL {len(model.properties)} | offsets OK | mating {pairs} | mass {sum(e.Mass() for e in elements):.8f} kg')
    return cad.getvalue(), '\n'.join(mesh) + '\n'


def examples(target):
    if (root/'examples').is_dir():
        return root/'examples'
    with zipfile.ZipFile(root/'dist/Longeron_TestKit.zip') as kit:
        for angle in ('90', '120'):
            folder = target/angle
            folder.mkdir()
            for filename in ('00_source.step','02_rectified.step','03_replaced.step','04_split.step','05_sheets.step','06_longeron.bdf','quality.csv','shell_regions.csv','shell_planes.csv','thickness.csv','nx_mesh.txt','mating.txt'):
                (folder/filename).write_bytes(kit.read('examples/'+angle+'/'+filename))
    return target


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        cad, mesh = check(examples(Path(tmp)), cad_only='--cad-only' in sys.argv)
    print(cad + mesh, end='')
    if '--compare' in sys.argv:
        for filename, output in [('cad_check.csv', cad), ('independent_check.txt', mesh)]:
            if output.strip() and output != (root/'checks'/filename).read_text(encoding='utf-8'):
                sys.exit('Result differs from the recorded example fixtures: '+filename)
