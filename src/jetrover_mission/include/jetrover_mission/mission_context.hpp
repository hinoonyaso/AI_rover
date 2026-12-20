// Shared state of one mission run (prd/mission-bt.md). 한글: 임무 한 번 실행의 공유 상태.
// The BT nodes get it through their builders; the runner owns it and prints the final result from it.
#pragma once

#include <atomic>
#include <cstdio>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#include <rclcpp/rclcpp.hpp>

namespace jetrover_mission
{

struct StationPose
{
  double x{0.0};
  double y{0.0};
  double yaw{0.0};
};

struct StationRecord
{
  std::string station;
  std::string state;            // normal | abnormal | unknown | failed
  std::string reason;
  std::string inspection_json;  // raw JSON object from the inspection server, "" if none
};

class MissionContext
{
public:
  explicit MissionContext(rclcpp::Node::SharedPtr node)
  : node(std::move(node)) {}

  rclcpp::Node::SharedPtr node;
  std::map<std::string, StationPose> stations;
  std::atomic<bool> abort_requested{false};
  std::string nav_action{"navigate_to_pose"};
  // NavigateToPose.behavior_tree for station goals ("" = Nav2 default BT). The Gazebo session passes the
  // precise-arrival BT (checklist 9.7, 2026-12-13). 한글: 지점 목표의 BT(빈 값 = 기본), Gazebo 세션은 정밀 도착 BT.
  std::string nav_bt;
  std::string inspect_action{"inspect_station"};
  // FetchObject actions (prd/fetch-object.md). / FetchObject 액션 이름
  std::string align_action{"align_to_tag"};
  std::string skill_action{"fetch_skill"};
  // Prefix of MISSION_STAGE lines from shared nodes ("tour" | "fetch"). / 공용 노드 단계 줄 접두사
  std::string stage_prefix{"tour"};

  void add_record(StationRecord r)
  {
    std::lock_guard<std::mutex> lock(mutex_);
    records_.push_back(std::move(r));
  }
  std::vector<StationRecord> records() const
  {
    std::lock_guard<std::mutex> lock(mutex_);
    return records_;
  }
  // Last failure reason per station (navigation or inspection), used by RecordStationFailure.
  // 한글: 지점별 마지막 실패 사유(주행·점검).
  void set_error(const std::string & station, const std::string & reason)
  {
    std::lock_guard<std::mutex> lock(mutex_);
    errors_[station] = reason;
    last_error_ = {station, reason};
  }
  // Most recent failure (step / station, reason), for missions that stop at the first failure.
  // 한글: 가장 최근 실패(단계·지점, 사유) — 첫 실패에서 멈추는 임무용.
  std::pair<std::string, std::string> last_error() const
  {
    std::lock_guard<std::mutex> lock(mutex_);
    return last_error_;
  }
  std::string error(const std::string & station) const
  {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = errors_.find(station);
    return it == errors_.end() ? std::string("unknown_failure") : it->second;
  }
  // Progress line hook (the runner prints MISSION_STAGE). / 진행 단계 출력 훅.
  std::function<void(const std::string &)> on_stage = [](const std::string &) {};
  // Running BT action node hook (the runner prints MISSION_BT_NODE). / 실행 중 BT 액션 노드 출력 훅.
  std::function<void(const std::string &)> on_node = [](const std::string &) {};

private:
  mutable std::mutex mutex_;
  std::vector<StationRecord> records_;
  std::map<std::string, std::string> errors_;
  std::pair<std::string, std::string> last_error_;
};

using MissionContextPtr = std::shared_ptr<MissionContext>;

// Minimal JSON string escaping for the result line. / 결과 줄용 JSON 문자열 이스케이프.
inline std::string json_escape(const std::string & s)
{
  std::string out;
  for (char c : s) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (static_cast<unsigned char>(c) < 0x20) {
          char buf[8];
          snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += c;
        }
    }
  }
  return out;
}

}  // namespace jetrover_mission
