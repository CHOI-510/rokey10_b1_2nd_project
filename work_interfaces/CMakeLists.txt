cmake_minimum_required(VERSION 3.8)
project(work_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(builtin_interfaces REQUIRED)
find_package(sensor_msgs REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/ToolState.msg"
  "msg/HookState.msg"
  "msg/GraspTarget.msg"
  "msg/JobInfo.msg"
  "msg/ControlStatus.msg"
  "msg/LogEvent.msg"
  "msg/TaskResult.msg"
  "msg/RobotState.msg"
  "msg/PreflightItem.msg"
  "msg/ViewCheck.msg"
  "msg/TextResult.msg"
  "srv/JobCommand.srv"
  "srv/InspectBoard.srv"
  "srv/LocateTools.srv"
  "srv/LocateHang.srv"
  "srv/CaptureImage.srv"
  "srv/ParseCommand.srv"
  "srv/EmergencyStop.srv"
  "srv/JudgeAssembly.srv"
  "srv/LocateHand.srv"
  "srv/LocateHandDepth.srv"
  "srv/CaptureHandFrame.srv"
  "srv/LocatePalmMask.srv"
  "srv/MeasureHandFrame.srv"
  "srv/CheckVision.srv"
  "srv/SelfCheck.srv"
  "srv/RecoverRobot.srv"
  "srv/ReleaseGripper.srv"
  "action/MoveTo.action"
  "action/PickPlace.action"
  "action/HandOff.action"
  DEPENDENCIES builtin_interfaces sensor_msgs
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
