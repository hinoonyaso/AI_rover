cmake_minimum_required(VERSION 3.8)
project(jetrover_mission)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()
set(CMAKE_CXX_STANDARD 17)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(rclcpp_action REQUIRED)
find_package(behaviortree_cpp REQUIRED)
find_package(nav2_msgs REQUIRED)
find_package(std_msgs REQUIRED)
find_package(ament_index_cpp REQUIRED)
find_package(jetrover_interfaces REQUIRED)

set(deps rclcpp rclcpp_action behaviortree_cpp nav2_msgs std_msgs ament_index_cpp jetrover_interfaces)

add_library(${PROJECT_NAME}_core SHARED src/mission_nodes.cpp src/tour_runner.cpp src/fetch_nodes.cpp src/fetch_runner.cpp)
target_include_directories(${PROJECT_NAME}_core PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include> $<INSTALL_INTERFACE:include>)
ament_target_dependencies(${PROJECT_NAME}_core ${deps})

add_executable(mission_bt_runner src/mission_bt_runner.cpp)
target_link_libraries(mission_bt_runner ${PROJECT_NAME}_core)
ament_target_dependencies(mission_bt_runner ${deps})

install(TARGETS ${PROJECT_NAME}_core LIBRARY DESTINATION lib ARCHIVE DESTINATION lib RUNTIME DESTINATION bin)
install(TARGETS mission_bt_runner DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY include/ DESTINATION include)
install(DIRECTORY trees DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_inspection_tour test/test_inspection_tour.cpp TIMEOUT 120)
  target_link_libraries(test_inspection_tour ${PROJECT_NAME}_core)
  ament_target_dependencies(test_inspection_tour ${deps})
  target_compile_definitions(test_inspection_tour PRIVATE
    TREE_FILE="${CMAKE_CURRENT_SOURCE_DIR}/trees/inspection_tour.xml")
  ament_add_gtest(test_fetch_object test/test_fetch_object.cpp TIMEOUT 120)
  target_link_libraries(test_fetch_object ${PROJECT_NAME}_core)
  ament_target_dependencies(test_fetch_object ${deps})
  target_compile_definitions(test_fetch_object PRIVATE
    TREE_FILE="${CMAKE_CURRENT_SOURCE_DIR}/trees/fetch_object.xml")
endif()

ament_export_include_directories(include)
ament_export_libraries(${PROJECT_NAME}_core)
ament_export_dependencies(${deps})
ament_package()
