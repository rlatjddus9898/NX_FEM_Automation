# -*- coding: utf-8 -*-
"""복사 Enclosure 그룹 저널의 오프라인 테스트.  실행: python3 Coupling/tests/run_radiation_tests.py"""
from __future__ import print_function

import importlib.util
import io
import json
import math
import os

import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.path.dirname(ROOT)
sys.path.insert(0, os.path.join(HERE, "fake_nx"))
sys.path.insert(0, HERE)

import NXOpen                  # noqa: E402
import NXOpen.CAE as CAE        # noqa: E402
from run_create_tests import SimPart, fem_occurrence   # noqa: E402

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
    path = os.path.join(REPO, "journal", "nx_radiation_groups.py")
    spec = importlib.util.spec_from_file_location(
        "radiation_%d" % len(sys.modules), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Model(object):
    """요소를 모아 FE occurrence 로 만든다. 이름(tag)으로 나중에 찾는다."""

    def __init__(self):
        self.elements, self.names = [], {}

    def quad(self, name, corners, mesh):
        """corners 순서가 곧 법선 (오른손) - top 면."""
        element = CAE.Element(len(self.elements) + 1,
                              [CAE.FENode(*corner) for corner in corners], mesh,
                              element_type="CQUAD4")
        self.elements.append(element)
        self.names[id(element)] = name
        return element

    def hexa(self, corners, mesh, element_type="CHEXA"):
        element = CAE.Element(len(self.elements) + 1,
                              [CAE.FENode(*corner) for corner in corners], mesh,
                              element_type=element_type)
        self.elements.append(element)
        self.names[id(element)] = "3D"
        return element


def grid_face(model, name, origin, u, v, n, mesh, outward=True):
    """origin 에서 u, v 로 펼친 면을 n x n 사각 요소로. outward 면 법선이 u x v."""
    for i in range(n):
        for j in range(n):
            a = [origin[k] + u[k] * i / n + v[k] * j / n for k in range(3)]
            b = [origin[k] + u[k] * (i + 1) / n + v[k] * j / n for k in range(3)]
            c = [origin[k] + u[k] * (i + 1) / n + v[k] * (j + 1) / n for k in range(3)]
            d = [origin[k] + u[k] * i / n + v[k] * (j + 1) / n for k in range(3)]
            model.quad(name, [a, b, c, d] if outward else [a, d, c, b], mesh)


def box_faces(model, name, low, high, n, mesh, outward=True):
    """직육면체 겉면 (법선이 바깥) - low / high 모서리."""
    x0, y0, z0 = low
    x1, y1, z1 = high
    dx, dy, dz = (x1 - x0, 0, 0), (0, y1 - y0, 0), (0, 0, z1 - z0)
    grid_face(model, name, (x0, y0, z0), dy, dx, n, mesh, outward)   # 아래 (-z)
    grid_face(model, name, (x0, y0, z1), dx, dy, n, mesh, outward)   # 위 (+z)
    grid_face(model, name, (x0, y0, z0), dx, dz, n, mesh, outward)   # 앞 (-y)
    grid_face(model, name, (x0, y1, z0), dz, dx, n, mesh, outward)   # 뒤 (+y)
    grid_face(model, name, (x0, y0, z0), dz, dy, n, mesh, outward)   # 왼 (-x)
    grid_face(model, name, (x1, y0, z0), dy, dz, n, mesh, outward)   # 오른 (+x)


def run(workdir, occurrences, config=None):
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    settings = {"dry_run": False}
    settings.update(config or {})
    # 3.4 까지의 시험은 예전 공간 나누기 (legacy) 로 - 3.6 의 기본 (auto) 은 [25] 부터
    if "space_method" not in settings and "spaces" not in settings:
        settings["space_method"] = "legacy"
    with io.open(os.path.join(workdir, "radiation_groups.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(settings, ensure_ascii=False))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    return sim, session, "\n".join(session.ListingWindow.lines)


def spacecraft():
    """
    상자(0~100, 벽 요소 법선이 바깥) 안에 판 · 코팅한 솔리드 블록, 밖에 안테나 판,
    상자 윗면 0.3mm 위에 얹힌 판.
    """
    model = Model()
    wall = CAE.MeshCollector("ThinShell(1)")
    box_faces(model, "box", (0, 0, 0), (100, 100, 100), 4, wall)
    # 안의 판 (z = 50)
    grid_face(model, "shelf", (30, 30, 50), (40, 0, 0), (0, 40, 0), 2,
              CAE.MeshCollector("ThinShell(2)"))
    # 안의 솔리드 블록 (20~40, 20~40, 10~30): 3D hex 하나 + Surface Coating 쉘
    coat = CAE.MeshCollector("Surface Coat(1)")
    box_faces(model, "coat", (20, 20, 10), (40, 40, 30), 1, coat)
    solid = CAE.MeshCollector("Solid(1)")
    model.hexa([(20, 20, 10), (40, 20, 10), (40, 40, 10), (20, 40, 10),
                (20, 20, 30), (40, 20, 30), (40, 40, 30), (20, 40, 30)], solid)
    # 밖의 안테나 판 (x = 150, 법선 +x)
    grid_face(model, "antenna", (150, 30, 30), (0, 40, 0), (0, 0, 40), 2,
              CAE.MeshCollector("ThinShell(3)"))
    # 상자 윗면에 0.3mm 띄워 얹힌 판 (법선 +z)
    grid_face(model, "pad", (25, 25, 100.3), (50, 0, 0), (0, 50, 0), 2,
              CAE.MeshCollector("ThinShell(4)"))
    return model


def members(sim, model, name):
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    group = groups.get(name)
    if group is None:
        return {}
    counts = {}
    for element in group.GetEntities():
        key = model.names.get(id(element), "?")
        counts[key] = counts.get(key, 0) + 1
    return counts


def members_elements(sim, name):
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    group = groups.get(name)
    return list(group.GetEntities()) if group is not None else []


def test_four_groups_by_side(workdir):
    print("\n[1] 상자 · 안의 판 · 코팅 블록 · 안테나 · 얹힌 판: 면마다 외부 / 내부 / 재료 / 맞닿음")
    model = spacecraft()
    occurrences = [fem_occurrence("D:/cae/Spacecraft_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences)
    ext_top = members(sim, model, "[RAD]_External_Top")
    ext_bottom = members(sim, model, "[RAD]_External_Bottom")
    int_top = members(sim, model, "[RAD]_Internal_Top")
    int_bottom = members(sim, model, "[RAD]_Internal_Bottom")
    # 상자 윗면 16 개 중 판 아래 (25~75) 에 든 4 개는 맞닿음
    check(ext_top.get("box") == 96 - 4, "상자 벽 바깥(top) 은 외부 - 판 밑 4 개 빼고"
          " (실제 %s)" % ext_top)
    check(int_bottom.get("box") == 96, "상자 벽 안쪽(bottom) 은 내부 (실제 %s)" % int_bottom)
    check(int_top.get("shelf") == 4 and int_bottom.get("shelf") == 4,
          "안의 판은 양면 내부 (실제 %s / %s)" % (int_top, int_bottom))
    check(int_top.get("coat") == 6 and "coat" not in int_bottom
          and "coat" not in ext_bottom,
          "코팅 블록: 바깥(top) 은 내부, 솔리드 쪽(bottom) 은 어디에도 없음")
    check(ext_top.get("antenna") == 4 and ext_bottom.get("antenna") == 4,
          "안테나 판은 양면 외부 (실제 %s / %s)" % (ext_top, ext_bottom))
    check(ext_top.get("pad") == 4 and "pad" not in ext_bottom
          and "pad" not in int_bottom, "얹힌 판: 위는 외부, 아래(상자에 맞닿음) 는 없음")
    check("재료 안 (코팅의 솔리드 쪽 · 솔리드와 맞닿음) 6" in log, "재료 안 면 수")
    check("맞닿은 면 (FEM 법선 1.0mm 안) 8" in log, "맞닿은 면 수 (판 4 + 상자 윗면 4)")
    check("Create Radiation Groups" in session.undo_marks, "undo mark")
    progress = os.path.join(workdir, "nx_radiation_progress.txt")
    check(os.path.isfile(progress) and "면 가르기 끝" in io.open(
        progress, encoding="utf-8").read(), "진행 상황 파일 (.sim 폴더의 nx_radiation_progress.txt)")
    check("가르는 단계별 시간: 격자" in log and "공간 나누기" in log and "면 앞 공간" in log
          and "우주로 가는 비율" in log,
          "요약 앞에 단계별 시간")
    check("그룹을 만들 곳: %s" % os.path.join(workdir, "model.sim") in log,
          "그룹을 만들 곳(.sim)을 알림")
    check(log.count("-> 만듦 (라벨 ") == 4 and "[RAD]_External_Top         요소    100 개  (top 면이 외부 열환경을 봄)  -> 만듦 (라벨 1, 그룹 안 요소 100 개)" in log,
          "그룹 줄마다 만든 결과 · 다시 찾은 요소 수")
    check("그룹 4 개를 만들었습니다 (model.sim 에서 다시 찾아 확인)" in log,
          "요약에 만든 그룹 수 (다시 찾아 확인)")
    check("버전 0.9.15 (2026-12-03)" in log, "버전")


def test_groups_hold_only_2d_elements(workdir):
    print("\n[1b] 그룹에는 2D 요소만 - 3D 는 종류 · 메시 이름을 잘못 읽어도 넣지 않는다")
    model = spacecraft()
    mislabeled = CAE.MeshCollector("2d_mesh(9)")          # 메시 이름이 2D 인 척
    model.hexa([(60, 60, 10), (70, 60, 10), (70, 70, 10), (60, 70, 10),
                (60, 60, 20), (70, 60, 20), (70, 70, 20), (60, 70, 20)],
               mislabeled, element_type="Element")
    model.hexa([(60, 60, 30), (70, 60, 30), (60, 70, 30), (65, 65, 40)],
               mislabeled, element_type="Element")     # 4 절점 사면체
    occurrences = [fem_occurrence("D:/cae/Spacecraft_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences)
    types = set()
    for group in sim.CaeGroups:
        for element in group.GetEntities():
            types.add(element.ElementType)
    check(types == {"CQUAD4"}, "그룹의 요소는 전부 2D (실제 %s)" % sorted(types))
    check("3D 로 본 요소 2 개 - 그룹에 넣지 않음" in log, "잘못 읽힌 3D 를 알림")
    check("그룹에는 2D 요소만: 2D" in log, "요약에 2D 만이라고")


def test_one_ray_and_dry_run(workdir):
    print("\n[2] 광선 8 개로도 같은 답, dry run 은 만들지 않음")
    model = spacecraft()
    occurrences = [fem_occurrence("D:/cae/Spacecraft_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"view_rays": 8})
    check(members(sim, model, "[RAD]_Internal_Bottom").get("box") == 96,
          "광선 8 개로도 상자 안쪽은 내부")
    sim, session, log = run(workdir, occurrences, {"dry_run": True})
    check(len(list(sim.CaeGroups)) == 0 and "DRY RUN" in log, "dry run 은 개수만")


def test_existing_group_is_left_alone(workdir):
    print("\n[3] 이름이 같은 그룹이 있으면 건너뛰고 알린다, 제외한 FEM 은 넣지 않는다")
    model = spacecraft()
    occurrences = [fem_occurrence("D:/cae/Spacecraft_fem1.fem", model.elements)]
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    builder = sim.CaeGroups.CreateGroupBuilder(None)
    builder.Name = "[RAD]_External_Top"
    builder.Commit()
    with io.open(os.path.join(workdir, "radiation_groups.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": False}))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    check("이미 있어 건너뛴 그룹: [RAD]_External_Top" in log, "건너뛰었다고 알림")
    check("-> [건너뜀] 이름이 같은 그룹이 이미 있음" in log, "그룹 줄 끝에 건너뛴 이유")
    check(len([group for group in sim.CaeGroups if "Check" not in group.Name]) == 4,
          "나머지 세 그룹은 만듦 (점검 그룹 말고)")
    sim, session, log = run(workdir, occurrences, {"exclude_fems": ["Spacecraft"]})
    check(len(list(sim.CaeGroups)) == 0, "제외한 FEM 의 요소는 그룹에 넣지 않음")


def lidded_box(lift):
    """바닥 · 벽 네 개 (0~100, 법선이 바깥) 와 lift mm 띄운 뚜껑 (법선 +z)."""
    model = Model()
    wall = CAE.MeshCollector("ThinShell(1)")
    grid_face(model, "floor", (0, 0, 0), (0, 100, 0), (100, 0, 0), 4, wall)
    grid_face(model, "wall", (0, 0, 0), (100, 0, 0), (0, 0, 100), 4, wall)
    grid_face(model, "wall", (0, 100, 0), (0, 0, 100), (100, 0, 0), 4, wall)
    grid_face(model, "wall", (0, 0, 0), (0, 0, 100), (0, 100, 0), 4, wall)
    grid_face(model, "wall", (100, 0, 0), (0, 100, 0), (0, 0, 100), 4, wall)
    grid_face(model, "lid", (0, 0, 100 + lift), (100, 0, 0), (0, 100, 0), 4, wall)
    return model


def test_view_to_space_decides(workdir):
    print("\n[5] 뚜껑을 띄운 상자: 틈 (0.5 · 1mm) 으로만 이어진 안은 닫힌 공간이고 공간 전체가 우주로"
          " 가는 비율이 작아 통째로 내부, 6mm 틈이면 많이 새는 공간이라 통째로 외부, 40mm 띄우면"
          " 열린 공간. external_view 0 (2.2: 하나라도 보이면) 이면 틈이 view_min_opening (1mm)"
          " 보다 넓을 때 뚜껑 밑에서 옆으로 보여 외부")
    for lift in (0.5, 1.0):
        model = lidded_box(lift)
        occurrences = [fem_occurrence("D:/cae/Box_fem1.fem", model.elements)]
        sim, session, log = run(workdir, occurrences, {"design_contacts": False})
        inside = members(sim, model, "[RAD]_Internal_Bottom")
        check(inside == {"floor": 16, "lid": 16, "wall": 64},
              "%.1fmm 틈: 바닥 · 벽 · 뚜껑 안쪽이 다 내부 - 한 공간이라 통째로 (실제 %s)"
              % (lift, inside))
    check("외부 / 내부 기준 (공간마다): 1) 면 앞 공간이 바깥과 30mm 이상 열린 곳으로 이어져 있으면"
          " 외부 - 좁은 틈 (1.0mm 이상) 은 틈을 따라가 틈이 열린 공간으로" in log
          and "2) 닫힌 공간 (그보다 작은 구멍 · 틈으로만 이어진 곳) 은 공간 전체가 우주로 가는 비율"
          " (View Factor, 면적 평균) 이 1.0% 이상이면 공간 전체 외부, 아니면 전체 내부" in log,
          "기준을 알림")
    check(re.search(r"#2 +면 +96 개, 비율 +0\.\d\d% -> 내부", log) is not None,
          "닫힌 공간마다 면 수 · 비율 · 판정을 알림")

    model = lidded_box(6.0)
    occurrences = [fem_occurrence("D:/cae/Box_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False})
    outside = members(sim, model, "[RAD]_External_Bottom")
    leaky = members(sim, model, "[RAD]_Check_LeakySpace")
    check(outside == {"floor": 16, "lid": 16, "wall": 64} and leaky == outside,
          "6mm 틈: 공간 전체가 1%% 넘게 새어 바닥 · 벽 · 뚜껑 안쪽이 통째로 외부"
          " ([RAD]_Check_LeakySpace) (실제 %s / %s)" % (outside, leaky))
    check("-> 외부 (새는 공간)" in log and "새는 닫힌 공간 96" in log, "새는 공간이라고 알림")

    model = lidded_box(1.0)
    occurrences = [fem_occurrence("D:/cae/Box_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "external_view": 0,
                                                   "view_min_opening": 2.0})
    inside = members(sim, model, "[RAD]_Internal_Bottom")
    check(inside.get("floor") == 16 and inside.get("lid") == 16
          and inside.get("wall", 0) == 64,
          "external_view 0, 1mm 틈: view_min_opening (2mm) 보다 좁은 틈이라 안쪽은 내부 (실제 %s)"
          % inside)
    check("외부 = 우주가 보이는 방향이 하나라도 있음 (external_view 0" in log
          and "2.0mm 보다 좁은 틈으로만 우주가 보여 내부로 둔 면" in log,
          "하나라도 보이면 기준 · 좁은 틈으로만 보여 내부로 둔 면 수를 알림")
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "external_view": 0,
                                                   "view_min_opening": 0})
    outside = members(sim, model, "[RAD]_External_Bottom")
    check(outside.get("lid") == 16,
          "external_view 0 · view_min_opening 0: 뚜껑 아랫면은 1mm 틈으로 비스듬히 하늘이 보여"
          " 외부 (실제 %s)" % outside)
    model = lidded_box(3.0)
    occurrences = [fem_occurrence("D:/cae/Box_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "external_view": 0})
    outside = members(sim, model, "[RAD]_External_Bottom")
    check(outside.get("lid") == 16 and outside.get("wall", 0) >= 12,
          "external_view 0, 3mm 틈: 뚜껑 아랫면 · 위쪽 벽 안쪽은 틈으로 옆으로 하늘이 보여 외부"
          " (실제 %s)" % outside)

    model = lidded_box(40.0)
    occurrences = [fem_occurrence("D:/cae/Box_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False})
    outside = members(sim, model, "[RAD]_External_Bottom")
    check(outside.get("lid") == 16, "40mm 띄운 뚜껑 아랫면은 옆으로 우주가 보여 외부 (실제 %s)"
          % outside)


def louvered_box():
    """
    +x 벽 대신 45도 루버(판 10 장, x 100~110)가 달린 상자. 축(+x) 방향으로는 판이 다 막지만
    45도 위로는 판 사이로 밖이 보인다. 안에 +x 를 보는 판 (x = 60).
    """
    model = Model()
    wall = CAE.MeshCollector("ThinShell(1)")
    grid_face(model, "box", (0, 0, 0), (0, 100, 0), (100, 0, 0), 4, wall)        # 바닥
    grid_face(model, "box", (0, 0, 100), (100, 0, 0), (0, 100, 0), 4, wall)      # 천장
    grid_face(model, "box", (0, 0, 0), (100, 0, 0), (0, 0, 100), 4, wall)        # -y
    grid_face(model, "box", (0, 100, 0), (0, 0, 100), (100, 0, 0), 4, wall)      # +y
    grid_face(model, "box", (0, 0, 0), (0, 0, 100), (0, 100, 0), 4, wall)        # -x
    for z in range(0, 100, 10):
        grid_face(model, "louver", (100, 0, z), (0, 100, 0), (10, 0, 10), 1, wall)
    grid_face(model, "plate", (60, 30, 30), (0, 40, 0), (0, 0, 40), 2,
              CAE.MeshCollector("ThinShell(2)"))
    return model


def test_oblique_view_through_louvers(workdir):
    print("\n[9] 축 방향으로는 막혔지만 비스듬히 우주가 보이는 면 (루버 뒤) 은 외부 - 루버 상자 안은"
          " 루버로 많이 새는 닫힌 공간이라 통째로 외부")
    model = louvered_box()
    journal = load_journal()
    # 판 40~50 높이의 루버 (x 100 -> 110 에서 z 40 -> 50)
    slat = [journal.triangle((100.0, 0.0, 40.0), (100.0, 100.0, 40.0),
                             (110.0, 100.0, 50.0), 0),
            journal.triangle((100.0, 0.0, 40.0), (110.0, 100.0, 50.0),
                             (110.0, 0.0, 50.0), 0)]
    occurrences = [fem_occurrence("D:/cae/Box_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False})
    top_out = members(sim, model, "[RAD]_External_Top")
    bottom_out = members(sim, model, "[RAD]_External_Bottom")
    check(top_out.get("plate") == 4,
          "루버를 보는 판 앞면은 외부 (축 방향은 막혔지만 45도로 보임) (실제 %s)" % top_out)
    check(bottom_out.get("plate") == 4 and bottom_out.get("box") == 80,
          "판 뒷면 (막힌 -x 벽을 봄) 과 상자 안쪽도 외부 - 같은 공간 (실제 %s)" % bottom_out)
    check(members(sim, model, "[RAD]_Check_LeakySpace").get("plate") == 4
          and "-> 외부 (새는 공간)" in log, "새는 공간이라 통째로 외부 ([RAD]_Check_LeakySpace)")
    # 판 앞에서 +x (축 방향) 로 쏘면 루버 판에 막힌다 - 축으로만 보면 막힌 면
    grid = journal.Grid([journal.triangle_box(tri) for tri in slat], 4)
    reach = journal.first_hit(grid, slat, (60.0, 50.0, 45.0), (1.0, 0.0, 0.0), -9)
    check(reach is not None and abs(reach - 45.0) < 1e-6,
          "축 방향 광선은 루버 판(x=105)에 막힘 (실제 %s)" % reach)


def test_speed_on_a_larger_model(workdir):
    print("\n[4] 요소 2 만 개 가까이도 몇십 초 안에")
    model = Model()
    box_faces(model, "box", (0, 0, 0), (1000, 1000, 1000), 40,
              CAE.MeshCollector("ThinShell(1)"))
    for z in (250, 500, 750):
        grid_face(model, "shelf", (100, 100, z), (800, 0, 0), (0, 800, 0), 30,
                  CAE.MeshCollector("ThinShell(2)"))
    occurrences = [fem_occurrence("D:/cae/Big_fem1.fem", model.elements)]
    started = time.time()
    sim, session, log = run(workdir, occurrences,
                            {"element_label_limit": 30000})
    spent = time.time() - started
    check(members(sim, model, "[RAD]_External_Top").get("box") == 6 * 40 * 40,
          "상자 바깥은 전부 외부")
    print("    (요소 %d 개, %.1f 초)" % (len(model.elements), spent))
    check(spent < 240, "시간 %.1f 초" % spent)


def contact_model():
    """
    구조 설계: 판 Panel (z 3~8, 100x100) 아래에 브래킷 Bracket (z 0~3, 40x40) 이 맞닿고
    볼트 하나. FEM: 둘 다 중립면 (브래킷 z=1.5 4x4, 판 z=5.5 10x10), 법선 +z.
    판 위 z=20 에 선반 Shelf (판 두께 밖 - 빼면 안 됨).
    """
    import nx_bolt_tests as harness
    components = [harness.plate("Panel", 3.0, 8.0),
                  harness.plate("Bracket", 0.0, 3.0, x=(-20.0, 20.0),
                                y=(-20.0, 20.0)),
                  harness.bolt("BOLT_M3X10", 10.0, 10.0, z_low=-2.0, z_high=7.0)]
    harness.drill(components)
    model = Model()
    grid_face(model, "bracket", (-20, -20, 1.5), (40, 0, 0), (0, 40, 0), 4,
              CAE.MeshCollector("ThinShell(1)"))
    grid_face(model, "panel", (-50, -50, 5.5), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("ThinShell(2)"))
    grid_face(model, "shelf", (-20, -20, 20.0), (40, 0, 0), (0, 40, 0), 2,
              CAE.MeshCollector("ThinShell(3)"))
    return harness, components, model


def run_with_design(workdir, components, model, harness, config=None, occurrences=None):
    """.sim 과 구조 설계 어셈블리를 함께 열고 (Thermal Coupling 처럼) 실행한다."""
    from NXOpen import Assemblies
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir, "sweep": False}))
    settings = {"dry_run": False,
                "scan_path": os.path.join(REPO, "journal", "nx_boltscan.py"),
                # (3.31) 기본은 끔 - 시험은 FEM 형상과 견준 줄도 본다 (결과는 같음)
                "space_compare": True}
    settings.update(config or {})
    if "space_method" not in settings and "spaces" not in settings:
        settings["space_method"] = "legacy"
    with io.open(os.path.join(workdir, "radiation_groups.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(settings, ensure_ascii=False))
    harness.register_origins(components)
    NXOpen.Session._instance = None
    root = Assemblies.Component("ROOT", children=components)
    design = NXOpen.AssemblyPart(os.path.join(workdir, "design.prt"), root)
    occurrences = occurrences or [fem_occurrence("D:/cae/Structure_fem1.fem", model.elements)]
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, design], work_is_prt=False)
    load_journal().main()
    return sim, session, "\n".join(session.ListingWindow.lines)


def test_design_contacts_are_left_out(workdir):
    print("\n[6] 구조 설계에서 맞닿은 면(판-브래킷)을 향한 요소 면은 그룹에서 뺀다")
    harness, components, model = contact_model()

    def sides(sim):
        groups = {}
        for name in ("[RAD]_External_Top", "[RAD]_External_Bottom",
                     "[RAD]_Internal_Top", "[RAD]_Internal_Bottom"):
            groups[name] = members(sim, model, name)
        top = dict((key, groups["[RAD]_External_Top"].get(key, 0)
                    + groups["[RAD]_Internal_Top"].get(key, 0))
                   for key in ("bracket", "panel", "shelf"))
        bottom = dict((key, groups["[RAD]_External_Bottom"].get(key, 0)
                       + groups["[RAD]_Internal_Bottom"].get(key, 0))
                      for key in ("bracket", "panel", "shelf"))
        return top, bottom

    sim, session, log = run_with_design(workdir, components, model, harness)
    check("1 단계: 설계 접촉면 - 볼트 스캔" in log and "2 단계: Radiation 그룹" in log,
          "스캔을 먼저 돌려 설계 접촉면을 얻음")
    check(os.path.isfile(os.path.join(workdir, "nx_bolt_scan_contacts.csv")),
          "스캔이 nx_bolt_scan_contacts.csv 를 씀")
    check("설계 형상" not in log and "UF Facet" not in log,
          "설계 형상 (UF Facet) 은 쓰지 않음 - View 는 FEM 으로")
    top, bottom = sides(sim)
    check(top["bracket"] == 0 and bottom["bracket"] == 16,
          "브래킷: 윗면(판에 맞닿음)은 빼고 아랫면 16 개만 (실제 top %d, bottom %d)"
          % (top["bracket"], bottom["bracket"]))
    check(top["panel"] == 100 and bottom["panel"] == 100 - 16,
          "판: 윗면 100 개, 아랫면은 브래킷이 닿은 16 개를 빼고 84 개 (실제 %d / %d)"
          % (top["panel"], bottom["panel"]))
    check(top["shelf"] == 4 and bottom["shelf"] == 4,
          "판 두께 밖의 선반은 그대로 양면 (실제 %d / %d)" % (top["shelf"], bottom["shelf"]))
    check("맞닿은 면 (FEM 법선 1.0mm 안) 0" in log, "요약에 맞닿은 면 수")
    check("설계 접촉 (구조 모델에서 맞닿은 면을 향함) 32 면 뺌 - 접촉면 1 곳" in log,
          "요약에 설계 접촉으로 뺀 면 수")
    scan_part = log.split("1 단계")[1].split("2 단계")[0]
    check("[3] 조인트 목록" not in scan_part and "W/K" not in scan_part
          and "설계 접촉면: 1 곳" in scan_part and "  시간    :" in scan_part
          and "  어셈블리 :" in scan_part,
          "조용한 스캔: 조인트 목록 · 커플링 값은 창에 없고 요점만 (어셈블리 · 접촉면 · 시간)")
    report = os.path.join(workdir, "nx_bolt_scan_report.txt")
    check(os.path.isfile(report) and "[3] 조인트 목록" in io.open(
        report, encoding="utf-8").read(), "스캔 보고서 전체는 nx_bolt_scan_report.txt 에")
    timing = [line for line in log.splitlines() if line.startswith("  시간: ")]
    check(len(timing) == 1 and "설계 접촉면 (볼트 스캔)" in timing[0]
          and "요소 읽기 (120 개)" in timing[0]
          and "면 가르기" in timing[0] and "그룹 만들기" in timing[0],
          "요약에 단계별 시간 (%s)" % (timing[0] if timing else "없음"))

    sim, session, log = run_with_design(workdir, components, model, harness,
                                        {"design_contacts": False})
    top, bottom = sides(sim)
    check(bottom["panel"] == 100, "design_contacts: false 면 다 넣음")
    check("설계 접촉은 빼지 않았습니다: 끔" in log, "끈 것을 알림")

    # 설계에는 브래킷이 맞닿아 있지만 FEM 에는 브래킷이 없다 - 판 아랫면은 FEM 에서 드러나
    # 있으므로 빼지 않는다 (설계 윤곽이 FEM 보다 넓은 곳)
    bare = Model()
    grid_face(bare, "panel", (-50, -50, 5.5), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("ThinShell(2)"))
    sim, session, log = run_with_design(workdir, components, bare, harness,
                                        {"create_radiation": False})
    below = sum(members(sim, bare, name).get("panel", 0)
                for name in ("[RAD]_External_Bottom", "[RAD]_Internal_Bottom"))
    check(below == 100 and "설계 접촉 (구조 모델에서 맞닿은 면을 향함) 0 면 뺌" in log,
          "FEM 에 상대 부품이 없으면 설계 접촉이어도 판 아랫면 100 개 다 넣음 (실제 %d)" % below)
    unknown = [line for line in log.splitlines() if "FEM 파일 · 메시 이름에 없는 것" in line]
    check(len(unknown) == 1 and unknown[0].endswith(": Bracket, Panel"),
          "(3.16) 설계 부품 이름이 FEM 파일 · 메시 이름에 없으면 요약에 (거리만 씀) (실제 %s)"
          % unknown)
    check("  설계 접촉면 위인데 못 뺀 면 (쌍마다 - 앞이 빔: 설계 윤곽이 FEM 보다 넓은 곳," in log
          and "    Bracket - Panel : 앞이 빔 16" in log,
          "창에 설계 접촉면 위인데 못 뺀 면 - 쌍 · 까닭 (실제 %s)"
          % [line for line in log.splitlines() if "앞이 빔" in line])


def test_gap_between_unit_and_structure(workdir):
    print("\n[13] 구조물과 내부 부품 사이 2mm 틈 (FEM) 은 맞닿음이 아니다 - 서로 보는 면이라 그룹에"
          " 들어간다. 0.8mm 는 contact_gap (1mm) 안이라 맞닿음")

    def run_gap(gap, config=None):
        model = Model()
        grid_face(model, "structure", (-50, -50, 0.0), (100, 0, 0), (0, 100, 0), 10,
                  CAE.MeshCollector("ThinShell(1)"))
        unit = Model()
        grid_face(unit, "unit", (-20, -20, gap), (40, 0, 0), (0, 40, 0), 4,
                  CAE.MeshCollector("ThinShell(2)"))
        occurrences = [fem_occurrence("D:/cae/Structure_fem1.fem", model.elements),
                       fem_occurrence("D:/cae/Unit_fem1.fem", unit.elements)]
        settings = {"design_contacts": False, "create_radiation": False}
        settings.update(config or {})
        sim, session, log = run(workdir, occurrences, settings)
        unit_bottom = sum(members(sim, unit, name).get("unit", 0)
                          for name in ("[RAD]_External_Bottom", "[RAD]_Internal_Bottom"))
        under = sum(members(sim, model, name).get("structure", 0)
                    for name in ("[RAD]_External_Top", "[RAD]_Internal_Top"))
        return unit_bottom, under, log

    unit_bottom, under, log = run_gap(2.0, {"explain_elements": ["Unit:1"]})
    check(unit_bottom == 16 and under == 100,
          "2mm 틈: 부품 아랫면 16 개 · 구조물 윗면 100 개 (부품 밑 16 개 포함) 가 그룹에 들어감"
          " (실제 %d / %d)" % (unit_bottom, under))
    check("  Element 1 (Unit)" in log and "    bottom : " in log, "요소 진단")
    unit_bottom, under, log = run_gap(0.8)
    check(unit_bottom == 0 and under == 84,
          "0.8mm 틈: contact_gap (1mm) 안이라 맞닿음 (실제 %d / %d)" % (unit_bottom, under))
    unit_bottom, under, log = run_gap(0.8, {"contact_gap": 0.5})
    check(unit_bottom == 16 and under == 100,
          "contact_gap 0.5mm 면 0.8mm 틈도 그룹에 (실제 %d / %d)" % (unit_bottom, under))


def window_box(window=1):
    """
    닫힌 상자 (0~200, 벽 요소 법선이 바깥, 20mm 요소) 의 +x 벽 가운데에 창 하나 (window x
    window 요소 = 20 x window mm). 상자 안 어느 면에서든 창이 보이지만 (볼록한 상자), 멀리서는
    좁은 각으로만.
    """
    model = Model()
    wall = CAE.MeshCollector("ThinShell(1)")
    for name, origin, u, v in (
            ("floor", (0, 0, 0), (0, 200, 0), (200, 0, 0)),
            ("roof", (0, 0, 200), (200, 0, 0), (0, 200, 0)),
            ("wall", (0, 0, 0), (200, 0, 0), (0, 0, 200)),
            ("wall", (0, 200, 0), (0, 0, 200), (200, 0, 0)),
            ("back", (0, 0, 0), (0, 0, 200), (0, 200, 0))):
        grid_face(model, name, origin, u, v, 10, wall)
    for i in range(10):
        for j in range(10):
            if 5 <= i < 5 + window and 5 <= j < 5 + window:
                continue        # 창: y 100~, z 100~
            y0, z0 = 20.0 * i, 20.0 * j
            model.quad("window_wall", [(200, y0, z0), (200, y0 + 20, z0),
                                       (200, y0 + 20, z0 + 20), (200, y0, z0 + 20)], wall)
    return model


def test_small_window_seen_from_far(workdir):
    print("\n[14] 작은 창 (20mm) 이 난 닫힌 상자: 안은 닫힌 공간이고 공간 전체가 우주로 가는 비율이"
          " 작아 (0.2%) 창 옆까지 통째로 내부 (창이 보이는 면은 [RAD]_Check_SmallView 로 보임). 큰"
          " 창 (60mm) 이면 열린 공간이라 외부. external_view 0 이면 창이 보이는 면은 다 외부 (한"
          " 면이 찾은 창을 가까운 면들이 나눠 씀)")
    model = window_box()
    occurrences = [fem_occurrence("D:/cae/Window_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False})
    inside = members(sim, model, "[RAD]_Internal_Bottom")
    far = [element for element in model.elements
           if model.names.get(id(element)) != "window_wall"
           and max(node.Coordinates.X for node in element.GetNodes()) <= 140.0]
    internal = set(members_elements(sim, "[RAD]_Internal_Bottom"))
    kept = len([element for element in far if element in internal])
    check(len(far) == 380 and kept == 380 and inside == {
        "floor": 100, "roof": 100, "wall": 200, "back": 100, "window_wall": 99},
          "창 옆까지 안쪽 599 면이 다 내부 - 한 공간이라 통째로 (실제 %d / 380, %s)"
          % (kept, inside))
    check(re.search(r"#2 +면 +599 개, 비율 +0\.[0-4]\d% -> 내부", log) is not None,
          "공간 전체가 우주로 가는 비율 (0.2% 언저리) 을 알림")
    small = members(sim, model, "[RAD]_Check_SmallView")
    check(sum(small.values()) > 0 and "[RAD]_Check_SmallView" in log,
          "우주가 조금 보이지만 내부로 둔 요소는 [RAD]_Check_SmallView 그룹 (실제 %s)" % small)

    def outside_of(sim):
        found = set()
        for element in members_elements(sim, "[RAD]_External_Bottom"):
            if model.names.get(id(element)) != "window_wall":
                found.add(element)
        return found

    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False,
                                                   "external_view": 0})
    seen = outside_of(sim)
    near = [element for element in model.elements
            if model.names.get(id(element)) != "window_wall"
            and max(node.Coordinates.X for node in element.GetNodes()) <= 180.0]
    check(len(near) == 460 and all(element in seen for element in near),
          "external_view 0: 창이 난 벽에서 20mm 넘게 떨어진 안쪽 460 면이 다 외부 (실제 %d)"
          % len([element for element in near if element in seen]))
    check("가까운 면이 찾은 창으로" in log, "나눠 쓴 수를 알림")
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False,
                                                   "external_view": 0,
                                                   "view_min_opening": 0})
    check(len(outside_of(sim)) == 500,
          "external_view 0 · view_min_opening 0: 창 바로 옆까지 500 면 다 외부 (실제 %d)"
          % len(outside_of(sim)))

    model = window_box(window=3)
    occurrences = [fem_occurrence("D:/cae/Window_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False})
    seen = outside_of(sim)
    check(len(seen) == 500, "큰 창 (60mm): 상자 안이 열린 공간이라 안쪽 500 면 다 외부 (실제 %d)"
          % len(seen))


def baffle():
    """
    원통 Baffle: 축 +z, 반지름 50, z 0~200, 앞 (z=200) 이 열리고 뒤 (z=0) 는 판 (120x120) 으로
    막힘. 안에 날개 (vane) 두 장 (z 70 · 140, 안쪽 반지름 30). 법선: 원통은 바깥, 날개 · 뒤판은
    +z (앞).
    """
    model = Model()
    mesh = CAE.MeshCollector("ThinShell(1)")
    n = 24
    for i in range(n):
        a0, a1 = 2.0 * math.pi * i / n, 2.0 * math.pi * (i + 1) / n
        c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
        for j in range(8):
            z0, z1 = 25.0 * j, 25.0 * (j + 1)
            model.quad("tube", [(50 * c0, 50 * s0, z0), (50 * c1, 50 * s1, z0),
                                (50 * c1, 50 * s1, z1), (50 * c0, 50 * s0, z1)], mesh)
        for z in (70.0, 140.0):
            model.quad("vane", [(30 * c0, 30 * s0, z), (50 * c0, 50 * s0, z),
                                (50 * c1, 50 * s1, z), (30 * c1, 30 * s1, z)], mesh)
    grid_face(model, "back", (-60, -60, 0), (120, 0, 0), (0, 120, 0), 6, mesh)
    return model


def test_baffle_inside_is_external(workdir):
    print("\n[15] Baffle: 안이 입구 (100mm) 로 바깥과 이어진 열린 공간이라 원통 안쪽 · 날개 앞뒤 ·"
          " 뒤판까지 Top · Bottom 다 외부 (날개 뒷면은 우주가 직접 안 보여도 같은 공간)")
    model = baffle()
    occurrences = [fem_occurrence("D:/cae/Baffle_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(top.get("tube") == 192 and bottom.get("tube") == 192,
          "원통 바깥 (Top) · 안쪽 (Bottom) 다 외부 (실제 %s / %s)" % (top, bottom))
    check(top.get("vane") == 48 and bottom.get("vane") == 48,
          "날개 앞 (Top) · 뒤 (Bottom) 다 외부 (실제 %s / %s)" % (top, bottom))
    check(top.get("back") == 36 and bottom.get("back") == 36,
          "뒤판 앞 · 뒤 다 외부 (실제 %s / %s)" % (top, bottom))
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False,
                                                   "external_view": 0})
    inside = members(sim, model, "[RAD]_Internal_Bottom")
    check(inside.get("vane", 0) > 0,
          "external_view 0 (하나라도 보이면) 이면 우주가 직접 안 보이는 날개 뒷면은 내부로 빠짐"
          " (실제 %s)" % inside)


def test_bracket_over_a_panel_and_unit_over_the_floor(workdir):
    print("\n[16] 위성 (닫힌 상자) 윗판 위 1.98mm 에 뜬 'ㄷ' 브래킷: 아랫변이 판을 보는 면 (Top) 과"
          " 그 밑 판 윗면은 틈을 따라가면 바깥이라 외부. 안의 부품 밑 2mm 틈은 닫힌 공간 (위성"
          " 안) 으로 이어져 내부")
    structure, bracket, unit = Model(), Model(), Model()
    wall = CAE.MeshCollector("ThinShell(1)")
    grid_face(structure, "floor", (0, 0, 0), (0, 200, 0), (200, 0, 0), 10, wall)
    grid_face(structure, "roof", (0, 0, 200), (200, 0, 0), (0, 200, 0), 10, wall)
    grid_face(structure, "wall", (0, 0, 0), (200, 0, 0), (0, 0, 200), 10, wall)
    grid_face(structure, "wall", (0, 200, 0), (0, 0, 200), (200, 0, 0), 10, wall)
    grid_face(structure, "wall", (0, 0, 0), (0, 0, 200), (0, 200, 0), 10, wall)
    grid_face(structure, "wall", (200, 0, 0), (0, 200, 0), (0, 0, 200), 10, wall)
    # 'ㄷ' (+x 로 열림): 아랫변 z = 201.98 (법선 -z, 판을 봄), 윗변 z = 241.98 (+z), 세로 x = 50
    # (-x) - 법선이 바깥으로 이어짐
    mesh = CAE.MeshCollector("ThinShell(2)")
    low = 200.0 + 1.98
    grid_face(bracket, "low", (50, 40, low), (0, 120, 0), (80, 0, 0), 6, mesh)
    grid_face(bracket, "high", (50, 40, low + 40), (80, 0, 0), (0, 120, 0), 6, mesh)
    grid_face(bracket, "web", (50, 40, low), (0, 0, 40), (0, 120, 0), 6, mesh)
    box_faces(unit, "unit", (60, 60, 2), (140, 140, 42), 4, CAE.MeshCollector("ThinShell(3)"))
    occurrences = [fem_occurrence("D:/cae/Bus_fem1.fem", structure.elements),
                   fem_occurrence("D:/cae/Bracket_fem1.fem", bracket.elements),
                   fem_occurrence("D:/cae/Unit_fem1.fem", unit.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "explain_elements": ["Bracket:16", "Unit:1"]})

    def counts(name):
        """그룹 이름 하나, 또는 "[RAD]_Internal*_Top" 처럼 끝이 * 인 이름이면 그 그룹들 합."""
        found = {}
        names = [name]
        if "*" in name:
            head, tail = name.split("*")
            names = [group.Name for group in sim.CaeGroups
                     if group.Name.startswith(head) and group.Name.endswith(tail)]
        for group in names:
            for model in (structure, bracket, unit):
                for key, value in members(sim, model, group).items():
                    found[key] = found.get(key, 0) + value
        return found

    top, bottom = counts("[RAD]_External_Top"), counts("[RAD]_External_Bottom")
    check(top.get("low") == 36 and bottom.get("low") == 36,
          "브래킷 아랫변: 판을 보는 면 (Top, 1.98mm 틈) · 'ㄷ' 안쪽 (Bottom) 다 외부 (실제 %s / %s)"
          % (top, bottom))
    check(top.get("high") == 36 and bottom.get("high") == 36 and top.get("web") == 36
          and bottom.get("web") == 36, "브래킷 윗변 · 세로 양면 외부 (실제 %s / %s)"
          % (top, bottom))
    check(top.get("roof") == 100 and top.get("floor") == 100 and top.get("wall") == 400,
          "위성 겉면은 브래킷 밑 (1.98mm 틈) 까지 다 외부 (실제 %s)" % top)
    inside_top, inside_bottom = counts("[RAD]_Internal*_Top"), counts("[RAD]_Internal*_Bottom")
    # 내부 공간 둘 (3.1): 위성 안 (위성 안쪽 + 부품 바깥) 과 부품 안

    def named(name):
        return dict((key, value) for key, value in counts(name).items() if key != "?")

    check(named("[RAD]_Internal_01_Bottom") == {"roof": 100, "floor": 100, "wall": 400}
          and named("[RAD]_Internal_01_Top") == {"unit": 96}
          and named("[RAD]_Internal_02_Bottom") == {"unit": 96}
          and not named("[RAD]_Internal_02_Top"),
          "내부 공간마다 그룹: 01 = 위성 안쪽 + 부품 바깥, 02 = 부품 안 (실제 %s)"
          % sorted(group.Name for group in sim.CaeGroups))
    check(inside_bottom.get("roof") == 100 and inside_bottom.get("floor") == 100
          and inside_bottom.get("wall") == 400 and not bottom.get("roof"),
          "위성 안쪽은 다 내부 (실제 %s)" % inside_bottom)
    check(inside_top.get("unit") == 96 and inside_bottom.get("unit") == 96,
          "안의 부품: 바깥 (바닥 2mm 위 아랫면 포함) · 안쪽 다 내부 (실제 %s / %s)"
          % (inside_top, inside_bottom))
    check("    top    : 외부 - 앞 공간이 바깥과 30mm 이상 열린 곳으로 이어짐 (열린 공간, 앞 1.98mm"
          " 좁은 틈을 따라가)" in log, "요소 진단: 1.98mm 틈을 따라가 바깥")
    check("앞 공간: 닫힌 공간 #2" in log and "공간 전체 내부" in log,
          "요소 진단: 부품은 위성 안 (닫힌 공간) 이라 내부")
    narrow = members(sim, bracket, "[RAD]_Check_Narrow")
    check(narrow.get("low") == 36, "앞이 좁은 면은 [RAD]_Check_Narrow 로 보임 (실제 %s)" % narrow)

    # 공간을 보지 않고 면마다 우주로 가는 비율로만 (open_space_size 0 - 2.3 의 틈 판정) 이면
    # 1.98mm 틈을 보는 아랫변은 비율이 작아 내부로 빠진다
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "open_space_size": 0})
    check(counts("[RAD]_Internal*_Top").get("low", 0) >= 30,
          "open_space_size 0 (면마다 비율로만) 이면 1.98mm 틈을 보는 아랫변은 거의 내부 (실제 %s)"
          % counts("[RAD]_Internal*_Top"))


def coated_block(model, tag, low, high, step, jitter, rng, meshes=None, skip=None):
    """
    육면체 메시 블록 + Surface Coating (겉면 사각 쉘, 절점 같이 씀, 법선 바깥). 위 · 아래 면
    절점을 jitter mm 안에서 흔들어 면이 조금 휘게 (실제 곡면 메시처럼). 코팅 쉘 이름은
    tag_top / tag_bottom / tag_edge.
    """
    n = [max(1, int(round((high[k] - low[k]) / step))) for k in range(3)]
    d = [(high[k] - low[k]) / n[k] for k in range(3)]
    nodes = {}

    def node(i, j, k):
        if (i, j, k) not in nodes:
            point = [low[0] + i * d[0], low[1] + j * d[1], low[2] + k * d[2]]
            if k in (0, n[2]):
                point[2] += rng.uniform(-jitter, jitter)
            nodes[(i, j, k)] = point
        return nodes[(i, j, k)]

    solid, coat = (CAE.MeshCollector(meshes[0]), CAE.MeshCollector(meshes[1])) if meshes \
        else (CAE.MeshCollector("Solid(9)"), CAE.MeshCollector("Surface Coat(9)"))
    cells = set((i, j, k) for i in range(n[0]) for j in range(n[1]) for k in range(n[2])
                if skip is None or not skip(tuple(low[a] + ((i, j, k)[a] + 0.5) * d[a]
                                                  for a in range(3))))
    for i, j, k in sorted(cells):
        model.hexa([node(i, j, k), node(i + 1, j, k), node(i + 1, j + 1, k),
                    node(i, j + 1, k), node(i, j, k + 1), node(i + 1, j, k + 1),
                    node(i + 1, j + 1, k + 1), node(i, j + 1, k + 1)], solid)
    for i, j, k in sorted(cells):
        for step_to, quad, name in (
                ((0, 0, 1), [(i, j, k + 1), (i + 1, j, k + 1), (i + 1, j + 1, k + 1),
                             (i, j + 1, k + 1)], "top"),
                ((0, 0, -1), [(i, j, k), (i, j + 1, k), (i + 1, j + 1, k), (i + 1, j, k)],
                 "bottom"),
                ((1, 0, 0), [(i + 1, j, k), (i + 1, j + 1, k), (i + 1, j + 1, k + 1),
                             (i + 1, j, k + 1)], "edge"),
                ((-1, 0, 0), [(i, j, k), (i, j, k + 1), (i, j + 1, k + 1), (i, j + 1, k)],
                 "edge"),
                ((0, 1, 0), [(i, j + 1, k), (i, j + 1, k + 1), (i + 1, j + 1, k + 1),
                             (i + 1, j + 1, k)], "edge"),
                ((0, -1, 0), [(i, j, k), (i + 1, j, k), (i + 1, j, k + 1), (i, j, k + 1)],
                 "edge")):
            if (i + step_to[0], j + step_to[1], k + step_to[2]) in cells:
                continue
            # 코팅 쉘은 꼭짓점 하나 돌린 순서 (3D 면과 사각형 대각선이 다르게)
            model.quad("%s_%s" % (tag, name), [node(*corner) for corner in quad[1:] + quad[:1]],
                       coat)


def test_coated_stack_with_a_spacer(workdir):
    print("\n[17] 판 A (100x100x5t) 위 가운데 Spacer B (10x10x5t), 그 위 판 C: 솔리드 + Surface"
          " Coating, 겉면이 조금 휜 육면체 메시. A 윗면은 Spacer 밑 10x10 만 빼고 다 외부 - 코팅"
          " 쉘 바로 앞에 뜬 제 솔리드 면을 맞닿음 · 재료 안으로 보지 않는다")
    import random
    rng = random.Random(5)
    plate_a, spacer, plate_c = Model(), Model(), Model()
    coated_block(plate_a, "A", (0, 0, 0), (100, 100, 5), 5.0, 0.2, rng)
    coated_block(spacer, "B", (45, 45, 5), (55, 55, 10), 5.0, 0.2, rng)
    coated_block(plate_c, "C", (0, 0, 10), (100, 100, 15), 5.0, 0.2, rng)
    occurrences = [fem_occurrence("D:/cae/PlateA_fem1.fem", plate_a.elements),
                   fem_occurrence("D:/cae/SpacerB_fem1.fem", spacer.elements),
                   fem_occurrence("D:/cae/PlateC_fem1.fem", plate_c.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False})
    top_a = members(sim, plate_a, "[RAD]_External_Top")
    top_c = members(sim, plate_c, "[RAD]_External_Top")
    check(top_a.get("A_top") == 400 - 4 and top_a.get("A_bottom") == 400
          and top_a.get("A_edge") == 80,
          "A 윗면은 Spacer 밑 4 개만 빼고 396 개, 아랫면 · 옆면 다 외부 (실제 %s)" % top_a)
    check(top_c.get("C_bottom") == 400 - 4 and top_c.get("C_top") == 400,
          "C 아랫면 (A 를 봄) 396 개 · 윗면 다 외부 (실제 %s)" % top_c)
    inside = members(sim, plate_a, "[RAD]_Internal_Top")
    check(not inside, "A 는 내부 그룹에 없음 (실제 %s)" % inside)
    excluded = members(sim, plate_a, "[RAD]_Check_Excluded")
    excluded.pop("?", None)                 # B · C 의 요소
    check(excluded == {"A_top": 4} and "어느 그룹에도 안 든 요소 16 개" in log
          and "재료 안 " in log, "Spacer 에 닿은 A 윗면 4 개만 양면 다 빠짐 ([RAD]_Check_Excluded - B 8 · C 4 와 함께"
          " 16 개) (실제 %s)" % excluded)
    check("코팅 쉘과 겹친" in log and "빼는 면: 맞닿음 0" in log,
          "코팅과 겹친 3D 겉면은 코팅 쉘로, 맞닿음 0 (실제 로그 %s)"
          % [line for line in log.splitlines() if "빼는 면" in line])


def test_thin_plate_on_a_coated_board(workdir):
    print("\n[18] PCB (솔리드 + Surface Coating, 1.6t) 에 붙은 0.5t 판: 판에 덮인 PCB 윗면은 빠지고"
          " (맞닿음 · 재료 안), 나머지만 외부 - 판이 얇은 솔리드여도, PCB 면에 그린 쉘이어도")
    import random
    board_count = 20 * 12

    def covered(element):
        xs = [node.Coordinates.X for node in element.GetNodes()]
        ys = [node.Coordinates.Y for node in element.GetNodes()]
        return 20 <= sum(xs) / len(xs) <= 60 and 10 <= sum(ys) / len(ys) <= 50

    for kind in ("solid", "solid4", "shell"):
        board, plate = Model(), Model()
        coated_block(board, "P", (0, 0, 0), (100, 60, 1.6), 5.0, 0.0, random.Random(1))
        if kind.startswith("solid"):
            # 맨 솔리드 판 (코팅 없음) - solid 는 PCB 메시와 절점이 겹침, solid4 는 4mm 로 어긋남
            mesh = CAE.MeshCollector("Solid(8)")
            step = 5.0 if kind == "solid" else 4.0
            count = int(round(40 / step))
            for i in range(count):
                for j in range(count):
                    x0, y0 = 20 + step * i, 10 + step * j
                    x1, y1 = x0 + step, y0 + step
                    plate.hexa([(x0, y0, 1.6), (x1, y0, 1.6), (x1, y1, 1.6), (x0, y1, 1.6),
                                (x0, y0, 2.1), (x1, y0, 2.1), (x1, y1, 2.1), (x0, y1, 2.1)],
                               mesh)
        else:
            # PCB 면 위에 그린 쉘 (메시가 PCB 코팅과 어긋남)
            grid_face(plate, "plate", (20, 10, 1.6), (40, 0, 0), (0, 40, 0), 9,
                      CAE.MeshCollector("ThinShell(8)"))
        occurrences = [fem_occurrence("D:/cae/PCB1_fem1.fem", board.elements),
                       fem_occurrence("D:/cae/Plate_fem1.fem", plate.elements)]
        sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                       "create_radiation": False})
        shown = set(members_elements(sim, "[RAD]_External_Top"))
        tops = [element for element in board.elements
                if board.names.get(id(element)) == "P_top"]
        under = [element for element in tops if covered(element)]
        open_tops = [element for element in tops if not covered(element)]
        check(len(tops) == board_count and len(under) == 64
              and not any(element in shown for element in under)
              and all(element in shown for element in open_tops),
              "%s 판: 판에 덮인 PCB 윗면 64 개는 빠지고 나머지 %d 개만 외부 (실제 덮인 것 중 외부 %d,"
              " 나머지 중 외부 %d)" % (kind, len(open_tops),
                                    len([e for e in under if e in shown]),
                                    len([e for e in open_tops if e in shown])))
        if kind == "shell":
            plate_top = members(sim, plate, "[RAD]_External_Top").get("plate", 0)
            check(plate_top == 81, "PCB 면에 그린 판 쉘의 위쪽은 외부 (실제 %d / 81)" % plate_top)


def test_design_facing_rules(workdir):
    print("\n[7] 설계 접촉면을 향한 면: 두께 안 · 접촉면 쪽 · 사이에 다른 요소 없음 · 코팅 쉘 ·"
          " FEM 에도 상대 부품이 앞에 있음 (3.11 - 상대 두께 + design_fem_gap 10mm 까지)")
    journal = load_journal()
    path = os.path.join(workdir, "nx_bolt_scan_contacts.csv")
    with io.open(path, "w", encoding="utf-8-sig") as fh:
        fh.write("first,second,first_side,second_side,first_mm,second_mm,point,"
                 "normal,u,cell,width,gap_mm,area_mm2,rows\n")
        # z=0 평면, x 0~10 · y 0~10 (격자 줄 10 개, 1mm), 아래 부품 2mm, 위 부품 4mm
        fh.write('A,B,-1,1,2.000,4.000,"0,0,0","0,0,1","1,0,0",1.000,10.00,0,100,'
                 '"%s"\n' % "/".join(["0:100"] * 10))
    import run_create_tests
    helpers = journal.load_helpers()
    patches, skipped = journal.load_contacts(helpers, path, dict(journal.DEFAULTS))
    check(len(patches) == 1 and skipped == 0, "접촉면 한 곳을 읽음")
    grid = journal.Grid([patch["box"] for patch in patches], 8)
    settings = (math.cos(math.radians(30.0)), 0.1, 0.3)

    def facing(center, normal, sides):
        shell = {"centroid": center, "normal": normal}
        return journal.design_facing(shell, sides, patches, grid, settings)

    up, down = (0, 0, 1), (0, 0, -1)
    # 광선이 닿는 거리 3.0 = 접촉면까지 1 + 위 부품 중립면 (z=2) 까지 2
    check(facing((5, 5, -1.0), up, [(up, False, 3.0), (down, False, None)])
          == [True, False], "아래 부품 중립면(z=-1): 접촉면 쪽 top 만")
    check(facing((5, 5, -1.0), down, [(down, False, None), (up, False, 3.0)])
          == [False, True], "법선이 반대면 bottom 이 접촉면 쪽")
    check(facing((5, 5, 2.0), up, [(up, False, None), (down, False, 3.0)])
          == [False, True], "위 부품 중립면(z=2): bottom (광선이 접촉면 너머 아래 부품에서 닿음)")
    check(facing((5, 5, -1.0), up, [(up, False, 0.4), (down, False, None)])
          == [False, False], "접촉면 앞에 다른 요소가 있으면 안 뺌")
    check(facing((5, 5, -1.0), up, [(up, False, None), (down, False, None)])
          == [False, False], "FEM 에 상대 부품이 없으면 (광선이 아무 데도 안 닿음) 안 뺌")
    check(facing((5, 5, -1.0), up, [(up, False, 6.0), (down, False, None)])
          == [False, False], "광선이 상대 부품 두께 (4mm+0.5) 너머에서 닿으면 안 뺌")
    check(facing((5, 5, -3.0), up, [(up, False, 5.0), (down, False, None)])
          == [False, False], "아래 부품 두께(2mm+0.5) 밖이면 안 뺌")
    check(facing((5, 5, 4.2), up, [(up, False, None), (down, False, 5.2)])
          == [False, True], "위 부품은 두께 4mm+0.5 안이면 뺌")
    check(facing((15, 5, -1.0), up, [(up, False, 3.0), (down, False, None)])
          == [False, False], "접촉 영역 밖이면 안 뺌")
    check(facing((5, 5, -1.0), (1, 0, 0), [((1, 0, 0), False, None),
                                           ((-1, 0, 0), False, None)])
          == [False, False], "접촉면과 수직인 요소는 안 뺌")
    check(facing((5, 5, 0.0), up, [(up, False, 2.0), (down, True, None)])
          == [True, False], "접촉면 위의 코팅 쉘: 재료 쪽이 아닌 면 (위 부품이 앞에 있음)")
    check(facing((5, 5, 0.0), up, [(up, False, None), (down, True, None)])
          == [False, False], "접촉면 위의 코팅 쉘이라도 FEM 에서 앞이 비었으면 (설계 윤곽이 FEM"
          " 보다 넓은 곳) 안 뺌")
    check(facing((5, 5, 0.0), up, [(up, False, 1.5), (down, False, 30.0)])
          == [True, False], "접촉면 위의 쉘 (양쪽 열림): 상대가 가까운 쪽")
    # (3.11) 설계에서 맞닿은 면은 View 가 없다 - FEM 상대가 상대 두께보다 멀어도 design_fem_gap
    # (10mm) 까지는 뺀다. 앞이 빈 곳 (설계 윤곽이 FEM 보다 넓은 곳) 은 그대로 안 뺌
    loose = settings + (10.0,)
    misses = []

    def facing_loose(center, normal, sides):
        shell = {"centroid": center, "normal": normal}
        return journal.design_facing(shell, sides, patches, grid, loose, None, misses)

    check(facing_loose((5, 5, -1.0), up, [(up, False, 6.0), (down, False, None)])
          == [True, False], "design_fem_gap 10: 상대가 두께 너머 (6mm) 여도 뺌")
    check(facing_loose((5, 5, 0.0), up, [(up, False, 12.0), (down, True, None)])
          == [True, False], "design_fem_gap 10: 접촉면 위 코팅 쉘 앞 12mm (상대 4 + 10 안) 면 뺌")
    del misses[:]
    check(facing_loose((5, 5, -1.0), up, [(up, False, 20.0), (down, False, None)])
          == [False, False] and misses == [(0, "FEM 상대가 멂", 20.0, "", 0)],
          "design_fem_gap 너머 (20mm) 는 안 뺌 - 까닭 'FEM 상대가 멂' (실제 %s)" % misses)
    del misses[:]
    check(facing_loose((5, 5, 0.0), up, [(up, False, None), (down, True, None)])
          == [False, False] and misses == [(0, "앞이 빔", None, "", 0)],
          "앞이 빈 코팅 쉘은 그대로 안 뺌 - 까닭 '앞이 빔' (실제 %s)" % misses)
    del misses[:]
    check(facing_loose((5, 5, -1.0), up, [(up, False, 0.4), (down, False, None)])
          == [False, False] and misses == [(0, "접촉면 앞에 다른 요소", 0.4, "", 0)],
          "접촉면 앞에 다른 요소가 있으면 그대로 안 뺌 (실제 %s)" % misses)
    # (3.16) 앞 요소가 상대 부품인지 가린다 - partner(쪽, 상대 이름) -> (맞음, 앞 요소 부품)
    asked = []

    def facing_with(center, normal, sides, answer):
        shell = {"centroid": center, "normal": normal}

        def partner(k, name):
            asked.append((k, name))
            return answer
        del misses[:]
        return journal.design_facing(shell, sides, patches, grid, loose, None, misses, partner)

    check(facing_with((5, 5, 0.0), up, [(up, False, 5.7), (down, True, None)],
                      (False, "Structure/Baffle")) == [False, False]
          and misses == [(0, "앞 요소가 상대 부품이 아님", 5.7, "Structure/Baffle", 0)]
          and asked[-1] == (0, "B"),
          "(3.16) 앞 5.7mm 요소가 상대 (B) 가 아니라 Baffle 이면 안 뺌 (실제 %s / %s)"
          % (misses, asked))
    check(facing_with((5, 5, 0.0), up, [(up, False, 5.7), (down, True, None)],
                      (True, "Structure/B")) == [True, False],
          "(3.16) 앞 요소가 상대 부품 B 면 뺌")
    check(facing_with((5, 5, -1.0), up, [(up, False, 3.0), (down, False, None)],
                      (False, "Structure/Other")) == [False, False],
          "(3.16) 중립면 요소도 상대 두께 안에서 닿은 것이 다른 부품이면 안 뺌")
    # 설계 이름과 FEM 이름은 버전 꼬리가 달라도 같은 부품 ('[1.0]' 을 와일드카드로 읽지 않음)
    matches = journal.part_matches
    check(matches("STS_Top_Cover [1.1]", "D:/cae/STS_Top_Cover [1.0]_fem1.fem", None)
          and matches("STS_Baffle_Isolator [1.1]", "STS_Baffle_Isolator_fem1.fem", "Solid(1)")
          and matches("Isolator #2", "D:/cae/Structure.fem", "Isolator")
          and matches("Panel (설계)", "Panel [v2]_fem3.fem", None),
          "(3.16) 설계 · FEM 부품 이름은 버전 꼬리 · _fem1 · #번호를 떼고 견줌")
    check(matches("STS_PCB1/DCDC_Converter_2815_G2#2", "D:/cae/STS_PCB1_fem1.fem", "sc_mesh(1)")
          and matches("STS_Base_Plate [1.0]/STS_Base_Plate[1.0]",
                      "STS_Base_Plate [1.0]_fem1.fem", "sc_mesh(1)")
          and matches("Unit/Bracket", "Bracket_fem1.fem", None)
          and not matches("STS_PCB1/DCDC_Converter_2815_G2#2", "STS_PCB10_fem1.fem", None),
          "(3.17) 스캔 이름 'FEM/부품' 은 앞 (FEM) 이나 끝 (부품) 으로 견줌")
    check(not matches("STS_Cover1", "STS_Cover10 [1.0]_fem1.fem", None)
          and not matches("Housing", "Housing_Cover_fem1.fem", "Housing_Cover_solid")
          and not matches("STS_Top_Cover [1.0]", "Structure.fem", "STS_Top_Cover_Plate"),
          "(3.16) 이름이 더 이어지면 다른 부품")


def test_design_facing_on_a_cylinder(workdir):
    print("\n[19] 원통 설계 접촉면 (핀이 구멍에): 원통 면을 향한 요소 면을 뺀다 - 법선은 그 자리의"
          " 반지름 방향, 높이는 절점으로")
    journal = load_journal()
    path = os.path.join(workdir, "nx_bolt_scan_contacts.csv")
    with io.open(path, "w", encoding="utf-8-sig") as fh:
        fh.write("first,second,first_side,second_side,first_mm,second_mm,point,"
                 "normal,u,cell,width,gap_mm,area_mm2,pair,shape,radius,rows\n")
        # 축 Z (원점), 반지름 5, z 0~10 한 바퀴 (둘레 31.4) · 두께 모름 (5mm + 0.5)
        fh.write('Pin,Block,-1,1,,,"0,0,0","0,0,1","1,0,0",0.500,31.50,0,314.2,TC002,'
                 'cylinder,5.000,"%s"\n' % "/".join(["0:315"] * 20))
        # 반쪽 (0 ~ 180 도) 만 맞닿은 곳 - 축 Z (x 100), 반지름 5
        fh.write('Shell,Rod,1,-1,,,"100,0,0","0,0,1","1,0,0",0.500,15.71,0,157.1,,'
                 'cylinder,5.000,"%s"\n' % "/".join(["0:157"] * 20))
    helpers = journal.load_helpers()
    patches, skipped = journal.load_contacts(helpers, path, dict(journal.DEFAULTS))
    check(len(patches) == 2 and skipped == 0 and patches[0]["shape"] == "cylinder",
          "원통 접촉면 두 곳을 읽음 (실제 %d, 못 읽음 %d)" % (len(patches), skipped))
    grid = journal.Grid([patch["box"] for patch in patches], 8)
    settings = (math.cos(math.radians(30.0)), 0.1, 0.3)

    def shell_at(angle, radius, z, middle=(0.0, 0.0), inward=False):
        """반지름 radius 의 원통 위 쉘 (각도 angle ± 15 도, z ± 2.5) - 절점은 원통 위."""
        corners = [(middle[0] + radius * math.cos(math.radians(a)),
                    middle[1] + radius * math.sin(math.radians(a)), h)
                   for a, h in ((angle - 15, z - 2.5), (angle + 15, z - 2.5),
                                (angle + 15, z + 2.5), (angle - 15, z + 2.5))]
        center = tuple(sum(c[k] for c in corners) / 4.0 for k in range(3))
        out = (math.cos(math.radians(angle)), math.sin(math.radians(angle)), 0.0)
        normal = tuple(-value for value in out) if inward else out
        return {"centroid": center, "normal": normal, "corners": corners}, normal

    def facing(shell, sides):
        return journal.design_facing(shell, sides, patches, grid, settings)

    def flip(vector):
        return tuple(-value for value in vector)

    # 핀의 코팅 (반지름 5, 법선 바깥): 바깥 면이 구멍 벽을 본다 (광선 0.2 에서 블록 코팅)
    shell, out = shell_at(30.0, 5.0, 5.0)
    check(facing(shell, [(out, False, 0.2), (flip(out), True, None)]) == [True, False],
          "핀 코팅: 바깥 (구멍 벽 쪽) 면만 뺌 - 중심은 현만큼 처져도 절점이 원통 위")
    # 블록 구멍 벽 코팅 (법선 축 쪽): 축 쪽 면이 핀을 본다
    shell, inward = shell_at(200.0, 5.0, 7.0, inward=True)
    check(facing(shell, [(inward, False, 0.2), (flip(inward), True, None)])
          == [True, False], "구멍 벽 코팅: 축 쪽 면만 뺌")
    # 한 바퀴의 끝 (355 도) 도 안
    shell, out = shell_at(355.0, 5.0, 5.0)
    check(facing(shell, [(out, False, 0.2), (flip(out), True, None)]) == [True, False],
          "한 바퀴 끝 (355 도) 도 접촉면 안")
    # 관 (중립면 반지름 7, 블록 쪽 두께 안): 축 쪽 면이 핀을 본다 (광선 2)
    shell, out = shell_at(90.0, 7.0, 5.0)
    check(facing(shell, [(out, False, None), (flip(out), False, 2.0)]) == [False, True],
          "바깥 부품의 중립면 (반지름 7): 축 쪽 면")
    # 멀리 (반지름 12) 는 두께 (모름 5 + 0.5) 밖
    shell, out = shell_at(90.0, 12.0, 5.0)
    check(facing(shell, [(out, False, None), (flip(out), False, 7.0)]) == [False, False],
          "반지름 12 는 두께 밖 - 안 뺌")
    # 축 높이 밖 (z 14)
    shell, out = shell_at(30.0, 5.0, 14.0)
    check(facing(shell, [(out, False, 0.2), (flip(out), True, None)]) == [False, False],
          "축 높이 구간 밖 - 안 뺌")
    # 끝면 (법선이 축과 나란) 은 원통 접촉이 아니다
    check(facing({"centroid": (3.0, 0.0, 0.0), "normal": (0, 0, 1),
                  "corners": [(2.0, -1.0, 0.0), (4.0, -1.0, 0.0), (4.0, 1.0, 0.0),
                              (2.0, 1.0, 0.0)]},
                 [((0, 0, 1), False, 0.1), ((0, 0, -1), True, None)]) == [False, False],
          "끝면 (축과 나란한 법선) 은 안 뺌")
    # 반쪽 원통: 90 도는 안, 270 도는 밖
    shell, inward = shell_at(90.0, 5.0, 5.0, middle=(100.0, 0.0), inward=True)
    check(facing(shell, [(inward, False, 0.2), (flip(inward), True, None)])
          == [True, False], "반쪽 원통 접촉면: 90 도는 뺌")
    shell, inward = shell_at(270.0, 5.0, 5.0, middle=(100.0, 0.0), inward=True)
    check(facing(shell, [(inward, False, 0.2), (flip(inward), True, None)])
          == [False, False], "반쪽 원통 접촉면: 270 도 (맞닿지 않은 반쪽) 는 안 뺌")


def nested_boxes(gap):
    """
    큰 상자 A (0~400) 안에 B, B 안에 C (벽 요소 법선이 바깥). gap = A-B · B-C 사이 (mm).
    C 안에 작은 상자 D (면 6 개) - 작은 공간.
    """
    model = Model()
    box_faces(model, "A", (0, 0, 0), (400, 400, 400), 6, CAE.MeshCollector("A"))
    b = gap
    box_faces(model, "B", (b, b, b), (400 - b, 400 - b, 400 - b), 5, CAE.MeshCollector("B"))
    c = 2 * gap
    box_faces(model, "C", (c, c, c), (400 - c, 400 - c, 400 - c), 4, CAE.MeshCollector("C"))
    box_faces(model, "D", (190, 190, 190), (210, 210, 210), 1, CAE.MeshCollector("D"))
    return model


def test_internal_spaces_get_their_own_enclosures(workdir):
    print("\n[20] 상자 A 안에 B, B 안에 C: 내부 공간마다 그룹 · Enclosure - A 안쪽 + B 바깥, B 안쪽 +"
          " C 바깥, C 안쪽. 틈이 좁아 (10mm) 칸으로 공간을 못 나눠도 광선으로 잇는다")
    for gap in (60.0, 10.0):
        model = nested_boxes(gap)
        occurrences = [fem_occurrence("D:/cae/Nest_fem1.fem", model.elements)]
        sim, session, log = run(workdir, occurrences, {"design_contacts": False})
        expected = {"[RAD]_External_Top": {"A": 216},
                    "[RAD]_Internal_01_Top": {"B": 150},
                    "[RAD]_Internal_01_Bottom": {"A": 216},
                    "[RAD]_Internal_02_Top": {"C": 96},
                    "[RAD]_Internal_02_Bottom": {"B": 150},
                    "[RAD]_Internal_03_Top": {"D": 6},
                    "[RAD]_Internal_03_Bottom": {"C": 96},
                    "[RAD]_Internal_Etc_Bottom": {"D": 6}}
        found = dict((group.Name, members(sim, model, group.Name))
                     for group in sim.CaeGroups if "_Check_" not in group.Name)
        check(found == expected, "틈 %.0fmm: 공간마다 Top · Bottom 그룹, D 안 (면 6 개) 은 Etc"
              " (실제 %s)" % (gap, sorted(found.items())))
        made = dict((bc.Name, bc) for bc in sim.Simulation.committed)
        check(sorted(made) == ["[RAD]_External", "[RAD]_Internal_01", "[RAD]_Internal_02",
                               "[RAD]_Internal_03", "[RAD]_Internal_Etc"],
              "틈 %.0fmm: Enclosure Radiation 은 외부 하나 + 내부 공간마다 (실제 %s)"
              % (gap, sorted(made)))
        groups = dict((group.Name, group) for group in sim.CaeGroups)
        bc = made.get("[RAD]_Internal_02")
        if bc is not None:
            check(bc.group_sets.get(0) == ("ShellElement", groups["[RAD]_Internal_02_Top"])
                  and bc.group_sets.get(1) == ("ShellElement",
                                               groups["[RAD]_Internal_02_Bottom"])
                  and bc.property_values.get("Include Radiative Environment") is False,
                  "틈 %.0fmm: 내부 공간 02 의 Top / Bottom Side Region, Radiative Environment 끔"
                  % gap)
        etc = made.get("[RAD]_Internal_Etc")
        if etc is not None:
            check(0 not in etc.group_sets and etc.group_sets.get(1) == (
                "ShellElement", groups["[RAD]_Internal_Etc_Bottom"]),
                  "틈 %.0fmm: Top 그룹이 없는 공간은 Bottom Side Region 만" % gap)
        check("내부 공간 4 개 (서로 보는 면끼리" in log and "작은 무리 1 개를 모음" in log
              and "Nest/B" in log, "로그에 내부 공간마다 면 수 · 메시")

    # internal_split: false 면 예전처럼 내부 그룹 둘 · Enclosure 하나
    model = nested_boxes(60.0)
    occurrences = [fem_occurrence("D:/cae/Nest_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "internal_split": False})
    names = sorted(group.Name for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(names == ["[RAD]_External_Top", "[RAD]_Internal_Bottom", "[RAD]_Internal_Top"],
          "internal_split: false 면 내부는 그룹 둘 (실제 %s)" % names)
    check(sorted(bc.Name for bc in sim.Simulation.committed)
          == ["[RAD]_External", "[RAD]_Internal"], "Enclosure 둘")


def holed_face(model, name, origin, u, v, n, mesh, holes, outward=True):
    """grid_face 와 같지만 holes 의 (i, j) 칸은 비운다 (구멍)."""
    for i in range(n):
        for j in range(n):
            if (i, j) in holes:
                continue
            a = [origin[k] + u[k] * i / n + v[k] * j / n for k in range(3)]
            b = [origin[k] + u[k] * (i + 1) / n + v[k] * j / n for k in range(3)]
            c = [origin[k] + u[k] * (i + 1) / n + v[k] * (j + 1) / n for k in range(3)]
            d = [origin[k] + u[k] * i / n + v[k] * (j + 1) / n for k in range(3)]
            model.quad(name, [a, b, c, d] if outward else [a, d, c, b], mesh)


def test_small_holes_do_not_open_a_space(workdir):
    print("\n[21] 작은 구멍 (Venting · 볼트 구멍, 10x10mm) 은 없는 것으로: 구멍 12 개 난 상자 안의"
          " 부품은 내부 (전에는 새는 공간이라 외부), 상자 A 안 B (윗판에 구멍 25 개) 안 C 는 B 의"
          " 구멍으로 공간을 잇지 않아 B 의 Top · Bottom 이 다른 Enclosure")
    model = Model()
    wall = CAE.MeshCollector("Box")
    vents = set((i, j) for i in (1, 3, 5, 7) for j in (2, 5, 8))
    grid_face(model, "box", (0, 0, 0), (0, 100, 0), (100, 0, 0), 10, wall)
    holed_face(model, "top", (0, 0, 100), (100, 0, 0), (0, 100, 0), 10, wall, vents)
    grid_face(model, "box", (0, 0, 0), (100, 0, 0), (0, 0, 100), 10, wall)
    grid_face(model, "box", (0, 100, 0), (0, 0, 100), (100, 0, 0), 10, wall)
    grid_face(model, "box", (0, 0, 0), (0, 0, 100), (0, 100, 0), 10, wall)
    grid_face(model, "box", (100, 0, 0), (0, 100, 0), (0, 0, 100), 10, wall)
    grid_face(model, "unit", (30, 30, 40), (40, 0, 0), (0, 40, 0), 2,
              CAE.MeshCollector("Unit"))
    occurrences = [fem_occurrence("D:/cae/Vent_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False})

    def external_meshes(log):
        """'외부로 둔 면 - 메시마다' 아래 줄들."""
        lines = log.split("외부로 둔 면 - 메시마다")[-1].splitlines()[1:]
        return " ".join(line for line in lines[:10] if line.startswith("    "))

    check(members(sim, model, "[RAD]_Internal_Top").get("unit") == 4
          and members(sim, model, "[RAD]_Internal_Bottom").get("unit") == 4
          and "unit" not in members(sim, model, "[RAD]_External_Top"),
          "구멍 난 상자 안의 부품은 양면 내부 (실제 외부 %s)"
          % members(sim, model, "[RAD]_External_Top"))
    check(members(sim, model, "[RAD]_Internal_Bottom").get("box") == 500,
          "상자 안쪽도 내부")
    check("작은 구멍 (15mm 미만 - 볼트 · Venting 구멍) 으로만 우주가 보인 광선" in log,
          "로그에 작은 구멍으로만 빠진 광선은 셈하지 않았다고")
    check("외부로 둔 면 - 메시마다" in log and "Vent/Box" in external_meshes(log)
          and "Vent/Unit" not in external_meshes(log),
          "로그에 외부로 둔 면을 메시마다 - 부품 (Unit) 은 없음 (실제 %s)" % external_meshes(log))
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "small_hole_size": 0})
    check(members(sim, model, "[RAD]_External_Top").get("unit") == 4
          and "Vent/Unit" in external_meshes(log) and "새는 닫힌 공간 8" in log,
          "small_hole_size 0 (예전) 이면 구멍으로 새는 공간이라 부품도 외부 - 로그에 메시 · 이유")

    model = Model()
    box_faces(model, "A", (0, 0, 0), (300, 300, 300), 6, CAE.MeshCollector("A"))
    mesh = CAE.MeshCollector("B")
    holes = set((i, j) for i in range(2, 20, 4) for j in range(2, 20, 4))
    grid_face(model, "B", (50, 50, 50), (0, 200, 0), (200, 0, 0), 4, mesh)
    holed_face(model, "B", (50, 50, 250), (200, 0, 0), (0, 200, 0), 20, mesh, holes)
    grid_face(model, "B", (50, 50, 50), (200, 0, 0), (0, 0, 200), 4, mesh)
    grid_face(model, "B", (50, 250, 50), (0, 0, 200), (200, 0, 0), 4, mesh)
    grid_face(model, "B", (50, 50, 50), (0, 0, 200), (0, 200, 0), 4, mesh)
    grid_face(model, "B", (250, 50, 50), (0, 200, 0), (0, 0, 200), 4, mesh)
    box_faces(model, "C", (100, 100, 100), (200, 200, 200), 4, CAE.MeshCollector("C"))
    occurrences = [fem_occurrence("D:/cae/Nest_fem1.fem", model.elements)]
    expected = {"[RAD]_External_Top": {"A": 216},
                "[RAD]_Internal_01_Top": {"B": 455}, "[RAD]_Internal_01_Bottom": {"A": 216},
                "[RAD]_Internal_02_Top": {"C": 96}, "[RAD]_Internal_02_Bottom": {"B": 455},
                "[RAD]_Internal_03_Bottom": {"C": 96}}
    sim, session, log = run(workdir, occurrences, {"design_contacts": False})
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found == expected, "B 의 구멍으로 공간을 잇지 않음: 01 = A 안 + B 바깥, 02 = B 안 + C"
          " 바깥, 03 = C 안 (실제 %s)" % sorted(found.items()))
    check(sorted(bc.Name for bc in sim.Simulation.committed)
          == ["[RAD]_External", "[RAD]_Internal_01", "[RAD]_Internal_02",
              "[RAD]_Internal_03"], "Top · Bottom 짝마다 Enclosure Radiation 하나")
    check("작은 구멍 (15mm 미만) 너머라 안 이은 광선" in log, "로그에 구멍 너머라 안 이은 광선")
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "small_hole_size": 0})
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Top") == {"B": 455, "C": 96},
          "small_hole_size 0 이면 B 의 구멍으로 이어져 B 의 양면이 한 Enclosure (예전, 실제 %s)"
          % sorted(found.items()))


def box_with_top_hole(model, name, low, high, n, mesh, hole):
    """box_faces 와 같지만 윗면 (z = high) 의 hole 칸들을 비운다."""
    x0, y0, z0 = low
    x1, y1, z1 = high
    dx, dy, dz = (x1 - x0, 0, 0), (0, y1 - y0, 0), (0, 0, z1 - z0)
    grid_face(model, name, (x0, y0, z0), dy, dx, n, mesh)
    holed_face(model, name, (x0, y0, z1), dx, dy, n, mesh, hole)
    grid_face(model, name, (x0, y0, z0), dx, dz, n, mesh)
    grid_face(model, name, (x0, y1, z0), dz, dx, n, mesh)
    grid_face(model, name, (x0, y0, z0), dz, dy, n, mesh)
    grid_face(model, name, (x1, y0, z0), dy, dz, n, mesh)


def duct_boxes():
    """A 안 B 안 C, B 안쪽이 40mm 덕트 (렌즈 경통처럼) 로 A 윗면 구멍을 지나 밖과 이어짐."""
    model = Model()
    box_with_top_hole(model, "A", (0, 0, 0), (400, 400, 400), 20, CAE.MeshCollector("A"),
                      {(9, 9), (9, 10), (10, 9), (10, 10)})
    box_with_top_hole(model, "B", (100, 100, 100), (300, 300, 300), 10,
                      CAE.MeshCollector("B"), {(4, 4), (4, 5), (5, 4), (5, 5)})
    duct = CAE.MeshCollector("Duct")
    grid_face(model, "duct", (180, 180, 300), (40, 0, 0), (0, 0, 100), 1, duct)
    grid_face(model, "duct", (180, 220, 300), (0, 0, 100), (40, 0, 0), 1, duct)
    grid_face(model, "duct", (180, 180, 300), (0, 0, 100), (0, 40, 0), 1, duct)
    grid_face(model, "duct", (220, 180, 300), (0, 40, 0), (0, 0, 100), 1, duct)
    box_faces(model, "C", (150, 150, 150), (250, 250, 250), 4, CAE.MeshCollector("C"))
    return model


def test_inner_space_opened_by_a_duct_is_located_and_closed(workdir):
    print("\n[22] A 안 B 안 C, B 안쪽이 40mm 덕트 (렌즈 경통처럼) 로 A 밖과 이어짐 (3.4): 덕트가 B 안"
          " 면 넓이에 견줘 좁은 목이라 B 안쪽 + C 바깥을 닫힌 공간처럼 따로 봐 내부. pocket_exchange 0"
          " 이면 열린 공간 (외부) 이고 창에 목 (위치 · 너머 면 · 넣을 close_openings) 이 나오며, 그"
          " 값을 넣으면 내부")
    model = duct_boxes()
    occurrences = [fem_occurrence("D:/cae/Duct_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "explain_elements": ["2500"]})
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check("B" not in found.get("[RAD]_External_Bottom", {})
          and "C" not in found.get("[RAD]_External_Top", {})
          and any(value.get("B") == 596 and value.get("duct") == 4
                  for name, value in found.items() if name.endswith("_Bottom"))
          and any(value == {"C": 96} for name, value in found.items()
                  if "Internal" in name and name.endswith("_Top")),
          "B 안쪽 (+ 덕트 안) 과 C 바깥은 좁은 목 너머라 내부 (실제 %s)" % sorted(found.items()))
    match = re.search(r"    #(\d+) 목 \((\d+), (\d+), (\d+)\) 폭 약 (\d+) x (\d+) mm .* 의 "
                      r"([0-9.]+)%\), 면 696 -> 우주로 가는 비율 [0-9.]+% -> 내부", log)
    check("좁은 목 (3.4)" in log and match is not None
          and "너머 면: Duct/B 596, Duct/C 96, Duct/Duct 4" in log,
          "창에 좁은 목 · 너머 면 · 내부 (실제 %s)"
          % [line for line in log.splitlines() if "목" in line][:4])
    if match:
        x, y, z, wide = [float(match.group(k)) for k in (2, 3, 4, 5)]
        check(abs(x - 200) < 20 and abs(y - 200) < 20 and 300 <= z <= 400 and 30 <= wide <= 50
              and float(match.group(7)) < 1.0,
              "목은 덕트 (폭 약 40mm, 너머 면 넓이의 1%% 아래) (실제 %s)" % (match.groups(),))
    check("좁은 목 너머 공간 #" in log and "뿐이라 따로 봄" in log, "요소 진단에 좁은 목 너머 공간")
    check(members(sim, model, "[RAD]_Check_Opening").get("duct", 0) == 4,
          "목 둘레 요소는 [RAD]_Check_Opening (실제 %s)"
          % members(sim, model, "[RAD]_Check_Opening"))
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "pocket_exchange": 0})
    check(members(sim, model, "[RAD]_External_Bottom").get("B") == 596,
          "pocket_exchange 0 이면 B 안쪽은 덕트로 바깥과 이어진 열린 공간이라 외부 (실제 %s)"
          % members(sim, model, "[RAD]_External_Bottom"))
    match = re.search(r"바깥과 같은 공간으로 둠: 목 .*\n.*Duct/B 596, Duct/C 96.*\n"
                      r'.*"close_openings": (\[\[[^\]]*\]\])', log)
    check(match is not None, "창에 바깥과 같은 공간으로 둔 목 · 넣을 close_openings (실제 %s)"
          % [line for line in log.splitlines() if "목" in line][:4])
    if match:
        point = json.loads(match.group(1))[0]
        check(abs(point[0] - 200) < 20 and abs(point[1] - 200) < 20 and 300 < point[2] <= 400,
              "목은 덕트 (실제 %s)" % point)
        sim, session, log = run(workdir, occurrences, {
            "design_contacts": False, "pocket_exchange": 0,
            "close_openings": json.loads(match.group(1))})
        found = dict((group.Name, members(sim, model, group.Name))
                     for group in sim.CaeGroups if "_Check_" not in group.Name)
        check(found.get("[RAD]_Internal_02_Bottom") == {"B": 596, "duct": 4}
              and found.get("[RAD]_Internal_02_Top") == {"C": 96}
              and found.get("[RAD]_Internal_03_Bottom") == {"C": 96}
              and "B" not in found.get("[RAD]_External_Bottom", {}),
              "close_openings 를 넣으면 B 안쪽 + C 바깥이 내부 공간 하나 (실제 %s)"
              % sorted(found.items()))
        check("막은 곳 (close_openings) 1 개" in log, "로그에 막은 곳")


def ring_faces(model, name, mesh, radius, z0, z1, inner=None, center=(80.0, 80.0), n=24):
    """축 +z 원통 (inner 없음, 법선 바깥) 또는 z0 의 고리판 (inner ~ radius, 법선 +z)."""
    cx, cy = center
    for i in range(n):
        a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
        if inner is None:
            steps = max(1, int(round((z1 - z0) / 25.0)))
            for j in range(steps):
                za, zb = z0 + (z1 - z0) * j / steps, z0 + (z1 - z0) * (j + 1) / steps
                model.quad(name, [(cx + radius * c0, cy + radius * s0, za),
                                  (cx + radius * c1, cy + radius * s1, za),
                                  (cx + radius * c1, cy + radius * s1, zb),
                                  (cx + radius * c0, cy + radius * s0, zb)], mesh)
        else:
            model.quad(name, [(cx + inner * c0, cy + inner * s0, z0),
                              (cx + radius * c0, cy + radius * s0, z0),
                              (cx + radius * c1, cy + radius * s1, z0),
                              (cx + inner * c1, cy + inner * s1, z0)], mesh)


def star_tracker(lens=False):
    """
    광학 헤드: 하우징 (0~160 x 0~160 x 0~100) 윗면 가운데 60mm 구멍에 경통 (60mm 네모관, z 50~100,
    렌즈 없음) 이 매달리고, 안에 PCB (z 10) · 센서 (z 20). 하우징 위에 Baffle (반지름 50, z 100~250,
    날개 z 150 · 200 안 반지름 30) - 끝이 열림.
    """
    model = Model()
    hole = set((i, j) for i in range(5, 11) for j in range(5, 11))
    box_with_top_hole(model, "housing", (0, 0, 0), (160, 160, 100), 16,
                      CAE.MeshCollector("Housing"), hole)
    barrel = CAE.MeshCollector("Barrel")
    grid_face(model, "barrel", (50, 50, 50), (60, 0, 0), (0, 0, 50), 2, barrel)
    grid_face(model, "barrel", (50, 110, 50), (0, 0, 50), (60, 0, 0), 2, barrel)
    grid_face(model, "barrel", (50, 50, 50), (0, 0, 50), (0, 60, 0), 2, barrel)
    grid_face(model, "barrel", (110, 50, 50), (0, 60, 0), (0, 0, 50), 2, barrel)
    if lens:
        grid_face(model, "lens", (50, 50, 90), (60, 0, 0), (0, 60, 0), 2,
                  CAE.MeshCollector("Lens"))
    grid_face(model, "sensor", (65, 65, 20), (30, 0, 0), (0, 30, 0), 2,
              CAE.MeshCollector("Sensor"))
    grid_face(model, "pcb", (10, 10, 10), (140, 0, 0), (0, 140, 0), 7, CAE.MeshCollector("PCB"))
    baffle = CAE.MeshCollector("Baffle")
    ring_faces(model, "tube", baffle, 50, 100, 250)
    for z in (150.0, 200.0):
        ring_faces(model, "vane", baffle, 50, z, z, inner=30)
    return model


def test_housing_behind_a_lens_bore_is_internal(workdir):
    print("\n[23] 광학 헤드 (3.4): 하우징 안이 렌즈 없는 경통 (60mm) 으로 Baffle 과 이어져도 경통이"
          " 하우징 안 면 넓이에 견줘 좁은 목이라 하우징 안 (PCB · 센서 · 경통) 은 내부. Baffle 안"
          " (원통 안쪽 · 날개 앞뒤) 은 외부 그대로")
    model = star_tracker()
    occurrences = [fem_occurrence("D:/cae/Tracker_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    inner = members(sim, model, "[RAD]_Internal_Top")
    inner_bottom = members(sim, model, "[RAD]_Internal_Bottom")
    check(inner.get("pcb") == 49 and inner_bottom.get("pcb") == 49
          and inner.get("sensor") == 4 and inner_bottom.get("sensor") == 4
          and inner.get("barrel") == 16 and inner_bottom.get("barrel") == 16
          and inner_bottom.get("housing") == 1500,
          "하우징 안 (안쪽 벽 · PCB · 센서 · 경통 안팎) 은 내부 (실제 %s / %s)"
          % (inner, inner_bottom))
    check(top.get("housing") == 1500 and top.get("tube") == 144 and bottom.get("tube") == 144
          and top.get("vane") == 48 and bottom.get("vane") == 48,
          "하우징 바깥 · Baffle 원통 안팎 · 날개 앞뒤는 외부 (실제 %s / %s)" % (top, bottom))
    check(re.search(r"    #\d+ 목 \(\d+, \d+, (9\d|10\d)\) .* -> 내부\n"
                    r"       너머 면: Tracker/Housing 1500, Tracker/PCB 98", log) is not None,
          "창: 경통 입구 (z 100 근처) 목 너머가 하우징 안 - 내부 (실제 %s)"
          % [line for line in log.splitlines() if "목 (" in line or "너머 면" in line][:6])
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False,
                                                   "pocket_exchange": 0})
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(bottom.get("pcb") == 49 and bottom.get("housing") == 1500,
          "pocket_exchange 0 이면 3.3 처럼 하우징 안도 열린 공간 (외부) (실제 %s)" % bottom)


def test_declared_spaces_by_wall_parts(workdir):
    print("\n[24] 공간 지정 (3.5): spaces 에 공간마다 벽 부품을 적으면 벽으로 둘러싸인 곳이 그"
          " 공간 (구멍 60mm 미만은 막힌 것으로 - 렌즈 경통 · 덕트), 여러 공간이면 안쪽, 나머지는"
          " 외부. 벽 이름이 없거나 벽이 안 닫히면 알림")
    model = star_tracker()
    occurrences = [fem_occurrence("D:/cae/Tracker_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_hole_size": 70,
        "spaces": {"01": ["Housing"]}, "explain_elements": [1]})
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Top") == {"barrel": 16, "sensor": 4, "pcb": 49}
          and found.get("[RAD]_Internal_01_Bottom") == {"housing": 1500, "barrel": 16,
                                                         "sensor": 4, "pcb": 49}
          and found.get("[RAD]_External_Top") == {"housing": 1500, "tube": 144, "vane": 48}
          and found.get("[RAD]_External_Bottom") == {"tube": 144, "vane": 48},
          "광학 헤드: 하우징 안 (경통 · 센서 · PCB · 안쪽 벽) 은 Internal_01, Baffle · 하우징"
          " 바깥은 외부 (실제 %s)" % sorted(found.items()))
    check("공간 지정 (spaces, 3.5)" in log and "벽 (요소 수): Tracker/Housing 1500" in log
          and re.search(r"    01: 안 약 \d+ x \d+ x \d+ mm \(칸 5mm\) - 안의 면 1638", log)
          is not None, "창에 공간 · 벽 · 안의 크기 · 면 수 (실제 %s)"
          % [line for line in log.splitlines() if "01:" in line or "벽 (" in line][:3])
    check("    bottom : 내부 - 공간 01 - 벽 (Housing) 으로 둘러싸인 곳" in log,
          "요소 진단에 공간 · 벽")
    # A 안 B 안 C - B 와 C 를 지정: B 안쪽 + C 바깥은 B, C 안쪽은 C, A 는 외부
    model = duct_boxes()
    occurrences = [fem_occurrence("D:/cae/Duct_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "spaces": {"B": ["B"], "C": ["C"], "X": ["NoSuchPart"]}})
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_B_Bottom") == {"B": 596}
          and found.get("[RAD]_Internal_B_Top") == {"C": 96}
          and found.get("[RAD]_Internal_C_Bottom") == {"C": 96}
          and found.get("[RAD]_External_Bottom", {}).get("A") == 2396
          and "B" not in found.get("[RAD]_External_Bottom", {}),
          "B 안쪽 + C 바깥은 공간 B, C 안쪽은 공간 C (안쪽), A 는 외부 (실제 %s)"
          % sorted(found.items()))
    check("[주의] 벽 'NoSuchPart' 에 맞는 요소가 없음" in log, "없는 벽 이름을 알림")
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "spaces": {"B": ["B"]}, "space_hole_size": 10})
    check("[주의] 벽이 닫히지 않음" in log and "\"space_hole_size\": " in log
          and not members(sim, model, "[RAD]_Internal_B_Bottom"),
          "40mm 구멍보다 작게 막으면 B 가 닫히지 않아 알림 · 막을 크기 (실제 %s)"
          % [line for line in log.splitlines() if "닫히지" in line][:1])
    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "create_radiation": False})
    check("(3.5) 내부 공간을 벽 부품으로 지정하려면 spaces 에 이름 (요소 수): Duct/A 2396, Duct/B 596, Duct/C 96"
          in log, "spaces 를 비우면 쓸 수 있는 이름을 알림 (실제 %s)"
          % [line for line in log.splitlines() if "(3.5)" in line][:1])


def sketch_model(hole_cells=4):
    """
    사용자 그림 (3.6): 하우징 (0~200 x 0~200 x 0~120, 10mm 칸) 윗면 가운데 렌즈 구멍 (기본
    40mm), 그 위 Baffle (원통 r 60, z 120~260, 끝 열림), 하우징 안 상자 (20~70 x 20~70 x
    30~80), PCB (z 15), 구멍 아래 경통 (z 90~120).
    """
    model = Model()
    first = 10 - hole_cells // 2
    hole = set((i, j) for i in range(first, first + hole_cells)
               for j in range(first, first + hole_cells))
    box_with_top_hole(model, "housing", (0, 0, 0), (200, 200, 120), 20,
                      CAE.MeshCollector("Housing"), hole)
    low, high = 100 - 5 * hole_cells, 100 + 5 * hole_cells
    barrel = CAE.MeshCollector("Barrel")
    grid_face(model, "barrel", (low, low, 90), (high - low, 0, 0), (0, 0, 30), 1, barrel)
    grid_face(model, "barrel", (low, high, 90), (0, 0, 30), (high - low, 0, 0), 1, barrel)
    grid_face(model, "barrel", (low, low, 90), (0, 0, 30), (0, high - low, 0), 1, barrel)
    grid_face(model, "barrel", (high, low, 90), (0, high - low, 0), (0, 0, 30), 1, barrel)
    box_faces(model, "inner", (20, 20, 30), (70, 70, 80), 4, CAE.MeshCollector("Inner"))
    grid_face(model, "pcb", (20, 20, 15), (160, 0, 0), (0, 160, 0), 8, CAE.MeshCollector("PCB"))
    ring_faces(model, "baffle", CAE.MeshCollector("Baffle"), 60, 120, 260,
               center=(100.0, 100.0))
    return model


def test_spaces_are_air_enclosed_by_structure(workdir):
    print("\n[25] 공간 나누기 (3.6 기본): 공간 = 구조물로 둘러싸인 공기 덩어리 - 바깥에서 채워"
          " (50mm 보다 작은 구멍은 막힌 것으로) 채워지지 않는 덩어리마다 내부 공간, 구조물 몇 겹"
          " 안인지 순으로 01, 02 ... (그림: 하우징 바깥 · Baffle 은 외부, 하우징 안 · 상자 바깥은 01,"
          " 상자 안은 02)")
    model = sketch_model()
    occurrences = [fem_occurrence("D:/cae/Sketch_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_method": "auto",
        "explain_elements": [1]})
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Bottom", {}).get("housing") == 2384
          and found.get("[RAD]_Internal_01_Bottom", {}).get("pcb") == 64
          and found.get("[RAD]_Internal_01_Top", {}).get("pcb") == 64
          and found.get("[RAD]_Internal_01_Top", {}).get("inner", 0) >= 88
          and found.get("[RAD]_Internal_02_Bottom") == {"inner": 96}
          and found.get("[RAD]_External_Top", {}).get("housing") == 2384
          and found.get("[RAD]_External_Top", {}).get("baffle") == 144
          and found.get("[RAD]_External_Bottom", {}).get("baffle") == 144,
          "하우징 바깥 · Baffle 양면은 외부, 하우징 안쪽 · PCB 양면 · 상자 바깥은 01, 상자 안쪽은"
          " 02 (실제 %s)" % sorted(found.items()))
    check("공간 나누기 (3.6)" in log
          and re.search(r"    01: 구조물 1 겹 안, 약 \d+ x \d+ x \d+ mm - 면 \d+", log)
          and re.search(r"    02: 구조물 2 겹 안", log)
          and "바깥과 닿은 곳 (100, 100," in log,
          "창에 공간마다 몇 겹 안 · 크기 · 면 수, 막아 둔 렌즈 구멍 (실제 %s)"
          % [line for line in log.splitlines() if ": 구조물" in line or "닿은 곳" in line][:3])
    check("    bottom : 내부 - 공간 01 - 구조물 1 겹 안의 공기 덩어리" in log
          and "    top    : 외부 - 바깥과 이어진 공간" in log, "요소 진단에 공간 · 까닭")
    # 렌즈 구멍 (40mm) 보다 작게 막으면 하우징 안이 바깥과 이어져 외부 - 창에 막을 크기
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_method": "auto",
        "space_hole_size": 25})
    inner = members(sim, model, "[RAD]_Internal_Bottom")
    inner.update(members(sim, model, "[RAD]_Internal_01_Bottom"))
    check(members(sim, model, "[RAD]_External_Bottom").get("housing", 0) > 2000
          and "[참고] space_hole_size 를" in log and "내부 공간이 됨 - 지금은 외부" in log,
          "space_hole_size 25: 40mm 구멍이 열려 하우징 안이 외부, 창에 막을 크기 (실제 %s / %s)"
          % (members(sim, model, "[RAD]_External_Bottom"),
             [line for line in log.splitlines() if "[참고]" in line][:1]))
    # A 안 B 안 C 안 D (10mm · 30mm 틈): 01 A 안 + B 바깥, 02 B 안 + C 바깥, 03 C 안 + D 바깥,
    # D 안 (벽 2400 mm2) 은 작은 공간이라 둘러싼 03 에 (3.10 space_join_area) - 10mm 틈은 칸
    # (5mm) 이 안 남아도 서로 보는 면끼리 공간
    for gap in (30.0, 10.0):
        model = nested_boxes(gap)
        occurrences = [fem_occurrence("D:/cae/Nest_fem1.fem", model.elements)]
        sim, session, log = run(workdir, occurrences, {
            "design_contacts": False, "create_radiation": False, "space_method": "auto"})
        found = dict((group.Name, members(sim, model, group.Name))
                     for group in sim.CaeGroups if "_Check_" not in group.Name)
        check(found.get("[RAD]_External_Top") == {"A": 216}
              and found.get("[RAD]_Internal_01_Bottom") == {"A": 216}
              and found.get("[RAD]_Internal_01_Top") == {"B": 150}
              and found.get("[RAD]_Internal_02_Bottom") == {"B": 150}
              and found.get("[RAD]_Internal_02_Top") == {"C": 96}
              and found.get("[RAD]_Internal_03_Bottom") == {"C": 96, "D": 6}
              and found.get("[RAD]_Internal_03_Top") == {"D": 6}
              and "[RAD]_Internal_Etc_Bottom" not in found
              and "작은 공간을 둘러싼 공간에 넣음 (벽 5000 mm2 미만 - space_join_area): 약" in log
              and "(면 6, 벽 2400 mm2 - Nest/D 100%) -> 03 (반대쪽 면)" in log,
              "틈 %.0fmm: 겹마다 공간 01 · 02 · 03, 작은 D 안은 둘러싼 03 에 (실제 %s / %s)"
              % (gap, sorted(found.items()),
                 [line for line in log.splitlines() if "작은 공간을" in line]))
    # Baffle 만 (날개 구멍 60mm): 안까지 다 외부, 58mm 로 막으면 아래 칸이 내부가 된다고 알림
    model = baffle()
    occurrences = [fem_occurrence("D:/cae/Baffle_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(top == {"tube": 192, "vane": 48, "back": 36}
          and bottom == {"tube": 192, "vane": 48, "back": 36},
          "Baffle 은 원통 · 날개 · 뒤판 양면 다 외부 (실제 %s / %s)" % (top, bottom))
    check("[참고] space_hole_size 를 58 로 하면" in log,
          "날개 구멍을 막을 크기를 알림 (실제 %s)"
          % [line for line in log.splitlines() if "[참고]" in line][:1])


def split_housing():
    """닫힌 하우징 (0~200 x 0~200 x 0~100) 안에 PCB (z 50, 가장자리 틈 6mm) 와 그 아래 상자."""
    model = Model()
    box_faces(model, "housing", (0, 0, 0), (200, 200, 100), 20, CAE.MeshCollector("Housing"))
    grid_face(model, "pcb", (6, 6, 50), (188, 0, 0), (0, 188, 0), 10, CAE.MeshCollector("PCB"))
    box_faces(model, "box", (40, 40, 10), (160, 160, 40), 4, CAE.MeshCollector("Box"))
    # 바닥에 0.5mm 떠 붙은 판 (맞닿음)
    grid_face(model, "pad", (170, 170, 0.5), (20, 0, 0), (0, 20, 0), 2, CAE.MeshCollector("Pad"))
    return model


def cavity_under_hole():
    """
    하우징 (0~200 x 0~200 x 0~120) 윗면 가운데 40mm 구멍 아래에 경통 공간 (네모 컵 100 x 100, z 40~120
    - 하우징 안과 막힘), 위에 Baffle, 하우징 안에 PCB.
    """
    model = Model()
    hole = set((i, j) for i in range(8, 12) for j in range(8, 12))
    box_with_top_hole(model, "housing", (0, 0, 0), (200, 200, 120), 20,
                      CAE.MeshCollector("Housing"), hole)
    cup = CAE.MeshCollector("Barrel")
    grid_face(model, "barrel", (50, 50, 40), (100, 0, 0), (0, 0, 80), 4, cup)
    grid_face(model, "barrel", (50, 150, 40), (0, 0, 80), (100, 0, 0), 4, cup)
    grid_face(model, "barrel", (50, 50, 40), (0, 0, 80), (0, 100, 0), 4, cup)
    grid_face(model, "barrel", (150, 50, 40), (0, 100, 0), (0, 0, 80), 4, cup)
    grid_face(model, "barrel", (50, 50, 40), (100, 0, 0), (0, 100, 0), 4, cup)
    ring_faces(model, "baffle", CAE.MeshCollector("Baffle"), 60, 120, 260,
               center=(100.0, 100.0))
    grid_face(model, "pcb", (10, 10, 15), (180, 0, 0), (0, 180, 0), 9, CAE.MeshCollector("PCB"))
    return model


def test_air_pieces_that_see_each_other_are_one_space(workdir):
    print("\n[26] 서로 보는 공기 덩어리는 한 공간 (3.7, 3.8): PCB 가장자리 6mm 틈으로만 이어져 칸으로는"
          " 둘로 쪼개진 하우징 안은 하나 (01), 그 안 상자는 02. 40mm 구멍으로 바깥이 보이는 경통 안은"
          " 외부. contact_faces_in_spaces 면 맞닿은 면도 앞 공간의 그룹에")
    model = split_housing()
    occurrences = [fem_occurrence("D:/cae/Split_fem1.fem", model.elements)]
    config = {"design_contacts": False, "create_radiation": False, "space_method": "auto"}
    sim, session, log = run(workdir, occurrences, dict(config, space_merge_share=0))
    names = sorted(group.Name for group in sim.CaeGroups if "_Internal_" in group.Name)
    check("[RAD]_Internal_03_Bottom" in names,
          "space_merge_share 0 이면 PCB 위 · 아래가 따로 (01, 02) 상자 안 03 (실제 %s)" % names)
    sim, session, log = run(workdir, occurrences, config)
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Bottom") == {"housing": 2396, "pcb": 100}
          and found.get("[RAD]_Internal_01_Top") == {"pcb": 100, "box": 96, "pad": 4}
          and found.get("[RAD]_Internal_02_Bottom") == {"box": 96}
          and "[RAD]_Internal_03_Bottom" not in found,
          "PCB 위 · 아래는 서로 봐 (6mm 틈) 하우징 안 하나 (01), 상자 안 02 (실제 %s)"
          % sorted(found.items()))
    check("서로 보는 덩어리를 합침 1 개" in log and re.search(r"-> 01 \(\d+\.\d% 봄, 열린 넓이 약 \d+ mm2\)", log),
          "창에 합친 덩어리 (실제 %s)" % [line for line in log.splitlines() if "봄, 열린" in line][:2])
    sim, session, log = run(workdir, occurrences, dict(config, contact_faces_in_spaces=True))
    bottom = members(sim, model, "[RAD]_Internal_01_Bottom")
    check(bottom.get("housing") == 2400 and bottom.get("pad") == 4
          and members(sim, model, "[RAD]_Check_Contact").get("pad") == 4
          and "맞닿은 면 8 개도 앞 공간의 그룹에 넣음" in log,
          "contact_faces_in_spaces: 판 밑 바닥 · 판 아랫면 (맞닿음) 도 01 에, Check_Contact 에도"
          " 보임 (실제 %s)" % bottom)
    model = cavity_under_hole()
    occurrences = [fem_occurrence("D:/cae/Cavity_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, config)
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    inner = members(sim, model, "[RAD]_Internal_Top")
    inner_bottom = members(sim, model, "[RAD]_Internal_Bottom")
    check(top.get("barrel") == 16 and bottom.get("barrel") == 64 and bottom.get("housing") == 84
          and inner.get("barrel") == 64 and inner_bottom.get("barrel") == 16
          and inner_bottom.get("housing") == 2300 and inner.get("pcb") == 81,
          "경통 안 (구멍으로 바깥이 보임) 은 외부, 하우징 안 · 경통 바깥 · PCB 는 내부 (실제 %s / %s"
          " / %s / %s)" % (top, bottom, inner, inner_bottom))
    check(re.search(r"-> 외부 \(\d+\.\d% 봄, 열린 넓이 약 \d+ mm2\)", log) is not None, "창에 바깥과 합친 덩어리")


def vented_box_in_housing():
    """
    닫힌 하우징 (0~200 x 0~200 x 0~120) 안에 윗면 · 아랫면에 4mm Venting 구멍 (12mm 간격) 이 난
    상자 (60~140 x 60~140 x 30~90) 와 윗면에 4mm 틈 네 줄이 난 브래킷 (150~190 x 20~60 x 10~50
    - 부품 속 빈 곳).
    """
    model = Model()
    box_faces(model, "housing", (0, 0, 0), (200, 200, 120), 20, CAE.MeshCollector("Housing"))
    for name, low, high, n, top, bottom in (
            ("box", (60, 60, 30), (140, 140, 90), 20,
             set((i, j) for i in range(1, 20, 3) for j in range(1, 20, 3)), None),
            ("bracket", (150, 20, 10), (190, 60, 50), 10,
             set((i, j) for i in (1, 3, 5, 7) for j in range(10)), set())):
        mesh = CAE.MeshCollector(name.capitalize())
        x0, y0, z0 = low
        x1, y1, z1 = high
        dx, dy, dz = (x1 - x0, 0, 0), (0, y1 - y0, 0), (0, 0, z1 - z0)
        holed_face(model, name, (x0, y0, z0), dy, dx, n, mesh, top if bottom is None else bottom)
        holed_face(model, name, (x0, y0, z1), dx, dy, n, mesh, top)
        grid_face(model, name, (x0, y0, z0), dx, dz, n, mesh)
        grid_face(model, name, (x0, y1, z0), dz, dx, n, mesh)
        grid_face(model, name, (x0, y0, z0), dz, dy, n, mesh)
        grid_face(model, name, (x1, y0, z0), dy, dz, n, mesh)
    return model


def test_air_pieces_are_not_merged_through_vents_or_into_part_cavities(workdir):
    print("\n[27] 덩어리 합치기 (3.8): 덩어리마다 자기 광선으로만, 자기보다 넓은 한 곳에 (내부 3% ·"
          " 바깥 1%). 4mm Venting 구멍 너머는 셈하지 않아 상자 안은 하우징 안과 따로 (02), 한 부품"
          " 속 빈 곳 (브래킷 안) 은 10% 를 넘게 볼 때만 합쳐 따로 (03)")
    model = vented_box_in_housing()
    occurrences = [fem_occurrence("D:/cae/Vent_fem1.fem", model.elements)]
    config = {"design_contacts": False, "create_radiation": False, "space_method": "auto"}
    sim, session, log = run(workdir, occurrences, config)
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Bottom") == {"housing": 2400}
          and found.get("[RAD]_Internal_01_Top") == {"box": 2302, "bracket": 560}
          and found.get("[RAD]_Internal_02_Bottom") == {"box": 2302}
          and found.get("[RAD]_Internal_03_Bottom") == {"bracket": 560},
          "하우징 안 01, Venting 구멍 난 상자 안 02, 브래킷 속 빈 곳 03 (실제 %s)"
          % sorted(found.items()))
    check(re.search(r"      03 \(면 560 - Vent/Bracket 100%\) -> 01 \d+\.\d% 봄, 열린 넓이 약 \d+ mm2 \(기준 10%, 면 80%"
                    r" 이상이 한 부품이라 부품 속 빈 곳", log) is not None,
          "창에 합치지 않은 부품 속 빈 곳 · 본 비율 (실제 %s)"
          % [line for line in log.splitlines() if "봄, 열린" in line][:2])
    sim, session, log = run(workdir, occurrences, dict(config, space_cavity_part=0))
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Bottom") == {"housing": 2400, "bracket": 560}
          and found.get("[RAD]_Internal_02_Bottom") == {"box": 2302}
          and re.search(r"약 30 x 30 x 30 mm 덩어리 \(면 560 - Vent/Bracket 100%\) -> 01", log),
          "space_cavity_part 0: 브래킷 안 (틈으로 3%% 넘게 봄) 은 01 에, 상자 안은 그대로 02 (실제 %s)"
          % sorted(found.items()))
    sim, session, log = run(workdir, occurrences, dict(config, space_cavity_part=0,
                                                       small_hole_size=0))
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_Bottom") == {"housing": 2400, "box": 2302, "bracket": 560}
          and "서로 보는 덩어리를 합침 2 개" in log,
          "small_hole_size 0 이면 Venting 구멍 너머도 세어 상자 안도 하우징 안과 하나 (실제 %s)"
          % sorted(found.items()))


def shell_box(model, name, low, high, n, mesh, gap=0.0):
    """
    판 (중립면) 으로 만든 상자. gap 이면 옆 판이 위 · 아래 판과 gap (mm) 만큼 떨어져 모서리에 좁은
    틈이 남는다 (FEM 중립면이 모서리에서 다 만나지 않은 것).
    """
    x0, y0, z0 = low
    x1, y1, z1 = high
    dx, dy, dz = (x1 - x0, 0, 0), (0, y1 - y0, 0), (0, 0, z1 - z0 - 2 * gap)
    grid_face(model, name, (x0, y0, z0), dy, dx, n, mesh)
    grid_face(model, name, (x0, y0, z1), dx, dy, n, mesh)
    grid_face(model, name, (x0, y0, z0 + gap), dx, dz, n, mesh)
    grid_face(model, name, (x0, y1, z0 + gap), dz, dx, n, mesh)
    grid_face(model, name, (x0, y0, z0 + gap), dz, dy, n, mesh)
    grid_face(model, name, (x1, y0, z0 + gap), dy, dz, n, mesh)


def dcdc_pair():
    """판 위에 같은 모양 DCDC 케이스 둘 (30 x 40 x 20) - 하나는 닫힘, 하나는 모서리에 0.8mm 틈."""
    model = Model()
    grid_face(model, "base", (0, 0, 0), (200, 0, 0), (0, 120, 0), 20, CAE.MeshCollector("Base"))
    mesh = CAE.MeshCollector("DCDC")
    shell_box(model, "dcdc1", (20, 30, 5), (50, 70, 25), 8, mesh)
    shell_box(model, "dcdc2", (120, 30, 5), (150, 70, 25), 8, mesh, gap=0.8)
    return model


def test_same_parts_with_hairline_gaps_stay_their_own_space(workdir):
    print("\n[28] 같은 모양 DCDC 케이스 둘 (3.9): 하나는 모서리에 0.8mm 틈 (FEM 중립면이 다 만나지"
          " 않음) - space_min_opening (1mm) 보다 좁은 틈 너머는 셈하지 않아 둘 다 따로 공간. 0 이면"
          " 틈으로 바깥을 1% 넘게 봐 하나만 외부로 가고 창에 '일부만 외부로 간 곳', space_keep 이면"
          " 그대로 따로")
    model = dcdc_pair()
    occurrences = [fem_occurrence("D:/cae/Dcdc_fem1.fem", model.elements)]
    config = {"design_contacts": False, "create_radiation": False, "space_method": "auto"}
    sim, session, log = run(workdir, occurrences, config)
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_01_Bottom") == {"dcdc1": 384}
          and found.get("[RAD]_Internal_02_Bottom") == {"dcdc2": 384}
          and re.search(r"02 \(면 384 - Dcdc/DCDC 100%\) -> 외부 \d+\.\d% 봄, 열린 넓이 약 \d+ mm2 \(기준 1%, 1mm 보다"
                        r" 좁은 틈 너머 \d+\.\d% 는 뺌\)", log),
          "두 DCDC 안이 다 따로 공간, 창에 좁은 틈 너머는 뺐다고 (실제 %s / %s)"
          % (sorted(found.items()), [line for line in log.splitlines() if "봄, 열린" in line]))
    sim, session, log = run(workdir, occurrences, dict(config, space_min_opening=0))
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_External_Bottom") == {"base": 400, "dcdc2": 384}
          and "      Dcdc/DCDC bottom : 01 384 (면 앞 칸 384) / 외부 384 (바깥과 합친 덩어리 384)"
          in log,
          "space_min_opening 0: 틈난 DCDC 안만 외부, 창에 같은 메시 일부만 외부로 간 곳 (실제 %s / %s)"
          % (sorted(found.items()), [line for line in log.splitlines() if "bottom :" in line]))
    sim, session, log = run(workdir, occurrences, dict(config, space_min_opening=0,
                                                       space_keep=["DCDC"]))
    found = dict((group.Name, members(sim, model, group.Name))
                 for group in sim.CaeGroups if "_Check_" not in group.Name)
    check(found.get("[RAD]_Internal_02_Bottom") == {"dcdc2": 384}
          and "space_keep 으로 합치지 않은 덩어리: 02 (면 384 - Dcdc/DCDC 100%) - 외부 를" in log,
          "space_keep [\"DCDC\"]: 틈난 DCDC 안도 따로 공간 (실제 %s)" % sorted(found.items()))


def pad_and_unit_on_a_plate():
    """판 (100 x 100) 위에 0.5mm 떠 붙은 패드 (맞닿음) 와 1.5mm 떠 붙은 유닛 (FEM 에서 떨어진 체결면)."""
    model = Model()
    grid_face(model, "base", (0, 0, 0), (100, 0, 0), (0, 100, 0), 20, CAE.MeshCollector("Base"))
    grid_face(model, "pad", (10, 10, 0.5), (40, 0, 0), (0, 40, 0), 8, CAE.MeshCollector("Pad"))
    grid_face(model, "unit", (55, 55, 1.5), (40, 0, 0), (0, 40, 0), 8, CAE.MeshCollector("Unit"))
    return model


def test_contact_report_by_mesh(workdir):
    print("\n[29] 맞닿음 판정을 메시마다 (3.10): 한 면 방향이 그룹과 맞닿음으로 갈린 메시 (상대 ·"
          " 거리), 맞닿음에 가깝지만 그룹에 넣은 면 (법선 1 ~ 5mm 앞에 다른 부품 - FEM 에서 떨어진"
          " 체결면). contact_gap 을 그 거리보다 크게 하면 맞닿음으로 빠짐")
    model = pad_and_unit_on_a_plate()
    occurrences = [fem_occurrence("D:/cae/Plate_fem1.fem", model.elements)]
    config = {"design_contacts": False, "create_radiation": False, "space_method": "auto"}
    sim, session, log = run(workdir, occurrences, config)
    check("    Plate/Base top : 외부 336 / 맞닿음 64 (Plate/Pad 0.50~0.50mm)" in log
          and "    Plate/Base top -> Plate/Unit : 면 64, 1.50~1.50mm (외부 64)" in log
          and "    Plate/Unit bottom -> Plate/Base : 면 64, 1.50~1.50mm (외부 64)" in log,
          "창에 갈린 메시 (패드 밑 0.5mm 맞닿음) 와 1.5mm 떨어진 유닛 밑 · 판 (실제 %s)"
          % [line for line in log.splitlines() if " : " in line and "mm" in line][:4])
    sim, session, log = run(workdir, occurrences, dict(config, contact_gap=2.0))
    check(members(sim, model, "[RAD]_External_Top").get("base") == 272
          and "unit" not in members(sim, model, "[RAD]_External_Bottom")
          and "맞닿음에 가깝지만" not in log,
          "contact_gap 2: 유닛 밑 · 판도 맞닿음으로 빠짐 (실제 %s / %s)"
          % (members(sim, model, "[RAD]_External_Top"),
             members(sim, model, "[RAD]_External_Bottom")))


def test_faces_slightly_apart_in_design(workdir):
    print("\n[30] 설계에서 조금 떨어져 마주 본 면 (3.12): 브래킷 윗면이 판 아랫면과 0.5mm 떨어짐 (볼트"
          " 없음) - 스캔은 볼트와 상관없이 형상으로 찾아 '설계 접촉면 근처' 로 알리고 (본딩 안 함),"
          " Radiation 은 design_near_gap (1mm) 안이라 맞닿음처럼 뺌. 어느 부품과도 안 닿은 부품은"
          " '설계 접촉면 없는 구조 부품'")
    import nx_bolt_tests as harness

    def model():
        components = [harness.plate("Panel", 3.0, 8.0),
                      harness.plate("Bracket", 0.0, 2.5, x=(-20.0, 20.0), y=(-20.0, 20.0)),
                      harness.plate("Lonely", 30.0, 32.0, x=(-20.0, 20.0), y=(-20.0, 20.0))]
        fem = Model()
        grid_face(fem, "bracket", (-20, -20, 1.25), (40, 0, 0), (0, 40, 0), 4,
                  CAE.MeshCollector("ThinShell(1)"))
        grid_face(fem, "panel", (-50, -50, 5.5), (100, 0, 0), (0, 100, 0), 10,
                  CAE.MeshCollector("ThinShell(2)"))
        return components, fem

    components, fem = model()
    sim, session, log = run_with_design(workdir, components, fem, harness,
                                        {"create_radiation": False})
    bottom = members(sim, fem, "[RAD]_External_Bottom")
    top = members(sim, fem, "[RAD]_External_Top")
    check("  설계 접촉면 근처: Bracket - Panel 틈 0.50mm, 1600 mm²" in log
          and "설계 접촉면 없는 구조 부품 1 개 (어느 부품과도 같은 평면에서 맞닿지 않음): Lonely" in log
          and "그중 조금 떨어져 마주 본 면 1 곳 (근처 1 곳 중 틈 1.0mm 안 - design_near_gap)" in log,
          "창에 설계 접촉면 근처 (쌍 · 틈 · 넓이) 와 맞닿은 데가 없는 부품 (실제 %s)"
          % [line for line in log.splitlines() if "설계 접촉면" in line])
    check(bottom.get("panel") == 84 and "bracket" not in top,
          "0.5mm 떨어진 브래킷 윗면 · 판 아랫면 16 개씩 뺌 (실제 위 %s / 아래 %s)" % (top, bottom))
    components, fem = model()
    sim, session, log = run_with_design(workdir, components, fem, harness,
                                        {"create_radiation": False, "design_near_gap": 0})
    bottom = members(sim, fem, "[RAD]_External_Bottom")
    check(bottom.get("panel") == 100 and "설계 접촉 없음 16" in log,
          "design_near_gap 0 이면 그대로 넣고, 맞닿음에 가까운 면에 '설계 접촉 없음' (실제 %s)"
          % bottom)


def test_radiation_window_shows_only_the_summary(workdir):
    print("\n[31] (3.15) NX Information 창에는 요약만, 자세한 것은 nx_radiation_groups_log.txt"
          " - (3.29) 저널이 있는 폴더에")
    model = split_housing()
    occurrences = [fem_occurrence("D:/cae/Split_fem1.fem", model.elements)]
    previous = os.environ.get("NX_THERMAL_INFORMATION")
    os.environ["NX_THERMAL_INFORMATION"] = "summary"
    try:
        sim, session, log = run(workdir, occurrences, {
            "design_contacts": False, "create_radiation": False, "space_method": "auto"})
    finally:
        if previous is None:
            os.environ.pop("NX_THERMAL_INFORMATION", None)
        else:
            os.environ["NX_THERMAL_INFORMATION"] = previous
    path = os.path.join(workdir, "nx_radiation_groups_log.txt")
    detail = io.open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
    check("복사(Radiation) Enclosure 그룹 만들기" in log and "\n요약\n" in log
          and "  자세한 로그: %s" % path in log and "공간 나누기 (3.6)" not in log,
          "창: 머리 줄 · 요약 · 로그 자리만 (실제 %s)"
          % [line for line in log.splitlines() if line.strip()][:8])
    check("공간 나누기 (3.6)" in detail and "\n요약\n" in detail, "로그 파일에 전부")
    # (0.9.11) 전달용 요약은 로그 파일 첫 줄부터, 창에는 머리 줄 바로 밑 (요약 단락보다 먼저) - 한 번만
    check(detail.splitlines()[0].strip().startswith("===== 전달용 요약 시작")
          and detail.count("===== 전달용 요약 시작") == 1
          and log.count("===== 전달용 요약 시작") == 1
          and log.index("===== 전달용 요약 시작") < log.index("\n요약\n"),
          "(0.9.11) 전달용 요약이 로그 파일 맨 위 · 창 머리 줄 밑에 (실제 파일 첫 줄 %r, 창 %s)"
          % (detail.splitlines()[0][:60], [line for line in log.splitlines() if line.strip()][:7]))
    check(len(members(sim, model, "[RAD]_Internal_01_Bottom")) > 0, "그룹은 그대로 만듦")
    # (3.29) 로그 · 진행 상황 파일은 .sim 폴더가 아니라 저널이 있는 폴더에
    copy = os.path.join(workdir, "my_journals")
    shutil.copytree(os.path.join(REPO, "journal"), copy,
                    ignore=shutil.ignore_patterns("__pycache__"))
    sim_dir = os.path.join(workdir, "sim")
    os.makedirs(sim_dir)
    previous = os.environ.pop("NX_THERMAL_LOG_DIR", None)
    window = os.environ.get("NX_THERMAL_INFORMATION")
    os.environ["NX_THERMAL_INFORMATION"] = "summary"
    try:
        sim = SimPart(os.path.join(sim_dir, "model.sim"), occurrences,
                      CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
        with io.open(os.path.join(sim_dir, "radiation_groups.json"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"dry_run": True, "design_contacts": False,
                                 "create_radiation": False, "space_method": "auto"}))
        NXOpen.Session._instance = None
        session = NXOpen.Session.GetSession()
        session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
        spec = importlib.util.spec_from_file_location(
            "radiation_copy", os.path.join(copy, "nx_radiation_groups.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.main()
        log = "\n".join(session.ListingWindow.lines)
    finally:
        os.environ.pop("NX_THERMAL_INFORMATION", None)
        if window is not None:
            os.environ["NX_THERMAL_INFORMATION"] = window
        if previous is not None:
            os.environ["NX_THERMAL_LOG_DIR"] = previous
    path = os.path.join(copy, "nx_radiation_groups_log.txt")
    check(os.path.isfile(path) and os.path.isfile(os.path.join(copy, "nx_radiation_progress.txt"))
          and not os.path.isfile(os.path.join(sim_dir, "nx_radiation_groups_log.txt"))
          and "  자세한 로그: %s" % path in log,
          "(3.29) 로그 · 진행 상황 파일은 저널 폴더에 (실제 저널 폴더 %s / .sim 폴더 %s)"
          % (sorted(f for f in os.listdir(copy) if f.endswith(".txt")),
             sorted(f for f in os.listdir(sim_dir) if f.endswith(".txt"))))


def isolator_under_baffle(overhang=10.0, baffle_z=106.0):
    """
    사용자 그림: 하우징 (솔리드 + Surface Coating, 200 x 200 x 100) 위 가운데 Isolator (솔리드 +
    코팅, 100 x 100 x 5t), 그 위 Baffle (바닥판이 Isolator 보다 overhang 만큼 넓고 벽이 위로
    벌어짐, 쉘). Isolator 옆 · Baffle 바닥 아래의 하우징 윗면이 외부여야 한다.
    """
    import random
    model = Model()
    rng = random.Random(3)
    coated_block(model, "housing", (0, 0, 0), (200, 200, 100), 10, 0.0, rng)
    coated_block(model, "isolator", (50, 50, 100), (150, 150, 105), 12.5, 0.0, rng)
    low, high = 50 - overhang, 150 + overhang
    baffle = CAE.MeshCollector("Baffle")
    grid_face(model, "baffle_floor", (low, low, baffle_z), (high - low, 0, 0),
              (0, high - low, 0), 12, baffle)
    corners = [(low, low), (high, low), (high, high), (low, high)]
    tops = [(-20.0, -20.0), (220.0, -20.0), (220.0, 220.0), (-20.0, 220.0)]
    for k in range(4):
        (a0, a1), (b0, b1) = (corners[k], corners[(k + 1) % 4]), (tops[k], tops[(k + 1) % 4])
        for i in range(8):
            for j in range(8):
                def at(s, r):
                    bottom = (a0[0] + (a1[0] - a0[0]) * s, a0[1] + (a1[1] - a0[1]) * s,
                              baffle_z)
                    top = (b0[0] + (b1[0] - b0[0]) * s, b0[1] + (b1[1] - b0[1]) * s, 250.0)
                    return [bottom[n] + (top[n] - bottom[n]) * r for n in range(3)]
                model.quad("baffle_wall", [at(i / 8.0, j / 8.0), at((i + 1) / 8.0, j / 8.0),
                                           at((i + 1) / 8.0, (j + 1) / 8.0),
                                           at(i / 8.0, (j + 1) / 8.0)], baffle)
    return model


def test_housing_top_beside_an_isolator_under_a_baffle(workdir):
    print("\n[32] 사용자 그림: 하우징 위 Isolator (5t 솔리드), 그 위 바닥이 넓은 Baffle - Isolator 옆"
          " · Baffle 바닥 아래 (틈 6mm) 의 하우징 윗면은 External Top, Isolator 밑만 빠짐")
    model = isolator_under_baffle()
    occurrences = [fem_occurrence("D:/cae/Sketch_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    excluded = members(sim, model, "[RAD]_Check_Excluded")
    check(top.get("housing_top") == 300 and excluded.get("housing_top") == 100
          and bottom.get("baffle_floor") == 44
          and not any(name.startswith("[RAD]_Internal") for name in
                      (group.Name for group in sim.CaeGroups)),
          "하우징 윗면 400 = 외부 300 (Isolator 옆 · Baffle 바닥 아래 44 포함) + Isolator 밑 100,"
          " Baffle 바닥 아랫면 (Isolator 밖) 44 외부 (실제 %s / %s / %s)" % (top, bottom, excluded))
    check("Sketch/Baffle bottom -> Sketch/Surface Coat(9) : 면 44, 6.00~6.00mm (외부 44)" in log,
          "창에 Baffle 바닥 아래 6mm 틈의 면 (맞닿음 아님)")


def round_isolator_under_baffle(inner=0.0, aperture=0.0, overhang=20.0):
    """
    [32] 의 둥근 판: 하우징 (코팅 솔리드) 위 둥근 Isolator (반지름 50, 5t 코팅 솔리드 - inner 면
    가운데가 빈 링), 그 위 Baffle (바닥 반지름 50 + overhang, aperture 면 가운데 구멍, 원뿔 벽).
    """
    import random
    model = Model()
    coated_block(model, "housing", (0, 0, 0), (200, 200, 100), 10, 0.0, random.Random(3))
    solid, coat = CAE.MeshCollector("Isolator(1)"), CAE.MeshCollector("Isolator Coat(1)")
    baffle = CAE.MeshCollector("Baffle")

    def at(r, a, z):
        return [100.0 + r * math.cos(a), 100.0 + r * math.sin(a), z]

    def tria(name, corners, mesh):
        element = CAE.Element(len(model.elements) + 1, [CAE.FENode(*p) for p in corners],
                              mesh, element_type="CTRIA3")
        model.elements.append(element)
        model.names[id(element)] = name

    sectors, rings = 24, 4
    for s in range(sectors):
        a0, a1 = 2 * math.pi * s / sectors, 2 * math.pi * (s + 1) / sectors
        for k in range(rings):
            r0 = inner + (50.0 - inner) * k / rings
            r1 = inner + (50.0 - inner) * (k + 1) / rings
            if r0 <= 1e-9:
                bottom = [[100.0, 100.0, 100.0], at(r1, a0, 100.0), at(r1, a1, 100.0)]
                top = [[100.0, 100.0, 105.0], at(r1, a0, 105.0), at(r1, a1, 105.0)]
                model.hexa(bottom + top, solid, element_type="CPENTA")
                tria("isolator_top", top, coat)
                tria("isolator_bottom", bottom[::-1], coat)
                continue
            b = [at(r0, a0, 100.0), at(r1, a0, 100.0), at(r1, a1, 100.0), at(r0, a1, 100.0)]
            u = [at(r0, a0, 105.0), at(r1, a0, 105.0), at(r1, a1, 105.0), at(r0, a1, 105.0)]
            model.hexa(b + u, solid)
            model.quad("isolator_top", u, coat)
            model.quad("isolator_bottom", b[::-1], coat)
        model.quad("isolator_edge", [at(50.0, a0, 100.0), at(50.0, a1, 100.0),
                                     at(50.0, a1, 105.0), at(50.0, a0, 105.0)], coat)
        if inner > 0:
            model.quad("isolator_inner", [at(inner, a0, 100.0), at(inner, a0, 105.0),
                                          at(inner, a1, 105.0), at(inner, a1, 100.0)], coat)
        floor = 50.0 + overhang
        for k in range(rings):
            r0 = aperture + (floor - aperture) * k / rings
            r1 = aperture + (floor - aperture) * (k + 1) / rings
            if r0 <= 1e-9:
                tria("baffle_floor", [[100.0, 100.0, 106.0], at(r1, a0, 106.0),
                                      at(r1, a1, 106.0)], baffle)
                continue
            model.quad("baffle_floor", [at(r0, a0, 106.0), at(r1, a0, 106.0),
                                        at(r1, a1, 106.0), at(r0, a1, 106.0)], baffle)
        for k in range(8):
            r_0, r_1 = floor + (150.0 - floor) * k / 8.0, floor + (150.0 - floor) * (k + 1) / 8.0
            z_0, z_1 = 106.0 + 144.0 * k / 8.0, 106.0 + 144.0 * (k + 1) / 8.0
            model.quad("baffle_wall", [at(r_0, a0, z_0), at(r_0, a1, z_0),
                                       at(r_1, a1, z_1), at(r_1, a0, z_1)], baffle)
    return model


def test_round_isolator_under_a_baffle(workdir):
    print("\n[33] 둥근 Isolator (반지름 50, 5t) 와 바닥이 20mm 넓은 Baffle: 원판이면 Isolator 둘레의"
          " 하우징 윗면은 External Top. 가운데가 빈 링이고 Baffle 바닥에 구멍이 없으면 링 안은 닫힌"
          " 공간이라 내부 (하우징 윗면 Internal Top, Baffle 바닥 아랫면 Internal Bottom), 바닥에 구멍이"
          " 있으면 외부")
    config = {"design_contacts": False, "create_radiation": False, "space_method": "auto"}
    results = []
    for inner, aperture in ((0.0, 0.0), (30.0, 0.0), (30.0, 25.0)):
        model = round_isolator_under_baffle(inner, aperture)
        occurrences = [fem_occurrence("D:/cae/Round_fem1.fem", model.elements)]
        sim, session, log = run(workdir, occurrences, config)
        results.append(dict((group.Name, members(sim, model, group.Name))
                            for group in sim.CaeGroups if "_Check_" not in group.Name))
    disk, ring, open_ring = results
    check(disk.get("[RAD]_External_Top", {}).get("housing_top") == 320
          and not any("Internal" in name for name in disk),
          "원판: 하우징 윗면 400 중 Isolator 둘레 320 은 External Top, 밑 80 은 뺌 (실제 %s)"
          % disk.get("[RAD]_External_Top"))
    check(ring.get("[RAD]_Internal_Top") == {"housing_top": 32, "isolator_inner": 24}
          and ring.get("[RAD]_Internal_Bottom") == {"baffle_floor": 48}
          and ring.get("[RAD]_External_Top", {}).get("housing_top") == 320,
          "링 + 구멍 없는 바닥: 링 안은 닫힌 공간 - 내부 (실제 %s / %s)"
          % (ring.get("[RAD]_Internal_Top"), ring.get("[RAD]_Internal_Bottom")))
    check(not any("Internal" in name for name in open_ring)
          and open_ring.get("[RAD]_External_Top", {}).get("isolator_inner") == 24,
          "링 + 바닥 가운데 구멍: 링 안도 외부 (실제 %s)" % sorted(open_ring))


def oring_under_baffle():
    """
    사용자 모델: 하우징 (코팅 솔리드, 윗면 5mm 메시) 위 O 링 Isolator (가운데 반지름 40, 단면
    지름 5mm 의 도넛 - 코팅 솔리드), 그 위 Baffle (바닥 반지름 20 ~ 62.5 - 가운데 구멍, O 링보다
    둘레로 20mm 넓음 - 원뿔 벽).
    """
    import random
    model = Model()
    coated_block(model, "housing", (0, 0, 80), (200, 200, 100), 5, 0.0, random.Random(3))
    solid, coat = CAE.MeshCollector("Oring(1)"), CAE.MeshCollector("Oring Coat(1)")
    baffle = CAE.MeshCollector("Baffle")

    def ring(phi, theta, r=2.5):
        radial = 40.0 + r * math.cos(theta)
        return [100.0 + radial * math.cos(phi), 100.0 + radial * math.sin(phi),
                102.5 + r * math.sin(theta)]

    def disk(r, a, z):
        return [100.0 + r * math.cos(a), 100.0 + r * math.sin(a), z]

    for j in range(64):
        p0, p1 = 2 * math.pi * j / 64, 2 * math.pi * (j + 1) / 64
        c0, c1 = ring(p0, 0.0, 0.0), ring(p1, 0.0, 0.0)
        for i in range(12):
            t0, t1 = 2 * math.pi * i / 12, 2 * math.pi * (i + 1) / 12
            model.hexa([c0, ring(p0, t0), ring(p0, t1), c1, ring(p1, t0), ring(p1, t1)], solid,
                       element_type="CPENTA")
            model.quad("oring", [ring(p0, t0), ring(p1, t0), ring(p1, t1), ring(p0, t1)], coat)
    for s in range(48):
        a0, a1 = 2 * math.pi * s / 48, 2 * math.pi * (s + 1) / 48
        for k in range(6):
            r0, r1 = 20.0 + 42.5 * k / 6, 20.0 + 42.5 * (k + 1) / 6
            model.quad("baffle_floor", [disk(r0, a0, 106.0), disk(r1, a0, 106.0),
                                        disk(r1, a1, 106.0), disk(r0, a1, 106.0)], baffle)
        for k in range(8):
            r_0, r_1 = 62.5 + 87.5 * k / 8, 62.5 + 87.5 * (k + 1) / 8
            z_0, z_1 = 106.0 + 144.0 * k / 8, 106.0 + 144.0 * (k + 1) / 8
            model.quad("baffle_wall", [disk(r_0, a0, z_0), disk(r_0, a1, z_0),
                                       disk(r_1, a1, z_1), disk(r_1, a0, z_1)], baffle)
    return model


def test_housing_top_around_an_oring_under_a_baffle(workdir):
    print("\n[34] O 링 (도넛, 단면 5mm) Isolator 와 바닥 가운데에 구멍이 있는 Baffle: O 링이 닿은 줄"
          " 밑의 하우징 윗면만 빠지고, O 링 둘레 (안 · 밖, Baffle 바닥 아래) 는 External Top")
    model = oring_under_baffle()
    occurrences = [fem_occurrence("D:/cae/Oring_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    excluded = members(sim, model, "[RAD]_Check_Excluded")
    check(top.get("housing_top") == 1564 and excluded.get("housing_top") == 36
          and not any("Internal" in group.Name for group in sim.CaeGroups),
          "하우징 윗면 1600 = External Top 1564 + O 링 밑 36 (실제 %s / %s)" % (top, excluded))


def test_design_contact_needs_the_partner_in_front(workdir):
    print("\n[35] 설계 접촉 (3.16, contact_basis fem): 설계의 Isolator 가 FEM 보다 둘레로 10mm 넓다 - 설계 접촉면 위지만"
          " FEM 에서 Isolator 가 없는 띠는 앞에 보이는 것이 상대 부품이 아니라 (하우징 윗면 위는"
          " Baffle 바닥, Baffle 바닥 아래는 하우징) 빼지 않고 외부. 앞 요소가 상대 부품이면 뺌")
    import random
    import nx_bolt_tests as harness
    components = [harness.plate("Housing", 0.0, 100.0, x=(0.0, 200.0), y=(0.0, 200.0)),
                  harness.plate("Isolator", 100.0, 105.0, x=(40.0, 160.0), y=(40.0, 160.0)),
                  harness.plate("Baffle", 105.0, 107.0, x=(30.0, 170.0), y=(30.0, 170.0))]
    model = Model()
    rng = random.Random(3)
    coated_block(model, "housing", (0, 0, 0), (200, 200, 100), 10, 0.0, rng,
                 ("Housing(3D)", "Housing"))
    coated_block(model, "isolator", (50, 50, 100), (150, 150, 105), 12.5, 0.0, rng,
                 ("Isolator(3D)", "Isolator"))
    grid_face(model, "baffle_floor", (30, 30, 106.0), (140, 0, 0), (0, 140, 0), 14,
              CAE.MeshCollector("Baffle"))
    def centre(element):
        nodes = element.GetNodes()
        return (sum(node.Coordinates.X for node in nodes) / len(nodes),
                sum(node.Coordinates.Y for node in nodes) / len(nodes))
    band = [element.Label for element in model.elements
            if model.names.get(id(element)) == "housing_top"
            and 40 < centre(element)[0] < 50 and 90 < centre(element)[1] < 100]
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "explain_elements": band[:1],
        "contact_basis": "fem"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(top.get("housing_top") == 300 and bottom.get("baffle_floor") == 96,
          "하우징 윗면 400 중 FEM Isolator 밑 100 만 빠지고 300 외부 (설계 접촉 띠 44 포함),"
          " Baffle 바닥 아랫면 196 중 96 외부 (실제 %s / %s)" % (top, bottom))
    check("Housing - Isolator : 앞 요소가 상대 부품이 아님 44 (앞 6.0~6.0mm) - 앞 요소"
          " Structure/Baffle 44" in log
          and "Isolator - Baffle : 앞 요소가 상대 부품이 아님 44 (앞 6.0~6.0mm) - 앞 요소"
          " Structure/Housing 44" in log,
          "창에 쌍마다 못 뺀 까닭과 앞 요소의 부품 (실제 %s)"
          % [line for line in log.splitlines() if "상대 부품이 아님" in line])
    check("(설계 접촉면 ('Housing' - 'Isolator') 위지만 앞 요소가 상대 부품이 아님 (앞 6.00mm 에"
          " Structure/Baffle) - 빼지 않음)" in log
          and "FEM 파일 · 메시 이름에 없는" not in log,
          "요소 진단: 띠의 하우징 윗면은 앞 Baffle 이라 빼지 않음 (실제 %s)"
          % [line for line in log.splitlines() if "설계 접촉면 (" in line])
    check("설계에서는 맞닿았지만 FEM 앞은 다른 부품 88" in log,
          "(3.20) 설계 형상에서도 같은 규칙 - 띠 (하우징 44 · Baffle 44) 는 설계에서 Isolator 에"
          " 맞닿아도 FEM 앞이 다른 부품이라 FEM 이 보는 대로 (실제 %s)"
          % [line[:160] for line in log.splitlines() if "공간 형상" in line])
    # (3.27) 기본 contact_basis design: 3D 구조 모델에서 Isolator 에 맞닿은 띠는 FEM 앞 요소와 상관없이 뺌
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(top.get("housing_top") == 256 and bottom.get("baffle_floor") == 52
          and "설계에서 맞닿아 뺌 88" in log,
          "(3.27) contact_basis design: 띠 (하우징 44 · Baffle 44) 도 3D 모델대로 맞닿음 - 하우징 윗면"
          " 256 · Baffle 바닥 아랫면 52 만 외부 (실제 %s / %s)" % (top, bottom))


def test_group_outcome_is_checked(workdir):
    print("\n[8] 그룹을 만든 뒤 .sim 에서 다시 찾는다 - 커밋만 되고 없으면 실패로, 라벨은 겹치지 않게")
    model = spacecraft()
    occurrences = [fem_occurrence("D:/cae/Spacecraft_fem1.fem", model.elements)]
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    # Thermal Coupling 저널이 만든 그룹 (라벨 2, 3)
    for label, name in ((2, "[TC001]_Bracket"), (3, "[TC001s]_Panel")):
        builder = sim.CaeGroups.CreateGroupBuilder(None)
        builder.Label, builder.Name = label, name
        builder.Commit()
    with io.open(os.path.join(workdir, "radiation_groups.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": False, "design_contacts": False}))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    labels = sorted(group.Label for group in sim.CaeGroups)
    check(labels[:6] == [2, 3, 4, 5, 6, 7] and labels == list(range(2, 2 + len(labels))),
          "새 그룹 라벨은 TC 그룹 다음 번호 - 점검 그룹도 이어서 (실제 %s)" % labels)

    # 커밋은 성공했다고 하지만 그룹이 생기지 않는 NX
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))

    class Vanishing(CAE.CaeGroupBuilder):
        def Commit(self):
            return True

    sim.CaeGroups.CreateGroupBuilder = lambda existing=None: Vanishing(
        sim.CaeGroups, existing)
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    check(log.count("-> [실패] 커밋은 됐지만 model.sim 에서 그룹이 보이지 않음") == 4,
          "그룹 줄마다 실패로 알림")
    check("그룹을 하나도 만들지 않았습니다" in log and "그룹 4 개를 만들었습니다" not in log,
          "요약에 만들지 못했다고")


def test_enclosure_radiation_objects(workdir):
    print("\n[10] Enclosure Radiation 두 개: 외부는 Radiative Environment 켬, 내부는 끔,"
          " Top / Bottom 그룹, Deterministic(1) · Based on Error Criterion(7)")
    model = spacecraft()
    occurrences = [fem_occurrence("D:/cae/Spacecraft_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"design_contacts": False})
    made = dict((bc.Name, bc) for bc in sim.Simulation.committed)
    check(sorted(made) == ["[RAD]_External", "[RAD]_Internal"],
          "Enclosure Radiation 두 개 (실제 %s)" % sorted(made))
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    for name, prefix, environment in (("[RAD]_External", "External", True),
                                      ("[RAD]_Internal", "Internal", False)):
        bc = made.get(name)
        if bc is None:
            continue
        check(bc.Descriptor == "Enclosure Radiation" and bc.type_id == 1,
              "%s: 녹화 저널과 같은 descriptor · 라벨" % name)
        check(bc.group_sets.get(0) == ("ShellElement",
                                       groups["[RAD]_%s_Top" % prefix])
              and bc.group_sets.get(1) == ("ShellElement",
                                           groups["[RAD]_%s_Bottom" % prefix]),
              "%s: Top Side Region 에 Top 그룹, Bottom Side Region 에 Bottom 그룹" % name)
        check(bc.property_values == {"Include Radiative Environment": environment,
                                     "Calculation Method": 1,
                                     "Element Subdivision": 7},
              "%s: Radiative Environment %s, Calculation Method 1, Element Subdivision 7"
              " (실제 %s)" % (name, "켬" if environment else "끔", bc.property_values))
        check(bc.solution is sim.Simulation.ActiveSolution, "%s 활성 해석에 들어감"
              % name)
    check("[못 넣음]" not in log and "[주의] Parameters" not in log,
          "Parameters 를 다 넣음")
    check("Enclosure Radiation 2 개를 만들었습니다: [RAD]_External, [RAD]_Internal" in log,
          "요약")
    folders = getattr(sim.Simulation, "LbcFolders", [])
    check(len(folders) == 1 and folders[0].Name == "Radiation"
          and all(getattr(bc, "destination_folder", None) is folders[0] for bc in made.values())
          and folders[0].folder_type == CAE.SimLbcFolder.Type.SimulationObject
          and '  Radiation 폴더: "Radiation" - 새로 만듦 (Simulation.LbcFolders.CreateFolder),'
          ' 2 개 넣음' in log,
          "(3.17) Enclosure Radiation 둘은 Simulation Object Container 의 'Radiation' 폴더에"
          " (없어서 만듦) (실제 %s)" % [line for line in log.splitlines() if "폴더" in line])

    # 녹화 저널 그대로 (메서드, 속성, 번호) 도 되고, 모르는 선택지 · 속성은 넣지 않고 알린다
    recorded = [["SetBooleanPropertyValue", "Include Radiative Environment", True],
                ["SetIntegerPropertyValue", "Calculation Method", 1],
                ["SetIntegerPropertyValue", "Element Subdivision", 7]]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "external_radiation_settings": recorded,
        "internal_radiation_settings": [["Include Radiative Environment", False],
                                        ["Calculation Method", "Monte Carlo"],
                                        ["Error Criterion", 0.02]]})
    made = dict((bc.Name, bc) for bc in sim.Simulation.committed)
    values = made["[RAD]_External"].property_values if "[RAD]_External" in made else {}
    check(values == {"Include Radiative Environment": True, "Calculation Method": 1,
                     "Element Subdivision": 7},
          "녹화 저널 형식 그대로 넣음 (실제 %s)" % values)
    check("[못 넣음] 선택지 'Monte Carlo' 의 번호를 모름" in log,
          "번호를 모르는 선택지는 넣지 않고 알림")
    check("Error Criterion = 0.02" in log and "[주의] Parameters 중 넣지 못한 것 2 개" in log
          and "이 객체의 Parameters 속성 이름: Include Radiative Environment" in log,
          "없는 속성도 알리고, 속성 이름을 보여 줌")

    sim, session, log = run(workdir, occurrences, {"design_contacts": False,
                                                   "dry_run": True})
    check(not sim.Simulation.committed and "-> 계획만 (DRY RUN)" in log,
          "dry run 은 Radiation 도 만들지 않음")

    # ShellElement 필터를 받지 않는 영역이면 녹화에서 확인된 Element 로 넣는다
    original = CAE.SetManager.SetTargetSetGroup

    def picky(self, index, filter_type, group):
        if index == 0 and filter_type == "ShellElement":
            raise RuntimeError("filter not allowed for this region")
        return original(self, index, filter_type, group)

    CAE.SetManager.SetTargetSetGroup = picky
    try:
        sim, session, log = run(workdir, occurrences, {"design_contacts": False})
    finally:
        CAE.SetManager.SetTargetSetGroup = original
    made = dict((bc.Name, bc) for bc in sim.Simulation.committed)
    sets = made["[RAD]_External"].group_sets if "[RAD]_External" in made else {}
    check(sets.get(0, ("",))[0] == "Element" and sets.get(1, ("",))[0] == "ShellElement",
          "Top 영역은 Element 로, Bottom 영역은 ShellElement 로 (실제 %s)"
          % dict((key, value[0]) for key, value in sets.items()))


def channel():
    """
    'ㄷ' 자 (+x 로 열림): 윗판 z=50 · 아랫판 z=0 (x 0~150), 뒷벽 x=0, 길이 y 0~200.
    입구 높이 50 에 깊이 150 - 안쪽 깊은 곳은 비스듬히 (좁은 각도로) 만 밖이 보인다.
    """
    model = Model()
    mesh = CAE.MeshCollector("ThinShell(1)")
    grid_face(model, "top", (0, 0, 50), (150, 0, 0), (0, 200, 0), 6, mesh)
    grid_face(model, "bottom", (0, 0, 0), (150, 0, 0), (0, 200, 0), 6, mesh)
    grid_face(model, "back", (0, 0, 0), (0, 200, 0), (0, 0, 50), 6, mesh)
    return model


def test_channel_inside_is_external(workdir):
    print("\n[11] 'ㄷ' 안쪽: 비스듬히 돌려 보면 보이는 깊은 곳까지 외부 (요소 진단도)")
    model = channel()
    occurrences = [fem_occurrence("D:/cae/Channel_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "explain_elements": [1, "Channel:40"]})
    # 윗판 법선 +z (top 면 = 바깥, bottom 면 = 안쪽), 아랫판 · 뒷벽도 같은 식
    inside_top = members(sim, model, "[RAD]_External_Bottom")
    inside_bottom = members(sim, model, "[RAD]_External_Top")
    inner = (inside_top.get("top", 0) + inside_bottom.get("bottom", 0)
             + inside_top.get("back", 0) + inside_bottom.get("back", 0))
    internal = members(sim, model, "[RAD]_Internal_Top")
    internal.update(members(sim, model, "[RAD]_Internal_Bottom"))
    check(inner >= 36 + 36 + 36 and not internal,
          "윗판 · 아랫판 · 뒷벽의 안쪽 면이 다 외부 (실제 외부 %d / 108, 내부 %s)"
          % (inner, internal))
    check("요소 진단 (explain_elements)" in log and "  Element 1 (Channel)" in log
          and "  Element 40 (Channel)" in log
          and "앞 공간이 바깥과 30mm 이상 열린 곳으로 이어짐" in log,
          "적은 요소의 판정 이유를 보여 줌")


def test_narrow_channel_seen_at_a_grazing_angle(workdir):
    print("\n[11b] 좁고 깊은 'ㄷ' (입구 10mm, 깊이 300mm): external_view 0 이면 가장 안쪽은 2도"
          " 아래로만 보여도 외부. 기본이면 틈 (10mm) 을 따라가 입구 (바깥) 로 이어져 가장 안쪽까지"
          " 외부")
    model = Model()
    mesh = CAE.MeshCollector("ThinShell(1)")
    grid_face(model, "top", (0, 0, 10), (300, 0, 0), (0, 100, 0), 12, mesh)
    grid_face(model, "bottom", (0, 0, 0), (300, 0, 0), (0, 100, 0), 12, mesh)
    grid_face(model, "back", (0, 0, 0), (0, 100, 0), (0, 0, 10), 12, mesh)
    # 양 옆도 막아 +x 입구로만 보이게
    grid_face(model, "side", (0, 0, 0), (300, 0, 0), (0, 0, 10), 12, mesh)
    grid_face(model, "side", (0, 100, 0), (0, 0, 10), (300, 0, 0), 12, mesh)
    occurrences = [fem_occurrence("D:/cae/Slot_fem1.fem", model.elements)]
    # 윗판에서 가장 안쪽 (x 0~25) 가운데 (y 50~58) 요소
    deepest = 6 + 1
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "explain_elements": [deepest], "external_view": 0})
    inner = members(sim, model, "[RAD]_External_Bottom").get("top", 0) + \
        members(sim, model, "[RAD]_External_Top").get("bottom", 0)
    check(inner == 144 + 144, "external_view 0: 윗판 · 아랫판 안쪽 면이 다 외부 (실제 %d / 288)"
          % inner)
    check(("우주가 보이는 면 옆이라 촘촘히 찾음" in log or "가까운 면이 찾은 창으로" in log)
          and "고도 " in log, "가장 안쪽은 옆 면이 찾은 방향으로 낮은 고도에서 보임 (요소 진단)")
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "explain_elements": [deepest]})
    inner = members(sim, model, "[RAD]_External_Bottom").get("top", 0) + \
        members(sim, model, "[RAD]_External_Top").get("bottom", 0)
    check(inner == 144 + 144, "기본: 윗판 · 아랫판 안쪽 면이 가장 안쪽까지 다 외부 (실제 %d / 288)"
          % inner)
    check("    bottom : 외부 - 앞 공간이 바깥과 30mm 이상 열린 곳으로 이어짐 (열린 공간, " in log
          and "따라" in log, "요소 진단: 틈을 따라가 바깥으로 이어짐")
    narrow = members(sim, model, "[RAD]_Check_Narrow")
    check(narrow.get("top") == 144 and narrow.get("bottom") == 144,
          "앞이 좁은 (10mm) 면은 [RAD]_Check_Narrow 로 보임 (실제 %s)" % narrow)


def test_explain_says_why_a_side_is_left_out(workdir):
    print("\n[12] 요소 진단: 빠진 면이 왜 빠졌는지 - 가까운 요소 · 설계 접촉한 부품 이름")
    model = Model()
    grid_face(model, "a", (0, 0, 0), (40, 0, 0), (0, 40, 0), 2,
              CAE.MeshCollector("ThinShell(1)"))
    grid_face(model, "b", (0, 0, 0.5), (40, 0, 0), (0, 40, 0), 2,
              CAE.MeshCollector("ThinShell(2)"))
    occurrences = [fem_occurrence("D:/cae/Plates_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False,
        "explain_elements": ["Plates:1"]})
    check("    top    : 맞닿음 - 법선 0.50mm 앞에 Element 5 (Plates) (contact_gap 1.0mm 안)"
          in log, "FEM 맞닿음: 몇 mm 앞의 어느 요소인지")

    harness, components, model = contact_model()
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "explain_elements": [1]})
    check("    top    : 설계 접촉 - 구조 모델에서 'Bracket' 와 'Panel' 가 맞닿은 면을 향함,"
          " 접촉면에서 1.50mm" in log, "어느 부품 쌍의 설계 접촉면인지")
    check("    bottom : 외부 - 앞 공간이 바깥과 30mm 이상 열린 곳으로 이어짐" in log,
          "열린 면은 열린 공간")


SLOT_WALLS = {"Floor": ((0, 0, 0), (200, 200, 10)),
              "WallA": ((0, 0, 10), (10, 200, 60)),
              "WallB": ((190, 0, 10), (200, 200, 60)),
              "WallC": ((10, 0, 10), (190, 10, 60)),
              "WallD": ((10, 190, 10), (190, 200, 60))}


def slot_model(gap):
    """
    코팅 솔리드 하우징 (바닥 + 벽 넷, 위는 열림) 안에 코팅 솔리드 덮개 (z 40~45). 설계에서는 덮개
    옆면이 벽 안쪽 면에 맞닿고, FEM 에서는 덮개가 둘레로 gap mm 작아 덮개 둘레에 gap mm 틈.
    설계 부품은 옆면까지 (plate 는 위아래 면뿐) 가져 옆면끼리 맞닿음을 스캔이 찾는다.
    """
    import random
    import nx_bolt_tests as harness
    model = Model()
    rng = random.Random(5)
    for name, (low, high) in sorted(SLOT_WALLS.items()):
        coated_block(model, name.lower(), low, high, 5.0, 0.0, rng, (name + "(3D)", name))
    coated_block(model, "lid", (10 + gap, 10 + gap, 40.0), (190 - gap, 190 - gap, 45.0), 5.0,
                 0.0, rng, ("Lid(3D)", "Lid"))

    def quad_face(points):
        corners = [NXOpen.Vertex(*point) for point in points]
        return NXOpen.Face([NXOpen.Edge([corners[i], corners[(i + 1) % 4]]) for i in range(4)],
                           face_type=1)

    components = []
    for name, (low, high) in sorted(SLOT_WALLS.items()) + [
            ("Lid", ((10.0, 10.0, 40.0), (190.0, 190.0, 45.0)))]:
        component = harness.plate(name, low[2], high[2], x=(low[0], high[0]),
                                  y=(low[1], high[1]))
        body = component.Prototype.Bodies[0]
        (x0, y0, z0), (x1, y1, z1) = low, high
        body._faces = list(body.GetFaces()) + [
            quad_face([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)]),
            quad_face([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]),
            quad_face([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
            quad_face([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)])]
        components.append(component)
    return harness, components, model


def test_contact_gaps_do_not_leak(workdir):
    print("\n[36] (3.17) 설계에서 맞닿은 곳의 FEM 틈으로 새지 않음: 덮개 옆면이 벽에 맞닿은 설계인데"
          " FEM 은 덮개 둘레 5mm 틈 - 3.16 까지는 덮개 밑 공간의 광선 1.6% 가 그 틈으로 바깥에 닿아"
          " 바닥 윗면이 외부. contact_curtains 가 맞닿은 면 둘레에 틈을 가로지르는 막을 쳐 내부 01."
          " 바깥과 합친 덩어리에는 바깥으로 샌 틈 (자리 · 폭 · 양쪽 벽) 을 창과 요소 진단에")
    harness, components, model = slot_model(5.0)
    pick = [element.Label for element in model.elements
            if model.names.get(id(element)) == "floor_top"][500]
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "contact_curtains": False,
        "space_geometry": "fem", "explain_elements": [pick]})
    outside = members(sim, model, "[RAD]_External_Top")
    check(outside.get("floor_top") == 1296 and not members(sim, model, "[RAD]_Internal_Top"),
          "contact_curtains 를 끄면 덮개 밑 공간이 틈으로 바깥과 합쳐져 바닥 윗면 1296 이 외부"
          " (실제 %s)" % outside)
    leak = [line for line in log.splitlines() if "바깥으로 샌 곳" in line]
    check(leak and "틈 약 5.0mm (Structure/" in leak[0] and "Structure/Lid" in leak[0]
          and "Structure/Wall" in leak[0],
          "창에 바깥으로 샌 틈 - 자리 · 폭 5mm · 덮개와 벽 (실제 %s)" % [line[:160] for line in leak])
    outer = [line for line in log.splitlines() if line.startswith("    약 170 x 170 x")]
    check("바깥과 합친 닫힌 덩어리 1 개" in log and outer and "바깥 1.6%" in outer[-1]
          and "샌 곳: (" in outer[-1] and "틈 약 5.0mm" in outer[-1],
          "(3.19) 요약에 바깥과 합친 덩어리 · 그 비율 · 샌 곳 (실제 %s)" % [line[:160] for line in outer])
    lines = log.splitlines()
    explain = [lines[number + 1] for number, line in enumerate(lines)
               if line.startswith("  Element %d " % pick)]
    check(explain and "바깥에 1.6% - 기준 1% 이상" in explain[0]
          and "바깥으로 샌 곳: (" in explain[0] and "틈 약 5.0mm" in explain[0],
          "요소 진단에 바깥에 닿은 비율과 샌 틈 (실제 %s)" % [line[:200] for line in explain])

    # (3.19) 기준을 올려 합치지 않거나 (space_open_share) space_keep 으로 둔 덩어리도 샌 곳을 보인다
    for extra, title in (({"space_open_share": 0.03}, "합치지 않은 덩어리"),
                         ({"space_keep": ["Floor"]}, "space_keep 으로 합치지 않은 덩어리")):
        settings = {"create_radiation": False, "space_method": "auto", "contact_curtains": False,
                    "space_geometry": "fem"}
        settings.update(extra)
        sim, session, log = run_with_design(workdir, components, model, harness, settings)
        lines = log.splitlines()
        heads = [number for number, line in enumerate(lines) if title in line]
        after = [line for number in heads for line in lines[number + 1:number + 3]
                 if "바깥으로 샌 곳" in line]
        check(members(sim, model, "[RAD]_Internal_Top").get("floor_top") == 1296
              and after and "틈 약 5.0mm" in after[0],
              "(3.19) %s: 내부로 두고 그 아래에 바깥으로 샌 곳 (실제 %s)"
              % (extra, [line[:150] for line in after]))

    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_geometry": "fem"})
    inside = members(sim, model, "[RAD]_Internal_Top")
    check(inside.get("floor_top") == 1296 and inside.get("lid_bottom") == 1156,
          "FEM 형상 + contact_curtains: 바닥 윗면 1296 · 덮개 아랫면 1156 이 내부 (실제 %s)" % inside)
    check("맞닿은 곳의 FEM 틈 막음 (contact_curtains): 맞닿음 · 설계 접촉으로 뺀 면 272 개의 둘레"
          in log and "바깥으로 샌 곳" not in log, "창에 막은 곳 수")


def test_gap_between_parallel_plates_is_measured(workdir):
    print("\n[37] (3.17) 나란한 두 판 사이를 비스듬히 지나는 광선: 3.14 는 늘 좁은 틈, 3.15 는 늘 넓은"
          " 틈으로 봤다 - 두 판 사이를 재서 space_min_opening 보다 좁을 때만 좁은 틈")
    journal = load_journal()

    def plates(gap, top_length=100.0):
        triangles = []
        for z, length in ((0.0, 100.0), (gap, top_length)):
            corners = [(0.0, -50.0, z), (length, -50.0, z), (length, 50.0, z), (0.0, 50.0, z)]
            triangles.append(journal.triangle(corners[0], corners[1], corners[2], 0 if z == 0
                                              else 1))
            triangles.append(journal.triangle(corners[0], corners[2], corners[3], 0 if z == 0
                                              else 1))
        return triangles, journal.Grid.for_triangles(triangles, 0)

    triangles, grid = plates(6.0)
    angle = math.radians(3.5)
    direction = (math.cos(angle), 0.0, math.sin(angle))
    measured = journal.parallel_gap
    journal.parallel_gap = lambda *args: (0.1, None)
    forced = journal.narrow_pass(grid, triangles, (5.0, 0.0, 0.01), (0.0, 0.0, 1.0), direction,
                                 -9, 1.0)
    journal.parallel_gap = measured
    check(forced and not journal.narrow_pass(grid, triangles, (5.0, 0.0, 0.01),
                                             (0.0, 0.0, 1.0), direction, -9, 1.0),
          "6mm 사이를 3.5 도로 지나는 광선 (막은 면이 나란한 가지) 은 좁은 틈이 아님")
    width = journal.parallel_gap(grid, triangles, (5.0, 0.0, 0.3), (1.0, 0.0, 0.0),
                                 (0.0, 0.0, 1.0), -9, [20.0, 40.0], 1.0, 90.0, 1.0)
    check(width is None, "6mm 사이는 1mm 보다 넓음")
    triangles, grid = plates(0.6)
    width = journal.parallel_gap(grid, triangles, (5.0, 0.0, 0.3), (1.0, 0.0, 0.0),
                                 (0.0, 0.0, 1.0), -9, [20.0, 40.0], 1.0, 90.0, 1.0)
    check(width is not None and abs(width[0] - 0.6) < 1e-6,
          "0.6mm 사이는 좁은 틈 - 폭 0.6 (실제 %s)" % (width,))


#: 중립면 하우징 (5mm 판) 과 그 안의 닫힌 PCB 상자 (2mm 판) - 설계 판 (아래 · 위, 범위)
MIDSURFACE_PARTS = {
    "Base": ((0, 0, 0), (200, 200, 5)),
    "WallA": ((0, 0, 5), (5, 200, 100)),
    "WallB": ((195, 0, 5), (200, 200, 100)),
    "WallC": ((5, 0, 5), (195, 5, 100)),
    "WallD": ((5, 195, 5), (195, 200, 100)),
    "Cover": ((0, 0, 100), (200, 200, 105)),
    "Board": ((60, 60, 30), (140, 140, 32)),
    "PcbTop": ((60, 60, 70), (140, 140, 72)),
    "PcbA": ((60, 60, 32), (62, 140, 70)),
    "PcbB": ((138, 60, 32), (140, 140, 70)),
    "PcbC": ((62, 60, 32), (138, 62, 70)),
    "PcbD": ((62, 138, 32), (138, 140, 70)),
}


def midsurface_model():
    """
    사용자 그림처럼: 하우징 (바닥 · 벽 넷 · 덮개, 5mm 판) 안에 닫힌 PCB 상자 (2mm 판). FEM 은
    판마다 중립면 쉘 - 설계에서 맞닿은 이음마다 두께 반만큼 틈 (2.5mm + 2.5mm, 1mm + 1mm).
    """
    import nx_bolt_tests as harness
    model = Model()
    for name, (low, high) in sorted(MIDSURFACE_PARTS.items()):
        spans = [high[k] - low[k] for k in range(3)]
        axis = spans.index(min(spans))
        u, v = [k for k in range(3) if k != axis]
        origin = list(low)
        origin[axis] = 0.5 * (low[axis] + high[axis])
        du, dv = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        du[u], dv[v] = spans[u], spans[v]
        size = 5.0 if name.startswith(("Pcb", "Board")) else 10.0
        grid_face(model, name.lower(), tuple(origin), tuple(du), tuple(dv),
                  max(1, int(round(max(spans[u], spans[v]) / size))), CAE.MeshCollector(name))
    components = [harness.plate(name, low[2], high[2], x=(low[0], high[0]), y=(low[1], high[1]))
                  for name, (low, high) in sorted(MIDSURFACE_PARTS.items())]
    return harness, components, model


def test_spaces_from_the_design_shape(workdir):
    print("\n[38] (3.20) 공간은 설계 형상으로: 중립면 쉘 하우징 (이음마다 두께 반 틈) 안의 닫힌 PCB"
          " 상자. FEM 형상으로는 하우징 안의 광선 2.3% 가 이음 틈으로 새 하우징 안이 통째로 외부."
          " 설계 형상 (기본) 은 하우징 안 Internal 01 · PCB 상자 안 Internal 02 - 요소 면은 제 판"
          " 두께 반을 지난 공기에서 본다. 창에 FEM 형상과 바뀐 면을 메시마다")
    harness, components, model = midsurface_model()
    pick = [element.Label for element in model.elements
            if model.names.get(id(element)) == "walla"][150]
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_geometry": "fem"})
    outside = members(sim, model, "[RAD]_External_Top")
    check(outside.get("base") == 400 and outside.get("cover") == 400
          and outside.get("walla") == 400 and "약 190 x 190 x 90 mm" in log,
          "FEM 형상: 하우징 안이 이음 틈으로 바깥과 합쳐져 바닥 · 덮개 · 벽 양면이 외부 (실제 %s)"
          % outside)

    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "explain_elements": [pick]})
    groups = dict((name, members(sim, model, name)) for name in (
        "[RAD]_External_Top", "[RAD]_External_Bottom", "[RAD]_Internal_01_Top",
        "[RAD]_Internal_01_Bottom", "[RAD]_Internal_02_Top", "[RAD]_Internal_02_Bottom"))
    housing = dict((key, groups["[RAD]_Internal_01_Top"].get(key, 0)
                    + groups["[RAD]_Internal_01_Bottom"].get(key, 0))
                   for key in ("base", "cover", "walla", "wallb", "wallc", "walld", "board",
                               "pcbtop", "pcba", "pcbb", "pcbc", "pcbd"))
    box = dict((key, groups["[RAD]_Internal_02_Top"].get(key, 0)
                + groups["[RAD]_Internal_02_Bottom"].get(key, 0))
               for key in ("board", "pcbtop", "pcba", "pcbb", "pcbc", "pcbd"))
    outer = dict((key, groups["[RAD]_External_Top"].get(key, 0)
                  + groups["[RAD]_External_Bottom"].get(key, 0))
                 for key in ("base", "cover", "walla", "wallb", "wallc", "walld"))
    # (3.31) 바닥 · 덮개 안쪽 모서리 요소 넷씩은 요소 안 네 점 중 셋이 벽 밑 - 맞닿음
    check(housing == {"base": 396, "cover": 396, "walla": 400, "wallb": 400, "wallc": 361,
                      "walld": 361, "board": 256, "pcbtop": 256, "pcba": 256, "pcbb": 256,
                      "pcbc": 225, "pcbd": 225},
          "설계 형상: 하우징 안 면 (바닥 · 덮개 · 벽 안쪽 · PCB 상자 바깥쪽) 이 모두 Internal 01"
          " - 바닥 · 덮개 모서리 넷씩은 벽 밑이 더 넓어 맞닿음 (3.31) (실제 %s)" % housing)
    check(box == {"board": 256, "pcbtop": 256, "pcba": 256, "pcbb": 256, "pcbc": 225,
                  "pcbd": 225},
          "PCB 상자 안쪽 면이 모두 Internal 02 (실제 %s)" % box)
    check(outer == {"base": 400, "cover": 400, "walla": 400, "wallb": 400, "wallc": 361,
                    "walld": 361},
          "하우징 바깥쪽 면만 외부 (실제 %s)" % outer)
    check("공간 형상: 설계 (3D 구조 모델) - 요소 면을 제 부품 재료 밖 공기에서 봄 7584, 설계에서"
          " 맞닿아 뺌 8, 설계에서는 맞닿았지만 FEM 앞은 다른 부품 0, 재료 속에서 공기를 못 찾음 0"
          in log
          and "FEM 형상으로 나눴다면 (space_compare): 같은 쪽 3796 면, 외부 → 내부 3788" in log
          and "    Structure/Base top : 외부 → 내부 396" in log,
          "요약에 공간 형상과 FEM 형상과 바뀐 면 (메시마다)")
    lines = log.splitlines()
    # (0.9.15) 요소 머리 줄 밑 (3D 광선 기록 줄까지) 아홉 줄
    explain = [line for number, line in enumerate(lines)
               if any(number > back and lines[number - back].startswith("  Element %d " % pick)
                      for back in range(1, 10))]
    check(any("공간 01" in line and "설계 형상: 면 앞 3.5mm 공기에서 봄 ('WallA' 재료를 지나)"
              in line for line in explain)
          and any("외부" in line and "('WallA' 재료를 지나)" in line for line in explain),
          "요소 진단: 중립면 벽의 양쪽 면이 두께 반 (2.5mm) 을 지나 안 (01) · 밖 (외부) 공기에서 봄"
          " (실제 %s)" % [line[:170] for line in explain])

    # UF Facet 이 없는 NX - 설계 형상을 못 써 FEM 형상으로, 까닭을 알림
    from NXOpen import UF
    UF.HAS_FACET = False
    try:
        sim, session, log = run_with_design(workdir, components, model, harness, {
            "create_radiation": False, "space_method": "auto"})
    finally:
        UF.HAS_FACET = True
    check("공간: FEM 형상으로 (설계 형상을 못 씀 - 삼각형으로 나누지 못함 (UF Facet 이 없음))"
          in log and "공간 형상: FEM (" in log
          and members(sim, model, "[RAD]_External_Top").get("base") == 400,
          "UF Facet 이 없으면 FEM 형상으로 하고 까닭을 알림 (실제 %s)"
          % [line for line in log.splitlines() if "공간" in line and "형상" in line][:2])


#: 별 추적기 (Sodern Hydra 비슷한 광학 헤드) 시험 모델의 가운데 (x, y)
STAR_CENTER = (65.0, 65.0)

#: 사각 바디 (아래, 위) - 하우징 130 x 130 x 90 · 안의 PCB 상자 80 x 80 · 받침 (설계에만)
STAR_BOXES = {
    "Base_Plate": [((0, 0, 0), (130, 130, 5))],
    "Main_Frame": [((0, 0, 5), (4, 130, 85)), ((126, 0, 5), (130, 130, 85)),
                   ((4, 0, 5), (126, 4, 85)), ((4, 126, 5), (126, 130, 85))],
    "Top_Cover": [((0, 0, 85), (130, 130, 90))],
    "PCB1": [((25, 25, 20), (105, 105, 22))],
    "PCB_Cover": [((25, 25, 60), (105, 105, 62)), ((25, 25, 22), (27, 105, 60)),
                  ((103, 25, 22), (105, 105, 60)), ((27, 25, 22), (103, 27, 60)),
                  ((27, 103, 22), (103, 105, 60))],
    "Standoff": [((30, 30, 5), (36, 36, 20)), ((94, 30, 5), (100, 36, 20)),
                 ((30, 94, 5), (36, 100, 20)), ((94, 94, 5), (100, 100, 20))],
}

#: Baffle 플랜지 M6 볼트 넷 (대각선 45 도마다, r 60): 원뿔 통 바깥 면이 비스듬히 내려와 아래 끝
#: (지름 110) 에서 지름이 20mm 큰 (130) 플랜지 면으로 이어지고, 그 위에서 아래로 볼트 - 머리 z 97 ~
#: 103, 몸통은 플랜지 → Isolator (플랜지 밑에 깔린 링) → 윗판 속 z 86 까지. 볼트는 설계에만 -
#: (각도, 반지름)
STAR_BOLTS = [(math.radians(45.0 + 90.0 * number), 60.0) for number in range(4)]

#: 윗판 가운데 렌즈 구멍 반지름 (Isolator · Baffle 바닥판 구멍과 같은 지름 50)
STAR_LENS_RADIUS = 25.0


def cone_inner(z):
    """Baffle 원뿔 통 안쪽 반지름 (z 97 에서 53, z 283 에서 71.5)."""
    return 53.0 + 18.5 * (z - 97.0) / 186.0


#: Baffle 베인 다섯 (두께 1mm): 바닥판 (z 97) 과 위 (z 283) 사이 같은 간격, 통 안쪽 벽에서 8mm 안으로
STAR_VANES = [97.0 + 186.0 * number / 6.0 for number in range(1, 6)]

#: 베인 안 반지름 (z) - 통 안쪽 벽에서 8mm 안으로. (시험이 바꿔 쓸 수 있게)
STAR_VANE_INNER = [lambda z: cone_inner(z) - 8.0]


def star_round():
    """둥근 바디들 - STAR_ROUND 에 베인 (STAR_VANE_INNER) 을 넣은 것."""
    inner = STAR_VANE_INNER[0]
    shapes = dict(STAR_ROUND)
    shapes["Baffle"] = STAR_ROUND["Baffle"][:2] + [
        ((inner(z + 1.0), cone_inner(z + 1.0), z), (inner(z + 1.0), cone_inner(z + 1.0), z + 1.0))
        for z in STAR_VANES]
    return shapes

#: 둥근 바디 (안 반지름 · 바깥 반지름 · 높이) 아래 · 위 - Isolator 링 5mm (플랜지 밑에 깔림), Baffle
#: 바닥판 + 플랜지 (가운데 구멍은 Isolator 안 구멍과 같고, 바깥 지름은 원뿔 통 아래 끝 110 보다 20mm
#: 큰 130) 과 원뿔 통 (위에서 지름 147mm), 윗판 가운데 구멍에 든 렌즈 (안 반지름 0 - 원판)
STAR_ROUND = {
    "Isolator": [((25.0, 65.0, 90.0), (25.0, 65.0, 95.0))],
    "Lens": [((0.0, STAR_LENS_RADIUS, 85.0), (0.0, STAR_LENS_RADIUS, 90.0))],
    "Baffle": [((25.0, 65.0, 95.0), (25.0, 65.0, 97.0)),
               ((53.0, 55.0, 97.0), (71.5, 73.5, 283.0))],
}


def tube_shape(bottom, top, sectors=48):
    """
    가운데가 빈 둥근 바디 (링 · 원뿔 통): 아래 (안 r, 바깥 r, z) 와 위. (바깥을 보는 다각형들
    [(꼭짓점 넷 - 안 반지름 0 인 원판은 윗면 · 아랫면이 셋, 바깥 방향)], 윗면 · 아랫면 고리 (바깥 고리,
    안 고리 - 원판은 빈 고리)).
    """
    cx, cy = STAR_CENTER

    def ring(radius, z):
        return [(cx + radius * math.cos(2 * math.pi * k / sectors),
                 cy + radius * math.sin(2 * math.pi * k / sectors), z) for k in range(sectors)]

    inner_b, outer_b = ring(bottom[0], bottom[2]), ring(bottom[1], bottom[2])
    inner_t, outer_t = ring(top[0], top[2]), ring(top[1], top[2])
    disc = bottom[0] <= 0.0 and top[0] <= 0.0
    quads = []
    for k in range(sectors):
        n = (k + 1) % sectors
        angle = 2 * math.pi * (k + 0.5) / sectors
        radial = (math.cos(angle), math.sin(angle), 0.0)
        quads.append(([outer_b[k], outer_b[n], outer_t[n], outer_t[k]], radial))
        if disc:
            quads.append(([inner_t[k], outer_t[n], outer_t[k]], (0.0, 0.0, 1.0)))
            quads.append(([inner_b[k], outer_b[n], outer_b[k]], (0.0, 0.0, -1.0)))
            continue
        quads.append(([inner_b[k], inner_b[n], inner_t[n], inner_t[k]],
                      tuple(-value for value in radial)))
        quads.append(([inner_t[k], inner_t[n], outer_t[n], outer_t[k]], (0.0, 0.0, 1.0)))
        quads.append(([inner_b[k], inner_b[n], outer_b[n], outer_b[k]], (0.0, 0.0, -1.0)))
    if disc:
        return quads, (outer_t, []), (outer_b, [])
    return quads, (outer_t, inner_t), (outer_b, inner_b)


def fan(polygons):
    """바깥을 보는 다각형들 [(꼭짓점, 바깥 방향)] -> UF.FACETS 삼각형 [(꼭짓점 셋, 바깥 방향)]."""
    made = []
    for corners, outward in polygons:
        points = oriented(corners, outward)
        made += [((points[0], points[k], points[k + 1]), outward)
                 for k in range(1, len(points) - 1)]
    return made


def square_ring(radius, half, sectors=48):
    """
    가운데 (STAR_CENTER) 둥근 구멍 (radius) 과 사각 바깥 (가운데에서 +-half) 사이를 같은 각도로 나눈
    고리점 짝 [(구멍 위 점 (x, y), 사각 위 점 (x, y))] - 각도 45 도마다 사각 모서리가 고리점이 된다.
    """
    cx, cy = STAR_CENTER
    pairs = []
    for k in range(sectors):
        angle = 2 * math.pi * k / sectors
        c, s = math.cos(angle), math.sin(angle)
        reach = half / max(abs(c), abs(s))
        pairs.append(((cx + radius * c, cy + radius * s), (cx + reach * c, cy + reach * s)))
    return pairs


def oriented(corners, outward):
    """사각형 꼭짓점 순서를 바깥 방향 쪽에서 보아 반시계로."""
    a, b, c = corners[0], corners[1], corners[2]
    first = [b[k] - a[k] for k in range(3)]
    second = [c[k] - a[k] for k in range(3)]
    normal = (first[1] * second[2] - first[2] * second[1],
              first[2] * second[0] - first[0] * second[2],
              first[0] * second[1] - first[1] * second[0])
    if sum(normal[k] * outward[k] for k in range(3)) < 0:
        return list(corners[::-1])
    return list(corners)


def star_tracker_model():
    """
    (3.20) 사용자 장비와 같은 꼴의 시험 모델 하나 (Sodern Hydra 비슷한 광학 헤드): 사각 하우징
    (130 x 130 x 90, 윗판 가운데 지름 50 구멍에 렌즈) 안에 사각 PCB 상자, 윗판 위에 Baffle (위로
    넓어지는 원뿔 통, 높이 283mm 까지, 안에 베인 다섯 - 통 바깥 면이 비스듬히 내려와 아래 끝 지름
    110 에서 지름 130 플랜지로 이어지고, 가운데는 지름 50 으로 뚫림) 과 그 밑에 깔린 둥근 Isolator
    (5mm). 위에서 M6 볼트 넷이 플랜지 → Isolator → 윗판으로 체결. FEM: 하우징 · Baffle (바닥판 +
    플랜지 · 통 · 베인) 은 중립면 쉘 (이음마다 두께 반 틈), 렌즈는 윗판과 같은 중립면 원판 쉘 (구멍
    가장자리 절점이 맞음), PCB 상자는 안쪽 면 쉘 (안쪽 모서리에서 만나 닫힘), Isolator 는 코팅
    솔리드로 설계보다 바깥이 5mm 좁고 (Element 9762 의 띠), 받침 (Standoff) 과 볼트는 설계에만 있다.
    """
    import nx_bolt_tests as harness
    from NXOpen import Assemblies, UF
    model = Model()
    meshes = dict((name, CAE.MeshCollector(name))
                  for name in list(STAR_BOXES) + list(STAR_ROUND))

    def quad(name, corners, mesh, outward=None):
        model.quad(name, oriented(corners, outward) if outward else corners, mesh)

    def shell(name, mesh, low, high, size, at=None):
        """사각 판 (low, high) 의 중립면 (at 을 주면 그 자리 - 안쪽 면) 에 size mm 쉘."""
        spans = [high[k] - low[k] for k in range(3)]
        axis = spans.index(min(spans))
        u, v = [k for k in range(3) if k != axis]
        mid = 0.5 * (low[axis] + high[axis]) if at is None else at
        nu = max(1, int(round(spans[u] / size)))
        nv = max(1, int(round(spans[v] / size)))
        for i in range(nu):
            for j in range(nv):
                corners = []
                for a, b in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                    point = [0.0, 0.0, 0.0]
                    point[axis] = mid
                    point[u] = low[u] + spans[u] * a / nu
                    point[v] = low[v] + spans[v] * b / nv
                    corners.append(point)
                model.quad(name, corners, mesh)

    def tria(name, corners, mesh, outward):
        element = CAE.Element(len(model.elements) + 1,
                              [CAE.FENode(*corner) for corner in oriented(corners, outward)],
                              mesh, element_type="CTRIA3")
        model.elements.append(element)
        model.names[id(element)] = name

    for name in ("Base_Plate", "Main_Frame"):
        for low, high in STAR_BOXES[name]:
            shell(name.lower(), meshes[name], low, high, 10.0)
    sectors = 48
    # 윗판: 중립면 (z 87.5) 쉘 - 렌즈 구멍 (r 25) 둘레 고리 셋 (r 25 / 35 / 45 / 55) 과 r 55 에서 사각
    # 바깥까지 둘 (각도 45 도마다 사각 모서리). 렌즈는 같은 높이 원판 쉘 (가운데 삼각형 + 고리 둘)
    pairs = square_ring(STAR_LENS_RADIUS, 65.0, sectors)
    cover_z = 87.5

    def cover_point(k, step):
        (hx, hy), (sx, sy) = pairs[k % sectors]
        c, s = (hx - cx) / STAR_LENS_RADIUS, (hy - cy) / STAR_LENS_RADIUS
        if step <= 3:
            radius = STAR_LENS_RADIUS + 10.0 * step
            return [cx + radius * c, cy + radius * s, cover_z]
        share = (step - 3) / 2.0
        inner = (cx + 55.0 * c, cy + 55.0 * s)
        return [inner[0] + (sx - inner[0]) * share, inner[1] + (sy - inner[1]) * share, cover_z]

    cx, cy = STAR_CENTER
    for k in range(sectors):
        for step in range(5):
            quad("top_cover", [cover_point(k, step), cover_point(k, step + 1),
                               cover_point(k + 1, step + 1), cover_point(k + 1, step)],
                 meshes["Top_Cover"], (0.0, 0.0, 1.0))
        (h0, _), (h1, _) = pairs[k], pairs[(k + 1) % sectors]
        lens_rings = (0.0, 8.0, 16.0, STAR_LENS_RADIUS)
        c0 = ((h0[0] - cx) / STAR_LENS_RADIUS, (h0[1] - cy) / STAR_LENS_RADIUS)
        c1 = ((h1[0] - cx) / STAR_LENS_RADIUS, (h1[1] - cy) / STAR_LENS_RADIUS)

        def lens_point(radius, unit):
            return [cx + radius * unit[0], cy + radius * unit[1], cover_z]
        tria("lens", [[cx, cy, cover_z], lens_point(lens_rings[1], c0),
                      lens_point(lens_rings[1], c1)], meshes["Lens"], (0.0, 0.0, 1.0))
        for ring in range(1, 3):
            r0, r1 = lens_rings[ring], lens_rings[ring + 1]
            quad("lens", [lens_point(r0, c0), lens_point(r1, c0), lens_point(r1, c1),
                          lens_point(r0, c1)], meshes["Lens"], (0.0, 0.0, 1.0))
    # PCB 상자는 안쪽 면 메시 - 판마다 상자 안을 보는 면에 쉘이라 안쪽 모서리에서 만나 닫힌다
    inner_faces = {"PCB1": [22.0], "PCB_Cover": [60.0, 27.0, 103.0, 27.0, 103.0]}
    for name in ("PCB1", "PCB_Cover"):
        for (low, high), at in zip(STAR_BOXES[name], inner_faces[name]):
            shell(name.lower(), meshes[name], low, high, 5.0, at=at)
    cx, cy = STAR_CENTER

    def polar(radius, angle, z):
        return [cx + radius * math.cos(angle), cy + radius * math.sin(angle), z]

    # Baffle 바닥판 + 플랜지 (z 96 중립면, r 25 ~ 65) 와 원뿔 통 (중립면 r 54 -> 72.5, z 97 -> 283)
    for k in range(sectors):
        a0, a1 = 2 * math.pi * k / sectors, 2 * math.pi * (k + 1) / sectors
        for ring in range(8):
            r0, r1 = 25.0 + 5.0 * ring, 30.0 + 5.0 * ring
            quad("baffle_floor", [polar(r0, a0, 96.0), polar(r1, a0, 96.0), polar(r1, a1, 96.0),
                                  polar(r0, a1, 96.0)], meshes["Baffle"], (0.0, 0.0, 1.0))
        rows = 18
        for row in range(rows):
            z0, z1 = 97.0 + 186.0 * row / rows, 97.0 + 186.0 * (row + 1) / rows
            r0, r1 = 54.0 + 18.5 * row / rows, 54.0 + 18.5 * (row + 1) / rows
            middle = 0.5 * (a0 + a1)
            quad("baffle_wall", [polar(r0, a0, z0), polar(r0, a1, z0), polar(r1, a1, z1),
                                 polar(r1, a0, z1)], meshes["Baffle"],
                 (math.cos(middle), math.sin(middle), 0.0))
    # 베인: 중립면 쉘 (z + 0.5) - 구멍 가장자리에서 통 안쪽 벽까지 (통 중립면과는 1mm 틈)
    for z in STAR_VANES:
        outer = cone_inner(z + 0.5)
        depth = outer - STAR_VANE_INNER[0](z + 0.5)
        for k in range(sectors):
            a0, a1 = 2 * math.pi * k / sectors, 2 * math.pi * (k + 1) / sectors
            for ring in range(2):
                r0 = outer - depth + 0.5 * depth * ring
                r1 = r0 + 0.5 * depth
                quad("baffle_vane", [polar(r0, a0, z + 0.5), polar(r1, a0, z + 0.5),
                                     polar(r1, a1, z + 0.5), polar(r0, a1, z + 0.5)],
                     meshes["Baffle"], (0.0, 0.0, 1.0))
    # Isolator: 코팅 솔리드 링 r 25 ~ 60 (설계 바깥 65 보다 5mm 좁음), z 90 ~ 95
    solid, coat = CAE.MeshCollector("Isolator(3D)"), meshes["Isolator"]
    radii = tuple(25.0 + 5.0 * step for step in range(8))
    for k in range(sectors):
        a0, a1 = 2 * math.pi * k / sectors, 2 * math.pi * (k + 1) / sectors
        middle = 0.5 * (a0 + a1)
        radial = (math.cos(middle), math.sin(middle), 0.0)
        for ring in range(len(radii) - 1):
            r0, r1 = radii[ring], radii[ring + 1]
            bottom = [polar(r0, a0, 90.0), polar(r1, a0, 90.0), polar(r1, a1, 90.0),
                      polar(r0, a1, 90.0)]
            top = [[p[0], p[1], 95.0] for p in bottom]
            model.hexa(bottom + top, solid)
            quad("isolator_top", top, coat, (0.0, 0.0, 1.0))
            quad("isolator_bottom", bottom, coat, (0.0, 0.0, -1.0))
        quad("isolator_edge", [polar(60.0, a0, 90.0), polar(60.0, a1, 90.0), polar(60.0, a1, 95.0),
                               polar(60.0, a0, 95.0)], coat, radial)
        quad("isolator_edge", [polar(25.0, a0, 90.0), polar(25.0, a1, 90.0), polar(25.0, a1, 95.0),
                               polar(25.0, a0, 95.0)], coat, tuple(-value for value in radial))

    def polygon_face(outer, inner):
        """가운데가 빈 평면 (바깥 고리 + 안 고리) - 스캔이 맞닿은 면을 찾는다."""
        edges = []
        for loop in (outer, inner):
            if not loop:
                continue
            vertices = [NXOpen.Vertex(*point) for point in loop]
            edges += [NXOpen.Edge([vertices[k], vertices[(k + 1) % len(vertices)]])
                      for k in range(len(vertices))]
        return NXOpen.Face(edges, face_type=1)

    components, bodies_of, heights = [], {}, {}
    for name, boxes in STAR_BOXES.items():
        bodies_of.setdefault(name, []).extend(
            harness.solid(name, low[2], high[2], (low[0], high[0]), (low[1], high[1]))
            for low, high in boxes)
        heights.setdefault(name, []).extend(
            value for low, high in boxes for value in (low[2], high[2]))
    # 윗판 가운데 렌즈 구멍: 윗면 · 아랫면은 구멍 고리가 있는 평면, 삼각형은 구멍 둘레 고리점과 사각
    # 바깥 고리점 사이 (모서리마다 삼각형 둘 - 닫힌 바디), 점 검사는 구멍을 뺌
    (low, high), = STAR_BOXES["Top_Cover"]
    cover = bodies_of["Top_Cover"][0]
    pairs = square_ring(STAR_LENS_RADIUS, 0.5 * (high[0] - low[0]))
    square = [(low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1])]
    cover._faces = [polygon_face([(x, y, z) for x, y in square],
                                 [(hole[0], hole[1], z) for hole, _ in pairs])
                    for z in (high[2], low[2])]
    cover._edges = [edge for face in cover._faces for edge in face.GetEdges()]
    cover._holes.append((cx, cy, STAR_LENS_RADIUS))
    polygons = []
    for k in range(len(pairs)):
        (h0, s0), (h1, s1) = pairs[k], pairs[(k + 1) % len(pairs)]
        for z, up in ((high[2], 1.0), (low[2], -1.0)):
            polygons.append(([(h0[0], h0[1], z), (s0[0], s0[1], z), (s1[0], s1[1], z),
                              (h1[0], h1[1], z)], (0.0, 0.0, up)))
        middle = math.atan2(0.5 * (h0[1] + h1[1]) - cy, 0.5 * (h0[0] + h1[0]) - cx)
        polygons.append(([(h0[0], h0[1], low[2]), (h1[0], h1[1], low[2]),
                          (h1[0], h1[1], high[2]), (h0[0], h0[1], high[2])],
                         (-math.cos(middle), -math.sin(middle), 0.0)))
        side = (s1[0] - s0[0], s1[1] - s0[1])
        length = math.hypot(*side)
        polygons.append(([(s0[0], s0[1], low[2]), (s1[0], s1[1], low[2]),
                          (s1[0], s1[1], high[2]), (s0[0], s0[1], high[2])],
                         (side[1] / length, -side[0] / length, 0.0)))
    UF.FACETS[cover.Tag] = fan(polygons)
    for name, tubes in star_round().items():
        bodies = bodies_of.setdefault(name, [])
        heights.setdefault(name, []).extend(
            value for bottom, top in tubes for value in (bottom[2], top[2]))
        for bottom, top in tubes:
            quads, top_loops, bottom_loops = tube_shape(bottom, top)
            faces = [polygon_face(*top_loops), polygon_face(*bottom_loops)]
            body = NXOpen.Body(name, edges=[edge for face in faces for edge in face.GetEdges()],
                               faces=faces)
            reach = max(bottom[1], top[1])
            UF.BOXES[body.Tag] = (cx - reach, cy - reach, bottom[2], cx + reach, cy + reach,
                                  top[2])
            UF.FACETS[body.Tag] = fan(quads)

            def contains(point, bottom=bottom, top=top):
                if not bottom[2] <= point[2] <= top[2]:
                    return False
                share = (point[2] - bottom[2]) / max(top[2] - bottom[2], 1e-9)
                inner = bottom[0] + (top[0] - bottom[0]) * share
                outer = bottom[1] + (top[1] - bottom[1]) * share
                return inner <= math.hypot(point[0] - cx, point[1] - cy) <= outer
            UF.SOLIDS[body.Tag] = contains
            bodies.append(body)
    for name, bodies in bodies_of.items():
        center = 0.5 * (min(heights[name]) + max(heights[name]))
        components.append(Assemblies.Component(
            name, position=(NXOpen.Point3d(0.0, 0.0, center), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart(name, bodies)))
    for number, (angle, radius) in enumerate(STAR_BOLTS):
        x = round(cx + radius * math.cos(angle), 2)
        y = round(cy + radius * math.sin(angle), 2)
        screw = harness.solid("BOLT_M6X16_%d" % (number + 1), 86.0, 103.0, (x - 3.0, x + 3.0),
                              (y - 3.0, y + 3.0))
        screw._is_bolt = True
        components.append(Assemblies.Component(
            "BOLT_M6X16_%d" % (number + 1), position=(NXOpen.Point3d(x, y, 86.0),
                                                     NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("BOLT_M6X16_%d" % (number + 1), [screw])))
    harness.drill(components)
    return harness, components, model


#: 사용자 스케치 (2026-11-03) 의 별 추적기 - PCB (윗판에 매달린 상자 꼴 - 초록) 와 경통 (렌즈) · 검출기
STAR2_PCB = [((22, 22, 33), (108, 108, 35)), ((22, 22, 35), (24, 108, 85)),
                   ((106, 22, 35), (108, 108, 85)), ((24, 22, 35), (106, 24, 85)),
                   ((24, 106, 35), (106, 108, 85))]
STAR2_DETECTOR = [((45, 45, 42), (85, 85, 44))]


def cone2_inner(z):
    """스케치 Baffle 원뿔 통 안쪽 반지름 (z 105 에서 53, z 283 에서 71.5)."""
    return 53.0 + 18.5 * (z - 105.0) / 178.0


def star_tracker2_model(vanes=5, depth=15.0, lens=True, lens_fem=True, stepped=False,
                        surface=False):
    """
    사용자 스케치 (2026-11-03) 를 따른 별 추적기. 바깥 상자 (130 x 130 x 90, 윗판 가운데 지름 50
    구멍) 안에 윗판에 매달린 PCB (초록 - 상자 꼴 86 x 86, 바닥 z 33) 와 그 안 검출기 판 (z 42 ~ 44). 경통 (주황, r 23
    ~ 25, z 60 ~ 92 - 윗판 위로 2mm) 이 윗판 구멍으로 PCB 안까지 내려가고 아래 끝에 턱 (구멍 지름
    16), 렌즈 (지름 46, z 70 ~ 74) 는 경통 안. Baffle 은 바닥판 없이 원뿔 통 (z 105 ~ 283) 아래 끝이
    짧게 곧게 (z 97 ~ 105) 내려와 바깥으로 플랜지 (r 53 ~ 65, z 95 ~ 97), 플랜지 밑 가운데에 Isolator
    링 (r 57 ~ 63, z 90 ~ 95) - 통 아래 끝과 윗판 사이 5mm 는 Baffle 안 공기. 베인 vanes 개 (통 벽에서
    depth mm 안으로). FEM: 판 · 통 · 경통 · 렌즈 · 베인은 중립면 쉘, Isolator 는 코팅 솔리드, 볼트는
    설계에만. lens / lens_fem 이 False 면 설계 / FEM 에서 렌즈를 뺀다.
    """
    import nx_bolt_tests as harness
    from NXOpen import Assemblies, UF
    cx, cy = STAR_CENTER
    sectors = 48
    model = Model()
    names = ("Base_Plate", "Main_Frame", "Top_Cover", "PCB", "Detector", "Lens_Barrel",
             "Lens", "Baffle", "Isolator")
    meshes = dict((name, CAE.MeshCollector(name)) for name in names)
    vane_heights = [105.0 + 178.0 * number / (vanes + 1.0) for number in range(1, vanes + 1)]
    # (0.9.11) stepped: 원뿔 대신 베인 자리마다 계단 - 베인 사이는 곧은 통 (안 반지름 일정), 베인 자리에서
    # 안 반지름이 커진다. 베인 판이 아래 통 위를 덮고 위 통 바깥까지 이어져 바깥에 아래를 보는 계단 면
    step_at = [105.0] + vane_heights + [283.0]
    step_radius = [cone2_inner(step_at[number]) + 2.0 * number for number in range(len(step_at) - 1)]

    def polar(radius, angle, z):
        return [cx + radius * math.cos(angle), cy + radius * math.sin(angle), z]

    def quad(tag, corners, mesh, outward):
        model.quad(tag, oriented(corners, outward), mesh)

    def tria(tag, corners, mesh, outward):
        element = CAE.Element(len(model.elements) + 1,
                              [CAE.FENode(*corner) for corner in oriented(corners, outward)],
                              mesh, element_type="CTRIA3")
        model.elements.append(element)
        model.names[id(element)] = tag

    def flat(tag, mesh, low, high, size, at=None):
        spans = [high[k] - low[k] for k in range(3)]
        axis = spans.index(min(spans))
        u, v = [k for k in range(3) if k != axis]
        mid = 0.5 * (low[axis] + high[axis]) if at is None else at
        nu, nv = max(1, int(round(spans[u] / size))), max(1, int(round(spans[v] / size)))
        for i in range(nu):
            for j in range(nv):
                corners = []
                for a, b in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                    point = [0.0, 0.0, 0.0]
                    point[axis] = mid
                    point[u] = low[u] + spans[u] * a / nu
                    point[v] = low[v] + spans[v] * b / nv
                    corners.append(point)
                model.quad(tag, corners, mesh)

    def annulus(tag, mesh, r0, r1, z, rings):
        for k in range(sectors):
            a0, a1 = 2 * math.pi * k / sectors, 2 * math.pi * (k + 1) / sectors
            for ring in range(rings):
                ra, rb = r0 + (r1 - r0) * ring / rings, r0 + (r1 - r0) * (ring + 1) / rings
                if ra <= 1e-9:
                    tria(tag, [[cx, cy, z], polar(rb, a0, z), polar(rb, a1, z)], mesh,
                         (0.0, 0.0, 1.0))
                else:
                    quad(tag, [polar(ra, a0, z), polar(rb, a0, z), polar(rb, a1, z),
                               polar(ra, a1, z)], mesh, (0.0, 0.0, 1.0))

    def wall(tag, mesh, r0, z0, r1, z1, rows):
        for k in range(sectors):
            a0, a1 = 2 * math.pi * k / sectors, 2 * math.pi * (k + 1) / sectors
            middle = 0.5 * (a0 + a1)
            for row in range(rows):
                za, zb = z0 + (z1 - z0) * row / rows, z0 + (z1 - z0) * (row + 1) / rows
                ra, rb = r0 + (r1 - r0) * row / rows, r0 + (r1 - r0) * (row + 1) / rows
                quad(tag, [polar(ra, a0, za), polar(ra, a1, za), polar(rb, a1, zb),
                           polar(rb, a0, zb)], mesh, (math.cos(middle), math.sin(middle), 0.0))

    # ---- FEM
    flat("base_plate", meshes["Base_Plate"], (0, 0, 0), (130, 130, 5), 10.0)
    for low, high in STAR_BOXES["Main_Frame"]:
        flat("main_frame", meshes["Main_Frame"], low, high, 10.0)
    pairs = square_ring(STAR_LENS_RADIUS, 65.0, sectors)
    for k in range(sectors):
        def cover(n, step):
            (hx, hy), (sx, sy) = pairs[n % sectors]
            c, s = (hx - cx) / STAR_LENS_RADIUS, (hy - cy) / STAR_LENS_RADIUS
            if step <= 3:
                radius = STAR_LENS_RADIUS + 10.0 * step
                return [cx + radius * c, cy + radius * s, 87.5]
            share = (step - 3) / 2.0
            return [cx + 55.0 * c + (sx - cx - 55.0 * c) * share,
                    cy + 55.0 * s + (sy - cy - 55.0 * s) * share, 87.5]
        for step in range(5):
            quad("top_cover", [cover(k, step), cover(k, step + 1), cover(k + 1, step + 1),
                               cover(k + 1, step)], meshes["Top_Cover"], (0.0, 0.0, 1.0))
    for low, high in STAR2_PCB:
        flat("pcb", meshes["PCB"], low, high, 5.0)
    flat("detector", meshes["Detector"], STAR2_DETECTOR[0][0], STAR2_DETECTOR[0][1], 5.0)
    wall("barrel", meshes["Lens_Barrel"], 24.0, 61.0, 24.0, 92.0, 8)
    annulus("barrel_lip", meshes["Lens_Barrel"], 8.0, 24.0, 61.0, 3)
    if lens_fem:
        annulus("lens", meshes["Lens"], 0.0, 23.0, 72.0, 3)
    annulus("baffle_flange", meshes["Baffle"], 54.0, 65.0, 96.0, 2)
    wall("baffle_wall", meshes["Baffle"], 54.0, 96.0, 54.0, 105.0, 2)
    if stepped and surface:
        # (0.9.11) 겉면 메시: 통 안쪽 면 (r = 안 반지름) 과 베인 · 계단 윗면 (z + 1) 에 쉘
        wall("baffle_wall", meshes["Baffle"], step_radius[0], 105.0, step_radius[0],
             vane_heights[0] + 1.0, 3)
        for number, z in enumerate(vane_heights):
            lower, upper = step_radius[number], step_radius[number + 1]
            top = step_at[number + 2] + (1.0 if number + 1 < len(vane_heights) else 0.0)
            wall("baffle_wall", meshes["Baffle"], upper, z + 1.0, upper, top, 1)
            annulus("baffle_vane", meshes["Baffle"], upper - depth, lower, z + 1.0, 2)
            annulus("baffle_step", meshes["Baffle"], lower, upper, z + 1.0, 1)
    elif stepped:
        wall("baffle_wall", meshes["Baffle"], 54.0, 105.0, 54.0, vane_heights[0] + 0.5, 3)
        for number, z in enumerate(vane_heights):
            lower, upper = step_radius[number], step_radius[number + 1]
            top = step_at[number + 2] + (0.5 if number + 1 < len(vane_heights) else 0.0)
            wall("baffle_wall", meshes["Baffle"], upper + 1.0, z + 0.5, upper + 1.0, top, 3)
            annulus("baffle_vane", meshes["Baffle"], upper - depth, lower + 1.0, z + 0.5, 2)
            annulus("baffle_step", meshes["Baffle"], lower + 1.0, upper + 1.0, z + 0.5, 1)
    else:
        wall("baffle_wall", meshes["Baffle"], 54.0, 105.0, 72.5, 283.0, 18)
        for z in vane_heights:
            annulus("baffle_vane", meshes["Baffle"], cone2_inner(z + 0.5) - depth,
                    cone2_inner(z + 0.5), z + 0.5, 2)
    solid, coat = CAE.MeshCollector("Isolator(3D)"), meshes["Isolator"]
    radii = (57.0, 60.0, 63.0)
    for k in range(sectors):
        a0, a1 = 2 * math.pi * k / sectors, 2 * math.pi * (k + 1) / sectors
        middle = 0.5 * (a0 + a1)
        radial = (math.cos(middle), math.sin(middle), 0.0)
        for ring in range(2):
            bottom = [polar(radii[ring], a0, 90.0), polar(radii[ring + 1], a0, 90.0),
                      polar(radii[ring + 1], a1, 90.0), polar(radii[ring], a1, 90.0)]
            top = [[p[0], p[1], 95.0] for p in bottom]
            model.hexa(bottom + top, solid)
            quad("isolator_top", top, coat, (0.0, 0.0, 1.0))
            quad("isolator_bottom", bottom, coat, (0.0, 0.0, -1.0))
        for radius, outward in ((63.0, radial), (57.0, tuple(-v for v in radial))):
            quad("isolator_edge", [polar(radius, a0, 90.0), polar(radius, a1, 90.0),
                                   polar(radius, a1, 95.0), polar(radius, a0, 95.0)], coat,
                 outward)

    # ---- 설계
    def polygon_face(outer, inner):
        edges = []
        for loop in (outer, inner):
            if not loop:
                continue
            vertices = [NXOpen.Vertex(*point) for point in loop]
            edges += [NXOpen.Edge([vertices[k], vertices[(k + 1) % len(vertices)]])
                      for k in range(len(vertices))]
        return NXOpen.Face(edges, face_type=1)

    bodies_of = {}
    boxes = {"Base_Plate": [((0, 0, 0), (130, 130, 5))], "Main_Frame": STAR_BOXES["Main_Frame"],
             "Top_Cover": [((0, 0, 85), (130, 130, 90))], "PCB": STAR2_PCB,
             "Detector": STAR2_DETECTOR}
    for name, items in boxes.items():
        bodies_of[name] = [harness.solid(name, low[2], high[2], (low[0], high[0]),
                                         (low[1], high[1])) for low, high in items]
    cover = bodies_of["Top_Cover"][0]
    square = [(0.0, 0.0), (130.0, 0.0), (130.0, 130.0), (0.0, 130.0)]
    cover._faces = [polygon_face([(x, y, z) for x, y in square],
                                 [(hole[0], hole[1], z) for hole, _ in pairs])
                    for z in (90.0, 85.0)]
    cover._edges = [edge for face in cover._faces for edge in face.GetEdges()]
    cover._holes.append((cx, cy, STAR_LENS_RADIUS))
    polygons = []
    for k in range(sectors):
        (h0, s0), (h1, s1) = pairs[k], pairs[(k + 1) % sectors]
        for z, up in ((90.0, 1.0), (85.0, -1.0)):
            polygons.append(([(h0[0], h0[1], z), (s0[0], s0[1], z), (s1[0], s1[1], z),
                              (h1[0], h1[1], z)], (0.0, 0.0, up)))
        middle = math.atan2(0.5 * (h0[1] + h1[1]) - cy, 0.5 * (h0[0] + h1[0]) - cx)
        polygons.append(([(h0[0], h0[1], 85.0), (h1[0], h1[1], 85.0), (h1[0], h1[1], 90.0),
                          (h0[0], h0[1], 90.0)], (-math.cos(middle), -math.sin(middle), 0.0)))
        side = (s1[0] - s0[0], s1[1] - s0[1])
        length = math.hypot(*side)
        polygons.append(([(s0[0], s0[1], 85.0), (s1[0], s1[1], 85.0), (s1[0], s1[1], 90.0),
                          (s0[0], s0[1], 90.0)], (side[1] / length, -side[0] / length, 0.0)))
    UF.FACETS[cover.Tag] = fan(polygons)
    rounds = {"Lens_Barrel": [((23.0, 25.0, 60.0), (23.0, 25.0, 92.0)),
                              ((8.0, 23.0, 60.0), (8.0, 23.0, 62.0))],
              "Baffle": [((53.0, 65.0, 95.0), (53.0, 65.0, 97.0)),
                         ((53.0, 55.0, 97.0), (53.0, 55.0, 105.0))] + ([
                  ((53.0, 55.0, 105.0), (71.5, 73.5, 283.0))] + [
                  ((cone2_inner(z + 1.0) - depth, cone2_inner(z + 1.0), z),
                   (cone2_inner(z + 1.0) - depth, cone2_inner(z + 1.0), z + 1.0))
                  for z in vane_heights] if not stepped else [
                  ((step_radius[0], step_radius[0] + 2.0, 105.0),
                   (step_radius[0], step_radius[0] + 2.0, vane_heights[0]))] + [
                  ((step_radius[number + 1], step_radius[number + 1] + 2.0, z + 1.0),
                   (step_radius[number + 1], step_radius[number + 1] + 2.0, step_at[number + 2]))
                  for number, z in enumerate(vane_heights)] + [
                  ((step_radius[number + 1] - depth, step_radius[number + 1] + 2.0, z),
                   (step_radius[number + 1] - depth, step_radius[number + 1] + 2.0, z + 1.0))
                  for number, z in enumerate(vane_heights)]),
              "Isolator": [((57.0, 63.0, 90.0), (57.0, 63.0, 95.0))]}
    if lens:
        rounds["Lens"] = [((0.0, 23.0, 70.0), (0.0, 23.0, 74.0))]
    for name, tubes in rounds.items():
        bodies = bodies_of.setdefault(name, [])
        for bottom, top in tubes:
            shape, top_loops, bottom_loops = tube_shape(bottom, top)
            faces = [polygon_face(*top_loops), polygon_face(*bottom_loops)]
            body = NXOpen.Body(name, edges=[edge for face in faces for edge in face.GetEdges()],
                               faces=faces)
            reach = max(bottom[1], top[1])
            UF.BOXES[body.Tag] = (cx - reach, cy - reach, bottom[2], cx + reach, cy + reach,
                                  top[2])
            UF.FACETS[body.Tag] = fan(shape)

            def contains(point, bottom=bottom, top=top):
                if not bottom[2] <= point[2] <= top[2]:
                    return False
                share = (point[2] - bottom[2]) / max(top[2] - bottom[2], 1e-9)
                inner = bottom[0] + (top[0] - bottom[0]) * share
                outer = bottom[1] + (top[1] - bottom[1]) * share
                return inner <= math.hypot(point[0] - cx, point[1] - cy) <= outer
            UF.SOLIDS[body.Tag] = contains
            bodies.append(body)
    components = []
    for name, bodies in bodies_of.items():
        low = min(UF.BOXES[body.Tag][2] for body in bodies)
        high = max(UF.BOXES[body.Tag][5] for body in bodies)
        components.append(Assemblies.Component(
            name, position=(NXOpen.Point3d(0.0, 0.0, 0.5 * (low + high)), NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart(name, bodies)))
    for number, (angle, radius) in enumerate(STAR_BOLTS):
        x = round(cx + radius * math.cos(angle), 2)
        y = round(cy + radius * math.sin(angle), 2)
        screw = harness.solid("BOLT_M6X16_%d" % (number + 1), 86.0, 103.0, (x - 3.0, x + 3.0),
                              (y - 3.0, y + 3.0))
        screw._is_bolt = True
        components.append(Assemblies.Component(
            "BOLT_M6X16_%d" % (number + 1), position=(NXOpen.Point3d(x, y, 86.0),
                                                     NXOpen.Matrix3x3()),
            prototype=NXOpen.LoadedPart("BOLT_M6X16_%d" % (number + 1), [screw])))
    harness.drill(components)
    return harness, components, model


def test_star_tracker(workdir):
    print("\n[40] (3.20) 별 추적기 (Hydra 비슷한 광학 헤드): 사각 하우징 안에 사각 PCB 상자, 윗판"
          " 가운데 지름 50 구멍에 렌즈. 윗판 위 Baffle (원뿔 통 + 베인 다섯, 통 바깥 면이 내려와 아래 끝"
          " 지름 110 에서 지름 130 플랜지, 가운데 지름 50 구멍) 밑에 둥근 Isolator, 위에서 M6 볼트 넷이"
          " 플랜지 → Isolator → 윗판 (볼트는 구멍 없이 셋을 지나 그림). FEM 형상으로는 하우징 안이 이음"
          " 틈 (Main_Frame - Top_Cover 3.5mm) 으로 새 External 이고 PCB 상자 안만 Internal - 사용자"
          " 보고와 같음. 설계 형상은 하우징 안 Internal 01 (렌즈 아랫면 포함) · PCB 상자 안 Internal 02,"
          " 렌즈 윗면은 Baffle 안 External, Isolator 아래 · 위는 맞닿음, FEM Isolator 가 좁은 띠는 FEM 이"
          " 보는 대로 (3.21 - 볼트 몸통을 따라 하우징 안으로 가지 않음)")
    harness, components, model = star_tracker_model()

    def spaces(sim):
        found = {}
        for group in sim.CaeGroups:
            name = group.Name
            if not (name.endswith("_Top") or name.endswith("_Bottom")) or "Check" in name:
                continue
            space = name[len("[RAD]_"):name.rfind("_")]
            entry = found.setdefault(space, {})
            for tag, count in members(sim, model, name).items():
                entry[tag] = entry.get(tag, 0) + count
        return found

    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_geometry": "fem"})
    fem = spaces(sim)
    check(fem.get("External", {}).get("base_plate") == 334
          and fem.get("External", {}).get("top_cover") == 304
          and fem.get("External", {}).get("lens") == 288
          and fem.get("Internal") == {"pcb1": 256, "pcb_cover": 752}
          and "바깥과 합친 닫힌 덩어리 1 개" in log
          and "(Structure/Main_Frame | Structure/Top_Cover)" in log,
          "FEM 형상: 하우징 안 (바닥판 윗면 · 윗판 아랫면 · 프레임 안쪽) 이 External, PCB 상자 안만"
          " Internal (실제 %s)" % fem)

    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    design = spaces(sim)
    check(design.get("Internal_01") == {"base_plate": 165, "main_frame": 400, "top_cover": 224,
                                         "lens": 144, "pcb_cover": 752, "pcb1": 252}
          and design.get("Internal_02") == {"pcb1": 256, "pcb_cover": 752},
          "설계 형상: 하우징 안 Internal 01 (윗판 아랫면 · 렌즈 아랫면, 받침 밑 · 위 4 면씩은 맞닿음,"
          " PCB 상자 바깥 쪽은 판 두께를 지나), PCB 상자 안 Internal 02 (실제 %s)"
          % dict((key, value) for key, value in design.items() if key != "External"))
    check(design.get("External") == {"base_plate": 169, "main_frame": 400, "top_cover": 40,
                                      "lens": 144, "baffle_floor": 384, "baffle_wall": 1728,
                                      "baffle_vane": 960, "isolator_edge": 96},
          "External: 하우징 바깥 · 윗판 윗면 중 Isolator 바깥 64 · 렌즈 윗면 (Baffle 안) · Baffle"
          " 바닥판 + 플랜지 윗면 384 (FEM Isolator (r 60) 바깥 띠 아랫면 48 은 3D 모델에서 Isolator 에"
          " 맞닿아 뺌 - 3.27 contact_basis design) · 통 · 베인 양면 · Isolator 옆면 (실제 %s)"
          % design.get("External"))
    excluded = members(sim, model, "[RAD]_Check_Contact")
    check(excluded.get("top_cover") == 200 and excluded.get("isolator_top") == 336
          and excluded.get("baffle_floor") == 48,
          "윗판 윗면은 3D Isolator 밑 (176 + FEM Isolator 바깥 띠 16 - 3.27) · 프레임 위 아랫면 8 이 맞닿음,"
          " 플랜지 아랫면 띠 48, FEM Isolator 윗면은 Baffle 바닥과 1mm 맞닿음 (실제 %s)" % excluded)
    check("설계에서 맞닿아 뺌 88, 설계에서는 맞닿았지만 FEM 앞은 다른 부품 0" in log
          and "FEM 형상으로 나눴다면 (space_compare): 같은 쪽 4929 면, 외부 → 내부 1937" in log
          and "설계 접촉면: 7 곳" in log,
          "둥근 Isolator 와 윗판 · Baffle 의 맞닿음을 스캔이 찾고, FEM Isolator 가 좁은 띠는 FEM 이"
          " 보는 대로, FEM 형상과 바뀐 면 1937 - (3.31) Isolator · 프레임 둘레에 걸친 윗판 요소 16 은"
          " 요소 안 네 점 중 셋 이상이 맞닿아 뺌")


def split_elements(model):
    """2D 요소마다 넷으로 (같은 법선 · 메시 · 이름) - 같은 모델을 촘촘한 메시로."""
    old, names = list(model.elements), dict(model.names)
    model.elements[:] = []
    model.names.clear()

    def mid(a, b):
        return [(a[k] + b[k]) / 2.0 for k in range(3)]

    for element in old:
        name, mesh = names[id(element)], getattr(element, "Mesh", None)
        points = [(node.Coordinates.X, node.Coordinates.Y, node.Coordinates.Z)
                  for node in element.GetNodes()]
        if element.ElementType == "CQUAD4":
            a, b, c, d = points
            m = [sum(p[k] for p in points) / 4.0 for k in range(3)]
            for corners in ([a, mid(a, b), m, mid(d, a)], [mid(a, b), b, mid(b, c), m],
                            [m, mid(b, c), c, mid(c, d)], [mid(d, a), m, mid(c, d), d]):
                model.quad(name, corners, mesh)
        elif element.ElementType == "CTRIA3":
            a, b, c = points
            for corners in ([a, mid(a, b), mid(c, a)], [mid(a, b), b, mid(b, c)],
                            [mid(c, a), mid(b, c), c], [mid(a, b), mid(b, c), mid(c, a)]):
                made = CAE.Element(len(model.elements) + 1, [CAE.FENode(*p) for p in corners],
                                   mesh, element_type="CTRIA3")
                model.elements.append(made)
                model.names[id(made)] = name
        else:
            element.Label = len(model.elements) + 1
            model.elements.append(element)
            model.names[id(element)] = name


def test_star_tracker_fine(workdir):
    print("\n[41] (3.22) [40] 을 촘촘한 메시로 (2D 요소마다 넷): PCB 상자는 안쪽 면 쉘이라 PCB1 쉘이 덮개"
          " 벽 밑까지 깔리고 덮개 벽 쉘은 옆 벽 속 띠까지 뻗는다. 벽 밑 PCB1 윗면은 설계에서 덮개에"
          " 맞닿고 FEM 의 덮개 요소는 38mm 위 (덮개 재료 속) - 맞닿음. 3.21 까지는 'FEM 상대가 멂' 으로"
          " 하우징 쪽 Internal 01 에 들었다")
    harness, components, model = star_tracker_model()
    split_elements(model)
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    inside_box = members(sim, model, "[RAD]_Internal_02_Top")
    housing = members(sim, model, "[RAD]_Internal_01_Top")
    contact = members(sim, model, "[RAD]_Check_Contact")
    both = members(sim, model, "[RAD]_Check_Excluded")
    check(inside_box.get("pcb1") == 900 and "pcb1" not in housing
          and contact.get("pcb1") == 140,
          "PCB1 윗면: 상자 안 900 은 Internal 02, 덮개 벽 밑 띠 124 는 맞닿음 (받침 밑 16 과 함께 140 -"
          " 3.26: 받침 둘레에 걸친 20 면은 3D 모델에서 밑이 공기라 되돌림)"
          " - 하우징 쪽 Internal 01 에 없음 (실제 상자 안 %s / 하우징 %s / 맞닿음 %s)"
          % (inside_box.get("pcb1"), housing.get("pcb1"), contact.get("pcb1")))
    check("pcb_cover" not in both and housing.get("pcb_cover") == 2048,
          "덮개 벽 쉘이 옆 벽 속으로 뻗은 띠는 제 부품 (덮개) 재료를 지나 하우징 쪽 - 3.27 제 부품의 다른"
          " 바디는 맞닿음이 아님 (실제 양면 빠짐 %s / 하우징 %s)"
          % (both.get("pcb_cover"), housing.get("pcb_cover")))
    check("설계에서 맞닿아 뺌 608" in log and "닫히지 않은 설계 바디" not in log
          and "3D 모델에서 떨어진 면 20 개" in log,
          "설계 맞닿음 584 면 (3D 모델대로 - 프레임 밑 바닥판 · Isolator 밑 윗판 등), 받침 둘레 PCB1 20 면은"
          " 3D 에서 떨어져 되돌림, 닫히지 않은 바디 없음")


def test_star_tracker_sketch(workdir):
    print("\n[46] (3.25) 사용자 스케치의 별 추적기: Baffle 은 바닥판 없이 원뿔 통 아래 끝에서 바깥으로 플랜지,"
          " 플랜지 밑 Isolator 링, 윗판 구멍으로 경통 (렌즈 · 아래 턱) 이 윗판에 매달린 PCB 상자 안까지."
          " Baffle · 경통 렌즈 위는 External, PCB 상자 안 · 경통 렌즈 아래 · 검출기는 Internal 01, PCB 와"
          " 바깥 상자 사이는 Internal 02. 렌즈 아래 경통 안 (칸보다 좁음) 은 이웃 면을 따르되 렌즈 너머"
          " 이웃은 따르지 않는다 (3.24 까지는 렌즈 위 External 이 번짐). 렌즈가 없으면 PCB 상자 안이 경통으로"
          " Baffle 과 이어져 External")
    harness, components, model = star_tracker2_model()
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    groups = dict((group.Name, members(sim, model, group.Name)) for group in sim.CaeGroups)
    external = [groups.get("[RAD]_External_" + side, {}) for side in ("Top", "Bottom")]
    check(external[0].get("baffle_vane") == 480 and external[1].get("baffle_vane") == 480
          and external[0].get("baffle_wall") == 960 and external[1].get("baffle_wall") == 960
          and external[0].get("lens") == 144
          and not any("pcb" in side or "detector" in side for side in external),
          "베인 · 통 양면 · 렌즈 윗면 External, PCB · 검출기는 External 에 없음 (실제 %s)" % external)
    check(groups.get("[RAD]_Internal_02_Bottom", {}).get("lens") == 144
          and groups.get("[RAD]_Internal_02_Top", {}).get("detector") == 64
          and groups.get("[RAD]_Internal_02_Bottom", {}).get("barrel") == 144
          and groups.get("[RAD]_Internal_02_Top", {}).get("barrel") == 288,
          "렌즈 아랫면 · 검출기 · 렌즈 아래 경통 안 (144) · 경통 바깥 (PCB 상자 쪽 288 - 윗판 구멍 속"
          " 48 은 윗판에 맞닿음) 은 Internal 02 (0.9.3: 번호는 구조물 몇 겹 안인지 순 - PCB 상자 안이 02)"
          " (실제 %s)" % dict((name, value) for name, value in groups.items()
                            if name.startswith("[RAD]_Internal_02")))
    check(groups.get("[RAD]_Internal_01_Top", {}).get("base_plate") == 169
          and "pcb" in groups.get("[RAD]_Internal_01_Top", {})
          and "pcb" in groups.get("[RAD]_Internal_01_Bottom", {}),
          "PCB 와 바깥 상자 사이 (바닥판 윗면 · PCB 바깥) 는 Internal 01 (실제 %s)"
          % dict((name, value) for name, value in groups.items()
                 if name.startswith("[RAD]_Internal_02")))
    harness, components, model = star_tracker2_model(lens=False, lens_fem=False)
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    check(top.get("detector") == 64,
          "렌즈가 설계 · FEM 어디에도 없으면 PCB 상자 안이 경통으로 Baffle 과 이어져 External (검출기"
          " %s)" % top.get("detector"))


def test_space_join_by_elements(workdir):
    print("\n[49] (3.32) space_join - 정답을 아는 곳은 요소 번호로: [46] 의 별 추적기에서 PCB 요소 하나 (안쪽"
          " 면은 Internal 01, 바깥 면은 Internal 02) 로 두 공간을 하나로, [\"외부\", 검출기 요소] 로 PCB 상자 안을"
          " External 로. 없는 요소는 [주의]")
    harness, components, model = star_tracker2_model()
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    labels = {}
    for group in sim.CaeGroups:
        for element in group.GetEntities():
            labels.setdefault(element.Label, set()).add(group.Name)
    tags = dict((element.Label, model.names[id(element)]) for element in model.elements)
    pcb = sorted(label for label, names in labels.items() if tags.get(label) == "pcb"
                 and any(name.startswith("[RAD]_Internal_01") for name in names)
                 and any(name.startswith("[RAD]_Internal_02") for name in names))[0]
    detector = sorted(label for label, names in labels.items()
                      if tags.get(label) == "detector")[0]
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto",
        "space_join": [[pcb], ["외부", 999999]]})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    inside = members(sim, model, "[RAD]_Internal_Top")
    inside.update(members(sim, model, "[RAD]_Internal_Bottom"))
    check(names == ["[RAD]_Internal_Bottom", "[RAD]_Internal_Top"]
          and "detector" in inside and "base_plate" in inside
          and "space_join [%d]: 내부 공간 2 개를" % pcb in log
          and "space_join 의 요소를 찾지 못함: 999999" in log,
          "PCB 요소 하나로 Internal 01 · 02 를 하나로 (내부 공간이 하나뿐이라 예전 이름), 없는 요소는"
          " 알림 (실제 %s / %s)" % (names, [line.strip()[:100] for line in log.splitlines()
                                       if "space_join" in line]))
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto",
        "space_join": [["외부", detector]]})
    top = members(sim, model, "[RAD]_External_Top")
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    check(top.get("detector") == 64 and names == ["[RAD]_Internal_Bottom", "[RAD]_Internal_Top"]
          and "space_join [외부 + %d]: 내부 공간 1 개를 외부 로" % detector in log,
          "검출기 요소로 PCB 상자 안 (Internal 01) 을 External 로 - 남은 내부 공간 하나 (실제 검출기 %s /"
          " %s)" % (top.get("detector"), names))


def shelf_housing(gap=3.0, second=None, roof_fem=True, roof_name="Roof"):
    """
    (3.33) 닫힌 하우징 (300 x 300 x 200, 5t 판 여섯) 가운데 높이에 선반 (4t) - 선반 둘레와 벽 사이에
    gap mm 틈. 칸 (5mm) 으로는 선반 위 · 아래가 따로 덩어리고, 틈 넓이 (둘레 x gap) 는 벽 넓이의 1% 쯤.
    FEM 은 판마다 중립면 쉘 (메시 이름 = 부품 이름).
    """
    import nx_bolt_tests as harness
    model = Model()
    design = []
    low, high = 5.0 + gap, 295.0 - gap
    plates = [("Floor", 0.0, 5.0, (0.0, 300.0), (0.0, 300.0)),
              ("Roof", 195.0, 200.0, (0.0, 300.0), (0.0, 300.0)),
              ("WallXm", 5.0, 195.0, (0.0, 5.0), (0.0, 300.0)),
              ("WallXp", 5.0, 195.0, (295.0, 300.0), (0.0, 300.0)),
              ("WallYm", 5.0, 195.0, (5.0, 295.0), (0.0, 5.0)),
              ("WallYp", 5.0, 195.0, (5.0, 295.0), (295.0, 300.0)),
              ("Shelf", 98.0, 102.0, (low, high), (low, high))]
    if second is not None:
        # (3.34) 선반 하나 더 (z 118 ~ 122, 틈 second mm) - 두 선반 사이는 얇은 공간
        plates.append(("Shelf2", 118.0, 122.0, (5.0 + second, 295.0 - second),
                       (5.0 + second, 295.0 - second)))
    for name, z0, z1, x, y in plates:
        design.append(harness.plate(roof_name if name == "Roof" else name, z0, z1, x=x, y=y))
        mesh = CAE.MeshCollector(name)
        spans = (x[1] - x[0], y[1] - y[0], z1 - z0)
        axis = spans.index(min(spans))
        origin = [x[0], y[0], z0]
        origin[axis] += 0.5 * spans[axis]
        u, v = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
        first, second = [k for k in range(3) if k != axis]
        u[first], v[second] = spans[first], spans[second]
        if name == "Roof" and not roof_fem:
            continue                    # (3.35) 3D 에만 있는 덮개 - FEM 메시 없음
        grid_face(model, name.lower(), origin, u, v, 15, mesh)
    return harness, design, model


def test_opening_area_joins_large_spaces(workdir):
    print("\n[50] (3.33) 열린 넓이로 합치기: 큰 하우징 안 선반 둘레 3mm 틈 (넓이 약 3400 mm2) 으로 이어진"
          " 위 · 아래 공간 - 본 비율은 3% 아래 (벽이 넓어서) 지만 열린 넓이가 space_merge_area (225 mm2)"
          " 를 넘어 한 공간. space_merge_area 0 이면 3.32 처럼 둘. 틈이 0.5mm (space_min_opening 아래)"
          " 면 넓이 기준으로도 합치지 않는다")
    harness, design, model = shelf_housing()
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    lines = [line.strip()[:110] for line in log.splitlines() if "열린 넓이" in line]
    check(names == ["[RAD]_Internal_Bottom", "[RAD]_Internal_Top"]
          and "넓이 기준으로" in log,
          "선반 위 · 아래가 한 Internal, 창에 넓이 기준으로 합쳤다고 (실제 %s / %s)" % (names, lines))
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False,
        "space_merge_area": 0})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    lines = [line.strip()[:110] for line in log.splitlines() if "열린 넓이" in line]
    check(len(names) == 4,
          "space_merge_area 0: 위 · 아래가 따로 (01, 02), 창에 합치지 않은 덩어리의 열린 넓이"
          " (실제 %s / %s)" % (names, lines))
    harness, design, model = shelf_housing(gap=0.5)
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    check(len(names) == 4, "0.5mm 틈: 좁은 틈 너머는 셈하지 않아 위 · 아래가 따로 (실제 %s)" % names)


def test_spaces_joined_through_a_small_space(workdir):
    print("\n[51] (3.34) 작은 공간을 사이에 둔 두 공간: 선반 둘 (틈 4mm · 3mm) 사이 얇은 공간은 아래 공간에"
          " 합쳐지고, 위 공간은 그 얇은 공간 (자기보다 좁음) 너머로만 아래를 본다 - 이미 합친 덩어리를"
          " 보면 합친 곳을 본 것으로 세어 셋이 한 Internal (3.33 까지는 위 공간이 따로)")
    harness, design, model = shelf_housing(gap=4.0, second=3.0)
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    check(names == ["[RAD]_Internal_Bottom", "[RAD]_Internal_Top"],
          "세 공간이 한 Internal (실제 %s / %s)" % (names, [
              line.strip()[:110] for line in log.splitlines() if "열린 넓이" in line]))


def test_opening_closed_only_by_an_unmeshed_part(workdir):
    print("\n[52] (3.35) FEM 에 없는 3D 부품 (덮개) 이 막은 넓은 입구: [50] 의 하우징에서 Roof 가 3D 에만"
          " 있고 FEM 메시가 없다. 해석 모델에서는 위가 열려 있으니 안쪽은 External - 3.34 까지는 3D 의"
          " 덮개가 공간을 닫아 Internal. space_cover_share 0 이면 3.34 처럼")
    harness, design, model = shelf_housing(roof_fem=False)
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    lines = [line.strip()[:300] for line in log.splitlines() if "막은 입구" in line]
    check(not names and lines and "막은 부품: Roof" in lines[0] and "외부 로" in lines[0],
          "덮개만 막은 공간과 그 공간에 이어진 선반 아래가 다 External, 창에 막은 부품 (실제 %s / %s)"
          % (names, lines))
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False,
        "space_cover_share": 0})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    check(names == ["[RAD]_Internal_Bottom", "[RAD]_Internal_Top"],
          "space_cover_share 0: 3D 덮개가 닫은 대로 Internal (실제 %s)" % names)


def test_cover_inside_a_meshed_assembly(workdir):
    print("\n[54] (0.9.3) 하위 어셈블리 안의 덮개: 3D 부품 이름이 'Shelf/Lid' (어셈블리 Shelf 의 FEM 은"
          " 있지만 Lid 는 메시가 없음). 0.9.2 는 어셈블리 이름이 맞아 Lid 를 FEM 에 있는 부품으로 봐 그"
          " 안이 Internal. 부품 이름 자체가 맞아야 FEM 에 있는 부품. see_through_parts 로 이름을 적은"
          " 부품 (렌즈 · 창) 도 복사를 막지 않는 것으로")
    harness, design, model = shelf_housing(roof_fem=False, roof_name="Shelf/Lid")
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    lines = [line.strip()[:300] for line in log.splitlines() if "막은 입구" in line]
    check(not names and lines and "Lid" in lines[0],
          "어셈블리 이름만 맞는 덮개 너머는 External (실제 %s / %s)" % (names, lines))
    harness, design, model = shelf_housing()
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto", "space_compare": False,
        "see_through_parts": ["Roof"]})
    names = sorted(group.Name for group in sim.CaeGroups if group.Name.startswith("[RAD]_Internal"))
    check(not names, "see_through_parts 에 적은 Roof (FEM 도 있음) 너머는 External (실제 %s / %s)"
          % (names, [line.strip()[:200] for line in log.splitlines() if "막은 입구" in line]))


def test_islands_inside_a_contact_face(workdir):
    print("\n[55] (0.9.4) 맞닿은 면에 둘러싸인 작은 섬: 판 A (200 x 200, 5mm 요소) 위 0.5mm 에 판 B (100 x"
          " 100) 가 맞닿고 B 가운데에 10 x 10mm 구멍 (볼트 자리). 구멍 밑 A 요소 넷은 법선 광선이 B 를 못"
          " 만나 External 에 남았다 - 둘레가 모두 맞닿은 면이면 같이 뺀다. 작은 판 C (20 x 20) 가운데만"
          " D 가 맞닿은 곳의 남은 둘레 (판 가장자리에 닿음) 는 그대로 External")
    def build():
        model = Model()
        grid_face(model, "plate_a", (0, 0, 0.0), (200, 0, 0), (0, 200, 0), 40,
                  CAE.MeshCollector("PlateA"))
        holed_face(model, "plate_b", (50, 50, 0.5), (100, 0, 0), (0, 100, 0), 20,
                   CAE.MeshCollector("PlateB"), set([(9, 9), (9, 10), (10, 9), (10, 10)]))
        grid_face(model, "plate_c", (300, 0, 0.0), (20, 0, 0), (0, 20, 0), 4,
                  CAE.MeshCollector("PlateC"))
        grid_face(model, "plate_d", (305, 5, 0.5), (10, 0, 0), (0, 10, 0), 2,
                  CAE.MeshCollector("PlateD"))
        return model
    model = build()
    occurrences = [fem_occurrence("D:/cae/Plates_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"create_radiation": False})
    top = members(sim, model, "[RAD]_External_Top")
    lines = [line.strip()[:160] for line in log.splitlines() if "작은 섬" in line]
    check(top.get("plate_a") == 1200 and top.get("plate_c") == 12 and lines
          and "작은 섬 1 곳 (면 4)" in lines[0],
          "구멍 밑 A 요소 넷도 맞닿음 (A 윗면 External 1200), C 의 둘레 12 는 그대로 (실제 %s / %s)"
          % (top, lines))
    model = build()
    occurrences = [fem_occurrence("D:/cae/Plates_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"create_radiation": False,
                                                   "contact_island_area": 0})
    top = members(sim, model, "[RAD]_External_Top")
    check(top.get("plate_a") == 1204, "contact_island_area 0: 0.9.3 처럼 구멍 밑 넷이 External"
          " (실제 %s)" % top)


def test_contact_pairs(workdir):
    print("\n[56] (0.9.5) contact_pairs: 판 A 위 3mm 에 판 B (중립면으로 그린 6t 판 - FEM 에서는 3mm 떨어짐)."
          " contact_gap (1mm) 으로는 맞닿음이 아니라 A 윗면 · B 아랫면이 그룹에 든다. [\"PlateA\","
          " \"PlateB\", 4] 를 적으면 두 메시 사이만 4mm 까지 맞닿음. 창의 전달용 요약 F 줄에 그 거리")
    def build():
        model = Model()
        grid_face(model, "plate_a", (0, 0, 0.0), (200, 0, 0), (0, 200, 0), 20,
                  CAE.MeshCollector("PlateA"))
        grid_face(model, "plate_b", (50, 50, 3.0), (100, 0, 0), (0, 100, 0), 10,
                  CAE.MeshCollector("PlateB"))
        grid_face(model, "plate_c", (0, 0, -3.0), (200, 0, 0), (0, 200, 0), 20,
                  CAE.MeshCollector("PlateC"))
        return model
    model = build()
    occurrences = [fem_occurrence("D:/cae/Plates_fem1.fem", model.elements)]
    sim, session, log = run(workdir, occurrences, {"create_radiation": False,
                                                   "space_method": "auto"})
    before = sum(1 for group in sim.CaeGroups if "_Check_" not in group.Name
                 for name, count in members(sim, model, group.Name).items()
                 if name == "plate_a" and group.Name.endswith("_Top") for _ in range(count))
    model = build()
    occurrences = [fem_occurrence("D:/cae/Plates_fem1.fem", model.elements)]
    sim, session, log2 = run(workdir, occurrences, {
        "create_radiation": False, "space_method": "auto",
        "contact_pairs": [["PlateA", "PlateB", 4.0]]})
    after = sum(1 for group in sim.CaeGroups if "_Check_" not in group.Name
                for name, count in members(sim, model, group.Name).items()
                if name == "plate_a" and group.Name.endswith("_Top") for _ in range(count))
    below = sum(1 for group in sim.CaeGroups if "_Check_" not in group.Name
                for name, count in members(sim, model, group.Name).items()
                if name == "plate_a" and group.Name.endswith("_Bottom") for _ in range(count))
    lines = [line.strip()[:120] for line in log.splitlines() if line.strip().startswith("F ")]
    check(before == 400 and after == 300 and below == 400
          and any("3.0~3.0mm" in line for line in lines),
          "A 윗면: 적기 전 400 (B 밑 100 포함), 적은 뒤 300. C 와 마주한 A 아랫면 400 은 그대로 (쌍이 아님)."
          " F 줄에 거리 (실제 %s / %s / %s / %s)" % (before, after, below, lines))


def test_triangles_facing_inward_are_turned(workdir):
    print("\n[57] (0.9.6) 삼각형 방향을 형상으로 다시 본다: 판 (원판 r50, 5t) 의 위 · 아랫면 삼각형만 안쪽을"
          " 보게 뒤집은 바디 (돌려 놓인 부품에서 면 법선이 어긋난 것), 통째로 뒤집힌 바디, 속이 빈 바디"
          " (안쪽 껍질은 빈 곳을 봄 - 그대로), 바른 바디. 뒤집은 뒤에는 판 가운데 (중립면) 요소가 제 재료"
          " 속으로 읽힌다 (뒤집힌 채로는 재료 밖 - 공기 2.5mm)")
    journal = load_journal()

    def tris(raw, owner):
        return [(a, journal.sub(b, a), journal.sub(c, a), owner) for a, b, c in raw]

    def flipped(raw):
        return [(a, c, b) for a, b, c in raw]

    plate = prism_triangles(50.0, 0.0, 0.0, 5.0)
    mixed = [tri if abs(tri[0][2] - tri[1][2]) > 1e-9 or abs(tri[0][2] - tri[2][2]) > 1e-9
             else (tri[0], tri[2], tri[1]) for tri in plate]          # 위 · 아랫면만 뒤집음
    whole = flipped(prism_triangles(20.0, 0.0, 0.0, 30.0, center=(200.0, 0.0)))
    hollow = (prism_triangles(40.0, 0.0, 0.0, 40.0, center=(400.0, 0.0))
              + flipped(prism_triangles(25.0, 0.0, 10.0, 30.0, center=(400.0, 0.0))))
    good = prism_triangles(30.0, 10.0, 0.0, 20.0, center=(600.0, 0.0))
    triangles = tris(mixed, 0) + tris(whole, 1) + tris(hollow, 2) + tris(good, 3)
    pieces = journal.design_pieces(triangles)
    grid = journal.Grid.for_triangles(triangles, 0)
    bodies = [(owner, members) for owner, members, closed, _ in pieces if closed]
    flips, turned_whole, turned_part = journal.outward_flips(triangles, grid, bodies)
    by_owner = {}
    for number in flips:
        by_owner[triangles[number][3]] = by_owner.get(triangles[number][3], 0) + 1
    check(len(bodies) == 5 and by_owner == {0: 48, 1: len(whole)}
          and (turned_whole, turned_part) == (1, 1),
          "판은 위 · 아랫면 48 개만, 통째 뒤집힌 바디는 모두, 속 빈 바디 · 바른 바디는 그대로"
          " (실제 바디 %d, 뒤집음 %s, 통째 %d / 일부 %d)"
          % (len(bodies), by_owner, turned_whole, turned_part))
    center = (10.0, 7.0, 2.5)
    results = []
    for fixed in (False, True):
        current = list(triangles)
        if fixed:
            for number in flips:
                a, e1, e2, owner = current[number]
                current[number] = (a, e2, e1, owner)
        normals = [journal.unit(journal.cross(tri[1], tri[2])) or (0.0, 0.0, 0.0)
                   for tri in current]
        seen = {}
        kind = journal.design_launch(grid, current, normals, center, (0.0, 0.0, 1.0), 1.0, 30.0,
                                     0.6, frozenset([0]), seen)[0]
        results.append((kind, 0 in seen.get("started", ())))
    check(results[0][1] is False and results[1] == ("air", True),
          "판 가운데 점: 뒤집힌 채로는 재료 밖, 바로잡은 뒤에는 제 재료 속에서 나와 공기 (실제 %s)"
          % results)


def test_bodies_inside_a_sub_assembly_are_placed(workdir):
    print("\n[58] (0.9.7) 하위 어셈블리 안 부품의 삼각형 자리: 삼각형이 부품 좌표로 오고 GetPosition 이 부모"
          " 어셈블리 안의 자리일 때, 부품 자리 하나로는 안 맞아 부모 자리까지 이어 붙여 맞춘다. 어느"
          " 것으로도 부품 상자에 안 들면 그 바디는 쓰지 않고 이름을 남긴다 (전에는 엉뚱한 자리에 그대로)")
    import nx_bolt_tests as harness
    from NXOpen import Assemblies
    scan = harness.load_journal()
    parent = Assemblies.Component("Sub", position=(NXOpen.Point3d(100, 0, 0), NXOpen.Matrix3x3()))
    child = Assemblies.Component("Plate", position=(NXOpen.Point3d(0, 50, 0), NXOpen.Matrix3x3()))
    child.Parent = parent
    parent.Parent = None
    local = [((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 5.0)),
             ((10.0, 10.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 5.0))]
    item = {"name": "Sub/Plate", "component": child, "box": (100.0, 50.0, 0.0, 110.0, 60.0, 5.0)}
    stats = {}
    placed = scan.placed_triangles(item, local, stats)
    check(placed and placed[0][0] == (100.0, 50.0, 0.0) and not stats,
          "부품 (0, 50, 0) · 부모 (100, 0, 0) 를 이어 (100, 50, 0) 으로 (실제 %s / %s)"
          % (placed[0][0] if placed else placed, stats))
    stats = {}
    item = {"name": "Sub/Lost", "component": child, "box": (500.0, 500.0, 0.0, 510.0, 510.0, 5.0)}
    placed = scan.placed_triangles(item, local, stats)
    check(placed == [] and stats.get("자리 못 맞춤") == ["Sub/Lost"],
          "어느 자리로도 상자에 안 드는 바디는 쓰지 않고 이름을 남김 (실제 %s / %s)"
          % (len(placed), stats))
    item = {"name": "Top", "component": child, "box": (0.0, 0.0, 0.0, 10.0, 10.0, 5.0)}
    placed = scan.placed_triangles(item, local, {})
    check(placed == local, "이미 top 좌표인 삼각형은 그대로")
    # (0.9.9) 둥근 부품: 부품 상자 (꼭짓점으로 잡음) 가 삼각형보다 작아도 제자리면 그대로 쓴다
    stats = {}
    item = {"name": "Lens", "component": child, "box": (3.0, 3.0, 0.0, 7.0, 7.0, 5.0)}
    placed = scan.placed_triangles(item, local, stats)
    check(placed == local and not stats,
          "(0.9.9) 상자를 3mm 씩 넘는 둥근 부품도 가운데가 맞으면 그대로 (0.9.7 · 0.9.8 은 뺌) (실제 %s / %s)"
          % (len(placed), stats))


def test_faces_under_fasteners_stay_in_the_group(workdir):
    print("\n[59] (0.9.8) 볼트 머리 밑 면은 빼지 않는다: 판 A (z 0~5) 윗면에 볼트 머리 (z 5~12) 가 놓이고,"
          " 옆에는 구조물 블록 B (z 5~15) 가 맞닿는다. B 밑 면은 맞닿음으로 빠지고 볼트 밑 면은 External"
          " 에 남는다 (0.9.7 까지는 볼트 밑도 뺌). fastener_contact 를 켜면 0.9.7 처럼")
    import nx_bolt_tests as harness
    def build():
        model = Model()
        grid_face(model, "plate_a", (0, 0, 5.0), (100, 0, 0), (0, 100, 0), 20,
                  CAE.MeshCollector("PlateA"))
        grid_face(model, "block_b", (60, 60, 15.0), (30, 0, 0), (0, 30, 0), 6,
                  CAE.MeshCollector("BlockB"))
        design = [harness.plate("PlateA", 0.0, 5.0, x=(0.0, 100.0), y=(0.0, 100.0)),
                  harness.plate("BlockB", 5.0, 15.0, x=(60.0, 90.0), y=(60.0, 90.0)),
                  harness.bolt("Bolt_M4", 22.5, 22.5, z_low=5.0, z_high=12.0)]
        return model, design
    counts = {}
    for flag in (False, True):
        model, design = build()
        sim, session, log = run_with_design(workdir, design, model, harness, {
            "create_radiation": False, "space_method": "auto", "fastener_contact": flag})
        counts[flag] = (members(sim, model, "[RAD]_External_Top").get("plate_a"),
                        [line.strip()[:110] for line in log.splitlines()
                         if line.strip().startswith(("C ", "T "))])
    check(counts[False][0] == 364 and counts[True][0] == 363
          and any("볼트 밑 1" in line for line in counts[False][1]),
          "A 윗면 400 중 B 밑 36 은 빠지고 볼트 밑 1 은 External 에 (364). fastener_contact 면 363"
          " (실제 %s)" % counts)


def test_bolt_in_a_partner_hole_is_contact(workdir):
    print("\n[60] (0.9.9) 볼트 구멍 자리: 판 A (z 0~5) 위에 구멍 난 블록 C (z 5~15, 구멍 r3) 가 맞닿고 볼트"
          " 몸통 (r2.5) 이 그 구멍을 지난다. 구멍 가운데 밑의 A 면은 볼트를 따라가면 건너편 공기지만, 볼트"
          " 둘레가 C 재료이므로 A - C 가 맞닿은 자리. 빈 면 위의 볼트 머리 밑은 맞닿음이 아님")
    journal = load_journal()

    def tris(raw, owner):
        return [(a, journal.sub(b, a), journal.sub(c, a), owner) for a, b, c in raw]

    triangles = (tris(prism_triangles(50.0, 0.0, 0.0, 5.0), 0)
                 + tris(prism_triangles(20.0, 3.0, 5.0, 15.0), 1)
                 + tris(prism_triangles(2.5, 0.0, 5.0, 18.0), 2)
                 + tris(prism_triangles(4.0, 0.0, 5.0, 9.0, center=(35.0, 0.0)), 3))
    grid = journal.Grid.for_triangles(triangles, 0)
    normals = [journal.unit(journal.cross(tri[1], tri[2])) or (0.0, 0.0, 0.0) for tri in triangles]
    own, fasteners = frozenset([0]), frozenset([2, 3])
    up = (0.0, 0.0, 1.0)
    in_hole = journal.fastener_seat(grid, triangles, normals, (0.4, 0.3, 5.0), up, 1.0, 30.0,
                                    own, fasteners)
    under_head = journal.fastener_seat(grid, triangles, normals, (35.5, 0.4, 5.0), up, 1.0, 30.0,
                                       own, fasteners)
    free_face = journal.fastener_seat(grid, triangles, normals, (-35.0, 0.0, 5.0), up, 1.0, 30.0,
                                      own, fasteners)
    kind = journal.design_launch(grid, triangles, normals, (0.4, 0.3, 5.0), up, 1.0, 30.0, 0.6,
                                 own | fasteners)[0]
    check(in_hole == 1 and under_head is None and free_face is None and kind == "air",
          "구멍 속 볼트 밑은 C 와 맞닿은 자리, 볼트 머리 밑 · 빈 면은 아님 (볼트를 따라가면 %s)"
          " (실제 %s / %s / %s)" % (kind, in_hole, under_head, free_face))


def test_mesh_lying_off_its_part(workdir):
    print("\n[61] (0.9.10) 제 3D 부품에서 조금 떨어져 놓인 메시: 판 B (3D z 3~5, 2t) 위에 판 A (3D z 5~15)"
          " 가 맞닿는다. B 의 FEM 은 z 2 (판 아랫면보다 1mm 아래 - 더 두꺼운 판의 중립면으로 만든 것)."
          " 0.9.9 는 B 를 3D 와 어긋난 메시로 봐 FEM 거리 (A 요소까지 8mm) 로 가렸고 B 윗면이 그룹에"
          " 들었다. 요소 면이 제 부품에 드는 자리부터 3D 로 봐 B 윗면도 A 와 맞닿음")
    import nx_bolt_tests as harness
    model = Model()
    grid_face(model, "plate_a", (0, 0, 10.0), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("PlateA"))
    grid_face(model, "plate_b", (0, 0, 2.0), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("PlateB"))
    design = [harness.plate("PlateA", 5.0, 15.0, x=(0.0, 100.0), y=(0.0, 100.0)),
              harness.plate("PlateB", 3.0, 5.0, x=(0.0, 100.0), y=(0.0, 100.0))]
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    lines = [line.strip()[:150] for line in log.splitlines()
             if "떨어져 놓인 메시" in line or "어긋" in line]
    check(top == {"plate_a": 100} and bottom == {"plate_b": 100}
          and any("PlateB" in line and "떨어져 놓인 메시" in line for line in lines)
          and not any("[주의] 이름은 3D 부품에 맞지만" in line for line in lines),
          "A 윗면 · B 아랫면만 External, 맞닿은 A 아랫면 · B 윗면은 빠짐. 창에 떨어져 놓인 메시 (실제 %s / %s /"
          " %s)" % (top, bottom, lines))


def test_plate_lying_in_its_partner(workdir):
    print("\n[62] (0.9.11) 상대 재료 속에 놓인 판: Base (3D z 47~57) 가 Interface (3D z 45~47) 위에 맞닿는다."
          " Base 의 FEM 은 z 46.8 · 45.7 (제 부품 아랫면보다 0.2 · 1.3mm 아래 - Interface 재료 속), Interface 의"
          " FEM 은 z 44 (제 부품보다 1mm 아래 공기). 0.9.10 은 Base 아랫면이 Interface 를 지나 그 밑 공기로 가"
          " External_Bottom 에 들었다. 면 뒤에서라도 제 부품을 나오자마자 상대에 들면 맞닿음")
    import nx_bolt_tests as harness
    model = Model()
    grid_face(model, "base_near", (0, 0, 46.8), (50, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("Base"))
    grid_face(model, "base_deep", (50, 0, 45.7), (50, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("Base"))
    grid_face(model, "interface", (0, 0, 44.0), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("Interface"))
    design = [harness.plate("Base", 47.0, 57.0, x=(0.0, 100.0), y=(0.0, 100.0)),
              harness.plate("Interface", 45.0, 47.0, x=(0.0, 100.0), y=(0.0, 100.0))]
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    lines = [line.strip()[:150] for line in log.splitlines() if line.strip().startswith("C 3D 맞닿음")]
    reasons = [line.strip()[:150] for line in log.splitlines() if line.strip().startswith("K ")]
    check(any(line.startswith("K Base bottom 뺌 200: 3D Interface 0.0mm 200") for line in reasons),
          "(0.9.12) 전달용 요약 K 줄: 맞닿음으로 뺀 면의 메시 · 까닭 (실제 %s)" % reasons)
    check(top == {"base_near": 100, "base_deep": 100} and bottom == {"interface": 100}
          and any("상대 재료 속 요소 200" in line for line in lines),
          "Base 윗면 · Interface 아랫면만 External, Base 아랫면 · Interface 윗면은 맞닿음. C 줄에 상대 재료 속"
          " 요소 200 (실제 %s / %s / %s)" % (top, bottom, lines))

    print("    (0.9.11) 떨어진 메시가 건너뛰는 공기는 떨어진 거리만큼만 - 계단 아래 6mm 공기는 건너뛰지 않는다")
    journal = load_journal()

    def tris(raw, owner):
        return [(a, journal.sub(b, a), journal.sub(c, a), owner) for a, b, c in raw]
    triangles = (tris(prism_triangles(50.0, 0.0, -6.0, -4.0), 0)
                 + tris(prism_triangles(50.0, 0.0, -8.0, -6.0), 1))
    grid = journal.Grid.for_triangles(triangles, 0)
    normals = [journal.unit(journal.cross(tri[1], tri[2])) or (0.0, 0.0, 0.0) for tri in triangles]
    down = (0.0, 0.0, -1.0)
    wide = journal.design_launch(grid, triangles, normals, (0.0, 0.0, 2.0), down, 0.0, 30.0, 0.6,
                                 frozenset([0]), None, (10.0, frozenset([0])))[0]
    capped = journal.design_launch(grid, triangles, normals, (0.0, 0.0, 2.0), down, 0.0, 30.0, 0.6,
                                   frozenset([0]), None, (1.5, frozenset([0])))[0]
    check(wide == "touch" and capped == "air",
          "10mm 까지 건너뛰면 6mm 공기를 지나 맞닿음, 1.5mm 까지면 공기 (실제 %s / %s)" % (wide, capped))


def test_stepped_baffle(workdir):
    print("\n[63] (0.9.12) 계단형 Baffle: 원뿔 대신 베인 자리마다 안 반지름이 커지는 곧은 통 (베인 판이 아래 통"
          " 위를 덮고 위 통 바깥까지 - 바깥에 아래를 보는 계단 면). 계단 면 · 베인 · 통은 양면 다 External."
          " 전달용 요약에 좁은 틈 면 (Check_Narrow) 을 정한 방법 · 공간 Q 줄")
    harness, components, model = star_tracker2_model(stepped=True)
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    baffle = dict((name, (top.get(name), bottom.get(name)))
                  for name in ("baffle_step", "baffle_vane", "baffle_wall"))
    narrow = [line.strip()[:150] for line in log.splitlines() if line.strip().startswith("Q ")]
    check(baffle == {"baffle_step": (240, 240), "baffle_vane": (480, 480),
                     "baffle_wall": (960, 960)}
          and any(line.startswith("Q Lens_Barrel bottom 좁은 틈 144: 이웃 면 → 01 144")
                  for line in narrow),
          "계단 면 · 베인 · 통 양면 External, Q 줄 (실제 %s / %s)" % (baffle, narrow))


def test_explain_elements_as_nx_shows_them(workdir):
    print("\n[64] (0.9.13) explain_elements 에 NX 가 보이는 그대로 'E3005 [803]' (요소 번호, [] FE 모델 번호) 를"
          " 적어도 그 요소 하나. 번호만 적어 FEM 다섯 곳에 같은 번호가 있으면 진단하지 않고 고를 FEM 을 알림")
    occurrences = []
    for number in range(1, 6):
        model = Model()
        grid_face(model, "plate%d" % number, (0, 0, 20.0 * number), (50, 0, 0), (0, 50, 0), 3,
                  CAE.MeshCollector("Plate"))
        for local, element in enumerate(model.elements, 1):
            element.Label = 1000 * number + local       # .sim 에서 NX 가 보이는 번호 (어셈블리 FEM)
        occurrence = fem_occurrence("D:/cae/P%d_fem1.fem" % number, model.elements)
        occurrence.JournalIdentifier = "%d" % (800 + number)
        occurrences.append(occurrence)
    sim, session, log = run(workdir, occurrences, {
        "design_contacts": False, "create_radiation": False, "space_method": "auto",
        "explain_elements": [5, "E3005 [803]", "P4:5"]})
    lines = log[log.find("요소 진단"):].splitlines()[:16]
    heads = [line.strip() for line in lines if line.strip().startswith("Element ")]
    check(heads == ["Element 5 (P3) NX 번호 3005 FE 모델 [803]",
                    "Element 5 (P4) NX 번호 4005 FE 모델 [804]"]
          and any("'5' 는 FEM 5 곳에 같은 번호가 있어 진단하지 않음" in line for line in lines)
          and any("'E3005 [803]' -> NX 번호 3005, FE 모델 [803]: P3 의 5" in line for line in lines),
          "NX 표시 그대로 · FEM이름:번호 는 한 요소, 번호만이면 FEM 을 고르라고 알림 (실제 %s)"
          % [line.strip()[:120] for line in lines])


def test_overlap_and_one_mesh_for_two_parts(workdir):
    print("\n[65] (0.9.14) (1) Base (3D z 46.8~57) 가 Interface (3D z 45~47) 에 0.2mm 묻힘 - Base 아랫면은 Interface"
          " 를 지나 그 밑 공기로 가지 않고 맞닿음. (2) Baffle FEM (메시 하나 '2d_mesh(1)') 이 3D 부품 둘 (통 z 0~5 ·"
          " 그 위 베인 링 z 5~6 - 둘 다 이름 'Baffle') 을 한 덩어리로 메시 - 링 중립면 요소 아랫면은 통에 맞닿음이 아니라"
          " 통을 지나 그 밑 공기 (External_Bottom)")
    import nx_bolt_tests as harness
    model = Model()
    grid_face(model, "base", (0, 0, 52.0), (100, 0, 0), (0, 100, 0), 10, CAE.MeshCollector("Base"))
    grid_face(model, "interface", (0, 0, 46.0), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("Interface"))
    design = [harness.plate("Base", 46.8, 57.0, x=(0.0, 100.0), y=(0.0, 100.0)),
              harness.plate("Interface", 45.0, 47.0, x=(0.0, 100.0), y=(0.0, 100.0))]
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(top == {"base": 100} and bottom == {"interface": 100},
          "겹친 맞닿음: Base 윗면 · Interface 아랫면만 External (실제 %s / %s)" % (top, bottom))

    model = Model()
    grid_face(model, "ring", (0, 0, 5.5), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("2d_mesh(1)"))
    design = [harness.plate("Baffle", 0.0, 5.0, x=(0.0, 100.0), y=(0.0, 100.0)),
              harness.plate("Baffle", 5.0, 6.0, x=(0.0, 100.0), y=(0.0, 100.0))]
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto"},
        occurrences=[fem_occurrence("D:/cae/Baffle_fem1.fem", model.elements)])
    top = members(sim, model, "[RAD]_External_Top")
    bottom = members(sim, model, "[RAD]_External_Bottom")
    check(top == {"ring": 100} and bottom == {"ring": 100},
          "메시 하나가 부품 둘: 링 요소 양면 External - 통과의 맞닿음으로 빼지 않음 (실제 %s / %s)"
          % (top, bottom))


def test_fem_names_with_a_version_and_no_extension(workdir):
    print("\n[53] (0.9.2) 확장자 없는 FEM 이름 'STS_Cover1 [1.0]' (버전에 점) 도 3D 부품 이름과 맞는다 -"
          " 0.9.1 까지는 점에서 잘라 'STS_Cover1 [1' 이 되어 모든 부품이 'FEM 에 없음' · 모든 메시가"
          " '설계 부품과 이름이 맞지 않음' 이 됐다")
    journal = load_journal()
    pairs = [("STS_Cover1 [1.0]", "STS_Cover1 [1.0]", True),
             ("STS_Lens_Barrel_F1.2 [1.0]", "STS_Lens_Barrel_F1.2 [1.0]", True),
             ("STS_Lens_Barrel_F1.2 [1.0]", "STS_Lens_Barrel_F1.2 [1.1]_fem1", True),
             ("STS_Lens4_F1.2 [1.0]", "D:/cae/STS_Lens4_F1.2 [1.0]_fem1.fem", True),
             ("STS_Cover1 [1.0]", "STS_Cover10 [1.0]", False),
             ("STS_Lens4_F1.2 [1.0]", "STS_Lens5_F1.2 [1.0]", False)]
    wrong = [(part, fem) for part, fem, expected in pairs
             if journal.part_matches(part, fem, "2d_mesh(1)") != expected]
    check(not wrong and journal.plain_fem_name("STS_Cover1 [1.0]_fem1") == "STS_Cover1 [1.0]",
          "부품 이름과 FEM 이름 맞추기 (틀린 것 %s / %s)"
          % (wrong, journal.plain_fem_name("STS_Cover1 [1.0]_fem1")))


def test_vanes_external_at_any_depth(workdir):
    print("\n[45] (3.24) 베인이 얕든 깊든 Baffle 안은 External: 베인 스물 (간격 9mm) 구멍이 시야 반각 3 도"
          " 원뿔을 따라 좁은 Baffle, 베인 열여섯 (간격 11mm) 이 통 벽에서 45mm 안으로 깊은 Baffle - 베인 ·"
          " 통 · 렌즈 윗면 모두 External. (3.31) 구멍으로 가르지 않아도 (design_open_size 0) 베인 사이"
          " 덩어리의 광선이 가운데 통로를 지나 External (3.30 까지는 Internal)")
    import nx_bolt_tests as harness
    cases = (("시야 3 도 · 베인 20", 20,
              lambda z: min(cone_inner(z) - 3.0, 27.0 + (z - 97.0) * math.tan(math.radians(3.0)))),
             ("깊이 45mm · 베인 16", 16, lambda z: cone_inner(z) - 45.0))
    saved = list(STAR_VANES), STAR_VANE_INNER[0]
    for label, count, inner in cases:
        STAR_VANES[:] = [97.0 + 186.0 * number / (count + 1.0) for number in range(1, count + 1)]
        STAR_VANE_INNER[0] = inner
        try:
            harness_, components, model = star_tracker_model()
        finally:
            STAR_VANES[:], STAR_VANE_INNER[0] = saved
        for open_size in ((20.0, 0.0) if count == 20 else (20.0,)):
            sim, session, log = run_with_design(workdir, components, model, harness, {
                "create_radiation": False, "space_method": "auto",
                "design_open_size": open_size})
            outside = sum(members(sim, model, "[RAD]_External_" + side).get(tag, 0)
                          for side in ("Top", "Bottom") for tag in ("baffle_vane", "baffle_wall"))
            want = 2 * (count * 96 + 864)
            lens = members(sim, model, "[RAD]_External_Top").get("lens")
            if open_size:
                check(outside == want and lens == 144,
                      "%s: 베인 · 통 양면 %d 모두 External, 렌즈 윗면 External (실제 %d / 렌즈 %s)"
                      % (label, want, outside, lens))
            else:
                check(outside == want,
                      "%s: (3.31) 구멍으로 가르지 않아도 (design_open_size 0) 베인 사이 덩어리의 광선이"
                      " 가운데 통로를 지나므로 External - 3.30 까지는 Internal 로 빠짐 (External %d / %d)"
                      % (label, outside, want))


def test_walls_from_the_design(workdir):
    print("\n[44] (3.24) 공간의 벽은 3D 구조 모델: 상자 하우징 윗판이 설계에서는 두 판 사이 30mm 틈 (구멍)"
          " 이고 FE 모델은 메운 한 판 (이상화). 설계대로 그 구멍으로 바깥과 이어져 상자 안도 외부. 설계에"
          " 커넥터 바디가 그 구멍을 막으면 내부. space_walls both (3.23) 는 FEM 판이 메워 내부")
    import nx_bolt_tests as harness
    from NXOpen import Assemblies

    def build(connector):
        model = Model()
        mesh = dict((name, CAE.MeshCollector(name)) for name in ("Base", "Wall", "Top"))
        grid_face(model, "base", (0, 0, 2.5), (100, 0, 0), (0, 100, 0), 10, mesh["Base"])
        grid_face(model, "top", (0, 0, 62.5), (100, 0, 0), (0, 100, 0), 10, mesh["Top"])
        grid_face(model, "wall", (2.5, 0, 5), (0, 100, 0), (0, 0, 55), 10, mesh["Wall"])
        grid_face(model, "wall", (97.5, 0, 5), (0, 0, 55), (0, 100, 0), 10, mesh["Wall"])
        grid_face(model, "wall", (0, 2.5, 5), (0, 0, 55), (100, 0, 0), 10, mesh["Wall"])
        grid_face(model, "wall", (0, 97.5, 5), (100, 0, 0), (0, 0, 55), 10, mesh["Wall"])
        walls = [harness.solid("Wall", 5.0, 60.0, (0.0, 5.0), (0.0, 100.0)),
                 harness.solid("Wall", 5.0, 60.0, (95.0, 100.0), (0.0, 100.0)),
                 harness.solid("Wall", 5.0, 60.0, (5.0, 95.0), (0.0, 5.0)),
                 harness.solid("Wall", 5.0, 60.0, (5.0, 95.0), (95.0, 100.0))]
        tops = [harness.solid("Top", 60.0, 65.0, (0.0, 100.0), (0.0, 35.0)),
                harness.solid("Top", 60.0, 65.0, (0.0, 100.0), (65.0, 100.0))]
        design = [harness.plate("Base", 0.0, 5.0, x=(0.0, 100.0), y=(0.0, 100.0)),
                  Assemblies.Component("Wall", position=(NXOpen.Point3d(0, 0, 32.5),
                                                         NXOpen.Matrix3x3()),
                                       prototype=NXOpen.LoadedPart("Wall", walls)),
                  Assemblies.Component("Top", position=(NXOpen.Point3d(0, 0, 62.5),
                                                        NXOpen.Matrix3x3()),
                                       prototype=NXOpen.LoadedPart("Top", tops))]
        if connector:
            design.append(harness.plate("Connector", 58.0, 70.0, x=(5.0, 95.0), y=(35.0, 65.0)))
        return model, design

    found = {}
    for connector, walls in ((False, "design"), (False, "both"), (True, "design")):
        model, design = build(connector)
        sim, session, log = run_with_design(workdir, design, model, harness, {
            "create_radiation": False, "space_method": "auto", "space_walls": walls})
        found[(connector, walls)] = (dict((group.Name, members(sim, model, group.Name))
                                          for group in sim.CaeGroups
                                          if "Check" not in group.Name), log)
    groups, log = found[(False, "design")]
    # (3.31) 바닥 윗면 · 윗판 아랫면 모서리 요소 넷씩은 요소 안 네 점 중 셋이 벽 위 · 밑 - 맞닿음
    check(groups.get("[RAD]_External_Top") == {"base": 96, "top": 100, "wall": 400}
          and groups.get("[RAD]_External_Bottom") == {"base": 100, "top": 96, "wall": 400}
          and not any(name.startswith("[RAD]_Internal") for name in groups)
          and "공간의 벽: 3D 구조 모델" in log,
          "설계의 30mm 구멍 (FE 는 메움) - 상자 안도 외부 (실제 %s)" % groups)
    groups, log = found[(False, "both")]
    check(groups.get("[RAD]_Internal_Top") == {"base": 96, "wall": 400},
          "space_walls both (3.23) 는 FEM 판이 구멍을 메워 상자 안 내부 (실제 %s)" % groups)
    groups, log = found[(True, "design")]
    check(groups.get("[RAD]_Internal_Top") == {"base": 96, "wall": 400}
          and groups.get("[RAD]_Internal_Bottom") == {"top": 93},
          "설계에 커넥터가 구멍을 막으면 상자 안 내부 (실제 %s)" % groups)


def test_star_tracker_deep_vanes(workdir):
    print("\n[43] (3.23) [40] 에 실제 Baffle 처럼 깊은 베인 여덟 (통 벽에서 35mm 안으로 - 아래 구멍 지름 약"
          " 40mm). 베인이 우주를 가려 Baffle 아래쪽은 우주로 가는 비율이 1% 아래 - 3.22 까지는 아래 베인"
          " · 통 안쪽 · 렌즈 윗면이 Internal 공간이 됐다 (FEM 형상 3.19 는 FEM 틈으로 더 새 3.9% 로"
          " 외부). 설계 형상의 구멍은 진짜 구멍 - design_open_size (20mm) 이상 구멍으로 바깥과 이어진"
          " 덩어리는 외부")
    saved = list(STAR_VANES), STAR_VANE_INNER[0]
    STAR_VANES[:] = [97.0 + 186.0 * number / 9.0 for number in range(1, 9)]
    STAR_VANE_INNER[0] = lambda z: cone_inner(z) - 35.0
    try:
        harness, components, model = star_tracker_model()
    finally:
        STAR_VANES[:], STAR_VANE_INNER[0] = saved
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    external = dict((side, members(sim, model, "[RAD]_External_" + side))
                    for side in ("Top", "Bottom"))
    inside = dict((group.Name, members(sim, model, group.Name)) for group in sim.CaeGroups
                  if group.Name.startswith("[RAD]_Internal"))
    check(external["Top"].get("baffle_vane") == 768 and external["Bottom"].get("baffle_vane") == 768
          and external["Top"].get("baffle_wall") == 864
          and external["Bottom"].get("baffle_wall") == 864
          and external["Top"].get("lens") == 144,
          "베인 여덟 양면 · 통 안팎 · 렌즈 윗면 모두 External (실제 Top %s / Bottom %s)"
          % (external["Top"], external["Bottom"]))
    check(not any(tag.startswith("baffle") for counts in inside.values() for tag in counts)
          and inside.get("[RAD]_Internal_01_Bottom", {}).get("lens") == 144
          and inside.get("[RAD]_Internal_02_Top", {}).get("pcb1") == 256,
          "Internal 은 하우징 (01, 렌즈 아랫면 포함) 과 PCB 상자 (02) 뿐 (실제 %s)" % inside)
    check("20mm 이상 구멍으로 바깥과 이어져 바깥으로 둔 덩어리 1 곳" in log,
          "창에 진짜 구멍으로 바깥과 이어진 덩어리 (실제 %s)"
          % [line.strip() for line in log.splitlines() if "이상 구멍으로" in line])
    sim, session, log = run_with_design(workdir, components, model, harness, {
        "create_radiation": False, "space_method": "auto", "design_open_size": 0})
    stuck = sum(count.get("baffle_vane", 0) for name, count in (
        (group.Name, members(sim, model, group.Name)) for group in sim.CaeGroups)
        if name.startswith("[RAD]_Internal"))
    check(stuck == 0, "(3.31) design_open_size 0 이어도 베인 사이 덩어리의 광선이 가운데 통로 (바깥과"
          " 이어진 공기) 를 지나므로 External - 3.30 까지는 아래 베인이 Internal (실제 베인 %d 면)"
          % stuck)


def test_design_only_post(workdir):
    print("\n[42] (3.22) 판 A (FEM 중립면) 위에 설계에만 있는 둥근 기둥 (Ø20, 20mm - 받침 · 스페이서처럼"
          " FEM 에 없음), 그 위 31mm 에 판 C. 스캔은 기둥의 평면을 못 읽어 접촉면이 없고 설계 형상만"
          " 맞닿음을 본다. FEM 광선이 기둥 두께를 다 지나도록 아무것도 못 만나면 FEM 이 그 부품을"
          " 모르는 것 - 설계대로 맞닿음 (3.21 까지는 'FEM 상대가 멂' 으로 외부)")
    import nx_bolt_tests as harness
    from NXOpen import Assemblies, UF
    sectors, radius, (cx, cy), (z0, z1) = 24, 10.0, (50.0, 50.0), (5.0, 25.0)

    def ring(z):
        return [(cx + radius * math.cos(2 * math.pi * k / sectors),
                 cy + radius * math.sin(2 * math.pi * k / sectors), z) for k in range(sectors)]

    polygons = []
    for k in range(sectors):
        n, angle = (k + 1) % sectors, 2 * math.pi * (k + 0.5) / sectors
        polygons.append(([ring(z0)[k], ring(z0)[n], ring(z1)[n], ring(z1)[k]],
                         (math.cos(angle), math.sin(angle), 0.0)))
        polygons.append(([(cx, cy, z1), ring(z1)[k], ring(z1)[n]], (0.0, 0.0, 1.0)))
        polygons.append(([(cx, cy, z0), ring(z0)[k], ring(z0)[n]], (0.0, 0.0, -1.0)))
    side = harness.hole_face(cx, cy, z0, z1, radius=radius)
    body = NXOpen.Body("Post", edges=list(side.GetEdges()), faces=[side])
    UF.BOXES[body.Tag] = (cx - radius, cy - radius, z0, cx + radius, cy + radius, z1)
    UF.FACETS[body.Tag] = fan(polygons)
    UF.SOLIDS[body.Tag] = lambda p: z0 <= p[2] <= z1 and math.hypot(p[0] - cx, p[1] - cy) <= radius
    design = [harness.plate("PlateA", 0.0, 5.0, x=(0.0, 100.0), y=(0.0, 100.0)),
              Assemblies.Component("Post", position=(NXOpen.Point3d(cx, cy, z0),
                                                     NXOpen.Matrix3x3()),
                                   prototype=NXOpen.LoadedPart("Post", [body])),
              harness.plate("PlateC", 30.0, 32.0, x=(0.0, 100.0), y=(0.0, 100.0))]
    model = Model()
    grid_face(model, "plate_a", (0, 0, 2.5), (100, 0, 0), (0, 100, 0), 20,
              CAE.MeshCollector("PlateA"))
    grid_face(model, "plate_c", (0, 0, 31.0), (100, 0, 0), (0, 100, 0), 20,
              CAE.MeshCollector("PlateC"))
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    check(members(sim, model, "[RAD]_External_Top").get("plate_a") == 388
          and members(sim, model, "[RAD]_Check_Contact").get("plate_a") == 12
          and "설계 접촉면: 0 곳" in log and "설계에서 맞닿아 뺌 12" in log,
          "기둥 밑 A 윗면 12 는 맞닿음, 나머지 388 외부 (실제 %s / %s)"
          % (members(sim, model, "[RAD]_External_Top"), members(sim, model, "[RAD]_Check_Contact")))
    # (3.28) FEM 영역 + 100mm 밖 3D 부품은 공간에서 빼고 (결과 그대로), 이름은 'Post' 인데 기둥 재료와
    # 겹치지 않는 메시 (기둥 옆 공중) 는 [주의] 로 알린다
    far = harness.plate("FarPlate", 0.0, 5.0, x=(400.0, 500.0), y=(0.0, 100.0))
    model = Model()
    grid_face(model, "plate_a", (0, 0, 2.5), (100, 0, 0), (0, 100, 0), 20,
              CAE.MeshCollector("PlateA"))
    grid_face(model, "plate_c", (0, 0, 31.0), (100, 0, 0), (0, 100, 0), 20,
              CAE.MeshCollector("PlateC"))
    grid_face(model, "stray", (75, 75, 15.0), (20, 0, 0), (0, 20, 0), 4,
              CAE.MeshCollector("Post"))
    sim, session, log = run_with_design(workdir, design + [far], model, harness, {
        "create_radiation": False, "space_method": "auto"})
    check("FEM 영역 (+100mm) 밖 3D 부품 1 개는 공간에서 뺌" in log
          and members(sim, model, "[RAD]_Check_Contact").get("plate_a") == 12,
          "(3.28) FEM 영역 밖 3D 부품 (FarPlate) 은 공간에서 빼고 결과는 그대로 (실제 %s)"
          % [line for line in log.splitlines() if "FEM 영역" in line])
    check("[주의] 이름은 3D 부품에 맞지만" in log and "Post (표본 16 중 0)" in log
          and "FEM 에만 있는 메시처럼 봄" in log
          and "FEM 메시 1 개: Structure/Post" in log
          and any(line.strip().startswith("P ") and "요소가 든 재료 공기" in line
                  for line in log.splitlines()),
          "(3.28 · 3.30) 이름은 3D 부품 Post 에 맞지만 요소가 그 재료와 겹치지 않는 메시를 알리고"
          " FEM 에만 있는 메시처럼 (FEM 요소를 공간의 벽으로) 봄 (실제 %s)"
          % [line for line in log.splitlines() if "[주의]" in line or "공간의 벽" in line])
    keys = load_journal().part_key
    check(keys("STS Top Cover [1.1]") == keys("STS_Top_Cover_fem1") == "sts_top_cover"
          and keys("STS  Base__Plate") == "sts_base_plate",
          "(3.28) 부품 이름의 공백과 _ 는 같은 구분자")


def prism_triangles(outer, inner, z0, z1, center=(0.0, 0.0), sectors=24):
    """원기둥 (inner 0) 또는 링의 닫힌 삼각형 [(a, b, c)] - 바깥 법선 쪽에서 반시계."""
    def at(radius, k, z):
        angle = 2 * math.pi * k / sectors
        return (center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle), z)
    tris = []
    for k in range(sectors):
        n = k + 1
        tris += [(at(outer, k, z0), at(outer, n, z0), at(outer, n, z1)),
                 (at(outer, k, z0), at(outer, n, z1), at(outer, k, z1))]
        if inner > 0:
            tris += [(at(inner, k, z0), at(inner, n, z1), at(inner, n, z0)),
                     (at(inner, k, z0), at(inner, k, z1), at(inner, n, z1)),
                     (at(inner, k, z1), at(outer, n, z1), at(inner, n, z1)),
                     (at(inner, k, z1), at(outer, k, z1), at(outer, n, z1)),
                     (at(inner, k, z0), at(inner, n, z0), at(outer, n, z0)),
                     (at(inner, k, z0), at(outer, n, z0), at(outer, k, z0))]
        else:
            middle = (center[0], center[1])
            tris += [((middle[0], middle[1], z1), at(outer, k, z1), at(outer, n, z1)),
                     ((middle[0], middle[1], z0), at(outer, n, z0), at(outer, k, z0))]
    return tris


def test_envelope_needs_parts_inside(workdir):
    print("\n[47] (3.30) 포락 바디 (다른 부품 여럿을 감싼 속이 찬 바디 - keep-out) 는 그 부품들이 정말"
          " 재료 속이어야: 렌즈 (Ø40 원판, 8t) 와 같은 축의 리테이너 링 둘 (렌즈 둘레 Ø40~52, 상자"
          " 가운데가 렌즈 상자 안) 로는 렌즈를 빼지 않는다 (3.29 까지 렌즈를 공간 벽에서 뺌).")
    journal = load_journal()

    class Scan(object):
        LAST_RUN = {"items": [{"category": "structure", "bodies": [1]}]}

        def __init__(self, parts):
            self.parts = parts

        def design_triangles(self, items, config):
            raw = []
            for number, (name, tris) in enumerate(self.parts):
                raw += [(a, b, c, number) for a, b, c in tris]
            return {"triangles": raw, "parts": [name for name, _ in self.parts], "stats": {}}

    def envelopes(parts):
        journal.SCAN_MODULE["module"] = Scan(parts)
        shape, why = journal.design_shape({"design_space_parts": "all"}, None)
        return shape["envelopes"] if shape else why

    lens = ("STS_Lens6", prism_triangles(20.0, 0.0, 0.0, 8.0))
    rings = [("Retainer_A", prism_triangles(26.0, 20.0, 0.0, 4.0)),
             ("Retainer_B", prism_triangles(26.0, 20.0, 4.0, 8.0))]
    check(envelopes([lens] + rings) == [],
          "같은 축 링 둘이 렌즈 상자 안에 가운데가 있어도 렌즈는 포락이 아님 (실제 %s)"
          % envelopes([lens] + rings))
    keep_out = ("Keep_Out", prism_triangles(60.0, 0.0, -20.0, 40.0))
    inner = [("Unit_A", prism_triangles(15.0, 0.0, -15.0, 15.0, center=(-20.0, 0.0))),
             ("Unit_B", prism_triangles(15.0, 0.0, 5.0, 35.0, center=(25.0, 0.0)))]
    check(envelopes([keep_out] + inner) == ["Keep_Out"],
          "부품 둘을 정말 감싼 속이 찬 바디는 그대로 포락으로 뺌 (실제 %s)"
          % envelopes([keep_out] + inner))


def test_contact_over_a_design_hole(workdir):
    print("\n[48] (3.31) 판 A (0~5) 위에 판 B (5~10) 가 맞닿고 FEM 도 맞닿음 (0.5mm). 3D 의 B 에는 2mm"
          " 슬롯 (볼트 · 핀 구멍처럼 - FEM 은 메움) 이 A · B 요소 한 줄씩의 가운데를 지난다. 가운데만"
          " 슬롯 위라 3D 에서 떨어져 보여도 요소 안 네 점은 맞닿음 - 그대로 뺀다 (3.30 까지는 그 줄"
          " 20 요소를 되돌려 External)")
    import nx_bolt_tests as harness
    from NXOpen import Assemblies
    model = Model()
    grid_face(model, "plate_a", (0, 0, 5.0), (100, 0, 0), (0, 100, 0), 10,
              CAE.MeshCollector("PlateA"))
    grid_face(model, "plate_b", (0, 0, 5.5), (0, 100, 0), (100, 0, 0), 10,
              CAE.MeshCollector("PlateB"))
    halves = [harness.solid("PlateB", 5.0, 10.0, (0.0, 54.0), (0.0, 100.0)),
              harness.solid("PlateB", 5.0, 10.0, (56.0, 100.0), (0.0, 100.0))]
    design = [harness.plate("PlateA", 0.0, 5.0, x=(0.0, 100.0), y=(0.0, 100.0)),
              Assemblies.Component("PlateB", position=(NXOpen.Point3d(0, 0, 7.5),
                                                       NXOpen.Matrix3x3()),
                                   prototype=NXOpen.LoadedPart("PlateB", halves))]
    sim, session, log = run_with_design(workdir, design, model, harness, {
        "create_radiation": False, "space_method": "auto"})
    external = members(sim, model, "[RAD]_External_Top")
    contact = members(sim, model, "[RAD]_Check_Contact")
    check(not external and contact == {"plate_a": 100, "plate_b": 100}
          and "요소 대부분은 맞닿은 면 20 개는 그대로 뺌" in log,
          "A 윗면 · B 아랫면 100 씩 모두 맞닿음 - 슬롯 위 가운데 줄 10 씩도 (3.30: 20 면을 External 로)"
          " (실제 External %s / 맞닿음 %s / %s)"
          % (external, contact, [line.strip()[:90] for line in log.splitlines()
                                 if "그대로 뺌" in line or "떨어진 면" in line]))


def test_design_launch_and_fill(workdir):
    print("\n[39] (3.20) 요소 면에서 설계 공기 찾기 · 바디 속 메우기: 판 A (z 0~5) 위에 판 B (z 5~10)"
          " 가 맞닿고 그 위는 공기. A 의 중립면 (z 2.5) 위쪽은 B 에 바로 들어 맞닿음, 아래쪽은 2.5mm"
          " 지나 공기 - (3.21) 둘을 지나 그린 볼트 속에서도. 닫힌 바디 속은 칸에서 메우고 열린 (시트)"
          " 삼각형은 메우지 않음")
    journal = load_journal()

    def box(low, high, owner):
        """바깥을 보는 삼각형 12 개 (꼭짓점, 변, 변, 부품)."""
        made = []
        for axis in range(3):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for sign in (1, -1):
                corners = []
                for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    point = [0.0, 0.0, 0.0]
                    point[axis] = high[axis] if sign > 0 else low[axis]
                    point[u] = high[u] if a else low[u]
                    point[v] = high[v] if b else low[v]
                    corners.append(tuple(point))
                if sign < 0:
                    corners = corners[::-1]
                for first, second, third in ((0, 1, 2), (0, 2, 3)):
                    made.append(journal.triangle(corners[first], corners[second],
                                                 corners[third], owner))
        return made

    triangles = box((0, 0, 0), (40, 40, 5), 0) + box((0, 0, 5), (40, 40, 10), 1)
    grid = journal.Grid.for_triangles(triangles, 0)
    normals = [journal.unit(journal.cross(tri[1], tri[2])) for tri in triangles]
    up = journal.design_launch(grid, triangles, normals, (13.0, 17.0, 2.5), (0.0, 0.0, 1.0),
                               1.0, 30.0, 0.3)
    down = journal.design_launch(grid, triangles, normals, (13.0, 17.0, 2.5), (0.0, 0.0, -1.0),
                                 1.0, 30.0, 0.3)
    top = journal.design_launch(grid, triangles, normals, (13.0, 17.0, 7.5), (0.0, 0.0, 1.0),
                                1.0, 30.0, 0.3)
    check(up[0] == "touch" and abs(up[1] - 2.5) < 1e-6 and up[2] == 1,
          "중립면 위쪽: 2.5mm 에서 B 에 바로 듦 = 맞닿음 (실제 %s)" % (up,))
    check(down[0] == "air" and abs(down[1] - 3.5) < 1e-6 and down[3] == [0],
          "중립면 아래쪽: A 두께 반 (2.5mm) 을 지나 1mm 앞 공기 (실제 %s)" % (down,))
    check(top[0] == "air" and abs(top[1] - 3.5) < 1e-6 and top[3] == [1],
          "B 중립면 위쪽: 공기 (실제 %s)" % (top,))
    # 안쪽 면 메시: 쉘이 A 아랫면 (z 0) 바로 위 공기 쪽... 이 아니라 A 겉면에 붙어 A 를 향한 면
    inner = journal.design_launch(grid, triangles, normals, (13.0, 17.0, -0.05),
                                  (0.0, 0.0, 1.0), 1.0, 30.0, 0.3)
    check(inner[0] == "touch" and inner[2] == 1,
          "A 겉면 위에서 A 를 향한 면은 A 를 지나 - A 위에 B 가 맞닿아 맞닿음 (실제 %s)" % (inner,))
    single = box((0, 0, 0), (40, 40, 5), 0)
    single_grid = journal.Grid.for_triangles(single, 0)
    single_normals = [journal.unit(journal.cross(tri[1], tri[2])) for tri in single]
    through = journal.design_launch(single_grid, single, single_normals, (13.0, 17.0, -0.05),
                                    (0.0, 0.0, 1.0), 1.0, 30.0, 0.3)
    check(through[0] == "air" and abs(through[1] - 6.05) < 1e-6 and through[3] == [0],
          "안쪽 면 메시의 바깥 쪽: 제 판 (5mm) 을 지나 너머 공기 (실제 %s)" % (through,))
    deep = journal.design_launch(single_grid, single, single_normals, (13.0, 17.0, 1.0),
                                 (0.0, 0.0, 1.0), 1.0, 2.0, 0.3)
    check(deep[0] is None, "찾을 거리 (2mm) 안에 공기가 없으면 None - 재료 속 (실제 %s)" % (deep,))
    # (3.21) 구멍 없이 A · B 를 지나 그린 볼트 C (z -2 ~ 12): C 속에서도 A 를 나오자마자 B 에 들면
    # 맞닿음 - C 를 따라 B 를 지나 그 위 공기까지 가지 않음. 아래쪽은 C 끝 (z -2) 너머 공기
    bolted = triangles + box((10, 14, -2), (16, 20, 12), 2)
    bolted_grid = journal.Grid.for_triangles(bolted, 0)
    bolted_normals = [journal.unit(journal.cross(tri[1], tri[2])) for tri in bolted]
    shank = journal.design_launch(bolted_grid, bolted, bolted_normals, (13.0, 17.0, 2.5),
                                  (0.0, 0.0, 1.0), 1.0, 30.0, 0.3)
    check(shank[0] == "touch" and abs(shank[1] - 2.5) < 1e-6 and shank[2] == 1,
          "(3.21) 볼트 몸통 속에서도 A 위쪽은 2.5mm 에서 B 에 듦 = 맞닿음 (실제 %s)" % (shank,))
    head = journal.design_launch(bolted_grid, bolted, bolted_normals, (13.0, 17.0, 7.5),
                                 (0.0, 0.0, 1.0), 1.0, 30.0, 0.3)
    check(head[0] == "air" and abs(head[1] - 5.5) < 1e-6,
          "(3.21) B 위쪽은 볼트 끝 (z 12) 너머 공기 - 새 부품에 들지 않으면 그대로 (실제 %s)"
          % (head,))

    sheet = [journal.triangle((0, 0, 30), (40, 0, 30), (40, 40, 30), 2)]
    voxels = journal.Voxels(triangles + sheet, 2.0, pad=2,
                            fill=journal.solid_filler(triangles + sheet))
    inside = voxels.index_of(voxels.cell_of((20.0, 20.0, 5.0)))
    check(voxels.filled > 0 and voxels.blocked[inside],
          "닫힌 바디 (A · B) 속 칸을 메움 (실제 %d 칸)" % voxels.filled)
    above = voxels.index_of(voxels.cell_of((20.0, 20.0, 20.0)))
    check(not voxels.blocked[above], "열린 시트 삼각형 밑 (B 와 시트 사이) 은 메우지 않음")
    # (3.22) 닫혔는지는 바디마다: 한 부품의 맞붙은 두 바디 (맞붙은 모서리에 삼각형 넷) 도 닫힌
    # 것으로 메우고, 같은 부품에 시트가 섞여도 솔리드는 메운다. 시트는 열린 모서리가 많다
    stacked = box((0, 0, 0), (20, 20, 10), 5) + box((0, 0, 10), (20, 20, 20), 5)
    flap = [journal.triangle((30, 0, 0), (40, 0, 0), (40, 10, 0), 5)]
    pieces = journal.design_pieces(stacked + flap)
    shapes = sorted((len(members), closed, round(share, 2)) for _, members, closed, share in pieces)
    check(shapes == [(1, False, 1.0), (24, True, 0.0)],
          "(3.22) 맞붙은 두 바디는 닫힌 덩어리 하나 (삼각형 24), 시트 삼각형은 열린 것 (실제 %s)"
          % shapes)
    voxels = journal.Voxels(stacked + flap, 2.0, pad=2,
                            fill=journal.solid_filler(stacked + flap, pieces))
    middle = voxels.index_of(voxels.cell_of((10.3, 10.3, 5.3)))
    check(voxels.filled > 0 and voxels.blocked[middle],
          "(3.22) 맞붙은 두 바디 · 시트가 한 부품이어도 솔리드 속을 메움 (3.21 까지는 부품 통째로"
          " 안 메움, 실제 %d 칸)" % voxels.filled)
    # (3.26) 설계 접촉면으로 뺀 면을 3D 모델로 다시 본다: 맞닿음 · 1mm 안 틈은 그대로, 2mm 떨어지면
    # 되돌림 (스캔 접촉면 윤곽 · 이름으로만 빼던 것 - 같은 FEM 안 다른 부품)
    for lift, want in ((0.0, False), (0.5, False), (2.0, True)):
        pair = box((0, 0, 0), (40, 40, 5), 0) + box((0, 0, 5 + lift), (40, 40, 10 + lift), 1)
        pair_grid = journal.Grid.for_triangles(pair, 0)
        pair_normals = [journal.unit(journal.cross(tri[1], tri[2])) for tri in pair]
        apart, gap = journal.apart_in_design(pair_grid, pair, pair_normals, (13.0, 17.0, 5.0 + lift),
                                             (0.0, 0.0, -1.0), 1.0, 30.0, 0.3, 1.0)
        check(apart == want and (gap is None or abs(gap - lift) < 1e-6 or not want),
              "(3.26) 3D 모델에서 판 B 밑면이 판 A 와 %.1fmm 떨어짐 -> %s (실제 %s, 공기 %s)"
              % (lift, "되돌림" if want else "설계 접촉 그대로", apart, gap))
    check(journal.part_leaves([(0.0, 5, False), (10.0, 5, True), (10.0, 5, False),
                               (20.0, 5, True), (25.0, 6, False)], 5, 0.0) == 20.0,
          "(3.22) 맞닿은 부품을 나오는 거리 - 같은 자리에서 다시 든 맞붙은 바디는 이어서 (20mm)")


def main():
    tests = [test_four_groups_by_side, test_groups_hold_only_2d_elements,
             test_one_ray_and_dry_run,
             test_existing_group_is_left_alone,
             test_view_to_space_decides,
             test_oblique_view_through_louvers,
             test_channel_inside_is_external,
             test_narrow_channel_seen_at_a_grazing_angle,
             test_explain_says_why_a_side_is_left_out,
             test_gap_between_unit_and_structure,
             test_small_window_seen_from_far,
             test_baffle_inside_is_external,
             test_bracket_over_a_panel_and_unit_over_the_floor,
             test_coated_stack_with_a_spacer,
             test_thin_plate_on_a_coated_board,
             test_design_contacts_are_left_out,
             test_design_facing_rules,
             test_design_facing_on_a_cylinder,
             test_internal_spaces_get_their_own_enclosures,
             test_small_holes_do_not_open_a_space,
             test_inner_space_opened_by_a_duct_is_located_and_closed,
             test_housing_behind_a_lens_bore_is_internal,
             test_declared_spaces_by_wall_parts,
             test_spaces_are_air_enclosed_by_structure,
             test_air_pieces_that_see_each_other_are_one_space,
             test_air_pieces_are_not_merged_through_vents_or_into_part_cavities,
             test_same_parts_with_hairline_gaps_stay_their_own_space,
             test_contact_report_by_mesh,
             test_faces_slightly_apart_in_design,
             test_radiation_window_shows_only_the_summary,
             test_housing_top_beside_an_isolator_under_a_baffle,
             test_round_isolator_under_a_baffle,
             test_housing_top_around_an_oring_under_a_baffle,
             test_design_contact_needs_the_partner_in_front,
             test_contact_gaps_do_not_leak,
             test_gap_between_parallel_plates_is_measured,
             test_spaces_from_the_design_shape,
             test_design_launch_and_fill,
             test_star_tracker,
             test_star_tracker_fine,
             test_design_only_post,
             test_envelope_needs_parts_inside,
             test_contact_over_a_design_hole,
             test_space_join_by_elements,
             test_opening_area_joins_large_spaces,
             test_spaces_joined_through_a_small_space,
             test_opening_closed_only_by_an_unmeshed_part,
             test_fem_names_with_a_version_and_no_extension,
             test_mesh_lying_off_its_part,
             test_plate_lying_in_its_partner,
             test_stepped_baffle,
             test_explain_elements_as_nx_shows_them,
             test_overlap_and_one_mesh_for_two_parts,
             test_bolt_in_a_partner_hole_is_contact,
             test_faces_under_fasteners_stay_in_the_group,
             test_bodies_inside_a_sub_assembly_are_placed,
             test_triangles_facing_inward_are_turned,
             test_contact_pairs,
             test_islands_inside_a_contact_face,
             test_cover_inside_a_meshed_assembly,
             test_star_tracker_deep_vanes,
             test_walls_from_the_design,
             test_vanes_external_at_any_depth,
             test_star_tracker_sketch,
             test_group_outcome_is_checked,
             test_enclosure_radiation_objects,
             test_speed_on_a_larger_model]
    for test in tests:
        workdir = tempfile.mkdtemp(prefix="radiation_")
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
