"""Check simulation DDS isolation. / 시뮬레이션 DDS 격리 조건을 검사한다."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from gazebo_nav_trial import require_simulation


class GazeboTransportTests(unittest.TestCase):
    def test_only_validated_profile_accepts_subnet_discovery(self):
        profile = str(Path(__file__).resolve().with_name('fastdds-loopback.xml'))
        base = {'ROS_DOMAIN_ID': '31', 'RMW_IMPLEMENTATION': 'rmw_fastrtps_cpp',
                'ROS_AUTOMATIC_DISCOVERY_RANGE': 'SUBNET', 'GZ_IP': '127.0.0.1',
                'FASTRTPS_DEFAULT_PROFILES_FILE': profile}
        with patch.dict(os.environ, base, clear=True):
            require_simulation()
            for key, value in (('FASTRTPS_DEFAULT_PROFILES_FILE', '/tmp/other.xml'),
                               ('GZ_IP', '0.0.0.0'), ('ROS_DOMAIN_ID', '98'),
                               ('ROS_STATIC_PEERS', '192.0.2.1'),
                               ('FASTDDS_DEFAULT_PROFILES_FILE', '/tmp/other.xml'),
                               ('FASTDDS_BUILTIN_TRANSPORTS', 'UDPv4')):
                with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                    with self.assertRaises(RuntimeError):
                        require_simulation()
            with patch.object(Path, 'read_bytes', return_value=b'altered profile'):
                with self.assertRaises(RuntimeError):
                    require_simulation()

    def test_legacy_localhost_without_profile(self):
        with patch.dict(os.environ, {'ROS_DOMAIN_ID': '31', 'RMW_IMPLEMENTATION': 'rmw_fastrtps_cpp',
                                     'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST'}, clear=True):
            require_simulation()

    def test_cyclone_only_with_localhost_discovery(self):
        base = {'ROS_DOMAIN_ID': '31', 'RMW_IMPLEMENTATION': 'rmw_cyclonedds_cpp',
                'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST', 'GZ_IP': '127.0.0.1'}
        with patch.dict(os.environ, base, clear=True):
            require_simulation()
            for key, value in (('ROS_AUTOMATIC_DISCOVERY_RANGE', 'SUBNET'), ('CYCLONEDDS_URI', 'file:///tmp/x.xml'),
                               ('FASTRTPS_DEFAULT_PROFILES_FILE', '/tmp/x.xml'), ('ROS_DOMAIN_ID', '0'),
                               ('RMW_IMPLEMENTATION', 'rmw_zenoh_cpp')):
                with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                    with self.assertRaises(RuntimeError):
                        require_simulation()


class CycloneParticipantUriTests(unittest.TestCase):
    """Only the participant-index setting of the fetch sessions passes (076, W4). / 참가자 번호 설정만 통과."""

    def test_participant_index_only(self):
        from gazebo_nav_trial import cyclone_participant_uri
        base = {'ROS_DOMAIN_ID': '31', 'RMW_IMPLEMENTATION': 'rmw_cyclonedds_cpp',
                'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST', 'GZ_IP': '127.0.0.1'}
        with patch.dict(os.environ, {**base, 'CYCLONEDDS_URI': cyclone_participant_uri(60)}, clear=True):
            require_simulation()
        for bad in (cyclone_participant_uri(60).replace('</Discovery>', '<Peers><Peer address="192.0.2.1"/></Peers>'
                                                                         '</Discovery>'),
                    cyclone_participant_uri(60) + ' ', 'file:///tmp/x.xml'):
            with self.subTest(bad=bad), patch.dict(os.environ, {**base, 'CYCLONEDDS_URI': bad}, clear=True):
                with self.assertRaises(RuntimeError):
                    require_simulation()
        fast = {**base, 'RMW_IMPLEMENTATION': 'rmw_fastrtps_cpp', 'CYCLONEDDS_URI': cyclone_participant_uri(60)}
        with patch.dict(os.environ, fast, clear=True), self.assertRaises(RuntimeError):
            require_simulation()   # never with Fast DDS / Fast DDS에서는 불허


if __name__ == '__main__':
    unittest.main()
