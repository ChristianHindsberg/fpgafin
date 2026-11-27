#pragma once

// Header-only fixed-width integer primitives for the CPU oracle. Bit-exact
// with the Python reference and RTL golden vectors. No exceptions, no heap allocation, no <iostream>/<vector>.

#include <cstdint>
#include <limits>

#if !defined(__SIZEOF_INT128__)
#error "fpgafin requires a compiler that provides __int128 (GCC/Clang extension)"
#else
static_assert(sizeof(__int128) == 16,
              "fpgafin requires __int128 to be exactly 16 bytes");
#endif

namespace fpgafin {

// Saturating add over int64. Matches Python `_saturate_int64`.
inline std::int64_t saturating_add(std::int64_t left, std::int64_t right) noexcept {
  if (right > 0 && left > std::numeric_limits<std::int64_t>::max() - right) {
    return std::numeric_limits<std::int64_t>::max();
  }
  if (right < 0 && left < std::numeric_limits<std::int64_t>::min() - right) {
    return std::numeric_limits<std::int64_t>::min();
  }
  return left + right;
}

// Round-half-away-from-zero arithmetic right shift on a 128-bit signed value,
// clamped to int64. Matches Python `_round_half_away_from_zero` composed with
// the int64 saturating clamp.
inline std::int64_t rounded_shift(__int128 value, std::uint8_t shift) noexcept {
  const __int128 magnitude = value >= 0 ? value : -value;
  const __int128 half = shift == 0 ? 0 : (static_cast<__int128>(1) << (shift - 1));
  const __int128 rounded = (magnitude + half) >> shift;
  const __int128 signed_result = value >= 0 ? rounded : -rounded;
  if (signed_result > std::numeric_limits<std::int64_t>::max()) {
    return std::numeric_limits<std::int64_t>::max();
  }
  if (signed_result < std::numeric_limits<std::int64_t>::min()) {
    return std::numeric_limits<std::int64_t>::min();
  }
  return static_cast<std::int64_t>(signed_result);
}

// Fused (accumulator * multiplier) requantize with ties-away rounding. The
// multiplier is treated as a signed 32-bit value; the intermediate widens to
// int128 to hold the full product before the arithmetic shift.
inline std::int64_t requantize(std::int64_t accumulator, std::int32_t multiplier,
                               std::uint8_t shift) noexcept {
  const __int128 product = static_cast<__int128>(accumulator) *
                           static_cast<__int128>(multiplier);
  return rounded_shift(product, shift);
}

// Clamp to the signed int8 range and narrow.
inline std::int8_t saturate_int8(std::int64_t value) noexcept {
  if (value > 127) {
    return static_cast<std::int8_t>(127);
  }
  if (value < -128) {
    return static_cast<std::int8_t>(-128);
  }
  return static_cast<std::int8_t>(value);
}

}  // namespace fpgafin
