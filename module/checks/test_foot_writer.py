"""NXOpen CAE test doubles for Box and Foot CQUAD4 shells. No NX license needed."""
import importlib.util
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock


SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'


class Table:
    def __init__(self, key):
        self.key = key
        self.value = None

    def GetPropertyCount(self):
        return 1

    def GetPropertyNameByIndex(self, i):
        assert i == 0
        return self.key

    def SetNamedPropertyTablePropertyValue(self, key, value):
        assert key == self.key
        self.value = value

    def GetNamedPropertyTablePropertyValue(self, key):
        assert key == self.key
        return self.value

    def SetScalarWithDataPropertyValue(self, key, value, unit):
        self.SetNamedPropertyTablePropertyValue(key, (value, unit))

    GetScalarWithDataPropertyValue = GetNamedPropertyTablePropertyValue


class NativeCAE:
    """Keep saved collectors on the meshes, not in a separate validation lookup."""
    def __init__(self, inches=False):
        self.nodes, self.elements, self.properties, self.builders = [], [], [], []
        self.mm = NS(Symbol='mm', TypeName='MilliMeter', scale=1.)
        self.inch = NS(Symbol='in', TypeName='Inch', scale=25.4)
        self.PartUnits = 'in' if inches else 'mm'
        self.UnitCollection = NS(ToArray=lambda: [self.inch, self.mm],
                                 Convert=lambda src, dst, x: x*src.scale/dst.scale)
        self.BaseFEModel = NS(NodeElementMgr=self, MeshManager=self, UpdateFemodel=Mock(),
                              FenodeLabelMap=NS(Dispose=Mock()), FeelementLabelMap=NS(Dispose=Mock()))
        self.PhysicalPropertyTables = self
        self.sf = NS(CountAllNodesOfValidElements=lambda: len(self.nodes),
                     CountAllValidElements=lambda: len(self.elements))

    def builder(self, **kwargs):
        b = NS(Destroy=Mock(), **kwargs)
        self.builders.append(b)
        return b

    def CreateMultipleNodeCreateBuilder(self, count):
        points = []
        b = self.builder(AddNodes=points.extend)

        def commit():
            assert len(points) == count and not self.nodes
            self.nodes = [NS(Label=b.StartLabel+i*b.LabelIncrement, Coordinates=p)
                          for i, p in enumerate(points)]
            return self.nodes[::-1]

        b.CommitNodes = commit
        return b

    def CreatePhysicalPropertyTable(self, prop, library, solver, name, label):
        assert (prop, solver) == ('PSHELL', 'NX NASTRAN')
        assert name.startswith('MODULE_SHELL_')
        assert all(p.Label != label for p in self.properties)
        table = NS(Name=name, Label=label, PropertyTable=Table('Element Thickness'))
        self.properties.append(table)
        return table

    def CreateCollectorBuilder(self, existing, kind):
        assert kind in ('Shell', 'ThinShell')
        if existing:
            return self.builder(PropertyTable=existing.props)
        b = self.builder(PropertyTable=Table('shell_property'))
        b.Commit = lambda: NS(Tag=100+len(self.properties), Name=b.CollectorName,
                              props=b.PropertyTable)
        return b

    def CreateMultipleElementCreateBuilder(self, count):
        assert count > 0
        rows = []
        dest = NS()
        el = NS(DestinationCollector=dest, GetElementTypeNames=lambda: ['CTRIA3', 'CQUAD4'])
        b = self.builder(ElementType=el, AddElement=rows.append)

        def commit():
            assert b.NewMeshOption == 'new' and el.ElementOrder == 'linear'
            assert len(rows) == count and b.StartLabel == len(self.elements)+1
            assert el.ElementDimension == '2D'
            assert el.ElementTypeName == 'CQUAD4' and not dest.AutomaticMode
            assert dest.ElementContainer.Name.startswith('MODULE_SHELL_')
            mesh = NS(MeshCollector=dest.ElementContainer)
            for i, row in enumerate(rows):
                assert len(row) == 4
                self.elements.append(NS(Label=b.StartLabel+i*b.LabelIncrement, Mesh=mesh,
                                        Shape='quad', NumberOfCornerNodes=4,
                                        GetNodes=lambda row=row: row))
            return self.elements[-count:]

        b.CommitElements = commit
        return b

    def reopen(self):
        # Retag and clone the persisted property links. Discard each creation builder.
        self.builders.clear()
        meshes = deepcopy([e.Mesh for e in self.elements])
        for e, m in zip(self.elements, meshes):
            e.Mesh = m
            if m.MeshCollector:
                m.MeshCollector.Tag = -abs(m.MeshCollector.Tag)
        nm, em = self.BaseFEModel.FenodeLabelMap, self.BaseFEModel.FeelementLabelMap
        nm.NumNodes, nm.GetNode = len(self.nodes), lambda i: self.nodes[i-1]
        em.NumElements, em.GetElement = len(self.elements), lambda i: self.elements[i-1]


class FootWriter(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('module_foot_writer', SOURCE)
        self.nx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.nx)
        cae = NS(MeshCollector=NS(Null=None),
                 MultipleElementCreateBuilder=NS(NewMeshType=NS(Create='new')),
                 ElementTypeBuilder=NS(ElementType=NS(QuadShell='2D'),
                                       ElementOrderType=NS(Linear='linear')),
                 ElementTypes=NS(Shape=NS(Quad='quad')))
        self.nx.NXOpen = NS(CAE=cae, Point3d=lambda x, y, z: NS(X=x, Y=y, Z=z),
                            BasePart=NS(Units=NS(Millimeters='mm', Inches='in')))
        self.report = self.nx.ModuleLog('', '')
        points = [(x, y, z) for z in (0, 1) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
        points.extend((x, y, 0) for x in (2, 3, 4) for y in (0, 1))
        # The floor and first two Foot cells share a PSHELL. The thinner
        # end of the pad shares its PSHELL with the four walls and lid.
        thick = [(0, 3, 2, 1), (1, 2, 9, 8), (8, 9, 11, 10)]
        thin = [(10, 11, 13, 12), (4, 5, 6, 7), (0, 1, 5, 4),
                (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        self.plan = dict(points=points, hex_count=0, box_count=6, foot_count=3,
                         elements=thick+thin, quads={2.5: thick, 1.: thin})
        self.fem = NativeCAE(inches=True)

    def write(self):
        self.nx.write_mesh(self.fem, self.plan, self.report)
        self.assertTrue(all(b.Destroy.call_count == 1 for b in self.fem.builders))
        self.fem.BaseFEModel.UpdateFemodel.assert_called_once()
        self.fem.reopen()

    def validate(self, full=True):
        self.nx.verify_mesh(self.fem, self.fem.sf, self.plan, self.report, full)

    def test_shared_shell_nodes_units_and_two_pshells(self):
        self.write()
        e = self.fem.elements
        for first, second, wall in ((3, 0, 0), (2, 1, 1)):
            self.assertIs(e[0].GetNodes()[first], e[1].GetNodes()[second])
            self.assertIs(e[0].GetNodes()[first], e[6].GetNodes()[wall])
        self.assertIs(e[0].Mesh.MeshCollector, e[1].Mesh.MeshCollector)
        self.assertIsNot(e[0].Mesh.MeshCollector, e[6].Mesh.MeshCollector)
        self.assertAlmostEqual(self.fem.nodes[1].Coordinates.X, 1/25.4)
        self.assertEqual([p.PropertyTable.value for p in self.fem.properties],
                         [(2.5, self.fem.mm), (1., self.fem.mm)])
        self.validate(False)
        e[1].Mesh.MeshCollector.props.value.PropertyTable.value = (2.5/25.4, self.fem.inch)
        self.validate()
        self.assertTrue(all(b.Destroy.call_count == 1 for b in self.fem.builders))

    def test_single_quad_mm_writer(self):
        self.fem = NativeCAE()
        q = (0, 1, 2, 3)
        self.plan = dict(points=self.plan['points'][:4], hex_count=0, elements=[q], quads={1.: [q]})
        self.write()
        self.validate()
        self.assertEqual(self.fem.elements[0].Shape, 'quad')

    def test_reject_old_solid_and_empty_plans_before_writing(self):
        for plan in (dict(points=self.plan['points'][:8], elements=[tuple(range(8))]),
                     dict(points=self.plan['points'][:8], elements=[tuple(range(8))],
                          hex_count=1, quads={}),
                     dict(points=[], elements=[], hex_count=0, quads={})):
            with self.subTest(plan=plan), self.assertRaises(RuntimeError):
                self.nx.write_mesh(self.fem, plan, self.report)
        self.assertFalse(self.fem.builders)
        self.assertFalse(self.fem.nodes)

    def test_invalid_saved_element_count(self):
        self.write()
        self.fem.sf.CountAllValidElements = lambda: 1
        with self.assertRaisesRegex(RuntimeError, '요소 수'):
            self.validate()

    def test_wrong_collector_inside_group(self):
        self.write()
        self.fem.elements[2].Mesh = self.fem.elements[3].Mesh
        with self.assertRaisesRegex(RuntimeError, 'PSHELL.*3'):
            self.validate()
        self.fem.BaseFEModel.FeelementLabelMap.Dispose.assert_called_once()

    def test_lost_property_link_on_save(self):
        self.write()
        self.fem.elements[1].Mesh.MeshCollector.props.value = None
        with self.assertRaisesRegex(RuntimeError, 'PSHELL'):
            self.validate(False)
        self.fem.builders[-1].Destroy.assert_called_once()

    def test_changed_thickness_on_reopen(self):
        self.write()
        self.fem.elements[1].Mesh.MeshCollector.props.value.PropertyTable.value = (1., self.fem.mm)
        with self.assertRaisesRegex(RuntimeError, 'PSHELL'):
            self.validate()

    def test_changed_connectivity_and_shape(self):
        self.write()
        e = self.fem.elements[1]
        e.GetNodes().reverse()
        with self.assertRaisesRegex(RuntimeError, '요소 방향'):
            self.validate()
        e.GetNodes().reverse()
        e.Shape = 'hex'
        with self.assertRaisesRegex(RuntimeError, '형식'):
            self.validate()

    def test_missing_group_prevents_partial_mesh(self):
        del self.plan['quads'][1.]
        with self.assertRaisesRegex(RuntimeError, 'PSHELL'):
            self.nx.write_mesh(self.fem, self.plan, self.report)
        self.assertFalse(self.fem.nodes)


if __name__ == '__main__':
    unittest.main()
