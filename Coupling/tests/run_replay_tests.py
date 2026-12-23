# -*- coding: utf-8 -*-
"""
스냅샷 왕복 테스트.

NX 안에서 만든 스냅샷을 NX 밖에서 다시 돌렸을 때 **같은 답**이 나와야 한다.
그렇지 않으면 밖에서 아무리 고쳐 봐야 안에서는 다르게 동작한다.

실행:  python3 Coupling/tests/run_replay_tests.py
"""
from __future__ import print_function

import io
import json
import os

import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import nx_bolt_tests as harness          # noqa: E402

# (3.15) 저널은 기본으로 창에 요약만 - 시험은 예전처럼 창에 다 (로그 줄을 견준다)
os.environ.setdefault("NX_THERMAL_INFORMATION", "full")

FAILURES = []


def check(condition, message):
    if condition:
        print("    ok   - %s" % message)
    else:
        print("    FAIL - %s" % message)
        FAILURES.append(message)


def model():
    """조인트 두 개와 심 하나가 있는 모델. 못 쓰는 볼트도 하나 둔다."""
    return [
        harness.plate("Panel_A", 0.0, 3.0),
        harness.plate("SHIM_AL_0P5", 3.0, 3.5),
        harness.plate("Panel_B", 3.5, 8.0),
        harness.plate("Bracket_C", 8.0, 11.0),
        harness.bolt("BOLT_M3X10", 0.0, 0.0, z_low=-2.0, z_high=10.0),
        harness.bolt("BOLT_M4X20", 20.0, 0.0, z_low=4.0, z_high=14.0),
        harness.bolt("BOLT_M3X10_LOST", 800.0, 800.0),
    ]


def replay(snapshot_path, *arguments):
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "replay_scan.py"),
         snapshot_path] + list(arguments),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return result.stdout.decode("utf-8")


def test_snapshot_is_written(workdir):
    print("\n[1] 스냅샷을 남긴다")
    session, log = harness.run(workdir, model())
    path = os.path.join(workdir, "nx_bolt_scan_snapshot.json")

    check(os.path.isfile(path), "스냅샷 파일이 생김")
    check("nx_bolt_scan_snapshot.json" in log, "어디에 썼는지 알려줌")
    check("replay_scan.py" in log, "무엇으로 다시 돌리는지 알려줌")

    data = json.load(io.open(path, encoding="utf-8"))
    check(data.get("version") == 1, "버전이 붙어 있음")
    check(len(data["parts"]) == 7, "부품이 전부 들어감")

    by_name = dict((part["name"], part) for part in data["parts"])
    check(by_name["SHIM_AL_0P5"]["category"] == "shim", "심 분류가 담김")
    check(by_name["BOLT_M3X10"]["direction"], "볼트 축이 담김")
    check(by_name["BOLT_M3X10"]["axis_from"], "축을 어떻게 정했는지도 담김")
    check(by_name["Panel_A"].get("faces"), "평면 면이 담김")
    face = by_name["Panel_A"]["faces"][0]
    check(len(face["normal"]) == 3 and len(face["box"]) == 6,
          "면은 법선과 테두리로 담김")


def test_replay_matches_nx(workdir):
    print("\n[2] 밖에서 돌린 답이 안에서 돌린 답과 같다")
    session, log = harness.run(workdir, model())
    path = os.path.join(workdir, "nx_bolt_scan_snapshot.json")

    inside = [line for line in log.splitlines() if "조인트 " in line
              and "개, 볼트" in line]
    outside = replay(path)

    check(bool(inside), "NX 안에서 조인트 줄이 나옴")
    if inside:
        count = inside[0].split("조인트 ")[1].split(" 개")[0]
        check(("조인트   : %s 개" % count) in outside,
              "조인트 개수가 같음 (%s개)" % count)

    check("Panel_A" in replay(path, "--list"), "목록에 부품 이름이 나옴")
    check("심" in outside or "부품" in outside, "부품 구성을 보여줌")


def test_replay_reproduces_the_shim_joint(workdir):
    print("\n[3] 심을 건너뛴 조인트도 그대로 재현된다")
    session, log = harness.run(workdir, model())
    path = os.path.join(workdir, "nx_bolt_scan_snapshot.json")
    listing = replay(path, "--list")

    check("Panel_A" in listing and "Panel_B" in listing,
          "심 건너뛴 A-B 가 나옴")
    check("SHIM_AL_0P5" not in listing.split("TC")[-1],
          "심 자체는 조인트의 끝이 아님")


def test_settings_can_be_changed_without_nx(workdir):
    print("\n[4] NX 없이 설정을 바꿔 볼 수 있다")
    session, log = harness.run(workdir, model())
    path = os.path.join(workdir, "nx_bolt_scan_snapshot.json")

    tight = replay(path, "--set", "max_contact_gap=0.01")
    loose = replay(path, "--set", "max_contact_gap=5.0")
    check("조인트   :" in tight and "조인트   :" in loose, "둘 다 돌아감")

    def count(text):
        return int(text.split("조인트   : ")[1].split(" 개")[0])
    check(count(tight) <= count(loose), "허용치를 키우면 조인트가 늘거나 같음")


def test_sweep_shows_the_trade(workdir):
    print("\n[5] 값을 훑어서 한눈에 비교한다")
    session, log = harness.run(workdir, model())
    path = os.path.join(workdir, "nx_bolt_scan_snapshot.json")
    table = replay(path, "--sweep", "max_contact_gap=0.01,1.0,5.0")

    check("max_contact_gap" in table, "무엇을 훑었는지 나옴")
    check("조인트" in table and "낮음" in table, "신뢰도까지 같이 보여줌")
    rows = [line for line in table.splitlines() if line.startswith("0.01")
            or line.startswith("1.0") or line.startswith("5.0")]
    check(len(rows) == 3, "값마다 한 줄씩 나옴")


def test_missing_file_is_explained(workdir):
    print("\n[6] 파일이 없으면 그렇게 말한다")
    text = replay(os.path.join(workdir, "없는파일.json"))
    check("스냅샷 파일이 없습니다" in text, "없다고 알려줌")


def main():
    tests = [test_snapshot_is_written,
             test_replay_matches_nx,
             test_replay_reproduces_the_shim_joint,
             test_settings_can_be_changed_without_nx,
             test_sweep_shows_the_trade,
             test_missing_file_is_explained]
    for test in tests:
        workdir = tempfile.mkdtemp(prefix="replay_")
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
