#!/usr/bin/env python3
"""Pre-commit build and test runner for out-of-tree MSVC / Wine environments.

Provides multi-platform automation for building and testing Valkey Windows artifacts
out-of-tree without modifying upstream ``valkey`` or vendoring ``auto-win-msvc``:
- Verifies zero-patch and zero-vendoring layout before running builds or tests.
- Uses native MSVC toolchain if running on Windows.
- Uses Wine-based MSVC toolchain with isolated ``WINEPREFIX`` on POSIX/macOS/Linux.
- Gracefully skips if required toolchains are not available.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Mapping, MutableMapping, Sequence

if __package__ in (None, ""):  # pragma: no cover
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scripts.errors import ValkeyScriptError, ValkeyScriptErrorCode


def sanitize_git_env(environ: MutableMapping[str, str] | None = None) -> None:
    """Remove pre-commit Git index/worktree overrides from an environment mapping.

    Args:
        environ: Mutable environment mapping to sanitize. Defaults to ``os.environ``.
    """
    target_env: MutableMapping[str, str] = os.environ if environ is None else environ
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        if key in target_env:
            del target_env[key]


sanitize_git_env()


_REQUIRED_AWM_POLYFILL_TOKENS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("include", "auto-win-msvc-configure.h"),
        (
            "#define O_CLOEXEC _O_NOINHERIT",
            "posix_core_fork_exit_intercept",
            "#define _exit posix__exit",
            "AWM_CFG_SOCK_ARG",
        ),
    ),
    (
        ("posix-fcntl", "include", "fcntl.h"),
        ("#define O_CLOEXEC _O_NOINHERIT",),
    ),
    (
        ("posix-core", "include", "posix-core.h"),
        ("posix_core_fork_exit_intercept", "#define _exit posix__exit"),
    ),
    (
        ("posix-core", "src", "posix-core.c"),
        (
            "g_posix_in_forked_child",
            "posix_core_fork_exit_intercept",
            "(flags & O_NONBLOCK) != 0",
        ),
    ),
    (
        ("posix-core", "src", "posix_read_write.c"),
        (
            "read_file_fn((void *)(uintptr_t)s",
            "write_file_fn((void *)(uintptr_t)s",
            "get_overlapped_result_fn((void *)(uintptr_t)s",
            "g_rw_hooks.close_handle_fn((void *)sock_h);",
        ),
    ),
)


def verify_sibling_auto_win_msvc_polyfills(repo_root: str = ".") -> None:
    """Verify sibling ``../auto-win-msvc`` provides required Windows ``fork``/``pipe2`` polyfills.

    When ``../auto-win-msvc/CMakeLists.txt`` is present next to ``repo_root``, validates that
    ``O_CLOEXEC`` is non-zero (preventing ``anetPipe`` from falling back to a blocking Win32
    anonymous pipe during ``BGSAVE``), ``pipe2`` honors ``O_NONBLOCK``, static-CRT ``fork()``
    children terminate via ``TerminateProcess``, and ``posix_read``/``posix_write``/``posix_close``
    use underlying socket NT handles in cloned children.

    Args:
        repo_root: Repository root directory whose parent may contain ``auto-win-msvc``.

    Raises:
        ValkeyScriptError: If a sibling ``../auto-win-msvc`` checkout is missing any required
            polyfill file or contract token.
    """
    abs_root = os.path.abspath(repo_root)
    sibling_awm = os.path.abspath(os.path.join(abs_root, "..", "auto-win-msvc"))
    if not os.path.isfile(os.path.join(sibling_awm, "CMakeLists.txt")):
        return

    for rel_parts, required_tokens in _REQUIRED_AWM_POLYFILL_TOKENS:
        target_path = os.path.join(sibling_awm, *rel_parts)
        if not os.path.isfile(target_path):
            raise ValkeyScriptError(
                ValkeyScriptErrorCode.POLYFILL_CONTRACT_VIOLATION,
                f"Missing required auto-win-msvc polyfill file: {target_path}",
            )
        with open(target_path, encoding="utf-8") as handle:
            content = handle.read()
        for token in required_tokens:
            if token not in content:
                raise ValkeyScriptError(
                    ValkeyScriptErrorCode.POLYFILL_CONTRACT_VIOLATION,
                    f"Missing required polyfill token {token!r} in {target_path}",
                )


def verify_zero_patch_layout(repo_root: str = ".") -> None:
    """Assert that neither ``patches/`` nor vendored ``auto-win-msvc/`` exists.

    Args:
        repo_root: Repository root directory to check.

    Raises:
        ValkeyScriptError: If ``patches/`` or ``auto-win-msvc/`` exists under ``repo_root``,
            or if a sibling ``../auto-win-msvc`` checkout violates required polyfill invariants.
    """
    patches_dir = os.path.join(repo_root, "patches")
    if os.path.exists(patches_dir):
        raise ValkeyScriptError(
            ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
            f"Forbidden patches directory exists: {patches_dir}",
        )
    vendored_awm = os.path.join(repo_root, "auto-win-msvc")
    if os.path.exists(vendored_awm):
        raise ValkeyScriptError(
            ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
            f"Forbidden vendored auto-win-msvc directory exists: {vendored_awm}",
        )
    verify_sibling_auto_win_msvc_polyfills(repo_root)


def is_tool(name: str, path: str | None = None) -> bool:
    """Check if an executable tool is available on ``PATH``.

    Args:
        name: The name or path of the executable.
        path: Optional ``PATH`` search string override.

    Returns:
        ``True`` if the executable is found, ``False`` otherwise.
    """
    return shutil.which(name, path=path) is not None


def run_cmd(
    cmd: Sequence[str],
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess command with logging and typed error handling.

    Args:
        cmd: The command and arguments to execute.
        cwd: Working directory for the subprocess.
        env: Environment variables mapping.
        check: Whether to exit the process on a non-zero return code.

    Returns:
        Completed process result of the executed command.
    """
    cmd_list = list(cmd)
    print(f"Running: {' '.join(cmd_list)}")
    try:
        result = subprocess.run(cmd_list, cwd=cwd, env=env, text=True, check=False)
    except FileNotFoundError:
        err = ValkeyScriptError(
            ValkeyScriptErrorCode.COMMAND_NOT_FOUND,
            f"Command not found: {cmd_list[0]}",
        )
        print(err.message)
        if check:
            sys.exit(int(ValkeyScriptErrorCode.CLI_USAGE))
        return subprocess.CompletedProcess(args=cmd_list, returncode=127)

    if check and result.returncode != 0:
        err = ValkeyScriptError(
            ValkeyScriptErrorCode.SUBPROCESS_FAILED,
            f"Command failed with exit code {result.returncode}: {' '.join(cmd_list)}",
        )
        print(err.message)
        sys.exit(result.returncode)
    return result


def has_native_msvc() -> bool:
    """Check if the native MSVC compiler (``cl.exe``) is available on Windows.

    Returns:
        ``True`` if running on Windows and ``cl.exe`` is on ``PATH``, ``False`` otherwise.
    """
    return os.name == "nt" and is_tool("cl.exe")


def get_default_wineprefix() -> str:
    """Return the isolated ``WINEPREFIX`` path for ``valkey-windows`` Wine runs.

    Returns:
        Path to ``${TMPDIR:-/tmp}/wine_valkey_windows``.
    """
    tmp_base = os.environ.get("TMPDIR") or "/tmp"
    return os.path.join(tmp_base.rstrip("/"), "wine_valkey_windows")


def get_msvc_wine_env() -> tuple[str, dict[str, str]] | None:
    """Detect and prepare the Wine MSVC environment on POSIX platforms.

    Returns:
        Tuple of ``(msvc_path, env)`` when Wine and MSVC are available, or ``None``.
    """
    if os.name == "nt" or not is_tool("wine"):
        return None

    msvc_path = os.environ.get("MSVC_WINE_PATH") or os.environ.get("MSVC_2026_PATH")
    if not msvc_path:
        candidates = [
            os.path.expanduser("~/my_msvc"),
            os.path.expanduser("~/my_msvc/opt/msvc"),
            os.path.expanduser("~/my_msvc/VC/Tools/MSVC/14.51.36231"),
            "/opt/msvc",
            "/opt/msvc/VC/Tools/MSVC/14.51.36231",
        ]
        for candidate in candidates:
            if os.path.exists(candidate):
                msvc_path = candidate
                break

    if not msvc_path or not os.path.exists(msvc_path):
        return None

    bin_x64 = os.path.join(msvc_path, "bin", "x64")
    if not os.path.exists(bin_x64):
        alt_bin = os.path.join(msvc_path, "opt", "msvc", "bin", "x64")
        if os.path.exists(alt_bin):
            msvc_path = os.path.join(msvc_path, "opt", "msvc")
            bin_x64 = alt_bin

    env = os.environ.copy()
    if os.path.exists(bin_x64):
        env["PATH"] = f"{bin_x64}:{env.get('PATH', '')}"

    env["WINEPREFIX"] = os.environ.get("WINEPREFIX") or get_default_wineprefix()
    env["WINEDEBUG"] = os.environ.get("WINEDEBUG", "-all")
    env["WINEDLLOVERRIDES"] = os.environ.get("WINEDLLOVERRIDES", "mscoree,mshtml=")
    env["WINE_AUTO_INSTALL"] = "0"
    env["MVK_CONFIG_LOG_LEVEL"] = "0"

    if is_tool("wineserver"):
        subprocess.run(
            ["wineserver", "-p"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.run(
            ["wine", "wineboot"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

    return msvc_path, env


def find_cmake_source_dir() -> str | None:
    """Locate the root or ``tests`` CMake source directory.

    Returns:
        Directory containing ``CMakeLists.txt``, or ``None`` if not found.
    """
    if os.path.exists("CMakeLists.txt"):
        return "."
    if os.path.exists(os.path.join("tests", "CMakeLists.txt")):
        return "tests"
    return None


def run_build(toolchain: str | None = None) -> int:
    """Build the project out-of-tree with MSVC (native on Windows, Wine on POSIX).

    Args:
        toolchain: Optional toolchain override identifier.

    Returns:
        Exit status code (``0`` for success or graceful skip).
    """
    _ = toolchain
    verify_zero_patch_layout(".")
    cmake_src = find_cmake_source_dir()
    if not cmake_src:
        print("No CMakeLists.txt found. Skipping build.")
        return int(ValkeyScriptErrorCode.OK)

    if os.name == "nt":
        if not has_native_msvc():
            print("Native MSVC (cl.exe) not found on Windows. Skipping build.")
            return int(ValkeyScriptErrorCode.OK)

        build_dir = "build_msvc"
        os.makedirs(build_dir, exist_ok=True)
        run_cmd(
            [
                "cmake",
                "-S",
                cmake_src,
                "-B",
                build_dir,
                "-DCMAKE_BUILD_TYPE=Debug",
                "-DBUILD_TESTING=ON",
            ]
        )
        run_cmd(["cmake", "--build", build_dir, "--config", "Debug", "-j4"])
        return int(ValkeyScriptErrorCode.OK)

    wine_info = get_msvc_wine_env()
    if not wine_info:
        print("Wine or MSVC Wine toolchain not found on this platform. Skipping build.")
        return int(ValkeyScriptErrorCode.OK)

    _msvc_path, env = wine_info
    build_dir = "build_msvc_wine"
    os.makedirs(build_dir, exist_ok=True)

    cmake_args = [
        "cmake",
        "-S",
        cmake_src,
        "-B",
        build_dir,
        "-DCMAKE_POLICY_DEFAULT_CMP0091=NEW",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_SYSTEM_NAME=Windows",
        "-DCMAKE_C_COMPILER=cl",
        "-DCMAKE_MSVC_DEBUG_INFORMATION_FORMAT=Embedded",
        "-DCMAKE_CROSSCOMPILING_EMULATOR=wine",
        "-DBUILD_TESTING=ON",
        "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded",
    ]
    if is_tool("cl", path=env.get("PATH")):
        cmake_args.append("-DCMAKE_CXX_COMPILER=cl")

    run_cmd(cmake_args, env=env)
    run_cmd(["cmake", "--build", build_dir, "--config", "Release", "-j4"], env=env)
    return int(ValkeyScriptErrorCode.OK)


def run_test(toolchain: str | None = None) -> int:
    """Execute out-of-tree CTests (native MSVC on Windows, Wine on POSIX).

    Args:
        toolchain: Optional toolchain override identifier.

    Returns:
        Exit status code (``0`` for success or graceful skip).
    """
    _ = toolchain
    verify_zero_patch_layout(".")
    if os.name == "nt":
        build_dir = "build_msvc"
        if not os.path.exists(build_dir):
            print(f"Build directory {build_dir} not found. Skipping test.")
            return int(ValkeyScriptErrorCode.OK)

        run_cmd(["ctest", "-C", "Debug", "--output-on-failure"], cwd=build_dir)
        return int(ValkeyScriptErrorCode.OK)

    build_dir = "build_msvc_wine"
    if not os.path.exists(build_dir):
        print(f"Build directory {build_dir} not found. Skipping test.")
        return int(ValkeyScriptErrorCode.OK)

    wine_info = get_msvc_wine_env()
    if not wine_info:
        print("Wine or MSVC Wine toolchain not found on this platform. Skipping test.")
        return int(ValkeyScriptErrorCode.OK)

    msvc_path, env = wine_info
    winepath_entries = [
        os.path.abspath(build_dir),
        os.path.abspath(os.path.join(build_dir, "tests")),
        os.path.abspath(os.path.join(build_dir, "bin")),
        os.path.abspath(os.path.join(build_dir, "bin", "Debug")),
        os.path.abspath(os.path.join(build_dir, "bin", "Release")),
        f"{msvc_path}/bin/x64",
    ]

    for root, _dirs, _files in os.walk(msvc_path):
        if "debug_nonredist" in root and "x64" in root:
            winepath_entries.append(root)
        elif "Windows Kits" in root and "x64" in root and "ucrt" in root:
            winepath_entries.append(root)

    env["WINEPATH"] = ";".join(winepath_entries)
    env["_NO_DEBUG_HEAP"] = "1"

    run_cmd(["ctest", "-C", "Release", "--output-on-failure"], cwd=build_dir, env=env)
    return int(ValkeyScriptErrorCode.OK)


def main() -> None:
    """Parse CLI arguments and dispatch ``build`` or ``test`` matrix jobs."""
    if len(sys.argv) < 2:
        print("Usage: python scripts/precommit_matrix.py [build|test] [toolchain]")
        sys.exit(int(ValkeyScriptErrorCode.CLI_USAGE))

    job = sys.argv[1]
    toolchain = sys.argv[2] if len(sys.argv) > 2 else None

    try:
        if job == "build":
            sys.exit(run_build(toolchain))
        elif job == "test":
            sys.exit(run_test(toolchain))
        else:
            print(f"Unknown job: {job}. Supported jobs: build, test")
            sys.exit(int(ValkeyScriptErrorCode.CLI_USAGE))
    except ValkeyScriptError as exc:
        print(f"[{exc.code.name}] {exc.message}", file=sys.stderr)
        sys.exit(int(exc.code))


if __name__ == "__main__":
    main()
