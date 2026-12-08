# 한글: MoveIt Servo 노드(Cartesian 속도 → 팔 궤적). 지금은 Gazebo(arm_mode:=moveit) 전용 — prd/moveit-servo.md.
# MoveIt Servo node (Cartesian velocity -> arm trajectory). Gazebo only for now (prd/moveit-servo.md):
#   ros2 launch jetrover_gazebo sim.launch.py world:=room_lap2_objects.sdf arm_mode:=moveit x:=0.45 y:=0.75 yaw:=1.5708
#   ros2 launch jetrover_manipulation servo.launch.py
# Tip commands go to /servo_cartesian_bridge/cmd (TwistStamped, base_link): the bridge converts x, y, z +
# tool pitch to joint jog, because Servo's own twist input cannot work on this 5-joint arm (troubleshooting/066).
# 한글: 손끝 명령은 /servo_cartesian_bridge/cmd로. Servo의 twist 입력은 5축 팔에서 안 되므로 변환 노드가 관절 조그로 바꾼다.
import os

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def _load_yaml(path):
    with open(path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def _setup(context, *args, **kwargs):
    sim_time = LaunchConfiguration('use_sim_time').perform(context) == 'true'
    share = get_package_share_directory('jetrover_manipulation')
    desc_share = get_package_share_directory('jetrover_description')
    cfg = os.path.join(share, 'config')

    import xacro
    robot_description = {'robot_description': xacro.process_file(
        os.path.join(desc_share, 'urdf', 'jetrover.xacro')).toxml()}
    with open(os.path.join(cfg, 'jetrover.srdf'), 'r', encoding='utf-8') as f:
        robot_description_semantic = {'robot_description_semantic': f.read()}
    kinematics = {'robot_description_kinematics': _load_yaml(os.path.join(cfg, 'kinematics.yaml'))}
    joint_limits = {'robot_description_planning': _load_yaml(os.path.join(cfg, 'joint_limits.yaml'))}
    servo = {'moveit_servo': _load_yaml(os.path.join(cfg, 'servo.yaml'))}
    # Optional override for A/B trials (empty = servo.yaml value). 한글: 시험용 덮어쓰기(비우면 servo.yaml 값).
    latency = LaunchConfiguration('max_expected_latency').perform(context)
    if latency:
        servo['moveit_servo']['max_expected_latency'] = float(latency)

    return [
        Node(package='moveit_servo', executable='servo_node', name='servo_node', output='screen',
             parameters=[servo, robot_description, robot_description_semantic, kinematics, joint_limits,
                         {'update_period': 0.02, 'planning_group_name': 'arm', 'use_sim_time': sim_time}]),
        Node(package='jetrover_manipulation', executable='servo_cartesian_bridge.py',
             name='servo_cartesian_bridge', output='screen', parameters=[{'use_sim_time': sim_time}]),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='true',
                              description='true with Gazebo (default; the real arm is not supported yet)'),
        DeclareLaunchArgument('max_expected_latency', default_value='',
                              description='override servo.yaml max_expected_latency (s) for trials; empty = keep'),
        OpaqueFunction(function=_setup),
    ])
