#!/usr/bin/env python3
# 한글: 카메라로 찾은 큐브를 집는다(2단계: 보고 집기). 관찰 자세(look_floor) → cubes/<색> 중앙값 → URDF IK(arm_ik.py)로
#       큐브 위 15 cm·큐브 높이 관절 목표 → MoveIt으로 이동(충돌 검사) → 닫기 → 들기. 큐브 위치를 미리 알 필요가 없다.
#       닫기: --gripper sim이면 MoveIt gripper 그룹(r_joint 0.3), real이면 접촉 파지 Action arm/grasp(실기 T6).
#       팔이 움직인다. cube_detector.py와 move_group(mode:=real)이 떠 있어야 한다.
"""Pick a cube found by the camera (no known position). THE ARM MOVES.

Needs move_group (mode:=real) and jetrover_perception cube_detector.py running.
Usage: python3 tools/manipulation/pick_detected.py red|green|blue [--gripper sim|real] [--place]
Steps: look_floor -> median of cubes/<colour> (base_footprint) -> IK (tools/sim/arm_ik.py, gripper
down) the fingertips 0.12 m above the floor, then at --tip-z -> MoveIt moves -> close -> lift -> look_floor again:
still seen on the floor = FAIL. --place puts it back down and opens. Exit 1 on a failure.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import types

import numpy as np
from geometry_msgs.msg import PointStamped
from std_msgs.msg import Float64

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'sim'))
import moveit_t7 as T  # noqa: E402
from arm_ik import grip_axis_for_cube, grip_axis_yaw, load_chain, solve  # noqa: E402


TOOL_M = 0.036      # fingertip beyond end_effector_link along the tool axis (finger mesh FK, 2026-10-17)


def urdf_path():
    """Real-robot URDF (same arm kinematics as the simulation URDF)."""
    from ament_index_python.packages import get_package_share_directory
    xacro = os.path.join(get_package_share_directory('jetrover_description'), 'urdf', 'jetrover.xacro')
    out = tempfile.NamedTemporaryFile(suffix='.urdf', delete=False).name
    with open(out, 'w') as f:
        f.write(subprocess.run(['xacro', xacro], capture_output=True, text=True, check=True).stdout)
    return out


def add_floor(rig, floor_z, timeout=10.0):
    """Add a 2 x 2 m floor slab (top 5 mm under floor_z, base_footprint) to MoveIt's scene. / 바닥 판."""
    from geometry_msgs.msg import Pose
    from moveit_msgs.msg import CollisionObject, PlanningScene
    from moveit_msgs.srv import ApplyPlanningScene
    from shape_msgs.msg import SolidPrimitive
    cli = rig.n.create_client(ApplyPlanningScene, 'apply_planning_scene')
    if not cli.wait_for_service(timeout_sec=timeout):
        return False
    obj = CollisionObject(id='floor', operation=CollisionObject.ADD)
    obj.header.frame_id = 'base_footprint'
    obj.primitives = [SolidPrimitive(type=SolidPrimitive.BOX, dimensions=[2.0, 2.0, 0.02])]
    pose = Pose()
    # Top 5 mm below the floor: the wheel collision cylinders touch z = floor and every state would collide.
    # 한글: 윗면을 바닥보다 5 mm 아래로 — 바퀴 충돌 원통이 바닥에 닿아 있어 모든 자세가 충돌로 판정된다.
    pose.position.z = floor_z - 0.005 - 0.01
    pose.orientation.w = 1.0
    obj.primitive_poses = [pose]
    scene = PlanningScene(is_diff=True)
    scene.world.collision_objects = [obj]
    fut = cli.call_async(ApplyPlanningScene.Request(scene=scene))
    return rig.wait(fut, timeout) and fut.result() is not None and fut.result().success


GZ_CUBE = {'red': 'object_1', 'green': 'object_2', 'blue': 'object_3'}


def gz_pose(*args, tries=4):
    """Last 'Pose' block of `gz model <args>` as (xyz, 3x3 R) or None. / gz CLI 자세 읽기.

    The gz CLI sometimes prints no pose (F5d 2026-12-21; W1 2026-12-22 the carry check then reported a held cube as
    "not in the gripper"), so an empty answer is retried. 한글: gz CLI가 가끔 자세를 안 내놓아(손에 든 큐브를
    "없음"으로 판정, W1) 빈 응답은 다시 읽는다.
    """
    for attempt in range(tries):
        pose = _gz_pose_once(args)
        if pose is not None:
            return pose
        if attempt + 1 < tries:
            time.sleep(1.0)
    return None


def _gz_pose_once(args):
    try:
        out = subprocess.run(['gz', 'model', *args], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = out.splitlines()
    idx = [i for i, ln in enumerate(lines) if ln.strip().startswith('- Pose ')]
    if not idx or idx[-1] + 2 >= len(lines):
        return None
    try:
        xyz = np.array([float(v) for v in lines[idx[-1] + 1].strip(' []').split()])
        r, p, y = [float(v) for v in lines[idx[-1] + 2].strip(' []').split()]
    except ValueError:
        return None
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    rot = np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                    [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                    [-sp, cp * sr, cp * cr]])
    return xyz, rot


def cube_in_gripper(colour):
    """Cube centre in link5 (gz truth, sim only) or None. / gz 정답으로 큐브를 link5 좌표로."""
    model = gz_pose('-m', 'jetrover', '-p')
    link = gz_pose('-m', 'jetrover', '-l', 'link5')
    cube = gz_pose('-m', GZ_CUBE[colour], '-p')
    if not (model and link and cube):
        return None
    l_xyz = model[0] + model[1] @ link[0]
    l_rot = model[1] @ link[1]
    return l_rot.T @ (cube[0] - l_xyz)


def sim_attach_ok(c):
    """Cube between the fingers: on the link5 z axis within 2.5 cm, 6-14 cm out. / 손가락 사이인가."""
    return c is not None and float(np.hypot(c[0], c[1])) < 0.025 and 0.06 < float(c[2]) < 0.14


def gz_attach(colour, what):
    """Publish /grasp_attach/<model>/<attach|detach> (sim grasp_attach:=true). / 부착·해제 토픽."""
    subprocess.run(['gz', 'topic', '-t', f'/grasp_attach/{GZ_CUBE[colour]}/{what}', '-m', 'gz.msgs.Empty',
                    '-p', ' '], timeout=20, check=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('colour', choices=('red', 'green', 'blue'))
    ap.add_argument('--gripper', choices=('sim', 'real'), default='sim')
    ap.add_argument('--close', type=float, default=0.3, help='sim: r_joint close target')
    ap.add_argument('--samples', type=int, default=10)
    # end_effector_link는 손끝이 아니다: 손끝은 그보다 약 3.5 cm 아래(URDF 손가락 메쉬 FK, 2026-10-17).
    # 0.025로 두면 손끝이 바닥 1 cm 아래로 계획돼 Gazebo에서 바닥에 막혀 큐브를 놓쳤다 → 0.045(손끝 바닥 위 약 1 cm).
    # end_effector_link is ~3.5 cm above the fingertips; 0.025 planned the tips 1 cm into the floor.
    # 실기는 모델보다 팔·카메라가 약 3.4 cm 높다(바닥 평면 측정 + 손끝 줄자 측정 10~11 cm vs 모델 6.5 cm):
    # 모델에서 바닥은 z = -0.034. 모든 IK 높이에 더한다. 시뮬레이션은 0.
    # The real arm/camera sits ~3.4 cm higher than the model (floor-plane fit; tip measured 10-11 cm vs 6.5 cm
    # modelled): the floor is at model z = -0.034. Added to every IK height. 0 in simulation.
    ap.add_argument('--floor-z', type=float, default=None,
                    help='model z of the floor (m); default 0 for --gripper sim, -0.034 for real')
    ap.add_argument('--max-tilt', type=float, default=15.0, help='max gripper tilt from vertical (deg)')
    ap.add_argument('--max-ik-err-mm', type=float, default=5.0)
    # IK 목표는 손끝이다(end_effector_link보다 TOOL_M 앞). 링크 점을 목표로 하면 그리퍼가 기울 때 손끝이
    # tool*sin(기울기)만큼 앞으로 밀려 허공을 집는다(실기 38°에서 2.2 cm, 2026-10-18).
    # The IK target is the fingertip (TOOL_M past end_effector_link): targeting the link point puts a tilted
    # gripper's tip tool*sin(tilt) too far ahead (2.2 cm at 38 deg on the real robot).
    ap.add_argument('--tip-z', type=float, default=None,
                    help='fingertip height above --floor-z at the grasp (m); default 0.010 sim, 0.034 real')
    # 실기 교시 보정(게임패드 조그, 2026-10-18, 4자리): 잘 잡힌 손끝 높이는 모델 z 0.000±0.003
    # (→ tip-z 0.034), 카메라 검출은 실제 잡히는 그리퍼 중심보다 앞 1.8 cm·오른쪽 2.6 cm에 있다고 본다
    # (이동 보정만 써서 rms 3.7 → 1.9 cm; 회전·비율은 4점으로 과적합). docs/benchmarks/arm_teach_20261018.md
    # Real-robot teaching (gamepad jog, 4 spots): good grasps had the tip at model z 0.000 +- 0.003 and the
    # camera put the cube 1.8 cm ahead / 2.6 cm right of the gripper centre that grasped it (translation only).
    ap.add_argument('--offset', type=float, nargs=2, default=None, metavar=('DX', 'DY'),
                    help='added to the detected cube xy (m); default 0 0 sim, -0.035 +0.026 real')
    ap.add_argument('--min-x', type=float, default=None,
                    help='refuse grasp targets closer than this to the body front (m); default 0 sim, 0.21 real')
    ap.add_argument('--max-wrist', type=float, default=0.45,
                    help='max |joint5| (rad): beyond ~0.5 the finger hits the camera mount (MoveIt collision)')
    ap.add_argument('--no-yaw', action='store_true',
                    help='ignore the cube yaw (wrist stays perpendicular to the bearing, the old behaviour)')
    ap.add_argument('--place', action='store_true')
    # S6 (checklist 16): start where cube_servo.py stopped (fingertip 0.16 m above the cube) and measure the cube
    # from there instead of going to look_floor first. 한글: 시각 서보가 멈춘 자세에서 바로 재고 집기(S6).
    # Checklist 15 collision check: MoveIt's scene had no floor, so a plan through the floor was not caught.
    # 한글: MoveIt 장면에 바닥이 없어 바닥을 뚫는 계획을 못 걸렀다 → 바닥 판을 넣는다(체크리스트 15).
    ap.add_argument('--no-scene', action='store_true', help='do not add the floor to the MoveIt planning scene')
    # sim 전용: 닫은 뒤 큐브가 손가락 사이(gz 정답)면 DetachableJoint로 붙인다(troubleshooting/071, sim.launch.py
    # grasp_attach:=true 필요). 손가락이 큐브에 파고들어 옮기는 중 떨어지던 문제의 우회 — 쥐는 힘은 시험하지 않는다.
    # Sim only: after closing, attach the cube (DetachableJoint) if gz truth puts it between the fingers.
    ap.add_argument('--attach', action='store_true',
                    help='sim: attach the cube to link5 after closing when it is between the fingers '
                         '(needs sim.launch.py grasp_attach:=true)')
    ap.add_argument('--from-here', action='store_true',
                    help='skip look_floor before detecting (after cube_servo.py arrived above the cube)')
    ap.add_argument('--scale', type=float, default=0.3)
    # FetchObject steps (prd/fetch-object.md F2): the skill server runs one step per process. Without these
    # flags the script does the whole pick as before. 한글: FetchObject 단계별 실행용(없으면 기존 동작 그대로).
    ap.add_argument('--detect-only', action='store_true',
                    help='look and print DETECTED {json} (base_footprint), no arm motion after look_floor')
    ap.add_argument('--target', type=float, nargs=3, default=None, metavar=('X', 'Y', 'Z'),
                    help='use this cube position (base_footprint) instead of detecting')
    ap.add_argument('--target-yaw', type=float, default=None, help='cube yaw (rad) for --target')
    ap.add_argument('--no-check', action='store_true', help='skip the look-again lift check (FetchObject verify step)')
    ap.add_argument('--verify-only', action='store_true',
                    help='only the lift check: look_floor, cube still on the floor = FAIL, else VERIFIED')
    ap.add_argument('--place-at', type=float, nargs=2, default=None, metavar=('X', 'Y'),
                    help='put the held cube down at (X, Y) base_footprint, open, retreat, look_floor')
    # FetchObject carry (F5 2026-12-20): sparse_point_cloud withholds the depth cloud while the arm is off its home
    # pose (troubleshooting/031), and collision_monitor then stops the base. So the arm goes home before driving.
    # 한글: 팔이 홈 자세가 아니면 depth 장애물이 끊겨 충돌 감시기가 로봇을 세운다 → 주행 전 팔을 홈으로(F5).
    ap.add_argument('--stow', action='store_true',
                    help='after --verify-only / --place-at: move the arm to the home pose (gripper unchanged)')
    args = ap.parse_args()
    sim = args.gripper == 'sim'
    if args.floor_z is None:
        args.floor_z = 0.0 if sim else -0.034
    if args.tip_z is None:
        args.tip_z = 0.010 if sim else 0.034
    if args.min_x is None:
        # 몸체 앞끝(0.15 m)에서 손가락이 몸체와 부딪히지 않는 최소 거리. 교시한 실기 자리는 모두 0.23 m 이상
        # (Gazebo 0.18 m에서 손목을 42° 돌리자 MoveIt이 거부). Fingers hit the body closer than this.
        args.min_x = 0.0 if sim else 0.21
    if args.offset is None:
        # 앞뒤 −1.8 cm(교시 평균)로는 자동 집기에서 손가락이 큐브보다 1~2.5 cm 앞으로 나갔다(사용자 관찰
        # 2회, 2026-10-18) → −3.5 cm. 교시 x는 패드 폭 때문에 흩어져(0~4 cm) 평균이 덜 잡혔다.
        # -1.8 cm (taught mean) left the fingers 1-2.5 cm past the cube in two automatic picks -> -3.5 cm.
        args.offset = [0.0, 0.0] if sim else [-0.035, 0.026]

    rig = T.Rig(types.SimpleNamespace(scale=args.scale, tol=0.05, settle=1.5, temp_stop=None))
    ns = T.named_states()
    if not rig.move.wait_for_server(timeout_sec=15):
        sys.exit('move_action not available')
    if not args.no_scene:
        ok = add_floor(rig, args.floor_z)
        print(f'  planning scene: floor at z {args.floor_z:+.3f} {"added" if ok else "NOT added"}', flush=True)
        if not ok:
            sys.exit('apply_planning_scene failed (use --no-scene to skip)')
    pts, yaws = [], []
    rig.n.create_subscription(PointStamped, f'cubes/{args.colour}',
                              lambda m: pts.append((m.point.x, m.point.y, m.point.z)), 10)
    rig.n.create_subscription(Float64, f'cubes/{args.colour}_yaw', lambda m: yaws.append(m.data), 10)
    rig.spin(2.0)

    def step(ok, what):
        if not ok:
            last = rig.rows[-1] if rig.rows else {}
            print(f'FAIL at: {what}; last move errors {last.get("err")}', flush=True)
            now = {j: round(rig.js.get(j, float('nan')), 3) for j in T.ARM + ['r_joint']}
            print(f'  joints now {now}', flush=True)
            sys.exit(1)

    chain = load_chain(urdf_path())

    def grasp_poses(x, y, cube_yaw):
        """IK above + at the grasp for the fingertip at (x, y); exits on failure. / 위·집기 IK(실패 시 종료)."""
        poses = {}
        # 손목을 돌릴수록 손가락이 카메라 장착부에 닿는다(Gazebo MoveIt: |joint5| 0.55 이상에서 거부, 2026-10-18).
        # 큐브 면에 완전히 맞춘 방향에서 시작해 |joint5| <= --max-wrist가 될 때까지 기본 방향 쪽으로 줄인다.
        # 남는 어긋남이 있어도 3 cm 큐브는 손가락 간격 안에 들어가고 닫히면서 면에 맞춰진다(19°에서 폭 3.8 cm < 5 cm).
        # Turning the wrist further makes a finger hit the camera mount (MoveIt rejects beyond |j5| ~0.55): start from
        # the full alignment and shrink the turn towards the default axis until |joint5| <= --max-wrist. The leftover
        # misalignment is fine for a 3 cm cube (3.8 cm wide at 19 deg < 5 cm opening) and the pads square it up.
        default_axis = float(np.arctan2(y, x) + np.pi / 2)
        desired = None if cube_yaw is None else grip_axis_for_cube(np.array([x, y]), cube_yaw)
        delta = 0.0 if desired is None else float((desired - default_axis + np.pi / 2) % np.pi - np.pi / 2)
        fractions = (1.0, 0.75, 0.5, 0.25, 0.0) if desired is not None else (None,)
        for frac in fractions:
            axis = None if frac is None else default_axis + frac * delta
            q = np.array([ns['home'][j] for j in T.ARM])     # IK 시작값 = 홈 자세 / IK seed: the home pose
            trial, ok = {}, True
            for key, zz in (('above', 0.12), ('grasp', args.tip_z)):
                q, err, tilt = solve(chain, np.array([x, y, args.floor_z + zz]), q, tool=TOOL_M, grip_axis=axis)
                # 위에서 잡으려면 그리퍼가 거의 아래를 봐야 한다 — 기본 15° 넘게 기울면 닿지 않는 자리로 본다(약 0.28 m 너머).
                # From above the gripper must point nearly down: > 15 deg tilt = out of reach (beyond ~0.30 m).
                if not (err < args.max_ik_err_mm / 1000 and tilt < args.max_tilt):
                    step(frac == fractions[-1], f'IK {key} (err {err * 1000:.1f} mm, tilt {tilt:.1f} deg)')
                    ok = False
                    break
                if axis is not None:
                    axis_err = (np.degrees(grip_axis_yaw(chain, q) - axis) + 90) % 180 - 90
                    if abs(axis_err) >= 10.0:
                        step(frac == fractions[-1], f'IK {key} wrist alignment error {axis_err:.1f} deg')
                        ok = False
                        break
                if abs(q[4]) > args.max_wrist and frac != fractions[-1]:
                    ok = False
                    break
                trial[key] = dict(zip(T.ARM, q.tolist()))
            if ok:
                poses = trial
                if desired is not None:
                    print(f'  wrist: {frac:.0%} of the turn to the cube faces '
                          f'(left over {abs(np.degrees((1 - frac) * delta)):.0f} deg), joint5 {q[4]:+.2f}', flush=True)
                for key in ('above', 'grasp'):
                    print(f'  IK {key}: {np.round([poses[key][j] for j in T.ARM], 3).tolist()}', flush=True)
                break
        step(bool(poses), 'IK: no wrist angle within --max-wrist reaches the cube')
        return poses

    def floor_check():
        """Look again: the cube seen at floor height = FAIL. / 다시 보기: 바닥에 있으면 실패."""
        step(rig.go('look again', 'arm', ns['look_floor']), 'look again')
        # 5 s 동안 본다: 시뮬레이션이 느리면 2 s에 2건만 와서 기준(3건)을 못 넘고 거짓 성공이 났다(2026-10-18).
        # Watch for 5 s: a slow simulation gave only 2 detections in 2 s and a false PICKED.
        pts.clear()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 5.0:
            rig.spin(0.1)
        # 몸체 앞끝(0.15 m) 근처 검출은 그리퍼에 든 큐브다: 실기 look_floor에서 든 큐브가 (0.137, −0.058)
        # 바닥 높이로 잡혀 성공을 실패로 판정했다(2026-10-18, 너무 가까워 깊이가 바닥 쪽으로 섞임 추정).
        # Detections near the body front are the cube in the gripper (seen at (0.137, -0.058) at floor
        # height on the robot: too close for depth, presumably mixed with the floor behind it).
        # 0.18 -> 0.16 (2026-12-14): a cube pushed back to x 0.177 m by the fingers was dropped by 0.18 and gave a false
        # PICKED (Gazebo b_noscene). The held cube on the robot was at 0.137, still excluded.
        # 한글: 손가락에 밀려 x 0.177 m에 놓인 큐브를 0.18 기준이 빼서 거짓 PICKED(Gazebo). 실기 든 큐브 0.137은 계속 제외.
        left = [p for p in pts if p[2] < 0.06 and p[0] > 0.16]
        where = np.round(np.median(np.array(left), axis=0)[:2], 3).tolist() if left else None
        step(len(left) < 2, f'lift check: cube still on the floor at {where} ({len(left)}/{len(pts)})')
        return len(pts)

    if args.verify_only:
        n_seen = floor_check()
        if args.stow:
            step(rig.go('stow (home)', 'arm', ns['home']), 'stow')
        print(f'VERIFIED {args.colour} (not on the floor in 5 s; {n_seen} detections in total)', flush=True)
        return
    if args.place_at is not None:
        px, py = args.place_at
        step(px >= args.min_x, f'place target too close to the body: x {px:.3f} m < {args.min_x} m')
        poses = grasp_poses(px, py, None)
        if args.attach:
            # Sim: the cube fell off during the carry in F5 trial 5 (2026-12-20); do not "place" an empty gripper.
            # 한글: 운반 중 큐브가 떨어진 일이 있어(F5 5회), 빈 그리퍼로 놓기를 하지 않는다.
            held = cube_in_gripper(args.colour)
            # An unreadable pose is its own failure, not a drop (W1 2026-12-22). / 자세를 못 읽음은 떨어뜨림과 구분
            step(held is not None, 'carry check: gz pose unavailable')
            step(float(np.linalg.norm(held)) < 0.16,
                 f'carry check: cube not in the gripper ({np.linalg.norm(held):.2f} m from link5)')
        step(rig.go('above place', 'arm', poses['above']), 'above place')
        step(rig.go('place', 'arm', poses['grasp']), 'place')
        if args.gripper == 'real':
            from jetrover_interfaces.srv import Release
            rr = rig.release.call_async(Release.Request())
            rig.wait(rr, 5)
            rig.spin(2.5)
        elif args.attach:
            # Sent three times: one detach was lost in F5 trial 2 (2026-12-20) and the cube went back up with the
            # arm. Detaching twice is harmless. / 떼기 한 번이 유실돼 큐브가 다시 딸려 올라갔다 → 세 번 보낸다.
            for _ in range(3):
                gz_attach(args.colour, 'detach')
                time.sleep(0.5)
        step(rig.go('open gripper', 'gripper', ns['gripper_open']), 'open')
        step(rig.go('retreat', 'arm', poses['above']), 'retreat')
        if args.attach:
            # Sim truth check: the cube must stay on the floor after the retreat. / 물러난 뒤 큐브가 바닥에 있어야 한다
            # Sim truth: on the floor AND within 10 cm (test plan F5) of the intended spot (a cube dropped earlier is on the floor too).
            # 한글: 바닥에 있고 놓으려던 지점 10 cm(시험 계획 F5) 안이어야 한다(먼저 떨어진 큐브도 바닥에 있다).
            cube = gz_pose('-m', GZ_CUBE[args.colour], '-p')
            robot = gz_pose('-m', 'jetrover', '-p')
            step(cube is not None and robot is not None, 'place check: no Gazebo pose')
            want = robot[0] + robot[1] @ np.array([px, py, 0.0])
            off = float(np.hypot(*(cube[0][:2] - want[:2])))
            step(cube[0][2] < 0.05, f'place check: cube still in the gripper (z {cube[0][2]:.3f} m)')
            step(off < 0.10, f'place check: cube {off:.3f} m from the place spot')
        step(rig.go('look_floor', 'arm', ns['look_floor']), 'look_floor')
        if args.stow:
            step(rig.go('stow (home)', 'arm', ns['home']), 'stow')
        print(f'PLACED {args.colour} at ({px:.3f}, {py:.3f})', flush=True)
        return
    if not args.from_here and args.target is None:
        step(rig.go('look_floor', 'arm', ns['look_floor']), 'look_floor')
    pts.clear()
    yaws.clear()
    if args.target is not None:
        x, y, z = args.target
        pts.extend([tuple(args.target)] * 3)
        if args.target_yaw is not None:
            yaws.extend([args.target_yaw] * 3)
    t0 = time.monotonic()
    while len(pts) < args.samples and time.monotonic() - t0 < 10.0 and args.target is None:
        rig.spin(0.1)
    step(len(pts) >= 3, f'detect {args.colour} ({len(pts)} detections)')
    x, y, z = np.median(np.array(pts), axis=0)
    print(f'  {args.colour} cube at ({x:.3f}, {y:.3f}) m in base_footprint, top z {z:.3f} '
          f'({len(pts)} detections)', flush=True)
    # 큐브 방향: 90°마다 같은 모양이라 4배각의 원형 평균을 쓴다(−44°와 +44°는 가까운 값) / circular mean of 4*yaw
    cube_yaw = None
    if not args.no_yaw and len(yaws) >= 3:
        cube_yaw = float(np.angle(np.mean(np.exp(4j * np.array(yaws)))) / 4)
        print(f'  cube yaw {np.degrees(cube_yaw):+.1f} deg from {len(yaws)} samples '
              f'(spread {np.degrees(np.std(yaws)):.1f} deg)', flush=True)
    elif not args.no_yaw:
        print(f'  cube yaw not available ({len(yaws)} samples): wrist stays perpendicular to the bearing',
              flush=True)
    if args.detect_only:
        print('DETECTED ' + json.dumps({'frame': 'base_footprint', 'x': round(float(x), 4), 'y': round(float(y), 4),
                                         'z': round(float(z), 4), 'n': len(pts),
                                         'yaw': None if cube_yaw is None else round(cube_yaw, 4)}), flush=True)
        return
    if any(args.offset):
        extra_dx = 0.0
        if not sim:
            # 임시(관찰 1회): 왼쪽 먼 자리(검출 y > 0.07)에서 −3.5 cm 보정으로 손가락이 약 1 cm 앞을 잡았다
            # (사용자, 2026-10-18, 큐브 −26.5°, 검출 (0.265, +0.096)). y 0.07→0.09에서 0 → −1 cm로 올린다.
            # TEMPORARY (one observation): at the far-left spot the -3.5 cm offset grasped ~1 cm too far forward.
            extra_dx = -0.010 * float(np.clip((y - 0.07) / 0.02, 0.0, 1.0))
        x, y = x + args.offset[0] + extra_dx, y + args.offset[1]
        print(f'  grasp target after offset {args.offset} (+ left-side dx {extra_dx * 100:+.1f} cm): '
              f'({x:.3f}, {y:.3f})', flush=True)

    step(x >= args.min_x, f'cube too close to the body: grasp target x {x:.3f} m < {args.min_x} m (move it back)')
    poses = grasp_poses(x, y, cube_yaw)

    step(rig.go('open gripper', 'gripper', ns['gripper_open']), 'open')
    step(rig.go('above cube', 'arm', poses['above']), 'above')
    step(rig.go('down to cube', 'arm', poses['grasp']), 'down')
    if args.gripper == 'sim':
        rig.go('close gripper', 'gripper', {'r_joint': args.close})
        rig.spin(1.0)
        # 참고용 값일 뿐: 큐브를 쥐어도(0.303) 빈손이어도(0.309) 명령 근처까지 간다(2026-10-18) —
        # 성공 여부는 아래 '다시 보기' 확인으로 판단한다.
        # Informative only: ~0.30 with the cube held (0.303) and with nothing (0.309); the pick is
        # judged by looking at the floor again below.
        print(f'  gripper r_joint {rig.js.get("r_joint", float("nan")):.3f} (cmd {args.close})', flush=True)
        if args.attach:
            c = cube_in_gripper(args.colour)
            where = 'unknown' if c is None else np.round(c, 3).tolist()
            ok = sim_attach_ok(c)
            print(f'  cube in link5 {where}: {"attach" if ok else "not between the fingers, no attach"}', flush=True)
            if ok:
                gz_attach(args.colour, 'attach')
                rig.spin(0.5)
    else:
        from jetrover_interfaces.action import Grasp
        g = Grasp.Goal()
        g.profile = 'cube3cm'
        fut = rig.grasp.send_goal_async(g)
        rig.wait(fut, 5)
        gh = fut.result()
        step(gh is not None and gh.accepted, 'grasp accepted')
        rf = gh.get_result_async()
        rig.wait(rf, 40)
        res = rf.result().result if rf.done() else None
        step(res is not None and res.success, f'grasp ({res.reason if res else None})')
    step(rig.go('lift', 'arm', poses['above']), 'lift')
    # 들었는지 확인: 다시 바닥을 보고 바닥 높이(z < 0.06)에 큐브가 보이면 실패 — 자리와 무관하게(밀려나
    # 6 cm 옆에 떨어진 경우를 놓쳤다). 닫힘 각도로는 판단이 안 된다(빈손도 0.309, 2026-10-17).
    # 그리퍼에 든 큐브는 높이가 높아 걸리지 않는다.
    # Check the pick by looking again: the cube seen at floor height anywhere = FAIL (a pushed-away
    # cube 6 cm off was missed by a 3 cm radius); the gripper angle cannot tell (0.309 when empty).
    if args.no_check:
        print(f'PICKED {args.colour} (unchecked: --no-check)', flush=True)
    else:
        n_seen = floor_check()
        print(f'PICKED {args.colour} (not on the floor in 5 s; {n_seen} detections in total)', flush=True)
    if args.place:
        step(rig.go('place', 'arm', poses['grasp']), 'place')
        if args.gripper == 'real':
            from jetrover_interfaces.srv import Release
            rr = rig.release.call_async(Release.Request())
            rig.wait(rr, 5)
            rig.spin(2.5)
        elif args.attach:
            gz_attach(args.colour, 'detach')
        rig.go('open gripper', 'gripper', ns['gripper_open'])
        rig.go('retreat', 'arm', poses['above'])
        print(f'PLACED {args.colour}', flush=True)


if __name__ == '__main__':
    main()
