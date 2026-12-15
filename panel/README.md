# Panel Lab 0.11

Siemens NX 2007용 샌드위치 패널 열해석 모델링 시험판입니다. 상·하부 Facesheet를 QUAD4 셸로, 코어를 등가 직교이방성 HEXA8 솔리드로 모델링합니다.

**0.11 변경 사항** — 목록의 [선택 삭제] 버튼과 Delete 키, 우클릭 메뉴를 지원합니다. 기본 동작은 목록 및 승인 이력 삭제입니다. 입력 파일까지 이동하려면 휴지통 옵션을 선택하고 한 번 더 확인하세요. NX C# 저널은 `HashSet`과 `System.Linq`에 의존하지 않습니다. 이전 버전을 종료하고 새 EXE에서 작업을 다시 실행하면 수정된 저널이 생성됩니다.

**NX ASSY Idealizer 3.7.7 연동** — [NX Open Python 저널](source/PanelIdealize.py)에서 형상 판정, 재시도, 원본 연결 및 Promote 검증을 수행합니다. [C# 저널](source/Nx.cs)이 이어서 분할과 Sweep 검증을 수행합니다. 설정에서 기존 C# 방식을 직접 선택할 수 있습니다. 각 방식은 따로 실행합니다.

**검증 범위** — Linux의 Mono에서 Windows x64 프로그램을 빌드하고 독립 수치 시험 10종과 승인 제어를 확인했습니다. [이상화 시험](checks/scripts/test_idealize.py)은 Open CASCADE 형상과 모의 NX 인터페이스를 사용합니다. 이 버전은 Windows 및 Siemens NX 2007에서의 PRT·FEM 생성과 열해석을 검증하지 못했습니다.

## 다운로드

| 파일 | 내용 |
| --- | --- |
| [PanelLab.exe](dist/PanelLab.exe) | Windows x64 실행 파일. 파일 화면에서 **Download raw file**을 누르세요. |
| [PanelLab_0.11_Win64.zip](dist/PanelLab_0.11_Win64.zip) | 0.11 실행파일만 담은 ZIP입니다. 압축을 풀고 `PanelLab_0.11.exe`를 실행하세요. |
| [PanelLab_TestKit.zip](dist/PanelLab_TestKit.zip) | EXE, 소스, STEP 시험 형상, 메시 예제, 검증 기록 |
| [SHA256SUMS](dist/SHA256SUMS) | 실행 파일과 ZIP의 SHA-256 체크섬 |
| [사용 안내](docs/guide.txt) · [검증 기록](docs/verification_0.11.txt) | 실행 순서, 적용 조건, 미검증 항목 |

## 처음 실행할 때

1. Windows x64와 .NET Framework 4.8 환경을 권장합니다. 실행 파일에는 디지털 서명이 없습니다.
2. **독립 시험 10종**을 누르면 NX 없이 메시와 수치 계산을 확인할 수 있습니다.
3. NX와 연동하려면 **NX 경로**에서 설치본의 `run_journal.exe`를 선택하세요. 시험 부품으로 먼저 실행하세요.
4. 실제 NX 화면에서 이상화 형상을 검토하고 승인한 뒤 FEM을 생성합니다. 승인본이 변경되면 다시 검토해야 합니다.

재료·축 방향과 계면 조건은 NX Solver에서 대조해야 합니다. 유한 열접촉과 독립 노드의 등온 구속은 `interfaces.csv`를 참조해 별도로 적용하세요.

![독립 시험의 다중 개구부 메시 미리보기](checks/finalpreview.png)

## 빌드 및 시험

[소스](source) 폴더에서 Windows의 `Build.cmd`를 실행하면 NX 저널을 리소스로 묶어 `build\PanelLab.exe`를 만듭니다. 저널 두 개와 사용 안내가 실행 파일에 포함됩니다. NX ASSY 방식은 NX Open Python과 관련 CAE 라이선스가 필요합니다.

명령 프롬프트에서 저장소의 `panel` 폴더로 이동한 뒤 아래 명령으로 독립 시험을 실행할 수 있습니다. 결과는 지정한 새 폴더의 `test.txt`에 저장됩니다.

```bat
start /wait "" "dist\PanelLab.exe" --self-test "%TEMP%\PanelLab-%RANDOM%"
```

[독립 시험 기록](checks/test.txt) · [3D 형상 검증](checks/cad_check.csv) · [BDF 판독 결과](checks/independent_check.txt)

Python 3과 CadQuery를 설치한 개발 환경에서 `python checks/scripts/test_idealize.py`를 실행하면 이상화 시험을 재현할 수 있습니다. [시험 기록](checks/idealization_0.10.txt)에 각 항목을 수록했습니다. 이 시험에는 NX 설치가 필요하지 않습니다.

## 로컬 빌드와 배포

이 폴더에서 편집, 빌드, 시험을 실행해도 파일은 GitHub에 올라가지 않습니다. 저장소 소유자가 업로드를 요청할 때만 변경을 게시합니다.

Python 3.9 이상에서 다음 명령을 사용할 수 있습니다.

- `python tools/build.py verify`로 소스, EXE, ZIP 내용과 체크섬을 대조합니다. 파일을 바꾸지 않습니다.
- `python tools/build.py build`로 빌드와 독립 시험을 실행합니다. 성공하면 로컬 `dist/`에 EXE, ZIP, 체크섬과 [빌드 기록](dist/build.json)을 갱신합니다. Windows에서는 .NET Framework와 PowerShell, Linux에서는 Mono와 mcs가 필요합니다. 기존 ZIP의 STEP 시험 형상과 과거 검증 기록을 재사용합니다.

[검증 기록](docs/verification.txt)은 최초 시험 시점의 기록입니다. 각 배포본의 빌드 환경과 해시는 `dist/build.json`에서 확인하세요.
