cmake_minimum_required(VERSION 3.8)
project(jetrover_diagnostics)

find_package(ament_cmake REQUIRED)

install(DIRECTORY launch config DESTINATION share/${PROJECT_NAME})
install(PROGRAMS scripts/system_diagnostics.py DESTINATION lib/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_system_diagnostics test/test_system_diagnostics.py)
endif()

ament_package()
