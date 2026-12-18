#!/usr/bin/env python3
"""Validate GitHub Actions workflow YAML files against schema and zero-patch rules.

Catches server-side GitHub Actions workflow parse errors before commit or push,
including empty/null ``on.schedule`` triggers (which pass generic YAML syntax
checks), malformed 5-field POSIX cron strings, invalid event filter lists,
missing job execution definitions, dangling ``needs`` job dependencies, and
forbidden ``git apply`` / ``.patch`` / ``PATCH_COMMAND`` steps.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence

import yaml

if __package__ in (None, ""):  # pragma: no cover
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scripts.errors import ValkeyScriptError, ValkeyScriptErrorCode

FORBIDDEN_STEP_RUN_RE = re.compile(
    r"(?:\bgit\s+apply\b|\bPATCH_COMMAND\b|\.patch\b|\.diff\b|\bstring\s*\(\s*(?:REGEX\s+)?REPLACE\b)",
    re.IGNORECASE,
)

KNOWN_EVENTS: frozenset[str] = frozenset(
    {
        "branch_protection_rule",
        "check_run",
        "check_suite",
        "create",
        "delete",
        "deployment",
        "deployment_status",
        "discussion",
        "discussion_comment",
        "fork",
        "gollum",
        "issue_comment",
        "issues",
        "label",
        "merge_group",
        "milestone",
        "page_build",
        "project",
        "project_card",
        "project_column",
        "public",
        "pull_request",
        "pull_request_review",
        "pull_request_review_comment",
        "pull_request_target",
        "push",
        "registry_package",
        "release",
        "repository_dispatch",
        "schedule",
        "status",
        "watch",
        "workflow_call",
        "workflow_dispatch",
        "workflow_run",
    }
)

REF_FILTER_KEYS: tuple[str, ...] = (
    "branches",
    "branches-ignore",
    "tags",
    "tags-ignore",
    "paths",
    "paths-ignore",
)


def is_valid_cron_expression(cron: str) -> bool:
    """Check whether a cron string is a non-empty 5-field POSIX cron expression.

    Args:
        cron: Cron schedule expression string to validate.

    Returns:
        ``True`` if ``cron`` contains exactly 5 whitespace-separated fields,
        ``False`` otherwise.
    """
    fields = cron.strip().split()
    return len(fields) == 5


def _validate_schedule_trigger(schedule_cfg: object) -> list[str]:
    """Validate an ``on.schedule`` trigger configuration node.

    Args:
        schedule_cfg: Parsed YAML value assigned to ``on.schedule``.

    Returns:
        List of validation error messages (empty if valid).
    """
    if not isinstance(schedule_cfg, list) or not schedule_cfg:
        return [
            "Trigger 'on.schedule' must be a non-empty sequence of "
            "{'cron': '<5-field POSIX cron>'} mappings."
        ]

    errors: list[str] = []
    for idx, item in enumerate(schedule_cfg):
        if not isinstance(item, Mapping):
            errors.append(f"Trigger 'on.schedule[{idx}]' must be a mapping with a 'cron' key.")
            continue
        cron_val = item.get("cron")
        if not isinstance(cron_val, str) or not is_valid_cron_expression(cron_val):
            errors.append(f"Trigger 'on.schedule[{idx}].cron' must be a 5-field POSIX cron string.")
    return errors


def _validate_event_mapping(triggers: Mapping[object, object]) -> list[str]:
    """Validate a mapping-form ``on:`` trigger block.

    Args:
        triggers: Mapping of GitHub event names to event filter configurations.

    Returns:
        List of validation error messages (empty if valid).
    """
    if not triggers:
        return ["Workflow 'on' trigger mapping must not be empty."]

    errors: list[str] = []
    for raw_event, cfg in triggers.items():
        if not isinstance(raw_event, str) or raw_event not in KNOWN_EVENTS:
            errors.append(f"Unknown or non-string workflow trigger event: {raw_event!r}.")
            continue

        if raw_event == "schedule":
            errors.extend(_validate_schedule_trigger(cfg))
        elif raw_event in ("push", "pull_request", "pull_request_target") and cfg is not None:
            if not isinstance(cfg, Mapping):
                errors.append(f"Trigger 'on.{raw_event}' must be a mapping or null.")
            else:
                for filter_key in REF_FILTER_KEYS:
                    if filter_key in cfg:
                        filter_val = cfg[filter_key]
                        if (
                            not isinstance(filter_val, list)
                            or not filter_val
                            or not all(
                                isinstance(entry, str) and bool(entry.strip())
                                for entry in filter_val
                            )
                        ):
                            errors.append(
                                f"Trigger 'on.{raw_event}.{filter_key}' must be a "
                                "non-empty list of non-empty strings."
                            )
        elif raw_event == "workflow_dispatch" and cfg is not None:
            if not isinstance(cfg, Mapping):
                errors.append("Trigger 'on.workflow_dispatch' must be a mapping or null.")
            elif "inputs" in cfg and cfg["inputs"] is not None:
                inputs = cfg["inputs"]
                if not isinstance(inputs, Mapping) or not all(
                    isinstance(k, str) and isinstance(v, Mapping) for k, v in inputs.items()
                ):
                    errors.append(
                        "Trigger 'on.workflow_dispatch.inputs' must map input names to mappings."
                    )
    return errors


def _validate_triggers(triggers: object) -> list[str]:
    """Validate the top-level ``on`` section of a GitHub Actions workflow.

    Args:
        triggers: Parsed YAML object for the ``on`` key.

    Returns:
        List of validation error messages (empty if valid).
    """
    if isinstance(triggers, str):
        if triggers == "schedule":
            return [
                "Trigger 'schedule' requires a list of cron mappings and cannot be a bare string."
            ]
        if triggers not in KNOWN_EVENTS:
            return [f"Unknown workflow trigger event: {triggers!r}."]
        return []

    if isinstance(triggers, list):
        if not triggers:
            return ["Workflow 'on' trigger list must not be empty."]
        errors: list[str] = []
        for entry in triggers:
            if entry == "schedule":
                errors.append(
                    "Trigger 'schedule' requires a mapping with cron items, not a list entry."
                )
            elif not isinstance(entry, str) or entry not in KNOWN_EVENTS:
                errors.append(f"Unknown workflow trigger event in list: {entry!r}.")
        return errors

    if isinstance(triggers, Mapping):
        return _validate_event_mapping(triggers)

    return ["Workflow 'on' section must be an event string, list of events, or mapping."]


def _validate_job_needs(job_id: str, needs_val: object, all_job_ids: frozenset[str]) -> list[str]:
    """Validate ``needs`` dependencies for a single workflow job.

    Args:
        job_id: Identifier of the job declaring ``needs``.
        needs_val: Parsed YAML value of ``jobs.<job_id>.needs``.
        all_job_ids: Complete set of job identifiers defined in ``jobs``.

    Returns:
        List of validation error messages (empty if valid).
    """
    needed: list[str] = []
    if isinstance(needs_val, str):
        needed.append(needs_val)
    elif isinstance(needs_val, list) and needs_val:
        for item in needs_val:
            if not isinstance(item, str):
                return [
                    f"Job '{job_id}' has invalid 'needs'; expected job ID string or non-empty list."
                ]
            needed.append(item)
    else:
        return [f"Job '{job_id}' has invalid 'needs'; expected job ID string or non-empty list."]

    errors: list[str] = []
    for target in needed:
        if target == job_id:
            errors.append(f"Job '{job_id}' cannot depend on itself in 'needs'.")
        elif target not in all_job_ids:
            errors.append(f"Job '{job_id}' references undefined job '{target}' in 'needs'.")
    return errors


def _validate_step_zero_patch(job_id: str, step_idx: int, run_script: str) -> list[str]:
    """Ensure a workflow ``run`` step does not invoke forbidden patch commands.

    Args:
        job_id: Workflow job identifier.
        step_idx: Zero-based step index within ``job_id``.
        run_script: Shell/PowerShell script text from ``step['run']``.

    Returns:
        List of zero-patch policy error messages (empty if compliant).
    """
    match = FORBIDDEN_STEP_RUN_RE.search(run_script)
    if match is None:
        return []
    err = ValkeyScriptError(
        ValkeyScriptErrorCode.ZERO_PATCH_VIOLATION,
        f"Step {step_idx} in job '{job_id}' contains forbidden patch token {match.group(0)!r}.",
    )
    return [err.message]


def _validate_jobs(jobs: object) -> list[str]:
    """Validate the top-level ``jobs`` section of a GitHub Actions workflow.

    Args:
        jobs: Parsed YAML object for the ``jobs`` key.

    Returns:
        List of validation error messages (empty if valid).
    """
    if not isinstance(jobs, Mapping) or not jobs:
        return ["Workflow must define a non-empty 'jobs' mapping."]

    job_ids: frozenset[str] = frozenset(k for k in jobs if isinstance(k, str))
    errors: list[str] = []

    for raw_id, job_cfg in jobs.items():
        if not isinstance(raw_id, str) or not raw_id.strip():
            errors.append(f"Invalid job identifier: {raw_id!r}.")
            continue
        if not isinstance(job_cfg, Mapping):
            errors.append(f"Job '{raw_id}' definition must be a mapping.")
            continue

        if "needs" in job_cfg:
            errors.extend(_validate_job_needs(raw_id, job_cfg["needs"], job_ids))

        if "uses" in job_cfg:
            if not isinstance(job_cfg["uses"], str) or not job_cfg["uses"].strip():
                errors.append(f"Reusable workflow job '{raw_id}' must have a non-empty 'uses'.")
        else:
            runs_on = job_cfg.get("runs-on")
            valid_runs_on = (isinstance(runs_on, str) and bool(runs_on.strip())) or (
                isinstance(runs_on, list)
                and bool(runs_on)
                and all(isinstance(label, str) and bool(label.strip()) for label in runs_on)
            )
            if not valid_runs_on:
                errors.append(f"Job '{raw_id}' must define a non-empty 'runs-on' runner.")

            steps = job_cfg.get("steps")
            if not isinstance(steps, list) or not steps:
                errors.append(f"Job '{raw_id}' must define a non-empty 'steps' sequence.")
            else:
                for idx, step in enumerate(steps):
                    if not isinstance(step, Mapping):
                        errors.append(f"Step {idx} in job '{raw_id}' must be a mapping.")
                        continue
                    run_val = step.get("run")
                    has_uses = isinstance(step.get("uses"), str) and bool(str(step["uses"]).strip())
                    has_run = isinstance(run_val, str) and bool(run_val.strip())
                    if not (has_uses or has_run):
                        errors.append(
                            f"Step {idx} in job '{raw_id}' must define a non-empty 'uses' or 'run'."
                        )
                    elif isinstance(run_val, str):
                        errors.extend(_validate_step_zero_patch(raw_id, idx, run_val))

    return errors


def validate_workflow_data(data: object) -> list[str]:
    """Validate a parsed GitHub Actions workflow document structure.

    Note:
        PyYAML implements YAML 1.1 boolean resolution, which parses an unquoted
        top-level ``on:`` key as boolean ``True`` rather than ``"on"``. Both
        keys are accepted here.

    Args:
        data: Parsed YAML object returned by ``yaml.safe_load``.

    Returns:
        List of validation error messages (empty when the workflow is valid).
    """
    if not isinstance(data, Mapping):
        return ["Workflow document root must be a YAML mapping."]

    errors: list[str] = []
    if "on" in data:
        triggers = data["on"]
    elif True in data:
        triggers = data[True]
    else:
        errors.append("Workflow is missing required top-level 'on' trigger section.")
        triggers = None

    if triggers is not None:
        errors.extend(_validate_triggers(triggers))

    if "jobs" not in data:
        errors.append("Workflow is missing required top-level 'jobs' section.")
    else:
        errors.extend(_validate_jobs(data["jobs"]))

    return errors


def validate_workflow_file(file_path: str) -> list[str]:
    """Load and validate a single GitHub Actions workflow YAML file.

    Args:
        file_path: Path to the workflow ``.yml`` or ``.yaml`` file.

    Returns:
        List of validation error messages (empty when the file is valid).
    """
    if not os.path.isfile(file_path):
        err = ValkeyScriptError(
            ValkeyScriptErrorCode.WORKFLOW_INVALID,
            f"Workflow file not found: {file_path}",
        )
        return [err.message]

    try:
        with open(file_path, encoding="utf-8") as handle:
            parsed: object = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError) as exc:
        err = ValkeyScriptError(
            ValkeyScriptErrorCode.WORKFLOW_INVALID,
            f"Failed to parse YAML in {file_path}: {exc}",
        )
        return [err.message]

    return validate_workflow_data(parsed)


def discover_workflow_files(workflows_dir: str | None = None) -> list[str]:
    """Discover ``.yml`` and ``.yaml`` files inside ``.github/workflows``.

    Args:
        workflows_dir: Optional directory path override. Defaults to
            ``<repo_root>/.github/workflows``.

    Returns:
        Sorted list of workflow file paths.
    """
    target_dir = (
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows"))
        if workflows_dir is None
        else workflows_dir
    )
    if not os.path.isdir(target_dir):
        return []

    return sorted(
        os.path.join(target_dir, entry)
        for entry in os.listdir(target_dir)
        if entry.endswith((".yml", ".yaml")) and os.path.isfile(os.path.join(target_dir, entry))
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Validate workflow files passed via CLI or discovered in ``.github/workflows``.

    Args:
        argv: Optional CLI argument sequence. Defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` if all inspected workflows pass validation, ``1`` otherwise.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    targets = args if args else discover_workflow_files()
    if not targets:
        print("No GitHub Actions workflow files found to validate.", file=sys.stderr)
        return int(ValkeyScriptErrorCode.CLI_USAGE)

    failed = False
    for path in targets:
        errors = validate_workflow_file(path)
        for err in errors:
            print(f"[ERROR] {path}: {err}", file=sys.stderr)
            failed = True

    return int(ValkeyScriptErrorCode.CLI_USAGE) if failed else int(ValkeyScriptErrorCode.OK)


if __name__ == "__main__":
    sys.exit(main())
