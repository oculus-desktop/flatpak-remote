#!/bin/bash
# Configure and build CEF's wrapper and a program against the SDK extension's tree, then check that everything libcef
# links to is found with the runtime extension's tree and no CEF in /usr.
#   smoke-test.sh <tree> <sdk-tree>      what EXT_TREE_OUT=<dir> cef/build.sh made: <dir> and <dir>-sdk
# Needs host podman.
set -euo pipefail
tree=$(realpath "${1:?usage: smoke-test.sh <tree> <sdk-tree>}")
sdk=$(realpath "${2:?usage: smoke-test.sh <tree> <sdk-tree>}")
podman run --rm -v "$tree:/ext:ro,z" -v "$sdk:/sdk:ro,z" registry.fedoraproject.org/fedora:45 bash -euc '
dnf -y install cmake gcc-c++ make cef >/dev/null 2>&1
rpm -e --nodeps cef
rm -rf /usr/lib64/cef
mkdir -p /usr/lib/sdk /app/extensions /tmp/app
cp -a /sdk /usr/lib/sdk/cef
cp -a /ext /app/extensions/cef
cd /tmp/app
cat > CMakeLists.txt <<CM
cmake_minimum_required(VERSION 3.21)
project(smoke CXX)
list(APPEND CMAKE_MODULE_PATH /usr/lib/sdk/cef/share/cmake/Modules)
find_package(CEF REQUIRED)
add_executable(smoke main.cpp)
target_include_directories(smoke PRIVATE \${CEF_INCLUDE_DIRS})
target_link_libraries(smoke PRIVATE \${CEF_LIBRARIES})
CM
cat > main.cpp <<CPP
#include "include/cef_app.h"
int main(int argc, char **argv) {
    CefMainArgs args(argc, argv);
    return CefExecuteProcess(args, nullptr, nullptr) >= 0;
}
CPP
cmake -S . -B build >/dev/null
LD_LIBRARY_PATH=/usr/lib/sdk/cef/lib64/cef cmake --build build -j8 >/dev/null
rm -rf /usr/lib/sdk/cef
if LD_LIBRARY_PATH=/app/extensions/cef/lib64 ldd /app/extensions/cef/lib64/libcef.so | grep "not found"; then exit 1; fi
echo SMOKE TEST PASSED
'
