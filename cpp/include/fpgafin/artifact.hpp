#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace fpgafin {

struct Layer {
  std::size_t input_width{};
  std::size_t output_width{};
  std::vector<std::int8_t> weights;
  std::vector<std::int64_t> biases;
  std::int32_t requant_multiplier{};
  std::uint8_t requant_shift{};
  bool relu{};
};

struct Model {
  std::size_t feature_count{};
  std::array<std::vector<Layer>, 2> heads;
};

struct DeploymentBundle {
  std::filesystem::path path;
  std::string bundle_sha256;
  std::string source_artifact_sha256;
  Model model;
  std::vector<std::vector<std::int8_t>> golden_inputs;
  std::vector<std::array<std::int8_t, 2>> golden_outputs;
};

DeploymentBundle load_bundle(const std::filesystem::path& path);

}  // namespace fpgafin
