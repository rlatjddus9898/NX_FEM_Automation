# -*- coding: utf-8 -*-
"""
볼트 조인트 탐침 저널의 오프라인 테스트.

실행:  python3 Coupling/tests/nx_bolt_tests.py
"""
from __future__ import print_function

import csv
import importlib.util
import io
import json
import math
import os

import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.path.dirname(ROOT)
sys.path.insert(0, os.path.join(HERE, "fake_nx"))

import NXOpen                          # noqa: E402
import NXOpen.Assemblies as Assemblies  # noqa: E402
import NXOpen.UF as UF                 # noqa: E402

# (3.15) 저널은 기본으로 창에 요약만 - 시험은 예전처럼 창에 다 (로그 줄을 견준다)
os.environ.setdefault("NX_THERMAL_INFORMATION", "full")

FAILURES = []


def check(condition, message):
    if condition:
        print("    ok   - %s" % message)
    else:
        print("    FAIL - %s" % message)
        FAILURES.append(message)


def load_journal():
    path = os.path.join(REPO, "journal", "nx_boltscan.py")
    spec = importlib.util.spec_from_file_location(
        "bolt_%d" % len(sys.modules), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rect_face(z, x=(-50.0, 50.0), y=(-50.0, 50.0)):
    """z 평면 위의 사각형 면. 꼭짓점 네 개."""
    corners = [NXOpen.Vertex(x[0], y[0], z), NXOpen.Vertex(x[1], y[0], z),
               NXOpen.Vertex(x[1], y[1], z), NXOpen.Vertex(x[0], y[1], z)]
    edges = [NXOpen.Edge([corners[i], corners[(i + 1) % 4]]) for i in range(4)]
    return NXOpen.Face(edges, face_type=1)


def solid(name, z_low, z_high, x=(-50.0, 50.0), y=(-50.0, 50.0)):
    """위아래 평면을 가진 바디. 경계상자와 면이 모두 나온다."""
    faces = [rect_face(z_low, x, y), rect_face(z_high, x, y)]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (x[0], y[0], z_low, x[1], y[1], z_high)
    # drill() 이 볼트 자리에 구멍을 뚫을 때 쓴다: 평면 범위와 재료 구간
    body._extent = (x[0], x[1], y[0], y[1])
    body._slabs = [(z_low, z_high)]
    body._holes = []
    UF.SOLIDS[body.Tag] = lambda point, body=body: solid_contains(body, point)
    return body


def solid_contains(body, point):
    """점이 판(구멍은 빼고) 안인가 - 점 포함 검사를 흉내낸다."""
    x0, x1, y0, y1 = body._extent
    if not (x0 <= point[0] <= x1 and y0 <= point[1] <= y1):
        return False
    if not any(low <= point[2] <= high for low, high in body._slabs):
        return False
    return all(math.hypot(point[0] - x, point[1] - y) >= radius
               for x, y, radius in body._holes)


#: 구멍 벽을 만들 반지름. M3 관통 구멍(지름 3.4) 정도.
HOLE_RADIUS = 1.7

#: 원 모서리의 길이(GetLength)를 주는 NX 인가. False 면 못 주는 NX 를 흉내낸다.
CIRCLE_LENGTHS = [True]

#: 원 모서리의 중심(UF_EVAL_ask_arc)을 주는 NX 인가. 기본은 못 주는 NX.
CIRCLE_CENTERS = [False]

#: 닫힌 원 모서리가 같은 점을 꼭짓점 두 개로 주는 NX 인가 (실제 NX 가 그랬다).
CIRCLE_TWICE = [False]


def hole_face(x, y, z_low, z_high, radius=HOLE_RADIUS, stray=None,
              ellipse=None):
    """
    구멍의 옆면(원통). NX 처럼 원 모서리마다 꼭짓점이 하나씩 있다.
    두 꼭짓점은 볼트 축에서 구멍 반지름만큼 떨어져 있고, 높이가 곧 그
    부품이 축 위에서 차지하는 구간이다.

    stray 를 주면 축에서 그만큼 먼 꼭짓점을 하나 더 단다. 구멍이 슬롯이나
    다른 형상과 만나 구멍 면의 경계가 멀리까지 뻗은 경우다.

    ellipse 를 주면 둘레가 그 반지름의 원만 한 **닫힌 타원** 모서리를 하나
    더 단다. UF 는 원이 아니라고 답한다 (구멍이 곡면과 만난 경계).
    """
    top = NXOpen.Vertex(x + radius, y, z_high)
    bottom = NXOpen.Vertex(x + radius, y, z_low)
    circle = (2.0 * math.pi * radius         # 원 모서리의 길이 = 둘레
              if CIRCLE_LENGTHS[0] else None)
    twice = 2 if CIRCLE_TWICE[0] else 1
    edges = [NXOpen.Edge([top] * twice, length=circle),
             NXOpen.Edge([bottom] * twice, length=circle)]
    if CIRCLE_CENTERS[0]:
        UF.ARCS[edges[0].Tag] = ((x, y, z_high), radius)
        UF.ARCS[edges[1].Tag] = ((x, y, z_low), radius)
    if stray:
        edges.append(NXOpen.Edge([NXOpen.Vertex(x + stray, y, z_high)]))
    if ellipse:
        oval = NXOpen.Edge([NXOpen.Vertex(x + radius, y, z_high)] * twice,
                           length=2.0 * math.pi * ellipse)
        UF.NOT_ARCS.add(oval.Tag)
        edges.append(oval)
    return NXOpen.Face(edges, face_type=2)


def drill(components):
    """
    볼트가 지나는 판마다 그 자리에 구멍을 뚫는다.

    실제 설계 모델에는 볼트 자리마다 구멍이 있다. 테스트 모델도 그래야
    구멍 방식 판정을 시험할 수 있다. 판 바깥이거나 볼트 길이 밖이면 뚫지
    않는다. body._no_holes 가 있으면 뚫지 않는다 (구멍 없는 부품을 흉내).
    """
    bodies = []
    stack = list(components)
    while stack:
        component = stack.pop()
        stack.extend(getattr(component, "_children", []) or [])
        prototype = getattr(component, "Prototype", None)
        for body in (getattr(prototype, "Bodies", None) or []):
            bodies.append(body)

    bolts = [body for body in bodies if getattr(body, "_is_bolt", False)]
    slabs = [body for body in bodies if getattr(body, "_slabs", None)
             and not getattr(body, "_is_bolt", False)
             and not getattr(body, "_no_holes", False)]
    for screw in bolts:
        x0, x1, y0, y1 = screw._extent
        bx, by = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        bz0, bz1 = screw._slabs[0]
        for body in slabs:
            sx0, sx1, sy0, sy1 = body._extent
            if not (sx0 < bx < sx1 and sy0 < by < sy1):
                continue
            for z_low, z_high in body._slabs:
                if z_high < bz0 or z_low > bz1:
                    continue
                if not hasattr(body, "_holes"):
                    body._holes = []
                body._holes.append((bx, by, getattr(body, "_hole_radius",
                                                    HOLE_RADIUS)))
                face = hole_face(bx, by, z_low, z_high,
                                 radius=getattr(body, "_hole_radius",
                                                HOLE_RADIUS),
                                 stray=getattr(body, "_hole_stray", None),
                                 ellipse=getattr(body, "_hole_ellipse", None))
                body._faces.append(face)
                body._edges.extend(face.GetEdges())


def component_with(name, body, z_center):
    return Assemblies.Component(
        name,
        position=(NXOpen.Point3d(0.0, 0.0, z_center), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def plate(name, z_low, z_high, x=(-50.0, 50.0), y=(-50.0, 50.0)):
    """평판 하나. 맞닿는 면을 가진 실제 형상."""
    return component_with(name, solid(name, z_low, z_high, x, y),
                          (z_low + z_high) / 2)


def bolt(name, x, y, z_low=-2.0, z_high=12.0, attributes=None):
    """+Z 방향으로 선 볼트 하나. 면은 없어도 되지만 경계상자는 필요하다."""
    body = solid(name, z_low, z_high, (x - 2.0, x + 2.0), (y - 2.0, y + 2.0))
    body._is_bolt = True
    component = Assemblies.Component(
        name,
        position=(NXOpen.Point3d(x, y, z_low), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]),
        attributes=attributes)
    return component


def sideways_bolt(name, x, y, z_low=-2.0, z_high=12.0):
    """
    축방향이 **로컬 X** 인 볼트. 부품 파일의 축 관례가 다른 경우다.

    형상은 다른 볼트와 똑같이 +Z 로 길지만, 회전행렬의 Z열은 +X 를 가리킨다.
    Z축을 축방향이라고 믿으면 이 볼트는 옆을 보게 되어 아무 면도 못 만난다.
    """
    body = solid(name, z_low, z_high, (x - 2.0, x + 2.0), (y - 2.0, y + 2.0))
    body._is_bolt = True
    matrix = NXOpen.Matrix3x3(columns=((0.0, 0.0, 1.0),      # 로컬 X = 월드 +Z
                                       (0.0, 1.0, 0.0),
                                       (1.0, 0.0, 0.0)))     # 로컬 Z = 월드 +X
    return Assemblies.Component(
        name,
        position=(NXOpen.Point3d(x, y, z_low), matrix),
        prototype=NXOpen.LoadedPart(name, [body]))


def misplaced_bolt(name, x, y, shift, z_low=-2.0, z_high=10.0):
    """
    형상은 (x, y) 에 있는데 자리표(GetPosition)는 shift 만큼 옆을 가리키는 볼트.

    하위 어셈블리 안의 볼트가 상위 기준이 아닌 자리표를 돌려주는 경우를
    흉내 낸다. 자리표만 믿으면 축이 아무 부품도 못 만난다.
    """
    body = solid(name, z_low, z_high, (x - 2.0, x + 2.0), (y - 2.0, y + 2.0))
    body._is_bolt = True
    return Assemblies.Component(
        name,
        position=(NXOpen.Point3d(x + shift, y, z_low), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def ring_shim(name, z_low, z_high, inner=1.7, outer=3.0, x=0.0, y=0.0):
    """
    볼트를 두르는 둥근 심 링.

    면의 테두리가 원뿐이라 꼭짓점이 한쪽에 하나씩만 있다 (원의 이음매).
    그래서 면의 법선을 못 구하고 ("꼭짓점 부족"), 꼭짓점으로 만든 경계상자도
    한쪽으로 치우쳐 볼트 축을 품지 못한다. 실제 Misumi 심이 이렇다.
    """
    top_in, top_out = (NXOpen.Vertex(x + inner, y, z_high),
                       NXOpen.Vertex(x + outer, y, z_high))
    bottom_in, bottom_out = (NXOpen.Vertex(x + inner, y, z_low),
                             NXOpen.Vertex(x + outer, y, z_low))
    top = NXOpen.Face([NXOpen.Edge([top_in]), NXOpen.Edge([top_out])],
                      face_type=1)
    bottom = NXOpen.Face([NXOpen.Edge([bottom_in]), NXOpen.Edge([bottom_out])],
                         face_type=1)
    seams = [NXOpen.Edge([top_in, bottom_in]), NXOpen.Edge([top_out, bottom_out])]
    edges = [edge for face in (top, bottom) for edge in face.GetEdges()] + seams
    body = NXOpen.Body(name, edges=edges, faces=[top, bottom])
    UF.SOLIDS[body.Tag] = lambda point: (
        z_low <= point[2] <= z_high
        and inner <= math.hypot(point[0] - x, point[1] - y) <= outer)
    # UF 경계상자는 주지 않는다 - 실제 NX 처럼 꼭짓점에서 구하게 한다.
    return Assemblies.Component(
        name,
        position=(NXOpen.Point3d(x, y, z_low), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def bodiless(name, x, y, z):
    """로드되지 않은 부품. 자리표는 있지만 형상이 없다."""
    return Assemblies.Component(
        name,
        position=(NXOpen.Point3d(x, y, z), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, []))


def pocketed_plate(name, z_low, z_high, pockets=6):
    """
    포켓이 파인 판. 바닥면이 여러 조각으로 나뉘어 같은 높이의 면이 많다.
    실제 부품은 이렇게 면이 많아서, 면 개수로 신뢰도를 매기면 억울하게 깎인다.
    """
    faces = [rect_face(z_low), rect_face(z_high)]
    # 조각난 면들이 모두 볼트 자리(x=-48) 를 덮게 둔다
    for index in range(pockets):
        faces.append(rect_face(z_high, x=(-50.0, -40.0 + index)))
        faces.append(rect_face(z_low, x=(-50.0, -40.0 + index)))
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, z_low, 50.0, 50.0, z_high)
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    body._slabs = [(z_low, z_high)]
    return component_with(name, body, (z_low + z_high) / 2)


def harness_plate_pair():
    """맞닿은 평판 두 장. 여러 테스트에서 같은 모델을 쓴다."""
    return plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0)


def register_origins(components):
    """부품 좌표로 점을 받는 NX 흉내를 위해 바디마다 부품 원점을 적어 둔다."""
    stack = list(components)
    while stack:
        component = stack.pop()
        stack.extend(getattr(component, "_children", []) or [])
        position = getattr(component, "_position", None)
        prototype = getattr(component, "Prototype", None)
        if position is None or prototype is None:
            continue
        origin = (position[0].X, position[0].Y, position[0].Z)
        for body in (getattr(prototype, "Bodies", None) or []):
            UF.ORIGINS[body.Tag] = origin


def make_session(workdir, components, constraints=None):
    # Tag 를 되돌리면 이미 만들어 둔 부품과 ROOT 의 Tag 가 겹친다.
    # 실제 NX 에서 Tag 는 유일하므로 여기서도 이어서 매긴다.
    register_origins(components)
    NXOpen.Session._instance = None
    root = Assemblies.Component("ROOT", children=components)
    part = NXOpen.AssemblyPart(os.path.join(workdir, "assy.prt"), root,
                               constraints=constraints)
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([part])
    return session, part


def run(workdir, components, config=None, holes=True, constraints=None):
    # 실제 설계처럼 볼트 자리에 구멍을 뚫는다. holes=False 면 구멍 없는 모델.
    if holes:
        drill(components)
    # 결과는 저널 옆이 기본이지만, 테스트에서는 임시 폴더로 받는다.
    settings = {"output_dir": workdir}
    settings.update(config or {})
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(settings, ensure_ascii=False))

    session, part = make_session(workdir, components, constraints)
    load_journal().main()
    return session, "\n".join(session.ListingWindow.lines)


def csv_pairs(joints, kind="bolt"):
    """
    joints.csv 에서 (부품A, 부품B) 쌍을 **열 이름으로** 읽는다. kind 의 행만 ("bolt" 볼트
    조인트, "bond" 본딩 조인트, None 이면 전부).
    """
    rows = list(csv.DictReader(io.StringIO(joints.strip())))
    return set(tuple(sorted((row["primary"], row["secondary"]))) for row in rows
               if kind is None or (row.get("kind") or "bolt") == kind)


def read_rows(workdir, name):
    """CSV 를 열 이름 -> 값 사전의 목록으로 읽는다."""
    path = os.path.join(workdir, name)
    if not os.path.isfile(path):
        return None
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def read_csv(workdir, name):
    path = os.path.join(workdir, name)
    if not os.path.isfile(path):
        return None
    return io.open(path, encoding="utf-8-sig").read()


# --------------------------------------------------------------------- 테스트
def test_two_plate_joint(workdir):
    print("\n[1] 판 2장을 볼트 3개로 체결")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", 0.0, 0.0),
        bolt("BOLT_M3X10_2", 10.0, 0.0),
        bolt("BOLT_M3X10_3", 20.0, 0.0),
    ]
    session, log = run(workdir, components)

    check("조인트 1 개, 볼트 3 개 사용" in log, "조인트 1개로 묶임")
    check("Bracket_A" in log and "Panel_Top" in log, "두 부품 이름이 나옴")
    check("M3 x 3" in log, "M3 볼트 3개로 집계됨")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints is not None, "조인트 CSV 가 저장됨")
    if joints:
        check("M3x3" in joints, "class 열이 M3x3 (엑셀에 그대로 쓸 수 있는 형태)")
        check(joints.count("\n") == 2, "머리글 + 조인트 1행")
        check("0.00,0.00,-2.00" in joints, "볼트 좌표가 기록됨")


def test_three_plate_stack(workdir):
    print("\n[2] 판 3장을 한 볼트로 관통하면 조인트 2개")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        plate("Frame_Main", 8.0, 14.0),
        bolt("BOLT_M4X20_1", 0.0, 0.0, z_low=-2.0, z_high=18.0),
        bolt("BOLT_M4X20_2", 10.0, 0.0, z_low=-2.0, z_high=18.0),
    ]
    session, log = run(workdir, components)

    check("조인트 2 개" in log, "접촉면 2개로 나뉨")
    check("Bracket_A" in log and "Frame_Main" in log, "세 부품이 모두 등장")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        pairs = csv_pairs(joints)
        check(("Bracket_A", "Panel_Top") in pairs, "A-B 접촉면이 잡힘")
        check(("Frame_Main", "Panel_Top") in pairs, "B-C 접촉면이 잡힘")
        check(("Bracket_A", "Frame_Main") not in pairs,
              "떨어져 있는 A-C 는 조인트로 만들지 않음")


def test_gap_rejects_non_contact(workdir):
    print("\n[3] 떨어져 있는 부품은 조인트로 만들지 않음")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),       # Bracket 에 맞닿음
        plate("Far_Plate", 40.0, 45.0),     # 37mm 떨어져 있음
        bolt("BOLT_M3X60", 0.0, 0.0, z_low=-2.0, z_high=50.0),
    ]
    session, log = run(workdir, components)

    check("조인트 1 개" in log, "맞닿은 한 쌍만 조인트 (실제 목록 참고)")
    check("Bracket_A" in log and "Panel_Top" in log, "맞닿은 쌍은 남음")
    check("면이 떨어져 있음" in log, "떨어진 쌍을 걸렀다고 보고함")
    check("이웃  : 축 위에서 이웃인데 조인트 안 된 쌍 1 - Far_Plate<->Panel_Top 틈"
          in log, "[요약] 에 이웃인데 조인트 안 된 쌍과 이유")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        # 근거 칸에는 볼트가 지나간 Far_Plate 가 적혀도 된다. 쌍에만 없으면 된다.
        check(not any("Far_Plate" in pair for pair in csv_pairs(joints)),
              "떨어진 부품은 조인트에 없음")
        check("max_gap_mm" in joints.splitlines()[0], "CSV 에 틈 열이 있음")
        check(",0.00," in joints, "맞닿은 쌍의 틈은 0")


def test_gap_tolerance_configurable(workdir):
    print("\n[4] 틈 허용치를 키우면 그만큼 붙은 것으로 봄")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Spaced_Panel", 3.5, 8.0),     # 0.5mm 틈
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"max_contact_gap": 0.1})
    check("면이 떨어져 있음 1" in log, "허용치 0.1mm 면 0.5mm 틈을 거름")

    session, log = run(workdir, components, config={"max_contact_gap": 1.0})
    check("조인트 1 개" in log, "허용치 1.0mm 면 0.5mm 틈을 통과")


def test_material_check_is_off_by_default(workdir):
    print("\n[5] 재료 검사는 기본으로 꺼져 있음 (판 한가운데를 뚫는 볼트 때문)")
    # 넓은 판: 꼭짓점은 귀퉁이에만 있고 볼트는 한가운데를 지난다.
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Wide_Panel", 3.0, 8.0, x=(-250.0, 250.0), y=(-250.0, 250.0)),
        bolt("BOLT_M3X20", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components)

    check("조인트 1 개" in log,
          "한가운데를 뚫어도 조인트가 만들어짐 (검사가 꺼져 있으므로)")
    check("재료 없음" not in log, "재료 검사를 돌리지 않음")


def test_material_check_when_enabled(workdir):
    print("\n[6] 재료 검사를 켜면 빈 공간을 걸러냄")
    # L자 브래킷: 경계상자는 볼트 축(x=0,y=0)을 품지만,
    # 재료(꼭짓점)는 대각 구석 두 곳에만 있고 축 근처에는 없다.
    # 꼭짓점을 넉넉히 둬야 판정이 적용된다 (표본이 성기면 판단을 보류한다)
    l_body = NXOpen.Body("L_Bracket", edges=[
        NXOpen.Edge([NXOpen.Vertex(-50.0 + i, -50.0 + i, 3.0),
                     NXOpen.Vertex(50.0 - i, 50.0 - i, 8.0)])
        for i in range(8)])
    l_bracket = Assemblies.Component(
        "L_Bracket",
        position=(NXOpen.Point3d(0.0, 0.0, 5.5), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart("L_Bracket", [l_body]))

    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 8.0, 12.0),
        l_bracket,                                # 축은 상자를 지나지만 재료는 멀리
        bolt("BOLT_M3X20", 0.0, 0.0, z_low=-2.0, z_high=14.0),
    ]
    session, log = run(workdir, components, config={"material_check": True})

    check("재료 없음" in log, "켜면 재료가 없는 부품을 걸러냄")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        check(not any("L_Bracket" in pair for pair in csv_pairs(joints)),
              "L 자 브래킷이 조인트에 안 들어감")


def test_gap_spread_reported(workdir):
    print("\n[7] 걸러낸 틈이 얼마나 벌어졌는지 보여줌")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Near_Plate", 4.5, 8.0),      # 1.5mm 틈 - 허용치 바로 바깥
        plate("Far_Plate", 60.0, 65.0),     # 52mm 틈 - 명백히 떨어짐
        bolt("BOLT_M3X80", 0.0, 0.0, z_low=-2.0, z_high=70.0),
    ]
    session, log = run(workdir, components)

    check("틈 분포 (걸러낸" in log, "틈 분포를 보여줌")
    check("가장 가까웠던 것" in log, "가장 가까웠던 값을 알려줌")
    check("max_contact_gap 을 키우세요" in log, "어떻게 고칠지 알려줌")
    check("1.50" in log, "1.5mm 틈이 값으로 찍힘")


def test_slanted_parts_boxes_overlap_but_faces_dont(workdir):
    print("\n[8] 경계상자는 겹쳐도 면이 안 닿으면 조인트가 아님")
    # 두 판의 경계상자는 z 로 겹치지만, 맞닿는 면이 서로 다른 높이에 있다.
    lower = NXOpen.Body("Lower", faces=[
        NXOpen.Body.rect_face(0.0, -50.0, 50.0, -50.0, 50.0),
        NXOpen.Body.rect_face(3.0, -50.0, 50.0, -50.0, 50.0)])
    UF.BOXES[lower.Tag] = (-50.0, -50.0, 0.0, 50.0, 50.0, 30.0)   # 상자는 크게
    upper = NXOpen.Body("Upper", faces=[
        NXOpen.Body.rect_face(20.0, -50.0, 50.0, -50.0, 50.0),
        NXOpen.Body.rect_face(25.0, -50.0, 50.0, -50.0, 50.0)])
    UF.BOXES[upper.Tag] = (-50.0, -50.0, 2.0, 50.0, 50.0, 25.0)   # 상자는 겹침

    components = [
        Assemblies.Component("Lower", position=(
            NXOpen.Point3d(0.0, 0.0, 1.5), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("Lower", [lower])),
        Assemblies.Component("Upper", position=(
            NXOpen.Point3d(0.0, 0.0, 22.5), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("Upper", [upper])),
        bolt("BOLT_M3X40", 0.0, 0.0, z_low=-2.0, z_high=30.0),
    ]
    session, log = run(workdir, components)

    check("면이 떨어져 있음" in log, "면 사이 틈으로 걸러냄")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        check(joints.strip().count("\n") == 0,
              "상자가 겹쳐도 조인트를 만들지 않음 (예전 방식이 틀렸던 지점)")


def test_faces_decide_not_boxes(workdir):
    print("\n[9] 맞닿은 면이 있으면 상자 모양과 무관하게 조인트")
    components = [
        plate("Bracket_A", 0.0, 3.0, x=(-10.0, 10.0), y=(-10.0, 10.0)),
        plate("Panel_Top", 3.0, 8.0, x=(-200.0, 200.0), y=(-200.0, 200.0)),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components)
    check("조인트 1 개" in log, "크기가 많이 달라도 맞닿으면 조인트")
    check("구조 부품 2 (이름 2 종), 볼트 1" in log, "재료 수와 이름 종류를 보고함")
    check("어셈블리  : assy.prt" in log, "어느 어셈블리를 봤는지 [3] 에 적음")
    check("단계별    :" in log, "단계별 깔때기를 보여줌")
    check("조인트에 등장한 구조 부품 2 / 2" in log,
          "조인트에 들어간 부품 수를 셈")
    check("맞닿음 : 1" in log, "맞닿은 면쌍 수를 셈")


def test_coincident_faces_found_regardless_of_tie_order(workdir):
    print("\n[12] 같은 위치의 면은 정렬 순서와 무관하게 짝지어짐")
    # 맞닿는 면은 축 위에서 같은 t 에 있다. 동점 정렬 순서가 어떻든
    # 같은 무리로 묶여서 조인트가 되어야 한다.
    for flip in (False, True):
        components = [
            plate("Panel_Top", 3.0, 8.0) if flip else plate("Bracket_A", 0.0, 3.0),
            plate("Bracket_A", 0.0, 3.0) if flip else plate("Panel_Top", 3.0, 8.0),
            bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        ]
        session, log = run(workdir, components)
        check("조인트 1 개" in log,
              "부품 순서를 %s 해도 조인트 1개" % ("뒤집어도" if flip else "그대로"))
        check("맞닿음 : 1" in log, "맞닿은 면쌍 1개 (순서 무관)")


def test_conductance_from_bolt_size(workdir):
    print("\n[10] 볼트 규격에서 전도도를 계산 (표 + 선형보간)")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", 0.0, 0.0, z_low=-2.0, z_high=7.0),
        bolt("BOLT_M3X10_2", 10.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components)

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints is not None and "per_bolt" in joints.splitlines()[0],
          "CSV 에 볼트당 값 열이 있음")
    if joints:
        # M3 = 0.26 W/K, 볼트 2개 -> 0.52
        check(",0.26,0.52," in joints, "M3 볼트 2개 -> 0.26 x 2 = 0.52 W/K")
    check("0.52 W/K" in log, "목록에 합계 값이 보임")


def test_conductance_interpolated_and_extrapolated(workdir):
    print("\n[11] 표 사이는 보간, 표 밖은 외삽 표시")
    module = load_journal()
    check(abs(module.conductance_for("M2", {})[0] - 0.21) < 1e-9, "M2 = 0.21")
    check(abs(module.conductance_for("M8", {})[0] - 10.97) < 1e-9, "M8 = 10.97")
    check(abs(module.conductance_for("M2.5", {})[0] - 0.235) < 1e-9,
          "M2.5 는 보간으로 0.235")
    check(module.conductance_for("M2.5", {})[1] == "", "보간은 비고 없음")

    value, note = module.conductance_for("M10", {})
    check(value > 10.97, "M10 은 표 밖이라 외삽")
    check(note == "외삽", "외삽했다고 표시함")

    # 인치계도 지름으로 바꿔 계산
    value, _ = module.conductance_for("#4", {})
    check(value is not None and 0.21 < value < 0.30, "#4 는 지름 2.84mm 로 계산")
    check(module.conductance_for("P-12345", {})[0] is None, "모르는 규격은 비움")


def test_same_part_instances_are_separate_joints(workdir):
    print("\n[12] 같은 부품의 인스턴스는 서로 다른 조인트")
    # 같은 이름의 브래킷 두 개가 각각 다른 위치에서 패널에 붙는다.
    # 이름으로 묶으면 하나로 뭉쳐 버린다.
    components = [
        plate("Bracket", 0.0, 3.0, x=(-40.0, -20.0), y=(-10.0, 10.0)),
        plate("Bracket", 0.0, 3.0, x=(20.0, 40.0), y=(-10.0, 10.0)),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", -30.0, 0.0, z_low=-2.0, z_high=7.0),
        bolt("BOLT_M3X10_2", 30.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components)

    check("이름 2 종" in log, "이름은 2종인데 부품은 3개임을 보고함")
    check("조인트 2 개" in log, "인스턴스별로 조인트 2개 (실제 목록 참고)")
    check("Bracket#1" in log and "Bracket#2" in log,
          "겹치는 이름에 순번을 붙여 구분함")


def island_housing(name="Housing"):
    """
    섬(보스) 하나가 튀어나온 하우징. 본체 0~4, 섬 윗면 z=5 ([-3,3]),
    섬 옆에 높이가 같은 Rib 윗면 z=5 (x 5~7). 볼트는 섬 가운데를 지난다.
    본체 윗면(z=4)에는 섬 자리가 안쪽 고리로 뚫려 있다.
    """
    def ring(z, x, y):
        corners = [NXOpen.Vertex(x[0], y[0], z), NXOpen.Vertex(x[1], y[0], z),
                   NXOpen.Vertex(x[1], y[1], z), NXOpen.Vertex(x[0], y[1], z)]
        return [NXOpen.Edge([corners[i], corners[(i + 1) % 4]])
                for i in range(4)]
    faces = [NXOpen.Face(ring(0.0, (-50.0, 50.0), (-50.0, 50.0)), face_type=1),
             NXOpen.Face(ring(4.0, (-50.0, 50.0), (-50.0, 50.0))
                         + ring(4.0, (-3.0, 3.0), (-3.0, 3.0)), face_type=1),
             NXOpen.Face(ring(5.0, (-3.0, 3.0), (-3.0, 3.0)), face_type=1),
             NXOpen.Face(ring(5.0, (5.0, 7.0), (-10.0, 10.0)), face_type=1)]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, 0.0, 50.0, 50.0, 5.0)
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    body._slabs = [(0.0, 5.0)]
    body._holes = []
    UF.SOLIDS[body.Tag] = lambda point, body=body: solid_contains(body, point)
    return component_with(name, body, 2.5)


def test_contact_outline_of_an_island(workdir):
    print("\n[12b-16] 볼트가 섬(보스) 윗면으로 조이면 맞닿은 면 윤곽은 섬만 (옆 Rib 아님)")
    components = [island_housing(),
                  plate("Cover", 5.0, 8.0),
                  bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=12.0)]
    session, log = run(workdir, components, {"sweep": False, "joint_method": "A"})
    rows = read_rows(workdir, "nx_bolt_scan_faces.csv")
    check(rows is not None and len(rows) == 1, "볼트 하나의 윤곽 한 줄")
    if rows:
        row = rows[0]
        check(abs(float(row["contact_mm2"]) - 36.0) < 1.0,
              "포개진 넓이는 섬 6x6=36mm2 (실제 %s)" % row["contact_mm2"])
        areas = sorted(float(row[key]) for key in ("primary_mm2", "secondary_mm2"))
        check(abs(areas[0] - 36.0) < 1.0 and areas[1] > 300.0,
              "섬 윗면 36mm2, 덮개 아랫면은 격자 전체 (실제 %s)" % areas)
        cells = [piece for text in row["rows"].split("/") for piece in
                 text.split(",") if piece]
        check(cells and all(piece == "-30:30" for piece in cells),
              "줄마다 안 구간이 -3~3mm (Rib x 5~7 은 빠짐)")
    check("윤곽  : 맞닿은 면 윤곽 (볼트마다) 양쪽 1, 한쪽 0, 못 읽음 0" in log,
          "[요약] 에 윤곽 줄")


def round_island_housing(name="Housing"):
    """
    둥근 섬(보스, 반지름 4) 이 튀어나온 하우징. 섬 윗면(z=5)은 원 모서리 하나로만
    둘려 꼭짓점이 하나뿐이다 (평면을 못 맞추는 면). 본체 윗면(z=4)은 섬 자리가
    원으로 뚫려 있다. 섬 윗면의 원은 UF_EVAL 로 나눠 찍고 (AskLimits · Evaluate),
    본체 윗면의 원은 AskArc (중심 · 축) 로 찍는다.
    """
    def ring(z, x, y):
        corners = [NXOpen.Vertex(x[0], y[0], z), NXOpen.Vertex(x[1], y[0], z),
                   NXOpen.Vertex(x[1], y[1], z), NXOpen.Vertex(x[0], y[1], z)]
        return [NXOpen.Edge([corners[i], corners[(i + 1) % 4]])
                for i in range(4)]

    def circle(z, radius, how):
        edge = NXOpen.Edge([NXOpen.Vertex(radius, 0.0, z)])
        UF.ARCS[edge.Tag] = ((0.0, 0.0, z), radius)
        if how == "evaluate":
            UF.CURVES[edge.Tag] = ((0.0, 2.0 * math.pi), lambda t, z=z, r=radius:
                                   (r * math.cos(t), r * math.sin(t), z))
        else:
            UF.ARC_AXES[edge.Tag] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        return edge
    faces = [NXOpen.Face(ring(0.0, (-50.0, 50.0), (-50.0, 50.0)), face_type=1),
             NXOpen.Face(ring(4.0, (-50.0, 50.0), (-50.0, 50.0))
                         + [circle(4.0, 4.0, "arc")], face_type=1),
             NXOpen.Face([circle(5.0, 4.0, "evaluate")], face_type=1)]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, 0.0, 50.0, 50.0, 5.0)
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    body._slabs = [(0.0, 5.0)]
    body._holes = []
    UF.SOLIDS[body.Tag] = lambda point, body=body: solid_contains(body, point)
    return component_with(name, body, 2.5)


def test_contact_outline_of_a_round_island(workdir):
    print("\n[12b-18] 둥근 섬 윗면 (원 모서리 하나뿐인 면) 도 윤곽을 읽는다")
    components = [round_island_housing(),
                  plate("Cover", 5.0, 8.0),
                  bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=12.0)]
    session, log = run(workdir, components, {"sweep": False, "joint_method": "A"})
    rows = read_rows(workdir, "nx_bolt_scan_faces.csv")
    check(rows is not None and len(rows) == 1, "볼트 하나의 윤곽 한 줄")
    if rows:
        area = float(rows[0]["contact_mm2"])
        check(44.0 < area < 52.0, "포개진 넓이는 섬 원 (pi x 4^2 = 50) 쯤 (실제 %.1f)" % area)
    check("UF 나눠 찍기" in log, "원을 UF_EVAL 로 나눠 찍었다고 [요약] 에 셈")

    # AskLimits 가 없는 모서리는 AskArc 의 중심 · 축으로 원호를 찍는다
    module = load_journal()
    module.UF_HOLDER["session"] = UF.UFSession.GetUFSession()
    edge = NXOpen.Edge([NXOpen.Vertex(2.0, 0.0, 1.0)])
    UF.ARCS[edge.Tag] = ((0.0, 0.0, 1.0), 2.0)
    UF.ARC_AXES[edge.Tag] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    points, how = module.sample_edge(edge, 8)
    check(how == "원호" and len(points) == 9 and all(
        abs(math.hypot(p[0], p[1]) - 2.0) < 1e-9 for p in points),
          "AskArc 로 원호를 9 점으로 (실제 %s, %d 점)" % (how, len(points)))
    line = NXOpen.Edge([NXOpen.Vertex(0.0, 0.0, 0.0), NXOpen.Vertex(1.0, 0.0, 0.0)])
    check(module.edge_outline(line, {}, 8) == [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)],
          "UF 로 못 읽는 직선은 두 꼭짓점")


def split_island_housing(name="Housing", hole=HOLE_RADIUS):
    """
    볼트 구멍(반지름 hole) 이 뚫린 사각 섬 (6x6, 윗면 z=5). 섬 윗면은 NX 가 흔히
    그러듯 구멍 가운데로 **두 면으로 쪼개져** 있고, 면마다 구멍의 반원 모서리를
    갖는다 (UF_EVAL 로 나눠 찍음). 옆에 높이가 같은 Rib 윗면 (x 5~7).
    """
    def line(a, b, z):
        return NXOpen.Edge([NXOpen.Vertex(a[0], a[1], z),
                            NXOpen.Vertex(b[0], b[1], z)])

    def arc(start, end, z):
        edge = NXOpen.Edge([NXOpen.Vertex(hole * math.cos(start),
                                          hole * math.sin(start), z),
                            NXOpen.Vertex(hole * math.cos(end),
                                          hole * math.sin(end), z)])
        UF.CURVES[edge.Tag] = ((start, end), lambda t, z=z:
                               (hole * math.cos(t), hole * math.sin(t), z))
        return edge

    def outline(points, z):
        return [line(points[i], points[i + 1], z) for i in range(len(points) - 1)]

    z = 5.0
    left = [arc(math.pi / 2, 3 * math.pi / 2, z)] + outline(
        [(0.0, -hole), (0.0, -3.0), (-3.0, -3.0), (-3.0, 3.0), (0.0, 3.0),
         (0.0, hole)], z)
    right = [arc(-math.pi / 2, math.pi / 2, z)] + outline(
        [(0.0, hole), (0.0, 3.0), (3.0, 3.0), (3.0, -3.0), (0.0, -3.0),
         (0.0, -hole)], z)
    square = lambda height, x, y: outline(
        [(x[0], y[0]), (x[1], y[0]), (x[1], y[1]), (x[0], y[1]), (x[0], y[0])],
        height)
    faces = [NXOpen.Face(square(0.0, (-50.0, 50.0), (-50.0, 50.0)), face_type=1),
             NXOpen.Face(square(4.0, (-50.0, 50.0), (-50.0, 50.0))
                         + square(4.0, (-3.0, 3.0), (-3.0, 3.0)), face_type=1),
             NXOpen.Face(left, face_type=1), NXOpen.Face(right, face_type=1),
             NXOpen.Face(square(z, (5.0, 7.0), (-10.0, 10.0)), face_type=1)]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, 0.0, 50.0, 50.0, 5.0)
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    body._slabs = [(0.0, 5.0)]
    body._holes = []
    UF.SOLIDS[body.Tag] = lambda point, body=body: solid_contains(body, point)
    return component_with(name, body, 2.5)


def test_contact_outline_fills_the_bolt_hole(workdir):
    print("\n[12b-19] FEM 은 볼트 구멍을 메웠다 - 윤곽의 구멍 자리도 안으로 (이빨 빠짐 없음)")
    components = [split_island_housing(),
                  plate("Cover", 5.0, 8.0),
                  bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=12.0)]
    session, log = run(workdir, components, {"sweep": False, "joint_method": "A"})
    rows = read_rows(workdir, "nx_bolt_scan_faces.csv")
    if rows:
        cells = [piece for text in rows[0]["rows"].split("/") for piece in
                 text.split(",") if piece]
        check(cells and all(piece == "-30:30" for piece in cells),
              "구멍 둘레가 두 면으로 쪼개져도 줄마다 -3~3mm 한 구간 (구멍 자리 포함)")
        check(abs(float(rows[0]["contact_mm2"]) - 36.0) < 1.0,
              "포개진 넓이 36mm2 = 섬 전체 (실제 %s)" % rows[0]["contact_mm2"])
    check("구멍 메움 1" in log, "[요약] 윤곽 줄에 메운 구멍 수")

    components = [split_island_housing(),
                  plate("Cover", 5.0, 8.0),
                  bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=12.0)]
    session, log = run(workdir, components, {"sweep": False, "joint_method": "A",
                                             "outline_fill_holes": 0})
    rows = read_rows(workdir, "nx_bolt_scan_faces.csv")
    if rows:
        area = float(rows[0]["contact_mm2"])
        check(area < 30.0, "outline_fill_holes 0 이면 구멍 자리가 빠짐 (실제 %.1f)" % area)


def square_tube(name, walls=((0.0, 2.0), (18.0, 20.0))):
    """
    사각 파이프 'ㅁ' 의 단면을 볼트 축으로 자른 것: 벽 두 개 (z 0~2, 18~20).
    볼트가 두 벽을 다 지나면 이 부품의 두께 구간은 0~20 이 된다.
    """
    faces = []
    for low, high in walls:
        faces.extend([rect_face(low), rect_face(high)])
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, walls[0][0], 50.0, 50.0, walls[-1][1])
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    body._slabs = list(walls)
    body._holes = []
    UF.SOLIDS[body.Tag] = lambda point, body=body: solid_contains(body, point)
    return component_with(name, body, (walls[0][0] + walls[-1][1]) / 2.0)


def test_contact_level_when_a_part_straddles_its_partner(workdir):
    print("\n[12b-20] 사각 파이프 두 벽 사이의 판: 조인트에 맞닿은 자리(오른쪽 벽 안쪽면)"
          " 와 방향을 적는다")
    components = [square_tube("STS_Main_Frame"),
                  plate("Plate", 17.5, 18.0),
                  bolt("BOLT_M3X25", 0.0, 0.0, z_low=-2.0, z_high=22.0)]
    session, log = run(workdir, components, {"sweep": False, "joint_method": "A"})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(len(rows) == 1, "조인트 1 개 (실제 %d)" % len(rows))
    if rows:
        axes = dict(zip((rows[0]["primary"], rows[0]["secondary"]),
                        rows[0]["axes"].split(";")[1:3]))
        levels = rows[0]["axes"].split(";")[3].split(",")
        check(axes.get("STS_Main_Frame") == "2.000,22.000",
              "파이프의 두께 구간은 두 벽을 다 (실제 %s)" % axes)
        order = [rows[0]["primary"], rows[0]["secondary"]]
        touch = dict((order[index], (float(levels[2 * index]),
                                     int(levels[2 * index + 1])))
                     for index in range(2))
        check(touch.get("STS_Main_Frame") == (20.0, 1) and
              touch.get("Plate") == (20.0, -1),
              "맞닿은 자리 20 (z=18), 파이프는 위쪽 · 판은 아래쪽 (실제 %s)" % touch)


def test_mixed_sizes_make_one_joint(workdir):
    print("\n[12b-17] 한 쌍이 M3 · M4 로 체결되면 조인트 하나 (값은 규격별로 더함)")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", 0.0, 0.0, z_low=-2.0, z_high=7.0),
        bolt("BOLT_M4X10_2", 20.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components)
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    check(rows is not None and len(rows) == 1, "조인트 1 행 (같은 A-B 가 두 번 나오지 않음)")
    if rows:
        check(rows[0]["class"] == "M3x1+M4x1", "class 는 M3x1+M4x1 (실제 %s)"
              % rows[0]["class"])
        check(abs(float(rows[0]["value"]) - 1.06) < 1e-6,
              "값은 0.26 + 0.8 = 1.06 (실제 %s)" % rows[0]["value"])
    session, log = run(workdir, components, {"merge_sizes_per_pair": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    check(rows is not None and len(rows) == 2, "merge_sizes_per_pair false 면 규격별 2 행")


def test_design_contacts_are_written(workdir):
    print("\n[13a] 설계 접촉면: 맞닿은 부품 면이 겹친 곳 (볼트와 상관없이, Radiation 용)")
    # A 는 위의 판, B · C 는 아래에서 나란히. A-B, A-C 가 z=3 에서 맞닿는다.
    # B · C 의 아랫면(z=0)은 같은 평면이지만 나란히 놓였을 뿐 (겹친 곳 없음).
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, 40.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-40.0, 0.0), y=(-20.0, 20.0)),
        plate("C_Bracket", 0.0, 3.0, x=(0.0, 40.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -20.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components, {"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_contacts.csv")
    check(rows is not None and len(rows) == 2,
          "접촉 두 곳 (A-B 볼트 있음, A-C 볼트 없음) (실제 %s)"
          % (None if rows is None else len(rows)))
    for row in rows or []:
        check(row["first"] in ("B_Bracket", "C_Bracket")
              and row["second"] == "A_Panel",
              "아래 부품이 first, 위 부품이 second (%s / %s)"
              % (row["first"], row["second"]))
        check(row["first_side"] == "-1" and row["second_side"] == "1"
              and row["normal"] == "0.000000,0.000000,1.000000",
              "법선 +z, first 는 - 쪽 · second 는 + 쪽")
        check(abs(float(row["area_mm2"]) - 1600.0) < 2.0,
              "넓이 40x40=1600mm2 (실제 %s)" % row["area_mm2"])
        point = [float(value) for value in row["point"].split(",")]
        check(abs(point[2] - 3.0) < 1e-6, "격자는 맞닿은 높이 z=3 에")
        check(row["first_mm"] == "3.000" and row["second_mm"] == "5.000",
              "두께: 아래 브래킷 3mm, 위 판 5mm (실제 %s / %s)"
              % (row["first_mm"], row["second_mm"]))
    check("설계 접촉면: 2 곳" in log, "결과 파일에 설계 접촉면 줄")


def test_bonded_contacts_become_bond_joints(workdir):
    print("\n[13c] 볼트 없이 맞닿은 구조 부품은 본딩 조인트: G = k A / t (k 0.29 W/mK)")
    # A 는 위의 판, B · C 는 아래에서 나란히. A-B 는 볼트, A-C 는 볼트 없이 맞닿음 (40x40).
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, 40.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-40.0, 0.0), y=(-20.0, 20.0)),
        plate("C_Bracket", 0.0, 3.0, x=(0.0, 40.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -20.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components, {"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    bolted = [row for row in rows if row.get("kind") == "bolt"]
    bonds = [row for row in rows if row.get("kind") == "bond"]
    check(len(bolted) == 1 and sorted((bolted[0]["primary"], bolted[0]["secondary"]))
          == ["A_Panel", "B_Bracket"], "A-B 는 볼트 조인트 그대로")
    check(len(bonds) == 1 and (bonds[0]["primary"], bonds[0]["secondary"])
          == ("C_Bracket", "A_Panel"), "A-C 는 본딩 조인트 (아래 부품이 primary) (실제 %s)"
          % [(row["primary"], row["secondary"]) for row in bonds])
    if bonds:
        bond = bonds[0]
        # 0.29 W/mK x 1600 mm2 / 0.2 mm = 0.29 x 1600e-6 / 0.2e-3 = 2.32 W/K
        check(bond["pair"] == "TC002" and bond["class"] == "BOND"
              and abs(float(bond["contact_mm2"]) - 1600.0) < 2.0
              and abs(float(bond["value"]) - 2.32) < 0.01,
              "TC002, BOND, 넓이 1600mm2, 기본 본드 두께 0.2mm 로 2.32 W/K (실제 %s %s %s %s)"
              % (bond["pair"], bond["class"], bond["contact_mm2"], bond["value"]))
        check(bond["status"] == "생성대상" and bond["confidence"] == "높음"
              and "0.29" in bond["note"] and "두께 0.2 mm" in bond["note"],
              "생성대상 · 높음, 비고에 k · 두께 (실제 %s)" % bond["note"])
        point = [float(value) for value in bond["coordinates"].split(",")]
        check(abs(point[0] - 20.0) < 0.5 and abs(point[1]) < 0.5
              and abs(point[2] - 3.0) < 1e-6, "좌표는 맞닿은 면 가운데 (실제 %s)" % point)
    contacts = read_rows(workdir, "nx_bolt_scan_contacts.csv") or []
    marks = sorted((row["first"], row["pair"]) for row in contacts)
    check(marks == [("B_Bracket", ""), ("C_Bracket", "TC002")],
          "설계 접촉면 CSV 에 본딩 조인트 번호 (A-C 면만) (실제 %s)" % marks)
    check("본딩 조인트 1 쌍" in log and "TC002  C_Bracket" in log
          and "본딩  : 1 쌍" in log, "조인트 목록 · 요약에 본딩")
    check("         접촉 위치: (20.0, 0.0, 3.0) 평면 +Z 1600 mm2" in log,
          "본딩 줄에 접촉 위치 · 모양 · 넓이 (3.5) (실제 %s)"
          % [line for line in log.splitlines() if "접촉 위치" in line][:1])
    check("C_Bracket" not in log.split("[4]")[1].split("[5]")[0],
          "본딩된 C 는 고아 부품 (볼트 누락 의심) 이 아님")

    session, log = run(workdir, components, {"sweep": False, "bond_thickness": 0.1,
                                             "bond_conductivity": 0.5})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    bonds = [row for row in rows if row.get("kind") == "bond"]
    check(len(bonds) == 1 and abs(float(bonds[0]["value"]) - 8.0) < 0.01,
          "k 0.5 W/mK, 두께 0.1mm 면 0.5 x 1600e-6 / 0.1e-3 = 8.0 W/K (실제 %s)"
          % [row["value"] for row in bonds])
    session, log = run(workdir, components, {"sweep": False, "bond_joints": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(not [row for row in rows if row.get("kind") == "bond"],
          "bond_joints: false 면 본딩 조인트를 안 만듦")


def test_hidden_bodies_are_reported(workdir):
    print("\n[13v] 숨긴 (Blank) 바디: 화면에는 없어도 스캔은 읽고 [5] 에 알린다 (3.5). 숨은"
          " 바디가 다른 부품과 맞닿으면 본딩이 생기는데, skip_hidden_bodies 면 빼서 안 생긴다")
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, 40.0), y=(-20.0, 20.0)),
        plate("DCDC_Converter", 0.0, 3.0, x=(0.0, 40.0), y=(-20.0, 20.0)),
    ]
    for body in components[1].Prototype.Bodies:
        body.IsBlanked = True
    session, log = run(workdir, components, {"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check([row["pair"] for row in rows if row.get("kind") == "bond"] == ["TC001"],
          "기본: 숨긴 바디도 읽어 본딩 (실제 %s)" % [(row["pair"], row.get("kind"))
                                           for row in rows])
    check("[참고] 숨긴 (Blank) 부품 · 바디가 있는 부품 1 개" in log
          and any("DCDC_Converter" in line and "바디 1 / 1" in line
                  for line in log.splitlines())
          and "빼려면 skip_hidden_bodies: true" in log,
          "[5] 에 숨긴 바디가 있는 부품 (실제 %s)"
          % [line for line in log.splitlines() if "숨긴" in line or "바디 1 /" in line][:2])
    session, log = run(workdir, components, {"sweep": False, "skip_hidden_bodies": True})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(not [row for row in rows if row.get("kind") == "bond"],
          "skip_hidden_bodies: true 면 숨긴 바디는 안 읽어 본딩이 안 생김 (실제 %s)"
          % [(row["pair"], row.get("kind")) for row in rows])


def frame_of(axis):
    """축과 그에 수직인 (u, w = axis x u)."""
    helper = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = (axis[1] * helper[2] - axis[2] * helper[1],
         axis[2] * helper[0] - axis[0] * helper[2],
         axis[0] * helper[1] - axis[1] * helper[0])
    length = math.sqrt(sum(value * value for value in u))
    u = tuple(value / length for value in u)
    w = (axis[1] * u[2] - axis[2] * u[1], axis[2] * u[0] - axis[0] * u[2],
         axis[0] * u[1] - axis[1] * u[0])
    return u, w


def on_cylinder(origin, axis, radius, theta, height):
    """축 (origin, axis) 둘레 반지름 radius, 각도 theta, 높이 height 의 점."""
    u, w = frame_of(axis)
    return tuple(origin[k] + height * axis[k] + radius * (
        math.cos(theta) * u[k] + math.sin(theta) * w[k]) for k in range(3))


def round_edge(origin, axis, radius, height, start=None, end=None):
    """
    원 (start 가 없으면 닫힌 원, 꼭짓점 하나) 또는 원호 모서리. UF_EVAL 이 중심 ·
    반지름 · 평면 (X/Y 축) 을 주고, 원호는 매개변수 구간으로 나눠 찍는다.
    """
    u, w = frame_of(axis)
    center = tuple(origin[k] + height * axis[k] for k in range(3))
    if start is None:
        edge = NXOpen.Edge([NXOpen.Vertex(*on_cylinder(origin, axis, radius, 0.0,
                                                       height))])
    else:
        edge = NXOpen.Edge([NXOpen.Vertex(*on_cylinder(origin, axis, radius, angle,
                                                       height))
                            for angle in (start, end)])
        UF.CURVES[edge.Tag] = ((start, end), lambda t: on_cylinder(
            origin, axis, radius, t, height))
    UF.ARCS[edge.Tag] = (center, radius)
    UF.ARC_AXES[edge.Tag] = (u, w)
    return edge


def straight(first, second):
    return NXOpen.Edge([NXOpen.Vertex(*first), NXOpen.Vertex(*second)])


def body_of(name, faces):
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    points = [(vertex.X, vertex.Y, vertex.Z) for edge in edges
              for vertex in edge.GetVertices()]
    for edge in edges:
        if edge.Tag in UF.ARCS:
            center, radius = UF.ARCS[edge.Tag]
            points += [tuple(center[k] + sign * radius for k in range(3))
                       for sign in (-1.0, 1.0)]
    UF.BOXES[body.Tag] = tuple(min(p[k] for p in points) for k in range(3)) + \
        tuple(max(p[k] for p in points) for k in range(3))
    return body


def pin(name, origin, axis, radius, low, high):
    """속이 찬 원통 (핀 · 축 · 관). 옆면 (원통, 종류 2) 과 두 끝 원판 (종류 1)."""
    faces = [NXOpen.Face([round_edge(origin, axis, radius, low),
                          round_edge(origin, axis, radius, high)], face_type=2),
             NXOpen.Face([round_edge(origin, axis, radius, low)], face_type=1),
             NXOpen.Face([round_edge(origin, axis, radius, high)], face_type=1)]
    center = tuple(origin[k] + 0.5 * (low + high) * axis[k] for k in range(3))
    return component_with(name, body_of(name, faces), center[2])


def bored_block(name, x, y, z, center, radius):
    """
    직육면체 (x, y, z 구간) 에 +Z 방향 관통 구멍 (center (x, y), radius).
    윗면 · 아랫면은 사각 고리 + 구멍 원, 옆면 넷, 구멍 벽 (원통).
    """
    axis = (0.0, 0.0, 1.0)
    origin = (center[0], center[1], 0.0)

    def ring(height):
        corners = [(x[0], y[0], height), (x[1], y[0], height), (x[1], y[1], height),
                   (x[0], y[1], height)]
        return [straight(corners[i], corners[(i + 1) % 4]) for i in range(4)]

    faces = [NXOpen.Face(ring(height) + [round_edge(origin, axis, radius, height)],
                         face_type=1) for height in z]
    for a, b in (((x[0], y[0]), (x[1], y[0])), ((x[1], y[0]), (x[1], y[1])),
                 ((x[1], y[1]), (x[0], y[1])), ((x[0], y[1]), (x[0], y[0]))):
        faces.append(NXOpen.Face([straight((a[0], a[1], z[0]), (b[0], b[1], z[0])),
                                  straight((b[0], b[1], z[0]), (b[0], b[1], z[1])),
                                  straight((b[0], b[1], z[1]), (a[0], a[1], z[1])),
                                  straight((a[0], a[1], z[1]), (a[0], a[1], z[0]))],
                                 face_type=1))
    faces.append(NXOpen.Face([round_edge(origin, axis, radius, z[0]),
                              round_edge(origin, axis, radius, z[1])], face_type=2))
    return component_with(name, body_of(name, faces), 0.5 * (z[0] + z[1]))


def saddle(name, origin, axis, inner, outer, start, end, low, high):
    """
    원통 (origin, axis) 위에 얹은 곡면 판: 반지름 inner ~ outer, 각도 start ~ end,
    높이 low ~ high. 안쪽 · 바깥 면은 원호 둘 + 직선 둘 (원통, 종류 2 - 네 귀퉁이가 한
    평면 위), 끝면 둘 · 옆면 둘은 평면.
    """
    def side(radius):
        corners = [on_cylinder(origin, axis, radius, angle, height)
                   for angle, height in ((start, low), (end, low), (end, high),
                                         (start, high))]
        return NXOpen.Face([round_edge(origin, axis, radius, low, start, end),
                            straight(corners[1], corners[2]),
                            round_edge(origin, axis, radius, high, start, end),
                            straight(corners[3], corners[0])], face_type=2)

    def end_face(height):
        return NXOpen.Face([round_edge(origin, axis, inner, height, start, end),
                            straight(on_cylinder(origin, axis, inner, end, height),
                                     on_cylinder(origin, axis, outer, end, height)),
                            round_edge(origin, axis, outer, height, start, end),
                            straight(on_cylinder(origin, axis, outer, start, height),
                                     on_cylinder(origin, axis, inner, start, height))],
                           face_type=1)

    def flank(angle):
        corners = [on_cylinder(origin, axis, radius, angle, height)
                   for radius, height in ((inner, low), (outer, low), (outer, high),
                                          (inner, high))]
        return NXOpen.Face([straight(corners[i], corners[(i + 1) % 4])
                            for i in range(4)], face_type=1)

    faces = [side(inner), side(outer), end_face(low), end_face(high), flank(start),
             flank(end)]
    middle = on_cylinder(origin, axis, 0.5 * (inner + outer), 0.5 * (start + end),
                         0.5 * (low + high))
    return component_with(name, body_of(name, faces), middle[2])


def test_curved_contacts_become_bond_joints(workdir):
    print("\n[13p] 곡면 (원통) 끼리 맞닿은 곳도 본딩: 핀이 구멍에 (한 바퀴), 곡면 판이 관 위에"
          " (120도)")
    tube_axis = (1.0, 0.0, 0.0)
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, -10.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-40.0, -10.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -25.0, 0.0, z_low=-2.0, z_high=7.0),
        # 반지름 5 핀 (z 0 ~ 20) 이 블록 (z 5 ~ 15) 의 구멍에: 2 pi 5 x 10 = 314.2 mm2
        pin("Pin", (30.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, 0.0, 20.0),
        bored_block("Block", (15.0, 45.0), (-15.0, 15.0), (5.0, 15.0), (30.0, 0.0), 5.0),
        # 반지름 10 관 (x -20 ~ 20) 위에 곡면 판 (반지름 10 ~ 12, 30 ~ 150 도, x -15 ~ 15)
        #   : 10 x (2 pi / 3) x 30 = 628.3 mm2
        pin("Tube", (0.0, 0.0, 60.0), tube_axis, 10.0, -20.0, 20.0),
        saddle("Saddle", (0.0, 0.0, 60.0), tube_axis, 10.0, 12.0,
               math.radians(30.0), math.radians(150.0), -15.0, 15.0),
        # 평면 면 종류 (1) 를 배울 만큼 면이 있게 (꼭짓점이 한 평면 위인 반쪽 원통은 면
        # 종류로 원통 후보가 된다)
        plate("Rack_1", 100.0, 101.0, x=(100.0, 110.0), y=(0.0, 10.0)),
        plate("Rack_2", 100.0, 101.0, x=(120.0, 130.0), y=(0.0, 10.0)),
        plate("Rack_3", 100.0, 101.0, x=(140.0, 150.0), y=(0.0, 10.0)),
    ]
    CIRCLE_CENTERS[0] = True
    try:
        session, log = run(workdir, components, {"sweep": False})
    finally:
        CIRCLE_CENTERS[0] = False
    contacts = read_rows(workdir, "nx_bolt_scan_contacts.csv") or []
    curved = dict(((row["first"], row["second"]), row) for row in contacts
                  if row.get("shape") == "cylinder")
    check(sorted(curved) == [("Pin", "Block"), ("Tube", "Saddle")],
          "원통 접촉면 둘: 안 (핀 · 관) 이 first (실제 %s)" % sorted(curved))
    row = curved.get(("Pin", "Block"))
    if row:
        check(abs(float(row["area_mm2"]) - 314.2) < 1.0
              and abs(float(row["radius"]) - 5.0) < 1e-6
              and (row["first_side"], row["second_side"]) == ("-1", "1"),
              "핀-블록: 넓이 2 pi 5 x 10 = 314.2, 반지름 5, 핀 안 · 블록 밖 (실제 %s %s %s %s)"
              % (row["area_mm2"], row["radius"], row["first_side"], row["second_side"]))
        check(abs(float(row["width"]) - 2.0 * math.pi * 5.0) < 0.6,
              "한 바퀴 (폭 = 둘레 31.4, 실제 %s)" % row["width"])
    row = curved.get(("Tube", "Saddle"))
    if row:
        check(abs(float(row["area_mm2"]) - 628.3) < 8.0
              and abs(float(row["width"]) - 20.94) < 0.6,
              "관-곡면 판: 120 도 x 30 = 628.3 mm2, 폭 20.9 (실제 %s, %s)"
              % (row["area_mm2"], row["width"]))
        axis = [float(value) for value in row["normal"].split(",")]
        check(abs(abs(axis[0]) - 1.0) < 1e-6, "축은 X (실제 %s)" % axis)
    plain = [row for row in contacts if row.get("shape") != "cylinder"]
    check(not [row for row in plain if "Saddle" in (row["first"], row["second"])],
          "반쪽 원통 (네 귀퉁이가 한 평면 위) 을 평면 접촉으로 세지 않음 (실제 %s)"
          % [(row["first"], row["second"]) for row in plain])
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    bonds = dict(((row["primary"], row["secondary"]), row) for row in rows
                 if row.get("kind") == "bond")
    check(sorted(bonds) == [("Pin", "Block"), ("Tube", "Saddle")],
          "두 곳 다 본딩 조인트 (실제 %s)" % sorted(bonds))
    bond = bonds.get(("Pin", "Block"))
    if bond:
        # 0.29 x 314.16e-6 / 0.2e-3 = 0.456 W/K
        check(abs(float(bond["value"]) - 0.4555) < 0.003
              and "원통 접촉면 1 곳" in bond["note"],
              "핀-블록 0.456 W/K, 비고에 원통 (실제 %s, %s)" % (bond["value"], bond["note"]))
        point = [float(value) for value in bond["coordinates"].split(",")]
        check(abs(math.hypot(point[0] - 30.0, point[1]) - 5.0) < 0.05
              and abs(point[2] - 10.0) < 0.3, "좌표는 원통 면 위 가운데 (실제 %s)" % point)
        marks = [row["pair"] for row in contacts
                 if (row["first"], row["second"]) == ("Pin", "Block")]
        check(marks == [bond["pair"]], "접촉면 CSV 에 본딩 번호 (실제 %s)" % marks)
    bond = bonds.get(("Tube", "Saddle"))
    if bond:
        check(abs(float(bond["value"]) - 0.911) < 0.015,
              "관-곡면 판 0.29 x 628.3e-6 / 0.2e-3 = 0.911 W/K (실제 %s)" % bond["value"])
    check("원통 접촉면 2 곳" in log and "(원통 접촉면 1 곳)" in log,
          "로그에 원통 접촉면 (실제 %s)" % [line for line in log.splitlines()
                                       if "원통" in line][:4])

    # 사본 블록 (같은 자리에 구멍이 같은 쪽) 은 겹친 것 - 블록끼리는 원통 접촉이 아니다
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, -10.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-40.0, -10.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -25.0, 0.0, z_low=-2.0, z_high=7.0),
        pin("Pin", (30.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, 0.0, 20.0),
        bored_block("Block", (15.0, 45.0), (-15.0, 15.0), (5.0, 15.0), (30.0, 0.0), 5.0),
        bored_block("Block_COPY", (15.0, 45.0), (-15.0, 15.0), (5.0, 15.0), (30.0, 0.0),
                    5.0),
    ]
    CIRCLE_CENTERS[0] = True
    try:
        session, log = run(workdir, components, {"sweep": False})
    finally:
        CIRCLE_CENTERS[0] = False
    contacts = read_rows(workdir, "nx_bolt_scan_contacts.csv") or []
    pairs = sorted((row["first"], row["second"]) for row in contacts
                   if row.get("shape") == "cylinder")
    check(pairs == [("Pin", "Block"), ("Pin", "Block_COPY")],
          "블록과 그 사본은 원통의 같은 쪽 - 빼고, 핀은 둘 다와 (실제 %s)" % pairs)
    check("원통 같은 쪽 (겹침) 1" in log, "겹친 원통을 로그에 셈")

    # cylinder_contacts: false 면 원통 접촉을 찾지 않음
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, -10.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-40.0, -10.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -25.0, 0.0, z_low=-2.0, z_high=7.0),
        pin("Pin", (30.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, 0.0, 20.0),
        bored_block("Block", (15.0, 45.0), (-15.0, 15.0), (5.0, 15.0), (30.0, 0.0), 5.0),
    ]
    CIRCLE_CENTERS[0] = True
    try:
        session, log = run(workdir, components, {"sweep": False,
                                                 "cylinder_contacts": False})
    finally:
        CIRCLE_CENTERS[0] = False
    contacts = read_rows(workdir, "nx_bolt_scan_contacts.csv") or []
    check(not [row for row in contacts if row.get("shape") == "cylinder"],
          "cylinder_contacts: false 면 원통 접촉면 없음")


def test_tec_is_bonded_on_both_sides(workdir):
    print("\n[13t] TEC: 두 면 (Hot · Cold Side) 을 마주 보는 구조 부품과 본딩 - 설계에서 본드 두께"
          " 만큼 떨어져 있어도")
    # 방열판 (z 0~5) 위에 TEC (z 5~9, 40x40) 가 붙고, 그 위 0.4mm 떨어져 냉각판 (z 9.4~12)
    def model():
        return [
            plate("A_Panel", 3.0, 8.0, x=(-140.0, -110.0), y=(-20.0, 20.0)),
            plate("B_Bracket", 0.0, 3.0, x=(-140.0, -110.0), y=(-20.0, 20.0)),
            bolt("BOLT_M3X10_AB", -125.0, 0.0, z_low=-2.0, z_high=7.0),
            plate("HeatSink", 0.0, 5.0, x=(-30.0, 30.0), y=(-30.0, 30.0)),
            plate("TEC_Module", 5.0, 9.0, x=(-20.0, 20.0), y=(-20.0, 20.0)),
            plate("Cold_Plate", 9.4, 12.0, x=(-30.0, 30.0), y=(-30.0, 30.0)),
        ]
    session, log = run(workdir, model(), {"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    bonds = dict((frozenset((row["primary"], row["secondary"])), row) for row in rows
                 if row.get("kind") == "bond")
    hot = bonds.get(frozenset(("HeatSink", "TEC_Module")))
    cold = bonds.get(frozenset(("TEC_Module", "Cold_Plate")))
    check(hot is not None and abs(float(hot["value"]) - 2.32) < 0.01,
          "Hot Side (맞닿음): 방열판과 본딩 2.32 W/K (실제 %s)" % sorted(
              (tuple(sorted(key)), row["value"]) for key, row in bonds.items()))
    check(cold is not None and abs(float(cold["contact_mm2"]) - 1600.0) < 2.0
          and abs(float(cold["value"]) - 2.32) < 0.01
          and "TEC 면, 설계 틈 0.40 mm" in cold["note"] and "TEC" in cold["why"],
          "Cold Side (0.4mm 떨어짐): TEC 규칙으로 냉각판과 본딩, 넓이 1600, 본드 두께 0.2mm"
          " (실제 %s)" % ((cold and (cold["contact_mm2"], cold["value"], cold["note"])),))
    check(len(bonds) == 2, "본딩은 TEC 양면 둘뿐 - 방열판과 냉각판은 서로 안 닿음 (실제 %s)"
          % sorted(tuple(sorted(key)) for key in bonds))
    check("TEC 부품 1 개" in log and "TEC_Module" in log
          and "면 -Z   : HeatSink 틈 0.00 mm, 넓이 1600 mm2 (설계 접촉면)" in log
          and "면 +Z   : Cold_Plate 틈 0.40 mm, 넓이 1600 mm2 (TEC 규칙)" in log,
          "로그에 TEC 면마다 상대 · 틈 · 넓이 (실제 %s)"
          % [line for line in log.splitlines() if "면 " in line and "TEC" not in line
             and ("Z" in line)][:3])
    check("설계 틈 0.40 mm, 두께" in log, "본딩 줄 아래에 설계 틈 · 두께")
    contacts = read_rows(workdir, "nx_bolt_scan_contacts.csv") or []
    check(any({row["first"], row["second"]} == {"TEC_Module", "Cold_Plate"}
              and abs(float(row["gap_mm"]) - 0.4) < 1e-6 for row in contacts),
          "접촉면 CSV 에도 TEC 면 (틈 0.4) - 복사 그룹에서도 뺀다")

    # 틈이 tec_max_gap 보다 크면 본딩 안 함 - 로그에 가장 가까운 면
    session, log = run(workdir, model(), {"sweep": False, "tec_max_gap": 0.3})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = [frozenset((row["primary"], row["secondary"])) for row in rows
             if row.get("kind") == "bond"]
    check(frozenset(("TEC_Module", "Cold_Plate")) not in pairs,
          "tec_max_gap 0.3 이면 Cold Side 는 본딩 안 함")
    check("가장 가까운 마주 보는 면 Cold_Plate 이 0.40 mm (tec_max_gap 밖)" in log,
          "로그에 한도 밖 가장 가까운 면")

    # 설계 틈을 본드 두께로: 0.29 x 1600e-6 / 0.4e-3 = 1.16 W/K
    session, log = run(workdir, model(), {"sweep": False, "tec_gap_as_thickness": True})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    cold = [row for row in rows if row.get("kind") == "bond"
            and {row["primary"], row["secondary"]} == {"TEC_Module", "Cold_Plate"}]
    check(cold and abs(float(cold[0]["value"]) - 1.16) < 0.01,
          "tec_gap_as_thickness: 본드 두께 = 설계 틈 0.4mm -> 1.16 W/K (실제 %s)"
          % [row["value"] for row in cold])

    # 이름에 TEC 가 낱말로 없으면 (PROTECTOR) TEC 가 아니다
    components = model()
    components[4] = plate("PROTECTOR", 5.0, 9.0, x=(-20.0, 20.0), y=(-20.0, 20.0))
    session, log = run(workdir, components, {"sweep": False})
    check("TEC 부품" not in log, "PROTECTOR 는 TEC 가 아님")


def tilted_plate(name, z_low, z_high, x=(-20.0, 20.0), y=(-20.0, 20.0), angle=30.0):
    """X 축으로 angle 도 기운 판 (부품 좌표 z 가 두께) - 면이 축과 나란하지 않다."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def turn(px, py, pz):
        return NXOpen.Vertex(px, py * c - pz * s, py * s + pz * c)

    faces = []
    for z in (z_low, z_high):
        corners = [turn(x[0], y[0], z), turn(x[1], y[0], z), turn(x[1], y[1], z),
                   turn(x[0], y[1], z)]
        faces.append(NXOpen.Face([NXOpen.Edge([corners[i], corners[(i + 1) % 4]])
                                  for i in range(4)], face_type=1))
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    points = [(vertex.X, vertex.Y, vertex.Z) for edge in edges
              for vertex in edge.GetVertices()]
    UF.BOXES[body.Tag] = tuple(min(p[k] for p in points) for k in range(3)) + \
        tuple(max(p[k] for p in points) for k in range(3))
    center = tuple(sum(p[k] for p in points) / len(points) for k in range(3))
    return component_with(name, body, center[2])


def test_far_faces_are_not_chained_into_contact(workdir):
    print("\n[13u] 기운 면: 높이가 0.1mm 씩 이어진 면들 끝과 끝 (1mm 떨어진 두 부품) 은 맞닿음이"
          " 아니다")
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-140.0, -110.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-140.0, -110.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -125.0, 0.0, z_low=-2.0, z_high=7.0),
        # 기운 판 Lower (윗면 높이 0) 위에 Upper 는 1mm 떨어짐 (x 0~20), Pad 는 맞닿음 (x -20~0)
        tilted_plate("Lower", -2.0, 0.0),
        tilted_plate("Upper", 1.0, 3.0, x=(0.0, 20.0)),
        tilted_plate("Pad", 0.0, 0.5, x=(-20.0, 0.0)),
    ]
    # 멀리 떨어진 얇은 판들 - 면 높이가 0.07mm 씩 0 에서 1 까지 (같은 방향 무리를 잇는다)
    for k in range(1, 15):
        components.append(tilted_plate("Filler_%02d" % k, 0.07 * k - 0.01, 0.07 * k,
                                       x=(100.0 + 30.0 * k, 110.0 + 30.0 * k)))
    session, log = run(workdir, components, {"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_contacts.csv") or []
    # (3.12) 조금 떨어져 마주 본 면 (near = 1) 은 맞닿음이 아니다 - 따로 본다
    contacts = [row for row in rows if (row.get("near") or "") != "1"]
    near = [row for row in rows if (row.get("near") or "") == "1"]
    pairs = sorted(tuple(sorted((row["first"], row["second"]))) for row in contacts)
    check(("Lower", "Pad") in pairs, "맞닿은 Pad 는 접촉 (실제 %s)" % pairs)
    check([(tuple(sorted((row["first"], row["second"]))), row["gap_mm"]) for row in near]
          == [(("Lower", "Upper"), "1.000")] and "설계 접촉면 근처: Lower - Upper 틈 1.00mm" in log,
          "1mm 떨어진 Upper 는 '설계 접촉면 근처' (near = 1, 틈 1.000) 로 따로 (실제 %s)"
          % [(row["first"], row["second"], row["gap_mm"]) for row in near])
    check(("Lower", "Upper") not in pairs,
          "1mm 떨어진 Upper 는 높이가 이어진 무리에 같이 들어도 접촉이 아님 (실제 %s)" % pairs)
    check(all(float(row["gap_mm"]) <= 0.1 + 1e-6 for row in contacts),
          "모든 접촉면의 틈이 contact_plane_tolerance 안 (실제 %s)"
          % [row["gap_mm"] for row in contacts])


def holed_plate(name, z_low, z_high, holes):
    """윗면 · 아랫면에 사각 구멍(안쪽 고리)이 뚫린 판. holes = [(x0, x1, y0, y1)]."""
    def ring(z, x, y):
        corners = [NXOpen.Vertex(x[0], y[0], z), NXOpen.Vertex(x[1], y[0], z),
                   NXOpen.Vertex(x[1], y[1], z), NXOpen.Vertex(x[0], y[1], z)]
        return [NXOpen.Edge([corners[i], corners[(i + 1) % 4]])
                for i in range(4)]
    faces = []
    for z in (z_low, z_high):
        edges = ring(z, (-50.0, 50.0), (-50.0, 50.0))
        for x0, x1, y0, y1 in holes:
            edges += ring(z, (x0, x1), (y0, y1))
        faces.append(NXOpen.Face(edges, face_type=1))
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, z_low, 50.0, 50.0, z_high)
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    body._slabs = [(z_low, z_high)]
    body._holes = []
    UF.SOLIDS[body.Tag] = lambda point, body=body: solid_contains(body, point)
    return component_with(name, body, (z_low + z_high) / 2.0)


def test_design_contacts_fill_pin_holes_and_skip_copies(workdir):
    print("\n[13b] 설계 접촉면: 작은 구멍은 메우고 큰 구멍은 남기며, 겹친 사본은 뺀다")
    # 아래 판에 4x4 핀 구멍과 30x30 큰 구멍. 위 판과 그 사본이 z=3 에 얹혔다.
    components = [
        holed_plate("Base", 0.0, 3.0, [(8.0, 12.0, 8.0, 12.0),
                                       (-40.0, -10.0, -40.0, -10.0)]),
        plate("Cover", 3.0, 6.0),
        plate("Cover_COPY", 3.0, 6.0),
        bolt("BOLT_M3X10", 30.0, 30.0, z_low=-2.0, z_high=5.0),
    ]
    session, log = run(workdir, components, {"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_contacts.csv")
    pairs = sorted((row["first"], row["second"]) for row in rows or [])
    check(pairs == [("Base", "Cover"), ("Base", "Cover_COPY")],
          "Base-Cover, Base-Cover_COPY 만 (Cover-Cover_COPY 는 같은 쪽 - 겹친 사본) "
          "(실제 %s)" % pairs)
    for row in rows or []:
        check(abs(float(row["area_mm2"]) - (10000.0 - 900.0)) < 5.0,
              "넓이 100x100 - 큰 구멍 30x30 = 9100mm2, 핀 구멍 4x4 는 메움 (실제 %s)"
              % row["area_mm2"])
    check("같은 쪽 (겹침) 2" in log, "겹친 사본 두 면(윗면 · 아랫면)을 뺐다고 알림")


def test_only_bolted_contacts_become_joints(workdir):
    print("\n[13] 맞닿아도 볼트가 없으면 조인트가 아님 (A-B, A-C 만)")
    # A 는 위에 걸친 판. B 와 C 는 아래에서 x=0 을 맞대고 서로 접촉한다.
    # 볼트는 A-B 와 A-C 를 각각 조인다. B-C 는 접촉하지만 볼트가 없다.
    components = [
        plate("A_Panel", 3.0, 8.0, x=(-40.0, 40.0), y=(-20.0, 20.0)),
        plate("B_Bracket", 0.0, 3.0, x=(-40.0, 0.0), y=(-20.0, 20.0)),
        plate("C_Bracket", 0.0, 3.0, x=(0.0, 40.0), y=(-20.0, 20.0)),
        bolt("BOLT_M3X10_AB", -20.0, 0.0, z_low=-2.0, z_high=7.0),
        bolt("BOLT_M4X10_AC", 20.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    session, log = run(workdir, components)

    check("조인트 2 개" in log, "조인트는 2개뿐")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        pairs = csv_pairs(joints)
        check(("A_Panel", "B_Bracket") in pairs, "A-B 는 만들어짐")
        check(("A_Panel", "C_Bracket") in pairs, "A-C 는 만들어짐")
        check(("B_Bracket", "C_Bracket") not in pairs,
              "B-C 는 맞닿아도 볼트가 없어 만들지 않음")
        check(len(pairs) == 2, "그 둘 말고는 없음")
    # 값도 규격별로 따로 붙는다
    check("M3 x 1  0.26 W/K" in log, "A-B 는 M3 -> 0.26 W/K")
    check("M4 x 1  0.8 W/K" in log, "A-C 는 M4 -> 0.8 W/K")


def tilted_frame_bolt(name, x, y, z_low=-2.0, z_high=10.0):
    """
    형상은 +Z 로 선 볼트인데, 좌표계(회전행렬)는 X 축으로 45도 돌아가 있다.

    하위 어셈블리 안의 볼트에서 GetPosition 의 방향이 절대좌표가 아닌 경우를
    흉내 낸다. 좌표계의 세 축 중 어느 것도 진짜 축(월드 Z)이 아니다.
    """
    body = solid(name, z_low, z_high, (x - 2.0, x + 2.0), (y - 2.0, y + 2.0))
    body._is_bolt = True
    c = s = math.sqrt(0.5)
    matrix = NXOpen.Matrix3x3(columns=((1.0, 0.0, 0.0),
                                       (0.0, c, s),
                                       (0.0, -s, c)))
    return Assemblies.Component(
        name, position=(NXOpen.Point3d(x, y, z_low), matrix),
        prototype=NXOpen.LoadedPart(name, [body]))


def x_face(x, y=(-50.0, 50.0), z=(-50.0, 50.0)):
    """x 평면 위의 사각형 면 (법선이 X)."""
    corners = [NXOpen.Vertex(x, y[0], z[0]), NXOpen.Vertex(x, y[1], z[0]),
               NXOpen.Vertex(x, y[1], z[1]), NXOpen.Vertex(x, y[0], z[1])]
    return NXOpen.Face([NXOpen.Edge([corners[i], corners[(i + 1) % 4]])
                        for i in range(4)], face_type=1)


def x_wall(name, x_low, x_high, hole=(0.0, 0.0), radius=HOLE_RADIUS):
    """X 방향으로 두께가 있는 벽. 볼트 자리에 X 방향 구멍이 있다."""
    y0, z0 = hole
    bore = NXOpen.Face([NXOpen.Edge([NXOpen.Vertex(x_high, y0 + radius, z0)]),
                        NXOpen.Edge([NXOpen.Vertex(x_low, y0 + radius, z0)])],
                       face_type=2)
    faces = [x_face(x_low), x_face(x_high), bore]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (x_low, -50.0, -50.0, x_high, 50.0, 50.0)
    return Assemblies.Component(
        name, position=(NXOpen.Point3d((x_low + x_high) / 2, 0.0, 0.0),
                        NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def x_bolt(name, y, z, x_low, x_high, matrix):
    """+X 방향으로 꽂힌 볼트. 좌표계(matrix)는 무엇이든 줄 수 있다."""
    faces = [x_face(x_low, (y - 2.0, y + 2.0), (z - 2.0, z + 2.0)),
             x_face(x_high, (y - 2.0, y + 2.0), (z - 2.0, z + 2.0))]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (x_low, y - 2.0, z - 2.0, x_high, y + 2.0, z + 2.0)
    return Assemblies.Component(
        name, position=(NXOpen.Point3d(x_low, y, z), matrix),
        prototype=NXOpen.LoadedPart(name, [body]))


def test_bolts_in_many_directions_share_no_frame(workdir):
    print("\n[12b-2] 여러 방향으로 꽂힌 볼트가 같은 (틀린) 좌표계를 가져도 각자 축을 찾는다")
    c = s = math.sqrt(0.5)

    def tilted():
        return NXOpen.Matrix3x3(columns=((1.0, 0.0, 0.0), (0.0, c, s),
                                         (0.0, -s, c)))
    # 바닥은 Z 방향 볼트로, 벽은 X 방향 볼트로. 두 볼트의 좌표계는 같다.
    floor_bolt = tilted_frame_bolt("BOLT_M3X10_FLOOR", 250.0, 0.0)
    wall_bolt = x_bolt("BOLT_M3X10_WALL", 0.0, 0.0, -2.0, 10.0, tilted())
    components = [
        plate("Floor_A", 0.0, 3.0, x=(200.0, 300.0)),
        plate("Floor_B", 3.0, 8.0, x=(200.0, 300.0)),
        x_wall("Wall_A", 0.0, 3.0),
        x_wall("Wall_B", 3.0, 8.0),
        floor_bolt, wall_bolt,
    ]
    session, log = run(workdir, components, config={"axis_probe": False})
    pairs = csv_pairs(read_csv(workdir, "nx_bolt_scan_joints.csv") or "x,y")
    check(("Floor_A", "Floor_B") in pairs, "Z 방향 볼트의 조인트")
    check(("Wall_A", "Wall_B") in pairs, "X 방향 볼트의 조인트")
    check("축 방향 (top 좌표, 부호 무시): " in log and " X 1" in log
          and " Z 1" in log, "축이 두 방향으로 나뉨 (모두 같아지지 않음)")


def skewed_face_bolt(name, x, y, z_low=-2.0, z_high=10.0, tilt_deg=5.0):
    """
    좌표계(단위 행렬)는 맞는데, 머리 · 끝 평면이 5도 기운 것처럼 꼭짓점이 읽히는
    볼트. 형상으로 구한 축은 몇 도 기울고, 좌표계 축은 정확하다.
    """
    slope = math.tan(math.radians(tilt_deg))

    def face(z):
        corners = [NXOpen.Vertex(x + dx, y + dy, z + dy * slope)
                   for dx, dy in ((-2, -2), (2, -2), (2, 2), (-2, 2))]
        return NXOpen.Face([NXOpen.Edge([corners[i], corners[(i + 1) % 4]])
                            for i in range(4)], face_type=1)
    faces = [face(z_low), face(z_high)]
    edges = [edge for f in faces for edge in f.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (x - 2.0, y - 2.0, z_low - 0.2, x + 2.0, y + 2.0,
                          z_high + 0.2)
    body._is_bolt = True
    body._extent = (x - 2.0, x + 2.0, y - 2.0, y + 2.0)
    body._slabs = [(z_low, z_high)]
    return Assemblies.Component(
        name, position=(NXOpen.Point3d(x, y, z_low), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def test_exact_frame_axis_beats_a_slightly_tilted_shape(workdir):
    print("\n[12b-5] 형상 축이 몇 도 기울게 읽혀도 맞는 좌표계 축을 정확히 쓴다")
    components = [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
                  skewed_face_bolt("BOLT_M3X10", 0.0, 0.0)]
    session, log = run(workdir, components, config={"joint_method": "A"})
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and rows[0]["축"] == "좌표계+형상:Z",
          "형상이 고른 방향을 좌표계 Z 로 정확히 맞춤")
    check("조인트 1 개" in log, "조인트를 찾음")


def test_wrong_frame_is_corrected_by_holes(workdir):
    print("\n[12b] 좌표계가 틀린 볼트도 구멍이 줄 서는 방향으로 축을 바로잡는다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        tilted_frame_bolt("BOLT_M3X10", 0.0, 0.0),
    ]
    # 부품 좌표계의 Z 를 그대로 믿고 형상 검증도 끄면 못 찾는다
    session, log = run(workdir, components,
                       config={"bolt_axis": "Z", "axis_probe": False})
    check("조인트 1 개" not in log, "좌표계만 믿으면 조인트를 못 찾음")
    # 기본: 축을 top 좌표의 형상에서 정한다
    session, log = run(workdir, components, config={"axis_probe": False})
    check("조인트 1 개" in log, "형상에서 정한 축으로 조인트를 찾음")
    check("부품 좌표계 축이 형상 축과 다른 볼트: 1 / 1" in log,
          "좌표계가 top 기준이 아님을 알려줌")
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and rows[0]["축"].startswith("형상:"),
          "볼트 CSV 에 축을 어디서 얻었는지 남김")
    # 좌표계를 강제해도 구멍 정렬이 바로잡는다
    session, log = run(workdir, components, config={"bolt_axis": "Z"})
    check("조인트 1 개" in log, "구멍 정렬로 축을 바로잡아 조인트를 찾음")


def cross_hole(body, y0, z0, radius=1.0, x=(-50.0, 50.0)):
    """X 방향으로 난 옆 구멍(원통 면)을 바디에 더한다. 볼트 축과 평행하지 않다."""
    circle = 2.0 * math.pi * radius if CIRCLE_LENGTHS[0] else None
    face = NXOpen.Face([NXOpen.Edge([NXOpen.Vertex(x[0], y0 + radius, z0)],
                                    length=circle),
                        NXOpen.Edge([NXOpen.Vertex(x[1], y0 + radius, z0)],
                                    length=circle)], face_type=2)
    body._faces.append(face)
    body._edges.extend(face.GetEdges())


def sideways_features_model():
    """볼트(Z) 옆에 X 방향 옆 구멍과 핀이 여럿 있는 모델."""
    lower = plate("Panel_A", 0.0, 3.0)
    upper = plate("Panel_B", 3.0, 8.0)
    pin_body = solid("DOWEL_PIN", 1.0, 3.0, (-5.0, 5.0), (2.0, 4.0))
    pin = component_with("DOWEL_PIN", pin_body, 2.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    components = [lower, upper, pin, screw]
    drill(components)
    cross_hole(lower.Prototype.Bodies[0], 2.0, 1.5)
    cross_hole(upper.Prototype.Bodies[0], 2.0, 4.0)
    cross_hole(pin_body, 2.0, 2.0, x=(-5.0, 5.0))
    pin_body._no_holes = True
    return components


def test_sideways_holes_do_not_steal_the_axis(workdir):
    print("\n[12b-3] 볼트 옆의 옆 구멍 · 핀이 축을 엉뚱한 쪽으로 끌지 않는다 (원 반지름)")
    CIRCLE_LENGTHS[0] = False
    try:
        session, log = run(workdir, sideways_features_model(), holes=False,
                           config={"axis_probe_width_guard": False})
        check("구멍이 더 잘 맞는 방향으로 바꿈 0" in log,
              "(원 반지름 · 폭 검사 둘 다 없음) 엄격한 구멍 판정으로 세므로"
              " 옆 구멍에 끌려가지 않음")
        session, log = run(workdir, sideways_features_model(), holes=False)
        check("구멍이 더 잘 맞는 방향으로 바꿈 0" in log,
              "(원 반지름 없음) 폭 검사가 막음 - 볼트는 옆으로는 넓다")
    finally:
        CIRCLE_LENGTHS[0] = True
    session, log = run(workdir, sideways_features_model(), holes=False,
                       config={"axis_probe_width_guard": False})
    check("구멍이 더 잘 맞는 방향으로 바꿈 0" in log,
          "(원 반지름 있음) 옆 구멍은 축을 두르지 않아 끌려가지 않음")
    check("조인트 1 개" in log, "Panel_A-Panel_B 조인트를 찾음")


def test_bolt_point_is_centred_on_the_holes(workdir):
    print("\n[12b-4] 자리표가 볼트 축에서 1mm 비켜 있어도 구멍 중심으로 옮긴다")
    components = [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
                  misplaced_bolt("BOLT_M3X10", 0.0, 0.0, 1.0)]
    session, log = run(workdir, components,
                       config={"hole_center": False, "joint_method": "A"})
    check("조인트 1 개" not in log,
          "(구멍 중심 맞춤 없이) 1mm 비킨 축으로는 원 검사가 전부 실패")
    session, log = run(workdir, components, config={"joint_method": "A"})
    check("1 개를 구멍 중심으로 옮김 (1.0 ~ 1.0mm)" in log, "1mm 옮겼다고 알림")
    check("조인트 1 개" in log, "조인트를 찾음")


def test_hole_centres_line_up_on_the_bolt_axis(workdir):
    print("\n[12b-6] 원의 중심을 읽으면 구멍 중심이 볼트 축에 줄 서는지로 본다")
    CIRCLE_LENGTHS[0] = False          # 실제 NX: 원 길이는 못 읽음
    CIRCLE_CENTERS[0] = True           # UF_EVAL 로 중심을 읽는 NX
    try:
        lower = plate("Plate_A", 0.0, 3.0)
        upper = plate("Plate_B", 3.0, 8.0)
        upper.Prototype.Bodies[0]._hole_radius = 1.25     # 탭 구멍 (지름이 다름)
        components = [lower, upper,
                      misplaced_bolt("BOLT_M3X10", 0.0, 0.0, 1.0)]
        session, log = run(workdir, components, config={"joint_method": "A"})
    finally:
        CIRCLE_LENGTHS[0] = True
        CIRCLE_CENTERS[0] = False
    check("원 모서리: 중심·반지름 4" in log, "원 중심을 UF 로 읽음")
    check("1 개를 구멍 중심으로 옮김 (1.0 ~ 1.0mm)" in log,
          "1mm 비킨 볼트를 구멍 중심으로 정확히 옮김")
    check("조인트 1 개" in log, "관통 · 탭 구멍 중심이 줄 서서 조인트")
    check("Ø3.4 관통" in log and "Ø2.5 탭" in log, "지름은 달라도 됨")


def round_bolt(name, x, y, radius=1.5, z_low=-2.0, z_high=10.0, shift=0.0):
    """몸통 원통 (원 모서리 둘) 이 있는 볼트. shift 면 몸통 원의 중심이 x 로 그만큼 비킴."""
    component = bolt(name, x, y, z_low=z_low, z_high=z_high)
    body = component.Prototype.Bodies[0]
    face = hole_face(x + shift, y, z_low, z_high, radius=radius)
    body._faces.append(face)
    body._edges.extend(face.GetEdges())
    return component


def coaxial_model(b_shift=0.0, bolt_shift=0.0, nut=False):
    """Plate_A (관통 Ø3.4) 위 Plate_B (탭 Ø2.5, 너트면 관통 Ø3.4 + 아래 너트). b_shift: B 구멍 중심."""
    lower = plate("Plate_A", 0.0, 3.0)
    upper = plate("Plate_B", 3.0, 8.0)
    body = upper.Prototype.Bodies[0]
    body._no_holes = True
    radius = HOLE_RADIUS if nut else 1.25
    face = hole_face(b_shift, 0.0, 3.0, 8.0, radius=radius)
    body._faces.append(face)
    body._edges.extend(face.GetEdges())
    body._holes.append((b_shift, 0.0, radius))
    components = [lower, upper,
                  round_bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=11.0,
                             shift=bolt_shift)]
    if nut:
        components.append(plate("NUT_M3", 8.0, 10.4, x=(-3.0, 3.0), y=(-3.0, 3.0)))
    return components


def test_bolt_and_holes_share_one_axis(workdir):
    print("\n[12b-16] 볼트 중심 · A 구멍 · B 구멍 (탭 또는 너트면 관통) 이 한 축 위면 '중심 일치'"
          " - 축 · 구멍 지름 의심이 풀리고, 어긋나면 신뢰도 보통 (3.13)")
    CIRCLE_LENGTHS[0] = False
    CIRCLE_CENTERS[0] = True
    try:
        session, log = run(workdir, coaxial_model(), config={"joint_method": "A"})
        check("중심 일치: 볼트 축 - Plate_A Ø3.4 관통 - Plate_B Ø2.5 탭 (최대 0.00mm, 볼트 1 개)"
              in log and "중심 (볼트 축 · A 구멍 · B 구멍, 0.10mm 안): 일치 1" in log
              and "신뢰도: 높음 1" in log
              and re.search(r"TC001  Plate_A +<-> Plate_B +M3 x 1  [\d.]+ W/K  신뢰도 높음", log)
              and "중심 일치: 볼트 축" in (read_rows(workdir, "nx_bolt_scan_joints.csv")
                                        or [{}])[0].get("center", ""),
              "탭 체결: 세 중심 일치, 신뢰도 높음 (실제 %s)"
              % [line for line in log.splitlines() if "중심" in line][:3])
        session, log = run(workdir, coaxial_model(nut=True), config={"joint_method": "A"})
        check("중심 일치: 볼트 축 - Plate_A Ø3.4 관통 - Plate_B Ø3.4 관통" in log,
              "너트 체결: B 도 관통 구멍이지만 세 중심 일치 (실제 %s)"
              % [line for line in log.splitlines() if "중심" in line][:3])
        session, log = run(workdir, coaxial_model(b_shift=0.15),
                           config={"joint_method": "A"})
        check("중심 어긋남: 볼트 - Plate_B 0.15mm (coaxial_tolerance 0.10mm)" in log
              and "[보통] 볼트 · 구멍 중심이 어긋남: 볼트 - Plate_B 0.15mm" in log
              and re.search(r"TC001  Plate_A .* W/K  신뢰도 보통", log),
              "B 구멍 중심이 0.15mm 비키면 어긋남 · 신뢰도 보통 (실제 %s)"
              % [line for line in log.splitlines() if "중심" in line][:3])
        session, log = run(workdir, coaxial_model(b_shift=0.15),
                           config={"joint_method": "A", "coaxial_tolerance": 0.2})
        check("중심 일치: 볼트 축" in log and "(최대 0.15mm, 볼트 1 개)" in log,
              "coaxial_tolerance 0.2 면 일치")
    finally:
        CIRCLE_LENGTHS[0] = True
        CIRCLE_CENTERS[0] = False
    session, log = run(workdir, coaxial_model(), config={"joint_method": "A"})
    check("중심 일치" not in log and "중심 어긋남" not in log,
          "원 중심을 못 읽는 NX 면 중심 줄 없이 예전대로")


def test_scan_window_shows_only_the_summary(workdir):
    print("\n[12b-17] (3.15) 혼자 돌린 스캔은 창에 [요약] 만, 전체는 nx_bolt_scan_report.txt")
    previous = os.environ.get("NX_THERMAL_INFORMATION")
    os.environ["NX_THERMAL_INFORMATION"] = "summary"
    try:
        components = [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
                      bolt("BOLT_M3X10", 0.0, 0.0)]
        session, log = run(workdir, components)
    finally:
        if previous is None:
            os.environ.pop("NX_THERMAL_INFORMATION", None)
        else:
            os.environ["NX_THERMAL_INFORMATION"] = previous
    report = os.path.join(workdir, "nx_bolt_scan_report.txt")
    detail = io.open(report, encoding="utf-8").read() if os.path.isfile(report) else ""
    check("[요약]" in log and "  보고서 전체: %s" % report in log
          and "[3] 조인트 목록" not in log and "[1] 이 어셈블리에" not in log,
          "창: [요약] 과 보고서 자리만 (실제 %s)"
          % [line for line in log.splitlines() if line.startswith("[")][:6])
    check("[3] 조인트 목록" in detail and "[요약]" in detail and "결과 파일" in detail,
          "보고서 파일에 전부")


def socket_bolt(name, x, y, shift=0.0, z_low=-2.0, z_high=10.0, matrix=None,
                socket=1.5, depth=2.0):
    """
    육각 구멍(소켓)이 있는 볼트. 소켓 벽 여섯 개는 법선이 모두 축(Z)에 수직이다.
    머리 윗면 · 끝면은 원 모서리뿐이라 꼭짓점이 모자라 법선을 못 구하고,
    자리표(GetPosition)는 shift 만큼 옆을 가리킨다. 좌표계는 matrix.
    """
    corners = [(x + socket * math.cos(math.radians(60 * i)),
                y + socket * math.sin(math.radians(60 * i))) for i in range(6)]
    faces = []
    for i in range(6):
        (x0, y0), (x1, y1) = corners[i], corners[(i + 1) % 6]
        quad = [NXOpen.Vertex(x0, y0, z_high), NXOpen.Vertex(x1, y1, z_high),
                NXOpen.Vertex(x1, y1, z_high - depth),
                NXOpen.Vertex(x0, y0, z_high - depth)]
        faces.append(NXOpen.Face([NXOpen.Edge([quad[j], quad[(j + 1) % 4]])
                                  for j in range(4)], face_type=1))
    # 머리 · 몸통 옆면: 이음매 꼭짓점 둘 (한쪽에 치우침)
    seam = NXOpen.Face([NXOpen.Edge([NXOpen.Vertex(x + 2.8, y, z_high)]),
                        NXOpen.Edge([NXOpen.Vertex(x + 1.5, y, z_low)])],
                       face_type=2)
    faces.append(seam)
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (x - 2.8, y - 2.8, z_low, x + 2.8, y + 2.8, z_high)
    body._is_bolt = True
    body._extent = (x - 2.8, x + 2.8, y - 2.8, y + 2.8)
    body._slabs = [(z_low, z_high)]
    return Assemblies.Component(
        name, position=(NXOpen.Point3d(x + shift, y, z_low),
                        matrix if matrix is not None else NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def test_hex_socket_gives_the_exact_axis(workdir):
    print("\n[12b-7] 육각 소켓 벽으로 볼트 축의 방향과 위치를 정확히 구한다")
    c = s = math.sqrt(0.5)
    tilted = NXOpen.Matrix3x3(columns=((1.0, 0.0, 0.0), (0.0, c, s),
                                       (0.0, -s, c)))
    components = [plate("Plate_A", 0.0, 3.0), plate("Plate_B", 3.0, 8.0),
                  socket_bolt("SHCS_M3X12", 0.0, 0.0, shift=3.0, matrix=tilted)]
    session, log = run(workdir, components,
                       config={"joint_method": "A", "hole_center": False,
                               "axis_probe": False})
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and rows[0]["축"] == "육각 벽 6", "육각 벽 여섯으로 축을 정함 (좌표계는 틀림)")
    check(rows and rows[0]["x"] == "0.00" and rows[0]["위치 근거"] == "육각 벽 6",
          "자리표가 3mm 비켜 있어도 축 위치를 벽 꼭짓점 한가운데로")
    check("조인트 1 개" in log, "판 A-B 조인트를 찾음")

    session, log = run(workdir, [plate("Plate_A", 0.0, 3.0),
                                 plate("Plate_B", 3.0, 8.0),
                                 socket_bolt("SHCS_M3X12", 0.0, 0.0)],
                       config={"joint_method": "A"})
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and rows[0]["축"] == "육각 벽 6+좌표계:Z",
          "좌표계가 맞으면 그 축으로 정확히 맞춤")


def test_circle_centres_give_the_bolt_axis(workdir):
    print("\n[12b-8] 볼트 자신의 원 중심을 읽으면 그 선이 축이다")
    CIRCLE_CENTERS[0] = True
    try:
        body = solid("BOLT_M3X10", -2.0, 10.0, (-2.0, 2.0), (-2.0, 2.0))
        body._is_bolt = True
        head = NXOpen.Edge([NXOpen.Vertex(2.8, 0.0, 10.0)])
        tip = NXOpen.Edge([NXOpen.Vertex(1.5, 0.0, -2.0)])
        UF.ARCS[head.Tag] = ((0.0, 0.0, 10.0), 2.8)
        UF.ARCS[tip.Tag] = ((0.0, 0.0, -2.0), 1.5)
        body._faces.append(NXOpen.Face([head, tip], face_type=2))
        screw = Assemblies.Component(
            "BOLT_M3X10", position=(NXOpen.Point3d(3.0, 0.0, -2.0),
                                    NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("BOLT_M3X10", [body]))
        session, log = run(workdir, [plate("Plate_A", 0.0, 3.0),
                                     plate("Plate_B", 3.0, 8.0), screw],
                           config={"joint_method": "A"})
    finally:
        CIRCLE_CENTERS[0] = False
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and rows[0]["축"].startswith("원 중심"), "원 중심을 이은 선을 축으로")
    check(rows and rows[0]["x"] == "0.00", "자리표가 3mm 비켜 있어도 원 중심으로")
    check("조인트 1 개" in log, "조인트를 찾음")


def test_closed_edge_given_as_the_same_point_twice(workdir):
    print("\n[12b-9] 닫힌 원 모서리가 같은 점을 두 번 줘도 원으로 알아본다")
    CIRCLE_TWICE[0] = True
    try:
        session, log = run(workdir, [plate("Plate_A", 0.0, 3.0),
                                     plate("Plate_B", 3.0, 8.0),
                                     bolt("BOLT_M3X10", 0.0, 0.0)],
                           config={"joint_method": "A"})
    finally:
        CIRCLE_TWICE[0] = False
    check("원 모서리: 중심·반지름 0, 반지름만 4" in log,
          "원 네 개(구멍 둘 x 위아래)의 반지름을 읽음")
    check("조인트 1 개" in log, "조인트를 찾음")


def test_closed_edge_that_is_not_a_circle_is_skipped(workdir):
    print("\n[12b-10] 닫혀 있지만 원이 아닌 모서리(타원)는 원으로 치지 않는다")
    CIRCLE_CENTERS[0] = True
    try:
        upper = plate("Plate_B", 3.0, 8.0)
        # 탭 구멍 면이 곡면과 만나 닫힌 타원 경계가 하나 더 있다. 둘레를
        # 원으로 보면 반지름 9mm 짜리 가짜 원이 되어 구멍 면을 통째로 버린다.
        upper.Prototype.Bodies[0]._hole_ellipse = 9.0
        session, log = run(workdir, [plate("Plate_A", 0.0, 3.0), upper,
                                     bolt("BOLT_M3X10", 0.0, 0.0)],
                           config={"joint_method": "A"})
    finally:
        CIRCLE_CENTERS[0] = False
    check("원 모서리: 중심·반지름 4, 반지름만 0, 못 읽음 0, 원 아님 1 " in log,
          "UF 가 원이 아니라고 한 모서리를 따로 셈")
    check("조인트 1 개" in log, "타원 모서리가 있는 탭 구멍도 구멍 벽")


def test_centres_in_part_coordinates_are_moved_to_top(workdir):
    print("\n[12b-12] UF 가 원의 중심을 부품 좌표로 주면 top 좌표로 옮긴다")

    def model(shift):
        CIRCLE_LENGTHS[0] = False
        CIRCLE_CENTERS[0] = True
        try:
            upper = plate("Plate_B", 3.0, 8.0)       # 부품 원점 (0, 0, 5.5)
            components = [plate("Plate_A", 0.0, 3.0), upper,
                          bolt("BOLT_M3X10", 0.0, 0.0)]
            drill(components)
        finally:
            CIRCLE_LENGTHS[0] = True
            CIRCLE_CENTERS[0] = False
        hole = upper.Prototype.Bodies[0]._faces[-1]
        for edge in hole.GetEdges():
            center, ring = UF.ARCS[edge.Tag]
            UF.ARCS[edge.Tag] = (shift(center), ring)
        return components

    local = model(lambda c: (c[0], c[1], c[2] - 5.5))
    session, log = run(workdir, local, holes=False,
                       config={"joint_method": "A"})
    check("중심 검사 맞음 2, 옮김 2, 버림 0" in log,
          "Plate_B 의 원 중심 둘을 부품 좌표에서 top 좌표로 옮김")
    check("조인트 1 개" in log, "옮긴 중심으로 조인트")

    wrong = model(lambda c: (c[0] + 7.0, c[1], c[2]))
    session, log = run(workdir, wrong, holes=False,
                       config={"joint_method": "A"})
    check("중심 검사 맞음 2, 옮김 0, 버림 2" in log,
          "어디로도 안 맞는 중심은 버림")
    check("조인트 1 개" in log, "중심을 버려도 반지름으로 구멍 벽을 봄")


def test_face_limit_is_reported_in_the_summary(workdir):
    print("\n[12b-13] 면 한도에 걸려 못 본 면이 있으면 [요약] 에 부품 이름과 함께")
    session, log = run(workdir, [plate("Plate_A", 0.0, 3.0),
                                 plate("Plate_B", 3.0, 8.0),
                                 bolt("BOLT_M3X10", 0.0, 0.0)],
                       config={"joint_method": "A", "max_faces_per_part": 2})
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("면 한도(max_faces_per_part)에 걸려 일부 면을 못 본 부품" in summary
          and "Plate_B" in summary, "잘린 부품을 [요약] 에서 짚어 줌")
    session, log = run(workdir, [plate("Plate_A", 0.0, 3.0),
                                 plate("Plate_B", 3.0, 8.0),
                                 bolt("BOLT_M3X10", 0.0, 0.0)],
                       config={"joint_method": "A"})
    check("면 한도(max_faces_per_part)" not in log.split("[요약]")[-1],
          "기본 한도(20000)에서는 안 걸림")


def round_flange(name, z_low, z_high, inner, outer, x=0.0, y=0.0):
    """
    둥근 플랜지 (가운데 구멍). 모서리가 전부 원이라 꼭짓점이 한쪽(+X)에만 있다.
    UF 경계상자를 주지 않아 실제 NX 처럼 꼭짓점으로 상자를 구하면, 상자가
    x+inner ~ x+outer 로 치우쳐 가운데 볼트 축을 품지 못한다.
    """
    edges = {}
    for key, radius, z in (("top_in", inner, z_high), ("top_out", outer, z_high),
                           ("bot_in", inner, z_low), ("bot_out", outer, z_low)):
        edge = NXOpen.Edge([NXOpen.Vertex(x + radius, y, z)],
                           length=2.0 * math.pi * radius)
        UF.ARCS[edge.Tag] = ((x, y, z), radius)
        UF.ARC_AXES[edge.Tag] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        edges[key] = edge
    faces = [NXOpen.Face([edges["top_in"], edges["top_out"]], face_type=1),
             NXOpen.Face([edges["bot_in"], edges["bot_out"]], face_type=1),
             NXOpen.Face([edges["top_in"], edges["bot_in"]], face_type=2),
             NXOpen.Face([edges["top_out"], edges["bot_out"]], face_type=2)]
    body = NXOpen.Body(name, edges=list(edges.values()), faces=faces)
    UF.SOLIDS[body.Tag] = lambda point: (
        z_low <= point[2] <= z_high
        and inner <= math.hypot(point[0] - x, point[1] - y) <= outer)
    return Assemblies.Component(
        name, position=(NXOpen.Point3d(x, y, z_low), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def test_round_part_box_reaches_the_bolt(workdir):
    print("\n[12b-14] 꼭짓점 상자가 치우친 둥근 부품도 원까지 넓혀 후보로 본다")
    CIRCLE_CENTERS[0] = True
    try:
        components = [plate("Panel_A", 0.0, 3.0),
                      round_flange("Round_Flange", 3.0, 8.0, 1.7, 30.0),
                      bolt("BOLT_M3X10", 0.0, 0.0)]
        session, log = run(workdir, components, config={"joint_method": "A"})
    finally:
        CIRCLE_CENTERS[0] = False
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("상자를 원까지 넓힌 부품 1" in summary, "플랜지 상자를 원까지 넓힘")
    check("조인트 1 개" in log, "Panel_A - Round_Flange 조인트")


def test_sub_assembly_body_is_read(workdir):
    print("\n[12b-15] 자기 바디를 가진 하위 어셈블리(본체 + PEM 너트)의 본체도 읽는다")
    nut = plate("PEM_NUT_M3", 8.0, 9.0, x=(28.0, 32.0), y=(-2.0, 2.0))
    owner = Assemblies.Component(
        "Bracket_ASSY", position=(NXOpen.Point3d(0.0, 0.0, 5.5),
                                  NXOpen.Matrix3x3()),
        children=[nut],
        prototype=NXOpen.LoadedPart("Bracket_ASSY",
                                    [solid("Bracket_ASSY", 3.0, 8.0)]))
    session, log = run(workdir, [plate("Panel_A", 0.0, 3.0), owner,
                                 bolt("BOLT_M3X10", 0.0, 0.0)],
                       config={"joint_method": "A"})
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("본체 있는 하위 어셈블리 1" in summary, "본체를 부품으로 셈")
    check("조인트 1 개" in log, "Panel_A - Bracket_ASSY 조인트 (예전엔 본체를 못 읽음)")


def test_circles_centred_on_the_axis_decide_the_wall(workdir):
    print("\n[12b-11] 원의 중심이 축 위면 반경의 두 배까지 구멍 벽, 하나라도 "
          "벗어나면 아님")
    journal = load_journal()
    axis, point, radius = (0.0, 0.0, 1.0), (0.0, 0.0, 0.0), 4.5
    window, height = (-20.0, 20.0), 0.1

    def cylinder(ring, middle=(0.0, 0.0), extra=()):
        """z 0~5 의 원통 면. extra 는 (중심 x, y, 반지름) 원을 더 단다."""
        top = (middle[0] + ring, middle[1], 5.0)
        bottom = (middle[0] + ring, middle[1], 0.0)
        circles = [(top, ring, (middle[0], middle[1], 5.0)),
                   (bottom, ring, (middle[0], middle[1], 0.0))]
        points = [top, bottom]
        for x, y, other in extra:
            corner = (x + other, y, 5.0)
            circles.append((corner, other, (x, y, 5.0)))
            points.append(corner)
        return points, circles

    def verdict(points, circles):
        part = {"name": "P", "face_points": [points], "face_types": [2],
                "face_circles": [circles]}
        walls = journal.hole_walls(part, point, axis, radius, window, height)
        face = journal.face_index(part)[0]
        code = journal.judge_face(point, axis, radius, window, height, face)[0]
        return walls, code

    walls, code = verdict(*cylinder(6.0))
    check(walls and abs(walls[0][2] - 6.0) < 1e-6 and code == "wall",
          "축 위의 원 r6 (반경 4.5 보다 큼, 두 배 안) - 카운터보어 · 인서트 구멍")
    walls, code = verdict(*cylinder(10.0))
    check(walls == [] and code == "circle_big", "축 위의 원 r10 (두 배 넘음) - 뺌")
    walls, code = verdict(*cylinder(1.7, extra=[(10.5, 0.0, 1.7)]))
    check(walls == [] and code == "circle_off",
          "축 위 원과 10.5mm 옆 구멍의 원을 같이 가진 면 - 뺌")
    walls, code = verdict(*cylinder(1.7, middle=(0.4, 0.0)))
    check(walls and code == "wall", "중심이 0.4mm 비낀 관통 구멍 - 받음 (공차)")
    walls, code = verdict(*cylinder(1.7, middle=(1.5, 0.0)))
    check(walls == [] and code == "circle_off", "중심이 1.5mm 비낀 원 - 뺌")


def test_flat_faces_are_never_hole_walls(workdir):
    print("\n[12c] 평면은 구멍 벽이 아니다 (면 종류를 형상으로 배움)")
    journal = load_journal()
    journal.FACE_TYPE_TALLY.clear()
    journal.FACE_TYPE_TALLY.update({1: [40, 0], 2: [0, 0], 7: [3, 9]})
    learned = journal.learn_face_types()
    check(learned == ["1"], "거의 전부 평면으로 맞는 값(1)만 평면으로 배움")
    # 축이 기울면 와셔 윗면(둥근 평면, 꼭짓점 둘)이 높이를 가진 벽처럼 보인다
    ring_top = [(1.7, 0.0, 8.0), (3.5, 0.0, 8.0)]
    part = {"name": "WASHER", "face_points": [ring_top], "face_types": [1]}
    tilted = (math.sqrt(0.5), 0.0, math.sqrt(0.5))
    walls = journal.hole_walls(part, (0.0, 0.0, 8.0), tilted, 5.0,
                               (-20.0, 20.0), 0.1)
    check(walls == [], "평면인 와셔 윗면은 구멍 벽으로 안 봄")
    part = {"name": "WASHER", "face_points": [ring_top], "face_types": [None]}
    walls = journal.hole_walls(part, (0.0, 0.0, 8.0), tilted, 5.0,
                               (-20.0, 20.0), 0.1)
    check(walls != [], "(종류를 모르면 예전처럼 벽으로 보임 - 이것을 막으려는 것)")
    # 반쪽 원통은 귀퉁이 네 점이 한 평면 위라 원통 값(2)도 평면처럼 보인다
    journal.FACE_TYPE_TALLY.clear()
    journal.FACE_TYPE_TALLY.update({1: [2600, 20], 2: [538, 5], 3: [64, 610]})
    check(journal.learn_face_types() == ["1"],
          "숫자 값은 평면으로 맞은 면이 가장 많은 하나만 (원통 2 는 아님)")
    journal.FACE_TYPE_TALLY.clear()
    journal.FACE_TYPE_TALLY.update({"Planar": [5, 3], "Cylindrical": [40, 0]})
    check(journal.learn_face_types() == ["Planar"], "이름이 읽히면 이름으로")


def test_axis_read_from_shape_not_convention(workdir):
    print("\n[12a] 볼트 축을 부품 관례가 아니라 형상에서 읽는다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        sideways_bolt("BOLT_M3X10", 0.0, 0.0),
    ]
    session, log = run(workdir, components)
    check("조인트 1 개" in log, "축 관례가 달라도 조인트를 찾음")
    check("형상:" in log, "축을 top 좌표의 형상에서 정했다고 알려줌")
    check("축 방향 (top 좌표, 부호 무시): Z 1" in log, "축 방향을 top 좌표로 보여줌")

    # 예전처럼 Z 로 고정하고 형상 검증도 끄면 같은 볼트가 사라진다
    session, log = run(workdir, components,
                       config={"bolt_axis": "Z", "axis_probe": False})
    check("조인트를 만들지 못했습니다" in log or "조인트 1 개" not in log,
          "Z 로 고정하면 이 볼트는 빠짐 (자동이 필요한 이유)")

    # 축을 잘못 주어도 구멍이 줄 서는 방향으로 바로잡는다
    session, log = run(workdir, components, config={"bolt_axis": "Z"})
    check("조인트 1 개" in log, "잘못된 축도 구멍 정렬로 바로잡음")
    check("구멍이 더 잘 맞는 방향으로 바꿈 1" in log, "바꿨다고 알려줌")


def test_axis_auto_declines_when_unsure(workdir):
    print("\n[12b] 머리가 넓고 짧은 볼트도 형상에서 축을 정한다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        # 머리가 넓고 짧은 볼트: X 8mm, Z 10mm - 1.2배가 안 된다
        bolt("BOLT_M3X6", 0.0, 0.0, z_low=-1.0, z_high=9.0),
    ]
    session, log = run(workdir, components, config={"bolt_axis_ratio": 3.0})
    check("형상:" in log and "기본:Z" not in log,
          "좌표계 길이 비교에 기대지 않음")
    check("조인트 1 개" in log, "조인트가 나옴")


def test_failures_grouped_by_bolt_kind(workdir):
    print("\n[12c] 실패가 한 종류에 몰리면 그렇게 말해 준다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10_OK1", 0.0, 0.0),
        bolt("BOLT_M3X10_OK2", 10.0, 0.0),
        # 아무것도 없는 곳에 선 같은 이름의 볼트 두 개
        bolt("BOLT_M4X20_LOST", 800.0, 800.0),
        bolt("BOLT_M4X20_LOST", 900.0, 900.0),
    ]
    session, log = run(workdir, components)
    check("실패가 몰린 볼트 종류" in log, "종류별로 묶어서 보여줌")
    check("BOLT_M4X20_LOST" in log, "어느 종류인지 이름으로 알려줌")
    check("종류 전체가 실패했습니다" in log, "통째로 실패한 종류를 짚어 줌")
    check("부품 파일의 문제입니다" in log, "볼트 사정이 아니라고 알려줌")


def test_shim_is_bridged_not_a_joint_end(workdir):
    print("\n[13a] 심은 조인트의 끝이 되지 않고 건너뛴다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("SHIM_AL_0P5", 3.0, 3.5),      # 두 판 사이에 끼는 심
        plate("Panel_B", 3.5, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components)

    check("심 1" in log, "심으로 분류했다고 알려줌")
    check("조인트 1 개" in log, "A-심-B 가 조인트 하나")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        pairs = csv_pairs(joints)
        check(not any("SHIM_AL_0P5" in name for pair in pairs
                      for name in pair),
              "심이 조인트의 끝으로 들어가지 않음")
        check(("Panel_A", "Panel_B") in pairs, "양쪽 구조물끼리 이어짐")
        check(len(pairs) == 1, "A-심 · 심-B 는 만들지 않음")
        check("shim" in joints.splitlines()[0], "CSV 에 심 열이 있음")
        check("SHIM_AL_0P5" in joints, "어느 심이었는지 남김")
        check("0.50" in joints, "심 두께를 모델에서 잼")


def test_shim_resistance_is_added_in_series(workdir):
    print("\n[13b] 심이 끼면 볼트 저항에 심 저항을 더한다")
    bare = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, bare)
    check("0.26 W/K" in log, "심이 없으면 M3 표 값 그대로")

    shimmed = [
        plate("Panel_A", 0.0, 3.0),
        plate("SHIM_VESPEL", 3.0, 4.0),     # 1mm, 열전도율이 낮은 재질
        plate("Panel_B", 4.0, 9.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=12.0),
    ]
    session, log = run(workdir, shimmed)
    check("심 SHIM_VESPEL" in log, "어느 심을 썼는지 보여줌")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        row = joints.strip().splitlines()[1]
        columns = joints.splitlines()[0].split(",")
        cells = row.split(",")
        value = float(cells[columns.index("value")])
        check(value < 0.26, "심이 끼면 전도도가 낮아짐 (저항이 더해짐)")
        check(value > 0.0, "그래도 0 은 아님")
        check("R " in cells[columns.index("note")]
              or "R" in cells[columns.index("note")],
              "무엇을 근거로 계산했는지 note 에 남김")
        check("VESPEL" in cells[columns.index("note")], "재질을 이름에서 읽음")


def test_shim_resistance_can_be_given(workdir):
    print("\n[13c] 심 저항을 직접 지정할 수 있다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("SHIM_X", 3.0, 3.5),
        plate("Panel_B", 3.5, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    # 볼트 M3 = 0.26 W/K -> R 3.846. 심 저항 1.154 를 더하면 R 5, C 0.2
    session, log = run(workdir, components,
                       config={"shim_resistance": 1.1538})
    check("0.2 W/K" in log, "1/(1/0.26 + 1.1538) = 0.2 W/K")
    check("지정값" in log, "지정값을 썼다고 알려줌")


def test_bolts_csv_says_where_each_bolt_stopped(workdir):
    print("\n[13d] 볼트마다 어디서 멈췄는지 파일로 남긴다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10_OK", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        # 아무것도 없는 곳에 선 볼트
        bolt("BOLT_M3X10_LOST", 800.0, 800.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components)

    bolts = read_csv(workdir, "nx_bolt_scan_bolts.csv")
    check(bolts is not None, "볼트 CSV 가 만들어짐")
    if bolts:
        check("BOLT_M3X10_OK" in bolts and "BOLT_M3X10_LOST" in bolts,
              "볼트가 전부 들어감")
        check("사유" in bolts.splitlines()[0], "사유 열이 있음")
        lost = [line for line in bolts.splitlines() if "LOST" in line]
        check(lost and "구멍을 지나는 부품이 없음" in lost[0],
              "못 찾은 볼트에 사유가 적힘")
    check("조인트를 만들지 못한 볼트 1 / 2 개" in log, "몇 개가 빠졌는지 셈")


def test_near_miss_pairs_are_listed(workdir):
    print("\n[13e] 틈 때문에 버린 쌍을 이름과 함께 보여준다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 5.0, 9.0),        # 2mm 틈 - 허용치 밖
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=12.0),
    ]
    session, log = run(workdir, components, config={"max_contact_gap": 0.5})

    check("틈이 넓어 버린 쌍" in log, "버린 쌍을 따로 보여줌")
    check("Panel_A" in log and "Panel_B" in log, "어느 쌍인지 이름으로 알려줌")
    check("틈 2.00 mm" in log, "틈을 숫자로 알려줌")
    check("shim_keywords" in log, "심일 수 있다고 알려줌")

    checks = read_csv(workdir, "nx_bolt_scan_check.csv")
    check(checks is not None and "틈이 넓어 버림" in checks,
          "확인용 CSV 에도 들어감")


def test_weak_joints_are_held_back(workdir):
    print("\n[13f] 근거가 약한 조인트는 만들지 않고 사람에게 넘긴다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        # 규격을 못 읽는 볼트 - 값을 정할 근거가 없다
        bolt("FASTENER_UNKNOWN", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components)

    check("신뢰도" in log, "신뢰도를 매겨서 보여줌")
    check("낮음" in log, "근거가 약한 것을 낮음으로 봄")
    check("규격을 못 읽어" in log, "왜 약한지 이유를 말해 줌")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        lines = joints.strip().splitlines()
        columns = lines[0].split(",")
        check("confidence" in columns, "CSV 에 신뢰도 열이 있음")
        cells = lines[1].split(",")
        check(cells[columns.index("confidence")] == "낮음", "낮음으로 적힘")
        check(cells[columns.index("status")] == "확인필요",
              "낮음은 생성대상에서 빠짐")
        check(cells[columns.index("why")], "이유가 CSV 에도 남음")


def test_solid_joint_is_high_confidence(workdir):
    print("\n[13g] 근거가 뚜렷하면 높음으로 두어 그대로 만든다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components)
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        lines = joints.strip().splitlines()
        columns = lines[0].split(",")
        cells = lines[1].split(",")
        check(cells[columns.index("confidence")] == "높음", "높음으로 적힘")
        check(cells[columns.index("status")] == "미확인", "생성대상에 남음")
        check(not cells[columns.index("why")], "덧붙일 이유가 없음")


def test_shapeless_bolt_does_not_reach_across_the_model(workdir):
    print("\n[13h] 형상 없는 볼트가 모델 반대편까지 꿰지 않는다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        # 멀리 떨어진 또 다른 접촉 쌍
        plate("Far_A", 500.0, 503.0),
        plate("Far_B", 503.0, 508.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components)
    check("조인트 1 개" in log, "가까운 쌍만 조인트")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        pairs = csv_pairs(joints)
        check(not any("Far_A" in pair or "Far_B" in pair for pair in pairs),
              "500mm 떨어진 쌍은 이 볼트의 것이 아님")
        check(csv_pairs(joints, "bond") == set([("Far_A", "Far_B")]),
              "볼트 없이 맞닿은 먼 쌍은 본딩 조인트")


def test_journal_sweeps_settings_by_itself(workdir):
    print("\n[13i] 저널이 스스로 설정을 훑어 표로 보여준다")
    components = [
        harness_plate_pair()[0], harness_plate_pair()[1],
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components,
                       config={"sweep": [["max_contact_gap", [0.2, 1.0, 4.0]]]})

    check("[6] 스스로 맞춰 보기" in log, "표가 나옴")
    check("max_contact_gap" in log, "무엇을 훑었는지 나옴")
    check("<- 지금" in log, "지금 쓰는 값을 표시함")
    check("참고일 뿐입니다" in log, "이 표가 결과가 아니라고 못 박음")

    # 시험 삼아 돌린 것이 [3] 이나 bolts.csv 를 덮지 않아야 한다
    check("조인트 1 개" in log, "본 결과는 그대로")
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv")
    check(rows is not None, "볼트 CSV 가 남음")
    if rows:
        row = [item for item in rows if item["이름"] == "BOLT_M3X10"]
        check(bool(row), "그 볼트가 CSV 에 있음")
        if row:
            check(row[0]["조인트"] == "1", "시험 삼아 돌린 값이 덮어쓰지 않았음")
            check(not row[0]["사유"], "실패 사유가 남지 않았음")


def test_sweep_can_be_switched_off(workdir):
    print("\n[13j] 표가 필요 없으면 끌 수 있다")
    components = [
        harness_plate_pair()[0], harness_plate_pair()[1],
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("[6] 스스로 맞춰 보기" not in log, "표를 만들지 않음")
    check("조인트 1 개" in log, "판정은 그대로")


def test_journal_scores_itself_against_known_joints(workdir):
    print("\n[13k] 알고 있는 조인트로 저널이 스스로 채점한다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        plate("Lonely_Rib", 40.0, 43.0, x=(200.0, 250.0)),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={
        "sweep": False,
        "known_joints": [["Panel_A", "Panel_B"],
                         ["Panel_A", "Lonely_Rib"],
                         ["Ghost_Part", "Panel_B"]]})

    check("[7] 알고 계신 조인트와 대조" in log, "채점 절이 나옴")
    check("찾음 1 / 2" in log, "찾은 개수를 셈")
    check("못 찾은 조인트 1 개" in log, "못 찾은 것을 짚음")
    check("Lonely_Rib" in log.split("[7]")[1], "어느 조인트인지 이름으로")
    check("볼트가 없" in log.split("[7]")[1]
          or "면을 못 읽" in log.split("[7]")[1]
          or "한쪽만 지난" in log.split("[7]")[1],
          "왜 못 찾았는지 이유를 말해 줌")
    check("Ghost_Part" in log and "어셈블리에 없음" in log,
          "이름이 틀린 줄은 따로 알려줌")


def test_known_joint_names_need_not_match_exactly(workdir):
    print("\n[13l] 부품 이름을 정확히 적지 않아도 맞춰 준다")
    components = [
        plate("Bracket_A_REV3", 0.0, 3.0),
        plate("Panel_Top_ASSY", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={
        "sweep": False, "known_joints": [["Bracket_A", "Panel_Top"]]})
    check("찾음 1 / 1" in log, "줄인 이름으로도 맞춤")
    check("모두 찾았습니다" in log, "다 찾았다고 알려줌")


def test_ambiguous_known_name_is_refused(workdir):
    print("\n[13m] 이름이 여러 부품에 걸리면 억지로 맞추지 않는다")
    components = [
        plate("Panel_Top_A", 0.0, 3.0),
        plate("Panel_Top_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={
        "sweep": False, "known_joints": [["Panel", "Panel_Top_B"]]})
    check("여러 부품에 걸림" in log, "애매하다고 말함")
    check("찾음" not in log.split("[7]")[1].split("대조하지")[0]
          or "1 / 0" not in log, "찾았다고 우기지 않음")


def test_misplaced_bolt_is_moved_onto_its_shape(workdir):
    print("\n[13n] 자리표가 어긋난 볼트는 형상 한가운데로 옮긴다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        # 형상은 (0,0) 에 있는데 자리표는 400mm 옆 - 판 바깥
        misplaced_bolt("BOLT_M3X10", 0.0, 0.0, 400.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    check("조인트 1 개" in log, "형상 자리에서 조인트를 찾음")
    check("형상으로 다시 잡음 1" in log, "옮긴 볼트를 셈")
    check("어긋난 볼트가 1 개" in log, "얼마나 어긋났는지 알려줌")

    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv")
    if rows:
        check(rows[0]["위치 근거"] == "형상", "CSV 에 위치 근거가 남음")
        check(float(rows[0]["자리표 어긋남"]) > 390.0, "어긋난 거리가 남음")


def test_correct_position_is_kept(workdir):
    print("\n[13o] 자리표가 맞으면 그대로 쓴다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("자리표 그대로 1, 형상으로 다시 잡음 0" in log,
          "맞는 자리표는 건드리지 않음")


def test_duplicate_parts_are_not_a_joint(workdir):
    print("\n[13p] 같은 자리에 겹친 두 부품은 조인트가 아니다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        plate("Panel_B_COPY", 3.0, 8.0),     # 같은 자리의 사본
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        pairs = csv_pairs(joints)
        check(("Panel_B", "Panel_B_COPY") not in pairs,
              "사본과 원본 사이에 조인트를 만들지 않음")
        check(("Panel_A", "Panel_B") in pairs, "진짜 접촉은 남음")
    check("같은 자리에 두 부품이 있어" in log, "겹친 쌍을 따로 알려줌")
    check("Panel_B_COPY" in log.split("같은 자리에 두 부품이 있어")[1][:400],
          "어느 부품인지 이름으로")


def test_stack_is_not_mistaken_for_duplicates(workdir):
    print("\n[13q] 쌓인 판은 겹침으로 오인하지 않는다")
    components = [
        plate("Plate_A", 0.0, 3.0),
        plate("Plate_B", 3.0, 6.0),          # 두께가 같은 판
        plate("Plate_C", 6.0, 9.0),
        bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=11.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("조인트 2 개" in log, "A-B, B-C 둘 다 조인트")
    check("같은 자리에 두 부품이 있어" not in log, "겹침이라고 하지 않음")


def test_round_shim_found_in_the_gap(workdir):
    print("\n[13r] 면이 안 읽히는 둥근 심도 틈에서 찾아 잇는다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        ring_shim("Shim PCIMRS3-5 Misumi", 3.0, 4.5),   # 1.5mm - 허용치 밖
        plate("Panel_B", 4.5, 8.0),
        bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    check("조인트 1 개" in log, "심을 사이에 둔 A-B 가 조인트")
    check("심 Shim PCIMRS3-5" in log, "심이 들어갔다고 알려줌")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    if rows:
        check(rows[0]["shim_mm"] == "1.50", "틈을 심 두께로 봄")
        check(float(rows[0]["value"]) < 0.26, "심 저항이 더해짐")


def test_gap_without_shim_is_still_rejected(workdir):
    print("\n[13s] 심이 없는 틈은 여전히 떨어진 것으로 본다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 4.5, 8.0),          # 1.5mm 틈, 심 없음
        ring_shim("Shim PCIMRS3-5 Misumi", 3.0, 4.5, x=300.0),  # 딴 곳의 심
        bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("조인트를 만들지 못했습니다" in log, "딴 곳의 심으로 잇지 않음")


def test_lonely_bolt_says_what_it_sits_next_to(workdir):
    print("\n[13t] 아무것도 못 만난 볼트는 옆에 무엇이 있는지 알려준다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        bodiless("CONNECTOR_J1", 500.0, 500.0, 0.0),
        bolt("BOLT_M2X6", 502.0, 500.0, z_low=-2.0, z_high=4.0),
        bolt("BOLT_M2X6", 498.0, 500.0, z_low=-2.0, z_high=4.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    check("아무 부품도 못 만난 볼트 2 개" in log, "몇 개인지 셈")
    section = log.split("아무 부품도 못 만난 볼트")[1][:600]
    check("CONNECTOR_J1" in section, "바로 옆 부품 이름을 알려줌")
    check("형상 없음" in section, "그 부품에 형상이 없다고 알려줌")
    check("볼트  2 개" in section, "그 옆에 볼트가 몇 개인지")


def test_many_faces_do_not_lower_confidence(workdir):
    print("\n[13u] 면이 많은 부품이라고 신뢰도를 깎지 않는다")
    components = [
        pocketed_plate("Panel_A", 0.0, 3.0, pockets=6),
        pocketed_plate("Panel_B", 3.0, 8.0, pockets=6),
        bolt("BOLT_M3X10", -48.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    # 면 개수는 평면 방식이 세는 것이다 (구멍 방식은 면을 세지 않는다)
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "plane"})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    check(rows and rows[0]["confidence"] == "높음",
          "두 부품만 지나면 면이 많아도 높음")
    bolts_rows = read_rows(workdir, "nx_bolt_scan_bolts.csv")
    if bolts_rows:
        check(int(bolts_rows[0]["면 교차"]) > 8,
              "실제로 면은 8 개 넘게 지남 (예전 규칙이면 깎였을 것)")


def test_part_with_size_in_name_is_not_a_bolt(workdir):
    print("\n[13v] 이름에 규격만 있는 부품은 볼트가 아니다 (BRACKET NO.4)")
    components = [
        plate("BRACKET NO.4", 0.0, 3.0),       # 예전에는 #4 볼트로 봤다
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    check("조인트 1 개" in log, "브래킷-패널 조인트가 나옴")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    if rows:
        pair = set([rows[0]["primary"], rows[0]["secondary"]])
        check(pair == set(["BRACKET NO.4", "Panel_Top"]),
              "브래킷이 조인트의 한쪽이 됨")
        check(rows[0]["size"] == "M3", "값은 진짜 볼트(M3)에서 옴")
    check("이름에 규격만 있고 볼트 표시가 없음 1" in log, "볼트로 안 봤다고 알려줌")
    section = log.split("볼트로 보지 않은 것")
    check(len(section) > 1 and "BRACKET NO.4" in section[1][:300],
          "어느 부품인지 이름으로")


def test_bracket_as_bolt_made_fake_joints(workdir):
    print("\n[13w] 브래킷을 볼트로 보면 생기던 가짜 조인트가 없다")
    # 브래킷 옆에 서로 닿은 두 판이 있다. 브래킷을 볼트로 보면 그 '축' 이
    # 두 판을 꿰어 볼트도 없는 판-판 조인트가 생겼다.
    components = [
        component_with("PANEL #2", solid("PANEL #2", -20.0, 20.0,
                                         (-3.0, 3.0), (-3.0, 3.0)), 0.0),
        plate("Side_A", 0.0, 3.0, x=(-50.0, 50.0)),
        plate("Side_B", 3.0, 8.0, x=(-50.0, 50.0)),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints and len(joints.splitlines()) > 1 \
        else set()
    check(("Side_A", "Side_B") not in pairs, "볼트 없는 판-판 볼트 조인트를 안 만듦")
    check("볼트를 하나도 찾지 못했습니다" in log, "볼트가 없다고 정직하게 말함")
    bonds = csv_pairs(joints, "bond") if joints else set()
    check(("Side_A", "Side_B") in bonds,
          "볼트 없이 맞닿은 두 판은 본딩 조인트 (실제 %s)" % sorted(bonds))


def test_wide_part_named_screw_is_not_a_bolt(workdir):
    print("\n[13x] 이름이 SCREW 여도 모양이 넓으면 볼트가 아니다")
    components = [
        plate("SCREW_COVER", 0.0, 3.0),          # 100x100 판
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("모양이 너무 넓음 1" in log, "넓어서 뺐다고 알려줌")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    if rows:
        check(set([rows[0]["primary"], rows[0]["secondary"]])
              == set(["SCREW_COVER", "Panel_Top"]),
              "커버는 조인트의 한쪽이 됨")


def test_misumi_inch_screw(workdir):
    print("\n[13y] Misumi 인치 접시머리 볼트 (CSHCS-ST-UNCNO.4-3/8)")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("CSHCS-ST-UNCNO_4-3-8_203", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("#4 (2.84mm)" in log, "인치 규격을 mm 와 같이 보여줌")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    if rows:
        check(abs(float(rows[0]["value"]) - 0.2520) < 0.001,
              "2.84mm 를 M2-M3 사이로 보간 = 0.252 W/K")
        check("인치 #4 = 2.84mm" in rows[0]["note"],
              "인치를 mm 로 바꿔 보간했다고 남김")


def test_suppressed_part_is_not_in_the_design(workdir):
    print("\n[13z] 억제된 부품은 설계에 없는 것으로 본다")
    # 설계 변경: 옛 Panel_B 를 억제하고 새 것을 같은 자리에 넣었다.
    old = plate("Panel_B_OLD", 3.0, 8.0)
    old.IsSuppressed = True
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        old,
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(pairs == set([("Panel_A", "Panel_B")]), "살아 있는 A-B 하나만")
    check(not any("Panel_B_OLD" in pair for pair in pairs),
          "억제된 옛 버전과 조인트를 안 만듦")
    check("억제된 부품 1 개는" in log, "뺐다고 알려줌")
    block = log.split("억제된 부품")[1][:200] if "억제된 부품" in log else ""
    check("- Panel_B_OLD" in block, "무엇을 뺐는지 이름으로")


def test_suppressed_subassembly_drops_everything_under_it(workdir):
    print("\n[13za] 억제된 하위 어셈블리는 그 아래가 전부 빠진다")
    inner_a = plate("Cover_A", 8.0, 10.0)
    inner_b = plate("Cover_B", 10.0, 12.0)
    sub = Assemblies.Component("COVER_ASSY", children=[inner_a, inner_b],
                               prototype=NXOpen.LoadedPart("COVER_ASSY", []))
    sub.IsSuppressed = True
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        sub,
        bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0, z_high=14.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(pairs == set([("Panel_A", "Panel_B")]), "커버 쪽 조인트가 없음")


def test_empty_reference_set_is_left_out(workdir):
    print("\n[13zb] 참조 세트가 Empty 인 부품은 뺀다")
    hidden = plate("Panel_B_REF", 3.0, 8.0)
    hidden.ReferenceSet = "Empty"
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        hidden,
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(not any("Panel_B_REF" in pair for pair in pairs), "Empty 부품은 끝이 아님")
    check("참조 세트가 Empty 인 부품 1 개는" in log, "뺐다고 알려줌")


def test_every_joint_shows_its_evidence(workdir):
    print("\n[13zc] 조인트마다 근거(볼트 축 위의 순서)를 보여준다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    section = log.split("[3] 조인트 목록")[1].split("[4]")[0]
    check("근거 BOLT_M3X10:" in section, "어느 볼트가 만들었는지")
    check("볼트 0.0~12.0" in section, "볼트가 축 위 어디까지인지")
    # 위치는 볼트 자신의 원점(z=-2)에서 잰다: A 0~3 -> 2~5, B 3~8 -> 5~10
    check("Panel_A 2.0~5.0" in section and "Panel_B 5.0~10.0" in section,
          "부품이 축 위 어디에 있는지 (A 끝 = B 시작)")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv")
    check(rows and "BOLT_M3X10:" in rows[0]["evidence"], "CSV 에도 남김")
    bolts_rows = read_rows(workdir, "nx_bolt_scan_bolts.csv")
    check(bolts_rows and "Panel_A" in bolts_rows[0]["축 위 순서"],
          "볼트 CSV 에도 축 위 순서")


def u_channel(name, levels):
    """
    평면이 여러 높이에 있는 한 부품 (U 채널 · 클레비스).
    levels 의 각 높이에 면이 하나씩 있다. 두 플랜지 사이가 비어 있다.
    """
    faces = [rect_face(z) for z in levels]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (-50.0, -50.0, min(levels), 50.0, 50.0, max(levels))
    body._extent = (-50.0, 50.0, -50.0, 50.0)
    ordered = sorted(levels)
    body._slabs = list(zip(ordered[0::2], ordered[1::2]))   # 플랜지마다
    return component_with(name, body, (min(levels) + max(levels)) / 2)


def test_old_and_new_versions_are_not_a_joint(workdir):
    print("\n[13zd] 구버전 [1.0] 과 신버전 [1.1] 이 같은 자리에 있으면 신버전만")
    components = [
        plate("Base", 0.0, 3.0),
        plate("Panel [1.0]", 3.0, 6.0),      # 구버전 3mm
        plate("Panel [1.1]", 3.0, 7.0),      # 신버전 4mm - 면 하나만 공유
        bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=9.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})

    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows)
    check(pairs == set([("Base", "Panel [1.1]")]), "신버전과의 조인트 하나만")
    check(rows and rows[0]["confidence"] == "높음", "헷갈릴 것이 없으니 높음")
    check("구버전 · 중복으로 보고 뺀 부품 1 개" in log, "뺐다고 알려줌")
    check("Panel [1.0]" in log.split("구버전 · 중복으로 보고 뺀")[1][:200]
          if "구버전 · 중복으로 보고 뺀" in log else False, "무엇을 뺐는지")


def test_versions_elsewhere_are_left_alone(workdir):
    print("\n[13zd-2] 버전이 달라도 다른 자리에 있으면 둘 다 쓴다")
    components = [
        plate("Base", 0.0, 3.0, x=(-50.0, 250.0)),
        plate("Panel [1.0]", 3.0, 6.0),
        plate("Panel [1.1]", 3.0, 6.0, x=(150.0, 250.0)),   # 다른 자리
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=8.0),
        bolt("BOLT_M3X10", 200.0, 0.0, z_low=-2.0, z_high=8.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows)
    check(("Base", "Panel [1.0]") in pairs and ("Base", "Panel [1.1]") in pairs,
          "겹치지 않으면 버전만 보고 빼지 않음")


def test_same_place_without_version_names_is_flagged(workdir):
    print("\n[13zd-3] 이름으로 신구를 알 수 없으면 고르지 않고 둘 다 낮음")
    components = [
        plate("Base", 0.0, 3.0),
        plate("Panel_Old", 3.0, 6.0),
        plate("Panel_New", 3.0, 7.0),
        bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=9.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    rivals = [r for r in rows if "Base" in (r["primary"], r["secondary"])]
    check(len(rivals) == 2, "둘 다와 이어짐 (어느 쪽인지 모름)")
    check(all(r["confidence"] == "낮음" for r in rivals), "둘 다 낮음")
    check("구버전을 억제하지 않았거나" in log, "무엇을 하면 되는지 알려줌")
    check("3.0mm 겹침" in log, "얼마나 파고들었는지 알려줌")


def test_part_inserted_twice_is_used_once(workdir):
    print("\n[13zd-4] 같은 부품을 같은 자리에 두 번 넣었으면 하나만 쓴다")
    components = [
        plate("Base", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        plate("Panel_B", 3.0, 8.0),              # 실수로 두 번
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(len(rows) == 1 and rows[0]["confidence"] == "높음", "조인트 하나, 높음")
    check("두 번 넣음" in log, "두 번 들어갔다고 알려줌")


def test_suppressing_the_old_version_resolves_it(workdir):
    print("\n[13ze] 구버전을 억제하면 저절로 풀린다")
    old = plate("Panel [1.0]", 3.0, 6.0)
    old.IsSuppressed = True
    components = [
        plate("Base", 0.0, 3.0),
        old,
        plate("Panel [1.1]", 3.0, 7.0),
        bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=9.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(len(rows) == 1 and rows[0]["confidence"] == "높음",
          "Base-[1.1] 하나, 높음")


def test_u_channel_sandwich_is_a_real_joint(workdir):
    print("\n[13zf] U 채널이 판을 감싸 쥔 것은 겹침이 아니다")
    components = [
        u_channel("Clevis", [-2.0, 0.0, 3.0, 5.0]),   # 플랜지 -2~0, 3~5
        plate("Tab", 0.0, 3.0),                        # 두 플랜지 사이
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-4.0, z_high=7.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows)
    check(("Clevis", "Tab") in pairs, "클레비스-탭 조인트")
    check("같은 자리에 두 부품이 있어" not in log, "겹침으로 오인하지 않음")


def test_small_cad_interference_is_tolerated(workdir):
    print("\n[13zg] CAD 의 작은 간섭(0.1mm)은 맞닿음으로 본다")
    components = [
        plate("Panel_A", 0.0, 3.1),          # 0.1mm 파고듦
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("조인트 1 개" in log, "조인트로 봄")
    check("같은 자리에 두 부품이 있어" not in log, "겹침이라 하지 않음")


def test_part_beside_the_bolt_without_a_hole_is_not_clamped(workdir):
    print("\n[H1] 볼트 옆에 있어도 구멍이 없는 부품은 조이지 않는다")
    # 창틀 모양 프레임. 윗면은 Panel_B 아랫면과 같은 높이이고, 그 면의
    # 테두리 상자는 볼트 자리를 덮는다. 하지만 볼트는 창 안쪽을 지나서
    # 프레임에는 구멍이 없다. 예전 방식은 이것을 조인트로 만들었다.
    frame = plate("Frame_Window", 8.0, 12.0)
    frame.Prototype.Bodies[0]._no_holes = True
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        frame,
        bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0, z_high=14.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows
                if r.get("kind") != "bond")
    check(pairs == set([("Panel_A", "Panel_B")]), "구멍이 있는 A-B 만 볼트 조인트")
    check("판정 방식 : 구멍" in log, "구멍 방식으로 판정했다고 알림")

    # 비교: 예전 방식(평면)은 프레임을 끌어들였다
    session, log = run(workdir, [plate("Panel_A", 0.0, 3.0),
                                 plate("Panel_B", 3.0, 8.0),
                                 plate("Frame_Window", 8.0, 12.0),
                                 bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0,
                                      z_high=14.0)],
                       config={"sweep": False, "joint_method": "plane"},
                       holes=False)
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows)
    check(("Frame_Window", "Panel_B") in pairs,
          "평면 방식은 구멍 없는 프레임과 조인트를 만듦 (이번 재작성의 이유)")


def test_hole_walls_place_parts_on_the_axis(workdir):
    print("\n[H2] 구멍 벽의 높이로 부품의 자리를 잡는다")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        plate("Panel_C", 8.0, 10.0),
        bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0, z_high=12.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    pairs = set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows)
    check(pairs == set([("Panel_A", "Panel_B"), ("Panel_B", "Panel_C")]),
          "이웃끼리만 (A-C 는 아님)")
    evidence = [r["evidence"] for r in rows if r["primary"] == "Panel_A"]
    check(evidence and "Panel_A 2.0~5.0" in evidence[0]
          and "Panel_B 5.0~10.0" in evidence[0], "근거에 구멍 벽 구간이 나옴")


def test_part_beyond_the_bolt_tip_is_not_clamped(workdir):
    print("\n[H3] 볼트 끝 너머에 있는 부품은 조이지 않는다")
    far = plate("Far_Plate", 30.0, 33.0)
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        far,
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(not any("Far_Plate" in (r["primary"], r["secondary"]) for r in rows),
          "볼트 끝 너머 부품은 끝이 아님")


def test_no_readable_holes_falls_back_and_holds_everything(workdir):
    print("\n[H4] 구멍을 못 읽으면 예전 방식으로 물러나되 전부 낮음")
    components = [
        plate("Panel_A", 0.0, 3.0),
        plate("Panel_B", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False},
                       holes=False)
    check("구멍을 거의 못 읽어서 물러남" in log, "물러났다고 알림")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(rows and all(r["confidence"] == "낮음" for r in rows),
          "평면 방식 결과는 전부 낮음")
    check(rows and all(r["status"] == "확인필요" for r in rows),
          "자동으로 만들지 않음")


def test_one_sided_bolt_explains_itself(workdir):
    print("\n[H5] 한쪽 부품의 구멍만 지난 볼트는 그렇게 말한다")
    unloaded_side = plate("Panel_B", 3.0, 8.0)
    unloaded_side.Prototype.Bodies[0]._no_holes = True
    components = [
        plate("Panel_A", 0.0, 3.0),
        unloaded_side,
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        bolt("BOLT_M3X10", 20.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("한 부품의 구멍만 지남" in log, "무엇이 모자랐는지 말함")


def run_with_raw_config(workdir, components, raw):
    """메모장으로 고친 것처럼, 설정 파일을 바이트 그대로 써 두고 실행한다."""
    drill(components)
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "wb") as fh:
        fh.write(raw)
    session, part = make_session(workdir, components)
    load_journal().main()
    return "\n".join(session.ListingWindow.lines)


def two_plates():
    return [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
            bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]


def test_notepad_bom_is_read(workdir):
    print("\n[N1] 메모장이 붙인 BOM 이 있어도 읽는다")
    body = (u'{"output_dir": %s, "sweep": false,\n'
            u' "known_joints": [["Panel_A", "Panel_B"]]}'
            % json.dumps(workdir))
    log = run_with_raw_config(workdir, two_plates(),
                              b"\xef\xbb\xbf" + body.encode("utf-8"))
    check("[멈춤]" not in log, "멈추지 않음")
    check("정답지  : 1 쌍" in log, "정답지를 읽었다고 알림")


def test_korean_saved_as_ansi_is_read(workdir):
    print("\n[N2] 한글을 ANSI(CP949) 로 저장해도 읽는다")
    components = [plate(u"브래킷_A", 0.0, 3.0), plate(u"패널_B", 3.0, 8.0),
                  bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    body = (u'{"output_dir": %s, "sweep": false,\n'
            u' "known_joints": [["브래킷_A", "패널_B"]]}' % json.dumps(workdir))
    log = run_with_raw_config(workdir, components, body.encode("cp949"))
    check("[멈춤]" not in log, "멈추지 않음")
    check(u"찾음 1 / 1" in log, "한글 이름 정답지로 채점함")


def test_missing_comma_is_repaired(workdir):
    print("\n[N3] 쌍 사이 쉼표가 빠지면 고쳐서 읽고 몇 번째 줄인지 알려준다")
    body = (u'{"output_dir": %s,\n'
            u'  "known_joints": [\n'
            u'    ["Panel_A", "Panel_B"]\n'
            u'    ["Panel_B", "Frame"]\n'
            u'  ]\n'
            u'}' % json.dumps(workdir))
    log = run_with_raw_config(workdir, two_plates(), body.encode("utf-8"))
    check("[멈춤]" not in log, "멈추지 않음")
    check("3 번째 줄: 빠진 쉼표를 넣음" in log, "어디를 고쳤는지 알려줌")
    check("정답지  : 2 쌍" in log, "정답지를 다 읽음")


def test_trailing_comma_is_repaired(workdir):
    print("\n[N3a] 마지막 쌍 뒤에 남은 쉼표는 빼고 읽는다 (가장 흔한 실수)")
    body = (u'{"output_dir": %s,\n'
            u'  "known_joints": [\n'
            u'    ["Panel_A", "Panel_B"],\n'
            u'    ["Panel_B", "Frame"],\n'
            u'  ],\n'
            u'  "sweep": false,\n'
            u'}' % json.dumps(workdir))
    log = run_with_raw_config(workdir, two_plates(), body.encode("utf-8"))
    check("[멈춤]" not in log, "멈추지 않음")
    check("4 번째 줄 끝: 마지막 쌍 뒤 쉼표를 뺌" in log, "어디를 고쳤는지 알려줌")
    check("정답지  : 2 쌍" in log, "정답지를 다 읽음")
    check("파일은 그대로" in log, "파일은 건드리지 않았다고 알려줌")


def test_windows_path_backslash_is_repaired(workdir):
    print("\n[N3b] 윈도 경로의 역슬래시(E:\\work)도 읽는다")
    body = (u'{"output_dir": %s,\n'
            u'  "memo": "E:\\work\\model",\n'
            u'  "known_joints": [["Panel_A", "Panel_B"]]\n'
            u'}' % json.dumps(workdir)).replace(u"\\\\", u"\\")
    log = run_with_raw_config(workdir, two_plates(), body.encode("utf-8"))
    check("[멈춤]" not in log, "멈추지 않음")
    check("역슬래시" in log, "고쳤다고 알려줌")


def test_really_broken_file_still_stops(workdir):
    print("\n[N3c] 뜻을 알 수 없게 깨진 파일은 여전히 멈추고 줄을 보여준다")
    body = (u'{"output_dir": %s,\n'
            u'  "known_joints": [["Panel_A" "Panel_B"]]\n'
            u'}' % json.dumps(workdir))
    log = run_with_raw_config(workdir, two_plates(), body.encode("utf-8"))
    check("[멈춤] 설정 파일을 읽지 못해 실행하지 않았습니다" in log, "멈춤")
    check("2 번째 줄" in log, "몇 번째 줄인지 알려줌")
    check("쉼표가 빠짐" in log, "흔한 원인을 알려줌")
    check("[3] 조인트 목록" not in log, "정답지 없이 돌지 않음")


def test_pasted_after_the_last_brace_stops(workdir):
    print("\n[N4] 파일 맨 끝 } 뒤에 붙이면 멈추고 어디에 넣을지 알려준다")
    body = (u'{"output_dir": %s, "known_joints": []}\n'
            u'"known_joints": [["Panel_A", "Panel_B"]]\n' % json.dumps(workdir))
    log = run_with_raw_config(workdir, two_plates(), body.encode("utf-8"))
    check("[멈춤]" in log, "멈춤")
    check("이미 있는 줄의 [] 안에" in log, "어디에 넣어야 하는지 알려줌")


def test_answer_sheet_by_file_name(workdir):
    print("\n[K1] 정답지를 부품 파일 이름으로 적어도 맞춘다")
    bracket = plate("2430010_BRKT", 0.0, 3.0)
    bracket.DisplayName = "Bracket_A"            # 내비게이터 표시 이름은 다르다
    panel = plate("2430011_PANEL", 3.0, 8.0)
    panel.DisplayName = "Panel_Top"
    components = [bracket, panel,
                  bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    session, log = run(workdir, components, config={
        "sweep": False, "known_joints": [["2430010_BRKT", "2430011_PANEL"]]})
    check("찾음 1 / 1" in log, "파일 이름으로 채점됨")


def test_answer_sheet_without_version_tail(workdir):
    print("\n[K1a] 정답지 'STS_Cover1' 은 모델의 'STS_Cover1 [1.0]' 과 같다")
    components = [plate("STS_Cover1 [1.0]", 0.0, 3.0),
                  plate("Base_Plate [2.1]", 3.0, 8.0),
                  bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    session, log = run(workdir, components, config={
        "sweep": False, "known_joints": [["STS_Cover1", "Base_Plate"]]})
    check("찾음 1 / 1" in log, "버전 꼬리 없이 적은 정답지로 채점됨")


def test_answer_sheet_matches_either_version(workdir):
    print("\n[K1b] 두 버전이 다 있어도 정답지 이름은 맞는다 (거절하지 않음)")
    components = [plate("Base", 0.0, 3.0),
                  plate("Cover [1.0]", 3.0, 6.0),
                  plate("Cover [1.1]", 3.0, 7.0),
                  bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=9.0)]
    session, log = run(workdir, components, config={
        "sweep": False, "known_joints": [["Cover", "Base"]]})
    check("여러 부품에 걸림" not in log, "여러 개라고 거절하지 않음")
    check("찾음 1 / 1" in log, "신버전과의 조인트로 채점됨")


def test_unmatched_name_gets_suggestions(workdir):
    print("\n[K2] 못 맞춘 이름에는 비슷한 이름을 보여준다")
    components = [plate("Bracket_Main_A", 0.0, 3.0),
                  plate("Panel_Top", 3.0, 8.0),
                  bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    session, log = run(workdir, components, config={
        "sweep": False, "known_joints": [["Brakcet_Main_A", "Panel_Top"]]})
    section = log.split("[7]")[1] if "[7]" in log else ""
    check("비슷한 것: Bracket_Main_A" in section, "오타에 가까운 이름을 보여줌")
    check("저널이 아는 부품 이름은 이런 식입니다" in section,
          "저널이 쓰는 이름 체계를 보여줌")
    rows = read_rows(workdir, "nx_bolt_scan_components.csv") or []
    check(rows and "다른 이름" in rows[0], "부품 CSV 에 다른 이름 칸")


def test_holeless_bolt_says_how_far_the_hole_is(workdir):
    print("\n[H6] 구멍을 못 찾은 볼트는 가장 가까운 꼭짓점 거리를 알려준다")
    big = plate("Insert_Panel", 3.0, 8.0)
    big.Prototype.Bodies[0]._hole_radius = 7.0     # M3 반경 4.5 보다 큰 구멍
    other = plate("Cover", 0.0, 3.0)
    other.Prototype.Bodies[0]._hole_radius = 7.0
    components = [other, big,
                  bolt("SHCS_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    # 구멍을 하나도 못 찾으면 auto 는 평면으로 물러나므로, 구멍 방식으로 고정
    session, log = run(workdir, components,
                       config={"sweep": False, "compare_methods": False,
                               "joint_method": "hole"})
    check("반경 조금 밖 (구멍이 더 큼)" in log, "구멍이 더 크다고 가름")
    check("7.0mm" in log and "구멍 반경 4.5mm" in log, "숫자로 보여줌")
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and "7.0mm" in rows[0]["가까운 꼭짓점"], "볼트 CSV 에도")


def test_holeless_bolt_far_from_any_hole(workdir):
    print("\n[H7] 구멍이 한참 먼 곳에 있으면 볼트 위치를 의심한다")
    a = plate("Panel_A", 0.0, 3.0)
    b = plate("Panel_B", 3.0, 8.0)
    for part in (a, b):
        part.Prototype.Bodies[0]._no_holes = True
    components = [a, b, bolt("SHCS_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    session, log = run(workdir, components,
                       config={"sweep": False, "compare_methods": False,
                               "joint_method": "hole"})
    check("한참 멀리 (볼트 위치·축 의심)" in log, "위치를 의심하라고 가름")

    # 평면으로 물러나면 구멍 방식의 진단이 남아 섞이면 안 된다
    session, log = run(workdir, [plate("Panel_A", 0.0, 3.0),
                                 plate("Panel_B", 3.0, 8.0),
                                 bolt("SHCS_M3X10", 0.0, 0.0, z_low=-2.0,
                                      z_high=10.0)],
                       config={"sweep": False, "compare_methods": False},
                       holes=False)
    rows = read_rows(workdir, "nx_bolt_scan_bolts.csv") or []
    check(rows and not rows[0]["가까운 꼭짓점"], "물러난 뒤 구멍 진단이 남지 않음")


def test_orphan_detection(workdir):
    print("\n[13] 볼트가 빠진 부품을 찾아냄")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", 0.0, 0.0),
        plate("Cover_Plate_2", 20.0, 22.0, x=(200.0, 250.0)),  # 볼트 없음
        plate("Sensor_Mount", 30.0, 32.0, x=(300.0, 350.0)),   # 볼트 없음
    ]
    session, log = run(workdir, components)

    check("어느 조인트에도 나타나지 않는 부품 2 개" in log, "고아 부품 2개를 셈")
    check("상당수의 구조 부품이 어느 조인트에도 없습니다" in log,
          "조인트 참여율이 낮으면 [3] 에서 바로 경고")
    check("Cover_Plate_2" in log and "Sensor_Mount" in log, "이름을 알려줌")
    check("볼트를 모델에 안 넣었을 가능성" in log, "왜 경고하는지 설명함")

    checks = read_csv(workdir, "nx_bolt_scan_check.csv")
    check(checks is not None and "고아 부품" in checks, "확인용 CSV 에도 들어감")


def test_size_sources(workdir):
    print("\n[14] 규격을 이름 · 속성 · 품번표에서 읽음")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M2.5X8", 0.0, 0.0),
        bolt("SCREW_NO_SIZE", 10.0, 0.0,
             attributes=[NXOpen.UserAttribute("THREAD", "M4")]),
        bolt("P-12345", 20.0, 0.0),
        bolt("P-99999", 30.0, 0.0),
    ]
    session, log = run(workdir, components,
                       config={"part_number_to_size": {"P-12345": "M6"},
                               "output_dir": workdir})

    check("M2.5" in log, "이름에서 M2.5 를 읽음")
    check("M4" in log, "속성에서 M4 를 읽음")
    check("M6" in log, "품번표에서 M6 을 읽음")
    # 품번표에 없는 볼트는 볼트인 줄 모른다. 대신 고아 부품으로 잡혀서
    # "확인이 필요한 곳" 에 뜨는 것이 이 도구의 안전망이다.
    check("P-99999" in log, "품번표에 없는 볼트도 눈에 띄게 보고됨")
    check("어느 조인트에도 나타나지 않는 부품" in log,
          "모르는 볼트는 고아 부품으로 잡힘")


def test_washer_and_nut_excluded(workdir):
    print("\n[15] 와셔 · 너트는 볼트로 세지 않음")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0),
        bolt("WASHER_M3", 1.0, 0.0),
        bolt("NUT_M3", 2.0, 0.0),
    ]
    session, log = run(workdir, components)
    check("M3 x 1" in log, "볼트 1개만 세어짐 (와셔/너트 제외)")
    check("와셔/너트 등 2" in log, "와셔·너트를 따로 셈")
    check("WASHER" not in log.split("[3] 조인트 목록")[1].split("[4]")[0],
          "와셔가 조인트의 한쪽으로 들어가지 않음")
    check("WASHER_M3" not in log.split("[4] 확인이 필요한 곳")[1],
          "와셔를 고아 부품으로 잘못 경고하지 않음")

    rows = read_rows(workdir, "nx_bolt_scan_components.csv") or []
    check(any(row["이름"].startswith("WASHER_M3") and row["분류"] == "와셔/너트"
              for row in rows), "부품 CSV 에 분류가 기록됨")


def _boxless_components():
    return [
        Assemblies.Component("Bracket_A", position=(
            NXOpen.Point3d(0.0, 0.0, 1.5), NXOpen.Matrix3x3())),
        Assemblies.Component("Panel_Top", position=(
            NXOpen.Point3d(0.0, 0.0, 5.5), NXOpen.Matrix3x3())),
        Assemblies.Component("Far_Away", position=(
            NXOpen.Point3d(500.0, 0.0, 5.5), NXOpen.Matrix3x3())),
        Assemblies.Component("BOLT_M3X10", position=(
            NXOpen.Point3d(0.0, 0.0, -2.0), NXOpen.Matrix3x3())),
    ]


def test_no_box_refuses_to_guess(workdir):
    print("\n[16] 경계상자를 못 구하면 조인트를 만들지 않음")
    session, log = run(workdir, _boxless_components())

    check("조인트 목록 - 만들지 않았습니다" in log, "조인트 목록을 내놓지 않음")
    check("경계상자를 0 / 4 개만 구했습니다" in log, "몇 개나 구했는지 알려줌")
    check("형상까지 로드되어 있지 않은 것" in log, "가장 흔한 원인을 짚어줌")
    check("Fully Load" in log, "어떻게 여는지 알려줌")
    check("[5] 진단" in log, "진단 절로 안내함")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints is not None and joints.strip().count("\n") == 0,
          "조인트 CSV 는 머리글만 (가짜 행이 없음)")
    check("아무것도 만들지 않았습니다" in log, "안전하다고 알려줌")


def test_too_many_pierces_warns(workdir):
    print("\n[17] 볼트 1개가 너무 많은 부품을 관통하면 경고")
    components = [plate("Layer_%d" % i, float(i), float(i) + 0.9)
                  for i in range(8)]
    components.append(bolt("BOLT_M3X30", 0.0, 0.0, z_low=-1.0, z_high=20.0))
    session, log = run(workdir, components)

    check("[경고] 볼트 1 개로 접촉면 7 개를 만들었습니다" in log,
          "볼트 수 대비 접촉면 수가 과하면 경고")
    check("조인트 목록을 믿지 마세요" in log, "결과를 믿지 말라고 알려줌")


def test_partial_load_diagnosis(workdir):
    print("\n[18] 부분 로드된 어셈블리를 진단해 줌")
    components = [
        Assemblies.Component(
            "Bracket_A",
            position=(NXOpen.Point3d(0.0, 0.0, 1.5), NXOpen.Matrix3x3()),
            prototype=NXOpen.UnloadedPart("Bracket_A")),
        Assemblies.Component(
            "Panel_Top",
            position=(NXOpen.Point3d(0.0, 0.0, 5.5), NXOpen.Matrix3x3()),
            prototype=NXOpen.UnloadedPart("Panel_Top")),
        Assemblies.Component(
            "BOLT_M3X10",
            position=(NXOpen.Point3d(0.0, 0.0, -2.0), NXOpen.Matrix3x3()),
            prototype=NXOpen.UnloadedPart("BOLT_M3X10")),
    ]
    session, log = run(workdir, components)

    check("Prototype 의 실제 형:" in log, "Prototype 이 무슨 형인지 보여줌")
    check("UnloadedPart" in log, "실제 형 이름을 찍음")
    check("바디를 가진 부품이 하나도 없습니다" in log, "바디가 없다는 것을 짚어줌")
    check("바디를 얻은 부품   : 0 / 3" in log, "몇 개나 바디를 얻었는지 셈")
    check("부분 로드된 어셈블리일 가능성이 높습니다" in log, "원인을 지목함")
    check("Fully Load" in log, "무엇을 하면 되는지 알려줌")
    check("Prototype.Bodies 가 없음" in log and "3 건" in log,
          "실패 사유를 종류별로 세어서 보여줌")


def test_loaded_parts_give_boxes(workdir):
    print("\n[19] 로드된 부품이면 바디에서 경계상자를 구함")
    import NXOpen.UF as UF

    def boxed(name, z_low, z_high):
        # UF 가 상자를 주는 경우. 면은 조인트 판정에 필요하므로 함께 둔다.
        body = NXOpen.Body.from_box(
            name, (-50.0, -50.0, z_low, 50.0, 50.0, z_high))
        UF.BOXES[body.Tag] = (-50.0, -50.0, z_low, 50.0, 50.0, z_high)
        return Assemblies.Component(
            name,
            position=(NXOpen.Point3d(0.0, 0.0, (z_low + z_high) / 2),
                      NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart(name, [body]))

    bolt_body = NXOpen.Body.from_box(
        "BOLT_M3X10", (-2.0, -2.0, -2.0, 2.0, 2.0, 12.0))
    UF.BOXES[bolt_body.Tag] = (-2.0, -2.0, -2.0, 2.0, 2.0, 12.0)
    components = [
        boxed("Bracket_A", 0.0, 3.0),
        boxed("Panel_Top", 3.0, 8.0),
        Assemblies.Component(
            "BOLT_M3X10",
            position=(NXOpen.Point3d(0.0, 0.0, -2.0), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("BOLT_M3X10", [bolt_body])),
    ]
    session, log = run(workdir, components)

    check("경계상자를 읽은 것 : 3 / 3" in log, "세 부품 모두 경계상자를 얻음")
    check("바디를 얻은 부품   : 3 / 3" in log, "세 부품 모두 바디를 얻음")
    check("UF_MODL_AskBoundingBox" in log, "UF 경로로 구했다고 알려줌")
    check("바디 얻기: Prototype.Bodies + FindOccurrence" in log,
          "바디를 어떻게 얻었는지 알려줌")
    check("조인트 1 개" in log, "조인트가 만들어짐")


def write_thermal_parts(workdir, names):
    """열모델 부품 이름 목록 (thermal_parts.csv) 을 흉내낸다."""
    with io.open(os.path.join(workdir, "thermal_parts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write("name,source\n")
        for name in names:
            fh.write('"%s","fem.Bodies"\n' % name)


def test_idealized_parts_filtered(workdir):
    print("\n[21] 이상화로 빠진 부품의 조인트를 걸러냄")
    components = [
        plate("Panel_Top", 3.0, 8.0),
        plate("Bracket_A", 0.0, 3.0),
        # 커버는 패널 위에 맞닿아 있다 (실제로 접촉하는 배치)
        plate("Connector_Cover", 8.0, 10.0, x=(-5.0, 5.0), y=(-5.0, 5.0)),
        # Bracket <-> Panel 만 관통 (커버까지 닿지 않게 짧게)
        bolt("BOLT_M3X10_1", 0.0, 0.0, z_low=-2.0, z_high=5.0),
        # Panel <-> Cover 를 관통
        bolt("BOLT_M2X6_1", 0.0, 0.0, z_low=7.0, z_high=24.0),
    ]
    # 열모델에는 Connector_Cover 가 없다 (이상화로 빠짐)
    write_thermal_parts(workdir, ["Bracket_A", "Panel_Top"])
    session, log = run(workdir, components)

    check("thermal_parts.csv (이름 2 개)" in log, "열모델 목록을 읽음")
    check("생성대상 (양쪽 다 열모델에 있음)  : 1" in log, "살아남은 조인트 1개")
    check("확인필요 (한쪽만 있음)            : 1" in log, "한쪽만 있는 것 1개")
    check("열모델에 없음: Connector_Cover" in log, "어느 부품이 없는지 지목함")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    if joints:
        check(joints.splitlines()[0].startswith("status,"), "CSV 에 status 열이 있음")
        # status 다음에 신뢰도 열이 온다. 열 순서에 기대지 말고 값으로 본다.
        statuses = set(line.split(",")[0] for line in
                       joints.strip().splitlines()[1:])
        check("생성대상" in statuses, "생성대상이 표시됨")
        check("확인필요" in statuses, "확인필요가 표시됨")


def test_idealized_parts_not_orphans(workdir):
    print("\n[21] 이상화로 빠진 부품을 고아로 경고하지 않음")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", 0.0, 0.0),
        plate("Connector_Body", 20.0, 22.0, x=(200.0, 250.0)),   # 볼트 없음
        plate("Real_Orphan", 30.0, 32.0, x=(300.0, 350.0)),      # 볼트 없음
    ]
    # Connector_Body 는 열모델에 없고, Real_Orphan 은 있다
    write_thermal_parts(workdir, ["Bracket_A", "Panel_Top", "Real_Orphan"])
    session, log = run(workdir, components)

    section = log.split("[4] 확인이 필요한 곳")[1]
    check("나타나지 않는 부품 1 개 (열모델에 있는 것만)" in section,
          "열모델에 있는 고아만 셈")
    check("Real_Orphan" in section, "진짜 누락은 여전히 경고함")
    check("Connector_Body" not in section,
          "이상화로 빠진 부품은 경고하지 않음 (소음 제거)")


def test_without_thermal_list_nothing_filtered(workdir):
    print("\n[22] 열모델 목록이 없으면 거르지 않고 그 사실을 알림")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10_1", 0.0, 0.0),
    ]
    session, log = run(workdir, components)

    check("thermal_parts.csv 없음" in log, "목록이 없다는 것을 알림")
    check("거르지 않습니다" in log, "거르지 않는다고 알림")
    check("조인트 1 개" in log, "조인트는 그대로 나옴")
    check("생성대상 (양쪽" not in log, "분류 통계는 내놓지 않음")


def test_vertex_box_when_uf_blocked(workdir):
    print("\n[23] UF 가 막혀 있으면 꼭짓점에서 경계상자를 계산")
    import NXOpen.UF as UF
    saved = UF.UFSession.GetUFSession

    def blocked():
        raise RuntimeError("UF session not available")
    UF.UFSession.GetUFSession = staticmethod(blocked)
    try:
        def vertexed(name, z_low, z_high):
            body = NXOpen.Body.from_box(
                name, (-50.0, -50.0, z_low, 50.0, 50.0, z_high))
            return Assemblies.Component(
                name,
                position=(NXOpen.Point3d(0.0, 0.0, (z_low + z_high) / 2),
                          NXOpen.Matrix3x3()),
                prototype=NXOpen.LoadedPart(name, [body]))

        bolt_body = NXOpen.Body.from_box(
            "BOLT_M3X10", (-2.0, -2.0, -2.0, 2.0, 2.0, 12.0))
        components = [
            vertexed("Bracket_A", 0.0, 3.0),
            vertexed("Panel_Top", 3.0, 8.0),
            Assemblies.Component(
                "BOLT_M3X10",
                position=(NXOpen.Point3d(0.0, 0.0, -2.0), NXOpen.Matrix3x3()),
                prototype=NXOpen.LoadedPart("BOLT_M3X10", [bolt_body])),
        ]
        session, log = run(workdir, components)
    finally:
        UF.UFSession.GetUFSession = saved

    check("경계상자를 읽은 것 : 3 / 3" in log, "UF 없이도 경계상자를 구함")
    check("꼭짓점에서 계산" in log, "꼭짓점 경로를 썼다고 알려줌")
    check("조인트 1 개" in log, "조인트가 제대로 만들어짐")


def test_sheet_body_via_faces(workdir):
    print("\n[24] 모서리가 비어 있는 바디는 면을 거쳐 꼭짓점을 읽음")
    import NXOpen.UF as UF
    saved = UF.UFSession.GetUFSession
    UF.UFSession.GetUFSession = staticmethod(
        lambda: (_ for _ in ()).throw(RuntimeError("blocked")))
    try:
        def sheet(name, z_low, z_high):
            body = NXOpen.Body.from_box(
                name, (-50.0, -50.0, z_low, 50.0, 50.0, z_high), via_faces=True)
            return Assemblies.Component(
                name,
                position=(NXOpen.Point3d(0.0, 0.0, (z_low + z_high) / 2),
                          NXOpen.Matrix3x3()),
                prototype=NXOpen.LoadedPart(name, [body]))

        bolt_body = NXOpen.Body.from_box(
            "BOLT_M3X10", (-2.0, -2.0, -2.0, 2.0, 2.0, 12.0), via_faces=True)
        components = [
            sheet("Bracket_A", 0.0, 3.0),
            sheet("Panel_Top", 3.0, 8.0),
            Assemblies.Component(
                "BOLT_M3X10",
                position=(NXOpen.Point3d(0.0, 0.0, -2.0), NXOpen.Matrix3x3()),
                prototype=NXOpen.LoadedPart("BOLT_M3X10", [bolt_body])),
        ]
        session, log = run(workdir, components)
    finally:
        UF.UFSession.GetUFSession = saved

    check("경계상자를 읽은 것 : 3 / 3" in log, "모서리가 없어도 경계상자를 구함")
    check("꼭짓점에서 계산 (Faces)" in log, "면을 거쳤다고 알려줌")
    check("Body.GetEdges 가 빈 목록" in log, "모서리가 비었던 사실도 남김")
    check("조인트 1 개" in log, "조인트가 만들어짐")


def test_missing_routes_checked_once(workdir):
    print("\n[25] 없는 API 는 한 번만 확인하고 다시 묻지 않음")
    import NXOpen.UF as UF
    saved = UF.UFSession.GetUFSession
    UF.UFSession.GetUFSession = staticmethod(
        lambda: (_ for _ in ()).throw(RuntimeError("blocked")))
    try:
        components = []
        for index in range(6):
            body = NXOpen.Body.from_box(
                "P%d" % index, (-50.0, -50.0, float(index),
                                50.0, 50.0, float(index) + 0.9))
            components.append(Assemblies.Component(
                "Plate_%d" % index,
                position=(NXOpen.Point3d(0.0, 0.0, float(index)),
                          NXOpen.Matrix3x3()),
                prototype=NXOpen.LoadedPart("Plate_%d" % index, [body])))
        bolt_body = NXOpen.Body.from_box(
            "BOLT_M3X30", (-2.0, -2.0, -1.0, 2.0, 2.0, 8.0))
        components.append(Assemblies.Component(
            "BOLT_M3X30",
            position=(NXOpen.Point3d(0.0, 0.0, -1.0), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("BOLT_M3X30", [bolt_body])))
        session, log = run(workdir, components)
    finally:
        UF.UFSession.GetUFSession = saved

    check("이 NX 에 없는 경로 (한 번만 확인함)" in log,
          "없는 경로를 한 번만 확인했다고 알림")
    check("UF Modl.AskBoundingBox*" in log, "무엇이 없는지 이름을 댐")
    # 바디마다 반복 기록되지 않아야 한다
    check("UF Modl.AskBoundingBox 가 없음" not in log,
          "바디 수만큼 반복해서 찍지 않음")


def test_api_exploration_when_all_fail(workdir):
    print("\n[26] 전부 실패하면 무엇을 쓸 수 있는지 훑어서 보여줌")
    components = [
        Assemblies.Component(
            name,
            position=(NXOpen.Point3d(0.0, 0.0, z), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart(name, [NXOpen.Body(name)]))
        for name, z in [("Bracket_A", 1.5), ("Panel_Top", 5.5),
                        ("BOLT_M3X10", -2.0)]
    ]
    session, log = run(workdir, components)

    check("[API 탐색]" in log, "API 탐색 절이 나옴")
    check("NXOpen.UF 모듈" in log, "UF 모듈 유무를 보고함")
    check("Modl 의 관련 함수" in log, "Modl 의 관련 함수를 나열함")
    check("표본 바디의 형" in log, "표본 바디의 형을 보고함")
    check("바디의 관련 멤버" in log, "바디가 가진 관련 멤버를 나열함")
    # 조용히 넘어가지 않고 사유가 남아야 한다
    check("이 NX 에 없는 경로" in log, "쓸 수 없는 경로를 이름으로 남김")
    check("빈 목록" in log or "꼭짓점을" in log, "꼭짓점을 왜 못 읽었는지 남김")


def test_imperial_sizes(workdir):
    print("\n[27] 인치계 체결구 규격도 읽음")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("CSHCS-ST-UNCNO_4-3-8_203", 0.0, 0.0),
        bolt("SHCS-1_4-20-UNC-1", 10.0, 0.0),
        bolt("SCREW_NO.6-32", 20.0, 0.0),
    ]
    session, log = run(workdir, components)

    check("#4" in log, "UNCNO_4 를 #4 로 읽음")
    check("#6" in log, "NO.6 을 #6 으로 읽음")
    check("1/4 in" in log, "1_4-20 을 1/4 in 으로 읽음")
    check("예: CSHCS-ST-UNCNO_4-3-8_203" in log,
          "규격별로 예시 이름을 보여줌 (오인식 확인용)")


def test_finds_assembly_from_sim(workdir):
    print("\n[27] .sim 을 열고 실행해도 구조 어셈블리를 찾아냄")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    NXOpen.Session._instance = None
    root = Assemblies.Component("ROOT", children=components)
    design = NXOpen.AssemblyPart(os.path.join(workdir, "design.prt"), root)

    # .sim -> .fem -> 설계 어셈블리 고리를 흉내낸다.
    fem = NXOpen.AssemblyPart(os.path.join(workdir, "model.fem"), None)
    fem.MasterPart = design
    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.FemPart = fem

    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, fem, design])

    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir}, ensure_ascii=False))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir

    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)

    check("찾은 경로: FemPart -> MasterPart" in log, "고리를 따라갔다고 알려줌")
    check("design.prt" in log, "설계 어셈블리를 찾아냄")
    check("조인트 1 개" in log, ".sim 에서 실행해도 조인트가 나옴")


def test_picks_assembly_with_bodies(workdir):
    print("\n[28] 바디 없는 어셈블리 대신 실제 설계 어셈블리를 고름")
    # 어셈블리 FEM 처럼 자식은 있지만 바디가 없는 것을 먼저 만나게 둔다.
    empty_children = [
        Assemblies.Component("MESH_%d" % i, position=(
            NXOpen.Point3d(0.0, 0.0, 0.0), NXOpen.Matrix3x3()),
            prototype=NXOpen.UnloadedPart("MESH_%d" % i))
        for i in range(3)]
    fem_root = Assemblies.Component("FEM_ROOT", children=empty_children)

    design_children = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    design_root = Assemblies.Component("ROOT", children=design_children)

    NXOpen.Session._instance = None
    design = NXOpen.AssemblyPart(os.path.join(workdir, "design.prt"), design_root)
    fem = NXOpen.AssemblyPart(os.path.join(workdir, "model.fem"), fem_root)
    fem.MasterPart = design
    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.FemPart = fem

    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, fem, design], work_is_prt=False)

    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir}, ensure_ascii=False))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir

    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)

    check("어셈블리 후보:" in log, "후보를 나열함")
    check("바디    0" in log, "바디 없는 후보를 그렇게 표시함")
    check("[top]" in log, "top assembly 를 표시함")
    check("design.prt" in log, "설계 어셈블리를 골랐음")
    check("조인트 1 개" in log, "바디 있는 쪽으로 조인트가 나옴")


def test_climbs_to_top_assembly(workdir):
    print("\n[29] 하위 어셈블리 말고 top assembly 를 고름")
    # SUB 는 TOP 의 부품으로 들어가 있다. 둘 다 바디가 있어도 TOP 을 골라야 한다.
    sub_children = [plate("Bracket_A", 0.0, 3.0),
                    plate("Panel_Top", 3.0, 8.0),
                    bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=7.0)]
    NXOpen.Session._instance = None
    sub = NXOpen.AssemblyPart(
        os.path.join(workdir, "SUB.prt"),
        Assemblies.Component("SUB_ROOT", children=sub_children))

    # TOP 은 SUB 를 품고, 자기 부품도 더 갖는다.
    top_children = list(sub_children) + [
        plate("Frame_Main", 8.0, 14.0),
        Assemblies.Component("SUB_INSTANCE", prototype=sub),
    ]
    top = NXOpen.AssemblyPart(
        os.path.join(workdir, "TOP.prt"),
        Assemblies.Component("TOP_ROOT", children=top_children))

    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.MasterPart = sub          # 고리는 하위 어셈블리를 가리킨다

    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, sub, top], work_is_prt=False)

    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir}, ensure_ascii=False))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir

    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    section = log.split("어셈블리 후보:")[1].split("\n\n")[0]

    check("TOP.prt" in section and "SUB.prt" in section, "둘 다 후보로 나열함")
    check("어셈블리 : " in log and "TOP.prt" in log.split("어셈블리 : ")[1][:60],
          "고리가 SUB 를 가리켜도 TOP 을 고름")
    check(section.count("[top]") == 1, "top 은 하나만 표시됨")


def test_sim_work_part_does_not_crash(workdir):
    print("\n[30] .sim 이 작업 part 여도 죽지 않음")
    # 실제 NX 에서 Parts.Work 가 "The part file is not a .prt part" 를 던진다.
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=7.0),
    ]
    NXOpen.Session._instance = None
    root = Assemblies.Component("ROOT", children=components)
    design = NXOpen.AssemblyPart(os.path.join(workdir, "design.prt"), root)
    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.MasterPart = design

    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, design], work_is_prt=False)

    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir}, ensure_ascii=False))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir

    try:
        load_journal().main()
    except Exception as exc:
        check(False, "예외 없이 끝나야 함 (실제: %s)" % exc)
        return
    log = "\n".join(session.ListingWindow.lines)
    check("model.sim" in log, ".sim 을 작업 part 로 인식함")
    check("조인트 1 개" in log, ".sim 에서도 조인트가 나옴")


def test_idealized_part_holding_the_design_does_not_win(workdir):
    print("\n[29a] 설계 어셈블리를 품은 이상화 파트가 top 이어도 설계를 고른다")
    components = [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
                  bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    drill(components)
    NXOpen.Session._instance = None
    design = NXOpen.AssemblyPart(
        os.path.join(workdir, "2430001_TOP.prt"),
        Assemblies.Component("ROOT", children=components))

    # NX 는 어셈블리를 이상화할 때 이상화 파트가 설계 어셈블리를 하위 부품으로
    # 품게 만든다. 그러면 설계 어셈블리는 top 이 아니게 된다.
    holder = Assemblies.Component("2430001_TOP", prototype=design)
    idealized = NXOpen.AssemblyPart(
        os.path.join(workdir, "2430001_TOP_fem1_i.prt"),
        Assemblies.Component("ROOT_I", children=[holder]))
    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.FemPart = idealized

    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, idealized, design])
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir, "sweep": False}))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    os.environ.pop("NX_SST_CONFIG_DIR", None)

    check("[top, 이상화·FEM]" in log, "이상화 파트를 그렇게 표시함")
    chosen = [line for line in log.splitlines()
              if line.startswith("  어셈블리 : ")]
    check(chosen and chosen[0].endswith("2430001_TOP.prt"), "설계 어셈블리를 고름")
    check("조인트 1 개" in log, "설계 어셈블리로 조인트를 찾음")


def test_only_cae_side_loaded_says_what_to_open(workdir):
    print("\n[29b] 이상화 쪽만 로드됐으면 무엇을 열어야 하는지 말한다")
    NXOpen.Session._instance = None
    empty = [Assemblies.Component("PANEL_%d_fem1_i" % i, position=(
        NXOpen.Point3d(0.0, 0.0, 0.0), NXOpen.Matrix3x3()),
        prototype=NXOpen.UnloadedPart("PANEL_%d_fem1_i" % i)) for i in range(3)]
    idealized = NXOpen.AssemblyPart(
        os.path.join(workdir, "2430001_TOP_fem1_i.prt"),
        Assemblies.Component("ROOT_I", children=empty))
    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.FemPart = idealized
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, idealized])
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir, "sweep": False}))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    os.environ.pop("NX_SST_CONFIG_DIR", None)

    check("[멈춤] 볼트가 들어 있는 구조 설계 어셈블리를 찾지 못했습니다" in log,
          "볼트 없는 이상화 쪽을 훑지 않고 멈춤")
    check("[3] 조인트 목록" not in log, "만들지 않음")
    check("이상화 · FEM 쪽" in log, "지금 열린 것이 이상화 쪽이라고 알려줌")
    check("Fully Load" in log, "어떻게 열어야 하는지 알려줌")


class CAEBody(NXOpen.Body):
    """FEM part 의 다각형 바디. 설계 형상이 아니다."""


class PartialPart(NXOpen.TaggedObject):
    """형상 없이(부분 로드로) 열린 부품. LoadThisPartFully 를 부르면 형상이 생긴다."""

    def __init__(self, name, bodies):
        NXOpen.TaggedObject.__init__(self, name)
        self.FullPath = "/design/%s.prt" % name
        self.Bodies = []
        self._bodies = list(bodies)

    def LoadThisPartFully(self):
        self.Bodies = list(self._bodies)
        return "loaded"


class OpeningParts(NXOpen.PartCollection):
    """경로로 part 를 여는 세션 (Parts.OpenBase)."""

    def __init__(self, parts, library):
        NXOpen.PartCollection.__init__(self, parts)
        self._library = dict(library)
        self.opened = []

    def OpenBase(self, path):
        part = self._library.get(path)
        if part is None:
            raise NXOpen.NXException("File not found: %s" % path)
        self.append(part)
        self.opened.append(path)
        return part, "status"


def design_with_fem_tree(workdir, partial=True):
    """
    구조 설계(볼트 포함)와, 볼트가 지워진 FEM 트리(.afm -> .fem).
    partial 이면 설계 부품이 형상 없이 열려 있다 (.sim 만 연 상태).
    """
    components = [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
                  bolt("SHCS_M4x12", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    drill(components)
    if partial:
        for component in components:
            component.Prototype = PartialPart(component.DisplayName,
                                              component.Prototype.Bodies)
    design_path = os.path.join(workdir, "2430001_TOP.prt")
    design = NXOpen.AssemblyPart(design_path,
                                 Assemblies.Component("ROOT", children=components))
    # FEM 에는 볼트가 없고, FEM part 에는 다각형 바디(CAEBody)가 있다.
    # 실제 NX 의 [5] 가 '표본 바디의 형: CAEBody' 로 보여 준 그대로다.
    fems = [Assemblies.Component(name, prototype=NXOpen.LoadedPart(
                name, [CAEBody(name)]))
            for name in ("Panel_A_fem1", "Panel_B_fem1")]
    afm = NXOpen.AssemblyPart(os.path.join(workdir, "2430001_TOP.afm"),
                              Assemblies.Component("ROOT_A", children=fems))
    afm.FullPathForAssociatedCadPart = design_path
    sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
    sim.FemPart = afm
    return sim, afm, design, design_path


def run_session(workdir, parts):
    session = NXOpen.Session.GetSession()
    session.Parts = parts
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir, "sweep": False}))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir
    load_journal().main()
    os.environ.pop("NX_SST_CONFIG_DIR", None)
    return "\n".join(session.ListingWindow.lines)


def test_partially_loaded_design_is_loaded(workdir):
    print("\n[29c] .sim 만 열어 설계가 형상 없이 열려 있으면 로드해서 쓴다")
    NXOpen.Session._instance = None
    sim, afm, design, _ = design_with_fem_tree(workdir, partial=True)
    log = run_session(workdir, NXOpen.PartCollection([sim, afm, design]))
    chosen = [line for line in log.splitlines()
              if line.startswith("  어셈블리 : ")]
    check(chosen and chosen[0].endswith("2430001_TOP.prt"),
          "FEM 트리(.afm)가 아니라 구조 설계를 고름")
    check("[로드]" in log and "로드함" in log, "형상 없이 열린 부품을 로드했다고 알림")
    check("M4" in log.split("[2]")[1].split("[3]")[0], "볼트를 찾음 (SHCS_M4x12)")
    check("조인트 1 개" in log, "조인트를 찾음")


def test_design_not_open_is_opened_from_the_fem(workdir):
    print("\n[29d] 구조 설계 .prt 를 안 열었어도 .afm 이 가리키는 경로로 연다")
    NXOpen.Session._instance = None
    sim, afm, design, design_path = design_with_fem_tree(workdir, partial=True)
    parts = OpeningParts([sim, afm], {design_path: design})
    log = run_session(workdir, parts)
    check(parts.opened == [design_path], "원본 CAD 경로로 열었음")
    check("[열기] 구조 설계를 열었습니다" in log, "열었다고 알림")
    chosen = [line for line in log.splitlines()
              if line.startswith("  어셈블리 : ")]
    check(chosen and chosen[0].endswith("2430001_TOP.prt"), "연 설계 어셈블리를 고름")
    check("조인트 1 개" in log, "조인트를 찾음")
    summary = log.split("[요약]")[-1] if "[요약]" in log else ""
    check("어셈블리: 2430001_TOP.prt" in summary,
          "요약 첫 줄에 어느 어셈블리를 훑었는지")


def test_top_assembly_path_comes_from_the_afm(workdir):
    print("\n[29d-2] 부품 FEM 이 가리키는 단품보다 .afm 이 가리키는 top 을 먼저 연다")
    NXOpen.Session._instance = None
    sim, afm, design, design_path = design_with_fem_tree(workdir, partial=True)
    single = os.path.join(workdir, "Panel_A.prt")
    fem_part = NXOpen.AssemblyPart(os.path.join(workdir, "Panel_A_fem1.fem"), None)
    fem_part.FullPathForAssociatedCadPart = single
    parts = OpeningParts([sim, fem_part, afm],
                         {design_path: design,
                          single: NXOpen.AssemblyPart(single, None)})
    log = run_session(workdir, parts)
    check(parts.opened[:1] == [design_path], "top assembly 를 먼저 엶")
    check(single not in parts.opened, "볼트 있는 top 을 찾자 더 열지 않음")
    check("조인트 1 개" in log, "조인트를 찾음")


def test_sub_assembly_left_open_does_not_win(workdir):
    print("\n[29f] 하위 어셈블리가 열려 있어도 열모델 부품을 다 품은 top 을 쓴다")
    NXOpen.Session._instance = None
    sim, afm, design, design_path = design_with_fem_tree(workdir, partial=False)
    # 전에 따로 열어 둔 하위 어셈블리: 볼트도 형상도 있지만 Panel_A 뿐이다
    pieces = [plate("Panel_A", 0.0, 3.0), plate("Bracket_X", 3.0, 8.0),
              bolt("SHCS_M4x12", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    drill(pieces)
    sub = NXOpen.AssemblyPart(os.path.join(workdir, "SUB_ASSY.prt"),
                              Assemblies.Component("ROOT_S", children=pieces))
    # 실제처럼 FEM 이 가리키는 것은 이상화 파트(_fem1_i)이거나 버전 꼬리가 붙은
    # 이름이다. 설계 쪽 이름과 FEM 대조와 같은 규칙으로 맞춰야 한다.
    fems = []
    for name, cad in (("Panel_A", "Panel_A_fem1_i.prt"),
                      ("Panel_B", "Panel_B [1.0].prt")):
        fem = NXOpen.AssemblyPart(os.path.join(workdir, name + "_fem1.fem"), None)
        fem.FullPathForAssociatedCadPart = os.path.join(workdir, cad)
        fems.append(fem)
    parts = OpeningParts([sim, afm] + fems + [sub], {design_path: design})
    log = run_session(workdir, parts)
    check(parts.opened == [design_path], ".afm 이 가리키는 top 을 엶")
    chosen = [line for line in log.splitlines()
              if line.startswith("  어셈블리 : ")]
    check(chosen and chosen[0].endswith("2430001_TOP.prt"),
          "하위 어셈블리(열모델 부품 1/2)가 아니라 top(2/2)을 고름")
    check("열모델 부품 1/2" in log and "열모델 부품 2/2" in log,
          "후보마다 열모델 부품을 몇 개 품었는지 보여줌")
    summary = log.split("[요약]")[-1] if "[요약]" in log else ""
    check("열모델 부품 2/2" in summary, "요약 첫 줄에도")


def test_design_cannot_be_opened_stops(workdir):
    print("\n[29e] 구조 설계를 열 수 없으면 FEM 트리를 훑지 않고 멈춘다")
    NXOpen.Session._instance = None
    sim, afm, design, design_path = design_with_fem_tree(workdir, partial=True)
    parts = OpeningParts([sim, afm], {})              # 경로에 파일이 없다
    log = run_session(workdir, parts)
    check("[멈춤] 볼트가 들어 있는 구조 설계 어셈블리를 찾지 못했습니다" in log, "멈춤")
    check("못 엶" in log and "2430001_TOP.prt" in log, "어느 경로를 시도했는지 보여줌")
    check("볼트를 하나도 찾지 못했습니다" not in log,
          "FEM 트리를 설계인 줄 알고 훑지 않음")


def test_not_an_assembly(workdir):
    print("\n[31] 단품 파일이면 이유를 알려주고 끝냄")
    NXOpen.Session._instance = None
    part = NXOpen.AssemblyPart(os.path.join(workdir, "single.prt"), None)
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([part])
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)

    check("구조 설계 어셈블리(.prt)를 Fully Load 로 직접 열고" in log,
          "무엇을 열어야 하는지 알려줌")
    check("구조 설계 어셈블리를 찾지 못했습니다" in log, "원인을 알려줌")


def test_nothing_is_created(workdir):
    print("\n[32] 아무것도 만들지 않음")
    components = [
        plate("Bracket_A", 0.0, 3.0),
        plate("Panel_Top", 3.0, 8.0),
        bolt("BOLT_M3X10", 0.0, 0.0),
    ]
    session, log = run(workdir, components)

    check(session.undo_marks == [], "undo mark 를 남기지 않음 (바꾼 게 없음)")
    check("아무것도 만들지 않았습니다" in log, "안전하다고 알려줌")
    check("확인해 주실 것:" in log, "다음에 무엇을 볼지 안내함")


def main():
    tests = [
        test_two_plate_joint,
        test_three_plate_stack,
        test_gap_rejects_non_contact,
        test_gap_tolerance_configurable,
        test_material_check_is_off_by_default,
        test_material_check_when_enabled,
        test_gap_spread_reported,
        test_slanted_parts_boxes_overlap_but_faces_dont,
        test_faces_decide_not_boxes,
        test_coincident_faces_found_regardless_of_tie_order,
        test_conductance_from_bolt_size,
        test_contact_outline_of_an_island,
        test_mixed_sizes_make_one_joint,
        test_contact_outline_of_a_round_island,
        test_contact_outline_fills_the_bolt_hole,
        test_contact_level_when_a_part_straddles_its_partner,
        test_conductance_interpolated_and_extrapolated,
        test_same_part_instances_are_separate_joints,
        test_only_bolted_contacts_become_joints,
        test_design_contacts_are_written,
        test_bonded_contacts_become_bond_joints,
        test_curved_contacts_become_bond_joints,
        test_tec_is_bonded_on_both_sides,
        test_hidden_bodies_are_reported,
        test_far_faces_are_not_chained_into_contact,
        test_design_contacts_fill_pin_holes_and_skip_copies,
        test_axis_read_from_shape_not_convention,
        test_wrong_frame_is_corrected_by_holes,
        test_exact_frame_axis_beats_a_slightly_tilted_shape,
        test_bolts_in_many_directions_share_no_frame,
        test_sideways_holes_do_not_steal_the_axis,
        test_bolt_point_is_centred_on_the_holes,
        test_hole_centres_line_up_on_the_bolt_axis,
        test_bolt_and_holes_share_one_axis,
        test_scan_window_shows_only_the_summary,
        test_hex_socket_gives_the_exact_axis,
        test_circle_centres_give_the_bolt_axis,
        test_closed_edge_given_as_the_same_point_twice,
        test_closed_edge_that_is_not_a_circle_is_skipped,
        test_circles_centred_on_the_axis_decide_the_wall,
        test_centres_in_part_coordinates_are_moved_to_top,
        test_face_limit_is_reported_in_the_summary,
        test_round_part_box_reaches_the_bolt,
        test_sub_assembly_body_is_read,
        test_flat_faces_are_never_hole_walls,
        test_axis_auto_declines_when_unsure,
        test_failures_grouped_by_bolt_kind,
        test_journal_sweeps_settings_by_itself,
        test_sweep_can_be_switched_off,
        test_journal_scores_itself_against_known_joints,
        test_known_joint_names_need_not_match_exactly,
        test_ambiguous_known_name_is_refused,
        test_misplaced_bolt_is_moved_onto_its_shape,
        test_correct_position_is_kept,
        test_duplicate_parts_are_not_a_joint,
        test_stack_is_not_mistaken_for_duplicates,
        test_round_shim_found_in_the_gap,
        test_gap_without_shim_is_still_rejected,
        test_lonely_bolt_says_what_it_sits_next_to,
        test_many_faces_do_not_lower_confidence,
        test_part_with_size_in_name_is_not_a_bolt,
        test_bracket_as_bolt_made_fake_joints,
        test_wide_part_named_screw_is_not_a_bolt,
        test_misumi_inch_screw,
        test_suppressed_part_is_not_in_the_design,
        test_suppressed_subassembly_drops_everything_under_it,
        test_empty_reference_set_is_left_out,
        test_every_joint_shows_its_evidence,
        test_old_and_new_versions_are_not_a_joint,
        test_versions_elsewhere_are_left_alone,
        test_same_place_without_version_names_is_flagged,
        test_part_inserted_twice_is_used_once,
        test_suppressing_the_old_version_resolves_it,
        test_u_channel_sandwich_is_a_real_joint,
        test_small_cad_interference_is_tolerated,
        test_part_beside_the_bolt_without_a_hole_is_not_clamped,
        test_hole_walls_place_parts_on_the_axis,
        test_part_beyond_the_bolt_tip_is_not_clamped,
        test_no_readable_holes_falls_back_and_holds_everything,
        test_one_sided_bolt_explains_itself,
        test_notepad_bom_is_read,
        test_korean_saved_as_ansi_is_read,
        test_missing_comma_is_repaired,
        test_trailing_comma_is_repaired,
        test_windows_path_backslash_is_repaired,
        test_really_broken_file_still_stops,
        test_pasted_after_the_last_brace_stops,
        test_answer_sheet_by_file_name,
        test_answer_sheet_without_version_tail,
        test_answer_sheet_matches_either_version,
        test_unmatched_name_gets_suggestions,
        test_holeless_bolt_says_how_far_the_hole_is,
        test_holeless_bolt_far_from_any_hole,
        test_weak_joints_are_held_back,
        test_solid_joint_is_high_confidence,
        test_shapeless_bolt_does_not_reach_across_the_model,
        test_shim_is_bridged_not_a_joint_end,
        test_shim_resistance_is_added_in_series,
        test_shim_resistance_can_be_given,
        test_bolts_csv_says_where_each_bolt_stopped,
        test_near_miss_pairs_are_listed,
        test_orphan_detection,
        test_size_sources,
        test_washer_and_nut_excluded,
        test_no_box_refuses_to_guess,
        test_too_many_pierces_warns,
        test_partial_load_diagnosis,
        test_loaded_parts_give_boxes,
        test_idealized_parts_filtered,
        test_idealized_parts_not_orphans,
        test_without_thermal_list_nothing_filtered,
        test_vertex_box_when_uf_blocked,
        test_sheet_body_via_faces,
        test_missing_routes_checked_once,
        test_api_exploration_when_all_fail,
        test_imperial_sizes,
        test_finds_assembly_from_sim,
        test_picks_assembly_with_bodies,
        test_climbs_to_top_assembly,
        test_sim_work_part_does_not_crash,
        test_idealized_part_holding_the_design_does_not_win,
        test_only_cae_side_loaded_says_what_to_open,
        test_partially_loaded_design_is_loaded,
        test_design_not_open_is_opened_from_the_fem,
        test_top_assembly_path_comes_from_the_afm,
        test_sub_assembly_left_open_does_not_win,
        test_design_cannot_be_opened_stops,
        test_not_an_assembly,
        test_nothing_is_created,
    ]
    for test in tests:
        workdir = tempfile.mkdtemp(prefix="bolt_")
        # (3.29) 로그는 저널 폴더에 생기므로 시험에서는 작업 폴더로
        os.environ["NX_THERMAL_LOG_DIR"] = workdir
        try:
            test(workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    print("\n" + "=" * 60)
    if FAILURES:
        print("실패 %d 건:" % len(FAILURES))
        for item in FAILURES:
            print("  - %s" % item)
        return 1
    print("모든 검사 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
