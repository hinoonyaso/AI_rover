// mission_bt_runner: run the inspection tour (prd/mission-bt.md B3). 한글: 점검 순회 실행 프로그램.
//
//   ros2 run jetrover_mission mission_bt_runner --station gauge_t=1.0,1.45,1.5708 --station valve_t=...
//        [--tour gauge_t;valve_t] [--tree FILE] [--nav-bt NavigateToPose.behavior_tree] [--nav-timeout 180] [--inspect-timeout 60] [--nav-attempts 2]
//
// stdin lines: cancel | pause | resume (the managed-session protocol); EOF = cancel. /mission/abort (Bool true)
// = emergency abort. Prints MISSION_STAGE lines and one final "MISSION_RESULT {json}" line.
// 한글: 표준 입력 cancel/pause/resume(관리 세션 규약, EOF는 취소), /mission/abort = 비상 중단.
#include <atomic>
#include <cstdio>
#include <deque>
#include <poll.h>
#include <unistd.h>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>

#include <ament_index_cpp/get_package_share_directory.hpp>
#include <rclcpp/rclcpp.hpp>
#include <std_msgs/msg/bool.hpp>

#include "jetrover_mission/tour_runner.hpp"

using jetrover_mission::MissionContext;
using jetrover_mission::StationPose;
using jetrover_mission::TourOptions;

namespace
{

bool parse_station(const std::string & arg, std::string & id, StationPose & pose)
{
  const auto eq = arg.find('=');
  if (eq == std::string::npos) {
    return false;
  }
  id = arg.substr(0, eq);
  return std::sscanf(arg.c_str() + eq + 1, "%lf,%lf,%lf", &pose.x, &pose.y, &pose.yaw) == 3 && !id.empty();
}

std::vector<std::string> split(const std::string & s, char sep)
{
  std::vector<std::string> out;
  std::string cur;
  for (char c : s) {
    if (c == sep) {
      if (!cur.empty()) {out.push_back(cur);}
      cur.clear();
    } else {
      cur += c;
    }
  }
  if (!cur.empty()) {out.push_back(cur);}
  return out;
}

}  // namespace

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("mission_bt_runner");
  auto ctx = std::make_shared<MissionContext>(node);
  TourOptions options;
  options.tree_file = ament_index_cpp::get_package_share_directory("jetrover_mission") + "/trees/inspection_tour.xml";
  std::string tour_arg;
  const auto args = rclcpp::remove_ros_arguments(argc, argv);
  for (size_t i = 1; i < args.size(); ++i) {
    const std::string a = args[i];
    const bool has_value = i + 1 < args.size();
    if (a == "--station" && has_value) {
      std::string id;
      StationPose pose;
      if (!parse_station(args[++i], id, pose)) {
        std::cerr << "bad --station " << args[i] << std::endl;
        return 2;
      }
      ctx->stations[id] = pose;
      if (tour_arg.empty()) {options.tour.push_back(id);}
    } else if (a == "--tour" && has_value) {
      tour_arg = args[++i];
    } else if (a == "--nav-bt" && has_value) {
      ctx->nav_bt = args[++i];
    } else if (a == "--tree" && has_value) {
      options.tree_file = args[++i];
    } else if (a == "--nav-timeout" && has_value) {
      options.nav_timeout_s = std::stod(args[++i]);
    } else if (a == "--inspect-timeout" && has_value) {
      options.inspect_timeout_s = std::stod(args[++i]);
    } else if (a == "--nav-attempts" && has_value) {
      options.nav_attempts = std::stoi(args[++i]);
    } else if (a == "--ready-timeout" && has_value) {
      options.ready_timeout_s = std::stod(args[++i]);
    } else {
      std::cerr << "unknown argument " << a << std::endl;
      return 2;
    }
  }
  if (!tour_arg.empty()) {
    options.tour = split(tour_arg, ';');
  }
  if (options.tour.empty()) {
    std::cerr << "no stations / 지점 없음" << std::endl;
    return 2;
  }
  ctx->on_stage = [](const std::string & stage) {
      std::cout << "MISSION_STAGE " << stage << std::endl;
    };
  auto abort_sub = node->create_subscription<std_msgs::msg::Bool>(
    "/mission/abort", 10, [ctx](const std_msgs::msg::Bool & msg) {
      if (msg.data) {ctx->abort_requested = true;}
    });

  rclcpp::executors::MultiThreadedExecutor executor;
  executor.add_node(node);
  std::thread spin([&executor]() {executor.spin();});

  // stdin reader thread; EOF counts as cancel (the session closed). It polls fd 0 instead of a blocking
  // std::getline: a thread blocked in std::cin held the stdio lock and exit() deadlocked on it after the
  // result was printed (host tour 2026-12-07). / 표준 입력(EOF = 취소). 막히는 getline 대신 poll —
  // cin에서 막힌 스레드가 stdio 잠금을 쥐어 결과 출력 후 종료가 멈췄다.
  std::mutex mutex;
  std::deque<std::string> commands;
  std::atomic<bool> stop_reader{false};
  std::thread reader([&]() {
      std::string pending;
      char buf[256];
      while (!stop_reader) {
        pollfd pfd{STDIN_FILENO, POLLIN, 0};
        if (::poll(&pfd, 1, 100) <= 0) {continue;}
        const ssize_t n = ::read(STDIN_FILENO, buf, sizeof(buf));
        std::lock_guard<std::mutex> lock(mutex);
        if (n <= 0) {
          commands.push_back("cancel");
          return;
        }
        pending.append(buf, static_cast<size_t>(n));
        for (size_t nl; (nl = pending.find('\n')) != std::string::npos; pending.erase(0, nl + 1)) {
          commands.push_back(pending.substr(0, nl));
        }
      }
    });
  auto poll = [&]() -> std::string {
      std::lock_guard<std::mutex> lock(mutex);
      if (commands.empty()) {return "";}
      std::string c = commands.front();
      commands.pop_front();
      return c;
    };

  std::string result;
  try {
    result = jetrover_mission::run_tour(ctx, options, poll);
  } catch (const std::exception & e) {
    result = jetrover_mission::result_json(
      "failed", std::string("bt_error: ") + e.what(), ctx->records());
  }
  std::cout << "MISSION_RESULT " << result << std::endl;
  stop_reader = true;
  reader.join();
  executor.cancel();
  spin.join();
  rclcpp::shutdown();
  return 0;
}
