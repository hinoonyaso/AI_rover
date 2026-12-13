#!/usr/bin/env python3
# 한글: 옆에서 집기(그리퍼 수평, 손끝이 물체 옆면 중심) 가능 범위 계산. 체크리스트 15 "side grasp"의 근거
#       (2026-12-14 사용자 결정: 바닥 큐브에는 해당 없음). 시뮬레이션 URDF 기하만 — 충돌·실기 오차 미반영.
"""Side-grasp reach of the 5-axis arm: fingertip at a point with the tool axis horizontal (radially outward).

Usage:
  xacro src/jetrover_gazebo/urdf/jetrover_sim.urdf.xacro sim_mode:=true controllers_file:=x > /tmp/sim.urdf
  python3 tools/sim/side_grasp_reach.py /tmp/sim.urdf
Prints, per target (x ahead, z height in base_footprint), the best fingertip error and the tool tilt from
horizontal over 20 starts inside the joint limits (+-1.65). A grasp needs error <= ~5 mm and tilt <= ~10 deg.
"""
import sys

import numpy as np
from scipy.optimize import minimize

from arm_ik import fk, load_chain

TOOL_M = 0.036          # end_effector_link -> fingertip / 손끝까지
LIM = 1.65


def side_solve(chain, target):
    """Best joints for the tip at target with the tool axis level and pointing away from the base."""
    bearing = np.array([target[0], target[1], 0.0])
    bearing /= np.linalg.norm(bearing)

    def cost(q):
        t = fk(chain, q)
        tip = t[:3, 3] + TOOL_M * t[:3, 2]
        return 100 * np.sum((tip - target) ** 2) + 0.5 * np.sum((t[:3, 2] - bearing) ** 2)
    best = None
    for k in range(20):
        start = np.zeros(5) if k == 0 else np.random.default_rng(k).uniform(-1.5, 1.5, 5)
        r = minimize(cost, start, method='L-BFGS-B', bounds=[(-LIM, LIM)] * 5)
        if best is None or r.fun < best.fun:
            best = r
    t = fk(chain, best.x)
    err = np.linalg.norm(t[:3, 3] + TOOL_M * t[:3, 2] - target)
    tilt = np.degrees(np.arcsin(np.clip(-t[2, 2], -1, 1)))      # + = pointing down / 아래로 숙임
    return best.x, err, tilt


def main():
    chain = load_chain(sys.argv[1])
    print('x (m)  z (m)  tip err (mm)  tilt below level (deg)  joints')
    for z in (0.015, 0.05, 0.10, 0.15, 0.20, 0.25):
        for x in (0.20, 0.26, 0.32, 0.38):
            q, err, tilt = side_solve(chain, np.array([x, 0.0, z]))
            ok = 'OK' if err <= 0.005 and abs(tilt) <= 10 else '--'
            print(f'{x:.2f}   {z:.3f}  {err * 1000:7.1f}       {tilt:6.1f}      {ok}  {np.round(q, 2).tolist()}')


if __name__ == '__main__':
    main()
