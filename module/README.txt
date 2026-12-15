NX Module 3.7 실행 방법

준비  Windows 64비트, Siemens NX 2007 및 CAE 라이선스, 하위 부품을 열 수 있는 원본 조립품

1. NX_Module_37.exe를 실행하고 MODULE_ASSY.prt를 선택합니다.
   NX 위치를 묻는 경우 NXBIN 폴더의 run_journal.exe를 선택합니다.
2. Box와 요소 크기를 확인하고 [이상화 시작]을 누릅니다.
3. CAD 승인 창에서 [예]를 누르면 원본 폴더에 두 파일이 저장됩니다.
   MODULE_ASSY_i.prt   이상화 형상
   MODULE_ASSY_i.fem   HEXA8 메시

[아니요]를 누르면 PRT만 남습니다. 같은 원본을 다시 선택하면 FEM 단계부터 이어집니다.
기존 FEM은 덮어쓰지 않습니다. 해석 전 재질과 물성을 NX에서 지정하세요.
