"""fixit_ai package: implementation modules for fixit-ai.py."""

from .antigravity import cmd_antigravity_request, cmd_antigravity_stop, cmd_antigravity_worker
from .bodies import cmd_body_anthropic, cmd_body_antigravity, cmd_body_gemini, cmd_body_openai, cmd_body_openrouter
from .cli import main
from .context import PROJECT_MARKERS, cmd_payload, cmd_proj, proj_hints
from .helptext import cmd_help_options
from .opencode import cmd_opencode_config_deny
from .payloads import PARSERS, PayloadError, antigravity_rejection, cmd_extract, cmd_provider_error, model_unavailable, parse_payload
from .rcfile import cmd_rc_value, rc_export_value
from .repair import cmd_repair_line, repair_failed_line
from .secrets import cmd_secrets_detect, cmd_secrets_redact, has_secrets, redact_aliases, redact_secrets
from .shellwords import shell_words
from .supervisor import cmd_timeout, run_with_timeout
from .text import HEADS, PROSE, command_is_display_safe, extract, head_of, is_command, normalize_command, safe_terminal_text
from .tty import cmd_tty_choice
