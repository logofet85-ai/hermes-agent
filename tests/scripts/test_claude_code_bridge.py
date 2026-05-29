"""Tests for the Claude Code bridge wrapper."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import claude_code_bridge as bridge


class FakeRunner:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, cmd, *, cwd, timeout, text, capture_output):
        self.calls.append(
            {
                "cmd": list(cmd),
                "cwd": cwd,
                "timeout": timeout,
                "text": text,
                "capture_output": capture_output,
            }
        )
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def completed(stdout: str, stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(args=["claude"], returncode=returncode, stdout=stdout, stderr=stderr)


def write_prompt(tmp_path: Path, text: str = "do the work") -> Path:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text(text, encoding="utf-8")
    return prompt


def test_first_round_uses_prompt_file_json_output_workdir_allowed_tools_and_timeout(tmp_path):
    prompt = write_prompt(tmp_path)
    workdir = tmp_path / "repo"
    workdir.mkdir()
    runner = FakeRunner([
        completed(json.dumps({"subtype": "success", "result": "done", "session_id": "s1"}))
    ])

    result = bridge.run_bridge(
        bridge.BridgeConfig(
            prompt_file=prompt,
            workdir=workdir,
            timeout=17,
            max_turns=3,
            allowed_tools=("Read", "Edit"),
        ),
        runner=runner,
    )

    assert result["status"] == "success"
    call = runner.calls[0]
    assert call["cwd"] == str(workdir)
    assert call["timeout"] == 17
    assert call["cmd"][:3] == ["claude", "-p", "do the work"]
    assert "--output-format" in call["cmd"]
    assert "json" in call["cmd"]
    assert "--max-turns" in call["cmd"]
    assert "3" in call["cmd"]
    assert "--allowedTools" in call["cmd"]
    assert "Read,Edit" in call["cmd"]


def test_error_max_turns_resumes_until_success_with_safe_continue_prompt(tmp_path):
    prompt = write_prompt(tmp_path)
    runner = FakeRunner(
        [
            completed(json.dumps({"subtype": "error_max_turns", "result": "need more", "session_id": "s1"})),
            completed(json.dumps({"subtype": "success", "result": "done", "session_id": "s1"})),
        ]
    )

    result = bridge.run_bridge(
        bridge.BridgeConfig(prompt_file=prompt, workdir=tmp_path, max_turns=2, rounds=2),
        runner=runner,
    )

    assert result["status"] == "success"
    assert result["rounds"] == 2
    second_cmd = runner.calls[1]["cmd"]
    assert "--resume" in second_cmd
    assert "s1" in second_cmd
    assert second_cmd[2].startswith("Continue the previous task")


def test_auth_limit_stops_without_retrying(tmp_path):
    prompt = write_prompt(tmp_path)
    runner = FakeRunner([
        completed(json.dumps({"is_error": True, "result": "Not logged in · Please run /login"}), returncode=1)
    ])

    result = bridge.run_bridge(
        bridge.BridgeConfig(prompt_file=prompt, workdir=tmp_path, rounds=3),
        runner=runner,
    )

    assert result["status"] == "auth_required"
    assert result["rounds"] == 1
    assert len(runner.calls) == 1
    assert "Not logged in" in result["message"]


def test_successful_subscription_word_is_not_rate_limited(tmp_path):
    prompt = write_prompt(tmp_path)
    runner = FakeRunner([
        completed(json.dumps({"subtype": "success", "result": "Implemented subscription cleanup", "session_id": "s1"}))
    ])

    result = bridge.run_bridge(bridge.BridgeConfig(prompt_file=prompt, workdir=tmp_path), runner=runner)

    assert result["status"] == "success"
    assert result["message"] == "Implemented subscription cleanup"


def test_timeout_is_reported_as_local_timeout_with_redacted_output(tmp_path):
    prompt = write_prompt(tmp_path)
    timeout = subprocess.TimeoutExpired(
        cmd=["claude"],
        timeout=5,
        output="ANTHROPIC_API_KEY=sk-ant-secret-token",
        stderr="Bearer abc.def.ghi",
    )
    runner = FakeRunner([timeout])

    result = bridge.run_bridge(
        bridge.BridgeConfig(prompt_file=prompt, workdir=tmp_path, timeout=5),
        runner=runner,
    )

    assert result["status"] == "local_timeout"
    payload = json.dumps(result)
    assert "sk-ant-secret-token" not in payload
    assert "abc.def.ghi" not in payload
    assert "[REDACTED]" in payload


def test_successful_result_text_with_limit_words_is_not_misclassified(tmp_path):
    prompt = write_prompt(tmp_path)
    runner = FakeRunner(
        [
            completed(
                json.dumps(
                    {
                        "subtype": "success",
                        "result": "Updated billing and subscription docs",
                        "session_id": "s1",
                    }
                )
            )
        ]
    )

    result = bridge.run_bridge(
        bridge.BridgeConfig(prompt_file=prompt, workdir=tmp_path),
        runner=runner,
    )

    assert result["status"] == "success"


def test_timeout_bytes_are_decoded_redacted_and_cli_stays_json(tmp_path, capsys):
    prompt = write_prompt(tmp_path)
    timeout = subprocess.TimeoutExpired(
        cmd=["claude"],
        timeout=5,
        output=b"ANTHROPIC_API_KEY=sk-ant...bytes",
        stderr=b"Bearer abc.def.ghi",
    )
    runner = FakeRunner([timeout])

    exit_code = bridge.main(
        ["--prompt-file", str(prompt), "--workdir", str(tmp_path), "--timeout", "5"],
        runner=runner,
    )

    assert exit_code == 124
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "local_timeout"
    payload = json.dumps(printed)
    assert "sk-ant...bytes" not in payload
    assert "abc.def.ghi" not in payload
    assert "[REDACTED]" in payload


def test_structured_secret_keys_are_redacted_even_for_plain_values():
    redacted = bridge.redact_secrets(
        {
            "api_key": "plain-secret-value",
            "nested": {"token": "another-plain-secret"},
            "safe": "visible",
        }
    )

    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["nested"]["token"] == "[REDACTED]"
    assert redacted["safe"] == "visible"


def test_string_secret_forms_are_redacted():
    redacted = bridge.redact_secrets(
        'PASSWORD="quoted-secret" ANTHROPIC_API_KEY: abcdef token=plain Bearer abc.def.ghi'
    )

    assert "quoted-secret" not in redacted
    assert "abcdef" not in redacted
    assert "plain" not in redacted
    assert "abc.def.ghi" not in redacted
    assert redacted.count("[REDACTED]") >= 4


def test_cli_prints_machine_readable_json(tmp_path, capsys):
    prompt = write_prompt(tmp_path)
    runner = FakeRunner([
        completed(json.dumps({"subtype": "success", "result": "ok", "session_id": "s1"}))
    ])

    exit_code = bridge.main(
        ["--prompt-file", str(prompt), "--workdir", str(tmp_path), "--max-turns", "1"],
        runner=runner,
    )

    assert exit_code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "success"
    assert printed["session_id"] == "s1"


def test_cli_returns_nonzero_for_auth_required(tmp_path, capsys):
    prompt = write_prompt(tmp_path)
    runner = FakeRunner([completed('{"result":"Not logged in"}', returncode=1)])

    exit_code = bridge.main(["--prompt-file", str(prompt), "--workdir", str(tmp_path)], runner=runner)

    assert exit_code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "auth_required"


def test_cli_invalid_args_still_prints_json(capsys):
    exit_code = bridge.main([], runner=FakeRunner([]))

    assert exit_code == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "wrapper_error"
    assert "argument error" in printed["message"]
