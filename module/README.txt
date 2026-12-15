NX Module 3.7  |  3D 비교 및 FEM 생성

준비  Windows 64비트, NX 2007과 CAE 라이선스, 하위 부품이 연결된 원본 PRT

1. EXE를 열고 MODULE_ASSY.prt를 끌어 놓습니다. NX 위치를 물으면 NXBIN의 run_journal.exe를 선택합니다.
   원본 PRT가 있는 폴더를 참조 부품의 첫 검색 위치로 자동 지정합니다.
2. 왼쪽 원본에서 Box를 클릭하거나 목록에서 선택합니다. 오른쪽에서 선택한 Box를 확인하고 [이상화 시작]을 누릅니다.
3. 원본과 새 MODULE_ASSY_i.prt를 비교합니다. [승인 후 FEM 생성]을 누르면 같은 폴더에 MODULE_ASSY_i.fem이 저장됩니다.

왼쪽 드래그로 회전, 오른쪽 드래그로 이동, 휠로 확대합니다. [맞춤]으로 돌아옵니다.
[PRT만 유지] 후 같은 원본을 다시 열면 이어서 진행합니다. 기존 FEM이 있으면 비교만 합니다.
[비교 저장]으로 보관한 자료는 [비교 열기]에서 review.nxcmp를 선택합니다.
해석 전 NX에서 재질과 물성을 지정하세요.

참조 폴더
D:\설계\MODULE_ASSY.prt를 열면 D:\설계 폴더를 먼저 검색하고 기존 NX 검색 폴더도 사용합니다.
해당 폴더가 이미 검색 목록에 있으면 하위 폴더 검색 설정을 유지합니다.
참조 파일을 찾지 못하거나 검색 옵션을 적용할 수 없으면 기존 NX 설정, 저장 당시 경로 순으로 재시도합니다.
기존 _i.prt를 다시 여는 경우도 동일합니다. 각 시도 후 NX 로드 설정을 복원합니다.
같은 이름의 부품이 여러 폴더에 있으면 승인 전 3D 비교에서 선택한 부품을 확인하세요.

개발 및 검증
Windows 실행기와 기존 저장 로직은 유지하고 내장 Python 저널의 open_design 함수만 수정했습니다.
기준 파일은 커밋 e3659ab의 서명되지 않은 module/NX_Module_37.exe입니다.
module 폴더에서 원본 EXE와 서로 다른 새 경로를 지정하여 동일한 결과를 재생성할 수 있습니다.
  python tools/update_reference.py Original.exe Rebuilt.exe
NX 없이 실행하는 모의 로드 테스트
  python -B checks/test_reference.py -v
Windows에서 내장 저널과 결과 이름을 확인하는 자체 검사
  NX_Module_37.exe --self-test
실제 참조 부품 연결과 FEM 생성은 NX 2007 및 CAE 라이선스가 있는 환경에서 검증해야 합니다.

Windows에서 실제 저장 위치를 검사할 때는 Python 3.8 이상으로 checks\folder\run.bat를 실행하세요.
기존 및 입력 폴더 우선 참조 EXE를 지원합니다. 별도 시험용 PRT 사본을 선택해 실행한 뒤
프로그램을 닫으면 검사기 폴더의 CSV에 원본 보존 및 PRT와 FEM의 저장 위치가 기록됩니다.
