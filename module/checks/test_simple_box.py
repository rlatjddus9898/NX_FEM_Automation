"""Synthetic external skins for the one-Box and base-pad recognizer."""
import importlib.util
import itertools
import math
from pathlib import Path
import struct
import unittest


spec = importlib.util.spec_from_file_location(
    'module_box', Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py')
nx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nx)


def skin(blocks, axes):
    """Split the union into cells. Emit only exposed faces, in float32."""
    def world(p):
        return tuple(d + sum(v * row[i] for v, row in zip(p, axes))
                     for i, d in enumerate((32., -49., 121.)))
    levels = [sorted({p[a] for pair in blocks for p in pair}) for a in range(3)]
    faces = {}
    for intervals in itertools.product(*(zip(v, v[1:]) for v in levels)):
        center = tuple((a + b) / 2 for a, b in intervals)
        if not any(all(a <= v <= b for a, v, b in zip(lo, center, hi))
                   for lo, hi in blocks):
            continue
        for axis, side in itertools.product(range(3), range(2)):
            corners = []
            for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                corners.append(tuple(pair[(side, u, v)[(i-axis) % 3]]
                                     for i, pair in enumerate(intervals)))
            key = tuple(corners)
            if key in faces:
                del faces[key]
            else:
                faces[key] = corners if side else corners[::-1]
    data = bytearray()
    for quad in faces.values():
        a, b, c, d = map(world, quad)
        data.extend(struct.pack('<18f', *(a+b+c+c+d+a)))
    return dict(data=data, triangles=len(data)//36), world


class TestSimpleBox(unittest.TestCase):
    body = ((0, 0, 0), (100, 60, 30))

    def assert_blocks(self, original, expected):
        for a, b in ((0., 0.), (.42, .30), (-1.21, 1.95), (.17, math.pi)):
            with self.subTest(tilt=(a, b)):
                c, s, t, u = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
                frame = ((c, s, 0.), (-s*t, c*t, u), (s*u, -c*u, t))
                mesh, world = skin([self.body]+original, frame)
                axes, blocks = nx.simple_box(mesh, None)
                grid = nx.grid_from_blocks(axes, blocks)
                self.assertAlmostEqual(nx.dot(frame[2], axes[2]), 1., places=6)
                self.assertEqual([kind for kind, _, _ in blocks],
                                 ['BOX']+['FOOT']*len(expected))
                # Compare actual positions, heights, widths and gaps in the
                # source coordinate frame. In-plane axes may be permuted.
                for low, high in [self.body]+expected:
                    corners = [nx.project(world(p), axes)
                               for p in itertools.product(*zip(low, high))]
                    lo, hi = nx.bounds_of(corners)
                    self.assertTrue(any(max(abs(x-y) for x, y in zip(p+q, lo+hi)) < .001
                                        for _, p, q in grid.blocks), (low, high, blocks))

    def test_inverted_closed_case_with_below_base_supports(self):
        pads = [((x, y, -8), (x+9, y+9, 0))
                for x in (2, 83) for y in (2, 43)]
        self.assert_blocks(pads, pads)

    def test_overhead_connector_does_not_raise_or_join_pads(self):
        pads = [((-12, 2, 0), (0, 14, 5)), ((-8, 43, 0), (0, 54, 4)),
                ((100, 6, 0), (115, 18, 6)), ((100, 45, 0), (115, 59, 6))]
        connector = ((100, 0, 12), (120, 60, 24))
        self.assert_blocks(pads+[connector], pads)

    def test_small_air_gap_outlasts_facet_merging(self):
        pads = [((-10, 7, 0), (0, 18, 5)), ((-10, 18.05, 0), (0, 32, 5))]
        self.assert_blocks(pads, pads)

    def test_flat_mesh_has_no_box(self):
        data = struct.pack('<9f', 0, 0, 0, 10, 0, 0, 0, 10, 0)
        with self.assertRaises(RuntimeError):
            nx.simple_box(dict(data=data, triangles=1), None)


if __name__ == '__main__':
    unittest.main()
