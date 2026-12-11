// =============================================================================
// expected_shim.h — stand-alone engine::expected for compiling the templates OUTSIDE an engine repo
//
// DO NOT COPY into the target repo. Inside an engine repo the templates include
// <engine/platform/expected.h> (shipped by engine-architect's M0 skeleton), which is the real, tested
// polyfill. This header exists only so the templates in this folder compile stand-alone on a host whose
// standard library lacks std::expected: libstdc++ 13 gates <expected> on __cpp_concepts >= 202002L,
// which Clang reports only from version 19, so Clang 18 + libstdc++ 13 has no std::expected.
//
// Selection order (each template repeats it in its ENGINE_TEMPLATE_EXPECTED_SHIM block):
//   1. <engine/platform/expected.h>   engine repo: always wins
//   2. std::expected                  __cpp_lib_expected >= 202211L
//   3. this file                      minimal subset below
//
// Subset: expected<T, E>, expected<void, E>, unexpected<E> + deduction guide, has_value, operator bool,
// operator*, operator->, value() (aborts on error: engine code does not throw), error(). No monadic ops.
// =============================================================================
#ifndef ENGINE_TEMPLATE_EXPECTED_SHIM_H
#define ENGINE_TEMPLATE_EXPECTED_SHIM_H

#include <cstdlib>
#include <optional>
#include <type_traits>
#include <utility>
#include <variant>

namespace engine {

template <class E>
class unexpected {
 public:
  constexpr explicit unexpected(const E& e) : error_(e) {}
  constexpr explicit unexpected(E&& e) : error_(std::move(e)) {}
  [[nodiscard]] constexpr const E& error() const& noexcept { return error_; }
  [[nodiscard]] constexpr E& error() & noexcept { return error_; }
  [[nodiscard]] constexpr E&& error() && noexcept { return std::move(error_); }

 private:
  E error_;
};
template <class E>
unexpected(E) -> unexpected<E>;

template <class T, class E>
class expected {
  static_assert(!std::is_reference_v<T> && !std::is_same_v<std::remove_cv_t<T>, std::in_place_t>);

 public:
  using value_type = T;
  using error_type = E;

  constexpr expected() requires std::is_default_constructible_v<T> : v_(std::in_place_index<0>) {}
  template <class U = T>
    requires(std::is_constructible_v<T, U&&> && !std::is_same_v<std::remove_cvref_t<U>, expected>)
  constexpr expected(U&& value) : v_(std::in_place_index<0>, std::forward<U>(value)) {}  // NOLINT(google-explicit-constructor)
  template <class G>
  constexpr expected(const unexpected<G>& u) : v_(std::in_place_index<1>, u.error()) {}  // NOLINT(google-explicit-constructor)
  template <class G>
  constexpr expected(unexpected<G>&& u) : v_(std::in_place_index<1>, std::move(u).error()) {}  // NOLINT(google-explicit-constructor)

  [[nodiscard]] constexpr bool has_value() const noexcept { return v_.index() == 0; }
  constexpr explicit operator bool() const noexcept { return has_value(); }

  [[nodiscard]] constexpr T& operator*() & noexcept { return *std::get_if<0>(&v_); }
  [[nodiscard]] constexpr const T& operator*() const& noexcept { return *std::get_if<0>(&v_); }
  [[nodiscard]] constexpr T&& operator*() && noexcept { return std::move(*std::get_if<0>(&v_)); }
  [[nodiscard]] constexpr T* operator->() noexcept { return std::get_if<0>(&v_); }
  [[nodiscard]] constexpr const T* operator->() const noexcept { return std::get_if<0>(&v_); }

  [[nodiscard]] constexpr T& value() & noexcept { check(); return **this; }
  [[nodiscard]] constexpr const T& value() const& noexcept { check(); return **this; }
  [[nodiscard]] constexpr T&& value() && noexcept { check(); return std::move(**this); }

  [[nodiscard]] constexpr E& error() & noexcept { return *std::get_if<1>(&v_); }
  [[nodiscard]] constexpr const E& error() const& noexcept { return *std::get_if<1>(&v_); }

 private:
  constexpr void check() const noexcept {
    if (!has_value()) std::abort();
  }
  std::variant<T, E> v_;
};

template <class E>
class expected<void, E> {
 public:
  using value_type = void;
  using error_type = E;

  constexpr expected() noexcept = default;
  template <class G>
  constexpr expected(const unexpected<G>& u) : err_(u.error()) {}  // NOLINT(google-explicit-constructor)
  template <class G>
  constexpr expected(unexpected<G>&& u) : err_(std::move(u).error()) {}  // NOLINT(google-explicit-constructor)

  [[nodiscard]] constexpr bool has_value() const noexcept { return !err_.has_value(); }
  constexpr explicit operator bool() const noexcept { return has_value(); }
  constexpr void operator*() const noexcept {}
  constexpr void value() const noexcept {
    if (!has_value()) std::abort();
  }
  [[nodiscard]] constexpr E& error() & noexcept { return *err_; }
  [[nodiscard]] constexpr const E& error() const& noexcept { return *err_; }

 private:
  std::optional<E> err_;
};

}  // namespace engine

#endif  // ENGINE_TEMPLATE_EXPECTED_SHIM_H
