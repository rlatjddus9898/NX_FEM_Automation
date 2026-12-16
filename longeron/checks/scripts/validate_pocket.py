"""Directly compare local reliefs with independently built uncut OCCT stock."""
import csv
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import cadquery as cq
from validate_rectified import fixture, prism, require, write_boundary
from validate_split import (DEFAULT, read_solids, envelope, required_planes,
                            check_partition, place)


def cases():
    rail = fixture('direct', [(0, 8), (200, 8)], 60, 60)
    # The rectangular opening is wholly inside a single outer face.
    pocket = cq.Solid.makeBox(100, 30, 6, (50, 15, -10))
    yield 'blind', rail, rail.cut(pocket).clean()
    # Two different depths across the flange width, with a constant edge step.
    edge = cq.Solid.makeBox(220, 50, 3, (-10, 23, -10))
    ramp = prism([(x, -50, z) for x, z in
                  [(40, -8), (60, -4), (140, -4), (160, -8), (160, -12), (40, -12)]],
                 (0, 140, 0))
    yield 'edge', rail, rail.cut(edge).cut(ramp).clean()
    strip = cq.Solid.makeBox(200, 60, 8, (0, 0, -8))
    yield 'rotated', place('rotated', strip), place('rotated', strip.cut(pocket).clean())


def run(folder):
    exe = ([] if os.name == 'nt' else ['mono']) + [str(DEFAULT)]
    for name, expected, model in cases():
        src = folder / (name+'.poly')
        write_boundary(src, model, tagged=True)
        out = folder / name
        process = subprocess.run(exe+['--input', str(src), '--stage', '4', '--out', str(out)],
                                 capture_output=True, text=True, timeout=120)
        require(process.returncode == 0, f'{name} {process.stdout} {process.stderr}')
        dest, = out.glob('Longeron_*')
        raw, = read_solids(dest/'00_source.step')
        flat, = read_solids(dest/'03_replaced.step')
        cells = read_solids(dest/'04_split.step', split=True)
        envelope(model, [raw], name+'/input')
        volume, _, _ = envelope(expected, [flat], name+'/filled')
        require(volume > raw.Volume(), 'Expected positive material addition')
        planes, _, _, _, removed = required_planes(name, model, raw, raw, flat, 200)
        check_partition(cells, planes, name, removed)
        total, gap, excess = envelope(expected, cells, name+'/split')
        with (dest/'original_faces.csv').open(encoding='utf-8-sig') as stream:
            ids = [r['source_face'] for r in csv.DictReader(stream)]
        require(len(set(ids)) == len(ids) == len(model.Faces()), name+' missing source face')
        require((dest/'05_sheets.step').is_file(), name+' missing shell')
        yield (name, len(ids), len(cells),
               *(f'{v:.8f}' for v in (raw.Volume(), volume, total, gap, excess)))


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        rows = list(run(Path(tmp)))
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(('case', 'original_faces', 'split_solids', 'source_mm3',
                     'filled_mm3', 'split_mm3', 'gap_mm3', 'excess_or_overlap_mm3'))
    writer.writerows(rows)
