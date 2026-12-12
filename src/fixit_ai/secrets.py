import re
import sys

_SECRET_VALUE = (
    r'(?s:"(?P<double>(?:\\.|[^"\\\r\n])*)"|'
    r"'(?P<single>(?:\\.|[^'\\\r\n])*)'|"
    r'(?P<bare>[^\s;&|"\']+))'
)

_SECRET_VALUE_PATTERNS = (
    re.compile(
        r'(?i)(?P<prefix>\b(?!TOKEN_COUNT\b)(?:'
        r'(?:API_?KEY|ACCESS_?KEY(?:_ID)?|SECRET(?:_KEY)?|TOKEN|'
        r'PASS(?:WORD|WD)?|CREDENTIALS?)|'
        r'[A-Z_][A-Z0-9_]*(?:_KEY|_TOKEN|_SECRET|_PASS(?:WORD|WD)?|_CREDENTIALS?)'
        r')(?:_[A-Z0-9]+)*\b\s*=\s*)' + _SECRET_VALUE
    ),
    re.compile(
        r'(?i)(?P<prefix>--(?:api[-_]?key|apikey|access[-_]?key|client[-_]?secret|'
        r'password|passwd|token|secret)(?:\s*=\s*|\s+))' + _SECRET_VALUE
    ),
    re.compile(
        r'(?i)(?P<prefix>\b(?:'
        r'(?:proxy-)?authorization\s*:\s*(?:(?:bearer|basic|token)\s+|'
        r'(?!(?:bearer|basic|token)(?:\s|["\']|$)))|'
        r'(?:x-)?api[-_]?key\s*:\s*|'
        r'(?:x-)?(?:auth|access)[-_]?token\s*:\s*'
        r'))' + _SECRET_VALUE
    ),
    re.compile(
        r'(?i)(?<![A-Z0-9_])(?P<prefix>["\']?(?:'
        r'api[-_ ]?key|apikey|access[-_ ]?key|client[-_ ]?secret|password|passwd|'
        r'auth[-_ ]?token|token|secret|credentials?'
        r')["\']?\s*(?:=\s*|:\s+|:(?=["\'])))' + _SECRET_VALUE
    ),
)

_CREDENTIAL_URL = re.compile(
    r'(?i)(?P<prefix>\b[a-z][a-z0-9+.-]*://[^/@\s:"\']+:)'
    r'(?P<secret>[^/@\s"\']+)(?=@)'
)

_HIGH_CONFIDENCE_KEYS = re.compile(
    r'(?<![A-Za-z0-9_-])(?:'
    r'sk-[A-Za-z0-9_-]{8,}|'
    r'(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}|'
    r'github_pat_[A-Za-z0-9_]{20,}|'
    r'gh[pousr]_[A-Za-z0-9]{20,}|'
    r'AKIA[0-9A-Z]{16}|'
    r'AIza[0-9A-Za-z_-]{30,}|'
    r'xox[baprs]-[A-Za-z0-9-]{10,}|'
    r'glpat-[A-Za-z0-9_-]{20,}'
    r')(?![A-Za-z0-9_-])'
)


def _redact_secret_value(match) -> str:
    prefix = match.group("prefix")
    if match.group("double") is not None:
        return f'{prefix}"[REDACTED]"'
    if match.group("single") is not None:
        return f"{prefix}'[REDACTED]'"
    return f"{prefix}[REDACTED]"


def redact_secrets(text: str) -> str:
    text = re.sub(
        r'(?i)(["\'])(\b(?:proxy-)?authorization\s*:\s*)(?:AWS4-HMAC-SHA256|Digest)\s+(?:\\.|(?!\1)[^\\\r\n])*\1',
        r'\1\2[REDACTED]\1', text,
    )
    text = re.sub(
        r'(?i)(\b(?:proxy-)?authorization\s*:\s*)(?:AWS4-HMAC-SHA256|Digest)\s+[^\r\n]+',
        r'\g<1>[REDACTED]', text,
    )
    for pattern in _SECRET_VALUE_PATTERNS:
        text = pattern.sub(_redact_secret_value, text)
    text = _CREDENTIAL_URL.sub(r'\g<prefix>[REDACTED]', text)
    return _HIGH_CONFIDENCE_KEYS.sub("[REDACTED-KEY]", text)


def has_secrets(text: str) -> bool:
    return redact_secrets(text) != text

def cmd_secrets_detect() -> None:
    raise SystemExit(0 if has_secrets(sys.stdin.read()) else 1)


def cmd_secrets_redact() -> None:
    sys.stdout.write(redact_secrets(sys.stdin.read()))
