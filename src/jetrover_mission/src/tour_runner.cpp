// Inspection-tour runner (prd/mission-bt.md B3). 한글: 점검 순회 실행기.
#include "jetrover_mission/tour_runner.hpp"

#include <chrono>
#include <set>
#include <sstream>
#include <thread>

#include <behaviortree_cpp/bt_factory.h>

#include "jetrover_mission/active_node_logger.hpp"

#include "jetrover_mission/mission_nodes.hpp"

namespace jetrover_mission
{

std::string result_json(
  const std::string & state, const std::string & reason, const std::vector<StationRecord> & records)
{
  std::ostringstream out;
  int judged = 0, failed = 0;
  out << "{\"state\": \"" << json_escape(state) << "\", \"reason\": \"" << json_escape(reason) << "\", \"stations\": [";
  for (size_t i = 0; i < records.size(); ++i) {
    const auto & r = records[i];
    (r.state == "failed" ? failed : judged)++;
    out << (i ? ", " : "") << "{\"station\": \"" << json_escape(r.station) << "\", \"state\": \""
        << json_escape(r.state) << "\", \"reason\": \"" << json_escape(r.reason) << "\", \"inspection\": "
        << (r.inspection_json.empty() ? "null" : r.inspection_json) << "}";
  }
  out << "], \"judged\": " << judged << ", \"failed\": " << failed << "}";
  return out.str();
}

namespace
{

std::string join(const std::vector<std::string> & items)
{
  std::string s;
  for (const auto & item : items) {
    s += (s.empty() ? "" : ";") + item;
  }
  return s;
}

// Stations not recorded yet, in tour order (used after pause / resume). / 아직 기록 안 된 지점.
std::vector<std::string> remaining(const std::vector<std::string> & tour, const std::vector<StationRecord> & records)
{
  std::set<std::string> done;
  for (const auto & r : records) {
    done.insert(r.station);
  }
  std::vector<std::string> left;
  for (const auto & id : tour) {
    if (!done.count(id)) {
      left.push_back(id);
    }
  }
  return left;
}

}  // namespace

std::string run_tour(
  MissionContextPtr ctx, const TourOptions & options, const std::function<std::string()> & poll_command)
{
  BT::BehaviorTreeFactory factory;
  register_mission_nodes(factory, ctx);
  factory.registerBehaviorTreeFromFile(options.tree_file);
  const auto period = std::chrono::duration<double>(options.tick_period_s);

  while (true) {
    const auto left = remaining(options.tour, ctx->records());
    if (left.empty()) {
      return result_json("succeeded", "tour_completed", ctx->records());
    }
    auto blackboard = BT::Blackboard::create();
    blackboard->set("stations", join(left));
    // Numbers as strings: the ports convert them to their own types (Timeout msec is unsigned).
    // 한글: 숫자는 문자열로 — 포트가 자기 타입으로 변환한다(Timeout msec는 unsigned).
    blackboard->set("nav_attempts", std::to_string(options.nav_attempts));
    blackboard->set("nav_timeout_ms", std::to_string(static_cast<int>(options.nav_timeout_s * 1000)));
    blackboard->set("inspect_timeout_ms", std::to_string(static_cast<int>(options.inspect_timeout_s * 1000)));
    blackboard->set("ready_timeout_s", std::to_string(options.ready_timeout_s));
    auto tree = factory.createTree("InspectionTour", blackboard);
    ActiveNodeLogger node_logger(tree.rootNode(), ctx->on_node);

    BT::NodeStatus status = BT::NodeStatus::RUNNING;
    bool paused = false;
    while (status == BT::NodeStatus::RUNNING || status == BT::NodeStatus::IDLE) {
      const std::string command = poll_command();
      if (command == "cancel") {
        tree.haltTree();             // cancels the active Nav2 / inspection goal / 진행 중 목표 취소
        return result_json("canceled", "canceled_by_operator", ctx->records());
      }
      if (command == "pause") {
        tree.haltTree();
        paused = true;
        break;
      }
      status = tree.tickOnce();
      if (ctx->abort_requested) {
        tree.haltTree();
        return result_json("aborted", "emergency_abort", ctx->records());
      }
      if (status == BT::NodeStatus::RUNNING) {
        tree.sleep(std::chrono::duration_cast<std::chrono::milliseconds>(period));
      }
    }
    if (paused) {
      ctx->on_stage("tour_paused");
      while (true) {
        const std::string command = poll_command();
        if (command == "cancel") {
          return result_json("canceled", "canceled_by_operator", ctx->records());
        }
        if (ctx->abort_requested) {
          return result_json("aborted", "emergency_abort", ctx->records());
        }
        if (command == "resume") {
          ctx->on_stage("tour_resumed");
          break;
        }
        std::this_thread::sleep_for(period);
      }
      continue;                      // rebuild the tree with the stations left / 남은 지점으로 다시
    }
    if (status == BT::NodeStatus::SUCCESS) {
      return result_json("succeeded", "tour_completed", ctx->records());
    }
    return result_json("failed", ctx->error(""), ctx->records());
  }
}

}  // namespace jetrover_mission
