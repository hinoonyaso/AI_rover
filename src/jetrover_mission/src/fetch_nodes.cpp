// BT nodes of the FetchObject mission (prd/fetch-object.md F1). 한글: FetchObject 임무 BT 노드 구현.
#include "jetrover_mission/fetch_nodes.hpp"

#include "jetrover_mission/mission_nodes.hpp"

namespace jetrover_mission
{

namespace
{

void record(MissionContextPtr ctx, const std::string & step, const std::string & state,
  const std::string & reason, const std::string & json)
{
  StationRecord r;
  r.station = step;
  r.state = state;
  r.reason = reason;
  r.inspection_json = json;
  ctx->add_record(std::move(r));
}

std::string code_reason(rclcpp_action::ResultCode code, const std::string & prefix)
{
  return prefix + (code == rclcpp_action::ResultCode::CANCELED ? "_canceled" : "_aborted");
}

}  // namespace

// ---- AlignToTag ----
AlignToTag::AlignToTag(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
: RosActionNode(name, config, ctx, ctx->align_action) {}

std::optional<std::string> AlignToTag::build_goal(Goal & goal)
{
  goal.place = getInput<std::string>("place").value_or("");
  if (goal.place.empty()) {
    return std::string("unknown_place");
  }
  goal.timeout_s = static_cast<float>(getInput<double>("timeout_s").value_or(0.0));
  ctx_->on_stage("fetch_align " + goal.place);
  return std::nullopt;
}

BT::NodeStatus AlignToTag::on_result(rclcpp_action::ResultCode code, const Result & result)
{
  if (code != rclcpp_action::ResultCode::SUCCEEDED) {
    on_failure(code_reason(code, "align"));
    return BT::NodeStatus::FAILURE;
  }
  if (!result.success) {
    on_failure(result.reason.empty() ? "align_failed" : result.reason);
    return BT::NodeStatus::FAILURE;
  }
  record(ctx_, "align", "ok", "", result.residual_json);
  return BT::NodeStatus::SUCCESS;
}

void AlignToTag::on_failure(const std::string & reason)
{
  const std::string r = reason == "action_server_unavailable" ? "align_unavailable" :
    reason == "halted" ? "align_timeout" : reason;
  ctx_->set_error("align", r);
  record(ctx_, "align", "failed", r, "");
}

// ---- FetchSkill steps ----
FetchSkillNode::FetchSkillNode(
  const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx, std::string skill)
: RosActionNode(name, config, ctx, ctx->skill_action), skill_(std::move(skill)) {}

std::optional<std::string> FetchSkillNode::build_goal(Goal & goal)
{
  goal.skill = skill_;
  goal.colour = getInput<std::string>("colour").value_or("");
  goal.timeout_s = static_cast<float>(getInput<double>("timeout_s").value_or(0.0));
  if (auto err = fill_goal(goal)) {
    return err;
  }
  ctx_->on_stage("fetch_" + skill_ + (goal.colour.empty() ? "" : " " + goal.colour));
  return std::nullopt;
}

BT::NodeStatus FetchSkillNode::on_result(rclcpp_action::ResultCode code, const Result & result)
{
  if (code != rclcpp_action::ResultCode::SUCCEEDED) {
    on_failure(code_reason(code, skill_));
    return BT::NodeStatus::FAILURE;
  }
  if (!result.success) {
    on_failure(result.reason.empty() ? skill_ + "_failed" : result.reason);
    return BT::NodeStatus::FAILURE;
  }
  on_success(result);
  record(ctx_, skill_, "ok", "", result.result_json);
  return BT::NodeStatus::SUCCESS;
}

void FetchSkillNode::on_failure(const std::string & reason)
{
  const std::string r = reason == "action_server_unavailable" ? "skill_unavailable" :
    reason == "halted" ? skill_ + "_timeout" : reason;
  ctx_->set_error(skill_, r);
  record(ctx_, skill_, "failed", r, "");
}

void DetectObject::on_success(const Result & result)
{
  setOutput("target", TargetPoint{result.target_frame, result.target_x, result.target_y, result.target_z});
}

std::optional<std::string> PickObject::fill_goal(Goal & goal)
{
  auto target = getInput<TargetPoint>("target");
  if (!target || target->frame.empty()) {
    return std::string("no_target");
  }
  goal.target_frame = target->frame;
  goal.target_x = target->x;
  goal.target_y = target->y;
  goal.target_z = target->z;
  return std::nullopt;
}

// ---- RecordStep ----
BT::NodeStatus RecordStep::tick()
{
  record(ctx_, getInput<std::string>("step").value_or(""), "ok", "", "");
  return BT::NodeStatus::SUCCESS;
}

// ---- CheckFetchReady ----
CheckFetchReady::CheckFetchReady(
  const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
: BT::StatefulActionNode(name, config), ctx_(std::move(ctx))
{
  nav_ = rclcpp_action::create_client<nav2_msgs::action::NavigateToPose>(ctx_->node, ctx_->nav_action);
  align_ = rclcpp_action::create_client<jetrover_interfaces::action::AlignToTag>(ctx_->node, ctx_->align_action);
  skill_ = rclcpp_action::create_client<jetrover_interfaces::action::FetchSkill>(ctx_->node, ctx_->skill_action);
}

BT::NodeStatus CheckFetchReady::onStart()
{
  const double timeout = getInput<double>("timeout_s").value_or(30.0);
  deadline_ = std::chrono::steady_clock::now() +
    std::chrono::milliseconds(static_cast<int>(timeout * 1000.0));
  ctx_->on_stage("fetch_check_ready");
  return onRunning();
}

BT::NodeStatus CheckFetchReady::onRunning()
{
  const bool nav = nav_->action_server_is_ready();
  const bool align = align_->action_server_is_ready();
  const bool skill = skill_->action_server_is_ready();
  if (nav && align && skill) {
    return BT::NodeStatus::SUCCESS;
  }
  if (std::chrono::steady_clock::now() > deadline_) {
    ctx_->set_error("ready", !nav ? "nav2_action_unavailable" : !align ? "align_unavailable" : "skill_unavailable");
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

void register_fetch_nodes(BT::BehaviorTreeFactory & factory, MissionContextPtr ctx)
{
  register_mission_nodes(factory, ctx);
  add<AlignToTag>(factory, "AlignToTag", ctx);
  add<DetectObject>(factory, "DetectObject", ctx);
  add<PickObject>(factory, "PickObject", ctx);
  add<VerifyGrasp>(factory, "VerifyGrasp", ctx);
  add<PlaceObject>(factory, "PlaceObject", ctx);
  add<RecordStep>(factory, "RecordStep", ctx);
  add<CheckFetchReady>(factory, "CheckFetchReady", ctx);
}

}  // namespace jetrover_mission
