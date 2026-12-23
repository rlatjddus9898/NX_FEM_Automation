# -*- coding: utf-8 -*-
"""
NX Open Journal : 조인트 목록으로 Group 과 Thermal Coupling 만들기

무엇을 하는가
-------------
nx_boltscan.py 가 만든 nx_bolt_scan_joints.csv 를 읽어서, .sim 에
  - 접촉면마다 Group 두 개 (Primary / Secondary)
  - 그 둘을 잇는 Thermal Coupling 하나
를 만듭니다.

  Group    : [TC001]_<FEM이름>   /  [TC001s]_<FEM이름>
  Coupling : [TC001]_A_B_0.52WK

**기본은 dry run 입니다.** 무엇을 만들지 출력만 하고 실제로는 만들지 않습니다.
Coupling/config/create_couplings.json 에서 "dry_run": false 로 바꾸면 실제로 만듭니다.

녹화 저널에서 확인된 호출
-------------------------
    fEModelOccurrence1 = workSimPart.FindObject("FEModelOccurrence[139]")
    fEElement2         = fEModelOccurrence1.Find("Element[210]")
    caeGroupBuilder1   = caePart1.CaeGroups.CreateGroupBuilder(None)
    caeGroupBuilder1.Label = 1
    caeGroupBuilder1.Name  = "Group(1)"
    caeGroupBuilder1.Selection.Add(objects1)      # TaggedObject[]

    simBCBuilder1 = simSimulation1.CreateBcBuilderForSimulationObjectDescriptor(
            "Contact Thermal Coupling", "Thermal Coupling(2)", 35)
    simBCBuilder1.TargetSetManager.SetTargetSetGroup(
            0, NXOpen.CAE.CaeSetGroupFilterType.ShellElement, caeGroup1)

    # (3.18) Simulation Object Container 우클릭 -> New Folder
    simLbcFolder1 = simSimulation1.LbcFolders.CreateFolder(
            "New Root Folder", NXOpen.CAE.SimLbcFolder.Type.SimulationObject, None)
    simLbcFolder1.SetName("Radiation")

사용법
------
1. nx_boltscan.py 를 먼저 돌려 nx_bolt_scan_joints.csv 를 만든다.
2. .sim 을 연다.
3. File -> Execute -> NX Open... 으로 이 파일을 실행한다.
4. 출력을 확인하고, 괜찮으면 dry_run 을 꺼서 다시 실행한다.

실제로 만든 것은 undo mark 하나로 묶이므로 Ctrl+Z 한 번에 되돌아갑니다.
"""
from __future__ import print_function

import io
import json
import math
import os
import re
import sys
import time
import traceback

import NXOpen

try:
    import NXOpen.CAE
except ImportError:
    pass


#: 도구 버전 - journals/ 의 저널 전체가 같은 버전입니다 (README 의 "버전").
VERSION = "0.9.15 (2026-12-03)"


CONFIG_FILENAME = "create_couplings.json"
JOINTS_FILENAME = "nx_bolt_scan_joints.csv"

DEFAULTS = {
    # true 면 만들지 않고 계획만 출력합니다.
    "dry_run": True,
    # 볼트 좌표에서 이 반경 안의 요소를 그룹에 넣습니다 (mm).
    # 볼트 규격의 몇 배로 잡을지는 radius_multiplier 로 조절합니다.
    "radius": 0.0,
    "radius_multiplier": 2.5,
    "default_radius": 8.0,
    # 그룹에 넣을 요소의 최대 개수 (한쪽당). 0 이면 제한 없음.
    "max_elements_per_group": 0,
    # 라벨을 훑을 최대 개수와 연속 실패 허용치.
    "element_label_limit": 200000,
    "element_label_misses": 500,
    # 이름 규칙
    "group_name": "[{pair}]_{fem}",
    "group_name_secondary": "[{pair}s]_{fem}",
    "coupling_name": "[{pair}]_{primary}_{secondary}_{value}WK",
    # 본딩 조인트 (볼트 없이 맞닿은 부품 - nx_bolt_scan 의 kind = bond 행) 의 커플링 이름 ·
    # 설명. {note} 는 본드 k · 넓이 · 두께, {area} 는 맞닿은 넓이 (mm2).
    "bond_coupling_name": "[{pair}]_{primary}_{secondary}_Bond_{value}WK",
    "bond_description": "{note}",
    # 본딩: 접촉면에서 부품 두께를 모를 때 이 거리(mm) 안의 요소까지 본다
    "bond_reach": 5.0,
    # (3.4) 설계 (.prt) 에서는 맞닿았지만 FEM 에서 고른 두 층이 이보다 (mm) 더 떨어졌으면 -
    # 코팅 쉘은 그대로, 그 밖의 쉘은 중립면이라 설계 두께의 반을 빼고, 설계 틈도 빼고 - FEM
    # 에서 맞닿지 않은 쌍이라 본딩하지 않는다 (부품 높이 · 받침이 FEM 에서 다른 곳). 0 이면 끔.
    "bond_fem_max_gap": 1.0,
    # Thermal Coupling
    "bc_type_descriptor": "Contact Thermal Coupling",
    "bc_type_id": 35,
    "group_filter_type": "ShellElement",
    "value_property": "Total Conductance",
    # 쓰지 않는 방식 property 는 값 없음으로 비웁니다 (녹화 저널과 같은 동작).
    "method_properties": ["Total Conductance", "Total Resistance",
                          "Heat Transfer Coefficient",
                          "Conductive Proportional to Distance",
                          "Conductance per Length",
                          "Conductance per Length Override"],
    "clear_unused_methods": True,
    # 커플링 설명. {pair} {primary} {secondary} {size} {count} {value} 를 쓸 수 있습니다.
    # 비우면 설명을 넣지 않습니다.
    "description": "{size} x {count}",
    # Simulation Navigator 에서 커플링을 모아 둘 폴더 이름.
    # 비우면 기본 위치에 들어갑니다 (녹화 저널처럼 DestinationFolder = null).
    # (3.17) 없으면 Simulation Object Container 에 만듭니다.
    "destination_folder": "Thermal Coupling",
    "unit": "ThermalConductance_Metric2",
    "solution": "",
    # 생성대상만 만들지 (nx_bolt_scan 의 status 열)
    "only_status": ["생성대상", "미확인"],
    # nx_bolt_scan 이 매긴 신뢰도가 이 중 하나인 행만 만듭니다.
    # "낮음" 은 만들지 않고 목록으로 보여 줍니다. 틀린 경계조건은
    # 빠진 경계조건보다 나중에 찾기가 훨씬 어렵기 때문입니다.
    "only_confidence": ["높음", "보통"],
    # 조인트 목록 파일 경로를 직접 지정하고 싶을 때. 비우면 자동으로 찾습니다.
    "joints_path": "",
    # 부품 두께(볼트 축 위 구간) 밖으로 이만큼까지 요소를 받습니다 (mm).
    # 열모델이 쉘(중립면 · 한쪽 면)이라 요소가 두께 가장자리에 걸칠 수 있어서.
    "slab_tolerance": 1.0,
    # 그룹에 넣을 요소의 차원. 2 = 쉘(2D). 3D(솔리드) · 1D 요소는 넣지 않습니다.
    "element_dimensions": [2],
    # 맞닿은 면 하나만: 법선이 볼트 축과 나란한(축에 수직인 평평한) 요소 중,
    # 상대 부품을 향한 면 하나. Surface Coating 한 솔리드는 윗면 · 아랫면 · 구멍 벽
    # · 옆면에 다 쉘이 있어서, 이것이 없으면 여러 면이 같이 잡힌다.
    "contact_face_only": True,
    # 법선이 볼트 축과 이 각도(도) 안이면 '축에 수직인 면' 으로 봅니다.
    "face_angle": 20.0,
    # 같은 면으로 볼 축 방향 거리 (mm).
    "face_layer_tolerance": 0.3,
    # 선택된 요소의 중심이 볼트 축에서 반경 x 이 비율보다 멀면 [주의] 로 알립니다.
    "offset_warning": 0.35,
    # 어느 쪽을 Primary 로 할지.
    #   "guideline"   : Simcenter 3D Space Systems Thermal 'Model checks' 문서의 권고.
    #                   작은 영역(요소 면적의 합)을 Primary, 비슷하면 굵은(요소가 큰)
    #                   메시를 Primary.
    #   "finer_mesh"  : 요소가 작은(촘촘한) 쪽을 Primary.
    #   "coarser_mesh": 요소가 큰 쪽을 Primary.
    #   "scan"        : 조인트 목록 순서 그대로 (볼트 축 위 순서).
    "primary_rule": "guideline",
    # guideline 에서 두 영역의 면적이 이 비율 안이면 '비슷함' 으로 보고 메시로 가릅니다.
    "similar_area_ratio": 0.2,
    # 그룹 · 커플링 이름에 짧은 이름을 씁니다: 그 그룹에 들어간 요소의 FEM 이름에서
    # "#번호" · 버전 꼬리를 떼고 글자가 들어간 첫 단어만 (DCDC_Converter_2850_G#32 -> DCDC).
    # false 면 FEM 이름 전체 (#번호만 뗌).
    "short_names": True,
    # true 면 먼저 nx_boltscan.py 를 실행해 조인트 목록을 새로 만들고 그것으로
    # 만듭니다 (이 저널 하나로 끝). 스캔이 실패하면 예전 목록으로 만들지 않고 멈춥니다.
    # false 면 이미 있는 조인트 목록(nx_bolt_scan_joints.csv)을 씁니다.
    "run_scan": True,
    # nx_boltscan.py 경로. 비우면 이 저널과 같은 폴더에서 찾습니다.
    "scan_path": "",
    # 짝 그룹(Primary/Secondary)은 볼트 축 방향으로 봐서 **서로 겹치는 요소만**.
    # 한쪽이 비게 되면 거르지 않고 알립니다.
    "overlap_only": True,
    # 겹침을 어떻게 볼지.
    #   "area"    : 요소를 볼트 축 방향으로 내려다보고 실제로 포개 본다. 상대 요소와
    #               포개진 넓이가 두 요소 중 작은 쪽의 overlap_min 배 이상이면 겹침.
    #               옆에 붙어 있기만 한 요소는 빠진다.
    #   "distance": 예전 방식 - 중심 거리가 (두 요소 크기의 합) x overlap_factor
    #               + overlap_slack 안이면 겹침 (넉넉해서 옆 요소가 들어온다).
    "overlap_rule": "area",
    "overlap_min": 0.1,
    "overlap_factor": 1.0,
    "overlap_slack": 0.5,
    # 볼트마다 .prt 에서 읽은 **맞닿은 면 윤곽** (nx_bolt_scan_faces.csv) 안의 요소만.
    # 두 부품의 맞닿은 면이 실제로 포개진 곳이다 - 섬(보스) 윗면으로 조이면 섬
    # 밖 · 옆 Rib 의 요소는 빠진다. 윤곽을 못 읽은 볼트는 예전처럼 반경으로.
    "contact_outline": True,
    # 윤곽 경계에서 이만큼(mm)까지는 안으로 봅니다 (요소 중심 기준).
    "outline_slack": 0.3,
    # 윤곽 안 요소와 절점을 같이 쓰는 가장자리 한 겹은, 윤곽에서 이 거리(mm) 또는
    # 요소 크기 안이면 넣습니다 (보스 가장자리).
    "outline_edge_reach": 1.0,
    # 같은 두 FEM 인스턴스 사이의 행이 여럿이면 커플링 하나로 (요소 합침, 값 더함).
    "merge_same_fem_pairs": True,
    # 한 쪽의 요소가 상대 부품의 먼 면이나 그 너머에 있으면 뺍니다.
    "partner_side_check": True,
    # 맞닿은 면으로 고른 층이 볼트를 두르지 않으면, 목표에서 이 거리(mm) 안의 볼트를
    # 두르는 층을 씁니다 (Rib 를 중립면으로 딴 경우).
    "ring_layer_reach": 5.0,
    # 조인트마다 쪽별 '진단' 줄 (축 방향 위치 · 두께 구간 · 고른 층과 다른 층).
    "diagnose_all": True,
    # 상대 쪽에서 볼 때 고른 면 앞을 같은 부품의 다른 면이 가리면, 상대가 먼저
    # 만나는 그 면으로 바꿉니다 ('ㅁ' 파이프의 먼 벽 대신 맞닿은 벽).
    "first_facing": True,
}

#: FEM 파일 이름에서 떼어 낼 꼬리 (nx_bolt_scan 과 같은 규칙).
FEM_SUFFIXES = [r"_fem\d*", r"_i", r"_idealized", r"_ideal", r"_sim\d*",
                r"_afem\d*"]


def get_attr(obj, name):
    try:
        return getattr(obj, name)
    except Exception:
        return None


def call(fn, *args):
    try:
        return True, fn(*args)
    except Exception as exc:
        return False, exc


def short(value, limit=90):
    text = "%s" % value
    return text if len(text) <= limit else text[:limit] + "..."


class Stopwatch(object):
    """단계별 걸린 시간 - 요약에 한 줄 ("시간: 볼트 스캔 12.3 초, ...")."""

    def __init__(self):
        self.started = self.last = time.time()
        self.laps = []

    def lap(self, name):
        """직전 lap 부터 지금까지를 name 단계로 적는다."""
        now = time.time()
        self.laps.append((name, now - self.last))
        self.last = now

    def text(self):
        return "%s (전체 %.1f 초)" % (
            ", ".join("%s %.1f 초" % lap for lap in self.laps) or "-",
            time.time() - self.started)


#: (3.15) 창에 안 보여도 끝에 몇 줄인지 알리는 줄 표시
FLAG_MARKS = ("[실패]", "[주의]", "[오류]", "[멈춤]", "[ERROR]")


def window_mode(config):
    """
    (3.15) NX Information 창에 보일 것: "summary" (요약만 - 기본, 자세한 것은 로그 파일) 또는
    "full" (예전처럼 다). 환경 변수 NX_THERMAL_INFORMATION 이 있으면 그것 (시험용).
    """
    value = os.environ.get("NX_THERMAL_INFORMATION") or \
        (config or {}).get("information_window") or "summary"
    return ("%s" % value).strip().lower()


class Log(object):
    def __init__(self, session):
        self.lw = session.ListingWindow
        self.lines = []
        # (3.15) summary_only 를 부르면 이 제목으로 시작하는 단락만 창에 (나머지는 로그 파일)
        self.summary_titles = ()
        self.hidden = False
        self.reached = False
        self.flagged = []
        # (0.9.11) 맨 위에 둘 줄 (전달용 요약) - 로그 파일 첫 줄부터, 창에는 머리 줄 바로 밑에
        self.pinned = []
        self.holding = False
        self.held = []
        try:
            self.lw.Open()
        except Exception:
            self.lw = None

    def hold_window(self):
        """(0.9.11) 지금부터 창에 보일 줄을 모아 두었다가 finish 에서 pin 한 줄 다음에 쓴다."""
        self.holding = True

    def pin(self, lines):
        """(0.9.11) 로그 파일 맨 위 · 창의 머리 줄 바로 밑에 둘 줄. 창을 모으고 있을 때만 True."""
        self.pinned = ["%s" % line for line in lines]
        return self.holding

    def w(self, text=""):
        self.lines.append("%s" % text)
        if self.hidden:
            if any(mark in "%s" % text for mark in FLAG_MARKS):
                self.flagged.append("%s" % text)
            return
        if self.holding:
            self.held.append("%s" % text)
            return
        self.out(text)

    def out(self, text):
        if self.lw is not None:
            try:
                self.lw.WriteLine("%s" % text)
                return
            except Exception:
                pass
        print(text)

    def section(self, title):
        if self.summary_titles:
            self.hidden = not any(("%s" % title).startswith(start)
                                  for start in self.summary_titles)
            self.reached = self.reached or not self.hidden
        self.w("")
        self.w("=" * 74)
        self.w(title)
        self.w("=" * 74)

    def summary_only(self, titles):
        """(3.15) 지금부터 창에는 titles 로 시작하는 단락 (요약) 만 - 나머지는 finish 가 파일에."""
        self.summary_titles = tuple(titles)
        self.hidden = True

    def save(self, path):
        """전체 줄을 path 에 쓴다. 쓴 경로, 못 쓰면 None."""
        try:
            with io.open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join((self.pinned + [""] if self.pinned else []) + self.lines)
                         + "\n")
            return path
        except Exception:
            return None

    def finish(self, path, tail=25):
        """
        (3.15) 요약만 보였으면 전체 로그를 path 에 쓰고 창 끝에 그 자리를 알린다. 요약에 이르기
        전에 멈췄으면 (오류 · 일찍 끝남) 끝 tail 줄도 창에 - 왜 멈췄는지 보이게. 창에 안 보인
        [주의] · [실패] 줄이 있으면 몇 줄인지와 앞의 셋.
        """
        if not self.summary_titles:
            return None
        saved = self.save(path)
        stopped = not self.reached
        self.hidden = False
        self.summary_titles = ()
        if self.holding:
            # (0.9.11) 전달용 요약을 창의 머리 줄 바로 밑에 - 창을 열면 먼저 보이게
            self.holding = False
            for line in (self.pinned + [""] if self.pinned else []) + self.held:
                self.out(line)
            self.held = []
        if stopped:
            self.w("")
            self.w("  (요약까지 가지 못하고 멈췄습니다 - 로그의 끝 %d 줄)" % tail)
            for line in self.lines[-tail - 2:-2]:
                self.w(line)
        if self.flagged:
            self.w("")
            self.w("  창에 안 보인 [주의] · [실패] 줄 %d 개 (자세한 로그에), 앞의 %d 개:"
                   % (len(self.flagged), min(3, len(self.flagged))))
            for line in self.flagged[:3]:
                self.w("    %s" % line.strip()[:110])
        self.w("")
        self.w("  자세한 로그: %s" % saved if saved else
               "  [주의] 자세한 로그를 쓰지 못했습니다: %s" % path)
        return saved


def named(obj):
    for attribute in ("Name", "DisplayName"):
        value = get_attr(obj, attribute)
        if value:
            return "%s" % value
    return ""


def current_part(session):
    collection = get_attr(session, "Parts")
    if collection is None:
        return None
    for name in ("BaseWork", "Work", "BaseDisplay", "Display"):
        part = get_attr(collection, name)
        if part is not None:
            return part
    try:
        for part in collection:
            return part
    except Exception:
        pass
    return None


def search_directories(part):
    """
    설정과 조인트 목록을 찾을 폴더.

    .sim 옆에 둔 것이 저장소에 딸려 온 기본값보다 우선한다. 모델마다
    반경이나 이름 규칙이 다를 수 있으므로 그 모델 옆의 것이 이겨야 한다.
    """
    dirs = []
    path = get_attr(part, "FullPath")
    if path:
        dirs.append(os.path.dirname("%s" % path))
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        dirs.extend([here, os.path.join(os.path.dirname(here), "config"),
                     os.path.join(os.path.dirname(here), "Coupling", "config")])
    except Exception:
        pass
    return [d for d in dirs if d and os.path.isdir(d)]


#: 설정 파일을 읽으며 고친 곳. load_config 가 화면에 알린다.
REPAIRS = []


def repair_json(raw):
    """
    메모장으로 고칠 때 흔히 생기는 JSON 실수를 고친다. (고친 글, [고친 곳]).

      - 마지막 쌍 뒤에 남은 쉼표        ["C", "D"],]   -> 쉼표를 뺀다
      - 쌍과 쌍 사이에 빠진 쉼표        ["A", "B"] ["C", "D"]  -> 쉼표를 넣는다
      - 워드 · 한글에서 붙여 넣은 따옴표  “A”  -> "A"
      - 윈도 경로의 역슬래시            "E:\\work\\model"  -> 그대로 읽히게

    JSON 에서 뜻이 하나뿐인 것만 고친다. 고친 곳은 줄 번호와 함께 돌려주어
    화면에 알린다 - 파일 자체는 건드리지 않는다.
    """
    text = raw
    fixes = []
    for smart in (u"\u201c", u"\u201d", u"\u201e", u"\u201f"):
        if smart in text:
            fixes.append("따옴표 “ ” 를 \" 로 봄")
            text = text.replace(smart, '"')
    fixes = sorted(set(fixes))

    out = []
    line = 1
    index = 0
    in_string = False
    length = len(text)
    while index < length:
        char = text[index]
        if in_string:
            if char == "\\":
                following = text[index + 1] if index + 1 < length else ""
                if following in '"\\/bfnrtu' and following:
                    out.append(char + following)
                    index += 2
                    continue
                fixes.append("%d 번째 줄: 역슬래시 \\ 를 글자로 봄" % line)
                out.append("\\\\")
                index += 1
                continue
            if char == '"':
                in_string = False
            elif char == "\n":
                line += 1
            out.append(char)
            index += 1
            continue
        if char == '"':
            in_string = True
        elif char == "\n":
            line += 1
        elif char == ",":
            ahead = index + 1
            while ahead < length and text[ahead] in " \t\r\n":
                ahead += 1
            if ahead < length and text[ahead] in "]}":
                fixes.append("%d 번째 줄 끝: 마지막 쌍 뒤 쉼표를 뺌" % line)
                index += 1
                continue
        elif char in "]}":
            out.append(char)
            index += 1
            ahead = index
            while ahead < length and text[ahead] in " \t\r\n":
                ahead += 1
            if ahead < length and text[ahead] in '[{"':
                fixes.append("%d 번째 줄: 빠진 쉼표를 넣음" % line)
                out.append(",")
            continue
        out.append(char)
        index += 1
    return "".join(out), fixes


def read_json(path):
    """
    설정 파일을 읽는다. (내용, 문제 설명 줄들) 을 돌려준다.

    메모장으로 고친 파일을 받아야 한다. 메모장은 UTF-8 앞에 BOM 을 붙이기도
    하고, 한글을 ANSI(CP949) 로 저장하기도 한다. 둘 다 읽는다.
    문법이 틀렸으면 **몇 번째 줄 어디가** 틀렸는지 알려 준다. 쉼표 하나 빠진
    것을 찾느라 파일 전체를 뒤지게 하지 않는다.
    """
    del REPAIRS[:]
    raw = None
    for encoding in ("utf-8-sig", "cp949"):
        try:
            with io.open(path, encoding=encoding) as fh:
                raw = fh.read()
            break
        except UnicodeDecodeError:
            continue
        except Exception as exc:
            return None, ["파일을 열지 못했습니다: %s" % exc]
    if raw is None:
        return None, ["글자 인코딩을 알 수 없습니다. 메모장에서 '다른 이름으로 저장'",
                      "-> 인코딩 UTF-8 로 다시 저장해 주세요."]
    try:
        return json.loads(raw), []
    except ValueError as first:
        # 메모장에서 흔한 실수(마지막 쉼표 등)면 고쳐서 읽고 알린다.
        repaired, fixes = repair_json(raw)
        if fixes:
            try:
                data = json.loads(repaired)
            except ValueError:
                pass
            else:
                REPAIRS[:] = fixes
                return data, []
        exc = first
        line = getattr(exc, "lineno", None)
        column = getattr(exc, "colno", None)
        problem = ["문법이 틀렸습니다: %s" % getattr(exc, "msg", exc)]
        if line:
            lines = raw.splitlines()
            problem.append("  %d 번째 줄, %d 번째 글자:" % (line, column or 0))
            for number in range(max(1, line - 1), min(len(lines), line) + 1):
                problem.append("  %4d | %s" % (number, lines[number - 1][:90]))
        problem += [
            "  흔한 원인:",
            "    - 쌍과 쌍 사이 쉼표가 빠짐    [\"A\", \"B\"] [\"C\", \"D\"]  ->  , 필요",
            "    - 마지막 쌍 뒤에 쉼표가 남음   [\"C\", \"D\"],]  ->  , 지우기",
            "    - 따옴표가 “ ” 로 바뀜         -> 키보드의 \" 로",
            "    - 값을 파일 맨 끝 } 뒤에 붙임 -> 이미 있는 줄의 값을 고치기"]
        return None, problem


def load_config(part, log):
    """
    설정을 읽는다. 파일이 **있는데 읽을 수 없으면 None** - 실행하지 않는다.

    dry_run 을 false 로 고쳤는데 쉼표 하나 틀려 기본값(dry_run)으로 돌면,
    아무것도 안 만들어진 이유를 한참 찾게 된다.
    """
    config = dict(DEFAULTS)
    for directory in search_directories(part):
        path = os.path.join(directory, CONFIG_FILENAME)
        if os.path.isfile(path):
            data, problem = read_json(path)
            if problem or not isinstance(data, dict):
                log.w("")
                log.w("[멈춤] 설정 파일을 읽지 못해 실행하지 않았습니다.")
                log.w("  파일: %s" % path)
                for line in problem or ["{ ... } 모양이 아닙니다"]:
                    log.w("  %s" % line)
                log.w("")
                log.w("  고친 뒤 다시 실행해 주세요. 모델은 그대로입니다.")
                return None
            config.update(data)
            log.w("  설정   : %s" % path)
            if REPAIRS:
                log.w("  [주의] 설정 파일의 문법 실수를 고쳐서 읽었습니다 (파일은 그대로):")
                for fix in REPAIRS[:6]:
                    log.w("           - %s" % fix)
                log.w("         메모장에서 그 줄을 고치시면 이 안내가 사라집니다.")
            return config
    log.w("  설정   : (기본값)")
    return config


def joints_directories(part, session=None):
    """
    조인트 목록(nx_bolt_scan_joints.csv)을 찾을 폴더들.

    nx_boltscan.py 는 결과를 **설정의 output_dir -> 스캔 저널 폴더 -> 설계
    .prt 폴더** 에 쓴다. 이 저널과 폴더가 다를 수 있으므로 그곳들을 다 본다:
    .sim 폴더, 이 저널 폴더와 ../config, ../Coupling/config, bolt_scan.json 의 output_dir,
    세션에 열린 part(설계 .prt 등) 의 폴더, 현재 폴더.
    """
    dirs = list(search_directories(part))
    for directory in list(dirs):
        for name in ("bolt_scan.json", os.path.join("config", "bolt_scan.json")):
            candidate = os.path.join(directory, name)
            if not os.path.isfile(candidate):
                continue
            data, _ = read_json(candidate)
            output = (data or {}).get("output_dir") if isinstance(data, dict) \
                else None
            if output:
                dirs.append("%s" % output)
    collection = get_attr(session, "Parts") if session is not None else None
    if collection is not None:
        try:
            for other in collection:
                path = get_attr(other, "FullPath")
                if path:
                    dirs.append(os.path.dirname("%s" % path))
        except Exception:
            pass
    try:
        dirs.append(os.getcwd())
    except Exception:
        pass
    unique = []
    for directory in dirs:
        if directory and os.path.isdir(directory) and directory not in unique:
            unique.append(directory)
    return unique


SCAN_FILENAME = "nx_boltscan.py"


def find_scan(config):
    """nx_boltscan.py 의 경로. 설정의 scan_path, 없으면 이 저널과 같은 폴더."""
    candidates = []
    if config.get("scan_path"):
        candidates.append("%s" % config["scan_path"])
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(here, SCAN_FILENAME))
    except Exception:
        pass
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def run_bolt_scan(config, log):
    """
    nx_boltscan.py 를 이 자리에서 실행해 조인트 목록을 새로 만든다.
    성공하면 True. 볼트 스캔의 결과([요약] 포함)도 같은 창에 나온다.
    """
    path = find_scan(config)
    if path is None:
        log.w("  [오류] %s 를 찾지 못했습니다. 이 저널과 같은 폴더에 두시거나"
              % SCAN_FILENAME)
        log.w("         Coupling/config/%s 의 scan_path 에 경로를 적어 주세요." % CONFIG_FILENAME)
        log.w("         (이미 있는 조인트 목록으로 만들려면 run_scan: false)")
        return False
    log.section("1 단계: 볼트 스캔 - %s" % path)
    try:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("nx_bolt_scan_run", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except ImportError:
            import imp
            module = imp.load_source("nx_bolt_scan_run", path)
        module.main()
    except Exception as exc:
        log.w("")
        log.w("  [오류] 볼트 스캔이 실패했습니다: %s" % ("%s" % exc).splitlines()[0][:120])
        for line in traceback.format_exc().splitlines()[-4:]:
            log.w("         %s" % line)
        log.w("         예전 조인트 목록으로 만들지 않고 멈춥니다.")
        return False
    log.section("2 단계: 그룹 / Thermal Coupling")
    return True


#: 마지막으로 읽은 조인트 목록 파일 - 옆의 맞닿은 면 윤곽 파일을 찾는 데 쓴다
LAST_JOINTS = {"path": ""}
FACES_FILENAME = "nx_bolt_scan_faces.csv"


def load_footprints(log):
    """
    nx_bolt_scan 이 조인트 목록 옆에 쓴 **맞닿은 면 윤곽** (nx_bolt_scan_faces.csv).
    {pair: {"primary", "secondary", "bolts": {볼트 번호(0부터): 격자}}}.
    조인트 목록과 같은 스캔에서 나온 것만 쓴다 (조인트 목록보다 오래되면 안 씀).
    """
    path = LAST_JOINTS.get("path") or ""
    faces = os.path.join(os.path.dirname(path), FACES_FILENAME) if path else ""
    if not faces or not os.path.isfile(faces):
        return None, "파일 없음 (nx_boltscan.py 를 새로 받아 주세요)"
    if os.path.getmtime(faces) < os.path.getmtime(path) - 120.0:
        return None, "조인트 목록보다 오래됨 - 안 씀"
    result = {}
    with io.open(faces, encoding="utf-8-sig") as fh:
        header = None
        for line in fh:
            cells = split_csv(line.rstrip("\r\n"))
            if not any(cells):
                continue
            if header is None:
                header = [cell.strip().lower() for cell in cells]
                continue
            row = dict((column, cells[index].strip() if index < len(cells)
                        else "") for index, column in enumerate(header))
            try:
                grid = {
                    "point": tuple(float(v) for v in row["point"].split(",")),
                    "axis": tuple(float(v) for v in row["axis"].split(",")),
                    "u": tuple(float(v) for v in row["u"].split(",")),
                    "half": float(row["half"]),
                    "cell": float(row["cell"]),
                    "area": float(row.get("contact_mm2") or 0.0),
                    "rows": [[tuple(int(v) / 10.0 for v in piece.split(":"))
                              for piece in text.split(",") if piece]
                             for text in row["rows"].split("/")],
                }
                number = int(row["bolt"]) - 1
            except (KeyError, ValueError):
                continue
            axis, u = grid["axis"], grid["u"]
            grid["v"] = (axis[1] * u[2] - axis[2] * u[1],
                         axis[2] * u[0] - axis[0] * u[2],
                         axis[0] * u[1] - axis[1] * u[0])
            entry = result.setdefault(row.get("pair") or "", {
                "primary": row.get("primary") or "",
                "secondary": row.get("secondary") or "", "bolts": {}})
            entry["bolts"][number] = grid
    log.w("  맞닿은 면 윤곽: %s (조인트 %d 개)" % (faces, len(result)))
    return result, ""


CONTACTS_FILENAME = "nx_bolt_scan_contacts.csv"


def load_bond_patches(log):
    """
    본딩 조인트의 **설계 접촉면** - nx_bolt_scan 이 조인트 목록 옆에 쓴
    nx_bolt_scan_contacts.csv 중 pair 가 적힌 행. ({pair: [면]}, 못 쓴 이유).
    면 = {first, second, sides, thickness, point, normal, u, v, cell, width, rows, area,
    shape, radius}: point 가 격자의 왼쪽 아래 (두 면 가운데 높이), x = u, y = normal x u 방향.
    원통 (shape = cylinder, 2.8) 이면 point 는 축 위 격자 아래 끝, normal 은 축, u 는 x = 0
    인 반지름 방향, x = 원둘레 길이 (u 에서 v = normal x u 쪽으로), y = 축 높이.
    """
    path = LAST_JOINTS.get("path") or ""
    contacts = os.path.join(os.path.dirname(path), CONTACTS_FILENAME) if path else ""
    if not contacts or not os.path.isfile(contacts):
        return {}, "%s 없음 (nx_boltscan.py 를 새로 받아 주세요)" % CONTACTS_FILENAME
    if os.path.getmtime(contacts) < os.path.getmtime(path) - 120.0:
        return {}, "%s 가 조인트 목록보다 오래됨 - 안 씀" % CONTACTS_FILENAME
    result = {}
    with io.open(contacts, encoding="utf-8-sig") as fh:
        header = None
        for line in fh:
            cells = split_csv(line.rstrip("\r\n"))
            if not any(cells):
                continue
            if header is None:
                header = [cell.strip().lower() for cell in cells]
                continue
            row = dict((column, cells[index].strip() if index < len(cells)
                        else "") for index, column in enumerate(header))
            if not row.get("pair"):
                continue
            try:
                normal = tuple(float(v) for v in row["normal"].split(","))
                u = tuple(float(v) for v in row["u"].split(","))
                patch = {
                    "first": row.get("first") or "", "second": row.get("second") or "",
                    "sides": tuple(int(float(row.get(key) or 0))
                                   for key in ("first_side", "second_side")),
                    "thickness": tuple(float(row[key]) if row.get(key) else None
                                       for key in ("first_mm", "second_mm")),
                    "point": tuple(float(v) for v in row["point"].split(",")),
                    "normal": normal, "u": u,
                    "v": (normal[1] * u[2] - normal[2] * u[1],
                          normal[2] * u[0] - normal[0] * u[2],
                          normal[0] * u[1] - normal[1] * u[0]),
                    "cell": float(row["cell"]), "width": float(row["width"]),
                    "area": float(row.get("area_mm2") or 0.0),
                    "rows": [[tuple(int(v) / 10.0 for v in piece.split(":"))
                              for piece in text.split(",") if piece]
                             for text in row["rows"].split("/")],
                    "shape": (row.get("shape") or "plane").lower(),
                    "radius": float(row["radius"]) if row.get("radius") else None,
                    "gap": float(row.get("gap_mm") or 0.0),
                }
            except (KeyError, ValueError):
                continue
            if patch["shape"] == "cylinder" and not patch["radius"]:
                continue
            result.setdefault(row["pair"], []).append(patch)
    log.w("  설계 접촉면: %s (본딩 조인트 %d 개)" % (contacts, len(result)))
    return result, ""


def patch_place(patch, point):
    """
    점의 접촉면 자리 (높이, x, y, 그 자리의 법선). 높이는 접촉면에서 normal 쪽으로 잰
    거리. 원통이면 반지름 방향 (바깥 +) 으로 잰 거리이고, 법선은 그 점의 반지름 방향.
    축 위의 점이면 None.
    """
    offset = tuple(point[k] - patch["point"][k] for k in range(3))
    normal, u, v = patch["normal"], patch["u"], patch["v"]
    if patch.get("shape") == "cylinder":
        along = sum(offset[k] * normal[k] for k in range(3))
        a = sum(offset[k] * u[k] for k in range(3))
        b = sum(offset[k] * v[k] for k in range(3))
        radius = math.hypot(a, b)
        if radius < 1e-9:
            return None
        angle = math.atan2(b, a) % (2.0 * math.pi)
        return (radius - patch["radius"], patch["radius"] * angle, along,
                tuple((a * u[k] + b * v[k]) / radius for k in range(3)))
    return (sum(offset[k] * normal[k] for k in range(3)),
            sum(offset[k] * u[k] for k in range(3)),
            sum(offset[k] * v[k] for k in range(3)), normal)


def patch_middle(patch):
    """(3.5) 설계 접촉면의 무게중심 (3D) - 원통이면 원통 위의 점. 로그에서 설계와 대조."""
    rows, cell = patch["rows"], patch["cell"]
    total = sx = sy = 0.0
    for index, row in enumerate(rows):
        for low, high in row:
            total += high - low
            sx += (high - low) * (low + high) / 2.0
            sy += (high - low) * (index + 0.5) * cell
    if total <= 0:
        return tuple(patch["point"])
    x, y = sx / total, sy / total
    point, normal, u, v = patch["point"], patch["normal"], patch["u"], patch["v"]
    if patch.get("shape") == "cylinder" and patch.get("radius"):
        theta = x / patch["radius"]
        return tuple(point[k] + y * normal[k] + patch["radius"] * (
            math.cos(theta) * u[k] + math.sin(theta) * v[k]) for k in range(3))
    return tuple(point[k] + x * u[k] + y * v[k] for k in range(3))


def in_patch(patch, x, y, slack):
    """접촉면 격자의 (x, y) 가 접촉 영역 안인가 (slack 만큼 넓혀). 원통은 한 바퀴 감아서도."""
    rows, cell = patch["rows"], patch["cell"]
    spots = [x]
    if patch.get("shape") == "cylinder":
        spots.append(x - 2.0 * math.pi * patch["radius"])
    for x in spots:
        if x < -slack or y < -slack or x > patch["width"] + slack or \
                y > len(rows) * cell + slack:
            continue
        first = int(math.floor((y - slack) / cell))
        last = int(math.floor((y + slack) / cell))
        for index in range(max(first, 0), min(last, len(rows) - 1) + 1):
            for low, high in rows[index]:
                if low - slack <= x <= high + slack:
                    return True
    return False


def bond_side(patch, part_name):
    """
    이 부품이 접촉면의 어느 쪽인가: (방향 -1/+1, 두께 mm 또는 None). 아니면 None.
    원통에서 쪽을 모르면 방향 0 (양쪽에서 가장 가까운 층).
    """
    key = loose_name(part_name)
    for number, name in enumerate((patch["first"], patch["second"])):
        if name == part_name or (key and loose_name(name) == key):
            sign = patch["sides"][number]
            if not sign and patch.get("shape") != "cylinder":
                sign = -1 if number == 0 else 1
            return sign, patch["thickness"][number]
    return None


def bond_elements(elements, patches, part_name, config, index, report):
    """
    본딩 조인트 한쪽 (part_name) 의 요소 - (요소들, "FEM" 또는 ""). 그 부품 FEM 의
    2D 요소 중 **설계 접촉면 위의 맞닿은 면**:
      - 접촉면과 나란하고 (face_angle 안 - 원통이면 그 자리의 반지름 방향과)
      - 접촉면에서 이 부품 쪽으로 두께 + slab_tolerance 안 (반대쪽은 slab_tolerance 까지).
        원통은 두께를 모르므로 bond_reach, 쪽을 모르면 양쪽
      - 접촉면 격자 안 (outline_slack 또는 요소 크기의 반만큼 넓혀 - 걸친 요소)
      - 접촉면마다 가장 가까운 층만 (± face_layer_tolerance) - Surface Coating 한 솔리드의
        맞은편 면 · 구멍 벽은 빠진다
    """
    pool, how = fem_pool(elements, part_name, index, report)
    report["pool"] = pool
    limit = math.cos(math.radians(float(config.get("face_angle", 20.0))))
    tolerance = float(config.get("slab_tolerance", 1.0))
    layer = float(config.get("face_layer_tolerance", 0.3))
    slack = float(config.get("outline_slack", 0.3))
    reach = float(config.get("bond_reach", 5.0))
    chosen, seen = [], set()
    for patch in patches:
        found = bond_side(patch, part_name)
        if found is None:
            continue
        sign, thickness = found
        thickness = thickness if thickness else reach
        candidates = []
        for item in pool:
            facing = item.get("normal")
            place = patch_place(patch, item["centroid"]) if facing else None
            if place is None:
                continue
            height, x, y, normal = place
            if abs(sum(facing[k] * normal[k] for k in range(3))) < limit:
                continue
            if sign:
                height *= sign
                if height < -tolerance or height > thickness + tolerance:
                    continue
            elif abs(height) > thickness + tolerance:
                continue
            if not in_patch(patch, x, y, max(slack, 0.5 * item.get("size", 0.0))):
                continue
            candidates.append((abs(height), item))
        if not candidates:
            continue
        nearest = min(distance for distance, _ in candidates)
        for distance, item in candidates:
            if distance <= nearest + layer and id(item) not in seen:
                seen.add(id(item))
                chosen.append(item)
    return chosen, how


def bond_depth(chosen, patches):
    """고른 요소가 설계 접촉면에서 떨어진 거리의 평균 (mm, 요소마다 가장 가까운 접촉면)."""
    values = []
    for item in chosen:
        best = None
        for patch in patches:
            place = patch_place(patch, item["centroid"])
            if place is not None and in_patch(patch, place[1], place[2],
                                              max(1.0, item.get("size", 0.0))):
                best = abs(place[0]) if best is None else min(best, abs(place[0]))
        if best is not None:
            values.append(best)
    return sum(values) / len(values) if values else None


#: Surface Coating 메시 이름 - 코팅 쉘은 솔리드 겉면 위 (중립면이 아님)
COAT_MESH = re.compile(r"(^|[^a-z0-9])sc[_ ]?mesh|surface[_ ]?coat|coat", re.I)

#: (3.4) 설계에서는 맞닿았지만 FEM 에서는 떨어져 본딩하지 않은 쌍 [(pair, 벌어진 틈 mm)]
BOND_APART = []


def bond_fem_apart(sides, layers, depths, gap, limit):
    """
    (3.4) 설계 (.prt) 에서 맞닿은 본딩 쌍이 FEM 에서는 떨어졌나. 두 쪽이 고른 층 (접촉면에서
    잰 거리) 에서 그 쪽이 설명되는 만큼 - 코팅 쉘 (sc_mesh · Surface Coat) 은 0, 그 밖의 쉘은
    중립면일 수 있어 설계 두께의 반 - 을 빼고 설계 틈도 뺀 것이 limit (mm) 보다 크면
    (벌어진 틈, [쪽마다 설명]), 아니면 (None, 설명). 두께를 모르는 쉘 쪽은 보지 않는다.
    """
    notes, excess = [], 0.0
    for chosen, layer, depth in zip(sides, layers, depths):
        if layer is None or not chosen:
            notes.append("?")
            continue
        coat = 2 * sum(1 for item in chosen if COAT_MESH.search(item.get("owner") or "")) \
            >= len(chosen)
        thickness = depth[1] if depth and depth[1] else None
        if coat:
            excess += layer
            notes.append("코팅 쉘 %.2f" % layer)
        elif thickness:
            excess += max(0.0, layer - 0.5 * thickness)
            notes.append("쉘 %.2f (두께 반 %.2f)" % (layer, 0.5 * thickness))
        else:
            notes.append("쉘 %.2f (두께 모름 - 안 봄)" % layer)
    excess -= gap
    return (excess if limit > 0 and excess > limit else None), notes


def split_bond_shared(first, second, patches, names, pools, reach=5.0):
    """
    본딩 조인트의 두 쪽에 다 든 요소 (한 FEM 안의 두 부품 - 맞닿은 면의 코팅 쉘이 같은
    자리) 를 메시로 가른다: 메시(2D Collector) 마다 접촉면 둘레 요소의 평균 높이가 그 부품
    쪽 (코팅은 솔리드마다 메시가 따로 - 아래 부품 메시는 접촉면 아래에). 못 가르면 뺀다.
    둘레 요소가 모두 접촉면 위 (핀의 코팅은 원통 면뿐) 면 reach 만큼 넓혀 끝면까지 본다.
    (first, second, 가른 수, 뺀 수)
    """
    shared = set(id(item) for item in first) & set(id(item) for item in second)
    if not shared or not patches:
        return first, second, 0, 0
    patch = patches[0]
    signs = [bond_side(patch, name) for name in names]
    if None in signs or not signs[0][0] or not signs[1][0]:
        return ([item for item in first if id(item) not in shared],
                [item for item in second if id(item) not in shared], 0, len(shared))
    heights, wide = {}, {}
    seen = set()
    for item in list(pools[0]) + list(pools[1]):
        if id(item) in seen:
            continue
        seen.add(id(item))
        place = patch_place(patch, item["centroid"])
        if place is None:
            continue
        # 높이는 꼭짓점 (절점) 의 평균 - 원통 위 요소의 중심은 현만큼 안으로 처진다
        corners = [patch_place(patch, corner) for corner in item.get("corners") or ()]
        corners = [corner[0] for corner in corners if corner is not None]
        height = sum(corners) / len(corners) if corners else place[0]
        key = (item.get("file") or "", item.get("mesh") or "")
        if in_patch(patch, place[1], place[2], max(1.0, item.get("size", 0.0))):
            heights.setdefault(key, []).append(height)
        if abs(height) <= reach and in_patch(patch, place[1], place[2],
                                             max(reach, item.get("size", 0.0))):
            wide.setdefault(key, []).append(height)
    mean = {}
    for key in set(heights) | set(wide):
        for values in (heights.get(key), wide.get(key)):
            if values and abs(sum(values) / len(values)) >= 1e-3:
                mean[key] = sum(values) / len(values)
                break
    owner = {}
    for item in first + second:
        if id(item) in shared:
            value = mean.get((item.get("file") or "", item.get("mesh") or ""))
            if value is None or abs(value) < 1e-3:
                owner[id(item)] = None
            else:
                side = 1 if value > 0 else -1
                owner[id(item)] = 0 if side == signs[0][0] else \
                    (1 if side == signs[1][0] else None)
    kept_first = [item for item in first
                  if id(item) not in shared or owner.get(id(item)) == 0]
    kept_second = [item for item in second
                   if id(item) not in shared or owner.get(id(item)) == 1]
    dropped = sum(1 for key in shared if owner.get(key) is None)
    return kept_first, kept_second, len(shared) - dropped, dropped


def corner_key(point):
    """절점 좌표를 맞춰 보는 열쇠 (0.001mm 로 반올림) - 이웃 요소가 절점을 같이 쓰는가."""
    return tuple(int(round(value * 1000.0)) for value in point)


def point_in_grids(position, grids, slack):
    """점이 맞닿은 면 윤곽(격자) 안인가. True / False, 어느 격자에도 안 들면 None."""
    verdict = None
    for grid in grids:
        offset = [position[k] - grid["point"][k] for k in range(3)]
        x = sum(offset[k] * grid["u"][k] for k in range(3))
        y = sum(offset[k] * grid["v"][k] for k in range(3))
        half, cell = grid["half"], grid["cell"]
        if abs(x) > half or abs(y) > half:
            continue
        verdict = False
        first = int(math.floor((y - slack + half) / cell))
        last = int(math.floor((y + slack + half) / cell))
        for index in range(max(first, 0), min(last, len(grid["rows"]) - 1) + 1):
            if any(low - slack <= x <= high + slack
                   for low, high in grid["rows"][index]):
                return True
    return verdict


def in_footprint(item, grids, slack, share=0.25):
    """
    요소가 맞닿은 면 윤곽(격자) 안인가. True / False, 어느 볼트의 격자에도 안 들면
    None (격자 밖 - 모름).

    중심이 안이면 안. 아니면 요소 안쪽의 점 8 개 (꼭짓점 · 변 가운데를 중심 쪽으로
    20% 당긴 것) 중 share 이상이 윤곽 안이면 안 - 섬(보스) 가장자리에 걸친 요소는
    중심이 윤곽 밖이어도 넣는다. 윤곽 옆에 붙기만 한 요소는 당긴 점이 다 밖이다.
    """
    verdict = point_in_grids(item["centroid"], grids, slack)
    if verdict is not False:
        return verdict
    corners = item.get("corners") or []
    if len(corners) < 3:
        return verdict
    center = item["centroid"]
    marks = list(corners) + [tuple((corners[index][k] + corners[index - 1][k]) / 2.0
                                   for k in range(3))
                             for index in range(len(corners))]
    inside = 0
    for mark in marks:
        pulled = tuple(center[k] + 0.8 * (mark[k] - center[k]) for k in range(3))
        if point_in_grids(pulled, grids, 0.0):
            inside += 1
    return True if inside >= share * len(marks) else verdict


def point_in_polygon(x, y, polygon):
    """평면 다각형 [(x, y), ...] 안의 점인가 (짝홀 규칙)."""
    inside = False
    count = len(polygon)
    for index in range(count):
        (x0, y0), (x1, y1) = polygon[index - 1], polygon[index]
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def touches_outline(item, grid):
    """
    (3.4) 요소 면 (꼭짓점 다각형을 윤곽 평면에 투영) 안에 윤곽 칸 가운데가 하나라도 드는가 -
    요소가 섬 (보스) 보다 커서 중심도 안쪽 점도 윤곽 밖인 요소. 윤곽에 걸친 요소다.
    """
    corners = item.get("corners") or []
    if len(corners) < 3:
        return False
    polygon = []
    for corner in corners:
        offset = [corner[k] - grid["point"][k] for k in range(3)]
        polygon.append((sum(offset[k] * grid["u"][k] for k in range(3)),
                        sum(offset[k] * grid["v"][k] for k in range(3))))
    xs, ys = [point[0] for point in polygon], [point[1] for point in polygon]
    half, cell, rows = grid["half"], grid["cell"], grid["rows"]
    first = max(0, int(math.floor((min(ys) + half) / cell)))
    last = min(len(rows) - 1, int(math.floor((max(ys) + half) / cell)))
    for index in range(first, last + 1):
        y = -half + (index + 0.5) * cell
        for low, high in rows[index]:
            start, end = max(low, min(xs)), min(high, max(xs))
            if start > end:
                continue
            count = max(1, int(math.ceil((end - start) / cell)))
            for step in range(count + 1):
                if point_in_polygon(start + (end - start) * step / float(count), y, polygon):
                    return True
    return False


def load_joints(part, log, config=None, fresh_since=None):
    """
    nx_boltscan.py 가 만든 조인트 목록을 읽는다.

    여러 곳에 있으면 **가장 최근에 만든 것**을 쓰고 그렇다고 알린다.
    못 찾으면 어디를 찾아봤는지 보여 준다. fresh_since 를 주면 그 시각
    이후에 만든 것만 쓴다 (방금 돌린 스캔의 결과만).
    """
    explicit = (config or {}).get("joints_path") or ""
    session = get_attr(NXOpen, "Session")
    session = session.GetSession() if session is not None else None
    directories = joints_directories(part, session)
    if explicit:
        paths = [explicit] if fresh_since is None or (
            os.path.isfile(explicit)
            and os.path.getmtime(explicit) >= fresh_since - 2.0) else []
    else:
        paths = [os.path.join(directory, JOINTS_FILENAME)
                 for directory in directories]
        paths = sorted((path for path in paths if os.path.isfile(path)),
                       key=lambda path: -os.path.getmtime(path))
        if fresh_since is not None:
            fresh = [path for path in paths
                     if os.path.getmtime(path) >= fresh_since - 2.0]
            if not fresh:
                log.w("  [오류] 볼트 스캔이 조인트 목록을 새로 만들지 못했습니다.")
                log.w("         위 1 단계의 [요약] 에서 원인을 보세요. 예전 목록%s 으로는"
                      % (" (%s)" % paths[0] if paths else ""))
                log.w("         만들지 않습니다.")
                return []
            paths = fresh
        if len(paths) > 1:
            log.w("  조인트 목록이 %d 곳에 있어 가장 최근 것을 씁니다 (나머지: %s)"
                  % (len(paths), ", ".join(paths[1:3])))

    for path in paths:
        if not path or not os.path.isfile(path):
            continue
        rows = []
        with io.open(path, encoding="utf-8-sig") as fh:
            header = None
            for line in fh:
                cells = split_csv(line.rstrip("\n"))
                if not any(cells):
                    continue
                if header is None:
                    header = [c.strip().lower() for c in cells]
                    continue
                row = {}
                for index, column in enumerate(header):
                    row[column] = cells[index].strip() if index < len(cells) else ""
                rows.append(row)
        LAST_JOINTS["path"] = path
        log.w("  조인트 : %s (%d 행, %s 에 만듦)"
              % (path, len(rows), time.strftime(
                  "%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(path)))))
        return rows
    if explicit:
        log.w("  [오류] joints_path 에 지정한 파일이 없%s: %s"
              % ("거나 방금 만든 것이 아닙니다" if fresh_since is not None
                 else "습니다", explicit))
        return []
    log.w("  [오류] %s 를 찾지 못했습니다. 찾아본 폴더:" % JOINTS_FILENAME)
    for directory in directories:
        log.w("           %s" % directory)
    log.w("         처음이면 nx_boltscan.py 를 먼저 실행해 주세요. 실행했다면")
    log.w("         nx_boltscan.py 가 [결과 파일] 에 '저장 : ...joints.csv' 로 알려 준")
    log.w("         폴더를 Coupling/config/create_couplings.json 의 joints_path 에 적어 주시거나,")
    log.w("         그 파일을 위 폴더 중 하나(.sim 폴더나 이 저널 폴더)로 옮겨 주세요.")
    return []


def split_csv(line):
    """따옴표를 지키며 한 줄을 자른다."""
    cells = []
    current = []
    quoted = False
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"':
            if quoted and index + 1 < len(line) and line[index + 1] == '"':
                current.append('"')
                index += 1
            else:
                quoted = not quoted
        elif char == "," and not quoted:
            cells.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    cells.append("".join(current))
    return cells


# --------------------------------------------------------------------------
# 메시 요소 모으기
# --------------------------------------------------------------------------
def fem_display_name(text):
    """FEM 파일 이름을 조인트에 쓰는 이름으로 (nx_bolt_scan 과 같은 규칙)."""
    base = os.path.basename(("%s" % (text or "")).replace("\\", "/"))
    base = re.sub(r"\.(prt|fem|afm|sim)$", "", base, flags=re.I)
    changed = True
    while changed and base:
        changed = False
        for pattern in FEM_SUFFIXES:
            trimmed = re.sub("(?:%s)$" % pattern, "", base, flags=re.I)
            if trimmed != base and trimmed.strip():
                base, changed = trimmed, True
    return base.strip()


def fem_key(name):
    return re.sub(r"\s+", "", "%s" % (name or "")).upper()


def occurrence_fem(occurrence):
    """
    FE 모델 occurrence 가 담은 FEM 의 (이름, 어셈블리 FEM 인가).
    occurrence -> Prototype(FEModel) -> OwningPart -> FullPath (녹화로 확인된 고리).
    """
    for name in ("Prototype", "FEModel"):
        model = get_attr(occurrence, name)
        owner = get_attr(model, "OwningPart") if model is not None else None
        path = get_attr(owner, "FullPath") if owner is not None else None
        if path:
            return fem_display_name(path), ("%s" % path).lower().endswith(".afm")
    return "", False


def occurrence_file(occurrence):
    """
    FE 모델 occurrence 의 FEM **파일** 이름 (확장자만 뗌: "STS_PCB1_fem2").
    FEM 이름(occurrence_fem)은 _fem1 · _fem2 꼬리를 떼서 같은 부품 파일로 만든 FEM
    두 개가 같은 이름이 된다 - 요소를 가를 때는 파일로 본다.
    """
    for name in ("Prototype", "FEModel"):
        model = get_attr(occurrence, name)
        owner = get_attr(model, "OwningPart") if model is not None else None
        path = get_attr(owner, "FullPath") if owner is not None else None
        if path:
            text = ("%s" % path).replace("\\", "/")
            if text.upper().startswith("@DB/"):
                return text
            return re.sub(r"\.(prt|fem|afm|sim)$", "", os.path.basename(text),
                          flags=re.I)
    return ""


def loose_name(name):
    """이름을 견주기 좋게: #번호 · 버전 꼬리 · FEM 꼬리를 떼고 글자 · 숫자만 대문자로."""
    text = plain_fem_name(name)
    text = re.sub(r"\s*[\[(]\s*v?\d+(?:\.\d+)*\s*[\])]\s*$", "", text)
    text = fem_display_name(text) or text
    return re.sub(r"[^0-9A-Za-z\uac00-\ud7a3]", "", text).upper()


def occurrence_children(occurrence):
    """하위 occurrence 들 (어셈블리 FEM 안의 부품 FEM)."""
    for name in ("GetChildren", "GetChildOccurrences", "Children",
                 "ChildOccurrences"):
        value = get_attr(occurrence, name)
        if value is None:
            continue
        if callable(value):
            ok, value = call(value)
            if not ok:
                continue
        try:
            items = [item for item in list(value or []) if item is not None]
        except TypeError:
            continue
        if items:
            return items
    return []


def find_occurrences(part, log, notes):
    """
    .sim 의 FEModelOccurrence 를 **하위까지** 찾는다.

    녹화 저널: workSimPart.FindObject("FEModelOccurrence[139]")
    번호가 드문드문하고 139 처럼 커서, 넉넉히 훑는다 (nx_bolt_scan 과 같게).
    어셈블리 FEM 의 자식(부품 FEM)도 occurrence 의 하위로 모은다.
    """
    found, seen = [], set()

    def add(item):
        tag = get_attr(item, "Tag")
        marker = tag if tag is not None else id(item)
        if marker in seen:
            return False
        seen.add(marker)
        found.append(item)
        return True

    for name in ("FemodelOccurrences", "FEModelOccurrences"):
        collection = get_attr(part, name)
        if collection is None:
            continue
        try:
            items = list(collection)
        except Exception:
            continue
        if items:
            notes.add("FEModelOccurrence: part.%s" % name)
            for item in items:
                add(item)

    fn = get_attr(part, "FindObject")
    if callable(fn):
        before = len(found)
        misses = 0
        index = 0
        while index < 3000 and misses < 300:
            index += 1
            ok, item = call(fn, "FEModelOccurrence[%d]" % index)
            if ok and item is not None:
                add(item)
                misses = 0
            else:
                misses += 1
        if len(found) > before:
            notes.add('FEModelOccurrence: FindObject 로 %d 개' % (len(found) - before))

    queue = list(found)
    before = len(found)
    while queue:
        for child in occurrence_children(queue.pop()):
            if add(child):
                queue.append(child)
    if len(found) > before:
        notes.add("FEModelOccurrence: 하위 %d 개" % (len(found) - before))
    return found


def node_point(node):
    for attribute in ("Coordinates", "Position", "AsXyz"):
        value = get_attr(node, attribute)
        if value is None:
            continue
        point = (get_attr(value, "X"), get_attr(value, "Y"), get_attr(value, "Z"))
        if None not in point:
            return tuple(float(v) for v in point)
    return None


def element_points(element, notes):
    """요소의 절점 좌표들. 못 읽으면 []."""
    for name in ("GetNodes", "GetVertices"):
        fn = get_attr(element, name)
        if not callable(fn):
            continue
        ok, nodes = call(fn)
        if not ok or not nodes:
            continue
        points = [node_point(node) for node in nodes]
        points = [p for p in points if p is not None]
        if not points:
            notes.add("절점 좌표를 읽지 못함")
            return []
        notes.add("요소 중심: %s -> 절점 평균" % name)
        return points
    return []


def element_centroid(element, notes):
    """요소의 중심 좌표. 절점 좌표의 평균."""
    points = element_points(element, notes)
    if not points:
        return None
    count = float(len(points))
    return tuple(sum(p[k] for p in points) / count for k in range(3))


#: 요소 종류 이름으로 차원을 가른다 (NX 의 Shape · 요소 타입 이름).
SOLID_WORDS = re.compile(r"hex|tet|wedge|penta|pyra|brick|solid", re.I)
SHELL_WORDS = re.compile(r"quad|tri|shell|plate|membrane", re.I)
LINE_WORDS = re.compile(r"bar|beam|rod|line|spring|celas|rbe|spider", re.I)


def plane_normal(points):
    """절점들이 이루는 면의 단위 법선. 점이 한 줄 위뿐이면 None."""
    unique = []
    for point in points:
        if all(sum((point[k] - other[k]) ** 2 for k in range(3)) > 1e-12
               for other in unique):
            unique.append(point)
    if len(unique) < 3:
        return None
    origin = unique[0]
    best = None
    for i in range(1, len(unique)):
        first = [unique[i][k] - origin[k] for k in range(3)]
        for j in range(i + 1, len(unique)):
            second = [unique[j][k] - origin[k] for k in range(3)]
            cross = (first[1] * second[2] - first[2] * second[1],
                     first[2] * second[0] - first[0] * second[2],
                     first[0] * second[1] - first[1] * second[0])
            length = math.sqrt(sum(value * value for value in cross))
            if best is None or length > best[0]:
                best = (length, cross)
    if best is None or best[0] < 1e-12:
        return None
    return tuple(value / best[0] for value in best[1])


def mesh_dimension(element):
    """
    요소가 속한 메시로 본 차원. NX 는 메시가 Mesh3d · Mesh2d 이고, 기본 이름이
    '3d_mesh(1)' · '2d_mesh(1)', 컬렉터가 'Solid(1)' · 'ThinShell(1)' 이다.
    Surface Coating 으로 만든 쉘은 2D 다. 모르면 None.
    """
    holders = []
    for name in ("Mesh", "OwningMesh", "MeshCollector", "Collector"):
        holder = get_attr(element, name)
        if holder is not None:
            holders.append(holder)
            collector = get_attr(holder, "MeshCollector")
            if collector is not None:
                holders.append(collector)
    for holder in holders:
        kind = type(holder).__name__
        if re.search(r"mesh_?3d", kind, re.I):
            return 3
        if re.search(r"mesh_?2d", kind, re.I):
            return 2
        label = named(holder)
        if re.match(r"\s*3d[_ ]mesh|\s*solid\s*\(", label, re.I):
            return 3
        if re.match(r"\s*2d[_ ]mesh|\s*(thin\s*)?shell\s*\(|.*surface\s*coat",
                    label, re.I):
            return 2
    return None


def element_dimension(element, points, notes):
    """
    요소의 차원 (1, 2, 3). 모르면 None.

      1. 요소의 Shape · 타입 이름 (CTETRA, CHEXA, CQUAD4, Quad, Tet ...)
      2. 요소가 속한 메시 (Mesh3d/Mesh2d, 3d_mesh, Solid(1), Surface Coat ...)
      3. 절점이 한 평면 위에 있는지 (쉘은 평면, 솔리드는 벗어난 절점이 있다)
    """
    for name in ("Shape", "ElementType", "Type", "ElementTypeName", "Dimension"):
        value = get_attr(element, name)
        if value is None or callable(value):
            continue
        text = "%s" % value
        if re.search(r"3d|three", text, re.I) or SOLID_WORDS.search(text):
            notes.add("요소 차원: %s" % name)
            return 3
        if re.search(r"2d|two", text, re.I) or SHELL_WORDS.search(text):
            notes.add("요소 차원: %s" % name)
            return 2
        if re.search(r"1d|\bone\b", text, re.I) or LINE_WORDS.search(text):
            notes.add("요소 차원: %s" % name)
            return 1
    by_mesh = mesh_dimension(element)
    if by_mesh is not None:
        notes.add("요소 차원: 메시 종류 · 이름")
        return by_mesh
    unique = []
    for point in points:
        if all(sum((point[k] - other[k]) ** 2 for k in range(3)) > 1e-12
               for other in unique):
            unique.append(point)
    if len(unique) < 3:
        return 1 if len(unique) == 2 else None
    normal = plane_normal(unique)
    if normal is None:
        return 1
    notes.add("요소 차원: 절점이 한 평면인지")
    count = float(len(unique))
    center = [sum(p[k] for p in unique) / count for k in range(3)]
    size = max(math.sqrt(sum((p[k] - center[k]) ** 2 for k in range(3)))
               for p in unique)
    off = max(abs(sum((p[k] - center[k]) * normal[k] for k in range(3)))
              for p in unique)
    return 3 if off > 0.1 * size else 2


def element_sample(element):
    """NX 가 요소 종류를 어떻게 주는지 보이려는 표본 한 줄."""
    pieces = []
    for name in ("Shape", "ElementType", "Type"):
        value = get_attr(element, name)
        if value is not None and not callable(value):
            pieces.append("%s=%s" % (name, ("%s" % value)[:24]))
    mesh = get_attr(element, "Mesh")
    if mesh is not None:
        pieces.append("메시=%s(%s)" % (type(mesh).__name__, named(mesh)[:20]))
    return ", ".join(pieces) or "속성 없음"


def facing_normal(points):
    """
    절점 순서로 정한 요소의 법선 (쉘의 앞면 방향). Surface Coating 쉘은 솔리드
    바깥을 향한다 - 맞닿은 두 면이 같은 자리에 있어도 서로 반대를 본다.
    """
    corners = points[:4] if len(points) in (4, 8, 9) else points[:3]
    if len(corners) == 4:
        u = [corners[2][k] - corners[0][k] for k in range(3)]
        v = [corners[3][k] - corners[1][k] for k in range(3)]
    elif len(corners) == 3:
        u = [corners[1][k] - corners[0][k] for k in range(3)]
        v = [corners[2][k] - corners[0][k] for k in range(3)]
    else:
        return None
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
             u[0] * v[1] - u[1] * v[0])
    length = math.sqrt(sum(value * value for value in cross))
    return tuple(value / length for value in cross) if length > 1e-12 else None


def mesh_key(element):
    """요소가 속한 메시를 가를 열쇠 (메시마다 다르다). 모르면 ""."""
    for name in ("Mesh", "OwningMesh"):
        mesh = get_attr(element, name)
        if mesh is not None:
            tag = get_attr(mesh, "Tag")
            return "tag:%s" % tag if tag is not None else "id:%s" % id(mesh)
    return owner_name(element)


def element_area(points):
    """쉘 요소의 면적. 꼭짓점(3 · 4 개, 6 · 8 절점 요소는 앞의 꼭짓점)으로 부채꼴 합."""
    corners = points[:4] if len(points) in (4, 8, 9) else points[:3]
    if len(corners) < 3:
        return 0.0
    total = [0.0, 0.0, 0.0]
    origin = corners[0]
    for a, b in zip(corners[1:], corners[2:]):
        u = [a[k] - origin[k] for k in range(3)]
        v = [b[k] - origin[k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                 u[0] * v[1] - u[1] * v[0])
        total = [total[k] + cross[k] for k in range(3)]
    return 0.5 * math.sqrt(sum(value * value for value in total))


def owner_name(element):
    """요소가 속한 메시/컬렉터 이름. 부품과 맞춰 보기 위한 것."""
    for attribute in ("Mesh", "MeshCollector", "OwningMesh", "Collector"):
        holder = get_attr(element, attribute)
        if holder is not None:
            name = named(holder)
            if name:
                return name
    return ""


#: 요소를 모으며 뺀 것 {"3D 뺌": n, "1D 뺌": n}. 요약에 적는다.
ELEMENT_STATS = {}

#: FEM 파일마다 .sim 에 들어간 인스턴스 수 {fem_key(파일): n} (A1, A2 처럼 두 번)
FEM_INSTANCES = {}

#: FEM 이름마다 그 이름이 되는 FEM 파일들 {fem_key(이름): {파일}}.
#: STS_PCB1_fem1 · STS_PCB1_fem2 는 이름이 둘 다 STS_PCB1 이다.
FEM_FILES = {}


def collect_elements(occurrences, config, log, notes):
    """
    요소를 라벨로 훑어 (중심좌표, 소속이름) 과 함께 모은다.

    녹화 저널: fEModelOccurrence1.Find("Element[210]")
    """
    limit = int(config.get("element_label_limit", 200000))
    allowed_misses = int(config.get("element_label_misses", 500))
    dimensions = set(int(value) for value in
                     (config.get("element_dimensions") or []))
    ELEMENT_STATS.clear()

    elements = []
    seen = set()
    FEM_INSTANCES.clear()
    FEM_FILES.clear()
    for occurrence in occurrences:
        fem, is_afm = occurrence_fem(occurrence)
        if is_afm:
            continue            # 어셈블리 FEM 은 그릇이다 - 요소는 자식 FEM 에서
        source = occurrence_file(occurrence) or fem
        FEM_FILES.setdefault(fem_key(fem), set()).add(source)
        # 같은 FEM 이 두 번 들어간 것(똑같은 구조물 A1, A2)을 로그에서 가르려고
        instance = FEM_INSTANCES[fem_key(source)] = FEM_INSTANCES.get(
            fem_key(source), 0) + 1
        loose = (loose_name(source), loose_name(fem))
        fn = get_attr(occurrence, "Find")
        if not callable(fn):
            continue
        misses = 0
        label = 0
        while label < limit and misses < allowed_misses:
            label += 1
            ok, element = call(fn, "Element[%d]" % label)
            if not (ok and element is not None):
                misses += 1
                continue
            misses = 0
            marker = get_attr(element, "Tag")
            marker = marker if marker is not None else id(element)
            if marker in seen:
                continue
            seen.add(marker)
            points = element_points(element, notes)
            if not points:
                continue
            # 2D(쉘) 요소만. 3D(솔리드) · 1D · 차원을 모르는 요소는 넣지 않는다.
            if "_sample" not in ELEMENT_STATS:
                ELEMENT_STATS["_sample"] = element_sample(element)
            dimension = element_dimension(element, points, notes)
            if dimensions and dimension not in dimensions:
                key = "%dD 뺌" % dimension if dimension else "차원 모름 뺌"
                ELEMENT_STATS[key] = ELEMENT_STATS.get(key, 0) + 1
                continue
            ELEMENT_STATS["%sD" % dimension] = ELEMENT_STATS.get(
                "%sD" % dimension, 0) + 1
            count = float(len(points))
            centroid = tuple(sum(p[k] for p in points) / count for k in range(3))
            size = max(math.sqrt(sum((p[k] - centroid[k]) ** 2 for k in range(3)))
                       for p in points)
            elements.append({
                "element": element,
                "centroid": centroid,
                # 꼭짓점 (6 · 8 절점 요소는 앞의 꼭짓점) - 겹친 넓이를 잰다
                "corners": points[:4] if len(points) in (4, 8, 9)
                else points[:3],
                "instance": instance,
                "file": source,
                "loose": loose,
                "normal": plane_normal(points),
                "facing": facing_normal(points),
                "mesh": mesh_key(element),
                "area": element_area(points),
                "size": size,
                "owner": owner_name(element),
                "label": label,
                "fem": fem,
                "dimension": dimension,
            })
        if elements:
            notes.add('요소 얻기: Find("Element[n]")')
    return elements


def parse_points(text):
    """조인트 CSV 의 coordinates 열을 좌표 목록으로."""
    points = []
    for chunk in ("%s" % text).split("|"):
        parts = chunk.strip().split(",")
        if len(parts) != 3:
            continue
        try:
            points.append(tuple(float(value) for value in parts))
        except ValueError:
            continue
    return points


def parse_axes(text):
    """
    조인트 CSV 의 axes 열. 볼트마다 (축 방향, primary 구간, secondary 구간) 또는 None.
    "dx,dy,dz;아래,위;아래,위" 를 " | " 로 이은 것 (좌표 열과 같은 순서).
    """
    result = []
    for chunk in ("%s" % (text or "")).split("|"):
        pieces = chunk.strip().split(";")
        try:
            direction = tuple(float(value) for value in pieces[0].split(","))
            first = tuple(float(value) for value in pieces[1].split(","))
            second = tuple(float(value) for value in pieces[2].split(","))
        except (ValueError, IndexError):
            result.append(None)
            continue
        if len(direction) != 3 or len(first) != 2 or len(second) != 2:
            result.append(None)
            continue
        # 네 번째 (있으면): 두 끝이 맞닿은 자리와 방향 "위치,방향,위치,방향"
        levels = None
        if len(pieces) > 3:
            try:
                values = [float(value) for value in pieces[3].split(",")]
                if len(values) == 4:
                    levels = ((values[0], 1 if values[1] > 0 else -1),
                              (values[2], 1 if values[3] > 0 else -1))
            except ValueError:
                levels = None
        result.append((direction, first, second, levels) if levels
                      else (direction, first, second))
    return result if any(result) else []


def touch_of(axis, side):
    """
    이 쪽이 상대와 맞닿은 (자리, 방향) - 방향은 이 부품이 그 자리보다 아래면 -1,
    위면 +1. 스캔이 적어 주지 않았으면 두께 구간의 가운데로 어림한다.
    """
    if len(axis) > 3 and axis[3]:
        return axis[3][side]
    mine, other = axis[1 + side], axis[2 - side]
    below = (mine[0] + mine[1]) <= (other[0] + other[1])
    return (mine[1] if below else mine[0]), (-1 if below else 1)


def swapped_axis(axis):
    """Primary / Secondary 를 바꾼 축 정보."""
    if not axis:
        return axis
    if len(axis) > 3 and axis[3]:
        return (axis[0], axis[2], axis[1], (axis[3][1], axis[3][0]))
    return (axis[0], axis[2], axis[1])


def place(item, point, axis):
    """볼트 점 기준 요소 중심의 (축 방향 위치, 축에서 거리)."""
    offset = [item["centroid"][k] - point[k] for k in range(3)]
    along = sum(offset[k] * axis[k] for k in range(3))
    radial = math.sqrt(max(0.0, sum(value * value for value in offset)
                           - along * along))
    return along, radial


def element_index(elements):
    """
    요소를 이름으로 찾는 색인 - 조인트마다 요소 전체를 다시 훑지 않게 (한 번 만든다).
    {"loose": 느슨한 파일 · FEM 이름 -> 요소, "fem": FEM 열쇠 -> 요소,
     "loose_fem": 느슨한 FEM 이름 -> 요소}. 목록 안의 순서는 elements 의 순서.
    """
    index = {"loose": {}, "fem": {}, "loose_fem": {}}
    for item in elements:
        names = item.get("loose") or ()
        for name in set(names):
            index["loose"].setdefault(name, []).append(item)
        if item.get("fem"):
            index["fem"].setdefault(fem_key(item["fem"]), []).append(item)
        index["loose_fem"].setdefault((names or ("", ""))[1], []).append(item)
    return index


def fem_pool(elements, owner_hint, index, report):
    """
    조인트 끝 이름 (owner_hint) 의 부품 FEM 요소: (요소들, "FEM" 또는 ""). "FEM/부품" 인데
    .sim 에 부품 이름의 FEM 파일이 따로 있으면 그 파일 (report["own"]). 못 찾으면 전부.
    """
    text = "%s" % (owner_hint or "")
    # 조인트 끝 이름의 FEM 부분. 인스턴스 번호("#32")는 FEM 이름이 아니다.
    fem = fem_key(plain_fem_name(text.split("/")[0]))
    pool = []
    if "/" in text:
        part = loose_name(text.split("/")[-1])
        if part and part != loose_name(text.split("/")[0]):
            pool = list(index["loose"].get(part) or [])
            if pool:
                report["own"] = pool[0].get("file") or pool[0].get("fem")
    if not pool and fem:
        pool = list(index["fem"].get(fem) or [])
    if not pool and fem:
        # 버전 꼬리([1.1]) · 구분자만 다른 이름
        loose = loose_name(text.split("/")[0])
        pool = list(index["loose_fem"].get(loose) or []) if loose else []
    how = "FEM" if pool else ""
    return (pool, how) if pool else (elements, how)


def elements_near(elements, points, radius, owner_hint, limit, axes=None,
                  side=0, tolerance=1.0, report=None, index=None):
    """
    볼트 근처에서 이 쪽(Primary 0 / Secondary 1) 부품의 요소를 고른다.
    (고른 요소, 어떻게 좁혔나: "FEM" / "메시 이름" / "")

      1. 그 부품의 FEM 에 속한 요소만 본다. 조인트 이름 "A/1" 은 A 의 FEM 이다.
         (FEM 을 못 읽으면 전부 본다.)
      2. 축 정보(axes)가 있으면 볼트 축에서 radius 안 **그리고 그 부품의 두께
         구간 안** (± tolerance). 한 FEM 안의 두 부품(A/1, A/2)도 이것으로 갈린다.
         없으면 예전처럼 볼트 점에서 radius 안.
      3. 메시 이름에 부품 이름이 들어간 요소가 있으면 그것만.

    "FEM/부품" 인데 .sim 에 **부품 이름의 FEM 파일**이 따로 있으면 그 파일의 요소만
    (스캔이 하위 어셈블리 FEM 에 묶었어도 부품 자기 FEM 이 기준). 이름이 같은 FEM
    파일이 여럿(STS_PCB1_fem1 · _fem2) 이면 요소가 **이 부품의 두께 구간에 가장 잘
    맞는** 파일만. report 에 무엇을 했는지 적는다.
    """
    report = report if report is not None else {}
    index = index if index is not None else element_index(elements)
    pool, how = fem_pool(elements, owner_hint, index, report)

    def within(item):
        for index, point in enumerate(points):
            axis = axes[index] if axes and index < len(axes) else None
            if axis is not None:
                along, radial = place(item, point, axis[0])
                low, high = axis[1 + side]
                if radial <= radius and \
                        low - tolerance <= along <= high + tolerance:
                    return True
                continue
            distance = math.sqrt(sum((item["centroid"][k] - point[k]) ** 2
                                     for k in range(3)))
            if distance <= radius:
                return True
        return False

    matched = [item for item in pool if within(item)]
    # 한 FEM 파일 안에 부품마다 메시(2D Collector) 가 따로 있거나(PCB1 FEM 안의
    # DCDC · 판 · PCB), 이름이 같은 FEM 파일이 여럿이면, **이 부품의 두께 구간 안에
    # 있는 요소의 비율**이 높은 메시만 쓴다. 볼트 둘레(반경 안)의 그 메시 요소
    # 전부로 잰다 - 맞닿은 면만 보면 이웃 부품의 면도 구간 끝에 걸친다.
    groups = {}
    for item in matched:
        groups.setdefault((item.get("file") or "", item.get("mesh") or ""),
                          []).append(item)
    if len(groups) > 1 and axes and how == "FEM":
        # 두께 구간 **안쪽**은 1, 구간 끝 면 위는 0.5 로 센다. 이웃 부품을 Surface
        # Coating 한 면(DCDC 아랫면)은 이 부품 구간의 끝 면에만 걸친다.
        inside = dict((key, [0.0, 0]) for key in groups)
        for item in pool:
            key = (item.get("file") or "", item.get("mesh") or "")
            if key not in inside:
                continue
            verdict = None
            for index, point in enumerate(points):
                axis = axes[index] if index < len(axes) else None
                if axis is None:
                    continue
                along, radial = place(item, point, axis[0])
                if radial > radius:
                    continue
                low, high = axis[1 + side]
                slack = min(0.2, max(high - low, 0.0) / 4.0)
                if low + slack < along < high - slack:
                    score = 1.0
                elif low - slack <= along <= high + slack:
                    score = 0.5
                else:
                    score = 0.0
                verdict = score if verdict is None else max(verdict, score)
            if verdict is not None:
                inside[key][0] += verdict
                inside[key][1] += 1
        share = dict((key, value[0] / value[1] if value[1] else 0.0)
                     for key, value in inside.items())
        best = max(share.values())
        keep = set(key for key, value in share.items()
                   if value >= best - 0.3 and value >= 0.5 * best)
        if best >= 0.2 and len(keep) < len(groups):
            matched = [item for item in matched
                       if (item.get("file") or "", item.get("mesh") or "") in keep]

            def shown(key):
                items = groups[key]
                owner = items[0].get("owner") or ""
                return "%s%s %d%%" % (key[0], "/" + owner if owner else "",
                                     int(round(100 * share[key])))
            report["meshes"] = ([shown(key) for key in sorted(
                groups, key=lambda key: -share[key])],
                [shown(key) for key in sorted(keep, key=lambda key: -share[key])])
    # 가린 면 검사(first_facing)에 쓸 이 부품의 요소: 두께 구간과 상관없이.
    # 메시로 갈랐으면 남긴 메시만, 아니면 고른 요소의 FEM 파일 전부.
    groups_kept = set((item.get("file") or "", item.get("mesh") or "")
                      for item in matched)
    files_kept = set(key[0] for key in groups_kept)
    report["pool"] = [item for item in pool
                      if ((item.get("file") or "", item.get("mesh") or "")
                          in groups_kept if report.get("meshes")
                          else (item.get("file") or "") in files_kept)]
    hint = ("%s" % (owner_hint or "")).split("/")[-1].upper()
    if hint:
        named_items = [item for item in matched if hint in item["owner"].upper()]
        if named_items:
            matched = named_items
            how = how or "메시 이름"
    return (matched[:limit] if limit else matched), how


def plane_basis(axes):
    """볼트 축에 수직인 평면의 두 단위벡터. 축을 모르면 None."""
    axis = next((item[0] for item in axes or [] if item is not None), None)
    if axis is None:
        return None
    helper = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    first = (axis[1] * helper[2] - axis[2] * helper[1],
             axis[2] * helper[0] - axis[0] * helper[2],
             axis[0] * helper[1] - axis[1] * helper[0])
    length = math.sqrt(sum(value * value for value in first))
    first = tuple(value / length for value in first)
    second = (axis[1] * first[2] - axis[2] * first[1],
              axis[2] * first[0] - axis[0] * first[2],
              axis[0] * first[1] - axis[1] * first[0])
    return first, second


def flat_polygon(item, u, v):
    """요소의 꼭짓점을 볼트 축에서 내려다본 평면 (u, v) 의 반시계 다각형. 없으면 None."""
    corners = item.get("corners") or []
    polygon = [(sum(p[k] * u[k] for k in range(3)),
                sum(p[k] * v[k] for k in range(3))) for p in corners]
    if len(polygon) < 3:
        return None
    area = polygon_area(polygon)
    if abs(area) < 1e-12:
        return None
    return polygon if area > 0 else list(reversed(polygon))


def polygon_area(polygon):
    """부호 있는 넓이 (반시계면 +)."""
    return 0.5 * sum(polygon[i][0] * polygon[i - 1][1] -
                     polygon[i - 1][0] * polygon[i][1]
                     for i in range(len(polygon))) * -1.0


def clipped_area(subject, clip):
    """볼록 다각형 두 개가 포개진 넓이 (Sutherland-Hodgman, 둘 다 반시계)."""
    output = subject
    for index in range(len(clip)):
        a, b = clip[index - 1], clip[index]
        if not output:
            return 0.0
        edge = (b[0] - a[0], b[1] - a[1])

        def inside(point):
            return edge[0] * (point[1] - a[1]) - edge[1] * (point[0] - a[0]) \
                >= -1e-12

        def cut(p, q):
            d1 = edge[0] * (p[1] - a[1]) - edge[1] * (p[0] - a[0])
            d2 = edge[0] * (q[1] - a[1]) - edge[1] * (q[0] - a[0])
            t = d1 / (d1 - d2) if abs(d1 - d2) > 1e-18 else 0.0
            return (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))

        points, output = output, []
        previous = points[-1]
        for current in points:
            if inside(current):
                if not inside(previous):
                    output.append(cut(previous, current))
                output.append(current)
            elif inside(previous):
                output.append(cut(previous, current))
            previous = current
    return abs(polygon_area(output)) if len(output) >= 3 else 0.0


def overlapping(first, second, axes, factor, slack, rule="area", minimum=0.1):
    """
    짝 그룹에서 **서로 겹치는 요소만** 남긴다. (Primary, Secondary)

    볼트 축 방향으로 내려다보면 맞닿은 두 부품의 요소는 같은 자리에 포개진다.
    한쪽에만 있고 상대편이 없는 요소(큰 판의 볼트 둘레 중 상대 부품 밖)는
    열이 건너가지 않는 곳이다.

      area     : 요소 다각형을 내려다본 평면에서 실제로 포개 본다. 상대 요소 중
                 하나와 포개진 넓이가 **두 요소 중 작은 쪽 넓이의 minimum 배** 이상
                 이면 겹친 것. 옆에 붙어 있기만 한 요소는 빠진다.
      distance : 예전 방식 - 요소 크기(중심에서 가장 먼 절점)의 합 x factor
                 + slack 안에 상대 요소의 중심이 있으면 겹친 것 (넉넉하다).
    꼭짓점을 모르는 요소는 distance 로 본다.
    """
    basis = plane_basis(axes)
    if basis is None or not first or not second:
        return first, second
    u, v = basis

    def flat(item):
        c = item["centroid"]
        return (sum(c[k] * u[k] for k in range(3)),
                sum(c[k] * v[k] for k in range(3)))

    def prepared(items):
        result = []
        for item in items:
            polygon = flat_polygon(item, u, v) if rule == "area" else None
            box = None
            if polygon is not None:
                xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
                box = (min(xs), min(ys), max(xs), max(ys))
            result.append((item, flat(item), polygon, box,
                           abs(polygon_area(polygon)) if polygon else 0.0))
        return result

    one, two = prepared(first), prepared(second)
    # 상대 요소를 격자 칸에 넣어 두고 가까운 칸만 본다 (요소가 수백 개씩이라)
    largest = max([entry[0].get("size", 0.0) for entry in one + two] + [0.25])
    size = 2.0 * largest * max(factor, 1.0) + max(slack, 0.0)

    def cells(entries):
        table = {}
        for entry in entries:
            spot = entry[1]
            table.setdefault((int(spot[0] // size), int(spot[1] // size)),
                             []).append(entry)
        return table

    def near(entry, table):
        item, spot, polygon, box, area = entry
        cx, cy = int(spot[0] // size), int(spot[1] // size)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for other in table.get((cx + dx, cy + dy), ()):
                    o_item, o_spot, o_polygon, o_box, o_area = other
                    if polygon is not None and o_polygon is not None:
                        if box[2] < o_box[0] or o_box[2] < box[0] or \
                                box[3] < o_box[1] or o_box[3] < box[1]:
                            continue
                        shared = clipped_area(polygon, o_polygon)
                        if shared > 1e-9 and \
                                shared >= minimum * min(area, o_area):
                            return True
                        continue
                    reach = factor * (item.get("size", 0.0) +
                                      o_item.get("size", 0.0)) + slack
                    if (spot[0] - o_spot[0]) ** 2 + (spot[1] - o_spot[1]) ** 2 \
                            <= reach * reach:
                        return True
        return False

    table_one, table_two = cells(one), cells(two)
    kept_first = [entry[0] for entry in one if near(entry, table_two)]
    kept_second = [entry[0] for entry in two if near(entry, table_one)]
    return kept_first, kept_second


def contact_face(chosen, points, axes, side, radius, tolerance, angle,
                 layer, reach=5.0, report=None):
    """
    맞닿은 면 하나의 요소만. (남긴 요소, 뺀 수) - 못 좁히면 (chosen, None).

    볼트마다:
      1. 법선이 볼트 축과 angle 도 안인 요소 (축에 수직인 평평한 면). 구멍 벽 ·
         옆면은 법선이 축에 수직이라 빠진다.
      2. 상대 부품을 향한 면: 이 부품이 상대보다 축 아래쪽이면 윗면, 위쪽이면
         아랫면 자리에 가장 가까운 층 하나 (± layer). 중립면 하나뿐인 판은 그 층.
         그 자리에서 tolerance 안에 층이 여럿이면 **볼트 축에 가장 가까이까지
         요소가 있는 층**. 볼트가 조이는 면은 구멍을 둘러싼다 - 좁은 Rib 로
         조이는 부품은 반경이 Rib 를 넘어 본체 면까지 닿는데, 본체 면은 구멍에서
         떨어져 시작한다.
      3. 그렇게 고른 층이 볼트를 **두르지 않는데** (축에서 가장 가까운 요소가
         max(반경 x 0.4, 3mm) 보다 멀다) 목표에서 reach(mm) 안에 두르는 층이
         있으면 그 층. Rib 를 중립면(2D)으로 따면 Rib 요소는 맞닿은 면에서 Rib
         두께의 반만큼 떨어져, 더 가까운 본체 면이 골라졌다.
    report 에 볼트마다 (목표 위치, [(층 위치, 요소 수, 축에서 가장 가까운 거리)],
    고른 층) 을 적는다.
    """
    if not axes:
        return chosen, None
    cosine = math.cos(math.radians(angle))
    kept, seen = [], set()
    for index, point in enumerate(points):
        axis = axes[index] if index < len(axes) else None
        if axis is None:
            continue
        direction, mine, other = axis[0], axis[1 + side], axis[2 - side]
        # 목표 = 상대와 맞닿은 자리. 이 부품 쪽의 층만 본다 (맞닿은 자리 너머는
        # 상대 부품 안이다 - 사각 파이프 두 벽 사이에 판이 있으면 먼 벽).
        target, sign = touch_of(axis, side)
        known = len(axis) > 3 and bool(axis[3])
        beyond = min(1.0, max(other[1] - other[0], 0.1) / 2.0)
        flat = []
        for item in chosen:
            along, radial = place(item, point, direction)
            if radial > radius or not \
                    mine[0] - tolerance <= along <= mine[1] + tolerance:
                continue
            if known and sign * (along - target) < -beyond:
                continue
            normal = item.get("normal")
            if normal is None or abs(sum(normal[k] * direction[k]
                                         for k in range(3))) < cosine:
                continue
            flat.append((abs(along - target), along, item, radial))
        if not flat:
            continue
        layers = []     # [축 위치, 목표까지, 축에서 가장 가까운 요소, 요소 수]
        for gap, along, item, radial in sorted(flat, key=lambda entry: entry[1]):
            if layers and along - layers[-1][0] <= layer:
                layers[-1][2] = min(layers[-1][2], radial)
                layers[-1][1] = min(layers[-1][1], gap)
                layers[-1][3] += 1
                continue
            layers.append([along, gap, radial, 1])
        nearest = min(entry[1] for entry in layers)
        close = [entry for entry in layers if entry[1] <= nearest + tolerance]
        best = min(close, key=lambda entry: (round(entry[2] / 0.5), entry[1]))
        ring = max(0.4 * radius, 3.0)
        if best[2] > ring:
            ringing = [entry for entry in layers
                       if entry[2] <= ring and entry[1] <= reach]
            if ringing:
                best = min(ringing, key=lambda entry: entry[1])
        face = best[0]
        if report is not None:
            report.setdefault("layers", []).append(
                (target, [tuple(entry[:1] + entry[3:] + entry[2:3])
                          for entry in layers], face))
        for _, along, item, _ in flat:
            if abs(along - face) <= layer and id(item) not in seen:
                seen.add(id(item))
                kept.append(item)
    if not kept:
        return chosen, None
    return kept, len(chosen) - len(kept)


def offset_from_bolts(chosen, points, axes):
    """
    선택된 요소가 볼트 축에서 얼마나 벗어났는지 (mm). 볼트마다 가장 가까운
    요소들의 (면적 가중) 중심을 축에 수직인 평면에서 재어 가장 큰 값. 모르면 None.
    """
    if not chosen or not points:
        return None
    worst = None
    groups = {}
    for item in chosen:
        best = None
        for index, point in enumerate(points):
            axis = axes[index][0] if axes and index < len(axes) and axes[index] \
                else None
            if axis is None:
                continue
            _, radial = place(item, point, axis)
            if best is None or radial < best[0]:
                best = (radial, index)
        if best is not None:
            groups.setdefault(best[1], []).append(item)
    for index, items in groups.items():
        point, axis = points[index], axes[index][0]
        total = sum(max(item.get("area") or 0.0, 1e-9) for item in items)
        center = [sum((item["centroid"][k] - point[k]) * max(item.get("area") or 0.0,
                                                             1e-9)
                      for item in items) / total for k in range(3)]
        along = sum(center[k] * axis[k] for k in range(3))
        off = math.sqrt(max(0.0, sum(value * value for value in center)
                            - along * along))
        worst = off if worst is None else max(worst, off)
    return worst


def split_shared(first, second, points, axes, pools=None, radius=None):
    """
    두 그룹에 같이 들어간 요소를 어느 부품 것인지 가려 한쪽에만 준다.
    (Primary, Secondary, 나눈 수, {어떻게: 수})

    한 FEM 안의 두 부품이 둘 다 Surface Coating 이면 맞닿은 면의 쉘이 **같은
    자리에** 겹쳐 양쪽에 다 잡힌다. 위치만으로는 못 가르므로:
      1. 메시: 코팅은 솔리드마다 따로 메시를 만든다. 그 메시의 다른 요소(구멍 벽
         등)가 어느 부품의 두께 **안쪽에** 있는지 세어, 한쪽이 80% 이상이면 그 부품.
      2. 법선: 코팅 쉘은 솔리드 바깥을 본다. 아래 부품의 맞닿은 면은 위를, 위
         부품의 것은 아래를 본다.
      3. 그래도 모르면 가까운 쪽 부품 구간 (같으면 Primary).
    """
    shared = set(id(item) for item in first) & set(id(item) for item in second)
    if not shared:
        return first, second, 0, {}

    def gap(item, side):
        best = None
        for index, point in enumerate(points):
            axis = axes[index] if axes and index < len(axes) else None
            if axis is None:
                continue
            along, _ = place(item, point, axis[0])
            low, high = axis[1 + side]
            distance = max(low - along, along - high, 0.0)
            best = distance if best is None else min(best, distance)
        return best if best is not None else 0.0

    bolt = next(((point, axes[index]) for index, point in enumerate(points)
                 if axes and index < len(axes) and axes[index] is not None), None)
    votes = {}
    if bolt is not None and pools:
        point, axis = bolt
        seen = set()
        for pool in pools:
            for item in pool:
                if id(item) in seen or not item.get("mesh"):
                    continue
                seen.add(id(item))
                along, radial = place(item, point, axis[0])
                if radius is not None and radial > radius:
                    continue
                inside = []
                for side in (0, 1):
                    low, high = axis[1 + side]
                    margin = min(0.1, 0.2 * (high - low))
                    if low + margin < along < high - margin:
                        inside.append(side)
                if len(inside) == 1:
                    tally = votes.setdefault(item["mesh"], [0, 0])
                    tally[inside[0]] += 1

    owner, how = {}, {}
    everything = dict((id(item), item) for item in list(first) + list(second))
    for marker in shared:
        item = everything[marker]
        side = None
        tally = votes.get(item.get("mesh"))
        if tally and sum(tally) and max(tally) >= 0.8 * sum(tally):
            side, kind = (0 if tally[0] > tally[1] else 1), "메시"
        elif bolt is not None and item.get("facing") is not None:
            point, axis = bolt
            dot = sum(item["facing"][k] * axis[0][k] for k in range(3))
            if abs(dot) > 0.5:
                below = touch_of(axis, 0)[1] < 0
                up_side = 0 if below else 1         # 위를 보는 면은 아래 부품 것
                side, kind = (up_side if dot > 0 else 1 - up_side), "법선"
        if side is None:
            side, kind = (0 if gap(item, 0) <= gap(item, 1) else 1), "가까운 쪽"
        owner[marker] = side
        how[kind] = how.get(kind, 0) + 1

    keep_first = [item for item in first
                  if id(item) not in shared or owner[id(item)] == 0]
    keep_second = [item for item in second
                   if id(item) not in shared or owner[id(item)] == 1]
    return keep_first, keep_second, len(shared), how


def plain_fem_name(name):
    """이름 끝의 인스턴스 번호("#32")를 뗀다."""
    return re.sub(r"\s*#\d+\s*$", "", "%s" % (name or "")).strip()


def name_tokens(name):
    """이름을 단어로: "#번호" · 버전 꼬리([1.1]) · 확장자를 떼고 _ - . 공백으로 자른다."""
    text = plain_fem_name(name)
    text = re.sub(r"\s*[\[(][^\])]*[\])]\s*$", "", text).strip()
    return [token for token in re.split(r"[_\s\-./]+", text) if token]


def has_letter(token):
    return bool(re.search(r"[A-Za-z\uac00-\ud7a3]", token))


def common_prefixes(names):
    """
    여러 이름의 **첫 단어로 흔히 붙는 접두어** (프로젝트 · 제품 약어). 짧은 이름에서
    건너뛴다: STS_Cover1, STS_Frame, STS_Bracket ... 이 전부 'STS' 가 되지 않게.
    서로 다른 이름 3 개 이상이고 30% 이상의 첫 단어면 접두어로 본다.
    """
    distinct = sorted(set(plain_fem_name(name) for name in names if name))
    counts = {}
    for name in distinct:
        tokens = [token for token in name_tokens(name) if has_letter(token)]
        if len(tokens) >= 2:
            counts[tokens[0].upper()] = counts.get(tokens[0].upper(), 0) + 1
    return set(token for token, count in counts.items()
               if count >= 3 and count >= 0.3 * len(distinct))


def short_tokens(name, skip=()):
    """글자가 들어간 단어들에서 앞의 공통 접두어를 뗀 것 (마지막 한 단어는 남긴다)."""
    tokens = [token for token in name_tokens(name) if has_letter(token)]
    while len(tokens) > 1 and tokens[0].upper() in skip:
        tokens = tokens[1:]
    return tokens


def short_name(name, skip=()):
    """
    그룹 이름에 쓸 짧은 이름: "#번호" · 버전 꼬리를 떼고, 공통 접두어(skip)를
    건너뛴 뒤 글자가 들어간 첫 단어.
      DCDC_Converter_2850_G#32 -> DCDC,  2430001_Bracket -> Bracket,
      STS_Cover1 (STS 가 공통 접두어) -> Cover1
    """
    tokens = short_tokens(name, skip)
    return tokens[0] if tokens else (plain_fem_name(name) or "%s" % name)


def choose_primary(first, second, rule, similar):
    """
    두 쪽 중 어느 쪽을 Primary 로 할지. (바꿀까?, 이유)

      guideline    : 작은 영역(요소 면적 합)을 Primary. 면적이 similar 비율 안으로
                     비슷하면 굵은 메시(요소 평균 면적이 큰 쪽)를 Primary.
                     (Simcenter 3D Space Systems Thermal 'Model checks' 권고)
      finer_mesh   : 요소가 작은 쪽이 Primary
      coarser_mesh : 요소가 큰 쪽이 Primary
      scan         : 그대로
    """
    if rule == "scan" or not first or not second:
        return False, ""
    area = [sum(item.get("area") or 0.0 for item in side) for side in (first, second)]
    mean = [area[0] / len(first), area[1] / len(second)]
    if rule == "finer_mesh":
        return mean[1] < mean[0], "요소가 작은 쪽"
    if rule == "coarser_mesh":
        return mean[1] > mean[0], "요소가 큰 쪽"
    largest = max(area)
    if largest > 0 and abs(area[0] - area[1]) > similar * largest:
        return area[1] < area[0], "영역이 작은 쪽"
    return mean[1] > mean[0], "영역이 비슷해 요소가 큰 쪽"


def unique_labels(names, skip=()):
    """
    이름마다 짧은 이름 - **이 실행 전체에서** 다른 이름과 같아지지 않을 때까지
    단어를 붙인다. {fem_key(이름): 짧은 이름}

        STS_Housing_Top, STS_Housing_Cover, STS_Bracket
        -> Housing_Top, Housing_Cover, Bracket

    한 쌍 안에서만 가르면 C 의 짧은 이름이 A 와 같아져 B-C 커플링이
    B-A 처럼 보인다.
    """
    distinct = {}
    for name in names:
        base = plain_fem_name(name)
        if base:
            distinct.setdefault(fem_key(base), base)
    words = dict((key, short_tokens(base, skip))
                 for key, base in distinct.items())
    counts = dict((key, 1) for key in words)

    def label(key):
        return "_".join(words[key][:counts[key]])

    # 같은 짧은 이름끼리 단어를 하나씩 더 붙인다. 더 붙일 단어가 없는 이름은
    # 그대로 둔다 (Base / Base_Rib).
    changed = True
    while changed:
        changed = False
        seen = {}
        for key in words:
            seen.setdefault(label(key).upper(), []).append(key)
        for group in seen.values():
            if len(group) < 2:
                continue
            for key in group:
                if counts[key] < len(words[key]):
                    counts[key] += 1
                    changed = True
    labels = dict((key, label(key) or distinct[key]) for key in words)
    # 단어가 똑같은 두 이름 (구분자만 다름 등) 은 긴 이름 그대로
    seen = {}
    for key in labels:
        seen.setdefault(labels[key].upper(), []).append(key)
    for group in seen.values():
        if len(group) > 1:
            for key in group:
                labels[key] = distinct[key]
    return labels


def group_labels(sides, names, short, skip=(), known=None):
    """
    쪽마다 그룹 이름에 쓸 이름.

      - 그 그룹에 **실제로 들어간 요소의 FEM** 이름 (가장 많은 요소의 FEM).
        요소에 FEM 이 없으면 조인트 끝 이름의 FEM 부분.
      - 두 쪽이 **같은 FEM** 이면 (한 FEM 안의 두 부품) FEM 이름 대신 부품 이름
        ("FEM/부품" 의 부품).
      - short 면 known(unique_labels: 실행 전체에서 겹치지 않는 짧은 이름).
        없으면 공통 접두어를 건너뛴 첫 단어. 두 쪽이 같아지면 달라질 때까지
        단어를 하나씩 더 붙인다 (Bracket_Top / Bracket_Side).
    """
    fems = []
    for chosen, name in zip(sides, names):
        counts = {}
        for item in chosen:
            if item.get("fem"):
                counts[item["fem"]] = counts.get(item["fem"], 0) + 1
        fem = max(sorted(counts), key=lambda key: counts[key]) if counts \
            else "%s" % name.split("/")[0]
        fems.append(plain_fem_name(fem))
    bases = fems
    if fem_key(fems[0]) == fem_key(fems[1]):
        parts = [plain_fem_name(("%s" % name).split("/")[-1]) for name in names]
        if fem_key(parts[0]) != fem_key(parts[1]):
            bases = parts
    if not short:
        return bases
    if known:
        labels = [known.get(fem_key(base)) for base in bases]
        if labels[0] and labels[1] and labels[0].upper() != labels[1].upper():
            return labels
    tokens = [short_tokens(base, skip) for base in bases]
    if not tokens[0] or not tokens[1]:
        return bases
    for count in range(1, max(len(tokens[0]), len(tokens[1])) + 1):
        labels = ["_".join(side[:count]) for side in tokens]
        if labels[0].upper() != labels[1].upper():
            return labels
    labels = ["_".join(side) for side in tokens]
    return labels if labels[0].upper() != labels[1].upper() or \
        fem_key(bases[0]) == fem_key(bases[1]) else bases


def beyond_partner(chosen, points, axes, side, radius):
    """
    (남긴 요소, 뺀 요소). 이 쪽 부품의 요소 중 **상대 부품의 먼 면이나 그 너머**
    (볼트 축 방향) 에 있는 것을 뺀다. 이 쪽이 상대보다 위면 상대의 아랫면 근처
    (+ 두께의 1/4 · 최대 0.1mm) 까지는 안 된다. 맞닿은 면 · 중립면은 그대로 남는다.
    """
    kept, dropped = [], []
    for item in chosen:
        verdict = None
        for index, point in enumerate(points):
            axis = axes[index] if index < len(axes) else None
            if axis is None:
                continue
            along, radial = place(item, point, axis[0])
            if radial > radius:
                continue
            mine, other = axis[1 + side], axis[2 - side]
            if len(axis) > 3 and axis[3]:
                # 맞닿은 자리를 스캔이 알려 줬다: 그 너머 (상대 쪽) 는 안 된다
                level, sign = axis[3][side]
                beyond = min(1.0, max(other[1] - other[0], 0.1) / 2.0)
                ok = sign * (along - level) >= -beyond
            else:
                margin = min(0.1, max(other[1] - other[0], 0.0) / 4.0)
                above = (mine[0] + mine[1]) > (other[0] + other[1])
                ok = along >= other[0] + margin if above else \
                    along <= other[1] - margin
            verdict = ok if verdict is None else (verdict or ok)
        (dropped if verdict is False else kept).append(item)
    return kept, dropped


def first_facing(chosen, partner, pool, points, axes, radius, angle, layer):
    """
    (새 요소, 바꾼 볼트 수). 상대 쪽에서 볼트 축 방향으로 볼 때, 이 쪽의 고른 면
    **앞을** (상대와 고른 면 사이를) 이 부품의 다른 평평한 면이 가리고 있으면, 상대가
    먼저 만나는 그 면으로 바꾼다. 'ㅁ' 파이프의 먼 벽 대신 판과 맞닿은 벽.
    가리는 면은 고른 면과 축 방향으로 포개져야 한다 - 옆으로 비껴난 본체 면은 Rib 를
    가리지 않는다. pool 은 이 부품의 요소 (두께 구간과 상관없이), 상대의 메시는 뺀다.
    """
    cosine = math.cos(math.radians(angle))
    theirs = set((item.get("file") or "", item.get("mesh") or "")
                 for item in partner)
    result, changed = list(chosen), 0
    for index, point in enumerate(points):
        axis = axes[index] if index < len(axes) else None
        if axis is None:
            continue
        direction = axis[0]
        basis = plane_basis([axis])
        if basis is None:
            continue
        u, v = basis

        def near(items):
            found = []
            for item in items:
                along, radial = place(item, point, direction)
                if radial <= radius:
                    found.append((along, item))
            return found
        mine, other = near(result), near(partner)
        if not mine or not other:
            continue
        p_mine = sorted(along for along, _ in mine)[len(mine) // 2]
        p_other = sorted(along for along, _ in other)[len(other) // 2]
        if abs(p_mine - p_other) <= layer:
            continue
        sign = 1 if p_mine > p_other else -1
        shapes = [polygon for polygon in (flat_polygon(item, u, v)
                                          for _, item in mine) if polygon]
        occluders = []
        for along, item in near(pool):
            if (item.get("file") or "", item.get("mesh") or "") in theirs:
                continue
            gap = sign * (along - p_other)
            if gap < -layer or sign * (p_mine - along) <= layer:
                continue
            normal = item.get("normal")
            if normal is None or abs(sum(normal[k] * direction[k]
                                         for k in range(3))) < cosine:
                continue
            polygon = flat_polygon(item, u, v)
            if polygon is None:
                continue
            area = abs(polygon_area(polygon))
            if any(clipped_area(polygon, shape) >
                   0.1 * min(area, abs(polygon_area(shape))) for shape in shapes):
                occluders.append((gap, along))
        if not occluders:
            continue
        front = min(occluders)[1]
        replaced = set(id(item) for _, item in mine)
        fresh = [item for along, item in near(pool)
                 if abs(along - front) <= layer and item.get("normal") is not None
                 and abs(sum(item["normal"][k] * direction[k] for k in range(3)))
                 >= cosine and (item.get("file") or "", item.get("mesh") or "")
                 not in theirs]
        result = [item for item in result if id(item) not in replaced]
        seen = set(id(item) for item in result)
        result.extend(item for item in fresh if id(item) not in seen)
        changed += 1
    return result, changed


def layer_text(report):
    """contact_face 가 첫 볼트에서 본 층들: " | 목표 -8.90, 층 -8.90 12개 7.0mm, *-6.70 30개 0.5mm"."""
    found = (report or {}).get("layers") or []
    if not found:
        return ""
    target, layers, face = found[0]
    return " | 목표 %.2f, 층 %s" % (target, ", ".join(
        "%s%.2f %d개 %.1fmm" % ("*" if abs(along - face) < 1e-9 else "", along,
                               count, radial)
        for along, count, radial in layers[:4]))


def side_digest(chosen, points, axes, side):
    """
    한 쪽 그룹이 볼트 축 기준 어디에 있는지 한 줄: 요소 수, 축 방향 위치(볼트 점
    기준)와 자기 · 상대 두께 구간, 축에서 떨어진 거리, 요소가 나온 FEM 파일.
    """
    alongs, radials, files, slabs, axis_of = [], [], {}, None, []
    for item in chosen:
        best = None
        for index, point in enumerate(points):
            axis = axes[index] if index < len(axes) else None
            if axis is None:
                continue
            along, radial = place(item, point, axis[0])
            if best is None or radial < best[1]:
                best = (along, radial, axis)
        if best is not None:
            alongs.append(best[0])
            radials.append(best[1])
            slabs = (best[2][1 + side], best[2][2 - side])
            axis_of = [best[2]]
        name = item.get("file") or item.get("fem") or "?"
        files[name] = files.get(name, 0) + 1
    if not alongs:
        return "요소 %d" % len(chosen)
    touch = ""
    if axis_of and len(axis_of[0]) > 3 and axis_of[0][3]:
        level, sign = axis_of[0][3][side]
        touch = ", 맞닿은 자리 %.2f %s" % (level, "아래쪽" if sign < 0 else "위쪽")
    return ("요소 %d, 축 위치 %.2f~%.2f (자기 %.2f~%.2f, 상대 %.2f~%.2f%s),"
            " 축에서 %.1f~%.1fmm, %s"
            % (len(chosen), min(alongs), max(alongs), slabs[0][0], slabs[0][1],
               slabs[1][0], slabs[1][1], touch, min(radials), max(radials),
               ", ".join("%s %d" % (name[:30], files[name]) for name in
                         sorted(files, key=lambda key: -files[key])[:2])))


def dominant_source(chosen):
    """그룹 요소가 가장 많이 나온 (FEM, 인스턴스). 없으면 None."""
    counts = {}
    for item in chosen:
        if item.get("fem"):
            key = (fem_key(item.get("file") or item["fem"]),
                   item.get("instance") or 1)
            counts[key] = counts.get(key, 0) + 1
    return max(sorted(counts), key=lambda key: counts[key]) if counts else None


def source_text(chosen):
    """그룹 요소가 나온 FEM 전체 이름과 인스턴스 ("  <- STS_Housing_Top 인스턴스 2/2")."""
    counts = {}
    for item in chosen:
        if item.get("fem"):
            # 이름이 같은 FEM 파일이 여럿이면 파일 이름으로 보인다
            name, source = item["fem"], item.get("file") or item["fem"]
            if len(FEM_FILES.get(fem_key(name)) or ()) > 1:
                name = source
            key = (name, source, item.get("instance") or 1)
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return ""
    pieces = []
    for fem, source, instance in sorted(counts, key=lambda key: -counts[key])[:2]:
        total = FEM_INSTANCES.get(fem_key(source), 1)
        pieces.append("%s%s" % (fem[:40], " 인스턴스 %d/%d" % (instance, total)
                                if total > 1 else ""))
    return "  <- " + ", ".join(pieces)


def radius_for(size, config):
    explicit = float(config.get("radius", 0.0))
    if explicit > 0:
        return explicit
    text = "%s" % (size or "")
    if text.startswith("M"):
        try:
            return float(text[1:]) * float(config.get("radius_multiplier", 2.5))
        except ValueError:
            pass
    return float(config.get("default_radius", 8.0))


# --------------------------------------------------------------------------
# Group 만들기
# --------------------------------------------------------------------------
def create_group(part, name, label, elements, log, notes):
    """
    CAE Group 을 만든다.

    녹화 저널:
        caeGroupBuilder1 = caePart1.CaeGroups.CreateGroupBuilder(None)
        caeGroupBuilder1.Label = 1
        caeGroupBuilder1.Name  = "Group(1)"
        caeGroupBuilder1.Selection.Add(objects1)      # TaggedObject[]
    """
    groups = get_attr(part, "CaeGroups")
    if groups is None:
        raise RuntimeError("part 에 CaeGroups 가 없습니다.")

    fn = get_attr(groups, "CreateGroupBuilder")
    if not callable(fn):
        raise RuntimeError("CaeGroups.CreateGroupBuilder 를 찾을 수 없습니다.")

    null_group = get_attr(get_attr(NXOpen.CAE, "CaeGroup"), "Null")
    ok, builder = call(fn, null_group)
    if not ok or builder is None:
        ok, builder = call(fn, None)
    if not ok or builder is None:
        raise RuntimeError("CreateGroupBuilder 실패: %s" % short(builder))

    try:
        if label is not None:
            call(setattr, builder, "Label", label)
        ok, err = call(setattr, builder, "Name", name)
        if not ok:
            raise RuntimeError("그룹 이름 설정 실패: %s" % short(err))

        selection = get_attr(builder, "Selection")
        if selection is None:
            raise RuntimeError("builder 에 Selection 이 없습니다.")
        add = get_attr(selection, "Add")
        if not callable(add):
            raise RuntimeError("Selection.Add 를 찾을 수 없습니다.")

        objects = [item["element"] for item in elements]
        ok, err = call(add, objects)
        if not ok:
            raise RuntimeError("Selection.Add 실패: %s" % short(err))

        for method in ("Commit", "CommitGroup", "CommitAndGetGroup"):
            commit = get_attr(builder, method)
            if not callable(commit):
                continue
            ok, result = call(commit)
            if ok:
                notes.add("그룹 커밋: builder.%s()" % method)
                return result if result is not None else True
        raise RuntimeError("그룹 커밋에 실패했습니다 (Commit/CommitGroup 모두).")
    finally:
        destroy = get_attr(builder, "Destroy")
        if callable(destroy):
            call(destroy)


def find_group(part, name):
    groups = get_attr(part, "CaeGroups")
    if groups is None:
        return None
    try:
        for group in groups:
            if named(group) == name:
                return group
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------
# Thermal Coupling 만들기
# --------------------------------------------------------------------------
def filter_type(name):
    enum_cls = get_attr(NXOpen.CAE, "CaeSetGroupFilterType")
    if enum_cls is None:
        return None
    return get_attr(enum_cls, name)


#: (3.17) 이번 실행의 폴더 - 이름 -> {"folder", "how", "count", "moved"}. 커플링마다 같은 이름의
#: 폴더를 또 만들지 않게. run_main 이 처음에 비운다 (Radiation 저널도).
FOLDERS = {}

#: 폴더 목록을 찾아볼 Simulation 속성 이름 - LbcFolders 는 녹화로 확인 (3.18), 나머지는 혹시
FOLDER_COLLECTIONS = ("LbcFolders", "SimLbcFolders", "Folders", "SimulationObjectFolders")


def find_folder(simulation, name):
    """이름이 name 인 폴더 (Simulation Navigator) - 없으면 None."""
    for attribute in FOLDER_COLLECTIONS:
        collection = get_attr(simulation, attribute)
        if collection is None:
            continue
        try:
            for item in collection:
                if named(item) == name:
                    return item
        except Exception:
            pass
    return None


def folder_api_hint(simulation):
    """폴더를 못 만들 때 창에 보일 단서: Simulation · NXOpen.CAE 에서 Folder 가 든 이름."""
    own = []
    try:
        own = sorted(set(item for item in dir(simulation)
                         if "older" in item or "Lbc" in item))
    except Exception:
        pass
    classes = []
    try:
        classes = sorted(item for item in dir(get_attr(NXOpen, "CAE") or object())
                         if "Folder" in item)
    except Exception:
        pass
    return "Simulation [%s], NXOpen.CAE [%s]" % (", ".join(own[:12]) or "-",
                                                 ", ".join(classes[:8]) or "-")


def folder_type(kind="SimulationObject"):
    """NXOpen.CAE.SimLbcFolder.Type.SimulationObject (녹화 저널) - 없으면 None."""
    folder_class = get_attr(get_attr(NXOpen, "CAE"), "SimLbcFolder")
    return get_attr(get_attr(folder_class, "Type"), kind)


def create_folder(simulation, name):
    """
    Simulation Object Container 에 폴더 name 을 만든다 - (폴더, 쓴 호출, 실패들).

    (3.18) 녹화 저널 (Simulation Object Container 우클릭 -> New Folder):
        simLbcFolder1 = simSimulation1.LbcFolders.CreateFolder(
            "New Root Folder", NXOpen.CAE.SimLbcFolder.Type.SimulationObject,
            nullNXOpen_CAE_SimLbcFolder)            # 부모 없음 = 맨 위 폴더
        simLbcFolder1.SetName("Radiation")
    이 길을 먼저, 안 되면 (3.17) 의 있을 법한 이름들을 차례로.
    """
    errors = []

    def finish(result, how):
        # 녹화처럼 만든 뒤 SetName - 만들 때 준 이름을 NX 가 그대로 쓰지 않을 수 있다
        for setter in ("SetName", "Rename"):
            rename = get_attr(result, setter)
            if callable(rename) and call(rename, name)[0]:
                break
        return result, how, errors

    folders = get_attr(simulation, "LbcFolders")
    create = get_attr(folders, "CreateFolder")
    kind = folder_type()
    if callable(create) and kind is not None:
        folder_class = get_attr(get_attr(NXOpen, "CAE"), "SimLbcFolder")
        parents = [None] + ([get_attr(folder_class, "Null")]
                            if get_attr(folder_class, "Null") is not None else [])
        # 만들 때 이름, 안 되면 녹화 그대로 "New Root Folder" 로 만들고 SetName
        for first_name in (name, "New Root Folder"):
            for parent in parents:
                ok, result = call(create, first_name, kind, parent)
                if ok and result is not None:
                    return finish(result, "Simulation.LbcFolders.CreateFolder")
                errors.append("LbcFolders.CreateFolder(\"%s\", SimulationObject, null): %s"
                              % (first_name, short(result, 60)))
    elif callable(create):
        errors.append("NXOpen.CAE.SimLbcFolder.Type.SimulationObject 없음")

    attempts = [(simulation, "Simulation", method)
                for method in ("CreateLbcFolder", "CreateSimLbcFolder", "CreateFolder")]
    for attribute in FOLDER_COLLECTIONS:
        collection = get_attr(simulation, attribute)
        if collection is not None:
            attempts += [(collection, "Simulation.%s" % attribute, method)
                         for method in ("Create", "CreateFolder", "CreateLbcFolder")]
    for owner, where, method in attempts:
        fn = get_attr(owner, method)
        if not callable(fn) or (owner is folders and method == "CreateFolder"
                                and kind is not None):
            continue
        ok, result = call(fn, name)
        if ok and result is not None:
            return finish(result, "%s.%s" % (where, method))
        errors.append("%s.%s: %s" % (where, method, short(result, 50)))
    return None, None, errors


def ensure_folder(simulation, name):
    """(3.17) 이름이 name 인 폴더 - 있으면 그것, 없으면 만든다. FOLDERS 에 적는다."""
    entry = FOLDERS.get(name)
    if entry is not None:
        return entry["folder"]
    folder = find_folder(simulation, name)
    if folder is not None:
        how = "있던 폴더"
    else:
        folder, method, errors = create_folder(simulation, name)
        how = ("새로 만듦 (%s)" % method if folder is not None else
               "만들지 못함 (%s) - 폴더 API 단서: %s"
               % ("; ".join(errors[:2]) or "만드는 메서드 없음", folder_api_hint(simulation)))
    FOLDERS[name] = {"folder": folder, "how": how, "count": 0, "moved": ""}
    return folder


def set_destination_folder(builder, simulation, folder_name, notes):
    """
    커플링을 넣을 폴더를 정한다.

    녹화 저널: simBCBuilder1.DestinationFolder = null  (기본 위치)
    이름을 주면 그 이름의 폴더에 넣는다 - (3.17) 없으면 Simulation Object Container 에 만든다
    ("Thermal Coupling", Radiation 저널은 "Radiation"). 100개가 넘어가면 Simulation Navigator
    에서 찾기가 어려워지기 때문이다. 돌려주는 것: 넣을 폴더 (못 정하면 None).
    """
    if get_attr(builder, "DestinationFolder") is None and not folder_name:
        return None

    folder = ensure_folder(simulation, folder_name) if folder_name else None
    if folder_name and folder is None:
        notes.add('"%s" 폴더를 만들지 못해 기본 위치에 넣습니다' % folder_name)

    ok, err = call(setattr, builder, "DestinationFolder", folder)
    if ok and folder is not None:
        notes.add('폴더 지정: "%s" (builder.DestinationFolder)' % folder_name)
        FOLDERS[folder_name]["count"] += 1
        return None
    elif not ok:
        notes.add("DestinationFolder 설정 실패: %s" % short(err, 50))
    return folder


def move_to_folder(simulation, folder, folder_name, objects, notes):
    """
    (3.17) builder 로 폴더를 못 정했을 때 만든 객체를 폴더로 옮긴다 (있을 법한 호출을 차례로).
    """
    if folder is None or not objects:
        return False
    attempts = [(folder, "폴더", method) for method in ("AddLbcs", "AddBcs", "AddObjects", "Add")]
    attempts += [(simulation, "Simulation", method)
                 for method in ("MoveToFolder", "MoveLbcsToFolder", "AddToFolder")]
    for owner, where, method in attempts:
        fn = get_attr(owner, method)
        if not callable(fn):
            continue
        args = (list(objects),) if owner is folder else (list(objects), folder)
        if call(fn, *args)[0]:
            notes.add('폴더로 옮김: %s.%s' % (where, method))
            FOLDERS[folder_name]["count"] += len(objects)
            FOLDERS[folder_name]["moved"] = "%s.%s" % (where, method)
            return True
    notes.add('"%s" 폴더로 옮기지 못함 - 기본 위치에 남음' % folder_name)
    return False


def folder_lines(kind):
    """(3.17) 요약에 넣을 폴더 줄."""
    lines = []
    for name, entry in sorted(FOLDERS.items()):
        if entry["folder"] is None:
            lines.append('  [주의] %s 폴더 "%s" %s. %s 은 기본 위치에 있습니다 - NX 에서 폴더를'
                         " 만들고 BC 를 끌어 넣는 것을 녹화해 보내 주시면 맞춥니다"
                         % (kind, name, entry["how"], kind))
        elif not entry["count"]:
            lines.append('  [주의] %s 폴더 "%s" - %s, 그런데 하나도 넣지 못함 (DestinationFolder ·'
                         " 옮기기 실패 - 로그의 '통한 방법'). %s 은 기본 위치에 있습니다"
                         % (kind, name, entry["how"], kind))
        else:
            lines.append('  %s 폴더: "%s" - %s, %d 개 넣음%s'
                         % (kind, name, entry["how"], entry["count"],
                            " (%s)" % entry["moved"] if entry["moved"] else ""))
    return lines


def set_description(table, text, notes):
    """설명을 넣는다. SetTextPropertyValue 는 문자열 배열을 받는다."""
    if not text:
        return
    fn = get_attr(table, "SetTextPropertyValue")
    if not callable(fn):
        return
    ok, err = call(fn, "description", [text])
    if ok:
        notes.add("설명 설정: SetTextPropertyValue")
    else:
        notes.add("설명 설정 실패: %s" % short(err, 50))


def create_coupling(part, simulation, name, primary, secondary, value,
                    config, log, notes, description=""):
    """
    Thermal Coupling 을 만든다. (앞서 녹화로 확정된 호출)
    """
    descriptor = config.get("bc_type_descriptor")
    type_id = int(config.get("bc_type_id", 35))

    builder = None
    errors = []
    for method in ("CreateBcBuilderForSimulationObjectDescriptor",
                   "CreateBcBuilderForSimobjectDescriptor"):
        fn = get_attr(simulation, method)
        if not callable(fn):
            continue
        ok, result = call(fn, descriptor, name, type_id)
        if ok and result is not None:
            notes.add("BC builder: %s" % method)
            builder = result
            break
        errors.append("%s: %s" % (method, short(result, 60)))
    if builder is None:
        raise RuntimeError("BC builder 생성 실패.\n  %s" % "\n  ".join(errors))

    try:
        # 녹화 저널: simBCBuilder1.BcName = "[TC001]_..."
        # 생성 인자로 준 이름과 별개로 BcName 을 지정한다.
        if get_attr(builder, "BcName") is not None or True:
            ok, err = call(setattr, builder, "BcName", name)
            if ok:
                notes.add("이름 설정: builder.BcName")
            else:
                notes.add("BcName 설정 실패: %s" % short(err, 50))

        manager = get_attr(builder, "TargetSetManager")
        if manager is None:
            raise RuntimeError("builder 에 TargetSetManager 가 없습니다.")
        setter = get_attr(manager, "SetTargetSetGroup")
        if not callable(setter):
            raise RuntimeError("SetTargetSetGroup 을 찾을 수 없습니다.")

        ftype = filter_type(config.get("group_filter_type", "ShellElement"))
        for index, group in ((0, primary), (1, secondary)):
            ok, err = call(setter, index, ftype, group)
            if not ok:
                raise RuntimeError("set[%d] 지정 실패: %s" % (index, short(err)))

        pending_folder = set_destination_folder(
            builder, simulation, config.get("destination_folder") or "", notes)

        table = get_attr(builder, "PropertyTable")
        if table is not None:
            if value:
                set_conductance(part, table, float(value), config, log, notes)
            set_description(table, description, notes)

        for method in ("CommitAddBc", "CommitBc", "Commit"):
            commit = get_attr(builder, method)
            if not callable(commit):
                continue
            ok, result = call(commit)
            if ok:
                notes.add("커플링 커밋: builder.%s()" % method)
                if pending_folder is not None and result is not None:
                    move_to_folder(simulation, pending_folder,
                                   config.get("destination_folder") or "", [result], notes)
                return result
        raise RuntimeError("커플링 커밋 실패.")
    finally:
        destroy = get_attr(builder, "Destroy")
        if callable(destroy):
            call(destroy)


def set_conductance(part, table, value, config, log, notes):
    """Total Conductance 에 값을 넣는다. ScalarFieldWrapper 경로."""
    unit = None
    collection = get_attr(part, "UnitCollection")
    unit_name = config.get("unit") or ""
    if collection is not None and unit_name:
        ok, found = call(collection.FindObject, unit_name)
        if ok:
            unit = found
    if unit is None:
        unit = get_attr(get_attr(NXOpen, "Unit"), "Null")

    expression = None
    expressions = get_attr(part, "Expressions")
    if expressions is not None:
        fn = get_attr(expressions, "CreateSystemExpressionWithUnits")
        if callable(fn) and unit is not None:
            ok, result = call(fn, repr(float(value)), unit)
            if ok:
                expression = result
    if expression is None:
        notes.add("expression 을 만들지 못함")
        return

    wrapper = None
    manager = get_attr(part, "FieldManager")
    if manager is None:
        fn = get_attr(part, "FindObject")
        if callable(fn):
            ok, manager = call(fn, "FieldManager")
            manager = manager if ok else None
    if manager is not None:
        fn = get_attr(manager, "CreateScalarFieldWrapper")
        if callable(fn):
            ok, result = call(fn, expression)
            if ok:
                wrapper = result
    prop = config.get("value_property", "Total Conductance")

    if wrapper is None:
        # 녹화 저널의 경로: 이미 붙어 있는 wrapper 를 가져와 식을 갈아끼운다.
        #   scalarFieldWrapper2 = propertyTable1.GetScalarFieldWrapperPropertyValue(
        #           "Total Conductance")
        fn = get_attr(table, "GetScalarFieldWrapperPropertyValue")
        if callable(fn):
            ok, existing = call(fn, prop)
            if ok and existing is not None:
                for method in ("SetExpression", "SetFormula"):
                    setter = get_attr(existing, method)
                    if callable(setter):
                        ok, err = call(setter, expression)
                        if ok:
                            wrapper = existing
                            notes.add("기존 wrapper 재사용 (%s)" % method)
                            break

    if wrapper is None:
        notes.add("ScalarFieldWrapper 를 만들지 못함")
        return
    fn = get_attr(table, "SetScalarFieldWrapperPropertyValue")
    if not callable(fn):
        notes.add("SetScalarFieldWrapperPropertyValue 가 없음")
        return
    ok, err = call(fn, prop, wrapper)
    if not ok:
        notes.add("값 설정 실패: %s" % short(err, 60))
        return
    notes.add("값 설정: SetScalarFieldWrapperPropertyValue")

    # 녹화 저널: 쓰지 않는 방식은 값 없음으로 둔다.
    #   propertyTable1.SetTablePropertyWithoutValue("Total Resistance")
    if not config.get("clear_unused_methods", True):
        return
    clear = get_attr(table, "SetTablePropertyWithoutValue")
    if not callable(clear):
        return
    cleared = 0
    for name in config.get("method_properties") or []:
        if name == prop:
            continue
        ok, _ = call(clear, name)
        if ok:
            call(clear, name, None)
            cleared += 1
    if cleared:
        notes.add("미사용 방식 %d 개를 비움" % cleared)


# --------------------------------------------------------------------------
def format_value(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    text = "%.4g" % number
    return text


def bond_plan(row, index, pair, primary_name, secondary_name, value, patches,
              why, elements, lookup, config, log, prefixes, known, failures,
              unmatched, picked, swapped):
    """
    본딩 조인트 한 행의 계획 (그룹 두 개 + 커플링) - 요소는 설계 접촉면 위의 맞닿은 면
    (bond_elements). 못 만들면 failures 에 적고 None.
    """
    log.w("")
    log.w("[%s] %s <-> %s  (본딩, %s W/K, 맞닿은 넓이 %s mm2)"
          % (pair, primary_name, secondary_name, value or "-",
             row.get("contact_mm2") or "?"))
    if row.get("note"):
        log.w("    %s" % row["note"])
    if patches:
        # (3.5) 설계 접촉면이 어디인가 - 설계 모델에서 그 자리를 보면 맞닿았는지 안다
        places = sorted(patches, key=lambda patch: -patch["area"])
        log.w("    설계 접촉 위치: %s%s" % ("; ".join(
            "(%.1f, %.1f, %.1f) %s %.0f mm2" % (
                tuple(patch_middle(patch)) + ("원통 r %.2f" % patch["radius"]
                                              if patch.get("shape") == "cylinder"
                                              and patch.get("radius") else "평면",
                                              patch["area"]))
            for patch in places[:3]), " 외 %d 곳" % (len(places) - 3)
            if len(places) > 3 else ""))
    designs = [row.get("primary_design") or "", row.get("secondary_design") or ""]
    if any(design and fem_key(plain_fem_name(design)) != fem_key(plain_fem_name(name))
           for design, name in zip(designs, (primary_name, secondary_name))):
        log.w("    설계 부품: %s <-> %s" % (designs[0] or "-", designs[1] or "-"))
    if not patches:
        message = "설계 접촉면을 못 찾음 (%s)" % (why or "nx_bolt_scan_contacts.csv 에"
                                                   " 이 pair 가 없음")
        failures.append((pair, message))
        log.w("    [실패] %s" % message)
        return None
    sides, pools = [], []
    for label, part_name, template in (
            ("Primary", primary_name, config.get("group_name")),
            ("Secondary", secondary_name, config.get("group_name_secondary"))):
        report = {}
        chosen, how = bond_elements(elements, patches, part_name, config, lookup,
                                    report)
        sides.append([label, template, chosen, how])
        pools.append(report.get("pool") or [])
    if any(item.get("fem") for item in elements):
        lost = [name for (_, _, _, how), name in
                zip(sides, (primary_name, secondary_name)) if how != "FEM"]
        if lost:
            failures.append((pair, "FEM '%s' 의 요소를 못 찾음" % lost[0]))
            log.w("    [실패] FEM '%s' 의 요소를 못 찾아 만들지 않음" % lost[0])
            for name in lost:
                if name.split("/")[0] not in unmatched:
                    unmatched.append(name.split("/")[0])
            return None
    first, second, split, dropped = split_bond_shared(
        sides[0][2], sides[1][2], patches, (primary_name, secondary_name), pools,
        float(config.get("bond_reach", 5.0)))
    if split or dropped:
        log.w("    양쪽에 걸린 요소: 메시로 가름 %d, 못 갈라 뺌 %d" % (split, dropped))
    swap, reason = choose_primary(first, second,
                                  ("%s" % config.get("primary_rule", "guideline")
                                   ).lower(),
                                  float(config.get("similar_area_ratio", 0.2)))
    if swap:
        first, second = second, first
        sides[0][3], sides[1][3] = sides[1][3], sides[0][3]
        primary_name, secondary_name = secondary_name, primary_name
        swapped.append(pair)
        log.w("    Primary 를 %s 로 바꿈 (%s)" % (primary_name, reason))
    sides[0][2], sides[1][2] = first, second
    labels = group_labels((first, second), (primary_name, secondary_name),
                          bool(config.get("short_names", True)), prefixes, known)
    for number, side in enumerate(sides):
        side[1] = side[1].format(pair=pair, fem=labels[number], primary=labels[0],
                                 secondary=labels[1])
    area = sum(patch["area"] for patch in patches)
    for label, group_name, chosen, how in sides:
        picked["설계 접촉면 (본딩)"] = picked.get("설계 접촉면 (본딩)", 0) + 1
        log.w("    %-9s %-40s 요소 %d 개  (FEM + 설계 접촉면 %d 곳 %.0fmm2)%s"
              % (label, group_name[:40], len(chosen), len(patches), area,
                 source_text(chosen)))
    # 설계 (.prt) 의 틈 · 두께와 FEM 에서 고른 층의 거리 - 중립면이면 맞닿은 판도 FEM 에서는
    # 두께의 반씩 떨어져 보인다
    depths = [bond_side(patches[0], name) for name in (primary_name, secondary_name)]
    layers = [bond_depth(first, patches), bond_depth(second, patches)]
    log.w("    설계: 틈 %.2f mm, 두께 %s / %s mm  |  FEM: 접촉면에서 고른 층까지 %s / %s mm%s"
          % ((max(patch.get("gap") or 0.0 for patch in patches),)
             + tuple("%.1f" % depth[1] if depth and depth[1] is not None else "?"
                     for depth in depths)
             + tuple("%.2f" % layer if layer is not None else "?" for layer in layers)
             + ((" (두 층 사이 %.2f mm)" % (layers[0] + layers[1]))
                if None not in layers else "",)))
    # (3.4) 설계에서는 맞닿았지만 FEM 에서는 떨어진 쌍 (FEM 형상이 설계와 다름 - 부품 높이 ·
    # 받침 등) 은 본딩하지 않는다. 볼트로 조인 쌍은 상관없다.
    gap = max(patch.get("gap") or 0.0 for patch in patches)
    apart, notes = bond_fem_apart((first, second), layers, depths, gap,
                                  float(config.get("bond_fem_max_gap", 1.0) or 0.0))
    if apart is not None:
        BOND_APART.append((pair, apart))
        log.w("    [건너뜀] 설계 (.prt) 에서는 맞닿았지만 (틈 %.2f mm) FEM 에서는 고른 두 층이"
              " 떨어짐 - 두께로 설명되지 않는 틈 %.2f mm > bond_fem_max_gap %.1f mm (Primary %s,"
              " Secondary %s mm). FEM 에서 맞닿지 않은 쌍은 본딩하지 않음"
              % (gap, apart, float(config.get("bond_fem_max_gap", 1.0)), notes[0], notes[1]))
        return None
    if set(id(item) for item in first) & set(id(item) for item in second):
        failures.append((pair, "두 그룹에 같은 요소"))
        log.w("    [실패] 두 그룹에 같은 요소가 있어 만들지 않음")
        return None
    if not first or not second:
        failures.append((pair, "설계 접촉면 위에 요소가 없음"))
        log.w("    [실패] %s 쪽의 설계 접촉면 위에 요소가 없습니다 - FEM 형상이 설계와"
              " 다르거나 맞닿은 면에 2D 요소가 없음" % ("Primary" if not first
                                                 else "Secondary"))
        return None
    template = config.get("bond_coupling_name") or config.get("coupling_name")
    log.w("    Coupling  %s" % template.format(pair=pair, primary=labels[0],
                                               secondary=labels[1],
                                               value=value or "0", fem=labels[0]))
    return {
        "index": index, "pair": pair, "row": row,
        "sides": [(group_name, chosen, how) for _, group_name, chosen, how in sides],
        "labels": labels, "value": value, "names": (primary_name, secondary_name),
        "sources": [dominant_source(chosen) for _, _, chosen, _ in sides],
        "ends": frozenset(loose_name(name) for name in (primary_name, secondary_name)),
        "counts": [""], "sizes": ["BOND"], "merged": [], "bond": True,
        "template": template}


#: (3.15) 자세한 로그 파일 이름 (.sim 과 같은 폴더)
LOG_FILENAME = "nx_create_couplings_log.txt"


def log_folder(part=None, get=None):
    """
    (3.29) 로그 파일 (보고서 · 진행 상황) 을 둘 폴더: 이 저널 파일이 있는 폴더. 거기에 쓸 수 없으면
    열린 part (.sim / .prt) 폴더, 그것도 안 되면 현재 폴더. 환경 변수 NX_THERMAL_LOG_DIR 가 있으면
    그곳이 먼저 (시험용 · 다른 곳에 모으고 싶을 때).
    """
    candidates = [os.environ.get("NX_THERMAL_LOG_DIR") or ""]
    try:
        candidates.append(os.path.dirname(os.path.abspath(__file__)))
    except Exception:
        pass
    try:
        candidates.append(os.path.dirname("%s" % ((get or get_attr)(part, "FullPath") or ""))
                          if part is not None else "")
    except Exception:
        pass
    for folder in candidates:
        if folder and os.path.isdir(folder) and os.access(folder, os.W_OK):
            return folder
    return os.getcwd()


def log_path(part, filename):
    """(3.15) 자세한 로그를 둘 곳 - (3.29) 이 저널 폴더 (log_folder)."""
    return os.path.join(log_folder(part), filename)


def main():
    """(3.15) 끝나면 (멈춰도) 요약만 보인 창에 자세한 로그 파일 자리를 알린다."""
    try:
        return run_main()
    finally:
        log, path = getattr(run_main, "log", None), getattr(run_main, "log_path", None)
        run_main.log = run_main.log_path = None
        if log is not None and path:
            log.finish(path)


def run_main():
    session = NXOpen.Session.GetSession()
    part = current_part(session)
    if part is None:
        raise RuntimeError("열려 있는 part 가 없습니다.")

    log = Log(session)
    notes = set()
    FOLDERS.clear()
    run_main.log, run_main.log_path = log, log_path(part, LOG_FILENAME)

    log.w("=" * 74)
    log.w("Group / Thermal Coupling 생성  (버전 %s)" % VERSION)
    log.w("=" * 74)
    log.w("  part   : %s" % (get_attr(part, "FullPath") or named(part)))

    config = load_config(part, log)
    if config is None:
        return
    if window_mode(config) != "full":
        log.summary_only(("요약",))
    dry_run = bool(config.get("dry_run", True))
    if dry_run:
        log.w("  *** DRY RUN : 계획만 출력하고 만들지 않습니다 ***")
        log.w("      실제로 만들려면 Coupling/config/%s 의 dry_run 을 false 로." % CONFIG_FILENAME)
    watch = Stopwatch()

    # 볼트 스캔부터 - 이 저널 하나로 조인트 목록을 새로 만들고 곧바로 쓴다
    if config.get("run_scan", True):
        started = time.time()
        if not run_bolt_scan(config, log):
            return
        rows = load_joints(part, log, config, fresh_since=started)
        watch.lap("볼트 스캔")
    else:
        rows = load_joints(part, log, config)
    if not rows:
        return

    allowed = set(config.get("only_status") or [])
    if allowed:
        kept = [row for row in rows if (row.get("status") or "미확인") in allowed]
        if len(kept) != len(rows):
            log.w("  status 로 %d 행을 제외했습니다 (%d -> %d)"
                  % (len(rows) - len(kept), len(rows), len(kept)))
        rows = kept

    # 신뢰도가 낮은 조인트는 만들지 않는다. 틀린 경계조건은 조용히 해석
    # 결과를 바꾸고, 나중에 어느 것이 틀렸는지 찾기가 훨씬 어렵다.
    grades = set(config.get("only_confidence") or [])
    held = []
    if grades:
        held = [row for row in rows
                if (row.get("confidence") or "높음") not in grades]
        if held:
            log.w("  신뢰도로 %d 행을 뺐습니다. 사람이 봐 주셔야 합니다:"
                  % len(held))
            for row in held[:10]:
                log.w("    %-8s %-20s <-> %-20s  %s"
                      % (row.get("confidence") or "?",
                         (row.get("primary") or "?")[:20],
                         (row.get("secondary") or "?")[:20],
                         (row.get("why") or "")[:40]))
            if len(held) > 10:
                log.w("    ... 외 %d 행" % (len(held) - 10))
            rows = [row for row in rows
                    if (row.get("confidence") or "높음") in grades]

    occurrences = find_occurrences(part, log, notes)
    log.w("  FE 모델: FEModelOccurrence %d 개" % len(occurrences))
    if not occurrences:
        log.w("")
        log.w("FEModelOccurrence 를 찾지 못했습니다. .sim 을 열고 실행하셨는지,")
        log.w("메시가 만들어져 있는지 확인해 주세요.")
        return

    elements = collect_elements(occurrences, config, log, notes)
    log.w("  요소   : %d 개" % len(elements))
    lookup = element_index(elements)
    watch.lap("요소 읽기 (%d 개)" % len(elements))
    if not elements:
        log.w("")
        log.w("요소를 하나도 얻지 못했습니다. 좌표로 고를 대상이 없습니다.")
        for note in sorted(notes):
            log.w("  - %s" % note)
        return

    simulation = get_attr(part, "Simulation")
    if simulation is None and not dry_run:
        log.w("  [주의] Simulation 이 없어 커플링은 만들지 못합니다.")

    if not dry_run:
        session.SetUndoMark(NXOpen.Session.MarkVisibility.Visible,
                            "Create Thermal Couplings")

    log.section("계획" if dry_run else "생성")

    created_groups = 0
    created_couplings = 0
    failures = []
    del BOND_APART[:]
    # 쪽마다 요소를 어떻게 골랐는지, FEM 을 못 찾은 이름은 무엇인지 - 요약에 센다
    picked = {}
    unmatched = []
    overlap_note = {}
    face_note = {}
    reused = []
    swapped = []
    off_pairs = []
    plans = []
    merges = []
    file_note = {}
    facing_note = {}
    # 이름에 흔히 붙는 공통 접두어 (STS_ ...) - 짧은 이름에서 건너뛴다
    names_seen = []
    for row in rows:
        for end in (row.get("primary") or "", row.get("secondary") or ""):
            names_seen.extend([end.split("/")[0], end.split("/")[-1]])
    names_seen.extend(item["fem"] for item in elements if item.get("fem"))
    prefixes = common_prefixes(names_seen)
    if prefixes:
        log.w("  이름의 공통 접두어 (짧은 이름에서 건너뜀): %s"
              % ", ".join(sorted(prefixes)))
    # 짧은 이름은 실행 전체에서 겹치지 않게 (C 가 A 와 같은 이름이 되지 않게)
    known = unique_labels(names_seen, prefixes) \
        if config.get("short_names", True) else {}
    limit = int(config.get("max_elements_per_group", 0))
    # 본딩 조인트의 설계 접촉면 (본딩 행이 있을 때 읽음)
    bond_patches, bond_why = None, ""
    # 볼트마다 맞닿은 면 윤곽 (.prt) - 요소를 그 면 안으로 좁힌다
    prints, prints_why = None, "끔 (contact_outline)"
    if config.get("contact_outline", True):
        prints, prints_why = load_footprints(log)
    outline_note = {}
    # 같은 이름의 쌍이 여러 행 - 같은 FEM 인스턴스 둘(A1, A2)이거나, 스캔이
    # 한 쌍을 나눈 것 (볼트 규격별 - merge_sizes_per_pair)
    twins = {}
    for index, row in enumerate(rows, start=1):
        key = tuple(sorted((plain_fem_name(row.get("primary") or ""),
                            plain_fem_name(row.get("secondary") or ""))))
        twins.setdefault(key, []).append(row.get("pair") or "TC%03d" % index)
    twins = dict((key, value) for key, value in twins.items() if len(value) > 1)

    for index, row in enumerate(rows, start=1):
        pair = row.get("pair") or ("TC%03d" % index)
        primary_name = row.get("primary") or "?"
        secondary_name = row.get("secondary") or "?"
        value = format_value(row.get("value"))
        # 본딩 조인트 (볼트 없이 맞닿은 부품) - 요소는 설계 접촉면 위에서
        if (row.get("kind") or "").lower() == "bond":
            if bond_patches is None:
                bond_patches, bond_why = load_bond_patches(log)
            plan = bond_plan(row, index, pair, primary_name, secondary_name, value,
                             bond_patches.get(pair) or [], bond_why, elements,
                             lookup, config, log, prefixes, known, failures,
                             unmatched, picked, swapped)
            if plan is not None:
                plans.append(plan)
            continue
        points = parse_points(row.get("coordinates"))
        axes = parse_axes(row.get("axes"))
        radius = radius_for(row.get("size"), config)
        tolerance = float(config.get("slab_tolerance", 1.0))

        log.w("")
        shim = row.get("shim") or ""
        log.w("[%s] %s <-> %s  (%s, %s W/K, 반경 %.1fmm)%s  신뢰도 %s"
              % (pair, primary_name, secondary_name, row.get("size") or "?",
                 value or "-", radius,
                 "  심 %s 포함" % shim if shim else "",
                 row.get("confidence") or "?"))
        # (3.14) 신뢰도의 까닭 (스캔의 [ ] 줄) 과 볼트 · 구멍 세 중심 (3.13)
        if row.get("why"):
            log.w("    신뢰도 %s 까닭: %s" % (row.get("confidence") or "?", row["why"]))
        if row.get("center"):
            log.w("    %s" % row["center"])
        # 스캔이 조인트 끝에 붙인 FEM 이름과 설계 부품 이름이 다르면 같이 보인다
        designs = [row.get("primary_design") or "", row.get("secondary_design") or ""]
        if any(design and fem_key(plain_fem_name(design)) !=
               fem_key(plain_fem_name(name)) for design, name in
               zip(designs, (primary_name, secondary_name))):
            log.w("    설계 부품: %s <-> %s" % (designs[0] or "-", designs[1] or "-"))

        if not points:
            failures.append((pair, "좌표가 없습니다"))
            log.w("    [실패] 좌표가 없습니다")
            continue

        sides = []
        near_reports = []
        for side, (label, part_name, template) in enumerate((
                ("Primary", primary_name, config.get("group_name")),
                ("Secondary", secondary_name,
                 config.get("group_name_secondary")))):
            report = {}
            chosen, how = elements_near(elements, points, radius, part_name,
                                        limit, axes, side, tolerance, report,
                                        lookup)
            sides.append([label, template, chosen, how])
            near_reports.append(report)
            if report.get("own") and \
                    fem_key(report["own"]) != fem_key(part_name.split("/")[0]):
                file_note["자기 FEM"] = file_note.get("자기 FEM", 0) + 1
                log.w("    %-9s 스캔은 '%s' FEM 에 묶었지만 부품 이름의 FEM '%s' 에서 고름"
                      % (label, part_name.split("/")[0], report["own"]))
            if report.get("meshes"):
                file_note["메시로 가름"] = file_note.get("메시로 가름", 0) + 1
                file_note.setdefault("예", report["meshes"])
                log.w("    %-9s 메시(2D Collector) 중 두께 구간에 맞는 것만: %s (후보 %s)"
                      % (label, ", ".join(report["meshes"][1][:2]),
                         ", ".join(report["meshes"][0][:4])))

        # 그룹의 요소는 **그 부품의 FEM 에서만**. FEM 을 읽을 수 있는데 그 부품의
        # FEM 요소를 못 찾았으면 거리로 남의 요소를 고르지 않고 만들지 않는다.
        if any(item.get("fem") for item in elements):
            lost = [name for (_, _, _, how), name in
                    zip(sides, (primary_name, secondary_name)) if how != "FEM"]
            if lost:
                failures.append((pair, "FEM '%s' 의 요소를 못 찾음" % lost[0]))
                log.w("    [실패] FEM '%s' 의 요소를 못 찾아 만들지 않음 (다른 FEM"
                      " 의 요소를 거리로 고르지 않음)" % lost[0])
                for name in lost:
                    fem = name.split("/")[0]
                    if fem not in unmatched:
                        unmatched.append(fem)
                continue
        # 한 쪽의 요소는 상대 부품 **건너편**에 있을 수 없다. A-B(0.5t)-C 에서
        # C 쪽이 두께 구간 여유(slab_tolerance) 로 B 너머 A 의 면을 잡지 않게.
        if axes and config.get("partner_side_check", True):
            beyond, lost = [], []
            for side in (0, 1):
                kept, dropped = beyond_partner(sides[side][2], points, axes, side,
                                               radius)
                beyond.append(dropped)
                if dropped and kept:
                    sides[side][2] = kept
                elif dropped:
                    lost.append(side)           # 전부 상대 건너편
            if lost:
                side = lost[0]
                names = (primary_name, secondary_name)
                message = ("%s '%s' 의 요소가 상대 '%s' 건너편에만 있음 (%s)"
                           % (sides[side][0], names[side], names[1 - side],
                              source_text(beyond[side]).strip(" <-")))
                failures.append((pair, message))
                log.w("    [실패] %s - 조인트 끝 이름이 다른 부품의 FEM 을 가리키는"
                      " 듯합니다. 만들지 않음" % message)
                continue
            if any(beyond):
                log.w("    상대 부품 건너편의 요소를 뺌: Primary %d, Secondary %d"
                      % tuple(len(dropped) for dropped in beyond))
        # 겹친 요소를 가를 때 쓰려고, 면으로 좁히기 전의 요소(구멍 벽 등)를 둔다
        pools = [list(sides[0][2]), list(sides[1][2])]
        # 맞닿은 면 하나만 (Surface Coating 한 솔리드의 윗면 · 아랫면 · 구멍 벽 중)
        faced = []
        layer_reports = [{}, {}]
        if config.get("contact_face_only", True):
            for side in (0, 1):
                kept, dropped = contact_face(
                    sides[side][2], points, axes, side, radius, tolerance,
                    float(config.get("face_angle", 20.0)),
                    float(config.get("face_layer_tolerance", 0.3)),
                    float(config.get("ring_layer_reach", 5.0)),
                    layer_reports[side])
                sides[side][2] = kept
                faced.append(dropped)
            # 상대가 먼저 만나는 면: 고른 면 앞을 이 부품의 다른 면이 가리면 그 면으로
            if axes and config.get("first_facing", True):
                for side in (0, 1):
                    fresh, moved = first_facing(
                        sides[side][2], sides[1 - side][2],
                        near_reports[side].get("pool") or [], points, axes,
                        radius, float(config.get("face_angle", 20.0)),
                        float(config.get("face_layer_tolerance", 0.3)))
                    if moved:
                        sides[side][2] = fresh
                        facing_note["바꾼 쪽"] = facing_note.get("바꾼 쪽", 0) + 1
                        log.w("    %-9s 상대 쪽에서 먼저 만나는 면으로 바꿈 (볼트 %d 곳) -"
                              " 고른 면 앞을 이 부품의 다른 면이 가리고 있었음"
                              % (sides[side][0], moved))
        # 맞닿은 면 윤곽 (.prt): 두 부품의 맞닿은 면이 실제로 포개진 곳 안의
        # 요소만. 섬(보스) 윗면으로 조이면 섬 옆 · 옆 Rib 의 요소는 빠진다.
        outlined = None
        entry = (prints or {}).get(pair)
        if entry and entry["bolts"] and \
                (entry["primary"], entry["secondary"]) == (primary_name,
                                                           secondary_name):
            grids = [entry["bolts"][key] for key in sorted(entry["bolts"])]
            slack = float(config.get("outline_slack", 0.3))
            reach = float(config.get("outline_edge_reach", 1.0))

            def outline_side(chosen, grids, touch=()):
                """
                윤곽으로 거른 요소, 가장자리 한 겹으로 넣은 수. 윤곽 안에 없으면 None.
                touch: 윤곽 안에 든 요소는 없지만 윤곽에 걸친 (섬보다 큰) 요소가 있는 볼트의
                격자 (id) - 그 볼트 둘레는 걸친 요소만 (3.4).
                """
                if touch:
                    states = []
                    for item in chosen:
                        state = None
                        for grid in grids:
                            verdict = in_footprint(item, [grid], slack)
                            if verdict is False and id(grid) in touch:
                                verdict = touches_outline(item, grid)
                            if verdict:
                                state = True
                                break
                            if verdict is False:
                                state = False
                        states.append(state)
                else:
                    states = [in_footprint(item, grids, slack) for item in chosen]
                kept = [item for item, state in zip(chosen, states)
                        if state is not False]
                # 윤곽 안 요소와 절점을 같이 쓰는 한 겹 (보스 가장자리). 윤곽에서
                # max(reach, 요소 크기) 안이면 넣는다. 떨어진 Rib 는 절점이 안 이어진다.
                inner = set(corner_key(corner) for item, state in zip(chosen, states)
                            if state is True for corner in item.get("corners") or [])
                ring = [item for item, state in zip(chosen, states)
                        if state is False and any(
                            corner_key(corner) in inner
                            for corner in item.get("corners") or [])
                        and point_in_grids(item["centroid"], grids,
                                           max(slack, reach, item.get("size", 0.0)))]
                kept.extend(ring)
                return (kept, len(ring)) if kept or not chosen else (None, 0)

            # 볼트 둘레에 요소가 있는데 윤곽 안에는 하나도 없는 쪽 (FEM 형상이 설계와
            # 다름) 은 그 볼트의 윤곽으로 거르지 않는다. 윤곽 안에 요소가 있는 쪽은 그대로
            # 거른다 (2.9 - 전에는 그 볼트는 양쪽 다 안 걸러 섬 밖 요소가 들어왔다). 다만
            # 그러면 두 쪽이 서로 안 포개지는 경우 (TC001 - 렌즈 배럴) 는 예전처럼 양쪽 다
            # 안 거른다. (3.4) 윤곽 안에 든 요소는 없어도 윤곽에 걸친 요소 (요소가 섬보다
            # 큼) 가 있으면 그 볼트 둘레는 걸친 요소만 - 섬 밖까지 잡히지 않게.
            side_grids, missed, touched = ([], []), [0, 0], (set(), set())
            for grid in grids:
                for side in (0, 1):
                    states = [in_footprint(item, [grid], slack)
                              for item in sides[side][2]]
                    if False in states and True not in states:
                        if any(touches_outline(item, grid)
                               for item, state in zip(sides[side][2], states)
                               if state is False):
                            touched[side].add(id(grid))
                            side_grids[side].append(grid)
                        else:
                            missed[side] += 1
                    else:
                        side_grids[side].append(grid)
            results = [outline_side(sides[side][2], side_grids[side], touched[side])
                       for side in (0, 1)]
            fallback = False
            if any(missed) and axes:
                trial = [results[side][0] if results[side][0] is not None
                         else sides[side][2] for side in (0, 1)]
                paired = overlapping(trial[0], trial[1], axes,
                                    float(config.get("overlap_factor", 1.0)),
                                    float(config.get("overlap_slack", 0.5)),
                                    ("%s" % config.get("overlap_rule", "area")).lower(),
                                    float(config.get("overlap_min", 0.1)))
                if trial[0] and trial[1] and not (paired[0] and paired[1]):
                    fallback = True
                    usable = [set(id(grid) for grid in found) for found in side_grids]
                    both = [grid for grid in grids
                            if id(grid) in usable[0] and id(grid) in usable[1]]
                    side_grids = (both, both)
                    results = [outline_side(sides[side][2], both, touched[side])
                               for side in (0, 1)]
            if any(missed):
                outline_note["안 맞는 볼트"] = outline_note.get("안 맞는 볼트", 0) + \
                    max(missed)
                if fallback:
                    log.w("    [주의] 볼트 %d 곳은 한쪽 요소가 맞닿은 면 윤곽 안에 하나도"
                          " 없어 윤곽을 쓰지 않음 (FEM 형상이 설계와 다른 듯 - 한쪽만 거르면"
                          " 두 그룹이 안 포개짐)" % max(missed))
                else:
                    log.w("    [주의] 맞닿은 면 윤곽 안에 요소가 하나도 없어 그 볼트의 윤곽으로"
                          " 거르지 않은 쪽: Primary 볼트 %d 곳, Secondary 볼트 %d 곳 (FEM"
                          " 형상이 설계와 다른 듯 - 그쪽은 상대와 겹치는 요소로만 좁힘)"
                          % tuple(missed))
            # (3.4) 볼트마다 어떻게 걸렀나 - 쪽마다 남은 요소 수 (가장 가까운 볼트로 셈)
            if points:
                usable = [set(id(grid) for grid in found) for found in side_grids]
                tallies = []
                for side in (0, 1):
                    kept = results[side][0]
                    kept = sides[side][2] if kept is None else kept
                    tally = [0] * len(points)
                    for item in kept:
                        nearest = min(range(len(points)), key=lambda number: sum(
                            (item["centroid"][k] - points[number][k]) ** 2
                            for k in range(3)))
                        tally[nearest] += 1
                    tallies.append(tally)
                words = []
                for number in range(len(points)):
                    grid = entry["bolts"].get(number)
                    if grid is None:
                        words.append("#%d 윤곽 없음 %d / %d" % (
                            number + 1, tallies[0][number], tallies[1][number]))
                        continue
                    modes = []
                    for side in (0, 1):
                        if id(grid) not in usable[side]:
                            mode = "안 거름"
                        elif id(grid) in touched[side]:
                            mode = "걸침"
                        else:
                            mode = "안"
                        modes.append("%s %d" % (mode, tallies[side][number]))
                    words.append("#%d %s" % (number + 1, " / ".join(modes)))
                log.w("    볼트별 윤곽 (Primary / Secondary 요소): %s" % ", ".join(words))
            outlined, ringed = [], [0, 0]
            for side in (0, 1):
                kept, ring = results[side]
                chosen = sides[side][2]
                if kept is not None:
                    outlined.append(len(chosen) - len(kept))
                    sides[side][2] = kept
                    ringed[side] = ring
                else:
                    outlined.append(None)       # 윤곽 안에 요소가 없음 - 안 거름
            outline_note["조인트"] = outline_note.get("조인트", 0) + 1
            outline_note["뺀 요소"] = outline_note.get("뺀 요소", 0) + sum(
                value for value in outlined if value)
            if None in outlined:
                outline_note["못 거름"] = outline_note.get("못 거름", 0) + 1
            shown = side_grids[0] or side_grids[1]
            log.w("    맞닿은 면 윤곽 (.prt, 볼트 %d/%d, 포개진 넓이 %s): 밖의 요소를"
                  " 뺌 Primary %s, Secondary %s%s"
                  % ((max(len(side_grids[0]), len(side_grids[1])), len(points),
                      " + ".join("%.0fmm2" % grid["area"] for grid in shown[:3]))
                     + tuple("윤곽 안에 없어 안 거름" if value is None else value
                             for value in outlined)
                     + ("" if not any(ringed) else
                        " (윤곽 밖이지만 가장자리 한 겹으로 넣음 Primary %d, Secondary %d)"
                        % tuple(ringed),)))
        # 두 그룹에 같은 요소가 들어가면 커플링이 제 자신과 이어진다.
        # 맞닿은 면의 요소는 가까운 쪽 부품에 주고, 그래도 남으면 만들지 않는다.
        first, second, shared, split_how = split_shared(
            sides[0][2], sides[1][2], points, axes, pools, radius)
        # 짝 그룹은 서로 겹치는 요소만. 한쪽이 비면 거르지 않는다 ('웬만하면').
        trimmed = None
        if config.get("overlap_only", True) and axes:
            kept = overlapping(first, second, axes,
                               float(config.get("overlap_factor", 1.0)),
                               float(config.get("overlap_slack", 0.5)),
                               ("%s" % config.get("overlap_rule", "area")).lower(),
                               float(config.get("overlap_min", 0.1)))
            if kept[0] and kept[1]:
                trimmed = (len(first) - len(kept[0]), len(second) - len(kept[1]))
                first, second = kept
            else:
                trimmed = "없음"
        # Primary / Secondary 를 규칙대로 (기본: 가이드라인 - 작은 영역이 Primary)
        swap, why = choose_primary(first, second,
                                   ("%s" % config.get("primary_rule", "guideline")
                                    ).lower(),
                                   float(config.get("similar_area_ratio", 0.2)))
        if swap:
            first, second = second, first
            sides[0][3], sides[1][3] = sides[1][3], sides[0][3]
            primary_name, secondary_name = secondary_name, primary_name
            if axes:
                axes = [swapped_axis(axis) for axis in axes]
            swapped.append(pair)
            log.w("    Primary 를 %s 로 바꿈 (%s)" % (primary_name, why))
        sides[0][2], sides[1][2] = first, second
        # 그룹 이름: [TC001]_<그 그룹 요소의 FEM 짧은 이름>
        labels = group_labels((first, second), (primary_name, secondary_name),
                              bool(config.get("short_names", True)), prefixes,
                              known)
        for side in sides:
            side[1] = side[1].format(pair=pair, fem=labels[sides.index(side)],
                                     primary=labels[0], secondary=labels[1])
        for (label, group_name, chosen, how), part_name in zip(
                sides, (primary_name, secondary_name)):
            kind = ("FEM + 두께 구간" if how == "FEM" and axes else
                    "FEM" if how == "FEM" else how or "거리로만")
            picked[kind] = picked.get(kind, 0) + 1
            fem = part_name.split("/")[0]
            if how != "FEM" and fem not in unmatched:
                unmatched.append(fem)
            log.w("    %-9s %-40s 요소 %d 개%s%s"
                  % (label, group_name[:40], len(chosen),
                     {"FEM": "  (FEM%s)" % (" + 두께 구간" if axes else ""),
                      "메시 이름": "  (메시 이름)"}.get(
                         how, "  (이름으로 못 좁혀 거리로만 고름)"),
                     source_text(chosen)))
        if any(faced):
            face_note["뺀 요소"] = face_note.get("뺀 요소", 0) + sum(
                value for value in faced if value)
            log.w("    맞닿은 면이 아닌 요소를 뺌: Primary %s, Secondary %s"
                  % tuple("-" if value is None else value for value in faced))
        if faced and axes:
            face_note["못 좁힘"] = face_note.get("못 좁힘", 0) + faced.count(None)
        if shared:
            log.w("    양쪽에 걸린 요소 %d 개를 부품별로 나눔 (%s)"
                  % (shared, ", ".join("%s %d" % item
                                       for item in sorted(split_how.items()))))
        if trimmed == "없음":
            overlap_note["거르지 못함"] = overlap_note.get("거르지 못함", 0) + 1
            log.w("    [주의] 서로 겹치는 요소가 없어 겹침으로 거르지 않았습니다")
        elif trimmed and (trimmed[0] or trimmed[1]):
            overlap_note["뺀 요소"] = overlap_note.get("뺀 요소", 0) + sum(trimmed)
            log.w("    상대와 겹치지 않는 요소를 뺌: Primary %d, Secondary %d"
                  % trimmed)
        # 선택된 요소가 볼트에서 벗어났는가 (좁은 Rib 대신 본체 면을 잡은 경우 등)
        offsets = [offset_from_bolts(chosen, points, axes)
                   for chosen in (first, second)]
        if axes and all(value is not None for value in offsets):
            warn_at = float(config.get("offset_warning", 0.35)) * radius
            log.w("    요소 중심이 볼트 축에서: Primary %.1fmm, Secondary %.1fmm"
                  % tuple(offsets))
            if max(offsets) > warn_at:
                off_pairs.append((pair, max(offsets)))
                log.w("    [주의] 선택된 요소가 볼트에서 %.1fmm 벗어남 (반경 %.1fmm)"
                      " - NX 에서 확인해 주세요" % (max(offsets), radius))
        # 쪽마다 어디를 잡았는지 (볼트 축 방향 위치 · 두께 구간 · 고른 층과 다른 층)
        troubled = trimmed == "없음" or (off_pairs and off_pairs[-1][0] == pair)
        if axes and (troubled or config.get("diagnose_all", True)):
            reports = layer_reports[::-1] if swap else layer_reports
            for label, chosen, number, report in (
                    ("Primary", first, 0, reports[0]),
                    ("Secondary", second, 1, reports[1])):
                log.w("    진단 %-9s %s%s" % (label, side_digest(chosen, points,
                                                              axes, number),
                                            layer_text(report)))
        overlap = set(id(item) for item in first) & set(id(item) for item in second)
        if overlap:
            failures.append((pair, "두 그룹에 같은 요소 %d 개" % len(overlap)))
            log.w("    [실패] 두 그룹에 같은 요소가 %d 개 - 만들지 않음" % len(overlap))
            continue
        sides = [(group_name, chosen, how) for _, group_name, chosen, how in sides]

        if any(not chosen for _, chosen, _ in sides):
            failures.append((pair, "근처 요소를 찾지 못했습니다"))
            log.w("    [실패] 근처 요소를 찾지 못했습니다")
            continue

        coupling_name = config.get("coupling_name").format(
            pair=pair, primary=labels[0], secondary=labels[1],
            value=value or "0", fem=labels[0])
        log.w("    Coupling  %s" % coupling_name)
        plans.append({
            "index": index, "pair": pair, "row": row, "sides": sides,
            "labels": labels, "value": value,
            "names": (primary_name, secondary_name),
            "sources": [dominant_source(chosen) for _, chosen, _ in sides],
            "ends": frozenset(loose_name(name) for name in (primary_name,
                                                            secondary_name)),
            "counts": [row.get("bolt_count") or ""], "sizes": [row.get("size") or ""],
            "merged": []})

    # 같은 두 FEM 인스턴스 사이의 행은 커플링 하나로. 스캔이 한 쌍을 나눈 것
    # (볼트 규격별 · 설계의 하위 부품별) 이 B-A 처럼 한 번 더 나오지 않게.
    final, by_key = [], {}
    for plan in plans:
        sources = plan["sources"]
        # 조인트 끝 이름까지 같을 때만 (스캔이 한 쌍을 규격별로 나눈 것). 한 FEM
        # 안의 다른 부품끼리(STS_PCB1/판 과 STS_PCB1/PCB) 는 합치지 않는다.
        key = (frozenset(sources), plan["ends"]) if None not in sources and \
            sources[0] != sources[1] else None
        target = by_key.get(key) if key is not None and \
            config.get("merge_same_fem_pairs", True) else None
        if target is None:
            if key is not None:
                by_key[key] = plan
            final.append(plan)
            continue
        for side, source in enumerate(sources):
            into = target["sides"][target["sources"].index(source)]
            ids = set(id(item) for item in into[1])
            into[1].extend(item for item in plan["sides"][side][1]
                           if id(item) not in ids)
        try:
            total = float(target["value"] or 0.0) + float(plan["value"] or 0.0)
            target["value"] = format_value(total)
        except ValueError:
            pass
        target["merged"].append(plan["pair"])
        target["counts"].extend(plan["counts"])
        target["sizes"].extend(plan["sizes"])
        merges.append((plan["pair"], target["pair"]))
        log.w("")
        log.w("  [%s] 는 [%s] 와 같은 FEM 인스턴스 쌍 (%s) - 한 커플링으로 합침,"
              " 값 %s W/K" % (plan["pair"], target["pair"], " <-> ".join(
                  source_text(chosen).strip(" <-") for _, chosen, _ in
                  target["sides"]), target["value"] or "-"))

    watch.lap("요소 고르기 (조인트 %d)" % len(rows))
    for plan in final:
        pair, row, sides, labels, value = (plan["pair"], plan["row"],
                                           plan["sides"], plan["labels"],
                                           plan["value"])
        primary_name, secondary_name = plan["names"]
        coupling_name = (plan.get("template") or config.get("coupling_name")).format(
            pair=pair, primary=labels[0], secondary=labels[1],
            value=value or "0", fem=labels[0])
        if plan["merged"]:
            log.w("  [%s] 합친 커플링: %s (그룹 %s 요소 %d 개, %s 요소 %d 개)"
                  % (pair, coupling_name, sides[0][0], len(sides[0][1]),
                     sides[1][0], len(sides[1][1])))
        if dry_run:
            continue

        try:
            groups = []
            for offset, (group_name, chosen, _) in enumerate(sides):
                existing = find_group(part, group_name)
                if existing is not None:
                    log.w("    (이미 있는 그룹을 씁니다: %s)" % group_name)
                    reused.append(group_name)
                    groups.append(existing)
                    continue
                create_group(part, group_name, plan["index"] * 2 + offset, chosen,
                             log, notes)
                group = find_group(part, group_name)
                if group is None:
                    raise RuntimeError("만든 그룹을 찾지 못했습니다: %s" % group_name)
                groups.append(group)
                created_groups += 1

            if simulation is not None:
                counts = [text for text in plan["counts"] if text]
                try:
                    count = "%d" % sum(int(float(text)) for text in counts)
                except ValueError:
                    count = row.get("bolt_count") or ""
                sizes = []
                for size in plan["sizes"]:
                    if size and size not in sizes:
                        sizes.append(size)
                template = config.get("bond_description", "{note}") \
                    if plan.get("bond") else config.get("description")
                description = (template or "").format(
                    pair=pair, primary=primary_name, secondary=secondary_name,
                    size="+".join(sizes), count=count,
                    value=value or "", shim=row.get("shim") or "",
                    shim_mm=row.get("shim_mm") or "",
                    note=row.get("note") or "",
                    area=row.get("contact_mm2") or "")
                create_coupling(part, simulation, coupling_name,
                                groups[0], groups[1], value, config, log, notes,
                                description)
                created_couplings += 1
        except Exception as exc:
            message = "%s" % exc
            failures.append((pair, message))
            log.w("    [실패] %s" % message.splitlines()[0])

    if not dry_run:
        watch.lap("그룹 · 커플링 만들기 (%d 개)" % len(final))
    log.section("요약")
    log.w("  버전 %s" % VERSION)
    log.w("  대상 %d 건" % len(rows))
    log.w("  시간: %s" % watch.text())
    log.w("  요소를 고른 방법 (쪽마다): %s"
          % (", ".join("%s %d" % (key, picked[key]) for key in
                       ("FEM + 두께 구간", "FEM", "메시 이름", "거리로만",
                        "설계 접촉면 (본딩)")
                       if picked.get(key)) or "-"))
    bond_rows = [row for row in rows if (row.get("kind") or "").lower() == "bond"]
    # (3.14) 볼트 조인트 신뢰도 - 만든 것 (높음 · 보통) 과 뺀 것 (only_confidence 밖)
    bolt_grades = {}
    for row in rows:
        if (row.get("kind") or "").lower() != "bond":
            grade = row.get("confidence") or "?"
            bolt_grades[grade] = bolt_grades.get(grade, 0) + 1
    held_bolts = [row for row in held if (row.get("kind") or "").lower() != "bond"]
    if bolt_grades or held_bolts:
        log.w("  볼트 조인트 신뢰도: %s%s"
              % (", ".join("%s %d" % (grade, bolt_grades[grade]) for grade in sorted(
                  bolt_grades, key=lambda grade: ("높음", "보통", "낮음", "?").index(
                      grade) if grade in ("높음", "보통", "낮음", "?") else 9))
                 or "대상 없음",
                 " / 신뢰도로 뺀 것 %s (only_confidence - 사람이 봐 주셔야 합니다)"
                 % ", ".join("%s %s" % (row.get("pair") or "?", row.get("confidence") or "?")
                             for row in held_bolts[:6]) if held_bolts else ""))
        # (3.15) 보통 · 낮음 조인트마다 까닭 한 줄 - 요약만 보고도 무엇을 볼지 알게
        doubtful = [row for row in rows + held_bolts
                    if (row.get("kind") or "").lower() != "bond"
                    and (row.get("confidence") or "") in ("보통", "낮음")]
        for row in doubtful[:8]:
            log.w("    [%s] %s %s <-> %s: %s"
                  % (row.get("confidence"), row.get("pair") or "?",
                     (row.get("primary") or "?")[:20], (row.get("secondary") or "?")[:20],
                     (row.get("why") or "까닭 없음").split("; ")[0][:90]))
        if len(doubtful) > 8:
            log.w("    외 %d 건 (자세한 로그의 조인트 줄)" % (len(doubtful) - 8))
    if bond_rows:
        log.w("  본딩 조인트 (볼트 없이 맞닿음): %d 행, 계획 %d%s"
              % (len(bond_rows), sum(1 for plan in final if plan.get("bond")),
                 " - %s" % bond_why if bond_why else ""))
    fems = sorted(set(item["fem"] for item in elements if item.get("fem")))
    log.w("  요소가 나온 FEM %d 개%s" % (len(fems), ": " + ", ".join(fems[:6])
                                   + (" ..." if len(fems) > 6 else "")
                                   if fems else " (FEM 이름을 못 읽음)"))
    if unmatched:
        log.w("  [주의] 요소 중에 FEM 이 없는 이름 %d 개 (거리로 고름): %s"
              % (len(unmatched), ", ".join(unmatched[:5])))
    counted = dict((key, value) for key, value in ELEMENT_STATS.items()
                   if not key.startswith("_"))
    if counted:
        log.w("  요소 차원: %s (2D 만 그룹에 넣음, element_dimensions)"
              % ", ".join("%s %d" % (key, counted[key]) for key in sorted(counted)))
    if ELEMENT_STATS.get("_sample"):
        log.w("  요소 종류 예: %s" % ELEMENT_STATS["_sample"])
    rule = ("%s" % config.get("primary_rule", "guideline")).lower()
    log.w("  Primary 규칙: %s%s" % (rule, ", 바꾼 조인트 %d 건" % len(swapped)
                                  if swapped else ""))
    if off_pairs:
        log.w("  [주의] 선택된 요소가 볼트에서 벗어난 조인트 %d 건: %s"
              % (len(off_pairs), ", ".join("%s %.1fmm" % item
                                           for item in off_pairs[:6])))
    if face_note.get("뺀 요소") or face_note.get("못 좁힘"):
        log.w("  맞닿은 면이 아니라 뺀 요소 %d 개%s"
              % (face_note.get("뺀 요소", 0),
                 ", 평평한 면을 못 찾아 못 좁힌 쪽 %d" % face_note["못 좁힘"]
                 if face_note.get("못 좁힘") else ""))
    if prints is None:
        log.w("  맞닿은 면 윤곽 (.prt): %s" % prints_why)
    else:
        log.w("  맞닿은 면 윤곽 (.prt): 쓴 조인트 %d / %d, 윤곽 밖이라 뺀 요소 %d 개%s"
              % (outline_note.get("조인트", 0), len(rows),
                 outline_note.get("뺀 요소", 0),
                 ", 윤곽 안에 요소가 없어 안 거른 조인트 %d" % outline_note["못 거름"]
                 if outline_note.get("못 거름") else ""))
    if file_note.get("자기 FEM") or file_note.get("메시로 가름"):
        log.w("  FEM 파일 · 메시: 부품 이름의 FEM 에서 고른 쪽 %d, 한 FEM 안의 메시"
              "(2D Collector) · 이름이 같은 FEM 파일을 두께 구간으로 가른 쪽 %d%s"
              % (file_note.get("자기 FEM", 0), file_note.get("메시로 가름", 0),
                 " (예: %s)" % " / ".join(file_note["예"][0][:3])
                 if file_note.get("예") else ""))
    if facing_note:
        log.w("  상대 쪽에서 먼저 만나는 면으로 바꾼 쪽 %d (고른 면 앞을 같은 부품의"
              " 다른 면이 가림)" % facing_note.get("바꾼 쪽", 0))
    if merges:
        log.w("  같은 FEM 인스턴스 쌍이라 한 커플링으로 합친 행 %d: %s"
              % (len(merges), ", ".join("%s->%s" % item for item in merges[:6])))
    if twins:
        log.w("  같은 이름의 쌍이 여러 행 %d: %s (같은 FEM 인스턴스 둘이면 정상 -"
              " 그룹 줄의 '인스턴스' 를 보세요)"
              % (len(twins), "; ".join("%s<->%s %s" % (key[0][:16], key[1][:16],
                                                        "/".join(value[:3]))
                                       for key, value in sorted(twins.items())[:3])))
    if overlap_note:
        log.w("  상대와 겹치지 않아 뺀 요소 %d 개%s"
              % (overlap_note.get("뺀 요소", 0),
                 ", 겹치는 요소가 없어 못 거른 조인트 %d 건"
                 % overlap_note["거르지 못함"]
                 if overlap_note.get("거르지 못함") else ""))
    if dry_run:
        log.w("  DRY RUN 이라 아무것도 만들지 않았습니다.")
    else:
        log.w("  그룹 %d 개, 커플링 %d 개를 만들었습니다."
              % (created_groups, created_couplings))
        log.w("  되돌리려면 Ctrl+Z (undo mark: Create Thermal Couplings)")
    if reused:
        log.w("")
        log.w("  [주의] 이름이 같은 그룹이 이미 있어 %d 개는 **새로 고르지 않고 예전"
              % len(reused))
        log.w("         그룹을 그대로** 썼습니다 (예: %s)." % reused[0])
        log.w("         새 규칙으로 다시 만들려면 먼저 되돌리거나(Ctrl+Z) 커플링을")
        log.w("         만들기 전에 저장해 둔 .sim 을 다시 열고 실행해 주세요.")
    for line in folder_lines("Thermal Coupling"):
        log.w(line)
    if BOND_APART:
        log.w("  설계에서는 맞닿았지만 FEM 에서 떨어져 본딩하지 않은 쌍 %d: %s (bond_fem_max_gap)"
              % (len(BOND_APART), ", ".join("%s %.2fmm" % item for item in BOND_APART[:6])))
    if failures:
        log.w("")
        log.w("  실패 %d 건:" % len(failures))
        for pair, message in failures[:20]:
            log.w("    %s : %s" % (pair, message.splitlines()[0][:80]))
    if notes:
        log.w("")
        log.w("  통한 방법:")
        for note in sorted(notes):
            log.w("    - %s" % note)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            lw = NXOpen.Session.GetSession().ListingWindow
            lw.Open()
            lw.WriteLine("[ERROR]")
            lw.WriteLine(traceback.format_exc())
        except Exception:
            pass
        raise
