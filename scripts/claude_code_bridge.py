#!/usr/bin/env python3
"""Bounded, machine-readable wrapper around Claude Code print mode.

The wrapper is intentionally small: Hermes owns orchestration and verification,
while this script turns one delegated Claude Code task into sanitized JSON with
clear terminal states (success, auth/rate limit, local timeout, max-turn budget).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn, Sequence

Runner = Callable[..., subprocess.CompletedProcess[str]]

DEFAULT_CONTINUE_PROMPT = (
    "Continue the previous task. If it is complete, return the final summary. "
    "Do not push, deploy, restart services, or create git commits."
)

_SECRET_KEY_RE = re.compile(r"(?i)(api[_-]?key|token|secret|password|auth|credential|bearer)")
_SECRET_PATTERNS = [
    re.compile(
        r"(?i)\b([A-Z0-9_]*(?:API[_-]?KEY|TOKEN|SECRET|PASSWORD|AUTH|CREDENTIAL)[A-Z0-9_]*)"
        r"\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;}]+)"
    ),
    re.compile(r"(?i)\bBearer\s+([A-Za-z0-9._~+/=-]+)"),
    re.compile(r"\b(sk-(?:ant|proj|live|test|or|[A-Za-z0-9])[A-Za-z0-9._-]{8,})\b"),
]

_AUTH_NEEDLES = (
    "not logged in",
    "please run /login",
    "please login",
    "authentication required",
    "auth required",
    "invalid api key",
    "unauthorized",
)

_RATE_NEEDLES = (
    "rate limit",
    "rate_limit",
    "usage limit",
    "quota",
    "billing",
    "credit balance",
    "subscription",
    "overloaded",
)


@dataclass(frozen=True)
class BridgeConfig:
    prompt_file: Path
    workdir: Path
    timeout: float = 300.0
    max_turns: int = 10
    rounds: int = 1
    allowed_tools: tuple[str, ...] = field(default_factory=tuple)
    claude_bin: str = "claude"
    continue_prompt: str = DEFAULT_CONTINUE_PROMPT


def redact_secrets(value: Any) -> Any:
    """Return ``value`` with token-looking substrings redacted."""

    if isinstance(value, bytes):
        return redact_secrets(value.decode("utf-8", errors="replace"))
    if isinstance(value, str):
        text = value
        text = _SECRET_PATTERNS[0].sub(lambda m: f"{m.group(1)}=[REDACTED]", text)
        text = _SECRET_PATTERNS[1].sub("Bearer [REDACTED]", text)
        text = _SECRET_PATTERNS[2].sub("[REDACTED]", text)
        return text
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_secrets(item) for item in value)
    if isinstance(value, dict):
        redacted: dict[Any, Any] = {}
        for key, item in value.items():
            if _SECRET_KEY_RE.search(str(key)):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_secrets(item)
        return redacted
    return value


def _load_prompt(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8")


def _build_command(config: BridgeConfig, prompt: str, *, session_id: str | None = None) -> list[str]:
    cmd = [
        config.claude_bin,
        "-p",
        prompt,
        "--output-format",
        "json",
        "--max-turns",
        str(config.max_turns),
    ]
    if session_id:
        cmd.extend(["--resume", session_id])
    if config.allowed_tools:
        cmd.extend(["--allowedTools", ",".join(config.allowed_tools)])
    return cmd


def _parse_json_or_wrap(stdout: str, stderr: str, returncode: int) -> dict[str, Any]:
    try:
        parsed = json.loads(stdout) if stdout.strip() else {}
        if isinstance(parsed, dict):
            parsed.setdefault("_returncode", returncode)
            if stderr:
                parsed.setdefault("stderr", stderr)
            return parsed
    except json.JSONDecodeError:
        pass
    return {"_returncode": returncode, "stdout": stdout, "stderr": stderr}


def _combined_text(payload: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in ("result", "message", "error", "stdout", "stderr", "stop_reason", "terminal_reason"):
        value = payload.get(key)
        if value is not None:
            parts.append(str(value))
    return "\n".join(parts).lower()


def _classify_terminal_status(payload: Mapping[str, Any]) -> str | None:
    text = _combined_text(payload)
    if any(needle in text for needle in _AUTH_NEEDLES):
        return "auth_required"
    if any(needle in text for needle in _RATE_NEEDLES):
        return "rate_limited"
    return None


def _safe_message(payload: Mapping[str, Any]) -> str:
    for key in ("result", "message", "error", "stderr", "stdout"):
        value = payload.get(key)
        if value:
            return str(redact_secrets(str(value)))
    return ""


def run_bridge(config: BridgeConfig, *, runner: Runner = subprocess.run) -> dict[str, Any]:
    """Run Claude Code through a bounded JSON bridge."""

    prompt = _load_prompt(config.prompt_file)
    workdir = str(config.workdir)
    rounds_allowed = max(1, int(config.rounds))
    session_id: str | None = None
    round_payloads: list[dict[str, Any]] = []

    for round_index in range(1, rounds_allowed + 1):
        round_prompt = prompt if round_index == 1 else config.continue_prompt
        cmd = _build_command(config, round_prompt, session_id=session_id if round_index > 1 else None)
        try:
            proc = runner(cmd, cwd=workdir, timeout=config.timeout, text=True, capture_output=True)
        except subprocess.TimeoutExpired as exc:
            return {
                "status": "local_timeout",
                "rounds": round_index,
                "timeout": config.timeout,
                "message": "Claude Code subprocess timed out locally before returning JSON.",
                "stdout": redact_secrets(exc.output or ""),
                "stderr": redact_secrets(exc.stderr or ""),
            }

        payload = redact_secrets(_parse_json_or_wrap(proc.stdout or "", proc.stderr or "", proc.returncode))
        assert isinstance(payload, dict)
        round_payloads.append(payload)
        if payload.get("session_id"):
            session_id = str(payload["session_id"])

        subtype = str(payload.get("subtype") or "")
        is_error = bool(payload.get("is_error")) or proc.returncode != 0
        if subtype == "success" and not is_error:
            return {
                "status": "success",
                "rounds": round_index,
                "session_id": session_id,
                "message": _safe_message(payload),
                "result": payload,
            }

        classified = _classify_terminal_status(payload)
        if classified:
            return {
                "status": classified,
                "rounds": round_index,
                "session_id": session_id,
                "message": _safe_message(payload),
                "result": payload,
            }

        if subtype == "error_max_turns" and session_id and round_index < rounds_allowed:
            continue

        if subtype == "error_max_turns":
            return {
                "status": "max_turns_exhausted",
                "rounds": round_index,
                "session_id": session_id,
                "message": _safe_message(payload),
                "result": payload,
            }

        return {
            "status": "claude_error" if is_error else "unknown",
            "rounds": round_index,
            "session_id": session_id,
            "message": _safe_message(payload),
            "result": payload,
        }

    return {
        "status": "max_turns_exhausted",
        "rounds": rounds_allowed,
        "session_id": session_id,
        "message": "Claude Code reached the configured round budget.",
        "results": round_payloads,
    }


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # pragma: no cover - exercised via CLI main
        raise ValueError(f"argument error: {message}")


def _parse_args(argv: Sequence[str] | None) -> BridgeConfig:
    parser = JsonArgumentParser(description="Run Claude Code via a bounded JSON bridge")
    parser.add_argument("--prompt-file", required=True, type=Path, help="UTF-8 prompt file to pass to Claude Code")
    parser.add_argument("--workdir", type=Path, default=Path.cwd(), help="Repository/work directory for Claude Code")
    parser.add_argument("--timeout", type=float, default=300.0, help="Per-round local subprocess timeout in seconds")
    parser.add_argument("--max-turns", type=int, default=10, help="Claude Code --max-turns per round")
    parser.add_argument("--rounds", type=int, default=1, help="Maximum rounds; error_max_turns resumes the session")
    parser.add_argument(
        "--allowed-tool",
        dest="allowed_tools",
        action="append",
        default=[],
        help="Allowed Claude Code tool. Repeatable. Joined into --allowedTools.",
    )
    parser.add_argument("--claude-bin", default="claude", help="Claude Code executable path/name")
    parser.add_argument("--continue-prompt", default=DEFAULT_CONTINUE_PROMPT, help="Prompt used for resumed rounds")
    ns = parser.parse_args(argv)
    return BridgeConfig(
        prompt_file=ns.prompt_file,
        workdir=ns.workdir,
        timeout=ns.timeout,
        max_turns=ns.max_turns,
        rounds=ns.rounds,
        allowed_tools=tuple(ns.allowed_tools),
        claude_bin=ns.claude_bin,
        continue_prompt=ns.continue_prompt,
    )


def _exit_code(status: str) -> int:
    if status == "success":
        return 0
    if status in ("auth_required", "rate_limited"):
        return 2
    if status == "local_timeout":
        return 124
    return 1


def main(argv: Sequence[str] | None = None, *, runner: Runner = subprocess.run) -> int:
    try:
        config = _parse_args(argv)
        result = run_bridge(config, runner=runner)
    except Exception as exc:  # noqa: BLE001 - CLI wrapper must return JSON even on setup errors.
        result = {"status": "wrapper_error", "message": str(redact_secrets(str(exc)))}
    print(json.dumps(redact_secrets(result), ensure_ascii=False, sort_keys=True))
    return _exit_code(str(result.get("status", "wrapper_error")))


if __name__ == "__main__":
    raise SystemExit(main())
