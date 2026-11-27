// Full-bundle conformance test: loads a small fixture bundle exported at
// configure time by the Python bundle exporter and verifies that the C++
// oracle reproduces every golden output bit-exactly.
//
// The bundle path is passed as argv[1] by the CTest wrapper. If the fixture
// is missing (e.g. `uv` was unavailable at configure time) the test exits
// with code 125, which CTest treats as SKIPPED via SKIP_RETURN_CODE.

#include <cstdio>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <string>

#include "fpgafin/artifact.hpp"
#include "fpgafin/inference.hpp"

namespace {

constexpr int kSkip = 125;

}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: test_bundle_conformance <fixture-bundle>\n");
    return 2;
  }
  const std::filesystem::path fixture(argv[1]);
  if (!std::filesystem::is_directory(fixture)) {
    std::fprintf(stderr,
                 "test_bundle_conformance: fixture bundle not present at %s "
                 "(uv/Python unavailable at configure time?); skipping.\n",
                 fixture.string().c_str());
    return kSkip;
  }
  try {
    const auto bundle = fpgafin::load_bundle(fixture);
    // load_bundle already calls verify_golden_vectors, so a clean return
    // proves every C++ inference matched the Python golden. Re-run the check
    // explicitly to make the intent obvious in the test log.
    fpgafin::verify_golden_vectors(bundle);
    std::fprintf(stderr,
                 "test_bundle_conformance: %zu/%zu golden cases matched "
                 "(bundle_sha256=%s)\n",
                 bundle.golden_inputs.size(), bundle.golden_outputs.size(),
                 bundle.bundle_sha256.c_str());
    return 0;
  } catch (const std::exception& error) {
    std::fprintf(stderr, "test_bundle_conformance: load_bundle threw: %s\n",
                 error.what());
    return 1;
  }
}
