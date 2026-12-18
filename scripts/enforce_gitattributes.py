#!/usr/bin/env python3
"""Enforce line endings, encoding, and zero-patch hygiene based on ``.gitattributes``.

This script parses git attributes using ``git check-attr`` to verify and optionally
fix line endings (LF vs CRLF) and text file encodings (UTF-8 without BOM or custom
``working-tree-encoding``), while enforcing the zero-patch / zero-vendored
``auto-win-msvc`` repository invariants.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence

if __package__ in (None, ""):  # pragma: no cover
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scripts.errors import ValkeyScriptError, ValkeyScriptErrorCode

CRLF = bytes([13, 10])
LF = bytes([10])
CR = bytes([13])
UTF8_BOM = bytes([0xEF, 0xBB, 0xBF])

FORBIDDEN_PATCH_CONTENT_RE = re.compile(
    r"(?:\bgit\s+apply\b|\bPATCH_COMMAND\b|\bstring\s*\(\s*(?:REGEX\s+)?REPLACE\b|\bfile\s*\(\s*READ\b)",
    re.IGNORECASE,
)
PATCH_SCAN_EXTENSIONS: tuple[str, ...] = (".cmake", ".bat", ".cmd", ".ps1", ".sh")


def get_tracked_files() -> list[str]:
    """Retrieve all tracked files in the current git repository.

    Returns:
        Tracked file paths relative to the repository root.
    """
    try:
        output = subprocess.check_output(["git", "ls-files"], text=True)
        return [f for f in output.splitlines() if f.strip()]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []


def query_git_attributes(file_paths: Sequence[str]) -> dict[str, dict[str, str]]:
    """Query git attributes for a sequence of file paths.

    Args:
        file_paths: Relative file paths to inspect with ``git check-attr``.

    Returns:
        Mapping from file path to attribute dictionary containing keys ``text``,
        ``eol``, and ``working-tree-encoding``.
    """
    attrs: dict[str, dict[str, str]] = {
        f: {
            "text": "unspecified",
            "eol": "unspecified",
            "working-tree-encoding": "unspecified",
        }
        for f in file_paths
    }
    if not file_paths:
        return attrs

    batch_size = 500
    path_list = list(file_paths)
    for i in range(0, len(path_list), batch_size):
        batch = path_list[i : i + batch_size]
        try:
            cmd = ["git", "check-attr", "text", "eol", "working-tree-encoding", "--", *batch]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
            for line in proc.stdout.splitlines():
                parts = line.split(": ")
                if len(parts) == 3:
                    f_path, attr_name, attr_val = parts
                    if f_path in attrs:
                        attrs[f_path][attr_name] = attr_val
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass

    return attrs


def is_binary_content(raw_bytes: bytes) -> bool:
    """Check if byte content appears to be binary by detecting NUL bytes.

    Args:
        raw_bytes: Raw file bytes to inspect.

    Returns:
        ``True`` if NUL bytes are present, ``False`` otherwise.
    """
    return b"\x00" in raw_bytes


def normalize_line_endings(raw_bytes: bytes, target_eol: str) -> bytes:
    """Convert all line endings in ``raw_bytes`` to the requested target ending.

    Args:
        raw_bytes: Raw bytes of the file.
        target_eol: Target line ending style (``'crlf'`` or ``'lf'``).

    Returns:
        Converted bytes with normalized line endings.
    """
    content = raw_bytes.replace(CRLF, LF).replace(CR, LF)
    if target_eol == "crlf":
        return content.replace(LF, CRLF)
    return content


def check_zero_patch_file(file_path: str) -> list[ValkeyScriptError]:
    """Inspect a file path and its contents for zero-patch policy violations.

    Args:
        file_path: File path to inspect.

    Returns:
        List of :class:`ValkeyScriptError` instances describing any violations.
    """
    norm_path = file_path.replace("\\", "/")
    base_name = os.path.basename(norm_path)
    lower_name = base_name.lower()
    violations: list[ValkeyScriptError] = []

    if lower_name.endswith((".patch", ".diff")):
        violations.append(
            ValkeyScriptError(
                ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
                f"Forbidden patch/diff file detected: {file_path}",
            )
        )

    parts = [seg for seg in norm_path.split("/") if seg and seg != "."]
    if "auto-win-msvc" in parts:
        violations.append(
            ValkeyScriptError(
                ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
                f"Forbidden vendored auto-win-msvc path detected: {file_path}",
            )
        )

    should_scan_text = base_name == "CMakeLists.txt" or lower_name.endswith(PATCH_SCAN_EXTENSIONS)
    if should_scan_text and os.path.isfile(file_path):
        try:
            with open(file_path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            text = ""
        match = FORBIDDEN_PATCH_CONTENT_RE.search(text)
        if match is not None:
            violations.append(
                ValkeyScriptError(
                    ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
                    f"Forbidden '{match.group(0)}' command in {file_path}",
                )
            )

    return violations


def inspect_and_fix_file(
    file_path: str,
    file_attrs: Mapping[str, str],
    fix: bool = False,
) -> tuple[bool, list[str]]:
    """Inspect a single file for zero-patch, line ending, and encoding compliance.

    Args:
        file_path: Path to the file to inspect.
        file_attrs: Git attributes mapping for ``file_path``.
        fix: When ``True``, rewrite ``file_path`` in-place to repair line-ending/BOM issues.

    Returns:
        Tuple ``(passed, issues)`` where ``passed`` indicates compliance without
        in-place rewrites and ``issues`` lists human-readable diagnostics.
    """
    policy_errors = check_zero_patch_file(file_path)
    if policy_errors:
        return False, [err.message for err in policy_errors]

    if not os.path.isfile(file_path):
        return True, []

    with open(file_path, "rb") as f:
        raw_bytes = f.read()

    if not raw_bytes:
        return True, []

    text_attr = file_attrs.get("text", "unspecified")
    eol_attr = file_attrs.get("eol", "unspecified")
    encoding_attr = file_attrs.get("working-tree-encoding", "unspecified")

    if text_attr == "unset":
        return True, []

    if text_attr != "set" and is_binary_content(raw_bytes):
        return True, []

    issues: list[str] = []
    modified_bytes = raw_bytes

    expected_encoding = "utf-8" if encoding_attr == "unspecified" else encoding_attr.lower()

    if expected_encoding == "utf-8" and modified_bytes.startswith(UTF8_BOM):
        issues.append("Unexpected UTF-8 BOM detected")
        if fix:
            modified_bytes = modified_bytes[len(UTF8_BOM) :]

    try:
        modified_bytes.decode(expected_encoding)
    except (UnicodeDecodeError, LookupError) as exc:
        err = ValkeyScriptError(
            ValkeyScriptErrorCode.ENCODING_VIOLATION,
            f"Encoding violation: cannot decode as {expected_encoding} ({exc})",
        )
        issues.append(err.message)
        return False, issues

    target_eol: str | None = None
    if eol_attr == "crlf":
        target_eol = "crlf"
    elif eol_attr == "lf":
        target_eol = "lf"
    elif text_attr in ("set", "auto"):
        target_eol = "lf"

    if target_eol is not None:
        crlf_count = modified_bytes.count(CRLF)
        total_lf = modified_bytes.count(LF)
        total_cr = modified_bytes.count(CR)
        bare_lf = total_lf - crlf_count
        bare_cr = total_cr - crlf_count

        if target_eol == "crlf":
            if bare_lf > 0 or bare_cr > 0:
                eol_err = ValkeyScriptError(
                    ValkeyScriptErrorCode.LINE_ENDING_VIOLATION,
                    "Line ending violation: expected CRLF "
                    f"but found {bare_lf} bare LF / {bare_cr} bare CR",
                )
                issues.append(eol_err.message)
                if fix:
                    modified_bytes = normalize_line_endings(modified_bytes, "crlf")
        elif crlf_count > 0 or bare_cr > 0:
            eol_err = ValkeyScriptError(
                ValkeyScriptErrorCode.LINE_ENDING_VIOLATION,
                "Line ending violation: expected LF "
                f"but found {crlf_count} CRLF / {bare_cr} bare CR",
            )
            issues.append(eol_err.message)
            if fix:
                modified_bytes = normalize_line_endings(modified_bytes, "lf")

    if fix and modified_bytes != raw_bytes:
        with open(file_path, "wb") as f:
            f.write(modified_bytes)
        return False, [f"Fixed: {', '.join(issues)}"]

    passed = len(issues) == 0
    return passed, issues


def main(argv: Sequence[str] | None = None) -> int:
    """Run CLI line-ending, encoding, and zero-patch verification across target files.

    Args:
        argv: Optional CLI argument sequence. Defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` if all inspected files comply, ``1`` if violations were detected or fixed.
    """
    parser = argparse.ArgumentParser(
        description="Enforce line endings, encoding, and zero-patch hygiene."
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Automatically fix line endings and strip invalid BOMs in-place.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only check and report violations without modifying files (default).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print verbose output for all checked files.",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Files to check. If omitted, all tracked files are checked.",
    )

    args = parser.parse_args(list(argv) if argv is not None else None)
    files: list[str] = args.files or get_tracked_files()

    if not files:
        if args.verbose:
            print("No files to inspect.")
        return int(ValkeyScriptErrorCode.OK)

    attrs = query_git_attributes(files)
    total_violations = 0

    for file_path in files:
        file_attrs = attrs.get(file_path, {})
        passed, issues = inspect_and_fix_file(file_path, file_attrs, fix=args.fix)
        if not passed:
            total_violations += 1
            action = "FIXED" if args.fix and issues and issues[0].startswith("Fixed:") else "ERROR"
            print(f"[{action}] {file_path}: {'; '.join(issues)}", file=sys.stderr)
        elif args.verbose:
            print(f"[OK] {file_path}")

    if total_violations > 0:
        return int(ValkeyScriptErrorCode.CLI_USAGE)
    return int(ValkeyScriptErrorCode.OK)


if __name__ == "__main__":
    sys.exit(main())
