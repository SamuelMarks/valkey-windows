Valkey (Microsoft Visual Studio Out-of-Tree Native Releases)
============================================================

[![License](https://img.shields.io/badge/license-Apache--2.0%20OR%20MIT-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![CI](https://github.com/SamuelMarks/valkey-windows/actions/workflows/release.yml/badge.svg)](https://github.com/SamuelMarks/valkey-windows/actions/workflows/release.yml)
[![Doc Coverage](https://img.shields.io/badge/doc%20coverage-100%25-brightgreen.svg)](#)
[![Test Coverage](https://img.shields.io/badge/test%20coverage-100%25-brightgreen.svg)](#)

This repository provides **zero-patch, out-of-tree native Windows builds** of [Valkey](https://github.com/valkey-io/valkey) using the Microsoft Visual C++ (MSVC) toolchain, [auto-win-msvc](https://github.com/SamuelMarks/auto-win-msvc), and `cdd-c-transform`.

## Architecture: Zero-Patch Out-of-Tree Compilation

Instead of applying fragile `.patch` or `.diff` files to upstream Valkey:
- **Pristine Upstream Tree:** Upstream `valkey` remains 100% unmodified (`git status --porcelain` empty before, during, and after configure, build, and CTest execution).
- **Automated CST Lowering (`cdd-c-transform`):** `auto_win_msvc_transform_sources` transforms all upstream Valkey and `deps/*` C translation units and headers out-of-tree under `${CMAKE_BINARY_DIR}/valkey_gen`.
- **Native Windows Polyfills (`auto-win-msvc`):** Consumed via CMake `FetchContent` (auto-detecting a sibling `../auto-win-msvc` checkout when present), providing native Win32/Winsock2 and `wepoll` (`linux-epoll`) implementations.

## Building Locally

1. Clone `valkey`, `auto-win-msvc`, and `valkey-windows` side-by-side:
   ```cmd
   git clone --branch 9.1.3 https://github.com/valkey-io/valkey.git
   git clone https://github.com/SamuelMarks/auto-win-msvc.git
   git clone https://github.com/SamuelMarks/valkey-windows.git
   ```
2. Configure and build out-of-tree from `valkey-windows`:
   ```cmd
   cd valkey-windows
   cmake -S . -B build_msvc -A x64 -DBUILD_TESTING=ON
   cmake --build build_msvc --config Release -j4
   ctest --test-dir build_msvc -C Release --output-on-failure
   ```

## License

Licensed under either of

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE) or <https://www.apache.org/licenses/LICENSE-2.0>)
- MIT license ([LICENSE-MIT](LICENSE-MIT) or <https://opensource.org/licenses/MIT>)

at your option.
