# -*- coding: utf-8 -*-
"""
열모델(FEM) 대조 테스트.

.sim 의 FE 모델마다 원본 설계 부품을 찾아, FEM 이 있는 부품만 조인트의
끝이 되게 한다. FEM 없는 부품은 볼트가 지나가도 끝이 아니라 '사이' 다.

실행:  python3 Coupling/tests/run_fem_tests.py
"""
from __future__ import print_function

import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nx_bolt_tests as harness                 # noqa: E402
from nx_bolt_tests import (NXOpen, Assemblies, plate, bolt,  # noqa: E402
                            read_rows, csv_pairs, read_csv, load_journal)

FAILURES = []


def check(condition, message):
    if condition:
        print("    ok   - %s" % message)
    else:
        print("    FAIL - %s" % message)
        FAILURES.append(message)


# ------------------------------------------------------------ 가짜 열모델
class FemFile(object):
    """부품 하나의 .fem. 원본 설계 파트를 가리킨다 (또는 경로만 안다)."""

    def __init__(self, path, master=None, master_path=None):
        self.FullPath = path
        if master is not None:
            self.MasterCadPart = master
        if master_path is not None:
            self.FullPathForAssociatedCadPart = master_path


class FEModel(object):
    def __init__(self, name, owner):
        self.Name = name
        self.OwningPart = owner


class Occurrence(object):
    """.sim 안의 FEModelOccurrence."""

    def __init__(self, name, model=None):
        self.Name = name
        if model is not None:
            self.FEModel = model


def linked(component):
    """설계 부품을 고리(MasterCadPart)로 가리키는 FE 모델."""
    name = component.DisplayName
    fem = FemFile("/cae/%s_fem1.fem" % name, master=component.Prototype)
    return Occurrence(name + "_fem1", FEModel(name + "_fem1", fem))


def by_path(component):
    """설계 부품을 경로 문자열로만 아는 FE 모델 (설계 파트가 로드 안 됨)."""
    name = component.DisplayName
    fem = FemFile("/cae/%s_fem1.fem" % name, master_path="/design/%s" % name)
    return Occurrence(name + "_fem1", FEModel(name + "_fem1", fem))


def as_in_nx(fem_name, cad_path):
    """
    실제 NX 에서 확인된 고리 그대로:
      occurrence.Prototype -> OwningPart -> FullPathForAssociatedCadPart
    이름은 JournalIdentifier("FEModelOccurrence[n]") 뿐이다.
    """
    fem = FemFile("/cae/%s" % fem_name, master_path=cad_path)
    occurrence = Occurrence(None)
    del occurrence.Name
    occurrence.JournalIdentifier = "FEModelOccurrence[%d]" % (id(fem) % 97)
    occurrence.Prototype = FEModel(None, fem)
    return occurrence


def by_name(label):
    """고리가 없고 이름만 있는 FE 모델."""
    return Occurrence(label)


def run(workdir, components, occurrences, config=None, with_sim=True):
    """설계 어셈블리와, 그것을 가리키는 .sim 을 함께 연다."""
    harness.drill(components)
    NXOpen.Session._instance = None
    root = Assemblies.Component("ROOT", children=components)
    design = NXOpen.AssemblyPart(os.path.join(workdir, "design.prt"), root)

    parts = [design]
    if with_sim:
        afem = NXOpen.AssemblyPart(os.path.join(workdir, "model.afm"), None)
        afem.MasterPart = design
        sim = NXOpen.AssemblyPart(os.path.join(workdir, "model.sim"), None)
        sim.FemPart = afem
        sim.FEModelOccurrences = list(occurrences)
        parts = [sim, afem, design]

    session = NXOpen.Session.GetSession()
    session.Parts = NXOpen.PartCollection(parts)

    settings = {"output_dir": workdir, "sweep": False}
    settings.update(config or {})
    config_dir = os.path.join(workdir, "config")
    os.makedirs(config_dir, exist_ok=True)
    with io.open(os.path.join(config_dir, "bolt_scan.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(settings, ensure_ascii=False))
    os.environ["NX_SST_CONFIG_DIR"] = config_dir

    load_journal().main()
    return "\n".join(session.ListingWindow.lines)


def stack():
    """A, C, B 가 쌓여 있고 볼트 하나가 셋을 관통한다."""
    a = plate("Panel_A", 0.0, 3.0)
    c = plate("Spacer_C", 3.0, 6.0)
    b = plate("Panel_B", 6.0, 10.0)
    return a, c, b, bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0, z_high=12.0)


# ------------------------------------------------------------ 테스트
def test_part_without_fem_is_passed_through(workdir):
    print("\n[1] FEM 없는 부품은 건너뛰어 A-B 로 잇는다 (A-C-B)")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw], [linked(a), linked(b)])

    check("[0] 열모델(FEM) 과 대조" in log, "대조 절이 나옴")
    check("고리로 2, 파일 이름으로 0, 이름 앞부분으로 0, 못 찾음 0" in log, "둘 다 고리로 연결")
    check("FEM 있음 2, 없음 1" in log, "구조 부품을 나눔")
    check("Spacer_C" in log.split("[0]")[1].split("[1]")[0], "건너뛰는 부품을 알려줌")

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(pairs == set([("Panel_A", "Panel_B")]), "A-B 하나만 조인트")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    if rows:
        check(rows[0]["through"] == "Spacer_C", "무엇을 거쳤는지 남김")
        check(rows[0]["status"] == "생성대상", "양쪽 다 FEM 이라 생성대상")
        check(rows[0]["confidence"] == "보통", "거친 부품 저항이 빠져 보통")
        check("그 저항은 안 넣음" in rows[0]["why"], "이유를 말해 줌")
        check(abs(float(rows[0]["value"]) - 0.26) < 1e-6,
              "값은 볼트만 (거친 부품 저항은 모름)")


def test_without_filter_the_old_joints_come_back(workdir):
    print("\n[2] 대조를 끄면 예전처럼 A-C, C-B 가 나온다 (비교용)")
    a, c, b, screw = stack()
    run(workdir, [a, c, b, screw], [linked(a), linked(b)],
        config={"fem_filter": False})
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(("Panel_A", "Spacer_C") in pairs and ("Panel_B", "Spacer_C") in pairs,
          "A-C, C-B 가 나오고")
    check(("Panel_A", "Panel_B") not in pairs, "A-B 는 안 나옴 - 대조가 필요한 이유")


def test_connector_screw_makes_no_joint(workdir):
    print("\n[3] 이상화로 빠진 커넥터에 박힌 볼트는 조인트를 안 만든다")
    connector = plate("CONNECTOR_J1", 0.0, 3.0)
    panel = plate("Panel_Top", 3.0, 8.0)
    screw = bolt("BOLT_M2X6", 0.0, 0.0, z_low=-2.0, z_high=6.0)
    log = run(workdir, [connector, panel, screw], [linked(panel)])

    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints and len(joints.splitlines()) > 1 \
        else set()
    check(not pairs, "커넥터-패널 조인트가 없음")
    check("CONNECTOR_J1" in log.split("[0]")[1].split("[1]")[0],
          "커넥터를 건너뛴다고 알려줌")


def test_linked_by_path_string(workdir):
    print("\n[4] 설계 파트가 로드되지 않아도 경로 문자열로 잇는다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw], [by_path(a), by_path(b)])
    check("고리로 2" in log, "경로 문자열로 연결")
    check("FullPathForAssociatedCadPart" in log, "어떤 고리였는지 알려줌")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and ("Panel_A", "Panel_B") in csv_pairs(joints), "A-B 조인트")


def test_linked_by_file_name(workdir):
    print("\n[5] 고리가 없으면 FEM 파일 이름으로 잇는다 (Panel_A_fem1)")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [by_name("Panel_A_fem1"), by_name("Panel_B_fem1_i")])
    check("고리로 0, 파일 이름으로 2" in log, "이름으로 연결")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and ("Panel_A", "Panel_B") in csv_pairs(joints), "A-B 조인트")


def test_half_a_map_is_not_applied(workdir):
    print("\n[6] 대응표가 반도 안 맞으면 거르지 않는다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [linked(a), by_name("MLI_BLANKET"), by_name("RADIATOR_SURF"),
               by_name("HEATER_PATCH")])
    check("못 찾음 3" in log, "못 찾은 FE 모델을 셈")
    check("[적용 안 함]" in log, "적용하지 않았다고 알림")
    check("조용히 사라집니다" in log, "왜 안 하는지 설명함")
    check("MLI_BLANKET" in log, "못 찾은 FE 모델 이름을 보여줌")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(("Panel_A", "Spacer_C") in pairs, "예전처럼 전부 판정")


def test_nothing_links_shows_what_is_readable(workdir):
    print("\n[7] 하나도 못 이으면 FE 모델에서 읽히는 것을 보여준다 (탐침)")
    a, c, b, screw = stack()
    strange = Occurrence("X1")
    strange.OwningFemThing = object()
    strange.ModelReference = object()
    log = run(workdir, [a, c, b, screw], [strange])
    check("FE 모델에서 읽을 수 있는 것 (Occurrence)" in log, "형 이름을 보여줌")
    check("ModelReference" in log and "OwningFemThing" in log,
          "후보가 될 멤버 이름을 보여줌")
    check("이 목록을 알려 주시면" in log, "다음에 무엇을 할지 안내")


def test_extra_fems_do_not_block_when_most_link(workdir):
    print("\n[8] 설계 부품 아닌 FE 모델이 조금 섞여도 적용한다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [linked(a), linked(b), by_name("MLI_BLANKET")])
    check("고리로 2, 파일 이름으로 0, 이름 앞부분으로 0, 못 찾음 1" in log, "하나는 못 찾음")
    check("[적용 안 함]" not in log, "그래도 적용")
    check("MLI_BLANKET" in log, "못 찾은 것은 이름으로 알려줌")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Panel_A", "Panel_B")]),
          "A-B 하나")


def test_fem_of_a_subassembly_covers_its_parts(workdir):
    print("\n[9] 하위 어셈블리 통째 FEM 이면 그 아래 부품이 전부 FEM 소속")
    a = plate("Panel_A", 0.0, 3.0)
    b = plate("Panel_B", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    sub = Assemblies.Component("PANEL_SUBASSY", children=[a, b],
                               prototype=NXOpen.LoadedPart("PANEL_SUBASSY", []))
    log = run(workdir, [sub, screw], [linked(sub)])
    check("FEM 있음 2, 없음 0" in log, "아래 부품 둘 다 FEM 있음")
    check("(하위 어셈블리 - 부품 2 개)" in log.split("[0]")[1].split("[1]")[0],
          "FEM 하나에 부품 둘이라고 보여줌")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and ("PANEL_SUBASSY/Panel_A", "PANEL_SUBASSY/Panel_B")
          in csv_pairs(joints), "FEM이름/부품이름 으로 A-B 조인트")


def test_without_sim_nothing_is_filtered(workdir):
    print("\n[10] .sim 이 없으면 거르지 않고 그렇다고 말한다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw], [], with_sim=False)
    check("로드된 .sim 이 없어" in log, ".sim 이 없다고 알림")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    pairs = csv_pairs(joints) if joints else set()
    check(("Panel_A", "Spacer_C") in pairs, "예전처럼 전부 판정")


def test_link_does_not_leak_through_the_assembly_fem(workdir):
    print("\n[11] 어셈블리 FEM 을 거쳐 남의 부품에 붙지 않는다")
    a, c, b, screw = stack()

    # FE 모델의 OwningPart 는 부품 FEM 이 아니라 어셈블리 FEM(.afm) 이다.
    # 거기서 다시 고리를 따라가면 **다른** 부품의 FEM 에 닿을 수 있다.
    # 그러면 이 FE 모델이 엉뚱한 부품(Panel_A)의 것으로 잘못 붙는다.
    panel_a_fem = FemFile("/cae/Panel_A_fem1.fem", master=a.Prototype)
    afem = FemFile("/cae/ASSY.afm")
    afem.FemPart = panel_a_fem
    stray = Occurrence("HEATER_PLATE_fem1")
    stray.OwningPart = afem
    log = run(workdir, [a, c, b, screw], [stray], config={"fem_filter": True})

    check("고리로 0" in log, "어셈블리 FEM 을 거친 고리는 쓰지 않음")
    check("HEATER_PLATE_fem1" in log.split("못 찾은 FE 모델")[1][:200]
          if "못 찾은 FE 모델" in log else False, "못 찾은 것으로 셈")


def test_real_chain_to_design_part(workdir):
    print("\n[12] 실제 고리: Prototype -> OwningPart -> FullPathForAssociatedCadPart")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("Panel_A_fem1.fem", "D:/design/Panel_A"),
               as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B")])
    check("고리로 2" in log, "둘 다 고리로 연결")
    check("Prototype -> OwningPart -> FullPathForAssociatedCadPart" in log,
          "어느 고리였는지 알려줌")


def test_chain_ends_at_idealized_part(workdir):
    print("\n[13] 고리 끝이 이상화 파트여도 이름에서 원본을 찾는다")
    a, c, b, screw = stack()
    # 실제 모델에서 28 개 중 24 개가 못 이어진 이유로 보이는 경우:
    # 연결된 CAD 가 설계 파트가 아니라 이상화 파트다.
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("Panel_A_fem1.fem", "D:/cae/Panel_A_fem1_i.prt"),
               as_in_nx("Panel_B_fem1.fem", "D:/cae/Panel_B_fem1_i.prt")])
    check("고리로 0, 파일 이름으로 2, 이름 앞부분으로 0, 못 찾음 0" in log, "이름으로 둘 다 맞춤")
    check("Panel_A_fem1.fem -> panel_a" in log, "무엇을 무엇에 맞췄는지 보여줌")
    check("[적용 안 함]" not in log, "적용됨")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Panel_A", "Panel_B")]),
          "A-B 하나")


def test_unmatched_chain_says_what_it_met(workdir):
    print("\n[14] 못 맞추면 고리 끝에서 무엇을 만났는지 보여준다")
    a, c, b, screw = stack()
    # FEM 파일 이름도, 고리 끝의 CAD 이름도 설계 이름과 관계없다
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("TM_03.fem", "D:/cae/TM_PART_03.prt")],
              config={"fem_filter": True})
    check("못 찾음 1" in log, "못 찾은 것으로 셈")
    section = log.split("고리 끝에서 만난 것")[1][:300] \
        if "고리 끝에서 만난 것" in log else ""
    check("TM_03.fem" in section, "FEM 파일 이름을 보여줌")
    check("TM_PART_03.prt" in section, "고리 끝의 파일을 보여줌")
    check("fem_name_suffixes" in log, "어떻게 맞출지 안내")


def test_fem_file_name_alone_is_enough(workdir):
    print("\n[14a] 고리 끝 이름이 달라도 FEM 파일 이름이 원본을 말해 주면 맞춘다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("Panel_A_fem1.fem", "D:/cae/Panel_A_THERMAL.prt"),
               as_in_nx("Panel_B_fem1.fem", "D:/cae/Panel_B_THERMAL.prt")])
    check("파일 이름으로 2" in log, "FEM 파일 이름으로 맞춤")


def test_thermal_only_fem_is_explained(workdir):
    print("\n[14b] 설계에 없는 열해석 전용 FEM 은 무엇을 찾았는지 말한다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("Panel_A_fem1.fem", "D:/design/Panel_A"),
               as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B"),
               as_in_nx("Interface_fem1.fem", "D:/cae/Interface_fem1_i.prt")])
    section = log.split("고리 끝에서 만난 것")[1][:400] \
        if "고리 끝에서 만난 것" in log else ""
    check("설계에 'interface' 인 부품이 없음" in section,
          "FEM 파일 이름으로 무엇을 찾았는지 말함")
    check("femodeloccurrence" not in section.lower().split("만난 파일")[0],
          "occurrence 이름을 부품 이름으로 착각하지 않음")
    check("열해석 전용 FEM 으로 보임" in section, "비슷한 이름이 없으면 그렇게 말함")


def test_contained_name_is_offered_as_hint(workdir):
    print("\n[14c] 이름에 그 말이 들어간 설계 부품은 후보로 보여준다")
    a = plate("Top_Interface_Plate", 0.0, 3.0)
    b = plate("Panel_B", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [a, b, screw],
              [as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B"),
               as_in_nx("Interface_fem1.fem", "D:/cae/Interface_fem1_i.prt")],
              config={"fem_filter": True})
    check("이름에 들어간 것: top_interface_plate" in log, "후보로 보여줌")


def test_answer_sheet_by_fem_name(workdir):
    print("\n[14d] 정답지를 열모델 쪽 이름(FEM 파일)으로 적어도 맞춘다")
    a = plate("2430010_TOP_PLATE", 0.0, 3.0)
    b = plate("2430011_BASE", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [a, b, screw],
              [as_in_nx("TopPlate_fem1.fem", "D:/design/2430010_TOP_PLATE"),
               as_in_nx("Base_fem1.fem", "D:/design/2430011_BASE")],
              config={"known_joints": [["TopPlate", "Base"]]})
    check("찾음 1 / 1" in log, "FEM 이름으로 채점됨")


def test_extra_suffix_from_config(workdir):
    print("\n[15] 떼어 낼 꼬리를 설정에 더하면 맞춘다 (_THERMAL)")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("TM_03.fem", "D:/cae/Panel_A_THERMAL.prt"),
               as_in_nx("TM_04.fem", "D:/cae/Panel_B_THERMAL.prt")],
              config={"fem_name_suffixes": [r"_fem\d*", r"_i", r"_thermal"]})
    check("파일 이름으로 2" in log, "꼬리를 떼고 맞춤")


def test_whole_assembly_fem_is_not_counted_as_missing(workdir):
    print("\n[16] 어셈블리 FEM(.afm) 은 부품이 아니라 셈에서 뺀다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw],
              [as_in_nx("MODEL.afm", "D:/design/design.prt"),
               as_in_nx("Panel_A_fem1.fem", "D:/design/Panel_A"),
               as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B")])
    check("못 찾음 0" in log, "못 찾은 것으로 세지 않음")
    check("부품 FEM 을 묶는 그릇이라 조인트의 끝이 아닙니다: MODEL.afm" in log,
          "왜 뺐는지 알려줌")
    check("[적용 안 함]" not in log, "비율 계산에서도 빠져 적용됨")


def test_prefix_match_for_roughly_same_names(workdir):
    print("\n[16a] 꼬리를 떼면 얼추 같은 이름은 앞부분으로 맞춘다")
    a = plate("OOOO [1.1]", 0.0, 3.0)
    b = plate("Panel_B", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [a, b, screw],
              [as_in_nx("OOOO.fem", "D:/cae/OOOO_i.prt"),
               as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B")])
    check("버전 꼬리만 다른 이름으로 1" in log, "버전 꼬리만 다른 이름으로 맞춤")
    section = log.split("[0]")[1].split("[1]")[0]
    check("OOOO" in section and "oooo [1.1]" in section,
          "FEM 목록에 무엇에 맞췄는지 보여줌")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and ("OOOO", "Panel_B") in csv_pairs(joints),
          "조인트는 FEM 이름(OOOO)으로")


def test_prefix_match_refuses_two_versions(workdir):
    print("\n[16b] 버전만 다른 부품이 둘이면 (구버전·신버전) 새 버전에 붙인다")
    old = plate("OOOO [1.0]", 10.0, 13.0, x=(60.0, 90.0))
    new = plate("OOOO [1.1]", 0.0, 3.0)
    b = plate("Panel_B", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [old, new, b, screw],
              [as_in_nx("OOOO.fem", "D:/cae/OOOO_i.prt"),
               as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B")],
              config={"fem_filter": True})
    check("oooo [1.1]" in log.split("[0]")[1].split("[1]")[0],
          "새 버전 [1.1] 에 붙임")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("OOOO", "Panel_B")]),
          "새 버전의 형상으로 조인트")


def test_prefix_match_refuses_two_unrelated(workdir):
    print("\n[16c] 앞부분만 같은 다른 부품이 둘이면 고르지 않는다")
    first = plate("OOOO_LEFT", 0.0, 3.0)
    second = plate("OOOO_RIGHT", 10.0, 13.0, x=(60.0, 90.0))
    b = plate("Panel_B", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [first, second, b, screw],
              [as_in_nx("OOOO.fem", "D:/cae/OOOO_i.prt"),
               as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B")],
              config={"fem_filter": True})
    check("앞부분이 같은 부품이 여럿" in log, "여럿이라고 알려줌")
    check("구버전이 남아 있으면" in log, "무엇을 하면 되는지 알려줌")


def test_joint_names_are_fem_names(workdir):
    print("\n[16d] 조인트의 끝은 .sim 에서 보이는 FEM 이름으로 부른다")
    a = plate("2430010_TOP_PLATE", 0.0, 3.0)
    b = plate("2430011_BASE", 3.0, 8.0)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [a, b, screw],
              [as_in_nx("TopPlate_fem1.fem", "D:/design/2430010_TOP_PLATE"),
               as_in_nx("Base_fem1.fem", "D:/design/2430011_BASE")])
    section = log.split("[0]")[1].split("[1]")[0]
    check("TopPlate" in section and "2430010_top_plate" in section,
          "[0] 에 FEM -> 설계 부품 목록")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Base", "TopPlate")]),
          "조인트는 FEM 이름으로")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(rows and set([rows[0]["primary_design"], rows[0]["secondary_design"]])
          == set(["2430010_TOP_PLATE", "2430011_BASE"]),
          "설계 이름은 따로 남김")
    joint_section = log.split("[3] 조인트 목록")[1].split("[4]")[0]
    check("설계 이름: " in joint_section, "[3] 에 설계 이름도 보여줌")
    check("2430010_TOP_PLATE" not in joint_section.split("설계 이름")[0],
          "조인트 줄 자체는 FEM 이름")


def test_one_fem_used_by_two_instances(workdir):
    print("\n[16d-2] 같은 FEM 을 두 인스턴스가 쓰면 순번으로 나누고 한 줄로 보여준다")
    left = plate("BRKT_0012", 0.0, 3.0, x=(-50.0, 50.0))
    right = plate("BRKT_0012", 0.0, 3.0, x=(150.0, 250.0))
    panel = plate("PNL_0001", 3.0, 8.0, x=(-50.0, 250.0))
    bolts = [bolt("BOLT_M3X10_1", 0.0, 0.0, z_low=-2.0, z_high=10.0),
             bolt("BOLT_M3X10_2", 200.0, 0.0, z_low=-2.0, z_high=10.0)]
    log = run(workdir, [left, right, panel] + bolts,
              [as_in_nx("Bracket_fem1.fem", "D:/design/BRKT_0012"),
               as_in_nx("Bracket_fem1.fem", "D:/design/BRKT_0012"),
               as_in_nx("Panel_fem1.fem", "D:/design/PNL_0001")])
    section = log.split("[0]")[1].split("[1]")[0]
    check(section.count("brkt_0012") == 1 and "(인스턴스 2 개)" in section,
          "한 줄에 인스턴스 2 개")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Bracket#1", "Panel"),
                                               ("Bracket#2", "Panel")]),
          "인스턴스마다 조인트")


def cover_model(with_old=True):
    """구버전 [1.0] 과 신버전 [1.1] 이 같은 자리에. FEM 은 [1.0] 으로 만들었다."""
    parts = []
    if with_old:
        parts.append(plate("STS_Cover1 [1.0]", 0.0, 3.0))
    parts += [plate("STS_Cover1 [1.1]", 0.0, 3.0),
              plate("Panel", 3.0, 8.0),
              bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)]
    fems = [as_in_nx("STS_Cover1 [1.0].fem", "D:/design/STS_Cover1 [1.0]"),
            as_in_nx("Panel.fem", "D:/design/Panel")]
    return parts, fems


def test_old_version_hands_its_fem_to_the_new(workdir):
    print("\n[16e] FEM 이 구버전 [1.0] 에 이어져 있어도 신버전 [1.1] 형상으로 찾는다")
    parts, fems = cover_model()
    log = run(workdir, parts, fems,
              config={"known_joints": [["STS_Cover1", "Panel"]]})
    check("새 버전으로 옮김 1" in log, "FEM 을 새 버전으로 옮겼다고 알림")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Panel", "STS_Cover1 [1.0]")]),
          "FEM 이름으로 Panel 과 조인트 하나")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(rows and rows[0]["confidence"] == "높음",
          "구버전과 겹쳐도 낮음이 되지 않음 (구버전은 빠짐)")
    check(rows and "[1.1]" in rows[0]["secondary_design"]
          + rows[0]["primary_design"], "형상은 [1.1] 의 것")
    check("찾음 1 / 1" in log, "정답지(꼬리 뗀 이름)로 채점됨")
    check("FEM 없는 부품이" in log, "구버전을 왜 뺐는지 알림")
    check("#1" not in log.split("[3] 조인트 목록")[1].split("[4]")[0],
          "구버전과 순번을 나눠 갖지 않음")


def test_suppressed_old_version_still_links(workdir):
    print("\n[16f] 구버전을 억제해서 설계에 없어도 FEM 을 [1.1] 에 잇는다")
    parts, fems = cover_model(with_old=False)
    log = run(workdir, parts, fems)
    check("버전 꼬리만 다른 이름으로 1" in log, "버전 꼬리만 다른 이름으로 맞춤")
    check("못 찾음 0" in log, "못 찾은 것 없음")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Panel", "STS_Cover1 [1.0]")]),
          "조인트를 찾음")


def test_answer_for_a_part_without_fem_says_so(workdir):
    print("\n[16g] 정답지의 부품이 FEM 없는 부품이면 그렇다고 말한다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw], [linked(a), linked(b)],
              config={"known_joints": [["Panel_A", "Spacer_C"]]})
    check("조인트의 끝이 될 수 없음" in log, "끝이 될 수 없다고 알려줌")
    check("FEM없음" in log.split("[7]")[1] if "[7]" in log else False,
          "왜인지(FEM 없음) 알려줌")


class AfmOccurrence(Occurrence):
    """하위 어셈블리 FEM(.afm) occurrence. GetChildren 으로 부품 FEM 을 준다."""

    def __init__(self, afm_name, cad_path, children):
        Occurrence.__init__(self, None)
        del self.Name
        self.JournalIdentifier = "FEModelOccurrence[%d]" % (id(self) % 97)
        self.Prototype = FEModel(None, FemFile("/cae/%s" % afm_name,
                                               master_path=cad_path))
        self._children = list(children)

    def GetChildren(self):
        return list(self._children)


def sub_assembly_model():
    a = plate("Bracket_A", 0.0, 3.0)
    b = plate("Panel_B", 3.0, 8.0)
    connector = plate("CONN_J9", 8.0, 10.0, x=(150.0, 250.0))
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    sub = Assemblies.Component("PANEL_SUBASSY", children=[a, b, connector],
                               prototype=NXOpen.LoadedPart("PANEL_SUBASSY", []))
    return [sub, screw]


def test_afm_is_never_a_joint_end(workdir):
    print("\n[16h] 하위 어셈블리 FEM(.afm)은 끝이 아니고, 그 안의 부품 FEM 을 쓴다")
    parts = sub_assembly_model()
    children = [as_in_nx("Bracket_A_fem1.fem", "D:/design/Bracket_A"),
                as_in_nx("Panel_B_fem1.fem", "D:/design/Panel_B")]
    top = AfmOccurrence("PANEL_SUBASSY.afm", "D:/design/PANEL_SUBASSY", children)
    log = run(workdir, parts, [top])
    check("하위 2" in log, "하위 occurrence 까지 모음")
    check("그릇이라 조인트의 끝이 아닙니다: PANEL_SUBASSY.afm" in log,
          ".afm 은 끝이 아니라고 알림")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Bracket_A", "Panel_B")]),
          "부품 FEM 이름으로 조인트 (afm 이름 없음)")
    check("PANEL_SUBASSY" not in (joints or ""), "조인트에 afm 이름이 없음")
    check("CONN_J9" in log.split("[0]")[1].split("[1]")[0],
          "afm 안이라도 부품 FEM 이 없는 커넥터는 건너뜀")


def test_afm_without_readable_children_falls_back(workdir):
    print("\n[16i] .afm 의 하위를 못 읽으면 부품 파일 이름으로 끝을 삼는다")
    parts = sub_assembly_model()
    top = AfmOccurrence("PANEL_SUBASSY.afm", "D:/design/PANEL_SUBASSY", [])
    log = run(workdir, parts, [top], config={"fem_filter": True})
    check(".afm 안의 부품 FEM 을 못 읽어" in log, "대비책을 썼다고 알림")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Bracket_A", "Panel_B")]),
          "부품 파일 이름으로 조인트")
    check("PANEL_SUBASSY" not in (joints or ""), "afm 이름은 쓰지 않음")


def test_version_is_read_from_the_design_name(workdir):
    print("\n[16j] 구버전 판단은 FEM 이름이 아니라 설계 부품 이름의 버전으로 한다")
    journal = load_journal()
    # [1.1] 부품인데 FEM 은 [1.0] 때 만들어져 조인트 이름이 "Cover [1.0]"
    live = {"name": "Cover [1.0]", "base_name": "Cover [1.0]",
            "design_name": "Cover [1.1]", "category": "structure"}
    # 같은 자리에 남은 진짜 구버전 부품
    stale = {"name": "Cover [1.1]", "base_name": "Cover [1.1]",
             "design_name": "Cover [1.0]", "category": "structure"}
    bolts = [{"overlaps": [("Cover [1.0]", "Cover [1.1]")]}]
    dropped = journal.superseded_parts(bolts, [live, stale])
    check(list(dropped) == ["Cover [1.1]"], "설계 이름이 [1.0] 인 쪽을 뺌")
    check("Cover [1.1]" in dropped.get("Cover [1.1]", ""),
          "남긴 것의 설계 이름으로 이유를 적음")


def test_evidence_shows_parts_without_fem(workdir):
    print("\n[16k] [근거] 는 FEM 없는 부품과의 이웃도 보여 주고, 건너 이은 조인트도 남긴다")
    a, c, b, screw = stack()
    log = run(workdir, [a, c, b, screw], [linked(a), linked(b)])
    section = log.split("[근거]")[1] if "[근거]" in log else ""
    check("Spacer_C(FEM없음)" in section and "FEM없음 1" in section,
          "형상으로는 이웃하지만 열모델에 없어 안 만든 쌍")
    check("Panel_A" in section and "Panel_B" in section and "조인트 1" in section,
          "FEM 없는 부품을 건너 이은 조인트도 표에 있음")


class AfmFile(object):
    """하위 .afm 파일. 그 안의 부품 FEM 은 이 파일의 FindObject 로만 보인다."""

    def __init__(self, path, cad_path, inside):
        self.FullPath = path
        self.FullPathForAssociatedCadPart = cad_path
        self._inside = list(inside)

    def FindObject(self, identifier):
        index = int(identifier.split("[")[1].rstrip("]"))
        if 1 <= index <= len(self._inside):
            return self._inside[index - 1]
        raise RuntimeError("no such object")


def test_part_fems_inside_a_sub_afm_are_read(workdir):
    print("\n[16l] 하위 .afm 파일 안의 부품 FEM 도 읽는다 (하위 어셈블리 부품이 FEM 없음이 되지 않게)")
    cover = plate("Cover", 0.0, 3.0)
    panel = plate("Panel", 3.0, 8.0)
    connector = plate("CONN_J1", 8.0, 10.0, x=(150.0, 250.0))
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    sub = Assemblies.Component("SUB_ASSY", children=[cover, panel, connector],
                               prototype=NXOpen.LoadedPart("SUB_ASSY", []))
    # .sim 에서는 Panel 의 FEM 과 하위 .afm 만 보인다 (Panel 은 최상위에 놓임)
    afm = AfmFile("/cae/SUB.afm", "D:/design/SUB_ASSY",
                  [as_in_nx("Cover_fem1.fem", "D:/design/Cover")])
    sub_occurrence = Occurrence(None)
    del sub_occurrence.Name
    sub_occurrence.JournalIdentifier = "FEModelOccurrence[2]"
    sub_occurrence.Prototype = FEModel(None, afm)
    log = run(workdir, [sub, screw],
              [as_in_nx("Panel_fem1.fem", "D:/design/Panel"), sub_occurrence])
    check("afm 안 1" in log, ".afm 파일 안에서 부품 FEM 을 읽음")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Cover", "Panel")]),
          "하위 어셈블리 안의 Cover-Panel 조인트")
    check("CONN_J1" in log.split("[0]")[1].split("[1]")[0],
          ".afm 안을 읽었으니 FEM 없는 커넥터는 열모델에 없음")


def test_teamcenter_paths_do_not_collide(workdir):
    print("\n[17] Teamcenter 경로는 리비전만으로 합치지 않는다")
    journal = load_journal()
    check(journal.path_key("@DB/2430010/A") != journal.path_key("@DB/2430011/A"),
          "품번이 다르면 다른 부품")
    check(journal.path_key("@DB/2430010/A") == "2430010/a", "품번/리비전")
    check(journal.path_key("D:\\design\\Panel_A.prt") == "panel_a.prt",
          "윈도 경로는 파일 이름")


def owner_model():
    """
    브래킷 본체를 **하위 어셈블리 .prt 자신의 바디**로 가진 구조 부품.
    자식은 PEM 너트 하나(볼트와 떨어진 곳). 볼트는 Panel_A 와 그 본체를 조인다.
    """
    panel = plate("Panel_A", 0.0, 3.0)
    nut = plate("PEM_NUT_M3", 8.0, 9.0, x=(28.0, 32.0), y=(-2.0, 2.0))
    body = harness.solid("Bracket_ASSY", 3.0, 8.0)
    owner = Assemblies.Component(
        "Bracket_ASSY", position=(NXOpen.Point3d(0.0, 0.0, 5.5),
                                  NXOpen.Matrix3x3()),
        children=[nut], prototype=NXOpen.LoadedPart("Bracket_ASSY", [body]))
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    return panel, owner, nut, screw


def test_sub_assembly_body_with_its_own_fem_is_an_end(workdir):
    print("\n[16m] 자기 바디를 가진 하위 어셈블리는 자기 FEM 이 있으면 끝이 된다")
    panel, owner, nut, screw = owner_model()
    log = run(workdir, [panel, owner, screw], [linked(panel), linked(owner)])
    summary = log.split("[요약]")[-1] if "[요약]" in log else ""
    check("본체 있는 하위 어셈블리 1 (자기 FEM 1, 상위 FEM 0, FEM 없음 0)"
          in summary, "하위 어셈블리 본체를 부품으로 읽음")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Bracket_ASSY", "Panel_A")]),
          "Panel_A - Bracket_ASSY(본체) 조인트")


def test_sub_assembly_body_without_any_fem_is_passed_through(workdir):
    print("\n[16n] 어디에도 FEM 이 없는 하위 어셈블리 본체는 다른 부품처럼 'FEM 없음'")
    panel, owner, nut, screw = owner_model()
    log = run(workdir, [panel, owner, screw], [linked(panel), linked(nut)])
    summary = log.split("[요약]")[-1] if "[요약]" in log else ""
    check("본체 있는 하위 어셈블리 1 (자기 FEM 0, 상위 FEM 0, FEM 없음 1)"
          in summary, "FEM 없음으로 셈")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv") or ""
    check("Bracket_ASSY" not in joints, "그 본체는 조인트의 끝이 아님")


def test_bodies_under_one_parent_fem_belong_to_it(workdir):
    print("\n[16o] A.prt 아래 1 · 2.prt (각각 본체 + 너트) 를 열모델에서는 A.fem"
          " 하나에 넣었다")

    def body_part(name, z_low, z_high, nut_x):
        nut = plate("PEM_%s" % name, z_high, z_high + 1.0,
                    x=(nut_x - 2.0, nut_x + 2.0), y=(-2.0, 2.0))
        return Assemblies.Component(
            name, position=(NXOpen.Point3d(0.0, 0.0, z_low), NXOpen.Matrix3x3()),
            children=[nut], prototype=NXOpen.LoadedPart(
                name, [harness.solid(name, z_low, z_high)]))

    one, two = body_part("Part_1", 0.0, 3.0, 30.0), body_part("Part_2", 3.0, 8.0, 40.0)
    parent = Assemblies.Component("A_ASSY", children=[one, two],
                                  prototype=NXOpen.LoadedPart("A_ASSY", []))
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    log = run(workdir, [parent, screw], [linked(parent)])
    summary = log.split("[요약]")[-1] if "[요약]" in log else ""
    check("본체 있는 하위 어셈블리 2 (자기 FEM 0, 상위 FEM 2, FEM 없음 0)"
          in summary, "두 본체 모두 A.fem 에 속함 (예전엔 둘 다 뺐음)")
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("A_ASSY/Part_1",
                                                "A_ASSY/Part_2")]),
          "A.fem 안의 두 본체 사이 조인트 (FEM이름/부품이름)")


def test_meshed_shim_is_an_end_not_skipped(workdir):
    print("\n[16p] 심이라도 자기 FEM 이 있으면 끝: A-심-B 는 A-심, 심-B 두 조인트")
    a = plate("Panel_A", 0.0, 3.0)
    shim = plate("SHIM_PLATE", 3.0, 5.0)
    b = plate("Panel_B", 5.0, 10.0)
    screw = bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0, z_high=12.0)
    log = run(workdir, [a, shim, b, screw], [linked(a), linked(shim), linked(b)])
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Panel_A", "SHIM_PLATE"),
                                                ("Panel_B", "SHIM_PLATE")]),
          "Panel_A-SHIM_PLATE, SHIM_PLATE-Panel_B (예전엔 Panel_A-Panel_B 하나)")
    summary = log.split("[요약]")[-1] if "[요약]" in log else ""
    check("심·스페이서 중 자기 FEM 이 있어 끝으로 쓴 것 1" in summary, "요약에 알림")

    # 열모델에 없는 심은 예전처럼 건너뛰고 직렬 저항으로
    a = plate("Panel_A", 0.0, 3.0)
    shim = plate("SHIM_PLATE", 3.0, 5.0)
    b = plate("Panel_B", 5.0, 10.0)
    screw = bolt("BOLT_M3X14", 0.0, 0.0, z_low=-2.0, z_high=12.0)
    log = run(workdir, [a, shim, b, screw], [linked(a), linked(b)])
    joints = read_csv(workdir, "nx_bolt_scan_joints.csv")
    check(joints and csv_pairs(joints) == set([("Panel_A", "Panel_B")]),
          "FEM 없는 심은 건너뛰어 Panel_A-Panel_B")


def main():
    tests = [test_part_without_fem_is_passed_through,
             test_without_filter_the_old_joints_come_back,
             test_connector_screw_makes_no_joint,
             test_linked_by_path_string,
             test_linked_by_file_name,
             test_half_a_map_is_not_applied,
             test_nothing_links_shows_what_is_readable,
             test_extra_fems_do_not_block_when_most_link,
             test_fem_of_a_subassembly_covers_its_parts,
             test_without_sim_nothing_is_filtered,
             test_link_does_not_leak_through_the_assembly_fem,
             test_real_chain_to_design_part,
             test_chain_ends_at_idealized_part,
             test_unmatched_chain_says_what_it_met,
             test_fem_file_name_alone_is_enough,
             test_thermal_only_fem_is_explained,
             test_answer_sheet_by_fem_name,
             test_contained_name_is_offered_as_hint,
             test_extra_suffix_from_config,
             test_whole_assembly_fem_is_not_counted_as_missing,
             test_prefix_match_for_roughly_same_names,
             test_prefix_match_refuses_two_versions,
             test_prefix_match_refuses_two_unrelated,
             test_joint_names_are_fem_names,
             test_one_fem_used_by_two_instances,
             test_old_version_hands_its_fem_to_the_new,
             test_suppressed_old_version_still_links,
             test_answer_for_a_part_without_fem_says_so,
             test_afm_is_never_a_joint_end,
             test_afm_without_readable_children_falls_back,
             test_sub_assembly_body_with_its_own_fem_is_an_end,
             test_sub_assembly_body_without_any_fem_is_passed_through,
             test_bodies_under_one_parent_fem_belong_to_it,
             test_meshed_shim_is_an_end_not_skipped,
             test_version_is_read_from_the_design_name,
             test_evidence_shows_parts_without_fem,
             test_part_fems_inside_a_sub_afm_are_read,
             test_teamcenter_paths_do_not_collide]
    for test in tests:
        workdir = tempfile.mkdtemp(prefix="fem_")
        # (3.29) 로그는 저널 폴더에 생기므로 시험에서는 작업 폴더로
        os.environ["NX_THERMAL_LOG_DIR"] = workdir
        try:
            test(workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            os.environ.pop("NX_SST_CONFIG_DIR", None)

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
