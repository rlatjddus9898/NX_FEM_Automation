"""NXOpen stand-in for CadView.py. Run by mocknx.py."""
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
if (Path(sys.argv[1]).parent/'scan.1').exists():
    sys.path.insert(0, str(Path(os.environ['MOCK_COUPLING']).parent))
    import fakescan
    fakescan.replace(Path(sys.argv[1]).parent/'scan.1')
tags = itertools.count(1)
opened = {}


class NXException(Exception):
    pass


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


class Body:
    """The boxes of a part with "holes" [x, y, radius] through the first one and "posts" [x, y, z, radius, height]."""
    IsSolidBody = True

    def __init__(self, data):
        self.faces, self.edges = {}, []
        point = lambda p: NS(X=p[0], Y=p[1], Z=p[2])
        for x, y, z, dx, dy, dz in data.get('boxes', []):
            low, high = (x, y, z), (x + dx, y + dy, z + dz)
            for k in range(3):
                for end in (low, high):
                    box = [low[i] if i != k else end[k] for i in range(3)] + [high[i] if i != k else end[k] for i in range(3)]
                    self.faces[next(tags)] = (22, end, [float(i == k) for i in range(3)], box, 0., 0., 1)
                a, b = [i for i in range(3) if i != k]
                for u in (low, high):
                    for v in (low, high):
                        ends = [[0]*3, [0]*3]
                        for e, w in zip(ends, (low, high)):
                            e[k], e[a], e[b] = w[k], u[a], v[b]
                        self.edges.append(NS(SolidEdgeType='Linear', GetVertices=lambda ends=ends: [point(e) for e in ends]))
        bored = data.get('boxes', [[0]*6])[0]
        rounds = [(x, y, bored[2], r, bored[5], -1) for x, y, r in data.get('holes', [])] + [(*p, 1) for p in data.get('posts', [])]
        for x, y, z, r, h, sign in rounds:
            self.faces[next(tags)] = (16, (x, y, z), (0, 0, 1), [x - r, y - r, z, x + r, y + r, z + h], r, 0., sign)
        # Free form faces, kind 43.
        for x, y, z, dx, dy, dz in data.get('blobs', []):
            self.faces[next(tags)] = (43, (0, 0, 0), (0, 0, 0), [x, y, z, x + dx, y + dy, z + dz], 0., 0., 1)
        geometry.update(self.faces)
        self.Tag = next(tags)
        limits = [face[3] for face in self.faces.values()] or [[0.]*6]
        boxes[self.Tag] = [min(b[k] for b in limits) for k in range(3)] + [max(b[k] for b in limits) for k in range(3, 6)]

    def GetFaces(self): return [NS(Tag=t) for t in self.faces]
    def GetEdges(self): return self.edges


geometry, boxes = {}, {}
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
        part = NS(FullPath=path, Leaf=Path(path).stem, Tag=next(tags), data=data)
        part.PartUnits, part.Bodies = 'mm', [Body(data)] if data.get('solid', True) else []
        part.ComponentAssembly = NS(RootComponent=NS(GetChildren=lambda: children(part, IDENTITY)) if data.get('children') else None)
        opened[path] = part
    return opened[path]


def transform(tag):
    if occurrences[tag].DisplayName == os.environ.get('MOCK_NO_PLACE'):
        raise NXException('no transform')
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
nx.BasePart = NS(Units=NS(Millimeters='mm', Inches='inch'))
nx.Edge = NS(EdgeType=NS(Linear='Linear'))
nx.LoadOptions = NS(LoadMethod=NS(SearchDirectories=1), LoadComponents=NS(All=1), LoadOption=NS(FullyLoad=1))
nx.CAE = sys.modules['NXOpen.CAE'] = types.ModuleType('NXOpen.CAE')
nx.UF = sys.modules['NXOpen.UF'] = types.ModuleType('NXOpen.UF')
nx.UF.UFSession = NS(GetUFSession=lambda: NS(Assem=NS(AskTransformOfOcc=transform), Modl=NS(), Modeling=NS(AskFaceData=lambda tag: geometry[tag], AskBoundingBox=lambda tag: boxes[tag])))
if os.environ.get('MOCK_SIZES'):
    # Lists a part that gets no FEM after all.
    rename = os.replace

    def replace(old, new):
        if new.endswith('cad.sizes'):
            with open(old, 'a', encoding='utf-8') as file:
                file.write('other.prt\n')
        rename(old, new)
    os.replace = replace
runpy.run_path(sys.argv[1], run_name='__main__')
