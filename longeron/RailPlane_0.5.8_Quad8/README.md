# RailPlane 0.5.8 Quad8

론저론과 레일의 이상화, Split, Space Systems Thermal FEM 생성을 각각 실행할 수 있는 배포본 소스입니다.

## 빌드

Windows에서 .NET Framework 4.8을 설치한 뒤 이 폴더에서 `source\Build.cmd`를 실행합니다. 결과 파일은 `source\build\RailPlane_0.5.8_Quad8.exe`입니다. 실행에는 Siemens NX 2007의 NX Open C# 및 Python 저널 환경과 Space Systems Thermal mm 템플릿이 필요합니다.

## 실행 및 확인

1. 이상화한 부품을 선택하고 **① 선택 Split**을 실행합니다. **Split 열기**로 저장된 PRT를 확인합니다.
2. 같은 부품에서 **② 선택 FEM 생성**을 실행합니다. FEM 단계에서 오류가 나면 저장된 Split 결과를 유지한 채 FEM만 재시도할 수 있습니다.

[사용 방법과 로그 안내](README.txt) · [오프라인 시험 방법](tests/README.txt) · [배포 당시 검증 기록](Verification.txt)

시험 대역과 계산 모델로 검증한 결과입니다. 실제 NX 2007에서의 실행은 별도로 확인해야 합니다. 배포본의 내장 저널 해시를 유지하려면 원본 파일의 줄바꿈을 보존하세요.
