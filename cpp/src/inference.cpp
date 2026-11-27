#include "fpgafin/inference.hpp"

#include <array>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

#include "fpgafin/artifact.hpp"
#include "fpgafin/fixed_arithmetic.hpp"

namespace fpgafin {
namespace {

[[noreturn]] void fail(const std::string& message) {
  throw std::runtime_error("deployment bundle: " + message);
}

}  // namespace

std::vector<std::int8_t> infer_layer(const Layer& layer,
                                     const std::vector<std::int8_t>& input) {
  if (input.size() != layer.input_width ||
      layer.weights.size() != layer.input_width * layer.output_width ||
      layer.biases.size() != layer.output_width || layer.requant_multiplier <= 0 ||
      layer.requant_shift > 62) {
    fail("invalid layer passed to integer inference");
  }
  std::vector<std::int8_t> output;
  output.reserve(layer.output_width);
  for (std::size_t column = 0; column < layer.output_width; ++column) {
    std::int64_t accumulator = layer.biases[column];
    for (std::size_t row = 0; row < layer.input_width; ++row) {
      const auto product = static_cast<std::int64_t>(input[row]) *
                           static_cast<std::int64_t>(
                               layer.weights[row * layer.output_width + column]);
      accumulator = saturating_add(accumulator, product);
    }
    auto quantized = requantize(accumulator, layer.requant_multiplier,
                                layer.requant_shift);
    if (layer.relu && quantized < 0) {
      quantized = 0;
    }
    output.push_back(saturate_int8(quantized));
  }
  return output;
}

std::array<std::int8_t, 2> infer(const Model& model,
                                 const std::vector<std::int8_t>& input) {
  if (input.size() != model.feature_count) {
    fail("input feature count does not match the model");
  }
  std::array<std::int8_t, 2> result{};
  for (std::size_t head = 0; head < model.heads.size(); ++head) {
    auto current = input;
    for (const auto& layer : model.heads[head]) {
      current = infer_layer(layer, current);
    }
    if (current.size() != 1) {
      fail("deployment head did not produce one value");
    }
    result[head] = current.front();
  }
  return result;
}

void verify_golden_vectors(const DeploymentBundle& bundle) {
  if (bundle.golden_inputs.size() != bundle.golden_outputs.size() ||
      bundle.golden_inputs.empty()) {
    fail("golden input/output counts disagree");
  }
  for (std::size_t index = 0; index < bundle.golden_inputs.size(); ++index) {
    if (infer(bundle.model, bundle.golden_inputs[index]) != bundle.golden_outputs[index]) {
      fail("golden output mismatch at case " + std::to_string(index));
    }
  }
}

}  // namespace fpgafin
