# 조립품 일괄 이상화·FEM·AFM 1.2.0

[AssyIdealizer.exe 다운로드](dist/AssyIdealizer.exe?raw=true) · [ZIP 다운로드](dist/AssyIdealizer.zip?raw=true)

조립품 PRT 하나를 넣으면 모든 단계의 하위 PRT를 찾아 부품마다 이상화한 `*_i.prt`를 저장합니다. 이상화는 저장소의 [NX_Assy_37.py](../longeron/source/NX_Assy_37.py)를 수정 없이 내장해 실행합니다. 이어서 모든 `*_i.prt`에 FEM을 만들고, 최상위 AFM에 원래 배치대로 조립합니다.

## 사용법

1. 조립품 PRT를 `AssyIdealizer.exe` 아이콘 위에 끌어다 놓으면 바로 실행됩니다. 프로그램을 먼저 열고 파일을 넣은 뒤 **실행**를 눌러도 됩니다.
2. NX를 자동으로 찾지 못하면 **NX 경로**에서 `NXBIN\run_journal.exe`를 선택합니다.
3. 결과는 조립품 옆의 `<조립품 이름>_idealized_parts` 폴더에 저장됩니다. 다시 실행하면 `_02` 폴더가 새로 생깁니다.

| 설정 | 기본값 | 의미 |
|---|---|---|
| 홀 최대 지름 | 25 mm | 이 값 이하의 홀 제거 |
| 블렌드 최대 반경 | 25 mm | 이 값 이하의 블렌드 제거 |
| 음각 최대 깊이 | 0.6 mm | 이 값 이하의 각인 제거 |
| 단차 최대 높이 | 0 (끔) | 이 값 이하의 단차 정리 |
| 체결류 제외 | 끔 | 이름에 M3~M12, washer, insert, 인서트, HSCS, SHCS가 있는 부품을 건너뜀. `beam4.prt`처럼 이름에 `m4`가 들어간 일반 부품도 제외됩니다. |
| FEM 생성 | 켬 | 저장된 모든 `*_i.prt`에 `*_i.fem` 생성 |
| 최상위 AFM 조립 | 켬 | `<조립품 이름>_i.afm` 생성 |
| 요소 크기 | 0 (자동) | TET 한 변의 길이(mm). 자동이면 NX가 권하는 크기, 없으면 가장 큰 솔리드 대각선의 1/20 |

- 원본 PRT는 저장하거나 바꾸지 않습니다. 결과 폴더에는 원본 사본이 함께 들어갑니다.
- 여러 번 쓰인 부품은 한 번만 처리합니다. 억제된 부품도 처리합니다.
- 실패하거나 찾지 못한 부품이 있어도 나머지는 계속 처리하고, 목록 위쪽에 빨간색으로 표시합니다. 자세한 내용은 결과 폴더의 `summary.csv`에 있습니다.

## FEM과 AFM

- FEM은 Space Systems Thermal / Thermal, mm 기준이고 솔리드 전체를 선형 사면체(TET4)로 채웁니다. 템플릿, 폴리곤 High, Mesh Mating 방식은 [panel](../panel)의 FEM 저널을 따릅니다.
- 자동 크기로 메시가 실패하면 크기를 절반으로 줄여 두 번 더 시도합니다. 직접 입력한 크기는 바꾸지 않습니다.
- 한 부품 안에서 맞닿은 솔리드는 Glue Coincident로 접합합니다. 접합하지 못하면 FEM은 만들고 목록에 표시합니다. 부품과 부품 사이의 열접촉은 지정하지 않습니다.
- AFM은 [PanelAssembly.vb](../panel/source/PanelAssembly.vb)를 수정 없이 내장해 만듭니다. 원래 조립품의 부품마다 FEM을 연결하고, 저장한 뒤 다시 열어 배치 수와 연결을 확인합니다.
- AFM에 필요한 조립품과 하위 PRT의 사본을 결과 폴더에 함께 둡니다. 이 폴더는 통째로 옮기거나 보관하세요.
- FEM이 없는 부품(제외, 실패, inch 단위)은 AFM에서 빠집니다. 억제된 배치도 빠집니다. 최상위 조립품 자체의 솔리드는 FEM만 만듭니다.
- 이름이 같은 서로 다른 PRT가 있으면 AFM을 만들지 않고 알려 줍니다.

명령줄에서는 `AssyIdealizer.exe --run 조립품.prt [--out 폴더] [--nx run_journal.exe] [--hole 25] [--blend 25] [--engraving 0.6] [--step 0] [--skip-fasteners] [--no-fem] [--no-afm] [--element 0]`로 실행합니다. 종료 코드는 완료 0, 실패 1, 일부 처리 또는 중지 2입니다.

## FEM 재료 지정

1. 실행이 끝나면 **FEM 재료 지정**을 누릅니다. 새로 켠 상태에서 누르면 이전 결과 폴더를 고를 수 있습니다.
2. 왼쪽 표에 재료별 밀도, 비열, 열전도율을 입력합니다. 기본 재료는 PCB, General_EEE, Aluminium이고 빈 줄에 더 추가할 수 있습니다. 값은 다음 실행에도 남습니다.
3. 오른쪽에서 FEM을 고르고 재료를 지정한 뒤 **FEM에 물성 입력**을 누릅니다.

- Aluminium에는 module/open_box와 같은 AL6061-T6 값(2700, 896, 167)이 들어 있습니다. PCB와 General_EEE는 비어 있고, 값을 넣기 전에는 입력을 시작하지 않습니다.
- 이름에 PCB나 PWB가 있으면 PCB, EEE가 있으면 General_EEE로 미리 지정됩니다. 바꿀 수 있습니다.
- 재료는 등방성입니다. PCB의 면 방향과 두께 방향 열전도율을 따로 넣을 수는 없습니다. 표면 광학 물성도 넣지 않습니다.
- FEM 파일에 바로 저장하고 다시 열어 값을 확인합니다. 실패한 FEM은 입력 전 상태로 되돌립니다. AFM은 같은 FEM을 참조하므로 다시 만들지 않습니다.
- 지정 내용은 결과 폴더의 `fem_materials.json`에 남습니다.

## 빌드와 검증

Windows에서는 `source\Build.cmd`, Linux에서는 `./build.sh`로 빌드합니다. `dist`의 ZIP에는 같은 exe가 들어 있습니다. `python3 checks/test_assembly.py`는 모의 NX로 실행파일과 세 저널(이상화, FEM, AFM)을 검사합니다(Linux, Mono, .NET SDK의 VB 컴파일러).

1.0은 Windows의 .NET Framework에 없는 함수를 호출해 창이 열리지 않았습니다. 1.0.1부터 .NET Framework 4.8 기준으로 빌드합니다.

**실제 NX에서는 아직 실행하지 않았습니다.** Windows, .NET Framework 4.x, Python 저널과 CAE를 쓸 수 있는 NX 2007이 필요합니다.
