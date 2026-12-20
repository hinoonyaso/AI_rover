// Runs the FetchObject tree with cancel / abort (prd/fetch-object.md F1). 한글: FetchObject 트리 실행(취소·비상 중단).
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "jetrover_mission/mission_context.hpp"

namespace jetrover_mission
{

struct FetchOptions
{
  std::string tree_file;            // XML path / 트리 파일
  std::string desk{"desk"};         // station id of the desk approach / 작업대 접근 지점
  std::string user{"user"};         // station id of the drop-off point / 내려놓을 지점
  std::string place{"workstation"};  // tag place id for AlignToTag / 태그 장소
  std::string colour{"red"};
  int nav_attempts{2};
  int pick_attempts{2};
  double nav_timeout_s{180.0};
  double align_timeout_s{240.0};
  double skill_timeout_s{120.0};
  double ready_timeout_s{30.0};
  double tick_period_s{0.05};
};

// poll_command() returns "", "cancel", "pause" or "resume" (non-blocking). Pause is not supported for
// FetchObject (an arm holding a cube cannot be resumed safely from a rebuilt tree): it is ignored and
// reported as a stage line. Returns the MISSION_RESULT JSON object.
// 한글: 일시정지는 지원하지 않는다(큐브를 든 팔을 새 트리로 이어갈 수 없음) — 무시하고 단계 줄로 알린다.
std::string run_fetch(
  MissionContextPtr ctx, const FetchOptions & options, const std::function<std::string()> & poll_command);

// Result JSON: {"state", "reason", "failed_step", "colour", "steps": [{"step", "state", "reason", "result"}]}.
std::string fetch_result_json(
  const std::string & state, const std::string & reason, const std::string & failed_step,
  const std::string & colour, const std::vector<StationRecord> & steps);

}  // namespace jetrover_mission
