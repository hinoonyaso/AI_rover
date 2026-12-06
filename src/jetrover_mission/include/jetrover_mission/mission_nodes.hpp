// BT nodes of the inspection tour (prd/mission-bt.md B2). 한글: 점검 순회 BT 노드.
#pragma once

#include <string>

#include <behaviortree_cpp/bt_factory.h>
#include <jetrover_interfaces/action/inspect_station.hpp>
#include <nav2_msgs/action/navigate_to_pose.hpp>

#include "jetrover_mission/mission_context.hpp"
#include "jetrover_mission/ros_action_node.hpp"

namespace jetrover_mission
{

// Drive to a registered station pose with Nav2. / 등록 지점 자세로 Nav2 주행.
class NavigateToStation : public RosActionNode<nav2_msgs::action::NavigateToPose>
{
public:
  NavigateToStation(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx);
  static BT::PortsList providedPorts() {return {BT::InputPort<std::string>("station")};}

protected:
  std::optional<std::string> build_goal(Goal & goal) override;
  BT::NodeStatus on_result(rclcpp_action::ResultCode code, const Result & result) override;
  void on_failure(const std::string & reason) override;

private:
  std::string station_;
};

// Run the inspection judge for one station (Python action server). / 지점 판정(Python 액션 서버).
// SUCCESS for a judged result (normal / abnormal / unknown = not confirmed); FAILURE when it could not run.
class InspectStation : public RosActionNode<jetrover_interfaces::action::InspectStation>
{
public:
  InspectStation(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx);
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("station"), BT::InputPort<double>("timeout_s", 0.0, "0 = server default"),
      BT::OutputPort<std::string>("state"), BT::OutputPort<std::string>("reason"),
      BT::OutputPort<std::string>("inspection")};
  }

protected:
  std::optional<std::string> build_goal(Goal & goal) override;
  BT::NodeStatus on_result(rclcpp_action::ResultCode code, const Result & result) override;
  void on_failure(const std::string & reason) override;

private:
  std::string station_;
};

// Append the station's judged result. / 판정 결과 기록.
class RecordStationResult : public BT::SyncActionNode
{
public:
  RecordStationResult(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : BT::SyncActionNode(name, config), ctx_(std::move(ctx)) {}
  static BT::PortsList providedPorts()
  {
    return {BT::InputPort<std::string>("station"), BT::InputPort<std::string>("state"),
      BT::InputPort<std::string>("reason", "", ""), BT::InputPort<std::string>("inspection", "", "")};
  }
  BT::NodeStatus tick() override;

private:
  MissionContextPtr ctx_;
};

// Append a failed station (last navigation / inspection error) and let the tour go on. / 실패 기록 후 계속.
class RecordStationFailure : public BT::SyncActionNode
{
public:
  RecordStationFailure(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : BT::SyncActionNode(name, config), ctx_(std::move(ctx)) {}
  static BT::PortsList providedPorts() {return {BT::InputPort<std::string>("station")};}
  BT::NodeStatus tick() override;

private:
  MissionContextPtr ctx_;
};

// SUCCESS while an emergency abort is requested (/mission/abort). / 비상 중단 요청 중이면 SUCCESS.
class AbortRequested : public BT::ConditionNode
{
public:
  AbortRequested(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx)
  : BT::ConditionNode(name, config), ctx_(std::move(ctx)) {}
  static BT::PortsList providedPorts() {return {};}
  BT::NodeStatus tick() override
  {
    return ctx_->abort_requested ? BT::NodeStatus::SUCCESS : BT::NodeStatus::FAILURE;
  }

private:
  MissionContextPtr ctx_;
};

// Wait (bounded) for the Nav2 and inspection action servers. / 액션 서버 준비 확인(시간 제한).
class CheckRobotReady : public BT::StatefulActionNode
{
public:
  CheckRobotReady(const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx);
  static BT::PortsList providedPorts() {return {BT::InputPort<double>("timeout_s", 20.0, "")};}
  BT::NodeStatus onStart() override;
  BT::NodeStatus onRunning() override;
  void onHalted() override {}

private:
  MissionContextPtr ctx_;
  rclcpp_action::Client<nav2_msgs::action::NavigateToPose>::SharedPtr nav_;
  rclcpp_action::Client<jetrover_interfaces::action::InspectStation>::SharedPtr inspect_;
  std::chrono::steady_clock::time_point deadline_;
};

// Register every node with builders that share the mission context. / 모든 노드 등록.
void register_mission_nodes(BT::BehaviorTreeFactory & factory, MissionContextPtr ctx);

}  // namespace jetrover_mission
