#pragma once

// FPGAFIN_NO_DANGLING marks a function that returns a reference into one of
// its arguments (for example a JSON value or a map), never into a temporary.
// GCC 13+ -Wdangling-reference otherwise assumes the reference may bind to a
// temporary std::string argument and, with -Werror, fails the build. Compilers
// without gnu::no_dangling (older GCC, Clang, icpx) see nothing.
#if defined(__has_cpp_attribute)
#if __has_cpp_attribute(gnu::no_dangling)
#define FPGAFIN_NO_DANGLING [[gnu::no_dangling]]
#endif
#endif
#ifndef FPGAFIN_NO_DANGLING
#define FPGAFIN_NO_DANGLING
// GCC 13 introduced -Wdangling-reference but not gnu::no_dangling (added in
// GCC 14; see the GCC 14 release notes and GCC bug 107532). It flags every call
// to a reference-returning helper that is passed a temporary std::string or
// std::vector argument, even though the returned reference points into the
// lvalue container argument. Every such call site in this repository passes an
// lvalue container, so the warning is disabled for the translation units that
// include this header; GCC 14+ uses the attribute above instead.
#if defined(__GNUC__) && !defined(__clang__) && __GNUC__ == 13
#pragma GCC diagnostic ignored "-Wdangling-reference"
#endif
#endif
