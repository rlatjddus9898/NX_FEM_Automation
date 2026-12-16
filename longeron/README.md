# Longeron 2.4

[Longeron_2.4.exe](dist/Longeron_2.4.exe) · [Longeron_2.4_Windows.zip](dist/Longeron_2.4_Windows.zip) · [실행 파일·소스·예제·검사 기록](dist/Longeron_TestKit.zip)

1. **Frame_assy.prt**를 열면 왼쪽에 조립품의 하위 부품 목록이 나타납니다. 참조 폴더와 기본 저장 위치는 입력 파일이 있는 폴더입니다.
2. **파일명을 한 번 클릭**하면 오른쪽에 해당 PRT의 입력 형상이 나옵니다. 미리보기를 바꿔도 체크 상태는 유지됩니다.
3. 필요한 부품만 체크하고 **일괄 이상화 실행**을 누릅니다. 예를 들어 `top_rail_b.prt`와 `st_longeron.prt`만 체크하면 두 부품의 `*_i.prt`를 저장합니다. `baseframe.prt`는 그대로 둡니다.
4. 전후 비교에서 보라색 보존 면을 확인하고 **FEM 생성**을 누릅니다. 전체 또는 한 부품을 골라 `*_i.fem`을 만들 수 있습니다. 기존 `*_i.prt`를 열면 바로 FEM을 만들 수 있습니다.

[부품 선택 화면](checks/selection_2.4.png) · [설정 화면](checks/settings_2.4.png) · [이상화 전후 비교](checks/result_2.4.png)
화면은 예시 파일명을 적용한 모의 조립품과 합성 형상으로 촬영했습니다.

## 단차, 분할과 셸

- **이상화 · FEM 설정**에서 최대 단차 높이와 기준면을 지정합니다. 기본은 **5 mm, Inner Surface**입니다. 높이 0은 통합을 끕니다.
- 같은 플랜지에서 평행한 면의 법선 거리를 계산합니다. 조건에 맞는 연속 단차는 구간의 최외곽 평면까지 채우고 인접 면을 연장하거나 잘라 다시 연결합니다. 경량화·보강·주요 체결·열전달 보호 영역과 용도가 불확실한 단차는 유지합니다. 목록의 **보존** 표시 위에 마우스를 올리면 위치와 이유가 나옵니다.
- 직각화한 두께 경계, 폭 변화, 수직 보강재 접합선과 추가 메시 분할 위치를 양쪽 플랜지에 맞춥니다. 필수 경계가 너무 가까워 짧은 모서리를 피할 수 없으면 해당 부품의 처리를 중단하고 원인을 기록합니다.
- Inner는 국부 두께의 절반만큼 셸 오프셋을 적용하고 Mid는 두께 전이부를 연결합니다. Auto는 두 플랜지의 조합 네 가지에서 접합과 QUAD 품질을 검사합니다. 원래 두께와 적용 두께는 `thickness.csv`에서 비교합니다.

## 적용 범위

두 평면 플랜지로 이루어진 긴 부재와 지원되는 직사각형·삼각형 수직 보강재를 대상으로 합니다. 표시 없는 면의 용도는 형상으로 추정합니다. 중요 면은 [보호 지정 방법](docs/guide.txt)을 확인하세요. 형상은 계산한 경계로 재구성하고 접합은 공통 절점으로 구현합니다. NX 트리에 Replace Face, Split 또는 Mesh Mating 조건을 따로 남기지 않습니다.

Windows, .NET Framework 4.8, NX의 CAD·CAE 및 Python·VB 저널 실행 환경이 필요합니다. 물성 기본값은 예시입니다. 실제 해석 전 단위와 물성, 두께·오프셋, 변경 체적, 접합과 경계조건을 확인하세요.

[사용 안내](docs/guide.txt) · [검증 범위와 한계](docs/verification_2.4.txt) · [소스](source) · [빌드 도구](tools/build.py) · [SHA256SUMS](dist/SHA256SUMS) · [빌드 정보](dist/build.json)

독립 형상·메시 검사 및 모의 NX 실행을 수행했습니다. 실사용 조립품과 Windows NX에서의 저장·재개방 및 해석은 미검증입니다.

[Longeron.exe](dist/Longeron.exe)는 같은 2.4 버전입니다. 이전 버전 [2.3](dist/Longeron_2.3_Windows.zip) · [2.2](dist/Longeron_2.2_Windows.zip) · [2.1](dist/Longeron_2.1_Windows.zip)
