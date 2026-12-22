cmake_minimum_required(VERSION 3.8)
project(jetrover_nav_plugins)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(nav2_mppi_controller REQUIRED)
find_package(nav2_core REQUIRED)
find_package(pluginlib REQUIRED)
find_package(rclcpp_lifecycle REQUIRED)
find_package(xtensor REQUIRED)

# Same flags as nav2_mppi_controller (xtensor). / nav2_mppi_controller와 같은 최적화 옵션
add_compile_options(-O3 -fno-math-errno -fno-signed-zeros)

# Build xtensor exactly like the installed nav2_mppi_controller: it uses XTENSOR_USE_XSIMD, so its
# xt::xtensor<float, 1> is a uvector with xsimd::aligned_allocator<float, N> (N = 16 on the Jetson, 32 on the
# amd64 host built for AVX). Without this the critic saw a std::allocator xtensor, a different type behind the same
# name: the amd64 controller_server segfaulted on the first goal (2026-12-22, troubleshooting/080); arm64 only worked
# by luck. N is read from the installed library's symbols.
# 한글: 설치된 nav2_mppi_controller와 같은 xtensor 설정으로 빌드한다(XTENSOR_USE_XSIMD + 같은 정렬 N). 안 그러면
#       같은 이름의 다른 자료형이 되어 호스트(amd64)에서 첫 목표에 segfault가 났다. N은 라이브러리 심볼에서 읽는다.
find_library(NAV2_MPPI_CRITICS_LIB mppi_critics
  HINTS "${nav2_mppi_controller_DIR}/../../../lib" /opt/ros/$ENV{ROS_DISTRO}/lib)
find_program(NM_PROGRAM nm)
set(MPPI_XTENSOR_ALIGNMENT "")
if(NAV2_MPPI_CRITICS_LIB AND NM_PROGRAM)
  set(_pick "grep -m1 -o 'aligned_allocator<float, [0-9]*' | grep -o '[0-9]*$' | head -n1")
  execute_process(
    COMMAND sh -c "'${NM_PROGRAM}' -DC '${NAV2_MPPI_CRITICS_LIB}' | ${_pick}"
    OUTPUT_VARIABLE MPPI_XTENSOR_ALIGNMENT OUTPUT_STRIP_TRAILING_WHITESPACE)
endif()
if(MPPI_XTENSOR_ALIGNMENT)
  message(STATUS "nav2_mppi_controller xtensor: xsimd, alignment ${MPPI_XTENSOR_ALIGNMENT}")
  add_compile_definitions(XTENSOR_USE_XSIMD XTENSOR_DEFAULT_ALIGNMENT=${MPPI_XTENSOR_ALIGNMENT})
else()
  message(WARNING "could not read the xtensor alignment of ${NAV2_MPPI_CRITICS_LIB}; "
    "the critic may not match nav2_mppi_controller (see troubleshooting/080)")
endif()

add_library(lateral_ratio_critic SHARED src/lateral_ratio_critic.cpp)
target_include_directories(lateral_ratio_critic PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
target_compile_features(lateral_ratio_critic PUBLIC cxx_std_17)
ament_target_dependencies(lateral_ratio_critic nav2_mppi_controller nav2_core pluginlib rclcpp_lifecycle xtensor)

# MPPI looks critics up through the nav2_mppi_controller class loader.
# 한글: MPPI는 nav2_mppi_controller 이름으로 critic 플러그인을 찾는다.
pluginlib_export_plugin_description_file(nav2_mppi_controller critics.xml)

install(TARGETS lateral_ratio_critic
  ARCHIVE DESTINATION lib LIBRARY DESTINATION lib RUNTIME DESTINATION bin)
install(DIRECTORY include/ DESTINATION include)
install(FILES critics.xml DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  set(ament_cmake_copyright_FOUND TRUE)
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_lateral_ratio test/test_lateral_ratio.cpp)
  target_include_directories(test_lateral_ratio PRIVATE include)
  ament_target_dependencies(test_lateral_ratio xtensor)
endif()

ament_export_include_directories(include)
ament_export_libraries(lateral_ratio_critic)
ament_package()
