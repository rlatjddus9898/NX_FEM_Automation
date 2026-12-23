"""NXOpen stand-in for Coupling.py. Run by mocknx.py.

The real nx_create_couplings.py picks the elements and creates groups and couplings. Only the bolt scan is replaced:
finding bolts and contacts needs real CAD geometry. MOCK_SCAN names a folder with the CSV files it would have written.
"""
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import types
from types import SimpleNamespace as NS

journal = Path(sys.argv[1])
scan = journal.parent/'coupling'/'nx_boltscan.py'
source = os.environ.get('MOCK_SCAN', '')
if source == 'fail':
    scan.write_text('def main():\n    raise RuntimeError("scan failed")\n')
elif source == 'real':
    pass
else:
    if source:
        for file in Path(source).glob('*.csv'):
            shutil.copyfile(file, scan.parent/file.name)
    else:
        (scan.parent/'nx_bolt_scan_joints.csv').write_text('status,confidence,pair,primary,secondary,value,why,kind,size,bolt_count\n')
    scan.write_text('import os, glob\ndef main():\n    for f in glob.glob(os.path.join(os.path.dirname(__file__), "*.csv")): os.utime(f)\n')

tags = iter(range(1, 10**9))


class Thing:
    def __init__(self, name='', **values):
        self.Name, self.Tag = name, next(tags)
        self.__dict__.update(values)


def element(kind, points, mesh):
    nodes = [Thing(Coordinates=NS(X=x, Y=y, Z=z)) for x, y, z in points]
    return Thing(Shape=kind, Mesh=mesh, GetNodes=lambda: nodes)


class Occurrence(Thing):
    def __init__(self, fem, at):
        super().__init__(Prototype=NS(OwningPart=NS(FullPath=fem)))
        data = json.loads(Path(fem).read_text(encoding='utf-8'))
        move = lambda p: [sum(at[r*4 + c]*p[c] for c in range(3)) + at[r*4 + 3] for r in range(3)]
        coat, solid = Thing('Surface_Coat_1'), Thing('3d_mesh(1)')
        self.elements = [element('Tet', [move(p) for p in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))], solid) for _ in range(3)]
        self.elements += [element('Tri', [move(t[i:i + 3]) for i in (0, 3, 6)], coat) for t in data['coat']]

    def Find(self, name):
        return self.elements[int(name[8:-1]) - 1]


class Groups(list):
    def CreateGroupBuilder(self, old):
        items = []
        builder = NS(Selection=NS(Add=items.extend), Destroy=lambda: None)
        builder.Commit = lambda: self.append(Thing(builder.Name, items=items))
        return builder


class Table:
    def __init__(self): self.value = None
    def SetScalarFieldWrapperPropertyValue(self, name, wrapper): self.value = (name, wrapper)
    def SetTablePropertyWithoutValue(self, name, wrapper=None): pass
    def SetTextPropertyValue(self, name, text): self.text = text


class Simulation:
    def __init__(self):
        self.made, self.ActiveSolution = [], None
        self.LbcFolders = NS(CreateFolder=lambda name, kind, parent: Thing(name))

    def CreateSolution(self, solver, analysis, kind, name, *axisym):
        if os.environ.get('MOCK_NO_SOLUTION'):
            raise RuntimeError('no such solution')
        assert (solver, analysis, kind, axisym) == ('NX SPACE SYSTEMS THERMAL', 'Thermal', 'Space Systems Thermal', ('NotSet',))
        return Thing(name)

    def CreateBcBuilderForSimulationObjectDescriptor(self, descriptor, name, kind):
        assert (descriptor, kind) == ('Contact Thermal Coupling', 35)
        sides = {}
        table = Table()

        def commit():
            if os.environ.get('MOCK_BC_FAIL', '-') in name:
                raise RuntimeError('BC refused')
            self.made.append(dict(name=name, value=table.value, folder=builder.DestinationFolder.Name,
                                  sides=[[[[n.Coordinates.X, n.Coordinates.Y, n.Coordinates.Z] for n in e.GetNodes()] for e in sides[i].items] for i in (0, 1)]))
            return Thing(name)

        builder = NS(PropertyTable=table, TargetSetManager=NS(SetTargetSetGroup=lambda i, kind, group: sides.__setitem__(i, group)),
                     DestinationFolder=None, CommitAddBc=commit, Destroy=lambda: None)
        return builder


class Sim(Thing):
    def __init__(self, path):
        super().__init__(FullPath=path, Simulation=None, CaeGroups=Groups(), UnitCollection=NS(FindObject=lambda name: name),
                         Expressions=NS(CreateSystemExpressionWithUnits=lambda value, unit: (value, unit)),
                         FieldManager=NS(CreateScalarFieldWrapper=lambda e: e))

    def FinalizeCreation(self, afm, layer, text):
        assert afm is parts.BaseWork and layer == -1
        self.afm, self.Simulation = afm, Simulation()
        parts.BaseWork = self

    def FindObject(self, name):
        kind, number = name[:-1].split('[')
        assert kind == 'FEModelOccurrence'
        return self.afm.items[int(number) - 1]

    def Save(self, components, close):
        assert (components, close) == ('no', 'no')
        Path(self.FullPath).write_text(json.dumps(dict(afm=self.afm.FullPath, solution=self.Simulation.ActiveSolution and self.Simulation.ActiveSolution.Name,
                                                       couplings=self.Simulation.made)), encoding='utf-8')


class Parts(list):
    LoadOptions = NS(SetSearchDirectories=lambda paths, deep: None)
    BaseWork = None

    def OpenBaseDisplay(self, path):
        part = Thing(FullPath=path)
        if path.endswith('.afm'):
            assert self, 'the assembly is opened before its AFM'
            rows = [text.split('|') for text in Path(path).read_text(encoding='utf-8').splitlines()]
            part.items = [Occurrence(row[1], [float(v) for v in row[3].split(',')]) for row in rows]
            part.GetSolverAndAnalysisType = lambda: ('NX SPACE SYSTEMS THERMAL', 'Thermal')
        self.append(part)
        self.BaseWork = part
        return part, None

    def NewBaseDisplay(self, path, units):
        assert units == 'mm'
        return Sim(path)


parts = Parts()
listing = NS(Open=lambda: None, WriteLine=print)
session = NS(Parts=parts, ListingWindow=listing, SetUndoMark=lambda *a: 1)
false = {'FalseValue': 'no'}
nx = sys.modules['NXOpen'] = types.ModuleType('NXOpen')
nx.Session = NS(GetSession=lambda: session, MarkVisibility=NS(Visible=1))
nx.BasePart = NS(Units=NS(Millimeters='mm'), SaveComponents=NS(**false), CloseAfterSave=NS(**false))
nx.LoadOptions = NS(LoadMethod=NS(SearchDirectories=1), LoadComponents=NS(All=1), LoadOption=NS(FullyLoad=1))
nx.CAE = sys.modules['NXOpen.CAE'] = types.ModuleType('NXOpen.CAE')
nx.CAE.SimSimulation = NS(AxisymAbstractionType=NS(NotSet='NotSet'))
nx.CAE.CaeSetGroupFilterType = NS(ShellElement='ShellElement')
nx.CAE.SimLbcFolder = NS(Type=NS(SimulationObject=1))
runpy.run_path(str(journal), run_name='__main__')
