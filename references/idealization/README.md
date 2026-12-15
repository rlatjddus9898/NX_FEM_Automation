# NX ASSY Idealizer 공통 참조

[원본 저널 열기](NX_Assy_37.py) · [저장소 공통 지침](../../AGENTS.md)

사용자가 이상화 작업에서 가장 좋은 결과를 얻었던 NX Open Python 저널이다. 파일 상단의 제품명은 **NX ASSY Idealizer 3.7**, `Runner.process`의 로그 버전은 **v3.7.7**이다. Windows와 Siemens NX 2007을 대상으로 작성되었다. 이 폴더는 모듈 구현을 비교할 때 사용한다. 기존 프로그램의 실행 경로나 배포 파일은 바뀌지 않는다.

## 어디부터 읽을까

| 작업 | 원본에서 볼 곳 | 비교할 동작 |
| --- | --- | --- |
| 입력 설정과 단위 | [`load_job`](NX_Assy_37.py#L2007) · [`unit_factor`](NX_Assy_37.py#L1386) | PRT와 STEP/STP 입력, mm와 inch 변환, 작업별 상한 |
| 후보 검출 | [`Snapshot`](NX_Assy_37.py#L1411) · [`plan`](NX_Assy_37.py#L1210) | 같은 바디의 공유 모서리로 인접 면을 구성하고 보호 대상과 중복 후보를 구분 |
| 홀과 블렌드 | [`_hole_sets`](NX_Assy_37.py#L637) · [`_complex_bores`](NX_Assy_37.py#L1051) · [`tangent_fillet`](NX_Assy_37.py#L232) | 내측 원통의 폐합과 축, 입구·단차의 연결을 확인하고 외측 보스나 열린 홈을 구분 |
| 음각과 단차 | [`marking_candidates`](NX_Assy_37.py#L263) · [`stroke_pass`](NX_Assy_37.py#L500) · [`step_candidates`](NX_Assy_37.py#L900) | 문자 판정 근거, 기준 평면과 단차 높이, 후보 간 겹침 |
| 처리 순서 | [`Runner.process`](NX_Assy_37.py#L1862) · [`final_holes`](NX_Assy_37.py#L1842) | 단차 → 음각 → 홀 → 블렌드 순서로 처리하고, 홀 처리가 켜져 있으면 마지막에 전체 솔리드를 다시 검사 |
| 편집과 복구 | [`check_edit`](NX_Assy_37.py#L1520) · [`attempt`](NX_Assy_37.py#L1743) · [`apply_batch`](NX_Assy_37.py#L1784) | 바디·면·비선택 원통과 체적을 검사하고 실패 시 실행 취소 후 복구 상태를 확인한 뒤 재시도 |
| PRT 저장과 원본 연결 | [`process_node`](NX_Assy_37.py#L3682) · [`process_promoted_node`](NX_Assy_37.py#L3562) · [`_promote_recheck`](NX_Assy_37.py#L3525) · [`check_saved`](NX_Assy_37.py#L3239) | 원본과 작업 사본을 구분하고, Promote 경로에서는 저장본을 다시 열어 Master 연결과 승격 바디까지 확인 |
| 어셈블리와 실행 결과 | [`PartBatch`](NX_Assy_37.py#L2947) · [`ReviewBook`](NX_Assy_37.py#L4331) · [`execute`](NX_Assy_37.py#L4959) · [`main`](NX_Assy_37.py#L5135) | 하위 부품 처리, 제외·중지·부분 성공, 비교 자료와 작업 결과 전달 |

원본의 기본 상한은 홀 지름 25 mm, 블렌드 반경 25 mm, 음각 깊이 0.6 mm이다. 단차 처리는 기본값 0으로 꺼져 있다. 프로젝트별 설정을 정할 때는 구조상 보존해야 하는 형상과 해당 모듈의 입력 조건을 먼저 확인한다.

## 기존 모듈과 비교하기

저장소 커밋 [`0c567db`](https://github.com/rlatjddus9898/NX_FEM_Automation/commit/0c567db8e7f20421e3caeb110d4163997923a02a)을 기준으로 확인했다.

- **[Panel Lab 0.11](../../panel/source/PanelIdealize.py)** — `plan`의 구현이 원본과 같다. `PanelPolicy`는 선택한 바디와 보호 면을 구분한다. `_hole_sets`는 관통 여부와 드릴 축을 추가로 기록하고, `check_edit`은 모든 홀 편집에서 체적 확인을 요구한다. 후보 판정을 가져올 때 이 조건을 유지한다. [Panel 작업 지침](../../panel/AGENTS.md)도 확인한다.
- **[Longeron 1.1](../../longeron/Longeron_Windows_1.1.zip)** — ZIP 안의 `source/original/NX_Assy_37.py`가 이 원본과 바이트 단위로 일치한다. 연동용 `source/src/NX_Assy_37.py`는 별도 파일이다. Longeron 모드에서 단일 입력, 작업자 1개, 단차 처리 해제 조건을 검사하고 다음 단계에 편집 지표와 PRT를 전달한다.

## 변경 결과를 확인하는 방법

같은 형상과 같은 상한을 사용해 원본과 대상 모듈의 후보, 제외 사유, 편집 후 잔여 형상을 비교한다. 예를 들어 지름이 상한과 같은 관통 홀, 상한을 넘는 홀, 외측 원통, 보존 대상으로 지정한 면을 각각 확인한다. 차이가 있으면 해당 모듈의 의도된 정책인지 기록한다.

독립 시험에서는 형상 판정과 입력 검사를 확인할 수 있다. NX 연동은 실제 NX에서 시험용 모델로 미리보기, 편집 실패 시 복구, 원본 보존, 저장본 재열기와 Master 연결을 별도로 확인한다. 이 참조본에는 실행기나 NX 설치 파일이 포함되지 않는다.

## 원본 식별

UTF-8, CRLF, 246,733바이트. 저장소 루트에서 다음 명령으로 SHA-256을 확인할 수 있다.

```sh
python -c "import hashlib, pathlib; print(hashlib.sha256(pathlib.Path('references/idealization/NX_Assy_37.py').read_bytes()).hexdigest())"
```

기대값은 `48aa491fb65790ab0558dbc1f0bc12ffbc7d4875a3021261c286e84ffc42fb03`이다.
