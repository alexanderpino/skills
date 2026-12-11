#pragma once
// engine::expected<T, E> — the engine's only error-return vocabulary.
//
// Why a polyfill: libstdc++ 13 gates <expected> on __cpp_concepts >= 202002L, which Clang only
// reports from version 19, so Clang 18 + libstdc++ 13 has no std::expected in C++23 mode.
// When the standard library provides the monadic std::expected (__cpp_lib_expected >= 202211L),
// engine::expected IS std::expected (an alias, zero cost, identical semantics). Otherwise the
// minimal implementation below is used. The polyfill is always compiled so its unit test runs on
// every host, even where the alias is active.
//
// Difference from the standard, on purpose: value() on an error aborts instead of throwing
// bad_expected_access, because engine code does not throw. Check has_value() first.

#include <version>

#include <cstdlib>
#include <functional>
#include <memory>
#include <type_traits>
#include <utility>

#if defined(__cpp_lib_expected) && __cpp_lib_expected >= 202211L && !defined(ENGINE_FORCE_EXPECTED_POLYFILL)
#include <expected>
#define ENGINE_PAL_HAS_STD_EXPECTED 1
#else
#define ENGINE_PAL_HAS_STD_EXPECTED 0
#endif

namespace engine::polyfill {

struct unexpect_t {
  explicit unexpect_t() = default;
};
inline constexpr unexpect_t unexpect{};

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
class expected;

namespace detail {
template <class>
inline constexpr bool is_expected_v = false;
template <class T, class E>
inline constexpr bool is_expected_v<expected<T, E>> = true;
template <class>
inline constexpr bool is_unexpected_v = false;
template <class E>
inline constexpr bool is_unexpected_v<unexpected<E>> = true;
}  // namespace detail

template <class T, class E>
class expected {
  static_assert(!std::is_reference_v<T> && !std::is_reference_v<E>, "references are not supported");
  static_assert(!std::is_void_v<E>, "error type must not be void");

 public:
  using value_type = T;
  using error_type = E;
  using unexpected_type = unexpected<E>;
  template <class U>
  using rebind = expected<U, E>;

  constexpr expected()
    requires std::is_default_constructible_v<T>
      : value_(), has_(true) {}

  template <class U = T>
    requires(!std::is_same_v<std::remove_cvref_t<U>, expected> &&
             !std::is_same_v<std::remove_cvref_t<U>, unexpect_t> &&
             !detail::is_unexpected_v<std::remove_cvref_t<U>> && std::is_constructible_v<T, U>)
  constexpr explicit(!std::is_convertible_v<U, T>) expected(U&& v) : value_(std::forward<U>(v)), has_(true) {}

  template <class G>
  constexpr expected(const unexpected<G>& u) : error_(u.error()), has_(false) {}  // NOLINT(google-explicit-constructor)
  template <class G>
  constexpr expected(unexpected<G>&& u) : error_(std::move(u).error()), has_(false) {}  // NOLINT(google-explicit-constructor)
  template <class... A>
  constexpr explicit expected(unexpect_t, A&&... a) : error_(std::forward<A>(a)...), has_(false) {}

  constexpr expected(const expected& o) : has_(o.has_) {
    if (has_) {
      std::construct_at(std::addressof(value_), o.value_);
    } else {
      std::construct_at(std::addressof(error_), o.error_);
    }
  }
  constexpr expected(expected&& o) noexcept(std::is_nothrow_move_constructible_v<T> &&
                                            std::is_nothrow_move_constructible_v<E>)
      : has_(o.has_) {
    if (has_) {
      std::construct_at(std::addressof(value_), std::move(o.value_));
    } else {
      std::construct_at(std::addressof(error_), std::move(o.error_));
    }
  }
  constexpr expected& operator=(const expected& o) {
    if (this != std::addressof(o)) {
      destroy();
      has_ = o.has_;
      if (has_) {
        std::construct_at(std::addressof(value_), o.value_);
      } else {
        std::construct_at(std::addressof(error_), o.error_);
      }
    }
    return *this;
  }
  constexpr expected& operator=(expected&& o) noexcept(std::is_nothrow_move_constructible_v<T> &&
                                                       std::is_nothrow_move_constructible_v<E>) {
    if (this != std::addressof(o)) {
      destroy();
      has_ = o.has_;
      if (has_) {
        std::construct_at(std::addressof(value_), std::move(o.value_));
      } else {
        std::construct_at(std::addressof(error_), std::move(o.error_));
      }
    }
    return *this;
  }
  constexpr ~expected() { destroy(); }

  [[nodiscard]] constexpr bool has_value() const noexcept { return has_; }
  constexpr explicit operator bool() const noexcept { return has_; }

  [[nodiscard]] constexpr T& value() & {
    if (!has_) {
      std::abort();
    }
    return value_;
  }
  [[nodiscard]] constexpr const T& value() const& {
    if (!has_) {
      std::abort();
    }
    return value_;
  }
  [[nodiscard]] constexpr T&& value() && {
    if (!has_) {
      std::abort();
    }
    return std::move(value_);
  }
  [[nodiscard]] constexpr T& operator*() & noexcept { return value_; }
  [[nodiscard]] constexpr const T& operator*() const& noexcept { return value_; }
  [[nodiscard]] constexpr T&& operator*() && noexcept { return std::move(value_); }
  [[nodiscard]] constexpr T* operator->() noexcept { return std::addressof(value_); }
  [[nodiscard]] constexpr const T* operator->() const noexcept { return std::addressof(value_); }

  [[nodiscard]] constexpr E& error() & noexcept { return error_; }
  [[nodiscard]] constexpr const E& error() const& noexcept { return error_; }
  [[nodiscard]] constexpr E&& error() && noexcept { return std::move(error_); }

  template <class U>
  [[nodiscard]] constexpr T value_or(U&& fallback) const& {
    return has_ ? value_ : static_cast<T>(std::forward<U>(fallback));
  }
  template <class U>
  [[nodiscard]] constexpr T value_or(U&& fallback) && {
    return has_ ? std::move(value_) : static_cast<T>(std::forward<U>(fallback));
  }

  template <class F>
  constexpr auto and_then(F&& f) & {
    return and_then_impl(*this, std::forward<F>(f));
  }
  template <class F>
  constexpr auto and_then(F&& f) const& {
    return and_then_impl(*this, std::forward<F>(f));
  }
  template <class F>
  constexpr auto and_then(F&& f) && {
    return and_then_impl(std::move(*this), std::forward<F>(f));
  }

  template <class F>
  constexpr auto transform(F&& f) & {
    return transform_impl(*this, std::forward<F>(f));
  }
  template <class F>
  constexpr auto transform(F&& f) const& {
    return transform_impl(*this, std::forward<F>(f));
  }
  template <class F>
  constexpr auto transform(F&& f) && {
    return transform_impl(std::move(*this), std::forward<F>(f));
  }

 private:
  template <class Self, class F>
  static constexpr auto and_then_impl(Self&& self, F&& f) {
    using U = std::remove_cvref_t<std::invoke_result_t<F, decltype((std::forward<Self>(self).value_))>>;
    static_assert(detail::is_expected_v<U>, "and_then: F must return an expected");
    static_assert(std::is_same_v<typename U::error_type, E>, "and_then: error types must match");
    if (self.has_) {
      return std::invoke(std::forward<F>(f), std::forward<Self>(self).value_);
    }
    return U(unexpect, std::forward<Self>(self).error_);
  }

  template <class Self, class F>
  static constexpr auto transform_impl(Self&& self, F&& f) {
    using U = std::remove_cv_t<std::invoke_result_t<F, decltype((std::forward<Self>(self).value_))>>;
    if constexpr (std::is_void_v<U>) {
      if (self.has_) {
        std::invoke(std::forward<F>(f), std::forward<Self>(self).value_);
        return expected<void, E>();
      }
      return expected<void, E>(unexpect, std::forward<Self>(self).error_);
    } else {
      if (self.has_) {
        return expected<U, E>(std::invoke(std::forward<F>(f), std::forward<Self>(self).value_));
      }
      return expected<U, E>(unexpect, std::forward<Self>(self).error_);
    }
  }

  constexpr void destroy() noexcept {
    if (has_) {
      std::destroy_at(std::addressof(value_));
    } else {
      std::destroy_at(std::addressof(error_));
    }
  }

  union {
    T value_;
    E error_;
  };
  bool has_;
};

template <class E>
class expected<void, E> {
 public:
  using value_type = void;
  using error_type = E;
  using unexpected_type = unexpected<E>;
  template <class U>
  using rebind = expected<U, E>;

  constexpr expected() noexcept : has_(true) {}
  template <class G>
  constexpr expected(const unexpected<G>& u) : error_(u.error()), has_(false) {}  // NOLINT(google-explicit-constructor)
  template <class G>
  constexpr expected(unexpected<G>&& u) : error_(std::move(u).error()), has_(false) {}  // NOLINT(google-explicit-constructor)
  template <class... A>
  constexpr explicit expected(unexpect_t, A&&... a) : error_(std::forward<A>(a)...), has_(false) {}

  constexpr expected(const expected& o) : has_(o.has_) {
    if (!has_) {
      std::construct_at(std::addressof(error_), o.error_);
    }
  }
  constexpr expected(expected&& o) noexcept(std::is_nothrow_move_constructible_v<E>) : has_(o.has_) {
    if (!has_) {
      std::construct_at(std::addressof(error_), std::move(o.error_));
    }
  }
  constexpr expected& operator=(const expected& o) {
    if (this != std::addressof(o)) {
      destroy();
      has_ = o.has_;
      if (!has_) {
        std::construct_at(std::addressof(error_), o.error_);
      }
    }
    return *this;
  }
  constexpr expected& operator=(expected&& o) noexcept(std::is_nothrow_move_constructible_v<E>) {
    if (this != std::addressof(o)) {
      destroy();
      has_ = o.has_;
      if (!has_) {
        std::construct_at(std::addressof(error_), std::move(o.error_));
      }
    }
    return *this;
  }
  constexpr ~expected() { destroy(); }

  [[nodiscard]] constexpr bool has_value() const noexcept { return has_; }
  constexpr explicit operator bool() const noexcept { return has_; }
  constexpr void value() const {
    if (!has_) {
      std::abort();
    }
  }
  constexpr void operator*() const noexcept {}
  [[nodiscard]] constexpr E& error() & noexcept { return error_; }
  [[nodiscard]] constexpr const E& error() const& noexcept { return error_; }
  [[nodiscard]] constexpr E&& error() && noexcept { return std::move(error_); }

  template <class F>
  constexpr auto and_then(F&& f) const& {
    using U = std::remove_cvref_t<std::invoke_result_t<F>>;
    static_assert(detail::is_expected_v<U>, "and_then: F must return an expected");
    static_assert(std::is_same_v<typename U::error_type, E>, "and_then: error types must match");
    if (has_) {
      return std::invoke(std::forward<F>(f));
    }
    return U(unexpect, error_);
  }

  template <class F>
  constexpr auto transform(F&& f) const& {
    using U = std::remove_cv_t<std::invoke_result_t<F>>;
    if constexpr (std::is_void_v<U>) {
      if (has_) {
        std::invoke(std::forward<F>(f));
        return expected<void, E>();
      }
      return expected<void, E>(unexpect, error_);
    } else {
      if (has_) {
        return expected<U, E>(std::invoke(std::forward<F>(f)));
      }
      return expected<U, E>(unexpect, error_);
    }
  }

 private:
  constexpr void destroy() noexcept {
    if (!has_) {
      std::destroy_at(std::addressof(error_));
    }
  }

  union {
    E error_;
  };
  bool has_;
};

}  // namespace engine::polyfill

namespace engine {

#if ENGINE_PAL_HAS_STD_EXPECTED
template <class T, class E>
using expected = std::expected<T, E>;
using std::unexpect;
using std::unexpect_t;
using std::unexpected;
#else
template <class T, class E>
using expected = polyfill::expected<T, E>;
using polyfill::unexpect;
using polyfill::unexpect_t;
using polyfill::unexpected;
#endif

// True when engine::expected is the standard type; reported by engine_app --help for diagnosis.
inline constexpr bool kUsesStdExpected = ENGINE_PAL_HAS_STD_EXPECTED != 0;

}  // namespace engine
