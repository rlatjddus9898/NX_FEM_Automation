# -*- coding: utf-8 -*-
"""오프라인 테스트용 NXOpen.Fields 목(mock)."""

from . import TaggedObject


class ScalarFieldWrapper(TaggedObject):
    """NX 의 ScalarFieldWrapper 목. 식(expression) 하나를 감싼다."""

    def __init__(self, expression=None):
        TaggedObject.__init__(self)
        self.Expression = expression

    def SetExpression(self, expression):
        self.Expression = expression

    def __repr__(self):
        return "<ScalarFieldWrapper %r>" % (self.Expression,)


class FieldManager(object):
    #: False 면 이 릴리스에 CreateScalarFieldWrapper 가 없는 것처럼 굴린다.
    supports_create = True

    def __init__(self):
        self.created = []

    def CreateScalarFieldWrapper(self, expression):
        if not self.supports_create:
            raise RuntimeError("CreateScalarFieldWrapper not available")
        wrapper = ScalarFieldWrapper(expression)
        self.created.append(wrapper)
        return wrapper
