# -*- coding: utf-8 -*-
"""오프라인 테스트용 NXOpen.CAE 목(mock)."""

from . import TaggedObject, UnitCollection, ExpressionCollection, Expression
from .Fields import ScalarFieldWrapper, FieldManager


# ----------------------------------------------------------------- entities
class CAEFace(TaggedObject):
    pass


class CAEEdge(TaggedObject):
    pass


class CAEBody(TaggedObject):
    pass


class FEElement(TaggedObject):
    pass


class FENode(TaggedObject):
    pass


class _FilterType(object):
    # NX 2027 에서 확인된 열거자 (Element · BeamElement 는 Enclosure Radiation 녹화)
    ShellElement = "ShellElement"
    Element = "Element"
    BeamElement = "BeamElement"
    GeomFace = "GeomFace"
    GeomEdge = "GeomEdge"
    GeomBody = "GeomBody"
    FeElem = "FeElem"
    FeNode = "FeNode"


CaeSetGroupFilterType = _FilterType


# ------------------------------------------------------------------- groups
class CaeGroup(TaggedObject):
    def __init__(self, name, entities):
        TaggedObject.__init__(self, name)
        self._entities = list(entities)

    def GetEntities(self):
        return list(self._entities)


# --------------------------------------------------------------- BC classes
class SimBC(TaggedObject):
    def __init__(self, name, descriptor):
        TaggedObject.__init__(self, name)
        self.Descriptor = descriptor


class SimSimulationObject(SimBC):
    pass


class SimLoad(SimBC):
    pass


class SimConstraint(SimBC):
    pass


# --------------------------------------------------------------- properties
class PropertyTable(object):
    """
    SST Thermal Coupling 의 PropertyTable 목.

    방식 선택 속성은 없고, 방식 이름 자체가 property 이름이다.
    쓰려는 방식에는 ScalarFieldWrapper 로 값이 들어가고,
    나머지는 SetTablePropertyWithoutValue 로 비워진다.
    """

    METHOD_PROPS = (
        "Total Conductance",
        "Total Resistance",
        "Heat Transfer Coefficient",
        "Conductive Proportional to Distance",
        "Conductance per Length",
        "Conductance per Length Override",
    )

    def __init__(self):
        self.values = {}
        self.cleared = []          # 비워진 property 이름 (중복 없음)
        self.clear_calls = 0       # SetTablePropertyWithoutValue 호출 횟수
        self.text_values = {}
        # 대화상자가 열릴 때처럼 모든 방식 property 에 빈 wrapper 가 붙어 있다.
        self.wrappers = dict((n, ScalarFieldWrapper()) for n in self.METHOD_PROPS)

    def _check_method(self, name):
        if name not in self.METHOD_PROPS:
            raise RuntimeError('unknown thermal coupling property "%s"' % name)

    # -- 방식별 값 ---------------------------------------------------------
    def GetScalarFieldWrapperPropertyValue(self, name):
        self._check_method(name)
        return self.wrappers[name]

    def SetScalarFieldWrapperPropertyValue(self, name, wrapper):
        self._check_method(name)
        if not isinstance(wrapper, ScalarFieldWrapper):
            raise RuntimeError("expected a ScalarFieldWrapper, got %r" % (wrapper,))
        self.wrappers[name] = wrapper
        expression = wrapper.Expression
        unit_name = getattr(getattr(expression, "Units", None), "Name", None) or "default"
        self.values[name] = ("wrapper",
                             getattr(expression, "RightHandSide", None),
                             unit_name)

    def SetTablePropertyWithoutValue(self, name, wrapper=None):
        self._check_method(name)
        if wrapper is not None:
            raise RuntimeError("expected a null wrapper")
        self.values.pop(name, None)
        self.clear_calls += 1
        if name not in self.cleared:
            self.cleared.append(name)

    # -- 그 밖의 속성 ------------------------------------------------------
    def SetTextPropertyValue(self, name, values):
        # 녹화 저널에서 확인: 문자열 배열을 받는다.
        if not isinstance(values, (list, tuple)):
            raise RuntimeError("expected a string array, got %r" % (values,))
        self.text_values[name] = list(values)

    def SetIntegerPropertyValue(self, name, value):
        raise RuntimeError('property "%s" is not an integer property' % name)

    def SetRealPropertyValue(self, name, value):
        raise RuntimeError('property "%s" is not a real property' % name)

    def SetNamedPropertyValue(self, name, value):
        raise RuntimeError('property "%s" is not a named property' % name)

    def SetStringPropertyValue(self, name, value):
        raise RuntimeError('property "%s" is not a string property' % name)

    def SetBaseScalarWithDataPropertyValue(self, name, expression, unit):
        raise RuntimeError('property "%s" needs a ScalarFieldWrapper' % name)

    def GetPropertyNames(self):
        return list(self.METHOD_PROPS) + ["description"]


class RadiationPropertyTable(object):
    """
    Enclosure Radiation 의 PropertyTable 목 - 녹화 저널에서 확인한 것:
        propertyTable.SetIntegerPropertyValue("Calculation Method", 1)
        propertyTable.SetIntegerPropertyValue("Element Subdivision", 7)
        propertyTable.SetBooleanPropertyValue("Include Radiative Environment", False)
        propertyTable.SetTextPropertyValue("description", [])
    선택지 수(범위)는 모른다 - 넉넉히 둔다. 없는 이름이면 NX 처럼 예외.
    """

    BOOLEANS = ("Include Radiative Environment",)
    INTEGERS = ("Calculation Method", "Element Subdivision")

    def __init__(self):
        self.values = {}
        self.cleared = []
        self.text_values = {}

    def SetBooleanPropertyValue(self, name, value):
        if name not in self.BOOLEANS or not isinstance(value, bool):
            raise RuntimeError('property "%s" is not a boolean property' % name)
        self.values[name] = value

    def SetIntegerPropertyValue(self, name, value):
        if name not in self.INTEGERS or isinstance(value, bool) or \
                not isinstance(value, int):
            raise RuntimeError('property "%s" is not an integer property' % name)
        self.values[name] = value

    def SetTextPropertyValue(self, name, values):
        if not isinstance(values, (list, tuple)):
            raise RuntimeError("expected a string array, got %r" % (values,))
        self.text_values[name] = list(values)

    def GetPropertyNames(self):
        return list(self.BOOLEANS) + list(self.INTEGERS) + ["description"]


class SetManager(object):
    #: True 면 SetTargetSetGroup 으로 group 객체를 그대로 받는다 (연관 선택).
    accepts_group_filter = True

    def __init__(self):
        self.sets = {}
        self.group_sets = {}

    def SetTargetSetGroup(self, index, filter_type, group):
        """NX 2027 확인 시그니처: (index, CaeSetGroupFilterType, CaeGroup)."""
        if not self.accepts_group_filter:
            raise RuntimeError("this BC does not accept group selection")
        if not isinstance(group, CaeGroup):
            raise RuntimeError("expected a single CaeGroup, got %r" % (group,))
        self.group_sets[index] = (filter_type, group)
        self.sets[index] = (filter_type, group.GetEntities())

    def SetTargetSetMembers(self, index, filter_type, objects):
        self.sets[index] = (filter_type, list(objects))

    def GetTargetSetMembers(self, index):
        if index not in self.sets:
            raise RuntimeError("no such set: %d" % index)
        return self.sets[index][1]


class SimBCBuilder(object):
    def __init__(self, simulation, descriptor, name, category, type_id=None):
        self.type_id = type_id
        self.simulation = simulation
        self.descriptor = descriptor
        self.BcTypeName = descriptor
        self.name = name
        self.category = category
        self.PropertyTable = RadiationPropertyTable() \
            if descriptor == "Enclosure Radiation" else PropertyTable()
        self.TargetSetManager = SetManager()
        self.BcName = None
        self.DestinationFolder = None
        self.destroyed = False

    def CommitAddBc(self):
        bc = SimSimulationObject(self.BcName or self.name, self.descriptor)
        bc.destination_folder = self.DestinationFolder
        bc.property_values = dict(self.PropertyTable.values)
        bc.cleared_properties = list(self.PropertyTable.cleared)
        bc.text_values = dict(self.PropertyTable.text_values)
        bc.target_sets = dict(self.TargetSetManager.sets)
        bc.group_sets = dict(self.TargetSetManager.group_sets)
        bc.type_id = self.type_id
        bc.solution = self.simulation.ActiveSolution
        self.simulation.committed.append(bc)
        return bc

    def Destroy(self):
        self.destroyed = True


# --------------------------------------------------------------- simulation
class SimSolution(TaggedObject):
    def __init__(self, name):
        TaggedObject.__init__(self, name)
        self.Solver = "NX SPACE SYSTEMS THERMAL"
        self.SolutionType = "Space Systems Thermal"
        self.added_bcs = []

    def AddBc(self, bc):
        # 실제 NX 는 CommitAddBc 로 이미 들어간 BC 에 대해 중복 오류를 낸다.
        if bc in self.added_bcs:
            raise RuntimeError("boundary condition already in solution")
        self.added_bcs.append(bc)


class SimLbcFolder(TaggedObject):
    """
    Simulation Navigator 폴더. 녹화 저널 (3.18):
        simLbcFolder1 = simSimulation1.LbcFolders.CreateFolder(
            "New Root Folder", NXOpen.CAE.SimLbcFolder.Type.SimulationObject, null)
        simLbcFolder1.SetName("Radiation")
    """
    Null = None

    class Type(object):
        Load = "Load"
        Constraint = "Constraint"
        SimulationObject = "SimulationObject"

    def __init__(self, name, folder_type=None, parent=None):
        TaggedObject.__init__(self, name)
        self.folder_type = folder_type
        self.parent = parent

    def SetName(self, name):
        self.Name = name


class SimLbcFolderCollection(object):
    """simSimulation.LbcFolders - 돌면 폴더들."""

    def __init__(self):
        self._folders = []

    def __iter__(self):
        return iter(list(self._folders))

    def __len__(self):
        return len(self._folders)

    def __getitem__(self, index):
        return self._folders[index]

    def CreateFolder(self, name, folder_type, parent):
        if folder_type not in (SimLbcFolder.Type.Load, SimLbcFolder.Type.Constraint,
                               SimLbcFolder.Type.SimulationObject):
            raise TypeError("folder type must be SimLbcFolder.Type")
        folder = SimLbcFolder(name, folder_type, parent)
        self._folders.append(folder)
        return folder


class SimSimulation(object):
    #: 인식하는 BC type descriptor 목록 (둘 다 녹화 저널에서 확인된 이름)
    KNOWN_DESCRIPTORS = ("Contact Thermal Coupling", "Enclosure Radiation")

    #: 그 descriptor 에 맞는 BC type id
    KNOWN_TYPE_ID = 35

    def __init__(self, solutions):
        self.Solutions = list(solutions)
        self.ActiveSolution = self.Solutions[0] if self.Solutions else None
        self.committed = []
        self.builders = []
        self.LbcFolders = SimLbcFolderCollection()

    # NX 2027 확인 시그니처: (descriptor, name, bc_type_id)
    def CreateBcBuilderForSimulationObjectDescriptor(self, descriptor, name, type_id):
        if descriptor not in self.KNOWN_DESCRIPTORS:
            raise RuntimeError("unknown simulation object descriptor: %s" % descriptor)
        if descriptor == "Contact Thermal Coupling" and type_id != self.KNOWN_TYPE_ID:
            raise RuntimeError("wrong bc type id %r for %s" % (type_id, descriptor))
        builder = SimBCBuilder(self, descriptor, name, "simobject", type_id)
        self.builders.append(builder)
        return builder

    def CreateBcBuilderForLoadDescriptor(self, descriptor, name, type_id):
        raise RuntimeError("not a load descriptor: %s" % descriptor)

    def CreateBcBuilderForConstraintDescriptor(self, descriptor, name, type_id):
        raise RuntimeError("not a constraint descriptor: %s" % descriptor)

    def CreateBcBuilderForBc(self, bc):
        return SimBCBuilder(self, bc.Descriptor, bc.Name, "simobject")


class SimPart(TaggedObject):
    def __init__(self, full_path, groups, solutions, units):
        TaggedObject.__init__(self, "sim")
        self.FullPath = full_path
        self.CaeGroups = list(groups)
        self.Simulation = SimSimulation(solutions)
        self.UnitCollection = UnitCollection(units)
        self.Expressions = ExpressionCollection()
        self.FieldManager = FieldManager()


# --------------------------------------------------------------- 메시 목
class FENode(TaggedObject):
    """절점 목. coordinates 를 주면 좌표를 읽을 수 있는 NX 를 흉내낸다."""

    def __init__(self, x=None, y=None, z=None):
        TaggedObject.__init__(self)
        if x is not None:
            from . import Point3d
            self.Coordinates = Point3d(x, y, z)


class MeshCollector(TaggedObject):
    pass


class Element(TaggedObject):
    def __init__(self, label, nodes, mesh=None, element_type="CTETRA"):
        TaggedObject.__init__(self)
        self.Label = label
        self.ElementType = element_type
        self._nodes = list(nodes)
        if mesh is not None:
            self.Mesh = mesh

    def GetNodes(self):
        return list(self._nodes)


class FEModel(object):
    """FE 모델 목. elements 를 주면 훑을 수 있다."""

    def __init__(self, elements=None):
        self.Elements = list(elements or [])


class CaeGroupCollection(list):
    def __init__(self, groups=None):
        list.__init__(self, groups or [])

    def CreateGroup(self, name, entities):
        group = CaeGroup(name, entities)
        self.append(group)
        return group


class _Selection(object):
    def __init__(self):
        self.objects = []

    def Add(self, objects):
        self.objects.extend(objects)
        return True


class CaeGroupBuilder(object):
    """녹화 저널 구조 그대로의 그룹 빌더 목."""

    def __init__(self, collection, existing=None):
        self._collection = collection
        self.Label = None
        self.Name = None
        self.Selection = _Selection()
        self.destroyed = False

    def Commit(self):
        group = CaeGroup(self.Name, self.Selection.objects)
        group.Label = self.Label
        self._collection.append(group)
        return group

    def Destroy(self):
        self.destroyed = True


class CaeGroups(list):
    def CreateGroupBuilder(self, existing=None):
        return CaeGroupBuilder(self, existing)


class FEModelOccurrence(TaggedObject):
    """요소를 Find("Element[n]") 로 돌려주는 occurrence 목."""

    def __init__(self, elements):
        TaggedObject.__init__(self)
        self._elements = list(elements)

    def Find(self, journal_name):
        if not journal_name.startswith("Element["):
            raise RuntimeError("no such object: %s" % journal_name)
        label = int(journal_name[len("Element["):-1])
        if 1 <= label <= len(self._elements):
            return self._elements[label - 1]
        raise RuntimeError("no element %d" % label)
