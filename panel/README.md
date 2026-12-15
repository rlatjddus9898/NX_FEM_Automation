# Panel Lab 0.14

**PRT 불러오기 → 이상화 실행 → FEM 생성 → 물성 입력(선택)**

이미 이상화한 파일은 **I_PRT 열기 → FEM 생성**만 누르세요. `*_i.prt`를 창에 끌어 놓아도 됩니다. 파일을 바꿀 때마다 해당 파일이 있는 폴더를 먼저 참조합니다.

- [PanelLab_0.14.exe](dist/PanelLab_0.14.exe)를 실행하거나 [PanelLab_0.14_Win64.zip](dist/PanelLab_0.14_Win64.zip)을 풀어 같은 이름의 실행 파일을 여세요. Windows 64비트, .NET Framework 4.8, NX 2007과 CAE 실행 환경이 필요합니다.
- NX가 자동으로 연결되지 않을 때만 **NX 경로**에서 `NXBIN\run_journal.exe`를 지정하세요.
- 단일 결과는 자동으로 연결합니다. 조립품 결과가 여러 개면 **FEM 생성**에서 대상 `*_i.prt`를 선택합니다.
- 첫 FEM은 물성 없이 I_PRT 옆에 저장합니다. 물성을 입력하면 별도 FEM을 만듭니다. 연결된 `*_layers.prt`가 있는 작업 폴더도 보관하세요.
- 기존 승인과 일괄 처리는 **더보기 → 고급 작업 관리**에서 사용할 수 있습니다.

기존 바로가기용 [PanelLab.exe](dist/PanelLab.exe)는 버전이 표시된 실행 파일과 내용이 동일합니다. 파일 속성의 **자세히 → 파일 버전**에서 0.14.0.0을 확인할 수 있습니다.

실제 Windows와 Siemens NX 환경에서의 생성 및 열해석은 아직 검증하지 못했습니다.

[사용 안내](docs/guide.txt) · [검증 범위](docs/verification_0.14.txt) · [소스와 검증 자료](dist/PanelLab_TestKit.zip)
