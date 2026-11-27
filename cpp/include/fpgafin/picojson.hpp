#pragma once

// picojson with 64-bit integers. Its value copy constructor copies the union member u_ even
// for a null value, whose u_ is never written. GCC on Linux sees that read after inlining
// std::vector::push_back and reports -Wmaybe-uninitialized, which -Werror turns into a build
// failure. The copied bits are never used for a null value, so the warning is silenced for
// picojson alone rather than for the whole build.
#define PICOJSON_USE_INT64
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wmaybe-uninitialized"
#include "picojson/picojson.h"
#pragma GCC diagnostic pop
#else
#include "picojson/picojson.h"
#endif
