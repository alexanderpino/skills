#pragma once
// Token pasting helpers for scope macros (HOT_PATH_SCOPE, PROFILE_SCOPE) that need a unique
// variable name per line.

#define ENGINE_CONCAT_IMPL(a, b) a##b
#define ENGINE_CONCAT(a, b) ENGINE_CONCAT_IMPL(a, b)

// Every build-configuration switch must be defined to 0 or 1 by engine_config (CMake). A missing
// definition would silently read as 0 inside #if, so fail loudly instead.
#if !defined(ENGINE_CONFIG_DEV) || !defined(ENGINE_HOT_PATH_GUARD) || !defined(ENGINE_PROFILE) || \
    !defined(ENGINE_LARGE_WORLD) || !defined(ENGINE_TRACY)
#error "engine configuration macros missing: link the engine_config INTERFACE target"
#endif
