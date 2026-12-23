# -*- coding: utf-8 -*-
"""
여러 판정 방식을 한 번에 돌려 비교하는 기능의 테스트.

폐쇄망이라 한 번 왕복에 방식 하나씩 시험할 수가 없다. 그래서 한 번 실행에
여러 방식을 나란히 돌리고, 정답지(known_joints)로 채점해서 가장 나은 것을
고른다. 각 변형이 **자기가 맡은 경우**를 실제로 잡는지를 여기서 확인한다.

실행:  python3 Coupling/tests/run_method_tests.py
"""
from __future__ import print_function

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nx_bolt_tests import (NXOpen, UF, Assemblies, plate, bolt, rect_face,  # noqa
                            ring_shim, run, read_rows, load_journal)

FAILURES = []


def check(condition, message):
    if condition:
        print("    ok   - %s" % message)
    else:
        print("    FAIL - %s" % message)
        FAILURES.append(message)


def pairs_of(workdir):
    """볼트 조인트의 쌍 (본딩 조인트 - kind = bond - 는 빼고)."""
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    return set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows
               if r.get("kind") != "bond")


def bond_pairs_of(workdir):
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    return set(tuple(sorted((r["primary"], r["secondary"]))) for r in rows
               if r.get("kind") == "bond")


def method_rows(workdir):
    return read_rows(workdir, "nx_bolt_scan_methods.csv") or []


def headed_bolt(name, x, y, z_low, z_high, head=2.0):
    """
    머리가 있는 볼트. 머리 쪽(z_high)이 넓고 나사 끝(z_low)이 가늘다.
    어느 쪽이 끝인지 형상으로 알 수 있어야 '받는 면' 을 찾을 수 있다.
    """
    shank = (x - 1.5, x + 1.5), (y - 1.5, y + 1.5)
    crown = (x - 3.0, x + 3.0), (y - 3.0, y + 3.0)
    faces = [rect_face(z_low, *shank), rect_face(z_high - head, *crown),
             rect_face(z_high, *crown)]
    edges = [edge for face in faces for edge in face.GetEdges()]
    body = NXOpen.Body(name, edges=edges, faces=faces)
    UF.BOXES[body.Tag] = (x - 3.0, y - 3.0, z_low, x + 3.0, y + 3.0, z_high)
    body._is_bolt = True
    body._extent = (x - 3.0, x + 3.0, y - 3.0, y + 3.0)
    body._slabs = [(z_low, z_high)]
    return Assemblies.Component(
        name, position=(NXOpen.Point3d(x, y, z_low), NXOpen.Matrix3x3()),
        prototype=NXOpen.LoadedPart(name, [body]))


def five_joints(special=None):
    """
    정답이 다섯 쌍인 모델. 볼트마다 따로 떨어진 두 판을 조인다.
    special(index, lower, upper) 로 그중 한 쌍의 형상을 바꾼다.
    """
    components, known = [], []
    for index in range(5):
        x = index * 200.0
        lower = plate("Lower_%d" % index, 0.0, 3.0, x=(x - 50, x + 50))
        upper = plate("Upper_%d" % index, 3.0, 8.0, x=(x - 50, x + 50))
        screw = bolt("BOLT_M3X10_%d" % index, x, 0.0, z_low=-2.0, z_high=10.0)
        if special:
            special(index, lower, upper)
        components += [lower, upper, screw]
        known.append(["Lower_%d" % index, "Upper_%d" % index])
    return components, known


# ------------------------------------------------------------ 테스트
def test_comparison_without_answer_sheet(workdir):
    print("\n[1] 정답지 없이도 방식마다 결과를 나란히 보여준다")
    components, _ = five_joints()
    session, log = run(workdir, components, config={"sweep": False})
    check("[8] 방식 비교" in log, "비교 절이 나옴")
    for code in ("A 구멍", "B 구멍 넓게", "C 꼭짓점 근접", "D 구멍 + 틈",
                 "E 구멍 + 받는 면", "G 구멍 + 인서트 따로", "F 합의", "P 평면"):
        check(code in log, "%s 가 표에 있음" % code)
    check("known_joints 에 정답지를 넣으시면" in log, "채점하려면 무엇을 할지 안내")
    rows = method_rows(workdir)
    check(len(rows) == 5, "방식 CSV 에 쌍 다섯 개")
    check(rows and all(row["A"] == "O" and row["F"] == "O" for row in rows),
          "A 와 합의가 다섯 쌍을 모두 찾음")
    check("판정 방식 : 구멍" in log, "정답지가 없으면 기본 방식")


def test_wide_radius_catches_insert_holes(workdir):
    print("\n[2] 큰 구멍(인서트)은 넓은 반경(B)이 잡고, 정답지로 B 를 고른다")

    def insert_hole(index, lower, upper):
        if index == 0:
            lower.Prototype.Bodies[0]._hole_radius = 5.5    # M3 기본 반경 4.5 밖

    components, known = five_joints(insert_hole)
    session, log = run(workdir, components,
                       config={"sweep": False, "known_joints": known})
    check("A 구멍" in log and "B 구멍 넓게" in log, "표가 나옴")
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Lower_0", "Upper_0"))
    check(row is not None and row["A"] == "" and row["B"] == "O",
          "A 는 놓치고 B 는 찾음")
    check("B 구멍 넓게 (반경 x3) - 정답지로 채점해서" in log, "[3] 을 B 로 만듦")
    check(("Lower_0", "Upper_0") in pairs_of(workdir), "[3] 에 그 조인트가 있음")
    check("<- 고름" in log, "표에 고른 방식을 표시")


def test_loose_catches_hole_cut_by_another_feature(workdir):
    print("\n[3] 구멍 면이 다른 형상과 만나 꼭짓점이 멀리 있으면")

    def cut_hole(index, lower, upper):
        if index == 1:
            upper.Prototype.Bodies[0]._hole_stray = 9.0

    # 원 모서리 길이를 못 읽는 NX: 꼭짓점만으로는 A 가 놓치고 C 가 잡는다
    import nx_bolt_tests as harness
    harness.CIRCLE_LENGTHS[0] = False
    try:
        components, known = five_joints(cut_hole)
        session, log = run(workdir, components,
                           config={"sweep": False, "known_joints": known})
    finally:
        harness.CIRCLE_LENGTHS[0] = True
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Lower_1", "Upper_1"))
    check(row is not None and row["A"] == "" and row["C"] == "O",
          "(원 길이 없음) A 는 놓치고 C 는 찾음")

    # 원 모서리 길이를 읽는 NX: 원이 축을 두르므로 A 도 찾는다
    components, known = five_joints(cut_hole)
    session, log = run(workdir, components,
                       config={"sweep": False, "known_joints": known})
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Lower_1", "Upper_1"))
    check(row is not None and row["A"] == "O",
          "(원 길이 있음) 원이 축을 두르므로 A 도 찾음")


def test_receiving_face_for_untapped_part(workdir):
    print("\n[4] 받는 쪽에 탭 구멍이 없으면 E 가 맞닿은 면으로 잡는다")
    base = plate("Base", 0.0, 3.0)
    base.Prototype.Bodies[0]._no_holes = True     # 탭 구멍을 모델링 안 함
    components = [base, plate("Bracket", 3.0, 6.0),
                  headed_bolt("BOLT_M3X8", 0.0, 0.0, z_low=1.0, z_high=9.0)]
    session, log = run(workdir, components, config={"sweep": False})
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Base", "Bracket"))
    check(row is not None and row["A"] == "" and row["E"] == "O",
          "A 는 놓치고 E 는 찾음")

    # 같은 부품으로 다시 돌린다. 구멍은 위에서 이미 뚫었으니 또 뚫지 않는다.
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "E"},
                       holes=False)
    joint_rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(joint_rows and "받는 쪽 Base" in joint_rows[0]["why"],
          "면으로 정했다고 이유를 남김")
    check(joint_rows and joint_rows[0]["confidence"] == "보통", "그래서 보통")


def test_receiving_face_needs_to_know_the_tip(workdir):
    print("\n[5] 볼트 끝이 어느 쪽인지 모르면 받는 면을 찾지 않는다")
    base = plate("Base", 0.0, 3.0)
    base.Prototype.Bodies[0]._no_holes = True
    components = [base, plate("Bracket", 3.0, 6.0),
                  bolt("BOLT_M3X8", 0.0, 0.0, z_low=1.0, z_high=9.0)]
    session, log = run(workdir, components, config={"sweep": False})
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    check(("Base", "Bracket") not in rows or rows[("Base", "Bracket")]["E"] == "",
          "머리를 모르는 막대 볼트로는 추측하지 않음")


def test_plane_is_never_picked(workdir):
    print("\n[6] 평면 방식은 점수가 좋아도 고르지 않는다 (비교용)")
    components, known = five_joints()
    session, log = run(workdir, components,
                       config={"sweep": False, "known_joints": known},
                       holes=False)
    check("평면 (예전 방식) - 정답지로 채점해서" not in log, "P 를 고르지 않음")


def test_consensus_can_be_chosen_explicitly(workdir):
    print("\n[7] 합의(F)를 직접 지정할 수 있다")
    components, _ = five_joints()
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "F"})
    check("F 합의 (구멍 계열 과반) - 설정으로 지정" in log, "지정했다고 알림")
    check(len(pairs_of(workdir)) == 5, "다섯 쌍")


def test_too_small_answer_sheet_does_not_steer(workdir):
    print("\n[8] 정답이 너무 적으면 채점만 하고 방식은 바꾸지 않는다")

    def insert_hole(index, lower, upper):
        if index == 0:
            lower.Prototype.Bodies[0]._hole_radius = 5.5

    components, known = five_joints(insert_hole)
    session, log = run(workdir, components,
                       config={"sweep": False, "known_joints": known[:2]})
    check("정답지로 채점해서" not in log, "두 쌍으로는 방식을 바꾸지 않음")
    check("맞음" in log, "채점 표는 나옴")


def insert_model():
    """
    허니콤 패널에 포팅된 부싱. 볼트는 부싱의 구멍(반지름 1.7)을 지나고,
    부싱은 패널의 구멍(반지름 4.0) 안에 박혀 있다. 브래킷이 위에 얹힌다.
    축 방향으로 부싱과 패널이 완전히 겹치지만 **같은 자리의 사본이 아니다.**
    """
    from nx_bolt_tests import hole_face
    panel = plate("Honeycomb_Panel", 0.0, 10.0)
    panel.Prototype.Bodies[0]._hole_radius = 4.0
    bushing = plate("Potted_Bushing", 0.0, 10.0, x=(-4.0, 4.0), y=(-4.0, 4.0))
    outer = hole_face(0.0, 0.0, 0.0, 10.0, radius=4.0)     # 부싱의 바깥 원통
    bushing.Prototype.Bodies[0]._faces.append(outer)
    bushing.Prototype.Bodies[0]._edges.extend(outer.GetEdges())
    bracket = plate("Bracket", 10.0, 13.0)
    screw = bolt("BOLT_M3X12", 0.0, 0.0, z_low=2.0, z_high=15.0)
    return [panel, bushing, bracket, screw]


def test_insert_is_not_a_duplicate(workdir):
    print("\n[9] 패널 구멍에 박힌 부싱은 '겹침' 이 아니다 (반지름이 다르다)")
    session, log = run(workdir, insert_model(), config={"sweep": False})
    check("같은 자리에 두 부품이 있어" not in log, "사본으로 보지 않음")
    check("박힘  : 구멍 안에 박혀 바깥 부품에 합친 쌍 1 - Honeycomb_Panel >"
          " Potted_Bushing" in log, "[요약] 에 합친 쌍을 이름으로")
    check("Honeycomb_Panel             안에 Potted_Bushing" in log
          or ("안에 Potted_Bushing" in log and "Honeycomb_Panel" in log),
          "박힌 부품이라고 알려줌")
    pairs = pairs_of(workdir)
    check(("Bracket", "Honeycomb_Panel") in pairs,
          "브래킷-패널 조인트 (부싱은 패널의 일부)")
    check(not any("Potted_Bushing" in pair for pair in pairs),
          "기본은 부싱을 따로 끝으로 두지 않음")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(rows and all(row["confidence"] != "낮음" for row in rows),
          "겹침 때문에 낮음이 되지 않음")


def test_insert_kept_separate_in_method_g(workdir):
    print("\n[10] G 방식은 박힌 부품을 따로 둔다")
    session, log = run(workdir, insert_model(),
                       config={"sweep": False, "joint_method": "G"})
    pairs = pairs_of(workdir)
    check(("Honeycomb_Panel", "Potted_Bushing") in pairs, "부싱-패널")
    check(("Bracket", "Potted_Bushing") in pairs, "브래킷-부싱")


def joint_rows(workdir):
    return dict((tuple(sorted((row["primary"], row["secondary"]))), row)
                for row in read_rows(workdir, "nx_bolt_scan_joints.csv") or [])


def washer(name, x, z_low, z_high):
    """볼트 머리 밑의 와셔. 원 모서리마다 꼭짓점이 하나씩인 실제 링 모양."""
    return ring_shim(name, z_low, z_high, inner=1.7, outer=3.5, x=x)


def test_washer_only_skips_connector_bolts(workdir):
    print("\n[11] 와셔 있는 볼트만 구조 조인트 - 와셔 없는 커넥터 볼트는 뺀다")
    components = [
        plate("Lower", 0.0, 3.0, x=(-50, 50)),
        plate("Upper", 3.0, 8.0, x=(-50, 50)),
        bolt("BOLT_M3X10_A", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        washer("WASHER_M3_A", 0.0, 8.0, 8.5),
        # 커넥터: 와셔 없이 체결
        plate("CONNECTOR_J1", 0.0, 3.0, x=(150, 250)),
        plate("Chassis", 3.0, 8.0, x=(150, 250)),
        bolt("BOLT_M3X10_B", 200.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    check("볼트 2 개 중 1 개에 와셔가 함께 있음" in log, "와셔 있는 볼트를 셈")
    check("와셔 없는 볼트 1 개는 커넥터 등으로 보고 뺍니다" in log,
          "자동으로 켜졌다고 알림")
    pairs = pairs_of(workdir)
    check(("Lower", "Upper") in pairs, "와셔 있는 조인트는 그대로")
    check(("CONNECTOR_J1", "Chassis") not in pairs, "커넥터 조인트는 뺌")
    check(("CONNECTOR_J1", "Chassis") not in bond_pairs_of(workdir),
          "커넥터는 볼트 (와셔 없음) 로 조였으므로 본딩 조인트도 아님 (실제 %s)"
          % sorted(bond_pairs_of(workdir)))
    check("와셔가 없어 뺀 볼트 1 개" in log, "[4] 에 따로 보여줌")
    check("조인트를 만들지 못한 볼트" not in log,
          "와셔 없어 뺀 것을 실패로 세지 않음")
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("CONNECTOR_J1", "Chassis"))
    check(row is not None and row["N"] == "O" and row["W"] == "",
          "[8] 에서 N 은 찾고 W 는 뺌 (비교할 수 있음)")


def test_washer_filter_stays_off_without_washers(workdir):
    print("\n[12] 와셔가 모델에 거의 없으면 거르지 않는다")
    components, _ = five_joints()
    session, log = run(workdir, components, config={"sweep": False})
    check("와셔가 모델에 없어 거르지 않습니다" in log, "안 거른다고 알림")
    check(len(pairs_of(workdir)) == 5, "다섯 조인트 그대로")


def test_hole_size_tells_clearance_and_tap(workdir):
    print("\n[13] 구멍 지름으로 관통 · 탭 · 안맞음을 가르고, S 는 안맞음을 뺀다")

    def sizes(index, lower, upper):
        # Upper 는 탭 구멍 (M3 탭 드릴 Ø2.5)
        upper.Prototype.Bodies[0]._hole_radius = 1.25

    components, known = five_joints(sizes)
    # 볼트 옆의 큰 구멍(Ø8 개구부)을 가진 덮개가 첫 조인트 위에 얹혀 있다
    cover = plate("Cover_Big_Opening", 8.0, 10.0, x=(-50, 50))
    cover.Prototype.Bodies[0]._hole_radius = 4.0
    session, log = run(workdir, components + [cover],
                       config={"sweep": False, "known_joints": known})
    joint_section = log.split("[3] 조인트 목록")[1].split("[4]")[0]
    check("Ø3.4 관통" in joint_section and "Ø2.5 탭" in joint_section,
          "근거 줄에 관통 · 탭 지름을 보여줌")
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Cover_Big_Opening", "Upper_0"))
    check(row is not None and row["A"] == "O" and row["S"] == "",
          "A 는 큰 구멍 덮개를 잇고, S 는 뺌")
    check("S 구멍 크기 맞춤" in log and "<- 고름" in log, "[8] 에 S 가 있음")
    check(("Cover_Big_Opening", "Upper_0") not in pairs_of(workdir),
          "정답지로 S 를 골라 [3] 에서 빠짐")
    check("구멍 지름 분포" in log and "Ø2.5 탭" in log.split("구멍 지름 분포")[1],
          "[4] 에 규격별 구멍 지름 분포")


def test_hole_size_downgrades_confidence(workdir):
    print("\n[14] 크기 맞춤을 안 써도 안 맞는 구멍의 조인트는 보통으로 둔다")
    components = [
        plate("Upper", 3.0, 8.0),
        plate("Cover_Big_Opening", 8.0, 10.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        plate("Lower", 0.0, 3.0),
    ]
    components[1].Prototype.Bodies[0]._hole_radius = 4.0
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "A"})
    rows = joint_rows(workdir)
    row = rows.get(("Cover_Big_Opening", "Upper"))
    check(row is not None and row["confidence"] == "보통", "보통으로 둠")
    check(row is not None and "안 맞음" in row["why"], "이유: 구멍 지름이 안 맞음")
    check(row is not None and "Ø8.0 안맞음" in row["holes"], "CSV 에 구멍 기록")
    other = rows.get(("Lower", "Upper"))
    check(other is not None and other["confidence"] == "높음",
          "맞는 조인트는 높음 그대로")


def test_insert_hole_is_the_panels_hole(workdir):
    print("\n[15] 패널에 박힌 인서트(와셔·너트류)의 나사 구멍이 패널의 구멍이다")
    bracket = plate("Bracket", 0.0, 3.0)
    panel = plate("Honeycomb_Panel", 3.0, 13.0)
    panel.Prototype.Bodies[0]._hole_radius = 4.0      # 인서트 바깥 지름 Ø8
    insert = plate("INSERT_M3", 3.0, 13.0, x=(-4.0, 4.0), y=(-4.0, 4.0))
    insert.Prototype.Bodies[0]._hole_radius = 1.25    # 인서트 나사 Ø2.5
    screw = bolt("BOLT_M3X12", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    session, log = run(workdir, [bracket, panel, insert, screw],
                       config={"sweep": False, "joint_method": "S"})
    rows = joint_rows(workdir)
    row = rows.get(("Bracket", "Honeycomb_Panel"))
    check(row is not None, "크기 맞춤으로도 브래킷-패널 조인트")
    check(row is not None and "Honeycomb_Panel Ø2.5 탭" in row["holes"],
          "패널의 구멍은 인서트의 탭 구멍")
    check(all("INSERT" not in key[0] + key[1] for key in rows),
          "인서트는 조인트의 끝이 아님")


def test_spacer_washer_between_plates_is_passed_through(workdir):
    print("\n[15a] 두 판 사이에 낀 와셔는 건너뛰어 판끼리 잇는다")
    # 안쪽 구멍 벽이 있는 두꺼운 와셔 (틈 2mm 는 max_contact_gap 1mm 보다 넓다)
    spacer = plate("WASHER_SPACER_M3", 3.0, 5.0, x=(-3.5, 3.5), y=(-3.5, 3.5))
    components = [
        plate("Bracket", 0.0, 3.0),
        spacer,
        plate("Panel", 5.0, 9.0),
        bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
    ]
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "A"})
    pairs = pairs_of(workdir)
    check(pairs == set([("Bracket", "Panel")]), "Bracket-Panel 하나 (와셔는 끝이 아님)")
    rows = read_rows(workdir, "nx_bolt_scan_joints.csv") or []
    check(rows and rows[0]["confidence"] == "높음" and not rows[0]["through"],
          "와셔는 없는 것으로 봄 - 신뢰도를 깎지 않고 '거쳐 감' 에도 안 남김")
    check(rows and abs(float(rows[0]["value"]) - 0.26) < 1e-6,
          "값은 볼트 저항만 (와셔 저항은 넣지 않음)")


class OwnedFace(object):
    """구속조건이 가리키는 면. 어느 부품(occurrence)의 것인지 안다."""

    def __init__(self, component):
        self.OwningComponent = component


def mate(kind, first, second):
    return NXOpen.Constraint(kind, [NXOpen.ConstraintReference(OwnedFace(first)),
                                    NXOpen.ConstraintReference(OwnedFace(second))])


def test_assembly_constraints_name_the_bolted_parts(workdir):
    print("\n[17] 조립 구속조건이 볼트가 물린 부품을 알려준다 (K)")
    lower = plate("Panel_A", 0.0, 3.0)
    upper = plate("Panel_B", 3.0, 8.0)
    ring = washer("WASHER_M3", 0.0, 8.0, 8.5)
    screw = bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0)
    constraints = [mate("Concentric", screw, lower),     # 볼트 -> A 의 탭 구멍
                   mate("Touch", screw, ring),           # 볼트 머리 -> 와셔
                   mate("Touch", ring, upper)]           # 와셔 -> B 윗면
    session, log = run(workdir, [lower, upper, ring, screw],
                       config={"sweep": False}, constraints=constraints)
    check("[9] 조립 구속조건" in log, "구속조건 절이 나옴")
    check("구속조건 3 개" in log, "구속조건을 셈")
    check("구조 부품 둘 이상에 물린 볼트 1 개" in log,
          "와셔를 건너 두 판에 물린 것을 알아냄")
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Panel_A", "Panel_B"))
    check(row is not None and row.get("K") == "O", "[8] 의 K 가 그 쌍을 찾음")
    check("K 쌍 1" in log.split("[요약]")[1], "요약에도 나옴")


def test_summary_block_is_short(workdir):
    print("\n[18] 요약은 옮겨 적기 좋게 짧다")
    components, known = five_joints()
    session, log = run(workdir, components,
                       config={"sweep": False, "known_joints": known})
    summary = log.split("[요약]")[1].split("결과 파일")[0]
    lines = [line for line in summary.splitlines()
             if line.strip() and not line.startswith("=")]
    check(len(lines) <= 16, "16 줄 이하 (%d 줄)" % len(lines))
    check("정답지: 찾음 5 / 5" in summary, "채점 결과")
    check("조인트: 5 개" in summary, "조인트 수")


def test_evidence_for_checking_by_eye(workdir):
    print("\n[19] 정답지 없이 눈으로 대조할 근거를 볼트별 · 쌍별로 남긴다")
    import io as _io
    import os as _os
    solid_base = plate("Frame_X", 3.0, 8.0, x=(400.0, 500.0))
    solid_base.Prototype.Bodies[0]._no_holes = True       # 탭 구멍 미모델링
    components = [
        plate("Cover", 0.0, 3.0), plate("Base", 3.0, 8.0),
        bolt("SHCS_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        plate("BRKT", 0.0, 3.0, x=(150.0, 250.0)),
        plate("Rail", 4.5, 9.0, x=(150.0, 250.0)),        # 1.5mm 틈
        bolt("SHCS_M3X12", 200.0, 0.0, z_low=-2.0, z_high=11.0),
        plate("Lid", 0.0, 3.0, x=(400.0, 500.0)), solid_base,
        bolt("SHCS_M3X8", 450.0, 0.0, z_low=-2.0, z_high=8.0),
    ]
    session, log = run(workdir, components, config={"sweep": False})
    section = log.split("[근거]")[1] if "[근거]" in log else ""
    check("Base" in section and "Cover" in section and "조인트 1" in section,
          "조인트가 된 쌍")
    check("BRKT" in section and "틈 1" in section and "1.50mm" in section,
          "틈 때문에 안 된 쌍도 이유와 함께")
    check("Lid" in section and "반대쪽: Frame_X" in section,
          "한 부품만 지난 볼트의 반대쪽 부품")
    path = _os.path.join(workdir, "nx_bolt_scan_evidence.txt")
    text = _io.open(path, encoding="utf-8-sig").read() \
        if _os.path.isfile(path) else ""
    check("SHCS_M3X8" in text and "위치 (450.00, 0.00, -2.00)" in text,
          "볼트마다 top 좌표 위치")
    check("Ø3.4 관통" in text, "축 위 부품마다 구멍 지름")
    check("볼트 양 끝이 들어가 있는 부품: 한쪽 없음 / 다른 쪽 Frame_X" in text,
          "탭 구멍 없는 받는 부품을 보여줌")
    rows = read_rows(workdir, "nx_bolt_scan_pairs.csv") or []
    check(any(row["부품A"] == "BRKT" and row["틈"] == "1" for row in rows),
          "쌍 CSV 에 틈으로 버린 쌍")
    scope = log.split("[현미경]")[1] if "[현미경]" in log else ""
    check("-> 구멍 벽" in scope and "축 근처 면" in scope,
          "[현미경] 에 면마다 구멍 벽인지 · 왜 아닌지")
    check("[현미경]" in text, "근거 파일에도 못 만든 볼트의 현미경")


def test_summary_says_which_rule_rejected_faces(workdir):
    print("\n[20] [요약] 한 줄로 축 근처 면이 어느 규칙에 걸렸는지 센다")
    base = plate("Frame_X", 3.0, 8.0)
    base.Prototype.Bodies[0]._hole_radius = 3.0      # 원이 볼트 축을 두르긴 하나 크다
    components = [plate("Lid", 0.0, 3.0), base,
                  bolt("SHCS_M3X8", 0.0, 0.0, z_low=-2.0, z_high=8.0)]
    session, log = run(workdir, components,
                       config={"sweep": False, "hole_radius": 2.5,
                               "known_joints": [["Lid", "Nowhere_Part"]]})
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("면    : " in summary and "구멍 벽" in summary,
          "면 판정 줄이 있음")
    check("원이 반경보다 큼 " in summary and "(반지름 중앙 3.00)" in summary,
          "어느 규칙에 몇 개 걸렸는지와 그 값")
    check("대조 못함 1 (그런 이름 없음 1)" in summary,
          "정답지를 못 맞춘 이유를 종류별로")


def test_washers_and_nut_do_not_block_the_joint(workdir):
    print("\n[21] 볼트-와셔-판A-판B-와셔-너트: 와셔 · 너트를 건너 판끼리 잇는다")

    def ring(name, z_low, z_high):
        return plate(name, z_low, z_high, x=(-4.0, 4.0), y=(-4.0, 4.0))
    components = [ring("WASHER_M3_TOP", 8.0, 8.5), plate("Plate_A", 3.0, 8.0),
                  plate("Plate_B", 0.0, 3.0), ring("WASHER_M3_BOT", -0.5, 0.0),
                  ring("NUT_M3", -3.0, -0.5),
                  bolt("SHCS_M3X14", 0.0, 0.0, z_low=-4.0, z_high=10.0)]
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "A"})
    check(pairs_of(workdir) == set([("Plate_A", "Plate_B")]),
          "와셔 · 너트는 끝이 아니고, 판A-판B 하나")


def test_coaxial_catches_big_round_holes(workdir):
    print("\n[16] 동심 원통(H)은 반경을 넓혀도 원통만 잡는다")

    def big(index, lower, upper):
        if index == 2:
            lower.Prototype.Bodies[0]._hole_radius = 6.0

    components, known = five_joints(big)
    session, log = run(workdir, components,
                       config={"sweep": False, "known_joints": known})
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Lower_2", "Upper_2"))
    check(row is not None and row["A"] == "" and row["H"] == "O",
          "A 는 놓치고 H 는 찾음")


def material_model():
    """
    Bracket(관통 구멍) 을 지나 Base 에 체결 - Base 의 탭 구멍은 모델에 없다.
    볼트 머리 쪽에 와셔, 볼트 끝 쪽에 볼트 둘레가 큰 구멍(r9)인 Frame.
    """
    base = plate("Base", 3.0, 8.0)
    base.Prototype.Bodies[0]._no_holes = True          # 탭 구멍 생략
    frame = plate("Frame", 8.0, 10.0)
    frame.Prototype.Bodies[0]._hole_radius = 9.0       # 볼트를 두르지 않는 큰 창
    return [plate("Bracket", 0.0, 3.0), base, frame,
            bolt("SHCS_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
            washer("WASHER_M3", 0.0, -0.5, 0.0)]


def test_material_finds_joint_without_tapped_hole(workdir):
    print("\n[22] 재료 검사(U): 볼트를 두른 재료를 NX 에 직접 묻는다")
    UF.HAS_CONTAINMENT = True
    try:
        session, log = run(workdir, material_model(), config={"sweep": False})
    finally:
        UF.HAS_CONTAINMENT = False
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("점 포함 검사 AskPointContainment, top 좌표" in summary, "top 좌표로 묻는 것을 볼트로 확인")
    check("판정 방식 : U 재료" in log, "구멍(A) 보다 쌍을 더 찾아 U 를 씀")
    pairs = pairs_of(workdir)
    check(("Base", "Bracket") in pairs, "탭 구멍 없는 Base 와 Bracket 조인트")
    check(not any("Frame" in pair for pair in pairs),
          "볼트를 두르지 않는 큰 창의 Frame 은 끼지 않음")
    check("축까지 재료(구멍 없음) 1" in summary, "Base 에 구멍이 없다고 셈")
    check("볼트를 두른 구조 부품: 0개 0, 1개 0, 2개 이상 1" in summary,
          "볼트마다 두른 구조 부품 수")
    rows = dict(((row["부품A"], row["부품B"]), row) for row in method_rows(workdir))
    row = rows.get(("Base", "Bracket"))
    check(row is not None and row["A"] == "" and row["U"] == "O",
          "[8] 에서 A 는 놓치고 U 는 찾음")


def test_material_asks_in_part_coordinates_when_needed(workdir):
    print("\n[23] 점 포함 검사가 부품 좌표를 받는 NX 면 부품 좌표로 옮겨 묻는다")
    UF.HAS_CONTAINMENT = True
    UF.CONTAIN_LOCAL = True
    try:
        components = material_model()
        # 볼트 부품 원점을 축에서 10mm 옆에 둔다 - top 좌표로 물으면 틀린다
        screw = components[3]
        screw._position = (NXOpen.Point3d(10.0, 0.0, -2.0), NXOpen.Matrix3x3())
        session, log = run(workdir, components, config={"sweep": False})
    finally:
        UF.HAS_CONTAINMENT = False
        UF.CONTAIN_LOCAL = False
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("점 포함 검사 AskPointContainment, 부품 좌표로 옮겨" in summary
          and "top 0 /" in summary,
          "top 좌표로는 볼트 자신도 안 맞아 부품 좌표로 바꿈")
    check(("Base", "Bracket") in pairs_of(workdir), "부품 좌표로 물어 조인트")


def test_material_switch_is_not_the_answer_sheet(workdir):
    print("\n[25] 정답지가 적어 못 고를 때 U 로 바꾸면 '정답지로 골랐다' 고 하지 않는다")

    def insert_hole(index, lower, upper):
        if index == 0:
            lower.Prototype.Bodies[0]._hole_radius = 5.5    # A 의 반경 밖

    components, known = five_joints(insert_hole)
    UF.HAS_CONTAINMENT = True
    try:
        session, log = run(workdir, components,
                           config={"sweep": False, "known_joints": known[:2]})
    finally:
        UF.HAS_CONTAINMENT = False
    check("정답지로 채점해서" not in log, "정답지로 골랐다고 하지 않음")
    check("구멍(A) 이 4 쌍, 재료(U) 가 5 쌍이라 U 를 씀" in log,
          "A 가 놓친 큰 구멍 쌍을 U 가 찾아 U 로 바꿈")
    check(len(pairs_of(workdir)) == 5, "다섯 쌍")


def test_material_by_ray_tracing(workdir):
    print("\n[26] AskPointContainment 가 없으면 광선 추적(TraceARay)의 홀짝으로")
    UF.HAS_TRACE = True
    try:
        session, log = run(workdir, material_model(), config={"sweep": False})
    finally:
        UF.HAS_TRACE = False
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("점 포함 검사 TraceARay, top 좌표" in summary, "광선 추적으로 확인")
    check(("Base", "Bracket") in pairs_of(workdir), "탭 구멍 없는 조인트를 찾음")


def test_material_failure_names_the_error(workdir):
    print("\n[27] 점 포함 검사가 실패하면 [요약] 에 오류와 표본을 적는다")
    original = UF._Modl._contains
    UF.HAS_CONTAINMENT = True
    UF._Modl._contains = lambda self, point, tag: (_ for _ in ()).throw(
        TypeError("AskPointContainment() takes 3 arguments"))
    try:
        session, log = run(workdir, material_model(), config={"sweep": False})
    finally:
        UF.HAS_CONTAINMENT = False
        UF._Modl._contains = original
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("점 포함 검사 못 씀 - 볼트로 확인 안 됨" in summary,
          "볼트로 확인이 안 됐다고")
    check("몸통 못 읽음" in summary and "takes 3 arguments" in summary,
          "표본과 오류 문구를 그대로")


def test_summary_says_why_joints_are_low(workdir):
    print("\n[28] [요약] 에 신뢰도 낮음의 이유를 종류별로, 예 하나와 함께")
    components = [plate("Panel_A", 0.0, 3.0), plate("Panel_B", 3.0, 8.0),
                  plate("Cover_X", 3.0, 8.0), bolt("BOLT_M3X10", 0.0, 0.0)]
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "A"})
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("낮음  : 같은 자리에 가 겹쳐 있음 구버전·사본이면 억제하세요 2" in summary,
          "이유의 종류로 묶어 셈 (부품 이름은 뗌)")
    check("/ 예: " in summary and "<->" in summary, "예 하나를 쌍과 함께")


def test_stack_of_four_makes_neighbour_joints_only(workdir):
    print("\n[29] 볼트 하나에 A-B-C-D: 이웃끼리만 A-B, B-C, C-D (틈 3mm 방식 D 에서도)")
    components = [plate("Part_A", 0.0, 3.0), plate("Part_B", 3.0, 4.5),
                  plate("Part_C", 4.5, 7.0), plate("Part_D", 7.0, 9.0),
                  bolt("SHCS_M3X12", 0.0, 0.0, z_low=-2.0, z_high=11.0)]
    session, log = run(workdir, components,
                       config={"sweep": False, "joint_method": "D"})
    check(pairs_of(workdir) == set([("Part_A", "Part_B"), ("Part_B", "Part_C"),
                                    ("Part_C", "Part_D")]),
          "A-B, B-C, C-D 셋만 (실제 %s)" % sorted(pairs_of(workdir)))
    check("사이에 다른 부품이 있어 건너뜀 : 2" in log, "A-C, B-D 를 건너뛰었다고 셈")


def test_material_says_when_unavailable(workdir):
    print("\n[24] 점 포함 검사가 없는 NX 면 [요약] 에 못 쓴다고 적고 A 를 쓴다")
    session, log = run(workdir, material_model(), config={"sweep": False})
    summary = log.split("[요약]")[1] if "[요약]" in log else ""
    check("점 포함 검사 못 씀 - Modl 에 AskPointContainment · TraceARay 없음"
          in summary, "못 쓴다고 이유와 함께 알림")
    check("방식 A" in summary, "구멍 방식 그대로")


def main():
    tests = [test_comparison_without_answer_sheet,
             test_wide_radius_catches_insert_holes,
             test_loose_catches_hole_cut_by_another_feature,
             test_receiving_face_for_untapped_part,
             test_receiving_face_needs_to_know_the_tip,
             test_plane_is_never_picked,
             test_consensus_can_be_chosen_explicitly,
             test_too_small_answer_sheet_does_not_steer,
             test_insert_is_not_a_duplicate,
             test_insert_kept_separate_in_method_g,
             test_washer_only_skips_connector_bolts,
             test_washer_filter_stays_off_without_washers,
             test_hole_size_tells_clearance_and_tap,
             test_hole_size_downgrades_confidence,
             test_insert_hole_is_the_panels_hole,
             test_spacer_washer_between_plates_is_passed_through,
             test_coaxial_catches_big_round_holes,
             test_assembly_constraints_name_the_bolted_parts,
             test_summary_block_is_short,
             test_evidence_for_checking_by_eye,
             test_summary_says_which_rule_rejected_faces,
             test_washers_and_nut_do_not_block_the_joint,
             test_material_finds_joint_without_tapped_hole,
             test_material_asks_in_part_coordinates_when_needed,
             test_material_switch_is_not_the_answer_sheet,
             test_material_by_ray_tracing,
             test_material_failure_names_the_error,
             test_summary_says_why_joints_are_low,
             test_stack_of_four_makes_neighbour_joints_only,
             test_material_says_when_unavailable]
    for test in tests:
        workdir = tempfile.mkdtemp(prefix="method_")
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
