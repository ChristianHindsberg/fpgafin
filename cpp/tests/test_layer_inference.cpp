// Layer-level agreement tests for fpgafin::infer_layer.
//
// Each Layer is hand-constructed so the expected int8 output can be derived by
// hand. Together they exercise every arithmetic branch: signed multiply-add,
// requantize with shift 0 and shift 62 (round-half-away-from-zero), ReLU vs
// identity, int8 saturation at +127 and -128, and saturating_add against
// int64 MAX/MIN on the accumulator.

#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <vector>

#include "fpgafin/artifact.hpp"
#include "fpgafin/inference.hpp"

namespace {

constexpr std::int64_t kInt64Max = std::numeric_limits<std::int64_t>::max();
constexpr std::int64_t kInt64Min = std::numeric_limits<std::int64_t>::min();

// Layer arithmetic: acc[col] = bias[col] + sum_row(input[row] * weight[row,col]);
// out = saturate_int8( maybe_relu( rounded_shift(acc * mult, shift) ) ).
//
// Weight layout is input_major_output_minor, i.e. weights[row*out_w + col].

fpgafin::Layer make_layer(std::size_t in_w, std::size_t out_w,
                          std::vector<std::int8_t> weights,
                          std::vector<std::int64_t> biases,
                          std::int32_t multiplier, std::uint8_t shift,
                          bool relu) {
  fpgafin::Layer layer;
  layer.input_width = in_w;
  layer.output_width = out_w;
  layer.weights = std::move(weights);
  layer.biases = std::move(biases);
  layer.requant_multiplier = multiplier;
  layer.requant_shift = shift;
  layer.relu = relu;
  return layer;
}

// Case 1: identity activation, shift=0, multiplier=1. Exercises the plain
// multiply-add and int8 saturation at +127 and -128.
void test_identity_shift0_int8_clamps_both_sides() {
  // input=[10, -5], out_w=4.
  // acc[0] =  0 + 10* 1 + (-5)* 5 = -15  -> -15    (no clamp)
  // acc[1] =  100 + 10* 2 + (-5)* 6 = 90 ->  90    (no clamp)
  // acc[2] =  200 + 10* 3 + (-5)* 7 = 195 -> 127   (positive clamp)
  // acc[3] = -200 + 10* 4 + (-5)* 8 = -200 -> -128 (negative clamp)
  const auto layer = make_layer(
      /*in_w=*/2, /*out_w=*/4,
      /*weights=*/{1, 2, 3, 4,
                   5, 6, 7, 8},
      /*biases=*/{0, 100, 200, -200},
      /*multiplier=*/1, /*shift=*/0, /*relu=*/false);
  const auto out = fpgafin::infer_layer(layer, {10, -5});
  const std::vector<std::int8_t> expected{-15, 90, 127, -128};
  assert(out == expected);
}

// Case 2: ReLU zero-clips negative accumulators and leaves positives alone.
void test_relu_zeros_negative_and_keeps_positive() {
  // input=[10, -5], out_w=2.
  // acc[0] = -300 + 10*1 + (-5)*5 = -315 -> requant -> -315 -> relu 0 -> 0
  // acc[1] =  100 + 10*2 + (-5)*6 =   90 -> requant ->   90 -> relu 90 -> 90
  const auto layer = make_layer(
      /*in_w=*/2, /*out_w=*/2,
      /*weights=*/{1, 2,
                   5, 6},
      /*biases=*/{-300, 100},
      /*multiplier=*/1, /*shift=*/0, /*relu=*/true);
  const auto out = fpgafin::infer_layer(layer, {10, -5});
  const std::vector<std::int8_t> expected{0, 90};
  assert(out == expected);
}

// Case 3: shift=62 exercises the round-half-away-from-zero path at the
// maximum permitted shift. Also checks both signs.
void test_shift_62_ties_away_from_zero_both_signs() {
  // Two output columns; both use multiplier=1 so acc == 128-bit product input.
  // acc[0] = 1<<62; rounded_shift(1<<62, 62) = 1  -> int8 output = 1
  // acc[1] = -(1<<62); rounded_shift(-(1<<62), 62) = -1 -> int8 output = -1
  const std::int64_t bias_positive = static_cast<std::int64_t>(1) << 62;
  const std::int64_t bias_negative = -(static_cast<std::int64_t>(1) << 62);
  const auto layer = make_layer(
      /*in_w=*/1, /*out_w=*/2,
      /*weights=*/{0, 0},
      /*biases=*/{bias_positive, bias_negative},
      /*multiplier=*/1, /*shift=*/62, /*relu=*/false);
  const auto out = fpgafin::infer_layer(layer, {0});
  const std::vector<std::int8_t> expected{1, -1};
  assert(out == expected);
}

// Case 4: bias at INT64_MAX plus a positive product must saturate the
// accumulator to INT64_MAX, then the int8 clamp gives +127.
void test_saturating_add_positive_overflow_clamps_to_127() {
  const auto layer = make_layer(
      /*in_w=*/1, /*out_w=*/1,
      /*weights=*/{1},
      /*biases=*/{kInt64Max},
      /*multiplier=*/1, /*shift=*/0, /*relu=*/false);
  const auto out = fpgafin::infer_layer(layer, {1});
  // Accumulator saturates to INT64_MAX; requantize(INT64_MAX, 1, 0) == INT64_MAX;
  // saturate_int8(INT64_MAX) == 127.
  const std::vector<std::int8_t> expected{127};
  assert(out == expected);
}

// Case 5: bias at INT64_MIN plus a negative product must saturate the
// accumulator to INT64_MIN, then the int8 clamp gives -128.
void test_saturating_add_negative_overflow_clamps_to_minus_128() {
  const auto layer = make_layer(
      /*in_w=*/1, /*out_w=*/1,
      /*weights=*/{-1},
      /*biases=*/{kInt64Min},
      /*multiplier=*/1, /*shift=*/0, /*relu=*/false);
  const auto out = fpgafin::infer_layer(layer, {1});
  const std::vector<std::int8_t> expected{-128};
  assert(out == expected);
}

// Sanity: fpgafin::infer runs both heads and returns two int8 values.
void test_infer_runs_both_heads() {
  fpgafin::Model model;
  model.feature_count = 1;
  // Head 0: pass-through *1 -> saturate. input=10 -> 10.
  model.heads[0].push_back(make_layer(1, 1, {1}, {0}, 1, 0, false));
  // Head 1: negate. input=10 -> -10.
  model.heads[1].push_back(make_layer(1, 1, {-1}, {0}, 1, 0, false));
  const auto out = fpgafin::infer(model, {10});
  const std::array<std::int8_t, 2> expected{10, -10};
  assert(out == expected);
}

}  // namespace

int main() {
  test_identity_shift0_int8_clamps_both_sides();
  test_relu_zeros_negative_and_keeps_positive();
  test_shift_62_ties_away_from_zero_both_signs();
  test_saturating_add_positive_overflow_clamps_to_127();
  test_saturating_add_negative_overflow_clamps_to_minus_128();
  test_infer_runs_both_heads();
  std::fprintf(stderr, "test_layer_inference: 6/6 cases passed\n");
  return 0;
}
