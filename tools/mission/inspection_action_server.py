#!/usr/bin/env python3
# 한글: 점검 액션 서버(prd/mission-bt.md B4). BT의 InspectStation 노드가 부르는 `inspect_station` 액션을
#       제공하고, 기존 판정기(station_observer.observe — 게이지·밸브·통로, stack_light_observer.observe — 경광등)를
#       그대로 호출한다. 판정 로직은 바꾸지 않는다. 판정 불가는 정상으로 보고하지 않고 unavailable로 끝낸다.
"""Inspection action server for the mission BT (prd/mission-bt.md B4).

Serves `inspect_station` (jetrover_interfaces/action/InspectStation) and calls the existing judges unchanged:
station_observer.observe for gauge / valve / aisle and stack_light_observer.observe for the stack light.

Result state:
  normal / abnormal   gauge, valve, aisle verdicts
  observed            stack light: per-colour on / off / blinking (no normal rule exists for it)
  unavailable         no verdict before the timeout (never reported as normal), reason inspection_unconfirmed
  canceled            goal canceled
  failed              unknown station id or a judge error

  python3 tools/mission/inspection_action_server.py [--ros-args -p use_sim_time:=true]
"""
import json
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / 'src/jetrover_perception/scripts'))

DEFAULT_TIMEOUT_S = {'stack_light': 20.0, 'gauge': 30.0, 'valve': 30.0, 'aisle': 30.0}


def load_registry():
    import inspection_stations
    return inspection_stations.load(ROOT / 'src/jetrover_perception/config/inspection_stations.yaml')


def to_result(kind, observation):
    """Observer output -> (state, reason, inspection_json). / 관측 결과 → 액션 결과."""
    status = observation.get('status')
    if status == 'canceled':
        return 'canceled', observation.get('reason', 'inspection_canceled'), ''
    if status != 'observed':
        payload = {'diagnostics': observation['diagnostics']} if observation.get('diagnostics') else {}
        return 'unavailable', observation.get('reason', 'inspection_unconfirmed'), json.dumps(payload) if payload else ''
    if kind == 'stack_light':
        return 'observed', '', json.dumps({'type': 'stack_light', 'colors': observation['colors']})
    inspection = observation['inspection']
    if inspection.get('state') not in ('normal', 'abnormal'):
        # The observers only return decided verdicts; anything else is treated as unconfirmed.
        # 한글: 관측기는 판정된 결과만 돌려주므로 그 밖의 값은 확인 불가로 처리.
        return 'unavailable', 'inspection_unconfirmed', json.dumps(inspection)
    return inspection['state'], '', json.dumps(inspection)


def run_observer(node, station, stop_requested, timeout):
    """Call the existing judge for this station type. / 지점 종류에 맞는 기존 판정기 호출."""
    if station['type'] == 'stack_light':
        import stack_light_observer
        return stack_light_observer.observe(node, stop_requested, timeout=timeout)
    import station_observer
    return station_observer.observe(node, station['type'], stop_requested, timeout=timeout, station=station)


class InspectionActionServer:
    """`inspect_station` action server; one goal at a time. / 한 번에 한 목표만 처리."""

    def __init__(self, node, registry=None, observer=run_observer, action_name='inspect_station'):
        from rclpy.action import ActionServer, CancelResponse, GoalResponse
        from rclpy.callback_groups import ReentrantCallbackGroup
        from jetrover_interfaces.action import InspectStation

        self.node = node
        self.registry = registry if registry is not None else load_registry()
        self.observer = observer
        self.busy = threading.Lock()
        self.count = 0
        self.Action = InspectStation
        self.server = ActionServer(
            node, InspectStation, action_name, self.execute,
            goal_callback=lambda _goal: GoalResponse.ACCEPT if not self.busy.locked() else GoalResponse.REJECT,
            cancel_callback=lambda _goal: CancelResponse.ACCEPT,
            callback_group=ReentrantCallbackGroup())

    def execute(self, goal_handle):
        import rclpy
        from rclpy.parameter import Parameter

        result = self.Action.Result()
        station = self.registry.get(goal_handle.request.station_id)
        if station is None:
            result.state, result.reason = 'failed', 'unknown_station'
            goal_handle.abort()
            return result
        with self.busy:
            kind = station['type']
            timeout = goal_handle.request.timeout_s or DEFAULT_TIMEOUT_S.get(kind, 30.0)
            feedback = self.Action.Feedback()
            feedback.stage = 'observing ' + station['id']
            goal_handle.publish_feedback(feedback)
            # The observers spin the node they get, so each goal uses its own node outside the executor
            # (same sim-time setting as the server).
            # 한글: 관측기는 받은 노드를 직접 spin하므로 목표마다 실행기 밖의 별도 노드를 쓴다(sim 시간 설정 동일).
            self.count += 1
            use_sim_time = self.node.get_parameter('use_sim_time').value
            observer_node = rclpy.create_node(
                f'inspection_observer_{self.count}',
                parameter_overrides=[Parameter('use_sim_time', Parameter.Type.BOOL, use_sim_time)])
            try:
                observation = self.observer(observer_node, station, lambda: goal_handle.is_cancel_requested
                                            or not rclpy.ok(), timeout)
                result.state, result.reason, result.inspection_json = to_result(kind, observation)
            except Exception as error:  # noqa: BLE001 - reported as a failed inspection / 실패로 보고
                result.state, result.reason = 'failed', f'judge_error: {type(error).__name__}'
                self.node.get_logger().error(f'{station["id"]}: {error!r}')
            finally:
                observer_node.destroy_node()
        if result.state == 'canceled':
            goal_handle.canceled()
        elif result.state == 'failed':
            goal_handle.abort()
        else:
            goal_handle.succeed()          # unavailable is a completed inspection without verdict / 판정 없이 완료
        self.node.get_logger().info(f'{station["id"]}: {result.state} {result.reason}')
        return result


def main():
    import rclpy
    from rclpy.executors import MultiThreadedExecutor

    rclpy.init(args=sys.argv)          # --ros-args -p use_sim_time:=true / ROS 인자 전달
    node = rclpy.create_node('inspection_action_server')
    InspectionActionServer(node)
    executor = MultiThreadedExecutor(num_threads=2)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
