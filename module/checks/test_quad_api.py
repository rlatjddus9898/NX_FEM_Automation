"""NX Python binding variants and CQUAD4 shell readback without NX."""
from collections import defaultdict
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from test_silhouette import BASE, FEET, nx, run_fixture


class Thickness:
    def GetPropertyCount(self):
        return 2

    def GetPropertyNameByIndex(self, i):
        return ['material', 'element thickness'][i]

    def SetBaseScalarWithDataPropertyValue(self, key, value, unit):
        assert key == 'element thickness' and unit == 'mm'
        if not isinstance(value, str):
            raise TypeError('Expression text required')
        self.value = float(value)
        self.unit = unit

    def GetBaseScalarWithDataPropertyValue(self, key):
        assert key == 'element thickness'
        return self.value, self.unit


class ShellWriter(unittest.TestCase):
    def setUp(self):
        # A closed six-face shell. The two mounting pads share their root
        # edges with both the Box floor and the corresponding side sheet.
        box = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
               (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        east = [(1, 2, 9, 8), (8, 9, 11, 10)]
        north = [(3, 12, 13, 2)]
        self.plan = dict(points=[(0., 0., 0.), (5., 0., 0.), (5., 5., 0.), (0., 5., 0.),
                                 (0., 0., 6.), (5., 0., 6.), (5., 5., 6.), (0., 5., 6.),
                                 (10., 0., 0.), (10., 5., 0.), (15., 0., 0.), (15., 5., 0.),
                                 (0., 10., 0.), (5., 10., 0.)],
                         elements=box+east+north, hex_count=0, box_count=6, foot_count=3,
                         quads={1.: box, 3.: east, 5.: north})
        self.report = nx.ModuleLog('', 'box.prt')
        self.nodes, self.elements, self.collectors = {}, {}, []
        self.types = ['CQUAD8', 'CTRIA3', 'CQUAD4']
        cae = NS(MultipleElementCreateBuilderNewMeshType=NS(Create=1),
                 ElementTypeBuilder=NS(ElementType=NS(QuadShell='shell'),
                                       ElementOrderType=NS(Linear='linear')),
                 MeshCollector=NS(Null=None), ElementTypesShape=NS(Quad='quad'))
        api = NS(CAE=cae, BasePart=nx.NXOpen.BasePart,
                 Point3d=lambda x, y, z: NS(X=x, Y=y, Z=z))
        swap = patch.object(nx, 'NXOpen', api)
        swap.start()
        self.addCleanup(swap.stop)

        mgr = NS(CreateMultipleNodeCreateBuilder=self.new_nodes,
                 CreateMultipleElementCreateBuilder=self.new_elements)
        fe = NS(NodeElementMgr=mgr, UpdateFemodel=lambda: None,
                MeshManager=NS(CreateCollectorBuilder=self.collector),
                FenodeLabelMap=NS(GetNode=self.nodes.__getitem__, Dispose=lambda: None),
                FeelementLabelMap=NS(GetElement=self.elements.__getitem__, Dispose=lambda: None))
        self.fem = NS(BaseFEModel=fe, PartUnits=2,
                      UnitCollection=NS(FindObject={'MilliMeter': 'mm'}.__getitem__,
                                        Convert=lambda a, b, t: t * {'mm': 1., 'in': 25.4}[a]),
                      PhysicalPropertyTables=NS(CreatePhysicalPropertyTable=self.property))
        self.sf = NS(CountAllNodesOfValidElements=lambda: len(self.nodes),
                     CountAllValidElements=lambda: len(self.elements))

    def property(self, card, lang, solver, name, label):
        self.assertEqual((card, lang, solver), ('PSHELL', 'NX NASTRAN - Structural', 'NX NASTRAN'))
        self.assertTrue(name.startswith('MODULE_SHELL_'))
        return NS(Name=name, PropertyTable=Thickness())

    def collector(self, target, kind):
        self.assertEqual(kind, 'ThinShell')
        if target is None:
            target = NS(Tag=len(self.collectors)+1, props={})
            self.collectors.append(target)
        table = NS(SetNamedPropertyTablePropertyValue=target.props.__setitem__,
                   GetNamedPropertyTablePropertyValue=target.props.get)
        return NS(PropertyTable=table, Commit=lambda: target, Destroy=lambda: None)

    def new_nodes(self, count):
        self.assertEqual(self.nodes, {})

        def add(points):
            for p in points:
                k = len(self.nodes)+1
                self.nodes[k] = NS(Label=k, Coordinates=p)
        return NS(AddNodes=add, CommitNodes=lambda: reversed(list(self.nodes.values())),
                  Destroy=lambda: None)

    def new_elements(self, count):
        added = []
        spec = NS(DestinationCollector=NS())
        spec.GetElementTypeNames = lambda: self.types

        def add(nodes, label):
            self.assertEqual((spec.ElementDimension, spec.ElementOrder, spec.ElementTypeName),
                             ('shell', 'linear', 'CQUAD4'))
            self.assertFalse(spec.DestinationCollector.AutomaticMode)
            self.assertEqual(len(nodes), 4)
            self.assertNotIn(label, self.elements)
            item = NS(Label=label, Shape='quad', NumberOfCornerNodes=len(nodes),
                      Mesh=NS(MeshCollector=spec.DestinationCollector.ElementContainer),
                      GetNodes=lambda: nodes)
            self.elements[label] = item
            added.append(item)
        return NS(ElementType=spec, AddElement=add, CommitElements=lambda: added[::-1], Destroy=lambda: None)

    def verify(self):
        fe = self.fem.BaseFEModel
        fe.FenodeLabelMap.NumNodes = len(self.nodes)
        fe.FeelementLabelMap.NumElements = len(self.elements)
        nx.verify_mesh(self.fem, self.sf, self.plan, self.report, True)

    def test_shared_nodes_labels_and_thickness_survive_readback(self):
        nx.write_mesh(self.fem, self.plan, self.report)
        self.assertEqual(len(self.collectors), 3)
        self.assertAlmostEqual(self.nodes[2].Coordinates.X, 5/25.4)
        for label in (1, 4, 5, 7, 9):
            self.assertTrue(any(n is self.nodes[3] for n in self.elements[label].GetNodes()))
        east = self.elements[7].Mesh.MeshCollector
        self.assertIs(east, self.elements[8].Mesh.MeshCollector)
        self.assertIsNot(east, self.elements[9].Mesh.MeshCollector)
        self.assertIsNot(east, self.elements[4].Mesh.MeshCollector)
        table = east.props['Shell Property'].PropertyTable
        self.assertEqual(table.value, 3.)
        table.unit, table.value = 'in', 3./25.4
        self.verify()
        table.value *= 1.01
        with self.assertRaisesRegex(RuntimeError, '두께 불일치'):
            self.verify()

    def test_four_foot_mesh_uses_same_node_objects_across_collectors(self):
        grid, _ = run_fixture(BASE+FEET)
        self.plan = nx.plan_mesh(grid, 8., self.report)
        nx.write_mesh(self.fem, self.plan, self.report)
        self.verify()
        self.assertEqual(len(self.collectors), len(self.plan['quads']))
        self.assertEqual(len(self.elements), self.plan['box_count'] + self.plan['foot_count'])
        self.assertEqual(self.plan['hex_count'], 0)
        self.assertAlmostEqual(self.plan['foot_area'], 12*12 + 8*11 + 15*12 + 15*14)
        self.assertAlmostEqual(self.plan['area'], 21600 + self.plan['foot_area'])
        owners = defaultdict(list)
        for element in self.elements.values():
            nodes = element.GetNodes()
            for n in nodes:
                self.assertIs(n, self.nodes[n.Label])
            role = self.plan['regions'][element.Label-1]
            for a, b in zip(nodes, nodes[1:]+nodes[:1]):
                owners[tuple(sorted((a.Label, b.Label)))].append(role)
        common = {edge for edge, roles in owners.items() if 'BOX' in roles and 'FOOT' in roles}
        self.assertTrue(common)
        for edge in common:
            self.assertCountEqual(owners[edge], ['BOX', 'BOX', 'FOOT'])
        # All three sheets must reuse the very same labels at every pad.
        for lo, hi in FEET:
            def on_pad(label):
                point = self.plan['points'][label-1]
                return all(a-1e-5 <= p <= b+1e-5 for a, p, b in zip(lo, point, hi))
            self.assertTrue(any(on_pad(a) and on_pad(b) for a, b in common), (lo, hi))

    def test_box_without_feet_uses_quad_labels_from_one(self):
        grid, _ = run_fixture(BASE)
        self.plan = nx.plan_mesh(grid, 8., self.report)
        nx.write_mesh(self.fem, self.plan, self.report)
        self.verify()
        self.assertEqual(self.plan['hex_count'], 0)
        self.assertEqual(self.plan['foot_count'], 0)
        self.assertAlmostEqual(self.plan['area'], 21600)
        self.assertTrue(self.elements)
        self.assertTrue(all(e.Shape == 'quad' for e in self.elements.values()))
        self.assertEqual(set(self.elements), set(range(1, len(self.plan['elements'])+1)))

    def test_reopen_rejects_bad_shape_node_rewiring_or_missing_shell(self):
        nx.write_mesh(self.fem, self.plan, self.report)
        foot = self.elements[8]
        with patch.object(foot, 'Shape', 'tri'):
            with self.assertRaisesRegex(RuntimeError, 'CQUAD4'):
                self.verify()
        with patch.object(foot, 'GetNodes', return_value=foot.GetNodes()[::-1]):
            with self.assertRaisesRegex(RuntimeError, '공유 절점'):
                self.verify()
        foot.Mesh.MeshCollector.props.clear()
        with self.assertRaisesRegex(RuntimeError, 'PSHELL'):
            self.verify()

    def test_no_nonquad_fallback(self):
        self.types.remove('CQUAD4')
        with self.assertRaisesRegex(RuntimeError, 'CQUAD4'):
            nx.write_mesh(self.fem, self.plan, self.report)
        self.assertFalse(self.elements)

    def test_invalid_plan_refused_before_first_node(self):
        for thickness, conn in [(float('nan'), (1, 8, 9, 2)), (0., (1, 8, 9, 2)),
                                (3., (1, 2, 3, 3)), (3., (0, 1, 2, 99)),
                                (3., tuple(range(8)))]:
            plan = dict(self.plan, box_count=1, foot_count=0, elements=[conn], quads={thickness: [conn]})
            with self.assertRaises(RuntimeError):
                nx.write_mesh(self.fem, plan, self.report)
        self.assertFalse(self.nodes)


if __name__ == '__main__':
    unittest.main()
