#!/usr/bin/env python3
"""Ask Grok through the Kimi WebBridge controlled browser.

This tool is deliberately narrow:
- it only targets https://grok.com/;
- it never automates accounts.x.ai registration/login, Cloudflare, CAPTCHA, 2FA,
  payment, settings, or other account/security surfaces;
- it never accepts arbitrary URL/selector/JavaScript from the model.

Grok web UI is not a stable public API. The implementation is an MVP wrapper
around Kimi WebBridge commands and returns structured ``needs_manual_action``
errors whenever the page looks blocked or unauthenticated.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, Dict
from urllib.parse import urlparse

import requests

from tools.registry import registry, tool_error, tool_result

DEFAULT_WEBBRIDGE_URL = "http://127.0.0.1:10086"
GROK_HOME_URL = "https://grok.com/"
MAX_PROMPT_CHARS = 8_000
MAX_ANSWER_CHARS = 20_000
DEFAULT_TIMEOUT_SECONDS = 120
MIN_TIMEOUT_SECONDS = 10
MAX_TIMEOUT_SECONDS = 300
COMPOSER_SELECTOR = "textarea, [contenteditable='true'], [role='textbox']"
TEXTBOX_NAMES = ("ask grok", "grok", "спрос")
TRANSIENT_ANSWER_PREFIXES = (
    "searching",
    "browsing",
    "fetching",
    "looking up",
    "checking",
    "loading",
    "анализир",
    "ищу",
    "поиск",
    "провер",
    "смотр",
    "загружа",
    "определя",
    "использую",
    "получаю",
    "собираю",
)


def _is_transient_answer(answer: str) -> bool:
    """Return True for Grok progress/status snippets, not final answers."""
    normalized = " ".join(str(answer or "").strip().lower().split())
    return bool(normalized) and len(normalized) < 200 and normalized.startswith(TRANSIENT_ANSWER_PREFIXES)


PAGE_STATE_JS = r"""
(() => {
  const text = (document.body && document.body.innerText || '').slice(0, 6000);
  const title = document.title || '';
  const url = location.href;
  const blocked = /cloudflare|turnstile|just a moment|checking your browser|verify you are human|captcha/i.test(text + ' ' + title);
  const needsLogin = /sign in|sign up|log in|continue with|войти|зарегистр/i.test(text + ' ' + title);
  return {
    url,
    title,
    text,
    blocked,
    needs_manual_action: blocked || needsLogin || location.hostname === 'accounts.x.ai'
  };
})()
"""

SEND_CLICK_JS = r"""
(() => {
  const buttons = [...document.querySelectorAll('button')];
  const isVisible = (node) => {
    const rect = node.getBoundingClientRect();
    return Boolean(rect.width && rect.height);
  };
  const sendButton = buttons.find((button) => {
    const label = String(button.getAttribute('aria-label') || button.innerText || '').toLowerCase();
    return isVisible(button) && !button.disabled && (label.includes('send') || label.includes('submit') || label.includes('отправ'));
  });
  if (!sendButton) return {clicked: false, reason: 'send_button_not_found'};
  sendButton.click();
  return {clicked: true, aria: sendButton.getAttribute('aria-label') || '', text: sendButton.innerText || ''};
})()
"""


def _answer_js(prompt: str) -> str:
    prompt_json = (
        json.dumps(prompt[:MAX_PROMPT_CHARS], ensure_ascii=False)
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    return r"""
(() => {
  const userPrompt = __PROMPT__;
  const normalize = (value) => String(value || '').replace(/\s+/g, ' ').trim();
  const isTransient = (value) => /^(searching|browsing|fetching|looking up|checking|loading|анализир|ищу|поиск|провер|смотр|загружа|определя|использую|получаю|собираю)\b/i.test(value) && value.length < 200;
  const normalizedPrompt = normalize(userPrompt);
  const pageText = (document.body && document.body.innerText || '').slice(0, 6000);
  const candidates = [];
  const selectors = [
    'main article',
    '[data-testid="conversation"] article',
    '[data-testid*="message"]',
    '.markdown',
    'main [dir="auto"]'
  ];
  for (const selector of selectors) {
    for (const node of document.querySelectorAll(selector)) {
      let text = normalize(node.innerText || node.textContent || '');
      if (!text) continue;
      if (normalizedPrompt && text === normalizedPrompt) continue;
      if (normalizedPrompt && text.startsWith(normalizedPrompt)) {
        text = normalize(text.slice(normalizedPrompt.length));
      }
      text = normalize(text.replace(/^Размышление на протяжении\s+\S+\s*/i, '').replace(/^Reasoning for\s+\S+\s*/i, ''));
      if (text) candidates.push(text);
    }
  }
  const unique = [...new Set(candidates)]
    .filter((text) => !isTransient(text) && !/^ask grok/i.test(text) && !/^new chat/i.test(text) && text !== normalizedPrompt);
  const answer = unique.length ? unique.reduce((best, text) => text.length >= best.length ? text : best, '') : '';
  const blocked = /cloudflare|turnstile|just a moment|checking your browser|verify you are human|captcha/i.test(pageText + ' ' + document.title);
  const needsLogin = /sign in|sign up|log in|continue with|войти|зарегистр/i.test(pageText + ' ' + document.title);
  return {
    answer: answer.slice(0, 20000),
    candidates: unique.length,
    url: location.href,
    title: document.title || '',
    text: pageText,
    blocked,
    needs_manual_action: blocked || needsLogin || location.hostname === 'accounts.x.ai'
  };
})()
""".replace("__PROMPT__", prompt_json)


def _webbridge_base_url() -> str:
    return str(os.environ.get("KIMI_WEBBRIDGE_URL") or DEFAULT_WEBBRIDGE_URL).strip().rstrip("/")


def _coerce_timeout(value: int | str | None) -> int:
    try:
        timeout = int(value) if value is not None else DEFAULT_TIMEOUT_SECONDS
    except Exception:
        timeout = DEFAULT_TIMEOUT_SECONDS
    return max(MIN_TIMEOUT_SECONDS, min(MAX_TIMEOUT_SECONDS, timeout))


def _json_response(resp: requests.Response) -> Dict[str, Any]:
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, dict):
        raise RuntimeError("WebBridge returned a non-object JSON payload")
    return payload


def _webbridge_status(base_url: str) -> Dict[str, Any]:
    resp = requests.get(f"{base_url}/status", timeout=5)
    return _json_response(resp)


def _command(base_url: str, session: str, action: str, timeout: int, **params: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"action": action, "session": session, "args": params}
    resp = requests.post(f"{base_url}/command", json=payload, timeout=timeout)
    data = _json_response(resp)
    if data.get("ok") is False:
        err = data.get("error") or {}
        if isinstance(err, dict):
            message = str(err.get("message") or err.get("code") or "WebBridge command failed")
            code = str(err.get("code") or "webbridge_command_failed")
        else:
            message = str(err or "WebBridge command failed")
            code = "webbridge_command_failed"
        raise RuntimeError(f"{code}: {message}")
    return data


def _data(payload: Dict[str, Any]) -> Any:
    return payload.get("data", payload)


def _eval_result(payload: Dict[str, Any]) -> Any:
    data = _data(payload)
    if isinstance(data, dict):
        if "result" in data:
            return data["result"]
        if "value" in data:
            return data["value"]
    return data


def _snapshot_tree(base_url: str, session: str, timeout: int) -> Any:
    """Return the accessibility snapshot tree from Kimi WebBridge."""
    data = _data(_command(base_url, session, "snapshot", timeout))
    if isinstance(data, dict):
        return data.get("tree") or []
    return []


def _iter_snapshot_nodes(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _iter_snapshot_nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _iter_snapshot_nodes(value)


def _find_textbox_ref(tree: Any) -> str:
    candidates = []
    for node in _iter_snapshot_nodes(tree):
        ref = str(node.get("ref") or "")
        if not ref:
            continue
        role = str(node.get("role") or "").lower()
        name = str(node.get("name") or "").lower()
        if role == "textbox":
            candidates.append((name, ref))
    for name, ref in candidates:
        if any(marker in name for marker in TEXTBOX_NAMES):
            return ref
    return candidates[0][1] if candidates else COMPOSER_SELECTOR


def _safe_grok_url(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    if parsed.scheme != "https":
        return False
    return parsed.hostname in {"grok.com", "www.grok.com"}


def _is_blocked_or_manual(state: Dict[str, Any]) -> bool:
    url = str(state.get("url") or "")
    text = f"{state.get('title') or ''}\n{state.get('text') or ''}".lower()
    return bool(
        state.get("blocked")
        or state.get("needs_manual_action")
        or not _safe_grok_url(url)
        or "cloudflare" in text
        or "turnstile" in text
        or "captcha" in text
        or "verify you are human" in text
        or "accounts.x.ai" in url
    )


def _manual_action_error(state: Dict[str, Any]) -> str:
    url = str(state.get("url") or "")
    title = str(state.get("title") or "")
    return tool_error(
        "Grok требует ручное действие или заблокировал автоматизированный Chrome. "
        "Открой Grok/login/Cloudflare в обычном Chrome/Safari руками, затем повтори.",
        success=False,
        code="needs_manual_action",
        source="grok_web",
        url=url,
        title=title,
    )


def _remaining_timeout(deadline: float, *, max_per_request: int = 15) -> int:
    remaining = int(deadline - time.monotonic())
    return max(1, min(max_per_request, remaining))


def _close_session(base_url: str, session: str) -> None:
    try:
        requests.post(
            f"{base_url}/command",
            json={"action": "close_session", "session": session, "args": {}},
            timeout=5,
        )
    except Exception:
        pass


def check_grok_web_requirements() -> bool:
    """Cheap availability gate: the tool has a default local WebBridge URL.

    The live status check happens at call time so the tool can return a useful
    structured error instead of disappearing from the schema when WebBridge is
    temporarily down.
    """
    base_url = _webbridge_base_url()
    return base_url.startswith("http://") or base_url.startswith("https://")


def ask_grok_web_tool(prompt: str, timeout_seconds: int | str | None = None) -> str:
    prompt = str(prompt or "").strip()
    if not prompt:
        return tool_error("prompt is required", success=False, code="bad_request", source="grok_web")
    if len(prompt) > MAX_PROMPT_CHARS:
        return tool_error(
            f"prompt is too long; max {MAX_PROMPT_CHARS} characters",
            success=False,
            code="prompt_too_long",
            source="grok_web",
        )

    base_url = _webbridge_base_url()
    timeout = _coerce_timeout(timeout_seconds)
    session = f"ask-grok-web:{uuid.uuid4().hex[:12]}"

    try:
        status = _webbridge_status(base_url)
    except Exception as exc:
        return tool_error(
            f"Kimi WebBridge is not reachable at {base_url}: {exc}",
            success=False,
            code="webbridge_down",
            source="grok_web",
        )

    if not (status.get("running") and status.get("extension_connected")):
        return tool_error(
            "Kimi WebBridge is not healthy: running/extension_connected is false",
            success=False,
            code="webbridge_down",
            source="grok_web",
            running=bool(status.get("running")),
            extension_connected=bool(status.get("extension_connected")),
        )

    try:
        deadline = time.monotonic() + timeout

        _command(base_url, session, "navigate", _remaining_timeout(deadline), url=GROK_HOME_URL, newTab=True)
        state_raw = _eval_result(
            _command(base_url, session, "evaluate", _remaining_timeout(deadline), code=PAGE_STATE_JS)
        )
        state = state_raw if isinstance(state_raw, dict) else {}
        if _is_blocked_or_manual(state):
            return _manual_action_error(state)

        # Grok's composer is a ProseMirror/Tiptap contenteditable. WebBridge's
        # generic ``fill`` command currently throws ``extension_error: fill:
        # Uncaught`` on that UI; real keyboard input updates ProseMirror state
        # and enables the send button.
        textbox_ref = _find_textbox_ref(_snapshot_tree(base_url, session, _remaining_timeout(deadline)))
        _command(base_url, session, "click", _remaining_timeout(deadline), selector=textbox_ref)
        _command(base_url, session, "send_keys", _remaining_timeout(deadline), keys="Mod+A Backspace")
        _command(base_url, session, "key_type", _remaining_timeout(deadline), text=prompt)
        send_result_raw = _eval_result(
            _command(base_url, session, "evaluate", _remaining_timeout(deadline), code=SEND_CLICK_JS)
        )
        send_result = send_result_raw if isinstance(send_result_raw, dict) else {}
        if not send_result.get("clicked"):
            raise RuntimeError(f"send_button_click_failed: {send_result.get('reason') or 'unknown'}")

        last_answer = ""
        stable_samples = 0
        while time.monotonic() < deadline:
            answer_raw = _eval_result(
                _command(base_url, session, "evaluate", _remaining_timeout(deadline), code=_answer_js(prompt))
            )
            answer_data = answer_raw if isinstance(answer_raw, dict) else {}
            if _is_blocked_or_manual(answer_data):
                return _manual_action_error(answer_data)
            answer = str(answer_data.get("answer") or "").strip()
            if _is_transient_answer(answer):
                answer = ""
            if answer and answer == last_answer:
                stable_samples += 1
            elif answer:
                last_answer = answer
                stable_samples = 1
            if answer and stable_samples >= 2:
                return tool_result(
                    success=True,
                    source="grok_web",
                    answer=answer[:MAX_ANSWER_CHARS],
                    url=str(answer_data.get("url") or GROK_HOME_URL),
                )
            time.sleep(2)

        return tool_error(
            "Grok did not produce a readable answer before timeout",
            success=False,
            code="timeout",
            source="grok_web",
            partial_answer=last_answer[:MAX_ANSWER_CHARS] if last_answer else "",
        )
    except Exception as exc:
        return tool_error(str(exc), success=False, code="webbridge_command_failed", source="grok_web")
    finally:
        _close_session(base_url, session)


ASK_GROK_WEB_SCHEMA = {
    "name": "ask_grok_web",
    "description": (
        "Ask Grok through grok.com using Kimi WebBridge. Use only when Dmitry "
        "explicitly wants Grok/web specialist input. Does not automate xAI/Grok "
        "registration, login, Cloudflare, CAPTCHA, 2FA, payments, or account pages."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "Question or task to ask Grok. Do not include passwords, OTPs, tokens, or secrets.",
            },
            "timeout_seconds": {
                "type": "integer",
                "description": "Optional total wait time, clamped to 10-300 seconds.",
                "default": DEFAULT_TIMEOUT_SECONDS,
            },
        },
        "required": ["prompt"],
    },
}


def _handle_ask_grok_web(args: Dict[str, Any], **kw: Any) -> str:
    return ask_grok_web_tool(
        prompt=str(args.get("prompt") or ""),
        timeout_seconds=args.get("timeout_seconds"),
    )


registry.register(
    name="ask_grok_web",
    toolset="grok_web",
    schema=ASK_GROK_WEB_SCHEMA,
    handler=_handle_ask_grok_web,
    check_fn=check_grok_web_requirements,
    requires_env=[],
    emoji="🤖",
    max_result_size_chars=MAX_ANSWER_CHARS + 2_000,
)
