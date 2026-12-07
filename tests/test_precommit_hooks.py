#!/usr/bin/env python3
"""Unit and architectural verification tests for valkey-windows scripts, CMake, and CI."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from scripts import build as build_script
from scripts import enforce_gitattributes, precommit_matrix, validate_workflows
from scripts import test as test_script

CRLF = bytes([13, 10])
LF = bytes([10])
CR = bytes([13])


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
            tmp.write(b"patch header" + LF + b"--- a/file" + LF)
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
                handle.write(b"patch header" + CRLF + b"--- a/file" + LF)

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
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=None)
    def test_run_build_no_cmake(self, _mock_find: MagicMock) -> None:
        """Verify ``run_build`` skips cleanly when no ``CMakeLists.txt`` exists."""
        self.assertEqual(precommit_matrix.run_build(), 0)

    @patch("os.name", "nt")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=".")
    @patch("scripts.precommit_matrix.has_native_msvc", return_value=False)
    def test_run_build_windows_missing_msvc(
        self,
        _mock_has_msvc: MagicMock,
        _mock_find: MagicMock,
    ) -> None:
        """Verify ``run_build`` skips on Windows when ``cl.exe`` is absent."""
        self.assertEqual(precommit_matrix.run_build(), 0)

    @patch("os.name", "nt")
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
    ) -> None:
        """Verify native Windows MSVC configure and build invocation."""
        self.assertEqual(precommit_matrix.run_build(), 0)
        self.assertEqual(mock_run_cmd.call_count, 2)

    @patch("os.name", "posix")
    @patch("scripts.precommit_matrix.find_cmake_source_dir", return_value=".")
    @patch("scripts.precommit_matrix.get_msvc_wine_env", return_value=None)
    def test_run_build_posix_missing_wine(
        self,
        _mock_wine: MagicMock,
        _mock_find: MagicMock,
    ) -> None:
        """Verify ``run_build`` skips on POSIX when Wine MSVC is unavailable."""
        self.assertEqual(precommit_matrix.run_build(), 0)

    @patch("os.name", "posix")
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
    ) -> None:
        """Verify POSIX Wine build both with and without ``cl`` on ``PATH``."""
        with patch.object(precommit_matrix, "is_tool", return_value=True):
            self.assertEqual(precommit_matrix.run_build(), 0)
            cfg_args = mock_run_cmd.call_args_list[0].args[0]
            self.assertIn("-DCMAKE_CXX_COMPILER=cl", cfg_args)

        mock_run_cmd.reset_mock()
        with patch.object(precommit_matrix, "is_tool", return_value=False):
            self.assertEqual(precommit_matrix.run_build(), 0)
            cfg_args_no_cxx = mock_run_cmd.call_args_list[0].args[0]
            self.assertNotIn("-DCMAKE_CXX_COMPILER=cl", cfg_args_no_cxx)

    @patch("os.name", "nt")
    @patch("os.path.exists", return_value=False)
    def test_run_test_windows_missing_build_dir(self, _mock_exists: MagicMock) -> None:
        """Verify ``run_test`` skips on Windows when ``build_msvc`` is missing."""
        self.assertEqual(precommit_matrix.run_test(), 0)

    @patch("os.name", "nt")
    @patch("os.path.exists", return_value=True)
    @patch("scripts.precommit_matrix.run_cmd")
    def test_run_test_windows_success(
        self,
        mock_run_cmd: MagicMock,
        _mock_exists: MagicMock,
    ) -> None:
        """Verify CTest invocation on Windows."""
        self.assertEqual(precommit_matrix.run_test(), 0)
        mock_run_cmd.assert_called_once()

    @patch("os.name", "posix")
    @patch("os.path.exists", return_value=False)
    def test_run_test_posix_missing_build_dir(self, _mock_exists: MagicMock) -> None:
        """Verify ``run_test`` skips on POSIX when ``build_msvc_wine`` is missing."""
        self.assertEqual(precommit_matrix.run_test(), 0)

    @patch("os.name", "posix")
    @patch("os.path.exists", return_value=True)
    @patch("scripts.precommit_matrix.get_msvc_wine_env", return_value=None)
    def test_run_test_posix_missing_wine(
        self,
        _mock_wine: MagicMock,
        _mock_exists: MagicMock,
    ) -> None:
        """Verify ``run_test`` skips on POSIX when Wine MSVC is unavailable."""
        self.assertEqual(precommit_matrix.run_test(), 0)

    @patch("os.name", "posix")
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

    def test_entry_wrappers_and_path_helper(self) -> None:
        """Verify ``scripts/build.py`` and ``scripts/test.py`` path setup and entrypoints."""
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
            patch.object(precommit_matrix, "run_test", return_value=0) as mock_t,
            patch.object(sys, "argv", ["test.py"]),
        ):
            self.assertEqual(test_script.main(), 0)
            mock_t.assert_called_once_with(None)

    @patch("scripts.precommit_matrix.run_build", return_value=0)
    @patch("scripts.precommit_matrix.run_test", return_value=0)
    def test_precommit_matrix_cli(
        self,
        _mock_test: MagicMock,
        _mock_build: MagicMock,
    ) -> None:
        """Verify CLI dispatch and exit status handling in ``precommit_matrix.main``."""
        for argv, expected_code in (
            (["precommit_matrix.py"], 1),
            (["precommit_matrix.py", "build"], 0),
            (["precommit_matrix.py", "test", "msvc"], 0),
            (["precommit_matrix.py", "invalid_job"], 1),
        ):
            with patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as ctx:
                precommit_matrix.main()
            self.assertEqual(ctx.exception.code, expected_code)


class TestPackagingAndArchitecture(unittest.TestCase):
    """Test suite verifying CPack syntax, CMake modernization, patch policy, and CI workflow."""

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

    def test_patch_cpack_escaping_and_policy(self) -> None:
        """Verify NSIS escaping, CMake-only hunks, and unpinned ``auto-win-msvc`` master."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.assertFalse(
            os.path.exists(os.path.join(repo_root, "patch_auto_win_msvc.cmake")),
            "patch_auto_win_msvc.cmake must not exist; use unpatched ../auto-win-msvc master",
        )

        patch_path = os.path.join(repo_root, "patches", "0001-Windows-native-builds.patch")
        self.assertTrue(os.path.isfile(patch_path))

        with open(patch_path, encoding="utf-8") as handle:
            content = handle.read()

        bs = chr(92)
        dq = chr(34)
        self.assertNotIn(
            f"${bs}{dq}$INSTDIR{bs}bin{bs}valkey-service.exe${bs}{dq}",
            content,
            "Found invalid NSIS command string in patch file",
        )
        self.assertIn(f"{bs * 4}bin{bs * 4}valkey-service.exe", content)
        self.assertIn(f"{bs * 3}{dq}", content)
        self.assertIn("GIT_TAG        master", content)
        self.assertIn('AUTO_WIN_MSVC_CRT "Shared"', content)
        self.assertIn("EXCLUDE_FROM_ALL", content)

        diff_targets = re.findall(r"^\+\+\+ b/(.+)$", content, flags=re.MULTILINE)
        self.assertGreater(len(diff_targets), 0)
        for target_file in diff_targets:
            self.assertTrue(
                target_file.endswith(("CMakeLists.txt", ".cmake")),
                f"Patch must only modify CMake files, found: {target_file}",
            )

        c_diff = subprocess.run(
            ["git", "diff", "HEAD", "--", "*.c", "*.h"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(c_diff.stdout, "", "No edits to .c/.h files are permitted")

    def test_repo_and_patch_modern_cmake(self) -> None:
        """Verify target-scoped CMake commands and visibility keywords in repo and patch."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        for rel_path in ("CMakeLists.txt", os.path.join("tests", "CMakeLists.txt")):
            full_path = os.path.join(repo_root, rel_path)
            with open(full_path, encoding="utf-8") as handle:
                content = handle.read()

            self.assertIsNone(self.FORBIDDEN_GLOBALS_PATTERN.search(content))
            self.assertIsNone(self.FORBIDDEN_FLAGS_PATTERN.search(content))
            for match in self.TARGET_CMD_PATTERN.finditer(content):
                self.assertRegex(match.group(2), r"\b(?:PRIVATE|PUBLIC|INTERFACE)\b")

        with open(os.path.join(repo_root, "tests", "CMakeLists.txt"), encoding="utf-8") as handle:
            tests_cmake = handle.read()
        self.assertNotIn("project(", tests_cmake)
        self.assertNotIn("enable_testing(", tests_cmake)
        self.assertNotIn("SanityCheck", tests_cmake)

        patch_path = os.path.join(repo_root, "patches", "0001-Windows-native-builds.patch")
        with open(patch_path, encoding="utf-8") as handle:
            added_cmake = "".join(
                line[1:] for line in handle if line.startswith("+") and not line.startswith("+++")
            )

        self.assertIsNone(self.FORBIDDEN_GLOBALS_PATTERN.search(added_cmake))
        self.assertIsNone(self.FORBIDDEN_FLAGS_PATTERN.search(added_cmake))
        self.assertIn("AUTO_WIN_MSVC_BUILD_TESTING OFF", added_cmake)
        self.assertIn("add_library(valkey_msvc_compat INTERFACE)", added_cmake)
        self.assertNotIn("win_kill", added_cmake)

        for match in self.TARGET_CMD_PATTERN.finditer(added_cmake):
            self.assertRegex(match.group(2), r"\b(?:PRIVATE|PUBLIC|INTERFACE)\b")

    def test_patch_fmtargs_command_and_lua_headers(self) -> None:
        """Verify ``generate_fmtargs_h`` CMake escaping/execution and Lua 64-bit header patching."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        patch_path = os.path.join(repo_root, "patches", "0001-Windows-native-builds.patch")
        with open(patch_path, encoding="utf-8") as handle:
            added_lines = [
                line[1:] for line in handle if line.startswith("+") and not line.startswith("+++")
            ]
        added_cmake = "".join(added_lines)

        self.assertNotIn("CMAKE_HOST_WIN32", added_cmake)
        self.assertIn("LUA_ENGINE_HDRS", added_cmake)
        self.assertIn(
            '"${CMAKE_CURRENT_BINARY_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}"',
            added_cmake,
        )

        command_lines = [line for line in added_lines if line.lstrip().startswith("COMMAND ")]
        self.assertGreater(len(command_lines), 0)
        unescaped_ctrl = re.compile(r"(?<!\\)\\[nrt]")
        for cmd_line in command_lines:
            self.assertIsNone(
                unescaped_ctrl.search(cmd_line),
                f"CMake COMMAND contains literal newline/tab escape hazard: {cmd_line!r}",
            )

        py_wrappers = re.findall(
            r'file\(WRITE "\$\{CMAKE_BINARY_DIR\}/generate_fmtargs_wrapper\.py" '
            r"\[\[\n(.*?)\n\]\]\)",
            added_cmake,
            flags=re.DOTALL,
        )
        self.assertEqual(len(py_wrappers), 1)
        wrapper_code = py_wrappers[0]
        self.assertIn(
            'COMMAND "${PYTHON_EXE}" "${CMAKE_BINARY_DIR}/generate_fmtargs_wrapper.py"',
            added_cmake,
        )
        self.assertIn("VERBATIM)", added_cmake)

        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            utils_dir = os.path.join(tmpdir, "utils")
            os.makedirs(src_dir)
            os.makedirs(utils_dir)
            wrapper_path = os.path.join(tmpdir, "generate_fmtargs_wrapper.py")
            fmtargs_path = os.path.join(src_dir, "fmtargs.h")
            gen_script = os.path.join(utils_dir, "generate-fmtargs.py")

            with open(wrapper_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(wrapper_code + "\n")

            with open(gen_script, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    "print('/* Everything below this line is automatically generated */')\n"
                    "print('#define GENERATED_OK 1')\n"
                    "print('#endif')\n"
                )

            initial_crlf = (
                b"#ifndef FMTARGS_H"
                + CRLF
                + b"#define FMTARGS_H"
                + CRLF
                + b"/* Everything below this line is stale */"
                + CRLF
                + b"#define STALE_MACRO 1"
                + CRLF
                + b"#endif"
                + CRLF
            )
            with open(fmtargs_path, "wb") as handle:
                handle.write(initial_crlf)

            res_ok = subprocess.run(
                [sys.executable, wrapper_path],
                cwd=src_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
            with open(fmtargs_path, "rb") as handle:
                regenerated = handle.read()
            self.assertNotIn(CRLF, regenerated)
            self.assertNotIn(b"/* /*", regenerated)
            self.assertNotIn(b"STALE_MACRO", regenerated)
            self.assertIn(b"#define GENERATED_OK 1\n#endif\n", regenerated)

            no_marker = b"#ifndef FMTARGS_H\n#define FMTARGS_H\n"
            with open(fmtargs_path, "wb") as handle:
                handle.write(no_marker)
            res_nomarker = subprocess.run(
                [sys.executable, wrapper_path],
                cwd=src_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_nomarker.returncode, 0, res_nomarker.stderr)
            with open(fmtargs_path, "rb") as handle:
                appended = handle.read()
            self.assertTrue(appended.startswith(no_marker))
            self.assertIn(b"#define GENERATED_OK 1\n#endif\n", appended)

            with open(gen_script, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("import sys\nsys.exit(2)\n")
            res_fail = subprocess.run(
                [sys.executable, wrapper_path],
                cwd=src_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_fail.returncode, 0)
            with open(fmtargs_path, "rb") as handle:
                after_fail = handle.read()
            self.assertEqual(after_fail, appended)

    def test_ci_workflow_invariants(self) -> None:
        """Verify CI workflow schema, WiX/NSIS setup, unpinned master, and QA + CTest gates."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        wf_path = os.path.join(repo_root, ".github", "workflows", "release.yml")
        self.assertEqual(validate_workflows.validate_workflow_file(wf_path), [])

        with open(wf_path, encoding="utf-8") as handle:
            wf = handle.read()

        self.assertIn("repository: SamuelMarks/auto-win-msvc", wf)
        self.assertIn("ref: master", wf)
        self.assertIn("wixtoolset", wf)
        self.assertIn("makensis", wf)
        self.assertIn("ctest --test-dir build_tests", wf)
        self.assertIn("mypy --strict scripts tests", wf)
        self.assertIn("interrogate --fail-under=100", wf)


class TestValidateWorkflows(unittest.TestCase):
    """Test suite for ``scripts/validate_workflows.py``."""

    def test_cron_and_schedule_validation(self) -> None:
        """Verify 5-field cron validation and rejection of null/empty ``on.schedule``."""
        self.assertTrue(validate_workflows.is_valid_cron_expression("0 0 * * 0"))
        self.assertFalse(validate_workflows.is_valid_cron_expression("0 0 * *"))
        self.assertFalse(validate_workflows.is_valid_cron_expression(""))

        base_jobs = {"qa": {"runs-on": "ubuntu-latest", "steps": [{"run": "echo ok"}]}}
        # Exact regression from commit 236c6be: commented-out cron leaving `schedule: None`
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
