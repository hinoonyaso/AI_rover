# 한글: MoveIt Servo 노드(Cartesian 속도 → 팔 궤적). 지금은 Gazebo(arm_mode:=moveit) 전용 — prd/moveit-servo.md.
# MoveIt Servo node (Cartesian velocity -> arm trajectory). Gazebo only for now (prd/moveit-servo.md):
#   ros2 launch jetrover_gazebo sim.launch.py world:=room_lap2_objects.sdf arm_mode:=moveit x:=0.45 y:=0.75 yaw:=1.5708
#   ros2 launch jetrover_manipulation servo.launch.py
# Servo starts in joint-jog mode; clients switch it with ~/switch_command_type (1 = twist).
# 한글: Servo는 관절 조그 모드로 시작하므로 클라이언트가 ~/switch_command_type(1 = twist)로 바꾼다.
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

    return [Node(
        package='moveit_servo', executable='servo_node', name='servo_node', output='screen',
        parameters=[servo, robot_description, robot_description_semantic, kinematics, joint_limits,
                    {'update_period': 0.02, 'planning_group_name': 'arm', 'use_sim_time': sim_time}],
    )]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='true',
                              description='true with Gazebo (default; the real arm is not supported yet)'),
        OpaqueFunction(function=_setup),
    ])
