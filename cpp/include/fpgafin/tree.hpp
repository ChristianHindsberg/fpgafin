#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace fpgafin {

// One node of an exported tree: a comparison (feature <= threshold) or a leaf.
struct TreeNode {
  bool leaf{};
  std::int64_t value{};      // leaf value in 2**-output_shift output LSBs
  int feature{};
  int threshold{};           // INT8 comparison constant, -129..127
  int left{};
  int right{};
};

struct TreeHead {
  std::int64_t bias{};
  int output_shift{};
  std::vector<std::vector<TreeNode>> trees;
};

struct TreeModel {
  std::size_t feature_count{};
  std::array<TreeHead, 2> heads;   // fill_probability, conditional_markout_bps
};

struct TreeBundle {
  std::string bundle_sha256;
  std::string source_artifact_sha256;
  TreeModel model;
  std::vector<std::vector<std::int8_t>> golden_inputs;
  std::vector<std::array<std::int8_t, 2>> golden_outputs;
};

// Exact integer evaluation (src/deployment/tree.py, tree_student_reference).
std::array<std::int8_t, 2> infer_tree(const TreeModel& model,
                                      const std::vector<std::int8_t>& input);

// Loads an fpgafin-tree-bundle-v1 directory, verifies every file hash and the
// bundle identity, and replays every golden vector; throws on any mismatch.
TreeBundle load_tree_bundle(const std::filesystem::path& path);

}  // namespace fpgafin
