#pragma once

#include <array>
#include <cstdint>
#include <vector>

#include "fpgafin/artifact.hpp"

namespace fpgafin {

std::vector<std::int8_t> infer_layer(const Layer& layer,
                                     const std::vector<std::int8_t>& input);

std::array<std::int8_t, 2> infer(const Model& model,
                                 const std::vector<std::int8_t>& input);

void verify_golden_vectors(const DeploymentBundle& bundle);

}  // namespace fpgafin
