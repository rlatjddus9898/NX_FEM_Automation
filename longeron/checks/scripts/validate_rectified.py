"""Exercise the EXE on independent OCCT solids and measure the reopened STEP geometry.

Run with Python 3, CadQuery 2.7 and Mono (on non-Windows systems).
--out keeps the source and the three solids for each case. No NX installation
is involved, and neither the EXE's CSV files nor its rendering are used.
"""
import argparse
import csv
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import cadquery as cq

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = (ROOT / 'dist' if (ROOT / 'dist').is_dir() else ROOT) / 'Longeron_2.8.exe'
TOL = 1e-5  # mm or degrees
VOL = 1e-3  # mm³
SHEAR = 1 / math.sqrt(3)
SIN120 = math.sqrt(3) / 2


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def cases():
    example = [(0, 8), (40, 8), (60, 4), (140, 4), (160, 8), (200, 8)]
    repeats = [(x + d, t) for x in (20, 70, 150, 200)
               for d, t in ((0, 8), (6, 6.5), (14, 6.5), (20, 8))]
    yield 'constant', example, 60, 60
    yield 'tapered', example, 44, 64
    yield 'repeated', [(0, 8), *repeats, (240, 8)], 60, 60
    yield 'direct', example, 60, 60


def prism(points, vector):
    loop = cq.Wire.makePolygon(points, close=True)
    return cq.Solid.extrudeLinear(loop, [], vector)


def fixture(name, profile, w0, w1):
    # Build the 120° rail with independent CAD extrusions, intersection and union.
    length = profile[-1][0]
    outline = [(0, -50, 0)] + [(x, -50, -t) for x, t in profile] + [(length, -50, 0)]
    y, z = -22, 44*SIN120
    if name == 'direct':
        # Square free edges and directly intersecting outer planes. The width at
        # depth t ends at y=(0.5*t-8)/sin(120°), even as the thickness varies.
        stock = prism([(0, -8/SIN120, 0), (0, w0, 0), (0, w0, -12), (0, -2/SIN120, -12)],
                      (length, 0, 0))
        outer = [(0, y-8*SIN120, z-4), (0, -8/SIN120, 0)]
    else:
        # The two boundary planes have the same shear. The entire first wing
        # is exactly w(x) wide at every depth, including the miter.
        stock = prism([(0, 0, 0), (0, w0, 0), (length, w1, 0), (length, 0, 0)],
                      (0, -12*SHEAR, -12))
        outer = [(0, y-8*SHEAR, z-8), (0, -8*SHEAR, -8)]
    lower = prism(outline, (0, 150, 0)).intersect(stock)
    upper = prism([(0, 0, 0), (0, y, z), *outer], (length, 0, 0))
    body = lower.fuse(upper)
    if name == 'repeated':
        x, y, z = length/2 - 2, -6, 12*SIN120
        web = prism([(x, 0, 0), (x, 14, 0), (x, 14+y, z), (x, y, z)], (4, 0, 0))
        body = body.fuse(web)
    body = body.clean()
    require(body.isValid() and len(body.Solids()) == 1, 'Invalid source fixture')
    return body


def write_boundary(path, shape, tagged):
    def point(v):
        return ' '.join(f'{a:.12f}' for a in v.toTuple())
    with path.open('w', encoding='utf-8') as out:
        out.write('B|rail\n')
        for face in shape.Faces():
            n = face.normalAt()
            relief = n.z < -.95 and (abs(n.x) > TOL or abs(face.Center().z+4) < TOL)
            out.write('F|' + ('LIGHT_WEIGHTING' if tagged and relief else '') + '\n')
            for edge in face.Edges():
                out.write(f'E|{point(edge.startPoint())}|{point(edge.endPoint())}\n')


def reopen(path):
    shape = cq.importers.importStep(str(path)).val()
    solids = shape.Solids()
    # Every test starts with one solid. Inspect the imported topology as is.
    require(shape.isValid() and len(solids) == 1 and solids[0].Volume() > 0 and
            len(solids[0].Faces()) == len(shape.Faces()),
            f'{path.name} expected one valid solid and no sheet faces')
    # The interior angle is supplementary to the angle between inner normals.
    insides = []
    for face in solids[0].Faces():
        n = face.normalAt()
        if n.z > TOL and abs(face.Center().dot(n)) < TOL and all(
                (existing-n).Length > TOL for existing in insides):
            insides.append(n)
    require(len(insides) == 2, f'{path.name} missing inner planes')
    angle = 180 - math.degrees(insides[0].getAngle(insides[1]))
    require(abs(angle - 120) < TOL, f'{path.name} angle {angle}')
    return solids[0], len(solids)


def slopes(shape):
    return [face for face in shape.Faces() if abs(face.normalAt().y) < TOL
            and abs(face.normalAt().x) > TOL and face.normalAt().z < -TOL]


def stations(name, profile, w0, w1):
    # For linear width, the weighted length of the left land equals the
    # integral of w(x)*(1-u) across the ramp, u running from 0 to 1.
    k = (w1-w0)/profile[-1][0]
    for (a, t), (b, u) in zip(profile, profile[1:]):
        if t == u:
            continue
        length, width = b-a, w0+k*a
        if name == 'direct':
            # At a direct intersection the first wing section is A*t + B*t².
            linear = width+8/SIN120
            quadratic = -.25/SIN120
            mean = linear*(t+u)/2 + quadratic*(t*t+t*u+u*u)/3
            effective = linear+quadratic*(t+u)
            x = a + length*(mean-(linear+quadratic*u)*u)/((t-u)*effective)
            yield a, b, t, u, x, effective
            continue
        target = length*(width/2 + k*length/6)
        x = a + 2*target / (width + math.sqrt(width**2 + 2*k*target))
        yield a, b, t, u, x, w0+k*x


def check_body(source, body, ramps, label):
    require(not slopes(body), f'{label} still contains an inclined transition')
    faces = body.Faces()
    added, removed = body.cut(source), source.cut(body)
    require(added.isValid() and removed.isValid(), f'{label} invalid difference volumes')
    results = []
    for a, b, t, u, x, width in ramps:
        walls = [f for f in faces if abs(f.Center().x-x) < TOL and
                 abs(f.normalAt().x-math.copysign(1, t-u)) < TOL]
        require(len(walls) == 1, f'{label} expected one wall at {x} mm')
        wall = walls[0]
        require(abs(wall.Area()-width*abs(t-u)) < VOL, f'{label} incomplete wall at {x}')
        for depth in (t, u):
            lands = [f for f in faces if abs(f.normalAt().z+1) < TOL
                     and abs(f.Center().z+depth) < TOL
                     and any(e.isSame(w) for e in f.Edges() for w in wall.Edges())]
            require(len(lands) == 1, f'{label} disconnected or incorrect {depth} mm land at {x}')
            angle = math.degrees(lands[0].normalAt().getAngle(wall.normalAt()))
            require(abs(angle-90) < TOL, f'{label} wall angle {angle} at {x}')
        clip = cq.Solid.makeBox(b-a, 200, 200, pnt=(a, -100, -100))
        plus, minus = [part.intersect(clip).Volume() for part in (added, removed)]
        require(plus > VOL and minus > VOL and abs(plus-minus) < VOL,
                f'{label} local material imbalance at {x} mm, added {plus}, removed {minus}')
        results.append((wall.Center().x, plus, minus))
    # No additional change is allowed outside the transitions, including
    # either flange, the lightweight floors and the transverse web.
    for i, diff in enumerate((added, removed), 1):
        require(abs(diff.Volume()-sum(row[i] for row in results)) < VOL,
                f'{label} material changed outside the ramp intervals')
    require(abs(body.Volume()-source.Volume()) < VOL, f'{label} total volume drift')
    return results


def run(exe, folder, output):
    command = ([] if os.name == 'nt' else ['mono']) + [str(exe.resolve())]
    for name, profile, w0, w1 in cases():
        model = fixture(name, profile, w0, w1)
        src = folder / f'{name}.poly'
        write_boundary(src, model, tagged=name == 'constant')
        result = folder / name
        proc = subprocess.run(command + ['--input', str(src), '--stage', '2', '--preserve-lightening', '--out', str(result)],
                              capture_output=True, text=True, errors='replace', timeout=120)
        require(proc.returncode == 0, f'{name} EXE failed. {proc.stdout}\n{proc.stderr}')
        job, = result.glob('Longeron_*')
        files = [job / (step+'.step') for step in ('00_source', '02_rectified', '03_replaced')]
        source, _ = reopen(files[0])
        ramps = list(stations(name, profile, w0, w1))
        require(len(slopes(source)) == len(ramps) and abs(source.Volume()-model.Volume()) < VOL,
                f'{name} source mismatch')
        for path in files[1:]:
            body, count = reopen(path)
            measurements = check_body(source, body, ramps, name+'/'+path.name)
            for x, plus, minus in measurements:
                yield (name, path.name, count, f'{x:.8f}', f'{plus:.8f}', f'{minus:.8f}',
                       f'{plus-minus:.8f}', f'{body.Volume():.8f}')
        if output:
            dest = output / name
            dest.mkdir(exist_ok=True, parents=True)
            for path in [src, *files]:
                shutil.copyfile(path, dest / path.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=DEFAULT)
    parser.add_argument('--out', type=Path, help='Preserve validated STEP and input POLY fixtures')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        records = list(run(args.exe, Path(tmp), args.out))
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(('case', 'file', 'solids', 'wall_mm', 'added_mm3', 'removed_mm3',
                     'delta_mm3', 'total_mm3'))
    writer.writerows(records)
