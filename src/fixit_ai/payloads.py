import json
import os
import re
import sys
from typing import Optional

from .text import extract, safe_terminal_text

CLI_NAMES = {"antigravity": "Antigravity", "claude": "Claude Code", "opencode": "OpenCode"}

ANTIGRAVITY_SELECTION = re.compile(
    r'invalid model selection \(--model "(?:[^"\\]|\\.)*" --effort "(?:[^"\\]|\\.)*"\): '
)
ANTIGRAVITY_UNKNOWN_MODEL = re.compile(r"model .+ is not recognized as a known model\b")
ANTIGRAVITY_NO_EFFORT = re.compile(r"--effort is not supported for model ")
CLAUDE_UNKNOWN_MODEL = re.compile(r"There['\u2019]s an issue with the selected model \(")
OPENROUTER_UNKNOWN_MODEL = re.compile(r"\S+ is not a valid model ID\.?|No endpoints found for \S+")


class PayloadError(ValueError):
    pass


def _report_error(err: object) -> None:
    msg = err.get("message", err) if isinstance(err, dict) else err
    sys.stderr.write(safe_terminal_text(f"AI error: {msg}\n"))


def _json(raw: str) -> object:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PayloadError("malformed JSON") from exc


def _object(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise PayloadError(f"{name} must be an object")
    return value


def _visible_text(value: object, name: str) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        raise PayloadError(f"{name} must be text or text parts")
    parts = []
    for item in value:
        block = _object(item, f"{name} part")
        if block.get("type") != "text":
            continue
        text = block.get("text")
        if not isinstance(text, str):
            raise PayloadError(f"{name} text part must contain text")
        parts.append(text)
    return "".join(parts)


def _check_api_error(payload: dict) -> bool:
    if "error" not in payload:
        return False
    _report_error(payload["error"])
    return True


def _parse_chat(raw: str) -> str:
    payload = _object(_json(raw), "chat response")
    if _check_api_error(payload):
        return ""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise PayloadError("chat response has no choices")
    choice = _object(choices[0], "chat choice")
    message = _object(choice.get("message"), "chat message")
    content = message.get("content")
    if choice.get("finish_reason") == "length" and not content:
        raise PayloadError("the model used its whole token limit before writing a command; "
                           "try a model that reasons less")
    return _visible_text(content, "chat content")


def _parse_anthropic(raw: str) -> str:
    payload = _object(_json(raw), "Anthropic response")
    if _check_api_error(payload):
        return ""
    content = payload.get("content")
    if not isinstance(content, list):
        raise PayloadError("Anthropic content must be a list")
    parts = []
    for item in content:
        block = _object(item, "Anthropic content block")
        if block.get("type") != "text":
            continue
        text = block.get("text")
        if not isinstance(text, str):
            raise PayloadError("Anthropic text block must contain text")
        parts.append(text)
    return "".join(parts)


def _parse_gemini(raw: str) -> str:
    payload = _object(_json(raw), "Gemini response")
    if _check_api_error(payload):
        return ""
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise PayloadError("Gemini response has no candidates")
    candidate = _object(candidates[0], "Gemini candidate")
    content = _object(candidate.get("content"), "Gemini content")
    parts = content.get("parts")
    if not isinstance(parts, list):
        raise PayloadError("Gemini parts must be a list")
    visible = []
    for item in parts:
        part = _object(item, "Gemini part")
        if part.get("thought") is True or "text" not in part:
            continue
        text = part["text"]
        if not isinstance(text, str):
            raise PayloadError("Gemini text part must contain text")
        visible.append(text)
    return "".join(visible)


def _json_lines(raw: str, provider: str) -> list:
    events = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        event = _object(_json(line), f"{provider} event")
        if _check_api_error(event):
            return []
        events.append(event)
    return events


def _parse_opencode(raw: str) -> str:
    parts = []
    for event in _json_lines(raw, "OpenCode"):
        if event.get("type") != "text":
            continue
        part = _object(event.get("part"), "OpenCode text part")
        if part.get("type") not in (None, "text"):
            continue
        text = part.get("text")
        if not isinstance(text, str):
            raise PayloadError("OpenCode text part must contain text")
        parts.append(text)
    return "".join(parts)


def _parse_claude(raw: str) -> str:
    payload = _object(_json(raw), "Claude response")
    if _check_api_error(payload):
        return ""
    if payload.get("type") != "result":
        raise PayloadError("Claude response is not a result")
    result = payload.get("result")
    if payload.get("is_error") is True:
        _report_error(result)
        return ""
    if payload.get("subtype") != "success" or not isinstance(result, str):
        raise PayloadError("Claude result is malformed")
    return result


def _parse_antigravity(raw: str) -> str:
    results = []
    for event in _json_lines(raw, "Antigravity"):
        if event.get("event") != "result":
            continue
        result = _object(event.get("result"), "Antigravity result")
        if result.get("status") != "SUCCESS":
            _report_error(result.get("error") or result.get("response") or result.get("status"))
            return ""
        response = result.get("response")
        if not isinstance(response, str):
            raise PayloadError("Antigravity result must contain a response")
        results.append(response)
    if len(results) > 1:
        raise PayloadError("Antigravity returned multiple results")
    return results[0] if results else ""


def _error_events(raw: str, provider: str) -> list:
    events = []
    for line in raw.splitlines() if provider in ("antigravity", "opencode") else [raw]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def provider_error(raw: str, provider: str) -> object:
    """Return the first structured error a provider reported, never answer text."""
    for event in _error_events(raw, provider):
        if provider == "claude" and event.get("type") == "result" and event.get("is_error") is True:
            return event
        if event.get("error"):
            return event["error"]
        if provider == "antigravity" and event.get("event") == "result":
            result = event.get("result")
            if isinstance(result, dict) and result.get("status") != "SUCCESS":
                return result.get("error") or result.get("response") or result.get("status")
    return None


def antigravity_rejection(raw: str) -> Optional[str]:
    """Return "model" or "effort" when agy refused that option, otherwise None."""
    results = [event.get("result") for event in _error_events(raw, "antigravity")
               if event.get("event") == "result"]
    result = results[0] if results and isinstance(results[0], dict) else {}
    error = result.get("error") if result.get("status") != "SUCCESS" else None
    selection = ANTIGRAVITY_SELECTION.match(error) if isinstance(error, str) else None
    if selection is None:
        return None
    if ANTIGRAVITY_UNKNOWN_MODEL.match(error, selection.end()):
        return "model"
    if ANTIGRAVITY_NO_EFFORT.match(error, selection.end()):
        return "effort"
    return None


def model_unavailable(raw: str, provider: str) -> bool:
    """Return whether a provider's structured error says the model does not exist."""
    if provider == "antigravity":
        return antigravity_rejection(raw) == "model"
    error = provider_error(raw, provider)
    if not isinstance(error, dict):
        return False
    if provider == "claude":
        result = error.get("result")
        return (error.get("api_error_status") in (None, 404)
                and error.get("api_error_type") in (None, "not_found_error")
                and isinstance(result, str) and CLAUDE_UNKNOWN_MODEL.match(result) is not None)
    message = error.get("message")
    message = message.strip() if isinstance(message, str) else ""
    if provider == "chat":
        return (error.get("code") == "model_not_found"
                or OPENROUTER_UNKNOWN_MODEL.fullmatch(message) is not None)
    if provider == "anthropic":
        return (error.get("type") == "not_found_error"
                and re.match(r"model: \S", message) is not None)
    if provider == "gemini":
        return (error.get("status") == "NOT_FOUND"
                and re.search(r"\bmodels?\b", message) is not None)
    if provider == "opencode":
        return (error.get("name") == "ProviderModelNotFoundError"
                or (error.get("type") == "provider.no-route"
                    and message.startswith("Model unavailable: ")))
    return False


def _one_line(text: str) -> str:
    return " ".join(safe_terminal_text(text).split())


def fallback_notice(provider: str, model: str) -> str:
    return (f"? {_one_line(model)} is no longer available \u2014 using the {CLI_NAMES[provider]} default. "
            "Remove FX_MODEL from your shell config to stop trying it.\n")


def effort_notice(provider: str, model: Optional[str], effort: str) -> str:
    name = f"The {CLI_NAMES[provider]} default model" if model is None else _one_line(model)
    return f"? {name} does not support reasoning effort {_one_line(effort)} \u2014 continuing without it.\n"


def _unavailable_notice(provider: str) -> str:
    pinned = _one_line(os.environ.get("FX_MODEL", ""))
    default = _one_line(os.environ.get("FX_REQUEST_MODEL", ""))
    if pinned:
        return (f"? {pinned} is unavailable (retired, or no access) \u2014 set FX_MODEL to a current model, "
                "or unset it to use the default.\n")
    if provider in CLI_NAMES:
        name = CLI_NAMES[provider]
        return (f"? The default {name} model is unavailable (retired, or no access) \u2014 pick another one in {name}, "
                "or set FX_MODEL to a current model.\n")
    return (f"? {default or 'The default model'} is unavailable (retired, or no access) \u2014 update dum-tum "
            "(npx dum-tum@latest), or set FX_MODEL to a current model.\n")


PARSERS = {
    "chat": _parse_chat,
    "anthropic": _parse_anthropic,
    "gemini": _parse_gemini,
    "opencode": _parse_opencode,
    "claude": _parse_claude,
    "antigravity": _parse_antigravity,
}


def parse_payload(raw: str, provider: str = "plain") -> str:
    """Return only the documented visible response text for a provider."""
    if not raw.strip():
        return ""
    if provider == "plain":
        return raw
    parser = PARSERS.get(provider)
    if parser is None:
        sys.stderr.write(safe_terminal_text(f"AI output error: unknown provider output kind: {provider}\n"))
        return ""
    try:
        return parser(raw)
    except PayloadError as exc:
        sys.stderr.write(safe_terminal_text(f"AI output error ({provider}): {exc}\n"))
        return ""


def cmd_extract(provider: str = "plain") -> None:
    raw = sys.stdin.read()
    if model_unavailable(raw, provider):
        sys.stderr.write(_unavailable_notice(provider))
        raise SystemExit(127)
    out = extract(parse_payload(raw, provider))
    if out:
        print(out)


def cmd_provider_error(provider: str) -> None:
    raw = sys.stdin.read()
    error = provider_error(raw, provider)
    if error is None:
        return
    if model_unavailable(raw, provider):
        sys.stderr.write(_unavailable_notice(provider))
        return
    if provider == "claude" and isinstance(error, dict) and error.get("type") == "result":
        error = error.get("result") or error.get("subtype")
    _report_error(error)
