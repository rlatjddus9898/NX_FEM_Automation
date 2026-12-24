"""NXOpen stand-in for CadView.py. Run by mocknx.py. The real capture_mesh of NX_Assy_37.py reads the triangles face by face."""
import itertools
import json
import os
from pathlib import Path
import runpy
import sys
import types
from types import SimpleNamespace as NS

if os.environ.get('MOCK_CAD_CRASH'):
    sys.exit('no license')
tags = itertools.count(1)
faces = {}
opened = {}


class NXException(Exception):
    pass


def box_faces(box):
    x, y, z, dx, dy, dz = box
    corner = lambda i: (x + dx*(i & 1), y + dy*(i >> 1 & 1), z + dz*(i >> 2))
    for a, b, c, d in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
        tag = next(tags)
        faces[tag] = [(corner(a), corner(b), corner(c)), (corner(a), corner(c), corner(d))]
        yield NS(Tag=tag, Color=36)


class Component:
    IsSuppressed = False

    def __init__(self, name, at, part, suppressed):
        self.Tag, self.DisplayName, self.at, self.part, self.IsSuppressed = next(tags), name, at, part, suppressed

    @property
    def Prototype(self):
        if self.part is None:
            raise NXException('not loaded')
        return self.part

    def GetChildren(self):
        return [] if self.part is None else children(self.part, self.at)


IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]


def children(part, at):
    data = part.data
    result = []
    for i, name in enumerate(data.get('children', [])):
        own = data['at'][i] if i < len(data.get('at', [])) else IDENTITY
        both = [sum(at[4*r + k]*own[4*k + c] for k in range(3)) + (at[4*r + 3] if c == 3 else 0) for r in range(3) for c in range(4)]
        path = Path(part.FullPath).parent/name
        result.append(Component(Path(name).stem, both, open_part(str(path)) if path.exists() else None,
                                name in data.get('suppressed', '').split('|')))
    return result


def open_part(path):
    if path not in opened:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        part = NS(FullPath=path, Leaf=Path(path).stem, Tag=next(tags), data=data, PartUnits='in' if data.get('units') == 'inch' else 'mm',
                  Colors=NS(Find=lambda i: NS(GetRgb=lambda: NS(**dict(zip('RGB', data.get('rgb', [1.0, .5, 0.0])))))))
        boxes = data.get('boxes', [[0, 0, 0, 300, 400, 20]]) if data.get('solid', True) else []
        part.Bodies = [NS(Tag=next(tags), IsSolidBody=True, OwningPart=part, GetFaces=lambda f=list(box_faces(b)): f) for b in boxes]
        part.ComponentAssembly = NS(RootComponent=NS(GetChildren=lambda: children(part, IDENTITY)) if data.get('children') else None)
        opened[path] = part
    return opened[path]


def tessellate(tag, params):
    if os.environ.get('MOCK_CAD_FAIL'):
        raise NXException('no facets')
    return tag


facet = NS(TessellationParameters=NS, TessellateFace=tessellate, AskNumFacetsInTessellation=lambda h: len(faces[h]), AskFaceOfTessellation=lambda h: h,
           AskErrorsDuringTessellation=lambda h: ([], 0), AskFacetDataOfTessellation=lambda h, i: (faces[h][i], None), DeleteTessellation=lambda h: None)


def transform(tag):
    return [occurrences[tag].at[r:r + 4] for r in (0, 4, 8)] + [[0, 0, 0, 1]]


occurrences = {}
original = Component.__init__


def remember(self, *args):
    original(self, *args)
    occurrences[self.Tag] = self


Component.__init__ = remember
parts = NS(LoadOptions=NS(SetSearchDirectories=lambda paths, deep: None), OpenBaseDisplay=lambda path: (open_part(path), None))
nx = sys.modules['NXOpen'] = types.ModuleType('NXOpen')
nx.NXException = NXException
nx.Session = NS(GetSession=lambda: NS(Parts=parts))
nx.BasePart = NS(Units=NS(Millimeters='mm', Inches='in'))
nx.LoadOptions = NS(LoadMethod=NS(SearchDirectories=1), LoadComponents=NS(All=1), LoadOption=NS(FullyLoad=1))
nx.CAE = sys.modules['NXOpen.CAE'] = types.ModuleType('NXOpen.CAE')
nx.UF = sys.modules['NXOpen.UF'] = types.ModuleType('NXOpen.UF')
nx.UF.UFSession = NS(GetUFSession=lambda: NS(Facet=facet, Assem=NS(AskTransformOfOcc=transform)))
runpy.run_path(sys.argv[1], run_name='__main__')
