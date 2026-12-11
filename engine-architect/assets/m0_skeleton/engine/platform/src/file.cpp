#include <engine/platform/file.h>

#include <array>
#include <cstdio>
#include <string>

namespace engine::pal {
namespace {

// RAII for FILE* so every early return closes the handle.
class File {
 public:
  File(const std::string& path, const char* mode) noexcept : f_(std::fopen(path.c_str(), mode)) {}
  ~File() {
    if (f_ != nullptr) {
      (void)std::fclose(f_);
    }
  }
  File(const File&) = delete;
  File& operator=(const File&) = delete;
  File(File&&) = delete;
  File& operator=(File&&) = delete;

  [[nodiscard]] std::FILE* get() const noexcept { return f_; }
  // Close explicitly so a failing flush on close is reported, not swallowed by the destructor.
  [[nodiscard]] bool close() noexcept {
    std::FILE* f = f_;
    f_ = nullptr;
    return f == nullptr || std::fclose(f) == 0;
  }

 private:
  std::FILE* f_;
};

}  // namespace

engine::expected<std::vector<std::byte>, PalError> read_file(std::string_view path) {
  if (path.empty()) {
    return engine::unexpected(PalError::InvalidArgument);
  }
  File file(std::string(path), "rb");
  if (file.get() == nullptr) {
    return engine::unexpected(PalError::NotFound);
  }
  std::vector<std::byte> bytes;
  // Read in chunks instead of trusting fseek/ftell: pipes and special files report no size.
  std::array<std::byte, std::size_t{64} * 1024> chunk{};
  for (;;) {
    const std::size_t n = std::fread(chunk.data(), 1, chunk.size(), file.get());
    if (n > 0) {
      if (bytes.size() + n > kMaxFileBytes) {
        return engine::unexpected(PalError::TooLarge);
      }
      bytes.insert(bytes.end(), chunk.begin(), chunk.begin() + static_cast<std::ptrdiff_t>(n));
    }
    if (n < chunk.size()) {
      if (std::ferror(file.get()) != 0) {
        return engine::unexpected(PalError::IoError);
      }
      break;
    }
  }
  return bytes;
}

engine::expected<void, PalError> write_file(std::string_view path, std::span<const std::byte> bytes) {
  if (path.empty() || (bytes.data() == nullptr && !bytes.empty())) {
    return engine::unexpected(PalError::InvalidArgument);
  }
  File file(std::string(path), "wb");
  if (file.get() == nullptr) {
    return engine::unexpected(PalError::IoError);
  }
  if (!bytes.empty() && std::fwrite(bytes.data(), 1, bytes.size(), file.get()) != bytes.size()) {
    return engine::unexpected(PalError::IoError);
  }
  if (!file.close()) {
    return engine::unexpected(PalError::IoError);
  }
  return {};
}

}  // namespace engine::pal
