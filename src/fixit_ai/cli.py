import sys

from .antigravity import cmd_antigravity_request, cmd_antigravity_stop, cmd_antigravity_worker
from .bodies import cmd_body_anthropic, cmd_body_antigravity, cmd_body_gemini, cmd_body_openai, cmd_body_openrouter
from .context import cmd_payload, cmd_proj
from .helptext import cmd_help_options
from .opencode import cmd_opencode_config_deny
from .payloads import cmd_extract, cmd_provider_error
from .rcfile import cmd_rc_value
from .repair import cmd_repair_line
from .secrets import cmd_secrets_detect, cmd_secrets_redact
from .supervisor import cmd_timeout
from .text import command_is_display_safe
from .tty import cmd_tty_choice

def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "extract"
    if mode == "tty-choice":
        cmd_tty_choice(*sys.argv[2:3])
    elif mode == "command-check":
        raise SystemExit(0 if command_is_display_safe(sys.stdin.read()) else 1)
    elif mode == "payload":
        cmd_payload()
    elif mode == "proj":
        cmd_proj()
    elif mode == "secrets-detect":
        cmd_secrets_detect()
    elif mode == "secrets-redact":
        cmd_secrets_redact()
    elif mode == "rc-value" and len(sys.argv) == 4:
        cmd_rc_value(sys.argv[2], sys.argv[3])
    elif mode == "help-options":
        raise SystemExit(cmd_help_options(sys.argv[2:]))
    elif mode == "opencode-config-deny":
        raise SystemExit(cmd_opencode_config_deny())
    elif mode == "timeout":
        raise SystemExit(cmd_timeout(sys.argv[2:]))
    elif mode == "claude-timeout":
        raise SystemExit(cmd_timeout(sys.argv[2:], "claude"))
    elif mode == "antigravity-request":
        raise SystemExit(cmd_antigravity_request(sys.argv[2:]))
    elif mode == "antigravity-stop":
        raise SystemExit(cmd_antigravity_stop(sys.argv[2:]))
    elif mode == "antigravity-worker":
        raise SystemExit(cmd_antigravity_worker(sys.argv[2:]))
    elif mode in ("body", "body-openrouter"):
        cmd_body_openrouter()
    elif mode == "body-openai":
        cmd_body_openai()
    elif mode == "body-anthropic":
        cmd_body_anthropic()
    elif mode == "body-gemini":
        cmd_body_gemini()
    elif mode == "body-antigravity":
        cmd_body_antigravity()
    elif mode == "extract":
        cmd_extract(sys.argv[2] if len(sys.argv) > 2 else "plain")
    elif mode == "provider-error" and len(sys.argv) == 3:
        cmd_provider_error(sys.argv[2])
    elif mode == "repair-line":
        cmd_repair_line()
    elif len(sys.argv) == 1:
        cmd_extract()
    else:
        raise SystemExit(2)
