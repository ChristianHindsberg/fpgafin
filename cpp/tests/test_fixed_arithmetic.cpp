// Unit tests for the header-only fixed-arithmetic primitives.
//
// These tests are self-contained: they use plain <cassert>, exercise the
// inline primitives directly, and depend on nothing but fpgafin_reference's
// public headers. They must pass under -O0, -O2, and ASan+UBSan.

#include <cassert>
#include <cstdint>
#include <cstdio>
#include <limits>

#include "fpgafin/fixed_arithmetic.hpp"

namespace {

constexpr std::int64_t kInt64Max = std::numeric_limits<std::int64_t>::max();
constexpr std::int64_t kInt64Min = std::numeric_limits<std::int64_t>::min();

void test_saturating_add_no_overflow() {
  assert(fpgafin::saturating_add(0, 0) == 0);
  assert(fpgafin::saturating_add(1, -1) == 0);
  assert(fpgafin::saturating_add(1234567, 7654321) == 1234567 + 7654321);
  assert(fpgafin::saturating_add(-500, 300) == -200);
  assert(fpgafin::saturating_add(kInt64Max, 0) == kInt64Max);
  assert(fpgafin::saturating_add(kInt64Min, 0) == kInt64Min);
}

void test_saturating_add_positive_overflow() {
  assert(fpgafin::saturating_add(kInt64Max, 1) == kInt64Max);
  assert(fpgafin::saturating_add(kInt64Max, kInt64Max) == kInt64Max);
  assert(fpgafin::saturating_add(kInt64Max - 5, 10) == kInt64Max);
  // Boundary: max + max_negative_that_still_fits equals max exactly.
  assert(fpgafin::saturating_add(kInt64Max, -1) == kInt64Max - 1);
}

void test_saturating_add_negative_overflow() {
  assert(fpgafin::saturating_add(kInt64Min, -1) == kInt64Min);
  assert(fpgafin::saturating_add(kInt64Min, kInt64Min) == kInt64Min);
  assert(fpgafin::saturating_add(kInt64Min + 5, -10) == kInt64Min);
  // Boundary: min + 1 does not saturate.
  assert(fpgafin::saturating_add(kInt64Min, 1) == kInt64Min + 1);
}

void test_rounded_shift_shift0_is_identity() {
  assert(fpgafin::rounded_shift(0, 0) == 0);
  assert(fpgafin::rounded_shift(42, 0) == 42);
  assert(fpgafin::rounded_shift(-42, 0) == -42);
  assert(fpgafin::rounded_shift(static_cast<__int128>(kInt64Max), 0) == kInt64Max);
  assert(fpgafin::rounded_shift(static_cast<__int128>(kInt64Min), 0) == kInt64Min);
}

void test_rounded_shift_ties_away_from_zero_positive() {
  // 5 >> 1 with ties-away rounding == 3 (5/2 = 2.5, rounds up).
  assert(fpgafin::rounded_shift(5, 1) == 3);
  // 4 >> 1 == 2 (exact).
  assert(fpgafin::rounded_shift(4, 1) == 2);
  // 3 >> 1 == 2 (1.5 -> 2).
  assert(fpgafin::rounded_shift(3, 1) == 2);
  // 1 >> 1 == 1 (0.5 -> 1 ties away).
  assert(fpgafin::rounded_shift(1, 1) == 1);
}

void test_rounded_shift_ties_away_from_zero_negative() {
  // -5 >> 1 with ties-away rounding == -3.
  assert(fpgafin::rounded_shift(-5, 1) == -3);
  assert(fpgafin::rounded_shift(-4, 1) == -2);
  assert(fpgafin::rounded_shift(-3, 1) == -2);
  assert(fpgafin::rounded_shift(-1, 1) == -1);
}

void test_rounded_shift_large_shift() {
  // shift=62 on a value near 2^62: (2^62) >> 62 with ties-away == 1.
  const __int128 value = static_cast<__int128>(1) << 62;
  assert(fpgafin::rounded_shift(value, 62) == 1);
  assert(fpgafin::rounded_shift(-value, 62) == -1);
  // (2^62 - 1) >> 62 with ties-away: magnitude = 2^62 - 1, half = 2^61.
  //   (2^62 - 1 + 2^61) >> 62 = (3*2^61 - 1) >> 62 = 1.
  assert(fpgafin::rounded_shift(value - 1, 62) == 1);
  // A value strictly below the tie point rounds to 0.
  assert(fpgafin::rounded_shift(static_cast<__int128>(1) << 60, 62) == 0);
}

void test_rounded_shift_saturates_to_int64_range() {
  // A 128-bit product that would exceed int64 range must be clamped.
  const __int128 huge = (static_cast<__int128>(1) << 100);
  assert(fpgafin::rounded_shift(huge, 0) == kInt64Max);
  assert(fpgafin::rounded_shift(-huge, 0) == kInt64Min);
}

void test_saturate_int8_clamps() {
  assert(fpgafin::saturate_int8(0) == 0);
  assert(fpgafin::saturate_int8(127) == 127);
  assert(fpgafin::saturate_int8(-128) == -128);
  assert(fpgafin::saturate_int8(128) == 127);
  assert(fpgafin::saturate_int8(-129) == -128);
  assert(fpgafin::saturate_int8(1'000'000) == 127);
  assert(fpgafin::saturate_int8(-1'000'000) == -128);
  assert(fpgafin::saturate_int8(kInt64Max) == 127);
  assert(fpgafin::saturate_int8(kInt64Min) == -128);
}

void test_requantize_composes_product_and_shift() {
  // requantize(accumulator, multiplier, shift) == rounded_shift(acc*mult, shift).
  assert(fpgafin::requantize(1000, 1, 0) == 1000);
  assert(fpgafin::requantize(1000, 3, 1) == 1500);      // 3000 >> 1 = 1500 exact
  assert(fpgafin::requantize(1001, 3, 1) == 1502);      // 3003 >> 1: 1501.5 -> 1502
  assert(fpgafin::requantize(-1001, 3, 1) == -1502);
  // Multiplier * accumulator overflows int64 but the int128 product is preserved.
  const std::int64_t big_accumulator = kInt64Max / 2;
  const std::int32_t big_multiplier = 3;
  // exact product: (kInt64Max/2)*3, shifted right by 2 gives roughly 3*kInt64Max/8.
  const __int128 expected_product = static_cast<__int128>(big_accumulator) *
                                    static_cast<__int128>(big_multiplier);
  assert(fpgafin::requantize(big_accumulator, big_multiplier, 2) ==
         fpgafin::rounded_shift(expected_product, 2));
}

}  // namespace

int main() {
  test_saturating_add_no_overflow();
  test_saturating_add_positive_overflow();
  test_saturating_add_negative_overflow();
  test_rounded_shift_shift0_is_identity();
  test_rounded_shift_ties_away_from_zero_positive();
  test_rounded_shift_ties_away_from_zero_negative();
  test_rounded_shift_large_shift();
  test_rounded_shift_saturates_to_int64_range();
  test_saturate_int8_clamps();
  test_requantize_composes_product_and_shift();
  std::fprintf(stderr, "test_fixed_arithmetic: 10/10 cases passed\n");
  return 0;
}
