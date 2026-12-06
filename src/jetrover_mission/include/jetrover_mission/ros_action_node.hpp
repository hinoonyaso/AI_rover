// BT.CPP StatefulActionNode wrapping one ROS 2 action goal (behaviortree_ros2 is not installed).
// 한글: ROS 2 액션 목표 하나를 감싸는 BT 노드(behaviortree_ros2 미설치라 직접 작성).
// The node is spun by the runner's executor thread; callbacks only touch atomics / the mutex here.
// halt() cancels an active goal, so Timeout / ReactiveSequence / cancel stop the robot's action too.
#pragma once

#include <chrono>
#include <memory>
#include <mutex>
#include <optional>
#include <string>

#include <behaviortree_cpp/action_node.h>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp_action/rclcpp_action.hpp>

#include "jetrover_mission/mission_context.hpp"

namespace jetrover_mission
{

template<class ActionT>
class RosActionNode : public BT::StatefulActionNode
{
public:
  using Goal = typename ActionT::Goal;
  using Result = typename ActionT::Result;
  using GoalHandle = rclcpp_action::ClientGoalHandle<ActionT>;

  RosActionNode(
    const std::string & name, const BT::NodeConfig & config, MissionContextPtr ctx,
    const std::string & action_name)
  : BT::StatefulActionNode(name, config), ctx_(std::move(ctx))
  {
    client_ = rclcpp_action::create_client<ActionT>(ctx_->node, action_name);
  }

  ~RosActionNode() override = default;

protected:
  // Fill the goal; return an error string to fail without sending. / 목표 작성(실패 시 사유 반환).
  virtual std::optional<std::string> build_goal(Goal & goal) = 0;
  // Interpret the finished goal. / 끝난 목표 해석.
  virtual BT::NodeStatus on_result(rclcpp_action::ResultCode code, const Result & result) = 0;
  // Called when the goal could not be sent or was rejected. / 전송 실패·거부 시.
  virtual void on_failure(const std::string & reason) = 0;

  MissionContextPtr ctx_;
  std::chrono::milliseconds server_wait_{std::chrono::milliseconds(3000)};

  BT::NodeStatus onStart() override
  {
    reset();
    Goal goal;
    if (auto err = build_goal(goal)) {
      on_failure(*err);
      return BT::NodeStatus::FAILURE;
    }
    if (!client_->wait_for_action_server(server_wait_)) {
      on_failure("action_server_unavailable");
      return BT::NodeStatus::FAILURE;
    }
    typename rclcpp_action::Client<ActionT>::SendGoalOptions options;
    const auto token = generation_;
    options.goal_response_callback = [this, token](typename GoalHandle::SharedPtr handle) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (token != generation_) {
          // Halted before the server answered: cancel the goal it just accepted.
          // 한글: 응답 전에 중단됨 — 방금 수락된 목표를 취소한다.
          if (handle) {
            client_->async_cancel_goal(handle);
          }
          return;
        }
        if (!handle) {
          rejected_ = true;
        } else {
          handle_ = handle;
        }
      };
    options.result_callback = [this, token](const typename GoalHandle::WrappedResult & wrapped) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (token != generation_) {
          return;
        }
        code_ = wrapped.code;
        if (wrapped.result) {
          result_ = *wrapped.result;
        }
        done_ = true;
      };
    client_->async_send_goal(goal, options);
    return BT::NodeStatus::RUNNING;
  }

  BT::NodeStatus onRunning() override
  {
    std::unique_lock<std::mutex> lock(mutex_);
    if (rejected_) {
      lock.unlock();
      on_failure("goal_rejected");
      return BT::NodeStatus::FAILURE;
    }
    if (!done_) {
      return BT::NodeStatus::RUNNING;
    }
    const auto code = code_;
    const Result result = result_;
    lock.unlock();
    return on_result(code, result);
  }

  void onHalted() override
  {
    typename GoalHandle::SharedPtr handle;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      handle = handle_;
      ++generation_;          // ignore late callbacks of this goal / 늦은 콜백 무시
    }
    if (handle) {
      // Cancel the robot-side action (navigation / inspection). / 로봇 쪽 액션 취소.
      client_->async_cancel_goal(handle);
    }
    // A halt inside the tour means a Timeout fired (cancel / pause / abort end the tour without recording).
    // 한글: 순회 중 중단은 Timeout — 취소·일시정지·비상 중단은 기록 없이 끝난다.
    on_failure("halted");
  }

private:
  void reset()
  {
    std::lock_guard<std::mutex> lock(mutex_);
    ++generation_;
    handle_.reset();
    rejected_ = false;
    done_ = false;
    code_ = rclcpp_action::ResultCode::UNKNOWN;
    result_ = Result();
  }

  typename rclcpp_action::Client<ActionT>::SharedPtr client_;
  std::mutex mutex_;
  unsigned generation_{0};
  typename GoalHandle::SharedPtr handle_;
  bool rejected_{false};
  bool done_{false};
  rclcpp_action::ResultCode code_{rclcpp_action::ResultCode::UNKNOWN};
  Result result_;
};

}  // namespace jetrover_mission
