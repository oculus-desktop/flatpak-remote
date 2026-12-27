#!/bin/bash
# Build a small widgets program with the SDK extension's tree and run it with the runtime extension's, mounted as apps
# mount them, with no Qt in /usr (the libraries Qt links to are installed, as the Platform provides them).
#   smoke-test.sh <tree> <sdk-tree>      what EXT_TREE_OUT=<dir> qt6/build.sh made: <dir> and <dir>-sdk
# Needs host podman.
set -euo pipefail
tree=$(realpath "${1:?usage: smoke-test.sh <tree> <sdk-tree>}")
sdk=$(realpath "${2:?usage: smoke-test.sh <tree> <sdk-tree>}")
podman run --rm -v "$tree:/ext:ro,z" -v "$sdk:/sdk:ro,z" registry.fedoraproject.org/fedora:45 bash -euc '
dnf -y install cmake gcc-c++ make qt6-qtbase-devel >/dev/null 2>&1
rpm -e --nodeps $(rpm -qa "qt6-*")
rm -rf /usr/lib64/qt6 /usr/include/qt6 /usr/lib64/libQt6*
mkdir -p /usr/lib/sdk /app/extensions /tmp/app
cp -a /sdk /usr/lib/sdk/qt6
cp -a /ext /app/extensions/qt6
cd /tmp/app
cat > CMakeLists.txt <<CM
cmake_minimum_required(VERSION 3.20)
project(smoke CXX)
set(CMAKE_AUTOMOC ON)
find_package(Qt6 REQUIRED COMPONENTS Widgets)
add_executable(smoke main.cpp)
target_link_libraries(smoke Qt6::Widgets)
add_executable(themed themed.cpp)
target_link_libraries(themed Qt6::Widgets)
CM
# the desktop theme loads, and names itself the widget style
cat > themed.cpp <<CPP
#include <QtWidgets>
int main(int argc, char **argv) {
    QApplication app(argc, argv);
    QPushButton button(QStringLiteral("hello"));
    button.show();
    return QApplication::style()->name() == QStringLiteral("oculus") && !button.grab().isNull() ? 0 : 1;
}
CPP
cat > main.cpp <<CPP
#include <QtWidgets>
int main(int argc, char **argv) {
    QApplication app(argc, argv);
    QPushButton button(QStringLiteral("hello"));
    button.show();
    return button.grab().isNull() ? 1 : 0;
}
CPP
CMAKE_PREFIX_PATH=/usr/lib/sdk/qt6 LD_LIBRARY_PATH=/usr/lib/sdk/qt6/lib64 cmake -S . -B build >/dev/null
LD_LIBRARY_PATH=/usr/lib/sdk/qt6/lib64 cmake --build build >/dev/null
rm -rf /usr/lib/sdk/qt6
LD_LIBRARY_PATH=/app/extensions/qt6/lib64 QT_PLUGIN_PATH=/app/extensions/qt6/lib64/qt6/plugins QT_QPA_PLATFORM=offscreen ./build/smoke
LD_LIBRARY_PATH=/app/extensions/qt6/lib64 QT_PLUGIN_PATH=/app/extensions/qt6/lib64/qt6/plugins QT_QPA_PLATFORM=offscreen QT_QPA_PLATFORMTHEME=oculus ./build/themed
echo SMOKE TEST PASSED
'
