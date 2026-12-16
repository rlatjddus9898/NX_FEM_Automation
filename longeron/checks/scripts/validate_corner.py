"""Compare an inner-corner cut, a ramp reaching the bend and a rotated cut
on both legs against independent OCCT stock. Inputs include oblique tips.
"""
import argparse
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
    stock = fixture('constant', [(0, 8), (200, 8)], 60, 60)
    # A pocket cut from the inside through the concave bend on both legs.
    notch = cq.Solid.makeBox(70, 27, 16, (55, -6, -3))
    yield 'inside', stock, stock.cut(notch).clean()
    # Two ramps stop at the fold, leaving the slanted tip unchanged.
    under = prism([(x, -12, z) for x, z in
                   [(22, -8), (34, -4), (106, -4), (118, -8), (118, -12), (22, -12)]],
                  (0, 32, 0))
    yield 'hinge_ramps', stock, stock.cut(under).clean()
    second = cq.Solid.makeBox(42, 23, 11, (136, -5, -2))
    yield 'rotated', place('rotated', stock), place('rotated', stock.cut(notch).cut(second).clean())


def run(exe, folder):
    command = ([] if os.name == 'nt' else ['mono']) + [str(exe.resolve())]
    for name, expected, model in cases():
        require(len(model.Solids()) == 1 and model.isValid(), 'Invalid fixture')
        src = folder / (name+'.poly')
        write_boundary(src, model, tagged=False)
        out = folder / name
        result = subprocess.run(command+['--input', str(src), '--stage', '5', '--out', str(out)],
                                capture_output=True, text=True, timeout=120)
        require(result.returncode == 0, f'{name} {result.stdout} {result.stderr}')
        job, = out.glob('Longeron_*')
        raw, = read_solids(job/'00_source.step')
        flat, = read_solids(job/'03_replaced.step')
        cells = read_solids(job/'04_split.step', split=True)
        envelope(model, [raw], name+'/input')
        volume, _, _ = envelope(expected, [flat], name+'/filled')
        require(volume > raw.Volume(), 'Expected a fill')
        planes, _, _, _, removed = required_planes(name, model, raw, raw, flat, 200)
        check_partition(cells, planes, name, removed)
        total, gap, excess = envelope(expected, cells, name+'/split')
        with (job/'shell_regions.csv').open(encoding='utf-8-sig') as stream:
            patches = list(csv.DictReader(stream))
        require({p['region'] for p in patches} == {'F1', 'F2'}, name+' missing flange')
        require(all(abs(float(p['thickness_start_mm'])-8) < 1e-6 and
                    abs(float(p['thickness_end_mm'])-8) < 1e-6 for p in patches), name+' wrong thickness')
        require((job/'06_longeron.bdf').is_file(), name+' missing mesh')
        yield (name, len(model.Faces()), len(cells), len(patches),
               *(f'{v:.8f}' for v in (raw.Volume(), volume, total, gap, excess)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=DEFAULT)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        rows = list(run(args.exe, Path(tmp)))
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(('case', 'original_faces', 'split_solids', 'shell_patches', 'source_mm3',
                     'filled_mm3', 'split_mm3', 'gap_mm3', 'excess_or_overlap_mm3'))
    writer.writerows(rows)
