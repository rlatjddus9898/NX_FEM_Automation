"""Check fill and splitting by all original and replaced planes with Open CASCADE.

Run with Python 3, CadQuery 2.7 and Mono on non-Windows systems. The only
inputs to the checks are the independent fixtures and the reopened STEP files.
No NX installation, EXE reports, post-import sewing or repairs are involved.
"""
import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import cadquery as cq

from validate_rectified import ROOT, TOL, VOL, cases, fixture, require, stations, write_boundary


DEFAULT = (ROOT / 'dist' if (ROOT / 'dist').is_dir() else ROOT) / 'Longeron_2.8.exe'


def fixtures():
    yield from cases()
    # A relief with ramps and a separate, already square assembly recess.
    yield 'mixed', [(0, 8), (30, 8), (45, 4), (90, 4), (105, 8),
                    (145, 8), (145, 6.5), (165, 6.5), (165, 8), (200, 8)], 60, 60
    yield 'rotated', next(cases())[1], 44, 64


def place(name, shape):
    if name == 'rotated':
        return shape.rotate((0, 0, 0), (1, -2, 3), 33).translate((-40, 21, 128))
    return shape


def squared_fixture(name, profile, w0, w1):
    # Verify the actual walls before deriving their cut locations from stage 02.
    # Repeated x coordinates in the mixed fixture are already vertical walls.
    squared = [profile[0]]
    for (a, t), (b, u) in zip(profile, profile[1:]):
        if a < b and t != u:
            ramp = [(a, t), (b, u), (profile[-1][0], u)]  # retain full length for the taper
            x = next(stations(name, ramp, w0, w1))[4]
            squared.extend(((x, t), (x, u)))
        else:
            squared.append((b, u))
    return place(name, fixture(name, squared, w0, w1))


def read_solids(path, split=False):
    shapes = cq.importers.importStep(str(path)).vals()
    bodies = [body for shape in shapes for body in shape.Solids()]
    require(len(bodies) > 1 if split else len(bodies) == 1,
            f'{path.name} unexpected solid count {len(bodies)}')
    require(all(shape.isValid() for shape in shapes) and
            sum(len(shape.Faces()) for shape in shapes) == sum(len(s.Faces()) for s in bodies),
            f'{path.name} invalid topology or loose sheet faces')
    for i, body in enumerate(bodies):
        require(body.isValid() and body.Volume() > 0 and all(s.Closed() for s in body.Shells()),
                f'{path.name} invalid or open solid {i}')
        require(all(f.geomType() == 'PLANE' for f in body.Faces()) and
                all(e.geomType() == 'LINE' for e in body.Edges()),
                f'{path.name} non-polyhedral solid {i}')
    return bodies


def envelope(expected, bodies, label):
    # Count the union inside the independent full-depth rail once. Everything
    # else in the sum of solid volumes is either an overlap or outside the rail.
    # The reference includes both 120° wings and the complete web, when present.
    missing = expected.cut(*bodies)
    require(missing.isValid(), f'{label} invalid coverage difference')
    gap = missing.Volume()
    total = sum(s.Volume() for s in bodies)
    excess = total - (expected.Volume() - gap)
    require(abs(gap) < VOL and abs(excess) < VOL,
            f'{label} missing {gap} mm³, excess or overlap {excess} mm³')
    return total, gap, excess


def orientation(n, d, normal, offset):
    """Return +1 or -1 for identical supports, zero for distinct planes."""
    sign = 1 if normal.dot(n) > 0 else -1
    if (normal - n*sign).Length < 1e-7 and abs(offset - d*sign) < TOL:
        return sign
    return 0


def required_planes(name, model, source, squared, flat, length):
    planes = []

    def add(n, d):
        for index, plane in enumerate(planes):
            if orientation(n, d, *plane):
                return index
        planes.append((n, d))
        return len(planes)-1

    def supports(body):
        indices = set()
        for face in body.Faces():
            normal = face.normalAt()
            indices.add(add(normal, normal.dot(face.Center())))
        return indices

    replaced = supports(flat)
    original = supports(source)
    # After filling, ramps and floors are no longer external faces of 03.
    # Their original supporting planes must still split the entire filled rail.
    removed = [planes[i] for i in sorted(original - replaced)]
    require(removed, f'{name} expected original faces removed during fill')

    origin = place(name, cq.Vertex.makeVertex(0, 0, 0)).Center()
    axis = (place(name, cq.Vertex.makeVertex(1, 0, 0)).Center() - origin).normalized()
    for shape in (model, source, squared, flat):
        for vertex in shape.Vertices():
            add(axis, axis.dot(vertex.Center()))
    if name == 'repeated':
        add(axis, axis.dot(origin) + length/2)
    axial = sum(axis.cross(n).Length < 1e-7 for n, _ in planes)
    return planes, len(replaced), axial, len(original), removed


def check_partition(bodies, planes, label, removed=()):
    # For straight edges and planar faces the signed extrema occur at vertices.
    # A plane tangent to the outside needs no cut. Any plane through the interior
    # must leave every resulting body wholly within one of its two half spaces.
    contacts = [set() for _ in removed]
    for i, body in enumerate(bodies):
        points = [v.Center() for v in body.Vertices()]
        for normal, offset in planes:
            distances = [normal.dot(v) - offset for v in points]
            require(min(distances) >= -TOL or max(distances) <= TOL,
                    f'{label} solid {i} crosses plane {normal.toTuple()} at {offset}')
        if not removed:
            continue
        for face in body.Faces():
            n = face.normalAt()
            d = n.dot(face.Center())
            for seen, plane in zip(contacts, removed):
                sign = orientation(n, d, *plane)
                if sign:
                    seen.add(sign)
                    break
    # Each missing support in these fixtures crosses the filled solid. Look
    # for actual opposing STEP faces, including at every former pocket floor.
    for seen, (normal, offset) in zip(contacts, removed):
        require(seen == {-1, 1},
                f'{label} no opposing cut faces on original plane {normal.toTuple()} at {offset}')


def run(exe, folder, output):
    command = ([] if os.name == 'nt' else ['mono']) + [str(exe.resolve())]
    for name, profile, w0, w1 in fixtures():
        length = profile[-1][0]
        model = place(name, fixture(name, profile, w0, w1))
        expected = place(name, fixture(name, [(0, 8), (length, 8)], w0, w1))
        src = folder / f'{name}.poly'
        write_boundary(src, model, tagged=name == 'constant')
        result = folder / name
        proc = subprocess.run(command + ['--input', str(src), '--stage', '3', '--out', str(result)],
                              capture_output=True, text=True, errors='replace', timeout=120)
        require(proc.returncode == 0, f'{name} EXE failed. {proc.stdout}\n{proc.stderr}')
        job, = result.glob('Longeron_*')
        paths = [job / f'{s}.step' for s in ('00_source', '02_rectified', '03_replaced', '04_split')]
        source, = read_solids(paths[0])
        squared, = read_solids(paths[1])
        flat, = read_solids(paths[2])
        cells = read_solids(paths[3], split=True)
        envelope(model, [source], name + '/source')
        envelope(squared_fixture(name, profile, w0, w1), [squared], name + '/rectified')
        require(abs(squared.Volume() - model.Volume()) < VOL, f'{name} rectification volume drift')
        volume, _, _ = envelope(expected, [flat], name + '/replaced')
        filled = volume - source.Volume()
        require(filled > VOL, f'{name} relief was not filled')
        planes, supports, axial, original, removed = required_planes(
            name, model, source, squared, flat, length)
        check_partition(cells, planes, name, removed)
        total, gap, excess = envelope(expected, cells, name + '/split')
        require(abs(total - volume) < VOL, f'{name} split volume drift')
        if output:
            dest = output / name
            dest.mkdir(exist_ok=True, parents=True)
            for path in [src, *paths]:
                shutil.copyfile(path, dest / path.name)
        yield (name, supports, axial, len(cells),
               *(f'{v:.8f}' for v in (filled, volume, total, total-volume, gap, excess)),
               original, len(removed), len(planes))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=DEFAULT)
    parser.add_argument('--out', type=Path, help='Preserve validated STEP and input POLY fixtures')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        records = list(run(args.exe, Path(tmp), args.out))
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(('case', 'support_planes', 'axial_stations', 'split_solids', 'filled_mm3',
                     'replaced_mm3', 'split_mm3', 'delta_mm3', 'gap_mm3', 'excess_or_overlap_mm3',
                     'source_planes', 'removed_planes', 'distinct_planes'))
    writer.writerows(records)
