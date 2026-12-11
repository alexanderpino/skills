#pragma once
// Process-level debug primitives used by the assertion tiers in engine/core/assert.h.

namespace engine::pal {

// Traps into an attached debugger. Without a debugger the process terminates with SIGTRAP (POSIX)
// or a breakpoint exception (Windows): a dev assert that fires is a bug, not a log line.
void debug_break() noexcept;

// Writes `message` (may be null) to stderr, flushes, and aborts. Never returns, never allocates,
// so it is safe to call from an out-of-memory path or from inside operator new.
[[noreturn]] void fatal_abort(const char* message) noexcept;

// Unbuffered best-effort write to stderr without allocation.
void write_stderr(const char* message) noexcept;

}  // namespace engine::pal
