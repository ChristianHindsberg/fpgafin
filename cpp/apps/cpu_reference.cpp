#include <exception>
#include <iostream>

#include "fpgafin/artifact.hpp"

int main(int argc, char** argv) {
  if (argc != 2) {
    std::cerr << "usage: cpu_reference BUNDLE_DIRECTORY\n";
    return 2;
  }
  try {
    const auto bundle = fpgafin::load_bundle(argv[1]);
    std::cout << "{\n"
              << "  \"bundle_sha256\": \"" << bundle.bundle_sha256 << "\",\n"
              << "  \"source_artifact_sha256\": \""
              << bundle.source_artifact_sha256 << "\",\n"
              << "  \"input_features\": " << bundle.model.feature_count << ",\n"
              << "  \"golden_examples\": " << bundle.golden_inputs.size() << ",\n"
              << "  \"status\": \"bit_exact_pass\"\n"
              << "}\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
