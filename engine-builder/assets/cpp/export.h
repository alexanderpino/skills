/* =============================================================================
 * export.h — symbol visibility and calling convention for the engine's C ABI
 * (blueprint: gameplay-scripting-and-editor §2)
 *
 * COPY TO: engine/platform/include/engine/platform/export.h
 * INCLUDE AS: #include "engine/platform/export.h" (engine_abi.h does; nothing else needs it)
 *
 * The only header allowed to spell _WIN32 / __declspec / visibility attributes (it lives in
 * engine/platform/, where tools/validators/layering_lint.py permits platform conditionals).
 * Valid C11 and C++23: engine_abi.h is compiled as both.
 *   ENGINE_EXPORT   always export (the gameplay module's gameplay_get_api)
 *   ENGINE_API      export while building engine_capi (-DENGINE_CAPI_BUILD), import otherwise
 *   ENGINE_CALL     __cdecl on Windows, empty elsewhere (the managed side uses CallConvCdecl)
 *   ENGINE_NOEXCEPT noexcept under C++, empty in C
 * ============================================================================= */
#ifndef ENGINE_PLATFORM_EXPORT_H
#define ENGINE_PLATFORM_EXPORT_H

#if defined(_WIN32)
#define ENGINE_EXPORT __declspec(dllexport)
#if defined(ENGINE_CAPI_BUILD)
#define ENGINE_API __declspec(dllexport)
#else
#define ENGINE_API __declspec(dllimport)
#endif
#define ENGINE_CALL __cdecl
#elif defined(__GNUC__) || defined(__clang__)
#define ENGINE_EXPORT __attribute__((visibility("default")))
#if defined(ENGINE_CAPI_BUILD)
#define ENGINE_API __attribute__((visibility("default")))
#else
#define ENGINE_API
#endif
#define ENGINE_CALL
#else
#define ENGINE_EXPORT
#define ENGINE_API
#define ENGINE_CALL
#endif

#ifdef __cplusplus
#define ENGINE_NOEXCEPT noexcept
#else
#define ENGINE_NOEXCEPT
#endif

#endif /* ENGINE_PLATFORM_EXPORT_H */
