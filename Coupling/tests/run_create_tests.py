# -*- coding: utf-8 -*-
"""생성 저널의 오프라인 테스트.  실행: python3 Coupling/tests/run_create_tests.py"""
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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.path.dirname(ROOT)
sys.path.insert(0, os.path.join(HERE, "fake_nx"))

import NXOpen                  # noqa: E402
import NXOpen.CAE as CAE        # noqa: E402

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
    path = os.path.join(REPO, "journal", "nx_create_couplings.py")
    spec = importlib.util.spec_from_file_location(
        "create_%d" % len(sys.modules), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def element_at(label, x, y, z, mesh, half=0.0, element_type="CQUAD4"):
    """(x, y, z) 가 중심인 쉘 요소. half 를 주면 한 변이 2*half 인 사각형."""
    nodes = [CAE.FENode(x + dx * half, y + dy * half, z)
             for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return CAE.Element(label, nodes, mesh, element_type=element_type)


def solid_at(label, x, y, z, mesh, half=1.0, element_type="CTETRA"):
    """(x, y, z) 근처의 솔리드 요소 (절점이 한 평면에 있지 않음)."""
    nodes = [CAE.FENode(x - half, y - half, z - half),
             CAE.FENode(x + half, y - half, z - half),
             CAE.FENode(x, y + half, z - half),
             CAE.FENode(x, y, z + half)]
    return CAE.Element(label, nodes, mesh, element_type=element_type)


class SimPart(NXOpen.TaggedObject):
    def __init__(self, path, occurrence, groups, simulation=None, units=None):
        NXOpen.TaggedObject.__init__(self, "sim")
        self.FullPath = path
        self._occurrence = occurrence
        self.CaeGroups = groups
        if simulation is not None:
            self.Simulation = simulation
        self.UnitCollection = NXOpen.UnitCollection(
            units or ["ThermalConductance_Metric2"])
        self.Expressions = NXOpen.ExpressionCollection()
        self.FieldManager = NXOpen.Fields.FieldManager()

    def FindObject(self, journal_name):
        occurrences = (self._occurrence if isinstance(self._occurrence, list)
                       else [self._occurrence])
        for index, occurrence in enumerate(occurrences, start=1):
            if journal_name == "FEModelOccurrence[%d]" % index:
                return occurrence
        raise RuntimeError("no such object: %s" % journal_name)


class _Owner(object):
    def __init__(self, path):
        self.FullPath = path


class _Model(object):
    def __init__(self, path):
        self.OwningPart = _Owner(path)


def fem_occurrence(path, elements):
    """FEM 파일(path) 의 occurrence: Prototype -> OwningPart -> FullPath."""
    occurrence = CAE.FEModelOccurrence(elements)
    occurrence.Prototype = _Model(path)
    return occurrence


def run_with(workdir, occurrences, joints, config=None):
    """occurrence 여럿과 조인트 CSV 로 실행한다."""
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    with io.open(os.path.join(workdir, "nx_bolt_scan_joints.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(joints)
    settings = {"dry_run": False, "run_scan": False,
                "joints_path": os.path.join(workdir, "nx_bolt_scan_joints.csv")}
    settings.update(config or {})
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(settings, ensure_ascii=False))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    return sim, "\n".join(session.ListingWindow.lines)


JOINTS = (
    "status,pair,primary,secondary,class,size,bolt_count,per_bolt,value,"
    "note,max_gap_mm,coordinates\n"
    '생성대상,TC001,Bracket_A,Panel_Top,M3x2,M3,2,0.26,0.52,,0.00,'
    '"0.00,0.00,0.00 | 20.00,0.00,0.00"\n'
)


def build(workdir, config=None, joints=JOINTS, with_simulation=True):
    mesh_a = CAE.MeshCollector("Bracket_A")
    mesh_b = CAE.MeshCollector("Panel_Top")
    elements = []
    label = 0
    for mesh, offset in ((mesh_a, 0.0), (mesh_b, 1.0)):
        for x in (0.0, 20.0, 200.0):       # 200 은 볼트에서 먼 요소
            label += 1
            elements.append(element_at(label, x, 0.0, offset, mesh))
    occurrence = CAE.FEModelOccurrence(elements)

    simulation = None
    if with_simulation:
        simulation = CAE.SimSimulation([CAE.SimSolution("SST_Orbit")])

    sim = SimPart(os.path.join(workdir, "model.sim"), occurrence,
                  CAE.CaeGroups(), simulation)

    with io.open(os.path.join(workdir, "nx_bolt_scan_joints.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(joints)
    settings = {"dry_run": True, "radius": 5.0, "run_scan": False,
                "joints_path": os.path.join(workdir, "nx_bolt_scan_joints.csv")}
    settings.update(config or {})
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(settings, ensure_ascii=False))

    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    return session, sim


def run(workdir, **kwargs):
    session, sim = build(workdir, **kwargs)
    load_journal().main()
    return session, sim, "\n".join(session.ListingWindow.lines)


# --------------------------------------------------------------------- 테스트
def test_dry_run_creates_nothing(workdir):
    print("\n[1] dry run 은 계획만 출력하고 만들지 않음")
    session, sim, log = run(workdir)

    check("DRY RUN" in log, "DRY RUN 이라고 알림")
    check("[TC001]_Bracket " in log, "Primary 그룹 이름을 규칙대로 (짧은 이름)")
    check("[TC001s]_Panel " in log, "Secondary 그룹 이름에 s 를 붙임")
    check("[TC001]_Bracket_Panel_0.52WK" in log, "커플링 이름을 규칙대로")
    check(len(sim.CaeGroups) == 0, "그룹을 만들지 않음")
    check(len(sim.Simulation.committed) == 0, "커플링을 만들지 않음")
    check(session.undo_marks == [], "undo mark 도 남기지 않음")


def test_creates_groups_and_coupling(workdir):
    print("\n[2] dry_run 을 끄면 그룹과 커플링을 만듦")
    session, sim, log = run(workdir, config={"dry_run": False})

    check(len(sim.CaeGroups) == 2, "그룹 2개 (실제 %d)" % len(sim.CaeGroups))
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Bracket", "[TC001s]_Panel"],
          "이름 규칙대로 만들어짐 (실제 %s)" % names)
    check(len(sim.Simulation.committed) == 1, "커플링 1개")
    if sim.Simulation.committed:
        coupling = sim.Simulation.committed[0]
        check(coupling.Name == "[TC001]_Bracket_Panel_0.52WK",
              "커플링 이름이 규칙대로")
        check(coupling.type_id == 35, "BC type id 35 로 만듦")
        check(coupling.group_sets[0][1].Name == "[TC001]_Bracket",
              "Primary 에 그룹이 들어감")
        check(coupling.group_sets[1][1].Name == "[TC001s]_Panel",
              "Secondary 에 그룹이 들어감")
        check(coupling.property_values["Total Conductance"][1] == "0.52",
              "전도도 0.52 가 들어감")
        check("Total Resistance" in coupling.cleared_properties,
              "쓰지 않는 방식은 값 없음으로 비움")
        check("Total Conductance" not in coupling.cleared_properties,
              "쓰는 방식은 비우지 않음")
    check("Create Thermal Couplings" in session.undo_marks,
          "undo mark 를 남겨 한 번에 되돌릴 수 있음")


def test_only_nearby_elements_selected(workdir):
    print("\n[3] 볼트 좌표 근처 요소만 그룹에 들어감")
    session, sim, log = run(workdir, config={"dry_run": False, "radius": 5.0})

    check(len(sim.CaeGroups) == 2, "그룹 2개")
    if len(sim.CaeGroups) == 2:
        labels = sorted(e.Label for e in sim.CaeGroups[0].GetEntities())
        # Bracket_A 의 요소는 라벨 1,2,3 이고 x = 0, 20, 200
        check(labels == [1, 2], "x=0,20 만 들어가고 x=200 은 빠짐 (실제 %s)" % labels)
    check("요소 2 개" in log, "고른 개수를 보고함")
    check("요소를 고른 방법 (쪽마다): 메시 이름 2" in log, "메시 이름으로 고른 것을 셈")
    check("요소 중에 FEM 이 없는 이름 2 개 (거리로 고름): Bracket_A, Panel_Top" in log,
          "FEM 을 못 찾은 이름을 알림")


def test_group_name_narrows_by_mesh(workdir):
    print("\n[4] 메시 이름으로 부품을 좁힘")
    session, sim, log = run(workdir, config={"dry_run": False})
    if len(sim.CaeGroups) == 2:
        owners = set(e.Mesh.Name for e in sim.CaeGroups[0].GetEntities())
        check(owners == {"Bracket_A"}, "Primary 그룹은 Bracket_A 요소만")
        owners = set(e.Mesh.Name for e in sim.CaeGroups[1].GetEntities())
        check(owners == {"Panel_Top"}, "Secondary 그룹은 Panel_Top 요소만")
    check("이름으로 못 좁혀" not in log, "이름으로 좁히는 데 성공함")


def test_description_and_folder(workdir):
    print("\n[5] 설명과 폴더 지정")
    session, sim, log = run(workdir, config={
        "dry_run": False,
        "description": "{size} x {count} bolts",
        "destination_folder": "Thermal Couplings"})

    check(len(sim.Simulation.committed) == 1, "커플링이 만들어짐")
    if sim.Simulation.committed:
        coupling = sim.Simulation.committed[0]
        check(coupling.text_values.get("description") == ["M3 x 2 bolts"],
              "설명이 문자열 배열로 들어감")
        folder = coupling.destination_folder
        check(folder is not None and folder.Name == "Thermal Couplings",
              "(3.17) 없는 폴더 이름이면 그 폴더를 만들어 넣음")
    check('Thermal Coupling 폴더: "Thermal Couplings" - 새로 만듦' in log,
          "폴더를 만들었다고 알려줌")
    check("설명 설정: SetTextPropertyValue" in log, "설명 경로를 보고함")


def test_reports_when_no_joints(workdir):
    print("\n[6] 조인트 목록이 없으면 안내하고 끝냄")
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"run_scan": False}))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    sim = SimPart(os.path.join(workdir, "model.sim"),
                  CAE.FEModelOccurrence([]), CAE.CaeGroups())
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)

    check("nx_bolt_scan_joints.csv 를 찾지 못했습니다" in log, "없다고 알려줌")
    check("nx_boltscan.py 를 먼저 실행" in log, "무엇을 하면 되는지 알려줌")
    check("찾아본 폴더:" in log and workdir in log, "어느 폴더를 찾아봤는지 보여줌")


def joints_somewhere(workdir, folder, rows="", when=None):
    """조인트 CSV 를 folder 에 쓴다 (when 이 있으면 그 시각으로)."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "nx_bolt_scan_joints.csv")
    with io.open(path, "w", encoding="utf-8-sig") as fh:
        fh.write("status,pair,primary,secondary,size,value,coordinates\n" + rows)
    if when is not None:
        os.utime(path, (when, when))
    return path


def run_without_path(workdir, parts):
    """joints_path 없이 실행한다 - 저널이 스스로 찾아야 한다."""
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": True, "run_scan": False}))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection(parts, work_is_prt=False)
    load_journal().main()
    return "\n".join(session.ListingWindow.lines)


def test_joints_found_next_to_the_design_part(workdir):
    print("\n[14] 스캔이 설계 .prt 폴더에 썼으면 거기서 찾는다")
    sim = SimPart(os.path.join(workdir, "model.sim"),
                  CAE.FEModelOccurrence([]), CAE.CaeGroups())
    design_dir = os.path.join(workdir, "design")
    csv_path = joints_somewhere(workdir, design_dir,
                                '생성대상,TC001,A,B,M3,0.26,"0,0,0"\n')
    design = NXOpen.TaggedObject("design")
    design.FullPath = os.path.join(design_dir, "TOP.prt")
    log = run_without_path(workdir, [sim, design])
    check("조인트 : %s (1 행" % csv_path in log, "열린 설계 .prt 폴더에서 찾음")


def test_newest_joints_file_wins(workdir):
    print("\n[15] 여러 곳에 있으면 가장 최근 것을 쓰고 알린다")
    sim = SimPart(os.path.join(workdir, "model.sim"),
                  CAE.FEModelOccurrence([]), CAE.CaeGroups())
    old = joints_somewhere(workdir, workdir, '생성대상,TC001,A,B,M3,0.26,"0,0,0"\n',
                           when=1000000000)
    design_dir = os.path.join(workdir, "design")
    new = joints_somewhere(workdir, design_dir,
                           '생성대상,TC001,A,B,M3,0.26,"0,0,0"\n'
                           '생성대상,TC002,C,D,M3,0.26,"0,0,0"\n')
    design = NXOpen.TaggedObject("design")
    design.FullPath = os.path.join(design_dir, "TOP.prt")
    log = run_without_path(workdir, [sim, design])
    check("조인트 : %s (2 행" % new in log, "최근 것(2 행)을 씀")
    check("2 곳에 있어 가장 최근 것을 씁니다" in log and old in log,
          "다른 곳의 오래된 것도 알려줌")


def test_skips_rows_by_status(workdir):
    print("\n[7] status 가 '확인필요' 인 행은 건너뜀")
    joints = JOINTS + (
        '확인필요,TC002,Bracket_A,Connector_Cover,M2x1,M2,1,0.21,0.21,,0.00,'
        '"0.00,0.00,0.00"\n')
    session, sim, log = run(workdir, config={"dry_run": False}, joints=joints)

    check("status 로 1 행을 제외했습니다" in log, "제외했다고 알려줌")
    check(len(sim.Simulation.committed) == 1, "생성대상 1건만 만듦")
    check("TC002" not in log.split("계획")[-1].split("요약")[0],
          "확인필요 행은 만들지 않음")


def test_low_confidence_rows_are_held_back(workdir):
    print("\n[8] 신뢰도가 '낮음' 인 행은 만들지 않고 알려줌")
    joints = (
        "status,confidence,why,pair,primary,secondary,class,size,bolt_count,"
        "per_bolt,value,note,max_gap_mm,coordinates,center\n"
        '미확인,높음,,TC001,Bracket_A,Panel_Top,M3x2,M3,2,0.26,0.52,,0.00,'
        '"0.00,0.00,0.00 | 20.00,0.00,0.00",'
        '"중심 일치: 볼트 축 - Bracket_A Ø3.4 관통 - Panel_Top Ø2.5 탭 (최대 0.00mm, 볼트 2 개)"\n'
        '미확인,낮음,볼트 규격을 못 읽어 값을 정할 수 없음,TC002,Bracket_A,'
        'Panel_Top,?x1,?,1,,,,0.00,"20.00,0.00,0.00",\n')
    session, sim, log = run(workdir, config={"dry_run": False}, joints=joints)

    check("신뢰도로 1 행을 뺐습니다" in log, "뺐다고 알려줌")
    check("    중심 일치: 볼트 축 - Bracket_A Ø3.4 관통 - Panel_Top Ø2.5 탭 (최대 0.00mm, 볼트 2 개)"
          in log,
          "(3.14) 조인트 아래에 볼트 · 구멍 세 중심 (스캔의 center 열)")
    check("사람이 봐 주셔야 합니다" in log, "사람이 볼 일이라고 말해 줌")
    check("볼트 규격을 못 읽어" in log, "왜 뺐는지 이유를 보여줌")
    check(len(sim.Simulation.committed) == 1, "믿을 수 있는 1건만 만듦")
    check(re.search(r"\[TC001\] .*W/K, 반경 [\d.]+mm\)  신뢰도 높음", log)
          and "볼트 조인트 신뢰도: 높음 1 / 신뢰도로 뺀 것 TC002 낮음" in log,
          "(3.14) 조인트 줄마다 신뢰도, 요약에 등급별 수와 뺀 것 (실제 %s)"
          % [line for line in log.splitlines() if "신뢰도" in line][:4])


def test_low_confidence_can_be_included(workdir):
    print("\n[9] 원하면 '낮음' 도 만들 수 있다")
    joints = (
        "status,confidence,why,pair,primary,secondary,class,size,bolt_count,"
        "per_bolt,value,note,max_gap_mm,coordinates\n"
        '미확인,낮음,규격 못 읽음,TC001,Bracket_A,Panel_Top,M3x1,M3,1,0.26,0.26,'
        ',0.00,"0.00,0.00,0.00"\n')
    session, sim, log = run(
        workdir, config={"dry_run": False,
                         "only_confidence": ["높음", "보통", "낮음"]},
        joints=joints)
    check("신뢰도로" not in log, "빼지 않음")
    check(len(sim.Simulation.committed) == 1, "낮음도 만들어짐")


def test_broken_config_stops_instead_of_dry_running(workdir):
    print("\n[10] 설정이 깨졌으면 기본값(dry run)으로 돌지 않고 멈춘다")
    session, sim = build(workdir, config={"dry_run": False})
    # 메모장으로 dry_run 을 고치다 쉼표를 빠뜨렸다
    path = os.path.join(workdir, "create_couplings.json")
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(u'{\n  "dry_run": false\n  "radius": 5.0\n}')
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    check("[멈춤] 설정 파일을 읽지 못해" in log, "멈췄다고 알림")
    check("3 번째 줄" in log, "몇 번째 줄인지 알려줌")
    check(len(sim.Simulation.committed) == 0, "아무것도 만들지 않음")
    check("DRY RUN" not in log, "몰래 dry run 으로 돌지 않음")


def test_bom_config_is_read(workdir):
    print("\n[11] 메모장 BOM 이 붙은 설정도 읽는다")
    session, sim = build(workdir, config={"dry_run": False})
    path = os.path.join(workdir, "create_couplings.json")
    body = io.open(path, encoding="utf-8").read()
    with io.open(path, "wb") as fh:
        fh.write(b"\xef\xbb\xbf" + body.encode("utf-8"))
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    check("[멈춤]" not in log, "멈추지 않음")
    check(len(sim.Simulation.committed) == 1, "설정대로 만듦")


def test_each_side_takes_only_its_own_fem(workdir):
    print("\n[12] 요소는 그 부품의 FEM 에서만 - 메시 이름이 'Mesh(1)' 이어도")
    mesh = CAE.MeshCollector("Mesh(1)")          # 이름으로는 못 가름
    bracket = [element_at(1, 0.0, 0.0, 1.5, mesh), element_at(2, 3.0, 0.0, 1.5, mesh)]
    panel = [element_at(1, 0.0, 0.0, 5.5, mesh), element_at(2, 3.0, 0.0, 5.5, mesh)]
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", panel)]
    joints = ("status,pair,primary,secondary,size,value,coordinates\n"
              '생성대상,TC001,Bracket_A,Panel_Top,M3,0.26,"0.00,0.00,0.00"\n')
    sim, log = run_with(workdir, occurrences, joints, {"radius": 10.0})
    groups = list(sim.CaeGroups)
    check(len(groups) == 2, "그룹 2개")
    if len(groups) == 2:
        check(set(id(e) for e in groups[0].GetEntities()) == set(id(e) for e in bracket),
              "Primary 는 Bracket_A FEM 의 요소만")
        check(set(id(e) for e in groups[1].GetEntities()) == set(id(e) for e in panel),
              "Secondary 는 Panel_Top FEM 의 요소만")
    check("(FEM)" in log and "이름으로 못 좁혀" not in log, "FEM 으로 좁혔다고 알림")
    check("요소를 고른 방법 (쪽마다): FEM 2" in log, "요약에 고른 방법을 셈")
    check("요소가 나온 FEM 2 개: Bracket_A, Panel_Top" in log, "요소가 나온 FEM 이름")
    check("FEM 이 없는 이름" not in log, "못 찾은 FEM 없음")


def test_two_parts_in_one_fem_split_by_thickness(workdir):
    print("\n[13] 한 FEM(A) 안의 두 부품(A/1, A/2) 은 볼트 축 위 두께 구간으로 가름")
    mesh = CAE.MeshCollector("Mesh(1)")
    elements = [element_at(1, 2.0, 0.0, 1.5, mesh),     # 1 번 (z 0~3)
                element_at(2, 2.0, 0.0, 5.5, mesh),     # 2 번 (z 3~8)
                element_at(3, 2.0, 0.0, 3.0, mesh),     # 맞닿은 면 - 1 번에 가깝게 붙음
                element_at(4, 2.0, 0.0, 30.0, mesh)]    # 볼트 밖
    occurrences = [fem_occurrence("D:/cae/A_ASSY_fem1.fem", elements)]
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,A_ASSY/Part_1,A_ASSY/Part_2,M3,0.26,'
              '"0.00,0.00,-2.00","0.00000,0.00000,1.00000;2.000,5.000;5.000,10.000"\n')
    sim, log = run_with(workdir, occurrences, joints, {"radius": 7.5})
    groups = list(sim.CaeGroups)
    check(len(groups) == 2, "그룹 2개")
    if len(groups) == 2:
        first = sorted(e.Label for e in groups[0].GetEntities())
        second = sorted(e.Label for e in groups[1].GetEntities())
        check(first == [1, 3], "A/Part_1: 1 번 두께 안의 요소 + 경계 요소 (실제 %s)" % first)
        check(second == [2], "A/Part_2: 2 번 두께 안의 요소만 (실제 %s)" % second)
    check("양쪽에 걸린 요소 1 개를 부품별로 나눔 (가까운 쪽 1)" in log,
          "경계 요소를 나눴다고 알림")
    check("(FEM + 두께 구간)" in log, "FEM 과 두께 구간으로 골랐다고 알림")
    check("요소를 고른 방법 (쪽마다): FEM + 두께 구간 2" in log, "요약에 셈")


AXIS_JOINT = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,Bracket_A,Panel_Top,M3,0.26,'
              '"0.00,0.00,-2.00","0.00000,0.00000,1.00000;2.000,5.000;5.000,10.000"\n')


def test_solid_elements_are_left_out(workdir):
    print("\n[16] 3D(솔리드) 요소는 그룹에 넣지 않는다 - 쉘만")
    mesh = CAE.MeshCollector("Mesh(1)")
    bracket = [element_at(1, 1.0, 0.0, 3.0, mesh, half=1.0),
               solid_at(2, 1.0, 0.0, 1.5, mesh)]               # 타입 이름 CTETRA
    panel = [element_at(1, 1.0, 0.0, 5.5, mesh, half=1.0),
             solid_at(2, 1.0, 0.0, 6.5, mesh, element_type="?")]  # 이름 없음 -> 형상
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", panel)]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    groups = list(sim.CaeGroups)
    check(len(groups) == 2, "그룹 2개")
    if len(groups) == 2:
        types = [e.ElementType for g in groups for e in g.GetEntities()]
        check(types == ["CQUAD4", "CQUAD4"], "쉘 요소만 (실제 %s)" % types)
    check("요소 차원: 2D 2, 3D 뺌 2" in log,
          "타입 이름으로 1개, 절점이 한 평면에 없는 것으로 1개 뺌")
    check("요소 종류 예: " in log, "NX 가 주는 요소 종류 값의 예를 보여줌")


class Mesh3d(NXOpen.TaggedObject):
    """NX 의 3D 메시 (형 이름으로 가른다)."""


def test_mesh_kind_decides_the_dimension(workdir):
    print("\n[27] 요소 종류 이름이 없어도 메시로 가른다: Mesh3d · 3d_mesh · Solid(1) 는 3D")
    solid_mesh = Mesh3d("anything")
    named_3d = CAE.MeshCollector("3d_mesh(4)")
    collector = CAE.MeshCollector("Solid(1)")
    coat = CAE.MeshCollector("Surface Coat(2)")
    flat = []                       # 절점은 평평한데 (표면의 솔리드 조각) 메시가 3D
    for label, mesh in enumerate((solid_mesh, named_3d, collector), start=1):
        flat.append(element_at(label, 0.0, 0.0, 3.0, mesh, half=1.0,
                               element_type="?"))
    shell = element_at(4, 0.0, 0.0, 3.0, coat, half=1.0, element_type="?")
    unknown = element_at(5, 0.0, 0.0, 3.0, CAE.MeshCollector("Mesh(9)"),
                         element_type="?")              # 절점이 한 점 - 모름
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem",
                                  flat + [shell, unknown]),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 5.5, coat, half=1.0,
                                              element_type="?")])]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    groups = list(sim.CaeGroups)
    if groups:
        labels = sorted(e.Label for e in groups[0].GetEntities())
        check(labels == [4], "Surface Coat 쉘만 들어감 (실제 %s)" % labels)
    check("3D 뺌 3" in log and "차원 모름 뺌 1" in log,
          "메시로 3D 3개, 모르는 것 1개 뺌")


def test_stack_of_four_one_fem_per_group(workdir):
    print("\n[28] A-B-C-D (볼트 하나, 각자 FEM): 커플링 3, 그룹 6, 그룹마다 한 FEM 에서만")
    mesh = CAE.MeshCollector("Mesh(1)")
    layers = {"Part_A": (0.0, 3.0), "Part_B": (3.0, 4.5), "Part_C": (4.5, 7.0),
              "Part_D": (7.0, 9.0)}
    occurrences, owner = [], {}
    for name, (low, high) in sorted(layers.items()):
        elements = coated_block(low, high, mesh)       # 윗면 · 아랫면 · 구멍 벽
        for element in elements:
            owner[id(element)] = name
        occurrences.append(fem_occurrence("D:/cae/%s_fem1.fem" % name, elements))
    rows = ["status,pair,primary,secondary,size,value,coordinates,axes"]
    for index, (one, two) in enumerate((("Part_A", "Part_B"), ("Part_B", "Part_C"),
                                        ("Part_C", "Part_D")), start=1):
        low_one, high_one = layers[one]
        low_two, high_two = layers[two]
        rows.append('생성대상,TC%03d,%s,%s,M3,0.26,"0.00,0.00,-2.00",'
                    '"0.00000,0.00000,1.00000;%.3f,%.3f;%.3f,%.3f"'
                    % (index, one, two, low_one + 2, high_one + 2,
                       low_two + 2, high_two + 2))
    sim, log = run_with(workdir, occurrences, "\n".join(rows) + "\n",
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    check(len(groups) == 6 and len(sim.Simulation.committed) == 3,
          "그룹 6개, 커플링 3개 (실제 %d, %d)" % (len(groups),
                                            len(sim.Simulation.committed)))
    sources = [sorted(set(owner[id(e)] for e in group.GetEntities()))
               for group in groups]
    check(sources == [["Part_A"], ["Part_B"], ["Part_B"], ["Part_C"], ["Part_C"],
                      ["Part_D"]],
          "[TC001] A, [TC001s] B, [TC002] B, [TC002s] C, [TC003] C, [TC003s] D"
          " (실제 %s)" % sources)


def test_side_without_its_fem_is_not_filled_from_others(workdir):
    print("\n[29] 끝 부품의 FEM 요소가 없으면 다른 FEM 요소로 채우지 않고 실패")
    mesh = CAE.MeshCollector("Mesh(1)")
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]),
                   fem_occurrence("D:/cae/Other_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 5.5, mesh, half=1.0)])]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    check(len(list(sim.CaeGroups)) == 0, "만들지 않음")
    check("FEM 'Panel_Top' 의 요소를 못 찾아 만들지 않음" in log, "이유를 알림")


def test_primary_follows_the_rule(workdir):
    print("\n[30] Primary 규칙: 가이드라인 (작은 영역, 비슷하면 굵은 메시) / 요소가 작은 쪽")
    mesh = CAE.MeshCollector("Mesh(1)")
    coarse = [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]          # 요소 1개 (면적 4)
    fine = [element_at(label, x, y, 5.5, mesh, half=0.5)            # 요소 4개 (각 1)
            for label, (x, y) in enumerate(((-0.5, -0.5), (0.5, -0.5),
                                            (-0.5, 0.5), (0.5, 0.5)), start=1)]
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", fine),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", coarse)]
    # 조인트 목록에서는 Bracket_A(촘촘) 가 Primary
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,Bracket_A,Panel_Top,M3,0.26,"0.00,0.00,-2.00",'
              '"0.00000,0.00000,1.00000;5.000,8.000;2.000,5.000"\n')
    sim, log = run_with(workdir, occurrences, joints, {"radius": 7.5})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Panel", "[TC001s]_Bracket"],
          "가이드라인: 영역이 같으니 굵은 메시(Panel) 가 Primary (실제 %s)" % names)
    check("Primary 를 Panel_Top 로 바꿈 (영역이 비슷해 요소가 큰 쪽)" in log, "이유를 알림")
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "finer_mesh"})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Bracket", "[TC001s]_Panel"],
          "finer_mesh: 요소가 작은 쪽(Bracket) 이 Primary (실제 %s)" % names)


def coated_part(z_low, z_high, mesh, x=0.0, outward=True):
    """
    Surface Coating 한 솔리드 하나 (자기 메시): 윗면 · 아랫면 (법선이 바깥),
    구멍 벽. outward=False 면 법선을 뒤집는다 (메시로만 가려야 하는 경우).
    """
    def flat(label, z, up):
        corners = ((-1, -1), (1, -1), (1, 1), (-1, 1))
        if not up:
            corners = tuple(reversed(corners))
        nodes = [CAE.FENode(x + dx, dy, z) for dx, dy in corners]
        return CAE.Element(label, nodes, mesh, element_type="CQUAD4")
    top_up = outward
    return [flat(1, z_high, top_up), flat(2, z_low, not top_up),
            wall_at(3, x + 1.7, 0.0, (z_low + z_high) / 2.0, mesh,
                    half=min(0.5, (z_high - z_low) / 4.0))]


def test_coated_parts_in_one_fem_touching(workdir):
    print("\n[31] 한 FEM 안에서 Surface Coating 한 두 부품의 맞닿은 면이 같은 자리 -"
          " 메시 · 법선으로 가른다 (0.5t 얇은 판 포함)")
    for outward, label in ((True, "메시와 법선"), (False, "메시만 (법선 거꾸로)")):
        mesh_b = CAE.MeshCollector("Surface Coat(1)")
        mesh_c = CAE.MeshCollector("Surface Coat(2)")
        part_b = coated_part(0.0, 3.0, mesh_b, outward=outward)       # B: 3t
        part_c = coated_part(3.0, 3.5, mesh_c, outward=outward)       # C: 0.5t
        owner = dict((id(e), "B") for e in part_b)
        owner.update((id(e), "C") for e in part_c)
        occurrences = [fem_occurrence("D:/cae/STACK_fem1.fem", part_b + part_c)]
        joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
                  '생성대상,TC001,STACK/Part_B,STACK/Part_C,M3,0.26,'
                  '"0.00,0.00,-2.00","0.00000,0.00000,1.00000;2.000,5.000;5.000,5.500"\n')
        sim, log = run_with(workdir, occurrences, joints,
                            {"radius": 7.5, "primary_rule": "scan"})
        groups = list(sim.CaeGroups)
        check(len(groups) == 2, "(%s) 그룹 2개 - 예전엔 '근처 요소를 찾지 못했습니다'" % label)
        if len(groups) == 2:
            first = [(owner[id(e)], e.Label) for e in groups[0].GetEntities()]
            second = [(owner[id(e)], e.Label) for e in groups[1].GetEntities()]
            check(first == [("B", 1)] and second == [("C", 2)],
                  "(%s) B 는 윗면만, C 는 아랫면만 (실제 %s / %s)"
                  % (label, first, second))
        check("메시(2D Collector) 중 두께 구간에 맞는 것만" in log,
              "(%s) 메시로 갈랐다고 알림" % label)

    # 두 부품이 메시 하나를 같이 쓰면 (메시로 못 가름) 법선으로
    mesh = CAE.MeshCollector("Surface Coat(1)")
    part_b, part_c = coated_part(0.0, 3.0, mesh), coated_part(3.0, 3.5, mesh)
    owner = dict((id(e), "B") for e in part_b)
    owner.update((id(e), "C") for e in part_c)
    occurrences = [fem_occurrence("D:/cae/STACK_fem1.fem", part_b + part_c)]
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        check([owner[id(e)] for e in groups[0].GetEntities()] == ["B"] and
              [owner[id(e)] for e in groups[1].GetEntities()] == ["C"],
              "(메시 하나) 바깥을 보는 법선으로 B 윗면 / C 아랫면")
    check("부품별로 나눔 (법선 2)" in log, "(메시 하나) 법선으로 갈랐다고 알림")


def test_rib_face_around_the_bolt_wins(workdir):
    print("\n[32] 볼트는 좁은 Rib 로 조인다: 높이가 비슷한 본체 면이 아니라 구멍을 두른 Rib 면")
    mesh = CAE.MeshCollector("Mesh(1)")
    rib = [element_at(1, -2.5, 0.0, 5.4, mesh, half=0.5),     # Rib 윗면 (구멍 둘레)
           element_at(2, 2.5, 0.0, 5.4, mesh, half=0.5)]
    body = [element_at(3, 6.0, 0.0, 5.0, mesh, half=1.0)]     # 본체 면 (Rib 옆)
    bracket = [element_at(label, x, 0.0, 5.0, mesh, half=1.0)
               for label, x in enumerate((-7.0, -5.0, -2.5, 2.5, 5.0, 7.0), start=1)]
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,Housing,Bracket_A,M3,0.26,"0.00,0.00,-2.00",'
              '"0.00000,0.00000,1.00000;5.000,7.000;7.000,10.000"\n')
    occurrences = [fem_occurrence("D:/cae/Housing_fem1.fem", rib + body),
                   fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket)]
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    if groups:
        labels = sorted(e.Label for e in groups[0].GetEntities())
        check(labels == [1, 2], "Housing 은 Rib 면(1, 2) - 본체 면(3) 아님 (실제 %s)" % labels)
    check("요소 중심이 볼트 축에서: Primary 0.0mm" in log, "벗어남을 재어 알림")
    check("볼트에서 벗어난 조인트" not in log, "Rib 를 잡았으니 경고 없음")

    # Rib 가 열모델에 없으면 본체 면을 잡되, 볼트에서 벗어났다고 경고한다
    occurrences = [fem_occurrence("D:/cae/Housing_fem1.fem", body),
                   fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket)]
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    check("[주의] 선택된 요소가 볼트에서 6.0mm 벗어남" in log and
          "볼트에서 벗어난 조인트 1 건: TC001 6.0mm" in log,
          "벗어난 그룹을 조인트마다 · 요약에 알림")


def test_common_prefix_is_skipped_in_names(workdir):
    print("\n[33] 이름이 다 STS_ 로 시작해도 [TC001]_STS 가 아니라 부품마다 다른 이름")
    mesh = CAE.MeshCollector("Mesh(1)")
    stack = [("STS_Cover1", 0.0, 3.0), ("STS_Frame", 3.0, 6.0),
             ("STS_Bracket", 6.0, 9.0), ("STS_Panel", 9.0, 12.0)]
    occurrences = [fem_occurrence("D:/cae/%s_fem1.fem" % name,
                                  [element_at(1, 0.0, 0.0, high, mesh, half=1.0),
                                   element_at(2, 0.0, 0.0, low, mesh, half=1.0)])
                   for name, low, high in stack]
    rows = ["status,pair,primary,secondary,size,value,coordinates,axes"]
    for index, (one, two) in enumerate(zip(stack, stack[1:]), start=1):
        rows.append('생성대상,TC%03d,%s,%s,M3,0.26,"0.00,0.00,-2.00",'
                    '"0.00000,0.00000,1.00000;%.3f,%.3f;%.3f,%.3f"'
                    % (index, one[0], two[0], one[1] + 2, one[2] + 2,
                       two[1] + 2, two[2] + 2))
    sim, log = run_with(workdir, occurrences, "\n".join(rows) + "\n",
                        {"radius": 7.5, "primary_rule": "scan"})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Cover1", "[TC001s]_Frame", "[TC002]_Frame",
                    "[TC002s]_Bracket", "[TC003]_Bracket", "[TC003s]_Panel"],
          "공통 접두어 STS 를 건너뜀 (실제 %s)" % names)
    check("이름의 공통 접두어 (짧은 이름에서 건너뜀): STS" in log, "건너뛴 접두어를 알림")


def test_parts_in_one_fem_are_named_by_part(workdir):
    print("\n[34] 두 쪽이 같은 FEM 이면 FEM 이름이 아니라 부품 이름으로")
    part_b = coated_part(0.0, 3.0, CAE.MeshCollector("Surface Coat(1)"))
    part_c = coated_part(3.0, 3.5, CAE.MeshCollector("Surface Coat(2)"))
    occurrences = [fem_occurrence("D:/cae/STS_STACK_fem1.fem", part_b + part_c)]
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,STS_STACK/STS_Base,STS_STACK/STS_Base_Rib,M3,0.26,'
              '"0.00,0.00,-2.00","0.00000,0.00000,1.00000;2.000,5.000;5.000,5.500"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Base", "[TC001s]_Base_Rib"],
          "같은 FEM 이라 부품 이름 (접두어 STS 건너뜀), 같아지지 않게 단어를 더 붙임"
          " (실제 %s)" % names)


def grid_elements(z, xs, ys, mesh, half=1.0):
    """z 평면 위에 x, y 격자로 놓인 사각 쉘 요소들 (라벨 1 부터)."""
    return [element_at(label, x, y, z, mesh, half=half) for label, (x, y) in
            enumerate(((x, y) for x in xs for y in ys), start=1)]


def test_twin_instances_and_thin_shells_in_a_stack(workdir):
    print("\n[35] A1 · A2 (같은 FEM 두 인스턴스) - B(0.5t 쉘) - C(2t 쉘) - D:"
          " A1-B, A2-B, B-C, C-D 그룹 8 개, C 가 A 처럼 보이지 않게")
    mesh = CAE.MeshCollector("Mesh(1)")
    near = (-1.0, 1.0)
    # 이름을 짧게 줄이면 A 와 C 가 둘 다 'Housing' 이 되는 이름들
    a1 = fem_occurrence("D:/cae/STS_Housing_Top_fem1.fem",
                        grid_elements(3.0, near, near, mesh))            # x = 0
    a2 = fem_occurrence("D:/cae/STS_Housing_Top_fem1.fem",
                        grid_elements(3.0, (19.0, 21.0), near, mesh))    # x = 20
    b = fem_occurrence("D:/cae/STS_Plate_fem1.fem",                      # 0.5t
                       grid_elements(3.25, (-1.0, 1.0, 19.0, 21.0), near, mesh))
    c = fem_occurrence("D:/cae/STS_Housing_Cover_fem1.fem",              # 2t
                       grid_elements(4.5, (-1.0, 1.0, 19.0, 21.0), near, mesh))
    d = fem_occurrence("D:/cae/STS_Frame_fem1.fem",
                       grid_elements(5.5, (-1.0, 1.0, 19.0, 21.0), near, mesh))
    both = '"0.00,0.00,-2.00 | 20.00,0.00,-2.00"'
    joints = "\n".join([
        "status,pair,primary,secondary,size,value,coordinates,axes",
        '생성대상,TC001,STS_Housing_Top#1,STS_Plate,M3,0.26,"0.00,0.00,-2.00",'
        '"0,0,1;2.000,5.000;5.000,5.500"',
        '생성대상,TC002,STS_Housing_Top#2,STS_Plate,M3,0.26,"20.00,0.00,-2.00",'
        '"0,0,1;2.000,5.000;5.000,5.500"',
        '생성대상,TC003,STS_Plate,STS_Housing_Cover,M3,0.52,%s,'
        '"0,0,1;5.000,5.500;5.500,7.500 | 0,0,1;5.000,5.500;5.500,7.500"' % both,
        '생성대상,TC004,STS_Housing_Cover,STS_Frame,M3,0.52,%s,'
        '"0,0,1;5.500,7.500;7.500,12.000 | 0,0,1;5.500,7.500;7.500,12.000"'
        % both]) + "\n"
    sim, log = run_with(workdir, [a1, a2, b, c, d], joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Housing_Top", "[TC001s]_Plate",
                    "[TC002]_Housing_Top", "[TC002s]_Plate",
                    "[TC003]_Plate", "[TC003s]_Housing_Cover",
                    "[TC004]_Housing_Cover", "[TC004s]_Frame"],
          "그룹 8 개, C 는 Housing_Cover (A 의 Housing_Top 과 다름) (실제 %s)" % names)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    if "[TC003s]_Housing_Cover" in groups:
        heights = set(round(e.GetNodes()[0].Coordinates.Z, 2)
                      for e in groups["[TC003s]_Housing_Cover"].GetEntities())
        check(heights == {4.5}, "B-C 의 C 쪽은 C(2t) 요소만 (실제 z %s)" % heights)
    if "[TC002]_Housing_Top" in groups:
        xs = set(round(e.GetNodes()[0].Coordinates.X) for e in
                 groups["[TC002]_Housing_Top"].GetEntities())
        check(xs == {18, 20}, "A2-B 의 A 쪽은 A2(x=20) 요소만 (실제 x %s)" % xs)
    check("<- STS_Housing_Top 인스턴스 1/2" in log and
          "<- STS_Housing_Top 인스턴스 2/2" in log,
          "그룹 줄에 요소가 나온 FEM 전체 이름과 인스턴스 (A1, A2)")
    check("같은 이름의 쌍이 여러 행 1: STS_Housing_Top<->STS_Plate TC001/TC002" in log,
          "같은 이름의 쌍이 두 행인 것을 요약에 알림")


def test_touching_but_not_overlapping_elements_are_left_out(workdir):
    print("\n[36] 짝 그룹: 옆에 붙어 있기만 하고 포개지지 않은 요소는 뺀다 (넓이로)")
    mesh = CAE.MeshCollector("Mesh(1)")
    bracket = [element_at(1, -1.0, 0.0, 3.0, mesh, half=1.0),     # x -2~0
               element_at(2, 1.0, 0.0, 3.0, mesh, half=1.0)]      # x 0~2
    panel = [element_at(1, -1.0, 0.0, 5.5, mesh, half=1.0),
             element_at(2, 1.0, 0.0, 5.5, mesh, half=1.0),
             element_at(3, 3.0, 0.0, 5.5, mesh, half=1.0),        # x 2~4: 붙기만
             element_at(4, 1.5, 3.0, 5.5, mesh, half=1.0)]        # y 2~4: 붙기만
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", panel)]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        second = sorted(e.Label for e in groups[1].GetEntities())
        check(second == [1, 2], "판은 브래킷과 포개진 요소만 (실제 %s)" % second)
    sim, log = run_with(workdir, occurrences, AXIS_JOINT,
                        {"radius": 7.5, "primary_rule": "scan",
                         "overlap_rule": "distance"})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        check(len(groups[1].GetEntities()) == 4,
              "overlap_rule distance (예전) 는 붙어 있는 요소까지 넣었다")


def test_outline_from_the_scan_keeps_the_island(workdir):
    print("\n[37] 스캔이 .prt 에서 읽은 섬(보스) 윤곽 안의 요소만 - 옆 Rib 요소는 빠짐")
    import nx_bolt_tests as harness
    components = [harness.island_housing(),
                  harness.plate("Cover", 5.0, 8.0),
                  harness.bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=12.0)]
    harness.run(workdir, components, {"sweep": False, "joint_method": "A"})
    with io.open(os.path.join(workdir, "nx_bolt_scan_joints.csv"),
                 encoding="utf-8-sig") as fh:
        joints = fh.read()
    mesh = CAE.MeshCollector("Mesh(1)")
    steps = (-2.0, 0.0, 2.0)
    island = grid_elements(5.0, steps, steps, mesh)                  # 섬 윗면
    rib = [element_at(10 + index, 6.0, y, 5.0, mesh, half=1.0)      # 옆 Rib 윗면
           for index, y in enumerate(steps)]
    for index, element in enumerate(rib):
        element.Label = len(island) + index + 1
    cover = grid_elements(5.0, (-6.0, -4.0, -2.0, 0.0, 2.0, 4.0, 6.0), steps, mesh)
    occurrences = [fem_occurrence("D:/cae/Housing_fem1.fem", island + rib),
                   fem_occurrence("D:/cae/Cover_fem1.fem", cover)]
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = dict((group.Name.split("_")[-1], group) for group in sim.CaeGroups)
    check(sorted(groups) == ["Cover", "Housing"], "그룹 2 개 (실제 %s)" % sorted(groups))
    for name in ("Housing", "Cover"):
        if name in groups:
            xs = sorted(set(round(e.GetNodes()[0].Coordinates.X + 1.0)
                            for e in groups[name].GetEntities()))
            check(xs == [-2, 0, 2], "%s 는 섬 안(x -3~3) 요소만 (실제 x %s)" % (name, xs))
    check("맞닿은 면 윤곽 (.prt, 볼트 1/1, 포개진 넓이 36mm2): 밖의 요소를 뺌" in log,
          "조인트마다 윤곽으로 뺀 것을 알림")
    check("맞닿은 면 윤곽 (.prt): 쓴 조인트 1 / 1, 윤곽 밖이라 뺀 요소 9 개" in log,
          "요약에 셈 (Rib 3 + 덮개의 섬 밖 6 - 섬 옆 한 겹 6 은 남았다가 겹침으로 빠짐)")

    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan",
                         "contact_outline": False})
    groups = dict((group.Name.split("_")[-1], group) for group in sim.CaeGroups)
    if "Housing" in groups:
        check(len(groups["Housing"].GetEntities()) == 12,
              "contact_outline 을 끄면 예전처럼 Rib 요소까지 (실제 %d)"
              % len(groups["Housing"].GetEntities()))


def test_filled_bolt_hole_elements_stay_in_the_group(workdir):
    print("\n[38] FEM 이 메운 볼트 구멍 자리의 요소도 그룹에 (이빨 빠짐 없음)")
    import nx_bolt_tests as harness
    mesh = CAE.MeshCollector("Mesh(1)")
    steps = (-2.0, 0.0, 2.0)
    # 이상화로 구멍을 메운 FEM: 가운데(0, 0) 요소가 구멍 자리에 있다
    occurrences = [
        fem_occurrence("D:/cae/Housing_fem1.fem", grid_elements(5.0, steps, steps, mesh)),
        fem_occurrence("D:/cae/Cover_fem1.fem", grid_elements(5.0, steps, steps, mesh))]
    counts = {}
    for fill in (3.0, 0.0):
        components = [harness.split_island_housing(),
                      harness.plate("Cover", 5.0, 8.0),
                      harness.bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=12.0)]
        harness.run(workdir, components, {"sweep": False, "joint_method": "A",
                                          "outline_fill_holes": fill})
        with io.open(os.path.join(workdir, "nx_bolt_scan_joints.csv"),
                     encoding="utf-8-sig") as fh:
            joints = fh.read()
        sim, log = run_with(workdir, occurrences, joints,
                            {"radius": 7.5, "primary_rule": "scan"})
        counts[fill] = sorted(len(group.GetEntities()) for group in sim.CaeGroups)
        centre = [e for group in sim.CaeGroups for e in group.GetEntities()
                  if abs(e.GetNodes()[0].Coordinates.X + 1.0) < 1e-6
                  and abs(e.GetNodes()[0].Coordinates.Y + 1.0) < 1e-6]
        counts[(fill, "centre")] = len(centre)
    check(counts[3.0] == [9, 9] and counts[(3.0, "centre")] == 2,
          "구멍을 메우면 양쪽 9 개씩, 구멍 자리 요소도 들어감 (실제 %s, 가운데 %d)"
          % (counts[3.0], counts[(3.0, "centre")]))
    check(counts[(0.0, "centre")] == 2,
          "outline_fill_holes 0 이어도 구멍 자리 요소는 윤곽 안 요소와 절점을 같이 써서"
          " 들어감 (가장자리 한 겹)")


def test_rows_of_one_fem_instance_pair_become_one_coupling(workdir):
    print("\n[39] 같은 두 FEM 인스턴스(A1-B) 가 두 행이면 (스캔이 나눔) 커플링 하나 -"
          " B-A1 이 한 번 더 나오지 않게")
    mesh = CAE.MeshCollector("Mesh(1)")
    near = (-1.0, 1.0)
    a1 = fem_occurrence("D:/cae/STS_Housing_Top_fem1.fem",
                        grid_elements(3.0, (-1.0, 1.0, 29.0, 31.0), near, mesh))
    a2 = fem_occurrence("D:/cae/STS_Housing_Top_fem1.fem",
                        grid_elements(3.0, (59.0, 61.0), near, mesh))
    b = fem_occurrence("D:/cae/STS_Plate_fem1.fem",
                       grid_elements(3.25, (-1.0, 1.0, 29.0, 31.0, 59.0, 61.0),
                                     near, mesh))
    axis = '"0,0,1;2.000,5.000;5.000,5.500"'
    joints = "\n".join([
        "status,pair,primary,secondary,size,bolt_count,value,coordinates,axes",
        '생성대상,TC001,STS_Housing_Top#1,STS_Plate,M3,1,0.26,"0.00,0.00,-2.00",%s'
        % axis,
        '생성대상,TC002,STS_Housing_Top#2,STS_Plate,M3,1,0.26,"60.00,0.00,-2.00",%s'
        % axis,
        '생성대상,TC003,STS_Plate,STS_Housing_Top#1,M4,1,0.8,"30.00,0.00,-2.00",'
        '"0,0,1;5.000,5.500;2.000,5.000"']) + "\n"
    sim, log = run_with(workdir, [a1, a2, b], joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    names = [group.Name for group in sim.CaeGroups]
    # 이름이 두 가지뿐이라 공통 접두어(3 개 이상) 가 아님 - STS_ 가 남는다
    check(names == ["[TC001]_STS_Housing", "[TC001s]_STS_Plate",
                    "[TC002]_STS_Housing", "[TC002s]_STS_Plate"],
          "그룹 4 개 - TC003 (B-A1) 은 TC001 에 합쳐짐 (실제 %s)" % names)
    couplings = [c.Name for c in sim.Simulation.committed]
    check(couplings == ["[TC001]_STS_Housing_STS_Plate_1.06WK",
                        "[TC002]_STS_Housing_STS_Plate_0.26WK"],
          "커플링 2 개, 합친 값 0.26 + 0.8 = 1.06 (실제 %s)" % couplings)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    if "[TC001]_STS_Housing" in groups:
        xs = sorted(set(round(e.GetNodes()[0].Coordinates.X + 1.0) for e in
                        groups["[TC001]_STS_Housing"].GetEntities()))
        check(xs == [-1, 1, 29, 31], "합친 그룹에 두 볼트 자리 요소가 다 (실제 x %s)" % xs)
    check("[TC003] 는 [TC001] 와 같은 FEM 인스턴스 쌍" in log and
          "한 커플링으로 합친 행 1: TC003->TC001" in log, "합쳤다고 알림")
    if sim.Simulation.committed:
        check(sim.Simulation.committed[0].text_values.get("description")
              == ["M3+M4 x 2"], "설명은 규격을 잇고 개수를 더함")


def test_side_never_reaches_past_its_partner(workdir):
    print("\n[40] A-B(0.5t)-C 에서 스캔이 C 를 A 의 FEM 에 묶어도 (A/C) C 의 요소는"
          " C 의 FEM 에서, 그런 FEM 이 없으면 B 너머 A 의 면을 잡지 않는다")
    mesh = CAE.MeshCollector("Mesh(1)")
    near = (-1.0, 1.0)
    a = fem_occurrence("D:/cae/STS_Housing_Top_fem1.fem",
                       grid_elements(3.0, near, near, mesh))            # A 윗면
    b = fem_occurrence("D:/cae/STS_Plate_fem1.fem",
                       grid_elements(3.25, near, near, mesh))           # B 0.5t 쉘
    c = fem_occurrence("D:/cae/STS_Housing_Cover_fem1.fem",
                       grid_elements(4.5, near, near, mesh))            # C 2t 쉘

    def joints(end):
        return ("status,pair,primary,secondary,size,value,coordinates,axes\n"
                '생성대상,TC001,STS_Plate,%s,M3,0.26,"0.00,0.00,-2.00",'
                '"0,0,1;5.000,5.500;5.500,7.500"\n' % end)
    # 부품 이름(STS_Housing_Cover) 의 FEM 이 .sim 에 있다 - 그것을 쓴다
    sim, log = run_with(workdir, [a, b, c],
                        joints("STS_Housing_Top/STS_Housing_Cover"),
                        {"radius": 7.5, "primary_rule": "scan"})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Plate", "[TC001s]_Housing_Cover"],
          "B-C 로 만든다 (실제 %s)" % names)
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        heights = set(round(e.GetNodes()[0].Coordinates.Z, 2)
                      for e in groups[1].GetEntities())
        check(heights == {4.5}, "C 쪽은 C(2t) 의 요소 (실제 z %s)" % heights)
    check("스캔은 'STS_Housing_Top' FEM 에 묶었지만 부품 이름의 FEM"
          " 'STS_Housing_Cover_fem1' 에서 고름" in log, "어디서 골랐는지 알림")

    # 부품 이름의 FEM 이 없으면 A 의 FEM 뿐 - B 너머 A 의 면은 잡지 않는다
    sim, log = run_with(workdir, [a, b, c], joints("STS_Housing_Top/Cover_X"),
                        {"radius": 7.5, "primary_rule": "scan"})
    check(len(list(sim.CaeGroups)) == 0, "A 의 면으로 B-C 를 만들지 않음")
    check("Secondary 'STS_Housing_Top/Cover_X' 의 요소가 상대 'STS_Plate'"
          " 건너편에만 있음 (STS_Housing_Top)" in log, "왜 안 만들었는지 FEM 과 함께 알림")
    sim, log = run_with(workdir, [a, b, c], joints("STS_Housing_Top/Cover_X"),
                        {"radius": 7.5, "primary_rule": "scan",
                         "partner_side_check": False})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Plate", "[TC001s]_Housing_Top"],
          "검사를 끄면 예전처럼 B-A1 이 생긴다 (재현, 실제 %s)" % names)


def test_fem_files_with_one_name_are_told_apart(workdir):
    print("\n[41] STS_PCB1_fem1 (PCB) · STS_PCB1_fem2 (DCDC 판) 는 이름이 둘 다"
          " STS_PCB1 - 파일로 갈라 PCB 쪽에 판 요소가 섞이지 않게")
    mesh = CAE.MeshCollector("Mesh(1)")
    near = (-1.0, 1.0)
    frame = fem_occurrence("D:/cae/STS_Main_Frame_fem1.fem",
                           grid_elements(0.0, near, near, mesh))        # 프레임 윗면
    pcb = fem_occurrence("D:/cae/STS_PCB1_fem1.fem",
                         grid_elements(0.8, near, near, mesh))          # PCB 1.6t 중립면
    plate = fem_occurrence("D:/cae/STS_PCB1_fem2.fem",
                           grid_elements(1.85, near, near, mesh))       # 판 0.5t 중립면
    joints = "\n".join([
        "status,pair,primary,secondary,size,value,coordinates,axes",
        '생성대상,TC019,STS_Main_Frame [1.1],STS_PCB1/STS_PCB1,M3,0.26,'
        '"0.00,0.00,-2.00","0,0,1;0.000,2.000;2.000,3.600"',
        '생성대상,TC022,STS_PCB1/STS_PCB1,STS_PCB1/STS_Plate_for_DCDC [1.0],M3,'
        '0.26,"0.00,0.00,-2.00","0,0,1;2.000,3.600;3.600,4.100"']) + "\n"
    sim, log = run_with(workdir, [frame, pcb, plate], joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    heights = dict((name, sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                                     for e in group.GetEntities())))
                   for name, group in groups.items())
    check(heights.get("[TC019s]_PCB1") == [0.8],
          "TC019 의 PCB 쪽은 PCB 요소만 - 판 요소 없음 (실제 %s)" % heights)
    check(heights.get("[TC022]_PCB1") == [0.8] and
          heights.get("[TC022s]_Plate") == [1.85],
          "TC022 는 PCB - 판 (실제 %s)" % heights)
    check("메시(2D Collector) 중 두께 구간에 맞는 것만: STS_PCB1_fem1" in log,
          "파일로 갈랐다고 알림")
    check("<- STS_PCB1_fem2" in log, "그룹 줄에 FEM 파일 이름")
    check("한 커플링으로 합침" not in log, "TC019 와 TC022 를 합치지 않음")


def test_collectors_in_one_fem_are_told_apart(workdir):
    print("\n[43] PCB1 FEM 하나에 2D Collector 셋 (DCDC 코팅 · 0.5t 판 · 2t PCB):"
          " DCDC - 판 - PCB - Main Frame 을 메시로 갈라 쌍마다 제 요소")
    near = (-1.0, 1.0)
    dcdc_mesh = CAE.MeshCollector("Surface Coat(1)")
    plate_mesh = CAE.MeshCollector("ThinShell(1)")
    pcb_mesh = CAE.MeshCollector("ThinShell(2)")
    frame_mesh = CAE.MeshCollector("ThinShell(1)")
    # z: Main Frame 윗면 0, PCB 0~2 (중립면 1), 판 2~2.5 (중립면 2.25),
    #    DCDC 2.5~12.5 (코팅: 아랫면 · 윗면 · 구멍 벽)
    dcdc = (grid_elements(2.5, near, near, dcdc_mesh)
            + grid_elements(12.5, near, near, dcdc_mesh)
            + [wall_at(0, 1.7, 0.0, z, dcdc_mesh) for z in (3.5, 6.5, 9.5)])
    plate = grid_elements(2.25, near, near, plate_mesh)
    # 판의 다른 메시: 대부분 판 두께 안, 한 요소는 꺾여 올라감 (비율 80%)
    flange_mesh = CAE.MeshCollector("ThinShell(3)")
    flange = (grid_elements(2.25, (-4.0, 4.0), near, flange_mesh)
              + [wall_at(0, 4.9, 0.0, 4.0, flange_mesh)])
    pcb = grid_elements(1.0, (-4.0, -1.0, 1.0, 4.0), near, pcb_mesh)
    elements = dcdc + plate + flange + pcb
    for label, element in enumerate(elements, start=1):
        element.Label = label
    pcb_fem = fem_occurrence("D:/cae/STS_PCB1_fem1.fem", elements)
    frame = fem_occurrence("D:/cae/STS_Main_Frame_fem1.fem",
                           grid_elements(0.0, near, near, frame_mesh))
    joints = "\n".join([
        "status,pair,primary,secondary,size,value,coordinates,axes",
        '생성대상,TC001,STS_PCB1/STS_DCDC,STS_PCB1/STS_Plate_for_DCDC [1.0],M3,'
        '0.26,"0.00,0.00,-2.00","0,0,1;4.500,14.500;4.000,4.500"',
        '생성대상,TC002,STS_PCB1/STS_PCB1,STS_PCB1/STS_Plate_for_DCDC [1.0],M3,'
        '0.26,"0.00,0.00,-2.00","0,0,1;2.000,4.000;4.000,4.500"',
        '생성대상,TC003,STS_Main_Frame,STS_PCB1/STS_PCB1,M3,0.26,'
        '"0.00,0.00,-2.00","0,0,1;-3.000,2.000;2.000,4.000"']) + "\n"
    sim, log = run_with(workdir, [pcb_fem, frame], joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    meshes = dict((name, sorted(set(e.Mesh.Name for e in group.GetEntities())))
                  for name, group in groups.items())
    heights = dict((name, sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                                     for e in group.GetEntities())))
                   for name, group in groups.items())
    check(len(groups) == 6 and len(sim.Simulation.committed) == 3,
          "그룹 6 개, 커플링 3 개 (실제 %s)" % sorted(groups))
    check(heights.get("[TC001]_DCDC") == [2.5] and
          heights.get("[TC001s]_Plate") == [2.25],
          "DCDC - 판: DCDC 아랫면 / 판 (실제 %s)" % heights)
    check(heights.get("[TC002]_PCB1") == [1.0] and
          heights.get("[TC002s]_Plate") == [2.25],
          "PCB - 판: PCB / 판 - DCDC 요소 없음 (실제 %s)" % heights)
    check(meshes.get("[TC003s]_PCB1") == ["ThinShell(2)"],
          "Main Frame - PCB: PCB 쪽은 PCB 메시만 (실제 %s)" % meshes)
    check(meshes.get("[TC002s]_Plate") == ["ThinShell(1)", "ThinShell(3)"],
          "판 쪽은 판의 두 메시 다 (꺾인 부분이 있어 80%% 인 메시도) - DCDC 는 아님"
          " (실제 %s)" % meshes)
    check("두 그룹에 같은 요소" not in log and "양쪽에 걸린 요소" not in log,
          "같은 요소가 양쪽에 걸리지 않음")


def test_rib_midsurface_ringing_the_bolt_wins(workdir):
    print("\n[44] Lens Barrel 의 Rib 를 2D 중립면으로 따서 맞닿은 면에서 3mm 넘게 떨어져도"
          " 볼트를 두른 Rib 를 잡는다 - 가까운 본체 면이 아니라 (TC001)")
    rib_mesh = CAE.MeshCollector("ThinShell(1)")
    cover_mesh = CAE.MeshCollector("ThinShell(1)")
    steps = (-1.5, 1.5)
    rib = grid_elements(-5.5, steps, steps, rib_mesh, half=0.75)        # Rib 중립면
    body = [element_at(5 + index, x, y, -7.5, rib_mesh, half=0.5)       # 본체 면
            for index, (x, y) in enumerate(((7.5, -0.5), (7.5, 0.5),
                                            (8.5, -0.5), (8.5, 0.5)))]
    for label, element in enumerate(rib + body, start=1):
        element.Label = label
    cover = grid_elements(-8.06, (-3.0, -1.5, 1.5, 3.0), steps, cover_mesh,
                          half=0.75)
    occurrences = [fem_occurrence("D:/cae/STS_Lens_Barrel_fem1.fem", rib + body),
                   fem_occurrence("D:/cae/STS_Sensor_Cover_fem1.fem", cover)]
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,STS_Lens_Barrel,STS_Sensor_Cover [1.0],M4,0.8,'
              '"0.00,0.00,0.00","0,0,1;-8.900,-4.500;-30.660,-8.060"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        heights = sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                             for e in groups[0].GetEntities()))
        check(heights == [-5.5], "Barrel 은 Rib 요소 (실제 z %s)" % heights)
        check(len(groups[1].GetEntities()) == 4, "Cover 는 Rib 와 포개진 요소")
    check("서로 겹치는 요소가 없어" not in log and "볼트에서 벗어난 조인트" not in log,
          "두 그룹이 포개지고 볼트에서 벗어나지 않음")
    check("진단 Primary   요소 4" in log and "목표 -8.90, 층 *-5.50" not in log
          and "*-5.50 4개" in log, "진단 줄에 고른 층(*) 과 다른 층")

    sim, log = run_with(workdir, occurrences, joints,
                        {"primary_rule": "scan", "ring_layer_reach": 0.0})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        heights = sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                             for e in groups[0].GetEntities()))
        check(heights == [-7.5], "끄면 예전처럼 본체 면 (재현, 실제 z %s)" % heights)


def test_touching_wall_of_a_square_tube(workdir):
    print("\n[45] 'ㅁ' 파이프의 두께 구간이 판을 가로지르면, 판과 **맞닿은 벽** (스캔이 적은"
          " 맞닿은 자리) 을 잡는다 - 반대쪽 벽이 아니라 (TC021)")
    import nx_bolt_tests as harness
    components = [harness.square_tube("STS_Main_Frame"),
                  harness.plate("Plate", 17.5, 18.0),
                  harness.bolt("BOLT_M3X25", 0.0, 0.0, z_low=-2.0, z_high=22.0)]
    harness.run(workdir, components, {"sweep": False, "joint_method": "A"})
    with io.open(os.path.join(workdir, "nx_bolt_scan_joints.csv"),
                 encoding="utf-8-sig") as fh:
        joints = fh.read()
    near = (-1.0, 1.0)
    tube_mesh = CAE.MeshCollector("ThinShell(1)")
    walls = (grid_elements(1.0, near, near, tube_mesh)             # 왼쪽 벽 (먼 벽)
             + grid_elements(19.0, near, near, tube_mesh))         # 오른쪽 벽 (맞닿음)
    for label, element in enumerate(walls, start=1):
        element.Label = label
    occurrences = [fem_occurrence("D:/cae/STS_Main_Frame_fem1.fem", walls),
                   fem_occurrence("D:/cae/Plate_fem1.fem",
                                  grid_elements(17.75, near, near, tube_mesh))]
    config = {"radius": 7.5, "primary_rule": "scan", "contact_outline": False}
    sim, log = run_with(workdir, occurrences, joints, config)
    heights = dict(("Plate" if "Plate" in group.Name else "Main",
                    sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                               for e in group.GetEntities())))
                   for group in sim.CaeGroups)
    check(heights.get("Main") == [19.0] and heights.get("Plate") == [17.75],
          "파이프는 판과 맞닿은 벽(z=19) (실제 %s)" % heights)
    check("맞닿은 자리 20.00 위쪽" in log, "진단 줄에 맞닿은 자리")

    # 맞닿은 자리가 없는 예전 조인트 목록이면 두께 구간 가운데로 어림해 먼 벽을 잡았다
    old = re.sub(r';[-0-9.]+,-?1,[-0-9.]+,-?1"', '"', joints)
    check(old != joints, "예전 형식 (맞닿은 자리 없음) 으로 바꿈")
    sim, log = run_with(workdir, occurrences, old, config)
    heights = dict(("Plate" if "Plate" in group.Name else "Main",
                    sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                               for e in group.GetEntities())))
                   for group in sim.CaeGroups)
    check(heights.get("Main") == [1.0],
          "맞닿은 자리가 없으면 예전처럼 먼 벽 (재현, 실제 %s)" % heights)


def test_first_face_the_partner_meets(workdir):
    print("\n[46] 판 요소의 법선 방향으로 처음 만나는 Main Frame 면을 잡는다 - 스캔이 먼 벽을"
          " 가리켜도 (파이프 안 슬리브) 맞닿은 벽을 관통해 반대쪽 벽을 잡지 않게 (TC021)")
    near = (-1.0, 1.0)
    mesh = CAE.MeshCollector("ThinShell(1)")
    walls = (grid_elements(1.0, near, near, mesh)                  # 먼 벽 (왼쪽)
             + grid_elements(17.0, near, near, mesh))              # 판과 맞닿은 벽
    for label, element in enumerate(walls, start=1):
        element.Label = label
    occurrences = [fem_occurrence("D:/cae/STS_Main_Frame_fem1.fem", walls),
                   fem_occurrence("D:/cae/Plate_fem1.fem",
                                  grid_elements(18.25, near, near, mesh))]
    # 스캔: 판은 18 에서 슬리브에, Main Frame 은 먼 벽(0~2) 으로만 이어짐
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC021,Plate,STS_Main_Frame,M3,0.26,"0.00,0.00,-2.00",'
              '"0,0,1;20.000,20.500;2.000,4.000;20.000,1,4.000,-1"\n')
    config = {"radius": 7.5, "primary_rule": "scan", "contact_outline": False}
    sim, log = run_with(workdir, occurrences, joints, config)

    def heights():
        return dict(("Plate" if "Plate" in group.Name else "Main",
                     sorted(set(round(e.GetNodes()[0].Coordinates.Z, 2)
                                for e in group.GetEntities())))
                    for group in sim.CaeGroups)
    found = heights()
    check(found.get("Main") == [17.0] and found.get("Plate") == [18.25],
          "Main Frame 은 판과 맞닿은 벽 z=17 (실제 %s)" % found)
    check("상대 쪽에서 먼저 만나는 면으로 바꿈 (볼트 1 곳)" in log, "바꿨다고 알림")
    sim, log = run_with(workdir, occurrences, joints,
                        dict(config, first_facing=False))
    found = heights()
    check(found.get("Main") == [1.0], "끄면 먼 벽 (재현, 실제 %s)" % found)


def test_outline_keeps_elements_on_the_boss_edge(workdir):
    print("\n[47] 보스 가장자리에 걸친 요소는 중심이 윤곽 밖이어도 넣는다 (TC002)")
    mesh = CAE.MeshCollector("Mesh(1)")
    base = [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0),
            element_at(2, 3.5, 0.0, 3.0, mesh, half=1.0),   # 2.5~4.5: 보스(~3) 에 걸침
            element_at(3, 5.5, 0.0, 3.0, mesh, half=0.5)]   # 5~6: 보스 밖
    cover = [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0),
             element_at(2, 3.5, 0.0, 3.0, mesh, half=1.0),
             element_at(3, 5.5, 0.0, 3.0, mesh, half=0.5)]
    occurrences = [fem_occurrence("D:/cae/STS_Base_Plate_fem1.fem", base),
                   fem_occurrence("D:/cae/STS_Sensor_Cover_fem1.fem", cover)]
    rows = "/".join("-30:30" if 6 <= index <= 17 else "" for index in range(24))
    with io.open(os.path.join(workdir, "nx_bolt_scan_faces.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write("pair,primary,secondary,bolt,point,axis,u,half,cell,primary_mm2,"
                 "secondary_mm2,contact_mm2,rows\n"
                 'TC002,STS_Base_Plate,STS_Sensor_Cover,1,"0.000,0.000,-2.000",'
                 '"0.000000,0.000000,1.000000","1.000000,0.000000,0.000000",6.00,'
                 '0.500,36.0,144.0,36.0,%s\n' % rows)
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC002,STS_Base_Plate,STS_Sensor_Cover,M3,0.26,'
              '"0.00,0.00,-2.00","0,0,1;2.000,5.000;5.000,8.000"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        labels = sorted(e.Label for e in groups[0].GetEntities())
        check(labels == [1, 2], "가장자리에 걸친 요소(2) 는 넣고 밖(3) 은 뺌 (실제 %s)"
              % labels)


def test_outline_keeps_the_ring_next_to_the_boss(workdir):
    print("\n[48] 윤곽 안 요소와 절점을 같이 쓰는 보스 가장자리 한 겹은 넣는다 - 걸친 정도가"
          " 보스마다 달라도 (TC002, 대칭인 보스 4 개 중 2 개만 빠지던 것)")
    mesh = CAE.MeshCollector("Mesh(1)")
    base = [element_at(1, 1.5, 0.0, 3.0, mesh, half=0.5),     # 1~2 윤곽 안
            element_at(2, 2.5, 0.0, 3.0, mesh, half=0.5),     # 2~3 윤곽 안 (끝)
            element_at(3, 3.5, 0.0, 3.0, mesh, half=0.5),     # 3~4 가장자리 한 겹
            element_at(4, 4.5, 0.0, 3.0, mesh, half=0.5),     # 4~5 두 겹째
            element_at(5, 5.5, 0.0, 3.0, mesh, half=0.25)]    # 5.25~5.75 떨어진 Rib
    cover = [element_at(label, x, 0.0, 3.0, mesh, half=0.5)
             for label, x in enumerate((1.5, 2.5, 3.5, 4.5, 5.5), start=1)]
    occurrences = [fem_occurrence("D:/cae/STS_Base_Plate_fem1.fem", base),
                   fem_occurrence("D:/cae/STS_Sensor_Cover_fem1.fem", cover)]
    rows = "/".join("-30:30" if 6 <= index <= 17 else "" for index in range(24))
    with io.open(os.path.join(workdir, "nx_bolt_scan_faces.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write("pair,primary,secondary,bolt,point,axis,u,half,cell,primary_mm2,"
                 "secondary_mm2,contact_mm2,rows\n"
                 'TC002,STS_Base_Plate,STS_Sensor_Cover,1,"0.000,0.000,-2.000",'
                 '"0.000000,0.000000,1.000000","1.000000,0.000000,0.000000",6.00,'
                 '0.500,36.0,144.0,36.0,%s\n' % rows)
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC002,STS_Base_Plate,STS_Sensor_Cover,M3,0.26,'
              '"0.00,0.00,-2.00","0,0,1;2.000,5.000;5.000,8.000"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        labels = sorted(e.Label for e in groups[0].GetEntities())
        check(labels == [1, 2, 3], "안(1, 2) + 가장자리 한 겹(3), 두 겹째(4) · Rib(5) 는 뺌"
              " (실제 %s)" % labels)


def test_every_journal_is_version_one(workdir):
    print("\n[49] 저널 전체가 버전 0.9.15 (2026-12-03) 이고, 로그 머리 · 요약에 버전이 나온다")
    import glob
    import re as pattern
    found = {}
    for path in sorted(glob.glob(os.path.join(REPO, "journal", "*.py"))):
        with io.open(path, encoding="utf-8") as fh:
            match = pattern.search(r'^VERSION = "([^"]+)"', fh.read(), pattern.M)
        found[os.path.basename(path)] = match.group(1) if match else None
    check(sorted(found) == ["nx_boltscan.py", "nx_create_couplings.py",
                            "nx_radiation_groups.py"] and
          set(found.values()) == {"0.9.15 (2026-12-03)"},
          "journal/ 의 저널 셋과 VERSION (실제 %s)" % found)
    for name in ("bolt_scan", "create_couplings", "radiation_groups"):
        with io.open(os.path.join(ROOT, "config", name + ".json"),
                     encoding="utf-8") as fh:
            check(json.load(fh).get("_VERSION") == "0.9.15 (2026-12-03)",
                  "config/%s.json 의 _VERSION" % name)
    mesh = CAE.MeshCollector("Mesh(1)")
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 5.5, mesh, half=1.0)])]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    check("Group / Thermal Coupling 생성  (버전 0.9.15 (2026-12-03))" in log and
          "  버전 0.9.15 (2026-12-03)" in log.split("요약")[-1], "머리 · 요약에 버전")


def test_outline_is_skipped_where_one_side_has_nothing_inside(workdir):
    print("\n[42] 볼트 둘레에 요소는 있는데 윤곽 안에 하나도 없는 쪽이 있으면 그 볼트는"
          " 윤곽을 안 쓴다 - 한쪽만 걸러 두 그룹이 안 포개지던 것 (TC001)")
    mesh = CAE.MeshCollector("Mesh(1)")
    barrel = [element_at(1, 4.5, 0.0, 3.0, mesh, half=0.5)]      # 설계 윤곽 밖
    cover = [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0),
             element_at(2, 4.5, 0.0, 3.0, mesh, half=0.5)]
    occurrences = [fem_occurrence("D:/cae/STS_Lens_Barrel_fem1.fem", barrel),
                   fem_occurrence("D:/cae/STS_Sensor_Cover_fem1.fem", cover)]
    rows = "/".join("-20:20" if 8 <= index <= 15 else "" for index in range(24))
    with io.open(os.path.join(workdir, "nx_bolt_scan_faces.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write("pair,primary,secondary,bolt,point,axis,u,half,cell,primary_mm2,"
                 "secondary_mm2,contact_mm2,rows\n"
                 'TC001,STS_Lens_Barrel,STS_Sensor_Cover,1,"0.000,0.000,-2.000",'
                 '"0.000000,0.000000,1.000000","0.000000,1.000000,0.000000",6.00,'
                 '0.500,16.0,144.0,16.0,%s\n' % rows)
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,STS_Lens_Barrel,STS_Sensor_Cover,M3,0.26,'
              '"0.00,0.00,-2.00","0,0,1;2.000,5.000;5.000,8.000"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    check("볼트 1 곳은 한쪽 요소가 맞닿은 면 윤곽 안에 하나도 없어 윤곽을 쓰지 않음"
          in log, "알림")
    check("서로 겹치는 요소가 없어" not in log, "두 그룹이 포개진다")
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        check(sorted(e.Label for e in groups[1].GetEntities()) == [2],
              "덮개는 배럴과 포개진 요소만")


def test_island_outline_kept_when_partner_mesh_is_coarse(workdir):
    print("\n[53] 섬 (보스) 윗면으로 조인 볼트: 상대 판의 요소가 굵어 윤곽 안에 하나도 없어도 섬"
          " 쪽은 윤곽으로 거른다 - 섬 옆 요소가 들어오던 것 (TC016). 굵은 요소는 윤곽에 걸친"
          " 것만 (3.4)")
    housing_mesh, cover_mesh = CAE.MeshCollector("Housing"), CAE.MeshCollector("Cover")
    island = [element_at(1, -1.0, 0.0, 3.0, housing_mesh, half=1.0),
              element_at(2, 1.0, 0.0, 3.0, housing_mesh, half=1.0)]
    # 섬 옆 (같은 FEM, 같은 높이 - 섬과 절점을 같이 쓰지 않음)
    beside = [element_at(3, 5.5, 0.0, 3.0, housing_mesh, half=1.5),
              element_at(4, -5.5, 0.0, 3.0, housing_mesh, half=1.5)]
    # 상대 판: 굵은 요소 둘 - 중심이 섬 밖이고 섬에 조금만 걸침
    cover = [element_at(1, 5.0, 0.0, 3.5, cover_mesh, half=4.0),
             element_at(2, -5.0, 0.0, 3.5, cover_mesh, half=4.0)]
    occurrences = [fem_occurrence("D:/cae/Housing_fem1.fem", island + beside),
                   fem_occurrence("D:/cae/Cover_fem1.fem", cover)]
    rows = "/".join("-20:20" if 8 <= index <= 15 else "" for index in range(24))
    with io.open(os.path.join(workdir, "nx_bolt_scan_faces.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write("pair,primary,secondary,bolt,point,axis,u,half,cell,primary_mm2,"
                 "secondary_mm2,contact_mm2,rows\n"
                 'TC001,Housing,Cover,1,"0.000,0.000,-2.000",'
                 '"0.000000,0.000000,1.000000","0.000000,1.000000,0.000000",6.00,'
                 '0.500,16.0,144.0,16.0,%s\n' % rows)
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,Housing,Cover,M3,0.26,'
              '"0.00,0.00,-2.00","0,0,1;2.000,5.000;5.000,8.000"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    names = sorted(groups)
    check(len(names) == 2, "그룹 둘 (실제 %s)" % names)
    if len(names) == 2:
        housing = [group for name, group in groups.items() if "s]" not in name][0]
        check(sorted(e.Label for e in housing.GetEntities()) == [1, 2],
              "섬 쪽은 섬 위 요소 1 · 2 만 - 섬 옆 3 · 4 는 빠짐 (실제 %s)"
              % sorted(e.Label for e in housing.GetEntities()))
    check("볼트별 윤곽 (Primary / Secondary 요소): #1 안 2 / 걸침 2" in log
          and "[주의]" not in log and "서로 겹치는 요소가 없어" not in log,
          "굵은 쪽은 윤곽에 걸친 요소로 거르고 볼트별 줄에 '걸침', 두 그룹은 포개짐 (실제 %s)"
          % [line for line in log.splitlines() if "윤곽" in line][:3])


def test_island_side_does_not_spill_when_partner_only_touches(workdir):
    print("\n[55] 섬 (보스) 위 볼트: 상대 쪽 요소가 굵어 윤곽 안에 든 것은 없고 윤곽에 걸치기만"
          " 하며 섬 쪽 요소와 포개지지도 않을 때 - 전에는 그 볼트의 윤곽을 양쪽 다 안 써 섬 밖까지"
          " 잡혔다 (TC009). 이제 굵은 쪽은 걸친 요소, 섬 쪽은 섬 위 요소 + 가장자리 한 겹만 (3.4)")
    bracket_mesh, base_mesh = CAE.MeshCollector("Bracket"), CAE.MeshCollector("Base")
    # 브래킷 (평평): 섬 위 (x ±1) 와 섬 밖 (x ±3, ±5)
    bracket = [element_at(label, x, 0.0, 3.0, bracket_mesh, half=1.0)
               for label, x in ((1, -1.0), (2, 1.0), (3, -3.0), (4, 3.0), (5, -5.0),
                                (6, 5.0))]
    # 받침 (섬을 지운 평평한 판, 굵은 요소 하나): y 1~11 - 섬 (y -2~2) 에 걸치기만
    base = [element_at(1, 0.0, 6.0, 3.5, base_mesh, half=5.0)]
    occurrences = [fem_occurrence("D:/cae/PCB_Bracket_fem1.fem", bracket),
                   fem_occurrence("D:/cae/Base_Plate_fem1.fem", base)]
    rows = "/".join("-20:20" if 8 <= index <= 15 else "" for index in range(24))
    with io.open(os.path.join(workdir, "nx_bolt_scan_faces.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write("pair,primary,secondary,bolt,point,axis,u,half,cell,primary_mm2,"
                 "secondary_mm2,contact_mm2,rows\n"
                 'TC009,PCB_Bracket,Base_Plate,1,"0.000,0.000,-2.000",'
                 '"0.000000,0.000000,1.000000","0.000000,1.000000,0.000000",6.00,'
                 '0.500,16.0,144.0,16.0,%s\n' % rows)
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC009,PCB_Bracket,Base_Plate,M3,0.26,'
              '"0.00,0.00,-2.00","0,0,1;2.000,5.000;5.000,8.000"\n')
    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "primary_rule": "scan"})
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    bracket_group = [group for name, group in groups.items() if "s]" not in name]
    check(len(groups) == 2 and bracket_group
          and sorted(e.Label for e in bracket_group[0].GetEntities()) == [1, 2, 3, 4],
          "브래킷은 섬 위 1 · 2 + 가장자리 한 겹 3 · 4 - 두 겹째 5 · 6 은 빠짐 (3.3 은 1~6) (실제 %s)"
          % dict((name, sorted(e.Label for e in group.GetEntities()))
                 for name, group in groups.items()))
    check("볼트별 윤곽 (Primary / Secondary 요소): #1 안 4 / 걸침 1" in log
          and "윤곽을 쓰지 않음" not in log,
          "볼트별 줄: 섬 쪽 '안', 굵은 쪽 '걸침' (실제 %s)"
          % [line for line in log.splitlines() if "윤곽" in line][:3])


def test_bond_left_out_when_fem_layers_are_apart(workdir):
    print("\n[54] 본딩: 설계 (.prt) 에서는 맞닿았지만 FEM 에서는 코팅 쉘 두 층이 2mm 떨어진 쌍"
          " (부품 높이가 FEM 에서 다름 - TC030 DCDC_Converter <-> Base_Plate) 은 본딩하지 않는다."
          " 중립면 쉘이 두께의 반씩 떨어진 것은 그대로 (3.4)")
    lower, label = bond_grid(1, CAE.MeshCollector("sc_mesh(1)"), (0.0, 40.0), 3.0)
    upper, label = bond_grid(label, CAE.MeshCollector("sc_mesh(1)"), (0.0, 40.0), 5.0)
    with io.open(os.path.join(workdir, "nx_bolt_scan_contacts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(bond_contacts())
    occurrences = [fem_occurrence("D:/cae/C_Bracket_fem1.fem", lower),
                   fem_occurrence("D:/cae/A_Panel_fem1.fem", upper)]
    sim, log = run_with(workdir, occurrences, BOND_JOINTS)
    check(len(list(sim.CaeGroups)) == 0 and not sim.Simulation.committed,
          "그룹 · 커플링을 만들지 않음 (실제 %s)" % [group.Name for group in sim.CaeGroups])
    check("[건너뜀] 설계 (.prt) 에서는 맞닿았지만 (틈 0.00 mm) FEM 에서는 고른 두 층이 떨어짐"
          " - 두께로 설명되지 않는 틈 2.00 mm > bond_fem_max_gap 1.0 mm" in log
          and "FEM 에서 떨어져 본딩하지 않은 쌍 1: TC002 2.00mm" in log,
          "로그에 건너뛴 까닭 · 요약 (실제 %s)"
          % [line for line in log.splitlines() if "건너뜀" in line or "떨어져" in line][:2])
    sim, log = run_with(workdir, occurrences, BOND_JOINTS, {"bond_fem_max_gap": 0})
    check(len(list(sim.CaeGroups)) == 2 and len(sim.Simulation.committed) == 1,
          "bond_fem_max_gap 0 이면 예전처럼 본딩")


def test_pair_groups_keep_only_overlapping_elements(workdir):
    print("\n[17] 짝 그룹은 볼트 축 방향으로 서로 겹치는 요소만")
    mesh = CAE.MeshCollector("Mesh(1)")
    # 작은 브래킷(x -2~2) 이 큰 판 위에. 판의 요소 중 브래킷 밖(x=5)은 빼야 한다.
    bracket = [element_at(1, -1.0, 0.0, 3.0, mesh, half=1.0),
               element_at(2, 1.0, 0.0, 3.0, mesh, half=1.0)]
    panel = [element_at(1, -1.0, 0.0, 5.5, mesh, half=1.0),
             element_at(2, 1.0, 0.0, 5.5, mesh, half=1.0),
             element_at(3, 5.0, 0.0, 5.5, mesh, half=1.0)]     # 브래킷 밖
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", panel)]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        second = sorted(e.Label for e in groups[1].GetEntities())
        check(second == [1, 2], "판은 브래킷과 겹치는 요소만 (실제 %s)" % second)
    check("상대와 겹치지 않는 요소를 뺌: Primary 0, Secondary 1" in log, "뺀 수를 알림")

    check("이름이 같은 그룹이 이미 있어" not in log, "처음에는 경고 없음")
    sim, log = run_with(workdir, occurrences, AXIS_JOINT,
                        {"radius": 7.5, "overlap_only": False})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        check(len(groups[1].GetEntities()) == 3, "overlap_only 를 끄면 예전처럼")


def test_existing_groups_are_reported(workdir):
    print("\n[19] 이름이 같은 그룹이 이미 있으면 새로 고르지 않았다고 크게 알린다")
    mesh = CAE.MeshCollector("Mesh(1)")
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 5.5, mesh, half=1.0)])]
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    load = load_journal()
    builder = sim.CaeGroups.CreateGroupBuilder(None)
    builder.Name = "[TC001]_Bracket"
    builder.Commit()
    with io.open(os.path.join(workdir, "nx_bolt_scan_joints.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(AXIS_JOINT)
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": False, "radius": 7.5, "run_scan": False,
                             "joints_path":
                             os.path.join(workdir, "nx_bolt_scan_joints.csv")}))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load.main()
    log = "\n".join(session.ListingWindow.lines)
    check("이름이 같은 그룹이 이미 있어 1 개는 **새로 고르지 않고" in log,
          "예전 그룹을 그대로 썼다고 경고")


def stub_scan(workdir, body):
    """nx_boltscan.py 대신 쓸 작은 스캔. body 는 main() 안에서 할 일."""
    path = os.path.join(workdir, "stub_scan.py")
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write("# -*- coding: utf-8 -*-\nimport io, os\n\n"
                 "def main():\n" + "".join("    %s\n" % line
                                           for line in body.splitlines()))
    return path


def run_in_one_go(workdir, scan_body, old_joints=None):
    """스캔부터 생성까지 한 번에 (run_scan 켬)."""
    mesh = CAE.MeshCollector("Mesh(1)")
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem",
                                  [element_at(1, 0.0, 0.0, 5.5, mesh, half=1.0)])]
    sim = SimPart(os.path.join(workdir, "model.sim"), occurrences,
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    csv_path = os.path.join(workdir, "nx_bolt_scan_joints.csv")
    if old_joints is not None:
        with io.open(csv_path, "w", encoding="utf-8-sig") as fh:
            fh.write(old_joints)
        os.utime(csv_path, (1000000000, 1000000000))       # 예전에 만든 것
    scan = stub_scan(workdir, scan_body.replace("CSV", repr(csv_path)))
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": False, "radius": 7.5, "run_scan": True,
                             "scan_path": scan}))
    NXOpen.Session._instance = None
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim], work_is_prt=False)
    load_journal().main()
    return sim, "\n".join(session.ListingWindow.lines)


def test_one_journal_scans_then_creates(workdir):
    print("\n[20] nx_create_couplings.py 하나로: 볼트 스캔 -> 그룹 · 커플링")
    body = ("with io.open(CSV, 'w', encoding='utf-8-sig') as fh:\n"
            "    fh.write(%r)" % AXIS_JOINT)
    sim, log = run_in_one_go(workdir, body)
    check("1 단계: 볼트 스캔" in log and "2 단계: 그룹 / Thermal Coupling" in log,
          "스캔을 먼저 돌리고 이어서 만든다고 알림")
    check(len(list(sim.CaeGroups)) == 2 and len(sim.Simulation.committed) == 1,
          "방금 만든 조인트 목록으로 그룹 2개, 커플링 1개")
    check(re.search(r"  시간: 볼트 스캔 [0-9.]+ 초, 요소 읽기 \(2 개\) [0-9.]+ 초,"
                    r" 요소 고르기 \(조인트 1\) [0-9.]+ 초, 그룹 · 커플링 만들기 \(1 개\)"
                    r" [0-9.]+ 초 \(전체 [0-9.]+ 초\)", log) is not None,
          "요약에 단계별 시간")


def test_failed_scan_does_not_use_old_joints(workdir):
    print("\n[21] 스캔이 실패하면 예전 조인트 목록으로 만들지 않는다")
    sim, log = run_in_one_go(workdir, "raise RuntimeError('assembly not found')",
                             old_joints=AXIS_JOINT)
    check("볼트 스캔이 실패했습니다: assembly not found" in log, "실패를 알림")
    check(len(list(sim.CaeGroups)) == 0, "아무것도 만들지 않음")


def test_scan_without_new_joints_stops(workdir):
    print("\n[22] 스캔이 조인트 목록을 새로 쓰지 않으면 (멈춤 등) 예전 목록을 쓰지 않는다")
    sim, log = run_in_one_go(workdir, "pass", old_joints=AXIS_JOINT)
    check("볼트 스캔이 조인트 목록을 새로 만들지 못했습니다" in log, "알림")
    check(len(list(sim.CaeGroups)) == 0, "아무것도 만들지 않음")


def test_real_scan_runs_inside(workdir):
    print("\n[23] 진짜 nx_boltscan.py 를 불러 돌리고, 방금 만든 조인트 목록을 읽는다")
    import nx_bolt_tests as harness
    components = [harness.plate("Panel_A", 0.0, 3.0),
                  harness.plate("Panel_B", 3.0, 8.0),
                  harness.bolt("BOLT_M3X10", 0.0, 0.0)]
    harness.drill(components)
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir, "sweep": False,
                             "joint_method": "A"}))
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": True, "run_scan": True,
                             "scan_path": os.path.join(REPO, "journal",
                                                       "nx_boltscan.py")}))
    session, part = harness.make_session(workdir, components)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    check("[요약]" in log, "볼트 스캔의 결과가 같은 창에 나옴")
    check("조인트 : %s (1 행" % os.path.join(workdir, "nx_bolt_scan_joints.csv")
          in log, "스캔이 방금 쓴 조인트 목록(1 행)을 읽음")
    check(re.search(r"  시간    : 부품 · 볼트 읽기 [0-9.]+ 초, 면 읽기 \(\d+ 개\) [0-9.]+ 초,"
                    r" 볼트 판정 \(1 개\)", log) is not None,
          "스캔 [결과 파일] 에 단계별 시간")


def test_group_names_are_short_fem_names(workdir):
    print("\n[24] 그룹 이름은 그 그룹 요소의 FEM 짧은 이름: [TC001]_DCDC, [TC001s]_Body")
    journal = load_journal()
    check(journal.short_name("DCDC_Converter_2850_G#32") == "DCDC", "DCDC_Converter_2850_G#32 -> DCDC")
    check(journal.short_name("Body") == "Body", "Body -> Body")
    check(journal.short_name("2430001_Bracket [1.1]") == "Bracket",
          "숫자만인 첫 단어 · 버전 꼬리는 건너뜀")

    mesh = CAE.MeshCollector("Mesh(1)")
    occurrences = [
        fem_occurrence("D:/cae/DCDC_Converter_2850_G_fem1.fem",
                       [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]),
        fem_occurrence("D:/cae/Body_fem1.fem",
                       [element_at(1, 0.0, 0.0, 5.5, mesh, half=1.0)])]
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,DCDC_Converter_2850_G#32,Body/Frame_Left,M3,0.26,'
              '"0.00,0.00,-2.00","0.00000,0.00000,1.00000;2.000,5.000;5.000,10.000"\n')
    sim, log = run_with(workdir, occurrences, joints, {"radius": 7.5})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_DCDC", "[TC001s]_Body"],
          "요소가 나온 FEM 의 짧은 이름 (실제 %s)" % names)
    check([c.Name for c in sim.Simulation.committed] == ["[TC001]_DCDC_Body_0.26WK"],
          "커플링 이름도 짧게")

    sim, log = run_with(workdir, occurrences, joints,
                        {"radius": 7.5, "short_names": False})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_DCDC_Converter_2850_G", "[TC001s]_Body"],
          "short_names 를 끄면 FEM 이름 전체 (#번호만 뗌)")


def test_same_short_name_keeps_long_names(workdir):
    print("\n[25] 짧게 줄여 두 쪽이 같아지면 (다른 FEM) 그 쌍은 긴 이름")
    mesh = CAE.MeshCollector("Mesh(1)")
    occurrences = [
        fem_occurrence("D:/cae/Bracket_Top_fem1.fem",
                       [element_at(1, 0.0, 0.0, 3.0, mesh, half=1.0)]),
        fem_occurrence("D:/cae/Bracket_Side_fem1.fem",
                       [element_at(1, 0.0, 0.0, 5.5, mesh, half=1.0)])]
    joints = ("status,pair,primary,secondary,size,value,coordinates,axes\n"
              '생성대상,TC001,Bracket_Top,Bracket_Side,M3,0.26,'
              '"0.00,0.00,-2.00","0.00000,0.00000,1.00000;2.000,5.000;5.000,10.000"\n')
    sim, log = run_with(workdir, occurrences, joints, {"radius": 7.5})
    names = [group.Name for group in sim.CaeGroups]
    check(names == ["[TC001]_Bracket_Top", "[TC001s]_Bracket_Side"],
          "Bracket 둘로 헷갈리지 않게 (실제 %s)" % names)


def wall_at(label, x, y, z, mesh, half=0.5):
    """볼트 축과 나란한 세로 쉘 요소 (구멍 벽 · 옆면)."""
    nodes = [CAE.FENode(x, y - half, z - half), CAE.FENode(x, y + half, z - half),
             CAE.FENode(x, y + half, z + half), CAE.FENode(x, y - half, z + half)]
    return CAE.Element(label, nodes, mesh, element_type="CQUAD4")


def coated_block(z_low, z_high, mesh):
    """Surface Coating 한 솔리드: 윗면 · 아랫면 · 구멍 벽에 쉘이 다 있다."""
    elements, label = [], 0
    for x in (-3.0, 3.0):                                  # 윗면 · 아랫면
        for z in (z_low, z_high):
            label += 1
            elements.append(element_at(label, x, 0.0, z, mesh, half=1.0))
    for z in (z_low + 0.5, z_high - 0.5):                  # 구멍 벽 (x = 1.7)
        label += 1
        elements.append(wall_at(label, 1.7, 0.0, z, mesh))
    return elements


def test_only_the_touching_faces(workdir):
    print("\n[26] Surface Coating 한 솔리드도 맞닿은 면 하나씩만: A 윗면 - B 아랫면")
    mesh = CAE.MeshCollector("Mesh(1)")
    upper = coated_block(3.0, 8.0, mesh)
    lower = coated_block(0.0, 3.0, mesh)
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", lower),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", upper)]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    groups = list(sim.CaeGroups)
    check(len(groups) == 2, "그룹 2개")
    if len(groups) == 2:
        heights = sorted(set(round(e.GetNodes()[0].Coordinates.Z, 3)
                             for e in groups[0].GetEntities()))
        normals = set(e.GetNodes()[0].Coordinates.X == e.GetNodes()[1].Coordinates.X
                      for e in groups[0].GetEntities())
        check(heights == [3.0] and normals == {False},
              "A(아래 판) 는 윗면(z=3) 요소만 - 아랫면 · 구멍 벽 빠짐 (실제 %s)" % heights)
        heights = sorted(set(round(e.GetNodes()[0].Coordinates.Z, 3)
                             for e in groups[1].GetEntities()))
        check(heights == [3.0], "B(위 판) 는 아랫면(z=3) 요소만 (실제 %s)" % heights)
    check("맞닿은 면이 아닌 요소를 뺌: Primary 4, Secondary 4" in log,
          "쪽마다 뺀 수 (아래 · 옆 면 2 + 구멍 벽 2)")
    check("맞닿은 면이 아니라 뺀 요소 8 개" in log, "요약에 셈")

    sim, log = run_with(workdir, occurrences, AXIS_JOINT,
                        {"radius": 7.5, "contact_face_only": False})
    groups = list(sim.CaeGroups)
    if len(groups) == 2:
        check(len(groups[0].GetEntities()) > 2, "contact_face_only 를 끄면 예전처럼")


def test_no_overlap_keeps_everything_and_warns(workdir):
    print("\n[18] 서로 겹치는 요소가 하나도 없으면 거르지 않고 알린다")
    mesh = CAE.MeshCollector("Mesh(1)")
    bracket = [element_at(1, -3.0, 0.0, 3.0, mesh, half=0.5)]
    panel = [element_at(1, 3.0, 0.0, 5.5, mesh, half=0.5)]
    occurrences = [fem_occurrence("D:/cae/Bracket_A_fem1.fem", bracket),
                   fem_occurrence("D:/cae/Panel_Top_fem1.fem", panel)]
    sim, log = run_with(workdir, occurrences, AXIS_JOINT, {"radius": 7.5})
    check(len(list(sim.CaeGroups)) == 2, "그대로 만듦")
    check("서로 겹치는 요소가 없어 겹침으로 거르지 않았습니다" in log, "알림")


BOND_JOINTS = (
    "status,confidence,pair,primary,secondary,class,size,bolt_count,per_bolt,value,"
    "note,max_gap_mm,coordinates,axes,kind,contact_mm2\n"
    '생성대상,높음,TC002,C_Bracket,A_Panel,BOND,BOND,0,,2.32,'
    '본드 k 0.29 W/mK x 넓이 1600.0 mm2 / 두께 0.2 mm,0.00,"20.00,0.00,3.00",,bond,'
    '1600.0\n'
)


def bond_contacts(first="C_Bracket", second="A_Panel"):
    """C (아래, 3t) 와 A (위, 5t) 가 z=3 에서 x 0~40, y -20~20 으로 맞닿은 설계 접촉면."""
    rows = "/".join(["0:400"] * 80)
    return ("first,second,first_side,second_side,first_mm,second_mm,point,normal,u,"
            "cell,width,gap_mm,area_mm2,pair,rows\n"
            '%s,%s,-1,1,3.000,5.000,"0.000,-20.000,3.000","0.000000,0.000000,1.000000",'
            '"1.000000,0.000000,0.000000",0.500,40.00,0.000,1600.0,TC002,"%s"\n'
            % (first, second, rows))


def bond_grid(start, mesh, x_range, z, step=10.0, y_range=(-20.0, 20.0)):
    """z 높이의 사각 쉘 격자 (step mm). (요소들, 다음 라벨)."""
    items, label = [], start
    x = x_range[0] + step / 2.0
    while x < x_range[1]:
        y = y_range[0] + step / 2.0
        while y < y_range[1]:
            items.append(element_at(label, x, y, z, mesh, half=step / 2.0))
            label += 1
            y += step
        x += step
    return items, label


def test_bonded_contact_becomes_a_coupling(workdir):
    print("\n[50] 본딩 조인트 (볼트 없이 맞닿음): 설계 접촉면 위의 맞닿은 면 요소로 그룹 두 개 +"
          " Bond 커플링 (값 = 스캔이 k A / t 로 계산)")
    # 1) FEM 이 따로 - 중립면 쉘: C (z 1.5, x 0~40), A (z 5.5, x -40~40 - 반만 C 위)
    lower, label = bond_grid(1, CAE.MeshCollector("C_mid"), (0.0, 40.0), 1.5)
    upper, label = bond_grid(label, CAE.MeshCollector("A_mid"), (-40.0, 40.0), 5.5)
    with io.open(os.path.join(workdir, "nx_bolt_scan_contacts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(bond_contacts())
    occurrences = [fem_occurrence("D:/cae/C_Bracket_fem1.fem", lower),
                   fem_occurrence("D:/cae/A_Panel_fem1.fem", upper)]
    sim, log = run_with(workdir, occurrences, BOND_JOINTS)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    names = sorted(groups)
    check(len(names) == 2 and len(sim.Simulation.committed) == 1,
          "그룹 2 개, 커플링 1 개 (실제 %s)" % names)
    members = [set(id(element) for element in groups[name].GetEntities())
               for name in names]
    on_c = set(id(element) for element in lower)
    on_a = set(id(element) for element in upper
               if element.GetNodes()[0].Coordinates.X >= 0.0)
    check(sorted(len(member) for member in members) == [16, 16]
          and on_c in members and on_a in members,
          "C 의 16 개 · A 중 C 위 (x 0~40) 16 개만 - 접촉면 밖 A 요소는 빠짐 (실제 %s)"
          % [len(member) for member in members])
    if sim.Simulation.committed:
        coupling = sim.Simulation.committed[0]
        check(coupling.Name.endswith("_Bond_2.32WK")
              and coupling.property_values["Total Conductance"][1] == "2.32",
              "커플링 이름 ..._Bond_2.32WK, Total Conductance 2.32 (실제 %s)"
              % coupling.Name)
        check(coupling.text_values.get("description") ==
              ["본드 k 0.29 W/mK x 넓이 1600.0 mm2 / 두께 0.2 mm"],
              "설명에 본드 k · 넓이 · 두께 (실제 %s)" % coupling.text_values.get("description"))
    check("    설계 접촉 위치: (20.0, 0.0, 3.0) 평면 1600 mm2" in log,
          "로그에 설계 접촉 위치 (3.5) (실제 %s)"
          % [line for line in log.splitlines() if "접촉 위치" in line][:1])
    check("(본딩, 2.32 W/K, 맞닿은 넓이 1600.0 mm2)" in log
          and "설계 접촉면 (본딩) 2" in log and "본딩 조인트 (볼트 없이 맞닿음): 1 행, 계획 1" in log,
          "로그에 본딩 조인트 · 고른 방법 · 요약")
    # 설계에서는 맞닿았지만 (틈 0) FEM 중립면은 두께의 반씩 떨어져 4mm (1.5 + 2.5)
    check("설계: 틈 0.00 mm, 두께" in log and "(두 층 사이 4.00 mm)" in log,
          "로그에 설계 틈 · 두께와 FEM 에서 고른 두 층 사이 거리 (실제 %s)"
          % [line for line in log.splitlines() if "설계: 틈" in line])

    # 2) 한 FEM 안의 두 부품을 Surface Coating - 맞닿은 면의 코팅이 같은 자리 (z=3) 에
    #    겹친다. 메시 (부품마다 따로) 의 평균 높이로 가른다.
    mesh_c, mesh_a = CAE.MeshCollector("Coat_C"), CAE.MeshCollector("Coat_A")
    items, label = bond_grid(1, mesh_c, (0.0, 40.0), 3.0)      # C 윗면 (맞닿음)
    c_top = list(items)
    more, label = bond_grid(label, mesh_c, (0.0, 40.0), 0.0)    # C 아랫면
    items += more
    a_bottom, label = bond_grid(label, mesh_a, (0.0, 40.0), 3.0)  # A 아랫면 (맞닿음)
    items += a_bottom
    more, label = bond_grid(label, mesh_a, (0.0, 40.0), 8.0)    # A 윗면
    items += more
    with io.open(os.path.join(workdir, "nx_bolt_scan_contacts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(bond_contacts("Assy/C_Bracket", "Assy/A_Panel"))
    joints = BOND_JOINTS.replace("C_Bracket,A_Panel", "Assy/C_Bracket,Assy/A_Panel")
    sim, log = run_with(workdir, [fem_occurrence("D:/cae/Assy_fem1.fem", items)],
                        joints)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    members = [set(id(element) for element in groups[name].GetEntities())
               for name in sorted(groups)]
    check(len(members) == 2 and set(id(element) for element in c_top) in members
          and set(id(element) for element in a_bottom) in members,
          "한 FEM: 맞닿은 면의 코팅 C 윗면 16 · A 아랫면 16 을 메시로 갈라 한쪽씩 (실제 %s)"
          % [len(member) for member in members])
    check("양쪽에 걸린 요소: 메시로 가름 32, 못 갈라 뺌 0" in log, "가른 수를 알림")

    # 3) 접촉면 파일이 없으면 만들지 않고 알린다
    os.remove(os.path.join(workdir, "nx_bolt_scan_contacts.csv"))
    sim, log = run_with(workdir, occurrences, BOND_JOINTS)
    check(len(list(sim.CaeGroups)) == 0 and "설계 접촉면을 못 찾음" in log,
          "설계 접촉면이 없으면 만들지 않음")



CYLINDER_BOND_JOINTS = (
    "status,confidence,pair,primary,secondary,class,size,bolt_count,per_bolt,value,"
    "note,max_gap_mm,coordinates,axes,kind,contact_mm2\n"
    '생성대상,높음,TC002,Pin,Block,BOND,BOND,0,,0.4555,'
    '본드 k 0.29 W/mK x 넓이 314.2 mm2 / 두께 0.2 mm (원통 접촉면 1 곳),0.00,'
    '"30.00,-5.00,10.00",,bond,314.2\n'
)


def cylinder_bond_contacts(first="Pin", second="Block", sides=("-1", "1")):
    """핀 (반지름 5, 축 x 30 y 0 의 +Z) 이 블록 구멍에 z 5~15 로 한 바퀴 맞닿은 설계 접촉면."""
    rows = "/".join(["0:315"] * 20)
    return ("first,second,first_side,second_side,first_mm,second_mm,point,normal,u,"
            "cell,width,gap_mm,area_mm2,pair,shape,radius,rows\n"
            '%s,%s,%s,%s,,,"30.000,0.000,5.000","0.000000,0.000000,1.000000",'
            '"1.000000,0.000000,0.000000",0.500,31.50,0.000,314.2,TC002,cylinder,5.000,'
            '"%s"\n' % (first, second, sides[0], sides[1], rows))


def ring_shells(start, mesh, radius, z_range, center=(30.0, 0.0), count=12, step=5.0):
    """축 (center, +Z) 둘레 반지름 radius 의 쉘 (둘레 count 등분 x 높이 step)."""
    items, label = [], start
    z = z_range[0]
    while z < z_range[1] - 1e-9:
        for index in range(count):
            angles = (2.0 * math.pi * index / count, 2.0 * math.pi * (index + 1) / count)
            nodes = [CAE.FENode(center[0] + radius * math.cos(angle),
                                center[1] + radius * math.sin(angle), height)
                     for angle, height in ((angles[0], z), (angles[1], z),
                                           (angles[1], z + step), (angles[0], z + step))]
            items.append(CAE.Element(label, nodes, mesh, element_type="CQUAD4"))
            label += 1
        z += step
    return items, label


def disc_shells(start, mesh, z, distance, center=(30.0, 0.0), half=2.0):
    """z 높이, 축에서 distance 떨어진 네 쉘 (끝면 · 윗면)."""
    items, label = [], start
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        items.append(element_at(label, center[0] + dx * distance,
                                center[1] + dy * distance, z, mesh, half=half))
        label += 1
    return items, label


def test_cylinder_bond_becomes_a_coupling(workdir):
    print("\n[52] 원통 본딩 (핀이 구멍에): 원통 접촉면 위의 맞닿은 원통 면 요소로 그룹 두 개 +"
          " Bond 커플링")
    # 1) FEM 이 따로: 핀 (Surface Coating - 옆면 z 0~20, 끝면) · 블록 (구멍 벽 z 5~15, 윗면 ·
    #    아랫면 구멍 둘레, 멀리 옆면)
    pin_mesh, block_mesh = CAE.MeshCollector("Pin_coat"), CAE.MeshCollector("Block_coat")
    pin_side, label = ring_shells(1, pin_mesh, 5.0, (0.0, 20.0))
    caps, label = disc_shells(label, pin_mesh, 0.0, 2.5)
    more, label = disc_shells(label, pin_mesh, 20.0, 2.5)
    pin_items = pin_side + caps + more
    bore, label = ring_shells(label, block_mesh, 5.0, (5.0, 15.0))
    rims, label = disc_shells(label, block_mesh, 15.0, 7.5)
    more, label = disc_shells(label, block_mesh, 5.0, 7.5)
    rims += more
    # 블록 바깥 옆면 (축에서 15) - 반지름 방향이지만 bond_reach (5mm) 밖
    outside = [CAE.Element(label + index, [
        CAE.FENode(15.0, y0, z0), CAE.FENode(15.0, y0 + 5.0, z0),
        CAE.FENode(15.0, y0 + 5.0, z0 + 5.0), CAE.FENode(15.0, y0, z0 + 5.0)],
        block_mesh, element_type="CQUAD4")
        for index, (y0, z0) in enumerate(((-5.0, 5.0), (0.0, 5.0), (-5.0, 10.0),
                                          (0.0, 10.0)))]
    block_items = bore + rims + outside
    with io.open(os.path.join(workdir, "nx_bolt_scan_contacts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(cylinder_bond_contacts())
    occurrences = [fem_occurrence("D:/cae/Pin_fem1.fem", pin_items),
                   fem_occurrence("D:/cae/Block_fem1.fem", block_items)]
    sim, log = run_with(workdir, occurrences, CYLINDER_BOND_JOINTS)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    members = [set(id(element) for element in groups[name].GetEntities())
               for name in sorted(groups)]
    on_pin = set(id(element) for element in pin_side
                 if 5.0 <= element.GetNodes()[0].Coordinates.Z < 15.0)
    on_block = set(id(element) for element in bore)
    check(len(members) == 2 and on_pin in members and on_block in members,
          "핀 옆면 중 z 5~15 의 24 개 · 블록 구멍 벽 24 개만 - 끝면 · 윗면 · 바깥 옆면은 빠짐"
          " (실제 %s)" % [len(member) for member in members])
    if sim.Simulation.committed:
        coupling = sim.Simulation.committed[0]
        check(coupling.Name.endswith("_Bond_0.4555WK")
              and float(coupling.property_values["Total Conductance"][1]) == 0.4555,
              "커플링 ..._Bond_0.4555WK (실제 %s)" % coupling.Name)
    else:
        check(False, "커플링을 만듦")

    # 2) 쪽을 모르는 원통 (sides 0, 0) - 양쪽에서 가장 가까운 층
    with io.open(os.path.join(workdir, "nx_bolt_scan_contacts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(cylinder_bond_contacts(sides=("0", "0")))
    sim, log = run_with(workdir, occurrences, CYLINDER_BOND_JOINTS)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    members = [set(id(element) for element in groups[name].GetEntities())
               for name in sorted(groups)]
    check(len(members) == 2 and on_pin in members and on_block in members,
          "쪽을 몰라도 같은 요소 (실제 %s)" % [len(member) for member in members])

    # 3) 한 FEM 안의 두 부품 (코팅이 원통 면에 겹침) - 메시마다 절점 높이로 가른다: 핀
    #    메시는 끝면이 축 쪽, 블록 메시는 윗면 · 아랫면이 바깥쪽
    with io.open(os.path.join(workdir, "nx_bolt_scan_contacts.csv"), "w",
                 encoding="utf-8-sig") as fh:
        fh.write(cylinder_bond_contacts("Assy/Pin", "Assy/Block"))
    joints = CYLINDER_BOND_JOINTS.replace("Pin,Block", "Assy/Pin,Assy/Block")
    sim, log = run_with(workdir, [fem_occurrence("D:/cae/Assy_fem1.fem",
                                                 pin_items + block_items)], joints)
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    members = [set(id(element) for element in groups[name].GetEntities())
               for name in sorted(groups)]
    check(len(members) == 2 and on_pin in members and on_block in members,
          "한 FEM: 겹친 원통 코팅을 메시로 갈라 핀 24 · 블록 24 (실제 %s)"
          % [len(member) for member in members])
    check("양쪽에 걸린 요소: 메시로 가름 48, 못 갈라 뺌 0" in log,
          "가른 수를 알림 (실제 %s)" % [line for line in log.splitlines()
                                   if "양쪽에 걸린" in line])


def test_scan_then_bond_coupling_in_one_go(workdir):
    print("\n[51] 볼트 없이 맞닿은 두 판: 스캔이 본딩 조인트 (0.29 x 10000mm2 / 0.2mm = 14.5 W/K)"
          " 를 쓰고 곧바로 그룹 · Bond 커플링을 만든다")
    import nx_bolt_tests as harness
    from NXOpen import Assemblies
    components = [harness.plate("Panel_A", 0.0, 3.0), harness.plate("Panel_B", 3.0, 8.0)]
    harness.register_origins(components)
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"output_dir": workdir, "sweep": False}))
    with io.open(os.path.join(workdir, "create_couplings.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps({"dry_run": False, "run_scan": True,
                             "scan_path": os.path.join(REPO, "journal",
                                                       "nx_boltscan.py")}))
    lower, label = bond_grid(1, CAE.MeshCollector("A_mid"), (-50.0, 50.0), 1.5,
                                 y_range=(-50.0, 50.0))
    upper, label = bond_grid(label, CAE.MeshCollector("B_mid"), (-50.0, 50.0), 5.5,
                                 y_range=(-50.0, 50.0))
    sim = SimPart(os.path.join(workdir, "model.sim"),
                  [fem_occurrence("D:/cae/Panel_A_fem1.fem", lower),
                   fem_occurrence("D:/cae/Panel_B_fem1.fem", upper)],
                  CAE.CaeGroups(), CAE.SimSimulation([CAE.SimSolution("S")]))
    NXOpen.Session._instance = None
    design = NXOpen.AssemblyPart(os.path.join(workdir, "design.prt"),
                                 Assemblies.Component("ROOT", children=components))
    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection([sim, design], work_is_prt=False)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    check("본딩 조인트 1 쌍" in log and "TC001  Panel_A" in log,
          "스캔의 조인트 목록에 본딩 조인트")
    groups = dict((group.Name, group) for group in sim.CaeGroups)
    check(sorted(len(groups[name].GetEntities()) for name in groups) == [100, 100],
          "두 판의 요소 100 개씩 (실제 %s)"
          % [(name, len(groups[name].GetEntities())) for name in sorted(groups)])
    committed = sim.Simulation.committed
    check(len(committed) == 1 and committed[0].Name.endswith("_Bond_14.5WK")
          and float(committed[0].property_values["Total Conductance"][1]) == 14.5,
          "Bond 커플링 14.5 W/K - 본드 두께 기본 0.2mm (실제 %s)"
          % [bc.Name for bc in committed])

def summary_window(on=True):
    """(3.15) 시험 동안 창을 요약만 (환경 변수) - 되돌릴 값을 돌려준다."""
    previous = os.environ.get("NX_THERMAL_INFORMATION")
    os.environ["NX_THERMAL_INFORMATION"] = "summary" if on else "full"
    return previous


def restore_window(previous):
    if previous is None:
        os.environ.pop("NX_THERMAL_INFORMATION", None)
    else:
        os.environ["NX_THERMAL_INFORMATION"] = previous


def test_information_window_shows_only_the_summary(workdir):
    print("\n[56] (3.15) NX Information 창에는 요약만, 자세한 것은 .sim 폴더의 로그 파일"
          " (nx_create_couplings_log.txt). 요약 전에 멈추면 끝 줄들도 창에")
    previous = summary_window()
    try:
        session, sim, log = run(workdir, config={"dry_run": False})
        path = os.path.join(workdir, "nx_create_couplings_log.txt")
        detail = io.open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
        check("Group / Thermal Coupling 생성" in log and "\n요약\n" in log
              and "  버전 %s" % load_journal().VERSION in log
              and "  자세한 로그: %s" % path in log
              and "[TC001]" not in log and "2 단계" not in log,
              "창: 머리 줄 · 요약 · 로그 파일 자리만 (조인트 줄 없음) (실제 %s)"
              % [line for line in log.splitlines() if line.strip()][:12])
        check("[TC001] Bracket_A <-> Panel_Top" in detail and "\n요약\n" in detail,
              "로그 파일에 조인트 줄까지 전부")
        session, sim, log = run(workdir, config={"dry_run": False},
                                joints="status,pair,primary,secondary\n")
        check("요약까지 가지 못하고 멈췄습니다" in log and "  자세한 로그: %s" % path in log,
              "요약 전에 멈추면 끝 줄들과 로그 자리 (실제 %s)" % log.splitlines()[-6:])
    finally:
        restore_window(previous)
    session, sim, log = run(workdir, config={"dry_run": False})
    check("[TC001]" in log and "자세한 로그" not in log,
          "information_window full (시험 기본) 이면 예전처럼 창에 다")


def test_couplings_go_into_a_folder(workdir):
    print("\n[57] (3.17) Thermal Coupling 은 Simulation Object Container 의 'Thermal Coupling'"
          " 폴더에 - 없으면 만들고, 있으면 그 폴더, 폴더 API 가 없으면 기본 위치에 두고 [주의] 와"
          " 단서. dry run 은 폴더도 만들지 않음")
    session, sim = build(workdir, config={"dry_run": False})
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    folders = sim.Simulation.LbcFolders
    made = sim.Simulation.committed
    check(len(folders) == 1 and folders[0].Name == "Thermal Coupling" and made
          and made[0].destination_folder is folders[0]
          and folders[0].folder_type == CAE.SimLbcFolder.Type.SimulationObject
          and folders[0].parent is None,
          "기본 폴더 이름 'Thermal Coupling' 을 녹화 저널처럼 만들어 넣음 (LbcFolders.CreateFolder"
          " - SimulationObject, 맨 위)")
    check('  Thermal Coupling 폴더: "Thermal Coupling" - 새로 만듦'
          ' (Simulation.LbcFolders.CreateFolder), 1 개 넣음' in log,
          "요약에 폴더 줄 (실제 %s)" % [line for line in log.splitlines() if "폴더" in line])

    session, sim = build(workdir, config={"dry_run": False})
    existing = sim.Simulation.LbcFolders.CreateFolder(
        "Thermal Coupling", CAE.SimLbcFolder.Type.SimulationObject, None)
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    made = sim.Simulation.committed
    check(len(sim.Simulation.LbcFolders) == 1 and made
          and made[0].destination_folder is existing
          and '"Thermal Coupling" - 있던 폴더, 1 개 넣음' in log,
          "같은 이름 폴더가 있으면 새로 만들지 않고 그 폴더에")

    session, sim = build(workdir, config={"dry_run": False})
    sim.Simulation.LbcFolders.CreateFolder = None      # 폴더를 만드는 API 가 없는 NX
    load_journal().main()
    log = "\n".join(session.ListingWindow.lines)
    made = sim.Simulation.committed
    check(made and made[0].destination_folder is None
          and '  [주의] Thermal Coupling 폴더 "Thermal Coupling" 만들지 못함' in log
          and "폴더 API 단서: Simulation [" in log and "LbcFolders" in log,
          "폴더를 못 만들면 기본 위치에 두고 [주의] 와 단서 (실제 %s)"
          % [line for line in log.splitlines() if "폴더" in line][:2])

    # (3.18) 만들 때 이름을 NX 가 받지 않으면 녹화 그대로 "New Root Folder" 로 만들고 SetName
    session, sim = build(workdir, config={"dry_run": False})
    collection = sim.Simulation.LbcFolders
    plain = CAE.SimLbcFolderCollection.CreateFolder

    def only_default_name(name, folder_type, parent):
        if name != "New Root Folder":
            raise RuntimeError("name must be unique default")
        return plain(collection, name, folder_type, parent)

    collection.CreateFolder = only_default_name
    load_journal().main()
    made = sim.Simulation.committed
    check(len(collection) == 1 and collection[0].Name == "Thermal Coupling" and made
          and made[0].destination_folder is collection[0],
          "녹화처럼 'New Root Folder' 로 만든 뒤 SetName('Thermal Coupling')")

    # 폴더는 만들었는데 builder 가 DestinationFolder 를 받지 않으면 만든 뒤 옮긴다
    session, sim = build(workdir, config={"dry_run": False})
    moved = []

    def refuse(builder, value):
        if value is not None:
            raise RuntimeError("DestinationFolder is read-only")

    CAE.SimBCBuilder.DestinationFolder = property(lambda builder: None, refuse)
    CAE.SimLbcFolder.AddLbcs = lambda folder, objects: moved.extend(objects)
    try:
        load_journal().main()
    finally:
        del CAE.SimBCBuilder.DestinationFolder
        del CAE.SimLbcFolder.AddLbcs
    log = "\n".join(session.ListingWindow.lines)
    check(len(moved) == 1 and moved[0] is sim.Simulation.committed[0]
          and '"Thermal Coupling" - 새로 만듦 (Simulation.LbcFolders.CreateFolder), 1 개 넣음'
          ' (폴더.AddLbcs)' in log,
          "DestinationFolder 를 못 쓰면 만든 뒤 폴더로 옮김 (실제 %s)"
          % [line for line in log.splitlines() if "폴더" in line][:2])

    session, sim = build(workdir)
    load_journal().main()
    check(len(sim.Simulation.LbcFolders) == 0, "dry run 은 폴더를 만들지 않음")


def main():
    tests = [test_couplings_go_into_a_folder,
             test_twin_instances_and_thin_shells_in_a_stack,
             test_bonded_contact_becomes_a_coupling,
             test_cylinder_bond_becomes_a_coupling,
             test_island_outline_kept_when_partner_mesh_is_coarse,
             test_island_side_does_not_spill_when_partner_only_touches,
             test_information_window_shows_only_the_summary,
             test_bond_left_out_when_fem_layers_are_apart,
             test_scan_then_bond_coupling_in_one_go,
             test_touching_but_not_overlapping_elements_are_left_out,
             test_outline_from_the_scan_keeps_the_island,
             test_filled_bolt_hole_elements_stay_in_the_group,
             test_rows_of_one_fem_instance_pair_become_one_coupling,
             test_side_never_reaches_past_its_partner,
             test_fem_files_with_one_name_are_told_apart,
             test_outline_is_skipped_where_one_side_has_nothing_inside,
             test_collectors_in_one_fem_are_told_apart,
             test_rib_midsurface_ringing_the_bolt_wins,
             test_touching_wall_of_a_square_tube,
             test_first_face_the_partner_meets,
             test_outline_keeps_elements_on_the_boss_edge,
             test_outline_keeps_the_ring_next_to_the_boss,
             test_every_journal_is_version_one,
             test_each_side_takes_only_its_own_fem,
             test_solid_elements_are_left_out,
             test_pair_groups_keep_only_overlapping_elements,
             test_no_overlap_keeps_everything_and_warns,
             test_existing_groups_are_reported,
             test_one_journal_scans_then_creates,
             test_failed_scan_does_not_use_old_joints,
             test_scan_without_new_joints_stops,
             test_real_scan_runs_inside,
             test_group_names_are_short_fem_names,
             test_same_short_name_keeps_long_names,
             test_only_the_touching_faces,
             test_mesh_kind_decides_the_dimension,
             test_stack_of_four_one_fem_per_group,
             test_side_without_its_fem_is_not_filled_from_others,
             test_primary_follows_the_rule,
             test_coated_parts_in_one_fem_touching,
             test_rib_face_around_the_bolt_wins,
             test_common_prefix_is_skipped_in_names,
             test_parts_in_one_fem_are_named_by_part,
             test_joints_found_next_to_the_design_part,
             test_newest_joints_file_wins,
             test_two_parts_in_one_fem_split_by_thickness,
             test_dry_run_creates_nothing,
             test_creates_groups_and_coupling,
             test_only_nearby_elements_selected,
             test_group_name_narrows_by_mesh,
             test_description_and_folder,
             test_reports_when_no_joints,
             test_skips_rows_by_status,
             test_low_confidence_rows_are_held_back,
             test_low_confidence_can_be_included,
             test_broken_config_stops_instead_of_dry_running,
             test_bom_config_is_read]
    for test in tests:
        workdir = tempfile.mkdtemp(prefix="create_")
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
