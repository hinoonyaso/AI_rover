// Scenario tests of FetchObject against fake Nav2 / align / skill action servers (prd/fetch-object.md F1).
// 한글: 가짜 Nav2·정렬·조작 액션 서버 상대 FetchObject 시나리오 시험.
#include <gtest/gtest.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <jetrover_interfaces/action/align_to_tag.hpp>
#include <jetrover_interfaces/action/fetch_skill.hpp>
#include <nav2_msgs/action/navigate_to_pose.hpp>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp_action/rclcpp_action.hpp>

#include "jetrover_mission/fetch_runner.hpp"

using namespace std::chrono_literals;
using Nav = nav2_msgs::action::NavigateToPose;
using Align = jetrover_interfaces::action::AlignToTag;
using Skill = jetrover_interfaces::action::FetchSkill;
using jetrover_mission::FetchOptions;
using jetrover_mission::MissionContext;

namespace
{

// Scripts: a list of outcomes for successive goals of each key ("ok", "fail", "hang"; align/skill "fail:REASON").
// Keys: nav = station id (desk x < 1.5, user otherwise), align = "align", skill = the skill name.
// 한글: 키마다 연속 목표의 결과 순서("ok"/"fail"/"hang", 정렬·조작은 "fail:사유").
class Harness
{
public:
  explicit Harness(bool with_skill = true)
  {
    node = std::make_shared<rclcpp::Node>("fetch_test_" + std::to_string(counter++));
    ctx = std::make_shared<MissionContext>(node);
    ctx->nav_action = "fetch_nav_" + std::to_string(counter);
    ctx->align_action = "fetch_align_" + std::to_string(counter);
    ctx->skill_action = "fetch_skill_" + std::to_string(counter);
    ctx->stations = {{"desk", {1.0, 0.0, 0.0}}, {"user", {2.0, 0.0, 0.0}}};
    nav_server = rclcpp_action::create_server<Nav>(
      node, ctx->nav_action, accept<Nav>, cancel<Nav>,
      [this](std::shared_ptr<rclcpp_action::ServerGoalHandle<Nav>> h) {
        std::thread([this, h]() {run_nav(h);}).detach();
      });
    align_server = rclcpp_action::create_server<Align>(
      node, ctx->align_action, accept<Align>, cancel<Align>,
      [this](std::shared_ptr<rclcpp_action::ServerGoalHandle<Align>> h) {
        std::thread([this, h]() {run_align(h);}).detach();
      });
    if (with_skill) {
      skill_server = rclcpp_action::create_server<Skill>(
        node, ctx->skill_action, accept<Skill>, cancel<Skill>,
        [this](std::shared_ptr<rclcpp_action::ServerGoalHandle<Skill>> h) {
          std::thread([this, h]() {run_skill(h);}).detach();
        });
    }
    executor.add_node(node);
    spin = std::thread([this]() {executor.spin();});
    options.tree_file = TREE_FILE;
    options.nav_timeout_s = 2.0;
    options.align_timeout_s = 2.0;
    options.skill_timeout_s = 2.0;
    options.ready_timeout_s = 1.0;
    options.tick_period_s = 0.01;
  }
  ~Harness()
  {
    stopping = true;
    std::this_thread::sleep_for(100ms);
    executor.cancel();
    spin.join();
  }

  template<class A>
  static rclcpp_action::GoalResponse accept(const rclcpp_action::GoalUUID &, std::shared_ptr<const typename A::Goal>)
  {
    return rclcpp_action::GoalResponse::ACCEPT_AND_EXECUTE;
  }
  template<class A>
  static rclcpp_action::CancelResponse cancel(std::shared_ptr<rclcpp_action::ServerGoalHandle<A>>)
  {
    return rclcpp_action::CancelResponse::ACCEPT;
  }

  std::string next(const std::string & key)
  {
    std::lock_guard<std::mutex> lock(mutex);
    goals[key]++;
    auto & list = script[key];
    if (list.empty()) {return "ok";}
    std::string out = list.front();
    list.erase(list.begin());
    return out;
  }

  // Returns false when the goal hung and was canceled. / 멈춘 뒤 취소되면 false.
  template<class H>
  bool hang(const H & h, const std::string & key)
  {
    while (!h->is_canceling() && !stopping) {std::this_thread::sleep_for(10ms);}
    std::lock_guard<std::mutex> lock(mutex);
    canceled[key]++;
    return false;
  }

  void run_nav(std::shared_ptr<rclcpp_action::ServerGoalHandle<Nav>> h)
  {
    const std::string key = h->get_goal()->pose.pose.position.x < 1.5 ? "desk" : "user";
    const std::string outcome = next(key);
    auto result = std::make_shared<Nav::Result>();
    if (outcome == "hang") {
      hang(h, key);
      if (h->is_canceling()) {h->canceled(result);}
      return;
    }
    std::this_thread::sleep_for(20ms);
    if (outcome == "ok") {h->succeed(result);} else {h->abort(result);}
  }

  void run_align(std::shared_ptr<rclcpp_action::ServerGoalHandle<Align>> h)
  {
    const std::string outcome = next("align");
    auto result = std::make_shared<Align::Result>();
    if (outcome == "hang") {
      hang(h, "align");
      if (h->is_canceling()) {h->canceled(result);}
      return;
    }
    std::this_thread::sleep_for(20ms);
    result->success = outcome == "ok";
    result->reason = outcome.rfind("fail:", 0) == 0 ? outcome.substr(5) : "";
    result->residual_json = result->success ? "{\"forward_m\": 0.004}" : "";
    h->succeed(result);
  }

  void run_skill(std::shared_ptr<rclcpp_action::ServerGoalHandle<Skill>> h)
  {
    const auto goal = h->get_goal();
    {
      std::lock_guard<std::mutex> lock(mutex);
      skill_order.push_back(goal->skill);
      if (goal->skill == "pick") {pick_targets.push_back(goal->target_x);}
      colours.push_back(goal->colour);
    }
    const std::string outcome = next(goal->skill);
    auto result = std::make_shared<Skill::Result>();
    if (outcome == "hang") {
      hang(h, goal->skill);
      if (h->is_canceling()) {h->canceled(result);}
      return;
    }
    std::this_thread::sleep_for(20ms);
    result->success = outcome == "ok";
    result->reason = outcome.rfind("fail:", 0) == 0 ? outcome.substr(5) : "";
    if (goal->skill == "detect" && result->success) {
      std::lock_guard<std::mutex> lock(mutex);
      result->target_frame = "base_footprint";
      result->target_x = 0.20 + 0.01 * goals["detect"];   // a new position per detection / 검출마다 다른 위치
      result->target_y = -0.01;
      result->target_z = 0.015;
    }
    result->result_json = result->success ? "{\"skill\": \"" + goal->skill + "\"}" : "";
    h->succeed(result);
  }

  std::string run(std::function<std::string()> poll = []() {return std::string();})
  {
    return jetrover_mission::run_fetch(ctx, options, poll);
  }

  int count(std::map<std::string, int> & m, const std::string & key)
  {
    std::lock_guard<std::mutex> lock(mutex);
    return m[key];
  }

  std::vector<std::string> steps()
  {
    std::vector<std::string> out;
    for (const auto & r : ctx->records()) {out.push_back(r.station + ":" + r.state);}
    return out;
  }

  static inline int counter = 0;
  rclcpp::Node::SharedPtr node;
  std::shared_ptr<MissionContext> ctx;
  rclcpp_action::Server<Nav>::SharedPtr nav_server;
  rclcpp_action::Server<Align>::SharedPtr align_server;
  rclcpp_action::Server<Skill>::SharedPtr skill_server;
  rclcpp::executors::MultiThreadedExecutor executor;
  std::thread spin;
  FetchOptions options;
  std::mutex mutex;
  std::atomic<bool> stopping{false};
  std::map<std::string, std::vector<std::string>> script;
  std::map<std::string, int> goals, canceled;
  std::vector<std::string> skill_order, colours;
  std::vector<double> pick_targets;
};

bool contains(const std::string & s, const std::string & part) {return s.find(part) != std::string::npos;}

}  // namespace

TEST(FetchObject, AllStepsInOrder)
{
  Harness h;
  h.options.colour = "blue";
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  EXPECT_TRUE(contains(out, "\"failed_step\": null")) << out;
  EXPECT_TRUE(contains(out, "\"colour\": \"blue\"")) << out;
  EXPECT_EQ(h.steps(), (std::vector<std::string>{"nav_desk:ok", "align:ok", "detect:ok", "pick:ok", "verify:ok",
    "nav_user:ok", "place:ok"}));
  EXPECT_EQ(h.skill_order, (std::vector<std::string>{"detect", "pick", "verify", "place"}));
  for (const auto & c : h.colours) {EXPECT_EQ(c, "blue");}
  ASSERT_EQ(h.pick_targets.size(), 1u);
  EXPECT_DOUBLE_EQ(h.pick_targets[0], 0.21);     // pick gets the detected position / 검출 위치가 집기로
  EXPECT_TRUE(contains(out, "{\"forward_m\": 0.004}")) << out;
}

TEST(FetchObject, AlignFailureStopsBeforeTheArmMoves)
{
  Harness h;
  h.script = {{"align", {"fail:TAG_NOT_SEEN"}}};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"failed\"")) << out;
  EXPECT_TRUE(contains(out, "\"failed_step\": \"align\"")) << out;
  EXPECT_TRUE(contains(out, "\"reason\": \"TAG_NOT_SEEN\"")) << out;
  EXPECT_TRUE(h.skill_order.empty());            // no detect / pick / 팔 동작 없음
}

TEST(FetchObject, FailedPickRetriesFromDetection)
{
  Harness h;
  h.script = {{"pick", {"fail:plan_failed"}}};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  EXPECT_EQ(h.count(h.goals, "detect"), 2);
  ASSERT_EQ(h.pick_targets.size(), 2u);
  EXPECT_DOUBLE_EQ(h.pick_targets[1], 0.22);     // second pick uses the fresh detection / 새 검출 위치
  EXPECT_TRUE(contains(out, "\"step\": \"pick\", \"state\": \"failed\", \"reason\": \"plan_failed\"")) << out;
}

TEST(FetchObject, VerifyFailingTwiceFailsTheMission)
{
  Harness h;
  h.script = {{"verify", {"fail:still_on_floor", "fail:still_on_floor"}}};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"failed_step\": \"verify\"")) << out;
  EXPECT_TRUE(contains(out, "\"reason\": \"still_on_floor\"")) << out;
  EXPECT_EQ(h.count(h.goals, "user"), 0);        // never drives on without the cube / 큐브 없이 출발하지 않음
}

TEST(FetchObject, UserLegNavigationFailureNamesTheLeg)
{
  Harness h;
  h.script = {{"user", {"fail", "fail"}}};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"failed_step\": \"nav_user\"")) << out;
  EXPECT_TRUE(contains(out, "\"reason\": \"nav2_aborted\"")) << out;
  EXPECT_EQ(h.count(h.goals, "user"), 2);        // one retry / 1회 재시도
  EXPECT_EQ(h.count(h.goals, "place"), 0);
}

TEST(FetchObject, SkillTimeoutCancelsTheGoal)
{
  Harness h;
  h.options.skill_timeout_s = 0.3;
  h.options.pick_attempts = 1;
  h.script = {{"pick", {"hang"}}};
  const auto out = h.run();
  std::this_thread::sleep_for(200ms);
  EXPECT_EQ(h.count(h.canceled, "pick"), 1);
  EXPECT_TRUE(contains(out, "\"reason\": \"pick_timeout\"")) << out;
}

TEST(FetchObject, EmergencyAbortDuringPickCancelsIt)
{
  Harness h;
  h.script = {{"pick", {"hang"}}};
  std::thread trigger([&h]() {
      while (h.count(h.goals, "pick") == 0) {std::this_thread::sleep_for(10ms);}
      std::this_thread::sleep_for(50ms);
      h.ctx->abort_requested = true;
    });
  const auto out = h.run();
  trigger.join();
  std::this_thread::sleep_for(200ms);
  EXPECT_TRUE(contains(out, "\"state\": \"aborted\"")) << out;
  EXPECT_EQ(h.count(h.canceled, "pick"), 1);
  EXPECT_EQ(h.count(h.goals, "verify"), 0);
}

TEST(FetchObject, CancelDuringAlignCancelsIt)
{
  Harness h;
  h.script = {{"align", {"hang"}}};
  std::atomic<bool> sent{false};
  const auto out = h.run([&]() {
      if (!sent && h.count(h.goals, "align") > 0) {
        sent = true;
        return std::string("cancel");
      }
      return std::string();
    });
  std::this_thread::sleep_for(200ms);
  EXPECT_TRUE(contains(out, "\"state\": \"canceled\"")) << out;
  EXPECT_EQ(h.count(h.canceled, "align"), 1);
}

TEST(FetchObject, PauseIsIgnored)
{
  Harness h;
  std::vector<std::string> stages;
  h.ctx->on_stage = [&stages](const std::string & s) {stages.push_back(s);};
  std::atomic<int> polls{0};
  const auto out = h.run([&]() {return ++polls == 3 ? std::string("pause") : std::string();});
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  EXPECT_NE(std::find(stages.begin(), stages.end(), "fetch_pause_unsupported"), stages.end());
  EXPECT_NE(std::find(stages.begin(), stages.end(), "fetch_navigation desk"), stages.end());
  EXPECT_NE(std::find(stages.begin(), stages.end(), "fetch_pick red"), stages.end());
}

TEST(FetchObject, ReportsRunningActionNodes)
{
  Harness h;
  std::vector<std::string> nodes;
  std::mutex m;
  h.ctx->on_node = [&](const std::string & n) {std::lock_guard<std::mutex> lock(m); nodes.push_back(n);};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  // Async action nodes only, in tree order; RecordStep/CheckFetchReady finish in one tick and never RUN.
  // 한글: 비동기 액션 노드만 트리 순서대로. 한 번에 끝나는 노드는 RUNNING이 되지 않는다.
  const std::vector<std::string> want{"NavigateToStation", "AlignToTag", "DetectObject", "PickObject",
    "VerifyGrasp", "NavigateToStation", "PlaceObject"};
  std::vector<std::string> got;
  for (const auto & n : nodes) {
    if (std::find(want.begin(), want.end(), n) != want.end()) {got.push_back(n);}
  }
  EXPECT_EQ(got, want);
}

TEST(FetchObject, NotReadyWithoutSkillServer)
{
  Harness h(false);
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"failed_step\": \"ready\"")) << out;
  EXPECT_TRUE(contains(out, "skill_unavailable")) << out;
  EXPECT_TRUE(h.ctx->records().empty());
}

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  ::testing::InitGoogleTest(&argc, argv);
  const int rc = RUN_ALL_TESTS();
  rclcpp::shutdown();
  return rc;
}
