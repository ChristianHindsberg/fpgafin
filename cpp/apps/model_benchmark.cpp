// CPU point on the latency-to-value curve: time the exact integer MLP and
// tree references on this machine.
//
//   model_benchmark MLP_BUNDLE TREE_BUNDLE [CALLS]
//
// Both bundles are fully validated (hashes and every golden vector) before
// timing. Two measurements per model:
// * per_call_ns: steady_clock around single calls (Windows resolution is
//   about 100 ns, so values near that are bounded by the clock);
// * batch_ns_per_call: 1,000 back-to-back calls per sample divided by 1,000.
// This is model compute only, warm cache, no feature extraction or I/O.
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <iostream>
#include <string>
#include <vector>

#include "fpgafin/artifact.hpp"
#include "fpgafin/inference.hpp"
#include "fpgafin/tree.hpp"

namespace {

using Clock = std::chrono::steady_clock;

double percentile(std::vector<double> values, double fraction) {
  std::sort(values.begin(), values.end());
  const auto index = static_cast<std::size_t>(fraction * static_cast<double>(values.size() - 1));
  return values[index];
}

template <typename Infer>
void measure(const std::string& name, const std::vector<std::vector<std::int8_t>>& inputs,
             std::size_t calls, Infer infer, bool last) {
  volatile int sink = 0;
  for (std::size_t i = 0; i < 10000; ++i) sink += infer(inputs[i % inputs.size()])[0];
  std::vector<double> single;
  single.reserve(calls);
  for (std::size_t i = 0; i < calls; ++i) {
    const auto& input = inputs[i % inputs.size()];
    const auto start = Clock::now();
    const auto out = infer(input);
    const auto stop = Clock::now();
    sink += out[0] + out[1];
    single.push_back(std::chrono::duration<double, std::nano>(stop - start).count());
  }
  std::vector<double> batch;
  const std::size_t batches = std::max<std::size_t>(calls / 1000, 1);
  for (std::size_t b = 0; b < batches; ++b) {
    const auto start = Clock::now();
    for (std::size_t i = 0; i < 1000; ++i) {
      const auto out = infer(inputs[(b * 1000 + i) % inputs.size()]);
      sink += out[0];
    }
    const auto stop = Clock::now();
    batch.push_back(std::chrono::duration<double, std::nano>(stop - start).count() / 1000.0);
  }
  std::cout << "  \"" << name << "\": {\"calls\": " << calls
            << ", \"per_call_ns\": {\"p50\": " << percentile(single, 0.5)
            << ", \"p99\": " << percentile(single, 0.99)
            << ", \"p999\": " << percentile(single, 0.999)
            << ", \"max\": " << percentile(single, 1.0) << "}"
            << ", \"batch_ns_per_call\": {\"p50\": " << percentile(batch, 0.5)
            << ", \"p99\": " << percentile(batch, 0.99) << "}"
            << ", \"checksum\": " << sink << "}" << (last ? "\n" : ",\n");
}

}  // namespace

int main(int argc, char** argv) {
  if (argc < 3 || argc > 4) {
    std::cerr << "usage: model_benchmark MLP_BUNDLE TREE_BUNDLE [CALLS]\n";
    return 2;
  }
  try {
    const std::size_t calls = argc == 4 ? std::strtoull(argv[3], nullptr, 10) : 200000;
    const auto mlp = fpgafin::load_bundle(argv[1]);
    const auto tree = fpgafin::load_tree_bundle(argv[2]);
    std::vector<std::vector<std::int8_t>> inputs = tree.golden_inputs;
    std::cout << "{\n  \"status\": \"bit_exact_pass\",\n"
              << "  \"mlp_bundle_sha256\": \"" << mlp.bundle_sha256 << "\",\n"
              << "  \"tree_bundle_sha256\": \"" << tree.bundle_sha256 << "\",\n"
              << "  \"golden_examples\": " << tree.golden_inputs.size() << ",\n";
    measure("mlp", inputs, calls,
            [&](const std::vector<std::int8_t>& x) { return fpgafin::infer(mlp.model, x); },
            false);
    measure("tree", inputs, calls,
            [&](const std::vector<std::int8_t>& x) { return fpgafin::infer_tree(tree.model, x); },
            true);
    std::cout << "}\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
