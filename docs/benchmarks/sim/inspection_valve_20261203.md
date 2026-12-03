# 밸브 상태 합성 평가 (2026-12-03, I3)

PRD `prd/equipment-inspection.md`, 시험 계획 I3. 판정기 `src/jetrover_perception/scripts/valve_state.py`, 합성 `inspection_synthetic.valve_image`,
평가 `python3 tools/mission/evaluate_inspection_synthetic.py valve --count 400 --seed 0`(요약 `inspection_valve_synthetic_20261203.json`).
**합성 영상 결과이며 실제 밸브 성능이 아니다.**

조건: 수평 배관 + 빨간 레버, OPEN 0±10°·CLOSED 90±10°(각 40 %), 부분 열림 30~60°(20 %), 조명 0.5~1.5배, 흐림, 잡음, 원근 0~20°, 카메라 기울기 ±3°, 위치 ±15 px, 배경에 무작위 색 상자(빨간 것 포함).

| 항목 | 결과 | 기준 |
|---|---|---|
| 판정한 장의 정확도 | **100.0 %** (0 오판 / 313) | ≥ 98 % |
| 부분 열림을 OPEN/CLOSED로 판정 | **0** | 0 |
| OPEN·CLOSED 장의 unknown | **2.2 %** | ≤ 10 % |

unknown 사유: partially_open 79, ambiguous_handle 5, handle_not_elongated 3(부분 열림 80장은 정답대로 unknown).

## 개발 중 확인한 것
- 처음(가장 큰 빨간 덩어리 = 손잡이)에는 300장 중 5장 오판: 옆의 빨간 상자를 손잡이로 잡아 정확히 0° 또는 90°로 읽었다.
- 손잡이 색 덩어리 중 **레버처럼 길쭉한 것(장축/단축 ≥ 2.5)만 후보**, 비슷한 크기(≥ 50 %) 후보가 둘이면 추측하지 않고 `ambiguous_handle` → 오판 0, unknown 약 4 % → 2.2 %.
- 실제 점검 지점에서는 등록 영역을 손잡이 주변으로 좁혀 같은 색 물체를 빼는 것이 좋다.

## 재평가 (같은 날, 등록 영역 [225, 105, 190, 150]으로 바꾼 뒤)
판정 310장 중 오판 1(정확도 99.7 %), 부분 열림 판정 0, OPEN·CLOSED unknown 3.1 %.
