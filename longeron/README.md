# Longeron 2.2

NX 조립품 PRT 한 개를 열고 대상 부품마다 `_i.prt`와 `_i.fem`을 한 쌍씩 만듭니다. 하위 조립품도 탐색하며, 같은 원본이 여러 번 배치된 경우 한 번만 처리합니다.

**입력 PRT를 선택하고 이상화 및 FEM 생성을 누르세요.** 입력 파일의 폴더를 자동으로 참조합니다. 파일을 바꾸면 참조 폴더도 바뀝니다. 단차 처리와 메시 크기는 **형상** 탭에서 조정할 수 있습니다.

[![모의 시험에서 왼쪽 원본의 홀 7개를 오른쪽 정리 결과와 비교하는 화면](checks/finalpreview.png)](checks/finalpreview.png)

위 화면은 2.1의 모의 비교 예제입니다. 2.2에서는 작업 탭과 생성 버튼이 바뀌었습니다. **실제 Windows NX 2007에서 PRT·FEM 생성과 열해석은 아직 검증하지 못했습니다.**

## 다운로드

| 파일 | 용도 |
| --- | --- |
| [Longeron_2.2.exe](https://raw.githubusercontent.com/rlatjddus9898/NX_FEM_Automation/main/longeron/dist/Longeron_2.2.exe) | Windows 실행 파일 하나. 3.7 Python 저널과 NX Open VB 저널이 내장되어 있습니다. |
| [Longeron_2.2_Windows.zip](https://raw.githubusercontent.com/rlatjddus9898/NX_FEM_Automation/main/longeron/dist/Longeron_2.2_Windows.zip) | `Longeron_2.2.exe` 한 개만 압축한 파일 |
| [Longeron_TestKit.zip](https://raw.githubusercontent.com/rlatjddus9898/NX_FEM_Automation/main/longeron/dist/Longeron_TestKit.zip) | `Longeron_2.2.exe`, 소스, 설명서, 3.7 비교 예제, 90°·120° STEP과 BDF, 검증 기록 및 스크립트 |
| [간단한 실행 방법](README.txt) · [사용 안내](docs/guide.txt) | 실행 환경과 미리보기 조작법 |
| [SHA256SUMS](dist/SHA256SUMS) · [빌드 정보](dist/build.json) | 배포 파일의 체크섬과 컴파일 환경 |

기존 [Longeron.exe](https://raw.githubusercontent.com/rlatjddus9898/NX_FEM_Automation/main/longeron/dist/Longeron.exe) 링크에서도 같은 2.2 실행 파일을 받습니다. [이전 버전 2.1](https://raw.githubusercontent.com/rlatjddus9898/NX_FEM_Automation/main/longeron/dist/Longeron_2.1_Windows.zip)의 다운로드 주소는 유지합니다. 현재 배포본은 [dist](dist)에 있습니다.

## 사용 순서

1. Windows에서 `Longeron_2.2.exe`를 열고 `frame_ASSY.prt`를 창에 끌어 놓습니다. 참조 부품은 입력 파일과 같은 폴더에서 먼저 찾습니다. NX를 자동으로 찾지 못하면 **NX 연결**에서 `NXBIN\run_journal.exe`를 지정합니다.
2. **입력 미리보기**를 누르면 원본과 제거 후보를 확인할 수 있습니다. 검사 기록과 표시 자료만 저장합니다. 이 단계는 생략해도 됩니다.
3. **이상화 및 FEM 생성**을 누릅니다. 목록에서 부품을 선택하고 **전후 비교**, **입력**, **출력**, **QUAD**로 전환합니다.
4. **결과 폴더**로 `pairs`를 열고, 검토 또는 누락 사유는 **조립품 보고서**에서 확인합니다.

NX 없이 화면만 확인하려면 테스트 패키지를 풀고 **비교 열기**에서 `checks/preview/review.nxcmp`를 선택하세요. 같은 폴더의 표시 파일이 필요합니다. 실제 PRT와 STEP을 읽으려면 NX가 필요합니다.

## 처리 범위

- [NX ASSY 3.7 원본](source/NX_Assy_37.py)으로 형상을 정리합니다. 조립 위치를 합성한 전체 모델 대신 각 부품 자체의 솔리드를 표시합니다.
- 두 평면 플랜지가 이어진 단면에서 길이가 최대 폭의 두 배 이상인 부품을 우선 선택합니다. 파일명·표시명·인스턴스명의 `rail`, `longeron`, `longern`도 참조합니다. 이름이 맞아도 지원 단면과 체적, 메시 품질을 확인합니다.
- 최종 PRT는 3.7이 저장한 형상과 같습니다. 추가 직각화, 분할 및 셸 계산은 부품별 STEP과 FEM에 반영됩니다. 기본 재료는 예시입니다. 해석 전에 단위·물성·두께·오프셋·접합 및 경계조건을 확인하세요.

## 소스와 검증

[소스](source) · [빌드 도구](tools/build.py) · [검증 범위와 재현 방법](docs/verification_2.2.txt) · [저널 시험](checks/idealization_2.2.txt) · [조립품 및 단일 파일 모의 시험](checks/assembly_2.2.txt) · [이전 2.1 검증 기록](docs/verification_2.1.txt)

Windows의 .NET Framework 4.8 환경에서 `source\Build.cmd test`를 실행하면 `source\build\Longeron_2.2.exe`를 만들고 독립 시험을 실행합니다. 저장소의 `longeron` 폴더에서 Python 3.9 이상으로 다음 명령을 사용할 수 있습니다.

```text
python tools/build.py verify
python tools/build.py build
```

`verify`는 기존 배포본을 대조합니다. `build`는 소스를 컴파일하고 독립 시험과 두 예제를 실행한 뒤 로컬 `dist`만 갱신합니다. Linux 빌드에는 Mono와 mcs가 필요합니다. 명령은 GitHub에 업로드하지 않습니다.
