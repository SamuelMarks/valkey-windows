#!/usr/bin/env python3
"""Unit and architectural verification tests for valkey-windows scripts, CMake, and CI."""

from __future__ import annotations

import glob
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import yaml

from scripts import build as build_script
from scripts import enforce_gitattributes, precommit_matrix, validate_workflows
from scripts import test as test_script
from scripts.errors import ValkeyScriptError, ValkeyScriptErrorCode

CRLF = bytes([13, 10])
LF = bytes([10])
CR = bytes([13])


class TestTypedErrors(unittest.TestCase):
    """Test suite for ``scripts/errors.py``."""

    def test_error_enum_and_exception(self) -> None:
        """Verify enum values and typed exception attributes."""
        err = ValkeyScriptError(ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION, "patch forbidden")
        self.assertEqual(err.code, ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION)
        self.assertEqual(err.message, "patch forbidden")
        self.assertEqual(str(err), "patch forbidden")
        self.assertEqual(int(ValkeyScriptErrorCode.OK), 0)


class TestEnforceGitattributes(unittest.TestCase):
    """Test suite for ``scripts/enforce_gitattributes.py``."""

    def test_is_binary_content(self) -> None:
        """Verify NUL-byte binary content detection."""
        self.assertFalse(enforce_gitattributes.is_binary_content(b"Hello world" + LF))
        self.assertTrue(enforce_gitattributes.is_binary_content(b"Hello\x00world" + LF))

    def test_normalize_line_endings_crlf(self) -> None:
        """Verify normalization of mixed line endings to CRLF."""
        raw = b"line1" + LF + b"line2" + CRLF + b"line3" + CR + b"line4"
        normalized = enforce_gitattributes.normalize_line_endings(raw, "crlf")
        expected = b"line1" + CRLF + b"line2" + CRLF + b"line3" + CRLF + b"line4"
        self.assertEqual(normalized, expected)

    def test_normalize_line_endings_lf(self) -> None:
        """Verify normalization of mixed line endings to LF."""
        raw = b"line1" + LF + b"line2" + CRLF + b"line3" + CR + b"line4"
        normalized = enforce_gitattributes.normalize_line_endings(raw, "lf")
        expected = b"line1" + LF + b"line2" + LF + b"line3" + LF + b"line4"
        self.assertEqual(normalized, expected)

    def test_zero_patch_file_detection(self) -> None:
        """Verify rejection of ``*.patch``, ``*.diff``, ``auto-win-msvc/``, and ``git apply``."""
        patch_errs = enforce_gitattributes.check_zero_patch_file("patches/0001-win.patch")
        self.assertEqual(len(patch_errs), 1)
        self.assertEqual(patch_errs[0].code, ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION)

        diff_errs = enforce_gitattributes.check_zero_patch_file("foo.DIFF")
        self.assertEqual(len(diff_errs), 1)

        awm_errs = enforce_gitattributes.check_zero_patch_file("auto-win-msvc/CMakeLists.txt")
        self.assertEqual(len(awm_errs), 1)

        passed_p, issues_p = enforce_gitattributes.inspect_and_fix_file("bad.patch", {})
        self.assertFalse(passed_p)
        self.assertIn("Forbidden patch/diff", issues_p[0])

        with tempfile.TemporaryDirectory() as tmpdir:
            bad_cmake = os.path.join(tmpdir, "CMakeLists.txt")
            with open(bad_cmake, "w", encoding="utf-8") as handle:
                handle.write("ExternalProject_Add(foo PATCH_COMMAND git apply x)\n")
            errs = enforce_gitattributes.check_zero_patch_file(bad_cmake)
            self.assertEqual(len(errs), 1)
            self.assertIn("PATCH_COMMAND", errs[0].message)

            bad_replace_cmake = os.path.join(tmpdir, "BadReplace.cmake")
            with open(bad_replace_cmake, "w", encoding="utf-8") as handle:
                handle.write('string(REGEX REPLACE "a" "b" out "${in}")\n')
            rep_errs = enforce_gitattributes.check_zero_patch_file(bad_replace_cmake)
            self.assertEqual(len(rep_errs), 1)
            self.assertIn("string(REGEX REPLACE", rep_errs[0].message)

            bad_read_cmake = os.path.join(tmpdir, "BadRead.cmake")
            with open(bad_read_cmake, "w", encoding="utf-8") as handle:
                handle.write('file(READ "${SRC}/foo.c" _raw)\n')
            read_errs = enforce_gitattributes.check_zero_patch_file(bad_read_cmake)
            self.assertEqual(len(read_errs), 1)
            self.assertIn("file(READ", read_errs[0].message)

            clean_cmake = os.path.join(tmpdir, "Clean.cmake")
            with open(clean_cmake, "w", encoding="utf-8") as handle:
                handle.write('message(STATUS "clean out-of-tree")\n')
            self.assertEqual(enforce_gitattributes.check_zero_patch_file(clean_cmake), [])

            with patch("builtins.open", side_effect=OSError("unreadable")):
                self.assertEqual(enforce_gitattributes.check_zero_patch_file(clean_cmake), [])

    def test_inspect_and_fix_nonexistent_file(self) -> None:
        """Verify nonexistent files are skipped cleanly."""
        passed, issues = enforce_gitattributes.inspect_and_fix_file("nonexistent.xyz", {})
        self.assertTrue(passed)
        self.assertEqual(issues, [])

    def test_inspect_and_fix_empty_file(self) -> None:
        """Verify empty files pass compliance checks."""
        with tempfile.NamedTemporaryFile() as tmp:
            passed, issues = enforce_gitattributes.inspect_and_fix_file(tmp.name, {"text": "set"})
            self.assertTrue(passed)
            self.assertEqual(issues, [])

    def test_inspect_and_fix_binary_and_unspecified_eol(self) -> None:
        """Verify binary files and unspecified text/eol attributes pass cleanly."""
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"PNG\x00\x01\x02" + LF)
            tmp.flush()
            path = tmp.name

        try:
            passed, issues = enforce_gitattributes.inspect_and_fix_file(path, {"text": "auto"})
            self.assertTrue(passed)
            self.assertEqual(issues, [])

            passed, issues = enforce_gitattributes.inspect_and_fix_file(path, {"text": "unset"})
            self.assertTrue(passed)
            self.assertEqual(issues, [])

            with open(path, "wb") as handle:
                handle.write(b"plain text" + LF)
            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "unspecified", "eol": "unspecified"},
            )
            self.assertTrue(passed)
            self.assertEqual(issues, [])
        finally:
            os.remove(path)

    def test_inspect_crlf_and_auto_lf_enforcement(self) -> None:
        """Verify CRLF and text=auto LF enforcement in check and fix modes."""
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"@echo off" + CRLF + b"echo Hello" + CRLF)
            tmp.flush()
            path = tmp.name

        try:
            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "crlf"},
            )
            self.assertTrue(passed)
            self.assertEqual(issues, [])

            with open(path, "wb") as handle:
                handle.write(b"@echo off" + LF + b"echo Hello" + CRLF)

            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "crlf"},
                fix=False,
            )
            self.assertFalse(passed)
            self.assertIn("expected CRLF", issues[0])

            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "crlf"},
                fix=True,
            )
            self.assertFalse(passed)
            self.assertIn("Fixed", issues[0])

            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "auto", "eol": "unspecified"},
                fix=True,
            )
            self.assertFalse(passed)
            self.assertIn("Fixed", issues[0])
        finally:
            os.remove(path)

    def test_inspect_lf_enforcement(self) -> None:
        """Verify LF line-ending enforcement in check and fix modes."""
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"script header" + LF + b"echo ok" + LF)
            tmp.flush()
            path = tmp.name

        try:
            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
            )
            self.assertTrue(passed)
            self.assertEqual(issues, [])

            with open(path, "wb") as handle:
                handle.write(b"script header" + CRLF + b"echo ok" + LF)

            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
                fix=False,
            )
            self.assertFalse(passed)
            self.assertIn("expected LF", issues[0])

            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
                fix=True,
            )
            self.assertFalse(passed)
            self.assertIn("Fixed", issues[0])

            passed, _ = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
            )
            self.assertTrue(passed)
        finally:
            os.remove(path)

    def test_inspect_utf8_bom_removal_and_custom_encoding(self) -> None:
        """Verify UTF-8 BOM stripping and custom working-tree-encoding handling."""
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"\xef\xbb\xbfhello" + LF)
            tmp.flush()
            path = tmp.name

        try:
            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
                fix=False,
            )
            self.assertFalse(passed)
            self.assertIn("BOM", issues[0])

            passed, _ = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
                fix=True,
            )
            self.assertFalse(passed)

            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"hello" + LF)

            passed_latin, _ = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf", "working-tree-encoding": "latin-1"},
                fix=True,
            )
            self.assertTrue(passed_latin)
        finally:
            os.remove(path)

    def test_inspect_encoding_violation(self) -> None:
        """Verify detection of invalid byte sequences for the expected encoding."""
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"\xff\xfe\xff" + LF)
            tmp.flush()
            path = tmp.name

        try:
            passed, issues = enforce_gitattributes.inspect_and_fix_file(
                path,
                {"text": "set", "eol": "lf"},
                fix=False,
            )
            self.assertFalse(passed)
            self.assertIn("Encoding violation", issues[0])
        finally:
            os.remove(path)

    @patch("subprocess.check_output")
    def test_get_tracked_files(self, mock_check_output: MagicMock) -> None:
        """Verify tracked file listing and error fallback."""
        mock_check_output.return_value = chr(10).join(["file1.txt", "file2.bat", ""])
        files = enforce_gitattributes.get_tracked_files()
        self.assertEqual(files, ["file1.txt", "file2.bat"])

        mock_check_output.side_effect = subprocess.CalledProcessError(1, "git")
        self.assertEqual(enforce_gitattributes.get_tracked_files(), [])

    @patch("subprocess.run")
    def test_query_git_attributes(self, mock_run: MagicMock) -> None:
        """Verify batch querying of git attributes including malformed/untracked lines."""
        self.assertEqual(enforce_gitattributes.query_git_attributes([]), {})

        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=chr(10).join(
                [
                    "f1.bat: text: set",
                    "f1.bat: eol: crlf",
                    "f1.bat: working-tree-encoding: unspecified",
                    "other.txt: text: auto",
                    "malformed_line",
                    "",
                ]
            ),
        )
        attrs = enforce_gitattributes.query_git_attributes(["f1.bat"])
        self.assertEqual(attrs["f1.bat"]["text"], "set")
        self.assertEqual(attrs["f1.bat"]["eol"], "crlf")
        self.assertEqual(attrs["f1.bat"]["working-tree-encoding"], "unspecified")

        mock_run.side_effect = subprocess.CalledProcessError(1, "git")
        attrs_err = enforce_gitattributes.query_git_attributes(["f1.bat"])
        self.assertIn("f1.bat", attrs_err)

    def test_main_cli(self) -> None:
        """Verify CLI options and exit status codes for ``enforce_gitattributes.main``."""
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"echo Hello" + CRLF)
            tmp.flush()
            path = tmp.name

        try:
            with patch.object(enforce_gitattributes, "query_git_attributes") as mock_query:
                mock_query.return_value = {path: {"text": "set", "eol": "crlf"}}
                self.assertEqual(enforce_gitattributes.main(["--verbose", path]), 0)
                self.assertEqual(enforce_gitattributes.main(["--check", path]), 0)

                mock_query.return_value = {path: {"text": "set", "eol": "lf"}}
                self.assertEqual(enforce_gitattributes.main(["--check", path]), 1)
                self.assertEqual(enforce_gitattributes.main(["--fix", path]), 1)
                self.assertEqual(enforce_gitattributes.main(["--check", path]), 0)

                mock_query.return_value = {"forbidden.patch": {}}
                self.assertEqual(enforce_gitattributes.main(["--fix", "forbidden.patch"]), 1)

            with patch.object(enforce_gitattributes, "get_tracked_files", return_value=[]):
                self.assertEqual(enforce_gitattributes.main(["--verbose"]), 0)
                self.assertEqual(enforce_gitattributes.main([]), 0)
        finally:
            os.remove(path)


class TestPrecommitMatrix(unittest.TestCase):
    """Test suite for ``precommit_matrix.py``, ``build.py``, and ``test.py``."""

    def test_sanitize_git_env(self) -> None:
        """Verify removal of pre-commit Git environment variables."""
        sample_env = {"GIT_DIR": ".git", "KEEP_ME": "1"}
        precommit_matrix.sanitize_git_env(sample_env)
        self.assertEqual(sample_env, {"KEEP_ME": "1"})

        precommit_matrix.sanitize_git_env(None)

    def test_verify_zero_patch_layout(self) -> None:
        """Verify zero-patch and zero-vendoring directory validation."""
        with tempfile.TemporaryDirectory() as td:
            precommit_matrix.verify_zero_patch_layout(td)

            os.makedirs(os.path.join(td, "patches"))
            with self.assertRaises(ValkeyScriptError) as ctx_p:
                precommit_matrix.verify_zero_patch_layout(td)
            self.assertEqual(ctx_p.exception.code, ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION)
            os.rmdir(os.path.join(td, "patches"))

            os.makedirs(os.path.join(td, "auto-win-msvc"))
            with self.assertRaises(ValkeyScriptError) as ctx_a:
                precommit_matrix.verify_zero_patch_layout(td)
            self.assertEqual(ctx_a.exception.code, ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION)

    def test_verify_sibling_auto_win_msvc_polyfills(self) -> None:
        """Verify sibling ``../auto-win-msvc`` Windows ``fork``/``pipe2`` polyfill contract."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        precommit_matrix.verify_sibling_auto_win_msvc_polyfills(repo_root)

        with tempfile.TemporaryDirectory() as outer_dir:
            repo_dir = os.path.join(outer_dir, "valkey-windows")
            awm_dir = os.path.join(outer_dir, "auto-win-msvc")
            os.makedirs(repo_dir)

            precommit_matrix.verify_sibling_auto_win_msvc_polyfills(repo_dir)

            os.makedirs(awm_dir)
            with open(os.path.join(awm_dir, "CMakeLists.txt"), "w", encoding="utf-8") as cmake_f:
                cmake_f.write("cmake_minimum_required(VERSION 3.20)\n")

            with self.assertRaises(ValkeyScriptError) as missing_file_ctx:
                precommit_matrix.verify_sibling_auto_win_msvc_polyfills(repo_dir)
            self.assertEqual(
                missing_file_ctx.exception.code,
                ValkeyScriptErrorCode.POLYFILL_CONTRACT_VIOLATION,
            )

            for rel_parts, required_tokens in precommit_matrix._REQUIRED_AWM_POLYFILL_TOKENS:
                full_target = os.path.join(awm_dir, *rel_parts)
                os.makedirs(os.path.dirname(full_target), exist_ok=True)
                with open(full_target, "w", encoding="utf-8") as target_f:
                    target_f.write("\n".join(required_tokens) + "\n")

            precommit_matrix.verify_sibling_auto_win_msvc_polyfills(repo_dir)

            first_rel_parts, _ = precommit_matrix._REQUIRED_AWM_POLYFILL_TOKENS[0]
            first_file = os.path.join(awm_dir, *first_rel_parts)
            with open(first_file, "w", encoding="utf-8") as bad_f:
                bad_f.write("#define O_CLOEXEC 0\n")

            with self.assertRaises(ValkeyScriptError) as missing_tok_ctx:
                precommit_matrix.verify_sibling_auto_win_msvc_polyfills(repo_dir)
            self.assertEqual(
                missing_tok_ctx.exception.code,
                ValkeyScriptErrorCode.POLYFILL_CONTRACT_VIOLATION,
            )

    def test_default_wineprefix(self) -> None:
        """Verify isolated ``wine_valkey_windows`` prefix resolution."""
        with patch.dict(os.environ, {"TMPDIR": "/var/folders/xy/"}, clear=False):
            self.assertEqual(
                precommit_matrix.get_default_wineprefix(),
                "/var/folders/xy/wine_valkey_windows",
            )
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                precommit_matrix.get_default_wineprefix(),
                "/tmp/wine_valkey_windows",
            )

    def test_is_tool(self) -> None:
        """Verify executable lookup helper."""
        self.assertTrue(precommit_matrix.is_tool("python3"))
        self.assertFalse(precommit_matrix.is_tool("nonexistent_tool_12345"))

    @patch("subprocess.run")
    def test_run_cmd_success_and_unchecked_failure(self, mock_run: MagicMock) -> None:
        """Verify command execution for zero and unchecked non-zero return codes."""
        mock_run.return_value = subprocess.CompletedProcess(args=["echo"], returncode=0)
        result = precommit_matrix.run_cmd(["echo", "hello"])
        self.assertEqual(result.returncode, 0)

        mock_run.return_value = subprocess.CompletedProcess(args=["false"], returncode=2)
        unchecked = precommit_matrix.run_cmd(["false"], check=False)
        self.assertEqual(unchecked.returncode, 2)

    @patch("subprocess.run")
    def test_run_cmd_checked_failure(self, mock_run: MagicMock) -> None:
        """Verify checked non-zero exit code terminates with matching status."""
        mock_run.return_value = subprocess.CompletedProcess(args=["false"], returncode=3)
        with self.assertRaises(SystemExit) as ctx:
            precommit_matrix.run_cmd(["false"], check=True)
        self.assertEqual(ctx.exception.code, 3)

    @patch("subprocess.run", side_effect=FileNotFoundError)
    def test_run_cmd_not_found(self, _mock_run: MagicMock) -> None:
        """Verify missing executable handling in checked and unchecked modes."""
        with self.assertRaises(SystemExit) as ctx:
            precommit_matrix.run_cmd(["nonexistent_cmd"], check=True)
        self.assertEqual(ctx.exception.code, 1)

        res = precommit_matrix.run_cmd(["nonexistent_cmd"], check=False)
        self.assertEqual(res.returncode, 127)

    def test_find_cmake_source_dir(self) -> None:
        """Verify root, fallback ``tests``, and missing ``CMakeLists.txt`` resolution."""
        self.assertEqual(precommit_matrix.find_cmake_source_dir(), ".")

        tests_cmake = os.path.join("tests", "CMakeLists.txt")
        with patch("os.path.exists", side_effect=lambda p: p == tests_cmake):
            self.assertEqual(precommit_matrix.find_cmake_source_dir(), "tests")

        with patch("os.path.exists", return_value=False):
            self.assertIsNone(precommit_matrix.find_cmake_source_dir())

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.is_tool", return_value=True)
    def test_has_native_msvc(self, _mock_is_tool: MagicMock) -> None:
        """Verify native MSVC compiler detection on Windows."""
        self.assertTrue(precommit_matrix.has_native_msvc())

    @patch("os.name", "posix")
    def test_get_msvc_wine_env_none_cases(self) -> None:
        """Verify ``get_msvc_wine_env`` returns ``None`` when Wine or MSVC is unavailable."""
        with patch.object(precommit_matrix, "is_tool", return_value=False):
            self.assertIsNone(precommit_matrix.get_msvc_wine_env())

        with (
            patch.object(precommit_matrix, "is_tool", return_value=True),
            patch.dict(os.environ, {}, clear=True),
            patch("os.path.exists", return_value=False),
        ):
            self.assertIsNone(precommit_matrix.get_msvc_wine_env())

    @patch("os.name", "posix")
    @patch("subprocess.run")
    def test_get_msvc_wine_env_detection_variants(self, mock_run: MagicMock) -> None:
        """Verify Wine MSVC environment detection for standard, nested, and bare layouts."""
        with tempfile.TemporaryDirectory() as td:
            bin_dir = os.path.join(td, "bin", "x64")
            os.makedirs(bin_dir)
            with (
                patch.object(precommit_matrix, "is_tool", return_value=True),
                patch.dict(os.environ, {"MSVC_WINE_PATH": td}, clear=False),
            ):
                result = precommit_matrix.get_msvc_wine_env()
                assert result is not None
                msvc_path, env = result
                self.assertEqual(msvc_path, td)
                self.assertIn(bin_dir, env["PATH"])
                self.assertIn("wine_valkey_windows", env["WINEPREFIX"])
                self.assertEqual(mock_run.call_count, 2)

        with tempfile.TemporaryDirectory() as td_alt:
            alt_bin = os.path.join(td_alt, "opt", "msvc", "bin", "x64")
            os.makedirs(alt_bin)
            with (
                patch.object(
                    precommit_matrix,
                    "is_tool",
                    side_effect=lambda name, path=None: name == "wine",
                ),
                patch.dict(os.environ, {}, clear=True),
                patch("os.path.expanduser", return_value=td_alt),
            ):
                alt_result = precommit_matrix.get_msvc_wine_env()
                assert alt_result is not None
                resolved_path, alt_env = alt_result
                self.assertEqual(resolved_path, os.path.join(td_alt, "opt", "msvc"))
                self.assertIn(alt_bin, alt_env["PATH"])

        with tempfile.TemporaryDirectory() as td_bare:
            with (
                patch.object(
                    precommit_matrix,
                    "is_tool",
                    side_effect=lambda name, path=None: name == "wine",
                ),
                patch.dict(os.environ, {"MSVC_WINE_PATH": td_bare, "PATH": "/usr/bin"}, clear=True),
            ):
                bare_result = precommit_matrix.get_msvc_wine_env()
                assert bare_result is not None
                self.assertEqual(bare_result[1]["PATH"], "/usr/bin")

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=None)
    def test_run_build_no_cmake(
        self,
        _mock_find: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``run_build`` skips cleanly when no ``CMakeLists.txt`` exists."""
        self.assertEqual(precommit_matrix.run_build(), 0)

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=".")
    @patch("scripts.precommit_matrix.has_native_msvc", return_value=False)
    def test_run_build_windows_missing_msvc(
        self,
        _mock_has_msvc: MagicMock,
        _mock_find: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``run_build`` skips on Windows when ``cl.exe`` is absent."""
        self.assertEqual(precommit_matrix.run_build(), 0)

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=".")
    @patch("scripts.precommit_matrix.has_native_msvc", return_value=True)
    @patch("os.makedirs")
    @patch("scripts.precommit_matrix.run_cmd")
    def test_run_build_windows_success(
        self,
        mock_run_cmd: MagicMock,
        _mock_makedirs: MagicMock,
        _mock_has_msvc: MagicMock,
        _mock_find: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify native Windows MSVC configure and ``-j4`` build invocation."""
        self.assertEqual(precommit_matrix.run_build(), 0)
        self.assertEqual(mock_run_cmd.call_count, 2)
        self.assertIn("-j4", mock_run_cmd.call_args_list[1].args[0])

    @patch("os.name", "posix")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=".")
    @patch("scripts.precommit_matrix.get_msvc_wine_env", return_value=None)
    def test_run_build_posix_missing_wine(
        self,
        _mock_wine: MagicMock,
        _mock_find: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``run_build`` skips on POSIX when Wine MSVC is unavailable."""
        self.assertEqual(precommit_matrix.run_build(), 0)

    @patch("os.name", "posix")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=".")
    @patch("scripts.precommit_matrix.get_msvc_wine_env", return_value=("/mock/msvc", {"PATH": ""}))
    @patch("os.makedirs")
    @patch("scripts.precommit_matrix.run_cmd")
    def test_run_build_posix_wine_variants(
        self,
        mock_run_cmd: MagicMock,
        _mock_makedirs: MagicMock,
        _mock_wine: MagicMock,
        _mock_find: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify POSIX Wine build both with and without ``cl`` on ``PATH``."""
        with patch.object(precommit_matrix, "is_tool", return_value=True):
            self.assertEqual(precommit_matrix.run_build(), 0)
            cfg_args = mock_run_cmd.call_args_list[0].args[0]
            self.assertIn("-DCMAKE_CXX_COMPILER=cl", cfg_args)
            self.assertIn("-j4", mock_run_cmd.call_args_list[1].args[0])

        mock_run_cmd.reset_mock()
        with patch.object(precommit_matrix, "is_tool", return_value=False):
            self.assertEqual(precommit_matrix.run_build(), 0)
            cfg_args_no_cxx = mock_run_cmd.call_args_list[0].args[0]
            self.assertNotIn("-DCMAKE_CXX_COMPILER=cl", cfg_args_no_cxx)

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("os.path.exists", return_value=False)
    def test_run_test_windows_missing_build_dir(
        self,
        _mock_exists: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``run_test`` skips on Windows when ``build_msvc`` is missing."""
        self.assertEqual(precommit_matrix.run_test(), 0)

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("os.path.exists", return_value=True)
    @patch("scripts.precommit_matrix.run_cmd")
    def test_run_test_windows_success(
        self,
        mock_run_cmd: MagicMock,
        _mock_exists: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify CTest invocation on Windows."""
        self.assertEqual(precommit_matrix.run_test(), 0)
        mock_run_cmd.assert_called_once()

    @patch("os.name", "posix")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("os.path.exists", return_value=False)
    def test_run_test_posix_missing_build_dir(
        self,
        _mock_exists: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``run_test`` skips on POSIX when ``build_msvc_wine`` is missing."""
        self.assertEqual(precommit_matrix.run_test(), 0)

    @patch("os.name", "posix")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("os.path.exists", return_value=True)
    @patch("scripts.precommit_matrix.get_msvc_wine_env", return_value=None)
    def test_run_test_posix_missing_wine(
        self,
        _mock_wine: MagicMock,
        _mock_exists: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``run_test`` skips on POSIX when Wine MSVC is unavailable."""
        self.assertEqual(precommit_matrix.run_test(), 0)

    @patch("os.name", "posix")
    @patch("scripts.precommit_matrix.verify_zero_patch_layout")
    @patch("os.path.exists", return_value=True)
    @patch("scripts.precommit_matrix.get_msvc_wine_env", return_value=("/mock/msvc", {}))
    @patch("os.walk")
    @patch("scripts.precommit_matrix.run_cmd")
    def test_run_test_posix_wine_success(
        self,
        mock_run_cmd: MagicMock,
        mock_walk: MagicMock,
        _mock_wine: MagicMock,
        _mock_exists: MagicMock,
        _mock_verify: MagicMock,
    ) -> None:
        """Verify ``WINEPATH`` runtime DLL discovery and CTest execution on POSIX."""
        mock_walk.return_value = [
            ("/mock/msvc/VC/Redist/MSVC/debug_nonredist/x64", [], []),
            ("/mock/msvc/Windows Kits/10/Redist/ucrt/DLLs/x64", [], []),
            ("/mock/msvc/other", [], []),
        ]
        self.assertEqual(precommit_matrix.run_test(), 0)
        mock_run_cmd.assert_called_once()
        passed_env = mock_run_cmd.call_args.kwargs["env"]
        self.assertIn("debug_nonredist", passed_env["WINEPATH"])
        self.assertIn("Windows Kits", passed_env["WINEPATH"])

    def test_entry_wrappers_and_error_handling(self) -> None:
        """Verify ``scripts/build.py`` and ``scripts/test.py`` path setup and typed errors."""
        custom_build_paths: list[str] = []
        root_b = build_script.ensure_repo_root_on_path(custom_build_paths)
        self.assertEqual(custom_build_paths, [root_b])
        build_script.ensure_repo_root_on_path(custom_build_paths)
        self.assertEqual(custom_build_paths, [root_b])

        custom_test_paths: list[str] = []
        root_t = test_script.ensure_repo_root_on_path(custom_test_paths)
        self.assertEqual(custom_test_paths, [root_t])
        test_script.ensure_repo_root_on_path(custom_test_paths)
        self.assertEqual(custom_test_paths, [root_t])

        with (
            patch.object(precommit_matrix, "run_build", return_value=0) as mock_b,
            patch.object(sys, "argv", ["build.py", "wine"]),
        ):
            self.assertEqual(build_script.main(), 0)
            mock_b.assert_called_once_with("wine")

        with (
            patch.object(
                precommit_matrix,
                "run_build",
                side_effect=ValkeyScriptError(
                    ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
                    "patch dir present",
                ),
            ),
            patch.object(sys, "argv", ["build.py"]),
        ):
            self.assertEqual(
                build_script.main(),
                int(ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION),
            )

        with (
            patch.object(precommit_matrix, "run_test", return_value=0) as mock_t,
            patch.object(sys, "argv", ["test.py"]),
        ):
            self.assertEqual(test_script.main(), 0)
            mock_t.assert_called_once_with(None)

        with (
            patch.object(
                precommit_matrix,
                "run_test",
                side_effect=ValkeyScriptError(
                    ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
                    "vendored dir present",
                ),
            ),
            patch.object(sys, "argv", ["test.py"]),
        ):
            self.assertEqual(
                test_script.main(),
                int(ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION),
            )

    @patch("scripts.precommit_matrix.run_build", return_value=0)
    @patch("scripts.precommit_matrix.run_test", return_value=0)
    def test_precommit_matrix_cli(
        self,
        _mock_test: MagicMock,
        _mock_build: MagicMock,
    ) -> None:
        """Verify CLI dispatch and typed error exit codes in ``precommit_matrix.main``."""
        for argv, expected_code in (
            (["precommit_matrix.py"], 1),
            (["precommit_matrix.py", "build"], 0),
            (["precommit_matrix.py", "test", "msvc"], 0),
            (["precommit_matrix.py", "invalid_job"], 1),
        ):
            with patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as ctx:
                precommit_matrix.main()
            self.assertEqual(ctx.exception.code, expected_code)

        with (
            patch.object(
                precommit_matrix,
                "run_build",
                side_effect=ValkeyScriptError(
                    ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
                    "patches found",
                ),
            ),
            patch.object(sys, "argv", ["precommit_matrix.py", "build"]),
            self.assertRaises(SystemExit) as err_ctx,
        ):
            precommit_matrix.main()
        self.assertEqual(err_ctx.exception.code, int(ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION))


class TestPackagingAndArchitecture(unittest.TestCase):
    """Test suite verifying zero-patch layout, CMake modernization, Doxygen, and CI workflow."""

    FORBIDDEN_GLOBALS_PATTERN = re.compile(
        r"^\s*(?:include_directories|link_libraries|link_directories|"
        r"add_compile_options|add_definitions|add_compile_definitions|"
        r"add_link_options)\s*\(",
        re.IGNORECASE | re.MULTILINE,
    )
    FORBIDDEN_FLAGS_PATTERN = re.compile(
        r"^\s*set\s*\(\s*CMAKE_(?:C|CXX)_FLAGS\b",
        re.IGNORECASE | re.MULTILINE,
    )
    TARGET_CMD_PATTERN = re.compile(
        r"\b(target_(?:link_libraries|include_directories|compile_options|"
        r"compile_definitions|compile_features|link_options))\s*\(([^)]*)\)",
        re.IGNORECASE | re.DOTALL,
    )

    def test_cpack_cmake_syntax(self) -> None:
        """Verify ``CPackConfig.cmake`` and ``CPackSourceConfig.cmake`` parse cleanly."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        for cfg_name in ("CPackConfig.cmake", "CPackSourceConfig.cmake"):
            cfg_path = os.path.join(repo_root, cfg_name)
            self.assertTrue(os.path.isfile(cfg_path))
            proc = subprocess.run(
                ["cmake", "-P", cfg_path],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"Syntax error in {cfg_name}: {proc.stderr}")

    def test_zero_patch_and_precommit_hooks_policy(self) -> None:
        """Verify ``patches/`` and vendored ``auto-win-msvc/`` are deleted and forbidden."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.assertFalse(
            os.path.exists(os.path.join(repo_root, "patches")),
            "patches/ directory must not exist in valkey-windows",
        )
        self.assertFalse(
            os.path.exists(os.path.join(repo_root, "auto-win-msvc")),
            "Vendored auto-win-msvc/ directory must not exist in valkey-windows",
        )
        self.assertEqual(
            glob.glob(os.path.join(repo_root, "**", "*.patch"), recursive=True),
            [],
        )
        self.assertEqual(
            glob.glob(os.path.join(repo_root, "**", "*.diff"), recursive=True),
            [],
        )

        precommit_path = os.path.join(repo_root, ".pre-commit-config.yaml")
        with open(precommit_path, encoding="utf-8") as handle:
            precommit_cfg = yaml.safe_load(handle)

        local_hooks: dict[str, dict[str, object]] = {}
        for repo_entry in precommit_cfg["repos"]:
            if repo_entry.get("repo") == "local":
                for hook in repo_entry["hooks"]:
                    local_hooks[str(hook["id"])] = hook

        self.assertIn("forbid-patch-and-diff-files", local_hooks)
        self.assertIn("forbid-vendored-auto-win-msvc", local_hooks)
        self.assertIn("forbid-git-apply-and-patch-command", local_hooks)
        self.assertIn("forbid-c-headers-and-sources", local_hooks)

        with open(os.path.join(repo_root, "release.bat"), encoding="utf-8") as handle:
            release_bat = handle.read()
        self.assertNotIn("git apply", release_bat)
        self.assertNotIn(".patch", release_bat)
        self.assertNotIn("auto-win-msvc", release_bat)

    def test_out_of_tree_modern_cmake_and_targets(self) -> None:
        """Verify target-scoped modern CMake, unpinned ``auto-win-msvc`` master, and docblocks."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        cmake_files = [
            os.path.join(repo_root, "CMakeLists.txt"),
            os.path.join(repo_root, "tests", "CMakeLists.txt"),
            *sorted(glob.glob(os.path.join(repo_root, "cmake", "*.cmake"))),
        ]
        combined_cmake = ""
        for full_path in cmake_files:
            with open(full_path, encoding="utf-8") as handle:
                content = handle.read()
            combined_cmake += content + "\n"

            self.assertTrue(
                content.lstrip().startswith("#"),
                f"Missing file-level header comment in {full_path}",
            )
            for fn_match in re.finditer(
                r"(?:^|\n)function\s*\(\s*([A-Za-z0-9_]+)\s*([^)]*)\)",
                content,
            ):
                fn_name = fn_match.group(1)
                fn_args = [a for a in fn_match.group(2).split() if a]
                prefix = content[max(0, fn_match.start() - 500) : fn_match.start()]
                self.assertIn(
                    f"# {fn_name}:",
                    prefix,
                    f"Missing function docblock before '{fn_name}' in {full_path}",
                )
                for arg_name in fn_args:
                    self.assertIn(
                        f"{arg_name}:",
                        prefix,
                        f"Missing argument '{arg_name}' in docblock for '{fn_name}'",
                    )

            self.assertIsNone(
                self.FORBIDDEN_GLOBALS_PATTERN.search(content),
                f"Forbidden global CMake command in {full_path}",
            )
            self.assertIsNone(
                self.FORBIDDEN_FLAGS_PATTERN.search(content),
                f"Forbidden CMAKE_C_FLAGS mutation in {full_path}",
            )
            self.assertNotIn("PATCH_COMMAND", content)
            self.assertNotIn("git apply", content)
            self.assertIsNone(
                re.search(r"\bstring\s*\(\s*(?:REGEX\s+)?REPLACE\b", content, re.IGNORECASE),
                f"Forbidden CMake string(REPLACE) in {full_path}",
            )
            self.assertIsNone(
                re.search(r"\bfile\s*\(\s*READ\b", content, re.IGNORECASE),
                f"Forbidden CMake file(READ) in {full_path}",
            )
            for match in self.TARGET_CMD_PATTERN.finditer(content):
                self.assertRegex(
                    match.group(2),
                    r"\b(?:PRIVATE|PUBLIC|INTERFACE)\b",
                    f"Missing visibility keyword in {full_path}: {match.group(0)}",
                )

        self.assertRegex(combined_cmake, r"GIT_TAG\s+master\b")
        self.assertIsNone(
            re.search(r"GIT_TAG\s+[0-9a-f]{40}\b", combined_cmake),
            "auto-win-msvc must track unpinned master rather than a pinned commit SHA",
        )
        self.assertIn("FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC", combined_cmake)
        self.assertIn("AutoWinMsvcTransform.cmake", combined_cmake)
        self.assertIn("auto_win_msvc_transform_sources(", combined_cmake)
        self.assertIn("/FIauto-win-msvc-configure.h", combined_cmake)
        self.assertNotIn("msvc_compat.h", combined_cmake)
        self.assertNotIn("posix_stubs", combined_cmake)
        self.assertIn('EXISTS "${VALKEY_SOURCE_DIR}/src/dict.c"', combined_cmake)
        self.assertIn('"${_LIBVALKEY_DIR}/src/dict.c"', combined_cmake)
        self.assertNotIn('"${_LUA_SRC_DIR}/lua.c"', combined_cmake)
        self.assertNotIn("/FORCE:MULTIPLE", combined_cmake)
        self.assertNotIn("valkey_lua_weak_sha1hex", combined_cmake)
        self.assertIn("/STACK:8388608", combined_cmake)
        self.assertIn("valkey-server", combined_cmake)
        self.assertIn("valkey-cli", combined_cmake)
        self.assertIn("valkey-benchmark", combined_cmake)
        self.assertIn("valkey-check-rdb", combined_cmake)
        self.assertIn("valkey-check-aof", combined_cmake)
        self.assertIn("test_upstream_immutability", combined_cmake)

        bs = chr(92)
        dq = chr(34)
        self.assertIn(f"{bs * 4}bin{bs * 4}valkey-service.exe", combined_cmake)
        self.assertIn(f"{bs * 3}{dq}", combined_cmake)

    def test_c_test_harness_doxygen_and_typed_error_enum(self) -> None:
        """Verify 100% Doxygen ``/** ... */`` coverage and typed error enum in ``tests/*.c``."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        c_path = os.path.join(repo_root, "tests", "test_issue_1.c")
        with open(c_path, encoding="utf-8") as handle:
            c_src = handle.read()

        self.assertIn("@file test_issue_1.c", c_src)
        self.assertIn("typedef enum valkey_test_error_t", c_src)

        fn_defs = list(
            re.finditer(
                r"(?:^|\n)(?:static\s+[a-zA-Z_][a-zA-Z0-9_\s\*]*|int)\s+"
                r"([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^;]*?\)\s*\{",
                c_src,
            )
        )
        self.assertGreaterEqual(len(fn_defs), 10)
        for fn_match in fn_defs:
            fn_name = fn_match.group(1)
            prefix = c_src[max(0, fn_match.start() - 600) : fn_match.start()]
            self.assertIn(
                "*/",
                prefix,
                f"Missing Doxygen comment block before C function '{fn_name}'",
            )
            self.assertIn(
                "@brief",
                prefix,
                f"Missing @brief Doxygen tag before C function '{fn_name}'",
            )

    def test_ci_workflow_invariants(self) -> None:
        """Verify CI workflow schema, unpinned ``auto-win-msvc`` master, and zero-patch steps."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        wf_path = os.path.join(repo_root, ".github", "workflows", "release.yml")
        self.assertEqual(validate_workflows.validate_workflow_file(wf_path), [])

        with open(wf_path, encoding="utf-8") as handle:
            wf = handle.read()

        self.assertIn("repository: SamuelMarks/auto-win-msvc", wf)
        self.assertRegex(
            wf,
            r"repository:\s*SamuelMarks/auto-win-msvc\s+ref:\s*master\b",
        )
        self.assertIsNone(
            re.search(r"ref:\s*[0-9a-f]{40}\b", wf),
            "CI workflow must checkout auto-win-msvc at unpinned master",
        )
        self.assertIn("wixtoolset", wf)
        self.assertIn("makensis", wf)
        self.assertIn("ctest --test-dir build_msvc2026", wf)
        self.assertIn("mypy --strict scripts tests", wf)
        self.assertIn("interrogate --fail-under=100", wf)
        self.assertNotIn("git apply", wf)
        self.assertNotIn(".patch", wf)


class TestValidateWorkflows(unittest.TestCase):
    """Test suite for ``scripts/validate_workflows.py``."""

    def test_cron_and_schedule_validation(self) -> None:
        """Verify 5-field cron validation and rejection of null/empty ``on.schedule``."""
        self.assertTrue(validate_workflows.is_valid_cron_expression("0 0 * * 0"))
        self.assertFalse(validate_workflows.is_valid_cron_expression("0 0 * *"))
        self.assertFalse(validate_workflows.is_valid_cron_expression(""))

        base_jobs = {"qa": {"runs-on": "ubuntu-latest", "steps": [{"run": "echo ok"}]}}
        null_schedule_doc = {"on": {"schedule": None}, "jobs": base_jobs}
        errors = validate_workflows.validate_workflow_data(null_schedule_doc)
        self.assertEqual(len(errors), 1)
        self.assertIn("on.schedule", errors[0])

        bad_items_doc = {
            "on": {"schedule": ["0 0 * * 0", {"cron": "bad"}, {"cron": 123}]},
            "jobs": base_jobs,
        }
        item_errors = validate_workflows.validate_workflow_data(bad_items_doc)
        self.assertEqual(len(item_errors), 3)

        valid_schedule_doc = {
            "on": {"schedule": [{"cron": "0 0 * * 0"}]},
            "jobs": base_jobs,
        }
        self.assertEqual(validate_workflows.validate_workflow_data(valid_schedule_doc), [])

    def test_zero_patch_step_rejection(self) -> None:
        """Verify workflow steps invoking ``git apply`` or ``.patch`` are rejected."""
        patch_step_doc = {
            "on": "push",
            "jobs": {
                "build": {
                    "runs-on": "windows-latest",
                    "steps": [{"run": "git apply ../patches/0001.patch"}],
                }
            },
        }
        errs = validate_workflows.validate_workflow_data(patch_step_doc)
        self.assertEqual(len(errs), 1)
        self.assertIn("forbidden patch token", errs[0])

    def test_trigger_forms_and_filters(self) -> None:
        """Verify string, list, mapping, and invalid ``on`` trigger configurations."""
        jobs = {
            "qa": {"runs-on": ["self-hosted", "linux"], "steps": [{"uses": "actions/checkout@v7"}]}
        }

        self.assertEqual(
            validate_workflows.validate_workflow_data({"on": "push", "jobs": jobs}), []
        )
        self.assertEqual(
            len(validate_workflows.validate_workflow_data({"on": "schedule", "jobs": jobs})), 1
        )
        self.assertEqual(
            len(validate_workflows.validate_workflow_data({"on": "bogus", "jobs": jobs})), 1
        )

        self.assertEqual(
            validate_workflows.validate_workflow_data({"on": ["push"], "jobs": jobs}), []
        )
        self.assertEqual(
            len(validate_workflows.validate_workflow_data({"on": [], "jobs": jobs})), 1
        )
        list_errs = validate_workflows.validate_workflow_data(
            {"on": ["push", "schedule", "bogus"], "jobs": jobs}
        )
        self.assertEqual(len(list_errs), 2)

        self.assertEqual(
            len(validate_workflows.validate_workflow_data({"on": 42, "jobs": jobs})), 1
        )
        self.assertEqual(
            len(validate_workflows.validate_workflow_data({"on": {}, "jobs": jobs})), 1
        )

        mapping_valid = {
            True: {
                "push": None,
                "pull_request": {"branches": ["master"]},
                "workflow_dispatch": None,
                "release": {"types": ["published"]},
            },
            "jobs": jobs,
        }
        self.assertEqual(validate_workflows.validate_workflow_data(mapping_valid), [])

        dispatch_variants = {
            "on": {
                "workflow_dispatch": {"inputs": None},
                "pull_request_target": {},
            },
            "jobs": jobs,
        }
        self.assertEqual(validate_workflows.validate_workflow_data(dispatch_variants), [])

        dispatch_empty = {"on": {"workflow_dispatch": {}}, "jobs": jobs}
        self.assertEqual(validate_workflows.validate_workflow_data(dispatch_empty), [])

        mapping_invalid = {
            "on": {
                "unknown_event": None,
                "push": "invalid",
                "pull_request": {"branches": [], "tags": ["   "]},
                "workflow_dispatch": "invalid",
            },
            "jobs": jobs,
        }
        self.assertEqual(len(validate_workflows.validate_workflow_data(mapping_invalid)), 5)

        bad_inputs = {
            "on": {"workflow_dispatch": {"inputs": {"version": "not-a-dict"}}},
            "jobs": jobs,
        }
        self.assertEqual(len(validate_workflows.validate_workflow_data(bad_inputs)), 1)

    def test_document_and_jobs_validation(self) -> None:
        """Verify root document, ``jobs``, ``needs``, reusable workflows, and ``steps`` checks."""
        self.assertEqual(len(validate_workflows.validate_workflow_data("not-a-mapping")), 1)
        self.assertEqual(len(validate_workflows.validate_workflow_data({})), 2)
        self.assertEqual(
            len(validate_workflows.validate_workflow_data({"on": "push", "jobs": {}})), 1
        )

        reusable_and_needs = {
            "on": "push",
            "jobs": {
                "lint": {"uses": "org/repo/.github/workflows/lint.yml@main"},
                "deploy": {
                    "needs": "lint",
                    "runs-on": "ubuntu-latest",
                    "steps": [{"run": "echo deploy"}],
                },
            },
        }
        self.assertEqual(validate_workflows.validate_workflow_data(reusable_and_needs), [])

        invalid_jobs_doc = {
            "on": "push",
            "jobs": {
                "": {"runs-on": "ubuntu-latest", "steps": [{"run": "echo"}]},
                "not_dict": "bad",
                "bad_reusable": {"uses": "   "},
                "self_need": {
                    "needs": ["self_need", "missing_job"],
                    "runs-on": "",
                    "steps": [],
                },
                "bad_need_type": {
                    "needs": 123,
                    "runs-on": "ubuntu-latest",
                    "steps": ["not-a-dict", {"name": "empty-step"}],
                },
                "bad_need_item": {
                    "needs": [123],
                    "runs-on": "ubuntu-latest",
                    "steps": [{"run": "echo ok"}],
                },
                99: {"runs-on": "ubuntu-latest", "steps": [{"run": "echo"}]},
            },
        }
        errs = validate_workflows.validate_workflow_data(invalid_jobs_doc)
        self.assertEqual(len(errs), 12)

    def test_file_discovery_and_cli_main(self) -> None:
        """Verify workflow file loading, directory discovery, and ``main()`` exit codes."""
        self.assertEqual(validate_workflows.main([]), 0)
        self.assertEqual(len(validate_workflows.validate_workflow_file("missing_wf.yml")), 1)

        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertEqual(
                validate_workflows.discover_workflow_files(os.path.join(tmpdir, "nonexistent")),
                [],
            )
            os.makedirs(os.path.join(tmpdir, "dir.yml"))
            bad_yaml = os.path.join(tmpdir, "broken.yaml")
            with open(bad_yaml, "w", encoding="utf-8") as handle:
                handle.write("on: [\n")
            ignored_txt = os.path.join(tmpdir, "notes.txt")
            with open(ignored_txt, "w", encoding="utf-8") as handle:
                handle.write("ignore")

            discovered = validate_workflows.discover_workflow_files(tmpdir)
            self.assertEqual(discovered, [bad_yaml])
            self.assertEqual(validate_workflows.main([bad_yaml]), 1)

        with patch("scripts.validate_workflows.discover_workflow_files", return_value=[]):
            self.assertEqual(validate_workflows.main([]), 1)


if __name__ == "__main__":
    unittest.main()
