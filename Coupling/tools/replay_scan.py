# -*- coding: utf-8 -*-
"""
NX 없이 볼트 조인트 판정을 다시 돌려 본다.

왜 필요한가
-----------
NX 가 폐쇄망 안에 있으면 한 번 고칠 때마다 사람이 결과를 들고 나왔다
들어갔다 해야 한다. 설정 하나 바꿔 보는 데 왕복 한 번이 든다.

nx_boltscan.py 가 남기는 nx_bolt_scan_snapshot.json 에는 판정에 쓴 형상이
그대로 들어 있다. 그 파일 하나만 들고 나오면, 여기서 **같은 코드로 몇 번이고
다시 판정할 수 있다.** 설정을 바꿔 가며 조인트가 어떻게 달라지는지
NX 를 열지 않고 확인한다.

쓰는 법
-------
  python3 Coupling/tools/replay_scan.py 스냅샷.json
  python3 Coupling/tools/replay_scan.py 스냅샷.json --set max_contact_gap=2.0
  python3 Coupling/tools/replay_scan.py 스냅샷.json --sweep max_contact_gap=0.5,1,2,4
  python3 Coupling/tools/replay_scan.py 스냅샷.json --list        # 조인트 목록까지
"""
from __future__ import print_function

import importlib.util
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.path.dirname(ROOT)
# 저널은 맨 위에서 NXOpen 을 import 한다. NX 밖에서 읽으려면 흉내가 필요하다.
sys.path.insert(0, os.path.join(ROOT, "tests", "fake_nx"))


def load_journal():
    path = os.path.join(REPO, "journal", "nx_boltscan.py")
    spec = importlib.util.spec_from_file_location("bolt_scan_replay", path)
    module = importlib.util.module_from_spec(spec)
    # NX와 tests/fake_nx가 모두 없는 경우에도 스냅샷 판정은 NX API를 쓰지 않는다.
    offline = ("NXOpen" not in sys.modules and
               importlib.util.find_spec("NXOpen") is None)
    if offline:
        from types import ModuleType
        sys.modules["NXOpen"] = ModuleType("NXOpen")
    try:
        spec.loader.exec_module(module)
    finally:
        if offline:
            sys.modules.pop("NXOpen", None)
    return module


class Stub(object):
    """Tag 만 들고 있는 부품 대역. 조인트 키를 만드는 데만 쓰인다."""

    def __init__(self, tag):
        self.Tag = tag


class Quiet(object):
    """저널이 쓰는 로그 자리. 여기서는 조용히 버린다."""

    def __init__(self):
        self.lines = []

    def w(self, text=""):
        self.lines.append(text)

    def section(self, title):
        self.w(title)


def rebuild(snapshot):
    """스냅샷을 저널이 다루는 모양의 부품 목록으로 되돌린다."""
    entries = []
    for record in snapshot["parts"]:
        item = {
            "component": Stub(record["tag"]),
            "name": record["name"],
            "base_name": record.get("base_name") or record["name"],
            "design_name": record.get("design_name") or record["name"],
            "washers": record.get("washers") or [],
            "category": record["category"],
            "is_bolt": record["category"] == "bolt",
            "size": record.get("size"),
            "reason": record.get("reason"),
            "axis_from": record.get("axis_from") or "",
            "point": tuple(record["point"]) if record.get("point") else None,
            "direction": (tuple(record["direction"])
                          if record.get("direction") else None),
            "box": tuple(record["box"]) if record.get("box") else None,
            "body_count": record.get("body_count", 0),
            "points": [tuple(p) for p in record.get("points") or []],
            "face_points": [[tuple(p) for p in points]
                            for points in record.get("face_points") or []],
            "face_types": list(record.get("face_types") or []),
            "bodies": [],
            "faces": [{"origin": tuple(face["origin"]),
                       "normal": tuple(face["normal"]),
                       "box": tuple(face["box"]),
                       "points": [tuple(p) for p in face.get("points") or []]}
                      for face in record.get("faces") or []],
        }
        entries.append(item)
    return entries


def detect(journal, entries, config, thermal_names):
    """저널의 판정을 그대로 한 번 돌린다. (조인트, 못 쓴 볼트, 단계) 를 준다."""
    bolts = [item for item in entries if item["category"] == "bolt"]
    structures = [item for item in entries if item["category"] == "structure"]
    shims = [item for item in entries if item["category"] == "shim"]
    # 열모델(FEM) 에 없어 건너뛰는 부품. 조인트의 끝은 아니지만 사이에 낀다.
    absent = [item for item in entries if item["category"] == "absent"]
    # 와셔 · 너트 · 인서트도 사이에 낀다 (패널에 박힌 인서트, 두 판 사이 와셔)
    hardware = [item for item in entries if item["category"] == "hardware"]

    log = Quiet()
    joints, unusable, funnel, stats, near, info = journal.detect_joints(
        bolts, structures + shims + absent + hardware, config, log, set())

    journal.mark_conflicts(joints, bolts)
    for index, key in enumerate(sorted(joints), start=1):
        joint = joints[key]
        joint["index"] = index
        joint["status"] = journal.classify_joint(joint, thermal_names)
        joint["confidence"], joint["why"] = journal.joint_confidence(
            joint, config)
        if joint["confidence"] == "낮음" and joint["status"] in ("생성대상",
                                                                "미확인"):
            joint["status"] = "확인필요"
    return joints, unusable, funnel, stats, near, bolts, structures


def summarise(joints, unusable, bolts, structures):
    used = set()
    parts = set()
    grades = {}
    for joint in joints.values():
        for bolt in joint["bolts"]:
            used.add(bolt["name"])
        parts.add(joint["primary"])
        parts.add(joint["secondary"])
        grades[joint["confidence"]] = grades.get(joint["confidence"], 0) + 1
    return {
        "조인트": len(joints),
        "볼트 사용": len(used),
        "볼트 전체": len(bolts),
        "부품 참여": len(parts),
        "부품 전체": len(structures),
        "높음": grades.get("높음", 0),
        "보통": grades.get("보통", 0),
        "낮음": grades.get("낮음", 0),
    }


def coerce(text):
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    return text


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2

    path = argv[1]
    if not os.path.isfile(path):
        print("스냅샷 파일이 없습니다: %s" % path)
        return 1
    snapshot = json.load(io.open(path, encoding="utf-8"))

    # --set a=b 와 --set=a=b 를 둘 다 받는다. 쓰는 사람이 어느 쪽으로 쓸지
    # 기억하게 만들 이유가 없다.
    overrides = {}
    sweep = None
    show_list = False
    rest = list(argv[2:])
    while rest:
        argument = rest.pop(0)
        if argument == "--list":
            show_list = True
            continue
        for flag in ("--set", "--sweep"):
            if argument == flag:
                body = rest.pop(0) if rest else ""
            elif argument.startswith(flag + "="):
                body = argument[len(flag) + 1:]
            else:
                continue
            if "=" not in body:
                print("%s 는 이름=값 으로 주세요 (예: %s max_contact_gap=2.0)"
                      % (flag, flag))
                return 2
            key, value = body.split("=", 1)
            if flag == "--set":
                overrides[key] = coerce(value)
            else:
                sweep = (key, [coerce(v) for v in value.split(",")])
            break
        else:
            print("모르는 인자입니다: %s" % argument)
            return 2

    journal = load_journal()
    entries = rebuild(snapshot)
    # NX 에서 배운 '평면' 면 종류 값. 정수로 적혔으면 정수로 되돌린다.
    journal.PLANAR_TYPES.clear()
    for value in snapshot.get("planar_types") or []:
        journal.PLANAR_TYPES.add(int(value) if ("%s" % value).lstrip("-")
                                 .isdigit() else value)
    thermal = snapshot.get("thermal_parts")
    thermal_names = set(thermal) if thermal is not None else None

    base = dict(snapshot.get("config") or {})
    base.update(overrides)

    print("어셈블리 : %s" % snapshot.get("assembly"))
    print("부품     : %d (볼트 %d, 구조 %d, 심 %d)"
          % (len(entries),
             sum(1 for i in entries if i["category"] == "bolt"),
             sum(1 for i in entries if i["category"] == "structure"),
             sum(1 for i in entries if i["category"] == "shim")))
    print("")

    if sweep:
        key, values = sweep
        print("%-22s %8s %8s %8s %8s %8s"
              % (key, "조인트", "볼트", "높음", "보통", "낮음"))
        for value in values:
            config = dict(base)
            config[key] = value
            joints, unusable, funnel, stats, near, bolts, structures = detect(
                journal, entries, config, thermal_names)
            row = summarise(joints, unusable, bolts, structures)
            print("%-22s %8d %8d %8d %8d %8d"
                  % (value, row["조인트"], row["볼트 사용"],
                     row["높음"], row["보통"], row["낮음"]))
        return 0

    joints, unusable, funnel, stats, near, bolts, structures = detect(
        journal, entries, base, thermal_names)
    row = summarise(joints, unusable, bolts, structures)

    print("조인트   : %d 개  (높음 %d, 보통 %d, 낮음 %d)"
          % (row["조인트"], row["높음"], row["보통"], row["낮음"]))
    print("볼트     : %d / %d 개가 조인트를 만듦"
          % (row["볼트 사용"], row["볼트 전체"]))
    print("구조 부품: %d / %d 개가 조인트에 등장"
          % (row["부품 참여"], row["부품 전체"]))
    print("")
    print("단계별   : %s"
          % ", ".join("%s %d" % (k, funnel[k]) for k in sorted(funnel)))
    if stats:
        print("걸러낸 것: %s"
              % ", ".join("%s %d" % (k, stats[k]) for k in sorted(stats)))

    reasons = {}
    for bolt in unusable:
        stem = bolt.get("fail") or "사유 없음"
        stem = stem.split("(")[0].strip()
        reasons[stem] = reasons.get(stem, 0) + 1
    if reasons:
        print("")
        print("조인트를 못 만든 볼트 %d 개:" % len(unusable))
        for stem in sorted(reasons, key=lambda k: -reasons[k]):
            print("  %-46s %d" % (stem[:46], reasons[stem]))

    if show_list:
        print("")
        for key in sorted(joints):
            joint = joints[key]
            per_bolt, total, note = journal.joint_conductance(joint, base)
            print("  TC%03d  %-26s <-> %-26s  %s x %d  %s  [%s]"
                  % (joint["index"], joint["primary"][:26],
                     joint["secondary"][:26], joint["size"],
                     len(joint["bolts"]),
                     "-" if total is None else "%.4g W/K" % total,
                     joint["confidence"]))
            for why in joint.get("why") or []:
                print("         %s" % why)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
