#!/usr/bin/env python3
"""Build entry point for MSVC (Windows native) or Wine (POSIX cross-compilation)."""

from __future__ import annotations

import os
import sys


def ensure_repo_root_on_path(path_list: list[str] | None = None) -> str:
    """Ensure the repository root directory is present on ``sys.path``.

    Args:
        path_list: Target path list to inspect and mutate. Defaults to ``sys.path``.

    Returns:
        Absolute path to the repository root directory.
    """
    target = sys.path if path_list is None else path_list
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if repo_root not in target:
        target.insert(0, repo_root)
    return repo_root


def main() -> int:
    """Execute the configured CMake build.

    Returns:
        Process exit status code.
    """
    ensure_repo_root_on_path()
    from scripts import precommit_matrix

    toolchain = sys.argv[1] if len(sys.argv) > 1 else None
    return precommit_matrix.run_build(toolchain)


if __name__ == "__main__":
    sys.exit(main())
