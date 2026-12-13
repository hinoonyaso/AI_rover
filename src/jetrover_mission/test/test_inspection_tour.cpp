// Scenario tests of the inspection tour against fake Nav2 / inspection action servers (prd/mission-bt.md B2·B3).
// 한글: 가짜 Nav2·점검 액션 서버 상대 점검 순회 시나리오 시험.
#include <gtest/gtest.h>

#include <atomic>
#include <chrono>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <jetrover_interfaces/action/inspect_station.hpp>
#include <nav2_msgs/action/navigate_to_pose.hpp>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp_action/rclcpp_action.hpp>

#include "jetrover_mission/tour_runner.hpp"

using namespace std::chrono_literals;
using Nav = nav2_msgs::action::NavigateToPose;
using Inspect = jetrover_interfaces::action::InspectStation;
using jetrover_mission::MissionContext;
using jetrover_mission::TourOptions;

namespace
{

// Outcome scripts: per station a list of outcomes for successive goals ("ok", "fail", "hang").
// Inspect: per station a list of result states ("normal", "unknown", "unavailable", "hang").
// 한글: 지점별 결과 순서("ok"/"fail"/"hang"), 점검은 판정 상태 순서.
class Harness
{
public:
  explicit Harness(bool with_inspect = true)
  {
    node = std::make_shared<rclcpp::Node>("tour_test_" + std::to_string(counter++));
    ctx = std::make_shared<MissionContext>(node);
    ctx->nav_action = "test_nav_" + std::to_string(counter);
    ctx->inspect_action = "test_inspect_" + std::to_string(counter);
    ctx->stations = {{"a", {1.0, 0.0, 0.0}}, {"b", {2.0, 0.0, 0.0}}, {"c", {3.0, 0.0, 0.0}}};
    nav_server = rclcpp_action::create_server<Nav>(
      node, ctx->nav_action,
      [](auto, auto) {return rclcpp_action::GoalResponse::ACCEPT_AND_EXECUTE;},
      [](auto) {return rclcpp_action::CancelResponse::ACCEPT;},
      [this](std::shared_ptr<rclcpp_action::ServerGoalHandle<Nav>> h) {
        std::thread([this, h]() {run_nav(h);}).detach();
      });
    if (with_inspect) {
      inspect_server = rclcpp_action::create_server<Inspect>(
        node, ctx->inspect_action,
        [](auto, auto) {return rclcpp_action::GoalResponse::ACCEPT_AND_EXECUTE;},
        [](auto) {return rclcpp_action::CancelResponse::ACCEPT;},
        [this](std::shared_ptr<rclcpp_action::ServerGoalHandle<Inspect>> h) {
          std::thread([this, h]() {run_inspect(h);}).detach();
        });
    }
    executor.add_node(node);
    spin = std::thread([this]() {executor.spin();});
    options.tree_file = TREE_FILE;
    options.tour = {"a", "b", "c"};
    options.nav_timeout_s = 2.0;
    options.inspect_timeout_s = 2.0;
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

  std::string station_of_x(double x) {return x < 1.5 ? "a" : x < 2.5 ? "b" : "c";}

  std::string next(std::map<std::string, std::vector<std::string>> & script, const std::string & id,
    const std::string & fallback)
  {
    std::lock_guard<std::mutex> lock(mutex);
    auto & list = script[id];
    if (list.empty()) {return fallback;}
    std::string out = list.front();
    list.erase(list.begin());
    return out;
  }

  void run_nav(std::shared_ptr<rclcpp_action::ServerGoalHandle<Nav>> h)
  {
    const std::string id = station_of_x(h->get_goal()->pose.pose.position.x);
    {
      std::lock_guard<std::mutex> lock(mutex);
      nav_goals[id]++;
      nav_bts.push_back(h->get_goal()->behavior_tree);
    }
    const std::string outcome = next(nav_script, id, "ok");
    auto result = std::make_shared<Nav::Result>();
    if (outcome == "hang") {
      while (!h->is_canceling() && !stopping) {std::this_thread::sleep_for(10ms);}
      std::lock_guard<std::mutex> lock(mutex);
      nav_canceled[id]++;
      if (h->is_canceling()) {h->canceled(result);}
      return;
    }
    std::this_thread::sleep_for(30ms);
    if (outcome == "ok") {h->succeed(result);} else {h->abort(result);}
  }

  void run_inspect(std::shared_ptr<rclcpp_action::ServerGoalHandle<Inspect>> h)
  {
    const std::string id = h->get_goal()->station_id;
    const std::string state = next(inspect_script, id, "normal");
    auto result = std::make_shared<Inspect::Result>();
    if (state == "hang") {
      while (!h->is_canceling() && !stopping) {std::this_thread::sleep_for(10ms);}
      std::lock_guard<std::mutex> lock(mutex);
      inspect_canceled[id]++;
      if (h->is_canceling()) {h->canceled(result);}
      return;
    }
    std::this_thread::sleep_for(30ms);
    result->state = state;
    result->reason = state == "unknown" ? "insufficient_readings" : "";
    result->inspection_json = "{\"kind\": \"" + id + "\", \"state\": \"" + state + "\"}";
    h->succeed(result);
  }

  std::string run(std::function<std::string()> poll = []() {return std::string();})
  {
    return jetrover_mission::run_tour(ctx, options, poll);
  }

  int count(std::map<std::string, int> & m, const std::string & id)
  {
    std::lock_guard<std::mutex> lock(mutex);
    return m[id];
  }

  static inline int counter = 0;
  rclcpp::Node::SharedPtr node;
  std::shared_ptr<MissionContext> ctx;
  rclcpp_action::Server<Nav>::SharedPtr nav_server;
  rclcpp_action::Server<Inspect>::SharedPtr inspect_server;
  rclcpp::executors::MultiThreadedExecutor executor;
  std::thread spin;
  TourOptions options;
  std::mutex mutex;
  std::atomic<bool> stopping{false};
  std::map<std::string, std::vector<std::string>> nav_script, inspect_script;
  std::map<std::string, int> nav_goals, nav_canceled, inspect_canceled;
  std::vector<std::string> nav_bts;
};

bool contains(const std::string & s, const std::string & part) {return s.find(part) != std::string::npos;}

}  // namespace

TEST(InspectionTour, AllStationsJudged)
{
  Harness h;
  h.inspect_script = {{"a", {"normal"}}, {"b", {"abnormal"}}, {"c", {"unknown"}}};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  EXPECT_TRUE(contains(out, "\"judged\": 3, \"failed\": 0")) << out;
  const auto records = h.ctx->records();
  ASSERT_EQ(records.size(), 3u);
  EXPECT_EQ(records[0].state, "normal");
  EXPECT_EQ(records[1].state, "abnormal");
  EXPECT_EQ(records[2].state, "unknown");          // not confirmed is recorded, never as normal / 확인 불가 기록
  EXPECT_TRUE(contains(out, "{\"kind\": \"a\", \"state\": \"normal\"}")) << out;
}

TEST(InspectionTour, StationGoalsCarryTheConfiguredBehaviorTree)
{
  // 9.7 (2026-12-13): the Gazebo session passes the precise-arrival BT; every station goal carries it.
  // 한글: 지점 목표마다 설정한 BT(정밀 도착)가 실린다. 기본은 빈 값(Nav2 기본 BT).
  Harness h;
  h.ctx->nav_bt = "/tmp/precise.xml";
  h.run();
  ASSERT_EQ(h.nav_bts.size(), 3u);
  for (const auto & bt : h.nav_bts) {EXPECT_EQ(bt, "/tmp/precise.xml");}
  Harness d;
  d.run();
  ASSERT_FALSE(d.nav_bts.empty());
  EXPECT_EQ(d.nav_bts[0], "");
}

TEST(InspectionTour, NavigationFailureRetriedOnceThenRecordedAndTourContinues)
{
  Harness h;
  h.nav_script = {{"b", {"fail", "fail"}}};
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  EXPECT_EQ(h.count(h.nav_goals, "b"), 2);          // one retry / 1회 재시도
  const auto records = h.ctx->records();
  ASSERT_EQ(records.size(), 3u);
  EXPECT_EQ(records[1].station, "b");
  EXPECT_EQ(records[1].state, "failed");
  EXPECT_EQ(records[1].reason, "nav2_aborted");
  EXPECT_EQ(records[2].state, "normal");           // c still inspected / 다음 지점 계속
}

TEST(InspectionTour, NavigationRetrySucceeds)
{
  Harness h;
  h.nav_script = {{"a", {"fail", "ok"}}};
  h.run();
  EXPECT_EQ(h.count(h.nav_goals, "a"), 2);
  EXPECT_EQ(h.ctx->records()[0].state, "normal");
}

TEST(InspectionTour, NavigationTimeoutCancelsGoal)
{
  Harness h;
  h.options.nav_timeout_s = 0.3;
  h.options.nav_attempts = 1;
  h.nav_script = {{"a", {"hang"}}};
  h.run();
  std::this_thread::sleep_for(200ms);
  EXPECT_EQ(h.count(h.nav_canceled, "a"), 1);       // Nav2 goal canceled on timeout / 시간 초과 시 목표 취소
  EXPECT_EQ(h.ctx->records()[0].state, "failed");
  EXPECT_EQ(h.ctx->records()[0].reason, "nav2_timeout");
  EXPECT_EQ(h.ctx->records()[1].state, "normal");
}

TEST(InspectionTour, InspectionUnavailableIsAFailure)
{
  Harness h;
  h.inspect_script = {{"b", {"unavailable"}}, {"c", {"observed"}}};
  h.run();
  const auto records = h.ctx->records();
  ASSERT_EQ(records.size(), 3u);
  EXPECT_EQ(records[1].state, "failed");
  EXPECT_EQ(records[1].reason, "inspection_unavailable");
  EXPECT_EQ(records[2].state, "observed");          // stack light colours are a result / 경광등 관측은 결과
}

TEST(InspectionTour, CancelStopsImmediatelyAndCancelsActiveGoal)
{
  Harness h;
  h.inspect_script = {{"a", {"hang"}}};
  const auto start = std::chrono::steady_clock::now();
  const auto out = h.run([&]() {
        return std::chrono::steady_clock::now() - start > 300ms ? std::string("cancel") : std::string();
      });
  EXPECT_TRUE(contains(out, "\"state\": \"canceled\"")) << out;
  EXPECT_LT(std::chrono::steady_clock::now() - start, 1s);
  std::this_thread::sleep_for(200ms);
  EXPECT_EQ(h.count(h.inspect_canceled, "a"), 1);
  EXPECT_TRUE(h.ctx->records().empty());
}

TEST(InspectionTour, EmergencyAbortStopsAndCancelsNavigation)
{
  Harness h;
  h.nav_script = {{"b", {"hang"}}};
  std::thread trigger([&]() {
      while (h.ctx->records().size() < 1) {std::this_thread::sleep_for(5ms);}
      std::this_thread::sleep_for(100ms);
      h.ctx->abort_requested = true;
    });
  const auto out = h.run();
  trigger.join();
  EXPECT_TRUE(contains(out, "\"state\": \"aborted\"")) << out;
  std::this_thread::sleep_for(200ms);
  EXPECT_EQ(h.count(h.nav_canceled, "b"), 1);
  EXPECT_EQ(h.ctx->records().size(), 1u);         // only a recorded / a만 기록
}

TEST(InspectionTour, PauseResumeRedoesTheInterruptedStation)
{
  Harness h;
  h.nav_script = {{"b", {"hang", "ok"}}};
  int phase = 0;
  auto paused_at = std::chrono::steady_clock::now();
  const auto out = h.run([&]() -> std::string {
        if (phase == 0 && h.ctx->records().size() == 1 && h.count(h.nav_goals, "b") == 1) {
          phase = 1;
          paused_at = std::chrono::steady_clock::now();
          return "pause";
        }
        if (phase == 1 && std::chrono::steady_clock::now() - paused_at > 200ms) {
          phase = 2;
          return "resume";
        }
        return "";
      });
  EXPECT_TRUE(contains(out, "\"state\": \"succeeded\"")) << out;
  EXPECT_EQ(h.count(h.nav_goals, "b"), 2);
  EXPECT_EQ(h.count(h.nav_canceled, "b"), 1);       // the paused goal was canceled / 일시정지한 목표 취소
  EXPECT_EQ(h.ctx->records().size(), 3u);
}

TEST(InspectionTour, NotReadyWithoutInspectionServer)
{
  Harness h(false);
  const auto out = h.run();
  EXPECT_TRUE(contains(out, "\"state\": \"failed\"")) << out;
  EXPECT_TRUE(contains(out, "inspection_unavailable")) << out;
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
