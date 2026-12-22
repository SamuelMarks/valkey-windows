#!/usr/bin/env python3
"""Unified typed error enumeration and exception class for valkey-windows scripts."""

from __future__ import annotations

from enum import IntEnum


class ValkeyScriptErrorCode(IntEnum):
    """Single typed error code enumeration for all valkey-windows Python tooling."""

    OK = 0
    CLI_USAGE = 1
    SUBPROCESS_FAILED = 2
    COMMAND_NOT_FOUND = 3
    LINE_ENDING_VIOLATION = 4
    ENCODING_VIOLATION = 5
    WORKFLOW_INVALID = 6
    ZERO_PATCH_VIOLATION = 7
    POLYFILL_CONTRACT_VIOLATION = 8


class ValkeyScriptError(Exception):
    """Typed exception carrying a :class:`ValkeyScriptErrorCode` diagnostic."""

    def __init__(self, code: ValkeyScriptErrorCode, message: str) -> None:
        """Initialize the typed script error.

        Args:
            code: Enumerated error classification code.
            message: Human-readable diagnostic description.
        """
        super().__init__(message)
        self.code: ValkeyScriptErrorCode = code
        self.message: str = message
