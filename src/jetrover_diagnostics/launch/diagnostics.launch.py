# Read-only /diagnostics publisher (prd/diagnostics.md). 한글: 읽기 전용 진단 노드 실행.
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    cfg = os.path.join(get_package_share_directory('jetrover_diagnostics'), 'config', 'diagnostics.yaml')
    return LaunchDescription([
        Node(package='jetrover_diagnostics', executable='system_diagnostics.py', name='system_diagnostics',
             output='screen', parameters=[cfg]),
    ])
