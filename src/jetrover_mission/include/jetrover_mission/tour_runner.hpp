// Runs the inspection-tour tree with cancel / pause / resume / abort (prd/mission-bt.md B3).
// 한글: 점검 순회 트리 실행(취소·일시정지·재개·비상 중단).
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "jetrover_mission/mission_context.hpp"

namespace jetrover_mission
{

struct TourOptions
{
  std::string tree_file;                 // XML path / 트리 파일
  std::vector<std::string> tour;         // station ids in order / 방문 순서
  int nav_attempts{2};                   // 1 retry / 1회 재시도
  double nav_timeout_s{180.0};
  double inspect_timeout_s{60.0};
  double ready_timeout_s{30.0};
  double tick_period_s{0.05};
};

// poll_command() returns "", "cancel", "pause" or "resume" (non-blocking).
// Returns the MISSION_RESULT JSON object. / 결과 JSON 반환.
std::string run_tour(
  MissionContextPtr ctx, const TourOptions & options, const std::function<std::string()> & poll_command);

// Result JSON from the recorded stations. / 기록으로 결과 JSON 작성.
std::string result_json(
  const std::string & state, const std::string & reason, const std::vector<StationRecord> & records);

}  // namespace jetrover_mission
