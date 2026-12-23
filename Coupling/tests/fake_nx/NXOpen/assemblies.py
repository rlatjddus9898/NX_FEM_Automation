# -*- coding: utf-8 -*-
"""오프라인 테스트용 NXOpen.Assemblies 목(mock)."""

from . import TaggedObject


class Component(TaggedObject):
    """
    어셈블리 부품 하나.

    position: (원점, 회전행렬). 회전행렬의 Z열이 부품 좌표계의 Z축이다.
    box: 절대좌표 경계상자 (xmin,ymin,zmin,xmax,ymax,zmax). None 이면 못 구하는 상황.
    """

    def __init__(self, name, position=None, box=None, children=None,
                 attributes=None, prototype=None):
        TaggedObject.__init__(self, name)
        self.DisplayName = name
        self._position = position
        self._box = box
        self._children = list(children or [])
        self._attributes = list(attributes or [])
        self.Prototype = prototype

    def FindOccurrence(self, body):
        return body

    def GetChildren(self):
        return list(self._children)

    def GetPosition(self):
        if self._position is None:
            raise RuntimeError("position not available")
        return self._position

    def GetBoundingBox(self):
        if self._box is None:
            raise RuntimeError("bounding box not available")
        return tuple(self._box)

    def GetUserAttributes(self):
        return list(self._attributes)


class ComponentAssembly(object):
    def __init__(self, root, constraints=None):
        self.RootComponent = root
        self.CreateConstraintGroupBuilder = lambda: None
        if constraints is not None:
            from . import Positioning
            # 실제 NX 는 Positioner 아래에 둔다
            self.Positioner = Positioning(constraints)
