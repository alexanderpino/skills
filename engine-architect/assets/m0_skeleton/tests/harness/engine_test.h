#pragma once
// Zero-dependency test harness (M0 must build hermetically; GoogleTest/Catch2 can replace this at
// a later milestone without touching test bodies much).
//
//   TEST_CASE("unit/allocator/basic") { CHECK(x); CHECK_EQ(a, b); REQUIRE(p != nullptr); }
//
// Test names start with a label prefix (unit/, degenerate/, integration/, replay/, image/, threading/). CMake
// registers one CTest entry per (executable, prefix) with the matching CTest LABEL, so
// `ctest -L degenerate` runs exactly the degenerate-input cases.
// CLI: <exe> [--prefix P] [--filter SUBSTR] [--list]. Exit 0 only if >= 1 test ran and none failed.
// REQUIRE stops the current test case (returns from it); CHECK records and continues.

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

namespace engine_test {

using TestFn = void (*)();

struct TestCase {
  const char* name;
  TestFn fn;
};

inline std::vector<TestCase>& registry() {
  static std::vector<TestCase> tests;
  return tests;
}

struct State {
  int failures_in_case = 0;
  int total_checks = 0;
};

inline State& state() {
  static State s;
  return s;
}

struct Registrar {
  Registrar(const char* name, TestFn fn) { registry().push_back(TestCase{name, fn}); }
};

inline void report_failure(const char* file, int line, const char* expr, const std::string& detail) {
  ++state().failures_in_case;
  std::fprintf(stderr, "  %s:%d: CHECK failed: %s%s%s\n", file, line, expr, detail.empty() ? "" : " -- ",
               detail.c_str());
}

template <class T>
std::string describe(const T& v) {
  if constexpr (std::is_same_v<T, bool>) {
    return v ? "true" : "false";
  } else if constexpr (std::is_enum_v<T>) {
    return std::to_string(static_cast<long long>(static_cast<std::underlying_type_t<T>>(v)));
  } else if constexpr (std::is_integral_v<T> && std::is_signed_v<T>) {
    return std::to_string(static_cast<long long>(v));
  } else if constexpr (std::is_integral_v<T>) {
    return std::to_string(static_cast<unsigned long long>(v));
  } else if constexpr (std::is_floating_point_v<T>) {
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%.9g", static_cast<double>(v));
    return buf;
  } else if constexpr (std::is_convertible_v<const T&, std::string_view>) {
    return std::string(std::string_view(v));
  } else if constexpr (std::is_pointer_v<T>) {
    return v == nullptr ? "nullptr" : "non-null pointer";
  } else {
    return "<value>";
  }
}

template <class A, class B>
bool check_eq(const A& a, const B& b, const char* file, int line, const char* ea, const char* eb) {
  ++state().total_checks;
  bool equal = false;
  if constexpr (std::is_integral_v<A> && std::is_integral_v<B>) {
    equal = std::cmp_equal(a, b);  // no signed/unsigned surprises in test comparisons
  } else {
    equal = (a == b);
  }
  if (!equal) {
    report_failure(file, line, (std::string(ea) + " == " + eb).c_str(), describe(a) + " vs " + describe(b));
  }
  return equal;
}

inline int run_all(int argc, char** argv) {
  std::string_view prefix;
  std::string_view filter;
  bool list = false;
  for (int i = 1; i < argc; ++i) {
    const std::string_view a = argv[i];
    if (a == "--prefix" && i + 1 < argc) {
      prefix = argv[++i];
    } else if (a == "--filter" && i + 1 < argc) {
      filter = argv[++i];
    } else if (a == "--list") {
      list = true;
    } else {
      std::fprintf(stderr, "usage: %s [--prefix P] [--filter SUBSTR] [--list]\n", argv[0]);
      return 2;
    }
  }
  int ran = 0;
  int failed = 0;
  for (const TestCase& t : registry()) {
    const std::string_view name = t.name;
    if (!name.starts_with(prefix) || (!filter.empty() && name.find(filter) == std::string_view::npos)) {
      continue;
    }
    if (list) {
      std::printf("%s\n", t.name);
      ++ran;
      continue;
    }
    state().failures_in_case = 0;
    std::printf("[ RUN  ] %s\n", t.name);
    std::fflush(stdout);
    t.fn();
    ++ran;
    if (state().failures_in_case > 0) {
      ++failed;
      std::printf("[ FAIL ] %s\n", t.name);
    } else {
      std::printf("[  OK  ] %s\n", t.name);
    }
  }
  if (list) {
    return 0;
  }
  std::printf("%d test case(s), %d failed, %d check(s)\n", ran, failed, state().total_checks);
  if (ran == 0) {
    std::fprintf(stderr, "no test matched prefix '%.*s' filter '%.*s': an empty selection is a failure\n",
                 static_cast<int>(prefix.size()), prefix.data(), static_cast<int>(filter.size()), filter.data());
    return 1;
  }
  return failed == 0 ? 0 : 1;
}

}  // namespace engine_test

#define ENGINE_TEST_CONCAT_IMPL(a, b) a##b
#define ENGINE_TEST_CONCAT(a, b) ENGINE_TEST_CONCAT_IMPL(a, b)

#define TEST_CASE_IMPL(name, fn)                                       \
  static void fn();                                                    \
  static const ::engine_test::Registrar ENGINE_TEST_CONCAT(fn, _reg){name, &(fn)}; \
  static void fn()
#define TEST_CASE(name) TEST_CASE_IMPL(name, ENGINE_TEST_CONCAT(engine_test_case_, __LINE__))

// Variadic so braced initialisers with commas (Rgba8{1, 2, 3, 4}) need no extra parentheses.
#define CHECK(...)                                                                   \
  do {                                                                               \
    ++::engine_test::state().total_checks;                                           \
    if (!(__VA_ARGS__)) {                                                            \
      ::engine_test::report_failure(__FILE__, __LINE__, #__VA_ARGS__, std::string()); \
    }                                                                                \
  } while (false)

#define CHECK_EQ(a, b) (void)::engine_test::check_eq((a), (b), __FILE__, __LINE__, #a, #b)

#define REQUIRE(...)                                                                                  \
  do {                                                                                                \
    ++::engine_test::state().total_checks;                                                            \
    if (!(__VA_ARGS__)) {                                                                             \
      ::engine_test::report_failure(__FILE__, __LINE__, #__VA_ARGS__, "(REQUIRE: test case stopped)"); \
      return;                                                                                         \
    }                                                                                                 \
  } while (false)

// Provide main() in exactly one translation unit per test executable.
#define ENGINE_TEST_MAIN() \
  int main(int argc, char** argv) { return ::engine_test::run_all(argc, argv); }
