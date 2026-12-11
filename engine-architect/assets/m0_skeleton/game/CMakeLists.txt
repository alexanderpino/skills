# ---- rank 4: the application (headless host / vertical-slice executable) -------------------
add_executable(engine_app src/main.cpp)
target_link_libraries(engine_app PRIVATE engine_world)
engine_configure_target(engine_app)
engine_add_layer(engine_app RANK 4)
