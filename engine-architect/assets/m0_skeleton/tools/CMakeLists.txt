# Validators are built with the same warning/determinism policy as the engine but do not link it:
# a checker that shares the code under test can share its bugs.
add_executable(verify_image_diff validators/verify_image_diff/main.cpp)
target_include_directories(verify_image_diff PRIVATE validators/verify_image_diff)
target_compile_features(verify_image_diff PRIVATE cxx_std_23)
engine_configure_target(verify_image_diff)
