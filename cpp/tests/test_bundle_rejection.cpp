// Adversarial rejection test: copies the fixture bundle to a scratch
// directory, mutates one specific bit/byte at a time, and asserts that
// fpgafin::load_bundle throws with an informative message.
//
// Mutation cases:
//   1. Flip the last byte of weights.bin (SHA-256 mismatch on payload).
//   2. Overwrite the manifest bundle_sha256 string in model_manifest.json
//      with an obviously-wrong hex value (manifest identity mismatch).
//   3. Truncate golden_inputs.bin by one byte (payload length disagreement).
//
// The fixture path is passed as argv[1] by CTest. Missing fixture -> SKIP.

#include <cstdio>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "fpgafin/artifact.hpp"

namespace {

constexpr int kSkip = 125;

std::vector<unsigned char> read_all(const std::filesystem::path& path) {
  std::ifstream input(path, std::ios::binary);
  return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

void write_all(const std::filesystem::path& path,
               const std::vector<unsigned char>& bytes) {
  std::ofstream output(path, std::ios::binary | std::ios::trunc);
  if (!bytes.empty()) {
    output.write(reinterpret_cast<const char*>(bytes.data()),
                 static_cast<std::streamsize>(bytes.size()));
  }
}

void copy_bundle(const std::filesystem::path& source,
                 const std::filesystem::path& destination) {
  std::filesystem::remove_all(destination);
  std::filesystem::create_directories(destination);
  for (const auto& entry : std::filesystem::directory_iterator(source)) {
    std::filesystem::copy_file(entry.path(),
                               destination / entry.path().filename(),
                               std::filesystem::copy_options::overwrite_existing);
  }
}

// Returns true if load_bundle threw and the message was non-empty. Prints the
// message to stderr for the test log.
bool expect_load_bundle_throws(const std::filesystem::path& mutated,
                               const char* case_name) {
  try {
    fpgafin::load_bundle(mutated);
  } catch (const std::exception& error) {
    const std::string message = error.what();
    std::fprintf(stderr, "[%s] load_bundle rejected as expected: %s\n",
                 case_name, message.c_str());
    return !message.empty();
  } catch (...) {
    std::fprintf(stderr, "[%s] load_bundle threw a non-std::exception\n",
                 case_name);
    return false;
  }
  std::fprintf(stderr, "[%s] load_bundle unexpectedly succeeded\n", case_name);
  return false;
}

bool run_flipped_weights_last_byte(const std::filesystem::path& source,
                                   const std::filesystem::path& scratch) {
  const auto directory = scratch / "flipped-weights";
  copy_bundle(source, directory);
  const auto weights = directory / "weights.bin";
  auto bytes = read_all(weights);
  if (bytes.empty()) {
    std::fprintf(stderr, "[flipped_weights] fixture weights.bin is empty\n");
    return false;
  }
  bytes.back() ^= 0x01U;
  write_all(weights, bytes);
  return expect_load_bundle_throws(directory, "flipped_weights");
}

bool run_corrupted_bundle_sha(const std::filesystem::path& source,
                              const std::filesystem::path& scratch) {
  const auto directory = scratch / "corrupted-bundle-sha";
  copy_bundle(source, directory);
  const auto manifest_path = directory / "model_manifest.json";
  auto bytes = read_all(manifest_path);
  std::string manifest(bytes.begin(), bytes.end());
  const std::string key = "\"bundle_sha256\":\"";
  const auto start = manifest.find(key);
  if (start == std::string::npos) {
    std::fprintf(stderr, "[corrupted_bundle_sha] key not found in manifest\n");
    return false;
  }
  const auto value_start = start + key.size();
  const auto value_end = manifest.find('"', value_start);
  if (value_end == std::string::npos || value_end - value_start != 64) {
    std::fprintf(stderr,
                 "[corrupted_bundle_sha] bundle_sha256 value has unexpected shape\n");
    return false;
  }
  // Replace with an obviously wrong hex digest of the same length so canonical
  // JSON structure is preserved and the loader gets past the JSON checks.
  const std::string wrong(64, '0');
  manifest.replace(value_start, 64, wrong);
  write_all(manifest_path, {manifest.begin(), manifest.end()});
  return expect_load_bundle_throws(directory, "corrupted_bundle_sha");
}

bool run_truncated_golden_inputs(const std::filesystem::path& source,
                                 const std::filesystem::path& scratch) {
  const auto directory = scratch / "truncated-golden-inputs";
  copy_bundle(source, directory);
  const auto golden = directory / "golden_inputs.bin";
  auto bytes = read_all(golden);
  if (bytes.size() < 2) {
    std::fprintf(stderr, "[truncated_golden_inputs] fixture too small\n");
    return false;
  }
  bytes.pop_back();
  write_all(golden, bytes);
  return expect_load_bundle_throws(directory, "truncated_golden_inputs");
}

}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: test_bundle_rejection <fixture-bundle>\n");
    return 2;
  }
  const std::filesystem::path fixture(argv[1]);
  if (!std::filesystem::is_directory(fixture)) {
    std::fprintf(stderr,
                 "test_bundle_rejection: fixture bundle missing at %s "
                 "(uv/Python unavailable at configure time?); skipping.\n",
                 fixture.string().c_str());
    return kSkip;
  }
  std::error_code error;
  const auto scratch = std::filesystem::temp_directory_path(error) /
                       "fpgafin-bundle-rejection";
  if (error) {
    std::fprintf(stderr, "cannot resolve temp directory: %s\n",
                 error.message().c_str());
    return 1;
  }
  std::filesystem::remove_all(scratch);
  std::filesystem::create_directories(scratch);
  bool ok = true;
  ok &= run_flipped_weights_last_byte(fixture, scratch);
  ok &= run_corrupted_bundle_sha(fixture, scratch);
  ok &= run_truncated_golden_inputs(fixture, scratch);
  std::filesystem::remove_all(scratch);
  if (!ok) {
    std::fprintf(stderr, "test_bundle_rejection: one or more cases failed\n");
    return 1;
  }
  std::fprintf(stderr, "test_bundle_rejection: 3/3 mutations rejected\n");
  return 0;
}
