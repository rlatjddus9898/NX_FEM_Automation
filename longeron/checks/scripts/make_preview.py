"""Make a synthetic input / output pair using the original ReviewBook format."""
import importlib.util
import struct
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import cadquery as cq

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('assy',root/'source/NX_Assy_37.py')
j = importlib.util.module_from_spec(spec)
spec.loader.exec_module(j)


def mesh(shape):
    points, faces = shape.tessellate(.08, .25)
    buffer = bytearray()
    for tri in faces:
        for i in tri:
            buffer.extend(struct.pack('<fff', *points[i].toTuple()))
    return dict(triangles=len(faces), data=bytes(buffer))


def create(step, dest):
    cleaned=cq.importers.importStep(str(step)).val()
    assert cleaned.isValid() and len(cleaned.Solids())==3
    item = j.review_item('Rail_01.prt')
    item.update(status='ok',message='Synthetic example',after=mesh(cleaned))
    shape = cleaned
    for x in (25, 92, 180, 246, 363, 445, 512):
        hole=cq.Solid.makeCylinder(11, 14, cq.Vector(x,36,-10), cq.Vector(0,0,1))
        shape=shape.cut(hole)
        item['changes'].append(dict(kind='HOLE',size=22,center=(x,36,0),
           bounds=(x-11,25,-6,x+11,47,0),result='applied'))
    assert shape.isValid() and shape.Volume()<cleaned.Volume()
    item.update(before=mesh(shape),holes=len(item['changes']))
    book = j.ReviewBook(dict(output_dir=str(dest),preview=False),NS(row=lambda *args:None))
    book.add(item)
    book.finish(None,dict(status='ok',message=''))
    if book.problem or book.mesh_problems:
        raise RuntimeError(book.problem or 'Preview failed')
    print(book.path)


if __name__=='__main__':
    create(Path(sys.argv[1]),Path(sys.argv[2]))
