// Deliberately trips FATAL_ASSERT. tests/integration/run_expect_abort.cmake runs this and passes
// only if the process dies (non-zero/abort) AND printed the assert message: proof that the
// fatal tier cannot be silently compiled out or turned into a log line.
#include <engine/core/assert.h>

int main(int argc, char** /*argv*/) {
  FATAL_ASSERT(argc < 0, "fatal-probe: unrecoverable state detected");
  return 0;  // reaching here means FATAL_ASSERT did not abort
}
