"""Tests for the Grok web tool backed by Kimi WebBridge."""

import json

import requests


class _FakeResponse:
    def __init__(self, payload, *, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(f"{self.status_code} Error")
            err.response = self
            raise err

    def json(self):
        return self._payload


def test_ask_grok_web_schema_is_high_level_and_no_url_escape():
    from tools.grok_web_tool import ASK_GROK_WEB_SCHEMA

    props = ASK_GROK_WEB_SCHEMA["parameters"]["properties"]

    assert ASK_GROK_WEB_SCHEMA["name"] == "ask_grok_web"
    assert ASK_GROK_WEB_SCHEMA["parameters"]["required"] == ["prompt"]
    assert "prompt" in props
    assert "url" not in props
    assert "selector" not in props
    assert "code" not in props


def test_ask_grok_web_registered_in_registry():
    import tools.grok_web_tool  # noqa: F401 — ensure registration runs
    from tools.registry import registry

    entry = registry.get_entry("ask_grok_web")

    assert entry is not None
    assert entry.toolset == "grok_web"
    assert entry.check_fn is not None
    assert entry.requires_env == []
    assert entry.emoji == "🤖"


def test_grok_web_toolset_resolves_to_ask_grok_web():
    from toolsets import resolve_toolset

    assert resolve_toolset("grok_web") == ["ask_grok_web"]


def test_answer_js_avoids_page_wide_main_and_short_answer_filter():
    from tools.grok_web_tool import _answer_js

    code = _answer_js("short prompt")

    assert "'main'" not in code
    assert "text.length <= 20" not in code
    assert "text.length > 20" not in code


def test_answer_js_escapes_js_line_separators():
    from tools.grok_web_tool import _answer_js

    code = _answer_js("a\u2028b\u2029c")

    assert "a\\u2028b\\u2029c" in code
    assert "a\u2028b" not in code


def test_transient_grok_search_status_is_not_treated_as_final_answer():
    from tools.grok_web_tool import _answer_js, _is_transient_answer

    assert _is_transient_answer("Searching for current X trends") is True
    assert _is_transient_answer("Browsing getdaytrends for current X trends") is True
    assert _is_transient_answer("Current X trends snapshot: Blue Origin, IPL, Hajj") is False
    assert "isTransient(text)" in _answer_js("current trends")


def test_grok_web_is_configurable_but_default_off():
    from hermes_cli.tools_config import CONFIGURABLE_TOOLSETS, _DEFAULT_OFF_TOOLSETS, _get_platform_tools

    assert any(ts_key == "grok_web" for ts_key, _, _ in CONFIGURABLE_TOOLSETS)
    assert "grok_web" in _DEFAULT_OFF_TOOLSETS
    assert "grok_web" not in _get_platform_tools({}, "cli", include_default_mcp_servers=False)


def test_ask_grok_web_happy_path_uses_only_grok_home(monkeypatch):
    from tools.grok_web_tool import ask_grok_web_tool

    posts = []

    def fake_get(url, timeout=None):
        assert url == "http://127.0.0.1:10086/status"
        return _FakeResponse({"running": True, "extension_connected": True})

    def fake_post(url, json=None, timeout=None):
        assert url == "http://127.0.0.1:10086/command"
        posts.append(json)
        action = json["action"]
        args = json.get("args", {})
        if action == "navigate":
            assert args["url"] == "https://grok.com/"
            assert args["newTab"] is True
            assert "accounts.x.ai" not in args["url"]
            return _FakeResponse({"ok": True, "data": {"url": args["url"]}})
        if action == "evaluate" and len([p for p in posts if p["action"] == "evaluate"]) == 1:
            return _FakeResponse(
                {
                    "ok": True,
                    "data": {
                        "result": {
                            "url": "https://grok.com/",
                            "title": "Grok",
                            "text": "Ask Grok anything",
                            "blocked": False,
                            "needs_manual_action": False,
                        }
                    },
                }
            )
        if action == "snapshot":
            typed_seen = any(p["action"] == "key_type" for p in posts)
            buttons = [
                {"role": "button", "name": "Прикрепить", "ref": "@e29"},
                {"role": "button", "name": "Выбор модели", "ref": "@e30"},
            ]
            if typed_seen:
                buttons.append({"role": "button", "name": "Отправить", "ref": "@e32"})
            return _FakeResponse(
                {
                    "ok": True,
                    "data": {
                        "tree": [
                            {"role": "textbox", "name": "Ask Grok anything", "ref": "@e28"},
                            buttons,
                        ]
                    },
                }
            )
        if action == "fill":
            raise AssertionError("ask_grok_web must not use WebBridge fill; Grok's ProseMirror composer throws extension_error: fill: Uncaught")
        if action == "click":
            assert args["selector"] == "@e28"
            return _FakeResponse({"ok": True, "data": {"success": True}})
        if action == "send_keys":
            assert args["keys"] == "Mod+A Backspace"
            return _FakeResponse({"ok": True, "data": {"success": True}})
        if action == "key_type":
            assert args["text"] == "Скажи коротко: тест"
            return _FakeResponse({"ok": True, "data": {"success": True, "length": len(args["text"])}})
        if action == "evaluate" and "clicked" in args.get("code", ""):
            assert "button" in args["code"]
            assert "отправ" in args["code"].lower()
            return _FakeResponse({"ok": True, "data": {"result": {"clicked": True, "aria": "Отправить"}}})
        if action == "close_session":
            assert json.get("args", {}) == {}
            return _FakeResponse({"ok": True, "data": {"success": True}})
        if action == "evaluate":
            return _FakeResponse(
                {
                    "ok": True,
                    "data": {
                        "result": {
                            "answer": "Короткий ответ Grok для проверки MVP.",
                            "url": "https://grok.com/",
                            "title": "Grok",
                            "text": "Короткий ответ Grok для проверки MVP.",
                            "blocked": False,
                            "needs_manual_action": False,
                        }
                    },
                }
            )
        raise AssertionError(f"unexpected action: {action}")

    monkeypatch.setattr("tools.grok_web_tool.requests.get", fake_get)
    monkeypatch.setattr("tools.grok_web_tool.requests.post", fake_post)
    monkeypatch.setattr("tools.grok_web_tool.time.sleep", lambda *_: None)

    result = json.loads(ask_grok_web_tool(prompt="Скажи коротко: тест", timeout_seconds=5))

    assert result["success"] is True
    assert result["answer"] == "Короткий ответ Grok для проверки MVP."
    assert result["source"] == "grok_web"
    assert all("accounts.x.ai" not in str(p.get("args", {}).get("url", "")) for p in posts)
    assert posts[-1]["action"] == "close_session"


def test_ask_grok_web_returns_manual_action_for_cloudflare(monkeypatch):
    from tools.grok_web_tool import ask_grok_web_tool

    def fake_get(url, timeout=None):
        return _FakeResponse({"running": True, "extension_connected": True})

    def fake_post(url, json=None, timeout=None):
        if json["action"] == "navigate":
            return _FakeResponse({"ok": True, "data": {}})
        if json["action"] == "evaluate":
            return _FakeResponse(
                {
                    "ok": True,
                    "data": {
                        "result": {
                            "url": "https://grok.com/",
                            "title": "Just a moment...",
                            "text": "Cloudflare Turnstile verification",
                            "blocked": True,
                            "needs_manual_action": True,
                        }
                    },
                }
            )
        if json["action"] == "close_session":
            return _FakeResponse({"ok": True, "data": {"success": True}})
        raise AssertionError(f"unexpected action: {json['action']}")

    monkeypatch.setattr("tools.grok_web_tool.requests.get", fake_get)
    monkeypatch.setattr("tools.grok_web_tool.requests.post", fake_post)

    result = json.loads(ask_grok_web_tool(prompt="test", timeout_seconds=5))

    assert result["success"] is False
    assert result["code"] == "needs_manual_action"
    assert "обычном Chrome/Safari" in result["error"]


def test_ask_grok_web_returns_webbridge_down_when_status_unhealthy(monkeypatch):
    from tools.grok_web_tool import ask_grok_web_tool

    def fake_get(url, timeout=None):
        return _FakeResponse({"running": True, "extension_connected": False})

    monkeypatch.setattr("tools.grok_web_tool.requests.get", fake_get)

    result = json.loads(ask_grok_web_tool(prompt="test", timeout_seconds=5))

    assert result["success"] is False
    assert result["code"] == "webbridge_down"
