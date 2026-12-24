"""NXOpen stand-in for Coupling.py, Contact.py and Heat.py. Run by mocknx.py.

The real nx_create_couplings.py picks the elements and creates groups and couplings. Only the bolt scan is replaced:
finding bolts and contacts needs real CAD geometry. MOCK_SCAN names a folder with the CSV files it would have written.
"""
import json
import os
import re
from pathlib import Path
import runpy
import shutil
import time
import sys
import types
from types import SimpleNamespace as NS

journal = Path(sys.argv[1])
scan = journal.parent/'coupling'/'nx_boltscan.py'
source = os.environ.get('MOCK_SCAN', '')
if journal.name != 'Coupling.py':
    pass
elif source == 'fail':
    scan.write_text('def main():\n    raise RuntimeError("scan failed")\n')
else:
    if source:
        for file in Path(source).glob('*.csv'):
            shutil.copyfile(file, scan.parent/file.name)
    else:
        (scan.parent/'nx_bolt_scan_joints.csv').write_text('status,confidence,pair,primary,secondary,value,why,kind,size,bolt_count\n')
    # The functions that ScanSteps.py follows, called in the order of the real scan.
    scan.write_text('''import glob, os, time
METHODS, LAST_RUN = [("A", "", {}), ("B", "", {})], {}
def wait(): time.sleep(float(os.environ.get("MOCK_DELAY", 0))/2)
def walk_components(part): wait()
def planar_faces_of(item, config, stats): wait()
def cached_hole_walls(part, bolt, *rest): wait()
def detect_joints(bolts, parts):
    for bolt in bolts:
        for part in parts: cached_hole_walls(part, bolt)
def run_methods(bolts, parts):
    for method in METHODS: detect_joints(bolts, parts)
def contact_patch(first, second, *rest): wait()
def near_contacts(parts): contact_patch(parts[1], parts[0])
def design_contacts(parts):
    contact_patch(parts[0], parts[1])
    near_contacts(parts)
def main():
    parts = [dict(name=n, category="part") for n in ("plate", "board")]
    bolts = [dict(name="M3_%d" % n, category="bolt") for n in (1, 2)]
    LAST_RUN["items"] = parts + bolts
    walk_components(None)
    for part in parts: planar_faces_of(part, {}, {})
    run_methods(bolts, parts)
    detect_joints(bolts, parts)
    design_contacts(parts)
    for f in glob.glob(os.path.join(os.path.dirname(__file__), "*.csv")): os.utime(f)
''', encoding='utf-8')

tags = iter(range(1, 10**9))


class Thing:
    def __init__(self, name='', **values):
        self.Name, self.Tag, self.IsModified = name, next(tags), False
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
        self.elements = []
        for x, y, z, dx, dy, dz in json.loads(Path(data['cad']).read_text(encoding='utf-8')).get('boxes', [[0, 0, 0, 300, 400, 0]]):
            corner = lambda i: move((x + dx*(i & 1), y + dy*(i >> 1 & 1), z + dz*(i >> 2)))
            self.elements += [element('Tet', [corner(i) for i in t], solid) for t in ((0, 1, 2, 4), (3, 1, 2, 7), (5, 1, 4, 7), (6, 2, 4, 7), (1, 2, 4, 7))]
        # The coat follows the solid elements, of which only a few exist here. MOCK_LABELS: the assembly has its own labels.
        self.elements += [None]*(data.get('tets', 0) - len(self.elements) + int(os.environ.get('MOCK_LABELS', 0)))
        self.elements += [element('Tri', [move(t[i:i + 3]) for i in (0, 3, 6)], coat) for t in data['coat']]

    def Find(self, name):
        with open(journal.parent/'finds.txt', 'a') as file:
            file.write(name + '\n')
        found = self.elements[int(name[8:-1]) - 1]
        if found is None:
            raise RuntimeError('no object found')
        return found


class Group(Thing):
    def SetName(self, name):
        raise RuntimeError('SetName refused')


class Groups(list):
    def CreateGroupBuilder(self, old):
        items = []
        builder = NS(Selection=NS(Add=items.extend), Destroy=lambda: None)

        def commit():
            # MOCK_GROUP: NX makes no group and says nothing, refuses it, or writes its name in capitals.
            mode = os.environ.get('MOCK_GROUP')
            if mode == 'refuse':
                raise RuntimeError('Invalid group name')
            if mode != 'none':
                self.append(Group(builder.Name.upper() if mode == 'capitals' else builder.Name, items=items))
        builder.Commit = commit
        return builder


class Table:
    def __init__(self): self.value = None
    def SetScalarFieldWrapperPropertyValue(self, name, wrapper): self.value = (name, wrapper)
    def SetTablePropertyWithoutValue(self, name, wrapper=None): pass
    def SetTextPropertyValue(self, name, text): self.text = text
    names = ['description', 'Distribution', os.environ.get('MOCK_HEAT_NAME', 'Heat Load')]
    def GetPropertyCount(self): return 3
    def GetPropertyNameByIndex(self, i): return self.names[i]
    def GetBasePropertyType(self, name): return 'ScalarFieldWrapper' if name == self.names[2] else 'Integer'


def points(elements):
    return [[[n.Coordinates.X, n.Coordinates.Y, n.Coordinates.Z] for n in e.GetNodes()] for e in elements]


class Coupling(Thing):
    """MOCK_BC_NAME: NX names a new coupling itself. With 'fixed' it also refuses SetName, with 'locked' every change."""
    def __init__(self, name, **values):
        mode = os.environ.get('MOCK_BC_NAME')
        super().__init__('Thermal Coupling(1)' if mode else name, **values)
        self.data['name'] = self.Name

    def SetName(self, name):
        if os.environ.get('MOCK_BC_NAME') in ('fixed', 'locked'):
            raise RuntimeError('SetName refused')
        self.Name = self.data['name'] = name


class Simulation:
    SimulationObjects = property(lambda self: self.objects)

    def __init__(self):
        self.objects, self.ActiveSolution, self.Loads, self.Solutions = [], None, [], []
        self.LbcFolders = NS(CreateFolder=lambda name, kind, parent: Thing(name))

    def CreateSolution(self, solver, analysis, kind, name, *axisym):
        if os.environ.get('MOCK_NO_SOLUTION'):
            raise RuntimeError('no such solution')
        assert (solver, analysis, kind, axisym) == ('NX SPACE SYSTEMS THERMAL', 'Thermal', 'Space Systems Thermal', ('NotSet',))
        return Thing(name)

    def CreateBcBuilderForSimulationObjectDescriptor(self, descriptor, name, kind):
        if descriptor not in ('Contact Thermal Coupling', os.environ.get('MOCK_PERFECT', 'Perfect Contact')) or kind != 35:
            raise RuntimeError('invalid descriptor')
        sides = {}
        table = Table()
        # Real NX keeps the object of a builder that is destroyed without a commit.
        begun = Coupling(name, DescriptorName=descriptor, data=dict(name=name, descriptor=descriptor, value=None, text='', folder=None, sides=[[], []]))
        self.objects.append(begun)

        def commit():
            time.sleep(float(os.environ.get('MOCK_DELAY', 0)))
            if os.environ.get('MOCK_BC_FAIL', 'no such name') in name:
                raise RuntimeError('BC refused')
            self.objects.remove(begun)
            self.objects.append(Coupling(name, DescriptorName=descriptor, data=dict(name=name, descriptor=descriptor, value=table.value, text=getattr(table, 'text', ''),
                                                      folder=builder.DestinationFolder and builder.DestinationFolder.Name,
                                                      sides=[points(sides[i].items) for i in (0, 1)])))
            return self.objects[-1]

        builder = NS(PropertyTable=table, TargetSetManager=NS(SetTargetSetGroup=lambda i, kind, group: sides.__setitem__(i, group)),
                     DestinationFolder=None, CommitAddBc=commit, Destroy=lambda: None)
        return builder


    def CreateBcBuilderForBc(self, item):
        def commit():
            if os.environ.get('MOCK_BC_NAME') != 'locked':
                item.Name = item.data['name'] = builder.BcName
        builder = NS(CommitBc=commit, Destroy=lambda: None)
        return builder

    def CreateBcBuilderForLoadDescriptor(self, descriptor, name):
        assert descriptor == 'Heat Load'
        target, table, groups = [], Table(), len(parts.BaseWork.CaeGroups)

        def commit():
            if os.environ.get('MOCK_BC_FAIL', 'no such name') in name:
                raise RuntimeError('BC refused')
            assert len(parts.BaseWork.CaeGroups) == groups, 'the groups are made before the load'
            (index, group, items), = target
            assert index == 0 and set(e.Shape for e in items) == {'Tri'} and (group is None or name.upper().startswith(group.upper() + '['))
            points = [[n.Coordinates.X, n.Coordinates.Y, n.Coordinates.Z] for e in items for n in e.GetNodes()]
            self.Loads.append(Thing(name, data=dict(name=name, value=table.value, text=table.text, count=len(items), group=group,
                                                    box=[f(p[k] for p in points) for f in (min, max) for k in range(3)])))
            return self.Loads[-1]

        def by_group(index, kind, group):
            assert kind == 'ShellElement'
            target.append((index, group.Name, group.items))

        def by_members(index, objects):
            if os.environ.get('MOCK_MEMBERS'):
                raise RuntimeError('Members refused')
            target.append((index, None, [o.Obj for o in objects]))
        return NS(PropertyTable=table, TargetSetManager=NS(SetTargetSetGroup=by_group, SetTargetSetMembers=by_members), CommitAddBc=commit, Destroy=lambda: None)


class Field(Thing):
    def __init__(self, name, data): super().__init__(name, data=data)
    def EditFieldTable(self, x, y, values): self.data.update(x=x, y=y, values=values, edits=self.data['edits'] + 1)


class Fields:
    CreateScalarFieldWrapper = staticmethod(lambda e: e)
    CreateScalarFieldWrapperWithExpression = staticmethod(lambda e: e)
    GetNameVariable = staticmethod(lambda name, measure: (name, measure))
    CreateIndependentVariable = staticmethod(lambda field, name, unit, *limits: name + (unit.TypeName,) if len(limits) == 10 else 1/0)
    CreateDependentVariable = staticmethod(lambda field, name, unit: name + (unit.TypeName,))
    def __init__(self): self.Fields = []
    def CreateFieldTable(self, name, x, y, values):
        # As NX told 성연 for [TL][A_2_b][2W][500-700]. MOCK_FIELD: the longest name it takes.
        if not re.match('[A-Za-z][A-Za-z0-9_]*$', name) or len(name) > int(os.environ.get('MOCK_FIELD', 200)):
            raise RuntimeError('Field name contains invalid characters')
        assert name.upper() not in [f.Name.upper() for f in self.Fields]
        self.Fields.append(Field(name, dict(x=x, y=y, values=values, edits=0)))
        return self.Fields[-1]
    def DeleteField(self, field): self.Fields.remove(field)

    def CreateScalarFieldWrapperWithField(self, field, scale):
        # MOCK_FLOW=refuse: the load takes a power only.
        if os.environ.get('MOCK_FLOW') == 'refuse' and field.data['y'][0][1] != 'Power':
            raise RuntimeError('Invalid measure')
        return dict(field=field.Name, scale=scale)


class Units(list):
    FindObject = staticmethod(lambda name: name)


units = Units([NS(TypeName='MilliMeter', Abbreviation='mm', Measure='Length'), NS(TypeName='Second', Abbreviation='s', Measure='Time'),
               NS(TypeName='Watt', Abbreviation='W', Measure='Power')]
              + [NS(TypeName='Watt', Abbreviation='W', Measure='Heat Flow Rate')] * bool(os.environ.get('MOCK_FLOW')))


class Sim(Thing):
    def __init__(self, path):
        super().__init__(FullPath=path, Simulation=None, CaeGroups=Groups(), UnitCollection=units,
                         Expressions=NS(CreateSystemExpressionWithUnits=lambda value, unit: (value, getattr(unit, 'TypeName', unit))),
                         FieldManager=Fields())

    def FinalizeCreation(self, afm, layer, text):
        assert afm is parts.BaseWork and layer == -1
        self.afm, self.Simulation = afm, Simulation()
        parts.BaseWork = self

    def FindObject(self, name):
        kind, number = name[:-1].split('[')
        assert kind == 'FEModelOccurrence'
        return self.afm.items[int(number) - 1]

    def SaveAs(self, path):
        assert Path(path).parent == Path(self.FullPath).parent
        if os.environ.get('MOCK_SAVE_CRASH') == 'as':
            sys.stdout.flush()
            os._exit(3)

    def Save(self, components, close):
        assert close == 'no' and (components == 'no' or journal.name == 'SaveTest.py')
        # MOCK_SAVE_CRASH: NX dies on saving everything while the SIM has this kind.
        kinds = dict(couplings=self.Simulation.objects, loads=self.Simulation.Loads, groups=self.CaeGroups, solution=self.Simulation.Solutions, always=[1])
        if components == 'all' and (kinds.get(os.environ.get('MOCK_SAVE_CRASH')) or os.environ.get('MOCK_SAVE_CRASH') in ('afm', 'file', 'name', 'ideal', 'fem')):
            sys.stdout.flush()
            os._exit(3)
        Path(self.FullPath).write_text(json.dumps(dict(afm=self.afm.FullPath, solution=self.Simulation.ActiveSolution and self.Simulation.ActiveSolution.Name,
                                                       couplings=[o.data for o in self.Simulation.objects],
                                                       elements={g.Name: points(g.items) for g in self.CaeGroups},
                                                       loads=[o.data for o in self.Simulation.Loads], fields={f.Name: f.data for f in self.FieldManager.Fields}, groups=[g.Name for g in self.CaeGroups])), encoding='utf-8')


class Parts(list):
    LoadOptions = NS(SetSearchDirectories=lambda paths, deep: None)
    BaseWork = None

    def OpenBaseDisplay(self, path):
        if path.endswith('.sim'):
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            if journal.name == 'SaveTest.py':
                self.append(Thing(FullPath=str(Path(path).parent/'top.prt')))
                self[-1].IsModified = True
                self[-1].Save = lambda components, close: os._exit(3) if os.environ.get('MOCK_SAVE_CRASH') == 'file' else None
                self.OpenBaseDisplay(str(Path(path).with_name(Path(data['afm']).name)))
                data['afm'] = self.BaseWork.FullPath
            part = Sim(path)
            self.append(part)
            part.FinalizeCreation(self.BaseWork, -1, [])
            assert data['afm'] == part.afm.FullPath
            part.Simulation.objects = [Thing(o['name'], data=o, DescriptorName=o['descriptor']) for o in data['couplings']]
            part.Simulation.ActiveSolution = data['solution'] and Thing(data['solution'])
            part.Simulation.Solutions = [part.Simulation.ActiveSolution] * bool(data['solution'])
            part.Simulation.Loads = [Thing(o['name'], data=o) for o in data['loads']]
            part.FieldManager.Fields.extend(Field(n, d) for n, d in data['fields'].items())
            part.CaeGroups.extend(Thing(name, items=[element('Tri', p, None) for p in data['elements'][name]]) for name in data['groups'])
            return part, None
        part = Thing(FullPath=path)
        if path.endswith('.afm'):
            assert self or journal.name == 'SaveTest.py', 'the assembly is opened before its AFM'
            rows = [text.split('|') for text in Path(path).read_text(encoding='utf-8').splitlines()]
            part.items = [Occurrence(row[1], [float(v) for v in row[3].split(',')]) for row in rows]
            part.Save = lambda components, close: os._exit(3) if os.environ.get('MOCK_SAVE_CRASH') in ('afm', 'name', 'ideal', 'fem') else None
            part.GetSolverAndAnalysisType = lambda: ('NX SPACE SYSTEMS THERMAL', 'Thermal')
        elif journal.name == 'SaveTest.py':
            # name: a FEM and its _i.prt have the same base name. ideal: the _i.prt cannot be saved. fem: the FEM itself.
            def save_as(target): part.FullPath = target

            def save_one(components, close):
                crash, fem, every = os.environ.get('MOCK_SAVE_CRASH'), path.endswith('.fem'), components == 'all'
                if crash == 'fem' and fem or crash == 'ideal' and (every or not fem) or crash == 'name' and fem and every and part.FullPath == path:
                    os._exit(3)
            part.Save, part.SaveAs = save_one, save_as
        self.append(part)
        self.BaseWork = part
        return part, None

    def NewBaseDisplay(self, path, units):
        assert units == 'mm'
        return Sim(path)


def delete(items):
    sim = parts.BaseWork
    for owner in (sim.Simulation.Solutions, sim.Simulation.Loads, sim.Simulation.objects, sim.CaeGroups):
        owner[:] = [o for o in owner if o not in items]
    return 0


parts = Parts()
listing = NS(Open=lambda: None, WriteLine=print)
session = NS(Parts=parts, ListingWindow=listing, SetUndoMark=lambda *a: 1, DeleteUndoMark=lambda *a: None,
             UpdateManager=NS(AddObjectsToDeleteList=delete, DoUpdate=lambda mark: 0))
false = {'FalseValue': 'no'}
nx = sys.modules['NXOpen'] = types.ModuleType('NXOpen')
nx.Session = NS(GetSession=lambda: session, MarkVisibility=NS(Visible=1, Invisible=2))
nx.BasePart = NS(Units=NS(Millimeters='mm'), SaveComponents=NS(TrueValue='all', **false), CloseAfterSave=NS(**false))
nx.NXException = RuntimeError
nx.LoadOptions = NS(LoadMethod=NS(SearchDirectories=1), LoadComponents=NS(All=1), LoadOption=NS(FullyLoad=1))
nx.CAE = sys.modules['NXOpen.CAE'] = types.ModuleType('NXOpen.CAE')
nx.CAE.SimSimulation = NS(AxisymAbstractionType=NS(NotSet='NotSet'))
nx.CAE.CaeSetGroupFilterType = NS(ShellElement='ShellElement', Element='Element')
nx.CAE.SetObject, nx.CAE.CaeSetObjectSubType = NS, NS(**{'None': 0})
nx.CAE.SimLbcFolder = NS(Type=NS(SimulationObject=1))
nx.Fields = sys.modules['NXOpen.Fields'] = types.ModuleType('NXOpen.Fields')
nx.Fields.Field = NS(Null=None)
runpy.run_path(str(journal), run_name='__main__')
