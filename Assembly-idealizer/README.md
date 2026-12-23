# 조립품 일괄 이상화 1.0.1

[AssyIdealizer.exe 다운로드](dist/AssyIdealizer.exe?raw=true) · [ZIP 다운로드](dist/AssyIdealizer.zip?raw=true)

조립품 PRT 하나를 넣으면 모든 단계의 하위 PRT를 찾아 부품마다 이상화한 `*_i.prt`를 저장합니다. 이상화는 저장소의 [NX_Assy_37.py](../longeron/source/NX_Assy_37.py)를 수정 없이 내장해 실행합니다.

## 사용법

1. 조립품 PRT를 `AssyIdealizer.exe` 아이콘 위에 끌어다 놓으면 바로 실행됩니다. 프로그램을 먼저 열고 파일을 넣은 뒤 **하위 부품 전체 이상화**를 눌러도 됩니다.
2. NX를 자동으로 찾지 못하면 **NX 경로**에서 `NXBIN\run_journal.exe`를 선택합니다.
3. 결과는 조립품 옆의 `<조립품 이름>_idealized_parts` 폴더에 저장됩니다. 다시 실행하면 `_02` 폴더가 새로 생깁니다.

| 설정 | 기본값 | 의미 |
|---|---|---|
| 홀 최대 지름 | 25 mm | 이 값 이하의 홀 제거 |
| 블렌드 최대 반경 | 25 mm | 이 값 이하의 블렌드 제거 |
| 음각 최대 깊이 | 0.6 mm | 이 값 이하의 각인 제거 |
| 단차 최대 높이 | 0 (끔) | 이 값 이하의 단차 정리 |
| 체결류 제외 | 끔 | 이름에 M3~M12, washer, insert 등이 있는 부품을 건너뜀. `beam4.prt`처럼 이름에 `m4`가 들어간 일반 부품도 제외됩니다. |

- 원본 PRT는 저장하거나 바꾸지 않습니다. 결과 폴더에는 원본 사본이 함께 들어갑니다.
- 여러 번 쓰인 부품은 한 번만 처리합니다. 억제된 부품도 처리합니다.
- 실패하거나 찾지 못한 부품이 있어도 나머지는 계속 처리하고, 목록 위쪽에 빨간색으로 표시합니다. 자세한 내용은 결과 폴더의 `summary.csv`에 있습니다.
- 결과는 부품별 파일입니다. 이상화한 부품으로 조립품을 다시 구성하지는 않습니다.

명령줄에서는 `AssyIdealizer.exe --run 조립품.prt [--out 폴더] [--nx run_journal.exe] [--hole 25] [--blend 25] [--engraving 0.6] [--step 0] [--skip-fasteners]`로 실행합니다. 종료 코드는 완료 0, 실패 1, 일부 처리 또는 중지 2입니다.

## 빌드와 검증

Windows에서는 `source\Build.cmd`, Linux에서는 `./build.sh`로 빌드합니다. `dist`의 ZIP에는 같은 exe가 들어 있습니다. `python3 checks/test_assembly.py`는 모의 NX로 실행파일과 저널의 일괄 처리를 검사합니다(Linux, Mono).

1.0은 Windows의 .NET Framework에 없는 함수를 호출해 창이 열리지 않았습니다. 1.0.1부터 .NET Framework 4.8 기준으로 빌드합니다.

**실제 NX에서는 아직 실행하지 않았습니다.** Windows, .NET Framework 4.x, Python 저널과 CAE를 쓸 수 있는 NX 2007이 필요합니다.
