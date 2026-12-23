# -*- coding: utf-8 -*-
"""
NX Open Journal : 설계 어셈블리에서 볼트 조인트 뽑아내기 (1단계 탐침)

무엇을 하는가
-------------
구조 설계 어셈블리(.prt)를 열고 실행하면, 어셈블리에 부품으로 들어가 있는
볼트를 찾아서 "어느 부품과 어느 부품이 볼트 몇 개로 체결되는지" 목록을 만듭니다.

  Bracket_A  <->  Panel_Top    M3 x 3
  Panel_Top  <->  Frame_Main   M4 x 6

그리고 **어느 조인트에도 나타나지 않는 부품**을 따로 경고합니다.
볼트를 모델에 안 넣은 조인트를 찾아내기 위한 것입니다.

무엇을 하지 않는가
------------------
아무것도 만들지 않고 아무것도 바꾸지 않습니다. 읽기만 합니다.
.sim 파일도 건드리지 않습니다. 실제 모델에 그대로 돌려 보셔도 안전합니다.

사용법
------
1. 구조 설계 어셈블리(.prt)를 연다. (열해석용 이상화 모델이 아니라 원본)
2. File -> Execute -> NX Open... 으로 이 파일을 실행한다.
3. Information 창과 .prt 옆에 생긴 nx_bolt_scan_*.csv 를 확인한다.

읽을 곳
-------
  [1] 부품 이름 목록      -> 볼트가 어떤 이름으로 들어와 있는지 확인
  [2] 볼트로 인식한 것    -> 규격이 제대로 읽혔는지 확인
  [3] 조인트 목록         -> 실제 조인트와 대조 (여기가 핵심)
  [4] 고아 부품           -> 볼트가 빠졌을 가능성이 있는 곳

설정을 바꾸려면 Coupling/config/bolt_scan.json 을 고치세요.
없으면 이 파일 맨 위의 기본값으로 동작합니다.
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
    import NXOpen.Assemblies
except ImportError:
    pass

try:
    import NXOpen.UF
except ImportError:
    pass


#: 도구 버전 - journals/ 의 저널 전체가 같은 버전입니다 (README 의 "버전").
VERSION = "0.9.15 (2026-12-03)"


# --------------------------------------------------------------------------
# 기본 설정 (Coupling/config/bolt_scan.json 이 있으면 그쪽이 이깁니다)
# --------------------------------------------------------------------------
CONFIG_FILENAME = "bolt_scan.json"

#: 열모델 부품 이름 목록 (.prt 에서 돌릴 때의 대비책 - .sim 에서 돌리면 FEM 과 직접
#: 맞추므로 필요 없다). 있으면 열모델에 없는 조인트를 걸러낸다.
THERMAL_PARTS_FILENAME = "thermal_parts.csv"

DEFAULTS = {
    # 부품 이름이 이 중 하나라도 포함하면 볼트 후보로 봅니다 (대소문자 무시).
    "bolt_name_keywords": [
        "BOLT", "SCREW", "SHCS", "HEXCAP", "CAPSCREW", "FASTENER",
        "BHCS", "FHCS", "볼트", "스크류",
    ],
    # 이 단어가 들어 있으면 볼트가 아닌 것으로 봅니다 (와셔/너트 등).
    "exclude_keywords": [
        "WASHER", "NUT", "INSERT", "HELICOIL", "와셔", "너트",
    ],
    # (3.5) 숨긴 (Blank) 바디는 읽지 않는다. 기본은 읽고 [5] 에 알린다 (덮개를 숨겨 두고
    # 돌려도 조인트가 빠지지 않게).
    "skip_hidden_bodies": False,
    # 부품 속성에서 규격을 찾을 때 볼 속성 이름들.
    "size_attributes": ["SIZE", "THREAD", "SPEC", "NOMINAL", "DIA", "규격"],
    # 품번 -> 규격 대응표. 이름에 규격이 없는 경우에 씁니다.
    # 예: {"P-12345": "M3", "P-12346": "M4"}
    "part_number_to_size": {},
    # 볼트 축 방향. "auto" 면 볼트가 가장 길게 뻗은 쪽을 축으로 봅니다.
    # 부품 파일마다 축 관례가 달라서, Z 로 고정하면 관례가 다른 볼트가
    # 통째로 빠집니다. X·Y·Z 를 주면 그 축을 그대로 씁니다.
    "bolt_axis": "auto",
    # 1등이 2등보다 이 배 이상 길 때만 자동으로 고릅니다.
    "bolt_axis_ratio": 1.2,
    # 자동으로 못 고를 때 쓸 축.
    "bolt_axis_fallback": "Z",
    # 볼트가 관통하는 부품을 찾을 때 축을 앞뒤로 얼마나 늘려 볼지 (mm).
    "axis_margin": 2.0,
    # 두 부품이 '닿아 있다' 고 볼 최대 틈 (mm).
    "max_contact_gap": 1.0,
    # 축이 면 경계를 이만큼 벗어나도 통과 (mm).
    "face_slack": 1.0,
    # 이 안쪽이면 평면으로 봅니다 (mm).
    "planar_tolerance": 0.01,
    # 부품당 볼 면의 최대 개수 (속도 제한).
    "max_faces_per_part": 20000,
    # 설계 어셈블리가 열모델(.fem) 부품을 이 비율 이상 품어야 top 으로 믿는다.
    # 모자라면 .afm 이 가리키는 설계를 연다.
    "design_cover_min": 0.8,
    # 재료 검사 (방식 U): 볼트 둘레의 점이 부품 바디 안인지 NX 에 묻는다.
    "material": True,
    # 볼트 둘레를 볼 링 반지름 (볼트 지름의 배수).
    "material_rings": [0.8, 1.2, 1.8, 2.6],
    # 링 위의 점 수와, 그중 안에 있어야 '두른다' 고 볼 비율.
    "material_points": 8,
    "material_share": 0.75,
    # 축 방향으로 자르는 간격 (mm). 경계는 부품 평면과 이분법으로 다듬는다.
    "material_step": 1.0,
    # 정답지로 방식을 못 고를 때, U 가 A 보다 쌍을 더 찾으면 U 를 쓴다.
    "material_auto": True,
    # 이 안쪽이면 '확실히 맞닿음' 으로 봅니다 (mm).
    "tight_contact_gap": 0.3,
    # 볼트 하나가 이보다 많은 부품을 지나면 축 판정을 의심합니다.
    "max_parts_per_bolt": 4,
    # 판정 방식. "auto" 면 구멍 방식, 구멍을 못 읽으면 평면 방식(전부 낮음).
    "joint_method": "auto",
    # (3.13) 볼트 중심 · 부품 A 구멍 중심 · 부품 B 구멍 중심이 이 안 (mm) 에서 한 축 위면
    # 볼트 체결의 근거가 확실하다 (조인트 목록에 '중심 일치'). 어긋나면 신뢰도 '보통'.
    "coaxial_tolerance": 0.1,
    # 구멍 벽을 찾을 반경 = max(지름 x 배수, 지름/2 + 여유)
    "hole_radius_multiplier": 1.5,
    "hole_radius_extra": 3.0,
    # 열모델(FEM) 대조. "auto" 면 .sim 이 로드되어 있고 FE 모델의 절반
    # 이상을 설계 부품에 이을 수 있을 때만 적용합니다.
    "fem_filter": "auto",
    "fem_filter_min_ratio": 0.5,
    # 와셔가 함께 체결된 볼트만 구조 조인트로 봅니다. 커넥터는 보통 와셔
    # 없이 체결되고 열모델에서 빠집니다. "auto" 면 볼트의 이 비율 이상에
    # 와셔가 있을 때만 켭니다 (와셔를 모델링하지 않은 모델도 있으므로).
    "washer_only": "auto",
    "washer_keywords": ["WASHER", "WSHR", "와셔"],
    "washer_min_ratio": 0.3,
    # 두 부품의 면이 이 안쪽에서 전부 겹치면 '같은 자리의 중복' 으로 봅니다.
    "duplicate_tolerance": 0.05,
    # 두 부품 사이 틈에 심이 있으면 이만큼까지 이어 줍니다 (mm).
    "max_shim_gap": 5.0,
    # 볼트 자리표가 형상에서 이만큼(지름의 배수) 넘게 벗어나면 형상을 믿습니다.
    "position_check_multiplier": 1.5,
    # 결과 파일을 둘 폴더. 비우면 이 저널 파일과 같은 폴더.
    # (모델 폴더까지 왔다 갔다 하지 않아도 되도록)
    "output_dir": "",
}


# --------------------------------------------------------------------------
# 공통 유틸
# --------------------------------------------------------------------------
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


class ErrorTally(object):
    """
    실패 사유를 종류별로 센다.

    그냥 리스트에 담으면 앞쪽에서 반복되는 한 가지 사유가 상한을 다 채워서
    정작 궁금한 사유가 가려진다. (실제로 그 일이 있었다)
    """

    def __init__(self):
        self.counts = {}
        self.samples = {}

    def add(self, kind, detail=None):
        self.counts[kind] = self.counts.get(kind, 0) + 1
        if detail is not None and kind not in self.samples:
            self.samples[kind] = "%s" % detail

    def report(self, log, indent="    "):
        for kind in sorted(self.counts, key=lambda k: -self.counts[k]):
            log.w("%s%-46s %d 건" % (indent, kind[:46], self.counts[kind]))
            sample = self.samples.get(kind)
            if sample:
                log.w("%s    -> %s" % (indent, sample[:120]))


class Stopwatch(object):
    """단계별 걸린 시간 - [결과 파일] 에 한 줄 ("시간    : 부품 읽기 3.1 초, ...")."""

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


#: 마지막 실행의 로그 - 다른 저널이 조용히(quiet) 부른 뒤 요점을 꺼내 보인다
LAST_LOG = {"log": None}


#: (3.15) 창에 안 보여도 끝에 몇 줄인지 알리는 줄 표시
FLAG_MARKS = ("[실패]", "[주의]", "[오류]", "[멈춤]", "[ERROR]")


def window_mode(config):
    """
    (3.15) NX Information 창에 보일 것: "summary" (요약만 - 기본, 자세한 것은 보고서 파일) 또는
    "full" (예전처럼 다). 환경 변수 NX_THERMAL_INFORMATION 이 있으면 그것 (시험용).
    """
    value = os.environ.get("NX_THERMAL_INFORMATION") or \
        (config or {}).get("information_window") or "summary"
    return ("%s" % value).strip().lower()


class Log(object):
    def __init__(self, session, quiet=False):
        """quiet 면 창에 쓰지 않고 줄만 모은다 (보고서 파일에는 그대로 씀)."""
        self.quiet = quiet
        self.lw = session.ListingWindow
        try:
            self.lw.Open()
        except Exception:
            self.lw = None
        self.lines = []
        # (3.15) summary_only 를 부르면 이 제목으로 시작하는 단락만 창에 (나머지는 보고서 파일)
        self.summary_titles = ()
        self.hidden = False
        self.reached = False
        self.flagged = []

    def w(self, text=""):
        self.lines.append("%s" % text)
        if self.quiet:
            return
        if self.hidden:
            if any(mark in "%s" % text for mark in FLAG_MARKS):
                self.flagged.append("%s" % text)
            return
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
                fh.write("\n".join(self.lines) + "\n")
            return path
        except Exception:
            return None

    def finish(self, path, tail=25):
        """
        (3.15) 요약만 보였으면 전체를 path 에 쓰고 창 끝에 그 자리를 알린다. 요약에 이르기 전에
        멈췄으면 끝 tail 줄도 창에. 창에 안 보인 [주의] · [실패] 줄이 있으면 몇 줄인지와 앞의 셋.
        """
        if not self.summary_titles or self.quiet:
            return None
        saved = self.save(path)
        stopped = not self.reached
        self.hidden = False
        self.summary_titles = ()
        if stopped:
            self.w("")
            self.w("  (요약까지 가지 못하고 멈췄습니다 - 보고서의 끝 %d 줄)" % tail)
            for line in self.lines[-tail - 2:-2]:
                self.w(line)
        if self.flagged:
            self.w("")
            self.w("  창에 안 보인 [주의] · [실패] 줄 %d 개 (보고서에), 앞의 %d 개:"
                   % (len(self.flagged), min(3, len(self.flagged))))
            for line in self.flagged[:3]:
                self.w("    %s" % line.strip()[:110])
        self.w("")
        self.w("  보고서 전체: %s" % saved if saved else
               "  [주의] 보고서를 쓰지 못했습니다: %s" % path)
        return saved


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
            "    - known_joints 를 파일 맨 끝 } 뒤에 붙임 -> 이미 있는 줄의 [] 안에"]
        return None, problem


def load_config(part, log):
    """
    Coupling/config/bolt_scan.json 을 찾아 읽는다. 없으면 기본값.

    .prt 옆에 둔 설정이 저장소에 딸려 온 기본 설정보다 우선한다.
    모델마다 볼트 명명이 다를 수 있으므로, 그 모델 옆의 설정이 이겨야 한다.

    설정 파일이 **있는데 읽을 수 없으면 None** 을 돌려주고 실행을 멈춘다.
    예전에는 경고 한 줄만 남기고 다른 설정으로 돌았는데, 그러면 손으로 적은
    정답지가 조용히 무시된 채 몇 분을 돌고 나서야 알게 된다.
    """
    config = dict(DEFAULTS)

    directories = []
    part_path = get_attr(part, "FullPath")
    if part_path:
        directories.append(os.path.join(os.path.dirname(part_path), "config"))
        directories.append(os.path.dirname(part_path))
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        directories.append(os.path.join(os.path.dirname(here), "config"))
        directories.append(os.path.join(os.path.dirname(here), "Coupling", "config"))
        directories.append(os.path.join(here, "config"))
        directories.append(here)
    except Exception:
        pass

    for directory in directories:
        path = os.path.join(directory, CONFIG_FILENAME)
        if os.path.isfile(path):
            data, problem = read_json(path)
            if problem:
                log.w("")
                log.w("[멈춤] 설정 파일을 읽지 못해 실행하지 않았습니다.")
                log.w("  파일: %s" % path)
                for line in problem:
                    log.w("  %s" % line)
                log.w("")
                log.w("  고친 뒤 다시 실행해 주세요. 모델은 그대로입니다.")
                return None
            if not isinstance(data, dict):
                log.w("[멈춤] 설정 파일이 { ... } 모양이 아닙니다: %s" % path)
                return None
            config.update(data)
            log.w("  설정    : %s" % path)
            if REPAIRS:
                log.w("  [주의] 설정 파일의 문법 실수를 고쳐서 읽었습니다 (파일은 그대로):")
                for fix in REPAIRS[:6]:
                    log.w("           - %s" % fix)
                log.w("         메모장에서 그 줄을 고치시면 이 안내가 사라집니다.")
            known = data.get("known_joints") or []
            if known:
                log.w("  정답지  : %d 쌍" % len(known))
            return config

    log.w("  설정    : (기본값 사용 - Coupling/config/%s 없음)" % CONFIG_FILENAME)
    return config


# --------------------------------------------------------------------------
# .sim 에서 구조 어셈블리로 거슬러 올라가기
# --------------------------------------------------------------------------
#: .sim -> .fem -> 이상화 part -> 설계 part 로 이어지는 고리의 후보 이름들.
#: 릴리스마다 이름이 달라서 전부 시도하고, 통한 것을 기록한다.
PARENT_LINKS = ("FemPart", "Fem", "IdealizedPart", "MasterPart",
                "MasterPartFile", "AssociatedPart", "OwningPart")


def looks_like_bolt_name(name):
    """이름만 보고 볼트 같은가. 어셈블리를 고를 때 쓴다 (설정을 읽기 전이다)."""
    upper = ("%s" % (name or "")).upper()
    if any(keyword.upper() in upper
           for keyword in DEFAULTS["bolt_name_keywords"]):
        return True
    return bool(size_from_text(upper)) and looks_threaded(upper)


def is_design_body(body):
    """
    설계 형상의 바디인가. FEM part 의 다각형 바디(CAEBody)는 아니다.

    실제로 .sim 만 열었을 때 FEM 트리(.afm -> .fem)가 'CAEBody 를 가진
    어셈블리' 로 뽑혀 설계 대신 훑였다 (부품 23 개, 볼트 0 개).
    """
    return "CAE" not in type(body).__name__.upper()


def prototype_has_bodies(component):
    prototype = get_attr(component, "Prototype")
    collection = get_attr(prototype, "Bodies") if prototype is not None else None
    if collection is None:
        return False
    try:
        return any(is_design_body(body) for body in collection)
    except Exception:
        return False


def assembly_leaves(part, limit=5000):
    """어셈블리의 리프 부품들 (억제된 것 제외). 점수 매기기 · 로드에 쓴다."""
    assembly = get_attr(part, "ComponentAssembly")
    root = get_attr(assembly, "RootComponent") if assembly is not None else None
    if root is None:
        return []
    leaves, stack, seen = [], [root], set()
    while stack and len(leaves) < limit:
        component = stack.pop()
        tag = get_attr(component, "Tag")
        if tag in seen:
            continue
        seen.add(tag)
        if component is not root and is_suppressed(component):
            continue
        ok, children = call(component.GetChildren)
        children = list(children) if ok and children else []
        if children:
            stack.extend(children)
        elif component is not root:
            leaves.append(component)
    return leaves


def assembly_score(part):
    """
    이 part 가 '구조 설계 어셈블리' 로 쓸 만한지 점수를 매긴다.

    자식이 있다고 어셈블리가 아니다. 어셈블리 FEM(.afm)은 .fem 을 자식으로
    갖고, FEM 에는 볼트가 없다 (이상화할 때 지운다). 그래서 세 가지를 센다.

    {"total": 부품 수, "with_bodies": 바디를 가진 부품 수,
     "bolts": 볼트 이름인 부품 수, "bolt_bodies": 그중 바디를 가진 것}
    """
    score = {"total": 0, "with_bodies": 0, "bolts": 0, "bolt_bodies": 0}
    for component in assembly_leaves(part):
        score["total"] += 1
        bodies = prototype_has_bodies(component)
        score["with_bodies"] += int(bodies)
        if looks_like_bolt_name(component_name(component)):
            score["bolts"] += 1
            score["bolt_bodies"] += int(bodies)
    return score


def load_fully(part, log):
    """
    형상 없이(부분 로드로) 열린 설계 어셈블리의 부품을 전부 로드한다.

    .sim 만 열면 설계 부품은 형상 없이 열려 있을 수 있다. 그러면 볼트도
    구멍도 못 읽는다. 로드는 파일을 바꾸지 않는다 - Assembly Navigator 의
    'Fully Load' 와 같다. (로드한 부품 수, 실패한 수) 를 돌려준다.
    """
    loaded = failed = 0
    fn = get_attr(part, "LoadThisPartFully")
    if callable(fn):
        call(fn)
    # 아예 열리지 않은 부품(Prototype 없음)은 어셈블리째로 연다
    # (Assembly Navigator 의 Open -> Whole Assembly 와 같다)
    if any(get_attr(component, "Prototype") is None
           for component in assembly_leaves(part)):
        assembly = get_attr(part, "ComponentAssembly")
        root = get_attr(assembly, "RootComponent") if assembly is not None \
            else None
        opener = get_attr(assembly, "OpenComponents") if assembly is not None \
            else None
        option = get_attr(get_attr(get_attr(get_attr(NXOpen, "Assemblies"),
                                            "ComponentAssembly"),
                                   "OpenOption"), "WholeAssembly")
        if callable(opener) and root is not None and option is not None:
            ok, children = call(root.GetChildren)
            if ok and children:
                call(opener, option, list(children))
    done = set()
    for component in assembly_leaves(part):
        if prototype_has_bodies(component):
            continue
        prototype = get_attr(component, "Prototype")
        fn = get_attr(prototype, "LoadThisPartFully") \
            if prototype is not None else None
        tag = get_attr(prototype, "Tag")
        if not callable(fn) or tag in done:
            continue
        done.add(tag)
        ok, _ = call(fn)
        if ok and prototype_has_bodies(component):
            loaded += 1
        else:
            failed += 1
    return loaded, failed


def path_key(path):
    """
    경로에서 부품을 식별할 키. 보통은 파일 이름이다.

    Teamcenter 경로(@DB/품번/리비전)는 마지막 조각이 리비전("A")이라 파일
    이름만 쓰면 리비전이 같은 부품끼리 전부 한 키가 된다. 품번/리비전을 쓴다.
    """
    text = ("%s" % path).replace("\\", "/")
    if text.upper().startswith("@DB/"):
        return "/".join(text.split("/")[1:3]).lower()
    return os.path.basename(text).lower()


def part_key(part):
    """part 를 식별할 이름. 경로가 있으면 파일 이름."""
    path = get_attr(part, "FullPath")
    if path:
        return path_key(path)
    name = get_attr(part, "Name")
    return ("%s" % name).lower() if name else None


def referenced_parts(part):
    """이 어셈블리가 부품으로 품고 있는 part 들의 이름."""
    assembly = get_attr(part, "ComponentAssembly")
    root = get_attr(assembly, "RootComponent") if assembly is not None else None
    if root is None:
        return set()

    names = set()
    stack = [root]
    seen = set()
    while stack:
        component = stack.pop()
        tag = get_attr(component, "Tag")
        if tag in seen:
            continue
        seen.add(tag)

        prototype = get_attr(component, "Prototype")
        if prototype is not None:
            key = part_key(prototype)
            if key:
                names.add(key)

        ok, children = call(component.GetChildren)
        if ok and children:
            stack.extend(children)
    return names


#: 해석 쪽 파일 이름. 설계 어셈블리 후보가 아니다.
#:   model.sim, model.afm, bracket_fem1.fem, bracket_fem1_i.prt (이상화 파트)
CAE_FILE = re.compile(r"\.(fem|afm|sim)$|_fem\d*(_i)?\.prt$|_i\.prt$", re.I)


def is_cae_part(part):
    """
    이상화 파트나 FEM · SIM 인가. 이름과 객체의 종류로 본다.

    Teamcenter 경로(@DB/...)는 확장자가 없어서 이름으로는 모른다. FEM ·
    SIM part 는 BaseFEModel · Simulation 을 가지므로 그것으로도 본다.
    """
    path = get_attr(part, "FullPath") or get_attr(part, "Name") or ""
    if CAE_FILE.search(os.path.basename("%s" % path)):
        return True
    kind = type(part).__name__
    if kind in ("FemPart", "AssyFemPart", "SimPart"):
        return True
    return any(get_attr(part, name) is not None
               for name in ("BaseFEModel", "Simulation"))


#: 고른 어셈블리가 열모델 부품을 몇 개 품었는지 (품은 수, 열모델 부품 수).
LAST_PICK = {"cover": None, "opened": []}


def loose_key(key):
    """
    열모델 쪽과 설계 쪽을 맞출 이름. FEM 이 붙이는 꼬리(_fem1, _i)와 확장자,
    버전 꼬리([1.1])를 떼고 공백 · 대소문자를 무시한다 (FEM 대조와 같은 규칙).
        Bracket [1.1].prt, Bracket_fem1.fem, Bracket_fem1_i.prt -> BRACKET
    """
    text = ("%s" % key).replace("\\", "/")
    if text.upper().startswith("@DB/"):
        text = (text.split("/") + ["", ""])[1]      # @DB/품번/리비전 -> 품번
    text = os.path.basename(text)
    return normalised(split_version(plain_part_name(
        text, DEFAULT_FEM_SUFFIXES))[0])


def thermal_design_keys(session, part=None):
    """
    열모델이 가리키는 설계 쪽. (부품 FEM 이 가리키는 설계 부품 이름들,
    어셈블리 FEM(.afm) 이 가리키는 설계 경로들).

    .sim 을 열면 .fem · .afm 도 열려 있고, 각각 원본 CAD 경로를 안다.
    열모델이 기준이므로 **그 부품들을 가장 많이 품은 설계 어셈블리**가
    훑을 어셈블리다.
    """
    leaves, tops = [], []
    collection = get_attr(session, "Parts")
    try:
        holders = list(collection) if collection is not None else []
    except Exception:
        holders = []
    for holder in holders:
        own = ("%s" % (get_attr(holder, "FullPath") or "")).lower()
        kind = type(holder).__name__
        is_afm = own.endswith(".afm") or kind == "AssyFemPart"
        is_fem = own.endswith(".fem") or kind == "FemPart"
        if not (is_afm or is_fem):
            continue
        # 부품 FEM 하나 = 이름 후보 묶음 하나 (FEM 파일 이름, 가리키는 CAD 이름)
        names = set([loose_key(own)]) if is_fem and own else set()
        for name in FEM_PATH_LINKS:
            value = get_attr(holder, name)
            if not value or callable(value):
                continue
            text = "%s" % value
            lowered = text.lower()
            if not (lowered.endswith(".prt") or lowered.startswith("@db/")):
                continue
            if is_afm:
                if text not in tops:
                    tops.append(text)
            else:
                names.add(loose_key(text))
            break
        names.discard("")
        if is_fem and names and names not in leaves:
            leaves.append(names)
    # .sim 이 직접 쓰는 어셈블리 FEM 이 top 이다. 나머지 .afm 은 하위다.
    own_fem = get_attr(part, "FemPart") if part is not None else None
    for name in FEM_PATH_LINKS:
        value = get_attr(own_fem, name) if own_fem is not None else None
        if value and not callable(value) and "%s" % value in tops:
            tops.remove("%s" % value)
            tops.insert(0, "%s" % value)
            break
    return leaves, tops


def tree_keys(part):
    """어셈블리 트리의 부품 이름들 (파일 이름 · 화면 이름, 버전 꼬리 뗌)."""
    keys = set()
    assembly = get_attr(part, "ComponentAssembly")
    root = get_attr(assembly, "RootComponent") if assembly is not None else None
    stack, seen = ([root] if root is not None else []), set()
    while stack:
        component = stack.pop()
        tag = get_attr(component, "Tag")
        if tag in seen:
            continue
        seen.add(tag)
        keys.add(loose_key(component_name(component)))
        prototype = get_attr(component, "Prototype")
        for name in ("FullPath", "Name"):
            value = get_attr(prototype, name) if prototype is not None else None
            if value:
                keys.add(loose_key(value))
        ok, children = call(component.GetChildren)
        if ok and children:
            stack.extend(children)
    keys.discard("")
    return keys


def find_design_assembly(session, part, log):
    """
    구조 설계의 **top assembly** 를 찾는다.

    고리(.sim -> .fem -> 이상화 -> 설계)를 따라가 후보를 모으고, 열려 있는
    part 도 전부 후보에 넣는다. 그중에서

      - 다른 후보의 부품으로 들어가 있지 않고 (= 위에 아무것도 없는 top)
      - 바디를 가진 부품이 가장 많은

    것을 고른다. 자식이 있다고 어셈블리가 아니다. 어셈블리 FEM 은 .fem 을
    자식으로 갖는데 거기엔 바디가 없다.
    """
    candidates = {}

    def consider(candidate, trail):
        if candidate is None:
            return
        tag = get_attr(candidate, "Tag")
        if tag is None or tag in candidates:
            return
        score = assembly_score(candidate)
        if score["total"]:
            entry = {"part": candidate, "trail": trail}
            entry.update(score)
            candidates[tag] = entry

    consider(part, "작업 part")

    visited = []
    queue = [(part, [])]
    while queue:
        current, path = queue.pop(0)
        tag = get_attr(current, "Tag")
        if tag in visited:
            continue
        visited.append(tag)

        holders = [(current, path)]
        simulation = get_attr(current, "Simulation")
        if simulation is not None:
            holders.append((simulation, path + ["Simulation"]))

        for holder, trail in holders:
            for name in PARENT_LINKS:
                related = get_attr(holder, name)
                if related is None:
                    continue
                consider(related, " -> ".join(trail + [name]) or name)
                queue.append((related, trail + [name]))

    collection = get_attr(session, "Parts")
    if collection is not None:
        try:
            for other in collection:
                consider(other, "열려 있는 part")
        except Exception:
            pass

    if not candidates:
        # 어셈블리가 하나도 없다 - .sim 만 열고 설계는 열리지 않은 경우다.
        # 열모델 쪽 파일이 가리키는 원본 CAD 를 열어 본다.
        for path in design_paths(session, part, candidates)[:3]:
            opened = open_part(session, path)
            if opened is not None:
                consider(opened, "열어 봄: %s" % os.path.basename(path))
    if not candidates:
        return None, None

    # 다른 **설계** 후보에 부품으로 들어가 있으면 top 이 아니다. 이상화
    # 파트는 설계 어셈블리를 품으므로 세지 않는다 - 세면 진짜 top 이
    # '누군가의 하위' 가 되어 하위 어셈블리와 구별되지 않는다.
    def mark():
        for entry in candidates.values():
            entry["is_cae"] = is_cae_part(entry["part"])
        contained = set()
        for entry in candidates.values():
            if not entry["is_cae"]:
                contained |= referenced_parts(entry["part"])
        for entry in candidates.values():
            key = part_key(entry["part"])
            entry["is_top"] = not (key and key in contained)

    def consider_loaded(opened, trail):
        """연 part 를 후보로. 부품 트리조차 안 보이면 먼저 로드한다."""
        consider(opened, trail)
        if get_attr(opened, "Tag") not in candidates:
            fn = get_attr(opened, "LoadThisPartFully")
            if callable(fn):
                call(fn)
                consider(opened, trail)

    mark()

    # 열모델이 기준이다. .fem 들이 가리키는 설계 부품을 가장 많이 품은 설계
    # 어셈블리를 훑는다. 세션에 하위 어셈블리만 열려 있으면(전에 따로 열었던
    # 것) 그것이 볼트를 가졌다는 이유로 뽑혀, 열모델 부품의 일부만 보게 된다.
    # 그런 후보뿐이면 .afm 이 가리키는 top 을 연다.
    leaves, tops = thermal_design_keys(session, part)
    LAST_PICK["cover"], LAST_PICK["opened"] = None, []

    def cover():
        for entry in candidates.values():
            if not leaves:
                entry["cover"] = None
                continue
            keys = tree_keys(entry["part"])
            entry["cover"] = (sum(1 for names in leaves if names & keys),
                              len(leaves))

    def share(entry):
        found = entry.get("cover")
        return round(found[0] / float(found[1]), 2) if found else 0.0

    tried = []
    cover()
    need = float(DEFAULTS.get("design_cover_min", 0.8))
    if leaves and not any(not entry["is_cae"] and share(entry) >= need
                          for entry in candidates.values()):
        for path in tops[:3]:
            opened = open_part(session, path)
            tried.append((path, opened is not None))
            if opened is None:
                continue
            consider_loaded(opened, "열모델(.afm)이 가리킴: %s"
                            % os.path.basename(path))
            entry = candidates.get(get_attr(opened, "Tag"))
            if entry is None:
                continue
            LAST_PICK["opened"].append(path)
            log.w("  [열기] 열모델(.afm)이 가리키는 설계 어셈블리: %s" % path)
            if entry["bolts"] and not entry["bolt_bodies"]:
                loaded, failed = load_fully(entry["part"], log)
                log.w("  [로드] 형상 없이 열린 부품 %d 개를 로드함 (실패 %d)"
                      % (loaded, failed))
                entry.update(assembly_score(entry["part"]))
            cover()
            if share(entry) >= need:
                break                   # 열모델을 다 품은 설계를 찾았다
        mark()
        cover()

    # 순서가 중요하다.
    #   1. **형상이 있는 볼트**가 있어야 한다. 어셈블리 FEM(.afm)은 .fem 을
    #      부품으로 갖는데 FEM 에는 볼트가 없다 (이상화할 때 지운다). 볼트
    #      없는 트리를 훑으면 "볼트를 하나도 못 찾음" 으로 끝난다. 실제로 그랬다.
    #   2. 형상(바디)이 있어야 한다. 없으면 볼트도 구멍도 못 읽는다.
    #   3. 이상화 · FEM 쪽 파일이 아니어야 한다. NX 는 어셈블리를 이상화할 때
    #      이상화 파트가 **설계 어셈블리를 하위 부품으로 품게** 만든다.
    #   4. 그다음에 top 인지, 볼트 · 바디가 많은지.
    #   (열모델 부품을 더 많이 품은 것이 top 보다 먼저다.)
    def rank(entries):
        return sorted(entries, key=lambda e: (
            -int(e["bolt_bodies"] > 0), -int(e["with_bodies"] > 0),
            int(e["is_cae"]), -share(e), -int(e["is_top"]), -e["bolt_bodies"],
            -e["with_bodies"], -e["total"]))

    ranked = rank(candidates.values())

    # 형상 있는 볼트가 어디에도 없으면 설계 어셈블리가 형상 없이(부분 로드로)
    # 열린 것이다. .sim 만 열면 그렇게 된다. 설계 어셈블리를 로드해 본다.
    if ranked[0]["bolt_bodies"] == 0:
        designs = [e for e in ranked if not e["is_cae"]]
        # 볼트 이름이 있는 설계 어셈블리가 세션에 없다 - 구조 설계 .prt 를 열지
        # 않고 .sim 에서 실행한 것이다. 열모델 쪽 파일(.afm 등)이 가리키는
        # 원본 CAD 경로를 따라가 직접 연다.
        if not any(e["bolts"] for e in designs):
            for path in design_paths(session, part, candidates)[:3]:
                opened = open_part(session, path)
                tried.append((path, opened is not None))
                if opened is None:
                    continue
                consider_loaded(opened, "열어 봄: %s" % os.path.basename(path))
                log.w("  [열기] 구조 설계를 열었습니다: %s" % path)
                entry = candidates.get(get_attr(opened, "Tag"))
                if entry is not None and entry["bolts"]:
                    break               # 볼트 있는 어셈블리를 찾았다
            mark()
            designs = [e for e in rank(candidates.values()) if not e["is_cae"]]
        for entry in [e for e in designs if e["bolts"]][:2] or designs[:1]:
            loaded, failed = load_fully(entry["part"], log)
            if loaded or failed:
                log.w("  [로드] %s: 형상 없이 열린 부품 %d 개를 로드함 (실패 %d)"
                      % (os.path.basename("%s" % (get_attr(entry["part"],
                                                           "FullPath") or "?")),
                         loaded, failed))
            entry.update(assembly_score(entry["part"]))
        cover()
        ranked = rank(candidates.values())

    log.w("  어셈블리 후보:")
    for entry in ranked[:6]:
        tags = []
        if entry["is_top"]:
            tags.append("top")
        if entry["is_cae"]:
            tags.append("이상화·FEM")
        log.w("    %-34s 부품 %4d, 바디 %4d, 볼트 %3d%s %-14s (%s)"
              % (("%s" % (get_attr(entry["part"], "FullPath")
                          or get_attr(entry["part"], "Name")))[-34:],
                 entry["total"], entry["with_bodies"], entry["bolt_bodies"],
                 ", 열모델 부품 %d/%d" % entry["cover"] if entry.get("cover")
                 else "",
                 "[%s]" % ", ".join(tags) if tags else "",
                 entry["trail"]))

    best = ranked[0]
    LAST_PICK["cover"] = best.get("cover")
    if best.get("cover") and share(best) < need and not best["is_cae"]:
        log.w("  [주의] 고른 어셈블리가 열모델 부품의 %d/%d 만 품고 있습니다."
              % best["cover"])
        log.w("         top assembly 가 아닐 수 있습니다. 열모델(.afm)이 가리키는"
              " 설계를 열지 못했습니다.")
    if best["bolt_bodies"] == 0 and best["is_cae"]:
        # FEM 트리를 설계인 줄 알고 훑으면 볼트가 하나도 없다. 멈추고 알린다.
        log.w("")
        log.w("  [멈춤] 볼트가 들어 있는 구조 설계 어셈블리를 찾지 못했습니다.")
        log.w("         지금 열려 있는 것은 이상화 · FEM 쪽뿐입니다 (볼트는 FEM 에서")
        log.w("         지워지므로 여기서는 볼트를 찾을 수 없습니다).")
        if tried:
            log.w("         열어 보려 한 경로:")
            for path, ok in tried:
                log.w("           %s  %s" % ("열림" if ok else "못 엶", path[-70:]))
        else:
            log.w("         열모델 쪽 파일에서 원본 CAD 경로를 찾지 못했습니다.")
        log.w("         구조 설계 top assembly(.prt)를 File -> Open 에서 Fully Load 로")
        log.w("         열어 둔 채로 .sim 에서 다시 실행해 주세요.")
        return None, None
    if best["with_bodies"] == 0:
        log.w("  [주의] 형상(바디)이 있는 어셈블리가 하나도 없습니다.")
        log.w("         구조 설계 어셈블리가 형상까지 로드되어 있지 않습니다.")
    return best["part"], best["trail"]


def design_paths(session, part, candidates):
    """
    열모델 쪽 파일이 가리키는 원본 CAD 경로들 (FullPathForAssociatedCadPart 등).

    설계 어셈블리가 세션에 없을 때 열어 보려는 것이다. **어셈블리 FEM(.afm)이
    가리키는 것**이 top assembly 이므로 먼저 둔다. 부품 FEM(.fem)은 단품
    부품을 가리키고, 이상화 파트(_i)는 설계가 아니므로 뒤로 보낸다.
    """
    holders = [part] + [entry["part"] for entry in candidates.values()]
    collection = get_attr(session, "Parts")
    if collection is not None:
        try:
            holders.extend(list(collection))
        except Exception:
            pass
    found = {}
    for holder in holders:
        own = ("%s" % (get_attr(holder, "FullPath") or "")).lower()
        if own.endswith(".afm"):
            rank = 0
        elif get_attr(holder, "ComponentAssembly") is not None and \
                assembly_leaves(holder, limit=1):
            rank = 1
        else:
            rank = 2
        for name in FEM_PATH_LINKS:
            value = get_attr(holder, name)
            if not value or callable(value):
                continue
            text = "%s" % value
            lowered = text.lower()
            # .prt 파일이나 Teamcenter 경로(@DB/품번/리비전)만. FEM 은 아니다.
            if not (lowered.endswith(".prt") or lowered.startswith("@db/")):
                continue
            idealized = bool(CAE_FILE.search(os.path.basename(text)))
            key = (rank, idealized)
            if text not in found or key < found[text]:
                found[text] = key
    return sorted(found, key=lambda text: found[text])


def open_part(session, path):
    """경로의 part 를 연다 (이미 열려 있으면 그것). 못 열면 None."""
    collection = get_attr(session, "Parts")
    if collection is None:
        return None
    wanted = path_key(path)
    try:
        for existing in collection:
            if part_key(existing) == wanted:
                return existing
    except Exception:
        pass
    for name in ("OpenBase", "Open"):
        fn = get_attr(collection, name)
        if not callable(fn):
            continue
        ok, result = call(fn, path)
        if not ok or result is None:
            continue
        if isinstance(result, (tuple, list)):
            result = next((item for item in result
                           if get_attr(item, "ComponentAssembly") is not None),
                          None)
        if result is not None:
            return result
    return None


# --------------------------------------------------------------------------
# 열모델(FEM) 과 대조 - FEM 이 있는 설계 부품만 조인트의 끝이 된다
# --------------------------------------------------------------------------
#: FE 모델에서 원본 설계 파트로 가는 고리의 후보 이름들.
#: 녹화로 확인된 적이 없어서 전부 시도하고, 통한 것을 리포트에 남긴다.
FEM_LINKS = ("FEModel", "ReferencedFEModel", "Prototype", "FemPart", "Fem",
             "OwningPart", "IdealizedPart", "MasterCadPart", "MasterPart",
             "AssociatedPart", "AssociatedCadPart", "MasterPartFile")

#: 경로를 **문자열로** 주는 속성들. 설계 파트가 로드되지 않아도 읽힌다.
FEM_PATH_LINKS = ("FullPathForAssociatedCadPart", "AssociatedCadPartFileName",
                  "MasterCadPartFileName", "MasterPartFileName")


def find_simulation_part(session, part):
    """
    로드된 .sim 을 찾는다.

    .sim 에서 실행했으면 그것이고, 설계 어셈블리에서 실행했어도 .sim 이
    함께 열려 있으면 찾아 쓴다.
    """
    candidates = [part]
    collection = get_attr(session, "Parts")
    if collection is not None:
        try:
            candidates.extend(list(collection))
        except Exception:
            pass
    for candidate in candidates:
        path = ("%s" % (get_attr(candidate, "FullPath") or "")).lower()
        if path.endswith(".sim"):
            return candidate
    return None


def occurrence_children(occurrence):
    """FE 모델 occurrence 의 하위 occurrence 들 (어셈블리 FEM 안의 부품 FEM)."""
    found = []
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
            items = list(value or [])
        except TypeError:
            continue
        found.extend(item for item in items if item is not None
                     and not isinstance(item, (str, bytes)))
        if found:
            break
    return found


def fe_occurrences(sim, session=None):
    """
    .sim 의 FE 모델 occurrence 를 **모든 층에서** 모은다.

    .sim -> 최상위 .afm -> 하위 .afm -> 부품 .fem 처럼 어셈블리 FEM 이 겹겹이
    있으면, .sim 에서 보이는 것은 최상위 .afm 의 자식(하위 .afm, 부품 .fem)
    까지다. **하위 .afm 안의 부품 .fem 은 그 .afm 파일 안에서만 보인다.**
    실제로 이것을 못 읽어 하위 어셈블리 부품이 전부 'FEM 없음' 이 되었다.

    그래서 .sim 뿐 아니라 **로드된 .afm 파일마다** 그 안을 훑는다:
      - part.FEModelOccurrences
      - FindObject("FEModelOccurrence[n]")  (녹화 저널에서 확인된 이름)
      - 각 occurrence 의 하위 (GetChildren 등)
    (occurrence 목록, "어디서 몇 개", {id(occurrence): 담고 있던 파일 이름})
    """
    found, seen, counts, container = [], set(), {}, {}

    def add(item, source, holder):
        tag = get_attr(item, "Tag")
        marker = tag if tag is not None else id(item)
        if marker in seen:
            return False
        seen.add(marker)
        found.append(item)
        counts[source] = counts.get(source, 0) + 1
        container[id(item)] = holder
        return True

    def scan(part, source, holder):
        for name in ("FemodelOccurrences", "FEModelOccurrences"):
            collection = get_attr(part, name)
            if collection is None:
                continue
            try:
                items = list(collection)
            except Exception:
                continue
            for item in items:
                add(item, source, holder)
        fn = get_attr(part, "FindObject")
        if callable(fn):
            misses, index = 0, 0
            while index < 3000 and misses < 300:
                index += 1
                ok, item = call(fn, "FEModelOccurrence[%d]" % index)
                if ok and item is not None:
                    add(item, source, holder)
                    misses = 0
                else:
                    misses += 1

    def file_name(part):
        return os.path.basename("%s" % (get_attr(part, "FullPath") or "")).lower()

    scan(sim, "sim", file_name(sim))

    # 하위 .afm 파일 안. occurrence 의 FE 모델이 담긴 파일과, 세션에 로드된 .afm.
    scanned = set([get_attr(sim, "Tag")])
    afms = []
    for occurrence in list(found):
        model = get_attr(occurrence, "Prototype") or get_attr(occurrence,
                                                                "FEModel")
        owner = get_attr(model, "OwningPart") if model is not None else None
        if owner is not None and file_name(owner).endswith(".afm"):
            afms.append(owner)
    collection = get_attr(session, "Parts") if session is not None else None
    if collection is not None:
        try:
            afms.extend(part for part in collection
                        if file_name(part).endswith(".afm"))
        except Exception:
            pass
    while afms:
        afm = afms.pop(0)
        tag = get_attr(afm, "Tag")
        if tag in scanned:
            continue
        scanned.add(tag)
        before = len(found)
        scan(afm, "afm 안", file_name(afm))
        for occurrence in found[before:]:
            model = get_attr(occurrence, "Prototype") or get_attr(occurrence,
                                                                    "FEModel")
            owner = get_attr(model, "OwningPart") if model is not None else None
            if owner is not None and file_name(owner).endswith(".afm"):
                afms.append(owner)

    queue = list(found)
    while queue:
        parent = queue.pop()
        for child in occurrence_children(parent):
            model = get_attr(parent, "Prototype") or get_attr(parent, "FEModel")
            owner = get_attr(model, "OwningPart") if model is not None else None
            if add(child, "하위", file_name(owner) if owner is not None
                   else container.get(id(parent), "")):
                queue.append(child)

    how = ", ".join("%s %d" % (key, counts[key]) for key in sorted(counts))
    return found, how, container


#: FEM · 이상화 파트 이름에서 떼어 낼 꼬리. 원본 설계 이름에 NX 나 해석자가
#: 붙인 것들이다. 뒤에서부터 반복해서 뗀다 (Bracket_A_fem1_i -> Bracket_A).
DEFAULT_FEM_SUFFIXES = [r"_fem\d*", r"_i", r"_idealized", r"_ideal",
                        r"_sim\d*", r"_afem\d*"]


def fem_display_name(text, suffixes=None):
    """
    FEM 파일 이름을 조인트에 쓸 이름으로. 대소문자는 그대로 둔다.

        "STS_Cover1 [1.0]_fem1.fem"  ->  "STS_Cover1 [1.0]"
        "Panel_A_fem1_i.prt"         ->  "Panel_A"

    .sim 에서 보이는 이름에서 NX 가 붙인 꼬리만 뗀 것이다. 조인트의 끝은
    이 이름으로 부른다 - 설계 어셈블리의 표시 이름은 열해석하는 사람이
    본 적 없는 이름일 수 있다.
    """
    base = os.path.basename(("%s" % (text or "")).replace("\\", "/"))
    base = re.sub(r"\.(prt|fem|afm|sim)$", "", base, flags=re.I)
    patterns = suffixes if suffixes is not None else DEFAULT_FEM_SUFFIXES
    changed = True
    while changed and base:
        changed = False
        for pattern in patterns:
            trimmed = re.sub("(?:%s)$" % pattern, "", base, flags=re.I)
            if trimmed != base and trimmed.strip():
                base, changed = trimmed, True
    return base.strip()


def plain_part_name(text, suffixes=None):
    """
    파일 이름에서 확장자와 CAE 가 붙이는 꼬리를 뗀다. 견주기용이라 소문자.

    NX 는 FEM 을 만들 때 원본 이름에 꼬리를 붙인다:
      Bracket_A.prt -> Bracket_A_fem1.fem -> Bracket_A_fem1_i.prt
    """
    return fem_display_name(text, suffixes).lower()


def newer_version_of(key, design_keys, taken=()):
    """
    같은 부품의 더 새 버전이 설계에 있으면 그 키. 없으면 None.

    FEM 은 "STS_Cover1 [1.0]" 로 만들었는데 설계는 [1.1] 로 바뀐 경우다.
    FEM 은 그 부품의 것이므로 새 버전에 붙인다. 다른 FEM 이 이미 가진
    버전(taken)으로는 옮기지 않는다 - 두 버전 모두 FEM 이 있는 것이다.
    """
    base, version = split_version(fem_display_name(key, []))
    if version is None:
        return None
    best = None
    for other in design_keys:
        if other == key or other in taken:
            continue
        other_base, other_version = split_version(fem_display_name(other, []))
        if other_version is None or normalised(other_base) != normalised(base):
            continue
        if other_version <= version:
            continue
        if best is None or other_version > best[0]:
            best = (other_version, other)
    return best[1] if best else None


def prefix_matches(stem, plain, top_key):
    """
    이름 앞부분이 같은 설계 부품들.

    FEM 쪽 이름에서 꼬리를 떼면 설계 이름과 **얼추** 같을 때가 있다 -
    설계 이름 뒤에 버전이나 설명이 더 붙은 경우다 ("OOOO" 와 "OOOO [1.1]").
    한쪽 이름이 다른 쪽 이름 + 구분자(공백 _ - [ ( .) 로 시작하면 같은 부품으로
    본다. 짧은 이름은 아무것에나 걸리므로 4 글자 이상만 본다.
    """
    found = set()
    if len(stem) < 4:
        return found
    for name, keys in plain.items():
        if len(name) < 4 or name == stem:
            continue
        longer, shorter = (name, stem) if len(name) > len(stem) else (stem, name)
        if longer.startswith(shorter) and not longer[len(shorter)].isalnum():
            found |= keys
    found.discard(top_key)
    return found


def design_keys_of(assembly_part):
    """
    설계 어셈블리의 모든 부품(하위 어셈블리 포함)의 파일 키와,
    각 리프 부품이 거쳐 온 조상들의 키.

    FEM 이 하위 어셈블리 통째로 만들어진 경우, 그 아래 부품은 전부
    FEM 소속이다. 그래서 리프마다 조상 키를 들고 있어야 한다.
    """
    assembly = get_attr(assembly_part, "ComponentAssembly")
    root = get_attr(assembly, "RootComponent") if assembly is not None else None
    keys, ancestry = set(), {}
    if root is None:
        return keys, ancestry

    stack = [(root, [])]
    seen = set()
    while stack:
        component, lineage = stack.pop()
        tag = get_attr(component, "Tag")
        if tag in seen:
            continue
        seen.add(tag)

        if component is not root and is_suppressed(component):
            continue
        key = None
        if component is not root:
            key = part_key(get_attr(component, "Prototype"))
            if key:
                keys.add(key)
        # (파일 키, 인스턴스 Tag). FEM 이 하위 어셈블리 통째면 그 하위
        # 어셈블리 **인스턴스**가 FEM 하나다.
        chain = lineage + ([(key, tag)] if key else [])

        ok, children = call(component.GetChildren)
        children = list(children) if ok and children else []
        if children:
            stack.extend((child, chain) for child in children)
        # 자기 바디를 가진 하위 어셈블리도 조인트의 끝이 될 수 있어 조상을 적는다
        if component is not root:
            ancestry[tag] = chain
    return keys, ancestry


def trace_to_design(occurrence, design_keys, top_key, max_depth=5):
    """
    FE 모델 하나에서 고리를 따라 설계 부품까지 올라간다.

    (설계 부품 키, 거쳐 온 고리, 만난 파일들) 을 돌려준다. 못 찾으면 키가 None.

    **만난 파일들**이 중요하다. 고리 끝에 설계 부품이 아니라 이상화 파트
    (Bracket_A_fem1_i.prt) 나 해석용 사본이 있으면 키로는 안 맞지만, 그 이름에서
    원본을 알아낼 수 있다. 그리고 못 맞췄을 때 **무엇을 만났는지** 보여 주면
    왜 안 맞는지 바로 보인다. [(고리, 파일 이름)] 순서대로다.

    **가장 가까운** 것을 고른다. 멀리 가면 어셈블리 FEM 을 지나 top
    assembly 에 닿는데, 그건 이 FE 모델의 부품이 아니다.

    FE 모델 occurrence 자신의 OwningPart 는 따라가지 않는다. 그것은 부품 FEM
    이 아니라 **어셈블리 FEM(.afm)** 이고, 거기서 고리를 더 타면 다른 부품의
    FEM 에 닿아 엉뚱한 부품에 붙는다.
    """
    queue = [(occurrence, [])]
    seen = set()
    reached = []

    def note(trail, name):
        if name and all(name != known for _, known in reached):
            reached.append((" -> ".join(trail), name))

    while queue:
        current, trail = queue.pop(0)
        tag = get_attr(current, "Tag")
        marker = tag if tag is not None else id(current)
        if marker in seen or len(trail) > max_depth:
            continue
        seen.add(marker)

        if trail:
            key = part_key(current)
            path = get_attr(current, "FullPath")
            if path:
                note(trail, os.path.basename("%s" % path))
            if key and key in design_keys and key != top_key:
                return key, " -> ".join(trail), reached

        for name in FEM_PATH_LINKS:
            value = get_attr(current, name)
            if value and not callable(value):
                note(trail + [name], os.path.basename("%s" % value))
                key = path_key("%s" % value)
                if key in design_keys and key != top_key:
                    return key, " -> ".join(trail + [name]), reached

        for name in FEM_LINKS:
            if not trail and name == "OwningPart":
                continue            # occurrence 의 주인은 어셈블리 FEM 이다
            related = get_attr(current, name)
            if related is None or callable(related) or \
                    isinstance(related, (str, bytes)):
                continue
            queue.append((related, trail + [name]))
    return None, "", reached


def fem_labels(occurrence):
    """FE 모델을 사람이 알아볼 이름. 고리가 없을 때 이름으로 맞추는 데도 쓴다."""
    labels = []
    model = get_attr(occurrence, "FEModel")
    for holder in (occurrence, model):
        if holder is None:
            continue
        for name in ("Name", "JournalIdentifier"):
            value = get_attr(holder, name)
            if value and not callable(value):
                labels.append("%s" % value)
    # 부품 FEM 의 파일 이름. occurrence 자신의 주인(어셈블리 FEM)은 쓰지 않는다.
    owner = get_attr(model, "OwningPart") if model is not None else None
    path = get_attr(owner, "FullPath") if owner is not None else None
    if path:
        labels.append(os.path.basename("%s" % path))
    return labels


def map_fem_to_design(session, part, assembly_part, config, log):
    """
    열모델의 FE 모델마다 원본 설계 부품을 찾아 대응표를 만든다.

    {"status", "keys", "ancestry", "linked", "named", "missing", ...} 를 돌려준다.
    status 가 "적용" 일 때만 FEM 없는 부품을 건너뛰게 한다.

    대응표가 반쯤만 맞으면 적용하지 않는다. 못 맞춘 FEM 의 부품이
    'FEM 없음' 으로 잘못 분류되면 그 부품의 진짜 조인트가 조용히 사라지고,
    그것이 가짜 조인트보다 찾기 어렵다.
    """
    result = {"status": "끔", "keys": set(), "ancestry": {}, "linked": [],
              "named": [], "prefixed": [], "versioned": [], "missing": [],
              "assembly_fems": [], "assembly_keys": {}, "redirected": [],
              "fem_of": {},
              "found": [], "trails": {}, "sim": None, "sample": None,
              "total": 0, "how": "", "suffixes": None}
    mode = config.get("fem_filter", "auto")
    if mode is False or ("%s" % mode).lower() in ("false", "off", "끔"):
        return result

    sim = find_simulation_part(session, part)
    result["sim"] = sim
    if sim is None:
        result["status"] = ".sim 없음"
        return result

    occurrences, how, container = fe_occurrences(sim, session)
    result["total"], result["how"] = len(occurrences), how
    if not occurrences:
        result["status"] = "FE 모델 없음"
        return result
    result["sample"] = occurrences[0]

    design_keys, ancestry = design_keys_of(assembly_part)
    result["ancestry"] = ancestry
    top_key = part_key(assembly_part)
    suffixes = config.get("fem_name_suffixes") or DEFAULT_FEM_SUFFIXES
    result["suffixes"] = suffixes
    plain = {}
    for key in design_keys:
        plain.setdefault(plain_part_name(key, suffixes), set()).add(key)
    top_plain = plain_part_name(top_key, suffixes) if top_key else ""

    files = set()
    found = []              # [(FEM 이름, 설계 키, 어떻게)]
    holder_of = {}          # FEM 이름 -> 그것을 담고 있던 파일 (.sim / .afm)
    for occurrence in occurrences:
        key, trail, reached = trace_to_design(occurrence, design_keys, top_key)
        names = [name for _, name in reached]
        # 사람이 알아볼 이름은 FEM 파일 이름이 가장 낫다. 없으면 occurrence 이름.
        fem_files = [name for name in names
                     if name.lower().endswith((".fem", ".afm"))]
        labels = fem_labels(occurrence)
        label = (fem_files[0] if fem_files
                 else (labels[0] if labels else "?"))
        files.add(label.lower())
        holder_of.setdefault(label, container.get(id(occurrence), ""))

        # 어셈블리 FEM(.afm)은 부품 FEM 을 트리로 묶은 **그릇**이다. 조인트의
        # 끝이 될 일이 없다. 하위 어셈블리 통째로 고리가 이어져도 끝으로 쓰지
        # 않고, 그 안의 부품 FEM 을 따로 찾는다 (fe_occurrences 가 하위까지 모음).
        # 고리가 닿은 설계 하위 어셈블리는 기억해 둔다 - 그 안의 부품 FEM 을
        # 하나도 못 찾았을 때의 대비책이다 (assign_units).
        if label.lower().endswith(".afm"):
            result["assembly_fems"].append(label)
            if key:
                result["assembly_keys"][key] = label
            continue

        if key:
            found.append((label, key, "고리"))
            result["trails"][trail] = result["trails"].get(trail, 0) + 1
            continue

        # top assembly 에 닿는 것도 부품의 FEM 이 아니다. 못 찾은 것으로 세지 않는다.
        if any(plain_part_name(name, suffixes) == top_plain for name in names):
            result["assembly_fems"].append(label)
            continue

        # 고리 끝이 설계 부품 이름과 다르면 이름으로 맞춘다. 고리가 만난 파일
        # (이상화 파트, FEM 파일) 과 occurrence 이름에서 꼬리를 떼고 본다.
        # 여러 부품에 걸리면 고르지 않는다 - 잘못 맞추느니 못 맞췄다고 한다.
        stems = [plain_part_name(text, suffixes) for text in names + labels]
        matches = set()
        for stem in stems:
            matches |= plain.get(stem, set())
        matches.discard(top_key)
        if len(matches) == 1:
            found.append((label, matches.pop(), "이름"))
            continue

        # 버전 꼬리만 다른 이름 ("STS_Cover1 [1.0]" FEM, 설계는 [1.1]).
        # 구버전을 억제하면 고리 끝의 [1.0] 이 설계에 없어서 여기로 온다.
        # 가장 새 버전에 붙인다.
        if not matches:
            versions = {}
            for stem in stems:
                base = normalised(split_version(stem)[0])
                if len(base) < 4:
                    continue
                for name, keys in plain.items():
                    other_base, other_version = split_version(name)
                    if normalised(other_base) == base:
                        for other in keys:
                            versions[other] = other_version or ()
            versions.pop(top_key, None)
            if versions:
                newest = max(versions, key=lambda k: (versions[k], k))
                found.append((label, newest, "버전"))
                continue

        # 정확히 같은 이름이 없으면 앞부분으로 ("OOOO" 와 "OOOO_REV")
        close = set()
        if not matches:
            for stem in stems:
                close |= prefix_matches(stem, plain, top_key)
            if len(close) == 1:
                found.append((label, close.pop(), "앞부분"))
                continue

        # 못 맞췄다. 무엇을 만났는지 남긴다 - 이것이 다음 수정의 단서다.
        if len(matches) > 1:
            why = "여러 부품에 걸림 (%s)" % ", ".join(sorted(matches)[:3])
        elif len(close) > 1:
            why = ("앞부분이 같은 부품이 여럿 (%s) - 구버전이 남아 있으면 "
                   "억제하세요" % ", ".join(sorted(close)[:3]))
        elif not names:
            why = "고리에서 아무 파일도 못 만남"
        else:
            # 무엇을 찾았는데 없었는지를 말한다. 이름에 그 말이 **들어간**
            # 설계 부품이 있으면 후보로 보여 준다 - 앞부분만 맞추므로
            # "Top_Interface" 같은 이름은 못 맞춘다.
            # 찾은 이름은 FEM 파일 이름에서 온 것이다. occurrence 이름
            # ("FEModelOccurrence[16]") 은 부품 이름이 아니다.
            stem = plain_part_name(label, suffixes) if fem_files else ""
            if not stem:
                stem = next((plain_part_name(name, suffixes) for name in names),
                            "")
            hints = sorted(name for name in plain
                           if len(stem) >= 4 and stem in name)[:3]
            why = "설계에 '%s' 인 부품이 없음" % stem
            if hints:
                why += " - 이름에 들어간 것: %s" % ", ".join(hints)
            else:
                why += " - 설계에 대응하는 부품이 없는 열해석 전용 FEM 으로 보임"
            why += " (만난 파일: %s)" % ", ".join(names[-2:])
        result["missing"].append((label, why))

    # 고리 끝이 구버전이고 설계에 새 버전도 살아 있으면 새 버전으로 옮긴다.
    # FEM 은 그 부품의 것이고, 조인트는 지금 설계([1.1])의 형상으로 찾아야
    # 한다. 구버전은 FEM 없는 부품이 되어, 같은 자리에 겹치면 빠진다.
    if config.get("prefer_newer_version", True):
        taken = set(key for _, key, _ in found)
        for index, (label, key, how) in enumerate(found):
            newer = newer_version_of(key, design_keys, taken)
            if newer:
                found[index] = (label, newer, how)
                result["redirected"].append((label, key, newer))
                taken.add(newer)

    # 같은 FEM 을 여러 곳(.sim 과 .afm 안)에서 보면 한 번만 센다
    unique = []
    for row in found:
        if row not in unique:
            unique.append(row)
    found = unique
    missing = []
    for row in result["missing"]:
        if row[0] not in [label for label, _ in missing]:
            missing.append(row)
    result["missing"] = missing
    result["assembly_fems"] = sorted(set(result["assembly_fems"]))

    # 어느 .afm 안에서 부품 FEM 을 실제로 읽었는가. 읽은 .afm 의 하위
    # 어셈블리에서만 'FEM 없는 부품 = 열모델에 없음' 이라고 말할 수 있다.
    result["read_inside"] = set(holder_of[label].lower() for label, _, _ in found
                                if holder_of.get(label))

    lists = {"고리": "linked", "이름": "named", "버전": "versioned",
             "앞부분": "prefixed"}
    for label, key, how in found:
        result["keys"].add(key)
        result[lists[how]].append((label, key))
        result["fem_of"].setdefault(key, [])
        if label not in result["fem_of"][key]:
            result["fem_of"][key].append(label)
    result["found"] = found
    result["files"] = len(files)

    # 하위 어셈블리에 이어진 .afm 도 쓸 수 있는 대응이다 (그 안의 부품 FEM 을
    # 못 읽었을 때 대비책이 된다). top 에 닿는 .afm 만 셈에서 뺀다.
    usable = len(found) + len(result["assembly_keys"])
    considered = usable + len(result["missing"])
    ratio = usable / float(considered) if considered else 0.0
    minimum = float(config.get("fem_filter_min_ratio", 0.5))
    forced = mode is True or ("%s" % mode).lower() in ("true", "on", "켬")
    if usable and (forced or ratio >= minimum):
        result["status"] = "적용"
    else:
        result["status"] = "대응 부족"
    return result


def thermal_unit(item, fem_map):
    """
    이 부품이 속한 FEM. (설계 키, 인스턴스 Tag) 또는 (None, None).

    부품 자신에게 FEM 이 있으면 그것, 없으면 가장 가까운 조상 하위
    어셈블리의 것이다.
    """
    tag = get_attr(item["component"], "Tag")
    for key, owner in reversed(fem_map["ancestry"].get(tag) or []):
        if key in fem_map["keys"]:
            return key, owner
    return None, None


def in_thermal_model(item, fem_map):
    """이 부품(또는 그 조상 하위 어셈블리)에 FEM 이 있는가."""
    return thermal_unit(item, fem_map)[0] is not None


def assign_units(entries, fem_map):
    """
    부품마다 속한 FEM 을 정한다. item["unit_key"], ["unit_tag"], ["unit_via"].

      "fem" : 부품(또는 조상 하위 어셈블리)의 부품 FEM 이 있다
      "afm" : 부품 FEM 은 못 찾았지만 어셈블리 FEM(.afm) 이 그 하위 어셈블리를
              담고 있고, 그 .afm 파일 **안을 읽지 못했다.** 열모델에 있는지
              모르므로 끝에서 빼지 않고 부품마다 따로 끝으로 쓴다 (이름은 부품
              파일 이름). .afm 이름은 쓰지 않는다.
    그 .afm 안을 읽었는데 부품 FEM 이 없으면 정말 열모델에 없는 것이다
    (커넥터처럼 지운 것). 예전에는 '같은 하위 어셈블리의 다른 부품 FEM 을
    어디서든 하나 찾았으면' 읽은 것으로 쳐서, 진짜 부품들이 FEM 없음이 되었다.

    대비책으로 끝이 된 부품 수를 돌려준다.
    """
    containers = fem_map.get("assembly_keys") or {}
    read_inside = fem_map.get("read_inside") or set()
    fallback = 0
    for item in entries:
        key, tag = thermal_unit(item, fem_map)
        item["unit_key"], item["unit_tag"] = key, tag
        item["unit_via"] = "fem" if key else ""
    for item in entries:
        if item["unit_key"]:
            continue
        chain = fem_map["ancestry"].get(get_attr(item["component"], "Tag")) or []
        owner = next((k for k, _ in reversed(chain) if k in containers), None)
        if owner and containers[owner].lower() not in read_inside and chain:
            item["unit_key"], item["unit_tag"] = chain[-1]
            item["unit_via"] = "afm"
            item["container"] = containers[owner]
            if item["category"] == "structure":
                fallback += 1
    fem_map["fallback_units"] = fallback
    return fallback


def report_fem_map(log, fem_map, structures, skipped, limit=80):
    """[0] 절. 대응표가 어떻게 만들어졌고 무엇을 건너뛰는지."""
    log.section("[0] 열모델(FEM) 과 대조 - FEM 있는 부품만 조인트의 끝이 됩니다")
    status = fem_map["status"]
    if status == "끔":
        log.w("  꺼져 있습니다 (fem_filter: false).")
        return
    if status == ".sim 없음":
        log.w("  로드된 .sim 이 없어 대조하지 못했습니다.")
        log.w("  .sim 을 열고 실행하시면 FEM 없는 부품을 자동으로 건너뜁니다.")
        return
    log.w("  .sim     : %s" % os.path.basename(
        "%s" % (get_attr(fem_map["sim"], "FullPath") or "?")))
    if status == "FE 모델 없음":
        log.w("  FE 모델(FEModelOccurrence)을 하나도 못 찾았습니다.")
        return

    total = fem_map["total"]
    log.w("  FE 모델  : %d 개 (%s), FEM 파일 %d 종"
          % (total, fem_map["how"], fem_map.get("files", total)))
    log.w("  설계 부품과 연결: 고리로 %d, 파일 이름으로 %d, 이름 앞부분으로 %d,"
          " 못 찾음 %d"
          % (len(fem_map["linked"]), len(fem_map["named"]),
             len(fem_map.get("prefixed") or []), len(fem_map["missing"])))
    if fem_map.get("versioned"):
        log.w("                    버전 꼬리만 다른 이름으로 %d (가장 새 버전에 붙임)"
              % len(fem_map["versioned"]))
    if fem_map.get("assembly_fems"):
        log.w("  어셈블리 FEM %d 개는 부품 FEM 을 묶는 그릇이라 조인트의 끝이 아닙니다:"
              " %s" % (len(fem_map["assembly_fems"]),
                       ", ".join(fem_map["assembly_fems"][:4])[:90]))
    if fem_map.get("fallback_units"):
        log.w("  [주의] .afm 안의 부품 FEM 을 못 읽어, 그 하위 어셈블리 부품 %d 개를"
              % fem_map["fallback_units"])
        log.w("         부품 파일 이름으로 끝에 넣었습니다 (그 안의 커넥터도 섞일 수 있음)")
    for trail, count in sorted(fem_map["trails"].items(),
                               key=lambda item: -item[1])[:3]:
        log.w("    고리: %s  (%d 개)" % (trail, count))

    if fem_map["named"]:
        examples = ", ".join("%s -> %s" % (label, key)
                             for label, key in fem_map["named"][:2])
        log.w("    이름으로 맞춘 예: %s" % examples[:90])
    if fem_map.get("prefixed"):
        log.w("    이름 앞부분으로 맞춘 것 (확인해 주세요):")
        for label, key in fem_map["prefixed"][:8]:
            log.w("      %-34s -> %s" % (label[:34], key[:40]))

    if fem_map["missing"]:
        log.w("")
        log.w("  설계 부품을 못 찾은 FE 모델 %d 개 - 고리 끝에서 만난 것:"
              % len(fem_map["missing"]))
        for label, why in fem_map["missing"][:10]:
            log.w("    - %s" % label[:50])
            reason, _, met = why.partition(" (만난 파일: ")
            log.w("        %s" % reason[:110])
            if met:
                log.w("        만난 파일: %s" % met.rstrip(")")[:100])
        if len(fem_map["missing"]) > 10:
            log.w("    ... 외 %d 개" % (len(fem_map["missing"]) - 10))
        log.w("  '만난 파일' 이름이 설계 부품 이름과 어떻게 다른지 보시면")
        log.w("  config 의 fem_name_suffixes 에 떼어 낼 꼬리를 넣어 맞출 수 있습니다.")

    if status != "적용":
        log.w("")
        log.w("  [적용 안 함] 연결된 FE 모델이 너무 적습니다.")
        log.w("  반쯤만 맞는 대응표로 거르면, 못 맞춘 부품의 진짜 조인트가")
        log.w("  조용히 사라집니다. 그래서 거르지 않고 전부 판정합니다.")
        sample = fem_map.get("sample")
        if sample is not None:
            log.w("")
            log.w("  FE 모델에서 읽을 수 있는 것 (%s):" % type(sample).__name__)
            members = matching_members(sample, ("part", "fem", "model", "master",
                                                "cad", "ideal", "path", "proto",
                                                "own", "parent"))
            log.w("    %s" % (", ".join(members[:24]) or "(없음)"))
            log.w("  이 목록을 알려 주시면 고리를 맞춰 드리겠습니다.")
        return

    if fem_map.get("redirected"):
        log.w("")
        log.w("  구버전 설계 부품에 이어진 FEM 을 새 버전으로 옮김 %d 개:"
              % len(fem_map["redirected"]))
        for label, old, new in fem_map["redirected"][:10]:
            log.w("    %-30s %s -> %s" % (label[:30], old[:28], new[:28]))

    # .sim 에 있는 FEM 이 곧 조인트의 끝이 될 수 있는 것들이다. 이 목록이
    # 틀리면 뒤의 판정이 아무리 맞아도 조인트가 틀린다. 그래서 전부 보여 준다.
    shown = int(limit)
    found = fem_map.get("found") or []
    members = {}
    for item in structures:
        if item.get("unit_key"):
            members.setdefault(item["unit_key"], []).append(item)
    log.w("")
    log.w("  .sim 의 FEM %d 개 -> 설계 부품 (조인트에는 왼쪽 이름을 씁니다):"
          % len(found))
    # 같은 FEM 을 여러 인스턴스가 쓰면 한 줄로 모은다.
    rows = []
    for label, key, how in found:
        if (label, key, how) not in rows:
            rows.append((label, key, how))
    for label, key, how in sorted(rows, key=lambda row: row[0].lower())[:shown]:
        group = members.get(key) or []
        units = {}
        for item in group:
            units[item.get("unit_tag")] = units.get(item.get("unit_tag"), 0) + 1
        extra = []
        if not group:
            extra.append("[설계에 살아 있는 인스턴스 없음]")
        if len(units) > 1:
            extra.append("(인스턴스 %d 개)" % len(units))
        if units and max(units.values()) > 1:
            extra.append("(하위 어셈블리 - 부품 %d 개)" % max(units.values()))
        log.w("    %-32s <- %-30s %s %s"
              % (fem_display_name(label, fem_map.get("suffixes"))[:32],
                 key[:30], "" if how == "고리" else "[%s]" % how,
                 " ".join(extra)))
    if len(rows) > shown:
        log.w("    ... 외 %d 개 (fem_list_limit 로 늘릴 수 있음)"
              % (len(rows) - shown))
    shared = [(key, labels) for key, labels in fem_map["fem_of"].items()
              if len(labels) > 1]
    if shared:
        log.w("  [주의] 한 설계 부품에 FEM 이 둘 이상 이어졌습니다:")
        for key, labels in shared[:5]:
            log.w("    %s <- %s" % (key[:30], ", ".join(labels[:3])))

    log.w("")
    log.w("  구조 부품 %d 개 중 FEM 있음 %d, 없음 %d (건너뜀)"
          % (len(structures) + len(skipped), len(structures), len(skipped)))
    if skipped:
        kinds = {}
        for item in skipped:
            kinds[item["base_name"]] = kinds.get(item["base_name"], 0) + 1
        log.w("  건너뛰는 부품 (볼트가 지나가도 끝이 아니라 사이로 봅니다):")
        for name in sorted(kinds, key=lambda k: -kinds[k])[:12]:
            log.w("    - %-48s %d" % (name[:48], kinds[name]))
        if len(kinds) > 12:
            log.w("    ... 외 %d 종" % (len(kinds) - 12))
        log.w("  같은 부품을 여러 번 썼는데 FEM 에는 일부만 있으면 구분하지")
        log.w("  못합니다 (파일 단위로 봅니다). 그런 경우 알려 주세요.")


def name_by_fem(entries, fem_map):
    """
    조인트의 끝이 될 부품을 .sim 의 FEM 이름으로 부른다.

    설계 어셈블리의 표시 이름은 열해석하는 사람이 본 적이 없는 이름일 수
    있다 (품번, 인스턴스 이름). .sim 에서 보이는 것은 FEM 이름이고 커플링도
    그 FEM 의 요소에 건다. 그래서 조인트 목록 · CSV · 커플링 이름을 전부
    FEM 이름으로 쓰고, 설계 이름은 근거로만 남긴다 (design_name).

    FEM 하나가 하위 어셈블리 통째면 "FEM이름/부품이름" 으로 부른다.
    """
    if fem_map.get("status") != "적용":
        return
    suffixes = fem_map.get("suffixes")
    units = {}
    for item in entries:
        if item["category"] == "structure" and item.get("unit_key"):
            units.setdefault(item.get("unit_tag"), []).append(item)
    for members in units.values():
        if members[0].get("unit_via") == "afm":
            # .afm 이름은 조인트에 쓰지 않는다. 부품 파일 이름으로 부른다.
            for item in members:
                path = get_attr(get_attr(item["component"], "Prototype"),
                                "FullPath")
                # Teamcenter 경로(@DB/품번/리비전)의 끝은 리비전이라 이름이 아니다
                usable = path and not ("%s" % path).upper().startswith("@DB/")
                item["name"] = item["base_name"] = (
                    fem_display_name(path, []) if usable
                    else item["design_name"])
            continue
        labels = fem_map["fem_of"].get(members[0]["unit_key"]) or []
        if not labels:
            continue
        label = fem_display_name(labels[0], suffixes) or labels[0]
        for item in members:
            item["fem"] = label
            item["name"] = item["base_name"] = (
                label if len(members) == 1
                else "%s/%s" % (label, item["design_name"]))


# --------------------------------------------------------------------------
# 어셈블리 순회
# --------------------------------------------------------------------------
def is_suppressed(component):
    """
    억제(suppress)된 부품인가.

    억제된 부품도 형상은 그대로 읽힌다. 그래서 따로 보지 않으면 볼트가
    지나갈 때 조인트의 끝이 된다. 설계 변경으로 옛 버전을 억제하고 새 버전을
    같은 자리에 넣은 경우에는 이웃과 옛 버전 사이에 가짜 조인트가 더 생긴다.
    """
    value = get_attr(component, "IsSuppressed")
    if callable(value):
        ok, value = call(value)
        if not ok:
            return False
    return bool(value)


def reference_set_of(component):
    """부품에 걸린 참조 세트 이름. 'Empty' 면 어셈블리에서 아무것도 안 보인다."""
    value = get_attr(component, "ReferenceSet")
    if callable(value):
        ok, value = call(value)
        if not ok:
            return ""
    return ("%s" % value) if value else ""


def walk_components(part, log, skipped=None, owners=None):
    """
    어셈블리의 모든 부품(리프)을 훑는다.

    하위 어셈블리가 있으면 끝까지 내려가고, 더 이상 자식이 없는 것만 모은다.
    **자기 바디를 가진 하위 어셈블리**도 모은다 (owners 에도 넣는다). 구조
    부품을 브래킷 본체 + PEM 너트 · 인서트 · 볼트를 자식으로 둔 하위 어셈블리
    .prt 로 만드는 경우다. 자식만 모으면 본체를 영영 못 읽는다 - 실제로
    볼트 41 개가 구조 부품 구멍을 하나도 못 만났고, 정답지 이름이 볼트 ·
    와셔에만 걸렸다.

    **설계에 실제로 들어 있지 않은 것은 뺀다.**
      - 억제(suppress)된 부품. 하위 어셈블리가 억제됐으면 그 아래 전부.
      - 참조 세트가 Empty 인 부품. 어셈블리에서 형상이 보이지 않는다.
    뺀 것은 skipped 에 {"억제": [...], "빈 참조 세트": [...]} 로 모은다.
    """
    if skipped is None:
        skipped = {}
    assembly = get_attr(part, "ComponentAssembly")
    if assembly is None:
        return []
    root = get_attr(assembly, "RootComponent")
    if root is None:
        log.w("  [주의] RootComponent 가 없습니다. 어셈블리가 아닌 것 같습니다.")
        return []

    leaves = []
    stack = [root]
    seen = set()
    while stack:
        component = stack.pop()
        tag = get_attr(component, "Tag")
        if tag in seen:
            continue
        seen.add(tag)

        if component is not root and is_suppressed(component):
            skipped.setdefault("억제", []).append(component)
            continue            # 그 아래도 전부 설계에 없다

        ok, children = call(component.GetChildren)
        children = list(children) if ok and children else []
        if children:
            stack.extend(children)
            if component is not root and prototype_has_bodies(component) and \
                    reference_set_of(component).strip().lower() != "empty":
                leaves.append(component)
                if owners is not None:
                    owners.append(component)
        elif component is not root:
            if reference_set_of(component).strip().lower() == "empty":
                skipped.setdefault("빈 참조 세트", []).append(component)
                continue
            leaves.append(component)

    return leaves


def assembly_path(component, limit=4):
    """어셈블리 안의 자리. 'TOP > PANEL_ASSY' (부품 자신은 빼고, 위로 limit 단계)."""
    names, current = [], component
    while current is not None and len(names) < 12:
        parent = get_attr(current, "Parent")
        if parent is None or parent is current:
            break
        names.append(component_name(parent))
        current = parent
    names.reverse()
    return " > ".join(names[-limit:])


def component_name(component):
    """화면에 보이는 이름을 우선하고, 없으면 부품 이름을 쓴다."""
    for attribute in ("DisplayName", "Name"):
        value = get_attr(component, attribute)
        if value:
            return "%s" % value
    prototype = get_attr(component, "Prototype")
    if prototype is not None:
        for attribute in ("Leaf", "Name"):
            value = get_attr(prototype, attribute)
            if value:
                return "%s" % value
    return "(이름없음)"


# --------------------------------------------------------------------------
# 볼트 판별과 규격 읽기
# --------------------------------------------------------------------------
#: 미터계 "M3", "M2.5", "M10". "SM3_SENSOR" 나 "ITEM12M4" 는 잡지 않는다.
METRIC_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])M\s*(\d+(?:[.,]\d+)?)(?=\s*[xX*\-_]|\s|$)")

#: 인치계 번호 규격 "NO_4", "NO.6", "#8". UNC/UNF 바로 뒤에 붙는 것도 잡는다.
#: 예: CSHCS-ST-UNCNO_4-3-8_203  ->  #4
NUMBER_PATTERN = re.compile(
    r"(?:(?<![A-Za-z0-9])|(?<=UNC)|(?<=UNF))(?:NO[._]?|#)\s*(\d{1,2})(?![0-9])",
    re.I)

#: 인치계 분수 규격 "1_4-20", "1/4-28"
FRACTION_PATTERN = re.compile(r"(?<![A-Za-z0-9./])(\d)[/_](\d)\s*[-_]\s*\d+")


#: 나사산까지 적힌 확실한 볼트 표기. 규격만 있는 이름("BRACKET NO.4")과
#: 구별하려고 둔다.
#:   M3X8, M3x10, M4*12          (미터: 지름 x 길이)
#:   #4-40, NO_4-40, NO.6-32     (인치 번호: 지름 - 산수)
#:   1/4-20, 1_4-28              (인치 분수: 지름 - 산수)
#:   ...UNC / UNF...             (인치 나사산 이름)
THREAD_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])M\s*\d+(?:[.,]\d+)?\s*[xX*\u00d7]\s*\d"
    r"|(?:#|(?<![A-Za-z0-9])NO[._]?)\s*\d{1,2}\s*-\s*\d{2}"
    r"|(?<![A-Za-z0-9./])\d[/_]\d\s*-\s*\d{2}"
    r"|UN[CF]",
    re.I)


def looks_threaded(text):
    """이름에 나사산 표기(지름 x 길이, 지름-산수, UNC/UNF)가 있는가."""
    return bool(THREAD_PATTERN.search("%s" % text))


def size_from_text(text):
    """이름에서 규격을 읽는다. 미터계 -> 번호 -> 분수 순으로 시도."""
    text = "%s" % text
    match = METRIC_PATTERN.search(text)
    if match:
        return "M" + match.group(1).replace(",", ".")
    match = NUMBER_PATTERN.search(text)
    if match:
        return "#" + match.group(1)
    match = FRACTION_PATTERN.search(text)
    if match:
        return "%s/%s in" % (match.group(1), match.group(2))
    return None


def size_from_attributes(component, config):
    """부품 속성에서 규격을 찾는다."""
    wanted = [name.upper() for name in config.get("size_attributes", [])]
    for holder in (component, get_attr(component, "Prototype")):
        if holder is None:
            continue
        fn = get_attr(holder, "GetUserAttributes")
        if not callable(fn):
            continue
        ok, attributes = call(fn)
        if not ok or not attributes:
            continue
        for attribute in attributes:
            title = "%s" % (get_attr(attribute, "Title") or "")
            if title.upper() not in wanted:
                continue
            for field in ("StringValue", "Value"):
                value = get_attr(attribute, field)
                if value:
                    size = size_from_text(value)
                    if size:
                        return size, 'attribute "%s"' % title
    return None, None


#: 이름에 이 말이 있으면 심(shim) 으로 본다.
#: 한글 "심" 은 '중심' '원심' 같은 말에도 들어가서 기본에서는 뺀다.
DEFAULT_SHIM_KEYWORDS = ("SHIM",)


def identify_bolt(component, config):
    """
    부품을 네 갈래로 나눈다.

      "bolt"      - 볼트. 조인트를 찾는 근거가 된다.
      "hardware"  - 와셔 · 너트 · 인서트. 볼트도 아니고 구조 부품도 아니다.
      "shim"      - 심. 두 구조물 **사이에 끼는** 부품이다.
      "structure" - 그 밖의 구조 부품. 조인트의 양쪽이 될 수 있다.

    와셔를 구조 부품으로 두면 볼트 축이 와셔를 관통하므로
    "Bracket <-> WASHER" 같은 가짜 조인트가 생긴다. 그래서 따로 뺀다.

    심은 와셔와 다르다. 와셔는 볼트 머리 밑에 있어 열 경로가 아니지만,
    심은 두 구조물 사이에 끼어 **열이 그것을 통과한다.** 그래서 버리지 않고
    따로 두었다가, 조인트는 심을 건너뛰어 A-B 로 맺고 심의 두께는
    열저항으로 더한다.

    (분류, 규격, 근거) 를 돌려준다.
    """
    name = component_name(component).upper()

    for keyword in config.get("shim_keywords", DEFAULT_SHIM_KEYWORDS):
        if keyword.upper() in name:
            return "shim", None, "심 키워드 (%s)" % keyword

    for keyword in config.get("exclude_keywords", []):
        if keyword.upper() in name:
            return "hardware", None, "제외 키워드 (%s)" % keyword

    lookup = config.get("part_number_to_size") or {}
    for part_number, size in lookup.items():
        if part_number.upper() in name:
            return "bolt", "%s" % size, "품번표"

    # 볼트라는 근거가 있어야 볼트다. 이름에 규격처럼 보이는 글자가 있다는
    # 것만으로는 안 된다 - "BRACKET NO.4", "PANEL #2", "Rib_M3_Mount" 는
    # 전부 규격을 읽을 수 있지만 볼트가 아니다. 그런 부품을 볼트로 보면
    # 진짜 조인트가 사라지고 (조인트의 끝이 될 수 없으니) 가짜 조인트가
    # 생긴다 (그 부품의 '축' 이 이웃 부품을 꿰니까).
    #
    # 근거는 둘 중 하나다: 볼트 키워드가 있거나, 나사산까지 적혀 있거나.
    size = size_from_text(name)
    keyword = any(keyword.upper() in name
                  for keyword in config.get("bolt_name_keywords", []))

    if keyword:
        if size:
            return "bolt", size, "이름"
        size, reason = size_from_attributes(component, config)
        if size:
            return "bolt", size, reason
        return "bolt", None, "이름(규격 못 읽음)"

    if size and looks_threaded(name):
        return "bolt", size, "이름(나사산 표기)"

    attribute_size, reason = size_from_attributes(component, config)
    if attribute_size and looks_threaded(attribute_size):
        return "bolt", attribute_size, reason

    if size:
        return "structure", None, "이름에 규격(%s)만 있어 볼트로 안 봄" % size
    return "structure", None, None


# --------------------------------------------------------------------------
# 위치 · 축 · 경계상자
# --------------------------------------------------------------------------
AXIS_FIELDS = {"X": ("Xx", "Xy", "Xz"),
               "Y": ("Yx", "Yy", "Yz"),
               "Z": ("Zx", "Zy", "Zz")}


def axis_vector(matrix, name):
    """회전행렬에서 한 축의 단위벡터를 꺼낸다."""
    fields = AXIS_FIELDS.get(name)
    if fields is None:
        return None
    vector = tuple(get_attr(matrix, field) for field in fields)
    if None in vector:
        return None
    length = math.sqrt(sum(value * value for value in vector))
    if length < 1e-9:
        return None
    return tuple(value / length for value in vector)


def longest_local_axis(points, origin, matrix, ratio):
    """
    부품이 자기 좌표계에서 **가장 길게 뻗은 축**을 고른다.

    볼트는 가늘고 긴 원통이라 가장 긴 쪽이 곧 축이다. 부품 파일마다
    Z축을 축방향으로 두는 관례가 다를 수 있어서, 관례에 기대는 대신
    형상에서 직접 읽는다. 실제로 이것 때문에 볼트 절반이 엉뚱한 쪽을
    보고 있으면 면을 하나도 못 만난다.

    머리가 넓고 길이가 짧은 볼트는 1·2등이 비슷해서 판단이 위험하다.
    그래서 ratio 배 이상 확실히 길 때만 고르고, 아니면 None 을 돌려준다.
    """
    if not points or len(points) < 2:
        return None, None
    best = []
    for name in ("X", "Y", "Z"):
        vector = axis_vector(matrix, name)
        if vector is None:
            continue
        values = [sum((p[k] - origin[k]) * vector[k] for k in range(3))
                  for p in points]
        best.append((max(values) - min(values), name, vector))
    if len(best) < 2:
        return None, None
    best.sort(reverse=True)
    if best[1][0] > 1e-9 and best[0][0] < best[1][0] * ratio:
        return None, None            # 1등과 2등이 비슷하다 - 믿을 수 없다
    return best[0][1], best[0][2]


def component_axis(component, config, points=None):
    """
    볼트의 위치와 축 방향을 구한다. (위치, 방향, 근거) 를 돌려준다.

    GetPosition() 이 (원점, 회전행렬) 을 돌려준다. 축은 기본으로 형상에서
    **가장 긴 쪽**을 골라 정한다 (bolt_axis: "auto"). 부품 파일이 어느 축을
    축방향으로 쓰는지는 공급사마다 달라서, 관례를 믿으면 그 관례를 안 따르는
    볼트가 통째로 사라지기 때문이다.

    bolt_axis 에 X·Y·Z 를 직접 주면 그 축을 그대로 쓴다.
    """
    fn = get_attr(component, "GetPosition")
    if not callable(fn):
        return None, None, ""
    ok, result = call(fn)
    if not ok or not result:
        return None, None, ""
    try:
        origin, matrix = result
    except (TypeError, ValueError):
        return None, None, ""

    point = (get_attr(origin, "X"), get_attr(origin, "Y"), get_attr(origin, "Z"))
    if None in point:
        return None, None, ""

    wanted = ("%s" % config.get("bolt_axis", "auto")).upper()
    fallback = ("%s" % config.get("bolt_axis_fallback", "Z")).upper()

    if wanted == "AUTO":
        ratio = float(config.get("bolt_axis_ratio", 1.2))
        name, vector = longest_local_axis(points, point, matrix, ratio)
        if vector is not None:
            return point, vector, "자동:%s" % name
        vector = axis_vector(matrix, fallback)
        return point, vector, "기본:%s" % fallback

    vector = axis_vector(matrix, wanted if wanted in AXIS_FIELDS else fallback)
    return point, vector, "설정:%s" % wanted


def frame_of(component):
    """부품 좌표계의 세 축 {"X": 벡터, ...}. 축 후보로 쓴다."""
    fn = get_attr(component, "GetPosition")
    if not callable(fn):
        return {}
    ok, result = call(fn)
    try:
        _, matrix = result if ok and result else (None, None)
    except (TypeError, ValueError):
        return {}
    if matrix is None:
        return {}
    frame = {}
    for name in ("X", "Y", "Z"):
        vector = axis_vector(matrix, name)
        if vector is not None:
            frame[name] = vector
    return frame


def unique_points(points, digits=4):
    seen, result = set(), []
    for point in points:
        key = tuple(round(value, digits) for value in point)
        if key not in seen:
            seen.add(key)
            result.append(point)
    return result


def seam_vectors(face_point_lists, minimum=0.3):
    """
    꼭짓점이 딱 두 개인 면의 두 꼭짓점을 잇는 벡터들.

    원통 면은 위아래 원 모서리에 꼭짓점이 하나씩이고, 둘은 보통 같은 각도
    (이음매)에 있다. 그래서 두 꼭짓점을 이은 방향이 곧 **원통의 축 방향**이다.
    볼트의 몸통, 와셔의 안쪽, 부품의 구멍이 모두 그렇다. 좌표계(회전행렬)를
    믿지 않고 형상에서 바로 축을 얻는 방법이다.
    """
    vectors = []
    for points in face_point_lists:
        points = unique_points(points)
        if len(points) != 2:
            continue
        vector = tuple(points[1][k] - points[0][k] for k in range(3))
        length = math.sqrt(sum(value * value for value in vector))
        if length >= minimum:
            vectors.append(tuple(value / length for value in vector))
    return vectors


def geometric_axis(item, config):
    """
    볼트 축을 **top 어셈블리 좌표의 형상**에서만 구한다. (근거, 방향) 또는 (None, None).

    최하위 볼트 .prt 의 좌표축은 볼트가 실제로 꽂힌 방향과 상관이 없다.
    볼트는 여러 방향에서 조립되는데, 부품 파일의 축을 따르면 모든 볼트의
    축이 같아지는 모순이 생긴다. GetPosition 의 회전행렬이 top 기준인지도
    확인되지 않았다. 반면 occurrence 의 꼭짓점은 top 어셈블리 좌표다.

    후보:
      - 몸통 : 꼭짓점이 둘인 원통 면의 이음매 (위아래 원의 꼭짓점을 이은 방향)
      - 면 법선 : 평면(머리 윗면, 육각 구멍 벽 등)의 법선
    이 중 **볼트가 가장 가늘어 보이는 방향**을 축으로 쓴다. 볼트는 축 방향으로
    보면 머리 지름만큼, 옆에서 보면 길이만큼 넓다.
    """
    points = item.get("points") or []
    if len(points) < 2:
        return None, None
    tolerance = float(config.get("planar_tolerance", 0.01))
    candidates = [("몸통", vector)
                  for vector in seam_vectors(item.get("face_points") or [])]
    for face in item.get("face_points") or []:
        face = unique_points(face)
        if len(face) >= 3:
            plane = fit_plane(face, tolerance)
            if plane is not None:
                candidates.append(("면 법선", plane[1]))
    unique = []
    for source, vector in candidates:
        if all(abs(sum(vector[k] * other[k] for k in range(3))) < 0.9986
               for _, other in unique):
            unique.append((source, vector))
    if not unique:
        return None, None
    # 폭이 거의 같으면(0.05mm) 몸통 이음매를 먼저 믿는다
    best = min(unique, key=lambda row: (round(cross_width(points, row[1]) / 0.05),
                                        0 if row[0] == "몸통" else 1))
    return best


def axis_from_circles(item):
    """
    볼트 자신의 원(머리 · 몸통 · 끝)의 **중심**을 이은 선. (점, 방향) 또는 (None, None).

    볼트는 회전체라 모든 원의 중심이 축 위에 있다. 중심을 읽을 수 있으면
    (UF_EVAL) 이것이 가장 정확하다. 1mm 이상 떨어진 중심이 둘 이상 있고,
    나머지 중심도 그 선에서 0.3mm 안이어야 쓴다.
    """
    centers = unique_points([middle for rings in item.get("face_circles") or []
                             for _, _, middle in rings if middle is not None], 3)
    if len(centers) < 2:
        return None, None
    best = None
    for index, first in enumerate(centers):
        for second in centers[index + 1:]:
            gap = math.sqrt(sum((second[k] - first[k]) ** 2 for k in range(3)))
            if best is None or gap > best[0]:
                best = (gap, first, second)
    gap, first, second = best
    if gap < 1.0:
        return None, None
    direction = tuple((second[k] - first[k]) / gap for k in range(3))
    if any(distance_to_axis(first, direction, center)[0] > 0.3
           for center in centers):
        return None, None
    return first, direction


def axis_from_flats(item):
    """
    육각 구멍(소켓) · 육각 머리의 평면 벽으로 축을 구한다. (점, 방향, 벽 수).

    육각 벽 여섯 개의 법선은 모두 볼트 축에 수직이다. 그래서 두 벽의
    법선을 외적하면 축 방향이 **정확히** 나오고, 벽 꼭짓점들의 한가운데가
    곧 축이 지나는 점이다. 원 모서리에 꼭짓점이 한 점뿐이라 형상의 폭으로
    어림한 축은 20 도 가까이 기울었다 (실제 모델). 이것은 기울지 않는다.
    벽이 셋 이상 같은 축을 둘러쌀 때만 쓴다.
    """
    walls = [(record["normal"], record["points"])
             for record in item.get("bolt_faces") or []]
    best = None
    for index, (first, _) in enumerate(walls):
        for second, _ in walls[index + 1:]:
            axis = (first[1] * second[2] - first[2] * second[1],
                    first[2] * second[0] - first[0] * second[2],
                    first[0] * second[1] - first[1] * second[0])
            length = math.sqrt(sum(value * value for value in axis))
            if length < 0.3:
                continue                # 거의 평행한 두 면
            axis = tuple(value / length for value in axis)
            around = [points for normal, points in walls
                      if abs(sum(normal[k] * axis[k] for k in range(3))) < 0.02]
            if len(around) >= 3 and (best is None or len(around) > best[0]):
                best = (len(around), axis, around)
    if best is None:
        return None, None, 0
    count, axis, around = best
    corners = unique_points([point for points in around for point in points])
    middle = tuple(sum(point[k] for point in corners) / len(corners)
                   for k in range(3))
    return middle, axis, count


def frame_axis_for(item, vector):
    """
    부품 좌표계의 X·Y·Z 중 볼트 축인 것. (이름, 방향) 또는 (None, None).

    GetPosition 의 회전행렬은 부품 축을 top 어셈블리 좌표로 옮긴 것이다
    (실제 모델에서 볼트 54 개가 형상 축과 맞았다). 부품 파일 자체의 축이
    아니라 **옮긴 뒤의** 축이고, 형상에서 어림한 축보다 정확하다 - 꼭짓점이
    원 모서리에 하나씩뿐이라 형상으로 구한 방향은 몇 도 기울 수 있다.
    그래서 형상 축과 10 도 안에서 맞는 좌표계 축이 있으면 그것을 쓴다.
    형상 축이 없으면 가장 가늘어 보이는 좌표계 축을 쓴다.
    """
    frame = item.get("frame") or {}
    if not frame:
        return None, None
    if vector is not None:
        for name, axis in sorted(frame.items()):
            if abs(sum(vector[k] * axis[k] for k in range(3))) >= 0.985:
                return name, axis
        return None, None
    points = item.get("points") or []
    if len(points) < 2:
        return None, None
    name = min(frame, key=lambda key: cross_width(points, frame[key]))
    return name, frame[name]


def axis_families(bolts, limit=4):
    """
    볼트 축 방향을 부호 없이 5도 안에서 묶는다. [(대표 방향, 개수)].
    볼트가 여러 방향에서 조립되었으면 여러 무리가 나와야 정상이다.
    """
    families = []
    for bolt in bolts:
        direction = bolt.get("direction")
        if not direction:
            continue
        for family in families:
            if abs(sum(direction[k] * family[0][k] for k in range(3))) > 0.9962:
                family[1] += 1
                break
        else:
            families.append([direction, 1])
    families.sort(key=lambda family: -family[1])
    return [(tuple(family[0]), family[1]) for family in families[:limit]], \
        len(families)


def direction_text(direction):
    """(0.0, 0.0, -1.0) -> 'Z', (0.7, 0.7, 0) -> '(0.71,0.71,0.00)'. 부호는 무시."""
    for name, axis in (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1))):
        if abs(sum(direction[k] * axis[k] for k in range(3))) > 0.9962:
            return name
    sign = -1.0 if max(direction, key=abs) < 0 else 1.0
    return "(%s)" % ",".join("%.2f" % (sign * value) for value in direction)


def frame_disagrees(bolt):
    """부품 좌표계의 어느 축도 형상 축과 5도 안에서 맞지 않는가."""
    frame = bolt.get("frame") or {}
    direction = bolt.get("direction")
    if not frame or not direction:
        return None
    return all(abs(sum(direction[k] * vector[k] for k in range(3))) < 0.9962
               for vector in frame.values())


def narrowest_width(points, directions):
    """여러 축 후보 중 가장 좁은 폭. 볼트는 어느 한 방향으로는 가늘다."""
    widths = [cross_width(points, direction) for direction in directions
              if direction]
    return min(widths) if widths else None


def place_on_axis(item, config):
    """
    볼트의 위치를 정한다. 자리표(GetPosition)가 형상과 볼트 굵기 이상
    어긋나면 형상 한가운데를 쓴다. 축을 바꾼 뒤에도 다시 부른다.
    """
    if not item.get("points") or not item.get("direction"):
        return
    center = geometric_center(item["points"], item["direction"])
    anchor = item.get("position_point")
    if anchor is None:
        item["point"], item["position_from"] = center, "형상"
        return
    offset, _ = distance_to_axis(center, item["direction"], anchor)
    item["position_offset"] = offset
    diameter = size_diameter(item.get("size")) or float(
        config.get("default_bolt_diameter", 4.0))
    limit = max(3.0, diameter * float(
        config.get("position_check_multiplier", 1.5)))
    if offset > limit:
        item["point"], item["position_from"] = center, "형상"
    else:
        item["point"], item["position_from"] = anchor, "자리표"


def axis_score(bolt, point, direction, parts, radius, config):
    """
    이 축을 따라 **같은 중심의 원통 구멍**을 가진 부품이 몇 개인가.
    (부품 수, 구멍 벽 수). 맞는 축이면 볼트가 지나는 부품들의 구멍이
    전부 이 축과 같은 중심이다. 틀린 축이면 우연히 한두 면만 걸린다.
    """
    margin = float(config.get("axis_margin", 2.0))
    min_height = float(config.get("hole_min_height", 0.1))
    reach = segment_from_box(bolt.get("box"), point, direction, 0.0)
    if reach:
        window = (reach[0] - margin, reach[1] + margin)
    else:
        diameter = size_diameter(bolt.get("size")) or float(
            config.get("default_bolt_diameter", 4.0))
        guess = diameter * float(config.get("bolt_span_multiplier", 10.0))
        window = (-guess - margin, guess + margin)
    # 엄격한 구멍 판정(꼭짓점이 전부 반경 안, 축 방향 높이)으로 세고,
    # 와셔 · 너트 · 심은 세지 않는다. 볼트 머리 밑 와셔는 축이 기울어도
    # 잡히므로 축이 맞는지 가려 주지 못한다.
    names, walls = set(), 0
    for other in parts:
        if other.get("category") in ("hardware", "shim"):
            continue
        found = hole_walls(other, point, direction, radius, window, min_height,
                           mode="strict")
        if found:
            names.add(other["name"])
            walls += len(found)
    return len(names), walls


def center_on_holes(bolts, parts, config):
    """
    볼트의 위치를 **구멍들의 중심**으로 맞춘다. 옮긴 볼트 수를 돌려준다.

    원 모서리의 반지름을 알면, 볼트 축이 구멍의 중심을 지날 때 구멍 원의
    꼭짓점이 축에서 정확히 반지름만큼 떨어진다. 자리표(GetPosition)가 볼트
    축에서 1mm 만 비켜 있어도 이 검사가 전부 실패하므로, 볼트 둘레의 원들이
    가장 많이 중심을 맞추는 자리를 축에 수직인 평면에서 찾아 옮긴다
    (±2.5mm, 0.2mm 간격). 볼트 자신의 원(머리 · 몸통)도 함께 센다.
    원 반지름을 못 읽는 NX 에서는 아무것도 하지 않는다.
    """
    span = float(config.get("hole_center_search", 2.5))
    step = float(config.get("hole_center_step", 0.2))
    tolerance = float(config.get("hole_center_tolerance", 0.12))
    moved = 0
    for bolt in bolts:
        point, direction = bolt.get("point"), bolt.get("direction")
        if point is None or direction is None:
            continue
        radius = hole_radius(bolt, config) + span
        rings = []
        for rings_of_face in bolt.get("face_circles") or []:
            rings.extend(rings_of_face)
        for other in parts:
            box = other.get("box")
            if box is None or distance_to_box(point, box) > radius + 30.0:
                continue
            for center, reach, points, planar, circles, _ in face_index(other):
                for target, ring, middle in circles:
                    if distance_to_axis(point, direction, target)[0] <= radius:
                        rings.append((target, ring, middle))
        if len(rings) < 2:
            continue

        # 원의 중심을 알면 바로 그리로 옮긴다. 가장 많은 원이 모이는 중심
        # (서로 0.2mm 안) 을 볼트 축이 지나게 한다.
        middles = [middle for _, _, middle in rings if middle is not None]
        if len(middles) >= 2:
            offsets = []
            for middle in middles:
                gap, along = distance_to_axis(point, direction, middle)
                if gap <= span:
                    offsets.append(tuple(middle[k] - along * direction[k]
                                         - point[k] for k in range(3)))
            best, best_count = None, 0
            for offset in offsets:
                count = sum(1 for other in offsets if math.sqrt(sum(
                    (other[k] - offset[k]) ** 2 for k in range(3))) <= 0.2)
                if count > best_count:
                    best, best_count = offset, count
            if best is not None and best_count >= 2:
                shift = math.sqrt(sum(value * value for value in best))
                if shift > 0.05:
                    bolt["hole_center_shift"] = shift
                    bolt["point"] = tuple(point[k] + best[k] for k in range(3))
                    bolt["position_from"] = "구멍 중심"
                    moved += 1
                continue

        # 원의 꼭짓점을 축에 수직인 평면 (u, v) 에 한 번만 옮겨 두고, 후보 자리
        # (x, y) 에서 꼭짓점까지의 평면 거리 = 후보 축에서 꼭짓점까지의 거리로 센다.
        u, v = perpendicular_basis(direction)
        flat = []
        for target, ring, _ in rings:
            offset = [target[k] - point[k] for k in range(3)]
            flat.append((sum(offset[k] * u[k] for k in range(3)),
                         sum(offset[k] * v[k] for k in range(3)), ring))

        def centred(x, y):
            count = 0
            for tx, ty, ring in flat:
                if abs(math.sqrt((tx - x) * (tx - x) + (ty - y) * (ty - y))
                       - ring) <= tolerance:
                    count += 1
            return count

        # 이음매가 모두 같은 각도에 있으면 중심이 하나로 정해지지 않는다
        # (꼭짓점에서 반지름만큼 떨어진 원 위 어디든 맞는다). 그때는 가장 조금
        # 옮기는 자리를 쓴다.
        best, best_count, best_move = point, centred(0.0, 0.0), 0.0
        start = best_count
        steps = int(span / step)
        for i in range(-steps, steps + 1):
            for j in range(-steps, steps + 1):
                move = math.sqrt(i * i + j * j) * step
                if move > span:
                    continue
                count = centred(i * step, j * step)
                if count > best_count or (count == best_count and count > start
                                          and move < best_move):
                    best = tuple(point[k] + i * step * u[k] + j * step * v[k]
                                 for k in range(3))
                    best_count, best_move = count, move
        if best_count >= 2 and best_count > start and best is not point:
            bolt["hole_center_shift"] = math.sqrt(
                sum((best[k] - point[k]) ** 2 for k in range(3)))
            bolt["point"] = best
            bolt["position_from"] = "구멍 중심"
            moved += 1
    return moved


def probe_axes(bolts, parts, config):
    """
    볼트마다 축 방향 후보를 여럿 시험해서 구멍이 가장 잘 줄 서는 것을 쓴다.

    축은 부품의 회전행렬에서 얻는데, 하위 어셈블리 안의 볼트는 그 행렬이
    절대좌표가 아닐 수 있다. 축이 틀리면 볼트 머리 쪽 부품(와셔, 첫 판)만
    만나고 **반대쪽 부품을 못 만난다** - 실제로 볼트 대부분이 '한 부품만'
    이었다. 그래서 형상에서 후보를 모은다:
      - 지금 축, 부품 좌표계의 X·Y·Z
      - 볼트 자신의 원통 면 이음매 (몸통)
      - 볼트 근처 부품 · 와셔의 원통 면 이음매 (구멍)
    그리고 **같은 중심의 원통 구멍을 가진 부품이 가장 많은** 축을 고른다.
    지금 축보다 확실히 많을 때만 바꾼다.

    {출처: 바꾼 볼트 수} 를 돌려준다.
    """
    changed = {}
    for bolt in bolts:
        point, current = bolt.get("point"), bolt.get("direction")
        if point is None or current is None:
            continue
        diameter = size_diameter(bolt.get("size")) or float(
            config.get("default_bolt_diameter", 4.0))
        radius = hole_radius(bolt, config)
        box = bolt.get("box")
        span = (math.sqrt(sum((box[k + 3] - box[k]) ** 2 for k in range(3)))
                if box else 10.0 * diameter)
        near_limit = max(3.0 * diameter, 10.0)
        nearby = [other for other in parts if other.get("box") is not None
                  and distance_to_box(point, other["box"]) <= span + radius]

        candidates = [("지금", current)]
        for name in ("X", "Y", "Z"):
            vector = (bolt.get("frame") or {}).get(name)
            if vector:
                candidates.append(("좌표계 %s" % name, vector))
        for vector in seam_vectors(bolt.get("face_points") or []):
            candidates.append(("볼트 몸통", vector))
        for other in nearby:
            close = [points for center, reach, points, planar, _, _
                     in face_index(other) if not planar
                     and math.sqrt(sum((center[k] - point[k]) ** 2
                                       for k in range(3))) <= near_limit]
            for vector in seam_vectors(close):
                candidates.append(("구멍 면", vector))

        # 같은 방향(부호 무관, 3도 안)은 하나로
        unique = []
        for source, vector in candidates:
            if all(abs(sum(vector[k] * other[k] for k in range(3))) < 0.9986
                   for _, other in unique):
                unique.append((source, vector))
        unique = unique[:int(config.get("axis_candidates", 24))]

        before = axis_score(bolt, point, current, nearby, radius, config)
        best, best_score = None, before
        # 볼트는 **축 방향으로만** 가늘다. 볼트가 더 넓어 보이는 방향으로는
        # 바꾸지 않는다 - 볼트 옆의 옆 구멍 · 핀이 축을 끌고 가는 것을 막는다.
        points = bolt.get("points") or []
        width_now = cross_width(points, current) if len(points) >= 2 else None
        guard = bool(config.get("axis_probe_width_guard", True))
        for source, vector in unique[1:]:
            if guard and width_now is not None and cross_width(points, vector) \
                    > max(1.1 * width_now, width_now + 0.5):
                continue
            score = axis_score(bolt, point, vector, nearby, radius, config)
            if score[0] > best_score[0]:
                best, best_score = (source, vector), score
        bolt["axis_probe"] = (before[0], best_score[0])
        if best is None:
            continue
        bolt["axis_before"] = (current, bolt.get("axis_from") or "")
        bolt["direction"] = best[1]
        bolt["axis_from"] = "구멍 정렬:%s" % best[0]
        place_on_axis(bolt, config)
        changed[best[0]] = changed.get(best[0], 0) + 1
    return changed


def uf_session():
    """UF 세션을 얻는다. 없으면 None."""
    uf = get_attr(NXOpen, "UF")
    if uf is None:
        return None
    holder = get_attr(uf, "UFSession")
    fn = get_attr(holder, "GetUFSession") if holder is not None else None
    if not callable(fn):
        return None
    ok, session = call(fn)
    return session if ok else None


#: API 탐색에 쓸 표본 바디 하나. 첫 번째로 얻은 것을 담아 둔다.
SAMPLE_BODY = []


def component_bodies(component, errors, type_names, own_only=False):
    """
    부품의 바디(어셈블리 좌표계에 놓인 occurrence)를 모은다.

    UF_MODL_ask_bounding_box 는 **바디** 태그를 받는다. 부품 태그를 넘기면
    전부 실패한다. 그래서 먼저 바디를 꺼내야 한다.
    """
    # 하위 어셈블리 본체는 **자기** 바디만. GetBodies 는 자식 것까지 줄 수 있다.
    fn = get_attr(component, "GetBodies") if not own_only else None
    if callable(fn):
        ok, bodies = call(fn)
        if ok and bodies:
            return list(bodies), "Component.GetBodies"
        errors.add("Component.GetBodies 실패", bodies)

    prototype = get_attr(component, "Prototype")
    if prototype is None:
        errors.add("Prototype 이 없음")
        return [], None

    # Prototype 이 실제로 무슨 형인지가 결정적이다. Part 가 아니면
    # (부분 로드된 어셈블리에서 흔하다) Bodies 를 가질 수 없다.
    type_names[type(prototype).__name__] = \
        type_names.get(type(prototype).__name__, 0) + 1

    collection = get_attr(prototype, "Bodies")
    if collection is None:
        errors.add("Prototype.Bodies 가 없음 (형: %s)" % type(prototype).__name__)
        return [], None

    try:
        prototype_bodies = list(collection)
    except Exception as exc:
        errors.add("Prototype.Bodies 순회 실패", exc)
        return [], None

    if not prototype_bodies:
        errors.add("Prototype.Bodies 가 비어 있음 (부분 로드 의심)")
        return [], None

    # 프로토타입 바디는 부품 자기 좌표계에 있다. 어셈블리 좌표로 놓인
    # occurrence 를 찾아야 위치가 맞는다.
    find = get_attr(component, "FindOccurrence")
    if callable(find):
        occurrences = []
        for body in prototype_bodies:
            ok, occurrence = call(find, body)
            if ok and occurrence is not None:
                occurrences.append(occurrence)
        if occurrences:
            if not SAMPLE_BODY:
                SAMPLE_BODY.append(occurrences[0])
            return occurrences, "Prototype.Bodies + FindOccurrence"
        errors.add("FindOccurrence 가 occurrence 를 못 돌려줌")

    if own_only:
        # 참조 세트에 없는 바디는 occurrence 가 없다 - 어셈블리에서 안 보이는 것
        return [], None
    if prototype_bodies and not SAMPLE_BODY:
        SAMPLE_BODY.append(prototype_bodies[0])
    return prototype_bodies, "Prototype.Bodies (occurrence 아님 - 위치가 틀릴 수 있음)"


def points_of_body(body, errors):
    """
    바디의 꼭짓점을 모은다. 모서리를 먼저 보고, 없으면 면의 모서리를 본다.

    쉘/시트 바디처럼 GetEdges 가 빈 목록을 주는 경우가 있어서 면 경로를 둔다.
    """
    points = []

    for source, getter in (("Edges", "GetEdges"), ("Faces", "GetFaces")):
        fn = get_attr(body, getter)
        if not callable(fn):
            continue
        ok, items = call(fn)
        if not ok:
            errors.add("Body.%s 실패" % getter, items)
            continue
        if not items:
            errors.add("Body.%s 가 빈 목록" % getter)
            continue

        edges = []
        if source == "Edges":
            edges = list(items)
        else:
            for face in items:
                face_edges = get_attr(face, "GetEdges")
                if callable(face_edges):
                    ok, found = call(face_edges)
                    if ok and found:
                        edges.extend(found)

        for edge in edges:
            vertices_fn = get_attr(edge, "GetVertices")
            if not callable(vertices_fn):
                continue
            ok, vertices = call(vertices_fn)
            if not ok or not vertices:
                continue
            for vertex in vertices:
                point = (get_attr(vertex, "X"), get_attr(vertex, "Y"),
                         get_attr(vertex, "Z"))
                if None not in point:
                    points.append(point)

        if points:
            return points, source

    return points, None


#: 부품마다 보관할 꼭짓점 표본의 최대 개수.
#: 경계상자만으로는 L자 브래킷의 빈 공간까지 부품으로 보게 되므로,
#: 축 주변에 실제로 재료가 있는지 보려면 점이 필요하다.
MAX_SAMPLE_POINTS = 400


def box_from_vertices(body, errors, sink=None):
    """
    바디의 꼭짓점에서 경계상자를 계산한다.

    UF 가 막혀 있어도 쓸 수 있는 순수 NXOpen 경로다. 곡면이 많은 바디에서는
    실제보다 작게 나올 수 있지만, 볼트가 관통하는지 보는 데는 충분하다.
    """
    points, source = points_of_body(body, errors)
    if len(points) < 2:
        errors.add("꼭짓점을 %d 개밖에 못 읽음" % len(points))
        return None, None

    if sink is not None:
        room = MAX_SAMPLE_POINTS - len(sink)
        if room > 0:
            step = max(1, len(points) // room)
            sink.extend(points[::step][:room])

    lows = [min(point[axis] for point in points) for axis in range(3)]
    highs = [max(point[axis] for point in points) for axis in range(3)]
    return tuple(lows) + tuple(highs), source


#: 경계상자 경로를 한 번만 확인해 둔다.
#: 없는 API 를 바디마다 다시 물어보면 시간도 걸리고 로그도 그것으로 가득 찬다.
_ROUTES = {}


def pick_routes(session, body, notes):
    """이 NX 에서 쓸 수 있는 경계상자 경로를 한 번만 골라 둔다."""
    if _ROUTES:
        return _ROUTES

    _ROUTES["uf"] = None
    modl = get_attr(session, "Modl") if session is not None else None
    if modl is not None:
        for name in ("AskBoundingBox", "AskBoundingBoxExact"):
            fn = get_attr(modl, name)
            if callable(fn):
                _ROUTES["uf"] = (name, fn)
                break

    fn = get_attr(body, "GetBoundingBox")
    _ROUTES["body"] = fn if callable(fn) else None

    unavailable = []
    if _ROUTES["uf"] is None:
        unavailable.append("UF Modl.AskBoundingBox*")
    if _ROUTES["body"] is None:
        unavailable.append("Body.GetBoundingBox")
    if unavailable:
        notes.add("이 NX 에 없는 경로 (한 번만 확인함): " + ", ".join(unavailable))

    return _ROUTES


def body_box(session, body, errors, notes, sink=None):
    """바디 하나의 경계상자. 쓸 수 있는 경로만 시도한다."""
    routes = pick_routes(session, body, notes)

    if routes["uf"] is not None:
        name, fn = routes["uf"]
        tag = get_attr(body, "Tag")
        if tag is None:
            errors.add("바디에 Tag 가 없음")
        else:
            ok, box = call(fn, tag)
            if ok and box is not None and len(box) >= 6:
                return tuple(float(value) for value in box[:6]), "UF_MODL_" + name
            errors.add("UF Modl.%s 실패" % name, box)

    if routes["body"] is not None:
        ok, box = call(get_attr(body, "GetBoundingBox"))
        if ok and box is not None and len(box) >= 6:
            return tuple(float(value) for value in box[:6]), "Body.GetBoundingBox"
        errors.add("Body.GetBoundingBox 실패", box)

    box, source = box_from_vertices(body, errors, sink)
    if box is not None:
        return box, "꼭짓점에서 계산 (%s)" % source

    return None


def merge_boxes(boxes):
    if not boxes:
        return None
    return (min(box[0] for box in boxes), min(box[1] for box in boxes),
            min(box[2] for box in boxes), max(box[3] for box in boxes),
            max(box[4] for box in boxes), max(box[5] for box in boxes))


def bounding_box(component, session, notes, errors, type_names, sink=None,
                 info=None):
    """
    부품의 절대좌표 경계상자. (xmin,ymin,zmin,xmax,ymax,zmax)

    릴리스마다 경로가 달라서 후보를 순서대로 시도하고, 통한 경로를 기록한다.
    실패한 이유는 errors 에 모아 두었다가 진단 절에 그대로 찍는다.
    """
    own_only = bool(info and info.get("own_only"))
    fn = get_attr(component, "GetBoundingBox")
    if callable(fn) and not own_only:
        ok, box = call(fn)
        if ok and box is not None and len(box) >= 6:
            notes.add("Component.GetBoundingBox")
            return tuple(float(value) for value in box[:6]), 0, []
        errors.add("Component.GetBoundingBox 실패", box)

    bodies, how = component_bodies(component, errors, type_names, own_only)
    if info is not None:
        info["route"] = how or ""
    if not bodies:
        return None, 0, []
    if how:
        notes.add("바디 얻기: " + how)

    boxes = []
    for body in bodies:
        result = body_box(session, body, errors, notes, sink)
        if result is not None:
            boxes.append(result[0])
            notes.add("경계상자: " + result[1])

    if not boxes:
        errors.add("바디는 %d 개 얻었지만 상자를 못 구함" % len(bodies))
    return merge_boxes(boxes), len(bodies), bodies


# --------------------------------------------------------------------------
# 면(face) 기하 - 판정의 기준
# --------------------------------------------------------------------------
#: 면 종류 값마다 [평면으로 맞은 수, 안 맞은 수]. 꼭짓점 3개 이상인 면만 센다.
FACE_TYPE_TALLY = {}
#: 평면을 뜻하는 면 종류 값들. learn_face_types 가 채운다.
PLANAR_TYPES = set()


def face_type_value(face):
    """
    Face.SolidFaceType 을 비교할 수 있는 값으로. 없으면 None.
    열거형 이름("Planar", "FaceType.Planar")이 읽히면 이름을, 아니면 정수를.
    """
    value = get_attr(face, "SolidFaceType")
    if value is None or callable(value):
        return None
    text = ("%s" % value).split(".")[-1].strip()
    if re.search(r"[A-Za-z]", text):
        return text
    try:
        return int(value)
    except (TypeError, ValueError):
        return text


def face_type_text(limit=3):
    """평면 종류를 못 배웠을 때: 흔한 면 종류 값마다 평면으로 맞은 수 / 전체."""
    rows = sorted(FACE_TYPE_TALLY.items(),
                  key=lambda item: -(item[1][0] + item[1][1]))[:limit]
    return "모름 [%s]" % ", ".join("%s: %d/%d" % (value, planar, planar + curved)
                                   for value, (planar, curved) in rows) \
        if rows else "모름 [면 종류 값 없음]"


def learn_face_types():
    """
    어느 면 종류 값이 '평면' 인지 형상으로 배운다.

    SolidFaceType 의 정수값이 무엇을 뜻하는지 문서로 확인하지 못했다. 그래서
    꼭짓점 3개 이상인 면을 실제로 평면에 맞춰 보고, 거의 전부(95%) 평면으로
    맞는 값을 평면으로 본다. 이름에 Planar 가 들어 있으면 그대로 믿는다.

    이것을 알면 **평면은 구멍 벽이 될 수 없다**는 것을 쓸 수 있다. 축이
    조금 기울면 와셔의 윗면 같은 둥근 평면이 구멍 벽처럼 보이기 때문이다.
    """
    PLANAR_TYPES.clear()
    numeric = []
    for value, (planar, curved) in FACE_TYPE_TALLY.items():
        if "planar" in ("%s" % value).lower():
            PLANAR_TYPES.add(value)
        elif planar >= 20 and planar >= 0.95 * (planar + curved):
            numeric.append((planar, value))
    # 이름이 없는 숫자 값은 **하나만** 평면으로 배운다. 반쪽 원통은 네 귀퉁이가
    # 한 평면 위라 원통 값도 평면처럼 보일 수 있다 - 평면으로 맞은 면이 가장
    # 많은 값이 평면이다.
    if numeric and not PLANAR_TYPES:
        PLANAR_TYPES.add(max(numeric)[1])
    return sorted("%s" % value for value in PLANAR_TYPES)


#: 원 모서리로 구멍을 판정할 때 허용하는 볼트 위치 오차 (mm). main 이 설정에서 채운다.
CIRCLE_SLACK = {"mm": 0.3}


#: 원 모서리를 어떻게 읽었는지 센다: UF 로 중심·반지름 / 길이로 반지름만 / 못 읽음.
CIRCLE_STATS = {"중심": 0, "반지름만": 0, "못 읽음": 0, "원 아님": 0}
#: UF 세션 (main 이 채운다). 원의 중심을 UF_EVAL_ask_arc 로 읽는 데 쓴다.
UF_HOLDER = {"session": None}


#: 원의 평면 법선. (중심, 반지름) -> 법선. 원의 실제 크기로 상자를 넓힐 때 쓴다.
ARC_PLANES = {}


def arc_plane_key(center, radius):
    return tuple(round(value, 3) for value in center) + (round(radius, 3),)


def remember_arc_plane(arc, center, radius):
    """UF 원 정보의 X · Y 축이 있으면 평면 법선을 기억한다."""
    axes = []
    for names in (("XAxis", "x_axis", "Xaxis", "X_axis"),
                  ("YAxis", "y_axis", "Yaxis", "Y_axis")):
        value = None
        for name in names:
            value = get_attr(arc, name)
            if value is not None:
                break
        try:
            axes.append(tuple(float(item) for item in list(value)[:3]))
        except (TypeError, ValueError):
            return
    first, second = axes
    normal = (first[1] * second[2] - first[2] * second[1],
              first[2] * second[0] - first[0] * second[2],
              first[0] * second[1] - first[1] * second[0])
    length = math.sqrt(sum(value * value for value in normal))
    if length > 1e-9:
        ARC_PLANES[arc_plane_key(center, radius)] = tuple(
            value / length for value in normal)


def arc_center(edge):
    """
    원 모서리의 (반지름, 중심) 을 UF_EVAL 로. 못 읽으면 (None, None).

    원의 **중심**을 알면 구멍이 볼트 축 위에 있는지를 곧바로 본다 -
    A 의 관통 구멍과 B 의 탭 구멍은 지름이 달라도 중심이 볼트 축에 줄 선다.
    """
    evaluator = get_attr(UF_HOLDER["session"], "Eval")
    tag = get_attr(edge, "Tag")
    if evaluator is None or tag is None:
        return None, None
    for name in ("Initialize2", "Initialize"):
        fn = get_attr(evaluator, name)
        if not callable(fn):
            continue
        ok, handle = call(fn, tag)
        if not ok or handle is None:
            continue
        try:
            ok, is_arc = call(evaluator.IsArc, handle)
            if isinstance(is_arc, (tuple, list)):
                is_arc = is_arc[0] if is_arc else False
            if not ok:
                return None, None
            if not is_arc:
                return "not_arc", None       # UF 가 원이 아니라고 답했다
            ok, arc = call(evaluator.AskArc, handle)
            if not ok or arc is None:
                return None, None
            center = None
            for field in ("Center", "center"):
                center = get_attr(arc, field)
                if center is not None:
                    break
            radius = get_attr(arc, "Radius")
            if radius is None:
                radius = get_attr(arc, "radius")
            try:
                center = tuple(float(value) for value in list(center)[:3])
                radius = float(radius)
            except (TypeError, ValueError):
                return None, None
            remember_arc_plane(arc, center, radius)
            return (radius, center) if radius > 0 and len(center) == 3 \
                else (None, None)
        finally:
            free = get_attr(evaluator, "Free")
            if callable(free):
                call(free, handle)
    return None, None


#: 원의 중심이 그 원의 꼭짓점과 같은 좌표계인지 검사한 결과.
#: 꼭짓점은 top 좌표(occurrence)다. 중심이 부품 파일 좌표로 나오면 중심은
#: 엉뚱한 곳에 찍혀 **모든 구멍이 축을 안 두르는 것으로** 보인다.
CENTER_CHECK = {"맞음": 0, "좌표 옮김": 0, "어긋남": 0}


def placement_of(component):
    """부품의 (원점, (X축, Y축, Z축)) - top 좌표. 못 읽으면 None."""
    fn = get_attr(component, "GetPosition")
    if not callable(fn):
        return None
    ok, result = call(fn)
    try:
        origin, matrix = result if ok and result else (None, None)
        origin = tuple(float(get_attr(origin, name)) for name in ("X", "Y", "Z"))
    except (TypeError, ValueError):
        return None
    axes = tuple(axis_vector(matrix, name) for name in ("X", "Y", "Z"))
    if None in axes:
        return None
    return origin, axes


def checked_circle(item, circle):
    """
    원 (꼭짓점, 반지름, 중심) 의 중심을 검사한다. 원의 꼭짓점은 원 위에 있으니
    중심에서 정확히 반지름만큼 떨어져야 한다.
      - 맞으면 그대로.
      - 안 맞으면 중심이 부품 좌표로 나온 것일 수 있다. 부품의 자리
        (GetPosition) 로 옮겨 보고 맞으면 옮긴 중심을 쓴다.
      - 그래도 안 맞으면 중심을 버리고 반지름만 쓴다.
    """
    vertex, ring, middle = circle
    if middle is None:
        return circle
    tolerance = max(0.05, 0.02 * ring)

    def fits(center):
        gap = math.sqrt(sum((vertex[k] - center[k]) ** 2 for k in range(3)))
        return abs(gap - ring) <= tolerance

    if fits(middle):
        CENTER_CHECK["맞음"] += 1
        return circle
    placement = item.get("_placement")
    if placement is None:
        placement = item["_placement"] = placement_of(item.get("component")) \
            or ()
    if placement:
        origin, axes = placement
        moved = tuple(origin[k] + sum(middle[j] * axes[j][k] for j in range(3))
                      for k in range(3))
        if fits(moved):
            CENTER_CHECK["좌표 옮김"] += 1
            return vertex, ring, moved
    CENTER_CHECK["어긋남"] += 1
    return vertex, ring, None


def circle_radius(edge, vertices):
    """
    닫힌 원 모서리의 반지름. 아니면 None.

    원 모서리는 꼭짓점이 하나뿐이고, 길이(둘레)가 2πr 이다. 면의 꼭짓점만으로는
    그 면이 축을 **두르는지** 알 수 없는데, 원의 반지름을 알면 꼭짓점이 축에서
    정확히 반지름만큼 떨어져 있는지로 확인할 수 있다.
    """
    if len(vertices) != 1:
        return None
    kind = get_attr(edge, "SolidEdgeType")
    text = ("%s" % kind).lower() if kind is not None else ""
    if re.search(r"[a-z]", text) and "circ" not in text:
        return None                     # 타원 · 스플라인 같은 닫힌 곡선
    fn = get_attr(edge, "GetLength")
    if not callable(fn):
        return None
    ok, length = call(fn)
    try:
        length = float(length) if ok else 0.0
    except (TypeError, ValueError):
        return None
    return length / (2.0 * math.pi) if length > 0 else None


def face_points(face, circles=None):
    """
    면의 꼭짓점을 모은다. 모서리에서 읽는다.
    circles 목록을 주면 닫힌 원 모서리의 (꼭짓점, 반지름) 도 모은다.
    """
    fn = get_attr(face, "GetEdges")
    if not callable(fn):
        return []
    ok, edges = call(fn)
    if not ok or not edges:
        return []

    points = []
    for edge in edges:
        vertices_fn = get_attr(edge, "GetVertices")
        if not callable(vertices_fn):
            continue
        ok, vertices = call(vertices_fn)
        if not ok or not vertices:
            continue
        found = []
        for vertex in vertices:
            point = (get_attr(vertex, "X"), get_attr(vertex, "Y"),
                     get_attr(vertex, "Z"))
            if None not in point:
                found.append(tuple(float(value) for value in point))
        points.extend(found)
        # 닫힌 모서리(원): 꼭짓점이 하나이거나, 같은 점이 둘(시작 = 끝)이다.
        # 실제 NX 는 같은 점을 두 번 주었다 - 하나만 보던 때는 원을 하나도
        # 못 알아봤다.
        if circles is not None and len(unique_points(found)) == 1:
            radius, center = arc_center(edge)
            if radius == "not_arc":
                # 닫혀 있지만 원이 아니다 (타원 · 스플라인). 둘레로 반지름을
                # 만들면 가짜 원이 되어 그 면을 통째로 버리게 된다.
                CIRCLE_STATS["원 아님"] = CIRCLE_STATS.get("원 아님", 0) + 1
                continue
            if radius is not None:
                CIRCLE_STATS["중심"] += 1
            else:
                radius = circle_radius(edge, [None])
                CIRCLE_STATS["반지름만" if radius is not None else "못 읽음"] += 1
            if radius is not None:
                circles.append((found[0], radius, center))
    return points


def fit_plane(points, tolerance):
    """
    점들이 한 평면 위에 있는지 보고, 그렇다면 (한 점, 법선) 을 돌려준다.

    SolidFaceType 의 정수값이 무엇을 뜻하는지 모르므로 종류에 기대지 않는다.
    대신 평면을 맞춰 보고 **모든 점이 그 평면 위에 있는지 직접 검증한다.**
    곡면이면 점들이 평면에서 벗어나므로 스스로 걸러진다.
    """
    if len(points) < 3:
        return None

    origin = points[0]
    normal = None
    for i in range(1, len(points)):
        first = tuple(points[i][k] - origin[k] for k in range(3))
        if sum(value * value for value in first) < 1e-12:
            continue
        for j in range(i + 1, len(points)):
            second = tuple(points[j][k] - origin[k] for k in range(3))
            candidate = (first[1] * second[2] - first[2] * second[1],
                         first[2] * second[0] - first[0] * second[2],
                         first[0] * second[1] - first[1] * second[0])
            length = sum(value * value for value in candidate) ** 0.5
            if length > 1e-9:
                normal = tuple(value / length for value in candidate)
                break
        if normal is not None:
            break
    if normal is None:
        return None

    for point in points:
        offset = tuple(point[k] - origin[k] for k in range(3))
        if abs(sum(offset[k] * normal[k] for k in range(3))) > tolerance:
            return None          # 평면이 아니다

    return origin, normal


def planar_faces_of(component, config, stats):
    """
    부품의 평면 면들을 (한 점, 법선, 꼭짓점, 경계상자) 로 모은다.

    이것이 판정의 기준 단위다. 경계상자는 후보를 좁히는 데만 쓴다.
    """
    tolerance = float(config.get("planar_tolerance", 0.01))
    limit = int(config.get("max_faces_per_part", 20000))

    records = []
    # 구멍 판정은 평면이 아니라 구멍의 **옆면**(원통 · 원뿔)을 본다.
    # 그래서 면 종류와 상관없이 꼭짓점을 전부 남겨 둔다.
    component["face_points"] = []
    component["face_types"] = []
    component["face_circles"] = []
    # 원 모서리로만 둘린 면 (둥근 섬 윗면 · 링). 꼭짓점이 모자라 평면을 못 맞추지만
    # 맞닿은 면 윤곽(contact_faces)에는 필요하다. 다른 판정에는 쓰지 않는다.
    component["round_faces"] = []
    # 평면이 아닐 수 있는 면 (원통 접촉 후보, cylinder_faces 가 원 · 원호로 확인한다)
    component["curved_faces"] = []
    for body in component.get("bodies") or []:
        fn = get_attr(body, "GetFaces")
        if not callable(fn):
            stats["면을 못 읽음"] = stats.get("면을 못 읽음", 0) + 1
            continue
        ok, faces = call(fn)
        if not ok or not faces:
            stats["면을 못 읽음"] = stats.get("면을 못 읽음", 0) + 1
            continue
        # 한도에 걸려 잘리면 **조이는 면이 그 뒤에 있을 수 있다.**
        # 조용히 자르면 원인을 알 수 없으므로 세어 둔다.
        if len(list(faces)) > limit:
            stats["면 한도에 걸림"] = stats.get("면 한도에 걸림", 0) + 1
            component["faces_cut"] = component.get("faces_cut", 0) + \
                len(list(faces)) - limit
        for face in list(faces)[:limit]:
            circles = []
            points = face_points(face, circles)
            circles = [checked_circle(component, circle) for circle in circles]
            kind = face_type_value(face)
            if points:
                component["face_points"].append(points)
                component["face_types"].append(kind)
                component["face_circles"].append(circles)
            if len(points) < 3:
                stats["꼭짓점 부족"] = stats.get("꼭짓점 부족", 0) + 1
                if circles and all(circle[2] is not None for circle in circles):
                    component["round_faces"].append(
                        {"face": face, "circles": circles, "points": points})
                    component["curved_faces"].append(
                        {"face": face, "kind": kind, "circles": circles,
                         "planar": False})
                continue
            plane = fit_plane(points, tolerance)
            # 면 종류 값이 무엇을 뜻하는지 형상으로 배운다 (learn_face_types).
            # 꼭짓점이 한 줄 위뿐인 면(원 두 개로 된 링 · 원통)은 평면인지
            # 알 수 없으므로 세지 않는다 - 세면 평면 링이 '평면 아님' 이 된다.
            if kind is not None and fit_plane(unique_points(points),
                                              1e9) is not None:
                tally = FACE_TYPE_TALLY.setdefault(kind, [0, 0])
                tally[0 if plane is not None else 1] += 1
            # 꼭짓점이 한 평면 위여도 원통일 수 있다 (반쪽 원통은 네 귀퉁이가 한 평면 위).
            # 면 종류로 가려내는 것은 종류를 배운 뒤 (cylinder_faces).
            if plane is None or kind is not None:
                component["curved_faces"].append(
                    {"face": face, "kind": kind, "circles": circles,
                     "planar": plane is not None})
            if plane is None:
                stats["평면 아님"] = stats.get("평면 아님", 0) + 1
                continue
            origin, normal = plane
            lows = [min(p[k] for p in points) for k in range(3)]
            highs = [max(p[k] for p in points) for k in range(3)]
            records.append({
                "face": face,
                "origin": origin,
                "normal": normal,
                "points": points,
                "box": tuple(lows) + tuple(highs),
            })
    return records


def axis_crosses_face(record, point, direction, slack):
    """
    볼트 축이 이 면을 (경계 안에서) 지나는지 본다.

    지나면 축 위의 위치 t 를 돌려준다. 면의 법선이 축과 나란해야 한다.
    볼트가 조이는 면은 축에 수직이기 때문이다.
    """
    normal = record["normal"]
    along = sum(normal[k] * direction[k] for k in range(3))
    if abs(along) < 0.9:            # 축과 면이 나란하지 않음
        return None

    origin = record["origin"]
    offset = tuple(origin[k] - point[k] for k in range(3))
    t = sum(offset[k] * normal[k] for k in range(3)) / along

    crossing = tuple(point[k] + t * direction[k] for k in range(3))
    box = record["box"]
    for k in range(3):
        if crossing[k] < box[k] - slack or crossing[k] > box[k + 3] + slack:
            return None
    return t


# --------------------------------------------------------------------------
# 볼트가 관통하는 부품 찾기
# --------------------------------------------------------------------------
def segment_from_box(box, point, direction, margin):
    """볼트 자신의 경계상자를 축에 투영해서 볼트가 차지하는 구간을 구한다."""
    if box is None:
        return None
    corners = [(box[0], box[1], box[2]), (box[3], box[4], box[5]),
               (box[0], box[1], box[5]), (box[0], box[4], box[2]),
               (box[3], box[1], box[2]), (box[0], box[4], box[5]),
               (box[3], box[1], box[5]), (box[3], box[4], box[2])]
    values = []
    for corner in corners:
        offset = tuple(corner[i] - point[i] for i in range(3))
        values.append(sum(offset[i] * direction[i] for i in range(3)))
    return min(values) - margin, max(values) + margin


def ray_hits_box(point, direction, box, span):
    """
    축이 경계상자를 지나는지 본다. 지나면 (들어간 t, 나온 t) 를 돌려준다.

    나온 t 가 필요한 이유는, 앞 부품이 끝나는 곳과 뒤 부품이 시작하는 곳
    사이의 틈을 재기 위해서다. 그 틈이 크면 둘은 접촉하지 않는다.

    slab 방식. 상자가 좌표축에 정렬되어 있다고 보므로, 많이 회전된 부품에서는
    실제보다 넉넉하게 잡힌다. 그래서 축 주변 재료 검사를 따로 둔다.
    """
    lower, upper = span if span else (-1e9, 1e9)
    for axis in range(3):
        low, high = box[axis], box[axis + 3]
        if abs(direction[axis]) < 1e-9:
            if point[axis] < low or point[axis] > high:
                return None
            continue
        t1 = (low - point[axis]) / direction[axis]
        t2 = (high - point[axis]) / direction[axis]
        if t1 > t2:
            t1, t2 = t2, t1
        lower = max(lower, t1)
        upper = min(upper, t2)
        if lower > upper:
            return None
    return lower, upper


def perpendicular_basis(direction):
    """축에 수직인 두 단위벡터."""
    helper = (1.0, 0.0, 0.0) if abs(direction[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = (direction[1] * helper[2] - direction[2] * helper[1],
         direction[2] * helper[0] - direction[0] * helper[2],
         direction[0] * helper[1] - direction[1] * helper[0])
    length = math.sqrt(sum(value * value for value in u))
    u = tuple(value / length for value in u)
    v = (direction[1] * u[2] - direction[2] * u[1],
         direction[2] * u[0] - direction[0] * u[2],
         direction[0] * u[1] - direction[1] * u[0])
    return u, v


def cross_width(points, direction):
    """축에 수직인 방향으로 가장 넓은 폭. 볼트면 머리 지름 정도다."""
    u, v = perpendicular_basis(direction)
    widths = []
    for axis in (u, v):
        values = [sum(p[k] * axis[k] for k in range(3)) for p in points]
        widths.append(max(values) - min(values))
    return max(widths)


def geometric_center(points, direction):
    """
    볼트 형상의 한가운데. 축은 이 점을 지난다.

    무게중심이 아니라 **세 방향 폭의 가운데**다. 원에는 꼭짓점이 한쪽에
    하나씩만 붙어 있어 무게중심은 그쪽으로 치우치지만, 폭의 가운데는
    대칭인 머리 모서리가 정한다.
    """
    u, v = perpendicular_basis(direction)
    center = [0.0, 0.0, 0.0]
    for axis in (direction, u, v):
        values = [sum(p[k] * axis[k] for k in range(3)) for p in points]
        middle = (min(values) + max(values)) / 2.0
        for k in range(3):
            center[k] += middle * axis[k]
    return tuple(center)


def distance_to_box(point, box):
    """점에서 상자까지의 거리. 안에 있으면 0."""
    total = 0.0
    for k in range(3):
        if point[k] < box[k]:
            total += (box[k] - point[k]) ** 2
        elif point[k] > box[k + 3]:
            total += (point[k] - box[k + 3]) ** 2
    return math.sqrt(total)


def nearest_part(bolt, entries):
    """
    볼트에 가장 가까운 부품. (이름, 형상 유무, 거리) 를 돌려준다.

    아무 부품도 못 만난 볼트가 **어디에** 있는지 알려 준다. 형상이 없는
    부품 옆이면 그 부품이 로드되지 않았거나 이상화로 빠진 것이고,
    커넥터 옆이면 애초에 커플링이 필요 없는 볼트일 수 있다.
    """
    point = bolt.get("point")
    if point is None:
        return "?", "", 0.0
    best = ("?", "", 1e18)
    for item in entries:
        if item is bolt or item["category"] in ("bolt", "hardware"):
            continue
        if item.get("box"):
            distance, how = distance_to_box(point, item["box"]), "형상 있음"
        elif item.get("point"):
            distance = math.sqrt(sum((point[k] - item["point"][k]) ** 2
                                     for k in range(3)))
            how = "형상 없음"
        else:
            continue
        if distance < best[2]:
            best = (item["base_name"], how, distance)
    return best


def around_axis(bolt, entries, config, limit=4):
    """
    볼트 축 가까이에 있는 것들 - 분류와 상관없이 (FEM 없음 · 와셔 · 구버전 포함).
    [(표시 이름, 축까지 거리 mm)] 를 가까운 순으로.

    조인트를 못 만든 볼트의 반대편에 무엇이 있었는지 보려는 것이다. 짝이
    될 부품이 가까이 있는데 못 만났으면 구멍을 못 읽은 것이고, 짝이
    FEM 없음 · 구버전이면 대응표나 버전 문제다.
    """
    point, direction = bolt.get("point"), bolt.get("direction")
    if point is None or direction is None:
        return []
    diameter = size_diameter(bolt.get("size")) or float(
        config.get("default_bolt_diameter", 4.0))
    reach = bolt.get("reach_span") or segment_from_box(
        bolt.get("box"), point, direction, 0.0)
    margin = float(config.get("axis_margin", 2.0)) + diameter
    low, high = ((reach[0] - margin, reach[1] + margin) if reach
                 else (-10.0 * diameter, 10.0 * diameter))
    search = max(20.0, 5.0 * diameter)
    found = []
    for item in entries:
        if item is bolt or item.get("category") == "bolt":
            continue
        box = item.get("box")
        if box is not None and distance_to_box(point, box) > \
                search + (high - low):
            continue
        best = None
        for points in (item.get("face_points") or [item.get("points") or []]):
            for target in points:
                distance, along = distance_to_axis(point, direction, target)
                if low <= along <= high and (best is None or distance < best):
                    best = distance
        if best is not None and best <= search:
            found.append((tagged(item), best))
    found.sort(key=lambda row: row[1])
    return found[:limit]


def distance_to_axis(point, direction, target):
    offset = tuple(target[i] - point[i] for i in range(3))
    along = sum(offset[i] * direction[i] for i in range(3))
    perpendicular = tuple(offset[i] - along * direction[i] for i in range(3))
    return math.sqrt(sum(value * value for value in perpendicular)), along


def material_near_axis(other, point, direction, span, radius, minimum_points):
    """
    축 주변에 실제로 재료가 있는지 본다.

    **기본으로 꺼져 있다 (material_check).** 꼭짓점은 '모서리의 끝점' 이지
    '표면의 점' 이 아니기 때문이다. 500x500 패널의 꼭짓점은 네 귀퉁이뿐이고,
    볼트는 보통 한가운데를 지난다. 그러면 축 근처에 꼭짓점이 하나도 없어
    멀쩡한 조인트가 '재료 없음' 으로 잘려 나간다. 실제로 그 일이 있었다.

    L자 브래킷의 빈 공간을 걸러내는 데는 쓸모가 있어 남겨 두지만,
    켜실 때는 걸러진 건수를 꼭 확인하세요.
    """
    points = other.get("points")
    if not points or len(points) < minimum_points:
        return True

    low, high = span if span else (-1e9, 1e9)
    for target in points:
        distance, along = distance_to_axis(point, direction, target)
        if distance <= radius and low <= along <= high:
            return True
    return False


def parts_pierced_by(bolt, others, config, log, notes, stats):
    """
    볼트 축이 관통하는 부품들을 축 방향 순서로 돌려준다.

    각 부품에 대해 (들어간 t, 나온 t) 를 함께 돌려준다. 접촉 여부는
    그 값으로 호출부에서 판정한다.
    """
    point, direction = bolt["point"], bolt["direction"]
    if point is None or direction is None:
        return []

    margin = float(config.get("axis_margin", 2.0))
    span = segment_from_box(bolt.get("box"), point, direction, margin)
    if span is None:
        # 볼트의 형상을 못 읽었다. 이때 축을 무한정 쏘면 모델 반대편의
        # 부품까지 '관통' 한 것으로 잡혀 **가짜 조인트**가 생긴다.
        # 규격에서 그럴듯한 길이를 만들어 거기까지만 본다.
        diameter = size_diameter(bolt.get("size")) or float(
            config.get("default_bolt_diameter", 4.0))
        reach = diameter * float(config.get("bolt_span_multiplier", 10.0))
        span = (-reach - margin, reach + margin)
        bolt["span_guessed"] = True

    # 볼트 주변에서 재료를 찾을 반경. 규격을 알면 그에 맞춰 잡는다.
    radius = float(config.get("material_radius", 0.0))
    if radius <= 0:
        radius = bolt_radius(bolt, config)
    minimum_points = int(config.get("material_min_points", 8))
    check_material = bool(config.get("material_check", False))

    hits = []
    for other in others:
        box = other.get("box")
        if box is not None:
            result = ray_hits_box(point, direction, box, span)
            if result is None:
                continue
            if check_material and not material_near_axis(
                    other, point, direction, span, radius, minimum_points):
                stats["재료 없음"] = stats.get("재료 없음", 0) + 1
                continue
            hits.append((result[0], result[1], other, True))
            continue


    hits.sort(key=lambda item: item[0])
    return hits


def bolt_radius(bolt, config):
    """볼트 규격에서 재료를 찾을 반경을 정한다. 와셔 반경쯤."""
    multiplier = float(config.get("material_radius_multiplier", 2.0))
    size = "%s" % (bolt.get("size") or "")
    match = re.match(r"M(\d+(?:\.\d+)?)$", size)
    if match:
        return float(match.group(1)) * multiplier
    match = re.match(r"#(\d+)$", size)
    if match:
        # 번호 규격의 대략 지름 (mm): #0 = 1.5, 번호마다 약 0.5 증가
        return (1.5 + 0.5 * float(match.group(1))) * multiplier
    if size.endswith("in"):
        try:
            numerator, denominator = size.split()[0].split("/")
            return (float(numerator) / float(denominator)) * 25.4 * multiplier
        except Exception:
            pass
    return float(config.get("default_material_radius", 8.0))


# --------------------------------------------------------------------------
# 열모델에 살아남은 부품 (이상화로 빠진 것 걸러내기)
# --------------------------------------------------------------------------
def load_thermal_parts(part, log):
    """
    열모델 부품 이름 목록(thermal_parts.csv, 한 줄에 이름 하나)을 읽는다. 없으면 None.

    None 이면 거르지 않고 전부 내놓되, 그 사실을 로그에 남긴다.
    """
    directories = []
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        directories.extend([here, os.path.join(os.path.dirname(here), "config"),
                            os.path.join(os.path.dirname(here), "Coupling", "config")])
    except Exception:
        pass
    part_path = get_attr(part, "FullPath")
    if part_path:
        directories.append(os.path.dirname(part_path))

    for directory in directories:
        path = os.path.join(directory, THERMAL_PARTS_FILENAME)
        if not os.path.isfile(path):
            continue
        names = set()
        try:
            with io.open(path, encoding="utf-8-sig") as fh:
                for index, line in enumerate(fh):
                    if index == 0 or not line.strip():
                        continue
                    cell = line.split(",")[0].strip().strip('"')
                    if cell:
                        names.add(cell.upper())
        except Exception as exc:
            log.w("  [주의] %s 를 읽지 못했습니다: %s" % (path, exc))
            return None
        log.w("  열모델    : %s (이름 %d 개)" % (path, len(names)))
        return names

    log.w("  열모델    : %s 없음 - 이상화로 빠진 부품을 거르지 않습니다."
          % THERMAL_PARTS_FILENAME)
    return None


def classify_joint(joint, thermal_names):
    """조인트를 열모델 존재 여부로 나눈다."""
    if thermal_names is None:
        return "미확인"
    primary = joint["primary"].upper() in thermal_names
    secondary = joint["secondary"].upper() in thermal_names
    if primary and secondary:
        return "생성대상"
    if primary or secondary:
        return "확인필요"
    return "제외"


# --------------------------------------------------------------------------
# 볼트 규격 -> 전도도
# --------------------------------------------------------------------------
#: 볼트 1개당 열전도도 (지름 mm -> W/K). 사이 값은 선형보간한다.
DEFAULT_CONDUCTANCE = [
    (2.0, 0.21), (3.0, 0.26), (4.0, 0.80),
    (5.0, 1.32), (6.0, 3.51), (8.0, 10.97),
]

#: 인치계 규격의 대략 지름 (mm)
NUMBER_DIAMETERS = {0: 1.52, 1: 1.85, 2: 2.18, 3: 2.51, 4: 2.84, 5: 3.18,
                    6: 3.51, 8: 4.17, 10: 4.83, 12: 5.49}


def size_diameter(size):
    """규격 문자열에서 호칭 지름(mm)을 얻는다."""
    text = "%s" % (size or "")
    match = re.match(r"M(\d+(?:\.\d+)?)$", text)
    if match:
        return float(match.group(1))
    match = re.match(r"#(\d+)$", text)
    if match:
        return NUMBER_DIAMETERS.get(int(match.group(1)))
    match = re.match(r"(\d+)/(\d+)\s*in$", text)
    if match:
        return float(match.group(1)) / float(match.group(2)) * 25.4
    return None


def size_label(size):
    """규격 표시. 인치 규격은 몇 mm 로 계산했는지 같이 적는다."""
    text = "%s" % (size or "?")
    if text.startswith("M") or text == "?":
        return text
    diameter = size_diameter(text)
    return "%s (%.2fmm)" % (text, diameter) if diameter else text


def conductance_for(size, config):
    """
    볼트 1개당 전도도를 구한다. (값, 비고) 를 돌려준다.

    표에 있는 두 점 사이면 선형보간한다. 표 밖이면 가장 가까운 구간의
    기울기로 외삽하되 **외삽했다고 표시한다** - 그 값은 근거가 약하다.
    """
    table = config.get("conductance_table") or DEFAULT_CONDUCTANCE
    points = sorted((float(d), float(v)) for d, v in table)
    if not points:
        return None, "표가 비어 있음"

    diameter = size_diameter(size)
    if diameter is None:
        return None, "규격에서 지름을 못 읽음"
    if len(points) == 1:
        return points[0][1], "표에 점이 하나뿐"

    note = ""
    if diameter <= points[0][0]:
        low, high = points[0], points[1]
        if diameter < points[0][0]:
            note = "외삽"
    elif diameter >= points[-1][0]:
        low, high = points[-2], points[-1]
        if diameter > points[-1][0]:
            note = "외삽"
    else:
        low, high = points[0], points[1]
        for index in range(len(points) - 1):
            if points[index][0] <= diameter <= points[index + 1][0]:
                low, high = points[index], points[index + 1]
                break

    # 표는 미터 볼트 기준이다. 인치 볼트는 지름을 mm 로 바꿔 끼워 넣었다는
    # 것을 남긴다 - 표에 없는 값을 추정했다는 뜻이다.
    if not ("%s" % size).startswith("M"):
        note = ("%s 인치 %s = %.2fmm 로 보간" % (note, size, diameter)).strip()

    span = high[0] - low[0]
    if abs(span) < 1e-9:
        return low[1], note
    value = low[1] + (high[1] - low[1]) * (diameter - low[0]) / span
    return value, note


#: 심 재질별 열전도율 (W/m·K). 이름에서 재질을 읽을 수 있을 때 쓴다.
DEFAULT_SHIM_CONDUCTIVITY = {
    "AL": 167.0, "ALUM": 167.0, "AL6061": 167.0, "AL7075": 130.0,
    "SUS": 16.3, "STS": 16.3, "STEEL": 16.3, "SST": 16.3, "TI": 6.7,
    "CU": 390.0, "BRASS": 109.0, "INVAR": 13.0, "VESPEL": 0.35,
    "PEEK": 0.25, "KAPTON": 0.12, "G10": 0.29,
}


def shim_contact_area(joint, config):
    """
    심을 지나는 열이 실제로 쓰는 넓이 (mm^2).

    심은 볼트 주변에서만 눌려 붙으므로 심 전체 넓이가 아니라 볼트 머리
    언저리만 열 경로가 된다. 그래서 볼트 호칭 지름의 몇 배짜리 원으로 본다
    (기본 2배 - 와셔 바깥 지름 정도).

    확실한 값이 있으면 shim_area 에 mm^2 로 직접 넣으세요.
    """
    explicit = float(config.get("shim_area", 0.0) or 0.0)
    if explicit > 0:
        return explicit
    diameter = size_diameter(joint.get("size"))
    if diameter is None:
        diameter = float(config.get("default_shim_diameter", 4.0))
    factor = float(config.get("shim_area_multiplier", 2.0))
    width = diameter * factor
    return math.pi * width * width / 4.0


def shim_conductivity(names, config):
    """심의 열전도율 (W/m·K) 과 그 근거를 돌려준다."""
    table = dict(DEFAULT_SHIM_CONDUCTIVITY)
    table.update(config.get("shim_conductivity_by_material") or {})
    for name in names:
        upper = ("%s" % name).upper()
        for material in sorted(table, key=len, reverse=True):
            if material in upper:
                return float(table[material]), "%s" % material
    return float(config.get("shim_conductivity", 16.3)), "기본값"


def shim_resistance(joint, config):
    """
    심의 열저항 (K/W) 과 그 근거 한 줄을 돌려준다.

        R = t / (k * A)

    t 는 모델에서 잰 두께, k 는 재질의 열전도율, A 는 볼트 언저리 넓이다.
    심이 없으면 0 이다.
    """
    names = joint.get("shims") or []
    if not names:
        return 0.0, ""

    override = config.get("shim_resistance_by_name") or {}
    for name in names:
        for keyword, value in override.items():
            if keyword.upper() in ("%s" % name).upper():
                return float(value), "심 %s 저항 %.3g K/W (지정값)" % (name, float(value))

    fixed = float(config.get("shim_resistance", 0.0) or 0.0)
    if fixed > 0:
        return fixed, "심 저항 %.3g K/W (지정값)" % fixed

    thickness = float(config.get("shim_thickness", 0.0) or 0.0)
    source = "지정"
    if thickness <= 0:
        thickness = float(joint.get("shim_thickness") or 0.0)
        source = "모델"
    if thickness <= 0:
        return 0.0, "심 두께를 재지 못해 볼트만 계산함"

    conductivity, material = shim_conductivity(names, config)
    area = shim_contact_area(joint, config)
    if conductivity <= 0 or area <= 0:
        return 0.0, "심 물성이 0 이라 볼트만 계산함"

    # mm -> m, mm^2 -> m^2
    resistance = (thickness / 1000.0) / (conductivity * area / 1.0e6)
    resistance += float(config.get("shim_contact_resistance", 0.0) or 0.0)
    return resistance, ("심 %s %.2fmm(%s) k=%.4g A=%.0fmm2 -> R %.3g K/W"
                        % ("/".join(names[:2]), thickness, source,
                           conductivity, area, resistance))


def axis_center(rings, point, direction, reach, biggest=None):
    """
    (3.13) 원 모서리들 (꼭짓점, 반지름, 중심) 중 중심을 아는 것을 축에 수직인 평면으로 옮긴
    평균 자리 - 축 위 점 point 에서의 어긋남 벡터. 축에서 reach 보다 먼 중심 · biggest 보다 큰
    원 (볼트 옆의 큰 구멍 - 공구 구멍 · 커넥터 자리) 은 뺀다. (벡터, 원 수) / (None, 0).
    """
    total, count = [0.0, 0.0, 0.0], 0
    for _, ring, middle in rings:
        if middle is None or (biggest is not None and ring > biggest):
            continue
        gap, along = distance_to_axis(point, direction, middle)
        if gap > reach:
            continue
        for k in range(3):
            total[k] += middle[k] - along * direction[k] - point[k]
        count += 1
    if not count:
        return None, 0
    return tuple(value / count for value in total), count


def coaxial_check(joint, config):
    """
    (3.13) 볼트마다 **볼트 중심 · 부품 A 구멍 중심 · 부품 B 구멍 중심** 이 한 축 위인가.
    볼트 중심은 볼트 자신의 원 (머리 · 몸통), 구멍 중심은 그 부품에서 볼트 축을 두르는 원
    (관통 · 탭 · 카운터보어 - 지름은 달라도 중심은 줄 선다) 의 중심. 너트 체결이면 B 도 관통
    구멍이지만 중심은 같다. 세 중심 사이 가장 먼 거리가 coaxial_tolerance 안이면 '일치'.
    {"status": "일치" | "어긋남" | "모름", "worst": mm, "pair": (이름, 이름), "bolts": n,
     "missing": [중심을 못 읽은 것]} 을 joint["coaxial"] 에 남긴다.
    """
    if joint.get("coaxial") is not None:
        return joint["coaxial"]
    tolerance = float(config.get("coaxial_tolerance", 0.1))
    span = float(config.get("hole_center_search", 2.5))
    items = joint.get("items") or {}
    names = [joint.get("primary"), joint.get("secondary")]
    worst, pair, missing, checked, complete = 0.0, None, [], 0, 0
    for bolt in joint.get("bolts") or []:
        point, direction = bolt.get("point"), bolt.get("direction")
        if point is None or direction is None:
            continue
        biggest = 2.0 * hole_radius(bolt, config)
        centers = []
        own = [ring for rings in bolt.get("face_circles") or [] for ring in rings]
        center, _ = axis_center(own, point, direction, span)
        if center is None:
            missing.append("볼트 %s" % bolt.get("name", "?"))
        else:
            centers.append(("볼트", center))
        for name in names:
            item = items.get(name)
            rings = [ring for _, _, _, _, circles, _ in face_index(item)
                     for ring in circles] if item else []
            center, _ = axis_center(rings, point, direction, span, biggest)
            if center is None:
                missing.append(name)
            else:
                centers.append((name, center))
        if len(centers) < 2:
            continue
        checked += 1
        if len(centers) == 3:
            complete += 1
        for i, (first, a) in enumerate(centers):
            for second, b in centers[i + 1:]:
                distance = math.sqrt(sum((a[k] - b[k]) ** 2 for k in range(3)))
                if pair is None or distance > worst:
                    worst, pair = distance, (first, second)
    if not checked:
        status = "모름"
    elif worst > tolerance:
        status = "어긋남"
    elif complete == checked:
        status = "일치"
    else:
        status = "모름"
    joint["coaxial"] = {"status": status, "worst": worst, "pair": pair,
                        "bolts": checked, "complete": complete,
                        "missing": sorted(set(missing)), "tolerance": tolerance}
    return joint["coaxial"]


def coaxial_text(joint):
    """(3.13) 조인트 목록의 '중심' 줄. 확인 못 했으면 빈 글."""
    found = joint.get("coaxial") or {}
    holes = joint.get("holes") or {}

    def hole(name):
        kind = holes.get(name)
        if not kind or kind[1] is None:
            return name[:24]
        return "%s Ø%.1f%s" % (name[:24], kind[1], " %s" % kind[0] if kind[0] in (
            "탭", "관통") else "")

    names = [joint.get("primary") or "?", joint.get("secondary") or "?"]
    if found.get("status") == "일치":
        return ("중심 일치: 볼트 축 - %s - %s (최대 %.2fmm, 볼트 %d 개)"
                % (hole(names[0]), hole(names[1]), found["worst"], found["bolts"]))
    if found.get("status") == "어긋남":
        return ("중심 어긋남: %s - %s %.2fmm (coaxial_tolerance %.2fmm)"
                % (found["pair"][0][:24], found["pair"][1][:24], found["worst"],
                   found["tolerance"]))
    if found.get("bolts"):
        return ("중심: %s 는 원 중심을 못 읽어 나머지만 봄 (최대 %.2fmm)"
                % (", ".join(found["missing"][:2]), found["worst"]))
    return ""


def joint_confidence(joint, config):
    """이 조인트를 얼마나 믿을 수 있는지. (등급, [이유]) - confidence_reasons 참고."""
    reasons = confidence_reasons(joint, config)
    grade = "높음"
    for level, _ in reasons:
        if level == "낮음":
            grade = "낮음"
            break
        grade = "보통"
    return grade, [why for _, why in reasons]


def confidence_reasons(joint, config):
    """
    이 조인트를 얼마나 믿을 수 있는지. (등급, [이유]) 를 돌려준다.

    자동화에서 무서운 것은 못 찾는 것보다 **틀린 것을 만드는 것**이다.
    못 찾은 조인트는 고아 목록에 남아 사람 눈에 띄지만, 틀린 조인트는
    그대로 경계조건이 되어 해석 결과를 조용히 바꾼다.

    그래서 근거가 약한 것은 "낮음" 으로 빼 둔다. 낮음은 기본적으로
    만들지 않고, 사람이 보라고 목록으로 넘긴다. 200개를 두 손으로 만드는
    대신 열 개를 확인하는 것이 이 일의 목표다.
    """
    reasons = []
    bolts = joint.get("bolts") or []
    # (3.13) 볼트 중심 · A 구멍 · B 구멍이 한 축 위면 축 · 구멍 지름에 대한 의심은 풀린다
    coaxial = coaxial_check(joint, config) if bolts else {"status": "모름"}
    sure = coaxial["status"] == "일치"
    if coaxial["status"] == "어긋남":
        reasons.append(("보통", "볼트 · 구멍 중심이 어긋남: %s - %s %.2fmm (coaxial_tolerance"
                        " %.2fmm) - 다른 구멍을 지난 것은 아닌지"
                        % (coaxial["pair"][0], coaxial["pair"][1], coaxial["worst"],
                           coaxial["tolerance"])))

    # 1. 값을 정할 근거. 규격이 섞인 조인트는 하나하나 본다.
    sizes = sorted(joint.get("sizes") or {joint.get("size"): 1})
    table = sorted(float(d) for d, _ in
                   (config.get("conductance_table") or DEFAULT_CONDUCTANCE))
    unknown = [size for size in sizes if size_diameter(size) is None]
    if len(unknown) == len(sizes):
        reasons.append(("낮음", "볼트 규격을 못 읽어 값을 정할 수 없음"))
    elif unknown:
        reasons.append(("보통", "규격을 못 읽은 볼트 %s 가 값에서 빠짐"
                        % ", ".join(unknown)))
    outside = [size for size in sizes if size_diameter(size) is not None
               and table and not (table[0] <= size_diameter(size) <= table[-1])]
    if outside:
        reasons.append(("보통", "전도도 표 밖이라 외삽함 (%s)"
                        % ", ".join(outside)))

    # 2. 축을 무엇으로 정했는가
    if not sure and any(bolt.get("axis_from", "").startswith("기본") for bolt in bolts):
        reasons.append(("보통", "볼트 축을 형상에서 못 정해 기본 축으로 봄"))

    # 3. 볼트의 형상을 못 읽어 도달 범위를 추측했는가
    if any(bolt.get("span_guessed") for bolt in bolts):
        reasons.append(("낮음", "볼트 형상이 없어 도달 범위를 추측함"))

    # 4. 정말로 맞닿아 있는가
    gaps = joint.get("gaps") or [0.0]
    tight = float(config.get("tight_contact_gap", 0.3))
    if not joint.get("shims") and max(gaps) > tight:
        reasons.append(("보통", "틈이 %.2fmm - 맞닿았다고 보기엔 넓음"
                        % max(gaps)))

    # 0. 구멍을 못 읽어 면의 테두리 상자로 판정했는가 - 틀린 조인트를
    #    만든다는 것을 이미 확인한 방식이다
    if joint.get("plane_fallback"):
        reasons.append(("낮음", "구멍을 못 읽어 면 테두리로 판정함 (신뢰 낮음)"))

    # 4-0. 재료 검사로 찾았는데 끝 부품에 구멍이 모델링되어 있지 않은가
    #      (볼트가 부품 재료를 그대로 파고듦 - 탭 구멍 생략이 흔하다)
    filled = sorted(set(name for bolt in bolts
                        for name in bolt.get("solid_axis") or []
                        if name in (joint.get("primary"),
                                    joint.get("secondary"))))
    if filled:
        reasons.append(("보통", "%s 에 구멍이 모델에 없음 - 재료 검사로 찾음"
                        % filled[0]))

    # 4-1. 받는 쪽 부품을 구멍이 아니라 면으로 정했는가
    received = [bolt["receiving"] for bolt in bolts if bolt.get("receiving")
                in (joint.get("primary"), joint.get("secondary"))]
    if received:
        reasons.append(("보통", "받는 쪽 %s 는 구멍을 못 읽어 맞닿은 면으로 정함"
                        % received[0]))

    # 5. 끝 부품이 같은 자리에 다른 부품과 겹쳐 있는가 (구버전·사본)
    if joint.get("conflicts"):
        reasons.append(("낮음", "같은 자리에 %s 가 겹쳐 있음 - 구버전·사본이면 억제하세요"
                        % "/".join(joint["conflicts"][:2])))

    # 5-1. 열모델에 없는 부품을 거쳐 이었는가 - 그 부품의 저항은 빠져 있다
    if joint.get("through"):
        reasons.append(("보통", "열모델에 없는 %s 를 거쳐 이음 (그 저항은 안 넣음)"
                        % "/".join(joint["through"][:2])))

    # 6. 축이 모델을 가로질러 여러 부품을 스친 것은 아닌가
    #    면이 아니라 **부품** 수로 본다. 실제 부품에는 포켓·단차 때문에
    #    같은 높이의 면이 여럿 있어서, 면 수로 세면 멀쩡한 두 판 조인트도
    #    걸린다 (실제 모델에서 볼트당 평균 9.4 면 -> 조인트 전부가 '보통').
    limit = int(config.get("max_parts_per_bolt", 4))
    def ends(bolt):
        # 와셔 · 너트 · FEM 없는 부품은 세지 않는다 - 볼트마다 있는 것들이다
        return bolt.get("ends") or len(bolt.get("pierced") or [])
    busy = [bolt for bolt in bolts if ends(bolt) > limit]
    if busy:
        reasons.append(("보통", "볼트 하나가 부품을 %d 개나 지남 - 축 판정 확인"
                        % max(ends(bolt) for bolt in busy)))

    # 7. 구멍 지름이 볼트와 맞는가. 관통 구멍(호칭보다 조금 큼)이나 탭
    #    구멍(탭 드릴 ~ 호칭)이 아니면 볼트 옆에 있을 뿐인 부품일 수 있다.
    holes = joint.get("holes") or {}
    odd = ["%s Ø%.1f" % (name, holes[name][1]) for name in sorted(holes)
           if holes[name][0] == "" and holes[name][1]]
    if odd and not sure:
        reasons.append(("보통", "구멍 지름이 볼트(%s)와 안 맞음: %s"
                        % (size_label(joint.get("size")), ", ".join(odd[:2]))))

    # 8. 와셔가 모델에 있는데 이 볼트에만 없다 - 커넥터 체결일 수 있다
    if config.get("washers_modeled") and bolts and \
            not any(bolt.get("washers") for bolt in bolts):
        reasons.append(("보통", "와셔 없는 볼트 - 커넥터 체결일 수 있음"))
    return reasons


def joint_conductance(joint, config):
    """
    조인트 1개의 전도도 (W/K) 를 구한다. (볼트당 값, 합계, 비고) 를 돌려준다.

    심이 끼어 있으면 볼트와 심을 **직렬**로 본다. 열은 볼트를 타고 와서
    심을 지나 반대쪽으로 가므로 저항이 더해지기 때문이다.

        R = 1/C_bolt + R_shim      ->      C = 1/R
    """
    sizes = joint.get("sizes") or {}
    resistance, shim_note = shim_resistance(joint, config)

    def one(size):
        """규격 하나짜리 볼트 1개의 전도도. 심이 있으면 직렬로 더한다."""
        value, why = conductance_for(size, config)
        if value is None or value <= 0:
            return None, why
        if resistance > 0:
            value = 1.0 / (1.0 / value + resistance)
        return value, why

    if len(sizes) > 1:
        # 규격이 섞인 조인트. 볼트마다 제 규격의 값을 더한다.
        total, notes, missing = 0.0, [], []
        for size in sorted(sizes):
            value, why = one(size)
            if value is None:
                missing.append(size)
                continue
            total += value * sizes[size]
            if why:
                notes.append("%s %s" % (size, why))
        if missing:
            notes.append("규격을 못 읽은 볼트 %s 는 빠졌음" % ", ".join(missing))
        if shim_note:
            notes.append(shim_note)
        if total <= 0:
            return None, None, " / ".join(notes)
        return total / len(joint["bolts"]), total, " / ".join(notes)

    per_bolt, note = one(joint.get("size"))
    if per_bolt is None:
        return None, None, note
    if shim_note:
        note = ("%s %s" % (note, shim_note)).strip()

    count = len(joint.get("bolts") or []) or 1
    if config.get("conductance_per_bolt", True):
        return per_bolt, per_bolt * count, note
    return per_bolt, per_bolt, note


# --------------------------------------------------------------------------
# 조인트 묶기
# --------------------------------------------------------------------------
def clamped_faces(bolt, candidates, config, stats):
    """
    볼트 축이 지나는 평면 면들을 축 방향 순서로 모은다.

    면의 법선이 축과 나란하고, 축이 그 면의 경계 안을 지나야 한다.
    경계상자가 아니라 **면 자체**로 판정하는 것이 핵심이다.
    """
    point, direction = bolt["point"], bolt["direction"]
    slack = float(config.get("face_slack", 1.0))

    crossings = []
    for other in candidates:
        for record in other.get("faces") or []:
            t = axis_crosses_face(record, point, direction, slack)
            if t is not None:
                crossings.append((t, other, record))
    crossings.sort(key=lambda item: item[0])
    return crossings


def merge_intervals(intervals, tolerance):
    """겹치거나 tolerance 안으로 붙은 구간을 하나로 합친다."""
    merged = []
    for low, high in sorted(intervals):
        if merged and low <= merged[-1][1] + tolerance:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return merged


def hole_radius(bolt, config):
    """
    이 볼트의 구멍 벽을 찾을 반경 (mm).

    관통 구멍은 지름의 0.55 배, 카운터보어 · 접시머리 자리는 0.9~1 배
    정도다. 여유를 두되, 너무 크면 구멍이 아닌 근처 면까지 잡는다.
    """
    explicit = float(config.get("hole_radius", 0.0) or 0.0)
    if explicit > 0:
        return explicit
    diameter = size_diameter(bolt.get("size")) or float(
        config.get("default_bolt_diameter", 4.0))
    return max(diameter * float(config.get("hole_radius_multiplier", 1.5)),
               diameter / 2.0 + float(config.get("hole_radius_extra", 3.0)))


def hole_fit(hole_diameter, bolt_diameter, config):
    """
    구멍 지름이 이 볼트의 구멍으로 맞는가. "탭", "관통", "" (안 맞음), "?" (규격 모름)

    볼트가 A 를 지나 B 에 체결되면
      A 는 관통 구멍 - 호칭보다 조금 크다 (M4 -> Ø4.3~4.8)
      B 는 탭 구멍   - NX 는 탭 드릴 지름(M4 -> Ø3.3)이나 호칭(Ø4.0)으로 모델링한다
    볼트 옆에 있을 뿐인 부품의 큰 구멍(Ø10 창, 커넥터 개구부)은 여기서 걸러진다.
    """
    if not bolt_diameter or not hole_diameter:
        return "?"
    tap_low, tap_high = config.get("tap_ratio") or (0.72, 1.02)
    clear_high = max(bolt_diameter * float(config.get("clearance_ratio", 1.3)),
                     bolt_diameter + float(config.get("clearance_extra", 1.0)))
    ratio = hole_diameter / bolt_diameter
    if float(tap_low) <= ratio <= float(tap_high):
        return "탭"
    if ratio > float(tap_high) and hole_diameter <= clear_high:
        return "관통"
    return ""


#: 리포트에서 부품 이름 뒤에 붙이는 분류 표시. 구조(FEM 있음)는 붙이지 않는다.
CATEGORY_TAGS = {"absent": "FEM없음", "hardware": "와셔·너트", "shim": "심",
                 "superseded": "구버전", "bolt": "볼트"}

#: 조인트의 끝이 되지 않고 **사이에 끼어** 열 경로를 잇는 것들.
#: 심은 저항을 더하고, FEM 없는 부품 · 와셔 · 너트 · 인서트는 건너뛴다.
BETWEEN = ("shim", "absent", "hardware")


def tagged(item):
    """'이름(FEM없음)' 처럼 분류를 붙인 이름."""
    tag = CATEGORY_TAGS.get(item.get("category"))
    return "%s(%s)" % (item["name"], tag) if tag else item["name"]


def hole_text(radius, bolt_diameter, config):
    """'Ø4.4 관통' - 근거 줄에 구멍 지름과 그 뜻을 적는다."""
    if radius is None:
        return "받는 면"
    kind = hole_fit(2.0 * radius, bolt_diameter, config)
    return ("Ø%.1f %s" % (2.0 * radius,
                          {"": "안맞음", "?": ""}.get(kind, kind))).strip()


def is_washer(item, config):
    """이름으로 본 와셔. 분류(와셔/너트, 구조, 심)와 상관없이 이름만 본다."""
    if item.get("category") == "bolt":
        return False
    name = ("%s %s" % (item.get("design_name") or "", item.get("name") or "")
            ).upper()
    return any(("%s" % keyword).upper() in name
               for keyword in config.get("washer_keywords")
               or DEFAULTS["washer_keywords"])


def washers_on_axis(bolt, washers, config):
    """
    이 볼트에 함께 체결된 와셔들.

    와셔의 꼭짓점은 원 모서리의 이음매에 하나씩뿐이라 경계상자가 한쪽으로
    치우친다. 그래서 중심이 아니라 **꼭짓점 전부가** 볼트 축 가까이(와셔
    바깥 반지름 안)에 있고, 축 방향으로 볼트 길이 안에 있는지로 본다.
    """
    point, direction = bolt.get("point"), bolt.get("direction")
    if point is None or direction is None:
        return []
    diameter = size_diameter(bolt.get("size")) or float(
        config.get("default_bolt_diameter", 4.0))
    outer = float(config.get("washer_radius_multiplier", 1.6)) * diameter + 1.0
    reach = segment_from_box(bolt.get("box"), point, direction, 0.0)
    extra = float(config.get("axis_margin", 2.0)) + diameter
    low, high = ((reach[0] - extra, reach[1] + extra) if reach
                 else (-10.0 * diameter, 10.0 * diameter))
    found = []
    for washer in washers:
        points = washer.get("points") or []
        if not points:
            continue
        ok = True
        for target in points:
            distance, along = distance_to_axis(point, direction, target)
            if distance > outer or not low <= along <= high:
                ok = False
                break
        if ok:
            found.append(washer["name"])
    return found


def face_index(part):
    """
    면마다 (중심, 중심에서 가장 먼 꼭짓점까지, 꼭짓점). 한 번만 만든다.

    여러 판정 방식을 한 번에 돌리면 볼트마다 부품의 면을 수천 번 훑는다.
    볼트에서 멀리 떨어진 면을 계산 없이 건너뛰려고 둔다.
    """
    cached = part.get("_face_index")
    if cached is not None:
        return cached
    index = []
    kinds = part.get("face_types") or []
    rings = part.get("face_circles") or []
    for position, points in enumerate(part.get("face_points") or []):
        if not points:
            continue
        count = float(len(points))
        center = tuple(sum(p[k] for p in points) / count for k in range(3))
        reach = max(math.sqrt(sum((p[k] - center[k]) ** 2 for k in range(3)))
                    for p in points)
        kind = kinds[position] if position < len(kinds) else None
        index.append((center, reach, points,
                      kind is not None and kind in PLANAR_TYPES,
                      rings[position] if position < len(rings) else [], kind))
    part["_face_index"] = index
    return index


def sort_circles(point, direction, circles, radius):
    """
    면의 원들을 볼트 축에 대해 가른다.
    (축 위: [(반지름, 위치)], 크기만 큼: [반지름], 벗어남: [(반지름, 중심-축 거리)],
     반지름만 앎: [(꼭짓점, 반지름)])

    중심을 아는 원은 **중심이 축 위에 있는지**가 전부다 - 관통 구멍과 탭 구멍은
    지름이 달라도 중심이 줄 선다. 중심이 축 위인 원은 반경의 두 배까지 받는다
    (카운터보어 · 인서트 구멍). 중심을 모르면 꼭짓점과 반지름으로 따진다.
    """
    on, big, off, loose = [], [], [], []
    for target, ring, middle in circles:
        tolerance = max(0.2, 0.08 * ring) + CIRCLE_SLACK["mm"]
        if middle is None:
            loose.append((target, ring))
            continue
        gap, along = distance_to_axis(point, direction, middle)
        if gap > tolerance:
            off.append((ring, gap))
        elif ring > 2.0 * radius:
            big.append(ring)
        else:
            on.append((ring, along))
    return on, big, off, loose


def hole_walls(part, point, direction, radius, window, min_height,
               mode="strict"):
    """
    이 부품에서 볼트 축을 **두르는** 면(구멍의 옆면)들의 축 방향 구간.

    볼트가 부품을 조이려면 그 부품의 구멍을 지나야 한다. 구멍의 옆면은
    원통(접시머리면 원뿔)이고, 그 꼭짓점은 전부 볼트 축에서 구멍 반지름
    만큼만 떨어져 있다. 그리고 꼭짓점의 높이(축 방향 위치)가 그 부품이
    축 위 어디에 있는지 - 윗면에서 아랫면까지 - 를 알려 준다.

    그래서 '꼭짓점이 전부 축 가까이에 있고, 축 방향으로 높이가 있는 면' 을
    구멍 벽으로 본다.
      - 축에 수직인 고리 면(카운터보어 바닥, 와셔 자리)은 높이가 없어 빠진다.
      - 옆에 있기만 하고 구멍이 없는 부품은 축 가까이에 꼭짓점이 없으니
        빠진다. 예전 방식(면의 테두리 상자)이 끌어들이던 바로 그 부품들이다.

    mode "loose" 면 면 단위로 따지지 않고, 축 가까이에 있는 꼭짓점을 **전부**
    모아 그 높이 범위를 하나의 구간으로 본다. 구멍이 다른 형상과 만나 구멍
    면의 꼭짓점 일부가 반경 밖으로 나가는 경우를 잡지만, 구멍 근처의 다른
    면도 같이 잡을 수 있다.

    mode "coaxial" 이면 꼭짓점이 전부 축에서 **같은 거리**에 있는 면만 본다.
    축과 같은 중심의 원통이다. 반경을 넓혀도 근처의 다른 면(리브, 모서리)은
    꼭짓점마다 거리가 달라 걸러진다. 큰 인서트 구멍을 잡으려는 것이다.

    [(아래, 위)] 를 붙은 것끼리 합쳐 돌려준다.
    """
    walls, near = [], []
    low_limit, high_limit = window
    loose = mode == "loose"
    for center, reach, points, planar, circles, _ in face_index(part):
        if planar:
            continue                    # 평면은 구멍 벽이 아니다
        distance, _ = distance_to_axis(point, direction, center)
        if distance - reach > radius:
            continue                    # 면 전체가 반경 밖이다
        if circles and not loose:
            # 원이 **이 축을 중심으로** 있어야 구멍이다. 축 옆에 있을 뿐인
            # 다른 구멍 · 둥근 모서리는 여기서 걸러진다.
            on, big, off, only_radius = sort_circles(point, direction, circles,
                                                     radius)
            if off or big:
                continue                # 이 면의 원은 다른 곳이 중심이다
            if on:
                values = [along for _, along in on] + [
                    distance_to_axis(point, direction, target)[1]
                    for target in points]
                low, high = min(values), max(values)
                if high - low < min_height or high < low_limit or \
                        low > high_limit:
                    continue
                walls.append((low, high, min(ring for ring, _ in on)))
                continue
            # 반지름만 안다: 꼭짓점이 축에서 반지름만큼 떨어져야 한다
            fits, radii, values = True, [], []
            for target, ring in only_radius:
                gap, along = distance_to_axis(point, direction, target)
                if ring > radius or abs(gap - ring) > \
                        max(0.2, 0.08 * ring) + CIRCLE_SLACK["mm"]:
                    fits = False
                    break
                radii.append(ring)
                values.append(along)
            if not fits:
                continue
            values += [distance_to_axis(point, direction, target)[1]
                       for target in points]
            low, high = min(values), max(values)
            if high - low < min_height or high < low_limit or low > high_limit:
                continue
            walls.append((low, high, min(radii)))
            continue
        if len(points) < 2 and not loose:
            continue
        values, radii = [], []
        for target in points:
            distance, along = distance_to_axis(point, direction, target)
            if distance > radius:
                if not loose:
                    values = None
                    break
                continue
            values.append(along)
            radii.append(distance)
        if not values:
            continue
        if loose:
            near.extend((t, r) for t, r in zip(values, radii)
                        if low_limit <= t <= high_limit)
            continue
        low, high = min(values), max(values)
        if high - low < min_height:
            continue
        if mode == "coaxial":
            spread = max(radii) - min(radii)
            if spread > max(0.15, 0.05 * max(radii)):
                continue
        if high < low_limit or low > high_limit:
            continue
        walls.append((low, high, sum(radii) / len(radii)))
    if loose:
        ts = [t for t, _ in near]
        if len(ts) >= 2 and max(ts) - min(ts) >= min_height:
            return [(min(ts), max(ts), min(r for _, r in near))]
        return []
    return merge_walls(walls, min_height)


def merge_walls(walls, tolerance):
    """
    붙은 벽을 하나로 합친다. 반지름은 **가장 안쪽** 것을 남긴다.

    카운터보어(넓은 원통)와 관통 구멍(좁은 원통)은 한 부품의 한 구멍이다.
    합칠 때 안쪽 반지름을 남겨야 인서트처럼 안에 박힌 부품과 구별된다.
    """
    merged = []
    for low, high, radius in sorted(walls):
        if merged and low <= merged[-1][1] + tolerance:
            last = merged[-1]
            merged[-1] = (last[0], max(last[1], high), min(last[2], radius))
        else:
            merged.append((low, high, radius))
    return merged


#: 구멍 벽 계산 결과. 여러 방식과 설정 훑기가 같은 볼트 · 부품 · 반경으로
#: 수십 번 다시 계산하므로 한 번 실행 안에서는 기억해 둔다.
_WALL_CACHE = {}


def cached_hole_walls(part, bolt, point, direction, radius, window,
                      min_height, mode):
    key = (id(part), id(bolt), round(radius, 4), mode,
           round(window[0], 3), round(window[1], 3), round(min_height, 4),
           tuple(round(value, 4) for value in point),
           tuple(round(value, 6) for value in direction))
    if key not in _WALL_CACHE:
        _WALL_CACHE[key] = hole_walls(part, point, direction, radius, window,
                                      min_height, mode=mode)
    return _WALL_CACHE[key]


#: 점 포함 검사 (UF_MODL_ask_point_containment) 의 상태.
#: mode: None 아직 안 봄 / "top" top 좌표로 묻는다 / "part" 부품 좌표로 옮겨 묻는다
#:       / "" 못 씀. top·part 는 볼트 자신으로 확인한 수다.
CONTAIN = {"mode": None, "top": 0, "part": 0, "tested": 0, "calls": 0,
           "failed": 0, "seconds": 0.0, "route": None, "why": "",
           "error": "", "names": [], "sample": ""}

#: 광선 추적으로 안팎을 가를 때 쏘는 방향. 좌표축과 나란하지 않게 비스듬히.
RAY_DIRECTION = (0.267261, 0.534522, 0.801784)
IDENTITY4 = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
             0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def containment_routes():
    """
    점 포함 검사를 할 수 있는 길들 [(이름, 함수)]. 못 찾은 이유는 CONTAIN["why"].

      1. UF Modl.AskPointContainment - 점이 바디 안 / 밖 / 경계인지 바로 준다.
      2. UF Modl.TraceARay - 점에서 광선을 쏴 바디 면과 만난 횟수가 홀수면 안.
    """
    session = UF_HOLDER["session"]
    if session is None:
        CONTAIN["why"] = "UF 세션 없음"
        return []
    modl = get_attr(session, "Modl")
    if modl is None:
        CONTAIN["why"] = "UF 세션에 Modl 없음"
        return []
    try:
        names = [name for name in dir(modl) if not name.startswith("_")]
    except Exception:
        names = []
    CONTAIN["names"] = [name for name in names
                        if re.search(r"contain|ray|minimumdist", name, re.I)][:8]
    routes = []
    for wanted in ["AskPointContainment"] + [
            name for name in names if "pointcontainment" in name.lower()
            and name != "AskPointContainment"]:
        fn = get_attr(modl, wanted)
        if callable(fn):
            routes.append((wanted, fn))
            break
    fn = get_attr(modl, "TraceARay")
    if callable(fn):
        routes.append(("TraceARay", fn))
    if not routes:
        CONTAIN["why"] = "Modl 에 AskPointContainment · TraceARay 없음"
    return routes


def remember_error(result):
    if not CONTAIN["error"]:
        CONTAIN["error"] = ("%s" % (result,)).replace("\n", " ")[:90]


def body_status(route, body, point):
    """1 안, 2 밖, 3 경계 위. 못 읽으면 None."""
    tag = get_attr(body, "Tag")
    if tag is None:
        return None
    name, fn = route
    CONTAIN["calls"] += 1
    point = [float(value) for value in point]
    if name == "TraceARay":
        return ray_status(fn, tag, point)
    ok, status = call(fn, point, tag)
    if ok and isinstance(status, (tuple, list)):
        status = status[-1] if status else None
    try:
        if ok and status is not None:
            return int(status)
    except (TypeError, ValueError):
        pass
    CONTAIN["failed"] += 1
    remember_error(status)
    return None


def ray_status(fn, tag, point):
    """
    광선의 홀짝으로 안팎을 가른다. 점에서 쏜 광선이 바디의 면과 홀수 번
    만나면 안이다. UF_MODL_trace_a_ray 의 파이썬 모양을 몰라 두 가지로 부른다.
    """
    direction = list(RAY_DIRECTION)
    for args in ((1, [tag], point, direction, IDENTITY4, 0),
                 ([tag], point, direction, IDENTITY4, 0)):
        ok, result = call(fn, *args)
        if ok:
            break
    if not ok:
        CONTAIN["failed"] += 1
        remember_error(result)
        return None
    count = None
    if isinstance(result, (tuple, list)):
        numbers = [item for item in result if isinstance(item, int)
                   and not isinstance(item, bool)]
        lists = [item for item in result if isinstance(item, (tuple, list))]
        if numbers:
            count = numbers[0]
        elif lists:
            count = len(lists[0])
        else:
            count = len(result)
    elif isinstance(result, int):
        count = result
    if count is None:
        CONTAIN["failed"] += 1
        remember_error("TraceARay 결과를 못 읽음: %r" % (result,))
        return None
    return 1 if count % 2 else 2


def local_point(item, point):
    """top 좌표의 점을 부품 좌표로. 부품 자리를 못 읽으면 None."""
    placement = item.get("_placement")
    if placement is None:
        placement = item["_placement"] = \
            placement_of(item.get("component")) or ()
    if not placement:
        return None
    origin, axes = placement
    offset = [point[k] - origin[k] for k in range(3)]
    return tuple(sum(offset[k] * axes[j][k] for k in range(3))
                 for j in range(3))


def inside_part(item, point, mode=None, route=None):
    """점이 부품의 바디 안(경계 포함)인가. True / False, 못 물으면 None."""
    route = route or CONTAIN["route"]
    mode = mode or CONTAIN["mode"]
    if route is None or not mode:
        return None
    if mode == "part":
        point = local_point(item, point)
        if point is None:
            return None
    answered = False
    for body in item.get("bodies") or []:
        status = body_status(route, body, point)
        if status is None:
            continue
        answered = True
        if status in (1, 3):
            return True
    return False if answered else None


def decide_containment(bolts, config, limit=12):
    """
    점 포함 검사를 **어느 길로, 어느 좌표로** 물어야 하는지 볼트 자신으로 확인한다.

    볼트 몸통 한가운데(축 위)는 볼트 안이고, 축에서 지름의 1.5 배 떨어진
    점은 밖이어야 한다. 길(AskPointContainment, TraceARay) 마다 top 좌표와
    부품 좌표로 물어서 볼트 절반 이상에서 맞는 첫 조합을 쓴다. 못 쓰면
    CONTAIN["why"] 에 이유를 남긴다 ([요약] 의 '재료' 줄).
    """
    CONTAIN.update(mode=None, top=0, part=0, tested=0, route=None, why="",
                   error="", names=[], sample="")
    if not config.get("material", True):
        CONTAIN.update(mode="", why="설정으로 끔 (material: false)")
        return ""
    routes = containment_routes()
    if not routes:
        CONTAIN["mode"] = ""
        return ""
    default = float(config.get("default_bolt_diameter", 4.0))
    probes = []
    for bolt in bolts:
        if len(probes) >= limit:
            break
        point, direction = bolt.get("point"), bolt.get("direction")
        if point is None or direction is None or not bolt.get("bodies"):
            continue
        reach = segment_from_box(bolt.get("box"), point, direction, 0.0)
        if not reach:
            continue
        diameter = size_diameter(bolt.get("size")) or default
        middle = tuple(point[k] + direction[k] * (reach[0] + reach[1]) / 2.0
                       for k in range(3))
        side, _ = perpendicular_basis(direction)
        away = tuple(middle[k] + side[k] * (1.5 * diameter + 2.0)
                     for k in range(3))
        probes.append((bolt, middle, away))
    CONTAIN["tested"] = len(probes)
    if not probes:
        CONTAIN.update(mode="", why="확인할 볼트 형상 없음")
        return ""
    need = max(1, (len(probes) + 1) // 2)
    tried = []
    for route in routes:
        counts = {"top": 0, "part": 0}
        for mode in ("top", "part"):
            for index, (bolt, middle, away) in enumerate(probes):
                inside = inside_part(bolt, middle, mode, route)
                outside = inside_part(bolt, away, mode, route)
                if index == 0 and mode == "top" and not CONTAIN["sample"]:
                    CONTAIN["sample"] = "%s: 몸통 %s, 옆 %s" % (
                        route[0], {True: "안", False: "밖"}.get(inside, "못 읽음"),
                        {True: "안", False: "밖"}.get(outside, "못 읽음"))
                if inside is True and outside is False:
                    counts[mode] += 1
        tried.append("%s top %d/부품 %d" % (route[0], counts["top"],
                                             counts["part"]))
        for mode in ("top", "part"):
            if counts[mode] >= need:
                CONTAIN.update(mode=mode, route=route, top=counts["top"],
                               part=counts["part"])
                return mode
    CONTAIN.update(mode="", why="볼트로 확인 안 됨 (%s)" % ", ".join(tried))
    return ""


def bolt_window(bolt, config):
    """볼트 축 위의 판정 범위 (joints_from_holes 와 같게)."""
    margin = float(config.get("axis_margin", 2.0))
    reach = segment_from_box(bolt.get("box"), bolt["point"], bolt["direction"],
                             0.0)
    if reach:
        return reach[0] - margin, reach[1] + margin
    diameter = size_diameter(bolt.get("size")) or float(
        config.get("default_bolt_diameter", 4.0))
    guess = diameter * float(config.get("bolt_span_multiplier", 10.0))
    return -guess - margin, guess + margin


def grow_box_by_circles(item):
    """
    경계상자를 부품의 원 모서리까지 넓힌다. 넓혔으면 True.

    이 NX 는 경계상자를 꼭짓점으로 구한다. 원 모서리는 꼭짓점이 하나뿐이라
    둥근 부품(원판 · 플랜지 · 링 · 심)의 상자는 한쪽으로 치우쳐, 볼트 축이
    상자를 비껴가면 그 부품은 후보에서 빠진다 (구멍 벽을 볼 기회도 없다).
    원의 중심을 알면 꼭짓점의 맞은편 점을, 원의 평면까지 알면 원 전체를 넣는다.
    """
    box = item.get("box")
    if box is None:
        return False
    lows, highs = list(box[:3]), list(box[3:])
    grown = False
    for rings in item.get("face_circles") or []:
        for vertex, ring, middle in rings:
            if middle is None:
                continue
            # 꼭짓점의 맞은편 점은 언제나 원 위에 있다. 법선을 알면 원이
            # 차지하는 범위 전부 (축 k 방향으로 r·√(1-n_k²)).
            opposite = tuple(2.0 * middle[k] - vertex[k] for k in range(3))
            normal = ARC_PLANES.get(arc_plane_key(middle, ring))
            for k in range(3):
                low, high = (min(vertex[k], opposite[k]),
                             max(vertex[k], opposite[k]))
                if normal is not None:
                    reach = ring * math.sqrt(max(0.0, 1.0 - normal[k] ** 2))
                    low, high = middle[k] - reach, middle[k] + reach
                if low < lows[k] - 1e-6:
                    lows[k], grown = low, True
                if high > highs[k] + 1e-6:
                    highs[k], grown = high, True
    if grown:
        item["box"] = tuple(lows) + tuple(highs)
        item["box_grown"] = True
    return grown


def material_rings(bolt, config):
    """재료를 볼 링 반지름들 (mm) - 볼트 지름의 배수."""
    diameter = size_diameter(bolt.get("size")) or float(
        config.get("default_bolt_diameter", 4.0))
    return [float(factor) * diameter for factor in
            config.get("material_rings") or (0.8, 1.2, 1.8, 2.6)]


def grown_box(box, margin):
    """경계상자를 사방으로 margin 만큼 키운다."""
    return tuple(box[k] - margin for k in range(3)) + \
        tuple(box[k + 3] + margin for k in range(3))


def material_candidates(bolt, parts, window, config):
    """
    재료 검사를 할 부품들. 경계상자를 가장 큰 링만큼 키워서 축이 지나면 후보.

    실제 NX 에서 경계상자는 꼭짓점으로 구했다. 원 모서리는 꼭짓점이
    하나뿐이라 와셔 · 심 · 둥근 부품의 상자는 한쪽으로 치우쳐 축을 못 품는다.
    """
    margin = max(material_rings(bolt, config)) + 2.0
    point, direction = bolt["point"], bolt["direction"]
    return [other for other in parts if other.get("box") is not None
            and ray_hits_box(point, direction, grown_box(other["box"], margin),
                             window) is not None]


def material_walls(part, bolt, point, direction, window, config):
    """
    이 부품의 **재료가 볼트를 두르는** 축 위 구간들. [(아래, 위, 링 반지름, 축도 재료 안?)]

    면 · 꼭짓점 · 원을 읽지 않고, 볼트 둘레의 점들이 부품 바디 **안에**
    있는지를 NX 에 직접 묻는다 (UF_MODL_ask_point_containment). 볼트를
    둘러싼 부품은 볼트 둘레의 링(지름의 0.8 · 1.2 · 1.8 · 2.6 배) 위 점
    대부분이 그 부품 안에 있다. 옆에 있을 뿐인 부품은 한쪽 점만 안에 있다.

    구간의 경계는 그 부품의 축에 수직인 평면(윗면 · 아랫면)과 1mm 격자로
    자르고, 격자 경계는 이분법으로 다듬는다. 구간 가운데에서 축 위의 점도
    물어서, 축까지 재료 안이면 **구멍이 모델에 없는** 것이다 (탭 구멍 생략).
    """
    key = ("material", id(part), id(bolt), round(window[0], 3),
           round(window[1], 3), tuple(round(value, 4) for value in point),
           tuple(round(value, 6) for value in direction))
    if key in _WALL_CACHE:
        return _WALL_CACHE[key]
    _WALL_CACHE[key] = found = []
    if not CONTAIN["mode"]:
        return found
    started = time.time()
    try:
        found.extend(material_intervals(part, bolt, point, direction, window,
                                        config))
    finally:
        CONTAIN["seconds"] += time.time() - started
    return found


def material_intervals(part, bolt, point, direction, window, config):
    """material_walls 의 계산 부분 (캐시와 시간 재기는 material_walls 가 한다)."""
    found = []
    rings = material_rings(bolt, config)
    box = part.get("box")
    hit = (ray_hits_box(point, direction, grown_box(box, max(rings) + 2.0),
                        window) if box else window)
    if hit is None:
        return found
    low, high = max(window[0], hit[0]), min(window[1], hit[1])
    if high - low <= 1e-3:
        return found
    count = max(4, int(config.get("material_points", 8)))
    need = int(math.ceil(count * float(config.get("material_share", 0.75))))
    step = max(0.1, float(config.get("material_step", 1.0)))
    first, second = perpendicular_basis(direction)
    circle = [(math.cos(2.0 * math.pi * index / count),
               math.sin(2.0 * math.pi * index / count))
              for index in range(count)]

    def at(t, offset=(0.0, 0.0)):
        return tuple(point[k] + direction[k] * t + first[k] * offset[0]
                     + second[k] * offset[1] for k in range(3))

    def surround(t):
        """t 에서 이 부품이 볼트를 두르는 가장 작은 링 반지름. 아니면 None."""
        for ring in rings:
            inside = outside = 0
            for cos, sin in circle:
                if inside_part(part, at(t, (ring * cos, ring * sin))):
                    inside += 1
                    if inside >= need:
                        return ring
                else:
                    outside += 1
                    if outside > count - need:
                        break
        return None

    planes = set()
    slack = float(config.get("face_slack", 1.0))
    for record in part.get("faces") or []:
        t = axis_crosses_face(record, point, direction, slack)
        if t is not None and low < t < high:
            planes.add(round(t, 6))
    cuts = set([low, high]) | planes
    t = low + step
    while t < high - 1e-6:
        cuts.add(round(t, 6))
        t += step
    cuts = sorted(cuts)
    marks = [(a, b, surround((a + b) / 2.0))
             for a, b in zip(cuts, cuts[1:]) if b - a > 1e-3]

    def edge(outside_t, inside_t):
        """격자 경계를 이분법으로 다듬는다 (0.02mm 안까지)."""
        for _ in range(8):
            if abs(inside_t - outside_t) < 0.02:
                break
            middle = (outside_t + inside_t) / 2.0
            if surround(middle) is None:
                outside_t = middle
            else:
                inside_t = middle
        return inside_t

    index = 0
    while index < len(marks):
        if marks[index][2] is None:
            index += 1
            continue
        start = index
        while index + 1 < len(marks) and marks[index + 1][2] is not None:
            index += 1
        a, b = marks[start][0], marks[index][1]
        if start > 0 and round(a, 6) not in planes:
            before = marks[start - 1]
            a = edge((before[0] + before[1]) / 2.0,
                     (marks[start][0] + marks[start][1]) / 2.0)
        if index + 1 < len(marks) and round(b, 6) not in planes:
            after = marks[index + 1]
            b = edge((after[0] + after[1]) / 2.0,
                     (marks[index][0] + marks[index][1]) / 2.0)
        ring = min(mark[2] for mark in marks[start:index + 1])
        solid = inside_part(part, at((a + b) / 2.0)) is True
        found.append((a, b, ring, solid))
        index += 1
    return found


def material_tally(bolts, parts, config):
    """
    [요약] 의 '재료' 줄. 볼트마다 재료가 두르는 **구조 부품** 수와,
    축까지 재료 안인(구멍이 모델에 없는) 부품 수.
    """
    if not CONTAIN["mode"]:
        return None
    counts, solid, examples = [0, 0, 0], 0, {}
    for bolt in bolts:
        if bolt.get("no_washer") or bolt.get("point") is None \
                or bolt.get("direction") is None:
            continue
        point, direction = bolt["point"], bolt["direction"]
        window = bolt_window(bolt, config)
        names, lines = set(), []
        for other in material_candidates(bolt, parts, window, config):
            for low, high, ring, filled in material_walls(
                    other, bolt, point, direction, window, config):
                lines.append((low, high, other, ring, filled))
                if other.get("category") not in BETWEEN:
                    names.add(other["name"])
                    solid += 1 if filled else 0
        counts[min(len(names), 2)] += 1
        examples[bolt["name"]] = sorted(lines, key=lambda line: line[0])
    return counts, solid, examples


def material_text(lines, diameter, limit=4):
    """재료 구간 한 줄: 부품 아래~위 (링 x지름, 구멍 없음)."""
    pieces = []
    for low, high, other, ring, filled in lines[:limit]:
        pieces.append("%s %.1f~%.1f%s" % (
            tagged(other)[:22], low, high,
            " 구멍없음" if filled else ""))
    return " | ".join(pieces) or "두르는 부품 없음"


def tip_side(bolt, point, direction):
    """
    볼트 끝(나사부)이 축의 어느 쪽인가. +1 이면 축 방향, -1 이면 반대, 0 모름.

    머리 쪽이 넓다. 볼트 꼭짓점을 축 위 양 끝으로 나눠 축에서 가장 먼
    거리를 비교한다. 머리가 뚜렷하게 넓은 쪽의 반대가 끝이다.
    """
    points = bolt.get("points") or []
    if len(points) < 4:
        return 0
    measured = [distance_to_axis(point, direction, p) for p in points]
    ts = [along for _, along in measured]
    low, high = min(ts), max(ts)
    length = high - low
    if length <= 0:
        return 0
    near_low = [d for d, t in measured if t <= low + 0.25 * length]
    near_high = [d for d, t in measured if t >= high - 0.25 * length]
    if not near_low or not near_high:
        return 0
    wide_low, wide_high = max(near_low), max(near_high)
    if wide_low > wide_high * 1.2:
        return 1                        # 머리가 아래 -> 끝은 축 방향
    if wide_high > wide_low * 1.2:
        return -1
    return 0


def stations_of(times, tolerance):
    """축 위의 위치들을 가까운 것끼리 하나로 묶어 '자리' 목록으로 만든다."""
    result = []
    for t in sorted(times):
        if result and t - result[-1] <= tolerance:
            continue
        result.append(t)
    return result


def same_place(first, second, tolerance):
    """
    두 부품이 축 위에서 **같은 자리**를 차지하는지.

    두 부품의 면 자리가 **똑같으면** 같은 공간을 차지한다는 뜻이다.
    같은 부품이 두 번 들어갔거나 참조용 사본이다. 볼트로 조인 접촉이
    아니고, 만들면 가짜 조인트가 된다.

    '한쪽의 면이 전부 다른 쪽에도 있으면' 으로 보면 안 된다. 클레비스(U 채널)
    가 탭을 감싸 쥐면 탭의 두 면이 클레비스의 안쪽 두 면과 정확히 겹친다.
    그것은 진짜 조인트다. 그래서 부분이 아니라 **전체가 같을 때만** 겹침이다.
    (한쪽이 다른 쪽을 파고든 경우는 interpenetration 이 따로 본다.)

    면이 하나뿐인 쉘은 이 판정에서 빠진다. 쉘끼리는 원래 한 자리에서 만난다.
    """
    if len(first) < 2 or len(first) != len(second):
        return False
    return all(abs(t - u) <= tolerance
               for t, u in zip(sorted(first), sorted(second)))


def interpenetration(first, second, tolerance):
    """
    두 부품이 볼트 축 위에서 서로 파고든 두께 (mm). 맞닿았으면 0.

    맞닿은 두 판은 한 면에서 만나고 재료는 그 면의 **양쪽**에 있다.
    구버전과 신버전이 같은 자리에 남아 있으면 둘 다 같은 면에서 시작해
    **같은 쪽으로** 뻗는다 ([1.0] 0~3, [1.1] 0~4). 면 하나를 공유하니 예전에는
    맞닿음으로 보였지만, 실제로는 3mm 를 서로 파고들어 있다.

    면이 딱 둘인 부품(판)만 본다. 그때는 재료가 두 면 사이라는 것이 확실하다.
    면이 더 많은 부품(U 채널, 포켓, 단차)은 어디가 재료이고 어디가 빈 곳인지
    면만으로는 모른다. 모르는 것을 겹쳤다고 하면 진짜 조인트를 버린다.
    CAD 의 작은 간섭은 봐준다 (tolerance, 또는 얇은 쪽 두께의 30%).
    """
    if len(first) != 2 or len(second) != 2:
        return 0.0
    overlap = min(first[1], second[1]) - max(first[0], second[0])
    thinner = min(first[1] - first[0], second[1] - second[0])
    if overlap > max(tolerance, 0.3 * thinner):
        return overlap
    return 0.0


def superseded_parts(bolts, entries):
    """
    같은 자리에 겹친 두 부품 중 뺄 쪽을 고른다. {이름: 이유}

    **형상과 이름, 두 증거가 모두 있을 때만** 고른다.
      같은 자리 : 볼트 축 위에서 같은 반지름의 구멍이 겹친다 (overlaps)
      이름      : 버전 꼬리만 다르다 ("X [1.0]", "X [1.1]") -> 낮은 버전을 뺀다
                  완전히 같다 (같은 부품을 두 번 넣음)      -> 하나만 남긴다
    이름이 다르면 고르지 않는다 - 어느 쪽이 맞는지 알 근거가 없다.
    그런 쌍은 예전처럼 사람에게 넘긴다 (mark_conflicts).
    """
    by_name = dict((item["name"], item) for item in entries)
    pairs = set()
    for bolt in bolts:
        pairs |= set(bolt.get("overlaps") or [])

    drop = {}
    for one, two in sorted(pairs):
        if one in drop or two in drop:
            continue
        first, second = by_name.get(one), by_name.get(two)
        if first is None or second is None:
            continue
        # FEM 없는 부품이 FEM 있는 부품과 같은 자리를 차지하고 있으면 그것은
        # 남아 있는 구버전이나 사본이다. 두 부품이 한 부피를 차지할 수는 없다.
        # (FEM 은 새 버전에 붙여 두었으므로 구버전은 FEM 없는 쪽이 된다)
        kinds = (first["category"], second["category"])
        if "structure" in kinds and kinds[0] != kinds[1] and \
                set(kinds) - set(["structure"]) <= set(["absent", "hardware"]):
            loser, winner = ((first, second) if kinds[1] == "structure"
                             else (second, first))
            drop[loser["name"]] = ("FEM 없는 부품이 %s 와 같은 자리에 겹침 - "
                                   "구버전·사본으로 봄" % winner["base_name"])
            continue
        # 버전은 **설계 부품 이름**으로 본다. 조인트 이름(FEM 이름)은 FEM 을
        # 만들 때의 버전이 붙어 있을 수 있다 - [1.1] 부품의 FEM 이 "X [1.0]"
        # 이면 그 이름으로는 구버전처럼 보인다. 실제로 그렇게 잘못 뺐다.
        name_one = first.get("design_name") or first["base_name"]
        name_two = second.get("design_name") or second["base_name"]
        base_one, version_one = split_version(name_one)
        base_two, version_two = split_version(name_two)
        if normalised(base_one) != normalised(base_two):
            continue
        if (version_one is not None and version_two is not None
                and version_one != version_two):
            old, new = ((first, second) if version_one < version_two
                        else (second, first))
            drop[old["name"]] = ("구버전 - 같은 자리에 %s 가 있음"
                                 % (new.get("design_name") or new["base_name"]))
        elif name_one == name_two:
            keep, later = sorted((one, two))
            drop[later] = "같은 부품을 같은 자리에 두 번 넣음 - %s 만 씀" % keep
    return drop


def mark_conflicts(joints, bolts):
    """
    같은 자리에 다른 부품이 겹쳐 있는 부품을 끝으로 하는 조인트에 표시한다.

    구버전 [1.0] 과 신버전 [1.1] 이 둘 다 살아 있으면 이웃 N 은 N-[1.0],
    N-[1.1] 두 조인트를 갖는다. 어느 쪽이 맞는지 형상으로는 모른다 -
    이름의 버전 표기는 회사마다 다르다. 그래서 고르지 않고 둘 다 사람에게
    넘긴다. 구버전을 억제하면 다음 실행에서 저절로 풀린다.
    """
    rivals = {}
    for bolt in bolts:
        for one, two in bolt.get("overlaps") or []:
            rivals.setdefault(one, set()).add(two)
            rivals.setdefault(two, set()).add(one)
    for joint in joints.values():
        joint["conflicts"] = sorted(rivals.get(joint["primary"], set())
                                    | rivals.get(joint["secondary"], set()))
    return rivals


def shims_on_axis(shims, point, direction, low, high, radius, slack):
    """
    볼트 축 위, 두 위치 사이의 틈에 놓인 심을 찾는다.

    심은 대개 둥근 링이라 면의 테두리가 원뿐이다. 원에는 꼭짓점이 거의 없어
    면의 법선을 구할 수 없고, 그래서 **면으로는 심이 보이지 않는다**
    ("꼭짓점 부족"). 대신 심의 꼭짓점이 볼트 축 가까이, 두 부품 사이의 틈
    안에 있는지로 본다. 링의 꼭짓점은 안팎 원 위에 있으므로 볼트 축에서
    링 반지름만큼 떨어져 있다.
    """
    found = []
    for shim in shims:
        for target in shim.get("points") or []:
            distance, along = distance_to_axis(point, direction, target)
            if distance <= radius and low - slack <= along <= high + slack:
                found.append(shim)
                break
    return found


def nearest_text(nearest):
    """[(부품, 거리)] -> '부품 7.8mm, 부품 꼭짓점 없음'"""
    return ", ".join("%s %s" % (name[:22], "%.1fmm" % distance
                                if distance is not None else "꼭짓점 없음")
                     for name, distance in nearest)


def stack_text(bolt, limit=6):
    """
    볼트 축을 따라 만난 부품을 순서대로 적는다.

        볼트 -2.0~10.0 | Bracket_A 0.0~3.0 | Panel_B 3.0~8.0

    숫자는 볼트 축 위의 위치(mm)다. 조인트는 앞 부품이 끝나는 곳과 뒤 부품이
    시작하는 곳이 같을 때 생긴다. 볼트 범위 밖의 부품이 끼어 있거나, 있어서는
    안 될 부품이 보이면 그 조인트가 틀린 이유다.
    """
    pieces = []
    reach = bolt.get("reach_span")
    if reach:
        pieces.append("볼트 %.1f~%.1f" % (reach[0], reach[1]))
    stack = bolt.get("stack") or []
    for entry in stack[:limit]:
        low, high, name = entry[:3]
        extra = entry[3] if len(entry) > 3 and entry[3] else ""
        pieces.append("%s %.1f~%.1f%s" % (name, low, high,
                                          " " + extra if extra else ""))
    if len(stack) > limit:
        pieces.append("... 외 %d" % (len(stack) - limit))
    return " | ".join(pieces)


def record_touch(bolt, first, second, level, below, gap=0.0):
    """
    볼트 축 위에서 두 부품이 **맞닿은 자리** (볼트 점 기준 위치) 와 그 아래쪽
    부품. 한 부품의 두께 구간이 상대를 가로질러 있어도 (사각 파이프의 두 벽 사이에
    판) 어느 벽이 닿았는지를 이것으로 안다. 틈이 가장 좁은 것을 남긴다.
    """
    touches = bolt.setdefault("touch", {})
    key = frozenset((first, second))
    if key not in touches or gap < touches[key][0]:
        touches[key] = (gap, level, below)


def end_touch(bolt, name, other, span):
    """
    조인트 끝 name 이 상대(other) 또는 그 사이의 심 · 열모델 없는 부품과 맞닿은
    (위치, 방향). 방향은 name 이 그 자리보다 아래면 -1, 위면 +1. 모르면 None.
    """
    touches = bolt.get("touch") or {}
    partners = [other] + [key for key in span if key not in (name, other) and
                          ((span[key].get("item") or {}).get("category")
                           in BETWEEN)]
    for partner in partners:
        found = touches.get(frozenset((name, partner)))
        if found:
            return found[1], -1 if found[2] == name else 1
    return None


def assemble_joints(bolt, contacts, span, joints, funnel, merge_sizes):
    """
    볼트 하나에서 찾은 접촉들을 조인트로 모은다. 두 판정 방식이 함께 쓴다.

    심과 열모델 없는 부품은 건너뛰어 잇고 (contract_shims), 같은 두 부품
    인스턴스는 볼트가 여러 개여도 조인트 하나로 모은다.
    """
    # 볼트 축을 따라 어떤 부품이 어디에 있었는지. 조인트마다 이것을
    # 근거로 붙여 두면, 틀린 조인트가 **왜** 생겼는지 한눈에 보인다.
    if not bolt.get("stack"):
        bolt["stack"] = sorted((node["low"], node["high"], name)
                               for name, node in span.items())
    for (first_name, second_name), record in sorted(
            contract_shims(contacts, span).items()):
        first = span[first_name]["item"]
        second = span[second_name]["item"]
        # 같은 부품 파일의 인스턴스는 이름이 같다. Tag 로 인스턴스를
        # 구분해야 서로 다른 위치의 조인트가 한 덩어리로 뭉치지 않는다.
        tags = tuple(sorted("%s" % get_attr(item["component"], "Tag")
                            for item in (first, second)))
        # 한 쌍을 볼트 규격별로 나눌지, 한 조인트로 합칠지.
        # 나누면 M3 3개와 M4 1개가 커플링 2개가 된다. 합치면 1개이고
        # 값은 규격별 기여를 더한다. 손으로 세던 개수와 맞추려면
        # 합치는 쪽이 보통 맞다.
        key = tags if merge_sizes else (tags, bolt["size"] or "?")
        joint = joints.setdefault(key, {
            "primary": first_name,
            "secondary": second_name,
            "items": {first_name: first, second_name: second},
            "size": bolt["size"] or "?",
            "sizes": {},
            "bolts": [],
            "gaps": [],
            "shims": [],
            "shim_thickness": 0.0,
            "through": [],
        })
        if not joint.get("evidence"):
            joint["evidence"] = (bolt["name"], stack_text(bolt))
        # 양 끝 부품의 구멍 (관통 · 탭 · 안 맞음). 한 번이라도 안 맞으면 남긴다.
        holes = joint.setdefault("holes", {})
        for name in (first_name, second_name):
            hole = (bolt.get("hole_of") or {}).get(name)
            if hole and (name not in holes or hole[0] == ""):
                holes[name] = hole
        if bolt not in joint["bolts"]:
            joint["bolts"].append(bolt)
            size = bolt["size"] or "?"
            joint["sizes"][size] = joint["sizes"].get(size, 0) + 1
        # 볼트마다 양 끝 부품이 축 위 어디에 있는지 (볼트 점 기준). 커플링을
        # 만들 때 그 부품의 요소를 **그 두께 안에서만** 고르는 데 쓴다.
        joint.setdefault("slabs", {})[id(bolt)] = dict(
            (name, (span[name]["low"], span[name]["high"]))
            for name in (first_name, second_name) if name in span)
        # 두 끝이 맞닿은 자리와 방향 (커플링 요소를 그 면에서, 그 쪽에서만 고른다)
        levels = {}
        for name, other in ((first_name, second_name), (second_name, first_name)):
            found = end_touch(bolt, name, other, span)
            if found:
                levels[name] = found
        joint.setdefault("levels", {})[id(bolt)] = levels
        joint["gaps"].append(record["gap"])
        for name in record["shims"]:
            if name not in joint["shims"]:
                joint["shims"].append(name)
        joint["shim_thickness"] = max(joint["shim_thickness"],
                                      record.get("thickness", 0.0))
        for name in record.get("through") or []:
            if name not in joint["through"]:
                joint["through"].append(name)
        if record["shims"]:
            funnel["심을 건너뛴 접촉"] += 1
        if record.get("through"):
            funnel["열모델 없는 부품을 건너뛴 접촉"] += 1
        bolt["made"] += 1


def contract_shims(contacts, span):
    """
    심을 건너뛰어 구조물끼리 잇는다.

    A-심-B 로 닿아 있으면 조인트는 A-B 하나다. 심 자체는 조인트의 끝이
    되지 않는다. 대신 그 두께를 들고 나가서 나중에 열저항으로 더한다.
    심이 여러 장 겹쳐 있어도 (A-심-심-B) 한 덩어리로 묶어 두께를 합한다.

    이것이 없으면 심이 낀 조인트는 통째로 사라진다. 심은 보통 열모델에
    없으므로 A-심 · 심-B 조인트는 "양쪽 다 없음" 으로 버려지기 때문이다.

    열모델(FEM) 에 없는 부품도 같은 식으로 건너뛴다 (category "absent").
    A-(이상화로 빠진 스페이서)-B 는 A-B 조인트다. 다만 그 부품의 저항은
    재질을 모르므로 더하지 않고, 거쳐 갔다는 사실만 "through" 에 남긴다.

    {(부품A, 부품B): {"gap", "shims", "thickness", "through"}} 를 돌려준다.
    """
    def category(name):
        item = (span.get(name) or {}).get("item") or {}
        return item.get("category")

    def is_shim(name):
        # 조인트의 끝이 되지 않고 사이에 끼는 것들
        return category(name) in BETWEEN

    adjacency = {}
    for first, second, gap in contacts:
        adjacency.setdefault(first, {})
        adjacency.setdefault(second, {})
        if gap < adjacency[first].get(second, 1e9):
            adjacency[first][second] = gap
            adjacency[second][first] = gap

    pairs = {}

    def remember(first, second, gap, shims, thickness, through=()):
        key = tuple(sorted((first, second)))
        record = pairs.setdefault(key, {"gap": gap, "shims": [],
                                        "thickness": 0.0, "through": []})
        record["gap"] = min(record["gap"], gap)
        for name in shims:
            if name not in record["shims"]:
                record["shims"].append(name)
        for name in through:
            if name not in record["through"]:
                record["through"].append(name)
        record["thickness"] = max(record["thickness"], thickness)

    # 심이 끼지 않은 직접 접촉
    for first, second, gap in contacts:
        if not is_shim(first) and not is_shim(second):
            remember(first, second, gap, [], 0.0)

    # 심 덩어리마다, 그 덩어리에 닿아 있는 구조물들을 서로 이어 준다
    visited = set()
    for name in sorted(adjacency):
        if not is_shim(name) or name in visited:
            continue
        cluster, queue, neighbours = [], [name], {}
        while queue:
            current = queue.pop()
            if current in visited:
                continue
            visited.add(current)
            cluster.append(current)
            for other, gap in sorted(adjacency.get(current, {}).items()):
                if is_shim(other):
                    if other not in visited:
                        queue.append(other)
                elif gap < neighbours.get(other, 1e9):
                    neighbours[other] = gap

        # 두께와 저항은 **심만** 센다 (볼트 저항 + 심 저항).
        # 와셔 · 너트는 없는 것으로 본다 - 볼트가 구조물과 닿은 것으로 판단한다.
        # 열모델에 없는 부품은 재질을 몰라 저항을 못 넣으므로 거쳐 갔다고만 남긴다.
        thickness, labels, through = 0.0, [], []
        for shim_name in cluster:
            node = span.get(shim_name) or {}
            item = node.get("item") or {}
            label = item.get("base_name") or shim_name
            if category(shim_name) == "shim":
                thickness += max(0.0, node.get("high", 0.0) - node.get("low", 0.0))
                labels.append(label)
            elif category(shim_name) == "absent" and label not in through:
                through.append(label)

        names = sorted(neighbours)
        for index, first in enumerate(names):
            for second in names[index + 1:]:
                remember(first, second,
                         neighbours[first] + neighbours[second] + thickness,
                         labels, thickness, through)
    return pairs


def joints_from_bolts(bolts, parts, config, log, notes):
    """
    볼트가 조이는 '맞닿은 면 두 개' 를 찾는다.

    기준은 이것이다 - 볼트 축이 두 면을 지나고, 그 두 면이 서로 다른 부품의
    것이며, 축 위에서 사실상 같은 위치에 있다 (= 맞닿아 있다).

    심은 끝이 되지 않는다. A-심-B 는 A-B 조인트 하나이고, 심의 두께는
    나중에 열저항으로 더해진다 (contract_shims).

    경계상자는 후보를 좁히는 데만 쓴다. 사선으로 놓인 브래킷은 경계상자가
    실제 재료와 무관해서, 상자로 판정하면 닿지도 않는 쌍이 잔뜩 나온다.
    """
    max_gap = float(config.get("max_contact_gap", 1.0))
    merge_sizes = bool(config.get("merge_sizes_per_pair", True))
    duplicate_tolerance = float(config.get("duplicate_tolerance", 0.05))
    overlap_tolerance = float(config.get("interpenetration_tolerance", 0.3))
    max_shim_gap = float(config.get("max_shim_gap", 5.0))
    shims = [item for item in parts if item.get("category") == "shim"]
    joints = {}
    unusable = []
    stats = {}
    rejected = []

    # 어디서 후보가 사라지는지 단계별로 센다. 이 숫자들이 없으면
    # 결과가 적을 때 원인을 추측하게 된다.
    funnel = {
        "볼트": len(bolts),
        "상자 후보를 만난 볼트": 0,
        "면을 2개 이상 만난 볼트": 0,
        "면 교차": 0,
        "같은 위치 무리": 0,
        "다른 부품끼리": 0,
        "맞닿음": 0,
        "심을 건너뛴 접촉": 0,
        "열모델 없는 부품을 건너뛴 접촉": 0,
        "같은 자리에 겹침": 0,
    }

    for bolt in bolts:
        bolt["candidates"] = 0
        bolt["crossings"] = 0
        bolt["groups"] = 0
        bolt["contacts"] = 0
        bolt["made"] = 0
        bolt["gaps"] = []
        bolt["pierced"] = []
        bolt["overlaps"] = []
        bolt["overlap_mm"] = {}
        bolt["stack"] = []
        bolt["fail"] = ""
        # 구멍 방식에서만 채우는 값들. 구멍 방식으로 먼저 돌았다가 평면으로
        # 물러나면 앞의 값이 남아 리포트에 섞이므로 비운다.
        bolt["nearest"] = []
        bolt["nested"] = []
        bolt["receiving"] = ""
        bolt["hole_radius"] = None
        bolt["hole_of"] = {}
        bolt["wall_sizes"] = []
        bolt["ends"] = 0
        bolt["no_washer"] = False
        bolt["touch"] = {}

        if config.get("washer_only_active") and not bolt.get("washers"):
            bolt["fail"] = "와셔 없음 - 커넥터 등으로 보고 뺌"
            bolt["no_washer"] = True
            unusable.append(bolt)
            continue

        point, direction = bolt["point"], bolt["direction"]
        if point is None or direction is None:
            bolt["fail"] = "볼트의 위치·축을 읽지 못함"
            unusable.append(bolt)
            continue

        reach = segment_from_box(bolt.get("box"), point, direction, 0.0)
        bolt["reach"] = (reach[1] - reach[0]) if reach else 0.0
        bolt["reach_span"] = reach

        # 1차로 경계상자로 후보를 좁힌다 (면을 다 뒤지면 느리다).
        candidates = [other for _, _, other, _
                      in parts_pierced_by(bolt, parts, config, log, notes,
                                          stats)]
        bolt["candidates"] = len(candidates)
        if candidates:
            funnel["상자 후보를 만난 볼트"] += 1
        crossings = clamped_faces(bolt, candidates, config, stats)
        bolt["crossings"] = len(crossings)

        seen = []
        for _, other, _ in crossings:
            if other["name"] not in seen:
                seen.append(other["name"])
        bolt["pierced"] = seen

        if len(crossings) < 2:
            stats["면을 2개 미만"] = stats.get("면을 2개 미만", 0) + 1
            bolt["fail"] = "축이 지나는 평면을 %d 개만 찾음" % len(crossings)
            unusable.append(bolt)
            continue

        funnel["면을 2개 이상 만난 볼트"] += 1
        funnel["면 교차"] += len(crossings)

        # 부품마다 축 위에서 차지하는 구간. 심의 두께가 여기서 나온다.
        span = {}
        for t, other, _ in crossings:
            node = span.setdefault(other["name"],
                                   {"item": other, "low": t, "high": t})
            node["low"] = min(node["low"], t)
            node["high"] = max(node["high"], t)

        # 맞닿는 두 면은 축 위에서 **같은 위치**에 있다. 인접한 쌍만 보면
        # 동점 정렬 순서에 따라 놓치는 일이 생긴다 (A위·A아래·B위·B아래 에서
        # B위가 A아래보다 먼저 정렬되면 A아래-B위 쌍을 못 본다).
        # 그래서 같은 위치의 면들을 무리로 묶고, 그 안에서 서로 다른 부품끼리
        # 짝지어 준다.
        groups = []
        for crossing in crossings:
            if groups and crossing[0] - groups[-1][-1][0] <= max_gap:
                groups[-1].append(crossing)
            else:
                groups.append([crossing])
        funnel["같은 위치 무리"] += len(groups)
        bolt["groups"] = len(groups)

        # 이웃한 두 무리가 서로 다른 부품이면 "거의 닿을 뻔한" 쌍이다.
        # 얼마나 벌어져 있었는지 모아 두면 허용치를 감이 아니라 숫자로 정한다.
        diameter = size_diameter(bolt.get("size")) or float(
            config.get("default_bolt_diameter", 4.0))
        shim_radius = float(config.get("shim_search_radius", 0.0)) \
            or diameter * 3.0
        bridges = []
        for previous, following in zip(groups, groups[1:]):
            before = set(other["name"] for _, other, _ in previous)
            after = set(other["name"] for _, other, _ in following)
            if before & after:
                continue        # 같은 부품이 이어짐 - 떨어진 것이 아니다
            gap = following[0][0] - previous[-1][0]
            if gap <= max_gap:
                continue
            # 틈에 심이 끼어 있으면 떨어진 것이 아니라 심을 사이에 둔 접촉이다.
            # 둥근 심은 면이 안 읽혀서 틈으로만 보이기 때문에 여기서 찾는다.
            found = []
            if shims and gap <= max_shim_gap:
                found = shims_on_axis(shims, point, direction,
                                      previous[-1][0], following[0][0],
                                      shim_radius, max_gap)
            if found:
                bridges.append((previous, following, found))
                continue
            stats["면이 떨어져 있음"] = stats.get("면이 떨어져 있음", 0) + 1
            miss = (sorted(before)[0], sorted(after)[0], gap)
            rejected.append(miss)
            bolt["gaps"].append(miss)

        # 부품마다 이 축 위에서 면이 놓인 자리들. 두 부품이 자리를 전부
        # 공유하면 맞닿은 것이 아니라 겹친 것이다 (same_place).
        stations = {}
        for t, other, _ in crossings:
            stations.setdefault(other["name"], []).append(t)
        for name in stations:
            stations[name] = stations_of(stations[name], duplicate_tolerance)

        contacts = []
        for group in groups:
            by_part = {}
            for t, other, record in group:
                by_part.setdefault(other["name"], []).append(t)
            if len(by_part) < 2:
                continue

            names = sorted(by_part)
            for index, first_name in enumerate(names):
                for second_name in names[index + 1:]:
                    funnel["다른 부품끼리"] += 1
                    gap = abs(by_part[second_name][0] - by_part[first_name][0])
                    if gap > max_gap:
                        stats["면이 떨어져 있음"] = \
                            stats.get("면이 떨어져 있음", 0) + 1
                        miss = (first_name, second_name, gap)
                        rejected.append(miss)
                        bolt["gaps"].append(miss)
                        continue
                    first_at = stations.get(first_name, [])
                    second_at = stations.get(second_name, [])
                    depth = interpenetration(first_at, second_at,
                                             overlap_tolerance)
                    if depth or same_place(first_at, second_at,
                                           duplicate_tolerance):
                        funnel["같은 자리에 겹침"] += 1
                        pair = tuple(sorted((first_name, second_name)))
                        if pair not in bolt["overlaps"]:
                            bolt["overlaps"].append(pair)
                        bolt["overlap_mm"][pair] = max(
                            bolt["overlap_mm"].get(pair, 0.0), depth)
                        continue
                    contacts.append((first_name, second_name, gap))
                    level = (by_part[first_name][0] + by_part[second_name][0]) / 2.0
                    lower = first_name if (span[first_name]["low"]
                                           + span[first_name]["high"]) <= \
                        (span[second_name]["low"] + span[second_name]["high"]) \
                        else second_name
                    record_touch(bolt, first_name, second_name, level, lower, gap)

        bolt["contacts"] = len(contacts)
        funnel["맞닿음"] += len(contacts)

        # 틈에서 찾은 심을 이어 준다. 심은 면이 없으니 틈 전체를 첫 심의
        # 두께로 본다. 여러 장이면 나머지는 두께 0 으로 사슬만 잇는다.
        for previous, following, found in bridges:
            low, high = previous[-1][0], following[0][0]
            for index, shim in enumerate(found):
                span[shim["name"]] = {"item": shim, "low": low,
                                      "high": high if index == 0 else low}
            for _, other, _ in previous:
                if other.get("category") not in BETWEEN:
                    contacts.append((other["name"], found[0]["name"], 0.0))
                    record_touch(bolt, other["name"], found[0]["name"], low,
                                 other["name"])
            for _, other, _ in following:
                if other.get("category") not in BETWEEN:
                    contacts.append((found[-1]["name"], other["name"], 0.0))
                    record_touch(bolt, found[-1]["name"], other["name"], high,
                                 found[-1]["name"])
            for one, two in zip(found, found[1:]):
                contacts.append((one["name"], two["name"], 0.0))


        assemble_joints(bolt, contacts, span, joints, funnel, merge_sizes)

        if not bolt["made"]:
            if bolt["overlaps"] and not bolt["gaps"]:
                bolt["fail"] = ("만난 부품들이 같은 자리에 겹쳐 있음 (%s)"
                                % " / ".join(sorted(bolt["overlaps"][0])))
            elif bolt["gaps"]:
                bolt["fail"] = ("면은 만났지만 떨어져 있음 (가장 좁은 틈 %.2fmm)"
                                % min(gap for _, _, gap in bolt["gaps"]))
            else:
                bolt["fail"] = ("한 부품의 면만 만남 (%s)"
                                % (", ".join(bolt["pierced"]) or "없음"))
            unusable.append(bolt)

    for joint in joints.values():
        if len(joint["sizes"]) > 1:
            joint["size"] = "+".join(
                "%sx%d" % (size, joint["sizes"][size])
                for size in sorted(joint["sizes"]))

    if rejected:
        report_gap_spread(log, [gap for _, _, gap in rejected], max_gap)
    return joints, unusable, funnel, stats, rejected


def axis_sequence(walls):
    """
    구멍 벽들을 부품별로 묶어 축 위 순서로. [(아래, 위, 이름, 분류, 구멍 지름)].
    근거 파일에서 '이 볼트 축 위에 무엇이 어디에 있었는지' 를 보여 주는 데 쓴다.
    """
    order = {}
    for low, high, item, wall_radius in walls:
        node = order.setdefault(item["name"], [low, high, item, None])
        node[0], node[1] = min(node[0], low), max(node[1], high)
        if wall_radius is not None and (node[3] is None
                                        or 2.0 * wall_radius < node[3]):
            node[3] = 2.0 * wall_radius
    return sorted((low, high, name, item.get("category"), hole)
                  for name, (low, high, item, hole) in order.items())


def joints_from_holes(bolts, parts, config, log, notes):
    """
    볼트가 **구멍을 지나는** 부품들로 조인트를 찾는다. 기본 판정 방식이다.

    엔지니어가 보는 기준 그대로다 - 볼트는 그 부품의 구멍을 지나야 그 부품을
    조인다. 부품마다 볼트 축을 두르는 구멍 벽을 찾고 (hole_walls), 그 벽이
    축 위에서 차지하는 구간을 늘어놓는다. 앞 부품의 구간이 끝나는 곳에서 뒤
    부품의 구간이 시작하면 둘이 맞닿아 볼트로 조여 있는 것이다.

        볼트 0~12 | Bracket_A 2~5 | Panel_B 5~10    ->  Bracket_A-Panel_B

    예전 방식(면의 테두리 상자)과 달리, 구멍이 없는 부품은 볼트 옆에 있어도
    끌려오지 않는다. 구간이 서로 파고들면(구버전과 신버전이 같은 자리) 맞닿은
    게 아니라 겹친 것이다. 클레비스처럼 두 구간 사이에 다른 부품을 끼운 것은
    양쪽 다 맞닿은 것이라 조인트가 된다.
    """
    max_gap = float(config.get("max_contact_gap", 1.0))
    merge_sizes = bool(config.get("merge_sizes_per_pair", True))
    overlap_tolerance = float(config.get("interpenetration_tolerance", 0.3))
    max_shim_gap = float(config.get("max_shim_gap", 5.0))
    min_height = float(config.get("hole_min_height", 0.1))
    margin = float(config.get("axis_margin", 2.0))
    shims = [item for item in parts if item.get("category") == "shim"]

    joints, unusable, stats, rejected = {}, [], {}, []
    funnel = {
        "볼트": len(bolts),
        "상자 후보를 만난 볼트": 0,
        "구멍을 지난 부품이 2개 이상인 볼트": 0,
        "구멍 벽": 0,
        "맞닿음": 0,
        "안쪽에 박힌 부품": 0,
        "같은 자리에 겹침": 0,
        "심을 건너뛴 접촉": 0,
        "열모델 없는 부품을 건너뛴 접촉": 0,
        "지름이 안 맞아 뺀 부품": 0,
        "와셔 없어 뺀 볼트": 0,
        "사이에 다른 부품이 있어 건너뜀": 0,
    }
    fit_mode = bool(config.get("hole_fit", False))

    for bolt in bolts:
        for key, value in (("candidates", 0), ("crossings", 0), ("groups", 0),
                           ("contacts", 0), ("made", 0), ("fail", "")):
            bolt[key] = value
        for key in ("gaps", "pierced", "overlaps", "stack", "nested",
                    "nearest", "wall_sizes", "solid_axis", "skipped"):
            bolt[key] = []
        bolt["overlap_mm"] = {}
        bolt["receiving"] = ""
        bolt["hole_of"] = {}
        bolt["ends"] = 0
        bolt["no_washer"] = False
        bolt["sequence"] = []
        bolt["touch"] = {}

        # 와셔 없이 체결된 볼트는 커넥터 같은 것이다. 열모델에서 빠지므로
        # 조인트가 아니다. 와셔가 모델에 있을 때만 켜진다 (washer_only).
        if config.get("washer_only_active") and not bolt.get("washers"):
            bolt["fail"] = "와셔 없음 - 커넥터 등으로 보고 뺌"
            bolt["no_washer"] = True
            funnel["와셔 없어 뺀 볼트"] += 1
            unusable.append(bolt)
            continue

        point, direction = bolt["point"], bolt["direction"]
        if point is None or direction is None:
            bolt["fail"] = "볼트의 위치·축을 읽지 못함"
            unusable.append(bolt)
            continue

        reach = segment_from_box(bolt.get("box"), point, direction, 0.0)
        bolt["reach_span"] = reach
        bolt["reach"] = (reach[1] - reach[0]) if reach else 0.0
        if reach:
            window = (reach[0] - margin, reach[1] + margin)
        else:
            diameter = size_diameter(bolt.get("size")) or float(
                config.get("default_bolt_diameter", 4.0))
            guess = diameter * float(config.get("bolt_span_multiplier", 10.0))
            window = (-guess - margin, guess + margin)
            bolt["span_guessed"] = True

        mode = ("%s" % config.get("hole_mode", "strict")).lower()
        if mode == "material":
            candidates = material_candidates(bolt, parts, window, config)
        else:
            candidates = [other for _, _, other, _
                          in parts_pierced_by(bolt, parts, config, log, notes,
                                              stats)]
        bolt["candidates"] = len(candidates)
        if candidates:
            funnel["상자 후보를 만난 볼트"] += 1

        radius = hole_radius(bolt, config)
        diameter = size_diameter(bolt.get("size"))
        walls, span = [], {}

        def add_wall(low, high, other, wall_radius=None):
            walls.append((low, high, other, wall_radius))
            node = span.setdefault(other["name"], {
                "item": other, "low": low, "high": high})
            node["low"] = min(node["low"], low)
            node["high"] = max(node["high"], high)

        for other in candidates:
            if mode == "material":
                # 재료 검사: 구멍 벽 대신 볼트를 두르는 재료의 구간
                # 링 반지름을 벽 반지름 자리에 둔다: 인서트(작은 링)와 그것을
                # 품은 패널(큰 링)을 사본이 아니라 '박힌 것' 으로 가르려고.
                for low, high, ring, filled in material_walls(
                        other, bolt, point, direction, window, config):
                    add_wall(low, high, other, ring)
                    if filled:
                        bolt.setdefault("solid_axis", []).append(other["name"])
                continue
            for low, high, wall_radius in cached_hole_walls(
                    other, bolt, point, direction, radius, window, min_height,
                    mode):
                add_wall(low, high, other, wall_radius)

        # 받는 쪽: 볼트가 나사로 박히는 부품에 탭 구멍이 모델링되지 않은 경우.
        # 구멍 벽들이 끝나는 자리(볼트 끝 쪽)에 다른 부품의 평면이 딱 붙어
        # 있으면 그 부품이 받는 쪽이다. 면의 테두리 상자 판정을 쓰지만, 구멍
        # 스택의 끝 한 점에서만 쓰므로 예전처럼 아무 부품이나 끌려오지 않는다.
        if config.get("receiving_face") and span:
            tip = tip_side(bolt, point, direction)
            if tip:
                end = (max(wall[1] for wall in walls) if tip > 0
                       else min(wall[0] for wall in walls))
                slack = float(config.get("face_slack", 1.0))
                best = None
                for other in candidates:
                    if other["name"] in span:
                        continue
                    for record in other.get("faces") or []:
                        t = axis_crosses_face(record, point, direction, slack)
                        if t is None or abs(t - end) > max_gap:
                            continue
                        if not window[0] <= t <= window[1]:
                            continue
                        if best is None or abs(t - end) < best[0]:
                            best = (abs(t - end), t, other)
                if best is not None:
                    _, t, other = best
                    depth = float(config.get("receiving_depth", 1.0))
                    add_wall(*((t, t + depth) if tip > 0 else (t - depth, t)),
                             other=other)
                    bolt["receiving"] = other["name"]
        walls.sort(key=lambda wall: (wall[0], wall[1]))
        bolt["crossings"] = len(walls)
        funnel["구멍 벽"] += len(walls)
        bolt["pierced"] = [name for name in
                           sorted(span, key=lambda n: span[n]["low"])]
        bolt["ends"] = sum(1 for node in span.values()
                           if node["item"].get("category") not in BETWEEN)
        # 근거 줄에는 분류(FEM없음·와셔)와 구멍 지름(관통·탭)을 함께 적는다.
        # 틀린 조인트가 왜 생겼는지 이 한 줄로 보이게 하려는 것이다.
        bolt["stack"] = [(low, high, tagged(other),
                          ("재료" + (" 구멍없음" if other["name"]
                                     in bolt.get("solid_axis", []) else ""))
                          if mode == "material" else
                          hole_text(wall_radius, diameter, config))
                         for low, high, other, wall_radius in walls]
        bolt["wall_sizes"] = [(other.get("category"), 2.0 * wall_radius)
                              for _, _, other, wall_radius in walls
                              if wall_radius is not None
                              and mode != "material"]

        bolt["hole_radius"] = radius
        if len(span) < 2:
            # 구멍을 못 찾은 후보마다, 볼트 축에서 가장 가까운 꼭짓점까지의
            # 거리를 잰다. 이 숫자 하나가 원인을 가른다:
            #   반경보다 조금 멀다  -> 구멍이 반경보다 크다 (인서트 구멍 등)
            #   한참 멀다          -> 볼트 위치나 축이 틀렸다
            #   꼭짓점이 없다      -> 그 부품의 구멍 모서리에 꼭짓점이 없다
            nearest = []
            for other in candidates:
                if other["name"] in span:
                    continue
                best = None
                for _, _, points, _, _, _ in face_index(other):
                    for target in points:
                        distance, along = distance_to_axis(point, direction,
                                                           target)
                        if window[0] <= along <= window[1] and (
                                best is None or distance < best):
                            best = distance
                nearest.append((other["name"], best))
            nearest.sort(key=lambda item: (item[1] is None, item[1] or 0.0))
            bolt["nearest"] = nearest[:3]
            stats["구멍을 지난 부품이 2개 미만"] = \
                stats.get("구멍을 지난 부품이 2개 미만", 0) + 1
            bolt["sequence"] = axis_sequence(walls)
            if mode == "material" and not CONTAIN["mode"]:
                bolt["fail"] = "점 포함 검사를 쓸 수 없음 (UF AskPointContainment)"
            elif not span:
                bolt["fail"] = ("구멍을 지나는 부품이 없음 (후보 %d 개 중)"
                                % len(candidates))
            else:
                bolt["fail"] = ("한 부품의 구멍만 지남 (%s) - 반대쪽 구멍을 "
                                "못 읽었거나 로드 안 됨" % bolt["pierced"][0])
            unusable.append(bolt)
            continue
        funnel["구멍을 지난 부품이 2개 이상인 볼트"] += 1

        # 축 방향으로 겹치는 두 벽은 둘 중 하나다.
        #   - 반지름이 다르다: 한 부품이 다른 부품의 구멍 **안에 박혀** 있다.
        #     인서트 · 부싱 · 슬리브 · 헬리코일. 볼트는 안쪽 부품의 구멍을
        #     지나고, 안쪽 부품은 바깥 부품의 구멍 벽에 붙어 있다.
        #   - 반지름이 같다: 같은 자리에 두 부품 - 구버전 · 사본.
        # 예전에는 둘을 구별하지 않아서, 허니콤 패널의 인서트처럼 볼트마다
        # 있는 구조를 전부 '겹침' 으로 버렸다.
        nest_mode = ("%s" % config.get("nested_parts", "absorb")).lower()
        nest_tolerance = float(config.get("nest_tolerance", 0.3))
        owner = {}
        nested_pairs = []
        for index, (low, high, first, first_r) in enumerate(walls):
            for other_low, other_high, second, second_r in walls[index + 1:]:
                if first["name"] == second["name"]:
                    continue
                overlap = min(high, other_high) - max(low, other_low)
                thinner = min(high - low, other_high - other_low)
                if overlap <= max(overlap_tolerance, 0.3 * thinner):
                    continue
                if first_r is None or second_r is None:
                    continue
                if abs(first_r - second_r) < max(nest_tolerance,
                                                 0.15 * max(first_r, second_r)):
                    continue
                outer, inner = ((first, second) if first_r > second_r
                                else (second, first))
                if (outer["name"], inner["name"]) not in nested_pairs:
                    nested_pairs.append((outer["name"], inner["name"]))
        for outer_name, inner_name in nested_pairs:
            funnel["안쪽에 박힌 부품"] += 1
            if (outer_name, inner_name) not in bolt["nested"]:
                bolt["nested"].append((outer_name, inner_name))
            if nest_mode != "separate":
                owner.setdefault(inner_name, outer_name)

        def top_of(name):
            """안에 박힌 부품이면 그것을 품은 바깥 부품."""
            seen = set()
            while name in owner and name not in seen:
                seen.add(name)
                name = owner[name]
            return name

        # 기본(absorb)은 안에 박힌 부품을 바깥 부품의 일부로 본다. 브래킷이
        # 인서트 윗면에 닿으면 브래킷-패널 조인트다. 'separate' 면 인서트를
        # 따로 두고 브래킷-인서트, 인서트-패널을 각각 잇는다.
        labelled = [(low, high, span[top_of(item["name"])]["item"], wall_radius)
                    for low, high, item, wall_radius in walls]
        nested_set = set(nested_pairs) | set((b, a) for a, b in nested_pairs)
        bolt["sequence"] = axis_sequence(labelled)

        # 부품마다 볼트가 지나는 가장 안쪽 구멍의 지름과 그 뜻 (관통 · 탭).
        # 인서트를 품은 패널은 인서트의 나사 구멍이 그 패널의 구멍이다.
        for low, high, item, wall_radius in labelled:
            if mode == "material":
                bolt["hole_of"].setdefault(item["name"], ("재료", None))
                continue
            if wall_radius is None:
                bolt["hole_of"].setdefault(item["name"], (
                    "재료" if mode == "material" else "받는 면", None))
                continue
            current = bolt["hole_of"].get(item["name"])
            if current is None or current[1] is None or \
                    2.0 * wall_radius < current[1]:
                bolt["hole_of"][item["name"]] = (
                    hole_fit(2.0 * wall_radius, diameter, config),
                    2.0 * wall_radius)

        # 구멍 크기 맞춤: 볼트 규격에 맞는 구멍(관통 · 탭)만 조인트의 근거로
        # 쓴다. 볼트 옆의 큰 구멍을 가진 부품은 여기서 빠진다.
        if fit_mode and diameter:
            kept = [wall for wall in labelled if wall[3] is None
                    or hole_fit(2.0 * wall[3], diameter, config)]
            dropped = (set(wall[2]["name"] for wall in labelled)
                       - set(wall[2]["name"] for wall in kept))
            funnel["지름이 안 맞아 뺀 부품"] += len(dropped)
            labelled = kept
            if len(set(wall[2]["name"] for wall in labelled)) < 2:
                bolt["fail"] = ("지름이 맞는 구멍이 두 부품에 없음 (%s)"
                                % ", ".join("%s %s" % (name, "Ø%.1f" % hole[1]
                                                       if hole[1] else "받는 면")
                                            for name, hole in
                                            sorted(bolt["hole_of"].items())[:3]))
                unusable.append(bolt)
                continue

        contacts = []
        if nest_mode == "separate":
            contacts.extend((outer, inner, 0.0) for outer, inner in nested_pairs)
        for index, (low, high, first, _) in enumerate(labelled):
            for other_low, other_high, second, _ in labelled[index + 1:]:
                if first["name"] == second["name"]:
                    continue
                pair = tuple(sorted((first["name"], second["name"])))
                overlap = min(high, other_high) - max(low, other_low)
                thinner = min(high - low, other_high - other_low)
                if overlap > max(overlap_tolerance, 0.3 * thinner):
                    if (first["name"], second["name"]) in nested_set:
                        continue            # 박힌 것 - 위에서 다뤘다
                    # 서로 파고듦 - 같은 자리에 두 부품 (구버전, 사본)
                    funnel["같은 자리에 겹침"] += 1
                    if pair not in bolt["overlaps"]:
                        bolt["overlaps"].append(pair)
                    bolt["overlap_mm"][pair] = max(
                        bolt["overlap_mm"].get(pair, 0.0), overlap)
                    continue
                gap = max(other_low - high, low - other_high)
                if gap <= max_gap:
                    # 축 위에서 **바로 이웃한** 부품끼리만 잇는다. 틈에 다른 부품이
                    # 있으면 그것을 건너뛴 쌍이다 - 틈 허용치(방식 D 는 3mm)가 얇은
                    # 판 두께보다 크면 A-B-C-D 에서 A-C, B-D 까지 생겼다.
                    if gap > 1e-6:
                        start, end = ((high, other_low) if other_low >= high
                                      else (other_high, low))
                        between = [wall[2]["name"] for wall in labelled
                                   if wall[2]["name"] not in (first["name"],
                                                              second["name"])
                                   and wall[0] < end - 1e-6
                                   and wall[1] > start + 1e-6]
                        if between:
                            funnel["사이에 다른 부품이 있어 건너뜀"] += 1
                            bolt.setdefault("skipped", []).append(
                                (first["name"], second["name"], between[0]))
                            continue
                    contacts.append((first["name"], second["name"],
                                     max(gap, 0.0)))
                    if (low + high) <= (other_low + other_high):
                        record_touch(bolt, first["name"], second["name"],
                                     (high + other_low) / 2.0, first["name"],
                                     max(gap, 0.0))
                    else:
                        record_touch(bolt, first["name"], second["name"],
                                     (other_high + low) / 2.0, second["name"],
                                     max(gap, 0.0))

        # 이웃한 두 구간 사이의 틈. 둥근 심이 끼어 있으면 잇고, 아니면
        # '거의 닿을 뻔한' 쌍으로 남긴다 (허용치를 숫자로 정하려고).
        reach_end = None
        for index in range(1, len(labelled)):
            before = labelled[index - 1]
            reach_end = before[1] if reach_end is None else max(reach_end,
                                                                before[1])
            low, high, second, _ = labelled[index]
            gap = low - reach_end
            if gap <= max_gap:
                continue
            first = max((wall for wall in labelled[:index]),
                        key=lambda wall: wall[1])[2]
            if first["name"] == second["name"]:
                continue
            found = []
            if shims and gap <= max_shim_gap:
                found = shims_on_axis(shims, point, direction, reach_end, low,
                                      radius, max_gap)
                found = [shim for shim in found
                         if shim["name"] not in (first["name"], second["name"])]
            if found:
                for position, shim in enumerate(found):
                    span[shim["name"]] = {"item": shim, "low": reach_end,
                                          "high": low if position == 0
                                          else reach_end}
                if first.get("category") not in BETWEEN:
                    contacts.append((first["name"], found[0]["name"], 0.0))
                    record_touch(bolt, first["name"], found[0]["name"],
                                 reach_end, first["name"])
                if second.get("category") not in BETWEEN:
                    contacts.append((found[-1]["name"], second["name"], 0.0))
                    record_touch(bolt, found[-1]["name"], second["name"], low,
                                 found[-1]["name"])
                for one, two in zip(found, found[1:]):
                    contacts.append((one["name"], two["name"], 0.0))
                continue
            stats["면이 떨어져 있음"] = stats.get("면이 떨어져 있음", 0) + 1
            miss = (first["name"], second["name"], gap)
            rejected.append(miss)
            bolt["gaps"].append(miss)

        bolt["contacts"] = len(contacts)
        funnel["맞닿음"] += len(contacts)
        assemble_joints(bolt, contacts, span, joints, funnel, merge_sizes)

        if not bolt["made"]:
            if bolt["overlaps"] and not bolt["gaps"]:
                bolt["fail"] = ("구멍을 지난 부품들이 같은 자리에 겹쳐 있음 (%s)"
                                % " / ".join(sorted(bolt["overlaps"][0])))
            elif bolt["gaps"]:
                bolt["fail"] = ("구멍은 지났지만 부품이 떨어져 있음 (가장 좁은 틈 "
                                "%.2fmm)" % min(gap for _, _, gap in bolt["gaps"]))
            else:
                bolt["fail"] = "구멍을 지난 부품끼리 맞닿지 않음"
            unusable.append(bolt)

    if rejected:
        report_gap_spread(log, [gap for _, _, gap in rejected], max_gap)
    return joints, unusable, funnel, stats, rejected


#: 한 번 실행에 나란히 돌려 보는 판정 방식들. (기호, 이름, 설정 덮어쓰기)
#: 폐쇄망이라 한 번 왕복에 방식 하나씩 시험하면 너무 오래 걸린다. 전부
#: 돌리고 정답지로 채점해서 가장 나은 것을 고른다.
METHODS = [
    ("A", "구멍", {}),
    ("B", "구멍 넓게 (반경 x3)", {"hole_radius_multiplier": 3.0,
                             "hole_radius_extra": 6.0}),
    ("C", "꼭짓점 근접", {"hole_mode": "loose"}),
    ("D", "구멍 + 틈 3mm", {"max_contact_gap": 3.0}),
    ("E", "구멍 + 받는 면", {"receiving_face": True}),
    ("G", "구멍 + 인서트 따로", {"nested_parts": "separate"}),
    ("H", "동심 원통 (반경 넓게)", {"hole_mode": "coaxial",
                              "hole_radius_multiplier": 3.0,
                              "hole_radius_extra": 8.0}),
    # 구멍 크기: 관통 구멍(호칭보다 조금 큼)과 탭 구멍만 근거로 쓴다
    ("S", "구멍 크기 맞춤 (관통·탭)", {"hole_fit": True}),
    ("T", "크기 맞춤 + 받는 면", {"hole_fit": True, "receiving_face": True}),
    # 와셔: 와셔와 함께 체결된 볼트만 (커넥터 볼트 빼기)
    ("W", "와셔 있는 볼트만", {"washer_only_active": True}),
    ("X", "크기 맞춤 + 와셔만", {"hole_fit": True,
                            "washer_only_active": True}),
    ("N", "와셔 안 따짐", {"washer_only_active": False}),
    # 재료: 볼트 둘레의 점이 부품 바디 안인지 NX 에 직접 묻는다 (면을 안 읽음)
    ("U", "재료 (점 포함 검사)", {"hole_mode": "material"}),
    ("P", "평면 (예전 방식)", None),
]
METHOD_NAMES = dict((code, label) for code, label, _ in METHODS)
METHOD_NAMES["F"] = "합의 (구멍 계열 과반)"
METHOD_NAMES["K"] = "조립 구속조건 (비교용)"
#: 합의에 참여하는 구멍 계열 방식. 와셔 · 크기 거르기는 A 의 부분집합이라
#: 표를 두 번 주게 되므로 뺀다.
HOLE_FAMILY = [code for code, _, overrides in METHODS
               if overrides is not None and code not in ("S", "T", "W", "X", "N")]


def method_config(config, code):
    """방식 기호에 맞춘 설정. 평면 방식은 None 을 돌려준다."""
    for method, _, overrides in METHODS:
        if method == code:
            if overrides is None:
                return None
            trial = dict(config)
            trial.update(overrides)
            return trial
    return dict(config)


def pair_of(joint):
    return tuple(sorted((joint["primary"], joint["secondary"])))


def consensus_joints(bolts, parts, config, log, notes):
    """
    구멍 계열 방식들이 과반으로 동의한 조인트만 남긴다.

    방식마다 약점이 다르다 - 반경이 좁으면 큰 구멍을 놓치고, 넓으면 구멍
    근처의 다른 면을 잡는다. 여럿이 동의한 것은 한 방식의 약점으로 생긴
    것일 가능성이 낮다.
    """
    votes, keep = {}, {}
    for code in HOLE_FAMILY:
        joints = joints_from_holes(bolts, parts, method_config(config, code),
                                   Silent(), set())[0]
        for pair in set(pair_of(joint) for joint in joints.values()):
            votes[pair] = votes.get(pair, 0) + 1
        for joint in joints.values():
            keep.setdefault(pair_of(joint), joint)
    # 마지막에 기본 방식으로 한 번 더 돌려 볼트 상태([4], bolts.csv)를 맞춘다
    result = joints_from_holes(bolts, parts, method_config(config, "A"),
                               log, notes)
    need = int(config.get("consensus_votes",
                          len(HOLE_FAMILY) // 2 + 1))
    agreed = dict((pair, keep[pair]) for pair, count in votes.items()
                  if count >= need)
    return (agreed,) + tuple(result[1:])


def detect_joints(bolts, parts, config, log, notes):
    """
    판정 방식을 골라 조인트를 찾는다. (조인트, 못 쓴 볼트, 단계, 걸러낸 것,
    떨어진 쌍, 정보) 를 돌려준다. 정보에는 어느 방식을 왜 썼는지가 있다.

    joint_method:
      "auto"          구멍 방식. 구멍을 거의 못 읽으면 평면으로 물러나고 전부 낮음.
      "hole" / "A"    구멍 방식만
      "B"~"E"         구멍 방식의 변형 (METHODS)
      "F"             구멍 계열의 합의
      "plane" / "P"   평면 방식 (예전 방식)
    """
    method = ("%s" % config.get("joint_method", "auto"))
    lowered = method.lower()
    if lowered in ("plane", "평면", "p"):
        result = joints_from_bolts(bolts, parts, config, log, notes)
        return result + ({"method": "평면", "code": "P", "forced": True},)
    if method == "F":
        result = consensus_joints(bolts, parts, config, log, notes)
        return result + ({"method": METHOD_NAMES["F"], "code": "F",
                          "forced": True},)
    if method in METHOD_NAMES and method not in ("A", "F", "P"):
        result = joints_from_holes(bolts, parts, method_config(config, method),
                                   log, notes)
        return result + ({"method": METHOD_NAMES[method], "code": method,
                          "forced": True},)

    result = joints_from_holes(bolts, parts, config, log, notes)
    met = [bolt for bolt in bolts if bolt.get("candidates")]
    walled = [bolt for bolt in met if bolt.get("crossings")]
    info = {"method": "구멍", "code": "A", "met": len(met),
            "walled": len(walled)}
    if lowered in ("hole", "구멍", "a"):
        info["forced"] = True
        return result + (info,)

    minimum = float(config.get("hole_method_min_ratio", 0.3))
    if not met or len(walled) >= minimum * len(met):
        return result + (info,)

    # 구멍을 거의 못 읽었다 - 형상에 구멍 꼭짓점이 없는 것이다
    result = joints_from_bolts(bolts, parts, config, log, notes)
    info["method"] = "평면"
    info["code"] = "P"
    info["fallback"] = True
    for joint in result[0].values():
        joint["plane_fallback"] = True
    return result + (info,)


def run_methods(bolts, parts, config):
    """
    모든 방식을 나란히 돌려 방식마다 찾은 부품 쌍을 돌려준다. {기호: {쌍}}

    볼트마다 판정 중에 채워지는 값들은 시험 삼아 돌리면 덮이므로 되돌린다.
    """
    saved = [dict((key, bolt.get(key)) for key in TRIAL_KEYS) for bolt in bolts]
    found = {}
    try:
        for code, _, overrides in METHODS:
            trial = dict(config)
            trial["joint_method"] = "plane" if overrides is None else code
            if code == "A":
                trial["joint_method"] = "hole"
            joints = detect_joints(bolts, parts, trial, Silent(), set())[0]
            found[code] = set(pair_of(joint) for joint in joints.values())
    finally:
        for bolt, state in zip(bolts, saved):
            bolt.update(state)

    votes = {}
    for code in HOLE_FAMILY:
        for pair in found.get(code, ()):
            votes[pair] = votes.get(pair, 0) + 1
    need = int(config.get("consensus_votes", len(HOLE_FAMILY) // 2 + 1))
    found["F"] = set(pair for pair, count in votes.items() if count >= need)
    return found


def known_pairs(config, entries):
    """
    정답지(known_joints)를 [(표시, {이름}, {이름})] 로 바꾼다.
    이름은 인스턴스 이름이다. 못 쓴 줄은 따로 돌려준다.
    """
    rows, bad = [], []
    for entry in config.get("known_joints") or []:
        pieces = (list(entry) if isinstance(entry, (list, tuple))
                  else ("%s" % entry).split(","))
        if len(pieces) != 2:
            bad.append("%s" % (entry,))
            continue
        one, two = ("%s" % pieces[0]).strip(), ("%s" % pieces[1]).strip()
        first, why_first = resolve_end(one, entries)
        second, why_second = resolve_end(two, entries)
        if first is None or second is None:
            bad.append("%s <-> %s : %s" % (one, two, why_first or why_second))
            continue
        rows.append(("%s <-> %s" % (one, two),
                     set(normalised(item["name"]) for item in first),
                     set(normalised(item["name"]) for item in second)))
    return rows, bad


def score_method(pairs, known):
    """
    방식 하나의 성적. (맞음, 정답에 없음, 놓침, F1)

    정답지가 모델의 조인트 **전부**일 때 '정답에 없음' 이 곧 틀린 것이다.
    일부만 적었으면 '정답에 없음' 에 진짜 조인트도 섞인다.
    """
    normal = [(normalised(a), normalised(b)) for a, b in pairs]

    def agrees(pair, row):
        a, b = pair
        return (a in row[1] and b in row[2]) or (a in row[2] and b in row[1])

    hits = [row for row in known if any(agrees(pair, row) for pair in normal)]
    matched = [pair for pair in normal if any(agrees(pair, row) for row in known)]
    extra = len(normal) - len(matched)
    missed = len(known) - len(hits)
    precision = len(matched) / float(len(normal)) if normal else 0.0
    recall = len(hits) / float(len(known)) if known else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return len(hits), extra, missed, f1


def pick_method(found, known, config):
    """
    정답지로 채점해서 가장 나은 방식을 고른다. (기호, {기호: 성적}) 를 돌려준다.

    평면 방식은 비교용이라 고르지 않는다. 점수가 같으면 틀린 것이 적은 쪽,
    그다음 맞은 것이 많은 쪽이다.
    """
    scores = dict((code, score_method(pairs, known))
                  for code, pairs in found.items())
    # 평면(P)과 구속조건(K)은 비교용이다. K 는 실제 모델에서 확인되면 쓴다.
    candidates = [code for code in scores if code not in ("P", "K")]
    best = max(candidates, key=lambda code: (round(scores[code][3], 6),
                                             -scores[code][1],
                                             scores[code][0]))
    return best, scores


def report_methods(log, found, known, scores, chosen, config):
    """[8] 방식 비교 - 한 번 실행으로 여러 판정을 나란히."""
    log.section("[8] 방식 비교 - 한 번 실행으로 여러 판정을 나란히")
    order = [code for code, _, _ in METHODS if code != "P"] + ["F", "P"]
    order += ["K"] if "K" in found else []
    log.w("  A~H 는 와셔 거르기를 지금 설정대로 합니다 (%s). W·X 는 와셔 있는"
          % ("켬" if config.get("washer_only_active") else "끔"))
    log.w("  볼트만, N 은 와셔를 안 따집니다. S·T·X 는 볼트 규격에 맞는 구멍")
    log.w("  (관통 · 탭)만 근거로 씁니다. U 는 면을 읽지 않고 볼트를 두른 재료를")
    log.w("  NX 에 직접 묻습니다 (점 포함 검사 %s)."
          % {"top": "top 좌표", "part": "부품 좌표"}.get(CONTAIN["mode"],
                                                     "못 씀"))
    log.w("")
    if known:
        log.w("  정답지(known_joints): %d 쌍" % len(known))
        log.w("")
        log.w("  %-26s %6s %6s %10s %6s %8s"
              % ("방식", "조인트", "맞음", "정답에 없음", "놓침", "점수(F1)"))
        for code in order:
            hits, extra, missed, f1 = scores[code]
            log.w("  %-26s %6d %6d %10d %6d %8.2f%s"
                  % (("%s %s" % (code, METHOD_NAMES[code]))[:26],
                     len(found[code]), hits, extra, missed, f1,
                     "  <- 고름" if code == chosen else ""))
        log.w("")
        log.w("  '정답에 없음' 은 정답지가 조인트 **전부**일 때만 틀린 것입니다.")
        log.w("  일부만 적으셨으면 진짜 조인트도 섞여 있습니다.")
    else:
        log.w("  정답지가 없어 채점은 못 하고, 방식마다 찾은 개수와")
        log.w("  합의(F)와 겹치는 개수만 보여 드립니다.")
        log.w("")
        log.w("  %-26s %6s %10s" % ("방식", "조인트", "F 와 겹침"))
        for code in order:
            log.w("  %-26s %6d %10d"
                  % (("%s %s" % (code, METHOD_NAMES[code]))[:26],
                     len(found[code]), len(found[code] & found["F"])))
        log.w("")
        log.w("  **known_joints 에 정답지를 넣으시면 방식마다 채점하고,**")
        log.w("  **joint_method 가 auto 면 가장 나은 방식으로 [3] 을 만듭니다.**")
    log.w("  방식별로 어느 쌍을 찾았는지는 nx_bolt_scan_methods.csv 에 있습니다.")


def export_methods(part, config, found, known, log):
    """방식마다 찾은 쌍을 한 표로. 행 = 쌍, 열 = 방식."""
    order = [code for code, _, _ in METHODS if code != "P"] + ["F", "P"]
    order += ["K"] if "K" in found else []
    union = set()
    for pairs in found.values():
        union |= pairs
    rows = []
    for pair in sorted(union):
        row = {"부품A": pair[0], "부품B": pair[1]}
        for code in order:
            row[code] = "O" if pair in found[code] else ""
        if known:
            row["정답"] = "O" if score_method([pair], known)[0] else ""
        rows.append(row)
    columns = ("부품A", "부품B") + tuple(order) + (("정답",) if known else ())
    write_csv(os.path.join(output_directory(part, config),
                           "nx_bolt_scan_methods.csv"), columns, rows, log)


def report_gap_spread(log, gaps, max_gap):
    """
    걸러낸 틈이 얼마나 벌어져 있었는지 보여준다.

    대부분이 몇 mm 안쪽이면 허용치가 빡빡한 것이고, 수십 mm 씩이면
    애초에 닿지 않는 쌍이 맞다. 허용치를 감으로 고치지 않기 위한 것이다.
    """
    edges = [(max_gap, 2.0), (2.0, 5.0), (5.0, 20.0), (20.0, 100.0)]
    log.w("  틈 분포 (걸러낸 %d 건):" % len(gaps))
    for low, high in edges:
        count = sum(1 for gap in gaps if low < gap <= high)
        if count:
            log.w("    %6.1f ~ %6.1f mm : %d 건" % (low, high, count))
    far = sum(1 for gap in gaps if gap > 100.0)
    if far:
        log.w("    %6.1f mm 초과      : %d 건" % (100.0, far))
    near = sorted(gap for gap in gaps if gap <= 5.0)[:5]
    if near:
        log.w("    가장 가까웠던 것   : %s"
              % ", ".join("%.2f" % gap for gap in near))
        log.w("    -> 이 값들이 실제 조인트라면 max_contact_gap 을 키우세요.")


def find_orphans(structures, joints, thermal_names=None, bonded=()):
    """
    어느 조인트에도 나타나지 않는 부품. 볼트가 빠졌을 가능성이 있는 곳. 본딩 조인트의
    부품 (bonded) 은 빼지 않는다 - 볼트 없이 붙어 있는 것이다.

    열모델 목록이 있으면 거기 있는 부품만 본다. 이상화로 빠진 부품까지
    경고하면 소음이 되기 때문이다.
    """
    used = set(bonded)
    for joint in joints.values():
        used.add(joint["primary"])
        used.add(joint["secondary"])

    orphans = []
    for item in structures:
        if item["name"] in used:
            continue
        if thermal_names is not None and item["name"].upper() not in thermal_names:
            continue
        orphans.append(item["name"])
    return sorted(orphans)


# --------------------------------------------------------------------------
# 결과 내보내기
# --------------------------------------------------------------------------
def csv_cell(value):
    text = "%s" % (value if value is not None else "")
    if any(char in text for char in ',"\n'):
        return '"%s"' % text.replace('"', '""')
    return text


def write_csv(path, columns, rows, log):
    try:
        with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(",".join(columns) + "\n")
            for row in rows:
                fh.write(",".join(csv_cell(row.get(column)) for column in columns) + "\n")
        log.w("  저장    : %s" % path)
        return True
    except Exception as exc:
        log.w("  [주의] %s 를 쓰지 못했습니다: %s" % (path, exc))
        return False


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


def output_directory(part, config):
    """
    결과 파일을 둘 폴더.

    설정에 지정한 곳 -> 이 저널 파일이 있는 폴더 -> .prt 폴더 순.
    저널 옆에 두는 것이 기본이다. 모델 폴더는 보통 멀리 있어서
    결과를 보러 왔다 갔다 하기 번거롭기 때문이다.
    """
    directory = config.get("output_dir") or ""
    if directory and os.path.isdir(directory):
        return directory

    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if os.path.isdir(here) and os.access(here, os.W_OK):
            return here
    except Exception:
        pass

    part_path = get_attr(part, "FullPath") or ""
    return os.path.dirname(part_path) or os.getcwd()


# --------------------------------------------------------------------------
# 맞닿은 면의 윤곽 (.prt) - 커플링 요소를 볼트가 조이는 면 안으로 좁힌다
# --------------------------------------------------------------------------
#: 모서리를 어떻게 점으로 찍었는지 {방법: 수}. [요약] 의 '윤곽' 줄.
OUTLINE_STATS = {}


def evaluated_point(result):
    """UF_EVAL_evaluate 의 결과에서 점 (x, y, z). (점, 미분) 이든 점이든."""
    candidates = [result]
    if isinstance(result, (tuple, list)) and result and \
            not isinstance(result[0], (int, float)):
        candidates = list(result)
    for value in candidates:
        try:
            values = [float(number) for number in list(value)[:3]]
        except (TypeError, ValueError):
            continue
        if len(values) == 3:
            return tuple(values)
    return None


def sample_edge(edge, pieces):
    """
    UF_EVAL 로 모서리를 점 여러 개로. (점들, 방법) - 못 하면 ([], "").
      1. AskLimits + Evaluate: 매개변수 구간을 나눠 찍는다 (직선 · 원 · 스플라인)
      2. AskArc: 중심 · 반지름 · 각도 구간(Limits) · X/Y 축으로 원호를 찍는다
    """
    evaluator = get_attr(UF_HOLDER["session"], "Eval")
    tag = get_attr(edge, "Tag")
    if evaluator is None or tag is None:
        return [], ""
    for name in ("Initialize2", "Initialize"):
        fn = get_attr(evaluator, name)
        if not callable(fn):
            continue
        ok, handle = call(fn, tag)
        if not ok or handle is None:
            continue
        try:
            line = False
            fn = get_attr(evaluator, "IsLine")
            if callable(fn):
                ok, value = call(fn, handle)
                if isinstance(value, (tuple, list)):
                    value = value[0] if value else False
                line = bool(ok and value is True)
            count = 1 if line else max(2, int(pieces))
            limits_fn = get_attr(evaluator, "AskLimits")
            evaluate = get_attr(evaluator, "Evaluate")
            if callable(limits_fn) and callable(evaluate):
                ok, limits = call(limits_fn, handle)
                try:
                    low, high = float(list(limits)[0]), float(list(limits)[1])
                except (TypeError, ValueError, IndexError):
                    low = high = None
                if ok and low is not None and high > low:
                    points = []
                    for index in range(count + 1):
                        ok, result = call(evaluate, handle, 0,
                                          low + (high - low) * index / float(count))
                        point = evaluated_point(result) if ok else None
                        if point is None:
                            points = []
                            break
                        points.append(point)
                    if points:
                        return points, "UF 나눠 찍기"
            ok, is_arc = call(evaluator.IsArc, handle) \
                if callable(get_attr(evaluator, "IsArc")) else (False, None)
            if isinstance(is_arc, (tuple, list)):
                is_arc = is_arc[0] if is_arc else False
            if ok and is_arc is True:
                ok, arc = call(evaluator.AskArc, handle)
                if ok and arc is not None:
                    try:
                        center = [float(v) for v in list(get_attr(arc, "Center"))[:3]]
                        radius = float(get_attr(arc, "Radius"))
                        x_axis = [float(v) for v in list(get_attr(arc, "XAxis"))[:3]]
                        y_axis = [float(v) for v in list(get_attr(arc, "YAxis"))[:3]]
                        limits = get_attr(arc, "Limits")
                        start, end = ((float(list(limits)[0]), float(list(limits)[1]))
                                      if limits is not None else (0.0, 2.0 * math.pi))
                    except (TypeError, ValueError, IndexError):
                        center = None
                    if center is not None and len(center) == 3 and end > start:
                        return [tuple(center[k] + radius * (
                            math.cos(angle) * x_axis[k] + math.sin(angle) * y_axis[k])
                            for k in range(3))
                            for angle in (start + (end - start) * index / float(count)
                                          for index in range(count + 1))], "원호"
        finally:
            free = get_attr(evaluator, "Free")
            if callable(free):
                call(free, handle)
    return [], ""


def segment_distance(point, first, second):
    """점에서 선분까지의 거리 (3D)."""
    along = [second[k] - first[k] for k in range(3)]
    length = sum(value * value for value in along)
    t = 0.0 if length < 1e-18 else max(0.0, min(1.0, sum(
        (point[k] - first[k]) * along[k] for k in range(3)) / length))
    return math.sqrt(sum((point[k] - first[k] - t * along[k]) ** 2
                         for k in range(3)))


def placed_on_vertices(item, points, vertices):
    """
    찍은 점들이 모서리의 꼭짓점을 지나면 그대로, 부품 좌표로 나왔으면 (꼭짓점이
    top 좌표) GetPosition 으로 옮긴 것. 둘 다 아니면 None.
    """
    if not vertices:
        return points
    extent = max(math.sqrt(sum((a[k] - b[k]) ** 2 for k in range(3)))
                 for a in points for b in (points[0], points[-1]))
    tolerance = max(0.1, 0.06 * extent)

    def fits(line):
        return all(min(segment_distance(vertex, a, b)
                       for a, b in zip(line, line[1:])) <= tolerance
                   for vertex in vertices)

    if len(points) >= 2 and fits(points):
        return points
    placement = item.get("_placement")
    if placement is None:
        placement = item["_placement"] = placement_of(item.get("component")) \
            or ()
    if placement and len(points) >= 2:
        origin, axes = placement
        moved = [tuple(origin[k] + sum(point[j] * axes[j][k] for j in range(3))
                       for k in range(3)) for point in points]
        if fits(moved):
            return moved
    return None


def edge_outline(edge, item, pieces):
    """
    모서리 하나를 점 목록으로 (top 좌표). 곡선은 나눠 찍고, 못 하면 꼭짓점만
    (곡선은 현이 된다). 방법을 OUTLINE_STATS 에 센다.
    """
    vertices = []
    fn = get_attr(edge, "GetVertices")
    ok, found = call(fn) if callable(fn) else (False, None)
    for vertex in (found or []) if ok else []:
        point = (get_attr(vertex, "X"), get_attr(vertex, "Y"),
                 get_attr(vertex, "Z"))
        if None not in point:
            vertices.append(tuple(float(value) for value in point))
    points, how = sample_edge(edge, pieces)
    if points:
        placed = placed_on_vertices(item, points, unique_points(vertices))
        if placed is not None:
            OUTLINE_STATS[how] = OUTLINE_STATS.get(how, 0) + 1
            return placed
        OUTLINE_STATS["좌표 안 맞음"] = OUTLINE_STATS.get("좌표 안 맞음", 0) + 1
    distinct = []
    for point in vertices:
        if not distinct or max(abs(point[k] - distinct[-1][k])
                               for k in range(3)) > 1e-6:
            distinct.append(point)
    if len(distinct) >= 2:
        OUTLINE_STATS["꼭짓점만"] = OUTLINE_STATS.get("꼭짓점만", 0) + 1
        return distinct
    OUTLINE_STATS["못 읽음"] = OUTLINE_STATS.get("못 읽음", 0) + 1
    return []


def face_outline(record, item, pieces):
    """면(planar_faces_of 의 한 줄) 의 모서리들을 점 목록들로. 한 번만 읽는다."""
    cached = record.get("_outline")
    if cached is not None:
        return cached
    fn = get_attr(record.get("face"), "GetEdges")
    ok, edges = call(fn) if callable(fn) else (False, None)
    lines = []
    for edge in (edges or []) if ok else []:
        line = edge_outline(edge, item, pieces)
        if len(line) >= 2:
            lines.append(line)
    record["_outline"] = lines
    return lines


def outline_basis(direction):
    """볼트 축에 수직인 두 단위벡터 (u, v)."""
    helper = (1.0, 0.0, 0.0) if abs(direction[0]) < 0.9 else (0.0, 1.0, 0.0)
    first = (direction[1] * helper[2] - direction[2] * helper[1],
             direction[2] * helper[0] - direction[0] * helper[2],
             direction[0] * helper[1] - direction[1] * helper[0])
    length = math.sqrt(sum(value * value for value in first))
    first = tuple(value / length for value in first)
    second = (direction[1] * first[2] - direction[2] * first[1],
              direction[2] * first[0] - direction[0] * first[2],
              direction[0] * first[1] - direction[1] * first[0])
    return first, second


def flat_segments(lines, point, u, v):
    """모서리 점 목록들을 볼트 축에서 내려다본 평면 (u, v) 의 선분들로."""
    segments = []
    for line in lines:
        flat = [(sum((p[k] - point[k]) * u[k] for k in range(3)),
                 sum((p[k] - point[k]) * v[k] for k in range(3))) for p in line]
        segments.extend(zip(flat, flat[1:]))
    return segments


def line_crossings(segments, y):
    """수평선 y 와 선분들이 만나는 x 들 (정렬). 짝수 번째 사이가 면 안이다."""
    xs = []
    for (x0, y0), (x1, y1) in segments:
        if (y0 > y) != (y1 > y):
            xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    return sorted(xs)


def inside_segments(segments, x, y):
    """점이 면 안인가 (짝홀 규칙 - 바깥 고리 · 구멍 고리 순서를 몰라도 된다)."""
    return sum(1 for value in line_crossings(segments, y) if value < x) % 2 == 1


def contact_faces(item, point, direction, level, diameter, u, v, config):
    """
    부품 item 에서 볼트가 조이는 면들 (볼트 축에서 내려다본 선분들, 면마다).

      - 축에 수직인 평면이고, 축 위 위치가 level(상대를 향한 두께 끝)에 가장
        가깝다 (outline_level_tolerance 안).
      - 볼트를 **두른다**: 구멍 바로 바깥 링 위의 점이 그 면 안이다. 섬(보스)
        윗면은 두르고, 섬 둘레의 낮은 면 · 옆 Rib 의 면은 두르지 않는다.
      - 구멍 둘레가 여러 면으로 쪼개졌으면 같은 높이의 그런 면을 다.
    """
    tolerance = float(config.get("outline_level_tolerance", 0.5))
    pieces = int(config.get("outline_edge_pieces", 12))
    candidates = []
    for record in item.get("faces") or []:
        normal = record["normal"]
        along = sum(normal[k] * direction[k] for k in range(3))
        if abs(along) < 0.95:
            continue
        t = sum((record["origin"][k] - point[k]) * normal[k]
                for k in range(3)) / along
        if abs(t - level) > tolerance or \
                axis_crosses_face(record, point, direction, diameter) is None:
            continue
        candidates.append((abs(t - level), t, record))
    # 원으로만 둘린 면: 원의 중심들이 축 위 같은 높이(축에 수직인 평면)이고, 축이
    # 가장 큰 원 안(+ 볼트 지름)을 지나면 후보
    for record in item.get("round_faces") or []:
        circles = record["circles"]
        heights = [sum((circle[2][k] - point[k]) * direction[k] for k in range(3))
                   for circle in circles]
        if max(heights) - min(heights) > 0.05:
            continue                        # 원통 (구멍 벽) - 두 원의 높이가 다르다
        t = sum(heights) / len(heights)
        if abs(t - level) > tolerance:
            continue
        _, ring, middle = max(circles, key=lambda circle: circle[1])
        normal = ARC_PLANES.get(arc_plane_key(middle, ring))
        if normal is not None and abs(sum(normal[k] * direction[k]
                                          for k in range(3))) < 0.95:
            continue
        offset = [middle[k] - point[k] for k in range(3)]
        along = sum(offset[k] * direction[k] for k in range(3))
        if sum(value * value for value in offset) - along * along > \
                (ring + diameter) ** 2:
            continue
        candidates.append((abs(t - level), t, record))
    rings = [(radius * math.cos(angle), radius * math.sin(angle))
             for radius in (0.7 * diameter, 0.9 * diameter, 1.2 * diameter)
             for angle in (index * math.pi / 4.0 for index in range(8))]
    chosen, found_at = [], None
    for _, t, record in sorted(candidates, key=lambda entry: entry[0]):
        if found_at is not None and abs(t - found_at) > 0.05:
            continue
        segments = flat_segments(face_outline(record, item, pieces), point, u, v)
        if segments and any(inside_segments(segments, x, y) for x, y in rings):
            chosen.append(segments)
            found_at = t if found_at is None else found_at
    return chosen


def footprint_rows(faces, half, cell):
    """
    면들(선분 목록)의 합집합을 격자 줄마다 '안' 구간으로. 줄 i 는
    v = -half + (i + 0.5) * cell. [[(u0, u1), ...], ...]
    """
    count = int(math.ceil(2.0 * half / cell))
    rows = [[] for _ in range(count)]
    for segments in faces:
        near = [segment for segment in segments
                if min(segment[0][1], segment[1][1]) <= half
                and max(segment[0][1], segment[1][1]) >= -half]
        for index in range(count):
            xs = line_crossings(near, -half + (index + 0.5) * cell)
            for low, high in zip(xs[0::2], xs[1::2]):
                low, high = max(low, -half), min(high, half)
                if high > low:
                    rows[index].append((low, high))
    return [merge_intervals(row, 1e-9) for row in rows]


def intersect_rows(first, second):
    """두 격자의 줄마다 구간의 교집합 - 두 면이 실제로 포개진 곳."""
    result = []
    for one, two in zip(first, second):
        row = []
        for low, high in one:
            for other_low, other_high in two:
                start, end = max(low, other_low), min(high, other_high)
                if end > start:
                    row.append((start, end))
        result.append(merge_intervals(row, 1e-9))
    return result


def rows_area(rows, cell):
    return sum(high - low for row in rows for low, high in row) * cell


def fill_small_holes(rows, half, cell, limit, left=None, columns=None):
    """
    윤곽 격자에서 **사방이 막힌 작은 빈 곳** (볼트 구멍 · 핀 구멍) 을 메운다.
    (메운 줄들, 메운 구멍 수)

    .prt 의 맞닿은 면에는 볼트 구멍이 뚫려 있지만, FEM 은 이상화(Idealization)
    로 구멍을 메워 그 자리에도 요소가 있다. 구멍 자리를 윤곽 밖으로 두면 그룹이
    이빨 빠진 것처럼 된다. 격자 칸으로 보고, 격자 가장자리와 이어지지 않은
    빈 칸 덩어리 중 크기(가로 · 세로 중 큰 것)가 limit 이하인 것을 메운다.
    면 하나의 안쪽 고리든, 구멍 둘레가 두 면으로 쪼개진 것이든 같다.
    """
    count = len(rows)
    if not count or limit <= 0:
        return rows, 0
    # 격자는 보통 볼트 둘레의 정사각형 (-half ~ half). 설계 접촉면은 직사각형이라
    # 왼쪽 끝(left)과 칸 수(columns)를 따로 준다.
    left = -half if left is None else left
    columns = count if columns is None else columns
    centers = [left + (index + 0.5) * cell for index in range(columns)]
    # 칸 가운데가 줄의 구간 안이면 안 (구간마다 그 칸들만 훑는다)
    inside = []
    for row in rows:
        flags = [False] * columns
        for low, high in row:
            j = max(0, int(math.floor((low - left) / cell - 0.5)))
            while j < columns and centers[j] < low:
                j += 1
            while j < columns and centers[j] <= high:
                flags[j] = True
                j += 1
        inside.append(flags)
    label = [[-1] * columns for _ in range(count)]
    fillable = set()
    number = 0
    for i in range(count):
        for j in range(columns):
            if inside[i][j] or label[i][j] >= 0:
                continue
            stack, border = [(i, j)], False
            label[i][j] = number
            low_i = high_i = i
            low_j = high_j = j
            while stack:
                a, b = stack.pop()
                if a in (0, count - 1) or b in (0, columns - 1):
                    border = True
                low_i, high_i = min(low_i, a), max(high_i, a)
                low_j, high_j = min(low_j, b), max(high_j, b)
                for c, d in ((a - 1, b), (a + 1, b), (a, b - 1), (a, b + 1)):
                    if 0 <= c < count and 0 <= d < columns and \
                            not inside[c][d] and label[c][d] < 0:
                        label[c][d] = number
                        stack.append((c, d))
            if not border and max(high_i - low_i, high_j - low_j) * cell <= limit:
                fillable.add(number)
            number += 1
    if not fillable:
        return rows, 0
    filled = []
    for i, row in enumerate(rows):
        merged = list(row[:1])
        for low, high in row[1:]:
            # 앞 구간과 이 구간 사이의 빈 곳이 메울 구멍이면 둘을 잇는다
            gap = [j for j, x in enumerate(centers) if merged[-1][1] < x < low]
            if gap and label[i][gap[0]] in fillable:
                merged[-1] = (merged[-1][0], high)
            else:
                merged.append((low, high))
        filled.append(merged)
    return filled, len(fillable)


def attach_footprints(joints, config):
    """
    조인트의 볼트마다 **두 부품의 맞닿은 면 윤곽이 겹친 곳**을 격자로.
    joint["prints"][id(bolt)] = {"u", "half", "cell", "rows", "areas"}.
    한쪽 면만 읽혔으면 그 면만, 둘 다 못 읽으면 없음 (커플링은 예전처럼 반경으로).
    """
    config["_outline"] = {}
    if not config.get("contact_outline", True):
        return
    tally = config["_outline"]
    cell = max(0.05, float(config.get("outline_cell", 0.5)))
    reach = float(config.get("outline_reach", 3.0))
    for joint in joints.values():
        items = joint.get("items") or {}
        for bolt in joint["bolts"]:
            point, direction = bolt.get("point"), bolt.get("direction")
            slab = (joint.get("slabs") or {}).get(id(bolt)) or {}
            if point is None or direction is None:
                continue
            diameter = size_diameter(bolt.get("size")) or float(
                config.get("default_bolt_diameter", 4.0))
            half = max(reach * diameter, 6.0)
            u, v = outline_basis(direction)
            sides = []
            for name, other in ((joint["primary"], joint["secondary"]),
                                (joint["secondary"], joint["primary"])):
                mine, theirs, item = slab.get(name), slab.get(other), \
                    items.get(name)
                if mine is None or theirs is None or item is None:
                    sides.append(None)
                    continue
                below = (mine[0] + mine[1]) <= (theirs[0] + theirs[1])
                level = mine[1] if below else mine[0]
                touch = ((joint.get("levels") or {}).get(id(bolt)) or {}).get(name)
                if touch:
                    level = touch[0]        # 실제로 맞닿은 자리
                faces = contact_faces(item, point, direction, level, diameter,
                                      u, v, config)
                sides.append(footprint_rows(faces, half, cell) if faces else None)
            known = [rows for rows in sides if rows is not None]
            if not known:
                tally["없음"] = tally.get("없음", 0) + 1
                continue
            rows = known[0] if len(known) == 1 else intersect_rows(*known)
            # FEM 은 볼트 구멍을 메웠다 - 윤곽의 구멍 자리도 안으로
            rows, holes = fill_small_holes(
                rows, half, cell,
                float(config.get("outline_fill_holes", 3.0)) * diameter)
            if holes:
                tally["구멍 메움"] = tally.get("구멍 메움", 0) + holes
            key = "양쪽" if len(known) == 2 else "한쪽"
            tally[key] = tally.get(key, 0) + 1
            joint.setdefault("prints", {})[id(bolt)] = {
                "u": u, "half": half, "cell": cell, "rows": rows,
                "areas": [None if side is None else rows_area(side, cell)
                          for side in sides] + [rows_area(rows, cell)],
            }


def rows_text(rows):
    """격자 줄들 -> "a:b,c:d/.../..." (0.1mm 단위 정수)."""
    return "/".join(",".join("%d:%d" % (int(round(low * 10)),
                                        int(round(high * 10)))
                             for low, high in row) for row in rows)


# --------------------------------------------------------------------------
# 설계 형상을 삼각형으로 (3.20 - nx_radiation_groups.py 가 공간을 설계 형상으로 나눈다)
# --------------------------------------------------------------------------
#: 마지막 실행의 부품들 (같은 세션에서 부른 다른 저널이 설계 형상을 얻는 데 쓴다)
LAST_RUN = {"items": []}

#: UF_FACET_NULL_FACET_ID
NULL_FACET = -1


def facet_parameters(facet, tolerance, angle):
    """UF Facet 기본 설정에 삼각형 · 허용오차를 넣는다. 못 읽으면 None."""
    fn = get_attr(facet, "AskDefaultParameters")
    if not callable(fn):
        return None
    ok, params = call(fn)
    if not ok or params is None:
        return None
    for names, value in ((("max_facet_edges", "MaxFacetEdges"), 3),
                         (("specify_surface_tolerance", "SpecifySurfaceTolerance"),
                          True),
                         (("surface_dist_tolerance", "SurfaceDistTolerance"),
                          tolerance),
                         (("surface_angular_tolerance", "SurfaceAngularTolerance"),
                          angle),
                         (("specify_curve_tolerance", "SpecifyCurveTolerance"), True),
                         (("curve_dist_tolerance", "CurveDistTolerance"), tolerance),
                         (("curve_angular_tolerance", "CurveAngularTolerance"),
                          angle)):
        for name in names:
            if hasattr(params, name):
                try:
                    setattr(params, name, value)
                except Exception:
                    pass
                break
    return params


def facet_points(result):
    """AskVerticesOfFacet · AskNormalsOfFacet 의 결과에서 (x, y, z) 들."""
    if isinstance(result, (tuple, list)) and len(result) == 2 and \
            isinstance(result[0], int) and not isinstance(result[0], bool):
        result = result[1]
    numbers = []

    def walk(value):
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            numbers.append(float(value))
            return
        try:
            for item in value:
                walk(item)
        except TypeError:
            for name in ("X", "Y", "Z"):
                part = get_attr(value, name)
                if part is not None:
                    numbers.append(float(part))
    walk(result)
    return [tuple(numbers[index:index + 3])
            for index in range(0, len(numbers) - 2, 3)]


def facet_body(facet, body, params, limit, stats):
    """
    바디 하나를 삼각형으로 [(a, b, c)]. 꼭짓점 순서는 바깥 법선 쪽에서 보아 반시계
    (면 법선을 읽으면 그것으로 맞춘다). 못 하면 None (이유는 stats).
    """
    tag = get_attr(body, "Tag")
    ok, model = call(facet.FacetSolid, tag, params)
    if not ok or model is None:
        stats["못 나눔"] = stats.get("못 나눔", 0) + 1
        stats.setdefault("오류", ("%s" % model).splitlines()[0][:80])
        return None
    if isinstance(model, (tuple, list)):
        model = model[-1]
    normals = get_attr(facet, "AskNormalsOfFacet")
    triangles, facet_id = [], NULL_FACET
    while len(triangles) < limit:
        ok, following = call(facet.CycleFacets, model, facet_id)
        if not ok:
            stats.setdefault("오류", ("%s" % following).splitlines()[0][:80])
            break
        if isinstance(following, (tuple, list)):
            following = following[-1]
        try:
            following = int(following)
        except (TypeError, ValueError):
            break
        if following == NULL_FACET or following == facet_id:
            break
        facet_id = following
        ok, vertices = call(facet.AskVerticesOfFacet, model, facet_id)
        points = facet_points(vertices) if ok else []
        if len(points) < 3:
            continue
        direction = None
        if callable(normals):
            ok, values = call(normals, model, facet_id)
            found = facet_points(values) if ok else []
            if found:
                direction = tuple(sum(n[k] for n in found) for k in range(3))
                stats["법선"] = stats.get("법선", 0) + 1
        for index in range(1, len(points) - 1):
            a, b, c = points[0], points[index], points[index + 1]
            if direction is not None:
                first = tuple(b[k] - a[k] for k in range(3))
                second = tuple(c[k] - a[k] for k in range(3))
                cross = (first[1] * second[2] - first[2] * second[1],
                         first[2] * second[0] - first[0] * second[2],
                         first[0] * second[1] - first[1] * second[0])
                if sum(cross[k] * direction[k] for k in range(3)) < 0:
                    b, c = c, b
            triangles.append((a, b, c))
    for name in ("DeleteModel", "Delete", "DeleteFacetModel"):
        fn = get_attr(facet, name)
        if callable(fn):
            call(fn, model)
            break
    return triangles


def chained_placement(component):
    """
    (0.9.7) 부품에서 맨 위 어셈블리까지 자리 (GetPosition) 를 이어 붙인 것 - [(원점, 축들), ...]
    (부품 것부터). GetPosition 이 부모 어셈블리 안의 자리를 주는 NX 에서 하위 어셈블리 안 부품을
    top 좌표로 옮길 때 쓴다. 못 읽으면 빈 목록.
    """
    chain, seen, current = [], set(), component
    while current is not None and id(current) not in seen and len(chain) < 20:
        seen.add(id(current))
        placement = placement_of(current)
        if placement is None:
            break
        chain.append(placement)
        current = get_attr(current, "Parent")
    return chain


def placed_triangles(item, triangles, stats=None):
    """
    삼각형이 top 좌표인지 부품 좌표인지 부품 상자로 보고, 부품 좌표면 top 으로 옮긴다.
    (0.9.7) 부품 자리 하나로 안 맞으면 부모 어셈블리들의 자리를 이어 붙여 본다 (하위 어셈블리 안
    부품).
    (0.9.9) 맞는지는 **상자 가운데** 로 본다 - 부품 상자는 꼭짓점으로 잡은 것이라 둥근 부품 (렌즈 ·
    볼트 · 스페이서) 은 삼각형이 상자 밖으로 반지름만큼 나온다. 0.9.7 · 0.9.8 은 상자를 조금만 넘어도
    못 맞춘 것으로 보고 그 바디를 뺐다 (둥근 부품 88 개). 삼각형 상자의 가운데가 부품 상자 가운데에서
    두 상자 중 큰 것의 대각선 반 안이면 제자리. 어느 자리로도 그 안에 안 들 때만 그 바디를 쓰지 않고
    stats["자리 못 맞춤"] 에 이름을 남긴다.
    """
    box = item.get("box")
    if not box or not triangles:
        return triangles
    step = max(1, len(triangles) // 700)
    points = [point for tri in triangles[::step] for point in tri]
    middle = tuple(0.5 * (box[k] + box[k + 3]) for k in range(3))
    span = math.sqrt(sum((box[k + 3] - box[k]) ** 2 for k in range(3)))

    def fit(found):
        """(상자 밖으로 나온 길이, 가운데가 어긋난 거리 / 큰 대각선)"""
        lows = [min(p[k] for p in found) for k in range(3)]
        highs = [max(p[k] for p in found) for k in range(3)]
        over = sum(max(0.0, box[k] - lows[k]) + max(0.0, highs[k] - box[k + 3])
                   for k in range(3))
        size = math.sqrt(sum((highs[k] - lows[k]) ** 2 for k in range(3)))
        apart = math.sqrt(sum((0.5 * (lows[k] + highs[k]) - middle[k]) ** 2 for k in range(3)))
        return over, apart / max(size, span, 1.0)

    best = fit(points) + (None,)
    if best[0] > 1.0:
        chain = item.get("_chain")
        if chain is None:
            chain = item["_chain"] = chained_placement(item.get("component"))
        for count in sorted(set([1, len(chain)])):
            if count < 1 or count > len(chain):
                continue
            steps = chain[:count]

            def moved(point, steps=steps):
                for origin, axes in steps:
                    point = tuple(origin[k] + sum(point[j] * axes[j][k] for j in range(3))
                                  for k in range(3))
                return point

            score = fit([moved(point) for point in points])
            if score[0] < best[0]:
                best = score + (moved,)
    if best[1] > 0.5:
        if stats is not None:
            names = stats.setdefault("자리 못 맞춤", [])
            if item.get("name") not in names:
                names.append(item.get("name"))
        return []
    if best[2] is None:
        return triangles
    return [tuple(best[2](point) for point in tri) for tri in triangles]


def design_triangles(items, config):
    """
    설계 부품 바디를 삼각형으로 (UF Facet). (3.20) nx_radiation_groups.py 가 공기 공간
    (External / Internal) 을 **설계 형상으로** 나누는 데 쓴다 - FEM 은 중립면 · 안쪽 면으로
    메시를 만들어 3D 에서 맞닿은 부품 사이에 틈 (샛길) 이 생기므로. {"triangles": [(a, b, c, 부품 번호)], "parts": [이름],
    "stats": {...}}. UF Facet 을 못 쓰면 triangles 가 빈 목록이고 이유는 stats["오류"].
    """
    stats = {}
    session = UF_HOLDER["session"] or uf_session()
    facet = get_attr(session, "Facet") if session is not None else None
    if facet is None or not callable(get_attr(facet, "FacetSolid")):
        stats["오류"] = "UF Facet 이 없음"
        return {"triangles": [], "parts": [], "stats": stats}
    params = facet_parameters(facet, float(config.get("design_facet_tolerance", 0.2)),
                              math.radians(float(config.get("design_facet_angle",
                                                            15.0))))
    limit = int(config.get("design_facet_limit", 3000000))
    triangles, parts, categories = [], [], []
    for item in items:
        if item.get("category") == "superseded" or not item.get("bodies"):
            continue
        owner = len(parts)
        made = 0
        for body in item["bodies"]:
            found = facet_body(facet, body, params, limit - len(triangles), stats)
            if not found:
                continue
            found = placed_triangles(item, found, stats)
            if not found:
                continue
            # 바깥을 보게: 닫힌 바디의 부호 있는 부피가 음수면 삼각형이 안을 보는 것
            volume = sum(a[0] * (b[1] * c[2] - b[2] * c[1])
                         + a[1] * (b[2] * c[0] - b[0] * c[2])
                         + a[2] * (b[0] * c[1] - b[1] * c[0]) for a, b, c in found)
            if volume < 0:
                found = [(a, c, b) for a, b, c in found]
                stats["뒤집음"] = stats.get("뒤집음", 0) + 1
            triangles.extend(tri + (owner,) for tri in found)
            made += len(found)
        if made:
            parts.append(item["name"])
            # (0.9.8) 부품 종류 (bolt · hardware · structure · shim · absent) - 복사 그룹이 볼트 ·
            # 와셔 밑 면을 맞닿음으로 빼지 않게
            categories.append(item.get("category") or "")
            stats["부품"] = stats.get("부품", 0) + 1
        if len(triangles) >= limit:
            stats["한도"] = limit
            break
    return {"triangles": triangles, "parts": parts, "categories": categories, "stats": stats}


# --------------------------------------------------------------------------
# 설계 접촉면 - 서로 맞닿은 두 부품의 면 (Radiation 그룹에서 뺄 곳)
# --------------------------------------------------------------------------
#: 설계 접촉면 파일 (nx_radiation_groups.py 가 읽는다)
CONTACTS_FILENAME = "nx_bolt_scan_contacts.csv"


def plane_direction(normal):
    """평면의 방향을 한쪽으로 (가장 큰 성분이 +) - 마주 보는 두 면이 같은 방향이 된다."""
    axis = max(range(3), key=lambda k: abs(normal[k]))
    sign = 1.0 if normal[axis] > 0 else -1.0
    return tuple(sign * value for value in normal)


def round_records(item):
    """원으로만 둘린 평면(둥근 보스 윗면 · 링)을 면 기록처럼. 평면 방향을 모르면 뺀다."""
    records = []
    for record in item.get("round_faces") or []:
        circles = record["circles"]
        _, ring, middle = max(circles, key=lambda circle: circle[1])
        normal = ARC_PLANES.get(arc_plane_key(middle, ring))
        if normal is None:
            continue
        heights = [sum((circle[2][k] - middle[k]) * normal[k] for k in range(3))
                   for circle in circles]
        if max(heights) - min(heights) > 0.05:
            continue                        # 원통 (구멍 벽)
        records.append({"face": record["face"], "origin": middle,
                        "normal": normal, "points": [],
                        "box": tuple(middle[k] - ring for k in range(3))
                        + tuple(middle[k] + ring for k in range(3))})
    return records


def patch_rows(faces, left, bottom, cell, columns, count):
    """
    면들(선분 목록)의 합집합을 직사각형 격자의 줄마다 '안' 구간으로.
    줄 i 는 y = bottom + (i + 0.5) * cell, 구간은 left 에서 잰 x.
    """
    right = left + columns * cell
    top = bottom + count * cell
    rows = [[] for _ in range(count)]
    for segments in faces:
        near = [segment for segment in segments
                if min(segment[0][1], segment[1][1]) <= top
                and max(segment[0][1], segment[1][1]) >= bottom]
        if not near:
            continue
        for index in range(count):
            xs = line_crossings(near, bottom + (index + 0.5) * cell)
            for low, high in zip(xs[0::2], xs[1::2]):
                low, high = max(low, left), min(high, right)
                if high > low:
                    rows[index].append((low - left, high - left))
    return [merge_intervals(row, 1e-9) for row in rows]


def segments_box(faces):
    """선분 목록들의 (x0, y0, x1, y1). 없으면 None."""
    xs = [point[0] for segments in faces for segment in segments
          for point in segment]
    ys = [point[1] for segments in faces for segment in segments
          for point in segment]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def part_side(item, point, normal):
    """
    부품이 평면(점 point, 법선 normal)의 어느 쪽에 있는가: -1 / +1, 모르면 0.
    점 포함 검사를 쓸 수 있으면 평면 바로 아래 · 위의 점으로, 아니면 꼭짓점의 높이로.
    """
    if CONTAIN.get("route") is not None and CONTAIN.get("mode"):
        below = inside_part(item, tuple(point[k] - 0.05 * normal[k]
                                        for k in range(3)))
        above = inside_part(item, tuple(point[k] + 0.05 * normal[k]
                                        for k in range(3)))
        if below is True and above is False:
            return -1
        if above is True and below is False:
            return 1
    plane = sum(point[k] * normal[k] for k in range(3))
    heights = [sum(p[k] * normal[k] for k in range(3)) - plane
               for points in item.get("face_points") or [] for p in points]
    if heights:
        if max(heights) <= 0.05:
            return -1
        if min(heights) >= -0.05:
            return 1
    return 0


def design_contacts(parts, config):
    """
    설계 모델에서 **서로 맞닿은 두 부품의 면** - 같은 평면 위의 두 부품 면이 겹친 곳.

    맞닿은 면은 view factor 가 생기지 않고 복사 열교환도 없다. nx_radiation_groups.py
    가 이 영역을 향한 요소 면을 Radiation 그룹에서 뺀다.

      - 다른 부품의 평면 두 개가 나란하고 같은 높이(contact_plane_tolerance 안)이며
        경계상자가 겹친다.
      - 두 면(부품마다 그 평면의 면들 합집합)의 윤곽이 겹친 곳을 격자 줄로.
      - 두 부품이 평면의 **양쪽**에 있어야 한다. 같은 쪽이면 맞닿은 게 아니라
        겹쳐 있는 것 (구버전 · 사본) - 뺀다.
      - 사방이 막힌 작은 빈 곳(볼트 · 핀 구멍, contact_fill_holes mm 이하)은 메운다.
        FEM 은 구멍을 메웠고, 그 자리는 볼트가 채운다.
      - contact_min_area(mm²) 보다 작은 곳은 버린다.
      - (2.8) 원통 면끼리 맞닿은 곳도 (cylinder_contacts) - "shape": "cylinder" 로 뒤에 붙는다.

    [{"first", "second", "sides", "thickness", "origin", "normal", "u", "cell",
      "columns", "rows", "area", "gap"}]. origin 은 격자의 왼쪽 아래 (두 면 가운데
    높이). first 가 법선의 - 쪽, second 가 + 쪽 (알 때). thickness 는 부품마다 맞닿은
    면에서 맞은편 면까지 (모르면 None).
    """
    tolerance = float(config.get("contact_plane_tolerance", 0.1))
    minimum = float(config.get("contact_min_area", 1.0))
    pieces = int(config.get("outline_edge_pieces", 12))
    base_cell = max(0.05, float(config.get("contact_cell", 0.5)))
    most_rows = max(10, int(config.get("contact_max_rows", 1000)))
    fill = float(config.get("contact_fill_holes", 12.0))
    tally = config.setdefault("_contact_tally", {})

    # 원통 면끼리 맞닿은 곳 (2.8). 꼭짓점이 한 평면 위라 평면으로 읽힌 원통 면 (반쪽
    # 원통) 은 아래 평면 접촉에서 뺀다.
    curved, skip = [], set()
    if config.get("cylinder_contacts", True):
        curved, skip = cylinder_contacts(parts, config, tally)

    buckets = {}
    for owner, item in enumerate(parts):
        for record in list(item.get("faces") or []) + round_records(item):
            if id(record.get("face")) in skip:
                continue
            direction = plane_direction(record["normal"])
            height = sum(record["origin"][k] * direction[k] for k in range(3))
            key = tuple(int(round(value * 50.0)) for value in direction)
            buckets.setdefault(key, []).append(
                (height, owner, record, direction))

    found = []
    for entries in buckets.values():
        if len(set(entry[1] for entry in entries)) < 2:
            continue
        entries.sort(key=lambda entry: entry[0])
        clusters, current = [], [entries[0]]
        for entry in entries[1:]:
            if entry[0] - current[-1][0] <= tolerance:
                current.append(entry)
            else:
                clusters.append(current)
                current = [entry]
        clusters.append(current)
        for cluster in clusters:
            if len(set(entry[1] for entry in cluster)) < 2:
                continue
            # 경계상자가 겹치는 다른 부품의 면 짝 (x 로 정렬해 훑는다)
            cluster.sort(key=lambda entry: entry[2]["box"][0])
            pairs = {}
            for i, one in enumerate(cluster):
                box = one[2]["box"]
                for other in cluster[i + 1:]:
                    second = other[2]["box"]
                    if second[0] > box[3] + tolerance:
                        break
                    # 무리는 높이가 tolerance 씩 이어진 사슬이라 끝과 끝은 멀 수 있다 - 짝은
                    # 두 면의 높이 차가 tolerance 안일 때만 (2.9)
                    if abs(other[0] - one[0]) > tolerance:
                        continue
                    if other[1] == one[1] or any(
                            second[k] > box[k + 3] + tolerance
                            or second[k + 3] < box[k] - tolerance
                            for k in (1, 2)):
                        continue
                    first, last = (one, other) if one[1] < other[1] \
                        else (other, one)
                    sets = pairs.setdefault((first[1], last[1]), ({}, {}))
                    sets[0][id(first[2])] = first
                    sets[1][id(last[2])] = last
            for (a, b), (mine, theirs) in pairs.items():
                patch = contact_patch(parts[a], parts[b], list(mine.values()),
                                      list(theirs.values()), pieces, base_cell,
                                      most_rows, fill, minimum, tally)
                if patch is not None:
                    found.append(patch)
    # (3.12) 맞닿음은 아니지만 조금 떨어져 마주 본 면 (contact_plane_tolerance 너머
    # contact_near_gap 안) - 체결면인데 설계에서 패드 · 와셔 · 공차만큼 떨어진 곳. 본딩은 하지
    # 않고 (본드 조인트 · Coupling 아님) 창과 접촉면 파일 (near = 1) 에만 - Radiation 이
    # design_near_gap 안의 것을 맞닿음처럼 뺀다.
    config["_near_contacts"] = near_contacts(parts, config, buckets, tolerance, pieces,
                                             base_cell, most_rows, fill, minimum)
    # TEC 의 양면 (2.9) - 설계에서 본드 두께만큼 떨어져 있어도 마주 보는 구조 부품과
    config["_tec"] = []
    if config.get("tec_joints", True):
        tec, config["_tec"] = tec_contacts(parts, found + curved, config, tally, pieces,
                                           base_cell, most_rows, fill, minimum, skip)
        found.extend(tec)
    return found + curved


def near_contacts(parts, config, buckets, tolerance, pieces, base_cell, most_rows, fill,
                  minimum):
    """
    (3.12) 두 부품의 나란한 평면 면이 tolerance 보다 멀고 contact_near_gap (mm) 안에서 서로
    마주 보는 곳 (부품이 평면의 양쪽). 맞닿음 (design_contacts) 과 같은 꼴 + "near": True.
    볼트와 상관없다 - 설계에서 맞닿은 면을 찾는 것은 형상뿐이다.
    """
    near = float(config.get("contact_near_gap", 2.0) or 0.0)
    if near <= tolerance:
        return []
    tally = config.setdefault("_near_tally", {})
    pairs = {}
    for entries in buckets.values():
        if len(set(entry[1] for entry in entries)) < 2:
            continue
        ordered = sorted(entries, key=lambda entry: entry[0])
        for i, one in enumerate(ordered):
            box = one[2]["box"]
            for other in ordered[i + 1:]:
                step = other[0] - one[0]
                if step > near:
                    break
                if step <= tolerance or other[1] == one[1]:
                    continue
                second = other[2]["box"]
                if any(second[k] > box[k + 3] + near or second[k + 3] < box[k] - near
                       for k in range(3)):
                    continue
                first, last = (one, other) if one[1] < other[1] else (other, one)
                sets = pairs.setdefault((first[1], last[1], round(step, 2)), ({}, {}))
                sets[0][id(first[2])] = first
                sets[1][id(last[2])] = last
    found = []
    for (a, b, _), (mine, theirs) in sorted(pairs.items()):
        patch = contact_patch(parts[a], parts[b], list(mine.values()), list(theirs.values()),
                              pieces, base_cell, most_rows, fill, minimum, tally)
        if patch is not None and patch["sides"][0] and patch["sides"][1] and \
                patch["sides"][0] != patch["sides"][1]:
            patch["near"] = True
            found.append(patch)
    return found


# --------------------------------------------------------------------------
# TEC (2.9) - 열전소자는 양면 (Hot Side · Cold Side) 이 구조물에 본드로 붙는다
# --------------------------------------------------------------------------
def is_tec(item, config):
    """이름 (FEM 이름 · 설계 이름) 에 tec_names 의 낱말이 있는 부품 (앞뒤가 글자가 아님)."""
    words = config.get("tec_names", ["TEC"])
    if isinstance(words, str):
        words = [words]
    for text in (item.get("name"), item.get("design_name")):
        for word in words or []:
            if word and re.search(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(word),
                                  "%s" % (text or ""), re.I):
                return True
    return False


def signed_direction_text(direction):
    """방향을 부호와 함께 짧게 (+Z, -X ... 축과 나란하지 않으면 성분)."""
    for k, name in enumerate("XYZ"):
        if abs(abs(direction[k]) - 1.0) < 1e-3:
            return ("+" if direction[k] > 0 else "-") + name
    return "(%.2f,%.2f,%.2f)" % tuple(direction)


def tec_faces(item):
    """
    TEC 의 두 면: 면적이 가장 큰 방향의 맨 아래 · 맨 위 평면들.
    [(높이, 바깥 방향 부호 -1/+1, [면 기록])], 방향. 못 찾으면 ([], None).
    """
    groups = {}
    for record in item.get("faces") or []:
        direction = plane_direction(record["normal"])
        key = tuple(int(round(value * 50.0)) for value in direction)
        u, v = outline_basis(direction)
        points = record.get("points") or []
        if len(points) < 3:
            continue
        xs = [sum(p[k] * u[k] for k in range(3)) for p in points]
        ys = [sum(p[k] * v[k] for k in range(3)) for p in points]
        entry = groups.setdefault(key, [direction, 0.0, []])
        entry[1] += (max(xs) - min(xs)) * (max(ys) - min(ys))
        entry[2].append(record)
    if not groups:
        return [], None
    direction, _, records = max(groups.values(), key=lambda entry: entry[1])
    heights = [(sum(record["origin"][k] * direction[k] for k in range(3)), record)
               for record in records]
    low = min(height for height, _ in heights)
    high = max(height for height, _ in heights)
    if high - low < 0.05:
        return [], None
    return [(low, -1, [record for height, record in heights if height - low <= 0.05]),
            (high, 1, [record for height, record in heights
                       if high - height <= 0.05])], direction


def tec_contacts(parts, found, config, tally, pieces, base_cell, most_rows, fill,
                 minimum, skip=()):
    """
    TEC 부품마다 두 면 (Hot Side · Cold Side) 을 마주 보는 구조 부품 면과 본딩.

      - TEC 의 두 면 = 면적이 가장 큰 방향의 맨 아래 · 맨 위 평면.
      - 면마다 바깥쪽으로 tec_max_gap (mm) 안에 나란히 마주 보는 다른 부품 면 중 **가장
        가까운** 것 (그보다 contact_plane_tolerance 이상 먼 것은 그 뒤에 가린 것) 과 윤곽이
        겹친 곳. 설계에서 떨어져 있어도 (본드 두께만큼 틈) 맞닿은 것으로 본다.
      - 그 면이 이미 설계 접촉면이면 (틈 없이 맞닿음) 그대로 둔다.
    (새 접촉면들, 보고 [{"name", "sides": [{"direction", "partners", "gap", "area",
    "how", "nearest"}]}]).
    """
    tolerance = float(config.get("contact_plane_tolerance", 0.1))
    reach = float(config.get("tec_max_gap", 2.0))
    look = max(20.0, 5.0 * reach)           # 보고용 - 한도 밖 가장 가까운 면까지
    added, report = [], []
    for owner, item in enumerate(parts):
        if not is_tec(item, config):
            continue
        sides, direction = tec_faces(item)
        entry = {"name": item["name"], "sides": []}
        report.append(entry)
        if direction is None:
            entry["why"] = "두 면을 못 찾음 (평면이 한 높이뿐)"
            continue
        for height, sign, records in sides:
            outward = tuple(sign * value for value in direction)
            side = {"direction": outward, "partners": [], "gap": None, "area": 0.0,
                    "how": None, "nearest": None}
            entry["sides"].append(side)
            lows = [min(record["box"][k] for record in records) for k in range(3)]
            highs = [max(record["box"][k + 3] for record in records) for k in range(3)]
            # 이미 설계 접촉면 (틈 없이 맞닿음) 이 이 면에 있는가
            known = [patch for patch in found
                     if item["name"] in (patch["first"], patch["second"])
                     and patch.get("shape") != "cylinder"
                     and abs(sum(patch["normal"][k] * direction[k]
                                 for k in range(3))) > 0.999
                     and abs(sum(patch["origin"][k] * direction[k] for k in range(3))
                             - height) <= reach]
            if known:
                side["how"] = "설계 접촉"
                side["partners"] = sorted(set(
                    patch["second"] if patch["first"] == item["name"] else patch["first"]
                    for patch in known))
                side["gap"] = max(patch.get("gap") or 0.0 for patch in known)
                side["area"] = sum(patch["area"] for patch in known)
                continue
            candidates = {}
            for other_owner, other in enumerate(parts):
                if other_owner == owner:
                    continue
                for record in list(other.get("faces") or []) + round_records(other):
                    if id(record.get("face")) in skip:
                        continue
                    normal = plane_direction(record["normal"])
                    if sum(normal[k] * direction[k] for k in range(3)) < 0.999:
                        continue
                    box = record["box"]
                    if any(box[k] > highs[k] + look or box[k + 3] < lows[k] - look
                           for k in range(3)):
                        continue
                    level = sum(record["origin"][k] * direction[k] for k in range(3))
                    gap = (level - height) * sign
                    if gap < -tolerance or gap > look:
                        continue
                    # 면이 TEC 면 위로 포개지는가 (면에 나란한 두 축의 상자)
                    u, v = outline_basis(direction)
                    spans = []
                    for axis in (u, v):
                        ours = [sum(point[k] * axis[k] for k in range(3))
                                for one in records for point in one["points"]]
                        theirs = [sum(point[k] * axis[k] for k in range(3))
                                  for point in (record.get("points") or [])] or \
                            [sum(record["origin"][k] * axis[k] for k in range(3))]
                        spans.append(min(max(ours), max(theirs)) -
                                     max(min(ours), min(theirs)))
                    if record.get("points") and min(spans) <= 0.0:
                        continue
                    candidates.setdefault(other_owner, []).append((gap, level, record))
            if not candidates:
                continue
            nearest = min(min(gap for gap, _, _ in values)
                          for values in candidates.values())
            if nearest > reach:
                closest = min(candidates, key=lambda key: min(
                    gap for gap, _, _ in candidates[key]))
                side["nearest"] = (parts[closest]["name"], nearest)
                continue
            mine = [(height, owner, record, direction) for record in records]
            for other_owner in sorted(candidates):
                values = candidates[other_owner]
                closest = min(gap for gap, _, _ in values)
                if closest > nearest + tolerance:
                    continue                    # 더 가까운 면 뒤에 가림
                theirs = [(level, other_owner, record, direction)
                          for gap, level, record in values
                          if gap <= closest + tolerance]
                patch = contact_patch(item, parts[other_owner], mine, theirs, pieces,
                                      base_cell, most_rows, fill, minimum, tally)
                if patch is None:
                    continue
                patch["tec"] = item["name"]
                added.append(patch)
                side["how"] = "TEC"
                side["partners"].append(parts[other_owner]["name"])
                side["gap"] = max(side["gap"] or 0.0, patch["gap"])
                side["area"] += patch["area"]
            if side["how"] is None:
                side["nearest"] = (parts[min(candidates, key=lambda key: min(
                    gap for gap, _, _ in candidates[key]))]["name"], nearest)
    if added:
        tally["TEC 면"] = tally.get("TEC 면", 0) + len(added)
    return added, report


def contact_patch(first, second, mine, theirs, pieces, base_cell, most_rows,
                  fill, minimum, tally):
    """두 부품의 같은 평면 면들이 겹친 곳 하나 (design_contacts). 없으면 None."""
    direction = mine[0][3]
    origin = mine[0][2]["origin"]
    u, v = outline_basis(direction)
    sides = []
    for item, entries in ((first, mine), (second, theirs)):
        sides.append([flat_segments(face_outline(entry[2], item, pieces),
                                    origin, u, v) for entry in entries])
        sides[-1] = [segments for segments in sides[-1] if segments]
    boxes = [segments_box(faces) for faces in sides]
    if boxes[0] is None or boxes[1] is None:
        tally["윤곽 못 읽음"] = tally.get("윤곽 못 읽음", 0) + 1
        return None
    left, bottom = max(boxes[0][0], boxes[1][0]), max(boxes[0][1], boxes[1][1])
    right, top = min(boxes[0][2], boxes[1][2]), min(boxes[0][3], boxes[1][3])
    if right - left <= 1e-6 or top - bottom <= 1e-6:
        return None
    cell = max(base_cell, max(right - left, top - bottom) / float(most_rows))
    columns = max(1, int(math.ceil((right - left) / cell)))
    count = max(1, int(math.ceil((top - bottom) / cell)))
    rows = intersect_rows(
        patch_rows(sides[0], left, bottom, cell, columns, count),
        patch_rows(sides[1], left, bottom, cell, columns, count))
    if rows_area(rows, cell) < minimum:
        return None
    rows, holes = fill_small_holes(rows, None, cell, fill, left=0.0,
                                   columns=columns)
    area = rows_area(rows, cell)
    # 두 면 가운데 높이의 격자 왼쪽 아래
    heights = [sum(entry[2]["origin"][k] * direction[k] for k in range(3))
               for entry in mine + theirs]
    low = [sum(entry[2]["origin"][k] * direction[k] for k in range(3))
           for entry in mine]
    high = [sum(entry[2]["origin"][k] * direction[k] for k in range(3))
            for entry in theirs]
    middle = (sum(heights) / len(heights)) - \
        sum(origin[k] * direction[k] for k in range(3))
    corner = tuple(origin[k] + left * u[k] + bottom * v[k] + middle * direction[k]
                   for k in range(3))
    # 겹친 곳 안의 점 몇 개 (줄의 10 · 30 · 50 · 70 · 90% 에서 가장 긴 구간의 가운데)
    filled = [index for index, row in enumerate(rows) if row]
    samples = []
    for index in sorted(set(filled[int(share * (len(filled) - 1))]
                            for share in (0.1, 0.3, 0.5, 0.7, 0.9))):
        start, end = max(rows[index], key=lambda piece: piece[1] - piece[0])
        x, y = (start + end) / 2.0, (index + 0.5) * cell
        samples.append(tuple(corner[k] + x * u[k] + y * v[k] for k in range(3)))

    def on_plane(point, heights_of):
        """점을 그 부품 면의 높이로 옮긴다."""
        shift = sum(heights_of) / len(heights_of) - \
            sum(point[k] * direction[k] for k in range(3))
        return tuple(point[k] + shift * direction[k] for k in range(3))

    # 부품이 평면의 어느 쪽인가 - 겹친 곳 가운데의 점에서
    middle_point = samples[len(samples) // 2]
    names = [first["name"], second["name"]]
    placed = [part_side(first, on_plane(middle_point, low), direction),
              part_side(second, on_plane(middle_point, high), direction)]
    if placed[0] and placed[0] == placed[1]:
        tally["같은 쪽 (겹침)"] = tally.get("같은 쪽 (겹침)", 0) + 1
        return None
    # 부품 두께 (맞닿은 면에서 부품 안쪽으로 맞은편 면까지, 점들 중 가장 큰 값).
    # nx_radiation_groups.py 가 이 두께 안의 요소(그 부품의 중립면)만 뺀다.
    thickness = []
    for item, heights_of, side in ((first, low, placed[0]),
                                   (second, high, placed[1])):
        if not side:
            thickness.append(None)
            continue
        inward = tuple(side * value for value in direction)
        found = [part_thickness(item, on_plane(point, heights_of), inward, pieces)
                 for point in samples]
        found = [value for value in found if value is not None]
        thickness.append(max(found) if found else None)
    if placed[0] == 1 or placed[1] == -1:
        names.reverse()
        placed.reverse()
        thickness.reverse()
    tally["접촉"] = tally.get("접촉", 0) + 1
    if holes:
        tally["구멍 메움"] = tally.get("구멍 메움", 0) + holes
    return {"first": names[0], "second": names[1], "sides": placed,
            "thickness": thickness,
            "origin": corner, "normal": direction, "u": u, "cell": cell,
            "columns": columns, "rows": rows, "area": area,
            "gap": abs(sum(high) / len(high) - sum(low) / len(low))}


# --------------------------------------------------------------------------
# 원통 접촉면 (2.8) - 축과 반지름이 같은 두 부품의 원통 면이 겹친 곳
# --------------------------------------------------------------------------
#: 원통 면을 어떻게 읽었는지 센다 (결과 파일의 설계 접촉면 줄)
CYLINDER_STATS = {}


def vdot(first, second):
    return sum(first[k] * second[k] for k in range(3))


def vcross(first, second):
    return (first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0])


def vunit(vector):
    length = math.sqrt(vdot(vector, vector))
    return tuple(value / length for value in vector) if length > 1e-12 else None


def edge_vertices(edge):
    """모서리의 꼭짓점들 (top 좌표)."""
    fn = get_attr(edge, "GetVertices")
    ok, found = call(fn) if callable(fn) else (False, None)
    points = []
    for vertex in (found or []) if ok else []:
        point = (get_attr(vertex, "X"), get_attr(vertex, "Y"), get_attr(vertex, "Z"))
        if None not in point:
            points.append(tuple(float(value) for value in point))
    return points


def placed_arc(item, vertices, radius, center):
    """
    원호의 중심이 꼭짓점과 같은 좌표계인지 (꼭짓점이 중심에서 반지름만큼) 보고, 부품
    좌표로 나왔으면 부품 자리로 옮긴다. (중심, 옮긴 축들 또는 None). 안 맞으면 None.
    """
    tolerance = max(0.05, 0.02 * radius)

    def fits(middle):
        return all(abs(math.sqrt(sum((vertex[k] - middle[k]) ** 2 for k in range(3)))
                       - radius) <= tolerance for vertex in vertices)

    if fits(center):
        return center, None
    placement = item.get("_placement")
    if placement is None:
        placement = item["_placement"] = placement_of(item.get("component")) or ()
    if placement:
        origin, axes = placement
        moved = tuple(origin[k] + sum(center[j] * axes[j][k] for j in range(3))
                      for k in range(3))
        if fits(moved):
            return moved, axes
    return None


def face_cylinder(item, face, pieces, tolerance):
    """
    면이 원통 (한 바퀴 또는 일부) 이면 {"face", "axis", "base", "radius", "full", "lines",
    "points", "box"}, 아니면 None. 이유도 돌려준다 ((기록, 이유)).

    원통의 모서리 중 원 · 원호 (UF_EVAL) 는 모두 반지름이 같고 중심이 한 축 위에 있다.
      - 축: 서로 다른 중심 둘을 잇는 방향, 중심이 하나면 원호 평면의 법선.
      - 모서리를 점으로 찍어 모두 축에서 반지름만큼 떨어졌는지 확인한다 (원뿔 · 구 ·
        자유곡면은 여기서 빠진다).
      - 닫힌 원 모서리가 있으면 한 바퀴 (구멍 벽 · 핀). 아니면 일부 (반쪽 원통 · 곡면 판).
    base 는 축 위에서 원점에 가장 가까운 점 - 같은 축의 원통은 base 가 같다.
    """
    fn = get_attr(face, "GetEdges")
    ok, edges = call(fn) if callable(fn) else (False, None)
    if not ok or not edges:
        return None, "모서리 못 읽음"
    arcs, others = [], []
    for edge in edges:
        vertices = edge_vertices(edge)
        radius, center = arc_center(edge)
        if radius in (None, "not_arc") or center is None:
            others.append(edge)
            continue
        normal = ARC_PLANES.get(arc_plane_key(center, radius))
        placed = placed_arc(item, unique_points(vertices), radius, center)
        if placed is None:
            return None, "원호 중심이 꼭짓점과 안 맞음"
        center, axes = placed
        if normal is not None and axes is not None:
            normal = tuple(sum(normal[j] * axes[j][k] for j in range(3))
                           for k in range(3))
        arcs.append({"edge": edge, "radius": radius, "center": center,
                     "normal": normal,
                     "closed": len(unique_points(vertices)) <= 1})
    if not arcs:
        return None, "원호 없음"
    radius = arcs[0]["radius"]
    if any(abs(arc["radius"] - radius) > tolerance for arc in arcs):
        return None, "반지름이 다른 원호 (원뿔 · 회전면)"
    centers = []
    for arc in arcs:
        if all(math.sqrt(sum((arc["center"][k] - other[k]) ** 2 for k in range(3)))
               > tolerance for other in centers):
            centers.append(arc["center"])
    axis = None
    if len(centers) >= 2:
        first, second = max(((one, two) for one in centers for two in centers),
                            key=lambda pair: sum((pair[0][k] - pair[1][k]) ** 2
                                                 for k in range(3)))
        axis = vunit(tuple(second[k] - first[k] for k in range(3)))
    else:
        normals = [arc["normal"] for arc in arcs if arc["normal"] is not None]
        axis = vunit(normals[0]) if normals else None
    if axis is None:
        return None, "축 모름 (원호 하나 · 원호 평면 모름)"
    if any(arc["normal"] is not None and abs(vdot(arc["normal"], axis)) < 0.999
           for arc in arcs):
        return None, "원호가 축에 수직이 아님"
    axis = plane_direction(axis)
    anchor = centers[0]
    along = vdot(anchor, axis)
    base = tuple(anchor[k] - along * axis[k] for k in range(3))

    def off_axis(point):
        offset = tuple(point[k] - base[k] for k in range(3))
        height = vdot(offset, axis)
        return math.sqrt(max(0.0, vdot(offset, offset) - height * height))

    if any(off_axis(center) > tolerance for center in centers):
        return None, "중심이 한 축 위가 아님"
    full = any(arc["closed"] for arc in arcs)
    lines, points = [], list(centers)
    sampled = list(others) + ([] if full else [arc["edge"] for arc in arcs])
    arc_edges = set(id(arc["edge"]) for arc in arcs)
    for edge in sampled:
        line = edge_outline(edge, item, pieces)
        # 원호를 양 끝 점으로만 찍으면 원호가 어느 쪽으로 도는지 모른다
        if not line or (id(edge) in arc_edges and len(unique_points(line)) < 3):
            return None, "모서리를 점으로 못 찍음"
        lines.append(line)
        points.extend(line)
    reach = max(tolerance, 0.01 * radius)
    if any(abs(off_axis(point) - radius) > reach for line in lines for point in line):
        return None, "점이 원통 위가 아님 (곡면)"
    heights = [vdot(tuple(point[k] - base[k] for k in range(3)), axis)
               for point in points]
    if max(heights) - min(heights) <= tolerance:
        return None, "높이 없음 (원판 · 링)"
    box = [min(point[k] for point in points) - (radius if full else 0.0)
           for k in range(3)] + \
        [max(point[k] for point in points) + (radius if full else 0.0)
         for k in range(3)]
    return {"face": face, "axis": axis, "base": base, "radius": radius,
            "full": full, "lines": None if full else lines, "points": points,
            "box": tuple(box)}, "원통"


def cylinder_faces(item, config):
    """
    부품의 원통 면들 (face_cylinder). 한 번만 읽는다. 후보는 planar_faces_of 가 모은
    curved_faces 중 면 종류가 평면이 아닌 것 (꼭짓점이 한 평면 위여도 - 반쪽 원통).
    """
    cached = item.get("_cylinders")
    if cached is not None:
        return cached
    tolerance = float(config.get("contact_plane_tolerance", 0.1))
    pieces = max(12, int(config.get("cylinder_edge_pieces", 36)))
    found = []
    for entry in item.get("curved_faces") or []:
        kind = entry["kind"]
        text = ("%s" % kind).lower() if kind is not None else ""
        if re.search(r"[a-z]", text):
            if "cylind" not in text:
                continue                # 이름이 읽히는 NX: 원통만
        elif kind is not None and kind in PLANAR_TYPES:
            continue                    # 평면 종류
        elif entry["planar"] and (kind is None or not PLANAR_TYPES):
            continue                    # 평면으로 맞고 종류도 모름 - 평면으로 둔다
        record, why = face_cylinder(item, entry["face"], pieces, tolerance)
        CYLINDER_STATS[why] = CYLINDER_STATS.get(why, 0) + 1
        if record is not None:
            found.append(record)
    item["_cylinders"] = found
    return found


def fine_outline(record, item, pieces):
    """면 윤곽을 촘촘히 (원을 pieces 조각으로) - 원통 가까이의 안팎 검사용."""
    cached = record.get("_fine_outline")
    if cached is not None and cached[0] >= pieces:
        return cached[1]
    fn = get_attr(record.get("face"), "GetEdges")
    ok, edges = call(fn) if callable(fn) else (False, None)
    lines = []
    for edge in (edges or []) if ok else []:
        line = edge_outline(edge, item, pieces)
        if len(line) >= 2:
            lines.append(line)
    record["_fine_outline"] = (pieces, lines)
    return lines


def ray_inside(item, point, direction, pieces, skip):
    """
    점이 부품 안인가 - 점에서 direction 양쪽으로 부품의 평면 (원판 · 링 포함) 을 몇 번
    지나는지 센다 (홀수면 안). 두 쪽이 다르면 (평면 아닌 면을 지남) None.
    skip: 평면으로 맞았지만 원통인 면 (id).
    """
    counts = [0, 0]
    for record in list(item.get("faces") or []) + round_records(item):
        if id(record.get("face")) in skip:
            continue
        normal = record["normal"]
        along = vdot(normal, direction)
        if abs(along) < 0.05:
            continue
        t = vdot(tuple(record["origin"][k] - point[k] for k in range(3)),
                 normal) / along
        if abs(t) < 1e-6:
            return None
        spot = tuple(point[k] + t * direction[k] for k in range(3))
        box = record["box"]
        if any(spot[k] < box[k] - 0.5 or spot[k] > box[k + 3] + 0.5
               for k in range(3)):
            continue
        u, v = outline_basis(normal)
        segments = flat_segments(fine_outline(record, item, pieces), spot, u, v)
        if segments and inside_segments(segments, 0.0, 0.0):
            counts[0 if t > 0 else 1] += 1
    if counts[0] % 2 != counts[1] % 2:
        return None
    return counts[0] % 2 == 1


def cylinder_side(item, point, radial, axis, radius, skip):
    """
    부품의 재료가 원통의 안쪽 (-1, 축 쪽 - 핀 · 축) 인가 바깥 (+1 - 구멍 벽) 인가. 모르면 0.
    원통 면 바로 안 · 밖의 점 (반지름 ± delta) 이 부품 안인지 - 점 포함 검사가 되면 그것으로,
    아니면 축 방향 광선이 부품의 평면을 지나는 횟수로.
    """
    delta = min(0.1, 0.25 * radius)
    inner = tuple(point[k] + (radius - delta) * radial[k] for k in range(3))
    outer = tuple(point[k] + (radius + delta) * radial[k] for k in range(3))
    answers = [None, None]
    if CONTAIN.get("route") is not None and CONTAIN.get("mode"):
        answers = [inside_part(item, inner), inside_part(item, outer)]
    if None in answers:
        # 원을 꺾은선으로 찍은 오차 (현의 처짐) 가 delta 의 반보다 작게
        pieces = int(min(360, max(12, math.ceil(4.5 * math.sqrt(radius / delta)))))
        answers = [ray_inside(item, inner, axis, pieces, skip),
                   ray_inside(item, outer, axis, pieces, skip)]
    if answers == [True, False]:
        return -1
    if answers == [False, True]:
        return 1
    return 0


def cylinder_rows(record, frame, bottom, cell, count):
    """
    원통 면 하나를 원통 격자 (x = 원둘레 길이 - 기준 u 에서 w 쪽으로, y = 축 높이 - bottom
    에서) 의 줄마다 '안' 구간으로. frame = (axis, u, w, base, radius).
    """
    axis, u, w, base, radius = frame
    circumference = 2.0 * math.pi * radius
    rows = [[] for _ in range(count)]

    def polar(point):
        offset = tuple(point[k] - base[k] for k in range(3))
        return (math.atan2(vdot(offset, w), vdot(offset, u)) % (2.0 * math.pi),
                vdot(offset, axis))

    def band(heights):
        low, high = min(heights), max(heights)
        for index in range(count):
            if low <= bottom + (index + 0.5) * cell <= high:
                rows[index].append((0.0, circumference))
        return rows

    if record["full"]:
        return band([polar(point)[1] for point in record["points"]])
    lines = [[polar(point) for point in line] for line in record["lines"]]
    angles = sorted(angle for line in lines for angle, _ in line)
    gap, after = max(((angles[(index + 1) % len(angles)] - angles[index])
                      % (2.0 * math.pi), angles[(index + 1) % len(angles)])
                     for index in range(len(angles)))
    if gap < math.radians(5.0):
        return band([height for line in lines for _, height in line])
    middle = after - gap / 2.0
    segments = []
    for line in lines:
        flat = [(radius * (((angle - middle) % (2.0 * math.pi)) - gap / 2.0), height)
                for angle, height in line]
        segments.extend(zip(flat, flat[1:]))
    span = radius * (2.0 * math.pi - gap)
    local = patch_rows([segments], 0.0, bottom, cell,
                       max(1, int(math.ceil(span / cell))), count)
    offset = radius * after
    for index, row in enumerate(local):
        for low, high in row:
            low, high = low + offset, high + offset
            while low >= circumference:
                low, high = low - circumference, high - circumference
            if high <= circumference:
                rows[index].append((low, high))
            else:
                rows[index].append((low, circumference))
                rows[index].append((0.0, high - circumference))
    return [merge_intervals(row, 1e-9) for row in rows]


def rotate_rows(rows, shift, circumference):
    """원통 격자의 구간을 x - shift 로 (한 바퀴 넘으면 감아서)."""
    result = []
    for row in rows:
        moved = []
        for low, high in row:
            low, high = low - shift, high - shift
            while low < 0.0:
                low, high = low + circumference, high + circumference
            if high <= circumference + 1e-9:
                moved.append((low, min(high, circumference)))
            else:
                moved.append((low, circumference))
                moved.append((0.0, high - circumference))
        result.append(merge_intervals(moved, 1e-9))
    return result


def cylinder_contacts(parts, config, tally):
    """
    **원통 면끼리 맞닿은 곳** (핀 · 부싱 · 축이 구멍에, 곡면 판이 원통 위에).

      - 다른 부품의 원통 면 둘이 같은 축 위 (축 거리 contact_plane_tolerance 안) 이고
        반지름이 같다 (contact_plane_tolerance 안).
      - 원통을 펼친 격자 (x = 원둘레 길이, y = 축 높이) 에서 두 부품의 면이 겹친 곳.
        넓이는 곡면 그대로 (2πR x 길이 의 일부).
      - 두 부품이 원통의 **양쪽** (하나는 안 - 핀, 하나는 밖 - 구멍) 이어야 한다. 같은 쪽이면
        겹쳐 있는 것 - 뺀다. 모르면 반지름이 작은 쪽을 안으로 (같으면 그대로 둔다).
      - contact_min_area 보다 작은 곳은 버린다. 작은 빈 곳은 평면처럼 메운다.

    평면 접촉면 (design_contacts) 과 같은 꼴 + "shape": "cylinder", "radius". origin 은
    축 위 격자 아래 끝, normal 은 축, u 는 x = 0 인 반지름 방향, sides 는 -1 안 · +1 밖.
    """
    tolerance = float(config.get("contact_plane_tolerance", 0.1))
    minimum = float(config.get("contact_min_area", 1.0))
    base_cell = max(0.05, float(config.get("contact_cell", 0.5)))
    most_rows = max(10, int(config.get("contact_max_rows", 1000)))
    fill = float(config.get("contact_fill_holes", 12.0))
    records = []
    for owner, item in enumerate(parts):
        for record in cylinder_faces(item, config):
            records.append((owner, record))
    skip = set(id(record["face"]) for _, record in records)
    if len({owner for owner, _ in records}) < 2:
        return [], skip
    # 같은 원통 찾기 - base (축 위 원점에 가장 가까운 점) 를 칸에 넣어 이웃 칸만 본다
    size = max(1.0, 4.0 * tolerance)
    grid = {}
    for index, (_, record) in enumerate(records):
        key = tuple(int(math.floor(value / size)) for value in record["base"])
        grid.setdefault(key, []).append(index)
    parent = list(range(len(records)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for index, (owner, record) in enumerate(records):
        key = tuple(int(math.floor(value / size)) for value in record["base"])
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for other in grid.get((key[0] + dx, key[1] + dy, key[2] + dz),
                                          ()):
                        if other <= index:
                            continue
                        second = records[other][1]
                        if abs(second["radius"] - record["radius"]) > tolerance or \
                                abs(vdot(second["axis"], record["axis"])) < 0.9999:
                            continue
                        offset = tuple(second["base"][k] - record["base"][k]
                                       for k in range(3))
                        along = vdot(offset, record["axis"])
                        if vdot(offset, offset) - along * along > tolerance ** 2:
                            continue
                        parent[root(other)] = root(index)
    clusters = {}
    for index, (owner, record) in enumerate(records):
        clusters.setdefault(root(index), {}).setdefault(owner, []).append(record)
    found = []
    for members in clusters.values():
        owners = sorted(members)
        for i, first in enumerate(owners):
            for second in owners[i + 1:]:
                patch = cylinder_patch(parts[first], parts[second], members[first],
                                       members[second], base_cell, most_rows, fill,
                                       minimum, skip, tally)
                if patch is not None:
                    found.append(patch)
    return found, skip


def cylinder_patch(first, second, mine, theirs, base_cell, most_rows, fill,
                   minimum, skip, tally):
    """두 부품의 같은 원통 면들이 겹친 곳 하나 (cylinder_contacts). 없으면 None."""
    axis = mine[0]["axis"]
    u, w = outline_basis(axis)
    base = mine[0]["base"]
    radii = [record["radius"] for record in mine], \
        [record["radius"] for record in theirs]
    radius = sum(radii[0] + radii[1]) / float(len(radii[0]) + len(radii[1]))
    circumference = 2.0 * math.pi * radius
    frame = (axis, u, w, base, radius)

    def heights(records):
        values = [vdot(tuple(point[k] - base[k] for k in range(3)), axis)
                  for record in records for point in record["points"]]
        return min(values), max(values)

    spans = [heights(mine), heights(theirs)]
    low, high = max(spans[0][0], spans[1][0]), min(spans[0][1], spans[1][1])
    if high - low <= 1e-6:
        return None
    cell = max(base_cell, max(circumference, high - low) / float(most_rows))
    count = max(1, int(math.ceil((high - low) / cell)))
    columns = max(1, int(math.ceil(circumference / cell)))
    sides = []
    for records in (mine, theirs):
        rows = [[] for _ in range(count)]
        for record in records:
            for index, row in enumerate(cylinder_rows(record, frame, low, cell, count)):
                rows[index].extend(row)
        sides.append([merge_intervals(row, 1e-9) for row in rows])
    rows = intersect_rows(sides[0], sides[1])
    if rows_area(rows, cell) < minimum:
        return None
    rows, holes = fill_small_holes(rows, None, cell, fill, left=0.0, columns=columns)
    # 한 바퀴를 다 돌지 않으면 가장 큰 빈 각도 다음부터 x = 0
    union = merge_intervals([piece for row in rows for piece in row], 1e-6)
    shift = 0.0
    if union and not (union[0][0] <= 1e-6 and union[-1][1] >= circumference - 1e-6
                      and len(union) == 1):
        gaps = [(union[0][0] + circumference - union[-1][1], union[0][0])]
        gaps += [(union[index + 1][0] - union[index][1], union[index + 1][0])
                 for index in range(len(union) - 1)]
        shift = max(gaps)[1]
        rows = rotate_rows(rows, shift, circumference)
    width = max([high_x for row in rows for _, high_x in row] or [0.0])
    area = rows_area(rows, cell)
    angle = shift / radius
    start = tuple(math.cos(angle) * u[k] + math.sin(angle) * w[k] for k in range(3))
    across = vcross(axis, start)
    origin = tuple(base[k] + low * axis[k] for k in range(3))
    # 부품이 원통의 안 · 밖 중 어디인가 - 겹친 곳 가운데 줄의 가장 긴 구간 가운데에서
    filled = [index for index, row in enumerate(rows) if row]
    index = filled[len(filled) // 2]
    start_x, end_x = max(rows[index], key=lambda piece: piece[1] - piece[0])
    theta = (start_x + end_x) / 2.0 / radius
    radial = tuple(math.cos(theta) * start[k] + math.sin(theta) * across[k]
                   for k in range(3))
    middle = tuple(origin[k] + (index + 0.5) * cell * axis[k] for k in range(3))
    names = [first["name"], second["name"]]
    placed = [cylinder_side(first, middle, radial, axis, radius, skip),
              cylinder_side(second, middle, radial, axis, radius, skip)]
    if placed[0] and placed[0] == placed[1]:
        tally["원통 같은 쪽 (겹침)"] = tally.get("원통 같은 쪽 (겹침)", 0) + 1
        return None
    if not placed[0] and not placed[1]:
        means = [sum(values) / len(values) for values in radii]
        if abs(means[0] - means[1]) > 0.002:
            placed = [-1, 1] if means[0] < means[1] else [1, -1]
        else:
            # (3.5) 안 (핀) · 밖 (구멍) 을 둘 다 모르고 반지름도 같다 - 한 나사 축 위의 같은
            # 구멍 둘일 수 있어 접촉으로 보지 않는다
            tally["원통 안 · 밖 모름 (뺌)"] = tally.get("원통 안 · 밖 모름 (뺌)", 0) + 1
            return None
    elif not placed[0] or not placed[1]:
        placed = [placed[0] or -placed[1], placed[1] or -placed[0]]
    if placed[0] == 1 or placed[1] == -1:
        names.reverse()
        placed.reverse()
    tally["원통 접촉"] = tally.get("원통 접촉", 0) + 1
    if holes:
        tally["구멍 메움"] = tally.get("구멍 메움", 0) + holes
    return {"shape": "cylinder", "first": names[0], "second": names[1],
            "sides": placed, "thickness": [None, None], "origin": origin,
            "normal": axis, "u": start, "radius": radius, "cell": cell,
            "columns": max(1, int(math.ceil(width / cell))), "rows": rows,
            "area": area,
            "gap": abs(sum(radii[0]) / len(radii[0]) - sum(radii[1]) / len(radii[1]))}


def cylinder_point(patch, x, y):
    """원통 접촉면 격자의 (x 원둘레 길이, y 축 높이) 를 원통 위의 점으로."""
    axis, start, radius = patch["normal"], patch["u"], patch["radius"]
    across = vcross(axis, start)
    theta = x / radius
    return tuple(patch["origin"][k] + y * axis[k] + radius * (
        math.cos(theta) * start[k] + math.sin(theta) * across[k]) for k in range(3))


def patch_center(patch):
    """설계 접촉면 격자의 무게중심 (3D). 원통이면 원통 위의 점."""
    direction, u, cell = patch["normal"], patch["u"], patch["cell"]
    v = (direction[1] * u[2] - direction[2] * u[1],
         direction[2] * u[0] - direction[0] * u[2],
         direction[0] * u[1] - direction[1] * u[0])
    total = sx = sy = 0.0
    for index, row in enumerate(patch["rows"]):
        for low, high in row:
            length = high - low
            total += length
            sx += length * (low + high) / 2.0
            sy += length * (index + 0.5) * cell
    if total <= 0:
        return tuple(patch["origin"])
    x, y = sx / total, sy / total
    if patch.get("shape") == "cylinder":
        return cylinder_point(patch, x, y)
    return tuple(patch["origin"][k] + x * u[k] + y * v[k] for k in range(3))


def bolt_crosses(bolt, patch, slack=2.0):
    """볼트 축이 설계 접촉면 (patch) 을 지나는가 - 축과 면이 만나는 점이 볼트 상자 안이고
    접촉 영역 안 (slack mm 넓혀 - 메운 볼트 구멍 둘레)."""
    point, direction, normal = bolt["point"], bolt["direction"], patch["normal"]
    along = sum(direction[k] * normal[k] for k in range(3))
    if patch.get("shape") == "cylinder":
        # 원통 접촉면: 볼트 축이 원통 축과 나란하고 원통 안을 지나며, 볼트가 접촉면의
        # 높이 구간에 걸친다 (볼트가 지나는 부싱 · 칼라)
        if abs(along) < 0.9:
            return False
        offset = tuple(point[k] - patch["origin"][k] for k in range(3))
        height = sum(offset[k] * normal[k] for k in range(3))
        if sum(value * value for value in offset) - height * height > \
                (patch["radius"] + slack) ** 2:
            return False
        box = bolt.get("box")
        if not box:
            return True
        span = segment_from_box(box, patch["origin"], normal, slack)
        return span[0] <= len(patch["rows"]) * patch["cell"] and span[1] >= 0.0
    if abs(along) < 0.5:
        return False
    origin = patch["origin"]
    t = sum((origin[k] - point[k]) * normal[k] for k in range(3)) / along
    spot = tuple(point[k] + t * direction[k] for k in range(3))
    box = bolt.get("box")
    if box and any(spot[k] < box[k] - slack or spot[k] > box[k + 3] + slack
                   for k in range(3)):
        return False
    u = patch["u"]
    v = (normal[1] * u[2] - normal[2] * u[1], normal[2] * u[0] - normal[0] * u[2],
         normal[0] * u[1] - normal[1] * u[0])
    offset = tuple(spot[k] - origin[k] for k in range(3))
    x = sum(offset[k] * u[k] for k in range(3))
    y = sum(offset[k] * v[k] for k in range(3))
    rows, cell = patch["rows"], patch["cell"]
    for index in range(max(0, int(math.floor((y - slack) / cell))),
                       min(len(rows) - 1, int(math.floor((y + slack) / cell))) + 1):
        for low, high in rows[index]:
            if low - slack <= x <= high + slack:
                return True
    return False


def bond_joints(joints, contacts, entries, config):
    """
    **본딩 조인트**: 설계에서 맞닿았는데 볼트로 조인 조인트가 없는 구조 부품 쌍.
    볼트로 조인 쌍 (같은 볼트 줄의 심 · 사이 부품 포함) 은 볼트 전도도 그대로. 볼트 축이
    지나는 접촉면 (조인트에서 뺀 커넥터 볼트 등) 도 본딩이 아니다.
    쌍마다 맞닿은 넓이 A (설계 접촉면 넓이의 합) 로 본드의 열저항 R = t / (k A),
    전도도 G = k A / t (W/K) - k = bond_conductivity (W/mK), t = bond_thickness (mm, 기본
    0.2 - FEM · 설계의 틈과 상관없이 모든 본딩에 같은 두께).
    [{"first", "second", "patches" (contacts 번호), "area" (mm²), "value", "note",
      "gap"}]
    """
    if not contacts or not config.get("bond_joints", True):
        return []
    category = dict((item["name"], item["category"]) for item in entries)
    bolted = set()
    for joint in joints.values():
        members = [joint["primary"], joint["secondary"]] + \
            list(joint.get("shims") or []) + list(joint.get("through") or [])
        for one in members:
            for two in members:
                if one != two:
                    bolted.add(frozenset((one, two)))
    conductivity = float(config.get("bond_conductivity", 0.29))
    thickness = float(config.get("bond_thickness", 0.2))
    minimum = float(config.get("bond_min_area", 1.0))
    bolts = [item for item in entries if item.get("category") == "bolt"
             and item.get("point") and item.get("direction")]
    pairs = {}
    for number, patch in enumerate(contacts):
        first, second = patch["first"], patch["second"]
        if category.get(first) != "structure" or category.get(second) != "structure":
            continue
        key = frozenset((first, second))
        if key in bolted or len(key) < 2:
            continue
        # 볼트 축이 이 접촉면을 지나면 볼트로 조인 곳 (커넥터 볼트처럼 조인트에서 뺀
        # 볼트도) - 본딩이 아니다
        if any(bolt_crosses(bolt, patch) for bolt in bolts):
            continue
        entry = pairs.setdefault(key, {"first": first, "second": second,
                                       "patches": [], "area": 0.0, "gap": 0.0,
                                       "curved": 0, "tec": 0, "depths": {}})
        entry["patches"].append(number)
        if patch.get("shape") == "cylinder":
            entry["curved"] += 1
        if patch.get("tec"):
            entry["tec"] += 1
        # 부품마다 맞닿은 면에서 맞은편 면까지 (두께) - 로그용
        for name, depth in zip((patch["first"], patch["second"]),
                               patch.get("thickness") or (None, None)):
            if depth is not None:
                entry["depths"][name] = max(entry["depths"].get(name, 0.0), depth)
        entry["area"] += patch["area"]
        entry["gap"] = max(entry["gap"], patch.get("gap") or 0.0)
    bonds = []
    for entry in sorted(pairs.values(), key=lambda entry: (entry["first"],
                                                           entry["second"])):
        if entry["area"] < minimum:
            continue
        # TEC 는 설계의 틈이 본드 두께일 수 있다 (tec_gap_as_thickness)
        bond = thickness
        if entry["tec"] and config.get("tec_gap_as_thickness", False) and \
                entry["gap"] > 1e-3:
            bond = entry["gap"]
        # W/K = (W/mK) x (mm² x 1e-6 m²/mm²) / (mm x 1e-3 m/mm)
        entry["value"] = (conductivity * entry["area"] * 1e-6 / (bond * 1e-3)
                          if bond > 0 else None)
        entry["note"] = ("본드 k %.3g W/mK x 넓이 %.1f mm2 / 두께 %.3g mm"
                         % (conductivity, entry["area"], bond)) + \
            (" (원통 접촉면 %d 곳)" % entry["curved"] if entry["curved"] else "") + \
            (" (TEC 면, 설계 틈 %.2f mm)" % entry["gap"] if entry["tec"] else "")
        entry["points"] = [patch_center(contacts[number])
                           for number in entry["patches"]]
        # (3.5) 접촉 위치 · 모양 - 창에서 설계 모델과 대조할 수 있게
        entry["places"] = sorted(
            ((contacts[number]["area"], point, contacts[number].get("shape") or "plane",
              contacts[number].get("radius"), contacts[number]["normal"])
             for number, point in zip(entry["patches"], entry["points"])),
            key=lambda place: -place[0])
        bonds.append(entry)
    return bonds


def part_thickness(item, point, inward, pieces):
    """
    점(부품의 맞닿은 면 위)에서 inward(부품 안쪽)로 같은 부품의 맞은편 평면까지 (mm).
    맞은편 면이 그 자리를 덮어야 한다 (윤곽 안). 못 찾으면 None.
    """
    best = None
    u, v = outline_basis(inward)
    for record in item.get("faces") or []:
        normal = record["normal"]
        along = sum(normal[k] * inward[k] for k in range(3))
        if abs(along) < 0.95:
            continue
        t = sum((record["origin"][k] - point[k]) * normal[k]
                for k in range(3)) / along
        if t <= 0.05 or (best is not None and t >= best):
            continue
        spot = tuple(point[k] + t * inward[k] for k in range(3))
        box = record["box"]
        if any(spot[k] < box[k] - 0.5 or spot[k] > box[k + 3] + 0.5
               for k in range(3)):
            continue
        segments = flat_segments(face_outline(record, item, pieces), spot, u, v)
        if segments and not inside_segments(segments, 0.0, 0.0):
            continue
        best = t
    return best


def axis_text(joint, bolt):
    """
    커플링 만들 때 쓸 볼트 하나의 축과 양 끝 부품 구간.
    "dx,dy,dz;primary 아래,위;secondary 아래,위" (볼트 점 기준 mm). 모르면 "".
    """
    direction = bolt.get("direction")
    slab = (joint.get("slabs") or {}).get(id(bolt)) or {}
    first, second = slab.get(joint["primary"]), slab.get(joint["secondary"])
    if direction is None or first is None or second is None:
        return ""
    text = "%.5f,%.5f,%.5f;%.3f,%.3f;%.3f,%.3f" % (
        tuple(direction) + tuple(first) + tuple(second))
    # 네 번째: 두 끝이 맞닿은 자리와 방향 "위치,방향,위치,방향" (-1 아래, +1 위)
    levels = (joint.get("levels") or {}).get(id(bolt)) or {}
    ends = [levels.get(joint["primary"]), levels.get(joint["secondary"])]
    if ends[0] and ends[1]:
        text += ";%.3f,%d,%.3f,%d" % (ends[0][0], ends[0][1], ends[1][0],
                                       ends[1][1])
    return text


def joint_size(joint):
    """조인트의 대표 규격. 규격이 섞였으면 볼트가 가장 많은 것 (같으면 큰 것)."""
    sizes = joint.get("sizes") or {}
    if len(sizes) < 2:
        return joint["size"]
    return max(sorted(sizes), key=lambda size: (sizes[size],
                                                size_diameter(size) or 0.0))


def joint_class(joint):
    """"M3x3", 섞였으면 "M3x2+M4x1"."""
    sizes = joint.get("sizes") or {}
    if len(sizes) < 2:
        return "%sx%d" % (joint["size"], len(joint["bolts"]))
    return "+".join("%sx%d" % (size, sizes[size]) for size in sorted(
        sizes, key=lambda size: (size_diameter(size) or 0.0, size)))


def export(part, config, components, bolts, joints, orphans, unusable,
           near_misses, log):
    directory = output_directory(part, config)
    by_name = dict((item["name"], item) for item in components)

    joint_rows = []
    for index, key in enumerate(sorted(joints), start=1):
        joint = joints[key]
        points = [bolt["point"] for bolt in joint["bolts"] if bolt["point"]]
        per_bolt, total, note = joint_conductance(joint, config)

        joint_rows.append({
            "status": joint.get("status", "미확인"),
            "confidence": joint.get("confidence", ""),
            "why": "; ".join(joint.get("why") or []),
            "pair": "TC%03d" % index,
            "primary": joint["primary"],
            "secondary": joint["secondary"],
            "primary_design": (by_name.get(joint["primary"]) or {}).get(
                "design_name") or joint["primary"],
            "secondary_design": (by_name.get(joint["secondary"]) or {}).get(
                "design_name") or joint["secondary"],
            "holes": "; ".join(
                "%s %s" % (name, "Ø%.1f %s" % (hole[1], hole[0] or "안맞음")
                           if hole[1] else hole[0])
                for name, hole in sorted((joint.get("holes") or {}).items())),
            "washer": ("있음" if all(bolt.get("washers")
                                    for bolt in joint["bolts"])
                       else "없는 볼트 있음"),
            "class": joint_class(joint),
            "size": joint_size(joint),
            "bolt_count": len(joint["bolts"]),
            "value": "" if total is None else "%.4g" % total,
            "per_bolt": "" if per_bolt is None else "%.4g" % per_bolt,
            "shim": "/".join(joint.get("shims") or []),
            "shim_mm": ("%.2f" % joint["shim_thickness"]
                        if joint.get("shims") else ""),
            "through": "/".join(joint.get("through") or []),
            "evidence": ("%s: %s" % joint["evidence"]
                         if joint.get("evidence") else ""),
            "note": note,
            "max_gap_mm": "%.2f" % max(joint.get("gaps") or [0.0]),
            "coordinates": " | ".join(
                "%.2f,%.2f,%.2f" % point for point in points),
            "axes": " | ".join(axis_text(joint, bolt) for bolt in joint["bolts"]
                               if bolt["point"]),
            "kind": "bolt",
            "contact_mm2": "",
            # (3.13) 볼트 중심 · A 구멍 · B 구멍 (nx_create_couplings.py 가 로그에 보임)
            "center": coaxial_text(joint),
        })

    # 본딩 조인트 (볼트 없이 맞닿은 구조 부품) - 볼트 조인트 다음 번호. 요소는
    # nx_create_couplings.py 가 설계 접촉면 (nx_bolt_scan_contacts.csv 의 같은 pair)
    # 안에서 고른다.
    bond_pairs = {}
    for number, bond in enumerate(config.get("_bonds") or [],
                                  start=len(joints) + 1):
        pair = "TC%03d" % number
        for patch in bond["patches"]:
            bond_pairs[patch] = pair
        joint_rows.append({
            "status": "생성대상", "confidence": "높음",
            "why": ("TEC 면 - 본딩 (설계 틈 %.2f mm)" % bond["gap"]) if bond.get("tec")
            else "볼트 없이 맞닿음 - 본딩", "pair": pair,
            "primary": bond["first"], "secondary": bond["second"],
            "primary_design": (by_name.get(bond["first"]) or {}).get(
                "design_name") or bond["first"],
            "secondary_design": (by_name.get(bond["second"]) or {}).get(
                "design_name") or bond["second"],
            "holes": "", "washer": "", "class": "BOND", "size": "BOND",
            "bolt_count": 0,
            "value": "" if bond["value"] is None else "%.4g" % bond["value"],
            "per_bolt": "", "shim": "", "shim_mm": "", "through": "",
            "evidence": "설계 접촉면 %d 곳" % len(bond["patches"]),
            "note": bond["note"], "max_gap_mm": "%.2f" % bond["gap"],
            "coordinates": " | ".join("%.2f,%.2f,%.2f" % point
                                      for point in bond["points"]),
            "axes": "", "kind": "bond", "contact_mm2": "%.1f" % bond["area"],
        })

    write_csv(os.path.join(directory, "nx_bolt_scan_joints.csv"),
              ("status", "confidence", "pair", "primary", "secondary",
               "class", "size", "bolt_count", "per_bolt", "value", "shim",
               "shim_mm", "through", "why", "note", "max_gap_mm",
               "holes", "washer", "primary_design", "secondary_design",
               "evidence", "coordinates", "axes", "kind", "contact_mm2", "center"),
              joint_rows, log)

    # 볼트마다 맞닿은 면 윤곽 (nx_create_couplings.py 가 요소를 그 안으로 좁힌다).
    # 조인트 CSV 와 같은 번호(pair) · 같은 볼트 순서(좌표가 있는 볼트).
    face_rows = []
    for index, key in enumerate(sorted(joints), start=1):
        joint = joints[key]
        placed = [bolt for bolt in joint["bolts"] if bolt["point"]]
        for number, bolt in enumerate(placed, start=1):
            found = (joint.get("prints") or {}).get(id(bolt))
            if not found:
                continue
            areas = found["areas"]
            face_rows.append({
                "pair": "TC%03d" % index,
                "primary": joint["primary"],
                "secondary": joint["secondary"],
                "bolt": number,
                "point": "%.3f,%.3f,%.3f" % tuple(bolt["point"]),
                "axis": "%.6f,%.6f,%.6f" % tuple(bolt["direction"]),
                "u": "%.6f,%.6f,%.6f" % tuple(found["u"]),
                "half": "%.2f" % found["half"],
                "cell": "%.3f" % found["cell"],
                "primary_mm2": "" if areas[0] is None else "%.1f" % areas[0],
                "secondary_mm2": "" if areas[1] is None else "%.1f" % areas[1],
                "contact_mm2": "%.1f" % areas[2],
                "rows": rows_text(found["rows"]),
            })
    write_csv(os.path.join(directory, "nx_bolt_scan_faces.csv"),
              ("pair", "primary", "secondary", "bolt", "point", "axis", "u",
               "half", "cell", "primary_mm2", "secondary_mm2", "contact_mm2",
               "rows"), face_rows, log)

    # 설계에서 서로 맞닿은 부품 면 (nx_radiation_groups.py 가 그 면을 향한 요소 면을
    # Radiation 그룹에서 뺀다). 격자: point 가 왼쪽 아래, x = u 방향, y = normal x u.
    contacts = config.get("_contacts")
    if contacts is not None:
        contact_rows = [{
            "first": patch["first"], "second": patch["second"],
            "first_side": patch["sides"][0], "second_side": patch["sides"][1],
            "first_mm": "" if patch["thickness"][0] is None
            else "%.3f" % patch["thickness"][0],
            "second_mm": "" if patch["thickness"][1] is None
            else "%.3f" % patch["thickness"][1],
            "point": "%.3f,%.3f,%.3f" % tuple(patch["origin"]),
            "normal": "%.6f,%.6f,%.6f" % tuple(patch["normal"]),
            "u": "%.6f,%.6f,%.6f" % tuple(patch["u"]),
            "cell": "%.3f" % patch["cell"],
            "width": "%.2f" % (patch["columns"] * patch["cell"]),
            "gap_mm": "%.3f" % patch["gap"],
            "area_mm2": "%.1f" % patch["area"],
            "pair": bond_pairs.get(number, ""),
            "shape": patch.get("shape") or "plane",
            "radius": "%.3f" % patch["radius"] if patch.get("radius") else "",
            "rows": rows_text(patch["rows"]),
            "near": "1" if patch.get("near") else "",
        } for number, patch in enumerate(contacts + list(
            config.get("_near_contacts") or []))]
        # 원통 (shape = cylinder): point 는 축 위 격자 아래 끝, normal 은 축, u 는 x = 0 인
        # 반지름 방향, x = 원둘레 길이 (u 에서 normal x u 쪽으로), y = 축 높이.
        # first_side -1 = 원통 안 (핀), +1 = 밖 (구멍).
        write_csv(os.path.join(directory, CONTACTS_FILENAME),
                  ("first", "second", "first_side", "second_side", "first_mm",
                   "second_mm", "point", "normal", "u", "cell", "width", "gap_mm",
                   "area_mm2", "pair", "shape", "radius", "rows", "near"),
                  contact_rows, log)
        tally = config.get("_contact_tally") or {}
        curved = [patch for patch in contacts if patch.get("shape") == "cylinder"]
        log.w("  설계 접촉면: %d 곳 (부품 쌍 %d, %.0f mm², %.1f 초)%s"
              % (len(contacts), len(set((patch["first"], patch["second"])
                                        for patch in contacts)),
                 sum(patch["area"] for patch in contacts),
                 config.get("_contact_seconds", 0.0),
                 "".join(", %s %d" % (key, tally[key]) for key in sorted(tally)
                         if key not in ("접촉", "원통 접촉"))))
        if curved or CYLINDER_STATS:
            log.w("             원통 접촉면 %d 곳 (%.0f mm²) - 읽은 원통 면 %d%s"
                  % (len(curved), sum(patch["area"] for patch in curved),
                     CYLINDER_STATS.get("원통", 0),
                     "".join(", %s %d" % (key, CYLINDER_STATS[key])
                             for key in sorted(CYLINDER_STATS) if key != "원통")))
        log.w("             nx_radiation_groups.py 가 이 면을 향한 요소 면을 Radiation"
              " 그룹에서 뺍니다 (볼트와 상관없이 형상으로 - 본드로 붙은 곳도)")
        # (3.12) 맞닿음은 아니지만 조금 떨어져 마주 본 면 - 쌍마다 가장 가까운 틈 · 넓이
        near = config.get("_near_contacts") or []
        if near:
            pairs = {}
            for patch in near:
                key = (patch["first"], patch["second"])
                entry = pairs.setdefault(key, [patch["gap"], 0.0])
                entry[0] = min(entry[0], patch["gap"])
                entry[1] += patch["area"]
            log.w("  설계 접촉면 근처: %d 곳 (부품 쌍 %d) - 평면이 %.2f ~ %.1fmm 떨어져 마주 봄."
                  " 맞닿음이 아니라 본딩은 안 함, Radiation 은 design_near_gap 안이면 뺌"
                  " (맞닿은 것으로 보려면 contact_plane_tolerance 를 그 틈보다 크게)"
                  % (len(near), len(pairs), float(config.get("contact_plane_tolerance", 0.1)),
                     float(config.get("contact_near_gap", 2.0))))
            for (first, second), (gap, area) in sorted(
                    pairs.items(), key=lambda item: -item[1][1])[:8]:
                log.w("  설계 접촉면 근처: %s - %s 틈 %.2fmm, %.0f mm²"
                      % (first, second, gap, area))
            if len(pairs) > 8:
                log.w("  설계 접촉면 근처: 외 %d 쌍" % (len(pairs) - 8))
        lonely = config.get("_no_contact") or []
        if lonely:
            log.w("  설계 접촉면 없는 구조 부품 %d 개 (어느 부품과도 같은 평면에서 맞닿지 않음): %s%s"
                  % (len(lonely), ", ".join(lonely[:12]),
                     " 외 %d" % (len(lonely) - 12) if len(lonely) > 12 else ""))

    check_rows = [{"종류": "고아 부품", "이름": name,
                   "비고": "어느 조인트에도 없음 - 볼트 누락 의심"}
                  for name in orphans]
    for bolt in unusable:
        check_rows.append({"종류": "볼트 위치불명", "이름": bolt["name"],
                           "비고": bolt.get("fail")
                           or ("만난 부품: %s"
                               % (", ".join(bolt.get("pierced") or [])
                                  or "없음"))})

    # 틈 때문에 버린 쌍. 조인트가 실제보다 적을 때 가장 먼저 볼 곳이다.
    closest = {}
    for first, second, gap in near_misses or []:
        pair = tuple(sorted((first, second)))
        if gap < closest.get(pair, 1e9):
            closest[pair] = gap
    for pair in sorted(closest, key=lambda k: closest[k]):
        check_rows.append({
            "종류": "틈이 넓어 버림", "이름": "%s <-> %s" % pair,
            "비고": "틈 %.2f mm - 심이 끼었거나 max_contact_gap 이 좁습니다"
                    % closest[pair]})

    write_csv(os.path.join(directory, "nx_bolt_scan_check.csv"),
              ("종류", "이름", "비고"), check_rows, log)

    # 볼트 하나하나가 어디서 멈췄는지. 조인트 수가 안 맞을 때 이 파일을
    # 보면 원인을 추측하지 않아도 된다.
    bolt_rows = []
    for bolt in bolts:
        point = bolt.get("point") or ("", "", "")
        bolt_rows.append({
            "이름": bolt["name"],
            "규격": bolt["size"] or "",
            "근거": bolt["reason"] or "",
            "x": "%.2f" % point[0] if bolt.get("point") else "",
            "y": "%.2f" % point[1] if bolt.get("point") else "",
            "z": "%.2f" % point[2] if bolt.get("point") else "",
            "축": bolt.get("axis_from") or ("있음" if bolt.get("direction")
                                            else "없음"),
            "볼트 상자": "있음" if bolt.get("box") else "없음",
            "축방향 길이": "%.1f" % (bolt.get("reach") or 0.0),
            "위치 근거": bolt.get("position_from") or "",
            "자리표 어긋남": ("%.1f" % bolt["position_offset"]
                         if bolt.get("position_offset") is not None else ""),
            "상자 후보": bolt.get("candidates", 0),
            "면 교차": bolt.get("crossings", 0),
            "무리": bolt.get("groups", 0),
            "접촉": bolt.get("contacts", 0),
            "조인트": bolt.get("made", 0),
            "만난 부품": ", ".join(bolt.get("pierced") or []),
            "축 위 순서": stack_text(bolt, limit=12),
            "가까운 꼭짓점": nearest_text(bolt.get("nearest") or []),
            "와셔": "/".join(bolt.get("washers") or []),
            "구멍": "; ".join(
                "%s %s" % (name, "Ø%.1f %s" % (hole[1], hole[0] or "안맞음")
                           if hole[1] else hole[0])
                for name, hole in sorted((bolt.get("hole_of") or {}).items())),
            "사유": bolt.get("fail") or "",
        })
    write_csv(os.path.join(directory, "nx_bolt_scan_bolts.csv"),
              ("이름", "규격", "근거", "x", "y", "z", "축", "볼트 상자",
               "축방향 길이", "위치 근거", "자리표 어긋남", "상자 후보",
               "면 교차", "무리", "접촉", "조인트", "만난 부품", "축 위 순서",
               "가까운 꼭짓점", "와셔", "구멍", "사유"),
              bolt_rows, log)

    component_rows = [{
        "이름": item["name"],
        "설계 이름": item.get("design_name") or "",
        "FEM": item.get("fem") or "",
        "분류": {"bolt": "볼트", "hardware": "와셔/너트", "shim": "심",
                 "structure": "구조", "absent": "열모델 없음",
                 "superseded": "구버전·중복"}.get(
                     item["category"], item["category"]),
        "규격": item["size"] or "",
        "근거": item["reason"] or "",
        "경계상자": "있음" if item.get("box") else "없음",
        "다른 이름": " / ".join(sorted(item.get("aliases") or [])),
    } for item in components]
    write_csv(os.path.join(directory, "nx_bolt_scan_components.csv"),
              ("이름", "설계 이름", "FEM", "분류", "규격", "근거", "경계상자",
               "다른 이름"),
              component_rows, log)

    report = os.path.join(log_folder(part), "nx_bolt_scan_report.txt")
    try:
        with io.open(report, "w", encoding="utf-8") as fh:
            fh.write("\n".join(log.lines))
        log.w("  저장    : %s" % report)
    except Exception as exc:
        log.w("  [주의] 리포트를 쓰지 못했습니다: %s" % exc)


def normalised(text):
    """이름을 견주기 좋게 다듬는다. 공백과 대소문자만 무시한다."""
    return re.sub(r"\s+", "", "%s" % (text or "")).upper()


#: 부품 이름 끝의 버전 표기. "STS_Cover1 [1.0]", "Bracket (2)", "Panel [v1.1]"
VERSION_TAIL = re.compile(r"\s*[\[(]\s*v?(\d+(?:\.\d+)*)\s*[\])]\s*$", re.I)


def split_version(text):
    """
    이름을 (버전 뗀 이름, 버전) 으로 나눈다. 버전이 없으면 None.

        "STS_Cover1 [1.0]"  ->  ("STS_Cover1", (1, 0))
    """
    text = "%s" % (text or "")
    match = VERSION_TAIL.search(text)
    if not match:
        return text, None
    return text[:match.start()], tuple(int(part)
                                       for part in match.group(1).split("."))


def name_aliases(item, fem_map=None):
    """
    이 부품을 부를 수 있는 이름들 (정규화한 것).

    정답지는 사람이 적은 것이라 어떤 이름 체계로 적혔을지 모른다.
      - .sim 의 FEM 이름 (조인트 목록에 쓰는 이름)
      - 어셈블리 내비게이터의 부품 표시 이름
      - 부품 파일 이름 (확장자 없이, 그리고 CAE 꼬리까지 떼고)
    이 중 무엇으로 적어도 맞게 한다.
    """
    sources = [item["base_name"], item.get("design_name") or ""]
    key = part_key(get_attr(item.get("component"), "Prototype"))
    if key:
        sources += [plain_part_name(key, []), plain_part_name(key)]
    fem_of = (fem_map or {}).get("fem_of") or {}
    for owner in set([key, item.get("unit_key")]):
        for label in fem_of.get(owner) or []:
            sources += [plain_part_name(label, []), plain_part_name(label)]
    # 버전 꼬리를 뗀 이름도 쓴다. 정답지는 보통 "STS_Cover1" 로 적고
    # 모델에는 "STS_Cover1 [1.0]" 로 들어 있다.
    names = set()
    for source in sources:
        names.add(normalised(source))
        names.add(normalised(split_version(source)[0]))
    names.discard("")
    return names


def resolve_part(name, entries):
    """
    사람이 적어 준 부품 이름을 실제 부품에 맞춘다.

    부품마다 여러 이름(name_aliases)으로 맞춰 본다. 정확히 같은 이름을 먼저
    찾고, 없으면 한쪽이 다른 쪽에 들어 있는 것을 찾는다 ("Bracket_A" 로
    적었는데 실제는 "Bracket_A_REV3"). 둘 이상에 걸리면 고르지 않는다 -
    엉뚱한 부품과 맞춰 놓고 '찾았다' 고 하는 것이 못 찾았다고 하는 것보다
    나쁘다. 못 찾으면 **비슷한 이름**을 알려 준다.
    """
    wanted = normalised(split_version(name)[0])
    if not wanted:
        return None, "이름이 비어 있음"

    def aliases(item):
        return item.get("aliases") or set([normalised(item["base_name"])])

    # 정확히 같은 이름. 구버전 · 신버전이 둘 다 있으면 둘 다 돌려준다 -
    # 정답지의 한 쌍이 어느 버전과 맞든 맞은 것이다.
    exact = [item for item in entries if wanted in aliases(item)
             or normalised(name) in aliases(item)]
    if exact:
        return exact, ""

    loose = [item for item in entries
             if any(wanted in alias or (len(alias) >= 4 and alias in wanted)
                    for alias in aliases(item))]
    names = set(item["base_name"] for item in loose)
    if len(names) > 1:
        return None, ("이름이 여러 부품에 걸림 (%s)"
                      % ", ".join(sorted(names)[:3]))
    if loose:
        return loose, ""

    # 못 찾았다. 비슷한 이름을 보여 준다 - 이름 체계가 다른지 한눈에 보인다.
    import difflib
    lookup = {}
    for item in entries:
        for alias in aliases(item):
            lookup.setdefault(alias, item["base_name"])
    close = difflib.get_close_matches(wanted, list(lookup), n=3, cutoff=0.5)
    suggestions = []
    for alias in close:
        if lookup[alias] not in suggestions:
            suggestions.append(lookup[alias])
    if suggestions:
        return None, ("그런 이름의 부품이 없음 - 비슷한 것: %s"
                      % ", ".join(suggestions))
    return None, "그런 이름의 부품이 어셈블리에 없음"


def resolve_end(name, entries):
    """
    정답지의 이름을 **조인트의 끝이 될 수 있는** 부품에서 찾는다.

    FEM 있는 구조 부품에서 먼저 찾는다. 없으면 전체에서 찾아서, 있기는
    한데 왜 끝이 못 되는지(FEM 없음 · 구버전 · 와셔) 알려 준다. 그것이
    대응표가 틀렸다는 가장 직접적인 단서다.
    """
    ends = [item for item in entries if item["category"] == "structure"]
    found, why = resolve_part(name, ends)
    if found is not None:
        return found, why
    others, _ = resolve_part(name, entries)
    if others:
        kinds = sorted(set(CATEGORY_TAGS.get(item["category"], item["category"])
                           for item in others))
        return None, ("'%s' 는 있지만 조인트의 끝이 될 수 없음 (%s: %s)"
                      % (name, "/".join(kinds), others[0]["base_name"]))
    return None, why


def explain_missing(first, second, bolts, near_misses):
    """
    알고 계신 조인트를 왜 못 찾았는지 말해 준다.

    "못 찾았습니다" 만으로는 고칠 수가 없다. 볼트가 두 부품을 함께 지나기는
    했는지, 지났는데 틈 때문에 버렸는지, 아예 근처에 볼트가 없었는지를
    구분해 주어야 다음에 무엇을 고칠지 정할 수 있다.
    """
    firsts = set(normalised(item["base_name"]) for item in first)
    seconds = set(normalised(item["base_name"]) for item in second)

    for one, two, gap in near_misses or []:
        pair = set([normalised(one), normalised(two)])
        if pair & firsts and pair & seconds:
            return "볼트는 둘 다 지났지만 틈 %.2fmm 로 떨어져 있다고 봄" % gap

    both, touched = [], []
    for bolt in bolts:
        pierced = set(normalised(name) for name in bolt.get("pierced") or [])
        if pierced & firsts and pierced & seconds:
            both.append(bolt)
        elif pierced & firsts or pierced & seconds:
            touched.append(bolt)
    if both:
        return ("볼트 %d 개가 둘 다 지났지만 같은 위치에서 만나지 않음"
                % len(both))
    if touched:
        return ("한쪽만 지난 볼트가 %d 개 - 반대쪽 면을 못 읽었을 수 있음"
                % len(touched))

    no_faces = [item["base_name"] for item in list(first) + list(second)
                if not item.get("faces")]
    if no_faces:
        return "평면 면을 하나도 못 읽은 부품이 있음 (%s)" % no_faces[0]
    return "두 부품을 함께 지나는 볼트가 없음 - 볼트가 모델에 없거나 축이 틀림"


def compare_with_known(joints, entries, bolts, near_misses, config, log):
    """
    엔지니어가 알고 있는 조인트와 대조한다.

    이것이 유일한 정답지다. 조인트를 몇 개 찾았는지보다 **알고 있는 것 중
    몇 개를 찾았는지**가 신뢰도다. 파일을 못 내보내는 환경에서는 이 대조를
    NX 안에서 해야 하므로, 아는 조인트 몇 쌍을 config 에 적어 두면
    저널이 스스로 채점한다.
    """
    known = config.get("known_joints") or []
    if not known:
        return None

    log.section("[7] 알고 계신 조인트와 대조 - 채점")
    found_pairs = set()
    for joint in joints.values():
        found_pairs.add(frozenset((normalised(joint["primary"]),
                                   normalised(joint["secondary"]))))

    hits, misses, unusable_rows = [], [], []
    for entry in known:
        # ["A", "B"] 로 적어도 되고 "A,B" 한 줄로 적어도 된다.
        pieces = (list(entry) if isinstance(entry, (list, tuple))
                  else ("%s" % entry).split(","))
        if len(pieces) != 2:
            unusable_rows.append("%s" % (entry,))
            continue
        one, two = ("%s" % pieces[0]).strip(), ("%s" % pieces[1]).strip()

        first, why_first = resolve_end(one, entries)
        second, why_second = resolve_end(two, entries)
        if first is None or second is None:
            unusable_rows.append("%s <-> %s : %s"
                                 % (one, two, why_first or why_second))
            continue

        names_first = set(normalised(item["name"]) for item in first)
        names_second = set(normalised(item["name"]) for item in second)
        if any(pair & names_first and pair & names_second
               for pair in found_pairs):
            hits.append((one, two))
        else:
            misses.append((one, two, explain_missing(first, second, bolts,
                                                     near_misses)))

    total = len(hits) + len(misses)
    if total:
        log.w("  찾음 %d / %d  (%.0f%%)"
              % (len(hits), total, 100.0 * len(hits) / total))
    if misses:
        log.w("")
        log.w("  못 찾은 조인트 %d 개와 그 이유:" % len(misses))
        for one, two, why in misses:
            log.w("    %-22s <-> %-22s" % (one[:22], two[:22]))
            log.w("        %s" % why)
    if unusable_rows:
        log.w("")
        log.w("  대조하지 못한 줄 %d 개:" % len(unusable_rows))
        for row in unusable_rows[:17]:
            log.w("    %s" % row)
        if len(unusable_rows) > 17:
            log.w("    ... 외 %d 줄" % (len(unusable_rows) - 17))
        # 이름 체계가 다른 것이 대부분이다. 저널이 아는 이름을 보여 준다.
        samples = [item for item in entries if item["category"] in
                   ("structure", "absent", "shim")][:5]
        if samples:
            log.w("")
            log.w("  저널이 아는 부품 이름은 이런 식입니다 (표시 이름 / 파일 이름):")
            for item in samples:
                key = part_key(get_attr(item.get("component"), "Prototype"))
                log.w("    %-30s / %s" % (item["base_name"][:30],
                                          plain_part_name(key or "", [])[:40]))
            log.w("  전체 목록은 nx_bolt_scan_components.csv 의 '다른 이름' 칸에 있습니다.")
        log.w("  known_joints 는 [\"부품A\", \"부품B\"] 로 적어 주세요.")
    if not misses and total:
        log.w("  알고 계신 조인트를 모두 찾았습니다.")
    return len(hits), total, unusable_rows


# --------------------------------------------------------------------------
# 조립 구속조건 - 설계자가 "이 볼트는 이 구멍에" 라고 직접 정한 것
# --------------------------------------------------------------------------
def assembly_contexts(part):
    """
    구속조건을 읽을 곳들. [(맥락 occurrence 또는 None, 어셈블리 part)].

    구속조건은 그것을 만든 어셈블리 part 에 있다. 하위 어셈블리 안의 볼트는
    하위 어셈블리 part 에 있으므로, top 에서 본 occurrence 로 옮겨야 한다.
    """
    contexts = [(None, part)]
    assembly = get_attr(part, "ComponentAssembly")
    root = get_attr(assembly, "RootComponent") if assembly is not None else None
    if root is None:
        return contexts
    stack, seen = [root], set()
    while stack:
        component = stack.pop()
        tag = get_attr(component, "Tag")
        if tag in seen:
            continue
        seen.add(tag)
        ok, children = call(component.GetChildren)
        children = list(children) if ok and children else []
        if children and component is not root and not is_suppressed(component):
            prototype = get_attr(component, "Prototype")
            if prototype is not None:
                contexts.append((component, prototype))
        stack.extend(children)
    return contexts


def reference_owner(reference, context, by_tag):
    """구속조건 참조 하나가 가리키는 부품(entries 의 것). 못 찾으면 None."""
    for getter in ("GetMovableObject", "GetGeometry", "GetPrototypeGeometry",
                   "MovableObject", "Geometry"):
        fn = get_attr(reference, getter)
        if fn is None:
            continue
        ok, target = call(fn) if callable(fn) else (True, fn)
        if not ok or target is None:
            continue
        for candidate in (target, get_attr(target, "OwningComponent")):
            if candidate is None:
                continue
            if context is not None:
                finder = get_attr(context, "FindOccurrence")
                if callable(finder):
                    ok, occurrence = call(finder, candidate)
                    if ok and occurrence is not None:
                        candidate = occurrence
            item = by_tag.get(get_attr(candidate, "Tag"))
            if item is not None:
                return item
    return None


def constraint_links(part, entries):
    """
    조립 구속조건에서 부품끼리 물린 관계. ({이름: {상대 이름: 종류}}, 통계).
    읽을 수 없으면 관계는 None.

    볼트를 Concentric 으로 구멍에, Touch 로 와셔 · 판 윗면에 물려 놓았다면
    **어느 부품의 구멍인지 설계자가 이미 적어 둔 것**이다. 형상으로 추측하는
    것보다 확실하다. 모델이 구속조건으로 조립되어 있는지부터 본다.
    """
    by_tag = dict((get_attr(item["component"], "Tag"), item) for item in entries)
    stats = {"맥락": 0, "구속조건": 0, "참조": 0, "부품을 알아낸 참조": 0,
             "종류": {}}
    links, readable = {}, False
    for context, owner in assembly_contexts(part):
        assembly = get_attr(owner, "ComponentAssembly")
        positioner = get_attr(assembly, "Positioner") if assembly is not None \
            else None
        constraints = None
        for name in ("Constraints", "ComponentConstraints",
                     "NetworkConstraints"):
            constraints = get_attr(positioner, name) \
                if positioner is not None else None
            if constraints is not None:
                break
        if constraints is None:
            continue
        try:
            items = list(constraints)
        except Exception:
            continue
        readable = True
        stats["맥락"] += 1
        for constraint in items:
            stats["구속조건"] += 1
            kind = "%s" % (get_attr(constraint, "ConstraintType") or "?")
            kind = kind.split(".")[-1]
            stats["종류"][kind] = stats["종류"].get(kind, 0) + 1
            fn = get_attr(constraint, "GetReferences")
            ok, references = call(fn) if callable(fn) else (False, None)
            owners = []
            for reference in (references or []) if ok else []:
                stats["참조"] += 1
                item = reference_owner(reference, context, by_tag)
                if item is not None:
                    stats["부품을 알아낸 참조"] += 1
                    owners.append(item)
            for first in owners:
                for second in owners:
                    if first is not second:
                        links.setdefault(first["name"], {})[second["name"]] = kind
    return (links if readable else None), stats


def constraint_pairs(links, entries):
    """
    구속조건으로 볼트마다 물린 구조 부품을 모아 조인트 쌍으로. ({쌍}, {볼트: [부품]})

    와셔 · 너트에 물린 경우 한 다리 더 건너 그 와셔가 물린 판까지 본다
    (볼트 -> 와셔 -> 판).
    """
    by_name = dict((item["name"], item) for item in entries)
    pairs, partners = set(), {}
    for item in entries:
        if item["category"] != "bolt" or item["name"] not in links:
            continue
        found = set()
        for name in links[item["name"]]:
            other = by_name.get(name)
            if other is None:
                continue
            if other["category"] == "structure":
                found.add(name)
            elif other["category"] in BETWEEN:
                for further in links.get(name, {}):
                    target = by_name.get(further)
                    if target is not None and target["category"] == "structure":
                        found.add(further)
        partners[item["name"]] = sorted(found)
        ordered = sorted(found)
        for index, first in enumerate(ordered):
            for second in ordered[index + 1:]:
                pairs.add((first, second))
    return pairs, partners


def report_constraints(log, links, stats, partners, pairs, joints, known):
    """[9] 조립 구속조건 - 모델이 구속조건으로 조립되어 있는가."""
    log.section("[9] 조립 구속조건 - 볼트가 어느 부품에 물려 있는지 설계자가 정한 것")
    if links is None:
        log.w("  구속조건을 읽지 못했습니다 (Positioner.Constraints 없음).")
        return
    log.w("  어셈블리 %d 곳에서 구속조건 %d 개, 참조 %d 개 중 부품을 알아낸 것 %d"
          % (stats["맥락"], stats["구속조건"], stats["참조"],
             stats["부품을 알아낸 참조"]))
    if stats["종류"]:
        log.w("  종류: %s" % ", ".join(
            "%s %d" % (key, stats["종류"][key])
            for key in sorted(stats["종류"], key=lambda k: -stats["종류"][k])[:6]))
    tied = [name for name, found in partners.items() if found]
    log.w("  구조 부품에 물린 볼트 %d 개, 구조 부품 둘 이상에 물린 볼트 %d 개"
          % (len(tied), sum(1 for found in partners.values() if len(found) >= 2)))
    for name in sorted(tied)[:3]:
        log.w("    예: %-28s -> %s" % (name[:28], ", ".join(partners[name])[:80]))
    if pairs:
        detected = set(pair_of(joint) for joint in joints.values())
        log.w("  구속조건으로 본 조인트 %d 쌍, 그중 [3] 에도 있는 것 %d"
              % (len(pairs), len(pairs & detected)))
        log.w("  [8] 의 K 가 이것입니다. 점수가 높으면 구속조건이 가장 믿을 만한")
        log.w("  근거라는 뜻이니 알려 주세요 - 판정의 중심으로 바꾸겠습니다.")
    elif stats["구속조건"]:
        log.w("  구속조건은 있지만 볼트를 구조 부품 둘에 물린 것은 없습니다.")
    else:
        log.w("  구속조건이 없습니다 - 이 모델은 위치만 잡아 조립한 것입니다.")


def report_summary(log, fem_map, entries, bolts, joints, unusable, method,
                   axis_changes, planar_codes, graded, found, scores,
                   link_stats, k_partners, k_pairs, config):
    """
    [요약] - 옮겨 적을 것은 이것뿐이다.

    폐쇄망이라 결과를 손으로 옮겨 적어야 한다. 원인을 가르는 데 필요한 숫자와
    대표 예시 하나를 열두 줄 안에 모은다.
    """
    log.section("[요약] 이 부분만 옮겨 적어 주시면 됩니다  (버전 %s)" % VERSION)
    count = lambda kind: sum(1 for item in entries if item["category"] == kind)
    chosen = config.get("_assembly") or {}
    log.w("  어셈블리: %s (부품 %s, 바디 %s, 볼트 %s%s)"
          % (chosen.get("name", "?")[:40], chosen.get("total", "?"),
             chosen.get("with_bodies", "?"), chosen.get("bolt_bodies", "?"),
             ", 열모델 부품 %d/%d" % tuple(chosen["cover"])
             if chosen.get("cover") else ""))
    linked = (len(fem_map.get("linked") or []) + len(fem_map.get("named") or [])
              + len(fem_map.get("versioned") or [])
              + len(fem_map.get("prefixed") or []))
    log.w("  FEM   : %s, 부품 FEM 연결 %d, 못 찾음 %d, afm %d, afm 대비책 %d"
          % (fem_map.get("status"), linked, len(fem_map.get("missing") or []),
             len(fem_map.get("assembly_fems") or []),
             fem_map.get("fallback_units") or 0))
    log.w("          FE 모델 수집: %s" % (fem_map.get("how") or "-")[:70])
    owners = config.get("_owners") or (0, None, None, None)
    log.w("  부품  : 볼트 %d (와셔 있음 %d), 구조(FEM) %d, FEM없음 %d, 와셔·너트 %d,"
          " 본체 있는 하위 어셈블리 %d%s"
          % (len(bolts), sum(1 for bolt in bolts if bolt.get("washers")),
             count("structure"), count("absent"), count("hardware"),
             owners[0], " (자기 FEM %d, 상위 FEM %d, FEM 없음 %d)"
             % tuple(owners[1:]) if owners[1] is not None else ""))
    if config.get("_promoted"):
        log.w("          심·스페이서 중 자기 FEM 이 있어 끝으로 쓴 것 %d (A-심-B 는"
              " A-심, 심-B)" % config["_promoted"])
    moved = sum((axis_changes or {}).values())
    sources = {}
    for bolt in bolts:
        key = re.sub(r"\s*\d+", "", (bolt.get("axis_from") or "?").split(":")[0])
        sources[key] = sources.get(key, 0) + 1
    families, kinds = axis_families(bolts)
    log.w("  축    : %s, 구멍 정렬로 바꿈 %d, 방향 %d 가지 (%s), 좌표계와 다름 %d"
          % (", ".join("%s %d" % item for item in sorted(sources.items())),
             moved, kinds,
             ", ".join("%s %d" % (direction_text(direction), count)
                       for direction, count in families[:3]),
             sum(1 for bolt in bolts if frame_disagrees(bolt))))
    ringed = sum(1 for item in entries for rings in item.get("face_circles") or []
                 if rings)
    faces = sum(len(item.get("face_points") or []) for item in entries)
    log.w("          원 모서리: 중심·반지름 %d, 반지름만 %d, 못 읽음 %d, 원 아님 %d"
          " / 중심 검사 맞음 %d, 옮김 %d, 버림 %d"
          % (CIRCLE_STATS["중심"], CIRCLE_STATS["반지름만"],
             CIRCLE_STATS["못 읽음"], CIRCLE_STATS.get("원 아님", 0),
             CENTER_CHECK["맞음"], CENTER_CHECK["좌표 옮김"],
             CENTER_CHECK["어긋남"]))
    places = {}
    for bolt in bolts:
        key = re.sub(r"\s*\d+", "", bolt.get("position_from") or "?")
        places[key] = places.get(key, 0) + 1
    log.w("          위치 %s, 평면 면종류 %s, 원 반지름 읽은 면 %d / %d,"
          " 상자를 원까지 넓힌 부품 %d"
          % (" / ".join("%s %d" % item for item in sorted(places.items())),
             "/".join(planar_codes or []) or face_type_text(), ringed, faces,
             sum(1 for item in entries if item.get("box_grown"))))
    cut = [item for item in entries if item.get("faces_cut")]
    if cut:
        log.w("          [주의] 면 한도(max_faces_per_part)에 걸려 일부 면을 못 본 "
              "부품 %d: %s" % (len(cut), ", ".join(
                  "%s(%d 못 봄)" % (tagged(item)[:24], item["faces_cut"])
                  for item in cut[:3])))
    tally, offsets, big = config.get("_face_tally") or ({}, [], [])
    if tally:
        parts_text = []
        for code, label in FACE_VERDICTS:
            if not tally.get(code):
                continue
            text = "%s %d" % (label, tally[code])
            if code == "wall":
                text += " (구조 %d / 와셔·너트 %d)" % (
                    tally.get("wall_structure", 0), tally.get("wall_hardware", 0))
            if code == "circle_off" and offsets:
                text += " (어긋남 중앙 %+.2fmm)" % median(offsets)
            if code == "circle_big" and big:
                text += " (반지름 중앙 %.2f)" % median(big)
            parts_text.append(text)
        log.w("  면    : %s" % ", ".join(parts_text))
    presence = config.get("_circles")
    if presence:
        counts, nearest = presence
        log.w("          축 위 원을 가진 구조 부품 (못 만든 볼트): 0개 %d, 1개 %d,"
              " 2개 이상 %d%s"
              % (counts[0], counts[1], counts[2],
                 ", 가장 가까운 원 중심 중앙 %.2fmm" % median(nearest)
                 if nearest else ""))
    grades = {}
    for joint in joints.values():
        grades[joint.get("confidence", "?")] = \
            grades.get(joint.get("confidence", "?"), 0) + 1
    used = set()
    for joint in joints.values():
        for bolt in joint["bolts"]:
            used.add(bolt["name"])
    material = config.get("_material")
    if CONTAIN["mode"]:
        mode_text = {"top": "top 좌표", "part": "부품 좌표로 옮겨"}.get(
            CONTAIN["mode"])
        text = ("  재료  : 점 포함 검사 %s, %s (볼트로 확인 top %d / 부품 %d / %d 개 중"
                % (CONTAIN["route"][0], mode_text, CONTAIN["top"],
                   CONTAIN["part"], CONTAIN["tested"]))
        text += ", 호출 %d%s, %.0f초)" % (
            CONTAIN["calls"], " 실패 %d" % CONTAIN["failed"]
            if CONTAIN["failed"] else "", CONTAIN["seconds"])
        if material:
            counts, solid, _ = material
            text += (", 볼트를 두른 구조 부품: 0개 %d, 1개 %d, 2개 이상 %d,"
                     " 축까지 재료(구멍 없음) %d, U 쌍 %d"
                     % (counts[0], counts[1], counts[2], solid,
                        len((found or {}).get("U") or ())))
        log.w(text)
    elif CONTAIN["mode"] == "":
        # 왜 못 썼는지를 한 줄로. 다음 왕복에서 고칠 곳이 여기서 보인다.
        pieces = [CONTAIN["why"] or "?"]
        if CONTAIN["sample"]:
            pieces.append("표본 " + CONTAIN["sample"])
        if CONTAIN["error"]:
            pieces.append("오류: " + CONTAIN["error"])
        if CONTAIN["names"]:
            pieces.append("Modl 의 비슷한 것: " + ", ".join(CONTAIN["names"]))
        log.w("  재료  : 점 포함 검사 못 씀 - %s" % " / ".join(pieces)[:230])
    low = {}
    for joint in joints.values():
        if joint.get("confidence") != "낮음":
            continue
        why = next((text for grade, text in confidence_reasons(joint, config)
                    if grade == "낮음"), "?")
        # 부품 이름(영문 · 숫자)을 떼고 이유의 종류만으로 묶는다
        stem = re.sub(r"\s+", " ", re.sub(r"[A-Za-z0-9_\-\[\]().#/~]+", "",
                                            why)).strip()
        low.setdefault(stem[:30], []).append((joint, why))
    if low:
        order = sorted(low, key=lambda key: -len(low[key]))
        joint, why = low[order[0]][0]
        log.w("  낮음  : %s / 예: %s <-> %s: %s"
              % (", ".join("%s %d" % (key, len(low[key])) for key in order[:3]),
                 joint["primary"][:22], joint["secondary"][:22], why[:60]))
    log.w("  조인트: %d 개 (%s), 방식 %s, 볼트 사용 %d / %d"
          % (len(joints), ", ".join("%s %d" % (key, grades[key])
                                    for key in ("높음", "보통", "낮음")
                                    if key in grades) or "-",
             (method or {}).get("code", "?"), len(used), len(bolts)))
    bonds = config.get("_bonds") or []
    if bonds:
        values = [bond["value"] for bond in bonds if bond["value"] is not None]
        curved = sum(1 for bond in bonds if bond.get("curved"))
        log.w("  본딩  : %d 쌍 (볼트 없이 맞닿은 구조 부품, 넓이 합 %.0f mm2, %.3g ~ %.3g W/K -"
              " k %.3g W/mK, 두께 %.3g mm)%s"
              % (len(bonds), sum(bond["area"] for bond in bonds),
                 min(values) if values else 0.0, max(values) if values else 0.0,
                 float(config.get("bond_conductivity", 0.29)),
                 float(config.get("bond_thickness", 0.2)),
                 ", 원통 접촉면이 있는 쌍 %d" % curved if curved else ""))
    # 축 위에서 바로 이웃한데 조인트가 안 된 쌍 (A-B-C-D 에서 B-C 가 빠진 것 등)
    missing = dict((pair, record) for pair, record in
                   pair_evidence(bolts, joints, config).items()
                   if "조인트" not in record["verdicts"]
                   and set(record["verdicts"]) - set(["FEM없음"]))
    if missing:
        pieces = []
        for pair in sorted(missing, key=lambda key: (-len(missing[key]["bolts"]),
                                                     key))[:3]:
            record = missing[pair]
            verdict = max(sorted(record["verdicts"]),
                          key=lambda key: record["verdicts"][key])
            if verdict == "사이에 다른 부품" and record.get("between"):
                verdict = "사이에 %s" % record["between"][:16]
            elif verdict == "틈" and record["gaps"]:
                verdict = "틈 %.2fmm" % max(min(record["gaps"]), 0.0)
            elif verdict == "겹침" and record["gaps"]:
                verdict = "겹침 %.2fmm" % -min(record["gaps"])
            pieces.append("%s<->%s %s" % (pair[0][:18], pair[1][:18], verdict))
        log.w("  이웃  : 축 위에서 이웃인데 조인트 안 된 쌍 %d - %s"
              % (len(missing), "; ".join(pieces)))
    # 다른 부품의 구멍 안에 박혀 바깥 부품의 일부로 합친 쌍 (인서트 · 부싱 · 버링).
    # 얇은 판의 버링 구멍이 이웃 판 구멍 안으로 들어가면 그 판이 이웃에 합쳐져
    # 조인트가 사라지거나 이름이 바뀐다 - 그럴 때 여기에 보인다.
    nested = {}
    for bolt in bolts:
        for pair in bolt.get("nested") or []:
            nested[pair] = nested.get(pair, 0) + 1
    if nested and ("%s" % config.get("nested_parts", "absorb")).lower() != \
            "separate":
        log.w("  박힘  : 구멍 안에 박혀 바깥 부품에 합친 쌍 %d - %s"
              % (len(nested), "; ".join(
                  "%s > %s x%d" % (outer[:18], inner[:18], nested[(outer, inner)])
                  for outer, inner in sorted(nested, key=lambda key:
                                             (-nested[key], key))[:3])))
    outline = config.get("_outline")
    if outline:
        log.w("  윤곽  : 맞닿은 면 윤곽 (볼트마다) 양쪽 %d, 한쪽 %d, 못 읽음 %d,"
              " 구멍 메움 %d / 모서리 %s"
              % (outline.get("양쪽", 0), outline.get("한쪽", 0),
                 outline.get("없음", 0), outline.get("구멍 메움", 0),
                 ", ".join("%s %d" % (key, OUTLINE_STATS[key])
                           for key in sorted(OUTLINE_STATS,
                                             key=lambda k: -OUTLINE_STATS[k]))
                 or "-"))
    reasons = {}
    for bolt in unusable or []:
        stem = re.sub(r"\([^)]*\)", "", bolt.get("fail") or "사유 없음")
        stem = re.sub(r"[\d.]+", "#", stem).strip()
        reasons.setdefault(stem, []).append(bolt)
    order = sorted(reasons, key=lambda key: -len(reasons[key]))
    log.w("  실패  : %s" % (", ".join("%s %d" % (key[:26], len(reasons[key]))
                                      for key in order[:3]) or "없음"))
    if order:
        sample = reasons[order[0]][0]
        log.w("  예    : %s | %s" % (sample["name"][:24],
                                    stack_text(sample, limit=4)[:88]))
        around = around_axis(sample, entries, config, limit=3)
        log.w("          축 가까이: %s"
              % ", ".join("%s %.1fmm" % (name[:26], distance)
                          for name, distance in around)[:96])
        parts = config.get("_contact_parts") or []
        if parts:
            log.w("  현미경: %s" % microscope_digest(sample, parts, config))
            log.w("          (볼트 반경 %.1fmm, 축 %s [%s])"
                  % (hole_radius(sample, config),
                     direction_text(sample["direction"])
                     if sample.get("direction") else "?",
                     sample.get("axis_from") or "?"))
        material = config.get("_material")
        if material and sample["name"] in material[2]:
            log.w("  재료 예: %s" % material_text(material[2][sample["name"]],
                                                 size_diameter(sample.get("size")))
                  [:100])
    sizes = {}
    for bolt in bolts:
        diameter = size_diameter(bolt.get("size"))
        for category, hole in bolt.get("wall_sizes") or []:
            if category == "hardware":
                continue
            kind = hole_fit(hole, diameter, config) or "안맞음"
            key = (bolt.get("size") or "?", "%.1f" % hole, kind)
            sizes[key] = sizes.get(key, 0) + 1
    top = sorted(sizes, key=lambda key: -sizes[key])[:4]
    log.w("  구멍  : %s" % (", ".join("%s Ø%s %s x%d" % (key[0], key[1], key[2],
                                                        sizes[key])
                                      for key in top) or "없음"))
    if graded is not None:
        hits, total, bad = graded
        kinds = {}
        for row in bad:
            match = re.search(r"\(([^:()]+): ", row)
            if match:
                kind = match.group(1)
            elif "여러 부품" in row:
                kind = "이름이 여러 부품에 걸림"
            elif "없음" in row:
                kind = "그런 이름 없음"
            else:
                kind = "기타"
            kinds[kind] = kinds.get(kind, 0) + 1
        log.w("  정답지: 찾음 %d / %d, 대조 못함 %d%s"
              % (hits, total, len(bad),
                 (" (%s)" % ", ".join("%s %d" % (key, kinds[key])
                                      for key in sorted(kinds, key=lambda k:
                                                        -kinds[k])))
                 if kinds else ""))
        if bad:
            log.w("          예: %s" % bad[0][:90])
    if found and scores:
        best = max((code for code in scores if code not in ("P",)),
                   key=lambda code: (round(scores[code][3], 6),
                                     -scores[code][1]))
        log.w("  방식  : 최고 %s F1 %.2f (맞음 %d, 정답에없음 %d, 놓침 %d),"
              " A F1 %.2f"
              % (best, scores[best][3], scores[best][0], scores[best][1],
                 scores[best][2], scores.get("A", (0, 0, 0, 0.0))[3]))
    log.w("  구속  : 구속조건 %d, 부품 알아냄 %d / 참조 %d, 볼트-구조 물림 %d,"
          " K 쌍 %d"
          % (link_stats.get("구속조건", 0),
             link_stats.get("부품을 알아낸 참조", 0),
             link_stats.get("참조", 0),
             sum(1 for found_parts in (k_partners or {}).values()
                 if found_parts), len(k_pairs or ())))


# --------------------------------------------------------------------------
# 근거 - 눈으로 대조하기 위한 볼트별 · 쌍별 정리
# --------------------------------------------------------------------------
def pair_evidence(bolts, joints, config):
    """
    볼트 축 위에서 **이웃한** 끝 부품 쌍을 전부 모은다. 조인트가 된 것도,
    틈 · 겹침으로 버린 것도. 정답지와 눈으로 맞춰 볼 때 '왜 안 나왔는지' 가
    같은 줄에 보이게 하려는 것이다.

    {(A, B): {"bolts": [볼트], "verdicts": {판정: 수}, "gaps": [mm],
              "holes": {이름: "Ø4.5 관통"}}}
    """
    max_gap = float(config.get("max_contact_gap", 1.0))
    overlap = float(config.get("interpenetration_tolerance", 0.3))
    made = {}
    for joint in joints.values():
        for bolt in joint["bolts"]:
            made.setdefault(id(bolt), set()).add(pair_of(joint))
    pairs = {}
    # 형상 판정과 열모델 대조를 따로 보이게, FEM 없는 부품도 끝으로 센다.
    # 와셔 · 너트 · 심만 사이로 건너뛴다.
    passing = ("hardware", "shim")
    for bolt in bolts:
        sequence = bolt.get("sequence") or []
        diameter = size_diameter(bolt.get("size"))
        ends = [row for row in sequence if row[3] not in passing]
        for first, second in zip(ends, ends[1:]):
            pair = tuple(sorted((tagged_row(first), tagged_row(second))))
            gap = second[0] - first[1]
            between = [row for row in sequence if row[3] in passing
                       and row[0] >= first[1] - max_gap
                       and row[1] <= second[0] + max_gap]
            plain = tuple(sorted((first[2], second[2])))
            if plain in made.get(id(bolt), ()):
                verdict = "조인트"
            elif "absent" in (first[3], second[3]):
                verdict = "FEM없음"
            elif gap < -overlap:
                verdict = "겹침"
            elif gap > max_gap and not between:
                verdict = "틈"
            else:
                verdict = "닿았지만 안 만듦"
            # 틈 사이에 다른 부품의 구멍 벽이 있어 건너뛴 쌍 (이웃 규칙)
            skipped = [item[2] for item in bolt.get("skipped") or []
                       if tuple(sorted(item[:2])) == plain]
            if verdict == "닿았지만 안 만듦" and skipped:
                verdict = "사이에 다른 부품"
            record = pairs.setdefault(pair, {"bolts": [], "verdicts": {},
                                             "gaps": [], "holes": {}})
            if skipped:
                record.setdefault("between", skipped[0])
            record["bolts"].append(bolt)
            record["verdicts"][verdict] = record["verdicts"].get(verdict, 0) + 1
            record["gaps"].append(gap)
            for row in (first, second):
                if row[4] and tagged_row(row) not in record["holes"]:
                    kind = hole_fit(row[4], diameter, config)
                    record["holes"][tagged_row(row)] = "Ø%.1f %s" % (
                        row[4], {"": "안맞음", "?": ""}.get(kind, kind))
        # FEM 없는 부품을 건너 이은 조인트(A-(C)-B)는 이웃한 쌍에 없다. 따로 넣는다.
        adjacent = set(tuple(sorted((first[2], second[2])))
                       for first, second in zip(ends, ends[1:]))
        for plain in made.get(id(bolt), ()):
            if plain in adjacent:
                continue
            record = pairs.setdefault(plain, {"bolts": [], "verdicts": {},
                                              "gaps": [], "holes": {}})
            record["bolts"].append(bolt)
            record["verdicts"]["조인트"] = record["verdicts"].get("조인트", 0) + 1
    return pairs


def tagged_row(row):
    """축 위 순서의 한 줄 -> '이름(FEM없음)' 처럼 분류를 붙인 이름."""
    tag = CATEGORY_TAGS.get(row[3])
    return "%s(%s)" % (row[2], tag) if tag else row[2]


def parts_at_bolt_ends(bolt, entries, tolerance=0.5):
    """
    볼트 양 끝이 **들어가 있는** 부품들. ([끝 1 쪽], [끝 2 쪽]) - 작은 부품부터.

    탭 구멍을 모델링하지 않은 부품은 구멍 벽이 없어 '구멍을 지난 부품' 에
    안 나온다. 그래도 볼트 끝(나사부)은 그 부품 안에 있다. 반대쪽 부품이
    무엇이었는지 눈으로 확인하게 해 준다.
    """
    point, direction = bolt.get("point"), bolt.get("direction")
    reach = bolt.get("reach_span")
    if point is None or direction is None or not reach:
        return [], []
    result = []
    for t in reach:
        target = tuple(point[k] + t * direction[k] for k in range(3))
        inside = []
        for item in entries:
            box = item.get("box")
            if item is bolt or box is None or \
                    item.get("category") not in ("structure", "absent"):
                continue
            if all(box[k] - tolerance <= target[k] <= box[k + 3] + tolerance
                   for k in range(3)):
                volume = 1.0
                for k in range(3):
                    volume *= max(box[k + 3] - box[k], 0.1)
                inside.append((volume, tagged(item)))
        result.append([name for _, name in sorted(inside)[:3]])
    return result[0], result[1]


def bolt_evidence_lines(bolt, entries, config, index):
    """볼트 하나의 근거. 근거 파일에 그대로 쓴다."""
    lines = []
    point = bolt.get("point")
    where = assembly_path(bolt.get("component"))
    lines.append("[%d] %s  %s  위치 %s%s"
                 % (index, bolt["name"], size_label(bolt.get("size"))
                    if bolt.get("size") else "(규격 모름)",
                    "(%.2f, %.2f, %.2f)" % tuple(point) if point else "(모름)",
                    "  자리: %s" % where if where else ""))
    direction = bolt.get("direction")
    text = "    축: %s (%s)" % (direction_text(direction) if direction else "모름",
                               bolt.get("axis_from") or "?")
    before = bolt.get("axis_before")
    if before:
        text += "   <- 처음 축 %s (%s) 에서 구멍 정렬로 바꿈" % (
            direction_text(before[0]), before[1])
    lines.append(text)
    lines.append("    와셔: %s" % (", ".join(bolt.get("washers") or []) or "없음"))
    diameter = size_diameter(bolt.get("size"))
    reach = bolt.get("reach_span")
    lines.append("    축 위 (볼트 원점에서 mm):")
    if reach:
        lines.append("      %7.1f ~ %7.1f  볼트" % (reach[0], reach[1]))
    for low, high, name, category, hole in bolt.get("sequence") or []:
        tag = CATEGORY_TAGS.get(category)
        label = "%s(%s)" % (name, tag) if tag else name
        kind = hole_fit(hole, diameter, config) if hole else ""
        lines.append("      %7.1f ~ %7.1f  %-36s %s"
                     % (low, high, label[:36],
                        ("Ø%.1f %s" % (hole, {"": "안맞음", "?": ""}.get(kind, kind)))
                        if hole else ""))
    if not bolt.get("sequence"):
        lines.append("      (구멍을 지나는 부품 없음)")
    if bolt.get("made"):
        lines.append("    결과: 조인트 %d 개" % bolt["made"])
    else:
        lines.append("    결과: %s" % (bolt.get("fail") or "조인트 없음"))
    if bolt.get("nearest"):
        lines.append("    구멍을 못 찾은 가까운 부품 (가장 가까운 꼭짓점): %s"
                     % nearest_text(bolt["nearest"]))
    first_end, second_end = parts_at_bolt_ends(bolt, entries)
    if first_end or second_end:
        lines.append("    볼트 양 끝이 들어가 있는 부품: 한쪽 %s / 다른 쪽 %s"
                     % (", ".join(first_end) or "없음",
                        ", ".join(second_end) or "없음"))
    if not bolt.get("made"):
        around = around_axis(bolt, entries, config, limit=5)
        if around:
            lines.append("    축 가까이 있는 것: %s"
                         % ", ".join("%s %.1fmm" % (name[:30], distance)
                                     for name, distance in around))
    return lines


#: 면 판정 결과의 짧은 이름. [요약] 의 '면' 줄에 이 순서로 센다.
FACE_VERDICTS = (("wall", "구멍 벽"), ("circle_off", "원이 축을 안 두름"),
                 ("circle_big", "원이 반경보다 큼"), ("planar", "평면"),
                 ("vertex_out", "꼭짓점 반경 밖"), ("single", "꼭짓점 하나"),
                 ("flat", "높이 없음"), ("window", "볼트 범위 밖"))


def judge_face(point, direction, radius, window, min_height, face):
    """
    면 하나가 구멍 벽인지, 아니면 어느 규칙에 걸렸는지.
    hole_walls(엄격 모드) 와 같은 순서로 따진다. (코드, 설명, 값)
    값은 원 판정일 때 '꼭짓점-축 거리 - 원 반지름' (어긋난 정도) 이다.
    """
    center, reach, points, planar, circles, kind = face
    head = "종류 %s, 꼭짓점 %d" % (kind if kind is not None else "?",
                                 len(unique_points(points)))
    distances = [distance_to_axis(point, direction, target) for target in points]
    near = "축까지 %.2f~%.2f, 위치 %.1f~%.1f" % (
        min(d for d, _ in distances), max(d for d, _ in distances),
        min(a for _, a in distances), max(a for _, a in distances))
    if planar:
        return "planar", "%s, %s -> 평면이라 뺌" % (head, near), None
    if circles:
        rings = ", ".join(
            ("원 r%.2f(중심이 축에서 %.2f)" % (
                ring, distance_to_axis(point, direction, middle)[0]))
            if middle is not None else
            ("원 r%.2f(축까지 %.2f)" % (
                ring, distance_to_axis(point, direction, target)[0]))
            for target, ring, middle in circles)
        # hole_walls 와 같은 규칙 (sort_circles): 중심이 축을 벗어난 원이 하나라도
        # 있으면 다른 구멍의 면, 축 위의 원은 반경의 두 배까지 받는다.
        on, big, off, only_radius = sort_circles(point, direction, circles,
                                                 radius)
        if off:
            return "circle_off", "%s, %s -> 원의 중심이 볼트 축에 없음" % (
                head, rings), min(gap for _, gap in off)
        if big:
            return "circle_big", "%s, %s -> 축 위의 원이 반경 %.1f 의 두 배보다 큼" \
                % (head, rings, radius), max(big)
        if not on:
            for target, ring in only_radius:
                if ring > radius:
                    return "circle_big", "%s, %s -> 원이 반경 %.1f 보다 큼" % (
                        head, rings, radius), ring
                gap = distance_to_axis(point, direction, target)[0] - ring
                if abs(gap) > max(0.2, 0.08 * ring) + CIRCLE_SLACK["mm"]:
                    return "circle_off", "%s, %s -> 원이 볼트 축을 두르지 않음" \
                        % (head, rings), gap
        head += ", " + rings
        distances += [(0.0, along) for _, along in on]
    elif len(points) < 2:
        return "single", "%s, %s -> 꼭짓점 하나" % (head, near), None
    elif max(d for d, _ in distances) > radius:
        return "vertex_out", "%s, %s -> 꼭짓점이 반경 %.1f 밖" % (
            head, near, radius), None
    low = min(a for _, a in distances)
    high = max(a for _, a in distances)
    if high - low < min_height:
        return "flat", "%s, %s -> 축 방향 높이 없음" % (head, near), None
    if high < window[0] or low > window[1]:
        return "window", "%s, %s -> 볼트 범위(%.1f~%.1f) 밖" % (
            head, near, window[0], window[1]), None
    return "wall", "%s, %s -> 구멍 벽" % (head, near), None


def explain_face(point, direction, radius, window, min_height, face):
    """(받음?, 설명) - [현미경] 에 쓴다."""
    code, text, _ = judge_face(point, direction, radius, window, min_height,
                               face)
    return code == "wall", text


def bolt_view(bolt, config):
    """판정에 쓰는 볼트의 (점, 축, 반경, 범위, 최소 높이). 못 읽으면 None."""
    point, direction = bolt.get("point"), bolt.get("direction")
    if point is None or direction is None:
        return None
    margin = float(config.get("axis_margin", 2.0))
    reach = bolt.get("reach_span") or segment_from_box(
        bolt.get("box"), point, direction, 0.0) or (-20.0, 20.0)
    return (point, direction, hole_radius(bolt, config),
            (reach[0] - margin, reach[1] + margin),
            float(config.get("hole_min_height", 0.1)))


def near_faces(bolt, parts, config, extra=5.0):
    """볼트 축 근처의 (부품, 면) 들."""
    view = bolt_view(bolt, config)
    if view is None:
        return []
    point, direction, radius = view[0], view[1], view[2]
    found = []
    for other in parts:
        box = other.get("box")
        if box is not None and distance_to_box(point, box) > radius + 60.0:
            continue
        for face in face_index(other):
            distance, _ = distance_to_axis(point, direction, face[0])
            if distance - face[1] <= radius + extra:
                found.append((other, face))
    return found


def microscope_digest(bolt, parts, config, limit=3):
    """
    [요약] 한 줄짜리 현미경. 볼트 축에 가장 가까운 부품 셋마다 구멍 벽 수,
    0 이면 가장 가까운 면이 왜 빠졌는지와 그 면의 축까지 거리 · 꼭짓점 수.
    """
    view = bolt_view(bolt, config)
    if view is None:
        return "위치나 축을 못 읽음"
    point, direction, radius, window, min_height = view
    per_part = {}
    for other, face in near_faces(bolt, parts, config):
        closest = min(distance_to_axis(point, direction, target)[0]
                      for target in face[2])
        entry = per_part.setdefault(other["name"], [other, 0, None])
        code, _, _ = judge_face(point, direction, radius, window, min_height,
                                face)
        if code == "wall":
            entry[1] += 1
        if entry[2] is None or closest < entry[2][0]:
            entry[2] = (closest, code, face)
    labels = dict(FACE_VERDICTS)
    pieces = []
    # 와셔 · 너트는 축에 가장 가까워 세 자리를 다 차지한다. 알고 싶은 것은
    # 구조 부품(특히 탭 구멍이 있어야 할 반대쪽)이므로 그것부터 보이고,
    # 와셔 · 너트는 개수와 벽 수만 붙인다.
    hardware = [name for name in per_part
                if per_part[name][0].get("category") == "hardware"]
    others = [name for name in per_part if name not in hardware]
    for name in sorted(others, key=lambda key: per_part[key][2][0])[:limit]:
        other, walls, (closest, code, face) = per_part[name]
        if walls:
            pieces.append("%s 벽%d" % (tagged(other)[:22], walls))
            continue
        distances = [distance_to_axis(point, direction, target)
                     for target in face[2]]
        pieces.append("%s 벽0 [%s, 면 꼭짓점%d 축까지 %.1f~%.1f 위치 %.1f~%.1f]"
                      % (tagged(other)[:22], labels.get(code, code),
                         len(unique_points(face[2])),
                         min(d for d, _ in distances), max(d for d, _ in distances),
                         min(a for _, a in distances), max(a for _, a in distances)))
    if hardware:
        pieces.append("와셔·너트 %d (벽 %d)" % (
            len(hardware), sum(per_part[name][1] for name in hardware)))
    return " / ".join(pieces) or "축 근처에 면이 있는 부품 없음"


def face_verdict_tally(bolts, parts, config):
    """
    조인트를 못 만든 볼트들의 축 근처 면이 각각 어느 규칙에 걸렸는지 센다.
    ({코드: 수}, [원 어긋남 mm], [큰 원 반지름]) - [요약] 의 '면' 줄.
    """
    tally, offsets, big = {}, [], []
    for bolt in bolts:
        if bolt.get("made") or bolt.get("no_washer"):
            continue
        view = bolt_view(bolt, config)
        if view is None:
            continue
        for other, face in near_faces(bolt, parts, config):
            code, _, value = judge_face(view[0], view[1], view[2], view[3],
                                        view[4], face)
            tally[code] = tally.get(code, 0) + 1
            if code == "wall":
                # 구멍 벽을 찾은 것이 구조 부품인가, 와셔 · 너트뿐인가.
                # 와셔만 잡히면 판의 구멍을 못 읽는 것이다.
                side = ("wall_hardware" if other.get("category")
                        in ("hardware", "shim") else "wall_structure")
                tally[side] = tally.get(side, 0) + 1
            if code == "circle_off" and value is not None:
                offsets.append(value)
            elif code == "circle_big" and value is not None:
                big.append(value)
    return tally, offsets, big


def circle_presence(bolts, parts, config):
    """
    조인트를 못 만든 볼트마다, 중심이 볼트 축 위(볼트 길이 안)인 원을 가진
    **구조 부품** 수. 상자 · 면 판정을 거치지 않고 원만 본다.
    ([0개, 1개, 2개 이상], [가장 가까운 원 중심의 축 거리]) 또는 None.

      2개 이상이 많으면 구멍은 양쪽에 있는데 판정이 놓치는 것,
      1개가 많으면 반대쪽(탭) 부품에 구멍이 모델링되지 않았거나 구조 부품이 아닌 것,
      0개가 많으면 볼트 자리에 구조 부품의 구멍이 없는 것이다.
    """
    counts, nearest, seen = [0, 0, 0], [], False
    for bolt in bolts:
        if bolt.get("made") or bolt.get("no_washer") or \
                bolt.get("point") is None or bolt.get("direction") is None:
            continue
        seen = True
        point, direction = bolt["point"], bolt["direction"]
        window = bolt_window(bolt, config)
        radius = hole_radius(bolt, config)
        owners, best = set(), None
        for other in parts:
            if other.get("category") in BETWEEN:
                continue
            for face in face_index(other):
                for _, ring, middle in face[4]:
                    if middle is None or ring > 2.0 * radius:
                        continue
                    gap, along = distance_to_axis(point, direction, middle)
                    if not window[0] <= along <= window[1]:
                        continue
                    if best is None or gap < best:
                        best = gap
                    if gap <= max(0.2, 0.08 * ring) + CIRCLE_SLACK["mm"]:
                        owners.add(other["name"])
        counts[min(len(owners), 2)] += 1
        if best is not None:
            nearest.append(best)
    return (counts, nearest) if seen else None


def median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else None


def microscope_lines(bolt, parts, config, part_limit=4, face_limit=3):
    """
    [현미경] 볼트 하나 둘레의 부품과 면을 하나하나 - 왜 구멍 벽이 됐는지, 안 됐는지.
    """
    lines = []
    point, direction = bolt.get("point"), bolt.get("direction")
    if point is None or direction is None:
        return ["  %s: 위치나 축을 못 읽음" % bolt["name"]]
    radius = hole_radius(bolt, config)
    margin = float(config.get("axis_margin", 2.0))
    min_height = float(config.get("hole_min_height", 0.1))
    reach = bolt.get("reach_span") or segment_from_box(
        bolt.get("box"), point, direction, 0.0) or (-20.0, 20.0)
    window = (reach[0] - margin, reach[1] + margin)
    lines.append("  %s  위치 (%.2f, %.2f, %.2f)  축 (%.3f, %.3f, %.3f) [%s]"
                 % ((bolt["name"],) + tuple(point) + tuple(direction)
                    + (bolt.get("axis_from") or "?",)))
    lines.append("    구멍을 찾는 반경 %.1fmm, 볼트 범위 %.1f~%.1f, 결과: %s"
                 % (radius, reach[0], reach[1],
                    bolt.get("fail") or ("조인트 %d" % bolt.get("made", 0))))
    rows = []
    for other in parts:
        faces = []
        for face in face_index(other):
            center, face_reach = face[0], face[1]
            distance, along = distance_to_axis(point, direction, center)
            if distance - face_reach > radius + 5.0:
                continue
            closest = min(distance_to_axis(point, direction, target)[0]
                          for target in face[2])
            faces.append((closest, face))
        if faces:
            faces.sort(key=lambda row: row[0])
            rows.append((faces[0][0], other, faces))
    rows.sort(key=lambda row: row[0])
    if not rows:
        lines.append("    볼트 축 %.0fmm 안에 면이 있는 부품이 없음" % (radius + 5.0))
    for closest, other, faces in rows[:part_limit]:
        taken = sum(1 for _, face in faces
                    if explain_face(point, direction, radius, window,
                                    min_height, face)[0])
        lines.append("    %s: 축 근처 면 %d 개 중 구멍 벽 %d"
                     % (tagged(other)[:40], len(faces), taken))
        for _, face in faces[:face_limit]:
            lines.append("      - %s" % explain_face(point, direction, radius,
                                                   window, min_height, face)[1])
    return lines


def report_evidence(log, part, config, entries, bolts, joints, parts=None):
    """
    [근거] 볼트가 이은 부품 쌍 - 정답지를 코드에 넣지 않고 눈으로 대조할 때 쓴다.

    화면에는 쌍별 표를, 파일에는 볼트별 근거 전부를 쓴다.
      nx_bolt_scan_evidence.txt  볼트마다: 위치, 축, 와셔, 축 위의 부품 순서와
                                 구멍 지름(관통 · 탭), 결과 또는 못 만든 이유
      nx_bolt_scan_pairs.csv     쌍마다: 볼트 수, 조인트 · 틈 · 겹침 수, 구멍
    """
    log.section("[근거] 볼트가 이은 부품 쌍 - 눈으로 대조용")
    pairs = pair_evidence(bolts, joints, config)
    by_name = dict((item["name"], item) for item in entries)
    ordered = sorted(pairs, key=lambda pair: (-len(pairs[pair]["bolts"]), pair))
    if not ordered:
        log.w("  볼트 축 위에서 이웃한 구조 부품 쌍이 하나도 없습니다.")
    else:
        log.w("  볼트 축 위에서 이웃한 끝 부품 쌍 %d 개 (조인트가 안 된 것도 전부)."
              % len(ordered))
        log.w("  판정: 조인트 / FEM없음(형상은 이웃, 열모델에 없어 안 만듦) /"
              " 틈(max_contact_gap %.1fmm 초과) / 겹침(같은 자리)"
              % float(config.get("max_contact_gap", 1.0)))
        log.w("")
    for pair in ordered[:40]:
        record = pairs[pair]
        verdicts = ", ".join("%s %d" % (key, record["verdicts"][key])
                             for key in ("조인트", "FEM없음", "틈", "겹침",
                                         "사이에 다른 부품", "닿았지만 안 만듦")
                             if key in record["verdicts"])
        gaps = [gap for gap in record["gaps"] if gap > 0]
        log.w("  %-24s <-> %-24s 볼트 %2d: %s%s"
              % (pair[0][:24], pair[1][:24], len(record["bolts"]), verdicts,
                 " (가장 좁은 틈 %.2fmm)" % min(gaps)
                 if "틈" in record["verdicts"] and gaps else ""))
        holes = " / ".join("%s %s" % (name[:16], record["holes"][name])
                           for name in pair if name in record["holes"])
        if holes:
            log.w("  %24s     구멍: %s" % ("", holes))
    if len(ordered) > 40:
        log.w("  ... 외 %d 쌍 (nx_bolt_scan_pairs.csv)" % (len(ordered) - 40))

    # 한 부품의 구멍만 지난 볼트 - 그 부품별로, 반대쪽에 무엇이 가까이 있었는지
    single = {}
    for bolt in bolts:
        ends = [row for row in bolt.get("sequence") or []
                if row[3] not in ("hardware", "shim")]
        if len(ends) > 1 or bolt.get("made"):
            continue
        found = tagged_row(ends[0]) if ends else "(와셔 · 너트만)"
        # 반대쪽: 볼트 끝이 들어가 있는 다른 부품, 없으면 축 가까이의 다른 부품
        # (와셔 · 너트는 빼고)
        tips = [name for side in parts_at_bolt_ends(bolt, entries)
                for name in side if name != found]
        near = [name for name, _ in around_axis(bolt, entries, config, 8)
                if name != found
                and not name.endswith("(%s)" % CATEGORY_TAGS["hardware"])]
        other = (tips or near or ["(없음)"])[0]
        single.setdefault(found, []).append(other)
    if single:
        log.w("")
        log.w("  구멍을 지난 부품이 하나 이하인 볼트 - 그 부품과, 반대쪽에 가장 가까이 있던 것:")
        for name in sorted(single, key=lambda key: -len(single[key]))[:12]:
            others = {}
            for other in single[name]:
                others[other] = others.get(other, 0) + 1
            common = sorted(others, key=lambda key: -others[key])[:2]
            log.w("    %-28s 볼트 %2d  반대쪽: %s"
                  % (name[:28], len(single[name]),
                     ", ".join("%s (%d)" % (key[:30], others[key])
                               for key in common)))

    # [현미경] 조인트를 못 만든 볼트 하나를 면 단위로. 가장 흔한 실패에서 고른다.
    failed = [bolt for bolt in bolts
              if not bolt.get("made") and not bolt.get("no_washer")]
    if failed and parts:
        stems = {}
        for bolt in failed:
            stem = re.sub(r"\([^)]*\)", "", bolt.get("fail") or "")
            stems.setdefault(stem, []).append(bolt)
        common = max(stems, key=lambda key: len(stems[key]))
        sample = sorted(stems[common], key=lambda bolt: bolt["name"])[0]
        log.w("")
        log.w("[현미경] 조인트를 못 만든 볼트 하나를 면 단위로 (가장 흔한 실패에서)")
        for line in microscope_lines(sample, parts, config):
            log.w(line)
        log.w("  (조인트를 못 만든 볼트 전부의 현미경은 근거 파일에 있습니다)")

    directory = output_directory(part, config)
    path = os.path.join(directory, "nx_bolt_scan_evidence.txt")
    lines = ["볼트 조인트 근거 - 어셈블리 %s" % os.path.basename(
                 "%s" % (get_attr(part, "FullPath") or "?")),
             "위치는 top 어셈블리 좌표(mm). 축 위 숫자는 볼트 원점에서 축을 따라 잰 거리.",
             "(부품 이름 뒤의 표시: FEM없음 = 열모델에 없음, 와셔·너트, 심, 구버전)",
             ""]
    order = sorted(bolts, key=lambda bolt: (bool(bolt.get("made")),
                                            bolt.get("base_name") or "",
                                            tuple(bolt.get("point") or ())))
    for number, bolt in enumerate(order, start=1):
        lines.extend(bolt_evidence_lines(bolt, entries, config, number))
        if parts and not bolt.get("made") and not bolt.get("no_washer"):
            lines.append("    [현미경]")
            lines.extend("  " + line for line in
                         microscope_lines(bolt, parts, config, 5, 4)[2:])
        lines.append("")
    try:
        with io.open(path, "w", encoding="utf-8-sig") as fh:
            fh.write("\n".join(lines))
        log.w("")
        log.w("  볼트 %d 개의 근거 전부: %s" % (len(bolts), path))
    except Exception as exc:
        log.w("  [주의] 근거 파일을 쓰지 못했습니다: %s" % exc)

    rows = []
    for pair in ordered:
        record = pairs[pair]
        gaps = [gap for gap in record["gaps"] if gap > 0]
        examples = []
        for bolt in record["bolts"][:3]:
            point = bolt.get("point")
            examples.append("%s@(%s)" % (bolt["name"], ",".join(
                "%.1f" % value for value in point) if point else "?"))
        rows.append({
            "부품A": pair[0], "부품B": pair[1],
            "설계A": (by_name.get(pair[0].split("(")[0]) or {}).get(
                "design_name") or pair[0],
            "설계B": (by_name.get(pair[1].split("(")[0]) or {}).get(
                "design_name") or pair[1],
            "볼트": len(record["bolts"]),
            "조인트": record["verdicts"].get("조인트", 0),
            "FEM없음": record["verdicts"].get("FEM없음", 0),
            "틈": record["verdicts"].get("틈", 0),
            "겹침": record["verdicts"].get("겹침", 0),
            "닿았지만 안 만듦": record["verdicts"].get("닿았지만 안 만듦", 0),
            "가장 좁은 틈": "%.2f" % min(gaps) if gaps else "",
            "구멍A": record["holes"].get(pair[0], ""),
            "구멍B": record["holes"].get(pair[1], ""),
            "볼트 예": " / ".join(examples),
        })
    write_csv(os.path.join(directory, "nx_bolt_scan_pairs.csv"),
              ("부품A", "부품B", "설계A", "설계B", "볼트", "조인트", "FEM없음",
               "틈", "겹침",
               "닿았지만 안 만듦", "가장 좁은 틈", "구멍A", "구멍B", "볼트 예"),
              rows, log)


class Silent(object):
    """시험 삼아 돌릴 때 쓰는 로그 자리. 화면을 어지럽히지 않는다."""

    lines = []

    def w(self, text=""):
        pass

    def section(self, title):
        pass


#: 스스로 맞춰 볼 때 훑는 설정들. 조인트 개수를 실제로 좌우하는 것만 둔다.
DEFAULT_SWEEP = [
    ("max_contact_gap", [0.2, 0.5, 1.0, 2.0, 4.0]),
    # 구멍 벽을 찾는 반경 (볼트 지름의 배수). 작으면 카운터보어 · 인서트
    # 구멍을 놓치고, 크면 구멍 근처의 다른 면까지 잡는다.
    ("hole_radius_multiplier", [1.0, 1.5, 2.0, 3.0]),
    ("axis_margin", [2.0, 5.0, 10.0, 20.0]),
]

#: 볼트마다 판정 중에 채워지는 값들. 시험 삼아 돌리면 덮이므로 되돌린다.
TRIAL_KEYS = ("candidates", "crossings", "groups", "contacts", "made",
              "gaps", "pierced", "fail", "span_guessed", "reach",
              "reach_span", "stack", "overlaps", "overlap_mm", "receiving",
              "nested", "nearest", "hole_radius", "hole_of", "wall_sizes",
              "ends", "no_washer", "sequence", "solid_axis")


def trial_run(bolts, parts, config, thermal_names):
    """설정 하나를 바꿔 판정을 한 번 돌려 보고 숫자만 돌려준다."""
    joints, unusable, funnel, stats, near, info = detect_joints(
        bolts, parts, config, Silent(), set())
    mark_conflicts(joints, bolts)

    grades = {"높음": 0, "보통": 0, "낮음": 0}
    used = set()
    for joint in joints.values():
        grade, _ = joint_confidence(joint, config)
        grades[grade] = grades.get(grade, 0) + 1
        for bolt in joint["bolts"]:
            used.add(bolt["name"])
    return {"조인트": len(joints), "볼트": len(used),
            "높음": grades["높음"], "보통": grades["보통"],
            "낮음": grades["낮음"]}


def sweep_settings(bolts, parts, config, thermal_names, log):
    """
    설정을 바꿔 가며 결과가 어떻게 달라지는지 표로 보여준다.

    NX 가 폐쇄망 안에 있고 파일도 못 나오면, 설정 하나를 시험하는 데에도
    사람이 숫자를 옮겨 적어야 한다. 그래서 **저널이 스스로 훑는다.**
    한 번 실행하면 어느 값이 맞는지 표로 나오므로, 그 표만 보고 정하면 된다.

    한 번에 하나씩만 바꾼다. 조합까지 다 해 보면 표가 화면을 넘어간다.
    """
    plan = config.get("sweep")
    if plan is None:
        plan = DEFAULT_SWEEP
    elif not plan:
        return
    else:
        plan = [(key, values) for key, values in
                (list(item) for item in plan)]

    log.section("[6] 스스로 맞춰 보기 - 설정을 바꾸면 어떻게 달라지는가")
    log.w("  한 번에 하나씩 바꿔 본 결과입니다. **지금 설정으로 만든 결과는")
    log.w("  [3] 그대로이고, 이 표는 참고일 뿐입니다.**")
    log.w("  마음에 드는 값이 있으면 Coupling/config/bolt_scan.json 에 적어 주세요.")

    saved = [dict((key, bolt.get(key)) for key in TRIAL_KEYS)
             for bolt in bolts]
    try:
        for key, values in plan:
            current = config.get(key)
            log.w("")
            log.w("  %-18s %8s %8s %8s %8s %8s"
                  % (key, "조인트", "볼트", "높음", "보통", "낮음"))
            for value in values:
                trial = dict(config)
                trial[key] = value
                row = trial_run(bolts, parts, trial, thermal_names)
                mark = "  <- 지금" if current == value else ""
                log.w("  %-18s %8d %8d %8d %8d %8d%s"
                      % (value, row["조인트"], row["볼트"], row["높음"],
                         row["보통"], row["낮음"], mark))
    finally:
        # 시험 삼아 돌리면서 볼트에 덮인 값을 되돌린다.
        # 그러지 않으면 [4] 와 bolts.csv 가 마지막 시험의 결과를 보여준다.
        for bolt, state in zip(bolts, saved):
            bolt.update(state)


def write_snapshot(part, config, entries, thermal_names, log):
    """
    판정에 쓴 형상을 그대로 파일에 담는다.

    폐쇄망 안에서는 NX 를 붙들고 앉아 고칠 수가 없다. 한 번 고칠 때마다
    사람이 결과를 들고 나왔다 들어갔다 해야 한다. 이 파일 하나를 들고
    나오면 밖에서 **NX 없이 같은 판정을 몇 번이고 다시 돌릴 수 있다.**
    설정을 바꿔 가며 조인트가 어떻게 달라지는지 바로 볼 수 있다.

    담는 것은 알고리즘이 실제로 쓴 것뿐이다 - 부품의 경계상자, 평면 면의
    (한 점, 법선, 테두리 상자), 볼트의 위치·축. 설계 형상 전체가 아니다.
    """
    if not config.get("snapshot", True):
        return None

    keep_vertices = ("%s" % config.get("snapshot_faces", "planar")) == "all"
    parts = []
    for item in entries:
        record = {
            "name": item["name"],
            "base_name": item.get("base_name") or item["name"],
            "design_name": item.get("design_name") or item["name"],
            "washers": item.get("washers") or [],
            "category": item["category"],
            "size": item.get("size"),
            "reason": item.get("reason"),
            "tag": "%s" % get_attr(item["component"], "Tag"),
            "point": list(item["point"]) if item.get("point") else None,
            "direction": (list(item["direction"])
                          if item.get("direction") else None),
            "axis_from": item.get("axis_from") or "",
            "box": list(item["box"]) if item.get("box") else None,
            "body_count": item.get("body_count", 0),
        }
        # 볼트는 축을, 심은 틈 속의 자리를 꼭짓점으로 판정한다.
        if (item["category"] in ("bolt", "shim") or is_washer(item, config)) \
                and item.get("points"):
            record["points"] = [list(point) for point in item["points"][:60]]
        # 구멍 방식은 모든 면의 꼭짓점을 본다. 이것이 없으면 재생기가
        # 구멍을 못 찾아 다른 답을 낸다.
        if item.get("face_points"):
            record["face_points"] = [
                [[round(value, 3) for value in point] for point in points]
                for points in item["face_points"]]
            record["face_types"] = [
                kind if isinstance(kind, (int, type(None))) else "%s" % kind
                for kind in item.get("face_types") or []]
        faces = []
        for face in item.get("faces") or []:
            entry = {"origin": list(face["origin"]),
                     "normal": list(face["normal"]),
                     "box": list(face["box"])}
            if keep_vertices:
                entry["points"] = [list(point) for point in face["points"]]
            faces.append(entry)
        if faces:
            record["faces"] = faces
        parts.append(record)

    snapshot = {
        "version": 1,
        "assembly": "%s" % (get_attr(part, "FullPath")
                            or get_attr(part, "Name") or "?"),
        # '_' 로 시작하는 것은 실행 중에만 쓰는 값(부품 목록 등)이다
        "config": dict((key, value) for key, value in config.items()
                       if not key.startswith("_")),
        "thermal_parts": (sorted(thermal_names)
                          if thermal_names is not None else None),
        # 평면을 뜻하는 면 종류 값 (learn_face_types 가 형상으로 배운 것)
        "planar_types": sorted("%s" % value for value in PLANAR_TYPES),
        "parts": parts,
    }

    path = os.path.join(output_directory(part, config),
                        "nx_bolt_scan_snapshot.json")
    try:
        with io.open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(snapshot, ensure_ascii=False))
        size = os.path.getsize(path) / 1024.0
        log.w("  저장    : %s  (%.0f KB)" % (path, size))
        log.w("            판정에 쓴 형상입니다. 같은 PC 에서든 밖에서든")
        log.w("            Coupling/tools/replay_scan.py 로 NX 없이 다시 돌려 볼 수")
        log.w("            있습니다. 필요 없으면 snapshot 을 false 로.")
        return path
    except Exception as exc:
        log.w("  [주의] 스냅샷을 쓰지 못했습니다: %s" % exc)
        return None


def matching_members(obj, keywords):
    """객체에서 이름에 keywords 가 든 멤버를 찾는다. API 탐색용."""
    try:
        members = dir(obj)
    except Exception:
        return []
    found = []
    for name in members:
        if name.startswith("_"):
            continue
        lowered = name.lower()
        if any(keyword in lowered for keyword in keywords):
            found.append(name)
    return sorted(found)


def explore_api(log, session, sample_body):
    """
    이 NX 에서 경계상자를 어떻게 구할 수 있는지 실제로 훑어본다.

    상자를 하나도 못 구했을 때, 무엇을 불러야 하는지 알아내기 위한 것이다.
    추측 대신 실제 객체가 가진 것을 그대로 보여준다.
    """
    log.w("")
    log.w("  [API 탐색] 이 NX 에서 쓸 수 있는 것:")

    uf = get_attr(NXOpen, "UF")
    log.w("    NXOpen.UF 모듈           : %s" % ("있음" if uf else "없음"))
    if uf is not None:
        holder = get_attr(uf, "UFSession")
        log.w("    NXOpen.UF.UFSession      : %s" % ("있음" if holder else "없음"))
    log.w("    UF 세션 잡기             : %s" % ("성공" if session else "실패"))

    if session is not None:
        modl = get_attr(session, "Modl")
        log.w("    UF 세션의 Modl           : %s" % ("있음" if modl else "없음"))
        if modl is not None:
            names = matching_members(modl, ("bound", "box", "extent"))
            log.w("    Modl 의 관련 함수        : %s"
                  % (", ".join(names) if names else "(없음)"))

    if sample_body is None:
        log.w("    표본 바디                : 없음")
        return

    log.w("    표본 바디의 형           : %s" % type(sample_body).__name__)
    names = matching_members(sample_body, ("bound", "box", "extent", "edge",
                                           "vertex", "face"))
    log.w("    바디의 관련 멤버         : %s"
          % (", ".join(names[:20]) if names else "(없음)"))


def report_diagnostics(log, entries, notes, box_errors, prototype_types=None,
                       session=None, sample_body=None):
    """어느 호출이 통했고 무엇이 실패했는지 그대로 보여준다."""
    if notes:
        log.w("  통한 방법:")
        for note in sorted(notes):
            log.w("    - %s" % note)
    else:
        log.w("  경계상자를 얻는 데 성공한 방법이 하나도 없습니다.")

    with_position = sum(1 for item in entries if item["point"])
    with_axis = sum(1 for item in entries if item["direction"])
    with_box = sum(1 for item in entries if item.get("box"))
    log.w("")
    log.w("  위치를 읽은 부품   : %d / %d" % (with_position, len(entries)))
    log.w("  축을 읽은 부품     : %d / %d" % (with_axis, len(entries)))
    log.w("  경계상자를 읽은 것 : %d / %d" % (with_box, len(entries)))

    if prototype_types:
        log.w("")
        log.w("  Prototype 의 실제 형:")
        for name in sorted(prototype_types, key=lambda k: -prototype_types[k]):
            log.w("    %-30s %d 개" % (name, prototype_types[name]))

    with_bodies = sum(1 for item in entries if item.get("body_count"))
    log.w("  바디를 얻은 부품   : %d / %d" % (with_bodies, len(entries)))
    if entries and not with_bodies:
        log.w("    [!] 바디를 가진 부품이 하나도 없습니다.")

    if box_errors and box_errors.counts:
        log.w("")
        log.w("  경계상자 실패 사유 (종류별):")
        box_errors.report(log)

        if not any(item.get("box") for item in entries):
            explore_api(log, session, sample_body)

        if any("Prototype" in kind for kind in box_errors.counts):
            log.w("")
            log.w("  ** 부분 로드된 어셈블리일 가능성이 높습니다. **")
            log.w("  Assemblies -> Open -> Fully Load 로 전부 불러온 뒤")
            log.w("  (또는 File -> Options -> Assembly Load Options 를 Fully Load 로)")
            log.w("  다시 실행해 보세요. 로드되지 않은 부품은 바디가 없어서")
            log.w("  경계상자를 구할 방법이 없습니다.")


# --------------------------------------------------------------------------
def current_part(session):
    """
    작업 중인 part 를 얻는다.

    .sim 이 작업 part 이면 Parts.Work 가 "The part file is not a .prt part"
    예외를 던진다. .sim 에서 실행할 수 있어야 하므로 예외를 삼키고
    BaseWork 등으로 넘어간다.
    """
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


def main(quiet=False):
    """
    볼트 스캔. quiet 면 보고서를 창에 띄우지 않는다 (nx_bolt_scan_report.txt 에만).
    nx_radiation_groups.py 가 설계 접촉면만 얻으려고 부를 때 쓴다. (3.15) 혼자 돌릴 때는 창에
    [요약] 만 (information_window) - 끝나면 (멈춰도) 보고서 파일에 전체를 쓰고 그 자리를 알린다.
    """
    try:
        return run_main(quiet)
    finally:
        log, path = getattr(run_main, "log", None), getattr(run_main, "log_path", None)
        run_main.log = run_main.log_path = None
        if log is not None and path:
            log.finish(path)


def run_main(quiet=False):
    """볼트 스캔 본체 (main 참고)."""
    run_main.log = run_main.log_path = None
    session = NXOpen.Session.GetSession()
    part = current_part(session)
    if part is None:
        raise RuntimeError("열려 있는 part 가 없습니다.")
    watch = Stopwatch()

    log = Log(session, quiet)
    LAST_LOG["log"] = log
    log.w("=" * 74)
    log.w("볼트 조인트 탐침 - 읽기만 합니다. 아무것도 만들지 않습니다."
          "  (버전 %s)" % VERSION)
    log.w("=" * 74)
    log.w("  열린 part: %s"
          % (get_attr(part, "FullPath") or get_attr(part, "Name")))

    # .sim 을 열고 실행해도 되도록 구조 어셈블리까지 거슬러 올라간다.
    assembly_part, how = find_design_assembly(session, part, log)
    if assembly_part is None:
        log.w("")
        log.w("구조 설계 어셈블리를 찾지 못했습니다.")
        log.w("  .sim 을 여셨다면 설계 어셈블리가 함께 로드되어 있어야 합니다.")
        log.w("  구조 설계 어셈블리(.prt)를 Fully Load 로 직접 열고")
        log.w("  실행하시면 확실합니다.")
        return
    if assembly_part is not part:
        log.w("  어셈블리 : %s"
              % (get_attr(assembly_part, "FullPath") or get_attr(assembly_part, "Name")))
        log.w("  찾은 경로: %s" % how)
    opened_part = part
    part = assembly_part

    config = load_config(part, log)
    if config is None:
        return
    if not quiet and window_mode(config) != "full":
        run_main.log = log
        run_main.log_path = os.path.join(log_folder(part), "nx_bolt_scan_report.txt")
        log.summary_only(("[요약]",))
    # 어느 어셈블리를 훑었는지 - [요약] 첫 줄. 이것이 틀리면 나머지가 다 틀린다.
    chosen = assembly_score(part)
    chosen["name"] = os.path.basename("%s" % (get_attr(part, "FullPath")
                                              or get_attr(part, "Name") or "?"))
    chosen["cover"] = LAST_PICK.get("cover")
    config["_assembly"] = chosen
    CIRCLE_SLACK["mm"] = float(config.get("axis_position_tolerance", 0.3))
    notes = set()

    del SAMPLE_BODY[:]
    _ROUTES.clear()
    _WALL_CACHE.clear()
    FACE_TYPE_TALLY.clear()
    PLANAR_TYPES.clear()
    for key in CIRCLE_STATS:
        CIRCLE_STATS[key] = 0
    for key in CENTER_CHECK:
        CENTER_CHECK[key] = 0
    ARC_PLANES.clear()
    CYLINDER_STATS.clear()
    CONTAIN.update(mode=None, top=0, part=0, tested=0, calls=0, failed=0,
                   seconds=0.0)
    session_uf = uf_session()
    UF_HOLDER["session"] = session_uf
    box_errors = ErrorTally()
    prototype_types = {}

    left_out = {}
    owners = []
    components = walk_components(part, log, left_out, owners)
    owner_tags = set(get_attr(component, "Tag") for component in owners)
    if not components:
        log.w("")
        log.w("부품을 찾지 못했습니다. 어셈블리(.prt)를 열고 실행했는지 확인하세요.")
        log.w("단품 파일에는 하위 부품이 없어 이 저널이 할 일이 없습니다.")
        return

    entries = []
    # (3.20) 같은 세션에서 부른 Radiation 저널이 설계 형상 (바디) 을 얻는다
    LAST_RUN["items"] = entries
    for component in components:
        category, size, reason = identify_bolt(component, config)
        design_name = component_name(component)
        entries.append({
            "component": component,
            "name": design_name,
            "base_name": design_name,
            # 설계 어셈블리에서의 이름. 조인트에는 FEM 이름을 쓰고 이것은
            # 근거로만 남긴다.
            "design_name": design_name,
            "category": category,
            "is_bolt": category == "bolt",
            "size": size,
            "reason": reason,
            "point": None,
            "direction": None,
            "axis_from": "",
            "route": "",
            "position_offset": None,
            "position_from": "",
            "box": None,
            "body_count": 0,
            "points": [],
            "bodies": [],
            "faces": [],
            # 자기 바디를 가진 하위 어셈블리 (본체 + PEM 너트 · 볼트 자식)
            "owner": get_attr(component, "Tag") in owner_tags,
        })
    # .sim 을 **먼저** 본다. 조인트의 끝이 될 수 있는 것은 .sim 에 FEM 이
    # 있는 부품뿐이다. FEM 없는 구조 부품은 끝이 되지 않고, 볼트가 지나가면
    # 심처럼 '사이' 로 본다 (A-빠진 부품-B -> A-B). 형상은 그다음에 읽는다.
    fem_map = map_fem_to_design(session, opened_part, part, config, log)
    applied = fem_map["status"] == "적용"
    if applied:
        assign_units(entries, fem_map)
        # 하위 어셈블리의 본체도 다른 부품과 같다: 자기 FEM 이 없으면 FEM 을
        # 가진 가장 가까운 상위 하위 어셈블리에 속한다. 실제 모델에서 A.prt
        # 아래 1 · 2 · 3 · 4.prt (각각 본체 + 볼트 · 와셔) 를 열모델에서는
        # A.fem 하나에 넣었다. 예전처럼 '자기 FEM 만' 보면 넷 다 빠졌다.
        owned = [item for item in entries if item["owner"]]
        own = sum(1 for item in owned if item["unit_key"] == part_key(
            get_attr(item["component"], "Prototype")))
        above = sum(1 for item in owned if item["unit_key"]) - own
        config["_owners"] = (len(owned), own, above, len(owned) - own - above)
        # 심 · 스페이서(와셔 아닌 하드웨어)라도 **자기 FEM** 이 있으면 열모델에
        # 메시가 있는 부품이다. 건너뛰어 A-C 하나로 잇지 않고 끝으로 쓴다:
        # 볼트 하나가 A-B-C 를 조이면 A-B, B-C 커플링 둘이다.
        promoted = 0
        for item in entries:
            if item["category"] not in ("shim", "hardware") or \
                    is_washer(item, config) or not item.get("unit_key"):
                continue
            if item["unit_key"] != part_key(get_attr(item["component"],
                                                     "Prototype")):
                continue            # 상위 FEM 에 딸린 PEM 너트 등은 그대로
            item["category"] = "structure"
            item["reason"] = "심·스페이서지만 자기 FEM 이 있어 끝으로 씀"
            promoted += 1
        config["_promoted"] = promoted
        for item in entries:
            if item["category"] == "structure" and not item["unit_key"]:
                item["category"] = "absent"
                item["reason"] = "열모델(FEM) 에 없음"
    else:
        config["_owners"] = (sum(1 for item in entries if item["owner"]),
                             None, None, None)
    report_fem_map(log, fem_map,
                   [item for item in entries if item["category"] == "structure"],
                   [item for item in entries if item["category"] == "absent"],
                   limit=int(config.get("fem_list_limit", 80)))

    for item in entries:
        component = item["component"]
        category, size = item["category"], item["size"]
        route = {"own_only": item["owner"]}
        item["box"], item["body_count"], item["bodies"] = bounding_box(
            component, session_uf, notes, box_errors, prototype_types,
            item["points"], route)
        item["route"] = route.get("route", "")
        # (3.5) 숨긴 (Blank) 부품 · 바디 - 화면에는 없어도 스캔은 형상을 읽는다
        hidden = [body for body in item["bodies"] or []
                  if get_attr(body, "IsBlanked") is True]
        if get_attr(component, "IsBlanked") is True:
            item["hidden"] = "부품째"
        elif hidden:
            item["hidden"] = "바디 %d / %d" % (len(hidden), len(item["bodies"]))
        if hidden and config.get("skip_hidden_bodies", False):
            kept = [body for body in item["bodies"]
                    if not any(body is other for other in hidden)]
            item["bodies"], item["body_count"] = kept, len(kept)
        # 축은 형상을 읽은 **뒤에** 정한다. 볼트의 '가장 긴 쪽' 을 축으로
        # 보려면 꼭짓점이 먼저 있어야 하기 때문이다.
        #
        # 꼭짓점은 경계상자를 꼭짓점으로 구할 때만 따라 나온다. 다른 경로로
        # 상자를 얻으면 비어 있으므로, 볼트는 여기서 직접 읽는다. 볼트는
        # 작아서 비싸지 않고, 축을 잘못 잡으면 그 볼트는 통째로 사라진다.
        if (category == "bolt" or is_washer(item, config)) \
                and not item["points"]:
            for body in item["bodies"] or []:
                found, _ = points_of_body(body, box_errors)
                item["points"].extend(found[:MAX_SAMPLE_POINTS])
                if len(item["points"]) >= MAX_SAMPLE_POINTS:
                    break
        item["point"], item["direction"], item["axis_from"] = component_axis(
            component, config, item["points"] if category == "bolt" else None)
        item["position_point"] = item["point"]
        if category == "bolt":
            item["frame"] = frame_of(component)
            # 볼트의 면도 읽어 둔다. 원의 중심 · 육각 벽 · 원통 이음매가 축을 알려 준다.
            item["bolt_faces"] = planar_faces_of(item, config, {})
            # 축은 top 어셈블리 좌표의 형상에서 정한다. 부품 파일의 좌표축은
            # 볼트가 실제로 꽂힌 방향과 상관이 없다. 형상으로 못 정할 때만
            # 좌표계(GetPosition)를 쓴다. bolt_axis 를 X·Y·Z 로 주면 그대로.
            if ("%s" % config.get("bolt_axis", "auto")).upper() == "AUTO":
                source, vector = geometric_axis(item, config)
                name, exact = frame_axis_for(item, vector)
                if exact is not None:
                    # 형상이 고른 방향을 좌표계 축으로 정확히 맞춘다
                    item["direction"] = exact
                    item["axis_from"] = "좌표계+형상:%s" % name
                elif vector is not None:
                    item["direction"] = vector
                    item["axis_from"] = "형상:%s" % source

        # 볼트의 자리표(GetPosition)가 형상과 맞는지 본다.
        #
        # 자리표가 어셈블리 절대좌표인지, 바로 위 하위 어셈블리 기준인지를
        # NX 가 확실히 해 주지 않는다. 하위 어셈블리 안의 볼트라면 엉뚱한
        # 곳을 가리켜서 **축이 아무 부품도 못 만난다.** 형상(occurrence 의
        # 꼭짓점)은 절대좌표이므로, 둘이 볼트 굵기 이상 어긋나면 형상을 믿는다.
        # 맞으면 자리표를 그대로 쓴다 - 자리표는 축 위에 정확히 있기 때문이다.
        # 모양도 본다. 볼트는 가늘다 - 축에 수직인 폭이 머리 지름 정도다.
        # 이름에 BOLT·SCREW 가 들어간 커버나 브래킷("SCREW_COVER")을 여기서 거른다.
        if category == "bolt" and item["points"] and item["direction"]:
            # 가장 가는 방향으로 잰다. 좌표계가 틀려 축을 잘못 잡았어도
            # 진짜 볼트를 '넓다' 고 구조 부품으로 돌리지 않게.
            width = narrowest_width(
                item["points"],
                [item["direction"]] + list((item.get("frame") or {}).values())
                + seam_vectors(item.get("face_points") or []))
            diameter = size_diameter(size)
            limit = (max(15.0, diameter * float(
                config.get("bolt_width_multiplier", 4.0)))
                if diameter else float(config.get("max_bolt_width", 25.0)))
            if width > limit:
                category = item["category"] = "structure"
                item["is_bolt"] = False
                item["reason"] = ("볼트라기엔 넓음 (폭 %.0fmm > %.0fmm)"
                                  % (width, limit))
                item["size"] = size = None

        if category == "bolt":
            place_on_axis(item, config)
            # 가장 정확한 것부터: 원의 중심을 이은 선 -> 육각 벽. 둘 다 축의
            # 방향과 **위치**를 함께 준다. 좌표계 축이 10 도 안이면 그 축으로 맞춘다.
            if ("%s" % config.get("bolt_axis", "auto")).upper() == "AUTO":
                middle, exact, source = None, None, ""
                middle, exact = axis_from_circles(item)
                if exact is not None:
                    source = "원 중심"
                else:
                    middle, exact, walls = axis_from_flats(item)
                    if exact is not None:
                        source = "육각 벽 %d" % walls
                if exact is not None:
                    name, framed = frame_axis_for(item, exact)
                    item["direction"] = framed if framed is not None else exact
                    item["axis_from"] = "%s%s" % (
                        source, "+좌표계:%s" % name if framed is not None else "")
                    item["point"] = middle
                    item["position_from"] = source


    # 폭 때문에 볼트에서 구조 부품으로 돌린 것도 FEM 이 있어야 끝이 된다
    if applied:
        for item in entries:
            if item["category"] == "structure" and not item.get("unit_key"):
                item["category"] = "absent"
                item["reason"] = "열모델(FEM) 에 없음"

    # 조인트의 끝은 .sim 에서 보이는 FEM 이름으로 부른다.
    name_by_fem(entries, fem_map)

    # 같은 이름의 인스턴스(같은 부품 파일 · 같은 FEM)는 순번을 붙여 구분한다.
    # 그대로 두면 서로 다른 위치의 조인트가 한 덩어리로 뭉친다
    # (184개 접촉이 조인트 6개가 된 원인).
    # 조인트의 끝(FEM 이름)과 나머지(설계 이름)는 따로 센다. 구버전 설계
    # 부품 "X [1.0]" 과 그 FEM 을 넘겨받은 새 버전("X [1.0]" 이라는 FEM
    # 이름)이 서로 순번을 나눠 갖지 않게 하려는 것이다.
    def number(group):
        counts, seen = {}, {}
        for item in group:
            counts[item["name"]] = counts.get(item["name"], 0) + 1
        for item in group:
            item["base_name"] = item["name"]
            if counts[item["name"]] > 1:
                seen[item["name"]] = seen.get(item["name"], 0) + 1
                item["name"] = "%s#%d" % (item["name"], seen[item["name"]])

    number([item for item in entries if item["category"] == "structure"])
    number([item for item in entries if item["category"] != "structure"])
    ends = set(item["name"] for item in entries
               if item["category"] == "structure")
    for item in entries:
        if item["category"] != "structure" and item["name"] in ends:
            item["name"] = "%s (설계)" % item["name"]

    bolts = [item for item in entries if item["category"] == "bolt"]
    structures = [item for item in entries if item["category"] == "structure"]
    hardware = [item for item in entries if item["category"] == "hardware"]
    shims = [item for item in entries if item["category"] == "shim"]
    absent = [item for item in entries if item["category"] == "absent"]
    # 심 · 열모델 없는 부품 · 와셔/너트/인서트는 조인트의 끝이 되지는 않지만
    # 열 경로 위에 있다. 면을 읽어 두어야 A-(사이)-B 를 A-B 로 이어 줄 수
    # 있고, 패널에 박힌 인서트를 패널의 일부로 볼 수 있다.
    contact_parts = structures + shims + absent + hardware

    washers = [item for item in entries if is_washer(item, config)]
    with_washer = 0
    washer_mode = ("%s" % config.get("washer_only", "auto")).lower()
    axis_changes = {}

    # 정답지를 어떤 이름 체계로 적었든 맞출 수 있게, 부품마다 부를 수 있는
    # 이름들을 붙여 둔다 (FEM 이름, 설계 표시 이름, 파일 이름).
    for item in entries:
        item["aliases"] = name_aliases(item, fem_map)

    # ---------------------------------------------------------------- [1]
    log.section("[1] 이 어셈블리에 무엇이 있는가")
    log.w("  부품 %d 개 (볼트 %d, 구조 부품 %d, 심 %d, 와셔/너트 등 %d)"
          % (len(entries), len(bolts), len(structures), len(shims),
             len(hardware)))
    for kind in ("억제", "빈 참조 세트"):
        dropped = left_out.get(kind) or []
        if not dropped:
            continue
        names = {}
        for component in dropped:
            name = component_name(component)
            names[name] = names.get(name, 0) + 1
        log.w("  %s 부품 %d 개는 설계에 없는 것으로 보고 뺐습니다:"
              % ("억제된" if kind == "억제" else "참조 세트가 Empty 인",
                 len(dropped)))
        for name in sorted(names, key=lambda k: -names[k])[:8]:
            log.w("    - %-50s %d" % (name[:50], names[name]))
        if len(names) > 8:
            log.w("    ... 외 %d 종" % (len(names) - 8))
    if shims:
        log.w("  심으로 본 것 (조인트는 심을 건너뛰고 저항만 더합니다):")
        for name in sorted(set(item["base_name"] for item in shims))[:10]:
            log.w("    - %s" % name[:60])
    log.w("")
    log.w("  이름별 개수 (볼트 이름이 어떻게 되어 있는지 확인하세요):")
    counts = {}
    for item in entries:
        stem = re.sub(r"\d+", "#", item["name"])
        counts[stem] = counts.get(stem, 0) + 1
    for stem in sorted(counts, key=lambda k: (-counts[k], k))[:40]:
        log.w("    %-50s %d" % (stem[:50], counts[stem]))
    if len(counts) > 40:
        log.w("    ... 외 %d 종" % (len(counts) - 40))

    # ---------------------------------------------------------------- [2]
    log.section("[2] 볼트로 인식한 것")
    if not bolts:
        log.w("  볼트를 하나도 찾지 못했습니다.")
        log.w("  [1] 의 이름 목록을 보고 Coupling/config/bolt_scan.json 의")
        log.w("  bolt_name_keywords 또는 part_number_to_size 를 맞춰 주세요.")
    else:
        by_size = {}
        for bolt in bolts:
            by_size.setdefault(bolt["size"] or "(규격 못 읽음)", []).append(bolt)
        log.w("  규격별 개수와 예시 이름입니다.")
        log.w("  **이름이 그 규격과 맞는지 꼭 확인하세요.** 안 맞으면 오인식입니다.")
        log.w("")
        for size in sorted(by_size):
            group = by_size[size]
            reasons = set(bolt["reason"] or "?" for bolt in group)
            log.w("  %-18s %4d 개   (근거: %s)"
                  % (size_label(size) if size != "(규격 못 읽음)" else size,
                     len(group), ", ".join(sorted(reasons))))
            for sample in sorted(set(bolt["name"] for bolt in group))[:3]:
                log.w("       예: %s" % sample[:70])
        # 볼트로 **안 본** 것. 여기가 틀리면 조인트가 통째로 틀린다.
        bare = [item for item in entries
                if (item.get("reason") or "").startswith("이름에 규격")]
        wide = [item for item in entries
                if (item.get("reason") or "").startswith("볼트라기엔 넓음")]
        if bare or wide:
            log.w("")
            log.w("  볼트로 보지 않은 것 (구조 부품으로 둠):")
        if bare:
            log.w("    이름에 규격만 있고 볼트 표시가 없음 %d 개:" % len(bare))
            for name in sorted(set(item["base_name"] for item in bare))[:6]:
                log.w("      - %s" % name[:60])
            log.w("    ('BRACKET NO.4' 같은 이름을 볼트로 보면 가짜 조인트가 생깁니다.")
            log.w("     이 중에 진짜 볼트가 있으면 bolt_name_keywords 에 그 말을 넣으세요)")
        if wide:
            log.w("    이름은 볼트인데 모양이 너무 넓음 %d 개:" % len(wide))
            for item in wide[:6]:
                log.w("      - %-40s %s" % (item["base_name"][:40],
                                           item["reason"][len("볼트라기엔 넓음 "):]))

        moved = [bolt for bolt in bolts if bolt.get("position_from") == "형상"]
        log.w("")
        log.w("  볼트 위치: 자리표 그대로 %d, 형상으로 다시 잡음 %d"
              % (sum(1 for b in bolts if b.get("position_from") == "자리표"),
                 len(moved)))
        if moved:
            offsets = sorted(bolt.get("position_offset") or 0.0
                             for bolt in moved)
            log.w("  [주의] 자리표가 형상과 %.0f ~ %.0f mm 어긋난 볼트가 %d 개."
                  % (offsets[0], offsets[-1], len(moved)))
            log.w("         하위 어셈블리 안의 볼트는 자리표가 상위 기준이 아닐 수")
            log.w("         있습니다. 형상 한가운데로 옮겨서 판정했습니다.")

        axes = {}
        for bolt in bolts:
            axes[bolt.get("axis_from") or "?"] = \
                axes.get(bolt.get("axis_from") or "?", 0) + 1
        log.w("")
        log.w("  축을 어디서 얻었는가: %s"
              % ", ".join("%s %d" % (key, axes[key]) for key in sorted(axes)))
        log.w("  (형상 = top 어셈블리 좌표의 볼트 형상에서 구한 축. 부품 파일의")
        log.w("   좌표축은 볼트가 꽂힌 방향과 상관이 없어서 쓰지 않습니다.)")
        families, kinds = axis_families(bolts)
        log.w("  축 방향 (top 좌표, 부호 무시): %s%s"
              % (", ".join("%s %d" % (direction_text(direction), count)
                           for direction, count in families),
                 (" 외 %d 가지" % (kinds - len(families)))
                 if kinds > len(families) else ""))
        differ = [bolt for bolt in bolts if frame_disagrees(bolt)]
        framed = [bolt for bolt in bolts if frame_disagrees(bolt) is not None]
        if framed:
            log.w("  부품 좌표계 축이 형상 축과 다른 볼트: %d / %d"
                  % (len(differ), len(framed)))
            if differ:
                log.w("  (GetPosition 의 회전행렬이 top 기준이 아닌 것입니다 -"
                      " 좌표계를 믿었다면 이 볼트들이 빠졌습니다)")
        if axes.get("기본:Z", 0) > len(bolts) * 0.3:
            log.w("  [주의] 자동으로 못 고른 볼트가 많습니다. 머리가 넓고 짧아")
            log.w("         1·2등 길이가 비슷한 경우입니다. bolt_axis 를 직접")
            log.w("         주거나 bolt_axis_ratio 를 낮춰 보세요.")

        unknown = by_size.get("(규격 못 읽음)")
        if unknown:
            log.w("")
            log.w("  규격을 못 읽은 볼트 예시:")
            for bolt in unknown[:10]:
                log.w("    - %s" % bolt["name"])
            log.w("  이름에 M3 처럼 규격이 없으면 part_number_to_size 에 품번을 적어 주세요.")

    # ---------------------------------------------------------------- [3]
    with_box = sum(1 for item in entries if item.get("box"))
    coverage = with_box / float(len(entries)) if entries else 0.0

    if coverage < 0.5:
        log.section("[3] 조인트 목록 - 만들지 않았습니다")
        log.w("  경계상자를 %d / %d 개만 구했습니다 (%.0f%%)."
              % (with_box, len(entries), coverage * 100))
        log.w("")
        log.w("  경계상자가 없으면 볼트가 어느 부품을 관통하는지 알 수 없습니다.")
        log.w("")
        log.w("  가장 흔한 원인은 **설계 부품이 형상까지 로드되어 있지 않은 것**")
        log.w("  입니다. 로드되지 않은 부품은 바디가 없어 상자도 면도 못 읽습니다.")
        if is_cae_part(part):
            log.w("")
            log.w("  [!] 지금 잡은 것은 설계 어셈블리가 아니라 **이상화 · FEM 쪽**")
            log.w("      (%s) 입니다. 설계 어셈블리가 형상까지"
                  % os.path.basename("%s" % (get_attr(part, "FullPath") or "?")))
            log.w("      로드되지 않아 그것밖에 없었던 것입니다.")
        log.w("")
        log.w("  이렇게 해 보세요:")
        log.w("    1. File -> Open 에서 구조 설계 top assembly(.prt)를 고르고,")
        log.w("       Options 의 로드 방식을 **Fully Load** 로 해서 엽니다.")
        log.w("    2. 그 상태로 .sim 을 열고 (또는 그대로) 저널을 실행합니다.")
        log.w("  맨 위 '어셈블리 후보' 목록에서 바디 수가 0 이 아닌 설계 .prt 가")
        log.w("  보이면 제대로 로드된 것입니다. [5] 에 실패 사유가 종류별로 있습니다.")
        log.w("")
        joints, unusable = {}, []
        orphans = []
        thermal_names = None
        log.section("[5] 진단 - 어떤 방법이 통했는가")
        report_diagnostics(log, entries, notes, box_errors, prototype_types,
                           session_uf, SAMPLE_BODY[0] if SAMPLE_BODY else None)
        log.section("결과 파일")
        export(part, config, entries, bolts, joints, orphans, unusable, [], log)
        log.w("")
        log.w("아무것도 만들지 않았습니다. 모델은 그대로입니다.")
        return

    # .sim 으로 이미 걸렀으면 thermal_parts.csv 는 볼 필요가 없다.
    thermal_names = None if applied else load_thermal_parts(part, log)

    watch.lap("부품 · 볼트 읽기")
    face_stats = {}
    for item in contact_parts:
        item["faces"] = planar_faces_of(item, config, face_stats)
        # 꼭짓점으로 구한 상자는 둥근 부품에서 한쪽으로 치우친다 - 원까지 넓힌다
        grow_box_by_circles(item)
    planar_total = sum(len(item["faces"]) for item in contact_parts)
    watch.lap("면 읽기 (%d 개)" % sum(len(item.get("face_points") or ())
                                    for item in contact_parts))
    planar_codes = learn_face_types()
    log.w("  면 종류   : 평면 = %s  (꼭짓점으로 맞춰 보고 배움 - 평면은 구멍 벽에서 뺌)"
          % (", ".join(planar_codes) or "모름"))

    # 위치를 구멍 중심에 맞추고 -> 축을 구멍으로 검증하고 -> 다시 맞춘다.
    # 축 검증은 중심이 맞아야 원 검사가 통하고, 중심은 축이 맞아야 찾는다.
    if config.get("hole_center", True):
        center_on_holes(bolts, contact_parts, config)
    if config.get("axis_probe", True):
        axis_changes = probe_axes(bolts, contact_parts, config)
    # 볼트 위치를 구멍들의 중심으로 맞춘다 (원 반지름을 읽을 수 있을 때)
    if config.get("hole_center", True):
        center_on_holes(bolts, contact_parts, config)
    centred = sum(1 for bolt in bolts
                  if bolt.get("position_from") == "구멍 중심")
    if centred:
        shifts = sorted(bolt.get("hole_center_shift") or 0.0 for bolt in bolts
                        if bolt.get("position_from") == "구멍 중심")
        log.w("  볼트 위치 : %d 개를 구멍 중심으로 옮김 (%.1f ~ %.1fmm)"
              % (centred, shifts[0], shifts[-1]))
    moved = sum(axis_changes.values())
    log.w("  볼트 축   : 그대로 %d, 구멍이 더 잘 맞는 방향으로 바꿈 %d%s"
          % (len(bolts) - moved, moved,
             (" (%s)" % ", ".join("%s %d" % (key, axis_changes[key])
                                  for key in sorted(axis_changes)))
             if axis_changes else ""))

    # 와셔. 구조물은 볼트와 와셔를 함께 체결하고, 커넥터는 보통 와셔 없이
    # 체결한다 (그리고 열모델에서 빠진다). 축을 정한 **뒤에** 축 위의 와셔를 찾는다.
    for bolt in bolts:
        bolt["washers"] = washers_on_axis(bolt, washers, config)
    with_washer = sum(1 for bolt in bolts if bolt["washers"])
    ratio = with_washer / float(len(bolts)) if bolts else 0.0
    config["washers_modeled"] = bool(washers) and ratio >= float(
        config.get("washer_min_ratio", 0.3))
    if washer_mode in ("true", "on", "켬"):
        config["washer_only_active"] = True
    elif washer_mode in ("false", "off", "끔"):
        config["washer_only_active"] = False
    else:
        config["washer_only_active"] = config["washers_modeled"]
    log.w("  와셔      : 볼트 %d 개 중 %d 개에 와셔가 함께 있음 (와셔 부품 %d 개)"
          % (len(bolts), with_washer, len(washers)))
    if config.get("washer_only_active"):
        log.w("            -> 와셔 없는 볼트 %d 개는 커넥터 등으로 보고 뺍니다"
              " (washer_only: %s)" % (len(bolts) - with_washer, washer_mode))
    elif not washers:
        log.w("            -> 와셔가 모델에 없어 거르지 않습니다")
    else:
        log.w("            -> 거르지 않습니다 (washer_only: %s%s)"
              % (washer_mode, ", 와셔 있는 볼트가 %.0f%% 미만이라"
                 % (float(config.get("washer_min_ratio", 0.3)) * 100)
                 if washer_mode == "auto" else ""))
    log.w("  평면 면   : %d 개 (구조 부품·심 %d 개에서)"
          % (planar_total, len(contact_parts)))
    if face_stats:
        log.w("  면 제외   : %s"
              % ", ".join("%s %d" % (k, face_stats[k]) for k in sorted(face_stats)))
    if not planar_total:
        log.w("  [주의] 평면 면을 하나도 못 얻었습니다. 조인트를 만들 수 없습니다.")

    # 같은 자리의 구버전 · 중복 인스턴스를 먼저 뺀다. 한 번 훑어 겹친
    # 쌍을 찾고, 이름으로도 확인되는 것만 뺀 뒤 본 판정을 한다. 이것을
    # 안 하면 억제 안 된 구버전이 있는 볼트마다 접촉이 전부 버려진다.
    superseded = {}
    if config.get("prefer_newer_version", True) and bolts:
        saved = [dict((key, bolt.get(key)) for key in TRIAL_KEYS)
                 for bolt in bolts]
        try:
            joints_from_holes(bolts, contact_parts, config, Silent(), set())
            superseded = superseded_parts(bolts, entries)
        finally:
            for bolt, state in zip(bolts, saved):
                bolt.update(state)
        if superseded:
            for item in entries:
                if item["name"] in superseded:
                    item["category"] = "superseded"
                    item["reason"] = superseded[item["name"]]
            structures = [item for item in entries
                          if item["category"] == "structure"]
            shims = [item for item in entries if item["category"] == "shim"]
            absent = [item for item in entries if item["category"] == "absent"]
            hardware = [item for item in entries
                        if item["category"] == "hardware"]
            contact_parts = structures + shims + absent + hardware

    # 여러 방식을 나란히 돌리고, 정답지가 있으면 채점해서 가장 나은 것을
    # 고른다. 폐쇄망이라 한 번 왕복에 방식 하나씩 시험할 수가 없다.
    known, known_bad = known_pairs(config, entries)
    found = scores = chosen = None
    run_config = config
    # 조립 구속조건. 볼트를 어느 구멍에 물렸는지 설계자가 정한 것이다.
    links, link_stats = constraint_links(part, entries)
    k_pairs, k_partners = constraint_pairs(links or {}, entries)
    # 점 포함 검사(재료, 방식 U)를 어느 좌표로 물을지 볼트 자신으로 확인한다
    decide_containment(bolts, config)
    auto = ("%s" % config.get("joint_method", "auto")).lower() == "auto"
    steered = False
    if config.get("compare_methods", True):
        found = run_methods(bolts, contact_parts, config)
        if k_pairs:
            found["K"] = set(k_pairs)
        if known:
            chosen, scores = pick_method(found, known, config)
        if (auto and chosen and len(known) >= int(
                config.get("auto_pick_min_known", 5))):
            run_config = dict(config)
            run_config["joint_method"] = chosen
            steered = True
        else:
            chosen = None if not known else chosen
            # 정답지로 고르지 못하면: 재료 검사(U)가 구멍(A)보다 쌍을 더
            # 찾았을 때 U 를 쓴다. U 는 면을 읽지 않고 볼트를 두른 재료를
            # NX 에 직접 물으므로, 구멍 면을 못 읽거나 탭 구멍이 모델에 없어도
            # 찾는다.
            if (auto and CONTAIN["mode"] and config.get("material_auto", True)
                    and len(found.get("U") or ()) > len(found.get("A") or ())):
                run_config = dict(config)
                run_config["joint_method"] = "U"
                config["_material_switch"] = (len(found.get("A") or ()),
                                              len(found.get("U") or ()))

    joints, unusable, funnel, filter_stats, near_misses, method = detect_joints(
        bolts, contact_parts, run_config, log, notes)
    watch.lap("볼트 판정 (%d 개)" % len(bolts))
    if steered:
        method["picked"] = scores[chosen][3]
    if config.get("_material_switch"):
        method["material_switch"] = config["_material_switch"]

    # 설계에서 서로 맞닿은 부품 면 - nx_radiation_groups.py 가 Radiation 그룹에서 빼고,
    # 볼트가 없는 구조 부품 쌍은 본딩 조인트가 된다
    bonds = []
    if config.get("design_contacts", True):
        clock = time.time()
        config["_contacts"] = design_contacts(
            [item for item in contact_parts if item["category"] != "hardware"],
            config)
        config["_contact_seconds"] = time.time() - clock
        bonds = bond_joints(joints, config["_contacts"], entries, config)
        touched = set()
        for patch in list(config["_contacts"]) + list(config.get("_near_contacts") or []):
            touched.update((patch["first"], patch["second"]))
        # 열모델 목록이 있으면 거기 있는 부품만 (find_orphans 와 같게 - 이상화로 빠진 부품은 소음)
        config["_no_contact"] = sorted(
            item["name"] for item in structures if item["name"] not in touched
            and (thermal_names is None or item["name"].upper() in thermal_names))
    config["_bonds"] = bonds
    watch.lap("설계 접촉면 · 본딩")

    log.section("[3] 조인트 목록")

    # 결과가 적을 때 어디서 사라졌는지 한눈에 보이도록 여기에 둔다.
    log.w("  어셈블리  : %s"
          % os.path.basename("%s" % (get_attr(part, "FullPath")
                                     or get_attr(part, "Name") or "?")))
    distinct = len(set(item["base_name"] for item in structures))
    log.w("  재료      : 구조 부품 %d (이름 %d 종), 볼트 %d, 심 %d, 와셔/너트 %d,"
          " 평면 면 %d"
          % (len(structures), distinct, len(bolts), len(shims), len(hardware),
             planar_total))
    # .sim 에서 실행하면 설계 부품이 로드되어 있지 않을 수 있다.
    # 그때는 부품 수 자체가 적게 잡히므로 여기서 바로 보이게 한다.
    loaded = sum(1 for item in entries if item.get("body_count"))
    log.w("  로드 상태 : 바디를 가진 부품 %d / %d" % (loaded, len(entries)))
    if entries and loaded < len(entries) * 0.8:
        log.w("  [주의] 로드되지 않은 부품이 많습니다. 설계 어셈블리를")
        log.w("         Fully Load 로 열면 조인트가 더 잡힐 수 있습니다.")
    if face_stats:
        log.w("  면 제외   : %s"
              % ", ".join("%s %d" % (k, face_stats[k])
                          for k in sorted(face_stats)))
    # 어느 방식으로 판정했는지가 결과를 믿을지 말지를 정한다
    if method.get("picked") is not None:
        log.w("  판정 방식 : %s %s - 정답지로 채점해서 가장 나은 것을 고름"
              " (F1 %.2f, [8] 참고)"
              % (method["code"], method["method"], method["picked"]))
    elif method.get("material_switch"):
        log.w("  판정 방식 : U 재료 (점 포함 검사) - 구멍(A) 이 %d 쌍, 재료(U) 가 "
              "%d 쌍이라 U 를 씀" % method["material_switch"])
        log.w("              볼트 둘레의 점이 부품 바디 안인지 NX 에 직접 물어,"
              " 볼트를 두른 부품을 찾음")
    elif method.get("forced") and method.get("code") not in ("A", "P"):
        log.w("  판정 방식 : %s %s - 설정으로 지정" % (method["code"],
                                                 method["method"]))
    elif method["method"] == "구멍":
        log.w("  판정 방식 : 구멍 - 볼트가 구멍을 지나는 부품만 조인트의 끝")
        if method.get("met"):
            log.w("              볼트 %d 개 중 %d 개가 구멍 벽을 찾음"
                  % (method["met"], method["walled"]))
    else:
        log.w("  판정 방식 : 평면 (면의 테두리 상자)%s"
              % (" - 구멍을 거의 못 읽어서 물러남" if method.get("fallback")
                 else " - 설정으로 지정"))
        if method.get("fallback"):
            log.w("  [주의] 이 NX 에서는 구멍 옆면의 꼭짓점이 읽히지 않습니다")
            log.w("         (볼트 %d 개 중 %d 개만 구멍 벽을 찾음). 평면 방식은"
                  % (method.get("met", 0), method.get("walled", 0)))
            log.w("         틀린 조인트를 만든다는 것을 이미 확인해서, 결과를")
            log.w("         전부 '낮음' 으로 두었습니다. 자동으로 만들지 않습니다.")
    if superseded:
        log.w("  구버전 · 중복으로 보고 뺀 부품 %d 개 (같은 자리 + 이름으로 확인):"
              % len(superseded))
        by_item = dict((item["name"], item) for item in entries)
        for name in sorted(superseded)[:8]:
            item = by_item.get(name) or {}
            log.w("    - %-30s %s" % (name[:30], superseded[name][:60]))
            design = item.get("design_name") or name
            where = assembly_path(item.get("component"))
            if design != name or where:
                log.w("      (설계 부품: %s%s)"
                      % (design[:40], ", 위치: %s" % where[-50:] if where else ""))
        if len(superseded) > 8:
            log.w("    ... 외 %d 개" % (len(superseded) - 8))
        log.w("  (모델에서 구버전을 억제하시면 이 목록은 사라집니다)")
    log.w("  단계별    :")
    for key, value in funnel.items():
        if key != "볼트":
            log.w("    %s : %d" % (key, value))
    if filter_stats:
        log.w("  걸러낸 이유 : %s"
              % ", ".join("%s %d" % (k, filter_stats[k])
                          for k in sorted(filter_stats)))
    log.w("")
    if not joints:
        log.w("  조인트를 만들지 못했습니다.")
        log.w("  볼트는 찾았지만 관통하는 부품을 알아내지 못한 경우입니다.")
        log.w("  [5] 의 진단을 확인하세요.")
    else:
        used = set()
        for joint in joints.values():
            for bolt in joint["bolts"]:
                used.add(get_attr(bolt["component"], "Tag"))
        in_joints = set()
        for joint in joints.values():
            in_joints.add(joint["primary"])
            in_joints.add(joint["secondary"])
        log.w("  조인트 %d 개, 볼트 %d 개 사용, 조인트에 등장한 구조 부품 %d / %d"
              % (len(joints), len(used), len(in_joints), len(structures)))
        if structures and len(in_joints) < len(structures) * 0.6:
            log.w("  [주의] 상당수의 구조 부품이 어느 조인트에도 없습니다.")
            log.w("         진짜 볼트 누락인지, 판정이 놓친 것인지")
            log.w("         [4] 의 고아 부품 목록으로 확인해 주세요.")

        mark_conflicts(joints, bolts)
        by_name = dict((item["name"], item) for item in entries)
        buckets = {"생성대상": [], "확인필요": [], "제외": [], "미확인": []}
        for index, key in enumerate(sorted(joints), start=1):
            joint = joints[key]
            joint["index"] = index
            if fem_map["status"] == "적용":
                joint["status"] = "생성대상"
            else:
                joint["status"] = classify_joint(joint, thermal_names)
            joint["confidence"], joint["why"] = joint_confidence(joint, config)
            # 근거가 약한 것은 만들지 않고 사람에게 넘긴다. 틀린 경계조건은
            # 빠진 경계조건보다 고치기 어렵다.
            if joint["confidence"] == "낮음" and joint["status"] in ("생성대상",
                                                                    "미확인"):
                joint["status"] = "확인필요"
            buckets[joint["status"]].append(joint)

        grades = {}
        for joint in joints.values():
            grades[joint["confidence"]] = grades.get(joint["confidence"], 0) + 1
        # 손으로 센 개수와 맞추려면 이게 보여야 한다. merge_sizes_per_pair 를
        # 끄면 한 쌍이 M3·M4 로 체결된 곳은 커플링이 2개가 된다. 같은 부품
        # 파일의 두 인스턴스(A1, A2)는 이름이 같아도 다른 쌍이다 - 키로 가른다.
        pairs = {}
        for key in joints:
            tags = key[0] if key and isinstance(key[0], tuple) else key
            pairs[tags] = pairs.get(tags, 0) + 1
        split = [key for key in pairs if pairs[key] > 1]
        if split:
            log.w("    같은 쌍인데 규격이 달라 나뉜 것: %d 쌍 -> 조인트 %d 개"
                  % (len(split), sum(pairs[key] for key in split)))
            log.w("    (한 쌍에 커플링 하나를 원하시면 config 의")
            log.w("     merge_sizes_per_pair 를 true 로 두세요)")
        log.w("    신뢰도: %s"
              % ", ".join("%s %d" % (key, grades[key])
                          for key in ("높음", "보통", "낮음") if key in grades))
        # (3.13) 볼트 중심 · A 구멍 · B 구멍이 한 축 위인 조인트
        centred = {}
        for joint in joints.values():
            status = (joint.get("coaxial") or {}).get("status", "모름")
            centred[status] = centred.get(status, 0) + 1
        log.w("    중심 (볼트 축 · A 구멍 · B 구멍, %.2fmm 안): %s"
              % (float(config.get("coaxial_tolerance", 0.1)), ", ".join(
                  "%s %d" % (key, centred[key]) for key in ("일치", "어긋남", "모름")
                  if key in centred)))

        if fem_map["status"] == "적용":
            log.w("    열모델(FEM) 대조 적용 - 조인트는 전부 FEM 있는 부품끼리입니다")
        elif thermal_names is not None:
            log.w("    생성대상 (양쪽 다 열모델에 있음)  : %d"
                  % len(buckets["생성대상"]))
            log.w("    확인필요 (한쪽만 있음)            : %d"
                  % len(buckets["확인필요"]))
            log.w("    제외     (양쪽 다 없음 - 이상화)  : %d"
                  % len(buckets["제외"]))

        shim_notes = []
        for status in ("생성대상", "미확인", "확인필요"):
            group = buckets[status]
            if not group:
                continue
            log.w("")
            if status == "확인필요":
                log.w("  [확인필요] 한쪽만 열모델에 있습니다.")
                log.w("  이상화로 빠진 것인지, 이름이 달라 못 찾은 것인지 봐 주세요.")
            for joint in group:
                mark = ""
                if status == "확인필요" and thermal_names is not None:
                    missing = [name for name in (joint["primary"], joint["secondary"])
                               if name.upper() not in thermal_names]
                    mark = "   (열모델에 없음: %s)" % ", ".join(missing)
                per_bolt, total, note = joint_conductance(joint, config)
                if total is None:
                    value_text = ""
                else:
                    value_text = "  %.4g W/K" % total
                if joint.get("shims"):
                    mark = "   (심 %s 포함)" % "/".join(joint["shims"][:2]) + mark
                    shim_notes.append((joint["index"], note))
                # (3.14) 조인트마다 신뢰도 (높음 · 보통 · 낮음) - 아래 [ ] 줄이 그 까닭
                log.w("  TC%03d  %-24s <-> %-24s  %s x %d%s  신뢰도 %s%s"
                      % (joint["index"], joint["primary"][:24],
                         joint["secondary"][:24], size_label(joint["size"]),
                         len(joint["bolts"]), value_text,
                         joint.get("confidence") or "?", mark))
                evidence = joint.get("evidence")
                if evidence:
                    log.w("         근거 %s: %s"
                          % (evidence[0][:28], evidence[1][:110]))
                centered = coaxial_text(joint)
                if centered:
                    log.w("         %s" % centered)
                designs = [(by_name.get(name) or {}).get("design_name") or name
                           for name in (joint["primary"], joint["secondary"])]
                if designs != [joint["primary"], joint["secondary"]]:
                    log.w("         설계 이름: %s / %s"
                          % (designs[0][:40], designs[1][:40]))
                for why in joint.get("why") or []:
                    log.w("         [%s] %s" % (joint["confidence"], why))

        if shim_notes:
            log.w("")
            log.w("  심이 낀 조인트는 **볼트 저항 + 심 저항**으로 계산했습니다.")
            log.w("  (R = 1/C_볼트 + t/(k·A), C = 1/R). 근거는 이렇습니다:")
            for index, note in shim_notes:
                log.w("    TC%03d  %s" % (index, note))
            log.w("  k(열전도율)·A(넓이)가 실제와 다르면 config 의")
            log.w("  shim_conductivity · shim_area 로 바로잡거나,")
            log.w("  아예 shim_resistance 에 저항값을 직접 넣으세요.")

    # 본딩 조인트 - 볼트 없이 맞닿은 구조 부품 쌍 (조인트 목록에 볼트 조인트 다음 번호로)
    if bonds:
        log.w("")
        log.w("  본딩 조인트 %d 쌍 - 볼트 없이 맞닿은 구조 부품 (설계 접촉면). 본드 열저항"
              " R = t / (k A): k %.3g W/mK, 두께 t %.3g mm (bond_conductivity ·"
              " bond_thickness), A = 맞닿은 넓이"
              % (len(bonds), float(config.get("bond_conductivity", 0.29)),
                 float(config.get("bond_thickness", 0.2))))
        for number, bond in enumerate(bonds, start=len(joints) + 1):
            depths = bond.get("depths") or {}
            log.w("  TC%03d  %-24s <-> %-24s  BOND  넓이 %.1f mm2%s%s%s"
                  % (number, bond["first"][:24], bond["second"][:24], bond["area"],
                     "" if bond["value"] is None else "  %.4g W/K" % bond["value"],
                     "  (원통 접촉면 %d 곳)" % bond["curved"]
                     if bond.get("curved") else "",
                     "  (TEC)" if bond.get("tec") else ""))
            # 설계의 틈과 두께 - FEM (중립면) 에서는 두 층 사이가 두께의 반씩 벌어진다
            log.w("         설계 틈 %.2f mm, 두께 %s / %s mm"
                  % (bond["gap"], "%.1f" % depths[bond["first"]]
                     if bond["first"] in depths else "?",
                     "%.1f" % depths[bond["second"]]
                     if bond["second"] in depths else "?"))
            places = bond.get("places") or []
            if places:
                log.w("         접촉 위치: %s%s" % ("; ".join(
                    "(%.1f, %.1f, %.1f) %s %.0f mm2" % (
                        tuple(point) + ("원통 r %.2f 축 %s" % (radius or 0.0,
                                                           signed_direction_text(normal))
                                        if shape == "cylinder" else
                                        "평면 %s" % signed_direction_text(normal), area))
                    for area, point, shape, radius, normal in places[:3]),
                    " 외 %d 곳" % (len(places) - 3) if len(places) > 3 else ""))
    elif config.get("bond_joints", True) and config.get("_contacts") is not None:
        log.w("")
        log.w("  본딩 조인트 없음 - 볼트 없이 맞닿은 구조 부품 쌍이 없습니다")
    tec_report = config.get("_tec") or []
    if tec_report:
        log.w("")
        log.w("  TEC 부품 %d 개 (이름에 %s) - 두 면 (Hot · Cold Side) 을 마주 보는 구조 부품과"
              " 본딩, 틈 %.1f mm 까지 (tec_max_gap)"
              % (len(tec_report), " · ".join("%s" % word for word in (
                  config.get("tec_names") or ["TEC"])),
                 float(config.get("tec_max_gap", 2.0))))
        for entry in tec_report:
            if entry.get("why"):
                log.w("    %-24s %s" % (entry["name"][:24], entry["why"]))
                continue
            for number, side in enumerate(entry["sides"]):
                head = entry["name"][:24] if number == 0 else ""
                if side["how"]:
                    text = "%s 틈 %.2f mm, 넓이 %.0f mm2 (%s)" % (
                        ", ".join(side["partners"]), side["gap"] or 0.0, side["area"],
                        "설계 접촉면" if side["how"] == "설계 접촉" else "TEC 규칙")
                elif side["nearest"] and side["nearest"][1] > float(
                        config.get("tec_max_gap", 2.0)):
                    text = ("본딩 안 함 - 가장 가까운 마주 보는 면 %s 이 %.2f mm (tec_max_gap"
                            " 밖)" % side["nearest"])
                elif side["nearest"]:
                    text = ("본딩 안 함 - 마주 보는 면 %s (%.2f mm) 과 윤곽이 겹치지 않음"
                            % side["nearest"])
                else:
                    text = "본딩 안 함 - 마주 보는 구조 부품 면이 없음"
                log.w("    %-24s 면 %-4s : %s" % (head, signed_direction_text(side["direction"]),
                                                 text))

    # ---------------------------------------------------------------- [4]
    orphans = find_orphans(structures, joints, thermal_names,
                           set(name for bond in bonds
                               for name in (bond["first"], bond["second"])))
    log.section("[4] 확인이 필요한 곳")
    if orphans:
        log.w("  어느 조인트에도 나타나지 않는 부품 %d 개%s:"
              % (len(orphans),
                 " (열모델에 있는 것만)" if thermal_names is not None else ""))
        log.w("  (볼트를 모델에 안 넣었을 가능성이 높습니다)")
        for name in orphans:
            log.w("    - %s" % name)
    else:
        log.w("  모든 구조 부품이 최소 하나의 조인트에 들어 있습니다.")

    bodiless = [item for item in entries if not item.get("body_count")]
    if bodiless:
        log.w("")
        log.w("  형상을 읽지 못한 부품 %d / %d 개:" % (len(bodiless), len(entries)))
        log.w("  (이 부품이 조인트의 한쪽이면 볼트가 면을 하나밖에 못 만납니다)")
        kinds = {}
        for item in bodiless:
            kinds.setdefault(item["base_name"], 0)
            kinds[item["base_name"]] += 1
        for name in sorted(kinds, key=lambda k: -kinds[k])[:15]:
            log.w("    %-50s %d" % (name[:50], kinds[name]))
        if len(kinds) > 15:
            log.w("    ... 외 %d 종" % (len(kinds) - 15))
        log.w("  로드되지 않았거나 참조 세트에서 빠진 부품입니다.")

    if face_stats:
        log.w("")
        log.w("  면을 걸러낸 이유: %s"
              % ", ".join("%s %d" % (k, face_stats[k])
                          for k in sorted(face_stats)))
        if face_stats.get("면 한도에 걸림"):
            log.w("  [주의] 면이 너무 많아 일부만 본 부품이 있습니다.")
            log.w("         max_faces_per_part 를 키우세요.")
        if face_stats.get("꼭짓점 부족"):
            log.w("  '꼭짓점 부족' 은 테두리가 원뿐인 면입니다 (원형 패드 등).")
            log.w("  이런 면은 법선을 구할 수 없어 판정에서 빠집니다.")

    meshed_shims = []
    if thermal_names is not None:
        meshed_shims = sorted(set(item["base_name"] for item in shims
                                  if item["base_name"].upper() in thermal_names))
    if meshed_shims:
        log.w("")
        log.w("  [주의] 심으로 분류했는데 열모델에도 들어 있는 부품 %d 개:"
              % len(meshed_shims))
        for name in meshed_shims[:10]:
            log.w("    - %s" % name[:60])
        log.w("  메시가 따로 있다면 저항으로 접지 말고 구조 부품으로 두어야 합니다.")
        log.w("  config 의 shim_keywords 에서 그 말을 빼 주세요.")

    # 와셔 없어 뺀 볼트는 실패가 아니다. 무엇에 박혀 있었는지만 보여 준다 -
    # 커넥터 · FEM 없는 부품이면 맞게 뺀 것이다.
    no_washer = [bolt for bolt in unusable if bolt.get("no_washer")]
    unusable = [bolt for bolt in unusable if not bolt.get("no_washer")]
    if no_washer:
        log.w("")
        log.w("  와셔가 없어 뺀 볼트 %d 개 (커넥터 등으로 봄) - 축 가까이에 있는 것:"
              % len(no_washer))
        kinds = {}
        for bolt in no_washer:
            around = around_axis(bolt, entries, config, limit=1)
            key = around[0][0] if around else "(아무것도 없음)"
            kinds[re.sub(r"#\d+$", "", key)] = \
                kinds.get(re.sub(r"#\d+$", "", key), 0) + 1
        for name in sorted(kinds, key=lambda k: -kinds[k])[:10]:
            log.w("    %-50s 볼트 %d 개" % (name[:50], kinds[name]))
        log.w("  여기에 FEM 있는 구조 부품(표시 없는 이름)이 많으면 와셔가 모델에서")
        log.w("  빠진 것입니다. 그때는 washer_only 를 false 로 두세요 ([8] 의 N 방식).")

    if unusable:
        log.w("")
        log.w("  조인트를 만들지 못한 볼트 %d / %d 개." % (len(unusable), len(bolts)))
        log.w("  **조인트가 실제보다 적다면 답은 거의 여기 있습니다.**")
        log.w("  (예시 아래 줄은 볼트 축 가까이에 있는 것 전부와 축까지의 거리.")
        log.w("   표시 없는 이름 = FEM 있는 부품. 거기에 짝이 보이면 구멍을 못 읽은 것)")
        reasons = {}
        for bolt in unusable:
            stem = re.sub(r"\([^)]*\)", "(...)", bolt.get("fail") or "사유 없음")
            stem = re.sub(r"[\d.]+", "#", stem)
            reasons.setdefault(stem, []).append(bolt)
        for stem in sorted(reasons, key=lambda k: -len(reasons[k])):
            group = reasons[stem]
            log.w("    %-46s %d 개" % (stem[:46], len(group)))
            for bolt in group[:3]:
                log.w("       예: %-34s (만난 부품: %s)"
                      % (bolt["name"][:34],
                         ", ".join(bolt.get("pierced") or []) or "없음"))
                around = around_axis(bolt, entries, config)
                if around:
                    log.w("           축 가까이: %s"
                          % ", ".join("%s %.1fmm" % (name[:28], distance)
                                      for name, distance in around)[:120])

        # 구멍을 못 찾은 볼트들을 원인별로 한 줄에. 가장 가까운 꼭짓점이
        # 반경의 몇 배인지로 가른다.
        holeless = [bolt for bolt in unusable if bolt.get("nearest")]
        if holeless:
            buckets = {"반경 조금 밖 (구멍이 더 큼)": 0,
                       "한참 멀리 (볼트 위치·축 의심)": 0,
                       "꼭짓점 없음": 0}
            for bolt in holeless:
                distance = bolt["nearest"][0][1]
                limit = bolt.get("hole_radius") or 1.0
                if distance is None:
                    buckets["꼭짓점 없음"] += 1
                elif distance <= limit * 3.0:
                    buckets["반경 조금 밖 (구멍이 더 큼)"] += 1
                else:
                    buckets["한참 멀리 (볼트 위치·축 의심)"] += 1
            log.w("  구멍을 못 찾은 볼트 %d 개 - 후보 부품의 가장 가까운 꼭짓점이:"
                  % len(holeless))
            for key, count in buckets.items():
                if count:
                    log.w("    %-32s %d 개" % (key, count))

        # 실패가 특정 볼트 **종류**에 몰려 있으면 그 부품 파일의 문제다
        # (축 관례가 다르거나, 형상이 없거나). 고르게 퍼져 있으면 아니다.
        by_kind = {}
        for bolt in unusable:
            by_kind.setdefault(bolt["base_name"], []).append(bolt)
        total_kind = {}
        for bolt in bolts:
            total_kind[bolt["base_name"]] = total_kind.get(bolt["base_name"], 0) + 1
        ordered = sorted(by_kind, key=lambda k: -len(by_kind[k]))
        log.w("  실패가 몰린 볼트 종류 (전체 중 몇 개가 실패했는지):")
        for name in ordered[:8]:
            log.w("    %-40s %d / %d   축 %s"
                  % (name[:40], len(by_kind[name]), total_kind.get(name, 0),
                     by_kind[name][0].get("axis_from") or "?"))
            # 구멍을 못 찾은 이유를 숫자로 - 후보 부품의 가장 가까운 꼭짓점
            sample = next((bolt for bolt in by_kind[name]
                           if bolt.get("nearest")), None)
            if sample is not None:
                log.w("        예 %s: %s  (구멍 반경 %.1fmm)"
                      % (sample["name"][:28], nearest_text(sample["nearest"]),
                         sample.get("hole_radius") or 0.0))
        if len(ordered) > 8:
            log.w("    ... 외 %d 종" % (len(ordered) - 8))
        whole = [name for name in ordered
                 if len(by_kind[name]) == total_kind.get(name, 0)
                 and total_kind.get(name, 0) > 1]
        if whole:
            log.w("  **%d 종은 그 종류 전체가 실패했습니다.**" % len(whole))
            log.w("  한 종류가 통째로 빠지는 것은 볼트마다의 사정이 아니라")
            log.w("  그 부품 파일의 문제입니다 (축 관례가 다르거나 형상이 없음).")
        # 아무 부품도 못 만난 볼트가 **어디에** 있는지. 형상 없는 부품
        # 옆이면 로드 문제이고, 커넥터 옆이면 원래 커플링이 필요 없는 볼트다.
        lonely = [bolt for bolt in unusable if not bolt.get("candidates")]
        if lonely:
            log.w("")
            log.w("  아무 부품도 못 만난 볼트 %d 개 - 바로 옆에 있는 부품:"
                  % len(lonely))
            near = {}
            for bolt in lonely:
                name, how, distance = nearest_part(bolt, entries)
                near.setdefault((name, how), []).append(distance)
            order = sorted(near, key=lambda key: -len(near[key]))
            for key in order[:10]:
                log.w("    %-34s %-8s 볼트 %2d 개  (%.1f mm)"
                      % (key[0][:34], key[1], len(near[key]),
                         min(near[key])))
            if len(order) > 10:
                log.w("    ... 외 %d 곳" % (len(order) - 10))
            log.w("  '형상 없음' 옆이면 그 부품이 로드되지 않은 것이고,")
            log.w("  '형상 있음' 인데 0mm 면 볼트의 도달 범위 판정 문제입니다.")
            log.w("  커넥터처럼 원래 커플링이 필요 없는 곳이면 무시하셔도 됩니다.")
        log.w("  볼트 하나하나는 nx_bolt_scan_bolts.csv 에 있습니다.")

    nested = {}
    for bolt in bolts:
        for pair in bolt.get("nested") or []:
            nested[pair] = nested.get(pair, 0) + 1
    # 볼트 규격별로 축을 두른 구멍의 지름. 관통(호칭보다 조금 큼)과
    # 탭(탭 드릴 ~ 호칭) 두 무리가 보여야 정상이다. 여기서 '안맞음' 이
    # 많으면 tap_ratio · clearance_ratio 를 조정하거나 볼트 규격을 의심한다.
    sizes = {}
    for bolt in bolts:
        diameter = size_diameter(bolt.get("size"))
        for category, hole in bolt.get("wall_sizes") or []:
            if category == "hardware":
                continue
            kind = hole_fit(hole, diameter, config) or "안맞음"
            key = ("%.1f" % hole, kind if kind != "?" else "")
            sizes.setdefault(bolt.get("size") or "?", {})
            sizes[bolt.get("size") or "?"][key] = \
                sizes[bolt.get("size") or "?"].get(key, 0) + 1
    if sizes:
        log.w("")
        log.w("  구멍 지름 분포 (볼트 규격별, 볼트 축을 두른 구멍 벽):")
        for size in sorted(sizes, key=lambda k: size_diameter(k) or 0.0):
            counts = sizes[size]
            order = sorted(counts, key=lambda key: -counts[key])[:6]
            log.w("    %-8s %s" % (size_label(size) if size != "?" else "?",
                                   ", ".join("Ø%s %s x%d" % (key[0], key[1],
                                                             counts[key])
                                             for key in order)))

    if nested:
        log.w("")
        log.w("  다른 부품의 구멍 안에 박힌 부품 %d 쌍 (인서트 · 부싱 · 슬리브):"
              % len(nested))
        for outer, inner in sorted(nested, key=lambda key: -nested[key])[:10]:
            log.w("    %-26s 안에 %-26s 볼트 %d 개"
                  % (outer[:26], inner[:26], nested[(outer, inner)]))
        if ("%s" % config.get("nested_parts", "absorb")).lower() == "separate":
            log.w("  따로 둡니다 (nested_parts: separate) - 박힌 부품도 조인트의 끝.")
        else:
            log.w("  박힌 부품은 바깥 부품의 일부로 봅니다. 브래킷이 인서트 위에")
            log.w("  닿으면 브래킷-패널 조인트입니다. 따로 두려면 [8] 의 G 방식이나")
            log.w("  nested_parts: \"separate\" 를 쓰세요.")

    overlaps = {}
    for bolt in bolts:
        for pair in bolt.get("overlaps") or []:
            overlaps[pair] = overlaps.get(pair, 0) + 1
    if overlaps:
        depth = {}
        for bolt in bolts:
            for pair, value in (bolt.get("overlap_mm") or {}).items():
                depth[pair] = max(depth.get(pair, 0.0), value)
        log.w("")
        log.w("  같은 자리에 두 부품이 있어 조인트로 만들지 않은 쌍 %d 개:"
              % len(overlaps))
        log.w("  (맞닿은 게 아니라 서로 파고들어 있습니다)")
        for pair in sorted(overlaps, key=lambda key: -overlaps[key])[:10]:
            log.w("    %-26s = %-26s %s볼트 %d 개"
                  % (pair[0][:26], pair[1][:26],
                     ("%.1fmm 겹침, " % depth[pair]) if depth.get(pair) else "",
                     overlaps[pair]))
        log.w("  **구버전을 억제하지 않았거나 사본이 남아 있는 것입니다.**")
        log.w("  둘 중 어느 쪽이 맞는지는 형상으로 알 수 없어서, 이 부품들이 끝인")
        log.w("  조인트는 전부 '낮음' 으로 빼 두었습니다. 구버전을 억제하고 다시")
        log.w("  돌리면 저절로 풀립니다.")

    if near_misses:
        log.w("")
        log.w("  틈이 넓어 버린 쌍 (max_contact_gap %.2fmm 초과):"
              % float(config.get("max_contact_gap", 1.0)))
        log.w("  **여기 있는 쌍이 실제 조인트라면 심이 끼었거나 허용치가 좁은 것입니다.**")
        closest = {}
        for first, second, gap in near_misses:
            key = tuple(sorted((first, second)))
            if gap < closest.get(key, 1e9):
                closest[key] = gap
        order = sorted(closest, key=lambda k: closest[k])
        for key in order[:15]:
            log.w("    %-24s <-> %-24s  틈 %.2f mm"
                  % (key[0][:24], key[1][:24], closest[key]))
        if len(order) > 15:
            log.w("    ... 외 %d 쌍 (nx_bolt_scan_check.csv 에 전부 있습니다)"
                  % (len(order) - 15))
        log.w("  심이면 부품 이름에 SHIM 이 들어가는지 보시고,")
        log.w("  이름이 다르면 config 의 shim_keywords 에 그 말을 넣어 주세요.")

    # ---------------------------------------------------------------- [5]
    log.section("[5] 진단 - 어떤 방법이 통했는가")
    report_diagnostics(log, entries, notes, box_errors, prototype_types,
                       session_uf, SAMPLE_BODY[0] if SAMPLE_BODY else None)

    # 바디를 부품 좌표계 그대로 얻은 부품은 어셈블리 안의 위치가 틀린다.
    # 그런 부품은 볼트가 지나가도 엉뚱한 곳에 있어 안 만난다.
    local = [item for item in entries
             if "occurrence 아님" in (item.get("route") or "")]
    if local:
        log.w("")
        log.w("  [주의] 바디를 부품 좌표계로만 얻은 부품 %d 개 - 위치가 틀립니다:"
              % len(local))
        kinds = {}
        for item in local:
            kinds[item["base_name"]] = kinds.get(item["base_name"], 0) + 1
        for name in sorted(kinds, key=lambda k: -kinds[k])[:10]:
            log.w("    %-50s %d" % (name[:50], kinds[name]))

    # (3.5) 숨긴 부품 · 바디 - 화면에서 안 보이는 형상이 접촉 · 조인트를 만들 수 있다
    hidden = [item for item in entries if item.get("hidden")]
    if hidden:
        log.w("")
        log.w("  [참고] 숨긴 (Blank) 부품 · 바디가 있는 부품 %d 개 - 화면에는 없어도 스캔은 읽습니다%s:"
              % (len(hidden), " (skip_hidden_bodies: 숨긴 바디는 뺌)"
                 if config.get("skip_hidden_bodies", False) else
                 " (빼려면 skip_hidden_bodies: true)"))
        for item in hidden[:10]:
            log.w("    %-50s %s" % (item["name"][:50], item["hidden"]))
        if len(hidden) > 10:
            log.w("    외 %d 개" % (len(hidden) - 10))

    uses = sum(len(joint["bolts"]) for joint in joints.values())
    if bolts and uses > len(bolts) * 2:
        log.w("")
        log.w("  [경고] 볼트 %d 개로 접촉면 %d 개를 만들었습니다."
              % (len(bolts), uses))
        log.w("  볼트 1개가 평균 %.1f 개 부품을 관통한다는 뜻이라 과합니다."
              % (uses / float(len(bolts)) + 1))
        log.w("  축 판정이 너무 넉넉한 것 같습니다. 조인트 목록을 믿지 마세요.")

    if config.get("sweep") is not False:
        sweep_settings(bolts, contact_parts, run_config, thermal_names, log)

    report_evidence(log, part, config, entries, bolts, joints, contact_parts)
    # 못 만든 볼트들의 축 근처 면이 어느 규칙에 걸렸는지 - [요약] 한 줄
    config["_face_tally"] = face_verdict_tally(bolts, contact_parts, config)
    config["_contact_parts"] = contact_parts
    config["_material"] = material_tally(bolts, contact_parts, config)
    config["_circles"] = circle_presence(bolts, contact_parts, config)

    graded = compare_with_known(joints, entries, bolts, near_misses, config,
                                log)

    if found is not None:
        if known and scores is None:
            chosen, scores = pick_method(found, known, config)
        report_methods(log, found, known, scores, chosen, config)

    report_constraints(log, links, link_stats, k_partners, k_pairs, joints,
                       known)

    watch.lap("점검 · 보고")
    # 조인트 볼트마다 맞닿은 두 면의 윤곽이 겹친 곳 - 커플링 요소를 그 안으로
    attach_footprints(joints, config)
    watch.lap("면 윤곽")

    report_summary(log, fem_map, entries, bolts, joints, unusable, method,
                   axis_changes, planar_codes, graded, found, scores,
                   link_stats, k_partners, k_pairs, config)

    log.section("결과 파일")
    export(part, config, entries, bolts, joints, orphans, unusable,
           near_misses, log)
    if found is not None:
        export_methods(part, config, found, known, log)
    write_snapshot(part, config, entries, thermal_names, log)
    watch.lap("파일 쓰기")
    log.w("  시간    : %s" % watch.text())

    log.w("")
    log.w("-" * 74)
    log.w("확인해 주실 것:")
    log.w("  1. [3] 의 조인트 목록이 실제와 맞습니까? 몇 %나 잡혔습니까?")
    log.w("  2. [4] 의 고아 부품이 정말 볼트가 빠진 곳입니까?")
    log.w("  3. [2] 에서 규격을 못 읽은 볼트가 많습니까?")
    if not config.get("known_joints"):
        log.w("")
        log.w("  실제로 아는 조인트 몇 쌍을 Coupling/config/bolt_scan.json 의")
        log.w("  known_joints 에 적어 두시면, 다음 실행부터 [7] 에서")
        log.w("  **저널이 스스로 채점하고 못 찾은 이유까지 말해 줍니다.**")
        log.w('  예: "known_joints": [["Bracket_A", "Panel_Top"],')
        log.w('                       ["Panel_Top", "Frame_Main"]]')
    log.w("아무것도 만들지 않았습니다. 모델은 그대로입니다.")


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
