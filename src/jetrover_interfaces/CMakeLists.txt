cmake_minimum_required(VERSION 3.8)
project(jetrover_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "action/Grasp.action"
  "action/AlignToTag.action"
  "action/FetchSkill.action"
  "action/InspectStation.action"
  "srv/Release.srv"
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  set(ament_cmake_copyright_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
