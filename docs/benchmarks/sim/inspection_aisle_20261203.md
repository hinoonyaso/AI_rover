# 안전통로 판정 합성 평가 (2026-12-03, I4)

PRD `prd/equipment-inspection.md`, 시험 계획 I4. 판정기 `src/jetrover_perception/scripts/aisle_check.py`(바닥 평면 `floor_plane.py` 공용),
합성 `inspection_synthetic.aisle_depth`, 평가 `python3 tools/mission/evaluate_inspection_synthetic.py aisle --count 400 --seed 0`
(요약 `inspection_aisle_synthetic_20261203.json`). **합성 깊이 결과이며 실기 성능이 아니다.**

조건: 점검 자세 (1.0, 1.45, 90°), 카메라 높이 0.348 m·아래 45°(합성), 통로 0.30×0.35 m(y 1.80~2.15), 빈 통로 40 %·5 cm 상자 30 %·10 cm 상자 30 %(한 변 6~12 cm, 통로 안 무작위),
판정기가 모르는 카메라 기울기 오차 ±3°(앞뒤·좌우), 깊이 잡음 σ 4 mm, 결측 2 %.

| 항목 | 결과 | 기준 |
|---|---|---|
| 5 cm 상자 검출 | **100 %** | ≥ 95 % |
| 10 cm 상자 검출 | **100 %** | ≥ 95 % |
| 빈 통로 오검출(BLOCKED) | **0 %** | ≤ 2 % |
| 물체가 있는데 CLEAR 보고 | **0** | 0 |
| 위치 오차(물체 바닥면까지) | 최대 **0.1 cm** | ≤ 5 cm |

## 개발 중 확인한 것
- 바닥 후보 높이 범위(±8 cm)로 그냥 맞추면 가까운 5 cm 상자 점이 많아 평면 맞추기가 실패(`floor_not_visible`) → **가장 낮은 40 % 점으로 씨앗 평면, 1.5 cm 안 점으로 다시 맞춤**(`robust_floor`).
- 처음 통로 다각형(y 1.65~)은 앞 12 cm가 카메라에 안 보여 관측 비율 0.71, 그 띠에 놓인 상자 4개를 **CLEAR로 보고**(안전 문제) → 다각형을 보이는 바닥 안으로(I5에서 Gazebo로 확정), 관측 비율 기준 0.6 → **0.9**.
- 10 cm 상자는 그림자가 통로의 10 % 넘게 가려 unknown이 됐다 → **관측 비율은 CLEAR 주장에만 적용**(물체를 찾았으면 BLOCKED).
- 2 cm보다 납작한 이물질(볼트 등)은 깊이로 못 본다 — RGB 검출은 비범위.
