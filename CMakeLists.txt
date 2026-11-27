cmake_minimum_required(VERSION 3.20)
project(fpgafin LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

option(FPGAFIN_WARNINGS_AS_ERRORS "Treat project warnings as errors" ON)

# Bundle the C++ tests load. Override with -DFPGAFIN_DEPLOYMENT_BUNDLE=/path.
set(FPGAFIN_DEPLOYMENT_BUNDLE
    "${CMAKE_CURRENT_SOURCE_DIR}/artifacts/fpgafin-smoke-bundle"
    CACHE PATH "Dense-INT8 deployment bundle")

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra)
  if(FPGAFIN_WARNINGS_AS_ERRORS)
    add_compile_options(-Werror)
  endif()
endif()

# MinGW (MSYS2 on Windows): link the C++ runtime statically so executables do
# not load an older libstdc++ DLL that appears earlier on PATH (Git Bash).
if(MINGW)
  add_link_options(-static)
endif()

# Integer reference: bundle loader, MLP and tree inference.
add_library(fpgafin_reference STATIC
  cpp/src/artifact_loader.cpp
  cpp/src/inference.cpp
  cpp/src/tree_inference.cpp)
target_include_directories(fpgafin_reference PUBLIC cpp/include)
target_include_directories(fpgafin_reference SYSTEM PUBLIC third_party)

# Checks a bundle against its golden vectors and prints bit_exact_pass.
add_executable(cpu_reference cpp/apps/cpu_reference.cpp)
target_link_libraries(cpu_reference PRIVATE fpgafin_reference)

# CPU latency of the MLP and tree bundles.
add_executable(model_benchmark cpp/apps/model_benchmark.cpp)
target_link_libraries(model_benchmark PRIVATE fpgafin_reference)

enable_testing()

function(fpgafin_add_test name)
  add_executable(${name} cpp/tests/${name}.cpp)
  target_link_libraries(${name} PRIVATE fpgafin_reference)
  # The tests use <cassert>; keep assertions on in Release builds.
  target_compile_options(${name} PRIVATE -UNDEBUG)
  add_test(NAME ${name} COMMAND ${name} ${ARGN})
  # A test exits with 125 when its bundle is absent.
  set_tests_properties(${name} PROPERTIES SKIP_RETURN_CODE 125)
endfunction()

fpgafin_add_test(test_fixed_arithmetic)
fpgafin_add_test(test_layer_inference)
fpgafin_add_test(test_bundle_conformance "${FPGAFIN_DEPLOYMENT_BUNDLE}")
fpgafin_add_test(test_bundle_rejection "${FPGAFIN_DEPLOYMENT_BUNDLE}")
