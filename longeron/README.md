# Longeron 2.3

[Longeron_2.3.exe](dist/Longeron_2.3.exe) · [Windows ZIP](dist/Longeron_2.3_Windows.zip) · [실행 파일과 소스, 예제, 시험 기록](dist/Longeron_TestKit.zip)

1. 설계 PRT 또는 STEP을 열고 **이상화 실행**을 누릅니다. 입력 폴더에 부품별 `*_i.prt`를 저장합니다.
2. **FEM 생성**을 누르면 QUAD 메시와 접합을 검사한 뒤 `*_i.fem`을 저장합니다. 여러 부품이 있으면 전체 또는 한 부품을 선택할 수 있습니다.

이미 `*_i.prt`가 있으면 그 파일을 열고 **FEM 생성**만 누르세요. 입력을 바꾸면 참조 폴더와 기본 저장 위치가 함께 바뀝니다. 이름이 겹치면 새 결과에 번호를 붙입니다.

## 형상과 메시

- 두 평면 플랜지가 이어진 길쭉한 단면을 대상으로 합니다. 기본 설정에서 연속된 단차를 높이 제한 없이 제거합니다. 실제 폭·테이퍼 변화와 보호 지정 영역, 리브 위치는 유지합니다.
- 이상화한 PRT에 사각형 셸 면을 나눠 저장합니다. FEM 생성은 저장된 분할면을 다시 읽습니다. 분할 정보가 없는 구버전은 지원되는 솔리드에서 FEM용 면을 계산합니다.
- 맞닿는 면은 공통 모서리의 절점 번호와 좌표를 일치시킵니다. NX 트리에 별도 Mesh Mating 조건은 추가하지 않습니다. 접합 목록은 `mating.txt`, 품질 기록은 `quality.csv`에 남습니다.
- **FEM 설정**의 물성은 예시입니다. 해석 전 재료, 단위, 두께, 경계조건과 형상 변화량을 확인하세요.

## 환경과 검증

Windows, .NET Framework 4.8 및 Siemens NX 2007의 CAD·CAE와 Python·VB 저널 실행 환경이 필요합니다. NX를 자동으로 찾지 못하면 실행 시 `NXBIN\run_journal.exe`를 선택합니다.

[사용 안내](docs/guide.txt) · [검증 범위](docs/verification_2.3.txt) · [소스](source) · [빌드 도구](tools/build.py) · [SHA256SUMS](dist/SHA256SUMS) · [빌드 정보](dist/build.json)

독립 시험과 모의 NX 실행을 수행했습니다. 실제 Windows NX에서의 PRT와 FEM 저장, 화면 동작, 해석은 아직 검증하지 못했습니다.

기존 [Longeron.exe](dist/Longeron.exe)도 같은 버전입니다. [2.2](dist/Longeron_2.2_Windows.zip)와 [2.1](dist/Longeron_2.1_Windows.zip)의 이전 패키지는 그대로 유지합니다.
