# -*- coding: utf-8 -*-
"""
NX Open Journal : 복사(Radiation) Enclosure 용 그룹 만들기

무엇을 하는가
-------------
.sim 의 2D 요소마다 **top 면**(절점 순서로 정한 요소 법선 쪽)과 **bottom 면**(반대쪽)이
어디를 보는지 가려 그룹 네 개를 만듭니다.

  [RAD]_External_Top      top 면이 외부 열환경(우주)을 본다
  [RAD]_External_Bottom   bottom 면이 외부를 본다
  [RAD]_Internal_Top      top 면이 내부(다른 요소)를 본다 - 내부 복사 열교환
  [RAD]_Internal_Bottom   bottom 면이 내부를 본다

복사 경계조건(외부 열환경 · 내부 Enclosure)에서 그룹과 면(Top / Bottom)을 고르시면 됩니다.

면마다 이렇게 가립니다
----------------------
  1. 재료 안: 그 면 바로 앞의 점이 3D 요소 안이다 - Surface Coating 쉘의 솔리드 쪽 면,
     다른 솔리드와 맞닿은 면. 어느 그룹에도 넣지 않는다.
  2. 맞닿음: 법선 방향 광선이 contact_gap(mm) 안에서 다른 면에 닿는다. 넣지 않는다.
  2b. 설계 접촉: 구조 설계(.prt)에서 두 부품이 맞닿은 면 (nx_boltscan.py 가 찾아
     nx_bolt_scan_contacts.csv 에 씀) 을 향한 면. 맞닿은 면은 view factor 가 생기지 않고
     복사 열교환도 없다. 넣지 않는다. 요소가 접촉면과 나란하고, 중심이 접촉 영역 안이고,
     그 부품 두께 안(중립면)에 있고, 접촉면 쪽을 보며, 그 사이에 다른 요소가 없을 때.
     요소가 접촉면 위에 있으면(솔리드의 Surface Coating) 재료 쪽이 아닌 면.
  3. 외부 / 내부 (2.4) - 공간마다: 같은 공기 (공간) 를 보는 면은 서로 복사를 주고받으므로 같은
     Enclosure 에 둔다.
     a. 공간 나누기: 공간을 칸으로 나눠 빈 칸이 이어진 덩어리마다 번호를 붙인다. 모델 밖과
        open_space_size (30mm) 이상 열린 곳으로 이어진 덩어리가 **바깥** (Baffle · 'ㄷ' 안
        포함), 그보다 작은 구멍 · 틈으로만 이어진 덩어리는 **닫힌 공간** (위성 내부, 부품
        상자 안 등).
     b. 면 앞 공간: 법선 방향으로 처음 만나는 빈 칸. 앞이 좁으면 (구조물 사이 틈 - contact_gap
        (1mm) 이상이면 서로 보는 면) 틈 가운데에서 면과 나란히 틈을 따라가 틈이 열린 공간
        (앞이 넓으면 비스듬히 본 공간도), 그래도 모르면 같은 공기 쪽 이웃 면 (변을 같이 쓰고 사이에 다른 요소가
        없는 쪽) · 마주 보는 면이 정한 공간.
     c. 바깥이면 외부. 닫힌 공간은 **공간 전체**가 우주로 가는 비율 (그 공간 면들의 View
        Factor to space, 면적 평균 - 코사인 가중 광선) 이 external_view (1%) 이상이면 공간
        전체 외부 (많이 새는 공간), 아니면 전체 내부. Enclosure 안 요소의 View Factor 합은
        1 이어야 하므로 (Simcenter 3D SST 'Model checks') 조금 새는 공간은 내부로 둔다.
     d. 공간을 못 정한 면만 면마다 우주로 가는 비율 (external_view 이상이면 외부).
     external_view 0 이면 공간을 보지 않고 우주가 보이는 방향이 하나라도 있으면 외부 (2.2).
  4. 내부 공간마다 따로 (3.1): 내부 면을 서로 복사를 주고받는 무리 (같은 닫힌 공간 · 같은 쪽
     이웃 면 · 광선이 처음 닿은 내부 면) 로 묶어 무리마다 그룹 두 개 ([RAD]_Internal_01_Top /
     _Bottom) 와 Enclosure Radiation 하나. 서로 안 보는 면은 나눠도 결과가 같고 계산이 가볍다.
     내부 공간이 하나면 [RAD]_Internal_Top / _Bottom 그대로 (internal_split).
  작은 구멍 (3.2): 두 방향 다 small_hole_size (15mm) 보다 작은 구멍 (볼트 · Venting 구멍) 은 없는
     것으로 - 그 구멍으로만 보이는 우주는 세지 않고, 그 구멍 너머와는 공간을 잇지 않는다.
  공간 나누기 (3.6, 기본): 위 3 · 4 대신 - 공간 = 구조물로 둘러싸인 공기 덩어리. 모든 요소를 칸에
     놓고 바깥에서 채워 (space_hole_size 50mm 보다 작은 구멍은 막힌 것으로) 바깥까지 채워진 곳이
     외부, 채워지지 않은 덩어리마다 내부 공간 (구조물 몇 겹 안인지 순으로 01, 02 ...). 바깥과 넓게
     맞닿은 덩어리 (판 사이 · 홈) 는 외부. space_method: "legacy" 면 위 3 · 4 (3.4 까지).
  지정한 공간 (3.5): spaces 에 내부 공간마다 벽 부품 (FEM 이름) 을 적으면 위 3 · 4 대신 - 벽
     부품만 놓고 바깥에서 채워 (space_hole_size 보다 작은 구멍은 막힌 것으로) 채워지지 않는
     곳이 그 공간 안. 여러 공간 안이면 가장 안쪽, 어느 공간에도 안 들면 외부. 공간마다 그룹
     두 개 ([RAD]_Internal_<이름>_Top / _Bottom) 와 Enclosure 하나.
  좁은 목 (3.4): 바깥과 이어진 공간도 면에서 바깥까지 가장 넓은 길이 확 좁아지는 곳 (목 -
     렌즈 경통 · 하우징 구멍) 이 너머 면 넓이에 견줘 작으면 (pocket_exchange 5%) 목 너머를
     닫힌 공간처럼 c 로 가른다. 목은 창 · [RAD]_Check_Opening 에 보이고, close_openings
     ([x, y, z, 반지름], 3.3) 로 그 자리를 막을 수도 있다.
면과 광선은 FEM 요소 - 2D 요소와 3D 메시의 겉면(다른 3D 요소와 같이 쓰지 않는 면) - 이
막는다 (SST 가 View Factor 를 계산하는 형상).

쓰는 법
-------
.sim 을 열고 File -> Execute -> NX Open... -> journal/nx_radiation_groups.py.
nx_create_couplings.py 가 같은 폴더에 있어야 합니다 (요소 · 그룹 함수를 같이 씁니다).
설계 접촉을 빼려면 (design_contacts, 기본 켬) nx_boltscan.py 도 같은 폴더에 두시고,
구조 설계 어셈블리(.prt)를 형상까지 로드해 두세요 (Thermal Coupling 과 같음).
설정은 Coupling/config/radiation_groups.json. Ctrl+Z 한 번으로 되돌립니다.
"""
from __future__ import print_function

import array
import bisect
import collections
import fnmatch
import io
import math
import os
import re
import time
import traceback

import NXOpen

#: 도구 버전 - journals/ 의 저널 전체가 같은 버전입니다 (README 의 "버전").
VERSION = "0.9.15 (2026-12-03)"

CONFIG_FILENAME = "radiation_groups.json"
HELPERS_FILENAME = "nx_create_couplings.py"

DEFAULTS = {
    # true 면 가려서 개수만 보이고 그룹은 만들지 않습니다.
    "dry_run": False,
    # 그룹 이름
    "external_top": "[RAD]_External_Top",
    "external_bottom": "[RAD]_External_Bottom",
    "internal_top": "[RAD]_Internal_Top",
    "internal_bottom": "[RAD]_Internal_Bottom",
    # (3.5) 내부 공간을 벽 부품으로 지정: {"공간 이름": ["벽 이름", ...], ...}. 벽 이름은 FEM
    # 이름 (_fem1 없이) · 메시 이름 · "FEM/메시", * ? 와일드카드. 공간마다 벽 부품만 놓고 바깥에서
    # 채워 (space_hole_size 보다 작은 구멍 - 렌즈 경통 · 커넥터 자리 · 볼트 구멍 · 틈 - 은 막힌
    # 것으로) 채워지지 않는 곳이 그 공간 안 - 그룹 [RAD]_Internal_<이름>_Top / _Bottom 과
    # Enclosure 하나. 여러 공간 안이면 가장 안쪽, 어느 공간에도 안 들면 외부. 비우면 3.4 까지의
    # 자동 공간 나누기.
    "spaces": {},
    # (3.6) 공간을 나눌 때 이보다 작은 구멍 · 틈 (mm) 은 막힌 것으로 (렌즈 경통 · 커넥터 자리)
    "space_hole_size": 50.0,
    # (3.6) 공간 나누기: "auto" = 구조물로 둘러싸인 공기 덩어리 (기본), "legacy" = 3.4 까지의
    # 방식 (open_space_size 칸 · 새는 비율 · 목 · 잇기 광선). spaces 를 적으면 그것으로.
    "space_method": "auto",
    # 바깥과 맞닿은 칸 면이 벽과 맞닿은 칸 면의 이 비율 이상인 덩어리 (판 사이 · 바깥의 홈) 는
    # 바깥으로 본다.
    "space_open_ratio": 0.1,
    # (3.7) 서로 보는 공기 덩어리는 한 공간: 덩어리 면에서 쏜 광선이 자기보다 넓은 덩어리에
    # space_merge_share, 바깥에 space_open_share 이상 닿으면 (가장 많이 보는 한 곳에) 합친다 -
    # 칸보다 좁은 틈으로 쪼개진 덩어리 · 구멍으로 바깥이 보이는 곳. (3.8) small_hole_size 보다
    # 작은 구멍 너머는 셈하지 않고, 면 넓이의 space_cavity_part 이상이 한 메시인 덩어리 (부품 속
    # 빈 곳) 는 다른 내부 공간에 space_cavity_share 이상 볼 때만. 0 이면 끔.
    "space_merge_share": 0.03,
    "space_open_share": 0.01,
    # (3.33) 설계 형상 공간: 비율은 덩어리가 넓을수록 같은 구멍도 작게 나온다 (벽 100 만 mm2 인
    # 하우징 안의 3% 는 3 만 mm2 구멍). 그래서 **열린 넓이 (mm2)** 로도 가른다 - 덩어리 광선이
    # 닿은 비율 x 덩어리 벽 넓이 = 그 사이 열린 곳의 넓이 (View Factor 의 상반성). 내부 공간끼리는
    # space_merge_area (15 x 15mm), 바깥과는 space_open_area (20 x 20mm) 이상 열려 있으면 비율이
    # 기준 아래여도 합친다. small_hole_size 보다 작은 구멍 · space_min_opening 보다 좁은 틈은
    # 그대로 셈하지 않는다. 0 이면 끔 (3.32 까지처럼 비율만)
    "space_merge_area": 225.0,
    "space_open_area": 400.0,
    # (3.35) FEM 에 없는 설계 부품 (보호 덮개 · 더미 · 치구 - 이름이 맞는 FEM 메시가 없는 3D 부품) 이
    # 막은 넓은 입구: 닫힌 공간의 광선이 그런 부품만 지나 바깥에 이 비율 이상 닿으면 그 공간은 외부
    # (해석 모델에는 그 부품이 없어 복사가 그대로 나간다). 커넥터처럼 작은 자리를 메운 부품은 비율이
    # 낮아 그대로 닫힌 공간. 0 이면 끔
    "space_cover_share": 0.05,
    # (0.9.3) 그 비율이 아래여도 그런 부품 너머 열린 넓이 (본 비율 x 벽 넓이, mm2) 가 이 이상이면
    # 외부 - 베인이 많은 Baffle 은 벽이 넓어 입구 (지름 100mm) 가 5% 가 안 된다. 0 이면 비율만
    "space_cover_area": 2000.0,
    # (0.9.3) 복사를 막지 않는 것으로 볼 부품 · 메시 이름 (렌즈 · 창 - "*Lens*"). FEM 에 없는 3D
    # 부품처럼, 닫힌 공간의 광선이 이 부품만 지나 바깥에 닿으면 그 공간은 외부. 이름은 spaces 와 같게
    "see_through_parts": [],
    "space_cavity_part": 0.8,
    "space_cavity_share": 0.1,
    # (3.9) 이보다 좁은 틈 (mm - FEM 판이 모서리에서 다 만나지 않은 틈 · 맞닿은 부품 사이) 너머로
    # 보이는 것은 막힌 것으로 본다 (덩어리 합치기 · 좁은 틈 공간이 바깥을 보는지).
    "space_min_opening": 1.0,
    # (3.9) 이 메시 · FEM 이 가장 넓은 공기 덩어리는 합치지 않고 따로 공간 (부품 속 빈 곳 - DCDC
    # 케이스 안 등). 이름은 spaces 와 같게 (FEM 이름 · 메시 이름 · "FEM/메시", * ? 와일드카드).
    "space_keep": [],
    # (3.10) 벽 넓이 (mm2) 가 이보다 작은 내부 공간 (DCDC 케이스 안 등) 은 둘러싼 내부 공간에 넣는다
    # (반대쪽 면 · 가장 가까운 면의 공간). 0 이면 끔.
    "space_join_area": 5000.0,
    "space_merge_seconds": 180.0,
    # (3.7) 맞닿은 면 (FEM contact_gap 안 · 설계 접촉) 도 앞 공간의 그룹에 넣는다 (기본은 뺌 -
    # 맞닿은 면은 복사 열교환이 없다). [RAD]_Check_Contact 에는 그대로 보인다.
    "contact_faces_in_spaces": False,
    # (3.20) 공간 (External / Internal 01 ...) 을 나눌 형상: "design" 은 3D 구조 모델 (볼트 스캔이 읽은
    # 설계 바디를 UF Facet 으로) - FEM 의 중립면 · 안쪽 면 메시가 만든 샛길이 없다. 요소 면은 제 부품
    # 재료를 지난 공기에서 본다. "fem" 은 3.19 까지처럼 FEM 형상. 설계 형상을 못 읽으면 FEM 으로.
    "space_geometry": "design",
    # 설계 형상으로 나눌 때 FEM 형상으로도 나눠 외부 / 내부가 바뀐 면을 메시마다 알린다
    "space_compare": False,
    # (3.31) 설계 형상에서도 space_hole_size 참고 줄 (바깥 채우기 두 번 더)
    "space_hints": False,
    # 공간의 벽으로 쓸 설계 부품: "all" (커넥터 · 창 · 볼트까지) 또는 "thermal" (열모델 부품만)
    "design_space_parts": "all",
    "design_facet_tolerance": 0.3,
    "design_facet_angle": 20.0,
    "design_facet_limit": 3000000,
    # 요소 면에서 설계 재료를 지나 공기를 찾을 거리 (mm) · 면 뒤에서 시작할 거리 (FEM 이 설계 면
    # 바로 위 · 조금 안쪽에 있을 때)
    "design_launch_limit": 30.0,
    "design_launch_back": 1.0,
    # 재료를 나오자마자 이 거리 (mm) 안에서 다른 부품에 들면 맞닿음 (뺌, Check_Contact). 0 이면 끔
    "design_touch_gap": 0.3,
    # (3.23) 설계 형상에서 이 크기 (mm) 이상 구멍으로 바깥과 이어진 공기 덩어리는 바깥 - 우주로 가는
    # 비율 (space_open_share 1%) 로 가르지 않는다 (깊은 Baffle 의 날개 사이). 0 이면 끔
    "design_open_size": 20.0,
    # (3.28) FEM 영역에서 이만큼 (mm) 넘게 떨어진 3D 부품은 공간 나누기에서 뺀다 (0 이면 모두)
    "design_space_margin": 100.0,
    # (3.24) 설계 형상 공간의 벽: "design" = 설계 바디 (+ 설계 부품과 이름이 맞지 않는 FEM 메시),
    # "both" = 3.23 까지처럼 FEM 요소 + 설계 바디
    "space_walls": "both",
    # (3.27) 맞닿음 판정 기준: "design" = 3D 구조 모델 (설계에서 맞닿으면 뺌 - FEM 앞 요소와 상관없이,
    # FEM 법선 contact_gap 안이어도 3D 에서 떨어지면 넣음), "fem" = 3.26 까지 (FEM 앞 요소가 상대 부품일
    # 때만 뺌 - Element 9762 규칙)
    "contact_basis": "design",
    # (3.17) 맞닿은 면 (FEM contact_gap 안 · 설계 접촉) 둘레에 FEM 틈을 가로지르는 보이지 않는 막
    # (close_openings 처럼 공간 나누기 · 광선에만) - 설계에서 맞닿은 곳의 FEM 틈 (중립면 · 떨어진
    # 체결면) 으로 광선이 새어 내부 공간이 바깥과 합쳐지지 않게. false 면 3.16 까지처럼.
    "contact_curtains": True,
    # 공간을 볼 칸 크기 (mm) - 벽 사이가 이보다 좁은 곳은 광선 (면 앞 26 방향 중
    # space_wall_share 이상이 벽) 으로. 칸 수가 space_cells_limit 를 넘으면 칸을 키운다.
    "space_cell": 5.0,
    "space_wall_share": 0.8,
    "space_cells_limit": 3000000,
    # (3.1) 내부 면을 서로 보는 공간마다 따로 - 공간마다 그룹 두 개 · Enclosure Radiation 하나.
    # 서로 안 보는 면은 Enclosure 를 나눠도 결과가 같고 View Factor 계산이 가벼워진다. 공간이
    # 하나뿐이면 위 이름 그대로. {n} = 01, 02 ... (면 많은 순), 작은 공간을 모은 것은 Etc.
    "internal_split": True,
    "internal_space_top": "[RAD]_Internal_{n}_Top",
    "internal_space_bottom": "[RAD]_Internal_{n}_Bottom",
    "internal_space_radiation": "[RAD]_Internal_{n}",
    # 이보다 면이 적은 공간 · internal_max_spaces 번째 뒤의 공간은 Etc 하나로 모은다.
    "internal_min_faces": 20,
    "internal_max_spaces": 30,
    # 공간을 이을 광선: 공간을 못 정한 면 (좁은 틈) 은 link_rays 개, 정한 면은 link_rays_known
    # 개. link_seconds 초를 넘으면 멈춘다 (남은 면은 공간 · 이웃으로만).
    "link_rays": 8,
    "link_rays_known": 2,
    "link_seconds": 180.0,
    # (3.2) 이보다 작은 구멍 (mm, 두 방향 다 - 볼트 구멍 · Venting 구멍) 은 없는 것으로 본다:
    # 그 구멍으로만 우주가 보이는 광선은 세지 않고 (닫힌 공간은 내부), 그 구멍 너머의 면과는
    # 공간을 잇지 않는다. 긴 틈 (루버 · 뚜껑 틈) 은 한 방향으로 길어 구멍이 아니다. 0 이면 끔.
    "small_hole_size": 15.0,
    # (3.3) 막을 곳 [[x, y, z, 반지름], ...] (mm, .sim 좌표). FEM 에 없어 뚫린 곳 (커넥터 자리 ·
    # 렌즈 등) 에 보이지 않는 구를 두어 공간 나누기 · 우주로 가는 광선 · 공간 잇기에서 막는다.
    # 창의 '좁은 목' 줄에 넣을 값이 나온다.
    "close_openings": [],
    # (3.4) 바깥과 이어진 공간도 **좁은 목** 너머는 따로 본다: 면에서 바깥까지 가장 넓은 길을
    # 따라가며 단면이 반 이하로 좁아지는 곳 (렌즈 경통 · 하우징 구멍 · Baffle 날개 구멍) 이 목.
    # 목 넓이가 목 너머 면 넓이의 pocket_exchange (0.05 = 5%) 보다 작고 목 폭이
    # pocket_neck_size (mm) 이하면 목 너머를 닫힌 공간처럼 공간 전체가 우주로 가는 비율로
    # 외부 / 내부. 넓은 입구로 열린 곳 (Baffle 단 · 'ㄷ' 안) 은 목이 커서 바깥 그대로. 0 이면 끔.
    "pocket_exchange": 0.05,
    "pocket_neck_size": 100.0,
    # 닫힌 공간: 공간 전체가 우주로 가는 비율 (그 공간 면들의 View Factor to space, 면적 평균)
    # 이 이 값 이상이면 공간 전체 외부, 아니면 전체 내부 (0.01 = 1%). 공간을 못 정한 면은
    # 면마다 이 값으로. 0 이면 공간을 보지 않고 우주가 보이는 방향이 하나라도 있으면 외부
    # (2.2 의 기준).
    "external_view": 0.01,
    # 면 앞 공간이 이 크기(mm) 이상 열린 곳으로 바깥과 이어져 있으면 외부 (Baffle · 'ㄷ' 안 -
    # 같은 공간의 면은 같은 Enclosure). 이보다 작은 구멍 · 틈으로만 이어진 공간 (위성 내부) 은
    # 닫힌 공간. 좁은 틈 (contact_gap 이상) 은 틈을 따라가 틈이 열린 공간으로. 0 이면 면마다
    # 비율로만.
    "open_space_size": 30.0,
    # 우주로 가는 비율을 잴 코사인 가중 광선 수 (면마다 처음 8 개, 작은 닫힌 공간 · 공간을 못
    # 정한 면의 우주가 보이는 곳 가까이는 이만큼까지)
    "view_rays": 32,
    # 점검 그룹 (Radiation 에는 쓰지 않음): 앞이 좁은 면 · 공간을 못 정한 면 (Narrow) · 새는
    # 닫힌 공간이라 통째로 외부로 둔 면 (LeakySpace) · 내부로 뒀지만 우주가 조금 보이는 면
    # (SmallView) · 맞닿음 (FEM · 설계 접촉) 으로 뺀 면이 있는 요소 (Contact) · 양면 다 빠져
    # 어느 그룹에도 없는 요소 (Excluded). NX 에서 띄워 보고 기준을 맞춘다.
    "check_groups": True,
    "check_narrow": "[RAD]_Check_Narrow",
    "check_leaky_space": "[RAD]_Check_LeakySpace",
    "check_small_view": "[RAD]_Check_SmallView",
    "check_contact": "[RAD]_Check_Contact",
    "check_excluded": "[RAD]_Check_Excluded",
    "check_opening": "[RAD]_Check_Opening",
    # (external_view 0 일 때) 면에서 잰 이 고도(도)까지 비스듬히 본다
    "view_min_elevation": 0.5,
    # 이보다 좁은 틈(mm)으로만 빠져나가는 광선은 우주가 보이는 방향으로 치지 않는다 (FEM 판
    # 모서리 사이 틈 등 - contact_gap 과 같게). 0 이면 틈 넓이를 보지 않는다.
    "view_min_opening": 1.0,
    # 같은 창 나눠 쓰기: 우주가 보이는 면이 찾은 광선을 이 거리(mm) 안의 면에서 쏴 본다
    # (면마다 광선 view_share_tries 개까지 - 시차를 보정한 방향도 함께)
    "view_share_radius": 100.0,
    "view_share_tries": 16,
    # 우주가 보이는 면 옆 (이 거리 mm 안, 같은 쪽을 보는 면) 은 촘촘히 찾는다
    "view_grow_radius": 25.0,
    # 촘촘히 찾을 때 옆 면이 찾은 방향에서 이 각(도) 안만 본다 (180 = 모든 방향, 느림)
    "view_dense_cone": 45.0,
    # 촘촘히 찾기에 쓸 최대 시간 (초). 넘으면 멈추고 나머지는 처음 광선으로 (0 = 끝까지)
    "view_dense_seconds": 300.0,
    # 촘촘히 찾을 때 낮은 고도 고리의 방위 수 (36 = 10 도 간격, 72 = 5 도 간격 - 두 배 느림)
    "view_dense_azimuths": 36,
    # 처음 광선 (면마다 16 개) 에 쓸 최대 시간 (초). 넘으면 남은 면은 광선 5 개로 (0 = 끝까지)
    "view_coarse_seconds": 900.0,
    # 판정 이유를 보일 요소: 라벨 (모든 FEM) 또는 "FEM이름:라벨"
    "explain_elements": [],
    # (3.32) 요소 번호로 정한 공간 잇기: [["외부", 요소], [요소, 요소]]
    "space_join": [],
    # 법선 광선이 이 거리(mm) 안에서 다른 면에 닿으면 맞닿은 면 (복사 안 함).
    "contact_gap": 1.0,
    # (0.9.4) 맞닿은 면에 둘러싸인 작은 섬 (mm2 이하 - 상대 판의 볼트 구멍 · 메시 틈 위라 광선이
    # 상대를 못 만난 요소 몇 개) 도 맞닿음으로 뺀다. 0 이면 끔
    "contact_island_area": 400.0,
    # (0.9.5) 두 메시 사이에서만 쓰는 맞닿음 거리: [["메시 A", "메시 B", 거리 mm], ...]. A 요소의 법선
    # 앞 (FEM) 거리 안에 B 요소가 처음 닿으면 맞닿음 (반대도) - 3D 모델로 다시 보지 않는다. 중립면
    # 으로 그린 판 (판 두께의 반만큼 떨어짐) · 3D 부품과 자리가 어긋난 메시와 맞닿는 면에. 이름은
    # spaces 와 같게 (FEM 이름 · 메시 이름 · "FEM/메시", * ? 와일드카드)
    "contact_pairs": [],
    # (0.9.8) 볼트 · 와셔 · 너트 (스캔이 bolt · hardware 로 가른 3D 부품) 밑 면을 맞닿음으로 뺄지.
    # 기본은 빼지 않는다 - 구조물끼리 맞닿은 면만 뺀다. 볼트 머리 · 와셔가 덮은 면은 그 부품을 지난
    # 공기의 공간 (External / Internal) 그룹에 남는다
    "fastener_contact": False,
    # (3.10) 창에 '맞닿음에 가깝지만 그룹에 넣은 면' 으로 보일 거리 (mm) - 법선 contact_gap 과 이
    # 사이에 다른 부품이 있는 면 (체결면인데 FEM 에서 떨어진 곳). 0 이면 안 보임.
    "contact_near_report": 10.0,
    # 구조 설계에서 맞닿은 부품 면(nx_bolt_scan_contacts.csv)을 향한 요소 면을 뺀다.
    "design_contacts": True,
    # 먼저 nx_boltscan.py 를 돌려 접촉면을 새로 찾는다. false 면 있는 파일을 쓴다.
    "run_scan": True,
    # 스캔 보고서를 창에 띄우지 않고 요점만 (전체는 nx_bolt_scan_report.txt).
    "quiet_scan": True,
    # nx_boltscan.py 경로 (비우면 이 저널과 같은 폴더)
    "scan_path": "",
    # 접촉면 파일 경로 (비우면 조인트 목록과 같은 곳들에서 가장 최근 것)
    "contacts_path": "",
    # (3.12) 스캔이 '설계 접촉면 근처' 로 적은 면 (설계에서 조금 떨어져 마주 본 평면 - 패드 ·
    # 와셔 · 공차) 은 틈이 이 값 (mm) 안이면 맞닿음처럼 뺀다. 0 이면 안 씀.
    "design_near_gap": 1.0,
    # (3.11) 설계에서 맞닿은 면은 실제로 View 가 없다 - FEM 에서 상대 부품이 접촉면 너머 그 부품
    # 두께보다 이만큼 (mm) 더 멀어도 뺀다 (FEM 에서 떨어진 체결면). 앞이 빈 요소 (설계 윤곽이 FEM
    # 보다 넓은 곳) 는 빼지 않는다. 0 이면 2.6 ~ 3.10 처럼 상대 두께 안만.
    "design_fem_gap": 10.0,
    # 요소가 접촉면과 이루는 각이 이 값(도) 안이어야 나란한 것으로 본다.
    "design_contact_angle": 30.0,
    # 요소 중심이 접촉면 쪽 부품의 두께 + 이 값(mm) 안이어야 한다 (그 부품의 중립면).
    "design_contact_margin": 0.5,
    # 부품 두께를 모를 때 접촉면에서 이 거리(mm) 안의 요소만.
    "design_contact_reach": 5.0,
    # 요소가 접촉면 위에 있다고 볼 거리 (mm) - 솔리드의 Surface Coating 쉘
    "contact_plane_tolerance": 0.1,
    # 접촉 영역 경계를 이만큼(mm) 넓혀 본다.
    "design_contact_slack": 0.3,
    # 3D 메시의 겉면도 광선을 막는다 (Surface Coating 이 없는 솔리드).
    "solid_faces_block": True,
    # 3D 요소 안에 든 면(코팅의 솔리드 쪽 · 솔리드와 맞닿은 면)은 뺀다.
    "skip_inside_material": True,
    # 이 FEM 들만 (비우면 전부). 이름은 FEM 파일 이름에서 _fem1 등을 뗀 것.
    "include_fems": [],
    # 이 FEM 들은 뺀다.
    "exclude_fems": [],
    # 광선 추적 격자 한 축의 칸 수 (0 이면 삼각형 수로 정함)
    "grid_cells": 0,
    # 요소 라벨을 훑을 최대 개수와 연속 실패 허용치 (nx_create_couplings 와 같음)
    "element_label_limit": 200000,
    "element_label_misses": 500,
    # 그룹으로 Enclosure Radiation 시뮬레이션 객체 두 개를 만든다 (외부 · 내부).
    "create_radiation": True,
    # (3.17) Enclosure Radiation 을 넣을 Simulation Navigator 폴더 (없으면 Simulation Object
    # Container 에 만듦). 비우면 기본 위치.
    "destination_folder": "Radiation",
    "external_radiation_name": "[RAD]_External",
    "internal_radiation_name": "[RAD]_Internal",
    # Simulation Object Type > Radiation > Enclosure Radiation 의 descriptor 이름과 라벨
    "radiation_descriptor": "Enclosure Radiation",
    "radiation_label": 1,
    # Top Side Region · Bottom Side Region 의 선택 번호 (Thermal Coupling 의 Primary 0 /
    # Secondary 1 처럼 대화상자 순서)와 선택 필터
    "top_side_set": 0,
    "bottom_side_set": 1,
    "radiation_filter_type": "ShellElement",
    # 위 필터를 NX 가 받지 않으면 차례로 (녹화 저널에서 확인된 Element)
    "radiation_filter_fallback": ["Element"],
    # Parameters: [속성 이름, 값] 또는 녹화 저널 그대로 [메서드, 속성 이름, 값].
    # 값이 true/false 면 켬/끔, 정수면 선택지 번호, 실수면 값, 글자면 선택지 이름
    # (OPTION_NUMBERS 에 번호가 있는 것). Error Criterion 0.02 는 녹화에 줄이 없어
    # (대화상자 기본값) 넣지 않는다.
    "external_radiation_settings": [
        ["Include Radiative Environment", True],
        ["Calculation Method", "Deterministic"],
        ["Element Subdivision", "Based on Error Criterion"],
    ],
    "internal_radiation_settings": [
        ["Include Radiative Environment", False],
        ["Calculation Method", "Deterministic"],
        ["Element Subdivision", "Based on Error Criterion"],
    ],
}


class Progress(object):
    """
    오래 걸리는 단계의 진행 상황. NX 는 저널이 도는 동안 화면이 멈춘 것처럼 보이므로 창과
    함께 파일 (nx_radiation_progress.txt) 에도 쓴다 - 메모장으로 열어 보면 어디까지 왔는지
    보인다.
    """

    def __init__(self, log, path, every=20.0):
        self.log, self.path, self.every = log, path, every
        self.last = 0.0
        self.started = time.time()
        if path:
            try:
                with io.open(path, "w", encoding="utf-8") as fh:
                    fh.write(u"nx_radiation_groups.py %s - %s\n"
                             % (VERSION, time.strftime("%Y-%m-%d %H:%M:%S")))
            except Exception:
                self.path = ""

    def note(self, text, force=False):
        now = time.time()
        if not force and now - self.last < self.every:
            return
        self.last = now
        line = u"  ... %s (%.0f 초)" % (text, now - self.started)
        self.log.w(line)
        if self.path:
            try:
                with io.open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line + u"\n")
            except Exception:
                pass


def load_helpers():
    """같은 폴더의 nx_create_couplings.py (요소 읽기 · 그룹 만들기 함수)."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, HELPERS_FILENAME)
    if not os.path.isfile(path):
        raise RuntimeError("%s 가 이 저널과 같은 폴더에 있어야 합니다: %s"
                           % (HELPERS_FILENAME, here))
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("nx_couplings_helpers", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except ImportError:
        import imp
        module = imp.load_source("nx_couplings_helpers", path)
    return module


# --------------------------------------------------------------------------
# 벡터
# --------------------------------------------------------------------------
def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def unit(a):
    length = math.sqrt(dot(a, a))
    return tuple(value / length for value in a) if length > 1e-12 else None


# --------------------------------------------------------------------------
# 격자 (광선 추적 · 점 찾기 가속)
# --------------------------------------------------------------------------
class Grid(object):
    """물체(삼각형 · 사면체)의 경계상자를 칸에 넣어 두는 균일 격자."""

    @classmethod
    def for_triangles(cls, triangles, cells=0):
        """
        삼각형용 격자. cells 가 0 이면 삼각형 수로 칸 수를 정한다. 큰 삼각형 (경계상자가
        칸 27 개를 넘는 것 - 구멍 둘레의 긴 삼각형 등) 은 경계상자의 칸 전부가 아니라 실제로
        지나는 칸에만 넣는다 (광선마다 시험할 삼각형이 줄어든다).
        """
        if not cells:
            cells = int(min(160, max(48, 2.2 * len(triangles) ** (1.0 / 3.0))))
        grid = cls([triangle_box(tri) for tri in triangles], cells, skip_large=27)
        for index in grid.large:
            for key in grid.triangle_cells(triangles[index]):
                grid.cells.setdefault(key, []).append(index)
        grid._flat = None
        return grid

    def triangle_cells(self, tri):
        """
        (3.32) 삼각형이 지나는 칸들 - 법선이 가장 큰 축 (d) 으로 투영해 나머지 두 축의 칸 기둥마다
        투영한 삼각형과 겹치는지 (변마다 반평면 - 2D 분리축) 보고, 겹치면 그 기둥에서 삼각형 평면이
        지나는 d 칸들. 3.31 까지는 칸 크기 반 간격으로 점을 찍어 (큰 판 삼각형 하나에 수만 점) 격자
        만들기가 느렸다. 빠뜨리지 않게 칸을 조금 (칸의 1e-6) 넓혀 본다.
        """
        a, e1, e2, _ = tri
        normal = cross(e1, e2)
        sizes = [abs(value) for value in normal]
        if max(sizes) < 1e-18:
            return self.sampled_cells(tri)
        d = sizes.index(max(sizes))
        u, v = [k for k in range(3) if k != d]
        points = (a, tuple(a[k] + e1[k] for k in range(3)),
                  tuple(a[k] + e2[k] for k in range(3)))
        low, size, count = self.low, self.size, self.count
        pad = [1e-6 * size[k] for k in range(3)]
        edges = []
        for first, second, third in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
            p, q, r = points[first], points[second], points[third]
            cu, cv = -(q[v] - p[v]), q[u] - p[u]
            c = cu * p[u] + cv * p[v]
            if cu * r[u] + cv * r[v] < c:
                cu, cv, c = -cu, -cv, -c
            edges.append((cu, cv, c))
        plane = dot(normal, a)
        nu, nv, nd = normal[u], normal[v], normal[d]
        d_low = min(point[d] for point in points) - pad[d]
        d_high = max(point[d] for point in points) + pad[d]
        first_u = self.cell_of(min(point[u] for point in points) - pad[u], u)
        last_u = self.cell_of(max(point[u] for point in points) + pad[u], u)
        first_v = self.cell_of(min(point[v] for point in points) - pad[v], v)
        last_v = self.cell_of(max(point[v] for point in points) + pad[v], v)
        found = set()
        index = [0, 0, 0]
        for i in range(first_u, last_u + 1):
            u0 = low[u] + i * size[u] - pad[u]
            u1 = u0 + size[u] + 2.0 * pad[u]
            for j in range(first_v, last_v + 1):
                v0 = low[v] + j * size[v] - pad[v]
                v1 = v0 + size[v] + 2.0 * pad[v]
                inside = True
                for cu, cv, c in edges:
                    if (cu * u1 if cu > 0 else cu * u0) + (cv * v1 if cv > 0 else cv * v0) < c:
                        inside = False
                        break
                if not inside:
                    continue
                heights = [(plane - nu * x - nv * y) / nd for x in (u0, u1) for y in (v0, v1)]
                bottom = max(d_low, min(heights))
                top = min(d_high, max(heights))
                if bottom > top:
                    continue
                index[u], index[v] = i, j
                for m in range(self.cell_of(bottom, d), self.cell_of(top, d) + 1):
                    index[d] = m
                    found.add((index[0], index[1], index[2]))
        return found

    def sampled_cells(self, tri):
        """
        삼각형이 지나는 칸들 (빠뜨리지 않게 넉넉히). 칸 크기의 1/2 간격으로 점을 찍고, 점이
        칸 경계에서 그 간격 안이면 건너편 칸도 넣는다. (3.32) 넓이가 거의 없는 삼각형만.
        """
        a, e1, e2, _ = tri
        b = tuple(a[k] + e1[k] for k in range(3))
        c = tuple(a[k] + e2[k] for k in range(3))
        # 칸이 하나뿐인 축 (평평한 모델 - 그 축의 칸 크기가 거의 0) 은 보지 않는다
        step = min([self.size[k] for k in range(3) if self.count[k] > 1]
                   or self.size) / 2.0
        # 가장 짧은 변의 맞은편 꼭짓점에서 부채꼴로: 그 변에 나란한 선분들
        points = [a, b, c]
        lengths = [math.sqrt(dot(sub(points[(i + 1) % 3], points[(i + 2) % 3]),
                                 sub(points[(i + 1) % 3], points[(i + 2) % 3])))
                   for i in range(3)]
        apex = lengths.index(min(lengths))
        top, left, right = points[apex], points[(apex + 1) % 3], points[(apex + 2) % 3]
        along = max(math.sqrt(dot(sub(left, top), sub(left, top))),
                    math.sqrt(dot(sub(right, top), sub(right, top))))
        count = max(1, int(math.ceil(along / step)))
        found = set()
        margins = [step / self.size[k] + 1e-9 for k in range(3)]
        for i in range(count + 1):
            s = i / float(count)
            p = tuple(top[k] + s * (left[k] - top[k]) for k in range(3))
            q = tuple(top[k] + s * (right[k] - top[k]) for k in range(3))
            width = math.sqrt(dot(sub(q, p), sub(q, p)))
            pieces = max(1, int(math.ceil(width / step)))
            for j in range(pieces + 1):
                r = j / float(pieces)
                point = tuple(p[k] + r * (q[k] - p[k]) for k in range(3))
                choices = []
                for k in range(3):
                    position = (point[k] - self.low[k]) / self.size[k]
                    cell = min(max(int(position), 0), self.count[k] - 1)
                    fraction = position - cell
                    near = [cell]
                    if fraction < margins[k] and cell > 0:
                        near.append(cell - 1)
                    if fraction > 1.0 - margins[k] and cell < self.count[k] - 1:
                        near.append(cell + 1)
                    choices.append(near)
                for x in choices[0]:
                    for y in choices[1]:
                        for z in choices[2]:
                            found.add((x, y, z))
        return found

    def __init__(self, boxes, cells, skip_large=0):
        lows = [min(box[0][k] for box in boxes) for k in range(3)]
        highs = [max(box[1][k] for box in boxes) for k in range(3)]
        pad = max(1e-3, 1e-6 * max(highs[k] - lows[k] for k in range(3)))
        self.low = [lows[k] - pad for k in range(3)]
        self.high = [highs[k] + pad for k in range(3)]
        span = max(self.high[k] - self.low[k] for k in range(3))
        size = span / float(max(1, cells))
        self.count = [max(1, int(math.ceil((self.high[k] - self.low[k]) / size)))
                      for k in range(3)]
        self.size = [(self.high[k] - self.low[k]) / self.count[k] for k in range(3)]
        self.cells = {}
        self._flat = None
        self.large = []
        for index, (low, high) in enumerate(boxes):
            first = [self.cell_of(low[k], k) for k in range(3)]
            last = [self.cell_of(high[k], k) for k in range(3)]
            if skip_large and (last[0] - first[0] + 1) * (last[1] - first[1] + 1) * \
                    (last[2] - first[2] + 1) > skip_large:
                self.large.append(index)        # 따로 (for_triangles)
                continue
            for i in range(first[0], last[0] + 1):
                for j in range(first[1], last[1] + 1):
                    for m in range(first[2], last[2] + 1):
                        self.cells.setdefault((i, j, m), []).append(index)

    def cell_of(self, value, axis):
        position = int((value - self.low[axis]) / self.size[axis])
        return min(max(position, 0), self.count[axis] - 1)

    def at(self, point):
        if any(point[k] < self.low[k] or point[k] > self.high[k] for k in range(3)):
            return ()
        return self.cells.get(tuple(self.cell_of(point[k], k) for k in range(3)), ())

    def flat(self):
        """(3.22) 칸 번호 (x + nx * (y + ny * z)) -> 물체 목록 - walk 가 칸마다 튜플을 만들지 않게."""
        if self._flat is None:
            nx, ny = self.count[0], self.count[1]
            self._flat = dict((i + nx * (j + ny * m), found)
                              for (i, j, m), found in self.cells.items())
        return self._flat

    def walk(self, origin, direction):
        """
        광선이 지나는 칸의 물체 목록을 가까운 칸부터 (Amanatides-Woo). (3.22) 같은 계산을 지역
        변수 · 정수 칸 번호로 - 광선마다 부르는 곳이라.
        """
        low, high, size = self.low, self.high, self.size
        t_enter, t_exit = 0.0, float("inf")
        for k in range(3):
            if abs(direction[k]) < 1e-15:
                if origin[k] < low[k] or origin[k] > high[k]:
                    return
                continue
            a = (low[k] - origin[k]) / direction[k]
            b = (high[k] - origin[k]) / direction[k]
            if a > b:
                a, b = b, a
            t_enter, t_exit = max(t_enter, a), min(t_exit, b)
        if t_enter > t_exit:
            return
        start = tuple(origin[k] + direction[k] * t_enter for k in range(3))
        cell = [self.cell_of(start[k], k) for k in range(3)]
        step, t_max, t_delta = [0, 0, 0], [float("inf")] * 3, [float("inf")] * 3
        for k in range(3):
            if direction[k] > 1e-15:
                step[k] = 1
                boundary = low[k] + (cell[k] + 1) * size[k]
                t_max[k] = (boundary - origin[k]) / direction[k]
                t_delta[k] = size[k] / direction[k]
            elif direction[k] < -1e-15:
                step[k] = -1
                boundary = low[k] + cell[k] * size[k]
                t_max[k] = (boundary - origin[k]) / direction[k]
                t_delta[k] = -size[k] / direction[k]
        nx, ny, nz = self.count
        cells = self.flat()
        cx, cy, cz = cell
        sx, sy, sz = step
        mx, my, mz = t_max
        ex, ey, ez = t_delta
        jump_y, jump_z = sy * nx, sz * nx * ny
        key = cx + nx * (cy + ny * cz)
        get = cells.get
        while True:
            found = get(key)
            if mx <= my and mx <= mz:
                if found:
                    yield found, mx
                if mx > t_exit:
                    return
                cx += sx
                if cx < 0 or cx >= nx:
                    return
                key += sx
                mx += ex
            elif my <= mz:
                if found:
                    yield found, my
                if my > t_exit:
                    return
                cy += sy
                if cy < 0 or cy >= ny:
                    return
                key += jump_y
                my += ey
            else:
                if found:
                    yield found, mz
                if mz > t_exit:
                    return
                cz += sz
                if cz < 0 or cz >= nz:
                    return
                key += jump_z
                mz += ez


#: 빈 칸이 이어진 구간 (줄마다)
FREE_RUN = re.compile(b"\x00+")


class Voxels(object):
    """
    공간을 칸 (size mm) 으로 나눠 요소가 지나는 칸을 막고, 빈 칸이 이어진 덩어리마다 번호를
    붙인다: 1 = 모델 밖과 이어진 **바깥**, 2 부터 = **닫힌 공간** (칸 크기보다 좁은 구멍 · 틈으로만
    바깥과 이어진 곳 - 위성 내부, 부품 상자 안 등, 큰 것부터). Baffle 입구처럼 큰 열린 곳으로
    이어진 공간은 바깥이다. 칸 수가 limit 를 넘으면 칸을 키운다.

    줄 (y, z) 마다 빈 칸 구간을 찾아 (정규식 - 빠름) 옆 줄의 겹치는 구간과 이어 붙인다
    (union-find). 칸 하나하나 번지는 것보다 훨씬 빨라 칸을 많이 둘 수 있다.
    """

    def __init__(self, triangles, size, limit=20000000, pad=2, fill=None):
        lows = [min(min(tri[0][k], tri[0][k] + tri[1][k], tri[0][k] + tri[2][k])
                    for tri in triangles) for k in range(3)]
        highs = [max(max(tri[0][k], tri[0][k] + tri[1][k], tri[0][k] + tri[2][k])
                     for tri in triangles) for k in range(3)]
        spans = [highs[k] - lows[k] for k in range(3)]
        self.wanted = size
        # 둘레에 pad 칸씩 빈 칸 (바깥)
        size = max(size, ((spans[0] + 2.0 * pad * size) * (spans[1] + 2.0 * pad * size)
                          * (spans[2] + 2.0 * pad * size) / float(limit)) ** (1.0 / 3.0))
        self.size = size
        self.pad = pad
        self.low = [lows[k] - pad * size for k in range(3)]
        self.n = [int(math.ceil((spans[k] + 2.0 * pad * size) / size)) + 1
                  for k in range(3)]
        nx, ny, nz = self.n
        self.total = nx * ny * nz
        blocked = self.blocked = bytearray(self.total)
        step = size / 3.0
        nxy = nx * ny
        lx, ly, lz = self.low
        # (3.22) 삼각형 위에 size/3 간격으로 찍은 점마다 그 점이 든 칸과, 칸 경계에서 1/4 칸
        # 안이면 건너편 칸 (예전과 같은 점 · 같은 계산). 같은 칸 조합은 한 번만 막는다 (큰 판
        # 삼각형에는 점이 수백 개) - 함수 부름 없이 풀어 써서 빠르게
        for (ax, ay, az), (ux, uy, uz), (vx, vy, vz), _ in triangles:
            wx, wy, wz = vx - ux, vy - uy, vz - uz
            longest = max(math.sqrt(ux * ux + uy * uy + uz * uz),
                          math.sqrt(vx * vx + vy * vy + vz * vz),
                          math.sqrt(wx * wx + wy * wy + wz * wz))
            count = max(1, int(math.ceil(longest / step)))
            parts = float(count)
            seen = set()
            add = seen.add
            for i in range(count + 1):
                u = i / parts
                bx, by, bz = ax + u * ux, ay + u * uy, az + u * uz
                for j in range(count + 1 - i):
                    v = j / parts
                    p = (bx + v * vx - lx) / size
                    q = (by + v * vy - ly) / size
                    r = (bz + v * vz - lz) / size
                    a, b, c = int(p), int(q), int(r)
                    p -= a
                    q -= b
                    r -= c
                    add((a, -1 if p < 0.25 else (1 if p > 0.75 else 0),
                         b, -1 if q < 0.25 else (1 if q > 0.75 else 0),
                         c, -1 if r < 0.25 else (1 if r > 0.75 else 0)))
            for a, da, b, db, c, dc in seen:
                for y in ((b, b + db) if db else (b,)):
                    for z in ((c, c + dc) if dc else (c,)):
                        row = nx * y + nxy * z
                        blocked[a + row] = 1
                        if da:
                            blocked[a + da + row] = 1
        # (3.20) 설계 바디 속 같은 막힌 부피 (겉면만 그은 칸 안쪽) 를 더 막는다
        self.filled = 0
        if fill is not None:
            fill(self)
        # 줄마다 빈 칸 구간 [시작, 끝)
        rows = ny * nz
        starts, ends, first = [], [], [0] * (rows + 1)
        finditer = FREE_RUN.finditer
        for row in range(rows):
            first[row] = len(starts)
            base = row * nx
            for match in finditer(blocked, base, base + nx):
                starts.append(match.start() - base)
                ends.append(match.end() - base)
        first[rows] = len(starts)
        # 옆 줄 (y+1, z+1) 의 겹치는 구간끼리 잇는다 - 뿌리는 번호가 작은 쪽 (구간 0 = 모서리)
        parent = list(range(len(starts)))

        def root(item):
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        for row in range(rows):
            y, z = row % ny, row // ny
            for other in ((row + 1) if y + 1 < ny else -1,
                          (row + ny) if z + 1 < nz else -1):
                if other < 0:
                    continue
                i, i_end = first[row], first[row + 1]
                k, k_end = first[other], first[other + 1]
                while i < i_end and k < k_end:
                    if starts[i] < ends[k] and starts[k] < ends[i]:
                        a, b = root(i), root(k)
                        if a != b:
                            parent[max(a, b)] = min(a, b)
                    if ends[i] < ends[k]:
                        i += 1
                    else:
                        k += 1
        roots = [root(item) for item in range(len(starts))]
        volume = {}
        for item, top in enumerate(roots):
            volume[top] = volume.get(top, 0) + ends[item] - starts[item]
        # 공간 번호: 1 = 바깥 (구간 0 - 모서리 칸, 언제나 모델 밖), 2 부터 닫힌 공간 (큰 것부터)
        number = {roots[0]: 1} if roots else {}
        for top in sorted((top for top in volume if top != roots[0]),
                          key=lambda top: (-volume[top], top)):
            number[top] = len(number) + 1
        self.starts, self.ends, self.first = starts, ends, first
        self.run_space = [number[top] for top in roots]
        self.volumes = dict((number[top], volume[top]) for top in volume)

    def space(self, x, y, z):
        """칸 (x, y, z) 의 공간 번호 (0 = 막힌 칸, 1 = 바깥, 2~ = 닫힌 공간)."""
        nx, ny, nz = self.n
        if x < 0 or y < 0 or z < 0 or x >= nx or y >= ny or z >= nz:
            return 1
        row = y + ny * z
        if self.blocked[x + nx * row]:
            return 0
        return self.run_space[bisect.bisect_right(self.starts, x, self.first[row],
                                                  self.first[row + 1]) - 1]

    def cell_of(self, point):
        """점이 든 칸 (x, y, z)."""
        return tuple(int(math.floor((point[k] - self.low[k]) / self.size))
                     for k in range(3))

    def center(self, cell):
        return tuple(self.low[k] + (cell[k] + 0.5) * self.size for k in range(3))

    def index_of(self, cell):
        """칸 (x, y, z) 의 번호. 격자 밖이면 None."""
        nx, ny, nz = self.n
        x, y, z = cell
        if 0 <= x < nx and 0 <= y < ny and 0 <= z < nz:
            return x + nx * y + nx * ny * z
        return None

    def cell_at(self, index):
        nx, ny, _ = self.n
        return (index % nx, (index // nx) % ny, index // (nx * ny))

    def clearance(self, cap=8):
        """
        빈 칸마다 가장 가까운 막힌 칸까지 칸 수 (여섯 방향 걸음, cap 까지) - 막힌 칸은 0.
        넓은 곳일수록 크다 (가장 넓은 길을 찾는 데 쓴다).
        """
        if getattr(self, "_clear", None) is not None:
            return self._clear
        nx, ny, nz = self.n
        nxy = nx * ny
        table = bytearray(range(256))
        table[0], table[1] = cap, 0
        clear = bytearray(self.blocked.translate(bytes(table)))
        queue = collections.deque(match.start() for match in
                                  re.finditer(b"\x01", bytes(self.blocked)))
        steps = ((1, 1), (2, -1), (3, nx), (4, -nx), (5, nxy), (6, -nxy))
        while queue:
            index = queue.popleft()
            value = clear[index] + 1
            if value >= cap:
                continue
            x = index % nx
            y = (index // nx) % ny
            z = index // nxy
            for code, delta in steps:
                if code == 1 and x == nx - 1 or code == 2 and x == 0 or \
                        code == 3 and y == ny - 1 or code == 4 and y == 0 or \
                        code == 5 and z == nz - 1 or code == 6 and z == 0:
                    continue
                other = index + delta
                if clear[other] > value:
                    clear[other] = value
                    queue.append(other)
        self._clear = clear
        return clear

    def routes(self):
        """
        (3.4) 바깥 (격자 가장자리) 에서 빈 칸을 따라 **가장 넓은 길**로 번진 길: (칸마다 바깥 쪽
        이웃의 방향 1~6 - 0 은 가장자리 또는 못 감, 닿은 칸 표시). 길의 가장 좁은 곳 (막힌
        칸까지 칸 수) 이 가장 큰 길을 고르고, 같으면 짧은 길 - 넓은 곳으로 이어지면 좁은 틈 ·
        구멍으로 돌지 않는다. 바깥과 이어진 공간 (1) 의 칸만 닿는다.
        """
        if getattr(self, "_routes", None) is not None:
            return self._routes
        clear = self.clearance()
        cap = max(clear) if self.total else 1
        nx, ny, nz = self.n
        nxy = nx * ny
        blocked = self.blocked
        parent = bytearray(self.total)
        seen = bytearray(self.total)
        buckets = [collections.deque() for _ in range(cap + 1)]
        for z in range(nz):
            for y in range(ny):
                for x in (range(nx) if z in (0, nz - 1) or y in (0, ny - 1)
                          else (0, nx - 1)):
                    index = x + nx * y + nxy * z
                    if not blocked[index] and not seen[index]:
                        seen[index] = 1
                        buckets[cap].append(index)
        steps = ((1, 1), (2, -1), (3, nx), (4, -nx), (5, nxy), (6, -nxy))
        for level in range(cap, 0, -1):
            bucket = buckets[level]
            while bucket:
                index = bucket.popleft()
                x = index % nx
                y = (index // nx) % ny
                z = index // nxy
                for code, delta in steps:
                    if code == 1 and x == nx - 1 or code == 2 and x == 0 or \
                            code == 3 and y == ny - 1 or code == 4 and y == 0 or \
                            code == 5 and z == nz - 1 or code == 6 and z == 0:
                        continue
                    other = index + delta
                    if blocked[other] or seen[other]:
                        continue
                    seen[other] = 1
                    parent[other] = code + 1 if code % 2 else code - 1   # 되돌아가는 방향
                    buckets[min(level, clear[other])].append(other)
        self._routes = (parent, seen)
        return self._routes

    def section(self, index, axis, reach):
        """
        칸을 지나 axis 에 수직인 판에서 칸과 이어진 빈 칸 (가로 · 세로 reach 칸 안, 네 방향으로
        번짐) - 판 위 좌표 (u, v) 의 모음. 격자 밖은 빈 칸 (바깥). 길의 단면 넓이.
        """
        nx, ny, _ = self.n
        cell = self.cell_at(index)
        u, v = [k for k in range(3) if k != axis]
        stride = (1, nx, nx * ny)
        su, sv = cell[u], cell[v]
        base = index - su * stride[u] - sv * stride[v]
        nu, nv = self.n[u], self.n[v]
        blocked = self.blocked
        found = set([(su, sv)])
        stack = [(su, sv)]
        while stack:
            a, b = stack.pop()
            for p, q in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                if (p, q) in found or abs(p - su) > reach or abs(q - sv) > reach:
                    continue
                if 0 <= p < nu and 0 <= q < nv and \
                        blocked[base + p * stride[u] + q * stride[v]]:
                    continue
                found.add((p, q))
                stack.append((p, q))
        return found

    def along(self, origin, direction, reach=None, steps=6):
        """
        광선을 따라 칸 반씩 나가며 처음 만나는 빈 칸: (공간 번호, 거리). 빈 칸이 없으면
        (0, ...). 광선이 처음 닿는 곳 (reach) 너머는 보지 않는다 (판 건너편 공간이 아니게).
        """
        size, low = self.size, self.low
        for step in range(1, steps + 1):
            distance = 0.5 * size * step
            if reach is not None and distance >= reach:
                return 0, distance
            where = self.space(int(math.floor((origin[0] + distance * direction[0]
                                               - low[0]) / size)),
                               int(math.floor((origin[1] + distance * direction[1]
                                               - low[1]) / size)),
                               int(math.floor((origin[2] + distance * direction[2]
                                               - low[2]) / size)))
            if where:
                return where, distance
        return 0, None

    def front(self, grid, triangles, origin, normal, turn, skip, reach=None):
        """
        면 앞의 공간: (공간 번호 - 0 은 모름, 어떻게 - "normal" / "gap" / "oblique").
        법선 방향으로 먼저. 앞이 좁아 (좁은 틈 · 벽 옆 · Baffle 날개 사이) 빈 칸이 없으면
          gap: 틈 가운데 (앞 면까지의 반) 에서 면과 나란히 8 방향 - 틈을 따라가 틈이 열린 곳
          oblique: 면에서 비스듬히 (처음 광선 16 개) - 앞 면이 칸 크기보다 멀 때만 (벽 옆)
        로 찾는다. 닿기 전에 만나는 빈 칸 중 닫힌 공간이 하나라도 있으면 (가장 가까운) 닫힌
        공간 (작은 틈 너머로 바깥이 보여도), 아니면 바깥. (공간, 어떻게, 그 빈 칸의 점).
        """
        where, distance = self.along(origin, normal, reach)
        if where:
            return where, "normal", tuple(origin[k] + distance * normal[k] for k in range(3))
        lift = 0.5 * min(reach, self.size) if reach is not None else 0.5 * self.size
        middle = tuple(origin[k] + lift * normal[k] for k in range(3))
        narrow = reach is not None and reach < self.size
        probes = [(middle, turned(GAP_DIRECTIONS, normal, turn), 24, "gap")]
        if not narrow:
            # 좁은 틈 안의 면은 틈을 따라서만 - 비스듬히 보면 마주 보는 판의 작은 구멍 너머
            # 바깥이 잡힐 수 있다
            probes.append((origin, turned(COARSE_DIRECTIONS[1:], normal, turn), 10,
                           "oblique"))
        best, outside = None, None
        for start, directions, steps, how in probes:
            for direction in directions:
                where, distance = self.along(start, direction, None, steps)
                if not where or (where == 1 and (outside or best)) or \
                        (where != 1 and best is not None and best[0] <= distance):
                    continue
                hit = first_hit(grid, triangles, start, direction, skip, limit=distance)
                if hit is not None and hit < distance:
                    continue            # 빈 칸 앞에 요소가 있다 - 다른 공간
                point = tuple(start[k] + distance * direction[k] for k in range(3))
                if where == 1:
                    outside = (how, point)
                else:
                    best = (distance, where, how, point)
        if best is not None:
            return best[1], best[2], best[3]
        if outside is not None:
            return 1, outside[0], outside[1]
        return 0, None, None


def triangle(a, b, c, owner):
    """광선 검사용 삼각형 (꼭짓점, 두 변, 주인 요소 번호)."""
    return (a, sub(b, a), sub(c, a), owner)


def first_hit(grid, triangles, origin, direction, skip, near=1e-6, limit=None,
              solid_near=0.0):
    """
    광선이 처음 닿는 거리. 안 닿으면 None. skip 은 제 요소. (Moller-Trumbore) limit 를 주면
    그 거리 너머의 칸은 보지 않는다 (그 안에서 닿은 것만). 3D 겉면은 solid_near 보다 멀어야
    친다 (제 솔리드 면이 바로 앞에 뜬 것 - 그만큼 가까운 솔리드는 '재료 안' 이 잡는다).
    """
    best = None
    tested = set()
    ox, oy, oz = origin
    dx, dy, dz = direction
    for found, cell_end in grid.walk(origin, direction):
        for index in found:
            if index in tested:
                continue
            tested.add(index)
            (vx, vy, vz), (ax, ay, az), (bx, by, bz), owner = triangles[index]
            if owner == skip:
                continue
            px, py, pz = dy * bz - dz * by, dz * bx - dx * bz, dx * by - dy * bx
            det = ax * px + ay * py + az * pz
            if -1e-14 < det < 1e-14:
                continue
            inverse = 1.0 / det
            sx, sy, sz = ox - vx, oy - vy, oz - vz
            u = (sx * px + sy * py + sz * pz) * inverse
            if u < -1e-9 or u > 1.0 + 1e-9:
                continue
            qx, qy, qz = sy * az - sz * ay, sz * ax - sx * az, sx * ay - sy * ax
            v = (dx * qx + dy * qy + dz * qz) * inverse
            if v < -1e-9 or u + v > 1.0 + 1e-9:
                continue
            t = (bx * qx + by * qy + bz * qz) * inverse
            if t > near and (best is None or t < best) and (owner != -1 or t > solid_near):
                best = t
        # 이 칸 안에서 닿은 것이 있으면 더 먼 칸은 볼 필요 없다
        if best is not None and best <= cell_end + 1e-9:
            return best
        if limit is not None and cell_end > limit:
            break
    return best


# --------------------------------------------------------------------------
# 3D 요소: 겉면과 점 포함
# --------------------------------------------------------------------------
#: 꼭짓점 수 -> (면들, 사면체로 쪼갠 것)
SOLID_SHAPES = {
    4: ([(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)], [(0, 1, 2, 3)]),
    5: ([(0, 1, 2, 3), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)],
        [(0, 1, 2, 4), (0, 2, 3, 4)]),
    6: ([(0, 1, 2), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)],
        [(0, 1, 2, 3), (1, 2, 3, 4), (2, 3, 4, 5)]),
    8: ([(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6),
         (3, 0, 4, 7)],
        [(0, 1, 3, 4), (1, 2, 3, 6), (1, 4, 5, 6), (3, 4, 6, 7), (1, 3, 4, 6)]),
}

#: 절점 수 -> 꼭짓점 수 (중간 절점이 있는 고차 요소)
CORNERS = {4: 4, 10: 4, 5: 5, 13: 5, 6: 6, 15: 6, 8: 8, 20: 8, 27: 8}


def point_key(point):
    return tuple(int(round(value * 1000.0)) for value in point)


def inside_tet(point, tet):
    """점이 사면체 안인가 (무게중심 좌표)."""
    a, b, c, d = tet
    base = sub(point, a)
    ab, ac, ad = sub(b, a), sub(c, a), sub(d, a)
    volume = dot(ab, cross(ac, ad))
    if abs(volume) < 1e-15:
        return False
    x = dot(base, cross(ac, ad)) / volume
    y = dot(ab, cross(base, ad)) / volume
    z = dot(ab, cross(ac, base)) / volume
    return x >= -1e-9 and y >= -1e-9 and z >= -1e-9 and x + y + z <= 1.0 + 1e-9


# --------------------------------------------------------------------------
# 요소 모으기
# --------------------------------------------------------------------------
def collect(helpers, occurrences, config, log, notes):
    """
    2D 요소 [{element, corners, centroid, normal, size, fem}] 와
    3D 요소의 꼭짓점 목록 [[점, ...]].
    """
    limit = int(config.get("element_label_limit", 200000))
    allowed_misses = int(config.get("element_label_misses", 500))
    include = set(helpers.fem_key(name) for name in config.get("include_fems") or [])
    exclude = set(helpers.fem_key(name) for name in config.get("exclude_fems") or [])
    shells, solids, seen, stats = [], [], set(), {}
    # 3D 요소마다 FEM (지정한 공간의 벽이 3D 뿐인 부품 - 3.5)
    solid_fems = collect.solid_fems = []
    for occurrence in occurrences:
        fem, is_afm = helpers.occurrence_fem(occurrence)
        if is_afm:
            continue
        # (0.9.13) FE 모델 occurrence 의 번호 (녹화 저널의 FEModelOccurrence[n]) - NX 가 요소를
        # 'E27121 [807]' 처럼 보일 때 [] 안 숫자일 수 있다 (explain_elements · space_join 에 그대로 적게)
        found = re.findall(r"\d+", "%s" % (helpers.get_attr(occurrence, "JournalIdentifier") or ""))
        occurrence_id = int(found[-1]) if found else None
        fn = helpers.get_attr(occurrence, "Find")
        if not callable(fn):
            continue
        label = misses = 0
        while label < limit and misses < allowed_misses:
            label += 1
            ok, element = helpers.call(fn, "Element[%d]" % label)
            if not (ok and element is not None):
                misses += 1
                continue
            misses = 0
            marker = helpers.get_attr(element, "Tag")
            marker = marker if marker is not None else id(element)
            if marker in seen:
                continue
            seen.add(marker)
            points = helpers.element_points(element, notes)
            if not points:
                continue
            dimension = helpers.element_dimension(element, points, notes)
            if dimension == 3:
                corners = CORNERS.get(len(points))
                if corners:
                    solids.append(points[:corners])
                    solid_fems.append(fem)
                stats["3D"] = stats.get("3D", 0) + 1
                continue
            if dimension != 2:
                stats["%sD" % (dimension or "?")] = stats.get(
                    "%sD" % (dimension or "?"), 0) + 1
                continue
            # 그룹에는 2D 만. 2D 로 읽혔어도 절점이 한 평면에 없으면 (요소 종류 ·
            # 메시 이름을 잘못 읽은 3D) 넣지 않고 3D 로 쓴다.
            if not flat(points):
                stats["2D 로 읽혔지만 입체"] = stats.get("2D 로 읽혔지만 입체", 0) + 1
                corners = CORNERS.get(len(points))
                if corners:
                    solids.append(points[:corners])
                    solid_fems.append(fem)
                continue
            stats["2D"] = stats.get("2D", 0) + 1
            corners = points[:4] if len(points) in (4, 8, 9) else points[:3]
            normal = helpers.facing_normal(points)
            if normal is None:
                continue
            count = float(len(corners))
            center = tuple(sum(p[k] for p in corners) / count for k in range(3))
            shells.append({
                "element": element, "corners": corners, "centroid": center,
                "normal": normal, "fem": fem, "label": label,
                "occurrence": occurrence_id, "shown": shown_label(helpers, element),
                "mesh": helpers.owner_name(element),
                "size": max(math.sqrt(dot(sub(p, center), sub(p, center)))
                            for p in corners),
                "counted": (not include or helpers.fem_key(fem) in include)
                and helpers.fem_key(fem) not in exclude,
            })
    return shells, solids, stats


def flat(points, tolerance=0.2):
    """절점이 한 평면 위에 있는가 (평면에서 벗어난 거리 <= 요소 크기 x tolerance)."""
    unique = []
    for point in points:
        if all(dot(sub(point, other), sub(point, other)) > 1e-12 for other in unique):
            unique.append(point)
    if len(unique) <= 3:
        return True
    center = tuple(sum(p[k] for p in unique) / float(len(unique)) for k in range(3))
    size = max(math.sqrt(dot(sub(p, center), sub(p, center))) for p in unique)
    normal = None
    for i in range(1, len(unique)):
        for j in range(i + 1, len(unique)):
            normal = unit(cross(sub(unique[i], unique[0]), sub(unique[j], unique[0])))
            if normal is not None:
                break
        if normal is not None:
            break
    if normal is None:
        return True
    return max(abs(dot(sub(p, center), normal)) for p in unique) <= tolerance * size


def occluders(shells, solids, with_solid_faces):
    """
    광선을 막는 삼각형들: 2D 요소와 3D 메시의 겉면. 주인은 2D 요소 번호(3D 는 -1). 2D 요소
    (Surface Coating) 와 꼭짓점이 같은 3D 겉면은 넣지 않는다 - 같은 곳을 코팅 쉘이 막고, 사각
    면이 조금 휘었으면 (육면체 메시의 곡면) 두 삼각형 분할이 달라 코팅 쉘 바로 앞에 제 솔리드
    면이 떠 '맞닿음' 으로 잘못 보인다. (삼각형, 3D 겉면 수, 코팅과 겹쳐 뺀 3D 겉면 수).
    """
    triangles = []
    covered = set(tuple(sorted(point_key(point) for point in shell["corners"]))
                  for shell in shells)
    for index, shell in enumerate(shells):
        corners = shell["corners"]
        triangles.append(triangle(corners[0], corners[1], corners[2], index))
        if len(corners) == 4:
            triangles.append(triangle(corners[0], corners[2], corners[3], index))
    outer = coated = 0
    if with_solid_faces and solids:
        faces = {}
        for corners in solids:
            for face in SOLID_SHAPES[len(corners)][0]:
                points = [corners[k] for k in face]
                key = tuple(sorted(point_key(point) for point in points))
                entry = faces.setdefault(key, [0, points])
                entry[0] += 1
        for count, points in faces.values():
            if count != 1:
                continue                # 두 3D 요소가 같이 쓰는 안쪽 면
            outer += 1
            if tuple(sorted(point_key(point) for point in points)) in covered:
                coated += 1
                continue
            triangles.append(triangle(points[0], points[1], points[2], -1))
            if len(points) == 4:
                triangles.append(triangle(points[0], points[2], points[3], -1))
    return triangles, outer, coated


def triangle_box(tri):
    (x, y, z), (ax, ay, az), (bx, by, bz), _ = tri
    return ((x + min(0.0, ax, bx), y + min(0.0, ay, by), z + min(0.0, az, bz)),
            (x + max(0.0, ax, bx), y + max(0.0, ay, by), z + max(0.0, az, bz)))


def box_of(points):
    return (tuple(min(p[k] for p in points) for k in range(3)),
            tuple(max(p[k] for p in points) for k in range(3)))


# --------------------------------------------------------------------------
# 설계 접촉면 (nx_boltscan.py 가 쓴 nx_bolt_scan_contacts.csv)
# --------------------------------------------------------------------------
CONTACTS_FILENAME = "nx_bolt_scan_contacts.csv"


#: (3.20) 방금 돌린 볼트 스캔 모듈 - 설계 부품 바디를 그대로 쓴다 (design_shape)
SCAN_MODULE = {"module": None}


def inside_share(solid, others, samples=12):
    """
    (3.30) others (삼각형 [(a, b, c)]) 의 꼭짓점 표본 중 닫힌 바디 solid (삼각형) 속에 드는 몫 -
    비스듬한 광선이 solid 겉면을 몇 번 지나는지 (홀수면 속).
    """
    points = []
    if others:
        stride = max(1, len(others) // samples)
        for a, b, c in others[::stride][:samples]:
            points.append(tuple((a[k] + b[k] + c[k]) / 3.0 for k in range(3)))
    if not points:
        return 0.0
    direction = (0.5773, 0.5774, 0.5775)
    inside = 0
    for point in points:
        crossings = 0
        for a, b, c in solid:
            e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            p = cross(direction, e2)
            det = dot(e1, p)
            if abs(det) < 1e-12:
                continue
            inv = 1.0 / det
            t0 = (point[0] - a[0], point[1] - a[1], point[2] - a[2])
            u = dot(t0, p) * inv
            if u < 0.0 or u > 1.0:
                continue
            q = cross(t0, e1)
            v = dot(direction, q) * inv
            if v < 0.0 or u + v > 1.0:
                continue
            if dot(e2, q) * inv > 1e-9:
                crossings += 1
        inside += crossings % 2
    return inside / float(len(points))


def design_shape(config, log):
    """
    (3.20) 방금 돌린 볼트 스캔이 읽은 설계 부품 바디를 삼각형으로 (UF Facet) - 공간을 설계
    형상으로 나눈다. (형상, 못 쓴 이유). 형상 = {"triangles": [(꼭짓점, 변, 변, 부품 번호)]
    (바깥 법선 쪽에서 반시계), "parts": [이름], "envelopes": [뺀 포락 바디]}. 속이 찬 큰 바디가
    다른 부품 여럿을 감싸면 (keep-out · 외곽 부피) 공간을 통째로 메우므로 뺀다.
    """
    module = SCAN_MODULE.get("module")
    if module is None or not hasattr(module, "design_triangles"):
        return None, ("볼트 스캔을 돌리지 않음 (run_scan · design_contacts)"
                      if module is None else "nx_boltscan.py 가 3.20 이전 - 같은 버전으로")
    items = [item for item in (getattr(module, "LAST_RUN", None) or {}).get("items") or []
             if item.get("category") != "superseded" and item.get("bodies")]
    if ("%s" % config.get("design_space_parts", "all")).lower() != "all":
        items = [item for item in items if item.get("category") in ("structure", "shim")]
    if not items:
        return None, "설계 어셈블리의 바디를 읽지 못함"
    started = time.time()
    try:
        found = module.design_triangles(items, config)
    except Exception as exc:
        return None, "삼각형으로 나누지 못함: %s" % ("%s" % exc).splitlines()[0][:80]
    stats = found.get("stats") or {}
    raw = found.get("triangles") or []
    if not raw:
        return None, "삼각형으로 나누지 못함 (%s)" % (stats.get("오류") or "바디 없음")
    parts = list(found.get("parts") or [])
    boxes, volumes = {}, {}
    for a, b, c, owner in raw:
        low, high = boxes.setdefault(owner, (list(a), list(a)))
        for point in (a, b, c):
            for k in range(3):
                low[k], high[k] = min(low[k], point[k]), max(high[k], point[k])
        volumes[owner] = volumes.get(owner, 0.0) + (
            a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2])
            + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0

    def diagonal(owner):
        low, high = boxes[owner]
        return math.sqrt(sum((high[k] - low[k]) ** 2 for k in range(3)))

    envelopes = set()
    by_owner = {}
    for a, b, c, owner in raw:
        by_owner.setdefault(owner, []).append((a, b, c))
    for owner, (low, high) in boxes.items():
        box_volume = max(1e-9, (high[0] - low[0]) * (high[1] - low[1]) * (high[2] - low[2]))
        if volumes.get(owner, 0.0) < 0.6 * box_volume:
            continue                        # 속이 빈 하우징 · 판 - 포락 바디가 아님
        wrapped = 0
        for other, (other_low, other_high) in boxes.items():
            if other == owner or diagonal(other) < 0.2 * diagonal(owner):
                continue                    # 볼트 · 와셔 같은 작은 것은 세지 않음
            center = [0.5 * (other_low[k] + other_high[k]) for k in range(3)]
            if not all(low[k] < center[k] < high[k] for k in range(3)):
                continue
            # (3.30) 상자 가운데만으로는 렌즈 · 원판과 같은 축의 링 · 스페이서 · 경통도 '감쌌다' 로
            # 세어 렌즈를 뺐다 - 그 부품 꼭짓점 대부분이 정말 이 바디 재료 속이어야 감싼 것
            if inside_share(by_owner[owner], by_owner.get(other) or []) >= 0.6:
                wrapped += 1
        if wrapped >= 2:
            envelopes.add(owner)
    triangles = [(a, sub(b, a), sub(c, a), owner) for a, b, c, owner in raw
                 if owner not in envelopes]
    return {"misplaced": list(stats.get("자리 못 맞춤") or []),
            "categories": list(found.get("categories") or []),
            "triangles": triangles, "parts": parts, "seconds": time.time() - started,
            "envelopes": [parts[owner] if owner < len(parts) else "?"
                          for owner in sorted(envelopes)],
            "limit": stats.get("한도")}, ""


def run_scan(helpers, config, log):
    """nx_boltscan.py 를 이 자리에서 돌려 설계 접촉면을 새로 찾는다. 성공하면 True."""
    SCAN_MODULE["module"] = None
    path = helpers.find_scan(config)
    if path is None:
        log.w("  [주의] nx_boltscan.py 를 찾지 못해 설계 접촉을 빼지 않습니다. 이 저널과")
        log.w("         같은 폴더에 두시거나 Coupling/config/%s 의 scan_path 에 경로를 적어"
              " 주세요." % CONFIG_FILENAME)
        return False
    log.section("1 단계: 설계 접촉면 - 볼트 스캔 (%s)" % path)
    quiet = bool(config.get("quiet_scan", True))
    if quiet:
        log.w("  볼트 스캔 보고서(조인트 목록 등)는 창에 띄우지 않고 nx_bolt_scan_report.txt"
              " 에만 씁니다.")
        log.w("  여기에는 요점만 보입니다. 다 보려면 quiet_scan: false. 스캔은 읽기만 하고"
              " 커플링은 만들지 않습니다.")
    ok, module = True, None
    try:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("nx_bolt_scan_contacts",
                                                          path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except ImportError:
            import imp
            module = imp.load_source("nx_bolt_scan_contacts", path)
        if quiet and accepts_quiet(module.main):
            module.main(quiet=True)
        else:
            module.main()
        SCAN_MODULE["module"] = module
    except Exception as exc:
        ok = False
        log.w("")
        log.w("  [주의] 볼트 스캔이 실패해 설계 접촉을 빼지 않습니다: %s"
              % ("%s" % exc).splitlines()[0][:120])
        for line in traceback.format_exc().splitlines()[-3:]:
            log.w("         %s" % line)
    if quiet:
        scan_digest(module, log)
    log.section("2 단계: Radiation 그룹")
    return ok


def accepts_quiet(function):
    """스캔의 main 이 quiet 를 받는가 (예전 nx_boltscan.py 는 못 받는다)."""
    try:
        import inspect
        return "quiet" in inspect.signature(function).parameters
    except Exception:
        return False


#: 조용히 돌린 스캔 로그에서 여기 보일 줄 (요점)
DIGEST_KEYS = ("  어셈블리 :", "  찾은 경로:", "[멈춤]", "[오류]", "[경고]",
               "nx_bolt_scan_contacts.csv", "설계 접촉면:", "Radiation 그룹에서 뺍니다",
               "설계 접촉면 근처:", "설계 접촉면 없는 구조 부품",
               "nx_bolt_scan_report.txt", "  시간    :")


def scan_digest(module, log):
    """조용히 돌린 스캔의 요점. 접촉면까지 못 갔으면 멈춘 곳의 마지막 줄들."""
    holder = getattr(module, "LAST_LOG", None) if module is not None else None
    lines = list(getattr((holder or {}).get("log"), "lines", None) or [])
    if not lines:
        return
    picked = [line for line in lines if any(key in line for key in DIGEST_KEYS)]
    for line in picked:
        log.w(line)
    if not any("설계 접촉면:" in line for line in lines):
        log.w("  -- 스캔이 설계 접촉면까지 가지 못했습니다. 스캔 로그의 마지막 줄:")
        for line in [line for line in lines if line.strip()][-12:]:
            log.w("  | %s" % line)


def find_contacts(helpers, part, config, fresh_since=None):
    """설계 접촉면 파일. 여러 곳에 있으면 가장 최근 것. fresh_since 이후 것만. 없으면 None."""
    explicit = config.get("contacts_path") or ""
    if explicit:
        paths = [explicit]
    else:
        session = NXOpen.Session.GetSession()
        paths = [os.path.join(directory, CONTACTS_FILENAME)
                 for directory in helpers.joints_directories(part, session)]
    paths = sorted((path for path in paths if os.path.isfile(path)),
                   key=lambda path: -os.path.getmtime(path))
    if fresh_since is not None:
        paths = [path for path in paths
                 if os.path.getmtime(path) >= fresh_since - 2.0]
    return paths[0] if paths else None


def load_contacts(helpers, path, config):
    """
    접촉면 파일을 읽는다. ([{point, normal, u, v, cell, width, rows, limits, box, shape,
    radius}], 못 읽은 줄 수). limits = (normal 의 - 쪽, + 쪽) 에서 요소를 볼 거리.
    원통 (shape = cylinder, 2.8): point 는 축 위 격자 아래 끝, normal 은 축, x = 원둘레
    길이 (u 에서 v 쪽으로), y = 축 높이. limits 는 (원통 안쪽, 바깥쪽).
    """
    fallback = float(config.get("design_contact_reach", 5.0))
    margin = float(config.get("design_contact_margin", 0.5))
    # (3.12) 스캔이 '설계 접촉면 근처' (조금 떨어져 마주 본 면, near = 1) 로 적은 것은 틈이
    # design_near_gap 안일 때만 맞닿음처럼
    near_gap = float(config.get("design_near_gap", 1.0) or 0.0)
    load_contacts.near = [0, 0]
    patches, skipped = [], 0
    with io.open(path, encoding="utf-8-sig") as fh:
        header = None
        for line in fh:
            cells = helpers.split_csv(line.rstrip("\r\n"))
            if not any(cells):
                continue
            if header is None:
                header = [cell.strip().lower() for cell in cells]
                continue
            row = dict((column, cells[index].strip() if index < len(cells) else "")
                       for index, column in enumerate(header))
            try:
                point = tuple(float(value) for value in row["point"].split(","))
                normal = unit(tuple(float(value)
                                    for value in row["normal"].split(",")))
                u = unit(tuple(float(value) for value in row["u"].split(",")))
                cell, width = float(row["cell"]), float(row["width"])
                rows = [[tuple(int(value) / 10.0 for value in piece.split(":"))
                         for piece in text.split(",") if piece]
                        for text in row["rows"].split("/")]
                limits = tuple((float(row.get(key) or 0.0) or fallback) + margin
                               for key in ("first_mm", "second_mm"))
                shape = (row.get("shape") or "plane").strip().lower()
                radius = float(row.get("radius") or 0.0)
                near = (row.get("near") or "").strip() == "1"
                gap = float(row.get("gap_mm") or 0.0)
            except (KeyError, ValueError, TypeError):
                skipped += 1
                continue
            if near:
                load_contacts.near[0] += 1
                if gap > near_gap:
                    continue
                load_contacts.near[1] += 1
            if normal is None or u is None or cell <= 0 or \
                    (shape == "cylinder" and radius <= 0):
                skipped += 1
                continue
            v = cross(normal, u)
            height = len(rows) * cell
            if shape == "cylinder":
                # 원통 조각의 상자: 원호를 여러 점으로 (위아래 끝)
                steps = 24
                corners = [tuple(point[k] + b * height * normal[k] + radius * (
                    math.cos(angle) * u[k] + math.sin(angle) * v[k]) for k in range(3))
                    for angle in (min(width / radius, 2.0 * math.pi) * index / steps
                                  for index in range(steps + 1))
                    for b in (0, 1)]
            else:
                corners = [tuple(point[k] + a * width * u[k] + b * height * v[k]
                                 for k in range(3)) for a in (0, 1) for b in (0, 1)]
            grow = max(limits)
            low, high = box_of(corners)
            patches.append({
                "names": (row.get("first") or "", row.get("second") or ""),
                "point": point, "normal": normal, "u": u, "v": v, "cell": cell,
                "width": width, "rows": rows, "limits": limits,
                "shape": shape, "radius": radius, "near": near, "gap": gap,
                "box": (tuple(value - grow for value in low),
                        tuple(value + grow for value in high)),
            })
    return patches, skipped


def design_contacts(helpers, part, config, log):
    """설계 접촉면 목록과 못 쓴 이유. 스캔을 먼저 돌린다 (run_scan)."""
    fresh = None
    if config.get("run_scan", True):
        fresh = time.time()
        if not run_scan(helpers, config, log):
            return None, "볼트 스캔 실패"
    path = find_contacts(helpers, part, config, fresh)
    if path is None:
        log.w("  [주의] %s설계 접촉면 파일 %s 을 찾지 못해 설계 접촉을 빼지 않습니다."
              % ("방금 스캔에서 " if fresh else "", CONTACTS_FILENAME))
        log.w("         구조 설계 어셈블리(.prt)가 형상까지 로드되어 있는지 보세요"
              " (Thermal Coupling 과 같음).")
        return None, "접촉면 파일 없음"
    patches, skipped = load_contacts(helpers, path, config)
    near_all, near_used = getattr(load_contacts, "near", [0, 0])
    log.w("  설계 접촉면: %s (%d 곳%s%s)"
          % (path, len(patches), ", 못 읽은 줄 %d" % skipped if skipped else "",
             " - 그중 조금 떨어져 마주 본 면 %d 곳 (근처 %d 곳 중 틈 %.1fmm 안 -"
             " design_near_gap)" % (near_used, near_all,
                                     float(config.get("design_near_gap", 1.0) or 0.0))
             if near_all else ""))
    return patches, ""


def patch_place(patch, point, corners=None):
    """
    점의 접촉면 자리 (높이, x, y, 그 자리의 법선). 평면은 normal 쪽 높이와 격자 (x, y),
    원통은 반지름 방향 (바깥 +) 높이와 (원둘레 길이, 축 높이), 법선은 그 점의 반지름 방향.
    원통에서 corners (요소 절점) 를 주면 높이는 절점의 평균 - 원통 위 요소의 중심은 현만큼
    안으로 처진다. 축 위의 점이면 None.
    """
    offset = sub(point, patch["point"])
    if patch.get("shape") == "cylinder":
        a, b = dot(offset, patch["u"]), dot(offset, patch["v"])
        radius = math.hypot(a, b)
        if radius < 1e-9:
            return None
        angle = math.atan2(b, a) % (2.0 * math.pi)
        if corners:
            heights = []
            for corner in corners:
                spot = sub(corner, patch["point"])
                heights.append(math.hypot(dot(spot, patch["u"]), dot(spot, patch["v"])))
            radius = sum(heights) / len(heights)
        return (radius - patch["radius"], patch["radius"] * angle,
                dot(offset, patch["normal"]),
                tuple((a * patch["u"][k] + b * patch["v"][k]) / math.hypot(a, b)
                      for k in range(3)))
    return (dot(offset, patch["normal"]), dot(offset, patch["u"]),
            dot(offset, patch["v"]), patch["normal"])


def inside_patch(patch, x, y, slack):
    """접촉면 격자의 (x, y) 가 접촉 영역 안인가 (slack 만큼 넓혀). 원통은 한 바퀴 감아서도."""
    rows, cell = patch["rows"], patch["cell"]
    spots = [x]
    if patch.get("shape") == "cylinder":
        spots.append(x - 2.0 * math.pi * patch["radius"])
    for x in spots:
        if x < -slack or y < -slack or x > patch["width"] + slack or \
                y > len(rows) * cell + slack:
            continue
        first = int(math.floor((y - slack) / cell))
        last = int(math.floor((y + slack) / cell))
        for index in range(max(first, 0), min(last, len(rows) - 1) + 1):
            for low, high in rows[index]:
                if low - slack <= x <= high + slack:
                    return True
    return False


def design_facing(shell, sides, patches, contact_grid, settings, causes=None, misses=None,
                  partner=None, belongs=None):
    """
    요소의 (top, bottom) 면이 설계 접촉면을 향하는가. sides = [(방향, 재료 안, 광선이
    처음 닿은 거리)] (top, bottom).

      - 요소가 접촉면과 나란하고 (design_contact_angle 안), 중심이 접촉 영역 안.
      - 접촉면에서 떨어진 요소 (중립면): 그쪽 부품 두께 + design_contact_margin 안이고,
        접촉면을 보는 면이며, 광선이 접촉면에 닿기 전에 다른 요소를 만나지 않는다.
      - 접촉면 위의 요소 (Surface Coating): 재료 쪽이 아닌 면. 양쪽이 다 열려 있으면
        광선이 더 가까이 닿는 쪽 (상대 부품).
      - (2.6) FEM 에도 그 앞에 무언가 있어야 한다 - 설계 윤곽 (곡선을 꺾은선으로 · 작은 구멍
        메움) 이 FEM 보다 넓은 곳의 드러난 요소 (앞이 빔) 는 빼지 않는다. (3.11) 설계에서 맞닿은
        면은 실제로 View 가 없으므로 FEM 의 상대가 접촉면 너머 상대 부품 두께보다 멀어도
        design_fem_gap (settings[3], mm) 까지는 뺀다 (FEM 에서 떨어진 체결면 - 중립면 판 · 와셔 ·
        스페이서 자리). (3.16) 앞에 처음 닿은 요소가 **상대 부품** 이어야 한다 - partner(쪽, 상대
        이름) 가 (맞음, 그 요소의 부품 이름) 을 준다. 상대 부품이 FEM 에서 설계보다 좁아 그 자리가
        비고 다른 부품 (Baffle 바닥 · 하우징) 이 보이면 빼지 않는다 (설계 윤곽이 FEM 보다 넓은 곳).
        belongs(이름) 를 주면 요소 자신도 그 접촉면의 제 쪽 부품이어야 한다 - 다른 부품의 요소가
        두께 안에 있다고 그 부품의 중립면으로 보지 않는다 (Isolator 두께 안의 하우징 윗면).
    misses 를 주면 접촉면 위 (두께 · 윤곽 · 각도 안) 인데 못 뺀 쪽마다 (접촉면 번호, 까닭, 앞 거리).
    """
    limit_cos, tolerance, slack = settings[:3]
    fem_gap = max(0.0, settings[3]) if len(settings) > 3 else 0.0
    result = [False, False]
    # causes 를 주면 쪽마다 걸린 접촉면 (번호, 접촉면에서의 거리) - 요소 진단용
    causes = causes if causes is not None else [None, None]
    missed = []
    center = shell["centroid"]

    def is_partner(k, number, index):
        """앞 요소가 상대 부품인가. partner 가 없으면 예전처럼 거리만 믿는다."""
        if partner is None:
            return True, ""
        names = patches[number].get("names") or ("", "")
        return partner(k, names[index] if index < len(names) else "")

    def is_mine(number, index):
        """요소가 접촉면의 index 쪽 부품인가. belongs 가 없으면 예전처럼 두께로만."""
        if belongs is None:
            return True
        names = patches[number].get("names") or ("", "")
        return belongs(names[index] if index < len(names) else "")
    for number in contact_grid.at(center):
        patch = patches[number]
        # 그 자리의 접촉면 법선 (원통이면 반지름 방향) · 높이 · 격자 자리
        place = patch_place(patch, center, shell.get("corners"))
        if place is None:
            continue
        height, x, y, normal = place
        along = dot(shell["normal"], normal)
        if abs(along) < limit_cos:
            continue
        if abs(height) <= tolerance:
            if not inside_patch(patch, x, y, slack):
                continue
            open_sides = [k for k in (0, 1) if not sides[k][1]]
            if len(open_sides) == 1:
                k = open_sides[0]
                side_index = 1 if dot(sides[k][0], normal) > 0 else 0
                if not is_mine(number, 1 - side_index):
                    continue
                far = patch["limits"][side_index]
                hit = sides[k][2]
                if hit is not None and hit <= far + tolerance + fem_gap:
                    ok, label = is_partner(k, number, side_index)
                    if ok:
                        result[k] = True
                        causes[k] = (number, height)
                    else:
                        missed.append((k, number, "앞 요소가 상대 부품이 아님", hit, label))
                else:
                    missed.append((k, number, "앞이 빔" if hit is None else "FEM 상대가 멂",
                                   hit, ""))
            elif open_sides:
                near = [(sides[k][2], k) for k in open_sides
                        if sides[k][2] is not None
                        and sides[k][2] <= max(patch["limits"]) + fem_gap]
                if near:
                    hit, k = min(near)
                    side_index = 1 if dot(sides[k][0], normal) > 0 else 0
                    if not is_mine(number, 1 - side_index):
                        continue
                    ok, label = is_partner(k, number, side_index)
                    if ok:
                        result[k] = True
                        causes[k] = (number, height)
                    else:
                        missed.append((k, number, "앞 요소가 상대 부품이 아님", hit, label))
                else:
                    hits = [sides[k][2] for k in open_sides if sides[k][2] is not None]
                    missed.append((open_sides[0], number,
                                   "FEM 상대가 멂" if hits else "앞이 빔",
                                   min(hits) if hits else None, ""))
            continue
        if abs(height) > patch["limits"][0 if height < 0 else 1] or \
                not inside_patch(patch, x, y, slack):
            continue
        # 접촉면 쪽을 보는 면: top 방향(요소 법선)이 접촉면 쪽이면 top
        k = 0 if along * height < 0 else 1
        hit = sides[k][2]
        plane = abs(height) / abs(along)
        side_index = 1 if height < 0 else 0
        if not is_mine(number, 1 - side_index):
            continue
        far = patch["limits"][side_index]
        if sides[k][1]:
            result[k] = True
            causes[k] = (number, height)
        elif hit is not None and plane - tolerance <= hit <= \
                plane + far + tolerance + fem_gap:
            ok, label = is_partner(k, number, side_index)
            if ok:
                result[k] = True
                causes[k] = (number, height)
            else:
                missed.append((k, number, "앞 요소가 상대 부품이 아님", hit, label))
        else:
            missed.append((k, number, "앞이 빔" if hit is None else (
                "접촉면 앞에 다른 요소" if hit < plane - tolerance else "FEM 상대가 멂"), hit,
                ""))
    if misses is not None:
        for k, number, reason, hit, label in missed:
            if not result[k]:
                misses.append((number, reason, hit, label, k))
    return result


# --------------------------------------------------------------------------
# 면 가르기
# --------------------------------------------------------------------------
def any_hit(grid, triangles, origin, direction, skip, near=1e-6):
    """
    광선이 무엇이든 닿는가 (가장 가까운 것을 찾지 않고 처음 닿으면 멈춘다). 칸을 걷는 것
    (Grid.walk) 을 여기에 풀어 써서 빠르게 - 광선을 가장 많이 쏘는 곳이다.
    """
    ox, oy, oz = origin
    dx, dy, dz = direction
    low, high, size, count = grid.low, grid.high, grid.size, grid.count
    t_enter, t_exit = 0.0, float("inf")
    for k, o, d in ((0, ox, dx), (1, oy, dy), (2, oz, dz)):
        if -1e-15 < d < 1e-15:
            if o < low[k] or o > high[k]:
                return False
            continue
        a = (low[k] - o) / d
        b = (high[k] - o) / d
        if a > b:
            a, b = b, a
        if a > t_enter:
            t_enter = a
        if b < t_exit:
            t_exit = b
    if t_enter > t_exit:
        return False
    cell, step = [0, 0, 0], [0, 0, 0]
    t_max, t_delta = [float("inf")] * 3, [float("inf")] * 3
    for k, o, d in ((0, ox, dx), (1, oy, dy), (2, oz, dz)):
        position = int((o + d * t_enter - low[k]) / size[k])
        cell[k] = min(max(position, 0), count[k] - 1)
        if d > 1e-15:
            step[k] = 1
            t_max[k] = (low[k] + (cell[k] + 1) * size[k] - o) / d
            t_delta[k] = size[k] / d
        elif d < -1e-15:
            step[k] = -1
            t_max[k] = (low[k] + cell[k] * size[k] - o) / d
            t_delta[k] = -size[k] / d
    cx, cy, cz = cell
    sx, sy, sz = step
    mx, my, mz = t_max
    ex, ey, ez = t_delta
    nx, ny, nz = count
    cells = grid.cells
    tested = set()
    while True:
        found = cells.get((cx, cy, cz))
        if found:
            for index in found:
                if index in tested:
                    continue
                tested.add(index)
                (vx, vy, vz), (ax, ay, az), (bx, by, bz), owner = triangles[index]
                if owner == skip:
                    continue
                px, py, pz = dy * bz - dz * by, dz * bx - dx * bz, dx * by - dy * bx
                det = ax * px + ay * py + az * pz
                if -1e-14 < det < 1e-14:
                    continue
                inverse = 1.0 / det
                wx, wy, wz = ox - vx, oy - vy, oz - vz
                u = (wx * px + wy * py + wz * pz) * inverse
                if u < -1e-9 or u > 1.0 + 1e-9:
                    continue
                qx, qy, qz = wy * az - wz * ay, wz * ax - wx * az, wx * ay - wy * ax
                v = (dx * qx + dy * qy + dz * qz) * inverse
                if v < -1e-9 or u + v > 1.0 + 1e-9:
                    continue
                if (bx * qx + by * qy + bz * qz) * inverse > near:
                    return True
        if mx <= my and mx <= mz:
            if mx > t_exit:
                return False
            cx += sx
            if cx < 0 or cx >= nx:
                return False
            mx += ex
        elif my <= mz:
            if my > t_exit:
                return False
            cy += sy
            if cy < 0 or cy >= ny:
                return False
            my += ey
        else:
            if mz > t_exit:
                return False
            cz += sz
            if cz < 0 or cz >= nz:
                return False
            mz += ez


def segment_blocked(grid, triangles, origin, direction, distance, skip=-99, near=1e-6):
    """
    (3.22) origin 에서 direction 으로 distance 안 (near 와 distance 사이) 에 닿는 것이 있는가 -
    any_hit 을 선분으로. first_hit(..., limit=distance) 의 '닿은 거리 < distance' 와 같은 답을
    가장 가까운 것을 찾지 않고 처음 닿으면 멈춰 빠르게 (공간 나누기에서 면 앞 빈 칸까지 벽이
    없는지 볼 때 - 면마다 여러 번).
    """
    ox, oy, oz = origin
    dx, dy, dz = direction
    low, high, size, count = grid.low, grid.high, grid.size, grid.count
    t_enter, t_exit = 0.0, float("inf")
    for k, o, d in ((0, ox, dx), (1, oy, dy), (2, oz, dz)):
        if -1e-15 < d < 1e-15:
            if o < low[k] or o > high[k]:
                return False
            continue
        a = (low[k] - o) / d
        b = (high[k] - o) / d
        if a > b:
            a, b = b, a
        if a > t_enter:
            t_enter = a
        if b < t_exit:
            t_exit = b
    if t_enter > t_exit:
        return False
    cell, step = [0, 0, 0], [0, 0, 0]
    t_max, t_delta = [float("inf")] * 3, [float("inf")] * 3
    for k, o, d in ((0, ox, dx), (1, oy, dy), (2, oz, dz)):
        position = int((o + d * t_enter - low[k]) / size[k])
        cell[k] = min(max(position, 0), count[k] - 1)
        if d > 1e-15:
            step[k] = 1
            t_max[k] = (low[k] + (cell[k] + 1) * size[k] - o) / d
            t_delta[k] = size[k] / d
        elif d < -1e-15:
            step[k] = -1
            t_max[k] = (low[k] + cell[k] * size[k] - o) / d
            t_delta[k] = -size[k] / d
    cx, cy, cz = cell
    sx, sy, sz = step
    mx, my, mz = t_max
    ex, ey, ez = t_delta
    nx, ny, nz = count
    cells = grid.cells
    tested = set()
    while True:
        found = cells.get((cx, cy, cz))
        if found:
            for index in found:
                if index in tested:
                    continue
                tested.add(index)
                (vx, vy, vz), (ax, ay, az), (bx, by, bz), owner = triangles[index]
                if owner == skip:
                    continue
                px, py, pz = dy * bz - dz * by, dz * bx - dx * bz, dx * by - dy * bx
                det = ax * px + ay * py + az * pz
                if -1e-14 < det < 1e-14:
                    continue
                inverse = 1.0 / det
                wx, wy, wz = ox - vx, oy - vy, oz - vz
                u = (wx * px + wy * py + wz * pz) * inverse
                if u < -1e-9 or u > 1.0 + 1e-9:
                    continue
                qx, qy, qz = wy * az - wz * ay, wz * ax - wx * az, wx * ay - wy * ax
                v = (dx * qx + dy * qy + dz * qz) * inverse
                if v < -1e-9 or u + v > 1.0 + 1e-9:
                    continue
                t = (bx * qx + by * qy + bz * qz) * inverse
                if t > near and t < distance:
                    return True
        if mx <= my and mx <= mz:
            if mx > t_exit or mx > distance:
                return False
            cx += sx
            if cx < 0 or cx >= nx:
                return False
            mx += ex
        elif my <= mz:
            if my > t_exit or my > distance:
                return False
            cy += sy
            if cy < 0 or cy >= ny:
                return False
            my += ey
        else:
            if mz > t_exit or mz > distance:
                return False
            cz += sz
            if cz < 0 or cz >= nz:
                return False
            mz += ez


def ray_triangle(tri, origin, direction, near=1e-6):
    """광선이 삼각형에 닿는 거리 (Moller-Trumbore). 안 닿으면 None."""
    (vx, vy, vz), (ax, ay, az), (bx, by, bz), _ = tri
    dx, dy, dz = direction
    px, py, pz = dy * bz - dz * by, dz * bx - dx * bz, dx * by - dy * bx
    det = ax * px + ay * py + az * pz
    if -1e-14 < det < 1e-14:
        return None
    inverse = 1.0 / det
    sx, sy, sz = origin[0] - vx, origin[1] - vy, origin[2] - vz
    u = (sx * px + sy * py + sz * pz) * inverse
    if u < -1e-9 or u > 1.0 + 1e-9:
        return None
    qx, qy, qz = sy * az - sz * ay, sz * ax - sx * az, sx * ay - sy * ax
    v = (dx * qx + dy * qy + dz * qz) * inverse
    if v < -1e-9 or u + v > 1.0 + 1e-9:
        return None
    t = (bx * qx + by * qy + bz * qz) * inverse
    return t if t > near else None


def first_owner(grid, triangles, origin, direction, skip, solid_near=0.0):
    """광선이 처음 닿는 (거리, 주인 요소 번호 - 3D 겉면이면 -1). 요소 진단용 (느려도 됨)."""
    best, owner = None, None
    for found, cell_end in grid.walk(origin, direction):
        for index in found:
            if triangles[index][3] == skip:
                continue
            t = ray_triangle(triangles[index], origin, direction)
            if t is not None and (best is None or t < best) and \
                    (triangles[index][3] != -1 or t > solid_near):
                best, owner = t, triangles[index][3]
        if best is not None and best <= cell_end + 1e-9:
            break
    return best, owner


#: 처음에 쏘는 광선: (면에서 잰 고도 (도), 방위 수) - 법선 하나, 45 · 20 · 6 도 (16 개)
COARSE_RINGS = ((90.0, 1), (45.0, 4), (20.0, 5), (6.0, 6))
#: 우주가 보이는 면 옆에서 촘촘히: 고도는 0.5 도부터 촘촘히, 방위는 10 도 간격 (약 350 방향)
DENSE_RINGS = ((0.5, 36), (1.0, 36), (2.0, 36), (3.0, 36), (5.0, 36), (7.0, 36),
               (10.0, 24), (14.0, 24), (19.0, 18), (25.0, 18), (32.0, 12), (40.0, 12),
               (50.0, 8), (62.0, 6), (76.0, 4), (90.0, 1))


def ring_directions(rings):
    """(고도, 방위 수) 고리들 -> 면 좌표 방향들 (x, y 는 면 안, z 는 법선)."""
    directions = []
    for number, (elevation, count) in enumerate(rings):
        lift = math.radians(elevation)
        across, up = math.cos(lift), math.sin(lift)
        for index in range(count):
            angle = 2.0 * math.pi * (index + 0.5 * (number % 2)) / count
            directions.append((across * math.cos(angle), across * math.sin(angle), up))
    return directions


def last_occupied(grid, origin, direction):
    """광선이 마지막으로 요소가 든 칸을 지나는 거리 (그 너머는 빈 칸뿐)."""
    far = 0.0
    for _, cell_end in grid.walk(origin, direction):
        far = cell_end
    return far


def side_frame(normal):
    """면 좌표의 두 축 (면 안, 서로 수직)."""
    helper = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = unit(cross(normal, helper))
    return u, cross(normal, u)


def turned(directions, normal, turn):
    """면 좌표 방향들 -> 공간 방향들. 면마다 turn 만큼 돌린다 (이웃 면이 다른 방향을 보게)."""
    u, v = side_frame(normal)
    c, s = math.cos(turn), math.sin(turn)
    result = []
    for x, y, z in directions:
        x, y = c * x - s * y, s * x + c * y
        result.append((x * u[0] + y * v[0] + z * normal[0],
                       x * u[1] + y * v[1] + z * normal[1],
                       x * u[2] + y * v[2] + z * normal[2]))
    return result


def wide_escape(grid, triangles, origin, normal, direction, skip, width, floor,
                tries=2):
    """
    빠져나간 광선 direction 의 틈이 width(mm) 이상인가: 광선 양옆과 (면에서) 위로 width 의
    반만큼 옮긴 평행 광선도 빠져나가야 한다. FEM 의 판 사이 좁은 틈 (중립면 판이 모서리에서 다
    만나지 않는 곳 · FEM 끼리 조금 떨어진 곳) 으로 새는 광선은 우주가 보이는 방향으로 치지
    않는다. 옮긴 광선이 틈 가장자리에 막히면 (넓은 창을 가장자리 가까이로 지난 광선) 막힌
    쪽에서 멀어지게 조금 돌려 다시 본다 (tries 번). 넓으면 그 방향, 아니면 None.
    """
    if width <= 0.0:
        return direction
    half = 0.5 * width
    for attempt in range(tries + 1):
        across = unit(cross(normal, direction))
        if across is None:                  # 법선 방향 광선: 면 안의 두 축으로
            across, up = side_frame(normal)
        else:
            up = cross(direction, across)   # 광선에 수직이고 면에서 멀어지는 쪽
        tilt = [0.0, 0.0, 0.0]
        blocked = 0
        for axis, sign in ((across, 1.0), (across, -1.0), (up, 1.0)):
            start = tuple(origin[k] + sign * half * axis[k] for k in range(3))
            reach = first_hit(grid, triangles, start, direction, skip)
            if reach is not None:
                blocked += 1
                for k in range(3):
                    tilt[k] -= sign * axis[k] * half / max(reach, half)
        if not blocked:
            return direction
        if attempt == tries:
            return None
        turned_once = unit(tuple(direction[k] + tilt[k] for k in range(3)))
        if turned_once is None or dot(turned_once, normal) <= floor or \
                any_hit(grid, triangles, origin, turned_once, skip):
            return None
        direction = turned_once
    return None


def exit_distance(grid, origin, direction):
    """광선이 광선 격자 (모델 상자) 밖으로 나가는 거리."""
    far = 0.0
    for k in range(3):
        if abs(direction[k]) > 1e-12:
            far = max(far, max((grid.low[k] - origin[k]) / direction[k],
                               (grid.high[k] - origin[k]) / direction[k]))
    return far


#: (3.23) small_hole 이 옮긴 평행 광선마다 막힌 자리를 모으는 수
HOLE_MARCH = 12


def small_hole(grid, triangles, origin, normal, direction, skip, size, end=None,
               far_margin=0.0):
    """
    광선 (origin 에서 direction, end 까지) 이 **size 보다 작은 구멍** (볼트 구멍 · Venting
    구멍) 을 지나는가 (3.2). 광선 둘레의 두 축 (a, b) 으로 size 의 반만큼 옮긴 평행 광선을
    끝 쪽에서 거꾸로 쏴, 두 축 모두 (± 중 하나라도) 중간에서 막히면 구멍. 한 축이라도 양쪽이
    다 뚫렸으면 긴 틈 (루버 · 뚜껑 틈) 이나 큰 창이라 구멍이 아니다. 면 가까이 (size 의 반 +
    1mm) 와 끝 가까이 (far_margin) 는 보지 않는다 - 면 옆 벽 · 닿은 면 자체.
    """
    if size <= 0.0:
        return False
    half = 0.5 * size
    near = half + 1.0
    if end is None:
        end = exit_distance(grid, origin, direction) + 1.0
    back = end - far_margin
    if back - near <= 0.0:
        return False
    first = unit(cross(normal, direction))
    if first is None:
        first, second = side_frame(normal)
    else:
        second = cross(direction, first)
    reverse = tuple(-value for value in direction)
    lines = []
    for axis_number, axis in enumerate((first, second)):
        closed = False
        for sign in (1.0, -1.0):
            start = tuple(origin[k] + back * direction[k] + sign * half * axis[k]
                          for k in range(3))
            hit = first_hit(grid, triangles, start, reverse, skip, limit=back - near)
            if hit is not None and hit < back - near:
                closed = True
                lines.append((axis_number, start))
        if not closed:
            return False                # 이 축으로는 size 이상 열려 있다
    # (3.23) 두 축이 다 막혔어도 **한 벽에서** 막혀야 구멍이다. 깊은 Baffle 처럼 날개 구멍 (크다)
    # 여럿을 지나는 긴 광선은 옮긴 평행 광선이 길을 따라 이 날개 · 저 날개 가장자리에 걸려 두 축
    # 다 막힌 것처럼 보였다. 옮긴 광선마다 막은 삼각형 (벽) 들을 모아, 두 축이 같은 평면 (나란하고
    # 평면 사이가 size 의 반 안) 의 가까운 곳 (size 의 두 배 안) 에서 막힌 때만 구멍 - 비스듬히
    # 지난 판 구멍은 옮긴 광선들이 같은 판에서 막힌다.
    walls = ([], [])
    for axis_number, start in lines:
        travelled = 0.0
        for _ in range(HOLE_MARCH):
            hit, index = first_triangle(grid, triangles, tuple(
                start[k] + travelled * reverse[k] for k in range(3)), reverse, skip,
                back - near - travelled)
            if index is None:
                break
            plane = unit(cross(triangles[index][1], triangles[index][2]))
            travelled += hit
            if plane is not None:
                point = tuple(start[k] + travelled * reverse[k] for k in range(3))
                walls[axis_number].append((point, plane, dot(plane, triangles[index][0])))
            travelled += 0.01
            if travelled >= back - near:
                break
    reach = 2.0 * size
    for point, plane, offset in walls[0]:
        for other, other_plane, other_offset in walls[1]:
            along = dot(plane, other_plane)
            if abs(along) < 0.9:
                continue
            if abs(offset - (other_offset if along > 0 else -other_offset)) > half:
                continue
            if sum((point[k] - other[k]) ** 2 for k in range(3)) <= reach * reach:
                return True
    return False


def first_triangle(grid, triangles, origin, direction, skip, limit):
    """광선이 limit 안에서 처음 닿는 (거리, 삼각형 번호). 안 닿으면 (None, None)."""
    best, which = None, None
    for found, cell_end in grid.walk(origin, direction):
        for index in found:
            if triangles[index][3] == skip:
                continue
            t = ray_triangle(triangles[index], origin, direction)
            if t is not None and t < limit and (best is None or t < best):
                best, which = t, index
        if (best is not None and best <= cell_end + 1e-9) or cell_end > limit:
            break
    return best, which


def wall_hole(grid, triangles, origin, normal, direction, skip, size, end=None,
              far_margin=0.0, axes=12):
    """
    (3.8) small_hole 을 벽 면 안에서 다시 본다 - 광선 둘레 두 축만 보면 size 보다 좁은 긴 틈
    (PCB 가장자리와 벽 사이 등) 을 비스듬히 지나는 광선도 구멍으로 보인다. 옮긴 평행 광선을
    막은 삼각형의 면 (구멍이 난 벽) 안에서 axes 축으로 size 의 반만큼 옮긴 평행 광선을 쏴, 한
    축이라도 양쪽이 다 뚫렸으면 긴 틈이라 구멍이 아니다 (볼트 · Venting 구멍만 True).
    """
    if not small_hole(grid, triangles, origin, normal, direction, skip, size, end=end,
                      far_margin=far_margin):
        return False
    half = 0.5 * size
    near = half + 1.0
    if end is None:
        end = exit_distance(grid, origin, direction) + 1.0
    back = end - far_margin
    reverse = tuple(-value for value in direction)
    first = unit(cross(normal, direction))
    if first is None:
        first, second = side_frame(normal)
    else:
        second = cross(direction, first)
    wall = None
    for axis in (first, second):
        for sign in (1.0, -1.0):
            start = tuple(origin[k] + back * direction[k] + sign * half * axis[k]
                          for k in range(3))
            _, index = first_triangle(grid, triangles, start, reverse, skip, back - near)
            if index is None:
                continue
            _, a, b, _ = triangles[index]
            plane = unit(cross(a, b))
            if plane is not None and abs(dot(plane, direction)) >= 0.1:
                wall = plane
                break
        if wall is not None:
            break
    if wall is None:
        return True
    u, v = side_frame(wall)
    for number in range(max(2, int(axes))):
        angle = math.pi * number / max(2, int(axes))
        axis = tuple(math.cos(angle) * u[k] + math.sin(angle) * v[k] for k in range(3))
        closed = False
        for sign in (1.0, -1.0):
            start = tuple(origin[k] + back * direction[k] + sign * half * axis[k]
                          for k in range(3))
            hit = first_hit(grid, triangles, start, reverse, skip, limit=back - near)
            if hit is not None and hit < back - near:
                closed = True
                break
        if not closed:
            return False
    return True


def narrow_pass(grid, triangles, origin, normal, direction, skip, width, end=None,
                far_margin=None, axes=4):
    """
    (3.9) 광선 (origin 에서 direction, end 까지) 이 **width (mm) 보다 좁은 틈** 을 지나는가 - FEM
    판 (중립면) 이 모서리에서 다 만나지 않아 남은 틈, 맞닿은 부품 사이. 광선 둘레 두 축으로 width
    만큼 옮긴 평행 광선을 끝 쪽에서 거꾸로 쏴 한 축의 양쪽이 다 막히면, 막은 삼각형 중 광선과 가장
    마주 선 면 (틈이 난 벽) 안에서 axes 축으로 다시 본다 - 한 축이라도 양쪽이 다 막히면 좁은 틈
    (비스듬히 지난 넓은 틈은 벽 면 안에서는 넓다). width 만큼 옮기므로 width 보다 좁은 틈은 틈 안
    어디를 지나도 좁은 틈, width 의 두 배보다 넓은 틈은 아니다.
    """
    if width <= 0.0:
        return False
    half = width
    near = half + 1.0
    if end is None:
        end = exit_distance(grid, origin, direction) + 1.0
        far_margin = 0.0 if far_margin is None else far_margin
    elif far_margin is None:
        far_margin = near
    back = end - far_margin
    if back - near <= 0.0:
        return False
    reverse = tuple(-value for value in direction)
    first = unit(cross(normal, direction))
    if first is None:
        first, second = side_frame(normal)
    else:
        second = cross(direction, first)

    def both_blocked(axis, walls=None):
        blocked = 0
        for sign in (1.0, -1.0):
            start = tuple(origin[k] + back * direction[k] + sign * half * axis[k]
                          for k in range(3))
            if walls is None:
                hit = first_hit(grid, triangles, start, reverse, skip, limit=back - near)
                if hit is None or hit >= back - near:
                    return False
            else:
                hit, index = first_triangle(grid, triangles, start, reverse, skip,
                                            back - near)
                if index is None:
                    return False
                walls.append((index, hit))
            blocked += 1
        return blocked == 2

    walls = []
    if not any([both_blocked(axis, walls) for axis in (first, second)]):
        return False
    best = None
    for index, _ in walls:
        _, a, b, _ = triangles[index]
        plane = unit(cross(a, b))
        if plane is not None and (best is None or abs(dot(plane, direction)) > best[0]):
            best = (abs(dot(plane, direction)), plane)
    if best is None:
        return True
    if best[0] < 0.1:
        # 막은 면이 광선과 나란하다 - 벽의 구멍이 아니라 두 판 사이 틈을 따라 가는 광선. (3.15) 는
        # 늘 넓은 틈으로 봤지만 (6mm 틈을 비스듬히 지나는 광선이 좁은 틈으로 잡히던 것) 그러면
        # 맞닿은 판 · 플랜지 사이 FEM 틈 (0.x mm) 으로 새는 광선도 바깥에 닿아 내부 공간이 바깥과
        # 합쳐졌다. (3.17) 막힌 자리마다 광선 위 점에서 벽 법선 양쪽으로 쏴 두 벽 사이를 잰다.
        return parallel_gap(grid, triangles, origin, direction, best[1], skip,
                            [back - hit for _, hit in walls if hit is not None],
                            near, back, width) is not None
    u, v = side_frame(best[1])
    count = max(2, int(axes))
    for number in range(count):
        angle = math.pi * number / count
        axis = tuple(math.cos(angle) * u[k] + math.sin(angle) * v[k] for k in range(3))
        if both_blocked(axis):
            return True
    return False


def parallel_gap(grid, triangles, origin, direction, plane, skip, stations, near, back, width):
    """
    (3.17) 광선 (origin 에서 direction) 이 나란한 두 벽 (법선 plane) 사이 width 보다 좁은 틈을
    지나는가: stations (origin 에서 거리) 마다 광선 위 점에서 plane 양쪽으로 쏴 두 벽 사이 거리를
    잰다. 가장 좁은 (틈 폭, 그 점) - width 보다 좁은 데가 없으면 None.
    """
    reverse = tuple(-value for value in plane)
    best = None
    for station in sorted(set(round(value, 3) for value in stations)):
        station = min(max(station, near), back)
        point = tuple(origin[k] + station * direction[k] for k in range(3))
        up = first_hit(grid, triangles, point, plane, skip, limit=width)
        if up is None or up >= width:
            continue
        down = first_hit(grid, triangles, point, reverse, skip, limit=width - up)
        if down is None or up + down >= width:
            continue
        if best is None or up + down < best[0]:
            best = (up + down, point)
    return best


#: 처음 광선 16 개 (면 좌표)
COARSE_DIRECTIONS = ring_directions(COARSE_RINGS)
#: 좁은 틈을 따라가는 방향: 면과 나란히 8 개 (면 좌표)
GAP_DIRECTIONS = ring_directions(((0.0, 8),))


def escape_direction(grid, triangles, origin, normal, skip, directions, width=0.0,
                     floor=1e-3):
    """
    면에서 우주가 보이는 방향 하나 (아무것에도 닿지 않고 모델 밖으로 나가는 광선, 그 틈이
    width 이상). (방향 또는 None, 좁은 틈으로만 빠져나간 광선이 있었나). directions 는
    공간 방향 - 면에서 floor (sin 고도) 보다 낮은 것은 건너뛴다.
    """
    narrow = False
    for direction in directions:
        if dot(direction, normal) <= floor:
            continue
        if any_hit(grid, triangles, origin, direction, skip):
            continue
        wide = wide_escape(grid, triangles, origin, normal, direction, skip, width,
                           floor)
        if wide is not None:
            return wide, narrow
        narrow = True
    return None, narrow


def any_view(pending, neighbours, grid, triangles, config, progress, floor, phase,
             targets=None, seeds=None):
    """
    우주가 보이는 방향이 **하나라도** 있는 면을 찾는다: 면마다 광선 16 개, 같은 창 나눠 쓰기,
    옆 면 방향 가까이 촘촘히. targets (기본: 모든 면) 만 찾고, seeds (이미 우주가 보이는 면 ->
    방향) 는 나눠 쓰기 · 촘촘히의 출발점으로만 쓴다. (우주가 보이는 면 -> 방향, 정보).
    """
    targets = set(pending) if targets is None else targets
    min_elevation = float(config.get("view_min_elevation", 0.5))
    scale = max(4, int(config.get("view_dense_azimuths", 36))) / 36.0
    dense = ring_directions([(elevation, max(1, int(round(count * scale)))
                              if elevation < 90.0 else 1)
                             for elevation, count in DENSE_RINGS
                             if elevation >= min_elevation]
                            or [(min_elevation, 36)])
    cone_angle = float(config.get("view_dense_cone", 45.0) or 0.0)
    cone = math.cos(math.radians(cone_angle)) if 0.0 < cone_angle < 180.0 else -2.0
    # 1. 면마다 광선 16 개. 시간이 view_coarse_seconds 를 넘으면 남은 면은 광선 5 개로 빠르게.
    coarse_limit = float(config.get("view_coarse_seconds", 900.0))
    quick = ring_directions(COARSE_RINGS[:2])
    hurried = 0
    escapes, how_found, narrow_seen = dict(seeds or {}), {}, set()
    started = time.time()
    order = [key for key in pending if key in targets and key not in escapes]
    for done, key in enumerate(order):
        origin, normal, turn, width = pending[key]
        if done % 2000 == 0 and done:
            spent = time.time() - started
            progress.note("처음 광선 %d 개: %d / %d 면, 남은 시간 약 %.0f 분"
                          % (len(COARSE_DIRECTIONS), done, len(order),
                             spent / done * (len(order) - done) / 60.0))
        rays = COARSE_DIRECTIONS
        if coarse_limit > 0 and time.time() - started > coarse_limit:
            rays = quick
            hurried += 1
        found, narrow = escape_direction(grid, triangles, origin, normal, key[0],
                                         turned(rays, normal, turn), width, floor)
        if narrow:
            narrow_seen.add(key)
        if found is not None:
            escapes[key] = found
            how_found[key] = "처음 광선 %d 개 중" % len(COARSE_DIRECTIONS)
    phase("처음 광선")

    # 2. 같은 창 나눠 쓰기: 우주가 보이는 면이 찾은 광선을 가까운 (view_share_radius 안) 아직
    #    못 찾은 면에서 쏴 본다 - 가까운 면은 같은 열린 곳 (창) 을 보기 쉽다. 위치가 다르면 창이
    #    보이는 방향도 조금 다르므로 (시차) 그 광선 위의 점들 (창이 있을 만한 곳: 마지막으로
    #    요소를 지난 거리까지) 을 겨눈 방향도 쏜다. 칸마다 방향이 서로 다른 광선 8 개까지만 둔다.
    share_radius = float(config.get("view_share_radius", 100.0))
    share_tries = int(config.get("view_share_tries", 16))
    distinct = math.cos(math.radians(10.0))
    reps, rep_cells, waiting, tried = [], {}, {}, {}

    def bucket(point):
        return tuple(int(math.floor(point[k] / share_radius)) for k in range(3))

    if share_radius > 0:
        for key in pending:
            if key in targets and key not in escapes:
                waiting.setdefault(bucket(pending[key][0]), []).append(key)

    def share(fresh):
        """fresh (새로 외부가 된 면) 의 광선을 가까운 면들에. 새로 외부가 된 면들을 돌려준다."""
        found_now = []
        if share_radius <= 0 or share_tries <= 0:
            return found_now
        changed = set()

        def add_rep(key):
            origin, direction = pending[key][0], escapes[key]
            cell = bucket(origin)
            members = rep_cells.setdefault(cell, [])
            if len(members) >= 8 or any(dot(direction, reps[number][1]) > distinct
                                        for number in members):
                return
            far = last_occupied(grid, origin, direction)
            points = [tuple(origin[k] + far * fraction * direction[k] for k in range(3))
                      for fraction in (1.0, 0.6, 0.3) if far * fraction > 1.0]
            members.append(len(reps))
            reps.append((origin, direction, points))
            changed.add(cell)

        for key in fresh:
            add_rep(key)
        while changed:
            progress.note("같은 창 나눠 쓰는 중: 외부 %d 면" % len(escapes))
            near_cells = set((cell[0] + dx, cell[1] + dy, cell[2] + dz)
                             for cell in changed for dx in (-1, 0, 1)
                             for dy in (-1, 0, 1) for dz in (-1, 0, 1))
            changed = set()
            for cell in near_cells:
                for key in waiting.get(cell, ()):
                    if key in escapes:
                        continue
                    done = tried.setdefault(key, set())
                    if len(done) >= share_tries:
                        continue
                    origin, normal, turn, width = pending[key]
                    choices = []
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            for dz in (-1, 0, 1):
                                for number in rep_cells.get(
                                        (cell[0] + dx, cell[1] + dy, cell[2] + dz), ()):
                                    if number not in done:
                                        offset = sub(reps[number][0], origin)
                                        choices.append((dot(offset, offset), number))
                    choices.sort()
                    for _, number in choices[:share_tries - len(done)]:
                        done.add(number)
                        directions = [reps[number][1]]
                        for point in reps[number][2]:
                            aim = unit(sub(point, origin))
                            if aim is not None:
                                directions.append(aim)
                        found, narrow = escape_direction(grid, triangles, origin, normal,
                                                         key[0], directions, width, floor)
                        if narrow:
                            narrow_seen.add(key)
                        if found is not None:
                            escapes[key] = found
                            how_found[key] = "가까운 면이 찾은 창으로"
                            found_now.append(key)
                            add_rep(key)
                            break
        return found_now

    # 3. 우주가 보이는 면 옆 (같은 쪽을 보고, 그 면 앞이나 같은 높이) 은 촘촘히 찾는다 -
    #    'ㄷ' 안쪽처럼 입구에서 안으로 아주 비스듬히 (0.5도 까지) 만 보이는 곳. 옆 면이 찾은
    #    방향 가까이부터 (view_dense_cone 도 안) - 같은 입구가 조금씩 다른 각으로 보인다.
    radius = float(config.get("view_grow_radius", 25.0))
    buckets = {}
    for key in targets:
        buckets.setdefault(tuple(int(math.floor(pending[key][0][k] / radius))
                                 for k in range(3)), []).append(key)

    def candidates(key):
        origin, normal = pending[key][0], pending[key][1]
        found = set()
        cell = tuple(int(math.floor(origin[k] / radius)) for k in range(3))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    found.update(buckets.get((cell[0] + dx, cell[1] + dy,
                                              cell[2] + dz), ()))
        for other in neighbours(key[0]):
            for other_side in (0, 1):
                if (other, other_side) in targets:
                    found.add((other, other_side))
        for other in found:
            if other == key or other in escapes or other not in targets:
                continue
            other_origin, other_normal = pending[other][0], pending[other][1]
            offset = sub(other_origin, origin)
            if dot(other_normal, normal) < 0.5 or dot(offset, normal) < -1.0 or \
                    dot(offset, offset) > radius * radius:
                continue
            yield other

    dense_tested = set()
    budget = float(config.get("view_dense_seconds", 300.0))
    dense_spent = [0.0]
    stopped = [0]

    def grow(fresh):
        """fresh 옆을 촘촘히. 새로 외부가 된 면들을 돌려준다."""
        found_now, queue = [], list(fresh)
        started_here = time.time()
        while queue:
            if budget > 0 and dense_spent[0] + time.time() - started_here > budget:
                stopped[0] = len(queue)
                break
            progress.note("촘촘히 찾는 중: %d 면 시험, 외부 %d 면" % (len(dense_tested),
                                                              len(escapes)))
            key = queue.pop()
            seen = escapes[key]
            for other in candidates(key):
                if other in dense_tested or other in escapes:
                    continue
                dense_tested.add(other)
                origin, normal, turn, width = pending[other]
                # 옆 면이 찾은 방향부터, 그 방향에 가까운 순서로
                ordered = sorted(((dot(direction, seen), direction)
                                  for direction in turned(dense, normal, turn)),
                                 reverse=True)
                tries = [seen] + [direction for closeness, direction in ordered
                                  if closeness >= cone]
                found, narrow = escape_direction(grid, triangles, origin, normal,
                                                 other[0], tries, width, floor)
                if narrow:
                    narrow_seen.add(other)
                if found is not None:
                    escapes[other] = found
                    how_found[other] = "우주가 보이는 면 옆이라 촘촘히 찾음"
                    queue.append(other)
                    found_now.append(other)
        dense_spent[0] += time.time() - started_here
        return found_now

    # 나눠 쓰기와 촘촘히를 번갈아 - 한쪽이 새로 찾은 면이 다른 쪽의 출발점이 된다. seeds 는
    # 찾을 면 가까이 있는 것만 출발점으로.
    fresh = list(escapes)
    if seeds:
        near = set(bucket(pending[key][0]) for key in targets) if share_radius > 0 \
            else set()
        near = set((cell[0] + dx, cell[1] + dy, cell[2] + dz) for cell in near
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1))
        fresh = [key for key in fresh if key not in seeds
                 or bucket(pending[key][0]) in near]
    by_share, by_dense = 0, 0
    for round_number in range(4):
        shared_now = share(fresh)
        by_share += len(shared_now)
        # 처음에는 처음 광선으로 찾은 면 옆도, 그 뒤로는 새로 나눠 받은 면 옆만 (촘촘히 찾은 면
        # 옆은 grow 가 이미 이어서 봄)
        grown_now = grow(fresh + shared_now if round_number == 0 else shared_now)
        by_dense += len(grown_now)
        fresh = grown_now
        if not fresh or stopped[0]:
            break
    stopped = stopped[0]
    phase("나눠 쓰기 · 촘촘히")
    info = {"how_found": how_found, "narrow_seen": narrow_seen, "tried": tried,
            "dense_tested": dense_tested, "shared": by_share, "grown": by_dense,
            "stopped": stopped, "hurried": hurried}
    return escapes, info


def any_view_text(key, entry, found, info, min_elevation):
    """any_view 판정 이유 (explain_elements)."""
    if found is not None:
        return "고도 %.1f도 방향으로 우주가 보임 (%s)" % (
            math.degrees(math.asin(max(-1.0, min(1.0, dot(found, entry[1]))))),
            info["how_found"][key])
    text = "광선 %d 개 모두 막힘" % len(COARSE_DIRECTIONS)
    tried = info["tried"].get(key)
    if tried:
        text += ", 가까운 면이 찾은 창 %d 개도 막힘" % len(tried)
    if key in info["dense_tested"]:
        text += ", 옆 면이 찾은 방향 가까이 촘촘히 (고도 %.1f도 까지) 도 막힘" % min_elevation
    elif not tried:
        text += " (가까이에 우주가 보이는 면이 없음)"
    if key in info["narrow_seen"]:
        text += ", %.1fmm 보다 좁은 틈으로만 빠져나가는 광선이 있음 (view_min_opening)" \
            % entry[3]
    return text


def shell_area(shell):
    """2D 요소 넓이 (꼭짓점으로)."""
    corners = shell["corners"]
    total = 0.0
    for k in range(1, len(corners) - 1):
        normal = cross(sub(corners[k], corners[0]), sub(corners[k + 1], corners[0]))
        total += 0.5 * math.sqrt(dot(normal, normal))
    return total


class Wedges(object):
    """
    변을 같이 쓰는 요소들의 면 중 **같은 공기 쪽**인 것 (쐐기): 변 둘레로 요소를 각도 순으로
    늘어놓으면 이웃한 두 요소 사이가 공기 한 덩어리다 - 그 쪽을 보는 두 면이 이어진다. 'ㄷ'
    모서리 안쪽끼리, 판 위에 벽이 붙은 T 자에서는 벽 양쪽이 따로. 변이 하나뿐인 요소 (판
    가장자리 · 구멍 둘레) 는 잇지 않는다 (구멍은 칸으로 가린다).
    """

    def __init__(self, shells):
        self.shells = shells
        self.edges = {}
        for index, shell in enumerate(shells):
            corners = shell["corners"]
            for k in range(len(corners)):
                a, b = corners[k], corners[(k + 1) % len(corners)]
                key = (point_key(a), point_key(b))
                key = key if key[0] <= key[1] else (key[1], key[0])
                self.edges.setdefault(key, []).append((index, a, b))
        self.cache = {}

    def edge_links(self, key):
        """변 key 의 쐐기들: [(면, 면, 변 가운데, 쐐기 이등분 방향, 쐐기 각)]."""
        if key in self.cache:
            return self.cache[key]
        found = []
        members = self.edges.get(key, ())
        axis = unit(sub(members[0][2], members[0][1])) if len(members) > 1 else None
        if axis is not None:
            a, b = members[0][1], members[0][2]
            middle = tuple(0.5 * (a[k] + b[k]) for k in range(3))
            entries = []
            for index, _, _ in members:
                away = sub(self.shells[index]["centroid"], middle)
                along = dot(away, axis)
                away = unit(tuple(away[k] - along * axis[k] for k in range(3)))
                if away is not None and all(index != other for other, _ in entries):
                    entries.append((index, away))
            if len(entries) > 1:
                x_axis = entries[0][1]
                y_axis = cross(axis, x_axis)
                ordered = sorted((math.atan2(dot(away, y_axis), dot(away, x_axis))
                                  % (2.0 * math.pi), index, away)
                                 for index, away in entries)
                for position, (angle, index, away) in enumerate(ordered):
                    next_angle, other, other_away = ordered[(position + 1) % len(ordered)]
                    span = (next_angle - angle) % (2.0 * math.pi)
                    # index 의 각이 커지는 쪽 면, other 의 각이 작아지는 쪽 면
                    side = 0 if dot(self.shells[index]["normal"], cross(axis, away)) > 0 \
                        else 1
                    other_side = 1 if dot(self.shells[other]["normal"],
                                          cross(axis, other_away)) > 0 else 0
                    half = angle + 0.5 * span
                    bisector = tuple(math.cos(half) * x_axis[k] + math.sin(half) * y_axis[k]
                                     for k in range(3))
                    found.append(((index, side), (other, other_side), middle, bisector, span))
        self.cache[key] = found
        return found

    def links(self, key):
        """면 key (요소, 쪽) 와 같은 공기 쪽인 이웃 면: [(이웃 면, 변 가운데, 이등분, 각)]."""
        corners = self.shells[key[0]]["corners"]
        result = []
        for k in range(len(corners)):
            edge = (point_key(corners[k]), point_key(corners[(k + 1) % len(corners)]))
            edge = edge if edge[0] <= edge[1] else (edge[1], edge[0])
            for one, two, middle, bisector, span in self.edge_links(edge):
                if one == key:
                    result.append((two, middle, bisector, span))
                elif two == key:
                    result.append((one, middle, bisector, span))
        return result


def clear_between(grid, triangles, start, end, skips):
    """start 에서 end 까지 (선분) 요소에 막히지 않는가. skips 의 요소는 보지 않는다."""
    direction = sub(end, start)
    length = math.sqrt(dot(direction, direction))
    if length < 1e-9:
        return True
    direction = tuple(value / length for value in direction)
    for found, cell_end in grid.walk(start, direction):
        for index in found:
            tri = triangles[index]
            if tri[3] in skips:
                continue
            t = ray_triangle(tri, start, direction)
            if t is not None and t < length:
                return False
        if cell_end > length:
            break
    return True


#: 코사인 가중 반구 광선 - 앞의 몇 개만으로도 반구 전체에 흩어진다
GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))
#: 면마다 처음 쏘는 광선 수 (여기서 둘 이상 빠져나가면 더 쏘지 않고 외부)
FIRST_RAYS = 8


def radical_inverse(number):
    """0, 1, 2, ... 를 0~1 에 고르게 흩는 순서 (van der Corput, 2 진)."""
    value, scale = 0.0, 0.5
    while number:
        if number & 1:
            value += scale
        number >>= 1
        scale *= 0.5
    return value


def hemisphere(count):
    """
    면 위 반구의 광선 방향 count 개 (면 좌표: x, y 는 면 안, z 는 법선). 코사인 가중 (Malley):
    원판 위에 고르게 (Vogel 나선) 찍은 점을 반구로 올린다. 그래서 빠져나간 광선의 비율이 곧
    그 면이 우주를 보는 View Factor 다. 쏘는 순서는 앞의 몇 개만으로도 반구 전체에 흩어지게.
    """
    points = []
    for index in range(count):
        radius = math.sqrt((index + 0.5) / count)
        angle = index * GOLDEN_ANGLE
        points.append((radius * math.cos(angle), radius * math.sin(angle),
                       math.sqrt(max(0.0, 1.0 - radius * radius))))
    order = sorted(range(count), key=radical_inverse)
    return [points[index] for index in order]


def full_rays(config):
    return max(FIRST_RAYS, int(config.get("view_rays", 32)))


def view_fractions(pending, partners, grid, triangles, config, progress, refine=None,
                   always=()):
    """
    면마다 우주로 가는 비율 (View Factor to space) 을 광선으로 잰다 - 코사인 가중 반구 광선이
    빠져나간 비율이 곧 그 값. 면마다 FIRST_RAYS 개를 쏘고, 둘 이상 빠져나가면 (분명히 외부)
    그만. 우주가 보이는 곳 가까이 (자기나 같은 쪽 이웃 면의 광선이 빠져나간 곳) 는 view_rays
    개까지 더 쏜다 - 새로 빠져나간 면의 이웃도 차례로. 좁은 틈 (view_min_opening 보다 좁은)
    으로 빠져나간 광선은 세지 않는다. 더 쏘기는 refine (None 이면 전부) 에 든 면만, always
    에 든 면은 처음부터 view_rays 개.
    (3.2) small_hole_size 보다 작은 구멍 (볼트 · Venting 구멍) 으로만 빠진 광선도 세지 않는다 -
    작은 구멍으로 안쪽이 보여도 닫힌 공간.
    돌려주기: ({면: [빠져나감, 쏨, 첫 방향, 좁은 틈 광선 수, 작은 구멍 광선 수]}, 더 쏜 면 수,
    멈춰서 못 쏜 면 수, cast - cast(면, 광선 수) 로 나중에 더 쏜다)
    """
    total = full_rays(config)
    directions = hemisphere(total)
    floor = 1e-3
    hole = max(0.0, float(config.get("small_hole_size", 15.0) or 0.0))
    samples = {}

    def cast(key, upto):
        origin, normal, turn, width = pending[key]
        entry = samples.setdefault(key, [0, 0, None, 0, 0])
        for direction in turned(directions[entry[1]:upto], normal, turn):
            entry[1] += 1
            if dot(direction, normal) <= floor or \
                    any_hit(grid, triangles, origin, direction, key[0]):
                continue
            wide = wide_escape(grid, triangles, origin, normal, direction, key[0],
                               width, floor)
            if wide is None:
                entry[3] += 1
                continue
            if small_hole(grid, triangles, origin, normal, wide, key[0], hole):
                entry[4] += 1
                continue
            entry[0] += 1
            if entry[2] is None:
                entry[2] = wide
        return entry

    started = time.time()
    for done, key in enumerate(pending):
        if done % 2000 == 0 and done:
            spent = time.time() - started
            progress.note("우주로 가는 비율 (광선 %d 개): %d / %d 면, 남은 시간 약 %.0f 분"
                          % (FIRST_RAYS, done, len(pending),
                             spent / done * (len(pending) - done) / 60.0))
        cast(key, total if key in always else FIRST_RAYS)
    # 우주가 보이는 곳 가까이는 더 쏜다 (분명히 외부인 면은 빼고)
    queue = []
    for key, entry in samples.items():
        if refine is not None and key not in refine:
            continue
        if entry[0] == 1:
            queue.append(key)
        if entry[0]:
            queue.extend(other for other in partners(key)
                         if samples[other][1] < total and samples[other][0] < 2)
    refined, stopped = 0, 0
    budget = float(config.get("view_dense_seconds", 300.0))
    started = time.time()
    while queue:
        if budget > 0 and time.time() - started > budget:
            stopped = len(set(key for key in queue if samples[key][1] < total))
            break
        key = queue.pop()
        entry = samples[key]
        if entry[1] >= total:
            continue
        progress.note("우주가 보이는 곳 가까이 광선 %d 개까지: %d 면" % (total, refined))
        before = entry[0]
        cast(key, total)
        refined += 1
        if entry[0] and not before:
            queue.extend(other for other in partners(key)
                         if samples[other][1] < total and samples[other][0] < 2)
    return samples, refined, stopped, cast


def leak_text(spots):
    """(3.17) 바깥으로 샌 곳들: '(x, y, z) 틈 약 0.5mm (A | B) 0.9%'."""
    return ", ".join("(%.0f, %.0f, %.0f) %s%s %.1f%%" % (tuple(point) + (
        "틈 약 %.1fmm" % width if width is not None else "틈 폭 모름",
        " (%s)" % " | ".join(name[-32:] for name in names[:2]) if names else "",
        100.0 * share)) for point, share, width, names in spots)


#: (3.20) 설계 형상 삼각형의 주인 - 광선 · 칸에서 FEM 요소가 아님 (막개 -2 와 따로)
DESIGN_OWNER = -3


def design_pieces(triangles):
    """
    (3.22) 설계 삼각형을 모서리로 이어진 덩어리 (바디 - 같은 부품 안에서 맞붙은 바디는 하나로)
    로 나눈다. [(부품, [삼각형 번호], 닫힘, 열린 모서리 비율)]. 닫힘 = 모서리마다 삼각형이 짝수 개
    (한 바디면 둘, 맞붙은 바디면 넷) - 속을 메울 수 있다. 열린 모서리 (삼각형 하나) 가 많으면
    시트 바디 (두께 없는 면).
    """
    by_part = {}
    for number, tri in enumerate(triangles):
        by_part.setdefault(tri[3], []).append(number)
    found = []
    # 부품마다 따로 (모서리 표는 그 부품 것만 - 큰 어셈블리에서 메모리를 아낀다)
    for part, numbers in by_part.items():
        edges = {}
        for local, number in enumerate(numbers):
            a, e1, e2, _ = triangles[number]
            corners = [point_key(a), point_key(tuple(a[k] + e1[k] for k in range(3))),
                       point_key(tuple(a[k] + e2[k] for k in range(3)))]
            for side in range(3):
                key = (corners[side], corners[(side + 1) % 3])
                if key[1] < key[0]:
                    key = (key[1], key[0])
                edges.setdefault(key, []).append(local)
        parent = list(range(len(numbers)))

        def root(item):
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        for members in edges.values():
            first = root(members[0])
            for other in members[1:]:
                top = root(other)
                if top != first:
                    parent[top] = first
        groups, total, odd = {}, {}, {}
        for local in range(len(numbers)):
            groups.setdefault(root(local), []).append(numbers[local])
        for members in edges.values():
            top = root(members[0])
            total[top] = total.get(top, 0) + 1
            if len(members) % 2:
                odd[top] = odd.get(top, 0) + 1
        edges = None
        for top, members in groups.items():
            found.append((part, members, not odd.get(top),
                          odd.get(top, 0) / float(max(1, total.get(top, 0)))))
    return found


#: 열린 모서리가 이 비율 이상인 열린 덩어리는 시트 바디 - 요소 면 자리 찾기에서 뺀다
SHEET_EDGE_SHARE = 0.1


def outward_flips(triangles, grid, bodies, samples=7):
    """
    (0.9.6) 닫힌 설계 바디의 삼각형 중 **안쪽을 보는 것** 의 번호들 - 삼각형 방향 (꼭짓점 순서) 을
    믿지 않고 형상으로 본다. 요소 면이 제 재료를 나와 다른 부품에 드는지 (맞닿음) 는 삼각형 방향
    으로 가리므로, 방향이 뒤집힌 면이 있는 바디는 재료 속과 밖이 바뀐다 (돌려 놓인 부품에서 면
    법선으로 맞춘 방향이 어긋나던 것).
    1. 모서리로 이어진 삼각형끼리 방향을 맞춘다 - 두 삼각형이 같이 쓰는 모서리는 서로 반대로 돌아야
       한 겉면 (모서리에 삼각형이 둘인 곳만 따라간다. 맞붙은 바디의 모서리 - 넷 - 는 건너지 않음).
    2. 그렇게 이어진 무리마다 넓은 삼각형 samples 개에서 광선을 쏴 어느 쪽이 바깥인지 - 삼각형 바로
       앞 (법선 쪽) 에서 쏜 광선이 그 부품의 겉면을 짝수 번 지나면 바깥, 홀수 번이면 재료 속. 같은
       부품의 다른 바디와 맞붙은 면 (같은 자리에 삼각형이 또 있음) 은 겉면이 아니라 보지 않는다.
    bodies = [(부품, [삼각형 번호])] (닫힌 바디만, 부품의 모든 바디가 닫힌 것만).
    (뒤집을 번호 set, 통째로 뒤집은 바디 수, 일부만 뒤집은 바디 수)
    """
    part_of = {}
    for part, members in bodies:
        for number in members:
            part_of[number] = part
    reach = {}
    for part, members in bodies:
        low, high = reach.setdefault(part, ([1e30] * 3, [-1e30] * 3))
        for number in members:
            a, e1, e2, _ = triangles[number]
            for point in (a, tuple(a[k] + e1[k] for k in range(3)),
                          tuple(a[k] + e2[k] for k in range(3))):
                for k in range(3):
                    if point[k] < low[k]:
                        low[k] = point[k]
                    if point[k] > high[k]:
                        high[k] = point[k]

    def looks_in(number, tilt):
        """삼각형이 안쪽을 보는가 - True / False, 맞붙은 면 · 넓이 없는 삼각형은 None."""
        a, e1, e2, _ = triangles[number]
        normal = unit(cross(e1, e2))
        if normal is None:
            return None
        part = part_of[number]
        low, high = reach[part]
        span = math.sqrt(sum((high[k] - low[k]) ** 2 for k in range(3))) + 1.0
        u, v = side_frame(normal)
        direction = unit(tuple(normal[k] + tilt[0] * u[k] + tilt[1] * v[k] for k in range(3)))
        center = tuple(a[k] + (e1[k] + e2[k]) / 3.0 for k in range(3))
        back = 1e-3
        origin = tuple(center[k] - back * direction[k] for k in range(3))
        crossings = 0
        for t, index in segment_hits(grid, triangles, origin, direction, span):
            if index == number or part_of.get(index) != part:
                continue
            if abs(t - back) < 5e-4:
                return None             # 같은 자리에 그 부품의 다른 삼각형 - 맞붙은 면
            if t > back:
                crossings += 1
        return crossings % 2 == 1

    tilts = ((0.213, 0.117), (-0.171, 0.093), (0.067, -0.229))
    flips, whole, partial = set(), 0, 0
    for part, members in bodies:
        # 1. 모서리 -> [(삼각형, 도는 방향)]
        edges, areas = {}, {}
        for number in members:
            a, e1, e2, _ = triangles[number]
            normal = cross(e1, e2)
            areas[number] = dot(normal, normal)
            corners = [point_key(a), point_key(tuple(a[k] + e1[k] for k in range(3))),
                       point_key(tuple(a[k] + e2[k] for k in range(3)))]
            for side in range(3):
                first, second = corners[side], corners[(side + 1) % 3]
                if first == second:
                    continue
                key, way = ((first, second), 1) if first < second else ((second, first), -1)
                edges.setdefault(key, []).append((number, way))
        beside = {}
        for found in edges.values():
            if len(found) != 2 or found[0][0] == found[1][0]:
                continue
            (first, way), (second, other_way) = found
            differs = 1 if way == other_way else 0      # 같은 쪽으로 돌면 한쪽이 뒤집힌 것
            beside.setdefault(first, []).append((second, differs))
            beside.setdefault(second, []).append((first, differs))
        edges = None
        turned, changed = {}, 0
        for seed in members:
            if seed in turned:
                continue
            turned[seed] = 0
            group, stack = [seed], [seed]
            while stack:
                here = stack.pop()
                for other, differs in beside.get(here, ()):
                    if other not in turned:
                        turned[other] = turned[here] ^ differs
                        group.append(other)
                        stack.append(other)
            # 2. 이 무리의 방향 (turned 0 인 쪽) 이 안쪽을 보는가 - 넓은 삼각형들로
            votes = [0, 0]
            for number in sorted(group, key=lambda item: (-areas[item], item))[:samples]:
                seen = [found for found in (looks_in(number, tilt) for tilt in tilts)
                        if found is not None]
                if not seen:
                    continue
                inward = (sum(seen) * 2 > len(seen)) ^ bool(turned[number])
                votes[1 if inward else 0] += 1
            if not votes[0] and not votes[1]:
                continue                # 모두 맞붙은 면 - 그대로
            wrong = 0 if votes[1] > votes[0] else 1
            for number in group:
                if turned[number] == wrong:
                    flips.add(number)
                    changed += 1
        if changed == len(members):
            whole += 1
        elif changed:
            partial += 1
    return flips, whole, partial


def solid_filler(triangles, pieces=None):
    """
    (3.20) 설계 바디 속을 칸에서 막는 함수 (Voxels(fill=...)). 바디마다 칸 기둥 (x, y) 가운데의
    세로선이 그 바디 삼각형과 만나는 높이들을 짝지어 (닫힌 바디의 들어감 · 나감) 그 사이 칸을
    막는다 - 겉면만 그으면 두꺼운 바디 속이 닫힌 '공기 덩어리' 로 남는다. 기둥은 칸 가운데에서
    살짝 비켜 삼각형 모서리 위를 지나 두 번 세지 않게. triangles = [(꼭짓점, 변, 변, 부품)].
    (3.22) 닫혔는지는 부품이 아니라 바디 (design_pieces) 마다 - 예전에는 부품 안 바디끼리 맞붙은
    모서리 (삼각형 넷) 나 시트 바디 하나 때문에 그 부품 전체를 메우지 않았다.
    """
    by_part = {}
    for _, members, closed, _ in (pieces if pieces is not None else design_pieces(triangles)):
        if closed:
            by_part[members[0]] = [triangles[number] for number in members]

    def fill(voxels):
        size, low = voxels.size, voxels.low
        nx, ny, nz = voxels.n
        nxy = nx * ny
        blocked = voxels.blocked
        shift_x, shift_y = 0.0137 * size, 0.0291 * size
        filled = 0
        for tris in by_part.values():
            columns = {}
            for (ax, ay, az), (ux, uy, uz), (vx, vy, vz), _ in tris:
                det = ux * vy - uy * vx
                if abs(det) < 1e-12:
                    continue                # 세로로 선 삼각형 - 세로선과 만나지 않음
                xs, ys = (ax, ax + ux, ax + vx), (ay, ay + uy, ay + vy)
                i0 = max(0, int(math.ceil((min(xs) - low[0] - shift_x) / size - 0.5)))
                i1 = min(nx - 1, int(math.floor((max(xs) - low[0] - shift_x) / size - 0.5)))
                j0 = max(0, int(math.ceil((min(ys) - low[1] - shift_y) / size - 0.5)))
                j1 = min(ny - 1, int(math.floor((max(ys) - low[1] - shift_y) / size - 0.5)))
                for i in range(i0, i1 + 1):
                    dx = low[0] + (i + 0.5) * size + shift_x - ax
                    for j in range(j0, j1 + 1):
                        dy = low[1] + (j + 0.5) * size + shift_y - ay
                        s = (dx * vy - dy * vx) / det
                        t = (ux * dy - uy * dx) / det
                        if s < 0.0 or t < 0.0 or s + t > 1.0:
                            continue
                        columns.setdefault((i, j), []).append(az + s * uz + t * vz)
            for (i, j), heights in columns.items():
                heights.sort()
                base = i + nx * j
                for bottom, top in zip(heights[0::2], heights[1::2]):
                    k0 = max(0, int(math.ceil((bottom - low[2]) / size - 0.5)))
                    k1 = min(nz - 1, int(math.floor((top - low[2]) / size - 0.5)))
                    for k in range(k0, k1 + 1):
                        index = base + nxy * k
                        if not blocked[index]:
                            blocked[index] = 1
                            filled += 1
        voxels.filled = filled
    return fill


def segment_hits(grid, triangles, origin, direction, limit):
    """(3.20) 광선이 limit 안에서 만나는 삼각형 모두 [(거리, 번호)] - 가까운 순."""
    found, tested = [], set()
    ox, oy, oz = origin
    dx, dy, dz = direction
    for indices, cell_end in grid.walk(origin, direction):
        for index in indices:
            if index in tested:
                continue
            tested.add(index)
            (vx, vy, vz), (ax, ay, az), (bx, by, bz), _ = triangles[index]
            px, py, pz = dy * bz - dz * by, dz * bx - dx * bz, dx * by - dy * bx
            det = ax * px + ay * py + az * pz
            if -1e-14 < det < 1e-14:
                continue
            inverse = 1.0 / det
            sx, sy, sz = ox - vx, oy - vy, oz - vz
            u = (sx * px + sy * py + sz * pz) * inverse
            if u < -1e-9 or u > 1.0 + 1e-9:
                continue
            qx, qy, qz = sy * az - sz * ay, sz * ax - sx * az, sx * ay - sy * ax
            v = (dx * qx + dy * qy + dz * qz) * inverse
            if v < -1e-9 or u + v > 1.0 + 1e-9:
                continue
            t = (bx * qx + by * qy + bz * qz) * inverse
            if 0.0 <= t <= limit:
                found.append((t, index))
        if cell_end > limit:
            break
    found.sort()
    return found


def design_launch(grid, triangles, normals, origin, normal, back, limit, touch, own=(),
                  report=None, lead=None, deep=0.0):
    """
    (3.20) 요소 면에서 설계 형상의 공기로. origin (요소 가운데) 에서 normal 로, 면 뒤 back 부터
    limit 까지 설계 삼각형과 만나는 곳 (부품, 들어감 / 나감 - 바깥 법선으로) 을 차례로 보며 면
    앞에서 처음 나오는 공기 구간을 찾는다 - 중립면 요소는 두께 반을, 안쪽 면 요소의 바깥 쪽은
    두께를 지나 그 너머 공기.
      ("air", 면에서 거리, 그 앞 공기 길이 (끝이 없으면 None), 지난 부품들, None)
      ("touch", 거리, 든 부품, 지난 부품들, 그 부품을 나오는 거리 (모르면 None)) - 재료를
        나오자마자 (touch mm 안) 다른 부품에 듦
        (3.21) 둘을 겹쳐 지나는 바디 (구멍 없이 그린 볼트 몸통 등) 속이어도 - 나온 재료 바로 밑의
        다른 부품에 들면 맞닿음 (그 너머 공기까지 재료 여럿을 지나 보지 않음)
      (None, limit, None, 지난 부품들, None) - limit 안에 공기가 없음 (설계 재료 속)
    (3.22) 맞닿은 부품을 나오는 거리 - FEM 에서 그 부품 요소가 그 재료 속 (안쪽 면 · 중립면) 에
    있는지 보는 데 쓴다.
    (3.27) own = 요소의 제 부품 (번호들) - 제 부품의 다른 바디 (맞붙은 판 · 벽) 에 드는 것은 맞닿음이
    아니라 제 재료가 이어진 것.
    (0.9.11) deep: 요소가 **다른 부품 재료 속** 에서 시작해 공기로 나오면, 면 뒤 deep 까지 물러나 다시
    본다 - 제 부품을 나오자마자 그 재료에 들면 맞닿음 (FEM 판이 제 3D 부품에서 back 보다 더 벗어나
    맞닿은 상대 재료 속에 놓인 곳).
    """
    result = _design_launch(grid, triangles, normals, origin, normal, back, limit, touch, own,
                            report, lead)
    if deep > back and own and result[0] == "air":
        probe = {}
        _design_launch(grid, triangles, normals, origin, normal, 0.0, limit, touch, own,
                       probe, None)
        started = probe.get("started") or set()
        if started and not (started & set(own)):
            again = _design_launch(grid, triangles, normals, origin, normal, deep, limit, touch,
                                   own, None, None)
            if again[0] == "touch":
                if report is not None:
                    report["deep"] = True
                return again
    return result


def _design_launch(grid, triangles, normals, origin, normal, back, limit, touch, own=(),
                   report=None, lead=None):
    start = tuple(origin[k] - back * normal[k] for k in range(3))

    def collect(reach):
        found = []
        for t, index in segment_hits(grid, triangles, start, normal, back + reach):
            along = dot(normals[index], normal)
            if abs(along) < 1e-9:
                continue
            found.append((t - back, triangles[index][3], along > 0.0))
        # 같은 거리면 나감 먼저 (두 부품이 맞닿은 면 - 나갔다 바로 듦)
        found.sort(key=lambda event: (round(event[0], 6), not event[2]))
        return found

    events = collect(limit)

    def leaves(part, distance):
        # 맞닿은 부품을 나오는 곳이 찾을 거리 밖이면 (두꺼운 벽 속을 따라) 네 배까지 더 본다
        found = part_leaves(events, part, distance)
        if found is None:
            found = part_leaves(collect(4.0 * limit), part, distance)
        return found
    first = {}
    for _, part, exiting in events:
        first.setdefault(part, exiting)
    inside = set(part for part, exiting in first.items() if exiting)
    started = set(inside)
    if report is not None:
        report["started"] = started
    crossed = []
    previous, exited, left, exited_from = -back, None, None, None
    for distance, part, exiting in events:
        if not inside:
            low = max(previous, 0.0)
            length = distance - low
            if lead and exited is None and not exiting and part in lead[1] and \
                    distance <= lead[0]:
                # (0.9.10) lead = (거리, 제 부품들): 요소가 제 3D 부품 겉면 **밖** 에 놓인 메시 (FEM 을
                # 다른 두께 · 다른 판으로 만든 것) - 제 부품에 들 때까지의 공기는 건너뛴다
                if report is not None and distance > touch:
                    report["lead"] = distance
                inside.add(part)
                previous = distance
                continue
            if length > touch:
                lift = min(0.5 * length, 1.0)
                return "air", low + lift, length - lift, crossed, None
            if not exiting and exited is not None and part not in own and (
                    distance >= -1e-9 or (exited_from in own and distance - exited <= touch)):
                # 재료를 나오자마자 (touch 안) 다른 부품에 듦 - 두 부품이 맞닿은 곳. 나온 데가
                # 없이 면 바로 앞에서 드는 것은 면이 그 부품 겉면 위에 있는 것 (안쪽 면 메시의
                # 바깥 쪽) - 그 부품을 지나 너머 공기로.
                # (0.9.11) 면 뒤에서라도 **제 부품** 을 나오자마자 다른 부품에 들면 맞닿음 - FEM 판이
                # 제 3D 부품 겉면에서 조금 벗어나 맞닿은 상대 재료 속에 놓인 곳 (Base_Plate 중립면
                # 요소가 Interface 3D 판 속 0.2mm) - 예전에는 상대 판을 지나 그 밑 공기로 갔다
                if report is not None and distance < -1e-9:
                    report["behind"] = True
                return ("touch", max(exited, 0.0), part, crossed, leaves(part, distance))
        elif (not exiting and left is not None and part not in started and part not in own
              and distance >= -1e-9 and distance - max(left, 0.0) <= touch):
            # (3.21) 아직 겹친 바디 속이지만 방금 나온 재료 바로 밑에서 다른 부품에 듦 - 맞닿음
            return ("touch", max(left, 0.0), part, crossed, leaves(part, distance))
        elif (not exiting and left is None and part not in started and part not in own
              and inside & (started | set(own))):
            # (0.9.14) 제 재료 (면 뒤에서 시작한 재료) 속에서 다른 부품에 들고 곧 (touch · 1mm 안) 제
            # 재료를 나옴 - 두 부품이 3D 에서 조금 겹친 맞닿음 (Base_Plate 바닥이 Interface 판에 0.2mm
            # 묻힘). 예전에는 겹친 상대 판을 지나 그 너머 공기로 갔다
            mine = inside & (started | set(own))
            leave = None
            for later, owner, out in events:
                if later >= distance and out and owner in mine:
                    leave = later
                    break
            if leave is not None and leave >= -1e-9 and leave - distance <= max(touch, 1.0):
                if report is not None:
                    report["overlap"] = True
                return ("touch", max(leave, 0.0), part, crossed, leaves(part, distance))
        if exiting:
            inside.discard(part)
            left = distance
            if not inside:
                exited, exited_from = distance, part
            if part not in crossed and distance > 0.2:
                crossed.append(part)          # 면 앞에서 실제로 지난 재료
        else:
            inside.add(part)
        previous = distance
    if not inside:
        return "air", max(previous, 0.0) + 1.0, None, crossed, None
    return None, limit, None, crossed, None


def fastener_seat(grid, triangles, normals, origin, normal, back, limit, own, fasteners):
    """
    (0.9.9) 요소 면 앞의 볼트 · 와셔가 **다른 구조물의 구멍 속** 인가 - 그 구조물 부품 번호, 아니면
    None. 볼트 머리 · 와셔가 덮은 면 (둘레가 공기 · 제 부품의 자리파기) 은 그룹에 남기지만, 맞닿은
    상대 구조물의 볼트 구멍 자리 (볼트 몸통이 그 구멍을 메움) 는 구조물끼리 맞닿은 곳이다 - 볼트를
    따라 건너편 공기까지 가면 그 면이 건너편 공간 (하우징 안) 에 들어간다.
    면을 나와 볼트 속에 든 자리에서 옆 (면과 나란히) 여섯 방향으로 쏴, 볼트를 나오자마자 (1mm 안)
    다른 구조물 재료에 드는 방향이 반 이상이면 그 구조물.
    """
    start = tuple(origin[k] - back * normal[k] for k in range(3))
    events = []
    for t, index in segment_hits(grid, triangles, start, normal, back + limit):
        along = dot(normals[index], normal)
        if abs(along) >= 1e-9:
            events.append((t - back, triangles[index][3], along > 0.0))
    events.sort(key=lambda event: (round(event[0], 6), not event[2]))
    first = {}
    for _, part, exiting in events:
        first.setdefault(part, exiting)
    inside = set(part for part, exiting in first.items() if exiting)
    seat, previous = None, -back
    for distance, part, exiting in events:
        if distance > 1e-6 and (inside & fasteners) and not (inside & own) and \
                distance - max(previous, 0.0) > 0.05:
            seat = (max(previous, 0.0), distance)
            break
        if exiting:
            inside.discard(part)
        else:
            inside.add(part)
        previous = distance
    if seat is None:
        return None
    depth = seat[0] + min(0.5, 0.5 * (seat[1] - seat[0]))
    point = tuple(origin[k] + depth * normal[k] for k in range(3))
    u, v = side_frame(normal)
    votes = {}
    for number in range(6):
        angle = math.pi * (number + 0.31) / 3.0
        way = tuple(math.cos(angle) * u[k] + math.sin(angle) * v[k] for k in range(3))
        left = None
        for t, index in segment_hits(grid, triangles, point, way, 15.0):
            part = triangles[index][3]
            entering = dot(normals[index], way) < 0.0
            if part in fasteners:
                if not entering and left is None:
                    left = t
                continue
            if left is not None and t > left + 1.0:
                break                   # 볼트를 나와 공기 - 머리 · 와셔
            if entering and part not in own:
                votes[part] = votes.get(part, 0) + 1
            break                       # 제 부품 (자리파기 벽) 이거나 그 구조물
    if not votes:
        return None
    part = max(sorted(votes), key=lambda item: votes[item])
    return part if votes[part] >= 3 else None


def element_samples(shell, share=0.4):
    """(3.31) 요소 안 꼭짓점 쪽 점들 - 가운데에서 꼭짓점으로 share 만큼."""
    center = shell["centroid"]
    return [tuple(center[k] + share * (corner[k] - center[k]) for k in range(3))
            for corner in shell["corners"]]


def apart_in_design(grid, triangles, normals, origin, normal, back, limit, touch, near_gap,
                    own=(), lead=None, deep=0.0):
    """
    (3.26) 요소 면이 3D 모델에서 실제로 떨어져 있는가 - 제 재료를 나와 near_gap 보다 긴 공기가
    있으면 (True, 공기 길이 - 끝이 없으면 None). 맞닿음 · near_gap 안 · 재료 속이면 (False, 길이).
    """
    kind, _, extra, _, _ = design_launch(grid, triangles, normals, origin, normal, back, limit,
                                         touch, own, None, lead, deep)
    if kind != "air":
        return False, None
    # design_launch 는 공기 앞쪽 (lift = 공기의 반, 1mm 까지) 을 빼고 남은 길이를 준다
    gap = None if extra is None else (2.0 * extra if extra <= 1.0 else extra + 1.0)
    return (gap is None or gap > near_gap), gap


def part_leaves(events, part, start):
    """
    (3.22) design_launch 의 광선이 start 에서 든 부품 part 를 (맞붙은 같은 부품 바디까지 이어서)
    나오는 거리 - 나왔다가 같은 자리에서 다시 들면 이어진 재료. 끝까지 못 나오면 None.
    """
    depth, leave = 0, None
    for distance, owner, exiting in events:
        if owner != part or distance < start - 1e-9:
            continue
        if leave is not None and distance > leave + 1e-6:
            return leave
        if exiting:
            depth -= 1
            if depth <= 0:
                leave = distance
        else:
            depth += 1
            leave = None
    return leave


def contact_curtains(shells, sources, margin=0.2, limit=30.0):
    """
    (3.17) 맞닿은 곳의 FEM 틈을 막는 사각형들 (삼각형 둘씩, 주인 -2 - 막개). sources = [(요소, 그
    면 방향, FEM 상대까지 거리)]. 같은 방향 면 무리 안에서 한 번만 쓰인 모서리 (무리의 둘레) 마다
    모서리에서 그 방향으로 거리 + margin 만큼 (limit 까지) 세운 사각형 - 무리 안쪽 모서리는 틈
    안이라 막을 필요가 없다.
    """
    def direction_key(normal):
        return tuple(int(round(4.0 * value)) for value in normal)

    edges = {}
    for index, normal, reach in sources:
        corners = shells[index]["corners"]
        length = min(limit, reach + margin)
        if length <= 0.0:
            continue
        group = direction_key(normal)
        for number in range(len(corners)):
            a, b = corners[number], corners[(number + 1) % len(corners)]
            key = (group, tuple(sorted((point_key(a), point_key(b)))))
            entry = edges.get(key)
            if entry is None:
                edges[key] = [1, a, b, normal, length]
            else:
                entry[0] += 1
                entry[4] = max(entry[4], length)
    made = []
    for count, a, b, normal, length in edges.values():
        if count != 1:
            continue
        a2 = tuple(a[k] + length * normal[k] for k in range(3))
        b2 = tuple(b[k] + length * normal[k] for k in range(3))
        made.append(triangle(a, b, b2, -2))
        made.append(triangle(a, b2, a2, -2))
    return made


def sphere_triangles(center, radius, owner=-2, depth=2):
    """center · radius 의 구 겉면 삼각형 (정팔면체를 depth 번 나눔) - close_openings 막개."""
    corners = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    faces = [(4, 0, 2), (4, 2, 1), (4, 1, 3), (4, 3, 0), (5, 2, 0), (5, 1, 2), (5, 3, 1),
             (5, 0, 3)]
    faces = [tuple(corners[k] for k in face) for face in faces]
    for _ in range(depth):
        finer = []
        for a, b, c in faces:
            ab, bc, ca = (unit(tuple(a[k] + b[k] for k in range(3))),
                          unit(tuple(b[k] + c[k] for k in range(3))),
                          unit(tuple(c[k] + a[k] for k in range(3))))
            finer.extend([(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)])
        faces = finer
    return [triangle(*[tuple(center[k] + radius * point[k] for k in range(3))
                       for point in face], owner=owner) for face in faces]


#: 면 앞 칸 둘레를 볼 차례 - 가운데, 면 · 모서리 · 꼭짓점으로 이웃한 칸
NEAR_CELLS = sorted(((dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                     for dz in (-1, 0, 1)), key=lambda step: sum(map(abs, step)))


def neck_pockets(voxels, shells, pending, spaces, points, config):
    """
    (3.4) 바깥과 이어진 공간 (1) 을 **목** 으로 나눈다. 면 앞 빈 칸에서 바깥까지 가장 넓은 길
    (Voxels.routes) 을 바깥 쪽부터 따라오며 단면 (길에 수직인 판에서 이어진 빈 칸 수) 이 앞서
    지나온 가장 넓은 단면의 반 이하로 좁아지는 곳이 목 - 렌즈 경통 · Baffle 날개 구멍 · 하우징
    구멍. 같은 판에서 단면이 겹치는 목은 하나로 본다.

    목 너머 (그 목을 지나야 바깥으로 가는) 면들의 넓이에 견줘 목이 작으면 - 목 넓이 / 면 넓이
    (그 면들이 내는 복사 중 목으로 나가는 몫) 가 pocket_exchange 보다 작고 목 폭이
    pocket_neck_size 이하 - 목 너머를 닫힌 공간처럼 따로 본다 (공간 전체가 우주로 가는
    비율로 외부 / 내부). 안쪽 목부터 보며, 따로 본 목 너머의 면은 바깥 쪽 목의 넓이 비교에
    넣지 않는다. 넓은 입구로 열린 곳 (Baffle 단 · 'ㄷ' 안) 은 목이 커서 바깥 그대로.

    (따로 볼 공간 [목], 바깥과 같은 공간으로 둔 목 중 너머 면이 많은 것 [목],
     {면: 그 면이 지나는 가장 안쪽 목}). 목 = {"center", "width" (mm, mm), "area" (mm2),
    "faces", "face_area", "ratio", "keys", "owners" (둘레 요소), "cut", "wide"}.
    """
    exchange = float(config.get("pocket_exchange", 0.05) or 0.0)
    listing = exchange if exchange > 0 else 0.05
    neck_size = float(config.get("pocket_neck_size", 100.0) or 0.0)
    minimum = max(1, int(config.get("internal_min_faces", 20)))
    size = voxels.size
    reach = int(min(10, max(4, math.ceil(neck_size / size)))) if neck_size > 0 else 6
    full = (2 * reach + 1) ** 2
    parent, seen = voxels.routes()
    nx, ny, _ = voxels.n
    deltas = (0, 1, -1, nx, -nx, nx * ny, -nx * ny)
    widths = {}

    def width(index, axis):
        if (index, axis) not in widths:
            widths[(index, axis)] = len(voxels.section(index, axis, reach))
        return widths[(index, axis)]

    nodes = [None]          # 0 = 바깥. 목: (칸, 축, 바깥 쪽 목)
    state = {}              # 칸 -> (지나온 가장 안쪽 목, 그 뒤 가장 넓은 단면)

    def resolve(start):
        chain, index = [], start
        while index not in state:
            code = parent[index]
            if not code:
                state[index] = (0, full)
                break
            chain.append(index)
            index += deltas[code]
        node, widest = state[index]
        for cell in reversed(chain):
            axis = (parent[cell] - 1) // 2
            area = width(cell, axis)
            if 2 * area <= widest:
                nodes.append((cell, axis, node))
                node, widest = len(nodes) - 1, area
            else:
                widest = max(widest, area)
            state[cell] = (node, widest)
        return state[start][0]

    starts, attached = {}, {}
    for key in pending:
        if spaces.get(key) != 1 or points.get(key) is None:
            continue
        cell = voxels.cell_of(points[key])
        for step in NEAR_CELLS:
            index = voxels.index_of(tuple(cell[k] + step[k] for k in range(3)))
            if index is not None and seen[index]:
                starts[key] = index
                attached[key] = resolve(index)
                break
    # 같은 판에서 단면이 겹치는 목은 하나 (경통 구멍을 지나는 길이 여러 줄이어도)
    group = list(range(len(nodes)))

    def root(item):
        while group[item] != item:
            group[item] = group[group[item]]
            item = group[item]
        return item

    floods, spots = {}, {}
    for number in range(1, len(nodes)):
        cell, axis, _ = nodes[number]
        place = voxels.cell_at(cell)
        floods[number] = voxels.section(cell, axis, reach)
        for spot in floods[number]:
            spots.setdefault((axis, place[axis]) + spot, []).append(number)
    for number in range(1, len(nodes)):
        cell, axis, _ = nodes[number]
        place = voxels.cell_at(cell)
        u, v = [k for k in range(3) if k != axis]
        for other in spots.get((axis, place[axis], place[u], place[v]), ()):
            first, second = root(number), root(other)
            if first != second:
                group[max(first, second)] = min(first, second)
    spots = None
    clusters = {}
    for number in range(1, len(nodes)):
        clusters.setdefault(root(number), []).append(number)
    necks = {}
    for top, numbers in clusters.items():
        cell, axis, _ = nodes[numbers[0]]
        place = voxels.cell_at(cell)
        u, v = [k for k in range(3) if k != axis]
        union = set()
        for number in numbers:
            union |= floods[number]
        us, vs = [spot[0] for spot in union], [spot[1] for spot in union]
        du, dv = max(us) - min(us) + 1, max(vs) - min(vs) + 1
        # 빈 칸 폭 + 칸 1.5 개 (요소 둘레에서 막힌 칸) = 구멍 폭
        wide = ((du + 1.5) * size, (dv + 1.5) * size)
        middle = [0.0, 0.0, 0.0]
        middle[axis] = place[axis] + 0.5
        middle[u] = sum(us) / float(len(us)) + 0.5
        middle[v] = sum(vs) / float(len(vs)) + 0.5
        outer = [root(nodes[number][2]) if nodes[number][2] else 0 for number in numbers]
        outer = [value for value in outer if value != top]
        necks[top] = {
            "cells": set(nodes[number][0] for number in numbers),
            "center": tuple(voxels.low[k] + middle[k] * size for k in range(3)),
            "width": wide, "area": len(union) / float(du * dv) * wide[0] * wide[1],
            "parent": max(set(outer), key=outer.count) if outer else 0,
            "keys": [], "own": 0.0, "owners": set()}
    floods = None
    # 바깥 쪽 목을 따라가다 제자리로 돌아오면 (판이 겹쳐 묶인 목) 끊는다
    for top in necks:
        walk, item = set([top]), necks[top]["parent"]
        while item:
            if item in walk:
                necks[top]["parent"] = 0
                break
            walk.add(item)
            item = necks[item]["parent"]
    deepest = {}
    for key, node in attached.items():
        top = root(node) if node else 0
        # 목 칸에 붙은 면은 목의 바깥 쪽 (경통 입구 둘레 면은 경통 너머가 아니다)
        while top and starts[key] in necks[top]["cells"]:
            top = necks[top]["parent"]
        deepest[key] = top
        if top:
            necks[top]["keys"].append(key)
            necks[top]["own"] += shell_area(shells[key[0]])

    def depth(top):
        count = 0
        while top:
            count += 1
            top = necks[top]["parent"]
        return count

    carried = dict((top, [0.0, 0]) for top in necks)
    for top in sorted(necks, key=lambda item: -depth(item)):
        neck = necks[top]
        neck["face_area"] = neck["own"] + carried[top][0]
        neck["faces"] = len(neck["keys"]) + carried[top][1]
        neck["ratio"] = neck["area"] / neck["face_area"] if neck["face_area"] > 0 else 1e9
        neck["wide"] = neck_size > 0 and max(neck["width"]) > neck_size
        neck["cut"] = exchange > 0 and neck["faces"] >= minimum and not neck["wide"] \
            and neck["ratio"] < exchange
        if not neck["cut"] and neck["parent"]:
            carried[neck["parent"]][0] += neck["face_area"]
            carried[neck["parent"]][1] += neck["faces"]
    # 바깥과 같은 공간으로 둔 목 중 보일 것: 목이 너머 면 넓이에 견줘 그리 크지 않은 곳 (따로
    # 본 목 안쪽의 목은 아니다 - 그 면들은 이미 따로 본 공간)
    def opened(top):
        while top:
            if necks[top]["cut"]:
                return False
            top = necks[top]["parent"]
        return True

    def inside(top, chosen):
        top = necks[top]["parent"]
        while top:
            if top in chosen:
                return True
            top = necks[top]["parent"]
        return False

    # 목 넓이 비율이 작은 (따로 볼 곳에 가까운) 것부터 - 렌즈 경통처럼 바깥 쪽 목 (Baffle 입구)
    # 안에 든 목도 보이게
    near = []
    for top in sorted((top for top, neck in necks.items()
                       if not neck["cut"] and neck["faces"] >= minimum
                       and neck["ratio"] < 4.0 * listing and opened(top)),
                      key=lambda top: (necks[top]["ratio"], top)):
        if len(near) < 3 and not inside(top, near):
            near.append(top)
    # 면마다 가장 안쪽 목에서 바깥 쪽으로: 처음 만나는 따로 본 목이 그 면의 공간, 그 앞에
    # 지나는 보일 목 (near) 에도 센다
    members = dict((top, []) for top in necks if necks[top]["cut"] or top in near)
    for key, item in deepest.items():
        while item:
            if item in members:
                members[item].append(key)
            if necks[item]["cut"]:
                break
            item = necks[item]["parent"]
    pockets, shown = [], []
    for top, neck in necks.items():
        if neck["cut"] or top in near:
            neck["keys"] = members[top]
            reach_mm = 0.5 * max(neck["width"]) + 2.0 * size
            center = neck["center"]
            # 둘레 요소: 중심이나 꼭짓점 하나가 목 가운데에서 (폭의 반 + 칸 둘) 안
            neck["owners"] = set(
                index for index, shell in enumerate(shells)
                if any(sum((point[k] - center[k]) ** 2 for k in range(3)) <= reach_mm * reach_mm
                       for point in [shell["centroid"]] + list(shell["corners"])))
            (pockets if neck["cut"] else shown).append(neck)
    pockets.sort(key=lambda neck: -neck["faces"])
    shown.sort(key=lambda neck: -neck["faces"])
    deepest = dict((key, necks[top]) for key, top in deepest.items() if top)
    return pockets, shown, deepest


# --------------------------------------------------------------------------
# (3.5) 지정한 공간 - 벽 부품으로 둘러싸인 곳
# --------------------------------------------------------------------------
#: 면 앞 점에서 벽을 볼 26 방향 (칸의 이웃 방향)
WALL_DIRECTIONS = [unit((dx, dy, dz)) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                   for dz in (-1, 0, 1) if (dx, dy, dz) != (0, 0, 0)]

#: 면 앞 점 둘레에서 빈 칸을 찾을 차례 (가까운 이웃부터, 두 칸까지)
NEAR_CELLS_2 = sorted(((dx, dy, dz) for dx in range(-2, 3) for dy in range(-2, 3)
                       for dz in range(-2, 3)),
                      key=lambda step: (sum(value * value for value in step), step))


def space_entries(config):
    """spaces 설정 -> [(공간 이름, [벽 이름, ...])]. {이름: [벽...]} 또는 [[벽...], ...]."""
    raw = config.get("spaces") or {}
    if isinstance(raw, dict):
        items = [(key, value) for key, value in raw.items()
                 if not ("%s" % key).startswith("_")]
    elif isinstance(raw, (list, tuple)):
        items = [("%02d" % (number + 1), value) for number, value in enumerate(raw)]
    else:
        items = []
    entries = []
    for key, value in items:
        walls = list(value) if isinstance(value, (list, tuple)) else [value]
        walls = ["%s" % wall for wall in walls if wall is not None and "%s" % wall]
        if walls:
            entries.append(("%s" % key, walls))
    return entries


def file_stem(name):
    """
    (0.9.2) 파일 이름에서 폴더와 NX 확장자 (.fem · .afm · .sim · .prt) 만 뗀다. os.path.splitext 는
    확장자 없는 이름 'STS_Cover1 [1.0]_fem1' (Teamcenter · 표시 이름) 을 버전의 점에서 잘라
    'STS_Cover1 [1' 로 만들었다 - 그러면 3D 부품 이름과 맞는 FEM 이 하나도 없게 된다.
    """
    base = os.path.basename(("%s" % (name or "")).replace("\\", "/"))
    return re.sub(r"\.(fem|afm|sim|prt)$", "", base, flags=re.I)


def plain_fem_name(fem):
    """FEM 파일 이름에서 확장자와 끝의 _fem1 을 뺀 것."""
    base = file_stem(fem)
    return re.sub(r"[_\s]*fem\d*$", "", base, flags=re.I) or base


def name_candidates(fem, mesh):
    """벽 이름과 맞춰 볼 이름들 (작은 글자): FEM 파일 이름 (_fem1 뺀 것도), 메시, FEM/메시."""
    base = file_stem(fem)
    plain = plain_fem_name(fem)
    names = [base, plain]
    if mesh:
        names += [mesh, "%s/%s" % (plain, mesh), "%s/%s" % (base, mesh)]
    return [name.lower() for name in names if name]


def name_matches(pattern, names):
    """
    벽 이름이 맞는가: 같거나, 앞부분이 같고 바로 뒤가 글자 · 숫자 · _ 가 아님
    ('STS_Cover1' 은 'STS_Cover1 [1.0]_fem1' 에 맞고 'STS_Cover10' 에는 안 맞음). * ? 를
    쓰면 와일드카드 ('STS_Cover*').
    """
    pattern = ("%s" % pattern).strip().lower()
    if not pattern:
        return False
    if any(mark in pattern for mark in "*?["):
        return any(fnmatch.fnmatchcase(name, pattern) for name in names)
    for name in names:
        if name == pattern:
            return True
        if name.startswith(pattern):
            follow = name[len(pattern)]
            if not (follow.isalnum() or follow == "_"):
                return True
    return False



#: (3.16) 부품 이름 끝의 버전 표기 ("STS_Cover1 [1.0]", "Bracket (2)", "Panel [v1.1]") - 설계와
#: FEM 이 다른 버전을 달고 있어도 같은 부품 (nx_bolt_scan 과 같은 규칙)
VERSION_TAIL = re.compile(r"\s*[\[(]\s*v?\d+(?:\.\d+)*\s*[\])]\s*$", re.I)


def part_key(name):
    """
    (3.16) 설계 · FEM 부품 이름을 견줄 꼴: 끝의 #번호 · (설계) · _fem1 · 버전 꼬리를 떼고 공백 ·
    대소문자를 무시한다. "STS_Top_Cover [1.1]" 과 "STS_Top_Cover [1.0]_fem1" -> "sts_top_cover".
    """
    text = re.sub(r"(#\d+|\s*\(설계\))+$", "", "%s" % (name or "")).strip()
    text = re.sub(r"[_\s]*fem\d*$", "", text, flags=re.I)
    text = VERSION_TAIL.sub("", text)
    # (3.28) 공백과 _ 는 같은 구분자 ("STS Top Cover" = "STS_Top_Cover")
    return re.sub(r"[\s_]+", "_", text).strip("_").lower()


def part_matches(name, fem, mesh):
    """
    (3.16) 설계 부품 name 이 FEM (파일 이름) · 메시 이름에 맞는가 - 버전 꼬리는 무시하고, 같거나
    앞부분이 같고 바로 뒤가 글자 · 숫자 · _ 가 아님 ('STS_Cover1' 은 'STS_Cover10' 에 안 맞음).
    (3.17) 스캔 이름 "FEM/부품" ('STS_PCB1/DCDC_Converter_2815_G2#2' - 하위 어셈블리 FEM 안의
    부품) 은 앞 (FEM) 이나 끝 (부품) 이 맞으면 된다 - 한 FEM 안의 두 부품은 가르지 않는다.
    """
    segments = [segment for segment in ("%s" % (name or "")).split("/") if segment.strip()]
    keys = set(part_key(segment) for segment in (segments[:1] + segments[-1:]))
    keys.discard("")
    if not keys:
        return False
    base = file_stem(fem)
    for candidate in (base, mesh or ""):
        text = part_key(candidate)
        for key in keys:
            if text == key:
                return True
            if text.startswith(key) and not (text[len(key)].isalnum() or text[len(key)] == "_"):
                return True
    return False

def hole_radius(hole, size):
    """
    구멍 크기 (mm) -> 막을 반지름 (칸). 칸 크기 size 에서 지름 D 인 구멍의 가운데는 막힌 칸에서
    약 D / (2 size) + 0.25 칸 떨어져 있어, 반지름 r 칸으로 막으면 D < 2 size (r + 0.75) 인 구멍이
    막힌다. hole 보다 작은 구멍만 막히게 r 을 고른다 (0 이면 막지 않음).
    """
    if hole <= 0:
        return 0
    return max(1, int(round(hole / (2.0 * size) - 0.75)))


def closing_size(radius, size):
    """반지름 radius 칸으로 막는 구멍 크기 (mm) - 이보다 작은 구멍이 막힌다."""
    return 2.0 * size * (radius + 0.75) if radius > 0 else 0.0


def outside_cells(voxels, radius):
    """
    바깥 칸: 격자 가장자리부터 빈 칸을 채운다. 구멍은 반지름 radius 칸까지 막힌 것으로 본다 -
    벽에서 radius 칸 안의 빈 칸은 지나가지 못하고, 다 채운 뒤 radius 칸만큼 되돌린다 (벽 바로
    앞까지 바깥). (바깥 bytearray - 1 이 바깥, 쓴 칸 bytearray - 벽 · 바깥이 1)
    """
    nx, ny, nz = voxels.n
    nxy = nx * ny
    total = voxels.total
    blocked = voxels.blocked
    clear = voxels.clearance()
    outside = bytearray(total)
    taken = bytearray(blocked)
    flooded = array.array("l")
    for z in range(nz):
        for y in range(ny):
            for x in (range(nx) if z in (0, nz - 1) or y in (0, ny - 1) else (0, nx - 1)):
                index = x + nx * y + nxy * z
                if not taken[index] and clear[index] > radius:
                    outside[index] = taken[index] = 1
                    flooded.append(index)
    head = 0
    while head < len(flooded):
        index = flooded[head]
        head += 1
        x = index % nx
        y = (index // nx) % ny
        z = index // nxy
        for other, inside in ((index + 1, x < nx - 1), (index - 1, x > 0),
                              (index + nx, y < ny - 1), (index - nx, y > 0),
                              (index + nxy, z < nz - 1), (index - nxy, z > 0)):
            if inside and not taken[other] and clear[other] > radius:
                outside[other] = taken[other] = 1
                flooded.append(other)
    frontier = flooded
    for _ in range(radius):
        fresh = array.array("l")
        for index in frontier:
            x = index % nx
            y = (index // nx) % ny
            z = index // nxy
            for other, inside in ((index + 1, x < nx - 1), (index - 1, x > 0),
                                  (index + nx, y < ny - 1), (index - nx, y > 0),
                                  (index + nxy, z < nz - 1), (index - nxy, z > 0)):
                if inside and not taken[other]:
                    outside[other] = taken[other] = 1
                    fresh.append(other)
        frontier = fresh
    return outside, taken


def air_pieces(voxels, outside, taken):
    """
    바깥이 아닌 빈 칸 덩어리 (여섯 방향으로 이어진 것). (칸마다 덩어리 번호 array - 없으면 -1,
    [{"cells", "open" (바깥 칸과 맞닿은 면 수), "wall" (벽 칸과 맞닿은 면 수), "mouth" (바깥과
    맞닿은 칸들), "low", "high" (칸 좌표 범위)}]). taken 은 다 쓴 칸으로 바뀐다.
    """
    nx, ny, nz = voxels.n
    nxy = nx * ny
    total = voxels.total
    blocked = voxels.blocked
    owner = array.array("l", [-1]) * total
    pieces = []
    start = taken.find(b"\x00")
    while start >= 0:
        number = len(pieces)
        cells = array.array("l", [start])
        taken[start] = 1
        owner[start] = number
        opened = walled = 0
        mouth = []
        low = [nx, ny, nz]
        high = [-1, -1, -1]
        head = 0
        while head < len(cells):
            index = cells[head]
            head += 1
            x = index % nx
            y = (index // nx) % ny
            z = index // nxy
            if x < low[0]:
                low[0] = x
            if x > high[0]:
                high[0] = x
            if y < low[1]:
                low[1] = y
            if y > high[1]:
                high[1] = y
            if z < low[2]:
                low[2] = z
            if z > high[2]:
                high[2] = z
            touches = False
            for other, inside in ((index + 1, x < nx - 1), (index - 1, x > 0),
                                  (index + nx, y < ny - 1), (index - nx, y > 0),
                                  (index + nxy, z < nz - 1), (index - nxy, z > 0)):
                if not inside:
                    opened += 1
                    touches = True
                elif blocked[other]:
                    walled += 1
                elif outside[other]:
                    opened += 1
                    touches = True
                elif not taken[other]:
                    taken[other] = 1
                    owner[other] = number
                    cells.append(other)
            if touches:
                mouth.append(index)
        pieces.append({"cells": cells, "open": opened, "wall": walled, "mouth": mouth,
                       "low": low, "high": high})
        start = taken.find(b"\x00", start + 1)
    return owner, pieces


def enclosed_cells(voxels, radius, share=0.02):
    """
    (3.5) 벽만 놓은 칸 (voxels) 에서 바깥부터 채운다 (outside_cells - 구멍은 반지름 radius 칸까지
    막힌 것으로). 채워지지 않은 빈 칸 덩어리 중 가장 큰 것과 그 1/4 이상인 것이 안 - 벽 바깥의
    좁은 홈 (작은 덩어리) 은 바깥. 가장 큰 덩어리가 벽 경계상자의 share 보다 작으면 닫히지 않은 것.
    (칸 표시 bytearray - 0 벽, 1 바깥, 2 안 / 안 칸 수 (닫히지 않았으면 0) / 안 칸 번호들)
    """
    outside, taken = outside_cells(voxels, radius)
    _, pieces = air_pieces(voxels, outside, taken)
    labels = bytearray(voxels.blocked.translate(bytes(bytearray(
        [1] + [0] * 255))))           # 빈 칸 1 (바깥), 벽 0
    largest = max([len(piece["cells"]) for piece in pieces] or [0])
    pad = getattr(voxels, "pad", 2)
    box = 1
    for count in voxels.n:
        box *= max(1, count - 2 * pad)
    if largest < share * box:
        return labels, 0, []
    kept = [index for piece in pieces if len(piece["cells"]) * 4 >= largest
            for index in piece["cells"]]
    for index in kept:
        labels[index] = 2
    return labels, len(kept), kept


def space_state(voxels, labels, grid, triangles, point):
    """
    점이 지정한 공간 안 (2) / 밖 (1) 인가 - 점 둘레 (두 칸 안) 에서 벽을 지나지 않고 닿는
    가장 가까운 빈 칸의 표시. 점의 칸이 빈 칸이면 그대로. 못 찾으면 None.
    """
    cell = voxels.cell_of(point)
    index = voxels.index_of(cell)
    if index is None:
        return 1
    if labels[index]:
        return labels[index]
    for step in NEAR_CELLS_2[1:]:
        other = voxels.index_of(tuple(cell[k] + step[k] for k in range(3)))
        if other is None:
            return 1
        if not labels[other]:
            continue
        center = voxels.center(voxels.cell_at(other))
        offset = sub(center, point)
        distance = math.sqrt(dot(offset, offset))
        if distance < 1e-9:
            return labels[other]
        direction = tuple(value / distance for value in offset)
        hit = first_hit(grid, triangles, point, direction, -99, limit=distance)
        if hit is None or hit >= distance:
            return labels[other]
    return None


def solid_outer_faces(solids):
    """3D 요소의 겉면 (다른 3D 요소와 같이 쓰지 않는 면): [(3D 요소 번호, 꼭짓점)]."""
    faces = {}
    for number, corners in enumerate(solids):
        for face in SOLID_SHAPES[len(corners)][0]:
            points = [corners[k] for k in face]
            key = tuple(sorted(point_key(point) for point in points))
            entry = faces.setdefault(key, [0, points, number])
            entry[0] += 1
    return [(number, points) for count, points, number in faces.values() if count == 1]


def declared_spaces(shells, solids, solid_fems, pending, config, closers, wanted, progress):
    """
    (3.5) 지정한 공간 (spaces): 공간마다 벽 부품 (FEM 이름 · 메시 이름 · 'FEM/메시', * ?
    와일드카드) 의 2D 요소 (와 3D 겉면) 만 칸 (space_cell) 에 놓고 바깥부터 채워
    (space_hole_size 보다 작은 구멍 - 렌즈 경통 · 커넥터 자리 · 볼트 구멍 · 틈 - 은 막힌 것으로)
    채워지지 않는 곳이 그 공간 안 (enclosed_cells). 면마다 면 바로 앞 점에서 벽을 지나지 않고
    닿는 가까운 빈 칸으로 안 / 밖 (space_state), 칸으로 못 정하면 26 방향 광선 중
    space_wall_share 이상이 벽에 닿으면 안. 여러 공간 안이면 가장 작은 (안쪽) 공간.
    ({면: 공간 이름}, [공간 보고], {면: 설명 (wanted 요소만)}, 광선으로 가른 면 set)
    """
    entries = space_entries(config)
    cell = max(0.5, float(config.get("space_cell", 5.0)))
    hole = max(0.0, float(config.get("space_hole_size", 50.0) or 0.0))
    share = float(config.get("space_wall_share", 0.8))
    limit = int(config.get("space_cells_limit", 3000000))
    cache = {}

    def names_of(fem, mesh):
        if (fem, mesh) not in cache:
            cache[(fem, mesh)] = name_candidates(fem, mesh)
        return cache[(fem, mesh)]

    outer = None
    reports, inside_of, volumes, texts, guessed = [], {}, {}, {}, set()
    for name, walls in entries:
        progress.note("공간 %s 의 벽으로 둘러싸인 곳 찾는 중" % name, force=True)
        report = {"label": name, "walls": walls, "matched": [], "missing": [],
                  "keys": [], "voxel": [], "unknown": 0, "meshes": [], "inside": 0,
                  "needed": None, "guessed": 0}
        reports.append(report)
        members, found = [], {}
        for index, shell in enumerate(shells):
            names = names_of(shell["fem"], shell["mesh"])
            hits = [wall for wall in walls if name_matches(wall, names)]
            if hits:
                members.append(index)
                label = "%s/%s" % (plain_fem_name(shell["fem"]), shell["mesh"] or "?")
                found[label] = found.get(label, 0) + 1
                for wall in hits:
                    report.setdefault("count", {})[wall] = \
                        report.setdefault("count", {}).get(wall, 0) + 1
        triangles = []
        for index in members:
            corners = shells[index]["corners"]
            triangles.append(triangle(corners[0], corners[1], corners[2], index))
            if len(corners) == 4:
                triangles.append(triangle(corners[0], corners[2], corners[3], index))
        solid_count = 0
        if solids and solid_fems:
            if outer is None:
                outer = solid_outer_faces(solids)
            for number, points in outer:
                fem = solid_fems[number] if number < len(solid_fems) else None
                if fem is None:
                    continue
                hits = [wall for wall in walls if name_matches(wall, names_of(fem, ""))]
                if not hits:
                    continue
                solid_count += 1
                for wall in hits:
                    report.setdefault("count", {})[wall] = \
                        report.setdefault("count", {}).get(wall, 0) + 1
                triangles.append(triangle(points[0], points[1], points[2], -1))
                if len(points) == 4:
                    triangles.append(triangle(points[0], points[2], points[3], -1))
        report["matched"] = sorted(found.items(), key=lambda item: -item[1])
        report["solid_faces"] = solid_count
        report["missing"] = [wall for wall in walls
                             if not (report.get("count") or {}).get(wall)]
        if not triangles:
            continue
        for center_x, center_y, center_z, radius in closers or []:
            triangles.extend(sphere_triangles((center_x, center_y, center_z), radius))
        radius = hole_radius(hole, cell)
        most = 2 * radius + 2
        voxels = Voxels(triangles, cell, limit=limit, pad=most + 3)
        if voxels.size > cell * 1.01:
            radius = hole_radius(hole, voxels.size)
        voxels.clearance(cap=most + 3)
        labels, inside, kept = enclosed_cells(voxels, radius)
        report.update(size=voxels.size, radius=radius, inside=inside)
        if not inside:
            for trial in range(radius + 1, most + 1):
                _, found_inside, _ = enclosed_cells(voxels, trial)
                if found_inside:
                    report["needed"] = closing_size(trial, voxels.size)
                    break
            continue
        places = [voxels.cell_at(index) for index in kept]
        report["extent"] = tuple((max(place[k] for place in places)
                                  - min(place[k] for place in places) + 1) * voxels.size
                                 for k in range(3))
        volumes[name] = inside
        grid = Grid.for_triangles(triangles)
        for done, key in enumerate(pending):
            if done % 20000 == 0 and done:
                progress.note("공간 %s: %d / %d 면" % (name, done, len(pending)))
            index, side = key
            normal = pending[key][1]
            point = tuple(shells[index]["centroid"][k] + 0.05 * normal[k]
                          for k in range(3))
            state = space_state(voxels, labels, grid, triangles, point)
            if state is None:
                hits = sum(1 for direction in WALL_DIRECTIONS
                           if first_hit(grid, triangles, point, direction, -99)
                           is not None)
                state = 2 if hits >= share * len(WALL_DIRECTIONS) else 1
                guessed.add(key)
                report["guessed"] += 1
                if index in wanted:
                    texts[key] = texts.get(key, "") + \
                        " (공간 %s: 면 앞 26 방향 중 %d 방향이 벽에 닿음)" % (name, hits)
            if state == 2:
                inside_of.setdefault(key, []).append(name)
    labels_of = {}
    for key, names in inside_of.items():
        labels_of[key] = min(names, key=lambda name: (volumes[name], name))
    for report in reports:
        report["keys"] = sorted(key for key, name in labels_of.items()
                                if name == report["label"])
        area = {}
        for key in report["keys"]:
            shell = shells[key[0]]
            label = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
            area[label] = area.get(label, 0.0) + shell_area(shell)
        total = sum(area.values()) or 1.0
        report["meshes"] = [(label, value / total) for label, value in
                            sorted(area.items(), key=lambda item: -item[1])]
    by_name = dict((report["label"], report) for report in reports)
    for key in pending:
        if key[0] not in wanted:
            continue
        name = labels_of.get(key)
        if name:
            walls = by_name[name]["walls"]
            text = ("공간 %s - 벽 (%s) 으로 둘러싸인 곳%s"
                    % (name, ", ".join(walls[:3]) + (" 외 %d" % (len(walls) - 3)
                                                     if len(walls) > 3 else ""),
                       " (안쪽 공간이라 %s 대신)" % ", ".join(
                           other for other in inside_of[key] if other != name)
                       if len(inside_of[key]) > 1 else ""))
        else:
            text = "지정한 공간 (%s) 의 벽 밖" % ", ".join(
                report["label"] for report in reports)
        texts[key] = text + texts.get(key, "")
    return labels_of, reports, texts, guessed


# --------------------------------------------------------------------------
# (3.6) 자동 공간 - 구조물로 둘러싸인 공기 덩어리
# --------------------------------------------------------------------------
#: 틈 안의 면에서 면과 나란히 빈 칸을 찾을 걸음 수 (반 칸씩)
SPACE_GAP_STEPS = 30


def walls_to_outside(grid, triangles, point, identity, merge=30.0):
    """
    점에서 여섯 축 방향으로 바깥까지 지나는 벽 수 중 가장 적은 것 (구조물 몇 겹 안인가). 잇달아
    닿은 면이 같은 메시 (코팅 솔리드의 양쪽 겉면) 이고 merge mm 안이면 한 벽. identity(주인) 은
    면의 메시 열쇠 (3D 겉면은 None).
    """
    best = None
    for direction in ((1.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, -1.0, 0.0),
                      (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)):
        origin, walls, since, last = point, 0, None, None
        for _ in range(60):
            reach, owner = first_owner(grid, triangles, origin, direction, -99)
            if owner is None:
                break
            mark = identity(owner)
            if since is None or since + reach > merge or (mark != last and mark is not None
                                                          and last is not None):
                walls += 1
                since = 0.0
            else:
                since += reach
            last = mark if mark is not None else last
            origin = tuple(origin[k] + (reach + 1e-3) * direction[k] for k in range(3))
        best = walls if best is None else min(best, walls)
        if best <= 1:
            break
    return max(1, best or 1)


def mouth_groups(voxels, cells, limit=2):
    """
    바깥과 맞닿은 칸들 (막아 둔 구멍 자리) 을 붙은 것끼리 (26 이웃) 묶어 큰 것부터
    [(가운데 mm, 크기 mm (x, y, z), 칸 수)] limit 개.
    """
    places = dict((index, voxels.cell_at(index)) for index in cells)
    by_place = dict((place, index) for index, place in places.items())
    seen, groups = set(), []
    for index, place in places.items():
        if index in seen:
            continue
        seen.add(index)
        stack, members = [place], []
        while stack:
            here = stack.pop()
            members.append(here)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        other = by_place.get((here[0] + dx, here[1] + dy, here[2] + dz))
                        if other is not None and other not in seen:
                            seen.add(other)
                            stack.append(places[other])
        groups.append(members)
    groups.sort(key=lambda members: -len(members))
    found = []
    for members in groups[:limit]:
        centers = [voxels.center(place) for place in members]
        found.append((tuple(sum(point[k] for point in centers) / len(centers)
                            for k in range(3)),
                      tuple((max(place[k] for place in members)
                             - min(place[k] for place in members) + 1) * voxels.size
                            for k in range(3)), len(members)))
    return found


def structure_spaces(shells, pending, reaches, partners, triangles, grid, config, wanted,
                     progress, fill=None, starts=None, fem_view=None, unmeshed=None,
                     see_through=None):
    """
    (3.6) 공간 = 구조물로 둘러싸인 공기 덩어리. 모든 요소 (2D 요소 · 3D 겉면 · close_openings)
    를 칸 (space_cell) 에 놓고 바깥 (격자 가장자리) 부터 채운다 - space_hole_size 보다 작은 구멍
    · 틈 (렌즈 경통 · 커넥터 자리 · 볼트 구멍 · 덮개 틈) 은 막힌 것으로 (outside_cells). 채워지지
    않은 덩어리마다 내부 공간 하나 - 하우징 안이 하나, 그 안의 상자 안이 또 하나. 바깥과 넓게
    맞닿은 덩어리 (바깥과 맞닿은 칸 면이 벽과 맞닿은 칸 면의 space_open_ratio 이상 - 판 사이 ·
    바깥의 홈) 는 바깥. 공간 번호는 구조물 몇 겹 안인지 (바깥에서 지나는 벽 수) 순, 같으면 면
    많은 순.
    면마다 면 바로 앞 점의 덩어리: 벽을 지나지 않고 닿는 가까운 빈 칸 (두 칸 안) -> 틈 가운데에서
    면과 나란히 틈을 따라 -> 같은 쪽 이웃 면 -> 사방이 가까이 막힌 작은 틈이면 작은 공간 (Etc).
    (3.21) fem_view = (면 set, FEM 격자, FEM 삼각형): 설계 형상에서 FEM 자리로 둔 면 (설계에서는
    맞닿았지만 FEM 앞은 다른 부품 · 설계 재료 속) - 칸으로 못 정하면 그 면이 보는 면을 FEM 형상의
    광선으로 (설계 재료 속에서는 설계 겉면에 막혀 아무것도 못 봄).
    ({면: 공간 이름 (외부는 없음)}, [공간 보고], {면: 설명}, 틈 · 이웃 · 광선으로 정한 면 set,
     열린 곳 둘레 요소 set, 요약)
    """
    cell = max(0.5, float(config.get("space_cell", 5.0)))
    hole = max(0.0, float(config.get("space_hole_size", 50.0) or 0.0))
    ratio = float(config.get("space_open_ratio", 0.1))
    limit = int(config.get("space_cells_limit", 3000000))
    # (3.31) 단계별 시간 - 로그의 '가르는 단계별 시간' 의 공간 나누기 괄호 안
    times, clock = [], [time.time()]

    def stage(name):
        now = time.time()
        times.append((name, now - clock[0]))
        clock[0] = now

    # (3.9) 이보다 좁은 틈 (FEM 판이 모서리에서 다 만나지 않은 틈) 너머로 보이는 것은 막힌 것으로
    min_opening = max(0.0, float(config.get("space_min_opening", 1.0) or 0.0))
    radius = hole_radius(hole, cell)
    progress.note("공간 나누는 중 (칸 %.0fmm, %.0fmm 보다 작은 구멍은 막힘)" % (cell, hole),
                  force=True)
    voxels = Voxels(triangles, cell, limit=limit, pad=radius + 5, fill=fill)
    size = voxels.size
    if size > cell * 1.01:
        radius = hole_radius(hole, size)
    voxels.clearance(cap=radius + 4)
    stage("칸 만들기")
    outside, taken = outside_cells(voxels, radius)
    owner, pieces = air_pieces(voxels, outside, taken)
    blocked = voxels.blocked
    nx, ny, nz = voxels.n
    nxy = nx * ny
    for piece in pieces:
        piece["ratio"] = piece["open"] / float(max(1, piece["wall"]))
        piece["opened"] = piece["ratio"] >= ratio
    # (3.23) 설계 형상이면 FEM 의 틈 (샛길) 은 설계 바디가 막았으니 남은 구멍은 진짜 구멍이다.
    # design_open_size (20mm) 공이 바깥에서 지나 닿는 덩어리 (Baffle 날개 구멍 너머 · 날개 사이)
    # 는 바깥 - 우주로 가는 비율 (1%) 로 가르지 않는다 (깊은 Baffle 은 날개가 우주를 가려 1% 아래).
    # 하우징 Venting · 커넥터 자리처럼 그보다 작은 구멍 너머는 그대로 닫힌 공간.
    through = 0
    open_size = float(config.get("design_open_size", 20.0) or 0.0) if fill is not None else 0.0
    if open_size > 0.0 and pieces:
        open_radius = hole_radius(open_size, size)
        if open_radius < radius:
            reached, _ = outside_cells(voxels, open_radius)
            for piece in pieces:
                if not piece["opened"] and any(reached[index] for index in piece["cells"]):
                    piece["opened"] = piece["through"] = True
                    through += 1
    stage("바깥 채우기")
    # 구멍을 조금 더 크게 막으면 새로 생길 내부 공간 (지금은 바깥) - space_hole_size 를 고를 때.
    # (3.31) 바깥 채우기를 두 번 더 하므로 설계 형상 (구멍은 design_open_size 로 가름) 에서는
    # space_hints 를 켤 때만
    hints = []
    for extra in ((1, 2) if fill is None or config.get("space_hints", False) else ()):
        trial = radius + extra
        trial_outside, trial_taken = outside_cells(voxels, trial)
        _, trial_pieces = air_pieces(voxels, trial_outside, trial_taken)
        for piece in trial_pieces:
            if piece["wall"] < 400 or \
                    piece["open"] >= ratio * max(1, piece["wall"]):
                continue
            cells = piece["cells"]
            sample = cells[::max(1, len(cells) // 200)]
            if sum(1 for index in sample if outside[index] or (
                    owner[index] >= 0 and pieces[owner[index]]["opened"])) * 2 < len(sample):
                continue            # 지금도 내부 공간
            mouths = mouth_groups(voxels, piece["mouth"], limit=1) if piece["mouth"] else []
            hints.append((closing_size(trial, voxels.size),
                          tuple((piece["high"][k] - piece["low"][k] + 1) * voxels.size
                                for k in range(3)),
                          mouths[0] if mouths else None,
                          piece["wall"] * voxels.size * voxels.size / 1e6))
        if hints:
            break
    hints.sort(key=lambda hint: -hint[3])
    outer = -1
    if hints or fill is None:
        stage("구멍 참고")

    def identity(owner):
        if owner is None or owner < 0:
            return None
        return (shells[owner]["fem"], shells[owner].get("mesh"))

    def state_of(index):
        """칸의 덩어리 번호 (바깥은 outer). 바깥과 넓게 맞닿은 덩어리도 번호 그대로 - 끝에서 바깥."""
        if outside[index]:
            return outer
        number = owner[index]
        return outer if number < 0 else number

    def is_open(value):
        return value == outer or (value is not None and value >= 0
                                  and pieces[value]["opened"])

    # (3.22) 요소마다 제 삼각형 - 면 앞 빈 칸을 찾을 때 면 뒤 칸으로 가는 선은 거의 제 요소에
    # 막힌다. 그것부터 보면 칸을 걷지 않아도 된다 (답은 같다 - 무엇에 막혔든 막힌 것).
    own_triangles = {}
    for number, tri in enumerate(triangles):
        if tri[3] >= 0:
            own_triangles.setdefault(tri[3], []).append(tri)

    def clear_line(start, target, skip=-99, own=()):
        offset = sub(target, start)
        distance = math.sqrt(dot(offset, offset))
        if distance < 1e-9:
            return True
        direction = tuple(value / distance for value in offset)
        for tri in own:
            hit = ray_triangle(tri, start, direction)
            if hit is not None and hit < distance:
                return False
        return not segment_blocked(grid, triangles, start, direction, distance, skip)

    # (3.31) 두 칸 안 이웃 칸 - 번호 차와 칸 차를 미리 (답은 같고 칸 번호만 빨리)
    near_steps = [(step, step[0] + nx * step[1] + nxy * step[2]) for step in NEAR_CELLS_2[1:]]
    near_low, near_size = voxels.low, voxels.size

    def near_state(point, owner=None):
        x = int(math.floor((point[0] - near_low[0]) / near_size))
        y = int(math.floor((point[1] - near_low[1]) / near_size))
        z = int(math.floor((point[2] - near_low[2]) / near_size))
        if not (0 <= x < nx and 0 <= y < ny and 0 <= z < nz):
            return outer
        index = x + nx * y + nxy * z
        if not blocked[index]:
            return state_of(index)
        inner = 2 <= x < nx - 2 and 2 <= y < ny - 2 and 2 <= z < nz - 2
        own = own_triangles.get(owner, ())
        for step, offset in near_steps:
            if inner:
                other = index + offset
            else:
                cx, cy, cz = x + step[0], y + step[1], z + step[2]
                if not (0 <= cx < nx and 0 <= cy < ny and 0 <= cz < nz):
                    return outer
                other = cx + nx * cy + nxy * cz
            if blocked[other]:
                continue
            target = (near_low[0] + (x + step[0] + 0.5) * near_size,
                      near_low[1] + (y + step[1] + 0.5) * near_size,
                      near_low[2] + (z + step[2] + 0.5) * near_size)
            if clear_line(point, target, own=own):
                return state_of(other)
        return None

    def gap_state(key):
        origin, normal, turn, _ = pending[key]
        reach = reaches.get(key)
        lift = 0.5 * min(reach, size) if reach is not None else 0.5 * size
        middle = tuple(origin[k] + lift * normal[k] for k in range(3))
        best = None
        for direction in turned(GAP_DIRECTIONS, normal, turn):
            for step in range(1, SPACE_GAP_STEPS + 1):
                distance = 0.5 * size * step
                if best is not None and distance >= best[0]:
                    break
                point = tuple(middle[k] + distance * direction[k] for k in range(3))
                index = voxels.index_of(voxels.cell_of(point))
                if index is None:
                    best = (distance, outer)
                    break
                if blocked[index]:
                    continue
                hit = first_hit(grid, triangles, middle, direction, key[0], limit=distance)
                if hit is None or hit >= distance:
                    best = (distance, state_of(index))
                break
        return None if best is None else best[1]

    state, how = {}, {}
    for done, key in enumerate(pending):
        if done % 20000 == 0 and done:
            progress.note("면 앞 공간 보는 중: %d / %d 면" % (done, len(pending)))
        index, side = key
        normal = pending[key][1]
        # (3.20) 설계 형상이면 그 면의 재료를 지난 공기 자리에서
        point = (starts or {}).get(key) or tuple(shells[index]["centroid"][k] + 0.05 * normal[k]
                                                 for k in range(3))
        found = near_state(point, index)
        if found is None:
            found = gap_state(key)
            if found is not None:
                how[key] = "gap"
        else:
            how[key] = "near"
        state[key] = found
    stage("면 앞 칸")
    # 칸으로 못 정한 면 (칸보다 좁은 틈 - PCB 밑 등): 그 면이 보는 면 (광선이 처음 닿은 면)
    # 과 같은 쪽 이웃 면의 공간 - 서로 보는 면은 같은 공기. 정한 면부터 번져 간다.
    waiting = [key for key in pending if state[key] is None]
    if waiting:
        progress.note("좁은 틈 %d 면을 보는 면 · 이웃 면으로 잇는 중" % len(waiting), force=True)
        looks, escapes, seen_cells = {}, {}, {}

        def between_clear(key, other):
            """
            (3.25) 두 이웃 면의 공기 자리 사이에 다른 벽이 없는가 - 두 면의 요소 · 보이지 않는 막
            (-2) 은 빼고 (휜 판에서 면 바로 앞 점을 잇는 선이 제 요소를 스친다).
            """
            # 면에서 1mm (앞 공기가 좁으면 그 40%) 띄운 자리끼리 - 조금 휜 이웃 요소가 면 바로 앞
            # 선을 막지 않게
            ends = []
            for face in (key, other):
                point, normal = pending[face][0], pending[face][1]
                room = reaches.get(face)
                lift = 1.0 if room is None else min(1.0, 0.4 * room)
                ends.append(tuple(point[k] + lift * normal[k] for k in range(3)))
            start, target = ends
            offset = sub(target, start)
            distance = math.sqrt(dot(offset, offset))
            if distance < 1e-9:
                return True
            direction = tuple(value / distance for value in offset)
            skips = (key[0], other[0], -2)
            return not any(triangles[index][3] not in skips and t < distance - 1e-6
                           for t, index in segment_hits(grid, triangles, start, direction,
                                                        distance))

        def look(key, directions, first):
            origin, normal, turn, _ = pending[key]
            if first:
                # (3.25) 같은 쪽 이웃 면은 그 사이에 벽이 없을 때만 같은 공기 - 메시로 이어진 이웃이라도
                # 다른 부품 (렌즈 · 판) 이 사이를 막으면 저쪽 공간을 이 면에 옮기지 않는다 (경통 안
                # 렌즈 위 면의 외부가 렌즈 아래 면으로 번지던 것)
                looks[key] = [other for other in partners(key)
                              if between_clear(key, other)]
                seen_cells[key] = []
                escapes[key] = 0
            targets = looks[key]
            look_grid, look_triangles = grid, triangles
            if fem_view is not None and key in fem_view[0]:
                look_grid, look_triangles = fem_view[1], fem_view[2]
            for direction in turned(directions, normal, turn):
                if dot(direction, normal) <= 1e-3:
                    continue
                reach, hit = first_owner(look_grid, look_triangles, origin, direction, key[0])
                if hit is None:
                    if not (min_opening > 0 and narrow_pass(
                            look_grid, look_triangles, origin, normal, direction, key[0],
                            min_opening)):
                        escapes[key] += 1
                    continue
                if hit == DESIGN_OWNER and reach is not None:
                    # (3.25) 설계 면 (요소가 아님) 에 닿으면 광선이 닿기 전에 지난 빈 칸 중 면에서
                    # 가장 가까운 칸의 공간 - 설계 형상 공간의 벽은 설계 바디라 광선이 요소 면 대신
                    # 설계 면에 닿는다. 칸보다 좁은 틈 (깊은 베인 사이) 은 칸이 다 막혀 있어 틈을
                    # 빠져나간 곳 (Baffle 가운데) 의 칸이 그 면의 공기
                    travelled = 0.5 * size
                    while travelled < reach - 0.25 * size:
                        point = tuple(origin[k] + travelled * direction[k] for k in range(3))
                        index = voxels.index_of(voxels.cell_of(point))
                        if index is None:
                            seen_cells[key].append(outer)
                            break
                        if not blocked[index]:
                            seen_cells[key].append(state_of(index))
                            break
                        travelled += 0.5 * size
                    continue
                if hit < 0:
                    continue
                other = (hit, 0 if dot(direction, shells[hit]["normal"]) < 0 else 1)
                if other in pending:
                    targets.append(other)

        def vote():
            remaining = list(waiting)
            while remaining:
                fresh = []
                for key in remaining:
                    votes = {}
                    for other in looks[key]:
                        value = state.get(other)
                        if value is not None:
                            votes[value] = votes.get(value, 0) + 1
                    for value in seen_cells.get(key, ()):
                        votes[value] = votes.get(value, 0) + 1
                    if votes:
                        state[key] = max(sorted(votes), key=lambda value: votes[value])
                        how[key] = "spread"
                    else:
                        fresh.append(key)
                if len(fresh) == len(remaining):
                    break
                remaining = fresh
            return remaining

        for key in waiting:
            look(key, hemisphere(16), True)
        waiting = vote()
        if waiting:
            # (3.25) 그래도 못 정한 면 (깊고 좁은 틈 안쪽 벽 - 베인 사이 통 벽) 은 광선을 촘촘히 (64)
            # - 틈을 따라 곧게 나가 틈 밖 (Baffle 가운데) 에 닿는 방향을 찾는다
            dense = hemisphere(64)
            for key in waiting:
                look(key, dense, False)
            waiting = vote()
        if waiting:
            # (3.25) 마지막으로 메시 이웃 면 (같은 쪽) 을 벽 검사 없이 - 3.24 까지처럼. 광선 · 칸이 아무
            # 것도 못 준 면 (설계 바디 모서리 위 요소 - 베인 뿌리에 걸친 통 요소) 만
            for key in waiting:
                looks[key] = looks[key] + [other for other in partners(key)
                                           if other not in looks[key]]
            waiting = vote()
        # 칸이 하나도 없는 좁은 틈 공간 (겹친 상자 사이 10mm 틈 등): 서로 보는 면끼리 묶어
        # 바깥 (우주) 이 보이지 않으면 내부 공간 하나, 보이면 바깥
        links = dict((key, set()) for key in waiting)
        for key in waiting:
            for other in looks[key]:
                if other in links:
                    links[key].add(other)
                    links[other].add(key)
        done = set()
        for key in waiting:
            if key in done:
                continue
            members, stack = [], [key]
            done.add(key)
            while stack:
                here = stack.pop()
                members.append(here)
                for other in links[here]:
                    if other not in done:
                        done.add(other)
                        stack.append(other)
            if any(escapes.get(member) for member in members):
                for member in members:
                    state[member], how[member] = outer, "gap-out"
                continue
            places = [voxels.cell_of(shells[member[0]]["centroid"]) for member in members]
            first_point = tuple(shells[members[0][0]]["centroid"][k]
                                + 0.05 * pending[members[0]][1][k] for k in range(3))
            pieces.append({"cells": [], "open": 0, "wall": 0, "mouth": [],
                           "low": [min(place[k] for place in places) for k in range(3)],
                           "high": [max(place[k] for place in places) for k in range(3)],
                           "ratio": 0.0, "opened": False, "thin": True,
                           "depth": walls_to_outside(grid, triangles, first_point,
                                                     identity)})
            for member in members:
                state[member], how[member] = len(pieces) - 1, "thin"
    cavity = -2
    for key in [key for key in pending if state[key] is None]:
        index, side = key
        normal = pending[key][1]
        point = tuple(shells[index]["centroid"][k] + 0.05 * normal[k] for k in range(3))
        near = 3.0 * size
        closed = all(hit is not None and hit <= near for hit in (
            first_hit(grid, triangles, point, direction, -99, limit=near)
            for direction in WALL_DIRECTIONS))
        state[key], how[key] = (cavity, "cavity") if closed else (outer, "none")

    stage("좁은 틈 잇기")
    # (3.8) 서로 보는 공기 덩어리는 한 공간 - 덩어리마다 **자기 면에서 쏜 광선만으로** (코사인
    # 가중, 면 넓이 가중) 정한다: 자기보다 넓은 덩어리 · 바깥 중 가장 많이 보는 곳부터, 그 비율이
    # 내부는 space_merge_share (3%), 바깥은 space_open_share (1%) 이상인 한 곳에 합친다 (3.9 - 기준으로
    # 나눈 비율이 아니라 본 비율 순: 한 부품 속 빈 곳이 쪼개져도 서로 가장 많이 봐 한 덩어리로).
    # 합친 덩어리의 광선을 더해 다시 보지 않는다 (3.7 - 작은 덩어리를 거쳐 줄줄이 이어짐).
    # small_hole_size 보다 작은 구멍 (볼트 · Venting) 과 (3.9) space_min_opening 보다 좁은 틈 (FEM
    # 판이 모서리에서 다 만나지 않은 틈) 너머로만 보이는 광선은 막힌 것으로 본다. 면 넓이의
    # space_cavity_part (80%) 이상이 한 메시인 덩어리 (부품 속 빈 곳) 는 다른 내부 공간에
    # space_cavity_share (10%) 이상 볼 때만 합친다. (3.9) space_keep 에 적은 메시가 가장 넓은
    # 덩어리는 합치지 않는다.
    merge_share = float(config.get("space_merge_share", 0.03) or 0.0)
    open_share = float(config.get("space_open_share", 0.01) or 0.0)
    # (3.33) 열린 넓이 기준 - 설계 형상 공간에서만 (FEM 형상은 중립면 판 사이 틈이 길게 열려 있다)
    merge_area = max(0.0, float(config.get("space_merge_area", 225.0) or 0.0)) \
        if fill is not None else 0.0
    open_area = max(0.0, float(config.get("space_open_area", 400.0) or 0.0)) \
        if fill is not None else 0.0
    cavity_part = float(config.get("space_cavity_part", 0.8) or 0.0)
    cavity_share = float(config.get("space_cavity_share", 0.1) or 0.0)
    small = max(0.0, float(config.get("small_hole_size", 15.0) or 0.0))
    keep = config.get("space_keep") or []
    keep = [keep] if not isinstance(keep, (list, tuple)) else list(keep)
    keep = ["%s" % name for name in keep if name is not None and "%s" % name]
    merged, misses, kept, parent, sources, unseen = [], [], [], {}, {}, 0
    # (3.32) 덩어리마다 광선이 본 곳 {덩어리: ({곳: 넓이 가중}, 작은 구멍, 좁은 틈, 모두)} - 창에
    views, piece_views, merged_area = {}, {}, {}
    # (3.35) FEM 에 없는 설계 부품이 막은 입구 - unmeshed = {설계 삼각형 번호: (부품 이름, FEM 에
    # 없는가)}
    cover_share = float(config.get("space_cover_share", 0.05) or 0.0) if unmeshed else 0.0
    cover_area = max(0.0, float(config.get("space_cover_area", 2000.0) or 0.0)) \
        if cover_share > 0 else 0.0
    # (0.9.3) see_through = 복사를 막지 않는 것으로 볼 FEM (파일, 메시) 들 (see_through_parts)
    see_through = see_through or set()

    def passes(index, tris):
        """삼각형이 복사를 막지 않는가 - (이름, 막지 않음). 설계 삼각형은 unmeshed, 요소는 see_through."""
        owner = tris[index][3]
        if owner >= 0:
            shell = shells[owner]
            return ("%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?"),
                    (shell["fem"], shell.get("mesh")) in see_through)
        return (None, False)

    def fem_blocks(origin, direction, skip):
        """해석 모델 (FEM 요소) 이 광선을 막는가 - see_through 메시는 지나간다."""
        start, crossings = origin, 0
        while crossings < 40:
            hit, index = first_triangle(fem_view[1], fem_view[2], start, direction, skip, 1e30)
            if index is None:
                return False
            if not passes(index, fem_view[2])[1]:
                return True
            crossings += 1
            start = tuple(start[k] + (hit + 1e-4) * direction[k] for k in range(3))
        return True
    covers, hit_parts, cover_seen = [], {}, {}

    first_part = [None]

    def through_covers(origin, direction, skip):
        """광선이 FEM 에 없는 부품만 지나 바깥으로 나가면 지난 부품 이름들, 아니면 None."""
        names, start, crossings = [], origin, 0
        while crossings < 40:
            hit, index = first_triangle(grid, triangles, start, direction, skip, 1e30)
            if index is None:
                # FEM 요소 (해석 모델) 에도 막히지 않아야 - 3D 의 구멍을 FEM 이 메운 판 (이상화) 은
                # 해석에서도 막혀 있다
                if names and fem_view is not None and fem_blocks(origin, direction, skip):
                    return None
                return names or None
            name, absent = unmeshed.get(index) or passes(index, triangles)
            if not crossings and name is not None:
                first_part[0] = (name, absent)
            if not absent:
                return None
            if name not in names:
                names.append(name)
            crossings += 1
            start = tuple(start[k] + (hit + 1e-4) * direction[k] for k in range(3))
        return None
    # (3.17) 바깥과 합친 덩어리마다 바깥으로 샌 곳 [(틈 자리, 비율, 틈 폭, 벽 메시들)]
    outer_rays, leaks, came_from, outer_fraction = {}, {}, {}, {}

    def piece_before(origin, direction, distance):
        """(3.20) 광선이 설계 면에 닿기 바로 앞 칸의 덩어리 (막힌 칸이면 조금 더 앞에서)."""
        for back in (0.5 * size, 1.0 * size, 1.5 * size):
            if back >= distance:
                break
            point = tuple(origin[k] + (distance - back) * direction[k] for k in range(3))
            index = voxels.index_of(voxels.cell_of(point))
            if index is None:
                return outer
            if not blocked[index]:
                return state_of(index)
        return None

    def escape_gap(origin, direction):
        """
        광선이 닫힌 덩어리를 벗어난 틈: 처음 바깥 칸에 들기 전 마지막 벽 칸 줄 안을 칸의 1/5 씩
        보며 가장 좁은 곳 - (폭 또는 None, 자리, 양쪽 벽 이름).
        """
        far = exit_distance(grid, origin, direction) + 2.0 * size
        step = 0.5 * size
        run, last, distance = None, None, step
        while distance <= far:
            point = tuple(origin[k] + distance * direction[k] for k in range(3))
            index = voxels.index_of(voxels.cell_of(point))
            if index is None or outside[index]:
                break
            if blocked[index]:
                run = (run[0] if run else distance, distance)
            elif run:
                last, run = run, None
            distance += step
        last = run or last
        if last is None:
            return None, None, []
        best = None
        distance = max(0.0, last[0] - step)
        while distance <= last[1] + step:
            point = tuple(origin[k] + distance * direction[k] for k in range(3))
            width, names = gap_probe(point, direction)
            if width is not None and (best is None or width < best[0]):
                best = (width, point, names)
            distance += max(0.5, 0.2 * size)
        if best is None:
            middle = 0.5 * (last[0] + last[1])
            return None, tuple(origin[k] + middle * direction[k] for k in range(3)), []
        return best

    def gap_probe(point, direction):
        """틈 자리에서 벽까지: (가장 좁은 폭, 양쪽 벽 이름) - 축과 광선에 수직인 방향 양쪽으로."""
        axes = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
        across = unit(cross(direction, (0.0, 0.0, 1.0))) or unit(cross(direction, (1.0, 0.0, 0.0)))
        if across is not None:
            axes += [across, unit(cross(direction, across)) or across]
        reach_limit = 3.0 * size
        best = None
        for axis in axes:
            ends = []
            for sign in (1.0, -1.0):
                way = tuple(sign * value for value in axis)
                hit, owner = first_owner(grid, triangles, point, way, -99)
                if hit is None or hit > reach_limit:
                    break
                ends.append((hit, owner))
            if len(ends) == 2 and (best is None or ends[0][0] + ends[1][0] < best[0]):
                best = (ends[0][0] + ends[1][0], ends)
        if best is None:
            return None, []
        names = []
        for _, owner in best[1]:
            name = ("3D 겉면" if owner == -1 else "설계 형상" if owner == DESIGN_OWNER
                    else "막개" if owner is not None and owner < 0
                    else "%s/%s" % (plain_fem_name(shells[owner]["fem"]),
                                    shells[owner].get("mesh") or "?")
                    if owner is not None else "?")
            if name not in names:
                names.append(name)
        return best[0], names

    def leak_spots(samples, outer_weight, total, probes=60):
        """
        바깥으로 간 광선 표본 -> 많이 샌 틈 세 곳 [(자리, 덩어리 광선 중 비율, 폭, 벽)] - 틈을 이룬
        벽 (메시) 쌍마다 모은다 (긴 틈은 자리로 나누면 잘게 흩어진다).
        """
        if not samples:
            return []
        stride = max(1, int(math.ceil(len(samples) / float(probes))))
        picked = samples[::stride]
        probed = sum(weight for _, _, weight in picked) or 1e-9
        groups = {}
        for origin, direction, weight in picked:
            width, point, names = escape_gap(origin, direction)
            if point is None:
                continue
            key = tuple(sorted(names)) or ("?",)
            entry = groups.setdefault(key, [0.0, width, point, names])
            entry[0] += weight
            if width is not None and (entry[1] is None or width < entry[1]):
                entry[1], entry[2] = width, point
        rows = []
        for weight, width, point, names in sorted(groups.values(), key=lambda item: -item[0])[:3]:
            rows.append((point, weight / probed * outer_weight / total, width, names))
        return rows

    def find(number):
        while parent.get(number, number) != number:
            number = parent[number]
        return number

    origin_low, origin_size = voxels.low, voxels.size

    def crossed_piece(origin, direction, reach, own):
        """
        (3.31) 광선이 면 (reach) 에 닿기 전에 지나는 다른 덩어리 - 막히지 않은 칸 중 제 덩어리 (own)
        가 아닌 첫 칸의 덩어리 (바깥이면 outer). 없으면 None.
        """
        if reach is None:
            return None
        step = 0.5 * origin_size
        stop = reach - 0.25 * origin_size
        start = (int(math.floor((origin[0] - origin_low[0]) / origin_size))
                 + nx * int(math.floor((origin[1] - origin_low[1]) / origin_size))
                 + nxy * int(math.floor((origin[2] - origin_low[2]) / origin_size)))
        distance = step
        while distance < stop:
            x = int(math.floor((origin[0] + distance * direction[0] - origin_low[0])
                               / origin_size))
            y = int(math.floor((origin[1] + distance * direction[1] - origin_low[1])
                               / origin_size))
            z = int(math.floor((origin[2] + distance * direction[2] - origin_low[2])
                               / origin_size))
            distance += step
            if not (0 <= x < nx and 0 <= y < ny and 0 <= z < nz):
                return outer
            index = x + nx * y + nxy * z
            if index == start or blocked[index]:
                continue
            value = state_of(index)
            if value != own:
                return value
        return None

    members = {}
    for key, value in state.items():
        if value is not None and value >= 0 and not pieces[value]["opened"]:
            members.setdefault(value, []).append(key)
    if members and (merge_share > 0 or open_share > 0):
        area_of, main_of = {}, {}
        for number, keys in members.items():
            parts, owners = {}, {}
            for key in keys:
                shell = shells[key[0]]
                label = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
                parts[label] = parts.get(label, 0.0) + shell_area(shell)
                owners[label] = (shell["fem"], shell.get("mesh"))
            total = sum(parts.values()) or 1e-9
            area_of[number] = total
            sources[number] = [(label, value / total) for label, value in
                               sorted(parts.items(), key=lambda item: (-item[1], item[0]))]
            main_of[number] = owners[sources[number][0][0]]
        progress.note("서로 보는 공기 덩어리 잇는 중 (%d 덩어리)" % len(members), force=True)
        budget = float(config.get("space_merge_seconds", 180.0))
        started = time.time()
        for number in sorted(members, key=lambda number: (area_of[number], number)):
            if budget > 0 and time.time() - started >= budget:
                unseen += 1
                continue
            keys = members[number]
            # (3.33) 넓은 덩어리는 광선을 더 - 광선 하나가 맡는 벽 넓이가 넓이 기준의 1/8 아래가
            # 되게 (3200 ~ 24000 개). 3200 개로는 벽 100 만 mm2 덩어리의 광선 하나가 300 mm2
            wanted_rays = 3200.0
            least_area = min([value for value in (merge_area, open_area) if value > 0] or [0.0])
            if least_area > 0:
                wanted_rays = max(3200.0, min(24000.0, 8.0 * area_of[number] / least_area))
            per_face = max(8, min(32, int(math.ceil(wanted_rays / len(keys)))))
            directions = hemisphere(per_face)
            step = max(1, int(len(keys) * per_face // wanted_rays))
            row, total, holes, slits, hits = {}, 0.0, 0.0, 0.0, {}
            for key in keys[::step]:
                origin, normal, turn, _ = pending[key]
                rays = [direction for direction in turned(directions, normal, turn)
                        if dot(direction, normal) > 1e-3]
                if not rays:
                    continue
                weight = shell_area(shells[key[0]]) / len(rays)
                for direction in rays:
                    reach, hit = first_owner(grid, triangles, origin, direction, key[0])
                    crossed = None if hit is None else crossed_piece(origin, direction, reach,
                                                                     number)
                    if hit is None:
                        target = outer
                    elif crossed is not None:
                        # (3.31) 면에 닿기 전에 다른 덩어리의 공기 (칸) 를 지남 - 그 덩어리를 본 것.
                        # 칸보다 좁은 입구로만 가운데 통로와 이어진 Baffle 날개 사이 홈은 광선이 통로
                        # (바깥과 이어진 덩어리) 를 지나 건너편 다른 홈의 면에 닿는다 - 3.30 까지는 그
                        # 홈을 본 것으로 세어 홈끼리만 합쳐져 내부 공간이 됐다
                        target = outer if is_open(crossed) else crossed
                    elif hit == DESIGN_OWNER:
                        # (3.20) 설계 면에 닿음 - 그 바로 앞 칸의 덩어리 (모르면 제 덩어리)
                        value = piece_before(origin, direction, reach)
                        if value is None:
                            # (3.33) 닿은 자리 앞 칸이 다 막힌 칸 (벽 · 모서리 옆) - 닿은 자리 바로 앞
                            # 공기에서 면 앞 칸을 찾듯이 (near_state). 좁은 틈을 지난 광선은 틈 바로
                            # 너머 벽에 닿는데, 3.32 까지는 그 자리를 몰라 제 덩어리를 본 것으로 세어
                            # 틈으로만 이어진 두 공간이 서로를 전혀 못 봤다
                            back = min(0.5, 0.5 * reach)
                            value = near_state(tuple(origin[k] + (reach - back) * direction[k]
                                                     for k in range(3)))
                        target = number if value is None or value == cavity else (
                            outer if is_open(value) else value)
                    elif hit < 0:
                        continue
                    else:
                        value = state.get(
                            (hit, 0 if dot(direction, shells[hit]["normal"]) < 0 else 1))
                        if value is None or value == cavity:
                            continue
                        target = outer if is_open(value) else value
                    if target != outer and target in parent:
                        # (3.34) 이미 다른 곳에 합친 덩어리를 봤으면 합친 곳을 본 것 - 넓이 순으로
                        # 보므로 더 좁은 덩어리는 이미 정해졌다. 3.33 까지는 더 좁은 덩어리는 셈만
                        # 해서, 바깥과 합친 작은 덩어리 (베인 사이 홈) 너머로만 바깥을 보는 덩어리 ·
                        # 작은 덩어리를 사이에 둔 두 공간이 따로 남았다
                        target = find(target)
                        if target != outer and target >= 0 and pieces[target]["opened"]:
                            target = outer
                    total += weight
                    # 자기 자신 · 자기보다 좁은 덩어리 (그쪽이 이쪽을 더 많이 본다) 는 셈만
                    if target == number or (target != outer and (
                            area_of[target], target) < (area_of[number], number)):
                        continue
                    if min_opening > 0 and narrow_pass(
                            grid, triangles, origin, normal, direction, key[0], min_opening,
                            end=reach):
                        slits += weight
                        continue
                    if small > 0 and wall_hole(
                            grid, triangles, origin, normal, direction, key[0], small,
                            end=reach, far_margin=0.0 if reach is None else 0.5 * small + 1.0):
                        holes += weight
                        continue
                    row[target] = row.get(target, 0.0) + weight
                    hits[target] = hits.get(target, 0) + 1
                    if target == outer and len(outer_rays.setdefault(number, [])) < 400:
                        outer_rays[number].append((origin, direction, weight))
            if total <= 0.0:
                continue
            views[number] = (dict(row), holes, slits, total)
            single = cavity_part > 0 and sources[number][0][1] >= cavity_part
            choices = []
            # (3.33) 열린 넓이 = 본 비율 x 덩어리 벽 넓이. 한 부품 속 빈 곳 (single) 은 내부끼리는
            # 비율로만 (부품 속은 넓이가 넓어도 그 부품의 것). 광선 4 개 이상이 닿았을 때만
            opening = {}
            for target in sorted(row):
                need = open_share if target == outer else (
                    cavity_share if single else merge_share)
                opening[target] = row[target] / total * area_of[number]
                if need > 0:
                    choices.append((row[target] / total, target, need))
            choices.sort(key=lambda choice: (-choice[0], choice[1]))
            pick, by_area = None, False
            for fraction, target, need in choices:
                if fraction >= need:
                    pick = (fraction, target, need)
                    break
                floor_area = open_area if target == outer else (0.0 if single else merge_area)
                if floor_area > 0 and opening[target] >= floor_area and hits[target] >= 4:
                    pick, by_area = (fraction, target, need), True
                    break
            piece_views[number] = [(target, row[target] / total, opening[target])
                                   for target in sorted(row, key=lambda t: -row[t])]
            if keep and any(name_matches(name, name_candidates(*main_of[number]))
                            for name in keep):
                kept.append((number, choices[0] if choices else None))
                if outer in row:
                    leaks[number] = leak_spots(outer_rays.get(number, []), row[outer], total)
                continue
            if (pick is None or pick[1] != outer) and unmeshed:
                # (3.35) 바깥과 합치지 않은 덩어리 - FEM 에 없는 부품을 빼면 바깥이 보이는가 (다른
                # 내부 공간에 합칠 덩어리도 - 바깥이 먼저)
                cover_rays = hemisphere(8)
                seen_weight, cast_weight, by_name, firsts, seen_rays = 0.0, 0.0, {}, {}, 0
                for key in keys[::max(1, len(keys) // 800)]:
                    origin, normal, turn, _ = pending[key]
                    rays = [direction for direction in turned(cover_rays, normal, turn)
                            if dot(direction, normal) > 1e-3]
                    if not rays:
                        continue
                    weight = shell_area(shells[key[0]]) / len(rays)
                    for direction in rays:
                        cast_weight += weight
                        first_part[0] = None
                        names = through_covers(origin, direction, key[0])
                        if first_part[0] is not None:
                            firsts[first_part[0]] = firsts.get(first_part[0], 0.0) + weight
                        if names:
                            seen_weight += weight
                            seen_rays += 1
                            for name in names:
                                by_name[name] = by_name.get(name, 0.0) + weight
                if cast_weight > 0:
                    # 그 공간의 광선이 처음 닿은 3D 부품 - 무엇이 그 공간을 둘러쌌는지
                    hit_parts[number] = [(name, absent, value / cast_weight) for (name, absent),
                                         value in sorted(firsts.items(),
                                                         key=lambda item: (-item[1], item[0]))[:5]]
                share = seen_weight / cast_weight if cast_weight > 0 else 0.0
                beyond = share * area_of[number]
                cover_seen[number] = (share, beyond)
                if cover_share > 0 and seen_weight > 0 and (
                        share >= cover_share / 3.0 or (
                            cover_area > 0 and beyond >= cover_area / 3.0)):
                    moves = seen_rays >= 4 and (
                        share >= cover_share or (cover_area > 0 and beyond >= cover_area))
                    covers.append((number, share, moves, len(keys), [
                        (name, value / seen_weight) for name, value in sorted(
                            by_name.items(), key=lambda item: (-item[1], item[0]))[:3]], beyond))
                    if moves:
                        pick = (share, outer, cover_share)
                        opening[outer] = share * area_of[number]
            if pick is not None:
                fraction, target, need = pick
                parent[number] = target
                merged.append((number, target, fraction, len(keys)))
                merged_area[number] = (opening[target], by_area, bool(
                    covers and covers[-1][0] == number and covers[-1][2] and target == outer))
                if target == outer:
                    leaks[number] = leak_spots(outer_rays.get(number, []), row[outer], total) \
                        if outer in row else []
                    outer_fraction[number] = fraction
            elif choices and (choices[0][0] * 3.0 >= choices[0][2] or (
                    single and choices[0][1] != outer and choices[0][0] >= merge_share) or (
                    # (3.33) 넓이 기준의 1/3 이상 열린 곳도 알림
                    (open_area if choices[0][1] == outer else merge_area) > 0
                    and opening[choices[0][1]] * 3.0 >= (
                        open_area if choices[0][1] == outer else merge_area))):
                fraction, target, need = choices[0]
                misses.append((number, target, fraction, need, holes / total, slits / total,
                               single and target != outer))
                merged_area[number] = (opening[target], False, False)
                if target == outer:
                    # (3.19) 기준 가까이 바깥을 봤지만 합치지 않은 덩어리도 샌 곳을
                    leaks[number] = leak_spots(outer_rays.get(number, []), row[outer], total)
        for key, value in state.items():
            if value is not None and value >= 0 and value in parent:
                root = find(value)
                state[key] = root
                how[key] = how.get(key, "") + ("+outer" if root == outer else "+merge")
                if root == outer:
                    # (3.17) 요소 진단: 바깥과 바로 합친 덩어리 (사슬을 따라)
                    while parent.get(value, outer) != outer:
                        value = parent[value]
                    came_from[key] = value
    stage("덩어리 잇기")

    # (3.10) 작은 내부 공간 (벽 넓이가 space_join_area 보다 작은 - DCDC 케이스 안 등) 은 둘러싼 큰
    # 내부 공간 (벽이 네 배 이상) 에 넣는다: 그 공간 면의 반대쪽 면이 든 공간 (판의 다른 쪽), 없으면
    # (코팅 쉘 - 반대쪽이 재료 · 외부) 가장 가까운 면의 공간. 큰 내부 공간이 없으면 그대로. 따로 닫힌 공간끼리 한 Enclosure
    # 에 들어도 서로 안 보면 View Factor 는 0 이라 결과는 같고 그룹 수만 준다.
    join_area = max(0.0, float(config.get("space_join_area", 5000.0) or 0.0))
    joined = []
    if join_area > 0:
        spots, walls = {}, {}
        for key, value in state.items():
            if value is not None and value >= 0 and not pieces[value]["opened"]:
                spots.setdefault(value, []).append(key)
                walls[value] = walls.get(value, 0.0) + shell_area(shells[key[0]])
        kept_numbers = set(number for number, _ in kept)
        smalls = sorted((number for number in spots if walls[number] < join_area
                         and number not in kept_numbers),
                        key=lambda number: (walls[number], number))
        # 넣을 곳은 넉넉히 큰 공간 (벽이 space_join_area 의 네 배 이상) - 작은 공간끼리는 그대로
        bigs = set(number for number in spots if walls[number] >= 4.0 * join_area)
        if smalls and bigs:
            reach = 20.0
            buckets = {}
            for number in bigs:
                for key in spots[number]:
                    point = shells[key[0]]["centroid"]
                    buckets.setdefault(tuple(int(math.floor(point[k] / reach))
                                             for k in range(3)), []).append((point, number))
            spread_out = [item for items in buckets.values() for item in items]
            spread_out = spread_out[::max(1, len(spread_out) // 20000)]

            def nearest(point):
                place = tuple(int(math.floor(point[k] / reach)) for k in range(3))
                best = None
                for ring in range(3):
                    for dx in range(-ring, ring + 1):
                        for dy in range(-ring, ring + 1):
                            for dz in range(-ring, ring + 1):
                                if max(abs(dx), abs(dy), abs(dz)) != ring:
                                    continue
                                for other, number in buckets.get(
                                        (place[0] + dx, place[1] + dy, place[2] + dz), ()):
                                    distance = sum((other[k] - point[k]) ** 2 for k in range(3))
                                    if best is None or distance < best[0]:
                                        best = (distance, number)
                    if best is not None:
                        return best[1]
                for other, number in spread_out:
                    distance = sum((other[k] - point[k]) ** 2 for k in range(3))
                    if best is None or distance < best[0]:
                        best = (distance, number)
                return None if best is None else best[1]

            for number in smalls:
                votes, way = {}, "반대쪽 면"
                for key in spots[number]:
                    other = state.get((key[0], 1 - key[1]))
                    if other in bigs:
                        votes[other] = votes.get(other, 0) + 1
                if not votes and pieces[number].get("mouth") and any(
                        max(extent) >= small for _, extent, _ in mouth_groups(
                            voxels, pieces[number]["mouth"])):
                    # (3.25) 바깥 공기와 small_hole_size 보다 넓게 (긴 틈 · 넓은 목) 맞닿은 작은 덩어리
                    # (깊은 베인 사이) 는 바깥 - 거리로 가까운 내부 공간 (벽 건너 하우징 · PCB 상자)
                    # 에 넣지 않는다 (베인이 Internal 에 들던 것). Venting 구멍만 난 작은 상자 안은
                    # 그대로
                    votes, way = {outer: 1}, "바깥 공기와 넓게 맞닿음"
                if not votes:
                    # (0.9.9) 그 공간의 면이 **보는 쪽** 벽 너머의 공간 - 면에서 법선으로 나가 제 공간과
                    # 벽을 지난 첫 빈 칸. 거리로 가까운 내부 공간 (면 뒤쪽 - 판 건너 하우징 안) 에
                    # 넣으면 바닥판 밑면과 그 밑 판 사이 틈이 하우징 안 공간이 됐다
                    keys = spots[number]
                    for key in keys[::max(1, len(keys) // 64)]:
                        origin, normal = pending[key][0], pending[key][1]
                        travelled, found = 0.5 * size, None
                        while travelled < 40.0 * size:
                            index = voxels.index_of(voxels.cell_of(tuple(
                                origin[k] + travelled * normal[k] for k in range(3))))
                            if index is None:
                                found = outer
                                break
                            if not blocked[index]:
                                value = state_of(index)
                                if value != outer and value in parent:
                                    value = find(value)
                                if value != number:
                                    found = outer if is_open(value) else value
                                    break
                            travelled += 0.5 * size
                        if found == outer or found in bigs:
                            votes[found] = votes.get(found, 0) + shell_area(shells[key[0]])
                    if votes:
                        way = "면이 보는 쪽 벽 너머"
                if not votes:
                    way = "가까운 면"
                    keys = spots[number]
                    for key in keys[::max(1, len(keys) // 64)]:
                        other = nearest(shells[key[0]]["centroid"])
                        if other is not None:
                            votes[other] = votes.get(other, 0) + 1
                if not votes:
                    continue
                target = max(sorted(votes), key=lambda value: votes[value])
                parts = {}
                for key in spots[number]:
                    shell = shells[key[0]]
                    label = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
                    parts[label] = parts.get(label, 0.0) + shell_area(shell)
                joined.append((number, target, len(spots[number]), walls[number], way,
                               [(label, value / walls[number]) for label, value in sorted(
                                   parts.items(), key=lambda item: (-item[1], item[0]))]))
                for key in spots[number]:
                    state[key] = target
                    how[key] = how.get(key, "") + "+join"

    # (3.32) space_join - 정답을 아는 곳은 요소 번호로: ["외부", 요소] 면 그 요소 면이 든 내부 공간을
    # 외부로, [요소, 요소, ...] 면 그 요소들 면이 든 내부 공간들을 하나로 (요소 하나의 양면이 다른
    # 내부 공간이면 그 둘을). 공간 번호 (Internal_03) 는 코드 · 모델이 바뀌면 달라지지만 요소 번호는
    # 그대로다
    user_joins = []
    for to_outer, indices, text in config.get("_space_join") or []:
        found = set()
        for index in indices:
            for side in (0, 1):
                value = state.get((index, side))
                if value is not None and value >= 0 and not pieces[value]["opened"]:
                    found.add(value)
        if not found or (len(found) < 2 and not to_outer):
            user_joins.append((text, None, 0, len(found)))
            continue
        if to_outer:
            root = outer
        else:
            counts = {}
            for value in state.values():
                if value in found:
                    counts[value] = counts.get(value, 0) + 1
            root = max(sorted(found), key=lambda number: counts.get(number, 0))
        moved = 0
        for key, value in state.items():
            if value in found and value != root:
                state[key] = root
                how[key] = how.get(key, "") + "+user"
                moved += 1
        user_joins.append((text, root, moved, len(found)))

    # 공간 이름: 구조물 몇 겹 안인지 (바깥에서 지나는 벽 수) 순, 같으면 면 많은 순
    faces, pocket_faces = {}, {}
    for key, value in state.items():
        if value is not None and value >= 0:
            if pieces[value]["opened"]:
                pocket_faces[value] = pocket_faces.get(value, 0) + 1
            else:
                faces[value] = faces.get(value, 0) + 1

    def depth_of(piece):
        if not piece.get("depth"):
            point = voxels.center(voxels.cell_at(piece["cells"][len(piece["cells"]) // 2]))
            piece["depth"] = walls_to_outside(grid, triangles, point, identity)
        return piece["depth"]

    minimum = max(1, int(config.get("internal_min_faces", 20)))
    most = max(1, int(config.get("internal_max_spaces", 30)))
    order = sorted(faces, key=lambda number: (depth_of(pieces[number]), -faces[number],
                                              number))
    names, report, pooled = {}, [], []
    for number in order:
        piece = pieces[number]
        piece["depth"] = depth_of(piece)
        if faces[number] < minimum or len(report) >= most:
            pooled.append(number)
            continue
        names[number] = "%02d" % (len(report) + 1)
        report.append({"label": names[number], "piece": number})
    if pooled or any(value == cavity for value in state.values()):
        for number in pooled:
            names[number] = "Etc"
        report.append({"label": "Etc", "piece": None,
                       "pooled": len(pooled) + (1 if any(
                           value == cavity for value in state.values()) else 0)})
    names[cavity] = "Etc"
    labels = dict((key, names[value]) for key, value in state.items()
                  if value is not None and not is_open(value))
    rims = set()
    for entry in report:
        entry["keys"] = sorted(key for key, name in labels.items() if name == entry["label"])
        entry["voxel"], entry["unknown"] = [], 0
        area = {}
        for key in entry["keys"]:
            shell = shells[key[0]]
            label = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
            area[label] = area.get(label, 0.0) + shell_area(shell)
        total = sum(area.values()) or 1.0
        entry["meshes"] = [(label, value / total) for label, value in
                           sorted(area.items(), key=lambda item: -item[1])]
        number = entry["piece"]
        if number is None:
            continue
        piece = pieces[number]
        entry["depth"] = piece["depth"]
        entry["extent"] = tuple((piece["high"][k] - piece["low"][k] + 1) * size
                                for k in range(3))
        entry["ratio"] = piece["ratio"]
        entry["mouths"] = mouth_groups(voxels, piece["mouth"]) if piece["mouth"] else []
        for center, extent, _ in entry["mouths"]:
            reach = 0.5 * max(extent) + 2.0 * size
            rims.update(index for index, shell in enumerate(shells)
                        if any(sum((point[k] - center[k]) ** 2 for k in range(3))
                               <= reach * reach
                               for point in [shell["centroid"]] + list(shell["corners"])))
    opened = [number for number, piece in enumerate(pieces) if piece["opened"]]
    join_map = dict((item[0], item[1]) for item in joined)
    stage("나머지")
    view_text = {}
    for number, (row, holes, slits, total) in views.items():
        if number not in names:
            continue
        seen_places = {}
        for target, weight in row.items():
            place = "외부" if target == outer or find(target) == outer else names.get(
                find(target), "작은 공간")
            seen_places[place] = seen_places.get(place, 0.0) + weight / total
        view_text[names[number]] = (sorted(seen_places.items(), key=lambda item: -item[1])[:4],
                                    holes / total, slits / total)
    summary_hits = dict((names[number], rows) for number, rows in hit_parts.items()
                        if names.get(number))
    names_of_piece = dict((item[0], names.get(item[0])) for item in covers)
    summary = {
        "times": times,
        "views": view_text,
        "user_joins": [(text, None if root is None else "외부" if root == outer
                        else names.get(root, "?"), moved, spaces)
                       for text, root, moved, spaces in user_joins],
        "size": size, "radius": radius, "hole": closing_size(radius, size), "ratio": ratio,
        "outside": sum(1 for value in state.values() if is_open(value)),
        "opened": len(opened), "hints": hints[:3],
        "filled": getattr(voxels, "filled", 0),
        # (3.23) 설계 형상에서 design_open_size 이상 구멍으로 바깥과 이어져 바깥으로 둔 덩어리
        "through": [(tuple((piece["high"][k] - piece["low"][k] + 1) * size for k in range(3)),
                     sum(1 for key in pending if state.get(key) == number))
                    for number, piece in enumerate(pieces) if piece.get("through")],
        "open_size": open_size,
        "merged": [(tuple((pieces[number]["high"][k] - pieces[number]["low"][k] + 1) * size
                          for k in range(3)), faces_count, "외부" if find(target) == outer
                    else names.get(find(target), "?"), fraction, sources.get(number, []),
                    leaks.get(number, []), merged_area.get(number, (0.0, False, False)))
                   for number, target, fraction, faces_count in sorted(
                       merged, key=lambda item: (-item[3], item[0]))],
        "misses": [(names.get(number) or "%s 에 넣은 작은 공간" % names.get(
                        join_map.get(number), "?"), len(members[number]), sources.get(number, []),
                    "외부" if find(target) == outer else names.get(find(target), "?"),
                    fraction, need, holes, slits, single, leaks.get(number, []),
                    merged_area.get(number, (0.0, False))[0])
                   for number, target, fraction, need, holes, slits, single in sorted(
                       misses, key=lambda item: (-item[2] / item[3], item[0]))],
        "kept": [(names.get(number) or "%s 에 넣은 작은 공간" % names.get(
                      join_map.get(number), "?"), len(members[number]), sources.get(number, []),
                  None if best is None else ("외부" if find(best[1]) == outer
                                             else names.get(find(best[1]), "?")),
                  None if best is None else best[0], leaks.get(number, []))
                 for number, best in kept],
        "joined": [(tuple((pieces[number]["high"][k] - pieces[number]["low"][k] + 1) * size
                          for k in range(3)), faces_count, area,
                    "외부" if target == outer else names.get(target, "?"), way,
                    parts) for number, target, faces_count, area, way, parts in joined],
        "join_area": join_area,
        "merge_area": merge_area, "open_area": open_area,
        "cover_share": cover_share, "hit_parts": summary_hits,
        "cover_seen": dict((names[number], value) for number, value in cover_seen.items()
                           if names.get(number)),
        "covers": [(tuple((pieces[number]["high"][k] - pieces[number]["low"][k] + 1) * size
                          for k in range(3)), faces_count, share, moved, names,
                    names_of_piece.get(number), beyond)
                   for number, share, moved, faces_count, names, beyond in covers],
        "cover_area": cover_area,
        "merge_share": merge_share, "open_share": open_share, "cavity_part": cavity_part,
        "cavity_share": cavity_share, "small_hole": small, "unseen": unseen,
        "min_opening": min_opening,
        "how": dict((name, sum(1 for value in how.values() if value.split("+")[0] == name))
                    for name in ("near", "gap", "spread", "thin", "gap-out", "cavity",
                                 "none")),
    }
    # (3.9) 같은 메시 · 같은 면 방향인데 일부만 외부로 간 곳 - 부품 속 빈 곳 일부만 바깥으로 간
    # 것을 찾게. 면마다 정한 방법 (면 앞 칸 · 틈 · 이웃 면 · 합친 덩어리 ...) 과 함께.
    short = {"near": "면 앞 칸", "gap": "틈 따라", "spread": "이웃 면", "thin": "좁은 틈 공간",
             "gap-out": "좁은 틈 - 바깥 보임", "cavity": "작은 틈", "none": "못 정함"}
    split_counts, outer_reasons, pocket_keys = {}, {}, {}
    for key, value in state.items():
        shell = shells[key[0]]
        group = ("%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?"), key[1])
        place = labels.get(key) or "외부"
        reason = how.get(key, "")
        if value is not None and value >= 0 and pieces[value]["opened"]:
            reason = "넓게 열린 덩어리"
        elif reason.endswith("+outer"):
            reason = "바깥과 합친 덩어리"
        elif reason.endswith("+join"):
            reason = "작은 공간 넣음"
        elif reason.endswith("+user"):
            reason = "space_join"
        elif reason.endswith("+merge"):
            reason = "합친 덩어리"
        else:
            reason = short.get(reason, reason or "?")
        places = split_counts.setdefault(group, {})
        reasons = places.setdefault(place, {})
        reasons[reason] = reasons.get(reason, 0) + 1
        if place == "외부":
            mesh_reasons = outer_reasons.setdefault(group[0], {})
            mesh_reasons[reason] = mesh_reasons.get(reason, 0) + 1
        if value is not None and value >= 0 and pieces[value]["opened"]:
            pocket_keys.setdefault(value, []).append(key)
    splits = []
    for group, places in split_counts.items():
        if "외부" not in places:
            continue
        sizes = sorted(((sum(reasons.values()), place) for place, reasons in places.items()),
                       key=lambda item: (-item[0], item[1]))
        if len(sizes) < 2:
            continue
        whole = sum(count for count, _ in sizes)
        if sizes[1][0] < max(10, 0.05 * whole):
            continue
        splits.append((sizes[1][0], group, [
            (place, count, sorted(places[place].items(), key=lambda item: (-item[1], item[0])))
            for count, place in sizes]))
    splits.sort(key=lambda item: (-item[0], item[1]))
    summary["splits"] = [(group, rows) for _, group, rows in splits]
    summary["outer_reasons"] = outer_reasons
    # (3.10) 바깥과 넓게 이어져 바깥으로 둔 덩어리 - 큰 것부터 (어디인지 · 무슨 부품 사이인지)
    pockets_list = []
    for number in sorted(pocket_keys, key=lambda number: (-len(pocket_keys[number]), number))[:6]:
        piece = pieces[number]
        parts = {}
        for key in pocket_keys[number]:
            shell = shells[key[0]]
            label = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
            parts[label] = parts.get(label, 0.0) + shell_area(shell)
        total = sum(parts.values()) or 1.0
        mouths = mouth_groups(voxels, piece["mouth"], limit=1) if piece["mouth"] else []
        pockets_list.append((
            tuple((piece["high"][k] - piece["low"][k] + 1) * size for k in range(3)),
            len(pocket_keys[number]), piece["ratio"],
            voxels.center(voxels.cell_at(piece["cells"][len(piece["cells"]) // 2])),
            mouths[0][0] if mouths else None,
            [(label, value / total) for label, value in
             sorted(parts.items(), key=lambda item: (-item[1], item[0]))]))
    summary["pockets_list"] = pockets_list
    texts = {}
    for key in pending:
        index, side = key
        if index not in wanted:
            continue
        value = state[key]
        way = {"near": "면 앞 칸", "gap": "틈을 따라가 찾은 칸",
               "spread": "그 면이 보는 면 · 같은 쪽 이웃 면",
               "thin": "칸보다 좁은 틈 - 서로 보는 면끼리, 바깥이 안 보임",
               "gap-out": "칸보다 좁은 틈 - 서로 보는 면끼리, 바깥이 보임",
               "cavity": "사방이 %.0fmm 안에서 막힌 작은 틈" % (3.0 * size),
               "none": "공간을 정하지 못함"}.get(how.get(key, "").split("+")[0], "")
        if "+merge" in how.get(key, ""):
            way += ", 서로 보는 덩어리를 합침"
        if "+join" in how.get(key, ""):
            way += ", 작은 공간이라 둘러싼 공간에 넣음 (space_join_area)"
        if how.get(key, "").endswith("+user"):
            way += ", space_join 으로 정함"
        if value == outer and how.get(key, "").endswith("+outer"):
            piece = came_from.get(key)
            text = ("바깥이 보이는 공기 덩어리 (그 덩어리 면의 광선이 바깥에 %s%.0f%% 이상 닿아"
                    " 바깥과 합침, %s)%s"
                    % ("%.1f%% - 기준 " % (100.0 * outer_fraction[piece])
                       if piece in outer_fraction else "", 100.0 * open_share, way,
                       " - 바깥으로 샌 곳: %s" % leak_text(leaks[piece])
                       if leaks.get(piece) else ""))
        elif value == outer:
            text = ("바깥과 이어진 공간 (%.0fmm 이상 열린 곳으로 바깥과 이어짐, %s)"
                    % (closing_size(radius, size), way))
        elif value == cavity:
            text = "작은 공간 (Etc - %s)" % way
        elif pieces[value]["opened"]:
            text = ("바깥과 넓게 이어진 덩어리 (바깥과 맞닿은 면이 벽의 %.0f%% - %.0f%% 이상) 라"
                    " 바깥 (%s)" % (100.0 * pieces[value]["ratio"], 100.0 * ratio, way))
        else:
            text = ("공간 %s - 구조물 %d 겹 안의 공기 덩어리 (%s)"
                    % (names[value], pieces[value].get("depth") or 1, way))
        texts[key] = text
    summary["pockets"] = len(pocket_faces)
    summary["pocket_faces"] = sum(pocket_faces.values())
    guessed = set(key for key, value in how.items() if value.split("+")[0] != "near")
    # (0.9.12) 전달용 요약 Q 줄: 면 앞 공간을 정한 방법 (틈 따라 · 이웃 면 · 좁은 틈 공간 ...)
    summary["hows"] = dict(how)
    return labels, report, texts, guessed, rims, summary


def internal_enclosures(shells, result, pending, spaces, grid, triangles, partners, config,
                        progress):
    """
    내부 면 (요소의 top / bottom) 을 **서로 복사를 주고받는 무리**로 묶는다 - 무리마다
    Enclosure 하나 (3.1). 무리가 다르면 서로 보지 않으므로 Enclosure 를 나눠도 결과는 같고
    View Factor 계산은 가벼워진다.
      - 같은 닫힌 공간 (공간 나누기의 칸 덩어리) 의 면은 한 무리.
      - 같은 쪽을 보는 이웃 면 (절점을 같이 쓰고 30 도 안) 은 한 무리.
      - 면에서 쏜 광선이 처음 닿은 내부 면과 한 무리 - 공간을 못 정한 면 (좁은 틈) 은
        link_rays 개, 정한 면은 link_rays_known 개 (작은 틈으로 이어진 두 공간을 잇는다).
    작은 무리 (internal_min_faces 면 미만) 와 internal_max_spaces 번째 뒤의 무리는 '기타'
    하나로 모은다 (서로 안 보는 면을 한 Enclosure 에 두는 것은 괜찮다).
    ({면: "01" / "02" / ... / "Etc"}, [무리 정보], {"rays", "stopped", "seconds"})
    """
    started = time.time()
    internal = [key for key in pending if result[key[0]][key[1]] == "internal"]
    index = dict((key, number) for number, key in enumerate(internal))
    parent = list(range(len(internal)))

    def root(item):
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(first, second):
        first, second = root(first), root(second)
        if first != second:
            parent[max(first, second)] = min(first, second)

    anchor = {}
    for key in internal:
        space = spaces.get(key) or 0
        if space >= 2:
            if space in anchor:
                union(index[key], anchor[space])
            else:
                anchor[space] = index[key]
    for key in internal:
        for other in partners(key):
            if other in index:
                union(index[key], index[other])
    many = max(1, int(config.get("link_rays", 8)))
    few = max(0, int(config.get("link_rays_known", 2)))
    budget = float(config.get("link_seconds", 180.0))
    # (3.2) 작은 구멍 (볼트 · Venting 구멍) 너머의 면과는 잇지 않는다 - 구멍으로 보여도 다른 공간
    hole = max(0.0, float(config.get("small_hole_size", 15.0) or 0.0))
    directions = hemisphere(max(many, few, 1))
    rays, stopped, holes = 0, 0, 0
    for done, key in enumerate(internal):
        if budget > 0 and time.time() - started > budget:
            stopped = len(internal) - done
            break
        if done % 2000 == 0 and done:
            progress.note("내부 공간 잇는 중: %d / %d 면" % (done, len(internal)))
        origin, normal, turn, _ = pending[key]
        count = few if (spaces.get(key) or 0) >= 2 else many
        for direction in turned(directions[:count], normal, turn):
            if dot(direction, normal) <= 1e-3:
                continue
            rays += 1
            reach, owner = first_owner(grid, triangles, origin, direction, key[0])
            if owner is None or owner < 0:
                continue
            other = (owner, 0 if dot(direction, shells[owner]["normal"]) < 0 else 1)
            if other not in index or root(index[key]) == root(index[other]):
                continue
            if small_hole(grid, triangles, origin, normal, direction, key[0], hole,
                          end=reach, far_margin=0.5 * hole + 1.0):
                holes += 1
                continue
            union(index[key], index[other])
    groups = {}
    for key in internal:
        groups.setdefault(root(index[key]), []).append(key)
    ordered = sorted(groups.values(), key=lambda keys: (-len(keys), min(keys)))
    minimum = max(1, int(config.get("internal_min_faces", 20)))
    most = max(1, int(config.get("internal_max_spaces", 30)))
    labels, report, rest, pooled = {}, [], [], 0
    for keys in ordered:
        if len(keys) < minimum or len(report) >= most:
            rest.extend(keys)
            pooled += 1
            continue
        label = "%02d" % (len(report) + 1)
        report.append({"label": label, "keys": keys})
    if rest:
        report.append({"label": "Etc", "keys": rest, "pooled": pooled})
    for entry in report:
        for key in entry["keys"]:
            labels[key] = entry["label"]
        entry["voxel"] = sorted(set(spaces.get(key) for key in entry["keys"]
                                    if (spaces.get(key) or 0) >= 2))
        entry["unknown"] = sum(1 for key in entry["keys"] if not spaces.get(key))
        area = {}
        for key in entry["keys"]:
            shell = shells[key[0]]
            name = "%s/%s" % (file_stem(shell["fem"]),
                              shell.get("mesh") or "?")
            area[name] = area.get(name, 0.0) + shell_area(shell)
        total = sum(area.values()) or 1.0
        entry["meshes"] = [(name, value / total) for name, value in
                           sorted(area.items(), key=lambda item: -item[1])]
    return labels, report, {"rays": rays, "stopped": stopped, "holes": holes,
                            "seconds": time.time() - started}


def classify(shells, solids, config, log, patches=None, wanted=None, progress=None,
             solid_fems=None):
    """
    2D 요소마다 (top 판정, bottom 판정). 판정은 "external" / "internal" / "material" /
    "contact" / "design_contact" (patches: 설계 접촉면). wanted 에 든 요소(번호)는 판정
    이유를 classify.details[(번호, 쪽)] 에 남긴다 (explain_elements).

    광선은 **FEM 요소** (2D 요소와 3D 메시의 겉면) 가 막는다 - SST 가 View Factor 를
    계산하는 그 형상이다.

    외부: 면 앞 공간이 바깥과 open_space_size 이상 열린 곳으로 이어져 있다 (Voxels), 또는
    우주로 가는 비율이 external_view 이상이다 (view_fractions). external_view 0 이면 우주가
    보이는 방향이 하나라도 있으면 외부 (any_view).
    """
    phases, clock = [], [time.time()]

    def phase(name):
        now = time.time()
        phases.append("%s %.0f 초" % (name, now - clock[0]))
        clock[0] = now

    with_faces = bool(config.get("solid_faces_block", True))
    triangles, outer, coated = occluders(shells, solids, with_faces)
    log.w("  광선을 막는 면 (FEM): 2D 요소 %d, 3D 겉면 %d (그중 코팅 쉘과 겹친 %d 개는 코팅 쉘로,"
          " 삼각형 %d)" % (len(shells), outer, coated, len(triangles)))
    progress = progress or Progress(log, "", every=1e9)
    progress.note("광선 격자 만드는 중 (삼각형 %d)" % len(triangles), force=True)
    cells = int(config.get("grid_cells", 0) or 0)
    grid = Grid.for_triangles(triangles, cells)
    tets, tet_solid = [], []
    if config.get("skip_inside_material", True):
        for number, corners in enumerate(solids):
            for tet in SOLID_SHAPES[len(corners)][1]:
                tets.append(tuple(corners[k] for k in tet))
                tet_solid.append(number)
    tet_grid = Grid([box_of(tet) for tet in tets], cells or 64) if tets else None
    # Surface Coating 쉘 -> 제 솔리드 요소 (꼭짓점이 같은 겉면을 가진 3D 요소). 그 면을
    # 3D 요소 둘이 같이 쓰면 (맞닿은 두 솔리드 사이 - 절점이 겹친 메시) 양쪽이 다 재료.
    own_solid, solid_keys, sandwiched = {}, {}, set()
    if solids:
        face_owner = {}
        for number, corners in enumerate(solids):
            for face in SOLID_SHAPES[len(corners)][0]:
                key = tuple(sorted(point_key(corners[k]) for k in face))
                face_owner[key] = -1 if key in face_owner else number
        for index, shell in enumerate(shells):
            number = face_owner.get(tuple(sorted(point_key(point)
                                                 for point in shell["corners"])))
            if number is None:
                continue
            if number >= 0:
                own_solid[index] = number
            else:
                sandwiched.add(index)

    def keys_of(number):
        if number not in solid_keys:
            solid_keys[number] = set(point_key(point) for point in solids[number])
        return solid_keys[number]

    def solids_at(point):
        """점을 품은 3D 요소들."""
        if tet_grid is None:
            return set()
        return set(tet_solid[t] for t in tet_grid.at(point) if inside_tet(point, tets[t]))

    gap = float(config.get("contact_gap", 1.0))
    solid_near = 0.5 * gap
    min_elevation = float(config.get("view_min_elevation", 0.5))
    floor = math.sin(math.radians(max(0.0, min_elevation) * 0.999))
    opening = max(0.0, float(config.get("view_min_opening", 1.0)))
    wanted = wanted or set()
    details = classify.details = {}
    contact_grid = None
    if patches:
        contact_grid = Grid([patch["box"] for patch in patches], cells or 64)
        facing_settings = (
            math.cos(math.radians(float(config.get("design_contact_angle", 30.0)))),
            float(config.get("contact_plane_tolerance", 0.1)),
            float(config.get("design_contact_slack", 0.3)),
            float(config.get("design_fem_gap", 10.0) or 0.0))
    phase("격자")

    # 1. 면마다: 재료 안 · 맞닿음 · 설계 접촉. 나머지 면이 우주를 보는지는 아래 2 에서.
    result, pending, reaches = [], {}, {}
    # (3.17) 맞닿음 · 설계 접촉으로 뺀 면 (요소, 그 면 방향, FEM 상대까지 거리) - 둘레에 막을 친다
    curtain_sources, patch_marked, contact_marked = [], {}, {}
    # (0.9.5) contact_pairs
    pair_rules, forced_contact = [], set()
    for entry in config.get("contact_pairs") or []:
        try:
            first, second, distance = "%s" % entry[0], "%s" % entry[1], float(entry[2])
        except (TypeError, ValueError, IndexError):
            log.w("  [주의] contact_pairs 의 %r 를 못 읽음 - [\"메시 A\", \"메시 B\", 거리] 로" % (entry,))
            continue
        if first.strip() and second.strip() and distance > 0:
            pair_rules.append((first, second, distance))
    pair_reach = max([distance for _, _, distance in pair_rules] or [0.0])
    classify.forced_contact = forced_contact
    # (3.7) 맞닿은 면 (FEM 1mm 안 · 설계 접촉) 도 앞 공간의 그룹에 넣는다 (자동 · 지정한 공간)
    join_contact = bool(config.get("contact_faces_in_spaces", False)) and bool(
        space_entries(config)
        or ("%s" % config.get("space_method", "auto")).lower() != "legacy")
    contact_joined = set()
    contact_kinds = {"solid": 0, "shell": 0}
    design_counts = classify.design_counts = {}
    classify.outer_merges = []
    classify.digest = []
    classify.astray_boxes = []
    classify.offset_combos = {}
    classify.touch_partners = {}
    # (0.9.12) 맞닿음으로 뺀 면마다 까닭 - 전달용 요약 K 줄
    why_out = classify.why_out = {}
    classify.misplaced = []
    classify.turned = (0, 0)
    classify.air_gaps = {}
    classify.geometry = classify.compare = classify.launched = None
    # (3.11) 설계 접촉면 위인데 못 뺀 면 - (접촉면 번호, 까닭) 마다 [면 수, 가까운 앞, 먼 앞]
    design_misses = classify.design_misses = {}
    # (3.16) 요소 진단: 설계 접촉면 위인데 빼지 않은 까닭 (wanted 요소만)
    design_notes = classify.design_notes = {}

    # (3.16) 설계 접촉 부품 이름 -> FEM 에 그 부품의 요소가 있는가 (있으면 앞 요소 · 제 요소가 그
    # 부품인지 가린다, 없으면 - FEM 이름이 설계와 다름 - 예전처럼 거리만)
    known_parts = {}
    if patches:
        combos = set((shell["fem"], shell.get("mesh")) for shell in shells)
        for patch in patches:
            for name in patch.get("names") or ():
                key = part_key(name)
                if key and key not in known_parts:
                    known_parts[key] = any(part_matches(name, fem, mesh) for fem, mesh in combos)
    # 요약에: FEM 이름에 없어 부품을 가리지 못한 설계 부품 (그 쌍은 예전처럼 거리만)
    classify.unknown_parts = sorted(set(
        name for patch in (patches or []) for name in patch.get("names") or ()
        if part_key(name) and not known_parts.get(part_key(name))))
    # (3.10) 맞닿음 · 설계 접촉으로 뺀 면 - (메시, 면 방향, 상대) 마다 [면 수, 가까운 거리, 먼 거리]
    contact_by, design_by = {}, {}

    def mesh_label(shell):
        return "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")

    def short_part(name):
        name = re.sub(r"#\d+$", "", ("%s" % name).split("/")[-1]).strip()
        return VERSION_TAIL.sub("", name).strip()[-18:]

    meshes_of = {}
    for shell in shells:
        meshes_of.setdefault(shell["fem"], set()).add(shell.get("mesh"))

    def short_mesh(shell):
        """(0.9.12) FEM 짧은 이름 - 한 FEM 에 메시가 여럿이면 메시 이름."""
        fem = VERSION_TAIL.sub("", plain_fem_name(shell["fem"])).strip()
        if len(meshes_of.get(shell["fem"], ())) > 1 and shell.get("mesh"):
            return ("%s" % shell["mesh"])[-18:]
        return fem[-18:]

    def tally_pair(table, key, distance):
        entry = table.setdefault(key, [0, distance, distance])
        entry[0] += 1
        entry[1] = min(entry[1], distance)
        entry[2] = max(entry[2], distance)
    started = time.time()
    for index, shell in enumerate(shells):
        if index % 2000 == 0 and index:
            spent = time.time() - started
            progress.note("맞닿음 확인: %d / %d 요소, 남은 시간 약 %.0f 분"
                          % (index, len(shells),
                             spent / index * (len(shells) - index) / 60.0))
        if not shell["counted"]:
            result.append([None, None])
            continue
        # 면마다 (방향, 재료 안, 법선 광선이 처음 닿은 거리). 재료 안: 면 앞 0.1 · 0.5 · 1mm
        # (contact_gap 의 반 · 전부) 의 점이 3D 요소 안인가.
        #   코팅 쉘 (제 솔리드가 있음): 제 솔리드 쪽 면은 재료 안. 바깥쪽 면은 **다른** 솔리드
        #     (제 솔리드와 절점을 같이 쓰지 않는 요소) 안일 때만 - 육면체 메시의 휜 곡면에서는
        #     바깥쪽 0.1mm 점이 제 솔리드 안으로 잡히지만, 0.5t 판처럼 얇은 다른 솔리드가
        #     붙어 있으면 그 판 안으로 잡힌다.
        #   그 밖의 쉘: 점 하나라도 안이면. 두 면 다 안이면 1mm 까지 안인 쪽만.
        offset = max(1e-3, min(0.1, 0.05 * shell["size"]))
        depths = (offset, max(offset, 0.5 * gap), max(offset, gap))
        own = own_solid.get(index)
        material, why = [False, False], ["", ""]
        if index in sandwiched:
            material = [True, True]
            why = ["양쪽이 3D 요소 (맞닿은 두 솔리드 사이의 면)"] * 2
        elif own is not None:
            middle = tuple(sum(point[k] for point in solids[own]) / len(solids[own])
                           for k in range(3))
            inward = 0 if dot(shell["normal"], sub(middle, shell["centroid"])) > 0 else 1
            material[inward], why[inward] = True, "제 솔리드 쪽"
            sign = 1.0 if inward == 1 else -1.0
            for depth in depths:
                probe = tuple(shell["centroid"][k] + sign * depth * shell["normal"][k]
                              for k in range(3))
                if any(number != own and not (keys_of(number) & keys_of(own))
                       for number in solids_at(probe)):
                    material[1 - inward] = True
                    why[1 - inward] = "면 앞 %.2fmm 가 다른 3D 요소 안" % depth
                    break
        else:
            inside = []
            for sign in (1.0, -1.0):
                inside.append([bool(solids_at(tuple(
                    shell["centroid"][k] + sign * depth * shell["normal"][k]
                    for k in range(3)))) for depth in depths])
            material = [any(found) for found in inside]
            if all(material) and any(found[-1] for found in inside):
                material = [found[-1] for found in inside]
            why = ["면 앞 %s 가 3D 요소 안" % " · ".join(
                "%.2fmm" % depth for depth, hit in zip(depths, found) if hit)
                for found in inside]
        # 맞닿음 광선: 코팅 쉘은 면 0.01mm 뒤 (제 솔리드 안) 에서 쏴 코팅 쉘과 딱 겹친 다른
        # 2D 요소 (붙은 판을 그 면에 그린 쉘) 도 잡는다. 그 밖의 쉘은 0.5mm 보다 가까운 3D
        # 겉면은 치지 않는다 (재료 안 검사가 맡음).
        sides, starts = [], []
        for side, sign in enumerate((1.0, -1.0)):
            normal = tuple(sign * value for value in shell["normal"])
            back = 0.01 if own is not None else -1e-4
            start = tuple(shell["centroid"][k] - back * normal[k] for k in range(3))
            starts.append((start, back))
            if material[side]:
                sides.append((normal, True, None))
                continue
            hit = first_hit(grid, triangles, start, normal, index,
                            solid_near=0.0 if own is not None else solid_near)
            # 거리는 지금까지처럼 면 1e-4 앞에서 잰 값 (contact_gap 경계가 그대로이게)
            sides.append((normal, False,
                          None if hit is None else max(0.0, hit - back - 1e-4)))
        # (0.9.5) contact_pairs: 이 두 메시 사이는 적어 준 거리까지 맞닿음
        gap_for = [gap, gap]
        if pair_rules:
            mine = name_candidates(shell["fem"], shell.get("mesh"))
            for side, (normal, material, reach) in enumerate(sides):
                if material or reach is None or not gap < reach <= pair_reach:
                    continue
                _, owner = first_owner(grid, triangles, starts[side][0], normal, index,
                                       0.0 if own is not None else solid_near)
                if owner is None or owner < 0:
                    continue
                theirs = name_candidates(shells[owner]["fem"], shells[owner].get("mesh"))
                for first, second, distance in pair_rules:
                    if reach <= distance and (
                            (name_matches(first, mine) and name_matches(second, theirs)) or (
                                name_matches(second, mine) and name_matches(first, theirs))):
                        gap_for[side] = distance
                        forced_contact.add((index, side))
                        break
        causes, missed = [None, None], []

        def partner(k, name, index=index, shell=shell, starts=starts, sides=sides,
                    own=own):
            """
            (3.16) 쪽 k 의 앞에 처음 닿은 요소가 name 부품인가 - (맞음, 그 요소 부품 이름). 그
            이름이 FEM 어디에도 없으면 (FEM 이름이 설계와 다름) 가릴 수 없어 예전처럼 믿는다.
            앞이 3D 겉면 (코팅 없는 솔리드) 이어도 어느 부품인지 몰라 믿는다.
            """
            if not known_parts.get(part_key(name)):
                return True, ""
            _, owner = first_owner(grid, triangles, starts[k][0], sides[k][0], index,
                                   0.0 if own is not None else solid_near)
            if owner is None:
                return False, "?"
            if owner < 0:
                return True, "3D 겉면"
            other = shells[owner]
            label = "%s/%s" % (plain_fem_name(other["fem"]), other.get("mesh") or "?")
            return part_matches(name, other["fem"], other.get("mesh")), label

        def belongs(name, shell=shell):
            """(3.16) 이 요소가 name 부품인가 - 그 이름이 FEM 에 없으면 가릴 수 없어 믿는다."""
            if not known_parts.get(part_key(name)):
                return True
            return part_matches(name, shell["fem"], shell.get("mesh"))

        facing = design_facing(shell, sides, patches, contact_grid,
                               facing_settings, causes, missed, partner, belongs) \
            if contact_grid is not None else (False, False)
        for number, reason, hit, label, k in missed:
            entry = design_misses.setdefault((number, reason), [0, hit, hit, {}])
            entry[0] += 1
            if hit is not None:
                entry[1] = hit if entry[1] is None else min(entry[1], hit)
                entry[2] = hit if entry[2] is None else max(entry[2], hit)
            if label:
                entry[3][label] = entry[3].get(label, 0) + 1
            if index in wanted and not facing[k]:
                design_notes[(index, k)] = (
                    "설계 접촉면 ('%s' - '%s') 위지만 %s%s - 빼지 않음"
                    % (patches[number]["names"][0], patches[number]["names"][1], reason,
                       " (앞 %.2fmm 에 %s)" % (hit, label) if hit is not None and label
                       else " (앞 %.2fmm)" % hit if hit is not None else ""))
        verdicts = []
        for side, (normal, material, reach) in enumerate(sides):
            if material:
                verdicts.append("material")
                if index in wanted:
                    details[(index, side)] = why[side]
                continue
            origin = tuple(shell["centroid"][k] + 1e-4 * normal[k] for k in range(3))
            turn = (index * 0.6180339887 + 0.5 * side) % 1.0 * 2.0 * math.pi
            width = min(opening, 0.4 * shell["size"])
            if join_contact and ((reach is not None and reach <= gap_for[side])
                                 or facing[side]):
                pending[(index, side)] = (origin, normal, turn, width)
                reaches[(index, side)] = reach
                contact_joined.add((index, side))
            if reach is not None and reach <= gap_for[side]:
                verdicts.append("contact")
                # (3.27) contact_basis design 이면 3D 모델로 다시 본다
                contact_marked[(index, side)] = ((origin, normal, turn, width), reach)
                curtain_sources.append((index, normal, reach))
                _, owner = first_owner(grid, triangles, starts[side][0], normal, index,
                                       0.0 if own is not None else solid_near)
                contact_kinds["solid" if owner == -1 else "shell"] += 1
                tally_pair(contact_by, (mesh_label(shell), side,
                                        "3D 겉면" if owner == -1 else mesh_label(shells[owner])
                                        if owner is not None else "?"), reach)
                why_out[(index, side)] = ("FEM", "3D 겉면" if owner == -1 else short_mesh(
                    shells[owner]) if owner is not None else "?", reach)
                if index in wanted:
                    what = "3D 요소 겉면" if owner == -1 else (
                        "Element %s (%s)" % (shells[owner].get("label"),
                                             shells[owner]["fem"])
                        if owner is not None else "?")
                    details[(index, side)] = ("법선 %.2fmm 앞에 %s (%s %.1fmm 안)"
                                              % (reach, what, "contact_pairs" if (
                                                  index, side) in forced_contact
                                                  else "contact_gap", gap_for[side]))
                continue
            if facing[side]:
                verdicts.append("design_contact")
                # (3.26) 설계 형상으로 다시 볼 수 있게 (3D 모델에서 실제로 떨어졌으면 되돌림)
                patch_marked[(index, side)] = ((origin, normal, turn, width), reach)
                if reach is not None:
                    curtain_sources.append((index, normal, reach))
                design_counts[causes[side][0]] = design_counts.get(causes[side][0], 0) + 1
                tally_pair(design_by, (mesh_label(shell), side, " - ".join(
                    patches[causes[side][0]]["names"])), abs(causes[side][1]))
                why_out[(index, side)] = ("접촉면", " - ".join(
                    short_part(name) for name in patches[causes[side][0]]["names"][:2]),
                    abs(causes[side][1]))
                if index in wanted:
                    number, height = causes[side]
                    patch = patches[number]
                    ahead = "재료 안"
                    if reach is not None:
                        _, owner = first_owner(grid, triangles, starts[side][0], normal,
                                               index, 0.0 if own is not None else solid_near)
                        ahead = "%.2fmm 에 %s 요소" % (reach, "3D 겉면" if owner == -1 else (
                            "%s/%s" % (plain_fem_name(shells[owner]["fem"]),
                                       shells[owner].get("mesh") or "?")
                            if owner is not None else "?"))
                    unknown = [name for name in patch["names"]
                               if not known_parts.get(part_key(name))]
                    details[(index, side)] = (
                        "구조 모델에서 '%s' 와 '%s' 가 맞닿은 면을 향함, 접촉면에서 %.2fmm"
                        " (두께 한도 %.1f / %.1fmm, nx_bolt_scan_contacts.csv), FEM 에서 앞 %s%s"
                        % (patch["names"][0], patch["names"][1], abs(height),
                           patch["limits"][0], patch["limits"][1], ahead,
                           " - '%s' 는 FEM 파일 · 메시 이름에 없어 앞 요소의 부품을 가리지 못함"
                           " (거리만)" % "', '".join(unknown) if unknown else ""))
                continue
            verdicts.append(None)
            pending[(index, side)] = (origin, normal, turn, width)
            reaches[(index, side)] = reach
        result.append(verdicts)
    phase("맞닿음")
    if contact_joined:
        log.w("  맞닿은 면 %d 개도 앞 공간의 그룹에 넣음 (contact_faces_in_spaces) - 아래 '빼는 면' 의"
              " 맞닿음 · 설계 접촉 수에는 그대로 셈" % len(contact_joined))
    log.w("  빼는 면: 맞닿음 %d (법선 %.1fmm 안에 2D 요소 %d, 3D 겉면 %d), 재료 안 %d, 설계 접촉 %d"
          % (contact_kinds["solid"] + contact_kinds["shell"], gap, contact_kinds["shell"],
             contact_kinds["solid"],
             sum(verdicts.count("material") for verdicts in result),
             sum(verdicts.count("design_contact") for verdicts in result)))

    # (3.17) 맞닿은 곳의 FEM 틈 막기 - 맞닿음 · 설계 접촉으로 뺀 면 무리의 둘레 모서리마다 그
    # 면에서 FEM 상대까지 (틈) 를 가로지르는 사각형 (close_openings 막개처럼 공간 나누기 · 광선에만).
    # 설계에서는 맞닿아 막힌 곳이라 그 틈으로는 빛이 새지 않는다.
    classify.curtains = (0, 0)
    if curtain_sources and not join_contact and config.get("contact_curtains", True):
        made = contact_curtains(shells, curtain_sources)
        if made:
            triangles.extend(made)
            grid = Grid.for_triangles(triangles, cells)
            classify.curtains = (len(curtain_sources), len(made) // 2)
            log.w("  맞닿은 곳의 FEM 틈 막음 (contact_curtains): 맞닿음 · 설계 접촉으로 뺀 면 %d 개의"
                  " 둘레 %d 곳 - 그 틈으로는 광선이 바깥 · 다른 공간으로 새지 않음"
                  % classify.curtains)
        phase("맞닿은 틈 막기")

    # (3.3) close_openings: [x, y, z, 반지름] 자리에 보이지 않는 막개 (구) - 공간 나누기 · 우주로
    # 가는 광선 · 공간 잇기에만 쓴다 (FEM 에는 없는 커넥터 자리 · 렌즈 같은 곳을 막는다).
    closers = []
    for entry in config.get("close_openings") or []:
        try:
            x, y, z, radius = [float(value) for value in list(entry)[:4]]
        except (TypeError, ValueError):
            log.w("  [주의] close_openings 의 %r 를 못 읽음 - [x, y, z, 반지름] 으로" % (entry,))
            continue
        if radius > 0:
            closers.append((x, y, z, radius))
    if closers:
        for x, y, z, radius in closers:
            triangles.extend(sphere_triangles((x, y, z), radius))
        grid = Grid.for_triangles(triangles, cells)
        log.w("  막은 곳 (close_openings) %d 개: %s" % (len(closers), ", ".join(
            "(%.0f, %.0f, %.0f) 반지름 %.0fmm" % closer for closer in closers)))
        phase("막개")

    # 이웃 면 (절점을 같이 쓰는 요소의 면)
    by_corner = {}
    for index, shell in enumerate(shells):
        for corner in shell["corners"]:
            by_corner.setdefault(point_key(corner), []).append(index)

    def neighbours(index):
        near = set()
        for corner in shells[index]["corners"]:
            near.update(by_corner.get(point_key(corner), ()))
        near.discard(index)
        return near

    partner_cache = {}

    def partners(key):
        """같은 쪽을 보는 이웃 면들 (절점을 같이 쓰고 30 도 안)."""
        if key not in partner_cache:
            normal = pending[key][1]
            partner_cache[key] = [
                (other, other_side) for other in neighbours(key[0])
                for other_side in (0, 1) if (other, other_side) in pending
                and dot(pending[(other, other_side)][1], normal) >= 0.866]
        return partner_cache[key]

    # 2. 외부 / 내부
    threshold = float(config.get("external_view", 0.01) or 0.0)
    spaces, opening_cells, pockets, near_necks, deepest = {}, set(), [], [], {}
    pocket_info = {}
    small_view, narrow_view, leaky, narrow_front = set(), set(), set(), set()
    unknown = set()
    declared = space_entries(config)
    classify.declared = bool(declared)
    method = "declared" if declared else (
        "legacy" if ("%s" % config.get("space_method", "auto")).lower() == "legacy"
        else "auto")
    classify.method = method
    if not declared:
        # 벽 부품으로 공간을 지정하려면 (3.5) - 쓸 수 있는 이름
        counts = {}
        for shell in shells:
            name = plain_fem_name(shell["fem"])
            counts[name] = counts.get(name, 0) + 1
        if len(counts) <= 3:
            # FEM 이 몇 개뿐이면 (한 FEM 에 부품 여럿) 메시 이름으로
            counts = {}
            for shell in shells:
                name = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
                counts[name] = counts.get(name, 0) + 1
        log.w("  (3.5) 내부 공간을 벽 부품으로 지정하려면 spaces 에 이름 (요소 수): %s%s"
              % (", ".join("%s %d" % (name, counts[name]) for name in
                           sorted(counts, key=lambda name: (-counts[name], name))[:15]),
                 " 외 %d" % (len(counts) - 15) if len(counts) > 15 else ""))
    if declared:
        # (3.5) 지정한 공간: 벽 부품으로 둘러싸인 곳이 그 내부 공간, 어느 공간에도 안 들면 외부
        labels, report, texts, guessed = declared_spaces(
            shells, solids, solid_fems or [], pending, config, closers, wanted, progress)
        by_mesh = {}
        for key in pending:
            index, side = key
            name = labels.get(key)
            result[index][side] = "internal" if name else "external"
            if not name:
                shell = shells[index]
                mesh = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
                by_mesh[mesh] = by_mesh.get(mesh, 0) + 1
            if index in wanted:
                details[key] = texts.get(key, "")
        narrow_view = set(guessed)
        hole = float(config.get("space_hole_size", 50.0) or 0.0)
        share = float(config.get("space_wall_share", 0.8))
        log.w("  공간 지정 (spaces, 3.5) - 공간마다 벽 부품만 놓고 바깥에서 채워 (%s) 채워지지"
              " 않는 곳이 그 공간 안. 여러 공간 안이면 가장 안쪽, 어느 공간에도 안 들면 외부:"
              % ("%.0fmm 보다 작은 구멍은 막힌 것으로" % hole if hole > 0
                 else "구멍을 막지 않고"))
        for entry in report:
            walls = ", ".join("%s %d" % item for item in entry["matched"][:4]) + (
                " 외 %d" % (len(entry["matched"]) - 4) if len(entry["matched"]) > 4 else "")
            if entry.get("solid_faces"):
                walls += "%s3D 겉면 %d" % (", " if walls else "", entry["solid_faces"])
            if entry["inside"]:
                tops = sum(1 for _, side in entry["keys"] if side == 0)
                log.w("    %s: 안 약 %s mm (칸 %.0fmm) - 안의 면 %d (top %d / bottom %d)"
                      % (entry["label"], " x ".join("%.0f" % value
                                                     for value in entry["extent"]),
                         entry["size"], len(entry["keys"]), tops,
                         len(entry["keys"]) - tops))
            else:
                log.w("    %s: 안이 없음 - 내부 면 0" % entry["label"])
            log.w("        벽 (요소 수): %s" % (walls or "없음"))
            for wall in entry["missing"]:
                log.w("        [주의] 벽 '%s' 에 맞는 요소가 없음 - FEM 이름 · 메시 이름을"
                      " 확인하세요 (위 '쓸 수 있는 이름' 은 spaces 를 비우고 돌리면 나옴)" % wall)
            if entry["matched"] and not entry["inside"]:
                log.w("        [주의] 벽이 닫히지 않음 - 바깥에서 채우면 안까지 들어감. %s"
                      % ("구멍을 약 %.0fmm 까지 막으면 닫힘 (\"space_hole_size\": %.0f) 또는"
                         " 빠진 벽 부품을 넣으세요" % (entry["needed"], entry["needed"])
                         if entry["needed"] else
                         "빠진 벽 부품 (덮개 · 판) 을 넣으세요"))
            if entry["guessed"]:
                log.w("        칸으로 못 정해 광선 (면 앞 26 방향 중 %.0f%% 이상이 벽이면 안) 으로"
                      " 가른 면 %d ([RAD]_Check_Narrow)" % (share * 100.0, entry["guessed"]))
        external_count = sum(1 for key in pending if key not in labels)
        log.w("  외부 %d 면, 내부 %d 면" % (external_count, len(pending) - external_count))
        if by_mesh:
            log.w("  외부로 둔 면 - 메시마다 (면 많은 순):")
            for mesh in sorted(by_mesh, key=lambda name: (-by_mesh[name], name))[:8]:
                log.w("    %-36s %6d" % (mesh[:36], by_mesh[mesh]))
            if len(by_mesh) > 8:
                log.w("    나머지 메시 %d 개, 면 %d" % (len(by_mesh) - 8, sum(
                    by_mesh[mesh] for mesh in sorted(
                        by_mesh, key=lambda name: (-by_mesh[name], name))[8:])))
        classify.stats = {"declared": len(report), "guessed": len(guessed)}
        classify.enclosures = labels
        classify.enclosure_report = [entry for entry in report if entry["keys"]]
        classify.link = {}
        phase("지정한 공간")
    elif method == "auto":
        # (3.6) 공간 = 구조물로 둘러싸인 공기 덩어리
        # (3.20) space_geometry: design - 공간은 설계 형상 (3D 구조 모델) 으로 나눈다. FEM 은
        # 중립면 · 안쪽 면으로 메시를 만들어 3D 에서 맞닿은 부품 사이에 틈 (샛길) 이 생긴다. 설계
        # 바디 (겉면 + 속) 를 칸 · 광선의 벽으로 더하고, 요소 면은 제 부품 재료를 지난 공기에서 본다.
        space_pending, space_reaches = pending, reaches
        space_triangles, space_grid, fill, starts = triangles, grid, None, None
        fem_labels, launch_notes, fem_view, unmeshed, see_through = None, {}, None, None, None
        alone, meshed = [], {}
        classify.geometry = ("fem", "space_geometry: fem")
        if ("%s" % config.get("space_geometry", "design")).lower() == "design":
            shape, why = design_shape(config, log)
            if shape is None:
                classify.geometry = ("fem", why)
                log.w("  공간: FEM 형상으로 (설계 형상을 못 씀 - %s)" % why)
            else:
                design_tris = shape["triangles"]
                # (3.28) FEM 영역 (+ design_space_margin) 밖 3D 부품은 뺀다 - 큰 top assembly 면 칸
                # (space_cells_limit) 이 커져 좁은 틈이 거칠어진다. 걸친 부품은 통째로 둔다
                margin = float(config.get("design_space_margin", 100.0) or 0.0)
                if margin > 0 and shells:
                    fem_low = [min(point[k] for shell in shells for point in shell["corners"]) - margin
                               for k in range(3)]
                    fem_high = [max(point[k] for shell in shells for point in shell["corners"])
                                + margin for k in range(3)]
                    boxes = {}
                    for a, e1, e2, owner in design_tris:
                        for point in (a, tuple(a[k] + e1[k] for k in range(3)),
                                      tuple(a[k] + e2[k] for k in range(3))):
                            low, high = boxes.setdefault(owner, ([point[0], point[1], point[2]],
                                                                 [point[0], point[1], point[2]]))
                            for k in range(3):
                                if point[k] < low[k]:
                                    low[k] = point[k]
                                elif point[k] > high[k]:
                                    high[k] = point[k]
                    far = set(owner for owner, (low, high) in boxes.items()
                              if any(high[k] < fem_low[k] or low[k] > fem_high[k] for k in range(3)))
                    if far:
                        design_tris = [tri for tri in design_tris if tri[3] not in far]
                        log.w("    FEM 영역 (+%.0fmm) 밖 3D 부품 %d 개는 공간에서 뺌 (design_space_margin)"
                              % (margin, len(far)))
                # (3.22) 바디마다 닫혔는지 - 닫힌 바디만 속을 메우고, 시트 바디 (열린 모서리가
                # 많은 것) 는 공간의 벽으로만 쓰고 요소 면 자리 찾기 (재료 안 · 밖) 에서는 뺀다
                pieces = design_pieces(design_tris)
                sheets = set()
                open_parts = {}
                for owner, members, closed, share in pieces:
                    if closed:
                        continue
                    kind_of = "sheet" if share >= SHEET_EDGE_SHARE else "crack"
                    open_parts.setdefault(kind_of, set()).add(owner)
                    if kind_of == "sheet":
                        sheets.update(members)
                launch_tris = ([tri for number, tri in enumerate(design_tris)
                                if number not in sheets] if sheets else design_tris)
                design_grid = Grid.for_triangles(launch_tris, cells)
                # (0.9.6) 삼각형 방향을 형상으로 다시 본다 - 재료 속 · 밖은 방향으로 가리므로
                open_owners = set(owner for owner, _, closed, _ in pieces if not closed)
                position = (dict((number, place) for place, number in enumerate(
                    number for number in range(len(design_tris)) if number not in sheets))
                    if sheets else None)
                bodies = [(owner, members if position is None else
                           [position[number] for number in members])
                          for owner, members, closed, _ in pieces
                          if closed and owner not in open_owners]
                flips, flipped_whole, flipped_part = outward_flips(launch_tris, design_grid, bodies)
                if flips:
                    turned_names = sorted(set(
                        shape["parts"][launch_tris[number][3]] for number in flips
                        if 0 <= launch_tris[number][3] < len(shape["parts"])))
                    swap = dict((id(launch_tris[number]), None) for number in flips)
                    for number in flips:
                        a, e1, e2, owner = launch_tris[number]
                        launch_tris[number] = (a, e2, e1, owner)
                    if launch_tris is not design_tris:
                        for number, tri in enumerate(design_tris):
                            if id(tri) in swap:
                                design_tris[number] = (tri[0], tri[2], tri[1], tri[3])
                    log.w("    [주의] 삼각형이 안쪽을 보던 3D 바디 %d 개를 바로잡음 (통째 %d, 일부 %d - 삼각형"
                          " %d 개): %s%s" % (flipped_whole + flipped_part, flipped_whole,
                                            flipped_part, len(flips),
                                            ", ".join(name[-28:] for name in turned_names[:6]),
                                            " 외" if len(turned_names) > 6 else ""))
                classify.turned = (flipped_whole + flipped_part, len(flips))
                normals = [unit(cross(tri[1], tri[2])) or (0.0, 0.0, 0.0) for tri in launch_tris]
                back = float(config.get("design_launch_back", 1.0))
                reach_limit = float(config.get("design_launch_limit", 30.0))
                touch = max(0.0, float(config.get("design_touch_gap", 0.3) or 0.0))
                # (3.28) 곡면끼리 맞닿은 곳 (핀과 구멍 · 둥근 링) 은 두 면을 따로 삼각형으로 나눠 각각
                # design_facet_tolerance 만큼 어긋날 수 있다 - 맞닿음 틈을 그 두 배보다 작게 두지 않는다
                if touch > 0:
                    touch = max(touch, 2.0 * float(config.get("design_facet_tolerance", 0.3) or 0.0))
                parts = shape["parts"]

                def part_name(owner):
                    return parts[owner] if 0 <= owner < len(parts) else "?"

                # (0.9.8) 볼트 · 와셔 · 너트 (스캔의 bolt · hardware) - 그 밑 면은 빼지 않는다
                fasteners = frozenset(
                    number for number, kind_of in enumerate(shape.get("categories") or [])
                    if kind_of in ("bolt", "hardware")) \
                    if not config.get("fastener_contact", False) else frozenset()

                # (3.16 과 같은 규칙) 설계 형상에서 맞닿아도 FEM 에서 그 앞 요소가 그 부품일
                # 때만 뺀다 - 설계 부품이 FEM 보다 넓은 곳은 FEM 이 보는 대로
                fem_combos = set((shell["fem"], shell.get("mesh")) for shell in shells)
                fem_known = {}
                fem_gap = float(config.get("design_fem_gap", 10.0) or 0.0)

                def fem_agrees(index, origin, normal, distance, other, beyond=None):
                    if other not in fem_known:
                        fem_known[other] = any(part_matches(other, fem, mesh)
                                               for fem, mesh in fem_combos)
                    reach_fem, owner = first_owner(grid, triangles, origin, normal, index)
                    found = shells[owner] if owner is not None and owner >= 0 else None
                    label = ("%s/%s" % (plain_fem_name(found["fem"]), found.get("mesh") or "?")
                             if found else "")
                    if reach_fem is None:
                        return False, reach_fem, "앞이 빔"
                    if reach_fem > distance + touch + fem_gap:
                        # (3.22) 멀어도 그 앞 요소가 상대 부품이고 설계에서 그 부품 재료 속 (광선이
                        # 상대 부품을 나오기 전) 이면 같은 것 - 안쪽 면 메시로 상대 부품 요소가
                        # 재료 건너편에 있는 곳 (벽 밑에 깔린 판 요소 등)
                        if (beyond is not None and found and fem_known[other]
                                and reach_fem <= beyond + max(touch, 1.0)
                                and part_matches(other, found["fem"], found.get("mesh"))):
                            return True, reach_fem, label
                        # (3.22) FEM 에 없는 부품 (설계에만 - 받침 · 와셔 등) 이고 FEM 광선이 그
                        # 부품 두께를 다 지나도록 아무것도 못 만나면 FEM 은 그 부품을 모를 뿐 -
                        # 설계대로 맞닿음
                        if (beyond is not None and not fem_known[other]
                                and reach_fem >= beyond - max(touch, 0.5)):
                            return True, reach_fem, "FEM 에 없는 부품"
                        return False, reach_fem, "FEM 상대가 멂"
                    if found is None or not fem_known[other]:
                        return True, reach_fem, ""
                    return part_matches(other, found["fem"], found.get("mesh")), reach_fem, label

                # (3.26) 설계 접촉면 (스캔 접촉면 · 이름) 으로 뺀 면을 3D 모델로 다시 본다 - 제 재료를
                # 나와 design_near_gap (1mm) 보다 긴 공기가 있으면 실제로는 떨어진 곳 (같은 FEM 안
                # 다른 부품 - PCB1 FEM 안 DCDC 처럼 - 이 접촉면 윤곽 · 두께 한도 안에 든 것) 이라
                # 되돌려 공간에 넣는다
                near_gap = float(config.get("design_near_gap", 1.0) or 0.0)
                reopened, held = {}, 0
                basis_design = ("%s" % config.get("contact_basis", "design")).lower() == "design"
                # (3.27) contact_basis design: FEM 법선 contact_gap 안 맞닿음도 3D 모델로 - 설계 부품과
                # 이름이 맞는 메시만 (MLI 처럼 FEM 에만 있는 부품은 3D 로 볼 수 없어 FEM 대로)
                in_design = {}
                fem_meshes = {}
                for shell in shells:
                    fem_meshes.setdefault(shell["fem"], set()).add(shell.get("mesh"))

                def own_parts(shell):
                    """
                    (3.27) 요소의 제 설계 부품 번호들 - 메시 이름에 맞는 부품, 없으면 FEM 파일 이름에
                    맞는 부품이 하나뿐일 때만 (하위 어셈블리 FEM - PCB1 안 DCDC · 보드 - 은 어느 부품
                    요소인지 몰라 비움: 같은 FEM 안 다른 부품과 맞닿음을 제 재료로 보지 않게).
                    """
                    combo = (shell["fem"], shell.get("mesh"))
                    if combo not in in_design:
                        by_mesh = frozenset(number for number, name in enumerate(parts)
                                            if part_matches(name, "", combo[1]))
                        by_file = frozenset(number for number, name in enumerate(parts)
                                            if part_matches(name, combo[0], None))
                        # (0.9.14) FEM 파일 이름이 3D 부품 여럿에 맞아도 그 FEM 에 메시가 하나뿐이면 그 메시가
                        # 부품들을 한 덩어리로 메시한 것 (Baffle 통 + 따로 끼운 베인 링) - 다 제 재료. 메시가
                        # 여럿이면 (PCB1 FEM 안 DCDC · 보드) 어느 부품 요소인지 몰라 예전처럼 비움
                        single = len(fem_meshes.get(combo[0], ())) <= 1
                        in_design[combo] = (by_mesh, by_mesh or (
                            by_file if len(by_file) == 1 or single else frozenset()),
                            bool(by_mesh or by_file))
                    return in_design[combo][1]

                def designed(shell):
                    own_parts(shell)
                    return in_design[(shell["fem"], shell.get("mesh"))][2]

                # (3.28 · 3.30) FEM 과 3D 의 자리 맞춤 점검 - 이름은 3D 부품에 맞지만 요소 대부분이 그
                # 부품 재료 위 · 속에 있지 않은 메시 (좌표계 · 설계 버전 · 이름이 엇갈림) 는 3D 판정을
                # 믿을 수 없어 FEM 에만 있는 메시처럼 (FEM 요소를 공간의 벽으로, 맞닿음은 FEM 대로) 본다
                samples = {}
                for table in (pending, contact_marked, patch_marked):
                    for key in table:
                        shell = shells[key[0]]
                        if own_parts(shell):
                            samples.setdefault((shell["fem"], shell.get("mesh")), set()).add(key[0])
                astray, astray_combos = [], set()
                astray_boxes = classify.astray_boxes = []
                offset_combos = classify.offset_combos = {}

                def lead_of(shell):
                    """(0.9.10) 제 3D 부품 밖에 놓인 메시의 요소면 (찾을 거리, 제 부품들)."""
                    combo = (shell["fem"], shell.get("mesh"))
                    if combo not in offset_combos:
                        return None
                    # (0.9.11) 건너뛸 공기는 그 메시가 제 부품에서 떨어진 거리 (표본 중앙값) 만큼만 -
                    # design_fem_gap (10mm) 까지 건너뛰면 계단 · 꺾인 판에서 면 앞의 진짜 공기를 건너
                    # 제 부품의 다른 자리 너머로 갔다
                    offset = offset_combos[combo]
                    return (min(fem_gap, offset + max(0.5, 0.5 * offset)), own_parts(shell))
                for combo, indices in sorted(samples.items(), key=lambda item: "%s" % (item[0],)):
                    if len(indices) < 10:
                        continue
                    ordered = sorted(indices)
                    picked = ordered[::max(1, len(ordered) // 40)]
                    good = 0
                    inside_of = {}
                    near_own = []
                    for index in picked:
                        shell = shells[index]
                        own = own_parts(shell)
                        seen = {}
                        crossed = set()
                        for normal in (shell["normal"], tuple(-v for v in shell["normal"])):
                            seen.clear()
                            crossed.update(design_launch(
                                design_grid, launch_tris, normals, shell["centroid"], normal,
                                back, reach_limit, touch, own, seen)[3])
                            crossed.update(seen.get("started", ()))
                        if own & crossed:
                            good += 1
                        # (0.9.10) 제 부품 겉면 밖이지만 가까운가 - 요소가 어느 재료 속도 아니고 한쪽으로
                        # design_fem_gap 안에서 제 부품에 듦 (면 뒤 back 에서 재므로 back 보다 가까이
                        # 떨어진 메시는 위에서 '제 재료 속' 으로 세어진다 - 그래서 따로 센다)
                        for normal in (shell["normal"], tuple(-v for v in shell["normal"])):
                            seen.clear()
                            design_launch(design_grid, launch_tris, normals, shell["centroid"],
                                          normal, 0.0, reach_limit, touch, own, seen,
                                          (fem_gap, own))
                            if "lead" in seen and not seen.get("started"):
                                near_own.append(seen["lead"])
                                break
                        # (0.9.7) 그 요소가 실제로 든 3D 재료 (없으면 공기)
                        for part in (crossed or [None]):
                            inside_of[part] = inside_of.get(part, 0) + 1
                    if len(near_own) >= 0.5 * len(picked):
                        # (0.9.10) 제 3D 부품에서 조금 떨어져 놓인 메시 - 어긋난 메시가 아니라, 요소 면이
                        # 제 부품에 드는 자리부터 3D 로 본다 (맞닿음 · 공간 모두)
                        near_own.sort()
                        offset_combos[combo] = near_own[len(near_own) // 2]
                        continue
                    if good < 0.5 * len(picked):
                        # (0.9.7) 전달용 요약 P 줄: FEM 메시의 상자와 이름이 맞은 3D 부품의 상자
                        own = own_parts(shells[ordered[0]])
                        fem_box = box_of([point for index in ordered
                                          for point in shells[index]["corners"]])
                        part_points = [point for a, e1, e2, owner in design_tris if owner in own
                                       for point in (a, tuple(a[k] + e1[k] for k in range(3)),
                                                     tuple(a[k] + e2[k] for k in range(3)))]
                        astray_boxes.append((
                            plain_fem_name(combo[0]), fem_box,
                            ", ".join(part_name(owner) for owner in sorted(own)[:2]),
                            box_of(part_points) if part_points else None, len(part_points) // 3,
                            sorted(((count, "공기" if part is None else part_name(part))
                                    for part, count in inside_of.items()), reverse=True)[:3]))
                        astray_combos.add(combo)
                        astray.append(("%s/%s" % (plain_fem_name(combo[0]), combo[1] or "?"),
                                       len(picked), good))
                        in_design[combo] = (frozenset(), frozenset(), False)
                classify.astray = astray
                if offset_combos:
                    log.w("    FEM 요소가 제 3D 부품 겉면에서 조금 떨어져 놓인 메시 %d 개 (FEM 을 다른 두께 · 다른"
                          " 자리의 판으로 만든 것 - 요소 면이 제 부품에 드는 자리부터 3D 로 봄): %s"
                          % (len(offset_combos), ", ".join(
                              "%s/%s 약 %.1fmm" % (plain_fem_name(combo[0])[-24:], combo[1] or "?",
                                                 distance)
                              for combo, distance in sorted(
                                  offset_combos.items(), key=lambda item: "%s" % (item[0],))[:5])))
                if astray:
                    log.w("    [주의] 이름은 3D 부품에 맞지만 요소가 그 부품 재료와 겹치지 않는 메시 %d 개"
                          " (좌표계 · 설계 버전 · 이름이 엇갈렸는지 보세요) - FEM 에만 있는 메시처럼 봄"
                          " (FEM 요소가 공간의 벽, 맞닿음은 FEM 대로): %s"
                          % (len(astray), ", ".join("%s (표본 %d 중 %d)" % (label[-36:], total, good)
                                                    for label, total, good in astray[:5])))

                def astray_partner(index, normal, reach):
                    """(3.30) FEM 에서 맞닿은 앞 요소가 3D 와 어긋난 메시인가."""
                    if not astray_combos or reach is None:
                        return False
                    _, owner = first_owner(grid, triangles, shells[index]["centroid"], normal, index)
                    if owner is None or owner < 0:
                        return False
                    return (shells[owner]["fem"], shells[owner].get("mesh")) in astray_combos

                # (0.9.15) 요소 진단: 요소 면에서 쏜 3D 광선이 지난 부품 (들고 나는 거리) · 제 부품 · 바깥까지
                # 여섯 방향으로 지나는 3D 부품 - 판정 까닭을 짐작하지 않고 그대로 본다
                traces = classify.traces = {}
                for index in sorted(wanted):
                    shell = shells[index]
                    own = own_parts(shell)
                    lead = lead_of(shell)
                    traces[(index, -1)] = [
                        "가운데 (%.1f, %.1f, %.1f), 법선 (%.2f, %.2f, %.2f)" % (
                            tuple(shell["centroid"]) + tuple(shell["normal"])),
                        "제 부품 (3D): %s%s%s" % (
                            ", ".join(part_name(number)[-30:] for number in sorted(own)[:4])
                            or "모름", "" if designed(shell) else " - 메시 이름이 3D 부품에 안 맞음",
                            " · 떨어진 메시 %.1fmm 까지 공기 건너뜀" % lead[0] if lead else "")]
                    for side in (0, 1):
                        normal = shell["normal"] if side == 0 else tuple(-v for v in shell["normal"])
                        start = tuple(shell["centroid"][k] - back * normal[k] for k in range(3))
                        found = []
                        for t, number in segment_hits(design_grid, launch_tris, start, normal,
                                                      back + reach_limit):
                            along = dot(normals[number], normal)
                            if abs(along) < 1e-9:
                                continue
                            found.append((t - back, launch_tris[number][3], along > 0.0))
                        found.sort(key=lambda event: (round(event[0], 6), not event[2]))
                        steps = ["%.1f %s %s" % (distance, part_name(owner)[-22:],
                                                 "나감" if out else "듦")
                                 for distance, owner, out in found[:8]]
                        traces[(index, side)] = [
                            "3D 광선 (면 뒤 %.1fmm 부터): %s" % (back, " · ".join(steps) or "아무것도 안 만남")]
                        # 여섯 축으로 바깥까지 지나는 3D 부품 (들어가는 곳만) - 내부 공간이면 무엇이 막았는지
                        point = tuple(shell["centroid"][k] + 0.5 * normal[k] for k in range(3))
                        ways = []
                        for axis_name, axis in (("+X", (1.0, 0.0, 0.0)), ("-X", (-1.0, 0.0, 0.0)),
                                                ("+Y", (0.0, 1.0, 0.0)), ("-Y", (0.0, -1.0, 0.0)),
                                                ("+Z", (0.0, 0.0, 1.0)), ("-Z", (0.0, 0.0, -1.0))):
                            entered = []
                            for t, number in segment_hits(design_grid, launch_tris, point, axis,
                                                          1.0e5):
                                if dot(normals[number], axis) < -1e-9:
                                    name = part_name(launch_tris[number][3])[-18:]
                                    if not entered or entered[-1][1] != name:
                                        entered.append((t, name))
                            ways.append((len(entered), axis_name, entered))
                        ways.sort(key=lambda item: item[0])
                        traces[(index, side)].append("바깥까지 3D 부품: %s" % " | ".join(
                            "%s %s" % (axis_name, ", ".join("%s %.0f" % (name, t)
                                                            for t, name in entered[:4])
                                       or "바로 바깥") for _, axis_name, entered in ways[:3]))
                recheck = dict(patch_marked) if config.get("design_contact_check", True) else {}
                if basis_design:
                    recheck.update((key, value) for key, value in contact_marked.items()
                                   if designed(shells[key[0]]))
                # (0.9.12) K 줄: 3D 로 다시 보지 않은 까닭 - 메시 이름이 3D 부품에 안 맞음 등
                for key in contact_marked:
                    if key not in recheck and key in why_out:
                        why_out[key] = why_out[key][:3] + (
                            "3D 못 봄: 이름" if not designed(shells[key[0]]) else "3D 못 봄",)
                if recheck:
                    for key, (entry, reach) in sorted(recheck.items()):
                        index, side = key
                        if not designed(shells[index]) and (
                                shells[index]["fem"], shells[index].get("mesh")) in astray_combos:
                            if key in why_out:
                                why_out[key] = why_out[key][:3] + ("3D 못 봄: 어긋난 메시",)
                            continue
                        if astray_partner(index, entry[1], reach) or key in forced_contact:
                            if key in why_out:
                                why_out[key] = why_out[key][:3] + (
                                    "contact_pairs" if key in forced_contact
                                    else "상대가 어긋난 메시",)
                            continue        # (0.9.5) contact_pairs 로 정한 맞닿음은 그대로
                        apart, gap = apart_in_design(
                            design_grid, launch_tris, normals, shells[index]["centroid"],
                            entry[1], back, reach_limit, touch, near_gap,
                            own_parts(shells[index]) | fasteners, lead_of(shells[index]),
                            fem_gap)
                        if not apart:
                            if key in why_out:
                                why_out[key] = why_out[key][:3] + ("3D 도 맞닿음",)
                            continue
                        # (3.31) 가운데 한 점만으로 되돌리지 않는다 - 3D 의 볼트 · 핀 · 커넥터 구멍
                        # (FEM 은 메움) 위에 가운데가 놓인 요소는 가운데만 떨어져 보인다. 요소 안
                        # 꼭짓점 쪽 점들까지 떨어진 쪽이 더 많을 때만
                        votes = [0, 0]
                        for sample in element_samples(shells[index]):
                            votes[apart_in_design(design_grid, launch_tris, normals, sample,
                                                  entry[1], back, reach_limit, touch, near_gap,
                                                  own_parts(shells[index]) | fasteners,
                                                  lead_of(shells[index]), fem_gap)[0]] += 1
                        if votes[1] + 1 <= votes[0]:
                            held += 1
                            if key in why_out:
                                why_out[key] = why_out[key][:3] + ("3D 도 대부분 맞닿음",)
                            if index in wanted:
                                details[key] = ("맞닿음 · 설계 접촉면 - 3D 모델에서 가운데는 떨어져"
                                                " 보이지만 요소 안 %d 점 중 %d 점은 맞닿음 (구멍 위"
                                                " 등) - 그대로 뺌" % (sum(votes), votes[0]))
                            continue
                        result[index][side] = None
                        pending[key] = entry
                        reaches[key] = reach
                        label = mesh_label(shells[index])
                        reopened[label] = reopened.get(label, 0) + 1
                        if index in wanted:
                            details[key] = ("맞닿음 · 설계 접촉면으로 뺐지만 3D 모델에서는 떨어짐 - 제 재료를"
                                            " 나와 공기 %s (design_near_gap %.1fmm 너머) - 되돌림"
                                            % ("%.2fmm" % gap if gap is not None else "끝까지",
                                               near_gap))
                if reopened:
                    log.w("    맞닿음 · 설계 접촉면으로 뺐지만 3D 모델에서 떨어진 면 %d 개는 빼지 않고"
                          " 공간에 넣음 (공기 %.1fmm 넘게 - design_near_gap, design_contact_check ·"
                          " contact_basis): %s"
                          % (sum(reopened.values()), near_gap, ", ".join(
                              "%s %d" % (name[-36:], count) for name, count in sorted(
                                  reopened.items(), key=lambda item: -item[1])[:5])))
                if held:
                    log.w("    가운데만 3D 에서 떨어져 보이고 요소 대부분은 맞닿은 면 %d 개는 그대로 뺌"
                          " (3D 의 볼트 · 핀 · 커넥터 구멍 위 등)" % held)
                classify.reopened = sum(reopened.values())
                classify.held = held
                starts, touched, at_fem = {}, [], set()
                if fasteners:
                    log.w("    볼트 · 와셔 · 너트 %d 개 (3D) 밑 면은 맞닿음으로 빼지 않음 (fastener_contact) - 그"
                          " 부품을 지난 공기의 공간에" % len(fasteners))
                air_gaps = classify.air_gaps = {}
                launched = {"air": 0, "touch": 0, "none": 0, "fem": 0}
                space_pending, space_reaches = dict(pending), dict(reaches)
                for key in list(pending):
                    index, side = key
                    origin, normal, turn, width = pending[key]
                    center = shells[index]["centroid"]
                    # (0.9.8) 볼트 · 와셔는 제 재료처럼 지나간다 - 그 밑 면은 맞닿음이 아니라 그 너머 공기
                    own = own_parts(shells[index]) | fasteners
                    lead = lead_of(shells[index])
                    seen_main = {}
                    kind, distance, extra, crossed, beyond = design_launch(
                        design_grid, launch_tris, normals, center, normal, back, reach_limit,
                        touch, own, seen_main, lead, fem_gap)
                    if fasteners and kind in ("air", None) and any(
                            part in fasteners for part in crossed):
                        # (0.9.9) 그 볼트가 다른 구조물의 구멍 속이면 구조물끼리 맞닿은 자리
                        seat = fastener_seat(design_grid, launch_tris, normals, center, normal,
                                             back, reach_limit, own_parts(shells[index]),
                                             fasteners)
                        if seat is not None:
                            launched["seat"] = launched.get("seat", 0) + 1
                            touched.append((key, 0.0, part_name(seat),
                                            " (볼트 구멍 자리 - 볼트 둘레가 그 부품)"))
                            continue
                    if kind == "touch":
                        # (3.31) 가운데가 맞닿으면 요소 안 꼭짓점 쪽 점들과 함께 많은 쪽으로 - 맞닿은
                        # 곳 둘레에 걸친 요소는 넓이가 많은 쪽을 따른다 (3.30 까지는 한 점이라도
                        # 공기를 보면 공기 - 접촉면 경계 · 구멍 둘레 요소가 그룹에 남았다)
                        # 반반이면 (벽 밑에 반쯤 깔린 요소) 3.30 처럼 공기
                        airs, touches = [], 0
                        for sample in element_samples(shells[index]):
                            trial = design_launch(design_grid, launch_tris, normals, sample,
                                                  normal, back, reach_limit, touch, own, None,
                                                  lead, fem_gap)
                            if trial[0] == "air":
                                airs.append((sample, trial))
                            elif trial[0] == "touch":
                                touches += 1
                        if airs and len(airs) >= touches:
                            center = airs[0][0]
                            kind, distance, extra, crossed, beyond = airs[0][1]
                    elif kind != "air":
                        # 가운데가 설계 재료 속이면 요소 안 다른 자리 (꼭짓점 쪽) 에서 - 반쯤 벽 밑에
                        # 든 요소도 드러난 쪽의 공기를 본다
                        for sample in element_samples(shells[index]):
                            trial = design_launch(design_grid, launch_tris, normals, sample,
                                                  normal, back, reach_limit, touch, own, None,
                                                  lead, fem_gap)
                            if trial[0] == "air":
                                center = sample
                                kind, distance, extra, crossed, beyond = trial
                                break
                    passed = (" ('%s' 재료를 지나)" % "', '".join(part_name(part)
                                                              for part in crossed[:2])
                              if crossed else "")
                    if kind == "air":
                        point = tuple(center[k] + distance * normal[k] for k in range(3))
                        starts[key] = point
                        space_pending[key] = (point, normal, turn, width)
                        space_reaches[key] = extra
                        launched["air"] += 1
                        if fasteners and any(part in fasteners for part in crossed):
                            launched["fastener"] = launched.get("fastener", 0) + 1
                        if extra is not None:
                            # (0.9.5) 3D 에서 그 면 앞 공기의 길이 (다음 부품까지) - 전달용 요약에
                            length = 2.0 * extra if extra <= 1.0 else extra + 1.0
                            if length <= 10.0:
                                air_gaps[key] = length
                        if index in wanted:
                            launch_notes[key] = ("설계 형상: 면 앞 %.1fmm 공기에서 봄%s"
                                                 % (distance, passed))
                    elif kind == "touch" and touch > 0 and (basis_design or fem_agrees(
                            index, origin, normal, distance, part_name(extra), beyond)[0]):
                        touched.append((key, distance, part_name(extra), passed))
                        if seen_main.get("behind") or seen_main.get("deep"):
                            # (0.9.11) 면 뒤에서 제 부품을 나와 바로 든 맞닿음 (요소가 상대 재료 속)
                            launched["behind"] = launched.get("behind", 0) + 1
                            if index in wanted:
                                launch_notes[key] = ("요소가 '%s' 재료 속 - 면 뒤에서 제 부품을 나와 바로"
                                                     " 그 부품에 듦" % part_name(extra))
                    elif kind == "touch" and touch > 0:
                        launched["fem"] += 1
                        at_fem.add(key)
                        if index in wanted:
                            _, reach_fem, label = fem_agrees(index, origin, normal, distance,
                                                             part_name(extra), beyond)
                            launch_notes[key] = (
                                "설계 형상에서는 면 앞 %.2fmm 에서 '%s' 에 맞닿지만 FEM 에서 그 앞이 그"
                                " 부품이 아님 (%s) - FEM 자리에서 봄"
                                % (distance, part_name(extra), label or (
                                    "앞 %.2fmm" % reach_fem if reach_fem is not None
                                    else "앞이 빔")))
                    else:
                        launched["none"] += 1
                        at_fem.add(key)
                        if index in wanted:
                            launch_notes[key] = ("설계 형상: 면 앞 %.0fmm 안에 공기가 없음 (설계"
                                                 " 재료 속%s) - FEM 자리에서 봄"
                                                 % (reach_limit, passed))
                touch_partners = classify.touch_partners = {}
                for key, distance, other, passed in touched:
                    index, side = key
                    short = re.sub(r"#\d+$", "", ("%s" % other).split("/")[-1]).strip()
                    short = VERSION_TAIL.sub("", short).strip()
                    touch_partners[short] = touch_partners.get(short, 0) + 1
                    for table in (pending, reaches, space_pending, space_reaches):
                        table.pop(key, None)
                    result[index][side] = "design_contact"
                    launched["touch"] += 1
                    why_out[key] = ("3D", short, distance)
                    if index in wanted:
                        details[key] = ("설계 형상에서 맞닿음 - 면 앞 %.2fmm 에서 '%s' 에 듦%s"
                                        " (design_touch_gap %.1fmm)"
                                        % (distance, other, passed, touch))
                classify.geometry = ("design", "")
                classify.launched = launched
                classify.misplaced = list(shape.get("misplaced") or [])
                if classify.misplaced:
                    log.w("  [주의] 자리를 맞추지 못해 쓰지 않은 3D 부품 %d 개 (삼각형이 부품 상자에 들지"
                          " 않음 - 그 부품과 맞닿은 면은 3D 로 가릴 수 없음): %s%s"
                          % (len(classify.misplaced),
                             ", ".join(name[-32:] for name in classify.misplaced[:6]),
                             " 외" if len(classify.misplaced) > 6 else ""))
                log.w("  공간: 설계 형상 (3.20) - 부품 %d 개, 삼각형 %d 개 (UF Facet, %.1f 초)%s%s"
                      % (len(parts), len(design_tris), shape["seconds"],
                         ", 한도 %d 에서 멈춤 (design_facet_limit)" % shape["limit"]
                         if shape.get("limit") else "",
                         ", 다른 부품을 감싼 속이 찬 바디는 뺌 (포락): %s"
                         % ", ".join(name[-32:] for name in shape["envelopes"][:4])
                         if shape["envelopes"] else ""))
                if open_parts:
                    # (3.22) 닫히지 않은 바디 - 시트는 벽으로만, 틈 난 바디는 속을 메우지 않음
                    log.w("    닫히지 않은 설계 바디: %s"
                          % ", ".join("%s %d 개 (%s)" % (
                              "시트 (공간 벽으로만, 요소 면 자리 찾기에서 뺌)" if kind_of == "sheet"
                              else "틈 있는 솔리드 (속을 칸에서 메우지 않음)",
                              len(owners), ", ".join(part_name(owner)[-28:]
                                                    for owner in sorted(owners)[:4]))
                              for kind_of, owners in sorted(open_parts.items(),
                                                            key=lambda item: item[0] != "sheet")))
                log.w("    요소 면은 제 부품 재료를 지난 공기에서 봄: 공기 %d, 설계에서 맞닿아 뺌 %d"
                      " (design_touch_gap %.1fmm - FEM 에서도 그 부품이 앞에 있음, Check_Contact),"
                      " 설계에서 맞닿았지만 FEM 앞은 다른 부품 · 빔 %d 와 재료 속에서 공기를 못 찾음 %d"
                      " (둘 다 FEM 자리에서)" % (launched["air"], launched["touch"], touch,
                                            launched["fem"], launched["none"]))
                phase("설계 형상 · 요소 면 자리")
                if config.get("space_compare", False):
                    fem_labels = structure_spaces(shells, pending, reaches, partners, triangles,
                                                  grid, config, set(), progress)[0]
                    phase("공간 나누기 (FEM 형상 - 비교)")
                walls_from = ("%s" % config.get("space_walls", "both")).lower()
                matched = {}
                for shell in shells:
                    combo = (shell["fem"], shell.get("mesh"))
                    if combo not in matched:
                        # (3.30) 3D 와 어긋난 메시도 FEM 요소를 벽으로
                        matched[combo] = combo not in astray_combos and any(
                            part_matches(name, combo[0], combo[1]) for name in parts)
                alone = sorted("%s/%s" % (plain_fem_name(fem), mesh or "?")
                               for (fem, mesh), found in matched.items() if not found)
                if walls_from == "design":
                    # (3.24) 공간의 벽은 3D 구조 모델 (설계 바디) 만 - FEM 이상화 (메운 볼트 ·
                    # 커넥터 구멍, 중립면 · 안쪽 면, 넓힌 판) 는 공간 모양을 바꾸지 않는다. 설계
                    # 부품과 이름이 맞지 않는 FEM 메시 (MLI · 설계에 없는 부품) 만 FEM 요소를 벽으로
                    space_triangles = [tri for tri in triangles if tri[3] >= 0 and not matched[
                        (shells[tri[3]]["fem"], shells[tri[3]].get("mesh"))]]
                    log.w("    공간의 벽: 3D 구조 모델 (space_walls: design - FEM 이상화는 공간 모양을"
                          " 바꾸지 않음)%s"
                          % (", 설계 부품과 이름이 맞지 않거나 3D 와 어긋난 FEM 메시 %d 개는 FEM 요소도"
                             " 벽: %s%s"
                             % (len(alone), ", ".join(name[-36:] for name in alone[:5]),
                                " 외" if len(alone) > 5 else "") if alone else ""))
                else:
                    # (0.9.3) 기본: 3D 구조 모델과 FEM 요소 둘 다 벽 - 열린 곳은 3D 에서도 FEM 에서도
                    # 열린 곳. 3D 는 FEM 판 사이 틈을 막고, FEM 은 이상화로 메운 3D 의 구멍 (볼트 ·
                    # 커넥터 자리) 을 막는다 (해석 모델에서 복사가 못 지나는 곳)
                    space_triangles = [tri for tri in triangles if tri[3] >= 0]
                    log.w("    공간의 벽: 3D 구조 모델과 FEM 요소 둘 다 (space_walls: both - 3D 에서도"
                          " FEM 에서도 열린 곳만 열린 곳)%s"
                          % (", 설계 부품과 이름이 맞지 않거나 3D 와 어긋난 FEM 메시 %d 개: %s%s"
                             % (len(alone), ", ".join(name[-36:] for name in alone[:5]),
                                " 외" if len(alone) > 5 else "") if alone else ""))
                # (3.35) FEM 에 없는 설계 부품 (이름이 맞는 FEM 메시가 없음) 의 삼각형 {번호: 이름}
                # (0.9.3) 부품 이름 자체 (경로의 끝) 가 FEM · 메시 이름에 맞아야 FEM 에 있는 부품 -
                # 하위 어셈블리 이름만 맞는 부품 ('Baffle 어셈블리/Baffle_Cover' - 어셈블리 FEM 은
                # 있지만 덮개는 메시가 없음) 은 FEM 에 있다고 보지 않는다. 정말 요소가 있는 부품이면
                # 그 요소가 광선을 막는다 (through_covers 의 FEM 검사)
                combos = set((shell["fem"], shell.get("mesh")) for shell in shells)
                see_names = config.get("see_through_parts") or []
                see_names = [see_names] if not isinstance(see_names, (list, tuple)) \
                    else list(see_names)
                see_names = ["%s" % name for name in see_names if name is not None and "%s" % name]
                see_through = set(combo for combo in combos if any(
                    name_matches(name, name_candidates(*combo)) for name in see_names))
                meshed = {}
                for _, _, _, part_owner in design_tris:
                    if part_owner not in meshed:
                        whole = part_name(part_owner)
                        last = [segment for segment in whole.split("/") if segment.strip()][-1:]
                        tail = last[0] if last else whole
                        lowered = [text.lower() for text in (
                            whole, tail, VERSION_TAIL.sub("", tail).strip())]
                        meshed[part_owner] = any(
                            part_matches(tail, fem, mesh) for fem, mesh in combos) and not any(
                            name_matches(name, lowered) for name in see_names)
                unmeshed = dict((len(space_triangles) + position,
                                 (part_name(tri[3]), not meshed[tri[3]]))
                                for position, tri in enumerate(design_tris))
                space_triangles += [
                    (a, e1, e2, DESIGN_OWNER) for a, e1, e2, _ in design_tris]
                space_grid = Grid.for_triangles(space_triangles, cells)
                fill = solid_filler(design_tris, pieces)
                fem_view = (at_fem, grid, triangles)
        labels, report, texts, guessed, rims, summary = structure_spaces(
            shells, space_pending, space_reaches, partners, space_triangles, space_grid, config,
            wanted, progress, fill=fill, starts=starts, fem_view=fem_view, unmeshed=unmeshed,
            see_through=see_through)
        if fill is not None:
            log.w("    설계 바디 속을 칸에서 메움: %d 칸 (겉면 칸 밖)" % summary.get("filled", 0))
        by_mesh = {}
        for key in pending:
            index, side = key
            name = labels.get(key)
            result[index][side] = "internal" if name else "external"
            if not name:
                shell = shells[index]
                mesh = "%s/%s" % (plain_fem_name(shell["fem"]), shell.get("mesh") or "?")
                by_mesh[mesh] = by_mesh.get(mesh, 0) + 1
            if index in wanted:
                details[key] = texts.get(key, "") + (
                    " - " + launch_notes[key] if key in launch_notes else "")
        classify.compare = None
        if fem_labels is not None:
            # (3.20) FEM 형상으로 나눴다면 - 외부 / 내부가 바뀐 면을 메시 · 면 방향마다
            moved, same, flips = {}, 0, {}
            for key in pending:
                before = "내부" if fem_labels.get(key) else "외부"
                after = "내부" if labels.get(key) else "외부"
                if before == after:
                    same += 1
                    continue
                way = "%s → %s" % (before, after)
                flips[way] = flips.get(way, 0) + 1
                entry = moved.setdefault((mesh_label(shells[key[0]]), key[1]), {})
                entry[way] = entry.get(way, 0) + 1
            classify.compare = (same, flips, sorted(
                moved.items(), key=lambda item: (-sum(item[1].values()), item[0])))
        narrow_view = set(guessed)
        opening_cells.update(rims)
        log.w("  공간 나누기 (3.6) - 공간 = 구조물로 둘러싸인 공기 덩어리: 모든 요소를 칸 (%.0fmm) 에"
              " 놓고 바깥에서 채워 (%.0fmm 보다 작은 구멍 · 틈은 막힌 것으로) 채워지지 않는 덩어리"
              "마다 내부 공간. 바깥과 넓게 맞닿은 덩어리 (맞닿은 면이 벽의 %.0f%% 이상 - 판 사이 ·"
              " 바깥의 홈) 는 바깥"
              % (summary["size"], summary["hole"], summary["ratio"] * 100.0))
        external_count = sum(1 for key in pending if key not in labels)
        log.w("    외부: 면 %d (바깥과 넓게 이어져 바깥으로 둔 덩어리 %d 곳의 면 %d 포함)"
              % (external_count, summary["pockets"], summary["pocket_faces"]))
        if summary.get("through"):
            # (3.23) 설계 형상: 진짜 구멍 (design_open_size 이상) 으로 바깥과 이어진 덩어리
            log.w("    설계 형상에서 %.0fmm 이상 구멍으로 바깥과 이어져 바깥으로 둔 덩어리 %d 곳"
                  " (Baffle 날개 너머 등 - 우주로 가는 비율과 상관없이, design_open_size): %s"
                  % (summary["open_size"], len(summary["through"]), ", ".join(
                      "약 %s mm 면 %d" % (" x ".join("%.0f" % value for value in extent), count)
                      for extent, count in summary["through"][:4])))
        for entry in report:
            tops = sum(1 for _, side in entry["keys"] if side == 0)
            if entry.get("piece") is None:
                log.w("    Etc: 작은 공간 %d 개 (면 %d 미만 · 사방이 막힌 작은 틈), 면 %d"
                      % (entry.get("pooled", 0), int(config.get("internal_min_faces", 20)),
                         len(entry["keys"])))
                continue
            log.w("    %s: 구조물 %d 겹 안, 약 %s mm - 면 %d (top %d / bottom %d)"
                  % (entry["label"], entry.get("depth") or 1, " x ".join(
                      "%.0f" % value for value in entry["extent"]), len(entry["keys"]),
                     tops, len(entry["keys"]) - tops))
            seen = (summary.get("views") or {}).get(entry["label"])
            if seen:
                # (3.32) 그 공간 면의 광선이 닿은 곳 (자기 · 더 작은 덩어리는 빼고) - 합치는 기준은
                # 외부 space_open_share · 내부 space_merge_share
                places, holes, slits = seen
                log.w("        광선이 본 곳: %s%s" % (
                    ", ".join("%s %.1f%%" % (place, 100.0 * share) for place, share in places)
                    or "다른 곳 없음 (자기 안만)",
                    "".join([", 작은 구멍 너머 %.1f%% 뺌" % (100.0 * holes) if holes >= 0.001 else "",
                             ", 좁은 틈 너머 %.1f%% 뺌" % (100.0 * slits) if slits >= 0.001 else ""])))
            struck = (summary.get("hit_parts") or {}).get(entry["label"])
            if struck:
                # (3.35) 그 공간 면의 광선이 처음 닿은 3D 부품 - 무엇이 그 공간을 닫았는지
                log.w("        광선이 닿은 부품: %s" % ", ".join(
                    "%s %.0f%%%s" % (name[-28:], 100.0 * share, " (FEM 에 없음)" if absent else "")
                    for name, absent, share in struck))
            if entry.get("meshes"):
                # (3.31) 그 공간의 면이 많은 메시 - 어느 부품 사이 공기인지
                log.w("        면 넓이 많은 메시: %s" % ", ".join(
                    "%s %.0f%%" % (label[-32:], 100.0 * share)
                    for label, share in entry["meshes"][:4]))
            for center, extent, _ in entry.get("mouths") or []:
                log.w("        바깥과 닿은 곳 (%.0f, %.0f, %.0f) 근처 약 %s mm - 구멍이 %.0fmm 보다"
                      " 작아 막힌 것으로 봄 (렌즈 · 커넥터 자리 등. 열린 곳으로 보려면"
                      " space_hole_size 를 더 작게)"
                      % (tuple(center) + (" x ".join("%.0f" % value for value in extent),
                                          summary["hole"])))
        def parts_text(parts):
            return ", ".join("%s %d%%" % (label[-32:], int(round(100 * share)))
                             for label, share in parts[:2])

        for text, target, moved, spaces in summary.get("user_joins") or []:
            # (3.32) 요소 번호로 정한 공간
            log.w("    space_join [%s]: %s" % (text, (
                "내부 공간 %d 개를 %s 로 (면 %d)" % (spaces, target, moved)) if target else (
                "그 요소 면이 든 내부 공간이 %s - 바꾼 것 없음" % (
                    "없음" if not spaces else "하나뿐 (둘 이상이어야 합침)"))))
        if summary["merged"]:
            log.w("    서로 보는 덩어리를 합침 %d 개 (덩어리 면의 광선이 자기보다 넓은 내부 공간에"
                  " %.0f%% (space_merge_share, 한 부품 속 빈 곳은 %.0f%%) · 바깥에 %.0f%%"
                  " (space_open_share) 이상 닿은 한 곳에%s):"
                  % (len(summary["merged"]), 100.0 * summary["merge_share"],
                     100.0 * summary["cavity_share"], 100.0 * summary["open_share"],
                     "".join([", %.0fmm 보다 작은 구멍" % summary["small_hole"]
                              if summary["small_hole"] > 0 else "",
                              " · %.0fmm 보다 좁은 틈" % summary["min_opening"]
                              if summary["min_opening"] > 0 else ""]) + (
                         " 너머는 셈하지 않음" if summary["small_hole"] > 0
                         or summary["min_opening"] > 0 else "")))
            if summary.get("merge_area") or summary.get("open_area"):
                log.w("      (3.33) 비율이 기준 아래여도 열린 넓이 (본 비율 x 벽 넓이) 가 내부끼리"
                      " %.0f mm2 (space_merge_area) · 바깥과 %.0f mm2 (space_open_area) 이상이면 합침"
                      % (summary.get("merge_area", 0.0), summary.get("open_area", 0.0)))
            for extent, faces_count, target, fraction, parts, spots, (area, by_area, _) in \
                    summary["merged"][:10]:
                log.w("      약 %s mm 덩어리 (면 %d - %s) -> %s (%.1f%% 봄, 열린 넓이 약 %.0f mm2%s)"
                      % (" x ".join("%.0f" % value for value in extent), faces_count,
                         parts_text(parts), target, 100.0 * fraction, area,
                         " - 넓이 기준으로" if by_area else ""))
                if spots:
                    log.w("        바깥으로 샌 곳 (그 덩어리 광선 중 %%): %s"
                          % leak_text(spots))
            if len(summary["merged"]) > 10:
                log.w("      외 %d 개, 면 %d" % (len(summary["merged"]) - 10, sum(
                    item[1] for item in summary["merged"][10:])))
        for extent, faces_count, share, moved, cover_names, label, beyond in \
                summary.get("covers") or []:
            # (3.35) FEM 에 없는 설계 부품이 막은 입구
            log.w("    FEM 에 없는 3D 부품이 막은 입구: 약 %s mm 공간 (면 %d) - 그 부품을 빼면 바깥을"
                  " %.1f%% 봄, 열린 넓이 약 %.0f mm2 (기준 %.0f%% space_cover_share · %.0f mm2"
                  " space_cover_area) -> %s. 막은 부품: %s"
                  % (" x ".join("%.0f" % value for value in extent), faces_count, 100.0 * share,
                     beyond, 100.0 * summary.get("cover_share", 0.0),
                     summary.get("cover_area", 0.0),
                     "외부 로 (해석 모델에 없는 부품은 복사를 막지 않음)" if moved
                     else "그대로 %s" % (label or "내부"),
                     ", ".join("%s %.0f%%" % (name[-32:], 100.0 * part)
                               for name, part in cover_names)))
        if summary["misses"]:
            log.w("    합치지 않은 덩어리 - 기준 가까이 봄 (합치려면 space_merge_share 를 그 % 아래로):")
            for name, faces_count, parts, target, fraction, need, holes, slits, single, spots, \
                    area in summary["misses"][:8]:
                log.w("      %s (면 %d - %s) -> %s %.1f%% 봄, 열린 넓이 약 %.0f mm2 (기준 %.0f%%%s%s%s)"
                      % (name, faces_count, parts_text(parts), target, 100.0 * fraction, area,
                         100.0 * need, ", 면 %.0f%% 이상이 한 부품이라 부품 속 빈 곳 -"
                         " space_cavity_share" % (100.0 * summary["cavity_part"])
                         if single else "", ", 작은 구멍 너머 %.1f%% 는 뺌" % (100.0 * holes)
                         if holes >= 0.001 else "", ", %.0fmm 보다 좁은 틈 너머 %.1f%% 는 뺌"
                         % (summary["min_opening"], 100.0 * slits) if slits >= 0.001 else ""))
                if spots:
                    log.w("        바깥으로 샌 곳 (그 덩어리 광선 중 %%): %s" % leak_text(spots))
        for name, faces_count, parts, target, fraction, spots in summary["kept"]:
            log.w("    space_keep 으로 합치지 않은 덩어리: %s (면 %d - %s)%s"
                  % (name, faces_count, parts_text(parts), " - %s 를 %.1f%% 봄"
                     % (target, 100.0 * fraction) if target else ""))
            if spots:
                log.w("        바깥으로 샌 곳 (그 덩어리 광선 중 %%): %s" % leak_text(spots))
        if summary["unseen"]:
            log.w("    space_merge_seconds 를 넘어 덩어리 %d 개 (넓은 것) 는 합칠지 보지 않음"
                  % summary["unseen"])
        if summary["splits"]:
            log.w("    같은 메시 · 같은 면 방향인데 일부만 외부로 간 곳 (면 수 - 정한 방법):")
            for (label, side), rows in summary["splits"][:8]:
                log.w("      %s %s : %s" % (label[-40:], ("top", "bottom")[side], " / ".join(
                    "%s %d (%s)" % (place, count, ", ".join(
                        "%s %d" % (reason, number) for reason, number in reasons[:3]))
                    for place, count, reasons in rows[:3])))
            if len(summary["splits"]) > 8:
                log.w("      외 %d 곳" % (len(summary["splits"]) - 8))
        for extent, faces_count, area, target, way, parts in summary["joined"]:
            log.w("    작은 공간을 둘러싼 공간에 넣음 (벽 %.0f mm2 미만 - space_join_area): 약 %s mm"
                  " (면 %d, 벽 %.0f mm2 - %s) -> %s (%s)"
                  % (summary["join_area"], " x ".join("%.0f" % value for value in extent),
                     faces_count, area, parts_text(parts), target, way))
        if summary.get("pockets_list"):
            log.w("    바깥과 넓게 이어져 바깥으로 둔 덩어리 (큰 것부터 - 바깥과 맞닿은 칸 면이 벽의"
                  " %.0f%% 이상, space_open_ratio):" % (100.0 * summary["ratio"]))
            for extent, faces_count, ratio, middle, mouth, parts in summary["pockets_list"]:
                log.w("      약 %s mm, 가운데 (%.0f, %.0f, %.0f)%s - 면 %d (%s), 열린 비율 %.0f%%"
                      % ((" x ".join("%.0f" % value for value in extent),) + tuple(middle) + (
                          ", 바깥과 닿은 곳 (%.0f, %.0f, %.0f)" % tuple(mouth) if mouth else "",
                          faces_count, parts_text(parts), 100.0 * ratio)))
        for hole_size, extent, mouth, wall in summary["hints"]:
            log.w("    [참고] space_hole_size 를 %.0f 로 하면%s 약 %s mm 공간 (벽 약 %.2f m2) 이"
                  " 바깥에서 떨어져 내부 공간이 됨 - 지금은 외부"
                  % (math.ceil(hole_size), " (%.0f, %.0f, %.0f) 근처 약 %s mm 구멍이 막혀"
                     % (tuple(mouth[0]) + (" x ".join("%.0f" % value for value in mouth[1]),))
                     if mouth else "", " x ".join("%.0f" % value for value in extent), wall))
        counts = summary["how"]
        if any(counts.get(name) for name in ("gap", "spread", "thin", "gap-out", "cavity",
                                             "none")):
            log.w("  면 앞이 칸보다 좁아: 틈을 따라 정한 면 %d, 보는 면 · 이웃 면으로 %d, 칸 없는"
                  " 좁은 틈 공간 %d (바깥이 보여 외부 %d), 작은 틈 (Etc) %d, 못 정해 외부로 %d"
                  " ([RAD]_Check_Narrow)"
                  % (counts.get("gap", 0), counts.get("spread", 0), counts.get("thin", 0),
                     counts.get("gap-out", 0), counts.get("cavity", 0),
                     counts.get("none", 0)))
        if by_mesh:
            log.w("  외부로 둔 면 - 메시마다 (면 많은 순, 정한 방법):")
            reasons_of = summary.get("outer_reasons", {})
            for mesh in sorted(by_mesh, key=lambda name: (-by_mesh[name], name))[:8]:
                reasons = sorted((reasons_of.get(mesh) or {}).items(),
                                 key=lambda item: (-item[1], item[0]))
                log.w("    %-36s %6d%s" % (mesh[:36], by_mesh[mesh], "  (%s)" % ", ".join(
                    "%s %d" % item for item in reasons[:3]) if reasons else ""))
            if len(by_mesh) > 8:
                log.w("    나머지 메시 %d 개, 면 %d" % (len(by_mesh) - 8, sum(
                    by_mesh[mesh] for mesh in sorted(
                        by_mesh, key=lambda name: (-by_mesh[name], name))[8:])))
        classify.stats = {"auto": len(report), "guessed": len(guessed)}
        # (3.19) 요약에: 바깥과 합친 덩어리 (큰 것부터) - 하우징 안이 통째로 외부로 간 것을 창에서
        classify.outer_merges = [entry for entry in summary["merged"] if entry[2] == "외부"]
        classify.open_share = summary["open_share"]
        # (0.9.3) 전달용 요약 - 공간마다 한 줄 (손으로 옮겨 적을 줄을 줄이게). 내부 공간은 모두,
        # 바깥으로 간 덩어리는 면 많은 순 여덟
        def brief(parts, count=2):
            texts = []
            files = [VERSION_TAIL.sub("", ("%s" % label).split("/")[0]).strip()
                     for label, _ in parts[:count]]
            for (label, share), name in zip(parts[:count], files):
                if files.count(name) > 1:
                    # 한 FEM 의 메시 여럿 - 메시 이름으로
                    name = ("%s" % label).split("/")[-1]
                texts.append("%s %d" % (name[-18:], int(round(100 * share))))
            return ", ".join(texts)

        def size_text(extent):
            return "x".join("%.0f" % value for value in extent)

        digest = ["벽 %s, 안 맞는 메시 %s, FEM 없는 부품 %s"
                  % (config.get("space_walls", "both") if fill is not None else "FEM",
                     "%d" % len(alone) if fill is not None else "-",
                     "%d/%d" % (sum(1 for found in meshed.values() if not found),
                                len(meshed)) if fill is not None else "-")]
        cover_of = summary.get("cover_seen") or {}
        for entry in report:
            if entry.get("piece") is None or not entry["keys"]:
                continue
            seen = (summary.get("views") or {}).get(entry["label"])
            out = dict(seen[0]).get("외부", 0.0) if seen else 0.0
            cover = cover_of.get(entry["label"], (0.0, 0.0))
            digest.append("I%s 면 %d, %s, 바깥 %.1f, 덮개 %.1f/%.0f | %s"
                          % (entry["label"], len(entry["keys"]), size_text(entry["extent"]),
                             100.0 * out, 100.0 * cover[0], cover[1],
                             brief(entry.get("meshes") or [])))
        moved_out = []
        for extent, faces_count, target, fraction, parts, spots, (area, by_area, by_cover) in \
                summary["merged"]:
            if target == "외부":
                moved_out.append((faces_count + 10 ** 9, "E %s 면 %d, %s, %.1f/%.0f | %s" % (
                    "덮개" if by_cover else "넓이" if by_area else "비율", faces_count,
                    size_text(extent), 100.0 * fraction, area, brief(parts))))
        for extent, faces_count in summary.get("through") or []:
            moved_out.append((faces_count + 10 ** 9, "E 구멍 면 %d, %s"
                              % (faces_count, size_text(extent))))
        through_sizes = set((size_text(extent), faces_count)
                            for extent, faces_count in summary.get("through") or [])
        for extent, faces_count, ratio_seen, _, _, parts in summary.get("pockets_list") or []:
            if (size_text(extent), faces_count) in through_sizes:
                continue
            moved_out.append((faces_count, "E 넓게 면 %d, %s, %.0f | %s"
                              % (faces_count, size_text(extent), 100.0 * ratio_seen,
                                 brief(parts))))
        moved_out.sort(key=lambda item: -item[0])
        # 규칙 (덮개 · 넓이 · 비율 · 구멍) 으로 바깥에 둔 덩어리 먼저, 모두 다섯 줄까지
        digest += [text for _, text in moved_out[:5]]
        if len(moved_out) > 5:
            digest.append("E 외 %d 덩어리, 면 %d" % (len(moved_out) - 5, sum(
                count % 10 ** 9 for count, _ in moved_out[5:])))
        # (0.9.5) 맞닿음: C = 센 수, N = 3D 에서 앞 공기가 얇은 (10mm 까지) 데 그룹에 든 면이 많은
        # 메시 둘, F = FEM 법선 앞 contact_gap ~ 10mm 에 다른 요소가 있는데 그룹에 든 면이 많은 메시 둘
        launched_now = getattr(classify, "launched", None) or {}
        astray_now = getattr(classify, "astray", None) or []
        offsets_now = getattr(classify, "offset_combos", None) or {}
        if offsets_now:
            # 제 3D 부품에서 조금 떨어져 놓인 메시 (0.9.10 - 3D 로 봄)
            digest.append("C 3D 부품에서 떨어진 메시: %s" % ", ".join(
                "%s %.1fmm" % (VERSION_TAIL.sub("", plain_fem_name(combo[0])).strip()[-16:],
                               distance) for combo, distance in sorted(
                                   offsets_now.items(), key=lambda item: "%s" % (item[0],))[:4]))
        digest.append("C 3D 맞닿음 %d (볼트 구멍 자리 %d, 상대 재료 속 요소 %d), 볼트 밑 %d, FEM 맞닿음 %d,"
                      " 되돌림 %d, 바로잡은 바디 %d%s" % (
            launched_now.get("touch", 0), launched_now.get("seat", 0),
            launched_now.get("behind", 0),
            launched_now.get("fastener", 0),
            sum(1 for verdicts_now in result for value in verdicts_now if value == "contact"),
            getattr(classify, "reopened", 0) or 0,
            (getattr(classify, "turned", None) or (0, 0))[0],
            "".join(", 어긋난 %s %d 중 %d" % (label.split("/")[0][-14:], total, good)
                    for label, total, good in astray_now[:2])))
        # J = 작은 닫힌 공간 (벽 넓이 space_join_area 미만) 을 넣은 곳 · 까닭마다 (곳 수, 면 수)
        joined_now = {}
        for _, faces_count, _, target, way, _ in summary.get("joined") or []:
            entry = joined_now.setdefault((target, way), [0, 0])
            entry[0] += 1
            entry[1] += faces_count
        if joined_now:
            digest.append("J 작은 공간 넣음: %s" % ", ".join(
                "%s 에 %d 곳 면 %d (%s)" % (target, entry[0], entry[1], way)
                for (target, way), entry in sorted(joined_now.items(),
                                                   key=lambda item: -item[1][1])[:4]))
        # (0.9.12) K = 맞닿음으로 뺀 면이 많은 메시 (면 방향) 셋과 그 까닭 - FEM 거리 (상대 메시 · 거리,
        # 3D 로 다시 봤는지), 3D 맞닿음 (상대 부품), 설계 접촉면 (부품 쌍)
        why_now = getattr(classify, "why_out", None) or {}
        side_names = ("top", "bottom")
        cut = {}
        for index_now, verdicts_now in enumerate(result):
            for side_now, value in enumerate(verdicts_now):
                if value not in ("contact", "design_contact"):
                    continue
                why = why_now.get((index_now, side_now)) or ("?", "", None)
                head = (why[0], why[1], why[3] if len(why) > 3 else "")
                row = cut.setdefault((short_mesh(shells[index_now]), side_now), {})
                entry = row.setdefault(head, [0, None, None])
                entry[0] += 1
                if why[2] is not None:
                    entry[1] = why[2] if entry[1] is None else min(entry[1], why[2])
                    entry[2] = why[2] if entry[2] is None else max(entry[2], why[2])
        for (mesh_now, side_now), row in sorted(
                cut.items(), key=lambda item: -sum(entry[0] for entry in item[1].values()))[:3]:
            texts_now = []
            for (kind, partner, note), (count, low, high) in sorted(
                    row.items(), key=lambda item: -item[1][0])[:3]:
                span = "" if low is None else (" %.1fmm" % low if abs(high - low) < 0.05
                                               else " %.1f~%.1fmm" % (low, high))
                texts_now.append("%s %s%s %d%s" % (kind, partner, span, count,
                                                    " (%s)" % note if note else ""))
            digest.append("K %s %s 뺌 %d: %s" % (mesh_now, side_names[side_now], sum(
                entry[0] for entry in row.values()), ", ".join(texts_now)))
        # (0.9.12) Q = 면 앞이 칸보다 좁아 칸으로 못 정한 면 (Check_Narrow) 이 많은 메시 셋 - 정한 방법과
        # 들어간 공간
        hows_now = summary.get("hows") or {}
        way_names = {"gap": "틈 따라", "spread": "이웃 면", "thin": "좁은 틈 공간",
                     "gap-out": "좁은 틈 - 바깥 보임", "cavity": "막힌 작은 틈"}
        narrow_now = {}
        for key_now, how_now in hows_now.items():
            base = (how_now or "").split("+")[0]
            if base not in way_names or key_now not in pending:
                continue
            place = labels.get(key_now) or "외부"
            row = narrow_now.setdefault((short_mesh(shells[key_now[0]]), key_now[1]), {})
            row[(way_names[base], place)] = row.get((way_names[base], place), 0) + 1
        for (mesh_now, side_now), row in sorted(
                narrow_now.items(), key=lambda item: -sum(item[1].values()))[:3]:
            digest.append("Q %s %s 좁은 틈 %d: %s" % (mesh_now, side_names[side_now], sum(
                row.values()), ", ".join("%s → %s %d" % (way, place, count) for (way, place), count
                                         in sorted(row.items(), key=lambda item: -item[1])[:3])))
        partners_now = getattr(classify, "touch_partners", None) or {}
        if partners_now:
            # T = 3D 에서 맞닿아 뺀 면의 상대 부품 (많은 순) - 볼트 · 와셔 밑도 여기
            digest.append("T 3D 맞닿음 상대: %s" % ", ".join(
                "%s %d" % (name[-18:], count) for name, count in sorted(
                    partners_now.items(), key=lambda item: (-item[1], item[0]))[:5]))
        misplaced_now = getattr(classify, "misplaced", None) or []
        if misplaced_now:
            digest.append("C 자리 못 맞춘 3D 부품 %d: %s" % (len(misplaced_now), ", ".join(
                VERSION_TAIL.sub("", name).strip()[-20:] for name in misplaced_now[:4])))

        def box_text(box):
            return " ".join("%s %.0f~%.0f" % ("xyz"[k], box[0][k], box[1][k]) for k in range(3))

        for name, fem_box, part_names, part_box, count, inside_now in (
                getattr(classify, "astray_boxes", None) or [])[:2]:
            # P = 3D 와 어긋난 메시: FEM 요소의 상자 / 이름이 맞은 3D 부품의 상자 · 삼각형 수 / 요소가
            # 실제로 든 재료
            digest.append("P %s FEM %s | 3D %s %s, 삼각형 %d | 요소가 든 재료 %s" % (
                VERSION_TAIL.sub("", name).strip()[-16:], box_text(fem_box),
                VERSION_TAIL.sub("", part_names).strip()[-20:],
                box_text(part_box) if part_box else "없음", count,
                ", ".join("%s %d" % (VERSION_TAIL.sub("", label).strip()[-16:], number)
                          for number, label in inside_now)))
        thin = {}
        for key, length in (getattr(classify, "air_gaps", None) or {}).items():
            if result[key[0]][key[1]] not in ("internal", "external"):
                continue
            entry = thin.setdefault((mesh_label(shells[key[0]]), key[1]), [0, 0, 0, {}])
            entry[0 if length <= 1.0 else 1 if length <= 3.0 else 2] += 1
            place = labels.get(key) or "외부"
            entry[3][place] = entry[3].get(place, 0) + 1
        for (label, side), entry in sorted(thin.items(), key=lambda item: (
                -(item[1][0] + item[1][1] + item[1][2]), item[0]))[:2]:
            if entry[0] + entry[1] + entry[2] < 20:
                continue
            digest.append("N %s %s 3D 틈 1mm 까지 %d, 3mm 까지 %d, 10mm 까지 %d (%s)" % (
                VERSION_TAIL.sub("", label.split("/")[0]).strip()[-18:], ("top", "bottom")[side],
                entry[0], entry[1], entry[2], ", ".join(
                    "%s %d" % item for item in sorted(entry[3].items(),
                                                      key=lambda item: -item[1])[:2])))
        fem_gap_now = float(config.get("contact_gap", 1.0))
        close = {}
        for key, reach in reaches.items():
            if reach is None or not fem_gap_now < reach <= 10.0 or key not in pending:
                continue
            if result[key[0]][key[1]] not in ("internal", "external"):
                continue
            entry = close.setdefault((mesh_label(shells[key[0]]), key[1]),
                                     [0, reach, reach, key, {}])
            entry[0] += 1
            entry[1], entry[2] = min(entry[1], reach), max(entry[2], reach)
            place = labels.get(key) or "외부"
            entry[4][place] = entry[4].get(place, 0) + 1
        for (label, side), entry in sorted(close.items(),
                                           key=lambda item: (-item[1][0], item[0]))[:2]:
            if entry[0] < 20:
                continue
            origin, normal = pending[entry[3]][0], pending[entry[3]][1]
            _, owner = first_owner(grid, triangles, origin, normal, entry[3][0])
            other = (VERSION_TAIL.sub("", mesh_label(shells[owner]).split("/")[0]).strip()
                     if owner is not None and owner >= 0 else "3D 겉면" if owner == -1 else "?")
            here = VERSION_TAIL.sub("", label.split("/")[0]).strip()
            if other == here and owner is not None and owner >= 0:
                # 한 FEM 안의 두 메시 - 메시 이름으로
                here, other = label.split("/")[-1], "%s" % (shells[owner].get("mesh") or "?")
            digest.append("F %s %s FEM 앞 %.1f~%.1fmm 에 %s, 면 %d (%s)" % (
                here[-18:], ("top", "bottom")[side],
                entry[1], entry[2], other[-14:], entry[0], ", ".join(
                    "%s %d" % item for item in sorted(entry[4].items(),
                                                      key=lambda item: -item[1])[:2])))
        classify.digest = digest
        if config.get("internal_split", True):
            classify.enclosures = labels
            classify.enclosure_report = [entry for entry in report if entry["keys"]]
        else:
            classify.enclosures, classify.enclosure_report = {}, []
        classify.link = {}
        phase("공간 나누기")
        if summary.get("times"):
            # (3.31) 공간 나누기 안의 단계 - 1 초 넘는 것만
            inner = ["%s %.0f" % (name, seconds) for name, seconds in summary["times"]
                     if seconds >= 1.0]
            if inner:
                phases[-1] += " (%s)" % ", ".join(inner)
    elif threshold > 0.0:
        # 2a. 공간 나누기: 빈 칸 덩어리마다 번호 - 1 은 바깥 (open_space_size 이상 열린 곳으로
        #     모델 밖과 이어짐), 2 부터 닫힌 공간. 면마다 앞 공간을 찾는다 - 좁은 틈은 틈을
        #     따라가 틈이 열린 공간으로 (틈이 contact_gap 이상이면 서로 보고 복사를 주고받는다).
        open_size = float(config.get("open_space_size", 30.0) or 0.0)
        spaces, hows, points, voxel_size = dict.fromkeys(pending, 0), {}, {}, 0.0
        if open_size > 0.0:
            progress.note("공간 나누는 중 (구멍 %.0fmm 이상이면 열린 곳)" % open_size, force=True)
            voxels = Voxels(triangles, open_size / 2.0)
            voxel_size = voxels.size
            if voxel_size > voxels.wanted * 1.01:
                log.w("  [주의] 모델이 커서 칸을 %.0fmm 로 키움 - 열린 곳 기준이 약 %.0fmm"
                      % (voxel_size, 2.0 * voxel_size))
            phase("공간 나누기")
            for done, key in enumerate(pending):
                if done % 5000 == 0 and done:
                    progress.note("면 앞 공간 보는 중: %d / %d 면" % (done, len(pending)))
                origin, normal, turn, _ = pending[key]
                spaces[key], hows[key], points[key] = voxels.front(
                    grid, triangles, origin, normal, turn, key[0], reaches.get(key))
            narrow_front = set(key for key in pending if reaches.get(key) is not None
                               and reaches[key] < voxel_size)
            # 아직 못 정한 면: 같은 공기 쪽 이웃 면 (변을 같이 쓰는 요소 - 사이에 다른 요소가
            # 없는 쪽) · 마주 보는 면 (법선 광선이 닿은 요소) 이 정한 공간으로 (닫힌 공간 먼저).
            # 이웃 면과 사이가 막혔으면 (contact_gap 의 반 높이에서 선을 그어 봄) 잇지 않는다.
            waiting = [key for key in pending if not spaces[key]]
            if waiting:
                progress.note("좁은 곳 %d 면을 이웃 면을 따라 잇는 중" % len(waiting),
                              force=True)
                wedges = Wedges(shells)
                facing = {}
                for key in narrow_front:
                    _, owner = first_owner(grid, triangles, pending[key][0],
                                           pending[key][1], key[0], solid_near)
                    if owner is None or owner < 0:
                        continue
                    other = (owner, 1 if dot(shells[owner]["normal"], pending[key][1]) > 0
                             else 0)
                    if other in pending:
                        facing.setdefault(key, []).append(other)
                        facing.setdefault(other, []).append(key)
                lift = max(0.05, 0.5 * gap)
                link_cache = {}

                def links(key):
                    if key not in link_cache:
                        found = [(other, (middle, bisector, span))
                                 for other, middle, bisector, span in wedges.links(key)
                                 if other in pending]
                        found.extend((other, None) for other in facing.get(key, ()))
                        link_cache[key] = found
                    return link_cache[key]

                def lifted(key):
                    return tuple(shells[key[0]]["centroid"][k] + lift * pending[key][1][k]
                                 for k in range(3))

                def joined(key, other, path):
                    if path is None:
                        return True
                    middle, bisector, span = path
                    corner = lift / max(0.2, math.sin(0.5 * span))
                    points = (lifted(key),
                              tuple(middle[k] + corner * bisector[k] for k in range(3)),
                              lifted(other))
                    return all(clear_between(grid, triangles, points[k], points[k + 1],
                                             (key[0], other[0])) for k in range(2))

                frontier = waiting
                while frontier:
                    assigned = []
                    for key in frontier:
                        if spaces[key]:
                            continue
                        for other, path in sorted(links(key),
                                                  key=lambda item: spaces[item[0]] == 1):
                            if spaces[other] and joined(key, other, path):
                                spaces[key], hows[key] = spaces[other], "spread"
                                points[key] = points.get(other)
                                assigned.append(key)
                                break
                    frontier = set(other for key in assigned for other, _ in links(key)
                                   if not spaces[other])
            phase("면 앞 공간")
            # (3.4) 바깥과 이어진 공간을 목으로 나눈다 - 좁은 목 너머는 닫힌 공간처럼
            progress.note("바깥까지 가는 길의 목 찾는 중", force=True)
            pockets, near_necks, deepest = neck_pockets(voxels, shells, pending, spaces,
                                                        points, config)
            first = max(voxels.volumes) + 1 if voxels.volumes else 2
            for number, entry in enumerate(pockets):
                entry["space"] = first + number
                pocket_info[entry["space"]] = entry
                for key in entry["keys"]:
                    spaces[key] = entry["space"]
            for entry in pockets + near_necks:
                opening_cells.update(entry["owners"])
            phase("목 찾기")

        # 2b. 우주로 가는 비율 (View Factor to space): 코사인 가중 광선이 빠져나간 비율. 닫힌
        #     공간은 공간마다 (면적 평균), 공간을 못 정한 면은 면마다 (같은 쪽 이웃 면과 함께).
        rest = dict((key, entry) for key, entry in pending.items() if spaces[key] != 1)
        unknown = set(key for key in rest if not spaces[key])
        members = {}
        for key in rest:
            if spaces[key]:
                members.setdefault(spaces[key], []).append(key)
        always = set()
        for keys in members.values():
            if len(keys) * FIRST_RAYS < 256:    # 작은 공간은 면마다 광선을 더
                always.update(keys)

        def unknown_partners(key):
            return [other for other in partners(key) if other in unknown]

        samples, refined, stopped, cast = view_fractions(
            rest, unknown_partners, grid, triangles, config, progress, unknown, always)
        areas = {}
        for key in rest:
            if key[0] not in areas:
                areas[key[0]] = shell_area(shells[key[0]])

        def space_leak(keys):
            """(면적 평균 비율, 그 오차 - 광선 수로 본 표준편차)."""
            weight = sum(areas[key[0]] for key in keys)
            if weight <= 0:
                return 0.0, 0.0
            value = sum(areas[key[0]] * samples[key][0] / float(samples[key][1])
                        for key in keys if samples[key][1]) / weight
            rays = sum(samples[key][1] for key in keys)
            return value, math.sqrt(max(value * (1.0 - value), 1e-4) / max(1, rays))

        # 기준 가까이 (오차 2.5 배 안) 인 공간은 면마다 view_rays 개까지 더 쏴서 다시 잰다
        leak, recast = {}, 0
        for space, keys in members.items():
            value, error = space_leak(keys)
            if abs(value - threshold) < 2.5 * error and \
                    any(samples[key][1] < full_rays(config) for key in keys):
                for key in keys:
                    cast(key, full_rays(config))
                recast += len(keys)
                value, error = space_leak(keys)
            leak[space] = value
        outward = dict((space, value >= threshold) for space, value in leak.items())
        phase("우주로 가는 비율")

        counts = dict.fromkeys(("open", "followed", "leaky", "closed", "view", "unknown"), 0)
        # 외부로 둔 면 - 메시마다 (이유: 열린 공간 · 새는 공간 · 면마다 비율)
        by_mesh = {}
        open_text = "앞 공간이 바깥과 %.0fmm 이상 열린 곳으로 이어짐" % open_size
        for key in pending:
            index, side = key
            space, how, reach = spaces[key], hows.get(key), reaches.get(key)
            if how == "gap" and reach is not None and reach < voxel_size:
                way = ", 앞 %.2fmm 좁은 틈을 따라가" % reach
            elif how == "gap":
                way = ", 면과 나란히 가 보면"
            elif how == "oblique":
                way = ", 비스듬히 보면"
            elif how == "spread":
                way = ", 같은 공기 쪽 이웃 면 · 마주 보는 면을 따라"
            else:
                way = ""
            if space == 1:
                external = True
                counts["open"] += 1
                if how != "normal":
                    counts["followed"] += 1
                text = "%s (열린 공간%s)" % (open_text, way)
                neck = deepest.get(key)
                if neck is not None and index in wanted:
                    text += (" - 바깥까지 가장 넓은 길의 가장 안쪽 목 (%.0f, %.0f, %.0f) 폭 약"
                             " %.0f x %.0f mm, 목 너머 면 %d 개 (넓이의 %.1f%%%s) 라 바깥과 같은"
                             " 공간" % (tuple(neck["center"]) + tuple(neck["width"])
                                      + (neck["faces"], 100.0 * neck["ratio"],
                                         ", 목이 pocket_neck_size 보다 큼" if neck["wide"]
                                         else "")))
            elif space:
                own = samples[key]
                external = outward[space]
                if external:
                    counts["leaky"] += 1
                    leaky.add(key)
                else:
                    counts["closed"] += 1
                    if own[0] or own[4]:
                        small_view.add(key)
                if space in pocket_info:
                    neck = pocket_info[space]
                    where = ("좁은 목 너머 공간 #%d (바깥과 이어졌지만 목 (%.0f, %.0f, %.0f) 폭 약"
                             " %.0f x %.0f mm 가 너머 면 넓이의 %.1f%% 뿐이라 따로 봄%s"
                             % ((space,) + tuple(neck["center"]) + tuple(neck["width"])
                                + (100.0 * neck["ratio"], way)))
                else:
                    where = ("닫힌 공간 #%d (%.0fmm 보다 작은 구멍 · 틈으로만 바깥과 이어짐%s"
                             % (space, open_size, way))
                text = ("앞 공간: %s, 면 %d 개) - 공간 전체가 우주로 가는 비율 %.2f%% (면적 평균,"
                        " 외부 기준 %.1f%%) 라 공간 전체 %s, 이 면의 광선 %d/%d 빠져나감"
                        % (where, len(members[space]), leak[space] * 100.0,
                           threshold * 100.0, "외부" if external else "내부", own[0], own[1]))
            else:
                # 공간을 못 정한 면: 면마다 우주로 가는 비율 (같은 쪽 이웃 면과 함께)
                own = samples[key]
                escaped, cast = own[0], own[1]
                around = unknown_partners(key)
                for other in around:
                    escaped += samples[other][0]
                    cast += samples[other][1]
                fraction = escaped / float(cast) if cast else 0.0
                external = (own[0] >= 2 and own[0] >= threshold * own[1]) or \
                    (escaped > 0 and fraction >= threshold)
                counts["view" if external else "unknown"] += 1
                if not external and (escaped or own[4]):
                    small_view.add(key)
                text = ("앞 공간: %s, 우주로 가는 비율: 자기 광선 %d/%d, 같은 쪽 이웃 %d 면 포함"
                        " %d/%d = %.2f%% (외부 기준 %.1f%%)"
                        % ("좁아서 모름" if open_size > 0 else "보지 않음 (open_space_size 0)",
                           own[0], own[1], len(around), escaped, cast, fraction * 100.0,
                           threshold * 100.0))
            if space != 1:
                own = samples[key]
                if own[3] and not external and not own[0]:
                    narrow_view.add(key)
                if own[2] is not None:
                    text += ", 고도 %.1f도 방향으로 우주가 보임" % math.degrees(math.asin(
                        max(-1.0, min(1.0, dot(own[2], pending[key][1])))))
                if own[3]:
                    text += (", %.1fmm 보다 좁은 틈으로 빠진 광선 %d 개는 셈하지 않음"
                             " (view_min_opening)" % (pending[key][3], own[3]))
                if own[4]:
                    text += (", %.0fmm 보다 작은 구멍으로 빠진 광선 %d 개는 셈하지 않음"
                             " (small_hole_size)" % (float(config.get("small_hole_size",
                                                                      15.0)), own[4]))
            result[index][side] = "external" if external else "internal"
            if external:
                shell = shells[index]
                mesh = "%s/%s" % (file_stem(shell["fem"]),
                                  shell.get("mesh") or "?")
                reason = "open" if space == 1 else ("leaky" if space else "view")
                found = by_mesh.setdefault(mesh, {})
                found[reason] = found.get(reason, 0) + 1
            if index in wanted:
                details[key] = text
        external_count = counts["open"] + counts["leaky"] + counts["view"]
        log.w("  외부 / 내부 기준 (공간마다): 1) 면 앞 공간이 바깥과 %.0fmm 이상 열린 곳으로 이어져"
              " 있으면 외부 - 좁은 틈 (%.1fmm 이상) 은 틈을 따라가 틈이 열린 공간으로 (칸 %.0fmm)"
              % (open_size, gap, voxel_size))
        log.w("                    2) 닫힌 공간 (그보다 작은 구멍 · 틈으로만 이어진 곳) 은 공간 전체가"
              " 우주로 가는 비율 (View Factor, 면적 평균) 이 %.1f%% 이상이면 공간 전체 외부, 아니면"
              " 전체 내부" % (threshold * 100.0))
        log.w("                    3) 공간을 못 정한 면만 면마다 우주로 가는 비율 %.1f%% 로"
              % (threshold * 100.0))
        log.w("  외부 %d 면: 열린 공간 %d (좁은 틈 · 비스듬히 · 이웃 면을 따라 찾은 %d 포함), 새는"
              " 닫힌 공간 %d, 공간 모름 중 비율 %.1f%% 이상 %d"
              % (external_count, counts["open"], counts["followed"], counts["leaky"],
                 threshold * 100.0, counts["view"]))
        log.w("  내부 %d 면: 닫힌 공간 %d, 공간 모름 %d"
              % (counts["closed"] + counts["unknown"], counts["closed"], counts["unknown"]))
        if by_mesh:
            # 내부 구성품이 외부로 들어갔으면 여기서 보인다 (그 메시 · 이유)
            log.w("  외부로 둔 면 - 메시마다 (면 많은 순, 이유):")
            names = {"open": "열린 공간", "leaky": "새는 닫힌 공간", "view": "면마다 비율"}
            for mesh in sorted(by_mesh, key=lambda name: -sum(by_mesh[name].values()))[:8]:
                log.w("    %-36s %6d  (%s)" % (mesh[:36], sum(by_mesh[mesh].values()),
                                              ", ".join("%s %d" % (names[reason],
                                                                   by_mesh[mesh][reason])
                                                        for reason in ("open", "leaky",
                                                                       "view")
                                                        if by_mesh[mesh].get(reason))))
            if len(by_mesh) > 8:
                log.w("    나머지 메시 %d 개, 면 %d" % (len(by_mesh) - 8, sum(
                    sum(by_mesh[mesh].values()) for mesh in sorted(
                        by_mesh, key=lambda name: -sum(by_mesh[name].values()))[8:])))
        if pockets or near_necks:
            exchange = float(config.get("pocket_exchange", 0.05) or 0.0)
            neck_size = float(config.get("pocket_neck_size", 100.0) or 0.0)

            def mesh_counts(keys):
                area = {}
                for key in keys:
                    shell = shells[key[0]]
                    name = "%s/%s" % (file_stem(shell["fem"]), shell.get("mesh") or "?")
                    area[name] = area.get(name, 0) + 1
                return ", ".join("%s %d" % (name, area[name]) for name in
                                 sorted(area, key=lambda name: (-area[name], name))[:4])

            def neck_text(neck):
                return ("목 (%.0f, %.0f, %.0f) 폭 약 %.0f x %.0f mm (넓이 %.0fmm2 = 너머 면 넓이"
                        " %.0fmm2 의 %.1f%%)" % (tuple(neck["center"]) + tuple(neck["width"])
                                                 + (neck["area"], neck["face_area"],
                                                    100.0 * neck["ratio"])))

            # 목: 바깥까지 가장 넓은 길에서 단면이 반 이하로 좁아지는 곳 (경통 · 구멍 · 날개 구멍)
            log.w("  좁은 목 (3.4) - 열린 공간의 면에서 바깥까지 가장 넓은 길을 따라가며 단면이 반"
                  " 이하로 좁아지는 곳. %s 목 둘레 요소는 [RAD]_Check_Opening:"
                  % ("목 넓이가 너머 면 넓이의 %.0f%% 보다 작고 폭이 %.0fmm 이하면 목 너머를 닫힌"
                     " 공간처럼 따로 봄 (pocket_exchange · pocket_neck_size)."
                     % (exchange * 100.0, neck_size) if exchange > 0 else
                     "pocket_exchange 0 - 따로 보지 않음."))
            for neck in pockets[:6]:
                space = neck["space"]
                log.w("    #%d %s, 면 %d -> 우주로 가는 비율 %.2f%% -> %s"
                      % (space, neck_text(neck), len(members.get(space, ())),
                         leak.get(space, 0.0) * 100.0,
                         "외부 (새는 공간)" if outward.get(space) else "내부"))
                log.w("       너머 면: %s" % mesh_counts(neck["keys"]))
            if len(pockets) > 6:
                log.w("    따로 본 곳 %d 개 더 (면 %d)" % (len(pockets) - 6, sum(
                    len(neck["keys"]) for neck in pockets[6:])))
            for neck in near_necks:
                log.w("    바깥과 같은 공간으로 둠: %s%s, 면 %d"
                      % (neck_text(neck), " - 폭이 pocket_neck_size 보다 큼" if neck["wide"]
                         else "", neck["faces"]))
                log.w("       너머 면: %s" % mesh_counts(neck["keys"]))
                radius = 0.5 * max(neck["width"]) + voxel_size
                log.w('       따로 보려면 (FEM 에 없는 렌즈 · 커넥터 자리 등): "close_openings":'
                      ' [[%.0f, %.0f, %.0f, %.0f]] 또는 pocket_exchange 를 %.2f 로'
                      % (tuple(neck["center"]) + (radius, math.ceil(
                          neck["ratio"] * 105.0) / 100.0)))
        log.w("  광선: 닫힌 공간 · 모름 %d 면에 %d 개씩 (작은 공간 · 비율이 기준 가까운 공간 %d 면과"
              " 모름 중 우주가 보이는 곳 가까이 %d 면은 %d 개까지, 틈은 %.1fmm 이상만)"
              % (len(rest), FIRST_RAYS, len(always) + recast, refined, full_rays(config),
                 opening))
        listed = sorted(members, key=lambda space: (-len(members[space]), space))
        if listed:
            log.w("  닫힌 공간 %d 개 (면이 있는 것, 면 많은 순 - 비율은 그 공간 면들이 우주로 가는"
                  " 비율의 면적 평균):" % len(listed))
            for space in listed[:8]:
                keys = members[space]
                example = max(keys, key=lambda key: (
                    samples[key][0] / float(max(1, samples[key][1])), -key[0], -key[1]))
                shell = shells[example[0]]
                log.w("    #%-4d 면 %6d 개, 비율 %6.2f%% -> %s%s  (예: Element %s (%s) %s)"
                      % (space, len(keys), leak[space] * 100.0,
                         "외부 (새는 공간)" if outward[space] else "내부",
                         " (좁은 목 너머)" if space in pocket_info else "",
                         shell.get("label"), os.path.basename("%s" % shell["fem"]),
                         "top" if example[1] == 0 else "bottom"))
            if len(listed) > 8:
                others = listed[8:]
                log.w("    나머지 %d 개 (면 %d 개): 외부 %d 개, 내부 %d 개"
                      % (len(others), sum(len(members[space]) for space in others),
                         sum(1 for space in others if outward[space]),
                         sum(1 for space in others if not outward[space])))
        through_holes = sum(entry[4] for entry in samples.values())
        if through_holes:
            log.w("  작은 구멍 (%.0fmm 미만 - 볼트 · Venting 구멍) 으로만 우주가 보인 광선 %d 개는"
                  " 셈하지 않음 (small_hole_size)"
                  % (float(config.get("small_hole_size", 15.0)), through_holes))
        if small_view:
            log.w("  내부로 뒀지만 우주가 조금 보이는 면 %d 개 (닫힌 공간의 작은 구멍 · 틈 가까이)"
                  % len(small_view))
        if narrow_view:
            log.w("  %.1fmm 보다 좁은 틈으로만 우주가 보이는 면 %d 개 (FEM 판 사이 틈 등)"
                  % (opening, len(narrow_view)))
        if stopped:
            log.w("  [주의] 광선 더 쏘기를 view_dense_seconds (%.0f 초) 에서 멈춤 - 남은 면 %d"
                  " 개는 광선 %d 개로만 가름" % (float(config.get("view_dense_seconds", 300.0)),
                                           stopped, FIRST_RAYS))
        classify.stats = {"refined": refined, "stopped": stopped, "open": counts["open"],
                          "followed": counts["followed"], "leaky": counts["leaky"],
                          "closed": counts["closed"], "view": counts["view"],
                          "unknown": counts["unknown"], "small": len(small_view),
                          "narrow": len(narrow_view), "spaces": len(listed),
                          "pockets": len(pockets)}
    else:
        escapes, info = any_view(pending, neighbours, grid, triangles, config, progress,
                                 floor, phase)
        narrow_seen = info["narrow_seen"]
        for key, entry in pending.items():
            index, side = key
            found = escapes.get(key)
            result[index][side] = "external" if found is not None else "internal"
            if found is None and key in narrow_seen:
                narrow_view.add(key)
            if index in wanted:
                details[key] = any_view_text(key, entry, found, info, min_elevation)
        log.w("  외부 = 우주가 보이는 방향이 하나라도 있음 (external_view 0: 비스듬히 %.1f도 까지,"
              " 틈 %.1fmm 이상)" % (min_elevation, opening))
        log.w("  외부 %d 면: 면마다 광선 %d 개로 %d, 가까운 면이 찾은 창으로 %d, 옆 면 방향 가까이"
              " 촘촘히 %d (%d 면 시험)"
              % (len(escapes), len(COARSE_DIRECTIONS),
                 len(escapes) - info["shared"] - info["grown"], info["shared"],
                 info["grown"], len(info["dense_tested"])))
        if narrow_view:
            log.w("  %.1fmm 보다 좁은 틈으로만 우주가 보여 내부로 둔 면 %d 개 (FEM 판 사이 틈 등 -"
                  " view_min_opening 을 줄이면 외부로)" % (opening, len(narrow_view)))
        if info["stopped"]:
            log.w("  [주의] 촘촘히 찾기를 view_dense_seconds 에서 멈춤 - 아직 옆을 못 본 외부 면"
                  " %d 개" % info["stopped"])
        if info["hurried"]:
            log.w("  [주의] 처음 광선이 view_coarse_seconds 를 넘어 남은 %d 면은 광선 5 개로"
                  " 빠르게 가름" % info["hurried"])
        classify.stats = {"shared": info["shared"], "grown": info["grown"],
                          "narrow": len(narrow_view)}
    # 3. 내부 면을 서로 보는 무리 (Enclosure) 로 (3.1) - 지정한 공간이면 그 공간 그대로
    if method == "legacy":
        classify.enclosures, classify.enclosure_report, classify.link = {}, [], {}
    if config.get("internal_split", True) and method == "legacy":
        progress.note("내부 공간 잇는 중", force=True)
        labels, report, link = internal_enclosures(
            shells, result, pending, spaces, grid, triangles, partners, config, progress)
        classify.enclosures, classify.enclosure_report, classify.link = \
            labels, report, link
        for key, label in labels.items():
            if key[0] in wanted and key in details:
                details[key] += " -> 내부 공간 %s" % label
        phase("내부 공간 잇기")
    log.w("  가르는 단계별 시간: %s" % ", ".join(phases))
    classify.stats["phases"] = phases
    # (0.9.4) 맞닿은 면에 둘러싸인 작은 섬: 같은 쪽 이웃 면 (절점을 같이 쓰고 30 도 안) 이 모두 맞닿음
    # 으로 빠졌는데 그 안에 그룹에 남은 면 몇 개 - 상대 판의 볼트 구멍 · 메시 틈 위라 법선 광선이
    # 상대 요소를 못 만난 곳. 넓이가 contact_island_area 이하면 그 면들도 맞닿음으로 뺀다
    island_area = max(0.0, float(config.get("contact_island_area", 400.0) or 0.0))
    islands = {}
    if island_area > 0 and not join_contact:
        kept = ("external", "internal")
        gone = ("contact", "design_contact")

        def face_normal(key):
            normal = shells[key[0]]["normal"]
            return normal if key[1] == 0 else tuple(-value for value in normal)

        def beside(key):
            normal = face_normal(key)
            found = []
            for other in neighbours(key[0]):
                for other_side in (0, 1):
                    if result[other][other_side] is None:
                        continue
                    if dot(face_normal((other, other_side)), normal) >= 0.866:
                        found.append((other, other_side))
            return found

        def open_edge(key):
            """면의 모서리 중 같은 쪽 이웃 면과 맞대지 않은 것이 있는가 (자유 모서리 · 꺾인 모서리)."""
            normal = face_normal(key)
            corners = [point_key(corner) for corner in shells[key[0]]["corners"]]
            for number, first in enumerate(corners):
                second = corners[(number + 1) % len(corners)]
                shared = set(by_corner.get(first, ())) & set(by_corner.get(second, ()))
                shared.discard(key[0])
                if not any(result[other][other_side] is not None and dot(
                        face_normal((other, other_side)), normal) >= 0.866
                        for other in shared for other_side in (0, 1)):
                    return True
            return False

        # 맞닿은 면 옆의 남은 면에서만 시작한다
        seeds = []
        for index, verdicts in enumerate(result):
            for side in (0, 1):
                if verdicts[side] in gone:
                    seeds += [other for other in beside((index, side))
                              if result[other[0]][other[1]] in kept]
        visited, flipped = set(), []
        for seed in seeds:
            if seed in visited:
                continue
            members, stack, area, enclosed, walls = [], [seed], 0.0, True, 0
            visited.add(seed)
            local = set([seed])
            while stack:
                here = stack.pop()
                members.append(here)
                area += shell_area(shells[here[0]])
                if area > island_area:
                    enclosed = False
                    break
                for other in beside(here):
                    value = result[other[0]][other[1]]
                    if value in gone:
                        walls += 1
                    elif value in kept:
                        if other not in local:
                            local.add(other)
                            stack.append(other)
                    # 재료 안 (코팅의 솔리드 쪽) 은 같은 쪽 이웃이 아니다
            if not enclosed:
                continue                # 넓은 면 - 섬이 아님 (다음 씨앗에서 다시 걷지 않게 표시만)
            visited.update(local)
            # 섬은 둘레가 모두 맞닿은 면 - 판 가장자리 · 꺾인 모서리에 닿은 남은 면 (작은 부품의 드러난
            # 면) 은 섬이 아니다
            if walls >= 3 and not any(open_edge(key) for key in members):
                flipped.append(members)
        moved = set()
        for members in flipped:
            for key in members:
                shell = shells[key[0]]
                label = "%s %s" % (mesh_label(shell), ("top", "bottom")[key[1]])
                islands[label] = islands.get(label, 0) + 1
                if key[0] in wanted:
                    details[key] = ("맞닿은 면에 둘러싸인 작은 섬 (%.0f mm2 이하 - 상대 판의 구멍 · 메시"
                                    " 틈 위) 이라 맞닿음으로 뺌 (contact_island_area). 전에는: %s"
                                    % (island_area, details.get(key, result[key[0]][key[1]])))
                result[key[0]][key[1]] = "contact"
                moved.add(key)
        if moved:
            for entry in getattr(classify, "enclosure_report", None) or []:
                entry["keys"] = [key for key in entry["keys"] if key not in moved]
            labels_now = getattr(classify, "enclosures", None)
            if isinstance(labels_now, dict):
                for key in moved:
                    labels_now.pop(key, None)
            log.w("  맞닿은 면에 둘러싸인 작은 섬 %d 곳 (면 %d) 도 맞닿음으로 뺌 (상대 판의 볼트 구멍 · 메시 틈"
                  " 위 - contact_island_area %.0f mm2 이하): %s"
                  % (len(flipped), len(moved), island_area, ", ".join(
                      "%s %d" % (label[-40:], islands[label])
                      for label in sorted(islands, key=lambda name: (-islands[name], name))[:5])))
    classify.islands = (sum(islands.values()), len(islands))
    # 점검 그룹 (check_groups): 경계에 있는 면의 요소
    # 그룹에 하나도 안 든 요소 (양면 다 뺌) 와 맞닿음으로 뺀 면이 있는 요소
    left_out = ("material", "contact", "design_contact")
    excluded, touching, combos = [], [], {}
    joined_elements = set(key[0] for key in contact_joined)
    for index, verdicts in enumerate(result):
        if any(value in ("contact", "design_contact") for value in verdicts) or \
                index in joined_elements:
            touching.append(index)
        if verdicts[0] in left_out and verdicts[1] in left_out:
            excluded.append(index)
            combo = " + ".join(sorted(set({"material": "재료 안", "contact": "맞닿음",
                                           "design_contact": "설계 접촉"}[value]
                                          for value in verdicts)))
            combos[combo] = combos.get(combo, 0) + 1
    if excluded:
        log.w("  어느 그룹에도 안 든 요소 %d 개 (양면 다 뺌 - [RAD]_Check_Excluded): %s"
              % (len(excluded), ", ".join("%s %d" % (combo, combos[combo])
                                          for combo in sorted(combos))))
    def design_at(shell):
        """(3.11) 요소가 설계 접촉면 위 (윤곽 · 각도 · 두께 + design_fem_gap 안) 면 그 쌍 이름."""
        if contact_grid is None:
            return None
        for number in contact_grid.at(shell["centroid"]):
            patch = patches[number]
            place = patch_place(patch, shell["centroid"], shell.get("corners"))
            if place is None:
                continue
            height, x, y, normal = place
            if abs(dot(shell["normal"], normal)) < facing_settings[0] or \
                    abs(height) > max(patch["limits"]) + facing_settings[3] + 1.0:
                continue
            if inside_patch(patch, x, y, facing_settings[2]):
                return " - ".join(patch["names"])
        return ""

    contact_report(shells, result, pending, reaches, contact_by, design_by, grid, triangles,
                   getattr(classify, "enclosures", {}) or {}, config, log, mesh_label,
                   design_at)
    classify.checks = {"opening": sorted(opening_cells),
                       "small": sorted(set(key[0] for key in small_view)),
                       "narrow": sorted(set(key[0] for key in narrow_front | unknown
                                            | narrow_view)),
                       "leaky": sorted(set(key[0] for key in leaky)),
                       "contact": touching, "excluded": excluded}
    return [tuple(verdicts) for verdicts in result]


def contact_report(shells, result, pending, reaches, contact_by, design_by, grid, triangles,
                   labels, config, log, mesh_label, design_at=None):
    """
    (3.10) 맞닿음 판정을 메시마다 창에:
      - 한 면 방향이 그룹과 맞닿음 (FEM contact_gap 안 · 설계 접촉) 으로 갈린 메시 - 상대 메시 ·
        거리, 설계 접촉 쌍. 간섭이 없는데 절반만 빠졌다면 여기 상대 · 거리가 까닭.
      - 맞닿음에 가깝지만 그룹에 넣은 면 - 법선 contact_gap ~ contact_near_report (10mm) 앞에 다른
        부품 (체결면인데 FEM 에서 떨어진 곳 - 중립면 판 · 와셔 자리). 그룹 (공간) 마다 면 수, 그
        자리에 설계 접촉면이 있는지 (없으면 스캔이 그 접촉을 못 찾은 것).
    """
    gap = float(config.get("contact_gap", 1.0))
    sides_of = ("top", "bottom")
    placed = {}
    for index, verdicts in enumerate(result):
        if not shells[index]["counted"]:
            continue
        for side, verdict in enumerate(verdicts):
            if verdict not in ("internal", "external"):
                continue
            place = labels.get((index, side)) or ("외부" if verdict == "external" else "내부")
            row = placed.setdefault((mesh_label(shells[index]), side), {})
            row[place] = row.get(place, 0) + 1
    gone = {}
    for table, kind in ((contact_by, "맞닿음"), (design_by, "설계 접촉")):
        for (label, side, partner), (count, low, high) in table.items():
            gone.setdefault((label, side), []).append((count, kind, partner, low, high))
    split = []
    for group, entries in gone.items():
        removed = sum(entry[0] for entry in entries)
        kept = sum((placed.get(group) or {}).values())
        if removed >= 10 and kept >= 10:
            split.append((min(removed, kept), group, entries))
    split.sort(key=lambda item: (-item[0], item[1]))
    if split:
        log.w("  한 면 방향이 그룹과 맞닿음으로 갈린 메시 (그룹에 넣은 면 / 뺀 면 - 상대 · 거리):")
        for _, (label, side), entries in split[:8]:
            places = sorted((placed.get((label, side)) or {}).items(),
                            key=lambda item: (-item[1], item[0]))
            log.w("    %s %s : %s / %s" % (
                label[-40:], sides_of[side],
                ", ".join("%s %d" % item for item in places[:3]),
                ", ".join("%s %d (%s%s %.2f~%.2fmm)" % (
                    kind, count, partner[-40:], ", 접촉면에서" if kind == "설계 접촉" else "",
                    low, high) for count, kind, partner, low, high in sorted(
                        entries, key=lambda item: -item[0])[:3])))
        if len(split) > 8:
            log.w("    외 %d 곳" % (len(split) - 8))
    near = float(config.get("contact_near_report", 10.0) or 0.0)
    if near <= gap:
        return
    close = {}
    for key, reach in reaches.items():
        if reach is None or not gap < reach <= near or key not in pending:
            continue
        index, side = key
        verdict = result[index][side]
        if verdict not in ("internal", "external"):
            continue
        origin, normal = pending[key][0], pending[key][1]
        _, owner = first_owner(grid, triangles, origin, normal, index)
        partner = "3D 겉면" if owner == -1 else "막개" if owner is not None and owner < 0 else (
            mesh_label(shells[owner]) if owner is not None else "?")
        entry = close.setdefault((mesh_label(shells[index]), side, partner),
                                 [0, reach, reach, {}, {}])
        entry[0] += 1
        entry[1] = min(entry[1], reach)
        entry[2] = max(entry[2], reach)
        place = labels.get(key) or ("외부" if verdict == "external" else "내부")
        entry[3][place] = entry[3].get(place, 0) + 1
        if design_at is not None:
            pair = design_at(shells[index])
            entry[4][pair] = entry[4].get(pair, 0) + 1
    if not close:
        return
    log.w("  맞닿음에 가깝지만 그룹에 넣은 면 (법선 %.1f ~ %.1fmm 앞에 다른 부품 - 체결면인데 FEM 에서"
          " 떨어졌으면 contact_gap 을 그 거리보다 크게, 또는 설계 접촉 쌍 확인):" % (gap, near))
    ordered = sorted(close.items(), key=lambda item: (-item[1][0], item[0]))
    for (label, side, partner), (count, low, high, places, pairs) in ordered[:10]:
        log.w("    %s %s -> %s : 면 %d, %.2f~%.2fmm (%s)%s" % (
            label[-40:], sides_of[side], partner[-40:], count, low, high, ", ".join(
                "%s %d" % item for item in sorted(places.items(),
                                                  key=lambda item: (-item[1], item[0]))[:3]),
            " - %s" % ", ".join(
                ("설계 접촉 없음 %d" % number) if not pair else
                ("설계 접촉면 위 (%s) %d" % (pair[-50:], number))
                for pair, number in sorted(pairs.items(),
                                           key=lambda item: (-item[1], item[0]))[:2])
            if pairs else ""))
    if len(ordered) > 10:
        log.w("    외 %d 쌍, 면 %d" % (len(ordered) - 10, sum(
            entry[0] for _, entry in ordered[10:])))


# --------------------------------------------------------------------------
# 실행
# --------------------------------------------------------------------------
def scalar_wrapper(helpers, part, value):
    """실수 값을 ScalarFieldWrapper 로 (단위 없음). 못 만들면 None."""
    unit = helpers.get_attr(helpers.get_attr(NXOpen, "Unit"), "Null")
    expressions = helpers.get_attr(part, "Expressions")
    fn = helpers.get_attr(expressions, "CreateSystemExpressionWithUnits")
    if not callable(fn):
        return None
    ok, expression = helpers.call(fn, repr(float(value)), unit)
    if not ok or expression is None:
        return None
    manager = helpers.get_attr(part, "FieldManager")
    fn = helpers.get_attr(manager, "CreateScalarFieldWrapper")
    if not callable(fn):
        return None
    ok, wrapper = helpers.call(fn, expression)
    return wrapper if ok else None


#: 선택지 이름 -> 번호 (녹화 저널에서 확인: SetIntegerPropertyValue 로 넣는다)
#:   propertyTable.SetIntegerPropertyValue("Calculation Method", 1)    Deterministic
#:   propertyTable.SetIntegerPropertyValue("Element Subdivision", 7)   Based on Error Criterion
OPTION_NUMBERS = {
    ("Calculation Method", "Deterministic"): 1,
    ("Element Subdivision", "Based on Error Criterion"): 7,
}


def apply_setting(helpers, part, table, entry):
    """
    Parameters 한 줄을 넣는다. (됐는가, 알림). entry 는 [속성, 값] 또는
    [메서드, 속성, 값] (녹화 저널 그대로). 글자 값(선택지 이름)은 OPTION_NUMBERS 로
    번호를 찾아 넣는다. 번호를 모르는 이름은 넣지 않는다 - 잘못된 번호로 다른 선택지가
    조용히 들어가는 것보다 낫다.
    """
    if len(entry) == 3:
        method, name, value = entry
        fn = helpers.get_attr(table, method)
        if not callable(fn):
            return False, "%s 가 없음" % method
        if "ScalarFieldWrapper" in method and isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            value = scalar_wrapper(helpers, part, value)
        ok, err = helpers.call(fn, name, value)
        return (True, method) if ok else (False, "%s: %s" % (
            method, ("%s" % err).splitlines()[0][:60]))
    name, value = entry
    if not isinstance(value, (bool, int, float)):
        number = OPTION_NUMBERS.get((name, "%s" % value))
        if number is None:
            return False, "선택지 '%s' 의 번호를 모름 - 녹화 저널의 번호가 필요" % value
        value = number
    if isinstance(value, bool):
        methods = ("SetBooleanPropertyValue", "SetLogicalPropertyValue")
    elif isinstance(value, int):
        # 녹화 저널: 선택지도 SetIntegerPropertyValue
        methods = ("SetIntegerPropertyValue", "SetEnumPropertyValue")
    else:
        methods = ("SetDoublePropertyValue", "SetRealPropertyValue",
                   "SetScalarFieldWrapperPropertyValue",
                   "SetBaseScalarFieldWrapperPropertyValue")
    errors = []
    for method in methods:
        fn = helpers.get_attr(table, method)
        if not callable(fn):
            continue
        argument = value
        if "ScalarFieldWrapper" in method:
            argument = scalar_wrapper(helpers, part, value)
            if argument is None:
                continue
        ok, err = helpers.call(fn, name, argument)
        if ok:
            return True, method
        errors.append("%s: %s" % (method, ("%s" % err).splitlines()[0][:50]))
    return False, "; ".join(errors[:2]) or "넣을 메서드가 없음"


def property_names(helpers, table):
    """PropertyTable 의 속성 이름들 (읽을 수 있으면). 녹화 없이 이름을 맞춰 보는 데 쓴다."""
    for method in ("GetPropertyNames", "GetNames"):
        fn = helpers.get_attr(table, method)
        if callable(fn):
            ok, names = helpers.call(fn)
            if ok and names:
                try:
                    return ["%s" % name for name in names]
                except TypeError:
                    pass
    return []


def find_simulation_object(helpers, simulation, name):
    """이름이 같은 시뮬레이션 객체 (BC). 못 찾거나 못 읽으면 None."""
    for attribute in ("BCs", "Bcs", "SimulationObjects"):
        collection = helpers.get_attr(simulation, attribute)
        if collection is None:
            continue
        try:
            for item in collection:
                if helpers.named(item) == name:
                    return item
        except Exception:
            pass
    return None


def create_enclosure(helpers, part, simulation, name, regions, settings, config,
                     log, notes):
    """
    Enclosure Radiation 시뮬레이션 객체 하나. regions = [(선택 번호, 그룹)] (Top, Bottom).
    Thermal Coupling 과 같은 길 (녹화로 확인된 CreateBcBuilderForSimulationObjectDescriptor
    -> TargetSetManager.SetTargetSetGroup -> PropertyTable -> CommitAddBc).
    돌려주는 것: Parameters 한 줄마다 (entry, 됐는가, 알림), 속성 이름들.
    """
    descriptor = config.get("radiation_descriptor") or "Enclosure Radiation"
    label = int(config.get("radiation_label", 1))
    builder, errors = None, []
    for method in ("CreateBcBuilderForSimulationObjectDescriptor",
                   "CreateBcBuilderForSimobjectDescriptor"):
        fn = helpers.get_attr(simulation, method)
        if not callable(fn):
            continue
        ok, result = helpers.call(fn, descriptor, name, label)
        if ok and result is not None:
            builder = result
            notes.add("Radiation builder: %s(\"%s\")" % (method, descriptor))
            break
        errors.append("%s: %s" % (method, ("%s" % result).splitlines()[0][:80]))
    if builder is None:
        raise RuntimeError("'%s' builder 를 만들지 못함 (radiation_descriptor 확인): %s"
                           % (descriptor, "; ".join(errors) or "메서드 없음"))
    try:
        helpers.call(setattr, builder, "BcName", name)
        manager = helpers.get_attr(builder, "TargetSetManager")
        setter = helpers.get_attr(manager, "SetTargetSetGroup")
        if not callable(setter):
            raise RuntimeError("TargetSetManager.SetTargetSetGroup 이 없습니다")
        # 녹화 저널: SetTargetSetGroup(0, CaeSetGroupFilterType.Element, caeGroup1)
        #            SetTargetSetGroup(1, CaeSetGroupFilterType.ShellElement, caeGroup1)
        # 2D 만 고르는 ShellElement 를 먼저, NX 가 받지 않으면 Element 로.
        filters = [config.get("radiation_filter_type") or "ShellElement"] + [
            name for name in (config.get("radiation_filter_fallback") or ["Element"])
            if name != config.get("radiation_filter_type")]
        for index, group in regions:
            problems = []
            for name in filters:
                ftype = helpers.filter_type(name)
                if ftype is None:
                    problems.append("%s: 필터 없음" % name)
                    continue
                ok, err = helpers.call(setter, index, ftype, group)
                if ok:
                    notes.add("Radiation 영역 필터: %s" % name)
                    break
                problems.append("%s: %s" % (name, ("%s" % err).splitlines()[0][:60]))
            else:
                raise RuntimeError("영역 %d 에 그룹을 넣지 못함: %s"
                                   % (index, "; ".join(problems)))
        # (3.17) Radiation 폴더 (없으면 Simulation Object Container 에 만듦)
        folder_name = config.get("destination_folder") or ""
        pending_folder = helpers.set_destination_folder(builder, simulation, folder_name, notes) \
            if hasattr(helpers, "set_destination_folder") else None
        table = helpers.get_attr(builder, "PropertyTable")
        names = property_names(helpers, table) if table is not None else []
        results = []
        for entry in settings or []:
            if table is None:
                results.append((entry, False, "PropertyTable 이 없음"))
                continue
            ok, message = apply_setting(helpers, part, table, list(entry))
            results.append((entry, ok, message))
        for method in ("CommitAddBc", "CommitBc", "Commit"):
            commit = helpers.get_attr(builder, method)
            if not callable(commit):
                continue
            ok, result = helpers.call(commit)
            if ok:
                notes.add("Radiation 커밋: builder.%s()" % method)
                if pending_folder is not None and result is not None:
                    helpers.move_to_folder(simulation, pending_folder, folder_name, [result],
                                           notes)
                return results, names
        raise RuntimeError("Enclosure Radiation 커밋 실패")
    finally:
        destroy = helpers.get_attr(builder, "Destroy")
        if callable(destroy):
            helpers.call(destroy)


def setting_text(entry):
    """Parameters 한 줄을 사람이 읽게."""
    name, value = entry[-2], entry[-1]
    if isinstance(value, bool):
        value = "켬" if value else "끔"
    return "%s = %s" % (name, value)


def group_labels(helpers, part):
    """part 에 있는 CAE 그룹의 라벨들 (새 그룹은 겹치지 않는 라벨로 만든다)."""
    labels, count = set(), 0
    groups = helpers.get_attr(part, "CaeGroups")
    try:
        for group in groups or []:
            count += 1
            value = helpers.get_attr(group, "Label")
            try:
                labels.add(int(value))
            except (TypeError, ValueError):
                pass
    except Exception:
        pass
    if count and not labels:
        labels.add(9000)        # 라벨을 못 읽으면 TC 그룹 번호와 멀리 떨어진 곳부터
    return labels


def group_size(helpers, group):
    """그룹 안 요소 수. 못 읽으면 None."""
    fn = helpers.get_attr(group, "GetEntities")
    if not callable(fn):
        return None
    ok, entities = helpers.call(fn)
    try:
        return len(entities) if ok and entities is not None else None
    except TypeError:
        return None


def load_config(helpers, part, log):
    config = dict(DEFAULTS)
    for directory in helpers.search_directories(part):
        path = os.path.join(directory, CONFIG_FILENAME)
        if os.path.isfile(path):
            data, problem = helpers.read_json(path)
            if problem or not isinstance(data, dict):
                log.w("[멈춤] 설정 파일을 읽지 못해 실행하지 않았습니다: %s" % path)
                for line in problem or ["{ ... } 모양이 아닙니다"]:
                    log.w("  %s" % line)
                return None
            config.update(data)
            log.w("  설정   : %s" % path)
            return config
    log.w("  설정   : (기본값)")
    return config


def shown_label(helpers, element):
    """(0.9.13) 요소의 Label 속성 (.sim 에서 NX 가 보이는 번호 - 어셈블리 FEM 이면 FEM 안 번호와 다를 수 있다)."""
    value = helpers.get_attr(element, "Label")
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def elements_named(helpers, shells, entry, how=None):
    """
    요소를 적은 것 -> 그 2D 요소 번호들. 적는 법 (0.9.13 - NX 가 보이는 그대로도):
      1234                 : 그 번호 (NX 가 보이는 번호 또는 FEM 안 번호) - FEM 이 여럿이면 겹칠 수 있다
      "STS_Baffle:1234"    : 그 FEM 의 번호
      "E27121 [807]"       : NX 에 보이는 그대로 - 앞 숫자는 요소 번호, [] 안은 FE 모델 번호 또는 FEM 안 번호
    how 에 (찾은 방법) 을 넣는다.
    """
    text = "%s" % entry
    fem_part, label_part = "", text
    if not re.search(r"\[\s*\d+\s*\]", text):
        fem_part, _, label_part = text.rpartition(":")
    numbers = [int(value) for value in re.findall(r"\d+", label_part)]
    if not numbers or len(numbers) > 2:
        return []

    def in_fem(shell):
        return not fem_part.strip() or helpers.fem_key(fem_part) in (
            helpers.fem_key(shell["fem"]), helpers.fem_key(file_stem(shell["fem"])))
    shells_in = [(index, shell) for index, shell in enumerate(shells) if in_fem(shell)]
    if len(numbers) == 2:
        first, second = numbers
        tries = [("NX 번호 %d, FE 모델 [%d]" % (first, second),
                  lambda shell: shell.get("shown") == first and shell.get("occurrence") == second),
                 ("FEM 안 번호 %d, FE 모델 [%d]" % (first, second),
                  lambda shell: shell.get("label") == first and shell.get("occurrence") == second),
                 ("NX 번호 %d, FEM 안 번호 %d" % (first, second),
                  lambda shell: shell.get("shown") == first and shell.get("label") == second),
                 ("NX 번호 %d" % first, lambda shell: shell.get("shown") == first
                  and shell.get("shown") != shell.get("label")),
                 ("FEM 안 번호 %d" % first, lambda shell: shell.get("label") == first),
                 ("FEM 안 번호 %d" % second, lambda shell: shell.get("label") == second)]
    else:
        number = numbers[0]
        tries = [("NX 번호 %d" % number, lambda shell: shell.get("shown") == number
                  and shell.get("shown") != shell.get("label")),
                 ("번호 %d" % number, lambda shell: shell.get("label") == number)]
    for text_of, test in tries:
        found = [index for index, shell in shells_in if test(shell)]
        if found:
            if how is not None:
                how.append(text_of)
            return found
    return []


#: (3.15) 자세한 로그 파일 이름 - (3.29) 이 저널 폴더 (nx_radiation_progress.txt 옆)
LOG_FILENAME = "nx_radiation_groups_log.txt"


def log_folder(part=None, get=None):
    """
    (3.29) 로그 파일 (보고서 · 진행 상황) 을 둘 폴더: 이 저널 파일이 있는 폴더. 거기에 쓸 수 없으면
    열린 part (.sim / .prt) 폴더, 그것도 안 되면 현재 폴더. 환경 변수 NX_THERMAL_LOG_DIR 가 있으면
    그곳이 먼저 (시험용 · 다른 곳에 모으고 싶을 때).
    """
    candidates = [os.environ.get("NX_THERMAL_LOG_DIR") or ""]
    try:
        candidates.append(os.path.dirname(os.path.abspath(__file__)))
    except Exception:
        pass
    try:
        candidates.append(os.path.dirname("%s" % (get(part, "FullPath") or ""))
                          if part is not None and get else "")
    except Exception:
        pass
    for folder in candidates:
        if folder and os.path.isdir(folder) and os.access(folder, os.W_OK):
            return folder
    return os.getcwd()


def main():
    """(3.15) 끝나면 (멈춰도) 요약만 보인 창에 자세한 로그 파일 자리를 알린다."""
    try:
        return run_main()
    finally:
        log, path = getattr(run_main, "log", None), getattr(run_main, "log_path", None)
        run_main.log = run_main.log_path = None
        if log is not None and path and hasattr(log, "finish"):
            log.finish(path)


def run_main():
    session = NXOpen.Session.GetSession()
    helpers = load_helpers()
    part = helpers.current_part(session)
    if part is None:
        raise RuntimeError("열려 있는 part 가 없습니다.")
    log = helpers.Log(session)
    notes = set()
    getattr(helpers, "FOLDERS", {}).clear()
    folder = log_folder(part, helpers.get_attr)
    run_main.log, run_main.log_path = log, os.path.join(folder, LOG_FILENAME)
    log.w("=" * 74)
    log.w("복사(Radiation) Enclosure 그룹 만들기  (버전 %s)" % VERSION)
    log.w("=" * 74)
    log.w("  part   : %s" % (helpers.get_attr(part, "FullPath") or helpers.named(part)))
    config = load_config(helpers, part, log)
    if config is None:
        return
    if hasattr(log, "summary_only") and helpers.window_mode(config) != "full":
        # 요소 진단 (explain_elements 를 적었을 때만 나오는 단락) 도 창에 - 일부러 물은 것이다
        log.summary_only(("요약", "요소 진단"))
        if hasattr(log, "hold_window"):
            # (0.9.11) 전달용 요약을 창 · 로그 파일 맨 위에 (끝에 있으면 찾기 힘들다)
            log.hold_window()
    dry_run = bool(config.get("dry_run", False))
    if dry_run:
        log.w("  *** DRY RUN : 개수만 보이고 그룹은 만들지 않습니다 ***")

    watch = helpers.Stopwatch()
    # 구조 설계에서 맞닿은 부품 면 - 그 면을 향한 요소 면은 복사하지 않는다
    patches, contact_problem = None, "끔 (design_contacts: false)"
    if config.get("design_contacts", True):
        patches, contact_problem = design_contacts(helpers, part, config, log)
        watch.lap("설계 접촉면%s" % (" (볼트 스캔)" if config.get("run_scan", True)
                                    else ""))

    started = time.time()
    occurrences = helpers.find_occurrences(part, log, notes)
    shells, solids, stats = collect(helpers, occurrences, config, log, notes)
    watch.lap("요소 읽기 (%d 개)" % (len(shells) + len(solids)))
    log.w("  FE 모델: FEModelOccurrence %d 개, 요소 %s"
          % (len(occurrences), ", ".join("%s %d" % (key, stats[key])
                                         for key in sorted(stats)) or "없음"))
    if not shells:
        log.w("")
        log.w("2D 요소를 하나도 읽지 못했습니다. .sim 을 열고 실행하셨는지 확인해 주세요.")
        return

    # 판정 이유를 볼 요소 (explain_elements: 라벨 또는 "FEM이름:라벨")
    asked = config.get("explain_elements") or []
    wanted = set()
    asked_notes = []
    for entry in asked:
        how = []
        found = elements_named(helpers, shells, entry, how)
        fems = sorted(set(os.path.basename("%s" % shells[index]["fem"]) for index in found))
        if len(fems) > 3:
            # (0.9.13) 번호만 적어 FEM 여러 곳에서 같은 번호가 나오면 진단하지 않고 고를 FEM 을 알린다
            asked_notes.append(
                "  '%s' 는 FEM %d 곳에 같은 번호가 있어 진단하지 않음: %s 외 - NX 에 보이는 그대로"
                " (\"E27121 [807]\") 나 \"FEM이름:번호\" (\"%s:%s\") 로 적어 주세요"
                % (entry, len(fems), ", ".join(file_stem(name) for name in fems[:4]),
                   file_stem(fems[0]), ("%s" % entry).split(":")[-1].strip()))
            continue
        if found:
            asked_notes.append("  '%s' -> %s: %s" % (entry, how[0] if how else "", ", ".join(
                "%s 의 %d" % (file_stem(os.path.basename("%s" % shells[index]["fem"])),
                             shells[index]["label"]) for index in found[:3])))
        wanted.update(found)
    # (3.32) space_join: 요소 번호로 정한 공간 잇기 - [["외부", 요소], [요소, 요소]]
    config["_space_join"] = []
    for group in config.get("space_join") or []:
        group = list(group) if isinstance(group, (list, tuple)) else [group]
        to_outer = any(("%s" % item).strip().lower() in ("외부", "external", "outside")
                       for item in group)
        indices, missing = [], []
        for item in group:
            if ("%s" % item).strip().lower() in ("외부", "external", "outside"):
                continue
            found = elements_named(helpers, shells, item)
            if not found:
                missing.append("%s" % item)
            indices += found
        text = " + ".join("%s" % item for item in group)
        if missing:
            log.w("  [주의] space_join 의 요소를 찾지 못함: %s (%s)" % (", ".join(missing), text))
        config["_space_join"].append((to_outer, indices, text))
    folder = log_folder(part, helpers.get_attr)
    progress = Progress(log, os.path.join(folder, "nx_radiation_progress.txt"))
    verdicts = classify(shells, solids, config, log, patches, wanted, progress,
                        solid_fems=getattr(collect, "solid_fems", None))
    space_report = getattr(classify, "enclosure_report", []) or []
    declared = getattr(classify, "declared", False)
    method = getattr(classify, "method", "legacy")
    if space_report:
        link = getattr(classify, "link", {}) or {}
        log.w("  내부 공간 %d 개 (%s - 공간마다 그룹 두 개 · Enclosure 하나%s):"
              % (len(space_report), {"declared": "지정한 벽으로 둘러싸인 곳",
                                     "auto": "구조물로 둘러싸인 공기 덩어리"}.get(
                                         method, "서로 보는 면끼리"),
                 "" if len(space_report) > 1 or declared else ", 하나뿐이라 예전 이름"))
        for entry in space_report:
            tops = sum(1 for _, side in entry["keys"] if side == 0)
            text = ", ".join("%s %d%%" % (name, int(round(100 * share)))
                             for name, share in entry["meshes"][:3])
            log.w("    #%-4s 면 %6d (top %d / bottom %d) - %s%s"
                  % (entry["label"], len(entry["keys"]), tops, len(entry["keys"]) - tops,
                     text, " 외 %d" % (len(entry["meshes"]) - 3)
                     if len(entry["meshes"]) > 3 else ""))
            where = []
            if entry["voxel"]:
                where.append("닫힌 공간 %s" % ", ".join("#%d" % space
                                                   for space in entry["voxel"][:6]))
            if entry["unknown"]:
                where.append("좁은 틈 · 공간 모름 %d 면을 광선 · 이웃으로 이음"
                             % entry["unknown"])
            if entry.get("pooled"):
                where.append("작은 무리 %d 개를 모음 (internal_min_faces %s 면 미만)"
                             % (entry["pooled"], config.get("internal_min_faces", 20)))
            if where:
                log.w("          %s" % ", ".join(where))
        if method == "legacy":
            log.w("    잇기: 광선 %d 개, %.1f 초, 작은 구멍 (%.0fmm 미만) 너머라 안 이은 광선"
                  " %d%s" % (link.get("rays", 0), link.get("seconds", 0.0),
                            float(config.get("small_hole_size", 15.0)),
                            link.get("holes", 0),
                            " - [주의] link_seconds 에서 멈춤, 남은 %d 면은 공간 · 이웃으로만"
                            % link["stopped"] if link.get("stopped") else ""))
    progress.note("면 가르기 끝", force=True)
    watch.lap("면 가르기")
    # 그룹 계획: (그룹 이름, 요소들, 쪽 0 top / 1 bottom, 종류). 내부 공간이 둘 이상이면 공간
    # 마다 그룹 두 개 · Enclosure 하나 (3.1). 하나뿐이면 예전 이름 그대로.
    report = getattr(classify, "enclosure_report", []) or []
    split = len(report) > 1 or declared
    plan = []
    for key, kind, side in (("external_top", "external", 0),
                            ("external_bottom", "external", 1)):
        plan.append((config.get(key) or DEFAULTS[key],
                     [shell for shell, verdict in zip(shells, verdicts)
                      if verdict[side] == kind], side, kind))
    enclosures = []          # (Radiation 이름, 종류, top 그룹, bottom 그룹)
    enclosures.append((config.get("external_radiation_name")
                       or DEFAULTS["external_radiation_name"], "external",
                       plan[0][0], plan[1][0]))
    if split:
        for entry in report:
            names_of = [(config.get(key) or DEFAULTS[key]).format(n=entry["label"])
                        for key in ("internal_space_top", "internal_space_bottom",
                                    "internal_space_radiation")]
            for side in (0, 1):
                plan.append((names_of[side], [shells[index] for index, which in
                                              sorted(entry["keys"]) if which == side],
                             side, "internal"))
            enclosures.append((names_of[2], "internal", names_of[0], names_of[1]))
    else:
        for key, side in (("internal_top", 0), ("internal_bottom", 1)):
            plan.append((config.get(key) or DEFAULTS[key],
                         [shell for shell, verdict in zip(shells, verdicts)
                          if verdict[side] == "internal"], side, "internal"))
        enclosures.append((config.get("internal_radiation_name")
                           or DEFAULTS["internal_radiation_name"], "internal",
                           plan[2][0], plan[3][0]))
    tally = {}
    for verdict in verdicts:
        for value in verdict:
            if value is not None:
                tally[value] = tally.get(value, 0) + 1
    log.w("  가르는 데 %.1f 초 (면 %d 개)"
          % (time.time() - started, 2 * sum(1 for s in shells if s["counted"])))

    if asked:
        log.section("요소 진단 (explain_elements)")
        for line in asked_notes:
            log.w(line)
        if not wanted:
            log.w("  적은 요소를 2D 요소 중에서 찾지 못했습니다: %s"
                  % ", ".join("%s" % entry for entry in asked))
        names_of = {"external": "외부", "internal": "내부", "material": "재료 안",
                    "contact": "맞닿음", "design_contact": "설계 접촉", None: "대상 아님"}
        for index in sorted(wanted, key=lambda i: (shells[i]["fem"], shells[i]["label"])):
            shell = shells[index]
            log.w("  Element %d (%s)%s" % (shell["label"], os.path.basename(
                "%s" % shell["fem"]), "".join(part for part in (
                    " NX 번호 %d" % shell["shown"] if shell.get("shown") not in (
                        None, shell["label"]) else "",
                    " FE 모델 [%d]" % shell["occurrence"] if shell.get("occurrence") is not None
                    else ""))))
            traces = getattr(classify, "traces", None) or {}
            for line in traces.get((index, -1), []):
                log.w("    %s" % line)
            for side, side_name in ((0, "top   "), (1, "bottom")):
                verdict = verdicts[index][side]
                log.w("    %s : %s%s" % (side_name, names_of.get(verdict, verdict),
                                        "" if (index, side) not in classify.details else
                                        " - " + classify.details[(index, side)]))
                for line in traces.get((index, side), []):
                    log.w("             %s" % line)
                note = (getattr(classify, "design_notes", {}) or {}).get((index, side))
                if note:
                    log.w("             (%s)" % note)

    log.section("계획" if dry_run else "생성")
    target = "%s" % (helpers.get_attr(part, "FullPath") or helpers.named(part))
    log.w("  그룹을 만들 곳: %s" % target)
    if not target.lower().endswith(".sim"):
        log.w("  [주의] 작업 part 가 .sim 이 아닙니다 - 그룹이 이 파일에 생깁니다. .sim 을"
              " 작업 part 로 두고 실행해 주세요")
    created, failures, existing = 0, [], []
    if not dry_run:
        session.SetUndoMark(NXOpen.Session.MarkVisibility.Visible,
                            "Create Radiation Groups")
    # 라벨을 비워 두지 않는다 - 이미 있는 그룹(TC 그룹 등)과 겹치지 않는 번호로
    used = group_labels(helpers, part)
    for name, chosen, side, kind in plan:
        head = "  %-26s 요소 %6d 개  (%s 면이 %s)" % (
            name, len(chosen), "top" if side == 0 else "bottom",
            "외부 열환경을 봄" if kind == "external" else "내부를 봄")
        if dry_run:
            log.w(head + "  -> 계획만 (DRY RUN)")
            continue
        if not chosen:
            log.w(head + "  -> 요소가 없어 만들지 않음")
            continue
        if helpers.find_group(part, name) is not None:
            existing.append(name)
            log.w(head + "  -> [건너뜀] 이름이 같은 그룹이 이미 있음 (지우거나 이름을"
                  " 바꾸고 다시 실행)")
            continue
        label = max(used | set([0])) + 1
        used.add(label)
        try:
            helpers.create_group(part, name, label, chosen, log, notes)
        except Exception as exc:
            failures.append((name, "%s" % exc))
            log.w(head + "  -> [실패] %s" % ("%s" % exc).splitlines()[0])
            continue
        # 만든 뒤 .sim 에 정말 있는지 다시 찾아 본다
        made = helpers.find_group(part, name)
        if made is None:
            failures.append((name, "커밋은 됐지만 그룹이 보이지 않음"))
            log.w(head + "  -> [실패] 커밋은 됐지만 %s 에서 그룹이 보이지 않음"
                  % os.path.basename(target))
            continue
        created += 1
        size = group_size(helpers, made)
        log.w(head + "  -> 만듦 (라벨 %d%s)"
              % (label, ", 그룹 안 요소 %d 개" % size if size is not None else ""))

    # 점검 그룹 (Radiation 에는 쓰지 않음)
    checks = getattr(classify, "checks", {}) or {}
    if config.get("check_groups", True):
        for key, kind, meaning in (
                ("check_narrow", "narrow",
                 "앞이 좁은 면 (틈) · 공간을 못 정한 면 - 틈을 따라가 정함"),
                ("check_leaky_space", "leaky",
                 "새는 닫힌 공간이라 공간 전체를 외부로 둠"),
                ("check_small_view", "small",
                 "내부로 뒀지만 우주가 조금 보임"),
                ("check_contact", "contact",
                 "맞닿음 (FEM 1mm 안 · 설계 접촉) 으로 뺀 면이 있음"),
                ("check_excluded", "excluded",
                 "양면 다 빠져 어느 그룹에도 없음"),
                ("check_opening", "opening",
                 "좁은 목 (경통 · 구멍) 둘레")):
            name = config.get(key) or DEFAULTS[key]
            chosen = [shells[index] for index in checks.get(kind, [])]
            head = "  %-26s 요소 %6d 개  (점검: %s)" % (name, len(chosen), meaning)
            if dry_run:
                log.w(head + "  -> 계획만 (DRY RUN)")
                continue
            if not chosen:
                log.w(head + "  -> 없음")
                continue
            if helpers.find_group(part, name) is not None:
                log.w(head + "  -> [건너뜀] 이름이 같은 그룹이 이미 있음 (지우고 다시 실행)")
                continue
            label = max(used | set([0])) + 1
            used.add(label)
            try:
                helpers.create_group(part, name, label, chosen, log, notes)
                log.w(head + "  -> 만듦 (점검 그룹, 라벨 %d)" % label)
            except Exception as exc:
                log.w(head + "  -> [실패] %s" % ("%s" % exc).splitlines()[0])

    if not dry_run:
        watch.lap("그룹 만들기")

    # Enclosure Radiation 두 개: 외부 (Radiative Environment 포함) · 내부 (환경 없음)
    radiation_made, radiation_failed, unset = [], [], []
    names_shown = False
    if config.get("create_radiation", True):
        log.section("Radiation (Enclosure Radiation)")
        simulation = helpers.get_attr(part, "Simulation")
        top_index = int(config.get("top_side_set", 0))
        bottom_index = int(config.get("bottom_side_set", 1))
        for name, prefix, top_name, bottom_name in enclosures:
            kind = "외부" if prefix == "external" else "내부"
            settings = config.get("%s_radiation_settings" % prefix)
            if settings is None:
                settings = DEFAULTS["%s_radiation_settings" % prefix]
            group_names = (top_name, bottom_name)
            found = [helpers.find_group(part, group) for group in group_names]
            regions = [(index, group) for index, group in
                       zip((top_index, bottom_index), found) if group is not None]
            log.w("  %-16s Top Side Region: %s, Bottom Side Region: %s"
                  % (name, group_names[0] if found[0] is not None else "(없음)",
                     group_names[1] if found[1] is not None else "(없음)"))
            log.w("    Parameters: %s" % ", ".join(setting_text(entry)
                                                    for entry in settings))
            if dry_run:
                log.w("    -> 계획만 (DRY RUN)")
                continue
            if not regions:
                log.w("    -> %s 그룹이 없어 만들지 않음" % kind)
                continue
            if simulation is None:
                radiation_failed.append((name, "Simulation 이 없음"))
                log.w("    -> [실패] .sim 에 Simulation 이 없음")
                continue
            if find_simulation_object(helpers, simulation, name) is not None:
                log.w("    -> [건너뜀] 이름이 같은 시뮬레이션 객체가 이미 있음 (지우거나 이름을"
                      " 바꾸고 다시 실행)")
                continue
            try:
                results, names = create_enclosure(
                    helpers, part, simulation, name, regions, settings, config,
                    log, notes)
            except Exception as exc:
                radiation_failed.append((name, "%s" % exc))
                log.w("    -> [실패] %s" % ("%s" % exc).splitlines()[0][:110])
                continue
            radiation_made.append(name)
            log.w("    -> 만듦")
            for entry, ok, message in results:
                log.w("       %-50s %s" % (setting_text(entry)[:50],
                                           "넣음" if ok else "[못 넣음] %s" % message))
                if not ok:
                    unset.append((name, setting_text(entry)))
            if any(not ok for _, ok, _ in results) and names and not names_shown:
                names_shown = True
                log.w("       이 객체의 Parameters 속성 이름: %s"
                      % ", ".join(names[:40]))
        watch.lap("Radiation 만들기")
    log.section("요약")
    log.w("  버전 %s" % VERSION)
    log.w("  시간: %s" % watch.text())
    if getattr(classify, "digest", None):
        # (0.9.3) 결과가 정답과 다를 때 이 줄들만 옮겨 주면 된다 - I = 내부 공간, E = 바깥으로 둔 덩어리
        # (규칙: 비율 · 넓이 · 덮개 · 구멍 · 넓게), 뒤는 본 비율 / 열린 넓이 mm2 | 면 넓이 많은 메시 %
        # (0.9.4) 시작 · 끝 줄 사이만. 틀린 공간의 I · E 줄만 옮겨도 된다
        block = ["  ===== 전달용 요약 시작 (결과가 이상할 때만 - 틀린 공간의 I · E 줄만 옮겨도 됩니다)"
                 " ====="]
        for number, text in enumerate(classify.digest):
            if not number:
                text = "%s, %s, 섬 %d" % (VERSION.split()[0], text,
                                         (getattr(classify, "islands", None) or (0, 0))[0])
            block.append("    %s" % text)
        block.append("  ===== 전달용 요약 끝 (I 내부 공간, E 바깥으로 둔 덩어리, J 작은 공간, C · T · P · N"
                     " · F · K 맞닿음, Q 좁은 틈 - 뜻은 README) =====")
        # (0.9.11) 창 · 로그 파일 맨 위에 둔다 (창을 모으지 않는 full 모드면 예전처럼 여기에)
        if not (hasattr(log, "pin") and log.pin(block)):
            for line in block:
                log.w(line)
        else:
            log.w("  전달용 요약: 창 · 로그 파일 맨 위")
    log.w("  그룹에는 2D 요소만: 2D %d 개 (대상 %d). 3D 요소 %d 개는 광선을 막고 재료 안을"
          " 가리는 데만 씀" % (len(shells), sum(1 for s in shells if s["counted"]),
                          len(solids)))
    if stats.get("2D 로 읽혔지만 입체"):
        log.w("  [주의] 2D 로 읽혔지만 절점이 한 평면에 없어 3D 로 본 요소 %d 개 - 그룹에"
              " 넣지 않음" % stats["2D 로 읽혔지만 입체"])
    log.w("  면 판정: 외부 %d, 내부 %d, 재료 안 (코팅의 솔리드 쪽 · 솔리드와 맞닿음) %d,"
          " 맞닿은 면 (FEM 법선 %.1fmm 안) %d"
          % (tally.get("external", 0), tally.get("internal", 0),
             tally.get("material", 0), float(config.get("contact_gap", 1.0)),
             tally.get("contact", 0)))
    geometry = getattr(classify, "geometry", None)
    if geometry:
        launched = getattr(classify, "launched", None) or {}
        log.w("  공간 형상: %s" % ("설계 (3D 구조 모델) - 요소 면을 제 부품 재료 밖 공기에서 봄 %d,"
                                " 설계에서 맞닿아 뺌 %d, 설계에서는 맞닿았지만 FEM 앞은 다른 부품 %d,"
                                " 재료 속에서 공기를 못 찾음 %d"
                                % (launched.get("air", 0), launched.get("touch", 0),
                                   launched.get("fem", 0), launched.get("none", 0))
                                if geometry[0] == "design" else "FEM (%s)" % geometry[1]))
    compare = getattr(classify, "compare", None)
    if compare:
        same, flips, moved = compare
        log.w("  FEM 형상으로 나눴다면 (space_compare): 같은 쪽 %d 면%s"
              % (same, "".join(", %s %d" % (way, flips[way]) for way in sorted(flips))
                 or " - 다른 면 없음"))
        for (label, side), ways in moved[:6]:
            log.w("    %s %s : %s" % (label[-40:], ("top", "bottom")[side], ", ".join(
                "%s %d" % (way, count) for way, count in sorted(ways.items()))))
        if len(moved) > 6:
            log.w("    외 %d 곳" % (len(moved) - 6))
    outer_merges = getattr(classify, "outer_merges", None) or []
    if outer_merges:
        log.w("  바깥과 합친 닫힌 덩어리 %d 개 (면 광선이 바깥에 space_open_share %.0f%% 이상 -"
              " 그 안 면은 외부. 내부로 두려면 샌 곳을 막거나 (close_openings) space_open_share 를"
              " 그 %% 위로, 또는 space_keep):"
              % (len(outer_merges), 100.0 * getattr(classify, "open_share", 0.01)))
        for extent, faces_count, _, fraction, parts, spots, _ in outer_merges[:3]:
            log.w("    약 %s mm (면 %d - %s) 바깥 %.1f%%%s"
                  % (" x ".join("%.0f" % value for value in extent), faces_count,
                     ", ".join("%s %d%%" % (label[-32:], int(round(100 * share)))
                               for label, share in parts[:2]), 100.0 * fraction,
                     " - 샌 곳: %s" % leak_text(spots[:2]) if spots else ""))
        if len(outer_merges) > 3:
            log.w("    외 %d 개, 면 %d" % (len(outer_merges) - 3,
                                      sum(entry[1] for entry in outer_merges[3:])))
    if patches is not None:
        log.w("  설계 접촉 (구조 모델에서 맞닿은 면을 향함) %d 면 뺌 - 접촉면 %d 곳"
              % (tally.get("design_contact", 0), len(patches)))
        unknown = getattr(classify, "unknown_parts", None) or []
        if unknown:
            log.w("  설계 접촉 부품 중 FEM 파일 · 메시 이름에 없는 것 %d 개 (그 접촉은 앞 요소가 상대"
                  " 부품인지 가리지 못하고 거리만 - 3.16): %s%s"
                  % (len(unknown), ", ".join(unknown[:8]),
                     " 외 %d" % (len(unknown) - 8) if len(unknown) > 8 else ""))
        # 부품 쌍마다 뺀 면 수 (0 이면 FEM 에서 그 자리에 상대 부품이 없거나 요소가 두께 밖)
        pairs = {}
        for number, patch in enumerate(patches):
            name = " - ".join(patch["names"])
            pairs[name] = pairs.get(name, 0) + \
                (getattr(classify, "design_counts", {}) or {}).get(number, 0)
        if pairs:
            entries = ["%s %d" % (name, pairs[name])
                       for name in sorted(pairs, key=lambda name: (-pairs[name], name))]
            log.w("  설계 접촉 쌍 (뺀 면 수):")
            line = ""
            for entry in entries:
                if line and len(line) + len(entry) > 100:
                    log.w("    " + line)
                    line = ""
                line = entry if not line else line + ", " + entry
            if line:
                log.w("    " + line)
        missed = getattr(classify, "design_misses", {}) or {}
        if missed:
            by_pair = {}
            for (number, reason), (count, low, high, labels) in missed.items():
                reasons = by_pair.setdefault(" - ".join(patches[number]["names"]), {})
                item = reasons.setdefault(reason, [0, low, high, {}])
                item[0] += count
                if low is not None:
                    item[1] = low if item[1] is None else min(item[1], low)
                    item[2] = high if item[2] is None else max(item[2], high)
                for label, number_of in labels.items():
                    item[3][label] = item[3].get(label, 0) + number_of
            log.w("  설계 접촉면 위인데 못 뺀 면 (쌍마다 - 앞이 빔: 설계 윤곽이 FEM 보다 넓은 곳,"
                  " FEM 상대가 멂: 상대 두께 + design_fem_gap %.0fmm 너머, 앞 요소가 상대 부품이"
                  " 아님: 앞에 다른 부품이 보임 - 상대가 FEM 에서 설계보다 좁음, 접촉면 앞에"
                  " 다른 요소):" % float(config.get("design_fem_gap", 10.0) or 0.0))
            ordered = sorted(by_pair.items(), key=lambda item: (
                -sum(value[0] for value in item[1].values()), item[0]))
            for name, reasons in ordered[:10]:
                log.w("    %s : %s" % (name, ", ".join(
                    "%s %d%s%s" % (reason, count, " (앞 %.1f~%.1fmm)" % (low, high)
                                   if low is not None else "",
                                   " - 앞 요소 %s" % ", ".join(
                                       "%s %d" % (label[-36:], number) for label, number in
                                       sorted(labels.items(), key=lambda item: -item[1])[:2])
                                   if labels else "")
                    for reason, (count, low, high, labels) in sorted(
                        reasons.items(), key=lambda item: -item[1][0]))))
            if len(ordered) > 10:
                log.w("    외 %d 쌍" % (len(ordered) - 10))
    else:
        log.w("  [주의] 설계 접촉은 빼지 않았습니다: %s" % contact_problem)
    both = sum(1 for verdict in verdicts if verdict == ("external", "external"))
    if both:
        log.w("  양면이 다 외부인 요소 %d 개 (얇은 판 · 안테나 등)" % both)
    if dry_run:
        log.w("  DRY RUN 이라 그룹을 만들지 않았습니다.")
    elif created:
        log.w("  그룹 %d 개를 만들었습니다 (%s 에서 다시 찾아 확인). 되돌리려면 Ctrl+Z"
              " 한 번 - 그룹 · Radiation 함께 (undo mark: Create Radiation Groups)"
              % (created, os.path.basename(target)))
    else:
        log.w("  [주의] 그룹을 하나도 만들지 않았습니다 - '생성' 의 그룹 줄 끝(-> ...)에"
              " 이유가 있습니다")
    if existing:
        log.w("  [주의] 이미 있어 건너뛴 그룹: %s" % ", ".join(existing))
    if config.get("create_radiation", True) and not dry_run:
        log.w("  Enclosure Radiation %d 개를 만들었습니다%s"
              % (len(radiation_made), ": " + ", ".join(radiation_made)
                 if radiation_made else ""))
        if unset:
            log.w("  [주의] Parameters 중 넣지 못한 것 %d 개 - NX 에서 열어 확인해 주세요: %s"
                  % (len(unset), "; ".join("%s %s" % item for item in unset[:6])))
            log.w("         녹화 저널(Enclosure Radiation 하나 만들기)의 propertyTable 줄을"
                  " 알려 주시면 자동으로 넣게 하겠습니다")
        for line in (helpers.folder_lines("Radiation") if hasattr(helpers, "folder_lines")
                     else []):
            log.w(line)
        for name, message in radiation_failed:
            log.w("  Radiation 실패: %s : %s" % (name, message.splitlines()[0][:80]))
    for name, message in failures:
        log.w("  실패: %s : %s" % (name, message.splitlines()[0][:80]))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            lw = NXOpen.Session.GetSession().ListingWindow
            lw.Open()
            lw.WriteLine("[ERROR]")
            lw.WriteLine(traceback.format_exc())
        except Exception:
            pass
        raise
