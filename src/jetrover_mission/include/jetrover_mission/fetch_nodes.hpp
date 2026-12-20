// BT nodes of the FetchObject mission (prd/fetch-object.md F1). 한글: FetchObject 임무 BT 노드.
// Every step records itself in the mission context (station = step name) so the result lists the steps;
// a failure also sets ctx->last_error() = (step, reason) because FetchObject stops at the first failure.
// 한글: 단계마다 컨텍스트에 기록(station = 단계 이름) — 결과에 단계 목록이 남는다. 실패는 last_error로 남긴다.
#pragma once

#include <string>

#include <behaviortree_cpp/bt_factory.h>
#include <jetrover_interfaces/action/align_to_tag.hpp>
#include <jetrover_interfaces/action/fetch_skill.hpp>
#include <nav2_msgs/action/navigate_to_pose.hpp>

#include "jetrover_mission/mission_context.hpp"
#include "jetrover_mission/ros_action_node.hpp"

namespace jetrover_mission
{

// Cube position passed from DetectObject to PickObject on the blackboard. / 검출 → 집기로 넘기는 큐브 위치.
struct TargetPoint
{
  std::string frame;
  double x{0.0};
  double y{0.0};
  double z{0.0};
};

// Fine alignment on the place's AprilTag (Python action server). / 장소 태그로 정밀 정렬.
class AlignToTag : public RosActionNode<jetrover_interfaces::action::AlignToTag>
{
public:
  AlignToTag(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx);
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("place"), BT::InputPort<double>("timeout_s", 0.0, "0 = server default")};
  }

protected:
  std::optional<std::string> build_goal(Goal & goal) override;
  BT::NodeStatus on_result(rclcpp_action::ResultCode code, const Result & result) override;
  void on_failure(const std::string & reason) override;
};

// One FetchSkill step; the subclasses only fix the skill name and the ports.
// 한글: FetchSkill 단계 하나 — 하위 클래스는 skill 이름과 포트만 정한다.
class FetchSkillNode : public RosActionNode<jetrover_interfaces::action::FetchSkill>
{
public:
  FetchSkillNode(
    const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx, std::string skill);

protected:
  std::optional<std::string> build_goal(Goal & goal) override;
  BT::NodeStatus on_result(rclcpp_action::ResultCode code, const Result & result) override;
  void on_failure(const std::string & reason) override;
  // Extra goal fields (pick sets the target). / 추가 목표 필드(집기는 위치).
  virtual std::optional<std::string> fill_goal(Goal &) {return std::nullopt;}
  // Extra outputs on success (detect writes the target). / 성공 시 추가 출력(검출은 위치).
  virtual void on_success(const Result &) {}

  std::string skill_;
};

class DetectObject : public FetchSkillNode
{
public:
  DetectObject(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : FetchSkillNode(name, config, std::move(ctx), "detect") {}
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("colour"), BT::InputPort<double>("timeout_s", 0.0, ""),
      BT::OutputPort<TargetPoint>("target")};
  }

protected:
  void on_success(const Result & result) override;
};

class PickObject : public FetchSkillNode
{
public:
  PickObject(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : FetchSkillNode(name, config, std::move(ctx), "pick") {}
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("colour"), BT::InputPort<double>("timeout_s", 0.0, ""),
      BT::InputPort<TargetPoint>("target")};
  }

protected:
  std::optional<std::string> fill_goal(Goal & goal) override;
};

class VerifyGrasp : public FetchSkillNode
{
public:
  VerifyGrasp(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : FetchSkillNode(name, config, std::move(ctx), "verify") {}
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("colour"), BT::InputPort<double>("timeout_s", 0.0, "")};
  }
};

class PlaceObject : public FetchSkillNode
{
public:
  PlaceObject(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : FetchSkillNode(name, config, std::move(ctx), "place") {}
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("colour"), BT::InputPort<double>("timeout_s", 0.0, "")};
  }
};

// Records a Nav2 leg of the fetch (the shared NavigateToStation only sets errors). / 주행 구간 기록.
class RecordStep : public BT::SyncActionNode
{
public:
  RecordStep(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : BT::SyncActionNode(name, config), ctx_(std::move(ctx)) {}
  static BT::PortsList providedPorts() {return {BT::InputPort<std::string>("step")};}
  BT::NodeStatus tick() override;

private:
  MissionContextPtr ctx_;
};

// Wait (bounded) for the Nav2, align and skill action servers. / 세 액션 서버 준비 확인(시간 제한).
class CheckFetchReady : public BT::StatefulActionNode
{
public:
  CheckFetchReady(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx);
  static BT::PortsList providedPorts() {return {BT::InputPort<double>("timeout_s", 30.0, "")};}
  BT::NodeStatus onStart() override;
  BT::NodeStatus onRunning() override;
  void onHalted() override {}

private:
  MissionContextPtr ctx_;
  rclcpp_action::Client<nav2_msgs::action::NavigateToPose>::SharedPtr nav_;
  rclcpp_action::Client<jetrover_interfaces::action::AlignToTag>::SharedPtr align_;
  rclcpp_action::Client<jetrover_interfaces::action::FetchSkill>::SharedPtr skill_;
  std::chrono::steady_clock::time_point deadline_;
};

// Register the fetch nodes (plus the shared ones from register_mission_nodes). / FetchObject 노드 등록.
void register_fetch_nodes(BT::BehaviorTreeFactory & factory, MissionContextPtr ctx);

}  // namespace jetrover_mission
