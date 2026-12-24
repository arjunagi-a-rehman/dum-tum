import re
import sys

_NAME = r'(?P<name>'

_ASSIGNMENT = re.compile(
    r'(?i)\b' + _NAME + r'(?!TOKEN_COUNT\b)(?:'
    r'(?:API_?KEY|ACCESS_?KEY(?:_ID)?|SECRET(?:_KEY)?|TOKEN|CREDENTIALS?)|'
    r'[A-Z_][A-Z0-9_]*(?:_KEY|_TOKEN|_SECRET|_PWD|_CREDENTIALS?)|'
    r'[A-Z0-9_]*PASS(?:WORD|WD|PHRASE)|'
    r'(?:[A-Z_][A-Z0-9_]*_)?PASS|'
    r'[A-Z0-9_]*(?:ACCESS|ACCOUNT|API|SECRET|PRIVATE)KEY|'
    r'[A-Z0-9_]*(?:ACCESS|API|AUTH|BEARER|REFRESH|SESSION)TOKEN|'
    r'[A-Z0-9_]*CLIENTSECRET'
    r')(?:_[A-Z0-9]+)*)\b\s*\+?=\s*'
)

_FLAG = re.compile(
    r'(?i)' + _NAME + r'--(?!no[-_])(?:[a-z0-9]+[-_])*(?:'
    r'api[-_]?key|access[-_]?key(?:[-_]id)?|secret[-_]?key|client[-_]?secret|'
    r'private[-_]?key(?!(?:\s*=\s*|\s+)["\']?(?:[~./]|[^\s"\']+\.(?:pem|key|ppk)\b))|'
    r'password|passwd|passphrase|pass|token|secret|bearer|credentials?'
    r'))(?:\s*=\s*|\s+)'
)

_AUTH_SCHEME = r'(?:bearer|basic|token|api[-_]?key|key|negotiate|ntlm)'

_HEADER = re.compile(
    r'(?i)\b' + _NAME + r'(?:'
    r'(?:proxy-)?authorization["\']?\s*:\s*(?:' + _AUTH_SCHEME + r'\s+|'
    r'(?!\s*' + _AUTH_SCHEME + r'(?:\s|["\']|$)))|'
    r'(?:x-)?api[-_]?key\s*:\s*|'
    r'(?:x-)?(?:auth|access)[-_]?token\s*:\s*'
    r'))'
)

_COOKIE = re.compile(
    r'(?i)\b' + _NAME + r'(?:set-)?cookie["\']?\s*:(?:\s+|(?=[^\s=;]*=)))'
)
_COOKIE_PAIR = re.compile(r';\s*[^\s=;,"\']+=')

_LABEL = re.compile(
    r'(?i)(?<![A-Z0-9_])(?:\\?["\'])?' + _NAME +
    r'api[-_ ]?key|access[-_ ]?key|client[-_ ]?secret|password|passwd|passphrase|'
    r'auth[-_ ]?token|token|secret|credentials?'
    r')(?:\\?["\'])?\s*(?:=\s*|:\s+|:(?=\\?["\']))'
)

_COMMAND_OPTION = re.compile(
    r'(?i)\b' + _NAME + r'(?:'
    r'curl\b[^\r\n;&|]{0,500}?\s(?:-[fgiklnsv]*u|--user|--proxy-user)(?:\s*=\s*|\s*)'
    r'(?:"[^"\r\n:]*|\'[^\'\r\n:]*|[^\s:"\']*):|'
    r'sshpass\s+(?:-v\s+)?-p\s*|'
    r'(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\r\n;&|]{0,500}?\s(?-i:-p)(?=\S)'
    r'(?!(?:[\d.]+:)?\d{1,5}:\d{1,5}(?:/\w+)?(?:\s|$))'
    r'))'
)

_VALUE_PATTERNS = (
    (_ASSIGNMENT, False),
    (_FLAG, False),
    (_HEADER, True),
    (_COOKIE, True),
    (_LABEL, False),
    (_COMMAND_OPTION, True),
)

_CREDENTIAL_URL = re.compile(
    r'(?i)(?P<prefix>\b[a-z][a-z0-9+.-]{0,30}://[^/@\s:"\']*:)'
    r'(?:[^/\s"\']+|(?!(?:\d{1,5}|\$\{?\w+\}?)[/?#])[^@\s"\']+)(?=@)'
)

_TOKEN_URL = re.compile(r'(?i)(?P<prefix>\bhttps?://)[A-Z0-9_-]{20,}(?=@)')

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

_CONTRACTION = re.compile(r"(?i)(?<=[a-z])'(?=(?:t|s|re|ve|ll|d|m)\b)")
_ADJOINING = re.compile(r"""["'][\w"'$\[]""")
_REDACTED = "[REDACTED]"


def _enclosing_quotes(text: str) -> list:
    """Return, per index, the opening-quote index that encloses it, or -1."""
    contractions = {match.start() for match in _CONTRACTION.finditer(text)}
    enclosing = []
    opened = -1
    index = 0
    while index < len(text):
        char = text[index]
        enclosing.append(opened)
        if char == "\\" and (opened < 0 or text[opened] == '"') and index + 1 < len(text):
            enclosing.append(opened)
            index += 2
            continue
        if opened >= 0:
            if char == text[opened]:
                opened = -1
        elif char in "\"'" and index not in contractions:
            opened = index
        index += 1
    enclosing.append(opened)
    return enclosing


def _closing_quote(text: str, start: int, quote: str) -> int:
    index = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == quote:
            return index
        index += 1
    return text.find(quote, start) if quote == "'" else -1


def _value_end(text: str, start: int, outer: str) -> int:
    """Return the end of the shell word or quoted string that begins at start."""
    index = start
    while index < len(text):
        char = text[index]
        if char.isspace() or char in ";&|":
            break
        if index > start and char in ",)}]" and text[index - 1] in "\"'":
            break
        if char == "\\" and index + 1 < len(text):
            if text[index + 1] in "\"'":
                if index > start:
                    if outer:
                        break
                else:
                    closing = text.find(text[index:index + 2], index + 2)
                    if closing >= 0:
                        return closing + 2
            index += 2
            continue
        if char in "\"'":
            if index > start and char == outer:
                break
            closing = _closing_quote(text, index + 1, char)
            if closing < 0:
                return index if char == outer else len(text)
            index = closing + 1
            continue
        index += 1
    return min(index, len(text))


def _redacted_value(value: str) -> str:
    for quote in ('\\"', "\\'", '"', "'"):
        size = len(quote)
        if (len(value) >= 2 * size and value.startswith(quote) and value.endswith(quote)
                and quote not in value[size:-size]):
            return quote + _REDACTED + quote
    return _REDACTED


def _redact_values(text: str, pattern, whole_argument: bool) -> str:
    match = pattern.search(text)
    if match is None:
        return text
    enclosing = _enclosing_quotes(text)
    parts = []
    copied = 0
    while match is not None:
        start = match.end()
        opened = enclosing[start]
        outer = text[opened] if opened >= 0 else ""
        end = start
        if outer and (whole_argument or opened == match.start("name") - 1):
            end = _closing_quote(text, start, outer)
        end = max(end, _value_end(text, start, outer))
        pair = _COOKIE_PAIR.match(text, end) if pattern is _COOKIE else None
        while pair is not None:
            end = _value_end(text, pair.end(), outer)
            pair = _COOKIE_PAIR.match(text, end)
        if end > start:
            parts.extend((text[copied:start], _redacted_value(text[start:end])))
            copied = end
        if outer and _ADJOINING.match(text, end) and text[end] == outer:
            parts.extend((text[copied:end + 1], _REDACTED))
            end = copied = _value_end(text, end + 1, "")
        match = pattern.search(text, max(end, match.start() + 1))
    parts.append(text[copied:])
    return "".join(parts)


def redact_secrets(text: str) -> str:
    text = re.sub(
        r'(?i)(["\'])(\b(?:proxy-)?authorization\s*:\s*)(?:AWS4-HMAC-SHA256|Digest)\s+(?:\\.|(?!\1)[^\\\r\n])*\1',
        r'\1\2[REDACTED]\1', text,
    )
    text = re.sub(
        r'(?i)(\b(?:proxy-)?authorization\s*:\s*)(?:AWS4-HMAC-SHA256|Digest)\s+[^\r\n]+',
        r'\g<1>[REDACTED]', text,
    )
    text = _CREDENTIAL_URL.sub(r'\g<prefix>[REDACTED]', text)
    for pattern, whole_argument in _VALUE_PATTERNS:
        text = _redact_values(text, pattern, whole_argument)
    text = _TOKEN_URL.sub(r'\g<prefix>[REDACTED]', text)
    return _HIGH_CONFIDENCE_KEYS.sub("[REDACTED-KEY]", text)


def has_secrets(text: str) -> bool:
    return redact_secrets(text) != text


def cmd_secrets_detect() -> None:
    raise SystemExit(0 if has_secrets(sys.stdin.read()) else 1)


def cmd_secrets_redact() -> None:
    sys.stdout.write(redact_secrets(sys.stdin.read()))
