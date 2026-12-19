# NX FEM Automation 공통 작업 지침

## 이상화 작업을 시작할 때

Panel, Longeron, 통합 프로그램과 새 모듈에서 **형상 이상화**를 구현하거나 수정할 때는 [공통 참조 안내](references/idealization/README.md)를 먼저 읽고, [NX ASSY Idealizer 원본](references/idealization/NX_Assy_37.py)에서 해당 함수를 확인한다. 사용자가 실제 이상화 작업에서 가장 잘 작동했다고 평가한 버전이다.

- 후보 검출은 `plan`, 편집 순서와 재시도는 `Runner.process`, 오류 복구는 `Runner.attempt`와 `check_edit`, 원본 PRT 연결은 `process_promoted_node`에서 비교를 시작한다.
- 원본은 비교용으로 보존한다. 변경은 대상 모듈에 적용하고, 모듈별 입력 조건과 보호 형상, 사용자 선택, 승인 절차를 유지한다. 세부 작업은 해당 폴더의 `AGENTS.md`도 따른다.
- 이상화 로직을 변경했다면 참조한 함수, 의도적으로 다르게 처리한 부분과 이유, 확인한 사례를 작업 결과에 남긴다. 독립 테스트와 실제 Siemens NX에서 확인한 결과를 구분한다.
