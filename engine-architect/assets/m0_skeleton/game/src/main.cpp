// engine_app: the M0 headless host. It drives a small deterministic simulation (PCG32-seeded
// entities + replayed input actions) through every engine seam: input -> fixed-step sim ->
// extraction -> renderer (null or CPU reference) -> optional null-XR stereo, and implements the
// exact CLI that scripts/verify.py's gates call. Run with --help for the flag list.

#include <algorithm>
#include <array>
#include <charconv>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <format>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#include <engine/audio/audio.h>
#include <engine/core/allocator.h>
#include <engine/core/hot_path_guard.h>
#include <engine/core/mock_clock.h>
#include <engine/core/profile.h>
#include <engine/core/random.h>
#include <engine/ecs/world.h>
#include <engine/input/input.h>
#include <engine/platform/clock.h>
#include <engine/platform/file.h>
#include <engine/platform/platform.h>
#include <engine/platform/window.h>
#include <engine/renderer/renderer.h>
#include <engine/sim/extraction.h>
#include <engine/sim/fixed_timestep.h>
#include <engine/xr/xr.h>

namespace {

using namespace engine;

constexpr std::string_view kEngineName = "__ENGINE_NAME__";

// Exit codes (sysexits-style where one exists).
constexpr int kExitOk = 0;
constexpr int kExitFailure = 1;
constexpr int kExitUsage = 64;    // EX_USAGE: bad flag, or a backend not compiled into this build
constexpr int kExitHotPath = 70;  // EX_SOFTWARE: heap allocation inside HOT_PATH_SCOPE

constexpr std::string_view kHelp =
    "usage: engine_app --headless [options]\n"
    "  --headless                 run without a window (required at M0; windowed mode is an M1 deliverable)\n"
    "  --frames N                 frames to run (default 60)\n"
    "  --seed S                   PCG32 seed for the simulation (default 1)\n"
    "  --input-script F           replay '<tick> <action> <value>' lines; actions: move_x move_y spawn boost\n"
    "  --print-hash               print 'STATE_HASH <16 hex>' of the final world state to stdout\n"
    "  --threads N                worker threads (1..256); M0 has no job system, so the simulation\n"
    "                             runs on one thread regardless; the value is recorded in --json output\n"
    "  --capture F                write the final frame as binary PPM (cpu backend)\n"
    "  --xr null                  drive the NullXRBackend frame loop (scripted head pose, IPD 0.064 m)\n"
    "  --capture-stereo L R       write left/right eye PPMs of the final frame (needs --xr null)\n"
    "  --bench N                  run N frames, time each one, report percentiles (needs --json)\n"
    "  --json F                   write run statistics as JSON\n"
    "  --backend null|cpu|vulkan|d3d12   renderer backend (default cpu); vulkan/d3d12 are not\n"
    "                             compiled in this build and exit 64\n"
    "  --validation-log F         write the GPU validation log (no GPU API is used by null/cpu)\n"
    "  --warp                     d3d12 only: use the WARP software adapter\n"
    "  --d3d12-debug              d3d12 only: enable ID3D12Debug + ID3D12InfoQueue\n"
    "  --help                     this text\n"
    "exit codes: 0 ok, 1 runtime failure, 64 usage error or backend not compiled, 70 hot-path allocation\n";

struct Options {
  bool headless = false;
  std::uint32_t frames = 60;
  std::uint64_t seed = 1;
  std::string input_script;
  bool print_hash = false;
  std::uint32_t threads = 1;
  std::string capture;
  std::string xr;
  std::string capture_left;
  std::string capture_right;
  std::uint32_t bench = 0;
  std::string json;
  std::string backend = "cpu";
  std::string validation_log;
  bool warp = false;
  bool d3d12_debug = false;
  bool help = false;
};

template <class T>
bool parse_number(std::string_view text, T& out) {
  const auto r = std::from_chars(text.data(), text.data() + text.size(), out);
  return r.ec == std::errc{} && r.ptr == text.data() + text.size();
}

// Returns an error message on failure.
std::optional<std::string> parse_args(std::span<char*> args, Options& o) {
  for (std::size_t i = 1; i < args.size(); ++i) {
    const std::string_view a = args[i];
    auto value = [&](std::string_view& out) -> bool {
      if (i + 1 >= args.size()) {
        return false;
      }
      out = args[++i];
      return true;
    };
    std::string_view v;
    if (a == "--help" || a == "-h") {
      o.help = true;
    } else if (a == "--headless") {
      o.headless = true;
    } else if (a == "--print-hash") {
      o.print_hash = true;
    } else if (a == "--warp") {
      o.warp = true;
    } else if (a == "--d3d12-debug") {
      o.d3d12_debug = true;
    } else if (a == "--frames") {
      if (!value(v) || !parse_number(v, o.frames)) {
        return "--frames needs an unsigned 32-bit integer";
      }
    } else if (a == "--seed") {
      if (!value(v) || !parse_number(v, o.seed)) {
        return "--seed needs an unsigned 64-bit integer";
      }
    } else if (a == "--threads") {
      if (!value(v) || !parse_number(v, o.threads) || o.threads == 0 || o.threads > 256) {
        return "--threads needs an integer in 1..256";
      }
    } else if (a == "--bench") {
      if (!value(v) || !parse_number(v, o.bench) || o.bench == 0) {
        return "--bench needs a positive frame count";
      }
    } else if (a == "--input-script") {
      if (!value(v)) {
        return "--input-script needs a path";
      }
      o.input_script = v;
    } else if (a == "--capture") {
      if (!value(v)) {
        return "--capture needs a path";
      }
      o.capture = v;
    } else if (a == "--xr") {
      if (!value(v)) {
        return "--xr needs a backend name";
      }
      o.xr = v;
    } else if (a == "--capture-stereo") {
      std::string_view r;
      if (!value(v) || !value(r)) {
        return "--capture-stereo needs two paths: LEFT RIGHT";
      }
      o.capture_left = v;
      o.capture_right = r;
    } else if (a == "--json") {
      if (!value(v)) {
        return "--json needs a path";
      }
      o.json = v;
    } else if (a == "--backend") {
      if (!value(v)) {
        return "--backend needs one of null|cpu|vulkan|d3d12";
      }
      o.backend = v;
    } else if (a == "--validation-log") {
      if (!value(v)) {
        return "--validation-log needs a path";
      }
      o.validation_log = v;
    } else {
      return "unknown argument '" + std::string(a) + "' (see --help)";
    }
  }
  return std::nullopt;
}

int usage_error(std::string_view message) {
  std::fprintf(stderr, "engine_app: %.*s\n", static_cast<int>(message.size()), message.data());
  return kExitUsage;
}

int runtime_error(std::string_view context, const core::Error& e) {
  std::fprintf(stderr, "engine_app: %.*s: %s (%s)\n", static_cast<int>(context.size()), context.data(),
               e.what, core::to_string(e.code));
  return kExitFailure;
}

// ---- the deterministic M0 simulation --------------------------------------------------------

constexpr float kArenaHalfWidth = 7.5f;   // 256 px / 16 px-per-metre / 2 = 8 m, minus a margin
constexpr float kArenaHalfHeight = 4.0f;  // 144 px / 16 / 2 = 4.5 m, minus a margin
constexpr std::size_t kInitialEntities = 48;
constexpr std::size_t kMaxSpawned = 96;
constexpr std::uint32_t kAmbientSpawnEveryTicks = 45;

struct Actions {
  input::ActionId move_x = 0;
  input::ActionId move_y = 0;
  input::ActionId spawn = 0;
  input::ActionId boost = 0;
};

struct Game {
  ecs::World world;
  core::Pcg32 rng;
  ecs::Entity player{};
  // FIFO of spawned entities so the oldest is destroyed first (exercises handle generations).
  std::array<ecs::Entity, kMaxSpawned> spawned{};
  std::size_t spawned_head = 0;
  std::size_t spawned_count = 0;
  bool spawn_was_down = false;
  std::uint32_t tick = 0;
};

ecs::Renderable random_renderable(core::Pcg32& rng) {
  ecs::Renderable r;
  const std::uint32_t c = rng.next();
  // Keep colours away from the dark clear colour so every shape is visible in captures.
  r.color = render::Rgba8{static_cast<std::uint8_t>(64u + (c & 0xbfu)), static_cast<std::uint8_t>(64u + ((c >> 8) & 0xbfu)),
                          static_cast<std::uint8_t>(64u + ((c >> 16) & 0xbfu)), 255};
  r.primitive = rng.next_bounded(2) == 0 ? render::Primitive::Triangle : render::Primitive::Quad;
  r.depth = rng.next_float_range(0.5f, 4.f);
  return r;
}

core::Result<ecs::Entity> spawn_entity(Game& g, float x, float y) {
  ecs::Transform t;
  t.position = {static_cast<ecs::SimScalar>(x), static_cast<ecs::SimScalar>(y), 0};
  t.scale = g.rng.next_float_range(0.25f, 0.9f);
  ecs::Velocity v{g.rng.next_float_range(-2.5f, 2.5f), g.rng.next_float_range(-2.5f, 2.5f), 0.f};
  return g.world.create(t, v, random_renderable(g.rng));
}

// Spawns a tracked entity; destroys the oldest tracked one first when the FIFO is full.
core::Result<void> spawn_tracked(Game& g, float x, float y) {
  if (g.spawned_count == kMaxSpawned) {
    if (auto r = g.world.destroy(g.spawned[g.spawned_head]); !r) {
      return r;
    }
    g.spawned_head = (g.spawned_head + 1) % kMaxSpawned;
    --g.spawned_count;
  }
  auto e = spawn_entity(g, x, y);
  if (!e) {
    return engine::unexpected(e.error());
  }
  g.spawned[(g.spawned_head + g.spawned_count) % kMaxSpawned] = *e;
  ++g.spawned_count;
  return {};
}

core::Result<void> init_game(Game& g, std::uint64_t seed) {
  g.rng.seed(seed, 0x5eedull);
  ecs::Transform pt;
  pt.scale = 0.7f;
  ecs::Renderable pr;
  pr.color = render::Rgba8{250, 250, 250, 255};
  pr.primitive = render::Primitive::Quad;
  pr.depth = 0.f;
  auto player = g.world.create(pt, ecs::Velocity{}, pr);
  if (!player) {
    return engine::unexpected(player.error());
  }
  g.player = *player;
  for (std::size_t i = 0; i < kInitialEntities; ++i) {
    const float x = g.rng.next_float_range(-kArenaHalfWidth, kArenaHalfWidth);
    const float y = g.rng.next_float_range(-kArenaHalfHeight, kArenaHalfHeight);
    if (auto e = spawn_entity(g, x, y); !e) {
      return engine::unexpected(e.error());
    }
  }
  return {};
}

void bounce(ecs::SimScalar& p, float& vel, float limit) {
  const auto lim = static_cast<ecs::SimScalar>(limit);
  if (p > lim) {
    p = lim - (p - lim);
    vel = -vel;
  } else if (p < -lim) {
    p = -lim + (-lim - p);
    vel = -vel;
  }
}

core::Result<void> simulate(Game& g, const input::InputSnapshot& in, const Actions& act, float dt) {
  const float speed = in.pressed(act.boost) ? 8.f : 4.f;
  if (auto v = g.world.velocity(g.player)) {
    (*v)->x = in.axis1d(act.move_x) * speed;
    (*v)->y = in.axis1d(act.move_y) * speed;
  }
  const bool spawn_down = in.pressed(act.spawn);
  if (spawn_down && !g.spawn_was_down) {
    if (auto t = g.world.transform(g.player)) {
      const auto& p = (*t)->position;
      if (auto r = spawn_tracked(g, static_cast<float>(p.x), static_cast<float>(p.y)); !r) {
        return r;
      }
    }
  }
  g.spawn_was_down = spawn_down;
  if (g.tick % kAmbientSpawnEveryTicks == kAmbientSpawnEveryTicks - 1) {
    const float x = g.rng.next_float_range(-kArenaHalfWidth, kArenaHalfWidth);
    const float y = g.rng.next_float_range(-kArenaHalfHeight, kArenaHalfHeight);
    if (auto r = spawn_tracked(g, x, y); !r) {
      return r;
    }
  }
  const auto sdt = static_cast<ecs::SimScalar>(dt);
  g.world.for_each([&](ecs::Entity, ecs::Transform& t, ecs::Velocity& v, ecs::Renderable&) {
    t.position.x += static_cast<ecs::SimScalar>(v.x) * sdt;
    t.position.y += static_cast<ecs::SimScalar>(v.y) * sdt;
    bounce(t.position.x, v.x, kArenaHalfWidth);
    bounce(t.position.y, v.y, kArenaHalfHeight);
  });
  ++g.tick;
  return {};
}

// ---- output helpers ---------------------------------------------------------------------------

double percentile(std::vector<double> sorted, double p) {
  if (sorted.empty()) {
    return 0.0;
  }
  std::sort(sorted.begin(), sorted.end());
  // Nearest-rank definition: smallest value with at least p% of samples <= it.
  const double rank = p / 100.0 * static_cast<double>(sorted.size());
  std::size_t idx = static_cast<std::size_t>(rank);
  if (static_cast<double>(idx) < rank) {
    ++idx;
  }
  idx = std::clamp<std::size_t>(idx, 1, sorted.size());
  return sorted[idx - 1];
}

core::Result<void> write_text(const std::string& path, const std::string& text) {
  const auto* data = reinterpret_cast<const std::byte*>(text.data());
  if (auto r = pal::write_file(path, std::span<const std::byte>(data, text.size())); !r) {
    return engine::unexpected(core::from_pal(r.error()));
  }
  return {};
}

int run(const Options& o) {
  if (o.backend == "vulkan" || o.backend == "d3d12") {
    std::fprintf(stderr, "engine_app: backend '%s' not compiled in this build (M1 deliverable)\n", o.backend.c_str());
    return kExitUsage;
  }
  if (o.backend != "null" && o.backend != "cpu") {
    return usage_error("--backend must be one of null|cpu|vulkan|d3d12");
  }
  if (o.warp || o.d3d12_debug) {
    return usage_error("--warp and --d3d12-debug are only valid with --backend d3d12");
  }
  if (!o.headless) {
    return usage_error("windowed presentation is not compiled in this build (M1 deliverable); pass --headless");
  }
  if (!o.xr.empty() && o.xr != "null") {
    return usage_error("--xr supports only 'null' in this build (OpenXR is an M1+ deliverable)");
  }
  if (!o.capture_left.empty() && o.xr != "null") {
    return usage_error("--capture-stereo needs --xr null");
  }
  if ((!o.capture.empty() || !o.capture_left.empty()) && o.backend != "cpu") {
    return usage_error("captures need --backend cpu (the null renderer has no readback)");
  }
  if (o.bench > 0 && o.json.empty()) {
    return usage_error("--bench needs --json F for its results");
  }

  if (!o.validation_log.empty()) {
    const std::string log = std::format("engine_app: backend={} uses no GPU API; nothing to validate\n", o.backend);
    if (auto r = write_text(o.validation_log, log); !r) {
      return runtime_error("writing --validation-log", r.error());
    }
  }

  auto surface = pal::create_headless_surface(render::kReferenceWidth, render::kReferenceHeight);
  if (!surface) {
    return runtime_error("create_headless_surface", core::from_pal(surface.error()));
  }

  // ---- input ----
  input::ActionMap map;
  Actions act;
  {
    auto mx = map.add("move_x", input::ActionType::Axis1D);
    auto my = map.add("move_y", input::ActionType::Axis1D);
    auto sp = map.add("spawn", input::ActionType::Bool);
    auto bo = map.add("boost", input::ActionType::Bool);
    if (!mx || !my || !sp || !bo) {
      return runtime_error("action map", core::Error{core::ErrorCode::InvalidState, "registration failed"});
    }
    act = Actions{*mx, *my, *sp, *bo};
  }
  input::InputContext gameplay("gameplay");
  for (std::size_t a = 0; a < map.size(); ++a) {
    // Script control i drives action i; real devices bind their own controls at M1.
    if (auto r = gameplay.bind(input::Device::Script, static_cast<std::uint16_t>(a), static_cast<input::ActionId>(a)); !r) {
      return runtime_error("binding script controls", r.error());
    }
  }
  auto input_system = std::make_unique<input::InputSystem>(map);
  if (auto r = input_system->contexts().push(gameplay); !r) {
    return runtime_error("context stack", r.error());
  }
  input::NullInput null_input;

  std::vector<input::ScriptEntry> script;
  if (!o.input_script.empty()) {
    auto bytes = pal::read_file(o.input_script);
    if (!bytes) {
      std::fprintf(stderr, "engine_app: cannot read --input-script '%s': %s\n", o.input_script.c_str(),
                   pal::to_string(bytes.error()));
      return kExitFailure;
    }
    const std::string_view text(reinterpret_cast<const char*>(bytes->data()), bytes->size());
    std::uint32_t bad_line = 0;
    auto parsed = input::parse_input_script(text, map, &bad_line);
    if (!parsed) {
      std::fprintf(stderr, "engine_app: %s:%u: %s\n", o.input_script.c_str(), bad_line, parsed.error().what);
      return kExitFailure;
    }
    script = std::move(*parsed);
  }

  // ---- simulation ----
  auto game = std::make_unique<Game>();
  if (auto r = init_game(*game, o.seed); !r) {
    return runtime_error("init_game", r.error());
  }
  auto stepper = sim::FixedTimestep::create(sim::FixedTimestepConfig{1.0 / 60.0, 0.25, 8});
  if (!stepper) {
    return runtime_error("FixedTimestep", stepper.error());
  }
  // Headless runs advance a mock clock by exactly one step per frame: the frame count, not the
  // host's speed, decides how far the simulation gets. --bench measures real time separately.
  core::MockClock frame_clock;
  const std::uint64_t step_ns = stepper->step_ns();

  // Per-frame scratch tier for the hot path (reset every frame).
  std::vector<std::byte> frame_memory(std::size_t{256} * 1024);
  core::LinearAllocator frame_alloc(frame_memory);

  // ---- rendering / audio / xr ----
  std::unique_ptr<render::IRenderer> renderer;
  std::unique_ptr<render::IRenderer> right_eye;
  if (o.backend == "cpu") {
    auto cpu = render::CpuReferenceRenderer::create(surface->width, surface->height);
    if (!cpu) {
      return runtime_error("CpuReferenceRenderer", cpu.error());
    }
    renderer = std::make_unique<render::CpuReferenceRenderer>(std::move(*cpu));
    if (o.xr == "null") {
      auto cpu_right = render::CpuReferenceRenderer::create(surface->width, surface->height);
      if (!cpu_right) {
        return runtime_error("CpuReferenceRenderer", cpu_right.error());
      }
      right_eye = std::make_unique<render::CpuReferenceRenderer>(std::move(*cpu_right));
    }
  } else {
    renderer = std::make_unique<render::NullRenderer>();
  }
  std::optional<xr::NullXRBackend> xr_backend;
  // Pointer to the engaged backend, or null: the engagement is checked once here instead of an
  // optional dereference in every frame.
  xr::NullXRBackend* xr_device = nullptr;
  if (o.xr == "null") {
    auto b = xr::NullXRBackend::create(90, xr::NullXRBackend::kDefaultIpdM);
    if (!b) {
      return runtime_error("NullXRBackend", b.error());
    }
    xr_device = &xr_backend.emplace(std::move(*b));
    if (auto r = xr_device->begin_session(); !r) {
      return runtime_error("xr begin_session", r.error());
    }
  }
  audio::NullAudio audio_device;
  if (auto r = audio_device.start(audio::AudioFormat{48000, 2}); !r) {
    return runtime_error("audio start", r.error());
  }
  std::vector<float> audio_buffer(std::size_t{800} * 2);  // one 60 Hz frame of 48 kHz stereo

  auto snapshot = std::make_unique<render::RenderSnapshot>();
  const std::uint32_t frames = o.bench > 0 ? o.bench : o.frames;
  std::vector<double> frame_ms;
  frame_ms.reserve(o.bench);
  std::size_t next_script = 0;
  core::reset_hot_path_violations();

  for (std::uint32_t frame = 0; frame < frames; ++frame) {
    const std::uint64_t frame_begin = pal::now_ns();
    frame_alloc.reset();
    frame_clock.advance_ns(step_ns);
    if (auto r = null_input.poll(*input_system); !r) {
      return runtime_error("input poll", r.error());
    }
    const std::uint32_t steps = stepper->advance(static_cast<double>(step_ns) * 1e-9);
    for (std::uint32_t s = 0; s < steps; ++s) {
      HOT_PATH_SCOPE();
      PROFILE_SCOPE("sim_step");
      const std::uint32_t tick = game->tick;
      const std::uint64_t tick_time = static_cast<std::uint64_t>(tick) * step_ns;
      // Just-in-time feed: an entry for tick T is stamped T * step and sampled at tick T.
      while (next_script < script.size() && script[next_script].tick <= tick) {
        const auto& e = script[next_script++];
        input::InputEvent ev;
        ev.timestamp_ns = static_cast<std::uint64_t>(e.tick) * step_ns;
        ev.device = input::Device::Script;
        ev.control = e.action;
        ev.value = {e.value, 0.f, 0.f, 0.f};
        (void)input_system->push_event(ev);  // overflow is counted by the input system
      }
      const input::InputSnapshot in = input_system->sample(tick_time);
      game->world.begin_step();
      if (auto r = simulate(*game, in, act, static_cast<float>(stepper->step_seconds())); !r) {
        return runtime_error("simulate", r.error());
      }
    }

    std::array<float, 2> eye_offsets{0.f, 0.f};
    if (xr_device != nullptr) {
      auto timing = xr_device->wait_frame();
      if (!timing) {
        return runtime_error("xr wait_frame", timing.error());
      }
      auto views = xr_device->locate_views(timing->predicted_display_time_ns);
      if (!views) {
        return runtime_error("xr locate_views", views.error());
      }
      eye_offsets = {(*views)[0].pose.position[0], (*views)[1].pose.position[0]};
    }

    {
      HOT_PATH_SCOPE();
      PROFILE_SCOPE("extract_and_render");
      // Render-time camera, late-latched here and never stored in the World. A follow camera is
      // sim::interpolated_position(world, target, alpha) so the target stays fixed on screen.
      const ecs::WorldPosition view_camera{};
      sim::extract_into(game->world, stepper->alpha(), view_camera, *snapshot);
      snapshot->camera.eye_offset_m = eye_offsets[0];
      if (auto r = renderer->begin_frame().and_then([&] { return renderer->submit(*snapshot); }).and_then([&] {
            return renderer->end_frame();
          });
          !r) {
        return runtime_error("render (left/mono)", r.error());
      }
      if (right_eye) {
        snapshot->camera.eye_offset_m = eye_offsets[1];
        if (auto r = right_eye->begin_frame().and_then([&] { return right_eye->submit(*snapshot); }).and_then([&] {
              return right_eye->end_frame();
            });
            !r) {
          return runtime_error("render (right)", r.error());
        }
      }
      if (auto r = audio_device.mix(audio_buffer, 800); !r) {
        return runtime_error("audio mix", r.error());
      }
    }

    if (xr_device != nullptr) {
      if (auto r = xr_device->end_frame(); !r) {
        return runtime_error("xr end_frame", r.error());
      }
    }
    if (o.bench > 0) {
      frame_ms.push_back(static_cast<double>(pal::now_ns() - frame_begin) * 1e-6);
    }
  }

  // ---- outputs ----
  if (!o.capture.empty()) {
    render::Image img;
    if (auto r = renderer->capture(img).and_then([&] { return render::write_ppm(img, o.capture); }); !r) {
      return runtime_error("--capture", r.error());
    }
  }
  if (!o.capture_left.empty()) {
    render::Image left;
    render::Image right;
    if (auto r = renderer->capture(left)
                     .and_then([&] { return right_eye->capture(right); })
                     .and_then([&] { return render::write_ppm(left, o.capture_left); })
                     .and_then([&] { return render::write_ppm(right, o.capture_right); });
        !r) {
      return runtime_error("--capture-stereo", r.error());
    }
  }

  const std::uint64_t hash = game->world.state_hash();
  if (o.print_hash) {
    std::printf("STATE_HASH %016" PRIx64 "\n", hash);
  }
  const std::uint64_t violations = core::hot_path_violations();

  if (!o.json.empty()) {
    std::string samples;
    for (std::size_t i = 0; i < frame_ms.size(); ++i) {
      samples += std::format("{}{:.6f}", i == 0 ? "" : ",", frame_ms[i]);
    }
    double mean = 0.0;
    for (const double v : frame_ms) {
      mean += v;
    }
    mean = frame_ms.empty() ? 0.0 : mean / static_cast<double>(frame_ms.size());
    const double max_ms = frame_ms.empty() ? 0.0 : *std::max_element(frame_ms.begin(), frame_ms.end());
    const std::string json = std::format(
        "{{\n  \"engine\": \"{}\",\n  \"backend\": \"{}\",\n  \"os\": \"{}\",\n  \"arch\": \"{}\",\n"
        "  \"frames\": {},\n  \"ticks\": {},\n  \"threads\": {},\n  \"seed\": {},\n  \"state_hash\": \"{:016x}\",\n"
        "  \"entities\": {},\n  \"hot_path_guard\": {},\n  \"hot_path_violations\": {},\n"
        "  \"mean_ms\": {:.6f},\n  \"p50_ms\": {:.6f},\n  \"p95_ms\": {:.6f},\n  \"p99_ms\": {:.6f},\n"
        "  \"max_ms\": {:.6f},\n  \"samples_ms\": [{}]\n}}\n",
        kEngineName, o.backend, pal::os_name(pal::kOs), pal::arch_name(pal::kArch), frames, game->tick, o.threads,
        o.seed, hash, game->world.size(), core::kHotPathGuardEnabled ? "true" : "false", violations, mean,
        percentile(frame_ms, 50.0), percentile(frame_ms, 95.0), percentile(frame_ms, 99.0), max_ms, samples);
    if (auto r = write_text(o.json, json); !r) {
      return runtime_error("--json", r.error());
    }
  }

  if (core::kHotPathGuardEnabled && violations > 0) {
    std::fprintf(stderr, "engine_app: %" PRIu64 " heap allocation(s) inside HOT_PATH_SCOPE\n", violations);
    return kExitHotPath;
  }
  return kExitOk;
}

}  // namespace

int main(int argc, char** argv) {
  Options options;
  if (auto err = parse_args(std::span<char*>(argv, static_cast<std::size_t>(argc)), options)) {
    return usage_error(*err);
  }
  if (options.help) {
    std::fprintf(stdout, "%.*s engine_app (M0 walking skeleton; engine::expected = %s)\n%.*s",
                 static_cast<int>(kEngineName.size()), kEngineName.data(),
                 engine::kUsesStdExpected ? "std::expected" : "polyfill", static_cast<int>(kHelp.size()),
                 kHelp.data());
    return kExitOk;
  }
  std::fprintf(stderr, "%.*s engine_app (M0) on %s/%s/%s\n", static_cast<int>(kEngineName.size()), kEngineName.data(),
               engine::pal::os_name(engine::pal::kOs), engine::pal::arch_name(engine::pal::kArch),
               engine::pal::compiler_name(engine::pal::kCompiler));
  return run(options);
}
