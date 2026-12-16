# Longeron 2.6

[Longeron_2.6.exe](dist/Longeron_2.6.exe) · [Longeron_2.6_Windows.zip](dist/Longeron_2.6_Windows.zip) · [실행 파일·소스·예제·검사 기록](dist/Longeron_TestKit.zip)

1. **Frame_assy.prt**를 열면 왼쪽에 조립품의 하위 부품 목록이 나타납니다. 참조 폴더와 기본 저장 위치는 입력 파일이 있는 폴더입니다.
2. **파일명을 한 번 클릭**하면 오른쪽에 해당 PRT의 입력 형상이 나옵니다. 미리보기를 바꿔도 체크 상태는 유지됩니다.
3. 필요한 부품만 체크하고 **일괄 이상화 실행**을 누릅니다. 예를 들어 `top_rail_b.prt`와 `st_longeron.prt`만 체크하면 두 부품의 `*_split.prt`와 `*_i.prt`를 저장합니다. `baseframe.prt`는 그대로 둡니다.
4. 이상화가 끝나면 왼쪽에서 부품명을 다시 클릭합니다. 왼쪽에는 원본 PRT, 오른쪽에는 그 부품의 `_i.prt`가 함께 표시됩니다. 미처리 부품을 선택하면 이전 결과를 지웁니다.
5. 필요한 부품을 골라 **FEM 생성**을 누릅니다. 기존 `*_i.prt`를 열어 바로 FEM을 만들 수도 있습니다.

[이상화 후 부품명 클릭 화면](checks/rowpair_2.6.png) · [설정 화면](checks/settings_2.6.png)
화면은 모의 조립품과 합성 형상으로 촬영했습니다.

## 단차 제거와 바디 분할

왼쪽에서 부품을 선택하고 **분할 바디**를 누르면 저장 후 다시 읽은 솔리드가 색으로 구분됩니다. 하단에는 바디와 면 개수가 나옵니다. NX에서 직접 확인하려면 입력 폴더의 **`*_split.prt`**를 여세요.

[분할 바디 화면 보기](checks/splitbodies_2.6.png)

| 결과 | 용도 |
|---|---|
| `*_split.prt` | 단차를 채운 후 분할한 3D 솔리드. 각 바디를 개별 선택할 수 있습니다. |
| `*_i.prt` | 셸을 표시하고 분할 솔리드를 숨긴 FEM용 형상입니다. |
| `*_rectified.prt` | 경사가 있을 때만 저장하는 중간 단계입니다. 직각화한 홈의 두께가 아직 남아 있습니다. |
| `*_i.fem` | FEM 생성으로 만든 QUAD 메시입니다. |

1. 경사진 두께 전이를 체적이 보존되는 위치에서 직각화합니다. 이어서 같은 플랜지의 평행한 면을 최외곽 높이까지 채웁니다. **경량화 바닥도 채우므로 체적과 질량이 증가할 수 있습니다.** 높이 상한은 기본 0으로 제한이 없습니다. 양수는 최대 높이(mm)입니다. 지정한 보호면과 수직 보강재는 유지합니다.
2. 단차 제거 후 남은 **모든 평면**을 연장해 전체 솔리드를 자릅니다. 원본과 직각화 형상의 축방향 경계, 수직 보강재 중심도 반영합니다. 중복 평면은 하나로 합치고 내부를 가르지 않는 면은 절단하지 않습니다. 바디마다 폐합, 체적, 절단 경계와 재개방 후 형상을 확인합니다.
3. 셸은 QUAD 품질을 위해 별도로 분할합니다. 기본 기준면은 Inner입니다. 셸 생성이 실패해도 먼저 검사를 통과한 분할 PRT를 유지합니다. 단면을 인식하지 못한 선택 부품은 기존 평면만으로 분할이 가능한 경우 원래 단차가 남았음을 표시합니다.

### 120° 시험편

[원본 STEP](checks/solid_2.6/00_source.step) · [직각화 STEP](checks/solid_2.6/02_rectified.step) · [단차 제거 STEP](checks/solid_2.6/03_replaced.step) · [분할 STEP](checks/solid_2.6/04_split.step) · [6종 실측 기록](checks/split_2.6.csv)

길이 200 mm 시험편의 8 → 4 → 8 mm 구간은 8 mm로 통합됐습니다. 채움으로 체적이 24,000 mm³ 늘었고, 분할된 21개의 체적 합은 반올림해 166,400 mm³입니다. Open CASCADE에서 형상을 직접 다시 읽은 결과입니다.

## 적용 범위

두 평면 플랜지와 직사각형·삼각형 수직 보강재를 대상으로 합니다. 폭 전체에 걸친 평면 전이를 지원합니다. 두 외측면이 직접 교차하는 일체형 코너는 한쪽 플랜지의 두께가 일정해야 합니다. 표시 없는 면의 용도는 형상으로 추정합니다. 중요 면은 [보호 지정 방법](docs/guide.txt)을 확인하세요. 형상은 계산한 경계로 재구성하고 접합은 공통 절점으로 구현합니다. NX 트리에 Replace Face, Split 또는 Mesh Mating 조건을 따로 남기지 않습니다.

Windows, .NET Framework 4.8, NX의 CAD·CAE 및 Python·VB 저널 실행 환경이 필요합니다. 물성 기본값은 예시입니다. 실제 해석 전 단위와 물성, 두께·오프셋, 변경 체적, 접합과 경계조건을 확인하세요.

[사용 안내](docs/guide.txt) · [검증 범위와 한계](docs/verification_2.6.txt) · [소스](source) · [빌드 도구](tools/build.py) · [SHA256SUMS](dist/SHA256SUMS) · [빌드 정보](dist/build.json)

독립 형상·메시 검사 및 모의 NX 실행을 수행했습니다. 실사용 조립품과 Windows NX에서의 저장·재개방 및 해석은 미검증입니다.

[Longeron.exe](dist/Longeron.exe)는 같은 2.6 버전입니다. 이전 버전 [2.5](dist/Longeron_2.5_Windows.zip) · [2.4.1](dist/Longeron_2.4.1_Windows.zip) · [2.4](dist/Longeron_2.4_Windows.zip) · [2.3](dist/Longeron_2.3_Windows.zip) · [2.2](dist/Longeron_2.2_Windows.zip) · [2.1](dist/Longeron_2.1_Windows.zip)
