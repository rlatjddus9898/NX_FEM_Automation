"""NXOpen-shaped stubs for the shell writer. No licensed NX session is used."""
from collections import Counter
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
        self.value = float(value)
        self.unit = unit

    def GetBaseScalarWithDataPropertyValue(self, key):
        assert key == 'element thickness'
        return self.value, self.unit


class ShellWriter(unittest.TestCase):
    def setUp(self):
        # A floor, wall and pad meet along node pair 2-3.
        self.plan = dict(points=[(0., 0., 0.), (5., 0., 0.), (5., 5., 0.), (0., 5., 0.),
                                 (5., 0., 6.), (5., 5., 6.), (10., 0., 0.), (10., 5., 0.),
                                 (5., 0., 12.), (5., 5., 12.)],
                         elements=[(0, 1, 2, 3), (1, 2, 5, 4), (1, 6, 7, 2), (4, 5, 9, 8)],
                         regions=['FLOOR', 'WALL', 'FOOT', 'WALL'],
                         thickness=[2.5, 3., 5., 3.])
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
                FenodeLabelMap=NS(GetNode=self.nodes.__getitem__, NumNodes=10, Dispose=lambda: None),
                FeelementLabelMap=NS(GetElement=self.elements.__getitem__, NumElements=4, Dispose=lambda: None))
        self.fem = NS(BaseFEModel=fe, PartUnits=2,
                      UnitCollection=NS(FindObject={'MilliMeter': 'mm'}.__getitem__,
                                        Convert=lambda a, b, t: t * {'mm': 1., 'in': 25.4}[a]),
                      PhysicalPropertyTables=NS(CreatePhysicalPropertyTable=self.property))
        self.sf = NS(CountAllNodesOfValidElements=lambda: len(self.nodes),
                     CountAllValidElements=lambda: len(self.elements))

    def property(self, card, lang, solver, name, label):
        self.assertEqual((card, lang, solver), ('PSHELL', 'NX NASTRAN - Structural', 'NX NASTRAN'))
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
        spec = NS(DestinationCollector=NS(), GetElementTypeNames=lambda: self.types)
        def add(nodes, label):
            self.assertEqual((spec.ElementDimension, spec.ElementOrder, spec.ElementTypeName),
                             ('shell', 'linear', 'CQUAD4'))
            self.assertFalse(spec.DestinationCollector.AutomaticMode)
            self.assertEqual(len(nodes), 4)
            self.assertNotIn(label, self.elements)
            item = NS(Label=label, Shape='quad', NumberOfCornerNodes=4,
                      Mesh=NS(MeshCollector=spec.DestinationCollector.ElementContainer),
                      GetNodes=lambda: nodes)
            self.elements[label] = item
            added.append(item)
        return NS(ElementType=spec, AddElement=add, CommitElements=lambda: added, Destroy=lambda: None)

    def verify(self):
        nx.verify_mesh(self.fem, self.sf, self.plan, self.report, True)

    def test_shared_nodes_labels_and_thickness_survive_readback(self):
        nx.write_mesh(self.fem, self.plan, self.report)
        self.assertEqual(len(self.collectors), 3)
        self.assertAlmostEqual(self.nodes[2].Coordinates.X, 5/25.4)
        for label in (1, 2, 3):
            nodes = self.elements[label].GetNodes()
            for k in (2, 3):
                self.assertTrue(any(n is self.nodes[k] for n in nodes))
        wall = self.elements[2].Mesh.MeshCollector
        self.assertIs(wall, self.elements[4].Mesh.MeshCollector)
        table = wall.props['Shell Property'].PropertyTable
        self.assertEqual(table.value, 3.)
        table.unit, table.value = 'in', 3./25.4
        self.verify()
        table.value *= 1.01
        with self.assertRaisesRegex(RuntimeError, '두께 불일치'):
            self.verify()

    def test_four_foot_mesh_uses_same_node_objects_across_collectors(self):
        grid, _ = run_fixture(BASE+FEET)
        self.plan = nx.plan_mesh(grid, 8., self.report)
        fe = self.fem.BaseFEModel
        fe.FenodeLabelMap.NumNodes = len(self.plan['points'])
        fe.FeelementLabelMap.NumElements = len(self.plan['elements'])
        nx.write_mesh(self.fem, self.plan, self.report)
        self.verify()
        self.assertTrue(self.plan['foot_edges'])
        owners = {'FLOOR': Counter(), 'WALL': Counter(), 'FOOT': Counter()}
        for label, element in self.elements.items():
            nodes = element.GetNodes()
            for a, b in zip(nodes, nodes[1:]+nodes[:1]):
                edge = tuple(sorted((a.Label-1, b.Label-1)))
                owners[self.plan['regions'][label-1]][edge] += 1
                self.assertIs(a, self.nodes[a.Label])
                self.assertIs(b, self.nodes[b.Label])
        # Derive the joints from actual builder node IDs independently of the plan.
        floor, wall, foot = (owners[key] for key in ('FLOOR', 'WALL', 'FOOT'))
        boundary = {edge for edge, count in floor.items() if count == 1}
        self.assertTrue(boundary)
        self.assertEqual(wall.keys() & floor.keys(), boundary)
        self.assertTrue(all(wall[edge] == 1 for edge in boundary))
        roots = foot.keys() & (wall.keys() | floor.keys())
        self.assertCountEqual(self.plan['foot_edges'], roots)
        # Each of the four pads must own a distinct contiguous root segment.
        neighbors = {}
        for a, b in roots:
            neighbors.setdefault(a, set()).add(b)
            neighbors.setdefault(b, set()).add(a)
        self.assertEqual(sum(len(n) == 1 for n in neighbors.values()), 8)
        self.assertTrue(all(len(n) <= 2 for n in neighbors.values()))
        remaining = set(neighbors)
        segments = 0
        while remaining:
            segments += 1
            stack = [next(iter(remaining))]
            while stack:
                node = stack.pop()
                if node in remaining:
                    remaining.remove(node)
                    stack.extend(neighbors[node])
        self.assertEqual(segments, 4)

    def test_reopen_rejects_mixed_shapes_node_rewiring_or_missing_shell(self):
        nx.write_mesh(self.fem, self.plan, self.report)
        foot = self.elements[3]
        with patch.object(foot, 'Shape', 'tri'):
            with self.assertRaisesRegex(RuntimeError, '4절점'):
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
        for key, change in [('thickness', [2.5, float('nan'), 5., 3.]),
                            ('thickness', [2.5]), ('elements', [(1, 2, 3, 3)] * 4)]:
            with self.assertRaises(RuntimeError):
                nx.write_mesh(self.fem, dict(self.plan, **{key: change}), self.report)
        self.assertFalse(self.nodes)


if __name__ == '__main__':
    unittest.main()
