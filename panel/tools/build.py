"""Build and verify Panel Lab locally. No Git, credentials, or network required."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.15"
EXE, ALIAS = f"PanelLab_{VERSION}.exe", "PanelLab.exe"
KIT = "PanelLab_TestKit.zip"
TEST_EXE = "PanelLabChecks.exe"
MANIFEST = "build.json"
PORTABLE = f"PanelLab_{VERSION}_Win64.zip"
ARTIFACTS = (EXE, ALIAS, KIT, PORTABLE)
OUTPUTS = (*ARTIFACTS, "SHA256SUMS", MANIFEST)
FIXED = {"Build.cmd", "Panel.ico", "Guide.txt", "NX_Assy_37.py", "Example37.txt", "README.txt"}
CHECKS = ("docs/verification_0.15.txt", "docs/verification_0.14.txt", "checks/string_api_0.13.txt", "checks/legacy_review_0.13.txt", "checks/comparison_0.13.png",
          "docs/verification_0.13.txt", "checks/scripts/test_idealize.py", "checks/idealization_0.12.txt", "checks/journal_0.12.txt",
          "checks/bridge_0.12.txt", "checks/comparison_0.12.png", "docs/verification_0.12.txt", "checks/idealization_0.10.txt",
          "checks/journal_0.11.txt", "checks/removal_0.11.txt", "checks/removal_0.11.png")


def command(*args, cwd=None, env=None, timeout=120):
    proc = subprocess.run(args, cwd=cwd or ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, stdin=subprocess.DEVNULL)
    msg = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode:
        raise RuntimeError(f"{Path(args[0]).name} exited {proc.returncode}\n{msg[-3200:]}")
    return msg


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_sources():
    src = ROOT / "source"
    if src.is_symlink() or (ROOT / "dist").is_symlink():
        raise ValueError("Do not follow source or dist symlinks")
    names = FIXED | {p.name for p in src.glob("*.cs")}
    result = {}
    for name in sorted(names):
        path = src / name
        if path.is_symlink() or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise ValueError(f"Unsafe source path: {name}")
        data = path.read_bytes()
        if name != "Panel.ico":
            if name != "NX_Assy_37.py":
                data = data.replace(b"\r\n", b"\n")
            if re.search(rb"(?i)github_pat_[a-z0-9_]{18,}|gh[pousr]_[a-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:token|password|api_key)\s*=\s*[\"'][^\r\n\"']{12,}", data):
                raise ValueError(f"Potential credential in {name}. Review before packaging.")
        result[name] = data
    if digest(result["NX_Assy_37.py"]) != "48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03":
        raise ValueError("Original NX ASSY 3.7.7 journal changed")
    ast.parse(result["NX_Assy_37.py"].decode("utf-8-sig"), filename="NX_Assy_37.py", feature_version=6)
    return result


def fingerprint(sources):
    files = {name: digest(data) for name, data in sources.items()}
    return digest(json.dumps(files, sort_keys=True).encode())


def current(sources):
    dest = ROOT / "dist"
    try:
        d = json.loads((dest / MANIFEST).read_text(encoding="utf8"))
        if d["version"] != VERSION or d["executable"] != EXE or d["source_sha256"] != fingerprint(sources):
            return False
        checks = {n: digest((dest / n).read_bytes()) for n in ARTIFACTS}
        return (checks[EXE] == checks[ALIAS] and d["artifacts"] == checks and (dest / "SHA256SUMS").read_text().splitlines() ==
                [f"{sha}  {name}" for name, sha in checks.items()])
    except (FileNotFoundError, KeyError, ValueError):
        return False


def check_release(binary):
    offset = int.from_bytes(binary[60:64], "little")
    if binary[:2] != b"MZ" or binary[offset:offset+6] != b"PE\0\0\x64\x86":
        raise ValueError("Missing Windows x64 PE")
    # VS_FIXEDFILEINFO stores the Windows file version as two high/low word pairs.
    major, minor = map(int, VERSION.split("."))
    fixed = struct.pack("<4I", 0xFEEF04BD, 0x10000, (major << 16) | minor, 0)
    if fixed not in binary or EXE.encode("utf-16le") not in binary:
        raise ValueError("Windows file version or original filename does not match " + EXE)
    # The app still has its read-only comparison example. Only the checks
    # executable may contain test entry points or the synthetic CAD fixtures.
    forbidden = ("--self-test".encode("utf-16le"), b"TestGuard\0", b"Fixtures\0",
                 b"Fixtures.Make(", b"class Fixtures")
    if any(marker in binary for marker in forbidden):
        raise ValueError("Production EXE contains a test entry point or CAD fixtures")


def check_summary(summary):
    required = [f"{i:02d} " for i in range(1, 11)] + [
        "승인", "NXCM1", "비교", "삭제", "저널", "참조 폴더", "로드 재시도", "물성 분리", "FEM 생성"]
    missing = [name for name in required if "PASS  " + name not in summary]
    if missing:
        raise ValueError("Missing test results: " + ", ".join(missing))


def build_and_test(src, results):
    env = {k: v for k, v in os.environ.items() if not re.search("TOKEN|PASSWORD|SECRET|AUTH|^GIT_|^GH_", k, re.I)}
    env.update(TEMP=str(src.parent), TMP=str(src.parent), TMPDIR=str(src.parent))
    out = src / "build"
    if os.name == "nt":
        command("cmd.exe", "/d", "/c", "Build.cmd", "test", cwd=src, env=env)
        launcher = []
    else:
        out.mkdir()
        mono = ROOT.parent.parent / "mono"
        if (mono / "usr/bin/mono").exists():
            lib = mono / "usr/lib"
            fx = lib / "mono/4.5"
            env.update(MONO_CFG_DIR=str(mono / "etc"), MONO_PATH=str(fx),
                       LD_LIBRARY_PATH=str(lib) + ":" + env.get("LD_LIBRARY_PATH", ""))
            launcher = [str(mono / "usr/bin/mono")]
            compiler = launcher + [str(fx / "mcs.exe"), "-lib:" + str(fx)]
        else:
            launcher, compiler = ["mono"], ["mcs"]
        # Mono runtime libraries include String overloads absent on Windows .NET Framework.
        # Always bind the Windows executable to the 4.8 reference assemblies.
        refs = Path(os.environ.get("PANEL_NET48_REF", ROOT.parent.parent / "net48/build/.NETFramework/v4.8")).resolve()
        if not (refs / "mscorlib.dll").is_file():
            raise RuntimeError("Set PANEL_NET48_REF to Microsoft.NETFramework.ReferenceAssemblies.net48 build/.NETFramework/v4.8")
        framework = ["mscorlib", "System", "System.Core", "System.Drawing", "System.Windows.Forms",
                     "System.Xml", "System.Runtime.Serialization"]
        reference_args = ["-r:" + str(refs / (lib + ".dll")) for lib in framework]
        journal = (src / "Nx.cs").read_text(encoding="utf-8-sig")
        geometry = (src / "Geometry.cs").read_text(encoding="utf-8-sig")
        journal += "\n" + re.sub(r"(?m)^using [^;]+;", "", geometry)
        (out / "Journal.cs").write_text(journal, encoding="utf-8-sig")
        cs = sorted(p.name for p in src.glob("*.cs") if p.name != "Nx.cs")
        release = [name for name in cs if name != "Fixtures.cs" and not name.endswith("Tests.cs")]
        common = [*compiler, "-langversion:5", "-platform:x64", "-optimize+", "-noconfig",
                  "-nostdlib", *reference_args, "-resource:build/Journal.cs,PanelJournal.cs",
                  "-resource:NX_Assy_37.py,NX_Assy_37.py", "-resource:Example37.txt,Example37.txt",
                  "-resource:Guide.txt,Guide.txt", "-win32icon:Panel.ico"]
        command(*common, "-target:winexe", "-out:build/" + EXE, *release, cwd=src, env=env)
        command(*common, "-target:exe", "-define:PANEL_TESTS", "-out:build/" + TEST_EXE, *cs, cwd=src, env=env)
    binary = (out / EXE).read_bytes()
    check_release(binary)
    command(*launcher, str(out / TEST_EXE), "--self-test", str(results), env=env, cwd=src, timeout=240)
    check_summary((results / "test.txt").read_text(encoding="utf-8-sig"))
    return binary


def build(sources):
    dest = ROOT / "dist"
    if any((dest / name).is_symlink() for name in OUTPUTS):
        raise ValueError("Do not follow artifact symlinks")
    with tempfile.TemporaryDirectory(prefix="panel-test-") as scratch, \
            tempfile.TemporaryDirectory(dir=dest, prefix=".panel-stage-") as staging:
        src = Path(scratch) / "source"
        stage = Path(staging)
        src.mkdir()
        for name, data in sources.items():
            (src / name).write_bytes(data.replace(b"\n", b"\r\n") if name == "Build.cmd" else data)
        results = src.parent / "tests"
        binary = build_and_test(src, results)
        (stage / EXE).write_bytes(binary)
        (stage / ALIAS).write_bytes(binary)
        with zipfile.ZipFile(stage / PORTABLE, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(EXE, binary)
            z.write(src / "README.txt", "README.txt")
        with zipfile.ZipFile(dest / KIT) as old, zipfile.ZipFile(stage / KIT, "w", zipfile.ZIP_DEFLATED) as z:
            # Preserve independently checked CAD fixtures and the historical verification records.
            for member in old.namelist():
                if member == "02_검증결과.txt":
                    z.writestr("checks/0.9_verification.txt", old.read(member))
                elif member.startswith(("CAD/", "checks/")) and member != "checks/test.txt" and member not in CHECKS:
                    z.writestr(member, old.read(member))
            for member in CHECKS:
                z.write(ROOT / member, member)
            z.write(ROOT / "docs/verification_0.11.txt", "02_검증_0.11.txt")
            z.write(ROOT / "docs/verification_0.10.txt", "03_이상화_0.10.txt")
            for name in sources:
                z.write(src / name, "source/" + name)
            z.writestr(EXE, binary)
            z.writestr("SHA256.txt", digest(binary) + "  " + EXE + "\r\n")
            z.write(src / "README.txt", "README.txt")
            z.write(src / "Guide.txt", "01_사용안내.txt")
            z.write(results / "test.txt", "checks/test.txt")
            for p in sorted(results.glob("TC[0-9][0-9]/*")):
                if p.is_file() and not p.is_symlink() and p.suffix in (".txt", ".csv", ".bdf", ".vtk"):
                    z.write(p, "examples/" + p.relative_to(results).as_posix())
        with zipfile.ZipFile(stage / KIT) as z:
            if z.testzip() or z.read(EXE) != binary or any(z.read("source/"+f) != (src/f).read_bytes() for f in sources):
                raise ValueError("Package mismatch")
        checks = {n: digest((stage / n).read_bytes()) for n in ARTIFACTS}
        (stage / "SHA256SUMS").write_bytes("".join(f"{h}  {n}\n" for n, h in checks.items()).encode())
        data = {"version": VERSION, "executable": EXE,
                "source_sha256": fingerprint(sources), "artifacts": checks, "independent_tests": 10,
                "test_target": TEST_EXE, "fem_test": "passed (independent)", "material_separation_test": "passed",
                "approval_test": "passed", "removal_tests": "passed (simulated file moves)",
                "comparison_test": "passed", "nx_assy_37_sha256": digest(sources["NX_Assy_37.py"]),
                "nx2007": "not run", "compiler": "Framework64" if os.name == "nt" else "Mono (Microsoft .NET Framework 4.8 references)"}
        (stage / MANIFEST).write_bytes((json.dumps(data, indent=2) + "\n").encode())
        if load_sources() != sources:
            raise RuntimeError("Source changed during tests. Run the build again.")
        for name in OUTPUTS:
            os.replace(stage / name, dest / name)
    print("PASS: x64 release, separate checks, 10 models, FEM, material separation, approval, removal, journal and ZIPs", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "verify"))
    action = parser.parse_args().action
    sources = load_sources()
    if action == "build":
        build(sources)
    if not current(sources):
        sys.exit("Source or artifact hash mismatch")
    dest = ROOT / "dist"
    check_release((dest / EXE).read_bytes())
    with zipfile.ZipFile(dest / PORTABLE) as archive:
        if (archive.testzip() or sorted(archive.namelist()) != [EXE, "README.txt"] or
                archive.read(EXE) != (dest / EXE).read_bytes() or archive.read("README.txt") != sources["README.txt"]):
            sys.exit("Portable ZIP mismatch")
    with zipfile.ZipFile(dest / KIT) as archive:
        executables = [name for name in archive.namelist() if name.lower().endswith(".exe")]
        if archive.testzip() or executables != [EXE] or archive.read(EXE) != (dest / EXE).read_bytes():
            sys.exit("Invalid ZIP or executable mismatch")
        if archive.read("SHA256.txt").decode().strip() != digest(archive.read(EXE)) + "  " + EXE:
            sys.exit("Test kit checksum mismatch")
        check_summary(archive.read("checks/test.txt").decode("utf-8-sig"))
        for name in CHECKS:
            if archive.read(name).replace(b"\r\n", b"\n") != (ROOT / name).read_bytes().replace(b"\r\n", b"\n"):
                sys.exit("Test kit check mismatch: " + name)
        for name, data in sources.items():
            archived = archive.read("source/" + name)
            if name not in ("Panel.ico", "NX_Assy_37.py"):
                archived = archived.replace(b"\r\n", b"\n")
            if archived != data:
                sys.exit("Source mismatch: " + name)
    print("PASS: source, Windows executable, archive and SHA-256 checks")


if __name__ == "__main__":
    main()
