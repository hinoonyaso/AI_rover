// BT nodes of the inspection tour (prd/mission-bt.md B2). 한글: 점검 순회 BT 노드 구현.
#include "jetrover_mission/mission_nodes.hpp"

#include <cmath>

namespace jetrover_mission
{

// ---- NavigateToStation ----
NavigateToStation::NavigateToStation(
  const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
: RosActionNode(name, config, ctx, ctx->nav_action) {}

std::optional<std::string> NavigateToStation::build_goal(Goal & goal)
{
  station_ = getInput<std::string>("station").value_or("");
  auto it = ctx_->stations.find(station_);
  if (it == ctx_->stations.end()) {
    return std::string("unknown_station");
  }
  goal.pose.header.frame_id = "map";
  goal.pose.header.stamp = ctx_->node->now();
  goal.pose.pose.position.x = it->second.x;
  goal.pose.pose.position.y = it->second.y;
  goal.pose.pose.orientation.z = std::sin(it->second.yaw / 2.0);
  goal.pose.pose.orientation.w = std::cos(it->second.yaw / 2.0);
  goal.behavior_tree = ctx_->nav_bt;
  ctx_->on_stage(ctx_->stage_prefix + "_navigation " + station_);
  return std::nullopt;
}

BT::NodeStatus NavigateToStation::on_result(rclcpp_action::ResultCode code, const Result &)
{
  if (code == rclcpp_action::ResultCode::SUCCEEDED) {
    return BT::NodeStatus::SUCCESS;
  }
  on_failure(code == rclcpp_action::ResultCode::CANCELED ? "nav2_canceled" : "nav2_aborted");
  return BT::NodeStatus::FAILURE;
}

void NavigateToStation::on_failure(const std::string & reason)
{
  ctx_->set_error(
    station_, reason == "action_server_unavailable" ? "nav2_action_unavailable" :
    reason == "halted" ? "nav2_timeout" : reason);
}

// ---- InspectStation ----
InspectStation::InspectStation(
  const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
: RosActionNode(name, config, ctx, ctx->inspect_action) {}

std::optional<std::string> InspectStation::build_goal(Goal & goal)
{
  station_ = getInput<std::string>("station").value_or("");
  if (station_.empty()) {
    return std::string("unknown_station");
  }
  goal.station_id = station_;
  goal.timeout_s = static_cast<float>(getInput<double>("timeout_s").value_or(0.0));
  ctx_->on_stage("tour_inspection " + station_);
  return std::nullopt;
}

BT::NodeStatus InspectStation::on_result(rclcpp_action::ResultCode code, const Result & result)
{
  if (code != rclcpp_action::ResultCode::SUCCEEDED) {
    on_failure("inspection_" + std::string(code == rclcpp_action::ResultCode::CANCELED ? "canceled" : "aborted"));
    return BT::NodeStatus::FAILURE;
  }
  // unknown is a judged outcome ("not confirmed", never recorded as normal); observed = stack light colours
  // (no normal rule); unavailable/canceled are failures.
  // 한글: unknown은 판정 결과(확인 불가)로 기록, observed는 경광등 색 관측, unavailable·canceled는 실패.
  if (result.state != "normal" && result.state != "abnormal" && result.state != "unknown" &&
    result.state != "observed")
  {
    on_failure(result.reason.empty() ? "inspection_" + result.state : result.reason);
    return BT::NodeStatus::FAILURE;
  }
  setOutput("state", result.state);
  setOutput("reason", result.reason);
  setOutput("inspection", result.inspection_json);
  return BT::NodeStatus::SUCCESS;
}

void InspectStation::on_failure(const std::string & reason)
{
  ctx_->set_error(
    station_, reason == "action_server_unavailable" ? "inspection_unavailable" :
    reason == "halted" ? "inspection_timeout" : reason);
}

// ---- Record nodes ----
BT::NodeStatus RecordStationResult::tick()
{
  StationRecord r;
  r.station = getInput<std::string>("station").value_or("");
  r.state = getInput<std::string>("state").value_or("unknown");
  r.reason = getInput<std::string>("reason").value_or("");
  r.inspection_json = getInput<std::string>("inspection").value_or("");
  ctx_->on_stage("tour_recorded " + r.station + " " + r.state);
  ctx_->add_record(std::move(r));
  return BT::NodeStatus::SUCCESS;
}

BT::NodeStatus RecordStationFailure::tick()
{
  StationRecord r;
  r.station = getInput<std::string>("station").value_or("");
  r.state = "failed";
  r.reason = ctx_->error(r.station);
  ctx_->on_stage("tour_recorded " + r.station + " failed");
  ctx_->add_record(std::move(r));
  return BT::NodeStatus::SUCCESS;
}

// ---- CheckRobotReady ----
CheckRobotReady::CheckRobotReady(
  const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
: BT::StatefulActionNode(name, config), ctx_(std::move(ctx))
{
  nav_ = rclcpp_action::create_client<nav2_msgs::action::NavigateToPose>(ctx_->node, ctx_->nav_action);
  inspect_ = rclcpp_action::create_client<jetrover_interfaces::action::InspectStation>(
    ctx_->node, ctx_->inspect_action);
}

BT::NodeStatus CheckRobotReady::onStart()
{
  const double timeout = getInput<double>("timeout_s").value_or(20.0);
  deadline_ = std::chrono::steady_clock::now() +
    std::chrono::milliseconds(static_cast<int>(timeout * 1000.0));
  ctx_->on_stage("tour_check_ready");
  return onRunning();
}

BT::NodeStatus CheckRobotReady::onRunning()
{
  if (nav_->action_server_is_ready() && inspect_->action_server_is_ready()) {
    return BT::NodeStatus::SUCCESS;
  }
  if (std::chrono::steady_clock::now() > deadline_) {
    ctx_->set_error("", !nav_->action_server_is_ready() ? "nav2_action_unavailable" : "inspection_unavailable");
    return BT::NodeStatus::FAILURE;
  }
  return BT::NodeStatus::RUNNING;
}

// ---- registration ----
template<class T>
static void add(BT::BehaviorTreeFactory & factory, const std::string & id, MissionContextPtr ctx)
{
  factory.registerBuilder<T>(
    id, [ctx](const std::string & name, const BT::NodeConfig & config) {
      return std::make_unique<T>(name, config, ctx);
    });
}

void register_mission_nodes(BT::BehaviorTreeFactory & factory, MissionContextPtr ctx)
{
  add<NavigateToStation>(factory, "NavigateToStation", ctx);
  add<InspectStation>(factory, "InspectStation", ctx);
  add<RecordStationResult>(factory, "RecordStationResult", ctx);
  add<RecordStationFailure>(factory, "RecordStationFailure", ctx);
  add<AbortRequested>(factory, "AbortRequested", ctx);
  add<CheckRobotReady>(factory, "CheckRobotReady", ctx);
}

}  // namespace jetrover_mission
