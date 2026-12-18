# -*- coding: utf-8 -*-
"""NX Module 4.6.1 및 이전 버전의 Windows 실행 및 동일 폴더 저장 검사. Python 3.8 이상."""
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from datetime import datetime

HERE = Path(__file__).resolve().parent
EXE = "NX_Module_37.exe"  # 기존 버전과 4.6.1 호환 파일명
VERSIONED_EXE = "NX_Module_4.6.1.exe"
OLD_EXES = {"NX_Module_4.6.0.exe": "NX Module 4.6.0",
            "NX_Module_4.5.3.exe": "NX Module 4.5.3",
            "NX_Module_4.5.2.exe": "NX Module 4.5.2",
            "NX_Module_4.5.1.exe": "NX Module 4.5.1",
            "NX_Module_4.5.0.exe": "NX Module 4.5.0",
            "NX_Module_4.4.1.exe": "NX Module 4.4.1",
            "NX_Module_4.4.0.exe": "NX Module 4.4.0",
            "NX_Module_4.3.0.exe": "NX Module 4.3.0",
            "NX_Module_4.2.1.exe": "NX Module 4.2.1",
            "NX_Module_4.2.0.exe": "NX Module 4.2.0",
            "NX_Module_4.1.1.exe": "NX Module 4.1.1",
            "NX_Module_4.1.0.exe": "NX Module 4.1.0",
            "NX_Module_4.0.3.exe": "NX Module 4.0.3",
            "NX_Module_4.0.2.exe": "NX Module 4.0.2",
            "NX_Module_4.0.1.exe": "NX Module 4.0.1",
            "NX_Module_4.0.0.exe": "NX Module 4.0.0",
            "NX_Module_3.9.9.exe": "NX Module 3.9.9",
            "NX_Module_3.9.8.exe": "NX Module 3.9.8",
            "NX_Module_3.9.7.exe": "NX Module 3.9.7",
            "NX_Module_3.9.6.exe": "NX Module 3.9.6",
            "NX_Module_3.9.5.exe": "NX Module 3.9.5",
            "NX_Module_3.9.4.exe": "NX Module 3.9.4",
            "NX_Module_3.9.3.exe": "NX Module 3.9.3",
            "NX_Module_3.9.2.exe": "NX Module 3.9.2",
            "NX_Module_3.9.1.exe": "NX Module 3.9.1",
            "NX_Module_3.9.0.exe": "NX Module 3.9.0",
            "NX_Module_3.8.1.exe": "NX Module 3.8.1",
            "NX_Module_3.8.0.exe": "NX Module 3.8.0",
            "NX_Module_3.7.8.exe": "NX Module 3.7.8"}
EXE_NAMES = (VERSIONED_EXE, EXE, *OLD_EXES)
RELEASE_SHA256 = "03a0a754f4844a3101d5d5cf794475841bc7a1bef6e96b4a96cf8cbe14535ad2"
ALLOWED_BUILDS = {
    RELEASE_SHA256: "NX Module 4.6.1",
    "ca5097fd3b6a25f82811fadd7fce07df44b657246c4754a227049a53e5f51ef0": "NX Module 4.6.0",
    "e1778618bbc00966bb32999a03ecaf90baf4ca566f868869dd7871d9787c7303": "NX Module 4.5.3",
    "f8506004ba4d1f1d716814c0e18651425e526e3a66bbe7a0e77cbfd7bac8e138": "NX Module 4.5.2",
    "23b154d854154348e816206e4b9bf6dc71a960ae605bbaa31124c9a24736baca": "NX Module 4.5.1",
    "66e62b77962d836aa4673c1ec1039670e113b2d3291651996a002b1469b2834d": "NX Module 4.5.0",
    "59b440572659c8410981c913c1660b182f5d36ffaf80091deab96cbf80f31ee9": "NX Module 4.4.1",
    "8e532eb07780e1cc29d967443e7c793de1f9def7e3ef14a61967eeb659e3c55a": "NX Module 4.4.0",
    "5556a863e4cac9793631f576fafd6e945327b97f160532c30946da3d5b6f3964": "NX Module 4.3.0",
    "cb9e4d1ca880babf75dce4591d819ad6ea505db54a8313d88003f1ee1d03735d": "NX Module 4.2.1",
    "e657ae3b3c2350e173d145894754bef1ccd751af0712fddd311ebcbe6bdaa9cc": "NX Module 4.2.0",
    "e7df4270521fb6ef9eaf3ccb9ea4a1784f0089f0d201042e7502f67a0ded11d1": "NX Module 4.1.1",
    "f07dfeffd2533b3cfb7f9ff8bfdbe22d4b1765fbbac65204d0722be90cd93bfb": "NX Module 4.1.0",
    "143f862257f4478f449a9a375ee07f46d3efb59cbd4d5b9f84748b492f1b367f": "NX Module 4.0.3",
    "7d6bb71687768e04ea8c3134efee855526b53237f22cb71ea2a9e568e3a0a94f": "NX Module 4.0.2",
    "07b2200871dc016f2ef638df52e48ac5ae936ae0f7cc1504629fdbdb5758b99c": "NX Module 4.0.1",
    "3d3bc7595227d0a009d29389080e78e33501f21b60f7a696862a26392df6d26e": "NX Module 4.0.0",
    "f8ec5d2f79450ecf4fb8f687eaafc56afa76daa1d8319faa708f32f60c8d7d5d": "NX Module 3.9.9",
    "453ab72669c33581fbba0e144fab1abd9b6a205311998772e26ba3e3d11d823f": "NX Module 3.9.8",
    "b81365b426339d8f41802982f2d4568032472685a21427b6ebf34b6eb685eb33": "NX Module 3.9.7",
    "91072326c22e48e90ca7dfb0ea2fc7b3b3f6fee89b8c24f9f7e5347da8ec7f93": "NX Module 3.9.6",
    "12d706e1c0500ec7d73ac20195e2ca84ad29094b1e4fda0970d22a88af6e3d38": "NX Module 3.9.5",
    "4ef52cd1092e1bd969720b1cd7eabe7ddbbc8a0a7ef504478fb767487bb0527b": "NX Module 3.9.4",
    "247a3f05fa066d2a42fd8e0bd182da1b58fc9a74598f417af12aca9713d13b92": "NX Module 3.9.3",
    "103f05ed2e6327ac3ba8da6f8727cc0318de1783ee829b48dd1b96a00c8884d5": "NX Module 3.9.2",
    "d0a52cda0bc6a95b46087f235126fd0db54fd92b08b81d694326056e1be66475": "NX Module 3.9.1",
    "bce9ebf942a1c7fdb53026d97ef275882d87751d0c40b847819c07cd411ef717": "NX Module 3.9.0",
    "17f0e94bd08ac8db4cff48685a1c3b828a1fc934d357ca19b253df87d0330cea": "NX Module 3.8.1",
    "4a6b25e76e39b93b0b027a465917d090b20219dd5f4830634feed5a9b5f29bfb": "NX Module 3.8.0",
    "b5384ec630fd11bf2fb0075181b01404430c6be7a9df3afc15bfb2fd238bfcca": "NX Module 3.7.8",
    "056d4d40f86ab0eb383b8efe7473cc79a3a875a50d4acf8c2b348fd48744cd4c": "기존 버전 e3659ab",
    "a4a73d8aaaf80a519d50a814a88c0218f6e1752d70056382ea9d1da6f276db88": "입력 폴더 우선 참조 버전",
}
STAGING = re.compile(
    r"nxmod_[0-9a-f]{32}(?:(?:_i|_cad)?\.prt(?:\.prt)?|(?:_cad)?\.fem)", re.I
)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def choose(title, pattern):
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    try:
        name = filedialog.askopenfilename(parent=root, title=title, filetypes=[(pattern, pattern)])
    finally:
        root.destroy()
    if not name:
        raise SystemExit("선택을 취소했습니다.")
    return Path(name).absolute()


def check_exe(exe):
    fingerprint = digest(exe)
    build = ALLOWED_BUILDS.get(fingerprint)
    alias = exe.name.casefold() == EXE.casefold()
    current = exe.name.casefold() == VERSIONED_EXE.casefold() and fingerprint == RELEASE_SHA256
    previous = any(exe.name.casefold() == name.casefold() and build == version
                   for name, version in OLD_EXES.items())
    if build is None or not (alias or current or previous):
        raise ValueError("검사 대상과 파일명 또는 SHA-256이 다릅니다. 실행을 중단했습니다.")
    result = subprocess.run([str(exe), "--self-test"], cwd=str(exe.parent),
                            timeout=30, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError("EXE 자체 검사 실패 (종료 코드 %d)" % result.returncode)
    print("EXE 파일 해시와 자체 검사 통과 · " + build)
    return build


def output_stamp(path):
    if not os.path.lexists(path):
        return None
    status = path.lstat()
    if (path.is_symlink() or not path.is_file() or status.st_nlink != 1
            or getattr(status, "st_file_attributes", 0) & 0x400):
        raise ValueError("결과 경로가 일반 파일이 아니거나 연결된 파일입니다. " + str(path))
    return status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns


def prepare(source, replace=False, thermal=False):
    if (source.suffix.lower() != ".prt" or source.stem.lower().endswith("_i")
            or source.is_symlink() or not source.is_file() or not source.stat().st_size):
        raise ValueError("내용이 있는 원본 조립품 PRT의 테스트 사본을 선택하세요.")
    outputs = [source.with_name(source.stem + suffix) for suffix in ("_i.prt", "_i.fem")]
    if thermal:
        used = {re.sub(r"[.]incomplete$", "", p.name.lower()).rsplit(".", 1)[0] for p in source.parent.iterdir()}
        if any(p.name.casefold() in {source.stem.casefold()+"_i"+ext for ext in
                (".fem",".sim",".afm",".fem.incomplete")} for p in source.parent.iterdir()):
            outputs[0]=next(source.with_name(key+".prt") for key in
                            (source.stem+"_%03d_i"%i for i in range(2,10000)) if key.casefold() not in used)
        stem = outputs[0].stem + "_thermal"
        outputs[1] = next(source.with_name(key+".fem") for key in
                          (stem + ("_%03d"%n if n>1 else "") for n in range(1,10000))
                          if key.lower() not in used)
    names = {p.name.casefold() for p in source.parent.iterdir()}
    for path in outputs:
        if path.name.casefold() in names or os.path.lexists(path):
            if not replace:
                raise ValueError("이전 버전은 새 테스트 폴더를 사용하세요. " + str(path))
            if output_stamp(path) is None or path.samefile(source):
                raise ValueError("원본과 중복되거나 구분할 수 없는 결과 경로입니다. " + str(path))
    return outputs


def staging(folder):
    return {p.name for p in folder.iterdir() if STAGING.fullmatch(p.name)}


def read_state(root, source, outputs):
    """이번 실행의 작업 중 원본 경로가 일치하는 첫 결과만 확인한다."""
    for job in root.glob("NX_Module_37_*/job.json"):
        try:
            payload = json.loads(job.read_text(encoding="utf-8-sig"))
            if Path(payload["input"]) != source:
                continue
            data = json.loads(job.with_name("job.json.result.json").read_text(encoding="utf-8-sig"))
            state = data["state"]
            if state == "ok" and [Path(data["ip"]), Path(data["fem"])] != outputs:
                return "path_mismatch"
            return state if state in ("ok", "error", "cancel", "cad", "view") else "unknown"
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def launch(exe, source, outputs):
    # 실행기 종료 시 작업 JSON이 지워질 수 있어 실행 중에 확인한다.
    # 하위 프로세스에만 임시 폴더를 지정하고 사용자 환경 변수는 유지한다.
    root = Path(tempfile.mkdtemp(prefix="nxc_")).absolute()
    env = dict(os.environ, TMP=str(root), TEMP=str(root))
    state = None
    try:
        with subprocess.Popen([str(exe), str(source)], cwd=str(exe.parent), env=env) as app:
            while app.poll() is None:
                state = state or read_state(root, source, outputs)
                try:
                    app.wait(timeout=0.35 if state else 0.15)
                except subprocess.TimeoutExpired:
                    pass
            return app.returncode, state or read_state(root, source, outputs)
    finally:
        try:
            root.rmdir()  # 비어 있을 때만 제거
        except OSError:
            print("실행기 임시 자료가 남은 폴더  ", root)


def inspect_run(exe, source, build):
    outputs = prepare(source, thermal=build in (ALLOWED_BUILDS[RELEASE_SHA256],"NX Module 4.6.0","NX Module 4.5.3","NX Module 4.5.2","NX Module 4.5.1"), replace=build in (ALLOWED_BUILDS[RELEASE_SHA256], "NX Module 4.6.0", "NX Module 4.5.3", "NX Module 4.5.2", "NX Module 4.5.1", "NX Module 4.5.0", "NX Module 4.4.1", "NX Module 4.4.0", "NX Module 4.3.0", "NX Module 4.2.1", "NX Module 4.2.0", "NX Module 4.1.1", "NX Module 4.1.0", "NX Module 4.0.3", "NX Module 4.0.2", "NX Module 4.0.1", "NX Module 4.0.0", "NX Module 3.9.9", "NX Module 3.9.8"))
    prior = {path: output_stamp(path) for path in outputs}
    before = digest(source)
    old = staging(source.parent)
    print("입력 및 결과 폴더  ", source.parent)
    print("대상  ", source.name, " → ", outputs[0].name, " / ", outputs[1].name)
    print("Box 선택 → 외곽 만들기(이전 버전은 이상화 시작) → 승인 후 FEM 생성 → 완료 메시지 확인 후 프로그램 종료")
    print("NX 경로를 물으면 NXBIN의 run_journal.exe를 선택하세요.", flush=True)
    code, state = launch(exe, source, outputs)
    unchanged = source.is_file() and not source.is_symlink() and digest(source) == before
    checks = [("EXE 종료 코드 0", code == 0, str(code)),
              ("저널 성공 및 결과 경로 일치", None if state is None else state == "ok",
               state or "상태를 읽지 못함. 실행기 완료 메시지 확인 필요"),
              ("입력 PRT 내용 보존", unchanged, "SHA-256")]
    seen = [source] if source.is_file() else []
    for label, path in zip(("동일 폴더에 새 PRT", "동일 폴더에 새 FEM"), outputs):
        stamp = output_stamp(path)
        if stamp is None:
            checks.append((label, False, "일반 파일 없음"))
            continue
        if stamp == prior[path]:
            checks.append((label, False, "이번 실행에서 갱신되지 않은 기존 파일"))
            continue
        size = stamp[2]
        alias = any(path.samefile(p) for p in seen)
        checks.append((label, size > 0 and not alias, "중복 파일" if alias else "%d bytes" % size))
        seen.append(path)
    new = staging(source.parent) - old
    checks.append(("새 nxmod 임시 파일 잔여 없음", not new, "%d개" % len(new)))
    return checks


def main():
    if os.name != "nt" or sys.version_info < (3, 8):
        raise RuntimeError("Windows와 Python 3.8 이상이 필요합니다.")
    print("NX Module 4.6.1 및 이전 버전 동일 폴더 검사")
    exe = next((HERE / name for name in EXE_NAMES if (HERE / name).is_file()), None)
    if exe is None:
        exe = choose(" 또는 ".join(EXE_NAMES) + " 선택", "*.exe")
    build = check_exe(exe)
    print("하위 부품 참조가 연결된 별도 테스트 사본을 선택하면 NX Module이 실행됩니다.")
    if build in (ALLOWED_BUILDS[RELEASE_SHA256], "NX Module 4.6.0", "NX Module 4.5.3", "NX Module 4.5.2", "NX Module 4.5.1", "NX Module 4.5.0", "NX Module 4.4.1", "NX Module 4.4.0", "NX Module 4.3.0", "NX Module 4.2.1", "NX Module 4.2.0", "NX Module 4.1.1", "NX Module 4.1.0", "NX Module 4.0.3", "NX Module 4.0.2", "NX Module 4.0.1", "NX Module 4.0.0", "NX Module 3.9.9", "NX Module 3.9.8"):
        print("기존 _i.prt는 새로 만들며 승인 후 FEM을 생성합니다.")
    source = choose("테스트 폴더의 원본 조립품 사본 선택 · 선택 즉시 실행", "*.prt")
    checks = inspect_run(exe, source, build)
    rows = [(label, "미확인" if ok is None else ("PASS" if ok else "FAIL"), detail)
            for label, ok, detail in checks]
    rows.insert(0, ("EXE 해시 및 자체 검사", "PASS", build))
    for label, state, detail in rows:
        print("[%s] %s (%s)" % (state, label, detail))
    print("이 검사는 파일 경로와 상태를 확인합니다. FEM 연결 및 요소 품질은 NX에서 확인하세요.")
    report = HERE / datetime.now().strftime("folder_check_%Y%m%d_%H%M%S_%f.csv")
    try:
        with report.open("x", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["검사 항목", "결과", "상세"])
            writer.writerows(rows)
        print("검사 기록  ", report)
    except OSError as exc:
        print("CSV 저장 실패  ", exc)
    if any(ok is False for _, ok, _ in checks):
        return 1
    return 0 if all(ok for _, ok, _ in checks) else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.TimeoutExpired:
        sys.exit("EXE 자체 검사가 30초 내에 끝나지 않았습니다.")
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        sys.exit("검사 중단  " + str(exc))
