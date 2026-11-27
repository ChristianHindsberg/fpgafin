#include "fpgafin/artifact.hpp"
#include "fpgafin/attributes.hpp"
#include "fpgafin/inference.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <fstream>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

#include "fpgafin/picojson.hpp"
#include "picosha2/picosha2.h"

namespace fpgafin {
namespace {

constexpr std::size_t kHeaderBytes = 48;
constexpr std::uint32_t kEndianMarker = 0x01020304U;
constexpr std::size_t kMaximumJsonBytes = 16U * 1024U * 1024U;
constexpr std::size_t kMaximumBinaryBytes = 512U * 1024U * 1024U;
const std::array<std::string, 2> kHeadNames = {
    "fill_probability", "conditional_markout_bps"};

struct BinaryFile {
  std::vector<unsigned char> bytes;
  std::uint64_t records{};
  std::uint64_t scalars{};
};

struct TensorDescriptor {
  std::string name;
  std::string dtype;
  std::vector<std::size_t> shape;
  std::string order;
  std::size_t offset{};
  std::size_t length{};
};

[[noreturn]] void fail(const std::string& message) {
  throw std::runtime_error("deployment bundle: " + message);
}

std::vector<unsigned char> read_file(const std::filesystem::path& path,
                                     std::size_t maximum) {
  std::error_code error;
  const auto size = std::filesystem::file_size(path, error);
  if (error) {
    fail("cannot stat " + path.string() + ": " + error.message());
  }
  if (size > maximum) {
    fail(path.string() + " exceeds its bounded size");
  }
  std::ifstream input(path, std::ios::binary);
  if (!input) {
    fail("cannot open " + path.string());
  }
  std::vector<unsigned char> bytes(static_cast<std::size_t>(size));
  if (!bytes.empty()) {
    input.read(reinterpret_cast<char*>(bytes.data()),
               static_cast<std::streamsize>(bytes.size()));
  }
  if (!input || input.peek() != std::ifstream::traits_type::eof()) {
    fail("short or unstable read from " + path.string());
  }
  return bytes;
}

std::string as_string(const std::vector<unsigned char>& bytes) {
  return std::string(bytes.begin(), bytes.end());
}

std::string digest(const std::vector<unsigned char>& bytes) {
  return picosha2::hash256_hex_string(bytes);
}

std::string digest(const std::string& text) {
  return picosha2::hash256_hex_string(text);
}

std::string canonical_json(const picojson::value& value) {
  // PicoJSON escapes solidus characters; Python's frozen bundle encoder does not.
  const std::string serialized = value.serialize();
  std::string canonical;
  canonical.reserve(serialized.size());
  for (std::size_t index = 0; index < serialized.size(); ++index) {
    if (serialized[index] == '\\' && index + 1 < serialized.size() &&
        serialized[index + 1] == '/') {
      canonical.push_back('/');
      ++index;
    } else {
      canonical.push_back(serialized[index]);
    }
  }
  return canonical;
}

FPGAFIN_NO_DANGLING const picojson::object& as_object(const picojson::value& value,
                                                      const std::string& context) {
  if (!value.is<picojson::object>()) {
    fail(context + " must be an object");
  }
  return value.get<picojson::object>();
}

FPGAFIN_NO_DANGLING const picojson::array& as_array(const picojson::value& value,
                                                    const std::string& context) {
  if (!value.is<picojson::array>()) {
    fail(context + " must be an array");
  }
  return value.get<picojson::array>();
}

FPGAFIN_NO_DANGLING const picojson::value& field(const picojson::object& object,
                                                 const std::string& name,
                                                 const std::string& context) {
  const auto found = object.find(name);
  if (found == object.end()) {
    fail(context + " is missing " + name);
  }
  return found->second;
}

std::string string_field(const picojson::object& object, const std::string& name,
                         const std::string& context) {
  const auto& value = field(object, name, context);
  if (!value.is<std::string>()) {
    fail(context + "." + name + " must be a string");
  }
  return value.get<std::string>();
}

std::int64_t integer_field(const picojson::object& object, const std::string& name,
                           const std::string& context) {
  const auto& value = field(object, name, context);
  if (!value.is<std::int64_t>()) {
    fail(context + "." + name + " must be an integer");
  }
  return value.get<std::int64_t>();
}

std::size_t size_field(const picojson::object& object, const std::string& name,
                       const std::string& context) {
  const auto value = integer_field(object, name, context);
  if (value < 0 || static_cast<std::uint64_t>(value) >
                       std::numeric_limits<std::size_t>::max()) {
    fail(context + "." + name + " is outside the host size range");
  }
  return static_cast<std::size_t>(value);
}

picojson::value parse_json(const std::vector<unsigned char>& bytes,
                           const std::string& context) {
  picojson::value root;
  const std::string text = as_string(bytes);
  const std::string error = picojson::parse(root, text);
  if (!error.empty()) {
    fail(context + " JSON parse failed: " + error);
  }
  if (canonical_json(root) + "\n" != text) {
    fail(context + " is not canonical JSON");
  }
  return root;
}

template <typename Integer>
Integer little_endian(const std::vector<unsigned char>& bytes, std::size_t offset) {
  using Unsigned = typename std::make_unsigned<Integer>::type;
  if (offset > bytes.size() || bytes.size() - offset < sizeof(Integer)) {
    fail("little-endian value exceeds file bounds");
  }
  Unsigned result = 0;
  for (std::size_t index = 0; index < sizeof(Integer); ++index) {
    result |= static_cast<Unsigned>(bytes[offset + index]) << (index * 8U);
  }
  return static_cast<Integer>(result);
}

BinaryFile parse_binary(const std::filesystem::path& path,
                        const std::array<unsigned char, 8>& magic) {
  BinaryFile file{read_file(path, kMaximumBinaryBytes), 0, 0};
  if (file.bytes.size() < kHeaderBytes) {
    fail(path.string() + " has a truncated header");
  }
  if (!std::equal(magic.begin(), magic.end(), file.bytes.begin())) {
    fail(path.string() + " has the wrong magic");
  }
  const auto major = little_endian<std::uint16_t>(file.bytes, 8);
  const auto minor = little_endian<std::uint16_t>(file.bytes, 10);
  const auto header_bytes = little_endian<std::uint32_t>(file.bytes, 12);
  const auto endian = little_endian<std::uint32_t>(file.bytes, 16);
  const auto flags = little_endian<std::uint32_t>(file.bytes, 20);
  file.records = little_endian<std::uint64_t>(file.bytes, 24);
  file.scalars = little_endian<std::uint64_t>(file.bytes, 32);
  const auto payload_bytes = little_endian<std::uint64_t>(file.bytes, 40);
  if (major != 1 || minor != 0 || header_bytes != kHeaderBytes ||
      endian != kEndianMarker || flags != 0) {
    fail(path.string() + " has unsupported binary metadata");
  }
  if (payload_bytes != file.bytes.size() - kHeaderBytes) {
    fail(path.string() + " payload length disagrees with its header");
  }
  return file;
}

std::vector<std::size_t> parse_shape(const picojson::value& value,
                                     const std::string& context) {
  std::vector<std::size_t> shape;
  for (const auto& item : as_array(value, context)) {
    if (!item.is<std::int64_t>() || item.get<std::int64_t>() <= 0) {
      fail(context + " dimensions must be positive integers");
    }
    shape.push_back(static_cast<std::size_t>(item.get<std::int64_t>()));
  }
  if (shape.empty()) {
    fail(context + " cannot be empty");
  }
  return shape;
}

std::size_t checked_product(const std::vector<std::size_t>& shape) {
  std::size_t result = 1;
  for (const auto value : shape) {
    if (value > std::numeric_limits<std::size_t>::max() / result) {
      fail("tensor shape overflows host size");
    }
    result *= value;
  }
  return result;
}

std::size_t dtype_size(const std::string& dtype) {
  if (dtype == "int8" || dtype == "uint8") {
    return 1;
  }
  if (dtype == "int32") {
    return 4;
  }
  if (dtype == "int64") {
    return 8;
  }
  fail("unsupported tensor dtype " + dtype);
}

std::map<std::string, TensorDescriptor> parse_descriptors(
    const picojson::object& manifest, const BinaryFile& weights) {
  const auto& values = as_array(field(manifest, "tensor_descriptors", "manifest"),
                                "manifest.tensor_descriptors");
  if (weights.records != values.size()) {
    fail("weights tensor count disagrees with the manifest");
  }
  std::map<std::string, TensorDescriptor> descriptors;
  std::vector<std::pair<std::size_t, std::size_t>> ranges;
  std::uint64_t scalars = 0;
  for (const auto& value : values) {
    const auto& object = as_object(value, "tensor descriptor");
    TensorDescriptor descriptor;
    descriptor.name = string_field(object, "name", "tensor descriptor");
    descriptor.dtype = string_field(object, "dtype", descriptor.name);
    descriptor.shape = parse_shape(field(object, "shape", descriptor.name),
                                   descriptor.name + ".shape");
    descriptor.order = string_field(object, "order", descriptor.name);
    descriptor.offset = size_field(object, "byte_offset", descriptor.name);
    descriptor.length = size_field(object, "byte_length", descriptor.name);
    const auto count = checked_product(descriptor.shape);
    if (count > std::numeric_limits<std::uint64_t>::max() - scalars) {
      fail("weight scalar count overflows");
    }
    scalars += count;
    const auto element_bytes = dtype_size(descriptor.dtype);
    if (count > std::numeric_limits<std::size_t>::max() / element_bytes) {
      fail(descriptor.name + " tensor byte count overflows host size");
    }
    if (descriptor.offset < kHeaderBytes || descriptor.offset % 8 != 0 ||
        descriptor.length != count * element_bytes ||
        descriptor.offset > weights.bytes.size() ||
        descriptor.length > weights.bytes.size() - descriptor.offset) {
      fail(descriptor.name + " has an invalid byte range");
    }
    if (!descriptors.emplace(descriptor.name, descriptor).second) {
      fail("duplicate tensor descriptor " + descriptor.name);
    }
    ranges.emplace_back(descriptor.offset, descriptor.offset + descriptor.length);
  }
  if (scalars != weights.scalars) {
    fail("weights scalar count disagrees with the manifest");
  }
  std::sort(ranges.begin(), ranges.end());
  std::size_t cursor = kHeaderBytes;
  for (const auto& range : ranges) {
    if (range.first < cursor) {
      fail("tensor byte ranges overlap");
    }
    if (std::any_of(weights.bytes.begin() + static_cast<std::ptrdiff_t>(cursor),
                    weights.bytes.begin() + static_cast<std::ptrdiff_t>(range.first),
                    [](unsigned char value) { return value != 0; })) {
      fail("tensor alignment padding is nonzero");
    }
    cursor = range.second;
  }
  if (std::any_of(weights.bytes.begin() + static_cast<std::ptrdiff_t>(cursor),
                  weights.bytes.end(),
                  [](unsigned char value) { return value != 0; })) {
    fail("trailing tensor padding is nonzero");
  }
  return descriptors;
}

FPGAFIN_NO_DANGLING const TensorDescriptor& tensor(
    const std::map<std::string, TensorDescriptor>& tensors,
    const std::string& name, const std::string& dtype,
    const std::vector<std::size_t>& shape, const std::string& order) {
  const auto found = tensors.find(name);
  if (found == tensors.end()) {
    fail("missing tensor " + name);
  }
  const auto& descriptor = found->second;
  if (descriptor.dtype != dtype || descriptor.shape != shape ||
      descriptor.order != order) {
    fail("tensor contract mismatch for " + name);
  }
  return descriptor;
}

Layer parse_layer(const picojson::object& layer,
                  const std::map<std::string, TensorDescriptor>& tensors,
                  const BinaryFile& weights, bool final) {
  Layer result;
  result.input_width = size_field(layer, "input_width", "quantization layer");
  result.output_width = size_field(layer, "output_width", "quantization layer");
  const auto weight_name = string_field(layer, "weights", "quantization layer");
  const auto bias_name = string_field(layer, "bias", "quantization layer");
  const auto multiplier_name = string_field(
      layer, "requant_multiplier", "quantization layer");
  const auto shift_name = string_field(layer, "requant_shift", "quantization layer");
  const auto& weight = tensor(tensors, weight_name, "int8",
                              {result.input_width, result.output_width},
                              "input_major_output_minor");
  const auto& bias = tensor(tensors, bias_name, "int64", {result.output_width},
                            "contiguous");
  const auto& multiplier = tensor(tensors, multiplier_name, "int32", {1}, "scalar");
  const auto& shift = tensor(tensors, shift_name, "uint8", {1}, "scalar");
  result.weights.reserve(weight.length);
  for (std::size_t index = 0; index < weight.length; ++index) {
    result.weights.push_back(static_cast<std::int8_t>(
        weights.bytes[weight.offset + index]));
  }
  result.biases.reserve(result.output_width);
  for (std::size_t index = 0; index < result.output_width; ++index) {
    result.biases.push_back(little_endian<std::int64_t>(
        weights.bytes, bias.offset + index * sizeof(std::int64_t)));
  }
  result.requant_multiplier = little_endian<std::int32_t>(
      weights.bytes, multiplier.offset);
  result.requant_shift = weights.bytes[shift.offset];
  const auto activation = string_field(layer, "activation", "quantization layer");
  if ((final && activation != "identity") || (!final && activation != "relu")) {
    fail("layer activation order is invalid");
  }
  result.relu = !final;
  if (result.requant_multiplier <= 0 || result.requant_shift > 62) {
    fail("layer requantizer is outside the v1 range");
  }
  return result;
}

Model parse_model(const picojson::object& manifest, const picojson::object& quantization,
                  const std::map<std::string, TensorDescriptor>& tensors,
                  const BinaryFile& weights) {
  if (string_field(quantization, "schema_version", "quantization") !=
      "fpgafin-quantization-v1") {
    fail("unsupported quantization schema");
  }
  const auto& order = as_array(field(quantization, "head_order", "quantization"),
                               "quantization.head_order");
  if (order.size() != kHeadNames.size()) {
    fail("quantization head count is not two");
  }
  const auto& heads = as_object(field(quantization, "heads", "quantization"),
                                "quantization.heads");
  Model model;
  std::set<std::string> referenced;
  std::vector<std::size_t> expected_topology;
  for (std::size_t head_index = 0; head_index < kHeadNames.size(); ++head_index) {
    if (!order[head_index].is<std::string>() ||
        order[head_index].get<std::string>() != kHeadNames[head_index]) {
      fail("quantization head order is invalid");
    }
    const auto& head = as_object(field(heads, kHeadNames[head_index], "heads"),
                                 kHeadNames[head_index]);
    const auto& layers = as_array(field(head, "layers", kHeadNames[head_index]),
                                  kHeadNames[head_index] + ".layers");
    if (layers.empty()) {
      fail(kHeadNames[head_index] + " has no layers");
    }
    std::vector<std::size_t> topology;
    for (std::size_t index = 0; index < layers.size(); ++index) {
      const auto& layer_object = as_object(layers[index], "quantization layer");
      auto layer = parse_layer(layer_object, tensors, weights, index + 1 == layers.size());
      if (index == 0) {
        topology.push_back(layer.input_width);
      } else if (topology.back() != layer.input_width) {
        fail("layer dimensions are discontinuous");
      }
      topology.push_back(layer.output_width);
      for (const auto* key : {"weights", "bias", "requant_multiplier", "requant_shift"}) {
        const auto name = string_field(layer_object, key, "quantization layer");
        if (!referenced.insert(name).second) {
          fail("tensor is referenced more than once: " + name);
        }
      }
      model.heads[head_index].push_back(std::move(layer));
    }
    if (topology.back() != 1) {
      fail("each deployment head must have one output");
    }
    if (head_index == 0) {
      expected_topology = topology;
      model.feature_count = topology.front();
    } else if (topology != expected_topology) {
      fail("deployment head topologies differ");
    }
  }
  if (referenced.size() != tensors.size()) {
    fail("one or more weight tensors are unreferenced");
  }
  const auto& model_json = as_object(field(manifest, "model", "manifest"),
                                     "manifest.model");
  const auto topology_json = parse_shape(field(model_json, "topology", "model"),
                                         "model.topology");
  const auto input_shape = parse_shape(field(model_json, "input_shape", "model"),
                                       "model.input_shape");
  const auto output_shape = parse_shape(field(model_json, "output_shape", "model"),
                                        "model.output_shape");
  const auto& model_head_order = as_array(field(model_json, "head_order", "model"),
                                          "model.head_order");
  if (topology_json != expected_topology || input_shape != std::vector<std::size_t>{
          model.feature_count} || output_shape != std::vector<std::size_t>{2} ||
      model_head_order != order ||
      string_field(model_json, "input_dtype", "model") != "int8" ||
      string_field(model_json, "output_dtype", "model") != "int8") {
    fail("manifest model ABI disagrees with quantization tensors");
  }
  const auto& feature_contract = as_object(
      field(manifest, "feature_contract", "manifest"), "manifest.feature_contract");
  const auto& feature_names = as_array(
      field(feature_contract, "ordered_names", "feature_contract"),
      "feature_contract.ordered_names");
  if (feature_names.size() != model.feature_count ||
      std::any_of(feature_names.begin(), feature_names.end(),
                  [](const picojson::value& value) {
                    return !value.is<std::string>() || value.get<std::string>().empty();
                  })) {
    fail("feature contract does not match the model input");
  }
  return model;
}

void verify_file_table(const std::filesystem::path& path,
                       const picojson::object& manifest) {
  const std::set<std::string> expected = {
      "golden_inputs.bin", "golden_outputs.bin", "model_manifest.json",
      "quantization.json", "weights.bin"};
  std::set<std::string> actual;
  for (const auto& entry : std::filesystem::directory_iterator(path)) {
    actual.insert(entry.path().filename().string());
  }
  if (actual != expected) {
    fail("bundle directory does not contain exactly the five v1 files");
  }
  const auto& files = as_object(field(manifest, "files", "manifest"),
                                "manifest.files");
  if (files.size() != 4) {
    fail("manifest file table does not contain four bound files");
  }
  for (const auto& name : {"golden_inputs.bin", "golden_outputs.bin",
                           "quantization.json", "weights.bin"}) {
    const auto& metadata = as_object(field(files, name, "files"), name);
    const auto bytes = read_file(path / name,
                                 std::string(name).find(".json") != std::string::npos
                                     ? kMaximumJsonBytes
                                     : kMaximumBinaryBytes);
    if (size_field(metadata, "bytes", name) != bytes.size() ||
        string_field(metadata, "sha256", name) != digest(bytes)) {
      fail(std::string(name) + " size or SHA-256 does not match the manifest");
    }
  }
}

void verify_bundle_identity(const picojson::object& manifest) {
  auto unhashed = manifest;
  const auto found = unhashed.find("bundle_sha256");
  if (found == unhashed.end() || !found->second.is<std::string>()) {
    fail("manifest bundle identity is missing");
  }
  const auto expected = found->second.get<std::string>();
  unhashed.erase("bundle_sha256");
  std::string material = "fpgafin-deployment-bundle-v1";
  material.push_back('\0');
  material += canonical_json(picojson::value(unhashed)) + "\n";
  if (digest(material) != expected) {
    fail("manifest bundle identity is incorrect");
  }
}

}  // namespace
}  // namespace fpgafin

namespace fpgafin {

DeploymentBundle load_bundle(const std::filesystem::path& path) {
  if (!std::filesystem::is_directory(path)) {
    fail(path.string() + " is not a directory");
  }
  const auto manifest_bytes = read_file(path / "model_manifest.json", kMaximumJsonBytes);
  const auto manifest_root = parse_json(manifest_bytes, "model_manifest.json");
  const auto& manifest = as_object(manifest_root, "manifest");
  if (string_field(manifest, "schema_version", "manifest") !=
      "fpgafin-deployment-bundle-v1") {
    fail("unsupported deployment bundle schema");
  }
  const auto& binary_format = as_object(field(manifest, "binary_format", "manifest"),
                                        "manifest.binary_format");
  if (integer_field(binary_format, "major", "binary_format") != 1 ||
      integer_field(binary_format, "minor", "binary_format") != 0 ||
      integer_field(binary_format, "header_bytes", "binary_format") !=
          static_cast<std::int64_t>(kHeaderBytes) ||
      string_field(binary_format, "byte_order", "binary_format") != "little") {
    fail("unsupported manifest binary format");
  }
  verify_file_table(path, manifest);
  verify_bundle_identity(manifest);
  const auto quantization_bytes = read_file(path / "quantization.json", kMaximumJsonBytes);
  const auto quantization_root = parse_json(quantization_bytes, "quantization.json");
  const auto& quantization = as_object(quantization_root, "quantization");
  const auto weights = parse_binary(path / "weights.bin",
                                    {'F', 'F', 'W', 'G', 'T', '0', '0', '1'});
  const auto descriptors = parse_descriptors(manifest, weights);
  DeploymentBundle bundle;
  bundle.path = path;
  bundle.bundle_sha256 = string_field(manifest, "bundle_sha256", "manifest");
  const auto& source = as_object(field(manifest, "source_model", "manifest"),
                                 "manifest.source_model");
  if (string_field(source, "schema_version", "manifest.source_model") !=
      "fpgafin-int8-mlp-v1") {
    fail("unsupported source model schema");
  }
  bundle.source_artifact_sha256 = string_field(
      source, "artifact_sha256", "manifest.source_model");
  bundle.model = parse_model(manifest, quantization, descriptors, weights);

  const auto inputs = parse_binary(path / "golden_inputs.bin",
                                   {'F', 'F', 'G', 'I', 'N', '0', '0', '1'});
  const auto outputs = parse_binary(path / "golden_outputs.bin",
                                    {'F', 'F', 'G', 'O', 'U', '0', '0', '1'});
  const auto& golden = as_object(field(manifest, "golden_contract", "manifest"),
                                 "manifest.golden_contract");
  const auto& case_names = as_array(field(golden, "case_names", "golden_contract"),
                                    "golden_contract.case_names");
  if (inputs.records == 0 || inputs.records != outputs.records ||
      inputs.records != case_names.size() ||
      inputs.records > std::numeric_limits<std::uint64_t>::max() /
                           bundle.model.feature_count ||
      inputs.scalars != inputs.records * bundle.model.feature_count ||
      outputs.records > std::numeric_limits<std::uint64_t>::max() / 2 ||
      outputs.scalars != outputs.records * 2 ||
      inputs.bytes.size() != kHeaderBytes + inputs.scalars ||
      outputs.bytes.size() != kHeaderBytes + outputs.scalars) {
    fail("golden vector dimensions disagree");
  }
  bundle.golden_inputs.reserve(static_cast<std::size_t>(inputs.records));
  bundle.golden_outputs.reserve(static_cast<std::size_t>(outputs.records));
  for (std::size_t record = 0; record < inputs.records; ++record) {
    std::vector<std::int8_t> row;
    row.reserve(bundle.model.feature_count);
    for (std::size_t index = 0; index < bundle.model.feature_count; ++index) {
      row.push_back(static_cast<std::int8_t>(
          inputs.bytes[kHeaderBytes + record * bundle.model.feature_count + index]));
    }
    bundle.golden_inputs.push_back(std::move(row));
    bundle.golden_outputs.push_back({
        static_cast<std::int8_t>(outputs.bytes[kHeaderBytes + record * 2]),
        static_cast<std::int8_t>(outputs.bytes[kHeaderBytes + record * 2 + 1])});
  }
  verify_golden_vectors(bundle);
  return bundle;
}

}  // namespace fpgafin
