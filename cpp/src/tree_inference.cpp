#include "fpgafin/tree.hpp"

#include <algorithm>
#include <cstring>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>

#include "fpgafin/picojson.hpp"
#include "picosha2/picosha2.h"

namespace fpgafin {
namespace {

constexpr std::size_t kHeaderBytes = 48;
constexpr const char* kBundleSchema = "fpgafin-tree-bundle-v1";
constexpr const char* kSourceSchema = "fpgafin-int8-tree-v1";
constexpr std::int64_t kAccumulatorLimit = (std::int64_t{1} << 31) - 1;

[[noreturn]] void fail(const std::string& message) {
  throw std::runtime_error("tree bundle: " + message);
}

std::string read_text(const std::filesystem::path& path) {
  std::ifstream stream(path, std::ios::binary);
  if (!stream) fail("cannot read " + path.string());
  return std::string(std::istreambuf_iterator<char>(stream), {});
}

std::string digest(const std::string& bytes) {
  return picosha2::hash256_hex_string(bytes.begin(), bytes.end());
}

picojson::value parse(const std::string& text, const std::string& what) {
  picojson::value value;
  const auto error = picojson::parse(value, text);
  if (!error.empty()) fail(what + ": " + error);
  return value;
}

const picojson::value& field(const picojson::object& object, const std::string& key) {
  const auto found = object.find(key);
  if (found == object.end()) fail("missing field " + key);
  return found->second;
}

std::int64_t integer(const picojson::value& value, const std::string& what) {
  if (!value.is<std::int64_t>()) fail(what + " is not an integer");
  return value.get<std::int64_t>();
}

// Canonical JSON as written by Python (sorted keys, compact, no escaped
// solidus): picojson sorts keys and is compact but escapes '/'.
std::string canonical(const picojson::value& value) {
  const std::string serialized = value.serialize();
  std::string out;
  out.reserve(serialized.size() + 1);
  for (std::size_t index = 0; index < serialized.size(); ++index) {
    if (serialized[index] == '\\' && index + 1 < serialized.size() &&
        serialized[index + 1] == '/') {
      out.push_back('/');
      ++index;
    } else {
      out.push_back(serialized[index]);
    }
  }
  return out + "\n";
}

TreeHead parse_head(const picojson::object& head, std::size_t width) {
  if (field(head, "kind").to_str() != "tree_ensemble") fail("head is not a tree ensemble");
  TreeHead out;
  out.bias = integer(field(head, "bias"), "bias");
  out.output_shift = static_cast<int>(integer(field(head, "output_shift"), "output_shift"));
  if (out.output_shift < 0 || out.output_shift > 20) fail("output shift out of range");
  std::int64_t bound = out.bias < 0 ? -out.bias : out.bias;
  const picojson::array trees = field(head, "trees").get<picojson::array>();
  for (const auto& tree_value : trees) {
    const picojson::value nodes_value = field(tree_value.get<picojson::object>(), "nodes");
    std::vector<TreeNode> nodes;
    std::int64_t tree_bound = 0;
    for (const auto& node_value : nodes_value.get<picojson::array>()) {
      const auto& node = node_value.get<picojson::object>();
      TreeNode parsed;
      if (node.count("leaf")) {
        parsed.leaf = true;
        parsed.value = integer(field(node, "leaf"), "leaf");
        tree_bound = std::max(tree_bound, parsed.value < 0 ? -parsed.value : parsed.value);
      } else {
        parsed.feature = static_cast<int>(integer(field(node, "feature"), "feature"));
        parsed.threshold = static_cast<int>(integer(field(node, "threshold"), "threshold"));
        parsed.left = static_cast<int>(integer(field(node, "left"), "left"));
        parsed.right = static_cast<int>(integer(field(node, "right"), "right"));
      }
      nodes.push_back(parsed);
    }
    for (std::size_t index = 0; index < nodes.size(); ++index) {
      const auto& node = nodes[index];
      if (node.leaf) continue;
      if (node.feature < 0 || static_cast<std::size_t>(node.feature) >= width ||
          node.threshold < -129 || node.threshold > 127 ||
          node.left <= static_cast<int>(index) || node.right <= static_cast<int>(index) ||
          static_cast<std::size_t>(node.left) >= nodes.size() ||
          static_cast<std::size_t>(node.right) >= nodes.size()) {
        fail("invalid node");
      }
    }
    if (nodes.empty()) fail("empty tree");
    bound += tree_bound;
    out.trees.push_back(std::move(nodes));
  }
  if (out.trees.empty() || bound > kAccumulatorLimit) fail("tree bounds exceeded");
  return out;
}

std::vector<std::int8_t> read_golden(const std::filesystem::path& path, const char* magic,
                                     std::uint64_t& records) {
  const auto bytes = read_text(path);
  if (bytes.size() < kHeaderBytes || std::memcmp(bytes.data(), magic, 8) != 0) {
    fail("bad header in " + path.filename().string());
  }
  std::uint32_t header_size{};
  std::uint64_t scalars{}, payload{};
  std::memcpy(&header_size, bytes.data() + 12, 4);
  std::memcpy(&records, bytes.data() + 24, 8);
  std::memcpy(&scalars, bytes.data() + 32, 8);
  std::memcpy(&payload, bytes.data() + 40, 8);
  if (header_size != kHeaderBytes || payload != bytes.size() - kHeaderBytes ||
      scalars != payload) {
    fail("inconsistent header in " + path.filename().string());
  }
  std::vector<std::int8_t> values(payload);
  std::memcpy(values.data(), bytes.data() + kHeaderBytes, payload);
  return values;
}

}  // namespace

std::array<std::int8_t, 2> infer_tree(const TreeModel& model,
                                      const std::vector<std::int8_t>& input) {
  if (input.size() != model.feature_count) fail("input width mismatch");
  std::array<std::int8_t, 2> out{};
  for (std::size_t head_index = 0; head_index < 2; ++head_index) {
    const auto& head = model.heads[head_index];
    std::int64_t accumulator = head.bias;
    for (const auto& nodes : head.trees) {
      std::size_t index = 0;
      while (!nodes[index].leaf) {
        const auto& node = nodes[index];
        index = static_cast<std::size_t>(input[node.feature] <= node.threshold ? node.left
                                                                               : node.right);
      }
      accumulator += nodes[index].value;
    }
    std::int64_t magnitude = accumulator < 0 ? -accumulator : accumulator;
    if (head.output_shift) {
      magnitude = (magnitude + (std::int64_t{1} << (head.output_shift - 1))) >>
                  head.output_shift;
    }
    std::int64_t value = accumulator < 0 ? -magnitude : magnitude;
    value = std::max<std::int64_t>(-128, std::min<std::int64_t>(127, value));
    out[head_index] = static_cast<std::int8_t>(value);
  }
  return out;
}

TreeBundle load_tree_bundle(const std::filesystem::path& path) {
  const auto manifest_text = read_text(path / "model_manifest.json");
  const auto manifest_value = parse(manifest_text, "manifest");
  const auto& manifest = manifest_value.get<picojson::object>();
  if (field(manifest, "schema_version").to_str() != kBundleSchema) fail("unsupported schema");
  const picojson::object files = field(manifest, "files").get<picojson::object>();
  for (const auto& entry : files) {
    const auto bytes = read_text(path / entry.first);
    const auto& record = entry.second.get<picojson::object>();
    if (static_cast<std::int64_t>(bytes.size()) != integer(field(record, "bytes"), "bytes") ||
        digest(bytes) != field(record, "sha256").to_str()) {
      fail(entry.first + " hash mismatch");
    }
  }
  picojson::object identity = manifest;
  const std::string bundle_sha = field(manifest, "bundle_sha256").to_str();
  identity.erase("bundle_sha256");
  std::string keyed = std::string(kBundleSchema) + std::string(1, '\0') +
                      canonical(picojson::value(identity));
  if (digest(keyed) != bundle_sha) fail("bundle identity mismatch");

  const auto model_value = parse(read_text(path / "model.json"), "model");
  const auto& artifact = model_value.get<picojson::object>();
  if (field(artifact, "schema_version").to_str() != kSourceSchema) fail("bad source schema");
  TreeBundle bundle;
  bundle.bundle_sha256 = bundle_sha;
  bundle.source_artifact_sha256 = field(artifact, "artifact_sha256").to_str();
  bundle.model.feature_count = field(artifact, "feature_names").get<picojson::array>().size();
  const picojson::object heads = field(artifact, "heads").get<picojson::object>();
  bundle.model.heads[0] = parse_head(field(heads, "fill_probability").get<picojson::object>(),
                                     bundle.model.feature_count);
  bundle.model.heads[1] = parse_head(
      field(heads, "conditional_markout_bps").get<picojson::object>(),
      bundle.model.feature_count);

  std::uint64_t input_records{}, output_records{};
  const auto inputs = read_golden(path / "golden_inputs.bin", "FFGIN001", input_records);
  const auto outputs = read_golden(path / "golden_outputs.bin", "FFGOU001", output_records);
  const auto width = bundle.model.feature_count;
  if (input_records != output_records || inputs.size() != input_records * width ||
      outputs.size() != output_records * 2) {
    fail("golden shapes disagree");
  }
  for (std::uint64_t record = 0; record < input_records; ++record) {
    std::vector<std::int8_t> row(inputs.begin() + static_cast<long>(record * width),
                                 inputs.begin() + static_cast<long>((record + 1) * width));
    const auto got = infer_tree(bundle.model, row);
    const std::array<std::int8_t, 2> expected{outputs[record * 2], outputs[record * 2 + 1]};
    if (got != expected) fail("golden case " + std::to_string(record) + " mismatch");
    bundle.golden_inputs.push_back(std::move(row));
    bundle.golden_outputs.push_back(expected);
  }
  return bundle;
}

}  // namespace fpgafin
