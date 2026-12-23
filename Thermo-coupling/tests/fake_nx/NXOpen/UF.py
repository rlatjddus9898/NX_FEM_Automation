# -*- coding: utf-8 -*-
"""오프라인 테스트용 NXOpen.UF 목(mock).

BOXES 에 {body tag: (xmin,ymin,zmin,xmax,ymax,zmax)} 를 넣어 두면
UF_MODL_ask_bounding_box 가 그 값을 돌려준다.
"""

#: 바디 태그 -> 경계상자
BOXES = {}


#: 면 태그 -> 면 정보. 비워 두면 AskFaceData 가 실패한다.
FACE_DATA = {}

#: False 면 이 NX 에 AskFaceData 가 없는 것처럼 굴린다.
HAS_FACE_DATA = True


#: 바디 태그 -> 점(top 좌표)이 그 바디 안인지 답하는 함수.
SOLIDS = {}

#: 바디 태그 -> 부품 원점. CONTAIN_LOCAL 이면 점을 부품 좌표로 받는다.
ORIGINS = {}

#: False 면 이 NX 에 AskPointContainment 가 없는 것처럼 굴린다.
HAS_CONTAINMENT = False

#: True 면 AskPointContainment 가 점을 **부품 좌표**로 받는 NX 를 흉내낸다.
CONTAIN_LOCAL = False

#: True 면 TraceARay (광선 추적) 가 있는 NX 를 흉내낸다.
HAS_TRACE = False


class _Modl(object):
    def __getattr__(self, name):
        if name == "AskFaceData" and not HAS_FACE_DATA:
            raise AttributeError(name)
        if name == "AskPointContainment" and HAS_CONTAINMENT:
            return self._contains
        if name == "TraceARay" and HAS_TRACE:
            return self._trace
        raise AttributeError(name)

    def _trace(self, num_bodies, bodies, origin, direction, transform,
               num_desired):
        """(만난 수, 만난 점들) - 광선을 따라 걸으며 안팎이 바뀐 횟수를 센다."""
        if not isinstance(num_bodies, int) or len(transform) != 16:
            raise TypeError("TraceARay(num_bodies, bodies, origin, direction,"
                            " transform, num_desired)")
        inside = SOLIDS[bodies[0]]
        state, count, t = inside(list(origin)), 0, 0.05
        while t < 150.0:
            now = inside([origin[k] + t * direction[k] for k in range(3)])
            if now != state:
                count, state = count + 1, now
            t += 0.05
        return count, [object() for _ in range(count)]

    def _contains(self, point, tag):
        """1 안, 2 밖 (UF_MODL_ask_point_containment)."""
        if tag not in SOLIDS:
            raise RuntimeError("no solid for tag %s" % tag)
        point = [float(value) for value in point]
        if CONTAIN_LOCAL:
            origin = ORIGINS.get(tag, (0.0, 0.0, 0.0))
            point = [point[k] + origin[k] for k in range(3)]
        return 1 if SOLIDS[tag](point) else 2

    def AskFaceData(self, tag):
        if not HAS_FACE_DATA:
            raise RuntimeError("AskFaceData not available")
        if tag not in FACE_DATA:
            raise RuntimeError("no face data for tag %s" % tag)
        return FACE_DATA[tag]

    def AskBoundingBox(self, tag):
        if tag not in BOXES:
            raise RuntimeError("no bounding box for tag %s" % tag)
        return BOXES[tag]


#: 모서리 태그 -> (중심 (x, y, z), 반지름). UF_EVAL_ask_arc 가 돌려준다.
ARCS = {}

#: 원이 아니라고 답할 모서리 태그 (닫힌 타원 · 스플라인).
#: ARCS 에도 여기에도 없는 모서리는 읽기에 실패한다 (길이로 반지름을 어림).
NOT_ARCS = set()

#: False 면 이 NX 에 UF Eval 이 없는 것처럼 굴린다.
HAS_EVAL = True


#: 모서리 태그 -> (X축, Y축). 있으면 원의 평면을 알려 준다 (UF_EVAL_arc_t).
ARC_AXES = {}


#: 모서리 태그 -> ((t0, t1), 함수 t -> (x, y, z)). UF_EVAL_ask_limits · evaluate.
#: 여기에 없는 모서리는 AskLimits 가 실패한다 (그러면 AskArc · 꼭짓점으로).
CURVES = {}


class _Arc(object):
    def __init__(self, center, radius, axes=None):
        self.Center = list(center)
        self.Radius = float(radius)
        if axes:
            self.XAxis, self.YAxis = list(axes[0]), list(axes[1])


class _Eval(object):
    def Initialize2(self, tag):
        return ("evaluator", tag)

    def IsArc(self, evaluator):
        if evaluator[1] in ARCS:
            return True
        if evaluator[1] in NOT_ARCS:
            return False
        raise RuntimeError("cannot evaluate edge %s" % (evaluator[1],))

    def AskArc(self, evaluator):
        center, radius = ARCS[evaluator[1]]
        return _Arc(center, radius, ARC_AXES.get(evaluator[1]))

    def AskLimits(self, evaluator):
        if evaluator[1] not in CURVES:
            raise RuntimeError("no limits for edge %s" % (evaluator[1],))
        return list(CURVES[evaluator[1]][0])

    def Evaluate(self, evaluator, derivatives, parameter):
        """(점, 미분) - NXOpen 처럼 출력 인자를 튜플로 돌려준다."""
        _, curve = CURVES[evaluator[1]]
        return list(curve(parameter)), []

    def Free(self, evaluator):
        return None


#: False 면 이 NX 에 UF Facet 이 없는 것처럼 굴린다.
HAS_FACET = True

#: True 면 FacetSolid 가 부품 좌표로 삼각형을 준다 (ORIGINS 만큼 옮겨진 것처럼).
FACET_LOCAL = False

#: body tag -> [([꼭짓점 셋], 바깥 법선)] - 상자가 아닌 바디 (링 · 원뿔) 의 삼각형. 없으면 BOXES 상자.
FACETS = {}


class _FacetParameters(object):
    def __init__(self):
        self.max_facet_edges = 4
        self.specify_surface_tolerance = False
        self.surface_dist_tolerance = 0.0
        self.surface_angular_tolerance = 0.0
        self.specify_curve_tolerance = False
        self.curve_dist_tolerance = 0.0
        self.curve_angular_tolerance = 0.0


class _Facet(object):
    """UF_FACET 목: BOXES 의 상자를 바깥을 보는 삼각형 12 개로."""

    #: 면마다 (법선 축, 바깥 방향, u 축, v 축) - u x v = 바깥 법선
    SIDES = ((0, 1, 1, 2), (0, -1, 2, 1), (1, 1, 2, 0), (1, -1, 0, 2),
             (2, 1, 0, 1), (2, -1, 1, 0))

    def __init__(self):
        self.models = {}

    def AskDefaultParameters(self):
        return _FacetParameters()

    def FacetSolid(self, tag, parameters):
        if tag in FACETS:
            model = len(self.models) + 1
            self.models[model] = [([list(point) for point in points], list(normal))
                                  for points, normal in FACETS[tag]]
            return model
        if tag not in BOXES:
            raise RuntimeError("cannot facet %s" % tag)
        box = BOXES[tag]
        shift = ORIGINS.get(tag, (0.0, 0.0, 0.0)) if FACET_LOCAL else (0.0, 0.0, 0.0)
        low = [box[k] - shift[k] for k in range(3)]
        high = [box[k + 3] - shift[k] for k in range(3)]
        facets = []
        for axis, sign, u, v in self.SIDES:
            def corner(a, b):
                point = [0.0, 0.0, 0.0]
                point[axis] = high[axis] if sign > 0 else low[axis]
                point[u] = high[u] if a else low[u]
                point[v] = high[v] if b else low[v]
                return point
            normal = [0.0, 0.0, 0.0]
            normal[axis] = float(sign)
            quad = [corner(0, 0), corner(1, 0), corner(1, 1), corner(0, 1)]
            facets.append(([quad[0], quad[1], quad[2]], normal))
            facets.append(([quad[0], quad[2], quad[3]], normal))
        model = len(self.models) + 1
        self.models[model] = facets
        return model

    def CycleFacets(self, model, facet_id):
        following = facet_id + 1
        return following if following < len(self.models[model]) else -1

    def AskVerticesOfFacet(self, model, facet_id):
        return 3, [list(point) for point in self.models[model][facet_id][0]]

    def AskNormalsOfFacet(self, model, facet_id):
        return 3, [list(self.models[model][facet_id][1])] * 3

    def DeleteModel(self, model):
        self.models.pop(model, None)


class UFSession(object):
    _instance = None

    def __init__(self):
        self.Modl = _Modl()
        self._facet = _Facet()

    @property
    def Facet(self):
        if not HAS_FACET:
            raise AttributeError("Facet")
        return self._facet

    @property
    def Eval(self):
        if not HAS_EVAL:
            raise AttributeError("Eval")
        return _Eval()

    @staticmethod
    def GetUFSession():
        if UFSession._instance is None:
            UFSession._instance = UFSession()
        return UFSession._instance
