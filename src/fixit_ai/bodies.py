import json
import os
import sys

OPENAI_COMPLETION_TOKENS = 4096


def _chat_body(token_field: str, limit: int = 800) -> dict:
    return {
        "model": os.environ["FX_MODEL"],
        token_field: limit,
        "messages": [
            {"role": "system", "content": os.environ["FX_SYS"]},
            {"role": "user", "content": os.environ["FX_USER"]},
        ],
    }


def cmd_body_openrouter() -> None:
    print(json.dumps(_chat_body("max_tokens")))


def cmd_body_openai() -> None:
    print(json.dumps(_chat_body("max_completion_tokens", OPENAI_COMPLETION_TOKENS)))


def cmd_body_anthropic() -> None:
    print(json.dumps({
        "model": os.environ["FX_MODEL"],
        "max_tokens": 800,
        "system": os.environ["FX_SYS"],
        "messages": [
            {"role": "user", "content": os.environ["FX_USER"]},
        ],
    }))


def cmd_body_gemini() -> None:
    print(json.dumps({
        "system_instruction": {"parts": [{"text": os.environ["FX_SYS"]}]},
        "contents": [
            {"role": "user", "parts": [{"text": os.environ["FX_USER"]}]},
        ],
    }))


def cmd_body_antigravity() -> None:
    """Print an Antigravity stream-json user event from stdin."""
    print(json.dumps({
        "event": "user",
        "message": {"content": sys.stdin.read()},
    }))
