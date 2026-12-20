// FetchObject runner (prd/fetch-object.md F1). 한글: FetchObject 실행기.
#include "jetrover_mission/fetch_runner.hpp"

#include <chrono>
#include <sstream>

#include <behaviortree_cpp/bt_factory.h>

#include "jetrover_mission/active_node_logger.hpp"

#include "jetrover_mission/fetch_nodes.hpp"

namespace jetrover_mission
{

std::string fetch_result_json(
  const std::string & state, const std::string & reason, const std::string & failed_step,
  const std::string & colour, const std::vector<StationRecord> & steps)
{
  std::ostringstream out;
  out << "{\"state\": \"" << json_escape(state) << "\", \"reason\": \"" << json_escape(reason)
      << "\", \"failed_step\": " << (failed_step.empty() ? "null" : "\"" + json_escape(failed_step) + "\"")
      << ", \"colour\": \"" << json_escape(colour) << "\", \"steps\": [";
  for (size_t i = 0; i < steps.size(); ++i) {
    const auto & r = steps[i];
    out << (i ? ", " : "") << "{\"step\": \"" << json_escape(r.station) << "\", \"state\": \""
        << json_escape(r.state) << "\", \"reason\": \"" << json_escape(r.reason) << "\", \"result\": "
        << (r.inspection_json.empty() ? "null" : r.inspection_json) << "}";
  }
  out << "]}";
  return out.str();
}

std::string run_fetch(
  MissionContextPtr ctx, const FetchOptions & options, const std::function<std::string()> & poll_command)
{
  ctx->stage_prefix = "fetch";
  BT::BehaviorTreeFactory factory;
  register_fetch_nodes(factory, ctx);
  factory.registerBehaviorTreeFromFile(options.tree_file);
  auto blackboard = BT::Blackboard::create();
  // Numbers as strings: the ports convert them (Timeout msec is unsigned). / 숫자는 문자열로(포트가 변환)
  blackboard->set("desk", options.desk);
  blackboard->set("user", options.user);
  blackboard->set("place", options.place);
  blackboard->set("colour", options.colour);
  blackboard->set("nav_attempts", std::to_string(options.nav_attempts));
  blackboard->set("pick_attempts", std::to_string(options.pick_attempts));
  blackboard->set("nav_timeout_ms", std::to_string(static_cast<int>(options.nav_timeout_s * 1000)));
  blackboard->set("align_timeout_ms", std::to_string(static_cast<int>(options.align_timeout_s * 1000)));
  blackboard->set("skill_timeout_ms", std::to_string(static_cast<int>(options.skill_timeout_s * 1000)));
  blackboard->set("ready_timeout_s", std::to_string(options.ready_timeout_s));
  auto tree = factory.createTree("FetchObject", blackboard);
  ActiveNodeLogger node_logger(tree.rootNode(), ctx->on_node);
  const auto period = std::chrono::duration_cast<std::chrono::milliseconds>(
    std::chrono::duration<double>(options.tick_period_s));
  auto finish = [&](const std::string & state, const std::string & reason, const std::string & step) {
      return fetch_result_json(state, reason, step, options.colour, ctx->records());
    };

  BT::NodeStatus status = BT::NodeStatus::RUNNING;
  while (status == BT::NodeStatus::RUNNING || status == BT::NodeStatus::IDLE) {
    const std::string command = poll_command();
    if (command == "cancel") {
      tree.haltTree();               // cancels the active Nav2 / align / skill goal / 진행 중 목표 취소
      return finish("canceled", "canceled_by_operator", "");
    }
    if (command == "pause" || command == "resume") {
      ctx->on_stage("fetch_pause_unsupported");
    }
    status = tree.tickOnce();
    if (ctx->abort_requested) {
      tree.haltTree();
      return finish("aborted", "emergency_abort", "");
    }
    if (status == BT::NodeStatus::RUNNING) {
      tree.sleep(period);
    }
  }
  if (status == BT::NodeStatus::SUCCESS) {
    ctx->on_stage("fetch_done");
    return finish("succeeded", "fetch_completed", "");
  }
  auto [step, reason] = ctx->last_error();
  // NavigateToStation keys errors by station id; name the leg. / 주행 실패는 지점 id로 남으므로 구간 이름으로
  if (step == options.desk) {
    step = "nav_desk";
  } else if (step == options.user) {
    step = "nav_user";
  }
  return finish("failed", reason.empty() ? "unknown_failure" : reason, step);
}

}  // namespace jetrover_mission
