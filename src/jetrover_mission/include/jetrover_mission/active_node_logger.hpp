// Reports the BT action node that is running now, for the dashboard (checklist 19 "BT current node").
// 한글: 지금 실행 중인 BT 액션 노드를 알린다(관제 화면의 "BT 현재 노드", 체크리스트 19).
#pragma once

#include <functional>
#include <string>

#include <behaviortree_cpp/loggers/abstract_logger.h>

namespace jetrover_mission
{

// Calls on_node(name) when an action node becomes RUNNING. Control and decorator nodes are skipped; only
// actions do the work an operator cares about. Repeats of the same name are reported again, because a
// Retry re-runs a node and that is worth seeing.
// 한글: 액션 노드가 RUNNING이 될 때 on_node(이름)를 부른다. 제어·데코레이터 노드는 건너뛴다.
// 같은 이름도 다시 알린다(Retry가 다시 돌리는 것도 보여야 한다).
class ActiveNodeLogger : public BT::StatusChangeLogger
{
public:
  ActiveNodeLogger(BT::TreeNode * root, std::function<void(const std::string &)> on_node)
  : BT::StatusChangeLogger(root), on_node_(std::move(on_node)) {}

  void callback(
    BT::Duration, const BT::TreeNode & node, BT::NodeStatus prev,
    BT::NodeStatus status) override
  {
    if (node.type() == BT::NodeType::ACTION && status == BT::NodeStatus::RUNNING &&
      prev != BT::NodeStatus::RUNNING)
    {
      on_node_(node.name());
    }
  }

  void flush() override {}

private:
  std::function<void(const std::string &)> on_node_;
};

}  // namespace jetrover_mission
